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
import json
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from types import MappingProxyType
from typing import TYPE_CHECKING, Any, Final

from image_correction.claude_arm_manifest import ArmJobManifest
from image_correction.claude_call_ledger import ClaudeLedgerError
from image_correction.claude_capabilities import ClaudeSetupError
from image_correction.claude_client import ClaudeStageRequest
from image_correction.claude_escalation import ClaudeEscalationController, escalation_call_id
from image_correction.claude_settings import (
    CLAUDE_CONCEPT_SELECT_ROLE,
    CLAUDE_PRIMARY_VLM_TRIGGER,
    CLAUDE_PROVIDER_ID,
)
from image_correction.concept_pool_client import ConceptPoolClientError, KnowledgeConceptPoolClient
from image_correction.concept_pool_contracts import (
    CONCEPT_POOL_CONTRACT_VERSION,
    ConceptPoolRequest,
    ConceptPoolResponse,
)
from image_correction.concept_selection_prompts import (
    PARSER_VERSION,
    ParsedReply,
    SelectionPrompt,
    resolve_prompt,
    selection_user_text,
    wire_ids,
)
from image_correction.concept_selection_schema import (
    BINDING_REFUSED,
    BUDGET_EXHAUSTED,
    CLAUDE_ERROR,
    CLAUDE_REFUSAL,
    CLAUDE_TIMEOUT,
    CLOUD_NOT_ALLOWED,
    EVIDENCE_CLASS,
    JOB_CAP,
    JOB_NOT_REGISTERED,
    LEDGER_REFUSED,
    MAX_RECORD_TEXT,
    MODEL_UNVERIFIED,
    NO_REFERENCE_BOUND,
    NOT_ATTEMPTED,
    OUTCOMES,
    PICK_AMBIGUOUS,
    PICKED,
    PICKED_NONE,
    POOL_EMPTY,
    POOL_FAILED,
    POOL_TOO_LARGE,
    POOL_UNAVAILABLE,
    REPLY_INVALID,
    RESUMED_JOB,
    ROUTE_PRIMARY_CLOUD,
    SETUP_REFUSED,
    STAGE_ERROR,
    STAGE_OVERRUN,
    STAGE_TIMEOUT,
    USD_BUDGET_EXHAUSTED,
    WINDOW_EXHAUSTED,
)
from image_correction.requirement_ledger import PlannerAttemptOutcome, PlannerEscalationFailureCode
from image_correction.requirement_planner import PlannerProviderError
from image_correction.resources import run_non_abandonable_thread
from image_correction.route_a_evidence import RouteAPick
from image_correction.secrets import SecretLoadError

if TYPE_CHECKING:
    from image_correction.config import GenerationConceptSelectionSettings
    from image_correction.generation_references import GenerationKeyword, GenerationReferenceBundle

# Protocol-bound: the ledger call-id prefix (one call per job and keyword; no repair exists).
_CALL_PREFIX: Final = "claude-concept-select"
# Protocol-bound: the manifest job mode of a generation job.
_ARM_GENERATION_MODE: Final = "generate"

_LEDGER_REFUSALS: Final = {
    PlannerEscalationFailureCode.BUDGET_EXHAUSTED: BUDGET_EXHAUSTED,
    PlannerEscalationFailureCode.USD_BUDGET_EXHAUSTED: USD_BUDGET_EXHAUSTED,
    PlannerEscalationFailureCode.ARM_WINDOW_EXHAUSTED: WINDOW_EXHAUSTED,
}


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

    def __post_init__(self) -> None:
        object.__setattr__(self, "picks", MappingProxyType(dict(self.picks)))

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
        }
        if self.detail is not None:
            row["detail"] = self.detail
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
    arm_id: str
    window_decision: str
    arm_role: str
    prompt_id: str
    prompt_sha256: str
    pick_relations: tuple[str, ...]
    max_calls_per_job: int
    calls_dispatched: int = 0
    calls_ok: int = 0
    ledger_calls: int | None = None
    refusal: str | None = None
    keywords: list[KeywordSelectionRecord] = field(default_factory=list)

    def keyword(self, requirement_id: str) -> KeywordSelectionRecord | None:
        for item in self.keywords:
            if item.requirement_id == requirement_id:
                return item
        return None

    def as_record(self) -> dict[str, Any]:
        record: dict[str, Any] = {
            "label": self.label,
            "evidence_class": EVIDENCE_CLASS,
            "qwen_2b_evidence": False,
            "route": ROUTE_PRIMARY_CLOUD,
            "provider_id": self.provider_id,
            "model_id": self.model_id,
            "arm_id": self.arm_id,
            "window_decision": self.window_decision,
            "arm_role": self.arm_role,
            "prompt_id": self.prompt_id,
            "prompt_sha256": self.prompt_sha256,
            "parser_version": PARSER_VERSION,
            "pick_relations": list(self.pick_relations),
            "pool_contract": CONCEPT_POOL_CONTRACT_VERSION,
            "max_calls_per_job": self.max_calls_per_job,
            "calls_dispatched": self.calls_dispatched,
            "calls_ok": self.calls_ok,
            "ledger_calls": self.ledger_calls,
            "keywords": [item.as_record() for item in self.keywords],
        }
        if self.refusal is not None:
            record["refusal"] = self.refusal
        return record


class ConceptSelectionStage:
    """The route-A stage of one deployment: pool client, arm controller, manifest and prompt."""

    def __init__(
        self,
        *,
        settings: GenerationConceptSelectionSettings,
        controller: ClaudeEscalationController,
        manifest: ArmJobManifest,
        pool_client: Callable[[], KnowledgeConceptPoolClient],
    ) -> None:
        if not controller.allows(CLAUDE_CONCEPT_SELECT_ROLE):
            raise ClaudeSetupError("the route-A concept pick is not enabled by the Claude profile")
        arm = controller.arm_admission()
        if (
            manifest.authorizing_decision != arm.authorizing_decision
            or settings.window_key != arm.authorizing_decision
            or settings.arm_role != CLAUDE_CONCEPT_SELECT_ROLE
            or settings.provider_id != CLAUDE_PROVIDER_ID
            or settings.model_id != controller.model_id
        ):
            raise ClaudeSetupError("the route-A settings name another window, role or model")
        if settings.repair_attempts != 0:
            # Capability-bound: the stage has no repair call, so a value above 0 would be ignored.
            raise ClaudeSetupError("the route-A stage implements no repair call")
        self._prompt, self._pick_relations = resolve_prompt(
            settings.prompt_id, settings.prompt_sha256, settings.pick_relations
        )
        self._settings = settings
        self._controller = controller
        self._manifest = manifest
        self._arm_id = arm.arm_id
        self._decision = arm.authorizing_decision
        self._pool_client = pool_client

    @property
    def prompt(self) -> SelectionPrompt:
        return self._prompt

    def new_record(self) -> ConceptSelectionJobRecord:
        settings = self._settings
        return ConceptSelectionJobRecord(
            label=settings.label,
            provider_id=settings.provider_id,
            model_id=settings.model_id,
            arm_id=self._arm_id,
            window_decision=self._decision,
            arm_role=settings.arm_role,
            prompt_id=self._prompt.prompt_id,
            prompt_sha256=self._prompt.sha256,
            pick_relations=self._pick_relations,
            max_calls_per_job=settings.max_calls_per_job,
        )

    async def select(
        self,
        *,
        job_id: str,
        allow_cloud: bool,
        original_prompt_sha256: str,
        keywords: Sequence[GenerationKeyword],
        record: ConceptSelectionJobRecord,
    ) -> ConceptSelection:
        """The picks of one job's requested keywords; never raises, always leaves ``record``."""

        picks: dict[str, ConceptPick] = {}
        refusal: str | None = None
        if allow_cloud is not True:
            refusal = CLOUD_NOT_ALLOWED
        elif not self._manifest.admits(
            mode=_ARM_GENERATION_MODE, original_sha256=original_prompt_sha256
        ):
            refusal = JOB_NOT_REGISTERED
        if refusal is not None:
            # Before any pool request, ledger access or transport: nothing is reserved or sent.
            return self._refuse(record, keywords, refusal)
        # A job that already holds route-A ledger rows is a resumed run (the crash re-planned it
        # from the request): the stage never spends the job's calls twice, so every keyword takes
        # the cosine path. This also keeps ``existing + dispatched <= max_calls_per_job``: with
        # any existing row nothing is dispatched. An unreadable ledger refuses just the same.
        existing = await self._reservations(job_id)
        if existing is None or existing > 0:
            self._refuse(record, keywords, LEDGER_REFUSED if existing is None else RESUMED_JOB)
            record.ledger_calls = existing
            return ConceptSelection({})
        try:
            for keyword in keywords:
                row = KeywordSelectionRecord(
                    keyword.keyword_id, keyword.requirement_id, keyword.query
                )
                record.keywords.append(row)
                try:
                    pick = await self._select_keyword(job_id, keyword, row, record)
                except Exception:
                    # A bug or an unforeseen failure of one keyword never reaches the pipeline.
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
        return ConceptSelection(picks)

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
        return ConceptSelection({})

    async def _reservations(self, job_id: str) -> int | None:
        """The ledger's count of the job's route-A reservations (``None``: unreadable)."""

        try:
            return int(
                await run_non_abandonable_thread(
                    self._controller.ledger.escalation_role_reservations,
                    job_id,
                    CLAUDE_CONCEPT_SELECT_ROLE,
                )
            )
        except Exception:
            return None

    async def _select_keyword(
        self,
        job_id: str,
        keyword: GenerationKeyword,
        row: KeywordSelectionRecord,
        record: ConceptSelectionJobRecord,
    ) -> ConceptPick | None:
        settings = self._settings
        if record.calls_dispatched >= settings.max_calls_per_job:
            row.outcome = JOB_CAP
            return None
        pool = await self._pool(job_id, keyword, row)
        if pool is None:
            return None
        ids = wire_ids(len(pool.pool))
        wire_to_concept = dict(zip(ids, pool.pool, strict=True))
        row.pool_sha256 = pool.pool_sha256
        row.restoration = pool.restoration
        row.candidates = [
            {
                "wire_id": wire,
                "concept_id": item.concept_id,
                "name": item.name,
                "score": item.score,
                "asset_ids": [],
            }
            for wire, item in wire_to_concept.items()
        ]
        user_text = selection_user_text(
            keyword.query,
            pool.restored_text,
            [(wire, item.name, item.description) for wire, item in wire_to_concept.items()],
        )
        reply = await self._call(job_id, keyword, row, record, ids, user_text)
        if reply is None:
            return None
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

    async def _pool(
        self, job_id: str, keyword: GenerationKeyword, row: KeywordSelectionRecord
    ) -> ConceptPoolResponse | None:
        try:
            request = ConceptPoolRequest(
                contract_version=CONCEPT_POOL_CONTRACT_VERSION, job_id=job_id, text=keyword.query
            )
            response = await self._pool_client().pool(request)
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
        keyword: GenerationKeyword,
        row: KeywordSelectionRecord,
        record: ConceptSelectionJobRecord,
        ids: Sequence[str],
        user_text: str,
    ) -> ParsedReply | None:
        settings = self._settings
        prompt = self._prompt
        max_reason = settings.max_reason_characters
        pick_relations = self._pick_relations

        def validated(payload: Mapping[str, Any]) -> ParsedReply:
            parsed = prompt.parse(
                json.dumps(payload, ensure_ascii=False), ids, max_reason, pick_relations
            )
            if parsed is None:
                raise ValueError("the reply is not a valid selection")
            return parsed

        row.calls += 1
        record.calls_dispatched += 1
        sent = True
        try:
            request = ClaudeStageRequest(
                role=CLAUDE_CONCEPT_SELECT_ROLE,
                call_id=await self._controller.resumed_call_id(
                    escalation_call_id(_CALL_PREFIX, job_id, keyword.keyword_id)
                ),
                prompt_revision=prompt.prompt_id,
                system_text=prompt.system,
                user_text=user_text,
                schema=prompt.schema(ids, max_reason),
            )
            completion = await self._controller.complete(
                request,
                validated,
                job_id=job_id,
                trigger=CLAUDE_PRIMARY_VLM_TRIGGER,
                deadline=asyncio.get_running_loop().time() + settings.call_timeout_seconds,
                role_cap=settings.max_calls_per_job,
            )
        except PlannerProviderError as error:
            row.outcome, sent = _classify(error)
            row.reply_sha256 = error.response_sha256
        except (ClaudeSetupError, SecretLoadError):
            row.outcome, sent = SETUP_REFUSED, False
        except ClaudeLedgerError:
            # A ledger failure may follow a reservation, so it counts as a call (never undercounts).
            row.outcome = LEDGER_REFUSED
        except TimeoutError:
            row.outcome = CLAUDE_TIMEOUT
        except asyncio.CancelledError:
            # The call was dispatched and may be reserved: it stays counted, and the cut-off says
            # so instead of leaving the keyword at ``not_attempted``.
            row.outcome = STAGE_TIMEOUT
            raise
        else:
            row.reply_sha256 = completion.sha256
            if completion.receipt.get("response_identity_verified") is not True:
                row.outcome = MODEL_UNVERIFIED
                return None
            # The content, not the dispatcher's parse, is the truth: parse it again, strictly.
            parsed = prompt.parse(completion.content, ids, max_reason, pick_relations)
            if parsed is None:
                row.outcome = REPLY_INVALID
                return None
            record.calls_ok += 1
            return parsed
        if not sent:
            row.calls -= 1
            record.calls_dispatched -= 1
        return None


def _classify(error: PlannerProviderError) -> tuple[str, bool]:
    """The closed outcome of a failed call and whether the ledger admitted (sent) it."""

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
        return CLAUDE_REFUSAL, True
    if outcome is PlannerAttemptOutcome.DEADLINE_EXCEEDED:
        return CLAUDE_TIMEOUT, True
    if outcome is PlannerAttemptOutcome.RESPONSE_FAILURE:
        return REPLY_INVALID, True
    return CLAUDE_ERROR, True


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
    outcomes = {item.record_id: item.outcome for item in bundle.allocations}
    governed: set[str] = set()
    for route_row in bundle.route_a:
        keyword = record.keyword(route_row.requirement_id)
        if keyword is None:
            continue
        governed.add(route_row.requirement_id)
        keyword.bound_records = list(route_row.bound)
        keyword.reference_outcomes = {
            record_id: outcomes.get(record_id, "unknown") for record_id in route_row.bound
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
    "mark_stage_overrun",
    "mark_unbound",
    "record_binding",
]
