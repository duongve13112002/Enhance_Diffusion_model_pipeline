"""CPU contracts with labelled SAM doubles; no live model or provider evidence."""

from __future__ import annotations

import base64
import hashlib
import io
import json
import logging
from dataclasses import replace
from pathlib import Path

import pytest
from hypothesis import given
from hypothesis import strategies as st
from PIL import Image, ImageChops

from image_correction.audit_plan import EditOperationKind
from image_correction.config import SupportPreviewSettings
from image_correction.correction_pipeline import SupportStatus
from image_correction.correction_review_operator import _CandidateDecisionFile, _SupportDecisionFile
from image_correction.deterministic_composite import NATIVE_ONLY_PRESERVATION
from image_correction.evaluation_replay import canonical_plan_sha256
from image_correction.masking import combine_masks, encode_binary_mask, validate_mask_png
from image_correction.sam3_client import Sam3ClientError
from image_correction.support_assembly import (
    CandidateApproval,
    assemble_correction_pipeline_input,
    policy_sha256,
)
from image_correction.support_preview import (
    FrozenSupportPreview,
    PluralCandidateApproval,
    SupportPreviewError,
    canonical_json,
    create_support_preview,
    interaction_envelope,
    validate_frozen_preview,
)
from tests.support.tracked_configs import tracked_configs
from tests.unit.test_deterministic_composite import _inputs, _rgba, _strategy
from tests.unit.test_support_assembly import SamExecutor, _mask, _request


def settings(**values):
    return SupportPreviewSettings(
        **{
            "envelope_dilation_px": 0,
            "max_envelope_fraction": 1.0,
            "max_plural_candidates": 8,
            "preview_max_side": 6,
            "expected_external_sam_provenance": None,
            "relation_envelope_mode": "disabled",
            "same_instance_min_overlap": 0.5,
            "relation_envelope_fraction_ceiling": 0.4,
            "source_selector_box_margin_fraction": 0.1,
            "source_selector_min_mask_inside_fraction": 0.85,
        }
        | values
    )


def frozen_request(*, masks=None, operation=EditOperationKind.ATTRIBUTE, **overrides):
    request = replace(_request(selection="all"), support_preview_settings=settings())
    if operation != EditOperationKind.ATTRIBUTE:
        plan = request.reviewed_plan.plan.model_copy(
            update={
                "edits": tuple(
                    edit.model_copy(update={"operation": operation})
                    for edit in request.reviewed_plan.plan.edits
                )
            }
        )
        replay = request.reviewed_plan.model_copy(
            update={
                "plan": plan,
                "provenance": request.reviewed_plan.provenance.model_copy(
                    update={"plan_sha256": canonical_plan_sha256(plan)}
                ),
            }
        )
        request = replace(
            request,
            reviewed_plan=replay,
            policy=request.policy.model_copy(update={"allow_layout_change": True}),
            evidence=replace(request.evidence, plan_sha256=canonical_plan_sha256(plan)),
        )
        request = replace(
            request, evidence=replace(request.evidence, policy_sha256=policy_sha256(request.policy))
        )
    request = replace(request, **overrides)
    masks = masks if masks is not None else (_mask((1, 2, 3, 5)), _mask((5, 2, 7, 5)))
    executor = SamExecutor(masks, status="detected" if masks else "not_detected")
    payload = create_support_preview(request, executor, max_bytes=1_000_000)
    preview = FrozenSupportPreview.model_validate_json(payload, strict=True)
    region = preview.regions[0]
    if region.candidate_ids:
        approval = PluralCandidateApproval(
            region_id="r-host",
            candidate_ids=region.candidate_ids,
            sam_response_sha256=preview.sam_response_sha256,
            approve_envelope=operation != EditOperationKind.ATTRIBUTE,
            envelope_sha256=region.envelope_sha256,
        )
        evidence = replace(
            request.evidence,
            preview_artifact_id="preview-1",
            preview_sha256=hashlib.sha256(payload).hexdigest(),
            plural_candidates={"r-host": approval},
        )
    else:
        evidence = replace(
            request.evidence,
            preview_artifact_id="preview-1",
            preview_sha256=hashlib.sha256(payload).hexdigest(),
        )
    return replace(request, evidence=evidence, frozen_support_preview=payload), executor, preview


def assemble(request, executor=None):
    return assemble_correction_pipeline_input(
        request,
        sam_executor=executor,
        preservation_strategy=NATIVE_ONLY_PRESERVATION,
        host_contact_base_fraction=1.0,
    )


def test_import_origin_is_the_worktree():
    import image_correction

    assert (
        Path(image_correction.__file__).resolve().parent
        == Path(__file__).resolve().parents[2] / "src" / "image_correction"
    )


def test_plural_support_is_exact_frozen_union_without_live_sam():
    request, executor, preview = frozen_request()
    before = executor.calls
    work = assemble(request, executor)
    assert work.support_status is SupportStatus.READY
    assert executor.calls == before == 1
    assert (
        work.edit_request.native_mask.image.descriptor.sha256
        == combine_masks(
            tuple(
                base64.b64decode(c.mask_png_base64) for c in preview.response.results[0].candidates
            ),
            width=8,
            height=8,
        ).sha256
    )


@given(
    approved=st.lists(
        st.sampled_from(["candidate-1", "candidate-2", "candidate-3", "CANDIDATE-1"]),
        unique=True,
        max_size=4,
    )
)
def test_candidate_set_binding_property(approved):
    request, executor, _ = frozen_request()
    if not approved:
        with pytest.raises(ValueError):
            request.evidence.plural_candidates["r-host"].model_copy(
                update={"candidate_ids": ()}
            )  # model_copy is untrusted; assembly checks it too
            PluralCandidateApproval(
                region_id="r-host",
                candidate_ids=(),
                sam_response_sha256="a" * 64,
                approve_envelope=False,
            )
        return
    approval = request.evidence.plural_candidates["r-host"].model_copy(
        update={"candidate_ids": tuple(approved)}
    )
    request = replace(
        request, evidence=replace(request.evidence, plural_candidates={"r-host": approval})
    )
    work = assemble(request, executor)
    assert (work.support_status is SupportStatus.READY) == (
        set(approved) == {"candidate-1", "candidate-2"}
    )
    assert executor.calls == 1


@pytest.mark.parametrize(
    "field,value",
    [
        ("job_id", "other-job"),
        ("config_sha256", "f" * 64),
        ("plan_sha256", "f" * 64),
        ("source_sha256", "f" * 64),
        ("policy_sha256", "f" * 64),
    ],
)
def test_manifest_cross_binding_refuses(field, value):
    request, executor, preview = frozen_request()
    payload = canonical_json(preview.model_copy(update={field: value}).model_dump(mode="json"))
    request = replace(
        request,
        frozen_support_preview=payload,
        evidence=replace(request.evidence, preview_sha256=hashlib.sha256(payload).hexdigest()),
    )
    assert assemble(request, executor).support_status is SupportStatus.NEEDS_REVIEW
    assert executor.calls == 1


@pytest.mark.parametrize("payload", [None, b"{}", b"changed"])
def test_missing_or_corrupt_frozen_preview_never_calls_sam(payload):
    request, executor, _ = frozen_request()
    assert assemble(replace(request, frozen_support_preview=payload), executor).edit_request is None
    assert executor.calls == 1


def test_cap_and_zero_are_pre_debit_review_outcomes():
    request, _, preview = frozen_request(masks=())
    assert preview.regions[0].reason_code == "sam_no_candidates"
    assert assemble(request).edit_request is None
    request, _, preview = frozen_request(support_preview_settings=settings(max_plural_candidates=1))
    assert preview.regions[0].reason_code == "plural_candidate_limit_exceeded"
    assert assemble(request).support_reason_code == "plural_candidate_limit_exceeded"


def test_singleton_all_uses_frozen_candidate_without_envelope():
    mask = _mask((1, 1, 3, 3))
    request, _, _ = frozen_request(masks=(mask,), operation=EditOperationKind.INTERACTION)
    work = assemble(request)
    assert work.support_status is SupportStatus.READY
    assert work.edit_request.native_mask.image.data == mask


def test_layout_policy_and_operation_allowlist_and_missing_consent():
    request, _, _ = frozen_request()
    approval = request.evidence.plural_candidates["r-host"].model_copy(
        update={"approve_envelope": True}
    )
    request = replace(
        request, evidence=replace(request.evidence, plural_candidates={"r-host": approval})
    )
    assert assemble(request).support_reason_code == "envelope_not_permitted_for_operation"
    request, _, _ = frozen_request(operation=EditOperationKind.INTERACTION)
    approval = request.evidence.plural_candidates["r-host"].model_copy(
        update={"approve_envelope": False}
    )
    assert (
        assemble(
            replace(
                request, evidence=replace(request.evidence, plural_candidates={"r-host": approval})
            )
        ).support_reason_code
        == "interaction_envelope_not_approved"
    )
    policy = request.policy.model_copy(update={"allow_layout_change": False})
    changed = replace(
        request,
        policy=policy,
        evidence=replace(request.evidence, policy_sha256=policy_sha256(policy)),
    )
    # The old preview cannot be rebound to a policy that denies layout changes.
    assert assemble(changed).support_reason_code == "layout_change_not_permitted"


def test_envelope_digest_area_and_protected_gap_are_checked():
    request, _, preview = frozen_request(operation=EditOperationKind.INTERACTION)
    work = assemble(request)
    region = preview.regions[0]
    assert work.edit_request.native_mask.image.descriptor.sha256 == region.envelope_sha256
    assert hashlib.sha256(work.diagnostic_support_mask_png).hexdigest() == region.envelope_sha256
    protected = replace(
        request, evidence=replace(request.evidence, protected_masks=(_mask((3, 2, 5, 5)),))
    )
    assert assemble(protected).support_reason_code == "protected_support_conflict"
    approval = request.evidence.plural_candidates["r-host"].model_copy(
        update={"envelope_sha256": "f" * 64}
    )
    assert (
        assemble(
            replace(
                request, evidence=replace(request.evidence, plural_candidates={"r-host": approval})
            )
        ).support_reason_code
        == "envelope_digest_mismatch"
    )
    request, _, preview = frozen_request(
        operation=EditOperationKind.INTERACTION,
        support_preview_settings=settings(max_envelope_fraction=0.1),
    )
    assert preview.regions[0].reason_code == "envelope_area_fraction_exceeded"
    assert assemble(request).support_reason_code == "envelope_area_fraction_exceeded"


@given(
    points=st.sets(st.tuples(st.integers(0, 7), st.integers(0, 7)), min_size=1, max_size=25),
    radius=st.integers(0, 3),
    fraction=st.sampled_from([0.1, 0.4, 1.0]),
)
def test_envelope_geometry_property(points, radius, fraction):
    image = Image.new("L", (8, 8), 0)
    for point in points:
        image.putpixel(point, 255)
    mask = validate_mask_png(encode_binary_mask(image), width=8, height=8)
    full = interaction_envelope(mask, dilation_px=radius, max_fraction=1.0)
    assert full.png == interaction_envelope(mask, dilation_px=radius, max_fraction=1.0).png
    with Image.open(io.BytesIO(full.png)) as decoded:
        assert decoded.size == (8, 8)
        assert set(decoded.get_flattened_data()) <= {0, 255}
        assert ImageChops.subtract(image, decoded).getbbox() is None
    if full.area_pixels > fraction * 64:
        with pytest.raises(SupportPreviewError, match="envelope_area_fraction_exceeded"):
            interaction_envelope(mask, dilation_px=radius, max_fraction=fraction)
    else:
        assert interaction_envelope(mask, dilation_px=radius, max_fraction=fraction) == full


@pytest.mark.parametrize(
    "candidate_id", ["childé_01", "child_01 ", "child\u00a0", "e\u0301", "\uff21", ""]
)
def test_candidate_id_alphabet_is_exact(candidate_id):
    with pytest.raises(ValueError):
        _CandidateDecisionFile(candidate_id=candidate_id, sam_response_sha256="a" * 64)
    with pytest.raises(ValueError):
        PluralCandidateApproval(
            region_id="r",
            candidate_ids=(candidate_id,),
            sam_response_sha256="a" * 64,
            approve_envelope=False,
        )


@pytest.mark.parametrize("field", ["envelope_polygon", "custom_hull"])
def test_caller_geometry_is_forbidden(field):
    with pytest.raises(ValueError):
        PluralCandidateApproval.model_validate(
            {
                "region_id": "r",
                "candidate_ids": ["c"],
                "sam_response_sha256": "a" * 64,
                "approve_envelope": True,
                field: [[0, 0]],
            }
        )
    assert field not in _SupportDecisionFile.model_fields


def test_unicode_query_and_region_scoped_duplicate_ids_roundtrip():
    request, _, _ = frozen_request()
    plan = request.reviewed_plan.plan
    region = plan.regions[0].model_copy(update={"sam_text": "children\u2019s\u2002toys"})
    plan = plan.model_copy(update={"regions": (region,)})
    request = replace(
        request, reviewed_plan=request.reviewed_plan.model_copy(update={"plan": plan})
    )
    payload = create_support_preview(
        request, SamExecutor((_mask((1, 1, 3, 3)),)), max_bytes=1_000_000
    )
    assert (
        validate_frozen_preview(payload, request, max_bytes=1_000_000).response.results[0].query_id
        == "r-host"
    )
    # Ownership is checked by the strict SAM query contract before masks can bind.
    raw = json.loads(payload)
    raw["response"]["results"][0]["candidates"][0]["query_id"] = "other-region"
    with pytest.raises(ValueError):
        validate_frozen_preview(canonical_json(raw), request, max_bytes=1_000_000)


def test_preview_deadline_failure_and_cancel_publish_no_payload():
    request = replace(
        _request(selection="all"), support_preview_settings=settings(), deadline_monotonic=1.0
    )
    executor = SamExecutor((_mask((1, 1, 3, 3)),))
    ticks = iter([0.0, 0.0, 2.0])
    with pytest.raises(SupportPreviewError, match="support_deadline_expired"):
        create_support_preview(
            request, executor, max_bytes=1_000_000, monotonic=lambda: next(ticks)
        )
    assert executor.calls == 1
    with pytest.raises(SupportPreviewError):
        create_support_preview(
            request, executor, max_bytes=1_000_000, cancel_requested=lambda: True
        )
    assert executor.calls == 1


def test_startup_and_partial_response_failure_are_fixed_codes():
    request = replace(_request(selection="all"), support_preview_settings=settings())

    class StartupError(Exception):
        code = "startup_timed_out"

    class Failing:
        def segment(self, *args, **kwargs):
            raise StartupError("private provider detail")

    with pytest.raises(SupportPreviewError, match=r"^sam_startup_timed_out$"):
        create_support_preview(request, Failing(), max_bytes=1_000_000)


def test_preview_metadata_budget_and_source_pixel_limit_are_effective():
    request = replace(_request(selection="all"), support_preview_settings=settings())
    with pytest.raises(SupportPreviewError, match="support_preview_size_exceeded"):
        create_support_preview(request, SamExecutor((_mask((1, 1, 3, 3)),)), max_bytes=1)
    with pytest.raises(ValueError):
        create_support_preview(
            replace(request, max_image_pixels=1),
            SamExecutor((_mask((1, 1, 3, 3)),)),
            max_bytes=1_000_000,
        )


@pytest.mark.parametrize(
    "values",
    [
        {"envelope_dilation_px": -1},
        {"envelope_dilation_px": True},
        {"max_envelope_fraction": float("nan")},
        {"max_plural_candidates": 0},
        {"preview_max_side": 0},
    ],
)
def test_preview_settings_refuse_invalid(values):
    with pytest.raises(ValueError):
        settings(**values)


def test_non_default_overlay_size_and_dilation_are_effective():
    request, _, preview = frozen_request(
        operation=EditOperationKind.INTERACTION,
        support_preview_settings=settings(preview_max_side=3, envelope_dilation_px=1),
    )
    with Image.open(io.BytesIO(base64.b64decode(preview.regions[0].overlay_png_base64))) as overlay:
        assert overlay.size == (3, 3)
    _, _, zero = frozen_request(operation=EditOperationKind.INTERACTION)
    assert preview.regions[0].envelope_area_pixels > zero.regions[0].envelope_area_pixels
    assert assemble(request).support_status is SupportStatus.READY


def test_composite_uses_envelope_gap_and_keeps_outside_pixels_exact():
    from image_correction.candidate_coordinator import _result_summary
    from image_correction.correction_pipeline import (
        CorrectionPipeline,
    )
    from image_correction.deterministic_composite import deterministic_composite
    from tests.unit.test_support_assembly import _png

    request, _, preview = frozen_request(operation=EditOperationKind.INTERACTION)
    work = assemble(request)
    mask = work.diagnostic_support_mask_png
    source = request.source_bytes
    candidate = _png((220, 30, 80))
    outcome = deterministic_composite(_inputs(source, candidate, mask), _strategy())
    final, original, raw = _rgba(outcome.final_png), _rgba(source), _rgba(candidate)
    with Image.open(io.BytesIO(mask)) as support:
        for y in range(8):
            for x in range(8):
                assert final.getpixel((x, y)) == (
                    raw if support.getpixel((x, y)) else original
                ).getpixel((x, y))
    assert final.getpixel((4, 3)) == raw.getpixel((4, 3))
    assert outcome.provenance.outside_mismatch_pixels == 0
    assert outcome.provenance.support_mask_sha256 == preview.regions[0].envelope_sha256
    assert work.support_envelopes[0].envelope_sha256 == preview.regions[0].envelope_sha256
    # Result and durable report carry geometry even when a later stage safely stops.
    pipeline = CorrectionPipeline(
        editor=lambda *_: None,
        technical_verifier=lambda *_: None,
        visual_verifier=lambda *_: None,
        preservation=NATIVE_ONLY_PRESERVATION,
    )
    failed_work = work.model_copy(
        update={
            "support_status": SupportStatus.NEEDS_REVIEW,
            "support_reason_code": "test_stop",
            "edit_request": None,
        }
    )
    result = pipeline.run(failed_work)
    assert (
        _result_summary(result, composite_artifact_id=None)["support_envelopes"][0][
            "envelope_sha256"
        ]
        == preview.regions[0].envelope_sha256
    )


def test_secondary_composite_dilation_cannot_expand_approved_envelope():
    request, _, _ = frozen_request(operation=EditOperationKind.INTERACTION)
    work = assemble_correction_pipeline_input(
        request,
        preservation_strategy=replace(_strategy(), mask_dilation_px=1),
        host_contact_base_fraction=1.0,
    )
    assert work.support_reason_code == "envelope_transform_unqualified"
    assert work.edit_request is None


def test_every_tracked_correction_profile_declares_preview_settings(project_root):
    import yaml

    profiles = [project_root / "configs" / "dev.yaml", project_root / "configs" / "linux-h200.yaml"]
    profiles += list(tracked_configs(project_root, "*.example.yaml", recursive=False))
    profiles += tracked_configs(
        project_root, "*.example.yaml", subdir="configs/services", recursive=False
    )
    found = 0
    for profile in profiles:
        raw = yaml.safe_load(profile.read_text(encoding="utf-8"))
        if raw.get("correction") is not None:
            found += 1
            declared = raw["correction"]["support_preview"]
            assert set(declared) == set(SupportPreviewSettings.model_fields)
            assert SupportPreviewSettings.model_validate(declared)
    assert found == 10


def test_preview_replay_identity_binds_the_sealed_bundle():
    from image_correction.correction_pipeline import _replay_key

    request, _, _ = frozen_request()
    work = assemble(request)
    assert _replay_key(work).support_preview_sha256 == request.evidence.preview_sha256
    assert _replay_key(work) != _replay_key(
        work.model_copy(update={"support_preview_sha256": None})
    )


def test_partial_multi_region_response_publishes_nothing():
    request = replace(_request(selection="all"), support_preview_settings=settings())
    first = request.reviewed_plan.plan.regions[0]
    plan = request.reviewed_plan.plan.model_copy(
        update={
            "regions": (
                first,
                first.model_copy(update={"id": "r-second"}),
                first.model_copy(update={"id": "r-third"}),
            )
        }
    )
    request = replace(
        request, reviewed_plan=request.reviewed_plan.model_copy(update={"plan": plan})
    )
    with pytest.raises(SupportPreviewError, match="sam_response_invalid"):
        create_support_preview(request, SamExecutor((_mask((1, 1, 3, 3)),)), max_bytes=1_000_000)


def test_shared_response_candidate_ids_remain_region_scoped():
    request = replace(_request(selection="all"), support_preview_settings=settings())
    first = request.reviewed_plan.plan.regions[0]
    plan = request.reviewed_plan.plan.model_copy(
        update={"regions": (first, first.model_copy(update={"id": "r-second"}))}
    )
    request = replace(
        request, reviewed_plan=request.reviewed_plan.model_copy(update={"plan": plan})
    )

    class MultiRegionDouble(SamExecutor):
        def response_for(self, work_item):
            response = super().response_for(work_item)
            result = response.results[0]
            return response.model_copy(
                update={
                    "results": tuple(
                        result.model_copy(
                            update={
                                "query_id": query.query_id,
                                "candidates": tuple(
                                    candidate.model_copy(update={"query_id": query.query_id})
                                    for candidate in result.candidates
                                ),
                            }
                        )
                        for query in work_item.request.queries
                    )
                }
            )

    payload = create_support_preview(
        request, MultiRegionDouble((_mask((1, 1, 3, 3)),)), max_bytes=1_000_000
    )
    preview = validate_frozen_preview(payload, request, max_bytes=1_000_000)
    assert [region.region_id for region in preview.regions] == ["r-host", "r-second"]
    assert [region.candidate_ids for region in preview.regions] == [("candidate-1",)] * 2
    assert [result.candidates[0].query_id for result in preview.response.results] == [
        "r-host",
        "r-second",
    ]


@pytest.mark.parametrize("selection", ["one", "roi", "all"])
def test_review_required_frozen_response_keeps_single_selection_but_refuses_plural(selection):
    request = replace(_request(selection=selection), support_preview_settings=settings())
    if selection == "roi":
        plan = request.reviewed_plan.plan.model_copy(
            update={
                "regions": (
                    request.reviewed_plan.plan.regions[0].model_copy(
                        update={"selector_box_xyxy_norm": (0.0, 0.0, 0.5, 0.5)}
                    ),
                )
            }
        )
        request = replace(
            request, reviewed_plan=request.reviewed_plan.model_copy(update={"plan": plan})
        )
    executor = SamExecutor((_mask((1, 1, 3, 3)), _mask((5, 1, 7, 3))), status="review_required")
    payload = create_support_preview(request, executor, max_bytes=1_000_000)
    preview = FrozenSupportPreview.model_validate_json(payload, strict=True)
    evidence = replace(
        request.evidence,
        preview_artifact_id="preview-1",
        preview_sha256=hashlib.sha256(payload).hexdigest(),
        accepted_candidates={}
        if selection == "all"
        else {"r-host": CandidateApproval("candidate-1", preview.sam_response_sha256)},
        plural_candidates={
            "r-host": PluralCandidateApproval(
                region_id="r-host",
                candidate_ids=preview.regions[0].candidate_ids,
                sam_response_sha256=preview.sam_response_sha256,
                approve_envelope=False,
            )
        }
        if selection == "all"
        else {},
    )
    work = assemble(replace(request, evidence=evidence, frozen_support_preview=payload))
    if selection == "all":
        assert work.support_reason_code == "sam_review_required"
    else:
        assert work.support_status is SupportStatus.READY
    assert executor.calls == 1


@given(deadline=st.floats(min_value=-100.0, max_value=0.0, allow_nan=False, allow_infinity=False))
def test_expired_deadline_property_makes_no_sam_call(deadline):
    request = replace(
        _request(selection="all"), support_preview_settings=settings(), deadline_monotonic=deadline
    )
    executor = SamExecutor((_mask((1, 1, 3, 3)),))
    with pytest.raises(SupportPreviewError, match="support_deadline_expired"):
        create_support_preview(request, executor, max_bytes=1_000_000, monotonic=lambda: 0.0)
    assert executor.calls == 0


def test_external_identity_override_and_missing_binding_are_effective(project_root):
    from image_correction.config import SegmentationSettings, load_runtime_settings
    from image_correction.correction_review_operator import _preview_sam_provenance
    from tests.unit.test_support_assembly import _sam_provenance

    segmentation = load_runtime_settings(
        "configs/dev.yaml", project_root
    ).settings.require_segmentation()
    raw = segmentation.model_dump(mode="python")
    raw.update(
        deployment_mode="external",
        endpoints=[{"url": "https://sam.example.invalid:443/v1"}],
        allow_remote_endpoint=True,
        service_api_key_file="./.secrets/test-owned-sam.key",
        service=None,
        # B3: the managed device, workers and lease live in ``resources`` + ``gpu_lease``.
        resources=None,
        gpu_lease=None,
    )
    for field in (
        "artifact_repository",
        "artifact_revision",
        "artifact_manifest_path",
        "model_snapshot_path",
        "dtype",
        "attention_backend",
        "worker_shutdown_seconds",
        "worker_kill_seconds",
        "worker_max_frame_bytes",
        "worker_max_response_bytes",
        "worker_startup_timeout_seconds",
    ):
        raw[field] = None
    external = SegmentationSettings.model_validate(raw)
    with pytest.raises(SupportPreviewError, match="sam_provenance_unavailable"):
        _preview_sam_provenance(external, settings())
    expected = _sam_provenance().model_copy(update={"device": "cpu", "dtype": "float32"})
    configured = settings(expected_external_sam_provenance=expected)
    request = replace(
        _request(selection="all"),
        support_preview_settings=configured,
        expected_sam_provenance=_preview_sam_provenance(external, configured),
    )

    class CudaResponseDouble(SamExecutor):
        def response_for(self, work_item):
            response = super().response_for(work_item)
            return response.model_copy(
                update={"provenance": response.provenance.model_copy(update={"device": "cuda"})}
            )

    executor = CudaResponseDouble((_mask((1, 1, 3, 3)),))
    # A CUDA response cannot inherit an explicitly selected CPU endpoint identity.
    with pytest.raises(SupportPreviewError, match="sam_provenance_mismatch"):
        create_support_preview(request, executor, max_bytes=1_000_000)
    assert executor.calls == 1
    with pytest.raises(SupportPreviewError, match="support_preview_invalid"):
        _preview_sam_provenance(segmentation, configured)


@pytest.mark.parametrize(
    ("exc_factory", "expected_code", "expected_class", "expected_detail"),
    [
        (
            lambda secret: Sam3ClientError("connection_refused", secret),
            "sam_execution_failed",
            "Sam3ClientError",
            "connection_refused",
        ),
        (
            lambda secret: type("CodedSamError", (Exception,), {"code": "connection_refused"})(
                secret
            ),
            "sam_execution_failed",
            "CodedSamError",
            "connection_refused",
        ),
        (
            lambda secret: RuntimeError(secret),
            "sam_execution_failed",
            "RuntimeError",
            None,
        ),
        (
            lambda secret: type("DirtyCodeError", (Exception,), {"code": f"bad {secret}"})(secret),
            "sam_execution_failed",
            "DirtyCodeError",
            None,
        ),
        (
            lambda secret: type("StartupSamError", (Exception,), {"code": "startup_timed_out"})(
                secret
            ),
            "sam_startup_timed_out",
            "StartupSamError",
            "startup_timed_out",
        ),
    ],
)
def test_sam_execution_failure_logs_closed_warning_without_sensitive_text(
    caplog: pytest.LogCaptureFixture,
    exc_factory,
    expected_code: str,
    expected_class: str,
    expected_detail: str | None,
) -> None:
    secret_text = "SENSITIVE_PROMPT_SECRET_12345"
    request = replace(_request(selection="all"), support_preview_settings=settings())

    class FailingExecutor:
        def segment(self, *args, **kwargs):
            raise exc_factory(secret_text)

    with (
        caplog.at_level(logging.WARNING, logger="image_correction.support_preview"),
        pytest.raises(SupportPreviewError, match=rf"^{expected_code}$") as exc_info,
    ):
        create_support_preview(request, FailingExecutor(), max_bytes=1_000_000)

    error = exc_info.value
    assert error.code == expected_code
    assert error.detail_code == expected_detail
    assert str(error) == expected_code
    assert secret_text not in str(error)
    assert len(caplog.records) == 1
    record = caplog.records[0]
    assert record.levelno == logging.WARNING
    assert record.exc_info is None
    assert getattr(record, "reason_code", None) == expected_code
    assert getattr(record, "error_class", None) == expected_class
    assert getattr(record, "error_code", None) == expected_detail
    assert expected_code in caplog.text
    assert expected_class in caplog.text
    assert (expected_detail or "none") in caplog.text
    assert secret_text not in caplog.text
    assert SupportPreviewError("unknown_reason").code == "support_preview_invalid"
    assert SupportPreviewError("sam_execution_failed", detail_code="bad secret").detail_code is None
