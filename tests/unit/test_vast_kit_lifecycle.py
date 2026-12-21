"""Behaviour tests of the Vast.ai shell kit: errexit, completion markers, fetch group, deadline.

Evidence class: ``unit`` / ``contract``. The scripts run in a throw-away copy of the kit (scripts,
profiles and the stdlib-only helper module) under ``tmp_path``; nothing is installed, downloaded
or started, and no GPU or credential is used. Tests are skipped when no usable bash exists. The
process-group stop test needs Linux ``setsid`` and is skipped elsewhere (``not_run`` on Windows;
the Ubuntu CI job runs it).
"""

from __future__ import annotations

import json
import os
import re
import shutil
import stat
import subprocess
import sys
import time
from pathlib import Path

import pytest

from tests.support.tracked_configs import copy_tracked_tree

ROOT = Path(__file__).resolve().parents[2]
SCRIPT_DIR = ROOT / "scripts/vast"


def _find_bash() -> str | None:
    if sys.platform == "win32":
        git_bash = Path(os.environ.get("PROGRAMFILES", r"C:\Program Files")) / "Git/bin/bash.exe"
        candidates = [str(git_bash)] if git_bash.is_file() else []
    else:
        found = shutil.which("bash")
        candidates = [found] if found else []
    for candidate in candidates:
        try:
            done = subprocess.run(
                [candidate, "-c", "exit 0"], capture_output=True, timeout=60, check=False
            )
        except (OSError, subprocess.SubprocessError):
            continue
        if done.returncode == 0:
            return candidate
    return None


BASH = _find_bash()
needs_bash = pytest.mark.skipif(BASH is None, reason="no usable bash on this machine")
needs_linux = pytest.mark.skipif(
    sys.platform != "linux" or shutil.which("setsid") is None,
    reason="process groups need Linux setsid",
)
pytestmark = needs_bash


@pytest.fixture
def mini(tmp_path: Path) -> Path:
    """A minimal project root: the kit scripts, the host profiles and the stdlib helper."""

    root = tmp_path / "mini"
    shutil.copytree(SCRIPT_DIR, root / "scripts/vast")
    copy_tracked_tree(ROOT, root, "configs/vast")
    package = root / "src/image_correction"
    package.mkdir(parents=True)
    shutil.copy2(ROOT / "src/image_correction/__init__.py", package / "__init__.py")
    helper = (ROOT / "src/image_correction/vast_host.py").read_text(encoding="utf-8")
    entry = 'if __name__ == "__main__":'
    assert helper.count(entry) == 1
    # The Bash harness is offline and may run on Windows. Its child simulates one boot.
    helper = helper.replace(
        entry,
        '_boot_identity = lambda: "00112233-4455-6677-8899-aabbccddeeff"\n'
        "_boot_seconds = time.monotonic\n" + entry,
    )
    (package / "vast_host.py").write_text(helper, encoding="utf-8", newline="\n")
    shim = root / "shim"
    shim.mkdir()
    launcher = shim / "python3"
    launcher.write_bytes(
        b'#!/bin/sh\nexec "' + Path(sys.executable).as_posix().encode() + b'" "$@"\n'
    )
    launcher.chmod(launcher.stat().st_mode | stat.S_IXUSR)
    return root


def _env(mini: Path, **extra: str) -> dict[str, str]:
    env = {key: value for key, value in os.environ.items() if key != "VIRTUAL_ENV"}
    env["PATH"] = str(mini / "shim") + os.pathsep + env.get("PATH", "")
    env["PYTHONNOUSERSITE"] = "1"
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    env["HOST_PROFILE"] = "configs/vast/l40s-host.json"
    for name in ("PYTHONPATH", "VAST_PROFILE_OUT", "DEADLINE_MINUTES", "DRY_RUN"):
        env.pop(name, None)
    env.update(extra)
    return env


def _bash(mini: Path, *args: str, **extra: str) -> subprocess.CompletedProcess[str]:
    assert BASH is not None
    return subprocess.run(
        [BASH, *args],
        capture_output=True,
        text=True,
        timeout=240,
        check=False,
        cwd=mini,
        env=_env(mini, **extra),
        stdin=subprocess.DEVNULL,
    )


def _script(mini: Path, name: str, *args: str, **extra: str) -> subprocess.CompletedProcess[str]:
    fixture_inputs = ["--fetch-jobs", "0"] if name == "bootstrap.sh" else []
    return _bash(mini, str(mini / "scripts/vast" / name), *fixture_inputs, *args, **extra)


def test_explicit_fetch_cap_overrides_the_labelled_fixture_input(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    calls = []

    def double_bash(mini: Path, *argv: str, **extra: str) -> subprocess.CompletedProcess[str]:
        calls.append(argv)
        return subprocess.CompletedProcess(list(argv), 0, "", "")

    monkeypatch.setattr(sys.modules[__name__], "_bash", double_bash)
    _script(tmp_path, "bootstrap.sh", "--fetch-jobs", "3")
    values = [
        calls[0][index + 1] for index, value in enumerate(calls[0]) if value == "--fetch-jobs"
    ]
    assert values[-1] == "3"


def _snippet(mini: Path, body: str, **extra: str) -> subprocess.CompletedProcess[str]:
    """Source common.sh in a fresh bash, point the state at the mini root and run ``body``."""

    path = mini / "snippet.sh"
    prelude = (
        'source "$MINI/scripts/vast/common.sh"\n'
        'STATE_DIR="$MINI/.tmp/vast/state"\n'
        'MARK="$MINI/mark.txt"\n'
        "deadline_allows() { return 0; }\n"
    )
    path.write_bytes((prelude + body + "\n").encode("utf-8"))
    return _bash(mini, str(path), MINI=mini.as_posix(), **extra)


def _marks(mini: Path) -> list[str]:
    path = mini / "mark.txt"
    return path.read_text(encoding="utf-8").split() if path.exists() else []


# --------------------------------------------------------------------------------------
# Strict-mode policy and the errexit class (F1)
# --------------------------------------------------------------------------------------


def test_sourcing_common_sh_turns_errexit_nounset_and_pipefail_on(mini: Path) -> None:
    path = mini / "policy.sh"
    path.write_bytes(
        b"set +e; set +u; set +o pipefail\n"
        b'source "$MINI/scripts/vast/common.sh"\n'
        b'case "$-" in *e*) echo errexit=on;; esac\n'
        b'case "$-" in *u*) echo nounset=on;; esac\n'
        b'set -o | grep -E "^pipefail[[:space:]]+on" >/dev/null && echo pipefail=on\n'
    )
    done = _bash(mini, str(path), MINI=mini.as_posix())
    assert done.returncode == 0, done.stderr
    assert {"errexit=on", "nounset=on", "pipefail=on"} <= set(done.stdout.split())


FAILING_BODIES = [
    ("plain", "false", 1),
    ("pipeline", "false | cat", 1),
    ("substitution", 'value="$(false)"', 1),
    ("run-wrapper", "run false", 1),
    ("nested-function", 'inner() { false; echo inner-after >>"$MARK"; }; inner', 1),
    ("exit-code", 'bash -c "exit 7"', 7),
    ("missing-file", "cat /nonexistent/file", 1),
    ("failed-test", "[ -f /nonexistent/file ]", 1),
    ("subshell", "(cd /nonexistent/dir)", 1),
    ("explicit-exit", "exit 5", 5),
]


@pytest.mark.parametrize(
    ("label", "body", "code"), FAILING_BODIES, ids=[b[0] for b in FAILING_BODIES]
)
def test_a_failing_command_stops_the_step_and_leaves_no_marker(
    mini: Path, label: str, body: str, code: int
) -> None:
    done = _snippet(
        mini,
        f'step_probe() {{ {body}\n echo reached >>"$MARK"; }}\n'
        "run_step probe\n"
        'echo "code=${STEP_CODE}"\n'
        "if step_done probe; then echo marker=present; else echo marker=absent; fi",
    )
    assert done.returncode == 0, done.stderr
    assert f"code={code}" in done.stdout and "marker=absent" in done.stdout
    assert _marks(mini) == []
    assert not (mini / ".tmp/vast/state/probe.done").exists()


@pytest.mark.parametrize("body", ["return 3", "exit 3"])
def test_status_three_is_not_run_and_writes_no_marker(mini: Path, body: str) -> None:
    done = _snippet(
        mini,
        f"step_probe() {{ {body}; }}\nrun_step probe\n"
        'echo "code=${STEP_CODE}"\nif step_done probe; then echo present; else echo absent; fi',
    )
    assert "code=3" in done.stdout and "absent" in done.stdout


def test_a_succeeding_step_writes_a_marker_bound_to_commit_and_profile(mini: Path) -> None:
    done = _snippet(
        mini,
        'step_probe() { echo ran >>"$MARK"; }\nrun_step probe\n'
        'echo "code=${STEP_CODE}"\nhead -n 1 "$STATE_DIR/probe.done"\n'
        "if step_done probe; then echo done; fi",
    )
    assert done.returncode == 0, done.stderr
    assert "code=0" in done.stdout and "\ndone" in done.stdout
    first = next(line for line in done.stdout.splitlines() if line.startswith("commit="))
    assert re.fullmatch(r"commit=\S+ profile=[0-9a-f]{64}", first)


def test_run_step_in_a_condition_context_ignores_errexit_which_is_why_it_is_never_used_there(
    mini: Path,
) -> None:
    """Bash disables errexit inside a function called under `if`; the kit avoids that context."""

    done = _snippet(
        mini,
        'step_probe() { false; echo reached >>"$MARK"; }\n'
        'if run_step probe; then echo guarded; fi\necho "code=${STEP_CODE}"',
    )
    assert _marks(mini) == ["reached"] and "code=0" in done.stdout


def test_run_step_is_only_called_as_a_plain_statement_in_every_script() -> None:
    plain = re.compile(r'^\s*run_step "[^"]+"\s*$')
    for script in SCRIPT_DIR.glob("*.sh"):
        for number, line in enumerate(script.read_text(encoding="utf-8").splitlines(), start=1):
            stripped = line.strip()
            if "run_step" not in stripped or stripped.startswith("#"):
                continue
            if stripped.startswith(("run_step()", "run_step ()")):
                continue
            assert plain.match(line), f"{script.name}:{number} calls run_step in a guarded context"


def test_every_step_function_exists_for_every_profile_bootstrap_step() -> None:
    text = (SCRIPT_DIR / "bootstrap.sh").read_text(encoding="utf-8")
    steps = re.search(r"^STEPS=\(([^)]*)\)$", text, flags=re.MULTILINE)
    assert steps
    for step in steps.group(1).split():
        assert re.search(rf"^step_{step.replace('-', '_')}\(\) \{{$", text, flags=re.MULTILINE), (
            step
        )


# --------------------------------------------------------------------------------------
# Marker binding, force, only and skip
# --------------------------------------------------------------------------------------


def test_markers_are_invalidated_by_a_new_commit_a_new_profile_or_an_edited_profile(
    mini: Path,
) -> None:
    done = _snippet(
        mini,
        'step_probe() { echo ran >>"$MARK"; }\nrun_step probe\n'
        "step_done probe && echo same=done\n"
        "current_commit() { printf other-commit; }\n"
        "step_done probe || echo commit-change=stale\n"
        "run_step probe\n"
        "unset -f current_commit\n"
        "HOST_PROFILE=configs/vast/rtx5090-host.json\n"
        "step_done probe || echo profile-switch=stale\n"
        "HOST_PROFILE=configs/vast/l40s-host.json\n"
        "step_done probe || echo restored=stale\n"
        'printf " " >>"$MINI/configs/vast/l40s-host.json"\n'
        "step_done probe || echo profile-edit=stale\n"
        'printf "legacy\\n" >"$STATE_DIR/probe.done"\n'
        "step_done probe || echo legacy-marker=stale",
    )
    assert done.returncode == 0, done.stderr
    out = done.stdout.split()
    for expected in (
        "same=done",
        "commit-change=stale",
        "profile-switch=stale",
        "profile-edit=stale",
        "legacy-marker=stale",
    ):
        assert expected in out, expected
    assert (
        "restored=stale" in out
    )  # the other commit's marker was rewritten, so the real one is stale
    assert _marks(mini) == ["ran", "ran"]


def test_force_only_and_skip_select_what_runs(mini: Path) -> None:
    done = _snippet(
        mini,
        'step_probe() { echo ran >>"$MARK"; }\n'
        "run_step probe\n"
        "run_step probe\n"
        "FORCE=1 run_step probe\n"
        "FORCE=1 ONLY=other run_step probe\n"
        "FORCE=1 SKIP=probe run_step probe\n"
        "FORCE=1 ONLY=probe,other run_step probe",
    )
    assert done.returncode == 0, done.stderr
    assert _marks(mini) == ["ran", "ran", "ran"]
    assert "skip probe (already done)" in done.stdout and "skip probe (--skip)" in done.stdout


# --------------------------------------------------------------------------------------
# Rental deadline (real helper through the python3 shim)
# --------------------------------------------------------------------------------------


def _session_start(mini: Path, minutes_ago: float) -> None:
    marker = mini / ".cache/vast/rental-origin"
    marker.parent.mkdir(parents=True, exist_ok=True)
    epoch = int(time.time() - minutes_ago * 60)
    boot_ms = int(time.monotonic() * 1000)
    elapsed_ms = int(minutes_ago * 60 * 1000)
    boot = "00112233-4455-6677-8899-aabbccddeeff"
    marker.write_bytes(
        f"vast-rental-origin-v2 {epoch} {boot} {boot_ms} {elapsed_ms}\n".encode("ascii")
    )


def test_live_shell_startup_requires_a_deliberate_host_profile(mini: Path) -> None:
    for script, args in (
        ("run_plan.sh", ["--session-start"]),
        ("unpack_bundle.sh", ["--expect-commit", "0123456789abcdef"]),
    ):
        result = _script(mini, script, *args, HOST_PROFILE="")
        assert result.returncode == 1
        assert "HOST_PROFILE is required" in result.stderr
    chosen = _script(
        mini,
        "run_plan.sh",
        "--session-start",
        "--host-profile",
        "configs/vast/rtx5090-host.json",
        HOST_PROFILE="",
    )
    assert chosen.returncode == 0, chosen.stderr
    assert (mini / ".tmp/vast/session-start").is_file()
    assert not (mini / ".cache/vast/rental-origin").exists()
    offline = _script(mini, "run_plan.sh", "--only", "preflight", HOST_PROFILE="", DRY_RUN="1")
    assert offline.returncode == 0, offline.stderr
    assert "preflight: dry_run:" in offline.stdout
    assert not (mini / "runs").exists()


def test_live_unpack_refuses_an_expired_matching_origin_before_copying(mini: Path) -> None:
    _session_start(mini, minutes_ago=460)
    marker = mini / ".cache/vast/rental-origin"
    original = marker.read_bytes()
    epoch = original.decode("ascii").split()[1]
    commit = "0123456789abcdef"
    inputs = mini / "inputs"
    inputs.mkdir()
    (inputs / "case.json").write_bytes(b"{}")

    result = _bash(
        mini,
        "-c",
        'git() { [ "$1" = -C ] && [ "$3 $4" = "rev-parse HEAD" ] && echo "$FIXTURE_COMMIT"; }\n'
        'source "$@"',
        "unpack-fixture",
        "scripts/vast/unpack_bundle.sh",
        "--expect-commit",
        commit,
        "--host-profile",
        "configs/vast/l40s-host.json",
        "--rental-start-epoch",
        epoch,
        "--inputs",
        "inputs",
        FIXTURE_COMMIT=commit,
    )

    assert result.returncode == 2 and "cutoff was reached" in result.stderr
    assert "checkout matches the expected commit" in result.stdout
    assert marker.read_bytes() == original
    assert not (mini / "runs/vast-inputs").exists()


@pytest.mark.parametrize(
    ("cutoff", "expected"), [("1700000120", "1700000120"), ("1700000900", "1700000280")]
)
def test_holder_deadline_does_not_restart_when_ready(
    tmp_path: Path, cutoff: str, expected: str
) -> None:
    script = tmp_path / "holder-clock.sh"
    script.write_bytes(
        b'source "$SOURCE_ROOT/scripts/vast/serve_common.sh"\n'
        b"SV_HOLD_SECONDS=180\n"
        b"SV_DEADLINE_MINUTES=20\n"
        b"SV_KEY_PROVIDED=1\n"
        b"hold_require_limits\n"
        b"hold_end_epoch 1700000100\n"
    )
    result = _bash(
        tmp_path, str(script), SOURCE_ROOT=ROOT.as_posix(), VAST_HOLD_CUTOFF_EPOCH=cutoff
    )
    assert result.returncode == 0, result.stderr
    assert result.stdout.strip() == expected


def _real_deadline_snippet(mini: Path, **extra: str) -> subprocess.CompletedProcess[str]:
    path = mini / "deadline.sh"
    path.write_bytes(
        b'source "$MINI/scripts/vast/common.sh"\n'
        b'STATE_DIR="$MINI/.tmp/vast/state"\n'
        b'MARK="$MINI/mark.txt"\n'
        b'step_preflight() { echo ran >>"$MARK"; }\n'
        b"run_step preflight\n"
        b'echo "code=${STEP_CODE}"\n'
    )
    return _bash(mini, str(path), MINI=mini.as_posix(), **extra)


def test_a_step_that_no_longer_fits_the_rental_is_not_run(mini: Path) -> None:
    _session_start(mini, 500)
    refused = _real_deadline_snippet(mini)
    assert refused.returncode == 0, refused.stderr
    assert "code=3" in refused.stdout and _marks(mini) == []
    assert not (mini / ".tmp/vast/state/preflight.done").exists()
    # Widening the profile deadline from the command line is refused (decision 315: the profile
    # value is the rental bound); the step runs once enough of the profile deadline is left.
    widened = _real_deadline_snippet(mini, DEADLINE_MINUTES="1000")
    assert "code=3" not in widened.stdout and _marks(mini) == []
    _session_start(mini, 1)
    allowed = _real_deadline_snippet(mini)
    assert "code=0" in allowed.stdout and _marks(mini) == ["ran"]


def test_an_unknown_step_id_stops_the_run_instead_of_being_treated_as_not_run(mini: Path) -> None:
    path = mini / "unknown.sh"
    path.write_bytes(
        b'source "$MINI/scripts/vast/common.sh"\n'
        b'STATE_DIR="$MINI/.tmp/vast/state"\n'
        b"step_no_such_step() { true; }\n"
        b"run_step no-such-step\n"
        b'echo "code=${STEP_CODE}"\n'
    )
    done = _bash(mini, str(path), MINI=mini.as_posix())
    assert done.returncode == 1 and "deadline-check failed" in done.stderr
    assert "code=" not in done.stdout


# --------------------------------------------------------------------------------------
# bootstrap.sh: interpreter refusal, fetch group, exit codes
# --------------------------------------------------------------------------------------


# Live L40S steps need the staged rental start marker (7ba741a4); these tests stage a fresh
# rental so that the behaviour under test, not the missing marker, decides the outcome.


def test_only_venv_without_a_recorded_interpreter_is_refused(mini: Path) -> None:
    _session_start(mini, 1)
    done = _script(mini, "bootstrap.sh", "--only", "venv")
    assert done.returncode == 1
    assert "no recorded Python 3.12" in done.stderr
    assert not (mini / ".venv").exists() and not (mini / ".tmp/vast/state/venv.done").exists()


def test_only_venv_with_a_stale_recorded_interpreter_is_refused(mini: Path) -> None:
    _session_start(mini, 1)
    state = mini / ".tmp/vast/state"
    state.mkdir(parents=True)
    (state / "python312.path").write_text("/nonexistent/python3.12\n", encoding="utf-8")
    done = _script(mini, "bootstrap.sh", "--only", "venv")
    assert done.returncode == 1 and "not executable" in done.stderr
    assert not (mini / ".venv").exists()


def test_fetch_group_reports_not_run_and_failed_steps_with_exit_four(mini: Path) -> None:
    _session_start(mini, 1)
    done = _script(mini, "bootstrap.sh", "--only", "artifacts-sam3,artifacts-embedding")
    assert done.returncode == 4, (done.stdout, done.stderr)
    assert "not_run steps: artifacts-sam3" in done.stderr
    assert "failed steps: artifacts-embedding" in done.stderr
    assert (mini / ".tmp/vast/results/fetch-artifacts-sam3.rc").read_text(
        encoding="utf-8"
    ).strip() == "3"
    assert (mini / ".tmp/vast/results/fetch-artifacts-embedding.rc").read_text(
        encoding="utf-8"
    ).strip() not in {
        "0",
        "3",
    }
    assert not list((mini / ".tmp/vast/state").glob("artifacts-*.done"))
    limited = _script(
        mini, "bootstrap.sh", "--only", "artifacts-sam3,artifacts-embedding", "--fetch-jobs", "1"
    )
    assert limited.returncode == 4


def test_a_failing_blocking_fetch_step_stops_the_run_with_exit_one(mini: Path) -> None:
    _session_start(mini, 1)
    done = _script(mini, "bootstrap.sh", "--only", "artifacts-vlm")
    assert done.returncode == 1
    assert "blocking step artifacts-vlm did not complete" in done.stderr
    assert not (mini / ".tmp/vast/state/artifacts-vlm.done").exists()


def test_fetch_group_steps_are_not_run_when_the_rental_is_over(mini: Path) -> None:
    _session_start(mini, 400)
    done = _script(mini, "bootstrap.sh", "--only", "artifacts-sam3", "--deadline-minutes", "360")
    assert done.returncode == 4 and "not_run steps: artifacts-sam3" in done.stderr
    log = (mini / ".tmp/vast/logs/artifacts-sam3.log").read_text(encoding="utf-8", errors="replace")
    assert "remaining rental time" in log
    result = mini / ".tmp/vast/results/fetch-artifacts-sam3.rc"
    assert result.read_text(encoding="utf-8").strip() == "3"
    assert not (mini / ".tmp/vast/state/artifacts-sam3.done").exists()


def test_an_expired_multi_fetch_keeps_each_rental_refusal(mini: Path) -> None:
    _session_start(mini, 400)
    steps = ("artifacts-sam3", "artifacts-embedding")
    done = _script(mini, "bootstrap.sh", "--only", ",".join(steps), "--deadline-minutes", "360")
    assert done.returncode == 4 and f"not_run steps: {' '.join(steps)}" in done.stderr
    for step in steps:
        assert "remaining rental time" in (mini / f".tmp/vast/logs/{step}.log").read_text(
            encoding="utf-8"
        )
        result = mini / f".tmp/vast/results/fetch-{step}.rc"
        assert result.read_text(encoding="utf-8").strip() == "3"
        assert not (mini / f".tmp/vast/state/{step}.done").exists()


def test_bootstrap_arrays_match_the_profile_groups_and_blocking_flags() -> None:
    text = (SCRIPT_DIR / "bootstrap.sh").read_text(encoding="utf-8")

    def array(name: str) -> list[str]:
        match = re.search(rf"^{name}=\(([^)]*)\)$", text, flags=re.MULTILINE)
        assert match, name
        return match.group(1).split()

    steps, pre, fetch, post = (
        array(n) for n in ("STEPS", "PRE_STEPS", "FETCH_STEPS", "POST_STEPS")
    )
    assert pre + fetch + post == steps
    for profile_name in ("l40s-host.json", "rtx5090-host.json"):
        profile = json.loads((ROOT / "configs/vast" / profile_name).read_text(encoding="utf-8"))
        bootstrap = [s for s in profile["steps"] if s["phase"] == "bootstrap"]
        assert [s["id"] for s in bootstrap] == steps
        assert [s["id"] for s in bootstrap if s.get("parallel_group") == "fetch"] == fetch
        blocking = {s["id"] for s in bootstrap if s["blocking"]}
        assert {"preflight", "prereqs", "layout", "python", "venv", "torch", "deps"} <= blocking
        assert "artifacts-vlm" in blocking and "verify" in blocking
        assert not blocking & {"artifacts-sam3", "artifacts-sdxl"}
        # Decision 505: the 8 h GGUF round fetches and builds no SGLang, vLLM-Omni or FP8 set.
        assert not {s["id"] for s in bootstrap} & {
            "runtime-sglang",
            "runtime-vllm",
            "artifacts-sglang",
            "artifacts-vllm-flux",
            "artifacts-vlm-fp8",
        }


# --------------------------------------------------------------------------------------
# Serve scripts: profile values reach the command; unsupported combinations are refused
# --------------------------------------------------------------------------------------


def _override_profile(mini: Path, **overrides: object) -> str:
    path = mini / "configs/vast/override.json"
    raw = json.loads((mini / "configs/vast/l40s-host.json").read_text(encoding="utf-8"))
    for dotted, value in overrides.items():
        node = raw
        *parents, leaf = dotted.split(".")
        for part in parents:
            node = node[part]
        node[leaf] = value
    path.write_text(json.dumps(raw), encoding="utf-8")
    return "configs/vast/override.json"


def test_sglang_dry_run_follows_the_profile_overrides(mini: Path) -> None:
    profile = _override_profile(
        mini,
        **{
            "runtime_flags.sglang_model_id": "Other-Model",
            "runtime_flags.sglang_performance_mode": "memory",
            "runtime_flags.sglang_attention_backend": "fa3",
            "runtime_flags.sglang_weights_format": "bf16",
            "runtime_flags.sglang_port": 31010,
            "runtime_flags.sglang_proxy_port": 31011,
            "runtime_flags.health_timeout_seconds": 77,
            "inputs.source_image": "runs/vast-inputs/other.png",
        },
    )
    done = _script(
        mini, "serve_sglang.sh", "run", "--probe", "--dry-run", "--host-profile", profile
    )
    assert done.returncode == 0, done.stderr
    out = done.stdout
    assert "--model-id Other-Model" in out and "--performance-mode memory" in out
    assert "--attention-backend fa3" in out and "--port 31010" in out
    assert "--component-weights-paths" not in out and "weights_format=bf16" in out
    assert "--timeout-seconds 77" in out and "http://127.0.0.1:31011/health" in out
    assert "--edit-image runs/vast-inputs/other.png" in out and "--model Other-Model" in out
    gguf = _script(
        mini,
        "serve_sglang.sh",
        "run",
        "--dry-run",
        "--host-profile",
        profile,
        "--weights-format",
        "gguf",
    )
    assert (
        "--component-weights-paths.transformer" in gguf.stdout
        and "weights_format=gguf" in gguf.stdout
    )
    bad = _script(mini, "serve_sglang.sh", "run", "--dry-run", "--weights-format", "fp4")
    assert bad.returncode != 0 and "gguf or bf16" in bad.stderr


def test_vllm_dry_run_follows_the_profile_overrides_and_refuses_qwen_gguf(mini: Path) -> None:
    profile = _override_profile(
        mini,
        **{
            "runtime_flags.vllm_pass_memory_utilization": False,
            "runtime_flags.vllm_qwen_vae_tiling": False,
            "runtime_flags.vllm_qwen_text_encoder_fp8": False,
            "runtime_flags.vllm_port": 8123,
            "runtime_flags.vllm_qwen_served_name": "Qwen-Served",
        },
    )
    qwen = _script(
        mini, "serve_vllm.sh", "run", "--model", "qwen", "--dry-run", "--host-profile", profile
    )
    assert qwen.returncode == 0, qwen.stderr
    assert "--gpu-memory-utilization" not in qwen.stdout and "--vae-use-tiling" not in qwen.stdout
    assert "--diffusion-quantization-config" not in qwen.stdout
    assert "--port 8123" in qwen.stdout and "--served-model-name Qwen-Served" in qwen.stdout
    on = _script(
        mini, "serve_vllm.sh", "run", "--model", "qwen", "--dry-run", "--text-encoder-fp8", "on"
    )
    assert (
        "--diffusion-quantization-config" in on.stdout and "--gpu-memory-utilization" in on.stdout
    )
    flux = _script(mini, "serve_vllm.sh", "run", "--model", "flux", "--dry-run")
    assert (
        '"method":"gguf"' in flux.stdout.replace("\\", "")
        and "flux-2-klein-4b-Q4_K_M.gguf" in flux.stdout
    )
    refused = _script(
        mini, "serve_vllm.sh", "run", "--model", "qwen", "--dry-run", "--weights-format", "gguf"
    )
    assert refused.returncode != 0 and "no GGUF adapter" in refused.stderr
    missing = _script(mini, "serve_vllm.sh", "run", "--dry-run")
    assert missing.returncode != 0 and "--model flux or --model qwen" in missing.stderr


def test_the_vllm_key_is_passed_by_environment_never_on_the_command_line(mini: Path) -> None:
    done = _script(mini, "serve_vllm.sh", "run", "--model", "flux", "--dry-run")
    assert done.returncode == 0, done.stderr
    assert "VLLM_API_KEY=<key from file>" in done.stdout
    assert not re.search(r"--api-key(?!-file)", done.stdout)
    code = [
        line
        for line in (SCRIPT_DIR / "serve_vllm.sh").read_text(encoding="utf-8").splitlines()
        if not line.lstrip().startswith("#")
    ]
    assert not re.search(r"--api-key(?!-file)", "\n".join(code))


def test_bootstrap_dry_run_uses_the_profile_build_jobs_and_architecture(mini: Path) -> None:
    profile = _override_profile(mini, llama_build_jobs=3)
    done = _script(
        mini, "bootstrap.sh", "--dry-run", "--only", "artifacts-vlm", "--host-profile", profile
    )
    assert done.returncode == 0, done.stderr
    assert "--build-jobs 3" in done.stdout and "--cuda-architecture 89" in done.stdout


# --------------------------------------------------------------------------------------
# Transfer scripts
# --------------------------------------------------------------------------------------


def test_unpack_bundle_refuses_a_checkout_that_is_not_the_expected_commit(mini: Path) -> None:
    git = shutil.which("git")
    if git is None:
        pytest.skip("git is required")
    env = {"GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_SYSTEM": os.devnull}
    subprocess.run([git, "init", "-q"], cwd=mini, check=True, env={**os.environ, **env})
    subprocess.run(
        [
            git,
            "-c",
            "user.name=t",
            "-c",
            "user.email=t@example.invalid",
            "commit",
            "-q",
            "--allow-empty",
            "-m",
            "x",
        ],
        cwd=mini,
        check=True,
        env={**os.environ, **env},
    )
    head = subprocess.run(
        [git, "rev-parse", "HEAD"], cwd=mini, capture_output=True, text=True, check=True
    ).stdout.strip()
    ok = _script(mini, "unpack_bundle.sh", "--dry-run", "--expect-commit", head[:12])
    assert ok.returncode == 0, ok.stderr
    bad = _script(mini, "unpack_bundle.sh", "--dry-run", "--expect-commit", "0" * 12)
    assert bad.returncode != 0 and "not the expected commit" in bad.stderr
    # --expect-commit is mandatory, and a malformed or too short id is refused, never warned about.
    for args in ([], ["--expect-commit", "abc"], ["--expect-commit", "ABCDEF0123456789"]):
        refused = _script(mini, "unpack_bundle.sh", "--dry-run", *args)
        assert refused.returncode != 0, args


def _git(mini: Path, *args: str) -> str:
    git = shutil.which("git")
    if git is None:
        pytest.skip("git is required")
    done = subprocess.run(
        [git, "-c", "user.name=t", "-c", "user.email=t@example.invalid", *args],
        cwd=mini,
        capture_output=True,
        text=True,
        check=True,
        env={**os.environ, "GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_SYSTEM": os.devnull},
    )
    return done.stdout.strip()


def test_make_bundle_refuses_a_dirty_tree_and_bundles_a_clean_one(mini: Path) -> None:
    (mini / ".gitignore").write_bytes(b".tmp/\n.secrets/\nruns/\n")
    _git(mini, "init", "-q", "-b", "main")
    _git(mini, "add", "-A")
    _git(mini, "commit", "-q", "-m", "x")
    head = _git(mini, "rev-parse", "HEAD")

    # Untracked file, then an unstaged edit of a tracked file, then a staged-only change.
    stray = mini / "stray.txt"
    stray.write_bytes(b"x\n")
    untracked = _script(mini, "make_bundle.sh", "main")
    assert untracked.returncode != 0 and "not clean" in untracked.stderr
    stray.unlink()
    tracked = mini / ".gitignore"
    tracked.write_bytes(tracked.read_bytes() + b"extra/\n")
    edited = _script(mini, "make_bundle.sh", "main")
    assert edited.returncode != 0 and "not clean" in edited.stderr
    _git(mini, "add", ".gitignore")
    staged = _script(mini, "make_bundle.sh", "main")
    assert staged.returncode != 0 and "not clean" in staged.stderr
    assert not (mini / ".tmp/vast-transfer").exists()

    _git(mini, "commit", "-q", "-m", "y")
    head = _git(mini, "rev-parse", "HEAD")
    clean = _script(mini, "make_bundle.sh", "main")
    assert clean.returncode == 0, clean.stderr
    assert f"Bundle head commit: {head}" in clean.stdout
    assert f"--expect-commit {head}" in clean.stdout
    bundle = mini / ".tmp/vast-transfer/image-correction-main.bundle"
    assert bundle.is_file() and (bundle.parent / (bundle.name + ".sha256")).is_file()

    # The dry run never gates on the tree (it only prints the check) and writes nothing.
    stray.write_bytes(b"x\n")
    dry = _script(mini, "make_bundle.sh", "main", "--dry-run")
    assert dry.returncode == 0, dry.stderr
    assert "status --porcelain" in dry.stdout


# --------------------------------------------------------------------------------------
# Process-group stop (Linux only)
# --------------------------------------------------------------------------------------


@needs_linux
def test_stop_group_terminates_then_kills_a_stubborn_group(mini: Path) -> None:
    path = mini / "stop.sh"
    path.write_bytes(
        b'source "$MINI/scripts/vast/common.sh"\n'
        b"DRY_RUN=0\n"
        b"host_get() { printf 2; }\n"
        b"setsid bash -c 'trap \"\" TERM; sleep 60' &\n"
        b"pid=$!\n"
        b"sleep 1\n"
        b"start=$(date +%s)\n"
        b'stop_group "$pid" 2\n'
        b'if kill -0 "$pid" 2>/dev/null; then echo alive; else echo stopped; fi\n'
        b'echo "elapsed=$(( $(date +%s) - start ))"\n'
    )
    done = _bash(mini, str(path), MINI=mini.as_posix())
    assert done.returncode == 0, done.stderr
    assert "stopped" in done.stdout


# --------------------------------------------------------------------------------------
# VRAM cap decision from the watcher report (serve_common.sh `vram_cap_check`)
# --------------------------------------------------------------------------------------


def _cap_snippet(mini: Path, report: str | None, *, dry_run: str = "0") -> str:
    out = mini / "out"
    out.mkdir(exist_ok=True)
    watch = out / "watch.json"
    if watch.exists():
        watch.unlink()
    if report is not None:
        watch.write_bytes(report.encode("utf-8"))
    path = mini / "cap.sh"
    path.write_bytes(
        b'source "$MINI/scripts/vast/common.sh"\n'
        b'source "$MINI/scripts/vast/serve_common.sh"\n'
        + f"DRY_RUN={dry_run}\n".encode()
        + b"peak=-1; cap_check=unset\n"
        b"vram_cap_check out/watch.json\n"
        b'echo "cap_check=${cap_check} peak=${peak}"\n'
    )
    done = _bash(mini, str(path), MINI=mini.as_posix())
    assert done.returncode == 0, done.stderr
    return done.stdout.strip().splitlines()[-1]


@pytest.mark.parametrize(
    ("report", "expected"),
    [
        ('{"peak_mib": 1234, "overrun_mib": null}', "cap_check=ok peak=1234"),
        ('{"peak_mib": 1234, "overrun_mib": 17}', "cap_check=failed peak=1234"),
        ('{"peak_mib": 1234, "overrun_mib": 0}', "cap_check=failed peak=1234"),
        ('{"peak_mib": 7}', "cap_check=not_run peak=7"),
        ("not json", "cap_check=not_run peak=0"),
        ("{", "cap_check=not_run peak=0"),
        (None, "cap_check=not_run peak=0"),
    ],
)
def test_the_cap_check_follows_the_watcher_report(
    mini: Path, report: str | None, expected: str
) -> None:
    assert _cap_snippet(mini, report) == expected


def test_a_dry_run_has_no_cap_to_check(mini: Path) -> None:
    assert _cap_snippet(mini, None, dry_run="1") == "cap_check=ok peak=-1"


def test_an_overrun_turns_the_serve_exit_code_into_three() -> None:
    """The decision above is wired to the exit code and to the recorded check."""

    text = (SCRIPT_DIR / "serve_common.sh").read_text(encoding="utf-8")
    assert '|| [ "${cap_check}" != ok ]; then\n    code=3' in text
    assert '--check "vram_cap=${cap_check}"' in text


# --------------------------------------------------------------------------------------
# run_plan.sh at the command line (review F2: the D7 fix has three layers)
# --------------------------------------------------------------------------------------


def test_run_plan_sh_dry_run_only_selects_the_named_step_in_any_phase(mini: Path) -> None:
    done = _script(mini, "run_plan.sh", "--dry-run", "--only", "preflight")
    assert done.returncode == 0, done.stderr
    assert re.search(r"NOT_RUN\s+preflight: dry_run:", done.stdout)
    assert done.stdout.count("dry_run:") == 1, done.stdout
    # A step with dependencies outside the selection runs (review F1) and says what it skipped.
    gated = _script(mini, "run_plan.sh", "--dry-run", "--only", "plan-qwen-verify")
    assert gated.returncode == 0, gated.stderr
    assert "dependency_" not in gated.stdout
    assert re.search(r"NOTE\s+plan-qwen-verify: .*not checked: plan-doctor", gated.stdout)
    plain = _script(mini, "run_plan.sh", "--dry-run")
    assert plain.returncode == 0 and not re.search(r"NOT_RUN\s+preflight:", plain.stdout)
    assert "plan-doctor" in plain.stdout
    wrong = _script(mini, "run_plan.sh", "--dry-run", "--phase", "plan", "--only", "preflight")
    assert wrong.returncode != 0 and "not in phase 'plan'" in wrong.stderr


def _listed_ids(output: str) -> list[str]:
    rows = re.findall(r"^t\+.*? min\s+\S+\s+(\S+)", output, re.MULTILINE)
    assert rows, output
    return rows


def test_run_plan_sh_list_honours_the_phase_and_the_only_ids(mini: Path) -> None:
    bootstrap = _script(mini, "run_plan.sh", "--list", "--phase", "bootstrap")
    assert bootstrap.returncode == 0, bootstrap.stderr
    profile = json.loads((ROOT / "configs/vast/l40s-host.json").read_text(encoding="utf-8"))
    assert _listed_ids(bootstrap.stdout) == [
        s["id"] for s in profile["steps"] if s["phase"] == "bootstrap"
    ]
    # Decision 505: the 8 h round has no serve phase; listing it is empty, not an error.
    serve = _script(mini, "run_plan.sh", "--list", "--phase", "serve")
    assert serve.returncode == 0, serve.stderr
    assert not re.findall(r"^t\+", serve.stdout, re.MULTILINE)
    one = _script(mini, "run_plan.sh", "--list", "--only", "plan-doctor")
    assert _listed_ids(one.stdout) == ["plan-doctor"]
    everything = _script(mini, "run_plan.sh", "--list")
    assert len(_listed_ids(everything.stdout)) > 3
    bad = _script(mini, "run_plan.sh", "--list", "--phase", "plan", "--only", "preflight")
    assert bad.returncode != 0


# --------------------------------------------------------------------------------------
# Real serve script against a stub runtime (labelled test double; no GPU, no server software)
# --------------------------------------------------------------------------------------

_STUB_PYTHON = r"""#!/bin/bash
# Test double of the project interpreter. get / json-get / redact-key run the real helper; every
# other helper subcommand is a recorded stub whose outcome the test selects through STUB_FAIL.
if [ "$1" = "-c" ]; then exec "$REAL_PY" "$@"; fi
sub="$4"
printf '%s\n' "$sub" >> "$STUB_CALLS"
n="$(grep -cx -- "$sub" "$STUB_CALLS")"
fails() {
  case " ${STUB_FAIL:-} " in *" $sub "*|*" $sub:$n "*) return 0 ;; esac
  return 1
}
flag_value() {
  local want="$1"
  shift
  while [ "$#" -gt 0 ]; do
    if [ "$1" = "$want" ]; then printf '%s' "$2"; return 0; fi
    shift
  done
}
stub_ready() {
  local pidfile="$1" pid
  [ -s "$pidfile" ] && read -r pid < "$pidfile" &&
    ps -p "$pid" | grep -Eq '(^|[[:space:]/])sleep$'
}
case "$sub" in
  get|json-get|redact-key)
    PYTHONPATH="$MINI/src" exec "$REAL_PY" "$@" ;;
  acquire-manifest) fails && exit 1; echo '{"status": "ok"}' ;;
  vram-plan) echo '{"cap_bytes": 45000000000, "vlm_fits": true}' ;;
  gpu-free) fails && exit 3; echo "gpu_used_mib=1 released=true" ;;
  watch)
    pid="$(flag_value --pid "$@")"
    while kill -0 "$pid" 2>/dev/null; do sleep 0.1; done
    case "${STUB_WATCH:-ok}" in
      ok) echo '{"peak_mib": 123, "overrun_mib": null}' ;;
      overrun) echo '{"peak_mib": 99999, "overrun_mib": 50000}'; exit 3 ;;
      none) ;;
    esac ;;
  wait-http)
    # The pid file is written before exec; wait for the final process on both hosts.
    for _ in $(seq 100); do
      stub_ready "$STUB_SERVER_PIDFILE" && stub_ready "$STUB_PROXY_PIDFILE" \
        && [ -s "$STUB_SEEN_KEY" ] && break
      sleep 0.1
    done
    stub_ready "$STUB_SERVER_PIDFILE" && stub_ready "$STUB_PROXY_PIDFILE" \
      && [ -s "$STUB_SEEN_KEY" ] || exit 1
    if [ "${STUB_TERM_SELF:-}" = "$sub" ]; then kill -TERM "$PPID"; exit 1; fi
    fails && exit 1
    exit 0 ;;
  verify-bind|check-auth|probe-images) fails && exit 1; exit 0 ;;
  serve-proxy)
    root="$(flag_value --project-root "$@")"
    keyrel="$(flag_value --api-key-file "$@")"
    cp "$root/$keyrel" "$STUB_SEEN_KEY"
    echo "proxy started with key $(cat "$root/$keyrel")"
    echo $$ > "$STUB_PROXY_PIDFILE"
    exec sleep 600 ;;
  runtime-record)
    out="$(flag_value --output "$@")"
    root="$(flag_value --project-root "$@")"
    printf '%s\n' "$*" > "$root/$out" ;;
  *) echo "unexpected helper subcommand $sub" >&2; exit 97 ;;
esac
"""

_STUB_SGLANG = r"""#!/bin/bash
if [ "$1" = "serve" ] && [ "$2" = "--help" ]; then
  echo "usage: sglang serve --model-path --model-id --host --port --strict-ports"
  echo "  --attention-backend --performance-mode"
  exit 0
fi
echo $$ > "$STUB_SERVER_PIDFILE"
echo "stub server started"
exec sleep 600
"""


@pytest.fixture
def served(mini: Path) -> Path:
    """The mini root plus a stub interpreter and a stub SGLang runtime under ``.venv*``."""

    for relative, body in (
        (".venv/bin/python", _STUB_PYTHON),
        (".venv-sglang/bin/sglang", _STUB_SGLANG),
    ):
        path = mini / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(body.encode("utf-8"))
        path.chmod(path.stat().st_mode | stat.S_IXUSR)
    shim = mini / "shim"
    for tool, body in (("setsid", b'#!/bin/sh\nexec "$@"\n'), ("flock", b"#!/bin/sh\nexit 0\n")):
        if shutil.which(tool) is None:  # Windows test hosts have neither; Linux uses the real ones
            (shim / tool).write_bytes(body)
            (shim / tool).chmod(0o755)
    return mini


def _serve(
    mini: Path, *args: str, **extra: str
) -> tuple[subprocess.CompletedProcess[str], dict[str, Path]]:
    files = {
        "calls": mini / "stub-calls.txt",
        "seen_key": mini / "stub-seen-key.txt",
        "server_pid": mini / "stub-server.pid",
        "proxy_pid": mini / "stub-proxy.pid",
    }
    files["calls"].write_bytes(b"")
    done = _script(
        mini,
        "serve_sglang.sh",
        "run",
        *args,
        MINI=mini.as_posix(),
        REAL_PY=Path(sys.executable).as_posix(),
        STUB_CALLS=files["calls"].as_posix(),
        STUB_SEEN_KEY=files["seen_key"].as_posix(),
        STUB_SERVER_PIDFILE=files["server_pid"].as_posix(),
        STUB_PROXY_PIDFILE=files["proxy_pid"].as_posix(),
        **extra,
    )
    return done, files


def _calls(files: dict[str, Path]) -> list[str]:
    return files["calls"].read_text(encoding="utf-8").split()


def _out_dir(mini: Path) -> Path:
    found = sorted((mini / "runs/vast").glob("*-sglang"))
    assert len(found) == 1, found
    return found[0]


def _pid_gone(mini: Path, pidfile: Path) -> bool:
    pid = pidfile.read_text(encoding="ascii").strip()
    return _bash(mini, "-c", f"kill -0 {pid} 2>/dev/null").returncode != 0


def _checks(mini: Path) -> dict[str, str]:
    record = (_out_dir(mini) / "runtime-record.json").read_text(encoding="utf-8")
    return dict(re.findall(r"--check (\w+)=(\w+)", record))


KEY_FILE = ".secrets/sglang-diffusion-images.api-key"


def test_a_healthy_run_exits_zero_and_leaves_no_server_key_or_pid_file(served: Path) -> None:
    done, files = _serve(served, "--probe")
    assert done.returncode == 0, done.stdout + done.stderr
    assert _checks(served) == {
        "server_health": "ok",
        "loopback_bind": "ok",
        "auth_enforced": "ok",
        "probe_generation": "ok",
        "probe_edit": "ok",
        "vram_cap": "ok",
        "gpu_released": "ok",
    }
    assert not (served / KEY_FILE).exists()
    assert not list((served / ".tmp/vast").glob("*.pid"))
    assert _pid_gone(served, files["server_pid"]) and _pid_gone(served, files["proxy_pid"])
    calls = _calls(files)
    # The bind is proven for the server and the proxy, then the key, then both probes.
    assert calls.count("verify-bind") == 2 and calls.count("check-auth") == 1
    assert calls.index("check-auth") > max(i for i, c in enumerate(calls) if c == "verify-bind")
    assert calls.count("probe-images") == 2 and calls[-1] == "redact-key"
    # The record is written before the cleanup redacts the logs and deletes the key.
    assert calls.index("runtime-record") < calls.index("redact-key")
    assert calls.count("gpu-free") == 2  # before the start and after the stop


@pytest.mark.parametrize(
    ("fail", "checks", "forbidden"),
    [
        (
            "wait-http",
            {"server_health": "failed", "loopback_bind": "not_run"},
            ["verify-bind", "check-auth", "probe-images"],
        ),
        (
            "verify-bind",
            {"server_health": "ok", "loopback_bind": "failed", "auth_enforced": "not_run"},
            ["check-auth", "probe-images"],
        ),
        (
            "verify-bind:2",
            {"loopback_bind": "failed", "auth_enforced": "not_run"},
            ["check-auth", "probe-images"],
        ),
        (
            "check-auth",
            {"loopback_bind": "ok", "auth_enforced": "failed", "probe_generation": "not_run"},
            ["probe-images"],
        ),
        (
            "probe-images:2",
            {"auth_enforced": "ok", "probe_generation": "ok", "probe_edit": "failed"},
            [],
        ),
        ("gpu-free:2", {"gpu_released": "failed"}, []),
    ],
)
def test_a_failed_gate_exits_three_and_later_gates_do_not_run(
    served: Path, fail: str, checks: dict[str, str], forbidden: list[str]
) -> None:
    done, files = _serve(served, "--probe", STUB_FAIL=fail)
    assert done.returncode == 3, done.stdout + done.stderr
    recorded = _checks(served)
    assert {key: recorded[key] for key in checks} == checks
    assert not set(forbidden) & set(_calls(files))
    # Whatever failed, nothing is left behind.
    assert not (served / KEY_FILE).exists()
    assert _pid_gone(served, files["server_pid"]) and _pid_gone(served, files["proxy_pid"])


def test_a_pre_start_failure_stops_before_any_server_or_key_exists(served: Path) -> None:
    done, files = _serve(served, STUB_FAIL="acquire-manifest")
    assert done.returncode != 0
    assert not files["server_pid"].exists() and not (served / KEY_FILE).exists()
    assert "watch" not in _calls(files)


@pytest.mark.parametrize(
    ("watch", "cap", "code"),
    [("ok", "ok", 0), ("none", "not_run", 3), ("overrun", "failed", 3)],
)
def test_the_vram_cap_outcome_maps_to_the_exit_code_and_unverified_fails_closed(
    served: Path, watch: str, cap: str, code: int
) -> None:
    done, _ = _serve(served, STUB_WATCH=watch)
    assert done.returncode == code, done.stdout + done.stderr
    assert _checks(served)["vram_cap"] == cap
    assert ("vram_cap_unverified" in done.stderr) is (cap == "not_run")
    record = (_out_dir(served) / "runtime-record.json").read_text(encoding="utf-8")
    assert ("--label qualification=vram_cap_unverified" in record) is (cap == "not_run")


def test_the_log_is_redacted_before_the_key_file_is_removed(served: Path) -> None:
    done, files = _serve(served)
    assert done.returncode == 0, done.stdout + done.stderr
    key = files["seen_key"].read_text(encoding="utf-8").strip()
    assert len(key) >= 32
    proxy_log = (_out_dir(served) / "proxy.log").read_text(encoding="utf-8")
    assert key not in proxy_log and "proxy started with key <redacted>" in proxy_log
    assert not (served / KEY_FILE).exists()
    for artifact in _out_dir(served).rglob("*"):
        if artifact.is_file():
            assert key not in artifact.read_text(encoding="utf-8", errors="replace"), artifact


def test_a_term_during_the_health_wait_cleans_up_and_exits_143(served: Path) -> None:
    done, files = _serve(served, "--probe", STUB_TERM_SELF="wait-http")
    assert done.returncode == 143, done.stdout + done.stderr
    calls = _calls(files)
    # The trap ran at once: nothing after the interrupted wait was started or recorded.
    assert "verify-bind" not in calls and "runtime-record" not in calls
    assert not (served / KEY_FILE).exists()
    assert _pid_gone(served, files["server_pid"]) and _pid_gone(served, files["proxy_pid"])
    key = files["seen_key"].read_text(encoding="utf-8").strip()
    assert key not in (_out_dir(served) / "proxy.log").read_text(encoding="utf-8")
    assert not list((served / ".tmp/vast").glob("*.pid"))


def test_the_lifecycle_traps_cover_exit_int_and_term_only() -> None:
    """The handoff once said HUP too; the kit runs in tmux and `serve_*.sh stop` covers the rest."""

    text = (SCRIPT_DIR / "serve_common.sh").read_text(encoding="utf-8")
    body = text.split("lc_install_traps() {", 1)[1].split("\n}\n", 1)[0]
    assert re.findall(r"^\s+trap .* (\w+)$", body, re.MULTILINE) == ["EXIT", "INT", "TERM"]
    assert "HUP" not in body


@needs_linux
def test_stop_group_kills_a_term_ignoring_member_after_the_leader_exits(mini: Path) -> None:
    """Review F3: the leader leaves on SIGTERM, a member ignores it; the group still dies."""

    path = mini / "stop_member.sh"
    path.write_bytes(
        b'source "$MINI/scripts/vast/common.sh"\n'
        b"DRY_RUN=0\n"
        b"host_get() { printf 2; }\n"
        b'rm -f "$MINI/member.pid"\n'
        b'setsid bash -c \'(trap "" TERM; echo $BASHPID > "$MINI/member.pid"; exec sleep 60) & '
        b'trap "exit 0" TERM; while :; do sleep 0.1; done\' &\n'
        b"leader=$!\n"
        b'while [ ! -s "$MINI/member.pid" ]; do sleep 0.05; done\n'
        b'member="$(cat "$MINI/member.pid")"\n'
        b'stop_group "$leader" 2\n'
        # A reaped member makes ps exit 1; under set -e/pipefail that would end the script.
        b'state="$(ps -o stat= -p "$member" 2>/dev/null | cut -c1 || true)"\n'
        b'if kill -0 "$member" 2>/dev/null && [ "$state" != Z ]; then\n'
        b"  echo member-alive\nelse\n  echo member-gone\nfi\n"
    )
    done = _bash(mini, str(path), MINI=mini.as_posix())
    assert done.returncode == 0, done.stderr
    assert done.stdout.strip().splitlines()[-1] == "member-gone", done.stdout + done.stderr


def test_stop_group_judges_the_group_never_only_its_leader() -> None:
    """Linux-independent guard of review F3: every liveness probe in the stop path is group-wide."""

    text = (SCRIPT_DIR / "common.sh").read_text(encoding="utf-8")
    probe = text.split("group_alive() {", 1)[1].split("\n}\n", 1)[0]
    assert 'kill -0 -- "-$1"' in probe
    stop = text.split("stop_group() {", 1)[1].split("\n}\n", 1)[0]
    assert "kill -0" not in stop and stop.count("group_alive") == 4
    assert 'kill -KILL -- "-${pid}"' in stop
    assert stop.index("group_alive") < stop.index("kill -TERM") < stop.index("kill -KILL")
