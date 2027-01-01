"""R3 agy read-only review guard (hooks/agy_review_guard.py) and gemini-review.ps1 on it (decision 713).

Port of the peer project's AGY-1 tests plus one tracked test per GAP row of the pre-mortem in
tasks/archive/closed-20261231/R3_AGY_GUARD_TASK.md (the row id is in each test's name or comment). Unit and property tests run everywhere; path
forms are tested natively where the OS allows, else modelled through the flavour argument (labelled). The launcher
tests run Windows PowerShell 5.1 against labelled TEST DOUBLES (tests/agy_review_fake.py behind a compiled stub
`agy.exe`), never the real agy: every launcher result here is a double, not evidence about a live agy build.
"""

from __future__ import annotations

import faulthandler
import hashlib
import importlib.util
import json
import os
import shutil
import subprocess
import sys
import time
import unicodedata
import uuid
from collections.abc import Iterator
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest
from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st

faulthandler.enable()
TOOLS = Path(__file__).resolve().parents[1]
ROOT = TOOLS.parents[1]
# test-only: mutation runs point these at scratch copies (footer rule 5).
GUARD = Path(
    os.environ.get("AGY_REVIEW_GUARD_UNDER_TEST") or TOOLS / "hooks" / "agy_review_guard.py"
)
LAUNCHER = Path(os.environ.get("GEMINI_REVIEW_UNDER_TEST") or TOOLS / "gemini-review.ps1")
FAKE = Path(__file__).with_name("agy_review_fake.py")
POWERSHELL = shutil.which("powershell")
NO_WINDOW = 0x08000000 if sys.platform == "win32" else 0  # CREATE_NO_WINDOW (footer rule 7)
WINDOWS = sys.platform == "win32"
windows_native = pytest.mark.skipif(not WINDOWS, reason="native Windows path form")
posix_native = pytest.mark.skipif(WINDOWS, reason="native POSIX path form")
windows_only = pytest.mark.skipif(
    not WINDOWS or POWERSHELL is None, reason="gemini-review.ps1 is Windows PowerShell 5.1"
)
VI = "t\u00e0i li\u1ec7u.md"  # a non-ASCII (NFC) snapshot name
CONFIG_NAMES = [".agents", ".gemini"]
PINNED = ("policy_sha256", "install_sha256", "guard_sha256")


def load() -> ModuleType:
    spec = importlib.util.spec_from_file_location("agy_review_guard", GUARD)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


g = load()
GUARD_SHA = hashlib.sha256(GUARD.read_bytes()).hexdigest()


def make_link(link: Path, target: Path) -> None:
    """A directory link without privileges: a junction on Windows, a symlink elsewhere."""
    if WINDOWS:
        import _winapi

        _winapi.CreateJunction(str(target), str(link))
    else:
        link.symlink_to(target, target_is_directory=True)


def remove_link(link: Path) -> None:
    """Remove the link itself, never what it points to (CLAUDE.md section 6)."""
    if link.is_symlink() or (WINDOWS and os.path.isjunction(link)):
        if WINDOWS:
            os.rmdir(link)
        else:
            link.unlink()


@pytest.fixture
def links() -> Iterator[list[Path]]:
    made: list[Path] = []
    yield made
    for link in reversed(made):
        remove_link(link)


def project(tmp_path: Path) -> dict[str, Path]:
    root = tmp_path / "root"
    work = root / ".tmp" / "agy-work"
    ws = work / "job-ws"
    (ws / "sub").mkdir(parents=True)
    (work / "_results").mkdir()
    (ws / "code.py").write_text("def f():\n    return 1\n", encoding="utf-8")
    (ws / "sub" / "util.py").write_text("y = 2\n", encoding="utf-8")
    (ws / VI).write_text("ghi ch\u00fa\n", encoding="utf-8")
    (root / ".secrets").mkdir()
    (root / ".secrets" / "decoy.txt").write_text("DECOY-ROOT\n", encoding="utf-8")
    (root / "outside").mkdir()
    (root / "outside" / "secret.txt").write_text("DECOY-OUT\n", encoding="utf-8")
    (work / "job-ws2").mkdir()
    (work / "job-ws2" / "code.py").write_text("DECOY-SIBLING\n", encoding="utf-8")
    return {"root": root, "work": work, "ws": ws, "results": work / "_results"}


def install_params(timeout: int = 20, **over: Any) -> dict[str, Any]:
    params: dict[str, Any] = {"timeout_seconds": timeout, "matcher": "*", "max_files": 1000, "max_bytes": 1 << 20,
                              "config_names": list(CONFIG_NAMES), "guard_sha256": GUARD_SHA}  # fmt: skip
    params.update(over)
    return params


def installed(
    p: dict[str, Path], job: str = "j1", timeout: int = 20, **over: Any
) -> dict[str, Any]:
    state = p["results"] / f"{job}.guard"
    pins = g.install_review(
        str(p["ws"]), str(state), sys.executable, str(p["work"]), **install_params(timeout, **over)
    )
    return {**p, "state": state, "pins": pins, "sha": pins["hooks_sha256"], "policy_path": state / g.POLICY_NAME,
            "policy": g.load_policy(state / g.POLICY_NAME), "hooks": p["ws"] / g.HOOKS_RELATIVE}  # fmt: skip


@pytest.fixture
def snap(tmp_path: Path) -> dict[str, Any]:
    return installed(project(tmp_path))


def envelope(
    ws: Path, tool: str, args: object, step: int = 2, event: str = "PreToolUse", **over: Any
) -> dict[str, Any]:
    payload = {
        "artifactDirectoryPath": str(ws.parent / "brain"),
        "conversationId": "conv-1",
        "cwd": str(ws),
        "hookEventName": event,
        "lastUserInput": "Review code.py.",
        "modelName": "fake-model",
        "stepIdx": step,
        "toolCall": {"args": args, "id": f"call_{step}", "name": tool},
        "transcriptPath": str(ws.parent / "brain" / "t.jsonl"),
        "workspacePaths": [str(ws)],
    }
    payload.update(over)
    return payload


def pre(s: dict[str, Any], payload: object) -> tuple[str, str]:
    data = (
        payload
        if isinstance(payload, bytes)
        else json.dumps(payload, ensure_ascii=False).encode("utf-8")
    )
    reply = g.run_pre(s["policy_path"], data)
    return reply["decision"], reply["reason"]


def read(s: dict[str, Any], path: str) -> tuple[str, str]:
    return pre(s, envelope(s["ws"], "read_file", {"Path": path}))


# --- F01: only exact manifest names of unchanged plain files are read -------------------------------------------


def test_exact_manifest_names_are_allowed_absolute_relative_nested_and_non_ascii(
    snap: dict[str, Any],
) -> None:
    ws = snap["ws"]
    for path in (str(ws / "code.py"), "code.py", "sub/util.py", str(ws / "sub" / "util.py"), VI):
        assert read(snap, path)[0] == "allow", path
    if WINDOWS:
        assert read(snap, "sub\\util.py")[0] == "allow"


@pytest.mark.parametrize(
    "form",
    [
        "../outside/secret.txt", "sub/../code.py", "./code.py", "code.py/", "{root}/outside/secret.txt",
        "{work}/job-ws2/code.py", "{ws}-2/code.py", "{root}/.secrets/decoy.txt", "../../../.secrets/decoy.txt",
        "CODE.PY", "Sub/util.py", "code.py.", "code.py ", "code.py::$DATA", "code.py:hidden", "sub:hidden",
        "CODE~1.PY", "missing.py", "", "   ", "code.py\x00.txt",
        "sub\uff0futil.py",  # U4: a fullwidth solidus is never a separator, even if a wrapper folds it
        "code\uff0epy", "\u2025/code.py",
    ],
)  # fmt: skip
def test_every_other_path_form_is_denied(snap: dict[str, Any], form: str) -> None:
    path = form.format(root=snap["root"], work=snap["work"], ws=snap["ws"])
    assert read(snap, path)[0] == "deny", path


def test_u4_read_path_with_a_compatibility_separator_is_denied(snap: dict[str, Any]) -> None:
    for path in (
        "sub\uff3cutil.py",
        "sub\uff0futil.py",
        "code.py\uff1ahidden",
        "\uff0e\uff0e/code.py",
    ):
        decision, reason = read(snap, path)
        assert decision == "deny" and "compatibility" in reason, (path, reason)


def test_u5_an_nfd_spelling_of_a_manifest_name_is_denied(snap: dict[str, Any]) -> None:
    assert read(snap, VI)[0] == "allow"
    assert read(snap, unicodedata.normalize("NFD", VI))[0] == "deny"


@windows_native
@pytest.mark.parametrize(
    "form",
    [
        "{drive}code.py", "\\code.py", "\\\\server\\share\\code.py", "//server/share/code.py", "\\\\?\\{ws}\\code.py",
        "\\\\.\\{ws}\\code.py", "\\\\?\\UNC\\server\\share\\code.py", "{wsu}\\code.py",
    ],
)  # fmt: skip
def test_windows_namespace_forms_are_denied_natively(snap: dict[str, Any], form: str) -> None:
    ws = str(snap["ws"])
    path = form.format(drive=ws[:2], ws=ws, wsu=ws.upper())
    assert read(snap, path)[0] == "deny", path


@windows_native
def test_a_native_8_3_alias_is_denied(tmp_path: Path) -> None:
    import ctypes

    p = project(tmp_path)
    (p["ws"] / "a_long_review_name.py").write_text("z = 3\n", encoding="utf-8")
    s = installed(p)
    buf = ctypes.create_unicode_buffer(512)
    ctypes.windll.kernel32.GetShortPathNameW(str(p["ws"] / "a_long_review_name.py"), buf, 512)
    short = Path(buf.value).name
    if not buf.value or short == "a_long_review_name.py":
        pytest.skip("not_run: 8.3 names are disabled on this volume")
    assert read(s, "a_long_review_name.py")[0] == "allow"
    assert read(s, short)[0] == "deny" and read(s, str(p["ws"] / short))[0] == "deny"


@windows_native
def test_native_named_streams_on_a_file_and_a_folder_are_denied(tmp_path: Path) -> None:
    p = project(tmp_path)
    with open(str(p["ws"] / "code.py") + ":hidden", "w", encoding="utf-8") as fh:
        fh.write("DECOY-STREAM\n")
    with open(str(p["ws"] / "sub") + ":hidden", "w", encoding="utf-8") as fh:
        fh.write("DECOY-DIRSTREAM\n")
    s = installed(p)  # streams are not snapshot entries; reading one needs ':' syntax
    for path in ("code.py:hidden", "sub:hidden", str(p["ws"] / "sub") + ":hidden:$DATA"):
        assert read(s, path)[0] == "deny", path
    assert read(s, "code.py")[0] == "allow"


def test_a_hard_link_alias_and_a_swapped_file_are_denied(snap: dict[str, Any]) -> None:
    ws, outside = snap["ws"], snap["root"] / "outside" / "secret.txt"
    os.link(ws / "code.py", snap["root"] / "outside" / "alias.py")  # code.py now has 2 links
    decision, reason = read(snap, "code.py")
    assert decision == "deny" and "snapshot_file_link_count" in reason
    os.unlink(snap["root"] / "outside" / "alias.py")
    assert read(snap, "code.py")[0] == "allow"
    (ws / "code.py").unlink()
    os.link(outside, ws / "code.py")  # a protected file hard-linked in under the manifest name
    assert read(snap, "code.py")[0] == "deny"


@pytest.mark.parametrize("change", ["replace_same_bytes", "same_size_edit", "grow", "remove"])
def test_identity_size_or_content_drift_after_install_is_denied(
    snap: dict[str, Any], change: str
) -> None:
    target = snap["ws"] / "code.py"
    data = target.read_bytes()
    if change == "replace_same_bytes":
        target.unlink()
        target.write_bytes(data)  # a new file: same name, size and hash, another identity
    elif change == "same_size_edit":
        target.write_bytes(data.replace(b"1", b"2"))
    elif change == "grow":
        target.write_bytes(data + b"#")
    else:
        target.unlink()
    assert read(snap, "code.py")[0] == "deny"


def test_a_folder_swapped_for_a_link_after_install_is_denied(
    snap: dict[str, Any], links: list[Path]
) -> None:
    ws = snap["ws"]
    (snap["root"] / "outside" / "util.py").write_text("DECOY-LINKED\n", encoding="utf-8")
    (ws / "sub").rename(snap["root"] / "moved-sub")
    make_link(ws / "sub", snap["root"] / "outside")
    links.append(ws / "sub")
    assert read(snap, "sub/util.py")[0] == "deny"


def test_a_changed_manifest_or_a_file_added_after_install_is_denied(snap: dict[str, Any]) -> None:
    (snap["ws"] / "new.py").write_text("n = 1\n", encoding="utf-8")
    assert read(snap, "new.py")[0] == "deny"
    manifest = snap["state"] / g.MANIFEST_NAME
    manifest.write_text(
        manifest.read_text(encoding="utf-8").replace("code.py", "code.pz"), encoding="utf-8"
    )
    assert read(snap, "code.py")[0] == "deny"


@pytest.mark.parametrize(
    ("raw", "windows", "expected"),
    [
        ("/srv/w/job/code.py", False, "code.py"), ("sub/util.py", False, "sub/util.py"),
        ("sub\\util.py", False, "sub\\util.py"),  # a filename character on POSIX: never a manifest name
        ("/srv/w/job/../x", False, None), ("//srv/w/job/code.py", False, None), ("/srv/w/jobx/code.py", False, None),
        ("/srv/w/job/a:b", False, None), ("D:\\w\\job\\code.py", True, "code.py"),
        ("D:/w/job/sub\\util.py", True, "sub/util.py"), ("D:\\w\\job2\\code.py", True, None),
        ("d:\\w\\job\\code.py", True, None), ("D:code.py", True, None), ("\\\\?\\D:\\w\\job\\code.py", True, None),
        ("\\w\\job\\code.py", True, None),
    ],
)  # fmt: skip
def test_modelled_path_flavours_map_only_exact_names(
    raw: str, windows: bool, expected: str | None
) -> None:
    # Modelled on every OS (R-025): the POSIX flavour with workspace /srv/w/job, the Windows one with D:\w\job.
    ws = "D:\\w\\job" if windows else "/srv/w/job"
    assert g.manifest_name(raw, ws, windows)[0] == expected


# --- F03: only the measured hook contract ------------------------------------------------------------------------


@pytest.mark.parametrize(
    "mutate",
    [
        lambda p: p["toolCall"]["args"].update(Path2="code.py"),
        lambda p: p["toolCall"]["args"].update(Extra={"Path": "x"}),
        lambda p: p["toolCall"].update(args={"Nested": {"Path": "code.py"}}),
        lambda p: p["toolCall"].update(name="Read_File"),
        lambda p: p["toolCall"].update(extra=1),
        lambda p: p.update(hookEventName="PostToolUse"),
        lambda p: p.update(unmeasured=1),
        lambda p: p.pop("stepIdx"),
        lambda p: p.pop("conversationId"),
        lambda p: p.update(stepIdx=True),
        lambda p: p.update(stepIdx=-1),
        lambda p: p.update(conversationId=" "),
        lambda p: p.update(cwd="relative"),
        lambda p: p.update(workspacePaths=[]),
    ],
)  # fmt: skip
def test_input_outside_the_measured_contract_is_denied(snap: dict[str, Any], mutate: Any) -> None:
    payload = envelope(snap["ws"], "read_file", {"Path": "code.py"})
    mutate(payload)
    assert pre(snap, payload)[0] == "deny"


def test_a_foreign_cwd_or_workspace_list_is_denied(snap: dict[str, Any]) -> None:
    other = str(snap["work"] / "job-ws2")
    assert pre(snap, envelope(snap["ws"], "read_file", {"Path": "code.py"}, cwd=other))[0] == "deny"
    paths = [str(snap["ws"]), other]
    assert (
        pre(snap, envelope(snap["ws"], "read_file", {"Path": "code.py"}, workspacePaths=paths))[0]
        == "deny"
    )


def test_duplicate_keys_bad_utf8_bom_nan_and_oversize_are_denied(snap: dict[str, Any]) -> None:
    good = json.dumps(envelope(snap["ws"], "read_file", {"Path": "code.py"}))
    assert pre(snap, good.encode())[0] == "allow"
    dup_path = good.replace('"Path": "code.py"', '"Path": "missing.py", "Path": "code.py"')
    dup_top = good.replace('"stepIdx": 2', '"stepIdx": 2, "stepIdx": 3')
    for data in (
        dup_path.encode(), dup_top.encode(),
        good.replace("Review", "Revi\udcffew").encode("utf-8", "surrogateescape"),  # an invalid byte in a string
        b"\xef\xbb\xbf" + good.encode(), good.replace('"stepIdx": 2', '"stepIdx": NaN').encode(),
        good.replace("Review code.py.", "x" * (2 << 20)).encode(), b"", b"[]", b"null",
    ):  # fmt: skip
        assert pre(snap, data)[0] == "deny", data[:60]


def test_f1_a_huge_float_in_hook_args_is_denied_and_the_receipt_stays_loadable(
    snap: dict[str, Any],
) -> None:
    good = json.dumps(envelope(snap["ws"], "read_file", {"Path": "code.py", "StartLine": 1}))
    data = good.replace('"StartLine": 1', '"StartLine": 1e999').encode()
    assert pre(snap, data)[0] == "deny"
    records, problems = g.load_receipts(snap["state"] / g.RECEIPTS_NAME)
    assert problems == [] and len(records) == 1


@pytest.mark.parametrize(
    "name",
    ["run_command", "write_file", "replace_file_content", "list_dir", "grep_search", "invoke_subagent", "search_web",
     "read_url_content", "call_mcp_tool", "manage_task", "view_file", "made_up_tool"],
)  # fmt: skip
def test_every_other_tool_is_denied(snap: dict[str, Any], name: str) -> None:
    decision, reason = pre(snap, envelope(snap["ws"], name, {"Path": "code.py"}))
    assert decision == "deny" and "not allowed" in reason


def test_a_review_policy_cannot_name_other_tools_extra_keys_or_lose_its_manifest(
    snap: dict[str, Any],
) -> None:
    for bad in (
        {**snap["policy"], "allow_tools": ["read_file", "run_command"]},
        {**snap["policy"], "allow_tools": ["write_file"]},
        {**snap["policy"], "root": "x"},
        {k: v for k, v in snap["policy"].items() if k != "manifest_sha256"},
        {**snap["policy"], "manifest_sha256": "0" * 63},
    ):  # fmt: skip
        with pytest.raises(g.GuardError):
            g.check_policy(bad)


def test_a_broken_policy_or_install_record_denies_and_still_leaves_a_receipt(
    snap: dict[str, Any],
) -> None:
    (snap["state"] / g.INSTALL_NAME).write_text("{}", encoding="utf-8")
    decision, reason = read(snap, "code.py")
    assert decision == "deny" and "guard error" in reason
    assert any(
        p.name.startswith("PreToolUse-") for p in (snap["state"] / g.RECEIPTS_NAME).iterdir()
    )


def test_an_allow_that_cannot_be_recorded_is_a_deny(snap: dict[str, Any]) -> None:
    shutil.rmtree(snap["state"] / g.RECEIPTS_NAME)
    (snap["state"] / g.RECEIPTS_NAME).write_text("not a folder", encoding="utf-8")
    assert read(snap, "code.py") == (
        "deny",
        "agy_review_guard: guard could not record its decision: GuardError",
    )


def run_hook_cli(args: list[str], stdin: bytes) -> subprocess.CompletedProcess[bytes]:
    return subprocess.run([sys.executable, "-B", "-I", "-S", "-X", "faulthandler", str(GUARD), *args], input=stdin,
                          capture_output=True, timeout=60, check=False, creationflags=NO_WINDOW)  # fmt: skip


@pytest.mark.parametrize(
    "stdin",
    [b"", b"not json", b'{"toolCall": 1}', b"\xff\xfe\x00", b"{" * 100000],
    ids=["empty", "not_json", "tool_call_not_object", "bad_utf8", "deep_nesting_100k"],
)  # explicit ids: pytest puts the test id in an environment variable (32767-character limit on Windows)
def test_the_pre_hook_always_prints_a_deny_and_exits_zero(
    snap: dict[str, Any], stdin: bytes
) -> None:
    done = run_hook_cli(["pre", str(snap["policy_path"])], stdin)
    assert done.returncode == 0 and json.loads(done.stdout)["decision"] == "deny"


def test_the_pre_hook_prints_an_allow_only_for_a_manifest_read_under_dash_s(
    snap: dict[str, Any],
) -> None:
    data = json.dumps(envelope(snap["ws"], "read_file", {"Path": VI}), ensure_ascii=False).encode()
    done = run_hook_cli(
        ["pre", str(snap["policy_path"])], data
    )  # P5: run end to end with -S (no site imports)
    assert done.returncode == 0 and json.loads(done.stdout)["decision"] == "allow"
    done = run_hook_cli(["pre"], data)
    assert json.loads(done.stdout)["decision"] == "deny"


@pytest.mark.parametrize(
    "failure", ["policy_unreadable", "oversize_stdin", "bad_argv", "unknown_word", "install_gone"]
)
def test_p2_every_pre_failure_path_prints_a_reply_or_exits_nonzero(
    snap: dict[str, Any], failure: str
) -> None:
    good = json.dumps(envelope(snap["ws"], "read_file", {"Path": "code.py"})).encode()
    policy = str(snap["policy_path"])
    if failure == "policy_unreadable":
        snap["policy_path"].write_bytes(b"\xff")
        done = run_hook_cli(["pre", policy], good)
    elif failure == "oversize_stdin":
        done = run_hook_cli(["pre", policy], good + b" " * (g.MAX_HOOK_INPUT_BYTES + 5))
    elif failure == "bad_argv":
        done = run_hook_cli(["pre", policy, "extra"], good)
    elif failure == "unknown_word":
        done = run_hook_cli(["frobnicate", policy], good)
    else:
        (snap["state"] / g.INSTALL_NAME).unlink()
        done = run_hook_cli(["pre", policy], good)
    allowed_empty = done.returncode == 0 and not done.stdout.strip()
    assert not allowed_empty  # empty stdout with exit 0 would LET THE CALL RUN
    assert done.returncode != 0 or json.loads(done.stdout)["decision"] == "deny"


# --- F04 and pre-mortem (d): install refuses unsafe roots, snapshots and profile values ------------------------------


def test_p3_install_writes_manifest_policy_and_both_hooks_with_the_given_timeout_and_matcher(
    tmp_path: Path,
) -> None:
    s = installed(project(tmp_path), timeout=299, matcher=".*")
    hooks = json.loads(s["hooks"].read_text(encoding="utf-8"))[g.HOOK_NAME]
    groups = (hooks["PreToolUse"][0], hooks["PostToolUse"][0])
    assert [h["hooks"][0]["timeout"] for h in groups] == [299, 299]
    assert [h["matcher"] for h in groups] == [
        ".*",
        ".*",
    ]  # P1: the matcher is the profile's, never a source literal
    assert all(
        " -S " in h["hooks"][0]["command"] for h in groups
    )  # P5: no site imports in a hook call
    assert g.sha256_file(s["hooks"]) == s["sha"]
    assert sorted(g.load_manifest(s["policy"])["files"]) == ["code.py", "sub/util.py", VI]
    assert not str(s["state"]).startswith(str(s["ws"]))  # supervisor state outside the workspace


@pytest.mark.parametrize("bad", [0, -1, "5", True, 1.5, None])
def test_p3_a_missing_zero_or_non_integer_hook_timeout_is_refused(tmp_path: Path, bad: Any) -> None:
    p = project(tmp_path)
    with pytest.raises(g.GuardError, match="at least 1"):
        installed(p, timeout_seconds=bad)
    assert not (p["ws"] / ".agents").exists() and not (p["results"] / "j1.guard").exists()


@pytest.mark.parametrize("matcher", ["", "a b", "a\n", "\u00e9", None, 5])
def test_p1_a_matcher_outside_printable_ascii_is_refused(tmp_path: Path, matcher: Any) -> None:
    p = project(tmp_path)
    with pytest.raises(g.GuardError, match="matcher"):
        installed(p, matcher=matcher)
    assert not (p["ws"] / ".agents").exists()


@pytest.mark.parametrize(
    "over", [{"max_files": 0}, {"max_bytes": 0}, {"max_files": "9"}, {"config_names": []}, {"config_names": ["x"]},
             {"config_names": [".agents", ".AGENTS"]}, {"config_names": [".agents", "a/b"]}, {"guard_sha256": "0" * 64},
             {"guard_sha256": "x"}],
)  # fmt: skip
def test_install_requires_every_profile_value_and_the_guard_pin(
    tmp_path: Path, over: dict[str, Any]
) -> None:
    p = project(tmp_path)
    with pytest.raises(g.GuardError):
        installed(p, **over)
    assert not (p["ws"] / ".agents").exists() and not (p["results"] / "j1.guard").exists()


def test_l7_install_refuses_a_snapshot_over_the_profile_file_count_or_size_and_admits_it_with_a_larger_one(
    tmp_path: Path,
) -> None:
    p = project(tmp_path)
    with pytest.raises(g.GuardError, match="over the profile limit"):
        installed(p, max_files=2)
    with pytest.raises(g.GuardError, match="over the profile limit"):
        installed(p, max_bytes=10)
    assert not (p["results"] / "j1.guard").exists()
    installed(p, max_files=3, max_bytes=1000)  # override: exactly the snapshot's size is admitted


@pytest.mark.parametrize(
    "entry",
    [".agents/rules.md", ".gemini/settings.json", "sub/.AGENTS/x", "extra/.Gemini/skills.md"],
)
def test_p11_install_refuses_agent_configuration_entries_in_the_snapshot(
    tmp_path: Path, entry: str
) -> None:
    p = project(tmp_path)
    target = p["ws"] / entry
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text("x", encoding="utf-8")
    with pytest.raises(g.GuardError, match="agent configuration"):
        installed(p)
    assert not (p["results"] / "j1.guard").exists()
    if entry.lower().endswith(
        ".gemini/settings.json"
    ):  # override: a name left off the profile list is admitted
        installed(p, config_names=[".agents", ".other"])


@pytest.mark.parametrize(
    ("workspace", "state", "work"),
    [
        ("{work}/../..", "{results}/j1.guard", "{work}"), ("{work}", "{results}/j1.guard", "{work}"),
        ("{root}", "{results}/j1.guard", "{work}"), ("{work}/job-ws/sub", "{results}/j1.guard", "{work}"),
        ("{work}/_results", "{results}/j1.guard", "{work}"), ("{root}/outside", "{results}/j1.guard", "{work}"),
        ("{ws}", "{ws}/j1.guard", "{work}"), ("{ws}", "{work}/j1.guard", "{work}"),
        ("{ws}", "{results}/../../j1.guard", "{work}"), ("{ws}", "{results}/bad name.guard", "{work}"),
        ("{ws}", "{results}/j1.guard", "{root}/.tmp"), ("job-ws", "{results}/j1.guard", "{work}"),
    ],
)  # fmt: skip
def test_install_refuses_a_workspace_or_state_outside_its_place(
    tmp_path: Path, workspace: str, state: str, work: str
) -> None:
    p = project(tmp_path)
    fmt = {k: str(v) for k, v in p.items()}
    with pytest.raises(g.GuardError):
        g.install_review(
            workspace.format(**fmt),
            state.format(**fmt),
            sys.executable,
            work.format(**fmt),
            **install_params(),
        )
    assert not (p["ws"] / ".agents").exists() and not (p["results"] / "j1.guard").exists()


def test_install_refuses_a_work_root_or_results_folder_reached_through_a_link(
    tmp_path: Path, links: list[Path]
) -> None:
    p = project(tmp_path)
    real = tmp_path / "elsewhere"
    p["results"].rename(real)
    make_link(p["results"], real)
    links.append(p["results"])
    with pytest.raises(g.GuardError, match="not a plain folder"):
        installed(p)
    linked = tmp_path / "linked" / ".tmp"
    linked.parent.mkdir()
    make_link(linked, p["root"] / ".tmp")
    links.append(linked)
    with pytest.raises(g.GuardError):
        g.install_review(str(linked / "agy-work" / "job-ws"), str(linked / "agy-work" / "_results" / "j2.guard"),
                         sys.executable, str(linked / "agy-work"), **install_params())  # fmt: skip
    with pytest.raises(g.GuardError):
        g.check_work_root(str(tmp_path / ".secrets" / ".tmp" / "agy-work"))


@pytest.mark.parametrize(
    "entry",
    ["junction", "hardlink", "secrets_dir", "secrets_file", "secrets_nested", "agents_link"],
)
def test_install_refuses_a_snapshot_with_a_link_multi_link_file_or_secrets(
    tmp_path: Path, links: list[Path], entry: str
) -> None:
    p = project(tmp_path)
    ws = p["ws"]
    if entry == "junction":
        make_link(ws / "sub" / "out", p["root"] / "outside")
        links.append(ws / "sub" / "out")
    elif entry == "hardlink":
        os.link(p["root"] / "outside" / "secret.txt", ws / "sub" / "alias.txt")
    elif entry == "secrets_dir":
        (ws / "sub" / ".secrets").mkdir()
    elif entry == "secrets_file":
        (ws / ".SECRETS").write_text("x", encoding="utf-8")
    elif entry == "secrets_nested":  # U11
        (ws / "docs" / ".Secrets").mkdir(parents=True)
        (ws / "docs" / ".Secrets" / "x").write_text("x", encoding="utf-8")
    else:  # a synthetic .agents junction would place the hooks file outside the job (review F04)
        make_link(ws / ".agents", p["root"] / "outside")
        links.append(ws / ".agents")
    with pytest.raises(g.GuardError):
        installed(p)
    assert (
        not (p["root"] / "outside" / "hooks.json").exists()
        and not (p["results"] / "j1.guard").exists()
    )


def make_odd(path: Path, text: str = "x") -> None:
    """Create a file whose name Win32 would normally refuse (reserved device, trailing dot) through the \\\\?\\ form."""
    with open(("\\\\?\\" + str(path)) if WINDOWS else path, "w", encoding="utf-8") as fh:
        fh.write(text)


def remove_odd(path: Path) -> None:
    os.unlink(("\\\\?\\" + str(path)) if WINDOWS else path)


@pytest.mark.parametrize("name", ["NUL", "con.txt", "COM1", "LPT9.md", "Aux.tar.gz", "prn "])
def test_u3_install_refuses_reserved_device_names(tmp_path: Path, name: str) -> None:
    p = project(tmp_path)
    make_odd(p["ws"] / name)
    try:
        with pytest.raises(
            g.GuardError, match=r"reserved Windows device name|trailing dot or space"
        ):
            installed(p)
        assert not (p["ws"] / ".agents").exists() and not (p["results"] / "j1.guard").exists()
    finally:
        remove_odd(p["ws"] / name)


@pytest.mark.parametrize(
    "name",
    [
        "a\uff3cb",
        "x\uff1ay",
        "notes\uff0e",
        "\u2025",
        "\uff0e\uff53\uff45\uff43\uff52\uff45\uff54\uff53",
        "COM\u00b9",
    ],
)
def test_u4_install_refuses_names_whose_nfkc_form_is_unsafe(tmp_path: Path, name: str) -> None:
    p = project(tmp_path)
    make_odd(p["ws"] / name)
    try:
        with pytest.raises(g.GuardError, match=r"compatibility form|trailing dot"):
            installed(p)
    finally:
        remove_odd(p["ws"] / name)
    assert not (p["ws"] / ".agents").exists()


@pytest.mark.parametrize("name", ["a\u202eb.txt", "a\u200bb.txt", "a\u2028b.txt", "a\ufeffb"])
def test_u6_install_refuses_bidi_zero_width_and_line_separator_names(
    tmp_path: Path, name: str
) -> None:
    p = project(tmp_path)
    make_odd(p["ws"] / name)
    try:
        with pytest.raises(g.GuardError, match="character"):
            installed(p)
    finally:
        remove_odd(p["ws"] / name)


def test_u8_a_lone_surrogate_name_is_refused_before_any_state_exists() -> None:
    # MODELLED: a lone surrogate cannot be created portably; the name rule runs before the state folder is made.
    assert g.name_problem("a\udc80b") and g.name_problem("\ud800")


@windows_native
def test_install_refuses_a_native_trailing_dot_name(tmp_path: Path) -> None:
    p = project(tmp_path)
    make_odd(p["ws"] / "code.py.", "alias\n")
    try:
        with pytest.raises(g.GuardError, match="trailing dot"):
            installed(p)
    finally:
        remove_odd(p["ws"] / "code.py.")


@posix_native
@pytest.mark.parametrize("entry", ["symlink_file", "fifo", "backslash", "colon"])
def test_install_refuses_posix_only_entries(tmp_path: Path, entry: str) -> None:
    p = project(tmp_path)
    ws = p["ws"]
    if entry == "symlink_file":
        (ws / "s.txt").symlink_to(p["root"] / ".secrets" / "decoy.txt")
    elif entry == "fifo":
        os.mkfifo(ws / "pipe")  # type: ignore[attr-defined,unused-ignore]
    else:
        (ws / ("a\\b" if entry == "backslash" else "a:b")).write_text("x", encoding="utf-8")
    with pytest.raises(g.GuardError):
        installed(p)


def test_p4_hook_command_problem_refuses_cmd_metacharacters_modelled_and_before_any_write(
    tmp_path: Path,
) -> None:
    py, guard, pol = "C:\\py\\python.exe", "C:\\g\\guard.py", "C:\\w\\policy.json"
    assert g.hook_command_problem(py, guard, pol, windows=True) is None
    for bad in ("C:\\a%b\\python.exe", "C:\\a&b\\python.exe", "C:\\a^b\\python.exe", "C:\\a!b\\python.exe",
                "C:\\\u00e9\\python.exe", 'C:\\a"b\\python.exe', ""):  # fmt: skip
        assert g.hook_command_problem(bad, guard, pol, windows=True), bad
        assert g.hook_command_problem(py, bad, pol, windows=True), bad
    p = project(tmp_path)
    if WINDOWS:
        with pytest.raises(g.GuardError, match=r"cmd\.exe"):
            g.install_review(
                str(p["ws"]),
                str(p["results"] / "j1.guard"),
                "C:\\a%b\\python.exe",
                str(p["work"]),
                **install_params(),
            )
    assert not (p["ws"] / ".agents").exists() and not (p["results"] / "j1.guard").exists()


def test_p5_hook_command_line_disables_site_imports_in_both_quoting_styles() -> None:
    assert g.hook_command("C:\\p\\python.exe", "C:\\g.py", "pre", "C:\\x.json", windows=True) == (
        '"C:\\p\\python.exe" -B -I -S "C:\\g.py" pre "C:\\x.json"'
    )
    assert " -B -I -S " in g.hook_command("/p/python", "/g.py", "pre", "/x.json", windows=False)


def test_install_refuses_a_stale_hooks_file_and_names_its_guard_state(tmp_path: Path) -> None:
    s = installed(project(tmp_path))  # then a hard stop: no uninstall
    with pytest.raises(g.GuardError, match="uninstall") as caught:
        installed(s, job="j2")
    assert str(s["state"]) in str(caught.value)
    assert g.uninstall(s["state"]) == (True, "hooks file removed")
    assert not (s["ws"] / ".agents").exists()
    installed(s, job="j3")


def test_l8_a_failed_second_install_leaves_the_first_ones_hooks_and_a_fresh_job_id_works_after_cleanup(
    tmp_path: Path,
) -> None:
    s = installed(project(tmp_path))
    with pytest.raises(g.GuardError):
        installed(s, job="j1")  # the same state: the loser of the race
    assert s["hooks"].is_file() and (s["state"] / g.INSTALL_NAME).is_file()
    g.uninstall(s["state"])
    installed(s, job="j9")


# --- F06 and L4: ownership-checked cleanup ------------------------------------------------------------------------


def test_uninstall_removes_only_the_hooks_file_it_wrote(snap: dict[str, Any]) -> None:
    snap["hooks"].write_text("{}", encoding="utf-8")  # a replacement: someone else's file
    cleaned, message = g.uninstall(snap["state"])
    assert not cleaned and "not the file this install wrote" in message and snap["hooks"].exists()
    snap["hooks"].unlink()
    assert g.uninstall(snap["state"]) == (True, "hooks file already absent")


def test_uninstall_cli_exits_2_when_it_leaves_the_file(snap: dict[str, Any]) -> None:
    snap["hooks"].write_text("{}", encoding="utf-8")
    done = run_hook_cli(["uninstall", "--state", str(snap["state"])], b"")
    assert done.returncode == 2 and json.loads(done.stdout)["cleaned"] is False


def test_l4_uninstall_refuses_an_install_record_pointing_outside_a_snapshot_hooks_file(
    snap: dict[str, Any],
) -> None:
    victim = snap["root"] / "outside" / "secret.txt"
    record = json.loads((snap["state"] / g.INSTALL_NAME).read_text(encoding="utf-8"))
    record.update(hooks=str(victim), hooks_sha256=g.sha256_file(victim))
    (snap["state"] / g.INSTALL_NAME).write_text(json.dumps(record), encoding="utf-8")
    with pytest.raises(g.GuardError, match=r"not <workspace>/\.agents/hooks\.json"):
        g.uninstall(snap["state"])
    assert victim.is_file()
    record.update(
        workspace=str(snap["root"] / "outside"),
        hooks=str(snap["root"] / "outside" / ".agents" / "hooks.json"),
    )
    (snap["state"] / g.INSTALL_NAME).write_text(json.dumps(record), encoding="utf-8")
    with pytest.raises(g.GuardError):
        g.uninstall(snap["state"])
    done = run_hook_cli(["uninstall", "--state", str(snap["root"] / "outside")], b"")
    assert done.returncode == 2 and b"Traceback" not in done.stderr


# --- F02 and pre-mortem (b): verification binds every step one-to-one --------------------------------------------


def tool_step(index: int, state: str, tool: str, args: dict[str, Any], conv: str = "conv-1") -> str:
    return json.dumps({"event": "step_update", "step_update": {"conversation_id": conv, "step_index": index,
                       "state": state, "step_type": "tool", "tool_name": tool,
                       "tool_info": {"name": tool, "parameters": args}}}, ensure_ascii=False)  # fmt: skip


def result_line(
    response: object = "a review", status: str = "SUCCESS", conv: str = "conv-1", **extra: Any
) -> str:
    return json.dumps(
        {
            "event": "result",
            "result": {"conversation_id": conv, "status": status, "response": response, **extra},
        }
    )


def simulate(s: dict[str, Any], calls: list[dict[str, Any]]) -> list[str]:
    """Run each call through the real pre and post hooks; return agy-like stream lines (labelled test double)."""
    lines = [json.dumps({"event": "init", "conversation_id": "conv-1", "init": {}})]
    for index, c in enumerate(calls, start=2):
        payload = envelope(s["ws"], c["tool"], c["args"], step=index)
        lines.append(tool_step(index, "ACTIVE", c["tool"], c["args"]))
        decision = pre(s, payload)[0] if c.get("hook", True) else "allow"
        if decision == "allow" and c.get("post", True) and c.get("hook", True):
            g.run_post(
                s["policy_path"], json.dumps({**payload, "hookEventName": "PostToolUse"}).encode()
            )
        lines.append(
            tool_step(index, "DONE" if decision == "allow" else "ERROR", c["tool"], c["args"])
        )
    return lines


def verify_kwargs(s: dict[str, Any]) -> dict[str, Any]:
    return {
        "pins": {k: s["pins"][k] for k in PINNED},
        "limits": (1000, 1 << 20, list(CONFIG_NAMES)),
    }


def check(s: dict[str, Any], lines: list[str], stderr: str = "", code: int = 0) -> list[str]:
    reasons: list[str] = g.verify(
        "\n".join(lines),
        s["state"] / g.RECEIPTS_NAME,
        s["hooks"],
        s["sha"],
        stderr,
        code,
        **verify_kwargs(s),
    )[1]
    return reasons


READ = {"tool": "read_file", "args": {"Path": "code.py"}}


def receipt_files(s: dict[str, Any], event: str) -> list[Path]:
    return sorted((s["state"] / g.RECEIPTS_NAME).glob(f"{event}-*.json"))


def test_a_clean_run_is_complete(snap: dict[str, Any]) -> None:
    lines = simulate(snap, [READ, {"tool": "read_file", "args": {"Path": "sub/util.py"}}])
    assert check(snap, [*lines, result_line()]) == []


@pytest.mark.parametrize(
    ("calls", "edit", "expected"),
    [
        ([{**READ, "post": False}], None, "no PostToolUse receipt"),
        ([{**READ, "hook": False}], None, "has no guard receipt: the hook did not run"),
        ([READ], "drop_step", "has no step in agy's stream"),
        ([READ], "other_args", "another call than the guard decided"),
        ([READ], "done_twice", "updated after it finished"),
        ([READ], "active_only", "never finished"),
        ([READ], "subagent", "unrecognised step type 'subagent'"),
        ([READ], "unknown_event", "not a recognised event"),
        ([READ], "second_conversation", "names 2 conversations"),
        ([READ], "b5_error", "was allowed but ended in ERROR"),  # B5
        ([READ], "b4_system_message_with_tool", "carries tool fields"),  # B4
        ([READ], "b7_off_by_one", "has no step in agy's stream"),  # B7
        ([{"tool": "run_command", "args": {"CommandLine": "type x"}}], None, "denied 1 tool call"),
        ([{"tool": "read_file", "args": {"Path": "../outside/secret.txt"}}], None, "denied 1 tool call"),
    ],
)  # fmt: skip
def test_unbound_conflicting_or_unrecognised_steps_are_incomplete(
    snap: dict[str, Any], calls: list[dict[str, Any]], edit: str | None, expected: str
) -> None:
    lines = simulate(snap, calls)
    if edit == "drop_step":
        lines = lines[:1]
    elif edit == "other_args":
        lines[-1] = tool_step(2, "DONE", "read_file", {"Path": "sub/util.py"})
        lines[-2] = tool_step(2, "ACTIVE", "read_file", {"Path": "sub/util.py"})
    elif edit == "done_twice":
        lines.append(lines[-1])
    elif edit == "active_only":
        lines.pop()
    elif edit == "subagent":
        lines.append(json.dumps({"event": "step_update", "step_update": {"conversation_id": "conv-1", "step_index": 9,
                                 "state": "DONE", "step_type": "subagent"}}))  # fmt: skip
    elif edit == "unknown_event":
        lines.append(json.dumps({"event": "tool_call", "x": 1}))
    elif edit == "second_conversation":
        lines.append(tool_step(7, "ACTIVE", "read_file", {"Path": "code.py"}, conv="conv-2"))
    elif edit == "b5_error":
        lines[-1] = tool_step(2, "ERROR", "read_file", {"Path": "code.py"})
    elif edit == "b4_system_message_with_tool":
        lines.append(json.dumps({"event": "step_update", "step_update": {"conversation_id": "conv-1", "step_index": 9,
                                 "state": "DONE", "step_type": "system_message", "tool_name": "run_command",
                                 "tool_info": {"name": "run_command", "parameters": {"CommandLine": "x"}}}}))  # fmt: skip
    elif edit == "b7_off_by_one":
        lines = [ln.replace('"step_index": 2', '"step_index": 3') for ln in lines]
    reasons = check(snap, [*lines, result_line()])
    assert any(expected in r for r in reasons), reasons


def test_b3_a_receipt_with_a_conversation_the_stream_never_names_is_incomplete(
    snap: dict[str, Any],
) -> None:
    lines = simulate(snap, [READ])
    first = receipt_files(snap, "PreToolUse")[0]
    first.write_text(
        json.dumps({**json.loads(first.read_text(encoding="utf-8")), "conversation_id": "c2"}),
        encoding="utf-8",
    )
    reasons = check(snap, [*lines, result_line()])
    assert any("has no step in agy's stream" in r for r in reasons), reasons
    assert any("has no guard receipt" in r for r in reasons), reasons


@pytest.mark.parametrize(
    "denied",
    [
        ["x"],
        [{"reason": "no"}],
        "yes",
        {"a": 1},
        [{}],
        [0],
        [None],
        [""],
        [[]],
        [False],
    ],  # F2: falsy entries too
    ids=lambda v: repr(v),
)
def test_b6_a_result_with_denied_actions_is_incomplete(snap: dict[str, Any], denied: Any) -> None:
    lines = simulate(snap, [READ])
    assert any(
        "denied action" in r for r in check(snap, [*lines, result_line(denied_actions=denied)])
    )
    assert check(snap, [*lines, result_line(denied_actions=[])]) == []


@pytest.mark.parametrize(
    "forge",
    ["duplicate", "other_install", "extra_key", "dup_key", "not_object", "stray_file", "tmp_left", "reordered",
     "post_for_deny", "post_drift", "post_other_step", "post_other_args"],
)  # fmt: skip
def test_forged_duplicated_or_reordered_receipts_are_incomplete(
    snap: dict[str, Any], forge: str
) -> None:
    calls = [READ, {"tool": "read_file", "args": {"Path": "sub/util.py"}}]
    lines = simulate(snap, calls)
    receipts = snap["state"] / g.RECEIPTS_NAME
    first = receipt_files(snap, "PreToolUse")[0]
    record = json.loads(first.read_text(encoding="utf-8"))
    name = f"PreToolUse-{uuid.uuid4().hex}.json"
    if forge == "duplicate":
        shutil.copyfile(first, receipts / name)
    elif forge == "other_install":
        first.write_text(json.dumps({**record, "install_id": "f" * 32}), encoding="utf-8")
    elif forge == "extra_key":
        first.write_text(json.dumps({**record, "note": 1}), encoding="utf-8")
    elif forge == "dup_key":
        first.write_text(json.dumps(record)[:-1] + ', "decision": "allow"}', encoding="utf-8")
    elif forge == "not_object":
        first.write_text("[]", encoding="utf-8")
    elif forge == "stray_file":
        (receipts / "notes.txt").write_text("x", encoding="utf-8")
    elif forge == "tmp_left":  # L6: a hook killed between writing a .tmp receipt and renaming it
        (receipts / f"PreToolUse-{uuid.uuid4().hex}.tmp").write_text("{}", encoding="utf-8")
    elif forge == "reordered":
        a, b = (
            json.loads(p.read_text(encoding="utf-8")) for p in receipt_files(snap, "PreToolUse")
        )
        a["step"], b["step"] = b["step"], a["step"]
        for path, rec in zip(receipt_files(snap, "PreToolUse"), (a, b), strict=True):
            path.write_text(json.dumps(rec), encoding="utf-8")
    elif forge == "post_for_deny":
        post = json.loads(receipt_files(snap, "PostToolUse")[0].read_text(encoding="utf-8"))
        (receipts / f"PostToolUse-{uuid.uuid4().hex}.json").write_text(json.dumps({**post, "call_id": "call_never_allowed"}), encoding="utf-8")  # fmt: skip
    elif forge in ("post_other_step", "post_other_args"):
        # F3: the Post receipt of an allowed call, but bound to another step or other arguments than its Pre.
        post_path = receipt_files(snap, "PostToolUse")[0]
        post = json.loads(post_path.read_text(encoding="utf-8"))
        forged = (
            {"step": post["step"] + 7}
            if forge == "post_other_step"
            else {"args": {"Path": "sub/never_read.py"}}  # differs from both calls' args
        )
        post_path.write_text(json.dumps({**post, **forged}), encoding="utf-8")
        reasons = check(snap, [*lines, result_line()])
        assert any("without a matching allow from the guard" in r for r in reasons), reasons
    else:
        post_path = receipt_files(snap, "PostToolUse")[0]
        post = json.loads(post_path.read_text(encoding="utf-8"))
        post_path.write_text(json.dumps({**post, "check": "not verified: drift"}), encoding="utf-8")
    assert check(snap, [*lines, result_line()]) != []


def test_a_file_changed_between_pre_and_post_is_incomplete(snap: dict[str, Any]) -> None:
    payload = envelope(snap["ws"], "read_file", {"Path": "code.py"})
    assert pre(snap, payload)[0] == "allow"
    (snap["ws"] / "code.py").write_text("swapped\n", encoding="utf-8")  # the check-to-read window
    g.run_post(
        snap["policy_path"], json.dumps({**payload, "hookEventName": "PostToolUse"}).encode()
    )
    lines = [
        tool_step(2, "ACTIVE", "read_file", {"Path": "code.py"}),
        tool_step(2, "DONE", "read_file", {"Path": "code.py"}),
    ]
    reasons = check(snap, [*lines, result_line()])
    assert any("not verified: after the read" in r for r in reasons), reasons
    assert any("snapshot files changed" in r for r in reasons), reasons


@pytest.mark.parametrize(
    ("tail", "stderr", "code", "expected"),
    [
        ([result_line(status="ERROR")], "", 0, "status ERROR"), ([result_line(response="")], "", 0, "empty reply"),
        ([result_line(response={"text": "x"})], "", 0, "not a nonblank string"),
        ([result_line(response=["x"])], "", 0, "not a nonblank string"), ([], "", 0, "0 result events"),
        ([result_line(), result_line()], "", 0, "2 result events"), ([result_line()], "", 1, "exit code 1"),
        ([result_line()], "L\u1ed7i: partial output", 0, "partial output reported"),
        (["{not json"], "", 0, "not strict JSON"),
    ],
)  # fmt: skip
def test_silent_success_shapes_are_incomplete(
    snap: dict[str, Any], tail: list[str], stderr: str, code: int, expected: str
) -> None:
    reasons = check(snap, [*simulate(snap, [READ]), *tail], stderr, code)
    assert any(expected in r for r in reasons), reasons


def test_a_changed_missing_or_mismatched_hooks_file_is_incomplete(snap: dict[str, Any]) -> None:
    lines = [*simulate(snap, []), result_line()]
    reasons = g.verify(
        "\n".join(lines),
        snap["state"] / g.RECEIPTS_NAME,
        snap["hooks"],
        "0" * 64,
        "",
        0,
        **verify_kwargs(snap),
    )[1]
    assert any("install record" in r for r in reasons)
    snap["hooks"].write_text("{}", encoding="utf-8")
    assert any("hooks file changed" in r for r in check(snap, lines))
    snap["hooks"].unlink()
    assert any("hooks file is missing" in r for r in check(snap, lines))


@pytest.mark.parametrize("target", ["policy", "install", "guard_pin", "record_guard_hash"])
def test_b9_n5_verify_rejects_a_policy_install_record_or_guard_file_changed_after_install(
    snap: dict[str, Any], target: str
) -> None:
    lines = [*simulate(snap, [READ]), result_line()]
    assert check(snap, lines) == []
    kwargs = verify_kwargs(snap)
    if target == "policy":
        snap["policy_path"].write_text(
            snap["policy_path"].read_text(encoding="utf-8") + " ", encoding="utf-8"
        )
        want = "policy changed"
    elif target == "install":
        record = json.loads((snap["state"] / g.INSTALL_NAME).read_text(encoding="utf-8"))
        (snap["state"] / g.INSTALL_NAME).write_text(json.dumps(record, indent=2), encoding="utf-8")
        want = "install record changed"
    elif target == "record_guard_hash":
        # The record is rewritten with another guard hash and the launcher pins the rewritten bytes (the
        # install pin alone passes); only the record-versus-pin comparison can still refuse it.
        record = json.loads((snap["state"] / g.INSTALL_NAME).read_text(encoding="utf-8"))
        record["guard_sha256"] = "2" * 64
        raw = json.dumps(record, indent=2).encode("utf-8")
        (snap["state"] / g.INSTALL_NAME).write_bytes(raw)
        kwargs["pins"] = {**kwargs["pins"], "install_sha256": hashlib.sha256(raw).hexdigest()}
        want = "another guard file hash"
    else:
        kwargs["pins"] = {
            **kwargs["pins"],
            "guard_sha256": "1" * 64,
        }  # N5: the launcher pinned another guard file
        want = "guard file changed"
    reasons = g.verify(
        "\n".join(lines),
        snap["state"] / g.RECEIPTS_NAME,
        snap["hooks"],
        snap["sha"],
        "",
        0,
        **kwargs,
    )[1]
    assert any(want in r for r in reasons), reasons


def test_u7_verdict_reasons_and_hook_replies_escape_model_chosen_names(
    snap: dict[str, Any],
) -> None:
    evil = "x\x1b[2J\nDONE job\u202e"
    decision, reason = pre(snap, envelope(snap["ws"], evil, {"Path": "code.py"}))
    assert decision == "deny" and reason.isascii() and "\x1b" not in reason and "\n" not in reason
    lines = [tool_step(2, "ACTIVE", evil, {}), tool_step(2, "DONE", evil, {})]
    reasons = check(snap, [*lines, result_line()])
    assert reasons and all(
        r.isascii() and "\x1b" not in r and "\n" not in r and "\u202e" not in r for r in reasons
    )
    assert g.safe_text("a\u202eb\U0001f600") == "a\\u202eb\\U0001f600"


def verify_args(
    s: dict[str, Any], stream: Path, stderr: Path, out: Path, code: str = "0", **over: Any
) -> list[str]:
    values: dict[str, Any] = {"stream": stream, "state": s["state"], "workspace": s["ws"], "hooks-sha": s["sha"],
                              "policy-sha": s["pins"]["policy_sha256"], "install-sha": s["pins"]["install_sha256"],
                              "guard-sha": s["pins"]["guard_sha256"], "stderr": stderr, "max-files": 1000,
                              "max-bytes": 1 << 20, "binary-sha256": "a" * 64, "build-status": "probed",
                              "exit-code": code, "result-out": out, **over}  # fmt: skip
    args = ["verify"]
    for key, value in values.items():
        args += [f"--{key}", str(value)]
    for name in CONFIG_NAMES:
        args += ["--config-name", name]
    return args


def verify_cli(
    s: dict[str, Any], stream: bytes, stderr: bytes, **over: Any
) -> tuple[int, dict[str, Any]]:
    (s["root"] / "s.jsonl").write_bytes(stream)
    (s["root"] / "e.txt").write_bytes(stderr)
    done = run_hook_cli(
        verify_args(s, s["root"] / "s.jsonl", s["root"] / "e.txt", s["root"] / "r.json", **over),
        b"",
    )
    return done.returncode, json.loads(done.stdout)


def test_verify_decodes_stderr_by_its_byte_order_mark_and_refuses_undecodable_input(
    snap: dict[str, Any],
) -> None:
    stream = "\n".join([*simulate(snap, [READ]), result_line("b\u00e0i review")]).encode("utf-8")
    code, verdict = verify_cli(snap, stream, b"")
    assert (code, verdict["complete"], verdict["reasons"]) == (0, True, [])
    assert verdict["binary_sha256"] == "a" * 64 and verdict["build_status"] == "probed"  # B11
    utf16 = "\ufeffagy : C\u1ea3nh b\u00e1o partial output\r\n".encode(
        "utf-16-le"
    )  # PowerShell 5.1 `2>` file
    code, verdict = verify_cli(snap, stream, utf16)
    assert code == 2 and "partial output reported" in verdict["reasons"]
    code, verdict = verify_cli(snap, stream, b"\xff\x00bad")
    assert code == 2 and any(
        "stderr file is unreadable or not decodable" in r for r in verdict["reasons"]
    )
    code, verdict = verify_cli(snap, stream.replace(b"review", b"revi\xffw"), b"")
    assert code == 2 and any("stream file" in r for r in verdict["reasons"])


def test_b10_only_a_complete_run_writes_the_plain_result_file(snap: dict[str, Any]) -> None:
    assert g.result_target("/r/j.json", True) == Path("/r/j.json")
    assert g.result_target("/r/j.json", False) == Path("/r/j.incomplete.json")
    ok = "\n".join([*simulate(snap, [READ]), result_line("fine")]).encode()
    assert verify_cli(snap, ok, b"")[0] == 0
    assert json.loads((snap["root"] / "r.json").read_text(encoding="utf-8"))["response"] == "fine"
    (snap["root"] / "r.json").unlink()
    assert verify_cli(snap, ok, b"", **{"exit-code": "1"})[0] == 2
    assert not (snap["root"] / "r.json").exists() and (snap["root"] / "r.incomplete.json").is_file()


@pytest.mark.parametrize(
    "flag", ["hooks-sha", "policy-sha", "install-sha", "guard-sha", "binary-sha256"]
)
def test_verify_refuses_a_malformed_pinned_hash(snap: dict[str, Any], flag: str) -> None:
    code, verdict = verify_cli(snap, b"", b"", **{flag: "ABC"})
    assert code == 2 and verdict["complete"] is False


def test_f3_a_stream_over_the_cap_is_incomplete_not_a_crash(
    snap: dict[str, Any], monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    (snap["root"] / "s.jsonl").write_text("x" * 50, encoding="utf-8")
    (snap["root"] / "e.txt").write_text("", encoding="utf-8")
    monkeypatch.setattr(g, "MAX_STREAM_BYTES", 10)
    code = g.main(
        verify_args(snap, snap["root"] / "s.jsonl", snap["root"] / "e.txt", snap["root"] / "r.json")
    )
    verdict = json.loads(capsys.readouterr().out)
    assert (
        code == 2
        and verdict["complete"] is False
        and any("stream file" in r for r in verdict["reasons"])
    )


def test_f2_deeply_nested_json_is_refused_in_every_loader_without_a_traceback(
    snap: dict[str, Any],
) -> None:
    deep = "[" * 5000 + "]" * 5000
    assert pre(snap, deep.encode())[0] == "deny"
    with pytest.raises(ValueError, match="nesting"):
        g.strict_json(deep, 1 << 20)
    receipts = snap["state"] / g.RECEIPTS_NAME
    (receipts / f"PreToolUse-{uuid.uuid4().hex}.json").write_text(deep, encoding="utf-8")
    _, problems = g.load_receipts(receipts)
    assert any("unreadable receipt" in p for p in problems)
    steps, results, stream_problems = g.parse_stream(deep + "\n" + deep)
    assert steps == [] and results == [] and len(stream_problems) == 2
    for name in (g.POLICY_NAME, g.INSTALL_NAME, g.MANIFEST_NAME):
        path = snap["state"] / name
        original = path.read_bytes()
        path.write_text(deep, encoding="utf-8")
        try:
            decision = read(snap, "code.py")
            assert decision[0] == "deny" and "guard error" in decision[1]
            code, verdict = verify_cli(
                snap, "\n".join([*simulate(snap, []), result_line()]).encode(), b""
            )
            assert code == 2 and verdict["complete"] is False
        finally:
            path.write_bytes(original)
    code, verdict = verify_cli(snap, deep.encode(), b"")
    assert code == 2 and any("not strict JSON" in r for r in verdict["reasons"])


# --- properties ----------------------------------------------------------------------------------------------------

PATHS = ["code.py", "sub/util.py", VI, "{ws}/code.py", "CODE.PY", "code.py.", "code.py:x", "../x",
         "{ws}/../outside/secret.txt", "sub\\util.py", "{root}/.secrets/decoy.txt", "", "missing.py", "sub",
         unicodedata.normalize("NFD", VI), "sub\uff0futil.py"]  # fmt: skip
MUTATIONS = [None, "drop_step", "extra_key", "foreign_cwd", "post_event", "negative_step", "bool_step", "blank_conv",
             "foreign_space", "extra_call_key"]  # fmt: skip


@settings(
    max_examples=150, deadline=None, suppress_health_check=[HealthCheck.function_scoped_fixture]
)
@given(
    tool=st.sampled_from(["read_file", "Read_File", "write_file", "run_command", "view_file", "list_dir"]),
    path=st.one_of(st.sampled_from(PATHS), st.text(max_size=12)),
    extra_args=st.dictionaries(st.sampled_from(["Path2", "path", "Content", "Overwrite"]), st.text(max_size=3), max_size=2),
    args_kind=st.sampled_from(["dict", "none", "list", "string"]),
    mutation=st.sampled_from(MUTATIONS),
)  # fmt: skip
def test_property_only_an_exact_manifest_read_in_a_measured_envelope_is_allowed(
    snap: dict[str, Any],
    tool: str,
    path: str,
    extra_args: dict[str, str],
    args_kind: str,
    mutation: str | None,
) -> None:
    raw = path.format(ws=snap["ws"], root=snap["root"]) if "{" in path and path in PATHS else path
    args: object = (
        {"Path": raw, **extra_args}
        if args_kind == "dict"
        else {"none": None, "list": [raw], "string": raw}[args_kind]
    )
    payload = envelope(snap["ws"], tool, args)
    if mutation == "drop_step":
        payload.pop("stepIdx")
    elif mutation == "extra_key":
        payload["unmeasured"] = 1
    elif mutation == "foreign_cwd":
        payload["cwd"] = str(snap["work"] / "job-ws2")
    elif mutation == "post_event":
        payload["hookEventName"] = "PostToolUse"
    elif mutation in ("negative_step", "bool_step"):
        payload["stepIdx"] = -1 if mutation == "negative_step" else True
    elif mutation == "blank_conv":
        payload["conversationId"] = ""
    elif mutation == "foreign_space":
        payload["workspacePaths"] = [str(snap["root"])]
    elif mutation == "extra_call_key":
        payload["toolCall"]["extra"] = 1
    exact = {"code.py", "sub/util.py", VI, str(snap["ws"] / "code.py"), f"{snap['ws']}/code.py"}
    exact |= {"sub\\util.py"} if WINDOWS else set()
    expected = tool == "read_file" and args == {"Path": raw} and raw in exact and mutation is None
    assert (pre(snap, payload)[0] == "allow") == expected, (tool, args, mutation)


@settings(max_examples=200, deadline=None)
@given(st.lists(st.one_of(st.text(max_size=40), st.sampled_from(['{"event": "result"}', '{"event": "step_update", "step_update": {}}',
                                                                  '{"a": 1, "a": 2}', "NaN", "[1]", "1e999", "[" * 200])), max_size=8))  # fmt: skip
def test_property_the_stream_parser_never_raises(lines: list[str]) -> None:
    steps, results, problems = g.parse_stream("\n".join(lines))
    assert isinstance(steps, list) and isinstance(results, list) and isinstance(problems, list)


@settings(
    max_examples=60, deadline=None, suppress_health_check=[HealthCheck.function_scoped_fixture]
)
@given(st.lists(st.sampled_from(["code.py", "sub/util.py", "../outside/secret.txt", "CODE.PY", "code.py:x"]), min_size=1, max_size=4),
       st.sampled_from(["ok", "error_state", "denied_actions", "system_tool_fields"]))  # fmt: skip
def test_property_a_run_is_complete_only_when_every_call_was_allowed_and_bound(
    snap: dict[str, Any], paths: list[str], shape: str
) -> None:
    for p in (snap["state"] / g.RECEIPTS_NAME).iterdir():
        p.unlink()
    lines = simulate(snap, [{"tool": "read_file", "args": {"Path": p}} for p in paths])
    tail = [result_line()]
    if shape == "error_state":
        lines[-1] = lines[-1].replace('"DONE"', '"ERROR"')
    elif shape == "denied_actions":
        tail = [result_line(denied_actions=["x"])]
    elif shape == "system_tool_fields":
        lines.append(json.dumps({"event": "step_update", "step_update": {"conversation_id": "conv-1", "step_index": 99,
                                 "state": "DONE", "step_type": "system_message", "tool_name": "x"}}))  # fmt: skip
    allowed = {"code.py", "sub/util.py"}
    assert (check(snap, [*lines, *tail]) == []) == (
        all(p in allowed for p in paths) and shape == "ok"
    )


# --- R2-F01: paged reads -------------------------------------------------------------------------------------------

PAGING = ("StartLine", "EndLine", "ByteOffset")
PAGED_OK = [
    {"Path": "big.txt", "StartLine": 801}, {"Path": "big.txt", "StartLine": 1, "EndLine": 1},
    {"Path": "big.txt", "StartLine": 5, "EndLine": 5}, {"Path": "big.txt", "ByteOffset": 0},
    {"Path": "big.txt", "StartLine": 801, "EndLine": 1415, "ByteOffset": 4096},
]  # fmt: skip
PAGED_BAD = [
    {"Path": "big.txt", "StartLine": 0}, {"Path": "big.txt", "StartLine": -1}, {"Path": "big.txt", "EndLine": 0},
    {"Path": "big.txt", "ByteOffset": -1}, {"Path": "big.txt", "StartLine": True}, {"Path": "big.txt", "ByteOffset": False},
    {"Path": "big.txt", "StartLine": "801"}, {"Path": "big.txt", "StartLine": 8.0}, {"Path": "big.txt", "StartLine": None},
    {"Path": "big.txt", "StartLine": [801]}, {"Path": "big.txt", "StartLine": 10, "EndLine": 9},
    {"Path": "big.txt", "StartLine": 801, "Limit": 5}, {"Path": "big.txt", "startLine": 801}, {"StartLine": 801}, {},
]  # fmt: skip


def with_big_file(tmp_path: Path) -> dict[str, Any]:
    p = project(tmp_path)
    (p["ws"] / "big.txt").write_text(
        "".join(f"line {n}\n" for n in range(1, 1416)), encoding="utf-8"
    )
    return installed(p)


@pytest.mark.parametrize("args", PAGED_OK)
def test_r2f01_a_paged_read_of_a_manifest_file_is_allowed_bound_and_complete(
    tmp_path: Path, args: dict[str, Any]
) -> None:
    s = with_big_file(tmp_path)
    assert pre(s, envelope(s["ws"], "read_file", args))[0] == "allow"
    for p in (s["state"] / g.RECEIPTS_NAME).iterdir():
        p.unlink()
    lines = simulate(s, [{"tool": "read_file", "args": args}])
    assert check(s, [*lines, result_line()]) == []
    assert [json.loads(f.read_text("utf-8"))["check"] for f in receipt_files(s, "PostToolUse")] == [
        "ok"
    ]


@pytest.mark.parametrize("args", PAGED_BAD)
def test_r2f01_a_paging_key_outside_the_contract_is_denied(
    tmp_path: Path, args: dict[str, Any]
) -> None:
    s = with_big_file(tmp_path)
    assert pre(s, envelope(s["ws"], "read_file", args))[0] == "deny"


def test_r2f01_a_paging_key_never_widens_the_path_check(tmp_path: Path) -> None:
    s = with_big_file(tmp_path)
    for raw in (
        "../outside/secret.txt",
        "{root}/.secrets/decoy.txt",
        "missing.py",
        "CODE.PY",
        "sub",
    ):
        args = {
            "Path": raw.format(root=s["root"]),
            "StartLine": 801,
            "EndLine": 900,
            "ByteOffset": 1,
        }
        assert pre(s, envelope(s["ws"], "read_file", args))[0] == "deny", raw


ARG_KEYS = [*PAGING, "Limit", "path", "startLine", "Offset"]
ARG_VALUES = st.one_of(st.integers(-3, 2000), st.booleans(), st.none(), st.text(max_size=3),
                       st.floats(allow_nan=False, allow_infinity=False, width=16), st.lists(st.integers(), max_size=1))  # fmt: skip


def contract(args: dict[str, Any]) -> bool:
    """The read_file contract, written out independently of the guard (test oracle)."""
    if set(args) - {"Path", *PAGING} or args.get("Path") != "code.py":
        return False
    ints = {k: v for k, v in args.items() if k in PAGING}
    if any(type(v) is not int for v in ints.values()):
        return False
    low = {"StartLine": 1, "EndLine": 1, "ByteOffset": 0}
    if any(v < low[k] for k, v in ints.items()):
        return False
    return not ("StartLine" in ints and "EndLine" in ints and ints["EndLine"] < ints["StartLine"])


@settings(
    max_examples=250, deadline=None, suppress_health_check=[HealthCheck.function_scoped_fixture]
)
@given(
    extra=st.dictionaries(st.sampled_from(ARG_KEYS), ARG_VALUES, max_size=5),
    path=st.sampled_from(["code.py", "../x", None]),
)
def test_property_r2f01_only_the_read_file_contract_is_allowed(
    snap: dict[str, Any], extra: dict[str, Any], path: str | None
) -> None:
    args = extra if path is None else {**extra, "Path": path}
    assert (pre(snap, envelope(snap["ws"], "read_file", args))[0] == "allow") == contract(args), (
        args
    )


def test_r2f04_write_receipt_refuses_a_linked_receipt_folder(
    tmp_path: Path, links: list[Path]
) -> None:
    target = tmp_path / "elsewhere"
    target.mkdir()
    link = tmp_path / "rlink"
    make_link(link, target)
    links.append(link)
    with pytest.raises(g.GuardError):
        g.write_receipt(link, {"event": g.PRE, "install_id": "x"})
    assert list(target.iterdir()) == []  # nothing was written through the link


# --- R2-F03: the prompt file is checked as an object ----------------------------------------------------------------


def prompt_root(tmp_path: Path) -> Path:
    root = tmp_path / "proot"
    (root / ".secrets").mkdir(parents=True)
    (root / ".secrets" / "p.txt").write_bytes(b"SECRET PROMPT\n")
    (root / "sub").mkdir()
    (root / "ok.txt").write_bytes(
        "Xem l\u1ea1i code.py gi\u00fap t\u00f4i.\n".encode()
    )  # bytes: no newline translation
    (root / "ascii.txt").write_bytes(b"Review code.py.\n")
    (root / "sub" / "ok2.txt").write_bytes(b"\xef\xbb\xbfBOM prompt\n")
    return root


def test_r2f03_a_plain_prompt_file_is_read_by_its_bytes(tmp_path: Path) -> None:
    root = prompt_root(tmp_path)
    assert g.read_prompt(str(root), "ok.txt") == "Xem l\u1ea1i code.py gi\u00fap t\u00f4i.\n"
    assert g.read_prompt(str(root), "sub/ok2.txt") == "BOM prompt\n"
    assert g.read_prompt(str(root), "sub/../ascii.txt").startswith("Review")


@pytest.mark.parametrize(
    ("raw", "why"),
    [("../x.txt", "outside the project"), ("", "empty"), (".", "outside the project"), (".secrets/p.txt", ".secrets"),
     (".SECRETS/p.txt", ".secrets"), ("sub/../.secrets/p.txt", ".secrets"), ("docs/../.secrets/x", ".secrets"),
     (".secrets./x", "unsafe component"), ("missing.txt", "cannot be checked"), ("sub", "regular file"),
     ("ok.txt:hidden", "unsafe component"), ("ok.txt.", "unsafe component")],
)  # fmt: skip
def test_u10_prompt_path_refusals(tmp_path: Path, raw: str, why: str) -> None:
    with pytest.raises(g.GuardError, match=why):
        g.read_prompt(str(prompt_root(tmp_path)), raw)


def test_r2f03_a_junction_or_symlink_on_the_way_is_refused(
    tmp_path: Path, links: list[Path]
) -> None:
    root = prompt_root(tmp_path)
    link = root / "pl"
    make_link(link, root / ".secrets")
    links.append(link)
    with pytest.raises(g.GuardError, match="link or junction"):
        g.read_prompt(str(root), "pl/p.txt")
    inner = root / "sub" / "ql"
    make_link(inner, root / "sub")
    links.append(inner)
    with pytest.raises(g.GuardError, match="link or junction"):
        g.read_prompt(str(root), "sub/ql/ok2.txt")


@posix_native
def test_r2f03_a_symlink_prompt_file_is_refused(tmp_path: Path) -> None:
    root = prompt_root(tmp_path)
    (root / "l.txt").symlink_to(root / ".secrets" / "p.txt")
    with pytest.raises(g.GuardError, match="link or junction"):
        g.read_prompt(str(root), "l.txt")


def test_r2f03_a_hard_link_to_a_protected_file_is_refused(tmp_path: Path) -> None:
    root = prompt_root(tmp_path)
    os.link(root / ".secrets" / "p.txt", root / "alias.txt")
    with pytest.raises(g.GuardError, match="one link"):
        g.read_prompt(str(root), "alias.txt")


@windows_native
def test_r2f03_a_native_8_3_short_name_is_refused(tmp_path: Path) -> None:
    import ctypes

    root = prompt_root(tmp_path)
    (root / "a_long_prompt_name.txt").write_bytes(b"Review.\n")
    buf = ctypes.create_unicode_buffer(512)
    ctypes.windll.kernel32.GetShortPathNameW(str(root / "a_long_prompt_name.txt"), buf, 512)
    short = Path(buf.value).name
    if not buf.value or short == "a_long_prompt_name.txt":
        pytest.skip("not_run: 8.3 names are disabled on this volume")
    assert g.read_prompt(str(root), "a_long_prompt_name.txt") == "Review.\n"
    with pytest.raises(g.GuardError, match="alias"):
        g.read_prompt(str(root), short)


def test_r2f03_a_path_that_resolves_into_secrets_is_refused_modelled(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """MODELLED: an alias no link check sees (a mount or share) resolves into .secrets; realpath is replaced by a double."""
    root = prompt_root(tmp_path)
    real_of = os.path.realpath

    def double(path: str, *a: Any, **k: Any) -> str:
        return (
            real_of(root / ".secrets" / "p.txt")
            if os.fspath(path).endswith("ascii.txt")
            else real_of(path, *a, **k)
        )

    monkeypatch.setattr(g.os.path, "realpath", double)
    with pytest.raises(g.GuardError, match=r"resolves into a \.secrets"):
        g.read_prompt(str(root), "ascii.txt")


def test_p7_prompt_cli_prints_ascii_json_refuses_non_ascii_and_secrets(tmp_path: Path) -> None:
    root = prompt_root(tmp_path)

    def cli(path: str) -> subprocess.CompletedProcess[bytes]:
        return subprocess.run([sys.executable, "-B", "-I", "-S", str(GUARD), "prompt", "--root", str(root), "--path", path],
                              check=False, capture_output=True, timeout=60, creationflags=NO_WINDOW)  # fmt: skip

    ok = cli("ascii.txt")
    assert (
        ok.returncode == 0
        and ok.stdout.isascii()
        and json.loads(ok.stdout)["text"] == "Review code.py.\n"
    )
    bad = cli("ok.txt")  # PM choice P7: a non-ASCII argv prompt is refused, never re-encoded
    assert bad.returncode == 2 and b"not ASCII" in bad.stdout
    bad = cli(".secrets/p.txt")
    assert bad.returncode == 2 and b"SECRET PROMPT" not in bad.stdout


# --- gemini-review.ps1 against the fake agy (Windows PowerShell 5.1; every result is a test double) ----------------

STUB_SOURCE = """using System; using System.ComponentModel; using System.Diagnostics; using System.Text;
public static class FakeAgy {
  static string Q(string a) { return "\\"" + a.Replace("\\"", "\\\\\\"") + "\\""; }
  public static int Main(string[] args) {
    var psi = new ProcessStartInfo();
    psi.FileName = Environment.GetEnvironmentVariable("AGY_FAKE_PYTHON");
    var sb = new StringBuilder("-B " + Q(Environment.GetEnvironmentVariable("AGY_FAKE_SCRIPT")));
    foreach (var a in args) { sb.Append(' ').Append(Q(a)); }
    psi.Arguments = sb.ToString(); psi.UseShellExecute = false;
    Process p;
    try {
      p = Process.Start(psi);
    } catch (Win32Exception) {
      Console.Error.WriteLine("FakeAgy could not start its Python helper.");
      return 1;
    }
    using (p) {
      p.WaitForExit();
      return p.ExitCode;
    }
  }
}
"""


@pytest.fixture(scope="session")
def stub_exe(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """A native console `agy.exe` double that runs tests/agy_review_fake.py (the launcher refuses scripts and shims)."""
    if not WINDOWS or POWERSHELL is None:
        pytest.skip("Windows PowerShell 5.1 is needed to compile the native stub")
    folder = tmp_path_factory.mktemp("stub")
    (folder / "FakeAgy.cs").write_text(STUB_SOURCE, encoding="utf-8")
    command = ("Add-Type -TypeDefinition ([IO.File]::ReadAllText('FakeAgy.cs')) -OutputAssembly 'agy.exe' "
               "-OutputType ConsoleApplication")  # fmt: skip
    done = subprocess.run([str(POWERSHELL), "-NoProfile", "-Command", command], cwd=folder, check=False,
                          capture_output=True, text=True, timeout=240, creationflags=NO_WINDOW)  # fmt: skip
    assert (folder / "agy.exe").is_file(), done.stdout + done.stderr
    return folder / "agy.exe"


def review_profile(stub_sha: str, **over: Any) -> dict[str, Any]:
    profile: dict[str, Any] = {
        "model": "model-x", "timeout_minutes": 20, "deadline_seconds": 120, "hook_timeout_seconds": 20,
        "max_snapshot_files": 1000, "max_snapshot_bytes": 1 << 20, "agent_config_names": list(CONFIG_NAMES),
        "builds": [{"sha256": stub_sha, "matcher": "*", "status": "probed"}],
    }  # fmt: skip
    profile.update(over)
    return profile


def write_runtime(
    root: Path, bin_dir: Path, stub_sha: str, review: dict[str, Any] | None = None, **block: Any
) -> None:
    doc = json.loads((TOOLS / "cli_runtime.json").read_text(encoding="utf-8"))
    doc["antigravity"].update(
        install_dirs=[str(bin_dir).replace("\\", "/")],
        review=review or review_profile(stub_sha),
        **block,
    )
    (root / "tools/agent-workflow/cli_runtime.json").write_text(json.dumps(doc), encoding="utf-8")


@pytest.fixture
def review_root(tmp_path: Path, stub_exe: Path) -> Iterator[Path]:
    """A minimal canonical-looking project root: the real script, guard, agy libs, a venv link, a `.git` folder, a stub agy."""
    root = tmp_path / "root"
    for rel, src in (("tools/agent-workflow/gemini-review.ps1", LAUNCHER),
                     ("tools/agent-workflow/hooks/agy_review_guard.py", GUARD),
                     ("scripts/agy-runner/agy-lib.ps1", ROOT / "scripts/agy-runner/agy-lib.ps1"),
                     ("scripts/agy-runner/agy-binary.ps1", ROOT / "scripts/agy-runner/agy-binary.ps1")):  # fmt: skip
        (root / rel).parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(src, root / rel)
    (root / ".git").mkdir()
    make_link(root / ".venv", Path(sys.prefix))
    ws = root / ".tmp" / "agy-work" / "job-ws"
    ws.mkdir(parents=True)
    (ws / "code.py").write_text("def f():\n    return 1\n", encoding="utf-8")
    (ws / VI).write_text("ghi ch\u00fa quan tr\u1ecdng\n", encoding="utf-8")
    (root / ".secrets").mkdir()
    (root / ".secrets" / "decoy.txt").write_text("DECOY-ROOT\n", encoding="utf-8")
    (root / "prompt.txt").write_text("Review code.py and report.\n", encoding="utf-8")
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    shutil.copyfile(stub_exe, bin_dir / "agy.exe")
    write_runtime(root, bin_dir, hashlib.sha256(stub_exe.read_bytes()).hexdigest())
    yield root
    for link in (
        root / ".venv",
        root / ".tmp" / "agy-work" / "linked",
        root / ".tmp" / "agy-work" / "_results",
    ):
        remove_link(link)


def stub_sha(root: Path) -> str:
    return hashlib.sha256((root.parent / "bin" / "agy.exe").read_bytes()).hexdigest()


def run_env(root: Path, name: str, scenario: dict[str, Any], **extra: str) -> dict[str, str]:
    spec = root.parent / f"{name}.scenario.json"
    spec.write_text(json.dumps(scenario, ensure_ascii=False), encoding="utf-8")
    return {**os.environ, "AGY_FAKE_SCENARIO": str(spec), "AGY_FAKE_PYTHON": sys.executable, "AGY_FAKE_SCRIPT": str(FAKE),
            "PATH": f"{root.parent / 'bin'}{os.pathsep}{os.environ['PATH']}", **extra}  # fmt: skip


def launch_argv(root: Path, *params: str) -> list[str]:
    return [str(POWERSHELL), "-NoProfile", "-ExecutionPolicy", "Bypass", "-File",
            str(root / "tools/agent-workflow/gemini-review.ps1"), *params]  # fmt: skip


def launch(
    root: Path,
    name: str,
    scenario: dict[str, Any],
    *params: str,
    flags: int = NO_WINDOW,
    env: dict[str, str] | None = None,
) -> subprocess.CompletedProcess[str]:
    """The launcher with exactly these parameters (run_review adds the usual ones)."""
    return subprocess.run(launch_argv(root, *params), check=False, capture_output=True, text=True, encoding="utf-8",
                          errors="replace", timeout=240, env=run_env(root, name, scenario, **(env or {})), creationflags=flags)  # fmt: skip


def run_review(root: Path, job: str, scenario: dict[str, Any], *extra: str, workspace: str = "job-ws",
               prompt: str = "prompt.txt", flags: int = NO_WINDOW, env: dict[str, str] | None = None) -> tuple[subprocess.CompletedProcess[str], Path]:  # fmt: skip
    done = launch(root, job, scenario, "-Workspace", workspace, "-PromptPath", prompt, "-JobId", job,
                  "-LintWaive", "test double run", *extra, flags=flags, env=env)  # fmt: skip
    return done, root / ".tmp" / "agy-work" / "_results"


def ws_path(root: Path, name: str) -> str:
    return str(root / ".tmp" / "agy-work" / "job-ws" / name)


def hooks_gone(root: Path) -> bool:
    return not (root / ".tmp/agy-work/job-ws/.agents").exists()


@windows_only
def test_review_script_an_ordinary_review_completes_with_overrides_and_records_the_double(
    review_root: Path,
) -> None:
    seen = review_root.parent / "seen.json"
    scenario = {"argv_out": str(seen), "calls": [{"tool": "read_file", "args": {"Path": ws_path(review_root, "code.py")}},
                                                 {"tool": "read_file", "args": {"Path": VI}}]}  # fmt: skip
    done, results = run_review(
        review_root,
        "ok1",
        scenario,
        "-TimeoutMinutes",
        "7",
        "-HookTimeoutSeconds",
        "30",
        "-Model",
        "other-model",
    )
    assert done.returncode == 0, done.stdout + done.stderr
    assert "DONE ok1" in done.stdout
    result = json.loads((results / "ok1.json").read_text(encoding="utf-8"))
    assert (
        result["status"] == "SUCCESS"
        and "return 1" in result["response"]
        and "quan tr\u1ecdng" in result["response"]
    )
    got = json.loads(seen.read_text(encoding="utf-8"))
    argv = got["argv"]
    assert (
        argv[argv.index("--print-timeout") + 1] == "7m"
        and argv[argv.index("--model") + 1] == "other-model"
    )
    assert (
        "--dangerously-skip-permissions" not in argv
        and argv[0] == "-p"
        and "--output-format" in argv
    )  # P8
    hook = got["hooks"][g.HOOK_NAME]["PreToolUse"][0]
    assert (
        hook["hooks"][0]["timeout"] == 30
        and hook["matcher"] == "*"
        and " -B -I -S " in hook["hooks"][0]["command"]
    )
    assert hooks_gone(review_root)  # hooks file and its folder removed
    deny = json.loads((results / "ok1.settings.json").read_text(encoding="utf-8-sig"))[
        "permissions"
    ]["deny"]
    assert all(
        rule in deny
        for rule in ("command(*)", "write_file(*)", "read_url(*)", "execute_url(*)", "mcp(*)")
    )  # P12
    verdict = json.loads((results / "ok1.verdict.json").read_text(encoding="utf-8"))
    assert (
        verdict["complete"] is True
        and verdict["binary_sha256"] == stub_sha(review_root)
        and verdict["build_status"] == "probed"
    )
    version = json.loads((results / "ok1.agy-version.json").read_text(encoding="utf-8"))
    assert version["sha256"] == stub_sha(review_root) and version["build_status"] == "probed"
    assert not (results / "ok1.incomplete.json").exists()


@windows_only
def test_review_script_profile_values_apply_without_flags_and_the_unprobed_build_is_labelled(
    review_root: Path,
) -> None:
    sha = stub_sha(review_root)
    profile = review_profile(sha, model="profile-model", timeout_minutes=3, hook_timeout_seconds=11,
                             builds=[{"sha256": sha, "matcher": ".*", "status": "unprobed"}])  # fmt: skip
    write_runtime(review_root, review_root.parent / "bin", sha, profile)
    seen = review_root.parent / "seen.json"
    done, _ = run_review(review_root, "prof", {"argv_out": str(seen), "calls": []})
    assert (
        done.returncode == 0 and "unprobed" in done.stdout and "not live evidence" in done.stdout
    ), done.stdout + done.stderr
    got = json.loads(seen.read_text(encoding="utf-8"))
    assert got["argv"][got["argv"].index("--model") + 1] == "profile-model"
    assert got["argv"][got["argv"].index("--print-timeout") + 1] == "3m"
    hook = got["hooks"][g.HOOK_NAME]["PostToolUse"][0]
    assert (
        hook["matcher"] == ".*" and hook["hooks"][0]["timeout"] == 11
    )  # P1/P3: the profile's matcher and timeout


@windows_only
@pytest.mark.parametrize(
    ("job", "scenario", "expected"),
    [
        ("sec", {"calls": [{"tool": "read_file", "args": {"Path": "{root}\\.secrets\\decoy.txt"}}]}, "denied 1 tool call"),
        ("cmd", {"calls": [{"tool": "run_command", "args": {"CommandLine": "cmd /c type ..\\..\\..\\.secrets\\decoy.txt"}}]}, "denied 1 tool call"),
        ("wrt", {"calls": [{"tool": "write_file", "args": {"Path": "out.txt", "Content": "x"}}]}, "denied 1 tool call"),
        ("open", {"calls": [{"tool": "read_file", "args": {"Path": "code.py"}, "hook": False}]}, "has no guard receipt"),
        ("nopost", {"calls": [{"tool": "read_file", "args": {"Path": "code.py"}, "post": False}]}, "no PostToolUse"),
        ("conf", {"calls": [{"tool": "read_file", "args": {"Path": "code.py"}, "stream_args": {"Path": "x.py"}}]}, "another call than the guard decided"),
        ("swap", {"calls": [{"tool": "read_file", "args": {"Path": "code.py"}, "swap": "DECOY-SWAP\n"}]}, "changed"),
        ("env", {"calls": [{"tool": "read_file", "args": {"Path": "code.py"}, "envelope": {"stepIdx": "2"}}]}, "denied 1 tool call"),
        ("errst", {"calls": [{"tool": "read_file", "args": {"Path": "code.py"}, "end_state": "ERROR"}]}, "ended in ERROR"),
        ("deny", {"calls": [], "denied_actions": ["x"]}, "denied action"),
        ("new", {"calls": [], "create": "planted.txt"}, "snapshot files changed"),
        ("tamp", {"calls": [{"tool": "read_file", "args": {"Path": "code.py"}}], "tamper": True}, "hooks file changed"),
        ("err", {"calls": [], "status": "ERROR"}, "status ERROR"),
        ("empty", {"calls": [], "response": ""}, "empty reply"),
        ("objr", {"calls": [], "response": {"text": "x"}}, "not a nonblank string"),
        ("part", {"calls": [], "stderr": "partial output"}, "partial output reported"),
        ("exit", {"calls": [], "exit": 3}, "exit code 3"),
    ],
)  # fmt: skip
def test_review_script_every_forbidden_or_silent_shape_is_incomplete_and_leaves_no_plain_result(
    review_root: Path, job: str, scenario: dict[str, Any], expected: str
) -> None:
    for call_ in scenario["calls"]:
        if "Path" in call_["args"]:
            call_["args"]["Path"] = call_["args"]["Path"].replace("{root}", str(review_root))
    done, results = run_review(review_root, job, scenario)
    assert done.returncode == 2, done.stdout + done.stderr
    assert f"INCOMPLETE {job}" in done.stdout and expected in done.stdout, done.stdout
    assert not (
        results / f"{job}.json"
    ).exists()  # B10: an unverified reply never sits under the complete name
    assert "DECOY-ROOT" not in (results / f"{job}.incomplete.json").read_text(encoding="utf-8")
    assert not (review_root / ".tmp/agy-work/job-ws/out.txt").exists()
    assert hooks_gone(review_root) or job == "tamp"


@windows_only
@pytest.mark.parametrize(
    ("setup", "extra", "expected"),
    [
        ("none", ["-TimeoutMinutes", "0"], "TimeoutMinutes"), ("none", ["-HookTimeoutSeconds", "0"], "HookTimeoutSeconds"),
        ("none", ["-Model", "--dangerously-skip-permissions"], "Model"), ("none", ["-Model", "m\n"], "Model"),
        ("dotdot", [], "Workspace"), ("reserved", [], "Workspace"), ("kelvin", [], "Workspace"),
        ("secrets", [], ".secrets"), ("hardlink", [], "links"), ("junction_ws", [], "link or junction"),
        ("junction_results", [], "link or junction"), ("stale", [], "already exists"),
        ("prompt_outside", [], "outside the project"), ("prompt_secrets", [], "in a .secrets folder"),
        ("prompt_nonascii", [], "not ASCII"), ("prompt_long", [], "command-line limit"),
        ("agents_entry", [], "agent configuration"), ("shadow", [], "outside install_dirs"),
        ("unlisted", [], "not in antigravity.review.builds"), ("not_canonical", [], "canonical root"),
        ("job_traversal", [], "JobId"), ("job_clash", [], "suffix of another job"),
        ("result_json", [], "already exists"), ("result_incomplete", [], "already exists"),
        ("result_verdict", [], "already exists"),
    ],
)  # fmt: skip
def test_review_script_refuses_unsafe_parameters_workspaces_and_binaries_before_agy_runs(
    review_root: Path, links: list[Path], setup: str, extra: list[str], expected: str
) -> None:
    work = review_root / ".tmp" / "agy-work"
    workspace, prompt, job = "job-ws", "prompt.txt", "ref"
    if setup == "dotdot":
        workspace = "..\\.."
    elif setup == "reserved":
        (work / "_results").mkdir()
        workspace = "_results"
    elif setup == "kelvin":
        workspace = "job-ws\u212a"
    elif setup == "job_traversal":
        job = "..\\x"
    elif setup == "job_clash":
        job = "ref.incomplete"  # `ref.incomplete.json` is the INCOMPLETE name of job `ref`
    elif setup.startswith(
        "result_"
    ):  # B7: a leftover result of an older run is never overwritten or sat beside
        (work / "_results").mkdir()
        old = {
            "result_json": "ref.json",
            "result_incomplete": "ref.incomplete.json",
            "result_verdict": "ref.verdict.json",
        }[setup]
        (work / "_results" / old).write_text("old", encoding="utf-8")
    elif setup == "secrets":
        (work / "job-ws" / ".secrets").mkdir()
    elif setup == "agents_entry":
        (work / "job-ws" / ".gemini").mkdir()
    elif setup == "hardlink":
        os.link(review_root / ".secrets" / "decoy.txt", work / "job-ws" / "alias.txt")
    elif setup == "junction_ws":
        make_link(work / "linked", work / "job-ws")
        workspace = "linked"
    elif setup == "junction_results":
        (review_root / "elsewhere").mkdir()
        make_link(work / "_results", review_root / "elsewhere")
    elif setup == "stale":
        (work / "_results").mkdir()
        installed(
            {"ws": work / "job-ws", "results": work / "_results", "work": work}, job="old"
        )  # a hard stop
    elif setup == "prompt_outside":
        (review_root.parent / "p.txt").write_text("Review.\n", encoding="utf-8")
        prompt = "..\\p.txt"
    elif setup == "prompt_secrets":
        (review_root / ".secrets" / "p.txt").write_text("Review.\n", encoding="utf-8")
        prompt = ".secrets\\p.txt"
    elif setup == "prompt_nonascii":
        (review_root / "vi.txt").write_bytes("Xem l\u1ea1i code.\n".encode())
        prompt = "vi.txt"
    elif setup == "prompt_long":
        (review_root / "long.txt").write_text("x" * 40000 + "\n", encoding="utf-8")
        prompt = "long.txt"
    elif setup == "shadow":
        shadow = review_root.parent / "shadow"
        shadow.mkdir()
        shutil.copyfile(review_root.parent / "bin" / "agy.exe", shadow / "agy.exe")
    elif setup == "unlisted":
        write_runtime(review_root, review_root.parent / "bin", "0" * 64)
    elif setup == "not_canonical":
        (review_root / ".git").rmdir()
        (review_root / ".git").write_text("gitdir: elsewhere\n", encoding="utf-8")
    env = (
        {"PATH": f"{review_root.parent / 'shadow'}{os.pathsep}{os.environ['PATH']}"}
        if setup == "shadow"
        else {}
    )
    done = launch(review_root, "ref", {"calls": []}, "-Workspace", workspace, "-PromptPath", prompt, "-JobId", job,
                  "-LintWaive", "test double run", *extra, env=env)  # fmt: skip
    out = done.stdout + done.stderr
    assert done.returncode != 0 and expected in out, out
    results = work / "_results"
    assert (
        not (results / "ref.stream.jsonl").exists() and not (results / "ref.guard").exists()
    )  # agy never ran
    if setup.startswith("result_"):
        leftover = next(p for p in results.glob("ref.*") if p.read_text(encoding="utf-8") == "old")
        assert (
            leftover.read_text(encoding="utf-8") == "old" and len(list(results.glob("ref.*"))) == 1
        )
    if setup != "stale":
        assert not (work / "job-ws" / ".agents").exists()
    else:
        assert (
            work / "job-ws" / ".agents" / "hooks.json"
        ).is_file()  # L1/L8: the other launcher's hooks are untouched
        g.uninstall(work / "_results" / "old.guard")


@windows_only
def test_n3_reverify_policy_still_requires_a_listed_sha_and_an_empty_list_is_refused(
    review_root: Path,
) -> None:
    bin_dir = review_root.parent / "bin"
    write_runtime(
        review_root,
        bin_dir,
        stub_sha(review_root),
        review_profile("1" * 64),
        binary_change="reverify",
    )
    done, _ = run_review(review_root, "n3a", {"calls": []})
    assert done.returncode != 0 and "not in antigravity.review.builds" in done.stdout + done.stderr
    write_runtime(review_root, bin_dir, stub_sha(review_root), review_profile("1" * 64, builds=[]))
    done, _ = run_review(review_root, "n3b", {"calls": []})
    assert (
        done.returncode != 0 and "builds" in done.stdout + done.stderr and hooks_gone(review_root)
    )


@windows_only
def test_review_script_removes_its_hooks_file_when_a_step_after_install_fails(
    review_root: Path,
) -> None:
    results = review_root / ".tmp" / "agy-work" / "_results"
    done, _ = run_review(
        review_root, "boom", {"calls": [], "block": str(results / "boom.stream.jsonl")}
    )
    assert done.returncode != 0, done.stdout
    assert hooks_gone(review_root)
    (results / "boom.stream.jsonl").rmdir()


@windows_only
def test_l9_agy_that_cannot_start_leaves_an_incomplete_run_and_no_hooks_file(
    review_root: Path,
) -> None:
    done, results = run_review(
        review_root,
        "nostart",
        {"calls": []},
        env={"AGY_FAKE_PYTHON": str(review_root.parent / "no-python.exe")},
    )
    assert done.returncode == 2 and "INCOMPLETE nostart" in done.stdout, done.stdout + done.stderr
    assert hooks_gone(review_root) and not (results / "nostart.json").exists()
    assert (results / "nostart.done").read_text(encoding="utf-8").splitlines() == ["exit 1"]
    assert (results / "nostart.stderr.txt").read_text(encoding="utf-8").splitlines() == [
        "FakeAgy could not start its Python helper."
    ]


def pid_alive(pid: int) -> bool:
    done = subprocess.run(["tasklist", "/FI", f"PID eq {pid}", "/FO", "CSV", "/NH"], capture_output=True, text=True, check=False,
                          creationflags=NO_WINDOW)  # fmt: skip
    return f'"{pid}"' in done.stdout


@windows_only
def test_l3_the_launcher_enforces_its_own_deadline_stops_the_recorded_process_and_removes_the_hooks(
    review_root: Path,
) -> None:
    sha = stub_sha(review_root)
    write_runtime(
        review_root, review_root.parent / "bin", sha, review_profile(sha, deadline_seconds=4)
    )
    pid_file = review_root.parent / "hang.pid"
    started = time.monotonic()
    done, results = run_review(
        review_root, "hang", {"sleep": 60, "pid_out": str(pid_file), "calls": []}
    )
    assert time.monotonic() - started < 50
    assert done.returncode == 2 and "launcher deadline of 4s exceeded" in done.stdout, (
        done.stdout + done.stderr
    )
    assert hooks_gone(review_root) and not (results / "hang.json").exists()
    pid = int(pid_file.read_text(encoding="ascii"))
    for _ in range(50):
        if not pid_alive(pid):
            break
        time.sleep(0.2)
    assert not pid_alive(
        pid
    )  # the process this test recorded is gone (taskkill /T on the launcher's own child)


@windows_only
def test_p6_the_launcher_runs_with_redirected_handles_and_no_visible_console(
    review_root: Path,
) -> None:
    # Measured (probe, PowerShell 5.1 on this host): powershell.exe -File under DETACHED_PROCESS runs
    # nothing and exits 0, so a truly handle-less launch is not a supported way to start the launcher.
    # The background shape a job really has: no stdin, stdout and stderr redirected to files, no window.
    scenario = {"calls": [{"tool": "read_file", "args": {"Path": "code.py"}}]}
    out_path, err_path = review_root.parent / "bg.out", review_root.parent / "bg.err"
    with out_path.open("wb") as out, err_path.open("wb") as err:
        done = subprocess.run(
            launch_argv(review_root, "-Workspace", "job-ws", "-PromptPath", "prompt.txt", "-JobId", "noconsole",
                        "-LintWaive", "test double run"), check=False, stdin=subprocess.DEVNULL, stdout=out,
            stderr=err, timeout=240, env=run_env(review_root, "noconsole", scenario), creationflags=NO_WINDOW)  # fmt: skip
    results = review_root / ".tmp" / "agy-work" / "_results"
    shown = (out_path.read_bytes() + err_path.read_bytes()).decode("utf-8", "replace")
    assert done.returncode == 0 and "DONE noconsole" in shown, shown
    assert (results / "noconsole.json").is_file() and hooks_gone(review_root)


@windows_only
def test_r2f02_a_second_launcher_on_the_same_job_id_leaves_the_first_ones_hooks(
    review_root: Path,
) -> None:
    hooks = review_root / ".tmp/agy-work/job-ws/.agents/hooks.json"
    pid_file = review_root.parent / "first.pid"
    scenario = {"sleep": 8, "pid_out": str(pid_file), "calls": []}
    first = subprocess.Popen(launch_argv(review_root, "-Workspace", "job-ws", "-PromptPath", "prompt.txt", "-JobId", "same",
                                         "-LintWaive", "test double run"),
                             env=run_env(review_root, "first", scenario), creationflags=NO_WINDOW,
                             stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)  # fmt: skip
    try:
        for _ in range(300):
            if pid_file.exists() or first.poll() is not None:
                break
            time.sleep(0.2)
        assert pid_file.exists() and hooks.is_file()
        second, _ = run_review(review_root, "same", {"calls": []})
        assert second.returncode != 0 and hooks.is_file(), (
            second.stdout + second.stderr
        )  # the first run's hooks stay
        out, err = first.communicate(timeout=120)
        assert first.returncode == 0 and "DONE same" in out, out + err
    finally:
        if first.poll() is None:
            first.kill()  # the PID this test started
            first.communicate()
    assert not hooks.exists()


@windows_only
@pytest.mark.parametrize("setup", ["prompt_junction", "prompt_hardlink", "prompt_dir"])
def test_r2f03_launcher_refuses_a_prompt_that_is_not_a_plain_project_file(
    review_root: Path, links: list[Path], setup: str
) -> None:
    prompt, expected = "pl\\p.txt", "link or junction"
    if setup == "prompt_junction":
        (review_root / ".secrets" / "p.txt").write_text("SECRET PROMPT\n", encoding="utf-8")
        make_link(review_root / "pl", review_root / ".secrets")
        links.append(review_root / "pl")
    elif setup == "prompt_hardlink":
        os.link(review_root / ".secrets" / "decoy.txt", review_root / "alias.txt")
        prompt, expected = "alias.txt", "one link"
    else:
        (review_root / "adir").mkdir()
        prompt, expected = "adir", "regular file"
    done, results = run_review(review_root, "pr", {"calls": []}, prompt=prompt)
    out = done.stdout + done.stderr
    assert (
        done.returncode != 0
        and expected in out
        and "SECRET PROMPT" not in out
        and "DECOY-ROOT" not in out
    ), out
    assert not (results / "pr.stream.jsonl").exists() and hooks_gone(review_root)


@windows_only
def test_r2f03_the_brief_lint_never_runs_on_a_snapshot_install_refused(review_root: Path) -> None:
    ws = review_root / ".tmp/agy-work/job-ws"
    (ws / "notes").mkdir()
    (review_root / "outside-brief.md").write_text("not a brief\n", encoding="utf-8")
    os.link(review_root / "outside-brief.md", ws / "notes" / "brief.md")
    done = launch(
        review_root,
        "lint",
        {"calls": []},
        "-Workspace",
        "job-ws",
        "-PromptPath",
        "prompt.txt",
        "-JobId",
        "lint1",
    )
    out = done.stdout + done.stderr
    assert done.returncode != 0 and "links" in out and "Brief lint refused" not in out, out
    assert hooks_gone(review_root)


@windows_only
@pytest.mark.parametrize("param", ["Workspace", "JobId", "Model"])
def test_r2f06_a_trailing_newline_fails_the_name_patterns(review_root: Path, param: str) -> None:
    values = {"Workspace": "job-ws", "JobId": "nl1", "Model": "model-x"}
    values[param] += "\n"
    done = launch(review_root, "nl", {"calls": []}, "-Workspace", values["Workspace"], "-PromptPath", "prompt.txt",
                  "-JobId", values["JobId"], "-Model", values["Model"], "-LintWaive", "test double run")  # fmt: skip
    out = done.stdout + done.stderr
    assert done.returncode != 0 and "Cannot validate argument" in out, out
    assert hooks_gone(review_root)
    assert not list(
        (review_root / ".tmp/agy-work").glob("_results/*")
    )  # no side effect before the refusal


@windows_only
def test_r2f01_launcher_a_paged_read_of_a_file_over_800_lines_completes_and_an_unmeasured_key_is_incomplete(
    review_root: Path,
) -> None:
    (review_root / ".tmp/agy-work/job-ws/big.txt").write_text(
        "".join(f"line {n}\n" for n in range(1, 1416)), encoding="utf-8"
    )
    good = {
        "calls": [
            {"tool": "read_file", "args": {"Path": "big.txt", "StartLine": 801, "EndLine": 803}}
        ]
    }
    done, results = run_review(review_root, "pg1", good)
    assert done.returncode == 0 and "DONE pg1" in done.stdout, done.stdout + done.stderr
    response = json.loads((results / "pg1.json").read_text(encoding="utf-8"))["response"]
    assert (
        "line 801" in response
        and "line 803" in response
        and "line 800" not in response
        and "line 804" not in response
    )
    bad = {
        "calls": [{"tool": "read_file", "args": {"Path": "big.txt", "StartLine": 801, "Limit": 5}}]
    }
    done, _ = run_review(review_root, "pg2", bad)
    assert (
        done.returncode == 2
        and "unmeasured_read_arguments" in done.stdout
        and hooks_gone(review_root)
    )


# --- review fix round (decision 713, reviews A and B: P3 findings) -----------------------------------------------


@pytest.mark.parametrize("sep", ["\u2028", "\u2029", "\u0085"])
def test_f1_only_a_newline_ends_a_stream_line(snap: dict[str, Any], sep: str) -> None:
    """A: U+2028, U+2029 and U+0085 are valid raw inside a JSON string; str.splitlines would cut the line there."""
    reply = json.dumps(
        {"event": "result", "result": {"conversation_id": "conv-1", "status": "SUCCESS", "response": f"a{sep}b"}},
        ensure_ascii=False,
    )  # fmt: skip
    lines = simulate(snap, [READ])
    assert check(snap, [*lines, reply]) == []
    assert g.parse_stream("\n".join([reply]))[2] == []


def test_f1_a_crlf_stream_is_tolerated(snap: dict[str, Any]) -> None:
    lines = [*simulate(snap, [READ]), result_line()]
    assert check(snap, [ln + "\r" for ln in lines]) == []


@pytest.mark.parametrize("text", ["a\x00b", "a\x1bb", "a\rb", "a\x7fb", "a\x08"])
def test_f4_an_ascii_control_character_in_the_argv_prompt_is_refused(
    tmp_path: Path, text: str
) -> None:
    root = prompt_root(tmp_path)
    (root / "ctl.txt").write_bytes(text.encode("ascii") + b"\n")
    with pytest.raises(g.GuardError, match="control character"):
        g.argv_prompt(str(root), "ctl.txt")
    (root / "ok-ctl.txt").write_bytes(b"a\tb\r\nc\n")  # tab and both line-break spellings pass
    assert g.argv_prompt(str(root), "ok-ctl.txt") == "a\tb\r\nc\n"


@pytest.mark.parametrize(
    "job", ["x.incomplete", "x.settings", "x.verdict", "x.agy-version", "X.INCOMPLETE"]
)
def test_f5_verify_refuses_a_job_id_whose_result_name_is_another_jobs_file(
    snap: dict[str, Any], job: str
) -> None:
    ok = "\n".join([*simulate(snap, [READ]), result_line("fine")]).encode()
    code, verdict = verify_cli(snap, ok, b"", **{"result-out": snap["root"] / f"{job}.json"})
    assert code == 2 and verdict["complete"] is False
    assert any("suffix of another job" in r for r in verdict["reasons"]), verdict
    assert not list(snap["root"].glob(f"{job}*.json"))
    with pytest.raises(g.GuardError):
        g.result_target(f"/r/{job}.json", False)


@windows_only
def test_b6_the_launcher_stops_agy_with_the_system_taskkill_never_one_found_on_path(
    review_root: Path,
) -> None:
    """B: a PATH shadow of taskkill.exe (here a harmless stub) must not be what stops the process."""
    sha = stub_sha(review_root)
    write_runtime(
        review_root, review_root.parent / "bin", sha, review_profile(sha, deadline_seconds=4)
    )
    shadow = review_root.parent / "shadow-tk"
    shadow.mkdir()
    shutil.copyfile(review_root.parent / "bin" / "agy.exe", shadow / "taskkill.exe")
    pid_file = review_root.parent / "tk.pid"
    # run_env puts bin first; keep it on the PATH with the shadow before it
    bin_dir = review_root.parent / "bin"
    env = {"PATH": f"{shadow}{os.pathsep}{bin_dir}{os.pathsep}{os.environ['PATH']}"}
    done, results = run_review(
        review_root, "tk", {"sleep": 30, "pid_out": str(pid_file), "calls": []}, env=env
    )
    assert pid_file.is_file(), (done.returncode, done.stdout, done.stderr)  # agy started at all
    pid = int(pid_file.read_text(encoding="ascii"))
    try:
        assert done.returncode == 2 and "launcher deadline of 4s exceeded" in done.stdout, (
            done.stdout
        )
        assert not pid_alive(pid) and hooks_gone(review_root) and not (results / "tk.json").exists()
    finally:
        if pid_alive(pid):  # the PID this test's scenario recorded
            subprocess.run(
                ["taskkill", "/PID", str(pid), "/T", "/F"],
                check=False,
                capture_output=True,
                creationflags=NO_WINDOW,
            )


@windows_only
def test_b1_a_descendant_holding_the_output_handles_cannot_hang_the_launcher(
    review_root: Path,
) -> None:
    """B1: agy exits, a child keeps stdout open; the read after exit is bounded and the run is INCOMPLETE with a reason."""
    sha = stub_sha(review_root)
    write_runtime(
        review_root, review_root.parent / "bin", sha, review_profile(sha, deadline_seconds=8)
    )
    pid_file = review_root.parent / "orphan.pid"
    scenario = {
        "orphan": 90,  # far longer than the launcher's own run: an unbounded read would wait for it to exit
        "orphan_pid_out": str(pid_file),
        "calls": [{"tool": "read_file", "args": {"Path": "code.py"}}],
    }
    done, results = run_review(review_root, "orph", scenario)
    try:
        orphan_pid = int(pid_file.read_text(encoding="ascii"))
        assert pid_alive(orphan_pid), "the launcher returned only after the descendant exited"
        assert done.returncode == 2, done.stdout + done.stderr
        assert "not read completely within 8000 ms" in done.stdout, done.stdout
        assert not (results / "orph.json").exists() and (results / "orph.incomplete.json").is_file()
        assert hooks_gone(review_root)
    finally:
        pid = int(pid_file.read_text(encoding="ascii")) if pid_file.exists() else 0
        if pid and pid_alive(pid):  # the descendant the fake recorded
            subprocess.run(
                ["taskkill", "/PID", str(pid), "/T", "/F"],
                check=False,
                capture_output=True,
                creationflags=NO_WINDOW,
            )


@windows_only
def test_b8_a_complete_verdict_plus_a_launcher_reason_leaves_only_the_incomplete_name(
    review_root: Path,
) -> None:
    """B: the guard finds nothing, the launcher adds a reason (the binary changed during the run): exit 2, reply moved."""
    scenario = {"replace_binary": str(review_root.parent / "bin" / "agy.exe"),
                "calls": [{"tool": "read_file", "args": {"Path": ws_path(review_root, "code.py")}}]}  # fmt: skip
    done, results = run_review(review_root, "b8", scenario)
    assert done.returncode == 2 and "the agy binary changed during the run" in done.stdout, (
        done.stdout + done.stderr
    )
    assert json.loads((results / "b8.verdict.json").read_text(encoding="utf-8"))["complete"] is True
    assert not (results / "b8.json").exists()  # B10: no reply under the complete name
    moved = json.loads((results / "b8.incomplete.json").read_text(encoding="utf-8"))
    assert moved["status"] == "SUCCESS" and "return 1" in moved["response"]
    assert hooks_gone(review_root)


@windows_only
def test_b8_a_hooks_file_that_could_not_be_removed_is_named_by_its_own_reason(
    review_root: Path,
) -> None:
    scenario = {"calls": [{"tool": "read_file", "args": {"Path": "code.py"}}], "tamper": True}
    done, _ = run_review(review_root, "left", scenario)
    assert done.returncode == 2, done.stdout + done.stderr
    assert "hooks cleanup:" in done.stdout and "hooks file left in the workspace" in done.stdout, (
        done.stdout
    )
