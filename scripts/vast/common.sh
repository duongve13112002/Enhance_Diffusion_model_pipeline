#!/usr/bin/env bash
# Shared helpers for the Vast.ai host kit. Source it; do not execute it.
# Everything it exports keeps every cache, temp tree and tool home under the project root.
# shellcheck shell=bash

if [ -n "${VAST_COMMON_LOADED:-}" ]; then
  return 0
fi
VAST_COMMON_LOADED=1

VAST_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ROOT="$(cd "${VAST_DIR}/../.." && pwd)"

# Pinned tool versions: one place, checked against requirements files by tests/unit/test_vast_kit.py.
TORCH_VERSION="2.14.0"
TORCHVISION_VERSION="0.29.0"
TORCH_INDEX_URL="https://download.pytorch.org/whl/cu130"
UV_VERSION="0.12.19"
# Build tools used only when the host lacks cmake (installed into .venv, never globally).
CMAKE_PIP_VERSION="4.4.3"
NINJA_PIP_VERSION="1.13.2"
# Approved Linux cp312 manylinux_2_28 x86_64 pysqlite3 wheel (docs/dependencies-and-environments.md).
SQLITE_WHEEL_VERSION="0.6.1"
SQLITE_WHEEL_SHA256="0665dae735a06b78ef608d316c0f1664bb89b607270c716e2f91b3b0a40bf29f"

# The derived profile name follows the host profile (configs/vast/<gpu>-host.json ->
# configs/evaluation/vast-<gpu>.local.yaml) unless VAST_PROFILE_OUT is set explicitly.
VAST_PROFILE_OUT_FIXED="${VAST_PROFILE_OUT:-}"
set_host_profile() {
  HOST_PROFILE="$1"
  if [ -n "${VAST_PROFILE_OUT_FIXED}" ]; then
    VAST_PROFILE_OUT="${VAST_PROFILE_OUT_FIXED}"
  else
    local base
    base="$(basename "${HOST_PROFILE}" .json)"
    VAST_PROFILE_OUT="configs/evaluation/vast-${base%-host}.local.yaml"
  fi
}
set_host_profile "${HOST_PROFILE:-configs/vast/l40s-host.json}"
STATE_DIR="${ROOT}/.tmp/vast/state"
LOG_DIR="${ROOT}/.tmp/vast/logs"
DRY_RUN="${DRY_RUN:-0}"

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
  # The wheelhouse and build trees are project-root siblings (CLAUDE.md section 4).
  export CMAKE_BUILD_PARALLEL_LEVEL="${CMAKE_BUILD_PARALLEL_LEVEL:-8}"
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
    "${ROOT}/.cache/home" "${ROOT}/.cache/mypy" "${ROOT}/.tmp" "${STATE_DIR}" "${LOG_DIR}" \
    "${ROOT}/models" "${ROOT}/runs/vast" "${ROOT}/runs/vast-inputs" "${ROOT}/wheelhouse" \
    "${ROOT}/build"
  if [ "${DRY_RUN}" != "1" ]; then
    mkdir -p "${ROOT}/.secrets"
    chmod 700 "${ROOT}/.secrets"
  fi
}

# Resumability: a step writes its marker only after it succeeded.
step_done() { [ -f "${STATE_DIR}/$1.done" ]; }
mark_done() {
  if [ "${DRY_RUN}" != "1" ]; then
    mkdir -p "${STATE_DIR}"
    date -u +%Y-%m-%dT%H:%M:%SZ >"${STATE_DIR}/$1.done"
  fi
}

venv_python() { printf '%s\n' "${ROOT}/.venv/bin/python"; }

# Project-local HF token file exists (existence only; the content is never read here).
have_hf_token() { [ -f "${ROOT}/.secrets/huggingface.token" ]; }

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

stop_group() {
  local pid="$1" waited=0
  [ "${DRY_RUN}" = "1" ] && return 0
  if kill -0 "${pid}" 2>/dev/null; then
    kill -TERM -- "-${pid}" 2>/dev/null || kill -TERM "${pid}" 2>/dev/null || true
    while kill -0 "${pid}" 2>/dev/null && [ "${waited}" -lt 30 ]; do
      sleep 1
      waited=$((waited + 1))
    done
    if kill -0 "${pid}" 2>/dev/null; then
      kill -KILL -- "-${pid}" 2>/dev/null || kill -KILL "${pid}" 2>/dev/null || true
    fi
  fi
}

# Wait for an HTTP 200 on a URL (loopback health endpoints), bounded.
wait_http_ok() {
  local url="$1" limit="$2" waited=0
  [ "${DRY_RUN}" = "1" ] && { printf '+ wait_http_ok %q %q\n' "${url}" "${limit}"; return 0; }
  until curl --silent --fail --max-time 5 "${url}" >/dev/null 2>&1; do
    sleep 3
    waited=$((waited + 3))
    [ "${waited}" -lt "${limit}" ] || return 1
  done
}

# The host profile helper (works with the venv interpreter or, before it exists, python3).
vast_host_cmd() {
  local py
  if [ -x "$(venv_python)" ]; then
    py="$(venv_python)"
  else
    py="$(command -v python3 || true)"
    if [ -z "${py}" ]; then
      [ "${DRY_RUN}" = "1" ] || die "python3 is required for the preflight"
      py="python3"
    fi
    export PYTHONPATH="${ROOT}/src${PYTHONPATH:+:${PYTHONPATH}}"
  fi
  run "${py}" -B -m image_correction.vast_host "$@"
}
