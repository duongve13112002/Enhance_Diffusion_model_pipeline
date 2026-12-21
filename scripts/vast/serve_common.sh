#!/usr/bin/env bash
# Lifecycle shared by serve_sglang.sh and serve_vllm.sh: one heavy runtime at a time, loopback
# only, a generated per-run service key that is enforced and proven enforced, a VRAM-cap
# watcher, a PID-aware health wait, probes, a run-directory record and a VRAM release check
# after the process groups stop. An EXIT/INT/TERM trap stops every group it started (TERM, the
# profile's grace period, then KILL), removes the key and redacts the logs, so an interrupted
# or failed run leaves no server behind (HUP is not trapped: the kit runs inside tmux, and a
# killed shell is covered by `serve_*.sh stop`, which stops the recorded groups). Source it; do
# not execute it.
#
# Exit status: 0 when health, loopback bind, key enforcement, VRAM release and (with --probe)
# both probes are ok and the VRAM cap was verified (`vram_cap=ok`); 3 when any of them failed; 130 / 143
# after INT / TERM. `vram_cap=not_run` (no readable watcher report) also gives 3 (fail closed): the
# 45 GB budget was not verified, so the run does not count as qualified; the warning says
# `vram_cap_unverified` and the record carries the check `vram_cap=not_run` plus the label
# `qualification=vram_cap_unverified`.
#
# The caller sets these globals, then calls serve_lifecycle:
#   SV_RUNTIME       short runtime name (record directory, pid files)
#   SV_VENV_REL      runtime venv, relative to the project root
#   SV_PORT          port clients use (the proxy port for SGLang, the server port for vLLM)
#   SV_SERVER_PORT   port the server process listens on
#   SV_MODEL_NAME    model name sent in probe requests
#   SV_MANIFEST      primary snapshot manifest (verified offline before any GPU work)
#   SV_VERIFY_CMD    optional offline verification command (array) replacing the SV_MANIFEST check;
#                    it prints one JSON document
#   SV_VERIFY_EXTRA  extra manifests to verify offline (array, may be empty)
#   SV_PACKAGES      space separated package names recorded with their versions
#   SV_KEY_REL       service key file below .secrets/
#   SV_KEY_MODE      "env" (server reads SV_KEY_ENV) or "proxy" (loopback key proxy in front)
#   SV_KEY_ENV       environment variable name of the key for "env" mode
#   SV_CMD           the server command (array; flags are checked against the runtime help)
#   SV_HELP_CMD      command that prints the runtime's full help (array)
#   SV_DYNAMIC_PREFIX flag prefix that the help does not list (dynamic flags), may be empty
#   SV_LABELS        key=value labels for the record (array, may be empty)
#   SV_EDIT_IMAGE    source image of the edit probe, relative to the project root
#   SV_PROBE         1 to run the probes of SV_PROBE_KIND
#   SV_PROBE_KIND    images (default: generation and edit probe), vlm (decision 408 call-and-parse
#                    check of a chat endpoint) or vlm-image (the same plus one image request; an
#                    image the server does not see is recorded as image_seen=false, not a failure)
# Option (b) hold mode (a rented host driven from a local orchestrator through an SSH tunnel):
#   SV_HOLD          1 to keep the verified service up after the probes until a stop file
#                    appears, the server or proxy dies, or the hold deadline passes
#   SV_KEY_PROVIDED  1 when the orchestrator pushed the service key over SSH stdin (the key must
#                    exist and is never generated); mandatory together with a hold
#   SV_HOLD_SECONDS, SV_DEADLINE_MINUTES  mandatory positive integers in hold mode; the hold ends
#                    after the smaller of the two (there is no default deadline)
#   VAST_HOLD_CUTOFF_EPOCH  absolute cutoff sent by a staged rental, in UTC Unix seconds
#   SV_SERVICE_ID, SV_PROVIDER, SV_MODEL_IDENTITY, SV_RUNTIME_VERSION_CMD  identity written to the
#                    ready record (the version is observed by running the command, not assumed)
# shellcheck shell=bash

# shellcheck source=scripts/vast/common.sh
source "$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)/common.sh"

LC_PID=0
LC_PROXY_PID=0
LC_WATCH_PID=0
LC_RUNTIME=""
LC_KEY_REL=""
LC_LOG_RELS=()
LC_GRACE=""
LC_CLEANED=0
LC_READY_REL=""
HOLD_REASON="not_held"
SV_VERIFY_CMD=()

# One heavy runtime at a time: a second launcher fails fast instead of queueing on the GPU.
take_runtime_lock() {
  if [ "${DRY_RUN}" = "1" ]; then printf '+ flock -n .tmp/vast/heavy-runtime.lock\n'; return 0; fi
  mkdir -p "${ROOT}/.tmp/vast"
  exec 9>"${ROOT}/.tmp/vast/heavy-runtime.lock"
  flock -n 9 || die "another heavy runtime holds .tmp/vast/heavy-runtime.lock"
}

# Create a fresh service key (mode 0600) below .secrets/; the value is never printed.
new_service_key() {
  local keyfile="$1"
  if [ "${SV_KEY_PROVIDED:-0}" = "1" ]; then
    # Option (b): the key was pushed over SSH stdin; a missing key must not become a new one.
    if [ "${DRY_RUN}" = "1" ]; then
      printf '+ require the pushed key file %q\n' "${keyfile}"
      return 0
    fi
    [ -s "${keyfile}" ] || die "SV_KEY_PROVIDED is set but ${keyfile} is missing or empty"
    return 0
  fi
  if [ "${DRY_RUN}" = "1" ]; then
    printf '+ (umask 077; generate a fresh key into %q)\n' "${keyfile}"
    return 0
  fi
  mkdir -p "$(dirname "${keyfile}")"
  chmod 700 "$(dirname "${keyfile}")"
  (umask 077; "$(helper_python)" -c 'import secrets; print(secrets.token_urlsafe(32))' >"${keyfile}")
}

# Fail unless every flag appears as a whole word in the runtime help file (the full help of
# vLLM exceeds one argument-size limit, so it is read from a file, never passed as text).
help_requires() {
  local helpfile="$1" flag
  local -a missing=()
  shift
  for flag in "$@"; do
    if ! grep -Eq -- "(^|[^[:alnum:]-])${flag}([^[:alnum:]-]|\$)" "${helpfile}"; then
      missing+=("${flag}")
    fi
  done
  if [ "${#missing[@]}" -gt 0 ]; then die "the runtime help lists no ${missing[*]}; refusing to start"; fi
}

# Every long flag of SV_CMD that the runtime help must list (dynamic flags are exempt).
cmd_flags() {
  local token
  for token in "${SV_CMD[@]}"; do
    case "${token}" in
      --*)
        token="${token%%=*}"
        if [ -n "${SV_DYNAMIC_PREFIX:-}" ] && [[ "${token}" == "${SV_DYNAMIC_PREFIX}"* ]]; then continue; fi
        printf '%s\n' "${token}"
        ;;
    esac
  done
}

lc_stop_processes() {
  stop_group "${LC_PROXY_PID}" "${LC_GRACE}"
  stop_group "${LC_PID}" "${LC_GRACE}"
  if [ "${LC_WATCH_PID}" != 0 ]; then
    wait "${LC_WATCH_PID}" 2>/dev/null || true
    LC_WATCH_PID=0
  fi
  if [ -n "${LC_RUNTIME}" ] && [ "${DRY_RUN}" != "1" ]; then
    rm -f "${ROOT}/.tmp/vast/${LC_RUNTIME}.pid" "${ROOT}/.tmp/vast/${LC_RUNTIME}-proxy.pid"
  fi
  if [ -n "${LC_READY_REL}" ] && [ "${DRY_RUN}" != "1" ]; then
    rm -f "${ROOT}/${LC_READY_REL}"
  fi
  LC_PID=0
  LC_PROXY_PID=0
}

# Best effort and idempotent: stop the groups, redact the key from the logs, delete the key.
lc_cleanup() {
  if [ "${LC_CLEANED}" = 1 ]; then return 0; fi
  LC_CLEANED=1
  lc_stop_processes || true
  if [ "${DRY_RUN}" != "1" ] && [ -n "${LC_KEY_REL}" ] && [ -f "${ROOT}/${LC_KEY_REL}" ]; then
    local log_rel
    for log_rel in "${LC_LOG_RELS[@]}"; do
      vast_host_capture redact-key --project-root "${ROOT}" --key-file "${LC_KEY_REL}" \
        --target "${log_rel}" >/dev/null || true
    done
    rm -f "${ROOT}/${LC_KEY_REL}"
  fi
}

lc_install_traps() {
  trap lc_cleanup EXIT
  trap 'lc_cleanup; exit 130' INT
  trap 'lc_cleanup; exit 143' TERM
}

# Hold mode needs a positive integer for the hold seconds and the session deadline minutes: an
# unset or malformed value aborts before any GPU work (the profile's 360 is never a fallback).
hold_require_limits() {
  local name
  for name in SV_HOLD_SECONDS SV_DEADLINE_MINUTES; do
    case "${!name:-}" in
      ''|*[!0-9]*|0) die "hold mode needs ${name} as a positive integer (no default deadline)" ;;
    esac
  done
  [ "${SV_KEY_PROVIDED:-0}" = "1" ] || die "hold mode needs SV_KEY_PROVIDED=1 (the orchestrator pushes the key)"
  if [ -n "${VAST_HOLD_CUTOFF_EPOCH:-}" ]; then
    [[ "${VAST_HOLD_CUTOFF_EPOCH}" =~ ^[1-9][0-9]{8,11}$ ]] || die "invalid rental holder cutoff"
  fi
}

# Seconds the hold may last: the smaller of the hold limit and the remaining session time.
hold_budget_seconds() {
  local by_minutes=$((SV_DEADLINE_MINUTES * 60))
  if [ "${SV_HOLD_SECONDS}" -lt "${by_minutes}" ]; then
    printf '%s\n' "${SV_HOLD_SECONDS}"
  else
    printf '%s\n' "${by_minutes}"
  fi
}

hold_end_epoch() {
  local now="$1" budget end
  budget="$(hold_budget_seconds)"
  end=$((now + budget))
  if [ -n "${VAST_HOLD_CUTOFF_EPOCH:-}" ] && [ "${VAST_HOLD_CUTOFF_EPOCH}" -lt "${end}" ]; then
    end="${VAST_HOLD_CUTOFF_EPOCH}"
  fi
  printf '%s\n' "${end}"
}

# Publish the ready record, then wait for a stop file, a dead server or proxy, or the deadline.
# Sets HOLD_REASON. The record carries the observed runtime version and the key digest.
lc_hold() {
  local stop_rel="$1" now end version
  if [ "${DRY_RUN}" = "1" ]; then
    printf '+ vast_host write-ready --file %q ; hold until %q appears or the deadline passes\n' \
      "${LC_READY_REL}" "${stop_rel}"
    HOLD_REASON="dry_run"
    return 0
  fi
  now="$(date +%s)"
  end="$(hold_end_epoch "${now}")"
  if [ "${now}" -ge "${end}" ]; then
    HOLD_REASON="deadline"
    return 0
  fi
  version="$("${SV_RUNTIME_VERSION_CMD[@]}" | tr -d '\r' | head -n 1)"
  if [ -z "${version}" ]; then
    HOLD_REASON="version_unreadable"
    return 0
  fi
  if ! vast_host_cmd write-ready --project-root "${ROOT}" --file "${LC_READY_REL}" \
    --key-file "${SV_KEY_REL}" --service-id "${SV_SERVICE_ID}" --provider "${SV_PROVIDER}" \
    --runtime "${SV_RUNTIME}" --model "${SV_MODEL_IDENTITY}" --runtime-version "${version}" \
    --port "${SV_PORT}" --pid "${LC_PID}" --hold-deadline-epoch "${end}"; then
    HOLD_REASON="ready_record_failed"
    return 0
  fi
  rm -f "${ROOT}/${stop_rel}"
  log "${SV_RUNTIME}: held on 127.0.0.1:${SV_PORT} until at most epoch ${end} (stop file ${stop_rel})"
  HOLD_REASON="deadline"
  while [ "$(date +%s)" -lt "${end}" ]; do
    if [ -e "${ROOT}/${stop_rel}" ]; then
      HOLD_REASON="stop_file"
      break
    fi
    if ! group_alive "${LC_PID}"; then
      HOLD_REASON="server_died"
      break
    fi
    if [ "${SV_KEY_MODE}" = "proxy" ] && ! group_alive "${LC_PROXY_PID}"; then
      HOLD_REASON="proxy_died"
      break
    fi
    # protocol-bound: one-second poll of the stop file and of the server and proxy groups.
    sleep 1
  done
  rm -f "${ROOT}/${stop_rel}"
}

# Decide the VRAM-cap check from the watcher report. It sets the caller's `peak` and `cap_check`
# (bash dynamic scope): a missing or unreadable report is `not_run`, a recorded overrun (the
# watcher already stopped the group) is `failed`, a dry run has nothing to check.
vram_cap_check() {
  local report="$1" overrun
  if [ "${DRY_RUN}" = "1" ]; then
    cap_check="ok"
  elif peak="$(vast_host_capture json-get --project-root "${ROOT}" --file "${report}" peak_mib 2>/dev/null)"; then
    overrun="$(vast_host_capture json-get --project-root "${ROOT}" --file "${report}" overrun_mib 2>/dev/null || printf unknown)"
    case "${overrun}" in
      null) cap_check="ok" ;;
      unknown) cap_check="not_run" ;;
      *) cap_check="failed" ;;
    esac
  else
    peak=0
    cap_check="not_run"
  fi
}

serve_lifecycle() {
  local py stamp out_rel out timeout cap peak=0 code=0 released="false" item cap_check
  local health="failed" bind="not_run" auth="not_run" gen="not_run" edit="not_run"
  local probe_kind="${SV_PROBE_KIND:-images}" image_seen="not_run" gen_name="probe_generation"
  local -a checks=() labels=() packages=() flag_words=() required=() watch_deadline=()
  if [ "${probe_kind}" != images ]; then gen_name="probe_call_parse"; fi
  py="$(venv_python)"
  stamp="$(date -u +%Y%m%d-%H%M%S)"
  out_rel="runs/vast/${stamp}-${SV_RUNTIME}"
  out="${ROOT}/${out_rel}"
  timeout="$(host_get runtime_flags.health_timeout_seconds)"
  LC_GRACE="$(host_get vram.terminate_grace_seconds)"
  LC_RUNTIME="${SV_RUNTIME}"
  LC_KEY_REL="${SV_KEY_REL}"
  LC_LOG_RELS=("${out_rel}/server.log" "${out_rel}/proxy.log" "${out_rel}/watch.json")
  make_dirs "${out}"
  if [ "${SV_HOLD:-0}" = "1" ]; then
    hold_require_limits
    LC_READY_REL=".tmp/vast/ready/${SV_RUNTIME}.json"
    # Decision 217: only the HF token, the tracked placeholders and the session service keys may
    # exist on this host. The orchestrator pushes every service key before any hold starts, so the
    # expected set is the whole remote profile's key list, not this service's key alone.
    vast_host_cmd foreign-credentials --project-root "${ROOT}" --profile "${REMOTE_PROFILE}"
  fi
  take_runtime_lock
  lc_install_traps

  # Refuse before any GPU work: every flag we pass must be listed by this exact runtime.
  if [ "${DRY_RUN}" = "1" ]; then
    printf '+ %q ... (full help) | require every flag of the server command\n' "${SV_HELP_CMD[0]}"
  else
    "${SV_HELP_CMD[@]}" >"${out}/runtime-help.txt" 2>&1 || true
    mapfile -t required < <(cmd_flags)
    help_requires "${out}/runtime-help.txt" "${required[@]}"
  fi

  # Offline verification of the snapshot and the extra artifacts (hash-checked file lists). A
  # runtime whose artifacts are not one project manifest (the VLM: GGUF, projector and a
  # source-built server) names its own offline verification command in SV_VERIFY_CMD.
  if [ "${#SV_VERIFY_CMD[@]}" -gt 0 ]; then
    if [ "${DRY_RUN}" = "1" ]; then
      printf '+ %q ... > %q\n' "${SV_VERIFY_CMD[0]}" "${out_rel}/snapshot-verify.json"
    else
      "${SV_VERIFY_CMD[@]}" >"${out}/snapshot-verify.json"
    fi
  elif [ "${DRY_RUN}" = "1" ]; then
    printf '+ vast_host acquire-manifest --manifest %q > %q\n' "${SV_MANIFEST}" "${out_rel}/snapshot-verify.json"
  else
    "${py}" -B -m image_correction.vast_host acquire-manifest --project-root "${ROOT}" \
      --config "${PROFILE_PATH}" --manifest "${SV_MANIFEST}" >"${out}/snapshot-verify.json"
  fi
  for item in "${SV_VERIFY_EXTRA[@]}"; do
    run "${py}" -B -m image_correction.vast_host acquire-manifest --project-root "${ROOT}" \
      --config "${PROFILE_PATH}" --manifest "${item}"
  done
  vast_host_cmd gpu-free --project-root "${ROOT}" --host-profile "${HOST_PROFILE}"
  if [ "${DRY_RUN}" = "1" ]; then
    printf '+ vast_host vram-plan > %q\n' "${out_rel}/vram-plan.json"
    cap=0
  else
    "${py}" -B -m image_correction.vast_host vram-plan --project-root "${ROOT}" \
      --host-profile "${HOST_PROFILE}" >"${out}/vram-plan.json"
    cap="$(vast_host_capture json-get --project-root "${ROOT}" --file "${out_rel}/vram-plan.json" cap_bytes)"
  fi

  if [ "${SV_HOLD:-0}" = "1" ] && [ -n "${VAST_HOLD_CUTOFF_EPOCH:-}" ]; then
    vast_host_cmd holder-time --project-root "${ROOT}" \
      --hold-deadline-epoch "${VAST_HOLD_CUTOFF_EPOCH}"
    watch_deadline+=(--hold-deadline-epoch "${VAST_HOLD_CUTOFF_EPOCH}")
  fi
  new_service_key "${ROOT}/${SV_KEY_REL}"
  log "starting ${SV_RUNTIME}: clients use 127.0.0.1:${SV_PORT} (log: ${out_rel}/server.log)"
  if [ "${SV_KEY_MODE}" = "env" ]; then
    start_group_with_key "${out}/server.log" "${SV_KEY_ENV}" "${ROOT}/${SV_KEY_REL}" "${SV_CMD[@]}"
  else
    start_group "${out}/server.log" "${SV_CMD[@]}"
  fi
  LC_PID="${STARTED_PID}"
  if [ "${DRY_RUN}" != "1" ]; then printf '%s\n' "${LC_PID}" >"${ROOT}/.tmp/vast/${SV_RUNTIME}.pid"; fi
  if [ "${SV_KEY_MODE}" = "proxy" ]; then
    start_group "${out}/proxy.log" "${py}" -B -m image_correction.vast_host serve-proxy \
      --project-root "${ROOT}" --host-profile "${HOST_PROFILE}" --api-key-file "${SV_KEY_REL}" \
      --listen-port "${SV_PORT}" --upstream-port "${SV_SERVER_PORT}"
    LC_PROXY_PID="${STARTED_PID}"
    if [ "${DRY_RUN}" != "1" ]; then printf '%s\n' "${LC_PROXY_PID}" >"${ROOT}/.tmp/vast/${SV_RUNTIME}-proxy.pid"; fi
  fi
  if [ "${DRY_RUN}" = "1" ]; then
    printf '+ %q -B -m image_correction.vast_host watch --pid <server pid> > %q\n' "${py}" "${out_rel}/watch.json"
  else
    "${py}" -B -m image_correction.vast_host watch --project-root "${ROOT}" \
      --host-profile "${HOST_PROFILE}" --pid "${LC_PID}" --cap-bytes "${cap}" \
      "${watch_deadline[@]}" >"${out}/watch.json" 2>&1 &
    LC_WATCH_PID=$!
  fi

  # The health wait stops as soon as the server dies; both probes send the service key.
  if vast_host_cmd wait-http --project-root "${ROOT}" --host-profile "${HOST_PROFILE}" \
    --pid "${LC_PID}" --timeout-seconds "${timeout}" --api-key-file "${SV_KEY_REL}" \
    --url "http://127.0.0.1:${SV_PORT}/health" --url "http://127.0.0.1:${SV_PORT}/v1/models"; then
    health="ok"
    bind="ok"
    vast_host_cmd verify-bind --port "${SV_SERVER_PORT}" --pgid "${LC_PID}" || bind="failed"
    if [ "${SV_KEY_MODE}" = "proxy" ]; then
      vast_host_cmd verify-bind --port "${SV_PORT}" --pgid "${LC_PROXY_PID}" || bind="failed"
    fi
    if [ "${bind}" = "ok" ]; then
      auth="failed"
      if vast_host_cmd check-auth --project-root "${ROOT}" --host-profile "${HOST_PROFILE}" \
        --base-url "http://127.0.0.1:${SV_PORT}" --api-key-file "${SV_KEY_REL}"; then
        auth="ok"
      fi
    fi
  else
    log "${SV_RUNTIME} was not healthy within ${timeout}s; see ${out_rel}/server.log"
  fi
  if [ "${SV_PROBE}" = "1" ] && [ "${auth}" = "ok" ] && [ "${probe_kind}" != images ]; then
    gen="failed"
    local -a vlm_probe_args=()
    if [ "${probe_kind}" = vlm-image ]; then vlm_probe_args+=(--image); fi
    if vast_host_cmd probe-vlm --project-root "${ROOT}" --host-profile "${HOST_PROFILE}"       --base-url "http://127.0.0.1:${SV_PORT}" --model "${SV_MODEL_NAME}"       --api-key-file "${SV_KEY_REL}" --output-dir "${out_rel}/probe" "${vlm_probe_args[@]}"; then
      gen="ok"
    fi
    if [ "${probe_kind}" = vlm-image ]; then
      image_seen="$(vast_host_capture json-get --project-root "${ROOT}" --file "${out_rel}/probe/probe-vlm.json"         image_probe.image_seen 2>/dev/null | tr '[:upper:]' '[:lower:]' || true)"
      case "${image_seen}" in true|false) ;; *) image_seen="unknown" ;; esac
    fi
  elif [ "${SV_PROBE}" = "1" ] && [ "${auth}" = "ok" ]; then
    gen="failed"
    if vast_host_cmd probe-images --project-root "${ROOT}" --host-profile "${HOST_PROFILE}" \
      --base-url "http://127.0.0.1:${SV_PORT}" --model "${SV_MODEL_NAME}" \
      --api-key-file "${SV_KEY_REL}" --output-dir "${out_rel}/probe"; then
      gen="ok"
    fi
    edit="failed"
    if vast_host_cmd probe-images --project-root "${ROOT}" --host-profile "${HOST_PROFILE}" \
      --base-url "http://127.0.0.1:${SV_PORT}" --model "${SV_MODEL_NAME}" \
      --api-key-file "${SV_KEY_REL}" --edit-image "${SV_EDIT_IMAGE}" --output-dir "${out_rel}/probe"; then
      edit="ok"
    fi
  fi

  if [ "${SV_HOLD:-0}" = "1" ] && [ "${auth}" = "ok" ] \
    && { [ "${SV_PROBE}" != "1" ] || { [ "${gen}" = ok ] && { [ "${edit}" = ok ] || [ "${probe_kind}" != images ]; }; }; }; then
    lc_hold ".tmp/vast/hold/${SV_RUNTIME}.stop"
    case "${HOLD_REASON}" in
      stop_file|deadline|dry_run) ;;
      *)
        warn "${SV_RUNTIME}: the hold ended early (${HOLD_REASON})"
        labels+=(--label "hold_end=${HOLD_REASON}")
        ;;
    esac
  fi

  lc_stop_processes
  if vast_host_cmd gpu-free --project-root "${ROOT}" --host-profile "${HOST_PROFILE}"; then
    released="true"
  fi
  vram_cap_check "${out_rel}/watch.json"
  if [ "${cap_check}" = not_run ]; then
    # Fail closed: a run whose VRAM budget could not be verified is not a qualified run.
    warn "${SV_RUNTIME}: vram_cap_unverified: the VRAM watcher left no readable report, so the cap was not verified; failing the run"
    labels+=(--label "qualification=vram_cap_unverified")
  fi

  checks=(--check "server_health=${health}" --check "loopback_bind=${bind}" --check "auth_enforced=${auth}"
    --check "${gen_name}=${gen}" --check "probe_edit=${edit}" --check "vram_cap=${cap_check}"
    --check "gpu_released=$([ "${released}" = true ] && printf ok || printf failed)")
  if [ "${probe_kind}" = vlm-image ]; then labels+=(--label "image_seen=${image_seen}"); fi
  for item in "${SV_LABELS[@]}"; do labels+=(--label "${item}"); done
  for item in ${SV_PACKAGES}; do packages+=(--package "${item}"); done
  flag_words=("${SV_CMD[@]}")
  vast_host_cmd runtime-record --project-root "${ROOT}" --runtime "${SV_RUNTIME}" \
    --venv "${SV_VENV_REL}" --manifest "${SV_MANIFEST}" "${packages[@]}" \
    --flag "${flag_words[*]}" --cap-bytes "${cap}" --peak-mib "${peak}" \
    --released "${released}" "${checks[@]}" "${labels[@]}" \
    --verify-json "${out_rel}/snapshot-verify.json" --output "${out_rel}/runtime-record.json"
  lc_cleanup

  if [ "${health}" != ok ] || [ "${bind}" != ok ] || [ "${auth}" != ok ] || [ "${released}" != true ] \
    || [ "${cap_check}" != ok ]; then
    code=3
  fi
  if [ "${SV_PROBE}" = "1" ] && { [ "${gen}" != ok ] || { [ "${edit}" != ok ] && [ "${probe_kind}" = images ]; }; }; then code=3; fi
  case "${HOLD_REASON}" in
    not_held|stop_file|deadline|dry_run) ;;
    *) code=3 ;;
  esac
  if [ "${SV_HOLD:-0}" = "1" ] && [ "${HOLD_REASON}" = "not_held" ]; then code=3; fi
  log "${SV_RUNTIME}: health=${health} bind=${bind} auth=${auth} generation=${gen} edit=${edit} released=${released} peak_mib=${peak} (record in ${out_rel})"
  return "${code}"
}
