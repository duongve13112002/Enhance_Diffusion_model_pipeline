"""Profile block, geometry and job grants of the hosted OpenAI Images API backend.

Every operational value is required: a missing key is refused, never filled in here. The
documented limits of a model live in its reviewed ``admitted_models`` row, so a new model or a
changed limit is a profile edit.
"""

from __future__ import annotations

import hashlib
import json
import re
from collections import Counter
from collections.abc import Mapping
from typing import Annotated, Final, Literal, Self

from pydantic import Field, StrictBool, StrictFloat, StrictInt, StrictStr, model_validator

from .editor_reference_transfer import EditorReferenceTransferSettings
from .editor_source_media import EditSourceOrientation
from .job_manifest import MAX_MANIFEST_BYTES, ManifestRules, parse_job_manifest
from .json_depth import MAX_STORED_JSON_DEPTH, validate_json_bounded
from .openai_transport_safety import validate_openai_model_identifier
from .openai_vlm_settings import SDK_VERSION, Digest, Ledger, Positive, _path, _Profile
from .paths import ProjectPaths
from .safe_artifact_io import ProjectArtifactSizeError, read_bounded_project_file

# Safety-bound: the only origin that may receive a prompt, an image or the OpenAI key.
OFFICIAL_API_BASE: Final = "https://api.openai.com/v1"
# Safety-bound: profile blocks whose key is an OpenAI key. Another provider's key never leaves.
CREDENTIAL_ROLES: Final = frozenset({"openai_vlm"})
# Protocol-bound: manifest schema and the size grammar ``WIDTHxHEIGHT``.
MANIFEST_SCHEMA: Final = "openai-image-jobs-v1"
_SIZE: Final = re.compile(r"([1-9][0-9]{0,8})x([1-9][0-9]{0,8})")

Seconds = Annotated[StrictFloat, Field(gt=0, allow_inf_nan=False)]
Count = Annotated[StrictInt, Field(ge=0)]
Identifier = Annotated[StrictStr, Field(pattern=r"^[a-z0-9][a-z0-9_-]{0,63}$")]
# Protocol-bound wire vocabulary of the two Images endpoints.
REFERENCE_GENERATION: Final = "reference_generation"
Operation = Literal[
    "generation", "reference_generation", "reference_edit", "global_edit", "mask_edit"
]
ReferenceGrantRight = Literal["user_approved", "store_approved"]
GENERATION_OPERATIONS: Final = frozenset({"generation", REFERENCE_GENERATION})
Complexity = Literal["low", "medium", "high"]
MediaType = Literal["image/png", "image/jpeg", "image/webp"]
OutputFormat = Literal["png", "jpeg", "webp"]


def _contained(value: str, roots: set[str]) -> None:
    try:
        _path(value, roots)
    except ValueError:
        raise ValueError("openai_image needs a normalized project path") from None


def data_url_characters(media_type: str, size: int) -> int:
    """Length of the data URL that carries ``size`` bytes, known before any encoding."""
    return len(f"data:{media_type};base64,") + 4 * ((size + 2) // 3)


class ModelLimits(_Profile):
    """Documented request limits of one model."""

    edge_multiple: Positive
    max_edge: Positive
    min_pixels: Positive
    max_pixels: Positive
    max_aspect_ratio: Positive
    max_prompt_characters: Positive
    max_images: Positive
    max_data_url_characters: Positive

    @model_validator(mode="after")
    def ordered(self) -> Self:
        if self.min_pixels > self.max_pixels or self.edge_multiple > self.max_edge:
            raise ValueError("inconsistent OpenAI image model limits")
        return self

    def check(self, width: int, height: int) -> None:
        """Refuse a geometry the provider does not accept. Nothing is rounded."""
        if (
            min(width, height) < 1
            or width % self.edge_multiple
            or height % self.edge_multiple
            or max(width, height) > self.max_edge
            or max(width, height) > self.max_aspect_ratio * min(width, height)
            or not self.min_pixels <= width * height <= self.max_pixels
        ):
            raise ValueError("unsupported OpenAI image size")


class AdmittedModel(_Profile):
    """One reviewed model: what it may do, and which identities its replies may report."""

    model_id: StrictStr
    reported_model_ids: tuple[StrictStr, ...] = Field(min_length=1)
    operations: tuple[Operation, ...] = Field(min_length=1)
    # Empty for a model without documented complexity support.
    complexity_levels: tuple[Complexity, ...]
    limits: ModelLimits

    @model_validator(mode="after")
    def distinct(self) -> Self:
        for value in (self.model_id, *self.reported_model_ids):
            validate_openai_model_identifier(value)
        for values in (self.reported_model_ids, self.operations, self.complexity_levels):
            if len(set(values)) != len(values):
                raise ValueError("an admitted OpenAI image model repeats a value")
        return self


class ImageWindow(_Profile):
    """The paid image window. It has no relation to the VLM window of the same provider."""

    authorizing_decision: StrictStr = Field(pattern=r"^[1-9][0-9]{0,5}$")
    arm_id: StrictStr = Field(pattern=r"^[a-z0-9_-]{3,64}$")
    max_calls: Positive
    max_calls_per_job: Positive
    job_manifest_path: StrictStr
    job_manifest_sha256: Digest

    @model_validator(mode="after")
    def check(self) -> Self:
        _contained(self.job_manifest_path, {"configs"})
        if self.max_calls_per_job > self.max_calls:
            raise ValueError("the OpenAI image job cap exceeds its window")
        return self


class AssetGrant(_Profile):
    """Consent for one exact image at one position of one job.

    A linked edit has no digest to name yet: its source is the picture that this project's own
    generation leg makes for the same prompt. ``rights: generated`` consents to exactly that.
    """

    role: Literal["source", "reference"]
    sha256: Digest | None
    rights: Literal["synthetic", "user_approved", "generated", "store_approved"]

    @model_validator(mode="after")
    def bound(self) -> Self:
        generated = self.rights == "generated"
        if generated != (self.sha256 is None) or (generated and self.role != "source"):
            raise ValueError("an OpenAI image needs its digest, unless it is a generated source")
        return self


class ImageGrant(_Profile):
    mode: Literal["generate", "edit"]
    original_sha256: Digest
    job_id: Identifier
    # Jobs with one parent share the per-job cap. A standalone job is its own parent.
    parent_id: Identifier
    operation: Operation
    assets: tuple[AssetGrant, ...]

    @model_validator(mode="after")
    def scoped(self) -> Self:
        roles = [asset.role for asset in self.assets]
        if (self.mode == "generate") != (self.operation in GENERATION_OPERATIONS):
            raise ValueError("the OpenAI image job mode and operation disagree")
        if self.operation == "generation":
            expected = not roles
        elif self.operation == REFERENCE_GENERATION:
            expected = (
                bool(roles)
                and all(
                    asset.role == "reference"
                    and asset.rights in {"user_approved", "store_approved"}
                    for asset in self.assets
                )
                and len({asset.sha256 for asset in self.assets}) == len(self.assets)
            )
        else:
            references = len(roles) - 1
            # A mask edit may carry references. Its mask is derived later and has no asset row.
            expected = (
                roles == ["source"] + ["reference"] * references
                and (
                    self.operation == "mask_edit"
                    or (references > 0) == (self.operation == "reference_edit")
                )
                and all(asset.rights != "store_approved" for asset in self.assets)
            )
        if not expected:
            raise ValueError("the OpenAI image job names the wrong images for its operation")
        return self


class ImageGrantTable(_Profile):
    """What the authorizing decision allows, and where the bytes may go."""

    destination: StrictStr
    # Reviewed profile digests. Two models of one window are two entries.
    profiles: tuple[Digest, ...] = Field(min_length=1)
    grants: tuple[ImageGrant, ...] = Field(min_length=1)


class QualificationEvidence(_Profile):
    """Pin of the reviewed live record. Without one no route may serve automatic review."""

    path: StrictStr
    sha256: Digest

    @model_validator(mode="after")
    def check(self) -> Self:
        _contained(self.path, {"configs", "runs"})
        return self


class LiveQualification(_Profile):
    """What a reviewer saw work against the real endpoint, and with which identity."""

    kind: Literal["openai-image-live-qualification-v1"]
    endpoint: StrictStr
    model_id: StrictStr
    sdk_version: StrictStr
    operations: tuple[Operation, ...] = Field(min_length=1)
    observed_concurrent_requests: Positive
    # The live reports this record summarizes.
    report_sha256s: tuple[Digest, ...] = Field(min_length=1)


class ReferenceGenerationSettings(_Profile):
    enabled: StrictBool


class OpenAIImageSettings(_Profile):
    # ``qualification``: attended, evaluation-only use. ``qualified``: the pinned live record
    # covers this model, so a route may also serve automatic review.
    mode: Literal["disabled", "qualification", "qualified"]
    qualification_evidence: QualificationEvidence | None
    model_id: StrictStr
    admitted_models: tuple[AdmittedModel, ...] = Field(min_length=1)
    endpoint: StrictStr
    credential_ref: StrictStr
    image_transfer_policy: Literal["forbidden", "per_job_opt_in"]
    edit_source_orientation: EditSourceOrientation
    reference_transfer: EditorReferenceTransferSettings
    reference_generation: ReferenceGenerationSettings
    size: StrictStr
    # ``configured``: the source must already have ``size``. ``source``: ask for its own size.
    edit_canvas: Literal["configured", "source"]
    max_output_pixels: Positive
    quality: Literal["low", "medium", "high", "xhigh", "max"]
    complexity: Complexity | None
    output_format: OutputFormat
    background: Literal["opaque", "transparent", "auto"]
    output_compression: Annotated[StrictInt, Field(ge=0, le=100)] | None
    moderation: Literal["auto", "low"]
    max_reference_images: Count
    input_formats: tuple[MediaType, ...] = Field(min_length=1)
    max_prompt_chars: Positive
    max_input_image_bytes: Positive
    max_input_pixels: Positive
    # The encoded PNG mask of a ``mask_edit``.
    max_mask_bytes: Positive
    max_request_bytes: Positive
    max_candidate_bytes: Positive
    max_response_bytes: Positive
    deadline_seconds: Seconds
    connect_timeout_seconds: Seconds
    request_timeout_seconds: Seconds
    max_retries: Count
    retry_delay_seconds: Seconds
    max_retry_after_seconds: Seconds
    # Structured provider codes that mean "verify the organization". None is documented, so an
    # unlisted refusal stays a plain permission refusal.
    verification_error_codes: tuple[StrictStr, ...]
    # The shortest part of the key that is refused in anything the provider sends back.
    credential_fragment_min_chars: Positive
    max_in_flight: Positive
    max_queue: Count
    # Candidates of one generation job on the wire at once. ``1`` sends them one after another.
    candidate_concurrency: Positive
    host_memory_budget_bytes: Positive
    artifact_dir: StrictStr
    window: ImageWindow
    ledger: Ledger

    @property
    def model(self) -> AdmittedModel:
        return next(row for row in self.admitted_models if row.model_id == self.model_id)

    @property
    def dimensions(self) -> tuple[int, int]:
        return parse_size(self.size)

    @property
    def peak_memory_bytes(self) -> int:
        """Worst case held at once by every admitted request, decoded input pictures excepted.

        A request exists as the body, the SDK's wire bytes and the parsed copy the send check
        compares. A reply exists as wire bytes, parsed text, candidate and decoded RGBA pixels.
        """
        waiting = self.max_request_bytes
        reply = 2 * self.max_response_bytes + self.max_candidate_bytes + 4 * self.max_output_pixels
        return self.max_in_flight * (3 * waiting + reply) + self.max_queue * waiting

    def admits_inputs(self, decoded_bytes: int) -> bool:
        """Whether the budget also holds the decoded input pictures of one request.

        Every request in flight may use an equal share, so no request has to know the others.
        """
        peak = self.peak_memory_bytes + self.max_in_flight * decoded_bytes
        return peak <= self.host_memory_budget_bytes

    @model_validator(mode="after")
    def coherent(self) -> Self:
        if self.endpoint != OFFICIAL_API_BASE:
            raise ValueError("the OpenAI image endpoint must be the official API base")
        if self.credential_ref not in CREDENTIAL_ROLES:
            raise ValueError("credential_ref must name a profile block that holds an OpenAI key")
        _contained(self.artifact_dir, {"runs", ".tmp"})
        if (self.mode == "qualified") != (self.qualification_evidence is not None):
            raise ValueError("mode qualified and qualification_evidence need each other")
        names = [row.model_id for row in self.admitted_models]
        if len(set(names)) != len(names) or self.model_id not in names:
            raise ValueError("model_id must name exactly one admitted OpenAI image model")
        row = self.model
        limits = row.limits
        self.reference_transfer.check_destination(
            image_bytes=self.max_input_image_bytes,
            # Base64 writes four characters per three bytes; the full body is checked at send.
            set_bytes=self.max_request_bytes // 4 * 3,
            pixels=self.max_input_pixels,
        )
        if self.reference_transfer.max_edge_px > limits.max_edge:
            raise ValueError("reference_transfer edge exceeds the destination model limit")
        if (self.complexity is None) != (not row.complexity_levels) or (
            self.complexity is not None and self.complexity not in row.complexity_levels
        ):
            raise ValueError("complexity must be a level of the model, or null when it has none")
        self.check_output(*self.dimensions)
        if self.max_output_pixels > limits.max_pixels:
            raise ValueError("max_output_pixels exceeds the model limit")
        if self.background == "transparent" and self.output_format == "jpeg":
            raise ValueError("a transparent background needs png or webp output")
        if (self.output_compression is None) != (self.output_format == "png"):
            raise ValueError("output_compression is null for png and required otherwise")
        if self.max_prompt_chars > limits.max_prompt_characters:
            raise ValueError("max_prompt_chars exceeds the model limit")
        uses_source = any(operation not in GENERATION_OPERATIONS for operation in row.operations)
        if self.max_reference_images + int(uses_source) > limits.max_images:
            raise ValueError("max_reference_images and the source exceed the model limit")
        if len(set(self.input_formats)) != len(self.input_formats):
            raise ValueError("input_formats repeats a value")
        largest = max(data_url_characters(m, self.max_input_image_bytes) for m in MEDIA_TYPES)
        if largest > min(limits.max_data_url_characters, self.max_request_bytes):
            raise ValueError("max_input_image_bytes does not fit the encoded request limits")
        if self.max_mask_bytes > self.max_input_image_bytes:
            raise ValueError("max_mask_bytes exceeds max_input_image_bytes")
        if 4 * ((self.max_candidate_bytes + 2) // 3) > self.max_response_bytes:
            raise ValueError("max_response_bytes cannot hold an encoded candidate")
        if not (
            self.connect_timeout_seconds <= self.request_timeout_seconds <= self.deadline_seconds
        ):
            raise ValueError("connect, request and job timeouts must be ordered")
        if self.max_retry_after_seconds < self.retry_delay_seconds:
            raise ValueError("max_retry_after_seconds is below retry_delay_seconds")
        if self.max_retries >= self.window.max_calls_per_job:
            raise ValueError("the OpenAI image job cap cannot hold the configured retries")
        if len(set(self.verification_error_codes)) != len(self.verification_error_codes) or any(
            not re.fullmatch(r"[a-z0-9_]{1,64}", code) for code in self.verification_error_codes
        ):
            raise ValueError("verification_error_codes needs distinct provider codes")
        if self.candidate_concurrency > self.max_in_flight:
            # The memory budget covers ``max_in_flight`` requests, so it covers this job too.
            raise ValueError("candidate_concurrency exceeds max_in_flight")
        if self.peak_memory_bytes > self.host_memory_budget_bytes:
            raise ValueError("host_memory_budget_bytes cannot hold the admitted requests")
        return self

    def check_output(self, width: int, height: int) -> None:
        self.model.limits.check(width, height)
        if width * height > self.max_output_pixels:
            raise ValueError("the output size exceeds max_output_pixels")

    def admits_source(self, width: int, height: int) -> bool:
        """Whether an edit source of this size can be sent. It is never resized to fit."""
        if self.edit_canvas == "configured" and (width, height) != self.dimensions:
            return False
        try:
            self.check_output(width, height)
        except ValueError:
            return False
        return width * height <= self.max_input_pixels

    @property
    def profile_sha256(self) -> str:
        """What a reviewer approves: every value except the pin of the approval itself."""
        return self._reviewed_sha256(frozenset())

    def _reviewed_sha256(self, absent: frozenset[str]) -> str:
        reviewed = self.model_dump(
            mode="json", exclude={"window": {"job_manifest_path", "job_manifest_sha256"}}
        )
        kept = {name: value for name, value in reviewed.items() if name not in absent}
        encoded = json.dumps(kept, sort_keys=True, separators=(",", ":")).encode()
        return hashlib.sha256(encoded).hexdigest()

    @property
    def earlier_profile_sha256s(self) -> tuple[str, ...]:
        """The digest each earlier release computed for this same profile, newest first.

        Artifact-bound: ledgers of those releases exist. Each step removes the required keys that
        one release added. A later key of this block needs its own step in front, or every ledger
        opened before it becomes unreadable.
        """
        absent: frozenset[str] = frozenset()
        digests = []
        for added in (
            {"reference_generation"},
            {"candidate_concurrency"},
            {"edit_source_orientation", "reference_transfer"},
            {"qualification_evidence", "max_mask_bytes"},
        ):
            absent |= added
            digests.append(self._reviewed_sha256(absent))
        return tuple(digests)

    def reference_generation_limit(self, *, qualified: bool) -> int:
        """Admit a reference-only operation explicitly, with evidence for production."""
        if (
            self.reference_generation.enabled
            and REFERENCE_GENERATION in self.model.operations
            and self.image_transfer_policy == "per_job_opt_in"
            and (self.mode == "qualification" or (self.mode == "qualified" and qualified))
        ):
            return self.max_reference_images
        return 0

    @property
    def reference_generation_needs_source(self) -> bool:
        return (
            self.reference_generation.enabled and REFERENCE_GENERATION not in self.model.operations
        )

    def reference_generation_qualified(self, paths: ProjectPaths) -> bool:
        if not self.reference_generation.enabled or self.mode != "qualified":
            return False
        evidence = self.read_qualification(paths)
        return evidence is not None and REFERENCE_GENERATION in evidence.operations

    def read_qualification(self, paths: ProjectPaths) -> LiveQualification | None:
        """The pinned live record, or ``None`` when the profile names none.

        A record of another endpoint, model or SDK, or of an operation the model row does not
        admit, is a ``ValueError``.
        """
        pin = self.qualification_evidence
        if pin is None:
            return None
        path = paths.resolve(
            pin.path, approved_directories={"configs", "runs"}, require_exists=True
        )
        try:
            # A longer file is refused, never cut: a pinned prefix must not vouch for the rest.
            data = read_bounded_project_file(
                path, max_bytes=MAX_MANIFEST_BYTES, project_root=paths.root
            )
        except ProjectArtifactSizeError:
            raise ValueError("OpenAI image qualification record is too large") from None
        except (OSError, ValueError):
            raise ValueError("OpenAI image qualification record unavailable") from None
        if hashlib.sha256(data).hexdigest() != pin.sha256:
            raise ValueError("OpenAI image qualification record differs from its pin")
        record = validate_json_bounded(LiveQualification, data, max_depth=MAX_STORED_JSON_DEPTH)
        if (
            record.endpoint != self.endpoint
            or record.model_id != self.model_id
            or record.sdk_version != SDK_VERSION
            or not set(record.operations) <= set(self.model.operations)
        ):
            raise ValueError("OpenAI image qualification record is for another setup")
        return record

    def _read_manifest(self, paths: ProjectPaths) -> bytes:
        path = paths.resolve(
            self.window.job_manifest_path, approved_directories={"configs"}, require_exists=True
        )
        try:
            with path.open("rb") as stream:
                return stream.read(MAX_MANIFEST_BYTES + 1)
        except OSError:
            raise ValueError("OpenAI image manifest unavailable") from None

    def earlier_manifest_sha256s(self, paths: ProjectPaths) -> frozenset[str]:
        """Digests of the manifests that differ from the pinned one in this profile's digest only.

        Each is the pinned file with one earlier digest of this same profile put back. A match
        proves that no job, grant, destination or other profile changed, without the old file.
        """
        data = self._read_manifest(paths)
        if hashlib.sha256(data).hexdigest() != self.window.job_manifest_sha256:
            raise ValueError("the OpenAI image manifest differs from its pin")
        current = self.profile_sha256.encode()
        return frozenset(
            hashlib.sha256(data.replace(current, earlier.encode())).hexdigest()
            for earlier in self.earlier_profile_sha256s
        )

    def resolve_grants(self, paths: ProjectPaths) -> Mapping[tuple[str, str], ImageGrant]:
        """Read the pinned manifest and return its jobs by mode and original prompt digest."""
        window = self.window
        data = self._read_manifest(paths)
        approved: list[ImageGrantTable] = []

        def read_table(value: object) -> str:
            table = ImageGrantTable.model_validate(value)
            if table.destination != self.endpoint:
                raise ValueError("the OpenAI image grant names another destination")
            if self.profile_sha256 not in table.profiles:
                raise ValueError("the OpenAI image grant does not cover this profile")
            approved.append(table)
            return self.profile_sha256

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
            window_calls=window.max_calls,
            parse_limits=read_table,
            expected_limits=self.profile_sha256,
            fail=ValueError,
        )
        (table,) = approved
        jobs: dict[tuple[str, str], ImageGrant] = {
            (grant.mode, grant.original_sha256): grant for grant in table.grants
        }
        names = {grant.job_id: grant for grant in table.grants}
        if not len(jobs) == len(names) == len(table.grants) or set(jobs) != set(parsed.jobs):
            raise ValueError("the OpenAI image grants and jobs disagree")
        for grant in table.grants:
            parent = names.get(grant.parent_id)
            # A parent heads its own family, and only a generation can head another job's.
            if (
                parent is None
                or parent.parent_id != parent.job_id
                or (parent is not grant and parent.mode != "generate")
            ):
                raise ValueError("an OpenAI image job names an unregistered parent")
            if len(grant.assets) > self.max_reference_images + (grant.mode == "edit"):
                raise ValueError("an OpenAI image job grants more references than the profile")
        family = Counter(grant.parent_id for grant in table.grants)
        if max(family.values()) > window.max_calls_per_job:
            raise ValueError("linked OpenAI image jobs exceed the per-job cap")
        return jobs


# Protocol-bound: the raster types both endpoints accept, by output format name.
MEDIA_TYPES: Final[Mapping[MediaType, OutputFormat]] = {
    "image/png": "png",
    "image/jpeg": "jpeg",
    "image/webp": "webp",
}


def parse_size(value: str) -> tuple[int, int]:
    match = _SIZE.fullmatch(value)
    if match is None:
        raise ValueError("the OpenAI image size must be WIDTHxHEIGHT")
    return int(match[1]), int(match[2])


__all__ = [
    "CREDENTIAL_ROLES",
    "MANIFEST_SCHEMA",
    "MEDIA_TYPES",
    "OFFICIAL_API_BASE",
    "AdmittedModel",
    "AssetGrant",
    "ImageGrant",
    "ImageGrantTable",
    "ImageWindow",
    "LiveQualification",
    "ModelLimits",
    "OpenAIImageSettings",
    "Operation",
    "QualificationEvidence",
    "data_url_characters",
    "parse_size",
]
