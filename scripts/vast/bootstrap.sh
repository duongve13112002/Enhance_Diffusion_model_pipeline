#!/usr/bin/env bash
# Bootstrap a fresh Vast.ai Linux GPU host (R3-VAST-READY): preflight, project-root caches,
# Python 3.12, .venv with the pinned cu130 profile, the Qwen3.8-27B VLM, llama.cpp b10883
# built for the host GPU, SAM 3 and the managed editor artifacts, and the derived profile.
#
# Idempotent and resumable: each step writes .tmp/vast/state/<step>.done only after it
# succeeded; rerun the script and finished steps are skipped (--force repeats them).
# Nothing is installed globally and nothing is read from or written to .secrets/ except an
# existence check of the Hugging Face token file.
#
# Usage: scripts/vast/bootstrap.sh [--dry-run] [--only step[,step...]] [--skip step[,step...]]
#                                  [--force] [--list] [--host-profile PATH]
set -euo pipefail

# shellcheck source=scripts/vast/common.sh
source "$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)/common.sh"

STEPS=(preflight layout python venv torch deps profile editor-deps artifacts-vlm artifacts-sam3 artifacts-flux artifacts-qwen21 verify)
ONLY=""
SKIP=""
FORCE=0
FAILED_SOFT=()

usage() {
  sed -n '2,15p' "${BASH_SOURCE[0]}" | sed 's/^# \{0,1\}//'
  printf 'Steps: %s\n' "${STEPS[*]}"
}

while [ "$#" -gt 0 ]; do
  case "$1" in
    --dry-run) DRY_RUN=1 ;;
    --only) ONLY="${2:?--only needs a step list}"; shift ;;
    --skip) SKIP="${2:?--skip needs a step list}"; shift ;;
    --force) FORCE=1 ;;
    --host-profile) set_host_profile "${2:?--host-profile needs a path}"; shift ;;
    --list) printf '%s\n' "${STEPS[@]}"; exit 0 ;;
    -h|--help) usage; exit 0 ;;
    *) die "unknown argument: $1" ;;
  esac
  shift
done

in_list() { case ",$2," in *",$1,"*) return 0 ;; *) return 1 ;; esac; }

validate_names() {
  local name known
  for name in ${1//,/ }; do
    known=0
    for step in "${STEPS[@]}"; do [ "${step}" = "${name}" ] && known=1; done
    [ "${known}" = 1 ] || die "unknown step: ${name} (see --list)"
  done
}
[ -z "${ONLY}" ] || validate_names "${ONLY}"
[ -z "${SKIP}" ] || validate_names "${SKIP}"

export DRY_RUN
export_project_env
cd "${ROOT}"
PROFILE_PATH="${VAST_PROFILE_OUT}"
CUDA_ARCH="$(sed -n 's/.*"cuda_architecture": *"\([0-9]*\)".*/\1/p' "${HOST_PROFILE}" | head -n1)"
BUILD_JOBS="$(sed -n 's/.*"llama_build_jobs": *\([0-9]*\).*/\1/p' "${HOST_PROFILE}" | head -n1)"
[ -n "${CUDA_ARCH}" ] && [ -n "${BUILD_JOBS}" ] || die "host profile lacks cuda_architecture or llama_build_jobs"

# ------------------------------------------------------------------------------------------
# Steps
# ------------------------------------------------------------------------------------------

step_preflight() {
  vast_host_cmd preflight --project-root "${ROOT}" --host-profile "${HOST_PROFILE}"
}

step_layout() {
  layout_dirs
}

step_python() {
  local py312=""
  if command -v python3.12 >/dev/null 2>&1; then
    py312="$(command -v python3.12)"
    log "using system python3.12 at ${py312}"
  else
    log "python3.12 not found; fetching it with pinned uv ${UV_VERSION} into the project root"
    run python3 -m pip install --disable-pip-version-check --no-warn-script-location \
      --target "${ROOT}/.cache/uv-tools" "uv==${UV_VERSION}"
    run env PYTHONPATH="${ROOT}/.cache/uv-tools" python3 -m uv python install 3.12
    if [ "${DRY_RUN}" != "1" ]; then
      py312="$(PYTHONPATH="${ROOT}/.cache/uv-tools" python3 -m uv python find 3.12)"
    else
      py312="<uv python 3.12>"
    fi
  fi
  if [ "${DRY_RUN}" != "1" ]; then
    printf '%s\n' "${py312}" >"${STATE_DIR}/python312.path"
  fi
}

python312_path() {
  if [ -f "${STATE_DIR}/python312.path" ]; then
    cat "${STATE_DIR}/python312.path"
  else
    printf '%s\n' "<python3.12>"
  fi
}

step_venv() {
  local py312
  py312="$(python312_path)"
  if [ ! -x "${ROOT}/.venv/bin/python" ]; then
    run "${py312}" -m venv "${ROOT}/.venv"
  fi
  export PATH="${ROOT}/.venv/bin:${PATH}"
  run "$(venv_python)" -m pip install -r requirements-build.txt
  # llama.cpp needs cmake (and a generator). A host without them gets pinned wheels inside
  # the project .venv; nothing is installed into the operating system.
  if ! command -v cmake >/dev/null 2>&1; then
    log "cmake not found; installing pinned cmake and ninja wheels into .venv"
    run "$(venv_python)" -m pip install --only-binary=:all: \
      "cmake==${CMAKE_PIP_VERSION}" "ninja==${NINJA_PIP_VERSION}"
  fi
}

step_torch() {
  # Same documented command as requirements-embedding-gemma2.txt; the cu130 index is the only
  # one that carries torch 2.14 (cu128 ends at 2.11, cu129 at 2.13).
  run "$(venv_python)" -m pip install --only-binary=:all: --index-url "${TORCH_INDEX_URL}" \
    "torch==${TORCH_VERSION}" "torchvision==${TORCHVISION_VERSION}"
}

step_deps() {
  # Mirrors the Ubuntu CPU CI recipe (.github/workflows/cpu-ci.yml): hash-checked pysqlite3
  # wheel first, then the dev profile (which includes requirements.txt).
  local py
  py="$(venv_python)"
  make_dirs "${ROOT}/wheelhouse/pysqlite3"
  run "${py}" -m pip download --only-binary=:all: --no-deps --dest "${ROOT}/wheelhouse/pysqlite3" \
    "pysqlite3==${SQLITE_WHEEL_VERSION}"
  if [ "${DRY_RUN}" != "1" ]; then
    local wheels
    wheels=("${ROOT}"/wheelhouse/pysqlite3/*.whl)
    [ "${#wheels[@]}" = 1 ] || die "expected exactly one pysqlite3 wheel"
    check_sha256 "${SQLITE_WHEEL_SHA256}" "${wheels[0]}"
  else
    check_sha256 "${SQLITE_WHEEL_SHA256}" "${ROOT}/wheelhouse/pysqlite3/<wheel>"
  fi
  run "${py}" -m pip install --no-index --only-binary=:all: --no-deps \
    --find-links="${ROOT}/wheelhouse/pysqlite3" "pysqlite3==${SQLITE_WHEEL_VERSION}"
  run "${py}" -m pip install --only-binary=:all: -r requirements-dev.txt
}

step_profile() {
  local py
  py="$(venv_python)"
  run "${py}" -B -m image_correction.vast_host profile --project-root "${ROOT}" \
    --host-profile "${HOST_PROFILE}" --base-config configs/dev.yaml --output "${PROFILE_PATH}"
  make_dirs "${ROOT}/runs/vast"
  if [ "${DRY_RUN}" != "1" ]; then
    "${py}" -B -m image_correction.vast_host vram-plan --project-root "${ROOT}" \
      --host-profile "${HOST_PROFILE}" >"${ROOT}/runs/vast/vram-plan.json"
  else
    printf '+ vast_host vram-plan > runs/vast/vram-plan.json\n'
  fi
}

step_editor_deps() {
  # Install order from requirements-flux-private-eval.txt and the CI recipe: the editor
  # profile first (Diffusers is an exact Git commit built with the pinned setuptools), then
  # WeeLLM and its binary pins with --no-deps, then the project itself.
  local py
  py="$(venv_python)"
  run "${py}" -m pip install --only-binary=:all: --no-build-isolation -r requirements-editor.txt
  run "${py}" -m pip install --no-deps --no-build-isolation -r requirements-flux-private-eval.txt
  run "${py}" -m pip install --no-build-isolation -e .
  run "${py}" -m pip check
}

step_artifacts_vlm() {
  # Downloads the pinned Qwen3.8-27B GGUF + F16 projector (hash-verified against the registry)
  # and builds llama.cpp b10883 from its pinned revision for the host GPU architecture.
  run "$(venv_python)" -m image_correction qwen-bootstrap --project-root "${ROOT}" \
    --config "${PROFILE_PATH}" --download --build-jobs "${BUILD_JOBS}" \
    --cuda-architecture "${CUDA_ARCH}"
}

step_artifacts_sam3() {
  if ! have_hf_token && [ "${DRY_RUN}" != "1" ]; then
    warn "not_run: .secrets/huggingface.token is absent (facebook/sam3 is gated)"
    return 3
  fi
  run "$(venv_python)" -m image_correction sam3-bootstrap --project-root "${ROOT}" \
    --config "${PROFILE_PATH}" --download --use-hf-token
}

step_artifacts_flux() {
  run "$(venv_python)" -B -m image_correction.vast_host acquire-flux --project-root "${ROOT}" \
    --config "${PROFILE_PATH}" --route-id flux2-klein
}

step_artifacts_qwen21() {
  run "$(venv_python)" -m image_correction qwen21-bootstrap --project-root "${ROOT}" \
    --profile configs/qwen21-package.bootstrap.example.json --download
}

step_verify() {
  # Evidence for the run report plus the checks that cannot run on a CPU machine.
  local py stamp evidence llama
  py="$(venv_python)"
  stamp="$(date -u +%Y%m%d-%H%M%S)"
  evidence="${ROOT}/runs/vast/bootstrap-${stamp}"
  llama="${ROOT}/models/llama.cpp/linux-x86_64-cuda-b10883/llama-server"
  make_dirs "${evidence}"
  if [ "${DRY_RUN}" = "1" ]; then
    printf '+ record evidence in %q: nvidia-smi, uname, os-release, pip freeze, pip check, git HEAD\n' "${evidence}"
    printf '+ %q -c <torch CUDA matmul on device 0, prints arch list>\n' "${py}"
    printf '+ ldd %q (must report no missing libraries); %q --version\n' "${llama}" "${llama}"
    printf '+ %q -B -m image_correction.vast_host gpu-free --project-root %q\n' "${py}" "${ROOT}"
    return 0
  fi
  nvidia-smi >"${evidence}/nvidia-smi.txt" 2>&1 || true
  nvidia-smi --query-gpu=index,name,memory.total,memory.used,driver_version,compute_cap \
    --format=csv,noheader,nounits >"${evidence}/nvidia-smi.csv"
  uname -a >"${evidence}/uname.txt"
  cat /etc/os-release >"${evidence}/os-release.txt" 2>/dev/null || true
  "${py}" -m pip freeze >"${evidence}/pip-freeze.txt"
  "${py}" -m pip check >"${evidence}/pip-check.txt" 2>&1 || warn "pip check reported problems (see evidence)"
  git -C "${ROOT}" rev-parse HEAD >"${evidence}/git-head.txt" 2>&1 || true
  "${py}" -c 'import json, torch
assert torch.cuda.is_available(), "torch cannot see the GPU"
x = torch.randn(256, 256, device="cuda")
y = (x @ x).sum().item()
print(json.dumps({"torch": torch.__version__, "cuda": torch.version.cuda, "device": torch.cuda.get_device_name(0), "capability": list(torch.cuda.get_device_capability(0)), "arch_list": torch.cuda.get_arch_list(), "matmul_finite": y == y}))' \
    | tee "${evidence}/torch-cuda.json"
  if [ -x "${llama}" ]; then
    if ldd "${llama}" | grep -q 'not found'; then
      ldd "${llama}" | grep 'not found' >&2
      die "llama-server has unresolved shared libraries"
    fi
    "${llama}" --version >"${evidence}/llama-version.txt" 2>&1 || warn "llama-server --version failed"
  else
    die "llama-server was not built at ${llama}"
  fi
  "${py}" -B -m image_correction.vast_host gpu-free --project-root "${ROOT}" \
    --host-profile "${HOST_PROFILE}"
  log "evidence written to ${evidence}"
}

# ------------------------------------------------------------------------------------------
# Driver
# ------------------------------------------------------------------------------------------

run_step() {
  local name="$1" fn="step_${1//-/_}" code=0
  if [ -n "${ONLY}" ] && ! in_list "${name}" "${ONLY}"; then return 0; fi
  if [ -n "${SKIP}" ] && in_list "${name}" "${SKIP}"; then log "skip ${name} (--skip)"; return 0; fi
  if step_done "${name}" && [ "${FORCE}" != 1 ]; then log "skip ${name} (already done)"; return 0; fi
  log "=== step ${name}"
  "${fn}" || code=$?
  if [ "${code}" = 0 ]; then
    mark_done "${name}"
    return 0
  fi
  return "${code}"
}

# Steps whose failure must not stop the others (each has a not_run fallback in the plan).
run_soft_step() {
  local name="$1" code=0
  run_step "${name}" || code=$?
  if [ "${code}" != 0 ]; then
    warn "step ${name} did not complete (code ${code}); dependent plan steps become not_run"
    FAILED_SOFT+=("${name}")
  fi
}

SECONDARY_LOG="${LOG_DIR}/secondary-downloads.log"
[ "${DRY_RUN}" = "1" ] || mkdir -p "${LOG_DIR}"
log "project root: ${ROOT}"
log "host profile: ${HOST_PROFILE}  derived profile: ${PROFILE_PATH}  dry-run: ${DRY_RUN}"

if [ -n "${ONLY}" ]; then
  for step in "${STEPS[@]}"; do
    case "${step}" in
      editor-deps|artifacts-sam3|artifacts-flux|artifacts-qwen21) run_soft_step "${step}" ;;
      *) run_step "${step}" ;;
    esac
  done
else
  for step in preflight layout python venv torch deps profile editor-deps; do
    case "${step}" in
      editor-deps) run_soft_step "${step}" ;;
      *) run_step "${step}" ;;
    esac
  done
  if [ "${DRY_RUN}" = "1" ]; then
    # A dry run only prints: list the three downloads inline (no background job, no log file).
    for step in artifacts-sam3 artifacts-flux artifacts-qwen21; do run_soft_step "${step}"; done
    run_step artifacts-vlm
  else
    # The three secondary downloads run in one background chain beside the VLM download and
    # the llama.cpp build (the build is CPU bound, the downloads are network bound).
    (
      set +e
      for step in artifacts-sam3 artifacts-flux artifacts-qwen21; do
        run_soft_step "${step}"
      done
      [ "${#FAILED_SOFT[@]}" = 0 ]
    ) >"${SECONDARY_LOG}" 2>&1 &
    secondary_pid=$!
    run_step artifacts-vlm
    secondary_code=0
    wait "${secondary_pid}" || secondary_code=$?
    sed 's/^/[secondary] /' "${SECONDARY_LOG}" 2>/dev/null || true
    [ "${secondary_code}" = 0 ] || FAILED_SOFT+=("secondary-downloads")
  fi
  run_step verify
fi

if [ "${#FAILED_SOFT[@]}" -gt 0 ]; then
  warn "completed with soft failures: ${FAILED_SOFT[*]}"
  exit 4
fi
log "bootstrap finished"
