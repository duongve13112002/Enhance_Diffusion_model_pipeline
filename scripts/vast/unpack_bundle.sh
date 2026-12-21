#!/usr/bin/env bash
# Host side of the transfer, run inside the cloned checkout: verify the checkout commit, place
# the plan inputs under runs/vast-inputs and the optional Hugging Face token under .secrets/
# (mode 600, directory 700), then print the next commands. The token arrives on stdin
# (--hf-token-stdin), so it never touches the host's disk anywhere else, an argument vector or
# a log; this script never reads it back and never prints it.
#
# Usage: scripts/vast/unpack_bundle.sh --expect-commit SHA [--inputs DIR] [--hf-token-stdin]
#                         --host-profile PATH [--rental-start-epoch SECONDS] [--dry-run]
# --expect-commit is mandatory (at least 12 lowercase hexadecimal digits): a checkout that is not
# the bundle head is refused, never warned about. The operator normally runs this through
# `python -m image_correction.vast_remote_session stage`, which feeds the token on stdin from a
# local file without a shell redirect.
# The L40S profile requires the original Unix rental start captured before provisioning.
set -euo pipefail

# shellcheck source=scripts/vast/common.sh
source "$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)/common.sh"

INPUTS=""
TOKEN_STDIN=0
EXPECT=""
RENTAL_START_EPOCH=""
MINIMUM_RENTAL_ELAPSED=""
RENTAL_BOOT_SAMPLE=""
while [ "$#" -gt 0 ]; do
  case "$1" in
    --dry-run) DRY_RUN=1 ;;
    --inputs) INPUTS="${2:?--inputs needs a directory}"; shift ;;
    --hf-token-stdin) TOKEN_STDIN=1 ;;
    --expect-commit) EXPECT="${2:?--expect-commit needs a commit id}"; shift ;;
    --host-profile) set_host_profile "${2:?--host-profile needs a path}"; shift ;;
    --rental-start-epoch) RENTAL_START_EPOCH="${2:?--rental-start-epoch needs seconds}"; shift ;;
    --minimum-rental-elapsed-seconds) MINIMUM_RENTAL_ELAPSED="${2:?missing rental elapsed seconds}"; shift ;;
    --rental-boot-sample) RENTAL_BOOT_SAMPLE="${2:?missing rental boot sample}"; shift ;;
    -h|--help) sed -n '2,16p' "${BASH_SOURCE[0]}" | sed 's/^# \{0,1\}//'; exit 0 ;;
    *) die "unknown argument: $1" ;;
  esac
  shift
done

cd "${ROOT}"
[ "${DRY_RUN}" = "1" ] || [ -n "${HOST_PROFILE}" ] || die "--host-profile or HOST_PROFILE is required"
[ -n "${EXPECT}" ] || die "--expect-commit is required (the bundle head printed by make_bundle.sh)"
case "${EXPECT}" in
  *[!0-9a-f]*) die "--expect-commit must be a lowercase hexadecimal commit id" ;;
esac
[ "${#EXPECT}" -ge 12 ] || die "--expect-commit needs at least 12 hexadecimal digits"
head_sha="$(current_commit)"
log "checkout: ${head_sha}"
case "${head_sha}" in
  "${EXPECT}"*) log "checkout matches the expected commit" ;;
  *) die "checkout ${head_sha} is not the expected commit ${EXPECT}" ;;
esac
START_ARGS=(session-start --project-root "${ROOT}")
[ -z "${HOST_PROFILE}" ] || START_ARGS+=(--host-profile "${HOST_PROFILE}")
if [ -n "${RENTAL_START_EPOCH}" ]; then START_ARGS+=(--rental-start-epoch "${RENTAL_START_EPOCH}"); fi
[ -z "${MINIMUM_RENTAL_ELAPSED}" ] || START_ARGS+=(--minimum-rental-elapsed-seconds "${MINIMUM_RENTAL_ELAPSED}")
[ -z "${RENTAL_BOOT_SAMPLE}" ] || START_ARGS+=(--rental-boot-sample "${RENTAL_BOOT_SAMPLE}")
vast_host_cmd "${START_ARGS[@]}"
make_dirs "${ROOT}/runs/vast-inputs" "${ROOT}/.secrets"
if [ "${DRY_RUN}" != "1" ]; then chmod 700 "${ROOT}/.secrets"; fi
if [ -n "${INPUTS}" ]; then
  [ -d "${INPUTS}" ] || die "inputs directory not found: ${INPUTS}"
  run cp -a "${INPUTS}/." "${ROOT}/runs/vast-inputs/"
fi
if [ "${TOKEN_STDIN}" = 1 ]; then
  if [ "${DRY_RUN}" = "1" ]; then
    printf '+ vast_host store-token  (one line from stdin -> %s, mode 600)\n' "${TOKEN_FILE#"${ROOT}/"}"
  else
    vast_host_capture store-token --project-root "${ROOT}" --file ".secrets/huggingface.token"
  fi
else
  log "no token supplied: SAM 3 (gated) steps will be not_run"
fi
printf '%s\n' \
  "Next:" \
  "  Set HOST_PROFILE to the selected project-relative configs/vast/*-host.json path." \
  '  bash scripts/vast/run_plan.sh --host-profile "$HOST_PROFILE" --phase bootstrap --dry-run' \
  '  bash scripts/vast/run_plan.sh --host-profile "$HOST_PROFILE" --phase bootstrap' \
  '  bash scripts/vast/run_plan.sh --host-profile "$HOST_PROFILE" --dry-run' \
  '  bash scripts/vast/run_plan.sh --host-profile "$HOST_PROFILE"'
