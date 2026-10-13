"""Count-verifier qualification (R-073, R-253, R-110; R3-COUNT-VERIFIER-QUAL).

``automatic_count_pass: count_verified`` lets the verifier's own typed count reading skip the
human final count (decision 295 F4, G17). This module measures that reading on a labelled set
the user registers, and binds the gate to the measured result.

Fail-closed allowlist invariant: ``count_verified`` attests a count ONLY when the configured
verifier route (provider, model, runtime, weights, request parameters and the rendered prompt
fingerprint) equals the route of a loaded, hash-bound report whose set digest and thresholds
equal the profile's, whose rows recompute to a passing verdict for the count kind used
(``total`` read at V04, ``relative`` at V06), and whose qualified maximum covers the attested
total. Anything else (no report, an unreadable or altered report, any differing route field,
an escalated or other-revision reading, a larger total) never attests.

- The set (``count-verifier-set/1``) is the user's: per case a SOURCE and a CANDIDATE image
  with their SHA-256 and true counts, the counted entity text, a grammar language and the
  claims. The application reads every claim with the production readers (``attested_total``,
  ``application_change``); an unreadable claim refuses the set, and every case probes the
  totals N, N-1 and N+1 of each kind it uses wherever that total is valid.
- The runner makes one live call per claim through the configured verifier and decides
  attestation with the F4 functions (``attested_match``; ``relative_attested`` under method B,
  the registered SOURCE count standing in for the SAM count). A false attestation is an
  attested reading of a claim whose total differs from the true count.
- The report (``count-verifier-qualification/1``) embeds the set, the route identity and the
  rows; the row flags, the per-kind summaries and the verdict are recomputed on load.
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
from image_correction.config import (
    MAX_COUNT_QUALIFICATION_CASES,
    ConfigurationError,
    CountVerifierQualificationSettings,
    RuntimeSettings,
)
from image_correction.contracts import FrozenJsonMapping, ImageSize, Sha256Digest
from image_correction.count_claims import CLAIM_LANGUAGES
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
    VerificationProvenance,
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
REPORT_SCHEMA: Final = "count-verifier-qualification/1"
# Protocol-bound: a set digest of all zeros names no registered set (the example's value).
UNREGISTERED_SHA256: Final = "0" * 64
# Protocol-bound parser limits: a set and a report are bounded JSON records.
MAX_SET_BYTES: Final = 8 * 1024 * 1024
MAX_REPORT_BYTES: Final = 64 * 1024 * 1024
MAX_CLAIMS_PER_CASE: Final = 16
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
# The F4 prompt revision of each kind: a total is attested from a V04 call, a relative COUNT
# or a T2 removal from a V06 call (both SOURCE rows, wire-identical, research question 3).
KIND_REVISIONS: Final[Mapping[str, EditRevision]] = MappingProxyType(
    {"total": COUNT_VERIFY_REVISION, "relative": SOURCE_COUNT_VERIFY_REVISION}
)
# Route identity allowlist: every vision field that changes what the verifier reads. Ports,
# URLs, timeouts, paths, GPU ids and the gateway are deployment plumbing, not the reading.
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
        for case in self.cases:
            for path, digest in (
                (case.source_image, case.source_sha256),
                (case.candidate_image, case.candidate_sha256),
            ):
                if digests.setdefault(path, digest) != digest:
                    raise ValueError(f"image {path} is registered with two digests")
                # A case-insensitive file system reads both spellings as one file.
                if spellings.setdefault(path.casefold(), path) != path:
                    raise ValueError(f"image paths {path} and {spellings[path.casefold()]} collide")
        return self

    def trials(self) -> tuple[Trial, ...]:
        return tuple(trial for case in self.cases for trial in case_trials(case))


def set_digest(count_set: CountVerifierSet) -> str:
    """The canonical digest the profile pins (``count_verifier_qualification.set_sha256``)."""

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


def _read_json(path: Path, *, limit: int, label: str) -> Any:
    try:
        with path.open("rb") as handle:
            data = handle.read(limit + 1)
    except OSError as error:
        raise CountQualificationError(f"{label} could not be read") from error
    if len(data) > limit:
        raise CountQualificationError(f"{label} exceeds the size bound")
    try:
        return loads_bounded(
            data,
            max_depth=MAX_STORED_JSON_DEPTH,
            object_pairs_hook=_no_duplicates,
            parse_constant=_no_constant,
        )
    except ValueError as error:
        raise CountQualificationError(
            f"{label} is not strict JSON (duplicate key, non-finite number, depth or encoding)"
        ) from error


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
    """Per-kind counts recomputed from the rows; the stored copy must equal the recomputed."""

    kind: CountKind
    prompt_revision: StrictStr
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
    # At least ``min_cases`` cases, at least one negative probe and no failed call.
    passed: StrictBool


class Thresholds(_Model):
    min_cases: StrictInt = Field(ge=1, le=MAX_COUNT_QUALIFICATION_CASES)
    max_false_attestations: StrictInt = Field(ge=0, le=MAX_COUNT_QUALIFICATION_CASES)
    confidence: StrictFloat = Field(gt=0.0, lt=1.0, allow_inf_nan=False)


class QualificationSummary(_Model):
    """The run's verdict (decision 308b) and its per-kind breakdown, recomputed on load."""

    # Denominators: distinct labelled cases (images), every probe, and the probes whose
    # total differs from the true count (the only ones that can attest falsely).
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
    failed = sum(row.outcome == "call_failed" for row in selected)
    cases = len({row.case_id for row in selected})
    false = sum(row.false_attestation for row in selected)
    exact = sum(row.exact for row in selected)
    latencies = [row.latency_seconds for row in selected]
    languages: dict[str, int] = {}
    for row in selected:
        languages[row.language] = languages.get(row.language, 0) + 1
    return KindSummary(
        kind=kind,
        prompt_revision=KIND_REVISIONS[kind],
        cases=cases,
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
        failed_calls=failed,
        max_count=max((row.true_total for row in positives), default=0),
        languages=tuple(
            LanguageTrials(language=language, trials=languages[language])
            for language in sorted(languages)
        ),
        latency_p50_seconds=nearest_rank(latencies, 50),
        latency_p95_seconds=nearest_rank(latencies, 95),
        latency_max_seconds=max(latencies),
        passed=cases >= thresholds.min_cases and negatives >= 1 and failed == 0,
    )


def summarise(rows: Iterable[TrialRow], thresholds: Thresholds) -> QualificationSummary:
    """The run's counts, bound and verdict, with a breakdown per count kind present.

    Pass (decision 308b): every kind present passes (at least ``min_cases`` cases, a negative
    probe, no failed call) and the run has at most ``max_false_attestations`` false
    attestations over all its probes; integer counts, so there is no rounding.
    """

    values = tuple(rows)
    if not values:
        raise ValueError("a qualification summary needs at least one row")
    kinds = tuple(
        _kind_summary(kind, selected, thresholds)
        for kind in ("total", "relative")
        if (selected := [row for row in values if row.kind == kind])
    )
    negatives = sum(item.negatives for item in kinds)
    false = sum(item.false_attestations for item in kinds)
    return QualificationSummary(
        images=len({row.case_id for row in values}),
        trials=len(values),
        negatives=negatives,
        false_attestations=false,
        false_attestation_upper_bound=clopper_pearson_upper(
            false, negatives, thresholds.confidence
        ),
        failed_calls=sum(item.failed_calls for item in kinds),
        kinds=kinds,
        passed=all(item.passed for item in kinds) and false <= thresholds.max_false_attestations,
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

    schema_version: Literal["count-verifier-qualification/1"]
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
            ) != (
                row.case_id,
                row.index,
                row.language,
                row.claim,
                row.kind,
                row.expected_total,
                row.true_total,
                row.source_total,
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


def report_digest(report: CountQualificationReport) -> str:
    """The canonical digest a profile binds (``count_verifier_qualification.report_sha256``)."""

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
    """Write ``report`` atomically to a new ``path`` (LF, sorted keys); return its digest."""

    document = report.model_dump(mode="json")
    data = json.dumps(document, ensure_ascii=False, indent=2, sort_keys=True, allow_nan=False)
    path.parent.mkdir(parents=True, exist_ok=True)
    staging = path.parent / f".{path.name}.{secrets.token_hex(8)}.tmp"
    try:
        with staging.open("xb") as stream:
            stream.write((data + "\n").encode("utf-8"))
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
    correction = settings.correction
    block = None if correction is None else correction.review.count_verifier_qualification
    if block is None:
        raise CountQualificationError(
            "correction.review.count_verifier_qualification is not configured"
        )
    return block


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
) -> VisualVerificationRequest:
    """One COUNT row bound to the entity, as the F4 path builds it (``_count_fields``).

    A relative row asks the SOURCE count; the registered SOURCE count stands in for the SAM
    count of method B (out of band, never in the prompt).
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
    )


def _prompt_fingerprint(kind: CountKind, model_id: str) -> dict[str, str]:
    request = trial_request(
        request_id=f"probe.{kind}",
        trial_kind=kind,
        claim=_PROBE_CLAIMS[kind],
        entity=_PROBE_ENTITY,
        source_total=1,
        source=_payload(_probe_png(0), ImageRole.SOURCE, ImageMediaType.PNG, 1, 1),
        candidate=_payload(_probe_png(255), ImageRole.CANDIDATE, ImageMediaType.PNG, 1, 1),
        provider_id="qwen",
        model_id=model_id,
    )
    prompt = observation_prompt(request)
    if prompt.prompt_revision != KIND_REVISIONS[kind]:
        raise CountQualificationError(f"the {kind} probe no longer renders {KIND_REVISIONS[kind]}")
    return {"prompt_revision": prompt.prompt_revision, "prompt_sha256": prompt.prompt_sha256}


def route_identity(settings: RuntimeSettings) -> dict[str, Any]:
    """Every configured value that changes the count reading, plus the prompt fingerprints.

    Only the Qwen observation-first route reads typed counts that F4 can attest; claude-api
    and the full-payload protocol are refused by name.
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
        "vision": {name: getattr(vision, name) for name in ROUTE_VISION_FIELDS},
        "request_parameters": parameters,
        "prompts": {
            kind: _prompt_fingerprint(kind, selection.model_id) for kind in ("total", "relative")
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


@dataclass(frozen=True, slots=True)
class QualifiedCountRoute:
    """The verified, passing qualification of the configured route, held for F4 at use."""

    report_sha256: str
    route_sha256: str
    provider_id: str
    model_id: str
    kinds: tuple[QualifiedKind, ...]

    def admits(
        self, provenance: VerificationProvenance, readings: Iterable[tuple[str, int | None]]
    ) -> bool:
        """Whether every attested reading lies inside the qualification.

        The call must be the qualified provider and model with no escalation, each reading's
        kind must be qualified at the call's prompt revision, and its total must be 1 up to
        the kind's qualified maximum. No reading admits nothing.
        """

        values = tuple(readings)
        if (
            not values
            or provenance.verifier_provider_id != self.provider_id
            or provenance.verifier_model_id != self.model_id
            or provenance.escalation is not None
        ):
            return False
        qualified: dict[str, QualifiedKind] = {item.kind: item for item in self.kinds}
        for kind, observed in values:
            item = qualified.get(kind)
            if (
                item is None
                or provenance.prompt_revision != item.prompt_revision
                or type(observed) is not int
                or not 1 <= observed <= item.max_count
            ):
                return False
        return True


def verified_route(settings: RuntimeSettings, project_paths: ProjectPaths) -> QualifiedCountRoute:
    """Load and check the bound report of ``count_verified``; refuse by name otherwise.

    The report digest must equal ``report_sha256``, its set and thresholds the profile's,
    its route the configured route field by field, and its recomputed verdict must pass.
    """

    block = qualification_settings(settings)
    if block.report_path is None or block.report_sha256 is None:
        raise CountQualificationError("count_verified needs report_path and report_sha256")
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
    differing = route_differences(deep_thaw(report.route), route_identity(settings))
    if differing:
        raise CountQualificationError(
            "the report route differs from the configured route: " + ", ".join(differing)
        )
    if not report.passed:
        raise CountQualificationError("the report verdict is failed")
    return QualifiedCountRoute(
        report_sha256=block.report_sha256,
        route_sha256=report.route_sha256,
        provider_id=settings.verification.provider_id,
        model_id=settings.verification.model_id,
        kinds=tuple(
            QualifiedKind(
                kind=item.kind, prompt_revision=item.prompt_revision, max_count=item.max_count
            )
            for item in report.summary.kinds
        ),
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


async def _run_trial(
    trial: Trial,
    *,
    project_paths: ProjectPaths,
    case: CountCase,
    verifier: CountVerifier,
    verification: Mapping[str, Any],
    max_pixels: int,
    clock: Callable[[], float],
) -> TrialRow:
    # Re-read per call: the bytes sent are the bytes just hashed against the registration.
    source = await asyncio.to_thread(
        read_image,
        project_paths,
        case.source_image,
        case.source_sha256,
        ImageRole.SOURCE,
        max_pixels,
    )
    candidate = await asyncio.to_thread(
        read_image,
        project_paths,
        case.candidate_image,
        case.candidate_sha256,
        ImageRole.CANDIDATE,
        max_pixels,
    )
    request = trial_request(
        request_id=f"{trial.case_id}.{trial.index}",
        trial_kind=trial.kind,
        claim=trial.claim,
        entity=trial.entity,
        source_total=trial.source_total,
        source=source,
        candidate=candidate,
        provider_id=verification["provider_id"],
        model_id=verification["model_id"],
    )
    started = clock()
    try:
        report = await verifier.verify_live(request)
    except VisualVerifierError as error:
        return _failed_row(trial, error.code, clock() - started)
    latency = clock() - started
    provenance = report.provenance
    if (
        provenance.verifier_provider_id != verification["provider_id"]
        or provenance.verifier_model_id != verification["model_id"]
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
) -> CountQualificationReport:
    """Run every claim of the registered set once through ``verifier``; build the report.

    Refused before any call: no thresholds block, an unregistered or different set digest,
    an unqualifiable route, or an image that does not read, hash or decode. Calls run on a
    dynamic pool of ``concurrency`` workers; a failed call is a failed row (the run cannot
    pass), and any other error aborts the run without a report.
    """

    if type(concurrency) is not int or not 1 <= concurrency <= MAX_CONCURRENCY:
        raise CountQualificationError(f"concurrency must be an integer in 1..{MAX_CONCURRENCY}")
    block = qualification_settings(settings)
    if block.set_sha256 == UNREGISTERED_SHA256:
        raise CountQualificationError("set_sha256 is not registered (all zeros)")
    if set_digest(count_set) != block.set_sha256:
        raise CountQualificationError("the count set digest differs from set_sha256")
    route = route_identity(settings)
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
                verification=route["verification"],
                max_pixels=max_pixels,
                clock=clock,
            )

    try:
        async with asyncio.TaskGroup() as group:
            for _ in range(min(concurrency, len(trials))):
                group.create_task(worker())
    except ExceptionGroup as group:
        raise group.exceptions[0] from None
    finished = tuple(row for row in rows if row is not None)
    if len(finished) != len(trials):
        raise CountQualificationError("the run ended before every claim was called")
    thresholds = thresholds_of(block)
    summary = summarise(finished, thresholds)
    return CountQualificationReport(
        schema_version="count-verifier-qualification/1",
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
    "KIND_REVISIONS",
    "REPORT_SCHEMA",
    "SET_SCHEMA",
    "UNREGISTERED_SHA256",
    "CountCase",
    "CountQualificationError",
    "CountQualificationReport",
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
    "load_report",
    "load_set",
    "qualification_settings",
    "read_claim",
    "read_image",
    "report_digest",
    "route_differences",
    "route_identity",
    "row_flags",
    "run_qualification",
    "set_digest",
    "summarise",
    "thresholds_of",
    "trial_request",
    "verified_route",
    "write_report",
]
