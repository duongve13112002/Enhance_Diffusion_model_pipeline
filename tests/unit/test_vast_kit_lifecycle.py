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
    shutil.copytree(ROOT / "configs/vast", root / "configs/vast")
    package = root / "src/image_correction"
    package.mkdir(parents=True)
    shutil.copy2(ROOT / "src/image_correction/__init__.py", package / "__init__.py")
    shutil.copy2(ROOT / "src/image_correction/vast_host.py", package / "vast_host.py")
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
    return _bash(mini, str(mini / "scripts/vast" / name), *args, **extra)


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
    marker = mini / ".tmp/vast/session-start"
    marker.parent.mkdir(parents=True, exist_ok=True)
    marker.write_text(f"{int(time.time() - minutes_ago * 60)}\n", encoding="ascii")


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
    _session_start(mini, 400)
    refused = _real_deadline_snippet(mini)
    assert refused.returncode == 0, refused.stderr
    assert "code=3" in refused.stdout and _marks(mini) == []
    assert not (mini / ".tmp/vast/state/preflight.done").exists()
    allowed = _real_deadline_snippet(mini, DEADLINE_MINUTES="1000")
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


def test_only_venv_without_a_recorded_interpreter_is_refused(mini: Path) -> None:
    done = _script(mini, "bootstrap.sh", "--only", "venv")
    assert done.returncode == 1
    assert "no recorded Python 3.12" in done.stderr
    assert not (mini / ".venv").exists() and not (mini / ".tmp/vast/state/venv.done").exists()


def test_only_venv_with_a_stale_recorded_interpreter_is_refused(mini: Path) -> None:
    state = mini / ".tmp/vast/state"
    state.mkdir(parents=True)
    (state / "python312.path").write_text("/nonexistent/python3.12\n", encoding="utf-8")
    done = _script(mini, "bootstrap.sh", "--only", "venv")
    assert done.returncode == 1 and "not executable" in done.stderr
    assert not (mini / ".venv").exists()


def test_fetch_group_reports_not_run_and_failed_steps_with_exit_four(mini: Path) -> None:
    done = _script(mini, "bootstrap.sh", "--only", "artifacts-sam3,artifacts-embedding")
    assert done.returncode == 4, (done.stdout, done.stderr)
    assert "not_run steps: artifacts-sam3" in done.stderr
    assert "failed steps: artifacts-embedding" in done.stderr
    assert (mini / ".tmp/vast/results/fetch-artifacts-sam3.rc").read_text().strip() == "3"
    assert (mini / ".tmp/vast/results/fetch-artifacts-embedding.rc").read_text().strip() not in {
        "0",
        "3",
    }
    assert not list((mini / ".tmp/vast/state").glob("artifacts-*.done"))
    limited = _script(
        mini, "bootstrap.sh", "--only", "artifacts-sam3,artifacts-embedding", "--fetch-jobs", "1"
    )
    assert limited.returncode == 4


def test_a_failing_blocking_fetch_step_stops_the_run_with_exit_one(mini: Path) -> None:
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
        assert not blocking & {"artifacts-sam3", "artifacts-sdxl", "runtime-sglang", "runtime-vllm"}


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
    assert '|| [ "${cap_check}" = failed ]; then\n    code=3' in text
    assert '--check "vram_cap=${cap_check}"' in text
