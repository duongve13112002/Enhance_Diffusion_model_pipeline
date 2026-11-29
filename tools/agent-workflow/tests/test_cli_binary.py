"""cli_binary.py (decisions 614, 647): binary identity, location/shim refusals and the hook-probe record.

Process doubles are labelled; nothing here runs a real CLI.
"""

from __future__ import annotations

import hashlib
import json
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from hypothesis import given
from hypothesis import strategies as st
from test_cli_worker_codex import cw

cbin = cw.sibling("cli_binary")
BareError = cbin.BinaryError
SHA = "d" * 64
BARE = "tool.exe" if sys.platform == "win32" else "tool"


def make_tool(folder: Path, name: str = BARE) -> Path:
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / name
    path.write_bytes(b"tool-bytes")
    path.chmod(0o755)
    return path


def version_runner(text: str, code: int = 0) -> Any:
    def run(argv: list[str], **kwargs: Any) -> SimpleNamespace:
        assert argv[-1] == "--version" and kwargs["timeout"] == 7 and kwargs["check"] is False
        return SimpleNamespace(stdout=text, returncode=code)

    return run


def identify(command: list[str], tmp: Path, runner: Any, **extra: Any) -> dict[str, Any]:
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


def test_sha256_matches_hashlib_and_an_unreadable_file_is_an_error(tmp_path: Path) -> None:
    tool = make_tool(tmp_path)
    assert cbin.sha256_file(tool) == hashlib.sha256(b"tool-bytes").hexdigest()
    with pytest.raises(BareError, match="cannot hash"):
        cbin.sha256_file(tmp_path / "missing")


def test_an_absolute_path_is_used_as_given_and_extra_words_are_kept(tmp_path: Path) -> None:
    tool = make_tool(tmp_path)
    assert cbin.resolve_command([str(tool), "-B", "x.py"], None) == [str(tool), "-B", "x.py"]


@pytest.mark.parametrize("command", [[], [""]])
def test_an_empty_command_is_refused(command: list[str]) -> None:
    with pytest.raises(BareError, match="empty"):
        cbin.resolve_command(command, None)


def test_a_missing_absolute_path_and_a_relative_path_are_refused_without_a_search(
    tmp_path: Path,
) -> None:
    with pytest.raises(BareError, match="not found"):
        cbin.resolve_command([str(tmp_path / "nope.exe")], str(tmp_path))
    with pytest.raises(BareError, match="absolute path or a bare"):
        cbin.resolve_command(["sub/tool"], str(tmp_path))


def test_a_bare_name_is_searched_on_the_given_path_only(tmp_path: Path) -> None:
    tool = make_tool(tmp_path / "bin")
    found = cbin.resolve_command(["tool"], str(tmp_path / "bin"))
    assert Path(found[0]).resolve() == tool.resolve()
    with pytest.raises(BareError, match="not found on PATH"):
        cbin.resolve_command(["tool"], str(tmp_path / "other"))  # no fallback to another location


@pytest.mark.parametrize("suffix", [".cmd", ".bat", ".ps1", ".CMD"])
def test_a_shim_is_refused_even_when_named_by_absolute_path(tmp_path: Path, suffix: str) -> None:
    shim = make_tool(tmp_path, "codex" + suffix)
    with pytest.raises(BareError, match="shim"):
        cbin.resolve_command([str(shim)], None)


def test_a_binary_inside_a_writable_area_is_refused(tmp_path: Path) -> None:
    inside = make_tool(tmp_path / "checkout" / "bin")
    elsewhere = make_tool(tmp_path / "installed")
    cbin.refuse_protected_location(elsewhere, [tmp_path / "checkout"])
    with pytest.raises(BareError, match="worker can write"):
        cbin.refuse_protected_location(inside, [tmp_path / "other", tmp_path / "checkout"])
    with pytest.raises(BareError, match="worker can write"):
        cbin.refuse_protected_location(inside, [tmp_path / "checkout" / "bin"])


def test_identify_returns_command_path_version_and_hash(tmp_path: Path) -> None:
    tool = make_tool(tmp_path / "installed")
    found = identify([str(tool)], tmp_path, version_runner("tool-cli 1.2.3\n"))
    assert found == {
        "command": [str(tool)],
        "path": str(tool),
        "version": "1.2.3",
        "sha256": hashlib.sha256(b"tool-bytes").hexdigest(),
    }


WINDOWS_ONLY = pytest.mark.skipif(sys.platform != "win32", reason="Windows suffix resolution")
NPM_PACKAGE_BIN = Path(
    "node_modules/@openai/codex/node_modules/@openai/codex-win32-x64/vendor/x/bin"
)


@WINDOWS_ONLY
def test_a_folder_with_only_shims_never_resolves_and_the_refusal_names_the_fix(
    tmp_path: Path,
) -> None:
    # F1 (647 fix round 1): the npm global folder holds `codex`, `codex.cmd`, `codex.ps1` and no native exe.
    for name in ("codex", "codex.cmd", "codex.ps1"):
        make_tool(tmp_path / "npm", name)
    with pytest.raises(BareError, match=r"only a shim \(codex\.\w+\).*absolute path of the native"):
        cbin.resolve_command(["codex"], str(tmp_path / "npm"))


@WINDOWS_ONLY
def test_a_folder_with_an_exe_and_a_shim_resolves_the_exe_in_either_pathext_order(
    tmp_path: Path,
) -> None:
    exe = make_tool(tmp_path / "npm", "codex.exe")
    for name in ("codex", "codex.cmd", "codex.ps1"):
        make_tool(tmp_path / "npm", name)
    found = cbin.resolve_command(["codex"], str(tmp_path / "npm"))
    assert Path(found[0]).resolve() == exe.resolve() and Path(found[0]).suffix.lower() == ".exe"
    # a bare name that already carries a native suffix is looked up as written
    assert Path(cbin.resolve_command(["codex.exe"], str(tmp_path / "npm"))[0]).name == "codex.exe"


@pytest.mark.parametrize("name", ["codex.cmd", "codex.PS1", "codex.bat"])
def test_a_bare_shim_name_is_refused_as_a_shim_without_a_search(tmp_path: Path, name: str) -> None:
    make_tool(tmp_path / "npm", name)
    with pytest.raises(BareError, match="is a shim"):
        cbin.resolve_command([name], str(tmp_path / "npm"))


def test_an_absolute_native_exe_in_a_subfolder_of_install_dirs_passes_every_check(
    tmp_path: Path,
) -> None:
    # The npm layout: shims at the top of install_dirs, the native exe deep inside the platform package.
    top = tmp_path / "npm"
    for name in ("codex", "codex.cmd", "codex.ps1"):
        make_tool(top, name)
    exe = make_tool(top / NPM_PACKAGE_BIN, BARE)
    found = identify(
        [str(exe)], tmp_path, version_runner("tool-cli 0.171.0\n"), install_dirs=[str(top)]
    )
    assert found["path"] == str(exe) and found["version"] == "0.171.0"
    # disjointness still applies below install_dirs: a writable area inside the binary's folder is refused
    with pytest.raises(BareError, match="worker can write"):
        identify(
            [str(exe)], tmp_path, version_runner("tool-cli 0.171.0\n"),
            install_dirs=[str(top)], protected=[exe.parent / "scratch"],
        )  # fmt: skip
    # and so does an absolute path in a sibling folder outside install_dirs
    stray = make_tool(tmp_path / "elsewhere", BARE)
    with pytest.raises(BareError, match="outside install_dirs"):
        identify(
            [str(stray)], tmp_path, version_runner("tool-cli 1.0.0\n"), install_dirs=[str(top)]
        )


def test_identify_runs_the_version_read_in_the_given_cwd_only(tmp_path: Path) -> None:
    # F2: the child never starts in the ambient directory.
    tool = make_tool(tmp_path / "installed")
    seen: dict[str, Any] = {}

    def run(argv: list[str], **kwargs: Any) -> SimpleNamespace:
        seen.update(kwargs)
        return SimpleNamespace(stdout="tool-cli 1.2.3\n", returncode=0)

    identify([str(tool)], tmp_path, run, cwd=tmp_path / "root")
    assert seen["cwd"] == str(tmp_path / "root")


def test_a_replaced_binary_is_refused_before_it_runs_when_a_record_is_expected(
    tmp_path: Path,
) -> None:
    # F3: the hash is compared with the recorded identity BEFORE `--version` runs.
    tool = make_tool(tmp_path / "installed")
    recorded = {"path": str(tool), "sha256": hashlib.sha256(b"tool-bytes").hexdigest()}
    assert identify([str(tool)], tmp_path, version_runner("tool-cli 1.2.3\n"), expected=recorded)
    tool.write_bytes(b"replaced-bytes")

    def never(*args: object, **kwargs: object) -> None:
        raise AssertionError("a replaced binary must not run, not even for its version")

    with pytest.raises(
        BareError, match=r"differs from the recorded binary.*not run.*binary_change=refuse"
    ):
        identify([str(tool)], tmp_path, never, expected=recorded)
    moved = {**recorded, "path": str(tmp_path / "installed" / "other")}
    tool.write_bytes(b"tool-bytes")
    with pytest.raises(BareError, match="differs from the recorded binary"):
        identify([str(tool)], tmp_path, never, expected=moved)


def test_identify_refuses_a_location_before_it_runs_anything(tmp_path: Path) -> None:
    inside = make_tool(tmp_path / "checkout")

    def never(*args: object, **kwargs: object) -> None:
        raise AssertionError("the binary must not run")

    with pytest.raises(BareError, match="worker can write"):
        identify([str(inside)], tmp_path, never)


@pytest.mark.parametrize(
    ("text", "code", "message"),
    [
        ("tool-cli 1.2.3\nwarning", 0, "2 lines"),
        ("", 0, "0 lines"),
        ("1.2.3", 0, "unexpected version output"),
        ("tool-cli 1.2", 0, "unexpected version output"),
        ("tool-cli 1.2.3-beta", 0, "unexpected version output"),
        ("tool-cli 1.2.3", 4, "exited with 4"),
    ],
)
def test_identify_refuses_odd_version_output_and_failures(
    tmp_path: Path, text: str, code: int, message: str
) -> None:
    tool = make_tool(tmp_path / "installed")
    with pytest.raises(BareError, match=message):
        identify([str(tool)], tmp_path, version_runner(text, code))


@pytest.mark.parametrize("error", [subprocess.TimeoutExpired("x", 7), OSError("boom")])
def test_identify_turns_a_timeout_or_os_error_into_a_binary_error(
    tmp_path: Path, error: Exception
) -> None:
    tool = make_tool(tmp_path / "installed")

    def run(*args: object, **kwargs: object) -> None:
        raise error

    with pytest.raises(BareError, match="failed"):
        identify([str(tool)], tmp_path, run)


@given(st.text(max_size=30))
def test_parse_version_accepts_only_the_exact_prefix_and_x_y_z(text: str) -> None:
    candidate = "p " + text
    try:
        version = cbin.parse_version(candidate, "p ")
    except BareError:
        assert not (
            text.strip() == text
            and text.isascii()
            and cbin.VERSION_NUMBER.fullmatch(text) is not None
        )
    else:
        assert version == text.strip() and cbin.VERSION_NUMBER.fullmatch(version)


def test_same_binary_compares_hash_and_path() -> None:
    base = {"path": "/a/tool", "version": "1.0.0", "sha256": SHA}
    assert cbin.same_binary(
        base, {**base, "version": "1.0.1"}
    )  # identity is the file, not the text
    assert not cbin.same_binary(base, {**base, "sha256": "e" * 64})
    assert not cbin.same_binary(base, {**base, "path": "/b/tool"})


@pytest.mark.parametrize(
    "record",
    [
        True,
        {},
        {"path": "/a", "version": "1.0.0"},
        {"path": "a", "version": "1.0.0", "sha256": SHA},
        {"path": "/a", "version": "1.0", "sha256": SHA},
        {"path": "/a", "version": "1.0.0", "sha256": "D" * 64},
        {"path": "/a", "version": "1.0.0", "sha256": SHA, "extra": 1},
    ],
)
def test_a_malformed_stored_identity_is_reported(record: object) -> None:
    assert cbin.recorded_binary_problem(record) is not None


def test_a_wellformed_stored_identity_has_no_problem() -> None:
    absolute = str(Path(sys.executable).resolve())
    assert (
        cbin.recorded_binary_problem({"path": absolute, "version": "1.0.0", "sha256": SHA}) is None
    )


# ---- hook-probe record -----------------------------------------------------------------------------------------

HOOK_SHA = "d" * 64


def test_a_missing_probe_file_has_no_records_and_passes_nothing(tmp_path: Path) -> None:
    path = tmp_path / "probes.json"
    assert cbin.read_probe_records(path) == []
    assert not cbin.probe_passed(path, "1.0.0", SHA, HOOK_SHA)


def test_a_probe_passes_only_for_the_bound_binary_and_hooks(tmp_path: Path) -> None:
    path = tmp_path / "state" / "probes.json"
    cbin.add_probe_record(path, "1.0.0", SHA, HOOK_SHA)
    assert cbin.probe_passed(path, "1.0.0", SHA, HOOK_SHA)
    assert not cbin.probe_passed(path, "1.0.1", SHA, HOOK_SHA)
    assert not cbin.probe_passed(path, "1.0.0", "e" * 64, HOOK_SHA)
    assert not cbin.probe_passed(path, "1.0.0", SHA, "f" * 64)
    cbin.add_probe_record(path, "1.0.1", "e" * 64, HOOK_SHA)
    assert cbin.probe_passed(path, "1.0.0", SHA, HOOK_SHA)
    assert cbin.probe_passed(path, "1.0.1", "e" * 64, HOOK_SHA)


def test_recording_the_same_pair_twice_keeps_one_entry_and_leaves_no_temp_file(
    tmp_path: Path,
) -> None:
    path = tmp_path / "probes.json"
    cbin.add_probe_record(path, "1.0.0", SHA, HOOK_SHA)
    cbin.add_probe_record(path, "1.0.0", SHA, HOOK_SHA)
    assert len(cbin.read_probe_records(path)) == 1
    assert [p.name for p in tmp_path.iterdir()] == ["probes.json"]


@pytest.mark.parametrize("version", ["", "1.0", "latest", "1.0.0\n"])
def test_a_malformed_version_or_hash_is_never_recorded(tmp_path: Path, version: str) -> None:
    with pytest.raises(BareError, match="malformed"):
        cbin.add_probe_record(tmp_path / "probes.json", version, SHA, HOOK_SHA)
    with pytest.raises(BareError, match="malformed"):
        cbin.add_probe_record(tmp_path / "probes.json", "1.0.0", "ABC", HOOK_SHA)
    with pytest.raises(BareError, match="malformed"):
        cbin.add_probe_record(tmp_path / "probes.json", "1.0.0", SHA, "ABC")
    assert not (tmp_path / "probes.json").exists()


@pytest.mark.parametrize(
    "text",
    [
        "{broken",
        "[]",
        json.dumps({"schema": 2, "records": []}),
        json.dumps({"schema": 1}),
        json.dumps({"schema": 1, "records": [1]}),
        json.dumps({"schema": 1, "records": [{"version": "1.0.0", "sha256": SHA}]}),
    ],
)
def test_a_damaged_probe_file_is_an_error_never_an_empty_list(tmp_path: Path, text: str) -> None:
    path = tmp_path / "probes.json"
    path.write_text(text, encoding="utf-8")
    with pytest.raises(BareError):
        cbin.read_probe_records(path)
    with pytest.raises(BareError):
        cbin.probe_passed(path, "1.0.0", SHA, HOOK_SHA)
    with pytest.raises(BareError):
        cbin.add_probe_record(path, "1.0.0", SHA, HOOK_SHA)
    assert path.read_text(encoding="utf-8") == text
