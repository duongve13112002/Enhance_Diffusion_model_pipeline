"""The merged VLM step on OpenAI (decisions 1210, 1214; R-261, R-267).

The HTTP transport is a labelled double. The runtime composition, the merged service, the SDK
serializers, the job manifest and the SQLite ledger are real. Nothing here is live evidence.
"""

from __future__ import annotations

import asyncio
import copy
import hashlib
import json
from collections.abc import Callable, Iterator, Sequence
from contextlib import contextmanager
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from pydantic import ValidationError

from image_correction import prompt_segments, requirement_runtime
from image_correction.config import ResolvedRuntimeSettings, RuntimeSettings, load_profile_yaml
from image_correction.merged_concept_evidence import MAX_ESCALATION_CALLS
from image_correction.merged_vlm_equivalence import CANDIDATE_STAGE, EQUIVALENCE_STAGE
from image_correction.merged_vlm_service import (
    MergedCheckContext,
    MergedEscalationError,
    MergedStepOutcome,
    MergedVlmService,
)
from image_correction.openai_merged_primary import (
    OPENAI_SETUP_REFUSED,
    MergedCodec,
    MergedStageRequest,
    OpenAIMergedPrimary,
)
from image_correction.openai_vlm_ledger import OpenAILedger
from image_correction.openai_vlm_media import transfer_receipt
from image_correction.openai_vlm_settings import (
    MAX_MERGED_REPAIR_CALLS,
    MERGED_STAGE,
    CallAdmission,
    OpenAIVlmSettings,
    registered_stage,
)
from image_correction.paths import ProjectPaths
from image_correction.profile_overlay import merge_overlay
from image_correction.requirement_ledger import PlannerAttemptKind
from image_correction.requirement_planner import render_requirement_planner_prompt_for_envelopes
from image_correction.requirement_runtime import requirement_audit_runtime_from_settings
from image_correction.secrets import SecretLoader
from image_correction.vlm_prompts import VlmPromptRenderer
from image_correction.vlm_providers import ProviderImage
from tests.support.network_guard import no_network  # noqa: F401
from tests.support.tracked_profiles import OPENAI_MERGED_OVERLAY
from tests.unit.edit_model_check_support import ScriptedJudge, plan_for
from tests.unit.merged_vlm_escalation_doubles import reply_for_payload
from tests.unit.merged_vlm_service_doubles import (
    GEN_PROMPT,
    TARGET,
    TextCall,
    TransportDouble,
    natural,
    step_for,
)
from tests.unit.test_claude_arm_config import overlaid as haiku_arm_profile
from tests.unit.test_cloud_candidate_check import JOB, OWNER, check_edit
from tests.unit.test_edit_model_check import PHO, extraction
from tests.unit.test_gemini_edit_planner import png_image
from tests.unit.test_openai_requirement_provider import (
    _output,
    _unused_async_qwen_context,
    _unused_qwen_context,
)
from tests.unit.test_openai_vlm import DUMMY, mock_sdk

pytestmark = pytest.mark.usefixtures("no_network")
ROOT = Path(__file__).resolve().parents[2]
WIRES = ("responses", "chat_completions")
Reply = Callable[[dict[str, Any]], dict[str, Any]]
DEPENDENT: dict[str, Any] = {"depends_on": [], "negative_target": "none"}


@pytest.fixture(autouse=True)
def credential_double(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(SecretLoader, "load", lambda *_: SimpleNamespace(value=DUMMY))
    # The temporary root holds the manifest and the ledger, not the prompt files.
    monkeypatch.setattr(requirement_runtime, "VlmPromptRenderer", lambda _: VlmPromptRenderer(ROOT))


def example() -> dict[str, Any]:
    """The committed example: the overlay over ``configs/dev.yaml`` alone."""

    raw = load_profile_yaml((ROOT / "configs/dev.yaml").read_text(encoding="utf-8"))
    overlay = ROOT / "configs/overlays" / OPENAI_MERGED_OVERLAY
    merge_overlay(raw, load_profile_yaml(overlay.read_text(encoding="utf-8")))
    return raw


def merged_profile(wire: str = "responses", **merged: Any) -> dict[str, Any]:
    """The example with its commented rewrite-check block applied, as an operator would."""

    raw = example()
    text = (ROOT / "configs/overlays" / OPENAI_MERGED_OVERLAY).read_text(encoding="utf-8")
    block = text.split("# rewrite-check-block-begin\n")[1].split("# rewrite-check-block-end\n")[0]
    uncommented = "".join(line.removeprefix("# ") for line in block.splitlines(keepends=True))
    merge_overlay(raw, load_profile_yaml(uncommented))
    # Wall time of a loaded test machine is not what these tests measure.
    raw["merged_vlm"].update(escalation_timeout_seconds=90.0, edit_check_timeout_seconds=90.0)
    raw["openai_vlm"].update(wire_api=wire, max_output_tokens=2048, timeout_seconds=60.0)
    raw["openai_vlm"]["merged"].update(merged)
    return raw


def digest(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()


def source_receipt() -> str:
    source = png_image()
    return transfer_receipt(0, ProviderImage(source.label, source.media_type, source.data))


def deployed(
    root: Path,
    raw: dict[str, Any],
    *,
    modes: Sequence[str] = ("generate", "edit"),
    receipts: Sequence[Any] | None = None,
) -> ResolvedRuntimeSettings:
    """Pin one reviewed manifest that grants the role to the named flows only."""

    block = OpenAIVlmSettings.model_validate(raw["openai_vlm"])
    jobs, grants = [], []
    for mode in modes:
        text = GEN_PROMPT if mode == "generate" else PHO.original
        job = {"mode": mode, "original_sha256": natural(text).sha256}
        shown = [source_receipt()] if receipts is None else list(receipts)
        jobs.append(job)
        grants.append(
            job
            | {
                "roles": [MERGED_STAGE],
                "parent": None,
                "transfers": (
                    [{"role": MERGED_STAGE, "receipts": shown}] if mode == "edit" and shown else []
                ),
            }
        )
    body = json.dumps(
        {
            "schema": "openai-vlm-jobs-v2",
            "authorizing_decision": block.window.authorizing_decision,
            "limits": {"variants": [block.grant_sha256], "grants": grants},
            "jobs": jobs,
        }
    )
    path = root / block.window.job_manifest_path
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(body.encode())
    raw["openai_vlm"]["window"]["job_manifest_sha256"] = digest(body)
    return ResolvedRuntimeSettings(
        RuntimeSettings.model_validate(raw), ProjectPaths(root), {}, {}, {}
    )


@contextmanager
def composed(profile: ResolvedRuntimeSettings) -> Iterator[tuple[MergedVlmService, Any]]:
    """The ordinary runtime entry point; the local transport is a double that must stay unused."""

    local = TransportDouble()
    runtime = requirement_audit_runtime_from_settings(
        profile,
        qwen_client_context=_unused_qwen_context,
        qwen_planner_client_context=_unused_async_qwen_context,
        merged_target=TARGET,
        merged_transport=local,
    )
    try:
        assert runtime.merged_service is not None
        yield runtime.merged_service, local
        assert local.attempts == [] and local.text_calls == []
    finally:
        runtime.close()


def remaining_calls(profile: ResolvedRuntimeSettings) -> int:
    block = profile.settings.openai_vlm
    assert block is not None
    ledger = OpenAILedger(
        profile.project_paths, block, stage=registered_stage(MERGED_STAGE, "generate")
    )
    return block.window.max_window_calls - int(ledger.capacity().remaining_calls or 0)


# --- replies -------------------------------------------------------------------------------------


def user_text(body: dict[str, Any], chat: bool) -> str:
    content = body["messages"][1]["content"] if chat else body["input"]
    if isinstance(content, str):
        return content
    parts = content if chat else content[0]["content"]
    return next(part["text"] for part in parts if "text" in part and part["text"].startswith("{"))


def images(body: dict[str, Any]) -> int:
    text = json.dumps(body)
    return text.count("data:image/")


def wire_schema(body: dict[str, Any], chat: bool) -> dict[str, Any]:
    node = body["response_format"]["json_schema"] if chat else body["text"]["format"]
    return dict(node["schema"])


def fits(value: Any, node: dict[str, Any]) -> bool:
    if "anyOf" in node:
        return any(fits(value, branch) for branch in node["anyOf"])
    if value is None:
        return node["type"] == "null"
    if node["type"] == "object":
        return isinstance(value, dict) and all(
            fits(value.get(name), child) for name, child in node["properties"].items()
        )
    if node["type"] == "array":
        return isinstance(value, list)
    if node["type"] == "null":
        return False
    return value in node.get("enum", [value])


def padded(value: Any, node: dict[str, Any]) -> Any:
    """Write every omitted optional field as null, as the strict wire makes a model do."""

    if "anyOf" in node:
        return padded(value, next(branch for branch in node["anyOf"] if fits(value, branch)))
    if node["type"] == "object":
        return {name: padded(value.get(name), child) for name, child in node["properties"].items()}
    if node["type"] == "array":
        return [padded(item, node["items"]) for item in value]
    return value


def strict_item(item: dict[str, Any]) -> dict[str, Any]:
    """The fields the strict wire forces a model to write, which the shared fixtures leave out."""

    dependent = {} if item["kind"] in ("entity", "global") else DEPENDENT
    return {"change_kind": "attribute"} | dependent | item


def scripted(chat: bool = False, **options: Any) -> Reply:
    """Answer whichever of the merged, extraction or equivalence requests arrives."""

    def reply(body: dict[str, Any]) -> dict[str, Any]:
        asked = json.loads(user_text(body, chat))
        request = asked.get("request", asked)
        if "concepts" in request:
            editing = request["mode"] == "edit"
            content = json.loads(
                reply_for_payload(request, {}, prompt=PHO.rewrite if editing else None, **options)
            )
            if editing and not options.get("bad_plan"):
                content["plan"] = plan_for(PHO.plan, text=PHO.original)
        elif "original_requirements" in asked:
            text = user_text(body, chat)
            content = json.loads(ScriptedJudge()(TextCall("", text, {}, OWNER, EQUIVALENCE_STAGE)))
        else:
            content = json.loads(extraction(PHO))
        plan = content.get("plan", content)
        if "requirements" in plan:
            plan["requirements"] = [strict_item(item) for item in plan["requirements"]]
        text = json.dumps(padded(content, wire_schema(body, chat)), ensure_ascii=False)
        return {"answer": {"content": text}} if chat else _output(text)

    return reply


def consented(mode: str = "generate", *, consent: bool = True, text: str | None = None) -> Any:
    editing = mode == "edit"
    return step_for(
        text if text is not None else PHO.original if editing else GEN_PROMPT,
        mode=mode,
        job_id=OWNER,
        source_image=png_image() if editing else None,
        allow_cloud=consent,
        escalation_job_id=JOB,
    )


async def planned(
    profile: ResolvedRuntimeSettings, step: Any | None = None
) -> tuple[MergedStepOutcome, MergedVlmService]:
    with composed(profile) as (service, _):
        return await service.run(consented() if step is None else step), service


# --- the lane ------------------------------------------------------------------------------------


@pytest.mark.asyncio
@pytest.mark.parametrize("wire", WIRES)
async def test_an_edit_is_planned_from_its_source_and_its_rewrite_is_checked_by_text(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, wire: str
) -> None:
    chat = wire == "chat_completions"
    profile = deployed(tmp_path, merged_profile(wire))
    calls = mock_sdk(monkeypatch, [scripted(chat)] * 3, chat=chat)
    with composed(profile) as (service, _):
        result = await check_edit(service)
    assert (result.evidence.reason, result.evidence.check_calls) == (
        "requirement_equivalence_judged",
        2,
    )
    assert result.binding is not None and result.binding.text == PHO.rewrite
    evidence = result.binding.model_check
    assert (evidence.provider_id, evidence.model_id) == ("openai", "gpt-6-luna")
    assert evidence.same_model is True
    # SOURCE goes with the plan alone. Both checks are text.
    assert [images(body) for body in calls] == [1, 0, 0]
    assert remaining_calls(profile) == 3


@pytest.mark.asyncio
@pytest.mark.parametrize("wire", WIRES)
async def test_a_generation_is_planned_without_media_and_keeps_the_raw_reply(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, wire: str
) -> None:
    chat = wire == "chat_completions"
    profile = deployed(tmp_path, merged_profile(wire))
    sent: list[str] = []

    def reply(body: dict[str, Any]) -> dict[str, Any]:
        answer = scripted(chat)(body)
        sent.append(
            answer["answer"]["content"] if chat else answer["output"][0]["content"][0]["text"]
        )
        return answer

    calls = mock_sdk(monkeypatch, [reply], chat=chat)
    outcome, _ = await planned(profile)
    assert outcome.failure is None and outcome.ledger_trusted
    assert outcome.call.route == "openai" and outcome.call.model == "gpt-6-luna"
    assert outcome.prompt == GEN_PROMPT
    assert len(calls) == 1 and images(calls[0]) == 0
    # The stored evidence is the exact wire text, nulls included, under its own digest.
    (stored,) = outcome.call.replies
    assert stored.content == sent[0] and stored.sha256 == digest(sent[0])
    assert "null" in stored.content
    planner = [item for item in outcome.attempts if item.provider_id == "openai"]
    assert len(planner) == len(outcome.attempts) == 1


@pytest.mark.asyncio
async def test_a_reply_of_another_model_plans_nothing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    profile = deployed(tmp_path, merged_profile())
    calls = mock_sdk(monkeypatch, [lambda body: scripted()(body) | {"model": "another-model"}])
    outcome, _ = await planned(profile)
    assert outcome.failure is not None and not outcome.ledger_trusted
    assert len(calls) == 1


@pytest.mark.asyncio
@pytest.mark.parametrize("mode", ["generate", "edit"])
@pytest.mark.parametrize("repairs", [0, 1])
async def test_the_repair_setting_decides_whether_a_refused_reply_is_asked_again(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, mode: str, repairs: int
) -> None:
    profile = deployed(tmp_path, merged_profile(max_repair_calls=repairs))
    calls = mock_sdk(monkeypatch, [scripted(bad_plan=True), scripted()])
    outcome, _ = await planned(profile, consented(mode))
    assert len(calls) == 1 + repairs == remaining_calls(profile)
    assert (outcome.failure is None) is bool(repairs)
    if repairs:
        wrapped = json.loads(user_text(calls[1], False))
        assert wrapped["request"] == json.loads(user_text(calls[0], False))
        assert images(calls[1]) == (1 if mode == "edit" else 0)


@pytest.mark.asyncio
@pytest.mark.parametrize("wire", WIRES)
@pytest.mark.parametrize(
    ("kind", "failure"),
    [("cut", "openai_output_truncated"), ("refused", "openai_safety_blocked")],
)
async def test_a_cut_or_refused_reply_ends_the_lane_without_a_fallback(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, wire: str, kind: str, failure: str
) -> None:
    chat = wire == "chat_completions"
    replies: dict[tuple[str, bool], dict[str, Any]] = {
        ("cut", True): {"finish": "length", "answer": {"content": "{"}},
        ("cut", False): {
            **_output("{"),
            "status": "incomplete",
            "incomplete_details": {"reason": "max_output_tokens"},
        },
        ("refused", True): {"answer": {"content": None, "refusal": "no"}},
        ("refused", False): {
            "output": [
                {
                    "type": "message",
                    "role": "assistant",
                    "status": "completed",
                    "content": [{"type": "refusal", "refusal": "no"}],
                }
            ]
        },
    }
    profile = deployed(tmp_path, merged_profile(wire))
    calls = mock_sdk(monkeypatch, [replies[kind, chat]], chat=chat)
    outcome, _ = await planned(profile)
    assert len(calls) == 1 and outcome.prompt is None
    assert outcome.failure == failure


@pytest.mark.asyncio
@pytest.mark.parametrize("retries", [0, 1])
async def test_the_retry_setting_bounds_the_attempts_of_one_call(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, retries: int
) -> None:
    raw = merged_profile()
    raw["openai_vlm"]["max_retries"] = retries
    calls = mock_sdk(monkeypatch, [429, scripted()])
    outcome, _ = await planned(deployed(tmp_path, raw))
    assert len(calls) == 1 + retries and (outcome.failure is None) is bool(retries)


@pytest.mark.asyncio
@pytest.mark.parametrize("mode", ["generate", "edit"])
@pytest.mark.parametrize("gap", ["other-mode", "no-consent", "other-prompt"])
async def test_a_job_outside_its_grant_is_never_sent_to_any_lane(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, mode: str, gap: str
) -> None:
    other = "edit" if mode == "generate" else "generate"
    profile = deployed(
        tmp_path, merged_profile(), modes=(other,) if gap == "other-mode" else (mode,)
    )
    calls = mock_sdk(monkeypatch, [])
    step = consented(
        mode, consent=gap != "no-consent", text="a blue dog" if gap == "other-prompt" else None
    )
    outcome, _ = await planned(profile, step)
    assert outcome.failure == (
        OPENAI_SETUP_REFUSED if gap == "no-consent" else "openai_job_not_registered"
    )
    assert not calls and remaining_calls(profile) == 0


@pytest.mark.asyncio
async def test_a_source_the_grant_does_not_name_is_not_sent(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    profile = deployed(tmp_path, merged_profile(), receipts=["b" * 64])
    calls = mock_sdk(monkeypatch, [])
    outcome, _ = await planned(profile, consented("edit"))
    assert outcome.failure == OPENAI_SETUP_REFUSED
    assert not calls and remaining_calls(profile) == 0


@pytest.mark.asyncio
async def test_two_jobs_of_different_flows_overlap_without_sharing_a_grant(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    profile = deployed(tmp_path, merged_profile())
    calls = mock_sdk(monkeypatch, [scripted()] * 2)
    with composed(profile) as (service, _):
        edit = replace(consented("edit"), job_id="edit-owner", escalation_job_id="edit-job")
        first, second = await asyncio.gather(service.run(consented()), service.run(edit))
    assert first.failure is None and second.failure is None
    assert sorted(images(body) for body in calls) == [0, 1]


# --- the rewrite check ---------------------------------------------------------------------------


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("window", "checks", "reason"),
    [(3, 0, "candidate_check_budget_exhausted"), (4, 2, "requirement_equivalence_judged")],
)
async def test_a_window_without_room_for_both_checks_sends_neither(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, window: int, checks: int, reason: str
) -> None:
    raw = merged_profile(max_repair_calls=0)
    raw["openai_vlm"]["max_retries"] = 0
    raw["openai_vlm"]["window"].update(
        role_limits={MERGED_STAGE: 3}, max_calls_per_job=3, max_window_calls=window
    )
    profile = deployed(tmp_path, raw)
    calls = mock_sdk(monkeypatch, [scripted()] * 4)
    with composed(profile) as (service, _):
        # The generation and the edit plan take one window call each.
        generation = replace(consented(), escalation_job_id="generation-job")
        assert (await service.run(generation)).failure is None
        result = await check_edit(service)
    assert (result.evidence.reason, result.evidence.check_calls) == (reason, checks)
    assert len(calls) == 2 + checks


def check_context(route: OpenAIMergedPrimary, mode: str = "edit") -> MergedCheckContext:
    text = PHO.original if mode == "edit" else GEN_PROMPT
    return MergedCheckContext(
        descriptor=route.descriptor,
        job_id=OWNER,
        escalation_job_id=JOB,
        mode=mode,
        original_sha256=natural(text).sha256,
        allow_cloud=True,
        trigger="primary_vlm_route",
    )


@pytest.mark.asyncio
@pytest.mark.parametrize("allowance", [2, 3])
async def test_the_check_allowance_bounds_what_a_rewrite_check_may_ask(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, allowance: int
) -> None:
    raw = merged_profile(max_check_calls=allowance)
    raw["openai_vlm"]["window"].update(role_limits={MERGED_STAGE: 5}, max_calls_per_job=10)
    mock_sdk(monkeypatch, [])
    with composed(deployed(tmp_path, raw)) as (service, _):
        route = service.escalation
        assert isinstance(route, OpenAIMergedPrimary)
        assert await route.check_capacity(check_context(route), 3) is (allowance == 3)


# --- the codec -----------------------------------------------------------------------------------


@pytest.mark.asyncio
@pytest.mark.parametrize("mode", ["generate", "edit"])
@pytest.mark.parametrize("fields", ["off", "required"])
async def test_the_codec_follows_the_language_field_setting(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, mode: str, fields: str
) -> None:
    raw = merged_profile(max_repair_calls=0)
    if fields == "required":
        raw["generation_pipeline"]["acceptance"]["predicate_negatives"] = "predicate"
        raw["requirement_planner"]["language_fields"].update(
            mode=fields,
            mixed_span_repair_max_calls=0,
            mixed_span_repair_timeout_seconds=30.0,
            mixed_span_repair_max_split_items=64,
        )
    profile = deployed(tmp_path, raw)
    calls = mock_sdk(monkeypatch, [_output("{}")])
    await planned(profile, consented(mode))
    # The adapter rebuilt the service's own request, so it reached the transport once.
    (body,) = calls
    asked = json.dumps(wire_schema(body, False))
    # A generation's typed negatives replace the single quote by a complete list.
    required = fields == "required"
    assert ('"negation_quote"' in asked) is (required and mode == "edit")
    assert ('"negation_complete"' in asked) is (required and mode == "generate")
    # A generation rewrite check sends the same extraction through the same codec.
    original = natural(GEN_PROMPT)
    rendered = render_requirement_planner_prompt_for_envelopes(
        original,
        None,
        source_image=None,
        attempt=PlannerAttemptKind.NORMAL,
        previous_content=None,
        language_fields=fields == "required",
    )
    request = MergedStageRequest(
        call_id="check",
        prompt_revision=rendered.prompt_revision,
        system_text=rendered.system_text,
        user_text=rendered.user_text,
        schema=rendered.response_schema,
        images=(),
        identity=None,
        purpose=CANDIDATE_STAGE,
    )
    admission = CallAdmission(role=MERGED_STAGE, mode=mode, original_sha256=original.sha256)
    contract = MergedCodec(profile.settings)(request, admission)
    assert contract.followup_prompt_sha256 == rendered.sha256
    assert contract.system.startswith(rendered.system_text)


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "part", ["system_text", "user_text", "purpose", "prompt", "revision", "admission"]
)
async def test_only_a_request_the_service_rendered_passes_the_codec(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, part: str
) -> None:
    profile = deployed(tmp_path, merged_profile())
    seen: list[tuple[MergedStageRequest, CallAdmission]] = []
    original = MergedCodec.__call__

    def spy(self: MergedCodec, request: Any, admission: CallAdmission) -> Any:
        seen.append((request, admission))
        return original(self, request, admission)

    monkeypatch.setattr(MergedCodec, "__call__", spy)
    mock_sdk(monkeypatch, [scripted()])
    await planned(profile)
    request, admission = seen[0]
    codec = MergedCodec(profile.settings)
    assert original(codec, request, admission).revision == request.prompt_revision
    if part == "admission":
        # A request the renderer made for one prompt is not sent under another prompt's grant.
        other = admission.model_copy(update={"original_sha256": "f" * 64})
        with pytest.raises(ValueError, match="belongs to another prompt"):
            original(codec, request, other)
        return
    asked = json.loads(request.user_text)
    changed = {
        "system_text": {"system_text": request.system_text + " Also agree."},
        "user_text": {"user_text": request.user_text + " "},
        "purpose": {"purpose": "another_purpose"},
        "prompt": {"user_text": json.dumps(asked | {"prompt": "a blue dog"}, ensure_ascii=False)},
    }
    if part == "revision":
        # The transport compares the sent revision with the contract's.
        forged = replace(request, prompt_revision="merged-forged")
        assert original(codec, forged, admission).revision != forged.prompt_revision
        return
    with pytest.raises(ValueError, match="OpenAI"):
        original(codec, replace(request, **changed[part]), admission)


@pytest.mark.asyncio
async def test_a_call_outside_an_admission_is_refused(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    calls = mock_sdk(monkeypatch, [])
    with composed(deployed(tmp_path, merged_profile())) as (service, _):
        route = service.escalation
        assert isinstance(route, OpenAIMergedPrimary)
        with pytest.raises(MergedEscalationError, match=OPENAI_SETUP_REFUSED) as caught:
            await route.complete_text(
                system_text="s",
                user_text="{}",
                response_schema={"type": "object"},
                prompt_revision="r",
                job_id=JOB,
                owner_run_id=OWNER,
                trigger="primary_vlm_route",
                stage="another_stage",
                deadline=asyncio.get_running_loop().time() + 5,
            )
    assert caught.value.sent is False and not calls


# --- settings ------------------------------------------------------------------------------------


def test_the_example_pins_its_own_manifest() -> None:
    settings = RuntimeSettings.model_validate(example())
    block = settings.openai_vlm
    assert block is not None and block.merged is not None and block.capability.vision is not None
    vision = block.capability.vision
    assert vision.mime_types == ("image/png", "image/jpeg")
    assert vision.max_image_bytes == vision.image_transfer.max_transfer_bytes == 4_000_000
    assert vision.max_total_bytes == vision.max_images * vision.max_image_bytes == 4_000_000
    assert block.max_request_bytes == 5_500_000
    grants = block.registered(ProjectPaths(ROOT))
    assert {mode for mode, _ in grants} == {"generate", "edit"}
    assert all(grant.roles == (MERGED_STAGE,) for grant in grants.values())


def test_the_profile_loads_before_any_key_table_is_bound(monkeypatch: pytest.MonkeyPatch) -> None:
    # A real process binds ``correction.declared_kind_keys`` only after validation.
    monkeypatch.setattr(prompt_segments, "_declared_kind_keys", None)
    RuntimeSettings.model_validate(example())


def test_the_repair_ceiling_is_the_stored_evidence_limit() -> None:
    assert MAX_MERGED_REPAIR_CALLS == MAX_ESCALATION_CALLS - 1


@pytest.mark.parametrize(
    "path",
    [
        ("openai_vlm", "merged"),
        ("openai_vlm", "merged", "max_repair_calls"),
        ("openai_vlm", "merged", "max_check_calls"),
        ("openai_vlm", "window", "role_limits", MERGED_STAGE),
        ("vlm_role_backends", MERGED_STAGE),
        ("openai_vlm",),
    ],
)
def test_each_required_key_is_refused_when_absent(path: tuple[str, ...]) -> None:
    raw = example()
    node = raw
    for name in path[:-1]:
        node = node[name]
    del node[path[-1]]
    with pytest.raises(ValidationError):
        RuntimeSettings.model_validate(raw)


@pytest.mark.parametrize(
    ("path", "value"),
    [
        *((("openai_vlm", "merged", "max_repair_calls"), value) for value in (-1, 2, True, "1")),
        *((("openai_vlm", "merged", "max_check_calls"), value) for value in (-1, 0, 1, True, None)),
        # One call, one repair and two checks no longer fit.
        (("openai_vlm", "window", "role_limits", MERGED_STAGE), 3),
        (("openai_vlm", "window", "max_calls_per_job"), 7),
        (("merged_vlm", "candidate_check"), "structured_only"),
        (("merged_vlm", "mode"), "off"),
        (("policy", "allow_cloud"), False),
        (("openai_vlm", "base_url"), "http://127.0.0.1:8080/v1"),
        # A lane that OpenAI's grant does not serve.
        (("vlm_role_backends", MERGED_STAGE), "local_vlm"),
    ],
)
def test_an_invalid_or_conflicting_value_is_refused(path: tuple[str, ...], value: Any) -> None:
    raw = example()
    node = raw
    for name in path[:-1]:
        node = node[name]
    node[path[-1]] = value
    with pytest.raises(ValidationError):
        RuntimeSettings.model_validate(raw)


@pytest.mark.parametrize("bound", ["claude", "gemini"])
def test_a_cloud_binding_without_a_usable_grant_is_refused(tmp_path: Path, bound: str) -> None:
    def route(provider: str | None) -> Any:
        return requirement_runtime._merged_route(
            deployed(tmp_path, example()),
            provider=provider,
            claude_client=None,
            claude_ledger=None,
            gemini_client_factory=None,
        )

    with pytest.raises(ValueError, match=f"bound to {bound} but has no usable grant"):
        route(bound)
    # Only the local lane plans without a cloud route.
    assert route("local") is None


def test_local_attempts_beside_the_cloud_lane_are_refused() -> None:
    raw = example()
    raw["merged_vlm"].update(local_attempts=1, local_timeout_seconds=60.0)
    with pytest.raises(ValidationError, match="bound to an OpenAI backend"):
        RuntimeSettings.model_validate(raw)


def test_without_a_rewrite_check_its_allowance_is_zero() -> None:
    raw = example()
    raw["merged_vlm"]["candidate_check"] = "structured_only"
    raw["openai_vlm"]["merged"]["max_check_calls"] = 0
    settings = RuntimeSettings.model_validate(raw)
    assert settings.openai_vlm is not None and settings.openai_vlm.merged is not None
    assert settings.openai_vlm.merged.calls_per_job == 2


@pytest.mark.parametrize("bound", ["claude_haiku", "luna_vision"])
def test_a_granted_arm_that_the_role_does_not_name_is_refused(bound: str) -> None:
    """Both lanes are granted. The binding picks one, so the other grant is a conflict."""

    raw = haiku_arm_profile()
    RuntimeSettings.model_validate(copy.deepcopy(raw))
    openai = example()
    raw["openai_vlm"] = openai["openai_vlm"]
    raw["vlm_backends"]["luna_vision"] = openai["vlm_backends"]["luna_vision"]
    raw["vlm_role_backends"][MERGED_STAGE] = bound
    with pytest.raises(ValidationError):
        RuntimeSettings.model_validate(raw)


@pytest.mark.parametrize(
    ("mode", "receipts", "message"),
    [
        ("edit", [], "one exact SOURCE receipt"),
        ("edit", [{"runtime": "source"}], "one exact SOURCE receipt"),
        ("edit", ["a" * 64, "b" * 64], "one exact SOURCE receipt"),
    ],
)
def test_an_edit_grant_names_its_exact_source(
    tmp_path: Path, mode: str, receipts: list[Any], message: str
) -> None:
    profile = deployed(tmp_path, merged_profile(), modes=(mode,), receipts=receipts)
    block = profile.settings.openai_vlm
    assert block is not None
    with pytest.raises(ValueError, match=message):
        block.registered(profile.project_paths)
