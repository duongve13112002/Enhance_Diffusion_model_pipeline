"""Offline recount of a SAM 3 count dump (R-256; R3-SAM-COUNT-SWEEP; no model, no GPU).

Re-scores every configuration of the sweep profile's grid (phrase policy x threshold or
stability band x overlap dedupe) from the stored candidates with the production count
reading, selects one leave-one-entity-out and writes ``<output_name>.json`` and ``.md`` to a
new location under ``runs/``. Refused when the dump is not of the registered set and source
report, or incomplete while ``sweep.allow_partial_dump`` is false.

Exit codes: 0 written; 2 refused (nothing written). Prints one JSON line.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path


def _refused(error: Exception, subject: str) -> int:
    from image_correction.sam_count_sweep_profile import refusal_text

    print(json.dumps({"status": "refused", "error": refusal_text(error, subject)}), file=sys.stderr)
    return 2


def command_run(args: argparse.Namespace) -> int:
    from image_correction.count_qualification import CountQualificationError, load_set
    from image_correction.language_tables import configure_language_data_root
    from image_correction.paths import ProjectPaths
    from image_correction.sam_count_dump import load_source_report
    from image_correction.sam_count_dump_records import DumpError, read_dump
    from image_correction.sam_count_sweep import (
        SweepError,
        make_recounter,
        run_sweep,
        write_outputs,
    )
    from image_correction.sam_count_sweep_profile import (
        INPUT_DIRECTORIES,
        SweepProfileError,
        load_sweep_profile,
        resolve_inside,
    )

    step = f"sweep profile {args.config}"
    try:
        paths = ProjectPaths(args.project_root)
        loaded = load_sweep_profile(paths, args.config)
        profile = loaded.profile
        configure_language_data_root(args.project_root)
        step = f"count set {profile.inputs.count_set}"
        count_set = load_set(paths, profile.inputs.count_set)
        step = f"source report {profile.inputs.source_report}"
        report, report_digest = load_source_report(paths, profile.inputs.source_report)
        step = f"dump {profile.sweep.dump}"
        dump_path = resolve_inside(
            paths, profile.sweep.dump, INPUT_DIRECTORIES, require_exists=True
        )
        dump = read_dump(dump_path, max_bytes=profile.sweep.max_dump_bytes)
        step = "the recount"
        recounter = make_recounter(dump, count_set, loaded, report_digest)
        result = run_sweep(recounter, loaded, report, report_digest)
        targets = write_outputs(paths, loaded, result)
    except (CountQualificationError, DumpError, SweepError, SweepProfileError, ValueError) as error:
        return _refused(error, f"refused at {step}")
    selected = result.document["selected_in_sample"]
    held_out = result.document["leave_one_entity_out"]
    print(
        json.dumps(
            {
                "status": "written",
                "outputs": [item.relative_to(paths.root).as_posix() for item in targets],
                "dump_complete": dump.complete,
                "configurations": len(result.document["configs"]),
                "selected_in_sample": selected["config"],
                "held_out_false_attestations": held_out["held_out_total"]["false_attestations"],
            }
        )
    )
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=(__doc__ or "").split("\n", 1)[0])
    parser.add_argument("--project-root", required=True, type=Path)
    parser.add_argument("--config", required=True, help="project-relative sweep profile")
    return command_run(parser.parse_args(argv))


if __name__ == "__main__":
    raise SystemExit(main())
