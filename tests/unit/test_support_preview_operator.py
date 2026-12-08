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
from tests.unit.test_reviewed_fork import SAM, _decision, _packet, _planned_parent

TEST_OPERATOR_OUTPUT_BYTES = 65_536


class SamDouble:
    """Real wire response, synthetic masks, no model or provider."""

    def __init__(self, *, count=2, fail=False):
        self.calls = 0
        self.count = count
        self.fail = fail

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
