"""Real durable preview/registry and HTTP boundaries over CPU-only SAM doubles."""

from __future__ import annotations

import asyncio
import base64
import json
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from datetime import UTC, datetime

import httpx
import pytest
from PIL import Image

from image_correction.correction_jobs import CorrectionArtifactKind, CorrectionJobConflictError
from image_correction.correction_jobs_api import create_correction_jobs_app
from image_correction.correction_review_operator import (
    OperatorReviewDecisionFile,
    OperatorReviewError,
    SupportPreviewRequestFile,
    fork_reviewed_child,
    preview_reviewed_support,
    register_human_reviewed_plan,
)
from image_correction.masking import encode_binary_mask, validate_mask_png
from image_correction.reviewed_authorizations import (
    ReviewedAuthorizationError,
    ReviewedExecutionRegistry,
    runtime_config_sha256,
)
from image_correction.reviewed_plan_lineage import ReviewedPlanSource
from image_correction.sam3_contracts import SamCandidate, SamQueryResult, SamResponse
from image_correction.support_preview import (
    PREVIEW_MEDIA_TYPE,
    FrozenSupportPreview,
    PluralCandidateApproval,
    SupportPreviewError,
)
from tests.unit.test_correction_jobs_api import api_limits, authorize
from tests.unit.test_missing_object_placement import _v6_edit_ledger
from tests.unit.test_reviewed_fork import SAM, _decision, _packet, _planned_parent

TEST_OPERATOR_OUTPUT_BYTES = 65_536


class SamDouble:
    """Real wire response, synthetic masks, no model or provider."""

    def __init__(self, *, count=2, fail=False, area=None):
        self.calls = 0
        self.count = count
        self.fail = fail
        self.area = area  # Pixel box every mask covers; None keeps one pixel per mask.

    def segment(self, work_item, *, timeout_seconds):
        self.calls += 1
        if self.fail:
            raise RuntimeError("labelled injected SAM failure")
        width = work_item.request.image_width
        height = work_item.request.image_height
        results = []
        for query in work_item.request.queries:
            candidates = []
            for index in range(self.count):
                image = Image.new("L", (width, height), 0)
                image.putpixel((index % width, index // width), 255)
                if self.area is not None:
                    image.paste(255, self.area)
                mask = validate_mask_png(encode_binary_mask(image), width=width, height=height)
                candidates.append(
                    SamCandidate(
                        candidate_id=f"c-{index}",
                        query_id=query.query_id,
                        score=0.9,
                        box=mask.box,
                        area_pixels=mask.area_pixels,
                        mask_png_base64=base64.b64encode(mask.png).decode(),
                        mask_sha256=mask.sha256,
                    )
                )
            results.append(
                SamQueryResult(
                    query_id=query.query_id,
                    status="detected" if candidates else "not_detected",
                    candidates=tuple(candidates),
                )
            )
        return SamResponse(
            request_id=work_item.request.request_id,
            image_id=work_item.request.image_id,
            results=tuple(results),
            provenance=SAM,
        )


async def child(project_tmp, project_root, monkeypatch):
    original_runtime = _planned_parent.__globals__["composed_runtime"]

    def local_runtime(path, **kw):
        owned = path / "fork-project" / ".tmp" / "tests" / "runtime"
        owned.mkdir(parents=True, exist_ok=True)
        return original_runtime(owned, **kw)

    monkeypatch.setitem(_planned_parent.__globals__, "composed_runtime", local_runtime)
    h = await _planned_parent(project_tmp, project_root, monkeypatch)
    h.composition = replace(
        h.composition,
        registry=ReviewedExecutionRegistry(
            h.runtime.store, config_sha256=runtime_config_sha256(h.resolved), resolved=h.resolved
        ),
    )
    payload = json.loads(json.dumps(h.plan_payload))
    payload["regions"][0]["selection"] = "all"
    packet = _packet(
        h, "plural", plan_source=ReviewedPlanSource.REVIEWER_CORRECTED, reviewed_plan=payload
    )
    fork = fork_reviewed_child(h.composition, packet, evaluated_at=datetime.now(UTC))
    decision = _decision(h, fork.child_job_id, "plural")
    preview_packet = SupportPreviewRequestFile(
        schema_version="correction-support-preview-request-v1",
        job_id=fork.child_job_id,
        actor_id=decision.actor_id,
        expected_job_etag=fork.child_etag,
        expected_bundle_sha256=decision.expected_bundle_sha256,
    )
    return h, decision, preview_packet


def reviewed_decision(h, decision, receipt):
    payload = h.runtime.store.read_artifact(receipt["preview_artifact_id"])
    preview = FrozenSupportPreview.model_validate_json(payload, strict=True)
    region = preview.regions[0]
    evidence = replace(
        decision.support_evidence,
        accepted_candidates={},
        preview_artifact_id=receipt["preview_artifact_id"],
        preview_sha256=receipt["preview_sha256"],
        plural_candidates={
            region.region_id: PluralCandidateApproval(
                region_id=region.region_id,
                candidate_ids=region.candidate_ids,
                sam_response_sha256=preview.sam_response_sha256,
                approve_envelope=False,
            )
        },
    )
    return replace(decision, support_evidence=evidence)


@pytest.mark.asyncio
async def test_real_preview_register_resolve_is_idempotent_and_preserves_etag(
    project_tmp, project_root, monkeypatch
):
    h, decision, packet = await child(project_tmp, project_root, monkeypatch)
    executor = SamDouble()
    try:
        before = h.runtime.store.get_job(packet.job_id)
        receipt = preview_reviewed_support(
            h.composition, packet, evaluated_at=datetime.now(UTC), sam_executor=executor
        )
        assert receipt["created"] is True and receipt["editor_invoked"] is False
        assert "\\" not in receipt["preview_path"]
        record = next(
            r
            for r in h.runtime.store.artifacts_for_job(packet.job_id)
            if r.kind is CorrectionArtifactKind.SUPPORT_PREVIEW
        )
        mtime = h.runtime.store.artifact_path(record.artifact_id).stat().st_mtime_ns
        again = preview_reviewed_support(
            h.composition, packet, evaluated_at=datetime.now(UTC), sam_executor=executor
        )
        assert again == {**receipt, "created": False}
        assert executor.calls == 1
        assert h.runtime.store.get_job(packet.job_id) == before
        assert h.runtime.store.artifact_path(record.artifact_id).stat().st_mtime_ns == mtime
        decision = reviewed_decision(h, decision, receipt)
        auth_id, created = register_human_reviewed_plan(
            h.composition, decision, evaluated_at=datetime.now(UTC)
        )
        assert created
        authorization = h.composition.registry.resolve(auth_id, actor_id=decision.actor_id)
        assert (
            authorization.support_request.evidence.plural_candidates
            == decision.support_evidence.plural_candidates
        )
        assert h.composition.registry.resolve_authority(authorization).job_id == packet.job_id
        assert h.runtime.store.candidates_for_job(packet.job_id) == ()
        assert executor.calls == 1
    finally:
        await h.runtime.close()


@pytest.mark.asyncio
@pytest.mark.parametrize("count", [0, 9])
async def test_preview_zero_and_cap_never_register_or_reserve(
    project_tmp, project_root, monkeypatch, count
):
    # Decision 278 / audit D5: dev sets the cap at the SAM response ceiling, so the cap
    # path runs with a lower configured value bound into the parent job (an override).
    original_resolved = _planned_parent.__globals__["_resolved"]

    def lowered(root, **kwargs):
        resolved = original_resolved(root, **kwargs)
        correction = resolved.settings.correction
        preview = correction.support_preview.model_copy(update={"max_plural_candidates": 8})
        correction = correction.model_copy(update={"support_preview": preview})
        settings = resolved.settings.model_copy(update={"correction": correction})
        return replace(resolved, settings=settings)

    monkeypatch.setitem(_planned_parent.__globals__, "_resolved", lowered)
    h, decision, packet = await child(project_tmp, project_root, monkeypatch)
    try:
        receipt = preview_reviewed_support(
            h.composition,
            packet,
            evaluated_at=datetime.now(UTC),
            sam_executor=SamDouble(count=count),
        )
        preview = FrozenSupportPreview.model_validate_json(
            h.runtime.store.read_artifact(receipt["preview_artifact_id"]), strict=True
        )
        assert preview.regions[0].reason_code == (
            "sam_no_candidates" if count == 0 else "plural_candidate_limit_exceeded"
        )
        if count:
            with pytest.raises(OperatorReviewError, match="plural_candidate_limit_exceeded"):
                register_human_reviewed_plan(
                    h.composition,
                    reviewed_decision(h, decision, receipt),
                    evaluated_at=datetime.now(UTC),
                )
        assert h.runtime.store.candidates_for_job(packet.job_id) == ()
        assert (
            h.runtime.store.authorization_for_job_route(packet.job_id, decision.service_id) is None
        )
    finally:
        await h.runtime.close()


@pytest.mark.asyncio
async def test_changed_approval_and_durable_preview_refuse_before_reservation(
    project_tmp, project_root, monkeypatch
):
    h, decision, packet = await child(project_tmp, project_root, monkeypatch)
    try:
        receipt = preview_reviewed_support(
            h.composition, packet, evaluated_at=datetime.now(UTC), sam_executor=SamDouble()
        )
        decision = reviewed_decision(h, decision, receipt)
        approval = decision.support_evidence.plural_candidates["region-1"]
        for change in (
            {"candidate_ids": ("c-0",)},
            {"candidate_ids": ("c-0", "c-1", "fake")},
            {"sam_response_sha256": "f" * 64},
        ):
            evidence = replace(
                decision.support_evidence,
                plural_candidates={"region-1": approval.model_copy(update=change)},
            )
            with pytest.raises(OperatorReviewError):
                register_human_reviewed_plan(
                    h.composition,
                    replace(decision, support_evidence=evidence),
                    evaluated_at=datetime.now(UTC),
                )
        auth_id, _ = register_human_reviewed_plan(
            h.composition, decision, evaluated_at=datetime.now(UTC)
        )
        authorization = h.composition.registry.resolve(auth_id, actor_id=decision.actor_id)
        path = h.runtime.store.artifact_path(receipt["preview_artifact_id"])
        path.write_bytes(b"tampered test-owned preview")
        with pytest.raises(ReviewedAuthorizationError):
            h.composition.registry.resolve_authority(authorization)
        assert h.runtime.store.candidates_for_job(packet.job_id) == ()
    finally:
        await h.runtime.close()


@pytest.mark.asyncio
async def test_failure_publishes_no_manifest_and_concurrent_seal_is_singleton(
    project_tmp, project_root, monkeypatch
):
    h, _, packet = await child(project_tmp, project_root, monkeypatch)
    try:
        with pytest.raises(SupportPreviewError, match="sam_execution_failed"):
            preview_reviewed_support(
                h.composition,
                packet,
                evaluated_at=datetime.now(UTC),
                sam_executor=SamDouble(fail=True),
            )
        assert not [
            r
            for r in h.runtime.store.artifacts_for_job(packet.job_id)
            if r.kind is CorrectionArtifactKind.SUPPORT_PREVIEW
        ]
        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(
                pool.map(
                    lambda _: preview_reviewed_support(
                        h.composition,
                        packet,
                        evaluated_at=datetime.now(UTC),
                        sam_executor=SamDouble(),
                    ),
                    range(2),
                )
            )
        assert results[0]["preview_sha256"] == results[1]["preview_sha256"]
        assert sum(r["created"] for r in results) == 1
        records = [
            r
            for r in h.runtime.store.artifacts_for_job(packet.job_id)
            if r.kind is CorrectionArtifactKind.SUPPORT_PREVIEW
        ]
        assert len(records) == 1
        with pytest.raises(CorrectionJobConflictError, match="already sealed"):
            h.runtime.store.add_artifact(
                packet.job_id,
                CorrectionArtifactKind.SUPPORT_PREVIEW,
                PREVIEW_MEDIA_TYPE,
                b"different complete preview",
            )
        assert (
            len(
                list(
                    h.runtime.store.artifact_path(records[0].artifact_id).parent.glob(
                        "support_preview-*.blob"
                    )
                )
            )
            == 1
        )
    finally:
        await h.runtime.close()


@pytest.mark.asyncio
async def test_preview_http_authenticated_bounded_and_no_generation(
    project_tmp, project_root, monkeypatch
):
    h, decision, packet = await child(project_tmp, project_root, monkeypatch)
    executor = SamDouble()

    def preview(payload, actor_id, job_id):
        typed = SupportPreviewRequestFile.model_validate_json(payload, strict=True)
        if (typed.actor_id, typed.job_id) != (actor_id, job_id):
            raise ValueError("ownership differs")
        return preview_reviewed_support(
            h.composition, typed, evaluated_at=datetime.now(UTC), sam_executor=executor
        )

    app = create_correction_jobs_app(
        runtime=h.runtime,
        limits=api_limits(),
        planning_factory=lambda *_: None,
        review_resolver=lambda *_: None,
        review_importer=lambda *_: None,
        authorize_request=authorize,
        support_preview=preview,
    )
    try:
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://test"
        ) as client:
            url = f"/v1/correction/jobs/{packet.job_id}/support-preview"
            body = packet.model_dump(mode="json")
            assert (await client.post(url, json=body)).status_code == 401
            assert (
                await client.post(url, json=body, headers={"x-actor": "wrong"})
            ).status_code == 422
            result = await client.post(url, json=body, headers={"x-actor": decision.actor_id})
            assert result.status_code == 200 and result.json()["editor_invoked"] is False
            assert (
                await client.post(
                    url,
                    json={**body, "expected_job_etag": "f" * 64},
                    headers={"x-actor": decision.actor_id},
                )
            ).status_code == 422
            assert (
                await client.post(
                    url,
                    content=b"x" * 100_001,
                    headers={"x-actor": decision.actor_id, "content-type": "application/json"},
                )
            ).status_code == 422
        assert executor.calls == 1
        assert h.runtime.store.candidates_for_job(packet.job_id) == ()
    finally:
        await h.runtime.close()


@pytest.mark.asyncio
async def test_operator_v3_opt_in_and_legacy_versions_keep_single_candidate_shape(
    project_tmp, project_root, monkeypatch
):
    from image_correction.correction_review_operator import _SupportDecisionFile

    h, decision, packet = await child(project_tmp, project_root, monkeypatch)
    try:
        receipt = preview_reviewed_support(
            h.composition, packet, evaluated_at=datetime.now(UTC), sam_executor=SamDouble()
        )
        plural = reviewed_decision(h, decision, receipt)

        def payload(review, version):
            value = {
                key: getattr(review, key)
                for key in OperatorReviewDecisionFile.model_fields
                if hasattr(review, key)
            }
            value.update(
                schema_version=version,
                reviewed_plan_confirmed=True,
                support_scope_confirmed=True,
                rights_confirmed=True,
                reviewed_at=review.reviewed_at.isoformat(),
                reference_images=[],
                expected_sam_provenance=SAM.model_dump(mode="json"),
            )
            evidence = review.support_evidence
            # v1-v3 documents never carry the v4-only relation field (N055).
            value["support_evidence"] = {
                key: getattr(evidence, key)
                for key in _SupportDecisionFile.model_fields
                if key != "relation_envelopes"
            }
            for key in ("accepted_candidates", "plural_candidates"):
                value["support_evidence"][key] = {
                    k: (
                        v.model_dump(mode="json")
                        if hasattr(v, "model_dump")
                        else {
                            "candidate_id": v.candidate_id,
                            "sam_response_sha256": v.sam_response_sha256,
                        }
                    )
                    for k, v in value["support_evidence"][key].items()
                }
            for key in (
                "approved_placement_region_ids",
                "approved_global_region_ids",
                "protected_masks",
            ):
                value["support_evidence"][key] = list(value["support_evidence"][key])
            return value

        raw = payload(plural, "correction-operator-review-v3")
        parsed = OperatorReviewDecisionFile.model_validate_json(json.dumps(raw)).to_human_decision()
        assert (
            parsed.support_evidence.plural_candidates == plural.support_evidence.plural_candidates
        )
        for version in ("correction-operator-review-v1", "correction-operator-review-v2"):
            raw["schema_version"] = version
            with pytest.raises(ValueError, match="requires v3"):
                OperatorReviewDecisionFile.model_validate_json(json.dumps(raw))
            old = payload(decision, version)
            for key in ("plural_candidates", "preview_artifact_id", "preview_sha256"):
                del old["support_evidence"][key]
            if version.endswith("v1"):
                del old["reference_images"]
            assert (
                OperatorReviewDecisionFile.model_validate_json(json.dumps(old))
                .to_human_decision()
                .support_evidence.accepted_candidates
                == decision.support_evidence.accepted_candidates
            )
        raw["schema_version"] = "correction-operator-review-v3"
        raw["support_evidence"]["plural_candidates"]["wrong-region"] = raw["support_evidence"][
            "plural_candidates"
        ].pop("region-1")
        with pytest.raises(ValueError, match="region binding"):
            OperatorReviewDecisionFile.model_validate_json(json.dumps(raw))
    finally:
        await h.runtime.close()


@pytest.mark.asyncio
@pytest.mark.parametrize("startup_failure", [False, True])
async def test_preview_cli_closes_client_and_runtime_and_preserves_fixed_failure_code(
    project_tmp, project_root, monkeypatch, capsys, startup_failure
):
    from argparse import Namespace

    from image_correction import cli, correction_production
    from image_correction.wp8_live_io import parse_operator_output

    h, _, packet = await child(project_tmp, project_root, monkeypatch)
    calls = []
    executor = SamDouble()

    class StartupError(Exception):
        code = "startup_timed_out"

    class ClientDouble:
        def __enter__(self):
            calls.append("open")
            return self

        def __exit__(self, *_):
            calls.append("close")

        def segment(self, item):
            if startup_failure:
                raise StartupError("private detail must not escape")
            return executor.segment(item, timeout_seconds=item.request.timeout_seconds)

    original_close = h.runtime.close

    async def close_runtime():
        calls.append("runtime-close")
        await original_close()

    monkeypatch.setattr(h.runtime, "close", close_runtime)
    monkeypatch.setattr(cli, "load_runtime_settings", lambda *_: h.resolved)
    monkeypatch.setattr(cli, "correction_production_from_settings", lambda *_: h.composition)
    monkeypatch.setattr(correction_production, "_sam_client", lambda *_: ClientDouble())
    path = h.root / "runs" / "preview-request.json"
    path.parent.mkdir(exist_ok=True)
    path.write_text(packet.model_dump_json(), encoding="utf-8")
    args = Namespace(
        confirm_support_preview=True,
        config="configs/dev.yaml",
        project_root=h.root,
        preview_request=path,
    )
    code = await asyncio.to_thread(cli._correction_support_preview, args)
    output = capsys.readouterr().out.encode()
    assert calls == ["open", "close", "runtime-close"]
    parsed = parse_operator_output(
        output,
        kind="support-preview",
        exit_code=code,
        max_bytes=TEST_OPERATOR_OUTPUT_BYTES,
    )
    if startup_failure:
        assert code == 2 and parsed.status == "refused"
        assert parsed.payload["reason_code"] == "sam_startup_timed_out"
        assert b"private detail" not in output
    else:
        assert code == 0 and parsed.status == "succeeded"


def test_preview_packet_duplicate_keys_and_untrusted_reason_codes_fail_closed():
    from image_correction.correction_review_operator import parse_support_preview_request
    from image_correction.wp8_live_io import parse_operator_output

    with pytest.raises(OperatorReviewError, match="duplicate"):
        parse_support_preview_request(b'{"job_id":"a","job_id":"b"}', max_bytes=100)
    assert str(SupportPreviewError("private detail")) == "support_preview_invalid"
    output = json.dumps(
        {
            "status": "failed",
            "reason": "correction_support_preview",
            "reason_code": "private detail",
        }
    ).encode()
    assert (
        parse_operator_output(
            output,
            kind="support-preview",
            exit_code=2,
            max_bytes=TEST_OPERATOR_OUTPUT_BYTES,
        ).status
        == "unresolved"
    )


@pytest.mark.asyncio
async def test_register_automatic_plan_hosted_on_placement_uses_host_contact_base_fraction(
    project_tmp, project_root, monkeypatch
):
    """F1: preview-backed hosted 'on' placement forwards host_contact_base_fraction."""
    import base64
    import hashlib
    import io
    from contextlib import contextmanager
    from dataclasses import replace
    from datetime import UTC, datetime, timedelta
    from typing import Any, cast

    from fastapi import FastAPI
    from PIL import Image, ImageDraw

    import image_correction.correction_review_operator as operator_module
    from image_correction.audit_service import (
        UNGATED_CHANGE_KINDS,
        AuditInvocation,
        QwenAuditService,
    )
    from image_correction.automatic_placement import accept_automatic_placement, placement_limits
    from image_correction.automatic_review import AutomaticAuthorizationResult, AutomaticRefusal
    from image_correction.config import (
        RuntimeSettings,
        load_runtime_settings,
        resolve_runtime_settings,
    )
    from image_correction.contracts import CorrectionPolicy, CorrectionRequest, ImageSize
    from image_correction.correction_gate import (
        CorrectionGateInvocation,
        PreEditorStatus,
        RequirementAuditCoordinator,
    )
    from image_correction.correction_jobs import (
        CorrectionArtifactKind,
        CorrectionJobState,
        CorrectionJobStore,
        CorrectionStoreLimits,
        correction_request_digest,
    )
    from image_correction.correction_pipeline import SupportStatus
    from image_correction.correction_production import CorrectionProductionComposition
    from image_correction.correction_review_operator import (
        OperatorSupportRefusal,
        register_automatic_plan,
    )
    from image_correction.editor_contracts import ReferenceSupport
    from image_correction.masking import validate_mask_png
    from image_correction.paths import ProjectPaths
    from image_correction.prompts import PromptFormat, PromptRole, build_prompt_envelope
    from image_correction.qwen_client import LocalImageAttachment, QwenClient
    from image_correction.requirement_planner import (
        PlannerImage,
        PlannerServiceDecision,
        RequirementPlannerService,
        RequirementPlanningInvocation,
        RequirementPlanningResult,
    )
    from image_correction.reviewed_authorizations import (
        ReviewedExecutionRegistry,
        runtime_config_sha256,
    )
    from image_correction.sam3_contracts import (
        PixelBox,
        SamCandidate,
        SamQueryResult,
        SamResponse,
    )
    from image_correction.vlm_prompts import ImageManifestEntry, VlmPromptRenderer
    from tests.config_factories import TestQwenClientConfig as QwenClientConfig
    from tests.config_factories import make_requirement_planner_service
    from tests.integration.test_qwen_audit_service import response as qwen_response
    from tests.support.audit_kinds import COMMITTED_AUDIT_NA_KINDS
    from tests.support.model_text import enable_fixture_reader
    from tests.support.tracked_configs import copy_tracked_tree
    from tests.unit.reviewed_placement_fixtures import TEST_GUARD
    from tests.unit.test_correction_gate import UnusedQwenProvider
    from tests.unit.test_correction_runtime import composed_runtime
    from tests.unit.test_support_assembly import _capabilities

    src_buf = io.BytesIO()
    Image.new("RGB", (1000, 1000), (20, 20, 20)).save(src_buf, format="PNG")
    source_bytes = src_buf.getvalue()
    source_sha = hashlib.sha256(source_bytes).hexdigest()

    # Exact thin edit-obj-01 r19 windowsill [215, 440, 890, 500] at 1000x1000.
    sill_img = Image.new("L", (1000, 1000), 0)
    ImageDraw.Draw(sill_img).rectangle([215, 440, 889, 499], fill=255)
    mask_buf = io.BytesIO()
    sill_img.save(mask_buf, format="PNG")
    sill_mask_bytes = mask_buf.getvalue()
    validated_sill = validate_mask_png(sill_mask_bytes, width=1000, height=1000)

    class HostedSillSamDouble:
        def __init__(self, provenance: Any) -> None:
            self._provenance = provenance

        def segment(self, work_item: Any, *, timeout_seconds: float) -> SamResponse:
            assert timeout_seconds > 0
            results = []
            for query in work_item.request.queries:
                results.append(
                    SamQueryResult(
                        query_id=query.query_id,
                        status="detected",
                        candidates=(
                            SamCandidate(
                                candidate_id=f"{query.query_id}-sill-1",
                                query_id=query.query_id,
                                score=0.95,
                                box=PixelBox(**validated_sill.box.model_dump()),
                                area_pixels=validated_sill.area_pixels,
                                mask_png_base64=base64.b64encode(sill_mask_bytes).decode(),
                                mask_sha256=validated_sill.sha256,
                            ),
                        ),
                    )
                )
            return SamResponse(
                request_id=work_item.request.request_id,
                image_id=work_item.request.image_id,
                results=tuple(results),
                provenance=self._provenance,
            )

    async def _run_case(
        *,
        label: str,
        host_contact_base_fraction: float,
        vlm_sill_box: list[int],
    ) -> tuple[AutomaticAuthorizationResult | AutomaticRefusal, list[tuple[SupportStatus, str]]]:
        root = project_tmp / f"hosted-on-{label}"
        root.mkdir(parents=True, exist_ok=True)
        for directory in ("configs", "prompts"):
            copy_tracked_tree(project_root, root, directory)
        raw_cfg = load_runtime_settings("configs/dev.yaml", root).settings.model_dump(mode="python")
        raw_cfg["placement_semantic_guard"] = TEST_GUARD.model_dump(mode="python")
        raw_cfg["placement_planning"]["host_contact_base_fraction"] = host_contact_base_fraction
        raw_cfg["correction"]["review"]["automatic_add"]["placement_fallback"] = "primary_only"
        enable_fixture_reader(raw_cfg)
        resolved = resolve_runtime_settings(RuntimeSettings.model_validate(raw_cfg), root)
        config_sha = runtime_config_sha256(resolved)

        prompt_text = "Put a small potted plant on a windowsill."
        ledger = _v6_edit_ledger(
            prompt_text,
            [
                {
                    "segment": 0,
                    "excerpt": "a windowsill",
                    "kind": "entity",
                    "atomic": True,
                    "change_kind": "layout",
                    "role": "final",
                    "left_context": "on ",
                    "right_context": ".",
                    "plain_noun_phrase": True,
                    "polarity": "affirmative",
                },
                {
                    "segment": 0,
                    "excerpt": "a small potted plant",
                    "kind": "entity",
                    "atomic": True,
                    "change_kind": "object_add",
                    "role": "final",
                    "left_context": "Put ",
                    "right_context": " on",
                    "plain_noun_phrase": True,
                    "polarity": "affirmative",
                },
                {
                    "segment": 0,
                    "excerpt": "on a windowsill",
                    "kind": "relation",
                    "atomic": True,
                    "change_kind": "object_add",
                    "role": "final",
                    "left_context": "plant ",
                    "right_context": ".",
                    "depends_on": [1, 0],
                    "relation_type": "on",
                    "relation_anchor": 0,
                    "polarity": "affirmative",
                },
            ],
            non_visual=[
                {
                    "segment": 0,
                    "excerpt": "Put",
                    "left_context": "",
                    "right_context": " a small potted plant",
                }
            ],
            stage_count_review=False,
            edit_instruction=False,
        )

        by_text = {item.text: (idx, item) for idx, item in enumerate(ledger.requirements)}
        sill_idx, sill_req = by_text["a windowsill"]
        plant_idx, plant_req = by_text["a small potted plant"]
        rel_idx, rel_req = by_text["on a windowsill"]

        class ExactLedgerPlanner(RequirementPlannerService):
            async def plan(
                self, _invocation: RequirementPlanningInvocation
            ) -> RequirementPlanningResult:
                return RequirementPlanningResult(
                    ledger=ledger, decision=PlannerServiceDecision.COMPLETE, fallback_used=False
                )

        runs_dir = root / "runs" / "hosted-on"
        runs_dir.mkdir(parents=True, exist_ok=True)
        source_path = runs_dir / "source.png"
        source_path.write_bytes(source_bytes)

        assert resolved.settings.correction is not None
        request = CorrectionRequest(
            request_id=f"job-hosted-on-{label}",
            original_prompt=prompt_text,
            enhanced_prompt=None,
            source_image_id="source-1",
            source_sha256=source_sha,
            source_size=ImageSize(width=1000, height=1000),
            user_selections={},
            explicit_reference_ids=(),
            policy=CorrectionPolicy(
                placement_approval="review_required",
                preservation_mode="semantic",
                max_extra_vlm_calls=1,
            ),
            provider_profile_id="test-profile",
            output_dir="runs/hosted-on",
            upstream_metadata={"fixture": "edit-obj-01-r19"},
        )
        attachment = LocalImageAttachment(
            ImageManifestEntry(
                label="SOURCE", image_id="source-1", sha256=source_sha, width=1000, height=1000
            ),
            source_path,
        )
        invocation = CorrectionGateInvocation(
            request=request,
            planning=RequirementPlanningInvocation(
                edit_instruction=False,
                request_id=request.request_id,
                allow_cloud=False,
                original_prompt=build_prompt_envelope(
                    prompt_id=ledger.original_prompt_id,
                    role=PromptRole.ORIGINAL,
                    raw_content=prompt_text,
                    declared_format=PromptFormat.NATURAL_LANGUAGE,
                ),
                source_image=PlannerImage(
                    image_id="source-1",
                    sha256=source_sha,
                    media_type="image/png",
                    width=1000,
                    height=1000,
                    data=source_bytes,
                ),
            ),
            audit=AuditInvocation(
                request=request,
                source_image=attachment,
                change_kind_ceiling=UNGATED_CHANGE_KINDS,
            ),
            deadline_monotonic=1e12,
        )

        class GateScriptedTransport:
            def __init__(self) -> None:
                self.replies = [
                    json.dumps(
                        {
                            f"r{sill_idx}": {
                                "requirement": sill_req.text,
                                "evidence": "The windowsill is visible.",
                                "answer": "yes - clearly shown",
                            },
                            f"r{plant_idx}": {
                                "requirement": plant_req.text,
                                "evidence": "The small potted plant is missing.",
                                "answer": "no - missing",
                            },
                            f"r{rel_idx}": {
                                "requirement": rel_req.text,
                                "evidence": "The plant is not on the windowsill.",
                                "answer": "no - missing",
                            },
                        }
                    ),
                    json.dumps(
                        {
                            f"r{plant_idx}": {
                                "requirement": plant_req.text,
                                "instruction": "Add a small potted plant.",
                                "action": "add_missing_object",
                                "target": plant_req.text,
                                "target_requirement_id": plant_req.id,
                            },
                            f"r{rel_idx}": {
                                "requirement": rel_req.text,
                                "instruction": "Put a small potted plant on a windowsill.",
                                "action": "add_missing_object",
                                "target": plant_req.text,
                                "target_requirement_id": plant_req.id,
                            },
                        }
                    ),
                    json.dumps(
                        {
                            "object": plant_req.text,
                            "count_form": "unquantified",
                            "count_value": 1,
                            "count_span": plant_req.text,
                            "existing_boxes": [],
                            "visible_count": 0,
                            "anchor": {
                                "name": sill_req.text,
                                "relation": "on",
                                "keep_item": "k0",
                                "box": vlm_sill_box,
                            },
                            "keep": {
                                "k0": {
                                    "item": sill_req.text,
                                    "boxes": [vlm_sill_box],
                                }
                            },
                            "scene_objects": [],
                            "new_boxes": [[225, 370, 295, 455]],
                            "status": "proposed",
                        }
                    ),
                ]
                self.index = 0

            def create_completion(self, **_kwargs: Any) -> dict[str, Any]:
                content = self.replies[self.index]
                self.index += 1
                return qwen_response(content)

            def close(self) -> None:
                return None

        transport = GateScriptedTransport()

        @contextmanager
        def qwen_client_context() -> Any:
            with QwenClient(
                project_root=root,
                config=QwenClientConfig(
                    base_url="http://127.0.0.1:8080/v1", expected_model="qwen35-2b"
                ),
                transport=transport,
            ) as client:
                yield client

        assert resolved.settings.placement_planning is not None
        auditor = QwenAuditService(
            paths=ProjectPaths(root),
            renderer=VlmPromptRenderer(root),
            client_context=qwen_client_context,
            protocol="observation_first_v1",
            not_applicable_kinds=COMMITTED_AUDIT_NA_KINDS,
            placement=replace(
                placement_limits(
                    resolved.settings.placement_planning,
                    resolved.settings.placement_semantic_guard,
                    automatic=True,
                ),
                planning_budget_seconds=600.0,
            ),
        )
        coordinator = RequirementAuditCoordinator(
            planner=make_requirement_planner_service(
                ExactLedgerPlanner,
                qwen=UnusedQwenProvider(),
                include_source_image=False,
                primary_repair_attempts=0,
                max_attempts=4,
            ),
            auditor=auditor,
        )
        outcome = await coordinator.run(invocation)
        assert outcome.status is PreEditorStatus.NEEDS_REVIEW, outcome.reason_codes
        assert outcome.placement_proposal is not None, (
            outcome.reason_codes,
            outcome.provider_failures,
            transport.index,
        )

        store_dir = runs_dir / "store"
        store_dir.mkdir(parents=True, exist_ok=True)
        store = CorrectionJobStore(
            root,
            store_dir / "jobs.sqlite3",
            store_dir / "artifacts",
            CorrectionStoreLimits(
                busy_timeout_ms=1000,
                handoff_max_attempts=3,
                handoff_retry_backoff_seconds=0.05,
                max_transaction_records=3,
                max_recovery_jobs=10,
                retention_seconds=0,
            ),
        )
        request_bytes = request.model_dump_json().encode("utf-8")
        job, _ = store.create_job(
            request.request_id,
            actor_id="actor-1",
            idempotency_key=f"hosted-on-{label}",
            request_sha256=correction_request_digest(request_bytes, source_bytes, b"", b""),
            candidate_review_mode="automatic",
            deadline_at=datetime.now(UTC) + timedelta(minutes=5),
        )
        for state in (CorrectionJobState.QUEUED, CorrectionJobState.PLANNING):
            job = store.transition(job.job_id, state, expected_etag=job.etag)
        store.add_artifact(
            job.job_id,
            CorrectionArtifactKind.REQUEST,
            "application/json",
            request_bytes,
        )
        store.add_artifact(
            job.job_id, CorrectionArtifactKind.SOURCE_IMAGE, "image/png", source_bytes
        )
        store.add_artifact(
            job.job_id,
            CorrectionArtifactKind.PLANNING_EVIDENCE,
            "application/json",
            outcome.model_dump_json().encode("utf-8"),
        )
        registry = ReviewedExecutionRegistry(store, config_sha256=config_sha, resolved=resolved)
        route_id = resolved.settings.correction.candidate_policy.ordered_service_ids[0]
        capability = _capabilities(references=ReferenceSupport.MULTIPLE)
        monkeypatch.setattr(operator_module, "_load_route_capabilities", lambda *_: capability)
        assert resolved.settings.correction.review.automatic_add is not None
        bundle = accept_automatic_placement(
            store=store,
            registry=registry,
            request=request,
            job=job,
            outcome=outcome,
            planning=resolved.settings.placement_planning,
            guard=resolved.settings.placement_semantic_guard,
            limits=resolved.settings.correction.review.automatic_add,
            config_sha256=config_sha,
            service_id=route_id,
            capability_id=capability.capability_id,
            editor_seed=resolved.settings.correction.review.placement_editor_seed,
        )
        store.add_artifact(
            job.job_id,
            CorrectionArtifactKind.PLAN_REVIEW_BUNDLE,
            "application/json",
            bundle.model_dump_json().encode("utf-8"),
        )
        await_job = store.transition(
            job.job_id,
            CorrectionJobState.AWAITING_PLAN_REVIEW,
            expected_etag=store.get_job(job.job_id).etag,  # type: ignore[union-attr]
            reason_code="reviewed_replay_required",
        )
        assert await_job.state is CorrectionJobState.AWAITING_PLAN_REVIEW

        runtime = composed_runtime(root)
        runtime._store = store
        runtime._settings = replace(
            runtime._settings,
            config_sha256=config_sha,
            max_source_image_pixels=resolved.settings.correction.service.max_image_pixels,
            max_request_bytes=resolved.settings.correction.service.max_request_bytes,
        )
        composition = CorrectionProductionComposition(
            app=cast(FastAPI, object()),
            runtime=runtime,
            registry=registry,
            resolved=resolved,
            route_capability_ids={route_id: capability.capability_id},
        )
        seen_human_refusals: list[tuple[SupportStatus, str]] = []
        real_human_register = operator_module.register_human_reviewed_plan

        def spy_human_register(*args: object, **kwargs: object) -> tuple[str, bool]:
            try:
                return real_human_register(*args, **kwargs)  # type: ignore[arg-type]
            except OperatorSupportRefusal as error:
                seen_human_refusals.append((error.status, error.reason))
                raise

        monkeypatch.setattr(operator_module, "register_human_reviewed_plan", spy_human_register)
        try:
            expected_sam = operator_module._preview_sam_provenance(
                resolved.settings.require_segmentation(),
                resolved.settings.correction.support_preview,
            )
            result = register_automatic_plan(
                composition,
                job.job_id,
                evaluated_at=datetime.now(UTC),
                sam_executor=HostedSillSamDouble(expected_sam),
            )
            return result, seen_human_refusals
        except AutomaticRefusal as refusal:
            return refusal, seen_human_refusals
        finally:
            await runtime.close()

    # Exact thin sill at 0.25 passes planning, SAM preview & human/auto registration.
    admitted, admitted_refusals = await _run_case(
        label="admit-025",
        host_contact_base_fraction=0.25,
        vlm_sill_box=[215, 440, 890, 500],
    )
    assert isinstance(admitted, AutomaticAuthorizationResult)
    assert len(admitted.authorization_ids) == 1
    assert admitted_refusals == []

    # Under 1.0, even if C2 sees a taller keep box and stops with r19, preview-backed
    # SAM support against the thin sill refuses at register_human_reviewed_plan & G36.
    refused, human_refusals = await _run_case(
        label="refuse-100",
        host_contact_base_fraction=1.0,
        vlm_sill_box=[215, 350, 890, 500],
    )
    assert isinstance(refused, AutomaticRefusal)
    assert (refused.gate_id, refused.reason_code) == (
        "G36",
        "automatic_support_insufficient_host_contact",
    )
    assert human_refusals == [(SupportStatus.NEEDS_REVIEW, "support_insufficient_host_contact")]
