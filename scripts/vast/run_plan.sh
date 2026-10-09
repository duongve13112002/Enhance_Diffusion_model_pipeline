#!/usr/bin/env bash
# Run the ordered Vast host plan from configs/vast/*.json (single source of order, timings,
# inputs and fallbacks). A missing input, credential or dependency becomes `not_run` with a
# reason; a failed step is recorded and the plan continues; a heavy runtime that does not
# release VRAM makes every later GPU step `not_run`. A VRAM watcher stops any GPU step that
# exceeds the hard cap. Reports: runs/vast/<run-id>/plan-report.json and one log per step.
#
# Usage: scripts/vast/run_plan.sh [--dry-run] [--phase bootstrap|plan|serve] [--only id]...
#                                  [--run-id ID] [--list] [--host-profile PATH]
set -euo pipefail

# shellcheck source=scripts/vast/common.sh
source "$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)/common.sh"

PHASE="plan"
LIST=0
RUN_ID=""
ONLY_ARGS=()
EXTRA=()

while [ "$#" -gt 0 ]; do
  case "$1" in
    --dry-run) DRY_RUN=1; EXTRA+=(--dry-run) ;;
    --phase) PHASE="${2:?--phase needs a value}"; shift ;;
    --only) ONLY_ARGS+=(--only "${2:?--only needs a step id}"); shift ;;
    --run-id) RUN_ID="${2:?--run-id needs a value}"; shift ;;
    --host-profile) set_host_profile "${2:?--host-profile needs a path}"; shift ;;
    --list) LIST=1 ;;
    -h|--help) sed -n '2,12p' "${BASH_SOURCE[0]}" | sed 's/^# \{0,1\}//'; exit 0 ;;
    *) die "unknown argument: $1" ;;
  esac
  shift
done

export_project_env
cd "${ROOT}"

if [ -x "$(venv_python)" ]; then
  PY="$(venv_python)"
else
  # Before the .venv exists only the stdlib-only helper can run (listing and dry runs).
  PY="$(command -v python3)"
  export PYTHONPATH="${ROOT}/src${PYTHONPATH:+:${PYTHONPATH}}"
fi

if [ "${LIST}" = 1 ]; then
  exec "${PY}" -B -m image_correction.vast_host steps --host-profile "${HOST_PROFILE}" ${ONLY_ARGS[@]+"${ONLY_ARGS[@]}"}
fi

RUN_ARGS=(run-plan --project-root "${ROOT}" --host-profile "${HOST_PROFILE}" --phase "${PHASE}"
  --config "${VAST_PROFILE_OUT}" --python "${PY}")
[ -z "${RUN_ID}" ] || RUN_ARGS+=(--run-id "${RUN_ID}")
exec "${PY}" -B -m image_correction.vast_host "${RUN_ARGS[@]}" ${ONLY_ARGS[@]+"${ONLY_ARGS[@]}"} ${EXTRA[@]+"${EXTRA[@]}"}
