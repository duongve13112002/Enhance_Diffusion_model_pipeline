"""Fix-7 CPU ownership, refusal, scratch and generated-name regressions."""

from __future__ import annotations

import argparse
import asyncio
import importlib.util
import json
import os
import subprocess
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

import image_correction
import image_correction.e3_file_cleanup as cleanup
from tests.unit.test_e3_fix6 import FakeApi

ROOT = Path(__file__).resolve().parents[2]
assert Path(image_correction.__file__).resolve().parent.parent == Path(os.environ["PYTHONPATH"])


@pytest.fixture
def runner() -> Any:
    path = Path(os.environ.get("E3_RUNNER_PATH", str(ROOT / "scripts/r3_e3_compare_embeddings.py")))
    spec = importlib.util.spec_from_file_location("e3_fix7_runner", path)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.mark.parametrize("kind", ["manifest", "profile"])
@pytest.mark.parametrize("role", ["published", "partial", "keeper"])
@pytest.mark.parametrize("timing", ["before", "after"])
@pytest.mark.parametrize("error_class", [OSError, KeyboardInterrupt, asyncio.CancelledError])
@pytest.mark.parametrize("body_fails", [False, True])
def test_transaction_retains_uncertain_handles_without_retry(
    runner: Any,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    kind: str,
    role: str,
    timing: str,
    error_class: type[BaseException],
    body_fails: bool,
) -> None:
    """Labelled release-aware double: 72 before/after boundary schedules."""
    api = FakeApi()
    owner = cleanup.WindowsFileOwner(api)
    fault = error_class("labelled close boundary")
    primary = KeyboardInterrupt("labelled first body interrupt")
    paths: dict[int, Path] = {}
    attempts: list[int] = []
    released: set[int] = set()
    real_open = api.open

    def open_handle(path: Path, access: int, share: int) -> int:
        handle = real_open(path, access, share)
        paths[handle] = path
        return handle

    def close_handle(handle: int) -> None:
        assert handle not in attempts, "uncertain numeric handle was blindly retried"
        attempts.append(handle)
        target = (
            handle == owner.keeper
            if role == "keeper"
            else paths[handle].name.endswith(".partial") == (role == "partial")
            and handle != owner.keeper
        )
        if target and timing == "before":
            raise fault
        released.add(handle)
        if target:
            raise fault

    monkeypatch.setattr(api, "open", open_handle)
    monkeypatch.setattr(api, "close", close_handle)
    monkeypatch.setattr(runner, "file_owner", lambda: owner)
    output = tmp_path / "runs/custom/arm"
    output.mkdir(parents=True)
    context = (
        runner.staged_input(tmp_path, "configs/evaluation/custom.local.json", b"owned")
        if kind == "manifest"
        else runner.variant_profile(tmp_path, output.parent, output, "arm", b"owned")
    )
    count = len(getattr(cleanup, "RETAINED_OWNERS", ()))
    try:
        with pytest.raises(BaseException) as caught, context:
            if body_fails:
                raise primary
        assert caught.value is (primary if body_fails else fault)
        assert len(attempts) == 3, "other delete/keeper owners were skipped"
        assert len(getattr(owner, "handles", ())) == 3, "native ownership state was abandoned"
        uncertain = [h for h in owner.handles if h.state == "uncertain"]
        assert len(uncertain) == 1
        handle = uncertain[0]
        assert (handle.handle in released) == (timing == "after")
        assert cleanup.RETAINED_OWNERS[count:] == [owner]
        records = runner.failure_reason(caught.value)["retained_handles"]
        assert records == [
            {
                "path": handle.path.relative_to(tmp_path).as_posix(),
                "role": "keeper" if role == "keeper" else "delete",
                "state": "uncertain",
                "reason": "handle_release_unestablished",
            }
        ]
        if body_fails:
            assert runner.failure_reason(primary)["cleanup_error_classes"] == [error_class.__name__]
        owner.close()
        assert len(attempts) == 3
    finally:
        if hasattr(cleanup, "RETAINED_OWNERS"):
            del cleanup.RETAINED_OWNERS[count:]  # Only this test's labelled owners.


@pytest.mark.skipif(os.name != "nt", reason="Native Win32 release boundary")
@pytest.mark.parametrize("kind", ["manifest", "profile"])
@pytest.mark.parametrize("role", ["published", "partial", "keeper"])
@pytest.mark.parametrize("timing", ["before", "after"])
@pytest.mark.parametrize("body_fails", [False, True])
def test_native_handle_boundary_retains_authoritative_owner(
    runner: Any,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    kind: str,
    role: str,
    timing: str,
    body_fails: bool,
) -> None:
    api = cleanup.NativeWindowsApi()
    owner = cleanup.WindowsFileOwner(api)
    real_open, real_close = api.open, api.close
    paths: dict[int, Path] = {}
    attempts: list[int] = []
    selected: list[int] = []
    first = KeyboardInterrupt("labelled native close interruption")
    body = KeyboardInterrupt("labelled first body interruption")

    def open_handle(path: Path, access: int, share: int) -> int:
        handle = real_open(path, access, share)
        paths[handle] = path
        return handle

    def close_handle(handle: int) -> None:
        attempts.append(handle)
        target = (
            handle == owner.keeper
            if role == "keeper"
            else handle != owner.keeper
            and paths[handle].name.endswith(".partial") == (role == "partial")
        )
        if target:
            selected.append(handle)
            if timing == "before":
                raise first
        real_close(handle)
        if target:
            raise first

    monkeypatch.setattr(api, "open", open_handle)
    monkeypatch.setattr(api, "close", close_handle)
    monkeypatch.setattr(runner, "file_owner", lambda: owner)
    output = tmp_path / "runs/native/arm"
    output.mkdir(parents=True)
    count = len(getattr(cleanup, "RETAINED_OWNERS", ()))
    context = (
        runner.staged_input(tmp_path, "configs/evaluation/native.local.json", b"owned")
        if kind == "manifest"
        else runner.variant_profile(tmp_path, output.parent, output, "arm", b"owned")
    )
    try:
        with pytest.raises(KeyboardInterrupt) as caught, context:
            if body_fails:
                raise body
        assert caught.value is (body if body_fails else first)
        assert len(selected) == 1
        assert len(attempts) == 3
        retained = cleanup.RETAINED_OWNERS[count:]
        assert retained == [owner]
        assert len(runner.failure_reason(caught.value)["retained_handles"]) == 1
        if timing == "before":
            # Actual native liveness, distinct from a close-attempt assertion.
            assert api.identity(selected[0]) == owner.created_identity
        owner.close()
        assert len(attempts) == 3, "possibly released handle was retried"
    finally:
        if selected and timing == "before":
            # The test knows this injected boundary did not call CloseHandle.
            # Production has no such proof and must retain without retry.
            real_close(selected[0])
        if hasattr(cleanup, "RETAINED_OWNERS"):
            del cleanup.RETAINED_OWNERS[count:]


def test_all_handle_failures_keep_first_error_and_owner_order() -> None:
    api = FakeApi()
    owner = cleanup.WindowsFileOwner(api)
    owner.capture(1, Path("partial"))
    errors = [PermissionError("published"), OSError("partial"), KeyboardInterrupt("keeper")]
    attempts: list[int] = []

    def close(handle: int) -> None:
        attempts.append(handle)
        raise errors[len(attempts) - 1]

    api.close = close  # type: ignore[method-assign]
    count = len(getattr(cleanup, "RETAINED_OWNERS", ()))
    try:
        for index, name in enumerate(("published", "partial")):
            with pytest.raises(BaseException) as caught:
                owner.remove(Path(name))
            assert caught.value is errors[index]
        with pytest.raises(KeyboardInterrupt) as caught:
            owner.close()
        assert caught.value is errors[2]
        assert attempts == [22, 23, 21]
        assert cleanup.RETAINED_OWNERS[count:] == [owner]
        owner.close()
        assert attempts == [22, 23, 21]
    finally:
        if hasattr(cleanup, "RETAINED_OWNERS"):
            del cleanup.RETAINED_OWNERS[count:]


def test_capture_mismatch_keeps_owner_and_refuses_deletion() -> None:
    api = FakeApi()
    api.foreign = True
    owner = cleanup.WindowsFileOwner(api)
    with pytest.raises(RuntimeError, match="identity changed; retained"):
        owner.capture(1, Path("partial"))
    assert owner.created_identity is None
    assert owner.remove(Path("partial")) == cleanup.Removal(
        "retained", "ownership_binding_unavailable"
    )
    assert not any(step == "delete" for step, _ in api.events)
    owner.close()
    assert owner.keeper is None


@pytest.mark.parametrize("timing", ["before", "after"])
def test_uncertain_keeper_cannot_authorize_later_removal(timing: str) -> None:
    api = FakeApi()
    owner = cleanup.WindowsFileOwner(api)
    owner.capture(1, Path("partial"))
    close = api.close

    def fail(handle: int) -> None:
        if timing == "after":
            close(handle)
        raise OSError("labelled uncertain keeper")

    api.close = fail  # type: ignore[method-assign]
    count = len(cleanup.RETAINED_OWNERS)
    try:
        with pytest.raises(OSError):
            owner.close()
        events = list(api.events)
        assert owner.remove(Path("published")) == cleanup.Removal(
            "retained", "keeper_liveness_unestablished"
        )
        assert api.events == events
    finally:
        del cleanup.RETAINED_OWNERS[count:]


def test_native_open_passes_exact_reparse_flag() -> None:
    """ABI call double runs on POSIX too; expected value is independent of constant."""
    calls: list[tuple[Any, ...]] = []

    def create_file(*args: Any) -> int:
        calls.append(args)
        return 123

    api = cleanup.NativeWindowsApi.__new__(cleanup.NativeWindowsApi)
    api.kernel = SimpleNamespace(CreateFileW=create_file)
    assert api.open(Path("test-owned"), cleanup.DELETE, cleanup.SHARE_READ_WRITE) == 123
    assert calls == [("test-owned", 0x10000, 3, None, 3, 0x00200000, None)]


@pytest.mark.parametrize("entry", ["parent", "variant"])
def test_retaining_preflight_refuses_before_staging_or_compute(
    runner: Any, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, entry: str
) -> None:
    monkeypatch.setattr(runner, "file_owner", cleanup.RetainingFileOwner)
    events: list[str] = []

    def forbidden(*args: Any, **kwargs: Any) -> Any:
        events.append("must not run")
        pytest.fail("preflight must precede staging, resource probes and compute")

    for name in ("staged_input", "tracked_inputs", "gpu_sample", "request_embeddings", "overlay"):
        monkeypatch.setattr(runner, name, forbidden)
    directory = tmp_path / "failure"
    with pytest.raises(RuntimeError, match="E3 live cleanup unsupported") as caught:
        if entry == "parent":
            with runner.failure_scope(directory, "parent_preflight"):
                runner.run(argparse.Namespace(root=tmp_path, config=Path("unused")))
        else:
            runner.run_variant(
                tmp_path,
                tmp_path,
                tmp_path,
                None,
                {},
                SimpleNamespace(family="test"),
                "baseline",
                False,
                False,
            )
    assert not events
    assert not (tmp_path / "configs").exists()
    if entry == "variant":
        directory = tmp_path / "test-baseline-current-gpu"
    evidence = json.loads((directory / "failure.json").read_bytes())
    assert evidence["reason"] == "E3 live cleanup unsupported: shared_namespace_binding_unavailable"
    assert runner.failure_reason(caught.value)["reason"] == evidence["reason"]


@pytest.mark.parametrize("primary", [False, True])
def test_retaining_defence_reports_truthful_reason_and_bytes(
    runner: Any, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, primary: bool
) -> None:
    monkeypatch.setattr(runner, "file_owner", cleanup.RetainingFileOwner)
    first = KeyboardInterrupt("labelled first interrupt")
    with (
        pytest.raises(BaseException) as caught,
        runner.staged_input(tmp_path, "configs/evaluation/defence.local.json", b"owned"),
    ):
        if primary:
            raise first
    report = runner.failure_reason(caught.value)
    if primary:
        assert caught.value is first
        assert report["cleanup_error_classes"] == ["CleanupUnsupportedError"] * 2
    else:
        assert report["reason"] == "E3 staged cleanup refused: shared_namespace_binding_unavailable"
        assert report["cleanup_error_classes"] == ["CleanupUnsupportedError"]
    assert len(report["retained_files"]) == 2
    for record in report["retained_files"]:
        assert record["reason"] == "shared_namespace_binding_unavailable"
        assert (tmp_path / record["path"]).read_bytes() == b"owned"


def test_private_scratch_removes_tls_tokens_cache_temp_and_retains_foreign(tmp_path: Path) -> None:
    from image_correction.b3_cluster_smoke import LauncherError, OwnedScratch

    owned = OwnedScratch.create(tmp_path)
    owned.add_tree(tmp_path / ".cache" / owned.run.name)
    owned.add_tree(tmp_path / ".tmp/temp" / owned.run.name)
    for tree in owned.trees:
        (tree / "dummy.key").write_bytes(b"test-owned TLS and dummy token")
    trees = list(owned.trees)
    assert owned.remove() == 3 * len(b"test-owned TLS and dummy token")
    assert not any(tree.exists() for tree in trees)
    replacement = OwnedScratch.create(tmp_path)
    original = replacement.run.with_name(replacement.run.name + "-moved")
    replacement.run.rename(original)
    replacement.run.mkdir()
    foreign = replacement.run / "foreign"
    foreign.write_bytes(b"foreign must survive")
    with pytest.raises(LauncherError):
        replacement.remove()
    assert foreign.read_bytes() == b"foreign must survive"


@pytest.mark.parametrize("kind", ["json", "yaml"])
@pytest.mark.parametrize("partial", [False, True])
def test_generated_names_ignored_without_hiding_inputs(kind: str, partial: bool) -> None:
    ignore_root = Path(os.environ.get("E3_IGNORE_ROOT", str(ROOT)))
    command = ["git", "--work-tree", str(ignore_root), "check-ignore", "--no-index"]
    generated = f"configs/evaluation/r3-e3-test-manifest.local.{kind}"
    if partial:
        generated += "." + "a" * 32 + ".partial"
    assert subprocess.run([*command, generated], cwd=ROOT, capture_output=True).returncode == 0
    for path in (
        f"configs/evaluation/r3-e3-test.{kind}",
        f"configs/evaluation/other.local.{kind}.partial",
        f"configs/evaluation/r3-e3-test.local.{kind}.bad.partial",
    ):
        assert subprocess.run([*command, path], cwd=ROOT, capture_output=True).returncode == 1
