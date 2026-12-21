#!/usr/bin/env bash
# Serve the host profile's VLM (llama.cpp llama-server, Qwen3.8-27B GGUF plus projector) for the
# option (b) run: a local orchestrator reaches it through an SSH tunnel.
#
#   serve_vlm.sh run --hold --key-provided --hold-seconds N --deadline-minutes M
#   serve_vlm.sh stop
# Options: --dry-run (print every command, run nothing), --host-profile PATH
#
# The server command comes from the rendered Vast profile through the project's own
# QwenServerConfig (`vast_host vlm-command`), so flags, ports and context size are the ones the
# qualified `qwen-live-smoke` step uses. llama-server listens on 127.0.0.1:<upstream> only; the
# loopback key proxy on <remote_proxy_port> (remote profile) is the receiver-checked endpoint the
# tunnel forwards to. The artifacts are verified offline first (`qwen-bootstrap`, no download).
# The hold arguments are mandatory (no default deadline); the service key is pushed by the
# orchestrator over SSH stdin and is never generated here.
set -euo pipefail

# shellcheck source=scripts/vast/serve_common.sh
source "$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)/serve_common.sh"

command_name="${1:-}"
[ -n "${command_name}" ] || die "usage: serve_vlm.sh run|stop --hold --key-provided --hold-seconds N --deadline-minutes M [--dry-run]"
shift
HOLD=0
CHECK_ARGS=0
KEY_PROVIDED=0
HOLD_SECONDS=""
DEADLINE_MIN=""
while [ "$#" -gt 0 ]; do
  case "$1" in
    --dry-run) DRY_RUN=1 ;;
    --check-args) CHECK_ARGS=1 ;;
    --hold) HOLD=1 ;;
    --key-provided) KEY_PROVIDED=1 ;;
    --hold-seconds) HOLD_SECONDS="${2:?--hold-seconds needs a positive integer}"; shift ;;
    --deadline-minutes) DEADLINE_MIN="${2:?--deadline-minutes needs a positive integer}"; shift ;;
    --host-profile) set_host_profile "${2:?--host-profile needs a path}"; shift ;;
    --remote-profile) REMOTE_PROFILE="${2:?--remote-profile needs a path}"; shift ;;
    *) die "unknown argument: $1" ;;
  esac
  shift
done
case "${command_name}" in
  run)
    [ "${HOLD}" = 1 ] || die "serve_vlm.sh serves only in hold mode"
    : "${REMOTE_PROFILE:?--remote-profile is required}"
    ;;
  stop) ;;
  *) die "unknown command: ${command_name}" ;;
esac
: "${HOST_PROFILE:?--host-profile is required}"
[ "${CHECK_ARGS}" = 0 ] || exit 0
export DRY_RUN
export_project_env
cd "${ROOT}"
PROFILE_PATH="${VAST_PROFILE_OUT}"

do_run() {
  local py upstream proxy_port alias key_rel
  local -a cmd
  py="$(venv_python)"
  if [ "${DRY_RUN}" = "1" ]; then
    upstream="<upstream>"
    alias="<model alias>"
    cmd=(llama-server "<arguments from vast_host vlm-command>")
  else
    upstream="$(vast_host_capture vlm-command --project-root "${ROOT}" --config "${PROFILE_PATH}" --field port)"
    alias="$(vast_host_capture vlm-command --project-root "${ROOT}" --config "${PROFILE_PATH}" --field alias)"
    mapfile -t cmd < <(vast_host_capture vlm-command --project-root "${ROOT}" --config "${PROFILE_PATH}")
    [ "${#cmd[@]}" -gt 0 ] || die "vast_host vlm-command printed no command"
  fi
  proxy_port="$(remote_get services.vlm.remote_proxy_port)"
  key_rel="$(remote_get services.vlm.key_file)"
  if [ "${DRY_RUN}" != "1" ]; then
    [ "${proxy_port}" != "${upstream}" ] || die "the VLM proxy port must differ from the llama-server port"
    [ "$(remote_get services.vlm.upstream_port)" = "${upstream}" ] \
      || die "the remote profile's VLM upstream port differs from the rendered profile (${upstream})"
    [ "$(remote_get services.vlm.model)" = "${alias}" ] \
      || die "the remote profile's VLM model differs from the rendered profile (${alias})"
  fi
  SV_RUNTIME="vlm"
  SV_VENV_REL=".venv"
  SV_PORT="${proxy_port}"
  SV_SERVER_PORT="${upstream}"
  SV_MODEL_NAME="${alias}"
  SV_MANIFEST="models/${alias}/.artifact-manifest.json"
  SV_VERIFY_CMD=("${py}" -B -m image_correction qwen-bootstrap --project-root "${ROOT}" --config "${PROFILE_PATH}" --verify-only)
  SV_VERIFY_EXTRA=()
  SV_PACKAGES=""
  SV_KEY_REL="${key_rel}"
  SV_KEY_MODE="proxy"
  SV_KEY_ENV=""
  SV_CMD=("${cmd[@]}")
  SV_HELP_CMD=("${cmd[0]}" --help)
  SV_DYNAMIC_PREFIX=""
  SV_LABELS=("runtime_version=llama.cpp" "key_enforcement=loopback-key-proxy")
  SV_EDIT_IMAGE=""
  SV_PROBE=0
  SV_HOLD="${HOLD}"
  SV_KEY_PROVIDED="${KEY_PROVIDED}"
  SV_HOLD_SECONDS="${HOLD_SECONDS}"
  SV_DEADLINE_MINUTES="${DEADLINE_MIN}"
  SV_SERVICE_ID="$(remote_get services.vlm.service_id)"
  SV_PROVIDER="$(remote_get services.vlm.provider)"
  SV_MODEL_IDENTITY="${alias}"
  # llama-server --version prints "version: <build number> (<commit>)"; the project tags builds b<number>.
  SV_RUNTIME_VERSION_CMD=(bash -c
    '"$1" --version 2>&1 | sed -n "s/^version: \([0-9][0-9]*\) .*/b\1/p" | head -n 1' _ "${cmd[0]}")
  serve_lifecycle
}

do_stop() {
  local name pidfile grace
  grace="$(host_get vram.terminate_grace_seconds)"
  for name in vlm-proxy vlm; do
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
