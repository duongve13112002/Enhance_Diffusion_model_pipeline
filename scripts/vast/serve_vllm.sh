#!/usr/bin/env bash
# Install and run vLLM-Omni in its own .venv-vllm, loopback only: FLUX.2-klein-4B (GGUF
# transformer on the bf16 base snapshot) and Qwen-Image-2.1 (bf16, dev-only, unreleased).
#
#   serve_vllm.sh install                 create .venv-vllm with the pinned vLLM, the vLLM-Omni
#                                         PR head and the GGUF plugin (artifacts: bootstrap.sh)
#   serve_vllm.sh run --model flux|qwen [--probe]
#                                         verify the artifacts offline, start the server on
#                                         127.0.0.1 with the service key in the environment,
#                                         wait for health (PID-aware), prove the bind and the
#                                         key, optionally probe generation and edit, stop the
#                                         group, verify VRAM release, write a record
#   serve_vllm.sh stop [--model flux|qwen]  stop a leftover group recorded under .tmp/vast/
# Options: --dry-run, --host-profile PATH, --weights-format gguf|bf16,
#          --text-encoder-fp8 on|off (Qwen only; both override the profile and are recorded)
#
# Qwen-Image-2.1 is not in any released vLLM-Omni (0.30.0 has no pipeline for it): it comes
# from the unmerged pull request vllm-project/vllm-omni#7759, pinned to its head commit below
# and paired with vLLM 0.29.0, as the recipe in the PR states. It is unreleased and dev-only;
# a launch failure is a finding about that revision, not a kit defect.
# GGUF (docs/user_guide GGUF of vLLM-Omni): transformer only, through the out-of-tree
# vllm-gguf-plugin; its adapters cover the Qwen-Image family, Z-Image and FLUX.2-klein
# (Flux2KleinGGUFAdapter), not Qwen-Image-2.1, so Qwen-Image-2.1 runs in bf16 here.
# The service key is passed as VLLM_API_KEY (vLLM's init_entrypoints_middleware reads
# envs.VLLM_API_KEY when --api-key is absent), never on the command line; the check-auth
# gate proves a missing and a wrong key are refused. vLLM guards only /v1, /v2 and /inference.
set -euo pipefail

# shellcheck source=scripts/vast/serve_common.sh
source "$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)/serve_common.sh"

VLLM_VERSION="0.29.0"
VLLM_GGUF_PLUGIN_VERSION="0.0.5"
# artifact-bound: the head commit of vllm-project/vllm-omni pull request #7759 when it was pinned.
VLLM_OMNI_PR="7759"
VLLM_OMNI_PR_HEAD="d9bb1c9158a6e5769f7c742e305d1796e07b9272"
VLLM_OMNI_REPO="https://github.com/vllm-project/vllm-omni.git"
VLLM_OMNI_SRC_REL=".cache/src/vllm-omni"
# vLLM 0.29.0 ships CUDA 13.0 binaries (vllm-omni docs, GPU installation).
TORCH_BACKEND="cu130"
VENV_REL=".venv-vllm"
KEY_REL=".secrets/vllm-omni-images.api-key"

command_name="${1:-}"
[ -n "${command_name}" ] || die "usage: serve_vllm.sh install|run|stop [--model flux|qwen] [--probe] [--dry-run]"
shift
PROBE=0
MODEL=""
WEIGHTS_FORMAT=""
TEXT_ENCODER_FP8=""
while [ "$#" -gt 0 ]; do
  case "$1" in
    --dry-run) DRY_RUN=1 ;;
    --probe) PROBE=1 ;;
    --model) MODEL="${2:?--model needs flux or qwen}"; shift ;;
    --weights-format) WEIGHTS_FORMAT="${2:?--weights-format needs gguf or bf16}"; shift ;;
    --text-encoder-fp8) TEXT_ENCODER_FP8="${2:?--text-encoder-fp8 needs on or off}"; shift ;;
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
  local py312 venv="${ROOT}/${VENV_REL}" src="${ROOT}/${VLLM_OMNI_SRC_REL}" head
  if [ "${DRY_RUN}" = "1" ]; then py312="<python3.12>"; else py312="$(python312_path)"; fi
  [ "${DRY_RUN}" = "1" ] || [ -x "${UV_BIN}" ] || die "run 'bootstrap.sh --only python' first (no pinned uv)"
  if [ ! -x "${venv}/bin/python" ]; then
    run "${UV_BIN}" venv --python "${py312}" "${venv}"
  fi
  # vLLM and the plugin come as binary wheels from the CUDA 13.0 torch backend.
  run "${UV_BIN}" pip install --python "${venv}/bin/python" --only-binary :all: \
    --torch-backend "${TORCH_BACKEND}" "vllm==${VLLM_VERSION}" \
    "vllm-gguf-plugin==${VLLM_GGUF_PLUGIN_VERSION}"
  # vLLM-Omni: the unmerged PR head, fetched by pull ref and checked out by its exact commit.
  if [ ! -d "${src}/.git" ]; then
    make_dirs "$(dirname "${src}")"
    run git clone --filter=blob:none "${VLLM_OMNI_REPO}" "${src}"
  fi
  run git -C "${src}" fetch origin "pull/${VLLM_OMNI_PR}/head"
  run git -C "${src}" checkout --detach "${VLLM_OMNI_PR_HEAD}"
  if [ "${DRY_RUN}" != "1" ]; then
    head="$(git -C "${src}" rev-parse HEAD)"
    [ "${head}" = "${VLLM_OMNI_PR_HEAD}" ] || die "vllm-omni checkout is ${head}, expected ${VLLM_OMNI_PR_HEAD}"
  fi
  # Editable install as in the PR recipe (the project builds it); vllm and the plugin stay pinned.
  run "${UV_BIN}" pip install --python "${venv}/bin/python" --torch-backend "${TORCH_BACKEND}" \
    -e "${src}" "vllm==${VLLM_VERSION}" "vllm-gguf-plugin==${VLLM_GGUF_PLUGIN_VERSION}"
  run "${UV_BIN}" pip check --python "${venv}/bin/python"
  if [ "${DRY_RUN}" != "1" ]; then
    "${venv}/bin/python" -c 'import sys, torch; sys.exit(0 if (torch.version.cuda or "").startswith("13.") else 1)' \
      || die "the vLLM venv torch is not a CUDA 13 build"
  fi
}

# A JSON object with one string value, produced by Python so any path is quoted correctly.
gguf_config_json() {
  "$(helper_python)" -c 'import json, sys; print(json.dumps({"method": "gguf", "gguf_model": sys.argv[1]}, separators=(",", ":")))' "$1"
}

do_run() {
  local venv="${ROOT}/${VENV_REL}" port base_dir manifest served format fp8 utilization
  local gguf_rel gguf_manifest
  local -a cmd labels
  [ "${DRY_RUN}" = "1" ] || [ -x "${venv}/bin/vllm" ] || die "run 'serve_vllm.sh install' first"
  case "${MODEL}" in
    flux|qwen) ;;
    *) die "run needs --model flux or --model qwen" ;;
  esac
  port="$(host_get runtime_flags.vllm_port)"
  if [ "${MODEL}" = "flux" ]; then
    base_dir="$(host_get artifacts.vllm_flux_snapshot_dir)"
    manifest="$(host_get artifacts.vllm_flux_snapshot_manifest)"
    served="$(host_get runtime_flags.vllm_flux_served_name)"
    format="${WEIGHTS_FORMAT:-$(host_get runtime_flags.vllm_flux_weights_format)}"
  else
    base_dir="$(host_get artifacts.qwen_snapshot_dir)"
    manifest="$(host_get artifacts.qwen_snapshot_manifest)"
    served="$(host_get runtime_flags.vllm_qwen_served_name)"
    format="${WEIGHTS_FORMAT:-$(host_get runtime_flags.vllm_qwen_weights_format)}"
  fi
  case "${format}" in
    gguf|bf16) ;;
    *) die "--weights-format must be gguf or bf16 (got ${format})" ;;
  esac
  if [ "${MODEL}" = "qwen" ] && [ "${format}" = "gguf" ]; then
    die "vLLM-Omni has no GGUF adapter for Qwen-Image-2.1 (the plugin covers Qwen-Image, Z-Image and FLUX.2-klein); use bf16"
  fi
  cmd=(env HF_HUB_OFFLINE=1 TRANSFORMERS_OFFLINE=1 VLLM_NO_USAGE_STATS=1 DO_NOT_TRACK=1
    "${venv}/bin/vllm" serve "${ROOT}/${base_dir}" --omni --host 127.0.0.1 --port "${port}"
    --served-model-name "${served}")
  labels=("model=${MODEL}" "weights_format=${format}" "runtime_version=vllm-${VLLM_VERSION}"
    "key_enforcement=VLLM_API_KEY-env")
  SV_VERIFY_EXTRA=()
  if host_flag_true runtime_flags.vllm_pass_memory_utilization; then
    # No fallback value: a failing derivation stops the run (the cap fraction is the only source).
    utilization="$(host_get_memory_utilization)"
    cmd+=(--gpu-memory-utilization "${utilization}")
    labels+=("gpu_memory_utilization=${utilization}")
  fi
  if [ "${MODEL}" = "flux" ] && [ "${format}" = "gguf" ]; then
    gguf_rel="$(host_get artifacts.flux_transformer_gguf)"
    gguf_manifest="$(host_get artifacts.flux_transformer_gguf_manifest)"
    cmd+=(--diffusion-quantization-config "$(gguf_config_json "${ROOT}/${gguf_rel}")")
    SV_VERIFY_EXTRA=("${gguf_manifest}")
    labels+=("gguf_file=${gguf_rel}")
  fi
  if [ "${MODEL}" = "qwen" ]; then
    if host_flag_true runtime_flags.vllm_qwen_vae_tiling; then
      cmd+=(--vae-use-tiling)
      labels+=("vae_tiling=on")
    fi
    fp8="${TEXT_ENCODER_FP8:-$(host_flag_word runtime_flags.vllm_qwen_text_encoder_fp8)}"
    case "${fp8}" in
      on)
        cmd+=(--diffusion-quantization-config '{"text_encoder":{"method":"fp8"}}')
        labels+=("text_encoder_fp8=on")
        ;;
      off) labels+=("text_encoder_fp8=off") ;;
      *) die "--text-encoder-fp8 must be on or off (got ${fp8})" ;;
    esac
  fi
  SV_RUNTIME="vllm-${MODEL}"
  SV_VENV_REL="${VENV_REL}"
  SV_PORT="${port}"
  SV_SERVER_PORT="${port}"
  SV_MODEL_NAME="${served}"
  SV_MANIFEST="${manifest}"
  SV_PACKAGES="vllm vllm-omni vllm-gguf-plugin torch diffusers transformers"
  SV_KEY_REL="${KEY_REL}"
  SV_KEY_MODE="env"
  SV_KEY_ENV="VLLM_API_KEY"
  SV_CMD=("${cmd[@]}")
  SV_HELP_CMD=("${venv}/bin/vllm" serve --omni --help=all)
  SV_DYNAMIC_PREFIX=""
  SV_LABELS=("${labels[@]}")
  SV_EDIT_IMAGE="$(host_get inputs.source_image)"
  SV_PROBE="${PROBE}"
  serve_lifecycle
}

host_get_memory_utilization() {
  vast_host_capture runtime-memory --project-root "${ROOT}" --host-profile "${HOST_PROFILE}" \
    vllm_gpu_memory_utilization
}

# on/off word for a boolean profile flag.
host_flag_word() {
  if host_flag_true "$1"; then printf 'on\n'; else printf 'off\n'; fi
}

do_stop() {
  local name pidfile grace
  local -a names
  grace="$(host_get vram.terminate_grace_seconds)"
  if [ -n "${MODEL}" ]; then names=("vllm-${MODEL}"); else names=(vllm-flux vllm-qwen); fi
  for name in "${names[@]}"; do
    pidfile="${ROOT}/.tmp/vast/${name}.pid"
    if [ -f "${pidfile}" ]; then
      stop_group "$(<"${pidfile}")" "${grace}"
      rm -f "${pidfile}"
    else
      log "no recorded ${name} process"
    fi
  done
}

case "${command_name}" in
  install) do_install ;;
  run) do_run ;;
  stop) do_stop ;;
  *) die "unknown command: ${command_name}" ;;
esac
