"""OpenAI planner integration with an SDK HTTP transport double and real SQLite ledger."""

from __future__ import annotations

import asyncio
import base64
import copy
import hashlib
import json
import shutil
from contextlib import nullcontext
from dataclasses import replace
from pathlib import Path
from typing import Any

import httpx2
import pytest
from hypothesis import given
from hypothesis import strategies as st
from pydantic import ValidationError

from image_correction import requirement_runtime
from image_correction.audit_receipt import GeneratedSourceProof, LiveGeneratedSource
from image_correction.claude_schema import project_claude_response_schema
from image_correction.config import (
    ConfigurationError,
    ResolvedRuntimeSettings,
    RuntimeSettings,
    load_profile_yaml,
    resolve_runtime_settings,
)
from image_correction.contracts import PlannerWireRevision
from image_correction.generation_planning import (
    generation_prompt_envelope,
    is_trusted_generation_ledger,
    plan_generation_prompt,
)
from image_correction.openai_planner_schema import project_openai_planner_schema
from image_correction.openai_requirement_provider import (
    OpenAIRequirementPlannerProvider,
    PlannerCodec,
    planner_source_authority,
    planner_stage_request,
)
from image_correction.openai_vlm_ledger import LedgerError, OpenAILedger
from image_correction.openai_vlm_provider import OpenAIVlmProvider, transfer_receipt
from image_correction.openai_vlm_settings import (
    PLANNER_STAGE,
    CallAdmission,
    JobGrant,
    Mode,
    OpenAIVlmSettings,
    RuntimeSlot,
    registered_stage,
    strict_format,
)
from image_correction.paths import ProjectPaths
from image_correction.prompts import PromptRole
from image_correction.reader_judges import _validate_reader_payload
from image_correction.requirement_ledger import (
    PlannerAttemptKind,
    PlannerAttemptOutcome,
    PlannerEscalationFailureCode,
    decode_planner_reply,
)
from image_correction.requirement_planner import (
    PlannerImage,
    PlannerProviderError,
    RenderedPlannerPrompt,
    RequirementPlannerService,
    RequirementPlanningInvocation,
    render_requirement_planner_prompt,
    safety_block_stands,
)
from image_correction.requirement_runtime import (
    RequirementAuditRuntime,
    requirement_audit_runtime_from_settings,
)
from image_correction.route_a_provider import route_a_provider_from_registry
from image_correction.route_a_reply_capture import ReplyCapture
from image_correction.secrets import LoadedSecret, SecretLoader, SecretLoadError
from image_correction.vast_flow_profile import merge_overlay
from image_correction.vlm_prompts import VlmPromptRenderer
from image_correction.vlm_providers import (
    JobIdentity,
    ProviderImage,
    ProviderSetupError,
    StageBinding,
)
from scripts import openai_planner_probe
from tests.config_factories import make_requirement_planner_service
from tests.support.network_guard import no_network  # noqa: F401
from tests.unit.test_generation_batch_e1_pipeline import INPUT
from tests.unit.test_generation_negation_repair import (
    _contextual_reply,
    _inventory,
    _plan,
    _standalone_reply,
)
from tests.unit.test_openai_vlm import DUMMY, mock_sdk, request_for
from tests.unit.test_planner_fresh_attempts import LabelledClaudeDouble
from tests.unit.test_requirement_runtime import _unused_async_qwen_context, _unused_qwen_context

pytestmark = pytest.mark.usefixtures("no_network")
ROOT = Path(__file__).resolve().parents[2]
OVERLAY = ROOT / "configs/overlays/openai-vlm.example.yaml"
GENERATE = "A canvas. Avoid: the lid not closed"
EDIT = "Keep the canvas. Paint it blue."


def _raw() -> dict[str, Any]:
    base = load_profile_yaml((ROOT / "configs/dev.yaml").read_text(encoding="utf-8"))
    assert isinstance(base, dict)
    merge_overlay(base, load_profile_yaml(OVERLAY.read_text(encoding="utf-8")))
    return base


def _digest(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()


def _output(text: str) -> dict[str, Any]:
    return {
        "output": [
            {
                "type": "message",
                "role": "assistant",
                "status": "completed",
                "content": [{"type": "output_text", "text": text}],
            }
        ],
    }


def _invocation(
    mode: Mode = "generate", *, job: str = "planner-test-job"
) -> RequirementPlanningInvocation:
    source = PlannerImage(
        image_id="test-canvas",
        sha256=_digest("text-only-fixture"),
        media_type="image/png",
        width=1,
        height=1,
        data=b"text-only-fixture",
    )
    return RequirementPlanningInvocation(
        request_id=job,
        original_prompt=generation_prompt_envelope(
            job, PromptRole.ORIGINAL, EDIT if mode == "edit" else GENERATE
        ),
        source_image=source if mode == "edit" else None,
        allow_cloud=True,
        edit_instruction=mode == "edit",
        escalation_job_id=job,
    )


def _render(
    settings: RuntimeSettings,
    invocation: RequirementPlanningInvocation,
    *,
    attempt: PlannerAttemptKind = PlannerAttemptKind.NORMAL,
    previous_content: str | None = None,
) -> RenderedPlannerPrompt:
    codec = PlannerCodec(settings)
    return render_requirement_planner_prompt(
        invocation,
        attempt=attempt,
        previous_content=previous_content,
        include_source_image=codec.profile.include_source_image,
        language_fields=codec.fields,
        count_noun=codec.fields,
        relation=codec.fields,
        scoped_generation=codec.scope and not invocation.edit_instruction,
        predicate_generation=codec.inventories and not invocation.edit_instruction,
        wire_revision=codec.profile.wire_revision,
    )


def _resolved(
    raw: dict[str, Any], tmp_path: Path, *, planner_receipt: str | dict[str, str] | None = None
) -> ResolvedRuntimeSettings:
    block = OpenAIVlmSettings.model_validate(raw["openai_vlm"])
    paths = ProjectPaths(tmp_path)
    manifest = json.loads((ROOT / block.window.job_manifest_path).read_bytes())
    manifest["limits"]["variants"] = [block.grant_sha256]
    if planner_receipt is not None:
        for grant in manifest["limits"]["grants"]:
            if grant["mode"] == "edit":
                grant["transfers"] = [{"role": PLANNER_STAGE, "receipts": [planner_receipt]}]
    path = tmp_path / block.window.job_manifest_path
    path.parent.mkdir(parents=True)
    encoded = json.dumps(manifest).encode()
    path.write_bytes(encoded)
    raw["openai_vlm"]["window"]["job_manifest_sha256"] = hashlib.sha256(encoded).hexdigest()
    return ResolvedRuntimeSettings(RuntimeSettings.model_validate(raw), paths, {}, {}, {})


def linked_planner_raw() -> dict[str, Any]:
    raw = _raw()
    text = (ROOT / "configs/overlays/openai-vlm-vision.example.yaml").read_text(encoding="utf-8")
    vision = load_profile_yaml(text)
    raw["openai_vlm"]["capability"]["vision"] = vision["openai_vlm"]["capability"]["vision"]
    raw["openai_vlm"]["max_request_bytes"] = vision["openai_vlm"]["max_request_bytes"]
    raw["vlm_backends"]["luna_vision"] = vision["vlm_backends"]["luna_vision"]
    lines = text.split("# planner-source-block-begin\n")[1].split("# planner-source-block-end\n")[0]
    merge_overlay(
        raw,
        load_profile_yaml(
            "".join(line.removeprefix("# ") for line in lines.splitlines(keepends=True))
        ),
    )
    raw["openai_vlm"]["ledger"]["path"] = ".tmp/linked-planner.sqlite3"
    return raw


def linked_planner_profile(root: Path) -> ResolvedRuntimeSettings:
    return _resolved(linked_planner_raw(), root, planner_receipt={"runtime": "source"})


def planner_refusal_reply() -> dict[str, Any]:
    reply = _output("unused")
    reply["output"][0]["content"] = [{"type": "refusal", "refusal": "offline refusal"}]
    return reply


def assert_planner_source(body: dict[str, Any], expected: bytes) -> None:
    parts = body["input"][0]["content"]
    assert [entry["type"] for entry in parts] == ["input_text", "input_text", "input_image"]
    assert parts[1]["text"] == "SOURCE"
    assert (
        base64.b64decode(parts[2]["image_url"].removeprefix("data:image/png;base64,")) == expected
    )


def _runtime(
    resolved: ResolvedRuntimeSettings, monkeypatch: pytest.MonkeyPatch
) -> RequirementAuditRuntime:
    monkeypatch.setattr(requirement_runtime, "VlmPromptRenderer", lambda _: VlmPromptRenderer(ROOT))
    return requirement_audit_runtime_from_settings(
        resolved,
        qwen_client_context=_unused_qwen_context,
        qwen_planner_client_context=_unused_async_qwen_context,
    )


def _budget(resolved: ResolvedRuntimeSettings) -> OpenAILedger:
    block = resolved.settings.openai_vlm
    assert block is not None
    return OpenAILedger(
        resolved.project_paths, block, stage=registered_stage(PLANNER_STAGE, "generate")
    )


def _example_root(tmp_path: Path) -> ResolvedRuntimeSettings:
    settings = RuntimeSettings.model_validate(_raw())
    block = settings.openai_vlm
    assert block is not None
    for source in (ROOT / "configs/dev.yaml", OVERLAY, ROOT / block.window.job_manifest_path):
        target = tmp_path / source.relative_to(ROOT)
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(source, target)
    return ResolvedRuntimeSettings(settings, ProjectPaths(tmp_path), {}, {}, {})


def _inventory_reply(prompt: RenderedPlannerPrompt) -> dict[str, Any]:
    plan = _plan(_inventory("not"), covered=True)
    plan["language"] = ["en"]
    rows = prompt.response_schema["properties"]["requirements"]["items"]["anyOf"]
    for item in plan["requirements"]:
        if "count_scope" in rows[0]["required"]:
            item["count_scope"] = "inapplicable"
        item["change_kind"] = "attribute"
        if item["kind"] == "negative":
            item["requested_edit"] = False
    encode = _contextual_reply if prompt.wire_revision == "v16" else _standalone_reply
    payload: dict[str, Any] = json.loads(encode(plan))
    _validate_reader_payload(payload, prompt.response_schema)
    return payload


def _pad_openai(value: Any, node: dict[str, Any]) -> Any:
    """Encode the validated Claude-shaped fixture as OpenAI's concrete nullable wire."""
    if not isinstance(value, (dict, list)):
        return value
    if "anyOf" in node and isinstance(value, dict):
        for branch in node["anyOf"]:
            try:
                _validate_reader_payload(value, branch)
            except ValueError:
                continue
            return _pad_openai(value, branch)
        pytest.fail("fixture does not match a planner branch")
    if node["type"] == "object":
        return {
            key: _pad_openai(value[key], child) if key in value else None
            for key, child in node["properties"].items()
        }
    if node["type"] == "array":
        return [_pad_openai(item, node["items"]) for item in value]
    return value


def test_planner_overlay_manifest() -> None:
    settings = RuntimeSettings.model_validate(_raw())
    block = settings.openai_vlm
    assert block is not None
    grants = block.registered(ProjectPaths(ROOT))
    assert set(grants) == {("generate", _digest(GENERATE)), ("edit", _digest(EDIT))}
    assert grants["generate", _digest(GENERATE)].roles == ("concept_select", "edit_planner")
    assert block.window.max_window_calls == 500
    assert settings.verification.attesting_providers == ("local",)


def test_linked_planner_grant_shared_by_both_profiles(tmp_path: Path) -> None:
    resolved = linked_planner_profile(tmp_path)
    raw = resolved.settings.model_dump(mode="json")
    # The generation and edit profiles can differ while sharing one reviewed manifest.
    for limit in (180.0, 181.0):
        raw["requirement_planner"]["request_timeout_seconds"] = limit
        settings = RuntimeSettings.model_validate(raw)
        loaded = resolve_runtime_settings(settings, tmp_path)
        block = loaded.settings.openai_vlm
        assert block is not None
        grants = block.registered(loaded.project_paths)
        assert grants["edit", _digest(EDIT)].receipts(PLANNER_STAGE) == (
            RuntimeSlot(runtime="source"),
        )
        assert grants["generate", _digest(GENERATE)].receipts(PLANNER_STAGE) == ()
    raw["requirement_planner"]["include_source_image"] = False
    with pytest.raises(ConfigurationError, match="SOURCE grants must match"):
        resolve_runtime_settings(RuntimeSettings.model_validate(raw), tmp_path)
    del raw["requirement_planner"]["include_source_image"]
    with pytest.raises(
        ValidationError, match="requirement planner profile must declare every setting"
    ):
        RuntimeSettings.model_validate(raw)


def test_linked_planner_grant_requires_vision(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    resolved = linked_planner_profile(tmp_path)
    block = resolved.settings.openai_vlm
    assert block is not None
    # Hold the reviewed variant fixed to isolate registration's own capability check.
    transport = block.reviewed_transport(resolved.project_paths)
    monkeypatch.setattr(OpenAIVlmSettings, "reviewed_transport", lambda *_: transport)
    rejected = block.model_copy(
        update={"capability": block.capability.model_copy(update={"vision": None})}
    )
    with pytest.raises(ValueError, match="planner SOURCE requires image capability"):
        rejected.registered(resolved.project_paths)


@given(
    mode=st.sampled_from(("generate", "edit")),
    parent=st.sampled_from((None, "generate", "edit")),
    slots=st.lists(
        st.sampled_from(("source", "candidate", "reference", "SOURCE", "digest")),
        min_size=1,
        max_size=3,
    ),
)
def test_property_planner_slot_is_exact_or_one_linked_source(
    mode: str, parent: str | None, slots: list[str]
) -> None:
    raw = {
        "mode": mode,
        "original_sha256": _digest(EDIT),
        "roles": [PLANNER_STAGE],
        "parent": None
        if parent is None
        else {"mode": parent, "original_sha256": _digest(GENERATE)},
        "transfers": [
            {
                "role": PLANNER_STAGE,
                "receipts": [
                    _digest(EDIT) if slot == "digest" else {"runtime": slot} for slot in slots
                ],
            }
        ],
    }
    allowed = mode == "edit" and (
        (slots == ["source"] and parent == "generate")
        or (slots == ["digest"] and parent in (None, "generate"))
    )
    if allowed:
        assert len(JobGrant.model_validate(raw).receipts(PLANNER_STAGE)) == 1
    else:
        with pytest.raises(ValidationError):
            JobGrant.model_validate(raw)


@pytest.mark.asyncio
async def test_exact_planner_receipt_still_authorizes_a_reviewed_upload(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    picture = ProviderImage("SOURCE", "image/png", INPUT)
    resolved = _resolved(
        linked_planner_raw(), tmp_path, planner_receipt=transfer_receipt(0, picture)
    )
    monkeypatch.setattr(SecretLoader, "load", lambda *_: LoadedSecret(DUMMY))
    calls = mock_sdk(monkeypatch, [planner_refusal_reply()])
    adapter = OpenAIRequirementPlannerProvider(resolved)
    for edit, sent in ((_invocation("edit"), False), (_pictured_edit(), True)):
        with pytest.raises(PlannerProviderError) as refused:
            await adapter.complete(
                invocation=edit,
                prompt=_render(resolved.settings, edit),
                attempt=PlannerAttemptKind.NORMAL,
            )
        assert refused.value.request_sent is sent
    (call,) = calls
    assert_planner_source(call, INPUT)
    assert _budget(resolved).capacity().remaining_calls == 499


def _pictured_edit() -> RequirementPlanningInvocation:
    edit = _invocation("edit")
    source = PlannerImage(
        image_id="test-canvas",
        sha256=hashlib.sha256(INPUT).hexdigest(),
        data=INPUT,
        media_type="image/png",
        width=48,
        height=24,
    )
    return edit.model_copy(update={"source_image": source})


@pytest.mark.asyncio
async def test_linked_planner_source_on_normal_repair_fresh_and_generation_text_only(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    resolved = linked_planner_profile(tmp_path)
    monkeypatch.setattr(SecretLoader, "load", lambda *_: LoadedSecret(DUMMY))
    calls = mock_sdk(monkeypatch, [planner_refusal_reply() for _ in range(4)])
    adapter = OpenAIRequirementPlannerProvider(resolved)
    edit = _pictured_edit()
    source = edit.source_image
    assert source is not None
    bindings = GeneratedSourceProof(edit.request_id, source.sha256, "producer", _digest(GENERATE))

    lookups = 0

    async def owned() -> LiveGeneratedSource:
        # Labelled authority double. The generation-store integration test uses the real guard.
        nonlocal lookups
        lookups += 1
        return LiveGeneratedSource(bindings, lambda _: True, lambda *_: nullcontext(True))

    with planner_source_authority(owned):
        for attempt in (
            PlannerAttemptKind.NORMAL,
            PlannerAttemptKind.REPAIR,
            PlannerAttemptKind.FRESH,
        ):
            prompt = _render(
                resolved.settings,
                edit,
                attempt=PlannerAttemptKind.NORMAL
                if attempt is PlannerAttemptKind.FRESH
                else attempt,
                previous_content="{}" if attempt is PlannerAttemptKind.REPAIR else None,
            )
            if attempt is PlannerAttemptKind.FRESH:
                prompt = replace(prompt, fresh_ordinal=1)
            with pytest.raises(PlannerProviderError) as refused:
                await adapter.complete(invocation=edit, prompt=prompt, attempt=attempt)
            assert refused.value.request_sent is True, attempt
            assert refused.value.outcome is PlannerAttemptOutcome.SAFETY_BLOCKED

        generation = _invocation(job="text-job")
        prompt = _render(resolved.settings, generation)
        with pytest.raises(PlannerProviderError) as refused:
            await adapter.complete(
                invocation=generation, prompt=prompt, attempt=PlannerAttemptKind.NORMAL
            )
        assert refused.value.request_sent is True
        assert refused.value.outcome is PlannerAttemptOutcome.SAFETY_BLOCKED

    for call in calls[:3]:
        assert_planner_source(call, INPUT)
    assert len(calls) == 4 and isinstance(calls[3]["input"], str)
    assert len({call["metadata"]["binding"] for call in calls}) == 4
    assert _budget(resolved).capacity().remaining_calls == 496

    # Once the scope exits, the same request has no proof and cannot spend again.
    with pytest.raises(PlannerProviderError) as refused:
        await adapter.complete(
            invocation=edit,
            prompt=_render(resolved.settings, edit),
            attempt=PlannerAttemptKind.NORMAL,
        )
    assert refused.value.request_sent is False
    assert lookups == 3
    assert _budget(resolved).capacity().remaining_calls == 496


def test_the_safety_reask_count_is_a_required_profile_value() -> None:
    key = "fresh_attempts_after_safety_block"
    raw = _raw()
    planner = raw["openai_vlm"]["planner"]
    planner.update({"fresh_attempts": 0, key: 1})
    settings = RuntimeSettings.model_validate(raw)
    assert settings.openai_vlm is not None and settings.openai_vlm.planner is not None
    assert settings.openai_vlm.planner.calls_per_leg == 3
    # One more call per leg than the role allowance of the profile covers.
    for invalid in (True, -1, 2):
        planner[key] = invalid
        with pytest.raises(ValidationError):
            RuntimeSettings.model_validate(raw)
    del planner[key]
    with pytest.raises(ValidationError, match=key):
        RuntimeSettings.model_validate(raw)


@pytest.mark.asyncio
@pytest.mark.parametrize("reasks", [0, 1])
async def test_a_refused_plan_is_asked_again_only_as_often_as_the_profile_says(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, reasks: int
) -> None:
    raw = _raw()
    # A refusal never spends the count of unusable replies.
    raw["openai_vlm"]["planner"].update(
        repair_attempts=0, fresh_attempts=1, fresh_attempts_after_safety_block=reasks
    )
    resolved = _resolved(raw, tmp_path)
    monkeypatch.setattr(SecretLoader, "load", lambda *_: LoadedSecret(DUMMY))
    refusal = _output("unused")
    refusal["output"][0]["content"] = [{"type": "refusal", "refusal": "offline refusal"}]
    calls = mock_sdk(monkeypatch, [copy.deepcopy(refusal) for _ in range(3)])
    runtime = _runtime(resolved, monkeypatch)
    try:
        result = await runtime.planner.plan(_invocation())
    finally:
        runtime.close()
    outcomes = [attempt.outcome for attempt in result.ledger.planner_attempts]
    assert outcomes == [PlannerAttemptOutcome.SAFETY_BLOCKED] * (1 + reasks)
    assert len(calls) == 1 + reasks
    assert safety_block_stands(result.ledger, trusted_plan_required=False)


@pytest.mark.parametrize("key", ["repair_attempts", "fresh_attempts"])
def test_planner_attempt_limits(key: str) -> None:
    raw = _raw()
    raw["openai_vlm"]["planner"][key] = 0
    settings = RuntimeSettings.model_validate(raw)
    assert settings.openai_vlm is not None and settings.openai_vlm.planner is not None
    assert getattr(settings.openai_vlm.planner, key) == 0
    assert settings.openai_vlm.planner.calls_per_leg == 2
    for invalid in (True, -1, 9):
        raw["openai_vlm"]["planner"][key] = invalid
        with pytest.raises(ValidationError):
            RuntimeSettings.model_validate(raw)
    del raw["openai_vlm"]["planner"][key]
    with pytest.raises(ValidationError, match=key):
        RuntimeSettings.model_validate(raw)


def test_planner_route_profile() -> None:
    raw = _raw()
    raw["openai_vlm"]["wire_api"] = "chat_completions"
    raw["openai_vlm"]["model"] = "offline-alternate"
    raw["openai_vlm"]["capability"]["model_id"] = "offline-alternate"
    raw["vlm_backends"]["luna"]["model_id"] = "offline-alternate"
    raw["generation_pipeline"]["retrieval"]["concept_selection"]["model_id"] = "offline-alternate"
    raw["requirement_planner"]["wire_revision"] = "v16"
    settings = RuntimeSettings.model_validate(raw)
    assert settings.openai_vlm is not None
    assert settings.openai_vlm.model == "offline-alternate"
    assert settings.openai_vlm.wire_api == "chat_completions"
    invocation = _invocation()
    render = _render(settings, invocation)
    assert render.wire_revision == "v16"
    original = invocation.original_prompt.sha256
    admission = CallAdmission(role=PLANNER_STAGE, mode="generate", original_sha256=original)
    identity = JobIdentity(StageBinding(PLANNER_STAGE, "generate"), original)
    request = planner_stage_request(invocation, render, PlannerAttemptKind.NORMAL, identity)
    body, _, _ = OpenAIVlmProvider.prepare(
        request,
        admission,
        settings=settings.openai_vlm,
        codec=PlannerCodec(settings),
        grant=JobGrant(
            mode="generate",
            original_sha256=original,
            roles=(PLANNER_STAGE,),
            parent=None,
            transfers=(),
        ),
    )
    assert body["model"] == "offline-alternate"
    assert body["response_format"]["json_schema"]["strict"]
    assert body["messages"][1]["content"] == render.user_text
    for section, key, value in (
        ("openai_vlm", "planner", None),
        ("openai_vlm", "base_url", "http://localhost/v1"),
        ("policy", "allow_cloud", False),
        ("requirement_planner", "include_source_image", True),
        ("requirement_planner", "edit_fold_check", {"mode": "cross_check", "timeout_seconds": 1.0}),
        ("requirement_planner", "max_attempts", 2),
        ("merged_vlm", "mode", "on"),
        ("vlm_role_backends", "edit_planner", "local_vlm"),
    ):
        invalid = copy.deepcopy(raw)
        invalid[section][key] = value
        with pytest.raises(ValidationError):
            RuntimeSettings.model_validate(invalid)
    raw["vlm_backends"]["luna"]["model_id"] = "unreviewed-model"
    with pytest.raises(ValidationError, match=r"reviewed model|OpenAI.*model"):
        RuntimeSettings.model_validate(raw)


@pytest.mark.asyncio
async def test_generation_and_edit_use_named_planner(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    raw = _raw()
    raw["requirement_planner"]["gemini_call_ledger_path"] = ".tmp/unused-gemini.sqlite3"
    resolved = _resolved(raw, tmp_path)
    monkeypatch.setattr(SecretLoader, "load", lambda *_: LoadedSecret(DUMMY))
    # Selector-shaped responses exercise the real wire refusal in each mode.
    calls = mock_sdk(monkeypatch, [{}, {}, {}, {}])
    runtime = _runtime(resolved, monkeypatch)
    try:
        assert isinstance(runtime.planner._primary, OpenAIRequirementPlannerProvider)
        generation = await plan_generation_prompt(
            runtime.planner,
            request_id="planner-test-job",
            original_prompt=GENERATE,
            allow_cloud=True,
            escalation_job_id="planner-test-job",
        )
        edited = (await runtime.planner.plan(_invocation("edit"))).ledger
    finally:
        runtime.close()
    assert len(calls) == 4
    for ledger in (generation, edited):
        assert all(attempt.provider_id == "openai" for attempt in ledger.planner_attempts)
        assert ledger.planner_attempts[0].outcome is PlannerAttemptOutcome.RESPONSE_FAILURE
        assert ledger.planner_attempts[1].attempt is PlannerAttemptKind.FRESH
    assert all(isinstance(call["input"], str) for call in calls)
    assert "negation_complete" in calls[0]["instructions"]
    assert "negation_evidence" not in calls[2]["instructions"]
    assert resolved.settings.openai_vlm is not None
    spend_ledger = OpenAILedger(
        resolved.project_paths,
        resolved.settings.openai_vlm,
        stage=registered_stage(PLANNER_STAGE, "edit"),
    )
    assert spend_ledger.capacity().remaining_calls == 496


@pytest.mark.asyncio
async def test_planner_consent_and_binding_refuse_before_send(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    resolved = _resolved(_raw(), tmp_path)
    monkeypatch.setattr(SecretLoader, "load", lambda *_: pytest.fail("unexpected credential load"))
    calls = mock_sdk(monkeypatch, [])
    adapter = OpenAIRequirementPlannerProvider(resolved)
    invocation = _invocation()
    prompt = _render(resolved.settings, invocation)
    duplicate = '{"attempt":"repair",' + prompt.user_text[1:]
    duplicate_request = replace(
        prompt,
        user_text=duplicate,
        sha256=_digest(f"{prompt.prompt_revision}\n{prompt.system_text}\n{duplicate}"),
    )
    for job, render in (
        (invocation.model_copy(update={"allow_cloud": False}), prompt),
        (invocation.model_copy(update={"edit_instruction": True}), prompt),
        (invocation, replace(prompt, prompt_revision="foreign")),
        (invocation, replace(prompt, user_text=prompt.user_text.replace("Avoid", "Allow"))),
        (invocation, duplicate_request),
    ):
        with pytest.raises(PlannerProviderError):
            await adapter.complete(invocation=job, prompt=render, attempt=PlannerAttemptKind.NORMAL)
    assert not calls


@pytest.mark.asyncio
@pytest.mark.parametrize("sample", [429, _output('{"stage":1,"stage":2}')])
async def test_probe_captures_only_safe_raw_text_and_never_retries(
    sample: Any, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    resolved = _resolved(_raw(), tmp_path)
    monkeypatch.setattr(SecretLoader, "load", lambda *_: LoadedSecret(DUMMY))
    calls = mock_sdk(monkeypatch, [sample])
    captured: list[str] = []
    invocation = _invocation()
    with pytest.raises(PlannerProviderError):
        await OpenAIRequirementPlannerProvider(resolved).complete(
            invocation=invocation,
            prompt=_render(resolved.settings, invocation),
            attempt=PlannerAttemptKind.NORMAL,
            send_once=True,
            capture_text=captured.append,
        )
    assert len(calls) == 1
    assert captured == ([] if sample == 429 else ['{"stage":1,"stage":2}'])
    assert resolved.settings.openai_vlm is not None
    ledger = OpenAILedger(
        resolved.project_paths,
        resolved.settings.openai_vlm,
        stage=registered_stage(PLANNER_STAGE, "generate"),
    )
    assert ledger.capacity().remaining_calls == 499


@pytest.mark.asyncio
async def test_valid_wire_retains_raw_digest_for_the_local_decoder(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    resolved = _resolved(_raw(), tmp_path)
    monkeypatch.setattr(SecretLoader, "load", lambda *_: LoadedSecret(DUMMY))
    invocation = _invocation()
    prompt = _render(resolved.settings, invocation)
    text = json.dumps(_pad_openai(_inventory_reply(prompt), prompt.response_schema), indent=2)
    calls = mock_sdk(monkeypatch, [_output(text), _output(text)])
    adapter = OpenAIRequirementPlannerProvider(resolved)
    reply = await adapter.complete(
        invocation=invocation, prompt=prompt, attempt=PlannerAttemptKind.NORMAL
    )
    assert reply.content == text and reply.sha256 == _digest(text)
    payload = decode_planner_reply(
        adapter.normalize_reply(json.loads(reply.content), prompt),
        prompt.wire_revision,
        inventories=True,
    )
    assert payload.requirements[0].excerpt == "A canvas"
    assert payload.requirements[0].negation_evidence is not None
    repair = _render(
        resolved.settings,
        invocation,
        attempt=PlannerAttemptKind.REPAIR,
        previous_content=reply.content,
    )
    repaired = await adapter.complete(
        invocation=invocation, prompt=repair, attempt=PlannerAttemptKind.REPAIR
    )
    assert repaired.sha256 == reply.sha256
    assert len(calls) == 2
    assert calls[0]["metadata"]["binding"] != calls[1]["metadata"]["binding"]
    assert json.loads(calls[1]["input"])["previous_output_as_untrusted_json_string"] == text


@pytest.mark.asyncio
@pytest.mark.parametrize("selector_first", [True, False])
async def test_planner_shared_budget(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, selector_first: bool
) -> None:
    resolved = _example_root(tmp_path)
    assert resolved.settings.vlm_role_backends is not None
    assert resolved.settings.vlm_role_backends.edit_planner == "luna"
    assert resolved.settings.vlm_role_backends.concept_select == "luna"
    invocation = _invocation()
    prompt = _render(resolved.settings, invocation)
    reply = _output(json.dumps(_pad_openai(_inventory_reply(prompt), prompt.response_schema)))
    calls = mock_sdk(monkeypatch, [{}, reply] if selector_first else [reply, {}])
    monkeypatch.setattr(SecretLoader, "load", lambda *_: LoadedSecret(DUMMY))
    pipeline = resolved.settings.generation_pipeline
    assert pipeline is not None and pipeline.retrieval.concept_selection is not None
    selection = pipeline.retrieval.concept_selection

    async def select() -> OpenAILedger:
        adapter = route_a_provider_from_registry(resolved, selection)
        assert isinstance(adapter, OpenAIVlmProvider)
        original = invocation.original_prompt.sha256
        assert adapter.admission_refusal(allow_cloud=True, original_prompt_sha256=original) is None
        job_id = invocation.request_id
        identity = adapter.bind_transfers(job_id=job_id, produced={})
        result = await adapter.complete(
            replace(request_for(adapter), identity=identity),
            dict,
            job_id=job_id,
            deadline=asyncio.get_running_loop().time() + 30,
            role_cap=selection.max_calls_per_job,
            seen=ReplyCapture(),
        )
        assert json.loads(result.content)["relations"] == {"C1": "same"}
        return adapter._ledger

    async def plan() -> None:
        runtime = _runtime(resolved, monkeypatch)
        try:
            result = await runtime.planner.plan(invocation)
        finally:
            runtime.close()
        assert is_trusted_generation_ledger(result.ledger)

    if selector_first:
        selector_ledger = await select()
        assert selector_ledger.capacity().remaining_calls == 499
        await plan()
    else:
        await plan()
        selector_ledger = await select()
    planner_ledger = _budget(resolved)
    assert planner_ledger.path == selector_ledger.path
    assert planner_ledger.capacity().remaining_calls == 500 - len(calls) == 498
    assert selector_ledger.capacity().remaining_calls == 498
    assert selector_ledger.reservations(invocation.request_id) == 1
    assert planner_ledger.reservations(invocation.request_id) == 1


def test_joined_window_refuses_unapproved_settings(tmp_path: Path) -> None:
    resolved = _example_root(tmp_path)
    raw = _raw()
    raw["openai_vlm"]["window"]["max_calls_per_job"] = 17
    with pytest.raises(ValidationError, match="linked planning and selection"):
        RuntimeSettings.model_validate(raw)
    raw["openai_vlm"]["window"]["max_calls_per_job"] = 19
    amended = RuntimeSettings.model_validate(raw)
    assert amended.openai_vlm is not None
    with pytest.raises(ValueError, match="approved manifest"):
        amended.openai_vlm.registered(resolved.project_paths)
    selector = raw["generation_pipeline"]["retrieval"]["concept_selection"]
    selector["stage_seconds"] = 1560
    raw["openai_vlm"]["window"]["role_limits"]["concept_select"] = 4
    raw["openai_vlm"]["window"]["max_calls_per_job"] = 20
    with pytest.raises(ValidationError, match="active selector"):
        RuntimeSettings.model_validate(raw)
    selector["max_calls_per_job"] = 4
    amended = RuntimeSettings.model_validate(raw)
    assert amended.openai_vlm is not None
    assert amended.openai_vlm.window.role_limits == {"concept_select": 4, "edit_planner": 6}


def _probe_args(monkeypatch: pytest.MonkeyPatch, root: Path, mode: str, *extra: str) -> None:
    monkeypatch.setattr(openai_planner_probe, "__file__", str(root / "scripts/probe.py"))
    monkeypatch.setattr(
        "sys.argv",
        [
            "probe",
            mode,
            "--config",
            "configs/dev.yaml",
            "--overlay",
            OVERLAY.relative_to(ROOT).as_posix(),
            *extra,
        ],
    )


def test_linked_probe_refuses_before_side_effects(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    _example_root(tmp_path)
    (tmp_path / ".git").write_text("gitdir: fixture", encoding="utf-8")
    output = tmp_path / ".tmp/raw.txt"
    monkeypatch.setattr(SecretLoader, "load", lambda *_: pytest.fail("unexpected credential load"))
    calls = mock_sdk(monkeypatch, [])
    _probe_args(monkeypatch, tmp_path, "--dry-run")
    assert openai_planner_probe.main() == 0
    _probe_args(monkeypatch, tmp_path, "--send-once", "--decision", "1226", "--output", str(output))
    with pytest.raises(SystemExit) as failure:
        openai_planner_probe.main()
    assert failure.value.code == 2
    assert "OpenAI paid sends require the main checkout" in capsys.readouterr().err
    assert not calls and not output.exists() and not (tmp_path / "runs").exists()


def test_main_checkout_probe_sends_once(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    resolved = _example_root(tmp_path)
    (tmp_path / ".git").mkdir()
    output = tmp_path / ".tmp/raw.txt"
    monkeypatch.setattr(SecretLoader, "load", lambda *_: LoadedSecret(DUMMY))
    prompt = _render(resolved.settings, _invocation())
    text = json.dumps(_pad_openai(_inventory_reply(prompt), prompt.response_schema), indent=2)
    calls = mock_sdk(monkeypatch, [_output(text)])
    _probe_args(monkeypatch, tmp_path, "--send-once", "--decision", "1226", "--output", str(output))
    assert openai_planner_probe.main() == 0
    assert output.read_bytes() == text.encode()
    assert _budget(resolved).capacity().remaining_calls == 500 - len(calls) == 499


@pytest.mark.asyncio
async def test_linked_checkout_refuses_both_runtime_roles(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    resolved = _example_root(tmp_path)
    (tmp_path / ".git").write_text("gitdir: fixture", encoding="utf-8")
    monkeypatch.setattr(SecretLoader, "load", lambda *_: pytest.fail("unexpected credential load"))
    calls = mock_sdk(monkeypatch, [])
    pipeline = resolved.settings.generation_pipeline
    assert pipeline is not None and pipeline.retrieval.concept_selection is not None
    with pytest.raises(ProviderSetupError, match="require the main checkout"):
        route_a_provider_from_registry(resolved, pipeline.retrieval.concept_selection)
    invocation = _invocation()
    with pytest.raises(PlannerProviderError) as failure:
        await OpenAIRequirementPlannerProvider(resolved).complete(
            invocation=invocation,
            prompt=_render(resolved.settings, invocation),
            attempt=PlannerAttemptKind.NORMAL,
        )
    assert not failure.value.request_sent
    with pytest.raises(LedgerError, match="require the main checkout"):
        _budget(resolved)
    assert not calls and not (tmp_path / "runs").exists()


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("fault", "transport_count", "outcome"),
    [
        ("timeout", 1, PlannerAttemptOutcome.DEADLINE_EXCEEDED),
        # A refusal ends the plan after one call, as on Gemini and on Claude without a re-ask.
        ("refusal", 1, PlannerAttemptOutcome.SAFETY_BLOCKED),
        ("missing_key", 0, PlannerAttemptOutcome.PROVIDER_FAILURE),
        ("budget", 0, PlannerAttemptOutcome.RATE_LIMITED),
    ],
)
async def test_service_failures_keep_openai_and_meter_http(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    fault: str,
    transport_count: int,
    outcome: PlannerAttemptOutcome,
) -> None:
    raw = _raw()
    if fault == "budget":
        raw["openai_vlm"]["window"]["max_window_usd"] = 0.0001
    resolved = _resolved(raw, tmp_path)

    def load_dummy(*_: Any) -> LoadedSecret:
        if fault == "missing_key":
            raise SecretLoadError()
        return LoadedSecret(DUMMY)

    monkeypatch.setattr(SecretLoader, "load", load_dummy)
    refusal = _output("unused")
    refusal["output"][0]["content"] = [{"type": "refusal", "refusal": "offline refusal"}]
    replies: dict[str, list[Any]] = {
        "timeout": [httpx2.ReadTimeout("offline timeout")],
        "refusal": [refusal, refusal],
        "missing_key": [],
        "budget": [],
    }
    calls = mock_sdk(monkeypatch, replies[fault])
    runtime = _runtime(resolved, monkeypatch)
    try:
        result = await runtime.planner.plan(_invocation())
    finally:
        runtime.close()
    assert not result.fallback_used
    assert not is_trusted_generation_ledger(result.ledger)
    attempts = result.ledger.planner_attempts
    assert {attempt.provider_id for attempt in attempts} == {"openai"}
    assert attempts[0].outcome is outcome
    if fault == "budget":
        assert (
            attempts[0].escalation_failure_code is PlannerEscalationFailureCode.USD_BUDGET_EXHAUSTED
        )
    assert 500 - _budget(resolved).capacity().remaining_calls == len(calls) == transport_count


@pytest.mark.asyncio
@pytest.mark.parametrize("revision", ["v15", "v16"])
@pytest.mark.parametrize(
    "null_field", [None, "negation_complete", "negation_count", "negation_quotes"]
)
async def test_openai_inventory_trust_matches_claude(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    revision: PlannerWireRevision,
    null_field: str | None,
) -> None:
    raw = _raw()
    raw["requirement_planner"]["wire_revision"] = revision
    raw["openai_vlm"]["planner"] = {
        "repair_attempts": 0,
        "fresh_attempts": 0,
        "fresh_attempts_after_safety_block": 0,
    }
    resolved = _resolved(raw, tmp_path)
    invocation = _invocation()
    prompt = _render(resolved.settings, invocation)
    claude_reply = _inventory_reply(prompt)
    assert prompt.inventories
    openai_reply = _pad_openai(claude_reply, prompt.response_schema)
    claude_schema = project_claude_response_schema(prompt.response_schema)
    projected = strict_format(project_openai_planner_schema(prompt.response_schema), PLANNER_STAGE)[
        "schema"
    ]
    if null_field is None:
        _validate_reader_payload(claude_reply, claude_schema)
        _validate_reader_payload(openai_reply, projected)
    else:
        for payload, schema in ((claude_reply, claude_schema), (openai_reply, projected)):
            payload["requirements"][-1][null_field] = None
            with pytest.raises(ValueError):
                _validate_reader_payload(payload, schema)
    text = json.dumps(openai_reply, indent=2)
    calls = mock_sdk(monkeypatch, [_output(text)])
    monkeypatch.setattr(SecretLoader, "load", lambda *_: LoadedSecret(DUMMY))
    runtime = _runtime(resolved, monkeypatch)
    try:
        openai_result = await runtime.planner.plan(invocation)
    finally:
        runtime.close()
    claude: RequirementPlannerService = make_requirement_planner_service(
        primary=LabelledClaudeDouble([json.dumps(claude_reply)]),
        include_source_image=False,
        wire_revision=revision,
        max_attempts=1,
        local_attempts=1,
        primary_repair_attempts=0,
        language_fields_mode="required",
        language_fields_max_quote_characters=64,
        scoped_generation=PlannerCodec(resolved.settings).scope,
        predicate_generation=True,
    )
    claude_result = await claude.plan(invocation)
    assert len(calls) == 1
    assert calls[0]["text"]["format"]["schema"] == projected
    attempt = openai_result.ledger.planner_attempts[0]
    assert attempt.response_sha256 == (_digest(text) if null_field is None else None)
    assert is_trusted_generation_ledger(openai_result.ledger) == (null_field is None)
    assert is_trusted_generation_ledger(claude_result.ledger) == (null_field is None)
    if null_field is None:
        checked = openai_result.ledger.language_fields
        assert checked is not None and checked == claude_result.ledger.language_fields
        evidence = checked.items[-1].negation_evidence
        start = GENERATE.index("not")
        assert evidence is not None
        assert evidence.complete and evidence.count == 1 and evidence.spans == ((start, start + 3),)
