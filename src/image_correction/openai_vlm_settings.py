"""Explicit, profile-owned admission and pricing for the OpenAI-compatible adapter."""

from __future__ import annotations

import hashlib
import json
import math
import ssl
from collections import Counter
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from itertools import pairwise
from pathlib import PurePosixPath
from types import MappingProxyType
from typing import TYPE_CHECKING, Annotated, Any, Final, Literal, Protocol, Self
from urllib.parse import urlsplit

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    StrictBool,
    StrictFloat,
    StrictInt,
    StrictStr,
    model_validator,
)

from .call_limits import CALL_LIMIT_STORAGE_BOUND
from .contracts import ENHANCER_LEDGER_CALLS, ENHANCER_REWRITE_CALLS
from .image_transfer import ImageTransferSettings
from .job_manifest import MAX_MANIFEST_BYTES, ManifestRules, parse_job_manifest
from .knowledge_store_description_wire import (
    DESCRIPTION_PROTOCOL,
    DESCRIPTION_SYSTEM,
    DescriptionReply,
    description_picture_label,
    description_request_sha256,
)
from .openai_transport_safety import validate_openai_model_identifier
from .openai_vlm_media import EDIT_LEAD_LABELS, EXACT_USER_ROSTER, EditReferenceMode
from .outbound_tls import (
    client_verify,
    is_loopback_ip_literal,
    resolve_ca_bundle,
    validate_ca_bundle_setting,
)
from .paths import ProjectPaths
from .sqlite_driver import SqlitePolicy
from .vlm_provider_ids import DESCRIBE_ROLE

if TYPE_CHECKING:
    from .vlm_providers import ProviderRequest

# Protocol-bound role, SDK artifact and manifest vocabulary.
STAGE: Final[Role] = "concept_select"
PLANNER_STAGE: Final[Role] = "edit_planner"
REVIEWED_READER_STAGE: Final = "reviewed_second_reader"
MODEL_TEXT_READER_STAGE: Final = "model_text_reader"
IMAGE_READER_STAGE: Final = "image_reader"
MERGED_STAGE: Final = "merged_vlm"
REFERENCE_STAGE: Final = "reference_verifier"
IDENTITY_STAGE: Final = "identity_judge"
COUNT_STAGE: Final = "count"
SOURCE_COUNT_STAGE: Final = "count_source"
SAM_CONCEPT_STAGE: Final = "sam_concept"
MODEL_MEMORY_STAGE: Final = "model_memory"
GENERATION_COUNT_STAGE: Final = "generation_count"
MARK_INVENTORY_STAGE: Final = "mark_inventory"
# Safety-bound: these OpenAI roles require proof of which request produced the reply.
ATTESTING_ROLES: Final = frozenset(
    {
        REFERENCE_STAGE,
        IDENTITY_STAGE,
        "edit_verifier",
        "generation_verifier",
        COUNT_STAGE,
        GENERATION_COUNT_STAGE,
        SAM_CONCEPT_STAGE,
        MODEL_MEMORY_STAGE,
        MARK_INVENTORY_STAGE,
    }
)
SDK_VERSION: Final = "3.13.0"  # Artifact-bound to requirements.txt.
MAX_STRICT_ENUM_CHOICES: Final = 1000  # Protocol-bound Structured Outputs enum budget.
MANIFEST_SCHEMA: Final = "openai-vlm-jobs-v2"
# Protocol-bound: an audit reads the picture, then proposes edits. A placement comes on top.
AUDIT_READING_CALLS: Final = 2
# Protocol-bound: ``merged_concept_evidence.MAX_ESCALATION_CALLS`` is the call and one repair.
MAX_MERGED_REPAIR_CALLS: Final = 1
Positive = Annotated[StrictInt, Field(gt=0)]
Money = Annotated[StrictFloat, Field(gt=0, allow_inf_nan=False)]
RetryWait = Annotated[StrictFloat, Field(gt=0, allow_inf_nan=False)]
Rate = Annotated[StrictFloat, Field(ge=0, allow_inf_nan=False)]


class _Profile(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, hide_input_in_errors=True)


# Registry keys are protocol vocabulary. Only roles with a reviewed adapter may send.
Role = Literal[
    "concept_select",
    "edit_concept_select",
    "reference_judge",
    "reviewed_second_reader",
    "model_text_reader",
    "image_reader",
    "edit_planner",
    "merged_vlm",
    "audit",
    "prompt_enhancement",
    "edit_verifier",
    "generation_verifier",
    "reference_verifier",
    "identity_judge",
    "count",
    "count_source",
    "sam_concept",
    "model_memory",
    "store_description",
    "generation_count",
    "mark_inventory",
]
EDIT_PLANNING_ROLES: Final[tuple[Role, ...]] = ("edit_concept_select", "reference_judge")
Mode = Literal["generate", "edit"]

# These adapters own a reservation from guarded admission until the HTTP handoff.
OWNED_HANDOFF_ROLES: Final[frozenset[Role]] = frozenset(
    {
        SOURCE_COUNT_STAGE,
        SAM_CONCEPT_STAGE,
        MODEL_MEMORY_STAGE,
        MARK_INVENTORY_STAGE,
        *EDIT_PLANNING_ROLES,
    }
)


# Protocol-bound: roles with a call that shows only the first granted picture, its SOURCE.
SOURCE_ONLY_ROLES: Final[frozenset[Role]] = frozenset({"audit", MARK_INVENTORY_STAGE})


class StageIdentity(_Profile):
    role: Role
    mode: Mode

    @model_validator(mode="after")
    def validate_pair(self) -> Self:
        if self.mode not in ROLE_CONTRACTS[self.role].modes:
            raise ValueError("invalid role and job mode")
        return self


Digest = Annotated[StrictStr, Field(pattern=r"^[0-9a-f]{64}$")]


class RoleContract(_Profile):
    modes: frozenset[Mode]
    minimum_images: int
    maximum_images: int | None


ROLE_CONTRACTS: Final[dict[Role, RoleContract]] = {
    "concept_select": RoleContract(
        modes=frozenset({"generate"}), minimum_images=0, maximum_images=0
    ),
    "edit_concept_select": RoleContract(
        modes=frozenset({"edit"}), minimum_images=0, maximum_images=0
    ),
    "reference_judge": RoleContract(
        modes=frozenset({"edit"}), minimum_images=0, maximum_images=None
    ),
    "reviewed_second_reader": RoleContract(
        modes=frozenset({"generate", "edit"}), minimum_images=0, maximum_images=0
    ),
    "model_text_reader": RoleContract(
        modes=frozenset({"generate", "edit"}), minimum_images=0, maximum_images=0
    ),
    # It reads the request's words about its images, never a picture.
    IMAGE_READER_STAGE: RoleContract(
        modes=frozenset({"generate", "edit"}), minimum_images=0, maximum_images=0
    ),
    "edit_planner": RoleContract(
        modes=frozenset({"generate", "edit"}), minimum_images=0, maximum_images=1
    ),
    # The merged request shows an edit its SOURCE and a generation nothing, on every lane.
    MERGED_STAGE: RoleContract(
        modes=frozenset({"generate", "edit"}), minimum_images=0, maximum_images=1
    ),
    # SOURCE, then the user references it is compared with. ``vision.max_images`` bounds them.
    "audit": RoleContract(modes=frozenset({"edit"}), minimum_images=1, maximum_images=None),
    "prompt_enhancement": RoleContract(
        modes=frozenset({"generate", "edit"}), minimum_images=0, maximum_images=None
    ),
    "edit_verifier": RoleContract(
        modes=frozenset({"edit"}), minimum_images=len(EDIT_LEAD_LABELS), maximum_images=None
    ),
    "generation_verifier": RoleContract(
        modes=frozenset({"generate"}), minimum_images=1, maximum_images=1
    ),
    "reference_verifier": RoleContract(
        modes=frozenset({"generate"}), minimum_images=1, maximum_images=None
    ),
    IDENTITY_STAGE: RoleContract(
        modes=frozenset({"generate"}), minimum_images=2, maximum_images=None
    ),
    COUNT_STAGE: RoleContract(modes=frozenset({"edit"}), minimum_images=2, maximum_images=2),
    # SOURCE alone: the independent reading of a relative count, never an attestation.
    SOURCE_COUNT_STAGE: RoleContract(modes=frozenset({"edit"}), minimum_images=1, maximum_images=1),
    SAM_CONCEPT_STAGE: RoleContract(modes=frozenset({"edit"}), minimum_images=0, maximum_images=0),
    MODEL_MEMORY_STAGE: RoleContract(
        modes=frozenset({"generate"}), minimum_images=1, maximum_images=1
    ),
    DESCRIBE_ROLE: RoleContract(
        modes=frozenset({"generate"}), minimum_images=1, maximum_images=None
    ),
    GENERATION_COUNT_STAGE: RoleContract(
        modes=frozenset({"generate"}), minimum_images=1, maximum_images=1
    ),
    # The inventory call shows SOURCE alone, the compare call SOURCE and then CANDIDATE.
    MARK_INVENTORY_STAGE: RoleContract(
        modes=frozenset({"edit"}), minimum_images=1, maximum_images=2
    ),
}


@dataclass(frozen=True)
class StageContract:
    """Trusted stage output. The validator raises on structural or semantic refusal."""

    revision: str
    system: str
    schema: Mapping[str, Any]
    images: tuple[str, ...]
    # Route A's dispatcher supplies its existing strict semantic validator. Every other
    # codec owns its stage-specific parser as well as the caller's evidence checks.
    validate: Callable[[Mapping[str, Any]], None] | None
    followup_prompt_sha256: str | None = None
    # Set by the transport: original and sent identity of each picture, in order.
    transfers: tuple[Mapping[str, Any], ...] = ()


class RoleCodec(Protocol):
    @property
    def schemas(self) -> tuple[dict[str, Any], ...]:
        """All static shapes, with the maximum reviewed dynamic pool or batch."""
        ...

    def __call__(self, request: ProviderRequest, admission: CallAdmission) -> StageContract: ...


@dataclass(frozen=True)
class Registration:
    role: Role
    load: Callable[[Any], RoleCodec]
    dynamic_schema: bool = False

    def checked(self, settings: Any) -> RoleCodec:
        codec = self.load(settings)
        schemas = codec.schemas
        if not schemas and not self.dynamic_schema:
            raise ValueError("OpenAI codec requires a reviewed schema family")
        for schema in schemas:
            strict_format(schema, self.role)
        return codec


class SelectionCodec:
    def __init__(self, settings: Any, *, edit: bool = False) -> None:
        self.selection = (
            settings.correction.references.catalogue.selection
            if edit
            else settings.generation_pipeline.retrieval.concept_selection
        )
        self.schemas = _selection_schemas(self.selection)

    def __call__(self, request: ProviderRequest, admission: CallAdmission) -> StageContract:
        from .concept_selection_prompts import (
            BATCH_PROMPT_ID,
            BATCH_SYSTEM,
            batch_roster,
            batch_schema,
            resolve_selection_prompt,
            wire_ids,
        )

        selection = self.selection
        limits = selection.batch
        prompt, _ = resolve_selection_prompt(
            selection.prompt_id,
            selection.prompt_sha256,
            selection.pick_relations,
            batch=limits is not None,
        )
        fields = request.schema["properties"]
        if limits is not None and request.prompt_revision == BATCH_PROMPT_ID:
            if not 0 < len(fields) <= limits.max_keywords_per_call:
                raise ValueError("unsupported OpenAI selector keyword count")
            counts = [
                len(entry["properties"]["relations"]["properties"]) for entry in fields.values()
            ]
            if (
                any(not 0 < count <= selection.max_pool_candidates for count in counts)
                or sum(counts) > limits.max_candidates_per_call
                or len(request.user_text) > limits.max_payload_characters
            ):
                raise ValueError("unsupported OpenAI selector batch size")
            return StageContract(
                BATCH_PROMPT_ID,
                BATCH_SYSTEM,
                batch_schema(batch_roster(counts), selection.max_reason_characters),
                (),
                None,
            )
        if limits is not None and limits.on_invalid_reply != "split_to_single":
            raise ValueError("the OpenAI selector does not allow single retries")
        count = (
            len(fields["relations"]["properties"])
            if "relations" in fields
            else len(fields["picks"]["items"]["enum"])
        )
        max_candidates = selection.max_pool_candidates
        if limits is not None:
            max_candidates = min(max_candidates, limits.max_candidates_per_call)
        if not 0 < count <= max_candidates:
            raise ValueError("unsupported OpenAI selector pool")
        ids = wire_ids(count)

        # generation_concept_selection.validated already owns the parser and its
        # diagnostic evidence. Preserve its exact verdict and error-code lifecycle.
        return StageContract(
            prompt.prompt_id,
            prompt.system,
            prompt.schema(ids, selection.max_reason_characters),
            (),
            None,
        )


# A lane adds exactly one reviewed import factory here. No caller-supplied registrations.
def _edit_selection_codec(settings: Any) -> RoleCodec:
    return SelectionCodec(settings, edit=True)


def _reference_judge_codec(settings: Any) -> RoleCodec:
    from .reference_judge_providers import ReferenceJudgeCodec

    return ReferenceJudgeCodec(settings)


def _planner_codec(settings: Any) -> RoleCodec:
    from .openai_requirement_provider import PlannerCodec

    return PlannerCodec(settings)


def _reviewed_reader_codec(settings: Any) -> RoleCodec:
    from .openai_reader_provider import ReaderCodec

    return ReaderCodec(settings, REVIEWED_READER_STAGE)


def _model_text_reader_codec(settings: Any) -> RoleCodec:
    from .openai_reader_provider import ReaderCodec

    return ReaderCodec(settings, MODEL_TEXT_READER_STAGE)


def _image_reader_codec(settings: Any) -> RoleCodec:
    from .openai_reader_provider import ReaderCodec

    return ReaderCodec(settings, IMAGE_READER_STAGE)


def _merged_codec(settings: Any) -> RoleCodec:
    from .openai_merged_primary import MergedCodec

    return MergedCodec(settings)


def _audit_codec(settings: Any) -> RoleCodec:
    from .openai_audit_enhancement import AuditCodec

    return AuditCodec(settings)


def _enhancement_codec(settings: Any) -> RoleCodec:
    from .openai_audit_enhancement import EnhancementCodec

    return EnhancementCodec(settings)


def _edit_verifier_codec(settings: Any) -> RoleCodec:
    from .openai_visual_verifier import VisualVerifierCodec

    return VisualVerifierCodec(settings, "edit_verifier")


def _generation_verifier_codec(settings: Any) -> RoleCodec:
    from .openai_visual_verifier import VisualVerifierCodec

    return VisualVerifierCodec(settings, "generation_verifier")


def _reference_codec(settings: Any) -> RoleCodec:
    from .openai_reference_verifier import ReferenceCodec

    return ReferenceCodec(settings)


def _identity_codec(settings: Any) -> RoleCodec:
    from .openai_identity_judge import IdentityCodec

    return IdentityCodec(settings)


def _count_codec(settings: Any) -> RoleCodec:
    from .openai_visual_verifier import VisualVerifierCodec

    return VisualVerifierCodec(settings, COUNT_STAGE)


def _source_count_codec(settings: Any) -> RoleCodec:
    from .openai_source_counter import SourceCountCodec

    return SourceCountCodec()


def _sam_concept_codec(settings: Any) -> RoleCodec:
    from .concept_provider_clients import SamConceptCodec

    return SamConceptCodec()


def _model_memory_codec(settings: Any) -> RoleCodec:
    from .model_memory_stage import OpenAIModelMemoryCodec

    return OpenAIModelMemoryCodec()


class _StoreDescriptionCodec:
    @property
    def schemas(self) -> tuple[dict[str, Any], ...]:
        return (DescriptionReply.model_json_schema(),)

    def __call__(self, request: ProviderRequest, admission: CallAdmission) -> StageContract:
        labels = tuple(image.label for image in request.images)
        picture_hashes = tuple(hashlib.sha256(image.data).hexdigest() for image in request.images)
        if (
            request.prompt_revision != DESCRIPTION_PROTOCOL
            or request.system_text != DESCRIPTION_SYSTEM
            or request.schema != self.schemas[0]
            or labels != tuple(map(description_picture_label, picture_hashes))
            or description_request_sha256(request.user_text, picture_hashes)
            != admission.original_sha256
        ):
            raise ValueError("OpenAI store description request differs from its codec")

        def validate(value: Mapping[str, Any]) -> None:
            DescriptionReply.model_validate(value)

        return StageContract(
            DESCRIPTION_PROTOCOL, DESCRIPTION_SYSTEM, self.schemas[0], labels, validate
        )


def _store_description_codec(settings: Any) -> RoleCodec:
    return _StoreDescriptionCodec()


def _generation_count_codec(settings: Any) -> RoleCodec:
    from .openai_visual_verifier import VisualVerifierCodec

    return VisualVerifierCodec(settings, GENERATION_COUNT_STAGE)


def _mark_inventory_codec(settings: Any) -> RoleCodec:
    from .cloud_mark_judge import MarkInventoryCodec

    return MarkInventoryCodec(settings)


REGISTRY: Final[Mapping[Role, Registration]] = MappingProxyType(
    {
        STAGE: Registration(STAGE, SelectionCodec),
        "edit_concept_select": Registration("edit_concept_select", _edit_selection_codec),
        "reference_judge": Registration(
            "reference_judge", _reference_judge_codec, dynamic_schema=True
        ),
        PLANNER_STAGE: Registration(PLANNER_STAGE, _planner_codec),
        REVIEWED_READER_STAGE: Registration(REVIEWED_READER_STAGE, _reviewed_reader_codec),
        MODEL_TEXT_READER_STAGE: Registration(MODEL_TEXT_READER_STAGE, _model_text_reader_codec),
        IMAGE_READER_STAGE: Registration(IMAGE_READER_STAGE, _image_reader_codec),
        MERGED_STAGE: Registration(MERGED_STAGE, _merged_codec),
        "audit": Registration("audit", _audit_codec, dynamic_schema=True),
        "prompt_enhancement": Registration("prompt_enhancement", _enhancement_codec),
        "edit_verifier": Registration("edit_verifier", _edit_verifier_codec, dynamic_schema=True),
        "generation_verifier": Registration(
            "generation_verifier", _generation_verifier_codec, dynamic_schema=True
        ),
        REFERENCE_STAGE: Registration(REFERENCE_STAGE, _reference_codec),
        COUNT_STAGE: Registration(COUNT_STAGE, _count_codec, dynamic_schema=True),
        SOURCE_COUNT_STAGE: Registration(SOURCE_COUNT_STAGE, _source_count_codec),
        SAM_CONCEPT_STAGE: Registration(SAM_CONCEPT_STAGE, _sam_concept_codec),
        MODEL_MEMORY_STAGE: Registration(MODEL_MEMORY_STAGE, _model_memory_codec),
        IDENTITY_STAGE: Registration(IDENTITY_STAGE, _identity_codec),
        DESCRIBE_ROLE: Registration(DESCRIBE_ROLE, _store_description_codec),
        GENERATION_COUNT_STAGE: Registration(
            GENERATION_COUNT_STAGE, _generation_count_codec, dynamic_schema=True
        ),
        MARK_INVENTORY_STAGE: Registration(
            MARK_INVENTORY_STAGE, _mark_inventory_codec, dynamic_schema=True
        ),
    }
)
ACTIVE_ROLES: Final = frozenset(REGISTRY)


def registered_role(role: object) -> Role | None:
    if type(role) is not str:
        return None
    return next((name for name, item in REGISTRY.items() if name == role == item.role), None)


def registered_stage(role: object, mode: object) -> StageIdentity:
    active = registered_role(role)
    if active is None or type(mode) is not str:
        raise ValueError("invalid or unavailable OpenAI stage")
    return StageIdentity.model_validate({"role": active, "mode": mode})


def load_codec(role: object, settings: Any) -> RoleCodec:
    active = registered_role(role)
    if active is None:
        raise ValueError("no registered OpenAI codec")
    return REGISTRY[active].checked(settings)


class Vision(_Profile):
    detail: Literal["high", "low", "auto", "original"]
    mime_types: tuple[Literal["image/png", "image/jpeg"], ...] = Field(min_length=1)
    max_images: Positive
    max_image_bytes: Positive
    max_total_bytes: Positive
    patch_edge_pixels: Positive
    max_patches: Positive
    max_text_bytes: Positive
    # The size every picture is scaled down to before it is sent, as on the other VLM lanes.
    image_transfer: ImageTransferSettings

    @model_validator(mode="after")
    def check_limits(self) -> Self:
        if (
            len(set(self.mime_types)) != len(self.mime_types)
            or self.max_image_bytes > self.max_total_bytes
        ):
            raise ValueError("inconsistent OpenAI image limits")
        if self.image_transfer.max_transfer_bytes > self.max_image_bytes:
            raise ValueError("image_transfer.max_transfer_bytes exceeds OpenAI max_image_bytes")
        # Protocol-bound: a scaled picture is a PNG.
        if "image/png" not in self.mime_types:
            raise ValueError("OpenAI mime_types needs image/png, the format of a scaled picture")
        return self


class RuntimeSlot(_Profile):
    """Reviewed placeholder for a stage-owned transfer unavailable at review time.

    ``reference`` stands for one or more retrieved references of the reference verifier. The
    media authority of the job still has to permit each of them.
    """

    runtime: Literal["source", "candidate", "reference"]


class CountTrialGrant(_Profile):
    """Qualification purpose sealed to a registered set, exact trial and claim text."""

    set_sha256: Digest
    request_id: StrictStr = Field(pattern=r"^[a-z0-9][a-z0-9._-]{0,63}\.[0-9]{1,2}$")
    claim_sha256: Digest

    @property
    def registration_sha256(self) -> str:
        record = {"schema": "openai-edit-count-trial-v1", **self.model_dump(mode="json")}
        payload = json.dumps(record, sort_keys=True, separators=(",", ":")).encode()
        return hashlib.sha256(payload).hexdigest()


class CallAdmission(StageIdentity):
    original_sha256: Digest
    source_receipts: tuple[Digest, ...] = ()
    runtime_job: StrictStr | None = None
    runtime_proof: Digest | None = Field(default=None, repr=False)
    count_trial: CountTrialGrant | None = Field(
        default=None, exclude_if=lambda value: value is None
    )


class AttemptIdentity(_Profile):
    admission: CallAdmission
    logical_id: StrictStr = Field(min_length=1)
    ordinal: Annotated[StrictInt, Field(ge=0)]
    deadline: StrictFloat = Field(allow_inf_nan=False)


class JobKey(_Profile):
    mode: Mode
    original_sha256: Digest


class RoleTransfer(_Profile):
    """The ordered images one role may send. No other role inherits them."""

    role: Role
    receipts: tuple[Digest | RuntimeSlot, ...] = Field(min_length=1)
    count_trial: CountTrialGrant | None = Field(
        default=None, exclude_if=lambda value: value is None
    )

    @model_validator(mode="after")
    def require_exact_count_trial_media(self) -> Self:
        if self.count_trial is not None and (
            self.role != COUNT_STAGE or any(isinstance(item, RuntimeSlot) for item in self.receipts)
        ):
            raise ValueError("an OpenAI COUNT trial needs exact qualification media")
        return self


class JobGrant(JobKey):
    roles: tuple[Role, ...] = Field(min_length=1)
    parent: JobKey | None
    transfers: tuple[RoleTransfer, ...]

    @model_validator(mode="after")
    def validate_scope(self) -> Self:
        if len(set(self.roles)) != len(self.roles) or any(
            self.mode not in ROLE_CONTRACTS[role].modes for role in self.roles
        ):
            raise ValueError("invalid OpenAI role scope")
        if self.parent is not None and (self.mode != "edit" or self.parent.mode != "generate"):
            raise ValueError("only edits can link to a generation")
        if self.mode == "generate" and self.receipts("edit_planner"):
            raise ValueError("generation planning is text-only")
        if MERGED_STAGE in self.roles:
            # A correction of a generated picture reuses that job's plan, so the merged call never
            # waits for a runtime SOURCE.
            shown = self.receipts(MERGED_STAGE)
            if len(shown) != (1 if self.mode == "edit" else 0) or any(
                isinstance(slot, RuntimeSlot) for slot in shown
            ):
                raise ValueError(
                    "OpenAI merged_vlm needs one exact SOURCE receipt for an edit and none for a "
                    "generation"
                )
        bound = [item.role for item in self.transfers]
        if len(set(bound)) != len(bound) or not set(bound) <= set(self.roles):
            raise ValueError("OpenAI transfers need one entry per granted role")
        trial = self.count_trial
        if trial is not None and (
            self.parent is not None
            or self.roles != (COUNT_STAGE,)
            or self.original_sha256 != trial.registration_sha256
        ):
            raise ValueError("OpenAI COUNT trial grant must bind only its standalone registration")
        for role in self.roles:
            if role == "reference_judge" and (
                len(self.receipts(role)) < 2
                or any(isinstance(item, RuntimeSlot) for item in self.receipts(role))
            ):
                raise ValueError("OpenAI reference_judge requires exact SOURCE and sample receipts")
            if role == "reference_judge":
                receipts = self.receipts(role)
                source = receipts[0]
                if receipts[-1] == source or any(
                    left == right == source for left, right in pairwise(receipts)
                ):
                    raise ValueError("OpenAI reference_judge SOURCE must lead each nonempty group")
            if role == MODEL_MEMORY_STAGE and self.receipts(role) != (
                RuntimeSlot(runtime="candidate"),
            ):
                raise ValueError("OpenAI model_memory needs its generated candidate slot")
            if role == MARK_INVENTORY_STAGE and self.receipts(role)[1:] != (
                RuntimeSlot(runtime="candidate"),
            ):
                raise ValueError("OpenAI mark_inventory needs SOURCE and then its candidate slot")
            if role == IDENTITY_STAGE:
                if self.receipts(role) != (
                    RuntimeSlot(runtime="candidate"),
                    RuntimeSlot(runtime="reference"),
                ):
                    raise ValueError("OpenAI identity needs ordered candidate and reference slots")
                continue
            if role == REFERENCE_STAGE:
                # A candidate is what the second look adds. Without it the grant permits the first
                # check and its refills only.
                kinds = [getattr(slot, "runtime", None) for slot in self.receipts(role)]
                if kinds not in (["reference"], ["candidate", "reference"]):
                    raise ValueError("OpenAI reference verifier needs its runtime reference slots")
                continue
            spec, count = ROLE_CONTRACTS[role], len(self.receipts(role))
            for index, slot in enumerate(self.receipts(role)):
                if isinstance(slot, RuntimeSlot):
                    if slot.runtime == "source" and (self.parent is None or index != 0):
                        raise ValueError("invalid runtime source position or parent")
                    if slot.runtime == "source" and role == COUNT_STAGE:
                        raise ValueError("the count role takes no runtime source")
                    if slot.runtime == "reference":
                        raise ValueError("runtime references belong to the reference verifier")
                    if slot.runtime == "candidate" and not (
                        (
                            role
                            in ("generation_verifier", GENERATION_COUNT_STAGE, MODEL_MEMORY_STAGE)
                            and index == 0
                        )
                        or (role == "edit_verifier" and index == 1)
                        or (role in (COUNT_STAGE, MARK_INVENTORY_STAGE) and index == 1)
                    ):
                        raise ValueError("invalid runtime candidate role or position")
            if count < spec.minimum_images:
                raise ValueError("OpenAI image role requires its source receipts")
            if spec.maximum_images is not None and count > spec.maximum_images:
                raise ValueError("OpenAI role cannot transfer that many images")
        return self

    def receipts(self, role: Role) -> tuple[str | RuntimeSlot, ...]:
        """What ``role`` may send, empty for a role without an entry."""
        return next((item.receipts for item in self.transfers if item.role == role), ())

    @property
    def count_trial(self) -> CountTrialGrant | None:
        return next((item.count_trial for item in self.transfers if item.role == COUNT_STAGE), None)

    def call_slots(self, role: Role, count: int, *, candidate: bool) -> tuple[Any, ...]:
        """The slots of one call. The reference slot of each comparison role can repeat."""
        slots = self.receipts(role)
        if role == IDENTITY_STAGE:
            return (*slots[:1], *slots[1:] * (count - 1)) if candidate and count >= 2 else ()
        lead = slots[:-1] if candidate else ()
        if role != REFERENCE_STAGE or count <= len(lead):
            return slots
        return (*lead, *slots[-1:] * (count - len(lead)))

    def permits(self, admission: CallAdmission) -> bool:
        slots = self.receipts(admission.role)
        if admission.role == "reference_judge":
            offered = admission.source_receipts
            if not offered:
                slots = ()
            else:
                if not slots:
                    return False
                starts = [index for index, receipt in enumerate(slots) if receipt == slots[0]]
                starts.append(len(slots))
                if not any(slots[start:end] == offered for start, end in pairwise(starts)):
                    return False
                slots = offered
        if admission.role == IDENTITY_STAGE:
            if len(admission.source_receipts) < ROLE_CONTRACTS[IDENTITY_STAGE].minimum_images:
                return False
            slots = self.call_slots(IDENTITY_STAGE, len(admission.source_receipts), candidate=True)
        elif admission.role == REFERENCE_STAGE and admission.source_receipts:
            # Which picture fills which slot is proved by the ledger's seal over these receipts.
            slots = self.call_slots(
                REFERENCE_STAGE, len(admission.source_receipts), candidate=False
            )
        elif admission.role in SOURCE_ONLY_ROLES and len(admission.source_receipts) == 1:
            # A placement or a mark inventory call shows SOURCE alone. The role adapter binds
            # which stage may do so.
            slots = slots[:1]
        return (
            (self.mode, self.original_sha256) == (admission.mode, admission.original_sha256)
            and admission.role in self.roles
            and admission.count_trial == self.count_trial
            and len(slots) == len(admission.source_receipts)
            and all(
                isinstance(slot, RuntimeSlot) or slot == actual
                for slot, actual in zip(slots, admission.source_receipts, strict=True)
            )
        )


class GrantTable(_Profile):
    variants: tuple[Digest, ...] = Field(min_length=1)
    grants: tuple[JobGrant, ...] = Field(min_length=1)


class Capability(_Profile):
    """The reviewed row is explicit even for an arm that transfers no images."""

    model_id: StrictStr
    max_input_tokens: Positive
    max_output_tokens: Positive
    image_token_multiplier: Money
    vision: Vision | None


class Prices(_Profile):
    """Standard service, dollars per million. Cache writes can exceed fresh input."""

    input: Rate
    cached_input: Rate
    cache_write: Rate
    output: Rate
    long_context_threshold: Positive
    long_input_factor: Money
    long_output_factor: Money

    @model_validator(mode="after")
    def ordered(self) -> Self:
        if not self.cached_input <= self.input <= self.cache_write:
            raise ValueError("invalid cache price order")
        if min(self.long_input_factor, self.long_output_factor) < 1:
            raise ValueError("long context multipliers cannot discount the reservation")
        return self


def _path(value: str, roots: set[str]) -> None:
    parts = PurePosixPath(value).parts
    if (
        len(parts) < 2
        or parts[0] not in roots
        or ".." in parts
        or value != "/".join(parts)
        or ":" in value
        or "\\" in value
        or any(part.endswith((" ", ".")) for part in parts)
    ):
        raise ValueError("openai_vlm needs a normalized project path")


class Ledger(_Profile):
    path: StrictStr
    sqlite_driver: Literal["stdlib", "pysqlite3"]
    sqlite_minimum_version: StrictStr
    sqlite_accepted_risk: StrictStr | None
    busy_timeout_ms: Positive

    def sqlite_policy(self) -> SqlitePolicy:
        return SqlitePolicy(
            self.sqlite_driver, self.sqlite_minimum_version, self.sqlite_accepted_risk
        )

    @model_validator(mode="after")
    def check(self) -> Self:
        _path(self.path, {"runs", ".tmp"})
        self.sqlite_policy()
        return self


class Window(_Profile):
    authorizing_decision: StrictStr = Field(pattern=r"^[1-9][0-9]{0,5}$")
    arm_id: StrictStr = Field(pattern=r"^[a-z0-9_-]{3,64}$")
    max_window_calls: StrictInt = Field(ge=1, le=CALL_LIMIT_STORAGE_BOUND)
    role_limits: dict[Role, Positive]
    max_calls_per_job: StrictInt = Field(ge=1, le=CALL_LIMIT_STORAGE_BOUND)
    max_window_usd: Rate
    job_manifest_path: StrictStr
    job_manifest_sha256: StrictStr = Field(pattern=r"^[0-9a-f]{64}$")

    @model_validator(mode="after")
    def check(self) -> Self:
        _path(self.job_manifest_path, {"configs"})
        if not self.role_limits or any(
            cap > self.max_calls_per_job for cap in self.role_limits.values()
        ):
            raise ValueError("OpenAI needs finite role allowances within the job limit")
        if self.max_calls_per_job > self.max_window_calls:
            raise ValueError("OpenAI job limit exceeds its window")
        return self


def _endpoint(value: str) -> None:
    """Accept an unambiguous origin and optional API prefix, without URL credentials."""
    if not value.isascii() or not value.isprintable() or any(c in value for c in " \\?#%@"):
        raise ValueError("invalid API URL")
    url = urlsplit(value)
    host = url.hostname
    if (
        not host
        or url.scheme not in {"https", "http"}
        or any(not (c.isalnum() or c in ".-_:") for c in host)
    ):
        raise ValueError("expected an HTTPS or loopback HTTP endpoint")
    authority = f"[{host}]" if ":" in host else host
    if url.port is not None:
        if url.port == 0:
            raise ValueError("invalid API port")
        authority += f":{url.port}"
    if (
        value != f"{url.scheme}://{authority}{url.path}"
        or any(part in {"", ".", ".."} for part in url.path.split("/")[1:])
        or any(not (c.isalnum() or c in "-._~/") for c in url.path)
    ):
        raise ValueError("API endpoint must have a canonical authority and path")
    if url.scheme == "http" and host != "localhost" and not is_loopback_ip_literal(host):
        raise ValueError("cleartext transport requires loopback")


class PlannerAttempts(_Profile):
    repair_attempts: StrictInt = Field(ge=0)
    fresh_attempts: StrictInt = Field(ge=0)
    # Decision 1083, as on Claude: further identical calls after the provider refused one, counted
    # apart from ``fresh_attempts``. 0 = the plan stops at once with ``planner_safety_blocked``.
    fresh_attempts_after_safety_block: StrictInt = Field(ge=0)

    @property
    def calls_per_leg(self) -> int:
        return (
            1 + self.repair_attempts + self.fresh_attempts + self.fresh_attempts_after_safety_block
        )


class MergedCalls(_Profile):
    """What one job's merged step may send beyond its first call."""

    # Protocol-bound upper limit: the stored merged evidence records at most one repair.
    max_repair_calls: StrictInt = Field(ge=0, le=MAX_MERGED_REPAIR_CALLS)
    # The text-only calls of one rewrite check; 0 exactly when the profile makes none.
    max_check_calls: StrictInt = Field(ge=0)

    @property
    def calls_per_job(self) -> int:
        return 1 + self.max_repair_calls + self.max_check_calls


class EditVerifierMediaSettings(_Profile):
    reference_media: EditReferenceMode


class OpenAIVlmSettings(_Profile):
    model: StrictStr
    capability: Capability
    tls_ca_bundle_file: StrictStr | None
    max_retry_after_seconds: RetryWait
    base_url: StrictStr
    wire_api: Literal["responses", "chat_completions"]
    credential_required: StrictBool
    api_key_file: StrictStr | None = Field(repr=False)
    require_metadata: StrictBool
    require_service_tier: StrictBool
    require_store: StrictBool
    timeout_seconds: StrictFloat = Field(gt=0, allow_inf_nan=False)
    max_retries: StrictInt = Field(ge=0)
    max_request_bytes: Positive
    max_response_bytes: Positive
    max_output_tokens: Positive
    reasoning_effort: Literal["none", "low", "medium", "high", "xhigh", "max"]
    prices_usd_per_mtok: Prices
    window: Window
    ledger: Ledger
    planner: PlannerAttempts | None = Field(default=None, exclude_if=lambda value: value is None)
    edit_verifier: EditVerifierMediaSettings | None = Field(
        default=None, exclude_if=lambda value: value is None
    )
    merged: MergedCalls | None = Field(default=None, exclude_if=lambda value: value is None)

    @model_validator(mode="after")
    def coherent(self) -> Self:
        if (MERGED_STAGE in self.window.role_limits) != (self.merged is not None):
            raise ValueError("OpenAI merged_vlm requires its explicit openai_vlm.merged settings")
        if (
            self.merged is not None
            and self.window.role_limits[MERGED_STAGE] < self.merged.calls_per_job
        ):
            raise ValueError(
                "openai_vlm.window.role_limits.merged_vlm cannot hold one merged call, its "
                "repair and its rewrite check"
            )
        if (PLANNER_STAGE in self.window.role_limits) != (self.planner is not None):
            raise ValueError("OpenAI edit_planner requires its explicit planner attempt settings")
        if ("edit_verifier" in self.window.role_limits) != (self.edit_verifier is not None):
            raise ValueError("OpenAI edit_verifier requires its explicit reference media settings")
        if self.planner is not None:
            # The standalone service implements one lineage-preserving repair. Generation
            # and its linked edit reserve separate sequences on the same parent.
            if self.planner.repair_attempts > 1:
                raise ValueError("the standalone planner supports at most one repair")
            planner_calls = 2 * self.planner.calls_per_leg
            if self.window.role_limits[PLANNER_STAGE] < planner_calls:
                raise ValueError("OpenAI planner role cap must cover both linked legs")
        _endpoint(self.base_url)
        # Null is checked too: loopback HTTPS has no public CA and needs an explicit bundle.
        validate_ca_bundle_setting(self.tls_ca_bundle_file, base_url=self.base_url, label="OpenAI")
        vision = self.capability.vision
        if vision is not None:
            if self.wire_api == "chat_completions" and vision.detail == "original":
                raise ValueError("unsupported Chat image detail")
            if (
                vision.max_text_bytes > self.capability.max_input_tokens
                or vision.max_text_bytes + 4 * ((vision.max_total_bytes + 2) // 3)
                > self.max_request_bytes
            ):
                raise ValueError("invalid OpenAI image request budget")
        for role in self.window.role_limits:
            spec = ROLE_CONTRACTS[role]
            if spec.minimum_images and (vision is None or spec.minimum_images > vision.max_images):
                raise ValueError("OpenAI role requires reviewed image capability")
        if self.credential_required != (self.api_key_file is not None):
            raise ValueError("OpenAI credential requirement and key path disagree")
        if self.api_key_file is not None:
            _path(self.api_key_file, {".secrets"})
            if len(PurePosixPath(self.api_key_file).parts) != 2:
                raise ValueError("OpenAI needs a direct credential child")
        validate_openai_model_identifier(self.model)
        if self.window.max_window_usd == 0 and (
            self.prices_usd_per_mtok.cache_write or self.prices_usd_per_mtok.output
        ):
            raise ValueError("positive OpenAI prices require a positive window")
        if self.model != self.capability.model_id:
            raise ValueError("OpenAI model identity conflicts with the reviewed capability")
        if self.max_output_tokens > self.capability.max_output_tokens:
            raise ValueError("OpenAI output cap exceeds model capability")
        if self.max_retries >= self.window.max_calls_per_job:
            raise ValueError("OpenAI job cap cannot hold the configured attempts")
        if vision is None and self.max_request_bytes > self.capability.max_input_tokens:
            raise ValueError("OpenAI text byte budget exceeds reviewed input capacity")
        return self

    def accepts_edit_verifier_images(self, count: int) -> bool:
        """Apply the configured media mode and reviewed wire capacity to an exact slot count."""

        lead = len(EDIT_LEAD_LABELS)
        vision = self.capability.vision
        verifier = self.edit_verifier
        return (
            verifier is not None
            and vision is not None
            and lead <= count <= vision.max_images
            and (count == lead or verifier.reference_media == EXACT_USER_ROSTER)
        )

    def grant(self) -> dict[str, Any]:
        """A manifest pins the spend rules and destination, including the ledger path."""
        return self.model_dump(
            mode="json",
            exclude={"window": {"job_manifest_path", "job_manifest_sha256"}, "api_key_file": True},
        )

    @property
    def grant_sha256(self) -> str:
        data = json.dumps(self.grant(), sort_keys=True, separators=(",", ":"))
        return hashlib.sha256(data.encode()).hexdigest()

    def registered(
        self, paths: ProjectPaths, *, audit_calls: int = AUDIT_READING_CALLS
    ) -> dict[tuple[Mode, str], JobGrant]:
        return self.resolve_grant(paths, audit_calls=audit_calls)[0]

    def reviewed_transport(self, paths: ProjectPaths) -> tuple[ssl.SSLContext | bool, str]:
        """Produce the grant row for review, including the loaded private trust set."""
        bundle = resolve_ca_bundle(paths, self.tls_ca_bundle_file)
        verify = client_verify(bundle)
        variant = self.grant_sha256
        if isinstance(verify, ssl.SSLContext):
            # Pin the loaded trust anchors. Reopening the PEM after admission would race rotation.
            roots = sorted(
                hashlib.sha256(cert).digest() for cert in verify.get_ca_certs(binary_form=True)
            )
            if not roots:
                raise ValueError("OpenAI private trust needs CA certificates")
            variant = hashlib.sha256(bytes.fromhex(variant) + b"".join(roots)).hexdigest()
        return verify, variant

    def resolve_grant(
        self, paths: ProjectPaths, *, audit_calls: int = AUDIT_READING_CALLS
    ) -> tuple[dict[tuple[Mode, str], JobGrant], ssl.SSLContext | bool, str]:
        """``audit_calls`` is what one audit of the loaded profile needs.

        Only the profile knows its placement mode, so the load passes it and refuses a role
        allowance its linked grants cannot live on. The ledger opens an already loaded profile.
        """
        verify, variant = self.reviewed_transport(paths)
        window = self.window
        path = paths.resolve(
            window.job_manifest_path, approved_directories={"configs"}, require_exists=True
        )
        try:
            with path.open("rb") as stream:
                data = stream.read(MAX_MANIFEST_BYTES + 1)
        except OSError:
            raise ValueError("OpenAI manifest unavailable") from None
        accepted: list[GrantTable] = []

        def read_limits(value: object) -> str:
            limits = GrantTable.model_validate(value)
            if len(set(limits.variants)) != len(limits.variants) or variant not in limits.variants:
                raise ValueError("OpenAI variant outside approved manifest")
            accepted.append(limits)
            return variant

        parsed = parse_job_manifest(
            data,
            rules=ManifestRules(
                schema=MANIFEST_SCHEMA,
                legacy_schema=None,
                legacy_decisions=frozenset(),
                modes=("generate", "edit"),
            ),
            pinned_sha256=window.job_manifest_sha256,
            decision=window.authorizing_decision,
            window_calls=window.max_window_calls,
            parse_limits=read_limits,
            expected_limits=variant,
            fail=ValueError,
        )
        (limits,) = accepted
        jobs = {(g.mode, g.original_sha256): g for g in limits.grants}
        if len(jobs) != len(limits.grants) or set(jobs) != set(parsed.jobs):
            raise ValueError("OpenAI job scopes disagree")
        parent_demand: Counter[tuple[Mode, str, Role]] = Counter()
        for grant in jobs.values():
            if grant.parent and (grant.parent.mode, grant.parent.original_sha256) not in jobs:
                raise ValueError("unregistered OpenAI parent")
            if not set(grant.roles) <= self.window.role_limits.keys():
                raise ValueError("unbudgeted OpenAI role")
            for role in grant.roles:
                if role == "edit_verifier" and not self.accepts_edit_verifier_images(
                    len(grant.receipts(role))
                ):
                    raise ValueError("OpenAI edit verifier grant exceeds its enabled media scope")
                if role in (COUNT_STAGE, GENERATION_COUNT_STAGE):
                    parent = grant.parent or grant
                    parent_demand[parent.mode, parent.original_sha256, role] += 1
                    continue
                if role == MERGED_STAGE:
                    assert self.merged is not None  # ``coherent`` ties the block to the role.
                    if grant.receipts(role) and self.capability.vision is None:
                        raise ValueError("OpenAI merged_vlm SOURCE requires image capability")
                    parent = grant.parent or grant
                    calls = self.merged.calls_per_job
                    parent_demand[parent.mode, parent.original_sha256, role] += calls
                    continue
                if role not in ("audit", "prompt_enhancement"):
                    continue
                parent = grant.parent or grant
                # One audit, or one rewrite and one ledger check.
                calls = (
                    audit_calls
                    if role == "audit"
                    else ENHANCER_REWRITE_CALLS + ENHANCER_LEDGER_CALLS
                )
                parent_demand[parent.mode, parent.original_sha256, role] += calls
                receipts = grant.receipts(role)
                vision = self.capability.vision
                # An audit may wait for its linked generation's picture (``validate_scope`` allows
                # only slot 0, SOURCE). Every other picture is an exact reviewed receipt.
                if (
                    role != "audit"
                    and any(isinstance(receipt, RuntimeSlot) for receipt in receipts)
                ) or (receipts and (vision is None or len(receipts) > vision.max_images)):
                    raise ValueError(f"OpenAI {role} requires exact reviewed image receipts")
            if self.planner is not None and PLANNER_STAGE in grant.roles:
                receipts = grant.receipts(PLANNER_STAGE)
                if receipts and (
                    self.capability.vision is None
                    or any(isinstance(receipt, RuntimeSlot) for receipt in receipts)
                ):
                    raise ValueError("OpenAI planner requires an exact reviewed SOURCE receipt")
        if any(
            demand > self.window.role_limits[role] for (_, _, role), demand in parent_demand.items()
        ):
            raise ValueError("OpenAI lane role allowance cannot cover its linked job grants")
        granted_roles = {role for job in jobs.values() for role in job.roles}
        for role in REGISTRY:
            if role in self.window.role_limits and role not in granted_roles:
                raise ValueError(f"OpenAI {role} requires a registered job grant")
        return jobs, verify, variant


def strict_format(schema: Any, role: Role = STAGE) -> dict[str, Any]:
    """Project closed stage schemas. Validate replies locally against the original.

    Protocol limits from the lead's Structured Outputs guide summary. Inline local,
    non-recursive definitions so size accounting measures exactly what goes on wire.
    """
    if (
        type(role) is not str
        or role not in ROLE_CONTRACTS
        or type(schema) is not dict
        or schema.get("type") != "object"
    ):
        raise ValueError("OpenAI requires an object root and known format")
    definitions = schema.get("$defs", {})
    if type(definitions) is not dict or ("$defs" in schema and not definitions):
        raise ValueError("invalid OpenAI definitions")
    for name in definitions:
        if type(name) is not str or not name or "/" in name or "~" in name:
            raise ValueError("invalid OpenAI definition name")
    used: set[str] = set()
    properties = enum_count = characters = 0

    def project(node: Any, depth: int, active: frozenset[str]) -> dict[str, Any]:
        nonlocal properties, enum_count, characters
        if type(node) is not dict or depth > 10:
            raise ValueError("OpenAI schema nesting or node unsupported")
        local = node.copy()
        for annotation in ("title", "description"):
            if annotation in local and type(local.pop(annotation)) is not str:
                raise ValueError("invalid schema annotation")
        if local.get("default", False) is None:
            del local["default"]
        if set(local) == {"$ref"}:
            ref = local["$ref"]
            if type(ref) is not str or not ref.startswith("#/$defs/"):
                raise ValueError("invalid OpenAI reference")
            name = ref.removeprefix("#/$defs/")
            if name not in definitions or name in active:
                raise ValueError("recursive or missing OpenAI definition")
            used.add(name)
            return project(definitions[name], depth, active | {name})
        if set(local) == {"anyOf"}:
            branches = local["anyOf"]
            if type(branches) is not list or not branches:
                raise ValueError("invalid OpenAI alternatives")
            return {"anyOf": [project(child, depth + 1, active) for child in branches]}
        kind = local.get("type")
        if kind == "object" and set(local) == {
            "type",
            "properties",
            "required",
            "additionalProperties",
        }:
            fields = local["properties"]
            if (
                local["additionalProperties"] is not False
                or type(fields) is not dict
                or not fields
                or type(local["required"]) is not list
                or len(local["required"]) != len(fields)
                or any(type(key) is not str for key in local["required"])
                or set(local["required"]) != set(fields)
                or any(type(key) is not str or not key for key in fields)
            ):
                raise ValueError("OpenAI requires closed objects and every property required")
            properties += len(fields)
            characters += sum(map(len, fields))
            if properties > 5_000 or characters > 120_000:
                raise ValueError("unsupported OpenAI strict schema size")
            local["properties"] = {
                key: project(child, depth + 1, active) for key, child in fields.items()
            }
            return local
        if kind == "array" and set(local) <= {"type", "items", "minItems", "maxItems"}:
            if "items" not in local:
                raise ValueError("missing OpenAI array items")
            for key in ("minItems", "maxItems"):
                if key in local and (type(local[key]) is not int or local[key] < 0):
                    raise ValueError("invalid OpenAI array bound")
            if "maxItems" in local and local.get("minItems", 0) > local["maxItems"]:
                raise ValueError("inconsistent OpenAI array bounds")
            local["items"] = project(local["items"], depth + 1, active)
            return local
        if kind in ("boolean", "null") and set(local) == {"type"}:
            return local
        if kind in ("integer", "number") and set(local) <= {"type", "minimum", "maximum"}:
            for key in ("minimum", "maximum"):
                if key in local and not (
                    type(local[key]) is int
                    or (type(local[key]) is float and math.isfinite(local[key]))
                ):
                    raise ValueError("invalid numeric limit")
            if "minimum" in local and "maximum" in local and local["minimum"] > local["maximum"]:
                raise ValueError("invalid numeric limits")
            return local
        if kind == "string":
            if "const" in local and "enum" not in local:
                local["enum"] = [local.pop("const")]
            if "enum" in local:
                choices = local["enum"]
                if (
                    type(choices) is not list
                    or not choices
                    or any(type(value) is not str or not value for value in choices)
                    or len(set(choices)) != len(choices)
                ):
                    raise ValueError("OpenAI schema needs distinct string choices")
                size = sum(map(len, choices))
                if len(choices) > 250 and size > 15_000:
                    raise ValueError("OpenAI schema enum too large")
                enum_count += len(choices)
                characters += size
                if enum_count > MAX_STRICT_ENUM_CHOICES or characters > 120_000:
                    raise ValueError("unsupported OpenAI strict enum size")
            if "pattern" in local and (
                type(local["pattern"]) is not str or local["pattern"] != r"^[0-9a-f]{64}$"
            ):
                raise ValueError("unreviewed strict schema pattern")
            for key in ("minLength", "maxLength"):
                if key in local and (type(local[key]) is not int or local[key] < 0):
                    raise ValueError("invalid OpenAI string bound")
            if "maxLength" in local and local.get("minLength", 0) > local["maxLength"]:
                raise ValueError("inconsistent OpenAI string bounds")
            if set(local) <= {"type", "enum", "pattern", "minLength", "maxLength"}:
                # Preserve selector bytes. Enforce other roles' lengths locally.
                if role != STAGE:
                    local.pop("minLength", None)
                    local.pop("maxLength", None)
                return local
        raise ValueError("unsupported OpenAI strict schema keyword or shape")

    try:
        root = project(
            {key: value for key, value in schema.items() if key != "$defs"}, 1, frozenset()
        )
    except RecursionError:
        raise ValueError("recursive or excessive OpenAI schema") from None
    if used != set(definitions):
        raise ValueError("unreachable OpenAI definition")
    return {"type": "json_schema", "strict": True, "name": role, "schema": root}


def _selection_schemas(selection: Any) -> tuple[dict[str, Any], ...]:
    from .concept_selection_prompts import (
        RELATIONS,
        batch_roster,
        batch_schema,
        resolve_selection_prompt,
        wire_ids,
    )

    limits = selection.batch
    prompt, _ = resolve_selection_prompt(
        selection.prompt_id,
        selection.prompt_sha256,
        selection.pick_relations,
        batch=limits is not None,
    )
    max_pool = selection.max_pool_candidates
    reason = selection.max_reason_characters
    if limits is None:
        return (prompt.schema(wire_ids(max_pool), reason),)
    candidates = min(limits.max_candidates_per_call, limits.max_keywords_per_call * max_pool)
    if candidates * len(RELATIONS) > MAX_STRICT_ENUM_CHOICES:
        raise ValueError("unsupported OpenAI selector batch schema enum size")
    keywords = min(limits.max_keywords_per_call, candidates)
    each, remainder = divmod(candidates, keywords)
    schemas: tuple[dict[str, Any], ...] = (
        batch_schema(batch_roster([each + (i < remainder) for i in range(keywords)]), reason),
    )
    if limits.on_invalid_reply == "split_to_single":
        schemas += (prompt.schema(wire_ids(min(max_pool, candidates)), reason),)
    return schemas


def check_selection_schema(selection: Any) -> None:
    for schema in _selection_schemas(selection):
        strict_format(schema)
