"""Production readings of a count route other than the verifier (R-256; R3-COUNT-ROUTES).

The ``vlm`` route reads its COUNT rows inside the job's own verification. The ``claude``
route reads each COUNT row with its own labelled call in exactly the shape the qualification
measured (``count_qualification.trial_request``: one COUNT row, the stored requirement text,
the one bound ENTITY text, SOURCE and CANDIDATE images; a relative row also carries the
stored method-B source count), so production equals what the report qualified.

Fail closed: a reader returns readings or a closed refusal reason and never a status; the
caller attests each reading with the same F4 functions as every other route
(``attested_match``, ``relative_attested``) and the bound qualification
(``QualifiedCountRoute.admits``). A refusal is never a pass.
"""

from __future__ import annotations

import asyncio
import hashlib
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from typing import TYPE_CHECKING, Final, Protocol

from image_correction.call_limits import admits
from image_correction.count_qualification import CountKind, trial_request

if TYPE_CHECKING:
    from contextlib import AbstractContextManager

    from image_correction.claude_count_route import ClaudeCountReader
    from image_correction.correction_jobs import CorrectionJobStore
    from image_correction.editor_contracts import ImagePayload
    from image_correction.gemini_count_route import GeminiCountReader
    from image_correction.language_fields import CountReading as FieldCountReading
    from image_correction.sam_count_route import (
        ConceptClient,
        SamConceptRecord,
        SamCountExecutor,
        SamCountIdentity,
        SamImageCount,
    )
    from image_correction.verification_contracts import VerificationReport
    from image_correction.visual_verifier import VisualVerificationRequest

# Protocol-bound closed reasons a route reading adds to an unverified exit (R-256, CR5).
COUNT_ROUTE_CLAUDE_BUDGET_REFUSED: Final = "count_route_claude_budget_refused"
COUNT_ROUTE_GEMINI_BUDGET_REFUSED: Final = "count_route_gemini_budget_refused"
COUNT_ROUTE_OPENAI_BUDGET_REFUSED: Final = "count_route_openai_budget_refused"
COUNT_ROUTE_CLOUD_FORBIDDEN: Final = "count_route_cloud_forbidden"
COUNT_ROUTE_CALL_FAILED: Final = "count_route_call_failed"
COUNT_ROUTE_ROW_UNMEASURED: Final = "count_route_row_unmeasured"
COUNT_ROUTE_REASONS: Final = frozenset(
    {
        COUNT_ROUTE_CLAUDE_BUDGET_REFUSED,
        COUNT_ROUTE_GEMINI_BUDGET_REFUSED,
        COUNT_ROUTE_OPENAI_BUDGET_REFUSED,
        COUNT_ROUTE_CLOUD_FORBIDDEN,
        COUNT_ROUTE_CALL_FAILED,
        COUNT_ROUTE_ROW_UNMEASURED,
    }
)


@dataclass(frozen=True, slots=True)
class CountRouteRow:
    """One COUNT requirement a route reads: a total, or a relative row with its stored M."""

    requirement_id: str
    kind: CountKind
    text: str
    entity: str
    source_total: int | None = None
    # The planner's BCP 47 tags of the prompt the row was read from (digest-bound in the stored
    # authorization); never derived from ``text``. Empty names no language and admits nothing.
    languages: tuple[str, ...] = ()
    # The planner's checked count of the row (digest-bound with the languages); the request
    # carries it and no word of ``text`` is read. ``None`` makes the row's count unverifiable.
    reading: FieldCountReading | None = None

    def __post_init__(self) -> None:
        relative = self.kind == "relative"
        if (
            self.kind not in ("total", "relative")
            or not isinstance(self.requirement_id, str)
            or not self.requirement_id
            or not isinstance(self.text, str)
            or not self.text
            or not isinstance(self.entity, str)
            or not self.entity
            or relative != (type(self.source_total) is int and self.source_total >= 1)
            or (not relative and self.source_total is not None)
            or not isinstance(self.languages, tuple)
            or not all(isinstance(tag, str) for tag in self.languages)
        ):
            raise ValueError("count route row is invalid")


@dataclass(frozen=True, slots=True)
class CountRouteReading:
    """One route call: the row it read, the exact request sent and the report returned."""

    row: CountRouteRow
    request: VisualVerificationRequest
    report: VerificationReport


@dataclass(frozen=True, slots=True)
class SamRouteReading:
    """One row read by SAM (design 4, 4a): the SAM identity the reader held, the row's
    English concept, and the clean-or-not CANDIDATE (and, relative, SOURCE) count records.
    No record when the concept was refused (no SAM query is made then)."""

    row: CountRouteRow
    identity: SamCountIdentity
    concept: SamConceptRecord
    candidate: SamImageCount | None
    source: SamImageCount | None


@dataclass(frozen=True, slots=True)
class CountRouteReadings:
    """Every row read, or a closed refusal reason (then the readings never attest).

    An agreement holds each member's readings (a ``vlm`` member reads in the job's own
    verification, so it has none here).
    """

    readings: tuple[CountRouteReading | SamRouteReading, ...]
    refusal: str | None = None

    def __post_init__(self) -> None:
        if self.refusal is not None and self.refusal not in COUNT_ROUTE_REASONS:
            raise ValueError("count route refusal reason is invalid")


class CountRouteReader(Protocol):
    """A count route that reads COUNT rows with its own calls (not the job's verifier)."""

    @property
    def route_kind(self) -> str: ...

    async def read(
        self,
        *,
        job_id: str,
        service_id: str,
        rows: Sequence[CountRouteRow],
        source: ImagePayload,
        candidate: ImagePayload,
        planner_provider_id: str,
        planner_model_id: str,
        allow_cloud: bool,
        deadline_monotonic: float | None = None,
        original_prompt_sha256: str | None = None,
        is_active: Callable[[], bool] | None = None,
    ) -> CountRouteReadings: ...


def route_request_id(
    job_id: str, service_id: str, candidate_sha256: str, requirement_id: str
) -> str:
    """Content-free request id of one row's route call: unique per job, editor route,
    candidate and row, so another candidate of the same job (even with equal bytes from
    another route) never reuses a ledger call id."""

    digest = hashlib.sha256(
        "\x00".join((job_id, service_id, candidate_sha256, requirement_id)).encode("utf-8")
    ).hexdigest()
    return f"count-route.{digest[:40]}"


def route_row_request(
    row: CountRouteRow,
    *,
    job_id: str,
    service_id: str,
    source: ImagePayload,
    candidate: ImagePayload,
    planner_provider_id: str,
    planner_model_id: str,
    allow_cloud: bool,
) -> VisualVerificationRequest:
    """The qualified request shape of one row (``trial_request``).

    The planner ids are the job's own planner: they never enter the prompt, only the
    provenance relation, so the reading's trust follows ``independence_scope`` truthfully.
    """

    return trial_request(
        request_id=route_request_id(
            job_id, service_id, candidate.descriptor.sha256, row.requirement_id
        ),
        trial_kind=row.kind,
        claim=row.text,
        entity=row.entity,
        source_total=row.source_total if row.source_total is not None else 0,
        source=source,
        candidate=candidate,
        provider_id=planner_provider_id,
        model_id=planner_model_id,
        allow_cloud=allow_cloud,
        reading=row.reading,
    )


def stored_route_inputs(
    store: CorrectionJobStore, job_id: str, source_sha256: str
) -> tuple[ImagePayload, bool, str]:
    """The job's stored SOURCE image the verifier compared, its ``policy.allow_cloud`` and the
    sha256 of its stored ``original_prompt``.

    Exactly one REQUEST and one SOURCE_IMAGE artifact; the request must name
    ``source_sha256`` and the stored bytes must hash to it (``ImagePayload`` re-checks the
    digest and byte count). Anything else raises ``ValueError`` (no call is made). The prompt
    digest is the one the job was registered under (``api.py`` and ``audit_service.py`` compute
    it the same way); the verifier's own ``provenance.prompt_sha256`` is the hash of its call
    text, a different value that a pinned job manifest never holds.
    """

    from image_correction.contracts import CorrectionRequest, CorrectionRequestV06
    from image_correction.correction_jobs import CorrectionArtifactKind
    from image_correction.editor_contracts import (
        ImageDescriptor,
        ImageMediaType,
        ImagePayload,
        ImageRole,
    )
    from image_correction.json_depth import MAX_STORED_JSON_DEPTH, loads_bounded

    artifacts = store.artifacts_for_job(job_id)
    requests = [item for item in artifacts if item.kind is CorrectionArtifactKind.REQUEST]
    sources = [item for item in artifacts if item.kind is CorrectionArtifactKind.SOURCE_IMAGE]
    if len(requests) != 1 or len(sources) != 1 or sources[0].sha256 != source_sha256:
        raise ValueError("count route inputs are not uniquely stored")
    raw = loads_bounded(
        store.read_artifact(requests[0].artifact_id), max_depth=MAX_STORED_JSON_DEPTH
    )
    if not isinstance(raw, dict):
        raise ValueError("stored request is not an object")
    request = (
        CorrectionRequestV06.model_validate(raw)
        if raw.get("schema_version") == "0.6"
        else CorrectionRequest.model_validate(raw)
    )
    if request.source_sha256 != source_sha256:
        raise ValueError("stored request names another source")
    data = store.read_artifact(sources[0].artifact_id)
    source = ImagePayload(
        descriptor=ImageDescriptor(
            image_id=request.source_image_id,
            role=ImageRole.SOURCE,
            sha256=source_sha256,
            media_type=ImageMediaType(sources[0].media_type),
            size=request.source_size,
            byte_count=len(data),
        ),
        data=data,
    )
    original_prompt_sha256 = hashlib.sha256(request.original_prompt.encode("utf-8")).hexdigest()
    return source, request.policy.allow_cloud is True, original_prompt_sha256


def candidate_payload(candidate: ImagePayload) -> ImagePayload:
    """``candidate`` in the CANDIDATE role the qualified request shape names."""

    from image_correction.editor_contracts import ImagePayload, ImageRole

    return ImagePayload.model_validate(
        {
            "descriptor": candidate.descriptor.model_dump() | {"role": ImageRole.CANDIDATE},
            "data": candidate.data,
        }
    )


class ClaudeCountRouteReader:
    """The ``claude`` route: one labelled ``primary_count_route`` call per row, in order.

    No call is made when the job forbids the cloud or when the job's count attempts left
    (``max_calls_per_job``, each call reserving ``attempts_per_call``) cannot read every
    row: a partial reading can never attest, so it would only spend budget. A ledger refusal
    mid-job (any cap, the error stop, the USD guard or a reused call id) stops the reading
    with ``count_route_claude_budget_refused``; a failed call or a setup failure stops it
    with ``count_route_call_failed``.
    """

    def __init__(self, reader: ClaudeCountReader) -> None:
        self._reader = reader

    @property
    def route_kind(self) -> str:
        return "claude"

    async def read(
        self,
        *,
        job_id: str,
        service_id: str,
        rows: Sequence[CountRouteRow],
        source: ImagePayload,
        candidate: ImagePayload,
        planner_provider_id: str,
        planner_model_id: str,
        allow_cloud: bool,
        deadline_monotonic: float | None = None,
        original_prompt_sha256: str | None = None,
        is_active: Callable[[], bool] | None = None,
    ) -> CountRouteReadings:
        del original_prompt_sha256  # The Claude window is not keyed on the job's prompt.
        from image_correction.claude_call_ledger import ClaudeLedgerError
        from image_correction.claude_count_route import ClaudeCountBudgetRefusedError
        from image_correction.count_qualification import CountRouteStopError
        from image_correction.planner_attribution import record_edit_provider_failure
        from image_correction.visual_verifier import VisualVerifierError
        from image_correction.vlm_provider_ids import PROVIDER_CLAUDE

        items = tuple(rows)
        if not items:
            return CountRouteReadings((), COUNT_ROUTE_ROW_UNMEASURED)
        if allow_cloud is not True:
            record_edit_provider_failure(
                provider=PROVIDER_CLAUDE,
                role="count",
                phase="request_admission",
                reason=COUNT_ROUTE_CLOUD_FORBIDDEN,
                request_sent=False,
            )
            return CountRouteReadings((), COUNT_ROUTE_CLOUD_FORBIDDEN)
        try:
            spent = self._reader.calls_spent(job_id)
        except ClaudeLedgerError as error:
            record_edit_provider_failure(
                provider=PROVIDER_CLAUDE,
                role="count",
                phase="ledger_reservation",
                reason="claude_ledger_refused",
                error=error,
                request_sent=False,
            )
            return CountRouteReadings((), COUNT_ROUTE_CLAUDE_BUDGET_REFUSED)
        if not admits(
            spent + len(items) * self._reader.attempts_per_call, self._reader.max_calls_per_job
        ):
            record_edit_provider_failure(
                provider=PROVIDER_CLAUDE,
                role="count",
                phase="ledger_reservation",
                reason=COUNT_ROUTE_CLAUDE_BUDGET_REFUSED,
                request_sent=False,
            )
            return CountRouteReadings((), COUNT_ROUTE_CLAUDE_BUDGET_REFUSED)
        readings: list[CountRouteReading] = []
        for row in items:
            request = route_row_request(
                row,
                job_id=job_id,
                service_id=service_id,
                source=source,
                candidate=candidate,
                planner_provider_id=planner_provider_id,
                planner_model_id=planner_model_id,
                allow_cloud=True,
            )
            try:
                report = await self._reader.verify_for_job(
                    request, job_id=job_id, deadline_monotonic=deadline_monotonic
                )
            except ClaudeCountBudgetRefusedError:
                return CountRouteReadings(tuple(readings), COUNT_ROUTE_CLAUDE_BUDGET_REFUSED)
            except (CountRouteStopError, VisualVerifierError):
                return CountRouteReadings(tuple(readings), COUNT_ROUTE_CALL_FAILED)
            readings.append(CountRouteReading(row, request, report))
        return CountRouteReadings(tuple(readings))


class GeminiCountRouteReader:
    """The ``gemini`` route: one labelled ``count`` stage call per row, in order.

    The Claude route's twin on the Gemini ledger (decision 555 part 1A). No call is made when
    the job forbids the cloud or when the job's remaining count calls cannot read every row (a
    partial reading never attests, so it would only spend budget). A window refusal mid-job (any
    cap, the error stop, the USD guard, an unregistered job or digest) stops the reading with
    ``count_route_gemini_budget_refused``; a failed call or a setup failure stops it with
    ``count_route_call_failed``. The job's ORIGINAL prompt digest is required: the pinned job
    manifest is keyed on it, so a missing digest is a refusal, never a guess.
    """

    def __init__(self, reader: GeminiCountReader) -> None:
        self._reader = reader

    @property
    def route_kind(self) -> str:
        return "gemini"

    async def read(
        self,
        *,
        job_id: str,
        service_id: str,
        rows: Sequence[CountRouteRow],
        source: ImagePayload,
        candidate: ImagePayload,
        planner_provider_id: str,
        planner_model_id: str,
        allow_cloud: bool,
        deadline_monotonic: float | None = None,
        original_prompt_sha256: str | None = None,
        is_active: Callable[[], bool] | None = None,
    ) -> CountRouteReadings:
        from image_correction.gemini_count_route import (
            GeminiCountBudgetRefusedError,
            GeminiCountSetupRefusedError,
        )
        from image_correction.visual_verifier import VisualVerifierError

        items = tuple(rows)
        if not items:
            return CountRouteReadings((), COUNT_ROUTE_ROW_UNMEASURED)
        if allow_cloud is not True:
            return CountRouteReadings((), COUNT_ROUTE_CLOUD_FORBIDDEN)
        if type(original_prompt_sha256) is not str or not original_prompt_sha256:
            return CountRouteReadings((), COUNT_ROUTE_GEMINI_BUDGET_REFUSED)
        spent = await self._reader.calls_spent(job_id)
        if spent is None or not admits(
            spent + len(items) * self._reader.attempts_per_call, self._reader.max_calls_per_job
        ):
            return CountRouteReadings((), COUNT_ROUTE_GEMINI_BUDGET_REFUSED)
        readings: list[CountRouteReading] = []
        for row in items:
            request = route_row_request(
                row,
                job_id=job_id,
                service_id=service_id,
                source=source,
                candidate=candidate,
                planner_provider_id=planner_provider_id,
                planner_model_id=planner_model_id,
                allow_cloud=True,
            )
            try:
                report = await self._reader.verify_for_job(
                    request,
                    job_id=job_id,
                    original_prompt_sha256=original_prompt_sha256,
                    deadline_monotonic=deadline_monotonic,
                )
            except GeminiCountBudgetRefusedError:
                return CountRouteReadings(tuple(readings), COUNT_ROUTE_GEMINI_BUDGET_REFUSED)
            except (GeminiCountSetupRefusedError, VisualVerifierError):
                return CountRouteReadings(tuple(readings), COUNT_ROUTE_CALL_FAILED)
            readings.append(CountRouteReading(row, request, report))
        return CountRouteReadings(tuple(readings))


class SamCountRouteReader:
    """The ``sam`` route (design 4, 4a; 316(5)): SAM 3 counts of each row's English concept.

    Two phases, one heavy model at a time: first each distinct (ENTITY text, claim
    language set) gets its concept (verbatim for an exactly-English claim, otherwise one
    ``SAM_CONCEPT_EN_V01`` call in one owned VLM context, released on exit); then one
    contract-0.2 request counts every accepted concept on the CANDIDATE, and one more on the
    SOURCE when a relative row needs it. Every SAM answer is held to the qualified identity
    (``count_on_image``). A failed concept call or SAM call is ``count_route_call_failed``;
    a refused concept (the copy guard's included) or an unclean count is a measured reading
    that never attests. The concept client is the count block's local VLM or, by the profile's
    ``concept_provider_id`` (decision 555, 1B), a counted cloud translator bound to the job.
    """

    def __init__(
        self,
        *,
        identity: SamCountIdentity,
        translator_sha256: str,
        executor: SamCountExecutor | None,
        concept_client: Callable[[], AbstractContextManager[ConceptClient]] | None,
        timeout_seconds: float,
        concept_timeout_seconds: float,
        verbatim_languages: frozenset[str],
    ) -> None:
        self._identity = identity
        self._verbatim_languages = verbatim_languages
        self._translator = translator_sha256
        self._executor = executor
        self._concept_client = concept_client
        self._timeout = float(timeout_seconds)
        self._concept_timeout = float(concept_timeout_seconds)

    @property
    def route_kind(self) -> str:
        return "sam"

    async def read(
        self,
        *,
        job_id: str,
        service_id: str,
        rows: Sequence[CountRouteRow],
        source: ImagePayload,
        candidate: ImagePayload,
        planner_provider_id: str,
        planner_model_id: str,
        allow_cloud: bool,
        deadline_monotonic: float | None = None,
        original_prompt_sha256: str | None = None,
        is_active: Callable[[], bool] | None = None,
    ) -> CountRouteReadings:
        del planner_provider_id, planner_model_id  # No planner: SAM counts, a VLM translates.
        items = tuple(rows)
        if not items:
            return CountRouteReadings((), COUNT_ROUTE_ROW_UNMEASURED)
        # ``allow_cloud`` and the original-prompt digest reach only a cloud concept client (decision
        # 555, 1B); the local one ignores them.
        return await asyncio.to_thread(
            self._read,
            job_id,
            service_id,
            items,
            source,
            candidate,
            deadline_monotonic,
            allow_cloud,
            original_prompt_sha256,
        )

    def _read(
        self,
        job_id: str,
        service_id: str,
        rows: tuple[CountRouteRow, ...],
        source: ImagePayload,
        candidate: ImagePayload,
        deadline_monotonic: float | None,
        allow_cloud: bool = False,
        original_prompt_sha256: str | None = None,
    ) -> CountRouteReadings:
        from image_correction.count_qualification import SAM_FAILED_CALLS, tag_languages
        from image_correction.sam_count_route import concepts_for, count_on_image

        keys = {row: (row.entity, tag_languages(row.languages)) for row in rows}
        owner = (
            "count-route-concept."
            + hashlib.sha256(
                "\x00".join((job_id, service_id, candidate.descriptor.sha256)).encode("utf-8")
            ).hexdigest()[:40]
        )
        # The one conversion (``concepts_for``) method B's source counter uses as well (G2j).
        concepts = concepts_for(
            keys.values(),
            job_id=job_id,
            concept_client=self._concept_client,
            vlm_identity_sha256=self._translator,
            owner_run_id=owner,
            timeout_seconds=self._concept_timeout,
            verbatim_languages=self._verbatim_languages,
            allow_cloud=allow_cloud,
            original_prompt_sha256=original_prompt_sha256,
            deadline_monotonic=deadline_monotonic,
        )

        def counts(image: ImagePayload, role: str, phrases: list[str]) -> dict[str, SamImageCount]:
            if not phrases:
                return {}
            records = count_on_image(
                executor=self._executor,
                identity=self._identity,
                request_id=route_request_id(
                    job_id, service_id, candidate.descriptor.sha256, f"sam-{role}"
                ),
                image_id=f"count-route-{role}.{image.descriptor.sha256[:24]}",
                image_sha256=image.descriptor.sha256,
                image_bytes=image.data,
                width=image.descriptor.size.width,
                height=image.descriptor.size.height,
                phrases=phrases,
                timeout_seconds=self._timeout,
                deadline_monotonic=deadline_monotonic,
            )
            return {record.phrase: record for record in records}

        def phrases(relative_only: bool) -> list[str]:
            named = (
                concepts[keys[row]].phrase
                for row in rows
                if not relative_only or row.kind == "relative"
            )
            return list(dict.fromkeys(item for item in named if item is not None))

        on_candidate = counts(candidate, "candidate", phrases(False))
        on_source = counts(source, "source", phrases(True))
        readings: list[CountRouteReading | SamRouteReading] = []
        failed = any(item.refusal == "sam_concept_vlm_failed" for item in concepts.values())
        for row in rows:
            concept = concepts[keys[row]]
            phrase = concept.phrase
            found = None if phrase is None else on_candidate.get(phrase)
            counted = None if phrase is None or row.kind != "relative" else on_source.get(phrase)
            failed = failed or any(
                item is not None and item.status in SAM_FAILED_CALLS for item in (found, counted)
            )
            readings.append(SamRouteReading(row, self._identity, concept, found, counted))
        return CountRouteReadings(tuple(readings), COUNT_ROUTE_CALL_FAILED if failed else None)


class AgreementCountRouteReader:
    """The ``agreement`` route (design 5): each member reader reads every row, in turn.

    A ``vlm`` member has no reader here (it reads in the job's own verification). A member
    refusal stops the reading with that member's reason (a partial pair never attests).
    """

    def __init__(self, members: Sequence[CountRouteReader]) -> None:
        kinds = [item.route_kind for item in members]
        if not 1 <= len(kinds) <= 2 or len(set(kinds)) != len(kinds) or "vlm" in kinds:
            raise ValueError("agreement member readers are one or two distinct non-vlm readers")
        self._members = tuple(members)

    @property
    def route_kind(self) -> str:
        return "agreement"

    async def read(
        self,
        *,
        job_id: str,
        service_id: str,
        rows: Sequence[CountRouteRow],
        source: ImagePayload,
        candidate: ImagePayload,
        planner_provider_id: str,
        planner_model_id: str,
        allow_cloud: bool,
        deadline_monotonic: float | None = None,
        original_prompt_sha256: str | None = None,
        is_active: Callable[[], bool] | None = None,
    ) -> CountRouteReadings:
        readings: list[CountRouteReading | SamRouteReading] = []
        for member in self._members:
            result = await member.read(
                job_id=job_id,
                service_id=service_id,
                rows=rows,
                source=source,
                candidate=candidate,
                planner_provider_id=planner_provider_id,
                planner_model_id=planner_model_id,
                allow_cloud=allow_cloud,
                deadline_monotonic=deadline_monotonic,
                original_prompt_sha256=original_prompt_sha256,
            )
            readings.extend(result.readings)
            if result.refusal is not None:
                return CountRouteReadings(tuple(readings), result.refusal)
        return CountRouteReadings(tuple(readings))


__all__ = [
    "COUNT_ROUTE_CALL_FAILED",
    "COUNT_ROUTE_CLAUDE_BUDGET_REFUSED",
    "COUNT_ROUTE_CLOUD_FORBIDDEN",
    "COUNT_ROUTE_GEMINI_BUDGET_REFUSED",
    "COUNT_ROUTE_REASONS",
    "COUNT_ROUTE_ROW_UNMEASURED",
    "AgreementCountRouteReader",
    "ClaudeCountRouteReader",
    "CountRouteReader",
    "CountRouteReading",
    "CountRouteReadings",
    "CountRouteRow",
    "GeminiCountRouteReader",
    "SamCountRouteReader",
    "SamRouteReading",
    "candidate_payload",
    "route_request_id",
    "route_row_request",
    "stored_route_inputs",
]
