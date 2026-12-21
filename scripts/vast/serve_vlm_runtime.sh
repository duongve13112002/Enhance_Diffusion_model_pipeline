#!/usr/bin/env bash
# Serve the H200/L40S round's VLM through SGLang or vLLM (decision 408), loopback only, check it
# with a call-and-parse probe, stop it and verify the VRAM release. Two modes:
#
#   serve_vlm_runtime.sh run --runtime sglang|vllm --mode fp8     [--dry-run] [--host-profile PATH]
#   serve_vlm_runtime.sh run --runtime sglang --mode gguf         [--dry-run] [--host-profile PATH]
#   serve_vlm_runtime.sh stop --runtime sglang|vllm --mode fp8|gguf
#
# fp8:  408(1) the official Qwen/Qwen3.8-27B-FP8 snapshot (hash-verified offline against the
#       project manifest). The probe sends a few requests and parses each reply as JSON; it is a
#       call-and-parse check, never the full flow.
# gguf: 408 A+ the Unsloth GGUF file the llama.cpp route uses, served by SGLang with the probe
#       plus one image request. N038 found no mmproj loading in SGLang v0.5.20 (v0.5.21 was not
#       re-read), so no projector flag is passed; the record says image_seen=true|false and the
#       flow keeps the llama.cpp route (A) unless an image was seen.
# Every flag is checked against the runtime's own help before any GPU work (serve_common.sh), so
# a flag the runtime does not list ends the step with a refusal, not a guessed launch.
set -euo pipefail

# shellcheck source=scripts/vast/serve_common.sh
source "$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)/serve_common.sh"

SGLANG_VENV_REL=".venv-sglang"
VLLM_VENV_REL=".venv-vllm"
SGLANG_KEY_REL=".secrets/sglang-vlm.api-key"
VLLM_KEY_REL=".secrets/vllm-vlm.api-key"

command_name="${1:-}"
[ -n "${command_name}" ] || die "usage: serve_vlm_runtime.sh run|stop --runtime sglang|vllm --mode fp8|gguf [--dry-run]"
shift
RUNTIME=""
MODE=""
while [ "$#" -gt 0 ]; do
  case "$1" in
    --dry-run) DRY_RUN=1 ;;
    --runtime) RUNTIME="${2:?--runtime needs sglang or vllm}"; shift ;;
    --mode) MODE="${2:?--mode needs fp8 or gguf}"; shift ;;
    --host-profile) set_host_profile "${2:?--host-profile needs a path}"; shift ;;
    *) die "unknown argument: $1" ;;
  esac
  shift
done
export DRY_RUN
export_project_env
cd "${ROOT}"
PROFILE_PATH="${VAST_PROFILE_OUT}"

case "${RUNTIME}" in sglang|vllm) ;; *) die "--runtime must be sglang or vllm" ;; esac
case "${MODE}" in fp8|gguf) ;; *) die "--mode must be fp8 or gguf" ;; esac
if [ "${MODE}" = "gguf" ] && [ "${RUNTIME}" != "sglang" ]; then
  die "the A+ GGUF check runs on SGLang only (vLLM needs the out-of-tree GGUF plugin, which has no Qwen projector path: N038)"
fi

host_get_memory_utilization() {
  vast_host_capture runtime-memory --project-root "${ROOT}" --host-profile "${HOST_PROFILE}" \
    vllm_gpu_memory_utilization
}

do_run() {
  local venv_rel venv port proxy_port served context model_arg manifest utilization
  local -a cmd labels
  if [ "${RUNTIME}" = "sglang" ]; then venv_rel="${SGLANG_VENV_REL}"; else venv_rel="${VLLM_VENV_REL}"; fi
  venv="${ROOT}/${venv_rel}"
  [ "${DRY_RUN}" = "1" ] || [ -x "${venv}/bin/${RUNTIME}" ] \
    || die "run 'bootstrap.sh --only runtime-${RUNTIME}' first (no ${venv_rel})"
  if [ "${RUNTIME}" = "sglang" ]; then
    port="$(host_get runtime_flags.sglang_port)"
    proxy_port="$(host_get runtime_flags.sglang_proxy_port)"
  else
    port="$(host_get runtime_flags.vllm_port)"
    proxy_port="${port}"
  fi
  if [ "${MODE}" = "fp8" ]; then
    model_arg="${ROOT}/$(host_get artifacts.vlm_fp8_snapshot_dir)"
    manifest="$(host_get artifacts.vlm_fp8_snapshot_manifest)"
    served="$(host_get runtime_flags.vlm_fp8_served_name)"
    SV_VERIFY_CMD=()
    SV_PROBE_KIND="vlm"
  else
    served="$(host_get runtime_flags.vlm_gguf_served_name)"
    if [ "${DRY_RUN}" = "1" ]; then
      model_arg="<gguf from vast_host vlm-command --field model>"
    else
      model_arg="$(vast_host_capture vlm-command --project-root "${ROOT}" --config "${PROFILE_PATH}" --field model)"
    fi
    manifest="models/${served}/.artifact-manifest.json"
    SV_VERIFY_CMD=("$(venv_python)" -B -m image_correction qwen-bootstrap --project-root "${ROOT}" --config "${PROFILE_PATH}" --verify-only)
    SV_PROBE_KIND="vlm-image"
  fi
  if [ "${DRY_RUN}" = "1" ]; then context="<ctx>"; else
    context="$(vast_host_capture vlm-command --project-root "${ROOT}" --config "${PROFILE_PATH}" --field context)"
  fi
  labels=("mode=${MODE}" "runtime=${RUNTIME}")
  if [ "${RUNTIME}" = "sglang" ]; then
    cmd=(env HF_HUB_OFFLINE=1 TRANSFORMERS_OFFLINE=1 DO_NOT_TRACK=1 "${venv}/bin/sglang" serve
      --model-path "${model_arg}" --served-model-name "${served}" --context-length "${context}"
      --host 127.0.0.1 --port "${port}" --strict-ports)
    if [ "${MODE}" = "gguf" ]; then
      cmd+=(--load-format gguf)
      labels+=("mmproj_flag=not_passed")
    fi
    SV_KEY_MODE="proxy"
    SV_KEY_ENV=""
    SV_KEY_REL="${SGLANG_KEY_REL}"
    SV_HELP_CMD=("${venv}/bin/sglang" serve --help)
    SV_PACKAGES="sglang torch transformers"
    labels+=("key_enforcement=loopback-key-proxy")
  else
    utilization="$(host_get_memory_utilization)"
    cmd=(env HF_HUB_OFFLINE=1 TRANSFORMERS_OFFLINE=1 VLLM_NO_USAGE_STATS=1 DO_NOT_TRACK=1
      "${venv}/bin/vllm" serve "${model_arg}" --served-model-name "${served}"
      --max-model-len "${context}" --gpu-memory-utilization "${utilization}"
      --host 127.0.0.1 --port "${port}")
    SV_KEY_MODE="env"
    SV_KEY_ENV="VLLM_API_KEY"
    SV_KEY_REL="${VLLM_KEY_REL}"
    SV_HELP_CMD=("${venv}/bin/vllm" serve --help=all)
    SV_PACKAGES="vllm torch transformers"
    labels+=("key_enforcement=VLLM_API_KEY-env" "gpu_memory_utilization=${utilization}")
  fi
  SV_RUNTIME="vlm-${MODE}-${RUNTIME}"
  SV_VENV_REL="${venv_rel}"
  SV_PORT="${proxy_port}"
  SV_SERVER_PORT="${port}"
  SV_MODEL_NAME="${served}"
  SV_MANIFEST="${manifest}"
  SV_CMD=("${cmd[@]}")
  SV_DYNAMIC_PREFIX=""
  SV_VERIFY_EXTRA=()
  SV_LABELS=("${labels[@]}")
  SV_EDIT_IMAGE=""
  SV_PROBE=1
  serve_lifecycle
}

do_stop() {
  local name pidfile grace
  grace="$(host_get vram.terminate_grace_seconds)"
  for name in "vlm-${MODE}-${RUNTIME}-proxy" "vlm-${MODE}-${RUNTIME}"; do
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
  run) do_run ;;
  stop) do_stop ;;
  *) die "unknown command: ${command_name}" ;;
esac
