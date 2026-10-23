#!/usr/bin/env bash
# Run a command with --source-sha256 of a staged source file appended.
#
#   with_source_digest.sh SOURCE_FILE COMMAND [ARG...]
#
# images_edit_qualification requires the source digest as an argument. The kit stages the source
# image as an input (runs/vast-inputs), so the digest is computed here from the very file the
# command receives, never typed into a profile. Used by the requal-*-images-edit steps.
set -euo pipefail

if [ "$#" -lt 2 ]; then
  echo "usage: with_source_digest.sh SOURCE_FILE COMMAND [ARG...]" >&2
  exit 2
fi
source_file="$1"
shift
if [ ! -f "${source_file}" ]; then
  echo "source file not found: ${source_file}" >&2
  exit 2
fi
digest="$(sha256sum -- "${source_file}" | cut -d' ' -f1)"
exec "$@" --source-sha256 "${digest}"
