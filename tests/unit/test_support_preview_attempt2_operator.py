"""Durable no-SAM and demand-driven preview boundaries for Attempt 2."""

from __future__ import annotations

import asyncio
import hashlib
import json
from argparse import Namespace
from dataclasses import replace
from datetime import UTC, datetime

import httpx
import pytest

from image_correction import cli, correction_production, correction_review_operator
from image_correction.config import RuntimeSettings, resolve_runtime_settings
from image_correction.correction_jobs import CorrectionArtifactKind, CorrectionJobConflictError
from image_correction.correction_jobs_api import create_correction_jobs_app
from image_correction.correction_review_operator import (
    PlacementDecisionResult,
    ReviewedForkResult,
    SupportPreviewRequestFile,
    fork_reviewed_child,
    preview_reviewed_support,
)
from image_correction.requirement_planner import PlannerProviderCompletion
from image_correction.reviewed_authorizations import (
    ReviewedExecutionRegistry,
    runtime_config_sha256,
)
from image_correction.reviewed_plan_lineage import ReviewedPlanSource
from image_correction.support_assembly import assemble_correction_pipeline_input
from image_correction.support_preview import FrozenSupportPreview
from tests.support.tracked_configs import copy_tracked_tree
from tests.unit import test_reviewed_fork as fork_helpers
from tests.unit.test_correction_gate import UnusedQwenProvider
from tests.unit.test_correction_jobs_api import api_limits, authorize
from tests.unit.test_correction_review_operator import _resolved
from tests.unit.test_correction_runtime import composed_runtime, runtime_settings
from tests.unit.test_support_preview_operator import SamDouble, child


async def no_sam_child(project_tmp, project_root, monkeypatch, kind):
    original_runtime = composed_runtime
    original_resolved = _resolved
    original_request = fork_helpers._v06_request
    original_runtime_settings = runtime_settings

    def local_runtime(path, **kw):
        owned = path / "fork-project" / ".tmp/tests/runtime"
        owned.mkdir(parents=True, exist_ok=True)
        return original_runtime(owned, **kw)

    class GlobalPlannerDouble(UnusedQwenProvider):
        async def complete(self, **_kwargs: object) -> PlannerProviderCompletion:
            content = json.dumps(
                {
                    "contract_version": "5",
                    "coverage_complete": True,
                    "source_selectors": [],
                    "requirements": [
                        {
                            "segment": 0,
                            "kind": "global",
                            "excerpt": "twilight_lighting",
                            "atomic": True,
                        }
                    ],
                }
            )
            return PlannerProviderCompletion(
                provider_id=self.descriptor.provider_id,
                model_id=self.descriptor.model_id,
                content=content,
                sha256=hashlib.sha256(content.encode()).hexdigest(),
            )

    if kind == "global":
        # The model double states the global obligation; prompt tags grant no authority.
        monkeypatch.setitem(original_runtime.__globals__, "UnusedQwenProvider", GlobalPlannerDouble)

    def no_sam_settings(root, *, language_fields):
        resolved = original_resolved(root, language_fields=language_fields)
        data = resolved.settings.model_dump(mode="python")
        data["policy"].update(allow_global_edit=True, placement_approval="approved_scope")
        segmentation = data["segmentation"]
        segmentation.update(
            deployment_mode="external",
            endpoints=[{"url": "https://sam.example.invalid:443/v1"}],
            allow_remote_endpoint=True,
            service_api_key_file="./.secrets/test-owned-sam.key",
            service=None,
            # B3: the managed device, workers and lease live in ``resources`` + ``gpu_lease``.
            resources=None,
            gpu_lease=None,
        )
        for name in (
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
            segmentation[name] = None
        return resolve_runtime_settings(RuntimeSettings.model_validate(data), root)

    def permitted_request(*args, **kwargs):
        request = original_request(*args, **kwargs)
        if kind == "global":
            # Since 65248d3 (R3-SEMANTIC-DEFAULT a1) a global edit must serve an
            # untargeted GL requirement, so the parent's ledger declares one.
            prompt = "global:twilight_lighting"
            payload = request.model_dump(mode="python")
            payload["original_prompt"] = prompt
            payload["prompt_evidence"]["original"]["sha256"] = hashlib.sha256(
                prompt.encode("utf-8")
            ).hexdigest()
            request = type(request).model_validate(payload)
        return request.model_copy(
            update={
                "policy": request.policy.model_copy(
                    update={"allow_global_edit": True, "placement_approval": "approved_scope"}
                )
            }
        )

    monkeypatch.setattr(
        fork_helpers,
        "runtime_settings",
        lambda: replace(
            original_runtime_settings(), allow_global_edit=True, allow_approved_placement=True
        ),
    )
    monkeypatch.setattr(fork_helpers, "composed_runtime", local_runtime)
    monkeypatch.setattr(fork_helpers, "_resolved", no_sam_settings)
    monkeypatch.setattr(fork_helpers, "_v06_request", permitted_request)
    h = await fork_helpers._planned_parent(project_tmp, project_root, monkeypatch)
    h.composition = replace(
        h.composition,
        registry=ReviewedExecutionRegistry(
            h.runtime.store, config_sha256=runtime_config_sha256(h.resolved), resolved=h.resolved
        ),
    )
    payload = json.loads(json.dumps(h.plan_payload))
    region = payload["regions"][0]
    region.update(
        kind=kind,
        sam_text=None,
        selection=None,
        selector_box_xyxy_norm=None,
        box_xyxy_norm=[0.25, 0.25, 0.75, 0.75] if kind == "placement" else None,
    )
    edit = payload["edits"][0]
    if kind == "global":
        region["target_entity_ids"] = []
        edit.update(operation="global", target_entity_ids=[])
    elif kind == "placement":
        edit["operation"] = "add"
        for entity in payload["entities"]:
            entity.update(visibility="not_observed", box_xyxy_norm=None)
    packet = fork_helpers._packet(
        h, "no-sam", plan_source=ReviewedPlanSource.REVIEWER_CORRECTED, reviewed_plan=payload
    )
    fork = fork_reviewed_child(h.composition, packet, evaluated_at=datetime.now(UTC))
    assert isinstance(fork, ReviewedForkResult) and fork.child_job_id is not None
    decision = fork_helpers._decision(h, fork.child_job_id, "no-sam")
    preview = SupportPreviewRequestFile(
        schema_version="correction-support-preview-request-v1",
        job_id=fork.child_job_id,
        actor_id=decision.actor_id,
        expected_job_etag=fork.child_etag,
        expected_bundle_sha256=decision.expected_bundle_sha256,
    )
    return h, preview


@pytest.mark.asyncio
@pytest.mark.parametrize("kind", ["global", "placement"])
@pytest.mark.parametrize("boundary", ["operator", "cli", "api"])
async def test_no_existing_preview_and_rerun_construct_no_sam_client(
    project_tmp, project_root, monkeypatch, capsys, kind, boundary
):
    h, packet = await no_sam_child(project_tmp, project_root, monkeypatch, kind)
    calls = []

    def forbidden_client(*_a):
        pytest.fail("no-existing preview must not construct a SAM client")

    monkeypatch.setattr(correction_production, "_sam_client", forbidden_client)
    try:
        if boundary == "operator":
            for _ in range(2):
                receipt = preview_reviewed_support(
                    h.composition,
                    packet,
                    evaluated_at=datetime.now(UTC),
                    sam_executor=correction_production._support_preview_executor(h.resolved),
                )
                calls.append(receipt["created"])
        elif boundary == "cli":
            path = h.root / "runs/preview-request.json"
            path.write_text(packet.model_dump_json(), encoding="utf-8")
            monkeypatch.setattr(cli, "load_runtime_settings", lambda *_: h.resolved)
            monkeypatch.setattr(
                cli, "correction_production_from_settings", lambda *_: h.composition
            )
            # Keep the fixture runtime open between two actual CLI invocations.
            original_close = h.runtime.close
            close_calls = []

            async def counted_close():
                close_calls.append("close")

            monkeypatch.setattr(h.runtime, "close", counted_close)
            for _ in range(2):
                result = await asyncio.to_thread(
                    cli._correction_support_preview,
                    Namespace(
                        confirm_support_preview=True,
                        config="configs/dev.yaml",
                        project_root=h.root,
                        preview_request=path,
                    ),
                )
                assert result == 0
                calls.append(json.loads(capsys.readouterr().out)["created"])
            assert close_calls == ["close", "close"]
            monkeypatch.setattr(h.runtime, "close", original_close)
        else:
            app = create_correction_jobs_app(
                runtime=h.runtime,
                limits=api_limits(),
                planning_factory=lambda *_: pytest.fail("preview must not start planning"),
                review_resolver=lambda *_: None,
                review_importer=lambda *_: pytest.fail("preview must not import authorization"),
                authorize_request=authorize,
                support_preview=lambda payload, actor, job: (
                    correction_production._preview_support_from_packet(
                        h.composition, payload, actor, job
                    )
                ),
            )
            async with httpx.AsyncClient(
                transport=httpx.ASGITransport(app=app), base_url="http://test"
            ) as client:
                for _ in range(2):
                    response = await client.post(
                        f"/v1/correction/jobs/{packet.job_id}/support-preview",
                        json=packet.model_dump(mode="json"),
                        headers={"x-actor": packet.actor_id},
                    )
                    assert response.status_code == 200, response.text
                    calls.append(response.json()["created"])
        assert calls == [True, False]
        records = [
            r
            for r in h.runtime.store.artifacts_for_job(packet.job_id)
            if r.kind is CorrectionArtifactKind.SUPPORT_PREVIEW
        ]
        assert len(records) == 1
        preview = FrozenSupportPreview.model_validate_json(
            h.runtime.store.read_artifact(records[0].artifact_id), strict=True
        )
        assert preview.response is None and preview.regions == ()
        assert h.runtime.store.get_job(packet.job_id).etag == packet.expected_job_etag
        assert h.runtime.store.candidates_for_job(packet.job_id) == ()
    finally:
        await h.runtime.close()


@pytest.mark.asyncio
@pytest.mark.parametrize("boundary", ["cli", "api"])
async def test_existing_sealed_rerun_never_constructs_client(
    project_tmp, project_root, monkeypatch, capsys, boundary
):
    h, _, packet = await child(project_tmp, project_root, monkeypatch)
    executor = SamDouble()
    receipt = preview_reviewed_support(
        h.composition, packet, evaluated_at=datetime.now(UTC), sam_executor=executor
    )
    monkeypatch.setattr(
        correction_production,
        "_sam_client",
        lambda *_: pytest.fail("sealed rerun constructed client"),
    )
    try:
        if boundary == "cli":
            path = h.root / "runs/preview-request.json"
            path.write_text(packet.model_dump_json(), encoding="utf-8")
            monkeypatch.setattr(cli, "load_runtime_settings", lambda *_: h.resolved)
            monkeypatch.setattr(
                cli, "correction_production_from_settings", lambda *_: h.composition
            )
            code = await asyncio.to_thread(
                cli._correction_support_preview,
                Namespace(
                    confirm_support_preview=True,
                    config="configs/dev.yaml",
                    project_root=h.root,
                    preview_request=path,
                ),
            )
            assert code == 0
            assert (
                json.loads(capsys.readouterr().out)["preview_sha256"] == receipt["preview_sha256"]
            )
        else:
            again = correction_production._preview_support_from_packet(
                h.composition, packet.model_dump_json().encode(), packet.actor_id, packet.job_id
            )
            assert (
                again["created"] is False and again["preview_sha256"] == receipt["preview_sha256"]
            )
        assert executor.calls == 1
    finally:
        await h.runtime.close()


@pytest.mark.asyncio
async def test_cli_concurrent_seal_conflict_has_fixed_refusal_and_closes_runtime(
    project_tmp, project_root, monkeypatch, capsys
):
    h, _, packet = await child(project_tmp, project_root, monkeypatch)
    path = h.root / "runs/preview-request.json"
    path.write_text(packet.model_dump_json(), encoding="utf-8")
    monkeypatch.setattr(cli, "load_runtime_settings", lambda *_: h.resolved)
    monkeypatch.setattr(cli, "correction_production_from_settings", lambda *_: h.composition)

    original_close = h.runtime.close
    close_calls = []

    async def counted_close():
        close_calls.append("runtime-close")
        await original_close()

    monkeypatch.setattr(h.runtime, "close", counted_close)

    def conflict(*_a, **_kw):
        raise CorrectionJobConflictError("private conflict detail")

    monkeypatch.setattr(correction_review_operator, "preview_reviewed_support", conflict)
    code = await asyncio.to_thread(
        cli._correction_support_preview,
        Namespace(
            confirm_support_preview=True,
            config="configs/dev.yaml",
            project_root=h.root,
            preview_request=path,
        ),
    )
    assert close_calls == ["runtime-close"]
    output = json.loads(capsys.readouterr().out)
    assert code == 2
    assert output == {
        "status": "failed",
        "reason": "correction_support_preview",
        "reason_code": "support_preview_conflict",
    }


@pytest.mark.asyncio
async def test_registry_approved_placement_passes_both_frozen_assembly_checks(
    project_tmp, project_root, monkeypatch
):

    from tests.unit.test_reviewed_placement import integrated, packet

    owned_root = project_tmp / "placement-project"
    owned_root.mkdir()
    for directory in ("configs", "prompts"):
        copy_tracked_tree(project_root, owned_root, directory)
    composition, fixture, editor_calls = integrated(
        owned_root / ".tmp/placement-store", owned_root, monkeypatch
    )
    original_register = correction_review_operator.register_human_reviewed_plan
    observed = []

    def freeze_before_register(composition, decision, **kwargs):
        request = SupportPreviewRequestFile(
            schema_version="correction-support-preview-request-v1",
            job_id=decision.job_id,
            actor_id=decision.actor_id,
            expected_job_etag=decision.expected_job_etag,
            expected_bundle_sha256=decision.expected_bundle_sha256,
        )
        receipt = preview_reviewed_support(
            composition,
            request,
            evaluated_at=datetime.now(UTC),
            sam_executor=correction_production._support_preview_executor(composition.resolved),
        )
        decision = replace(
            decision,
            support_evidence=replace(
                decision.support_evidence,
                preview_artifact_id=receipt["preview_artifact_id"],
                preview_sha256=receipt["preview_sha256"],
            ),
        )
        return original_register(composition, decision, **kwargs)

    original_assemble = assemble_correction_pipeline_input

    def observe_assembly(*args, **kwargs):
        authority = kwargs.get("placement_authority")
        assert authority is not None
        assert authority.region_ids == frozenset(
            r.id for r in args[0].reviewed_plan.plan.regions if r.kind.value == "placement"
        )
        result = original_assemble(*args, **kwargs)
        assert result.edit_request is not None, result.support_reason_code
        observed.append(authority.proposal_id)
        return result

    from image_correction import reviewed_authorizations

    monkeypatch.setattr(
        correction_review_operator, "register_human_reviewed_plan", freeze_before_register
    )
    monkeypatch.setattr(
        correction_review_operator, "assemble_correction_pipeline_input", observe_assembly
    )
    monkeypatch.setattr(
        reviewed_authorizations, "assemble_correction_pipeline_input", observe_assembly
    )
    monkeypatch.setattr(
        correction_production,
        "_sam_client",
        lambda *_: pytest.fail("placement-only preview needs no SAM"),
    )
    try:
        result = fork_reviewed_child(
            composition,
            packet(fixture),
            evaluated_at=datetime.now(UTC),
            reviewer_id="human-operator",
        )
        assert isinstance(result, PlacementDecisionResult)
        assert result.child_job_id is not None and result.authorization_id is not None
        job = composition.runtime.store.get_job(result.child_job_id)
        assert job is not None
        auth = composition.registry.resolve(result.authorization_id, actor_id=job.actor_id)
        assert auth is not None and auth.support_request.evidence is not None
        assert auth.support_request.evidence.preview_artifact_id is not None
        assert len(observed) >= 2
        assert set(observed) == {fixture.proposal.proposal_id}
        assert editor_calls == []
        assert composition.runtime.store.candidates_for_job(job.job_id) == ()
    finally:
        await composition.runtime.close()
