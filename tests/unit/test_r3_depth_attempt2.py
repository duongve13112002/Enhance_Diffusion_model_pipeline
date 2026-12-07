"""CPU regressions for the complete PM-triaged depth-refusal bug classes."""

from __future__ import annotations

import hashlib
import io
from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import httpx
import pytest
from pydantic import BaseModel

from image_correction import json_depth
from image_correction.correction_jobs import (
    CorrectionArtifactKind,
    CorrectionJobIntegrityError,
    CorrectionJobState,
    CorrectionJobStore,
    CorrectionJobStoreError,
    correction_request_digest,
)
from image_correction.correction_runtime import CorrectionRuntimeError
from image_correction.knowledge_production import ConcreteKnowledgeProductionService
from image_correction.knowledge_store import KnowledgeStore, KnowledgeStoredJsonError
from image_correction.model_artifacts import ArtifactLockLostError, InterProcessArtifactLock
from tests.config_factories import make_correction_api_limits, make_correction_app
from tests.support.store_transfer import fixture_store_policy, labelled_store_reader

DEEP = b"[" * 65 + b"0" + b"]" * 65


def forbidden(*_args: Any, **_kwargs: Any) -> Any:
    raise AssertionError("recursive parser reached")


@pytest.fixture
async def knowledge_service(
    project_root: Path, project_tmp: Path
) -> AsyncIterator[ConcreteKnowledgeProductionService]:
    from test_knowledge_index import NOW, _production_runtime, _ProductionEmbedding

    runtime = _production_runtime(project_root, project_tmp)
    store = KnowledgeStore(
        project_tmp, runtime.database_path, runtime.blob_root, runtime.store_limits
    )
    service = ConcreteKnowledgeProductionService(
        store=store,
        runtime=runtime,
        embeddings=_ProductionEmbedding(),
        now=lambda: NOW,
        transfer_reader_policy=fixture_store_policy(),
        transfer_reader_factory=labelled_store_reader,
    )
    try:
        yield service
    finally:
        await service.close()


@pytest.mark.parametrize("payload", [DEEP, b"\xff"])
async def test_matching_hash_snapshot_keeps_typed_integrity(
    knowledge_service: ConcreteKnowledgeProductionService,
    payload: bytes,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    service = knowledge_service
    manifest = service._runtime.retrieval.snapshot_path.parent / "depth.json"
    database = service._runtime.retrieval.snapshot_path.parent / "depth.sqlite3"
    manifest.write_bytes(payload)
    database.write_bytes(b"unused")
    service._state = service._state.model_copy(
        update={
            "candidate_manifest_path": manifest,
            "candidate_database_path": database,
            "candidate_database_size_bytes": len(b"unused"),
            "candidate_manifest_size_bytes": len(payload),
            "candidate_manifest_sha256": hashlib.sha256(payload).hexdigest(),
        }
    )
    monkeypatch.setattr(BaseModel, "model_validate_json", forbidden)
    with pytest.raises(KnowledgeStoredJsonError):
        service._load_candidate_snapshot()


async def test_bundle_get_depth_maps_to_existing_422(
    knowledge_service: ConcreteKnowledgeProductionService, monkeypatch: pytest.MonkeyPatch
) -> None:
    from test_knowledge_api import (
        FixedAuthorizer,
        _api_settings,
        _import_limits,
        _public_runtime,
    )

    from image_correction.knowledge_api import GatewayPrincipal, create_knowledge_app
    from image_correction.knowledge_production import _CuratorBundleOwner

    service = knowledge_service
    actor_id = "curator-7"
    bundle_id = "bundle-" + "a" * 24
    owner = _CuratorBundleOwner(actor_id=actor_id, bundle_sha256="a" * 64)
    service._write_json(service._curator_bundle_owner_path(actor_id, bundle_id), owner.model_dump())
    (service._paths.bundles / f"{bundle_id}.json").write_bytes(DEEP)
    app = create_knowledge_app(
        store=service._store,
        import_limits=_import_limits(),
        api_settings=_api_settings(),
        public_runtime=_public_runtime(production_enabled=True),
        record_scan_limit=17,
        authorizer=FixedAuthorizer(GatewayPrincipal(actor_id)),
        production_service=service,
    )
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as client:
        parse_owner = _CuratorBundleOwner.model_validate_json
        with monkeypatch.context() as patch:
            patch.setattr(BaseModel, "model_validate_json", forbidden)
            patch.setattr(_CuratorBundleOwner, "model_validate_json", parse_owner)
            response = await client.get(f"/knowledge-v1/bundles/{bundle_id}")
    assert response.status_code == 422
    assert response.json()["error"]["code"] == "invalid_request"


@pytest.mark.parametrize("site", ["operation", "idempotent_bundle", "selected_document"])
async def test_freeze_bundle_stored_read_siblings_refuse_integrity(
    knowledge_service: ConcreteKnowledgeProductionService,
    site: str,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from test_knowledge_index import _corpus, _d7a_selected_freeze, _write

    from image_correction.knowledge_api import KnowledgeApiError

    service = knowledge_service
    _write(service._store, _corpus())
    request = await _d7a_selected_freeze(service)
    if site == "operation":
        service._bundle_operation_path("depth").write_bytes(DEEP)
    elif site == "idempotent_bundle":
        bundle = await service.freeze_bundle(request, actor_id="curator-1", idempotency_key="depth")
        (service._paths.bundles / f"{bundle.bundle_id}.json").write_bytes(DEEP)
    else:
        active = service._active
        assert active is not None
        record = active.snapshot.records[0]
        # Inject corrupt evidence at the active retriever's selected-record lookup.
        replacement = record.model_copy(update={"evidence_document": DEEP.decode()})
        monkeypatch.setattr(active.retriever, "record_by_id", {record.record_id: replacement}.get)

        async def retrieve(_request: Any) -> Any:
            return request.retrieval_result

        monkeypatch.setattr(service, "retrieve", retrieve)
    error = KnowledgeApiError if site == "selected_document" else KnowledgeStoredJsonError
    with pytest.raises(error) as caught:
        await service.freeze_bundle(request, actor_id="curator-1", idempotency_key="depth")
    if site == "selected_document":
        assert caught.value.status_code == 422


@pytest.mark.parametrize(
    "text",
    ["Feedback log " + ":-[ " * 129, "Template notes: " + "{{" * 70 + " end"],
)
def test_plain_knowledge_text_keeps_classification(text: str) -> None:
    from image_correction.knowledge_import import _detect_content_type

    assert _detect_content_type(text.encode(), max_image_pixels=64) == "text/plain"


@pytest.mark.parametrize("text", ['"' + "[" * 129 + '"', "1", "null", "true"])
def test_scalar_knowledge_json_keeps_existing_classification(text: str) -> None:
    from image_correction.knowledge_import import _detect_content_type

    assert _detect_content_type(text.encode(), max_image_pixels=64) == "application/json"


@pytest.mark.parametrize("corruption", ["depth", "encoding", "hash"])
def test_corrupt_submitted_job_does_not_abort_healthy_recovery(
    project_tmp: Path, corruption: str
) -> None:
    from test_correction_runtime import composed_runtime, png_bytes, request

    runtime = composed_runtime(project_tmp)
    store = runtime.store
    bad_payload = {"depth": DEEP, "encoding": b"\xff", "hash": b"{}"}[corruption]
    source = png_bytes()
    for job_id, payload in (
        ("bad-job", bad_payload),
        ("healthy-job", request(source).model_dump_json().encode()),
    ):
        store.create_job(
            job_id,
            actor_id="actor-1",
            idempotency_key=job_id,
            request_sha256=correction_request_digest(payload, source, b""),
            deadline_at=datetime.now(UTC) + timedelta(seconds=60),
        )
        artifact, _created = store.add_artifact(
            job_id, CorrectionArtifactKind.REQUEST, "application/json", payload
        )
        if job_id == "bad-job" and corruption == "hash":
            store.artifact_path(artifact.artifact_id).write_bytes(b"[]")
        store.add_artifact(job_id, CorrectionArtifactKind.SOURCE_IMAGE, "image/png", source)
    recovered = {job.job_id: job for job in store.recover_interrupted()}
    assert recovered["bad-job"].state is CorrectionJobState.FAILED
    assert recovered["bad-job"].reason_code == "submission_integrity_invalid"
    assert recovered["healthy-job"].state is CorrectionJobState.QUEUED
    assert recovered["healthy-job"].reason_code == "submission_recovered"
    assert [job.job_id for job in store.runnable_jobs()] == ["healthy-job"]


@pytest.mark.parametrize("entry", ["submit", "submit_reviewed_fork"])
def test_in_process_submission_depth_refuses_before_first_write(
    project_tmp: Path, entry: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    from test_correction_runtime import composed_runtime, png_bytes, request

    from image_correction.correction_runtime import CorrectionReviewBundle

    runtime = composed_runtime(project_tmp)
    original = request(png_bytes())
    nested: Any = 0
    for _ in range(65):
        nested = [nested]
    payload = original.model_dump(mode="json")
    payload["upstream_metadata"] = {"nested": nested}
    candidate = type(original).model_validate(payload)
    monkeypatch.setattr(runtime.store, "create_job", forbidden)
    monkeypatch.setattr(runtime.store, "add_artifact", forbidden)
    arguments: dict[str, Any] = {
        "actor_id": "actor-1",
        "source_bytes": png_bytes(),
        "source_media_type": "image/png",
        "reference_bundle": None,
        "idempotency_key": "depth",
        "evaluated_at": datetime.now(UTC),
    }
    if entry == "submit_reviewed_fork":
        arguments.update(
            lineage_payload=b"{}",
            review_bundle=CorrectionReviewBundle.model_construct(),
        )
    with pytest.raises(CorrectionRuntimeError, match="submission JSON is invalid"):
        getattr(runtime, entry)(candidate, **arguments)
    assert runtime.store.get_job(candidate.request_id) is None


@pytest.mark.parametrize("depth", [64, 65])
def test_runtime_persisted_request_exact_depth_boundary(project_tmp: Path, depth: int) -> None:
    from test_correction_runtime import composed_runtime, png_bytes, request

    runtime = composed_runtime(project_tmp)
    original = request(png_bytes())
    nested: Any = 0
    # Request root and upstream metadata mapping add two containers.
    for _ in range(depth - 2):
        nested = [nested]
    payload = original.model_dump(mode="json")
    payload["upstream_metadata"] = {"nested": nested}
    candidate = type(original).model_validate(payload)
    arguments: dict[str, Any] = {
        "actor_id": "actor-1",
        "source_bytes": png_bytes(),
        "source_media_type": "image/png",
        "reference_bundle": None,
        "idempotency_key": "boundary",
        "evaluated_at": datetime.now(UTC),
    }
    if depth == 65:
        with pytest.raises(CorrectionRuntimeError):
            runtime.submit(candidate, **arguments)
        assert runtime.store.get_job(candidate.request_id) is None
    else:
        submission = runtime.submit(candidate, **arguments)
        restored = runtime.load_request_assets(
            submission.job.job_id, cloud_editor=False, evaluated_at=datetime.now(UTC)
        )
        assert restored.request == candidate


def lock_with_deep_owner(project_tmp: Path) -> InterProcessArtifactLock:
    path = project_tmp / "owner.json"
    path.write_bytes(DEEP)
    lock = InterProcessArtifactLock(
        path, timeout_seconds=0.1, stale_after_seconds=3, poll_interval_seconds=0.1
    )
    lock._last_refresh = lock._monotonic()
    return lock


@pytest.mark.parametrize("site", ["owner", "heartbeat", "still_held", "ensure_held", "exit"])
def test_lock_owner_depth_is_typed_and_records_loss(project_tmp: Path, site: str) -> None:
    lock = lock_with_deep_owner(project_tmp)
    calls = {
        "owner": lock._read_owner,
        "heartbeat": lock._heartbeat_tick,
        "still_held": lock.still_held,
        "ensure_held": lock.ensure_held,
        "exit": lambda: lock.__exit__(None, None, None),
    }
    with pytest.raises(ArtifactLockLostError):
        calls[site]()
    assert lock.lost
    assert lock._path.exists()


@pytest.mark.parametrize("exception", [RuntimeError("original"), KeyboardInterrupt(), SystemExit()])
@pytest.mark.parametrize("site", ["exit", "still_held"])
def test_lock_cleanup_never_replaces_active_exception(
    project_tmp: Path, exception: BaseException, site: str
) -> None:
    lock = lock_with_deep_owner(project_tmp)
    with pytest.raises(type(exception)) as caught:
        try:
            raise exception
        except BaseException:
            if site == "exit":
                lock.__exit__(type(exception), exception, exception.__traceback__)
            else:
                assert lock.still_held() is False
            raise
    assert caught.value is exception
    assert lock.lost and lock._path.exists()


@pytest.mark.parametrize("raw", ['{"value":"é"}'.encode(), b'{"value":"\x00"}'])
def test_linux_frame_explicit_ascii_and_nul_refusal(raw: bytes) -> None:
    from image_correction.linux_process_ownership import _decode_frame

    with pytest.raises(ValueError, match="must be ASCII"):
        _decode_frame(raw)
    assert _decode_frame(b'{"value":"\\u00e9"}') == {"value": "é"}


@pytest.mark.parametrize("site", ["health", "models"])
def test_qwen_readiness_depth_is_not_false(site: str, monkeypatch: pytest.MonkeyPatch) -> None:
    import image_correction.qwen_service as module

    calls: list[str] = []

    def open_response(request: Any, **_kwargs: Any) -> io.BytesIO:
        calls.append(request.full_url)
        payload = DEEP if site == "health" or len(calls) == 2 else b'{"status":"ok"}'
        return io.BytesIO(payload)

    monkeypatch.setattr(module, "build_opener", lambda *_args: SimpleNamespace(open=open_response))
    with pytest.raises(module.QwenServiceError, match="nesting is invalid"):
        module._default_readiness_probe("http://127.0.0.1:1/v1", "test", 1)
    assert len(calls) == (1 if site == "health" else 2)


@pytest.mark.parametrize("site", ["llama_marker", "gemini_lock", "service_info"])
def test_other_typed_refusal_sites_never_return_defaults(
    project_tmp: Path, site: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(json_depth.json, "loads", forbidden)
    if site == "llama_marker":
        from image_correction.llama_build import LlamaBuildError, LlamaSourceBuilder

        (project_tmp / ".artifact-manifest.json").write_bytes(DEEP)
        builder = object.__new__(LlamaSourceBuilder)
        with pytest.raises(LlamaBuildError):
            builder._reuse_existing(project_tmp, project_tmp / "configure", project_tmp / "build")
    elif site == "gemini_lock":
        from image_correction.gemini_reference_smoke import GeminiReferenceError, _held_lock_message

        path = project_tmp / "lock"
        path.write_bytes(DEEP)
        with pytest.raises(GeminiReferenceError):
            _held_lock_message(path)
    else:
        import image_correction.images_edit_qualification as module
        from image_correction.images_edit_qualification import (
            ServiceInfoRefusedError,
            fetch_service_info,
        )

        transport = httpx.MockTransport(
            lambda _request: httpx.Response(200, stream=httpx.ByteStream(DEEP))
        )
        monkeypatch.setattr(module.httpx, "HTTPTransport", lambda **_kwargs: transport)
        with pytest.raises(ServiceInfoRefusedError):
            fetch_service_info("http://127.0.0.1:1", timeout_seconds=1)


@pytest.mark.parametrize("payload", [DEEP, b"\xff"])
def test_composite_depth_and_encoding_have_store_integrity_type(payload: bytes) -> None:
    store = object.__new__(CorrectionJobStore)
    store.read_artifact = lambda _identifier: payload  # type: ignore[method-assign]
    record: Any = SimpleNamespace(
        result_artifact_id="report", result_sha256=hashlib.sha256(payload).hexdigest()
    )
    with pytest.raises(CorrectionJobIntegrityError):
        store._composite_link(record)


@pytest.mark.parametrize(
    ("error", "status", "code"),
    [
        (CorrectionJobIntegrityError("integrity"), 422, "reviewed_execution_invalid"),
        (CorrectionJobStoreError("store open failed"), 500, "reviewed_execution_registry_failed"),
    ],
)
async def test_execute_separates_integrity_from_operational_store_errors(
    error: Exception, status: int, code: str
) -> None:
    from test_correction_api import envelope, multipart, no_op_work

    def resolver(_identity: str) -> None:
        raise error

    item = envelope("depth-execution", no_op_work("depth-job"))
    app = make_correction_app(resolver=resolver)
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as client:
        response = await client.post("/v1/reviewed-corrections/execute", files=multipart(item))
    assert response.status_code == status
    assert response.json()["error"]["code"] == code
    if status == 422:
        assert response.json()["error"]["retryable"] is False


@pytest.mark.parametrize("cap", [64, 128])
async def test_validate_size_cap_override_returns_413_before_parser(
    cap: int, monkeypatch: pytest.MonkeyPatch
) -> None:

    app = make_correction_app(limits=make_correction_api_limits(max_metadata_bytes=cap))
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as client:
        with monkeypatch.context() as patch:
            patch.setattr(BaseModel, "model_validate_json", forbidden)
            response = await client.post(
                "/v1/reviewed-corrections/validate", content=b" " * (cap + 1)
            )
    assert response.status_code == 413


@pytest.mark.parametrize("depth", [33, 64, 65])
def test_images_evidence_uses_stored_depth_policy(
    depth: int, project_tmp: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import image_correction.external_openai_services as module

    payload = b'{"value":' + b"[" * (depth - 1) + b"0" + b"]" * (depth - 1) + b"}"
    path = project_tmp / "evidence.json"
    path.write_bytes(payload)
    seen: list[Any] = []
    monkeypatch.setattr(
        module.OpenAIImagesEditCapabilityEvidence,
        "model_validate",
        lambda value: seen.append(value) or value,
    )
    if depth <= 64:
        module.load_openai_images_capability_evidence(
            path, expected_sha256=hashlib.sha256(payload).hexdigest()
        )
        assert len(seen) == 1
    else:
        monkeypatch.setattr(json_depth.json, "loads", forbidden)
        with pytest.raises(module.ExternalServiceConfigurationError):
            module.load_openai_images_capability_evidence(
                path, expected_sha256=hashlib.sha256(payload).hexdigest()
            )
        assert seen == []
