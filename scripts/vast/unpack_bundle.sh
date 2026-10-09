#!/usr/bin/env bash
# Host side of the transfer, run inside the cloned checkout: place the plan inputs under
# runs/vast-inputs and the optional Hugging Face token under .secrets/ (mode 600), then
# print the next commands. It never reads the token and never prints it.
#
# Usage: scripts/vast/unpack_bundle.sh [--inputs DIR] [--hf-token FILE] [--dry-run]
set -euo pipefail

# shellcheck source=scripts/vast/common.sh
source "$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)/common.sh"

INPUTS=""
TOKEN=""
while [ "$#" -gt 0 ]; do
  case "$1" in
    --dry-run) DRY_RUN=1 ;;
    --inputs) INPUTS="${2:?--inputs needs a directory}"; shift ;;
    --hf-token) TOKEN="${2:?--hf-token needs a file}"; shift ;;
    -h|--help) sed -n '2,7p' "${BASH_SOURCE[0]}" | sed 's/^# \{0,1\}//'; exit 0 ;;
    *) die "unknown argument: $1" ;;
  esac
  shift
done

cd "${ROOT}"
if [ -d .git ] && [ "${DRY_RUN}" != "1" ]; then
  log "checkout: $(git rev-parse --short HEAD) on $(git rev-parse --abbrev-ref HEAD)"
fi
make_dirs "${ROOT}/runs/vast-inputs" "${ROOT}/.secrets"
if [ "${DRY_RUN}" != "1" ]; then chmod 700 "${ROOT}/.secrets"; fi
if [ -n "${INPUTS}" ]; then
  [ -d "${INPUTS}" ] || die "inputs directory not found: ${INPUTS}"
  run cp -a "${INPUTS}/." "${ROOT}/runs/vast-inputs/"
fi
if [ -n "${TOKEN}" ]; then
  [ -f "${TOKEN}" ] || die "token file not found: ${TOKEN}"
  run install -m 600 "${TOKEN}" "${ROOT}/.secrets/huggingface.token"
else
  log "no token supplied: SAM 3 (gated) steps will be not_run"
fi
printf '%s\n' \
  "Next:" \
  "  bash scripts/vast/bootstrap.sh --dry-run          # review every command" \
  "  bash scripts/vast/bootstrap.sh                    # about 45-55 min (downloads overlap the llama.cpp build)" \
  "  bash scripts/vast/run_plan.sh --dry-run           # review the plan and the missing inputs" \
  "  bash scripts/vast/run_plan.sh                     # the ordered plan" \
  "  bash scripts/vast/serve_sglang.sh install && bash scripts/vast/serve_sglang.sh run --probe" \
  "  bash scripts/vast/serve_vllm.sh install && bash scripts/vast/serve_vllm.sh run --probe"
