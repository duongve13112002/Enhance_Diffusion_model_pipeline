#!/usr/bin/env bash
# Shared helpers for the Vast.ai host kit. Source it; do not execute it.
# Everything it exports keeps every cache, temp tree and tool home under the project root.
#
# Strict-mode policy (tested in tests/unit/test_vast_kit.py): this file switches
# `set -euo pipefail` on for the sourcing script, and every entry script also starts with it.
# A step function runs in its own subshell and its exit status is read afterwards, so a failing
# command inside a step stops that step (errexit is never suppressed by an `||` or `if` around
# the call) and `run_step` writes no completion marker for it. Exit status 3 means `not_run`.
# shellcheck shell=bash

if [ -n "${VAST_COMMON_LOADED:-}" ]; then
  return 0
fi
VAST_COMMON_LOADED=1
set -euo pipefail

VAST_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ROOT="$(cd "${VAST_DIR}/../.." && pwd)"

# Pinned tool versions: one place, checked against requirements files by tests/unit/test_vast_kit.py.
TORCH_VERSION="2.14.0"
TORCHVISION_VERSION="0.29.0"
TORCH_INDEX_URL="https://download.pytorch.org/whl/cu130"
# The uv release binary: fetched over HTTPS and verified against the release's published sha256
# (the .sha256 asset of https://github.com/astral-sh/uv/releases/tag/0.12.19), never piped to a shell.
UV_VERSION="0.12.19"
UV_SHA256="23bf5552d220e0842b65c862097b2ebaeba0064b74eda5e565e77fd25969d8c8"
UV_URL="https://github.com/astral-sh/uv/releases/download/${UV_VERSION}/uv-x86_64-unknown-linux-gnu.tar.gz"
# Build tools used only when the host lacks cmake (installed into .venv, never globally).
CMAKE_PIP_VERSION="4.4.3"
NINJA_PIP_VERSION="1.13.2"
# Approved Linux cp312 manylinux_2_28 x86_64 pysqlite3 wheel (docs/dependencies-and-environments.md).
SQLITE_WHEEL_VERSION="0.6.1"
SQLITE_WHEEL_SHA256="0665dae735a06b78ef608d316c0f1664bb89b607270c716e2f91b3b0a40bf29f"
# The first-bootstrap-step helpers run on the host's own python3: vast_host.py is written for 3.10.
HELPER_MIN_PYTHON="3.10"
# The pinned uv binary the python step unpacks (all caches stay below the project root).
UV_BIN="${ROOT}/.cache/uv-bin/uv"

# The derived profile names follow the host profile (configs/vast/<gpu>-host.json ->
# configs/evaluation/vast-<gpu>.local.yaml and vast-<gpu>-embedding.local.yaml, the embedding
# service profile of decision 426) unless VAST_PROFILE_OUT / VAST_EMBEDDING_PROFILE_OUT is set.
VAST_PROFILE_OUT_FIXED="${VAST_PROFILE_OUT:-}"
VAST_EMBEDDING_PROFILE_OUT_FIXED="${VAST_EMBEDDING_PROFILE_OUT:-}"
set_host_profile() {
  HOST_PROFILE="$1"
  local base
  base="$(basename "${HOST_PROFILE}" .json)"
  if [ -n "${VAST_PROFILE_OUT_FIXED}" ]; then
    VAST_PROFILE_OUT="${VAST_PROFILE_OUT_FIXED}"
  else
    VAST_PROFILE_OUT="configs/evaluation/vast-${base%-host}.local.yaml"
  fi
  if [ -n "${VAST_EMBEDDING_PROFILE_OUT_FIXED}" ]; then
    VAST_EMBEDDING_PROFILE_OUT="${VAST_EMBEDDING_PROFILE_OUT_FIXED}"
  else
    VAST_EMBEDDING_PROFILE_OUT="configs/evaluation/vast-${base%-host}-embedding.local.yaml"
  fi
}
HOST_PROFILE="${HOST_PROFILE:-}"
VAST_PROFILE_OUT="${VAST_PROFILE_OUT_FIXED}"
VAST_EMBEDDING_PROFILE_OUT="${VAST_EMBEDDING_PROFILE_OUT_FIXED}"
if [ -n "${HOST_PROFILE}" ]; then set_host_profile "${HOST_PROFILE}"; fi
STATE_DIR="${ROOT}/.tmp/vast/state"
RESULT_DIR="${ROOT}/.tmp/vast/results"
LOG_DIR="${ROOT}/.tmp/vast/logs"
DRY_RUN="${DRY_RUN:-0}"
DEADLINE_MINUTES="${DEADLINE_MINUTES:-}"

log() { printf '[%s] %s\n' "$(date -u +%H:%M:%S)" "$*"; }
warn() { printf '[%s] WARN: %s\n' "$(date -u +%H:%M:%S)" "$*" >&2; }
die() { printf '[%s] ERROR: %s\n' "$(date -u +%H:%M:%S)" "$*" >&2; exit 1; }

# Print the command; run it unless --dry-run. Arguments are never re-parsed by a shell.
run() {
  printf '+'
  printf ' %q' "$@"
  printf '\n'
  if [ "${DRY_RUN}" = "1" ]; then
    return 0
  fi
  "$@"
}

# Create a directory tree (a dry run only prints it).
make_dirs() {
  if [ "${DRY_RUN}" = "1" ]; then
    printf '+ mkdir -p'
    printf ' %q' "$@"
    printf '\n'
    return 0
  fi
  mkdir -p "$@"
}

export_project_env() {
  # Every library and subprocess cache lives below the project root (CLAUDE.md section 6).
  export PYTHONNOUSERSITE=1
  export PYTHONDONTWRITEBYTECODE=1
  export PIP_REQUIRE_VIRTUALENV=0
  export PIP_CACHE_DIR="${ROOT}/.cache/pip"
  export PIP_DISABLE_PIP_VERSION_CHECK=1
  export HF_HOME="${ROOT}/.cache/huggingface"
  export HF_HUB_CACHE="${ROOT}/.cache/huggingface/hub"
  export HF_HUB_DISABLE_TELEMETRY=1
  export XDG_CACHE_HOME="${ROOT}/.cache/xdg"
  export XDG_CONFIG_HOME="${ROOT}/.cache/xdg-config"
  export XDG_DATA_HOME="${ROOT}/.cache/xdg-data"
  export TORCH_HOME="${ROOT}/.cache/torch"
  export TRITON_CACHE_DIR="${ROOT}/.cache/triton"
  export TORCHINDUCTOR_CACHE_DIR="${ROOT}/.cache/inductor"
  export CUDA_CACHE_PATH="${ROOT}/.cache/cuda"
  export CCACHE_DIR="${ROOT}/.cache/ccache"
  export MPLCONFIGDIR="${ROOT}/.cache/matplotlib"
  export UV_CACHE_DIR="${ROOT}/.cache/uv"
  export UV_PYTHON_INSTALL_DIR="${ROOT}/.cache/uv-python"
  export CARGO_HOME="${ROOT}/.cache/cargo"
  export RUSTUP_HOME="${ROOT}/.cache/rustup"
  export HOME="${ROOT}/.cache/home"
  export TMPDIR="${ROOT}/.tmp"
  export TEMP="${ROOT}/.tmp"
  export TMP="${ROOT}/.tmp"
  export MYPY_CACHE_DIR="${ROOT}/.cache/mypy"
  # The llama.cpp build uses the host profile's llama_build_jobs once a step has read it.
  if [ -n "${BUILD_JOBS:-}" ]; then
    export CMAKE_BUILD_PARALLEL_LEVEL="${BUILD_JOBS}"
  fi
  # A CUDA toolkit outside the non-login PATH was located by the prereqs step.
  if [ -f "${ROOT}/.tmp/vast/cuda-bin-dir" ]; then
    local cuda_dir
    cuda_dir="$(<"${ROOT}/.tmp/vast/cuda-bin-dir")"
    case ":${PATH}:" in
      *":${cuda_dir}:"*) ;;
      *) export PATH="${cuda_dir}:${PATH}" ;;
    esac
  fi
  # The project venv (and any cmake/ninja wheel in it) comes first on PATH once it exists.
  if [ -d "${ROOT}/.venv/bin" ]; then
    export PATH="${ROOT}/.venv/bin:${PATH}"
  fi
  if command -v nvcc >/dev/null 2>&1 && [ -z "${CUDA_HOME:-}" ]; then
    CUDA_HOME="$(dirname "$(dirname "$(readlink -f "$(command -v nvcc)")")")"
    export CUDA_HOME
  fi
}

layout_dirs() {
  make_dirs \
    "${ROOT}/.cache/pip" "${ROOT}/.cache/huggingface/hub" "${ROOT}/.cache/xdg" \
    "${ROOT}/.cache/xdg-config" "${ROOT}/.cache/xdg-data" "${ROOT}/.cache/torch" \
    "${ROOT}/.cache/triton" "${ROOT}/.cache/inductor" "${ROOT}/.cache/cuda" \
    "${ROOT}/.cache/ccache" "${ROOT}/.cache/matplotlib" "${ROOT}/.cache/uv" \
    "${ROOT}/.cache/uv-python" "${ROOT}/.cache/cargo" "${ROOT}/.cache/rustup" \
    "${ROOT}/.cache/home" "${ROOT}/.cache/mypy" "${ROOT}/.tmp" "${STATE_DIR}" "${RESULT_DIR}" \
    "${LOG_DIR}" "${ROOT}/models" "${ROOT}/runs/vast" "${ROOT}/runs/vast-inputs" \
    "${ROOT}/wheelhouse" "${ROOT}/build"
  if [ "${DRY_RUN}" != "1" ]; then
    mkdir -p "${ROOT}/.secrets"
    chmod 700 "${ROOT}/.secrets"
  fi
}

# --- completion markers: bound to the checkout commit and the host profile bytes -------------

current_commit() { git -C "${ROOT}" rev-parse HEAD 2>/dev/null || printf 'unknown'; }
profile_digest() { sha256sum "${ROOT}/${HOST_PROFILE:?--host-profile is required}" | cut -d' ' -f1; }
marker_binding() { printf 'commit=%s profile=%s' "$(current_commit)" "$(profile_digest)"; }

# A step counts as done only when its marker names the current commit and profile digest, so a
# new checkout or an edited profile repeats the step instead of trusting a stale marker.
step_done() {
  local marker="${STATE_DIR}/$1.done"
  [ -f "${marker}" ] && [ "$(head -n 1 "${marker}")" = "$(marker_binding)" ]
}
mark_done() {
  if [ "${DRY_RUN}" != "1" ]; then
    mkdir -p "${STATE_DIR}"
    { marker_binding; printf '\n'; date -u +%Y-%m-%dT%H:%M:%SZ; } >"${STATE_DIR}/$1.done"
  fi
}

in_list() { case ",$2," in *",$1,"*) return 0 ;; *) return 1 ;; esac; }

# Run one step function in its own subshell with errexit active, then read its status into
# STEP_CODE. Status 0 writes the marker; 3 is `not_run` (a missing credential, input or the
# rental deadline); anything else is a failure and writes no marker. Uses ONLY, SKIP and FORCE.
#
# run_step always returns 0 and MUST be called as a plain statement, never after `if`, `!`,
# `&&` or `||`: bash ignores errexit for everything inside a function called in such a context,
# including a subshell that runs `set -e` itself (tests/unit/test_vast_kit.py proves it).
STEP_CODE=0
run_step() {
  local name="$1" fn="step_${1//-/_}"
  STEP_CODE=0
  if [ -n "${ONLY:-}" ] && ! in_list "${name}" "${ONLY}"; then return 0; fi
  if [ -n "${SKIP:-}" ] && in_list "${name}" "${SKIP}"; then log "skip ${name} (--skip)"; return 0; fi
  if step_done "${name}" && [ "${FORCE:-0}" != 1 ]; then log "skip ${name} (already done)"; return 0; fi
  if ! deadline_allows "${name}"; then
    warn "not_run ${name}: the remaining rental time is shorter than its estimate"
    STEP_CODE=3
    return 0
  fi
  log "=== step ${name}"
  set +e
  ( set -euo pipefail; "${fn}" )
  STEP_CODE=$?
  set -e
  if [ "${STEP_CODE}" = 0 ]; then
    mark_done "${name}"
  fi
  return 0
}

venv_python() { printf '%s\n' "${ROOT}/.venv/bin/python"; }

# The Python 3.12 interpreter the python step selected (state file written only on success).
python312_path() {
  local recorded
  [ -f "${STATE_DIR}/python312.path" ] || die "run 'bootstrap.sh --only python' first (no recorded Python 3.12)"
  recorded="$(<"${STATE_DIR}/python312.path")"
  [ -x "${recorded}" ] || die "the recorded Python 3.12 (${recorded}) is not executable; repeat the python step"
  printf '%s\n' "${recorded}"
}

# Project-local HF token file exists (existence only; the content is never read here).
TOKEN_FILE="${ROOT}/.secrets/huggingface.token"
have_hf_token() { [ -f "${TOKEN_FILE}" ]; }

# Verify a file hash with sha256sum; abort on mismatch.
check_sha256() {
  local expected="$1" file="$2" actual
  if [ "${DRY_RUN}" = "1" ]; then
    printf '+ sha256sum -c (dry-run) %q %q\n' "${expected}" "${file}"
    return 0
  fi
  actual="$(sha256sum "${file}" | cut -d' ' -f1)"
  [ "${actual}" = "${expected}" ] || die "sha256 mismatch for ${file}"
}

# --- host profile helper (stdlib python; pre-venv it runs on the host's python3) -------------

require_helper_python() {
  local py
  py="$(command -v python3 || true)"
  [ -n "${py}" ] || die "python3 is required (the host helper needs Python ${HELPER_MIN_PYTHON}+)"
  "${py}" -c "import sys; sys.exit(0 if sys.version_info >= tuple(map(int, '${HELPER_MIN_PYTHON}'.split('.'))) else 1)" \
    || die "python3 on this host is older than ${HELPER_MIN_PYTHON}; use an Ubuntu 22.04 or newer image"
}

# Print the interpreter (venv when it exists, else python3 with the source tree on PYTHONPATH).
helper_python() {
  if [ -x "$(venv_python)" ]; then
    venv_python
  else
    local py
    py="$(command -v python3 || true)"
    if [ -z "${py}" ]; then
      [ "${DRY_RUN}" = "1" ] || die "python3 is required for the host helper"
      py="python3"
    fi
    printf '%s\n' "${py}"
  fi
}

# Run the host helper and print its stdout (no command echo; for $(...) capture). A carriage
# return from a Windows test interpreter is stripped so captured values compare cleanly.
vast_host_capture() {
  local py
  py="$(helper_python)"
  if [ ! -x "$(venv_python)" ]; then
    [ "${DRY_RUN}" = "1" ] || require_helper_python
    PYTHONPATH="${ROOT}/src${PYTHONPATH:+:${PYTHONPATH}}" "${py}" -B -m image_correction.vast_host "$@" | tr -d '\r'
  else
    "${py}" -B -m image_correction.vast_host "$@" | tr -d '\r'
  fi
}

# Run the host helper with the command echoed first (dry runs print and skip it).
vast_host_cmd() {
  local py
  py="$(helper_python)"
  if [ ! -x "$(venv_python)" ]; then
    [ "${DRY_RUN}" = "1" ] || require_helper_python
    export PYTHONPATH="${ROOT}/src${PYTHONPATH:+:${PYTHONPATH}}"
  fi
  run "${py}" -B -m image_correction.vast_host "$@"
}

# One host profile value by dotted key, or one list element per line.
host_get() { vast_host_capture get --project-root "${ROOT}" --host-profile "${HOST_PROFILE:?--host-profile is required}" "$1"; }
host_get_lines() { vast_host_capture get --project-root "${ROOT}" --host-profile "${HOST_PROFILE:?--host-profile is required}" --lines "$1"; }
# Option (b) remote-service profile (service ids, proxy ports, identities, service key files).
REMOTE_PROFILE="${REMOTE_PROFILE:-}"
remote_get() { vast_host_capture json-get --project-root "${ROOT}" --file "${REMOTE_PROFILE:?--remote-profile is required}" "$1"; }
host_flag_true() { case "$(host_get "$1")" in true|True) return 0 ;; *) return 1 ;; esac; }

# The rental deadline guard: refuse a step whose profile estimate exceeds the remaining time.
# A dry run never refuses. Without a recorded session start the elapsed time is zero.
deadline_allows() {
  [ "${DRY_RUN}" = "1" ] && return 0
  local args=(deadline-check --project-root "${ROOT}" --host-profile "${HOST_PROFILE}" --step "$1")
  [ -z "${DEADLINE_MINUTES}" ] || args+=(--deadline-minutes "${DEADLINE_MINUTES}")
  # Exit 3 is a refusal; any other failure (unknown step id, unreadable profile) stops the run.
  local code=0
  vast_host_capture "${args[@]}" >/dev/null || code=$?
  case "${code}" in
    0) return 0 ;;
    3) return 1 ;;
    *) die "deadline-check failed for step $1 (exit ${code})" ;;
  esac
}

# --- process-group helpers for the long-lived runtimes (llama-server is managed by the project) ---

# Start a command in its own session so the whole group can be stopped. Sets STARTED_PID.
start_group() {
  local logfile="$1"
  shift
  if [ "${DRY_RUN}" = "1" ]; then
    printf '+ setsid'
    printf ' %q' "$@"
    printf ' > %q\n' "${logfile}"
    STARTED_PID=0
    return 0
  fi
  setsid "$@" >"${logfile}" 2>&1 &
  STARTED_PID=$!
}

# Like start_group, with one secret passed in the environment variable VAR read from KEYFILE
# inside the child: the value never appears in an argument vector (ps, /proc/<pid>/cmdline).
start_group_with_key() {
  local logfile="$1" var="$2" keyfile="$3"
  shift 3
  if [ "${DRY_RUN}" = "1" ]; then
    printf '+ (export %s=<key from file>; setsid' "${var}"
    printf ' %q' "$@"
    printf ') > %q\n' "${logfile}"
    STARTED_PID=0
    return 0
  fi
  (
    secret="$(<"${keyfile}")"
    export "${var}=${secret}"
    unset secret
    exec setsid "$@" >"${logfile}" 2>&1
  ) &
  STARTED_PID=$!
}

# True while any process of the group led by $1 exists. A leader that exited on SIGTERM does not
# end the group: a member that ignores SIGTERM still holds its GPU memory. (Without group
# support the leader alone is probed.)
group_alive() {
  kill -0 -- "-$1" 2>/dev/null || kill -0 "$1" 2>/dev/null
}

# TERM the group, wait the profile's grace period, then KILL whatever is left of the GROUP (not
# only the leader). A group that is already gone is fine; a group that survives KILL is
# reported (the VRAM check then fails the run).
stop_group() {
  local pid="$1" grace="${2:-}" waited=0
  [ "${DRY_RUN}" = "1" ] && return 0
  [ "${pid}" != 0 ] || return 0
  group_alive "${pid}" || return 0
  if [ -z "${grace}" ]; then grace="$(host_get vram.terminate_grace_seconds)"; fi
  kill -TERM -- "-${pid}" 2>/dev/null || kill -TERM "${pid}" 2>/dev/null || true
  while group_alive "${pid}" && [ "${waited}" -lt "${grace%.*}" ]; do
    sleep 1
    waited=$((waited + 1))
  done
  if group_alive "${pid}"; then
    kill -KILL -- "-${pid}" 2>/dev/null || kill -KILL "${pid}" 2>/dev/null || true
    sleep 1
  fi
  if group_alive "${pid}"; then
    warn "process group ${pid} survived SIGKILL"
  fi
}
