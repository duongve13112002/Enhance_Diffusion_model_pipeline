#!/usr/bin/env bash
# Install and run SGLang Diffusion (Qwen-Image-2.1) in its own .venv-sglang, loopback only.
#
#   serve_sglang.sh install            create .venv-sglang, install pinned SGLang, fetch the
#                                      hash-verified Diffusers snapshot (manifest in configs/artifacts)
#   serve_sglang.sh run [--probe]      start, wait for health, optionally POST one generation,
#                                      stop the process group, verify VRAM release, write a record
#   serve_sglang.sh stop               stop a leftover server recorded in .tmp/vast/sglang.pid
# Global flag: --dry-run (print every command, run nothing).
#
# Why SGLang 0.5.21: the Qwen-Image-2.1 pipeline landed in commit f9c2791460b3 (2026-09-20),
# after v0.5.20; v0.5.21 contains it (GitHub compare API: ahead_by 549) and ships a prebuilt
# cp312 manylinux_2_34 wheel, so no Rust toolchain is needed.
set -euo pipefail

# shellcheck source=scripts/vast/serve_common.sh
source "$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)/serve_common.sh"

SGLANG_VERSION="0.5.21"
# torch 2.13.0 is the exact pin of sglang 0.5.21 (python/pyproject.toml at tag v0.5.21);
# torchvision 0.28.0 and torchaudio 2.11.0 are the matching pair named by vLLM 0.30.0.
SGLANG_TORCH_VERSION="2.13.0"
SGLANG_TORCHVISION_VERSION="0.28.0"
SGLANG_TORCHAUDIO_VERSION="2.11.0"
VENV_REL=".venv-sglang"
MANIFEST_REL="configs/artifacts/external-qwen-image-2.1-diffusers-b3179ad355be050328e483a9dfdd9e60cd62adfa.json"
MODEL_REL="models/external/qwen-image-2.1-diffusers"
KEY_REL=".secrets/sglang-diffusion-images.api-key"

command_name="${1:-}"
[ -n "${command_name}" ] || die "usage: serve_sglang.sh install|run|stop [--probe] [--dry-run]"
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
  run "${venv}/bin/python" -m pip install --only-binary=:all: --index-url "${TORCH_INDEX_URL}" \
    "torch==${SGLANG_TORCH_VERSION}" "torchvision==${SGLANG_TORCHVISION_VERSION}" \
    "torchaudio==${SGLANG_TORCHAUDIO_VERSION}"
  run "${venv}/bin/python" -m pip install --only-binary=:all: "sglang[diffusion]==${SGLANG_VERSION}"
  run "${venv}/bin/python" -m pip check
  # The Diffusers snapshot is acquired by the main project environment (manifest code, sha256).
  run "$(venv_python)" -B -m image_correction.vast_host acquire-manifest --project-root "${ROOT}" \
    --config "${PROFILE_PATH}" --manifest "${MANIFEST_REL}" --download
}

do_run() {
  local venv="${ROOT}/${VENV_REL}" port mode backend model_id
  [ "${DRY_RUN}" = "1" ] || [ -x "${venv}/bin/sglang" ] || die "run 'serve_sglang.sh install' first"
  port="$(host_get runtime_flags.sglang_port)"
  mode="$(host_get runtime_flags.sglang_performance_mode)"
  backend="$(host_get runtime_flags.sglang_attention_backend)"
  model_id="$(host_get runtime_flags.sglang_model_id)"
  # Offline verification of the snapshot before any GPU work.
  run "$(venv_python)" -B -m image_correction.vast_host acquire-manifest --project-root "${ROOT}" \
    --config "${PROFILE_PATH}" --manifest "${MANIFEST_REL}"
  local cmd=("${venv}/bin/sglang" serve --model-path "${ROOT}/${MODEL_REL}" --model-id "${model_id}"
    --attention-backend "${backend}" --performance-mode "${mode}" --port "${port}")
  local flags="sglang serve --model-path ${MODEL_REL} --model-id ${model_id} --attention-backend ${backend} --performance-mode ${mode} --port ${port}"
  if help_has_flag "${venv}/bin/sglang" serve "--host"; then
    cmd+=(--host 127.0.0.1)
    flags+=" --host 127.0.0.1"
  else
    warn "sglang serve --help lists no --host; relying on the runtime default bind (verify it is loopback)"
  fi
  new_service_key "${ROOT}/${KEY_REL}"
  if help_has_flag "${venv}/bin/sglang" serve "--api-key"; then
    cmd+=(--api-key "$(key_value "${ROOT}/${KEY_REL}")")
    flags+=" --api-key <generated>"
  else
    warn "sglang serve --help lists no --api-key; the endpoint relies on loopback binding only"
  fi
  local probe_key="${KEY_REL}"
  serve_lifecycle sglang "${venv}" "${port}" "${MANIFEST_REL}" "${model_id}" "${PROBE}" \
    "${ROOT}/${probe_key}" "sglang,torch,diffusers,transformers" "${flags}" -- \
    env HF_HUB_OFFLINE=1 TRANSFORMERS_OFFLINE=1 DO_NOT_TRACK=1 "${cmd[@]}"
}

do_stop() {
  local pidfile="${ROOT}/.tmp/vast/sglang.pid"
  [ -f "${pidfile}" ] || { log "no recorded sglang server"; return 0; }
  stop_group "$(cat "${pidfile}")"
  rm -f "${pidfile}"
}

case "${command_name}" in
  install) do_install ;;
  run) do_run ;;
  stop) do_stop ;;
  *) die "unknown command: ${command_name}" ;;
esac
