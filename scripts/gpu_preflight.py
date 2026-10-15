"""Shared CPU live-run preflight: step 1 of every GPU run (R3-GPU-PREFLIGHT; R-254, R-255).

``python scripts/gpu_preflight.py --project-root . --profile configs/preflight/<run>.example.yaml
--run <run-kind>`` checks, on CPU and without loading a model or making a network call, that the
runtime profiles load, paths stay inside the project root, the pinned model artifacts verify,
the run script owns the torch precision, the output is fresh, required key files exist (never
read) and no GPU lease or resident process conflicts. It prints one pass/fail table.

Exit codes: 0 every check passed or was reported ``not_checked``; 2 at least one check failed
(nothing was started). The same checks run inside every GPU entry point via
``--preflight-profile``; this script runs them alone. Its run bindings come from the profile
(runtime profiles, outputs, groups); the GPUs are read from those runtime profiles, so a
profile whose ``gpu.gpu_ids`` differ from the runtime profile's GPUs is refused here too.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path


def main(argv: list[str] | None = None) -> int:
    from image_correction.gpu_preflight import (
        RUN_KINDS,
        RunBinding,
        run_preflight,
        runtime_gpu_ids,
    )
    from image_correction.gpu_preflight_profile import PreflightProfileError, load_preflight_profile
    from image_correction.paths import ProjectPaths

    parser = argparse.ArgumentParser(description=(__doc__ or "").split("\n", 1)[0])
    parser.add_argument("--project-root", required=True, type=Path)
    parser.add_argument("--profile", required=True, help="project-relative preflight profile")
    parser.add_argument("--run", required=True, choices=sorted(RUN_KINDS), help="run kind")
    args = parser.parse_args(argv)
    binding = RunBinding(args.run, ())
    try:
        loaded = load_preflight_profile(ProjectPaths(args.project_root), args.profile)
        profile = loaded.profile
        binding = RunBinding(
            args.run,
            profile.runtime_profiles,
            profile.outputs,
            gpu_ids=runtime_gpu_ids(
                args.project_root, profile.runtime_profiles, profile.artifact_groups
            )
            if RUN_KINDS[args.run].local_gpu
            else None,
        )
    except (PreflightProfileError, ValueError, OSError):
        pass  # run_preflight reports the same refusal as a named table row
    report = run_preflight(args.project_root, args.profile, binding)
    print(report.render())
    return report.exit_code


if __name__ == "__main__":
    sys.exit(main())
