"""Production eligibility, source geometry and executor guards for Images Edit routes (R2 WP7).

Evidence class: ``unit`` and ``mock_contract``. A ``self_hosted`` route may be production
eligible only when its bound evidence is a live qualification of that exact endpoint;
the rule holds at load time, in the coordinator and in the executor. A ``third_party``
route is evaluation-only. Source geometry is refused before transport, never resized.
The live-qualified evidence here is test-owned; it is not a live result.
"""

from __future__ import annotations

import hashlib
import io
import time
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
import yaml
from PIL import Image
from prompt_token_fakes import counter_for, fake_contract, fake_counter
from pydantic import ValidationError
from test_candidate_coordinator import job_store, passed_result, queue_candidate
from test_candidate_coordinator import route as coordinator_route
from test_candidate_coordinator import settings as coordinator_settings
from test_correction_pipeline import pipeline_input
from test_openai_images_correction_route import (
    DUMMY_KEY,
    MODEL,
    ROOT,
    ROUTE,
    Registry,
    Runtime,
    Visual,
    build_executor,
    coordinator_for,
    evidence_document,
    executor_with_listener_envelope,
    profile_payload,
    resolved_for,
    run_job,
)
from test_openai_images_editor import edit_request
from test_support_assembly import _reference_binding
from test_support_assembly import _request as support_request

import image_correction.correction_production as production_module
import image_correction.openai_images_correction_route as route_module
from image_correction.candidate_coordinator import (
    CandidateCoordinator,
    CandidateExecutionContext,
    CandidateRoute,
    CandidateRouteCallbacks,
    candidate_routes_from_runtime,
)
from image_correction.config import (
    EVALUATION_ONLY_IMAGES_DATA_BOUNDARIES,
    RuntimeSettings,
    load_runtime_settings,
)
from image_correction.correction_composition import technical_profiles_from_runtime
from image_correction.correction_jobs import CorrectionJobState
from image_correction.correction_pipeline import (
    REFERENCE_GEOMETRY_UNSUPPORTED,
    SOURCE_GEOMETRY_UNSUPPORTED,
    SourceGeometryBounds,
)
from image_correction.correction_production import (
    _load_route_capabilities,
    _openai_images_route_config,
)
from image_correction.deterministic_composite import PreservationStrategyName
from image_correction.edit_compiler import (
    compile_edit_instruction,
    compile_flux_correction_edit_instruction,
)
from image_correction.editor_contracts import EditRequest, MaskTransport
from image_correction.openai_images_correction_route import (
    OpenAIImagesCorrectionRouteError,
    OpenAIImagesCorrectionRouteExecutor,
)
from image_correction.openai_images_editor import OpenAIImagesEditCapabilityEvidence
from image_correction.reference_downscale import ReferenceCap
from image_correction.references import BindingDecision
from image_correction.support_assembly import ReferenceImageEvidence
from tests.support.images_edit_mocks import (
    VLLM_OMNI_FLUX2_KLEIN,
    echo_candidate,
    running_mock,
)

LOOPBACK = "http://127.0.0.1:9/v1"


def _route(payload: dict[str, Any]) -> dict[str, Any]:
    route = payload["editor"]["services"][ROUTE]
    assert isinstance(route, dict)
    return route


def _executor_kwargs(resolved: Any) -> dict[str, Any]:
    capabilities = _load_route_capabilities(resolved, ROUTE)
    registry = Registry(capabilities)
    config = _openai_images_route_config(resolved, ROUTE)
    return {
        "resolved": resolved,
        "service_id": ROUTE,
        "capabilities": capabilities,
        "config": config,
        "registry": registry,
        "runtime_loader": lambda: Runtime(registry),
        "technical_profile": technical_profiles_from_runtime(resolved)[ROUTE],
        "sam_client_factory": lambda: None,
        "credential_provider": lambda: DUMMY_KEY,
        # Decision 64: a test-owned counter guards the external FLUX.2 Klein route.
        "prompt_token_counter": counter_for(config),
    }


def _drift_route(resolved: Any, **updates: Any) -> Any:
    services = dict(resolved.settings.editor.services)
    services[ROUTE] = services[ROUTE].model_copy(update=updates)
    editor = resolved.settings.editor.model_copy(update={"services": services})
    return replace(resolved, settings=resolved.settings.model_copy(update={"editor": editor}))


def _never_executed(_context: Any) -> Any:
    pytest.fail("route must not run")


def _callbacks() -> dict[str, CandidateRouteCallbacks]:
    return {
        ROUTE: CandidateRouteCallbacks(
            capability_id=f"{ROUTE}-capability",
            supports=lambda _job_id: True,
            execute=_never_executed,
            cancel_and_cleanup=lambda _job_id: None,
        )
    }


def test_third_party_evaluation_only_is_a_named_user_confirmed_invariant() -> None:
    # The same named invariant is enforced at load time, in the coordinator and in the
    # executor; the three layer tests below exercise each rejection.
    assert frozenset({"third_party"}) == EVALUATION_ONLY_IMAGES_DATA_BOUNDARIES
    assert "self_hosted" not in EVALUATION_ONLY_IMAGES_DATA_BOUNDARIES


def test_load_time_production_eligibility_requires_a_live_qualification() -> None:
    payload = profile_payload()
    _route(payload).update(production_eligible=True, evaluation_only=False)
    with pytest.raises(ValidationError, match="requires live endpoint qualification"):
        RuntimeSettings.model_validate(payload)

    third = yaml.safe_load(
        (ROOT / "configs/external-openai-images.example.yaml").read_text(encoding="utf-8")
    )
    third["editor"]["services"]["external-openai-images"].update(
        production_eligible=True, evaluation_only=False
    )
    with pytest.raises(ValidationError, match="evaluation-only"):
        RuntimeSettings.model_validate(third)
    third["editor"]["services"]["external-openai-images"].update(
        production_eligible=False, evaluation_only=False
    )
    with pytest.raises(ValidationError, match="evaluation-only"):
        RuntimeSettings.model_validate(third)

    # A third-party endpoint can never declare a live production qualification.
    payload = profile_payload()
    payload["editor"]["openai_images"].update(
        data_boundary="third_party", production_qualification="live_endpoint"
    )
    with pytest.raises(ValidationError, match="only a self-hosted"):
        RuntimeSettings.model_validate(payload)


def test_evidence_production_flag_needs_a_live_self_hosted_qualification() -> None:
    OpenAIImagesEditCapabilityEvidence.model_validate(
        evidence_document(LOOPBACK, production_qualified=True)
    )
    for overrides in (
        {"qualification_kind": "contract_probe", "production_qualified": True},
        {"data_boundary": "third_party", "production_qualified": True},
    ):
        document = evidence_document(LOOPBACK, model_variant="operator-declared", **overrides)
        if overrides.get("data_boundary") is None:
            document["model_variant"] = "flux2-klein-4b"
            document["flux_prompt_contract"] = fake_contract().model_dump(mode="json")
        with pytest.raises(ValidationError, match="production qualification requires"):
            OpenAIImagesEditCapabilityEvidence.model_validate(document)


def test_declared_qualification_must_equal_the_bound_evidence(project_tmp: Path) -> None:
    # Declared live_endpoint over contract-probe evidence fails when evidence is bound.
    resolved = resolved_for(project_tmp, LOOPBACK)
    images = resolved.settings.editor.openai_images.model_copy(
        update={"production_qualification": "live_endpoint"}
    )
    editor = resolved.settings.editor.model_copy(update={"openai_images": images})
    drifted = replace(resolved, settings=resolved.settings.model_copy(update={"editor": editor}))
    with pytest.raises(production_module.CorrectionProductionError, match="evidence"):
        _openai_images_route_config(drifted, ROUTE)


def test_coordinator_refuses_unqualified_or_third_party_production_routes(
    project_tmp: Path,
) -> None:
    resolved = resolved_for(project_tmp, LOOPBACK)
    (route,) = candidate_routes_from_runtime(resolved, _callbacks())
    assert route.production_eligible is False
    unqualified = _drift_route(resolved, production_eligible=True, evaluation_only=False)
    with pytest.raises(ValueError, match="lacks live qualification"):
        candidate_routes_from_runtime(unqualified, _callbacks())

    third = resolved_for(project_tmp, LOOPBACK, data_boundary="third_party", allow_cloud=True)
    (route,) = candidate_routes_from_runtime(third, _callbacks())
    assert route.evaluation_only is True
    for updates in (
        {"production_eligible": True, "evaluation_only": False},
        {"production_eligible": False, "evaluation_only": False},
    ):
        with pytest.raises(ValueError, match="evaluation-only"):
            candidate_routes_from_runtime(_drift_route(third, **updates), _callbacks())


def test_route_without_its_endpoint_block_fails_closed_in_every_builder(
    project_tmp: Path,
) -> None:
    resolved = resolved_for(project_tmp, LOOPBACK)
    editor = resolved.settings.editor.model_copy(update={"openai_images": None})
    orphan = replace(resolved, settings=resolved.settings.model_copy(update={"editor": editor}))
    with pytest.raises(ValueError, match="lacks its endpoint settings"):
        candidate_routes_from_runtime(orphan, _callbacks())
    with pytest.raises(production_module.CorrectionProductionError, match="endpoint settings"):
        production_module.correction_production_from_settings(orphan)


def test_executor_refuses_unqualified_or_third_party_production_routes(
    project_tmp: Path,
) -> None:
    resolved = resolved_for(project_tmp, LOOPBACK)
    kwargs = _executor_kwargs(resolved)
    unqualified = _drift_route(resolved, production_eligible=True, evaluation_only=False)
    with pytest.raises(OpenAIImagesCorrectionRouteError, match="live endpoint qualification"):
        OpenAIImagesCorrectionRouteExecutor(**{**kwargs, "resolved": unqualified})

    third = resolved_for(project_tmp, LOOPBACK, data_boundary="third_party", allow_cloud=True)
    third_kwargs = _executor_kwargs(third)
    for updates in (
        {"production_eligible": True, "evaluation_only": False},
        {"production_eligible": False, "evaluation_only": False},
    ):
        with pytest.raises(OpenAIImagesCorrectionRouteError, match="evaluation-only"):
            OpenAIImagesCorrectionRouteExecutor(
                **{**third_kwargs, "resolved": _drift_route(third, **updates)}
            )


def test_live_qualified_self_hosted_route_is_production_eligible_at_every_layer(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    resolved = resolved_for(
        project_tmp, LOOPBACK, production_qualified=True, production_eligible=True
    )
    selected = resolved.settings.editor.services[ROUTE]
    assert selected.production_eligible and not selected.evaluation_only
    config = _openai_images_route_config(resolved, ROUTE)
    assert config.capability_evidence.production_qualified
    (route,) = candidate_routes_from_runtime(resolved, _callbacks())
    assert route.production_eligible is True
    executor = OpenAIImagesCorrectionRouteExecutor(**_executor_kwargs(resolved))
    assert executor._source_geometry is None

    monkeypatch.setattr(
        production_module,
        "requirement_audit_runtime_from_settings",
        lambda _r, **_kwargs: SimpleNamespace(second_reader=None),
    )
    monkeypatch.setattr(
        production_module, "correction_jobs_app_from_runtime", lambda **_k: SimpleNamespace()
    )
    monkeypatch.setattr(
        production_module, "DurableCorrectionRuntime", lambda **kwargs: SimpleNamespace(**kwargs)
    )
    # Decision 64: composition loads the approved counter; a test-owned one stands in.
    monkeypatch.setattr(
        production_module, "openai_images_prompt_token_counter", lambda *_a: fake_counter()
    )
    composition = production_module.correction_production_from_settings(resolved)
    assert composition.route_capability_ids == {ROUTE: f"{ROUTE}-capability"}


@pytest.mark.asyncio
async def test_source_off_the_size_multiple_is_refused_before_transport(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # The 8x8 test source is not a multiple of 16: the preflight refuses it, the candidate
    # policy moves on (here: no further route) and the server is never called.
    with running_mock(
        VLLM_OMNI_FLUX2_KLEIN,
        served_model=MODEL,
        expected_api_key=DUMMY_KEY,
        candidate_factory=echo_candidate,
    ) as mock:
        executor, _, _, capabilities = build_executor(
            project_tmp, mock, monkeypatch, source_size_multiple=16
        )
        store = job_store(project_tmp)
        job = queue_candidate(store, "geometry-job", ROUTE)
        outcome = await run_job(coordinator_for(store, executor, capabilities), job)

    assert mock.requests == []
    assert outcome.state is CorrectionJobState.NEEDS_REVIEW
    assert outcome.reason_code == "candidate_routes_exhausted"
    assert executor._calls == {}


def test_example_profiles_bind_their_documented_geometry_and_variants() -> None:
    expected = {
        "external-vllm-omni-flux2-klein.example.yaml": ("flux2-klein-4b", None, 32, 1_048_576),
        "external-vllm-omni-flux2-klein-9b.example.yaml": (
            "flux2-klein-9b",
            "flux-non-commercial-license",
            32,
            1_048_576,
        ),
        "external-openai-images.example.yaml": ("operator-declared", None, 1, 16_777_216),
        "external-sglang-qwen-image-2-1.example.yaml": (
            "qwen-image-2.1",
            None,
            32,
            16_777_216,
        ),
    }
    for name, (variant, license_ack, multiple, pixels) in expected.items():
        settings = load_runtime_settings(ROOT / "configs" / name, ROOT).settings
        images = settings.editor.openai_images
        assert images is not None
        assert (
            images.model_variant,
            images.model_license_acknowledgement,
            images.source_size_multiple,
            images.max_input_pixels,
            images.production_qualification,
        ) == (variant, license_ack, multiple, pixels, "none"), name
        for route in settings.editor.services.values():
            if route.protocol == "openai_images_edit":
                assert route.evaluation_only and not route.production_eligible, name


def test_nine_b_route_requires_the_exact_license_acknowledgement() -> None:
    path = ROOT / "configs/external-vllm-omni-flux2-klein-9b.example.yaml"
    payload = yaml.safe_load(path.read_text(encoding="utf-8"))
    for value in (None, "apache-2.0"):
        payload["editor"]["openai_images"]["model_license_acknowledgement"] = value
        with pytest.raises(ValidationError):
            RuntimeSettings.model_validate(payload)


def test_third_party_route_needs_cloud_policy_even_without_correction() -> None:
    path = ROOT / "configs/external-openai-images.example.yaml"
    payload = yaml.safe_load(path.read_text(encoding="utf-8"))
    assert payload.get("correction") is None
    assert RuntimeSettings.model_validate(payload).policy.allow_cloud is True
    payload["policy"]["allow_cloud"] = False
    with pytest.raises(ValidationError, match="requires cloud policy approval"):
        RuntimeSettings.model_validate(payload)
    payload["editor"]["services"]["external-openai-images"]["enabled"] = False
    assert RuntimeSettings.model_validate(payload).policy.allow_cloud is False


def _probe_edit(
    project_tmp: Path,
    monkeypatch: pytest.MonkeyPatch,
    probe: Any,
    *,
    deadline_seconds: float = 10.0,
    reference_free: bool = False,
) -> Any:
    """Run ``execute`` with a stand-in composer that hands the real edit closure to ``probe``."""

    resolved = resolved_for(project_tmp, LOOPBACK, reference_free=reference_free)
    kwargs = _executor_kwargs(resolved)
    kwargs["sam_client_factory"] = lambda: SimpleNamespace(
        close=lambda: None, segment=lambda _work: None
    )
    monkeypatch.setattr(
        route_module, "visual_pipeline_verifier_from_settings", lambda *_a, **_k: Visual()
    )
    executor = executor_with_listener_envelope(monkeypatch, **kwargs)
    capabilities = kwargs["capabilities"]

    class ProbeComposer:
        def __init__(
            self,
            *,
            route_resolver: Any,
            sam_executor: Any,
            min_host_contact_fraction: Any,
            host_contact_base_fraction: Any = None,
            optional_policy: Any,
            global_structure: Any,
            global_structure_decides: Any,
            text_mark_shadow: Any,
            text_plan_sha256: str | None,
        ) -> None:
            self.route_resolver = route_resolver
            # The route hands support assembly its configured placement host contact.
            assert min_host_contact_fraction == 0.37
            assert host_contact_base_fraction == 1.0
            assert text_mark_shadow is None
            assert text_plan_sha256 is None

        def compose(self, *_args: Any, **_kwargs: Any) -> Any:
            route = self.route_resolver(capabilities)
            # The route restores the candidate deadline on a copy of the assembled work, so
            # the stand-in carries a real (labelled synthetic) pipeline input.
            return SimpleNamespace(
                work=pipeline_input(), runner=lambda _work: probe(executor, route)
            )

    monkeypatch.setattr(route_module, "ReviewedCorrectionComposer", ProbeComposer)
    # The probe's runner returns the probe's own value, not a pipeline result, so the
    # decision-282c rounds (tested in test_fix282_edit_rounds) pass it through unread.
    monkeypatch.setattr(route_module, "run_edit_rounds", lambda **kwargs: kwargs["first"])
    monkeypatch.setattr(route_module, "global_structure_parameters_from", lambda _settings: None)
    monkeypatch.setattr(route_module, "global_structure_decides_from", lambda _settings: False)
    monkeypatch.setattr(
        route_module,
        "placement_host_contact_fraction",
        lambda settings: 0.37 if settings is executor._resolved.settings else None,
    )
    monkeypatch.setattr(
        route_module,
        "placement_host_contact_base_fraction",
        lambda settings: 1.0 if settings is executor._resolved.settings else None,
    )
    now = time.monotonic()
    context = CandidateExecutionContext(
        job_id="job-probe",
        ordinal=0,
        service_id=ROUTE,
        capability_id=capabilities.capability_id,
        authorization_id=f"auth-job-probe-{ROUTE}",
        support_deadline_monotonic=now + 5,
        deadline_monotonic=now + deadline_seconds,
        max_logical_calls=1,
        max_safe_transport_attempts=1,
        retry_ambiguous_outcomes=False,
        gpu_ids=resolved.settings.execution.gpu_ids,
        max_gpu_workers=resolved.settings.execution.max_gpu_workers,
        cancel_requested=lambda: False,
    )
    return executor.execute(context)


def test_compact_flux_check_b_stops_before_route_network_call(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def overlong(executor: OpenAIImagesCorrectionRouteExecutor, route: Any) -> Any:
        payload = edit_request().model_dump(mode="python")
        payload["references"] = ()
        payload["edits"][0]["reference_ids"] = ()
        payload["edits"][0]["change_instruction"] = "red " * 550
        payload["native_mask"] = None
        payload["selected_mask_transport"] = MaskTransport.NONE
        payload["capabilities"] = executor._capabilities
        request = EditRequest.model_validate(payload)
        instruction = compile_flux_correction_edit_instruction(request)
        # R3-A1: the route compiles through its configured projection, so identity is
        # checked by output: the reference-free v1 route sends the compact projection.
        assert route.compiler(request) == instruction

        async def forbidden(*_args: Any) -> Any:
            raise AssertionError("network adapter must not run")

        monkeypatch.setattr(executor, "_check_sent_source", lambda *_args: None)
        monkeypatch.setattr(executor, "_run_call", forbidden)
        return route.editor(request, instruction)

    result = _probe_edit(project_tmp, monkeypatch, overlong, reference_free=True)
    assert result.status.value == "unsupported"
    assert result.reason_codes == ("flux_prompt_budget_unsupported",)


def test_reference_flux_check_b_stops_before_route_network_call(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def overlong(executor: OpenAIImagesCorrectionRouteExecutor, route: Any) -> Any:
        payload = edit_request().model_dump(mode="python")
        payload["edits"][0]["change_instruction"] = "red " * 550
        payload["native_mask"] = None
        payload["selected_mask_transport"] = MaskTransport.NONE
        payload["capabilities"] = executor._capabilities
        request = EditRequest.model_validate(payload)
        instruction = compile_edit_instruction(request)

        async def forbidden(*_args: Any) -> Any:
            raise AssertionError("network adapter must not run")

        monkeypatch.setattr(executor, "_check_sent_source", lambda *_args: None)
        monkeypatch.setattr(executor, "_run_call", forbidden)
        return route.editor(request, instruction)

    result = _probe_edit(project_tmp, monkeypatch, overlong)
    assert result.status.value == "unsupported"
    assert result.reason_codes == ("flux_prompt_budget_unsupported",)


def _request_for(executor: OpenAIImagesCorrectionRouteExecutor, **updates: Any) -> Any:
    request = edit_request().model_copy(update={"capabilities": executor._capabilities})
    # Unvalidated copies model a request that changed after the reviewed authorization.
    return request.model_copy(update=updates)


def test_edit_guard_refuses_a_request_that_gained_a_mask_or_region_guide(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def gained_guide(executor: Any, route: Any) -> Any:
        return route.editor(_request_for(executor, region_guide=object()), None)

    with pytest.raises(OpenAIImagesCorrectionRouteError, match="gained a mask"):
        _probe_edit(project_tmp, monkeypatch, gained_guide)

    def gained_mask(executor: Any, route: Any) -> Any:
        request = _request_for(executor)
        assert request.native_mask is not None  # the shared fixture carries a mask
        return route.editor(request, None)

    with pytest.raises(OpenAIImagesCorrectionRouteError, match="gained a mask"):
        _probe_edit(project_tmp, monkeypatch, gained_mask)


def test_edit_guard_refuses_changed_capabilities(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def changed(executor: Any, route: Any) -> Any:
        other = executor._capabilities.model_copy(update={"max_concurrent_requests": 3})
        return route.editor(_request_for(executor, capabilities=other), None)

    with pytest.raises(OpenAIImagesCorrectionRouteError, match="capability changed"):
        _probe_edit(project_tmp, monkeypatch, changed)


def test_edit_guard_times_out_when_transport_capacity_stays_exhausted(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def exhausted(executor: Any, route: Any) -> Any:
        far = time.monotonic() + 60
        slots = executor._transport_slots
        held = 0
        while slots.acquire(deadline=time.monotonic() + 0.01, cancelled=lambda: False):
            held += 1
        assert held == executor._config.max_concurrent_requests
        try:
            request = _request_for(executor, native_mask=None, region_guide=None)
            started = time.monotonic()
            with pytest.raises(TimeoutError, match="capacity deadline"):
                route.editor(request, None)
            assert time.monotonic() - started < 5
            assert far > time.monotonic()
        finally:
            for _ in range(held):
                slots.release()
        return "probed"

    assert _probe_edit(project_tmp, monkeypatch, exhausted, deadline_seconds=0.4) == "probed"


def _png_bytes(width: int, height: int) -> bytes:
    output = io.BytesIO()
    Image.new("RGB", (width, height), (80, 90, 100)).save(output, format="PNG")
    return output.getvalue()


def _with_reference(support: Any, reference: bytes) -> Any:
    """Bind one accepted reference of the given bytes to a placement support request."""

    # R3-A1: the sent reference is named by the ENTITY it is bound to; a plan without
    # one is refused before transport (reference_subject_missing).
    base = support_request(
        kind="footprint",
        reference=True,
        capabilities=support.capabilities,
        editor_seed=11,
        reference_subject="target item",
    )
    assert base.evidence is not None
    binding = _reference_binding(BindingDecision.ACCEPTED).model_copy(
        update={"reference_sha256": hashlib.sha256(reference).hexdigest()}
    )
    return replace(
        base,
        job_id=support.job_id,
        max_image_pixels=4096,
        evidence=replace(
            base.evidence,
            reference_bindings=(binding,),
            reference_images={
                "ref1": ReferenceImageEvidence("ref1", "reference-image-1", reference)
            },
        ),
    )


async def _run_with_fallback(
    project_tmp: Path,
    executor: OpenAIImagesCorrectionRouteExecutor,
    capabilities: Any,
    job_id: str,
) -> tuple[Any, list[str], list[Any]]:
    """Run the Images route first and a recording fallback route second."""

    calls: list[str] = []
    results: list[Any] = []
    unexpected: list[Exception] = []

    def images(context: CandidateExecutionContext) -> Any:
        calls.append(context.service_id)
        try:
            result = executor.execute(context)
        except Exception as exc:
            unexpected.append(exc)
            raise
        results.append(result)
        return result

    def fallback(context: CandidateExecutionContext) -> Any:
        calls.append(context.service_id)
        return passed_result(context.job_id)

    store = job_store(project_tmp)
    job = queue_candidate(store, job_id, ROUTE, "fallback")
    coordinator = CandidateCoordinator(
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
                execute=images,
                cancel_and_cleanup=executor.cancel_and_cleanup,
            ),
            coordinator_route("fallback", fallback, lambda: None),
        ),
        settings=coordinator_settings(
            ROUTE,
            "fallback",
            support_timeout_seconds=5.0,
            candidate_timeout_seconds=20.0,
            shutdown_timeout_seconds=2.0,
        ),
    )
    outcome = await run_job(coordinator, job)
    if unexpected:
        raise unexpected[0]
    return outcome, calls, results


# Decision 63 at test scale: the 8x8 source fits a 64-pixel input budget, references are
# sent under a 16-pixel cap, and raw references are admitted up to a 100-pixel ceiling
# that lies above the input budget.
_SMALL_REFERENCE_ROUTE: dict[str, Any] = {
    "source_size_multiple": 1,
    "max_input_pixels": 64,
    "reference_max_pixels": 16,
    "max_raw_reference_pixels": 100,
}


@pytest.mark.asyncio
async def test_oversized_reference_is_an_advanceable_refusal_before_transport(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Decision 63: the 11x11 reference exceeds the 100-pixel raw ceiling. The adapter would
    # refuse it only after the route committed; the route preflight refuses it first.
    with running_mock(
        VLLM_OMNI_FLUX2_KLEIN,
        served_model=MODEL,
        expected_api_key=DUMMY_KEY,
        candidate_factory=echo_candidate,
    ) as mock:
        executor, registry, _, capabilities = build_executor(
            project_tmp, mock, monkeypatch, **_SMALL_REFERENCE_ROUTE
        )
        # The preflight and the decode bound are the raw ceiling, not the input budget.
        assert executor._source_geometry.max_reference_pixels == 100
        assert executor._source_geometry.max_pixels == 64
        assert executor._reference_cap == ReferenceCap(
            max_pixels=16,
            size_multiple=1,
            max_decode_pixels=100,
            max_aspect_error=0.02,
            size_policy="one_size",  # the committed vLLM-Omni example (decision 447)
            long_side=1536,  # the example's reference_long_side (decision 349)
        )
        authorization = registry.for_job_route("reference-job", ROUTE)
        authorization.support_request = _with_reference(
            authorization.support_request, _png_bytes(11, 11)
        )
        outcome, calls, results = await _run_with_fallback(
            project_tmp, executor, capabilities, "reference-job"
        )

    assert mock.requests == []
    assert calls == [ROUTE, "fallback"]
    (refused,) = results
    assert refused.reason_codes == (REFERENCE_GEOMETRY_UNSUPPORTED,)
    assert refused.editor_result is None
    assert outcome.state is CorrectionJobState.AWAITING_CANDIDATE_REVIEW
    assert executor._calls == {}


@pytest.mark.parametrize(
    ("unset", "long_side", "shrink"),
    [(False, 1536, True), (True, None, False)],
    ids=["set", "null"],
)
def test_the_route_cap_follows_the_profiles_reference_long_side(
    project_tmp: Path,
    monkeypatch: pytest.MonkeyPatch,
    unset: bool,
    long_side: int | None,
    shrink: bool,
) -> None:
    # Decision 349: the same value as the generation reference send; null refuses, never shrinks.
    with running_mock(
        VLLM_OMNI_FLUX2_KLEIN,
        served_model=MODEL,
        expected_api_key=DUMMY_KEY,
        candidate_factory=echo_candidate,
    ) as mock:
        executor, _registry, _, _capabilities = build_executor(
            project_tmp, mock, monkeypatch, reference_long_side_unset=unset
        )
    assert executor._config.reference_long_side == long_side
    cap = executor._reference_cap
    assert cap is not None and (cap.long_side, cap.shrink) == (long_side, shrink)


@pytest.mark.asyncio
async def test_reference_within_the_budget_still_reaches_the_server(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Control for the refusal above (decision 63): a 9x9 reference lies above the input
    # budget and the cap but under the raw ceiling, so it is downscaled and uploaded.
    original = _png_bytes(9, 9)
    with running_mock(
        VLLM_OMNI_FLUX2_KLEIN,
        served_model=MODEL,
        expected_api_key=DUMMY_KEY,
        candidate_factory=echo_candidate,
    ) as mock:
        executor, registry, _, capabilities = build_executor(
            project_tmp, mock, monkeypatch, **_SMALL_REFERENCE_ROUTE
        )
        authorization = registry.for_job_route("reference-ok-job", ROUTE)
        authorization.support_request = _with_reference(authorization.support_request, original)
        _, calls, results = await _run_with_fallback(
            project_tmp, executor, capabilities, "reference-ok-job"
        )

    (received,) = mock.requests
    _source_part, reference_part = received.image_parts()
    with Image.open(io.BytesIO(reference_part.data)) as sent:
        assert sent.size == (4, 4)
    assert calls[0] == ROUTE
    (result,) = results
    (record,) = result.sent_references
    assert (record.original_width, record.original_height, record.max_pixels) == (9, 9, 16)
    assert record.original_sha256 == hashlib.sha256(original).hexdigest()


@pytest.mark.asyncio
async def test_reference_above_the_route_cap_is_downscaled_before_transport(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Decision 55 with a non-default cap: a 32x32 reference above the 256-pixel cap reaches
    # the server as 16x16 bytes, and the result records the original and the sent image.
    original = _png_bytes(32, 32)
    with running_mock(
        VLLM_OMNI_FLUX2_KLEIN,
        served_model=MODEL,
        expected_api_key=DUMMY_KEY,
        candidate_factory=echo_candidate,
    ) as mock:
        executor, registry, _, capabilities = build_executor(
            project_tmp,
            mock,
            monkeypatch,
            source_size_multiple=1,
            max_input_pixels=4_096,
            reference_max_pixels=256,
        )
        assert executor._config.reference_max_pixels == 256
        assert executor._reference_cap is not None
        assert executor._reference_cap.max_pixels == 256
        authorization = registry.for_job_route("reference-cap-job", ROUTE)
        authorization.support_request = _with_reference(authorization.support_request, original)
        _, calls, results = await _run_with_fallback(
            project_tmp, executor, capabilities, "reference-cap-job"
        )

    assert calls[0] == ROUTE
    (received,) = mock.requests
    source_part, reference_part = received.image_parts()
    with Image.open(io.BytesIO(reference_part.data)) as sent:
        assert sent.size == (16, 16)
    # The indexed projection names the reference by its bound noun and image number.
    (prompt,) = received.fields()["prompt"]
    assert "Image 2 shows the target item." in prompt
    assert "Use the target item from image 2." in prompt
    (result,) = results
    (record,) = result.sent_references
    assert record.original_sha256 == hashlib.sha256(original).hexdigest()
    assert (record.original_width, record.original_height) == (32, 32)
    assert (record.sent_width, record.sent_height, record.max_pixels) == (16, 16, 256)
    assert record.sent_sha256 == hashlib.sha256(reference_part.data).hexdigest()
    assert source_part.data != reference_part.data


def test_route_executor_refuses_a_reference_cap_that_drifted_from_the_binding(
    project_tmp: Path,
) -> None:
    resolved = resolved_for(
        project_tmp,
        LOOPBACK,
        source_size_multiple=1,
        max_input_pixels=4_096,
        reference_max_pixels=1_024,
    )
    kwargs = _executor_kwargs(resolved)
    OpenAIImagesCorrectionRouteExecutor(**kwargs)
    config = kwargs["config"]
    for drift in ({"reference_max_pixels": 256}, {"max_raw_reference_pixels": 4_096}):
        with pytest.raises(OpenAIImagesCorrectionRouteError, match="identity differs"):
            OpenAIImagesCorrectionRouteExecutor(
                **{**kwargs, "config": config.model_copy(update=drift)}
            )


@pytest.mark.asyncio
async def test_source_above_the_pixel_cap_is_refused_and_the_next_route_runs(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Scaled-down stand-in for the vLLM-Omni 1 MP cap: the 64-pixel source exceeds 63.
    with running_mock(
        VLLM_OMNI_FLUX2_KLEIN,
        served_model=MODEL,
        expected_api_key=DUMMY_KEY,
        candidate_factory=echo_candidate,
    ) as mock:
        executor, _, _, capabilities = build_executor(
            project_tmp,
            mock,
            monkeypatch,
            source_size_multiple=1,
            max_input_pixels=63,
            reference_max_pixels=16,
        )
        outcome, calls, results = await _run_with_fallback(
            project_tmp, executor, capabilities, "source-cap-job"
        )

    assert mock.requests == []
    assert calls == [ROUTE, "fallback"]
    (refused,) = results
    assert refused.reason_codes == (SOURCE_GEOMETRY_UNSUPPORTED,)
    assert outcome.state is CorrectionJobState.AWAITING_CANDIDATE_REVIEW


def test_vllm_omni_example_geometry_needs_listener_envelope_evidence(
    project_tmp: Path,
) -> None:
    # The external evidence describes the client grid and pixel limit. A receiving
    # source-side envelope needs independent evidence of the actual listener.
    resolved = resolved_for(
        project_tmp, LOOPBACK, source_size_multiple=32, max_input_pixels=1_048_576
    )
    example = load_runtime_settings(
        ROOT / "configs/external-vllm-omni-flux2-klein.example.yaml", ROOT
    ).settings.editor.openai_images
    assert example is not None
    assert (example.source_size_multiple, example.max_input_pixels) == (32, 1_048_576)
    executor = OpenAIImagesCorrectionRouteExecutor(**_executor_kwargs(resolved))
    assert executor._source_geometry is None


def test_preflight_matches_listener_geometry_envelope(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from types import SimpleNamespace

    resolved = resolved_for(
        project_tmp, LOOPBACK, source_size_multiple=32, max_input_pixels=16_777_216
    )
    kwargs = _executor_kwargs(resolved)
    listener = SimpleNamespace(
        deployment_mode="managed_local",
        backend="sdxl_inpaint",
        source_min_side=32,
        source_max_side=1536,
        source_max_pixels=16_777_216,
        source_size_multiple=32,
        max_total_reference_pixels=524_288,
    )
    monkeypatch.setattr(type(resolved.settings.editor), "managed_listener_for", lambda *_: listener)
    executor = OpenAIImagesCorrectionRouteExecutor(**kwargs)
    bounds = executor._source_geometry
    assert bounds is not None
    assert bounds.admits(1536, 1280)
    assert not bounds.admits(1600, 1280)


def test_nine_b_route_with_acknowledgement_and_live_evidence_is_production_eligible(
    project_tmp: Path,
) -> None:
    # User decision 2026-09-25 (STATUS item 13a, N034 decision 7): a self-hosted 9B route
    # may be production-eligible once it acknowledges its license and has live evidence.
    resolved = resolved_for(
        project_tmp,
        LOOPBACK,
        production_qualified=True,
        production_eligible=True,
        model_variant="flux2-klein-9b",
        model_license_acknowledgement="flux-non-commercial-license",
    )
    selected = resolved.settings.editor.services[ROUTE]
    assert selected.production_eligible and not selected.evaluation_only
    assert _openai_images_route_config(resolved, ROUTE).model_variant == "flux2-klein-9b"
    (route,) = candidate_routes_from_runtime(resolved, _callbacks())
    assert route.production_eligible is True
    OpenAIImagesCorrectionRouteExecutor(**_executor_kwargs(resolved))

    with pytest.raises(ValidationError, match="license acknowledgement"):
        resolved_for(
            project_tmp,
            LOOPBACK,
            production_qualified=True,
            production_eligible=True,
            model_variant="flux2-klein-9b",
            model_license_acknowledgement=None,
        )


def test_live_qualification_requires_a_full_runtime_commit() -> None:
    accepted = (
        "v0.30.0rc1:59db6a4285e9086391efc85a6eff6030a6294878",
        "59db6a4285e9086391efc85a6eff6030a6294878",
    )
    rejected = (
        "main:f9c2791460b3",
        "v0.30.0rc1",
        "v0.30.0rc1:59DB6A4285E9086391EFC85A6EFF6030A6294878",
        "v0.30.0rc1:59db6a4285e9086391efc85a6eff6030a62948781",
    )
    for revision in (*accepted, *rejected):
        payload = profile_payload()
        payload["editor"]["openai_images"].update(
            production_qualification="live_endpoint", runtime_revision=revision
        )
        if revision in accepted:
            RuntimeSettings.model_validate(payload)
            continue
        with pytest.raises(ValidationError, match="full 40-hex runtime commit"):
            RuntimeSettings.model_validate(payload)
        # Without a live qualification the short revision stays a valid example value.
        payload["editor"]["openai_images"]["production_qualification"] = "none"
        RuntimeSettings.model_validate(payload)


def test_reference_pixel_bound_is_validated() -> None:
    base = {"min_side": 1, "max_side": 8, "max_pixels": 64, "size_multiple": 1}
    assert SourceGeometryBounds(**base).admits_reference(10_000, 10_000)
    for bad in (0, -1, True, 1.5):
        with pytest.raises(ValueError, match="reference pixel bound"):
            SourceGeometryBounds(**base, max_reference_pixels=bad)  # type: ignore[arg-type]
