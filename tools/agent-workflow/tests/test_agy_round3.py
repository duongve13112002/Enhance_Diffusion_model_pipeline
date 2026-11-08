"""Decision 614 boundary models, real isolated entrypoints and read-only host ACL evidence."""

from __future__ import annotations

import copy
import json
import os
import shlex
import stat
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest
from hypothesis import given
from hypothesis import strategies as st
from test_cli_worker_agy import agy
from test_cli_worker_agy import agy_world as agy_world
from test_cli_worker_codex import cb, worker_dict
from test_cli_worker_codex import world as world

import native_authority as native

HOST = "S-1-5-21-1-2-3-1000"
WORKER = "S-1-5-21-1-2-3-1001"
CAPABILITY = "S-1-15-3-3557520199-3666692283-3112367039-3524159787-2791857073-3163583606-3692855932"
POLICY = {"trusted_extra_principals": [], "worker_principals": [WORKER, 2001]}


@pytest.fixture
def boundary(tmp_path, monkeypatch):
    # Descriptor/token double only: real owned file bytes, ancestry and identity.
    cli = tmp_path / "Users/ADMIN/AppData/Roaming/npm/vendor/bin/codex.exe"
    cli.parent.mkdir(parents=True)
    cli.write_bytes(b"inert native fixture, never executed")
    monkeypatch.setattr(native.sys, "platform", "win32")
    monkeypatch.setattr(native, "windows_host_sid", lambda: HOST)

    def descriptor(path):
        if path.parent == path:
            return f"O:{native.TRUSTED_INSTALLER}D:(A;;FA;;;SY)(A;;0x4;;;AU)"
        extra = f"(A;ID;FA;;;{CAPABILITY})" if path.name in {"AppData", "Roaming"} else ""
        owner = "SY" if path.name in {"Users", "ADMIN"} else HOST
        return f"O:{owner}D:(A;;FA;;;SY)(A;;FA;;;BA)(A;;FA;;;{HOST}){extra}"

    monkeypatch.setattr(native, "windows_descriptor", descriptor)
    return SimpleNamespace(cli=cli, descriptor=descriptor)


def test_host_install_table_accepts_extra_and_refuses_missing_at_roaming(boundary):
    policy = {**POLICY, "trusted_extra_principals": [CAPABILITY]}
    native.protected_installation(boundary.cli, policy=policy)
    with pytest.raises(ValueError, match="Roaming.*" + CAPABILITY + ".*right"):
        native.protected_installation(boundary.cli, policy=POLICY)


@pytest.mark.parametrize("position", ["file", "directory", "ancestor"])
@pytest.mark.parametrize(
    "mask", [0x10000, 0x40, 0x40000, 0x80000, 0x40000000, 0x10000000, 0x120116]
)
def test_replace_rights_refuse_at_every_position(position, mask):
    problem = native.descriptor_problem(
        f"O:{HOST}D:(A;ID;0x{mask:x};;;{WORKER})", Path("component"), position, {HOST}, {WORKER}
    )
    assert problem and WORKER in problem and "right" in problem and "component" in problem


@pytest.mark.parametrize("position", ["file", "directory"])
@pytest.mark.parametrize("mask", [2, 4, 0x10, 0x100])
def test_file_and_own_directory_write_rights_refuse(position, mask):
    assert native.descriptor_problem(
        f"O:{HOST}D:(A;;0x{mask:x};;;{WORKER})", Path("component"), position, {HOST}, {WORKER}
    )


def test_append_only_higher_ancestor_is_not_a_replace_right():
    assert (
        native.descriptor_problem(
            f"O:{native.TRUSTED_INSTALLER}D:(A;;0x4;;;AU)",
            Path("volume-root"),
            "ancestor",
            {native.TRUSTED_INSTALLER},
            set(),
        )
        is None
    )


@pytest.mark.parametrize("owner", [WORKER, "S-1-5-21-8-8-8-1000"])
def test_unallowlisted_or_worker_owner_refuses(owner):
    assert native.descriptor_problem(
        f"O:{owner}D:(A;;FR;;;WD)", Path("owner-component"), "file", {HOST, WORKER}, {WORKER}
    )


def test_inherit_only_and_deny_are_ignored_but_inherited_allow_is_checked():
    suffix = f"D:(A;OICIIO;FA;;;{WORKER})(D;;FA;;;{WORKER})"
    assert (
        native.descriptor_problem(
            "O:" + HOST + suffix, Path("component"), "directory", {HOST}, {WORKER}
        )
        is None
    )
    assert native.descriptor_problem(
        "O:" + HOST + suffix + f"(A;ID;FW;;;{WORKER})",
        Path("component"),
        "directory",
        {HOST},
        {WORKER},
    )


@pytest.mark.parametrize("sid", [*sorted(native.guard_paths().BROAD_SIDS), WORKER])
def test_broad_and_worker_extra_writers_refuse(sid):
    with pytest.raises(ValueError):
        native.guard_paths().native_principals({**POLICY, "trusted_extra_principals": [sid]})


@pytest.mark.parametrize("field", ["trusted_extra_principals", "worker_principals"])
def test_required_principal_profile_fields_cannot_be_absent(field, agy_world):
    bad = copy.deepcopy(agy_world.cfg)
    del bad["runtime"]["acl"][field]
    with pytest.raises(ValueError):
        agy.validate_runtime(bad["runtime"])
    guard = json.loads((Path(__file__).parents[1] / "guard_config.json").read_text("utf8"))
    del guard[field]
    with pytest.raises(ValueError):
        native.guard_paths().validate(guard)


@pytest.mark.parametrize(
    "value",
    [
        None,
        "S-1-5-21-1",
        ["BA"],
        ["S-1-05-1"],
        ["S-1-5-4294967296"],
        [True],
        ["S-1-5-1", "S-1-5-1"],
    ],
)
def test_invalid_extra_sid_profile_refuses(value):
    with pytest.raises(ValueError):
        native.guard_paths().native_principals({**POLICY, "trusted_extra_principals": value})


@given(
    st.sampled_from(["file", "directory", "ancestor"]), st.sampled_from(list(native.REPLACE_RIGHTS))
)
def test_property_worker_replace_right_is_never_admitted(position, mask):
    assert native.descriptor_problem(
        f"O:{HOST}D:(A;;0x{mask:x};;;{WORKER})",
        Path("component"),
        position,
        {HOST, WORKER},
        {WORKER},
    )


@pytest.mark.parametrize("kind", ["link", "junction", "hardlink"])
def test_each_link_form_refuses_before_descriptor(boundary, monkeypatch, kind):
    original = Path.lstat

    def metadata(path):
        if path == boundary.cli and kind != "hardlink":
            return SimpleNamespace(
                st_mode=stat.S_IFLNK if kind == "link" else stat.S_IFREG,
                st_file_attributes=stat.FILE_ATTRIBUTE_REPARSE_POINT if kind == "junction" else 0,
            )
        return original(path)

    monkeypatch.setattr(Path, "lstat", metadata)
    if kind == "hardlink":
        os.link(boundary.cli, boundary.cli.with_name("same-file.exe"))
    monkeypatch.setattr(
        native, "windows_descriptor", lambda *a: pytest.fail("linked install reached ACL read")
    )
    with pytest.raises(ValueError):
        native.protected_installation(
            boundary.cli, policy={**POLICY, "trusted_extra_principals": [CAPABILITY]}
        )


@pytest.mark.parametrize(
    "owner,mode,position,ok",
    [
        (1000, 0o100755, "file", True),
        (0, 0o40755, "ancestor", True),
        (1000, 0o100775, "file", False),
        (1000, 0o41777, "directory", False),
        (0, 0o41777, "ancestor", True),
        (0, 0o40777, "ancestor", False),
        (2001, 0o100755, "file", False),
        (3000, 0o40755, "ancestor", False),
    ],
)
def test_linux_owner_mode_and_sticky_table(monkeypatch, owner, mode, position, ok):
    monkeypatch.setattr(native.sys, "platform", "linux")
    monkeypatch.setattr(native.os, "getuid", lambda: 1000, raising=False)
    monkeypatch.setattr(Path, "stat", lambda *a, **k: SimpleNamespace(st_uid=owner, st_mode=mode))
    if ok:
        native.protected_file(Path("component"), position=position, allowed=set(), workers={2001})
    else:
        with pytest.raises(ValueError, match=r"component.*right"):
            native.protected_file(
                Path("component"), position=position, allowed=set(), workers={2001}
            )


def test_allowlist_rechecked_after_pin_and_bytes_still_bound(boundary, tmp_path, monkeypatch):
    policy = {**POLICY, "trusted_extra_principals": [CAPABILITY]}
    root = tmp_path / "project"
    root.mkdir()
    identity = native.cli_identity(root, str(boundary.cli), policy=policy)
    with pytest.raises(ValueError, match="Roaming"):
        native.cli_identity(root, str(boundary.cli), identity, policy=POLICY)
    info = boundary.cli.stat()
    boundary.cli.write_bytes(b"x" * info.st_size)
    os.utime(boundary.cli, ns=(info.st_atime_ns, info.st_mtime_ns))
    with pytest.raises(ValueError, match="identity changed"):
        native.cli_identity(root, str(boundary.cli), identity, policy=policy)


def test_configured_worker_uid_overrides_host_ownership(monkeypatch):
    monkeypatch.setattr(native.sys, "platform", "linux")
    monkeypatch.setattr(native.os, "getuid", lambda: 1000, raising=False)
    monkeypatch.setattr(
        Path, "stat", lambda *a, **k: SimpleNamespace(st_uid=1000, st_mode=0o100755)
    )
    native.protected_file(Path("host-file"), position="file", allowed=set(), workers=set())
    with pytest.raises(ValueError, match="principal uid 1000"):
        native.protected_file(Path("host-file"), position="file", allowed=set(), workers={1000})


def commands(value):
    if isinstance(value, dict):
        if isinstance(value.get("command"), str):
            yield value["command"]
        for v in value.values():
            yield from commands(v)
    elif isinstance(value, list):
        for v in value:
            yield from commands(v)


def check_entry(command, root):
    argv = command.split() if os.name == "nt" else shlex.split(command)
    assert "-I" in argv
    result = subprocess.run(
        [*argv, "--help"],
        cwd=root,
        capture_output=True,
        text=True,
        timeout=20,
        env={**os.environ, "PYTHONPATH": "untrusted-path-ignored-by-isolation"},
    )
    assert result.returncode == 0, result.stderr
    assert "usage:" in result.stdout


def test_every_emitted_agy_isolated_hook_reaches_parser(agy_world, monkeypatch):
    w = agy_world
    backend = agy.module("codex_backend")
    monkeypatch.setattr(
        backend,
        "venv_layout",
        lambda *a: (Path(sys.executable).parent.parent, Path(sys.executable)),
    )
    agy.module("agy_hooks").prepare(w.worker)
    table = json.loads((w.cwd / ".agents/hooks.json").read_text("utf8"))
    found = list(commands(table))
    assert found
    for command in found:
        check_entry(command, w.root)


def test_every_emitted_codex_isolated_hook_reaches_parser(world):
    worker = worker_dict(world)
    table = cb.hook_module().declaration(worker["codex"], world.cwd, Path(sys.executable))
    found = list(commands(table))
    assert found
    for command in found:
        check_entry(command, world.root)


@pytest.mark.skipif(sys.platform != "win32", reason="read-only Windows process token API")
def test_current_process_token_sid_readonly_api():
    try:
        sid = native.windows_host_sid()
    except ValueError as exc:
        pytest.skip("sandbox token query unavailable: " + str(exc))
    assert native.guard_paths()._sid(sid, "measured TokenUser") == sid


@pytest.mark.skipif(sys.platform != "win32", reason="real read-only Windows ACL measurement")
def test_real_windows_codex_install_readonly_measurement(tmp_path):
    """Data-only check: never execute a CLI or change an ACL."""
    cli = Path(
        "C:/Users/ADMIN/AppData/Roaming/npm/node_modules/@openai/codex/node_modules/@openai/codex-win32-x64/vendor/x86_64-pc-windows-msvc/bin/codex.exe"
    )
    results = {}
    for label, extra in [("missing_extra", []), ("with_extra", [CAPABILITY])]:
        try:
            native.protected_installation(
                cli, policy={"trusted_extra_principals": extra, "worker_principals": []}
            )
            results[label] = "PASS"
        except (OSError, ValueError) as exc:
            results[label] = "REFUSED: " + str(exc)
            if isinstance(exc, PermissionError) or "security read refused" in str(exc):
                (tmp_path / "readonly-measurement.json").write_text(
                    json.dumps(results, indent=2), encoding="utf8"
                )
                pytest.skip("sandbox cannot read installation ACLs; no retry after denial")
    (tmp_path / "readonly-measurement.json").write_text(
        json.dumps(results, indent=2), encoding="utf8"
    )
    print(json.dumps(results))
    if "security read refused" in " ".join(results.values()) or not cli.is_file():
        pytest.skip("sandbox cannot read native installation ACLs; see readonly measurement")
    assert results["with_extra"] == "PASS", results
    assert "Roaming" in results["missing_extra"] and CAPABILITY in results["missing_extra"], results
