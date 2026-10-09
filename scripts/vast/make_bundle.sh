#!/usr/bin/env bash
# PM machine side of the transfer: create a verified git bundle of one committed branch and
# print the exact copy commands, the bundle head commit and the host-side verification. The
# bundle holds committed content only (no .venv, models, runs, .secrets or any untracked
# file), so nothing private can travel inside it.
#
# Usage: scripts/vast/make_bundle.sh <branch> [output-dir]      (default output .tmp/vast-transfer)
#        [--dry-run]
set -euo pipefail

# shellcheck source=scripts/vast/common.sh
source "$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)/common.sh"

BRANCH=""
OUT_DIR="${ROOT}/.tmp/vast-transfer"
while [ "$#" -gt 0 ]; do
  case "$1" in
    --dry-run) DRY_RUN=1 ;;
    -h|--help) sed -n '2,10p' "${BASH_SOURCE[0]}" | sed 's/^# \{0,1\}//'; exit 0 ;;
    *)
      if [ -z "${BRANCH}" ]; then BRANCH="$1"; else OUT_DIR="$1"; fi
      ;;
  esac
  shift
done
[ -n "${BRANCH}" ] || die "usage: make_bundle.sh <branch> [output-dir] [--dry-run]"
case "${OUT_DIR}" in
  "${ROOT}"/*) ;;
  *) die "the output directory must stay inside the project root" ;;
esac

BUNDLE_NAME="image-correction-${BRANCH//\//-}.bundle"
BUNDLE="${OUT_DIR}/${BUNDLE_NAME}"
make_dirs "${OUT_DIR}"
run git -C "${ROOT}" bundle create "${BUNDLE}" "${BRANCH}"
run git -C "${ROOT}" bundle verify "${BUNDLE}"
if [ "${DRY_RUN}" = "1" ]; then
  HEAD_SHA="<head commit of ${BRANCH}>"
else
  HEAD_SHA="$(git -C "${ROOT}" rev-parse --verify "${BRANCH}^{commit}")"
  (cd "${OUT_DIR}" && sha256sum "${BUNDLE_NAME}" | tee "${BUNDLE_NAME}.sha256")
fi
printf '%s\n' \
  "Bundle head commit: ${HEAD_SHA}" \
  "Next, from this machine (replace HOST and PORT):" \
  "  scp -P PORT \"${BUNDLE}\" \"${BUNDLE}.sha256\" root@HOST:/workspace/" \
  "  scp -P PORT -r runs/vast-inputs root@HOST:/workspace/inputs   # plan inputs named in the host profile" \
  "On the host:" \
  "  cd /workspace && sha256sum -c ${BUNDLE_NAME}.sha256" \
  "  git clone /workspace/${BUNDLE_NAME} -b ${BRANCH} image-correction" \
  "From this machine, one command unpacks the inputs, verifies the commit and passes the token on stdin" \
  "(gated SAM 3 only; the token is never copied as a file by scp, never an argument, never logged):" \
  "  ssh -p PORT root@HOST 'cd /workspace/image-correction && bash scripts/vast/unpack_bundle.sh --inputs /workspace/inputs --expect-commit ${HEAD_SHA} --hf-token-stdin' < .secrets/huggingface.token"
