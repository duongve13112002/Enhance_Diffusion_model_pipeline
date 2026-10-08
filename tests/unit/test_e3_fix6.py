"""G1/G2 tracked boundary regressions and labelled native cleanup faults."""

from __future__ import annotations

import asyncio
import importlib.util
import os
from contextlib import ExitStack
from pathlib import Path
from typing import Any, cast

import pytest
from hypothesis import given
from hypothesis import strategies as st

import image_correction
from image_correction import e3_file_cleanup as cleanup

ROOT = Path(__file__).resolve().parents[2]
EXPECTED_SOURCE = Path(os.environ["PYTHONPATH"]).resolve()
assert Path(image_correction.__file__).resolve().parent.parent == EXPECTED_SOURCE


@pytest.fixture
def runner() -> Any:
    path = Path(os.environ.get("E3_RUNNER_PATH", str(ROOT / "scripts/r3_e3_compare_embeddings.py")))
    spec = importlib.util.spec_from_file_location("e3_fix6_runner", path)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_source_origin() -> None:
    assert Path(image_correction.__file__).resolve().parent.parent == EXPECTED_SOURCE


def context(runner: Any, root: Path, kind: str, name: str = "probe") -> Any:
    output = root / "runs/r3-e3" / name / "variant"
    output.mkdir(parents=True)
    return (
        runner.staged_input(root, f"configs/evaluation/{name}.local.json", b"owned")
        if kind == "manifest"
        else runner.variant_profile(root, output.parent, output, "variant", b"owned")
    )


@pytest.mark.skipif(os.name != "nt", reason="Real Win32 sharing boundary; POSIX retains")
@pytest.mark.parametrize("kind", ["manifest", "profile"])
@pytest.mark.parametrize("name", ["published", "partial"])
@pytest.mark.parametrize("interrupt", [False, True])
@pytest.mark.parametrize("boundary", ["before", "after_identity"])
def test_cleanup_replacement_survives(
    runner: Any,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    kind: str,
    name: str,
    interrupt: bool,
    boundary: str,
) -> None:
    """Replay all eight G1 cases and both-name/both-consumer before controls.

    Old runtime: inject after directory_identity's real observation. New runtime:
    inject after the delete handle's real observation; replacement must be denied.
    """
    import image_correction.b3_cluster_smoke as b3

    foreign = tmp_path / "foreign"
    foreign.write_bytes(b"foreign bytes must survive")
    foreign_identity = b3.directory_identity(foreign)
    primary = KeyboardInterrupt("labelled original interrupt")
    selected: Path | None = None
    events: list[str] = []
    active: dict[int, Path] = {}
    native = hasattr(runner, "file_owner")
    original_identity = b3.directory_identity
    native_identity = cleanup.NativeWindowsApi.identity
    native_open = cleanup.NativeWindowsApi.open

    def substitute(path: Path) -> None:
        try:
            path.unlink()
        except PermissionError:
            events.append("replacement_blocked")
            return
        foreign.rename(path)
        assert original_identity(path) == foreign_identity
        events.append("replacement_inserted")

    def old_boundary(path: Path) -> tuple[int, int]:
        identity = original_identity(path)
        if path == selected and boundary == "after_identity" and not events:
            substitute(path)
        return identity

    def open_boundary(api: Any, path: Path, access: int, share: int) -> int:
        handle = native_open(api, path, access, share)
        if access == cleanup.DELETE:
            active[handle] = path
        return handle

    def handle_boundary(api: Any, handle: int) -> cleanup.Identity:
        identity = native_identity(api, handle)
        if (
            selected is not None
            and active.get(handle) == selected
            and boundary == "after_identity"
            and not events
        ):
            substitute(active[handle])
        return identity

    monkeypatch.setattr(b3, "directory_identity", old_boundary)
    monkeypatch.setattr(cleanup.NativeWindowsApi, "open", open_boundary)
    monkeypatch.setattr(cleanup.NativeWindowsApi, "identity", handle_boundary)
    expected = KeyboardInterrupt if interrupt else RuntimeError if boundary == "before" else None
    caught: BaseException | None = None
    try:
        with context(runner, tmp_path, kind) as published:
            selected = (
                published if name == "published" else next(published.parent.glob("*.partial"))
            )
            if boundary == "before":
                substitute(selected)
            if interrupt:
                raise primary
    except BaseException as error:
        caught = error
    if expected is None:
        assert caught is None
    else:
        assert isinstance(caught, expected)
        if interrupt:
            assert caught is primary
    assert events == [
        "replacement_blocked" if native and boundary == "after_identity" else "replacement_inserted"
    ]
    survivor = foreign if foreign.exists() else selected
    assert survivor is not None and survivor.exists(), "G1 deleted foreign replacement"
    assert survivor.read_bytes() == b"foreign bytes must survive"
    assert original_identity(survivor) == foreign_identity
    if boundary == "before" and native:
        assert caught is not None
        assert selected is not None
        report = runner.failure_reason(caught)
        assert {
            "path": selected.relative_to(tmp_path).as_posix(),
            "reason": "identity_mismatch",
        } in report["retained_files"]


@pytest.mark.skipif(os.name != "nt", reason="Real Windows staging owners")
@pytest.mark.parametrize("interrupt", [False, True])
def test_nested_cleanup_appends_ordered_secondary_classes(
    runner: Any,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    interrupt: bool,
) -> None:
    primary = KeyboardInterrupt("labelled first interrupt") if interrupt else None
    first = PermissionError("inner cleanup")
    second = OSError("outer cleanup")
    events: list[str] = []
    if hasattr(runner, "file_owner"):
        original_remove = cleanup.WindowsFileOwner.remove

        def remove(owner: Any, path: Path) -> cleanup.Removal:
            if path.name in {"inner.local.json", "outer.local.json"}:
                events.append(path.name)
                raise first if path.name == "inner.local.json" else second
            return original_remove(owner, path)

        monkeypatch.setattr(cleanup.WindowsFileOwner, "remove", remove)
    else:
        original_unlink = Path.unlink

        def unlink(path: Path, *args: Any, **kwargs: Any) -> None:
            if path.name in {"inner.local.json", "outer.local.json"}:
                events.append(path.name)
                raise first if path.name == "inner.local.json" else second
            original_unlink(path, *args, **kwargs)

        monkeypatch.setattr(Path, "unlink", unlink)
    with (
        pytest.raises(KeyboardInterrupt if interrupt else PermissionError) as caught,
        ExitStack() as stack,
    ):
        for name in ("outer", "inner"):
            stack.enter_context(
                runner.staged_input(tmp_path, f"configs/evaluation/{name}.local.json", b"owned")
            )
        if primary is not None:
            raise primary
    assert caught.value is (primary if interrupt else first)
    assert events == ["inner.local.json", "outer.local.json"]
    assert runner.failure_reason(caught.value)["cleanup_error_classes"] == (
        ["PermissionError", "OSError"] if interrupt else ["OSError"]
    )


class FakeApi:
    """Labelled ABI/lifecycle double; no claim of POSIX/Windows live equivalence."""

    def __init__(self) -> None:
        self.events: list[tuple[str, int]] = []
        self.handles: dict[int, cleanup.Identity] = {10: (7, b"a" * 16)}
        self.next_handle = 20
        self.fail_step = ""
        self.error: BaseException = OSError("labelled API failure")
        self.foreign = False

    def event(self, step: str, handle: int) -> None:
        self.events.append((step, handle))
        if step == self.fail_step:
            raise self.error

    def descriptor_handle(self, descriptor: int) -> int:
        return 10

    def open(self, path: Path, access: int, share: int) -> int:
        self.event("open", access)
        assert share == (cleanup.SHARE_READ_WRITE if access else cleanup.SHARE_ALL)
        self.next_handle += 1
        self.handles[self.next_handle] = (7, b"b" * 16 if self.foreign else b"a" * 16)
        return self.next_handle

    def identity(self, handle: int) -> cleanup.Identity:
        self.event("identity", handle)
        return self.handles[handle]

    def delete(self, handle: int) -> None:
        self.event("delete", handle)
        assert self.handles[handle] == (7, b"a" * 16), "adapter deleted foreign identity"

    def close(self, handle: int) -> None:
        self.event("close", handle)


@pytest.mark.parametrize("step", ["open", "identity", "delete", "close"])
@pytest.mark.parametrize("error_class", [OSError, KeyboardInterrupt, asyncio.CancelledError])
def test_adapter_cleanup_step_faults(step: str, error_class: type[BaseException]) -> None:
    api = FakeApi()
    owner = cleanup.WindowsFileOwner(api)
    owner.capture(1, Path("partial"))
    api.fail_step = step
    api.error = error_class("labelled first failure")
    with pytest.raises(error_class) as caught:
        owner.remove(Path("published"))
    assert caught.value is api.error
    if step not in {"open", "close"}:
        assert api.events[-1][0] == "close"
    api.fail_step = ""
    owner.close()
    assert api.events[-1] == ("close", 21)


@pytest.mark.parametrize("step", ["open", "identity"])
def test_capture_failure_closes_keeper_when_acquired(step: str) -> None:
    api = FakeApi()
    owner = cleanup.WindowsFileOwner(api)
    api.fail_step = step
    with pytest.raises(OSError):
        owner.capture(1, Path("partial"))
    assert owner.remove(Path("partial")).reason == "ownership_binding_unavailable"
    api.fail_step = ""
    owner.close()
    assert owner.keeper is None


def test_identity_mismatch_retains_and_never_disposes() -> None:
    api = FakeApi()
    owner = cleanup.WindowsFileOwner(api)
    owner.capture(1, Path("partial"))
    api.foreign = True
    result = owner.remove(Path("published"))
    assert result == cleanup.Removal("retained", "identity_mismatch")
    assert not any(step == "delete" for step, _ in api.events)
    owner.close()


@given(
    volume=st.integers(min_value=0, max_value=2**64 - 1),
    file_id=st.binary(min_size=16, max_size=16),
)
def test_only_full_created_identity_is_deletable(volume: int, file_id: bytes) -> None:
    api = FakeApi()
    owner = cleanup.WindowsFileOwner(api)
    owner.capture(1, Path("partial"))
    original_open = api.open

    def candidate_open(path: Path, access: int, share: int) -> int:
        handle = original_open(path, access, share)
        api.handles[handle] = (volume, file_id)
        return handle

    api.open = candidate_open  # type: ignore[method-assign]
    result = owner.remove(Path("published"))
    if (volume, file_id) == owner.created_identity:
        assert result.status == "deleted"
    else:
        assert result == cleanup.Removal("retained", "identity_mismatch")
        assert not any(step == "delete" for step, _ in api.events)
    owner.close()


def test_volume_serial_is_part_of_identity() -> None:
    api = FakeApi()
    owner = cleanup.WindowsFileOwner(api)
    owner.capture(1, Path("partial"))
    owner.created_identity = (8, b"a" * 16)
    assert owner.remove(Path("published")) == cleanup.Removal("retained", "identity_mismatch")
    owner.close()


def test_disposition_and_close_faults_keep_first_error() -> None:
    api = FakeApi()
    owner = cleanup.WindowsFileOwner(api)
    owner.capture(1, Path("partial"))
    first = KeyboardInterrupt()
    second = PermissionError()

    def fail_delete(handle: int) -> None:
        raise first

    def fail_close(handle: int) -> None:
        raise second

    api.delete = fail_delete  # type: ignore[method-assign]
    api.close = fail_close  # type: ignore[method-assign]
    with pytest.raises(KeyboardInterrupt) as caught:
        owner.remove(Path("published"))
    assert caught.value is first
    assert cast(Any, first).e3_cleanup_errors == ("PermissionError",)


@pytest.mark.skipif(os.name != "nt", reason="Native Win32 ABI")
def test_native_abi_signatures() -> None:
    import ctypes

    api = cleanup.NativeWindowsApi()
    assert ctypes.sizeof(cleanup.FileIdInfo) == 24
    assert ctypes.sizeof(cleanup.FileDispositionInfo) == 1
    assert api.kernel.CreateFileW.restype is ctypes.c_void_p
    assert api.kernel.CreateFileW.argtypes[1:3] == [ctypes.c_uint32, ctypes.c_uint32]
    assert api.kernel.CloseHandle.argtypes == [ctypes.c_void_p]
    assert api.kernel.CloseHandle.restype is ctypes.c_int32
    for name in ("GetFileInformationByHandleEx", "SetFileInformationByHandle"):
        function = getattr(api.kernel, name)
        assert function.argtypes == [
            ctypes.c_void_p,
            ctypes.c_int,
            ctypes.c_void_p,
            ctypes.c_uint32,
        ]
        assert function.restype is ctypes.c_int32


def test_unbound_platform_retains_without_path_deletion(tmp_path: Path) -> None:
    path = tmp_path / "unbound"
    path.write_bytes(b"must survive")
    owner = cleanup.RetainingFileOwner()
    with path.open("rb") as stream:
        owner.capture(stream.fileno(), path)
    assert owner.remove(path) == cleanup.Removal("retained", "shared_namespace_binding_unavailable")
    owner.close()
    assert path.read_bytes() == b"must survive"


@pytest.mark.parametrize("kind", ["manifest", "profile"])
@pytest.mark.parametrize("interrupt", [False, True])
def test_unbound_transaction_reports_both_retained_names(
    runner: Any,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    kind: str,
    interrupt: bool,
) -> None:
    monkeypatch.setattr(runner, "file_owner", cleanup.RetainingFileOwner)
    primary = KeyboardInterrupt("original interrupt")
    with (
        pytest.raises(KeyboardInterrupt if interrupt else RuntimeError) as caught,
        context(runner, tmp_path, kind) as published,
    ):
        partial = next(published.parent.glob("*.partial"))
        if interrupt:
            raise primary
    if interrupt:
        assert caught.value is primary
    report = runner.failure_reason(caught.value)
    assert report["retained_files"] == [
        {
            "path": path.relative_to(tmp_path).as_posix(),
            "reason": "shared_namespace_binding_unavailable",
        }
        for path in (published, partial)
    ]
    assert published.read_bytes() == partial.read_bytes() == b"owned"


def test_nested_metadata_on_selected_cleanup_error_is_preserved() -> None:
    first = PermissionError()
    cleanup.append_cleanup_errors(first, [ValueError()])
    outer = OSError()
    cleanup.append_cleanup_errors(outer, [first, RuntimeError()])
    assert cast(Any, outer).e3_cleanup_errors == ("PermissionError", "ValueError", "RuntimeError")


@pytest.mark.skipif(os.name != "nt", reason="Win32 native file handles")
@pytest.mark.parametrize("kind", ["manifest", "profile"])
@pytest.mark.parametrize("name", ["published", "partial"])
@pytest.mark.parametrize("step", ["open", "identity", "delete", "close", "keeper_close"])
@pytest.mark.parametrize("error_class", [OSError, KeyboardInterrupt, asyncio.CancelledError])
def test_transaction_attempts_each_cleanup_owner(
    runner: Any,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    kind: str,
    name: str,
    step: str,
    error_class: type[BaseException],
) -> None:
    primary = KeyboardInterrupt("original body interrupt")
    fault = error_class("labelled cleanup fault")
    selected: Path | None = None
    handles: dict[int, Path] = {}
    attempts: list[Path] = []
    injected = False
    original_open = cleanup.NativeWindowsApi.open
    original_identity = cleanup.NativeWindowsApi.identity
    original_delete = cleanup.NativeWindowsApi.delete
    original_close = cleanup.NativeWindowsApi.close
    keeper: int | None = None

    def trigger(event: str, handle: int | None, path: Path | None = None) -> None:
        nonlocal injected
        target = path if path is not None else handles.get(handle or -1)
        if (
            not injected
            and selected is not None
            and event == step
            and (target == selected or (event == "keeper_close" and handle == keeper))
        ):
            injected = True
            raise fault

    def open_fault(api: Any, path: Path, access: int, share: int) -> int:
        nonlocal keeper
        if access == cleanup.DELETE:
            attempts.append(path)
            trigger("open", None, path)
        handle = original_open(api, path, access, share)
        if access == cleanup.DELETE:
            handles[handle] = path
        else:
            keeper = handle
        return handle

    def identity_fault(api: Any, handle: int) -> cleanup.Identity:
        trigger("identity", handle)
        return original_identity(api, handle)

    def delete_fault(api: Any, handle: int) -> None:
        trigger("delete", handle)
        original_delete(api, handle)

    def close_fault(api: Any, handle: int) -> None:
        # Inject after real close, avoiding a test-created leaked native handle.
        original_close(api, handle)
        trigger("keeper_close" if handle == keeper else "close", handle)
        handles.pop(handle, None)

    monkeypatch.setattr(cleanup.NativeWindowsApi, "open", open_fault)
    monkeypatch.setattr(cleanup.NativeWindowsApi, "identity", identity_fault)
    monkeypatch.setattr(cleanup.NativeWindowsApi, "delete", delete_fault)
    monkeypatch.setattr(cleanup.NativeWindowsApi, "close", close_fault)
    with pytest.raises(KeyboardInterrupt) as caught, context(runner, tmp_path, kind) as published:
        partial = next(published.parent.glob("*.partial"))
        selected = published if name == "published" else partial
        raise primary
    assert caught.value is primary
    assert injected
    assert attempts == [published, partial]
    assert runner.failure_reason(primary)["cleanup_error_classes"] == [error_class.__name__]
    if step in {"open", "identity", "delete"}:
        assert selected is not None
        assert selected.exists()
        assert (
            runner.failure_reason(primary)["retained_files"][0]["path"]
            == selected.relative_to(tmp_path).as_posix()
        )


def test_e3_private_scratch_removal_has_explicit_threat_model() -> None:
    source = (ROOT / "scripts/r3_e3_compare_embeddings.py").read_text(encoding="utf-8")
    assert "owned.remove()" in source
    assert "Decision 170b" in source
    assert "shared published names still require" in source
    assert "scratch_cleanup_failed" in source


@pytest.mark.skipif(os.name != "nt", reason="Windows binding clears failed-entry files")
@pytest.mark.parametrize("step", ["identity_recovery", "descriptor_close", "raw_close"])
@pytest.mark.parametrize("error_class", [OSError, KeyboardInterrupt, asyncio.CancelledError])
def test_failed_entry_cleanup_descriptor_and_raw_faults(
    runner: Any,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    step: str,
    error_class: type[BaseException],
) -> None:
    primary = KeyboardInterrupt("original failed entry")
    secondary = error_class("labelled cleanup failure")
    real_stat, real_close, real_fdopen = os.stat, os.close, os.fdopen
    events: list[str] = []

    def fail_first(*args: Any, **kwargs: Any) -> Any:
        raise primary

    def stat_fault(path: Any, *args: Any, **kwargs: Any) -> Any:
        if isinstance(path, int):
            events.append("identity_recovery")
            raise secondary
        return real_stat(path, *args, **kwargs)

    def close_fault(descriptor: int) -> None:
        real_close(descriptor)
        events.append("descriptor_close")
        raise secondary

    class RawOwner:
        def __init__(self, raw: Any) -> None:
            self.raw = raw

        def close(self) -> None:
            self.raw.close()
            events.append("raw_close")
            raise secondary

    class BrokenBuffer:
        def __init__(self, stream: Any) -> None:
            self.stream = stream
            self.raw = RawOwner(stream.raw)

        def __getattr__(self, name: str) -> Any:
            return getattr(self.stream, name)

        def close(self) -> None:
            raise primary

    if step == "identity_recovery":
        monkeypatch.setattr(os, "fstat", fail_first)
        monkeypatch.setattr(os, "stat", stat_fault)
    elif step == "descriptor_close":
        monkeypatch.setattr(os, "fdopen", fail_first)
        monkeypatch.setattr(os, "close", close_fault)
    else:
        monkeypatch.setattr(
            os, "fdopen", lambda *args, **kwargs: BrokenBuffer(real_fdopen(*args, **kwargs))
        )
    with (
        pytest.raises(KeyboardInterrupt) as caught,
        runner.staged_input(tmp_path, "configs/evaluation/failed-entry.json", b"owned"),
    ):
        pytest.fail("fault must precede consumer entry")
    assert caught.value is primary
    assert events == [step]
    assert runner.failure_reason(primary)["cleanup_error_classes"] == (
        ["KeyboardInterrupt", error_class.__name__]
        if step == "raw_close"
        else [error_class.__name__]
    )
    assert not list((tmp_path / "configs/evaluation").iterdir())
