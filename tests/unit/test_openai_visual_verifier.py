"""Offline verifier contracts with the real SDK serializer and shared SQLite ledger."""

from __future__ import annotations

import asyncio
import base64
import hashlib
import json
import shutil
import threading
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace
from typing import Any, Final, Literal

import httpx2
import pytest
from hypothesis import given
from hypothesis import settings as hypothesis_settings
from hypothesis import strategies as st
from pydantic import ValidationError

from image_correction.config import ResolvedRuntimeSettings, RuntimeSettings
from image_correction.correction_pipeline import (
    CorrectionPipeline,
    CorrectionPipelineInput,
    PipelineStatus,
    SupportStatus,
)
from image_correction.deterministic_composite import (
    NATIVE_ONLY_PRESERVATION,
    PreservationStrategyName,
)
from image_correction.editor_contracts import ImageRole
from image_correction.editor_projection import editor_requirements, preservation_bindings
from image_correction.generation_verifier_route import OpenAIGenerationVerifierSource
from image_correction.image_transfer import ImageTransferLog
from image_correction.immutables import deep_thaw
from image_correction.openai_visual_verifier import (
    OpenAIVisualTransport,
    VerifierRole,
    _observation_schema,
    _validate,
)
from image_correction.openai_vlm_ledger import OpenAILedger, maximum_cost
from image_correction.openai_vlm_provider import transfer_receipt
from image_correction.openai_vlm_settings import (
    OpenAIVlmSettings,
    StageIdentity,
    load_codec,
    strict_format,
)
from image_correction.paths import ProjectPaths
from image_correction.secrets import SecretLoader
from image_correction.verification_contracts import FrozenPreservationGoal, FrozenRequirement
from image_correction.visual_composition import (
    VisualEvidenceStore,
    build_visual_verification_request,
    visual_pipeline_verifier_from_settings,
    visual_verifier_settings_from_runtime,
)
from image_correction.visual_verifier import (
    GenerationVerificationRequest,
    VisualVerificationRequest,
    VisualVerificationUnverifiedError,
    VisualVerifier,
    VisualVerifierError,
    generation_prompt_sha256,
    observation_prompt,
)
from image_correction.vlm_providers import ProviderImage
from tests.support.network_guard import no_network  # noqa: F401
from tests.unit.test_openai_vlm import DUMMY, mock_sdk, profile, wire_reply
from tests.unit.test_visual_composition import _editor_inputs, _review_bundle
from tests.unit.test_visual_verifier import verification_request

pytestmark = pytest.mark.usefixtures("no_network")
ROOT = Path(__file__).parents[2]
EDIT: Final = "edit_verifier"
GENERATE: Final = "generation_verifier"
JOB = "offline-picture-job"
MODEL = "gpt-6-luna"


def raw_profile(*, edit: bool = True, generate: bool = True, chat: bool = True) -> dict[str, Any]:
    raw = profile()
    baseline = RuntimeSettings.model_validate(raw)
    pipeline = baseline.generation_pipeline
    assert pipeline is not None
    block = raw["openai_vlm"]
    block["wire_api"] = "chat_completions" if chat else "responses"
    block["capability"]["vision"] = {
        "detail": "low",
        "mime_types": ["image/png"],
        "max_images": 2,
        "max_image_bytes": 2048,
        "max_total_bytes": 4096,
        "patch_edge_pixels": 32,
        "max_patches": 1024,
        "max_text_bytes": 32000,
        "image_transfer": {
            "max_transfer_bytes": 2048,
            "max_edge_px": 1024,
            "min_edge_px": 16,
            "max_aspect_error": 0.01,
        },
    }
    block["window"]["job_manifest_path"] = "configs/picture-jobs.json"
    block["window"]["max_window_usd"] = 130.0
    limits = block["window"]["role_limits"]
    raw["vlm_backends"]["picture"] = {
        "provider": "openai",
        "model_id": MODEL,
        "connection": None,
        "capabilities": {"image_input": True, "max_images": 2, "structured_output": "json_schema"},
    }
    raw["verification"]["attesting_providers"] = ["local", "openai"]
    count = raw["count_verification"]
    count.update(route="none", relative_count={"method": "unverified"})
    for key in ("use", "qualification", "local_vlm", "sam"):
        count.pop(key, None)
    for key in ("count", "sam_concept"):
        raw["vlm_role_backends"].pop(key, None)
    if edit:
        raw["verification"].update(provider_id="openai", model_id=MODEL)
        raw["vlm_role_backends"][EDIT] = "picture"
        limits[EDIT] = baseline.execution.max_edit_rounds
        block["edit_verifier"] = {"reference_media": "source_candidate_only"}
    if generate:
        raw["vlm_role_backends"][GENERATE] = "picture"
        limits[GENERATE] = pipeline.verification_candidates(pipeline.n.upper_bound())
    block["window"]["max_calls_per_job"] = sum(limits.values()) * (1 + block["max_retries"])
    return raw


def requests() -> tuple[VisualVerificationRequest, GenerationVerificationRequest]:
    edit = verification_request().model_copy(update={"allow_cloud": True, "references": ()})
    generated = GenerationVerificationRequest(
        request_id=f"{JOB}-c0",
        allow_cloud=True,
        original_prompt="A cap with an emblem.",
        ledger_sha256="1" * 64,
        requirements=(edit.requirements[0],),
        candidate=edit.source.model_copy(
            update={
                "descriptor": edit.source.descriptor.model_copy(
                    update={"role": ImageRole.CANDIDATE}
                )
            }
        ),
        planner_provider_id="local",
        planner_model_id="qwen-model",
    )
    return edit, generated


def resolved_profile(
    root: Path,
    raw: dict[str, Any],
    *,
    edit: VisualVerificationRequest,
    generated: GenerationVerificationRequest,
    linked: bool = True,
    dynamic_source: bool = False,
    reference_receipts: tuple[str, ...] = (),
) -> ResolvedRuntimeSettings:
    paths = ProjectPaths(root)
    parsed = OpenAIVlmSettings.model_validate(raw["openai_vlm"])
    original_edit = generation_prompt_sha256(edit.original_prompt)
    original_generate = generation_prompt_sha256(generated.original_prompt)
    generation_job = {"mode": "generate", "original_sha256": original_generate}
    edit_job = {"mode": "edit", "original_sha256": original_edit}
    source = ProviderImage("SOURCE", edit.source.descriptor.media_type.value, edit.source.data)
    limits = parsed.window.role_limits
    generate_roles = ["concept_select"]
    generate_transfers: list[dict[str, Any]] = []
    if GENERATE in limits:
        generate_roles.append(GENERATE)
        generate_transfers.append({"role": GENERATE, "receipts": [{"runtime": "candidate"}]})
    grants: list[dict[str, Any]] = [
        {
            **generation_job,
            "roles": generate_roles,
            "parent": None,
            "transfers": generate_transfers,
        }
    ]
    jobs = [generation_job]
    if EDIT in limits:
        jobs.append(edit_job)
        grants.append(
            {
                **edit_job,
                "roles": [EDIT],
                "parent": generation_job if linked else None,
                "transfers": [
                    {
                        "role": EDIT,
                        "receipts": [
                            {"runtime": "source"}
                            if dynamic_source
                            else transfer_receipt(0, source),
                            {"runtime": "candidate"},
                            *reference_receipts,
                        ],
                    }
                ],
            }
        )
    manifest = {
        "schema": "openai-vlm-jobs-v2",
        "authorizing_decision": parsed.window.authorizing_decision,
        "limits": {"variants": [parsed.grant_sha256], "grants": grants},
        "jobs": jobs,
    }
    data = json.dumps(manifest).encode()
    path = paths.root / parsed.window.job_manifest_path
    path.parent.mkdir(exist_ok=True)
    path.write_bytes(data)
    raw["openai_vlm"]["window"]["job_manifest_sha256"] = hashlib.sha256(data).hexdigest()
    shutil.copytree(ROOT / "prompts" / "vlm", paths.root / "prompts" / "vlm", dirs_exist_ok=True)
    return ResolvedRuntimeSettings(RuntimeSettings.model_validate(raw), paths, {}, {}, {})


def _content(schema: dict[str, Any]) -> dict[str, Any]:
    content: dict[str, Any] = {}
    for key, row in schema["properties"].items():
        if key == "structural_comparison":
            content[key] = None
            continue
        content[key] = {
            name: (
                "Visible evidence in the picture."
                if name == "evidence"
                else spec["const"]
                if "const" in spec
                else spec["enum"][0]
            )
            for name, spec in row["properties"].items()
        }
    return content


def _sample(chat: bool, body: str) -> dict[str, Any]:
    if chat:
        return {"answer": {"content": body}}
    output = wire_reply(False)["output"]
    output[0]["content"][0]["text"] = body
    return {"output": output}


def _ledger(
    resolved: ResolvedRuntimeSettings, role: VerifierRole, mode: Literal["edit", "generate"]
) -> OpenAILedger:
    block = resolved.settings.openai_vlm
    assert block is not None
    return OpenAILedger(resolved.project_paths, block, stage=StageIdentity(role=role, mode=mode))


def _edit_verifier(
    resolved: ResolvedRuntimeSettings, edit: VisualVerificationRequest, *, allow_cloud: bool = True
) -> tuple[VisualVerifier, OpenAIVisualTransport]:
    transport = OpenAIVisualTransport(
        resolved,
        role=EDIT,
        job_id=JOB,
        original_sha256=generation_prompt_sha256(edit.original_prompt),
        allow_cloud=allow_cloud,
        source_sha256=edit.source.descriptor.sha256,
        evidence_store=VisualEvidenceStore(),
        transfers=ImageTransferLog(),
    )
    return (
        VisualVerifier(
            resolved.project_paths.root,
            visual_verifier_settings_from_runtime(resolved.settings),
            transport,
        ),
        transport,
    )


def _source(resolved: ResolvedRuntimeSettings) -> OpenAIGenerationVerifierSource:
    return OpenAIGenerationVerifierSource(
        resolved,
        visual_verifier_settings_from_runtime(
            resolved.settings,
            selection=resolved.settings.generation_verification,
            verifier_role=GENERATE,
        ),
    )


@pytest.fixture
def credential_double(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(SecretLoader, "load", lambda *_: SimpleNamespace(value=DUMMY))


@pytest.mark.parametrize(("edit", "generate"), [(True, False), (False, True), (True, True)])
def test_role_binding(edit: bool, generate: bool) -> None:
    raw = raw_profile(edit=edit, generate=generate)
    configured = RuntimeSettings.model_validate(raw)
    assert configured.verification.provider_id == ("openai" if edit else "local")
    assert configured.generation_verification.provider_id == ("openai" if generate else "local")

    del raw["vlm_role_backends"][EDIT if edit else GENERATE]
    with pytest.raises(ValidationError):
        RuntimeSettings.model_validate(raw)


@pytest.mark.parametrize(
    ("path", "value", "message"),
    [
        (("verification", "protocol"), "full_payload_v06", "observation_first_v1"),
        (("verification", "attesting_providers"), ["local"], "attesting_providers"),
        (("verification", "model_id"), "other-model", "matching vision backend"),
        (("vlm_backends", "picture", "capabilities", "max_images"), 1, "matching vision backend"),
        (("openai_vlm", "window", "role_limits", EDIT), 1, "allowance"),
        (("openai_vlm", "capability", "vision"), None, "reviewed image capability"),
    ],
)
def test_profile_refusals(path: tuple[str, ...], value: Any, message: str) -> None:
    raw = raw_profile()
    node = raw
    for name in path[:-1]:
        node = node[name]
    node[path[-1]] = value
    with pytest.raises(ValidationError, match=message):
        RuntimeSettings.model_validate(raw)


def test_generation_only_full_payload_is_refused() -> None:
    raw = raw_profile(edit=False)
    raw["verification"]["protocol"] = "full_payload_v06"
    with pytest.raises(ValidationError, match="generation_verifier requires observation_first_v1"):
        RuntimeSettings.model_validate(raw)


@pytest.mark.parametrize("chat", [False, True])
@pytest.mark.parametrize(("edit", "generate"), [(True, False), (False, True)])
def test_picture_roles_load_on_both_wires_and_need_correlation(
    edit: bool, generate: bool, chat: bool
) -> None:
    raw = raw_profile(edit=edit, generate=generate, chat=chat)
    configured = RuntimeSettings.model_validate(raw)
    assert configured.openai_vlm is not None
    role = EDIT if edit else GENERATE
    assert load_codec(role, configured) is not None
    raw["openai_vlm"]["require_metadata"] = False
    with pytest.raises(ValidationError, match=f"OpenAI {role} requires .*require_metadata=true"):
        RuntimeSettings.model_validate(raw)


def test_generation_candidate_allowance_is_profile_controlled(tmp_path: Path) -> None:
    edit, generated = requests()
    raw = raw_profile(edit=False)
    block = raw["openai_vlm"]
    window = block["window"]
    nominal = window["role_limits"][GENERATE]
    window["role_limits"][GENERATE] = nominal + 1
    window["max_calls_per_job"] += 1 + block["max_retries"]
    resolved = resolved_profile(tmp_path, raw, edit=edit, generated=generated)
    source = _source(resolved)
    assert source.admits_candidates(nominal + 1)
    assert not source.admits_candidates(nominal + 2)
    window["role_limits"][GENERATE] = nominal - 1
    with pytest.raises(ValidationError):
        RuntimeSettings.model_validate(raw)


@pytest.mark.asyncio
@pytest.mark.usefixtures("credential_double")
async def test_configured_encoded_image_limit_refuses_before_spend(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    edit, generated = requests()
    raw = raw_profile()
    vision = raw["openai_vlm"]["capability"]["vision"]
    vision["max_image_bytes"] = len(edit.source.data) - 1
    # The picture is over the limit and may not be scaled below the minimum edge.
    vision["image_transfer"].update(max_transfer_bytes=vision["max_image_bytes"], min_edge_px=1024)
    resolved = resolved_profile(tmp_path, raw, edit=edit, generated=generated)
    verifier, _ = _edit_verifier(resolved, edit)
    calls = mock_sdk(monkeypatch, [], chat=True)
    ledger = _ledger(resolved, EDIT, "edit")
    start = ledger.capacity().remaining_calls
    with pytest.raises(VisualVerifierError) as refused:
        await verifier.verify_live(edit)
    assert refused.value.code == "openai_verifier_request_refused"
    assert not calls
    assert ledger.capacity().remaining_calls == start


@pytest.mark.asyncio
@pytest.mark.usefixtures("credential_double")
@pytest.mark.parametrize("chat", [False, True])
async def test_shared_window_and_exact_wire(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, chat: bool
) -> None:
    edit, generated = requests()
    resolved = resolved_profile(tmp_path, raw_profile(chat=chat), edit=edit, generated=generated)
    edit_verifier, transport = _edit_verifier(resolved, edit)
    edit_schema = observation_prompt(edit).response_schema
    generation_settings = visual_verifier_settings_from_runtime(
        resolved.settings,
        selection=resolved.settings.generation_verification,
        verifier_role=GENERATE,
    )
    generation_builder = VisualVerifier(tmp_path, generation_settings, transport)
    generation_schema = deep_thaw(
        generation_builder.build_generation_call(generated).response_schema
    )
    calls = mock_sdk(
        monkeypatch,
        [
            _sample(chat, json.dumps(_content(generation_schema))),
            _sample(chat, json.dumps(_content(edit_schema))),
        ],
        chat=chat,
    )
    ledger = _ledger(resolved, GENERATE, "generate")
    start = ledger.capacity().remaining_calls
    source = _source(resolved)
    record = source.new_record()
    async with source.session(
        job_id=JOB,
        allow_cloud=True,
        original_prompt_sha256=generation_prompt_sha256(generated.original_prompt),
        record=record,
        candidate_sha256s={generated.request_id: generated.candidate.descriptor.sha256},
    ) as verifier:
        generation_report = await verifier.verify_generation_live(generated)
    assert generation_report.provenance.verifier_provider_id == "openai"
    assert record.as_record()["ledger_calls"] == 1
    assert record.as_record()["route"] == "openai"
    assert (
        record.as_record()["image_transfers"][0]["transfer_sha256"]
        == generated.candidate.descriptor.sha256
    )
    assert ledger.capacity().remaining_calls == start - 1
    edit_report = await edit_verifier.verify_live(edit)
    assert edit_report.provenance.source_sha256 == edit.source.descriptor.sha256
    assert edit_report.provenance.verifier_provider_id == "openai"
    assert ledger.capacity().remaining_calls == start - 2
    assert transport.evidence_store.for_request(edit.request_id) is not None
    assert len(calls) == 2
    expected = [
        [("CANDIDATE", generated.candidate.data)],
        [("SOURCE", edit.source.data), ("CANDIDATE", edit.candidate.data)],
    ]
    for body, images in zip(calls, expected, strict=True):
        if chat:
            parts = body["messages"][1]["content"]
        else:
            (message,) = body["input"]
            assert message == {"role": "user", "content": message["content"]}
            parts = message["content"]
        assert len(parts) == 1 + 2 * len(images)
        text_type = "text" if chat else "input_text"
        assert parts[0]["type"] == text_type
        for index, (label, data) in enumerate(images):
            assert parts[1 + 2 * index] == {"type": text_type, "text": label}
            url = "data:image/png;base64," + base64.b64encode(data).decode()
            assert parts[2 + 2 * index] == (
                {"type": "image_url", "image_url": {"url": url, "detail": "low"}}
                if chat
                else {"type": "input_image", "image_url": url, "detail": "low"}
            )


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "case", ["no_consent", "reference", "source", "dynamic_source", "deadline"]
)
async def test_consent_and_pairing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, case: str
) -> None:
    edit, generated = requests()
    resolved = resolved_profile(
        tmp_path,
        raw_profile(),
        edit=edit,
        generated=generated,
        dynamic_source=case == "dynamic_source",
    )
    verifier, _transport = _edit_verifier(resolved, edit, allow_cloud=case != "no_consent")
    calls = mock_sdk(monkeypatch, [])
    ledger = _ledger(resolved, EDIT, "edit")
    start = ledger.capacity().remaining_calls
    deadline = None
    if case == "reference":
        edit = edit.model_copy(update={"references": verification_request().references})
    elif case == "source":
        edit = edit.model_copy(update={"source": edit.candidate})
    elif case == "deadline":
        deadline = -1.0
    with pytest.raises(VisualVerifierError):
        await verifier.verify_live(edit, deadline_monotonic=deadline)
    assert not calls
    assert ledger.capacity().remaining_calls == start


@pytest.mark.asyncio
@pytest.mark.usefixtures("credential_double")
@pytest.mark.parametrize("chat", [False, True])
@pytest.mark.parametrize(
    "failure",
    ["wrong_model", "stale_echo", "missing_echo", "bad_verdict", "timeout", "rate_limited"],
)
async def test_failure_has_no_fallback(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, failure: str, chat: bool
) -> None:
    edit, generated = requests()
    raw = raw_profile(chat=chat)
    raw["openai_vlm"]["max_retries"] = 0
    resolved = resolved_profile(tmp_path, raw, edit=edit, generated=generated)
    verifier, transport = _edit_verifier(resolved, edit)
    sample: Any = _sample(chat, json.dumps(_content(observation_prompt(edit).response_schema)))
    if failure == "wrong_model":
        sample["model"] = "foreign"
    elif failure == "stale_echo":
        sample["metadata"] = {"binding": "another-attempt"}
    elif failure == "missing_echo":
        sample["metadata"] = None
    elif failure == "bad_verdict":
        sample = _sample(chat, '{"unknown":true}')
    elif failure == "timeout":
        sample = TimeoutError()
    else:
        sample = 429
    calls = mock_sdk(monkeypatch, [sample], chat=chat)
    ledger = _ledger(resolved, EDIT, "edit")
    start = ledger.capacity().remaining_calls
    with pytest.raises(VisualVerifierError):
        await verifier.verify_live(edit)
    assert len(calls) == 1
    assert ledger.capacity().remaining_calls == start - 1
    assert transport.evidence_store.for_request(edit.request_id) is None


@pytest.mark.asyncio
async def test_attestation_refuses_before_provider_setup(tmp_path: Path) -> None:
    edit, generated = requests()
    resolved = resolved_profile(tmp_path, raw_profile(), edit=edit, generated=generated)
    active = resolved.settings
    unlisted = active.model_copy(
        update={
            "verification": active.verification.model_copy(
                update={"attesting_providers": ("local",)}
            )
        }
    )
    transport = OpenAIVisualTransport(
        replace(resolved, settings=unlisted),
        role=EDIT,
        job_id=JOB,
        original_sha256=generation_prompt_sha256(edit.original_prompt),
        allow_cloud=True,
        source_sha256=edit.source.descriptor.sha256,
        evidence_store=VisualEvidenceStore(),
        transfers=ImageTransferLog(),
    )
    assert transport.verification_slot_refusal() == "verifier_not_listed"
    verifier = VisualVerifier(tmp_path, visual_verifier_settings_from_runtime(active), transport)
    with pytest.raises(VisualVerifierError) as stopped:
        await verifier.verify_live(edit)
    assert stopped.value.reason == "verifier_not_listed"
    assert not (tmp_path / "runs").exists()


@pytest.mark.asyncio
@pytest.mark.usefixtures("credential_double")
async def test_generation_requires_the_candidate_producer_binding(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    edit, generated = requests()
    resolved = resolved_profile(tmp_path, raw_profile(), edit=edit, generated=generated)
    source = _source(resolved)
    record = source.new_record()
    calls = mock_sdk(monkeypatch, [])
    async with source.session(
        job_id=JOB,
        allow_cloud=True,
        original_prompt_sha256=generation_prompt_sha256(generated.original_prompt),
        record=record,
        candidate_sha256s={generated.request_id: edit.candidate.descriptor.sha256},
    ) as verifier:
        with pytest.raises(VisualVerifierError) as refused:
            await verifier.verify_generation_live(generated)
    assert refused.value.code == "openai_verifier_image_binding"
    assert record.calls_ok == 0
    assert not calls
    assert not (tmp_path / "runs").exists()


@pytest.mark.asyncio
@pytest.mark.parametrize("field", ["prompt_sha256", "image_manifest_sha256"])
async def test_transfer_cannot_mint_foreign_provenance(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, field: str
) -> None:
    edit, generated = requests()
    resolved = resolved_profile(tmp_path, raw_profile(), edit=edit, generated=generated)
    verifier, transport = _edit_verifier(resolved, edit)
    built = verifier.build_observation_call(edit)
    claimed = replace(
        built,
        observation_request=edit,
        prompt_sha256="f" * 64 if field == "prompt_sha256" else built.prompt_sha256,
        image_manifest_sha256=(
            "f" * 64 if field == "image_manifest_sha256" else built.image_manifest_sha256
        ),
    )
    calls = mock_sdk(monkeypatch, [], chat=True)
    with pytest.raises(VisualVerifierError) as refused:
        await transport(claimed)
    assert refused.value.code == "openai_verifier_job_binding"
    assert not calls
    assert not (tmp_path / "runs").exists()


@pytest.mark.asyncio
@pytest.mark.usefixtures("credential_double")
async def test_retry_debits_before_each_sdk_send(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    edit, generated = requests()
    resolved = resolved_profile(tmp_path, raw_profile(chat=True), edit=edit, generated=generated)
    verifier, _ = _edit_verifier(resolved, edit)
    reply = _sample(True, json.dumps(_content(observation_prompt(edit).response_schema)))
    calls = mock_sdk(monkeypatch, [429, reply], chat=True)
    sdk_send = httpx2.AsyncHTTPTransport.handle_async_request
    ledger = _ledger(resolved, EDIT, "edit")
    start = ledger.capacity().remaining_calls
    observed: list[int] = []

    async def check(
        transport: httpx2.AsyncHTTPTransport, request: httpx2.Request
    ) -> httpx2.Response:
        observed.append(ledger.capacity().remaining_calls)
        return await sdk_send(transport, request)

    monkeypatch.setattr(httpx2.AsyncHTTPTransport, "handle_async_request", check)
    await verifier.verify_live(edit)
    assert len(calls) == 2
    assert observed == [start - 1, start - 2]


@pytest.mark.asyncio
@pytest.mark.usefixtures("credential_double")
@pytest.mark.parametrize("chat", [False, True])
@pytest.mark.parametrize("cancelled", [False, True])
async def test_live_cancellation_stops_a_generation_retry(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, chat: bool, cancelled: bool
) -> None:
    edit, generated = requests()
    resolved = resolved_profile(tmp_path, raw_profile(chat=chat), edit=edit, generated=generated)
    settings = visual_verifier_settings_from_runtime(
        resolved.settings,
        selection=resolved.settings.generation_verification,
        verifier_role=GENERATE,
    )
    _, transport = _edit_verifier(resolved, edit)
    builder = VisualVerifier(tmp_path, settings, transport)
    schema = deep_thaw(builder.build_generation_call(generated).response_schema)
    active = True

    def rate_limited(_: dict[str, Any]) -> int:
        nonlocal active
        active = not cancelled
        return 429

    reply = _sample(chat, json.dumps(_content(schema)))
    calls = mock_sdk(monkeypatch, [rate_limited, reply], chat=chat)
    ledger = _ledger(resolved, GENERATE, "generate")
    start = ledger.capacity().remaining_calls
    source = _source(resolved)
    async with source.session(
        job_id=JOB,
        allow_cloud=True,
        original_prompt_sha256=generation_prompt_sha256(generated.original_prompt),
        record=source.new_record(),
        candidate_sha256s={generated.request_id: generated.candidate.descriptor.sha256},
        is_active=lambda: active,
    ) as verifier:
        if cancelled:
            with pytest.raises(VisualVerifierError):
                await verifier.verify_generation_live(generated)
        else:
            await verifier.verify_generation_live(generated)
    sends = 1 if cancelled else 2
    assert len(calls) == sends
    assert ledger.capacity().remaining_calls == start - sends


@pytest.mark.asyncio
@pytest.mark.usefixtures("credential_double")
async def test_independent_jobs_overlap_in_the_same_window(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    edit, generated = requests()
    resolved = resolved_profile(tmp_path, raw_profile(chat=True), edit=edit, generated=generated)
    edit_verifier, edit_transport = _edit_verifier(resolved, edit)
    generation_settings = visual_verifier_settings_from_runtime(
        resolved.settings,
        selection=resolved.settings.generation_verification,
        verifier_role=GENERATE,
    )
    generation_builder = VisualVerifier(tmp_path, generation_settings, edit_transport)
    responses = {
        EDIT: _content(observation_prompt(edit).response_schema),
        GENERATE: _content(
            deep_thaw(generation_builder.build_generation_call(generated).response_schema)
        ),
    }
    source = _source(resolved)
    record = source.new_record()
    entered: set[str] = set()
    both_sending = asyncio.Event()
    ledger = _ledger(resolved, EDIT, "edit")
    start = ledger.capacity().remaining_calls

    async def send(_: httpx2.AsyncHTTPTransport, request: httpx2.Request) -> httpx2.Response:
        document = json.loads(request.content)
        stage = document["response_format"]["json_schema"]["name"]
        entered.add(stage)
        if entered == {EDIT, GENERATE}:
            both_sending.set()
        await asyncio.wait_for(both_sending.wait(), timeout=30.0)
        assert ledger.capacity().remaining_calls == start - 2
        response = wire_reply(True)
        response["id"] = f"offline-{stage}"
        response["metadata"] = document["metadata"]
        response["choices"][0]["message"]["content"] = json.dumps(responses[stage])
        return httpx2.Response(200, request=request, json=response)

    monkeypatch.setattr(httpx2.AsyncHTTPTransport, "handle_async_request", send)
    other_job = "offline-generate-job"
    generated = generated.model_copy(update={"request_id": f"{other_job}-c0"})
    async with source.session(
        job_id=other_job,
        allow_cloud=True,
        original_prompt_sha256=generation_prompt_sha256(generated.original_prompt),
        record=record,
        candidate_sha256s={generated.request_id: generated.candidate.descriptor.sha256},
    ) as generation_verifier:
        results = await asyncio.gather(
            edit_verifier.verify_live(edit), generation_verifier.verify_generation_live(generated)
        )
    assert {result.provenance.verifier_provider_id for result in results} == {"openai"}
    assert entered == {EDIT, GENERATE}


@pytest.mark.asyncio
@pytest.mark.usefixtures("credential_double")
async def test_wire_valid_local_refusal_keeps_the_attempt_hold(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    edit, generated = requests()
    edit = edit.model_copy(update={"region_scope_summary": {"whole": {"support_kind": "global"}}})
    resolved = resolved_profile(tmp_path, raw_profile(chat=True), edit=edit, generated=generated)
    verifier, _ = _edit_verifier(resolved, edit)
    content = _content(observation_prompt(edit).response_schema)
    content["structural_comparison"] = {
        "schema_version": "global-structure-v1",
        "source_inventory_complete": True,
        "candidate_inventory_complete": True,
        "objects": [
            {
                "object_id": "o1",
                "description": "An object.",
                "source_count": 0,
                "candidate_count": 0,
            }
        ],
        "protected_identity": "passed",
        "layout": "passed",
        "inventory_evidence": "Scene is visible.",
        "identity_evidence": "Identity is visible.",
        "layout_evidence": "Layout is visible.",
    }
    calls = mock_sdk(monkeypatch, [_sample(True, json.dumps(content))], chat=True)
    ledger = _ledger(resolved, EDIT, "edit")
    start = ledger.capacity().remaining_usd
    block = resolved.settings.openai_vlm
    assert block is not None
    with pytest.raises(VisualVerifierError, match="output"):
        await verifier.verify_live(edit)
    assert len(calls) == 1
    assert start - ledger.capacity().remaining_usd == maximum_cost(block, block.max_output_tokens)


@pytest.mark.usefixtures("credential_double")
def test_normal_edit_composition_uses_the_reviewed_pair(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    context, request, result, technical, plan = _editor_inputs()
    authority = _review_bundle(plan)
    _, generated = requests()
    without_references = request.model_copy(
        update={
            "references": (),
            "edits": tuple(item.model_copy(update={"reference_ids": ()}) for item in request.edits),
        }
    )
    edit = build_visual_verification_request(
        context,
        without_references,
        result,
        technical,
        reviewed_plan=plan,
        authority=authority,
        allow_cloud=True,
    )
    resolved = resolved_profile(tmp_path, raw_profile(chat=True), edit=edit, generated=generated)
    pipeline = visual_pipeline_verifier_from_settings(
        resolved,
        context=context,
        reviewed_plan=plan,
        authority=authority,
        allow_cloud=True,
        escalation_job_id=authority.job_id,
    )
    sample = _sample(True, json.dumps(_content(observation_prompt(edit).response_schema)))
    calls = mock_sdk(monkeypatch, [sample], chat=True)
    assert pipeline.verification_slot_refusal() is None
    with pytest.raises(VisualVerificationUnverifiedError) as refused:
        pipeline(request, result, technical, verification_reference_inputs=())
    assert refused.value.reason == "openai_verifier_references_unsupported"
    assert not calls
    assert (
        pipeline(without_references, result, technical).provenance.verifier_provider_id == "openai"
    )
    assert len(calls) == 1
    pipeline.close()


@pytest.mark.usefixtures("credential_double")
@pytest.mark.parametrize("chat", [False, True])
@pytest.mark.parametrize("enclosed", [False, True], ids=["verifier", "pipeline"])
@pytest.mark.parametrize("cancelled", [False, True])
def test_live_cancellation_stops_an_edit_retry(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, chat: bool, enclosed: bool, cancelled: bool
) -> None:
    """A cancel that lands with the 429 reply: one send, one debit, no second picture transfer."""

    context, request, result, technical, plan = _editor_inputs()
    authority = _review_bundle(plan)
    _, generated = requests()
    # The pipeline refuses a request that is not the projection of its reviewed plan.
    planned = plan.plan.edits
    requirements, _ = editor_requirements(plan.plan, planned)
    preservation, _ = preservation_bindings(planned)
    request = request.model_copy(
        update={
            "references": (),
            "requirements": requirements,
            "preservation": preservation,
            "regions": (
                request.regions[0].model_copy(
                    update={
                        "region_id": plan.plan.regions[0].id,
                        "edit_ids": (planned[0].id,),
                    }
                ),
            ),
            "edits": (
                request.edits[0].model_copy(
                    update={
                        "edit_id": planned[0].id,
                        "region_ids": planned[0].region_ids,
                        "reference_ids": (),
                        "preservation_ids": tuple(item.preservation_id for item in preservation),
                        "change_instruction": planned[0].change_instruction,
                    }
                ),
            ),
        }
    )
    edit = build_visual_verification_request(
        context,
        request,
        result,
        technical,
        reviewed_plan=plan,
        authority=authority,
        allow_cloud=True,
    )
    resolved = resolved_profile(tmp_path, raw_profile(chat=chat), edit=edit, generated=generated)
    cancel = threading.Event()

    def rate_limited(_: dict[str, Any]) -> int:
        if cancelled:
            cancel.set()
        return 429

    reply = _sample(chat, json.dumps(_content(observation_prompt(edit).response_schema)))
    calls = mock_sdk(monkeypatch, [rate_limited, reply], chat=chat)
    ledger = _ledger(resolved, EDIT, "edit")
    start = ledger.capacity().remaining_calls
    visual = visual_pipeline_verifier_from_settings(
        resolved,
        context=context,
        reviewed_plan=plan,
        authority=authority,
        allow_cloud=True,
        escalation_job_id=authority.job_id,
        cancel_requested=cancel.is_set,
    )
    if enclosed:
        outcome = CorrectionPipeline(
            editor=lambda _request, _instruction: result,
            technical_verifier=lambda _request, _result: technical,
            visual_verifier=visual,
            capability_preflight=lambda _request: (),
            cancel_requested=cancel.is_set,
            preservation=NATIVE_ONLY_PRESERVATION,
        ).run(
            CorrectionPipelineInput(
                job_id=authority.job_id,
                reviewed_plan=plan,
                config_sha256=plan.provenance.config_sha256,
                support_status=SupportStatus.READY,
                edit_request=request,
                requirements=(FrozenRequirement(requirement_id="q1", mandatory=True),),
                preservation_goals=tuple(
                    FrozenPreservationGoal(preservation_id=item.preservation_id, mandatory=True)
                    for item in preservation
                ),
                requested_preservation_mode="semantic",
                preservation_strategy=PreservationStrategyName.NATIVE_ONLY,
            )
        )
        assert (outcome.status is PipelineStatus.CANCELLED) is cancelled, outcome.reason_codes
        assert (outcome.visual_report is None) is cancelled, outcome.reason_codes
        if cancelled:
            assert outcome.reason_codes == ("cancellation_requested",)
    elif cancelled:
        with pytest.raises(VisualVerificationUnverifiedError) as stopped:
            visual(request, result, technical)
        assert stopped.value.reason == "rate_limited"
    else:
        assert visual(request, result, technical).provenance.verifier_provider_id == "openai"
    sends = 1 if cancelled else 2
    assert len(calls) == sends
    assert ledger.capacity().remaining_calls == start - sends
    assert (visual.evidence_store.for_request(edit.request_id) is None) is cancelled
    visual.close()


@given(st.text(min_size=1).filter(lambda value: value != "The cap has the approved emblem."))
@hypothesis_settings(max_examples=24)
def test_local_verdict_parser_refuses_a_foreign_requirement_echo(replacement: str) -> None:
    edit, _ = requests()
    reply = _content(observation_prompt(edit).response_schema)
    reply["r0"]["requirement"] = replacement
    with pytest.raises(VisualVerifierError):
        _validate(json.dumps(reply), edit, 65536)


def test_global_structure_schema_projects_to_closed_union() -> None:
    edit, _ = requests()
    edit = edit.model_copy(update={"region_scope_summary": {"whole": {"support_kind": "global"}}})
    schema = observation_prompt(edit).response_schema
    fmt = strict_format(_observation_schema(schema), EDIT)
    concrete, unknown = fmt["schema"]["properties"]["structural_comparison"]["anyOf"]
    assert unknown == {"type": "null"}
    assert concrete["additionalProperties"] is False
    assert set(concrete["required"]) == set(concrete["properties"])
