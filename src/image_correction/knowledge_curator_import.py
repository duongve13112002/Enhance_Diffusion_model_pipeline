"""Curator import path: reference images become pending-review drafts, never approved records.

Two inputs are supported. A curated folder plus catalogue CSV (the user-approved format) is
turned into the linked record set of the knowledge-v1 contract. A pre-approved JSONL and ZIP
set is re-imported with every approval stripped. Both end in the same fail-closed pipeline:
the real ``KnowledgeImportValidator`` (bytes-detected raster images, hashes, limits, link
closure) and ``KnowledgeStore.import_validated`` (audit CREATE and IMPORT events). The API
``POST /imports`` route refuses asset records by design, so the store is the supported
asset entry point. Nothing here approves, activates or indexes a record.
"""

from __future__ import annotations

import csv
import dataclasses
import hashlib
import io
import re
import shutil
import string
import tempfile
import unicodedata
import zipfile
from collections import defaultdict
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path, PurePosixPath, PureWindowsPath
from typing import Annotated, Any, Literal
from urllib.parse import urlsplit

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    StrictBool,
    StrictInt,
    ValidationError,
    field_validator,
    model_validator,
)

from image_correction.config import MAX_CONFIG_BYTES
from image_correction.contracts import RegistryId
from image_correction.knowledge_contracts import (
    ApplicabilityPayload,
    AssertionPayload,
    AssetPayload,
    ConceptPayload,
    EdgePayload,
    FacetState,
    FacetValue,
    KnowledgeContractError,
    KnowledgeDomain,
    KnowledgeLifecycleState,
    KnowledgePayload,
    KnowledgeRecord,
    KnowledgeRecordKind,
    ProvenanceActivityPayload,
    PublisherPayload,
    ReviewDecision,
    ReviewState,
    RightsPolicyPayload,
    SourceDocumentPayload,
    TransferPolicyPayload,
    canonical_json_bytes,
    knowledge_payload_sha256,
    payload_identity,
)
from image_correction.knowledge_curator_pin import PIN_FILE_PATTERN, PIN_MAX_CHARS
from image_correction.knowledge_declared_names_settings import DeclaredNamesSettings
from image_correction.knowledge_import import (
    KnowledgeImportError,
    KnowledgeImportLimits,
    KnowledgeImportValidator,
    ValidatedKnowledgeImport,
    ValidatedRaster,
    validate_raster_image,
)
from image_correction.knowledge_store import (
    KnowledgeStore,
    KnowledgeStoreError,
)
from image_correction.knowledge_text_projection import max_v3_description_characters
from image_correction.paths import ProjectPathError, resolve_project_path, resolve_project_root
from image_correction.references import (
    MAX_CONCEPT_DESCRIPTION_CHARACTERS,
    MAX_CONCEPT_LABEL_CHARACTERS,
    STANDARD_PROHIBITED_TRANSFERS,
    AssertionStatus,
    ConceptKind,
    ReferenceAssertion,
    ReferenceAsset,
    ReferenceConcept,
    ReferenceRole,
    RightsAction,
    RightsDecision,
    RightsPolicy,
    TransferPolicy,
)
from image_correction.rights_classes import MAX_RIGHTS_CLASSES, validate_rights_class_name
from image_correction.safe_artifact_io import read_at_most
from image_correction.vlm_runtime import VlmStageRole
from image_correction.wp8_contracts import WP8ContractError, load_strict_yaml

PROFILE_SCHEMA_VERSION = "knowledge-curator-import-v1"
REPORT_SCHEMA_VERSION = "knowledge-curator-import-report-v1"
PROFILE_SECTION = "knowledge_curator_import"
# Protocol-bound: the user-approved catalogue schema (2026-10-11); any other column fails.
CATALOGUE_COLUMNS = ("file", "concept", "aliases", "source_url", "author", "license")
# Protocol-bound: the only predicate the text projection and retrieval frames understand.
DEPICTS_PREDICATE = "depicts"
# Safety-bound: a share-alike licence duty is stated, never inferred away.
_ID_DIGEST_CHARS = 16
_CONCEPT_ID_SUFFIX_CHARS = 12
# Protocol-bound: ZIP local header (30), central header (46) and end record (22) sizes.
_ZIP_MEMBER_OVERHEAD_BYTES = 30 + 46
_ZIP_ARCHIVE_OVERHEAD_BYTES = 22
_ZIP_EPOCH = (1980, 1, 1, 0, 0, 0)
_ZIP_REGULAR_FILE_MODE = 0o100600 << 16
# Protocol-bound: file suffix per structurally validated raster media type.
_MEDIA_SUFFIX = {"image/png": "png", "image/jpeg": "jpg", "image/webp": "webp"}
# Safety-bound: grants a licence or rights-class row may never carry itself. Cloud transfer is
# one deployment-wide choice, the profile's ``cloud_use`` (decisions 315, 498), never a row.
_REFUSED_LICENSE_GRANTS = frozenset({RightsAction.SEND_TO_CLOUD})
# Protocol-bound: the two values of the profile's ``cloud_use`` key.
CLOUD_USE_VALUES = ("denied", "granted")
CloudUse = Literal["denied", "granted"]
# Safety-bound (R-230): the only licence families a profile may allowlist. CC0-1.0, and CC BY or
# CC BY-SA 2.0, 2.5, 3.0 and 4.0; jurisdiction ports (two-letter country suffix) exist only for
# the 2.x and 3.0 versions. Public-domain marks, NC and ND ids match nothing here.
_LICENSE_ID = re.compile(
    r"(?P<family>CC0)-1\.0|CC-BY(?P<sa>-SA)?-(?:4\.0|(?:2\.0|2\.5|3\.0)(?:-(?P<port>[A-Z]{2}))?)"
)
# The licence marks a refusal names (``NC``, ``ND``, public-domain marks) are the profile's own
# ``refused_license_marks`` (decision 589): they only word the message, the allowlist above gates.
_LICENSE_MARK = re.compile(r"[A-Z]+")
# Safety-bound: two-letter licence elements that are never a jurisdiction port (`CC-BY-3.0-NC` is
# an NC licence, not a port). Unknown country codes remain a profile-author residual (review P3).
_NON_PORT_SUFFIXES = frozenset({"NC", "ND", "PD", "SA", "BY"})
# Safety-bound floor of the curator PIN minimum length; its upper end is the vault's own
# parser bound (``PIN_MAX_CHARS``), a longer minimum could never be satisfied.
PIN_MIN_LENGTH_FLOOR = 6
_HOSTNAME = re.compile(r"^[a-z0-9]([a-z0-9.-]{0,251}[a-z0-9])?$")
_NETWORK_LOCATOR = re.compile(r"^[A-Za-z][A-Za-z0-9+.-]*://")
_SHARED_KINDS = frozenset({KnowledgeRecordKind.PUBLISHER, KnowledgeRecordKind.CONCEPT})
_MESSAGE_VALUE_CHARS = 64


class CuratorImportError(ValueError):
    """Setup or usage failure that prevents an import from starting."""


class CuratorPreviewError(CuratorImportError):
    """A human approval lacks its exact preview or the preview inputs changed."""


def approval_refusal(error: BaseException, chunk_index: int | None) -> dict[str, Any]:
    """Describe a refusal without implying any record in the blocked chunk was written."""
    return {
        "type": type(error).__name__,
        "message": str(error) or type(error).__name__,
        "chunk_index": chunk_index,
    }


class _ProfileModel(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, hide_input_in_errors=True)


class LicenseRule(_ProfileModel):
    """What one allowlisted licence lets the knowledge store do with its images."""

    url: str = Field(min_length=1, max_length=512)
    commercial_use_allowed: StrictBool | None
    attribution_required: StrictBool
    share_alike: StrictBool
    granted_actions: tuple[RightsAction, ...]

    @field_validator("url")
    @classmethod
    def validate_url(cls, value: str) -> str:
        if urlsplit(value).scheme != "https":
            raise ValueError("licence URLs must use https")
        return value

    @field_validator("granted_actions")
    @classmethod
    def validate_grants(cls, value: tuple[RightsAction, ...]) -> tuple[RightsAction, ...]:
        return _check_grants(value)


def _check_grants(value: tuple[RightsAction, ...]) -> tuple[RightsAction, ...]:
    if len(value) != len(set(value)):
        raise ValueError("licence grants must be unique")
    if _REFUSED_LICENSE_GRANTS.intersection(value):
        raise ValueError("a row may never grant send_to_cloud; set the profile cloud_use")
    return value


def _check_plain_filename(value: str) -> str:
    if "/" in value or "\\" in value or value in {".", ".."}:
        raise ValueError("the file name may not contain a path")
    return value


def _check_license_family(name: str, rule: LicenseRule, refused_marks: Sequence[str]) -> None:
    """Only the R-230 families, with flags that agree with the family (fail closed).

    ``refused_marks`` is the profile's ``refused_license_marks``; a refused id that carries one
    is refused with that mark named, any other id outside the families without it.
    """

    match = _LICENSE_ID.fullmatch(name)
    if match is None:
        marks = [mark for mark in refused_marks if mark in re.split(r"[^A-Z]+", name.upper())]
        reason = f" ({marks[0]} licences are never allowed)" if marks else ""
        raise ValueError(
            f"licence {_short(name)!r} is outside the allowed CC0/CC BY/CC BY-SA set{reason}"
        )
    if match.group("port") in _NON_PORT_SUFFIXES:
        raise ValueError(
            f"licence {_short(name)!r} is outside the allowed CC0/CC BY/CC BY-SA set "
            f"({match.group('port')} is a licence element, not a jurisdiction port)"
        )
    cc0 = match.group("family") is not None
    share_alike = match.group("sa") is not None
    if rule.attribution_required == cc0 or rule.share_alike != share_alike:
        raise ValueError(
            f"licence {_short(name)!r} has attribution or share-alike flags that contradict its id"
        )


class PublisherRule(_ProfileModel):
    publisher_id: RegistryId
    name: str = Field(min_length=1)
    authority_tier: str = Field(min_length=1, max_length=128)
    jurisdiction: str | None = Field(default=None, min_length=1)


class RightsClassRule(_ProfileModel):
    """A user-declared rights class (decision 346(2)): what its drafts grant and who published them.

    The class travels on the record as ``license_id`` ``rights-class:<name>``; which runtime uses
    it permits is the knowledge profile's ``rights_class_uses`` map, not this rule.
    """

    commercial_use_allowed: StrictBool
    granted_actions: tuple[RightsAction, ...]
    # The user's declaration, stored verbatim as the rights policy's attribution duty.
    duty: str = Field(min_length=1, max_length=1_024)
    publisher: PublisherRule

    @field_validator("granted_actions")
    @classmethod
    def validate_grants(cls, value: tuple[RightsAction, ...]) -> tuple[RightsAction, ...]:
        return _check_grants(value)

    @field_validator("duty")
    @classmethod
    def validate_duty(cls, value: str) -> str:
        if value != value.strip() or _has_control(value):
            raise ValueError("a rights-class duty may not be padded or contain control characters")
        return value


class InforImportRule(_ProfileModel):
    """Bounds and name settings for folders containing ``infor.txt`` plus images."""

    infor_filename: str = Field(min_length=1, max_length=255)
    declared_names: DeclaredNamesSettings | None = Field(exclude_if=lambda value: value is None)
    max_infor_bytes: StrictInt = Field(gt=0)
    max_description_characters: StrictInt = Field(gt=0)
    max_folders: StrictInt = Field(gt=0)
    max_images_per_folder: StrictInt = Field(gt=0)
    # Decision 357: the optional per-folder sidecar that names a variant tag per image
    # (``<image file name><TAB><tag>``). Absent (and outside the dump) when not set, so a profile
    # that does not use it keeps its digest and a folder file of that name stays an unknown file.
    variants_filename: str | None = Field(
        default=None, min_length=1, max_length=255, exclude_if=lambda value: value is None
    )

    @field_validator("infor_filename", "variants_filename")
    @classmethod
    def validate_infor_name(cls, value: str | None) -> str | None:
        return None if value is None else _check_plain_filename(value)

    @model_validator(mode="after")
    def validate_distinct_names(self) -> InforImportRule:
        if self.variants_filename == self.infor_filename:
            raise ValueError("variants_filename must differ from infor_filename")
        return self

    @field_validator("max_description_characters")
    @classmethod
    def validate_description_bound(cls, value: int) -> int:
        # Protocol-bound: the concept contract's own cap, and the room ``semantic_text_v3``
        # leaves beside a longest label, so no imported description can make one record's
        # projection fail an index build. The profile sets the real limit below both.
        bound = min(
            MAX_CONCEPT_DESCRIPTION_CHARACTERS,
            max_v3_description_characters(MAX_CONCEPT_LABEL_CHARACTERS),
        )
        if value > bound:
            raise ValueError(
                f"max_description_characters exceeds {bound}, the most semantic_text_v3 "
                "indexes beside a concept label"
            )
        return value


class ConceptLabelRule(_ProfileModel):
    """Inputs and bounds of ``set-concept-labels`` and of the label binding in ``import-infor``.

    The table and the approval record are project-local files pinned by sha256, so the data the
    user approved is the data the command writes. ``banned_aliases`` carries the user's
    exclusions (decisions 434 and 436) as data; the validator refuses them whatever the table says.
    """

    # Project-relative paths: containment is checked where they are resolved; no width repeats it.
    table_file: str = Field(min_length=1)
    table_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    approval_file: str = Field(min_length=1)
    approval_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    max_concepts: StrictInt = Field(gt=0)
    max_aliases_per_concept: StrictInt = Field(gt=0)
    max_alias_characters: StrictInt = Field(gt=0)
    # Bounds the table file and the approval file alike.
    max_table_bytes: StrictInt = Field(gt=0)
    banned_aliases: tuple[str, ...]

    @field_validator("table_file", "approval_file")
    @classmethod
    def validate_file(cls, value: str) -> str:
        if _NETWORK_LOCATOR.match(value) or value.startswith(("//", "\\\\")):
            raise ValueError("the file may not be a network locator")
        return value

    @field_validator("max_alias_characters")
    @classmethod
    def validate_alias_bound(cls, value: int) -> int:
        # Protocol-bound: the concept contract's own label cap.
        if value > MAX_CONCEPT_LABEL_CHARACTERS:
            raise ValueError(f"max_alias_characters exceeds {MAX_CONCEPT_LABEL_CHARACTERS}")
        return value

    @field_validator("banned_aliases")
    @classmethod
    def validate_banned(cls, value: tuple[str, ...]) -> tuple[str, ...]:
        folded = [unicodedata.normalize("NFC", item).casefold() for item in value]
        if any(
            not item or item != item.strip() or unicodedata.normalize("NFC", item) != item
            for item in value
        ):
            raise ValueError("banned aliases must be non-empty, trimmed NFC text")
        if len(folded) != len(set(folded)):
            raise ValueError("banned aliases must be unique ignoring case")
        return value


class CuratorImportProfile(_ProfileModel):
    """Validated deployment choices for the curator import (no source-level defaults)."""

    schema_version: Literal["knowledge-curator-import-v1"]
    importer_id: RegistryId
    curator_ids: tuple[RegistryId, ...] = Field(min_length=1)
    max_refused_identity_patterns: StrictInt = Field(ge=0)
    max_refused_identity_pattern_characters: StrictInt = Field(gt=0)
    refused_identity_patterns: tuple[str, ...]
    domain: KnowledgeDomain
    concept_kind: ConceptKind
    # Batch E1b: stamp the kind on every imported asset (so retrieval can tell a place from a
    # landmark). Off keeps each asset payload, and so its digest, as before.
    stamp_asset_concept_kind: StrictBool
    asset_roles: tuple[ReferenceRole, ...] = Field(min_length=1)
    selector: str = Field(min_length=1, max_length=4_096)
    source_title_template: str = Field(min_length=1)
    max_source_title_template_characters: StrictInt = Field(gt=0)
    applicability_facet: str = Field(min_length=1, max_length=128)
    transfer_allowed_properties: tuple[str, ...]
    aliases_separator: str = Field(min_length=1, max_length=1)
    catalogue_filename: str = Field(min_length=1, max_length=255)
    max_catalogue_bytes: StrictInt = Field(gt=0)
    max_rows: StrictInt = Field(gt=0)
    staging_dir: str = Field(min_length=1)
    decision_batch_size: StrictInt = Field(gt=0)
    attachment_image_limit: StrictInt = Field(gt=0)
    manifest_max_files: StrictInt = Field(gt=0)
    manifest_max_bytes: StrictInt = Field(gt=0)
    manifest_max_snapshot_bytes: StrictInt = Field(gt=0)
    vlm_prescreen_enabled: StrictBool
    vlm_prescreen_profile: str | None
    vlm_prescreen_stage: VlmStageRole | None
    vlm_prescreen_max_images: Annotated[StrictInt, Field(gt=0)] | None
    # Human-only factor for terminal decisions (see knowledge_curator_pin).
    pin_file: str
    pin_max_attempts: StrictInt = Field(ge=1)
    pin_min_length: StrictInt = Field(ge=PIN_MIN_LENGTH_FLOOR, le=PIN_MAX_CHARS)
    # Required, no default (decision 498): ``granted`` writes send_to_cloud GRANTED and
    # cloud_retention_allowed true on every imported rights policy; ``denied`` keeps today's
    # records (send_to_cloud DENIED, retention unstated). It is only a record-level grant: the
    # request still needs ``allow_cloud`` and the deployment its own cloud gates.
    cloud_use: CloudUse
    # Required, no default (decision 589): the licence marks (upper-case letters) a refusal of a
    # licence id outside the allowlist names, e.g. ``NC``. They word the message only; the
    # ``licenses`` allowlist and the R-230 family check remain the gate. ``[]`` names none.
    refused_license_marks: tuple[str, ...]
    licenses: dict[str, LicenseRule] = Field(min_length=1)
    max_publisher_name_characters: StrictInt = Field(gt=0)
    max_publisher_jurisdiction_characters: StrictInt = Field(gt=0)
    publishers: dict[str, PublisherRule]
    default_publisher: PublisherRule | None
    # User-declared rights classes the import-infor path may write ({} for none).
    rights_classes: dict[str, RightsClassRule]
    # Bounds of import-infor; null disables the command for this profile.
    infor_import: InforImportRule | None
    # Pinned label table for ``set-concept-labels`` and the ``import-infor`` binding; null disables.
    concept_labels: ConceptLabelRule | None

    @field_validator("rights_classes")
    @classmethod
    def validate_rights_classes(
        cls, value: dict[str, RightsClassRule]
    ) -> dict[str, RightsClassRule]:
        if len(value) > MAX_RIGHTS_CLASSES:
            raise ValueError("the profile declares too many rights classes")
        for name in value:
            validate_rights_class_name(name)
        return value

    @field_validator("source_title_template")
    @classmethod
    def validate_template(cls, value: str) -> str:
        fields = {name for _, name, _, _ in string.Formatter().parse(value) if name is not None}
        if fields != {"concept"}:
            raise ValueError("the source title template must use exactly the {concept} field")
        return value

    @field_validator("catalogue_filename")
    @classmethod
    def validate_catalogue_name(cls, value: str) -> str:
        return _check_plain_filename(value)

    @field_validator("staging_dir")
    @classmethod
    def validate_staging(cls, value: str) -> str:
        if _NETWORK_LOCATOR.match(value) or value.startswith(("//", "\\\\")):
            raise ValueError("the staging directory may not be a network locator")
        return value

    @field_validator("pin_file")
    @classmethod
    def validate_pin_file(cls, value: str) -> str:
        if PIN_FILE_PATTERN.fullmatch(value) is None:
            raise ValueError("the PIN file must be a direct child of .secrets/")
        return value

    @field_validator("refused_license_marks")
    @classmethod
    def validate_refused_license_marks(cls, value: tuple[str, ...]) -> tuple[str, ...]:
        if len(set(value)) != len(value) or any(
            _LICENSE_MARK.fullmatch(mark) is None for mark in value
        ):
            raise ValueError("refused_license_marks must be unique upper-case letter marks")
        return value

    @field_validator("licenses")
    @classmethod
    def validate_licenses(cls, value: dict[str, LicenseRule]) -> dict[str, LicenseRule]:
        folded = [name.casefold() for name in value]
        if len(folded) != len(set(folded)) or any(not name.strip() for name in value):
            raise ValueError("licence identifiers must be non-empty and unique ignoring case")
        return value

    @field_validator("publishers")
    @classmethod
    def validate_publishers(cls, value: dict[str, PublisherRule]) -> dict[str, PublisherRule]:
        if any(_HOSTNAME.fullmatch(host) is None for host in value):
            raise ValueError("publisher keys must be lowercase host names")
        return value

    @model_validator(mode="after")
    def validate_consistency(self) -> CuratorImportProfile:
        for name, rule in self.licenses.items():
            _check_license_family(name, rule, self.refused_license_marks)
        self._validate_refused_identity_patterns()
        if len(self.source_title_template) > self.max_source_title_template_characters:
            raise ValueError("source_title_template exceeds max_source_title_template_characters")
        self._validate_publisher_text_bounds()
        TransferPolicy(
            allowed_properties=frozenset(self.transfer_allowed_properties),
            prohibited_properties=STANDARD_PROHIBITED_TRANSFERS,
        )
        if self.importer_id in self.curator_ids:
            raise ValueError("the importer identity may not also be a curator identity")
        screen_fields = (
            bool(self.vlm_prescreen_profile),
            self.vlm_prescreen_stage is not None,
            self.vlm_prescreen_max_images is not None,
        )
        if any(enabled != self.vlm_prescreen_enabled for enabled in screen_fields):
            raise ValueError("VLM pre-screen profile, stage and image budget must match enablement")
        if (
            self.vlm_prescreen_enabled
            and self.infor_import is not None
            and self.infor_import.declared_names is not None
        ):
            raise ValueError("VLM pre-screen for declared-name folders is not implemented yet")
        return self

    def _validate_refused_identity_patterns(self) -> None:
        if len(self.refused_identity_patterns) > self.max_refused_identity_patterns:
            raise ValueError("refused_identity_patterns exceeds max_refused_identity_patterns")
        for pattern in self.refused_identity_patterns:
            if not pattern or len(pattern) > self.max_refused_identity_pattern_characters:
                raise ValueError(
                    "identity pattern is empty or exceeds max_refused_identity_pattern_characters"
                )
            try:
                re.compile(pattern)
            except re.error as error:
                raise ValueError("identity pattern is not a valid regular expression") from error

    def _validate_publisher_text_bounds(self) -> None:
        publishers = [
            *self.publishers.values(),
            *(rule.publisher for rule in self.rights_classes.values()),
        ]
        if self.default_publisher is not None:
            publishers.append(self.default_publisher)
        for publisher in publishers:
            if len(publisher.name) > self.max_publisher_name_characters:
                raise ValueError("publisher name exceeds max_publisher_name_characters")
            if (
                publisher.jurisdiction is not None
                and len(publisher.jurisdiction) > self.max_publisher_jurisdiction_characters
            ):
                raise ValueError(
                    "publisher jurisdiction exceeds max_publisher_jurisdiction_characters"
                )


def load_import_profile(
    path: str | Path, project_root: str | Path, *, encoded: bytes | None = None
) -> CuratorImportProfile:
    """Load the project-local YAML profile; duplicate keys and unknown fields fail."""

    try:
        root = resolve_project_root(project_root)
        resolved = resolve_project_path(
            root, path, approved_directories={"configs"}, require_exists=True
        )
        if encoded is None:
            with resolved.open("rb") as handle:
                encoded = handle.read(MAX_CONFIG_BYTES + 1)
        if len(encoded) > MAX_CONFIG_BYTES:
            raise CuratorImportError("the import profile exceeds the size limit")
        raw = load_strict_yaml(encoded, max_bytes=MAX_CONFIG_BYTES)
    except (OSError, ProjectPathError, WP8ContractError) as error:
        raise CuratorImportError("the import profile could not be loaded") from error
    if not isinstance(raw, dict) or set(raw) != {PROFILE_SECTION}:
        raise CuratorImportError(f"the import profile needs exactly one {PROFILE_SECTION} section")
    try:
        return CuratorImportProfile.model_validate(raw[PROFILE_SECTION])
    except ValidationError as error:
        raise CuratorImportError(
            f"the import profile is invalid: {describe_validation_error(error)}"
        ) from None


def effective_rights(records: Iterable[KnowledgeRecord]) -> list[dict[str, Any]]:
    """Show the exact committed rights values, sharing identical policies in the preview."""
    groups: dict[bytes, dict[str, Any]] = {}
    for record in records:
        if isinstance(record.payload, RightsPolicyPayload):
            policy = record.payload.rights_policy
            values = policy.model_dump(mode="json", exclude={"policy_id", "version_id"})
            values["cloud_retention_allowed"] = policy.cloud_retention_allowed
            row = groups.setdefault(canonical_json_bytes(values), {**values, "policy_ids": []})
            row["policy_ids"].append(policy.policy_id)
    return [
        {**groups[key], "policy_ids": sorted(set(groups[key]["policy_ids"]))}
        for key in sorted(groups)
    ]


@dataclass(frozen=True, slots=True)
class ImportIssue:
    """One reason an input cannot be imported; any issue refuses the whole import."""

    code: str
    message: str
    row: int | None = None
    file: str | None = None

    def as_json(self) -> dict[str, Any]:
        return {"code": self.code, "message": self.message, "row": self.row, "file": self.file}


@dataclass(frozen=True, slots=True)
class ImportNote:
    """A non-blocking fact the curator should know, such as an ignored input approval."""

    code: str
    record_id: str
    detail: str

    def as_json(self) -> dict[str, str]:
        return {"code": self.code, "record_id": self.record_id, "detail": self.detail}


@dataclass(frozen=True, slots=True)
class CatalogueRow:
    number: int
    file: str
    concept: str
    aliases: tuple[str, ...]
    source_url: str
    author: str
    license_id: str


@dataclass(frozen=True, slots=True)
class AssetSource:
    """Lazily readable asset bytes with the identity the record set promises."""

    bundle_path: str
    sha256: str
    content_type: str
    size: int
    read: Callable[[], bytes]
    raster: ValidatedRaster | None = None


@dataclass(frozen=True, slots=True)
class PlannedImport:
    records: tuple[KnowledgeRecord, ...]
    sources: Mapping[str, AssetSource]
    issues: tuple[ImportIssue, ...]
    notes: tuple[ImportNote, ...]
    origin: Mapping[str, Any]


@dataclass(frozen=True, slots=True)
class ImportChunk:
    records: tuple[KnowledgeRecord, ...]
    sources: tuple[AssetSource, ...]


def describe_validation_error(error: ValidationError) -> str:
    return "; ".join(
        f"{'.'.join(str(part) for part in item['loc'])}: {item['msg']}"
        for item in error.errors(include_input=False, include_url=False)
    )


def _short(value: str) -> str:
    return value if len(value) <= _MESSAGE_VALUE_CHARS else value[:_MESSAGE_VALUE_CHARS] + "..."


def _sha256_hex(*parts: str) -> str:
    return hashlib.sha256("\x00".join(parts).encode("utf-8")).hexdigest()


def _normalize(value: str) -> str:
    return unicodedata.normalize("NFC", value).strip()


def _has_control(value: str) -> bool:
    return any(unicodedata.category(char) == "Cc" for char in value)


def _revalidated[ModelT: BaseModel](model: ModelT, **updates: Any) -> ModelT:
    return type(model).model_validate({**model.model_dump(mode="python"), **updates})


# --------------------------------------------------------------------------- catalogue


def parse_catalogue(
    data: bytes, profile: CuratorImportProfile
) -> tuple[tuple[CatalogueRow, ...], tuple[ImportIssue, ...]]:
    """Parse the catalogue CSV; every defect becomes an issue and the file is never trusted."""

    if len(data) > profile.max_catalogue_bytes:
        return (), (ImportIssue("catalogue_too_large", "the catalogue exceeds the byte bound"),)
    try:
        text = data.decode("utf-8-sig")
    except UnicodeDecodeError:
        return (), (ImportIssue("catalogue_encoding", "the catalogue must be UTF-8"),)
    reader = csv.reader(io.StringIO(text, newline=""), strict=True)
    try:
        header = [_normalize(cell) for cell in next(reader)]
    except StopIteration:
        return (), (ImportIssue("catalogue_empty", "the catalogue has no header row"),)
    except csv.Error:
        return (), (ImportIssue("catalogue_malformed", "the catalogue header is not valid CSV"),)
    header_issues: list[ImportIssue] = []
    if len(header) != len(set(header)):
        header_issues.append(ImportIssue("duplicate_column", "a catalogue column is repeated"))
    for name in CATALOGUE_COLUMNS:
        if name not in header:
            header_issues.append(ImportIssue("missing_column", f"missing column: {name}"))
    for name in header:
        if name not in CATALOGUE_COLUMNS:
            header_issues.append(
                ImportIssue("unknown_column", f"unknown column: {_short(name)} (not imported)")
            )
    if header_issues:
        return (), tuple(header_issues)

    licenses = {name.casefold(): name for name in profile.licenses}
    rows: list[CatalogueRow] = []
    issues: list[ImportIssue] = []
    seen_files: set[str] = set()
    number = 1
    try:
        for cells in reader:
            number += 1
            if not cells:
                continue
            if len(rows) + len(issues) >= profile.max_rows:
                issues.append(ImportIssue("too_many_rows", "the catalogue exceeds the row bound"))
                break
            if len(cells) != len(header):
                issues.append(ImportIssue("malformed_row", "wrong cell count", row=number))
                continue
            values = {name: _normalize(cell) for name, cell in zip(header, cells, strict=True)}
            row = _build_row(number, values, profile, licenses, seen_files, issues)
            if row is not None:
                rows.append(row)
    except csv.Error:
        issues.append(ImportIssue("catalogue_malformed", "the catalogue is not valid CSV"))
    return tuple(rows), tuple(issues)


def _build_row(
    number: int,
    values: Mapping[str, str],
    profile: CuratorImportProfile,
    licenses: Mapping[str, str],
    seen_files: set[str],
    issues: list[ImportIssue],
) -> CatalogueRow | None:
    before = len(issues)
    file_value = values["file"]
    for name in ("file", "concept", "source_url", "author", "license"):
        if not values[name]:
            issues.append(ImportIssue("empty_field", f"{name} is empty", row=number))
    if any(_has_control(value) for value in values.values()):
        issues.append(
            ImportIssue("control_character", "a cell has a control character", row=number)
        )
    if file_value and not _safe_relative_file(file_value):
        issues.append(
            ImportIssue("unsafe_file_path", "file must be a safe relative path", row=number)
        )
    elif file_value:
        key = PurePosixPath(file_value).as_posix().casefold()
        if key in seen_files:
            issues.append(
                ImportIssue("duplicate_file", "file is listed twice", row=number, file=file_value)
            )
        seen_files.add(key)
    license_id = licenses.get(values["license"].casefold())
    if values["license"] and license_id is None:
        issues.append(
            ImportIssue(
                "unknown_license",
                f"licence is not in the allowlist: {_short(values['license'])}",
                row=number,
                file=file_value or None,
            )
        )
    if len(issues) != before or license_id is None:
        return None
    aliases: list[str] = []
    for alias in values["aliases"].split(profile.aliases_separator):
        clean = alias.strip()
        folded = {item.casefold() for item in (*aliases, values["concept"])}
        if clean and clean.casefold() not in folded:
            aliases.append(clean)
    return CatalogueRow(
        number=number,
        file=file_value,
        concept=values["concept"],
        aliases=tuple(aliases),
        source_url=values["source_url"],
        author=values["author"],
        license_id=license_id,
    )


def _safe_relative_file(value: str) -> bool:
    if len(value) > 4_096 or "\\" in value or _NETWORK_LOCATOR.match(value):
        return False
    if value.startswith(("//", "/")) or PureWindowsPath(value).drive:
        return False
    parts = value.split("/")
    return all(part not in {"", ".", ".."} for part in parts)


# ------------------------------------------------------------------------------ images


@dataclass(frozen=True, slots=True)
class ImageInfo:
    path: Path
    sha256: str
    content_type: str
    size: int
    raster: ValidatedRaster | None = None


def _inspect_images(
    rows: Sequence[CatalogueRow],
    source_root: Path,
    limits: KnowledgeImportLimits,
) -> tuple[dict[str, ImageInfo], list[ImportIssue]]:
    infos: dict[str, ImageInfo] = {}
    issues: list[ImportIssue] = []
    for row in rows:
        info = _inspect_image(row, source_root, limits, issues)
        if info is not None:
            infos[row.file] = info
    return infos, issues


def _inspect_image(
    row: CatalogueRow,
    source_root: Path,
    limits: KnowledgeImportLimits,
    issues: list[ImportIssue],
) -> ImageInfo | None:
    def refuse(code: str, message: str) -> None:
        issues.append(ImportIssue(code, message, row=row.number, file=row.file))

    try:
        path = (source_root / PurePosixPath(row.file)).resolve(strict=True)
    except (OSError, RuntimeError):
        refuse("file_missing", "the image file does not exist")
        return None
    if not path.is_relative_to(source_root):
        refuse("file_outside_source", "the image resolves outside the source folder")
        return None
    if not path.is_file():
        refuse("file_not_regular", "the image path is not a regular file")
        return None
    info, refusal = inspect_image_file(path, limits)
    if refusal is not None:
        refuse(*refusal)
    return info


def inspect_image_file(
    path: Path, limits: KnowledgeImportLimits
) -> tuple[ImageInfo | None, tuple[str, str] | None]:
    """Read one resolved regular file under the byte bound and validate it as a raster image.

    Returns the image identity, or ``None`` plus an issue ``(code, message)``.
    """

    try:
        with path.open("rb") as handle:
            data = read_at_most(handle, limits.max_asset_bytes + 1)
    except OSError:
        return None, ("file_unreadable", "the image file could not be read")
    return inspect_image_bytes(path, data, limits)


def inspect_image_bytes(
    path: Path, data: bytes, limits: KnowledgeImportLimits
) -> tuple[ImageInfo | None, tuple[str, str] | None]:
    if len(data) > limits.max_asset_bytes:
        return None, ("asset_too_large", "the image exceeds the configured asset byte bound")
    try:
        raster = validate_raster_image(data, max_image_pixels=limits.max_image_pixels)
    except KnowledgeImportError as error:
        return None, ("invalid_image", str(error))
    if raster.media_type not in limits.allowed_media_types:
        return None, ("media_type_not_allowed", "the image media type is not allowed")
    return (
        ImageInfo(
            path=path,
            sha256=hashlib.sha256(data).hexdigest(),
            content_type=raster.media_type,
            size=len(data),
            raster=raster,
        ),
        None,
    )


def file_reader(info: ImageInfo) -> Callable[[], bytes]:
    def read() -> bytes:
        data = info.path.read_bytes()
        if hashlib.sha256(data).hexdigest() != info.sha256:
            raise CuratorImportError("an image changed on disk during the import")
        return data

    return read


# ------------------------------------------------------------------------------ records


def draft_record(
    payload: KnowledgePayload,
    *,
    domain: KnowledgeDomain,
    importer_id: str,
    now: datetime,
) -> KnowledgeRecord:
    """The only record constructor of this module: a revision-one draft awaiting review."""

    record_id = payload_identity(payload)
    return KnowledgeRecord(
        record_id=record_id,
        version_id=f"{record_id}-v1",
        domain=domain,
        revision_number=1,
        revision_of=None,
        created_at=now,
        created_by=importer_id,
        lifecycle_state=KnowledgeLifecycleState.DRAFT,
        review=ReviewDecision(state=ReviewState.PENDING_REVIEW),
        payload_sha256=knowledge_payload_sha256(payload),
        payload=payload,
    )


def rights_permissions(
    rule: LicenseRule | RightsClassRule, cloud_use: CloudUse
) -> dict[RightsAction, RightsDecision]:
    """Permissions for a licence or rights-class row; send_to_cloud follows the profile only.

    Fail closed: any value other than ``granted`` is an explicit denial.
    """

    permissions = dict.fromkeys(rule.granted_actions, RightsDecision.GRANTED)
    permissions[RightsAction.SEND_TO_CLOUD] = (
        RightsDecision.GRANTED if cloud_use == "granted" else RightsDecision.DENIED
    )
    return permissions


def cloud_retention_for(cloud_use: CloudUse) -> bool | None:
    """The retention statement an import writes: true when granted, else unstated."""

    return True if cloud_use == "granted" else None


def _concept_id(label: str) -> str:
    return "concept-" + _sha256_hex("concept", label.casefold())[:_ID_DIGEST_CHARS]


def concept_id_for(label: str) -> str:
    """The concept record id of a preferred label (case-insensitive, shared by every import)."""

    return _concept_id(label)


def plan_folder_import(
    profile: CuratorImportProfile,
    *,
    project_root: str | Path,
    source_dir: str | Path,
    catalogue: str | Path | None,
    limits: KnowledgeImportLimits,
    now: datetime,
) -> PlannedImport:
    """Read the folder and catalogue, and build the full linked draft record set."""

    root = resolve_project_root(project_root)
    try:
        source_root = resolve_project_path(
            root, source_dir, approved_directories=None, require_exists=True
        )
        catalogue_path = resolve_project_path(
            root,
            catalogue if catalogue is not None else source_root / profile.catalogue_filename,
            approved_directories=None,
            require_exists=True,
        )
    except ProjectPathError as error:
        raise CuratorImportError(
            "the source folder and catalogue must be inside the project"
        ) from error
    if not source_root.is_dir() or not catalogue_path.is_file():
        raise CuratorImportError("the source must be a folder and the catalogue a file")
    with catalogue_path.open("rb") as handle:
        data = read_at_most(handle, profile.max_catalogue_bytes + 1)
    rows, issues = parse_catalogue(data, profile)
    catalogue_sha = hashlib.sha256(data).hexdigest()
    origin = {
        "mode": "folder_and_csv",
        "catalogue_sha256": catalogue_sha,
        "catalogue_rows": len(rows),
    }
    if issues:
        return PlannedImport((), {}, issues, (), origin)
    infos, image_issues = _inspect_images(rows, source_root, limits)
    if image_issues:
        return PlannedImport((), {}, tuple(image_issues), (), origin)
    records, sources, build_issues = _build_folder_records(
        rows, infos, profile, catalogue_sha=catalogue_sha, now=now
    )
    return PlannedImport(
        records=tuple(records),
        sources=sources,
        issues=tuple(build_issues),
        notes=(),
        origin=origin,
    )


def _build_folder_records(
    rows: Sequence[CatalogueRow],
    infos: Mapping[str, ImageInfo],
    profile: CuratorImportProfile,
    *,
    catalogue_sha: str,
    now: datetime,
) -> tuple[list[KnowledgeRecord], dict[str, AssetSource], list[ImportIssue]]:
    by_sha: dict[str, list[CatalogueRow]] = defaultdict(list)
    for row in rows:
        by_sha[infos[row.file].sha256].append(row)

    concept_labels: dict[str, tuple[str, dict[str, str]]] = {}
    for row in rows:
        concept_id = _concept_id(row.concept)
        label, aliases = concept_labels.get(concept_id, (row.concept, {}))
        aliases.update({alias.casefold(): alias for alias in row.aliases})
        concept_labels[concept_id] = (label, aliases)

    issues: list[ImportIssue] = []
    shared: dict[str, KnowledgePayload] = {}
    per_asset: list[KnowledgePayload] = []
    sources: dict[str, AssetSource] = {}
    try:
        for concept_id, (label, aliases) in sorted(concept_labels.items()):
            ordered = sorted(aliases.values(), key=lambda alias: (alias.casefold(), alias))
            concept = ReferenceConcept(
                concept_id=concept_id,
                version_id=f"{concept_id}-ref-v1",
                kind=profile.concept_kind,
                preferred_label=label,
                labels={f"alias-{index}": alias for index, alias in enumerate(ordered, start=1)},
            )
            shared[concept_id] = ConceptPayload(concept=concept)
    except ValidationError as error:
        issues.append(ImportIssue("invalid_concept", describe_validation_error(error)))
        return [], {}, issues

    for sha, group in sorted(by_sha.items()):
        first = group[0]
        info = infos[first.file]
        if any(
            (row.source_url, row.author, row.license_id)
            != (first.source_url, first.author, first.license_id)
            for row in group
        ):
            issues.append(
                ImportIssue(
                    "conflicting_duplicate_bytes",
                    "identical image bytes carry different source, author or licence",
                    row=group[1].number,
                    file=group[1].file,
                )
            )
            continue
        concept_ids = [_concept_id(row.concept) for row in group]
        if len(concept_ids) != len(set(concept_ids)):
            issues.append(
                ImportIssue(
                    "duplicate_concept_binding",
                    "identical image bytes are bound to the same concept twice",
                    row=group[1].number,
                    file=group[1].file,
                )
            )
            continue
        publisher_rule = _publisher_for(first.source_url, profile)
        if publisher_rule is None:
            issues.append(
                ImportIssue(
                    "unknown_publisher",
                    "the source URL host has no publisher rule",
                    row=first.number,
                    file=first.file,
                )
            )
            continue
        try:
            payloads = _asset_payloads(
                sha, info, group, concept_labels, publisher_rule, profile, catalogue_sha
            )
        except ValidationError as error:
            issues.append(
                ImportIssue(
                    "invalid_record",
                    describe_validation_error(error),
                    row=first.number,
                    file=first.file,
                )
            )
            continue
        shared[publisher_rule.publisher_id] = PublisherPayload(
            publisher_id=publisher_rule.publisher_id,
            name=publisher_rule.name,
            authority_tier=publisher_rule.authority_tier,
            jurisdiction=publisher_rule.jurisdiction,
        )
        per_asset.extend(payloads)
        asset_payload = next(item for item in payloads if isinstance(item, AssetPayload))
        sources[asset_payload.bundle_path] = AssetSource(
            bundle_path=asset_payload.bundle_path,
            sha256=sha,
            content_type=info.content_type,
            size=info.size,
            read=file_reader(info),
            raster=info.raster,
        )
    if issues:
        return [], {}, issues
    used = {link for payload in per_asset for link in _payload_links(payload) if link in shared}
    records = [
        draft_record(payload, domain=profile.domain, importer_id=profile.importer_id, now=now)
        for payload in (*(shared[key] for key in sorted(used)), *per_asset)
    ]
    return records, sources, []


def _publisher_for(source_url: str, profile: CuratorImportProfile) -> PublisherRule | None:
    host = urlsplit(source_url).hostname
    if host is not None and host.lower() in profile.publishers:
        return profile.publishers[host.lower()]
    return profile.default_publisher


def _asset_payloads(
    sha: str,
    info: ImageInfo,
    group: Sequence[CatalogueRow],
    concept_labels: Mapping[str, tuple[str, dict[str, str]]],
    publisher: PublisherRule,
    profile: CuratorImportProfile,
    catalogue_sha: str,
) -> list[KnowledgePayload]:
    first = group[0]
    rule = profile.licenses[first.license_id]
    duties: list[str] = []
    if rule.attribution_required:
        duties.append(
            f"{first.author}; licence {first.license_id} ({rule.url}); source {first.source_url}"
        )
    if rule.share_alike:
        duties.append(
            f"ShareAlike: adaptations must be shared under {first.license_id} "
            "or a compatible licence"
        )
    return linked_asset_payloads(
        sha,
        info.content_type,
        concepts=[
            (_concept_id(row.concept), concept_labels[_concept_id(row.concept)][0]) for row in group
        ],
        rights=RightsGrant(
            permissions=rights_permissions(rule, profile.cloud_use),
            license_id=first.license_id,
            rights_holder=first.author,
            attribution_duties=tuple(duties),
            commercial_use_allowed=rule.commercial_use_allowed,
            cloud_retention_allowed=cloud_retention_for(profile.cloud_use),
        ),
        publisher=publisher,
        profile=profile,
        source_title=profile.source_title_template.format(concept=first.concept),
        source_locator=first.source_url,
        method=(
            f"folder and CSV import; catalogue sha256 {catalogue_sha}; row {first.number}; "
            "unreviewed, pending curator review"
        ),
    )


@dataclass(frozen=True, slots=True)
class RightsGrant:
    """The rights-policy content of one imported image (ids are derived from its hash)."""

    permissions: Mapping[RightsAction, RightsDecision]
    license_id: str
    rights_holder: str | None
    attribution_duties: tuple[str, ...]
    commercial_use_allowed: bool | None
    cloud_retention_allowed: bool | None


def linked_asset_payloads(
    sha: str,
    content_type: str,
    *,
    concepts: Sequence[tuple[str, str]],
    rights: RightsGrant,
    publisher: PublisherRule,
    profile: CuratorImportProfile,
    source_title: str,
    source_locator: str,
    method: str,
    variant_tag: str | None = None,
    visibility: Literal["declared"] | None = None,
) -> list[KnowledgePayload]:
    """The linked records of one image: rights, applicability, transfer, provenance, source,
    one ``depicts`` assertion per ``(concept_id, label)`` and the asset itself (carrying the
    curator-confirmed ``variant_tag`` of decision 357 when there is one)."""

    key = sha[:_ID_DIGEST_CHARS]
    asset_id = f"asset-{key}"
    rights_id = f"rights-{key}"
    applicability_id = f"applicability-{key}"
    transfer_id = f"transfer-{key}"
    source_id = f"source-{key}"
    activity_id = f"activity-{key}"
    suffix = _MEDIA_SUFFIX[content_type]
    assertion_ids = [
        f"assertion-{key}-{concept_id[-_CONCEPT_ID_SUFFIX_CHARS:]}" for concept_id, _ in concepts
    ]
    payloads: list[KnowledgePayload] = [
        RightsPolicyPayload(
            rights_policy=RightsPolicy(
                policy_id=rights_id,
                version_id=f"{rights_id}-ref-v1",
                permissions=rights.permissions,
                license_id=rights.license_id,
                rights_holder=rights.rights_holder,
                attribution_duties=rights.attribution_duties,
                commercial_use_allowed=rights.commercial_use_allowed,
                cloud_retention_allowed=rights.cloud_retention_allowed,
            )
        ),
        ApplicabilityPayload(
            applicability_id=applicability_id,
            subject_id=asset_id,
            facets={profile.applicability_facet: FacetValue(state=FacetState.UNKNOWN)},
        ),
        TransferPolicyPayload(
            transfer_policy_id=transfer_id,
            subject_id=asset_id,
            transfer_policy=TransferPolicy(
                allowed_properties=frozenset(profile.transfer_allowed_properties),
                prohibited_properties=STANDARD_PROHIBITED_TRANSFERS,
            ),
        ),
        ProvenanceActivityPayload(
            activity_id=activity_id,
            activity_type="curator_import",
            agent_id=profile.importer_id,
            method=method,
        ),
        SourceDocumentPayload(
            source_document_id=source_id,
            title=source_title,
            publisher_id=publisher.publisher_id,
            asset_id=asset_id,
            source_locator=source_locator,
            selector=profile.selector,
        ),
    ]
    for (concept_id, label), assertion_id in zip(concepts, assertion_ids, strict=True):
        payloads.append(
            AssertionPayload(
                assertion=ReferenceAssertion(
                    assertion_id=assertion_id,
                    subject_id=concept_id,
                    predicate=DEPICTS_PREDICATE,
                    object_or_value=label,
                    qualifiers={} if visibility is None else {"visibility": visibility},
                    source_document_id=source_id,
                    selector=profile.selector,
                    publisher_id=publisher.publisher_id,
                    authority_tier=publisher.authority_tier,
                    extraction_activity_id=activity_id,
                    asserted_by=profile.importer_id,
                    status=AssertionStatus.UNVERIFIED,
                    version_id=f"{assertion_id}-ref-v1",
                    sha256=sha,
                )
            )
        )
    payloads.append(
        AssetPayload(
            asset=ReferenceAsset(
                asset_id=asset_id,
                version_id=f"{asset_id}-ref-v1",
                sha256=sha,
                content_type=content_type,
                roles=profile.asset_roles,
                assertion_ids=tuple(assertion_ids),
                rights_policy_id=rights_id,
                variant_tag=variant_tag,
                concept_kind=profile.concept_kind if profile.stamp_asset_concept_kind else None,
            ),
            bundle_path=f"assets/{sha}.{suffix}",
            applicability_id=applicability_id,
            transfer_policy_id=transfer_id,
        )
    )
    return payloads


# ------------------------------------------------------------------- 285-set re-import


def plan_reimport(
    profile: CuratorImportProfile,
    *,
    project_root: str | Path,
    jsonl: str | Path,
    assets: str | Path | None,
    limits: KnowledgeImportLimits,
    now: datetime,
) -> PlannedImport:
    """Validate a pre-approved set with the real validator, then strip every approval."""

    validator = KnowledgeImportValidator(project_root, limits)
    try:
        batch = validator.validate(jsonl, assets)
    except KnowledgeImportError as error:
        raise CuratorImportError(f"the source set failed validation: {error}") from error
    records, notes, issues = neutralize_records(batch.records, profile, now=now)
    sources = {
        path: AssetSource(
            bundle_path=path,
            sha256=asset.sha256,
            content_type=asset.content_type,
            size=len(asset.data),
            read=_bytes_reader(asset.data),
            raster=asset.raster,
        )
        for path, asset in batch.assets.items()
    }
    origin = {
        "mode": "reimport",
        "source_jsonl_sha256": batch.jsonl_sha256,
        "source_archive_sha256": batch.archive_sha256,
        "source_records": len(batch.records),
    }
    return PlannedImport(
        records=tuple(records) if not issues else (),
        sources=sources if not issues else {},
        issues=tuple(issues),
        notes=tuple(notes),
        origin=origin,
    )


def _bytes_reader(data: bytes) -> Callable[[], bytes]:
    return lambda: data


def neutralize_records(
    records: Sequence[KnowledgeRecord],
    profile: CuratorImportProfile,
    *,
    now: datetime,
) -> tuple[list[KnowledgeRecord], list[ImportNote], list[ImportIssue]]:
    """Return draft/pending copies; reviews, lifecycle and agent attestations are dropped."""

    licenses = {name.casefold(): rule for name, rule in profile.licenses.items()}
    out: list[KnowledgeRecord] = []
    notes: list[ImportNote] = []
    issues: list[ImportIssue] = []
    for record in records:
        if record.revision_number != 1:
            issues.append(
                ImportIssue("revision_chain_unsupported", f"{record.record_id}: revision > 1")
            )
            continue
        if record.lifecycle_state not in {
            KnowledgeLifecycleState.ACTIVE,
            KnowledgeLifecycleState.DRAFT,
        }:
            issues.append(
                ImportIssue(
                    "non_importable_lifecycle",
                    f"{record.record_id}: {record.lifecycle_state.value} records are not imported",
                )
            )
            continue
        if record.review.reviewed_by is not None or record.review.state is ReviewState.APPROVED:
            notes.append(
                ImportNote(
                    "approval_ignored",
                    record.record_id,
                    f"{record.review.state.value} by {record.review.reviewed_by or 'unknown'}",
                )
            )
        try:
            payload = _neutral_payload(record, profile, licenses, notes, issues)
        except (ValidationError, KnowledgeContractError) as error:
            detail = (
                describe_validation_error(error)
                if isinstance(error, ValidationError)
                else str(error)
            )
            issues.append(ImportIssue("invalid_record", f"{record.record_id}: {detail}"))
            continue
        if payload is None:
            continue
        out.append(
            KnowledgeRecord(
                record_id=record.record_id,
                version_id=record.version_id,
                domain=record.domain,
                revision_number=1,
                revision_of=None,
                created_at=now,
                created_by=profile.importer_id,
                lifecycle_state=KnowledgeLifecycleState.DRAFT,
                review=ReviewDecision(state=ReviewState.PENDING_REVIEW),
                payload_sha256=knowledge_payload_sha256(payload),
                payload=payload,
            )
        )
    return out, notes, issues


def _neutral_payload(
    record: KnowledgeRecord,
    profile: CuratorImportProfile,
    licenses: Mapping[str, LicenseRule],
    notes: list[ImportNote],
    issues: list[ImportIssue],
) -> KnowledgePayload | None:
    payload = record.payload
    if isinstance(payload, AssertionPayload):
        assertion = _revalidated(
            payload.assertion,
            reviewed_by=None,
            reviewed_at=None,
            status=AssertionStatus.UNVERIFIED,
        )
        return AssertionPayload(assertion=assertion)
    if isinstance(payload, ProvenanceActivityPayload):
        return _revalidated(
            payload,
            activity_type="curator_reimport",
            agent_id=profile.importer_id,
            input_version_ids=(),
            method=(
                "re-import of a pre-approved set; "
                f"original activity {payload.activity_id} by {payload.agent_id}, "
                f"original payload sha256 {record.payload_sha256}; "
                "agent review discarded, pending curator review"
            ),
        )
    if isinstance(payload, RightsPolicyPayload):
        policy = payload.rights_policy
        rule = licenses.get((policy.license_id or "").casefold())
        if rule is None:
            issues.append(
                ImportIssue(
                    "unknown_license",
                    f"{record.record_id}: licence is not in the allowlist: "
                    f"{_short(policy.license_id or 'none')}",
                )
            )
            return None
        permissions = rights_permissions(rule, profile.cloud_use)
        if dict(policy.permissions) != permissions:
            notes.append(
                ImportNote(
                    "rights_permissions_replaced",
                    record.record_id,
                    "permissions rebuilt from the licence allowlist",
                )
            )
        return RightsPolicyPayload(
            rights_policy=_revalidated(
                policy,
                permissions=permissions,
                commercial_use_allowed=rule.commercial_use_allowed,
                cloud_retention_allowed=cloud_retention_for(profile.cloud_use),
            )
        )
    if isinstance(payload, TransferPolicyPayload):
        allowed = frozenset(profile.transfer_allowed_properties)
        prohibited = STANDARD_PROHIBITED_TRANSFERS | (
            payload.transfer_policy.prohibited_properties - allowed
        )
        if payload.transfer_policy.allowed_properties != allowed:
            notes.append(
                ImportNote(
                    "transfer_policy_replaced",
                    record.record_id,
                    "allowed properties rebuilt from the profile",
                )
            )
        return _revalidated(
            payload,
            transfer_policy=TransferPolicy(
                allowed_properties=allowed, prohibited_properties=prohibited
            ),
        )
    if isinstance(
        payload,
        (
            AssetPayload,
            ConceptPayload,
            PublisherPayload,
            SourceDocumentPayload,
            ApplicabilityPayload,
            EdgePayload,
        ),
    ):
        return payload
    issues.append(
        ImportIssue("unsupported_kind", f"{record.record_id}: {record.kind.value} is not imported")
    )
    return None


# ------------------------------------------------------------------ grouping and chunks


def payload_links(payload: KnowledgePayload) -> tuple[str, ...]:
    """Record ids a payload links to; used for grouping, not for validation."""

    return _payload_links(payload)


def _payload_links(payload: KnowledgePayload) -> tuple[str, ...]:
    if isinstance(payload, SourceDocumentPayload):
        return (payload.publisher_id, payload.asset_id)
    if isinstance(payload, ApplicabilityPayload):
        return (payload.subject_id,)
    if isinstance(payload, TransferPolicyPayload):
        return (payload.subject_id,)
    if isinstance(payload, EdgePayload):
        return (payload.edge.source_id, payload.edge.target_id)
    if isinstance(payload, AssertionPayload):
        item = payload.assertion
        return (
            item.subject_id,
            item.source_document_id,
            item.publisher_id,
            item.extraction_activity_id,
        )
    if isinstance(payload, AssetPayload):
        return (
            payload.applicability_id,
            payload.transfer_policy_id,
            payload.asset.rights_policy_id,
            *payload.asset.assertion_ids,
        )
    return ()


def record_components(
    records: Sequence[KnowledgeRecord],
) -> list[tuple[tuple[KnowledgeRecord, ...], tuple[KnowledgeRecord, ...]]]:
    """Split records into indivisible groups plus the shared concepts and publishers they need.

    Shared records (publishers, concepts) never join groups, so one concept used by many
    images does not fuse the whole set into a single component.
    """

    by_id = {record.record_id: record for record in records}
    parent = {
        record_id: record_id for record_id, rec in by_id.items() if rec.kind not in _SHARED_KINDS
    }

    def find(key: str) -> str:
        while parent[key] != key:
            parent[key] = parent[parent[key]]
            key = parent[key]
        return key

    for record in records:
        if record.record_id not in parent:
            continue
        for link in _payload_links(record.payload):
            if link in parent:
                parent[find(link)] = find(record.record_id)
    members: dict[str, list[KnowledgeRecord]] = defaultdict(list)
    for record in records:
        if record.record_id in parent:
            members[find(record.record_id)].append(record)
    result: list[tuple[tuple[KnowledgeRecord, ...], tuple[KnowledgeRecord, ...]]] = []
    for root_id in sorted(members):
        group = tuple(sorted(members[root_id], key=lambda item: item.record_id))
        needed = {
            link
            for item in group
            for link in _payload_links(item.payload)
            if link in by_id and link not in parent
        }
        result.append((group, tuple(by_id[key] for key in sorted(needed))))
    linked_shared = {item.record_id for _, needs in result for item in needs}
    for record in sorted(records, key=lambda item: item.record_id):
        if record.record_id not in parent and record.record_id not in linked_shared:
            result.append(((record,), ()))
    return result


def plan_chunks(
    records: Sequence[KnowledgeRecord],
    sources: Mapping[str, AssetSource],
    *,
    limits: KnowledgeImportLimits,
    max_records_per_transaction: int,
) -> list[ImportChunk]:
    """Pack indivisible groups into batches that respect the existing import and store limits."""

    max_records = min(limits.max_records, max_records_per_transaction)
    max_bytes = min(
        limits.max_total_asset_bytes,
        limits.max_archive_uncompressed_bytes,
        limits.max_archive_bytes,
    )
    chunks: list[ImportChunk] = []
    current: dict[str, KnowledgeRecord] = {}
    current_sources: dict[str, AssetSource] = {}
    current_bytes = _ZIP_ARCHIVE_OVERHEAD_BYTES

    def flush() -> None:
        nonlocal current, current_sources, current_bytes
        if current:
            chunks.append(
                ImportChunk(
                    records=tuple(sorted(current.values(), key=lambda item: item.record_id)),
                    sources=tuple(sorted(current_sources.values(), key=lambda s: s.bundle_path)),
                )
            )
        current, current_sources, current_bytes = {}, {}, _ZIP_ARCHIVE_OVERHEAD_BYTES

    for group, needed in record_components(records):
        group_sources: dict[str, AssetSource] = {}
        for item in group:
            if isinstance(item.payload, AssetPayload):
                source = sources.get(item.payload.bundle_path)
                if source is None:
                    raise CuratorImportError("an asset record has no readable source bytes")
                group_sources[source.bundle_path] = source
        group_bytes = sum(
            source.size + 2 * len(source.bundle_path) + _ZIP_MEMBER_OVERHEAD_BYTES
            for source in group_sources.values()
        )
        wanted = {item.record_id: item for item in (*group, *needed)}
        if len(wanted) > max_records or (
            group_bytes + _ZIP_ARCHIVE_OVERHEAD_BYTES > max_bytes
            or len(group_sources) > limits.max_archive_members
        ):
            raise CuratorImportError("one image group exceeds the configured record or byte limits")
        merged = {**current, **wanted}
        if (
            len(merged) > max_records
            or current_bytes + group_bytes > max_bytes
            or len(current_sources) + len(group_sources) > limits.max_archive_members
        ):
            flush()
            merged = dict(wanted)
        current = merged
        current_sources.update(group_sources)
        current_bytes += group_bytes
    flush()
    return chunks


# ------------------------------------------------------------------------------ commit


def _stage_chunk(chunk: ImportChunk, directory: Path, index: int) -> tuple[Path, Path | None]:
    jsonl = directory / f"chunk-{index:04d}.jsonl"
    jsonl.write_text(
        "".join(record.model_dump_json() + "\n" for record in chunk.records), encoding="utf-8"
    )
    if not chunk.sources:
        return jsonl, None
    archive = directory / f"chunk-{index:04d}.zip"
    with zipfile.ZipFile(archive, "w", compression=zipfile.ZIP_STORED) as bundle:
        for source in chunk.sources:
            data = source.read()
            if hashlib.sha256(data).hexdigest() != source.sha256:
                raise CuratorImportError("asset bytes do not match the planned hash")
            info = zipfile.ZipInfo(source.bundle_path, date_time=_ZIP_EPOCH)
            info.external_attr = _ZIP_REGULAR_FILE_MODE
            bundle.writestr(info, data)
    return jsonl, archive


def _idempotency_key(records: Iterable[KnowledgeRecord]) -> str:
    digest = _sha256_hex("kimport", *sorted(record.version_id for record in records))
    return f"kimport-{digest[:40]}"


def _require_drafts_only(records: Sequence[KnowledgeRecord], importer_id: str) -> None:
    """Structural guard: this module never stores anything but importer-owned pending drafts."""

    for record in records:
        if (
            record.lifecycle_state is not KnowledgeLifecycleState.DRAFT
            or record.review.state is not ReviewState.PENDING_REVIEW
            or record.review.reviewed_by is not None
            or record.created_by != importer_id
        ):
            raise CuratorImportError(
                f"{record.record_id}: only importer-owned pending drafts may be stored"
            )


def execute_import(
    store: KnowledgeStore,
    planned: PlannedImport,
    profile: CuratorImportProfile,
    *,
    project_root: str | Path,
    limits: KnowledgeImportLimits,
    max_records_per_transaction: int,
    commit: bool,
    command: str,
) -> dict[str, Any]:
    """Validate and (unless dry-run) append the planned drafts; returns the JSON report."""

    if planned.origin.get("description_source") == "model_describe":
        raise CuratorImportError(
            "model descriptions must enter the store through the approved manifest"
        )
    report = _base_report(planned, command=command, commit=commit)
    if planned.issues:
        report["status"] = "refused"
        return report
    _require_drafts_only(planned.records, profile.importer_id)
    try:
        root = resolve_project_root(project_root)
        staging_root = resolve_project_path(
            root, profile.staging_dir, approved_directories=None, allow_root=False
        )
    except ProjectPathError as error:
        raise CuratorImportError("the staging directory must be inside the project") from error
    with store._authorization_scope() as authorization:
        current, _, _ = authorization.read_heads()
        heads = _preflight(current, planned, report)
        if report["conflicts"] or report["issues"]:
            report["status"] = "refused"
            return report
        chunks = plan_chunks(
            planned.records,
            planned.sources,
            limits=limits,
            max_records_per_transaction=max_records_per_transaction,
        )
        report["chunks"] = len(chunks)
        staging_root.mkdir(parents=True, exist_ok=True)
        work = Path(tempfile.mkdtemp(prefix="kimport-", dir=staging_root))
        created = 0
        try:
            validator = KnowledgeImportValidator(root, limits)
            for index, chunk in enumerate(chunks, start=1):
                jsonl, archive = _stage_chunk(chunk, work, index)
                batch = validator.validate(jsonl, archive)
                fresh = _fresh_batch(batch, heads)
                if fresh is None:
                    continue
                if commit:
                    result = store.import_validated(
                        fresh,
                        actor_id=profile.importer_id,
                        idempotency_key=_idempotency_key(fresh.records),
                        expected_heads={record.record_id: None for record in fresh.records},
                        _authorization=authorization,
                    )
                    created += len(result.records)
                else:
                    created += len(fresh.records)
                for record in fresh.records:
                    heads[record.record_id] = record.payload_sha256
                jsonl.unlink(missing_ok=True)
                if archive is not None:
                    archive.unlink(missing_ok=True)
        except (
            KnowledgeImportError,
            KnowledgeContractError,
            KnowledgeStoreError,
            CuratorImportError,
            OSError,
        ) as error:
            report["status"] = "failed"
            report["error"] = f"{type(error).__name__}: {error}"
        else:
            report["status"] = "dry_run" if not commit else "imported"
        finally:
            shutil.rmtree(work, ignore_errors=True)
    report["records_created"] = created
    report["records_unchanged"] = (
        len(planned.records) - created if created <= len(planned.records) else 0
    )
    return report


def _fresh_batch(
    batch: ValidatedKnowledgeImport, heads: Mapping[str, str | None]
) -> ValidatedKnowledgeImport | None:
    fresh = tuple(record for record in batch.records if heads.get(record.record_id) is None)
    if not fresh:
        return None
    wanted = {
        record.payload.bundle_path for record in fresh if isinstance(record.payload, AssetPayload)
    }
    assets = {path: asset for path, asset in batch.assets.items() if path in wanted}
    return dataclasses.replace(batch, records=fresh, assets=assets)


def _preflight(
    existing: Mapping[str, KnowledgeRecord],
    planned: PlannedImport,
    report: dict[str, Any],
) -> dict[str, str | None]:
    """Compare planned records with store heads: identical are skipped, differing refuse."""

    known_asset_sha = {
        record.payload.asset.sha256: record.record_id
        for record in existing.values()
        if isinstance(record.payload, AssetPayload)
    }
    heads: dict[str, str | None] = {}
    conflicts: list[dict[str, str]] = []
    issues: list[dict[str, Any]] = report["issues"]
    for record in planned.records:
        current = existing.get(record.record_id)
        if current is None:
            heads[record.record_id] = None
            if isinstance(record.payload, AssetPayload):
                other = known_asset_sha.get(record.payload.asset.sha256)
                if other is not None:
                    issues.append(
                        ImportIssue(
                            "duplicate_of_existing_asset",
                            f"{record.record_id} has the bytes of existing asset {other}",
                        ).as_json()
                    )
        elif current.payload_sha256 == record.payload_sha256 or _is_approval_of(current, record):
            heads[record.record_id] = current.payload_sha256
        else:
            heads[record.record_id] = current.payload_sha256
            conflicts.append(
                {
                    "record_id": record.record_id,
                    "existing_state": (
                        f"{current.lifecycle_state.value}/{current.review.state.value}"
                    ),
                }
            )
    report["conflicts"] = conflicts
    report["already_present"] = sum(1 for value in heads.values() if value is not None) - len(
        conflicts
    )
    return heads


def _is_approval_of(current: KnowledgeRecord, planned: KnowledgeRecord) -> bool:
    """Whether an approved assertion differs from the planned draft only by its approval stamp."""

    if not (
        isinstance(current.payload, AssertionPayload)
        and isinstance(planned.payload, AssertionPayload)
        and current.review.state is ReviewState.APPROVED
        and current.payload.assertion.status is AssertionStatus.USER_APPROVED
    ):
        return False
    stamp = {
        "status": planned.payload.assertion.status,
        "reviewed_by": None,
        "reviewed_at": None,
        "version_id": planned.payload.assertion.version_id,
        "revision_of": planned.payload.assertion.revision_of,
    }
    return current.payload.assertion.model_copy(update=stamp) == planned.payload.assertion


def _base_report(planned: PlannedImport, *, command: str, commit: bool) -> dict[str, Any]:
    ignored = [note for note in planned.notes if note.code == "approval_ignored"]
    reviewers: dict[str, int] = defaultdict(int)
    for note in ignored:
        reviewers[note.detail] += 1
    return {
        "schema_version": REPORT_SCHEMA_VERSION,
        "command": command,
        "status": "pending",
        "dry_run": not commit,
        "stored_state": {"lifecycle": "draft", "review": "pending_review"},
        "origin": dict(planned.origin),
        "records_planned": len(planned.records),
        "records_created": 0,
        "records_unchanged": 0,
        "already_present": 0,
        "assets_planned": len(planned.sources),
        "chunks": 0,
        "conflicts": [],
        "issues": [issue.as_json() for issue in planned.issues],
        "ignored_input_approvals": {
            "count": len(ignored),
            "by_reviewer": dict(sorted(reviewers.items())),
            "record_ids": [note.record_id for note in ignored],
        },
        "notes": [note.as_json() for note in planned.notes if note.code != "approval_ignored"],
    }


def utc_now() -> datetime:
    return datetime.now(UTC)
