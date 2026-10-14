"""SAM 3 count dump: every candidate above a floor threshold (R-256; R3-SAM-COUNT-SWEEP).

Runs the route's own SAM 3 artifact (Transformers ``Sam3Model`` and ``Sam3Processor``, the
runtime profile's snapshot, revision, attention backend and TF32 policy) over every image of
the registered count set, once per phrase variant of the stored ``sam`` report, and writes
each candidate's score, object score, presence, box and run-length mask to a new JSONL file
under ``runs/``. The offline recount (``scripts/sam_count_sweep.py``) needs no model.

Everything comes from one validated sweep profile (``configs/evaluation/``): dtype, devices,
floor threshold, variants, queue and retry bounds, output path. Requires ``--confirm-live``
(GPU inference). The script never reads ``.secrets/`` and makes no VLM or cloud call; a
text-only translation variant needs the VLM and is recorded ``not_run``.

Exit codes: 0 complete; 1 written but incomplete, cancelled or failed; 2 refused (nothing
written). Prints one JSON line.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path


def _refused(error: Exception, subject: str = "the dump") -> int:
    from image_correction.sam_count_sweep_profile import refusal_text

    print(json.dumps({"status": "refused", "error": refusal_text(error, subject)}), file=sys.stderr)
    return 2


def command_run(args: argparse.Namespace) -> int:
    from image_correction.config import ConfigurationError, load_runtime_settings
    from image_correction.count_qualification import CountQualificationError, load_set
    from image_correction.gpu_preflight import RunBinding, enforce_preflight
    from image_correction.language_tables import configure_language_data_root
    from image_correction.paths import ProjectPaths
    from image_correction.sam_count_dump import DumpRunError, load_source_report, run_dump
    from image_correction.sam_count_sweep_profile import SweepProfileError, load_sweep_profile

    if not args.confirm_live:
        return _refused(
            ValueError("the dump runs SAM 3 on the configured devices; pass --confirm-live")
        )
    step = f"sweep profile {args.config}"
    try:
        paths = ProjectPaths(args.project_root)
        loaded = load_sweep_profile(paths, args.config)
        inputs = loaded.profile.inputs
        # Step 1 of every GPU run (decision 337(2)): before any model load.
        refused = enforce_preflight(
            args.project_root,
            args.preflight_profile,
            RunBinding(
                "sam_count_dump",
                (inputs.runtime_profile,),
                (loaded.profile.dump.output,),
                groups=("sam3",),
                gpu_ids=tuple(loaded.profile.dump.gpu_ids),
            ),
        )
        if refused is not None:
            return refused
        configure_language_data_root(args.project_root)
        step = f"runtime profile {inputs.runtime_profile}"
        runtime = load_runtime_settings(inputs.runtime_profile, args.project_root)
        step = f"count set {inputs.count_set}"
        count_set = load_set(paths, inputs.count_set)
        step = f"source report {inputs.source_report}"
        report, report_sha256 = load_source_report(paths, inputs.source_report)
        step = "the dump run"
        outcome = run_dump(
            paths=paths,
            loaded=loaded,
            count_set=count_set,
            report=report,
            report_sha256=report_sha256,
            runtime=runtime,
        )
    except (
        CountQualificationError,
        ConfigurationError,
        DumpRunError,
        SweepProfileError,
        ValueError,
    ) as error:
        return _refused(error, f"refused at {step}")
    print(
        json.dumps(
            {
                "status": outcome.status,
                "images_written": outcome.images_written,
                "images_failed": outcome.images_failed,
                "reason": outcome.reason,
                "output": outcome.output.relative_to(paths.root).as_posix(),
                "profile_sha256": loaded.sha256,
            }
        )
    )
    return 0 if outcome.status == "complete" else 1


def main(argv: list[str] | None = None) -> int:
    from image_correction.gpu_preflight import add_preflight_argument

    parser = argparse.ArgumentParser(description=(__doc__ or "").split("\n", 1)[0])
    parser.add_argument("--project-root", required=True, type=Path)
    parser.add_argument("--config", required=True, help="project-relative sweep profile")
    parser.add_argument("--confirm-live", action="store_true")
    add_preflight_argument(parser)
    return command_run(parser.parse_args(argv))


if __name__ == "__main__":
    raise SystemExit(main())
