#!/usr/bin/env bash
# Run the ordered Vast host plan from configs/vast/*.json (single source of order, timings,
# inputs, the rental deadline and the cut order). A missing input, credential or dependency
# becomes `not_run` with a reason; a failed step is recorded and the plan continues; a step
# whose estimate no longer fits the remaining rental time becomes `not_run`; a heavy runtime
# that does not release VRAM makes every later GPU step `not_run`. A VRAM watcher stops any GPU
# step that exceeds the hard cap. Reports: runs/vast/<run-id>/plan-report.json, one log per step.
# Bootstrap fetches overlap up to the profile's fetch_jobs limit (0 = all selected members).
# A blocking fetch failure cancels its active peers and stops further plan work.
#
# Usage: scripts/vast/run_plan.sh [--dry-run] [--phase bootstrap|plan|serve] [--only id]...
#                                  [--run-id ID] [--list] [--host-profile PATH]
#                   [--deadline-minutes N] [--cut N] [--session-start] [--rental-start-epoch SECONDS]
#   --session-start       record the rental start once using the original epoch for L40S
#   --host-profile        required for live work unless HOST_PROFILE is set
#   --cut N               skip the first N entries of the profile's cut order
#   --only ID             run exactly this step (repeatable, any phase); dependencies that are not
#                         among the named steps are NOT checked (they ran earlier) and are listed
#                         as NOTE lines and in plan-report.json "ignored_dependencies"
#   --list                print the schedule instead (honours --phase and --only)
set -euo pipefail

# shellcheck source=scripts/vast/common.sh
source "$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)/common.sh"

PHASE=""
LIST=0
SESSION_START=0
RENTAL_START_EPOCH=""
RUN_ID=""
DEADLINE=""
CUT=""
ONLY_ARGS=()

while [ "$#" -gt 0 ]; do
  case "$1" in
    --dry-run) DRY_RUN=1 ;;
    --phase) PHASE="${2:?--phase needs a value}"; shift ;;
    --only) ONLY_ARGS+=(--only "${2:?--only needs a step id}"); shift ;;
    --run-id) RUN_ID="${2:?--run-id needs a value}"; shift ;;
    --host-profile) set_host_profile "${2:?--host-profile needs a path}"; shift ;;
    --deadline-minutes) DEADLINE="${2:?--deadline-minutes needs a number}"; shift ;;
    --cut) CUT="${2:?--cut needs a number}"; shift ;;
    --session-start) SESSION_START=1 ;;
    --rental-start-epoch) RENTAL_START_EPOCH="${2:?--rental-start-epoch needs seconds}"; shift ;;
    --list) LIST=1 ;;
    -h|--help) sed -n '2,20p' "${BASH_SOURCE[0]}" | sed 's/^# \{0,1\}//'; exit 0 ;;
    *) die "unknown argument: $1" ;;
  esac
  shift
done

if [ "${DRY_RUN}" != 1 ] && { [ "${SESSION_START}" = 1 ] || [ "${LIST}" != 1 ]; }; then
  [ -n "${HOST_PROFILE}" ] || die "--host-profile or HOST_PROFILE is required"
fi
export HOST_PROFILE
export_project_env
cd "${ROOT}"

if [ -x "$(venv_python)" ]; then
  PY="$(venv_python)"
else
  # Before the .venv exists only the stdlib-only helper can run (listing and dry runs).
  PY="$(command -v python3)"
  export PYTHONPATH="${ROOT}/src${PYTHONPATH:+:${PYTHONPATH}}"
fi

if [ "${SESSION_START}" = 1 ]; then
  START_ARGS=(session-start --project-root "${ROOT}")
  [ -z "${HOST_PROFILE}" ] || START_ARGS+=(--host-profile "${HOST_PROFILE}")
  [ -z "${RENTAL_START_EPOCH}" ] || START_ARGS+=(--rental-start-epoch "${RENTAL_START_EPOCH}")
  run "${PY}" -B -m image_correction.vast_host "${START_ARGS[@]}"
  exit $?
fi

if [ "${LIST}" = 1 ]; then
  LIST_ARGS=(steps)
  [ -z "${HOST_PROFILE}" ] || LIST_ARGS+=(--host-profile "${HOST_PROFILE}")
  [ -z "${PHASE}" ] || LIST_ARGS+=(--phase "${PHASE}")
  exec "${PY}" -B -m image_correction.vast_host "${LIST_ARGS[@]}" ${ONLY_ARGS[@]+"${ONLY_ARGS[@]}"}
fi

# No --phase: the helper runs the plan phase, or exactly the --only ids across phases.
RUN_ARGS=(run-plan --project-root "${ROOT}" --python "${PY}")
[ -z "${HOST_PROFILE}" ] || RUN_ARGS+=(--host-profile "${HOST_PROFILE}")
[ -z "${VAST_PROFILE_OUT}" ] || RUN_ARGS+=(--config "${VAST_PROFILE_OUT}")
[ -z "${VAST_EMBEDDING_PROFILE_OUT}" ] || RUN_ARGS+=(--embedding-config "${VAST_EMBEDDING_PROFILE_OUT}")
[ "${DRY_RUN}" != 1 ] || RUN_ARGS+=(--dry-run)
[ -z "${PHASE}" ] || RUN_ARGS+=(--phase "${PHASE}")
[ -z "${RUN_ID}" ] || RUN_ARGS+=(--run-id "${RUN_ID}")
[ -z "${DEADLINE}" ] || RUN_ARGS+=(--deadline-minutes "${DEADLINE}")
[ -z "${CUT}" ] || RUN_ARGS+=(--cut "${CUT}")
[ -z "${RENTAL_START_EPOCH}" ] || RUN_ARGS+=(--rental-start-epoch "${RENTAL_START_EPOCH}")
exec "${PY}" -B -m image_correction.vast_host "${RUN_ARGS[@]}" ${ONLY_ARGS[@]+"${ONLY_ARGS[@]}"}
