"""Frozen-buffer and staged-entry regressions; every fault is a labelled CPU double."""

from __future__ import annotations

import asyncio
import hashlib
import importlib.util
import os
import subprocess
from pathlib import Path
from typing import Any

import pytest
import yaml

import image_correction
from image_correction.embedding_comparison import load_dataset, verify_dataset_manifest
from image_correction.tracked_inputs import TrackedInputError
from tests.unit.e3_platform_contracts import adapt_staging, assert_staging_cleanup

ROOT = Path(__file__).resolve().parents[2]
EXPECTED_SOURCE = Path(os.environ["PYTHONPATH"]).resolve()
assert Path(image_correction.__file__).resolve().parent.parent == EXPECTED_SOURCE


@pytest.fixture
def runner() -> Any:
    path = Path(os.environ.get("E3_RUNNER_PATH", str(ROOT / "scripts/r3_e3_compare_embeddings.py")))
    spec = importlib.util.spec_from_file_location("e3_fix5_runner", path)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return adapt_staging(module)


def test_source_origin() -> None:
    assert Path(image_correction.__file__).resolve().parent.parent == EXPECTED_SOURCE


@pytest.mark.parametrize("kind", ["manifest", "profile"])
@pytest.mark.parametrize("error_class", [OSError, KeyboardInterrupt, asyncio.CancelledError])
@pytest.mark.parametrize(
    "step",
    [
        "open",
        "handle_identity",
        "identity_interrupt",
        "buffer_acquisition",
        "write",
        "short_write",
        "flush",
        "buffered_close",
        "close_before_release",
        "write_and_close",
        "publish",
        "publish_after_link",
        "body",
    ],
)
def test_staging_step_faults_leave_no_owned_files(
    runner: Any,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    kind: str,
    error_class: type[BaseException],
    step: str,
) -> None:
    """F2's close/write-close/identity probes plus every shared staging step."""
    import image_correction.b3_cluster_smoke as b3

    primary = error_class("labelled first fault")
    secondary = OSError("labelled secondary close fault")
    original_open, original_fdopen = Path.open, os.fdopen
    original_link = os.link
    events = []

    class FaultStream:
        def __init__(self, stream: Any) -> None:
            self.stream = stream

        def __getattr__(self, name: str) -> Any:
            return getattr(self.stream, name)

        def __enter__(self) -> FaultStream:
            return self

        def __exit__(self, *args: Any) -> None:
            self.close()

        def write(self, data: bytes) -> int:
            written: int = self.stream.write(data)
            events.append("write")
            if step in {"write", "write_and_close"}:
                raise primary
            return written - 1 if step == "short_write" else written

        def flush(self) -> None:
            self.stream.flush()
            if step == "flush":
                raise primary

        def close(self) -> None:
            if step == "close_before_release":
                raise primary
            self.stream.close()
            if step == "buffered_close":
                raise primary
            if step == "write_and_close":
                raise secondary

    def open_double(path: Path, *args: Any, **kwargs: Any) -> Any:
        # The old runtime opens the final path; the new one wraps its owned fd.
        stream = original_open(path, *args, **kwargs)
        return (
            FaultStream(stream) if args == ("xb",) and path.suffix in {".json", ".yaml"} else stream
        )

    def fdopen_double(*args: Any, **kwargs: Any) -> Any:
        if step == "buffer_acquisition":
            raise primary
        return FaultStream(original_fdopen(*args, **kwargs))

    def raise_primary(*args: Any, **kwargs: Any) -> Any:
        raise primary

    def link_double(*args: Any, **kwargs: Any) -> None:
        if step == "publish_after_link":
            original_link(*args, **kwargs)
        raise primary

    monkeypatch.setattr(Path, "open", open_double)
    monkeypatch.setattr(os, "fdopen", fdopen_double)
    if step == "open":
        monkeypatch.setattr(os, "open", raise_primary)
    elif step == "handle_identity":
        monkeypatch.setattr(os, "fstat", raise_primary)
    elif step == "identity_interrupt":
        monkeypatch.setattr(b3, "directory_identity", raise_primary)
    elif step in {"publish", "publish_after_link"}:
        monkeypatch.setattr(os, "link", link_double)
    output = tmp_path / "runs/r3-e3/fault/variant"
    output.mkdir(parents=True)
    context = (
        runner.staged_input(tmp_path, "configs/evaluation/fault.local.json", b"verified bytes")
        if kind == "manifest"
        else runner.variant_profile(tmp_path, output.parent, output, "variant", b"profile: test")
    )
    with pytest.raises(OSError if step == "short_write" else error_class) as caught, context:
        assert step == "body", "A staging fault must precede consumer entry"
        raise primary
    if step == "short_write":
        assert isinstance(caught.value, OSError)
    else:
        assert caught.value is primary, "Secondary close/cleanup failure replaced the first fault"
    assert_staging_cleanup(runner, tmp_path)
    if step in {"buffered_close", "write_and_close"}:
        assert "write" in events


@pytest.mark.parametrize("kind", ["manifest", "profile"])
def test_staging_collision_preserves_preexisting_bytes(
    runner: Any, tmp_path: Path, kind: str
) -> None:
    output = tmp_path / "runs/r3-e3/existing/variant"
    output.mkdir(parents=True)
    relative = (
        "configs/evaluation/existing.local.json"
        if kind == "manifest"
        else "configs/evaluation/r3-e3-existing-variant.local.yaml"
    )
    path = tmp_path / relative
    path.parent.mkdir(parents=True)
    path.write_bytes(b"pre-existing bytes")
    context = (
        runner.staged_input(tmp_path, relative, b"new")
        if kind == "manifest"
        else runner.variant_profile(tmp_path, output.parent, output, "variant", b"new")
    )
    with pytest.raises(FileExistsError) as caught, context:
        pytest.fail("must refuse collision")
    assert path.read_bytes() == b"pre-existing bytes"
    if runner.retaining:
        assert len(getattr(caught.value, "e3_retained_files", ())) == 2
        assert list(path.parent.glob("*.partial"))
    else:
        assert list(path.parent.iterdir()) == [path]


@pytest.mark.parametrize("body_fails", [False, True])
def test_staging_retains_replacement_and_cleans_private_partial(
    runner: Any, tmp_path: Path, body_fails: bool
) -> None:
    primary = KeyboardInterrupt("labelled first interrupt")
    relative = "configs/evaluation/replaced.local.json"
    with (
        pytest.raises(KeyboardInterrupt if body_fails else RuntimeError) as caught,
        runner.staged_input(tmp_path, relative, b"owned") as path,
    ):
        path.unlink()
        path.write_bytes(b"foreign replacement")
        if body_fails:
            raise primary
    if body_fails:
        assert caught.value is primary
        assert runner.failure_reason(primary)["cleanup_error_classes"] == (
            ["CleanupUnsupportedError"] * 2 if runner.retaining else ["RuntimeError"]
        )
    else:
        assert isinstance(caught.value, RuntimeError)
    assert (tmp_path / relative).read_bytes() == b"foreign replacement"
    partials = list((tmp_path / "configs/evaluation").glob("*.partial"))
    if runner.retaining:
        assert len(partials) == 1 and partials[0].read_bytes() == b"owned"
    else:
        assert not partials


def test_frozen_snapshot_consumers_never_reopen_branch_paths(
    runner: Any, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    source = tmp_path / "branch"
    run = tmp_path / "runs/r3-e3/frozen"
    run.mkdir(parents=True)
    relatives = [
        "configs/evaluation/r3-e3.example.yaml",
        "configs/services/embedding-b3-single-gpu.example.yaml",
        "configs/services/embedding-gemma2.example.yaml",
        "evaluation-data/r3-e3-v1/synthetic-v1.jsonl",
        "evaluation-data/r3-e3-v1/manifest.json",
        "evaluation-data/r3-e3-v1/sanity-v1.jsonl",
        *runner.embedding_manifest_inputs().values(),
    ]
    committed = {relative: (ROOT / relative).read_bytes() for relative in relatives}
    for relative, data in committed.items():
        path = source / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)

    def git_double(command: list[str], **kwargs: Any) -> subprocess.CompletedProcess[bytes]:
        assert command[2].startswith("frozen:")
        return subprocess.CompletedProcess(command, 0, committed[command[2].split(":", 1)[1]])

    monkeypatch.setattr(runner.subprocess, "run", git_double)
    with runner.tracked_inputs(
        tmp_path, source, run, [source / p for p in relatives], 30.0, "frozen"
    ):
        for relative in relatives:
            (source / relative).write_bytes(b"dirty restored-path trap")
        original_read = Path.read_bytes
        reads: dict[Path, int] = {}

        def snapshot_read(path: Path) -> bytes:
            assert not path.is_relative_to(source), "consumer reopened mutable branch input"
            reads[path] = reads.get(path, 0) + 1
            data = original_read(path)
            if path.is_relative_to(run / "inputs"):
                path.write_bytes(b"changed immediately after verified read")
            return data

        monkeypatch.setattr(Path, "read_bytes", snapshot_read)
        buffers = runner.verify_tracked_inputs(tmp_path, source, run)
        assert buffers == committed
        assert all(count == 1 for count in reads.values())
        assert yaml.safe_load(buffers[relatives[0]])["query_limit"] == 296
        for relative in relatives[1:3]:
            assert yaml.safe_load(buffers[relative])["knowledge"]["embedding"]["worker_count"] == 1
        verify_dataset_manifest(buffers[relatives[4]], buffers[relatives[3]])
        assert len(load_dataset(buffers[relatives[3]])[1]) == 296
        assert load_dataset(buffers[relatives[5]])[1]


def test_snapshot_tampering_fails_before_parser(runner: Any, tmp_path: Path) -> None:
    path = tmp_path / "input"
    path.write_bytes(b"dirty")
    with pytest.raises(TrackedInputError, match="sha256_mismatch"):
        runner.verified_buffer(
            tmp_path, path, hashlib.sha256(b"clean").hexdigest(), "configs/a.yaml"
        )


@pytest.mark.parametrize("profile", ["embedding-b3-single-gpu", "embedding-gemma2"])
def test_verified_runtime_buffer_is_the_only_parser_input(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, profile: str
) -> None:
    from image_correction.config import load_runtime_settings

    encoded = (ROOT / f"configs/services/{profile}.example.yaml").read_bytes()
    path = tmp_path / "configs/test.yaml"
    path.parent.mkdir(parents=True)
    path.write_bytes(b"dirty: [")

    def forbidden_open(*args: Any, **kwargs: Any) -> Any:
        pytest.fail("verified config parser reopened its path")

    monkeypatch.setattr(Path, "open", forbidden_open)
    resolved = load_runtime_settings(path, tmp_path, config_bytes=encoded)
    assert resolved.settings.knowledge is not None
    assert resolved.settings.knowledge.embedding.worker_count == 1


@pytest.mark.parametrize("command", ["doctor", "embedding-bootstrap"])
def test_cli_passes_frozen_bytes_to_parser(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, command: str
) -> None:
    import sys

    import image_correction.cli as cli
    from image_correction.config import load_runtime_settings

    path = tmp_path / "configs/test.yaml"
    path.parent.mkdir(parents=True)
    path.write_bytes(b"dirty: [")
    encoded = (ROOT / "configs/services/embedding-b3-single-gpu.example.yaml").read_bytes()
    (tmp_path / ".venv").mkdir()
    monkeypatch.setattr(sys, "prefix", str(tmp_path / ".venv"))
    consumed = []

    def observe_parser(
        config_path: Path, project_root: Path, *, config_bytes: bytes | None = None
    ) -> Any:
        assert config_bytes == encoded
        consumed.append(config_bytes)
        return load_runtime_settings(config_path, project_root, config_bytes=config_bytes)

    monkeypatch.setattr(cli, "load_runtime_settings", observe_parser)
    if command == "embedding-bootstrap":
        from types import SimpleNamespace

        import image_correction.qwen_embedding_artifacts as artifacts

        monkeypatch.setattr(
            artifacts,
            "bootstrap_qwen3_embedding_snapshot",
            lambda *args, **kwargs: SimpleNamespace(manifest_sha256="a" * 64, downloaded=False),
        )
    assert (
        cli.main(
            [command, "--project-root", str(tmp_path), "--config", str(path)], config_bytes=encoded
        )
        == 0
    )
    assert consumed == [encoded]


@pytest.mark.parametrize("fault", ["size", "yaml", "schema"])
def test_verified_runtime_buffer_retains_parser_failure_gates(tmp_path: Path, fault: str) -> None:
    from image_correction.config import MAX_CONFIG_BYTES, ConfigurationError, load_runtime_settings

    path = tmp_path / "configs/test.yaml"
    path.parent.mkdir(parents=True)
    path.write_bytes(b"unchanged existing path")
    encoded = {"size": b"x" * (MAX_CONFIG_BYTES + 1), "yaml": b"bad: [", "schema": b"key: value"}[
        fault
    ]
    with pytest.raises(ConfigurationError):
        load_runtime_settings(path, tmp_path, config_bytes=encoded)


def test_cli_refuses_unsupported_buffer_consumer() -> None:
    from image_correction.cli import main
    from image_correction.config import ConfigurationError

    with pytest.raises(ConfigurationError, match="unsupported for this command"):
        main(["qwen-bootstrap"], config_bytes=b"must never be ignored")


def test_real_git_all_eight_input_bindings(runner: Any) -> None:
    """Track the reviewer's real Git probe without a model or network call."""
    from image_correction.tracked_inputs import TrackedInputBinding

    commit = subprocess.run(
        ["git", "rev-parse", "HEAD"], cwd=ROOT, capture_output=True, check=True, text=True
    ).stdout.strip()
    inputs = [
        "configs/evaluation/r3-e3.example.yaml",
        "configs/services/embedding-b3-single-gpu.example.yaml",
        "configs/services/embedding-gemma2.example.yaml",
        "evaluation-data/r3-e3-v1/synthetic-v1.jsonl",
        "evaluation-data/r3-e3-v1/manifest.json",
        "evaluation-data/r3-e3-v1/sanity-v1.jsonl",
        *runner.embedding_manifest_inputs().values(),
    ]
    for relative in inputs:
        data = subprocess.run(
            ["git", "show", f"{commit}:{relative}"], cwd=ROOT, capture_output=True, check=True
        ).stdout
        binding = TrackedInputBinding(path=relative, sha256=hashlib.sha256(data).hexdigest())
        current = (ROOT / relative).read_bytes()
        if current != data:
            # An implementation assignment may change tracked inputs before a PM commit.
            # The old commit's binding must refuse these new bytes, never rebind them.
            with pytest.raises(TrackedInputError, match="sha256_mismatch"):
                binding.read(ROOT)
        else:
            assert binding.read(ROOT) == data


@pytest.mark.parametrize(
    "path",
    [
        "../configs/a.json",
        "/configs/a.json",
        "C:/configs/a.json",
        "configs/../a.json",
        r"configs\a.json",
        "Configs/a.json",
        "configs/a:b.json",
        "configs//a.json",
        "configs/.secrets/a.json",
    ],
)
def test_reviewer_unsafe_relative_paths(path: str) -> None:
    from image_correction.tracked_inputs import TrackedInputBinding

    with pytest.raises(ValueError):
        TrackedInputBinding(path=path, sha256="a" * 64)


@pytest.mark.skipif(os.name != "nt", reason="Windows junction review probe")
def test_reviewer_junction_input_refused(tmp_path: Path) -> None:
    import _winapi

    from image_correction.tracked_inputs import TrackedInputBinding

    target = tmp_path / "target"
    target.mkdir()
    (target / "input.json").write_bytes(b"branch input")
    junction = tmp_path / "configs"
    winapi: Any = _winapi  # Typeshed guards this native-only test API by platform.
    winapi.CreateJunction(str(target), str(junction))
    try:
        binding = TrackedInputBinding(
            path="configs/input.json", sha256=hashlib.sha256(b"branch input").hexdigest()
        )
        with pytest.raises(TrackedInputError) as caught:
            binding.read(tmp_path)
        assert caught.value.failure == "ValueError"
        assert (target / "input.json").read_bytes() == b"branch input"
    finally:
        junction.rmdir()
