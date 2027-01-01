"""CPU-only boundaries for the reviewed Gemini evaluation route."""

from __future__ import annotations

import asyncio
import hashlib
import threading
import time
from collections.abc import Callable
from contextvars import copy_context
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace

import pytest
import yaml
from test_candidate_coordinator import passed_result
from test_gemini_editor import instruction_only_request
from test_support_assembly import PROMPT, SOURCE, _png, _request

import image_correction.gemini_correction_route as route_module
import image_correction.gemini_smoke as gemini_smoke_module
from image_correction.candidate_coordinator import CandidateExecutionContext
from image_correction.config import (
    RuntimeSettings,
    load_runtime_settings,
    resolve_runtime_settings,
)
from image_correction.correction_composition import (
    PipelineTechnicalVerifier,
    TechnicalVerificationProfile,
)
from image_correction.correction_pipeline import SourceGeometryBounds
from image_correction.correction_production import _load_route_capabilities
from image_correction.deterministic_composite import (
    NATIVE_ONLY_PRESERVATION,
    CandidateColorMetadata,
    PreservationStrategy,
    PreservationStrategyName,
)
from image_correction.editor_contracts import (
    CapabilityEvidenceBinding,
    ConcurrencyEvidence,
    ConcurrencyMode,
    EditorResult,
    EditorResultStatus,
    ImageDescriptor,
    ImageMediaType,
    ImagePayload,
    ImageRole,
    ImageSize,
    MaskTransport,
    RawCandidateProvenance,
)
from image_correction.gemini_correction_route import (
    GeminiCorrectionRouteError,
    GeminiCorrectionRouteExecutor,
    _OwnedGeminiCall,
    _TransportGate,
    gemini_logical_edit_id,
)
from image_correction.gemini_editor import (
    GEMINI_BACKEND_ID,
    GEMINI_RUNTIME_REVISION,
    gemini_adapter_settings_from_runtime,
    gemini_editor_capabilities_from_settings,
)
from image_correction.gemini_models import GEMINI_REVIEWED_MODELS
from image_correction.support_assembly import assemble_correction_pipeline_input
from image_correction.technical_verifier import TechnicalCheckId, TechnicalCheckStatus
from tests.registry_authority_fixtures import request_for_reviewed_support

_CANCELLATION_TEST_WATCHDOG_SECONDS = 30.0


class _NoExteriorJudge:
    """Labelled visual double base: the mask-free Gemini route binds the exterior judge
    eagerly (decision 289a); these box-plan tests never call it."""

    def complete_inline(self, *_args: object, **_kwargs: object) -> str:
        raise AssertionError("labelled double: no exterior judgement expected")

    def verification_slot_refusal(self) -> None:
        # Edf1008: the route asks the verifier for its slot before any editor work.
        return None


def _profile():  # type: ignore[no-untyped-def]
    root = Path(__file__).resolve().parents[2]
    return load_runtime_settings(root / "configs/r1-c06-three-route-evaluation.example.yaml", root)


def _profile_payload() -> dict[str, object]:
    root = Path(__file__).resolve().parents[2]
    with (root / "configs/r1-c06-three-route-evaluation.example.yaml").open(
        encoding="utf-8"
    ) as handle:
        payload = yaml.safe_load(handle)
    assert isinstance(payload, dict)
    return payload


def test_three_route_profile_is_explicit_and_does_not_load_evidence_or_secret() -> None:
    resolved = _profile()
    correction = resolved.settings.correction
    assert correction is not None
    assert correction.candidate_policy.ordered_service_ids == ("flux2-klein", "sdxl", "gemini-c06")
    selected = resolved.settings.editor.services["gemini-c06"]
    assert selected.evaluation_only and not selected.production_eligible
    assert selected.gemini_mask_transport == "none"
    assert resolved.settings.editor.gemini.transport_retries == 0
    assert correction.technical_verification["gemini-c06"].fixed_canvas_width == 1536
    assert correction.technical_verification["gemini-c06"].fixed_canvas_height == 1024
    capability = _load_route_capabilities(resolved, "gemini-c06")
    assert capability.provider_id == "gemini"
    assert capability.mask_transport is MaskTransport.NONE
    assert capability.max_concurrent_requests == 1


def test_logical_edit_id_is_stable_and_route_ordinal_specific() -> None:
    first = gemini_logical_edit_id("job-1", "gemini-c06", 2)
    assert first == gemini_logical_edit_id("job-1", "gemini-c06", 2)
    assert first != gemini_logical_edit_id("job-2", "gemini-c06", 2)
    assert first != gemini_logical_edit_id("job-1", "gemini-c06", 1)
    assert first != gemini_logical_edit_id("job-1", "other", 2)
    with pytest.raises(ValueError, match="identity"):
        gemini_logical_edit_id("job-1", "gemini-c06", -1)


def test_gemini_route_profile_overrides_and_invalid_controls_fail_closed() -> None:
    payload = _profile_payload()
    payload["editor"]["services"]["gemini-c06"]["gemini_mask_transport"] = "visual_hint"
    payload["editor"]["gemini"]["thinking_level"] = "high"
    payload["editor"]["gemini"]["request_timeout_seconds"] = 77.5
    payload["correction"]["technical_verification"]["gemini-c06"]["fixed_canvas_width"] = 1024
    root = Path(__file__).resolve().parents[2]
    resolved = resolve_runtime_settings(RuntimeSettings.model_validate(payload), root)
    assert _load_route_capabilities(resolved, "gemini-c06").mask_transport is (
        MaskTransport.VISUAL_HINT
    )
    adapter = gemini_adapter_settings_from_runtime(resolved)
    assert adapter.thinking_level == "high"
    assert adapter.timeout_seconds == 77.5
    assert (
        resolved.settings.correction.technical_verification["gemini-c06"].fixed_canvas_width == 1024
    )  # type: ignore[union-attr]

    payload["editor"]["services"]["gemini-c06"]["gemini_mask_transport"] = "native_mask"
    with pytest.raises(ValueError, match="gemini_mask_transport"):
        RuntimeSettings.model_validate(payload)
    payload["editor"]["services"]["gemini-c06"]["gemini_mask_transport"] = "none"
    payload["editor"]["services"]["gemini-c06"]["production_eligible"] = True
    with pytest.raises(ValueError, match="production eligible"):
        RuntimeSettings.model_validate(payload)


def test_gemini_evidence_path_hash_pair_and_project_containment_are_required() -> None:
    payload = _profile_payload()
    selected = payload["editor"]["services"]["gemini-c06"]
    selected["gemini_concurrency_evidence_path"] = "../outside.json"
    with pytest.raises(ValueError, match="paired"):
        RuntimeSettings.model_validate(payload)
    selected["gemini_concurrency_evidence_sha256"] = "a" * 64
    root = Path(__file__).resolve().parents[2]
    with pytest.raises(ValueError, match="Path traversal"):
        resolve_runtime_settings(RuntimeSettings.model_validate(payload), root)


def test_second_read_report_substitution_cannot_mint_concurrency(
    monkeypatch, project_tmp: Path
) -> None:
    from image_correction.correction_production import (
        CorrectionProductionError,
        _load_route_capabilities,
    )

    runs = project_tmp / "runs"
    runs.mkdir()
    report = runs / "gemini-qa-report.json"
    first_bytes = b'{"report":"A"}'
    report.write_bytes(first_bytes)
    first_digest = hashlib.sha256(first_bytes).hexdigest()
    second_digest = hashlib.sha256(b'{"report":"B"}').hexdigest()
    payload = _profile_payload()
    selected = payload["editor"]["services"]["gemini-c06"]
    selected["gemini_concurrency_evidence_path"] = "runs/gemini-qa-report.json"
    selected["gemini_concurrency_evidence_sha256"] = first_digest
    resolved = resolve_runtime_settings(RuntimeSettings.model_validate(payload), project_tmp)
    second_read = ConcurrencyEvidence(
        binding=CapabilityEvidenceBinding(
            evidence_id="gemini-substituted-report",
            report_sha256=second_digest,
            backend_id=GEMINI_BACKEND_ID,
            model_revision=GEMINI_REVIEWED_MODELS[
                gemini_adapter_settings_from_runtime(resolved).model_id
            ].hosted_revision,
            runtime_revision=GEMINI_RUNTIME_REVISION,
        ),
        mode=ConcurrencyMode.REQUEST_OVERLAP,
        observed_concurrent_requests=2,
    )
    monkeypatch.setattr(
        gemini_smoke_module,
        "load_gemini_concurrency_evidence",
        lambda *_a, **_k: second_read,
    )
    with pytest.raises(CorrectionProductionError, match="capability evidence"):
        _load_route_capabilities(resolved, "gemini-c06")


@pytest.mark.parametrize("mode", [MaskTransport.NONE, MaskTransport.VISUAL_HINT])
def test_support_union_is_diagnostic_for_both_gemini_profiles(mode: MaskTransport) -> None:
    capabilities = gemini_editor_capabilities_from_settings(_profile(), mask_transport=mode)
    work = assemble_correction_pipeline_input(
        _request(kind="footprint", capabilities=capabilities),
        preservation_strategy=NATIVE_ONLY_PRESERVATION,
        host_contact_base_fraction=1.0,
    )
    assert work.support_status.value == "ready"
    assert work.diagnostic_support_mask_png is not None
    assert work.edit_request is not None
    assert work.edit_request.native_mask is None
    if mode is MaskTransport.NONE:
        assert work.edit_request.region_guide is None
    else:
        assert work.edit_request.region_guide is not None
        assert work.edit_request.region_guide.image.data == work.diagnostic_support_mask_png
    candidate_bytes = _png((200, 20, 30))
    digest = hashlib.sha256(candidate_bytes).hexdigest()
    candidate = ImagePayload(
        descriptor=ImageDescriptor(
            image_id="candidate-diagnostic",
            role=ImageRole.CANDIDATE,
            sha256=digest,
            media_type=ImageMediaType.PNG,
            size=work.edit_request.source.descriptor.size,
            byte_count=len(candidate_bytes),
        ),
        data=candidate_bytes,
    )
    editor_result = EditorResult(
        request_id=work.edit_request.request_id,
        capability_id=capabilities.capability_id,
        status=EditorResultStatus.COMPLETED,
        candidate=candidate,
        provenance=RawCandidateProvenance(
            provenance_id="diagnostic-provenance",
            request_id=work.edit_request.request_id,
            capability_id=capabilities.capability_id,
            raw_candidate_image_id=candidate.descriptor.image_id,
            raw_candidate_sha256=digest,
            raw_candidate_byte_count=len(candidate_bytes),
            raw_candidate_retained=True,
        ),
    )
    verifier = PipelineTechnicalVerifier(
        TechnicalVerificationProfile(
            preservation_metric=None,
            max_outside_support_change_ratio=0.0,
            max_protected_change_ratio=0.0,
            pixel_change_threshold=0,
            outside_support_mode="gate",
            max_candidate_bytes=1_000_000,
            max_image_pixels=64,
            fixed_canvas_width=8,
            fixed_canvas_height=8,
            preservation=NATIVE_ONLY_PRESERVATION,
        ),
        diagnostic_support_mask_png=work.diagnostic_support_mask_png,
    )
    report = verifier(work.edit_request, editor_result)
    leakage = next(
        item for item in report.checks if item.check_id is TechnicalCheckId.OUTSIDE_SUPPORT_CHANGES
    )
    assert leakage.status is not TechnicalCheckStatus.UNVERIFIABLE


def _executor(  # type: ignore[no-untyped-def]
    monkeypatch, *, rights_ok: bool = True, user_mask: bytes | None = None
):
    resolved = _profile()
    capabilities = gemini_editor_capabilities_from_settings(
        resolved, mask_transport=MaskTransport.NONE
    )
    support = _request(kind="global", capabilities=capabilities)
    policy = support.policy.model_copy(update={"allow_cloud": True})
    support = replace(support, policy=policy)
    authorization = SimpleNamespace(
        job_id="job-1",
        actor_id="actor-1",
        service_id="gemini-c06",
        authorization_id="authorization-1",
        capability_id=capabilities.capability_id,
        support_request=support,
        visual_context=object(),
    )

    class Registry:
        def __init__(self) -> None:
            self.validations = 0

        def for_job_route(self, job_id: str, service_id: str):  # type: ignore[no-untyped-def]
            assert (job_id, service_id) == ("job-1", "gemini-c06")
            return authorization

        def resolve_authority(self, value):  # type: ignore[no-untyped-def]
            from tests.registry_authority_fixtures import review_registry

            assert value is authorization
            return review_registry(
                Path(__file__).resolve().parents[2],
                value.support_request.reviewed_plan,
                policy=value.support_request.policy,
                source_bytes=value.support_request.source_bytes,
            )[1]

        def validate_destination_now(self, *_args: object, **_kwargs: object) -> None:
            self.validations += 1
            if not rights_ok:
                raise ValueError("cloud rights expired")

        def prepare_destination_dispatch(self, authorization, **kwargs):
            self.validate_destination_now(authorization, **kwargs)
            return object()

        def admit_destination_dispatch(self, admission, authorization):
            assert admission is not None
            if not rights_ok:
                raise ValueError("cloud rights expired")

        def resolve_placement(self, *_args: object, **_kwargs: object) -> None:
            """The labeled route double contains no F4 proposal."""
            return None

    class Runtime:
        def load_request_assets(self, *_args, **kwargs):  # type: ignore[no-untyped-def]
            assert kwargs["cloud_editor"] is True
            return SimpleNamespace(
                request=request_for_reviewed_support(authorization.support_request, PROMPT),
                source_bytes=SOURCE,
                references=object(),
                user_mask=user_mask,
                user_references=(),
            )

    registry = Registry()
    monkeypatch.setattr(route_module, "gemini_call_ledger_from_runtime", lambda _r: object())
    executor = GeminiCorrectionRouteExecutor(
        resolved=resolved,
        service_id="gemini-c06",
        capabilities=capabilities,
        registry=registry,  # type: ignore[arg-type]
        runtime_loader=lambda: Runtime(),  # type: ignore[arg-type]
        technical_profile=TechnicalVerificationProfile(
            preservation_metric=None,
            max_outside_support_change_ratio=0.0,
            max_protected_change_ratio=0.0,
            pixel_change_threshold=0,
            outside_support_mode="gate",
            max_candidate_bytes=1_000_000,
            max_image_pixels=4_194_304,
            fixed_canvas_width=1536,
            fixed_canvas_height=1024,
            preservation=NATIVE_ONLY_PRESERVATION,
        ),
        sam_client_factory=lambda: SimpleNamespace(  # type: ignore[arg-type]
            close=lambda: None,
            segment=lambda _work: pytest.fail("fake support must not call SAM"),
        ),
    )
    now = time.monotonic()
    context = CandidateExecutionContext(
        job_id="job-1",
        ordinal=2,
        service_id="gemini-c06",
        capability_id=capabilities.capability_id,
        authorization_id="authorization-1",
        support_deadline_monotonic=now + 4,
        deadline_monotonic=now + 5,
        max_logical_calls=1,
        max_safe_transport_attempts=1,
        retry_ambiguous_outcomes=False,
        gpu_ids=resolved.settings.execution.gpu_ids,
        max_gpu_workers=resolved.settings.execution.max_gpu_workers,
        cancel_requested=lambda: False,
        **(
            {"dispatch_cancel_requested": lambda: False}
            if "dispatch_cancel_requested" in CandidateExecutionContext.__dataclass_fields__
            else {}
        ),
    )
    return executor, context, registry, capabilities


def _source_bound_request(capabilities):  # type: ignore[no-untyped-def]
    request = instruction_only_request(capabilities)
    source = request.source.model_copy(
        update={
            "data": SOURCE,
            "descriptor": request.source.descriptor.model_copy(
                update={
                    "sha256": hashlib.sha256(SOURCE).hexdigest(),
                    "byte_count": len(SOURCE),
                    # The editor checks the decoded size of the bytes it sends (decision 1216).
                    "size": ImageSize(width=8, height=8),
                }
            ),
        }
    )
    return request.model_copy(
        update={
            "source": source,
            "regions": tuple(
                item.model_copy(update={"source_sha256": source.descriptor.sha256})
                for item in request.regions
            ),
        }
    )


def test_cloud_rights_failure_stops_before_support_secret_and_ledger(monkeypatch) -> None:
    executor, context, registry, _ = _executor(monkeypatch, rights_ok=False)
    monkeypatch.setattr(
        route_module,
        "visual_pipeline_verifier_from_settings",
        lambda *_a, **_k: pytest.fail("visual work must not start"),
    )
    with pytest.raises(ValueError, match="cloud rights expired"):
        executor.execute(context)
    assert registry.validations == 1


@pytest.mark.parametrize("mask", [None, b"verified-user-mask"])
def test_durable_route_changes_edit_id_and_owns_async_call(  # type: ignore[no-untyped-def]
    monkeypatch, mask
) -> None:
    executor, context, registry, capabilities = _executor(monkeypatch, user_mask=mask)
    composed: list[object] = []
    request = _source_bound_request(capabilities)
    seen: list[str] = []
    closed: list[str] = []

    class Adapter:
        def __init__(self, *_args) -> None:  # type: ignore[no-untyped-def]
            pass

        async def edit(  # type: ignore[no-untyped-def]
            self, request, _instruction, *, pre_dispatch_validate, pre_dispatch_prepare, deadline
        ):
            assert deadline > 0
            await asyncio.to_thread(pre_dispatch_prepare)
            pre_dispatch_validate()
            seen.append(request.request_id)
            await asyncio.sleep(0)
            return EditorResult(
                request_id=request.request_id,
                capability_id=request.capabilities.capability_id,
                status=EditorResultStatus.FAILED,
                reason_codes=("dummy_provider_failure",),
            )

    class Work:
        edit_request = request
        diagnostic_support_mask_png = b"test-owned-support-mask"

        def model_copy(self, *, update):  # type: ignore[no-untyped-def]
            result = Work()
            result.edit_request = update.get("edit_request", self.edit_request)
            return result

    class Composer:
        def __init__(  # type: ignore[no-untyped-def]
            self,
            *,
            route_resolver,
            sam_executor,
            min_host_contact_fraction,
            optional_policy,
            global_structure,
            global_structure_decides,
            host_contact_base_fraction=None,
            text_mark_shadow=None,
            text_plan_sha256=None,
        ):
            self.route_resolver = route_resolver
            contacts.append(min_host_contact_fraction)
            policies.append(optional_policy)

        def compose(  # type: ignore[no-untyped-def]
            self, _execution_id, support_request, **_kwargs
        ):
            composed.append(support_request)
            route = self.route_resolver(capabilities)
            assert route is not None

            def run(work):  # type: ignore[no-untyped-def]
                from image_correction.edit_compiler import compile_edit_instruction

                result = route.editor(
                    work.edit_request, compile_edit_instruction(work.edit_request)
                )
                assert result.status is EditorResultStatus.FAILED
                return passed_result("job-1")

            return SimpleNamespace(work=Work(), runner=run)

    class Visual(_NoExteriorJudge):
        def __call__(self, *_args):  # type: ignore[no-untyped-def]
            return None

        def close(self) -> None:
            closed.append("visual")

    monkeypatch.setattr(route_module, "GeminiEditorAdapter", Adapter)
    monkeypatch.setattr(route_module, "ReviewedCorrectionComposer", Composer)
    # The route hands support assembly its configured placement host contact.
    contacts: list[object] = []
    policies: list[object] = []
    monkeypatch.setattr(
        route_module,
        "placement_host_contact_fraction",
        lambda settings: 0.37 if settings is executor._resolved.settings else None,
    )
    monkeypatch.setattr(
        route_module,
        "visual_pipeline_verifier_from_settings",
        lambda *_a, **_k: Visual(),
    )
    monkeypatch.setattr(route_module, "SecretLoader", lambda _paths: object())
    assert executor.execute(context).job_id == "job-1"
    assert contacts == [0.37]
    # Decision 384: the digest-checked stored mask, and only it, reaches support assembly.
    assert [item.user_mask for item in composed] == [mask]  # type: ignore[attr-defined]
    # Decision 319(3): the route hands the composer the profile's optional-check policy.
    from image_correction.correction_composition import optional_check_policy_from

    assert policies == [optional_check_policy_from(executor._resolved.settings)]
    assert seen == [gemini_logical_edit_id("job-1", "gemini-c06", 2)]
    assert registry.validations == 4
    assert closed == ["visual"]
    assert executor._calls == {}


def test_a_refused_verifier_slot_stops_the_gemini_job_before_any_editor_work(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Edf1008b: no slot refuses as a known route refusal, before composing or editing."""

    from image_correction.candidate_coordinator import CandidateRouteRefusalError
    from image_correction.deterministic_composite import (
        ROUTE_ELIGIBILITY_REFUSALS,
        VERIFIER_SLOT_UNAVAILABLE,
    )

    executor, context, _registry, _capabilities = _executor(monkeypatch)
    closed: list[str] = []
    composed: list[object] = []

    class Visual(_NoExteriorJudge):
        def verification_slot_refusal(self) -> str:
            return "window_exhausted"

        def close(self) -> None:
            closed.append("visual")

    class Composer:
        def __init__(self, **_kwargs: object) -> None:
            composed.append("constructed")

    monkeypatch.setattr(route_module, "ReviewedCorrectionComposer", Composer)
    monkeypatch.setattr(
        route_module, "visual_pipeline_verifier_from_settings", lambda *_a, **_k: Visual()
    )
    monkeypatch.setattr(route_module, "SecretLoader", lambda _paths: object())
    with pytest.raises(
        route_module.VerifierSlotRefusalError, match="verifier_slot_unavailable:window_exhausted"
    ) as caught:
        executor.execute(context)
    assert isinstance(caught.value, CandidateRouteRefusalError)
    assert isinstance(caught.value, route_module.GeminiCorrectionRouteError)
    assert caught.value.code == VERIFIER_SLOT_UNAVAILABLE
    assert VERIFIER_SLOT_UNAVAILABLE in ROUTE_ELIGIBILITY_REFUSALS
    assert composed == []
    assert closed == ["visual"]
    assert executor._calls == {}


def test_the_gemini_route_composes_the_verifier_with_the_live_job_cancellation(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """R-261: the verifier sees a cancel of this job and the end of the owned call."""

    executor, context, _registry, _capabilities = _executor(monkeypatch)
    job = threading.Event()
    predicates: list[Callable[[], bool]] = []

    class Visual(_NoExteriorJudge):
        def verification_slot_refusal(self) -> str:
            return "window_exhausted"

        def close(self) -> None:
            return None

    def compose(*_args: object, cancel_requested: Callable[[], bool], **_kwargs: object) -> Visual:
        assert cancel_requested() is False
        job.set()
        assert cancel_requested() is True
        job.clear()
        predicates.append(cancel_requested)
        return Visual()

    monkeypatch.setattr(route_module, "visual_pipeline_verifier_from_settings", compose)
    with pytest.raises(route_module.VerifierSlotRefusalError):
        executor.execute(replace(context, cancel_requested=job.is_set))
    assert [predicate() for predicate in predicates] == [True]


@pytest.mark.parametrize(
    ("max_resolution", "planned", "multiple"),
    [
        (None, False, None),
        (64, True, None),
        (64, False, None),
        (128, False, None),
        (64, True, 16),
        (64, True, 32),
    ],
)
def test_max_resolution_revalidates_the_reviewed_source(  # type: ignore[no-untyped-def]
    monkeypatch, max_resolution, planned, multiple
) -> None:
    """Decision 35: only a downscaling route may send a source other than the reviewed one.

    The durable store is then revalidated against the reviewed digest, never the sent one.
    QA P3-5: the sent source must be the planned downscale of the reviewed bytes; any
    other image, or any image on a route whose source already fits, is refused.
    Hardening P3-e: the check uses the route's own source-geometry multiple, so a
    64x48 downscale is refused when the route's geometry requires a multiple of 32.
    """

    import io
    import sys

    import test_support_assembly as assembly_fixtures
    from PIL import Image

    from image_correction.deterministic_composite import canonical_rgba8, downscaled_png

    # A 128x96 reviewed source: a route bounded at 64 sends its bicubic 64x48 downscale.
    gradient = Image.new("RGB", (128, 96))
    gradient.putdata([(x, y * 2, (x + y) % 256) for y in range(96) for x in range(128)])
    buffer = io.BytesIO()
    gradient.save(buffer, format="PNG")
    large = buffer.getvalue()
    monkeypatch.setattr(assembly_fixtures, "SOURCE", large)
    monkeypatch.setattr(assembly_fixtures, "SOURCE_SHA", hashlib.sha256(large).hexdigest())
    monkeypatch.setattr(sys.modules[__name__], "SOURCE", large)
    executor, context, registry, capabilities = _executor(monkeypatch)
    assert executor._source_geometry is None
    if multiple is not None:
        executor._source_geometry = SourceGeometryBounds(
            min_side=1, max_side=4096, max_pixels=4_194_304, size_multiple=multiple
        )
    accepted = planned and multiple != 32
    executor._technical_profile = replace(
        executor._technical_profile,
        preservation=PreservationStrategy(
            mask_dilation_px=0,
            name=PreservationStrategyName.DETERMINISTIC_COMPOSITE,
            inner_feather_px=0,
            png_compress_level=6,
            max_final_bytes=1_000_000,
            max_image_pixels=4_194_304,
            max_feather_pixel_passes=1 << 30,
            candidate_color_metadata=CandidateColorMetadata.UNDECLARED,
            restore_resample="bicubic",
            max_resolution=max_resolution,
            source_resample="bicubic",
            mask_dilation_scope="all",
        ),
    )
    reviewed = _source_bound_request(capabilities)
    decoded = canonical_rgba8(large, max_image_pixels=4_194_304, role="source")
    sent_bytes = (
        downscaled_png(
            decoded,
            (64, 48),
            6,
            source_resample="bicubic",
        )
        if planned
        else _png((1, 2, 3))
    )
    sent_source = reviewed.source.model_copy(
        update={
            "data": sent_bytes,
            "descriptor": reviewed.source.descriptor.model_copy(
                update={
                    "image_id": "source-1.sent",
                    "sha256": hashlib.sha256(sent_bytes).hexdigest(),
                    "byte_count": len(sent_bytes),
                }
            ),
        }
    )
    sent = reviewed.model_copy(
        update={
            "source": sent_source,
            "regions": tuple(
                item.model_copy(update={"source_sha256": sent_source.descriptor.sha256})
                for item in reviewed.regions
            ),
        }
    )
    dispatched: list[str] = []
    raised: list[BaseException] = []

    class Adapter:
        def __init__(self, *_args) -> None:  # type: ignore[no-untyped-def]
            pass

        async def edit(  # type: ignore[no-untyped-def]
            self, request, _instruction, *, pre_dispatch_validate, pre_dispatch_prepare, deadline
        ):
            assert deadline > 0
            await asyncio.to_thread(pre_dispatch_prepare)
            pre_dispatch_validate()
            dispatched.append(request.source.descriptor.sha256)
            return EditorResult(
                request_id=request.request_id,
                capability_id=request.capabilities.capability_id,
                status=EditorResultStatus.FAILED,
                reason_codes=("dummy_provider_failure",),
            )

    class Work:
        edit_request = sent
        diagnostic_support_mask_png = b"test-owned-support-mask"

        def model_copy(self, *, update):  # type: ignore[no-untyped-def]
            result = Work()
            result.edit_request = update.get("edit_request", self.edit_request)
            return result

    class Composer:
        def __init__(  # type: ignore[no-untyped-def]
            self,
            *,
            route_resolver,
            sam_executor,
            min_host_contact_fraction,
            optional_policy,
            global_structure,
            global_structure_decides,
            host_contact_base_fraction=None,
            text_mark_shadow=None,
            text_plan_sha256=None,
        ):
            self.route_resolver = route_resolver

        def compose(self, *_args, **_kwargs):  # type: ignore[no-untyped-def]
            route = self.route_resolver(capabilities)
            assert route is not None

            def run(work):  # type: ignore[no-untyped-def]
                from image_correction.edit_compiler import compile_edit_instruction

                # The route and its sent-source check share one geometry.
                assert route.source_geometry is executor._source_geometry
                try:
                    route.editor(work.edit_request, compile_edit_instruction(work.edit_request))
                except Exception as error:  # the test records the route's refusal
                    raised.append(error)
                return passed_result("job-1")

            return SimpleNamespace(work=Work(), runner=run)

    class Visual(_NoExteriorJudge):
        def __call__(self, *_args):  # type: ignore[no-untyped-def]
            return None

        def close(self) -> None:
            pass

    monkeypatch.setattr(route_module, "GeminiEditorAdapter", Adapter)
    monkeypatch.setattr(route_module, "ReviewedCorrectionComposer", Composer)
    monkeypatch.setattr(
        route_module, "visual_pipeline_verifier_from_settings", lambda *_a, **_k: Visual()
    )
    monkeypatch.setattr(route_module, "SecretLoader", lambda _paths: object())
    assert executor.execute(context).job_id == "job-1"
    if not accepted:
        assert [str(error) for error in raised] == ["Gemini source changed"]
        # Refused after the per-call revalidation and before any provider dispatch.
        assert dispatched == [] and registry.validations == 2
    else:
        # The sent source reaches the provider; each revalidation used the reviewed digest.
        assert raised == [] and dispatched == [sent_source.descriptor.sha256]
        assert registry.validations == 4


def test_route_cancellation_drains_async_adapter_before_releasing_ownership(monkeypatch) -> None:
    executor, context, _, capabilities = _executor(monkeypatch)
    request = _source_bound_request(capabilities)
    started = threading.Event()
    settled = threading.Event()
    closed = threading.Event()
    abort_start = threading.Event()
    results: list[object] = []
    errors: list[Exception] = []
    hang_timeout = _CANCELLATION_TEST_WATCHDOG_SECONDS

    class Adapter:
        def __init__(self, *_args) -> None:  # type: ignore[no-untyped-def]
            pass

        async def edit(  # type: ignore[no-untyped-def]
            self, _request, _instruction, *, pre_dispatch_validate, pre_dispatch_prepare, deadline
        ):
            assert deadline > 0
            await asyncio.to_thread(pre_dispatch_prepare)
            pre_dispatch_validate()
            started.set()
            try:
                async with asyncio.timeout(hang_timeout):
                    await asyncio.Event().wait()
            finally:
                await asyncio.sleep(0.01)
                settled.set()
            raise AssertionError("cancelled adapter continued")

    class Work:
        edit_request = request
        diagnostic_support_mask_png = b"test-owned-support-mask"

        def model_copy(self, *, update):  # type: ignore[no-untyped-def]
            value = Work()
            value.edit_request = update.get("edit_request", self.edit_request)
            return value

    class Visual(_NoExteriorJudge):
        def __call__(self, *_args):  # type: ignore[no-untyped-def]
            return None

        def close(self) -> None:
            closed.set()

    class Composer:
        def __init__(  # type: ignore[no-untyped-def]
            self,
            *,
            route_resolver,
            sam_executor,
            min_host_contact_fraction,
            optional_policy,
            global_structure,
            global_structure_decides,
            host_contact_base_fraction=None,
            text_mark_shadow=None,
            text_plan_sha256=None,
        ):
            self.route_resolver = route_resolver

        def compose(self, *_args, **_kwargs):  # type: ignore[no-untyped-def]
            route = self.route_resolver(capabilities)
            assert route is not None

            def run(work):  # type: ignore[no-untyped-def]
                from image_correction.edit_compiler import compile_edit_instruction

                result = route.editor(
                    work.edit_request, compile_edit_instruction(work.edit_request)
                )
                assert result.status is EditorResultStatus.CANCELLED
                return passed_result("job-1")

            return SimpleNamespace(work=Work(), runner=run)

    monkeypatch.setattr(route_module, "GeminiEditorAdapter", Adapter)
    monkeypatch.setattr(route_module, "ReviewedCorrectionComposer", Composer)
    monkeypatch.setattr(
        route_module, "visual_pipeline_verifier_from_settings", lambda *_a, **_k: Visual()
    )
    monkeypatch.setattr(route_module, "SecretLoader", lambda _paths: object())

    def run() -> None:
        try:
            results.append(executor.execute(context))
        except Exception as error:
            errors.append(error)

    deadline = time.monotonic() + hang_timeout
    context = replace(
        context,
        deadline_monotonic=deadline,
        support_deadline_monotonic=deadline,
        cancel_requested=abort_start.is_set,
        dispatch_cancel_requested=abort_start.is_set,
    )
    worker = threading.Thread(target=copy_context().run, args=(run,))
    worker.start()
    try:
        assert started.wait(hang_timeout), errors
    finally:
        # Retain cancellation if the test worker has yet to register an owned call.
        if not started.is_set():
            abort_start.set()
        try:
            executor.cancel_and_cleanup(context.job_id)
        finally:
            worker.join(hang_timeout)
            assert not worker.is_alive()
    assert not errors
    assert settled.is_set() and closed.is_set()
    assert executor._calls == {}
    assert len(results) == 1


def test_cloud_route_id_and_source_hash_cannot_change(monkeypatch) -> None:
    executor, context, _, _ = _executor(monkeypatch)
    with pytest.raises(GeminiCorrectionRouteError, match="controls"):
        executor.execute(replace(context, service_id="other"))
    with pytest.raises(GeminiCorrectionRouteError, match="controls"):
        executor.execute(replace(context, max_safe_transport_attempts=2))
    # Decision 322: a configurable logical-call count above the supported one is named.
    for count in (2, 5_000):
        with pytest.raises(
            GeminiCorrectionRouteError, match=r"logical-call count .* not supported"
        ):
            executor.execute(replace(context, max_logical_calls=count))
    with pytest.raises(GeminiCorrectionRouteError, match="controls"):
        executor.execute(replace(context, capability_id="other"))
    assert hashlib.sha256(SOURCE).hexdigest() == (
        executor._registry.for_job_route(
            "job-1", "gemini-c06"
        ).support_request.reviewed_plan.provenance.source_sha256
    )


def test_transport_gate_wakes_cancelled_waiter_and_bounds_overload() -> None:
    gate = _TransportGate(1)
    hang_timeout = _CANCELLATION_TEST_WATCHDOG_SECONDS
    assert gate.acquire(deadline=time.monotonic() + hang_timeout, cancelled=lambda: False)
    cancelled = threading.Event()
    waiting = threading.Event()
    outcome: list[bool] = []

    def check_cancelled() -> bool:
        waiting.set()
        return cancelled.is_set()

    def wait_for_slot() -> None:
        outcome.append(
            gate.acquire(deadline=time.monotonic() + hang_timeout, cancelled=check_cancelled)
        )

    worker = threading.Thread(target=wait_for_slot)
    worker.start()
    try:
        assert waiting.wait(hang_timeout)
        assert not gate.acquire(deadline=time.monotonic(), cancelled=lambda: False)
    finally:
        cancelled.set()
        gate.wake()
        worker.join(hang_timeout)
        gate.release()
    assert not worker.is_alive()
    assert outcome == [False]
    assert gate.acquire(deadline=time.monotonic() + 1, cancelled=lambda: False)
    gate.release()


def test_owned_async_call_drains_after_threadsafe_cancellation() -> None:
    owned = _OwnedGeminiCall()
    started = threading.Event()
    settled = threading.Event()
    closed: list[str] = []
    hang_timeout = _CANCELLATION_TEST_WATCHDOG_SECONDS
    owned.own_cleanup(lambda: closed.append("request-client"))

    async def provider() -> EditorResult:
        started.set()
        try:
            async with asyncio.timeout(hang_timeout):
                await asyncio.Event().wait()
        finally:
            await asyncio.sleep(0.01)
            settled.set()
        raise AssertionError("provider cancellation was ignored")

    def run() -> None:
        async def call() -> None:
            task = asyncio.create_task(provider())
            owned.register(asyncio.get_running_loop(), task)
            try:
                await task
            except asyncio.CancelledError:
                pass
            finally:
                owned.clear()

        asyncio.run(call())

    worker = threading.Thread(target=run)
    worker.start()
    try:
        assert started.wait(hang_timeout)
    finally:
        try:
            owned.cancel()
        finally:
            worker.join(hang_timeout)
            assert not worker.is_alive()
    assert settled.is_set()
    owned.cancel()
    assert closed == ["request-client"]


def _assert_resume_gap_refusal(project_tmp, monkeypatch, mode, turns):
    """Real route/editor/ledger with labelled authority/composition/transport doubles."""
    from types import SimpleNamespace

    import test_gemini_editor as ed

    import image_correction.gemini_correction_route as gm
    from image_correction.gemini_call_ledger import GeminiCallLedger
    from image_correction.gemini_editor import GeminiEditorAdapter
    from image_correction.reference_prompt_compiler import compile_gemini_instruction
    from image_correction.sqlite_driver import SqlitePolicy

    executor, context, registry, capabilities = _executor(monkeypatch)
    ledger = GeminiCallLedger(
        project_tmp,
        ".tmp/route.sqlite3",
        sqlite_policy=SqlitePolicy("stdlib", "3.51.3", "CPU legacy-driver probe"),
        image_edit_limit=5,
        planner_limit=6,
        busy_timeout_ms=5_000,
    )
    executor._ledger = ledger
    request = _source_bound_request(capabilities)
    active_loop = None
    valid = True
    order = []
    loop_thread = None
    results = []

    def invalidate():
        nonlocal valid
        valid = False
        order.append(mode)

    def schedule(remaining):
        if remaining:
            active_loop.call_soon(schedule, remaining - 1)
        else:
            invalidate()

    def validate(*args, **kwargs):
        registry.validations += 1
        if mode == "revoked" and not valid:
            raise ValueError("cloud rights expired")
        if active_loop is not None:
            order.append("validated")
            active_loop.call_soon_threadsafe(schedule, turns)

    registry.validate_destination_now = validate

    original_prepare = registry.prepare_destination_dispatch

    def prepare(*args, **kwargs):
        assert threading.get_ident() != loop_thread
        token = original_prepare(*args, **kwargs)
        processed = threading.Event()

        def mark_after_invalidation():
            if valid:
                active_loop.call_soon(mark_after_invalidation)
            else:
                processed.set()

        active_loop.call_soon_threadsafe(mark_after_invalidation)
        assert processed.wait(30)
        return token

    def admit(token, authorization):
        assert threading.get_ident() == loop_thread
        order.append("admit")
        if mode == "revoked" and not valid:
            raise ValueError("cloud rights revoked")
        assert token is not None

    registry.prepare_destination_dispatch = prepare
    registry.admit_destination_dispatch = admit
    registry.resolve_authority = lambda _: object()
    if mode == "cancel_flag":
        controls = {"cancel_requested": lambda: not valid}
        if "dispatch_cancel_requested" in CandidateExecutionContext.__dataclass_fields__:
            controls["dispatch_cancel_requested"] = lambda: not valid
        context = replace(context, **controls)
    if mode in ("deadline", "support_deadline"):
        real_clock = gm.time.monotonic
        monkeypatch.setattr(
            gm,
            "time",
            SimpleNamespace(
                monotonic=lambda: (
                    real_clock()
                    if valid
                    else (
                        context.deadline_monotonic
                        if mode == "deadline"
                        else context.support_deadline_monotonic
                    )
                    + 1
                )
            ),
        )

    class Transport(ed.FakeInteractions):
        async def create(self, **kwargs):
            order.append("dispatch-valid" if valid else "dispatch-invalid")
            return await super().create(**kwargs)

    durable_cancel_requested = context.cancel_requested

    def durable_cancel():
        if active_loop is not None and active_loop.is_running():
            assert threading.get_ident() != loop_thread, "durable cancellation on event loop"
        return durable_cancel_requested()

    context = replace(context, cancel_requested=durable_cancel)
    transport = Transport(ed.interaction())
    factory = ed.FakeClientFactory(transport)

    class Adapter(GeminiEditorAdapter):
        def __init__(self, settings, loader, call_ledger):
            super().__init__(settings, loader, call_ledger, client_factory=factory)

        async def edit(self, *args, **kwargs):
            nonlocal active_loop, loop_thread
            active_loop = asyncio.get_running_loop()
            loop_thread = threading.get_ident()
            return await super().edit(*args, **kwargs)

    class Work:
        edit_request = request
        diagnostic_support_mask_png = b"test-owned-mask"

        def model_copy(self, *, update):
            result = Work()
            result.edit_request = update.get("edit_request", self.edit_request)
            return result

    class Composer:
        def __init__(self, *, route_resolver, **kwargs):
            self.resolver = route_resolver

        def compose(self, *args, **kwargs):
            route = self.resolver(capabilities)

            def run(work):
                result = route.editor(
                    work.edit_request, compile_gemini_instruction(work.edit_request)
                )
                results.append(result)
                return passed_result("job-1")

            return SimpleNamespace(work=Work(), runner=run)

    monkeypatch.setattr(gm, "GeminiEditorAdapter", Adapter)
    monkeypatch.setattr(gm, "ReviewedCorrectionComposer", Composer)

    class Visual(_NoExteriorJudge):
        def __call__(self, *args):
            pass

        def close(self):
            pass

    monkeypatch.setattr(gm, "visual_pipeline_verifier_from_settings", lambda *a, **kw: Visual())
    monkeypatch.setattr(gm, "SecretLoader", lambda _: ed.FakeSecretLoader())
    executor.execute(context)
    assert mode in order
    assert not transport.calls, order
    assert results[0].reason_codes == ("gemini_destination_revalidation_failed",)
    assert executor._calls == {}
    assert all(client.closed and client.aio.closed for client in factory.clients)


@pytest.mark.parametrize("mode", ["revoked", "cancel_flag", "deadline", "support_deadline"])
def test_real_route_resume_gap_refuses(project_tmp, monkeypatch, mode):
    _assert_resume_gap_refusal(project_tmp, monkeypatch, mode, 0)


def test_randomized_route_preparation_interleavings(project_tmp, monkeypatch):
    import random

    rng = random.Random(130)
    for index in range(12):
        child = project_tmp / f"interleaving-{index}"
        child.mkdir()
        mode = rng.choice(["revoked", "cancel_flag", "deadline", "support_deadline"])
        with monkeypatch.context() as context:
            _assert_resume_gap_refusal(child, context, mode, rng.randrange(5))


def _assert_post_admission_boundary(project_tmp, monkeypatch, mode):
    """Real registry/route/editor/ledger; labelled store/composer/SDK doubles."""
    import inspect
    import sys

    import test_gemini_editor as ed
    from test_reviewed_authorizations import _stored_review_probe

    from image_correction.contracts import CorrectionRequest
    from image_correction.gemini_call_ledger import GeminiCallLedger
    from image_correction.gemini_editor import GeminiEditorAdapter
    from image_correction.reference_pipeline import bind_schema_05_request
    from image_correction.reference_prompt_compiler import compile_gemini_instruction
    from image_correction.reviewed_authorizations import ReviewedAuthorizationError
    from image_correction.sqlite_driver import SqlitePolicy
    from image_correction.support_assembly import policy_sha256

    # Test-only hang bounds, not measured latency or production deadlines.
    hang_timeout = 30
    executor, context, route_registry, capabilities = _executor(monkeypatch)
    support = route_registry.for_job_route("job-1", "gemini-c06").support_request

    support = replace(
        support, evidence=replace(support.evidence, policy_sha256=policy_sha256(support.policy))
    )
    store, registry, authorization, _ = _stored_review_probe(support)
    authorization = store.bind(
        replace(authorization, service_id="gemini-c06"), store.payloads["review"]
    )
    executor._registry = registry
    executor._ledger = GeminiCallLedger(
        project_tmp,
        ".tmp/post-admission.sqlite3",
        sqlite_policy=SqlitePolicy("stdlib", "3.51.3", "CPU boundary test"),
        image_edit_limit=5,
        planner_limit=6,
        busy_timeout_ms=5_000,
    )
    durable_request = CorrectionRequest.model_validate_json(store.payloads["request"])
    assets = SimpleNamespace(
        request=durable_request,
        source_bytes=SOURCE,
        references=bind_schema_05_request(durable_request),
        user_mask=None,
        user_references=(),
    )
    executor._runtime_loader = lambda: SimpleNamespace(load_request_assets=lambda *a, **k: assets)
    now = time.monotonic()
    cancel_flag = threading.Event()
    context = replace(
        context,
        authorization_id=authorization.authorization_id,
        support_deadline_monotonic=now + hang_timeout,
        deadline_monotonic=now + hang_timeout,
        dispatch_cancel_requested=cancel_flag.is_set,
    )
    request = _source_bound_request(capabilities)
    order = []
    results = []
    real_clock = time.monotonic
    expired = False

    def clock():
        if expired:
            return (
                context.support_deadline_monotonic
                if mode == "support_deadline"
                else context.deadline_monotonic
            )
        return real_clock()

    monkeypatch.setattr(route_module, "time", SimpleNamespace(monotonic=clock))
    original_admit = registry.admit_destination_dispatch

    def admit(token, selected):
        nonlocal expired
        original_admit(token, selected)
        order.append("admit")
        if mode == "owned_cancel":
            executor._calls[context.job_id].cancelled.set()
        elif mode == "cancel_flag":
            cancel_flag.set()
        elif mode in ("deadline", "support_deadline"):
            expired = True

    monkeypatch.setattr(registry, "admit_destination_dispatch", admit)
    preempted = threading.Event()
    revoked = threading.Event()
    errors = []

    def revoke_after_admission():
        try:
            assert preempted.wait(hang_timeout), "final admission was not reached"
            registry.revoke_destination_dispatch(authorization.authorization_id)
            order.append("revoked")
        except BaseException as error:
            errors.append(error)
        finally:
            revoked.set()

    post_line = None
    if mode == "revoked":
        # Locate the real source line after token consumption, without a frozen line number.
        source, first_line = inspect.getsourcelines(GeminiCorrectionRouteExecutor.execute)
        admission_lines = [
            index
            for index, line in enumerate(source)
            if "self._registry.admit_destination_dispatch(admission, authorization)" in line
        ]
        assert len(admission_lines) == 1
        post_line = next(
            first_line + index
            for index in range(admission_lines[0] + 1, len(source))
            if source[index].lstrip().startswith("if owned.cancelled.is_set()")
        )
    traced_lines = []

    def trace(frame, event, arg):
        if (
            event == "line"
            and frame.f_code.co_filename == route_module.__file__
            and frame.f_code.co_name == "validate_dispatch"
            and frame.f_lineno == post_line
        ):
            traced_lines.append(frame.f_lineno)
            preempted.set()
            assert revoked.wait(hang_timeout), "revocation thread did not settle"
            assert not errors, errors
        return trace

    class Transport(ed.FakeInteractions):
        async def create(self, **kwargs):
            if mode == "revoked":
                assert revoked.is_set() and not errors
                assert authorization.authorization_id in registry._revoked_dispatch_authorizations
            order.append("dispatch")
            return await super().create(**kwargs)

    transport = Transport(ed.interaction())
    factory = ed.FakeClientFactory(transport)

    class Adapter(GeminiEditorAdapter):
        def __init__(self, settings, loader, ledger):
            super().__init__(settings, loader, ledger, client_factory=factory)

        async def edit(self, *args, **kwargs):
            previous_trace = sys.gettrace()
            if mode == "revoked":
                sys.settrace(trace)
            try:
                return await super().edit(*args, **kwargs)
            finally:
                if mode == "revoked":
                    sys.settrace(previous_trace)

    class Work:
        edit_request = request
        diagnostic_support_mask_png = b"test-owned-mask"

        def model_copy(self, *, update):
            result = Work()
            result.edit_request = update.get("edit_request", self.edit_request)
            return result

    class Composer:
        def __init__(self, *, route_resolver, **kwargs):
            self.resolver = route_resolver

        def compose(self, *args, **kwargs):
            route = self.resolver(capabilities)

            def run(work):
                results.append(
                    route.editor(work.edit_request, compile_gemini_instruction(work.edit_request))
                )
                return passed_result("job-1")

            return SimpleNamespace(work=Work(), runner=run)

    monkeypatch.setattr(route_module, "GeminiEditorAdapter", Adapter)
    monkeypatch.setattr(route_module, "ReviewedCorrectionComposer", Composer)

    class Visual(_NoExteriorJudge):
        def __call__(self, *args):
            return None

        def close(self):
            return None

    monkeypatch.setattr(
        route_module, "visual_pipeline_verifier_from_settings", lambda *a, **k: Visual()
    )
    monkeypatch.setattr(route_module, "SecretLoader", lambda _: ed.FakeSecretLoader())
    worker = threading.Thread(target=revoke_after_admission) if mode == "revoked" else None
    if worker is not None:
        worker.start()
    try:
        executor.execute(context)
    finally:
        if worker is not None:
            preempted.set()
            worker.join(hang_timeout)
            assert not worker.is_alive()
    assert not errors, errors
    assert executor._calls == {}
    assert factory.clients and all(c.closed and c.aio.closed for c in factory.clients)
    if mode == "revoked":
        assert traced_lines == [post_line]
        assert order == ["admit", "revoked", "dispatch"]
        assert len(transport.calls) == 1
        assert results[0].status is EditorResultStatus.COMPLETED
        assert authorization.authorization_id in registry._revoked_dispatch_authorizations
        with pytest.raises(ReviewedAuthorizationError, match="revoked"):
            registry.prepare_destination_dispatch(
                authorization, destination_references=assets.references
            )
    else:
        assert order == ["admit"]
        assert not transport.calls
        assert results[0].reason_codes == ("gemini_destination_revalidation_failed",)


@pytest.mark.parametrize("mode", ["owned_cancel", "cancel_flag", "deadline", "support_deadline"])
def test_post_admission_live_controls_refuse_dispatch(project_tmp, monkeypatch, mode):
    _assert_post_admission_boundary(project_tmp, monkeypatch, mode)


def test_real_registry_thread_revocation_after_admission_allows_one_invocation(
    project_tmp, monkeypatch
):
    """Decision 176a: post-handoff revocation is recorded, without recalling work."""
    _assert_post_admission_boundary(project_tmp, monkeypatch, "revoked")


def test_missing_synchronous_cancellation_admission_refuses(monkeypatch):
    executor, context, _, _ = _executor(monkeypatch)
    context = replace(context, dispatch_cancel_requested=None)
    with pytest.raises(GeminiCorrectionRouteError, match="synchronous cancellation"):
        executor.execute(context)
    assert not executor._calls


def test_gemini_route_wires_active_glossary_and_preserves_none_legacy(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Decision 980 / R-250 / R-261: Gemini route binds glossary to compiler & preflight."""

    import test_gemini_editor as ed

    from image_correction.csv_glossary import load_csv_glossary
    from image_correction.gemini_call_ledger import GeminiCallLedger
    from image_correction.gemini_editor import GeminiEditorAdapter
    from image_correction.reference_prompt_compiler import compile_gemini_instruction
    from tests.sqlite_support import TEST_SQLITE_POLICY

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

    executor_base, context, _, capabilities = _executor(monkeypatch)
    base_request = _source_bound_request(capabilities)
    request = base_request.model_copy(
        update={
            "edits": tuple(
                edit.model_copy(update={"change_instruction": viet_prompt}) if idx == 0 else edit
                for idx, edit in enumerate(base_request.edits)
            )
        }
    )

    transport = ed.FakeInteractions(ed.interaction())
    factory = ed.FakeClientFactory(transport)

    class Adapter(GeminiEditorAdapter):
        def __init__(self, settings, loader, _unused_ledger):  # type: ignore[no-untyped-def]
            super().__init__(settings, loader, ledger, client_factory=factory)

    class Work:
        edit_request = request
        diagnostic_support_mask_png = b"test-owned-support-mask"

        def model_copy(self, *, update):  # type: ignore[no-untyped-def]
            result = Work()
            result.edit_request = update.get("edit_request", self.edit_request)
            return result

    class Visual(_NoExteriorJudge):
        def __call__(self, *_args):  # type: ignore[no-untyped-def]
            return None

        def close(self) -> None:
            return None

    compiled_seen: list[object] = []
    results_seen: list[EditorResult] = []
    mismatch_seen: list[EditorResult] = []

    class Composer:
        def __init__(self, *, route_resolver, **kwargs):  # type: ignore[no-untyped-def]
            self.resolver = route_resolver

        def compose(self, *args, **kwargs):  # type: ignore[no-untyped-def]
            route = self.resolver(capabilities)
            assert route is not None

            def run(work):  # type: ignore[no-untyped-def]
                instruction = route.compiler(work.edit_request)
                compiled_seen.append(instruction)
                results_seen.append(route.editor(work.edit_request, instruction))
                mismatch_seen.append(
                    route.editor(work.edit_request, compile_gemini_instruction(work.edit_request))
                )
                return passed_result("job-1")

            return SimpleNamespace(work=Work(), runner=run)

    ledger = GeminiCallLedger(
        Path(__file__).resolve().parents[2],
        project_tmp / "gemini-glossary-ledger.sqlite3",
        sqlite_policy=TEST_SQLITE_POLICY,
        image_edit_limit=10,
        planner_limit=4,
        busy_timeout_ms=5_000,
    )
    monkeypatch.setattr(route_module, "GeminiEditorAdapter", Adapter)
    monkeypatch.setattr(route_module, "ReviewedCorrectionComposer", Composer)
    monkeypatch.setattr(
        route_module, "visual_pipeline_verifier_from_settings", lambda *a, **k: Visual()
    )
    monkeypatch.setattr(route_module, "SecretLoader", lambda _paths: ed.FakeSecretLoader())
    monkeypatch.setattr(route_module, "gemini_call_ledger_from_runtime", lambda _r: ledger)

    # Active non-null glossary propagates through route.compiler and passes GeminiEditorPreflight.
    executor_base._resolved = replace(executor_base._resolved, glossary=glossary)
    executor_base.execute(context)

    expected_active = compile_gemini_instruction(request, glossary=glossary)
    assert compiled_seen == [expected_active]
    assert "traditional Vietnamese wooden settee" in expected_active.text
    assert "bamboo" in expected_active.text
    assert "Trường kỷ" not in expected_active.text
    assert len(results_seen) == 1
    assert results_seen[0].status is EditorResultStatus.COMPLETED
    assert len(transport.calls) == 1
    assert "traditional Vietnamese wooden settee" in str(transport.calls[0]["input"])
    assert "Trường kỷ" not in str(transport.calls[0]["input"])
    # Adapter preflight rejects un-glossaried instruction when active glossary is configured.
    assert mismatch_seen[0].status is EditorResultStatus.FAILED
    assert mismatch_seen[0].reason_codes == ("gemini_instruction_binding_invalid",)

    # Legacy glossary=None preserves exact legacy compiled output.
    compiled_seen.clear()
    results_seen.clear()
    mismatch_seen.clear()
    transport.calls.clear()
    executor_base._resolved = replace(executor_base._resolved, glossary=None)
    executor_base.execute(replace(context, ordinal=3))

    expected_none = compile_gemini_instruction(request)
    assert compiled_seen == [expected_none]
    assert "Trường kỷ" in expected_none.text
    assert results_seen[0].status is EditorResultStatus.COMPLETED

    # Invalid glossary type on a double fails closed instead of silently ignoring.
    executor_base._resolved = SimpleNamespace(  # type: ignore[assignment]
        settings=executor_base._resolved.settings,
        glossary="invalid-glossary",
    )
    with pytest.raises(ValueError, match="CompiledGlossary"):
        executor_base.execute(context)


def _gemini_placement_settings(*, enabled: bool, host_contact_base_fraction: float) -> object:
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


@pytest.mark.parametrize(
    ("placement", "expected_composer", "expected_assembled"),
    [
        (None, None, 1.0),
        (
            _gemini_placement_settings(enabled=False, host_contact_base_fraction=0.25),
            None,
            1.0,
        ),
        (
            _gemini_placement_settings(enabled=True, host_contact_base_fraction=1.0),
            1.0,
            1.0,
        ),
        (
            _gemini_placement_settings(enabled=True, host_contact_base_fraction=0.25),
            0.25,
            0.25,
        ),
    ],
)
def test_gemini_route_forwards_host_contact_base_fraction(
    monkeypatch: pytest.MonkeyPatch,
    placement: object,
    expected_composer: float | None,
    expected_assembled: float,
) -> None:
    """[D1] Gemini correction route forwards placement_host_contact_base_fraction end-to-end."""
    import image_correction.correction_composition as composition_module

    executor, context, _registry, _capabilities = _executor(monkeypatch)
    executor._resolved = replace(
        executor._resolved,
        settings=executor._resolved.settings.model_copy(update={"placement_planning": placement}),
    )

    real_composer = route_module.ReviewedCorrectionComposer
    real_assemble = composition_module.assemble_correction_pipeline_input
    composer_seen: list[object] = []
    assemble_seen: list[object] = []

    def recording_composer(*args: object, **kwargs: object) -> object:
        composer_seen.append(kwargs.get("host_contact_base_fraction"))
        return real_composer(*args, **kwargs)  # type: ignore[arg-type]

    def recording_assemble(*args: object, **kwargs: object) -> object:
        assemble_seen.append(kwargs.get("host_contact_base_fraction"))
        return real_assemble(*args, **kwargs)  # type: ignore[arg-type]

    class Adapter:
        def __init__(self, *_args: object, **_kwargs: object) -> None:
            pass

        async def edit(  # type: ignore[no-untyped-def]
            self,
            request,
            _instruction,
            *,
            pre_dispatch_validate,
            pre_dispatch_prepare,
            deadline,
        ):
            assert deadline > 0
            await asyncio.to_thread(pre_dispatch_prepare)
            pre_dispatch_validate()
            await asyncio.sleep(0)
            return EditorResult(
                request_id=request.request_id,
                capability_id=request.capabilities.capability_id,
                status=EditorResultStatus.FAILED,
                reason_codes=("dummy_provider_failure",),
            )

    class Visual(_NoExteriorJudge):
        def __call__(self, *_args: object, **_kwargs: object) -> None:
            return None

        def close(self) -> None:
            pass

    monkeypatch.setattr(route_module, "GeminiEditorAdapter", Adapter)
    monkeypatch.setattr(route_module, "ReviewedCorrectionComposer", recording_composer)
    monkeypatch.setattr(
        composition_module, "assemble_correction_pipeline_input", recording_assemble
    )
    monkeypatch.setattr(
        route_module,
        "visual_pipeline_verifier_from_settings",
        lambda *_a, **_k: Visual(),
    )
    monkeypatch.setattr(route_module, "SecretLoader", lambda _paths: object())

    result = executor.execute(context)
    assert result.job_id == "job-1"
    assert composer_seen == [expected_composer]
    assert assemble_seen == [expected_assembled]
