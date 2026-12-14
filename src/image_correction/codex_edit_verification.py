"""Diagnostic-only intake of externally rendered, pre-registered Codex edits."""

from __future__ import annotations

import json
import time
from dataclasses import dataclass
from typing import TYPE_CHECKING, Final, Literal

from pydantic import Field, StrictInt, model_validator

from image_correction.claude_runtime import NamedEditStageClient
from image_correction.claude_settings import CLAUDE_PROVIDER_ID
from image_correction.claude_visual_transport import ClaudeVisualVerifierTransport
from image_correction.contracts import ImageSize
from image_correction.edit_source_approval import MAX_APPROVAL_BYTES, MAX_ENTRIES
from image_correction.editor_contracts import (
    ImageDescriptor,
    ImageMediaType,
    ImagePayload,
    ImageRole,
)
from image_correction.image_headers import read_encoded_image_header
from image_correction.named_edit_manifest import (
    ArtifactPin,
    CaseId,
    Digest,
    EditDocument,
    create_edit_bytes,
    create_edit_document,
    edit_document,
    edit_path,
    load_edit_manifest,
    read_edit_artifact,
    read_edit_pin,
    sha256,
)
from image_correction.named_edit_verification import (
    EditCandidateBinding,
    EditSourceBinding,
    admit_edit_source,
    bind_edit_candidate,
)
from image_correction.os_file_locks import lock_file
from image_correction.visual_verifier import (
    VerificationCountSource,
    VerificationPreservationInput,
    VerificationRequirementInput,
    VisualVerificationRequest,
    VisualVerifier,
    VisualVerifierError,
)

if TYPE_CHECKING:
    from image_correction.config import ResolvedRuntimeSettings

DIAGNOSTIC_LABEL: Final = "diagnostic arm, never R-261 evidence"


class FrozenEditPlan(EditDocument):
    schema_id: Literal["named-edit-frozen-plan-v1"] = Field(alias="schema")
    case_id: CaseId
    source_sha256: Digest
    prompt_sha256: Digest
    manifest_sha256: Digest
    plan_sha256: Digest
    planner_provider_id: str
    planner_model_id: str
    requirements: tuple[VerificationRequirementInput, ...] = Field(min_length=1)
    mandatory_ids: tuple[str, ...] = Field(min_length=1)
    preservation_goals: tuple[VerificationPreservationInput, ...]
    count_source_references: tuple[VerificationCountSource, ...]

    @model_validator(mode="after")
    def require_coverage(self) -> FrozenEditPlan:
        mandatory = {item.requirement_id for item in self.requirements if item.mandatory}
        if (
            mandatory != set(self.mandatory_ids)
            or len(self.mandatory_ids) != len(mandatory)
            or any(item.mandatory and not item.applicable for item in self.requirements)
        ):
            raise ValueError("frozen diagnostic plan lacks mandatory coverage")
        return self


class CodexEditReceipt(EditDocument):
    schema_id: Literal["codex-edit-receipt-v1"] = Field(alias="schema")
    case_id: CaseId
    arm: Literal["codex"]
    mode: Literal["edit"]
    status: Literal["ok"]
    source_sha256: Digest
    original_prompt: str = Field(min_length=1)
    candidate_sha256: Digest
    width: StrictInt = Field(gt=0)
    height: StrictInt = Field(gt=0)


class CodexIntakeRow(EditDocument):
    case_id: CaseId
    source_sha256: Digest
    prompt_sha256: Digest
    candidate: ArtifactPin
    receipt: ArtifactPin
    plan: ArtifactPin


class CodexIntakeIndex(EditDocument):
    schema_id: Literal["codex-edit-intake-v1"] = Field(alias="schema")
    manifest_sha256: Digest
    rows: tuple[CodexIntakeRow, ...] = Field(max_length=MAX_ENTRIES)

    @model_validator(mode="after")
    def require_unique(self) -> CodexIntakeIndex:
        cases = {row.case_id for row in self.rows}
        candidates = {row.candidate.sha256 for row in self.rows}
        paths = [
            pin.path.casefold()
            for row in self.rows
            for pin in (row.candidate, row.receipt, row.plan)
        ]
        if (
            len(cases) != len(self.rows)
            or len(candidates) != len(self.rows)
            or len(paths) != len(set(paths))
        ):
            raise ValueError("Codex intake has ambiguous ownership")
        return self


def freeze_flux_plan(
    resolved: ResolvedRuntimeSettings,
    source: EditSourceBinding,
    request: VisualVerificationRequest,
    *,
    plan_sha256: str,
) -> None:
    block = resolved.settings.named_edit_verification
    assert block is not None
    mandatory = tuple(row for row in request.requirements if row.mandatory)
    if request.references or not mandatory or any(not row.applicable for row in mandatory):
        # The paired diagnostic runner has authority to send only the approved source and
        # candidate. A plan that needs another image or cannot judge a required row is deferred.
        return
    plan = FrozenEditPlan.model_validate(
        {
            "schema": "named-edit-frozen-plan-v1",
            "case_id": source.job.case_id,
            "source_sha256": source.job.source_sha256,
            "prompt_sha256": source.job.prompt_sha256,
            "manifest_sha256": source.manifest_sha256,
            "plan_sha256": plan_sha256,
            "planner_provider_id": request.planner_provider_id,
            "planner_model_id": request.planner_model_id,
            "requirements": request.requirements,
            "mandatory_ids": tuple(row.requirement_id for row in mandatory),
            "preservation_goals": request.preservation_goals,
            "count_source_references": request.count_source_references,
        }
    )
    parent = f"{block.diagnostic_directory}/plans"
    directory = edit_path(resolved.project_paths, parent, {"runs"}, exists=False)
    directory.mkdir(parents=True, exist_ok=True)
    target = f"{parent}/{source.owner}.{source.job.case_id}.json"
    try:
        create_edit_document(resolved.project_paths, target, {"runs"}, plan)
    except FileExistsError:
        # A later candidate may reuse the first frozen plan if its semantic input is identical.
        prior = FrozenEditPlan.model_validate(
            edit_document(
                read_edit_artifact(resolved.project_paths, target, {"runs"}, MAX_APPROVAL_BYTES)
            )
        )
        if prior != plan:
            raise ValueError("frozen FLUX planning inputs changed") from None


@dataclass(frozen=True, slots=True)
class CodexVerificationInput:
    request: VisualVerificationRequest
    binding: EditCandidateBinding


def bind_codex_row(
    resolved: ResolvedRuntimeSettings, row: CodexIntakeRow, *, intake_sha256: str
) -> CodexVerificationInput:
    settings = resolved.settings
    block = settings.named_edit_verification
    correction = settings.correction
    if block is None or correction is None:
        raise ValueError("Codex diagnostic profile is missing")
    paths = resolved.project_paths
    _, approvals = load_edit_manifest(paths, block)
    if row.case_id not in approvals:
        raise ValueError("Codex intake has no approved source")
    approved, _ = approvals[row.case_id]
    receipt = CodexEditReceipt.model_validate(
        edit_document(read_edit_pin(paths, row.receipt, {"runs"}))
    )
    if (
        receipt.case_id != row.case_id
        or receipt.source_sha256 != row.source_sha256
        or receipt.candidate_sha256 != row.candidate.sha256
        or sha256(receipt.original_prompt.encode("utf-8")) != row.prompt_sha256
        or not row.plan.path.startswith(f"{block.diagnostic_directory}/plans/")
    ):
        raise ValueError("Codex receipt differs from the pinned intake")
    plan = FrozenEditPlan.model_validate(edit_document(read_edit_pin(paths, row.plan, {"runs"})))
    if (plan.case_id, plan.source_sha256, plan.prompt_sha256, plan.manifest_sha256) != (
        row.case_id,
        row.source_sha256,
        row.prompt_sha256,
        block.manifest.sha256,
    ):
        raise ValueError("Codex frozen plan belongs to a different case or registration")
    bounds = correction.service
    source_bytes = read_edit_artifact(
        paths, approved.source_image, {"data"}, bounds.max_image_bytes
    )
    source = admit_edit_source(
        resolved,
        arm="codex",
        owner=row.case_id,
        allow_cloud=True,
        source=source_bytes,
        original_prompt=receipt.original_prompt,
        case_id=row.case_id,
        source_path=approved.source_image,
    )
    if source.job.source_sha256 != row.source_sha256:
        raise ValueError("Codex intake source bytes differ")
    candidate_bytes = read_edit_pin(paths, row.candidate, {"runs"}, bounds.max_image_bytes)
    source_header = read_encoded_image_header(
        source_bytes, max_image_pixels=bounds.max_image_pixels
    )
    candidate_header = read_encoded_image_header(
        candidate_bytes, max_image_pixels=bounds.max_image_pixels
    )
    if candidate_header.media_type != ImageMediaType.PNG or (
        candidate_header.width,
        candidate_header.height,
    ) != (receipt.width, receipt.height):
        raise ValueError("Codex receipt geometry or media type differs")
    request = VisualVerificationRequest(
        request_id=f"codex-edit.{row.case_id}",
        original_prompt=receipt.original_prompt,
        allow_cloud=True,
        source=ImagePayload(
            data=source_bytes,
            descriptor=ImageDescriptor(
                image_id=f"{row.case_id}.source",
                role=ImageRole.SOURCE,
                sha256=row.source_sha256,
                media_type=ImageMediaType(source_header.media_type),
                size=ImageSize(width=source_header.width, height=source_header.height),
                byte_count=len(source_bytes),
            ),
        ),
        candidate=ImagePayload(
            data=candidate_bytes,
            descriptor=ImageDescriptor(
                image_id=f"{row.case_id}.candidate",
                role=ImageRole.CANDIDATE,
                sha256=row.candidate.sha256,
                media_type=ImageMediaType.PNG,
                size=ImageSize(width=receipt.width, height=receipt.height),
                byte_count=len(candidate_bytes),
            ),
        ),
        planner_provider_id=plan.planner_provider_id,
        planner_model_id=plan.planner_model_id,
        requirements=plan.requirements,
        preservation_goals=plan.preservation_goals,
        count_source_references=plan.count_source_references,
    )
    return CodexVerificationInput(
        request,
        EditCandidateBinding(
            source, row.candidate.sha256, row.plan.sha256, 0, intake_sha256, row.receipt.sha256
        ),
    )


def bind_codex_intake(
    resolved: ResolvedRuntimeSettings, pin: ArtifactPin, case_id: str
) -> CodexVerificationInput | None:
    block = resolved.settings.named_edit_verification
    if block is None:
        raise ValueError("Codex diagnostic profile is missing")
    if resolved.settings.verification.provider_id != CLAUDE_PROVIDER_ID:
        raise ValueError("Codex diagnostic verification requires the Claude verifier")
    index = CodexIntakeIndex.model_validate(
        edit_document(read_edit_pin(resolved.project_paths, pin, {"runs"}))
    )
    if index.manifest_sha256 != block.manifest.sha256:
        raise ValueError("Codex intake refers to a different registration")
    row = next((item for item in index.rows if item.case_id == case_id), None)
    return None if row is None else bind_codex_row(resolved, row, intake_sha256=pin.sha256)


async def _verify_codex_edit(
    resolved: ResolvedRuntimeSettings,
    pin: ArtifactPin,
    case_id: str,
    inputs: CodexVerificationInput | None,
) -> dict[str, object]:
    from image_correction.visual_composition import visual_verifier_settings_from_runtime

    block = resolved.settings.named_edit_verification
    if block is None:
        raise ValueError("Codex diagnostic profile is missing")
    if resolved.settings.verification.provider_id != CLAUDE_PROVIDER_ID:
        raise ValueError("Codex diagnostic verification requires the Claude verifier")
    base: dict[str, object] = {
        "schema": "codex-edit-diagnostic-v1",
        "label": DIAGNOSTIC_LABEL,
        "attests": False,
        "case_id": case_id,
        "manifest_sha256": block.manifest.sha256,
        "intake_sha256": pin.sha256,
        "preservation": "not_measured",
    }
    if inputs is None:
        return base | {"status": "deferred", "reason": "intake_row_missing"}
    binding = inputs.binding
    base.update(
        source_sha256=binding.source.job.source_sha256,
        original_prompt_sha256=binding.source.job.prompt_sha256,
        approval_sha256=binding.source.job.approval_sha256,
        candidate_sha256=binding.candidate_sha256,
        frozen_plan_sha256=binding.plan_sha256,
        receipt_sha256=binding.receipt_sha256,
        window=binding.source.window,
    )
    settings = visual_verifier_settings_from_runtime(resolved.settings)
    client = NamedEditStageClient(resolved, phase="verification")
    transport = ClaudeVisualVerifierTransport(
        client,
        allow_cloud=True,
        reserve_before_credentials=True,
    )
    started = time.monotonic()
    try:
        verifier = VisualVerifier(resolved.project_paths.root, settings, transport)
        with bind_edit_candidate(binding):
            report = await verifier.verify_live(
                inputs.request,
                deadline_monotonic=started + settings.timeout_seconds,
            )
    except VisualVerifierError as error:
        return base | {"status": "unverified", "reason": error.code}
    finally:
        transport.close()
    return base | {
        "status": "observed",
        "judge_provenance": report.provenance.model_dump(mode="json"),
        "observations": [
            {"requirement_id": row.requirement_id, "status": row.status.value}
            for row in report.payload.checks
        ],
        "visual_preservation_observations": [
            {"preservation_id": row.preservation_id, "status": row.status.value}
            for row in report.payload.preservation_checks
        ],
        "judge_response_sha256": None
        if client.receipt is None
        else client.receipt["response_sha256"],
        "transport_request_sha256": None
        if client.receipt is None
        else client.receipt["request_sha256"],
        "slot": None if client.receipt is None else client.receipt["named_edit"],
        "elapsed_seconds": time.monotonic() - started,
    }


def _codex_intake_refusal(case_id: str) -> dict[str, object]:
    return {
        "schema": "codex-edit-diagnostic-v1",
        "label": DIAGNOSTIC_LABEL,
        "attests": False,
        "case_id": case_id,
        "status": "unverified",
        "reason": "codex_edit_intake_refused",
    }


async def run_codex_diagnostic(
    resolved: ResolvedRuntimeSettings, pin: ArtifactPin, case_id: str
) -> dict[str, object]:
    from pydantic import TypeAdapter

    TypeAdapter(CaseId).validate_python(case_id)
    block = resolved.settings.named_edit_verification
    if block is None:
        raise ValueError("Codex diagnostic profile is missing")
    if resolved.settings.verification.provider_id != CLAUDE_PROVIDER_ID:
        raise ValueError("Codex diagnostic verification requires the Claude verifier")
    path = edit_path(
        resolved.project_paths,
        f"{block.diagnostic_directory}/{case_id}.json",
        {"runs"},
        exists=False,
    )
    if path.exists():
        raise FileExistsError(path)
    try:
        inputs = bind_codex_intake(resolved, pin, case_id)
    except (OSError, RuntimeError, ValueError):
        return _codex_intake_refusal(case_id)
    if inputs is None:
        return await _verify_codex_edit(resolved, pin, case_id, inputs)

    claim = edit_path(
        resolved.project_paths,
        f"{block.diagnostic_directory}/{case_id}.lock",
        {"runs"},
        exists=False,
    )
    path.parent.mkdir(parents=True, exist_ok=True)
    # Keep the lock name stable across attempts. Closing the handle releases the OS lock.
    with claim.open("ab") as handle:
        if not lock_file(handle.fileno()) or path.exists():
            raise FileExistsError(path)
        try:
            output = await _verify_codex_edit(resolved, pin, case_id, inputs)
        except (OSError, RuntimeError, ValueError):
            output = _codex_intake_refusal(case_id)
        encoded = json.dumps(output, sort_keys=True, indent=2, allow_nan=False) + "\n"
        create_edit_bytes(path, encoded.encode("utf-8"))
    return output
