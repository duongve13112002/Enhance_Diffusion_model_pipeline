"""Durable-correction tests for the ``openai_images_edit`` candidate executor.

Evidence class: ``mock_contract``. A real ``CandidateCoordinator`` and durable job store
drive the real ``OpenAIImagesCorrectionRouteExecutor``, the real reviewed support
assembly, the real async adapter and OpenAI SDK, and the real technical verifier against
a test-owned loopback mock with test-owned hash-bound evidence. SAM, the visual verifier,
the reviewed-authorization registry and the request-asset loader are explicit test
doubles. No real runtime, GPU, network or credential is used.
"""

from __future__ import annotations

import asyncio
import hashlib
import io
import json
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass, replace
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
import yaml
from PIL import Image
from prompt_token_fakes import counter_for, fake_contract, fake_counter
from test_candidate_coordinator import job_store, queue_candidate, settings
from test_openai_images_editor import expected_reference_projection
from test_support_assembly import PROMPT, SOURCE, _request

import image_correction.openai_images_correction_route as route_module
from image_correction.candidate_coordinator import (
    CandidateCoordinator,
    CandidateExecutionContext,
    CandidateRoute,
    CandidateRouteRefusalError,
    StoredCompositeError,
    verify_stored_composite,
)
from image_correction.config import RuntimeSettings, resolve_runtime_settings
from image_correction.correction_composition import (
    TechnicalVerificationProfile,
    technical_profiles_from_runtime,
)
from image_correction.correction_jobs import CorrectionArtifactKind, CorrectionJobState
from image_correction.correction_production import (
    CorrectionProductionError,
    _load_route_capabilities,
    _openai_images_route_config,
)
from image_correction.deterministic_composite import (
    NATIVE_ONLY_PRESERVATION,
    VERIFIER_SLOT_UNAVAILABLE,
    PreservationStrategyName,
    canonical_rgba8,
    downscaled_png,
)
from image_correction.editor_contracts import (
    EditorResult,
    EditorResultStatus,
    EditRequest,
    ReferenceSupport,
)
from image_correction.openai_images_correction_route import (
    OpenAIImagesCorrectionRouteError,
    OpenAIImagesCorrectionRouteExecutor,
    VerifierSlotRefusalError,
    _OwnedImagesCall,
    _TransportGate,
    listener_source_geometry,
)
from image_correction.openai_transport_safety import FORBIDDEN_AMBIENT_OPENAI_VARIABLES
from image_correction.qwen_prompt_tokens import QwenPromptCounter
from image_correction.result_gate import BLOCK_OPTIONAL_CHECKS
from image_correction.support_assembly import assemble_correction_pipeline_input
from tests.registry_authority_fixtures import request_for_reviewed_support
from tests.support.cloud_mark_scope import stated_scopes
from tests.support.images_edit_mocks import (
    VLLM_OMNI_FLUX2_KLEIN,
    ImagesEditMockServer,
    MockFault,
    echo_candidate,
    paint_box_candidate,
    running_mock,
)

ROOT = Path(__file__).resolve().parents[2]
PROFILE = "configs/external-vllm-omni-flux2-klein.example.yaml"
ROUTE = "vllm-omni-flux2-klein"
MODEL = "flux.2-klein-4b"
DUMMY_KEY = "test-owned-dummy-route-key"


def test_images_edit_executor_offers_only_the_reviewed_path() -> None:
    assert callable(OpenAIImagesCorrectionRouteExecutor.execute)
    assert not hasattr(OpenAIImagesCorrectionRouteExecutor, "best_effort")
    assert not hasattr(OpenAIImagesCorrectionRouteExecutor, "best_effort_intent")


def qwen_dispatch(
    monkeypatch: pytest.MonkeyPatch,
    request: EditRequest,
    instruction: Any,
    counter: QwenPromptCounter,
    *,
    verified_mask: bytes | None = None,
    verified_references: tuple[Any, ...] = (),
    reference_support: ReferenceSupport | None = None,
    recorded_artifacts: list[Any] | None = None,
    cloud_editor: bool = False,
    allow_cloud: bool = False,
    compose_requests: list[Any] | None = None,
    merged_mode: str | None = None,
    rewrite_binding: Any = None,
    prompt_projection: str = "edit_instruction_v06",
    compose_visual: Callable[..., Any] | None = None,
    cancel_requested: Callable[[], bool] = lambda: False,
    **limits: int,
) -> tuple[EditorResult, list[tuple[EditRequest, Any]]]:
    """Real execute entry; labelled authority/composer/transport, no sockets or child.

    ``merged_mode`` and ``rewrite_binding`` stand in for the profile's ``merged_vlm.mode`` and the
    registry's hash-checked ``edit_rewrite`` (R3-MERGED-VLM M3b); both default to the step off.
    """
    from test_openai_images_editor import config

    @dataclass
    class SupportDouble:
        reviewed_plan: Any
        policy: Any = None
        sam_timeout_seconds: float = 60.0
        deadline_monotonic: float = 0.0
        user_mask: bytes | None = None
        user_references: Any = None
        job_id: str = "test-qwen-job"
        evidence: Any = None
        auto_references: Any = None
        auto_reference_use: Any = None
        rewritten_intent: Any = None
        edit_reference_plan: Any = None

    support = SupportDouble(
        SimpleNamespace(
            provenance=SimpleNamespace(source_sha256=request.source.descriptor.sha256),
            plan=SimpleNamespace(edits=()),
        ),
        policy=SimpleNamespace(
            allow_cloud=allow_cloud, allow_pose_change=False, allow_layout_change=False
        ),
    )
    authorization = SimpleNamespace(
        authorization_id="test-qwen-authorization",
        capability_id=request.capabilities.capability_id,
        job_id="test-qwen-job",
        actor_id="test-qwen-actor",
        support_request=support,
        visual_context=object(),
    )
    # Constructor identity is covered separately; inject test-owned controls to exercise
    # the complete execute entry and its real transport gate/final recount in isolation.
    executor = object.__new__(OpenAIImagesCorrectionRouteExecutor)
    executor._registry = SimpleNamespace(
        for_job_route=lambda *_: authorization,
        resolve_authority=lambda _: object(),
        resolve_placement=lambda *_a, **_kw: None,
        edit_rewrite=lambda _authorization: rewrite_binding,
        # Labelled double of the job store: only the unsent-references record reaches it.
        store=SimpleNamespace(
            add_artifact=lambda *args: (
                recorded_artifacts.append(args) if recorded_artifacts is not None else None
            )
        ),
    )
    executor._service_id = "test-qwen-route"
    executor._cloud_editor = cloud_editor
    executor._capabilities = (
        request.capabilities
        if reference_support is None
        else request.capabilities.model_copy(
            update={
                "reference_support": reference_support,
                "max_reference_images": 0 if reference_support is ReferenceSupport.NONE else 4,
            }
        )
    )
    executor._config = config().model_copy(
        update={
            "model_variant": "qwen-image-2.1",
            "prompt_projection": prompt_projection,
            "prompt_contract": counter.contract,
            "max_prompt_characters": 65536,
            "max_input_pixels": 2048**2,
            "max_reference_images": 2,
            **limits,
        }
    )
    executor._prompt_token_counter = counter
    executor._resolved = SimpleNamespace(
        settings=SimpleNamespace(
            editor=SimpleNamespace(
                services={
                    executor._service_id: SimpleNamespace(verify_with_diagnostic_support=True)
                }
            ),
            execution=SimpleNamespace(gpu_ids=(), max_gpu_workers=1, max_edit_rounds=1),
            placement_planning=None,
            correction=None,
            count_verification=None,
            merged_vlm=None if merged_mode is None else SimpleNamespace(mode=merged_mode),
        )
    )
    executor._transport_slots = _TransportGate(2)
    executor._editor_placed_only = False
    executor._lock, executor._calls = threading.Lock(), {}
    executor._sam_client_factory = lambda: SimpleNamespace(
        close=lambda: None, segment=lambda _: None
    )
    executor._technical_profile = TechnicalVerificationProfile(
        preservation_metric=None,
        fixed_canvas_width=None,
        fixed_canvas_height=None,
        max_outside_support_change_ratio=0.0,
        max_protected_change_ratio=0.0,
        pixel_change_threshold=0,
        outside_support_mode="gate",
        max_candidate_bytes=1_000_000,
        max_image_pixels=2048**2,
        preservation=NATIVE_ONLY_PRESERVATION,
    )
    # Model the receiving listener independently of any actual deployment.
    executor._listener = SimpleNamespace(
        source_min_side=16,
        source_max_side=2048,
        source_max_pixels=executor._config.max_input_pixels,
        source_size_multiple=16,
        max_total_reference_pixels=2048**2,
        qwen_image=counter.contract,
    )
    executor._source_geometry = listener_source_geometry(
        executor._listener,
        max_input_pixels=executor._config.max_input_pixels,
        max_raw_reference_pixels=executor._config.max_raw_reference_pixels,
    )
    assert executor._source_geometry is not None
    executor._reference_cap = None

    def revalidate(
        *_args: Any,
        user_mask_sink: list[bytes] | None = None,
        user_reference_sink: list[Any] | None = None,
        **_kwargs: Any,
    ) -> bytes:
        # Labelled double of the digest-checked reload: a verified mask and the verified user
        # references join their sinks.
        if verified_mask is not None and user_mask_sink is not None:
            user_mask_sink.append(verified_mask)
        if user_reference_sink is not None:
            user_reference_sink.extend(verified_references)
        return request.source.data

    executor._revalidate = revalidate

    def check_source(sent: EditRequest, reviewed: bytes) -> None:
        assert sent.source.data == reviewed == request.source.data

    executor._check_sent_source = check_source
    dispatched: list[tuple[EditRequest, Any]] = []

    async def transport(
        _owned: Any, _config: Any, sent: EditRequest, compiled: Any
    ) -> EditorResult:
        dispatched.append((sent, compiled))
        return EditorResult(
            request_id=sent.request_id,
            capability_id=sent.capabilities.capability_id,
            status=EditorResultStatus.UNSUPPORTED,
            reason_codes=("labelled_transport_reached",),
        )

    executor._run_call = transport

    def run_labelled_transport(coroutine: Any) -> EditorResult:
        # This transport has no suspension or I/O; avoid creating an OS event loop.
        try:
            coroutine.send(None)
        except StopIteration as done:
            return done.value
        finally:
            coroutine.close()
        pytest.fail("labelled transport unexpectedly suspended")

    monkeypatch.setattr(route_module.asyncio, "run", run_labelled_transport)

    class ComposerDouble:
        def __init__(self, *, route_resolver: Any, **_kwargs: Any) -> None:
            self.route_resolver = route_resolver

        def compose(self, _execution_id: Any, support_request: Any, **_kwargs: Any) -> Any:
            if compose_requests is not None:
                compose_requests.append(support_request)
            route = self.route_resolver(request.capabilities)
            assert route is not None
            result = route.editor(request, instruction)

            def runner(work: Any) -> Any:
                assert work.deadline_monotonic == context.deadline_monotonic
                return work

            return SimpleNamespace(runner=runner, work=result)

    monkeypatch.setattr(route_module, "ReviewedCorrectionComposer", ComposerDouble)
    # The settings double above is not a RuntimeSettings; the production helper stays strict.
    monkeypatch.setattr(
        route_module, "optional_check_policy_from", lambda _settings: BLOCK_OPTIONAL_CHECKS
    )
    monkeypatch.setattr(route_module, "global_structure_parameters_from", lambda _settings: None)
    monkeypatch.setattr(route_module, "global_structure_decides_from", lambda _settings: False)
    monkeypatch.setattr(
        route_module,
        "visual_pipeline_verifier_from_settings",
        compose_visual or (lambda *_a, **_k: Visual()),
    )
    now = time.monotonic()
    context = CandidateExecutionContext(
        job_id=authorization.job_id,
        ordinal=0,
        service_id=executor._service_id,
        capability_id=request.capabilities.capability_id,
        authorization_id=authorization.authorization_id,
        support_deadline_monotonic=now + 60,
        deadline_monotonic=now + 120,
        max_logical_calls=1,
        max_safe_transport_attempts=1,
        retry_ambiguous_outcomes=False,
        gpu_ids=(),
        max_gpu_workers=1,
        cancel_requested=cancel_requested,
    )
    result = executor.execute(context)
    assert executor._calls == {} and executor._transport_slots._active == 0
    return result, dispatched


@pytest.mark.parametrize("mask", [None, b"verified-user-mask"])
def test_executor_attaches_the_verified_user_mask_to_the_support_request(
    monkeypatch: pytest.MonkeyPatch, mask: bytes | None
) -> None:
    """Decision 384: the mask re-verified at dispatch, and only it, reaches assembly."""
    from test_qwen_condition_size import FakeTokenizer, contract, request

    from image_correction.edit_compiler import compile_edit_instruction

    req = request("runtime_default")
    composed: list[Any] = []
    qwen_dispatch(
        monkeypatch,
        req,
        compile_edit_instruction(req),
        QwenPromptCounter(FakeTokenizer(), contract("runtime_default")),
        verified_mask=mask,
        compose_requests=composed,
    )
    assert [item.user_mask for item in composed] == [mask]


def test_a_refused_verifier_slot_stops_the_job_before_any_editor_work(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Edf1008: with no verifier slot left, the route refuses before composing or editing."""
    from test_qwen_condition_size import FakeTokenizer, contract, request

    from image_correction.edit_compiler import compile_edit_instruction

    monkeypatch.setattr(Visual, "verification_slot_refusal", lambda _self: "window_exhausted")
    req = request("runtime_default")
    composed: list[Any] = []
    closed_before = Visual.closed
    with pytest.raises(
        VerifierSlotRefusalError, match="verifier_slot_unavailable:window_exhausted"
    ) as caught:
        qwen_dispatch(
            monkeypatch,
            req,
            compile_edit_instruction(req),
            QwenPromptCounter(FakeTokenizer(), contract("runtime_default")),
            compose_requests=composed,
        )
    # Edf1008b: a known route refusal (nothing was sent), never an ambiguous outcome.
    assert isinstance(caught.value, CandidateRouteRefusalError)
    assert isinstance(caught.value, OpenAIImagesCorrectionRouteError)
    assert caught.value.code == VERIFIER_SLOT_UNAVAILABLE
    assert composed == []
    assert Visual.closed == closed_before + 1


def test_the_route_composes_the_verifier_with_the_live_job_cancellation(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """R-261: the verifier sees a cancel of this job and the end of the owned call."""
    from test_qwen_condition_size import FakeTokenizer, contract, request

    from image_correction.edit_compiler import compile_edit_instruction

    job = threading.Event()
    predicates: list[Callable[[], bool]] = []

    def compose(*_args: Any, cancel_requested: Callable[[], bool], **_kwargs: Any) -> Any:
        assert cancel_requested() is False
        job.set()
        assert cancel_requested() is True
        job.clear()
        predicates.append(cancel_requested)
        return Visual()

    req = request("runtime_default")
    qwen_dispatch(
        monkeypatch,
        req,
        compile_edit_instruction(req),
        QwenPromptCounter(FakeTokenizer(), contract("runtime_default")),
        compose_visual=compose,
        cancel_requested=job.is_set,
    )
    assert [predicate() for predicate in predicates] == [True]


def _user_references(*, required: bool = True) -> tuple[Any, ...]:
    from image_correction.user_supplied_references import UserSuppliedReference

    data = b"verified-user-reference"
    return (
        UserSuppliedReference(
            sha256=hashlib.sha256(data).hexdigest(),
            media_type="image/png",
            subject="red coat",
            data=data,
            required=required,
        ),
    )


def _dispatch_with_references(monkeypatch: pytest.MonkeyPatch, **fields: Any) -> list[Any]:
    from test_qwen_condition_size import FakeTokenizer, contract, request

    from image_correction.edit_compiler import compile_edit_instruction

    req = request("runtime_default")
    composed: list[Any] = []
    qwen_dispatch(
        monkeypatch,
        req,
        compile_edit_instruction(req),
        QwenPromptCounter(FakeTokenizer(), contract("runtime_default")),
        compose_requests=composed,
        **fields,
    )
    return composed


def test_executor_attaches_the_verified_user_references_in_order(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """E1c: the references re-verified at dispatch, and only they, reach assembly."""
    items = _user_references()
    composed = _dispatch_with_references(monkeypatch, verified_references=items)
    assert [item.user_references for item in composed] == [items]


def test_executor_attaches_nothing_for_a_job_without_user_references(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    composed = _dispatch_with_references(monkeypatch)
    assert [item.user_references for item in composed] == [None]


def test_an_editor_that_takes_no_references_is_not_sent_optional_ones_and_the_reason_is_recorded(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # Decision 497 for a generation-flow job: the references went to the generator, so an editor
    # without reference capability runs without them and the job records why (never silent).
    recorded: list[Any] = []
    composed = _dispatch_with_references(
        monkeypatch,
        verified_references=_user_references(required=False),
        reference_support=ReferenceSupport.NONE,
        recorded_artifacts=recorded,
    )
    assert [item.user_references for item in composed] == [None]
    ((job_id, kind, media_type, data),) = recorded
    assert job_id == "test-qwen-job" and kind is CorrectionArtifactKind.USER_REFERENCE_DISPOSITION
    assert media_type == "application/json"
    assert json.loads(data) == {"sent": False, "reason": "editor_takes_no_references"}


def test_a_required_set_is_never_left_out_by_the_route(monkeypatch: pytest.MonkeyPatch) -> None:
    # The edit flow: the support stage refuses an editor that cannot take it, so the route passes
    # the set on and records nothing.
    items = _user_references()
    recorded: list[Any] = []
    composed = _dispatch_with_references(
        monkeypatch,
        verified_references=items,
        reference_support=ReferenceSupport.NONE,
        recorded_artifacts=recorded,
    )
    assert [item.user_references for item in composed] == [items] and recorded == []


def test_a_cloud_editor_gets_user_references_only_under_allow_cloud(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # E1c examples C4 and C5.
    items = _user_references()
    composed = _dispatch_with_references(
        monkeypatch, verified_references=items, cloud_editor=True, allow_cloud=True
    )
    assert [item.user_references for item in composed] == [items]
    with pytest.raises(OpenAIImagesCorrectionRouteError, match="user_references_cloud_not_allowed"):
        _dispatch_with_references(
            monkeypatch, verified_references=items, cloud_editor=True, allow_cloud=False
        )


@pytest.mark.parametrize("policy", ["runtime_default", "match_output"])
@pytest.mark.parametrize("references", [False, True])
def test_qwen_executor_dispatches_with_request_bound_plan_and_preserves_default_call(
    monkeypatch: pytest.MonkeyPatch, policy: str, references: bool
) -> None:
    from test_qwen_condition_size import FakeTokenizer, contract, plan, png_bytes, request

    from image_correction.edit_compiler import compile_edit_instruction

    recorded: list[dict[str, Any]] = []

    class RecordingCounter(QwenPromptCounter):
        def check(self, prompt: str, **kwargs: Any) -> Any:
            recorded.append(kwargs)
            return super().check(prompt, **kwargs)

    req = request(
        policy,
        references=(png_bytes(512, 768, (2, 3, 4)), png_bytes(768, 512, (4, 3, 2)))
        if references
        else (),
    )
    instruction = compile_edit_instruction(req)
    counter = RecordingCounter(FakeTokenizer(), contract(policy))
    result, dispatched = qwen_dispatch(monkeypatch, req, instruction, counter)
    assert result.reason_codes == ("labelled_transport_reached",)
    assert dispatched == [(req, instruction)]
    sizes = [(1536, 1024), *((512, 768), (768, 512))] if references else [(1536, 1024)]
    assert recorded[0]["condition_sizes"] == sizes
    assert recorded[0]["target_size"] == sizes[0]
    # The shared budget counter plans only the non-default policies (runtime_default keeps
    # the contract scalar, which the counter already reads).
    expected_plan = None if policy == "runtime_default" else plan(policy, tuple(sizes))
    assert recorded[0]["sizing_plan"] == expected_plan


def test_qwen_executor_refuses_dynamic_rope_overflow_before_transport(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from test_qwen_condition_size import FakeTokenizer, contract, request

    from image_correction.edit_compiler import compile_edit_instruction

    default = QwenPromptCounter(FakeTokenizer(), contract("runtime_default"))
    req = request("match_output")
    instruction = compile_edit_instruction(req)
    sizes = ((1536, 1024),)
    probe = default.check(
        instruction.text, condition_sizes=sizes, target_size=sizes[0], max_prompt_characters=65536
    )
    prompt = instruction.text + " word" * (8191 - probe.target_frame)
    assert (
        default.check(
            prompt, condition_sizes=sizes, target_size=sizes[0], max_prompt_characters=65536
        ).target_frame
        == 8191
    )
    compiled = replace(instruction, text=prompt)
    counter = QwenPromptCounter(FakeTokenizer(), contract("match_output"))
    result, dispatched = qwen_dispatch(monkeypatch, req, compiled, counter)
    assert result.reason_codes == ("prompt_budget_unsupported",) and dispatched == []


@pytest.mark.parametrize(
    ("policy", "size", "limits"),
    [
        ("match_output", (320, 576), {}),
        ("match_output", (1536, 1024), {"max_input_pixels": 1_000_000}),
        ("match_condition", (1536, 1024), {}),
    ],
)
def test_qwen_executor_refuses_unrepresentable_over_budget_or_production_b_before_transport(
    monkeypatch: pytest.MonkeyPatch, policy: str, size: tuple[int, int], limits: dict[str, int]
) -> None:
    from test_qwen_condition_size import FakeTokenizer, contract, request

    from image_correction.edit_compiler import compile_edit_instruction

    req = request(policy, size)
    result, dispatched = qwen_dispatch(
        monkeypatch,
        req,
        compile_edit_instruction(req),
        QwenPromptCounter(FakeTokenizer(), contract(policy)),
        **limits,
    )
    assert result.reason_codes == ("prompt_budget_unsupported",) and dispatched == []


@pytest.fixture(autouse=True)
def _no_ambient_sdk_configuration(monkeypatch: pytest.MonkeyPatch) -> None:
    for name in FORBIDDEN_AMBIENT_OPENAI_VARIABLES:
        monkeypatch.delenv(name, raising=False)


def profile_payload() -> dict[str, Any]:
    with (ROOT / PROFILE).open(encoding="utf-8") as handle:
        payload = yaml.safe_load(handle)
    assert isinstance(payload, dict)
    return payload


def hosted_reference_transfer(images: dict[str, Any]) -> dict[str, Any]:
    """The transfer bounds a hosted binding must declare (decision 1217), at its own limits."""

    return {
        "max_edge_px": 2048,
        "min_edge_px": 1,
        "max_pixels": images["max_input_pixels"],
        "max_transfer_bytes": images["max_input_image_bytes"],
        "max_total_transfer_bytes": images["max_total_input_bytes"],
        "max_original_bytes": images["max_total_input_bytes"],
        "max_decode_pixels": 16_777_216,
        "max_total_decode_pixels": 67_108_864,
        "max_aspect_error": 0.02,
    }


def evidence_document(
    base_url: str,
    *,
    data_boundary: str = "self_hosted",
    source_size_multiple: int = 8,
    production_qualified: bool = False,
    **overrides: Any,
) -> dict[str, Any]:
    document: dict[str, Any] = {
        "reference_manifest_required": False,
        "evidence_revision": "openai_images_edit_probe_v5",
        "report_sha256": "d" * 64,
        "protocol": "openai_images_edit",
        "protocol_revision": "openai-3.13.0",
        "endpoint_route": "/images/edits",
        "base_url": base_url,
        "data_boundary": data_boundary,
        "model": MODEL,
        "model_variant": "flux2-klein-4b",
        "provider_id": "self-hosted-vllm-omni",
        "capability_id": f"{ROUTE}-capability",
        "backend_id": "vllm-omni-flux2-klein",
        "model_revision": "test-owned-model-revision",
        "runtime_id": "vllm-omni",
        "runtime_revision": "v0.30.0rc1:59db6a4285e9086391efc85a6eff6030a6294878",
        "mask_transport": "none",
        "mask_encoding": "none",
        "extension_fields_tested": ["seed"],
        "source_size_multiple": source_size_multiple,
        "qualification_kind": "live_endpoint" if production_qualified else "contract_probe",
        "production_qualified": production_qualified,
        "reference_support": "multiple",
        "max_reference_images": 3,
        "canvas_modes": ["source_size"],
        "fixed_output_size": None,
        "cancellation": "none",
        "idempotency": "none",
        "concurrency_mode": "request_overlap",
        "output_format": "png",
        "source_edit_tested": True,
        "base64_output_tested": True,
        "model_identity_verified": True,
        "mask_empty_full_partial_tested": False,
        "mask_source_canvas_tested": False,
        "observed_reference_images": 3,
        "observed_concurrent_requests": 2,
        "capacity_rejection_observed": False,
        "managed_listener_budget": None,
    }
    document.update(overrides)
    document.setdefault(
        "reference_prompt_projection",
        expected_reference_projection(document["model_variant"], document["max_reference_images"]),
    )
    document.setdefault(
        "prompt_projection",
        (
            "flux_reference_compact_v2"
            if document["max_reference_images"]
            else "flux_correction_compact_v1"
        ),
    )
    document.setdefault(
        "prompt_contract",
        fake_contract().model_dump(mode="json")
        if str(document["model_variant"]).startswith("flux2-klein-")
        else None,
    )
    return document


def resolved_for(
    project_tmp: Path,
    base_url: str,
    *,
    request_timeout_seconds: float = 5.0,
    data_boundary: str = "self_hosted",
    allow_cloud: bool = False,
    source_size_multiple: int = 8,
    production_qualified: bool = False,
    production_eligible: bool = False,
    max_input_pixels: int | None = None,
    model_variant: str = "flux2-klein-4b",
    model_license_acknowledgement: str | None = None,
    preservation: dict[str, Any] | None = None,
    composite: bool = False,
    reference_max_pixels: int | None = None,
    max_raw_reference_pixels: int | None = None,
    reference_long_side_unset: bool = False,
    reference_free: bool = False,
    max_prompt_characters: int | None = None,
    mask_encoding: str = "none",
) -> Any:
    """Resolve the vLLM-Omni example against a mock; ``reference_free`` drops references.

    WP12-B2c QA P3-5: a route with a reference cap cannot also composite at a
    ``max_resolution``, so the downscaled-canvas tests use a reference-free route.
    """

    reference_fields: dict[str, Any] = (
        {
            "reference_manifest_required": False,
            "max_reference_images": 0,
            "reference_support": "none",
            "observed_reference_images": 0,
        }
        if reference_free
        else {}
    )
    mask_fields: dict[str, Any] = (
        {}
        if mask_encoding == "none"
        else {
            "mask_transport": "native_mask",
            "mask_encoding": mask_encoding,
            "mask_empty_full_partial_tested": True,
            "mask_source_canvas_tested": True,
        }
    )
    document = evidence_document(
        base_url,
        data_boundary=data_boundary,
        source_size_multiple=source_size_multiple,
        production_qualified=production_qualified,
        model_variant=model_variant,
        **reference_fields,
        **mask_fields,
    )
    encoded = json.dumps(document, separators=(",", ":")).encode()
    (project_tmp / "runs").mkdir(exist_ok=True)
    (project_tmp / "runs" / "evidence.json").write_bytes(encoded)
    payload = profile_payload()
    images = payload["editor"]["openai_images"]
    images["base_url"] = base_url
    images["capability_evidence_path"] = "./runs/evidence.json"
    images["capability_evidence_sha256"] = hashlib.sha256(encoded).hexdigest()
    images["request_timeout_seconds"] = request_timeout_seconds
    images["data_boundary"] = data_boundary
    if data_boundary == "third_party":
        images["reference_transfer"] = hosted_reference_transfer(images)
    images["source_size_multiple"] = source_size_multiple
    images["production_qualification"] = "live_endpoint" if production_qualified else "none"
    images["model_variant"] = model_variant
    images["model_license_acknowledgement"] = model_license_acknowledgement
    images["mask_encoding"] = mask_encoding
    if max_prompt_characters is not None:
        images["max_prompt_characters"] = max_prompt_characters
    if max_input_pixels is not None:
        images["max_input_pixels"] = max_input_pixels
    if reference_max_pixels is not None:
        # Decision 55: a non-default per-reference cap (the example declares 1048576).
        images["reference_max_pixels"] = reference_max_pixels
    if max_raw_reference_pixels is not None:
        # Decision 63: a non-default raw ceiling (the example declares 16777216).
        images["max_raw_reference_pixels"] = max_raw_reference_pixels
    if reference_long_side_unset:
        # Decision 349: the profile states no long side, so an over-bound reference is refused.
        images["reference_long_side"] = None
    if reference_free:
        images.update(
            max_reference_images=0,
            reference_max_pixels=None,
            reference_long_side=None,
            max_raw_reference_pixels=None,
            reference_size_policy=None,
            prompt_projection="flux_correction_compact_v1",
        )
    route = payload["editor"]["services"][ROUTE]
    route["production_eligible"] = production_eligible
    route["evaluation_only"] = not production_eligible
    payload["policy"]["allow_cloud"] = allow_cloud
    if composite or preservation is not None:
        # R-024/R-172: the example is native_only; these tests exercise the
        # selectable deterministic_composite strategy on the same route.
        payload["correction"]["preservation"][ROUTE] = {
            "keep_unchanged": payload["correction"]["preservation"][ROUTE]["keep_unchanged"],
            "strategy": "deterministic_composite",
            "inner_feather_px": 0,
            "png_compress_level": 6,
            "max_feather_pixel_passes": 1073741824,
            "candidate_color_metadata": "undeclared",
            "restore_resample": "bicubic",
            "mask_dilation_px": 0,
            "mask_dilation_scope": "all",
            "max_resolution": None,
            "source_resample": "bicubic",
            **(preservation or {}),
        }
    return resolve_runtime_settings(RuntimeSettings.model_validate(payload), project_tmp)


class Registry:
    """Test double for the reviewed-authorization registry."""

    def __init__(self, capabilities: Any, *, seed: int | None = 11) -> None:
        self.capabilities = capabilities
        self.seed = seed
        self.validations = 0
        self.authorizations: dict[str, Any] = {}

    def for_job_route(self, job_id: str, service_id: str) -> Any:
        if service_id != ROUTE:
            return None
        if job_id not in self.authorizations:
            support = _request(
                kind="footprint", capabilities=self.capabilities, editor_seed=self.seed
            )
            self.authorizations[job_id] = SimpleNamespace(
                job_id=job_id,
                actor_id="actor-1",
                service_id=service_id,
                authorization_id=f"auth-{job_id}-{service_id}",
                capability_id=self.capabilities.capability_id,
                support_request=replace(support, job_id=job_id),
                visual_context=object(),
            )
        return self.authorizations[job_id]

    def resolve_authority(self, authorization: Any) -> Any:
        from tests.registry_authority_fixtures import review_registry
        from tests.support.store_transfer import judge_reader_resolved_test_only

        assert self.authorizations[authorization.job_id] is authorization
        reference_scope: dict[str, set[str]] = {}
        evidence = authorization.support_request.evidence
        if evidence is not None:
            for binding in evidence.reference_bindings:
                reference_scope.setdefault(binding.reference_asset_id, set()).add(
                    binding.requirement_id
                )
        return review_registry(
            Path(__file__).resolve().parents[2],
            authorization.support_request.reviewed_plan,
            policy=authorization.support_request.policy,
            reference_requirement_allowlist=reference_scope,
            source_bytes=authorization.support_request.source_bytes,
            reference_bindings=() if evidence is None else evidence.reference_bindings,
            # Stamped reference bindings need a runtime that expects the labelled reader.
            resolved=(
                judge_reader_resolved_test_only()
                if evidence is not None and evidence.reference_bindings
                else None
            ),
        )[1]

    def validate_destination_now(self, *_args: object, **_kwargs: object) -> None:
        self.validations += 1

    def resolve_placement(self, *_args: object, **_kwargs: object) -> None:
        """The labeled route double contains no F4 proposal."""
        return None


class Runtime:
    """Test double for the durable request-asset loader."""

    def __init__(self, registry: Registry, *, expect_cloud: bool = False) -> None:
        self.registry = registry
        self.expect_cloud = expect_cloud
        self.cloud_flags: list[bool] = []

    def load_request_assets(self, job_id: str, *, cloud_editor: bool, evaluated_at: Any) -> Any:
        self.cloud_flags.append(cloud_editor)
        assert cloud_editor is self.expect_cloud
        authorization = self.registry.authorizations[job_id]
        return SimpleNamespace(
            request=request_for_reviewed_support(authorization.support_request, PROMPT),
            source_bytes=SOURCE,
            references=object(),
            user_mask=None,
            user_references=(),
        )


class Visual:
    closed = 0

    def __call__(self, *_args: object, **_kwargs: object) -> None:
        # The example profile composites, so the final arrives as ``final_candidate``.
        return None

    def complete_inline(self, *_args: object, **_kwargs: object) -> str:
        # A mask-free route binds the exterior judge eagerly (decision 289a); these box-plan
        # tests never call it.
        raise AssertionError("labelled double: no exterior judgement expected")

    def verification_slot_refusal(self) -> None:
        # Edf1008: the route asks the verifier for its slot before any editor work.
        return None

    def close(self) -> None:
        Visual.closed += 1


def executor_with_listener_envelope(
    monkeypatch: pytest.MonkeyPatch, **kwargs: Any
) -> OpenAIImagesCorrectionRouteExecutor:
    """Give the transport double the explicit geometry of the listener it simulates."""
    resolved, config = kwargs["resolved"], kwargs["config"]
    side = config.source_size_multiple
    listener = SimpleNamespace(
        deployment_mode="managed_local",
        backend="sdxl_inpaint",
        source_min_side=side,
        source_max_side=config.max_input_pixels // side,
        source_max_pixels=config.max_input_pixels,
        source_size_multiple=side,
        max_total_reference_pixels=config.max_input_pixels * config.max_reference_images,
    )
    with monkeypatch.context() as patch:
        patch.setattr(type(resolved.settings.editor), "managed_listener_for", lambda *_: listener)
        return OpenAIImagesCorrectionRouteExecutor(**kwargs)


def build_executor(
    project_tmp: Path,
    mock: ImagesEditMockServer,
    monkeypatch: pytest.MonkeyPatch,
    *,
    request_timeout_seconds: float = 5.0,
    **resolved_options: Any,
) -> tuple[OpenAIImagesCorrectionRouteExecutor, Registry, Runtime, Any]:
    resolved = resolved_for(
        project_tmp,
        mock.base_url,
        request_timeout_seconds=request_timeout_seconds,
        **resolved_options,
    )
    capabilities = _load_route_capabilities(resolved, ROUTE)
    registry = Registry(capabilities)
    runtime = Runtime(registry)
    monkeypatch.setattr(
        route_module, "visual_pipeline_verifier_from_settings", lambda *_a, **_k: Visual()
    )
    config = _openai_images_route_config(resolved, ROUTE)
    executor = executor_with_listener_envelope(
        monkeypatch,
        resolved=resolved,
        service_id=ROUTE,
        capabilities=capabilities,
        config=config,
        registry=registry,
        runtime_loader=lambda: runtime,
        technical_profile=technical_profiles_from_runtime(resolved)[ROUTE],
        sam_client_factory=lambda: SimpleNamespace(
            close=lambda: None,
            segment=lambda _work: pytest.fail("placement support must not call SAM"),
        ),
        credential_provider=lambda: DUMMY_KEY,
        # Decision 64: the external FLUX.2 Klein route is guarded by a test-owned counter.
        prompt_token_counter=counter_for(config),
    )
    return executor, registry, runtime, capabilities


def support_box(capabilities: Any) -> tuple[int, int, int, int]:
    work = assemble_correction_pipeline_input(
        _request(kind="footprint", capabilities=capabilities),
        preservation_strategy=NATIVE_ONLY_PRESERVATION,
        host_contact_base_fraction=1.0,
    )
    assert work.diagnostic_support_mask_png is not None
    with Image.open(io.BytesIO(work.diagnostic_support_mask_png)) as mask:
        box = mask.getbbox()
    assert box is not None
    return box


def coordinator_for(
    store: Any,
    executor: OpenAIImagesCorrectionRouteExecutor,
    capabilities: Any,
    *,
    candidate_timeout_seconds: float = 20.0,
) -> CandidateCoordinator:
    return CandidateCoordinator(
        store=store,
        routes=(
            CandidateRoute(
                service_id=ROUTE,
                capability_id=capabilities.capability_id,
                production_eligible=False,
                evaluation_only=True,
                resource_domain="remote-vllm-omni",
                preservation_strategy=PreservationStrategyName.NATIVE_ONLY,
                supports=executor.supports,
                execute=executor.execute,
                cancel_and_cleanup=executor.cancel_and_cleanup,
            ),
        ),
        settings=settings(
            ROUTE,
            support_timeout_seconds=5.0,
            candidate_timeout_seconds=candidate_timeout_seconds,
            shutdown_timeout_seconds=2.0,
        ),
    )


async def run_job(coordinator: CandidateCoordinator, job: Any) -> Any:
    return await asyncio.wait_for(
        coordinator.run_until_pause(job.job_id, expected_etag=job.etag), timeout=30.0
    )


async def run_large_canvas_job(
    store: Any, executor: OpenAIImagesCorrectionRouteExecutor, capabilities: Any, job: Any
) -> Any:
    # Under CPU coverage these full-size pixel checks can exceed the usual 18 s work budget.
    coordinator = coordinator_for(store, executor, capabilities, candidate_timeout_seconds=40.0)
    return await asyncio.wait_for(
        coordinator.run_until_pause(job.job_id, expected_etag=job.etag), timeout=50.0
    )


@pytest.mark.asyncio
async def test_the_cloud_mark_scope_is_the_reviewed_job_and_its_consent(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    prompt_sha256 = hashlib.sha256(PROMPT.encode()).hexdigest()
    stated = stated_scopes(monkeypatch, route_module)
    with running_mock(
        VLLM_OMNI_FLUX2_KLEIN, served_model=MODEL, expected_api_key=DUMMY_KEY
    ) as mock:
        executor, registry, _, capabilities = build_executor(
            project_tmp, mock, monkeypatch, composite=True
        )
        mock.candidate_factory = paint_box_candidate(support_box(capabilities))
        store = job_store(project_tmp)
        job = queue_candidate(store, "scope-job", ROUTE)
        authorization = registry.for_job_route(job.job_id, ROUTE)
        authorization.visual_context = SimpleNamespace(original_prompt_sha256=prompt_sha256)
        await run_job(coordinator_for(store, executor, capabilities), job)
    (scope,) = stated
    assert (scope.job_id, scope.original_prompt_sha256) == (job.job_id, prompt_sha256)
    # The reviewed policy of this fixture forbids the cloud, so a cloud inventory stays closed.
    assert scope.allow_cloud is authorization.support_request.policy.allow_cloud is False
    assert scope.generated_source is None


@pytest.mark.asyncio
async def test_verified_candidate_awaits_review_and_seed_reaches_the_server(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    with running_mock(
        VLLM_OMNI_FLUX2_KLEIN, served_model=MODEL, expected_api_key=DUMMY_KEY
    ) as mock:
        executor, registry, runtime, capabilities = build_executor(
            project_tmp, mock, monkeypatch, composite=True
        )
        mock.candidate_factory = paint_box_candidate(support_box(capabilities))
        store = job_store(project_tmp)
        job = queue_candidate(store, "verified-job", ROUTE)
        outcome = await run_job(coordinator_for(store, executor, capabilities), job)

    assert outcome.state is CorrectionJobState.AWAITING_CANDIDATE_REVIEW
    assert outcome.reason_code == "candidate_review_required"
    (candidate,) = store.candidates_for_job(job.job_id)
    assert candidate.reviewable is True
    # The composite override selects deterministic_composite: the raw candidate and the
    # composite final are separate artifacts, bound by the hash-bound final report.
    summary = json.loads(store.read_artifact(candidate.result_artifact_id))
    assert summary["preservation_strategy"] == "deterministic_composite"
    composite = summary["composite"]
    provenance = composite["provenance"]
    assert provenance["editor_outside_preservation_claimed"] is False
    assert provenance["outside_mismatch_pixels"] == 0
    assert provenance["inner_feather_px"] == 0
    assert provenance["raw_candidate_sha256"] == summary["candidate"]["sha256"]
    assert summary["technical_report"]["candidate_sha256"] == provenance["final_sha256"]
    final_bytes = store.read_artifact(composite["artifact_id"])
    assert hashlib.sha256(final_bytes).hexdigest() == provenance["final_sha256"]
    assert candidate.raw_candidate_artifact_id is not None
    raw_bytes = store.read_artifact(candidate.raw_candidate_artifact_id)
    assert hashlib.sha256(raw_bytes).hexdigest() == provenance["raw_candidate_sha256"]
    # The exact support mask is stored too, so the composite is re-checkable later
    # from stored artifacts alone.
    mask_bytes = store.read_artifact(composite["support_mask_artifact_id"])
    assert hashlib.sha256(mask_bytes).hexdigest() == provenance["support_mask_sha256"]
    bound = provenance["width"] * provenance["height"]
    # This harness queues the job without its submitted source; the check refuses
    # rather than trusting any other image.
    with pytest.raises(StoredCompositeError, match="source is not uniquely bound"):
        verify_stored_composite(store, candidate, max_image_pixels=bound)
    assert hashlib.sha256(SOURCE).hexdigest() == provenance["source_sha256"]
    store.add_artifact(job.job_id, CorrectionArtifactKind.SOURCE_IMAGE, "image/png", SOURCE)
    rechecked = verify_stored_composite(store, candidate, max_image_pixels=bound)
    assert rechecked.outside_mismatch_pixels == 0
    assert rechecked.support_pixels == provenance["support_pixels"]
    with pytest.raises(StoredCompositeError, match="no stored composite"):
        verify_stored_composite(
            store,
            replace(candidate, raw_candidate_artifact_id=None),
            max_image_pixels=provenance["width"] * provenance["height"],
        )
    (received,) = mock.requests
    assert received.authorized
    assert received.fields()["seed"] == ["11"]
    assert [part.filename for part in received.image_parts()] == ["000-source.png"]
    assert set(runtime.cloud_flags) == {False}
    assert registry.validations >= 2
    assert executor._calls == {}


@pytest.mark.asyncio
@pytest.mark.parametrize("composite", [False, True])
async def test_route_enforces_protected_masks_on_native_and_dilated_composite_candidates(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch, composite: bool
) -> None:
    """R-261 C1: OpenAI-Images route enforces job protected_masks in verification and dilation."""
    from image_correction.masking import encode_binary_mask

    protected_img = Image.new("L", (8, 8), 0)
    protected_img.paste(255, (0, 0, 2, 8))
    protected_mask = encode_binary_mask(protected_img)

    with running_mock(
        VLLM_OMNI_FLUX2_KLEIN, served_model=MODEL, expected_api_key=DUMMY_KEY
    ) as mock:
        executor, registry, _runtime, capabilities = build_executor(
            project_tmp,
            mock,
            monkeypatch,
            composite=composite,
            preservation={"mask_dilation_px": 2} if composite else None,
        )
        # Seed authorization support_request with protected_masks disjoint from (2, 2, 6, 6).
        auth = registry.for_job_route("protected-job", ROUTE)
        assert auth.support_request.evidence is not None
        auth.support_request = replace(
            auth.support_request,
            evidence=replace(auth.support_request.evidence, protected_masks=(protected_mask,)),
        )
        # Candidate modifies every pixel on the 8x8 canvas (support + protected).
        mock.candidate_factory = paint_box_candidate((0, 0, 8, 8))
        store = job_store(project_tmp)
        job = queue_candidate(store, "protected-job", ROUTE)
        outcome = await run_job(coordinator_for(store, executor, capabilities), job)

    (candidate,) = store.candidates_for_job(job.job_id)
    summary = json.loads(store.read_artifact(candidate.result_artifact_id))
    checks = {row["check_id"]: row["status"] for row in summary["technical_report"]["checks"]}
    if not composite:
        assert checks["protected_region_changes"] == "failed"
        assert summary["technical_report"]["pixel_metrics"]["protected_changed_pixels"] == 16
        assert candidate.pipeline_status == "not_completed"
    else:
        assert outcome.state is CorrectionJobState.AWAITING_CANDIDATE_REVIEW
        assert checks["protected_region_changes"] == "passed"
        assert summary["technical_report"]["pixel_metrics"]["protected_changed_pixels"] == 0
        assert candidate.pipeline_status == "needs_review"
        store.add_artifact(job.job_id, CorrectionArtifactKind.SOURCE_IMAGE, "image/png", SOURCE)
        provenance = summary["composite"]["provenance"]
        rechecked = verify_stored_composite(
            store, candidate, max_image_pixels=provenance["width"] * provenance["height"]
        )
        assert rechecked.outside_mismatch_pixels == 0


@pytest.mark.asyncio
@pytest.mark.parametrize("reference_free", [False, True])
async def test_flux_character_cap_refuses_before_images_edit_transport(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch, reference_free: bool
) -> None:
    with running_mock(
        VLLM_OMNI_FLUX2_KLEIN, served_model=MODEL, expected_api_key=DUMMY_KEY
    ) as mock:
        executor, _, _, capabilities = build_executor(
            project_tmp,
            mock,
            monkeypatch,
            reference_free=reference_free,
            max_prompt_characters=1,
        )
        store = job_store(project_tmp)
        job = queue_candidate(store, "low-character-cap", ROUTE)
        outcome = await run_job(coordinator_for(store, executor, capabilities), job)

    assert outcome.state is CorrectionJobState.NEEDS_REVIEW
    assert outcome.reason_code == "candidate_outcome_not_retry_safe"
    (candidate,) = store.candidates_for_job(job.job_id)
    assert candidate.reason_codes == ("editor_unsupported", "prompt_budget_unsupported")
    assert mock.requests == []
    assert executor._calls == {}


@pytest.mark.asyncio
async def test_max_resolution_sends_a_downscaled_canvas_through_the_real_executor(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """R2 WP12-A2 decisions 30 and 35 on a self-hosted Images Edit route."""

    import sys

    import test_support_assembly as assembly_fixtures

    width, height = 160, 96
    gradient = Image.new("RGB", (width, height))
    gradient.putdata([(x, y * 2, (x + y) % 256) for y in range(height) for x in range(width)])
    buffer = io.BytesIO()
    gradient.save(buffer, format="PNG")
    large = buffer.getvalue()
    monkeypatch.setattr(assembly_fixtures, "SOURCE", large)
    monkeypatch.setattr(assembly_fixtures, "SOURCE_SHA", hashlib.sha256(large).hexdigest())
    monkeypatch.setattr(sys.modules[__name__], "SOURCE", large)
    with running_mock(
        VLLM_OMNI_FLUX2_KLEIN, served_model=MODEL, expected_api_key=DUMMY_KEY
    ) as mock:
        executor, registry, _, capabilities = build_executor(
            project_tmp,
            mock,
            monkeypatch,
            preservation={"mask_dilation_px": 1, "max_resolution": 80},
            reference_free=True,
        )
        # The placement region [0.25, 0.75] on the 80x48 sent canvas.
        mock.candidate_factory = paint_box_candidate((20, 12, 60, 36))
        store = job_store(project_tmp)
        job = queue_candidate(store, "resized-job", ROUTE)
        authorization = registry.for_job_route(job.job_id, ROUTE)
        authorization.support_request = replace(
            authorization.support_request, max_image_pixels=width * height
        )
        outcome = await run_job(coordinator_for(store, executor, capabilities), job)

    assert outcome.state is CorrectionJobState.AWAITING_CANDIDATE_REVIEW, outcome.reason_code
    (received,) = mock.requests
    (source_part,) = received.image_parts()
    with Image.open(io.BytesIO(source_part.data)) as sent:
        assert sent.size == (80, 48)
    (candidate,) = store.candidates_for_job(job.job_id)
    summary = json.loads(store.read_artifact(candidate.result_artifact_id))
    composite = summary["composite"]
    provenance = composite["provenance"]
    assert (provenance["sent_width"], provenance["sent_height"]) == (80, 48)
    assert provenance["mask_dilation_px"] == 1
    assert provenance["restore_resample"] == "bicubic"
    assert provenance["sent_source_sha256"] == hashlib.sha256(source_part.data).hexdigest()
    reviewed = store.read_artifact(composite["reviewed_support_mask_artifact_id"])
    assert hashlib.sha256(reviewed).hexdigest() == provenance["reviewed_support_mask_sha256"]
    store.add_artifact(job.job_id, CorrectionArtifactKind.SOURCE_IMAGE, "image/png", large)
    rechecked = verify_stored_composite(store, candidate, max_image_pixels=width * height)
    assert rechecked.outside_mismatch_pixels == 0

    assert executor._calls == {}


def test_a_downscaling_route_sends_only_the_planned_downscale(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """WP12-A2 QA P3-5: the sent source is re-derived from the reviewed bytes."""

    width, height = 160, 96
    gradient = Image.new("RGB", (width, height))
    gradient.putdata([(x, y * 2, (x + y) % 256) for y in range(height) for x in range(width)])

    def encoded(image: Image.Image) -> bytes:
        buffer = io.BytesIO()
        image.save(buffer, format="PNG")
        return buffer.getvalue()

    large = encoded(gradient)
    with running_mock(
        VLLM_OMNI_FLUX2_KLEIN, served_model=MODEL, expected_api_key=DUMMY_KEY
    ) as mock:
        executor, *_ = build_executor(
            project_tmp,
            mock,
            monkeypatch,
            preservation={"mask_dilation_px": 0, "max_resolution": 80},
            reference_free=True,
        )
    strategy = executor._technical_profile.preservation
    assert strategy.png_compress_level is not None
    decoded = canonical_rgba8(large, max_image_pixels=width * height, role="source")
    planned = downscaled_png(
        decoded,
        (80, 48),
        strategy.png_compress_level,
        source_resample="bicubic",
    )

    def sent(data: bytes) -> Any:
        return SimpleNamespace(source=SimpleNamespace(data=data))

    executor._check_sent_source(sent(large), large)
    executor._check_sent_source(sent(planned), large)
    for tampered in (
        encoded(gradient.resize((80, 48), Image.Resampling.NEAREST)),
        downscaled_png(
            decoded,
            (64, 48),
            strategy.png_compress_level,
            source_resample="bicubic",
        ),
        downscaled_png(
            decoded,
            (80, 48),
            9 - strategy.png_compress_level // 9,
            source_resample="bicubic",
        ),
        encoded(Image.new("RGB", (80, 48), (1, 2, 3))),
    ):
        assert tampered != planned
        with pytest.raises(OpenAIImagesCorrectionRouteError, match="source changed"):
            executor._check_sent_source(sent(tampered), large)
    # A reviewed source that fits the route bound is never replaced by any image.
    small = encoded(gradient.resize((80, 48), Image.Resampling.BICUBIC))
    with pytest.raises(OpenAIImagesCorrectionRouteError, match="source changed"):
        executor._check_sent_source(sent(large), small)


@pytest.mark.asyncio
async def test_source_reuse_candidate_is_rejected_and_routes_are_exhausted(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    with running_mock(
        VLLM_OMNI_FLUX2_KLEIN,
        served_model=MODEL,
        expected_api_key=DUMMY_KEY,
        candidate_factory=echo_candidate,
    ) as mock:
        executor, _, _, capabilities = build_executor(project_tmp, mock, monkeypatch)
        store = job_store(project_tmp)
        job = queue_candidate(store, "rejected-job", ROUTE)
        outcome = await run_job(coordinator_for(store, executor, capabilities), job)

    assert outcome.state is CorrectionJobState.NEEDS_REVIEW
    assert outcome.reason_code == "candidate_routes_exhausted"
    (candidate,) = store.candidates_for_job(job.job_id)
    assert candidate.reviewable is False


@pytest.mark.parametrize("status", [400, 413, 422, 429, 500, 503])
@pytest.mark.asyncio
async def test_every_http_error_class_ends_the_job_for_review_without_retry(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch, status: int
) -> None:
    with running_mock(
        VLLM_OMNI_FLUX2_KLEIN, served_model=MODEL, expected_api_key=DUMMY_KEY
    ) as mock:
        mock.default_fault = MockFault(kind="status", status=status, detail="injected")
        executor, _, _, capabilities = build_executor(project_tmp, mock, monkeypatch)
        store = job_store(project_tmp)
        job = queue_candidate(store, f"http-{status}", ROUTE)
        outcome = await run_job(coordinator_for(store, executor, capabilities), job)

    assert outcome.state is CorrectionJobState.NEEDS_REVIEW
    assert outcome.reason_code == "candidate_outcome_not_retry_safe"
    assert len(mock.requests) == 1


@pytest.mark.parametrize(
    "fault",
    [
        MockFault(kind="delay", delay_seconds=5.0),
        MockFault(kind="truncated"),
        MockFault(kind="oversized", oversized_bytes=40_000_000),
    ],
)
@pytest.mark.asyncio
async def test_timeout_truncated_and_oversized_responses_end_for_review(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch, fault: MockFault
) -> None:
    with running_mock(
        VLLM_OMNI_FLUX2_KLEIN, served_model=MODEL, expected_api_key=DUMMY_KEY
    ) as mock:
        mock.default_fault = fault
        executor, _, _, capabilities = build_executor(
            project_tmp, mock, monkeypatch, request_timeout_seconds=0.5
        )
        store = job_store(project_tmp)
        job = queue_candidate(store, f"fault-{fault.kind}", ROUTE)
        outcome = await run_job(coordinator_for(store, executor, capabilities), job)

    assert outcome.state is CorrectionJobState.NEEDS_REVIEW
    assert outcome.reason_code == "candidate_outcome_not_retry_safe"


@pytest.mark.asyncio
async def test_cancel_during_a_slow_request_cancels_the_job_and_releases_ownership(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    with running_mock(
        VLLM_OMNI_FLUX2_KLEIN, served_model=MODEL, expected_api_key=DUMMY_KEY
    ) as mock:
        mock.default_fault = MockFault(kind="delay", delay_seconds=10.0)
        executor, _, _, capabilities = build_executor(project_tmp, mock, monkeypatch)
        store = job_store(project_tmp)
        job = queue_candidate(store, "cancel-job", ROUTE)
        coordinator = coordinator_for(store, executor, capabilities)
        running = asyncio.create_task(run_job(coordinator, job))
        deadline = time.monotonic() + 10.0
        while not mock.requests and time.monotonic() < deadline:
            await asyncio.sleep(0.02)
        assert mock.requests, "the request never reached the mock"
        current = store.get_job(job.job_id)
        assert current is not None
        coordinator.request_cancel(job.job_id, expected_etag=current.etag)
        outcome = await running

    assert outcome.state is CorrectionJobState.CANCELLED
    assert executor._calls == {}


@pytest.mark.asyncio
async def test_candidate_deadline_cancels_the_request_and_times_the_job_out(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    with running_mock(
        VLLM_OMNI_FLUX2_KLEIN, served_model=MODEL, expected_api_key=DUMMY_KEY
    ) as mock:
        mock.default_fault = MockFault(kind="delay", delay_seconds=10.0)
        executor, _, _, capabilities = build_executor(project_tmp, mock, monkeypatch)
        store = job_store(project_tmp)
        job = queue_candidate(store, "deadline-job", ROUTE)
        coordinator = coordinator_for(store, executor, capabilities, candidate_timeout_seconds=7.0)
        started = time.monotonic()
        outcome = await run_job(coordinator, job)

    assert outcome.state is CorrectionJobState.TIMED_OUT
    assert outcome.reason_code == "candidate_deadline_exceeded"
    assert time.monotonic() - started < 15.0
    assert executor._calls == {}


def test_example_profiles_fail_composition_without_real_evidence(project_tmp: Path) -> None:
    """The all-zero example digest can never bind an endpoint or mint a capability."""

    from image_correction.config import RuntimeSettings, load_runtime_settings

    for profile, route in (
        ("configs/external-vllm-omni-flux2-klein.example.yaml", "vllm-omni-flux2-klein"),
        ("configs/external-sglang-qwen-image-2-1.example.yaml", "sglang-qwen-image-2-1"),
    ):
        resolved = load_runtime_settings(profile, ROOT)
        with pytest.raises(CorrectionProductionError, match="evidence is unavailable"):
            _load_route_capabilities(resolved, route)
        # Present but hash-mismatched evidence fails the same way.
        rehomed = resolve_runtime_settings(resolved.settings, project_tmp)
        evidence = rehomed.component_paths["openai_images_capability_evidence"]
        evidence.parent.mkdir(parents=True, exist_ok=True)
        evidence.write_bytes(b"{}")
        with pytest.raises(CorrectionProductionError, match="evidence is unavailable"):
            _load_route_capabilities(rehomed, route)
    # The SGLang example carries the runtime-specific contract derived from SGLang source;
    # a WeeLLM contract under the SGLang runtime label is still refused at validation.
    raw = yaml.safe_load(
        (ROOT / "configs/external-sglang-qwen-image-2-1.example.yaml").read_text(encoding="utf-8")
    )
    contract = raw["editor"]["openai_images"]["prompt_contract"]
    contract["template_revision"] = "qwen21-raw-template-rope-v1"
    contract["condition_resolution"] = 1024
    with pytest.raises(ValueError, match="unsupported for this model/runtime"):
        RuntimeSettings.model_validate(raw)


def test_production_composition_refuses_the_example_before_any_service_starts(
    project_tmp: Path,
) -> None:
    from image_correction.config import load_runtime_settings
    from image_correction.correction_production import correction_production_from_settings

    resolved = load_runtime_settings(PROFILE, ROOT)
    rehomed = resolve_runtime_settings(resolved.settings, project_tmp)
    with pytest.raises(CorrectionProductionError, match="evidence is unavailable"):
        correction_production_from_settings(rehomed)


def test_production_composition_builds_the_executor_from_bound_evidence(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import image_correction.correction_production as production_module

    resolved = resolved_for(project_tmp, "http://127.0.0.1:9/v1", max_prompt_characters=271)
    built: list[Any] = []
    original = production_module.OpenAIImagesCorrectionRouteExecutor

    def capture(**kwargs: Any) -> Any:
        executor = original(**kwargs)
        built.append(executor)
        return executor

    monkeypatch.setattr(production_module, "OpenAIImagesCorrectionRouteExecutor", capture)
    # Decision 64: composition loads the route's approved counter; a test-owned one here.
    counter = fake_counter()
    monkeypatch.setattr(
        production_module,
        "openai_images_prompt_token_counter",
        lambda _resolved, service_id: counter if service_id == ROUTE else None,
    )
    monkeypatch.setattr(
        production_module,
        "requirement_audit_runtime_from_settings",
        # Test double of a RequirementAuditRuntime: no second reader (reviewed_second_reader off).
        lambda _resolved, **_kwargs: SimpleNamespace(second_reader=None),
    )
    monkeypatch.setattr(
        production_module,
        "correction_jobs_app_from_runtime",
        lambda **_kwargs: SimpleNamespace(),
    )
    monkeypatch.setattr(
        production_module,
        "DurableCorrectionRuntime",
        lambda **kwargs: SimpleNamespace(**kwargs),
    )
    composition = production_module.correction_production_from_settings(resolved)
    assert composition.route_capability_ids == {ROUTE: f"{ROUTE}-capability"}
    assert len(built) == 1 and built[0]._cloud_editor is False
    assert built[0]._prompt_token_counter is counter
    assert composition.budget_routes[ROUTE].max_prompt_characters == 271
    # Decision 63: references decode up to the raw ceiling and are sent under the cap.
    assert (built[0]._reference_cap.max_pixels, built[0]._reference_cap.max_decode_pixels) == (
        1_048_576,
        16_777_216,
    )


def test_executor_refuses_identity_drift_and_changed_controls(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    resolved = resolved_for(project_tmp, "http://127.0.0.1:9/v1")
    capabilities = _load_route_capabilities(resolved, ROUTE)
    config = _openai_images_route_config(resolved, ROUTE)
    registry = Registry(capabilities)
    kwargs: dict[str, Any] = {
        "resolved": resolved,
        "service_id": ROUTE,
        "capabilities": capabilities,
        "config": config,
        "registry": registry,
        "runtime_loader": lambda: Runtime(registry),
        "technical_profile": technical_profiles_from_runtime(resolved)[ROUTE],
        "sam_client_factory": lambda: None,
        "credential_provider": lambda: DUMMY_KEY,
    }
    counter = counter_for(config)
    assert counter is not None
    for override in (
        {"service_id": "unknown-route"},
        {"capabilities": capabilities.model_copy(update={"max_concurrent_requests": 3})},
        {"config": config.model_copy(update={"runtime_revision": "other"})},
        {"config": config.model_copy(update={"extension_fields": frozenset()})},
        {"credential_provider": "not-callable"},
        # Decision 64: a guarded FLUX route needs its own variant's approved counter.
        {"prompt_token_counter": None},
        {"prompt_token_counter": fake_counter("flux2-klein-9b")},
        {"prompt_token_counter": fake_counter(limit=384)},
        {"prompt_token_counter": fake_counter(manifest_sha256="0" * 64)},
        {"prompt_token_counter": object()},
    ):
        with pytest.raises(OpenAIImagesCorrectionRouteError):
            OpenAIImagesCorrectionRouteExecutor(
                **{**kwargs, "prompt_token_counter": counter, **override}
            )
    # WP12-B2c QA P3-4: a capacity-one route has no correction executor at all.
    with pytest.raises(OpenAIImagesCorrectionRouteError, match="capacity-one"):
        OpenAIImagesCorrectionRouteExecutor(
            **{
                **kwargs,
                "prompt_token_counter": counter,
                "config": config.model_copy(update={"max_concurrent_requests": 1}),
            }
        )

    kwargs["prompt_token_counter"] = counter
    executor = executor_with_listener_envelope(monkeypatch, **kwargs)
    assert executor.supports("job-a")
    now = time.monotonic()
    context = CandidateExecutionContext(
        job_id="job-a",
        ordinal=0,
        service_id=ROUTE,
        capability_id=capabilities.capability_id,
        authorization_id=f"auth-job-a-{ROUTE}",
        support_deadline_monotonic=now + 5,
        deadline_monotonic=now + 10,
        max_logical_calls=1,
        max_safe_transport_attempts=1,
        retry_ambiguous_outcomes=False,
        gpu_ids=resolved.settings.execution.gpu_ids,
        max_gpu_workers=resolved.settings.execution.max_gpu_workers,
        cancel_requested=lambda: False,
    )
    for changed in (
        replace(context, service_id="other"),
        replace(context, retry_ambiguous_outcomes=True),
        replace(context, max_safe_transport_attempts=0),
        replace(context, capability_id="other"),
        replace(context, max_gpu_workers=context.max_gpu_workers + 1),
    ):
        with pytest.raises(OpenAIImagesCorrectionRouteError, match="controls"):
            executor.execute(changed)
    # Decision 322: a configurable logical-call count above the supported one is named.
    for count in (2, 5_000):
        with pytest.raises(
            OpenAIImagesCorrectionRouteError, match=r"logical-call count .* not supported"
        ):
            executor.execute(replace(context, max_logical_calls=count))
    with pytest.raises(OpenAIImagesCorrectionRouteError, match="deadline"):
        executor.execute(replace(context, deadline_monotonic=now - 1))
    with pytest.raises(OpenAIImagesCorrectionRouteError, match="deadline"):
        executor.execute(replace(context, cancel_requested=lambda: True))


def _revalidation_case(project_tmp: Path, **verification: Any) -> tuple[Any, Any, Any]:
    """The route executor of the example profile, with its verification block drifted.

    ``model_copy`` skips the load-time validation that would refuse the value, which is the state
    the run-time allowlist of ``_revalidate`` must also refuse (labelled double of drift).
    """

    resolved = resolved_for(project_tmp, "http://127.0.0.1:9/v1")
    capabilities = _load_route_capabilities(resolved, ROUTE)
    config = _openai_images_route_config(resolved, ROUTE)
    registry = Registry(capabilities)
    counter = counter_for(config)
    assert counter is not None
    executor = OpenAIImagesCorrectionRouteExecutor(
        resolved=resolved,
        service_id=ROUTE,
        capabilities=capabilities,
        config=config,
        registry=registry,
        runtime_loader=lambda: Runtime(registry),
        technical_profile=technical_profiles_from_runtime(resolved)[ROUTE],
        sam_client_factory=lambda: None,
        credential_provider=lambda: DUMMY_KEY,
        prompt_token_counter=counter,
    )
    drifted = resolved.settings.verification.model_copy(update=verification)
    executor._resolved = replace(
        resolved, settings=resolved.settings.model_copy(update={"verification": drifted})
    )
    return executor, registry.for_job_route("job-a", ROUTE), registry


@pytest.mark.parametrize("provider", ["qwen", "claude-api", "vlm-role", "Local", "local ", ""])
def test_revalidation_refuses_a_verifier_provider_that_drifted_off_the_table(
    project_tmp: Path, provider: str
) -> None:
    # A retired spelling is a stored-record spelling: the profile's value must be a current id.
    executor, authorization, registry = _revalidation_case(project_tmp, provider_id=provider)

    with pytest.raises(OpenAIImagesCorrectionRouteError, match="Verification provider"):
        executor._revalidate(authorization, source_sha256=hashlib.sha256(SOURCE).hexdigest())
    assert registry.validations == 0


def test_revalidation_refuses_a_cloud_verifier_when_the_request_policy_forbids_cloud(
    project_tmp: Path,
) -> None:
    executor, authorization, registry = _revalidation_case(project_tmp, provider_id="claude")
    assert authorization.support_request.policy.allow_cloud is False

    with pytest.raises(OpenAIImagesCorrectionRouteError, match="forbids cloud verification"):
        executor._revalidate(authorization, source_sha256=hashlib.sha256(SOURCE).hexdigest())
    assert registry.validations == 0


def test_revalidation_passes_the_local_verifier_with_cloud_forbidden(project_tmp: Path) -> None:
    executor, authorization, registry = _revalidation_case(project_tmp, provider_id="local")

    reviewed = executor._revalidate(authorization, source_sha256=hashlib.sha256(SOURCE).hexdigest())

    assert reviewed == SOURCE
    assert registry.validations == 1


def test_transport_gate_and_owned_call_are_bounded_and_idempotent() -> None:
    gate = _TransportGate(2)
    assert gate.acquire(deadline=time.monotonic() + 1, cancelled=lambda: False)
    assert gate.acquire(deadline=time.monotonic() + 1, cancelled=lambda: False)
    assert not gate.acquire(deadline=time.monotonic() + 0.05, cancelled=lambda: False)
    assert not gate.acquire(deadline=time.monotonic() + 1, cancelled=lambda: True)
    gate.release()
    gate.release()
    with pytest.raises(OpenAIImagesCorrectionRouteError, match="accounting"):
        gate.release()
    with pytest.raises(ValueError, match="capacity"):
        _TransportGate(0)
    # WP12-B2c QA P3-4: waiting on a single slot would serialize concurrent jobs.
    with pytest.raises(OpenAIImagesCorrectionRouteError, match="capacity-one"):
        _TransportGate(1)

    owned = _OwnedImagesCall()
    closed: list[str] = []
    owned.own_cleanup(lambda: closed.append("first"))
    owned.cancel()
    owned.own_cleanup(lambda: closed.append("after-cancel"))
    owned.cancel()
    assert closed == ["first", "after-cancel"]

    failing = _OwnedImagesCall()
    failing.own_cleanup(lambda: (_ for _ in ()).throw(RuntimeError("cleanup failed")))
    with pytest.raises(RuntimeError, match="cleanup failed"):
        failing.cancel()

    started = threading.Event()

    async def call() -> None:
        async def slow() -> Any:
            started.set()
            await asyncio.sleep(10)

        task = asyncio.create_task(slow())
        registered = _OwnedImagesCall()
        registered.cancel()
        registered.register(asyncio.get_running_loop(), task)  # type: ignore[arg-type]
        with pytest.raises(asyncio.CancelledError):
            await task

    asyncio.run(call())


@pytest.mark.asyncio
async def test_non_multiple_over_pixel_source_sends_snapped_canvas_and_restores_exact_size(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """R-261: 1199x1312 (> max_pixels and non-multiple) snaps cleanly via CorrectionPipeline."""

    import sys

    import test_support_assembly as assembly_fixtures

    from image_correction.correction_pipeline import SourceGeometryBounds

    width, height = 1199, 1312
    image = Image.new("RGB", (width, height), (20, 40, 60))
    image.paste((90, 140, 180), (0, 0, width // 2, height // 2))
    buffer = io.BytesIO()
    image.save(buffer, format="PNG")
    large = buffer.getvalue()
    monkeypatch.setattr(assembly_fixtures, "SOURCE", large)
    monkeypatch.setattr(assembly_fixtures, "SOURCE_SHA", hashlib.sha256(large).hexdigest())
    monkeypatch.setattr(sys.modules[__name__], "SOURCE", large)
    bounds = SourceGeometryBounds(
        min_side=64, max_side=1536, max_pixels=1_572_864, size_multiple=16
    )
    with running_mock(
        VLLM_OMNI_FLUX2_KLEIN, served_model=MODEL, expected_api_key=DUMMY_KEY
    ) as mock:
        executor, registry, _, capabilities = build_executor(
            project_tmp,
            mock,
            monkeypatch,
            preservation={"mask_dilation_px": 1, "max_resolution": 1536},
            source_size_multiple=16,
            max_input_pixels=1_572_864,
            reference_free=True,
        )
        executor._source_geometry = bounds
        # Placement footprint [0.25, 0.75] on the snapped 1184x1312 canvas.
        mock.candidate_factory = paint_box_candidate((296, 328, 888, 984))
        store = job_store(project_tmp)
        job = queue_candidate(store, "vn03-geom-job", ROUTE)
        authorization = registry.for_job_route(job.job_id, ROUTE)
        authorization.support_request = replace(
            authorization.support_request, max_image_pixels=width * height
        )
        outcome = await run_large_canvas_job(store, executor, capabilities, job)

    assert outcome.state is CorrectionJobState.AWAITING_CANDIDATE_REVIEW, outcome.reason_code
    (received,) = mock.requests
    (source_part,) = received.image_parts()
    with Image.open(io.BytesIO(source_part.data)) as sent:
        assert sent.size == (1184, 1312)
        assert bounds.admits(*sent.size)
    (candidate,) = store.candidates_for_job(job.job_id)
    summary = json.loads(store.read_artifact(candidate.result_artifact_id))
    provenance = summary["composite"]["provenance"]
    assert (provenance["width"], provenance["height"]) == (width, height)
    assert (provenance["sent_width"], provenance["sent_height"]) == (1184, 1312)
    assert provenance["max_pixels"] == bounds.max_pixels
    store.add_artifact(job.job_id, CorrectionArtifactKind.SOURCE_IMAGE, "image/png", large)
    rechecked = verify_stored_composite(store, candidate, max_image_pixels=width * height)
    assert rechecked.outside_mismatch_pixels == 0


def test_f4_placement_authority_refusal_preserved_on_bounds_resized_request(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """R-261 F4: deferred max_pixels/max_side resize still triggers placement_authority refusal."""

    import sys

    import test_support_assembly as assembly_fixtures

    from image_correction.correction_composition import (
        CorrectionEditorRoute,
        ReviewedCorrectionComposer,
    )
    from image_correction.correction_pipeline import (
        PipelineStatus,
        SourceGeometryBounds,
        SupportStatus,
    )
    from image_correction.edit_compiler import compile_edit_instruction

    width, height = 1199, 1312
    image = Image.new("RGB", (width, height), (20, 40, 60))
    image.paste((90, 140, 180), (0, 0, width // 2, height // 2))
    buffer = io.BytesIO()
    image.save(buffer, format="PNG")
    large = buffer.getvalue()
    monkeypatch.setattr(assembly_fixtures, "SOURCE", large)
    monkeypatch.setattr(assembly_fixtures, "SOURCE_SHA", hashlib.sha256(large).hexdigest())
    monkeypatch.setattr(sys.modules[__name__], "SOURCE", large)

    bounds = SourceGeometryBounds(
        min_side=64, max_side=1536, max_pixels=1_572_864, size_multiple=16
    )
    with running_mock(
        VLLM_OMNI_FLUX2_KLEIN, served_model=MODEL, expected_api_key=DUMMY_KEY
    ) as mock:
        executor, registry, _, capabilities = build_executor(
            project_tmp,
            mock,
            monkeypatch,
            preservation={"mask_dilation_px": 0, "max_resolution": None},
            source_size_multiple=16,
            max_input_pixels=1_572_864,
            reference_free=True,
        )
    authorization = registry.for_job_route("f4-resize-job", ROUTE)
    support_request = replace(authorization.support_request, max_image_pixels=width * height)
    editor_calls: list[EditRequest] = []

    def unreachable_editor(req: EditRequest, _instruction: Any) -> EditorResult:
        editor_calls.append(req)
        return EditorResult(
            request_id=req.request_id,
            capability_id=req.capabilities.capability_id,
            status=EditorResultStatus.UNSUPPORTED,
            reason_codes=("unexpected_editor_call",),
        )

    route = CorrectionEditorRoute(
        capabilities=capabilities,
        compiler=compile_edit_instruction,
        editor=unreachable_editor,
        visual_verifier=Visual(),
        technical_profile=replace(
            executor._technical_profile,
            max_image_pixels=width * height,
            max_candidate_bytes=10 << 20,
            preservation=replace(
                executor._technical_profile.preservation,
                max_image_pixels=width * height,
                max_final_bytes=10 << 20,
            ),
        ),
        cancel_and_cleanup=lambda: None,
        verify_with_diagnostic_support=True,
        source_geometry=bounds,
    )
    composer = ReviewedCorrectionComposer(
        route_resolver=lambda _cap: route, host_contact_base_fraction=None
    )
    binding = composer.compose(
        "exec-f4-resize",
        support_request,
        placement_authority=object(),
    )
    assert binding.work.support_status is SupportStatus.READY
    result = binding.runner(binding.work)
    assert result.status is PipelineStatus.UNSUPPORTED
    assert "placement_support_transform_unqualified" in result.reason_codes
    assert result.sent_resize is not None
    assert (result.sent_resize.sent_width, result.sent_resize.sent_height) == (1184, 1312)
    assert editor_calls == []


@pytest.mark.parametrize(
    ("width", "height", "max_resolution", "expected_sent"),
    [
        (1774, 887, None, (1536, 768)),
        (1672, 941, None, (1536, 864)),
        (1200, 1312, 1536, (1184, 1296)),
    ],
)
@pytest.mark.asyncio
async def test_executor_check_sent_source_admits_bounds_resized_and_max_pixels_sources(
    project_tmp: Path,
    monkeypatch: pytest.MonkeyPatch,
    width: int,
    height: int,
    max_resolution: int | None,
    expected_sent: tuple[int, int],
) -> None:
    """F-02: _check_sent_source forwards route bounds for max_resolution=None and max_pixels."""

    import sys

    import test_support_assembly as assembly_fixtures

    from image_correction.correction_pipeline import SourceGeometryBounds

    image = Image.new("RGB", (width, height), (20, 40, 60))
    image.paste((90, 140, 180), (0, 0, width // 2, height // 2))
    buffer = io.BytesIO()
    image.save(buffer, format="PNG")
    large = buffer.getvalue()
    monkeypatch.setattr(assembly_fixtures, "SOURCE", large)
    monkeypatch.setattr(assembly_fixtures, "SOURCE_SHA", hashlib.sha256(large).hexdigest())
    monkeypatch.setattr(sys.modules[__name__], "SOURCE", large)
    bounds = SourceGeometryBounds(
        min_side=64, max_side=1536, max_pixels=1_572_864, size_multiple=16
    )
    sent_w, sent_h = expected_sent
    box = (sent_w // 4, sent_h // 4, (sent_w * 3) // 4, (sent_h * 3) // 4)
    with running_mock(
        VLLM_OMNI_FLUX2_KLEIN, served_model=MODEL, expected_api_key=DUMMY_KEY
    ) as mock:
        executor, registry, _, capabilities = build_executor(
            project_tmp,
            mock,
            monkeypatch,
            preservation={"mask_dilation_px": 1, "max_resolution": max_resolution},
            source_size_multiple=16,
            max_input_pixels=1_572_864,
            reference_free=True,
        )
        executor._source_geometry = bounds
        mock.candidate_factory = paint_box_candidate(box)
        store = job_store(project_tmp)
        job = queue_candidate(store, f"f02-{width}x{height}", ROUTE)
        authorization = registry.for_job_route(job.job_id, ROUTE)
        authorization.support_request = replace(
            authorization.support_request, max_image_pixels=width * height
        )
        outcome = await run_large_canvas_job(store, executor, capabilities, job)

    assert outcome.state is CorrectionJobState.AWAITING_CANDIDATE_REVIEW, outcome.reason_code
    (received,) = mock.requests
    (source_part,) = received.image_parts()
    with Image.open(io.BytesIO(source_part.data)) as sent:
        assert sent.size == expected_sent
        assert bounds.admits(*sent.size)
    (candidate,) = store.candidates_for_job(job.job_id)
    summary = json.loads(store.read_artifact(candidate.result_artifact_id))
    provenance = summary["composite"]["provenance"]
    assert (provenance["width"], provenance["height"]) == (width, height)
    assert (provenance["sent_width"], provenance["sent_height"]) == expected_sent
    assert provenance["max_pixels"] == bounds.max_pixels
    store.add_artifact(job.job_id, CorrectionArtifactKind.SOURCE_IMAGE, "image/png", large)
    rechecked = verify_stored_composite(store, candidate, max_image_pixels=width * height)
    assert rechecked.outside_mismatch_pixels == 0


@pytest.mark.asyncio
async def test_openai_images_route_wires_active_glossary_and_preserves_none_legacy(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Decision 980 / R-250 / R-261: route compiles with glossary without mismatch."""

    from types import SimpleNamespace

    from image_correction.csv_glossary import load_csv_glossary
    from image_correction.openai_images_editor import compile_images_edit_instruction

    csv_path = project_tmp / "vietnamese_english.csv"
    csv_path.write_text(
        "Trường kỷ (tràng kỷ),traditional Vietnamese wooden settee\nTre,bamboo\n",
        encoding="utf-8",
    )
    glossary = load_csv_glossary(
        csv_path,
        source_column=None,
        target_column=None,
        render_mode="replace",
        split_parenthetical_aliases=True,
        diacritic_fold_min_words=2,
    )
    viet_prompt = "Replace the bench with a Trường kỷ beside Tre."

    with running_mock(
        VLLM_OMNI_FLUX2_KLEIN, served_model=MODEL, expected_api_key=DUMMY_KEY
    ) as mock:
        executor_none, registry, runtime, capabilities = build_executor(
            project_tmp,
            mock,
            monkeypatch,
            reference_free=True,
        )
        assert executor_none._resolved.glossary is None

        resolved_with_glossary = replace(executor_none._resolved, glossary=glossary)
        config_with_glossary = _openai_images_route_config(resolved_with_glossary, ROUTE)
        assert config_with_glossary.glossary == glossary

        executor_glossary = executor_with_listener_envelope(
            monkeypatch,
            resolved=resolved_with_glossary,
            service_id=ROUTE,
            capabilities=capabilities,
            config=config_with_glossary,
            registry=registry,
            runtime_loader=lambda: runtime,
            technical_profile=technical_profiles_from_runtime(resolved_with_glossary)[ROUTE],
            sam_client_factory=lambda: SimpleNamespace(
                close=lambda: None,
                segment=lambda _work: pytest.fail("placement support must not call SAM"),
            ),
            credential_provider=lambda: DUMMY_KEY,
            prompt_token_counter=counter_for(config_with_glossary),
        )

        from image_correction.audit_plan import AuditPlan, AuditPlanValidationContext
        from image_correction.evaluation_replay import (
            ReplayExpectations,
            canonical_plan_sha256,
            import_reviewed_plan_replay,
        )

        # Legacy glossary=None preserves exact legacy compiled output.
        store = job_store(project_tmp)
        job = queue_candidate(store, "glossary-route-1", ROUTE)
        authorization = registry.for_job_route(job.job_id, ROUTE)
        orig_support = authorization.support_request
        orig_prov = orig_support.reviewed_plan.provenance
        plan_payload = orig_support.reviewed_plan.plan.model_dump(mode="python")
        edits_list = list(plan_payload["edits"])
        edits_list[0] = {**edits_list[0], "change_instruction": viet_prompt}
        plan_payload["edits"] = edits_list
        audit_ctx = AuditPlanValidationContext(
            original_prompt=PROMPT,
            policy=orig_support.policy,
        )
        validated_plan = AuditPlan.validate_payload(plan_payload, context=audit_ctx)
        prov_payload = orig_prov.model_dump(mode="python")
        prov_payload["plan_sha256"] = canonical_plan_sha256(validated_plan)
        viet_replay = import_reviewed_plan_replay(
            {"plan": plan_payload, "provenance": prov_payload},
            context=audit_ctx,
            expected=ReplayExpectations(
                evidence_source=orig_prov.evidence_source,
                planner_provider_id=orig_prov.planner_provider_id,
                planner_model_id=orig_prov.planner_model_id,
                reviewed_by=orig_prov.reviewed_by,
                prompt_revision=orig_prov.prompt_revision,
                prompt_sha256=orig_prov.prompt_sha256,
                source_sha256=orig_prov.source_sha256,
                config_sha256=orig_prov.config_sha256,
            ),
        )
        assert orig_support.evidence is not None
        authorization.support_request = replace(
            orig_support,
            reviewed_plan=viet_replay,
            evidence=replace(orig_support.evidence, plan_sha256=viet_replay.provenance.plan_sha256),
        )

        base_work = assemble_correction_pipeline_input(
            authorization.support_request,
            preservation_strategy=NATIVE_ONLY_PRESERVATION,
            host_contact_base_fraction=1.0,
        )
        assert base_work.edit_request is not None
        sample_request = base_work.edit_request
        expected_none = compile_images_edit_instruction(
            sample_request,
            projection=executor_none._config.prompt_projection,
            reference_tag_style=executor_none._config.reference_tag_style,
        )
        assert executor_none._compile_instruction(sample_request) == expected_none
        assert "Trường kỷ" in expected_none.text

        expected_active = compile_images_edit_instruction(
            sample_request,
            projection=config_with_glossary.prompt_projection,
            reference_tag_style=config_with_glossary.reference_tag_style,
            glossary=glossary,
        )
        assert executor_glossary._compile_instruction(sample_request) == expected_active
        assert "traditional Vietnamese wooden settee" in expected_active.text
        assert "bamboo" in expected_active.text
        assert "Trường kỷ" not in expected_active.text

        # Fail closed if a route double supplies an invalid non-CompiledGlossary attribute.
        bad_executor = object.__new__(OpenAIImagesCorrectionRouteExecutor)
        bad_executor._config = config_with_glossary
        bad_executor._resolved = SimpleNamespace(glossary="bad")  # type: ignore[assignment]
        with pytest.raises(ValueError, match="CompiledGlossary"):
            bad_executor._compile_instruction(sample_request)

        def load_viet_assets(job_id: str, *, cloud_editor: bool, evaluated_at: Any) -> Any:
            assert cloud_editor is False
            auth = registry.authorizations[job_id]
            return SimpleNamespace(
                request=request_for_reviewed_support(auth.support_request, PROMPT),
                source_bytes=SOURCE,
                references=object(),
                user_mask=None,
                user_references=(),
            )

        monkeypatch.setattr(runtime, "load_request_assets", load_viet_assets)
        mock.candidate_factory = paint_box_candidate(support_box(capabilities))
        outcome = await run_job(coordinator_for(store, executor_glossary, capabilities), job)

    assert outcome.state is CorrectionJobState.AWAITING_CANDIDATE_REVIEW, outcome.reason_code
    (received,) = mock.requests
    sent_prompt = received.fields()["prompt"][0]
    assert sent_prompt == expected_active.text
    assert "traditional Vietnamese wooden settee" in sent_prompt
    assert "bamboo" in sent_prompt
    assert "Trường kỷ" not in sent_prompt


def _openai_placement_settings(*, enabled: bool, host_contact_base_fraction: float) -> Any:
    from image_correction.config import PlacementPlanningSettings

    return PlacementPlanningSettings(
        enabled=enabled,
        max_placements_per_audit=1,
        max_placement_context_bytes=4096,
        min_box_area_fraction=0.01,
        max_box_area_fraction=0.5,
        max_occlusion_fraction=0.5,
        min_host_contact_fraction=0.3,
        host_contact_base_fraction=host_contact_base_fraction,
        host_match_min_iou=0.9,
        max_adjacency_gap_fraction=0.1,
        max_instance_scale_ratio=3.0,
        max_schema_repairs=1,
        request_timeout_seconds=10.0,
    )


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("case_name", "placement", "expected_composer", "expected_assembled"),
    [
        ("none", None, None, 1.0),
        (
            "disabled",
            _openai_placement_settings(enabled=False, host_contact_base_fraction=0.25),
            None,
            1.0,
        ),
        (
            "legacy_full",
            _openai_placement_settings(enabled=True, host_contact_base_fraction=1.0),
            1.0,
            1.0,
        ),
        (
            "override",
            _openai_placement_settings(enabled=True, host_contact_base_fraction=0.25),
            0.25,
            0.25,
        ),
    ],
)
async def test_openai_images_route_forwards_host_contact_base_fraction(
    project_tmp: Path,
    monkeypatch: pytest.MonkeyPatch,
    case_name: str,
    placement: Any,
    expected_composer: float | None,
    expected_assembled: float,
) -> None:
    """[D1] OpenAI images route forwards placement_host_contact_base_fraction end-to-end."""
    import image_correction.correction_composition as composition_module

    real_composer = route_module.ReviewedCorrectionComposer
    real_assemble = composition_module.assemble_correction_pipeline_input
    composer_seen: list[object] = []
    assemble_seen: list[object] = []

    def recording_composer(*args: Any, **kwargs: Any) -> Any:
        composer_seen.append(kwargs.get("host_contact_base_fraction"))
        return real_composer(*args, **kwargs)

    def recording_assemble(*args: Any, **kwargs: Any) -> Any:
        assemble_seen.append(kwargs.get("host_contact_base_fraction"))
        return real_assemble(*args, **kwargs)

    with running_mock(
        VLLM_OMNI_FLUX2_KLEIN, served_model=MODEL, expected_api_key=DUMMY_KEY
    ) as mock:
        executor, _, _, capabilities = build_executor(
            project_tmp, mock, monkeypatch, composite=True
        )
        executor._resolved = replace(
            executor._resolved,
            settings=executor._resolved.settings.model_copy(
                update={"placement_planning": placement}
            ),
        )
        mock.candidate_factory = paint_box_candidate(support_box(capabilities))
        monkeypatch.setattr(route_module, "ReviewedCorrectionComposer", recording_composer)
        monkeypatch.setattr(
            composition_module, "assemble_correction_pipeline_input", recording_assemble
        )
        store = job_store(project_tmp)
        job = queue_candidate(store, f"d1-openai-{case_name}", ROUTE)
        outcome = await run_job(coordinator_for(store, executor, capabilities), job)

    assert outcome.state is CorrectionJobState.AWAITING_CANDIDATE_REVIEW, outcome.reason_code
    assert composer_seen == [expected_composer]
    assert assemble_seen == [expected_assembled]
