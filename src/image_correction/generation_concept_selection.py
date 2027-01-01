"""R3-ROUTE-A-W2: the generation-side route-A stage (decisions 439, 440, 441, 442).

For each requested keyword, in rank order, the stage asks the knowledge service's
``concept-pool-v1`` route for the keyword's concept pool and asks the configured Claude arm model
to classify the keyword against every pooled concept (the measured guard prompt; the parser, not
the model, derives the pick from the profile's pick relations). A single ``same`` pick becomes the
keyword's ``concept_id`` on the auto-bundle request (v3). This is a **labelled experimental arm**:
its record says so and it is never Qwen evidence.

Every call is booked through ``ClaudeEscalationController.complete`` under the arm role
``concept_select_primary`` in the arm's window (decision 439), so the ledger's ``BEGIN IMMEDIATE``
admission enforces the window, the per-job cap and the USD guard atomically; the profile has no
SDK retries and no repair. Nothing here reaches an unwindowed role.

Fail-closed invariant (an allowlist): a keyword gets a pick only when the cloud is allowed for the
request, the job is registered in the arm's manifest, the pool of this job and keyword text is ok
and non-empty, the call was admitted by the ledger, the reply is strictly valid with the
profile's model identity verified, and exactly one candidate of that pool has a pick relation.
Every other path leaves the keyword with NO pick and a closed outcome code; route A never
produces a reference on its own and never raises into the pipeline.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import math
from collections.abc import Callable, Iterator, Mapping, Sequence
from contextlib import AsyncExitStack
from dataclasses import dataclass, field
from functools import partial
from types import MappingProxyType
from typing import TYPE_CHECKING, Any, Final, Literal, TypeVar

from image_correction.call_limits import admits, record_limit
from image_correction.claude_arm_manifest import ArmJobManifest
from image_correction.claude_call_ledger import ClaudeLedgerError
from image_correction.claude_capabilities import ClaudeSetupError
from image_correction.claude_escalation import ClaudeEscalationController
from image_correction.concept_pool_client import ConceptPoolClientError, KnowledgeConceptPoolClient
from image_correction.concept_pool_contracts import (
    CATALOGUE_ACTIVE,
    CATALOGUE_BUILDING,
    CATALOGUE_NOT_BUILT,
    CONCEPT_POOL_CONTRACT_VERSION,
    ConceptPoolRequest,
    ConceptPoolResponse,
    PoolContractVersion,
)
from image_correction.concept_selection_prompts import (
    BATCH_PARSER_VERSION,
    BATCH_PROMPT_ID,
    BATCH_SYSTEM,
    PARSER_VERSION,
    ParsedReply,
    SelectionPrompt,
    batch_entry_text,
    batch_roster,
    batch_schema,
    batch_user_text,
    parse_batch_reply,
    render_selection_payload,
    resolve_selection_prompt,
    selection_payload,
    wire_ids,
)
from image_correction.concept_selection_schema import (
    BATCH_PAYLOAD_TOO_LARGE,
    BINDING_REFUSED,
    BUDGET_EXHAUSTED,
    CLAUDE_ERROR,
    CLAUDE_REFUSAL,
    CLAUDE_TIMEOUT,
    CLOUD_NOT_ALLOWED,
    CONTEXT_NONE,
    CONTEXT_NOT_REQUESTED,
    CONTEXT_SENT,
    CONTEXT_UNAVAILABLE,
    CONTEXT_UNAVAILABLE_KEYWORD_ONLY,
    EVIDENCE_CLASS,
    JOB_CAP,
    JOB_NOT_REGISTERED,
    LEDGER_REFUSED,
    MAX_RECORD_TEXT,
    MISSING_SKIP,
    MODEL_UNVERIFIED,
    NO_REFERENCE_BOUND,
    NOT_ATTEMPTED,
    ORDER_SCORE,
    OUTCOMES,
    PARSED_BATCH_CALL,
    PICK_AMBIGUOUS,
    PICKED,
    PICKED_NONE,
    POOL_EMPTY,
    POOL_FAILED,
    POOL_TOO_LARGE,
    POOL_UNAVAILABLE,
    PROVIDER_CLAUDE,
    PROVIDER_ERROR,
    PROVIDER_TIMEOUT,
    REPLY_INVALID,
    REPLY_UNCLASSIFIED,
    RESUMED_JOB,
    SETUP_REFUSED,
    STAGE_ERROR,
    STAGE_OVERRUN,
    STAGE_TIMEOUT,
    USD_BUDGET_EXHAUSTED,
    WINDOW_EXHAUSTED,
    SelectionBatchPolicy,
    batch_call_id,
    evidence_class_of,
    record_version_of,
    route_of,
)
from image_correction.prompt_segments import PromptSegment
from image_correction.requirement_ledger import PlannerAttemptOutcome, PlannerEscalationFailureCode
from image_correction.requirement_planner import PlannerProviderError
from image_correction.route_a_context import (
    NO_SOURCE_TEXT,
    ContextFailure,
    KeywordContext,
    cut_context,
    segments_of,
)
from image_correction.route_a_evidence import RouteAPick
from image_correction.route_a_provider import (
    ClaudeSelectionProvider,
    SelectionProvider,
    SelectionRequest,
    SelectionSetupError,
)
from image_correction.route_a_reply_capture import CREDENTIAL_IN_REPLY, ReplyCapture
from image_correction.route_a_reply_failure import reply_failure_row
from image_correction.secrets import SecretLoadError
from image_correction.vlm_provider_ids import PROVIDER_OPENAI
from image_correction.vlm_providers import JobIdentity, StageBinding

if TYPE_CHECKING:
    from image_correction.config import GenerationConceptSelectionSettings
    from image_correction.csv_glossary import CompiledGlossary
    from image_correction.generation_references import GenerationKeyword, GenerationReferenceBundle

_Reply = TypeVar("_Reply")

# Protocol-bound detail of a keyword that took no call because the provider's session (a leased VLM
# server) could not be opened.
SESSION_FAILED: Final = "provider_session_failed"
# Protocol-bound: the one ``concept-pool-v1`` failure that a finished catalogue build repairs.
CATALOGUE_UNUSABLE: Final = "catalogue_unusable"
# Protocol-bound: how the burst of requests right after a finished build can fail for one keyword.
_AFTER_BUILD_BURST: Final = frozenset({"retrieval_busy", "retrieval_timeout"})
# Protocol-bound: the catalogue states under which a later request can get its pool; every other
# state is final.
CATALOGUE_PENDING: Final = frozenset({CATALOGUE_NOT_BUILT, CATALOGUE_BUILDING, CATALOGUE_ACTIVE})

_LEDGER_REFUSALS: Final = {
    PlannerEscalationFailureCode.BUDGET_EXHAUSTED: BUDGET_EXHAUSTED,
    PlannerEscalationFailureCode.USD_BUDGET_EXHAUSTED: USD_BUDGET_EXHAUSTED,
    PlannerEscalationFailureCode.ARM_WINDOW_EXHAUSTED: WINDOW_EXHAUSTED,
}


@dataclass(frozen=True, slots=True)
class PromptSources:
    """The prompt texts the keywords were extracted from, keyed by keyword source (``original``,
    ``caller_enhanced``), with the digest the keyword set recorded for each (``None``: none)."""

    texts: Mapping[str, str]
    sha256: Mapping[str, str | None]


@dataclass(frozen=True, slots=True)
class ConceptPick:
    """One keyword's pick, frozen with the exact pool it came from.

    ``asset_ids`` are the pooled concept's catalogue assets: a reference is bound to the pick only
    when its asset is one of them (``merged_vlm_references.RouteABinding``).
    """

    keyword_id: str
    requirement_id: str
    concept_id: str
    name: str
    pool_sha256: str
    asset_ids: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class ConceptSelection:
    """What the stage established for one job: the picks by requirement id (never restored)."""

    picks: Mapping[str, ConceptPick]
    outcomes: Mapping[str, str] = field(default_factory=dict)
    stage_failure: str | None = None

    def __post_init__(self) -> None:
        object.__setattr__(self, "picks", MappingProxyType(dict(self.picks)))
        object.__setattr__(self, "outcomes", MappingProxyType(dict(self.outcomes)))

    def outcome_for(self, requirement_id: str) -> str:
        if self.stage_failure is not None:
            return self.stage_failure
        outcome = self.outcomes.get(requirement_id, NOT_ATTEMPTED)
        if requirement_id in self.picks:
            return PICKED if outcome in {PICKED, NOT_ATTEMPTED} else BINDING_REFUSED
        return BINDING_REFUSED if outcome == PICKED else outcome

    def route_a_picks(self) -> tuple[RouteAPick, ...]:
        """The picks as the freeze request and the bundle binding take them (rank-independent)."""

        return tuple(
            RouteAPick(item.requirement_id, item.concept_id, item.pool_sha256, item.asset_ids)
            for _, item in sorted(self.picks.items())
        )


@dataclass(slots=True)
class KeywordSelectionRecord:
    keyword_id: str
    requirement_id: str
    query: str
    outcome: str = NOT_ATTEMPTED
    detail: str | None = None
    pool_sha256: str | None = None
    restoration: str | None = None
    candidates: list[dict[str, Any]] = field(default_factory=list)
    relations: dict[str, str] = field(default_factory=dict)
    reading: str | None = None
    pick: str | None = None
    reply_sha256: str | None = None
    calls: int = 0
    bound_records: list[str] = field(default_factory=list)
    reference_outcomes: dict[str, str] = field(default_factory=dict)
    # Sorted, unique asset ids of the references that entered the bundle for the keyword; empty
    # unless the pick was bound (R3-PREFLIGHT-WIRE proves they lie inside the pick).
    bound_assets: list[str] = field(default_factory=list)
    # Decision 446 (record version 2): the keyword's place in the spend order (1 = first; None
    # without a usable pool), its pool's top score, and which text its call carried.
    pool_rank: int | None = None
    rank_score: float | None = None
    context: dict[str, Any] = field(default_factory=lambda: {"status": CONTEXT_NOT_REQUESTED})
    # Why a ``reply_invalid`` row was invalid: a closed code and a bounded redacted excerpt.
    reply_failure: dict[str, Any] | None = None
    pool_contract: PoolContractVersion | None = None

    def as_record(self) -> dict[str, Any]:
        row: dict[str, Any] = {
            "keyword_id": self.keyword_id,
            "requirement_id": self.requirement_id,
            "query": self.query[:MAX_RECORD_TEXT],
            "outcome": self.outcome,
            "pool_sha256": self.pool_sha256,
            "restoration": self.restoration,
            "candidates": [dict(item) for item in self.candidates],
            "relations": dict(self.relations),
            "reading": None if self.reading is None else self.reading[:MAX_RECORD_TEXT],
            "pick": self.pick,
            "reply_sha256": self.reply_sha256,
            "calls": self.calls,
            "bound_records": list(self.bound_records),
            "reference_outcomes": dict(self.reference_outcomes),
            "bound_assets": sorted(set(self.bound_assets)),
            "pool_rank": self.pool_rank,
            "rank_score": self.rank_score,
            "context": dict(self.context),
        }
        if self.detail is not None:
            row["detail"] = self.detail
        if self.reply_failure is not None:
            row["reply_failure"] = dict(self.reply_failure)
        return row


@dataclass(slots=True)
class ConceptSelectionJobRecord:
    """The route-A evidence of one job; ``as_record`` is the ``job.json`` block.

    ``calls_dispatched`` counts calls handed to the ledger path that the ledger admitted or may
    have admitted; ``calls_ok`` the replies that parsed strictly; ``ledger_calls`` is the arm
    ledger's own count of the job's role reservations (``None`` when it could not be read).
    """

    label: str
    provider_id: str
    model_id: str
    # The window of a metered provider (``None``: an unmetered provider has no arm).
    arm_id: str | None
    window_decision: str | None
    arm_role: str | None
    prompt_id: str
    prompt_sha256: str
    pick_relations: tuple[str, ...]
    # ``None``: the profile's per-job cap is ``null`` (no cap; every call is still counted).
    max_calls_per_job: int | None
    order_policy: str
    context_mode: str
    context_max_characters: int
    missing_context: str
    pool_concurrency: int
    reply_excerpt_bytes: int
    # The VLM role a ``local`` provider served the calls through (``None`` on Claude).
    vlm_stage: str | None = None
    admission: JobIdentity | None = field(default=None, repr=False)
    deadline_monotonic: float | None = field(default=None, repr=False)
    cancelled: Callable[[], bool] | None = field(default=None, repr=False)
    calls_dispatched: int = 0
    calls_ok: int = 0
    ledger_calls: int | None = None
    refusal: str | None = None
    keywords: list[KeywordSelectionRecord] = field(default_factory=list)
    batch: SelectionBatchPolicy | None = None
    batch_calls: list[dict[str, Any]] = field(default_factory=list)
    pool_contract: PoolContractVersion = CONCEPT_POOL_CONTRACT_VERSION

    def keyword(self, requirement_id: str) -> KeywordSelectionRecord | None:
        for item in self.keywords:
            if item.requirement_id == requirement_id:
                return item
        return None

    def as_record(self) -> dict[str, Any]:
        local = self.vlm_stage is not None
        record: dict[str, Any] = {
            "label": self.label,
            "evidence_class": evidence_class_of(self.provider_id),
            "qwen_2b_evidence": False,
            "route": route_of(self.provider_id),
            "provider_id": self.provider_id,
            "model_id": self.model_id,
            "arm_id": self.arm_id,
            "window_decision": self.window_decision,
            "arm_role": self.arm_role,
            "prompt_id": self.prompt_id,
            "prompt_sha256": self.prompt_sha256,
            "parser_version": PARSER_VERSION,
            "pick_relations": list(self.pick_relations),
            "pool_contract": self.pool_contract,
            "max_calls_per_job": record_limit(self.max_calls_per_job),
            "calls_dispatched": self.calls_dispatched,
            "calls_ok": self.calls_ok,
            "ledger_calls": self.ledger_calls,
            "keywords": [item.as_record() for item in self.keywords],
            "record_version": record_version_of(self.provider_id),
            "order_policy": self.order_policy,
            "context_mode": self.context_mode,
            "context_max_characters": self.context_max_characters,
            "missing_context": self.missing_context,
            "pool_concurrency": self.pool_concurrency,
            "reply_excerpt_bytes": self.reply_excerpt_bytes,
        }
        if local:
            # Only a local record names its role; the Claude record keeps run 439's exact keys.
            record["vlm_stage"] = self.vlm_stage
        if self.refusal is not None:
            record["refusal"] = self.refusal
        if self.batch is not None:
            record.update(
                record_version=record_version_of(self.provider_id, batch=True),
                parser_version=BATCH_PARSER_VERSION,
                batch=self.batch.model_dump(),
                batch_calls=list(self.batch_calls),
            )
        return record


@dataclass(frozen=True, slots=True)
class _SelectionInput:
    keyword: GenerationKeyword
    row: KeywordSelectionRecord
    pool: ConceptPoolResponse
    payload: Mapping[str, Any]
    context_text: str | None


class ConceptSelectionStage:
    """The route-A stage of one deployment: pool client, provider and prompt.

    The provider (decision 450) is the profile's choice: pass ``provider`` directly, or the Claude
    ``controller`` and ``manifest`` of the metered arm (the pre-seam call, kept for run 439).
    """

    def __init__(
        self,
        *,
        settings: GenerationConceptSelectionSettings,
        pool_client: Callable[[], KnowledgeConceptPoolClient],
        provider: SelectionProvider | None = None,
        controller: ClaudeEscalationController | None = None,
        manifest: ArmJobManifest | None = None,
        glossary: CompiledGlossary | None = None,
        apply_to_concept_selection: bool = True,
        edit_catalogue: bool = False,
    ) -> None:
        if provider is None:
            if controller is None or manifest is None:
                raise ClaudeSetupError("the route-A stage needs a provider")
            provider = ClaudeSelectionProvider(
                settings=settings, controller=controller, manifest=manifest
            )
        elif controller is not None or manifest is not None:
            raise ClaudeSetupError("the route-A stage takes a provider or an arm, not both")
        if settings.provider_id != provider.provider_id or settings.model_id != provider.model_id:
            raise ClaudeSetupError("the route-A settings name another provider or model")
        self._prompt, self._pick_relations = resolve_selection_prompt(
            settings.prompt_id,
            settings.prompt_sha256,
            settings.pick_relations,
            batch=settings.batch is not None,
        )
        self._settings = settings
        self._provider = provider
        self._pool_client = pool_client
        self._glossary = glossary
        self._apply_to_concept_selection = apply_to_concept_selection
        self._stage = (
            StageBinding("edit_concept_select", "edit")
            if edit_catalogue
            else StageBinding("concept_select", "generate")
        )

    @property
    def prompt(self) -> SelectionPrompt:
        return self._prompt

    async def close(self) -> None:
        """Drain the provider's cancellation cleanup (a leased VLM server); a no-op for Claude."""

        closer = getattr(self._provider, "close", None)
        if closer is not None:
            await closer()

    def new_record(self) -> ConceptSelectionJobRecord:
        settings = self._settings
        arm = self._provider.arm
        return ConceptSelectionJobRecord(
            label=settings.label,
            provider_id=settings.provider_id,
            model_id=settings.model_id,
            arm_id=None if arm is None else arm.arm_id,
            window_decision=None if arm is None else arm.window_decision,
            arm_role=None if arm is None else arm.arm_role,
            vlm_stage=self._provider.vlm_stage,
            prompt_id=settings.prompt_id,
            prompt_sha256=settings.prompt_sha256,
            pick_relations=self._pick_relations,
            max_calls_per_job=settings.max_calls_per_job,
            order_policy=settings.order_policy,
            context_mode=settings.context_mode,
            context_max_characters=settings.context_max_characters,
            missing_context=settings.missing_context,
            pool_concurrency=settings.pool_concurrency,
            reply_excerpt_bytes=settings.reply_excerpt_bytes,
            batch=settings.batch,
        )

    async def select(
        self,
        *,
        job_id: str,
        allow_cloud: bool,
        original_prompt_sha256: str,
        keywords: Sequence[GenerationKeyword],
        record: ConceptSelectionJobRecord,
        sources: PromptSources | None = None,
        deadline_monotonic: float | None = None,
        cancelled: Callable[[], bool] | None = None,
    ) -> ConceptSelection:
        """The picks of one job's requested keywords; never raises, always leaves ``record``.

        Every keyword's pool is fetched first (retrieval only, no paid call, at most
        ``pool_concurrency`` at a time); the keywords with a usable pool are then ranked by the
        profile's ``order_policy`` and the cap is spent from the top. ``sources`` are the prompt
        texts the keywords came from, needed only by ``context_mode: keyword_sentence``.
        """

        picks: dict[str, ConceptPick] = {}
        refusal = self._provider.admission_refusal(
            allow_cloud=allow_cloud, original_prompt_sha256=original_prompt_sha256
        )
        if refusal is not None:
            # Before any pool request, ledger access or transport: nothing is reserved or sent.
            return self._refuse(record, keywords, refusal)
        record.admission = JobIdentity(self._stage, original_prompt_sha256)
        if self._stage.mode == "edit" and self._provider.provider_id in (
            PROVIDER_CLAUDE,
            PROVIDER_OPENAI,
        ):
            record.deadline_monotonic = deadline_monotonic
            if record.deadline_monotonic is None:
                record.deadline_monotonic = (
                    asyncio.get_running_loop().time() + self._settings.stage_seconds
                )
            record.cancelled = cancelled
        # A job that already holds route-A ledger rows is a resumed run (the crash re-planned it
        # from the request): the stage never spends the job's calls twice, so every keyword takes
        # the cosine path. This also keeps ``existing + dispatched <= max_calls_per_job``: with
        # any existing row nothing is dispatched. An unreadable ledger refuses just the same.
        existing = await self._reservations(job_id)
        if existing is None or existing > 0:
            selection = self._refuse(
                record, keywords, LEDGER_REFUSED if existing is None else RESUMED_JOB
            )
            record.ledger_calls = existing
            return selection
        try:
            rows = []
            for keyword in keywords:
                row = KeywordSelectionRecord(
                    keyword.keyword_id, keyword.requirement_id, keyword.query
                )
                record.keywords.append(row)
                rows.append((keyword, row))
            pools = await self._fetch_pools(job_id, rows)
            if self._settings.batch is not None:
                contracts = {row.pool_contract for _, row in rows if row.pool_contract is not None}
                if len(contracts) > 1:
                    record.refusal = POOL_FAILED
                    for _, row in rows:
                        row.outcome = POOL_FAILED
                    return ConceptSelection(
                        {}, {row.requirement_id: row.outcome for _, row in rows}
                    )
                if contracts:
                    record.pool_contract = contracts.pop()
            segments: dict[str, tuple[PromptSegment, ...] | ContextFailure] = {}
            order = self._spend_order(rows, pools)
            # One provider session holds the calls of the job together (a leased VLM server is
            # started once and released when they end; the Claude provider holds nothing). A job
            # with nothing to call opens none.
            async with AsyncExitStack() as stack:
                limits = self._settings.batch
                if limits is not None:
                    batches = self._batches(rows, order, sources, segments, limits)
                    await self._select_batches(job_id, batches, record, picks, limits, stack)
                    order = []
                opened = await self._open_session(stack, bool(order))
                for index, pool in order:
                    keyword, row = rows[index]
                    if not opened:
                        row.outcome, row.detail = SETUP_REFUSED, SESSION_FAILED
                        continue
                    try:
                        pick = await self._select_keyword(
                            job_id, keyword, row, record, pool, sources, segments
                        )
                    except Exception:
                        # A bug or an unforeseen failure of one keyword never reaches the
                        # pipeline.
                        row.outcome = STAGE_ERROR
                        pick = None
                    if pick is not None:
                        picks[keyword.requirement_id] = pick
        except BaseException:
            # An overrun, a job cancel or an unforeseen failure drops every pick (the pipeline
            # retrieves without any), so no row may still claim one.
            mark_stage_overrun(record)
            raise
        finally:
            record.ledger_calls = await self._reservations(job_id)
        return ConceptSelection(picks, {row.requirement_id: row.outcome for row in record.keywords})

    @staticmethod
    def _refuse(
        record: ConceptSelectionJobRecord, keywords: Sequence[GenerationKeyword], code: str
    ) -> ConceptSelection:
        record.refusal = code
        for keyword in keywords:
            record.keywords.append(
                KeywordSelectionRecord(
                    keyword.keyword_id, keyword.requirement_id, keyword.query, outcome=code
                )
            )
        return ConceptSelection({}, {item.requirement_id: code for item in keywords})

    async def _reservations(self, job_id: str) -> int | None:
        """The provider's count of the job's route-A calls: the ledger's reservations for the
        metered arm, the provider's own tally otherwise (``None``: unreadable)."""

        return await self._provider.reservations(job_id)

    async def _open_session(self, stack: AsyncExitStack, needed: bool) -> bool:
        """Open the provider session on ``stack``; ``False`` when it cannot be opened (the keywords
        then end ``setup_refused`` with no call; a cancel still propagates)."""

        if not needed:
            return True
        try:
            await stack.enter_async_context(
                self._provider.session(float(self._settings.stage_seconds))
            )
        except Exception:
            return False
        return True

    async def _fetch_pools(
        self, job_id: str, rows: Sequence[tuple[GenerationKeyword, KeywordSelectionRecord]]
    ) -> list[ConceptPoolResponse | None]:
        """Every keyword's pool, in keyword order; a row with no usable pool already says why.

        A usable pool's candidates, digest and top score are recorded on its row here, so a keyword
        the cap leaves out still shows the pool it was ranked by.
        """

        gate = asyncio.Semaphore(self._settings.pool_concurrency)
        # One budget for the job: all its keywords wait for the same catalogue build.
        catalogue_deadline = (
            asyncio.get_running_loop().time() + self._settings.catalogue_wait_seconds
        )

        async def fetch(keyword: GenerationKeyword, row: KeywordSelectionRecord) -> Any:
            async with gate:
                try:
                    return await self._pool(job_id, keyword, row, catalogue_deadline)
                except Exception:
                    row.outcome = STAGE_ERROR
                    return None

        pools = list(await asyncio.gather(*(fetch(keyword, row) for keyword, row in rows)))
        for (_, row), pool in zip(rows, pools, strict=True):
            if pool is None:
                continue
            row.pool_sha256 = pool.pool_sha256
            row.restoration = pool.restoration
            row.rank_score = max(item.score for item in pool.pool)
            row.candidates = [
                {
                    "wire_id": wire,
                    "concept_id": item.concept_id,
                    "name": item.name,
                    "score": item.score,
                    "asset_ids": [],
                }
                for wire, item in zip(wire_ids(len(pool.pool)), pool.pool, strict=True)
            ]
        return pools

    def _spend_order(
        self,
        rows: Sequence[tuple[GenerationKeyword, KeywordSelectionRecord]],
        pools: Sequence[ConceptPoolResponse | None],
    ) -> list[tuple[int, ConceptPoolResponse]]:
        """The keywords with a usable pool in the order the cap is spent, ranked 1..n on the rows.

        ``planner_order`` keeps the keyword order; ``score_desc`` sorts by the pool's top score,
        descending, with the keyword order breaking ties (so the order is total and stable).
        """

        usable = [(index, pool) for index, pool in enumerate(pools) if pool is not None]
        if self._settings.order_policy == ORDER_SCORE:
            usable.sort(key=lambda item: (-_top_score(rows[item[0]][1]), item[0]))
        for rank, (index, _) in enumerate(usable, start=1):
            rows[index][1].pool_rank = rank
        return usable

    def _context(
        self,
        keyword: GenerationKeyword,
        sources: PromptSources | None,
        segments: dict[str, tuple[PromptSegment, ...] | ContextFailure],
    ) -> tuple[KeywordContext, str] | ContextFailure:
        """The keyword's sentence cut from the prompt it came from, with the digest of that prompt
        (``context_mode`` keyword_sentence)."""

        texts = {} if sources is None else sources.texts
        digests = {} if sources is None else sources.sha256
        text, digest = texts.get(keyword.source), digests.get(keyword.source)
        if keyword.source not in segments:
            segments[keyword.source] = segments_of(text, digest)
        held = segments[keyword.source]
        if isinstance(held, ContextFailure):
            return held
        if text is None or digest is None:
            return ContextFailure(NO_SOURCE_TEXT)
        cut = cut_context(text, held, keyword.source_span, self._settings.context_max_characters)
        return cut if isinstance(cut, ContextFailure) else (cut, digest)

    async def _select_keyword(
        self,
        job_id: str,
        keyword: GenerationKeyword,
        row: KeywordSelectionRecord,
        record: ConceptSelectionJobRecord,
        pool: ConceptPoolResponse,
        sources: PromptSources | None,
        segments: dict[str, tuple[PromptSegment, ...] | ContextFailure],
    ) -> ConceptPick | None:
        settings = self._settings
        if not admits(record.calls_dispatched + 1, record.max_calls_per_job):
            row.outcome = JOB_CAP
            return None
        prepared = self._prepare(keyword, row, pool, sources, segments)
        if prepared is None:
            return None
        ids = wire_ids(len(pool.pool))
        user_text = render_selection_payload(prepared.payload)
        row.context["user_text_sha256"] = hashlib.sha256(user_text.encode("utf-8")).hexdigest()
        echo = [self._prompt.system, user_text]
        if prepared.context_text:
            echo.append(prepared.context_text)
        prompt = self._prompt
        max_reason = settings.max_reason_characters
        reply = await self._call(
            job_id,
            keyword.keyword_id,
            row,
            record,
            prompt.prompt_id,
            prompt.system,
            user_text,
            prompt.schema(ids, max_reason),
            echo,
            lambda content: prompt.parse_with_code(content, ids, max_reason, self._pick_relations),
        )
        if row.calls == 0:
            row.context.pop("user_text_sha256", None)
        return None if reply is None else self._apply(prepared, ids, reply)

    def _prepare(
        self,
        keyword: GenerationKeyword,
        row: KeywordSelectionRecord,
        pool: ConceptPoolResponse,
        sources: PromptSources | None,
        segments: dict[str, tuple[PromptSegment, ...] | ContextFailure],
    ) -> _SelectionInput | None:
        settings = self._settings
        sentence: KeywordContext | None = None
        context_text: str | None = None
        if settings.context_mode != CONTEXT_NONE:
            cut = self._context(keyword, sources, segments)
            if not isinstance(cut, ContextFailure):
                sentence, source_sha256 = cut
                context_text = sentence.text
                row.context = {
                    "status": CONTEXT_SENT,
                    "source": keyword.source,
                    "start": sentence.start,
                    "end": sentence.end,
                    "span_start": sentence.span_start,
                    "span_end": sentence.span_end,
                    "sha256": sentence.sha256,
                    "source_sha256": source_sha256,
                }
            elif settings.missing_context == MISSING_SKIP:
                # The profile makes the sentence a precondition: no call, no cap spent.
                row.outcome, row.detail = CONTEXT_UNAVAILABLE, cut.code
                row.context = {"status": CONTEXT_UNAVAILABLE, "reason": cut.code}
                return None
            else:
                row.context = {"status": CONTEXT_UNAVAILABLE_KEYWORD_ONLY, "reason": cut.code}
        glossary_hints: dict[str, str] | None = None
        if (
            self._glossary is not None
            and self._apply_to_concept_selection
            and self._prompt.supports_glossary
        ):
            collected: dict[str, str] = {}
            for hint in self._glossary.hints(keyword.query, restored_text=pool.restored_text):
                collected.setdefault(hint.matched, hint.target)
            if context_text:
                for hint in self._glossary.hints(context_text):
                    collected.setdefault(hint.matched, hint.target)
            glossary_hints = collected or None
        ids = wire_ids(len(pool.pool))
        payload = selection_payload(
            keyword.query,
            pool.restored_text,
            [
                (wire, item.name, item.description)
                for wire, item in zip(ids, pool.pool, strict=True)
            ],
            glossary_hints=glossary_hints,
            context_cut=sentence,
            source_span_text=keyword.source_span_text,
            mark_occurrence=self._prompt.marks_occurrence,
        )
        return _SelectionInput(keyword, row, pool, payload, context_text)

    @staticmethod
    def _apply(
        prepared: _SelectionInput, ids: Sequence[str], reply: ParsedReply
    ) -> ConceptPick | None:
        keyword, row, pool = prepared.keyword, prepared.row, prepared.pool
        wire_to_concept = dict(zip(ids, pool.pool, strict=True))
        row.reading = reply.reason
        row.relations = {
            wire_to_concept[wire].concept_id: rel for wire, rel in reply.relations.items()
        }
        if not reply.picks:
            row.outcome = PICKED_NONE
            return None
        if len(reply.picks) > 1:
            row.outcome = PICK_AMBIGUOUS
            return None
        chosen = wire_to_concept[reply.picks[0]]
        row.outcome = PICKED
        row.pick = chosen.concept_id
        for candidate in row.candidates:
            if candidate["concept_id"] == chosen.concept_id:
                candidate["asset_ids"] = sorted(set(chosen.asset_ids))
        return ConceptPick(
            keyword_id=keyword.keyword_id,
            requirement_id=keyword.requirement_id,
            concept_id=chosen.concept_id,
            name=chosen.name,
            pool_sha256=pool.pool_sha256 or "",
            asset_ids=tuple(chosen.asset_ids),
        )

    def _batches(
        self,
        rows: Sequence[tuple[GenerationKeyword, KeywordSelectionRecord]],
        order: Sequence[tuple[int, ConceptPoolResponse]],
        sources: PromptSources | None,
        segments: dict[str, tuple[PromptSegment, ...] | ContextFailure],
        limits: SelectionBatchPolicy,
    ) -> Iterator[tuple[list[_SelectionInput], str]]:
        pending: list[_SelectionInput] = []
        rendered: list[str] = []
        candidate_count = 0
        wrapper_characters = len(batch_user_text(()))
        characters = wrapper_characters
        for index, pool in order:
            keyword, row = rows[index]
            prepared = self._prepare(keyword, row, pool, sources, segments)
            if prepared is None:
                continue
            size = len(pool.pool)
            if size > limits.max_candidates_per_call:
                row.outcome, row.detail = POOL_TOO_LARGE, "batch_candidate_limit"
                continue
            first = batch_entry_text(prepared.payload, 1)
            if wrapper_characters + len(first) > limits.max_payload_characters:
                row.outcome = BATCH_PAYLOAD_TOO_LARGE
                continue
            entry = batch_entry_text(prepared.payload, len(pending) + 1) if pending else first
            # The comma separating adjacent entries is part of the measured JSON payload.
            added = len(entry) + bool(pending)
            if pending and (
                len(pending) >= limits.max_keywords_per_call
                or candidate_count + size > limits.max_candidates_per_call
                or characters + added > limits.max_payload_characters
            ):
                yield pending, batch_user_text(rendered)
                pending, rendered, candidate_count = [], [], 0
                characters, entry, added = wrapper_characters, first, len(first)
            pending.append(prepared)
            rendered.append(entry)
            candidate_count += size
            characters += added
        if pending:
            yield pending, batch_user_text(rendered)

    async def _select_batches(
        self,
        job_id: str,
        batches: Iterator[tuple[list[_SelectionInput], str]],
        record: ConceptSelectionJobRecord,
        picks: dict[str, ConceptPick],
        limits: SelectionBatchPolicy,
        stack: AsyncExitStack,
    ) -> None:
        opened = None
        for entries, payload in batches:
            if not admits(record.calls_dispatched + 1, record.max_calls_per_job):
                for entry in entries:
                    entry.row.outcome = JOB_CAP
                continue
            if opened is None:
                opened = await self._open_session(stack, True)
            if not opened:
                for entry in entries:
                    entry.row.outcome, entry.row.detail = SETUP_REFUSED, SESSION_FAILED
                continue
            await self._select_batch(job_id, entries, payload, record, picks, limits)

    async def _select_batch(
        self,
        job_id: str,
        entries: Sequence[_SelectionInput],
        payload: str,
        record: ConceptSelectionJobRecord,
        picks: dict[str, ConceptPick],
        limits: SelectionBatchPolicy,
    ) -> None:
        roster = batch_roster([len(entry.pool.pool) for entry in entries])
        max_reason = self._settings.max_reason_characters
        replies = await self._dispatch_batch_call(
            job_id,
            record,
            entries,
            "batch",
            payload,
            batch_schema(roster, max_reason),
            lambda text: parse_batch_reply(text, roster, max_reason, self._pick_relations),
        )
        if replies is not None:
            for entry, (key, ids) in zip(entries, roster.items(), strict=True):
                if (pick := self._apply(entry, ids, replies[key])) is not None:
                    picks[pick.requirement_id] = pick
            return
        failure = entries[0].row.reply_failure
        if (
            limits.on_invalid_reply != "split_to_single"
            or failure is None
            or failure["code"] in (CREDENTIAL_IN_REPLY, "model_mismatch")
        ):
            return
        for entry in entries:
            if not admits(record.calls_dispatched + 1, record.max_calls_per_job):
                entry.row.detail = JOB_CAP
                continue
            ids = wire_ids(len(entry.pool.pool))
            reply = await self._dispatch_batch_call(
                job_id,
                record,
                [entry],
                "single",
                render_selection_payload(entry.payload),
                self._prompt.schema(ids, max_reason),
                partial(
                    self._prompt.parse_with_code,
                    ids=ids,
                    max_reason_characters=max_reason,
                    pick_relations=self._pick_relations,
                ),
            )
            if reply is not None and (pick := self._apply(entry, ids, reply)) is not None:
                picks[pick.requirement_id] = pick

    async def _dispatch_batch_call(
        self,
        job_id: str,
        record: ConceptSelectionJobRecord,
        entries: Sequence[_SelectionInput],
        form: Literal["batch", "single"],
        payload: str,
        schema: Mapping[str, Any],
        parse: Callable[[str], tuple[_Reply | None, str | None]],
    ) -> _Reply | None:
        rows = [entry.row for entry in entries]
        user_sha = hashlib.sha256(payload.encode("utf-8")).hexdigest()
        receipt_id = batch_call_id(
            form,
            user_sha,
            len(payload),
            [
                (row.keyword_id, row.pool_sha256, [item["concept_id"] for item in row.candidates])
                for row in rows
            ],
        )
        call = KeywordSelectionRecord(rows[0].keyword_id, rows[0].requirement_id, rows[0].query)
        prompt_id, system = (
            (BATCH_PROMPT_ID, BATCH_SYSTEM)
            if form == "batch"
            else (self._prompt.prompt_id, self._prompt.system)
        )
        echo = [system, payload, *(entry.context_text for entry in entries if entry.context_text)]
        clock = asyncio.get_running_loop().time
        started = clock()
        reply: _Reply | None = None
        try:
            reply = await self._call(
                job_id,
                f"selection-batch:{receipt_id}",
                call,
                record,
                prompt_id,
                system,
                payload,
                schema,
                echo,
                parse,
            )
        except Exception:
            call.outcome = STAGE_ERROR
        finally:
            if call.calls:
                record.batch_calls.append(
                    {
                        "batch_id": receipt_id,
                        "form": form,
                        "keyword_ids": [row.keyword_id for row in rows],
                        "user_text_sha256": user_sha,
                        "payload_characters": len(payload),
                        "reply_sha256": call.reply_sha256,
                        "outcome": PARSED_BATCH_CALL if reply is not None else call.outcome,
                        "elapsed_seconds": clock() - started,
                    }
                )
            for row in rows:
                if call.calls:
                    row.calls += 1
                    row.context["user_text_sha256"] = user_sha
                    row.reply_sha256 = call.reply_sha256
                    row.reply_failure = call.reply_failure
                    row.outcome = call.outcome
                elif form == "single":
                    row.detail = call.outcome
                else:
                    row.outcome = call.outcome
        return reply

    async def _ask_pool(
        self,
        request: ConceptPoolRequest,
        catalogue_deadline: float,
        initial_client: KnowledgeConceptPoolClient | None = None,
    ) -> ConceptPoolResponse:
        """The pool answer of one keyword, asked again while the catalogue is on its way.

        A service that names a pending catalogue state is asked again until ``catalogue_deadline``;
        no request starts after it, and the one that is running keeps its own
        ``pool_timeout_seconds``. A state that cannot become usable ends the keyword at once.

        ``catalogue_unusable`` without a state comes from an earlier service, or from a store that
        could not be read: unless this keyword is already waiting for a build, all its requests
        then share one ``pool_timeout_seconds``. When that ends, the last answer stands: a request
        the deadline cuts off never replaces it with a timeout of its own.

        A keyword that waited is also asked again, inside the same budget, after ``retrieval_busy``
        or a ``retrieval_timeout`` without a state: every waiting request comes back when the build
        ends, and that burst must not cost it its pool.
        """

        interval = self._settings.pool_retry_interval_seconds
        loop = asyncio.get_running_loop()
        deadline = loop.time() + self._settings.pool_timeout_seconds
        waiting = False
        client = self._pool_client() if initial_client is None else initial_client
        response = await client.pool(request)
        while True:
            if response.catalogue_state in CATALOGUE_PENDING:
                waiting = True
            elif response.catalogue_state is not None or not (
                response.failure == CATALOGUE_UNUSABLE
                or (waiting and response.failure in _AFTER_BUILD_BURST)
            ):
                return response
            if loop.time() + interval >= (catalogue_deadline if waiting else deadline):
                return response
            await asyncio.sleep(interval)
            if waiting:
                response = await self._pool_client().pool(request)
                continue
            try:
                async with asyncio.timeout_at(deadline):
                    response = await self._pool_client().pool(request)
            except TimeoutError:
                return response

    async def _pool(
        self,
        job_id: str,
        keyword: GenerationKeyword,
        row: KeywordSelectionRecord,
        catalogue_deadline: float,
    ) -> ConceptPoolResponse | None:
        try:
            client = self._pool_client() if self._settings.batch is not None else None
            request = (
                ConceptPoolRequest(
                    contract_version=CONCEPT_POOL_CONTRACT_VERSION,
                    job_id=job_id,
                    text=keyword.query,
                )
                if client is None
                else client.make_request(job_id=job_id, text=keyword.query)
            )
            row.pool_contract = request.contract_version
            response = await self._ask_pool(request, catalogue_deadline, client)
        except ConceptPoolClientError as error:
            row.outcome, row.detail = POOL_UNAVAILABLE, error.code
            return None
        except Exception:
            # Validation of the request, the client factory (a missing key) or a bug: closed.
            row.outcome, row.detail = POOL_UNAVAILABLE, "pool_client_failed"
            return None
        if response.status != "ok":
            row.outcome, row.detail = POOL_FAILED, response.failure
            return None
        if not response.pool:
            row.outcome = POOL_EMPTY
            row.pool_sha256 = response.pool_sha256
            return None
        if len(response.pool) > self._settings.max_pool_candidates:
            row.outcome = POOL_TOO_LARGE
            row.pool_sha256 = response.pool_sha256
            return None
        return response

    async def _call(
        self,
        job_id: str,
        call_key: str,
        row: KeywordSelectionRecord,
        record: ConceptSelectionJobRecord,
        prompt_id: str,
        system: str,
        user_text: str,
        schema: Mapping[str, Any],
        echo: Sequence[str],
        parse: Callable[[str], tuple[_Reply | None, str | None]],
    ) -> _Reply | None:
        settings = self._settings
        # The parser code of the dispatcher's own parse (the client only sees a ValueError).
        rejected: list[str | None] = []

        def validated(payload: Mapping[str, Any]) -> _Reply:
            parsed, code = parse(json.dumps(payload, ensure_ascii=False))
            if parsed is None:
                rejected.append(code)
                raise ValueError("the reply is not a valid selection")
            return parsed

        def note_failure(code: str | None, text: str | None) -> None:
            # Only the reply the capture wrapper read and found free of the configured key is
            # stored: a reply that held the key (the client's own check misses escaped forms), or
            # one the wrapper never saw, leaves no text.
            if seen.code == CREDENTIAL_IN_REPLY:
                code, text = CREDENTIAL_IN_REPLY, None
            elif text != seen.text:
                text = None
            if text is not None and code in (None, "not_json"):
                # The client's "not a single JSON object" and a validator refusal are coarse: the
                # strict parser, run on the same text, names the first defect.
                code = parse(text)[1] or code
            row.reply_failure = reply_failure_row(
                code or REPLY_UNCLASSIFIED, text, settings.reply_excerpt_bytes, echo
            )

        # Only the Claude arm keeps run 439's ``claude_*`` failure codes; every other provider
        # (local or Gemini) reports the neutral ``provider_*`` ones.
        claude = self._provider.provider_id == PROVIDER_CLAUDE
        row.calls += 1
        record.calls_dispatched += 1
        sent = True
        seen = ReplyCapture()
        try:
            cancelled = record.cancelled
            request = SelectionRequest(
                call_id=await self._provider.call_id(job_id, call_key),
                prompt_revision=prompt_id,
                system_text=system,
                user_text=user_text,
                schema=schema,
                identity=record.admission,
                call_timeout_seconds=(
                    None if record.deadline_monotonic is None else settings.call_timeout_seconds
                ),
                job_is_current=None if cancelled is None else lambda: not cancelled(),
            )
            now = asyncio.get_running_loop().time()
            deadline = now + settings.call_timeout_seconds
            # A rounded-up deadline can give the receiver more than the configured interval.
            if deadline - now > settings.call_timeout_seconds:
                deadline = math.nextafter(deadline, now)
            if record.deadline_monotonic is not None:
                deadline = record.deadline_monotonic
            completion = await self._provider.complete(
                request,
                validated,
                job_id=job_id,
                deadline=deadline,
                role_cap=settings.max_calls_per_job,
                seen=seen,
            )
        except PlannerProviderError as error:
            row.outcome, sent = _classify(error, claude=claude)
            row.reply_sha256 = error.response_sha256
            if row.outcome == REPLY_INVALID:
                note_failure(_provider_code(error, seen, rejected), seen.text)
        except (ClaudeSetupError, SecretLoadError, SelectionSetupError):
            row.outcome, sent = SETUP_REFUSED, False
        except ClaudeLedgerError:
            # A ledger failure may follow a reservation, so it counts as a call (never undercounts).
            row.outcome = LEDGER_REFUSED
        except TimeoutError:
            row.outcome = CLAUDE_TIMEOUT if claude else PROVIDER_TIMEOUT
        except asyncio.CancelledError:
            # The call was dispatched and may be reserved: it stays counted, and the cut-off says
            # so instead of leaving the keyword at ``not_attempted``.
            row.outcome = STAGE_TIMEOUT
            raise
        else:
            if record.deadline_monotonic is not None and (
                asyncio.get_running_loop().time() >= record.deadline_monotonic
                or (record.cancelled is not None and record.cancelled())
            ):
                row.outcome = STAGE_TIMEOUT
                return None
            row.reply_sha256 = completion.sha256
            if not completion.identity_verified:
                row.outcome = MODEL_UNVERIFIED
                return None
            # The content, not the dispatcher's parse, is the truth: parse it again, strictly.
            parsed, code = parse(completion.content)
            if parsed is None:
                row.outcome = REPLY_INVALID
                note_failure(code, completion.content)
                return None
            record.calls_ok += 1
            return parsed
        if not sent:
            row.calls -= 1
            record.calls_dispatched -= 1
        return None


def _top_score(row: KeywordSelectionRecord) -> float:
    """The pool's top retrieval score a row was ranked by (a row with a pool always has one)."""

    return float("-inf") if row.rank_score is None else row.rank_score


def _provider_code(
    error: PlannerProviderError, seen: ReplyCapture, rejected: Sequence[str | None]
) -> str | None:
    """The real cause of a failed reply: the capture wrapper's code, else the dispatcher's parser
    code, else the truncation the error carries; ``None`` when nothing names it."""

    if seen.code is not None:
        return seen.code
    if rejected and rejected[-1] is not None:
        return rejected[-1]
    if error.escalation_failure_code is PlannerEscalationFailureCode.OUTPUT_TRUNCATED:
        return "truncated"
    return None


def _classify(error: PlannerProviderError, *, claude: bool) -> tuple[str, bool]:
    """The closed outcome of a failed call and whether the provider admitted (sent) it.

    The Claude arm keeps its ``claude_*`` codes (run 439's vocabulary); any other provider (local
    or Gemini) reports the neutral ``provider_*`` ones, so a failure is never named after another
    family.
    """

    refused = (
        None
        if error.escalation_failure_code is None
        else _LEDGER_REFUSALS.get(error.escalation_failure_code)
    )
    if refused is not None:
        # The ledger refused before reserving: no call was made.
        return refused, False
    outcome = error.outcome
    if outcome is PlannerAttemptOutcome.SAFETY_BLOCKED:
        return (CLAUDE_REFUSAL if claude else PROVIDER_ERROR), True
    if outcome is PlannerAttemptOutcome.DEADLINE_EXCEEDED:
        return (CLAUDE_TIMEOUT if claude else PROVIDER_TIMEOUT), True
    if outcome is PlannerAttemptOutcome.RESPONSE_FAILURE:
        return REPLY_INVALID, True
    return (CLAUDE_ERROR if claude else PROVIDER_ERROR), True


def mark_unbound(record: ConceptSelectionJobRecord, detail: str) -> None:
    """A pick that could not travel (no merged call): refused, with no asset recorded."""

    for row in record.keywords:
        if row.outcome == PICKED:
            row.outcome, row.detail = BINDING_REFUSED, detail
            _clear_assets(row)


def mark_stage_overrun(record: ConceptSelectionJobRecord) -> None:
    """A stage cut off after some picks: those picks never travelled, so no row claims one."""

    for row in record.keywords:
        if row.outcome == PICKED:
            row.outcome, row.detail = STAGE_OVERRUN, None
            _clear_assets(row)


def record_binding(
    record: ConceptSelectionJobRecord, bundle: GenerationReferenceBundle, refusal: str | None
) -> None:
    """Write what became of the picks after the freeze and the merged binding into ``record``.

    ``refusal`` is the knowledge service's binding refusal (the job was frozen again without the
    picks): every picked keyword becomes ``binding_refused``. Otherwise each route-A row of the
    bundle lists its bound records and their allocation outcomes, and a pick that governs no sent
    reference says so. Evidence only: nothing here decides a reference.
    """

    picked = [row for row in record.keywords if row.outcome == PICKED]
    if refusal is not None:
        for row in picked:
            row.outcome, row.detail = BINDING_REFUSED, refusal
            _clear_assets(row)
        return
    # One stored picture can serve several keywords, each with its own outcome.
    outcomes = {(item.keyword_id, item.record_id): item.outcome for item in bundle.allocations}
    governed: set[str] = set()
    for route_row in bundle.route_a:
        keyword = record.keyword(route_row.requirement_id)
        if keyword is None:
            continue
        governed.add(route_row.requirement_id)
        keyword.bound_records = list(route_row.bound)
        keyword.reference_outcomes = {
            record_id: outcomes.get((route_row.keyword_id, record_id), "unknown")
            for record_id in route_row.bound
        }
    for row in picked:
        row.bound_assets = sorted(
            {
                item.reference_asset_id
                for item in bundle.references
                if row.keyword_id in item.keyword_ids
            }
        )
        if row.requirement_id not in governed:
            # The freeze's own failure code (a text-only bundle) is the cause worth keeping.
            cause = bundle.retrieval_failure
            row.detail = NO_REFERENCE_BOUND if cause is None else f"{NO_REFERENCE_BOUND}:{cause}"


def _clear_assets(row: KeywordSelectionRecord) -> None:
    """A keyword that is not (or no longer) picked records no asset: the cosine path owns it."""

    row.bound_assets = []
    for candidate in row.candidates:
        candidate["asset_ids"] = []


__all__ = [
    "BINDING_REFUSED",
    "BUDGET_EXHAUSTED",
    "CLAUDE_ERROR",
    "CLAUDE_REFUSAL",
    "CLAUDE_TIMEOUT",
    "CLOUD_NOT_ALLOWED",
    "EVIDENCE_CLASS",
    "JOB_CAP",
    "JOB_NOT_REGISTERED",
    "LEDGER_REFUSED",
    "MODEL_UNVERIFIED",
    "NOT_ATTEMPTED",
    "NO_REFERENCE_BOUND",
    "OUTCOMES",
    "PICKED",
    "PICKED_NONE",
    "PICK_AMBIGUOUS",
    "POOL_EMPTY",
    "POOL_FAILED",
    "POOL_TOO_LARGE",
    "POOL_UNAVAILABLE",
    "REPLY_INVALID",
    "RESUMED_JOB",
    "SETUP_REFUSED",
    "STAGE_ERROR",
    "STAGE_OVERRUN",
    "STAGE_TIMEOUT",
    "USD_BUDGET_EXHAUSTED",
    "WINDOW_EXHAUSTED",
    "ConceptPick",
    "ConceptSelection",
    "ConceptSelectionJobRecord",
    "ConceptSelectionStage",
    "KeywordSelectionRecord",
    "PromptSources",
    "mark_stage_overrun",
    "mark_unbound",
    "record_binding",
]
