"""The OpenAI image service as an editor route: selection, soft mask, consent and linked jobs.

The HTTP transport, the key loader, the registry and the composer are labelled doubles. The profile,
the ledger, the prompt compiler, the adapter and the executor are the real ones. No live evidence.
"""

from __future__ import annotations

import asyncio
import copy
import hashlib
import json
import threading
import time
from collections.abc import Callable
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

import image_correction.gemini_correction_route as base_module
from image_correction.candidate_coordinator import (
    CandidateExecutionContext,
    candidate_settings_from_runtime,
)
from image_correction.config import RuntimeSettings, resolve_runtime_settings
from image_correction.correction_composition import TechnicalVerificationProfile
from image_correction.correction_production import _load_route_capabilities
from image_correction.deterministic_composite import NATIVE_ONLY_PRESERVATION
from image_correction.editor_contracts import (
    CancellationSupport,
    CapabilityEvidenceBinding,
    ConcurrencyMode,
    EditorCapabilities,
    EditorResultStatus,
    EditorSupportCode,
    EditRequest,
    IdempotencySupport,
    ImageRole,
    MaskTransport,
    PixelExactEvidence,
    PreservationMode,
    editor_support_issues,
)
from image_correction.gemini_correction_route import GeminiCorrectionRouteError
from image_correction.job_manifest import MAX_MANIFEST_BYTES
from image_correction.json_depth import MAX_STORED_JSON_DEPTH
from image_correction.openai_image_backend import OpenAIImageBackend
from image_correction.openai_image_correction_route import OpenAIImageCorrectionRouteExecutor
from image_correction.openai_image_editor import (
    OPENAI_IMAGE_BACKEND_ID,
    OpenAIImageEditor,
    edit_operation,
    openai_image_capabilities,
)
from image_correction.openai_vlm_settings import SDK_VERSION
from image_correction.reference_dispatch import EDIT_DISPATCH
from image_correction.reference_prompt_compiler import compile_openai_image_instruction
from image_correction.support_assembly import assemble_correction_pipeline_input, policy_sha256
from tests.registry_authority_fixtures import request_for_reviewed_support
from tests.support.cloud_mark_scope import stated_scopes
from tests.support.network_guard import no_network  # noqa: F401
from tests.unit.test_candidate_coordinator import passed_result
from tests.unit.test_gemini_correction_route import _NoExteriorJudge, _profile_payload
from tests.unit.test_openai_image_backend import (  # noqa: F401
    Provider,
    key_double,
    make,
    picture,
    reply,
    spent,
)
from tests.unit.test_openai_image_settings import approve, block, grant, sha
from tests.unit.test_support_assembly import PROMPT, SOURCE, _request

pytestmark = pytest.mark.usefixtures("no_network")
ROUTE = "openai-image"
OUTPUT = picture(8, 8, colour=200)
# The doubles are 8 x 8 pictures, so the synthetic model row admits that size.
SMALL: dict[str, Any] = {
    "admitted_models__0__limits__edge_multiple": 8,
    "admitted_models__0__limits__min_pixels": 64,
    "size": "8x8",
    "request_timeout_seconds": 20.0,
    "deadline_seconds": 30.0,
}
SOFT, WHOLE = "soft_alpha_mask", "none"
OPERATION = {SOFT: "mask_edit", WHOLE: "global_edit"}


def job(transport: str = SOFT, source: bytes = SOURCE, **fields: Any) -> dict[str, Any]:
    return grant(PROMPT, operation=OPERATION[transport], images=(source,)) | fields


def payload(root: Path, transport: str = SOFT, jobs: Any = None, **changes: Any) -> dict[str, Any]:
    """The three-route example with the OpenAI route as its only selected editor."""
    raw: dict[str, Any] = copy.deepcopy(_profile_payload())
    raw["editor"]["services"][ROUTE] = {
        "verify_with_diagnostic_support": True,
        "protocol": "openai_image_api",
        "backend": "openai_image",
        "model_id": "gpt-image-2.6-flare",
        "base_url": None,
        "tls_ca_bundle_file": None,
        "allow_remote_endpoint": False,
        "service_api_key_file": None,
        "enabled": True,
        "production_eligible": False,
        "evaluation_only": True,
        "resource_domain": "cloud-openai-image",
        "openai_image_mask_transport": transport,
    }
    correction = raw["correction"]
    correction["candidate_policy"]["ordered_service_ids"] = [ROUTE]
    technical = copy.deepcopy(correction["technical_verification"]["gemini-c06"])
    technical.update(fixed_canvas_width=None, fixed_canvas_height=None)
    correction["technical_verification"][ROUTE] = technical
    correction["preservation"][ROUTE] = copy.deepcopy(correction["preservation"]["gemini-c06"])
    correction["edit_batching"]["max_edits_per_request_by_route"][ROUTE] = 5
    approved = approve(root, block(**SMALL | changes), [job(transport)] if jobs is None else jobs)
    raw["openai_image"] = approved.model_dump(mode="json")
    return raw


def resolve(root: Path, raw: dict[str, Any]) -> Any:
    return resolve_runtime_settings(RuntimeSettings.model_validate(raw), root)


# Selection by profile values


@pytest.mark.parametrize("transport", [SOFT, WHOLE])
def test_openai_image_routes_from_settings(project_tmp: Path, transport: str) -> None:
    from image_correction.config import load_runtime_settings
    from image_correction.generation_pipeline_runtime import _edit_source_envelope

    resolved = resolve(project_tmp, payload(project_tmp, transport, max_retries=1))
    settings = resolved.settings
    assert settings.correction.candidate_policy.route_chain == (ROUTE,)
    assert settings.editor.route_data_boundary(ROUTE) == "third_party"
    assert settings.route_has_direct_editor_text(ROUTE)
    assert settings.route_serves_global_removal(ROUTE) is (transport == WHOLE)
    capabilities = _load_route_capabilities(resolved, ROUTE)
    assert capabilities == openai_image_capabilities(resolved, ROUTE)
    assert capabilities.mask_transport.value == transport
    assert (capabilities.provider_id, capabilities.model_id) == ("openai", "gpt-image-2.6-flare")
    # The counted attempts come from this service, not from the unselected Gemini editor.
    assert candidate_settings_from_runtime(resolved).max_safe_transport_attempts == 2
    root = Path(__file__).resolve().parents[2]
    pipeline = load_runtime_settings("configs/dev.yaml", root).settings.generation_pipeline
    generation_resolved = replace(
        resolved, settings=settings.model_copy(update={"generation_pipeline": pipeline})
    )
    envelope = _edit_source_envelope(generation_resolved)
    assert envelope is not None and settings.openai_image is not None
    assert envelope.edit_source_orientation == settings.openai_image.edit_source_orientation


def refusing(*path: str, value: Any) -> Callable[[dict[str, Any]], None]:
    def mutate(raw: dict[str, Any]) -> None:
        node: Any = raw
        for part in path[:-1]:
            node = node[int(part)] if isinstance(node, list) else node[part]
        node[path[-1]] = value

    return mutate


SERVICE = ("editor", "services", ROUTE)


@pytest.mark.parametrize(
    ("mutate", "message"),
    [
        (refusing("openai_image", "mode", value="disabled"), "requires an enabled openai_image"),
        (lambda raw: raw.pop("openai_image"), "requires an enabled openai_image"),
        (refusing("openai_image", "image_transfer_policy", value="forbidden"), "per_job_opt_in"),
        (refusing(*SERVICE, "model_id", value="gpt-image-2.6-sunburst"), "model identity"),
        (refusing(*SERVICE, "openai_image_mask_transport", value=None), "must declare"),
        (refusing(*SERVICE, "openai_image_mask_transport", value="native_mask"), "soft_alpha"),
        (refusing(*SERVICE, "base_url", value="https://api.openai.com/v1"), "from openai_image"),
        (refusing(*SERVICE, "service_api_key_file", value=".secrets/x"), "from openai_image"),
        (refusing(*SERVICE, "backend", value="external"), "from openai_image"),
        (refusing(*SERVICE, "protocol", value="openai_images_edit"), "adapter boundary"),
        (
            refusing(
                "editor", "services", "gemini-c06", "openai_image_mask_transport", value="none"
            ),
            "cannot bind another editor route",
        ),
        (
            refusing("openai_image", "admitted_models", "0", "operations", value=["generation"]),
            "does not admit the edits",
        ),
        (
            refusing(
                "correction",
                "candidate_policy",
                "ordered_service_ids",
                value=[ROUTE, "gemini-c06"],
            ),
            "cannot fall back",
        ),
        (
            refusing("correction", "candidate_policy", "fallback_service_ids", value=["sdxl"]),
            "cannot fall back|fallback",
        ),
        (refusing("openai_image", "deadline_seconds", value=100_000.0), "candidate stage"),
    ],
)
def test_openai_image_route_selection_is_refused(
    project_tmp: Path, mutate: Callable[[dict[str, Any]], None], message: str
) -> None:
    raw = payload(project_tmp)
    RuntimeSettings.model_validate(raw)
    mutate(raw)
    with pytest.raises(ValueError, match=message):
        RuntimeSettings.model_validate(raw)


def test_an_unselected_route_adds_nothing_to_other_profiles() -> None:
    settings = RuntimeSettings.model_validate(_profile_payload())
    dumped = json.dumps(settings.model_dump(mode="json"))
    assert "openai_image_mask_transport" not in dumped and '"openai_image"' not in dumped


def test_manifest_and_qualification_are_read_at_load(project_tmp: Path) -> None:
    raw = payload(project_tmp)
    raw["openai_image"]["window"]["job_manifest_sha256"] = "1" * 64
    with pytest.raises(ValueError, match="pinned digest"):
        resolve(project_tmp, raw)


def record(root: Path, **changes: Any) -> dict[str, str]:
    document = {
        "kind": "openai-image-live-qualification-v1",
        "endpoint": "https://api.openai.com/v1",
        "model_id": "gpt-image-2.6-flare",
        "sdk_version": SDK_VERSION,
        "operations": ["mask_edit", "reference_edit"],
        "observed_concurrent_requests": 2,
        "report_sha256s": ["a" * 64],
    } | changes
    path = root / "runs" / "openai-image-qualification.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    data = json.dumps(document).encode()
    path.write_bytes(data)
    return {"path": "runs/openai-image-qualification.json", "sha256": sha(data)}


def test_a_production_route_needs_the_pinned_live_record(project_tmp: Path) -> None:
    raw = payload(project_tmp)
    raw["editor"]["services"][ROUTE].update(production_eligible=True, evaluation_only=False)
    with pytest.raises(ValueError, match="mode qualified"):
        RuntimeSettings.model_validate(raw)
    qualified: dict[str, Any] = {"mode": "qualified", "qualification_evidence": record(project_tmp)}
    raw = payload(project_tmp, **qualified)
    raw["editor"]["services"][ROUTE].update(production_eligible=True, evaluation_only=False)
    capabilities = openai_image_capabilities(resolve(project_tmp, raw), ROUTE)
    assert capabilities.concurrency_mode is ConcurrencyMode.REQUEST_OVERLAP
    assert capabilities.max_concurrent_requests == 2
    # The record shows no whole-image edit, so the other transport is not runnable.
    raw = payload(project_tmp, WHOLE, **qualified)
    with pytest.raises(ValueError, match="no evidence for global_edit"):
        openai_image_capabilities(resolve(project_tmp, raw), ROUTE)


@pytest.mark.parametrize(
    "changes",
    [
        {"model_id": "gpt-image-2.6-sunburst"},
        {"endpoint": "https://compatible.test/v1"},
        {"sdk_version": "0.0.1"},
        {"observed_concurrent_requests": 0},
        {"kind": "other"},
    ],
)
def test_a_live_record_of_another_setup_is_refused(
    project_tmp: Path, changes: dict[str, Any]
) -> None:
    evidence = record(project_tmp, **changes)
    raw = payload(project_tmp, mode="qualified", qualification_evidence=evidence)
    with pytest.raises(ValueError):
        resolve(project_tmp, raw)


def test_an_oversized_live_record_is_refused(project_tmp: Path) -> None:
    evidence = record(project_tmp)
    path = project_tmp / evidence["path"]
    data = path.read_bytes().ljust(MAX_MANIFEST_BYTES + 1)
    path.write_bytes(data)
    raw = payload(
        project_tmp, mode="qualified", qualification_evidence=evidence | {"sha256": sha(data)}
    )
    with pytest.raises(ValueError, match="too large"):
        resolve(project_tmp, raw)


def test_qualification_applies_the_digest_to_the_whole_file(project_tmp: Path) -> None:
    """The pin of a valid prefix never admits a longer file."""
    evidence = record(project_tmp)
    path = project_tmp / evidence["path"]
    bounded = path.read_bytes().ljust(MAX_MANIFEST_BYTES)
    raw = payload(
        project_tmp, mode="qualified", qualification_evidence=evidence | {"sha256": sha(bounded)}
    )
    path.write_bytes(bounded)
    resolve(project_tmp, raw)
    for data, message in (
        (bounded + b"!", "too large"),
        (bounded[:-1] + b"\n", "differs from its pin"),
        (bounded[:-1], "differs from its pin"),
    ):
        path.write_bytes(data)
        with pytest.raises(ValueError, match=message):
            resolve(project_tmp, raw)


def test_a_deeply_nested_live_record_is_refused_before_the_parser(project_tmp: Path) -> None:
    nested: Any = []
    for _ in range(MAX_STORED_JSON_DEPTH):
        nested = [nested]
    evidence = record(project_tmp, report_sha256s=nested)
    raw = payload(project_tmp, mode="qualified", qualification_evidence=evidence)
    with pytest.raises(ValueError, match="nesting is too deep"):
        resolve(project_tmp, raw)


# Truthful capabilities


@pytest.fixture
def capabilities(project_tmp: Path) -> EditorCapabilities:
    return openai_image_capabilities(resolve(project_tmp, payload(project_tmp)), ROUTE)


def test_openai_image_soft_mask_never_authorizes_hard_mask(
    capabilities: EditorCapabilities,
) -> None:
    assert capabilities.mask_transport is MaskTransport.SOFT_ALPHA_MASK
    assert capabilities.mask_execution_evidence is None and not capabilities.supports_pixel_exact
    assert capabilities.cancellation is CancellationSupport.NONE
    assert capabilities.idempotency is IdempotencySupport.NONE
    # Without a live record the route claims one request at a time.
    assert capabilities.concurrency_mode is ConcurrencyMode.CAPACITY_ONE
    exact = PixelExactEvidence(
        binding=CapabilityEvidenceBinding(
            evidence_id="strict-test",
            report_sha256="a" * 64,
            backend_id=OPENAI_IMAGE_BACKEND_ID,
            model_revision=capabilities.model_revision,
            runtime_revision=capabilities.runtime_revision,
        ),
        strict_preservation_tested=True,
        source_pixel_reinsertion_used=False,
    )
    with pytest.raises(ValueError, match="a soft mask cannot prove pixel-exact"):
        EditorCapabilities.model_validate(
            capabilities.model_dump() | {"pixel_exact_evidence": exact}
        )
    request = edit_request(capabilities)
    assert request.native_mask is None and request.region_guide is None
    assert request.soft_mask is not None
    assert request.soft_mask.image.descriptor.role is ImageRole.SOFT_MASK
    assert editor_support_issues(request) == ()
    for change, issue in (
        ({"soft_mask": None}, EditorSupportCode.SOFT_MASK_REQUIRED),
        (
            {"preservation_mode": PreservationMode.PIXEL_EXACT},
            EditorSupportCode.PIXEL_EXACT_UNSUPPORTED,
        ),
    ):
        assert editor_support_issues(request.model_copy(update=change)) == (issue,)
    unmasked = {"selected_mask_transport": MaskTransport.NONE}
    assert set(editor_support_issues(request.model_copy(update=unmasked))) == {
        EditorSupportCode.MASK_TRANSPORT_UNAVAILABLE,
        EditorSupportCode.SOFT_MASK_FORBIDDEN,
    }


def edit_request(capabilities: EditorCapabilities) -> EditRequest:
    kind = "global" if capabilities.mask_transport is MaskTransport.NONE else "footprint"
    work = assemble_correction_pipeline_input(
        _request(kind=kind, capabilities=capabilities),
        preservation_strategy=NATIVE_ONLY_PRESERVATION,
        host_contact_base_fraction=1.0,
    )
    assert work.support_status.value == "ready" and work.edit_request is not None
    if kind == "footprint":
        assert work.edit_request.soft_mask is not None
        assert work.edit_request.soft_mask.image.data == work.diagnostic_support_mask_png
    return work.edit_request


# The adapter


def adapter(
    root: Path,
    transport: str = SOFT,
    jobs: list[dict[str, Any]] | None = None,
    **changes: Any,
) -> tuple[OpenAIImageEditor, OpenAIImageBackend, EditRequest]:
    resolved = resolve(root, payload(root, transport, jobs, **changes))
    capability = openai_image_capabilities(resolved, ROUTE)
    backend = make(root, [job(transport)] if jobs is None else jobs, **SMALL | changes)
    return OpenAIImageEditor(backend, capability), backend, edit_request(capability)


def edit(editor: OpenAIImageEditor, request: EditRequest, **fields: Any) -> tuple[Any, int]:
    arguments: dict[str, Any] = {
        "original_prompt": PROMPT,
        "generated_source": False,
        "transfer_opt_in": lambda: True,
        "prior_debits": 0,
        "timeout": 30.0,
    } | fields
    instruction = arguments.pop("instruction", None) or compile_openai_image_instruction(request)
    return asyncio.run(editor.edit(request, instruction, **arguments))


@pytest.mark.parametrize("transport", [SOFT, WHOLE])
def test_one_edit_is_one_registered_call(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch, transport: str
) -> None:
    provider = Provider(monkeypatch, reply(OUTPUT))
    editor, backend, request = adapter(project_tmp, transport)
    result, debits = edit(editor, request)
    assert result.status is EditorResultStatus.COMPLETED, result.reason_codes
    assert (debits, spent(backend)) == (1, 1)
    assert result.candidate.data == OUTPUT and result.provenance.raw_candidate_sha256 == sha(OUTPUT)
    (body,) = provider.bodies
    assert body["prompt"] == compile_openai_image_instruction(request).text
    assert ("mask" in body) is (transport == SOFT) and edit_operation(request) == OPERATION[
        transport
    ]
    assert not {"seed", "strength", "input_fidelity"} & set(body)


def test_nothing_unregistered_or_unproven_is_sent(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    provider = Provider(monkeypatch)
    editor, backend, request = adapter(project_tmp)
    whole = openai_image_capabilities(resolve(project_tmp, payload(project_tmp, WHOLE)), ROUTE)
    other = compile_openai_image_instruction(request)
    cases: list[tuple[EditRequest, dict[str, Any], str]] = [
        (request, {"original_prompt": PROMPT + "."}, "forbidden"),
        (request, {"transfer_opt_in": lambda: False}, "forbidden"),
        (request, {"instruction": replace(other, text=other.text + " x")}, "instruction_binding"),
        (edit_request(whole), {}, "capability_mismatch"),
    ]
    for asked, fields, reason in cases:
        result, debits = edit(editor, asked, **fields)
        assert result.status is not EditorResultStatus.COMPLETED and debits == 0
        assert reason in result.reason_codes[0]
    assert (provider.requests, spent(backend)) == ([], 0)


@pytest.mark.parametrize(
    ("change", "reason"),
    [
        ({"seed": 7}, "seed_unsupported"),
        ({"seed": 0}, "seed_unsupported"),
        ({"strength": 0.5}, "strength_unsupported"),
        ({"transport_prompt": "another text"}, "transport_prompt_unsupported"),
        ({"preservation_mode": PreservationMode.PIXEL_EXACT}, "pixel_exact_unsupported"),
    ],
)
def test_unsupported_edit_options_never_dispatch(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch, change: dict[str, Any], reason: str
) -> None:
    provider = Provider(monkeypatch)
    editor, backend, request = adapter(project_tmp)
    result, debits = edit(
        editor,
        request.model_copy(update=change),
        instruction=compile_openai_image_instruction(request),
    )
    assert result.status is EditorResultStatus.UNSUPPORTED
    assert result.reason_codes == ("openai_image_" + reason,)
    assert (provider.requests, spent(backend), debits) == ([], 0, 0)


def test_every_edit_request_field_is_sent_refused_or_checked() -> None:
    """A new option of the editor contract must be classified here before it can be ignored."""
    refused = {"seed", "strength", "transport_prompt", "native_mask", "region_guide"}
    checked = {
        "canvas",
        "capabilities",
        "preservation_mode",
        "selected_mask_transport",
        "soft_mask",
    }
    sent = {"references", "source"}
    # Compiled into the instruction text, whose equality the adapter checks.
    compiled = {
        "edits",
        "item_parts",
        "preservation",
        "regions",
        "requirements",
        "rewritten_intent",
        "user_sentence",
    }
    identity = {
        "plan_id",
        "plan_sha256",
        "prompt_revision",
        "request_id",
        "schema_version",
        "stage",
    }
    groups = (refused, checked, sent, compiled, identity)
    assert set().union(*groups) == set(EditRequest.model_fields)
    assert sum(map(len, groups)) == len(EditRequest.model_fields)


def test_each_edit_attempt_leaves_one_dispatch_receipt(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    limited = (429, {"error": {"code": "rate_limit_exceeded", "message": "m"}})
    provider = Provider(monkeypatch, limited, reply(OUTPUT))
    editor, backend, request = adapter(project_tmp, max_retries=1, retry_delay_seconds=0.01)
    receipts: list[Any] = []
    token = EDIT_DISPATCH.set(("job-1", receipts.append))
    try:
        result, debits = edit(editor, request)
    finally:
        EDIT_DISPATCH.reset(token)
    assert result.status is EditorResultStatus.COMPLETED, result.reason_codes
    assert len(provider.requests) == len(receipts) == spent(backend) == debits == 2
    assert {item.source_sha256 for item in receipts} == {sha(SOURCE)}


def test_a_provider_block_is_typed_and_keeps_its_debit(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    Provider(monkeypatch, (400, {"error": {"code": "moderation_blocked", "message": "m"}}))
    editor, backend, request = adapter(project_tmp)
    result, debits = edit(editor, request)
    assert result.status is EditorResultStatus.PROVIDER_BLOCKED and debits == spent(backend) == 1
    assert result.reason_codes == ("openai_image_moderation_blocked",)


# The executor

LEG_JOB = "gen-0123456789abcdef01234567"


class Registry:
    """Labelled double of the reviewed registry. Each admission is minted and used once."""

    def __init__(self, authorization: Any) -> None:
        self.authorization = authorization
        self.open: set[object] = set()
        self.allowed: Callable[[], bool] = lambda: True
        self.admitted = 0

    def for_job_route(self, job_id: str, service_id: str) -> Any:
        assert service_id == ROUTE
        return self.authorization

    def resolve_authority(self, value: Any) -> Any:
        from tests.registry_authority_fixtures import review_registry

        return review_registry(
            Path(__file__).resolve().parents[2],
            value.support_request.reviewed_plan,
            policy=value.support_request.policy,
            source_bytes=value.support_request.source_bytes,
        )[1]

    def validate_destination_now(self, *_args: Any, **_kwargs: Any) -> None:
        if not self.allowed():
            raise ValueError("cloud rights expired")

    def prepare_destination_dispatch(self, authorization: Any, **kwargs: Any) -> object:
        self.validate_destination_now(authorization, **kwargs)
        admission = object()
        self.open.add(admission)
        return admission

    def admit_destination_dispatch(self, admission: object, authorization: Any) -> None:
        self.open.remove(admission)
        self.validate_destination_now()
        self.admitted += 1

    def resolve_placement(self, *_args: Any, **_kwargs: Any) -> None:
        return None


def executor_for(
    root: Path,
    monkeypatch: pytest.MonkeyPatch,
    transport: str = WHOLE,
    *,
    jobs: list[dict[str, Any]] | None = None,
    job_id: str = "job-1",
    metadata: dict[str, Any] | None = None,
    **changes: Any,
) -> tuple[Any, CandidateExecutionContext, Registry, OpenAIImageBackend]:
    resolved = resolve(root, payload(root, transport, jobs, **changes))
    capability = openai_image_capabilities(resolved, ROUTE)
    backend = make(root, [job(transport)] if jobs is None else jobs, **SMALL | changes)
    monkeypatch.setattr(OpenAIImageBackend, "shared", classmethod(lambda *_args: backend))
    kind = "global" if transport == WHOLE else "footprint"
    support = _request(kind=kind, capabilities=capability)
    # The reviewed evidence is bound to the policy, so consent is part of what was reviewed.
    policy = support.policy.model_copy(update={"allow_cloud": True})
    assert support.evidence is not None
    evidence = replace(support.evidence, policy_sha256=policy_sha256(policy))
    support = replace(support, policy=policy, evidence=evidence)
    authorization = SimpleNamespace(
        job_id=job_id,
        actor_id="actor-1",
        service_id=ROUTE,
        authorization_id="authorization-1",
        capability_id=capability.capability_id,
        support_request=support,
        visual_context=object(),
    )
    registry = Registry(authorization)
    request = request_for_reviewed_support(support, PROMPT)
    if metadata is not None:
        request = request.model_copy(update={"upstream_metadata": metadata})
    assets = SimpleNamespace(
        request=request,
        source_bytes=SOURCE,
        references=object(),
        user_mask=None,
        user_references=(),
    )
    executor = OpenAIImageCorrectionRouteExecutor(
        resolved=resolved,
        service_id=ROUTE,
        capabilities=capability,
        registry=registry,  # type: ignore[arg-type]
        runtime_loader=lambda: SimpleNamespace(  # type: ignore[arg-type, return-value]
            load_request_assets=lambda *_args, **_kwargs: assets
        ),
        technical_profile=TechnicalVerificationProfile(
            preservation_metric=None,
            max_outside_support_change_ratio=0.0,
            max_protected_change_ratio=0.0,
            pixel_change_threshold=0,
            outside_support_mode="gate",
            max_candidate_bytes=1_000_000,
            max_image_pixels=4_194_304,
            fixed_canvas_width=None,
            fixed_canvas_height=None,
            preservation=NATIVE_ONLY_PRESERVATION,
        ),
        sam_client_factory=lambda: SimpleNamespace(  # type: ignore[arg-type, return-value]
            close=lambda: None, segment=lambda _work: pytest.fail("no SAM call expected")
        ),
    )
    now = time.monotonic()
    context = CandidateExecutionContext(
        job_id=job_id,
        ordinal=0,
        service_id=ROUTE,
        capability_id=capability.capability_id,
        authorization_id="authorization-1",
        support_deadline_monotonic=now + 25,
        deadline_monotonic=now + 25,
        max_logical_calls=1,
        max_safe_transport_attempts=1 + backend.settings.max_retries,
        retry_ambiguous_outcomes=False,
        gpu_ids=resolved.settings.execution.gpu_ids,
        max_gpu_workers=resolved.settings.execution.max_gpu_workers,
        cancel_requested=lambda: False,
        dispatch_cancel_requested=lambda: False,
    )
    return executor, context, registry, backend


def compose_with(monkeypatch: pytest.MonkeyPatch, seen: list[Any]) -> None:
    """Labelled composer double: real support assembly, no SAM, no verdict model."""

    class Composer:
        def __init__(self, *, route_resolver: Any, **_kwargs: Any) -> None:
            self.resolver = route_resolver

        def compose(self, _execution_id: str, support: Any, **_kwargs: Any) -> Any:
            route = self.resolver(support.capabilities)
            work = assemble_correction_pipeline_input(
                support,
                preservation_strategy=NATIVE_ONLY_PRESERVATION,
                host_contact_base_fraction=1.0,
            )

            def run(item: Any) -> Any:
                assert item.edit_request is not None
                seen.append(route.editor(item.edit_request, route.compiler(item.edit_request)))
                return passed_result(item.edit_request.request_id)

            return SimpleNamespace(work=work, runner=run)

    class Visual(_NoExteriorJudge):
        def __call__(self, *_args: object) -> None:
            return None

        def close(self) -> None:
            return None

    monkeypatch.setattr(base_module, "ReviewedCorrectionComposer", Composer)
    monkeypatch.setattr(
        base_module, "visual_pipeline_verifier_from_settings", lambda *_a, **_k: Visual()
    )
    monkeypatch.setattr(base_module, "run_edit_rounds", lambda *, first, **_kwargs: first)


@pytest.mark.parametrize("transport", [SOFT, WHOLE])
def test_the_normal_route_sends_one_consented_call(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch, transport: str
) -> None:
    provider = Provider(monkeypatch, reply(OUTPUT))
    executor, context, registry, backend = executor_for(project_tmp, monkeypatch, transport)
    seen: list[Any] = []
    compose_with(monkeypatch, seen)
    executor.execute(context)
    (result,) = seen
    assert result.status is EditorResultStatus.COMPLETED, result.reason_codes
    assert (len(provider.requests), spent(backend)) == (1, 1)
    # Before the images are read, before the debit, inside the debit and between it and the send.
    assert registry.admitted == 4 and not registry.open
    assert executor._calls == {}


def test_the_cloud_mark_scope_is_the_reviewed_job_and_its_consent(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    Provider(monkeypatch, reply(OUTPUT))
    executor, context, registry, _ = executor_for(project_tmp, monkeypatch)
    registry.authorization.visual_context = SimpleNamespace(
        original_prompt_sha256=sha(PROMPT.encode())
    )
    compose_with(monkeypatch, [])
    stated = stated_scopes(monkeypatch, base_module)
    executor.execute(context)
    (scope,) = stated
    assert (scope.job_id, scope.allow_cloud) == ("job-1", True)
    assert scope.original_prompt_sha256 == sha(PROMPT.encode())
    assert scope.generated_source is None


@pytest.mark.parametrize("answers", [0, 1, 2])
def test_consent_withdrawn_before_the_send_spends_nothing(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch, answers: int
) -> None:
    provider = Provider(monkeypatch)
    executor, context, registry, backend = executor_for(project_tmp, monkeypatch)
    seen: list[Any] = []
    compose_with(monkeypatch, seen)
    registry.allowed = lambda: registry.admitted < answers or not armed.is_set()
    armed = threading.Event()
    real = executor._edit_once

    async def arm(*args: Any, **kwargs: Any) -> Any:
        armed.set()
        return await real(*args, **kwargs)

    monkeypatch.setattr(executor, "_edit_once", arm)
    executor.execute(context)
    assert seen[0].reason_codes == ("openai_image_forbidden",)
    assert (provider.requests, spent(backend)) == ([], 0)


def test_openai_image_pins_route(project_tmp: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    executor, context, _, _ = executor_for(project_tmp, monkeypatch)
    for changes in (
        {"service_id": "gemini-c06"},
        {"capability_id": "other"},
        {"max_safe_transport_attempts": 2},
        {"retry_ambiguous_outcomes": True},
    ):
        with pytest.raises(GeminiCorrectionRouteError):
            executor.execute(replace(context, **changes))
    other = executor._capabilities.model_copy(update={"backend_id": "another-backend"})
    with pytest.raises(GeminiCorrectionRouteError, match="identity"):
        executor._require_route(executor._resolved, ROUTE, other)


def leg(digest: str = sha(SOURCE), **origin: Any) -> dict[str, Any]:
    return {"generation_job_id": LEG_JOB, "candidate_sha256": digest} | origin


MADE = {"generation_source_origin": "generator_output"}


@pytest.mark.parametrize(
    ("job_id", "metadata", "sent"),
    [
        (LEG_JOB + "-correction", leg(**MADE), True),
        (LEG_JOB + "-correction", leg("b" * 64, **MADE), False),
        ("job-1", leg(**MADE), False),
        (LEG_JOB + "-correction", {}, False),
        (LEG_JOB + "-correction", leg(), False),
        (LEG_JOB + "-correction", leg(generation_source_origin="uploaded"), False),
    ],
    ids=[
        "own-leg",
        "other-candidate",
        "claimed-by-a-client",
        "no-metadata",
        "uploaded-source",
        "unknown-origin",
    ],
)
def test_openai_image_linked_edit_source(
    project_tmp: Path,
    monkeypatch: pytest.MonkeyPatch,
    job_id: str,
    metadata: dict[str, Any],
    sent: bool,
) -> None:
    from image_correction.planning_dispatch import IN_PROCESS_JOB_SUFFIX

    linked = job(WHOLE, assets=[{"role": "source", "sha256": None, "rights": "generated"}])
    provider = Provider(monkeypatch, reply(OUTPUT))
    executor, context, _, backend = executor_for(
        project_tmp,
        monkeypatch,
        jobs=[linked],
        job_id=job_id.replace("-correction", IN_PROCESS_JOB_SUFFIX),
        metadata=metadata,
    )
    seen: list[Any] = []
    compose_with(monkeypatch, seen)
    executor.execute(context)
    assert (seen[0].status is EditorResultStatus.COMPLETED) is sent, seen[0].reason_codes
    assert len(provider.requests) == spent(backend) == int(sent)


@pytest.mark.parametrize(
    ("asset", "sent"),
    [
        ({"role": "source", "sha256": None, "rights": "generated"}, False),
        ({"role": "source", "sha256": sha(SOURCE), "rights": "synthetic"}, True),
        ({"role": "source", "sha256": sha(SOURCE), "rights": "user_approved"}, True),
        ({"role": "source", "sha256": "b" * 64, "rights": "user_approved"}, False),
    ],
    ids=["generated-grant", "exact-synthetic", "exact-user-approved", "other-picture"],
)
def test_uploaded_source_requires_an_exact_asset_grant(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch, asset: dict[str, Any], sent: bool
) -> None:
    """An upload edited through the generation entry has the same leg id, but no such origin."""
    from image_correction.planning_dispatch import IN_PROCESS_JOB_SUFFIX

    provider = Provider(monkeypatch, reply(OUTPUT))
    executor, context, _, backend = executor_for(
        project_tmp,
        monkeypatch,
        jobs=[job(WHOLE, assets=[asset])],
        job_id=LEG_JOB + IN_PROCESS_JOB_SUFFIX,
        metadata=leg(),
    )
    seen: list[Any] = []
    compose_with(monkeypatch, seen)
    executor.execute(context)
    assert (seen[0].status is EditorResultStatus.COMPLETED) is sent, seen[0].reason_codes
    assert len(provider.requests) == spent(backend) == int(sent)


def test_an_edit_retry_stops_after_a_durable_cancel(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    durable = threading.Event()

    async def cancelled_meanwhile(_request: Any) -> Any:
        durable.set()
        return 429, {"error": {"code": "rate_limit_exceeded", "message": "m"}}

    provider = Provider(monkeypatch, cancelled_meanwhile, reply(OUTPUT))
    executor, context, _, backend = executor_for(
        project_tmp, monkeypatch, max_retries=1, retry_delay_seconds=0.01
    )
    seen: list[Any] = []
    compose_with(monkeypatch, seen)
    executor.execute(replace(context, cancel_requested=durable.is_set))
    assert seen[0].status is not EditorResultStatus.COMPLETED
    assert len(provider.requests) == spent(backend) == 1


def test_a_later_step_continues_the_count_of_its_job(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    provider = Provider(monkeypatch, reply(OUTPUT), reply(OUTPUT))
    executor, context, _, backend = executor_for(project_tmp, monkeypatch)
    seen: list[Any] = []
    compose_with(monkeypatch, seen)
    for ordinal in range(3):
        executor.execute(replace(context, ordinal=ordinal))
    # The profile allows two calls for one job. The third is refused before it is sent.
    assert [item.status.value for item in seen] == ["completed", "completed", "failed"]
    assert seen[2].reason_codes == ("openai_image_job_cap_exhausted",)
    assert len(provider.requests) == spent(backend) == 2
    # A restarted process has no count and is refused as a repeat.
    executor._debits.clear()
    executor.execute(replace(context, ordinal=3))
    assert seen[3].status is EditorResultStatus.FAILED and spent(backend) == 2


def test_digest_helper_matches_the_source() -> None:
    assert hashlib.sha256(SOURCE).hexdigest() == sha(SOURCE)
