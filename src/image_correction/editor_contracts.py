"""Provider-neutral contracts for one bounded image-edit operation."""

from __future__ import annotations

import hashlib
import unicodedata
from enum import StrEnum
from types import SimpleNamespace
from typing import Annotated, Any, Final, Literal, Self

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    InstanceOf,
    SerializerFunctionWrapHandler,
    StrictBool,
    StrictBytes,
    StrictFloat,
    StrictInt,
    field_validator,
    model_serializer,
    model_validator,
)

from image_correction.auto_reference_access import AutomaticReferenceImage
from image_correction.contracts import ImageSize, RegistryId, Sha256Digest
from image_correction.editor_source_media import SourceOrientationRecord
from image_correction.image_transfer import ImageTransferRecord
from image_correction.masking import MaskValidationError, validate_mask_png
from image_correction.prompt_contract import (
    PromptContract,
    family_for_backend,
    prompt_family,
)
from image_correction.qwen_condition_size import QwenGeometryObservation
from image_correction.references import ReferenceRole, StoreTransferProof

EDITOR_SCHEMA_VERSION: Literal["0.1"] = "0.1"
EDITOR_PROMPT_REVISION: Literal["V06"] = "V06"

# The source, reference and candidate byte bounds are profile values (``max_image_bytes``,
# ``max_reference_bytes``, ``max_candidate_bytes``); only the guide and mask bounds stay here.
MAX_GUIDE_IMAGE_BYTES = 32 * 1024 * 1024
MAX_MASK_IMAGE_BYTES = 32 * 1024 * 1024
MAX_BINDINGS = 512
# There is no source ceiling on the reference list: the count is the profile's
# ``reference_hard_limit`` / ``max_reference_images`` (decision 315, R3-T93 4E E3). A model-card
# input limit (``config.FLUX2_KLEIN_MAX_REFERENCE_IMAGES``, ``QWEN21_MAX_REFERENCE_IMAGES``) is
# artifact-bound and refuses a larger profile value at load.
MAX_TEXT = 4_096
# Protocol bound of one reference subject noun (R3-A1), as for a transfer entry.
MAX_REFERENCE_SUBJECT = 256
# Protocol bound of a prompt received verbatim over the served Images Edit endpoint; the
# configured ``max_prompt_characters`` of the serving route is the operational bound.
MAX_TRANSPORT_PROMPT = 65_536
# Optional request fields set only by a served transport (R2 WP12-A2) or by a bound edit rewrite
# (R3-MERGED-VLM M3b). They are omitted from serialization while unset, so every existing
# request dump and hash is unchanged.
_TRANSPORT_FIELDS = (
    "strength",
    "transport_prompt",
    "rewritten_intent",
    "user_sentence",
    "soft_mask",
    "item_parts",
)

# Artifact-bound template text of the additive rewrite section (hashed into the compiled prompt's
# template digest). The keep lines are decision 409: a pose or layout permission that is false
# adds its line, written by the code and never by the model. Registered prompt values
# ``EDIT_TEMPLATE_VALUES_V01`` (prompts/README.md): the text is instruction to the editor model, not
# a rule on the user's words; a changed sentence is a new revision.
EDIT_TEMPLATE_VALUES_REVISION = "EDIT_TEMPLATE_VALUES_V01"
REWRITTEN_INTENT_HEADING = "REWRITTEN REQUEST"
REWRITTEN_INTENT_CLOSING = (
    "This restates the request above and adds nothing: every requirement, preservation rule "
    "and image role above stays in force."
)
KEEP_POSE_TEXT = "Keep the pose of every person, animal and object as in the source."
KEEP_LAYOUT_TEXT = (
    "Keep the layout of the scene as in the source: the position, size and arrangement of "
    "everything in it."
)
KEEP_REMAINING_POSE_TEXT = (
    "Keep the pose of every person, animal and object as in the source, except what the "
    "requested change removes, replaces or adds."
)
KEEP_REMAINING_LAYOUT_TEXT = (
    "Keep the layout of the scene as in the source: the position, size and arrangement of "
    "everything except what the requested change removes, replaces or adds."
)
# Format characters a script needs inside a word (Persian, Hindi); every other one hides text.
_REWRITE_JOINERS = frozenset({chr(0x200C), chr(0x200D)})
_REWRITE_NEWLINES = frozenset("\n\r\t")
# Safety-bound (M3b review F6): the Unicode ``Default_Ignorable_Code_Point`` members that are not
# format characters (``Cf`` is refused above), so a combining grapheme joiner, a filler or a
# variation selector cannot split an image-index token or hide text, plus two visible blanks
# (braille blank, object replacement). Pinned from DerivedCoreProperties.txt of Unicode 16.0
# (``unicodedata`` has no such property, so the list is written out; it includes the unassigned
# members, U+2065, U+FFF0..U+FFF8 and the gaps of the tag block, which have category ``Cn``);
# ``Mn`` in general stays allowed (Vietnamese tone marks, Arabic vowel signs).
_REWRITE_HIDDEN_RANGES: Final = (
    (0x034F, 0x034F),
    (0x115F, 0x1160),
    (0x17B4, 0x17B5),
    (0x180B, 0x180F),
    (0x2065, 0x2065),
    (0x2800, 0x2800),
    (0x3164, 0x3164),
    (0xFE00, 0xFE0F),
    (0xFFA0, 0xFFA0),
    (0xFFF0, 0xFFF8),
    (0xFFFC, 0xFFFC),
    (0x1BCA0, 0x1BCA3),
    (0x1D173, 0x1D17A),
    (0xE0000, 0xE0FFF),
)


def _hidden_rewrite_character(character: str) -> bool:
    code = ord(character)
    return any(low <= code <= high for low, high in _REWRITE_HIDDEN_RANGES)


def normalize_rewrite_text(text: object) -> str | None:
    """The single visible line a model-written edit prompt is reduced to, or ``None`` if unsafe.

    Refused: anything not encodable, a control character other than a newline or tab, a line or
    paragraph separator, a format character other than a joiner, a surrogate, a private-use
    character and every other default-ignorable character (``_REWRITE_HIDDEN_RANGES``: the tag
    block, variation selectors, fillers, the combining grapheme joiner). Whitespace of any kind
    collapses to one space, so the text can never open a line of its own (no spoofed section
    heading) and CRLF never reaches a digest. Letters of any language pass; no word list is
    consulted.
    """

    if not isinstance(text, str):
        return None
    try:
        text.encode("utf-8")
    except UnicodeEncodeError:
        return None
    for character in text:
        category = unicodedata.category(character)
        if (
            (category == "Cc" and character not in _REWRITE_NEWLINES)
            or category in {"Zl", "Zp", "Cs", "Co"}
            or (category == "Cf" and character not in _REWRITE_JOINERS)
            or _hidden_rewrite_character(character)
        ):
            return None
    return " ".join(text.split()) or None


class EditorContractModel(BaseModel):
    """Base for immutable editor records that reject undocumented fields."""

    model_config = ConfigDict(extra="forbid", frozen=True, hide_input_in_errors=True)


class ImageRole(StrEnum):
    SOURCE = "source"
    REFERENCE = "reference"
    REGION_GUIDE = "region_guide"
    NATIVE_MASK = "native_mask"
    SOFT_MASK = "soft_mask"
    CANDIDATE = "candidate"


class ImageMediaType(StrEnum):
    PNG = "image/png"
    JPEG = "image/jpeg"
    WEBP = "image/webp"


_ROLE_BYTE_LIMITS: dict[ImageRole, int] = {
    ImageRole.REGION_GUIDE: MAX_GUIDE_IMAGE_BYTES,
    ImageRole.NATIVE_MASK: MAX_MASK_IMAGE_BYTES,
    ImageRole.SOFT_MASK: MAX_MASK_IMAGE_BYTES,
}


class ImageDescriptor(EditorContractModel):
    """Transport-independent identity and geometry for bounded image bytes."""

    image_id: RegistryId
    role: ImageRole
    sha256: Sha256Digest
    media_type: ImageMediaType
    size: ImageSize
    byte_count: StrictInt = Field(ge=1)

    @model_validator(mode="after")
    def enforce_role_bound(self) -> Self:
        limit = _ROLE_BYTE_LIMITS.get(self.role)
        if limit is not None and self.byte_count > limit:
            raise ValueError(f"{self.role.value} bytes exceed the role-specific bound")
        return self


class ImagePayload(EditorContractModel):
    """Validated image bytes with no path, URL, device or credential fields."""

    descriptor: ImageDescriptor
    data: StrictBytes = Field(repr=False)

    @model_validator(mode="after")
    def bind_bytes_to_descriptor(self) -> Self:
        if not self.data:
            raise ValueError("image payload must not be empty")
        if len(self.data) != self.descriptor.byte_count:
            raise ValueError("image byte count does not match its descriptor")
        if hashlib.sha256(self.data).hexdigest() != self.descriptor.sha256:
            raise ValueError("image bytes do not match their descriptor hash")
        return self


class RequirementDisposition(StrEnum):
    REPAIR = "repair"
    PROTECT = "protect"
    CONSTRAINT = "constraint"


class RequirementBinding(EditorContractModel):
    """One frozen requirement retained through compilation and verification."""

    requirement_id: RegistryId
    text: str = Field(min_length=1, max_length=MAX_TEXT)
    disposition: RequirementDisposition
    mandatory: StrictBool
    # Structured operation role (RC-1): true when this repair requirement names a target to
    # remove or replace away, so editor compilers never render it as a required result.
    removal: StrictBool = Field(default=False, exclude_if=lambda value: not value)

    @field_validator("text")
    @classmethod
    def text_is_not_blank(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("requirement text must not be blank")
        return value

    @model_validator(mode="after")
    def removal_requires_repair_disposition(self) -> Self:
        if self.removal and self.disposition is not RequirementDisposition.REPAIR:
            raise ValueError("only repair requirements can be removal targets")
        return self

    @property
    def is_absence(self) -> bool:
        """True when this projected requirement obliges absence rather than a present state."""
        return requirement_is_absence(self)


def requirement_is_absence(item: RequirementBinding | Any) -> bool:
    """True when a projected requirement obliges absence rather than a present state."""
    return item.disposition is RequirementDisposition.CONSTRAINT or bool(
        getattr(item, "removal", False)
    )


def requirement_is_positive_repair(item: RequirementBinding | Any) -> bool:
    """True when a projected requirement is a repair whose obligation is a present state."""
    return item.disposition is RequirementDisposition.REPAIR and not requirement_is_absence(item)


class PreservationBinding(EditorContractModel):
    """Stable application-owned preservation item."""

    preservation_id: RegistryId
    text: str = Field(min_length=1, max_length=MAX_TEXT)
    mandatory: StrictBool
    bound_requirement_ids: (
        Annotated[tuple[RegistryId, ...], Field(max_length=MAX_BINDINGS)] | None
    ) = Field(default=None, exclude_if=lambda value: value is None)

    @field_validator("text")
    @classmethod
    def text_is_not_blank(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("preservation text must not be blank")
        return value


class RegionSupportKind(StrEnum):
    VISIBLE = "visible"
    HOST_SUBREGION = "host_subregion"
    PLACEMENT = "placement"
    GLOBAL = "global"
    # Decision 289a: no box and no mask; the instruction-capable editor places it.
    EDITOR_PLACED = "editor_placed"


class RegionBinding(EditorContractModel):
    """One approved edit-support region and its stable plan assignments."""

    region_id: RegistryId
    support_kind: RegionSupportKind
    requirement_ids: Annotated[tuple[RegistryId, ...], Field(min_length=1, max_length=MAX_BINDINGS)]
    edit_ids: Annotated[tuple[RegistryId, ...], Field(min_length=1, max_length=MAX_BINDINGS)]
    source_sha256: Sha256Digest
    description: str = Field(min_length=1, max_length=MAX_TEXT)

    @field_validator("requirement_ids", "edit_ids")
    @classmethod
    def identifiers_are_unique(cls, value: tuple[str, ...]) -> tuple[str, ...]:
        if len(value) != len(set(value)):
            raise ValueError("region assignments must be unique")
        return value

    @field_validator("description")
    @classmethod
    def description_is_not_blank(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("region description must not be blank")
        return value


class EditorReferenceBinding(EditorContractModel):
    """Ordered reference bytes plus explicit, default-deny transfer scope."""

    reference_id: RegistryId
    image: ImagePayload | InstanceOf[AutomaticReferenceImage]
    role: ReferenceRole
    role_description: str = Field(min_length=1, max_length=MAX_TEXT)
    requirement_ids: Annotated[tuple[RegistryId, ...], Field(min_length=1, max_length=MAX_BINDINGS)]
    edit_ids: Annotated[tuple[RegistryId, ...], Field(min_length=1, max_length=MAX_BINDINGS)]
    region_ids: Annotated[tuple[RegistryId, ...], Field(max_length=MAX_BINDINGS)] = ()
    allowed_transfers: Annotated[tuple[str, ...], Field(max_length=128)] = ()
    do_not_transfer: Annotated[tuple[str, ...], Field(min_length=1, max_length=128)]
    store_transfer_proof: StoreTransferProof | None = Field(
        default=None, exclude_if=lambda value: value is None
    )
    # R3-A1: the truthful subject noun an editor prompt names this reference by. Support
    # assembly binds it from the plan's ENTITY requirement text; it is never inferred from
    # an asset name. An indexed prompt refuses a reference without it. Omitted from
    # serialization while unset, so every earlier request dump and hash is unchanged.
    subject: str | None = Field(default=None, min_length=1, max_length=MAX_REFERENCE_SUBJECT)

    @field_validator(
        "requirement_ids",
        "edit_ids",
        "region_ids",
        "allowed_transfers",
        "do_not_transfer",
    )
    @classmethod
    def entries_are_unique(cls, value: tuple[str, ...]) -> tuple[str, ...]:
        if len(value) != len(set(value)):
            raise ValueError("reference assignments and transfer entries must be unique")
        return value

    @field_validator("subject")
    @classmethod
    def subject_is_printable_text(cls, value: str | None) -> str | None:
        if value is not None and (
            not value.strip() or any(unicodedata.category(char) == "Cc" for char in value)
        ):
            raise ValueError("reference subject must be non-blank printable text")
        return value

    @model_serializer(mode="wrap")
    def omit_unset_subject(self, handler: SerializerFunctionWrapHandler) -> Any:
        data = handler(self)
        if isinstance(data, dict) and "subject" in data and data["subject"] is None:
            del data["subject"]
        return data

    @field_validator("role_description")
    @classmethod
    def description_is_not_blank(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("reference role description must not be blank")
        return value

    @field_validator("allowed_transfers", "do_not_transfer")
    @classmethod
    def transfer_entries_are_explicit(cls, value: tuple[str, ...]) -> tuple[str, ...]:
        if any(not item.strip() or item == "*" or len(item) > 256 for item in value):
            raise ValueError("reference transfer entries must be explicit bounded text")
        return value

    @model_validator(mode="after")
    def validate_reference_role_and_transfer_scope(self) -> Self:
        from image_correction.model_text_contract import require_certified_editor_transfers

        require_certified_editor_transfers(self)
        if self.image.descriptor.role is not ImageRole.REFERENCE:
            raise ValueError("reference binding requires reference-role image bytes")
        if self.role is ReferenceRole.VERIFICATION_ONLY:
            raise ValueError("verification-only references cannot be sent to an editor")
        overlap = set(self.allowed_transfers) & set(self.do_not_transfer)
        if overlap:
            raise ValueError("a reference property cannot be both allowed and prohibited")
        return self


class EditBinding(EditorContractModel):
    """One validated edit; this record cannot ask an editor to discover a new plan."""

    edit_id: RegistryId
    requirement_ids: Annotated[tuple[RegistryId, ...], Field(min_length=1, max_length=MAX_BINDINGS)]
    region_ids: Annotated[tuple[RegistryId, ...], Field(min_length=1, max_length=MAX_BINDINGS)]
    reference_ids: tuple[RegistryId, ...] = ()
    preservation_ids: Annotated[tuple[RegistryId, ...], Field(max_length=MAX_BINDINGS)]
    change_instruction: str = Field(min_length=1, max_length=MAX_TEXT)
    membership_target_ids: Annotated[tuple[RegistryId, ...], Field(max_length=MAX_BINDINGS)] = (
        Field(default=(), exclude_if=lambda value: not value)
    )

    @field_validator(
        "requirement_ids",
        "region_ids",
        "reference_ids",
        "preservation_ids",
        "membership_target_ids",
    )
    @classmethod
    def identifiers_are_unique(cls, value: tuple[str, ...]) -> tuple[str, ...]:
        if len(value) != len(set(value)):
            raise ValueError("edit assignments must be unique")
        return value

    @field_validator("change_instruction")
    @classmethod
    def instruction_is_not_blank(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("change instruction must not be blank")
        return value


class RegionGuideBinding(EditorContractModel):
    image: ImagePayload
    region_ids: Annotated[tuple[RegistryId, ...], Field(min_length=1, max_length=MAX_BINDINGS)]
    edit_ids: Annotated[tuple[RegistryId, ...], Field(min_length=1, max_length=MAX_BINDINGS)]

    @field_validator("region_ids", "edit_ids")
    @classmethod
    def identifiers_are_unique(cls, value: tuple[str, ...]) -> tuple[str, ...]:
        if len(value) != len(set(value)):
            raise ValueError("guide assignments must be unique")
        return value

    @model_validator(mode="after")
    def require_guide_role(self) -> Self:
        if self.image.descriptor.role is not ImageRole.REGION_GUIDE:
            raise ValueError("region guide binding requires region-guide image bytes")
        return self


class NativeMaskBinding(EditorContractModel):
    image: ImagePayload
    region_ids: Annotated[tuple[RegistryId, ...], Field(min_length=1, max_length=MAX_BINDINGS)]
    edit_ids: Annotated[tuple[RegistryId, ...], Field(min_length=1, max_length=MAX_BINDINGS)]

    @field_validator("region_ids", "edit_ids")
    @classmethod
    def identifiers_are_unique(cls, value: tuple[str, ...]) -> tuple[str, ...]:
        if len(value) != len(set(value)):
            raise ValueError("mask assignments must be unique")
        return value

    @model_validator(mode="after")
    def require_mask_role(self) -> Self:
        if self.image.descriptor.role is not ImageRole.NATIVE_MASK:
            raise ValueError("native mask binding requires native-mask image bytes")
        return self


class SoftMaskBinding(EditorContractModel):
    """A mask the provider only reads as guidance. White is editable, as in a native mask.

    It never proves that pixels outside it stay: the provider may change any of them.
    """

    image: ImagePayload
    region_ids: Annotated[tuple[RegistryId, ...], Field(min_length=1, max_length=MAX_BINDINGS)]
    edit_ids: Annotated[tuple[RegistryId, ...], Field(min_length=1, max_length=MAX_BINDINGS)]

    @field_validator("region_ids", "edit_ids")
    @classmethod
    def identifiers_are_unique(cls, value: tuple[str, ...]) -> tuple[str, ...]:
        if len(value) != len(set(value)):
            raise ValueError("mask assignments must be unique")
        return value

    @model_validator(mode="after")
    def require_soft_mask_role(self) -> Self:
        if self.image.descriptor.role is not ImageRole.SOFT_MASK:
            raise ValueError("soft mask binding requires soft-mask image bytes")
        return self


class MaskTransport(StrEnum):
    NONE = "none"
    VISUAL_HINT = "visual_hint"
    NATIVE_MASK = "native_mask"
    # The hosted OpenAI edit endpoint takes a mask field but treats it as a prompt.
    SOFT_ALPHA_MASK = "soft_alpha_mask"


# Transports that show the editor where to work without binding it to stay there.
SOFT_MASK_TRANSPORTS: Final = frozenset({MaskTransport.VISUAL_HINT, MaskTransport.SOFT_ALPHA_MASK})


class ReferenceSupport(StrEnum):
    NONE = "none"
    SINGLE = "single"
    MULTIPLE = "multiple"


class CanvasMode(StrEnum):
    SOURCE_SIZE = "source_size"
    EXPLICIT_SIZE = "explicit_size"
    FIXED_SIZE = "fixed_size"


class CancellationSupport(StrEnum):
    NONE = "none"
    BEST_EFFORT = "best_effort"
    CONFIRMED = "confirmed"


class IdempotencySupport(StrEnum):
    NONE = "none"
    REQUEST_DEDUPLICATION = "request_deduplication"
    PROVIDER_KEY = "provider_key"


class ConcurrencyMode(StrEnum):
    CAPACITY_ONE = "capacity_one"
    REQUEST_OVERLAP = "request_overlap"
    MICRO_BATCH = "micro_batch"
    PARALLEL_WORKERS = "parallel_workers"
    CAPACITY_REJECTION = "capacity_rejection"


class CapabilityEvidenceBinding(EditorContractModel):
    """Hash-addressed evidence bound to the exact advertised runtime identity."""

    evidence_id: RegistryId
    report_sha256: Sha256Digest
    backend_id: RegistryId
    model_revision: RegistryId
    runtime_revision: RegistryId


class MaskExecutionEvidence(EditorContractModel):
    binding: CapabilityEvidenceBinding
    convention: str = Field(min_length=1, max_length=512)
    empty_full_partial_tested: StrictBool
    source_canvas_tested: StrictBool

    @model_validator(mode="after")
    def require_complete_mask_evidence(self) -> Self:
        if not self.empty_full_partial_tested or not self.source_canvas_tested:
            raise ValueError("mask evidence requires source-canvas empty/full/partial tests")
        return self


class PixelExactEvidence(EditorContractModel):
    binding: CapabilityEvidenceBinding
    strict_preservation_tested: StrictBool
    source_pixel_reinsertion_used: StrictBool

    @model_validator(mode="after")
    def require_strict_non_reinsertion_evidence(self) -> Self:
        if not self.strict_preservation_tested or self.source_pixel_reinsertion_used:
            raise ValueError("pixel-exact evidence requires a strict test without reinsertion")
        return self


class ConcurrencyEvidence(EditorContractModel):
    binding: CapabilityEvidenceBinding
    mode: Literal[
        ConcurrencyMode.REQUEST_OVERLAP,
        ConcurrencyMode.MICRO_BATCH,
        ConcurrencyMode.PARALLEL_WORKERS,
        ConcurrencyMode.CAPACITY_REJECTION,
    ]
    observed_concurrent_requests: StrictInt = Field(ge=2)


class EditorCapabilities(EditorContractModel):
    """Truthful backend capability discovery, independent of vendor arguments."""

    schema_version: Literal["0.1"] = EDITOR_SCHEMA_VERSION
    capability_id: RegistryId
    backend_id: RegistryId
    provider_id: RegistryId
    model_id: RegistryId
    model_revision: RegistryId
    runtime_revision: RegistryId
    mask_transport: MaskTransport
    reference_support: ReferenceSupport
    max_reference_images: StrictInt = Field(ge=0)
    canvas_modes: frozenset[CanvasMode] = Field(min_length=1)
    cancellation: CancellationSupport
    idempotency: IdempotencySupport
    concurrency_mode: ConcurrencyMode
    max_concurrent_requests: StrictInt = Field(ge=1)
    raw_candidate_output: StrictBool
    reference_manifest_required: StrictBool
    prompt_contract: PromptContract | None = None
    prompt_projections: tuple[str, ...] = ()
    mask_execution_evidence: MaskExecutionEvidence | None = None
    pixel_exact_evidence: PixelExactEvidence | None = None
    concurrency_evidence: ConcurrencyEvidence | None = None

    @model_validator(mode="after")
    def capabilities_are_evidence_bound(self) -> Self:
        family = family_for_backend(self.backend_id)
        contract_family = (
            None
            if self.prompt_contract is None
            else prompt_family(self.prompt_contract.model_family)
        )
        if contract_family is not None and (
            contract_family.contract_needs_listener_backend
            if family is None
            else family.model_family != contract_family.model_family
        ):
            raise ValueError("the prompt contract belongs to another backend's capabilities")
        if self.prompt_contract is None and self.prompt_projections and family is not None:
            raise ValueError("prompt projections require the family's prompt contract")
        if not self.raw_candidate_output:
            raise ValueError("editor capability must expose its raw candidate")
        if self.reference_support is ReferenceSupport.NONE and self.max_reference_images != 0:
            raise ValueError("reference_support=none requires a zero reference limit")
        if self.reference_support is ReferenceSupport.SINGLE and self.max_reference_images != 1:
            raise ValueError("reference_support=single requires a one-reference limit")
        if self.reference_support is ReferenceSupport.MULTIPLE and self.max_reference_images < 2:
            raise ValueError("reference_support=multiple requires at least two references")

        if self.mask_transport is MaskTransport.NATIVE_MASK:
            if self.mask_execution_evidence is None:
                raise ValueError("native-mask capability requires execution evidence")
        elif self.mask_execution_evidence is not None:
            raise ValueError("mask execution evidence is valid only for native-mask capability")
        if (
            self.mask_transport is MaskTransport.SOFT_ALPHA_MASK
            and self.pixel_exact_evidence is not None
        ):
            raise ValueError("a soft mask cannot prove pixel-exact preservation")

        evidence_items = (
            self.mask_execution_evidence.binding if self.mask_execution_evidence else None,
            self.pixel_exact_evidence.binding if self.pixel_exact_evidence else None,
            self.concurrency_evidence.binding if self.concurrency_evidence else None,
        )
        for evidence in evidence_items:
            if evidence is not None and (
                evidence.backend_id != self.backend_id
                or evidence.model_revision != self.model_revision
                or evidence.runtime_revision != self.runtime_revision
            ):
                raise ValueError("capability evidence belongs to a different runtime identity")

        if self.concurrency_mode is not ConcurrencyMode.CAPACITY_ONE:
            if self.concurrency_evidence is None:
                raise ValueError("concurrency behavior requires measured evidence")
            if (
                self.concurrency_mode is not ConcurrencyMode.CAPACITY_REJECTION
                and self.concurrency_evidence.observed_concurrent_requests
                < self.max_concurrent_requests
            ):
                raise ValueError("advertised concurrency exceeds measured evidence")
            if self.concurrency_evidence.mode is not self.concurrency_mode:
                raise ValueError("concurrency mode does not match its evidence")
        elif self.max_concurrent_requests != 1 or self.concurrency_evidence is not None:
            raise ValueError("capacity_one requires capacity one and no concurrency evidence")
        return self

    @property
    def supports_pixel_exact(self) -> bool:
        """Return strict support only when dedicated same-runtime evidence exists."""

        return self.pixel_exact_evidence is not None


class CanvasRequest(EditorContractModel):
    mode: CanvasMode
    size: ImageSize | None = None

    @model_validator(mode="after")
    def size_matches_mode(self) -> Self:
        if self.mode is CanvasMode.EXPLICIT_SIZE and self.size is None:
            raise ValueError("explicit-size canvas requires dimensions")
        if self.mode is not CanvasMode.EXPLICIT_SIZE and self.size is not None:
            raise ValueError("only explicit-size canvas accepts dimensions")
        return self


class PreservationMode(StrEnum):
    SEMANTIC = "semantic"
    PIXEL_EXACT = "pixel_exact"


class RewrittenIntent(EditorContractModel):
    """A bound, model-written restatement of the request, rendered as one additive section.

    The text is already reduced to one visible line (``normalize_rewrite_text``) and names no
    image index (only the compiler assigns one). ``keep_pose`` and ``keep_layout`` are the
    code-derived permissions (decision 409), never model output: each true flag adds its keep
    line, so a rewrite cannot widen what the request forbids.
    """

    text: Annotated[str, Field(min_length=1, max_length=MAX_TRANSPORT_PROMPT)]
    keep_pose: StrictBool
    keep_layout: StrictBool

    @field_validator("text")
    @classmethod
    def text_is_one_safe_line(cls, value: str) -> str:
        from image_correction.reference_prompt_compiler import prompt_image_indexes

        if normalize_rewrite_text(value) != value or "{{" in value or "}}" in value:
            raise ValueError("rewritten intent must be one safe visible line")
        if prompt_image_indexes(value):
            raise ValueError("rewritten intent must not name an image index")
        return value


def rewritten_intent_lines(
    intent: RewrittenIntent | None, *, membership_change: bool = False
) -> list[str]:
    """The additive rewrite section as lines (empty without a rewrite, so bytes are unchanged)."""

    if intent is None:
        return []
    lines = [REWRITTEN_INTENT_HEADING, intent.text, REWRITTEN_INTENT_CLOSING]
    if intent.keep_pose:
        lines.append(KEEP_REMAINING_POSE_TEXT if membership_change else KEEP_POSE_TEXT)
    if intent.keep_layout:
        lines.append(KEEP_REMAINING_LAYOUT_TEXT if membership_change else KEEP_LAYOUT_TEXT)
    return lines


def editor_rewrite_lines(request: EditRequest) -> list[str]:
    if request.rewritten_intent is None:
        return []
    return rewritten_intent_lines(
        request.rewritten_intent,
        membership_change=any(edit.membership_target_ids for edit in request.edits),
    )


def verbatim_text_is_sendable(value: str) -> bool:
    """Whether text can be sent byte for byte: visible content and no NUL (never repaired)."""

    return bool(value.strip()) and "\x00" not in value


def request_user_sentence(request: EditRequest) -> str | None:
    """The sentence a direct prompt form opens with; a text-only request view may lack it."""

    return getattr(request, "user_sentence", None)


def request_item_parts(request: EditRequest) -> tuple[EditorItemPart, ...]:
    """The stored items the prompt must state; a text-only request view may lack the field."""

    return getattr(request, "item_parts", None) or ()


class EditPromptPlanView(SimpleNamespace):
    """Text-only budget input built before support pixels exist."""


def mask_limits_canvas(request: EditRequest) -> bool:
    """Whether the selected mask establishes a nonempty, partial canvas area."""

    transport = request.selected_mask_transport
    if isinstance(request, EditPromptPlanView):
        # The budget must include the mask text that a later native dispatch may send.
        return transport is MaskTransport.NATIVE_MASK
    binding = {
        MaskTransport.NATIVE_MASK: request.native_mask,
        MaskTransport.SOFT_ALPHA_MASK: request.soft_mask,
        MaskTransport.VISUAL_HINT: request.region_guide,
    }.get(transport)
    if binding is None:
        return False
    size = request.source.descriptor.size
    try:
        mask = validate_mask_png(binding.image.data, width=size.width, height=size.height)
    except MaskValidationError:
        return False
    return mask.area_pixels < size.width * size.height


class EditorItemPart(EditorContractModel):
    """One requested item the prompt describes from its stored evidence (T22b S9).

    With ``reference_id`` it says which part of that sent picture belongs to the item; without
    one no picture was sent and the stored description stands in for it.
    """

    reference_id: RegistryId | None
    subject: str = Field(min_length=1, max_length=MAX_REFERENCE_SUBJECT)
    concept: str = Field(min_length=1)
    description: str | None = Field(min_length=1)

    @model_validator(mode="after")
    def validate_delivery(self) -> Self:
        if self.reference_id is None and self.description is None:
            raise ValueError("an item without a picture needs its description")
        return self


class EditRequest(EditorContractModel):
    """One validated, capability-bound edit request with ordered image roles."""

    schema_version: Literal["0.1", "0.2"] = EDITOR_SCHEMA_VERSION
    stage: Literal["edit_request"] = "edit_request"
    request_id: RegistryId
    plan_id: RegistryId
    plan_sha256: Sha256Digest
    prompt_revision: Literal["V06"] = EDITOR_PROMPT_REVISION
    source: ImagePayload
    requirements: Annotated[
        tuple[RequirementBinding, ...], Field(min_length=1, max_length=MAX_BINDINGS)
    ]
    # Protocol-bound: the union of distinct ``preserve_content`` texts over every plan edit. It is
    # frozen into the verifier request (512 goals in ``VerificationValidationContext`` and the
    # gate), so it keeps ``MAX_BINDINGS`` rather than admitting a request no verifier can answer.
    preservation: Annotated[tuple[PreservationBinding, ...], Field(max_length=MAX_BINDINGS)]
    regions: Annotated[tuple[RegionBinding, ...], Field(min_length=1, max_length=MAX_BINDINGS)]
    edits: Annotated[tuple[EditBinding, ...], Field(min_length=1, max_length=MAX_BINDINGS)]
    references: tuple[EditorReferenceBinding, ...] = ()
    selected_mask_transport: MaskTransport
    region_guide: RegionGuideBinding | None = None
    native_mask: NativeMaskBinding | None = None
    preservation_mode: PreservationMode
    canvas: CanvasRequest
    capabilities: EditorCapabilities
    seed: StrictInt | None = Field(default=None, ge=0, le=0x7FFF_FFFF_FFFF_FFFF)
    # Per-request denoising strength; only the served Images Edit endpoint sets it, and
    # only when the route allowlists the ``strength`` extension field.
    strength: StrictFloat | None = Field(default=None, gt=0, lt=1)
    # The exact prompt received by the served Images Edit endpoint. When set, a backend
    # uses it verbatim instead of compiling or projecting the structured bindings, which
    # are then protocol-bound transport placeholders.
    transport_prompt: str | None = Field(
        default=None, min_length=1, max_length=MAX_TRANSPORT_PROMPT
    )
    # R3-MERGED-VLM M3b: the bound edit rewrite, set only on a route attempt's first full-plan
    # pass; ``None`` leaves every compiled byte and request digest as before.
    rewritten_intent: RewrittenIntent | None = None
    # EDITTEXT (decision 1064): the user's own edit sentence, byte for byte. When set, a direct
    # prompt form sends it first instead of the checklist; the pipeline refuses one whose hash
    # differs from the reviewed plan's ``prompt_sha256``. ``None`` leaves every digest as before.
    user_sentence: str | None = Field(default=None, min_length=1, max_length=MAX_TRANSPORT_PROMPT)
    # Set only with ``SOFT_ALPHA_MASK``; ``None`` leaves every digest as before.
    soft_mask: SoftMaskBinding | None = None
    # T22b S9: set only when a stored picture or description needs its item wording.
    item_parts: tuple[EditorItemPart, ...] | None = Field(default=None, min_length=1)

    @field_validator("transport_prompt", "user_sentence")
    @classmethod
    def verbatim_text_is_not_blank(cls, value: str | None) -> str | None:
        if value is not None and not verbatim_text_is_sendable(value):
            raise ValueError("a verbatim prompt must be non-blank text")
        return value

    @model_serializer(mode="wrap")
    def omit_unset_transport_fields(self, handler: SerializerFunctionWrapHandler) -> Any:
        data = handler(self)
        if isinstance(data, dict):
            for name in _TRANSPORT_FIELDS:
                if name in data and data[name] is None:
                    del data[name]
        return data

    @model_validator(mode="after")
    def validate_bindings_and_capabilities(self) -> Self:
        if self.source.descriptor.role is not ImageRole.SOURCE:
            raise ValueError("source requires source-role image bytes")
        if self.user_sentence is not None and (
            self.transport_prompt is not None or self.rewritten_intent is not None
        ):
            raise ValueError("a request states the edit once: sentence, rewrite or transport")
        self._require_unique_namespaces()
        self._validate_assignments()
        issues = editor_support_issues(self)
        if issues:
            details = ", ".join(item.value for item in issues)
            raise ValueError(f"unsupported editor request: {details}")
        return self

    def _require_unique_namespaces(self) -> None:
        identifier_groups = {
            "requirement": [item.requirement_id for item in self.requirements],
            "preservation": [item.preservation_id for item in self.preservation],
            "region": [item.region_id for item in self.regions],
            "edit": [item.edit_id for item in self.edits],
            "reference": [item.reference_id for item in self.references],
        }
        for name, identifiers in identifier_groups.items():
            if len(identifiers) != len(set(identifiers)):
                raise ValueError(f"{name} identifiers must be unique")
        all_identifiers = [item for group in identifier_groups.values() for item in group]
        if len(all_identifiers) != len(set(all_identifiers)):
            raise ValueError("binding identifiers must be globally unique")

        image_ids = [self.source.descriptor.image_id]
        image_ids.extend(item.image.descriptor.image_id for item in self.references)
        if self.region_guide is not None:
            image_ids.append(self.region_guide.image.descriptor.image_id)
        if self.native_mask is not None:
            image_ids.append(self.native_mask.image.descriptor.image_id)
        if self.soft_mask is not None:
            image_ids.append(self.soft_mask.image.descriptor.image_id)
        if len(image_ids) != len(set(image_ids)):
            raise ValueError("editor image identifiers must be unique")

    def _validate_assignments(self) -> None:
        requirement_ids = {item.requirement_id for item in self.requirements}
        preservation_ids = {item.preservation_id for item in self.preservation}
        region_ids = {item.region_id for item in self.regions}
        edit_ids = {item.edit_id for item in self.edits}
        reference_ids = {item.reference_id for item in self.references}
        if any(
            item.reference_id is not None and item.reference_id not in reference_ids
            for item in self.item_parts or ()
        ):
            raise ValueError("an item part names a picture that is not sent")

        repair_ids = {
            item.requirement_id
            for item in self.requirements
            if item.disposition is RequirementDisposition.REPAIR
        }
        covered_repair_ids: set[str] = set()
        covered_preservation_ids: set[str] = set()
        for edit in self.edits:
            if not set(edit.requirement_ids).issubset(repair_ids):
                raise ValueError("edits may bind only repair requirements")
            covered_repair_ids.update(edit.requirement_ids)
            covered_preservation_ids.update(edit.preservation_ids)
            if not set(edit.region_ids).issubset(region_ids):
                raise ValueError("edit references an unknown region")
            if not set(edit.reference_ids).issubset(reference_ids):
                raise ValueError("edit references an unknown reference binding")
            if not set(edit.preservation_ids).issubset(preservation_ids):
                raise ValueError("edit references an unknown preservation item")
            for region_id in edit.region_ids:
                region = next(item for item in self.regions if item.region_id == region_id)
                if edit.edit_id not in region.edit_ids:
                    raise ValueError("region and edit bindings must be reciprocal")
            for reference_id in edit.reference_ids:
                reference = next(
                    item for item in self.references if item.reference_id == reference_id
                )
                if edit.edit_id not in reference.edit_ids:
                    raise ValueError("reference and edit bindings must be reciprocal")
        if covered_repair_ids != repair_ids:
            raise ValueError("every repair requirement must be assigned to an edit")
        if covered_preservation_ids != preservation_ids:
            raise ValueError("every preservation item must be assigned to an edit")

        for region in self.regions:
            if region.source_sha256 != self.source.descriptor.sha256:
                raise ValueError("region is bound to a different source hash")
            if not set(region.requirement_ids).issubset(requirement_ids):
                raise ValueError("region references an unknown requirement")
            if not set(region.edit_ids).issubset(edit_ids):
                raise ValueError("region references an unknown edit")

        for reference in self.references:
            if not set(reference.requirement_ids).issubset(requirement_ids):
                raise ValueError("reference references an unknown requirement")
            if not set(reference.edit_ids).issubset(edit_ids):
                raise ValueError("reference references an unknown edit")
            if not set(reference.region_ids).issubset(region_ids):
                raise ValueError("reference references an unknown region")
            for edit_id in reference.edit_ids:
                edit = next(item for item in self.edits if item.edit_id == edit_id)
                if reference.reference_id not in edit.reference_ids:
                    raise ValueError("reference and edit bindings must be reciprocal")

        for support in (self.region_guide, self.native_mask, self.soft_mask):
            if support is None:
                continue
            if not set(support.region_ids).issubset(region_ids):
                raise ValueError("support image references an unknown region")
            if not set(support.edit_ids).issubset(edit_ids):
                raise ValueError("support image references an unknown edit")


class EditorSupportCode(StrEnum):
    MASK_TRANSPORT_UNAVAILABLE = "mask_transport_unavailable"
    GUIDE_REQUIRED = "guide_required"
    GUIDE_FORBIDDEN = "guide_forbidden"
    NATIVE_MASK_REQUIRED = "native_mask_required"
    NATIVE_MASK_FORBIDDEN = "native_mask_forbidden"
    SOFT_MASK_REQUIRED = "soft_mask_required"
    SOFT_MASK_FORBIDDEN = "soft_mask_forbidden"
    REFERENCES_UNSUPPORTED = "references_unsupported"
    REFERENCE_LIMIT_EXCEEDED = "reference_limit_exceeded"
    CANVAS_MODE_UNSUPPORTED = "canvas_mode_unsupported"
    PIXEL_EXACT_UNSUPPORTED = "pixel_exact_unsupported"


EditorRequest = EditRequest
BinaryImagePayload = ImagePayload


def editor_support_issues(request: EditRequest) -> tuple[EditorSupportCode, ...]:
    """Return deterministic pre-inference rejection reasons for a request."""

    capabilities = request.capabilities
    issues: list[EditorSupportCode] = []
    if request.selected_mask_transport is MaskTransport.VISUAL_HINT:
        if capabilities.mask_transport is not MaskTransport.VISUAL_HINT:
            issues.append(EditorSupportCode.MASK_TRANSPORT_UNAVAILABLE)
        if request.region_guide is None:
            issues.append(EditorSupportCode.GUIDE_REQUIRED)
        if request.native_mask is not None:
            issues.append(EditorSupportCode.NATIVE_MASK_FORBIDDEN)
    elif request.selected_mask_transport is MaskTransport.NATIVE_MASK:
        if capabilities.mask_transport is not MaskTransport.NATIVE_MASK:
            issues.append(EditorSupportCode.MASK_TRANSPORT_UNAVAILABLE)
        if request.native_mask is None:
            issues.append(EditorSupportCode.NATIVE_MASK_REQUIRED)
        if request.region_guide is not None:
            issues.append(EditorSupportCode.GUIDE_FORBIDDEN)
    elif request.selected_mask_transport is MaskTransport.SOFT_ALPHA_MASK:
        if capabilities.mask_transport is not MaskTransport.SOFT_ALPHA_MASK:
            issues.append(EditorSupportCode.MASK_TRANSPORT_UNAVAILABLE)
        if request.soft_mask is None:
            issues.append(EditorSupportCode.SOFT_MASK_REQUIRED)
        if request.region_guide is not None:
            issues.append(EditorSupportCode.GUIDE_FORBIDDEN)
        if request.native_mask is not None:
            issues.append(EditorSupportCode.NATIVE_MASK_FORBIDDEN)
    else:
        # A mask-bound capability never runs mask-free: dropping its mask would widen the
        # edit permission to the whole canvas (pre-mortem 3.1/3.2, decision 289a).
        if capabilities.mask_transport is not MaskTransport.NONE:
            issues.append(EditorSupportCode.MASK_TRANSPORT_UNAVAILABLE)
        if request.region_guide is not None:
            issues.append(EditorSupportCode.GUIDE_FORBIDDEN)
        if request.native_mask is not None:
            issues.append(EditorSupportCode.NATIVE_MASK_FORBIDDEN)
    if (
        request.soft_mask is not None
        and request.selected_mask_transport is not MaskTransport.SOFT_ALPHA_MASK
    ):
        issues.append(EditorSupportCode.SOFT_MASK_FORBIDDEN)

    if capabilities.reference_support is ReferenceSupport.NONE and request.references:
        issues.append(EditorSupportCode.REFERENCES_UNSUPPORTED)
    if len(request.references) > capabilities.max_reference_images:
        issues.append(EditorSupportCode.REFERENCE_LIMIT_EXCEEDED)
    if request.canvas.mode not in capabilities.canvas_modes:
        issues.append(EditorSupportCode.CANVAS_MODE_UNSUPPORTED)
    if (
        request.preservation_mode is PreservationMode.PIXEL_EXACT
        and not capabilities.supports_pixel_exact
    ):
        issues.append(EditorSupportCode.PIXEL_EXACT_UNSUPPORTED)
    return tuple(dict.fromkeys(issues))


class ReferenceInputProvenance(EditorContractModel):
    """One byte-free reference identity in native input order."""

    order_index: StrictInt = Field(ge=0)
    reference_id: RegistryId
    image_id: RegistryId
    role: ReferenceRole
    sha256: Sha256Digest


class TorchExecutionPrecision(EditorContractModel):
    """Requested compute precision and observed TF32; stored weights stay independent."""

    compute_dtype: Literal["float16", "bfloat16", "float32"]
    weights_variant: Literal["fp16", "none"] | None = None
    weight_quantization: str | None = None
    stored_dtypes: tuple[Literal["float16", "bfloat16", "float32"], ...] | None
    weights_cast: StrictBool | None
    tf32: dict[str, StrictBool]
    # Unknown for external/legacy observations; managed operations always record it.
    tf32_environment: dict[str, Literal["0", "1"] | None] | None = None
    precision_owner: dict[str, object] | None = None

    @model_validator(mode="after")
    def validate_flags(self) -> Self:
        from .resources import validate_tf32_environment, validate_tf32_evidence

        validate_tf32_evidence(self.tf32)
        from .resources import validate_precision_owner

        if self.tf32_environment is not None:
            try:
                validate_tf32_environment(self.tf32["requested_allow_tf32"], self.tf32_environment)
            except (RuntimeError, ValueError) as error:
                raise ValueError("TF32 environment evidence is inconsistent") from error
        if self.precision_owner is not None:
            validate_precision_owner(self.precision_owner, self.tf32["requested_allow_tf32"])
        elif self.tf32_environment is not None:
            raise ValueError("Managed precision evidence requires verified process ownership")
        if self.stored_dtypes is None:
            if self.weights_cast is not None:
                raise ValueError("Unknown stored dtype requires unknown weights_cast")
        elif not self.stored_dtypes or len(set(self.stored_dtypes)) != len(self.stored_dtypes):
            raise ValueError("Stored dtypes must be a nonempty unique set")
        elif self.weights_cast is not any(
            dtype != self.compute_dtype for dtype in self.stored_dtypes
        ):
            raise ValueError("weights_cast differs from the recorded stored dtypes")
        return self


def flow_match_start_step(strength: float, inference_steps: int) -> int:
    """First denoising step a flow-match img2img/inpaint pipeline runs for ``strength``.

    Mirrors ``get_timesteps`` of the pinned Diffusers FLUX.2 Klein pipelines
    (``init_timestep = min(steps * strength, steps)``, ``t_start = int(steps - init_timestep)``).
    The step count is an integer, so at 4 steps every strength in (0.75, 1.0) starts at
    step 0 and runs the whole schedule from pure noise.
    """

    init_timestep = min(inference_steps * strength, inference_steps)
    return int(max(inference_steps - init_timestep, 0))


class DenoiseSchedule(EditorContractModel):
    """Requested strength next to the denoising steps the pipeline actually runs."""

    requested_strength: StrictFloat = Field(gt=0, lt=1)
    inference_steps: StrictInt = Field(ge=1)
    start_step: StrictInt = Field(ge=0)
    executed_steps: StrictInt = Field(ge=1)
    # Fraction of the schedule that runs (``executed_steps / inference_steps``); 1.0 means
    # the output starts from pure noise whatever the requested strength was.
    effective_strength: StrictFloat = Field(gt=0, le=1)

    @classmethod
    def for_request(cls, strength: float, inference_steps: int) -> DenoiseSchedule:
        start = flow_match_start_step(strength, inference_steps)
        executed = inference_steps - start
        return cls(
            requested_strength=strength,
            inference_steps=inference_steps,
            start_step=start,
            executed_steps=executed,
            effective_strength=executed / inference_steps,
        )

    @model_validator(mode="after")
    def validate_schedule(self) -> Self:
        if self.start_step != flow_match_start_step(self.requested_strength, self.inference_steps):
            raise ValueError("denoise start step differs from the requested strength")
        if self.executed_steps != self.inference_steps - self.start_step:
            raise ValueError("denoise executed steps differ from the start step")
        if self.effective_strength != self.executed_steps / self.inference_steps:
            raise ValueError("denoise effective strength differs from the executed steps")
        return self


class RawCandidateProvenance(EditorContractModel):
    """Evidence that the retained bytes are the unmodified backend candidate."""

    provenance_id: RegistryId
    request_id: RegistryId
    capability_id: RegistryId
    provider_response_id: RegistryId | None = None
    raw_candidate_image_id: RegistryId
    raw_candidate_sha256: Sha256Digest
    raw_candidate_byte_count: StrictInt = Field(ge=1)
    raw_candidate_retained: StrictBool
    client_postprocessing: Literal["none"] = "none"
    qwen_geometry: QwenGeometryObservation | None = None
    source_sha256: Sha256Digest | None = None
    execution_precision: TorchExecutionPrecision | None = None
    denoise_schedule: DenoiseSchedule | None = None
    source_orientation: SourceOrientationRecord | None = None
    reference_transfers: tuple[ImageTransferRecord, ...] = ()

    @model_serializer(mode="wrap")
    def compatibility_dump(self, handler: SerializerFunctionWrapHandler) -> dict[str, Any]:
        payload: dict[str, Any] = handler(self)
        if self.execution_precision is None:
            payload.pop("execution_precision", None)
        if self.denoise_schedule is None:
            payload.pop("denoise_schedule", None)
        if self.qwen_geometry is None:
            payload.pop("qwen_geometry", None)
        if self.source_sha256 is None:
            payload.pop("source_sha256", None)
        if self.source_orientation is None:
            payload.pop("source_orientation", None)
        if not self.reference_transfers:
            payload.pop("reference_transfers", None)
        return payload

    reference_inputs: tuple[ReferenceInputProvenance, ...] = ()

    @model_validator(mode="after")
    def require_raw_retention(self) -> Self:
        if not self.raw_candidate_retained:
            raise ValueError("raw candidate provenance requires retained bytes")
        if tuple(item.order_index for item in self.reference_inputs) != tuple(
            range(len(self.reference_inputs))
        ) or len({item.reference_id for item in self.reference_inputs}) != len(
            self.reference_inputs
        ):
            raise ValueError("raw candidate reference provenance order or identity is invalid")
        return self


def reference_input_manifest(request: EditRequest) -> tuple[ReferenceInputProvenance, ...]:
    """Bind only ordered reference identity and digest, never image bytes."""

    return tuple(
        ReferenceInputProvenance(
            order_index=index,
            reference_id=reference.reference_id,
            image_id=reference.image.descriptor.image_id,
            role=reference.role,
            sha256=reference.image.descriptor.sha256,
        )
        for index, reference in enumerate(request.references)
    )


class EditorResultStatus(StrEnum):
    COMPLETED = "completed"
    UNSUPPORTED = "unsupported"
    FAILED = "failed"
    CANCELLED = "cancelled"
    TIMED_OUT = "timed_out"
    PROVIDER_BLOCKED = "provider_blocked"


class EditorResult(EditorContractModel):
    """Raw editor result without application-owned final acceptance claims."""

    schema_version: Literal["0.1"] = EDITOR_SCHEMA_VERSION
    stage: Literal["editor_result"] = "editor_result"
    request_id: RegistryId
    capability_id: RegistryId
    status: EditorResultStatus
    candidate: ImagePayload | None = None
    provenance: RawCandidateProvenance | None = None
    reason_codes: Annotated[tuple[RegistryId, ...], Field(max_length=64)] = ()

    @field_validator("reason_codes")
    @classmethod
    def reason_codes_are_unique(cls, value: tuple[str, ...]) -> tuple[str, ...]:
        if len(value) != len(set(value)):
            raise ValueError("editor result reason codes must be unique")
        return value

    @model_validator(mode="after")
    def result_status_matches_candidate(self) -> Self:
        if (self.candidate is None) != (self.provenance is None):
            raise ValueError("candidate bytes and provenance must be supplied together")
        if self.status is EditorResultStatus.COMPLETED and self.candidate is None:
            raise ValueError("completed editor result requires raw candidate bytes")
        if self.status is EditorResultStatus.UNSUPPORTED and self.candidate is not None:
            raise ValueError("unsupported requests cannot have a provider candidate")
        if self.status is not EditorResultStatus.COMPLETED and not self.reason_codes:
            raise ValueError("non-completed editor result requires a reason code")
        if self.candidate is not None and self.provenance is not None:
            descriptor = self.candidate.descriptor
            if descriptor.role is not ImageRole.CANDIDATE:
                raise ValueError("editor result requires candidate-role image bytes")
            if self.provenance.request_id != self.request_id:
                raise ValueError("candidate provenance belongs to another request")
            if self.provenance.capability_id != self.capability_id:
                raise ValueError("candidate provenance belongs to another capability")
            if (
                self.provenance.raw_candidate_image_id != descriptor.image_id
                or self.provenance.raw_candidate_sha256 != descriptor.sha256
                or self.provenance.raw_candidate_byte_count != descriptor.byte_count
            ):
                raise ValueError("candidate descriptor does not match raw provenance")
        return self
