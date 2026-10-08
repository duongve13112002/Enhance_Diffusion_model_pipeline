"""CPU-only regression coverage for the integration x A3 semantic unions."""

from __future__ import annotations

import asyncio
import threading
from dataclasses import replace
from types import SimpleNamespace
from typing import Any

import pytest
from test_auto_reference_config import ROOT, _references, _with_references
from test_openai_embeddings import FakeTransport, client, config, response

from image_correction import correction_production as production
from image_correction import openai_embeddings as embeddings
from image_correction.admitted_threads import OperationAdmission, current_admission
from image_correction.config import RuntimeSettings, load_runtime_settings
from image_correction.correction_runtime import CorrectionRuntimeError
from image_correction.reference_prompt_compiler import ReferencePromptError
from image_correction.requirement_runtime import auto_reference_stage_from_settings


@pytest.mark.parametrize("cancel", [False, True])
async def test_embedding_identity_ack_and_admission_share_owned_response_validation(
    monkeypatch: pytest.MonkeyPatch, cancel: bool
) -> None:
    started = asyncio.Event()
    release = threading.Event()
    admissions: list[OperationAdmission] = []
    loop = asyncio.get_running_loop()
    original = embeddings._validate_embedding_response_safely

    def blocked(*args: Any, **kwargs: Any) -> Any:
        admission = current_admission()
        assert admission is not None
        admissions.append(admission)
        loop.call_soon_threadsafe(started.set)
        assert release.wait(30.0), "test-owned response worker was not released"
        return original(*args, **kwargs)

    monkeypatch.setattr(embeddings, "_validate_embedding_response_safely", blocked)
    transport = FakeTransport(
        embeddings.EmbeddingRoleReply(
            response=response(_identity_sha256="a" * 64), acknowledged_input_kind="query-v1"
        )
    )
    instance = client(transport, settings=config(backend_extension_policy="input_kind_header_v1"))
    task = asyncio.create_task(
        instance._embed(("one", "two"), input_kind="query", bind_identity=True)
    )
    try:
        await asyncio.wait_for(started.wait(), 30.0)
        # The worker cannot finish before this owner-side cancellation check.
        assert admissions[0].live()
        if cancel:
            task.cancel()
            assert not admissions[0].live(), "Task.cancel must revoke before owner resumption"
            with pytest.raises(asyncio.CancelledError):
                await task
            assert instance._active_requests == 1
            assert transport.closed == 0
        else:
            release.set()
            result, acknowledged = await asyncio.wait_for(task, 30.0)
            assert acknowledged == "query-v1"
            assert result.identity_sha256 == "a" * 64
    finally:
        release.set()
        await asyncio.gather(task, return_exceptions=True)
        await asyncio.wait_for(instance.close(), 30.0)
    assert instance._active_requests == 0
    assert transport.closed == 1


def test_automatic_add_synthesis_preserves_configured_semantic_veto_override() -> None:
    resolved = load_runtime_settings("configs/dev.yaml", ROOT)
    payload = _with_references(_references(synthesize_absent_add=True))
    payload["placement_semantic_guard"]["veto_hypernyms"] = [
        {"term": "toy", "covers": ["doll", "ball"]}
    ]
    settings = RuntimeSettings.model_validate(payload)
    assert settings.requirement_planner is not None

    def forbidden(*_args: Any, **_kwargs: Any) -> Any:
        raise AssertionError("stage construction cannot call a model or knowledge service")

    stage = auto_reference_stage_from_settings(
        replace(resolved, settings=settings),
        planner_settings=settings.requirement_planner,
        client_context=forbidden,
        client_factory=forbidden,
    )
    assert stage is not None and stage._placement_limits is not None
    assert stage._placement_limits.semantic_vetoes.related_terms("doll") == {"toy", "doll"}


@pytest.mark.parametrize("later", ["budget", "input", "compiler", "fits"])
def test_candidate_input_refusal_survives_budget_with_compiler_and_fitting_precedence(
    monkeypatch: pytest.MonkeyPatch, later: str
) -> None:
    first = CorrectionRuntimeError("test-owned input refusal")
    compiler = ReferencePromptError("reference_subject_missing", "test-owned compiler refusal")

    def check(_plan: Any, service: str, *_args: Any) -> bool:
        if service == "first":
            raise first
        if later == "input":
            raise CorrectionRuntimeError("later test-owned input refusal")
        if later == "compiler":
            raise compiler
        return later == "fits"

    monkeypatch.setattr(production, "_flux_route_budget_fits", check)
    if later == "fits":
        assert production._candidate_flux_budget_fits(
            None, ("first", "second"), lambda _: None, dict.fromkeys(("first", "second"))
        )
    else:
        expected = compiler if later == "compiler" else first
        with pytest.raises(type(expected)) as caught:
            production._candidate_flux_budget_fits(
                None, ("first", "second"), lambda _: None, dict.fromkeys(("first", "second"))
            )
        assert caught.value is expected


@pytest.mark.parametrize("encoding", ["utf-8", "utf-16", "utf-32"])
@pytest.mark.parametrize("site", ["wire", "stored_bundle", "reply", "marker", "audit", "error"])
def test_a3_parser_union_refuses_depth_before_recursive_decode(
    monkeypatch: pytest.MonkeyPatch, encoding: str, site: str
) -> None:
    import httpx

    from image_correction import auto_reference_artifacts as artifacts
    from image_correction import auto_reference_audit as audit
    from image_correction import auto_reference_client as knowledge
    from image_correction import correction_jobs as jobs
    from image_correction import json_depth

    depth = 33 if site in {"wire", "audit", "error"} else 65
    text = "[" * depth + "0" + "]" * depth
    raw = text.encode(encoding)

    def forbidden(*_args: Any, **_kwargs: Any) -> Any:
        raise AssertionError("recursive JSON decoder must never see over-depth input")

    monkeypatch.setattr(json_depth.json, "loads", forbidden)
    if site in {"wire", "stored_bundle"}:
        parser = knowledge._parse_bundle if site == "wire" else knowledge.parse_stored_bundle
        with pytest.raises(knowledge.AutoReferenceClientError) as caught:
            parser(raw)
        assert caught.value.code == "bundle_invalid"
    elif site == "reply":
        with pytest.raises(artifacts.StoredReplyError):
            artifacts.decode_reply(raw)
    elif site == "marker":
        record = SimpleNamespace(
            kind=jobs.CorrectionArtifactKind.AUTO_REFERENCE_PURGE, artifact_id="x"
        )
        store = SimpleNamespace(artifacts_for_job=lambda _: [record], read_artifact=lambda _: raw)
        with pytest.raises(jobs.CorrectionJobStoreError, match="marker is invalid") as caught:
            jobs.CorrectionJobStore._auto_reference_purge_reasons(store, "job")
        assert isinstance(caught.value.__cause__, json_depth.JsonDepthError)
    elif site == "audit":
        assert audit._parse(text, (), ()) is None
    else:
        reply = httpx.Response(400, content=raw)
        try:
            assert knowledge._error_code(reply, 400, 1.0, lambda: 0.0, lambda: False) == (
                "knowledge_http_400"
            )
        finally:
            reply.close()


@pytest.mark.parametrize("operation", ["add", "replace"])
def test_automatic_material_never_bypasses_the_attested_addition_gate(tmp_path, operation) -> None:
    from image_correction.audit_plan import EditOperationKind
    from image_correction.correction_jobs import (
        AutoReferenceRevokedError,
        CorrectionJobIntegrityError,
    )
    from tests.unit.test_auto_reference_execution import Stored, _support

    stored = Stored(
        tmp_path,
        _support(EditOperationKind(operation)),
        verdict="mismatch" if operation == "replace" else "absent",
    )
    assert stored.registry.auto_reference_material(stored.authorization) is not None
    if operation == "add":
        from image_correction.correction_jobs import CorrectionArtifactKind

        parent_id = stored.store.placement_for_child("job-1").parent_job_id
        assert parent_id != "job-1"
        attestation = next(
            record
            for record in stored.store.artifacts_for_job(parent_id)
            if record.kind is CorrectionArtifactKind.PLACEMENT_ATTESTATION
        )
        # Corrupt only this test's attestation; current authority must be re-resolved.
        (stored.store.artifact_root / attestation.relative_path).write_bytes(b"{}")
        with pytest.raises(CorrectionJobIntegrityError, match="artifact integrity validation"):
            stored.registry.resolve(stored.authorization.authorization_id, actor_id="reviewer")
        with pytest.raises(AutoReferenceRevokedError, match="stale or unregistered"):
            stored.registry.auto_reference_material(stored.authorization)
    else:
        assert (
            stored.registry.resolve(stored.authorization.authorization_id, actor_id="reviewer")
            == stored.authorization
        )
        assert stored.registry.auto_reference_material(stored.authorization) is not None
