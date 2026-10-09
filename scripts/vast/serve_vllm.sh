#!/usr/bin/env bash
# Install and run vLLM-Omni (FLUX.2 Klein 4B) in its own .venv-vllm, loopback only.
#
#   serve_vllm.sh install            create .venv-vllm, install pinned vLLM and vLLM-Omni, fetch
#                                    the hash-verified Diffusers snapshot
#   serve_vllm.sh run [--probe]      start, wait for health, optionally POST one generation, stop
#                                    the process group, verify VRAM release, write a record
#   serve_vllm.sh stop               stop a leftover server recorded in .tmp/vast/vllm.pid
# Global flag: --dry-run (print every command, run nothing).
#
# vLLM-Omni has no Qwen-Image-2.1 pipeline (docs/note/N030 section Part B); this script serves
# FLUX.2 Klein 4B only, the runtime revision named in configs/external-vllm-omni-flux2-klein.example.yaml.
set -euo pipefail

# shellcheck source=scripts/vast/serve_common.sh
source "$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)/serve_common.sh"

# vllm 0.30.0 requires torch==2.13.0 (requirements/cuda.txt at commit ced6857afa0e); pip resolves
# the matching torch build from vLLM's own metadata. vllm-omni 0.30.0rc1 requires vllm 0.30.0 and
# transformers<5.15, which is why this environment is separate from the main .venv.
VLLM_VERSION="0.30.0"
VLLM_OMNI_VERSION="0.30.0rc1"
VENV_REL=".venv-vllm"
MANIFEST_REL="configs/artifacts/external-flux2-klein-4b-diffusers-e7b7dc27f91deacad38e78976d1f2b499d76a294.json"
MODEL_REL="models/external/flux2-klein-4b-diffusers"
SERVED_MODEL_NAME="flux.2-klein-4b"
KEY_REL=".secrets/vllm-omni-images.api-key"

command_name="${1:-}"
[ -n "${command_name}" ] || die "usage: serve_vllm.sh install|run|stop [--probe] [--dry-run]"
shift
PROBE=0
while [ "$#" -gt 0 ]; do
  case "$1" in
    --dry-run) DRY_RUN=1 ;;
    --probe) PROBE=1 ;;
    --host-profile) set_host_profile "${2:?--host-profile needs a path}"; shift ;;
    *) die "unknown argument: $1" ;;
  esac
  shift
done
export DRY_RUN
export_project_env
cd "${ROOT}"
PROFILE_PATH="${VAST_PROFILE_OUT}"

do_install() {
  local py312 venv="${ROOT}/${VENV_REL}"
  if [ -f "${STATE_DIR}/python312.path" ]; then py312="$(cat "${STATE_DIR}/python312.path")"; else py312="python3.12"; fi
  if [ ! -x "${venv}/bin/python" ]; then run "${py312}" -m venv "${venv}"; fi
  run "${venv}/bin/python" -m pip install --only-binary=:all: "vllm==${VLLM_VERSION}"
  run "${venv}/bin/python" -m pip install --only-binary=:all: "vllm-omni==${VLLM_OMNI_VERSION}"
  run "${venv}/bin/python" -m pip check
  run "$(venv_python)" -B -m image_correction.vast_host acquire-manifest --project-root "${ROOT}" \
    --config "${PROFILE_PATH}" --manifest "${MANIFEST_REL}" --download
}

do_run() {
  local venv="${ROOT}/${VENV_REL}" port utilization
  [ "${DRY_RUN}" = "1" ] || [ -x "${venv}/bin/vllm" ] || die "run 'serve_vllm.sh install' first"
  port="$(host_get runtime_flags.vllm_port)"
  run "$(venv_python)" -B -m image_correction.vast_host acquire-manifest --project-root "${ROOT}" \
    --config "${PROFILE_PATH}" --manifest "${MANIFEST_REL}"
  local cmd=("${venv}/bin/vllm" serve "${ROOT}/${MODEL_REL}" --omni --port "${port}"
    --served-model-name "${SERVED_MODEL_NAME}")
  local flags="vllm serve ${MODEL_REL} --omni --port ${port} --served-model-name ${SERVED_MODEL_NAME}"
  if [ "$(host_get runtime_flags.vllm_pass_memory_utilization)" = "True" ] \
    || [ "$(host_get runtime_flags.vllm_pass_memory_utilization)" = "true" ]; then
    utilization="$("$(venv_python)" -B -m image_correction.vast_host runtime-memory \
      --project-root "${ROOT}" --host-profile "${HOST_PROFILE}" vllm_gpu_memory_utilization 2>/dev/null || printf '0.90')"
    if help_has_flag "${venv}/bin/vllm" serve "--gpu-memory-utilization"; then
      cmd+=(--gpu-memory-utilization "${utilization}")
      flags+=" --gpu-memory-utilization ${utilization}"
    fi
  fi
  if help_has_flag "${venv}/bin/vllm" serve "--host"; then
    cmd+=(--host 127.0.0.1)
    flags+=" --host 127.0.0.1"
  fi
  new_service_key "${ROOT}/${KEY_REL}"
  if help_has_flag "${venv}/bin/vllm" serve "--api-key"; then
    cmd+=(--api-key "$(key_value "${ROOT}/${KEY_REL}")")
    flags+=" --api-key <generated>"
  else
    warn "vllm serve --help lists no --api-key; the endpoint relies on loopback binding only"
  fi
  serve_lifecycle vllm "${venv}" "${port}" "${MANIFEST_REL}" "${SERVED_MODEL_NAME}" "${PROBE}" \
    "${ROOT}/${KEY_REL}" "vllm,vllm-omni,torch,diffusers,transformers" "${flags}" -- \
    env HF_HUB_OFFLINE=1 TRANSFORMERS_OFFLINE=1 VLLM_NO_USAGE_STATS=1 DO_NOT_TRACK=1 "${cmd[@]}"
}

do_stop() {
  local pidfile="${ROOT}/.tmp/vast/vllm.pid"
  [ -f "${pidfile}" ] || { log "no recorded vllm server"; return 0; }
  stop_group "$(cat "${pidfile}")"
  rm -f "${pidfile}"
}

case "${command_name}" in
  install) do_install ;;
  run) do_run ;;
  stop) do_stop ;;
  *) die "unknown command: ${command_name}" ;;
esac
