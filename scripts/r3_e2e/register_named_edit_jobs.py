"""Create the pinned named-edit registration and its approved FLUX run plan."""

from __future__ import annotations

import argparse
import json
from collections.abc import Mapping, Sequence
from pathlib import Path

from image_correction.config import MAX_CONFIG_BYTES, load_profile_yaml
from image_correction.edit_source_approval import ZERO_SHA256
from image_correction.named_edit_manifest import (
    EDIT_MANIFEST_SCHEMA,
    NamedEditJob,
    NamedEditManifest,
    NamedEditSettings,
    create_edit_document,
    edit_document,
    edit_path,
    load_approved_sources,
    read_edit_artifact,
    sha256,
)
from image_correction.paths import ProjectPaths


def registration(
    paths: ProjectPaths, block: NamedEditSettings, template: object
) -> tuple[NamedEditManifest, dict[str, object]]:
    if not isinstance(template, Mapping) or template.get("schema") != "r3-e2e-edit-plan/1":
        raise ValueError("named edit registration requires an edit template")
    cases = template.get("cases")
    policy = template.get("policy")
    if not isinstance(cases, list) or not isinstance(policy, dict):
        raise ValueError("named edit template is incomplete")
    approvals = load_approved_sources(paths, block.approvals)
    jobs: list[NamedEditJob] = []
    bound: list[dict[str, object]] = []
    for case in cases:
        if not isinstance(case, dict) or set(case) != {
            "case_id",
            "source_image",
            "source_sha256",
            "prompt",
        }:
            raise ValueError("named edit template case is malformed")
        case_id = case["case_id"]
        if case_id not in approvals:
            continue
        approved, approval_sha256 = approvals[case_id]
        if (
            approved.source_image != case["source_image"]
            or case["source_sha256"] not in {ZERO_SHA256, approved.source_sha256}
            or not isinstance(case["prompt"], str)
            or not case["prompt"].strip()
        ):
            raise ValueError("named edit template conflicts with source approval")
        bound.append(case | {"source_sha256": approved.source_sha256})
        jobs.extend(
            NamedEditJob(
                arm=grant.arm,
                case_id=case_id,
                mode="edit",
                source_sha256=approved.source_sha256,
                prompt_sha256=sha256(case["prompt"].encode("utf-8")),
                approval_sha256=approval_sha256,
            )
            for grant in block.slots
        )
    if {job.case_id for job in jobs} != set(approvals):
        raise ValueError("named edit template omits a pinned approval")
    manifest = NamedEditManifest.model_validate(
        {
            "schema": EDIT_MANIFEST_SCHEMA,
            "authorizing_decision": block.authorizing_decision,
            "window": block.window,
            "slots": block.slots,
            "jobs": jobs,
        }
    )
    return manifest, dict(template) | {
        "cases": bound,
        "policy": policy | {"allow_cloud": True},
        "registered_set": f"named edit evaluation (decision {block.authorizing_decision})",
        "provider_profile_id": block.editor_route,
    }


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--project-root", required=True, type=Path)
    parser.add_argument("--draft-profile", required=True)
    parser.add_argument("--template", required=True)
    parser.add_argument("--bound-plan", required=True)
    args = parser.parse_args(argv)
    try:
        paths = ProjectPaths(args.project_root)
        profile = load_profile_yaml(
            read_edit_artifact(paths, args.draft_profile, {"configs"}, MAX_CONFIG_BYTES).decode()
        )
        block = NamedEditSettings.model_validate(profile["named_edit_verification"])
        manifest, plan = registration(
            paths,
            block,
            edit_document(read_edit_artifact(paths, args.template, {"configs"}, MAX_CONFIG_BYTES)),
        )
        target = edit_path(paths, args.bound_plan, {"configs"}, exists=False)
        digest = create_edit_document(paths, block.manifest.path, {"configs"}, manifest)
        with target.open("x", encoding="utf-8", newline="\n") as handle:
            json.dump(plan, handle, ensure_ascii=False, indent=2, allow_nan=False)
            handle.write("\n")
    except (OSError, TypeError, ValueError, KeyError):
        print(json.dumps({"status": "refused", "reason": "named_edit_registration_refused"}))
        return 2
    print(
        json.dumps({"status": "registered", "manifest_sha256": digest, "rows": len(manifest.jobs)})
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
