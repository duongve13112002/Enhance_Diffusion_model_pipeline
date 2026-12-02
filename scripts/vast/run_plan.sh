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
#                                  [--deadline-minutes N] [--cut N] [--session-start]
#   --session-start       record the rental start once (the clock the deadline counts from)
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
RUN_ID=""
DEADLINE=""
CUT=""
ONLY_ARGS=()
EXTRA=()

while [ "$#" -gt 0 ]; do
  case "$1" in
    --dry-run) DRY_RUN=1; EXTRA+=(--dry-run) ;;
    --phase) PHASE="${2:?--phase needs a value}"; shift ;;
    --only) ONLY_ARGS+=(--only "${2:?--only needs a step id}"); shift ;;
    --run-id) RUN_ID="${2:?--run-id needs a value}"; shift ;;
    --host-profile) set_host_profile "${2:?--host-profile needs a path}"; shift ;;
    --deadline-minutes) DEADLINE="${2:?--deadline-minutes needs a number}"; shift ;;
    --cut) CUT="${2:?--cut needs a number}"; shift ;;
    --session-start) SESSION_START=1 ;;
    --list) LIST=1 ;;
    -h|--help) sed -n '2,19p' "${BASH_SOURCE[0]}" | sed 's/^# \{0,1\}//'; exit 0 ;;
    *) die "unknown argument: $1" ;;
  esac
  shift
done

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
  exec "${PY}" -B -m image_correction.vast_host session-start --project-root "${ROOT}"
fi

if [ "${LIST}" = 1 ]; then
  LIST_ARGS=(steps --host-profile "${HOST_PROFILE}")
  [ -z "${PHASE}" ] || LIST_ARGS+=(--phase "${PHASE}")
  exec "${PY}" -B -m image_correction.vast_host "${LIST_ARGS[@]}" ${ONLY_ARGS[@]+"${ONLY_ARGS[@]}"}
fi

# No --phase: the helper runs the plan phase, or exactly the --only ids across phases.
RUN_ARGS=(run-plan --project-root "${ROOT}" --host-profile "${HOST_PROFILE}"
  --config "${VAST_PROFILE_OUT}" --embedding-config "${VAST_EMBEDDING_PROFILE_OUT}"
  --python "${PY}")
[ -z "${PHASE}" ] || RUN_ARGS+=(--phase "${PHASE}")
[ -z "${RUN_ID}" ] || RUN_ARGS+=(--run-id "${RUN_ID}")
[ -z "${DEADLINE}" ] || RUN_ARGS+=(--deadline-minutes "${DEADLINE}")
[ -z "${CUT}" ] || RUN_ARGS+=(--cut "${CUT}")
exec "${PY}" -B -m image_correction.vast_host "${RUN_ARGS[@]}" ${ONLY_ARGS[@]+"${ONLY_ARGS[@]}"} ${EXTRA[@]+"${EXTRA[@]}"}
