"""Attempt 2 CPU regressions; synthetic arrays and labelled service doubles only."""

from __future__ import annotations

import base64
import hashlib
import io
import math
import random
import time
from dataclasses import replace
from itertools import combinations
from types import ModuleType, SimpleNamespace
from typing import cast

import pytest
from hypothesis import given
from hypothesis import strategies as st
from PIL import Image

from image_correction.audit_plan import EditOperationKind
from image_correction.correction_pipeline import SupportStatus
from image_correction.masking import encode_binary_mask, validate_mask_png
from image_correction.sam3_adapter import Sam3Adapter, Sam3AdapterConfig
from image_correction.sam3_contracts import SamResponse
from image_correction.support_assembly import _sam_work_item, _source_payload
from image_correction.support_preview import (
    FrozenSupportPreview,
    PluralCandidateApproval,
    create_support_preview,
    interaction_envelope,
    sam_segmentation_identity,
    validate_frozen_preview,
)
from tests.registry_authority_fixtures import request_for_reviewed_support
from tests.unit.test_support_assembly import PROMPT, SamExecutor, _approved, _mask, _request
from tests.unit.test_support_preview import assemble, frozen_request, settings


def test_segmentation_identity_excludes_only_transient_timeout():
    request = replace(_request(selection="all"), support_preview_settings=settings())
    work = _sam_work_item(request, _source_payload(request), request.reviewed_plan.plan.regions)
    metadata = work.request
    assert sam_segmentation_identity(metadata) == sam_segmentation_identity(
        metadata.model_copy(update={"timeout_seconds": 0.25})
    )
    changes = {
        "schema_version": "changed",
        "request_id": "other-request",
        "image_id": "other-image",
        "image_sha256": "b" * 64,
        "image_width": 9,
        "image_height": 9,
        "queries": (metadata.queries[0].model_copy(update={"text": "other object"}),),
    }
    assert set(changes) | {"timeout_seconds"} == set(type(metadata).model_fields)
    for name, value in changes.items():
        assert sam_segmentation_identity(metadata) != sam_segmentation_identity(
            metadata.model_copy(update={name: value})
        ), name


@pytest.mark.parametrize("selection", ["one", "roi"])
@pytest.mark.parametrize("status", ["detected", "review_required"])
def test_legacy_live_status_matches_base(selection, status):
    request = _request(selection=selection)
    if selection == "roi":
        region = request.reviewed_plan.plan.regions[0].model_copy(
            update={"selector_box_xyxy_norm": (0.0, 0.0, 0.5, 0.5)}
        )
        plan = request.reviewed_plan.plan.model_copy(update={"regions": (region,)})
        request = replace(
            request, reviewed_plan=request.reviewed_plan.model_copy(update={"plan": plan})
        )
    executor = SamExecutor((_mask((1, 1, 3, 3)),), status=status)
    if selection != "all":
        request = _approved(request, executor)
    work = assemble(request, executor)
    if status == "review_required":
        assert work.support_reason_code == "sam_review_required"
        assert work.edit_request is None
    else:
        assert work.support_status is SupportStatus.READY
    assert executor.calls == 1


@pytest.mark.parametrize("cap", [33, 64, 128])
@pytest.mark.parametrize("extra", [0, 1, 2])
def test_all_cap_reaches_real_sam_parser_and_never_authorizes_truncation(project_tmp, cap, extra):
    request = replace(
        _request(selection="all"), support_preview_settings=settings(max_plural_candidates=cap)
    )
    parser = Sam3Adapter(
        Sam3AdapterConfig(
            allow_tf32=False,
            instance_threshold=0.5,
            mask_threshold=0.5,
            max_response_bytes=128 * 1024 * 1024,
            snapshot_path=project_tmp,
            device="cpu",
            dtype="float32",
            attention_backend="eager",
            ram_budget_bytes=4 << 30,
        )
    )
    count = cap + extra
    raw = {
        "scores": [0.9] * count,
        "boxes": [[1.0, 1.0, 2.0, 2.0]] * count,
        "masks": [[[int(x == 1 and y == 1) for x in range(8)] for y in range(8)]] * count,
    }

    class ParserExecutor:
        calls = 0

        def segment(self, item, *, timeout_seconds):
            self.calls += 1
            query = item.request.queries[0]
            assert query.max_candidates == min(cap + 1, 128)
            assert request.expected_sam_provenance is not None
            result = parser._parse_query_result(query, raw, item.request, can_accept=lambda _: True)
            assert request.expected_sam_provenance is not None
            return SamResponse(
                request_id=item.request.request_id,
                image_id=item.request.image_id,
                results=(result,),
                provenance=request.expected_sam_provenance,
            )

    executor = ParserExecutor()
    payload = create_support_preview(request, executor, max_bytes=1_000_000)
    preview = validate_frozen_preview(payload, request, max_bytes=1_000_000)
    region = preview.regions[0]
    assert request.evidence is not None
    evidence = replace(
        request.evidence,
        accepted_candidates={},
        preview_artifact_id="preview-cap",
        preview_sha256=hashlib.sha256(payload).hexdigest(),
        plural_candidates={
            region.region_id: PluralCandidateApproval(
                region_id=region.region_id,
                candidate_ids=region.candidate_ids,
                sam_response_sha256=preview.sam_response_sha256,
                approve_envelope=False,
            )
        },
    )
    work = assemble(replace(request, evidence=evidence, frozen_support_preview=payload), executor)
    if extra == 0:
        assert len(region.candidate_ids) == cap
        assert work.support_status is SupportStatus.READY
    else:
        assert work.edit_request is None
        assert work.support_reason_code in {
            "plural_candidate_limit_exceeded",
            "sam_review_required",
        }
    assert executor.calls == 1


@pytest.mark.parametrize("selection", ["one", "roi"])
def test_preview_settings_do_not_change_legacy_query_retrieval(selection):
    request = replace(
        _request(selection=selection), support_preview_settings=settings(max_plural_candidates=64)
    )
    item = _sam_work_item(request, _source_payload(request), request.reviewed_plan.plan.regions)
    assert item.request.queries[0].selection == "one"
    assert item.request.queries[0].max_candidates == 32


def _assert_hull_upper_bound(points, radius):
    image = Image.new("L", (16, 16), 0)
    for p in points:
        image.putpixel(p, 255)
    mask = validate_mask_png(encode_binary_mask(image), width=16, height=16)
    envelope = interaction_envelope(mask, dilation_px=radius, max_fraction=1.0)
    with Image.open(io.BytesIO(envelope.png)) as decoded:
        active = [(x, y) for y in range(16) for x in range(16) if decoded.getpixel((x, y))]
    # Independent half-plane oracle from every pair of input pixels. Square dilation
    # adds r*(|dx|+|dy|) to each supporting line, plus one raster pixel of tolerance.
    for a, b in combinations(points, 2):
        dx, dy = b[0] - a[0], b[1] - a[1]

        def cross(p, dx=dx, dy=dy, a=a):
            return dx * (p[1] - a[1]) - dy * (p[0] - a[0])

        signs = [cross(p) for p in points]
        allowance = (radius + 1) * (abs(dx) + abs(dy))
        if min(signs) >= 0:
            assert all(cross(p) >= -allowance for p in active)
        if max(signs) <= 0:
            assert all(cross(p) <= allowance for p in active)
    assert all(
        min(p[0] for p in points) - radius <= p[0] <= max(q[0] for q in points) + radius
        and min(q[1] for q in points) - radius <= p[1] <= max(q[1] for q in points) + radius
        for p in active
    )


@given(
    points=st.sets(st.tuples(st.integers(0, 15), st.integers(0, 15)), min_size=1, max_size=12),
    radius=st.integers(0, 3),
)
def test_envelope_upper_bound_property(points, radius):
    _assert_hull_upper_bound(points, radius)


def test_triangle_envelope_does_not_fill_its_bounding_rectangle():
    _assert_hull_upper_bound({(1, 1), (14, 1), (1, 14)}, 0)


def test_mixed_layout_and_attribute_scope_refuses_before_edit():
    request, executor, _ = frozen_request(operation=EditOperationKind.INTERACTION)
    plan = request.reviewed_plan.plan
    plan = plan.model_copy(
        update={
            "edits": (
                *plan.edits,
                plan.edits[0].model_copy(
                    update={"id": "ed-attribute", "operation": EditOperationKind.ATTRIBUTE}
                ),
            )
        }
    )
    from image_correction.evaluation_replay import canonical_plan_sha256

    digest = canonical_plan_sha256(plan)
    request = replace(
        request,
        reviewed_plan=request.reviewed_plan.model_copy(
            update={
                "plan": plan,
                "provenance": request.reviewed_plan.provenance.model_copy(
                    update={"plan_sha256": digest}
                ),
            }
        ),
        evidence=replace(request.evidence, plan_sha256=digest),
    )
    payload = create_support_preview(request, executor, max_bytes=1_000_000)
    preview = FrozenSupportPreview.model_validate_json(payload, strict=True)
    approval = request.evidence.plural_candidates["r-host"].model_copy(
        update={
            "sam_response_sha256": preview.sam_response_sha256,
            "approve_envelope": False,
            "envelope_sha256": None,
        }
    )
    request = replace(
        request,
        frozen_support_preview=payload,
        evidence=replace(
            request.evidence,
            preview_sha256=hashlib.sha256(payload).hexdigest(),
            plural_candidates={"r-host": approval},
        ),
    )
    work = assemble(request)
    assert work.support_reason_code == "envelope_operation_scope_mixed"
    assert work.edit_request is None
    assert executor.calls == 2


@pytest.mark.parametrize("size", [(1254, 1254), (1536, 1024)])
@pytest.mark.parametrize("region_count", [2, 8])
def test_wp8_sized_noisy_two_region_preview_fits_explicit_profile_budget(
    project_root, size, region_count
):
    import yaml

    from image_correction.evaluation_replay import canonical_plan_sha256
    from image_correction.sam3_contracts import SamCandidate, SamQueryResult

    profile = yaml.safe_load((project_root / "configs/dev.yaml").read_text(encoding="utf-8"))
    preview_settings = settings(**profile["correction"]["support_preview"])
    image = Image.frombytes("RGB", size, random.Random(20261005).randbytes(math.prod(size) * 3))
    output = io.BytesIO()
    image.save(output, format="PNG")
    source = output.getvalue()
    source_digest = hashlib.sha256(source).hexdigest()
    mask = validate_mask_png(
        encode_binary_mask(Image.new("L", size, 255)), width=size[0], height=size[1]
    )
    request = _request(selection="all")
    plan = request.reviewed_plan.plan
    plan = plan.model_copy(
        update={
            "regions": tuple(
                plan.regions[0].model_copy(update={"id": f"region-{i}"})
                for i in range(region_count)
            )
        }
    )
    request = replace(
        request,
        source_bytes=source,
        max_image_pixels=math.prod(size),
        support_preview_settings=preview_settings,
        reviewed_plan=request.reviewed_plan.model_copy(
            update={
                "plan": plan,
                "provenance": request.reviewed_plan.provenance.model_copy(
                    update={
                        "source_sha256": source_digest,
                        "plan_sha256": canonical_plan_sha256(plan),
                    }
                ),
            }
        ),
    )

    class SizedSamDouble:
        def segment(self, item, *, timeout_seconds):
            results = tuple(
                SamQueryResult(
                    query_id=q.query_id,
                    status="detected",
                    candidates=(
                        SamCandidate(
                            candidate_id=f"{q.query_id}-c1",
                            query_id=q.query_id,
                            score=0.9,
                            box=mask.box,
                            area_pixels=mask.area_pixels,
                            mask_sha256=mask.sha256,
                            mask_png_base64=base64.b64encode(mask.png).decode(),
                        ),
                    ),
                )
                for q in item.request.queries
            )
            assert request.expected_sam_provenance is not None
            return SamResponse(
                request_id=item.request.request_id,
                image_id=item.request.image_id,
                results=results,
                provenance=request.expected_sam_provenance,
            )

    maximum_bytes = profile["correction"]["service"]["max_metadata_bytes"]
    payload = create_support_preview(request, SizedSamDouble(), max_bytes=maximum_bytes)
    preview = FrozenSupportPreview.model_validate_json(payload, strict=True)
    assert len(payload) < maximum_bytes and len(preview.regions) == region_count
    for region in preview.regions:
        with Image.open(io.BytesIO(base64.b64decode(region.overlay_png_base64))) as decoded:
            assert max(decoded.size) == preview_settings.preview_max_side
    assert preview.response is not None
    assert preview.response.results[0].candidates[0].mask_sha256 == mask.sha256


@pytest.mark.parametrize("route_family", ["gemini", "images"])
@pytest.mark.parametrize("operation", [EditOperationKind.ATTRIBUTE, EditOperationKind.INTERACTION])
@pytest.mark.parametrize("remaining", [0.8, 3.0])
@pytest.mark.parametrize("corrupt_preview", [False, True])
def test_real_route_timeout_rewrite_reaches_real_composer_without_sam(
    project_tmp, monkeypatch, route_family, operation, remaining, corrupt_preview
):
    _exercise_route_support_budget(
        project_tmp, monkeypatch, route_family, operation, remaining, corrupt_preview
    )


@pytest.mark.parametrize("route_family", ["gemini", "images"])
def test_support_deadline_expiry_during_setup_releases_the_owned_call(
    project_tmp, monkeypatch, route_family
):
    _exercise_route_support_budget(
        project_tmp,
        monkeypatch,
        route_family,
        EditOperationKind.ATTRIBUTE,
        0.8,
        False,
        expire_during_setup=True,
    )


def _exercise_route_support_budget(
    project_tmp,
    monkeypatch,
    route_family,
    operation,
    remaining,
    corrupt_preview,
    *,
    expire_during_setup=False,
):
    from image_correction.candidate_coordinator import CandidateExecutionContext
    from image_correction.correction_composition import ReviewedCorrectionComposer
    from image_correction.deterministic_composite import NATIVE_ONLY_PRESERVATION
    from image_correction.support_assembly import policy_sha256
    from tests.support.images_edit_mocks import ImagesEditMockServer
    from tests.unit.test_gemini_correction_route import _executor
    from tests.unit.test_openai_images_correction_route import ROUTE, build_executor

    class VisualDouble:
        def __call__(self, *_a, **_kw):
            pytest.fail("visual inference is outside the regression")

        def complete_inline(self, *_a, **_kw):
            # Bound eagerly by a mask-free route (decision 289a); never called here.
            pytest.fail("exterior judgement is outside the regression")

        def verification_slot_refusal(self):
            # None means the verifier slot is free (edf1008 preflight).
            return None

        def close(self):
            pass

    route_module: ModuleType
    if route_family == "gemini":
        from image_correction import gemini_correction_route

        route_module = gemini_correction_route
        expiry = gemini_correction_route.GeminiCorrectionRouteError

        executor, context, registry, capabilities = _executor(monkeypatch)
        monkeypatch.setattr(route_module, "SecretLoader", lambda _: object())
        monkeypatch.setattr(
            route_module,
            "visual_pipeline_verifier_from_settings",
            lambda *_a, **_kw: VisualDouble(),
        )
        authorization = registry.for_job_route("job-1", "gemini-c06")
    else:
        from image_correction import openai_images_correction_route

        route_module = openai_images_correction_route
        expiry = openai_images_correction_route.OpenAIImagesCorrectionRouteError

        executor, registry, _, capabilities = build_executor(
            project_tmp,
            cast(ImagesEditMockServer, SimpleNamespace(base_url="http://127.0.0.1:9876/v1")),
            monkeypatch,
            preservation={
                "max_resolution": None,
                "strategy": "native_only",
                "candidate_color_metadata": None,
                "restore_resample": None,
                "inner_feather_px": None,
                "png_compress_level": None,
                "max_feather_pixel_passes": None,
                "mask_dilation_px": 0,
                "mask_dilation_scope": "all",
                "source_resample": None,
            },
        )
        authorization = registry.for_job_route("job-1", ROUTE)
        now = time.monotonic()
        context = CandidateExecutionContext(
            job_id="job-1",
            ordinal=1,
            service_id=ROUTE,
            capability_id=capabilities.capability_id,
            authorization_id=authorization.authorization_id,
            support_deadline_monotonic=now + remaining,
            deadline_monotonic=now + 10,
            max_logical_calls=1,
            max_safe_transport_attempts=1,
            retry_ambiguous_outcomes=False,
            gpu_ids=executor._resolved.settings.execution.gpu_ids,
            max_gpu_workers=executor._resolved.settings.execution.max_gpu_workers,
            cancel_requested=lambda: False,
        )
    request, sam, _ = frozen_request(operation=operation, capabilities=capabilities)
    policy = request.policy.model_copy(
        update={"allow_cloud": True, "preservation_mode": "semantic"}
    )
    request = replace(
        request,
        policy=policy,
        evidence=replace(request.evidence, policy_sha256=policy_sha256(policy)),
    )
    payload = create_support_preview(request, sam, max_bytes=1_000_000)
    request = replace(
        request,
        frozen_support_preview=payload,
        evidence=replace(request.evidence, preview_sha256=hashlib.sha256(payload).hexdigest()),
    )
    if corrupt_preview:
        request = replace(request, frozen_support_preview=b"changed sealed bytes")
    authorization.support_request = request
    executor._runtime_loader = lambda: SimpleNamespace(
        load_request_assets=lambda *_a, **_kw: SimpleNamespace(
            request=request_for_reviewed_support(request, PROMPT),
            source_bytes=request.source_bytes,
            references=object(),
            user_mask=None,
            user_references=(),
        )
    )
    executor._technical_profile = replace(
        executor._technical_profile, preservation=NATIVE_ONLY_PRESERVATION
    )
    observed = []

    class ObservingComposer(ReviewedCorrectionComposer):
        def compose(self, execution_id, request, **kwargs):
            support = request
            observed.append(support.sam_timeout_seconds)
            binding = super().compose(execution_id, support, **kwargs)
            if corrupt_preview:
                assert binding.work.support_reason_code == "sam_frozen_preview_mismatch"
                assert binding.work.edit_request is None
            else:
                assert binding.work.support_status is SupportStatus.READY, (
                    binding.work.support_reason_code
                )
                assert binding.work.edit_request is not None
            return replace(binding, runner=lambda work: work)

    monkeypatch.setattr(route_module, "ReviewedCorrectionComposer", ObservingComposer)
    # The identity runner returns no pipeline result, so edit rounds (decision 282c,
    # covered in test_fix282_edit_rounds.py) pass the first round through unchanged.
    monkeypatch.setattr(route_module, "run_edit_rounds", lambda *, first, **_kw: first)

    # This executes the real route and composer/assembly. Only the pipeline runner is
    # replaced to keep every editor/provider call outside this CPU-only regression.
    class SamDouble:
        closed = False

        def segment(self, *_args, **_kwargs):
            pytest.fail("the sealed support path must not invoke SAM")

        def close(self):
            self.closed = True

    route_sam = SamDouble()
    monkeypatch.setattr(executor, "_sam_client_factory", lambda: route_sam)
    # Keep enough time for real composer setup on loaded runners. Drive the budget
    # arithmetic at the route with a clock advanced only after real authorization.
    now = time.monotonic()
    support_deadline = now + 30
    route_now = support_deadline - remaining
    original_revalidate = executor._revalidate

    def revalidate(*args, **kwargs):
        nonlocal route_now
        result = original_revalidate(*args, **kwargs)
        route_now = support_deadline if expire_during_setup else support_deadline - remaining / 2
        return result

    monkeypatch.setattr(executor, "_revalidate", revalidate)
    monkeypatch.setattr(route_module, "time", SimpleNamespace(monotonic=lambda: route_now))
    context = replace(
        context, support_deadline_monotonic=support_deadline, deadline_monotonic=now + 60
    )
    if expire_during_setup:
        with pytest.raises(expiry, match="support deadline expired"):
            executor.execute(context)
        assert not observed and sam.calls == 2 and executor._calls == {}
        assert route_sam.closed
        return
    result = executor.execute(context)
    assert result.support_status is (
        SupportStatus.NEEDS_REVIEW if corrupt_preview else SupportStatus.READY
    )
    assert 0 < observed[0] < remaining < request.sam_timeout_seconds
    assert sam.calls == 2  # Initial fixture freeze and policy-bound freeze only.
    assert executor._calls == {}
    assert route_sam.closed


@pytest.mark.parametrize("recommendation", ["unchanged", "review"])
def test_empty_region_preview_has_no_provenance_or_inference_dependency(recommendation):
    request = replace(
        _request(recommendation=recommendation),
        support_preview_settings=settings(),
        expected_sam_provenance=None,
    )

    class NoSam:
        def segment(self, *_a, **_kw):
            pytest.fail("empty-region preview invoked SAM")

    payload = create_support_preview(request, NoSam(), max_bytes=10_000)
    preview = validate_frozen_preview(payload, request, max_bytes=10_000)
    assert preview.response is None and preview.regions == ()


def test_all_query_and_response_identity_fields_remain_bound():
    from image_correction.sam3_contracts import NormalizedBox, SamThresholds
    from image_correction.support_assembly import _sam_response_sha256

    request, _, preview = frozen_request()
    item = _sam_work_item(request, _source_payload(request), request.reviewed_plan.plan.regions)
    query = item.request.queries[0]
    changes = {
        "query_id": "other-region",
        "text": "children 手",
        "boxes": (NormalizedBox(x0=0.1, y0=0.1, x1=0.9, y1=0.9),),
        "box_labels": (1,),
        "selection": "one",
        "max_candidates": 64,
    }
    assert set(changes) == set(type(query).model_fields)
    for field, value in changes.items():
        modified = query.model_copy(update={field: value})
        assert sam_segmentation_identity(item.request) != sam_segmentation_identity(
            item.request.model_copy(update={"queries": (modified,)})
        ), field
    response = preview.response
    assert response is not None
    changes = {
        "schema_version": "other",
        "request_id": "other-request",
        "image_id": "other-image",
        "results": (),
        "provenance": response.provenance.model_copy(update={"device": "cuda"}),
        "tf32_environment": {"TORCH_ALLOW_TF32_CUBLAS_OVERRIDE": "0", "NVIDIA_TF32_OVERRIDE": None},
        "precision_owner": {"policy": False, "owner": "other-owner"},
        # Contract 0.2 (the sam count route): the applied thresholds are bound when present.
        "thresholds": SamThresholds(instance_threshold=0.25, mask_threshold=0.75),
    }
    assert set(changes) == set(type(response).model_fields)
    for field, value in changes.items():
        assert _sam_response_sha256(response) != _sam_response_sha256(
            response.model_copy(update={field: value})
        ), field
