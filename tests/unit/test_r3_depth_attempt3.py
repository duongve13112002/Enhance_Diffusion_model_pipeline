"""Attempt-3 regression: corrupt persisted knowledge state is a startup setup failure.

Request-time reads keep their 422 integrity mapping (covered by test_r3_depth_attempt2).
Startup has no HTTP caller, so the CLI must report its structured setup failure.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

import image_correction.cli as cli_module
from image_correction.cli import main
from image_correction.knowledge_production import (
    ConcreteKnowledgeProductionService,
    KnowledgeProductionPaths,
    _ActiveSnapshotPointer,
)
from image_correction.knowledge_runtime import KnowledgeRuntimeConfigurationError
from image_correction.knowledge_store import KnowledgeStore, KnowledgeStoredJsonError

DEEP = b"[" * 70 + b"0" + b"]" * 70
INVALID_ENCODING = b"\xff"


def snapshot_pointer(directory: Path, manifest: bytes) -> bytes:
    """A structurally valid pointer whose manifest has a matching size and digest."""
    manifest_path = directory / "depth-manifest.json"
    database_path = directory / "depth-database.sqlite3"
    manifest_path.write_bytes(manifest)
    database_path.write_bytes(b"unused")
    pointer = _ActiveSnapshotPointer(
        snapshot_id="depth-snapshot",
        database_path=database_path,
        manifest_path=manifest_path,
        database_size_bytes=len(b"unused"),
        manifest_size_bytes=len(manifest),
        manifest_sha256=hashlib.sha256(manifest).hexdigest(),
    )
    return pointer.model_dump_json().encode()


def corrupt_files(paths: KnowledgeProductionPaths, site: str, payload: bytes) -> None:
    paths.state.parent.mkdir(parents=True, exist_ok=True)
    if site == "state":
        paths.state.write_bytes(payload)
    elif site == "active_pointer":
        paths.active_manifest.write_bytes(payload)
    else:
        paths.active_manifest.write_bytes(snapshot_pointer(paths.state.parent, payload))


def start_service(project_root: Path, project_tmp: Path, site: str, payload: bytes) -> Any:
    from test_knowledge_index import NOW, _production_runtime, _ProductionEmbedding

    runtime = _production_runtime(project_root, project_tmp)
    corrupt_files(
        KnowledgeProductionPaths.from_snapshot_path(runtime.retrieval.snapshot_path), site, payload
    )
    store = KnowledgeStore(
        project_tmp, runtime.database_path, runtime.blob_root, runtime.store_limits
    )
    return ConcreteKnowledgeProductionService(
        store=store, runtime=runtime, embeddings=_ProductionEmbedding(), now=lambda: NOW
    )


SITES = ("state", "active_pointer", "active_snapshot_manifest")
PAYLOADS = {"depth": DEEP, "encoding": INVALID_ENCODING}


@pytest.mark.parametrize("site", SITES)
@pytest.mark.parametrize("payload", PAYLOADS.values(), ids=PAYLOADS.keys())
def test_startup_converts_stored_integrity_to_runtime_configuration_error(
    project_root: Path, project_tmp: Path, site: str, payload: bytes
) -> None:
    with pytest.raises(KnowledgeRuntimeConfigurationError, match="could not be restored") as raised:
        start_service(project_root, project_tmp, site, payload)
    # The stored-integrity cause is kept for diagnosis, never swallowed.
    assert isinstance(raised.value.__cause__, KnowledgeStoredJsonError)


@pytest.mark.parametrize("site", SITES)
@pytest.mark.parametrize("payload", PAYLOADS.values(), ids=PAYLOADS.keys())
def test_knowledge_serve_cli_reports_structured_setup_failure(
    project_root: Path,
    project_tmp: Path,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
    site: str,
    payload: bytes,
) -> None:
    started: list[object] = []

    def compose_with_real_production_service(_resolved: object) -> None:
        # Labelled composition double: the real startup constructor runs against the
        # corrupt files; no listener, secret, embedding backend or network is involved.
        started.append(start_service(project_root, project_tmp, site, payload))

    monkeypatch.setattr(cli_module, "_require_project_environment", lambda _resolved: None)
    monkeypatch.setattr(cli_module, "serve_curator_service", compose_with_real_production_service)

    result = main(
        ["knowledge-serve", "--project-root", str(project_root), "--config", "configs/dev.yaml"]
    )

    assert result == 2
    assert json.loads(capsys.readouterr().out) == {
        "status": "failed",
        "reason": "knowledge_service_setup",
    }
    assert started == []  # The constructor raised; no service object escaped.


def test_unrelated_startup_error_is_not_masked(
    project_root: Path, project_tmp: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Only stored-integrity errors are converted; other failures keep their own type."""
    from image_correction import knowledge_production

    def refuse(*_args: Any, **_kwargs: Any) -> Callable[..., Any]:
        raise PermissionError("test-owned failure")

    monkeypatch.setattr(knowledge_production._ProductionState, "model_validate_json", refuse)
    with pytest.raises(PermissionError):
        start_service(project_root, project_tmp, "state", b"{}")
