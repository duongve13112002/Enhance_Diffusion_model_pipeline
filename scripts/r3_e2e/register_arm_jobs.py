"""Register the jobs of the primary Haiku VLM arm (decision 412): write the pinned manifest.

Reads one or more e2e plans (generation or edit), takes each case's mode and the SHA-256 of its
prompt text as the merged step sees it (UTF-8 bytes of the original prompt), and writes the
manifest the profile pins by digest. The output is create-only under ``configs/``; the printed
digest is the value for ``claude.escalation.primary_vlm_arm.job_manifest_sha256``. The PM runs it
once, before the window opens: the arm refuses any job that is not in the manifest.

The call limits come from the runtime profile (decisions 315, 457: a limit is the administrator's
value, ``null`` is unlimited) and are written into the manifest (schema v2), so a later change of
any limit needs a new manifest and a new pinned digest. The profile may carry a placeholder
digest while this runs; nothing here reads the pinned file.

No model, network or credential is touched.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
from collections.abc import Sequence
from pathlib import Path
from typing import TYPE_CHECKING

from image_correction.call_limits import limit_label
from image_correction.claude_arm_manifest import manifest_document
from image_correction.claude_settings import ArmLimits
from image_correction.config import load_runtime_settings
from image_correction.paths import ProjectPaths

if TYPE_CHECKING or __package__:
    from .run_generation_e2e import EditCaseSpec, read_plan
else:
    from run_generation_e2e import EditCaseSpec, read_plan


def register(
    paths: ProjectPaths,
    plans: Sequence[Path],
    decision: str,
    output: Path,
    runtime_profile: Path,
) -> dict[str, object]:
    """Write the manifest for ``plans`` and return its digest, counts and bound limits."""

    claude = load_runtime_settings(runtime_profile, paths.root).settings.claude
    if claude is None or claude.escalation.primary_vlm_arm.authorizing_decision != decision:
        raise ValueError("the runtime profile does not declare the arm window of the decision")
    limits = ArmLimits.of(claude.escalation)
    ceiling = limits.window_calls
    jobs: list[tuple[str, str]] = []
    for plan_path in plans:
        plan, _ = read_plan(paths, plan_path)
        for case in plan.cases:
            mode = "edit" if isinstance(case, EditCaseSpec) else "generate"
            jobs.append((mode, hashlib.sha256(case.prompt.encode("utf-8")).hexdigest()))
    if len(set(jobs)) != len(jobs):
        raise ValueError("the plans repeat a job")
    if not jobs or (ceiling is not None and len(jobs) > ceiling):
        raise ValueError("the manifest must list between one job and the window limit")
    data = manifest_document(decision, jobs, limits)
    target = paths.resolve(output, approved_directories={"configs"})
    target.parent.mkdir(parents=True, exist_ok=True)
    with target.open("xb") as stream:
        stream.write(data)
    return {
        "output": target.relative_to(paths.root).as_posix(),
        "jobs": len(jobs),
        "window_limit": limit_label(ceiling),
        "bound_limits": limits.as_record(),
        "job_manifest_sha256": hashlib.sha256(data).hexdigest(),
    }


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--plan", action="append", required=True, type=Path)
    parser.add_argument("--decision", required=True)
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--runtime-profile", required=True, type=Path)
    parser.add_argument("--project-root", type=Path, default=Path("."))
    args = parser.parse_args(argv)
    paths = ProjectPaths(args.project_root)
    try:
        result = register(paths, args.plan, args.decision, args.output, args.runtime_profile)
    except (ValueError, OSError, RuntimeError) as error:
        # RuntimeError covers the driver's plan refusals (E2EError); only the class is printed.
        print(f"register_arm_jobs: {type(error).__name__}", file=sys.stderr)
        return 1
    print(json.dumps(result, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
