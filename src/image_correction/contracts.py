"""Validated wire contracts owned by the correction application."""

from __future__ import annotations

import hashlib
import re
from collections.abc import Mapping
from pathlib import PurePosixPath
from typing import Annotated, Final, Literal, Self

from pydantic import (
    AfterValidator,
    BaseModel,
    ConfigDict,
    Field,
    JsonValue,
    PlainSerializer,
    StrictBool,
    StrictInt,
    StringConstraints,
    field_validator,
    model_validator,
)

from image_correction.call_limits import remaining
from image_correction.change_kinds import (
    ChangeKind,
    ChangeScope,
    GrantList,
    flags_from_pairs,
    grant_pairs,
    legacy_pairs,
    validate_grants,
)
from image_correction.immutables import deep_freeze, deep_thaw

WIRE_SCHEMA_VERSION: Literal["0.5"] = "0.5"
WIRE_SCHEMA_VERSION_V06: Literal["0.6"] = "0.6"
# Protocol-bound: the longest planner attempt sequence the ledger evidence can carry (local
# normal and retry, one Claude escalation and its one repair). A service with escalation
# allows no other fallback, so no sequence is longer. ``requirement_planner.max_attempts``
# may lower it, never raise it.
PLANNER_ATTEMPT_PROTOCOL_LIMIT = 4
LEGACY_PLACEMENT_PROPOSAL_MAX_BYTES = 1_048_576
PlannerWireRevision = Literal["v15", "v16"]
# Protocol-bound choice names for automatic counted-removal candidate tie handling.
COUNT_REMOVAL_TIE_BREAK_POLICIES: Final = ("refuse_ambiguous", "select_eligible")
CountRemovalTieBreakPolicy = Literal["refuse_ambiguous", "select_eligible"]
# Capability-bound (decision 322): the cloud planner fallback and each cloud editor route
# execute one ledger-reserved logical call per job or candidate and have no multi-call loop,
# so a configured count above this is refused by name instead of being accepted without
# being consumed. Raise it only together with a route that really reserves and sends N calls.
CLOUD_LOGICAL_CALLS_SUPPORTED = 1
# Capability-bound (protocol-bound in the le= inventory): the calls the code issues, used by the
# call site and by the schema bound of the profile field that declares the budget, so the two
# cannot drift. The prompt enhancer makes one rewrite call and at most one ledger-extraction
# call and has no repair loop.
ENHANCER_REWRITE_CALLS = 1
ENHANCER_LEDGER_CALLS = 1


class CloudLogicalCallCapabilityError(ValueError):
    """A configured cloud logical-call count exceeds what the route can really consume."""


def require_supported_cloud_logical_calls(role: str, count: object) -> None:
    if type(count) is not int or count < 1:
        raise ValueError(f"{role} logical-call count must be a positive integer")
    if count > CLOUD_LOGICAL_CALLS_SUPPORTED:
        raise CloudLogicalCallCapabilityError(
            f"{role} logical-call count {count} is not supported: the route executes at most "
            f"{CLOUD_LOGICAL_CALLS_SUPPORTED} reserved logical call per job or candidate"
        )


def closed_error_class(error: BaseException) -> str:
    """The closed class label of an exception, from its type alone, never its message.

    The label is one of ``timeout``, ``value_error``, ``type_error``, ``lookup_error``,
    ``os_error``, ``runtime_error`` or ``other``, so no URL, credential, path or input text can
    reach a reason code or a log line through it. ``TimeoutError`` is tested first because it is
    an ``OSError``.
    """

    if isinstance(error, TimeoutError):
        return "timeout"
    if isinstance(error, ValueError):
        return "value_error"
    if isinstance(error, TypeError):
        return "type_error"
    if isinstance(error, LookupError):
        return "lookup_error"
    if isinstance(error, OSError):
        return "os_error"
    if isinstance(error, RuntimeError):
        return "runtime_error"
    return "other"


_SAFE_RUN_SEGMENT = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]*$")
_WINDOWS_RESERVED_NAMES = {
    "CON",
    "PRN",
    "AUX",
    "NUL",
    *(f"COM{index}" for index in range(1, 10)),
    *(f"LPT{index}" for index in range(1, 10)),
}

RegistryId = Annotated[
    str,
    StringConstraints(
        min_length=1,
        max_length=128,
        pattern=r"^[A-Za-z0-9][A-Za-z0-9._:-]*$",
    ),
]
Sha256Digest = Annotated[
    str,
    StringConstraints(min_length=64, max_length=64, pattern=r"^[0-9a-f]{64}$"),
]
FrozenJsonMapping = Annotated[
    Mapping[str, JsonValue],
    AfterValidator(deep_freeze),
    PlainSerializer(deep_thaw, return_type=dict[str, JsonValue]),
]


class ContractModel(BaseModel):
    """Base contract that rejects undocumented wire fields."""

    model_config = ConfigDict(
        extra="forbid",
        frozen=True,
        hide_input_in_errors=True,
    )


# Closed reason code of a consumer reached with a policy whose VLM-call limit admission never
# resolved (decision 457: unresolved is not unlimited).
EXTRA_VLM_CALLS_UNRESOLVED: Final = "extra_vlm_calls_unresolved"


class ExtraVlmCallsUnresolvedError(ValueError):
    """The request policy's optional-VLM-call limit was not resolved at admission."""


def explicit_restore_choice(value: object) -> object:
    """Refuse a null ``keep_unchanged`` on both request entries: no choice leaves the field out."""

    if value is None:
        raise ValueError("keep_unchanged must be a boolean when supplied")
    return value


class ImageSize(ContractModel):
    """Canonical, EXIF-normalized image dimensions in pixels."""

    width: StrictInt = Field(gt=0)
    height: StrictInt = Field(gt=0)


class CorrectionPolicy(ContractModel):
    """Trusted user/application permissions for one correction request."""

    allow_cloud: StrictBool = False
    allow_pose_change: StrictBool = False
    allow_layout_change: StrictBool = False
    allow_global_edit: StrictBool = False
    placement_approval: Literal["review_required", "approved_scope"] = "review_required"
    # Legacy wire form. CorrectionRuntime resolves omitted requests from the selected profile.
    preservation_mode: Literal["semantic", "pixel_exact"] = "semantic"
    keep_unchanged: StrictBool | None = Field(default=None, exclude_if=lambda value: value is None)
    require_same_size: StrictBool = True
    # Safety-bound (section 10, pixel integrity): a request asking for either is refused by
    # refuse_pixel_integrity_bypass, never silently ignored.
    reference_asset_paste: StrictBool = False
    generated_region_reinsert: StrictBool = False
    # Same-editor edit rounds this request allows (decision 282c); None means the
    # deployment maximum ``execution.max_edit_rounds``, a larger value is refused.
    max_edit_rounds: StrictInt | None = Field(default=None, ge=1)
    # R3-POLICY-CHOICES (decision 321(3)): asks for the verified part of a job that cannot
    # meet every requirement, labelled partial. It never turns a result into a pass and is
    # refused unless the deployment permits it (``policy.allow_partial_result``).
    allow_partial_result: StrictBool = False
    # None follows the selected route's declared reference capability (audit D7).
    max_reference_images: StrictInt | None = Field(default=None, ge=0)
    # Optional VLM calls (query/resolve/placement/schema repair) this request allows (decision
    # 457). None follows the deployment cap ``execution.max_extra_vlm_calls``; admission
    # resolves it to that cap: an integer, or, for an explicit ``None`` cap, the separate
    # ``extra_vlm_calls_unlimited`` flag (calls are still counted). A request value above a
    # finite cap is refused.
    max_extra_vlm_calls: StrictInt | None = Field(default=None, ge=0)
    # Set by admission from an explicit ``None`` deployment cap, or by a request that asks for
    # unlimited (generation correction, explicit ``null``); a finite deployment cap refuses the
    # latter. An unresolved policy
    # (``max_extra_vlm_calls`` None, flag false) is never treated as unlimited: every consumer
    # refuses it with ``EXTRA_VLM_CALLS_UNRESOLVED``. Omitted from the wire form when false.
    extra_vlm_calls_unlimited: StrictBool = Field(default=False, exclude_if=lambda value: not value)
    # R-259: the (kind, scope) pairs this request asks to be permitted, capped by the
    # deployment ``policy.change_kind_ceiling``. Empty (a wire 0.5 client) means the kinds the
    # three flags above permit (``effective_change_kinds``). Omitted from the wire form while
    # empty so stored policy digests keep their bytes. A non-empty list must agree with the flags.
    change_kinds: GrantList = Field(default=(), exclude_if=lambda value: not value)
    # Decision 943 (route ``prompt_only``): the generate-then-correct adapter sets this so an
    # attested-violated ordinary prompt negative may be removed by one mask-free whole-image
    # instruction edit. It widens nothing alone: the plan gate still needs the attested row, a
    # ceiling listing ``object_remove`` and this request's own grants. Omitted from the wire form
    # while false so stored policy digests keep their bytes.
    attested_global_removal: StrictBool = Field(default=False, exclude_if=lambda value: not value)

    @field_validator("keep_unchanged", mode="before")
    @classmethod
    def require_explicit_restore_boolean(cls, value: object) -> object:
        return explicit_restore_choice(value)

    @model_validator(mode="after")
    def validate_attested_global_removal(self) -> Self:
        if self.attested_global_removal and (
            not self.allow_global_edit
            or (ChangeKind.OBJECT_REMOVE, ChangeScope.TARGET) not in self.effective_change_kinds()
        ):
            raise ValueError(
                "attested_global_removal needs allow_global_edit and an object_remove grant"
            )
        return self

    @model_validator(mode="after")
    def validate_change_kinds(self) -> Self:
        if not self.change_kinds:
            return self
        validate_grants(self.change_kinds)
        pose, layout, whole = flags_from_pairs(grant_pairs(self.change_kinds))
        if (
            pose != self.allow_pose_change
            or layout != self.allow_layout_change
            or whole != self.allow_global_edit
        ):
            raise ValueError(
                "change_kinds disagrees with allow_pose_change, allow_layout_change "
                "or allow_global_edit"
            )
        return self

    def effective_change_kinds(self) -> frozenset[tuple[ChangeKind, ChangeScope]]:
        """The (kind, scope) pairs requested: the explicit list, else what the flags permit."""

        if self.change_kinds:
            return grant_pairs(self.change_kinds)
        return legacy_pairs(
            pose=self.allow_pose_change,
            layout=self.allow_layout_change,
            global_edit=self.allow_global_edit,
        )

    @model_validator(mode="after")
    def refuse_pixel_integrity_bypass(self) -> Self:
        if self.reference_asset_paste or self.generated_region_reinsert:
            raise ValueError("reference pasting and generated-region reinsertion are never allowed")
        return self

    @model_validator(mode="after")
    def refuse_unlimited_with_a_count(self) -> Self:
        if self.extra_vlm_calls_unlimited and self.max_extra_vlm_calls is not None:
            raise ValueError("extra_vlm_calls_unlimited excludes max_extra_vlm_calls")
        return self

    def extra_vlm_calls_limit(self) -> int | None:
        """The admitted optional-VLM-call limit: a count, or ``None`` for an explicit unlimited.

        Raises ``ExtraVlmCallsUnresolvedError`` for a policy admission has not resolved, so an
        unresolved value can never pass as unlimited (decision 457).
        """

        if self.extra_vlm_calls_unlimited:
            return None
        if self.max_extra_vlm_calls is None:
            raise ExtraVlmCallsUnresolvedError(EXTRA_VLM_CALLS_UNRESOLVED)
        return self.max_extra_vlm_calls

    def extra_vlm_calls_left(self, spent: int = 0) -> int | None:
        """Optional VLM calls left after ``spent``; ``None`` when the admitted limit is unlimited.

        The calls are still counted: ``spent`` always grows. Refuses an unresolved policy.
        """

        return remaining(spent, self.extra_vlm_calls_limit())

    def cap_extra_vlm_calls(self, configured: int, spent: int = 0) -> int:
        """A configured per-stage count, narrowed (never raised) by the calls left."""

        left = self.extra_vlm_calls_left(spent)
        return configured if left is None else min(configured, left)

    def reference_budget(self, route_max_reference_images: int) -> int:
        """References an edit may send: the route capability, narrowed by the request."""

        if self.max_reference_images is None:
            return route_max_reference_images
        return min(route_max_reference_images, self.max_reference_images)


class GeneratedImageRegistryMetadata(ContractModel):
    """Registry-owned identity for the generated image used by a request."""

    source_image_id: RegistryId
    source_sha256: Sha256Digest
    source_size: ImageSize
    upstream_metadata: FrozenJsonMapping

    @field_validator("upstream_metadata")
    @classmethod
    def require_registry_metadata(cls, value: Mapping[str, JsonValue]) -> Mapping[str, JsonValue]:
        if not value:
            raise ValueError("upstream_metadata must contain registry metadata")
        return value


class PromptEvidenceIdentity(ContractModel):
    """Redacted identity of one safely parsed prompt envelope."""

    prompt_id: RegistryId
    role: Literal["original", "enhanced"]
    sha256: Sha256Digest
    content_type: str = Field(min_length=1, max_length=256)
    declared_format: Literal["natural_language", "tags", "json", "xml", "opaque"]
    detected_format: Literal["natural_language", "tags", "json", "xml", "opaque"]
    parse_status: Literal["parsed", "opaque", "needs_review"]
    parser_name: str = Field(min_length=1, max_length=256)
    parser_revision: str = Field(min_length=1, max_length=128)
    source_locator_count: StrictInt = Field(ge=0)
    diagnostic_codes: tuple[RegistryId, ...] = ()

    @field_validator("diagnostic_codes")
    @classmethod
    def reject_duplicate_diagnostics(cls, value: tuple[str, ...]) -> tuple[str, ...]:
        if len(value) != len(set(value)):
            raise ValueError("prompt diagnostic codes must be unique")
        return value


class PromptEvidenceEnvelopeIdentity(ContractModel):
    """Prompt evidence bound to a wire request without repeating private prompt text."""

    original: PromptEvidenceIdentity
    enhanced: PromptEvidenceIdentity | None = None

    @model_validator(mode="after")
    def validate_roles(self) -> PromptEvidenceEnvelopeIdentity:
        if self.original.role != "original":
            raise ValueError("original prompt evidence must use the original role")
        if self.enhanced is not None and self.enhanced.role != "enhanced":
            raise ValueError("enhanced prompt evidence must use the enhanced role")
        return self


class ReferenceBundleIdentity(ContractModel):
    """Immutable knowledge snapshot identity consumed by schema 0.6 clients."""

    bundle_id: RegistryId
    snapshot_id: RegistryId
    sha256: Sha256Digest
    knowledge_contract: Literal["knowledge-v1"] = "knowledge-v1"
    frozen: Literal[True] = True


class _CorrectionRequestBase(ContractModel):
    """Fields and invariants shared by correction wire-schema versions.

    Prompt strings are validated without trimming or normalization. The source
    image is addressed only by application-controlled registry metadata; this
    contract does not accept an image path or URL from model output.
    """

    request_id: RegistryId
    # No source ceiling (decision 731): the prompt budget is the profile's
    # ``correction.service.max_prompt_characters``, enforced where the runtime admits a request.
    original_prompt: str = Field(min_length=1, repr=False)
    enhanced_prompt: str | None = Field(
        default=None,
        min_length=1,
        repr=False,
    )
    source_image_id: RegistryId
    source_sha256: Sha256Digest
    source_size: ImageSize
    user_selections: FrozenJsonMapping = Field(repr=False)
    explicit_reference_ids: tuple[RegistryId, ...]
    policy: CorrectionPolicy
    provider_profile_id: RegistryId
    output_dir: str = Field(min_length=1, max_length=4_096)
    upstream_metadata: FrozenJsonMapping = Field(repr=False)
    # Decisions 561 and 1038. Images Edit and typed input-canvas edits carry edit intent.
    # Ordinary generation followed by correction omits this marker and keeps its request digest.
    edit_job: Literal["edit-v1"] | None = Field(
        default=None, exclude_if=lambda value: value is None
    )

    @field_validator("original_prompt", "enhanced_prompt")
    @classmethod
    def reject_blank_prompts(cls, value: str | None) -> str | None:
        if value is not None and not value.strip():
            raise ValueError("prompt must contain at least one non-whitespace character")
        return value

    @field_validator("explicit_reference_ids")
    @classmethod
    def reject_duplicate_reference_ids(cls, value: tuple[str, ...]) -> tuple[str, ...]:
        if len(value) != len(set(value)):
            raise ValueError("explicit_reference_ids must be unique")
        return value

    @field_validator("upstream_metadata")
    @classmethod
    def require_upstream_metadata(cls, value: Mapping[str, JsonValue]) -> Mapping[str, JsonValue]:
        if not value:
            raise ValueError("upstream_metadata must contain generated-image registry data")
        return value

    @model_validator(mode="after")
    def enforce_reference_budget(self) -> Self:
        budget = self.policy.max_reference_images
        # An unset budget is enforced against the route capability before any edit.
        if budget is not None and len(self.explicit_reference_ids) > budget:
            raise ValueError("explicit references exceed policy.max_reference_images")
        return self

    @field_validator("output_dir")
    @classmethod
    def require_project_run_directory(cls, value: str) -> str:
        normalized = value.replace("\\", "/")
        path = PurePosixPath(normalized)
        if path.is_absolute() or ".." in path.parts:
            raise ValueError("output_dir must remain below the project run directory")
        if len(path.parts) < 2 or path.parts[0] != "runs":
            raise ValueError("output_dir must name a run-specific directory below runs")
        for segment in path.parts[1:]:
            if not _SAFE_RUN_SEGMENT.fullmatch(segment):
                raise ValueError("output_dir contains an unsafe path segment")
            trimmed = segment.rstrip(". ")
            if trimmed != segment:
                raise ValueError("output_dir contains a platform-ambiguous path segment")
            if trimmed.split(".", 1)[0].upper() in _WINDOWS_RESERVED_NAMES:
                raise ValueError("output_dir contains a reserved path segment")
        return path.as_posix()

    @property
    def generated_image(self) -> GeneratedImageRegistryMetadata:
        """Return the mandatory generated-image registry metadata as a unit."""

        return GeneratedImageRegistryMetadata(
            source_image_id=self.source_image_id,
            source_sha256=self.source_sha256,
            source_size=self.source_size,
            upstream_metadata=self.upstream_metadata,
        )

    @property
    def edit_instruction(self) -> bool:
        """True when the request is typed as an edit job (``edit_job`` is set)."""

        return self.edit_job is not None

    @property
    def enhanced_prompt_is_authoritative(self) -> Literal[False]:
        """Make the wire contract's authority boundary explicit to callers."""

        return False


class CorrectionRequest(_CorrectionRequestBase):
    """Wire-schema 0.5 correction request with its original semantics unchanged."""

    schema_version: Literal["0.5"] = WIRE_SCHEMA_VERSION


class CorrectionRequestV06(_CorrectionRequestBase):
    """Additive wire-schema 0.6 request with frozen knowledge evidence identities."""

    schema_version: Literal["0.6"] = WIRE_SCHEMA_VERSION_V06
    prompt_evidence: PromptEvidenceEnvelopeIdentity
    reference_bundle: ReferenceBundleIdentity | None = None

    @model_validator(mode="after")
    def bind_prompt_evidence(self) -> Self:
        original_digest = hashlib.sha256(self.original_prompt.encode("utf-8")).hexdigest()
        if self.prompt_evidence.original.sha256 != original_digest:
            raise ValueError("original prompt evidence hash does not match original_prompt")
        if self.enhanced_prompt is None:
            if self.prompt_evidence.enhanced is not None:
                raise ValueError("enhanced prompt evidence requires enhanced_prompt")
            return self
        enhanced = self.prompt_evidence.enhanced
        if enhanced is None:
            raise ValueError("enhanced_prompt requires enhanced prompt evidence")
        enhanced_digest = hashlib.sha256(self.enhanced_prompt.encode("utf-8")).hexdigest()
        if enhanced.sha256 != enhanced_digest:
            raise ValueError("enhanced prompt evidence hash does not match enhanced_prompt")
        return self
