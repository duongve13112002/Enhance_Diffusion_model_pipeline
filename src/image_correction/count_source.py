"""The independent SAM count of a relative COUNT's source entity (decision 304, R-253).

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
import time
import unicodedata
from collections.abc import Callable, Iterable, Mapping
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
    application_change,
    attested_change,
    cross_check_attests,
)
from image_correction.count_removal import CountBinding, count_bindings
from image_correction.json_depth import MAX_STORED_JSON_DEPTH, validate_json_bounded
from image_correction.sam3_contracts import (
    SamProvenance,
    SamQuery,
    SamRequest,
    SamResponse,
    SamWorkItem,
)

if TYPE_CHECKING:
    from image_correction.config import CountVerificationSettings
    from image_correction.support_assembly import SamSupportExecutor, SupportAssemblyRequest

# The internal method tokens (``relative_count_method`` of ``count_verification``).
SAM_CROSS_CHECK: Final = "sam_cross_check"
UNVERIFIED: Final = "unverified"
RELATIVE_COUNT_METHODS: Final = (SAM_CROSS_CHECK, UNVERIFIED)


def relative_count_method(block: CountVerificationSettings | None) -> str:
    """The method token of the configured relative COUNT verification (decisions 304, 317(3)).

    ``sam_cross_check`` only for method B with the SAM source counter, the one source counter
    this build reads; every other configuration (method A, route ``none``, a VLM or Claude
    source counter) is ``unverified``, which never attests (fail closed). ``use: attest``
    with another source counter is refused at load.
    """

    if (
        block is None
        or block.route == "none"
        or block.relative_count.method != "cross_check"
        or block.relative_count.source_counter != "sam"
    ):
        return UNVERIFIED
    return SAM_CROSS_CHECK


COUNT_SOURCE_SCHEMA: Final = "count-source-v1"
# Protocol-bound: ``SamQuery.max_candidates`` accepts at most 128 per query.
_SAM_QUERY_CANDIDATE_MAX: Final = 128
# Protocol-bound: ``SamRequest.queries`` accepts at most 64 queries per request.
_SAM_REQUEST_QUERY_MAX: Final = 64
# Protocol-bound: ``SamQuery.text`` accepts at most 512 characters.
_SAM_TEXT_MAX: Final = 512
# Protocol-bound: ``SamRequest.timeout_seconds`` accepts at most 600 s.
_SAM_REQUEST_TIMEOUT_MAX: Final = 600.0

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
]
# Statuses that hold a SAM response (its digest and the configured provenance).
_ANSWERED: Final = frozenset(
    {"counted", "not_detected", "over_limit", "review_required", "resource_limited"}
)


class CountSourceRecord(BaseModel):
    """One SAM source count of one relative COUNT requirement (decision 304)."""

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

    @model_validator(mode="after")
    def validate_outcome(self) -> Self:
        if not self.entity_text.strip():
            raise ValueError("count source entity text must not be blank")
        if not math.isfinite(self.elapsed_seconds):
            raise ValueError("count source timing must be finite")
        # An answered count holds the configured provenance and its response digest; a
        # provenance mismatch names only the response it refused; a failure holds neither.
        responded = self.status in _ANSWERED or self.status == "provenance_mismatch"
        if (self.sam_provenance is not None) != (self.status in _ANSWERED) or (
            self.sam_response_sha256 is not None
        ) != responded:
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


def plan_relative_targets(plan: AuditPlan) -> tuple[tuple[str, str], ...]:
    """``relative_targets`` of the COUNT requirements of a validated plan."""

    kinds = {item.id: item.kind for item in plan.requirements}
    return tuple(
        target
        for target in relative_targets(count_bindings(plan))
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
) -> bool:
    """Whether an earlier record answers this exact count (decision 305.3).

    Every key part must be equal: the job, the source digest, the requirement id, the
    folded entity text and the full pinned SAM provenance (repository, revision, runtime,
    device, precision). Only an answered count is reused; a failure is asked again.
    """

    return (
        provenance is not None
        and record.status in {"counted", "not_detected"}
        and record.job_id == job_id
        and record.source_sha256 == source_sha256
        and record.requirement_id == requirement_id
        and folded(record.entity_text) == folded(entity_text)
        and record.sam_provenance == provenance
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
    prior: Iterable[CountSourceRecord] = (),
    monotonic: Callable[[], float] = time.monotonic,
) -> tuple[CountSourceRecord, ...]:
    """Count each target's entity once with SAM, or reuse an equal earlier record.

    One batched request (``selection: all``, the configured cap plus one, so one extra
    detection proves an over-cap) serves every target that no earlier record answers.
    Every failure becomes a record whose status names it and whose count is absent, so the
    form stays unverifiable; nothing here raises for a SAM outcome.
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
    monotonic: Callable[[], float],
) -> tuple[CountSourceRecord, ...]:
    started = monotonic()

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
            )
            for target in targets
        )

    remaining = float(timeout_seconds)
    if deadline_monotonic is not None:
        remaining = min(remaining, deadline_monotonic - started)
    if expected_provenance is None or executor is None or remaining <= 0:
        return every("sam_unavailable")
    if type(max_plural_candidates) is not int or max_plural_candidates < 1:
        raise ValueError("the SAM plural candidate cap is invalid")
    cap = min(max_plural_candidates + 1, _SAM_QUERY_CANDIDATE_MAX)
    request = SamRequest(
        request_id=f"count-source-{request_digest[:24]}",
        image_id=source_image_id,
        image_sha256=source_sha256,
        image_width=width,
        image_height=height,
        queries=tuple(
            SamQuery(
                query_id=f"count-source-{index}",
                text=entity,
                selection="all",
                max_candidates=cap,
            )
            for index, (_, entity) in enumerate(targets)
        ),
        timeout_seconds=min(remaining, _SAM_REQUEST_TIMEOUT_MAX),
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
    independent SAM ``reference`` (at least one) and whose candidate count is M + k.
    """

    if method != SAM_CROSS_CHECK or observation is None or binding.merged_change is not None:
        return False
    change = application_change(text, binding.entities)
    return (
        observation.form is CountBound.RELATIVE
        and change is not None
        and attested_change(text, observation, binding.entities) == change
        and cross_check_attests(reference, observation.source, observation.observed, change)
    )


def _bound_record(
    record: CountSourceRecord,
    *,
    job_id: str,
    source_sha256: str,
    requirement_id: str,
    binding: CountBinding,
) -> bool:
    return (
        record.status == "counted"
        and record.sam_provenance is not None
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
) -> int | None:
    named = [item for item in records if item.requirement_id == requirement_id]
    # One record per requirement; a second one is doubt, never a choice.
    if len(named) != 1 or not _bound_record(
        named[0],
        job_id=job_id,
        source_sha256=source_sha256,
        requirement_id=requirement_id,
        binding=binding,
    ):
        return None
    return named[0].count


def count_source_references(
    method: str,
    records: Iterable[CountSourceRecord],
    *,
    job_id: str,
    source_sha256: str,
    plan: AuditPlan,
) -> dict[str, int]:
    """Per relative COUNT requirement id, the bound SAM count M the F1 lift may compare.

    Empty unless the method is ``sam_cross_check``. Each value is a ``counted`` record of
    this job and source bound to the requirement's one entity (``_bound_record``).
    """

    if method != SAM_CROSS_CHECK:
        return {}
    stored = tuple(records)
    bindings = count_bindings(plan)
    references: dict[str, int] = {}
    for requirement_id, _ in plan_relative_targets(plan):
        count = _bound_count(
            stored,
            job_id=job_id,
            source_sha256=source_sha256,
            requirement_id=requirement_id,
            binding=bindings[requirement_id],
        )
        if count is not None:
            references[requirement_id] = count
    return references


def request_count_source_references(
    method: str | None, support: SupportAssemblyRequest
) -> dict[str, int]:
    """``count_source_references`` of a route's authorized support request.

    The records come from the request's hash-bound evidence; the job and source digest
    they must name come from the request and its reviewed plan, never from the records.
    No method (no correction runtime) or no evidence gives none.
    """

    if method is None or support.evidence is None:
        return {}
    return count_source_references(
        method,
        support.evidence.count_sources,
        job_id=support.job_id,
        source_sha256=support.reviewed_plan.provenance.source_sha256,
        plan=support.reviewed_plan.plan,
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
) -> int | None:
    """F4: the SAM count M a stored automatic grant holds for a relative COUNT, else ``None``.

    The evidence must be the automatic reviewer's own (a person's evidence never carries
    a count record) and bound to ``source_sha256``; the record must be the requirement's
    only one and pass ``_bound_record``.
    """

    records = stored_records(evidence)
    if (
        records is None
        or evidence.get("reviewed_by") != automatic_reviewer_id
        or evidence.get("source_sha256") != source_sha256
    ):
        return None
    return _bound_count(
        records,
        job_id=job_id,
        source_sha256=source_sha256,
        requirement_id=requirement_id,
        binding=binding,
    )


__all__ = [
    "COUNT_SOURCE_SCHEMA",
    "RELATIVE_COUNT_METHODS",
    "SAM_CROSS_CHECK",
    "UNVERIFIED",
    "CountSourceRecord",
    "CountSourceStatus",
    "count_source_references",
    "folded",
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
