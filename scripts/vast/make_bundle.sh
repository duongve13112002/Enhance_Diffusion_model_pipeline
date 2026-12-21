#!/usr/bin/env bash
# PM machine side of the transfer: create a verified git bundle of one committed branch and
# print the bundle head commit and the `stage` command that sends it over the pinned SSH
# connection. The bundle holds committed content only (no .venv, models, runs, .secrets or any
# untracked file), so nothing private can travel inside it. A working tree with uncommitted or
# untracked changes is refused: the host would run a commit that differs from what was tested.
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
    -h|--help) sed -n '2,12p' "${BASH_SOURCE[0]}" | sed 's/^# \{0,1\}//'; exit 0 ;;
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

if [ "${DRY_RUN}" = "1" ]; then
  printf '+ git -C %s status --porcelain --untracked-files=all  (must print nothing)\n' "${ROOT}"
else
  dirty="$(git -C "${ROOT}" status --porcelain --untracked-files=all)"
  [ -z "${dirty}" ] || die "the working tree is not clean; commit or remove the changes first"
fi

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
BUNDLE_REL="${BUNDLE#"${ROOT}"/}"
printf '%s\n' \
  "Bundle head commit: ${HEAD_SHA}" \
  "Use project Python. Replace HOST, PORT, REMOTE_PROFILE, key file, fingerprint and the original rental start (UTC epoch seconds captured before provisioning)." \
  "  python -m image_correction.vast_remote_session stage --confirm-live --host HOST --port PORT --remote-profile REMOTE_PROFILE --user root --identity-file .secrets/vast-ssh-key --host-key-fingerprint SHA256:... --bundle ${BUNDLE_REL} --branch ${BRANCH} --expect-commit ${HEAD_SHA} --rental-start-epoch RENTAL_START_EPOCH --inputs-dir runs/vast-inputs --hf-token-file .secrets/huggingface.token" \
  "stage uploads the bundle and its checksum over the pinned connection, verifies the checksum, clones the branch, copies the plan inputs and runs unpack_bundle.sh --expect-commit with the token on stdin (gated SAM 3 only; never an argument, never logged)."
