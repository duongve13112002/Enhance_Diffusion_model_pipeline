"""Authority-boundary doubles; real executable shadows are PM host checks."""

from __future__ import annotations

import ctypes
import importlib
import json
import os
import sys
from pathlib import Path
from shutil import copyfile
from types import SimpleNamespace
from unittest import mock

import pytest
from conftest import copied_hook_import_scope
from hypothesis import given
from hypothesis import strategies as st

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import native_authority as native

STATE = "tools/agent-workflow/.tmp/native-unit"


def descriptor_trusted(data):
    return (
        native.descriptor_problem(
            data, Path("descriptor-double"), "file", {"S-1-5-18", "S-1-5-32-544"}, set()
        )
        is None
    )


@pytest.fixture
def authority_world(tmp_path, monkeypatch):
    root, installation = tmp_path / "project", tmp_path / "protected-installation"
    root.mkdir()
    installation.mkdir()
    executable = installation / "git.exe"
    executable.write_bytes(b"owned inert fixture, never executed")
    monkeypatch.setattr(native, "windows_roots", lambda: (installation,))
    monkeypatch.setattr(native, "protected_file", lambda path, **kw: None)
    monkeypatch.setattr(native, "windows_host_sid", lambda: "S-1-5-21-1-2-3-1000")
    native._pin.cache_clear()
    yield SimpleNamespace(root=root, executable=executable, installation=installation)
    native._pin.cache_clear()


@pytest.mark.parametrize(
    "command",
    [
        "git",
        "powershell.exe",
        "icacls.exe",
        "./git.exe",
        "../git.exe",
        "//server/share/git.exe",
        r"\\server\share\git.exe",
    ],
)
def test_bare_relative_and_unc_authority_refuses_before_metadata_or_execution(
    authority_world, monkeypatch, command
):
    w = authority_world
    monkeypatch.setattr(
        native, "no_links", lambda *a, **k: pytest.fail("untrusted name reached metadata")
    )
    with pytest.raises(ValueError):
        native.run(
            w.root,
            [command],
            7,
            lambda *a, **kw: pytest.fail("shadow executed"),
            state_dir=STATE,
            policy={"trusted_extra_principals": [], "worker_principals": []},
        )


def test_current_directory_and_path_shadows_cannot_replace_pinned_command(
    authority_world, monkeypatch
):
    w = authority_world
    (w.root / "git.exe").write_bytes(b"inert current-directory shadow")
    shadow = w.root / "path-shadow"
    shadow.mkdir()
    (shadow / "git.exe").write_bytes(b"inert PATH shadow")
    monkeypatch.chdir(w.root)
    monkeypatch.setenv("PATH", str(shadow))
    monkeypatch.setenv("PSModulePath", str(shadow))
    monkeypatch.setenv("LD_PRELOAD", "owned-untrusted-loader")
    monkeypatch.setenv("GIT_CONFIG_COUNT", "1")
    calls = []
    native.run(
        w.root,
        [str(w.executable), "--control"],
        13,
        lambda argv, **kw: calls.append((argv, kw)) or SimpleNamespace(returncode=0),
        state_dir=STATE,
        policy={"trusted_extra_principals": [], "worker_principals": []},
    )
    argv, options = calls[0]
    assert argv[0] == options["executable"] == str(w.executable)
    assert options["cwd"] == str(w.root)
    assert str(shadow) not in options["env"]["PATH"]
    assert not {"PSMODULEPATH", "LD_PRELOAD", "GIT_CONFIG_COUNT"} & {
        key.upper() for key in options["env"]
    }
    assert options["env"]["TEMP"] == str(w.root / STATE)
    assert options["timeout"] == 13


def test_shared_git_authority_overrides_reach_runner_and_absence_refuses(
    authority_world, monkeypatch
):
    import shell_targets

    w = authority_world
    calls = []
    monkeypatch.setattr(
        native,
        "controlled_run",
        lambda argv, **kw: calls.append((argv, kw)) or SimpleNamespace(returncode=0, stdout=b""),
    )
    policy = shell_targets.PathPolicy(
        w.root,
        [".tmp"],
        19,
        str(w.executable),
        STATE,
        authority_policy={"trusted_extra_principals": [], "worker_principals": []},
    )
    assert policy._git(w.root, "status") == (0, b"")
    argv, options = calls[0]
    assert argv == [str(w.executable), "-C", str(w.root), "status"]
    assert options["timeout"] == 19 and options["env"]["TEMP"] == str(w.root / STATE)
    assert options["cwd"] == str(w.root)
    assert shell_targets.PathPolicy(w.root, [".tmp"], 19)._git(w.root, "status")[0] == -1
    assert len(calls) == 1


def test_copied_codex_hook_imports_leave_native_authority_bound_to_host(
    authority_world, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import codex_guard
    import shell_targets

    hook = Path(shell_targets.__file__)
    copied_hooks = tmp_path / "copied" / "tools" / "agent-workflow" / "hooks"
    copied_hooks.mkdir(parents=True)
    copyfile(hook, copied_hooks / hook.name)
    monkeypatch.delitem(sys.modules, "shell_targets")
    original_path = sys.path.copy()

    with copied_hook_import_scope(tmp_path), monkeypatch.context() as redirect:
        redirect.setattr(codex_guard, "__file__", str(copied_hooks / "codex_guard.py"))
        with pytest.raises(FileNotFoundError):
            codex_guard.load_policy(SimpleNamespace(policy=str(tmp_path / "missing.json")))
        copied = importlib.import_module("shell_targets")
        assert Path(copied.__file__).parent == copied_hooks
        with pytest.raises(ValueError, match="native authority imported from an untrusted source"):
            copied.native_authority()

    assert sys.path == original_path
    assert "shell_targets" not in sys.modules
    host = importlib.import_module("shell_targets")
    assert Path(host.__file__) == hook
    assert host.native_authority() is native
    calls = []

    def runner(argv, **options):
        calls.append((argv, options["timeout"]))
        return SimpleNamespace(returncode=0, stdout=b"")

    monkeypatch.setattr(native, "controlled_run", runner)
    w = authority_world
    policy = host.PathPolicy(
        w.root,
        [".tmp"],
        19,
        str(w.executable),
        STATE,
        {"trusted_extra_principals": [], "worker_principals": []},
    )
    assert policy._git(w.root, "status") == (0, b"")
    assert calls == [([str(w.executable), "-C", str(w.root), "status"], 19)]


def test_project_or_worktree_executable_never_becomes_authority(authority_world):
    w = authority_world
    candidate = w.root / "worktree-copy.exe"
    candidate.write_bytes(b"inert worker-owned fixture")
    with pytest.raises(ValueError, match="outside project"):
        native.resolve(
            w.root, str(candidate), policy={"trusted_extra_principals": [], "worker_principals": []}
        )


def test_linked_or_writable_authority_refuses_before_runner(authority_world, monkeypatch):
    w = authority_world

    def unsafe(path, **kw):
        raise ValueError("worker-writable native fixture")

    monkeypatch.setattr(native, "protected_file", unsafe)
    with pytest.raises(ValueError, match="worker-writable"):
        native.run(
            w.root,
            [str(w.executable)],
            7,
            lambda *a, **k: pytest.fail("unsafe authority executed"),
            state_dir=STATE,
            policy={"trusted_extra_principals": [], "worker_principals": []},
        )
    monkeypatch.setattr(
        native, "no_links", lambda *a, **k: (_ for _ in ()).throw(ValueError("linked fixture"))
    )
    with pytest.raises(ValueError, match="linked"):
        native.resolve(
            w.root,
            str(w.executable),
            policy={"trusted_extra_principals": [], "worker_principals": []},
        )


def test_identity_change_after_pinning_refuses(authority_world):
    w = authority_world
    native.resolve(
        w.root, str(w.executable), policy={"trusted_extra_principals": [], "worker_principals": []}
    )
    w.executable.write_bytes(b"different owned inert fixture, not executed")
    with pytest.raises(ValueError, match="pinned native authority changed"):
        native.resolve(
            w.root,
            str(w.executable),
            policy={"trusted_extra_principals": [], "worker_principals": []},
        )


def test_posix_authority_requires_root_owner_and_readonly_to_other_users(tmp_path, monkeypatch):
    monkeypatch.setattr(native, "NATIVE_WINDOWS", False)
    monkeypatch.setattr(native.os, "getuid", lambda: 19, raising=False)
    for owner, mode in [(17, 0o755), (0, 0o775), (0, 0o757)]:
        monkeypatch.setattr(
            Path,
            "stat",
            lambda *a, owner=owner, mode=mode, **k: SimpleNamespace(st_uid=owner, st_mode=mode),
        )
        with pytest.raises(ValueError):
            native.protected_file(tmp_path, position="file", allowed=set(), workers=set())
    monkeypatch.setattr(Path, "stat", lambda *a, **k: SimpleNamespace(st_uid=0, st_mode=0o755))
    native.protected_file(tmp_path, position="file", allowed=set(), workers=set())


@given(st.integers(min_value=1, max_value=2**32 - 1))
def test_property_untrusted_sid_cannot_receive_any_write_or_unknown_mask(mask):
    descriptor = f"O:SYD:(A;;0x{mask:x};;;S-1-5-21-1-2-3-1001)"
    assert descriptor_trusted(descriptor) == (mask & ~native.READ_MASK == 0)


@pytest.mark.parametrize(
    "descriptor",
    [
        "O:BUD:(A;;FA;;;SY)",
        "O:SY",
        "O:SYD:NO_ACCESS_CONTROL",
        "O:SYD:(XA;;FR;;;BU)",
        "O:SYD:(A;;FA;;;BU)",
        "O:SYD:(A;;FW;;;AU)",
        "O:SYD:(A;;UNKNOWN;;;WD)",
    ],
)
def test_unknown_or_user_writable_security_descriptor_is_never_trusted(descriptor):
    assert descriptor_trusted(descriptor) is False


def test_protected_descriptor_positive_controls():
    assert descriptor_trusted("O:BAD:PAI(A;;FA;;;SY)(A;;FA;;;BA)(A;;FRFX;;;BU)")
    assert descriptor_trusted("O:SYD:(A;OICIIO;FA;;;CO)(A;;0x1200a9;;;BU)")


@pytest.mark.parametrize("failure", [None, "get", "convert"])
def test_windows_security_reader_frees_only_owned_buffers_and_loads_system_dlls(
    monkeypatch, failure
):
    """Win32 ABI/lifecycle double; no registry, ACL or kernel API is called."""
    monkeypatch.setattr(native, "NATIVE_WINDOWS", True)
    value = ctypes.create_unicode_buffer("O:SYD:(A;;FRFX;;;BU)")
    freed, loaded = [], []

    def get(*args):
        ctypes.cast(args[-1], ctypes.POINTER(ctypes.c_void_p))[0] = 123
        return 5 if failure == "get" else 0

    def convert(*args):
        if failure == "convert":
            return 0
        ctypes.cast(args[3], ctypes.POINTER(ctypes.c_void_p))[0] = ctypes.addressof(value)
        return 1

    def free(pointer):
        freed.append(pointer.value)

    advapi = SimpleNamespace(
        GetNamedSecurityInfoW=get, ConvertSecurityDescriptorToStringSecurityDescriptorW=convert
    )
    kernel = SimpleNamespace(LocalFree=free)

    def dll(name, **kwargs):
        loaded.append((name, kwargs))
        return advapi if name == "advapi32" else kernel

    monkeypatch.setattr(ctypes, "WinDLL", dll, raising=False)
    if failure:
        with pytest.raises(ValueError):
            native.windows_descriptor(Path("C:/owned-inert-canary"))
        assert freed == [123]
    else:
        assert native.windows_descriptor(Path("C:/owned-inert-canary")) == value.value
        assert freed == [ctypes.addressof(value), 123]
    assert loaded == [
        (name, {"use_last_error": True, "winmode": native.SYSTEM32_DLLS})
        for name in ("advapi32", "kernel32")
    ]


@pytest.mark.parametrize(
    "state",
    [
        ".tmp/writable-native",
        "tools/agent-workflow/../escape",
        "tools/agent-workflow/.secrets",
        "tools/agent-workflow//empty",
    ],
)
def test_native_state_outside_root_guard_namespace_refuses(state):
    with pytest.raises(ValueError):
        native.state_relative(state)


@pytest.mark.skipif(
    os.environ.get("AGY_PM_HOST_TESTS") != "1",
    reason="PM host only: real native installation and executable-shadow validation",
)
@pytest.mark.parametrize("field", ["git_command", "powershell_command", "icacls_command"])
def test_host_native_installation_refuses_executable_shadows(tmp_path, monkeypatch, field):
    tools = Path(__file__).resolve().parents[1]
    root = tools.parents[1]
    cfg = json.loads((tools / "agy_profiles.json").read_text("utf8"))["runtime"]["acl"]
    for name in ["git.exe", "powershell.exe", "icacls.exe"]:
        (tmp_path / name).write_bytes(b"owned shadow canary; never execute")
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("PATH", str(tmp_path))
    with pytest.raises(ValueError):
        native.resolve(root, Path(cfg[field]).name, policy=cfg)
    pinned = native.resolve(root, cfg[field], policy=cfg)
    assert pinned != tmp_path / pinned.name and pinned.is_absolute()


# Hard-link rule: one link everywhere, except Windows OS installation files (WinSxS, Git for
# Windows), which carry several. Fixtures use real hard links (os.link) under tmp_path and a
# patched installation root; the security descriptors are real SDDL through descriptor_problem.
windows_only = pytest.mark.skipif(sys.platform != "win32", reason="Windows installation links")
OPEN_POLICY = {"trusted_extra_principals": [], "worker_principals": []}
TRUSTED_SDDL = "O:BAD:PAI(A;;FA;;;SY)(A;;FA;;;BA)(A;;FRFX;;;BU)"
USER_WRITABLE_SDDL = "O:BAD:PAI(A;;FA;;;SY)(A;;FA;;;BA)(A;;0x120116;;;BU)"


@pytest.fixture
def windows_world(tmp_path, monkeypatch):
    """A fake Windows root with a protected System32 and a user-writable Temp."""
    base = tmp_path.resolve()
    root, windows = base / "project", base / "Windows"
    system32, temp, elsewhere = windows / "System32", windows / "Temp", base / "elsewhere"
    for directory in (root, system32, temp, elsewhere):
        directory.mkdir(parents=True)
    taskkill = system32 / "taskkill.exe"
    taskkill.write_bytes(b"owned inert fixture, never executed")
    os.link(taskkill, system32 / "taskkill-winsxs.exe")  # the component-store link: nlink 2
    descriptors = {str(temp): USER_WRITABLE_SDDL}
    monkeypatch.setattr(native, "windows_roots", lambda: (windows,))
    monkeypatch.setattr(native, "windows_host_sid", lambda: "S-1-5-21-1-2-3-1000")
    monkeypatch.setattr(
        native, "windows_descriptor", lambda path: descriptors.get(str(path), TRUSTED_SDDL)
    )
    native._pin.cache_clear()
    yield SimpleNamespace(
        root=root, system32=system32, temp=temp, elsewhere=elsewhere, taskkill=taskkill
    )
    native._pin.cache_clear()


def resolve_fixture(world, path):
    return native.resolve(world.root, str(path), policy=OPEN_POLICY)


@windows_only
@pytest.mark.parametrize("extra_links", [1, 3, 11])
def test_installation_file_with_several_links_is_admitted(windows_world, extra_links):
    """taskkill-shaped (2), Git cmd-shaped (2) and mingw64-shaped (4) links; no ceiling."""
    w = windows_world
    for index in range(extra_links - 1):
        os.link(w.taskkill, w.system32 / f"extra-{index}.exe")
    assert os.stat(w.taskkill).st_nlink == extra_links + 1
    assert resolve_fixture(w, w.taskkill) == w.taskkill


@windows_only
def test_link_count_raised_by_an_outside_link_stays_admitted(windows_world):
    w = windows_world
    assert resolve_fixture(w, w.taskkill) == w.taskkill
    for index in range(20):
        os.link(w.taskkill, w.elsewhere / f"planted-{index}.exe")
    assert os.stat(w.taskkill).st_nlink == 22
    assert resolve_fixture(w, w.taskkill) == w.taskkill


@windows_only
def test_single_link_installation_file_is_still_admitted(windows_world):
    single = windows_world.system32 / "icacls.exe"
    single.write_bytes(b"owned inert fixture")
    assert resolve_fixture(windows_world, single) == single


@windows_only
def test_alias_outside_the_installation_root_is_refused_while_the_original_stays_admitted(
    windows_world,
):
    w = windows_world
    alias = w.elsewhere / "alias.exe"
    os.link(w.taskkill, alias)
    assert os.stat(alias).st_nlink == 3
    with pytest.raises(ValueError, match="outside project"):
        resolve_fixture(w, alias)
    assert resolve_fixture(w, w.taskkill) == w.taskkill


@windows_only
def test_alias_inside_the_project_root_is_refused(windows_world):
    w = windows_world
    alias = w.root / "alias.exe"
    os.link(w.taskkill, alias)
    with pytest.raises(ValueError, match="outside project"):
        resolve_fixture(w, alias)


@windows_only
def test_alias_in_a_user_writable_directory_under_the_root_is_refused_by_the_descriptor(
    windows_world,
):
    """Inside the root and multi-link, so only the real SDDL check can refuse it."""
    w = windows_world
    alias = w.temp / "alias.exe"
    os.link(w.taskkill, alias)
    with pytest.raises(ValueError, match="untrusted writer"):
        resolve_fixture(w, alias)
    assert resolve_fixture(w, w.taskkill) == w.taskkill


@windows_only
def test_multi_link_file_with_an_untrusted_writable_file_descriptor_is_refused(
    windows_world, monkeypatch
):
    w = windows_world
    monkeypatch.setattr(
        native,
        "windows_descriptor",
        lambda path: USER_WRITABLE_SDDL if Path(path) == w.taskkill else TRUSTED_SDDL,
    )
    with pytest.raises(ValueError, match="untrusted writer"):
        resolve_fixture(w, w.taskkill)


@windows_only
def test_multi_link_file_behind_a_junction_is_refused(windows_world):
    import _winapi

    w = windows_world
    junction = w.system32.parent / "junction"
    _winapi.CreateJunction(str(w.system32), str(junction))
    try:
        with pytest.raises(ValueError, match="linked/redirected"):
            resolve_fixture(w, junction / "taskkill.exe")
    finally:
        os.rmdir(junction)


@windows_only
@pytest.mark.parametrize("name", ["wrapper.cmd", "wrapper.bat", "wrapper.ps1"])
def test_multi_link_script_wrapper_is_refused(windows_world, name):
    w = windows_world
    wrapper = w.system32 / name
    os.link(w.taskkill, wrapper)
    with pytest.raises(ValueError, match="script/shell wrappers"):
        resolve_fixture(w, wrapper)


@windows_only
def test_multi_link_identity_change_after_pinning_is_refused(windows_world):
    w = windows_world
    resolve_fixture(w, w.taskkill)
    w.taskkill.write_bytes(b"different owned inert fixture, not executed")
    with pytest.raises(ValueError, match="pinned native authority changed"):
        resolve_fixture(w, w.taskkill)


def test_multi_link_is_refused_off_windows_even_inside_a_root(tmp_path, monkeypatch):
    target = tmp_path / "tool"
    target.write_bytes(b"inert")
    monkeypatch.setattr(native, "windows_roots", lambda: (tmp_path,))
    monkeypatch.setattr(native, "NATIVE_WINDOWS", False)
    assert native._link_count_ok(target, 1)
    assert not native._link_count_ok(target, 2)
    assert not native._link_count_ok(target, 4)


@pytest.fixture(scope="module")
def link_files(tmp_path_factory):
    base = tmp_path_factory.mktemp("link-rule").resolve()
    inside, outside = base / "root", base / "other"
    inside.mkdir()
    outside.mkdir()
    (inside / "tool").write_bytes(b"inert")
    (outside / "tool").write_bytes(b"inert")
    return inside, outside


@given(
    links=st.integers(min_value=-3, max_value=5000),
    platform=st.sampled_from(["win32", "linux", "darwin"]),
    inside=st.booleans(),
)
def test_property_link_count_is_admitted_only_when_one_or_a_windows_installation_file(
    link_files, links, platform, inside
):
    root, other = link_files
    with (
        mock.patch.object(native, "NATIVE_WINDOWS", platform == "win32"),
        mock.patch.object(native, "windows_roots", lambda: (root,)),
    ):
        admitted = native._link_count_ok((root if inside else other) / "tool", links)
    assert admitted == (links == 1 or (links >= 2 and platform == "win32" and inside))


@windows_only
def test_link_count_helper_refuses_the_root_itself_and_a_missing_file(windows_world):
    w = windows_world
    root = w.system32.parent
    assert not native._link_count_ok(root, 2)
    assert not native._link_count_ok(root / "missing.exe", 2)
    assert native._link_count_ok(w.taskkill, 2)


@windows_only
@pytest.mark.skipif(
    os.environ.get("AGY_PM_HOST_TESTS") != "1",
    reason="PM host only: real Windows installation hard links",
)
@pytest.mark.parametrize(
    ("installation", "relative"),
    [
        (0, "System32/taskkill.exe"),
        (0, "System32/WindowsPowerShell/v1.0/powershell.exe"),
        (0, "System32/icacls.exe"),
        (1, "Git/cmd/git.exe"),
        (1, "Git/mingw64/bin/git.exe"),
    ],
)
def test_host_installation_executables_with_several_links_resolve(installation, relative):
    root = Path(__file__).resolve().parents[3]
    path = native.windows_roots()[installation] / relative
    assert native.resolve(root, str(path), policy=OPEN_POLICY) == path.resolve()
