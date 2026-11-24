"""agy binary checks: scripts/agy-runner/agy-binary.ps1 against cli_binary.py on the same refusal cases.

The runner account does not run the project Python, so the checks exist twice (decisions 614, 647, 648). Each case here
is driven through both and must be refused (or accepted) by both. Fake files only: agy is never started, no scheduled
task, no CLI home is opened.
"""

from __future__ import annotations

import copy
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest

TOOLS = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(TOOLS))
from review_cases import REVIEW_BOUNDARY, REVIEW_MUTATIONS, REVIEW_OVERRIDE  # noqa: E402

import cli_binary as cbin  # noqa: E402

DRIVER = Path(__file__).with_name("agy_lib_driver.ps1")
POWERSHELL = shutil.which("powershell")
RUNTIME_FILE = TOOLS / "cli_runtime.json"

pytestmark = pytest.mark.skipif(
    sys.platform != "win32" or POWERSHELL is None, reason="Windows PowerShell 5.1 tooling"
)

NATIVE = b"MZ\x90\x00 fake native executable"


def drive(tmp_path: Path, **spec: Any) -> dict[str, Any]:
    spec_file = tmp_path / "spec.json"
    spec_file.write_text(json.dumps(spec), encoding="utf-8")
    assert POWERSHELL is not None
    done = subprocess.run(
        [
            POWERSHELL,
            "-NoProfile",
            "-ExecutionPolicy",
            "Bypass",
            "-File",
            str(DRIVER),
            "-InputJson",
            str(spec_file),
        ],
        capture_output=True,
        text=True,
        timeout=120,
        check=False,
    )
    assert done.returncode == 0, done.stderr
    return json.loads(done.stdout.strip().splitlines()[-1])  # type: ignore[no-any-return]


@pytest.fixture
def world(tmp_path: Path) -> dict[str, Path]:
    install = tmp_path / "install"
    install.mkdir()
    exe = install / "agy.exe"
    exe.write_bytes(NATIVE)
    work = tmp_path / "work"
    work.mkdir()
    return {"install": install, "exe": exe, "work": work, "tmp": tmp_path}


def identity(tmp: Path, w: dict[str, Path], **over: Any) -> dict[str, Any]:
    spec: dict[str, Any] = {
        "case": "binary_identity",
        "command": str(w["exe"]),
        "install_dirs": [str(w["install"])],
        "protected": [str(w["work"])],
        "search_dirs": [],
        "version": "installed",
    }
    spec.update(over)
    return drive(tmp, **spec)


def refused_by_python(
    w: dict[str, Path], path: Path, install: list[str], protected: list[Path]
) -> str | None:
    try:
        cbin.refuse_outside_install_dirs(path, install)
        cbin.refuse_link_components(path)
        cbin.refuse_shim(path)
        cbin.refuse_protected_location(path, protected)
    except cbin.BinaryError as error:
        return str(error)
    return None


def test_a_clean_binary_is_accepted_by_both_with_the_same_hash(world: dict[str, Path]) -> None:
    got = identity(world["tmp"], world)
    assert got["ok"], got["error"]
    assert got["value"]["sha256"] == cbin.sha256_file(world["exe"])
    assert (
        got["value"]["version"] == "unknown"
    )  # no version resource in a fake file; agy is never started
    assert refused_by_python(world, world["exe"], [str(world["install"])], [world["work"]]) is None


def test_outside_install_dirs_is_refused_by_both(world: dict[str, Path]) -> None:
    other = world["tmp"] / "elsewhere"
    other.mkdir()
    got = identity(world["tmp"], world, install_dirs=[str(other)])
    assert not got["ok"] and "outside install_dirs" in got["error"]
    assert "outside install_dirs" in str(
        refused_by_python(world, world["exe"], [str(other)], [world["work"]])
    )


def test_install_dir_comparison_ignores_case_in_both(world: dict[str, Path]) -> None:
    upper = str(world["install"]).upper()
    assert identity(world["tmp"], world, install_dirs=[upper])["ok"]
    assert refused_by_python(world, world["exe"], [upper], [world["work"]]) is None


def test_a_sibling_prefix_folder_is_not_inside_install_dirs(world: dict[str, Path]) -> None:
    sibling = world["tmp"] / "install-evil"
    sibling.mkdir()
    exe = sibling / "agy.exe"
    exe.write_bytes(NATIVE)
    got = identity(world["tmp"], world, command=str(exe))
    assert not got["ok"] and "outside install_dirs" in got["error"]
    assert "outside install_dirs" in str(
        refused_by_python(world, exe, [str(world["install"])], [world["work"]])
    )


@pytest.mark.parametrize("suffix", [".cmd", ".bat", ".ps1", ".vbs", ".sh"])
def test_shim_suffixes_are_refused_by_both(world: dict[str, Path], suffix: str) -> None:
    shim = world["install"] / f"agy{suffix}"
    shim.write_bytes(NATIVE)
    got = identity(world["tmp"], world, command=str(shim))
    assert not got["ok"] and "shim" in got["error"]
    assert "shim" in str(refused_by_python(world, shim, [str(world["install"])], [world["work"]]))


def test_a_script_with_a_shebang_named_exe_is_refused_by_both(world: dict[str, Path]) -> None:
    script = world["install"] / "wrapper.exe"
    script.write_bytes(b'#!/bin/sh\nexec real-agy "$@"\n')
    got = identity(world["tmp"], world, command=str(script))
    assert not got["ok"] and "#!" in got["error"]
    assert "#!" in str(refused_by_python(world, script, [str(world["install"])], [world["work"]]))


def test_a_junction_in_the_path_is_refused_by_both(world: dict[str, Path]) -> None:
    junction = world["tmp"] / "junction"
    done = subprocess.run(
        ["cmd", "/c", "mklink", "/J", str(junction), str(world["install"])],
        capture_output=True,
        text=True,
        check=False,
    )
    if done.returncode != 0:
        pytest.skip("host cannot create junctions")
    via = junction / "agy.exe"
    got = identity(world["tmp"], world, command=str(via), install_dirs=[str(junction)])
    assert not got["ok"] and "link or reparse point" in got["error"]
    assert "link" in str(refused_by_python(world, via, [str(junction)], [world["work"]]))


def test_a_binary_inside_a_writable_area_is_refused_by_both(world: dict[str, Path]) -> None:
    inside = world["work"] / "agy.exe"
    inside.write_bytes(NATIVE)
    got = identity(world["tmp"], world, command=str(inside), install_dirs=[str(world["work"])])
    assert not got["ok"] and "worker can write" in got["error"]
    assert "worker can write" in str(
        refused_by_python(world, inside, [str(world["work"])], [world["work"]])
    )


def test_a_writable_area_inside_the_binary_folder_is_refused_by_both(
    world: dict[str, Path],
) -> None:
    nested = world["install"] / "scratch"
    nested.mkdir()
    got = identity(world["tmp"], world, protected=[str(nested)])
    assert not got["ok"] and "worker can write" in got["error"]
    assert "worker can write" in str(
        refused_by_python(world, world["exe"], [str(world["install"])], [nested])
    )


def test_a_pinned_version_the_file_does_not_show_is_refused(world: dict[str, Path]) -> None:
    got = identity(world["tmp"], world, version="1.2.3")
    assert not got["ok"] and "pins 1.2.3" in got["error"]


def test_a_bare_name_is_searched_only_in_the_given_folders(world: dict[str, Path]) -> None:
    found = identity(world["tmp"], world, command="agy", search_dirs=[str(world["install"])])
    assert found["ok"], found["error"]
    missing = identity(world["tmp"], world, command="agy", search_dirs=[str(world["work"])])
    assert not missing["ok"] and "not found" in missing["error"]


def test_a_bare_name_resolves_the_native_exe_never_the_extensionless_file_or_a_shim_in_both(
    world: dict[str, Path],
) -> None:
    # F1 (647 fix round 1): the same candidate order in both twins. `agy` (no extension) and `agy.cmd` sit in the
    # folder next to `agy.exe`; only the native exe may be picked.
    (world["install"] / "agy").write_bytes(NATIVE)
    (world["install"] / "agy.cmd").write_bytes(b"@echo off\r\n")
    search = str(world["install"])
    got = identity(world["tmp"], world, command="agy", search_dirs=[search])
    assert got["ok"], got["error"]
    python_found = cbin.resolve_command(["agy"], search)[0]
    assert Path(got["value"]["path"]).resolve() == Path(python_found).resolve()
    assert Path(python_found).name.lower() == "agy.exe"


def test_a_folder_with_only_an_extensionless_file_and_shims_is_refused_by_both(
    world: dict[str, Path],
) -> None:
    only = world["tmp"] / "only-shims"
    only.mkdir()
    (only / "agy").write_bytes(NATIVE)
    (only / "agy.cmd").write_bytes(b"@echo off\r\n")
    got = identity(world["tmp"], world, command="agy", search_dirs=[str(only)])
    assert not got["ok"] and "not found" in got["error"]
    with pytest.raises(cbin.BinaryError, match="not found on PATH"):
        cbin.resolve_command(["agy"], str(only))


def test_a_bare_shim_name_is_refused_as_a_shim_by_both(world: dict[str, Path]) -> None:
    (world["install"] / "agy.cmd").write_bytes(b"@echo off\r\n")
    got = identity(world["tmp"], world, command="agy.cmd", search_dirs=[str(world["install"])])
    assert not got["ok"] and "shim" in got["error"]
    with pytest.raises(cbin.BinaryError, match="shim"):
        cbin.resolve_command(["agy.cmd"], str(world["install"]))


def test_a_relative_path_command_is_refused(world: dict[str, Path]) -> None:
    got = identity(world["tmp"], world, command="bin/agy.exe")
    assert not got["ok"] and "absolute path or a bare" in got["error"]


def test_an_empty_install_dirs_list_is_refused(world: dict[str, Path]) -> None:
    got = identity(world["tmp"], world, install_dirs=[])
    assert not got["ok"] and "install_dirs" in got["error"]


def test_the_stable_hash_matches_python(world: dict[str, Path]) -> None:
    got = drive(world["tmp"], case="binary_stable", path=str(world["exe"]))
    assert got["ok"] and got["value"] == cbin.stable_sha256(world["exe"])[0]


def test_a_swapped_file_fails_the_hash_comparison(world: dict[str, Path]) -> None:
    sha = cbin.sha256_file(world["exe"])
    assert drive(world["tmp"], case="binary_same", path=str(world["exe"]), sha256=sha)["ok"]
    world["exe"].write_bytes(NATIVE + b" swapped")
    got = drive(world["tmp"], case="binary_same", path=str(world["exe"]), sha256=sha)
    assert not got["ok"] and "changed since it was identified" in got["error"]


def write_record(path: Path, **fields: str) -> Path:
    path.write_text(json.dumps(fields), encoding="utf-8")
    return path


def test_refuse_policy_refuses_a_changed_binary_and_reverify_accepts_it(
    world: dict[str, Path],
) -> None:
    sha = cbin.sha256_file(world["exe"])
    record = write_record(
        world["tmp"] / "agy-install.json", local_sha256="0" * 64, global_sha256="1" * 64
    )
    refused = drive(
        world["tmp"], case="binary_change", sha256=sha, record=str(record), policy="refuse"
    )
    assert not refused["ok"] and "binary_change=refuse" in refused["error"]
    accepted = drive(
        world["tmp"], case="binary_change", sha256=sha, record=str(record), policy="reverify"
    )
    assert accepted["ok"] and accepted["value"]["changed"] is True


def test_an_unchanged_binary_passes_both_policies(world: dict[str, Path]) -> None:
    sha = cbin.sha256_file(world["exe"])
    record = write_record(
        world["tmp"] / "agy-install.json", local_sha256=sha, global_sha256="1" * 64
    )
    for policy in ("refuse", "reverify"):
        got = drive(
            world["tmp"], case="binary_change", sha256=sha, record=str(record), policy=policy
        )
        assert got["ok"] and got["value"]["changed"] is False


def test_no_record_refuses_under_refuse_and_proceeds_under_reverify(world: dict[str, Path]) -> None:
    sha = cbin.sha256_file(world["exe"])
    missing = str(world["tmp"] / "none.json")
    refused = drive(world["tmp"], case="binary_change", sha256=sha, record=missing, policy="refuse")
    assert not refused["ok"] and "no install record" in refused["error"]
    assert drive(world["tmp"], case="binary_change", sha256=sha, record=missing, policy="reverify")[
        "ok"
    ]


def test_the_operator_install_is_compared_against_the_global_hash(world: dict[str, Path]) -> None:
    sha = cbin.sha256_file(world["exe"])
    record = write_record(
        world["tmp"] / "agy-install.json", local_sha256="0" * 64, global_sha256=sha
    )
    got = drive(
        world["tmp"],
        case="binary_change",
        sha256=sha,
        record=str(record),
        policy="refuse",
        field="global_sha256",
    )
    assert got["ok"] and got["value"]["changed"] is False


def test_a_wrong_policy_or_a_corrupt_record_is_refused(world: dict[str, Path]) -> None:
    sha = cbin.sha256_file(world["exe"])
    record = write_record(world["tmp"] / "agy-install.json", local_sha256=sha)
    assert not drive(
        world["tmp"], case="binary_change", sha256=sha, record=str(record), policy="record"
    )["ok"]
    bad = write_record(world["tmp"] / "bad.json", local_sha256="not-a-hash")
    got = drive(world["tmp"], case="binary_change", sha256=sha, record=str(bad), policy="reverify")
    assert not got["ok"] and "no valid local_sha256" in got["error"]


def committed() -> dict[str, Any]:
    return json.loads(RUNTIME_FILE.read_text(encoding="utf-8"))  # type: ignore[no-any-return]


def runtime_result(tmp: Path, doc: dict[str, Any]) -> dict[str, Any]:
    target = tmp / "cli_runtime.json"
    target.write_text(json.dumps(doc), encoding="utf-8")
    return drive(tmp, case="binary_runtime", path=str(target))


def python_runtime(doc: dict[str, Any]) -> str | None:
    try:
        cbin.validate_block("antigravity", doc["antigravity"])
    except cbin.BinaryError as error:
        return str(error)
    return None


def test_the_committed_antigravity_block_loads_in_both(tmp_path: Path) -> None:
    doc = committed()
    got = runtime_result(tmp_path, doc)
    assert got["ok"], got["error"]
    assert got["value"]["account"] == doc["antigravity"]["account"] == "agy-runner"
    assert got["value"]["home"] == "default"
    assert got["value"]["binary_change"] == doc["antigravity"]["binary_change"]
    assert python_runtime(doc) is None


MUTATIONS = {
    "placeholder command": ("command", "<agy>"),
    "null command": ("command", None),
    "shim command": ("command", "agy.cmd"),
    "dash command": ("command", "-agy"),
    "explicit home": ("home", "C:/Users/someone/.gemini"),
    "home null": ("home", None),
    "wrong change policy": ("binary_change", "record"),
    "null change policy": ("binary_change", None),
    "bad account": ("account", "../agy-runner"),
    "bad version": ("version", "latest"),
    "empty install_dirs": ("install_dirs", []),
    "relative install dir": ("install_dirs", ["tools/agy"]),
    "dotdot install dir": ("install_dirs", ["C:/Tools/../agy"]),
    "placeholder install dir": ("install_dirs", ["<install folder>"]),
    "string install_dirs": ("install_dirs", "C:/Tools/agy"),
}


@pytest.mark.parametrize("label", sorted(MUTATIONS))
def test_an_invalid_antigravity_field_is_refused_by_both(tmp_path: Path, label: str) -> None:
    key, value = MUTATIONS[label]
    doc = copy.deepcopy(committed())
    doc["antigravity"][key] = value
    got = runtime_result(tmp_path, doc)
    assert not got["ok"], f"PowerShell accepted {label}"
    assert python_runtime(doc) is not None, f"Python accepted {label}"


@pytest.mark.parametrize(
    "key", ["command", "install_dirs", "account", "version", "home", "binary_change", "review"]
)
def test_a_missing_antigravity_field_is_refused_by_both(tmp_path: Path, key: str) -> None:
    doc = copy.deepcopy(committed())
    del doc["antigravity"][key]
    got = runtime_result(tmp_path, doc)
    assert not got["ok"] and f"missing field '{key}'" in got["error"]
    assert python_runtime(doc) is not None


def test_an_unknown_antigravity_key_or_block_is_refused_by_both(tmp_path: Path) -> None:
    doc = copy.deepcopy(committed())
    doc["antigravity"]["extra"] = "x"
    assert not runtime_result(tmp_path, doc)["ok"]
    assert python_runtime(doc) is not None
    short = copy.deepcopy(committed())
    del short["claude"]
    assert not runtime_result(tmp_path, short)["ok"]


def test_an_override_of_each_antigravity_field_is_accepted_by_both(tmp_path: Path) -> None:
    doc = copy.deepcopy(committed())
    doc["antigravity"].update(
        command="C:/Other/agy.exe",
        install_dirs=["C:/Other", "~/tools/agy"],
        account="other-runner",
        version="1.2.3",
        binary_change="refuse",
    )
    got = runtime_result(tmp_path, doc)
    assert got["ok"], got["error"]
    assert got["value"]["account"] == "other-runner" and got["value"]["version"] == "1.2.3"
    assert got["value"]["binary_change"] == "refuse"
    assert got["value"]["install_dirs"][0] == "C:\\Other"
    assert not got["value"]["install_dirs"][1].startswith("~")
    assert python_runtime(doc) is None


def test_the_committed_review_profile_loads_in_both_with_the_pinned_build() -> None:
    doc = committed()
    review = cbin.validate_block("antigravity", doc["antigravity"])["review"]
    assert review["model"] == "gemini-4-neon-high" and review["agent_config_names"][0] == ".agents"
    assert review["builds"] == doc["antigravity"]["review"]["builds"]
    assert (
        review["builds"][0]["status"] == "unprobed"
    )  # no live probe has run on this build (decision 713)


@pytest.mark.parametrize("label", sorted(REVIEW_MUTATIONS))
def test_an_invalid_review_field_is_refused_by_both(tmp_path: Path, label: str) -> None:
    key, value = REVIEW_MUTATIONS[label]
    doc = copy.deepcopy(committed())
    doc["antigravity"]["review"][key] = value
    assert not runtime_result(tmp_path, doc)["ok"], f"PowerShell accepted {label}"
    assert python_runtime(doc) is not None, f"Python accepted {label}"


@pytest.mark.parametrize(
    "key",
    ["model", "timeout_minutes", "deadline_seconds", "hook_timeout_seconds", "max_snapshot_files",
     "max_snapshot_bytes", "agent_config_names", "builds"],
)  # fmt: skip
def test_a_missing_review_field_is_refused_by_both(tmp_path: Path, key: str) -> None:
    doc = copy.deepcopy(committed())
    del doc["antigravity"]["review"][key]
    got = runtime_result(tmp_path, doc)
    assert not got["ok"] and f"missing field '{key}'" in got["error"]
    assert "missing field" in (python_runtime(doc) or "")


@pytest.mark.parametrize("bad", [None, "x", [], 5])
def test_a_review_that_is_not_an_object_and_an_unknown_review_key_are_refused_by_both(
    tmp_path: Path, bad: object
) -> None:
    doc = copy.deepcopy(committed())
    doc["antigravity"]["review"] = bad
    assert not runtime_result(tmp_path, doc)["ok"] and python_runtime(doc) is not None
    doc = copy.deepcopy(committed())
    doc["antigravity"]["review"]["extra"] = 1
    assert not runtime_result(tmp_path, doc)["ok"] and python_runtime(doc) is not None


def test_an_override_of_each_review_field_is_accepted_and_returned_by_both(tmp_path: Path) -> None:
    doc = copy.deepcopy(committed())
    over = copy.deepcopy(REVIEW_OVERRIDE)
    doc["antigravity"]["review"] = over
    got = runtime_result(tmp_path, doc)
    assert got["ok"], got["error"]
    seen = got["value"]["review"]
    assert {k: seen[k] for k in over if k != "builds"} == {
        k: v for k, v in over.items() if k != "builds"
    }
    assert [b["sha256"] for b in seen["builds"]] == ["b" * 64, "c" * 64] and seen["builds"][0][
        "matcher"
    ] == ".*"
    assert cbin.validate_block("antigravity", doc["antigravity"])["review"] == over


def test_the_largest_accepted_number_of_each_field_and_the_one_ascii_fold_agree_in_both(
    tmp_path: Path,
) -> None:
    """B3/B4: the boundary values (Int32 ms deadline, Int32, Int64) and `.agent\\u017f` (not `.agents`) load in both."""
    doc = copy.deepcopy(committed())
    doc["antigravity"]["review"] = copy.deepcopy(REVIEW_BOUNDARY)
    got = runtime_result(tmp_path, doc)
    assert got["ok"], got["error"]
    seen = got["value"]["review"]
    for key in ("timeout_minutes", "deadline_seconds", "hook_timeout_seconds", "max_snapshot_files",
                "max_snapshot_bytes", "agent_config_names"):  # fmt: skip
        assert seen[key] == REVIEW_BOUNDARY[key], key
    assert cbin.validate_block("antigravity", doc["antigravity"])["review"] == REVIEW_BOUNDARY


WRAPPER = TOOLS.parents[1] / "scripts" / "agy-runner" / "agy-job.ps1"


def run_wrapper(tmp: Path, job: dict[str, Any] | None) -> tuple[str, str]:
    """Runs the real wrapper on a throwaway project; every case is refused before agy would start.

    The account profile is a throwaway folder too, and must stay untouched: a refused job writes no agy settings.
    """
    project = tmp / "project"
    jobs = project / ".tmp" / "agy-jobs"
    (project / ".tmp" / "agy-work" / "ws").mkdir(parents=True, exist_ok=True)
    jobs.mkdir(parents=True, exist_ok=True)
    if job is not None:
        (jobs / "job.json").write_text(json.dumps(job), encoding="utf-8")
    (jobs / "prompt-j1.md").write_text("prompt", encoding="utf-8")
    profile = tmp / "profile"
    profile.mkdir(exist_ok=True)
    assert POWERSHELL is not None
    done = subprocess.run(
        [
            POWERSHELL,
            "-NoProfile",
            "-ExecutionPolicy",
            "Bypass",
            "-File",
            str(WRAPPER),
            "-ProjectRoot",
            str(project),
        ],
        capture_output=True,
        text=True,
        timeout=120,
        check=False,
        env={**os.environ, "USERPROFILE": str(profile)},
    )
    assert done.returncode == 0, done.stderr
    results = project / ".tmp" / "agy-work" / "_results"
    error = results / "j1.error.txt"
    assert not (profile / ".gemini").exists(), "a refused job must leave the account profile alone"
    text = error.read_text(encoding="utf-8") if error.exists() else ""
    return (results / "j1.done").read_text(encoding="ascii").strip(), text


def base_job(install: Path, command: str) -> dict[str, Any]:
    return {
        "id": "j1",
        "workspace": "ws",
        "prompt_file": "prompt-j1.md",
        "model": "m1",
        "timeout": "5m",
        "conversation": "",
        "agy_command": command,
        "agy_install_dirs": [str(install)],
        "agy_version": "installed",
        "agy_binary_change": "refuse",
    }


def test_the_wrapper_refuses_a_binary_outside_install_dirs(world: dict[str, Path]) -> None:
    other = world["tmp"] / "other"
    other.mkdir()
    code, error = run_wrapper(world["tmp"], base_job(other, str(world["exe"])))
    assert code == "90" and "outside install_dirs" in error


@pytest.mark.parametrize(
    "field", ["agy_command", "agy_install_dirs", "agy_version", "agy_binary_change"]
)
def test_the_wrapper_refuses_a_job_without_a_binary_policy_field(
    world: dict[str, Path], field: str
) -> None:
    job = base_job(world["install"], str(world["exe"]))
    del job[field]
    code, error = run_wrapper(world["tmp"], job)
    assert code == "90" and f"job.json has no {field}" in error


def test_the_wrapper_refuses_a_binary_without_a_record_or_with_another_hash_under_refuse(
    world: dict[str, Path],
) -> None:
    job = base_job(world["install"], str(world["exe"]))
    code, error = run_wrapper(world["tmp"], job)
    assert code == "90" and "no install record" in error
    record = world["tmp"] / "project" / ".tmp" / "agy-jobs" / "agy-install.json"
    record.write_text(json.dumps({"local_sha256": "0" * 64}), encoding="utf-8")
    code, error = run_wrapper(world["tmp"], job)
    assert code == "90" and "binary_change=refuse" in error
