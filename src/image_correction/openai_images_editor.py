"""Bounded OpenAI-compatible Images Edit adapter for external services."""

from __future__ import annotations

import asyncio
import base64
import binascii
import hashlib
import io
import json
import math
import re
import threading
from collections.abc import Mapping, Sequence
from contextlib import suppress
from dataclasses import dataclass
from pathlib import Path
from types import MappingProxyType
from typing import Annotated, Any, Literal, Protocol, cast

from PIL import Image
from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    PlainValidator,
    StrictBool,
    StrictFloat,
    StrictInt,
    field_validator,
    model_validator,
)

from image_correction.admitted_threads import (
    AdmittedTask,
    OperationGroup,
    OwnedOperation,
    admit_task,
    submit_ephemeral_cpu_work,
)
from image_correction.auto_reference_access import (
    AutomaticReferenceImage,
    ReferenceWireValue,
    is_release_refusal,
    release_to_transport,
    release_to_transport_async,
    validate_transport_release,
    verify_material,
)
from image_correction.config import (
    FLUX_REFERENCE_MAX_PIXELS,
    OPENAI_IMAGES_EXTENSION_FIELDS,
    PROJECT_EDITOR_RUNTIME_ID,
    WEELLM_EDITOR_BACKENDS,
    WEELLM_RUNTIME_LABEL_PREFIX,
    ReferenceSizePolicy,
)
from image_correction.contracts import ImageSize, RegistryId, Sha256Digest
from image_correction.csv_glossary import (
    CompiledGlossary,
    require_optional_compiled_glossary,
)
from image_correction.edit_compiler import (
    CompiledEditorInstruction,
    compile_edit_instruction,
    compile_flux_correction_edit_instruction,
)
from image_correction.editor_contracts import (
    CancellationSupport,
    CanvasMode,
    CapabilityEvidenceBinding,
    ConcurrencyEvidence,
    ConcurrencyMode,
    EditorCapabilities,
    EditorResult,
    EditorResultStatus,
    EditRequest,
    IdempotencySupport,
    ImageDescriptor,
    ImageMediaType,
    ImagePayload,
    ImageRole,
    MaskExecutionEvidence,
    MaskTransport,
    PreservationMode,
    RawCandidateProvenance,
    ReferenceSupport,
    reference_input_manifest,
)
from image_correction.editor_failure import EDITOR_FAILURE_STATUS
from image_correction.editor_reference_transfer import (
    ConsentedReference,
    EditorReferenceTransferSettings,
    fit_editor_references,
)
from image_correction.editor_source_media import (
    EditSourceOrientation,
    EditSupportGeometryError,
    SourceOrientationRecord,
    prepare_editor_source,
)
from image_correction.flux_prompt_contract import FLUX_IMAGES_MODEL_VARIANTS
from image_correction.image_generation import SERVER_ERROR_CODES
from image_correction.image_headers import (
    read_encoded_image_header,
    read_png_structure,
    validate_encoded_image_header,
)
from image_correction.image_transfer import ImageTransferRecord
from image_correction.json_depth import MAX_STORED_JSON_DEPTH, validate_json_bounded
from image_correction.local_editor import compile_sdxl_clip_instruction
from image_correction.masking import MaskValidationError, validate_mask_png
from image_correction.openai_transport_safety import reject_ambient_openai_configuration
from image_correction.outbound_tls import client_verify, require_https_for_bundle
from image_correction.prompt_budget import (
    PROMPT_TOKENIZER_SETUP_CODE,
    PROMPT_TOO_LONG_CODE,
    PromptBudgetCounter,
    PromptCounterSetupError,
    SentEnvelope,
    counter_matches,
)
from image_correction.prompt_contract import (
    PromptContract,
    family_for_variant,
    projection_spec,
    upgrade_legacy_prompt_contract_keys,
    validate_route_prompt_binding,
)
from image_correction.qwen_client import CredentialProvider, validate_base_url
from image_correction.qwen_condition_size import QwenGeometryTransport, QwenSizingError
from image_correction.qwen_prompt_contract import (
    QWEN_PROMPT_RUNTIME_REVISION,
    require_supported_condition_transport,
)
from image_correction.reference_dispatch import (
    EDIT_REFERENCE_PLAN,
    observe_edit_dispatch,
    validate_edit_reference_plan,
)
from image_correction.reference_prompt_compiler import (
    ReferencePromptError,
    ReferenceTagStyle,
    compile_flux_reference_edit_instruction,
    compile_qwen_indexed_instruction,
)
from image_correction.resources import run_non_abandonable_thread
from image_correction.wait_limits import bounded_wait

OPENAI_IMAGES_EDIT_PROTOCOL: Literal["openai_images_edit"] = "openai_images_edit"
OPENAI_SDK_REVISION: Literal["openai-3.13.0"] = "openai-3.13.0"
OPENAI_IMAGES_EDIT_ROUTE: Literal["/images/edits"] = "/images/edits"
# v3 (R2 WP12-B2) added ``managed_listener_budget``. v4 (R2 WP12-B2b) adds the
# capacity-one form (``capacity_rejection_observed``) and the projection the reference
# edit exercised (``reference_prompt_projection``); a v3 document fails closed.
OPENAI_IMAGES_EDIT_EVIDENCE_REVISION: Literal["openai_images_edit_probe_v5"] = (
    "openai_images_edit_probe_v5"
)
# Human-readable mask conventions recorded in native-mask capability evidence.
_MASK_CONVENTIONS = MappingProxyType(
    {
        "openai_alpha": (
            "PNG alpha 0 marks editable source pixels and alpha 255 marks preserved pixels"
        ),
        "binary": "white pixels identify editable source pixels",
    }
)

MultipartFile = tuple[str, bytes, str]
OutputFormat = Literal["png", "jpeg", "webp"]
MaskEncoding = Literal["openai_alpha", "binary", "none"]
ExtensionField = Literal["seed", "strength"]
DataBoundary = Literal["self_hosted", "third_party"]
ModelVariant = Literal[
    "flux2-klein-4b", "flux2-klein-9b", "qwen-image-2.1", "sdxl-inpaint-0.1", "operator-declared"
]
# A prompt projection id is a registry entry (``prompt_contract.projection_spec``); R3-A1
# retired ``flux_reference_compact_v1``, so evidence that names it no longer parses.
PromptProjection = str
ExtensionValue = int | float
ProductionQualification = Literal["none", "live_endpoint"]
# ``contract_probe`` records a reviewed request-shape probe; ``live_endpoint`` records a
# live qualification of the exact endpoint, the only kind that may authorize production.
QualificationKind = Literal["contract_probe", "live_endpoint"]


class _ResponseTooLargeError(ValueError):
    """Internal marker for a response that exceeded the configured byte budget."""


class _MultipartAdmissionError(ValueError):
    """The prepared wire media failed a local check before transport."""


@dataclass(frozen=True, slots=True)
class _PreparedEdit:
    """The validated multipart plan for one Images Edit request."""

    images: tuple[tuple[str, bytes | ReferenceWireValue, str], ...]
    mask: MultipartFile | None
    extension_fields: Mapping[str, ExtensionValue]
    output_size: ImageSize
    prompt: str
    source_orientation: SourceOrientationRecord

    def __repr__(self) -> str:
        return "_PreparedEdit(<redacted>)"


class OpenAIImagesLifecycleError(RuntimeError):
    """A fixed, redacted Images Edit transport lifecycle failure."""

    code = "openai_images_close_failed"


class ManagedListenerBudget(BaseModel):
    """WeeLLM memory budgets of the managed listener a live qualification exercised.

    R2 WP12-B2 (the A2 gap): the correction side loads only the capability evidence, so
    the streaming budgets the endpoint was qualified with are recorded here, where a
    profile that also defines the listener can compare them with its current values.
    B3: integer bytes as in ``LocalEditorSettings.resources`` (the VRAM budget excludes the
    reserve), with positive budgets and a nonnegative reserve; a pre-B3 GB record is refused.
    """

    model_config = ConfigDict(extra="forbid", frozen=True, hide_input_in_errors=True)

    backend: Literal["flux2_klein_native_mask", "qwen_image_2_1"]
    vram_budget_bytes: StrictInt
    vram_reserve_bytes: StrictInt
    ram_budget_bytes: StrictInt
    weellm_prefetch: StrictBool
    weellm_cache_to_ram: StrictBool

    @model_validator(mode="after")
    def validate_budget(self) -> ManagedListenerBudget:
        if self.vram_budget_bytes < 1 or self.vram_reserve_bytes < 0 or self.ram_budget_bytes < 1:
            raise ValueError("listener memory budget is outside its supported range")
        return self


def managed_listener_budget(local: Any) -> ManagedListenerBudget | None:
    """Return a managed WeeLLM listener's budgets, or None for any other backend."""

    backend = getattr(local, "backend", None)
    if backend not in WEELLM_EDITOR_BACKENDS:
        return None
    return ManagedListenerBudget(
        backend=backend,
        vram_budget_bytes=local.vram_budget_bytes,
        vram_reserve_bytes=local.resources.gpu_reserve_bytes,
        ram_budget_bytes=local.resources.ram_budget_bytes,
        weellm_prefetch=local.weellm_prefetch,
        weellm_cache_to_ram=local.weellm_cache_to_ram,
    )


class OpenAIImagesEditCapabilityEvidence(BaseModel):
    """Reviewed exercised behavior bound to one endpoint, model and capability profile."""

    reference_manifest_required: StrictBool
    model_config = ConfigDict(extra="forbid", frozen=True, hide_input_in_errors=True)

    # A wire identifier: families register the revisions they may carry (``PromptFamily``).
    evidence_revision: Annotated[str, Field(pattern=r"^openai_images_edit_probe_v[0-9]{1,3}$")]
    report_sha256: Sha256Digest
    protocol: Literal["openai_images_edit"]
    protocol_revision: Literal["openai-3.13.0"]
    endpoint_route: Literal["/images/edits"]
    base_url: str
    data_boundary: DataBoundary
    model: RegistryId
    model_variant: ModelVariant
    provider_id: RegistryId
    capability_id: RegistryId
    backend_id: RegistryId
    model_revision: RegistryId
    runtime_id: RegistryId
    runtime_revision: RegistryId
    mask_transport: MaskTransport
    mask_encoding: MaskEncoding
    extension_fields_tested: frozenset[ExtensionField]
    source_size_multiple: StrictInt
    qualification_kind: QualificationKind
    production_qualified: StrictBool
    reference_support: ReferenceSupport
    max_reference_images: StrictInt
    canvas_modes: frozenset[CanvasMode] = Field(min_length=1)
    fixed_output_size: ImageSize | None
    cancellation: CancellationSupport
    idempotency: IdempotencySupport
    concurrency_mode: ConcurrencyMode
    output_format: OutputFormat
    source_edit_tested: StrictBool
    base64_output_tested: StrictBool
    model_identity_verified: StrictBool
    mask_empty_full_partial_tested: StrictBool
    mask_source_canvas_tested: StrictBool
    observed_reference_images: StrictInt
    observed_concurrent_requests: StrictInt
    # True only for capacity-one evidence: a concurrent second request was refused with
    # HTTP 429 ``overloaded`` while the first was in flight (decision 56).
    capacity_rejection_observed: StrictBool
    # The projection that compiled the exercised reference edit's prompt; null when the
    # endpoint advertises no references (decision 54).
    reference_prompt_projection: PromptProjection | None
    prompt_projection: PromptProjection | None = None
    prompt_contract: PromptContract | None = None
    # R3-A1: the image tag convention the exercised prompt used; required by an evidence revision
    # whose family rule says so and absent from every earlier one, so historical evidence keeps
    # its exact bytes.
    reference_tag_style: ReferenceTagStyle | None = None
    # Protocol-bound test-mode provenance (R2 B3): set only by the loopback test qualifier to
    # the security schema its sibling report binds. Every normal evidence file omits it, so
    # historical evidence keeps its exact bytes; a normal consumer refuses a file that names
    # it and a test-mode consumer refuses one that does not (images_edit_served_evidence).
    loopback_test_security_schema: Literal["images_edit_loopback_security_v1"] | None = None
    # Required key: the budgets of a managed WeeLLM listener, null for any other runtime.
    managed_listener_budget: ManagedListenerBudget | None

    @field_validator("base_url")
    @classmethod
    def normalize_base_url(cls, value: str) -> str:
        return validate_base_url(value, allow_remote_endpoint=True)

    @model_validator(mode="before")
    @classmethod
    def read_legacy_prompt_keys(cls, value: object) -> object:
        # Recorded evidence may still spell the retired per-family contract keys.
        return upgrade_legacy_prompt_contract_keys(value)

    @field_validator("prompt_projection", "reference_prompt_projection")
    @classmethod
    def projection_is_registered(cls, value: str | None) -> str | None:
        if value is not None and not projection_spec(value).route_selectable:
            raise ValueError("this prompt projection is retired for Images Edit evidence")
        return value

    @model_validator(mode="after")
    def validate_listener_budget(self) -> OpenAIImagesEditCapabilityEvidence:
        family = family_for_variant(self.model_variant)
        if family is not None and self.evidence_revision not in (
            family.contractless_evidence_revisions
        ):
            # The family row names the revisions it may carry, the projection each requires and
            # whether the revision records the reference tag style.
            rule = family.evidence_revisions.get(self.evidence_revision)
            if rule is None:
                raise ValueError("evidence_revision does not fit the model family")
            contract = self.prompt_contract
            if (
                contract is None
                or contract.model_family != family.model_family
                or self.prompt_projection is None
                or (rule.projection is not None and self.prompt_projection != rule.projection)
            ):
                raise ValueError("this evidence revision requires the exact family prompt contract")
            if rule.tag_style != (self.reference_tag_style is not None):
                raise ValueError(
                    "only the evidence revisions that say so name a reference tag style"
                )
            if family.check_runtime is not None:
                family.check_runtime(
                    contract,
                    self.model,
                    self.runtime_revision,
                    self.runtime_id,
                    self.provider_id,
                )
        elif self.evidence_revision == "openai_images_edit_probe_v5":
            if self.prompt_projection is None:
                raise ValueError("v5 Images Edit evidence must name the exercised projection")
            if self.prompt_contract is not None or self.reference_tag_style is not None:
                raise ValueError("this evidence cannot claim a tokenizer-bound prompt contract")
        elif (
            self.evidence_revision != "openai_images_edit_probe_v4"
            or self.prompt_projection is not None
            or self.prompt_contract is not None
            or self.reference_tag_style is not None
        ):
            raise ValueError("v4 Images Edit evidence cannot claim the new prompt contract")
        prefix, separator, _ = self.runtime_revision.partition(":")
        weellm = bool(separator) and prefix.casefold() == WEELLM_RUNTIME_LABEL_PREFIX
        budget = self.managed_listener_budget
        if weellm != (budget is not None):
            raise ValueError("a WeeLLM runtime label requires the listener budget, and only it")
        if budget is not None and (
            budget.backend != self.backend_id or self.data_boundary != "self_hosted"
        ):
            raise ValueError("listener budget belongs to another backend or data boundary")
        return self

    @model_validator(mode="after")
    def validate_exercised_behavior(self) -> OpenAIImagesEditCapabilityEvidence:
        if self.mask_transport not in {MaskTransport.NONE, MaskTransport.NATIVE_MASK}:
            raise ValueError("OpenAI Images Edit evidence supports none or native-mask transport")
        if (self.mask_encoding == "none") != (self.mask_transport is MaskTransport.NONE):
            raise ValueError("mask encoding disagrees with the exercised mask transport")
        if self.source_size_multiple < 1:
            raise ValueError("source_size_multiple is below its supported minimum 1")
        if self.production_qualified and (
            self.qualification_kind != "live_endpoint" or self.data_boundary != "self_hosted"
        ):
            raise ValueError(
                "production qualification requires a live self-hosted endpoint qualification"
            )
        if self.model_variant == "operator-declared" and self.data_boundary != "third_party":
            raise ValueError("self-hosted evidence must name a catalogued model variant")
        if not self.source_edit_tested or not self.base64_output_tested:
            raise ValueError("capability evidence requires an exercised base64 source edit")
        if not self.model_identity_verified:
            raise ValueError("capability evidence must bind the exercised model identity")
        if self.mask_transport is MaskTransport.NATIVE_MASK:
            if not self.mask_empty_full_partial_tested or not self.mask_source_canvas_tested:
                raise ValueError("native-mask evidence requires source-canvas control tests")
        elif self.mask_empty_full_partial_tested or self.mask_source_canvas_tested:
            raise ValueError("mask observations require a native-mask profile")
        # The reference count is the profile value; no source ceiling (decision 315).
        if self.max_reference_images < 0:
            raise ValueError("max_reference_images is outside its finite supported range")
        if self.observed_reference_images < 0:
            raise ValueError("observed_reference_images is outside its finite supported range")
        if self.reference_support is ReferenceSupport.NONE:
            if self.max_reference_images != 0 or self.observed_reference_images != 0:
                raise ValueError("reference-free evidence requires zero reference limits")
        elif self.reference_support is ReferenceSupport.SINGLE:
            if self.max_reference_images != 1 or self.observed_reference_images < 1:
                raise ValueError("single-reference evidence requires one exercised reference")
        elif self.max_reference_images < 2 or (
            self.observed_reference_images < self.max_reference_images
        ):
            raise ValueError("multiple-reference evidence must exercise the advertised limit")
        if self.cancellation is not CancellationSupport.NONE:
            raise ValueError("OpenAI Images Edit transport does not advertise cancellation")
        if self.idempotency is not IdempotencySupport.NONE:
            raise ValueError("OpenAI Images Edit transport does not send an idempotency key")
        if self.concurrency_mode is ConcurrencyMode.CAPACITY_ONE:
            if self.observed_concurrent_requests != 1 or not self.capacity_rejection_observed:
                raise ValueError("capacity-one evidence requires one request and a 429 refusal")
        elif (
            self.concurrency_mode is not ConcurrencyMode.REQUEST_OVERLAP
            or self.observed_concurrent_requests < 2
            or self.capacity_rejection_observed
        ):
            raise ValueError("OpenAI Images Edit requires exercised request overlap")
        # R3-A1: only a position-indexed projection may carry references. Historical v6
        # Qwen reference evidence (V06 text) no longer parses and must be requalified.
        if self.max_reference_images == 0:
            expected_projection: str | None = None
        else:
            expected_projection = self.prompt_projection
            family = family_for_variant(self.model_variant)
            if (
                expected_projection is None
                and family is not None
                and self.evidence_revision in family.contractless_evidence_revisions
            ):
                # Historical evidence names only the reference projection it exercised.
                expected_projection = self.reference_prompt_projection
            spec = None if expected_projection is None else projection_spec(expected_projection)
            if spec is None or spec.model_family is None or spec.references == "forbidden":
                raise ValueError("this model variant has no indexed reference prompt projection")
        if self.reference_prompt_projection != expected_projection:
            raise ValueError("reference prompt projection does not fit the exercised endpoint")
        if CanvasMode.FIXED_SIZE in self.canvas_modes:
            if self.fixed_output_size is None:
                raise ValueError("fixed-size evidence requires its exercised geometry")
        elif self.fixed_output_size is not None:
            raise ValueError("fixed output geometry requires fixed-size evidence")
        return self


class OpenAIImagesEditConfig(BaseModel):
    """Explicit operational settings for one external Images Edit endpoint."""

    model_config = ConfigDict(
        extra="forbid",
        frozen=True,
        hide_input_in_errors=True,
        allow_inf_nan=False,
        arbitrary_types_allowed=True,
    )

    protocol: Literal["openai_images_edit"]
    edit_source_orientation: EditSourceOrientation
    reference_transfer: EditorReferenceTransferSettings | None
    reference_manifest_required: StrictBool
    protocol_revision: Literal["openai-3.13.0"]
    endpoint_route: Literal["/images/edits"]
    base_url: str
    data_boundary: DataBoundary
    model: RegistryId
    model_variant: ModelVariant
    provider_id: RegistryId
    runtime_id: RegistryId
    runtime_revision: RegistryId
    mask_encoding: MaskEncoding
    extension_fields: frozenset[ExtensionField]
    # How the reviewed request becomes the ``prompt`` field (R2 WP12-A2).
    prompt_projection: PromptProjection
    prompt_contract: PromptContract | None = None
    # R3-A1: the Qwen route's image tag convention; required for Qwen, None otherwise.
    reference_tag_style: ReferenceTagStyle | None = None
    source_size_multiple: StrictInt
    production_qualification: ProductionQualification
    output_format: OutputFormat
    fixed_output_size: ImageSize | None
    max_reference_images: StrictInt
    # Decision 55: the largest reference the client sends. Required, with no default
    # (WP12-B2c, QA P3-3): a FLUX.2 Klein reference route sets it, every other route None.
    reference_max_pixels: StrictInt | None
    # Decision 447: required, with no default; a value exactly where the cap is set.
    reference_size_policy: ReferenceSizePolicy | None
    # Decision 349: explicit null refuses an oversized reference instead of shrinking it.
    # The required key stays in dumps so a serialized profile remains reconstructable.
    reference_long_side: StrictInt | None = Field(ge=1)
    reference_max_aspect_error: StrictFloat
    # Decision 63: the largest raw reference admitted and decoded before that downscale;
    # set exactly where ``reference_max_pixels`` is.
    max_raw_reference_pixels: StrictInt | None
    max_concurrent_requests: StrictInt
    request_timeout_seconds: StrictFloat
    max_input_image_bytes: StrictInt
    max_total_input_bytes: StrictInt
    max_input_pixels: StrictInt
    max_response_bytes: StrictInt
    max_candidate_bytes: StrictInt
    max_output_pixels: StrictInt
    max_prompt_characters: StrictInt
    transport_retries: StrictInt
    backend_extension_policy: Literal["forbid"]
    capability_evidence: OpenAIImagesEditCapabilityEvidence
    # Resolved, preflighted CA bundle of the binding (``tls_ca_bundle_file``); None
    # keeps the default trust store.
    tls_ca_bundle: Path | None = None
    # Runtime-loaded admin CSV glossary when configured, excluded from serialized config dumps.
    glossary: Annotated[
        CompiledGlossary | None, PlainValidator(require_optional_compiled_glossary)
    ] = Field(default=None, exclude=True)
    # Derived by composition, never read from a profile (R2 WP12-B2d, QA P3-2): True only
    # when ``config.managed_flux_listener_serves`` finds this profile's managed FLUX.2
    # Klein listener behind ``base_url``. Safety-bound default: False keeps the client-side
    # token guard on every FLUX.2 Klein route, whatever its ``runtime_id``.
    served_by_managed_flux_listener: StrictBool = False

    @field_validator("base_url")
    @classmethod
    def normalize_base_url(cls, value: str) -> str:
        return validate_base_url(value, allow_remote_endpoint=True)

    @model_validator(mode="after")
    def validate_tls_ca_bundle(self) -> OpenAIImagesEditConfig:
        require_https_for_bundle(self.tls_ca_bundle, self.base_url, "OpenAI Images Edit")
        return self

    @model_validator(mode="after")
    def validate_operational_bounds(self) -> OpenAIImagesEditConfig:
        # The reference count is the profile value; no source ceiling (decision 315).
        if self.max_reference_images < 0:
            raise ValueError("max_reference_images is outside its finite supported range")
        integer_floors = {
            "max_concurrent_requests": (self.max_concurrent_requests, 1),
            "max_input_image_bytes": (self.max_input_image_bytes, 1),
            "max_total_input_bytes": (self.max_total_input_bytes, 1),
            "max_input_pixels": (self.max_input_pixels, 1),
            "max_response_bytes": (self.max_response_bytes, 1),
            "max_candidate_bytes": (self.max_candidate_bytes, 1),
            "max_output_pixels": (self.max_output_pixels, 1),
            "max_prompt_characters": (self.max_prompt_characters, 1),
        }
        for name, (value, lower) in integer_floors.items():
            if value < lower:
                raise ValueError(f"{name} is below its supported minimum {lower}")
        if self.max_total_input_bytes < self.max_input_image_bytes:
            raise ValueError("total input budget cannot be smaller than the per-image budget")
        if (self.reference_transfer is not None) != (self.data_boundary == "third_party"):
            raise ValueError("reference_transfer must be configured exactly for a hosted editor")
        if self.reference_transfer is not None:
            self.reference_transfer.check_destination(
                image_bytes=self.max_input_image_bytes,
                set_bytes=self.max_total_input_bytes,
                pixels=self.max_input_pixels,
            )
        if not math.isfinite(self.request_timeout_seconds) or self.request_timeout_seconds <= 0.0:
            raise ValueError("request_timeout_seconds must be finite and positive")
        # The profile's ``transport_retries``: the SDK's ``max_retries`` (decision 369).
        if type(self.transport_retries) is not int or self.transport_retries < 0:
            raise ValueError("transport_retries must be a non-negative integer")
        # Safety-bound, as in the profile: an ambiguous paid third-party call is never re-sent.
        if self.data_boundary == "third_party" and self.transport_retries > 0:
            raise ValueError("a third-party Images Edit binding cannot set transport_retries")
        if self.source_size_multiple < 1:
            raise ValueError("source_size_multiple is below its supported minimum 1")
        if not math.isfinite(self.reference_max_aspect_error) or not (
            0 < self.reference_max_aspect_error < 1
        ):
            raise ValueError("reference_max_aspect_error must be finite and in (0, 1)")
        if self.max_input_pixels < self.source_size_multiple**2:
            raise ValueError("input pixel budget cannot admit one source size multiple")
        if self.fixed_output_size is not None:
            pixels = self.fixed_output_size.width * self.fixed_output_size.height
            if pixels > self.max_output_pixels:
                raise ValueError("fixed output size exceeds the configured pixel bound")

        if not self.extension_fields.issubset(OPENAI_IMAGES_EXTENSION_FIELDS):
            raise ValueError("extension field is not a supported Images Edit extension")
        if (self.model_variant == "sdxl-inpaint-0.1") != (self.prompt_projection == "sdxl_clip_v1"):
            raise ValueError("Images Edit prompt projection does not fit the model variant")
        flux_reference_route = (
            self.model_variant in FLUX_IMAGES_MODEL_VARIANTS and self.max_reference_images >= 1
        )
        validate_route_prompt_binding(
            model_variant=self.model_variant,
            model=self.model,
            provider_id=self.provider_id,
            runtime_id=self.runtime_id,
            runtime_revision=self.runtime_revision,
            source_size_multiple=self.source_size_multiple,
            max_reference_images=self.max_reference_images,
            prompt_contract=self.prompt_contract,
            prompt_projection=self.prompt_projection,
            reference_tag_style=self.reference_tag_style,
        )
        # Exactly a FLUX.2 Klein reference route carries a cap (WP12-B2c, QA P3-3), and
        # its raw-reference ceiling (decision 63) lies between that cap and the parser bound.
        if (self.reference_max_pixels is None) == flux_reference_route or (
            self.reference_max_pixels is not None
            and not self.source_size_multiple**2
            <= self.reference_max_pixels
            <= min(FLUX_REFERENCE_MAX_PIXELS, self.max_input_pixels)
        ):
            raise ValueError("reference pixel cap does not fit the Images Edit route")
        if (self.reference_size_policy is None) != (self.reference_max_pixels is None):
            raise ValueError("reference size policy does not fit the Images Edit route")
        if self.reference_long_side is not None and (
            self.reference_max_pixels is None
            or self.reference_long_side < self.source_size_multiple
        ):
            raise ValueError("reference long side does not fit the Images Edit route")
        if (self.max_raw_reference_pixels is None) != (self.reference_max_pixels is None) or (
            self.max_raw_reference_pixels is not None
            and self.reference_max_pixels is not None
            and not self.reference_max_pixels <= self.max_raw_reference_pixels
        ):
            raise ValueError("raw reference ceiling does not fit the Images Edit route")

        evidence = self.capability_evidence
        identity = (
            evidence.protocol == self.protocol
            and evidence.protocol_revision == self.protocol_revision
            and evidence.endpoint_route == self.endpoint_route
            and evidence.base_url == self.base_url
            and evidence.data_boundary == self.data_boundary
            and evidence.model == self.model
            and evidence.model_variant == self.model_variant
            and evidence.provider_id == self.provider_id
            and evidence.runtime_id == self.runtime_id
            and evidence.runtime_revision == self.runtime_revision
            and evidence.reference_manifest_required == self.reference_manifest_required
            and evidence.output_format == self.output_format
            and evidence.max_reference_images == self.max_reference_images
            and evidence.fixed_output_size == self.fixed_output_size
            and evidence.source_size_multiple == self.source_size_multiple
        )
        if not identity:
            raise ValueError("capability evidence belongs to another endpoint profile")
        if evidence.mask_encoding != self.mask_encoding:
            raise ValueError("configured mask encoding disagrees with capability evidence")
        if not self.extension_fields.issubset(evidence.extension_fields_tested):
            raise ValueError("configured extension field lacks capability evidence")
        if (self.production_qualification == "live_endpoint") != evidence.production_qualified:
            raise ValueError("production qualification disagrees with capability evidence")
        if evidence.observed_concurrent_requests < self.max_concurrent_requests:
            raise ValueError("configured concurrency exceeds observed capability evidence")
        if (self.max_concurrent_requests == 1) != (
            evidence.concurrency_mode is ConcurrencyMode.CAPACITY_ONE
        ):
            raise ValueError("configured concurrency disagrees with capability evidence")
        expected_projection = None if self.max_reference_images == 0 else self.prompt_projection
        if evidence.reference_prompt_projection != expected_projection:
            raise ValueError("configured prompt projection lacks capability evidence")
        family = family_for_variant(self.model_variant)
        if family is not None and (
            evidence.evidence_revision != family.current_evidence_revision
            or evidence.prompt_projection != self.prompt_projection
            or evidence.prompt_contract != self.prompt_contract
            or evidence.reference_tag_style != self.reference_tag_style
        ):
            raise ValueError("prompt contract differs from listener capability evidence")
        if self.served_by_managed_flux_listener and (
            self.model_variant not in FLUX_IMAGES_MODEL_VARIANTS
            or self.runtime_id != PROJECT_EDITOR_RUNTIME_ID
            or self.data_boundary != "self_hosted"
        ):
            raise ValueError("only a self-hosted FLUX.2 Klein editor-serve route is managed")
        return self

    @property
    def requires_prompt_token_guard(self) -> bool:
        """Every FLUX route counts before transport, including managed listeners."""

        return family_for_variant(self.model_variant) is not None


def compile_images_edit_instruction(
    request: EditRequest,
    *,
    projection: str,
    reference_tag_style: str | None,
    glossary: CompiledGlossary | None = None,
) -> CompiledEditorInstruction:
    """Compile the exact ``prompt`` an Images Edit route sends, as its bound instruction.

    R3-A1: the compiled text, its hash and its ordered image manifest are what the route
    records and what it sends; no adapter projects other text afterwards. A projection
    without an indexed reference form refuses a request that carries references.
    """

    if projection == "qwen_image_indexed_v1":
        return compile_qwen_indexed_instruction(
            request, reference_tag_style=reference_tag_style, glossary=glossary
        )
    if reference_tag_style is not None:
        raise ReferencePromptError(
            "reference_tag_style_invalid", "only a Qwen projection takes a reference tag style"
        )
    if projection == "flux_reference_compact_v2":
        return compile_flux_reference_edit_instruction(request, glossary=glossary)
    if projection == "flux_correction_compact_v1":
        return compile_flux_correction_edit_instruction(request, glossary=glossary)
    if projection == "sdxl_clip_v1":
        return compile_sdxl_clip_instruction(request, glossary=glossary)
    if projection == "edit_instruction_v06":
        if request.references:
            raise ReferencePromptError(
                "prompt_reference_form_unavailable", "the V06 instruction has no indexed form"
            )
        return compile_edit_instruction(request, glossary=glossary)
    raise ReferencePromptError("prompt_projection_unknown", "Images Edit projection is unknown")


def _validated_token_counter(
    config: OpenAIImagesEditConfig, counter: PromptBudgetCounter | None
) -> PromptBudgetCounter | None:
    """Require exactly the route's approved token counter, or none (decision 64)."""

    if not config.requires_prompt_token_guard:
        if counter is not None:
            raise ValueError("this Images Edit route counts no prompt tokens")
        return None
    if not counter_matches(counter, config.prompt_contract, config.model_variant):
        raise PromptCounterSetupError(
            "this Images Edit route requires its approved prompt token counter"
        )
    return counter


class AsyncImagesEditTransport(Protocol):
    """Injectable seam matching the supported OpenAI async Images Edit shape."""

    async def edit_image(
        self,
        *,
        images: Sequence[MultipartFile],
        prompt: str,
        mask: MultipartFile | None,
        model: str,
        output_format: OutputFormat,
        size: str,
        timeout_seconds: float,
        extension_fields: Mapping[str, ExtensionValue],
    ) -> Any: ...

    async def close(self) -> None: ...


class ImagesEditTransport(Protocol):
    """Injectable seam matching the supported OpenAI synchronous edit shape."""

    def edit_image(
        self,
        *,
        images: Sequence[MultipartFile],
        prompt: str,
        mask: MultipartFile | None,
        model: str,
        output_format: OutputFormat,
        size: str,
        timeout_seconds: float,
        extension_fields: Mapping[str, ExtensionValue],
    ) -> Any: ...

    def close(self) -> None: ...


class _OfficialImagesEditTransport:
    """OpenAI 3.13.0 synchronous transport with unsafe HTTP behavior disabled."""

    def __init__(
        self,
        config: OpenAIImagesEditConfig,
        credential_provider: CredentialProvider,
    ) -> None:
        import openai
        from openai import DefaultHttpxClient, OpenAI

        if openai.__version__ != "3.13.0":
            raise RuntimeError("installed OpenAI SDK revision does not match configuration")
        reject_ambient_openai_configuration()

        self._client: Any = OpenAI(
            api_key=_load_validated_credential(credential_provider),
            admin_api_key="",
            organization="",
            project="",
            webhook_secret="",
            base_url=config.base_url,
            timeout=bounded_wait(config.request_timeout_seconds),
            max_retries=config.transport_retries,
            default_headers={},
            default_query={},
            http_client=DefaultHttpxClient(
                follow_redirects=False,
                trust_env=False,
                verify=client_verify(config.tls_ca_bundle),
            ),
        )

    def edit_image(
        self,
        *,
        images: Sequence[MultipartFile],
        prompt: str,
        mask: MultipartFile | None,
        model: str,
        output_format: OutputFormat,
        size: str,
        timeout_seconds: float,
        extension_fields: Mapping[str, ExtensionValue],
    ) -> Any:
        kwargs: dict[str, Any] = {
            "image": images if isinstance(images, list) else list(images),
            "prompt": prompt,
            "model": model,
            "n": 1,
            "output_format": output_format,
            "response_format": "b64_json",
            "size": size,
            "stream": False,
            "timeout": timeout_seconds,
        }
        if mask is not None:
            kwargs["mask"] = mask
        if extension_fields:
            kwargs["extra_body"] = _extension_body(extension_fields)
        return self._client.images.edit(**kwargs)

    def close(self) -> None:
        self._client.close()


class _OfficialAsyncImagesEditTransport:
    """OpenAI 3.13.0 transport with redirects and ambient proxying disabled; the SDK retries
    only the profile's ``transport_retries`` times."""

    def __init__(
        self,
        config: OpenAIImagesEditConfig,
        credential_provider: CredentialProvider,
    ) -> None:
        import openai
        from openai import AsyncOpenAI, DefaultAsyncHttpxClient

        if openai.__version__ != "3.13.0":
            raise RuntimeError("installed OpenAI SDK revision does not match configuration")
        reject_ambient_openai_configuration()

        self._client: Any = AsyncOpenAI(
            api_key=_load_validated_credential(credential_provider),
            admin_api_key="",
            organization="",
            project="",
            webhook_secret="",
            base_url=config.base_url,
            timeout=bounded_wait(config.request_timeout_seconds),
            max_retries=config.transport_retries,
            default_headers={},
            default_query={},
            http_client=DefaultAsyncHttpxClient(
                follow_redirects=False,
                trust_env=False,
                verify=client_verify(config.tls_ca_bundle),
            ),
        )

    async def edit_image(
        self,
        *,
        images: Sequence[MultipartFile],
        prompt: str,
        mask: MultipartFile | None,
        model: str,
        output_format: OutputFormat,
        size: str,
        timeout_seconds: float,
        extension_fields: Mapping[str, ExtensionValue],
    ) -> Any:
        kwargs: dict[str, Any] = {
            "image": images if isinstance(images, list) else list(images),
            "prompt": prompt,
            "model": model,
            "n": 1,
            "output_format": output_format,
            "response_format": "b64_json",
            "size": size,
            "stream": False,
            "timeout": timeout_seconds,
        }
        if mask is not None:
            kwargs["mask"] = mask
        if extension_fields:
            kwargs["extra_body"] = _extension_body(extension_fields)
        return await self._client.images.edit(**kwargs)

    async def close(self) -> None:
        await self._client.close()


class AsyncOpenAIImagesEditorAdapter:
    """Execute one evidence-bound Images Edit request and retain its raw candidate."""

    def __init__(
        self,
        config: OpenAIImagesEditConfig,
        credential_provider: CredentialProvider,
        *,
        transport: AsyncImagesEditTransport | None = None,
        prompt_token_counter: PromptBudgetCounter | None = None,
    ) -> None:
        if not isinstance(config, OpenAIImagesEditConfig):
            raise TypeError("config must be OpenAIImagesEditConfig")
        if not callable(credential_provider):
            raise TypeError("credential_provider must be callable")
        self._config = config
        self._prompt_token_counter = _validated_token_counter(config, prompt_token_counter)
        self._transport = transport or _OfficialAsyncImagesEditTransport(
            config,
            credential_provider,
        )
        self._closed = False
        self._transport_closed = False
        self._active_requests = 0
        self._idle = asyncio.Event()
        self._idle.set()
        self._close_lock = asyncio.Lock()
        self._close_task: asyncio.Task[None] | None = None
        self._detached_operations: set[OwnedOperation] = set()
        self._operations = OperationGroup()

    def __repr__(self) -> str:
        return (
            "OpenAIImagesEditorAdapter("
            f"protocol={self._config.protocol!r}, model={self._config.model!r}, "
            f"capability_id={self._config.capability_evidence.capability_id!r})"
        )

    async def close(self) -> None:
        # Revoke release admission for every in-flight operation before any drain;
        # explicit-input work completes as before (A7 fix, Sol F1).
        self._operations.begin_close()
        self._closed = True
        async with self._close_lock:
            if self._transport_closed:
                return
            if self._close_task is None or self._close_task.done():
                self._close_task = asyncio.create_task(self._close_transport_when_idle())
            close_task = self._close_task
        await asyncio.shield(close_task)

    async def _close_transport_when_idle(self) -> None:
        await self._idle.wait()
        if not self._transport_closed:
            try:
                await self._transport.close()
            except asyncio.CancelledError:
                raise
            except Exception:
                raise OpenAIImagesLifecycleError(
                    "Images Edit transport could not be closed."
                ) from None
            self._transport_closed = True

    async def __aenter__(self) -> AsyncOpenAIImagesEditorAdapter:
        return self

    async def __aexit__(self, *_: object) -> None:
        await self.close()

    async def edit(
        self,
        request: EditRequest,
        instruction: CompiledEditorInstruction,
    ) -> EditorResult:
        """Send only reviewed multipart fields and validate one inline candidate."""

        if not isinstance(request, EditRequest):
            raise TypeError("request must be an EditRequest")
        if not isinstance(instruction, CompiledEditorInstruction):
            return _failed(request, EditorResultStatus.FAILED, "openai_images_instruction_invalid")
        # One admission covers the whole operation: preflight, transport and parsing.
        with self._operations.operation():
            return await self._admitted_edit(request, instruction)

    async def _admitted_edit(
        self,
        request: EditRequest,
        instruction: CompiledEditorInstruction,
    ) -> EditorResult:
        if self._closed:
            return _failed(request, EditorResultStatus.FAILED, "openai_images_client_closed")
        if self._active_requests >= self._config.max_concurrent_requests:
            return _failed(request, EditorResultStatus.FAILED, "openai_images_overloaded")
        self._active_requests += 1
        self._idle.clear()
        release_here = True
        transport_task: AdmittedTask[Any] | None = None
        try:
            preflight_future = submit_ephemeral_cpu_work(
                self._prepare_request,
                request,
                instruction,
            )
            try:
                # The owner blocks on an admission-bound waiter: a cancellation revokes
                # the worker's admission inside Task.cancel, before any drain (R2-F1).
                prepared = await preflight_future
            except asyncio.CancelledError:
                release_here = False
                self._detach_operation(preflight_future, cancel=False)
                raise
            except Exception as error:
                if is_release_refusal(error):
                    raise
                return _failed(
                    request,
                    EditorResultStatus.FAILED,
                    "openai_images_input_invalid",
                )
            if isinstance(prepared, str):
                return _failed(request, _rejection_status(prepared), prepared)

            output_size = prepared.output_size
            transport_task = admit_task(
                self._invoke_transport(
                    request,
                    prepared.source_orientation,
                    images=prepared.images,
                    prompt=prepared.prompt,
                    mask=prepared.mask,
                    model=self._config.model,
                    output_format=self._config.output_format,
                    size=f"{output_size.width}x{output_size.height}",
                    timeout_seconds=self._config.request_timeout_seconds,
                    extension_fields=prepared.extension_fields,
                )
            )
            try:
                # The transport phase runs under its own child admission; the owner's
                # cancellation or the lapsed timeout revokes it synchronously.
                done = await transport_task.wait(bounded_wait(self._config.request_timeout_seconds))
            except asyncio.CancelledError:
                if not transport_task.done():
                    release_here = False
                    self._detach_operation(transport_task, cancel=True)
                else:
                    with suppress(asyncio.CancelledError, Exception):
                        transport_task.result()
                raise
            if not done:
                release_here = False
                self._detach_operation(transport_task, cancel=True)
                return _failed(
                    request,
                    EditorResultStatus.TIMED_OUT,
                    "openai_images_timeout_ambiguous",
                )
            try:
                response, reference_transfers = transport_task.result()
            except asyncio.CancelledError:
                raise
            except Exception as error:
                if is_release_refusal(error):
                    raise
                return _transport_failure(request, error)
            try:
                response_future = submit_ephemeral_cpu_work(
                    self._parse_response,
                    request,
                    response,
                    output_size=output_size,
                    source_orientation=prepared.source_orientation,
                    reference_transfers=reference_transfers,
                )
                try:
                    return await response_future
                except asyncio.CancelledError:
                    release_here = False
                    self._detach_operation(response_future, cancel=False)
                    raise
            except _ResponseTooLargeError:
                return _failed(
                    request,
                    EditorResultStatus.FAILED,
                    "openai_images_response_too_large",
                )
            except Exception:
                return _failed(
                    request,
                    EditorResultStatus.FAILED,
                    "openai_images_response_invalid",
                )
        finally:
            if release_here:
                self._release_active_request()

    def _detach_operation(self, operation: OwnedOperation, *, cancel: bool) -> None:
        self._detached_operations.add(operation)
        operation.add_done_callback(self._finish_detached_operation)
        if cancel:
            operation.cancel()

    def _finish_detached_operation(self, operation: OwnedOperation) -> None:
        self._detached_operations.discard(operation)
        with suppress(asyncio.CancelledError, Exception):
            operation.result()
        self._release_active_request()

    def _release_active_request(self) -> None:
        self._active_requests -= 1
        if self._active_requests == 0:
            self._idle.set()

    async def _invoke_transport(
        self, request: EditRequest, source_orientation: SourceOrientationRecord, **kwargs: Any
    ) -> tuple[Any, tuple[ImageTransferRecord, ...]]:
        # The complete keyword plan passes the release gate as one unit; the gate owns
        # the resolved containers and clears them after the invocation settles.
        if any(isinstance(part[1], ReferenceWireValue) for part in kwargs["images"]):
            kwargs["images"] = list(kwargs["images"])

        async def invoke(wire: dict[str, Any]) -> tuple[Any, tuple[ImageTransferRecord, ...]]:
            transfers: tuple[ImageTransferRecord, ...] = ()
            if self._config.reference_transfer is not None and request.references:
                wire, transfers = await run_non_abandonable_thread(
                    _fit_multipart_references,
                    self._config,
                    self._prompt_token_counter,
                    source_orientation.sent_size,
                    request,
                    wire,
                )
                validate_transport_release(lambda: _require_hosted_reference_plan(request))
            pending = self._transport.edit_image(**wire)
            try:
                return await pending, transfers
            finally:
                _clear_released_images(wire)
                observe_edit_dispatch(
                    request.references,
                    source_sha256=request.source.descriptor.sha256,
                    source_orientation=source_orientation,
                    reference_transfers=transfers,
                )

        hosted_refs = self._config.reference_transfer is not None and bool(request.references)
        return await release_to_transport_async(
            kwargs, invoke, final_admission_in_callback=hosted_refs
        )

    def _prepare_request(
        self,
        request: EditRequest,
        instruction: CompiledEditorInstruction,
    ) -> _PreparedEdit | str:
        """Return the exact multipart plan, or one fixed rejection code before transport."""

        validate_edit_reference_plan(request.references, EDIT_REFERENCE_PLAN.get(), exact=True)
        hosted_transfer = self._config.reference_transfer
        if hosted_transfer is not None and request.references:
            _require_hosted_reference_plan(request)
            if sum(_input_byte_count(item.image) for item in request.references) > (
                hosted_transfer.max_original_bytes
            ):
                return "openai_images_input_too_large"
        evidence = self._config.capability_evidence
        capabilities = request.capabilities
        contract = self._config.prompt_contract
        if contract is not None and contract.condition_size_policy != "runtime_default":
            try:
                require_supported_condition_transport(
                    self._config.runtime_id,
                    self._config.provider_id,
                    contract.condition_size_policy,
                )
            except ValueError:
                return "condition_size_policy_unqualified"
            if self._config.runtime_revision != QWEN_PROMPT_RUNTIME_REVISION:
                return "condition_size_policy_unqualified"
            if contract.condition_size_policy == "match_condition":
                return "condition_output_size_mismatch"
        if capabilities.provider_id != self._config.provider_id:
            return "openai_images_provider_mismatch"
        if capabilities.model_id != self._config.model:
            return "openai_images_model_mismatch"
        if not _capability_identity_matches(capabilities, evidence):
            return "openai_images_capability_mismatch"
        if (
            self._config.mask_encoding == "none"
            and request.selected_mask_transport is MaskTransport.NATIVE_MASK
        ):
            return "openai_images_native_mask_unsupported"
        if request.selected_mask_transport is not evidence.mask_transport:
            return "openai_images_mask_profile_mismatch"
        if request.selected_mask_transport not in {MaskTransport.NONE, MaskTransport.NATIVE_MASK}:
            return "openai_images_mask_transport_unsupported"
        if (
            request.selected_mask_transport is MaskTransport.NATIVE_MASK
            and request.native_mask is None
        ):
            return "openai_images_native_mask_required"
        if (
            request.selected_mask_transport is MaskTransport.NONE
            and request.native_mask is not None
        ):
            return "openai_images_native_mask_forbidden"
        if request.region_guide is not None:
            return "openai_images_visual_guide_unsupported"
        if len(request.references) > self._config.max_reference_images:
            return "openai_images_reference_limit_exceeded"
        if request.canvas.mode not in evidence.canvas_modes:
            return "openai_images_canvas_unsupported"
        if request.preservation_mode is not PreservationMode.SEMANTIC:
            return "openai_images_pixel_exact_unsupported"
        extension_fields: dict[str, ExtensionValue] = {}
        if request.seed is not None:
            if "seed" not in self._config.extension_fields:
                return "openai_images_seed_not_allowed"
            extension_fields["seed"] = request.seed
        if request.strength is not None:
            if "strength" not in self._config.extension_fields:
                return "openai_images_strength_not_allowed"
            extension_fields["strength"] = request.strength
        if request.transport_prompt is not None:
            # A client never forwards a transport prompt it received; it projects its own.
            return "openai_images_instruction_invalid"
        try:
            # R3-A1: the bound instruction is the route's projection, so the text it
            # hashes is exactly the prompt sent below.
            expected = compile_images_edit_instruction(
                request,
                projection=self._config.prompt_projection,
                reference_tag_style=self._config.reference_tag_style,
                glossary=self._config.glossary,
            )
        except (TypeError, ValueError):
            return "openai_images_instruction_invalid"
        if expected != instruction:
            return "openai_images_instruction_invalid"
        prompt = instruction.text
        if len(prompt) > self._config.max_prompt_characters:
            return "openai_images_prompt_too_large"
        if len(request.source.data) > self._config.max_input_image_bytes:
            return "openai_images_input_too_large"
        try:
            source, orientation = prepare_editor_source(
                request,
                self._config.edit_source_orientation,
                max_image_pixels=self._config.max_input_pixels,
            )
        except EditSupportGeometryError:
            return "openai_images_mask_geometry_invalid"
        except (OSError, ValueError):
            return "openai_images_input_invalid"
        if any(side % self._config.source_size_multiple for side in orientation.sent_size):
            return "openai_images_source_geometry_unsupported"
        if hosted_transfer is None or not request.references:
            sizes = tuple(
                (ref.image.descriptor.size.width, ref.image.descriptor.size.height)
                for ref in request.references
            )
            refusal = _sent_media_refusal(
                self._config, self._prompt_token_counter, prompt, orientation.sent_size, sizes
            )
            if refusal is not None:
                return refusal
        input_images: list[ImagePayload | AutomaticReferenceImage] = [source]
        input_images.extend(reference.image for reference in request.references)
        if request.native_mask is not None:
            input_images.append(request.native_mask.image)
        fixed_images = input_images
        if hosted_transfer is not None:
            fixed_images = [source]
            if request.native_mask is not None:
                fixed_images.append(request.native_mask.image)
        if any(
            _input_byte_count(image) > self._config.max_input_image_bytes for image in fixed_images
        ):
            return "openai_images_input_too_large"
        try:
            for image in fixed_images:
                descriptor = image.descriptor
                if isinstance(image, AutomaticReferenceImage):
                    # The access layer verifies digest, size and header against the
                    # descriptor; only the configured pixel bound is this adapter's.
                    if (
                        descriptor.size.width * descriptor.size.height
                        > self._config.max_input_pixels
                    ):
                        raise ValueError("image pixel count exceeds its configured bound")
                    verify_material(image)
                    continue
                validate_encoded_image_header(
                    image.data,
                    expected_sha256=descriptor.sha256,
                    expected_width=descriptor.size.width,
                    expected_height=descriptor.size.height,
                    expected_media_type=descriptor.media_type.value,
                    max_image_pixels=self._config.max_input_pixels,
                )
            multipart_mask: MultipartFile | None = None
            if request.native_mask is not None:
                mask = request.native_mask.image.descriptor
                if mask.media_type is not ImageMediaType.PNG:
                    return "openai_images_mask_format_unsupported"
                if mask.size != request.source.descriptor.size:
                    return "openai_images_mask_geometry_invalid"
                encoded_mask = encode_route_mask(
                    request.native_mask.image.data,
                    encoding=self._config.mask_encoding,
                    width=mask.size.width,
                    height=mask.size.height,
                )
                if len(encoded_mask) > self._config.max_input_image_bytes:
                    return "openai_images_input_too_large"
                multipart_mask = (_mask_filename(), encoded_mask, ImageMediaType.PNG.value)
            output_size = self._output_size(request)
            if output_size.width * output_size.height > self._config.max_output_pixels:
                return "openai_images_canvas_unsupported"
        except (MaskValidationError, ValueError):
            return "openai_images_input_invalid"

        image_parts = tuple(
            _multipart_file(image, order=index)
            for index, image in enumerate(input_images[: 1 + len(request.references)])
        )
        total_bytes = len(source.data)
        if hosted_transfer is None:
            total_bytes += sum(_input_byte_count(item.image) for item in request.references)
        if multipart_mask is not None:
            total_bytes += len(multipart_mask[1])
        if total_bytes > self._config.max_total_input_bytes:
            return "openai_images_input_too_large"
        return _PreparedEdit(
            images=image_parts,
            mask=multipart_mask,
            extension_fields=MappingProxyType(extension_fields),
            output_size=output_size,
            prompt=prompt,
            source_orientation=orientation,
        )

    def _output_size(self, request: EditRequest) -> ImageSize:
        if request.canvas.mode is CanvasMode.SOURCE_SIZE:
            return request.source.descriptor.size
        if request.canvas.mode is CanvasMode.EXPLICIT_SIZE:
            if request.canvas.size is None:
                raise ValueError("explicit canvas size is missing")
            return request.canvas.size
        if self._config.fixed_output_size is None:
            raise ValueError("fixed output size is missing")
        return self._config.fixed_output_size

    def _parse_response(
        self,
        request: EditRequest,
        response: Any,
        *,
        output_size: ImageSize,
        source_orientation: SourceOrientationRecord,
        reference_transfers: tuple[ImageTransferRecord, ...],
    ) -> EditorResult:
        _validate_response_byte_bound(response, self._config.max_response_bytes)
        data = _field(response, "data")
        if not isinstance(data, (list, tuple)) or len(data) != 1:
            return _failed(
                request,
                EditorResultStatus.FAILED,
                "openai_images_candidate_count_invalid",
            )
        item = data[0]
        if _field(item, "url") is not None:
            return _failed(
                request,
                EditorResultStatus.FAILED,
                "openai_images_url_output_forbidden",
            )
        encoded = _field(item, "b64_json")
        if not isinstance(encoded, str) or not encoded:
            return _failed(
                request,
                EditorResultStatus.FAILED,
                "openai_images_base64_output_required",
            )
        maximum_encoded_length = 4 * ((self._config.max_candidate_bytes + 2) // 3)
        if len(encoded) > maximum_encoded_length:
            return _failed(
                request,
                EditorResultStatus.FAILED,
                "openai_images_candidate_too_large",
            )
        try:
            candidate_bytes = base64.b64decode(encoded, validate=True)
        except (binascii.Error, ValueError):
            return _failed(
                request,
                EditorResultStatus.FAILED,
                "openai_images_base64_output_invalid",
            )
        if not candidate_bytes or len(candidate_bytes) > self._config.max_candidate_bytes:
            return _failed(
                request,
                EditorResultStatus.FAILED,
                "openai_images_candidate_too_large",
            )
        try:
            header = read_encoded_image_header(
                candidate_bytes,
                max_image_pixels=self._config.max_output_pixels,
            )
        except ValueError:
            return _failed(
                request,
                EditorResultStatus.FAILED,
                "openai_images_candidate_invalid",
            )
        expected_media_type = _output_media_type(self._config.output_format)
        if header.media_type != expected_media_type:
            return _failed(
                request,
                EditorResultStatus.FAILED,
                "openai_images_output_format_mismatch",
            )
        if (header.width, header.height) != (output_size.width, output_size.height):
            return _failed(
                request,
                EditorResultStatus.FAILED,
                "openai_images_output_geometry_mismatch",
            )

        digest = hashlib.sha256(candidate_bytes).hexdigest()
        geometry = None
        contract = self._config.prompt_contract
        if contract is not None and contract.condition_size_policy != "runtime_default":
            try:
                extension = validate_json_bounded(
                    QwenGeometryTransport,
                    json.dumps(_field(response, "x_qwen_geometry_record")),
                    max_depth=MAX_STORED_JSON_DEPTH,
                )
                geometry = extension.geometry
                if reference_transfers:
                    reference_sizes = tuple(
                        (row.transfer_width, row.transfer_height) for row in reference_transfers
                    )
                    reference_hashes = tuple(row.transfer_sha256 for row in reference_transfers)
                else:
                    reference_sizes = tuple(
                        (r.image.descriptor.size.width, r.image.descriptor.size.height)
                        for r in request.references
                    )
                    reference_hashes = tuple(r.image.descriptor.sha256 for r in request.references)
                # The project listener measures conditions after decoding EXIF. Its
                # separate source hash still binds the exact bytes on the wire.
                sizes = (source_orientation.displayed_size, *reference_sizes)
                if (
                    extension.source_sha256 != source_orientation.sent_sha256
                    or extension.reference_sha256s != reference_hashes
                    or extension.raw_candidate_sha256 != digest
                    or extension.capability_id != request.capabilities.capability_id
                    or extension.provider_id != request.capabilities.provider_id
                    or extension.model_id != request.capabilities.model_id
                    or extension.runtime_revision != request.capabilities.runtime_revision
                    or geometry.plan.condition_size_policy != contract.condition_size_policy
                    or geometry.plan.configured_condition_resolution
                    != contract.condition_resolution
                    or geometry.plan.condition_input_sizes != sizes
                    or geometry.actual_output_size != (header.width, header.height)
                ):
                    raise QwenSizingError("geometry_record_digest_mismatch")
            except (ValueError, TypeError):
                return _failed(
                    request, EditorResultStatus.FAILED, "geometry_record_digest_mismatch"
                )
        suffix = digest[:32]
        candidate = ImagePayload(
            descriptor=ImageDescriptor(
                image_id=f"openai-images-candidate-{suffix}",
                role=ImageRole.CANDIDATE,
                sha256=digest,
                media_type=ImageMediaType(expected_media_type),
                size=ImageSize(width=header.width, height=header.height),
                byte_count=len(candidate_bytes),
            ),
            data=candidate_bytes,
        )
        provenance = RawCandidateProvenance(
            provenance_id=f"openai-images-provenance-{suffix}",
            request_id=request.request_id,
            capability_id=request.capabilities.capability_id,
            raw_candidate_image_id=candidate.descriptor.image_id,
            raw_candidate_sha256=digest,
            raw_candidate_byte_count=len(candidate_bytes),
            raw_candidate_retained=True,
            qwen_geometry=geometry,
            source_sha256=request.source.descriptor.sha256 if geometry is not None else None,
            source_orientation=source_orientation,
            reference_transfers=reference_transfers,
            reference_inputs=(
                reference_input_manifest(request)
                if geometry or self._config.reference_manifest_required
                else ()
            ),
        )
        return EditorResult(
            request_id=request.request_id,
            capability_id=request.capabilities.capability_id,
            status=EditorResultStatus.COMPLETED,
            candidate=candidate,
            provenance=provenance,
        )


class _OpenAIImagesValidationCore:
    """Share the exact async adapter validation/parser implementation with sync callers."""

    _config: OpenAIImagesEditConfig
    _prompt_token_counter: PromptBudgetCounter | None

    def _prepare_request(
        self,
        request: EditRequest,
        instruction: CompiledEditorInstruction,
    ) -> _PreparedEdit | str:
        return AsyncOpenAIImagesEditorAdapter._prepare_request(
            cast(AsyncOpenAIImagesEditorAdapter, self),
            request,
            instruction,
        )

    def _output_size(self, request: EditRequest) -> ImageSize:
        return AsyncOpenAIImagesEditorAdapter._output_size(
            cast(AsyncOpenAIImagesEditorAdapter, self),
            request,
        )

    def _parse_response(
        self,
        request: EditRequest,
        response: Any,
        *,
        output_size: ImageSize,
        source_orientation: SourceOrientationRecord,
        reference_transfers: tuple[ImageTransferRecord, ...],
    ) -> EditorResult:
        return AsyncOpenAIImagesEditorAdapter._parse_response(
            cast(AsyncOpenAIImagesEditorAdapter, self),
            request,
            response,
            output_size=output_size,
            source_orientation=source_orientation,
            reference_transfers=reference_transfers,
        )


class OpenAIImagesEditorAdapter(_OpenAIImagesValidationCore):
    """Synchronous Images Edit adapter implementing the correction EditorExecutor shape."""

    def __init__(
        self,
        config: OpenAIImagesEditConfig,
        credential_provider: CredentialProvider,
        *,
        transport: ImagesEditTransport | None = None,
        prompt_token_counter: PromptBudgetCounter | None = None,
    ) -> None:
        if not isinstance(config, OpenAIImagesEditConfig):
            raise TypeError("config must be OpenAIImagesEditConfig")
        if not callable(credential_provider):
            raise TypeError("credential_provider must be callable")
        self._config = config
        self._prompt_token_counter = _validated_token_counter(config, prompt_token_counter)
        self._sync_transport = transport or _OfficialImagesEditTransport(
            config,
            credential_provider,
        )
        self._sync_condition = threading.Condition()
        self._sync_close_lock = threading.Lock()
        self._sync_closed = False
        self._sync_transport_closed = False
        self._sync_active_requests = 0
        self._sync_operations = OperationGroup()

    def close(self) -> None:
        # Revoke release admission for every in-flight operation before any drain.
        self._sync_operations.begin_close()
        with self._sync_close_lock:
            if self._sync_transport_closed:
                return
            with self._sync_condition:
                self._sync_closed = True
                while self._sync_active_requests:
                    self._sync_condition.wait()
            try:
                self._sync_transport.close()
            except Exception:
                raise OpenAIImagesLifecycleError(
                    "Images Edit transport could not be closed."
                ) from None
            self._sync_transport_closed = True

    def __enter__(self) -> OpenAIImagesEditorAdapter:
        return self

    def __exit__(self, *_: object) -> None:
        self.close()

    def edit(
        self,
        request: EditRequest,
        instruction: CompiledEditorInstruction,
    ) -> EditorResult:
        """Execute one bounded request for a synchronous correction caller."""

        if not isinstance(request, EditRequest):
            raise TypeError("request must be an EditRequest")
        if not isinstance(instruction, CompiledEditorInstruction):
            return _failed(request, EditorResultStatus.FAILED, "openai_images_instruction_invalid")
        # One admission covers the whole operation: preflight, transport and parsing.
        with self._sync_operations.operation():
            return self._admitted_edit(request, instruction)

    def _admitted_edit(
        self,
        request: EditRequest,
        instruction: CompiledEditorInstruction,
    ) -> EditorResult:
        with self._sync_condition:
            if self._sync_closed:
                return _failed(request, EditorResultStatus.FAILED, "openai_images_client_closed")
            if self._sync_active_requests >= self._config.max_concurrent_requests:
                return _failed(request, EditorResultStatus.FAILED, "openai_images_overloaded")
            self._sync_active_requests += 1
        try:
            try:
                prepared = self._prepare_request(request, instruction)
            except Exception as error:
                if is_release_refusal(error):
                    raise
                return _failed(
                    request,
                    EditorResultStatus.FAILED,
                    "openai_images_input_invalid",
                )
            if isinstance(prepared, str):
                return _failed(request, _rejection_status(prepared), prepared)

            output_size = prepared.output_size
            try:
                plan: dict[str, Any] = {
                    "images": (
                        list(prepared.images)
                        if any(isinstance(part[1], ReferenceWireValue) for part in prepared.images)
                        else prepared.images
                    ),
                    "prompt": prepared.prompt,
                    "mask": prepared.mask,
                    "model": self._config.model,
                    "output_format": self._config.output_format,
                    "size": f"{output_size.width}x{output_size.height}",
                    "timeout_seconds": self._config.request_timeout_seconds,
                    "extension_fields": prepared.extension_fields,
                }

                def invoke(wire: dict[str, Any]) -> tuple[Any, tuple[ImageTransferRecord, ...]]:
                    transfers: tuple[ImageTransferRecord, ...] = ()
                    if self._config.reference_transfer is not None and request.references:
                        wire, transfers = _fit_multipart_references(
                            self._config,
                            self._prompt_token_counter,
                            prepared.source_orientation.sent_size,
                            request,
                            wire,
                        )
                        _require_hosted_reference_plan(request)
                        for item in request.references:
                            if isinstance(item.image, AutomaticReferenceImage):
                                verify_material(item.image)
                    try:
                        return self._sync_transport.edit_image(**wire), transfers
                    finally:
                        _clear_released_images(wire)
                        observe_edit_dispatch(
                            request.references,
                            source_sha256=request.source.descriptor.sha256,
                            source_orientation=prepared.source_orientation,
                            reference_transfers=transfers,
                        )

                response, reference_transfers = release_to_transport(plan, invoke)
            except Exception as error:
                if is_release_refusal(error):
                    raise
                return _transport_failure(request, error)
            try:
                return self._parse_response(
                    request,
                    response,
                    output_size=output_size,
                    source_orientation=prepared.source_orientation,
                    reference_transfers=reference_transfers,
                )
            except _ResponseTooLargeError:
                return _failed(
                    request,
                    EditorResultStatus.FAILED,
                    "openai_images_response_too_large",
                )
            except Exception:
                return _failed(
                    request,
                    EditorResultStatus.FAILED,
                    "openai_images_response_invalid",
                )
        finally:
            with self._sync_condition:
                self._sync_active_requests -= 1
                if self._sync_active_requests == 0:
                    self._sync_condition.notify_all()

    def __call__(
        self,
        request: EditRequest,
        instruction: CompiledEditorInstruction,
    ) -> EditorResult:
        return self.edit(request, instruction)


def _capability_identity_matches(
    capabilities: EditorCapabilities,
    evidence: OpenAIImagesEditCapabilityEvidence,
) -> bool:
    if (
        capabilities.capability_id != evidence.capability_id
        or capabilities.backend_id != evidence.backend_id
        or capabilities.provider_id != evidence.provider_id
        or capabilities.model_id != evidence.model
        or capabilities.model_revision != evidence.model_revision
        or capabilities.runtime_revision != evidence.runtime_revision
        or capabilities.mask_transport is not evidence.mask_transport
        or capabilities.reference_support is not evidence.reference_support
        or capabilities.reference_manifest_required != evidence.reference_manifest_required
        or capabilities.max_reference_images != evidence.max_reference_images
        or capabilities.canvas_modes != evidence.canvas_modes
        or capabilities.cancellation is not evidence.cancellation
        or capabilities.idempotency is not evidence.idempotency
        or capabilities.concurrency_mode is not evidence.concurrency_mode
    ):
        return False
    if evidence.concurrency_mode is ConcurrencyMode.CAPACITY_ONE:
        if capabilities.max_concurrent_requests != 1:
            return False
    elif (
        capabilities.max_concurrent_requests < 2
        or capabilities.max_concurrent_requests > evidence.observed_concurrent_requests
    ):
        return False
    report_bindings = []
    if capabilities.mask_execution_evidence is not None:
        report_bindings.append(capabilities.mask_execution_evidence.binding)
    if capabilities.concurrency_evidence is not None:
        report_bindings.append(capabilities.concurrency_evidence.binding)
    return all(binding.report_sha256 == evidence.report_sha256 for binding in report_bindings)


def openai_images_capabilities_from_config(config: OpenAIImagesEditConfig) -> EditorCapabilities:
    """Derive the advertised route capability strictly from hash-bound endpoint evidence."""

    if not isinstance(config, OpenAIImagesEditConfig):
        raise TypeError("config must be OpenAIImagesEditConfig")
    evidence = config.capability_evidence
    binding = CapabilityEvidenceBinding(
        evidence_id=f"openai-images-{evidence.report_sha256[:24]}",
        report_sha256=evidence.report_sha256,
        backend_id=evidence.backend_id,
        model_revision=evidence.model_revision,
        runtime_revision=evidence.runtime_revision,
    )
    mask_evidence = None
    if evidence.mask_transport is MaskTransport.NATIVE_MASK:
        mask_evidence = MaskExecutionEvidence(
            binding=binding,
            convention=_MASK_CONVENTIONS[evidence.mask_encoding],
            empty_full_partial_tested=evidence.mask_empty_full_partial_tested,
            source_canvas_tested=evidence.mask_source_canvas_tested,
        )
    return EditorCapabilities(
        capability_id=evidence.capability_id,
        backend_id=evidence.backend_id,
        provider_id=evidence.provider_id,
        model_id=evidence.model,
        model_revision=evidence.model_revision,
        runtime_revision=evidence.runtime_revision,
        mask_transport=evidence.mask_transport,
        reference_support=evidence.reference_support,
        max_reference_images=evidence.max_reference_images,
        canvas_modes=evidence.canvas_modes,
        cancellation=evidence.cancellation,
        idempotency=evidence.idempotency,
        concurrency_mode=evidence.concurrency_mode,
        max_concurrent_requests=config.max_concurrent_requests,
        raw_candidate_output=True,
        reference_manifest_required=config.reference_manifest_required,
        prompt_contract=evidence.prompt_contract,
        prompt_projections=(
            ()
            if evidence.prompt_contract is None or evidence.prompt_projection is None
            else (evidence.prompt_projection,)
        ),
        mask_execution_evidence=mask_evidence,
        # A capacity-one endpoint advertises no concurrency evidence (decision 56).
        concurrency_evidence=(
            None
            if evidence.concurrency_mode is ConcurrencyMode.CAPACITY_ONE
            else ConcurrencyEvidence(
                binding=binding,
                mode=ConcurrencyMode.REQUEST_OVERLAP,
                observed_concurrent_requests=evidence.observed_concurrent_requests,
            )
        ),
    )


def encode_route_mask(
    project_mask_png: bytes,
    *,
    encoding: MaskEncoding,
    width: int,
    height: int,
) -> bytes:
    """Convert the project's binary support mask to one route's declared wire encoding.

    The project mask is a single-frame, single-channel PNG (mode ``L`` or ``1``) where
    255 marks editable pixels. ``binary`` sends an 8-bit mode ``L`` PNG: the project
    mask unchanged when it already is one, else re-encoded (a served endpoint accepts
    only 8-bit ``L``; WP12-A2 hardening P3-a). ``openai_alpha`` sends an RGBA PNG whose
    alpha is exactly 0 on editable pixels and 255 on preserved pixels, at source size.
    """

    if encoding == "none":
        raise ValueError("route mask encoding does not transport a native mask")
    if encoding not in _MASK_CONVENTIONS:
        raise ValueError("route mask encoding is unsupported")
    validate_mask_png(project_mask_png, width=width, height=height)
    with Image.open(io.BytesIO(project_mask_png)) as decoded:
        if decoded.format != "PNG" or getattr(decoded, "n_frames", 1) != 1:
            raise MaskValidationError("project native mask must be a single-frame PNG")
        decoded.load()
        mode = decoded.mode
        if mode not in {"L", "1"}:
            raise MaskValidationError(
                "project native mask must be a single-channel PNG (mode L or 1)"
            )
        editable = decoded.convert("L")
    try:
        structure = read_png_structure(project_mask_png)
    except ValueError as error:
        raise MaskValidationError("project native mask PNG structure is invalid") from error
    if structure.animated:
        raise MaskValidationError("project native mask must be a single-frame PNG")
    if encoding == "binary":
        if mode == "L" and structure.bit_depth == _WIRE_MASK_BIT_DEPTH:
            return project_mask_png
        buffer = io.BytesIO()
        editable.save(buffer, format="PNG")
        wire = buffer.getvalue()
        # The re-encoded mask must still be the same validated binary mask.
        validate_mask_png(wire, width=width, height=height)
        return wire
    alpha = editable.point(lambda value: 0 if value == 255 else 255)
    rgba = Image.new("RGBA", (width, height), (0, 0, 0, 255))
    rgba.putalpha(alpha)
    buffer = io.BytesIO()
    rgba.save(buffer, format="PNG")
    encoded = buffer.getvalue()
    _validate_openai_alpha_mask(encoded, expected_editable=editable)
    return encoded


def _validate_openai_alpha_mask(png: bytes, *, expected_editable: Image.Image) -> None:
    with Image.open(io.BytesIO(png)) as decoded:
        decoded.load()
        if decoded.format != "PNG" or decoded.mode != "RGBA":
            raise MaskValidationError("OpenAI alpha mask must be an RGBA PNG")
        if decoded.size != expected_editable.size:
            raise MaskValidationError("OpenAI alpha mask does not match the source canvas")
        alpha = decoded.getchannel("A")
    colors = alpha.getcolors(maxcolors=3)
    if colors is None or any(value not in {0, 255} for _, value in colors):
        raise MaskValidationError("OpenAI alpha mask must contain only alpha 0 or 255")
    expected = expected_editable.point(lambda value: 0 if value == 255 else 255)
    if alpha.tobytes() != expected.tobytes():
        raise MaskValidationError("OpenAI alpha mask does not match the support mask")


def _extension_body(extension_fields: Mapping[str, ExtensionValue]) -> dict[str, ExtensionValue]:
    """Return only allowlisted, typed extension fields for the multipart form.

    ``seed`` is an integer; ``strength`` is a finite float in (0, 1). The SDK writes each
    as its ``str`` form in one multipart text part.
    """

    body: dict[str, ExtensionValue] = {}
    for name, value in extension_fields.items():
        if name not in OPENAI_IMAGES_EXTENSION_FIELDS:
            raise ValueError("Images Edit extension field is not allowlisted")
        if isinstance(value, bool):
            raise ValueError("Images Edit extension field type is invalid")
        if name == "seed" and not isinstance(value, int):
            raise ValueError("Images Edit seed extension field must be an integer")
        if name == "strength" and (
            not isinstance(value, float) or not math.isfinite(value) or not 0 < value < 1
        ):
            raise ValueError("Images Edit strength extension field must be a float in (0, 1)")
        body[name] = value
    return body


# Protocol-bound HTTP status classes reported as fixed, redacted reason codes.
_HTTP_STATUS_REASONS = MappingProxyType(
    {
        400: "openai_images_request_rejected",
        413: "openai_images_request_too_large",
        422: "openai_images_request_unprocessable",
        429: "openai_images_rate_limited",
    }
)
# Protocol-bound: a served ``editor-serve`` answers 422 with one fixed error code
# (``prompt_too_long``, ``unsupported``...). Only a short snake_case code is kept, as
# a second reason code; anything else from a server is dropped, never echoed.
_SERVER_ERROR_CODE = re.compile(r"[a-z][a-z0-9_]{0,63}")
_SERVER_CODE_PREFIX = "openai_images_server_code_"
# Protocol-bound: the failure vocabulary of this project's ``editor-serve`` (the shared error
# vocabularies, whatever their status, the Images Edit route's own codes and the drain
# gate's two). A code outside this closed set is dropped from a 429 or 5xx result, and from
# the codes that go towards a generation job record.
_BUSY_OR_SERVER_ERROR_CODES = frozenset(
    {
        *EDITOR_FAILURE_STATUS,
        *SERVER_ERROR_CODES,
        "drain_cancelled",
        "service_draining",
        "edit_deadline_infeasible",
        "global_edit_disabled",
        "global_edit_evidence_invalid",
        "mask_encoding_mismatch",
    }
)
# Protocol-bound: a served ``binary`` route accepts only an 8-bit mode ``L`` mask.
_WIRE_MASK_BIT_DEPTH = 8


def recordable_reason_codes(codes: tuple[str, ...]) -> tuple[str, ...]:
    """Drop every server code outside the closed set; all other codes stay, in order.

    A 422 result keeps any well-formed server code, so this filters what a job record takes.
    """

    return tuple(
        code
        for code in codes
        if not code.startswith(_SERVER_CODE_PREFIX)
        or code.removeprefix(_SERVER_CODE_PREFIX) in _BUSY_OR_SERVER_ERROR_CODES
    )


def _transport_failure(request: EditRequest, error: Exception) -> EditorResult:
    if isinstance(error, _MultipartAdmissionError):
        reason = str(error)
        return _failed(request, _rejection_status(reason), reason)
    if _is_timeout_error(error):
        return _failed(request, EditorResultStatus.TIMED_OUT, "openai_images_timeout_ambiguous")
    status_code = _http_status_code(error)
    if status_code is None:
        reason = "openai_images_request_failed"
    elif status_code in _HTTP_STATUS_REASONS:
        reason = _HTTP_STATUS_REASONS[status_code]
    elif 500 <= status_code <= 599:
        reason = "openai_images_server_error"
    else:
        reason = "openai_images_http_error"
    code = None
    if status_code == 422:
        code = _server_error_code(error)
    elif status_code is not None and (status_code == 429 or 500 <= status_code <= 599):
        code = _server_error_code(error)
        if code not in _BUSY_OR_SERVER_ERROR_CODES:
            code = None
    if code is None:
        return _failed(request, EditorResultStatus.FAILED, reason)
    # WP12-A2 QA P3-2: keep the served endpoint's code on the correction path.
    return EditorResult(
        request_id=request.request_id,
        capability_id=request.capabilities.capability_id,
        status=EditorResultStatus.FAILED,
        reason_codes=(reason, _SERVER_CODE_PREFIX + code),
    )


def _server_error_code(error: Exception) -> str | None:
    body = getattr(error, "body", None)
    payload = body.get("error", body) if isinstance(body, dict) else None
    code = payload.get("code") if isinstance(payload, dict) else getattr(error, "code", None)
    if type(code) is not str or _SERVER_ERROR_CODE.fullmatch(code) is None:
        return None
    return code


def _http_status_code(error: Exception) -> int | None:
    try:
        from openai import APIStatusError
    except ImportError:
        return None
    if not isinstance(error, APIStatusError):
        return None
    status_code = error.status_code
    return status_code if isinstance(status_code, int) else None


def _rejection_status(reason: str) -> EditorResultStatus:
    if reason.endswith(PROMPT_TOO_LONG_CODE):
        return EditorResultStatus.UNSUPPORTED
    if (
        reason.endswith("instruction_invalid")
        or reason.endswith("input_invalid")
        or reason.endswith("too_large")
        # Decision 64: refused like the managed listener's ``prompt_too_long``.
        or reason.endswith(PROMPT_TOKENIZER_SETUP_CODE)
    ):
        return EditorResultStatus.FAILED
    return EditorResultStatus.UNSUPPORTED


def _mask_filename() -> str:
    return "000-native-mask.png"


def _require_hosted_reference_plan(request: EditRequest) -> None:
    planned = EDIT_REFERENCE_PLAN.get()
    if planned is None:
        raise ValueError("hosted Images Edit requires ordered original reference consent")
    validate_edit_reference_plan(request.references, planned, original=True, exact=True)


def _fit_multipart_references(
    config: OpenAIImagesEditConfig,
    counter: PromptBudgetCounter | None,
    source_size: tuple[int, int],
    request: EditRequest,
    wire: dict[str, Any],
) -> tuple[dict[str, Any], tuple[ImageTransferRecord, ...]]:
    transfer = config.reference_transfer
    assert transfer is not None
    source, *reference_files = wire["images"]
    originals = []
    for part, binding in zip(reference_files, request.references, strict=True):
        image = binding.image
        digest = (
            image.blob.sha256
            if isinstance(image, AutomaticReferenceImage)
            else image.descriptor.sha256
        )
        originals.append(ConsentedReference(part[1], digest))
    mask = wire["mask"]
    raw_cap = config.max_raw_reference_pixels
    if raw_cap is not None:
        transfer = transfer.model_copy(
            update={"max_decode_pixels": min(transfer.max_decode_pixels, raw_cap)}
        )
    cap = config.reference_max_pixels
    try:
        fitted = fit_editor_references(
            originals,
            transfer,
            destination_image_bytes=config.max_input_image_bytes,
            destination_set_bytes=config.max_total_input_bytes
            - len(source[1])
            - (0 if mask is None else len(mask[1])),
            destination_pixels=cap or config.max_input_pixels,
            destination_edge=config.reference_long_side,
            destination_size_multiple=1 if cap is None else config.source_size_multiple,
            destination_aspect_error=None if cap is None else config.reference_max_aspect_error,
        )
    except (OSError, ValueError):
        raise _MultipartAdmissionError("openai_images_input_invalid") from None
    refusal = _sent_media_refusal(
        config,
        counter,
        wire["prompt"],
        source_size,
        tuple((item.width, item.height) for item in fitted),
    )
    if refusal is not None:
        raise _MultipartAdmissionError(refusal)
    references = [
        (
            name if media == item.media_type else name.rsplit(".", 1)[0] + ".png",
            item.data,
            item.media_type,
        )
        for (name, _data, media), item in zip(reference_files, fitted, strict=True)
    ]
    transfers = tuple(item.record for item in fitted)
    images = wire["images"]
    if isinstance(images, list):
        # The gate owns this automatic roster and can clear it even when the fitting
        # worker completes after cancellation and its result is discarded.
        images[1:] = references
        return wire, transfers
    return {**wire, "images": (source, *references)}, transfers


def _clear_released_images(wire: dict[str, Any]) -> None:
    """Clear automatic media at send completion before recording dispatch."""
    if isinstance(wire["images"], list):
        wire["images"].clear()


def _sent_media_refusal(
    config: OpenAIImagesEditConfig,
    counter: PromptBudgetCounter | None,
    prompt: str,
    source_size: tuple[int, int],
    reference_sizes: tuple[tuple[int, int], ...],
) -> str | None:
    cap, multiple = config.reference_max_pixels, config.source_size_multiple
    if cap is not None:
        if any(width * height > cap for width, height in reference_sizes):
            return "openai_images_reference_too_large"
        if any(width % multiple or height % multiple for width, height in reference_sizes) or (
            config.reference_size_policy == "one_size" and len(set(reference_sizes)) > 1
        ):
            return "openai_images_reference_geometry_unsupported"
    if not config.requires_prompt_token_guard:
        return None
    if counter is None:
        return "openai_images_prompt_tokenizer_setup_required"
    finding = counter.check_sent(
        prompt,
        sizes=[source_size, *reference_sizes],
        max_prompt_characters=config.max_prompt_characters,
        envelope=SentEnvelope(
            max_side=config.max_input_pixels,
            max_pixels=config.max_input_pixels,
            max_reference_pixels=config.max_input_pixels * config.max_reference_images,
        ),
    )
    return (
        None if finding is None else ("openai_images_" if finding.namespaced else "") + finding.code
    )


def _multipart_file(
    image: ImagePayload | AutomaticReferenceImage, *, order: int
) -> tuple[str, bytes | ReferenceWireValue, str]:
    suffix = {
        ImageMediaType.PNG: "png",
        ImageMediaType.JPEG: "jpg",
        ImageMediaType.WEBP: "webp",
    }[image.descriptor.media_type]
    role = image.descriptor.role.value.replace("_", "-")
    return (
        f"{order:03d}-{role}.{suffix}",
        ReferenceWireValue(image, "bytes")
        if isinstance(image, AutomaticReferenceImage)
        else image.data,
        image.descriptor.media_type.value,
    )


def _input_byte_count(image: ImagePayload | AutomaticReferenceImage) -> int:
    # A carrier's size comes from its verified descriptor; explicit input is measured.
    return (
        image.descriptor.byte_count
        if isinstance(image, AutomaticReferenceImage)
        else len(image.data)
    )


def _output_media_type(output_format: OutputFormat) -> str:
    return {
        "png": "image/png",
        "jpeg": "image/jpeg",
        "webp": "image/webp",
    }[output_format]


def _validate_response_byte_bound(response: Any, max_response_bytes: int) -> None:
    try:
        dump = getattr(response, "model_dump_json", None)
        if callable(dump):
            encoded = dump().encode("utf-8")
        elif isinstance(response, Mapping):
            encoded = json.dumps(
                response,
                ensure_ascii=False,
                allow_nan=False,
                separators=(",", ":"),
            ).encode("utf-8")
        else:
            data = _field(response, "data")
            if not isinstance(data, (list, tuple)):
                raise TypeError("Images Edit response data is invalid")
            encoded = json.dumps(
                {
                    "data": [
                        {
                            "b64_json": _field(item, "b64_json"),
                            "url": _field(item, "url"),
                        }
                        for item in data
                    ],
                    **(
                        {"x_qwen_geometry_record": _field(response, "x_qwen_geometry_record")}
                        if _field(response, "x_qwen_geometry_record") is not None
                        else {}
                    ),
                },
                ensure_ascii=False,
                allow_nan=False,
                separators=(",", ":"),
            ).encode("utf-8")
    except (TypeError, ValueError, UnicodeError):
        raise ValueError("Images Edit response could not be measured safely") from None
    if len(encoded) > max_response_bytes:
        raise _ResponseTooLargeError("Images Edit response exceeds its configured byte budget")


def _field(value: Any, name: str) -> Any:
    if isinstance(value, Mapping):
        return value.get(name)
    return getattr(value, name, None)


def _failed(
    request: EditRequest,
    status: EditorResultStatus,
    reason: str,
) -> EditorResult:
    return EditorResult(
        request_id=request.request_id,
        capability_id=request.capabilities.capability_id,
        status=status,
        reason_codes=(reason,),
    )


def _is_timeout_error(error: Exception) -> bool:
    if isinstance(error, TimeoutError):
        return True
    try:
        from openai import APITimeoutError
    except ImportError:
        return False
    return isinstance(error, APITimeoutError)


def _validated_credential(value: object) -> str:
    if (
        not isinstance(value, str)
        or not value
        or len(value) > 8_192
        or any(character in value for character in "\r\n\x00")
    ):
        raise ValueError("credential provider returned an invalid credential")
    return value


def _load_validated_credential(provider: CredentialProvider) -> str:
    try:
        value = provider()
    except Exception:
        raise ValueError("credential provider could not load the service credential") from None
    return _validated_credential(value)
