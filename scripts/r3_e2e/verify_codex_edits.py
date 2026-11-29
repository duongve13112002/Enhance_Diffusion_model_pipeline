"""Register pinned Codex edit intake or run one diagnostic verification."""

from __future__ import annotations

import argparse
import asyncio
import json
from collections.abc import Sequence

from image_correction.codex_edit_verification import (
    CodexIntakeIndex,
    bind_codex_row,
    run_codex_diagnostic,
)
from image_correction.config import load_runtime_settings
from image_correction.edit_source_approval import MAX_APPROVAL_BYTES
from image_correction.named_edit_manifest import (
    ArtifactPin,
    create_edit_document,
    edit_document,
    read_edit_artifact,
    sha256,
)


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--project-root", required=True)
    parser.add_argument("--config", required=True)
    commands = parser.add_subparsers(dest="command", required=True)
    register = commands.add_parser("register")
    register.add_argument("--reviewed-index", required=True)
    register.add_argument("--output-index", required=True)
    verify = commands.add_parser("verify")
    verify.add_argument("--index", required=True)
    verify.add_argument("--index-sha256", required=True)
    verify.add_argument("--case-id", required=True)
    verify.add_argument("--confirm-live", action="store_true", required=True)
    args = parser.parse_args(argv)
    try:
        resolved = load_runtime_settings(args.config, args.project_root)
        block = resolved.settings.named_edit_verification
        if block is None:
            raise ValueError("named edit profile required")
        paths = resolved.project_paths
        if args.command == "register":
            data = read_edit_artifact(paths, args.reviewed_index, {"runs"}, MAX_APPROVAL_BYTES)
            index = CodexIntakeIndex.model_validate(edit_document(data))
            if index.manifest_sha256 != block.manifest.sha256:
                raise ValueError("intake registration differs")
            for row in index.rows:
                bind_codex_row(resolved, row, intake_sha256=sha256(data))
            digest = create_edit_document(paths, args.output_index, {"runs"}, index)
            print(
                json.dumps(
                    {"status": "registered", "index_sha256": digest, "rows": len(index.rows)}
                )
            )
            return 0
        pin = ArtifactPin(path=args.index, sha256=args.index_sha256)
        output = asyncio.run(run_codex_diagnostic(resolved, pin, args.case_id))
    except (OSError, RuntimeError, ValueError):
        print(json.dumps({"status": "refused", "reason": "codex_edit_intake_refused"}))
        return 2
    print(json.dumps(output, sort_keys=True))
    return 0 if output["status"] == "observed" else 2


if __name__ == "__main__":
    raise SystemExit(main())
