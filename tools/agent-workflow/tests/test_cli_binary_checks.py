"""Decision 647 pre-mortem classes as tracked tests: binary location, links, shims, aliasing, disjointness, version
grammar, stability, homes, stale rows, the Claude gates and the cli_runtime.json blocks. Fake CLIs and labelled process
doubles only: nothing here starts a real Claude, Codex or Antigravity."""

from __future__ import annotations

import ctypes
import json
import os
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from hypothesis import given
from hypothesis import strategies as st
from review_cases import REVIEW_BOUNDARY, REVIEW_MUTATIONS, REVIEW_OVERRIDE
from test_cli_binary import BARE, SHA, BareError, cbin, make_tool, version_runner
from test_cli_worker_codex import (  # noqa: F401  (`world` is a fixture)
    RUNTIME,
    World,
    cw,
    put,
    world,
)

CLAUDE_OUT = "2.1.296 (Claude Code)\n"


def link(path: Path, target: Path) -> None:
    """A symlink, or a junction for a directory on Windows; the test is skipped where the host cannot create one."""
    try:
        os.symlink(target, path, target_is_directory=target.is_dir())
        return
    except (OSError, NotImplementedError):
        pass
    if sys.platform == "win32" and target.is_dir():
        done = subprocess.run(
            ["cmd", "/c", "mklink", "/J", str(path), str(target)], capture_output=True, check=False
        )
        if done.returncode == 0:
            return
    pytest.skip("host cannot create links")


def ident(command: list[str], tmp: Path, runner: Any, **extra: Any) -> dict[str, Any]:
    options: dict[str, Any] = {
        "protected": [tmp / "checkout"],
        "install_dirs": [str(tmp)],
        "search_path": None,
        "env": {},
        "timeout": 7,
        "version_prefix": "tool-cli ",
        "runner": runner,
    }
    options.update(extra)
    return dict(cbin.identify(command, **options))


# ---- 2.1 install_dirs (PATH hijack) -----------------------------------------------------------------------------


def test_resolve_rejects_untrusted_path_order(tmp_path: Path) -> None:
    trusted = make_tool(tmp_path / "trusted")
    rogue = make_tool(tmp_path / "rogue")
    search = os.pathsep.join(
        [str(rogue.parent), str(trusted.parent)]
    )  # the rogue folder comes first
    with pytest.raises(BareError, match="outside install_dirs"):
        ident(
            ["tool"],
            tmp_path,
            version_runner("tool-cli 1.0.0"),
            install_dirs=[str(trusted.parent)],
            search_path=search,
        )
    found = ident(
        ["tool"], tmp_path, version_runner("tool-cli 1.0.0"),
        install_dirs=[str(rogue.parent), str(trusted.parent)], search_path=search,
    )  # fmt: skip
    assert (
        Path(found["path"]).resolve() == rogue.resolve()
    )  # the first PATH hit, now an approved folder


def test_an_absolute_command_outside_install_dirs_is_refused_before_anything_runs(
    tmp_path: Path,
) -> None:
    tool = make_tool(tmp_path / "elsewhere")

    def never(*args: object, **kwargs: object) -> None:
        raise AssertionError("the binary must not run")

    with pytest.raises(BareError, match="outside install_dirs"):
        ident([str(tool)], tmp_path, never, install_dirs=[str(tmp_path / "approved")])
    with pytest.raises(BareError, match="install_dirs is empty"):
        ident([str(tool)], tmp_path, never, install_dirs=[])


# ---- 2.2 shims ------------------------------------------------------------------------------------------------


@pytest.mark.parametrize("suffix", [".cmd", ".bat", ".ps1", ".vbs", ".sh", ".VBS"])
def test_resolve_strictly_refuses_script_shims(tmp_path: Path, suffix: str) -> None:
    shim = make_tool(tmp_path / "bin", "codex" + suffix)
    with pytest.raises(BareError, match="shim"):
        ident([str(shim)], tmp_path, version_runner("tool-cli 1.0.0"))


def test_a_script_with_a_native_looking_name_is_refused_by_its_header(tmp_path: Path) -> None:
    script = tmp_path / "bin" / BARE
    script.parent.mkdir()
    script.write_bytes(b"#!/bin/sh\necho tool-cli 1.0.0\n")
    with pytest.raises(BareError, match="script"):
        ident([str(script)], tmp_path, version_runner("tool-cli 1.0.0"))


# ---- 2.3 links ------------------------------------------------------------------------------------------------


def test_resolve_rejects_symlink_or_reparse_point_components(tmp_path: Path) -> None:
    real = make_tool(tmp_path / "real")
    alias = tmp_path / "alias"
    link(alias, real.parent)
    with pytest.raises(BareError, match="link or reparse point"):
        ident([str(alias / real.name)], tmp_path, version_runner("tool-cli 1.0.0"))
    with pytest.raises(BareError, match="link or reparse point"):
        cbin.refuse_link_components(
            alias / "not-yet-created" / "x"
        )  # a link above a missing tail counts
    assert ident([str(real)], tmp_path, version_runner("tool-cli 1.0.0"))["path"] == str(real)


def test_a_file_symlink_to_the_binary_is_refused(tmp_path: Path) -> None:
    real = make_tool(tmp_path / "real")
    alias = tmp_path / "bin" / BARE
    alias.parent.mkdir()
    try:
        os.symlink(real, alias)
    except (OSError, NotImplementedError):
        pytest.skip("host cannot create file symlinks")
    with pytest.raises(BareError, match="link or reparse point"):
        ident([str(alias)], tmp_path, version_runner("tool-cli 1.0.0"))


# ---- 2.5 write disjointness, both directions -----------------------------------------------------------------


def test_refuse_binary_in_cwd_scratch_or_write_grants(tmp_path: Path) -> None:
    tool = make_tool(tmp_path / "inst" / "bin")
    cbin.refuse_protected_location(
        tool, [tmp_path / "other", tmp_path / "inst" / "binary-lookalike"]
    )
    for area in (
        tmp_path / "inst",  # contains the binary: the worker could replace it
        tmp_path / "inst" / "bin",  # the binary's own folder
        tmp_path
        / "inst"
        / "bin"
        / "sub",  # inside the binary's folder: the worker could add a sibling
        tool,
    ):
        with pytest.raises(BareError, match="overlap"):
            cbin.refuse_protected_location(tool, [tmp_path / "other", area])


# ---- 2.6 aliasing and canonical comparison -------------------------------------------------------------------


@pytest.mark.skipif(sys.platform != "win32", reason="Windows file systems ignore case")
def test_windows_path_aliasing_case_is_one_path(tmp_path: Path) -> None:
    tool = make_tool(tmp_path / "Inst" / "bin")
    assert cbin.inside(str(tool).upper(), str(tmp_path / "inst").lower())
    with pytest.raises(BareError, match="overlap"):
        cbin.refuse_protected_location(Path(str(tool).upper()), [tmp_path / "INST"])


@pytest.mark.skipif(sys.platform != "win32", reason="8.3 short names exist on Windows only")
def test_windows_path_aliasing_short_names(tmp_path: Path) -> None:
    long_dir = tmp_path / "A Long Folder Name"
    tool = make_tool(long_dir)
    buffer = ctypes.create_unicode_buffer(32768)
    ctypes.windll.kernel32.GetShortPathNameW(str(tool), buffer, len(buffer))  # type: ignore[attr-defined]
    if buffer.value.lower() == str(tool).lower():
        pytest.skip("this volume creates no 8.3 short names")
    assert cbin.inside(buffer.value, long_dir)
    with pytest.raises(BareError, match="overlap"):
        cbin.refuse_protected_location(Path(buffer.value), [long_dir])


def test_containment_is_decided_on_normalized_paths_not_spelling(tmp_path: Path) -> None:
    tool = make_tool(tmp_path / "inst")
    assert cbin.inside(str(tmp_path / "inst" / ".." / "inst" / tool.name), tmp_path / "inst")
    assert cbin.inside(str(tool).replace("\\", "/"), str(tmp_path / "inst").replace("/", os.sep))
    assert not cbin.inside(
        tmp_path / "inst-other" / "x", tmp_path / "inst"
    )  # a name prefix is not containment


# ---- 4.2 version grammar, 7.2 timeout ----------------------------------------------------------------------


def test_version_parser_strictness_and_sanitization() -> None:
    assert cbin.parse_version("\x1b[1mtool-cli 1.2.3\x1b[0m\r\n", "tool-cli ") == "1.2.3"
    assert cbin.parse_version("\n  tool-cli 1.2.3  \n\n", "tool-cli ") == "1.2.3"
    for bad in (
        "tool-cli 1.2.3\nupdate available",  # a banner
        "update available\ntool-cli 1.2.3",
        "tool-cli 1.2.3 extra",  # trailing garbage
        "tool-cli 1.2.3-rc1",
        "tool-cli v1.2.3",
        "other 1.2.3",
        "tool-cli 01.2",
        "",
    ):
        with pytest.raises(BareError):
            cbin.parse_version(bad, "tool-cli ")
    assert cbin.parse_version("2.1.296 (Claude Code)", "", ("", " (Claude Code)")) == "2.1.296"
    assert cbin.parse_version("2.1.296", "", ("", " (Claude Code)")) == "2.1.296"
    with pytest.raises(BareError):
        cbin.parse_version("2.1.296 (Other)", "", ("", " (Claude Code)"))


def test_version_call_runs_with_closed_stdin_the_configured_timeout_and_a_given_environment(
    tmp_path: Path,
) -> None:
    tool = make_tool(tmp_path / "inst")
    seen: dict[str, Any] = {}

    def run(argv: list[str], **kwargs: Any) -> Any:
        seen.update(kwargs, argv=argv)
        return SimpleNamespace(stdout="tool-cli 1.0.0", returncode=0)

    ident([str(tool)], tmp_path, run, timeout=3, env={"ONLY": "this"})
    assert (
        seen["stdin"] is subprocess.DEVNULL
        and seen["timeout"] == 3
        and seen["env"] == {"ONLY": "this"}
    )
    assert seen["argv"] == [str(tool), "--version"] and seen["check"] is False


@given(st.text(max_size=24))
def test_parse_version_with_a_suffix_accepts_only_prefix_x_y_z_suffix(text: str) -> None:
    candidate = f"v {text} (X)"
    try:
        version = cbin.parse_version(candidate, "v ", (" (X)",))
    except BareError:
        assert not (text.isascii() and cbin.VERSION_NUMBER.fullmatch(text) is not None)
    else:
        assert version == text and cbin.VERSION_NUMBER.fullmatch(version)


# ---- 5.2 partial file ------------------------------------------------------------------------------------------


def test_a_file_that_changes_while_it_is_hashed_is_refused_as_unstable(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    tool = make_tool(tmp_path)
    real = cbin.sha256_file

    def growing(path: Path) -> str:
        digest = real(path)
        path.write_bytes(path.read_bytes() + b"more")  # an update writing while we read
        return str(digest)

    monkeypatch.setattr(cbin, "sha256_file", growing)
    with pytest.raises(BareError, match="unstable"):
        cbin.stable_sha256(tool)


def test_a_binary_rewritten_during_its_version_call_is_refused(tmp_path: Path) -> None:
    tool = make_tool(tmp_path / "inst")

    def run(argv: list[str], **kwargs: Any) -> Any:
        tool.write_bytes(b"a different, longer binary")
        return SimpleNamespace(stdout="tool-cli 1.0.0", returncode=0)

    with pytest.raises(BareError, match="unstable"):
        ident([str(tool)], tmp_path, run)


def test_verify_recorded_refuses_any_change_since_identification(tmp_path: Path) -> None:
    tool = make_tool(tmp_path / "inst")
    record = ident([str(tool)], tmp_path, version_runner("tool-cli 1.0.0"))
    cbin.verify_recorded(record)
    tool.write_bytes(b"swapped")
    with pytest.raises(BareError, match="changed since it was identified"):
        cbin.verify_recorded(record)


# ---- 7.3 unreadable binary -------------------------------------------------------------------------------------


def test_unreadable_binary_fails_cleanly_and_no_worker_row_is_written(
    world: World,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def denied(path: Path) -> str:
        raise BareError(f"cannot hash {path}: PermissionError")

    monkeypatch.setattr(cbin, "sha256_file", denied)
    with pytest.raises(SystemExit, match="cannot hash"):
        world.start()
    assert not cw.REGISTRY.exists() and not world.calls()


# ---- 3.2 home divergence, 3.1 ambient home -----------------------------------------------------------------


def test_home_divergence_between_launcher_and_child_is_refused(tmp_path: Path) -> None:
    key = cbin.home_variable()
    cbin.refuse_home_divergence({key: str(tmp_path / "me")}, tmp_path / "me")
    with pytest.raises(BareError, match="differs"):
        cbin.refuse_home_divergence({key: str(tmp_path / "someone-else")}, tmp_path / "me")
    with pytest.raises(BareError, match=f"no {key}"):
        cbin.refuse_home_divergence({}, tmp_path / "me")
    with pytest.raises(BareError, match=f"no {key}"):
        cbin.refuse_home_divergence({key: "  "}, tmp_path / "me")


def claude_cli(tmp: Path, **over: Any) -> dict[str, Any]:
    cli: dict[str, Any] = {
        "command": "claude",
        "install_dirs": [str(tmp / "installed")],
        "version": "installed",
        "home": str(tmp / "claude-home"),
        "binary_change": "reverify",
        "check_timeout_seconds": 5,
        "owned_exit_settle_milliseconds": 1000,
    }
    cli.update(over)
    return cli


def test_claude_home_default_strips_an_ambient_config_dir_and_a_path_exports_it(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(tmp_path / "ambient"))
    default = cw.claude_env(claude_cli(tmp_path, home="default"), "5m", None)
    assert not [k for k in default if k.upper() == "CLAUDE_CONFIG_DIR"]
    exported = cw.claude_env(claude_cli(tmp_path), "5m", None)
    assert exported["CLAUDE_CONFIG_DIR"] == str(tmp_path / "claude-home")
    assert not any(k.startswith("ANTHROPIC") for k in exported)


def test_claude_default_home_refuses_a_child_profile_that_differs(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(Path, "home", classmethod(lambda cls: tmp_path / "other-profile"))
    with pytest.raises(SystemExit, match="Claude home refused"):
        cw.claude_env(claude_cli(tmp_path, home="default"), "5m", None)
    cw.claude_env(
        claude_cli(tmp_path), "5m", None
    )  # an explicit home has no derived profile to compare


def test_claude_home_path_with_a_link_component_is_refused(tmp_path: Path) -> None:
    real = tmp_path / "real-home"
    real.mkdir()
    alias = tmp_path / "alias"
    link(alias, real)
    with pytest.raises(SystemExit, match="link or reparse point"):
        cw.claude_env(claude_cli(tmp_path, home=str(alias / "claude")), "5m", None)


# ---- 3.3 whole-home deny (Codex) ---------------------------------------------------------------------------


def test_a_codex_home_that_holds_a_path_the_tools_need_is_refused(world: World) -> None:  # noqa: F811
    # The root itself fails the r3-batch containment first (no relative part); the others hold a needed path.
    expected = {
        world.root: "codex_home must name a project-local state directory",
        world.cwd: "holds the",
        world.root / ".tmp": "holds the",
    }
    for holder, message in expected.items():
        holder.mkdir(parents=True, exist_ok=True)
        world.write_config(put([*RUNTIME, "codex_home"], str(holder)))
        with pytest.raises(SystemExit, match=message):
            world.start()
    assert not cw.REGISTRY.exists() and not world.calls()


def test_a_codex_home_inside_the_project_is_allowed_and_denied_as_a_whole(world: World) -> None:  # noqa: F811
    inner = world.root / ".codex-home"
    world.write_config(put([*RUNTIME, "codex_home"], str(inner)))
    assert world.start() == 0
    call = world.execs()[0]
    table = next(a for a in call["argv"] if a.startswith("permissions.project-worker.filesystem="))
    assert cw.sibling("codex_backend").toml_string(str(inner)) + '="deny"' in table


def test_a_codex_home_with_a_link_component_is_refused(world: World, tmp_path: Path) -> None:  # noqa: F811
    real = tmp_path / "real-home"
    real.mkdir()
    alias = tmp_path / "alias"
    link(alias, real)
    world.write_config(put([*RUNTIME, "codex_home"], str(alias / "codex")))
    with pytest.raises(SystemExit, match="link or reparse point"):
        world.start()
    assert not cw.REGISTRY.exists()


# ---- install_dirs of the Codex profile: override and refusal ----------------------------------------------


def test_codex_install_dirs_override_accepts_several_folders_and_stores_them_expanded(
    world: World,  # noqa: F811
) -> None:
    folder = str(Path(sys.executable).parent)
    world.write_config(put([*RUNTIME, "install_dirs"], [str(world.tmp / "first"), folder, "~/x"]))
    assert world.start() == 0
    stored = world.entry()["codex"]["install_dirs"]
    assert stored[:2] == [str(world.tmp / "first"), folder] and "~" not in stored[2]


@pytest.mark.parametrize(
    "bad",
    [None, [], "~/bin", ["relative/dir"], ["/a/../b"], ["C:/a/../b"], ["<install dir>"], [""], [1],
     ["~/a", "~/a"]],
)  # fmt: skip
def test_codex_install_dirs_profile_refusal(world: World, bad: object) -> None:  # noqa: F811
    world.write_config(put([*RUNTIME, "install_dirs"], bad))
    with pytest.raises(SystemExit):
        cw.sibling("codex_backend").load_codex_config(world.config)


def test_a_codex_outside_install_dirs_is_refused_with_no_worker_row(world: World) -> None:  # noqa: F811
    world.write_config(put([*RUNTIME, "install_dirs"], [str(world.tmp / "approved")]))
    with pytest.raises(SystemExit, match="outside install_dirs"):
        world.start()
    assert not cw.REGISTRY.exists() and not world.calls()


# ---- 5.3 stale rows --------------------------------------------------------------------------------------------


def claude_row(tmp: Path, **over: Any) -> dict[str, Any]:
    row: dict[str, Any] = {
        "cli": claude_cli(tmp),
        "binary": {"path": str(tmp / "installed" / BARE), "version": "2.1.296", "sha256": SHA},
        "session_id": "sid",
        "status": "idle",
        "cwd": str(tmp / "cwd"),
    }
    row.update(over)
    return row


def test_a_current_claude_row_has_no_problem(tmp_path: Path) -> None:
    row = claude_row(tmp_path)
    row["binary"]["path"] = str(Path(sys.executable).resolve())
    assert cw.stored_claude_problem(row) is None


@pytest.mark.parametrize(
    "mutate",
    [
        lambda r: r.pop("cli"),
        lambda r: r.pop("binary"),
        lambda r: r.update(binary=None),
        lambda r: r["cli"].pop("install_dirs"),
        lambda r: r["cli"].update(extra=1),
        lambda r: r["cli"].update(binary_change="record"),
        lambda r: r["cli"].update(version="latest"),
        lambda r: r["cli"].update(home=""),
        lambda r: r["cli"].update(check_timeout_seconds=0),
        lambda r: r["cli"].update(check_timeout_seconds=True),
        lambda r: r["cli"].pop("owned_exit_settle_milliseconds"),
        lambda r: r["cli"].update(owned_exit_settle_milliseconds=0),
        lambda r: r["cli"].update(command=["claude"]),
        lambda r: r["binary"].pop("sha256"),
        lambda r: r["binary"].update(sha256="ABC"),
        lambda r: r["binary"].update(path="relative/claude"),
    ],
)
def test_a_stale_or_damaged_claude_row_is_refused_on_send(tmp_path: Path, mutate: Any) -> None:
    row = claude_row(tmp_path)
    mutate(row)
    assert cw.stored_claude_problem(row) is not None
    with pytest.raises(SystemExit, match="retire and restart"):
        cw.claude_send_gate("w", row)


# ---- Claude gates -----------------------------------------------------------------------------------------------


@pytest.fixture
def claude_world(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> SimpleNamespace:
    root = tmp_path / "root"
    (root / "cwd").mkdir(parents=True)
    state = tmp_path / "state"
    monkeypatch.setattr(cw, "ROOT", root)
    monkeypatch.setattr(cw, "JOBS", tmp_path / "jobs")
    monkeypatch.setattr(cw, "REGISTRY", state / "cli-workers.json")
    monkeypatch.setattr(cw, "LOCK", state / "cli-workers.lock")
    monkeypatch.setattr(cw, "LEDGER", state / "ledger.jsonl")
    tool = make_tool(tmp_path / "installed", "claude.exe" if sys.platform == "win32" else "claude")
    return SimpleNamespace(tmp=tmp_path, root=root, cwd=root / "cwd", tool=tool)


REAL_IDENTIFY = cw.claude_identify


def identify_claude(
    w: SimpleNamespace, cli: dict[str, Any], text: str = CLAUDE_OUT
) -> dict[str, str]:
    found: dict[str, str] = REAL_IDENTIFY(
        cli, w.cwd, runner=version_runner(text), search_path=str(w.tool.parent)
    )
    return found


def cli7(w: SimpleNamespace, **over: Any) -> dict[str, Any]:
    return claude_cli(w.tmp, check_timeout_seconds=7, **over)


def test_claude_identify_records_path_version_and_hash_and_installed_accepts_any_version(
    claude_world: SimpleNamespace,
) -> None:
    found = identify_claude(claude_world, cli7(claude_world), "9.9.9 (Claude Code)\n")
    assert (
        Path(found["path"]) == claude_world.tool
    )  # `which` may change the case of the suffix on Windows
    assert (found["version"], found["sha256"]) == ("9.9.9", cbin.sha256_file(claude_world.tool))


def test_claude_exact_version_pin_is_an_override_and_a_different_version_is_refused(
    claude_world: SimpleNamespace,
) -> None:
    assert (
        identify_claude(claude_world, cli7(claude_world, version="2.1.296"))["version"] == "2.1.296"
    )
    with pytest.raises(SystemExit, match=r"pins 2\.1\.0 but the installed claude is 2\.1\.296"):
        identify_claude(claude_world, cli7(claude_world, version="2.1.0"))


def test_claude_identify_refuses_a_binary_outside_install_dirs_in_the_checkout_and_a_missing_one(
    claude_world: SimpleNamespace,
) -> None:
    with pytest.raises(SystemExit, match="outside install_dirs"):
        identify_claude(
            claude_world, cli7(claude_world, install_dirs=[str(claude_world.tmp / "approved")])
        )
    inside = make_tool(
        claude_world.cwd / "bin"
    )  # in the worker's checkout: it could replace the program
    with pytest.raises(SystemExit, match="overlap"):
        cw.claude_identify(
            cli7(claude_world, command=str(inside), install_dirs=[str(claude_world.cwd)]),
            claude_world.cwd, runner=version_runner(CLAUDE_OUT),
        )  # fmt: skip
    with pytest.raises(SystemExit, match="not found"):
        cw.claude_identify(
            cli7(claude_world, command=str(claude_world.tmp / "installed" / "nope.exe")),
            claude_world.cwd, runner=version_runner(CLAUDE_OUT),
        )  # fmt: skip


def test_build_command_runs_the_recorded_executable_never_a_bare_name(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(cw, "venv_python", lambda: sys.executable)
    worker = {"model": "haiku", "effort": "low", "session_id": "s", "hooks": {}}
    with pytest.raises(SystemExit, match="no recorded claude binary"):
        cw.build_command(worker, "m", resume=False)
    path = str(Path("/somewhere/installed/claude"))
    cmd = cw.build_command(
        {**worker, "binary": {"path": path, "version": "1.0.0", "sha256": SHA}}, "m", False
    )
    assert cmd[0] == path and "claude" not in cmd[1:3]


def start_row(w: SimpleNamespace, cli: dict[str, Any]) -> dict[str, Any]:
    row = claude_row(w.tmp, cli=cli, cwd=str(w.cwd), binary=identify_claude(w, cli))
    cw.save({"w": row})
    return row


def test_send_gate_unchanged_binary_passes_without_touching_the_registry(
    claude_world: SimpleNamespace, monkeypatch: pytest.MonkeyPatch
) -> None:
    row = start_row(claude_world, cli7(claude_world))
    before = cw.REGISTRY.read_bytes()
    monkeypatch.setattr(cw, "claude_identify", lambda cli, cwd: identify_claude(claude_world, cli))
    cw.claude_send_gate("w", row)
    assert cw.REGISTRY.read_bytes() == before


def test_a_changed_claude_binary_is_refused_under_refuse(
    claude_world: SimpleNamespace, monkeypatch: pytest.MonkeyPatch
) -> None:
    row = start_row(claude_world, cli7(claude_world, binary_change="refuse"))
    claude_world.tool.write_bytes(b"updated in place")
    monkeypatch.setattr(
        cw,
        "claude_identify",
        lambda cli, cwd, **kw: identify_claude(claude_world, cli, "2.2.0 (Claude Code)"),
    )
    before = cw.REGISTRY.read_bytes()
    with pytest.raises(SystemExit, match=r"changed since it started.*binary_change=refuse"):
        cw.claude_send_gate("w", row)
    assert cw.REGISTRY.read_bytes() == before


def test_a_replaced_claude_binary_never_runs_under_refuse_not_even_for_its_version(
    claude_world: SimpleNamespace, monkeypatch: pytest.MonkeyPatch
) -> None:
    # F3 (647 fix round 1): the hash is bound to the stored identity before `--version` runs.
    row = start_row(claude_world, cli7(claude_world, binary_change="refuse"))
    claude_world.tool.write_bytes(b"updated in place")

    def never(*args: object, **kwargs: object) -> None:
        raise AssertionError("a replaced binary must not run")

    monkeypatch.setattr(
        cw,
        "claude_identify",
        lambda cli, cwd, **kw: REAL_IDENTIFY(
            cli, cwd, runner=never, search_path=str(claude_world.tool.parent), **kw
        ),
    )
    before = cw.REGISTRY.read_bytes()
    with pytest.raises(
        SystemExit, match=r"differs from the recorded binary.*not run.*binary_change=refuse"
    ):
        cw.claude_send_gate("w", row)
    assert cw.REGISTRY.read_bytes() == before


def test_claude_version_read_runs_in_the_project_root_never_the_ambient_directory(
    claude_world: SimpleNamespace,
) -> None:
    seen: dict[str, Any] = {}

    def run(argv: list[str], **kwargs: Any) -> SimpleNamespace:
        seen.update(kwargs)
        return SimpleNamespace(stdout=CLAUDE_OUT, returncode=0)

    REAL_IDENTIFY(
        cli7(claude_world), claude_world.cwd, runner=run, search_path=str(claude_world.tool.parent)
    )
    assert Path(seen["cwd"]) == cw.ROOT


def test_a_changed_claude_binary_is_reverified_and_recorded_under_reverify(
    claude_world: SimpleNamespace, monkeypatch: pytest.MonkeyPatch
) -> None:
    row = start_row(claude_world, cli7(claude_world))
    claude_world.tool.write_bytes(b"updated in place")
    monkeypatch.setattr(
        cw,
        "claude_identify",
        lambda cli, cwd: identify_claude(claude_world, cli, "2.2.0 (Claude Code)"),
    )
    cw.claude_send_gate("w", row)
    stored = cw.load()["w"]["binary"]
    assert stored["version"] == "2.2.0" and stored["sha256"] == cbin.sha256_file(claude_world.tool)
    assert row["binary"] == stored


def test_reverify_runs_every_check_on_the_new_binary_so_a_swapped_in_script_is_refused(
    claude_world: SimpleNamespace,
) -> None:
    row = start_row(claude_world, cli7(claude_world))
    claude_world.tool.write_bytes(
        b"#!/bin/sh\necho 2.2.0\n"
    )  # the update replaced the program with a script
    before = cw.REGISTRY.read_bytes()
    with pytest.raises(SystemExit, match="script"):
        cw.claude_identify(
            row["cli"],
            claude_world.cwd,
            runner=version_runner(CLAUDE_OUT),
            search_path=str(claude_world.tool.parent),
        )
    assert cw.REGISTRY.read_bytes() == before


def test_run_turn_refuses_a_binary_changed_after_the_gate_and_never_leaves_the_worker_busy(
    claude_world: SimpleNamespace, monkeypatch: pytest.MonkeyPatch
) -> None:
    row = start_row(claude_world, cli7(claude_world))
    # r3-batch 6e74b8bf: a stored row names its backend.
    row.update(status="busy", model="haiku", effort="low", hooks={}, turns=0, backend="claude")
    cw.save({"w": row})
    claude_world.tool.write_bytes(b"swapped between the send gate and the launch")
    # Labelled doubles: the hook settings need the real project interpreter, and no process may start.
    monkeypatch.setattr(cw, "build_command", lambda *a, **k: ["never-run"])

    def never_launch(*args: object, **kwargs: object) -> int:
        raise AssertionError("the changed binary must not be launched")

    monkeypatch.setattr(cw, "launch_turn", never_launch)
    with pytest.raises(SystemExit, match="refused at launch"):
        cw.run_turn("w", row, "hi", False, 5, log_number=1)
    assert cw.load()["w"]["status"] == "error refused"


def test_claude_start_records_cli_and_binary_in_the_row_and_the_ledger(
    claude_world: SimpleNamespace, monkeypatch: pytest.MonkeyPatch
) -> None:
    runtime = claude_world.tmp / "cli_runtime.json"
    runtime.write_text(json.dumps(runtime_doc(claude_world.tmp)), encoding="utf-8")
    monkeypatch.setattr(cw, "CLI_RUNTIME", runtime)
    monkeypatch.setattr(cw, "claude_identify", lambda cli, cwd: identify_claude(claude_world, cli))
    cli, binary = cw.claude_start_gate(SimpleNamespace(cwd=str(claude_world.cwd)))
    assert (
        cli["install_dirs"] == [str(claude_world.tmp / "installed")]
        and binary["version"] == "2.1.296"
    )
    monkeypatch.setattr(cw, "venv_python", lambda: "python")
    args = SimpleNamespace(
        model="haiku", effort="low", cache_ttl="5m", profile=None, mcp="default", advisor="off",
        process_guard="off", ctx_nudge="off", loop_warning=0, tool_guard="off", git_guard="readonly",
        autocompact_window="off", timeout_minutes=300,  # r3-batch cf88a5cd: claude_entry validates it
    )  # fmt: skip
    entry = cw.claude_entry(args, claude_world.cwd, None, cli, binary)
    assert entry["cli"] == cli and entry["binary"] == binary
    worker = {**entry, "backend": "claude", "label": "T", "_usage": {"cache_warn_ratio": 0.5}}
    cw.record_ledger(worker, "w", 1, 1.0, "ok", None, None, None, "turn")
    rows = [json.loads(x) for x in cw.LEDGER.read_text(encoding="utf-8").splitlines()]
    assert rows[-1]["binary"] == binary


# ---- cli_runtime.json blocks: committed, override, refusal ---------------------------------------------------


def review_profile() -> dict[str, Any]:
    """A valid antigravity.review object (test values; the committed profile is checked separately)."""
    return {
        "model": "model-x", "timeout_minutes": 3, "deadline_seconds": 90, "hook_timeout_seconds": 5,
        "max_snapshot_files": 10, "max_snapshot_bytes": 1000, "agent_config_names": [".agents", ".other"],
        "builds": [{"sha256": "a" * 64, "matcher": "*", "status": "unprobed"}],
    }  # fmt: skip


def runtime_doc(
    tmp: Path, claude: dict[str, Any] | None = None, agy: dict[str, Any] | None = None
) -> dict[str, Any]:
    return {
        "claude": {
            "command": "claude", "install_dirs": [str(tmp / "installed")], "version": "installed",
            "home": "default", "binary_change": "reverify", "check_timeout_seconds": 7, "owned_exit_settle_milliseconds": 1000, **(claude or {}),
        },
        "antigravity": {
            "command": "agy", "install_dirs": [str(tmp / "agy")], "account": "agy-runner",
            "version": "installed", "home": "default", "binary_change": "reverify", "review": review_profile(),
            **(agy or {}),
        },
    }  # fmt: skip


def load_block(tmp: Path, name: str, doc: dict[str, Any]) -> dict[str, Any]:
    path = tmp / "cli_runtime.json"
    path.write_text(json.dumps(doc), encoding="utf-8")
    return dict(cbin.load_runtime(path, name))


def test_the_committed_cli_runtime_loads_both_blocks_with_todays_values() -> None:
    committed = Path(cw.__file__).with_name("cli_runtime.json")
    claude = cbin.load_runtime(committed, "claude")
    agy = cbin.load_runtime(committed, "antigravity")
    assert (claude["home"], claude["binary_change"], claude["version"]) == (
        "default",
        "reverify",
        "installed",
    )
    assert (agy["account"], agy["home"], agy["binary_change"]) == (
        "agy-runner",
        "default",
        "reverify",
    )
    assert claude["install_dirs"] and agy["install_dirs"]


def test_claude_block_override_values_are_accepted_and_returned(tmp_path: Path) -> None:
    over = {
        "command": str(tmp_path / "bin" / "claude"), "install_dirs": [str(tmp_path / "bin"), "~/x"],
        "version": "2.1.296", "home": "~/custom-claude", "binary_change": "refuse", "check_timeout_seconds": 3, "owned_exit_settle_milliseconds": 250,
    }  # fmt: skip
    got = load_block(tmp_path, "claude", runtime_doc(tmp_path, claude=over))
    assert got == over


def test_antigravity_block_override_values_are_accepted(tmp_path: Path) -> None:
    over = {
        "command": "C:/Tools/agy/agy.exe", "install_dirs": ["C:/Tools/agy"], "account": "other.runner-2",
        "version": "1.4.0", "binary_change": "refuse",
    }  # fmt: skip
    got = load_block(tmp_path, "antigravity", runtime_doc(tmp_path, agy=over))
    assert (
        got["account"] == "other.runner-2"
        and got["version"] == "1.4.0"
        and got["home"] == "default"
    )


COMMON_BAD = [
    ("command", None), ("command", ""), ("command", ["claude"]), ("command", "<path to claude>"),
    ("command", "-claude"), ("command", "claude.cmd"), ("command", "claude.ps1"),
    ("install_dirs", None), ("install_dirs", []), ("install_dirs", "~/bin"), ("install_dirs", ["rel/dir"]),
    ("install_dirs", ["/a/../b"]), ("install_dirs", ["<dir>"]), ("install_dirs", ["~/a", "~/a"]),
    ("version", None), ("version", "latest"), ("version", "1.2"), ("version", "1.2.3-beta"),
    ("binary_change", None), ("binary_change", "record"), ("binary_change", "ignore"),
]  # fmt: skip


@pytest.mark.parametrize(("key", "bad"), [*COMMON_BAD, ("home", None), ("home", ""), ("home", "<home>"),
    ("check_timeout_seconds", None), ("check_timeout_seconds", 0), ("check_timeout_seconds", "5"),
    ("check_timeout_seconds", True), ("owned_exit_settle_milliseconds", None), ("owned_exit_settle_milliseconds", 0), ("owned_exit_settle_milliseconds", -1),
    ("owned_exit_settle_milliseconds", "1000"), ("owned_exit_settle_milliseconds", True), ("owned_exit_settle_milliseconds", 1.5)])  # fmt: skip
def test_claude_block_refusal(tmp_path: Path, key: str, bad: object) -> None:
    with pytest.raises(BareError):
        load_block(tmp_path, "claude", runtime_doc(tmp_path, claude={key: bad}))


def test_claude_block_refuses_a_missing_owned_exit_settle(tmp_path: Path) -> None:
    doc = runtime_doc(tmp_path)
    del doc["claude"]["owned_exit_settle_milliseconds"]
    with pytest.raises(BareError):
        load_block(tmp_path, "claude", doc)


@pytest.mark.parametrize(("key", "bad"), [*COMMON_BAD, ("home", None), ("home", "~/.agy"), ("home", "C:/agy-home"),
    ("account", None), ("account", ""), ("account", "<account>"), ("account", "a b"), ("account", "-x")])  # fmt: skip
def test_antigravity_block_refusal_including_an_explicit_home(
    tmp_path: Path, key: str, bad: object
) -> None:
    with pytest.raises(BareError):
        load_block(tmp_path, "antigravity", runtime_doc(tmp_path, agy={key: bad}))


@pytest.mark.parametrize("label", sorted(REVIEW_MUTATIONS))
def test_the_python_review_loader_refuses_every_invalid_review_field(
    tmp_path: Path, label: str
) -> None:
    """B5: the Python copy of the Windows parity refusals, so Ubuntu CI runs them (shared data: review_cases.py)."""
    key, value = REVIEW_MUTATIONS[label]
    doc = runtime_doc(tmp_path)
    doc["antigravity"]["review"][key] = value
    with pytest.raises(BareError):
        load_block(tmp_path, "antigravity", doc)


@pytest.mark.parametrize("key", list(review_profile()))
def test_the_python_review_loader_refuses_a_missing_review_field(tmp_path: Path, key: str) -> None:
    doc = runtime_doc(tmp_path)
    del doc["antigravity"]["review"][key]
    with pytest.raises(BareError, match=f"missing field '{key}'"):
        load_block(tmp_path, "antigravity", doc)


@pytest.mark.parametrize("bad", [None, "x", [], 5])
def test_the_python_review_loader_refuses_a_non_object_and_an_unknown_key(
    tmp_path: Path, bad: object
) -> None:
    with pytest.raises(BareError, match="expected an object"):
        load_block(tmp_path, "antigravity", runtime_doc(tmp_path, agy={"review": bad}))
    doc = runtime_doc(tmp_path)
    doc["antigravity"]["review"]["extra"] = 1
    with pytest.raises(BareError, match="unknown key"):
        load_block(tmp_path, "antigravity", doc)


@pytest.mark.parametrize(
    "profile", [REVIEW_OVERRIDE, REVIEW_BOUNDARY], ids=["override", "boundary"]
)
def test_the_python_review_loader_returns_a_non_default_profile_unchanged(
    tmp_path: Path, profile: dict[str, Any]
) -> None:
    got = load_block(tmp_path, "antigravity", runtime_doc(tmp_path, agy={"review": profile}))
    assert got["review"] == profile


@pytest.mark.parametrize(
    ("key", "limit"),
    [("timeout_minutes", 2147483647), ("deadline_seconds", 2147483), ("hook_timeout_seconds", 2147483647),
     ("max_snapshot_files", 9223372036854775807), ("max_snapshot_bytes", 9223372036854775807)],
)  # fmt: skip
def test_the_python_review_loader_names_the_field_above_its_integer_ceiling(
    tmp_path: Path, key: str, limit: int
) -> None:
    """B3: a value the launcher could not cast is a refusal that names the field, never an InvalidCast at launch."""
    doc = runtime_doc(tmp_path)
    doc["antigravity"]["review"][key] = limit + 1
    with pytest.raises(BareError, match=f"field '{key}': above the supported maximum {limit}"):
        load_block(tmp_path, "antigravity", doc)
    doc["antigravity"]["review"][key] = limit
    assert load_block(tmp_path, "antigravity", doc)["review"][key] == limit


@pytest.mark.parametrize("name", ["claude", "antigravity"])
def test_a_missing_or_unknown_key_in_a_block_is_refused(tmp_path: Path, name: str) -> None:
    for key in list(runtime_doc(tmp_path)[name]):
        doc = runtime_doc(tmp_path)
        del doc[name][key]
        with pytest.raises(BareError, match="missing field"):
            load_block(tmp_path, name, doc)
    doc = runtime_doc(tmp_path)
    doc[name]["extra"] = 1
    with pytest.raises(BareError, match="unknown key"):
        load_block(tmp_path, name, doc)


def test_the_file_must_hold_exactly_the_known_blocks_and_be_json(tmp_path: Path) -> None:
    doc = runtime_doc(tmp_path)
    doc["gemini"] = {}
    with pytest.raises(BareError, match="exactly the blocks"):
        load_block(tmp_path, "claude", doc)
    del doc["gemini"], doc["antigravity"]
    with pytest.raises(BareError, match="exactly the blocks"):
        load_block(tmp_path, "claude", doc)
    (tmp_path / "cli_runtime.json").write_text("{broken", encoding="utf-8")
    with pytest.raises(BareError, match="unreadable"):
        cbin.load_runtime(tmp_path / "cli_runtime.json", "claude")


@given(st.lists(st.text(max_size=12), max_size=3))
def test_validate_install_dirs_accepts_only_absolute_unique_dirs_without_parent_segments(
    values: list[str],
) -> None:
    try:
        out = cbin.validate_install_dirs("t", values)
    except BareError:
        return
    assert out == values and len(set(out)) == len(out) and out
    for item in out:
        assert ".." not in item.replace("\\", "/").split("/") and not item.startswith("<")
