#!/usr/bin/env bash
# Bootstrap a fresh Vast.ai Linux GPU host (R3-VAST-READY): preflight, OS prerequisites,
# project-root caches, a sha256-pinned uv and Python 3.12, .venv with the pinned cu130 profile,
# the Qwen3.8-27B VLM, llama.cpp built for the host GPU, every model artifact of the session
# plan (GGUF where a GGUF build exists, decision 505), and the derived profile. The SGLang and
# vLLM-Omni runtimes and the FP8 VLM snapshot are not part of the 8 h round (their install and
# serve scripts stay for later).
#
# Idempotent and resumable: a step writes .tmp/vast/state/<step>.done only after it succeeded,
# and the marker names the checkout commit and the host-profile digest, so a new checkout or
# an edited profile repeats the step (--force repeats it anyway). A failing command inside a
# step stops that step and leaves no marker. Exit status: 0 all steps ok, 4 only non-blocking
# steps failed or were not_run, 1 a blocking step failed.
# Nothing is installed globally except the OS packages named by the host profile (apt, only on
# the rented machine), and nothing is read from or written to .secrets/ except an existence
# check of the Hugging Face token file.
#
# Usage: scripts/vast/bootstrap.sh [--dry-run] [--only step[,step...]] [--skip step[,step...]]
#                                  [--force] [--list] [--host-profile PATH]
#                                  [--fetch-jobs N] [--deadline-minutes N] [--check-args]
# --fetch-jobs 0 runs all selected fetches concurrently. A positive value limits active fetches.
# Artifact steps also require --flux-route-id ID and --qwen-bootstrap-profile PATH.
set -euo pipefail

# shellcheck source=scripts/vast/common.sh
source "$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)/common.sh"

STEPS=(preflight prereqs layout python venv torch deps profile editor-deps artifacts-vlm artifacts-sam3 artifacts-embedding artifacts-sdxl artifacts-flux artifacts-qwen21 artifacts-pool artifacts-dino verify)
# The steps before and after the profile's concurrent "fetch" group (tests keep them equal to it).
PRE_STEPS=(preflight prereqs layout python venv torch deps profile editor-deps)
FETCH_STEPS=(artifacts-vlm artifacts-sam3 artifacts-embedding artifacts-sdxl artifacts-flux artifacts-qwen21 artifacts-pool artifacts-dino)
POST_STEPS=(verify)
ONLY=""
SKIP=""
FORCE=0
CHECK_ARGS=0
FETCH_JOBS=""
FLUX_ROUTE_ID=""
QWEN_BOOTSTRAP_PROFILE=""
BASE_CONFIG=""
EMBEDDING_BASE_CONFIG=""
FAILED=()
NOT_RUN=()
BLOCKING_IDS=""

usage() {
  sed -n '2,18p' "${BASH_SOURCE[0]}" | sed 's/^# \{0,1\}//'
  printf 'Steps: %s\n' "${STEPS[*]}"
}

while [ "$#" -gt 0 ]; do
  case "$1" in
    --dry-run) DRY_RUN=1 ;;
    --check-args) CHECK_ARGS=1 ;;
    --only) ONLY="${2:?--only needs a step list}"; shift ;;
    --skip) SKIP="${2:?--skip needs a step list}"; shift ;;
    --force) FORCE=1 ;;
    --host-profile) set_host_profile "${2:?--host-profile needs a path}"; shift ;;
    --fetch-jobs) FETCH_JOBS="${2:?--fetch-jobs needs a number}"; shift ;;
    --flux-route-id) FLUX_ROUTE_ID="${2:?--flux-route-id needs a route}"; shift ;;
    --qwen-bootstrap-profile) QWEN_BOOTSTRAP_PROFILE="${2:?--qwen-bootstrap-profile needs a path}"; shift ;;
    --base-config) BASE_CONFIG="${2:?--base-config needs a path}"; shift ;;
    --embedding-base-config) EMBEDDING_BASE_CONFIG="${2:?--embedding-base-config needs a path}"; shift ;;
    --deadline-minutes) DEADLINE_MINUTES="${2:?--deadline-minutes needs a number}"; shift ;;
    --list) printf '%s\n' "${STEPS[@]}"; exit 0 ;;
    -h|--help) usage; exit 0 ;;
    *) die "unknown argument: $1" ;;
  esac
  shift
done

validate_names() {
  local name step known
  for name in ${1//,/ }; do
    known=0
    for step in "${STEPS[@]}"; do
      if [ "${step}" = "${name}" ]; then known=1; fi
    done
    [ "${known}" = 1 ] || die "unknown step: ${name} (see --list)"
  done
}
[ -z "${ONLY}" ] || validate_names "${ONLY}"
[ -z "${SKIP}" ] || validate_names "${SKIP}"

selected() {
  { [ -z "${ONLY}" ] || in_list "$1" "${ONLY}"; } &&
    { [ -z "${SKIP}" ] || ! in_list "$1" "${SKIP}"; }
}

selected_fetch=()
for step in "${FETCH_STEPS[@]}"; do
  if selected "${step}"; then selected_fetch+=("${step}"); fi
done
if [ -n "${FETCH_JOBS}" ] || [ "${#selected_fetch[@]}" -gt 1 ]; then
  case "${FETCH_JOBS}" in
    ''|*[!0-9]*) die "--fetch-jobs is required for concurrent fetches and must be a non-negative integer" ;;
  esac
fi
if selected profile; then
  : "${BASE_CONFIG:?--base-config is required}" "${EMBEDDING_BASE_CONFIG:?--embedding-base-config is required}"
fi
if selected artifacts-flux; then : "${FLUX_ROUTE_ID:?--flux-route-id is required}"; fi
if selected artifacts-qwen21; then : "${QWEN_BOOTSTRAP_PROFILE:?--qwen-bootstrap-profile is required}"; fi
: "${HOST_PROFILE:?--host-profile is required}"
[ "${CHECK_ARGS}" = 0 ] || exit 0

export DRY_RUN DEADLINE_MINUTES
export_project_env
cd "${ROOT}"
PROFILE_PATH="${VAST_PROFILE_OUT}"

# --- steps ----------------------------------------------------------------------------------

step_preflight() {
  # Tool lines are skipped here: a fresh image lacks tools until the prereqs step ran.
  vast_host_cmd preflight --project-root "${ROOT}" --host-profile "${HOST_PROFILE}" --skip-tools
}

install_apt_packages() {
  local -a prefix=()
  if [ "$(id -u)" != 0 ] && [ "${DRY_RUN}" != "1" ]; then
    if command -v sudo >/dev/null 2>&1 && sudo -n true 2>/dev/null; then
      prefix=(sudo -n)
    else
      printf 'Run as root, then repeat this step:\n  apt-get update && apt-get install -y --no-install-recommends %s\n' "$*" >&2
      return 1
    fi
  fi
  run "${prefix[@]}" env DEBIAN_FRONTEND=noninteractive apt-get update
  run "${prefix[@]}" env DEBIAN_FRONTEND=noninteractive apt-get install -y --no-install-recommends "$@"
}

step_prereqs() {
  # Installs the OS packages of host.apt_packages when a required tool is missing (only with
  # host.allow_apt_install), then locates nvcc and records its directory for later steps.
  make_dirs "${ROOT}/.tmp/vast"
  require_helper_python_unless_dry
  local required_text packages_text tool
  local -a missing=() packages=()
  required_text="$(host_get_lines host.required_tools)"
  packages_text="$(host_get_lines host.apt_packages)"
  while IFS= read -r tool; do
    case "${tool}" in
      nvcc|nvidia-smi|'') continue ;;
    esac
    if ! command -v "${tool}" >/dev/null 2>&1; then missing+=("${tool}"); fi
  done <<<"${required_text}"
  while IFS= read -r tool; do
    if [ -n "${tool}" ]; then packages+=("${tool}"); fi
  done <<<"${packages_text}"
  if [ "${#missing[@]}" -gt 0 ] || [ "${DRY_RUN}" = "1" ]; then
    if host_flag_true host.allow_apt_install; then
      log "missing tools: ${missing[*]:-none}; installing the profile's apt packages"
      install_apt_packages "${packages[@]}"
    else
      die "missing tools (${missing[*]}); host.allow_apt_install is false. Install: ${packages[*]}"
    fi
  fi
  if ! command -v nvidia-smi >/dev/null 2>&1 && [ "${DRY_RUN}" != "1" ]; then
    die "nvidia-smi is missing: the NVIDIA driver is the image's job; rent a GPU image"
  fi
  if [ "${DRY_RUN}" = "1" ]; then
    printf '+ vast_host find-tool --tool nvcc  (directory -> .tmp/vast/cuda-bin-dir)\n'
  else
    local cuda_dir
    if cuda_dir="$(vast_host_capture find-tool --project-root "${ROOT}" --host-profile "${HOST_PROFILE}" --tool nvcc)"; then
      printf '%s\n' "${cuda_dir}" >"${ROOT}/.tmp/vast/cuda-bin-dir"
      log "nvcc found in ${cuda_dir}"
    else
      die "nvcc not found on PATH or in host.cuda_bin_dirs: rent a CUDA -devel image or install a CUDA 13.0 toolkit (apt: cuda-toolkit-13-0 from NVIDIA's repository)"
    fi
  fi
  export_project_env
  vast_host_cmd preflight --project-root "${ROOT}" --host-profile "${HOST_PROFILE}"
}

require_helper_python_unless_dry() {
  if [ "${DRY_RUN}" != "1" ]; then require_helper_python; fi
}

step_layout() {
  layout_dirs
}

step_python() {
  # uv is fetched as a release binary and checked against its published sha256 (never piped to
  # a shell); it provides Python 3.12 when the host has no venv-capable python3.12 and serves
  # the runtime venvs of the SGLang and vLLM-Omni steps.
  local tarball="${ROOT}/.cache/uv-${UV_VERSION}.tar.gz" py312 version_text
  make_dirs "${ROOT}/.cache/uv-bin" "${STATE_DIR}"
  run curl --fail --silent --show-error --location --retry 3 --output "${tarball}" "${UV_URL}"
  check_sha256 "${UV_SHA256}" "${tarball}"
  run tar -xzf "${tarball}" -C "${ROOT}/.cache/uv-bin" --strip-components=1
  if [ "${DRY_RUN}" != "1" ]; then
    version_text="$("${UV_BIN}" --version)"
    case "${version_text}" in
      "uv ${UV_VERSION}"*) ;;
      *) die "unexpected uv version: ${version_text}" ;;
    esac
    rm -f "${tarball}"
  fi
  if command -v python3.12 >/dev/null 2>&1 && python3.12 -c 'import ensurepip, venv' 2>/dev/null; then
    py312="$(command -v python3.12)"
    log "using system python3.12 at ${py312}"
  else
    log "no venv-capable python3.12; installing it with pinned uv ${UV_VERSION} into the project root"
    run "${UV_BIN}" python install 3.12
    py312="<uv python 3.12>"
    if [ "${DRY_RUN}" != "1" ]; then
      py312="$("${UV_BIN}" --managed-python python find 3.12)"
    fi
  fi
  if [ "${DRY_RUN}" != "1" ]; then
    "${py312}" -c 'import sys; sys.exit(0 if sys.version_info[:2] == (3, 12) else 1)' \
      || die "${py312} is not Python 3.12"
    printf '%s\n' "${py312}" >"${STATE_DIR}/python312.path"
  fi
}

step_venv() {
  # Refuses without the recorded interpreter of the python step (`--only venv` on a fresh
  # checkout fails here instead of building a venv from whatever python3 happens to exist).
  local py312
  if [ "${DRY_RUN}" = "1" ]; then py312="<python3.12>"; else py312="$(python312_path)"; fi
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
  local py
  py="$(venv_python)"
  run "${py}" -m pip install --only-binary=:all: --index-url "${TORCH_INDEX_URL}" \
    "torch==${TORCH_VERSION}" "torchvision==${TORCHVISION_VERSION}"
  if [ "${DRY_RUN}" != "1" ]; then
    # artifact-bound: the cu130 index serves CUDA 13 builds; any other CUDA major is a mistake.
    "${py}" -c 'import sys, torch; sys.exit(0 if (torch.version.cuda or "").startswith("13.") else 1)' \
      || die "the installed torch is not a CUDA 13 build"
  fi
}

step_deps() {
  # Mirrors the Ubuntu CPU CI recipe (.github/workflows/cpu-ci.yml): hash-checked pysqlite3
  # wheel first, then the dev profile (which includes requirements.txt), then the project
  # itself (editable, no dependency resolution) with an import-origin assertion.
  local py wheels
  py="$(venv_python)"
  make_dirs "${ROOT}/wheelhouse/pysqlite3"
  run "${py}" -m pip download --only-binary=:all: --no-deps --dest "${ROOT}/wheelhouse/pysqlite3" \
    "pysqlite3==${SQLITE_WHEEL_VERSION}"
  if [ "${DRY_RUN}" != "1" ]; then
    wheels=("${ROOT}"/wheelhouse/pysqlite3/*.whl)
    [ "${#wheels[@]}" = 1 ] || die "expected exactly one pysqlite3 wheel"
    check_sha256 "${SQLITE_WHEEL_SHA256}" "${wheels[0]}"
  else
    check_sha256 "${SQLITE_WHEEL_SHA256}" "${ROOT}/wheelhouse/pysqlite3/<wheel>"
  fi
  run "${py}" -m pip install --no-index --only-binary=:all: --no-deps \
    --find-links="${ROOT}/wheelhouse/pysqlite3" "pysqlite3==${SQLITE_WHEEL_VERSION}"
  run "${py}" -m pip install --only-binary=:all: -r requirements-dev.txt
  run "${py}" -m pip install --no-build-isolation --no-deps -e .
  if [ "${DRY_RUN}" != "1" ]; then
    "${py}" -c 'import pathlib, sys, image_correction
root = pathlib.Path(sys.argv[1]).resolve()
sys.exit(0 if pathlib.Path(image_correction.__file__).resolve().is_relative_to(root / "src") else 1)' "${ROOT}" \
      || die "image_correction is not imported from this checkout"
  else
    printf '+ assert image_correction is imported from %q/src\n' "${ROOT}"
  fi
  run "${py}" -m pip check
}

step_profile() {
  local py
  py="$(venv_python)"
  run "${py}" -B -m image_correction.vast_host profile --project-root "${ROOT}" \
    --host-profile "${HOST_PROFILE}" --base-config "${BASE_CONFIG:?--base-config is required}" --output "${PROFILE_PATH}" \
    --embedding-base-config "${EMBEDDING_BASE_CONFIG:?--embedding-base-config is required}" \
    --embedding-output "${VAST_EMBEDDING_PROFILE_OUT}"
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
  # WeeLLM and its binary pins with --no-deps. The project itself was installed by `deps`.
  local py
  py="$(venv_python)"
  run "${py}" -m pip install --only-binary=:all: --no-build-isolation -r requirements-editor.txt
  run "${py}" -m pip install --no-deps --no-build-isolation -r requirements-flux-private-eval.txt
  run "${py}" -m pip check
}

step_artifacts_vlm() {
  # Downloads the pinned Qwen3.8-27B GGUF + F16 projector (hash-verified against the registry)
  # and builds llama.cpp b10883 from its pinned revision for the host GPU architecture.
  local build_jobs build_timeout cuda_arch
  build_jobs="$(host_get llama_build_jobs)"
  build_timeout="$(host_get llama_build_timeout_seconds)"
  cuda_arch="$(host_get gpu.cuda_architecture)"
  BUILD_JOBS="${build_jobs}"
  export_project_env
  run "$(venv_python)" -m image_correction qwen-bootstrap --project-root "${ROOT}" \
    --config "${PROFILE_PATH}" --download --build-jobs "${build_jobs}" \
    --build-timeout-seconds "${build_timeout}" --cuda-architecture "${cuda_arch}"
}

step_artifacts_sam3() {
  if [ "${DRY_RUN}" != "1" ] && ! have_hf_token; then
    warn "not_run: .secrets/huggingface.token is absent (facebook/sam3 is gated)"
    exit 3
  fi
  run "$(venv_python)" -m image_correction sam3-bootstrap --project-root "${ROOT}" \
    --config "${PROFILE_PATH}" --download --use-hf-token
}

acquire_profile_manifest() {
  # Download (or verify) the manifest named by one host-profile artifacts key.
  local manifest
  manifest="$(host_get "artifacts.$1")"
  run "$(venv_python)" -B -m image_correction.vast_host acquire-manifest --project-root "${ROOT}" \
    --config "${PROFILE_PATH}" --manifest "${manifest}" --download
}

step_artifacts_embedding() {
  acquire_profile_manifest embedding_manifest
}

step_artifacts_sdxl() {
  acquire_profile_manifest sdxl_manifest
}

step_artifacts_flux() {
  run "$(venv_python)" -B -m image_correction.vast_host acquire-flux --project-root "${ROOT}" \
    --config "${PROFILE_PATH}" --route-id "${FLUX_ROUTE_ID:?--flux-route-id is required}"
}

step_artifacts_qwen21() {
  run "$(venv_python)" -m image_correction qwen21-bootstrap --project-root "${ROOT}" \
    --profile "${QWEN_BOOTSTRAP_PROFILE:?--qwen-bootstrap-profile is required}" --download
}

step_artifacts_pool() {
  # Concept-retrieval pool members (decisions 399, 455): restorer, reranker, gemma2 embedder.
  acquire_profile_manifest restorer_manifest
  acquire_profile_manifest reranker_manifest
  acquire_profile_manifest concept_embedder_manifest
}

step_artifacts_dino() {
  # The DINO listener's pinned snapshot (decision 455: DINO is a stage of the full local pipeline).
  acquire_profile_manifest dino_manifest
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
  nvidia-smi >"${evidence}/nvidia-smi.txt" 2>&1
  nvidia-smi --query-gpu=index,name,memory.total,memory.used,driver_version,compute_cap \
    --format=csv,noheader,nounits >"${evidence}/nvidia-smi.csv"
  uname -a >"${evidence}/uname.txt"
  cat /etc/os-release >"${evidence}/os-release.txt"
  "${py}" -m pip freeze >"${evidence}/pip-freeze.txt"
  "${py}" -m pip check >"${evidence}/pip-check.txt" 2>&1 || warn "pip check reported problems (see evidence)"
  git -C "${ROOT}" rev-parse HEAD >"${evidence}/git-head.txt"
  "${py}" -c 'import json, torch
assert torch.cuda.is_available(), "torch cannot see the GPU"
x = torch.randn(256, 256, device="cuda")
y = (x @ x).sum().item()
print(json.dumps({"torch": torch.__version__, "cuda": torch.version.cuda, "device": torch.cuda.get_device_name(0), "capability": list(torch.cuda.get_device_capability(0)), "arch_list": torch.cuda.get_arch_list(), "matmul_finite": y == y}))' \
    | tee "${evidence}/torch-cuda.json"
  [ -x "${llama}" ] || die "llama-server was not built at ${llama}"
  if ldd "${llama}" | grep -q 'not found'; then
    ldd "${llama}" | grep 'not found' >&2
    die "llama-server has unresolved shared libraries"
  fi
  "${llama}" --version >"${evidence}/llama-version.txt" 2>&1 || warn "llama-server --version failed"
  "${py}" -B -m image_correction.vast_host gpu-free --project-root "${ROOT}" \
    --host-profile "${HOST_PROFILE}"
  log "evidence written to ${evidence}"
}

# --- driver ---------------------------------------------------------------------------------

is_blocking() { case " ${BLOCKING_IDS} " in *" $1 "*) return 0 ;; *) return 1 ;; esac; }

# Record one step outcome; a blocking step that did not succeed ends the run.
record_outcome() {
  local step="$1" code="$2"
  case "${code}" in
    0) return 0 ;;
    3) NOT_RUN+=("${step}") ;;
    *) FAILED+=("${step}") ;;
  esac
  if is_blocking "${step}"; then
    warn "blocking step ${step} did not complete (code ${code}); stopping"
    summarize
    exit 1
  fi
  warn "step ${step} did not complete (code ${code}); dependent plan steps become not_run"
}

summarize() {
  if [ "${#FAILED[@]}" -gt 0 ]; then warn "failed steps: ${FAILED[*]}"; fi
  if [ "${#NOT_RUN[@]}" -gt 0 ]; then warn "not_run steps: ${NOT_RUN[*]}"; fi
}

run_sequential() {
  local step
  for step in "$@"; do
    run_step "${step}"
    record_outcome "${step}" "${STEP_CODE}"
  done
}

run_fetch_member() {
  local step="$1"
  run_step "${step}"
  printf '%s\n' "${STEP_CODE}" >"${RESULT_DIR}/fetch-${step}.rc"
}

# Every fetch logs and records its status, whether it runs alone or in a worker subshell.
run_fetch_group() {
  local step code pid
  local limit="${FETCH_JOBS#"${FETCH_JOBS%%[!0]*}"}" capacity="$#"
  local -a pids=()
  # Compare only values small enough to affect this group, including decimal values with zeros.
  if [ -n "${limit}" ] && [ "${#limit}" -le "${#capacity}" ] && [ "${limit}" -lt "${capacity}" ]; then
    capacity="${limit}"
  fi
  make_dirs "${LOG_DIR}" "${RESULT_DIR}"
  rm -f "${RESULT_DIR}"/fetch-*.rc
  for step in "$@"; do
    if [ "$#" -eq 1 ]; then
      run_fetch_member "${step}" >"${LOG_DIR}/${step}.log" 2>&1
      break
    fi
    if [ "${capacity}" -lt "$#" ]; then
      while [ "$(jobs -rp | wc -l)" -ge "${capacity}" ]; do wait -n || true; done
    fi
    run_fetch_member "${step}" >"${LOG_DIR}/${step}.log" 2>&1 &
    pids+=("$!")
  done
  for pid in "${pids[@]}"; do
    wait "${pid}" || true
  done
  for step in "$@"; do
    sed "s/^/[${step}] /" "${LOG_DIR}/${step}.log" | tail -n 12
    code=1
    if [ -f "${RESULT_DIR}/fetch-${step}.rc" ]; then code="$(<"${RESULT_DIR}/fetch-${step}.rc")"; fi
    record_outcome "${step}" "${code}"
  done
}

log "project root: ${ROOT}"
log "host profile: ${HOST_PROFILE}  derived profile: ${PROFILE_PATH}  dry-run: ${DRY_RUN}"
BLOCKING_IDS="$(vast_host_capture steps --project-root "${ROOT}" --host-profile "${HOST_PROFILE}" --phase bootstrap --blocking yes --ids | tr '\n' ' ')"

# Every selected fetch retains a per-step log, including a single selected member.
if [ "${DRY_RUN}" = "1" ]; then
  run_sequential "${PRE_STEPS[@]}" "${FETCH_STEPS[@]}" "${POST_STEPS[@]}"
else
  run_sequential "${PRE_STEPS[@]}"
  if [ "${#selected_fetch[@]}" -gt 0 ]; then
    run_fetch_group "${selected_fetch[@]}"
  fi
  run_sequential "${POST_STEPS[@]}"
fi

summarize
if [ "${#FAILED[@]}" -gt 0 ] || [ "${#NOT_RUN[@]}" -gt 0 ]; then
  exit 4
fi
log "bootstrap finished"
