#!/usr/bin/env bash
# Install and run SGLang Diffusion (Qwen-Image-2.1) in its own .venv-sglang, loopback only.
#
#   serve_sglang.sh install            create .venv-sglang with the pinned SGLang (uv, binary
#                                      wheels only); artifacts are fetched by bootstrap.sh
#   serve_sglang.sh run [--probe]      verify the artifacts offline, start the server on
#                                      127.0.0.1:<upstream>, put the loopback key proxy on the
#                                      client port, wait for health (PID-aware), prove the bind
#                                      and the key, optionally probe generation and edit, stop
#                                      every group, verify VRAM release, write a record
#   serve_sglang.sh stop               stop leftover groups recorded under .tmp/vast/
# Option (b) (rented host driven through an SSH tunnel): `run --probe --hold --key-provided
# --hold-seconds N --deadline-minutes M` keeps the qualified service up after its probes until
# .tmp/vast/hold/sglang.stop appears; the deadline arguments are mandatory (no default).
# Options: --dry-run (print every command, run nothing), --host-profile PATH,
#          --weights-format gguf|bf16 (overrides runtime_flags.sglang_weights_format; recorded)
#
# Why SGLang 0.5.21: the Qwen-Image-2.1 pipeline landed in commit f9c2791460b3 (2026-09-20),
# after v0.5.20; v0.5.21 contains it (GitHub compare API: ahead_by 549). SGLang documents no
# API-key option for diffusion serving (python/sglang/multimodal_gen/runtime/server_args.py at
# v0.5.21 has --host and --port but no key), so authentication is the project's loopback proxy.
# GGUF: SGLang loads a GGUF transformer per component with
# --component-weights-paths.transformer <file.gguf> while --model-path stays the base snapshot
# (docs: diffusion/quantization, "GGUF"; the flag is dynamic, so --help does not list it).
set -euo pipefail

# shellcheck source=scripts/vast/serve_common.sh
source "$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)/serve_common.sh"

SGLANG_VERSION="0.5.21"
# torch 2.13.0 is the exact pin of sglang 0.5.21 (python/pyproject.toml at tag v0.5.21);
# torchvision 0.28.0 and torchaudio 2.11.0 are the matching pair named by vLLM 0.30.0.
SGLANG_TORCH_VERSION="2.13.0"
SGLANG_TORCHVISION_VERSION="0.28.0"
SGLANG_TORCHAUDIO_VERSION="2.11.0"
# uv backend name for the CUDA 13.0 PyTorch index (the main .venv uses the same index).
TORCH_BACKEND="cu130"
VENV_REL=".venv-sglang"
KEY_REL=".secrets/sglang-diffusion-images.api-key"

command_name="${1:-}"
[ -n "${command_name}" ] || die "usage: serve_sglang.sh install|run|stop [--probe] [--dry-run] [--weights-format gguf|bf16]"
shift
PROBE=0
CHECK_ARGS=0
WEIGHTS_FORMAT=""
HOLD=0
KEY_PROVIDED=0
HOLD_SECONDS=""
DEADLINE_MIN=""
while [ "$#" -gt 0 ]; do
  case "$1" in
    --dry-run) DRY_RUN=1 ;;
    --check-args) CHECK_ARGS=1 ;;
    --probe) PROBE=1 ;;
    --hold) HOLD=1 ;;
    --key-provided) KEY_PROVIDED=1 ;;
    --hold-seconds) HOLD_SECONDS="${2:?--hold-seconds needs a positive integer}"; shift ;;
    --deadline-minutes) DEADLINE_MIN="${2:?--deadline-minutes needs a positive integer}"; shift ;;
    --weights-format) WEIGHTS_FORMAT="${2:?--weights-format needs gguf or bf16}"; shift ;;
    --host-profile) set_host_profile "${2:?--host-profile needs a path}"; shift ;;
    --remote-profile) REMOTE_PROFILE="${2:?--remote-profile needs a path}"; shift ;;
    *) die "unknown argument: $1" ;;
  esac
  shift
done
case "${command_name}" in
  run)
    : "${HOST_PROFILE:?--host-profile is required}"
    if [ "${HOLD}" = 1 ]; then : "${REMOTE_PROFILE:?--remote-profile is required}"; fi
    ;;
  stop) : "${HOST_PROFILE:?--host-profile is required}" ;;
  install) ;;
  *) die "unknown command: ${command_name}" ;;
esac
[ "${CHECK_ARGS}" = 0 ] || exit 0
export DRY_RUN
export_project_env
cd "${ROOT}"
PROFILE_PATH="${VAST_PROFILE_OUT}"

do_install() {
  local py312 venv="${ROOT}/${VENV_REL}"
  if [ "${DRY_RUN}" = "1" ]; then py312="<python3.12>"; else py312="$(python312_path)"; fi
  [ "${DRY_RUN}" = "1" ] || [ -x "${UV_BIN}" ] || die "run 'bootstrap.sh --only python' first (no pinned uv)"
  if [ ! -x "${venv}/bin/python" ]; then
    run "${UV_BIN}" venv --python "${py312}" "${venv}"
  fi
  run "${UV_BIN}" pip install --python "${venv}/bin/python" --only-binary :all: \
    --torch-backend "${TORCH_BACKEND}" --prerelease=allow \
    "sglang[diffusion]==${SGLANG_VERSION}" "torch==${SGLANG_TORCH_VERSION}" \
    "torchvision==${SGLANG_TORCHVISION_VERSION}" "torchaudio==${SGLANG_TORCHAUDIO_VERSION}"
  run "${UV_BIN}" pip check --python "${venv}/bin/python"
  if [ "${DRY_RUN}" != "1" ]; then
    "${venv}/bin/python" -c 'import sys, torch; sys.exit(0 if (torch.version.cuda or "").startswith("13.") else 1)' \
      || die "the SGLang venv torch is not a CUDA 13 build"
  fi
}

do_run() {
  local venv="${ROOT}/${VENV_REL}" upstream proxy_port mode backend model_id format
  local snapshot_dir manifest gguf_rel gguf_manifest
  local -a cmd labels
  [ "${DRY_RUN}" = "1" ] || [ -x "${venv}/bin/sglang" ] || die "run 'serve_sglang.sh install' first"
  upstream="$(host_get runtime_flags.sglang_port)"
  proxy_port="$(host_get runtime_flags.sglang_proxy_port)"
  mode="$(host_get runtime_flags.sglang_performance_mode)"
  backend="$(host_get runtime_flags.sglang_attention_backend)"
  model_id="$(host_get runtime_flags.sglang_model_id)"
  format="${WEIGHTS_FORMAT:-$(host_get runtime_flags.sglang_weights_format)}"
  case "${format}" in
    gguf|bf16) ;;
    *) die "--weights-format must be gguf or bf16 (got ${format})" ;;
  esac
  snapshot_dir="$(host_get artifacts.qwen_snapshot_dir)"
  manifest="$(host_get artifacts.qwen_snapshot_manifest)"
  cmd=(env HF_HUB_OFFLINE=1 TRANSFORMERS_OFFLINE=1 DO_NOT_TRACK=1 "${venv}/bin/sglang" serve
    --model-path "${ROOT}/${snapshot_dir}" --model-id "${model_id}"
    --host 127.0.0.1 --port "${upstream}" --strict-ports
    --attention-backend "${backend}" --performance-mode "${mode}")
  SV_VERIFY_EXTRA=()
  labels=("weights_format=${format}" "runtime_version=sglang-${SGLANG_VERSION}"
    "key_enforcement=loopback-key-proxy")
  if [ "${format}" = "gguf" ]; then
    gguf_rel="$(host_get artifacts.qwen_transformer_gguf)"
    gguf_manifest="$(host_get artifacts.qwen_transformer_gguf_manifest)"
    cmd+=(--component-weights-paths.transformer "${ROOT}/${gguf_rel}")
    SV_VERIFY_EXTRA=("${gguf_manifest}")
    labels+=("gguf_file=${gguf_rel}")
  fi
  SV_RUNTIME="sglang"
  SV_VENV_REL="${VENV_REL}"
  SV_PORT="${proxy_port}"
  SV_SERVER_PORT="${upstream}"
  SV_MODEL_NAME="${model_id}"
  SV_MANIFEST="${manifest}"
  SV_PACKAGES="sglang torch torchvision torchaudio diffusers transformers"
  SV_KEY_REL="${KEY_REL}"
  SV_KEY_MODE="proxy"
  SV_KEY_ENV=""
  SV_CMD=("${cmd[@]}")
  SV_HELP_CMD=("${venv}/bin/sglang" serve --help)
  SV_DYNAMIC_PREFIX="--component-weights-paths."
  SV_LABELS=("${labels[@]}")
  SV_EDIT_IMAGE="$(host_get inputs.source_image)"
  SV_PROBE="${PROBE}"
  SV_HOLD="${HOLD}"
  SV_KEY_PROVIDED="${KEY_PROVIDED}"
  SV_HOLD_SECONDS="${HOLD_SECONDS}"
  SV_DEADLINE_MINUTES="${DEADLINE_MIN}"
  if [ "${HOLD}" = "1" ]; then
    # Option (b): the identity the local orchestrator checks comes from the remote profile; the
    # version is observed from the installed package.
    [ "$(remote_get services.sglang.key_file)" = "${KEY_REL}" ] \
      || die "the remote profile key file differs from ${KEY_REL}"
    SV_SERVICE_ID="$(remote_get services.sglang.service_id)"
    SV_PROVIDER="$(remote_get services.sglang.provider)"
    SV_MODEL_IDENTITY="${model_id}"
    SV_RUNTIME_VERSION_CMD=("${venv}/bin/python" -c
      'import importlib.metadata as m; print("sglang-" + m.version("sglang"))')
  fi
  serve_lifecycle
}

do_stop() {
  local name pidfile grace
  grace="$(host_get vram.terminate_grace_seconds)"
  for name in sglang-proxy sglang; do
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
