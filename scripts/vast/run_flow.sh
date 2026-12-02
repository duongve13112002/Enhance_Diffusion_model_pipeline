#!/usr/bin/env bash
# Run one e2e flow (or one 290-family arm of it) with the listeners its committed profile names
# (configs/vast/flow-profiles.json; R3 batch F, decisions 455, 489, 492): start each listener in its
# own session, wait for its health path, run the driver command, then stop every listener and
# check that the GPU memory is released. An EXIT/INT/TERM trap stops what was started, so an
# interrupted or failed run leaves no server behind.
#
# Usage: scripts/vast/run_flow.sh --flow ID [--arm ID] [--run-dir runs/vast/<id>] [--list]
#                                  [--dry-run] [--host-profile PATH] -- <driver command...>
#   --flow ID        generation | edit | generate-edit | followups | edit-qwen | edit-sdxl | a set flow
#                    (set-count-verify names no listener: only the driver runs, between the GPU checks)
#   --arm ID         a 290-family arm: its plan and profile are rendered first (needs --run-dir,
#                    the rental's runs/vast/<id>, whose same-rental reports bind the evidence)
#   --list           print the listener table (id, port, health path, serve kind, name, config)
#   --dry-run        print every command, start nothing
# The profiles must already be rendered (`vast_flow_profile render`, the kit step `flow-profiles`).
# Service keys named by the rendered profiles are generated once per rental below .secrets/ with
# mode 0600 (never printed, never cloud keys); an existing key is kept so a flow and its listener
# always agree. The driver's exit status is returned; 3 when only the GPU release check failed.
set -euo pipefail

# shellcheck source=scripts/vast/serve_common.sh
source "$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)/serve_common.sh"

FLOW=""
ARM=""
RUN_DIR=""
LIST=0
CHECK_ARGS=0
CMD=()
while [ "$#" -gt 0 ]; do
  case "$1" in
    --flow) FLOW="${2:?--flow needs a flow id}"; shift ;;
    --arm) ARM="${2:?--arm needs an arm id}"; shift ;;
    --run-dir) RUN_DIR="${2:?--run-dir needs runs/vast/<id>}"; shift ;;
    --list) LIST=1 ;;
    --check-args) CHECK_ARGS=1 ;;
    --dry-run) DRY_RUN=1 ;;
    --host-profile) set_host_profile "${2:?--host-profile needs a path}"; shift ;;
    -h|--help) sed -n '2,18p' "${BASH_SOURCE[0]}" | sed 's/^# \{0,1\}//'; exit 0 ;;
    --) shift; CMD=("$@"); break ;;
    *) die "unknown argument: $1" ;;
  esac
  shift
done
[ -n "${FLOW}" ] || die "usage: run_flow.sh --flow ID [--arm ID] [--run-dir DIR] [--list] [--dry-run] -- <driver command...>"
if [ "${CHECK_ARGS}" = 1 ]; then
  : "${HOST_PROFILE:?--host-profile is required}"
  : "${RUN_DIR:?--run-dir is required}"
  [ "${#CMD[@]}" -gt 0 ] || die "give the driver command after --"
  exit 0
fi
export DRY_RUN
export_project_env
cd "${ROOT}"

# The flow profile helper, like vast_host_capture: before the venv exists it runs on python3.
flow_profile() {
  local py
  py="$(helper_python)"
  if [ ! -x "$(venv_python)" ]; then
    PYTHONPATH="${ROOT}/src${PYTHONPATH:+:${PYTHONPATH}}" "${py}" -B -m image_correction.vast_flow_profile \
      --project-root "${ROOT}" "$@" | tr -d '\r'
  else
    "${py}" -B -m image_correction.vast_flow_profile --project-root "${ROOT}" "$@" | tr -d '\r'
  fi
}

SELECT=(--flow "${FLOW}")
[ -z "${ARM}" ] || SELECT+=(--arm "${ARM}")
# A flow may name no listener (set-count-verify drives a local llama.cpp route only); an unknown
# flow or arm still fails here because the helper exits non-zero.
SERVICE_PROFILE=()
if [ -n "${HOST_PROFILE}" ]; then
  SERVICE_PROFILE=(--host-profile "${HOST_PROFILE}" --embedding-config "${VAST_EMBEDDING_PROFILE_OUT}")
fi
ROWS_TEXT="$(flow_profile services "${SELECT[@]}" "${SERVICE_PROFILE[@]}")" || die "invalid listener bindings for flow ${FLOW}${ARM:+ arm ${ARM}}"
ROWS=()
if [ -n "${ROWS_TEXT}" ]; then
  mapfile -t ROWS <<<"${ROWS_TEXT}"
fi
if [ "${LIST}" = 1 ]; then
  [ "${#ROWS[@]}" -eq 0 ] || printf '%s\n' "${ROWS[@]}"
  exit 0
fi
[ "${#CMD[@]}" -gt 0 ] || die "give the driver command after --"

PY="$(helper_python)"
PIDS=()
CLEANED=0
RC=0

flow_cleanup() {
  [ "${CLEANED}" = 1 ] && return 0
  CLEANED=1
  local index
  for ((index = ${#PIDS[@]} - 1; index >= 0; index--)); do
    stop_group "${PIDS[index]}"
  done
}
trap flow_cleanup EXIT
trap 'flow_cleanup; exit 130' INT
trap 'flow_cleanup; exit 143' TERM

make_dirs "${LOG_DIR}"
if [ -n "${ARM}" ]; then
  [ -n "${RUN_DIR}" ] || die "--arm needs --run-dir (the rental's runs/vast/<id>)"
  if [ "${DRY_RUN}" = 1 ]; then
    printf '+ vast_flow_profile render-arm --arm %q --run-dir %q --base-config %q\n' \
      "${ARM}" "${RUN_DIR}" "${VAST_PROFILE_OUT}"
  else
    flow_profile render-arm --arm "${ARM}" --run-dir "${RUN_DIR}" \
      --base-config "${VAST_PROFILE_OUT}" >"${LOG_DIR}/flow-arm-${ARM}-render.json"
    grep -q '"status": "rendered"' "${LOG_DIR}/flow-arm-${ARM}-render.json" \
      || die "arm ${ARM} is not_run (see ${LOG_DIR}/flow-arm-${ARM}-render.json)"
  fi
fi

# Validate the rendered configs before creating keys or starting listeners.
if [ "${DRY_RUN}" != 1 ]; then
  flow_profile services "${SELECT[@]}" "${SERVICE_PROFILE[@]}" --validate-bindings >/dev/null
fi

# Service keys: generated when absent, never printed (new_service_key writes mode 0600).
if [ "${DRY_RUN}" = 1 ]; then
  printf '+ vast_flow_profile keys %s; generate each missing key\n' "${SELECT[*]}"
else
  mapfile -t KEYS < <(flow_profile keys "${SELECT[@]}")
  for key in ${KEYS[@]+"${KEYS[@]}"}; do
    if [ -s "${ROOT}/${key}" ]; then continue; fi
    new_service_key "${ROOT}/${key}"
    log "generated ${key}"
  done
fi

take_runtime_lock
vast_host_cmd gpu-free --project-root "${ROOT}" --host-profile "${HOST_PROFILE}"

for row in ${ROWS[@]+"${ROWS[@]}"}; do
  IFS=$'\t' read -r service_id port health serve name config <<<"${row}"
  case "${serve}" in
    embedding-serve|knowledge-serve|correction-serve)
      cmd=("${PY}" -B -m image_correction "${serve}" --project-root "${ROOT}" --config "${config}") ;;
    editor-serve)
      [ "${name}" != "-" ] || die "editor listener ${service_id} names no service id"
      cmd=("${PY}" -B -m image_correction editor-serve --project-root "${ROOT}" --config "${config}"
        --service-id "${name}") ;;
    dino-serve)
      cmd=("${PY}" -B -m image_correction.dino_server --project-root "${ROOT}" --config "${config}") ;;
    *) die "unknown serve kind ${serve} for ${service_id}" ;;
  esac
  log "start ${service_id} on 127.0.0.1:${port}"
  start_group "${LOG_DIR}/flow-${FLOW}-${service_id}.log" "${cmd[@]}"
  PIDS+=("${STARTED_PID}")
  vast_host_cmd wait-http --project-root "${ROOT}" --host-profile "${HOST_PROFILE}" \
    --pid "${STARTED_PID}" --url "http://127.0.0.1:${port}${health}" \
    || die "listener ${service_id} did not become healthy (see ${LOG_DIR}/flow-${FLOW}-${service_id}.log)"
done

log "run the driver for flow ${FLOW}${ARM:+ arm ${ARM}}"
if [ "${DRY_RUN}" = 1 ]; then
  run "${CMD[@]}"
else
  set +e
  "${CMD[@]}"
  RC=$?
  set -e
fi

flow_cleanup
if ! vast_host_cmd gpu-free --project-root "${ROOT}" --host-profile "${HOST_PROFILE}"; then
  warn "GPU memory was not released after the listeners stopped"
  [ "${RC}" != 0 ] || RC=3
fi
exit "${RC}"
