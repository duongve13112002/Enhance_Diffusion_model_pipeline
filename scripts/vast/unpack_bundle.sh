#!/usr/bin/env bash
# Host side of the transfer, run inside the cloned checkout: verify the checkout commit, place
# the plan inputs under runs/vast-inputs and the optional Hugging Face token under .secrets/
# (mode 600, directory 700), then print the next commands. The token arrives on stdin
# (--hf-token-stdin), so it never touches the host's disk anywhere else, an argument vector or
# a log; this script never reads it back and never prints it.
#
# Usage: scripts/vast/unpack_bundle.sh [--inputs DIR] [--expect-commit SHA] [--hf-token-stdin]
#                                      [--dry-run]
#   e.g. ssh -p PORT root@HOST 'cd /workspace/image-correction && \
#        bash scripts/vast/unpack_bundle.sh --hf-token-stdin' < <local token file>
set -euo pipefail

# shellcheck source=scripts/vast/common.sh
source "$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)/common.sh"

INPUTS=""
TOKEN_STDIN=0
EXPECT=""
while [ "$#" -gt 0 ]; do
  case "$1" in
    --dry-run) DRY_RUN=1 ;;
    --inputs) INPUTS="${2:?--inputs needs a directory}"; shift ;;
    --hf-token-stdin) TOKEN_STDIN=1 ;;
    --expect-commit) EXPECT="${2:?--expect-commit needs a commit id}"; shift ;;
    -h|--help) sed -n '2,13p' "${BASH_SOURCE[0]}" | sed 's/^# \{0,1\}//'; exit 0 ;;
    *) die "unknown argument: $1" ;;
  esac
  shift
done

cd "${ROOT}"
if [ -n "${EXPECT}" ]; then
  case "${EXPECT}" in
    *[!0-9a-f]*|'') die "--expect-commit must be a lowercase hexadecimal commit id" ;;
  esac
  [ "${#EXPECT}" -ge 12 ] || die "--expect-commit needs at least 12 hexadecimal digits"
fi
head_sha="$(current_commit)"
log "checkout: ${head_sha}"
if [ -n "${EXPECT}" ]; then
  case "${head_sha}" in
    "${EXPECT}"*) log "checkout matches the expected commit" ;;
    *) die "checkout ${head_sha} is not the expected commit ${EXPECT}" ;;
  esac
else
  warn "no --expect-commit: the checkout commit is not verified against the bundle head"
fi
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
  "  bash scripts/vast/run_plan.sh --session-start      # start the rental clock once, at rental start" \
  "  bash scripts/vast/bootstrap.sh --dry-run           # review every command" \
  "  bash scripts/vast/bootstrap.sh                     # fetch group runs concurrently; see --fetch-jobs" \
  "  bash scripts/vast/run_plan.sh --dry-run            # review the plan, the deadline and the cut order" \
  "  bash scripts/vast/run_plan.sh                      # the ordered plan (add --cut N when time is short)" \
  "  bash scripts/vast/run_plan.sh --phase serve        # SGLang, vLLM-Omni FLUX and Qwen probes"
