"""Isolated Bash functions with a labelled run double; no bootstrap action or model runs."""

from __future__ import annotations

import os
import subprocess
from pathlib import Path

import pytest


@pytest.fixture
def bash_executable() -> str:
    value = os.environ.get("C56_BASH_EXECUTABLE")
    if not value:
        pytest.skip("Bash executable not configured for this host")
    return value


def isolated_bash(bash, tmp_path, program, values):
    script = tmp_path / "isolated-input.sh"
    script.write_text("set -eu\n" + program, encoding="utf-8", newline="\n")
    env = {key: os.environ[key] for key in ("SystemRoot", "PATH") if key in os.environ}
    env.update(HOME=str(tmp_path), TEMP=str(tmp_path), TMP=str(tmp_path), **values)
    return subprocess.run(
        [bash, "--noprofile", "--norc", str(script)],
        env=env,
        capture_output=True,
        text=True,
        check=False,
        timeout=30,
    )


@pytest.mark.parametrize(
    "function,setting",
    [
        ("host_get", "HOST_PROFILE"),
        ("host_get_lines", "HOST_PROFILE"),
        ("remote_get", "REMOTE_PROFILE"),
    ],
)
@pytest.mark.parametrize("value", [None, "", "nondefault-profile.json"])
def test_service_profile_functions_refuse_missing_and_forward_override(
    bash_executable,
    tmp_path,
    function,
    setting,
    value,
):
    file = Path(__file__).resolve().parents[2] / "scripts/vast/common.sh"
    definition = next(
        line
        for line in file.read_text(encoding="utf-8").splitlines()
        if line.startswith(function + "()")
    )
    result = isolated_bash(
        bash_executable,
        tmp_path,
        'ROOT=.\nvast_host_capture() { printf "%s\\n" "$@"; }\n'
        + definition
        + "\n"
        + function
        + " fixture\n",
        {} if value is None else {setting: value},
    )
    if value:
        assert result.returncode == 0 and value in result.stdout.splitlines()
    else:
        assert result.returncode != 0


@pytest.mark.parametrize("setting", ["BASE_CONFIG", "EMBEDDING_BASE_CONFIG"])
@pytest.mark.parametrize("value", [None, "", "nondefault.yaml"])
def test_profile_step_requires_both_explicit_base_profiles(
    bash_executable, tmp_path, setting, value
):
    file = Path(__file__).resolve().parents[2] / "scripts/vast/bootstrap.sh"
    text = file.read_text(encoding="utf-8")
    start = text.index("step_profile() {")
    end = text.index("\n}", start) + 2
    values = {"BASE_CONFIG": "selected.yaml", "EMBEDDING_BASE_CONFIG": "embedding.yaml"}
    if value is None:
        del values[setting]
    else:
        values[setting] = value
    result = isolated_bash(
        bash_executable,
        tmp_path,
        "ROOT=.\nHOST_PROFILE=selected.json\nPROFILE_PATH=derived.yaml\n"
        "VAST_EMBEDDING_PROFILE_OUT=embedding-derived.yaml\nDRY_RUN=1\n"
        'venv_python() { printf "labelled-python"; }\n'
        'run() { printf "%s\\n" "$@"; }\nmake_dirs() { :; }\n'
        + text[start:end]
        + "\nstep_profile\n",
        values,
    )
    if value:
        assert result.returncode == 0 and value in result.stdout.splitlines()
    else:
        assert result.returncode != 0


@pytest.mark.parametrize(
    "value,accepted",
    [(None, False), ("", False), ("-1", False), ("x", False), ("0", True), ("7", True)],
)
def test_fetch_jobs_has_no_hidden_default(bash_executable, tmp_path, value, accepted):
    file = Path(__file__).resolve().parents[2] / "scripts/vast/bootstrap.sh"
    text = file.read_text(encoding="utf-8")
    start = text.index('case "${FETCH_JOBS}" in')
    end = text.index("\nesac", start) + len("\nesac")
    result = isolated_bash(
        bash_executable,
        tmp_path,
        'die() { printf "%s\\n" "$*" >&2; exit 2; }\n'
        + text[start:end]
        + '\nprintf "%s" "$FETCH_JOBS"\n',
        {} if value is None else {"FETCH_JOBS": value},
    )
    assert (result.returncode == 0) is accepted
    if accepted:
        assert result.stdout == value


@pytest.mark.parametrize(
    ("function", "setting", "value"),
    [
        ("step_artifacts_flux", "FLUX_ROUTE_ID", "nondefault-route"),
        ("step_artifacts_qwen21", "QWEN_BOOTSTRAP_PROFILE", "scripts/nondefault-profile.json"),
    ],
)
@pytest.mark.parametrize("state", ["missing", "empty", "configured"])
def test_artifact_steps_require_and_honor_the_explicit_input(
    bash_executable: str, tmp_path: Path, function: str, setting: str, value: str, state: str
) -> None:
    script = Path(__file__).resolve().parents[2] / "scripts/vast/bootstrap.sh"
    text = script.read_text(encoding="utf-8")
    start = text.index(function + "() {")
    end = text.index("\n}", start) + len("\n}")
    # Execute only the selected function: run prints argv, it never launches its command.
    program = tmp_path / "bootstrap-input.sh"
    program.write_text(
        "set -eu\nROOT=.\nPROFILE_PATH=fixture\n"
        "venv_python() { printf 'fixture-python'; }\n"
        "run() { printf '%s\\n' \"$@\"; }\n" + text[start:end] + "\n" + function + "\n",
        encoding="utf-8",
        newline="\n",
    )
    env = {key: os.environ[key] for key in ("SystemRoot", "PATH") if key in os.environ}
    env.update(HOME=str(tmp_path), TEMP=str(tmp_path), TMP=str(tmp_path))
    if state != "missing":
        env[setting] = value if state == "configured" else ""
    result = subprocess.run(
        [bash_executable, "--noprofile", "--norc", str(program)],
        env=env,
        capture_output=True,
        text=True,
        check=False,
        timeout=30,
    )
    if state == "configured":
        assert result.returncode == 0, result.stderr
        assert value in result.stdout.splitlines()
    else:
        assert result.returncode != 0
