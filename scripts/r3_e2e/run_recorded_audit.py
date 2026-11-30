"""Run only the production observation-first auditor on a stored correction job."""

from __future__ import annotations

import argparse
import hashlib
import json
import time
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import Any

from image_correction.audit_receipt import ConfiguredAuditIdentity, configured_audit_identity
from image_correction.audit_service import AuditExecution, AuditExecutionError, AuditInvocation
from image_correction.config import ResolvedRuntimeSettings, load_runtime_settings
from image_correction.contracts import CorrectionRequest, CorrectionRequestV06
from image_correction.correction_runtime import planning_request
from image_correction.gpu_preflight import (
    RunBinding,
    add_preflight_argument,
    enforce_preflight,
    runtime_gpu_ids,
)
from image_correction.image_headers import read_encoded_image_header
from image_correction.json_depth import MAX_STORED_JSON_DEPTH, loads_bounded
from image_correction.paths import ProjectPaths
from image_correction.qwen_client import LocalImageAttachment
from image_correction.requirement_ledger import RequirementLedger
from image_correction.requirement_runtime import requirement_audit_runtime_from_settings
from image_correction.vlm_prompts import ImageManifestEntry


def _record(paths: ProjectPaths, path: Path, kind: str, limit: int) -> dict[str, Any]:
    target = paths.resolve(path, approved_directories={"runs"}, require_exists=True)
    with target.open("rb") as stream:
        data = stream.read(limit + 1)
    if len(data) > limit or target.name != f"{kind}-{hashlib.sha256(data).hexdigest()}.blob":
        raise ValueError("record digest or byte bound refused")
    record = loads_bounded(data, max_depth=MAX_STORED_JSON_DEPTH)
    if not isinstance(record, dict):
        raise ValueError("record shape refused")
    return record


def prepare(
    resolved: ResolvedRuntimeSettings,
    *,
    planning_path: Path,
    request_path: Path,
    source_path: Path,
    run_id: str,
    out: Path,
) -> AuditInvocation:
    paths = resolved.project_paths
    settings = resolved.settings
    correction = settings.correction
    planner = settings.requirement_planner
    vision = settings.require_vision()
    if (
        correction is None
        or planner is None
        or planner.audit_provider_id != "local"
        or planner.audit_protocol != "observation_first_v1"
        or vision.deployment_mode != "managed_local"
        or vision.runtime != "llama_cpp"
    ):
        raise ValueError("requires a managed local llama.cpp observation-first audit profile")
    planning = paths.resolve(planning_path, approved_directories={"runs"}, require_exists=True)
    request_path = paths.resolve(request_path, approved_directories={"runs"}, require_exists=True)
    if planning.parent != request_path.parent:
        raise ValueError("records must belong to the same durable job")
    outcome = _record(paths, planning, "planning_evidence", correction.service.max_metadata_bytes)
    request = _record(paths, request_path, "request", correction.service.max_metadata_bytes)
    stored = (
        CorrectionRequestV06.model_validate(request)
        if request.get("schema_version") == "0.6"
        else CorrectionRequest.model_validate(request)
    )
    request_for_audit = planning_request(stored)
    ledger = RequirementLedger.model_validate(outcome.get("ledger"))
    if (
        outcome.get("request_id") != request_for_audit.request_id
        or planning.parent.name != request_for_audit.request_id
        or outcome.get("ledger_sha256") != ledger.sha256
        or request_for_audit.explicit_reference_ids
    ):
        raise ValueError("planning evidence does not bind this reference-free job")
    source = paths.resolve(source_path, approved_directories={"runs"}, require_exists=True)
    with source.open("rb") as stream:
        data = stream.read(correction.service.max_image_bytes + 1)
    if len(data) > correction.service.max_image_bytes:
        raise ValueError("source exceeds configured limit")
    size = request_for_audit.source_size
    header = read_encoded_image_header(data, max_image_pixels=correction.service.max_image_pixels)
    if hashlib.sha256(data).hexdigest() != request_for_audit.source_sha256 or (
        header.width,
        header.height,
    ) != (size.width, size.height):
        raise ValueError("source does not match the stored request")
    audit_request = CorrectionRequest.model_validate(
        {
            **request_for_audit.model_dump(mode="python"),
            "request_id": run_id,
            "output_dir": out.relative_to(paths.root).as_posix(),
        }
    )
    return AuditInvocation(
        request=audit_request,
        source_image=LocalImageAttachment(
            ImageManifestEntry(
                label="SOURCE",
                image_id=audit_request.source_image_id,
                sha256=audit_request.source_sha256,
                width=size.width,
                height=size.height,
            ),
            source,
        ),
        change_kind_ceiling=settings.policy.change_kind_ceiling,
        trusted_requirement_ledger=ledger,
    )


def measure(
    invocation: AuditInvocation,
    audit: Callable[[AuditInvocation], AuditExecution],
    *,
    identity: ConfiguredAuditIdentity,
) -> dict[str, Any]:
    started = time.monotonic()
    document: dict[str, Any] = {
        "case_id": invocation.request.upstream_metadata.get(
            "case_id", invocation.request.request_id
        ),
        "actions": [],
        "configured_audit_identity": {
            "provider_id": identity.provider_id,
            "model_id": identity.model_id,
        },
        "source_sha256": invocation.request.source_sha256,
        "ledger_sha256": (
            invocation.trusted_requirement_ledger.sha256
            if invocation.trusted_requirement_ledger is not None
            else None
        ),
    }
    try:
        execution = audit(invocation)
    except AuditExecutionError as error:
        document.update(
            recommendation="review",
            review_codes=[code for code in (error.code, error.detail) if code is not None],
            calls=None,
            retained_replies=len(error.artifacts),
        )
    else:
        retained = len(execution.raw_response_artifacts)
        proposals = getattr(execution, "proposals", None)
        entities = {item.id: item.description for item in execution.plan.entities}
        actions = (
            [
                {
                    "action": edit.operation.value,
                    "target": [entities[item] for item in edit.target_entity_ids],
                }
                for edit in execution.plan.edits
            ]
            if proposals is None
            else [
                {
                    "row": index,
                    "scope": item.scope,
                    "action": item.operation.value if item.operation is not None else item.scope,
                    "target": item.target,
                }
                for index, item in proposals.items()
            ]
        )
        document.update(
            recommendation=execution.plan.recommendation.value,
            review_codes=list(execution.review_reason_codes),
            calls=retained,
            retained_replies=retained,
            actions=actions,
        )
    document["seconds"] = time.monotonic() - started
    return document


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--project-root", type=Path, required=True)
    parser.add_argument("--config", type=Path, required=True)
    parser.add_argument("--planning-artifact", type=Path, required=True)
    parser.add_argument("--request-artifact", type=Path, required=True)
    parser.add_argument("--source-image", type=Path, required=True)
    parser.add_argument("--output-dir", type=Path, required=True)
    parser.add_argument("--run-id", required=True)
    parser.add_argument("--confirm-live", action="store_true")
    add_preflight_argument(parser)
    args = parser.parse_args(argv)
    if not args.confirm_live:
        parser.error("audit inference requires --confirm-live")
    try:
        paths = ProjectPaths(args.project_root)
        config = paths.resolve(args.config, approved_directories={"configs"}, require_exists=True)
        out = paths.resolve(args.output_dir, approved_directories={"runs"})
        if out.exists():
            raise ValueError("output directory already exists")
        profile = config.relative_to(paths.root).as_posix()
        resolved = load_runtime_settings(profile, paths.root)
        invocation = prepare(
            resolved,
            planning_path=args.planning_artifact,
            request_path=args.request_artifact,
            source_path=args.source_image,
            run_id=args.run_id,
            out=out,
        )
        refused = enforce_preflight(
            paths.root,
            args.preflight_profile,
            RunBinding(
                "wp10_vlm_live_requalification",
                (profile,),
                (out.relative_to(paths.root).as_posix(),),
                groups=("vlm_qwen_gguf",),
                gpu_ids=runtime_gpu_ids(paths.root, (profile,), ("vlm_qwen_gguf",)),
            ),
        )
        if refused is not None:
            return refused
        identity = configured_audit_identity(resolved)
        out.mkdir(parents=True, exist_ok=False)
        with requirement_audit_runtime_from_settings(resolved) as runtime:
            result = measure(invocation, runtime.auditor.audit, identity=identity)
        with (out / "audit-result.json").open("x", encoding="utf-8") as stream:
            json.dump(result, stream, ensure_ascii=False, allow_nan=False)
        print(json.dumps(result, ensure_ascii=True, allow_nan=False))
    except (OSError, ValueError):
        parser.exit(2, "recorded audit setup refused\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
