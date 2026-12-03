"""Exercise lease ownership and refusal mapping without starting a socket or backend."""

from contextlib import closing
from pathlib import Path

import pytest

from image_correction.embedding_server import (
    compose_managed_embedding_service,
    create_managed_embedding_app,
)
from image_correction.gpu_lease import GpuLeaseManager
from image_correction.knowledge_production import _embedding_refusal
from image_correction.managed_embeddings import ManagedEmbeddingBackend
from image_correction.openai_embeddings import OpenAIEmbeddingError
from tests.support.embedding_service_profile import embedding_service_resolved


@pytest.mark.parametrize("close_fails", [False, True])
def test_embedding_lifespan_retracts_only_its_declaration(
    project_root: Path, project_tmp: Path, monkeypatch: pytest.MonkeyPatch, close_fails: bool
) -> None:
    async def unused_factory(*_args: object, **_kwargs: object) -> ManagedEmbeddingBackend:
        raise AssertionError("the lifespan test must leave the backend unloaded")

    composition = compose_managed_embedding_service(
        embedding_service_resolved(project_root, project_tmp),
        backend_factory=unused_factory,
    )
    lease = composition.declaration
    assert lease is not None
    peer = GpuLeaseManager(lease.policy, participant=lease.participant)
    markers = lease.policy.directory
    pattern = f"protocol-v4-{lease.participant}.*"
    failure = RuntimeError("embedding service close failed")
    markers_at_close: list[Path] = []

    async def close() -> None:
        markers_at_close.extend(markers.glob(pattern))
        if close_fails:
            raise failure

    monkeypatch.setattr(composition.service, "close", close)
    settings = composition.service.settings
    app = create_managed_embedding_app(
        service=composition.service,
        api_settings=composition.api_settings,
        model=settings.model,
        dimensions=settings.dimensions,
        lease_declaration=lease,
    )

    async def exercise() -> None:
        (peer_marker,) = markers.glob(pattern)
        try:
            async with app.router.lifespan_context(app):
                active = set(markers.glob(pattern))
                assert len(active) == 2 and peer_marker in active
        except RuntimeError as exc:
            assert close_fails and exc is failure
        else:
            assert not close_fails
        assert set(markers_at_close) == active
        assert set(markers.glob(pattern)) == {peer_marker}, (
            "embedding shutdown leaked its declaration"
        )
        assert peer.missing_protocol((peer.participant,)) == ()

    try:
        peer.publish_protocol()
        # The real lifespan and the close double complete without suspending.
        with closing(exercise()) as operation, pytest.raises(StopIteration):
            operation.send(None)
    finally:
        lease.retract_protocol()
        peer.retract_protocol()


@pytest.mark.parametrize(
    ("status", "cause", "expected"),
    [
        (500, None, None),
        (501, None, None),
        (505, "embedding_identity_mismatch", None),
        (500, "embedding_overloaded", (503, "embedding_overloaded")),
        (500, "managed_embedding_timeout", (504, "managed_embedding_timeout")),
        (502, None, (503, "embedding_unavailable")),
        (503, None, (503, "embedding_unavailable")),
        (504, None, (504, "embedding_timeout")),
    ],
)
def test_server_failures_require_a_proven_retry_reason(
    status: int, cause: str | None, expected: tuple[int, str] | None
) -> None:
    error = OpenAIEmbeddingError(
        "embedding_request_failed", "private", status_code=status, cause=cause
    )
    refusal = _embedding_refusal(error)
    observed = None if refusal is None else (refusal.status_code, refusal.code)
    assert observed == expected, "embedding retry advice did not match the proven failure reason"
