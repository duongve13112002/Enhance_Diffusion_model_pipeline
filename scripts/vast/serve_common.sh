#!/usr/bin/env bash
# Lifecycle shared by serve_sglang.sh and serve_vllm.sh: one heavy runtime at a time, loopback
# only, a generated per-run service key, a VRAM-cap watcher, a run-directory record and a
# VRAM release check after the process group stops. Source it; do not execute it.
# shellcheck shell=bash

# shellcheck source=scripts/vast/common.sh
source "$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)/common.sh"

host_get() {
  # Read one value from the host profile with the project interpreter (or python3 pre-venv).
  local py
  if [ -x "$(venv_python)" ]; then py="$(venv_python)"; else py="$(command -v python3 || command -v python)"; export PYTHONPATH="${ROOT}/src"; fi
  "${py}" -B -m image_correction.vast_host get --project-root "${ROOT}" --host-profile "${HOST_PROFILE}" "$1"
}

# True when "<binary> <subcommand> --help" mentions the given flag.
help_has_flag() {
  local binary="$1" subcommand="$2" flag="$3"
  [ "${DRY_RUN}" = "1" ] && return 0
  "${binary}" "${subcommand}" --help 2>&1 | grep -q -- "${flag}"
}

# One heavy runtime at a time: a second launcher fails fast instead of queueing on the GPU.
take_runtime_lock() {
  [ "${DRY_RUN}" = "1" ] && { printf '+ flock -n .tmp/vast/heavy-runtime.lock\n'; return 0; }
  mkdir -p "${ROOT}/.tmp/vast"
  exec 9>"${ROOT}/.tmp/vast/heavy-runtime.lock"
  flock -n 9 || die "another heavy runtime holds .tmp/vast/heavy-runtime.lock"
}

# Create a fresh service key (0600) below .secrets/; the value is never printed.
new_service_key() {
  local keyfile="$1"
  if [ "${DRY_RUN}" = "1" ]; then
    printf '+ (umask 077; generate a fresh key into %q)\n' "${keyfile}"
    return 0
  fi
  mkdir -p "$(dirname "${keyfile}")"
  chmod 700 "$(dirname "${keyfile}")"
  (umask 077; python3 -c 'import secrets; print(secrets.token_urlsafe(32))' >"${keyfile}")
}

key_value() {
  if [ "${DRY_RUN}" = "1" ]; then printf '%s\n' "<service key from file>"; else cat "$1"; fi
}

# Replace the key value in a log with a marker (the key alphabet is sed-safe base64url).
redact_key() {
  local keyfile="$1" logfile="$2" key
  [ "${DRY_RUN}" = "1" ] && return 0
  [ -f "${keyfile}" ] && [ -f "${logfile}" ] || return 0
  key="$(cat "${keyfile}")"
  [ -n "${key}" ] && sed -i "s/${key}/<redacted>/g" "${logfile}"
}

# serve_lifecycle RUNTIME VENV PORT MANIFEST MODEL_NAME PROBE(0|1) KEYFILE PACKAGES FLAGS_TEXT -- COMMAND...
serve_lifecycle() {
  local runtime="$1" venv="$2" port="$3" manifest="$4" model_name="$5" do_probe="$6"
  local keyfile="$7" packages="$8" flags_text="$9"
  shift 9
  [ "${1:-}" = "--" ] && shift
  local py stamp out_rel out pid=0 watch_pid=0 timeout probe="not_run" released="false" code=0
  local peak=0 cap pkg_args=() flag_args=()
  py="$(venv_python)"
  stamp="$(date -u +%Y%m%d-%H%M%S)"
  out_rel="runs/vast/${stamp}-${runtime}"
  out="${ROOT}/${out_rel}"
  timeout="$(host_get runtime_flags.health_timeout_seconds)"
  make_dirs "${out}"
  take_runtime_lock
  vast_host_cmd gpu-free --project-root "${ROOT}" --host-profile "${HOST_PROFILE}"
  local old_ifs="${IFS}"
  IFS=',' read -r -a pkg_args <<<"${packages}"
  IFS="${old_ifs}"
  for item in "${pkg_args[@]}"; do flag_args+=(--package "${item}"); done

  log "starting ${runtime} on 127.0.0.1:${port} (log: ${out_rel}/server.log)"
  start_group "${out}/server.log" "$@"
  pid="${STARTED_PID}"
  if [ "${DRY_RUN}" != "1" ]; then printf '%s\n' "${pid}" >"${ROOT}/.tmp/vast/${runtime}.pid"; fi
  if [ "${DRY_RUN}" = "1" ]; then
    printf '+ %q -B -m image_correction.vast_host watch --pid <server pid> > %q\n' "${py}" "${out}/watch.json"
  else
    "${py}" -B -m image_correction.vast_host watch --project-root "${ROOT}" \
      --host-profile "${HOST_PROFILE}" --pid "${pid}" >"${out}/watch.json" 2>&1 &
    watch_pid=$!
  fi

  if wait_http_ok "http://127.0.0.1:${port}/health" "${timeout}" \
    || wait_http_ok "http://127.0.0.1:${port}/v1/models" 30; then
    if [ "${do_probe}" = "1" ]; then
      if run "${py}" -B -m image_correction.vast_host probe-images --project-root "${ROOT}" \
        --host-profile "${HOST_PROFILE}" --base-url "http://127.0.0.1:${port}" \
        --model "${model_name}" --api-key-file "${keyfile#"${ROOT}/"}" --output-dir "${out_rel}/probe"; then
        probe="ok"
      else
        probe="failed"
        code=3
      fi
    fi
  else
    log "${runtime} never became healthy within ${timeout}s; see ${out_rel}/server.log"
    probe="failed"
    code=3
  fi

  stop_group "${pid}"
  rm -f "${ROOT}/.tmp/vast/${runtime}.pid"
  if [ "${watch_pid}" != 0 ]; then wait "${watch_pid}" 2>/dev/null || true; fi
  if vast_host_cmd gpu-free --project-root "${ROOT}" --host-profile "${HOST_PROFILE}"; then
    released="true"
  else
    code=3
  fi
  if [ "${DRY_RUN}" != "1" ] && [ -f "${out}/watch.json" ]; then
    peak="$(sed -n 's/.*"peak_mib": *\([0-9]*\).*/\1/p' "${out}/watch.json" | head -n1)"
    peak="${peak:-0}"
  fi
  cap="$("${py}" -B -m image_correction.vast_host vram-plan --project-root "${ROOT}" \
    --host-profile "${HOST_PROFILE}" 2>/dev/null | sed -n 's/.*"cap_bytes": *\([0-9]*\).*/\1/p' | head -n1 || true)"
  cap="${cap:-0}"
  run "${py}" -B -m image_correction.vast_host runtime-record --project-root "${ROOT}" \
    --runtime "${runtime}" --venv "$(basename "${venv}")" --manifest "${manifest}" \
    "${flag_args[@]}" --flag "${flags_text}" --cap-bytes "${cap}" --peak-mib "${peak}" \
    --released "${released}" --probe "${probe}" --output "${out_rel}/runtime-record.json"
  redact_key "${keyfile}" "${out}/server.log"
  if [ "${DRY_RUN}" != "1" ]; then rm -f "${keyfile}"; fi
  log "${runtime}: probe=${probe} released=${released} peak_mib=${peak} (record in ${out_rel})"
  return "${code}"
}
