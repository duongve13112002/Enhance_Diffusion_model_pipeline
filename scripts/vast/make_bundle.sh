#!/usr/bin/env bash
# PM machine side of the transfer: create a verified git bundle of one committed branch and
# print the scp commands. The bundle holds committed content only (no .venv, models, runs,
# .secrets or any untracked file), so nothing private can travel inside it.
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

BUNDLE="${OUT_DIR}/image-correction-${BRANCH//\//-}.bundle"
make_dirs "${OUT_DIR}"
run git -C "${ROOT}" bundle create "${BUNDLE}" "${BRANCH}"
run git -C "${ROOT}" bundle verify "${BUNDLE}"
if [ "${DRY_RUN}" != "1" ]; then
  sha256sum "${BUNDLE}" | tee "${BUNDLE}.sha256"
fi
printf '%s\n' \
  "Next, from this machine (replace HOST, PORT and the remote directory):" \
  "  scp -P PORT \"${BUNDLE}\" \"${BUNDLE}.sha256\" root@HOST:/workspace/" \
  "  scp -P PORT -r runs/vast-inputs root@HOST:/workspace/inputs   # plan inputs named in the host profile" \
  "  scp -P PORT .secrets/huggingface.token root@HOST:/workspace/huggingface.token   # only for gated SAM 3" \
  "On the host:" \
  "  git clone /workspace/$(basename "${BUNDLE}") -b ${BRANCH} image-correction" \
  "  cd image-correction && bash scripts/vast/unpack_bundle.sh --inputs /workspace/inputs --hf-token /workspace/huggingface.token"
