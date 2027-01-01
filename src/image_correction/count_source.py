"""The independent source count of a relative COUNT's entity (decisions 304, 317(3), R-253).

A relative COUNT ("add two more mugs") asks for M + k instances, where M is the count of
the bound entity in the source image. The verifier reads M and the candidate count in one
call, so its own M can never pass the row (F-A4-1). ``count_verification.relative_count``
selects how the form is verified (``relative_count_method`` maps it to a method token):

- ``sam_cross_check`` (method B with ``source_counter: sam``, production): at automatic
  authorization, under ``count_verification.use: attest``, one batched SAM request counts each bound
  entity (``run_count_sources``), or an earlier record of the same job whose whole key
  matches is reused (``reusable``). The records are stored in the hash-bound support
  evidence. The row passes only when the verifier's typed SOURCE count equals that SAM
  count, at least one, and the candidate count is M + k (``cross_check_attests``), checked
  by F1 (``count_source_references``) and again by F4 (``stored_count_source``).
- ``vlm_cross_check`` / ``claude_cross_check`` (method B with ``source_counter: vlm`` or
  ``claude``, decision 317(3)): the same, except that one single-image call of that counter
  reads M (``count_source_counter``); the record names the counter and its identity
  digest, and only a record of exactly the configured counter serves (``method_admits``).
- ``unverified`` (method A, evaluation baseline): no record exists, so the form always
  ends unverified.

Fail-closed allowlist: only a ``counted`` record (a clean SAM detection, 1 <= M <= the
configured plural cap) bound to this job, this source digest, this requirement id and the
NFKC-casefolded text of the one entity the requirement is bound to can lift the row. A miss
(M = 0), an over-cap, review-required or resource-limited query, a failed or late call, a
provenance mismatch, a second record for the requirement, a COUNT bound to several entities
or any disagreement leaves it unverifiable. Timings are observations, never gate inputs.
"""

from __future__ import annotations

import hashlib
import json
import math
import re
import time
import unicodedata
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass
from types import MappingProxyType
from typing import TYPE_CHECKING, Any, Final, Literal, Self

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    StrictBool,
    StrictFloat,
    StrictInt,
    ValidationError,
    model_validator,
)

from image_correction.add_counts import COUNT_VALUE_MAX
from image_correction.audit_plan import AuditPlan, RequirementKind
from image_correction.contracts import RegistryId, Sha256Digest
from image_correction.count_observation import (
    CountBound,
    CountObservation,
    attested_change,
    change_of,
    cross_check_attests,
)
from image_correction.count_removal import CountBinding, count_bindings
from image_correction.json_depth import MAX_STORED_JSON_DEPTH, validate_json_bounded
from image_correction.language_fields import CountReading
from image_correction.sam3_contracts import (
    SamProvenance,
    SamQuery,
    SamRequest,
    SamResponse,
    SamWorkItem,
)
from image_correction.sam_count_route import SamConceptRecord, concept_source

if TYPE_CHECKING:
    from image_correction.config import CountVerificationSettings
    from image_correction.support_assembly import SamSupportExecutor, SupportAssemblyRequest

_SHA256: Final = re.compile(r"[0-9a-f]{64}")
# The internal method tokens (``relative_count_method`` of ``count_verification``): method B
# names its source counter, so a record of another counter never serves it.
SAM_CROSS_CHECK: Final = "sam_cross_check"
VLM_CROSS_CHECK: Final = "vlm_cross_check"
CLAUDE_CROSS_CHECK: Final = "claude_cross_check"
GEMINI_CROSS_CHECK: Final = "gemini_cross_check"
OPENAI_CROSS_CHECK: Final = "openai_cross_check"
UNVERIFIED: Final = "unverified"
CROSS_CHECK_COUNTERS: Final[Mapping[str, str]] = MappingProxyType(
    {
        SAM_CROSS_CHECK: "sam",
        VLM_CROSS_CHECK: "vlm",
        CLAUDE_CROSS_CHECK: "claude",
        GEMINI_CROSS_CHECK: "gemini",
        OPENAI_CROSS_CHECK: "openai",
    }
)
RELATIVE_COUNT_METHODS: Final = (
    SAM_CROSS_CHECK,
    VLM_CROSS_CHECK,
    CLAUDE_CROSS_CHECK,
    GEMINI_CROSS_CHECK,
    OPENAI_CROSS_CHECK,
    UNVERIFIED,
)
SourceCounterKind = Literal["vlm", "claude", "gemini", "openai"]
# Protocol-bound: the call-based SOURCE counters a stored record may name (an exact allowlist; a
# retired or differently spelled kind is never reusable).
SOURCE_COUNTER_KINDS: Final[tuple[SourceCounterKind, ...]] = (
    "vlm",
    "claude",
    "gemini",
    "openai",
)


@dataclass(frozen=True, slots=True)
class SourceCounterIdentity:
    """A call-based SOURCE counter as configured: its kind and its identity digest.

    A stored record serves method B only when it names exactly this counter (design 2: the
    source counter is not in the route identity, so its own identity is held per record).
    """

    kind: SourceCounterKind
    sha256: str

    def __post_init__(self) -> None:
        if self.kind not in SOURCE_COUNTER_KINDS or not (
            isinstance(self.sha256, str) and _SHA256.fullmatch(self.sha256)
        ):
            raise ValueError("source counter identity is invalid")


# One conversion over ``(ENTITY text, claim language set)`` keys: ``sam_count_route.concepts_for``
# bound to a client, identity, timeout and copy distance by the caller.
ConceptConverter = Callable[
    [Iterable[tuple[str, frozenset[str]]]], Mapping[tuple[str, frozenset[str]], SamConceptRecord]
]


@dataclass(frozen=True, slots=True)
class ConceptBasis:
    """What a SAM source count's English concept is held to (G2j).

    ``translator_sha256`` is the identity digest of the configured translator (a converted
    concept must name it; ``None`` serves no converted concept). ``tags_required`` is
    ``requirement_planner.language_fields.mode: required``: the planner states each claim's
    language, so a claim without a tag has no language and never reads as English. Under ``off``
    no tag exists, so the profile's explicit verbatim language set supplies the basis.
    """

    translator_sha256: str | None
    tags_required: bool
    verbatim_languages: frozenset[str]

    def __post_init__(self) -> None:
        if not self.verbatim_languages or not all(
            isinstance(item, str) and item for item in self.verbatim_languages
        ):
            raise ValueError("concept verbatim languages must be a non-empty set of tags")
        if self.translator_sha256 is not None and not (
            isinstance(self.translator_sha256, str) and _SHA256.fullmatch(self.translator_sha256)
        ):
            raise ValueError("concept translator identity is invalid")

    def languages(self, tags: Iterable[str]) -> frozenset[str]:
        """The claim's language set: the planner's tags (``tag_languages``), never the text."""

        values = tuple(tags)
        # A stated tag is read as stated (a malformed one gives no language); only a claim with no
        # tag at all, under ``off``, uses the explicitly configured language set.
        if values or self.tags_required:
            return _claim_languages(values)
        return self.verbatim_languages


def relative_count_method(block: CountVerificationSettings | None) -> str:
    """The method token of the configured relative COUNT verification (decisions 304, 317(3)).

    Method B is the token of its source counter (``sam_cross_check``, ``vlm_cross_check``,
    ``claude_cross_check``); method A and route ``none`` are ``unverified``, which never
    attests (fail closed).
    """

    if (
        block is None
        or block.route == "none"
        or block.relative_count.method != "cross_check"
        or block.relative_count.source_counter is None
    ):
        return UNVERIFIED
    counter = block.relative_count.source_counter
    return next(token for token, kind in CROSS_CHECK_COUNTERS.items() if kind == counter)


COUNT_SOURCE_SCHEMA: Final = "count-source-v1"
# Protocol-bound: ``SamQuery.max_candidates`` accepts at most 128 per query.
_SAM_QUERY_CANDIDATE_MAX: Final = 128
# Protocol-bound: ``SamRequest.queries`` accepts at most 64 queries per request.
_SAM_REQUEST_QUERY_MAX: Final = 64
# Protocol-bound: ``SamQuery.text`` accepts at most 512 characters.
_SAM_TEXT_MAX: Final = 512

CountSourceStatus = Literal[
    # A clean detection whose candidate count is within the configured plural cap.
    "counted",
    # SAM found no instance: M = 0 is a miss for a form that implies the entity exists.
    "not_detected",
    "over_limit",
    "review_required",
    "resource_limited",
    # The call raised, ran out of time or returned a response bound to another request.
    "sam_failed",
    "provenance_mismatch",
    # No pinned SAM provenance or executor, or no time left before the call.
    "sam_unavailable",
    # A vlm or claude counter (``count_source_counter``) answered null: it cannot count.
    "counter_unreadable",
    # Its reply arrived but is not the strict JSON count.
    "counter_reply_invalid",
    # Its call raised, timed out or answered from another model.
    "counter_failed",
    # The call was refused before any answer: the job forbids the cloud, or the ledger
    # (budget, cap, reused call id) or the Claude setup refused it.
    "counter_refused",
    # No client, or no time left before the call.
    "counter_unavailable",
    # A SAM count that was never asked: the claim has no English concept (G2i), so SAM never
    # receives the source-language text. The job goes to review.
    "concept_refused",
]
# Statuses that hold a SAM response (its digest and the configured provenance).
_ANSWERED: Final = frozenset(
    {"counted", "not_detected", "over_limit", "review_required", "resource_limited"}
)
# The statuses of a vlm or claude counter, and those that name its reply.
_COUNTER_STATUSES: Final = frozenset(
    {
        "counted",
        "not_detected",
        "counter_unreadable",
        "counter_reply_invalid",
        "counter_failed",
        "counter_refused",
        "counter_unavailable",
    }
)
_COUNTER_REPLIED: Final = frozenset(
    {"counted", "not_detected", "counter_unreadable", "counter_reply_invalid"}
)


class CounterPicture(BaseModel):
    """The one picture a counter call saw: the source's own hash and the hash that was sent."""

    model_config = ConfigDict(extra="forbid", frozen=True, strict=True, hide_input_in_errors=True)

    original_sha256: Sha256Digest
    transfer_sha256: Sha256Digest


def counter_picture(
    transfers: Iterable[Mapping[str, Any]], *, source_sha256: str
) -> CounterPicture | None:
    """The picture record of a source count call, else ``None`` (the answer is no evidence).

    The transport must report exactly one picture, and it must be the source the count is about.
    """

    sent = tuple(transfers)
    if len(sent) != 1 or sent[0].get("original_sha256") != source_sha256:
        return None
    try:
        return CounterPicture(
            original_sha256=sent[0]["original_sha256"], transfer_sha256=sent[0]["transfer_sha256"]
        )
    except (KeyError, ValidationError):
        return None


class CountSourceRecord(BaseModel):
    """One source count of one relative COUNT requirement (decisions 304, 317(3)).

    A SAM count names no ``counter`` (so a SAM record keeps its stored bytes); a vlm or
    claude count names its counter, the counter's identity digest and its reply digest, and
    never a SAM provenance.
    """

    model_config = ConfigDict(
        extra="forbid", frozen=True, strict=True, hide_input_in_errors=True, allow_inf_nan=False
    )

    schema_version: Literal["count-source-v1"]
    job_id: RegistryId
    source_sha256: Sha256Digest
    requirement_id: RegistryId
    entity_text: str = Field(min_length=1, max_length=_SAM_TEXT_MAX)
    sam_provenance: SamProvenance | None
    sam_response_sha256: Sha256Digest | None
    status: CountSourceStatus
    count: StrictInt | None = Field(ge=0, le=COUNT_VALUE_MAX)
    # True when the count is an earlier record of the same job with an equal key.
    reused: StrictBool
    # Monotonic seconds of the SAM call (shared by the queries of one batch) or of the reuse.
    elapsed_seconds: StrictFloat = Field(ge=0)
    # A vlm, claude or gemini counter only (decision 317(3)); omitted from a SAM record's dump.
    counter: SourceCounterKind | None = Field(default=None, exclude_if=lambda value: value is None)
    counter_identity_sha256: Sha256Digest | None = Field(
        default=None, exclude_if=lambda value: value is None
    )
    counter_response_sha256: Sha256Digest | None = Field(
        default=None, exclude_if=lambda value: value is None
    )
    # The picture a counter's answer was read from. A record stored before it existed still loads,
    # but is neither reused nor a reference (``_same_counter``).
    counter_picture: CounterPicture | None = Field(
        default=None, exclude_if=lambda value: value is None
    )
    # A SAM count only (G2i): the English concept record whose phrase is the text SAM was asked,
    # bound to this entity text. A record without it never lifts a row; a refused concept is kept
    # beside the ``concept_refused`` status.
    concept: SamConceptRecord | None = Field(default=None, exclude_if=lambda value: value is None)

    @model_validator(mode="after")
    def validate_outcome(self) -> Self:
        if not self.entity_text.strip():
            raise ValueError("count source entity text must not be blank")
        if not math.isfinite(self.elapsed_seconds):
            raise ValueError("count source timing must be finite")
        held = self.concept
        if held is not None and (
            self.counter is not None
            or held.job_id != self.job_id
            or held.entity_text != self.entity_text
            or (held.phrase is None) != (self.status == "concept_refused")
        ):
            raise ValueError("a source concept belongs to the SAM count of its own entity text")
        picture = self.counter_picture
        if picture is not None and (
            self.counter is None
            or self.status not in _COUNTER_REPLIED
            or picture.original_sha256 != self.source_sha256
        ):
            raise ValueError("a counter picture belongs to a counter's answer about its source")
        if self.counter is not None:
            if (
                self.status not in _COUNTER_STATUSES
                or self.sam_provenance is not None
                or self.sam_response_sha256 is not None
                or self.counter_identity_sha256 is None
                or (self.counter_response_sha256 is not None) != (self.status in _COUNTER_REPLIED)
            ):
                raise ValueError("count source counter record does not match its status")
        elif (
            self.status in _COUNTER_STATUSES - _ANSWERED
            or self.counter_identity_sha256 is not None
            or self.counter_response_sha256 is not None
        ):
            raise ValueError("a SAM count source names no counter")
        # An answered SAM count holds the configured provenance and its response digest; a
        # provenance mismatch names only the response it refused; a failure holds neither.
        responded = self.status in _ANSWERED or self.status == "provenance_mismatch"
        if self.counter is None and (
            (self.sam_provenance is not None) != (self.status in _ANSWERED)
            or (self.sam_response_sha256 is not None) != responded
        ):
            raise ValueError("count source provenance does not match its status")
        if self.status == "counted":
            if self.count is None or self.count < 1:
                raise ValueError("a counted source holds at least one instance")
        elif self.status == "not_detected":
            if self.count != 0:
                raise ValueError("a source miss holds a zero count")
        elif self.count is not None:
            raise ValueError("an unanswered source count holds no number")
        if self.reused and self.status not in {"counted", "not_detected"}:
            raise ValueError("only an answered source count is reused")
        return self


def folded(text: str) -> tuple[str, ...]:
    """NFKC, casefolded words: the one comparison form of entity texts (as T2 uses)."""

    return tuple(unicodedata.normalize("NFKC", text).casefold().split())


def relative_targets(bindings: Mapping[str, CountBinding]) -> tuple[tuple[str, str], ...]:
    """``(requirement_id, entity_text)`` of every relative COUNT a SAM count can serve.

    A relative COUNT binding reads a SOURCE count and names no removal; it is countable
    only when it is bound to exactly one entity whose text SAM accepts. Order follows
    ``bindings`` (plan order).
    """

    return tuple(
        (requirement_id, binding.entities[0])
        for requirement_id, binding in bindings.items()
        if binding.source
        and binding.removed is None
        and binding.region_id is None
        and len(binding.entities) == 1
        and 0 < len(binding.entities[0]) <= _SAM_TEXT_MAX
        and binding.entities[0].strip()
    )


def plan_relative_targets(
    plan: AuditPlan, readings: Mapping[str, CountReading] | None = None
) -> tuple[tuple[str, str], ...]:
    """``relative_targets`` of the COUNT requirements of a validated plan.

    ``readings`` are the ledger's checked counts by requirement id; none, no change is read and
    so no requirement is a relative target.
    """

    kinds = {item.id: item.kind for item in plan.requirements}
    return tuple(
        target
        for target in relative_targets(count_bindings(plan, readings))
        if kinds.get(target[0]) is RequirementKind.COUNT
    )


def reusable(
    record: CountSourceRecord,
    *,
    job_id: str,
    source_sha256: str,
    requirement_id: str,
    entity_text: str,
    provenance: SamProvenance | None,
    counter: SourceCounterIdentity | None = None,
    languages: frozenset[str] | None = None,
    translator_sha256: str | None = None,
    verbatim_languages: frozenset[str] | None = None,
) -> bool:
    """Whether an earlier record answers this exact count (decision 305.3).

    Every key part must be equal: the job, the source digest, the requirement id, the
    folded entity text and the counter: the full pinned SAM provenance (repository,
    revision, runtime, device, precision) for SAM (``counter`` is ``None``), else the vlm
    or claude counter's kind and identity digest, with the record of the picture the counter saw
    (an older record without it is asked again). A SAM record also holds its English concept
    for the claim's ``languages`` and the configured translator (``concept_held``; no languages
    never reuses one). Only an answered count is reused; a failure is asked again.
    """

    return (
        record.status in {"counted", "not_detected"}
        and record.job_id == job_id
        and record.source_sha256 == source_sha256
        and record.requirement_id == requirement_id
        and folded(record.entity_text) == folded(entity_text)
        and _same_counter(record, provenance, counter)
        and (
            counter is not None
            or (
                languages is not None
                and verbatim_languages is not None
                and concept_held(
                    record,
                    languages,
                    translator_sha256=translator_sha256,
                    verbatim_languages=verbatim_languages,
                )
            )
        )
    )


def concept_held(
    record: CountSourceRecord,
    languages: frozenset[str],
    *,
    translator_sha256: str | None,
    verbatim_languages: frozenset[str],
) -> bool:
    """Whether a SAM count record names the English concept SAM was asked (G2i, G2j).

    The concept is the one ``concept_source(languages, verbatim_languages)`` decides: verbatim
    for a claim read wholly in the profile's verbatim languages, else the converted record, which
    names the configured translator
    (``translator_sha256``; none configured serves none). It carries an accepted phrase, the
    claim's own language set, and this record's job and entity text. ``languages`` are the
    planner's tags of the claim (``ConceptBasis.languages``), never read from the text.
    """

    held = record.concept
    return (
        held is not None
        and held.phrase is not None
        and held.concept_source == concept_source(languages, verbatim_languages)
        and held.languages == tuple(sorted(languages))
        and held.job_id == record.job_id
        and held.entity_text == record.entity_text
        and (
            held.concept_source == "verbatim_en"
            or (translator_sha256 is not None and held.vlm_identity_sha256 == translator_sha256)
        )
    )


def _same_counter(
    record: CountSourceRecord,
    provenance: SamProvenance | None,
    counter: SourceCounterIdentity | None,
) -> bool:
    if counter is None:
        return (
            record.counter is None
            and provenance is not None
            and record.sam_provenance == provenance
        )
    return (
        record.counter == counter.kind
        and record.counter_identity_sha256 == counter.sha256
        and record.sam_provenance is None
        and record.counter_picture is not None
    )


def _record(
    *,
    job_id: str,
    source_sha256: str,
    target: tuple[str, str],
    status: CountSourceStatus,
    elapsed: float,
    provenance: SamProvenance | None = None,
    response_sha256: str | None = None,
    count: int | None = None,
    concept: SamConceptRecord | None = None,
) -> CountSourceRecord:
    return CountSourceRecord(
        schema_version=COUNT_SOURCE_SCHEMA,
        job_id=job_id,
        source_sha256=source_sha256,
        requirement_id=target[0],
        entity_text=target[1],
        sam_provenance=provenance if status in _ANSWERED else None,
        sam_response_sha256=response_sha256,
        status=status,
        count=count,
        reused=False,
        elapsed_seconds=max(0.0, float(elapsed)),
        concept=concept,
    )


def response_sha256(response: SamResponse) -> str:
    """The digest of a SAM response, the form ``support_assembly`` binds."""

    return hashlib.sha256(
        json.dumps(
            response.model_dump(mode="json"), sort_keys=True, separators=(",", ":"), allow_nan=False
        ).encode("utf-8")
    ).hexdigest()


def run_count_sources(
    *,
    targets: tuple[tuple[str, str], ...],
    job_id: str,
    request_digest: str,
    source_image_id: str,
    source_sha256: str,
    source_bytes: bytes,
    width: int,
    height: int,
    expected_provenance: SamProvenance | None,
    executor: SamSupportExecutor | None,
    max_plural_candidates: int,
    timeout_seconds: float,
    deadline_monotonic: float | None,
    languages: frozenset[str],
    basis: ConceptBasis,
    convert: ConceptConverter,
    prior: Iterable[CountSourceRecord] = (),
    monotonic: Callable[[], float] = time.monotonic,
) -> tuple[CountSourceRecord, ...]:
    """Count each target's entity once with SAM, or reuse an equal earlier record.

    SAM takes English only (G2i, G2j): the query text is the phrase of the entity's English concept
    record, which ``convert`` (``sam_count_route.concepts_for``, the conversion the ``sam`` route
    uses) builds for the claim's ``languages`` (the planner's tags, ``basis.languages``): verbatim
    for a claim read in exactly English, else one counted model call. An entity with no accepted
    phrase is a ``concept_refused`` record and is never sent, so the form stays unverifiable and
    the job goes to review. One batched request (``selection: all``, the configured cap plus one,
    so one extra detection proves an over-cap) serves every other target that no earlier record
    answers. Every failure becomes a record whose status names it and whose count is absent;
    nothing here raises for a SAM outcome.
    """

    if not targets:
        return ()
    if len(targets) > _SAM_REQUEST_QUERY_MAX:
        raise ValueError("too many relative COUNT requirements for one SAM request")
    earlier = tuple(prior)
    records: dict[str, CountSourceRecord] = {}
    pending: list[tuple[str, str]] = []
    for target in targets:
        started = monotonic()
        found = [
            item
            for item in earlier
            if reusable(
                item,
                job_id=job_id,
                source_sha256=source_sha256,
                requirement_id=target[0],
                entity_text=target[1],
                provenance=expected_provenance,
                languages=languages,
                translator_sha256=basis.translator_sha256,
                verbatim_languages=basis.verbatim_languages,
            )
        ]
        # Two different earlier answers for one key are doubt, not a choice: ask again.
        if found and all(item.count == found[0].count for item in found):
            records[target[0]] = found[0].model_copy(
                update={"reused": True, "elapsed_seconds": max(0.0, monotonic() - started)}
            )
        else:
            pending.append(target)
    if pending:
        records.update(
            (record.requirement_id, record)
            for record in _segment(
                tuple(pending),
                job_id=job_id,
                request_digest=request_digest,
                source_image_id=source_image_id,
                source_sha256=source_sha256,
                source_bytes=source_bytes,
                width=width,
                height=height,
                expected_provenance=expected_provenance,
                executor=executor,
                max_plural_candidates=max_plural_candidates,
                timeout_seconds=timeout_seconds,
                deadline_monotonic=deadline_monotonic,
                languages=languages,
                verbatim_languages=basis.verbatim_languages,
                convert=convert,
                monotonic=monotonic,
            )
        )
    return tuple(records[target[0]] for target in targets)


def _segment(
    targets: tuple[tuple[str, str], ...],
    *,
    job_id: str,
    request_digest: str,
    source_image_id: str,
    source_sha256: str,
    source_bytes: bytes,
    width: int,
    height: int,
    expected_provenance: SamProvenance | None,
    executor: SamSupportExecutor | None,
    max_plural_candidates: int,
    timeout_seconds: float,
    deadline_monotonic: float | None,
    languages: frozenset[str],
    verbatim_languages: frozenset[str],
    convert: ConceptConverter,
    monotonic: Callable[[], float],
) -> tuple[CountSourceRecord, ...]:
    started = monotonic()
    # The English concept of each entity, by the conversion every SAM caller uses: a claim with
    # no accepted phrase is refused without a query (the source-language text never reaches SAM).
    keys = tuple(dict.fromkeys((entity, languages) for _, entity in targets))
    converted = convert(keys)
    concepts: dict[str, SamConceptRecord] = {}
    for key in keys:
        record = converted.get(key)
        if (
            record is None
            or record.job_id != job_id
            or record.entity_text != key[0]
            or record.languages != tuple(sorted(languages))
            or record.concept_source != concept_source(languages, verbatim_languages)
        ):
            raise ValueError("the concept conversion answered another claim")
        concepts[key[0]] = record
    sendable = tuple(
        target
        for target in targets
        if (concepts.get(target[1]) is not None and concepts[target[1]].phrase is not None)
    )
    refused = {
        target[0]: _record(
            job_id=job_id,
            source_sha256=source_sha256,
            target=target,
            status="concept_refused",
            elapsed=monotonic() - started,
            concept=concepts.get(target[1]),
        )
        for target in targets
        if target not in sendable
    }
    if not sendable:
        return tuple(refused[target[0]] for target in targets)
    asked = _count_concepts(
        sendable,
        concepts,
        job_id=job_id,
        request_digest=request_digest,
        source_image_id=source_image_id,
        source_sha256=source_sha256,
        source_bytes=source_bytes,
        width=width,
        height=height,
        expected_provenance=expected_provenance,
        executor=executor,
        max_plural_candidates=max_plural_candidates,
        timeout_seconds=timeout_seconds,
        deadline_monotonic=deadline_monotonic,
        monotonic=monotonic,
        started=started,
    )
    answered = {item.requirement_id: item for item in asked} | refused
    return tuple(answered[target[0]] for target in targets)


def _count_concepts(
    targets: tuple[tuple[str, str], ...],
    concepts: Mapping[str, SamConceptRecord],
    *,
    job_id: str,
    request_digest: str,
    source_image_id: str,
    source_sha256: str,
    source_bytes: bytes,
    width: int,
    height: int,
    expected_provenance: SamProvenance | None,
    executor: SamSupportExecutor | None,
    max_plural_candidates: int,
    timeout_seconds: float,
    deadline_monotonic: float | None,
    monotonic: Callable[[], float],
    started: float,
) -> tuple[CountSourceRecord, ...]:
    """One SAM request over the English phrase of each target (every target has a phrase)."""

    def every(
        status: CountSourceStatus, digest: str | None = None
    ) -> tuple[CountSourceRecord, ...]:
        elapsed = monotonic() - started
        return tuple(
            _record(
                job_id=job_id,
                source_sha256=source_sha256,
                target=target,
                status=status,
                elapsed=elapsed,
                response_sha256=digest,
                concept=concepts[target[1]],
            )
            for target in targets
        )

    remaining = float(timeout_seconds)
    if deadline_monotonic is not None:
        # After the conversion: a converted concept spends part of the job's time.
        remaining = min(remaining, deadline_monotonic - monotonic())
    if expected_provenance is None or executor is None or remaining <= 0:
        return every("sam_unavailable")
    if type(max_plural_candidates) is not int or max_plural_candidates < 1:
        raise ValueError("the SAM plural candidate cap is invalid")
    cap = min(max_plural_candidates + 1, _SAM_QUERY_CANDIDATE_MAX)

    def english_phrase(entity: str) -> str:
        phrase = concepts[entity].phrase
        if phrase is None:
            raise ValueError("a SAM query is built only from an accepted English concept")
        return phrase

    request = SamRequest(
        request_id=f"count-source-{request_digest[:24]}",
        image_id=source_image_id,
        image_sha256=source_sha256,
        image_width=width,
        image_height=height,
        queries=tuple(
            SamQuery(
                query_id=f"count-source-{index}",
                text=english_phrase(entity),
                selection="all",
                max_candidates=cap,
            )
            for index, (_, entity) in enumerate(targets)
        ),
        timeout_seconds=remaining,
    )
    try:
        response = executor.segment(
            SamWorkItem(request, source_bytes, deadline_monotonic),
            timeout_seconds=float(request.timeout_seconds),
        )
    except Exception:  # Any SAM failure is an unverifiable count, never a crash.
        return every("sam_failed")
    if (
        not isinstance(response, SamResponse)
        or response.request_id != request.request_id
        or response.image_id != request.image_id
        or tuple(item.query_id for item in response.results)
        != tuple(item.query_id for item in request.queries)
    ):
        return every("sam_failed")
    digest = response_sha256(response)
    if deadline_monotonic is not None and monotonic() > deadline_monotonic:
        return every("sam_failed")
    if response.provenance != expected_provenance:
        return every("provenance_mismatch", digest)
    elapsed = monotonic() - started
    records: list[CountSourceRecord] = []
    for target, result in zip(targets, response.results, strict=True):
        ids = [candidate.candidate_id for candidate in result.candidates]
        status: CountSourceStatus
        count: int | None = None
        if len(ids) != len(set(ids)):
            status = "review_required"
        elif result.status == "detected":
            if len(ids) > max_plural_candidates:
                status = "over_limit"
            else:
                status, count = "counted", len(ids)
        elif result.status == "not_detected":
            status, count = "not_detected", 0
        elif result.status == "review_required":
            status = "review_required"
        else:
            status = "resource_limited"
        records.append(
            _record(
                job_id=job_id,
                source_sha256=source_sha256,
                target=target,
                status=status,
                elapsed=elapsed,
                provenance=expected_provenance,
                response_sha256=digest,
                count=count,
                concept=concepts[target[1]],
            )
        )
    return tuple(records)


def relative_attested(
    method: str,
    text: str,
    observation: CountObservation | None,
    binding: CountBinding,
    reference: int | None,
) -> bool:
    """Whether a relative COUNT reading passes (F1 lift and F4, decision 304).

    Method A never passes. Method B needs a typed relative reading of the change the
    application reads from ``text`` (``attested_change``), whose SOURCE count equals the
    independent source counter's ``reference`` (at least one) and whose candidate count is
    M + k.
    """

    if (
        method not in CROSS_CHECK_COUNTERS
        or observation is None
        or binding.merged_change is not None
    ):
        return False
    # A binding that carries a checked reading is read from it; one without keeps the grammar.
    change = change_of(text, binding.entities, fields=binding.fields, reading=binding.reading)
    return (
        observation.form is CountBound.RELATIVE
        and change is not None
        and attested_change(
            text, observation, binding.entities, fields=binding.fields, reading=binding.reading
        )
        == change
        and cross_check_attests(reference, observation.source, observation.observed, change)
    )


def _bound_record(
    record: CountSourceRecord,
    *,
    job_id: str,
    source_sha256: str,
    requirement_id: str,
    binding: CountBinding,
    counter: SourceCounterIdentity | None,
    basis: ConceptBasis | None,
    tags: Iterable[str],
) -> bool:
    if counter is None:
        # SAM: an answered record of the pinned provenance, naming no other counter, whose query
        # text was the English concept of this entity (G2i, G2j).
        held = (
            record.counter is None
            and record.sam_provenance is not None
            and basis is not None
            and concept_held(
                record,
                basis.languages(tags),
                translator_sha256=basis.translator_sha256,
                verbatim_languages=basis.verbatim_languages,
            )
        )
    else:
        held = _same_counter(record, None, counter)
    return (
        held
        and record.status == "counted"
        and record.job_id == job_id
        and record.source_sha256 == source_sha256
        and record.requirement_id == requirement_id
        and len(binding.entities) == 1
        and binding.source
        and binding.removed is None
        and binding.region_id is None
        and folded(record.entity_text) == folded(binding.entities[0])
    )


def _bound_count(
    records: Iterable[CountSourceRecord],
    *,
    job_id: str,
    source_sha256: str,
    requirement_id: str,
    binding: CountBinding,
    counter: SourceCounterIdentity | None,
    basis: ConceptBasis | None,
    tags: Iterable[str],
) -> int | None:
    named = [item for item in records if item.requirement_id == requirement_id]
    # One record per requirement; a second one is doubt, never a choice.
    if len(named) != 1 or not _bound_record(
        named[0],
        job_id=job_id,
        source_sha256=source_sha256,
        requirement_id=requirement_id,
        binding=binding,
        counter=counter,
        basis=basis,
        tags=tags,
    ):
        return None
    return named[0].count


def method_admits(method: str, counter: SourceCounterIdentity | None) -> bool:
    """Whether ``counter`` is method B's configured counter: ``None`` for the SAM token,
    the vlm or claude identity of the same kind for the others; never for method A."""

    kind = CROSS_CHECK_COUNTERS.get(method)
    if kind is None:
        return False
    if kind == "sam":
        return counter is None
    return isinstance(counter, SourceCounterIdentity) and counter.kind == kind


def count_source_references(
    method: str,
    records: Iterable[CountSourceRecord],
    *,
    job_id: str,
    source_sha256: str,
    plan: AuditPlan,
    languages: Iterable[str],
    counter: SourceCounterIdentity | None = None,
    basis: ConceptBasis | None = None,
    readings: Mapping[str, CountReading] | None = None,
) -> dict[str, int]:
    """Per relative COUNT requirement id, the bound source count M the F1 lift may compare.

    Empty unless ``method_admits(method, counter)``. Each value is a ``counted`` record of
    this job and source, of exactly that counter, bound to the requirement's one entity
    (``_bound_record``). ``languages`` are the planner's tags the evidence carries; a SAM record
    must hold the English concept of exactly those under ``basis`` (none: no SAM record serves).
    ``readings`` are the carried checked counts: a relative target is one whose reading states a
    change.
    """

    if not method_admits(method, counter):
        return {}
    tags = tuple(languages)
    stored = tuple(records)
    bindings = count_bindings(plan, readings)
    references: dict[str, int] = {}
    for requirement_id, _ in plan_relative_targets(plan, readings):
        count = _bound_count(
            stored,
            job_id=job_id,
            source_sha256=source_sha256,
            requirement_id=requirement_id,
            binding=bindings[requirement_id],
            counter=counter,
            basis=basis,
            tags=tags,
        )
        if count is not None:
            references[requirement_id] = count
    return references


def _claim_languages(tags: Iterable[str]) -> frozenset[str]:
    """The language set of the planner's tags (``tag_languages``); no tag gives the empty set."""

    from image_correction.count_qualification import tag_languages

    return tag_languages(tags)


def request_count_source_references(
    method: str | None,
    support: SupportAssemblyRequest,
    counter: SourceCounterIdentity | None = None,
    basis: ConceptBasis | None = None,
) -> dict[str, int]:
    """``count_source_references`` of a route's authorized support request.

    The records come from the request's hash-bound evidence; the job and source digest
    they must name come from the request and its reviewed plan, never from the records,
    and the counter and the concept ``basis`` from the configuration. No method (no correction
    runtime) or no evidence gives none.
    """

    if method is None or support.evidence is None:
        return {}
    return count_source_references(
        method,
        support.evidence.count_sources,
        job_id=support.job_id,
        source_sha256=support.reviewed_plan.provenance.source_sha256,
        plan=support.reviewed_plan.plan,
        languages=support.evidence.count_languages,
        counter=counter,
        basis=basis,
        readings={item.requirement_id: item.reading() for item in support.evidence.count_readings},
    )


def stored_records(evidence: Any) -> tuple[CountSourceRecord, ...] | None:
    """The count records of a stored ``support_request.evidence`` dump, else ``None``.

    An absent field is no record; a malformed record refuses the whole set.
    """

    if not isinstance(evidence, dict):
        return None
    raw = evidence.get("count_sources", [])
    if not isinstance(raw, list):
        return None
    try:
        return tuple(
            validate_json_bounded(
                CountSourceRecord,
                json.dumps(item, allow_nan=False),
                max_depth=MAX_STORED_JSON_DEPTH,
            )
            for item in raw
        )
    except (ValidationError, TypeError, ValueError):
        return None


def stored_count_source(
    evidence: Any,
    requirement_id: str,
    binding: CountBinding,
    *,
    job_id: str,
    source_sha256: str,
    automatic_reviewer_id: str,
    method: str,
    counter: SourceCounterIdentity | None = None,
    basis: ConceptBasis | None = None,
) -> int | None:
    """F4: the source count M a stored automatic grant holds for a relative COUNT, else
    ``None``.

    The method must admit the configured counter (``method_admits``); the evidence must be
    the automatic reviewer's own (a person's evidence never carries a count record) and
    bound to ``source_sha256``; the record must be the requirement's only one and pass
    ``_bound_record`` for that counter (a SAM record under the concept ``basis``).
    """

    if not method_admits(method, counter):
        return None
    records = stored_records(evidence)
    if (
        records is None
        or evidence.get("reviewed_by") != automatic_reviewer_id
        or evidence.get("source_sha256") != source_sha256
    ):
        return None
    tags = evidence.get("count_languages", [])
    if not isinstance(tags, list) or not all(isinstance(tag, str) for tag in tags):
        return None
    return _bound_count(
        records,
        job_id=job_id,
        source_sha256=source_sha256,
        requirement_id=requirement_id,
        binding=binding,
        counter=counter,
        basis=basis,
        tags=tags,
    )


__all__ = [
    "CLAUDE_CROSS_CHECK",
    "COUNT_SOURCE_SCHEMA",
    "CROSS_CHECK_COUNTERS",
    "GEMINI_CROSS_CHECK",
    "OPENAI_CROSS_CHECK",
    "RELATIVE_COUNT_METHODS",
    "SAM_CROSS_CHECK",
    "SOURCE_COUNTER_KINDS",
    "UNVERIFIED",
    "VLM_CROSS_CHECK",
    "ConceptBasis",
    "ConceptConverter",
    "CountSourceRecord",
    "CountSourceStatus",
    "SourceCounterIdentity",
    "SourceCounterKind",
    "concept_held",
    "count_source_references",
    "folded",
    "method_admits",
    "plan_relative_targets",
    "relative_attested",
    "relative_count_method",
    "relative_targets",
    "request_count_source_references",
    "response_sha256",
    "reusable",
    "run_count_sources",
    "stored_count_source",
    "stored_records",
]
