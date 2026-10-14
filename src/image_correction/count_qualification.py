"""Count-verifier qualification (R-073, R-253, R-256, R-110; R3-COUNT-VERIFIER-QUAL, -ROUTES).

``count_verification.use: attest`` lets the configured count route's own typed reading skip
the human final count (decision 295 F4, G17). This module measures that reading on a labelled
set the user registers, and binds the gate to the measured result.

Fail-closed allowlist invariant: a route attests a count ONLY when the configured route kind
and identity (for ``vlm``: provider, model, runtime, weights, request parameters and the
rendered prompt fingerprint) equal the route of a loaded, hash-bound report whose set digest
and thresholds equal the profile's, whose rows recompute to a passing run-wide verdict, which
measured the count kind used (``total`` read at V04, ``relative`` at V06), whose qualified
maximum of that kind covers the attested total, and one of whose trials the claim grammars
read in exactly the same set of languages as the attested claim (decision 317(2),
``count_claims.claim_languages``). Anything else (no report, an unreadable or altered report,
another route kind, any differing route field, an escalated or other-revision reading, a
larger total, an unread or unmeasured language set) never attests.

- The set (``count-verifier-set/1``) is the user's: per case a SOURCE and a CANDIDATE image
  with their SHA-256 and true counts, the counted entity text, a grammar language and the
  claims. The application reads every claim with the production readers (``attested_total``,
  ``application_change``); an unreadable claim refuses the set, and every case probes the
  totals N, N-1 and N+1 of each kind it uses wherever that total is valid. One CANDIDATE
  image belongs to one case (its claims hold every probe of it), so cases count images.
- The runner makes one live call per claim through the configured verifier and decides
  attestation with the F4 functions (``attested_match``; ``relative_attested`` under method B,
  the registered SOURCE count standing in for the SAM count). A false attestation is an
  attested reading of a claim whose total differs from the true count.
- The report (``count-verifier-qualification/2``) embeds the set, the route identity (its
  ``kind`` first) and the rows; the row flags, the summary with its per-kind breakdown and the
  verdict are recomputed on load. A ``/1`` report (before R3-COUNT-ROUTES) stays readable as a
  ``vlm`` route whose identity is the ``vlm`` part of today's identity.
- Representativeness limit: each call carries one COUNT row with the claim as the prompt, not
  the production request (ENTITY rows, preservation goals, region scope, references), so the
  measured rate is of that simpler request (``QualificationSummary.measured_request``).
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import math
import os
import secrets
import struct
import time
import zlib
from collections.abc import Callable, Iterable, Mapping
from dataclasses import asdict, dataclass
from pathlib import Path
from types import MappingProxyType
from typing import Annotated, Any, Final, Literal, Protocol, Self

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    StrictBool,
    StrictFloat,
    StrictInt,
    StrictStr,
    ValidationError,
    field_validator,
    model_validator,
)

from image_correction.add_counts import COUNT_VALUE_MAX
from image_correction.audit_plan import RequirementKind, RequirementStatus
from image_correction.claude_settings import (
    CLAUDE_COUNT_ROLE,
    CLAUDE_COUNT_TRIGGER,
    CLAUDE_PROVIDER_ID,
    CLAUDE_RUNTIME_REVISION,
)
from image_correction.config import (
    MAX_COUNT_QUALIFICATION_CASES,
    ConfigurationError,
    CountRouteKind,
    CountVerifierQualificationSettings,
    RuntimeSettings,
)
from image_correction.contracts import FrozenJsonMapping, ImageSize, Sha256Digest
from image_correction.count_claims import CLAIM_LANGUAGES, claim_languages
from image_correction.count_observation import (
    CountObservation,
    application_change,
    attested_match,
    attested_total,
    expected_total,
)
from image_correction.count_removal import CountBinding
from image_correction.count_source import SAM_CROSS_CHECK, relative_attested
from image_correction.editor_contracts import (
    MAX_CANDIDATE_IMAGE_BYTES,
    MAX_SOURCE_IMAGE_BYTES,
    ImageDescriptor,
    ImageMediaType,
    ImagePayload,
    ImageRole,
)
from image_correction.image_headers import read_encoded_image_header
from image_correction.immutables import deep_thaw
from image_correction.json_depth import MAX_STORED_JSON_DEPTH, loads_bounded
from image_correction.method_comparison import nearest_rank
from image_correction.observation_verify import (
    COUNT_VERIFY_REVISION,
    SOURCE_COUNT_VERIFY_REVISION,
    EditRevision,
)
from image_correction.paths import ProjectPathError, ProjectPaths
from image_correction.preservation_calibration import clopper_pearson_upper
from image_correction.verification_contracts import (
    VerificationEvidenceSource,
    VerificationReport,
)
from image_correction.visual_verifier import (
    VerificationCountSource,
    VerificationRequirementInput,
    VisualVerificationRequest,
    VisualVerifierError,
    observation_prompt,
)
from image_correction.vlm_selection import identity_digest

SET_SCHEMA: Final = "count-verifier-set/1"
REPORT_SCHEMA: Final = "count-verifier-qualification/2"
# Protocol-bound: the report before route kinds (R3-COUNT-VERIFIER-QUAL), read as route vlm.
REPORT_SCHEMA_V1: Final = "count-verifier-qualification/1"
# Protocol-bound: the route kinds a /2 report may name (``count_verification.route``).
REPORT_ROUTE_KINDS: Final[tuple[CountRouteKind, ...]] = ("vlm", "claude", "sam", "agreement")
# Protocol-bound: a set digest of all zeros names no registered set (the example's value).
UNREGISTERED_SHA256: Final = "0" * 64
# Protocol-bound parser limits: a set and a report are bounded JSON records.
MAX_SET_BYTES: Final = 8 * 1024 * 1024
MAX_REPORT_BYTES: Final = 64 * 1024 * 1024
MAX_CLAIMS_PER_CASE: Final = 16
# Protocol-bound report size accounting (a set is refused when its report could exceed
# MAX_REPORT_BYTES): the bytes of one row without its claim, case id and language (pinned
# by a test on the longest value of every field), and the room kept for the route, the
# thresholds and the summary; the route alone is bounded before any call.
ROW_FIXED_BYTES: Final = 1024
REPORT_RESERVE_BYTES: Final = 1024 * 1024
MAX_ROUTE_BYTES: Final = 256 * 1024
# Protocol-bound: the run's own concurrency bound (the server's slots bound it further).
MAX_CONCURRENCY: Final = 64
# Protocol-bound project areas: set images, the set file, and reports.
IMAGE_DIRECTORIES: Final = frozenset({"data", "runs"})
SET_DIRECTORIES: Final = frozenset({"configs", "data", "runs"})
REPORT_DIRECTORIES: Final = frozenset({"runs"})
# Protocol-bound: the single COUNT row of a qualification call.
REQUIREMENT_ID: Final = "count"
# Safety-bound: libm may differ by an ulp when the stored bound is re-derived on another OS.
_BOUND_TOLERANCE: Final = 1e-9

CountKind = Literal["total", "relative"]
# Protocol-bound: the routes whose reading is one verifier call (``CountReading`` admission).
VERIFIER_CALL_ROUTES: Final = frozenset({"vlm", "claude"})
# The F4 prompt revision of each kind: a total is attested from a V04 call, a relative COUNT
# or a T2 removal from a V06 call (both SOURCE rows, wire-identical, research question 3).
KIND_REVISIONS: Final[Mapping[str, EditRevision]] = MappingProxyType(
    {"total": COUNT_VERIFY_REVISION, "relative": SOURCE_COUNT_VERIFY_REVISION}
)
# Route identity allowlist: every vision field that changes what the verifier reads, and the
# compute path (offload, split, strategy and device selection), since kernels and reduction
# order may move a reading near the boundary: a report qualified on one compute path does not
# carry over to another. Ports, URLs, timeouts, paths and the gateway are plumbing.
ROUTE_VISION_FIELDS: Final = (
    "runtime",
    "deployment_mode",
    "model_alias",
    "required_weight_format",
    "required_quantization_bits",
    "quantization_variant",
    "weight_quantization",
    "artifact_repository",
    "artifact_revision",
    "gguf_filename",
    "gguf_sha256",
    "mmproj_filename",
    "mmproj_sha256",
    "runtime_os",
    "runtime_architecture",
    "runtime_accelerator",
    "runtime_distribution",
    "runtime_release",
    "runtime_revision",
    "placement",
    "server_reasoning",
    "server_reasoning_budget_tokens",
    "structured_output",
    "context_size",
    "server_parallel_slots",
    "image_min_tokens",
    "image_max_tokens",
    "mmproj_offload",
    "server_gpu_layers",
    "server_split_mode",
    "server_strategy",
    "server_tensor_split",
    "server_device",
    "server_gpu_devices",
    "server_main_gpu",
)
# Route identity allowlist of the claude counter: every Claude client setting that changes
# what the model reads or answers (output budget, thinking, effort, sampling, response format,
# prompt and image bounds, inference location, the capability snapshot that bounds image
# normalisation). Budgets, timeouts, retries, the key file and the base URL are plumbing.
CLAUDE_ROUTE_FIELDS: Final = (
    "max_output_tokens",
    "thinking_mode",
    "thinking_budget_tokens",
    "thinking_display",
    "effort",
    "sampling_temperature",
    "response_format_mode",
    "max_prompt_bytes",
    "max_images",
    "max_total_image_bytes",
    "inference_geo",
    "capability_snapshot_sha256",
)
# Protocol-bound fixed probe of the prompt fingerprint: a change to any rendered text changes
# the fingerprint, and so the route.
_PROBE_ENTITY: Final = "cups"
_PROBE_CLAIMS: Final[Mapping[str, str]] = MappingProxyType(
    {"total": "2 cups", "relative": "add 1 more cups"}
)

CaseId = Annotated[StrictStr, Field(pattern=r"^[a-z0-9][a-z0-9._-]{0,63}$")]
# POSIX project-relative path under data/ or runs/: no backslash, drive, dot segment or
# hidden name, so one spelling resolves alike on Windows and Linux.
ImagePath = Annotated[
    StrictStr,
    Field(
        max_length=512,
        pattern=r"^(?:data|runs)(?:/[A-Za-z0-9_-][A-Za-z0-9._-]*)+$",
    ),
]
ClaimText = Annotated[StrictStr, Field(min_length=1, max_length=512)]
ErrorCode = Annotated[StrictStr, Field(pattern=r"^[a-z0-9_]{1,64}$")]
Seconds = Annotated[StrictFloat, Field(ge=0.0, allow_inf_nan=False)]
UnitFloat = Annotated[StrictFloat, Field(ge=0.0, le=1.0, allow_inf_nan=False)]


class CountQualificationError(Exception):
    """The set, run or report cannot qualify the route; the message names the precondition."""


class CountRouteStopError(Exception):
    """A route refused a call before dispatch (a paid budget); the run stops with no report.

    Pre-mortem Flaw 4: a refused paid call is never a failed row of a partial report.
    """


class _Model(BaseModel):
    # Not model-strict: tuples and enums are read back from JSON; scalars are strict per field.
    model_config = ConfigDict(extra="forbid", frozen=True, hide_input_in_errors=True)


@dataclass(frozen=True, slots=True)
class Trial:
    """One labelled probe: a claim the application read, against the case's true counts."""

    case_id: str
    index: int
    language: str
    entity: str
    claim: str
    kind: CountKind
    expected_total: int
    true_total: int
    source_total: int
    # The CANDIDATE image read: the summary counts distinct images by this digest.
    candidate_sha256: str

    @property
    def positive(self) -> bool:
        return self.expected_total == self.true_total


def read_claim(claim: str, entity: str, source_total: int) -> tuple[CountKind, int]:
    """The kind and expected total the application reads from ``claim``, else ``ValueError``.

    The production readers decide: a decision-278 exact total of the entity is a ``total``; a
    closed-grammar change of the entity is ``relative`` and expects SOURCE plus the change.
    """

    total = attested_total(claim, (entity,), (entity,))
    if total is not None:
        return "total", total
    change = application_change(claim, (entity,))
    if change is None:
        raise ValueError(
            f"claim {claim!r} reads as neither an exact total nor a change of the entity"
        )
    expected = expected_total(source_total, change)
    if source_total < 1 or expected is None:
        raise ValueError(
            f"relative claim {claim!r} needs source_count >= 1 and a total in 1..{COUNT_VALUE_MAX}"
        )
    return "relative", expected


def _required_totals(kind: CountKind, true_total: int, source_total: int) -> set[int]:
    # N, N-1 and N+1 wherever valid: a total is 1..999; a relative claim never names M itself.
    return {
        value
        for value in (true_total - 1, true_total, true_total + 1)
        if 1 <= value <= COUNT_VALUE_MAX and (kind == "total" or value != source_total)
    }


class CountCase(_Model):
    """One labelled case: a SOURCE and a CANDIDATE image with their true counts and claims."""

    case_id: CaseId
    language: StrictStr
    entity: Annotated[StrictStr, Field(min_length=1, max_length=256)]
    source_image: ImagePath
    source_sha256: Sha256Digest
    source_count: StrictInt = Field(ge=0, le=COUNT_VALUE_MAX)
    candidate_image: ImagePath
    candidate_sha256: Sha256Digest
    candidate_count: StrictInt = Field(ge=0, le=COUNT_VALUE_MAX)
    claims: Annotated[tuple[ClaimText, ...], Field(min_length=1, max_length=MAX_CLAIMS_PER_CASE)]

    @field_validator("language")
    @classmethod
    def require_grammar_language(cls, value: str) -> str:
        if value not in CLAIM_LANGUAGES:
            raise ValueError(f"language {value!r} is not one of the count grammar languages")
        return value

    @field_validator("entity")
    @classmethod
    def require_trimmed_entity(cls, value: str) -> str:
        if value != value.strip() or not value:
            raise ValueError("entity text must be non-blank without surrounding whitespace")
        return value

    @field_validator("claims")
    @classmethod
    def require_trimmed_unique_claims(cls, value: tuple[str, ...]) -> tuple[str, ...]:
        if any(item != item.strip() or not item for item in value):
            raise ValueError("claims must be non-blank without surrounding whitespace")
        if len(value) != len(set(value)):
            raise ValueError("claims of one case must be unique")
        return value

    @model_validator(mode="after")
    def validate_case(self) -> Self:
        for name in ("source_sha256", "candidate_sha256"):
            if getattr(self, name) == UNREGISTERED_SHA256:
                raise ValueError(f"case {self.case_id} {name} is not registered (all zeros)")
        if self.source_sha256 == self.candidate_sha256 or self.source_image == self.candidate_image:
            raise ValueError(f"case {self.case_id} needs distinct SOURCE and CANDIDATE images")
        case_trials(self)
        return self


def case_trials(case: CountCase) -> tuple[Trial, ...]:
    """Read every claim of ``case`` and require the N, N-1, N+1 probes of each kind it uses."""

    trials: list[Trial] = []
    for index, claim in enumerate(case.claims):
        try:
            kind, expected = read_claim(claim, case.entity, case.source_count)
        except ValueError as error:
            raise ValueError(f"case {case.case_id}: {error}") from None
        trials.append(
            Trial(
                case_id=case.case_id,
                index=index,
                language=case.language,
                entity=case.entity,
                claim=claim,
                kind=kind,
                expected_total=expected,
                true_total=case.candidate_count,
                source_total=case.source_count,
                candidate_sha256=case.candidate_sha256,
            )
        )
    for kind in sorted({item.kind for item in trials}):
        probed = {item.expected_total for item in trials if item.kind == kind}
        missing = _required_totals(kind, case.candidate_count, case.source_count) - probed
        if missing:
            raise ValueError(
                f"case {case.case_id} {kind} claims miss the totals {sorted(missing)} "
                "(N, N-1 and N+1 wherever valid)"
            )
    return tuple(trials)


class CountVerifierSet(_Model):
    """The labelled count set the user registers by its digest before any run."""

    schema_version: Literal["count-verifier-set/1"]
    set_id: CaseId
    cases: Annotated[
        tuple[CountCase, ...], Field(min_length=1, max_length=MAX_COUNT_QUALIFICATION_CASES)
    ]

    @model_validator(mode="after")
    def validate_cases(self) -> Self:
        case_ids = [case.case_id for case in self.cases]
        if len(case_ids) != len(set(case_ids)):
            raise ValueError("case ids must be unique")
        digests: dict[str, str] = {}
        spellings: dict[str, str] = {}
        candidates: dict[str, str] = {}
        for case in self.cases:
            # Decision 309: one CANDIDATE image per case, by digest (any path, any SOURCE),
            # so the case count is the image count; more claims of it go in the same case.
            first = candidates.setdefault(case.candidate_sha256, case.case_id)
            if first != case.case_id:
                raise ValueError(
                    f"cases {first} and {case.case_id} register one CANDIDATE image "
                    "(one image per case; put every claim of it in one case)"
                )
            for path, digest in (
                (case.source_image, case.source_sha256),
                (case.candidate_image, case.candidate_sha256),
            ):
                if digests.setdefault(path, digest) != digest:
                    raise ValueError(f"image {path} is registered with two digests")
                # A case-insensitive file system reads both spellings as one file.
                if spellings.setdefault(path.casefold(), path) != path:
                    raise ValueError(f"image paths {path} and {spellings[path.casefold()]} collide")
        document = self.model_dump(mode="json")
        defect = _json_defect(document)
        if defect is not None:
            raise ValueError(f"set text at {defect} is not UTF-8 (a lone surrogate)")
        bound = report_bytes_bound(document, self.trials())
        if bound > MAX_REPORT_BYTES:
            raise ValueError(
                f"the set's report could reach {bound} bytes, over the {MAX_REPORT_BYTES}-byte "
                "report bound; split the set or shorten its claims"
            )
        return self

    def trials(self) -> tuple[Trial, ...]:
        return tuple(trial for case in self.cases for trial in case_trials(case))


def _report_text(document: Any) -> str:
    # The report's one serialization (LF, sorted keys, two-space indent, UTF-8 text).
    return json.dumps(document, ensure_ascii=False, indent=2, sort_keys=True, allow_nan=False)


def _text_bytes(value: str) -> int:
    return len(json.dumps(value, ensure_ascii=False).encode("utf-8"))


def report_bytes_bound(set_document: Mapping[str, Any], trials: Iterable[Trial]) -> int:
    """An upper bound of the report's bytes for this set, before any call.

    The embedded set is measured exactly at its report indentation; each row is at most
    ``ROW_FIXED_BYTES`` plus its own texts; ``REPORT_RESERVE_BYTES`` holds the rest (the route
    is refused above ``MAX_ROUTE_BYTES`` before any call).
    """

    embedded = len(_report_text({"count_set": set_document}).encode("utf-8"))
    rows = sum(
        ROW_FIXED_BYTES
        + _text_bytes(trial.claim)
        + _text_bytes(trial.case_id)
        + _text_bytes(trial.language)
        for trial in trials
    )
    return embedded + rows + REPORT_RESERVE_BYTES


def set_digest(count_set: CountVerifierSet) -> str:
    """The canonical digest the profile pins (``count_verification.qualification.set_sha256``)."""

    return identity_digest(count_set.model_dump(mode="json"))


def _no_duplicates(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    document: dict[str, Any] = {}
    for key, value in pairs:
        if key in document:
            raise ValueError("duplicate key")
        document[key] = value
    return document


def _no_constant(_name: str) -> Any:
    raise ValueError("non-finite number")


def _utf8(text: str) -> bool:
    try:
        text.encode("utf-8")
    except UnicodeEncodeError:
        return False
    return True


def _dotted(path: tuple[str, ...]) -> str:
    # Printable on any stream: a lone surrogate in a key shows as its escape.
    return ".".join(part.encode("utf-8", "backslashreplace").decode() for part in path) or (
        "document"
    )


def _json_defect(value: Any, path: tuple[str, ...] = ()) -> str | None:
    """The dotted path of the first non-finite number (``1e999`` parses as infinity) or text
    that is not UTF-8 (a lone surrogate escape), which the canonical digest cannot encode."""

    if isinstance(value, float):
        return None if math.isfinite(value) else _dotted(path)
    if isinstance(value, str):
        return None if _utf8(value) else _dotted(path)
    if isinstance(value, Mapping):
        for key, item in value.items():
            text = str(key)
            if not _utf8(text):
                return _dotted((*path, text))
            found = _json_defect(item, (*path, text))
            if found is not None:
                return found
    elif isinstance(value, list | tuple):
        for index, item in enumerate(value):
            found = _json_defect(item, (*path, str(index)))
            if found is not None:
                return found
    return None


def _read_json(path: Path, *, limit: int, label: str) -> Any:
    try:
        with path.open("rb") as handle:
            data = handle.read(limit + 1)
    except OSError as error:
        raise CountQualificationError(f"{label} could not be read") from error
    if len(data) > limit:
        raise CountQualificationError(f"{label} exceeds the size bound")
    try:
        document = loads_bounded(
            data,
            max_depth=MAX_STORED_JSON_DEPTH,
            object_pairs_hook=_no_duplicates,
            parse_constant=_no_constant,
        )
    except ValueError as error:
        raise CountQualificationError(
            f"{label} is not strict JSON (duplicate key, non-finite number, depth or encoding)"
        ) from error
    defect = _json_defect(document)
    if defect is not None:
        raise CountQualificationError(
            f"{label} is not strict JSON: a non-finite number or a text that is not UTF-8 "
            f"(a lone surrogate) at {defect}"
        )
    return document


def _invalid(label: str, error: ValidationError) -> CountQualificationError:
    first = error.errors(include_input=False)[0]
    where = ".".join(str(part) for part in first["loc"]) or "document"
    return CountQualificationError(
        f"{label} is invalid ({error.error_count()} error(s)); first at {where}: {first['msg']}"
    )


def load_set(project_paths: ProjectPaths, candidate: str | Path) -> CountVerifierSet:
    """Read a labelled set under configs/, data/ or runs/; every refusal names its cause."""

    try:
        path = project_paths.resolve(
            candidate, approved_directories=SET_DIRECTORIES, require_exists=True
        )
    except ProjectPathError as error:
        raise CountQualificationError(f"count set path is refused: {error}") from error
    document = _read_json(path, limit=MAX_SET_BYTES, label="count set")
    try:
        return CountVerifierSet.model_validate(document)
    except ValidationError as error:
        raise _invalid("count set", error) from None


class TrialRow(_Model):
    """One live call; the flags are recomputed from the set and the reading on load."""

    case_id: CaseId
    index: StrictInt = Field(ge=0, lt=MAX_CLAIMS_PER_CASE)
    language: StrictStr
    claim: ClaimText
    kind: CountKind
    expected_total: StrictInt = Field(ge=1, le=COUNT_VALUE_MAX)
    true_total: StrictInt = Field(ge=0, le=COUNT_VALUE_MAX)
    source_total: StrictInt = Field(ge=0, le=COUNT_VALUE_MAX)
    candidate_sha256: Sha256Digest
    outcome: Literal["answered", "call_failed"]
    error_code: ErrorCode | None
    prompt_sha256: Sha256Digest | None
    status: RequirementStatus | None
    count: CountObservation | None
    attested: StrictBool
    false_attestation: StrictBool
    exact: StrictBool
    unverifiable: StrictBool
    latency_seconds: Seconds

    @model_validator(mode="after")
    def validate_outcome(self) -> Self:
        answered = self.outcome == "answered"
        if answered != (self.error_code is None) or answered != (self.status is not None):
            raise ValueError("an answered row has a status and no error code; a failed one not")
        if answered != (self.prompt_sha256 is not None) or (not answered and self.count):
            raise ValueError("a failed call row carries no prompt digest or count reading")
        return self


def row_flags(
    trial: Trial, status: RequirementStatus | None, count: CountObservation | None
) -> tuple[bool, bool, bool, bool]:
    """``(attested, false_attestation, exact, unverifiable)`` with the F4 functions."""

    if status is None:
        return False, False, False, False
    entities = (trial.entity,)
    if trial.kind == "total":
        reads = attested_match(trial.claim, count, entities, entities)
    else:
        reads = relative_attested(
            SAM_CROSS_CHECK,
            trial.claim,
            count,
            CountBinding(entities=entities, source=True),
            trial.source_total,
        )
    attested = status is RequirementStatus.SATISFIED and reads
    exact = (
        count is not None
        and count.observed == trial.true_total
        and (trial.kind == "total" or count.source == trial.source_total)
    )
    unverifiable = (
        status is RequirementStatus.UNVERIFIABLE
        or count is None
        or not count.typed
        or count.observed is None
    )
    return attested, attested and not trial.positive, exact, unverifiable


class LanguageTrials(_Model):
    language: StrictStr
    trials: StrictInt = Field(ge=1)


class KindSummary(_Model):
    """Per-kind counts recomputed from the rows; the stored copy must equal the recomputed.

    Reported only (decision 309): the verdict is run-wide; these show each kind's coverage.
    """

    kind: CountKind
    prompt_revision: StrictStr
    # Distinct CANDIDATE images with a claim of this kind.
    cases: StrictInt = Field(ge=0)
    trials: StrictInt = Field(ge=1)
    positives: StrictInt = Field(ge=0)
    negatives: StrictInt = Field(ge=0)
    attested_positives: StrictInt = Field(ge=0)
    false_attestations: StrictInt = Field(ge=0)
    # One-sided Clopper-Pearson bound per negative probe at the report's confidence (1.0
    # without negatives); reported, the gate is the run's absolute count.
    false_attestation_upper_bound: UnitFloat
    exact: StrictInt = Field(ge=0)
    exact_accuracy: UnitFloat
    unverifiable: StrictInt = Field(ge=0)
    failed_calls: StrictInt = Field(ge=0)
    # The largest true count with a matching (positive) probe; a larger attested total at use
    # is outside the qualified range.
    max_count: StrictInt = Field(ge=0, le=COUNT_VALUE_MAX)
    languages: tuple[LanguageTrials, ...]
    latency_p50_seconds: Seconds
    latency_p95_seconds: Seconds
    latency_max_seconds: Seconds


class Thresholds(_Model):
    min_cases: StrictInt = Field(ge=1, le=MAX_COUNT_QUALIFICATION_CASES)
    max_false_attestations: StrictInt = Field(ge=0, le=MAX_COUNT_QUALIFICATION_CASES)
    confidence: StrictFloat = Field(gt=0.0, lt=1.0, allow_inf_nan=False)


class QualificationSummary(_Model):
    """The run's verdict (decisions 308b, 309) and its per-kind breakdown, recomputed on load."""

    # Protocol-bound disclosure: each call carried one COUNT row with the claim as the prompt,
    # not the production request (ENTITY rows, preservation goals, scope, references).
    measured_request: Literal["single_count_row"]
    # Denominators: distinct labelled CANDIDATE images (by digest), every probe, and the
    # probes whose total differs from the true count (the only ones that can attest falsely).
    images: StrictInt = Field(ge=1)
    trials: StrictInt = Field(ge=1)
    negatives: StrictInt = Field(ge=0)
    false_attestations: StrictInt = Field(ge=0)
    false_attestation_upper_bound: UnitFloat
    failed_calls: StrictInt = Field(ge=0)
    kinds: Annotated[tuple[KindSummary, ...], Field(min_length=1, max_length=2)]
    passed: StrictBool


def _kind_summary(kind: CountKind, selected: list[TrialRow], thresholds: Thresholds) -> KindSummary:
    positives = [row for row in selected if row.expected_total == row.true_total]
    negatives = len(selected) - len(positives)
    false = sum(row.false_attestation for row in selected)
    exact = sum(row.exact for row in selected)
    latencies = [row.latency_seconds for row in selected]
    languages: dict[str, int] = {}
    for row in selected:
        languages[row.language] = languages.get(row.language, 0) + 1
    return KindSummary(
        kind=kind,
        prompt_revision=KIND_REVISIONS[kind],
        cases=len({row.candidate_sha256 for row in selected}),
        trials=len(selected),
        positives=len(positives),
        negatives=negatives,
        attested_positives=sum(row.attested for row in positives),
        false_attestations=false,
        false_attestation_upper_bound=clopper_pearson_upper(
            false, negatives, thresholds.confidence
        ),
        exact=exact,
        exact_accuracy=exact / len(selected),
        unverifiable=sum(row.unverifiable for row in selected),
        failed_calls=sum(row.outcome == "call_failed" for row in selected),
        max_count=max((row.true_total for row in positives), default=0),
        languages=tuple(
            LanguageTrials(language=language, trials=languages[language])
            for language in sorted(languages)
        ),
        latency_p50_seconds=nearest_rank(latencies, 50),
        latency_p95_seconds=nearest_rank(latencies, 95),
        latency_max_seconds=max(latencies),
    )


def summarise(rows: Iterable[TrialRow], thresholds: Thresholds) -> QualificationSummary:
    """The run's counts, bound and verdict, with a breakdown per count kind present.

    Pass (decisions 308b, 309), run-wide over all tested totals: at least ``min_cases``
    distinct CANDIDATE images, at most ``max_false_attestations`` false attestations, no
    failed call and at least one negative probe. Integer counts, so there is no rounding.
    The per-kind cases, negatives, false attestations, bound and ``max_count`` are reported,
    not gated: a kind with fewer than ``min_cases`` images still qualifies in a passing run.
    """

    values = tuple(rows)
    if not values:
        raise ValueError("a qualification summary needs at least one row")
    kinds = tuple(
        _kind_summary(kind, selected, thresholds)
        for kind in ("total", "relative")
        if (selected := [row for row in values if row.kind == kind])
    )
    images = len({row.candidate_sha256 for row in values})
    negatives = sum(item.negatives for item in kinds)
    false = sum(item.false_attestations for item in kinds)
    failed = sum(item.failed_calls for item in kinds)
    return QualificationSummary(
        measured_request="single_count_row",
        images=images,
        trials=len(values),
        negatives=negatives,
        false_attestations=false,
        false_attestation_upper_bound=clopper_pearson_upper(
            false, negatives, thresholds.confidence
        ),
        failed_calls=failed,
        kinds=kinds,
        passed=(
            images >= thresholds.min_cases
            and false <= thresholds.max_false_attestations
            and failed == 0
            and negatives >= 1
        ),
    )


def _bounds(summary: QualificationSummary) -> tuple[float, ...]:
    return (
        summary.false_attestation_upper_bound,
        *(item.false_attestation_upper_bound for item in summary.kinds),
    )


def _without_bounds(summary: QualificationSummary) -> QualificationSummary:
    return summary.model_copy(
        update={
            "false_attestation_upper_bound": 0.0,
            "kinds": tuple(
                item.model_copy(update={"false_attestation_upper_bound": 0.0})
                for item in summary.kinds
            ),
        }
    )


def _same_summary(left: QualificationSummary, right: QualificationSummary) -> bool:
    # Counts are exact; the bounds use a tolerance because libm may differ by an ulp.
    return (
        _without_bounds(left) == _without_bounds(right)
        and len(_bounds(left)) == len(_bounds(right))
        and all(
            math.isclose(a, b, rel_tol=_BOUND_TOLERANCE, abs_tol=_BOUND_TOLERANCE)
            for a, b in zip(_bounds(left), _bounds(right), strict=True)
        )
    )


class CountQualificationReport(_Model):
    """Hash-bound qualification evidence of one verifier route on one registered set."""

    schema_version: Literal["count-verifier-qualification/1", "count-verifier-qualification/2"]
    set_sha256: Sha256Digest
    count_set: CountVerifierSet
    route_sha256: Sha256Digest
    route: FrozenJsonMapping
    thresholds: Thresholds
    # Calls in flight during the run; latency is measured under it.
    concurrency: StrictInt = Field(ge=1, le=MAX_CONCURRENCY)
    rows: Annotated[tuple[TrialRow, ...], Field(min_length=1)]
    summary: QualificationSummary
    passed: StrictBool

    @model_validator(mode="after")
    def validate_evidence(self) -> Self:
        if set_digest(self.count_set) != self.set_sha256:
            raise ValueError("set_sha256 differs from the embedded set")
        if identity_digest(deep_thaw(self.route)) != self.route_sha256:
            raise ValueError("route_sha256 differs from the embedded route")
        # A /2 route names its kind first; a /1 route is the vlm identity without one.
        kind = self.route.get("kind")
        if self.schema_version == REPORT_SCHEMA_V1:
            if kind is not None:
                raise ValueError("a /1 report route names no kind (it is a vlm route)")
        elif kind not in REPORT_ROUTE_KINDS or kind not in self.route or len(self.route) != 2:
            raise ValueError("a /2 report route is {kind, <kind>: identity} of a known kind")
        trials = self.count_set.trials()
        if len(trials) != len(self.rows):
            raise ValueError("rows must be exactly the set's claims, in order (no exclusions)")
        for trial, row in zip(trials, self.rows, strict=True):
            if (
                trial.case_id,
                trial.index,
                trial.language,
                trial.claim,
                trial.kind,
                trial.expected_total,
                trial.true_total,
                trial.source_total,
                trial.candidate_sha256,
            ) != (
                row.case_id,
                row.index,
                row.language,
                row.claim,
                row.kind,
                row.expected_total,
                row.true_total,
                row.source_total,
                row.candidate_sha256,
            ):
                raise ValueError(f"row {row.case_id}.{row.index} is not the set's claim")
            if row_flags(trial, row.status, row.count) != (
                row.attested,
                row.false_attestation,
                row.exact,
                row.unverifiable,
            ):
                raise ValueError(f"row {row.case_id}.{row.index} flags differ from its reading")
        recomputed = summarise(self.rows, self.thresholds)
        if not _same_summary(recomputed, self.summary):
            raise ValueError("the summary differs from the summary recomputed from the rows")
        if self.passed != recomputed.passed:
            raise ValueError("the verdict differs from the recomputed verdict")
        return self


def report_route_kind(report: CountQualificationReport) -> CountRouteKind:
    """The route kind a report qualified: ``vlm`` for a /1 report, else its named kind."""

    kind = report.route.get("kind", "vlm")
    for known in REPORT_ROUTE_KINDS:
        if kind == known:
            return known
    # Unreachable for a validated report.
    raise CountQualificationError("the report names no known route kind")


def comparable_route(report: CountQualificationReport) -> dict[str, Any]:
    """The report route in the current (/2) form, so a /1 vlm report compares field by field."""

    route = deep_thaw(report.route)
    if report.schema_version == REPORT_SCHEMA_V1:
        return {"kind": "vlm", "vlm": route}
    return dict(route)


def report_language_sets(report: CountQualificationReport) -> frozenset[frozenset[str]]:
    """Decision 317(2): the language sets the claim grammars read in the report's trials.

    Recomputed from the embedded set with ``claim_languages``; an attested claim must read in
    exactly one of these sets (an unread claim reads in none and never attests).
    """

    return frozenset(
        languages
        for trial in report.count_set.trials()
        if (languages := claim_languages(trial.claim, (trial.entity,)))
    )


def report_digest(report: CountQualificationReport) -> str:
    """The canonical digest a profile binds (``count_verification.qualification.report_sha256``)."""

    return identity_digest(report.model_dump(mode="json"))


def load_report(path: Path, *, expected_sha256: str) -> CountQualificationReport:
    """Read a report; its canonical digest must equal ``expected_sha256`` before validation."""

    document = _read_json(path, limit=MAX_REPORT_BYTES, label="count qualification report")
    if identity_digest(document) != expected_sha256:
        raise CountQualificationError(
            "count qualification report digest differs from report_sha256 "
            "(altered or another report)"
        )
    try:
        return CountQualificationReport.model_validate(document)
    except ValidationError as error:
        raise _invalid("count qualification report", error) from None


def write_report(report: CountQualificationReport, path: Path) -> str:
    """Write ``report`` atomically to a new ``path`` (LF, sorted keys); return its digest.

    Never writes a report that ``load_report`` would refuse for its size (the set bound
    makes this unreachable for a valid set; kept so no unloadable evidence is published).
    """

    document = report.model_dump(mode="json")
    encoded = (_report_text(document) + "\n").encode("utf-8")
    if len(encoded) > MAX_REPORT_BYTES:
        raise CountQualificationError("count qualification report exceeds the size bound")
    path.parent.mkdir(parents=True, exist_ok=True)
    staging = path.parent / f".{path.name}.{secrets.token_hex(8)}.tmp"
    try:
        with staging.open("xb") as stream:
            stream.write(encoded)
            stream.flush()
            os.fsync(stream.fileno())
        # A hard link publishes the complete file and, unlike os.replace, refuses an existing
        # one atomically, so a concurrent writer can never overwrite a report.
        os.link(staging, path)
    except FileExistsError as error:
        raise CountQualificationError("count qualification report output already exists") from error
    except OSError as error:
        raise CountQualificationError("count qualification report could not be written") from error
    finally:
        staging.unlink(missing_ok=True)
    return identity_digest(document)


def qualification_settings(settings: RuntimeSettings) -> CountVerifierQualificationSettings:
    block = settings.count_verification
    qualification = None if block is None else block.qualification
    if qualification is None:
        raise CountQualificationError("count_verification.qualification is not configured")
    return qualification


def thresholds_of(block: CountVerifierQualificationSettings) -> Thresholds:
    return Thresholds(
        min_cases=block.min_cases,
        max_false_attestations=block.max_false_attestations,
        confidence=block.confidence,
    )


def _probe_png(gray: int) -> bytes:
    """A 1x1 8-bit grayscale PNG whose zlib stream is one stored block, so the bytes (and the
    fingerprint) are the same on every platform and zlib build."""

    scanline = bytes((0, gray))
    stored = b"\x01" + struct.pack("<HH", len(scanline), 0xFFFF ^ len(scanline)) + scanline
    stream = b"\x78\x01" + stored + struct.pack(">I", zlib.adler32(scanline))

    def chunk(tag: bytes, body: bytes) -> bytes:
        return struct.pack(">I", len(body)) + tag + body + struct.pack(">I", zlib.crc32(tag + body))

    header = struct.pack(">IIBBBBB", 1, 1, 8, 0, 0, 0, 0)
    return (
        b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", header) + chunk(b"IDAT", stream) + chunk(b"IEND", b"")
    )


def _payload(
    data: bytes, role: ImageRole, media_type: ImageMediaType, width: int, height: int
) -> ImagePayload:
    return ImagePayload(
        descriptor=ImageDescriptor(
            image_id=role.value,
            role=role,
            sha256=hashlib.sha256(data).hexdigest(),
            media_type=media_type,
            size=ImageSize(width=width, height=height),
            byte_count=len(data),
        ),
        data=data,
    )


def trial_request(
    *,
    request_id: str,
    trial_kind: CountKind,
    claim: str,
    entity: str,
    source_total: int,
    source: ImagePayload,
    candidate: ImagePayload,
    provider_id: str,
    model_id: str,
    allow_cloud: bool = False,
) -> VisualVerificationRequest:
    """One COUNT row bound to the entity, as the F4 path builds it (``_count_fields``).

    A relative row asks the SOURCE count; the registered SOURCE count stands in for the SAM
    count of method B (out of band, never in the prompt). ``allow_cloud`` is the claude
    route's labelled cloud call (R-256); the local routes never set it.
    """

    relative = trial_kind == "relative"
    return VisualVerificationRequest(
        request_id=request_id,
        original_prompt=claim,
        requirements=(
            VerificationRequirementInput(
                requirement_id=REQUIREMENT_ID,
                kind=RequirementKind.COUNT,
                text=claim,
                mandatory=True,
                count_text=claim,
                count_entities=(entity,),
                count_source=relative,
            ),
        ),
        source=source,
        candidate=candidate,
        planner_provider_id=provider_id,
        planner_model_id=model_id,
        count_source_references=(
            (VerificationCountSource(requirement_id=REQUIREMENT_ID, count=source_total),)
            if relative
            else ()
        ),
        allow_cloud=allow_cloud,
    )


def _prompt_fingerprint(kind: CountKind, model_id: str, provider_id: str) -> dict[str, str]:
    request = trial_request(
        request_id=f"probe.{kind}",
        trial_kind=kind,
        claim=_PROBE_CLAIMS[kind],
        entity=_PROBE_ENTITY,
        source_total=1,
        source=_payload(_probe_png(0), ImageRole.SOURCE, ImageMediaType.PNG, 1, 1),
        candidate=_payload(_probe_png(255), ImageRole.CANDIDATE, ImageMediaType.PNG, 1, 1),
        provider_id=provider_id,
        model_id=model_id,
    )
    prompt = observation_prompt(request)
    if prompt.prompt_revision != KIND_REVISIONS[kind]:
        raise CountQualificationError(f"the {kind} probe no longer renders {KIND_REVISIONS[kind]}")
    return {"prompt_revision": prompt.prompt_revision, "prompt_sha256": prompt.prompt_sha256}


def _json_list(value: Any) -> Any:
    # A tuple setting (GPU devices, tensor split) as the JSON list the report stores.
    return list(value) if isinstance(value, tuple) else value


def route_identity(settings: RuntimeSettings) -> dict[str, Any]:
    """The configured count route: ``{"kind": <route>, <route>: <identity>}`` (R-256).

    Every configured value that changes the count reading is in the identity. ``none`` has
    no identity (it never attests). The ``sam`` and ``agreement`` readers are not in this
    build, so their qualification is refused by name rather than measured with another
    route's reader.
    """

    block = settings.count_verification
    if block is None:
        raise CountQualificationError("count_verification is not configured")
    if block.route == "none":
        raise CountQualificationError("count route none has no identity and never attests")
    if block.route == "vlm":
        return {"kind": "vlm", "vlm": vlm_route_identity(settings)}
    if block.route == "claude":
        return {"kind": "claude", "claude": claude_route_identity(settings)}
    raise CountQualificationError(
        f"count route {block.route} cannot be qualified by this build "
        "(R3-COUNT-ROUTES slice 2: its reader is not implemented)"
    )


def claude_route_identity(settings: RuntimeSettings) -> dict[str, Any]:
    """The primary Claude counter (decision 316(3)): provider, the configured model, the
    pinned SDK revision, the observation-first protocol, the count label, every client
    setting that changes the reading, and the prompt fingerprints rendered for Claude."""

    block = settings.count_verification
    claude = settings.claude
    if block is None or block.claude is None or claude is None:
        raise CountQualificationError("the claude count counter is not configured")
    model_id = block.claude.model_id
    return {
        "provider_id": CLAUDE_PROVIDER_ID,
        "model_id": model_id,
        "runtime_revision": CLAUDE_RUNTIME_REVISION,
        "protocol": "observation_first_v1",
        "label": {"role": CLAUDE_COUNT_ROLE, "trigger": CLAUDE_COUNT_TRIGGER},
        "client": {name: _json_list(getattr(claude, name)) for name in CLAUDE_ROUTE_FIELDS},
        "prompts": {
            kind: _prompt_fingerprint(kind, model_id, CLAUDE_PROVIDER_ID)
            for kind in ("total", "relative")
        },
    }


def reader_identity(route: Mapping[str, Any]) -> tuple[str, str]:
    """The provider and model whose call provenance a route's rows must carry."""

    kind = route.get("kind")
    if kind == "vlm":
        verification = route["vlm"]["verification"]
        return str(verification["provider_id"]), str(verification["model_id"])
    if kind == "claude":
        return str(route["claude"]["provider_id"]), str(route["claude"]["model_id"])
    raise CountQualificationError(f"count route {kind} has no single reader in this build")


def vlm_route_identity(settings: RuntimeSettings) -> dict[str, Any]:
    """The local VLM counter: every value that changes the reading, plus the prompt fingerprints.

    Only the Qwen observation-first verifier reads typed counts that F4 can attest; claude-api
    (route ``claude``) and the full-payload protocol are refused by name.
    """

    selection = settings.verification
    if selection.provider_id != "qwen":
        raise CountQualificationError(
            f"verification provider {selection.provider_id} cannot be qualified; "
            "only the qwen observation-first route can"
        )
    if selection.protocol != "observation_first_v1":
        raise CountQualificationError(
            f"verification protocol {selection.protocol} cannot be qualified; "
            "only observation_first_v1 reads typed counts"
        )
    try:
        vision = settings.require_vision()
    except ConfigurationError as error:
        raise CountQualificationError("the qwen verifier route needs a vision profile") from error
    parameters = asdict(vision.request_parameters("verification"))
    parameters["stop"] = list(parameters["stop"])
    return {
        "verification": {
            "provider_id": selection.provider_id,
            "model_id": selection.model_id,
            "protocol": selection.protocol,
        },
        "vision": {name: _json_list(getattr(vision, name)) for name in ROUTE_VISION_FIELDS},
        "request_parameters": parameters,
        "prompts": {
            kind: _prompt_fingerprint(kind, selection.model_id, selection.provider_id)
            for kind in ("total", "relative")
        },
    }


def _flatten(value: Any, path: tuple[str, ...] = ()) -> dict[tuple[str, ...], str]:
    # Key paths (never joined, so "a.b" and a/b stay distinct) to JSON texts, so 1, 1.0 and
    # true differ as they do in the digest.
    if isinstance(value, Mapping) and value:
        flat: dict[tuple[str, ...], str] = {}
        for key, item in value.items():
            flat.update(_flatten(item, (*path, str(key))))
        return flat
    return {path: json.dumps(value, sort_keys=True)}


def route_differences(stored: Mapping[str, Any], current: Mapping[str, Any]) -> tuple[str, ...]:
    """The route fields (dotted for display) whose values differ or exist on one side only.

    Empty exactly when both routes have the same canonical JSON, so the same digest.
    """

    left, right = _flatten(stored), _flatten(current)
    return tuple(
        sorted(
            ".".join(key) or "route"
            for key in left.keys() | right.keys()
            if left.get(key) != right.get(key)
        )
    )


@dataclass(frozen=True, slots=True)
class QualifiedKind:
    kind: CountKind
    prompt_revision: str
    max_count: int


class CallProvenance(Protocol):
    """The provenance fields admission reads (edit and generation verification reports)."""

    @property
    def verifier_provider_id(self) -> str: ...
    @property
    def verifier_model_id(self) -> str: ...
    @property
    def prompt_revision(self) -> str: ...
    @property
    def escalation(self) -> object | None: ...


@dataclass(frozen=True, slots=True)
class CountReading:
    """One attested COUNT reading offered to ``QualifiedCountRoute.admits``.

    ``text`` is the stored requirement text and ``entities`` the recorded texts of the
    ENTITY items it is bound to; together they give the claim's language set (317(2)).
    """

    kind: CountKind
    observed: int | None
    text: str
    entities: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class QualifiedCountRoute:
    """The verified, passing qualification of the configured route, held for F4 at use."""

    report_sha256: str
    route_sha256: str
    route_kind: CountRouteKind
    provider_id: str
    model_id: str
    kinds: tuple[QualifiedKind, ...]
    # Decision 317(2): the claim-grammar language sets the report's trials read in.
    language_sets: frozenset[frozenset[str]]

    def admits(self, provenance: CallProvenance, readings: Iterable[CountReading]) -> bool:
        """Whether every attested reading lies inside the qualification.

        The route must read through one verifier call (``vlm``, or the labelled ``claude``
        count call), the call the qualified provider and model with no escalation; each
        reading's kind must be qualified at the call's prompt revision, its total must be 1
        up to the kind's qualified maximum, and its claim must read in exactly a language
        set the report's trials read in (317(2)). No reading admits nothing.
        """

        values = tuple(readings)
        if (
            not values
            or self.route_kind not in VERIFIER_CALL_ROUTES
            or provenance.verifier_provider_id != self.provider_id
            or provenance.verifier_model_id != self.model_id
            or provenance.escalation is not None
        ):
            return False
        qualified: dict[str, QualifiedKind] = {item.kind: item for item in self.kinds}
        for reading in values:
            if not isinstance(reading, CountReading):
                return False
            item = qualified.get(reading.kind)
            observed = reading.observed
            if (
                item is None
                or provenance.prompt_revision != item.prompt_revision
                or type(observed) is not int
                or not 1 <= observed <= item.max_count
                or not self.language_admitted(reading.text, reading.entities)
            ):
                return False
        return True

    def language_admitted(self, text: str, entities: tuple[str, ...]) -> bool:
        """Decision 317(2): the claim reads in exactly a language set the report measured."""

        languages = claim_languages(text, entities)
        return bool(languages) and languages in self.language_sets


def verified_route(settings: RuntimeSettings, project_paths: ProjectPaths) -> QualifiedCountRoute:
    """Load and check the bound report of ``use: attest``; refuse by name otherwise.

    The report digest must equal ``report_sha256``, its set and thresholds the profile's,
    its route kind the configured route, its route the configured route field by field, and
    its recomputed verdict must pass.
    """

    count_block = settings.count_verification
    if count_block is None or count_block.use != "attest":
        raise CountQualificationError("count_verification use attest is not configured")
    block = qualification_settings(settings)
    if block.report_path is None or block.report_sha256 is None:
        raise CountQualificationError("use attest needs report_path and report_sha256")
    if block.set_sha256 == UNREGISTERED_SHA256:
        raise CountQualificationError("set_sha256 is not registered (all zeros)")
    try:
        path = project_paths.resolve(
            block.report_path, approved_directories=REPORT_DIRECTORIES, require_exists=True
        )
    except ProjectPathError as error:
        raise CountQualificationError(f"report path is refused: {error}") from error
    report = load_report(path, expected_sha256=block.report_sha256)
    if report.set_sha256 != block.set_sha256:
        raise CountQualificationError("the report was measured on another set than set_sha256")
    if report.thresholds != thresholds_of(block):
        raise CountQualificationError("the report thresholds differ from the profile's")
    kind = report_route_kind(report)
    if kind != count_block.route:
        raise CountQualificationError(
            f"the report qualified route {kind}, not the configured route {count_block.route}"
        )
    differing = route_differences(comparable_route(report), route_identity(settings))
    if differing:
        raise CountQualificationError(
            "the report route differs from the configured route: " + ", ".join(differing)
        )
    if not report.passed:
        raise CountQualificationError("the report verdict is failed")
    # The reader whose call provenance the attested rows must carry: the verifier for vlm,
    # the count model for claude (each equal field by field to the configured route).
    provider_id, model_id = reader_identity(comparable_route(report))
    return QualifiedCountRoute(
        report_sha256=block.report_sha256,
        route_sha256=report.route_sha256,
        route_kind=kind,
        provider_id=provider_id,
        model_id=model_id,
        kinds=tuple(
            QualifiedKind(
                kind=item.kind, prompt_revision=item.prompt_revision, max_count=item.max_count
            )
            for item in report.summary.kinds
        ),
        language_sets=report_language_sets(report),
    )


class CountVerifier(Protocol):
    """The configured verifier's live call (``VisualVerifier.verify_live``)."""

    async def verify_live(
        self, request: VisualVerificationRequest, *, deadline_monotonic: float | None = None
    ) -> VerificationReport: ...


def read_image(
    project_paths: ProjectPaths, relative: str, sha256: str, role: ImageRole, max_pixels: int
) -> ImagePayload:
    """Read one set image; its bytes must hash to the registered digest and decode a header."""

    limit = MAX_SOURCE_IMAGE_BYTES if role is ImageRole.SOURCE else MAX_CANDIDATE_IMAGE_BYTES
    try:
        path = project_paths.resolve(
            relative, approved_directories=IMAGE_DIRECTORIES, require_exists=True
        )
        with path.open("rb") as handle:
            data = handle.read(limit + 1)
    except (ProjectPathError, OSError) as error:
        raise CountQualificationError(f"count set image {relative} could not be read") from error
    if len(data) > limit:
        raise CountQualificationError(f"count set image {relative} exceeds the byte bound")
    if hashlib.sha256(data).hexdigest() != sha256:
        raise CountQualificationError(
            f"count set image {relative} does not match its registered SHA-256"
        )
    try:
        header = read_encoded_image_header(data, max_image_pixels=max_pixels)
        return _payload(data, role, ImageMediaType(header.media_type), header.width, header.height)
    except (ValueError, ValidationError) as error:
        raise CountQualificationError(
            f"count set image {relative} is not a supported image within the pixel bound"
        ) from error


def _failed_row(trial: Trial, code: str, latency: float) -> TrialRow:
    return _row(trial, "call_failed", code, None, None, None, latency)


def _row(
    trial: Trial,
    outcome: Literal["answered", "call_failed"],
    code: str | None,
    prompt_sha256: str | None,
    status: RequirementStatus | None,
    count: CountObservation | None,
    latency: float,
) -> TrialRow:
    attested, false, exact, unverifiable = row_flags(trial, status, count)
    return TrialRow(
        case_id=trial.case_id,
        index=trial.index,
        language=trial.language,
        claim=trial.claim,
        kind=trial.kind,
        expected_total=trial.expected_total,
        true_total=trial.true_total,
        source_total=trial.source_total,
        candidate_sha256=trial.candidate_sha256,
        outcome=outcome,
        error_code=code,
        prompt_sha256=prompt_sha256,
        status=status,
        count=count,
        attested=attested,
        false_attestation=false,
        exact=exact,
        unverifiable=unverifiable,
        latency_seconds=float(latency),
    )


def _trial_request(
    trial: Trial,
    *,
    project_paths: ProjectPaths,
    case: CountCase,
    reader: tuple[str, str],
    allow_cloud: bool,
    max_pixels: int,
) -> VisualVerificationRequest:
    """The request of one trial; the images are re-read, so the bytes sent are the bytes just
    hashed against the registration."""

    source = read_image(
        project_paths, case.source_image, case.source_sha256, ImageRole.SOURCE, max_pixels
    )
    candidate = read_image(
        project_paths, case.candidate_image, case.candidate_sha256, ImageRole.CANDIDATE, max_pixels
    )
    return trial_request(
        request_id=f"{trial.case_id}.{trial.index}",
        trial_kind=trial.kind,
        claim=trial.claim,
        entity=trial.entity,
        source_total=trial.source_total,
        source=source,
        candidate=candidate,
        provider_id=reader[0],
        model_id=reader[1],
        allow_cloud=allow_cloud,
    )


async def _run_trial(
    trial: Trial,
    *,
    project_paths: ProjectPaths,
    case: CountCase,
    verifier: CountVerifier,
    reader: tuple[str, str],
    allow_cloud: bool,
    max_pixels: int,
    clock: Callable[[], float],
) -> TrialRow:
    request = await asyncio.to_thread(
        _trial_request,
        trial,
        project_paths=project_paths,
        case=case,
        reader=reader,
        allow_cloud=allow_cloud,
        max_pixels=max_pixels,
    )
    started = clock()
    try:
        report = await verifier.verify_live(request)
    except VisualVerifierError as error:
        return _failed_row(trial, error.code, clock() - started)
    latency = clock() - started
    provenance = report.provenance
    if (
        provenance.verifier_provider_id != reader[0]
        or provenance.verifier_model_id != reader[1]
        or provenance.evidence_source is not VerificationEvidenceSource.LIVE_SERVICE
        or provenance.escalation is not None
        or provenance.prompt_revision != KIND_REVISIONS[trial.kind]
        or provenance.source_sha256 != case.source_sha256
        or provenance.candidate_sha256 != case.candidate_sha256
    ):
        return _failed_row(trial, "provenance_mismatch", latency)
    checks = [item for item in report.payload.checks if item.requirement_id == REQUIREMENT_ID]
    if len(checks) != 1:
        return _failed_row(trial, "count_check_missing", latency)
    check = checks[0]
    return _row(
        trial, "answered", None, provenance.prompt_sha256, check.status, check.count, latency
    )


async def run_qualification(
    settings: RuntimeSettings,
    project_paths: ProjectPaths,
    count_set: CountVerifierSet,
    verifier: CountVerifier,
    *,
    concurrency: int,
    clock: Callable[[], float] = time.monotonic,
    preflight: Callable[[tuple[VisualVerificationRequest, ...]], None] | None = None,
) -> CountQualificationReport:
    """Run every claim of the registered set once through ``verifier``; build the report.

    Refused before any call: no thresholds block, an unregistered or different set digest,
    an unqualifiable or oversized route, an image that does not read, hash or decode (an
    oversized set is already refused when it is validated), or a ``preflight`` refusal of
    the whole batch of requests (the claude route's budget, pre-mortem Flaw 4). Calls run on
    a dynamic pool of ``concurrency`` workers; a failed call is a failed row (the run cannot
    pass); a ``CountRouteStopError`` (a refused paid call) and any other error abort the run
    without a report.
    """

    if type(concurrency) is not int or not 1 <= concurrency <= MAX_CONCURRENCY:
        raise CountQualificationError(f"concurrency must be an integer in 1..{MAX_CONCURRENCY}")
    block = qualification_settings(settings)
    if block.set_sha256 == UNREGISTERED_SHA256:
        raise CountQualificationError("set_sha256 is not registered (all zeros)")
    if set_digest(count_set) != block.set_sha256:
        raise CountQualificationError("the count set digest differs from set_sha256")
    route = route_identity(settings)
    # The set bound keeps REPORT_RESERVE_BYTES for this; refused here, before any call.
    if len(_report_text({"route": route}).encode("utf-8")) > MAX_ROUTE_BYTES:
        raise CountQualificationError(
            f"the route identity exceeds {MAX_ROUTE_BYTES} bytes, so the report could exceed "
            "its size bound"
        )
    correction = settings.correction
    if correction is None:  # qualification_settings already refused; kept for the type checker
        raise CountQualificationError("correction is not configured")
    max_pixels = correction.service.max_image_pixels
    for case in count_set.cases:
        read_image(
            project_paths, case.source_image, case.source_sha256, ImageRole.SOURCE, max_pixels
        )
        read_image(
            project_paths,
            case.candidate_image,
            case.candidate_sha256,
            ImageRole.CANDIDATE,
            max_pixels,
        )
    cases = {case.case_id: case for case in count_set.cases}
    trials = count_set.trials()
    reader = reader_identity(route)
    allow_cloud = route["kind"] == "claude"
    if preflight is not None:
        preflight(
            tuple(
                _trial_request(
                    trial,
                    project_paths=project_paths,
                    case=cases[trial.case_id],
                    reader=reader,
                    allow_cloud=allow_cloud,
                    max_pixels=max_pixels,
                )
                for trial in trials
            )
        )
    rows: list[TrialRow | None] = [None] * len(trials)
    pending = iter(range(len(trials)))

    async def worker() -> None:
        # Dynamic dispatch: each worker takes the next unclaimed trial when it is free.
        for index in pending:
            trial = trials[index]
            rows[index] = await _run_trial(
                trial,
                project_paths=project_paths,
                case=cases[trial.case_id],
                verifier=verifier,
                reader=reader,
                allow_cloud=allow_cloud,
                max_pixels=max_pixels,
                clock=clock,
            )

    try:
        async with asyncio.TaskGroup() as group:
            for _ in range(min(concurrency, len(trials))):
                group.create_task(worker())
    except ExceptionGroup as group:
        first = group.exceptions[0]
        if isinstance(first, CountRouteStopError):
            raise CountQualificationError(
                f"the run stopped at a refused route call ({first}); no report is written"
            ) from None
        raise first from None
    finished = tuple(row for row in rows if row is not None)
    if len(finished) != len(trials):
        raise CountQualificationError("the run ended before every claim was called")
    thresholds = thresholds_of(block)
    summary = summarise(finished, thresholds)
    return CountQualificationReport(
        schema_version="count-verifier-qualification/2",
        set_sha256=block.set_sha256,
        count_set=count_set,
        route_sha256=identity_digest(route),
        route=route,
        thresholds=thresholds,
        concurrency=concurrency,
        rows=finished,
        summary=summary,
        passed=summary.passed,
    )


__all__ = [
    "CLAUDE_ROUTE_FIELDS",
    "KIND_REVISIONS",
    "REPORT_ROUTE_KINDS",
    "REPORT_SCHEMA",
    "REPORT_SCHEMA_V1",
    "SET_SCHEMA",
    "UNREGISTERED_SHA256",
    "CountCase",
    "CountQualificationError",
    "CountQualificationReport",
    "CountReading",
    "CountRouteStopError",
    "CountVerifier",
    "CountVerifierSet",
    "KindSummary",
    "QualificationSummary",
    "QualifiedCountRoute",
    "QualifiedKind",
    "Thresholds",
    "Trial",
    "TrialRow",
    "case_trials",
    "claude_route_identity",
    "comparable_route",
    "load_report",
    "load_set",
    "qualification_settings",
    "read_claim",
    "read_image",
    "reader_identity",
    "report_bytes_bound",
    "report_digest",
    "report_language_sets",
    "report_route_kind",
    "route_differences",
    "route_identity",
    "row_flags",
    "run_qualification",
    "set_digest",
    "summarise",
    "thresholds_of",
    "trial_request",
    "verified_route",
    "vlm_route_identity",
    "write_report",
]
