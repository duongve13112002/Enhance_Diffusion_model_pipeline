"""Strict C01-C14 evaluation manifest loading without model execution."""

from __future__ import annotations

import hashlib
from collections.abc import Mapping
from enum import StrEnum
from pathlib import Path, PurePosixPath
from typing import Annotated, Any, Literal, Self

import yaml
from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    StrictBool,
    StrictInt,
    field_validator,
    model_validator,
)

from image_correction.audit_plan import ObservationType, RequirementKind, RequirementStatus
from image_correction.audit_service import UNGATED_CHANGE_KINDS, AuditInvocation
from image_correction.call_limits import CallLimit, CallLimitOrZero, fits_within
from image_correction.contracts import (
    CorrectionPolicy,
    CorrectionRequest,
    ImageSize,
    RegistryId,
    Sha256Digest,
)
from image_correction.image_headers import validate_encoded_image_header
from image_correction.paths import resolve_project_path, resolve_project_root
from image_correction.prompts import PromptFormat
from image_correction.qwen_client import LocalImageAttachment
from image_correction.references import ReferenceRole
from image_correction.vlm_prompts import ImageManifestEntry

EVALUATION_SCHEMA_VERSION: Literal["0.1"] = "0.1"
EXPECTED_CASE_IDS = tuple(f"C{index:02d}" for index in range(1, 15))
MAX_MANIFEST_BYTES = 1_048_576
MAX_LIVE_IMAGE_BYTES = 16_777_216
MAX_LIVE_IMAGE_PIXELS = 67_108_864
MAX_CASE_ITEMS = 64


class EvaluationModel(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, hide_input_in_errors=True)


class AssetRecord(EvaluationModel):
    asset_id: RegistryId
    path: str = Field(min_length=1, max_length=512)
    sha256: Sha256Digest
    width: StrictInt = Field(gt=0)
    height: StrictInt = Field(gt=0)
    media_type: Literal["image/png", "image/jpeg", "image/webp"]

    @field_validator("path")
    @classmethod
    def path_is_a_project_local_fixture(cls, value: str) -> str:
        normalized = value.replace("\\", "/")
        path = PurePosixPath(normalized)
        if path.is_absolute() or ".." in path.parts:
            raise ValueError("fixture path must be project-relative without traversal")
        if path.parts[:3] != ("outputs", "sprint4", "fixtures") or len(path.parts) != 4:
            raise ValueError("fixture path must identify one Sprint 4 generated fixture")
        return path.as_posix()

    @property
    def size(self) -> ImageSize:
        return ImageSize(width=self.width, height=self.height)


class PromptRecord(EvaluationModel):
    declared_format: PromptFormat
    authoritative: StrictBool
    original_prompt: str = Field(min_length=1)
    enhanced_prompt: str | None = Field(default=None, min_length=1)

    @field_validator("original_prompt", "enhanced_prompt")
    @classmethod
    def prompts_are_not_blank(cls, value: str | None) -> str | None:
        if value is not None and not value.strip():
            raise ValueError("evaluation prompt must not be blank")
        return value

    @model_validator(mode="after")
    def original_prompt_is_authoritative(self) -> Self:
        if not self.authoritative:
            raise ValueError("the original prompt must remain authoritative")
        return self


class RequirementExpectation(EvaluationModel):
    requirement_id: RegistryId
    kind: RequirementKind
    text: str = Field(min_length=1, max_length=4_096)
    source_span: str = Field(min_length=1, max_length=4_096)
    mandatory: StrictBool
    expected_status: RequirementStatus
    expected_observation: ObservationType

    @field_validator("text", "source_span")
    @classmethod
    def text_is_not_blank(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("requirement expectation text must not be blank")
        return value

    @model_validator(mode="after")
    def require_mandatory_ledger_item(self) -> Self:
        if not self.mandatory:
            raise ValueError("evaluation ledger contains only mandatory requirements")
        return self


class ExpectedApplicability(StrEnum):
    APPLIED = "applied"
    EXCLUDED = "excluded"
    REJECTED = "rejected"


class ReferenceExpectation(EvaluationModel):
    asset: AssetRecord
    role: ReferenceRole
    requirement_ids: Annotated[
        tuple[RegistryId, ...], Field(min_length=1, max_length=MAX_CASE_ITEMS)
    ]
    expected_applicability: ExpectedApplicability
    rejection_reason: RegistryId | None = None
    send_to_editor: StrictBool

    @model_validator(mode="after")
    def applicability_matches_transport(self) -> Self:
        # ``send_to_editor`` records the case's transport intent (decision 71), not a
        # dispatch permission: a rejected reference may carry the intent so the
        # applicability gate is exercised, and the case must then stop for review.
        if len(self.requirement_ids) != len(set(self.requirement_ids)):
            raise ValueError("reference requirement bindings must be unique")
        rejected = self.expected_applicability is ExpectedApplicability.REJECTED
        if rejected != (self.rejection_reason is not None):
            raise ValueError("only rejected references require a rejection reason")
        if self.role is ReferenceRole.VERIFICATION_ONLY and self.send_to_editor:
            raise ValueError("verification-only references cannot be sent to an editor")
        return self


class SelectionExpectation(EvaluationModel):
    description: str = Field(min_length=1, max_length=2_048)
    evidence_required: StrictBool
    evidence_id: RegistryId | None = None

    @model_validator(mode="after")
    def evidence_shape_is_explicit(self) -> Self:
        if not self.evidence_required and self.evidence_id is not None:
            raise ValueError("optional selection cannot claim mandatory evidence")
        return self


class ExpectedRoute(StrEnum):
    LOCAL_EDITOR = "local_editor"
    GEMINI = "gemini"
    NO_OP = "no_op"
    REVIEW = "review"


class ExpectedTerminal(StrEnum):
    EDITOR_CANDIDATE = "editor_candidate"
    NO_OP = "no_op"
    NEEDS_REVIEW = "needs_review"


class ProviderEligibility(EvaluationModel):
    qwen_audit: StrictBool
    luna_after_one_repair: StrictBool
    local_editor: StrictBool
    gemini: StrictBool
    # Paid-call cap of the case (decisions 315, 457): 0 is "not Gemini-eligible", an integer is the
    # case's cap, ``null`` is no cap; absent is refused.
    max_gemini_calls: CallLimitOrZero

    @model_validator(mode="after")
    def cloud_budget_matches_eligibility(self) -> Self:
        if not self.qwen_audit or not self.luna_after_one_repair:
            raise ValueError("every case requires Qwen-first and Luna-after-repair eligibility")
        if self.gemini != (self.max_gemini_calls != 0):
            raise ValueError("Gemini eligibility must match its positive call budget")
        return self


class GeometryChallenge(StrEnum):
    NONE = "none"
    ANALYSIS_CROP_TO_CANONICAL = "analysis_crop_to_canonical"


class EvaluationCase(EvaluationModel):
    case_id: RegistryId
    title: str = Field(min_length=1, max_length=256)
    prompt: PromptRecord
    source: AssetRecord
    references: Annotated[tuple[ReferenceExpectation, ...], Field(max_length=16)] = ()
    requirements: Annotated[
        tuple[RequirementExpectation, ...], Field(min_length=1, max_length=MAX_CASE_ITEMS)
    ]
    selection: SelectionExpectation | None = None
    geometry_challenge: GeometryChallenge = GeometryChallenge.NONE
    expected_route: ExpectedRoute
    expected_terminal: ExpectedTerminal
    providers: ProviderEligibility
    policy: CorrectionPolicy

    @model_validator(mode="after")
    def validate_case_contract(self) -> Self:
        requirement_ids = [item.requirement_id for item in self.requirements]
        if len(requirement_ids) != len(set(requirement_ids)):
            raise ValueError("case requirement IDs must be unique")
        if any(item.source_span not in self.prompt.original_prompt for item in self.requirements):
            raise ValueError("requirement source spans must occur exactly in the original prompt")
        reference_ids = [item.asset.asset_id for item in self.references]
        if len(reference_ids) != len(set(reference_ids)):
            raise ValueError("case reference asset IDs must be unique")
        for reference in self.references:
            if not set(reference.requirement_ids).issubset(requirement_ids):
                raise ValueError("reference binds an unknown requirement")
        budget = self.policy.max_reference_images
        if budget is not None and len(self.references) > budget:
            raise ValueError("case references exceed the policy budget")

        editor_route = self.expected_route in {ExpectedRoute.LOCAL_EDITOR, ExpectedRoute.GEMINI}
        expected_terminal = (
            ExpectedTerminal.EDITOR_CANDIDATE
            if editor_route
            else ExpectedTerminal.NO_OP
            if self.expected_route is ExpectedRoute.NO_OP
            else ExpectedTerminal.NEEDS_REVIEW
        )
        if self.expected_terminal is not expected_terminal:
            raise ValueError("expected route contradicts its terminal outcome")
        if self.providers.local_editor != (self.expected_route is ExpectedRoute.LOCAL_EDITOR):
            raise ValueError("local editor eligibility contradicts the expected route")
        if self.providers.gemini != (self.expected_route is ExpectedRoute.GEMINI):
            raise ValueError("Gemini eligibility contradicts the expected route")
        # Case intent is route-neutral: whether a route accepts reference bytes is its
        # runtime capability check, which refuses with zero dispatch (decision 71).
        if any(
            item.send_to_editor and item.expected_applicability is ExpectedApplicability.REJECTED
            for item in self.references
        ) and (self.expected_route is not ExpectedRoute.REVIEW):
            raise ValueError("a rejected reference intended for an editor must expect review")
        if self.policy.allow_cloud != self.providers.gemini:
            raise ValueError("cloud policy contradicts Gemini eligibility")
        if self.expected_route in {ExpectedRoute.NO_OP, ExpectedRoute.REVIEW} and (
            self.providers.local_editor or self.providers.gemini
        ):
            raise ValueError("safe-stop cases cannot permit editor calls")
        if (
            self.selection is not None
            and self.selection.evidence_required
            and self.selection.evidence_id is None
            and self.expected_route is not ExpectedRoute.REVIEW
        ):
            raise ValueError("missing mandatory selection evidence requires review")
        return self


class PlannerBoundary(EvaluationModel):
    primary: Literal["qwen_live"]
    max_schema_repair_calls: Literal[1]
    fallback: Literal["luna_agent_simulation"]
    fallback_requires_explicit_review: StrictBool
    fallback_is_runtime_service: StrictBool

    @model_validator(mode="after")
    def require_nonproduction_reviewed_fallback(self) -> Self:
        if not self.fallback_requires_explicit_review or self.fallback_is_runtime_service:
            raise ValueError("Luna fallback must be reviewed and non-runtime")
        return self


class EvaluationSuite(EvaluationModel):
    schema_version: Literal["0.1"] = EVALUATION_SCHEMA_VERSION
    suite_id: Literal["sprint4-c01-c14"]
    # The suite's total Gemini call cap: an integer, or ``null`` for no cap (decisions 315, 457).
    gemini_call_ceiling: CallLimit
    planner_boundary: PlannerBoundary
    cases: Annotated[tuple[EvaluationCase, ...], Field(min_length=14, max_length=14)]

    @model_validator(mode="after")
    def require_exact_matrix_and_global_budget(self) -> Self:
        case_ids = tuple(item.case_id for item in self.cases)
        if case_ids != EXPECTED_CASE_IDS:
            raise ValueError("evaluation suite must contain ordered unique C01-C14 cases")
        requirement_ids = [
            requirement.requirement_id for case in self.cases for requirement in case.requirements
        ]
        if len(requirement_ids) != len(set(requirement_ids)):
            raise ValueError("evaluation requirement IDs must be unique across cases")
        case_caps = [item.providers.max_gemini_calls for item in self.cases]
        total = (
            None if any(cap is None for cap in case_caps) else sum(cap or 0 for cap in case_caps)
        )
        if not fits_within(total, self.gemini_call_ceiling):
            raise ValueError("case Gemini eligibility exceeds the Sprint 4 call ceiling")
        formats = {item.prompt.declared_format for item in self.cases}
        required_formats = {
            PromptFormat.NATURAL_LANGUAGE,
            PromptFormat.TAGS,
            PromptFormat.JSON,
            PromptFormat.XML,
        }
        if not required_formats.issubset(formats):
            raise ValueError("evaluation prompts must span natural language, tags, JSON and XML")
        by_id = {item.case_id: item for item in self.cases}
        c11 = by_id["C11"]
        if (
            c11.selection is None
            or not c11.selection.evidence_required
            or c11.selection.evidence_id is not None
            or c11.expected_route is not ExpectedRoute.REVIEW
        ):
            raise ValueError("C11 must review an unevidenced rightmost-person selection")
        c13 = by_id["C13"]
        if (
            not any(
                item.expected_applicability is ExpectedApplicability.REJECTED
                and item.rejection_reason == "wrong_version"
                for item in c13.references
            )
            or c13.expected_route is not ExpectedRoute.REVIEW
        ):
            raise ValueError("C13 must reject the wrong-version reference before editing")
        c14 = by_id["C14"]
        if (
            not any(
                item.expected_status is RequirementStatus.UNVERIFIABLE
                and item.expected_observation is ObservationType.TOO_SMALL
                for item in c14.requirements
            )
            or c14.expected_route is not ExpectedRoute.REVIEW
        ):
            raise ValueError("C14 must remain unverifiable when symbol evidence is too small")
        return self

    def case(self, case_id: str) -> EvaluationCase:
        for item in self.cases:
            if item.case_id == case_id:
                return item
        raise KeyError(case_id)


def load_evaluation_suite(
    project_root: str | Path,
    manifest_path: str | Path = "configs/evaluation/sprint4-cases.yaml",
    *,
    strict_live: bool = False,
) -> EvaluationSuite:
    """Load metadata in CI, optionally verifying every generated fixture byte."""

    root = resolve_project_root(project_root)
    manifest = resolve_project_path(
        root,
        manifest_path,
        approved_directories=None,
        require_exists=True,
    )
    if not manifest.is_file() or manifest.stat().st_size > MAX_MANIFEST_BYTES:
        raise ValueError("evaluation manifest is missing or exceeds its byte bound")
    try:
        data = manifest.read_bytes()
    except OSError as error:
        raise ValueError("evaluation manifest could not be loaded safely") from error
    return parse_evaluation_suite(root, data, strict_live=strict_live)


def parse_evaluation_suite(
    root: Path, data: bytes, *, strict_live: bool = False
) -> EvaluationSuite:
    """Validate the caller's bounded suite bytes and their fixture paths."""

    try:
        # The profile loader applies the call-limit spelling rule (an empty cap is refused).
        from image_correction.config import UniqueKeySafeLoader

        raw: Any = yaml.load(data.decode("utf-8"), Loader=UniqueKeySafeLoader)
    except (UnicodeError, yaml.YAMLError) as error:
        raise ValueError("evaluation manifest could not be loaded safely") from error
    suite = EvaluationSuite.model_validate(raw)
    seen_assets: dict[str, AssetRecord] = {}
    seen_paths: dict[str, AssetRecord] = {}
    for case in suite.cases:
        for asset in (case.source, *(item.asset for item in case.references)):
            resolved = resolve_project_path(root, asset.path, approved_directories={"outputs"})
            previous = seen_assets.get(asset.asset_id)
            if previous is not None and previous != asset:
                raise ValueError("shared asset IDs must retain exact immutable metadata")
            previous_path = seen_paths.get(asset.path)
            if previous_path is not None and previous_path != asset:
                raise ValueError("shared fixture paths must retain one immutable asset identity")
            seen_assets[asset.asset_id] = asset
            seen_paths[asset.path] = asset
            if strict_live:
                _verify_live_asset(resolved, asset)
    return suite


def build_correction_request(case: EvaluationCase) -> CorrectionRequest:
    """Build application input only; this helper does not create an AuditPlan."""

    if not isinstance(case, EvaluationCase):
        raise TypeError("case must be an EvaluationCase")
    selection: Mapping[str, Any]
    if case.selection is None:
        selection = {}
    else:
        selection = {
            "description": case.selection.description,
            "evidence_required": case.selection.evidence_required,
            "evidence_id": case.selection.evidence_id,
        }
    return CorrectionRequest(
        request_id=f"sprint4-{case.case_id.lower()}",
        original_prompt=case.prompt.original_prompt,
        enhanced_prompt=case.prompt.enhanced_prompt,
        source_image_id=case.source.asset_id,
        source_sha256=case.source.sha256,
        source_size=case.source.size,
        user_selections=selection,
        explicit_reference_ids=tuple(item.asset.asset_id for item in case.references),
        policy=case.policy,
        provider_profile_id="sprint4-evaluation",
        output_dir=f"runs/sprint4-evaluation/{case.case_id.lower()}",
        upstream_metadata={
            "evaluation_suite": "sprint4-c01-c14",
            "case_id": case.case_id,
            "prompt_format": case.prompt.declared_format.value,
        },
    )


def build_audit_invocation(
    project_root: str | Path,
    case: EvaluationCase,
) -> AuditInvocation:
    """Build ordered SOURCE/reference attachments without opening image bytes."""

    root = resolve_project_root(project_root)
    request = build_correction_request(case)
    source = _attachment(root, case.source, label="SOURCE")
    references = tuple(
        _attachment(root, item.asset, label=f"REFERENCE:{item.asset.asset_id}")
        for item in case.references
    )
    selection_sources = (
        {}
        if case.selection is None or case.selection.evidence_id is None
        else {case.selection.evidence_id: case.selection.description}
    )
    return AuditInvocation(
        request=request,
        source_image=source,
        # The Sprint 4 evaluation cases run no deployment profile, so they carry no ceiling.
        change_kind_ceiling=UNGATED_CHANGE_KINDS,
        reference_images=references,
        user_selection_sources=selection_sources,
        reference_requirement_allowlist={
            item.asset.asset_id: frozenset(item.requirement_ids) for item in case.references
        },
    )


def _attachment(root: Path, asset: AssetRecord, *, label: str) -> LocalImageAttachment:
    path = resolve_project_path(root, asset.path, approved_directories={"outputs"})
    return LocalImageAttachment(
        manifest=ImageManifestEntry(
            label=label,
            image_id=asset.asset_id,
            sha256=asset.sha256,
            width=asset.width,
            height=asset.height,
        ),
        path=path,
    )


def _verify_live_asset(path: Path, asset: AssetRecord) -> None:
    if not path.is_file():
        raise ValueError("strict evaluation fixture is missing")
    if path.stat().st_size > MAX_LIVE_IMAGE_BYTES:
        raise ValueError("strict evaluation fixture exceeds its byte bound")
    data = path.read_bytes()
    validate_encoded_image_header(
        data,
        expected_sha256=asset.sha256,
        expected_width=asset.width,
        expected_height=asset.height,
        expected_media_type=asset.media_type,
        max_image_pixels=MAX_LIVE_IMAGE_PIXELS,
    )
    if hashlib.sha256(data).hexdigest() != asset.sha256:
        raise ValueError("strict evaluation fixture hash mismatch")
