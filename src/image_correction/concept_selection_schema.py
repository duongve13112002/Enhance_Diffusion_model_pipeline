"""R3-ROUTE-A-W2: the closed outcome codes and the ``job.json`` schema of the route-A record.

One importable place for everything a reader of ``record["concept_selection"]`` needs (the
R3-PREFLIGHT-WIRE gate imports it): the outcome vocabulary ``OUTCOMES``, the strict models of the
record, ``parse_record`` and ``assets_outside_pick``. A leaf module (no stage, ledger or client
import), so a gate can load it without composing the stage.

Asset evidence (so a gate can prove that no sent reference asset lies outside the pick):

* ``candidates[].asset_ids`` is the concept's catalogue asset ids, as returned by the bound pool,
  on the PICKED candidate only; it is ``[]`` on every other candidate;
* ``bound_assets`` is the asset ids of the references that entered the final bundle for the
  keyword; ``[]`` unless the keyword's pick was bound;
* both are sorted, unique and bounded, never missing, and both are ``[]`` on every outcome other
  than ``picked`` (a refused binding clears them: the keyword took the cosine path).

``assets_outside_pick`` is the proof's other half: the bound assets that are not in the picked
candidate's assets (empty when the invariant holds).

Record versions (decision 446): version 1 (run 439) carries none of ``order_policy``,
``context_mode``, ``context_max_characters``, ``missing_context``, ``pool_concurrency`` and, per
keyword, ``pool_rank``, ``rank_score``, ``context``; version 2 requires all of them. A sent
context records offsets and digests, never the sentence: a verifier recomputes it from the prompt.

A ``reply_invalid`` row of a version-2 record carries ``reply_failure``: a closed code
(``REPLY_FAILURE_CODES``) and, when the text exists, a redacted excerpt of at most the record's
``reply_excerpt_bytes`` with its digest (the full reply's digest stays in ``reply_sha256``). A
version-1 record carries no ``reply_failure`` at all, so no excerpt exists outside the cap; an
excerpt of any version that still holds a credential shape is refused.
"""

from __future__ import annotations

import hashlib
import json
from collections import Counter
from collections.abc import Mapping, Sequence
from typing import Annotated, Any, ClassVar, Final, Literal, Self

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

from image_correction.call_limits import CALL_LIMIT_STORAGE_BOUND
from image_correction.concept_pool_contracts import POOL_CONTRACT_VERSIONS
from image_correction.route_a_credential_shape import credential_shaped
from image_correction.vlm_provider_ids import (
    PROVIDER_CLAUDE,
    PROVIDER_GEMINI,
    PROVIDER_LOCAL,
    PROVIDER_OPENAI,
)

# Protocol-bound: the evidence class written to the job record; the arm is never Qwen evidence.
EVIDENCE_CLASS: Final = "experimental_claude_route_a"
ROUTE_PRIMARY_CLOUD: Final = "primary_cloud"
# Decision 450: the provider is a profile value, not a property of the stage. ``claude`` is the
# metered cloud arm (window, ledger, USD guard); ``local`` is a configured VLM role of the
# profile's ``vlm`` selection (any OpenAI-compatible model: a local Qwen today, a larger one later).
# The route vocabulary is the verifier route's (``local`` / ``primary_cloud``); a local record has
# no arm, window or arm role. Neither class is ever R-261 Qwen 2B primary evidence.
EVIDENCE_CLASS_LOCAL: Final = "experimental_local_route_a"
ROUTE_LOCAL: Final = "local"
# Decisions 454/456: ``gemini`` is the metered Gemini family (its own window, ledger and USD guard,
# pre-registered jobs). Its record names its window like the Claude arm does, under a route and an
# evidence class of its own, so a Gemini record is never read as a Claude arm or Qwen 2B evidence.
EVIDENCE_CLASS_GEMINI: Final = "experimental_gemini_route_a"
ROUTE_GEMINI_CLOUD: Final = "gemini_cloud"
# Protocol-bound: the Gemini stage name route A runs under (``gemini_vlm_settings.
# GEMINI_VLM_STAGES``, pinned equal by a test); it is the record's ``arm_role``.
GEMINI_CONCEPT_STAGE: Final = "concept_select"
GEMINI_EDIT_CONCEPT_STAGE: Final = "edit_concept_select"
GEMINI_CONCEPT_STAGES: Final = (GEMINI_CONCEPT_STAGE, GEMINI_EDIT_CONCEPT_STAGE)
# Wire roles distinguish edit authority from a generation catalogue grant.
OPENAI_CONCEPT_ROLES: Final = ("concept_select", "edit_concept_select")
# Decisions 456/457: the ids are the registry's (``vlm_provider_ids``); ``claude`` was
# ``claude-api`` and ``local`` was ``vlm-role``.
EVIDENCE_CLASS_OPENAI: Final = "experimental_openai_route_a"
ROUTE_OPENAI_CLOUD: Final = "openai_cloud"
PROVIDERS: Final = (PROVIDER_CLAUDE, PROVIDER_LOCAL, PROVIDER_GEMINI, PROVIDER_OPENAI)
# Adapters qualified for the nested batch wire contract.
BATCH_PROVIDERS: Final = (PROVIDER_CLAUDE, PROVIDER_LOCAL, PROVIDER_OPENAI)
# Protocol-bound: the providers a version 3 record can name (it predates the Gemini adapter).
_RECORD_V3_PROVIDERS: Final = (PROVIDER_CLAUDE, PROVIDER_LOCAL)
# Protocol-bound: the VLM stage roles a ``local`` provider implements (their client
# configuration is used as the role defines it; ``verification`` has no call identity and
# ``prompt_enhancer`` overrides the request budget, so neither is a selection stage).
LOCAL_VLM_STAGES: Final = ("planner", "concept_cards")

# Protocol-bound closed outcome codes of a keyword's selection. ``picked`` is the only code that
# yields a pick; ``binding_refused`` is set after the freeze when the knowledge service refused
# the pick's binding (the keyword then took the unchanged cosine path).
PICKED: Final = "picked"
PICKED_NONE: Final = "picked_none"
PICK_AMBIGUOUS: Final = "pick_ambiguous"
CLOUD_NOT_ALLOWED: Final = "cloud_not_allowed"
JOB_NOT_REGISTERED: Final = "job_not_registered"
JOB_CAP: Final = "job_cap"
POOL_UNAVAILABLE: Final = "pool_unavailable"
POOL_FAILED: Final = "pool_failed"
POOL_EMPTY: Final = "pool_empty"
POOL_TOO_LARGE: Final = "pool_too_large"
BATCH_PAYLOAD_TOO_LARGE: Final = "batch_payload_too_large"
WINDOW_EXHAUSTED: Final = "window_exhausted"
BUDGET_EXHAUSTED: Final = "budget_exhausted"
USD_BUDGET_EXHAUSTED: Final = "usd_budget_exhausted"
CLAUDE_ERROR: Final = "claude_error"
CLAUDE_TIMEOUT: Final = "claude_timeout"
CLAUDE_REFUSAL: Final = "claude_refusal"
# The neutral failures of a non-Claude provider (a transport failure, a deadline): the ``claude_*``
# codes stay the Claude provider's, so a reader never sees a local failure named after a cloud one.
PROVIDER_ERROR: Final = "provider_error"
PROVIDER_TIMEOUT: Final = "provider_timeout"
REPLY_INVALID: Final = "reply_invalid"
MODEL_UNVERIFIED: Final = "model_unverified"
SETUP_REFUSED: Final = "setup_refused"
LEDGER_REFUSED: Final = "ledger_refused"
STAGE_TIMEOUT: Final = "stage_timeout"
STAGE_ERROR: Final = "stage_error"
NOT_ATTEMPTED: Final = "not_attempted"
BINDING_REFUSED: Final = "binding_refused"
# The job already holds route-A ledger rows (a resumed run): the stage makes no call, so a crash
# cannot re-spend the job's calls; the keyword takes the cosine path.
RESUMED_JOB: Final = "resumed_job"
# The stage was cut off (overrun or cancel) after this keyword was picked: the pick never
# travelled, so the row no longer claims it (assets cleared).
STAGE_OVERRUN: Final = "stage_overrun"
# The profile's ``missing_context: skip`` took the keyword's sentence as a precondition and it was
# unavailable: no call, no cap spent, the keyword takes the cosine path.
CONTEXT_UNAVAILABLE: Final = "context_unavailable"
# Protocol-bound detail of a pick whose concept left no sent reference to govern.
NO_REFERENCE_BOUND: Final = "no_reference_bound"
OUTCOMES: Final = (
    PICKED,
    PICKED_NONE,
    PICK_AMBIGUOUS,
    CLOUD_NOT_ALLOWED,
    JOB_NOT_REGISTERED,
    JOB_CAP,
    POOL_UNAVAILABLE,
    POOL_FAILED,
    POOL_EMPTY,
    POOL_TOO_LARGE,
    BATCH_PAYLOAD_TOO_LARGE,
    WINDOW_EXHAUSTED,
    BUDGET_EXHAUSTED,
    USD_BUDGET_EXHAUSTED,
    CLAUDE_ERROR,
    CLAUDE_TIMEOUT,
    CLAUDE_REFUSAL,
    PROVIDER_ERROR,
    PROVIDER_TIMEOUT,
    REPLY_INVALID,
    MODEL_UNVERIFIED,
    SETUP_REFUSED,
    LEDGER_REFUSED,
    STAGE_TIMEOUT,
    STAGE_ERROR,
    NOT_ATTEMPTED,
    BINDING_REFUSED,
    RESUMED_JOB,
    STAGE_OVERRUN,
    CONTEXT_UNAVAILABLE,
)

# Protocol-bound: completed selection, explicit abstention and authorized limits are
# distinct from unreadable, interrupted or failed selection evidence.
_AVAILABLE_SELECTION_OUTCOMES: Final = frozenset(
    {
        PICKED,
        PICKED_NONE,
        PICK_AMBIGUOUS,
        POOL_EMPTY,
        CLOUD_NOT_ALLOWED,
        JOB_NOT_REGISTERED,
        JOB_CAP,
        WINDOW_EXHAUSTED,
        BUDGET_EXHAUSTED,
        USD_BUDGET_EXHAUSTED,
        CLAUDE_REFUSAL,
        CONTEXT_UNAVAILABLE,
    }
)


def selection_outcome_available(outcome: str) -> bool:
    return outcome in _AVAILABLE_SELECTION_OUTCOMES


# Protocol-bound closed vocabularies of the stage's profile values (what the stage implements; the
# chosen value is a profile value). The record carries them so a reader can tell the behaviour.
ORDER_PLANNER: Final = "planner_order"
ORDER_SCORE: Final = "score_desc"
ORDER_POLICIES: Final = (ORDER_PLANNER, ORDER_SCORE)
CONTEXT_NONE: Final = "none"
CONTEXT_SENTENCE: Final = "keyword_sentence"
CONTEXT_MODES: Final = (CONTEXT_NONE, CONTEXT_SENTENCE)
MISSING_SKIP: Final = "skip"
MISSING_KEYWORD_ONLY: Final = "keyword_only"
MISSING_CONTEXT_POLICIES: Final = (MISSING_SKIP, MISSING_KEYWORD_ONLY)
# Record versions: 1 is the record before decision 446 (no ordering or context fields), 2 carries
# them; 3 (decision 456) carries the same fields with the registry's provider ids (``claude``,
# ``local``). 4 (decisions 454/456) adds ``gemini`` to the vocabulary. All four parse, so old jobs
# stay verifiable: versions 1 and 2 name the retired ``claude-api`` / ``vlm-role``, version 3 the
# current ids of ``claude`` and ``local``. Version 4 adds Gemini and version 5 adds OpenAI.
# Version 6 binds batch calls. Writers on the single path keep their provider's existing version.
RECORD_VERSION_1: Final = "1"
RECORD_VERSION_2: Final = "2"
RECORD_VERSION_3: Final = "3"
RECORD_VERSION_4: Final = "4"
RECORD_VERSION_5: Final = "5"
RECORD_VERSION_6: Final = "6"
CURRENT_RECORD_VERSION: Final = RECORD_VERSION_3


def record_version_of(provider_id: str, *, batch: bool = False) -> str:
    """The wire version for the selection form and provider."""

    if batch:
        return RECORD_VERSION_6
    if provider_id == PROVIDER_OPENAI:
        return RECORD_VERSION_5
    return RECORD_VERSION_4 if provider_id == PROVIDER_GEMINI else CURRENT_RECORD_VERSION


def evidence_class_of(provider_id: str) -> str:
    """The evidence class of a provider's record; an unknown provider is refused."""

    classes = {
        PROVIDER_CLAUDE: EVIDENCE_CLASS,
        PROVIDER_LOCAL: EVIDENCE_CLASS_LOCAL,
        PROVIDER_GEMINI: EVIDENCE_CLASS_GEMINI,
        PROVIDER_OPENAI: EVIDENCE_CLASS_OPENAI,
    }
    if provider_id not in classes:
        raise ValueError("unknown route-A provider")
    return classes[provider_id]


def route_of(provider_id: str) -> str:
    """The route a provider's record names; an unknown provider is refused."""

    routes = {
        PROVIDER_CLAUDE: ROUTE_PRIMARY_CLOUD,
        PROVIDER_LOCAL: ROUTE_LOCAL,
        PROVIDER_GEMINI: ROUTE_GEMINI_CLOUD,
        PROVIDER_OPENAI: ROUTE_OPENAI_CLOUD,
    }
    if provider_id not in routes:
        raise ValueError("unknown route-A provider")
    return routes[provider_id]


# Protocol-bound: the only provider spellings a version 1 or 2 record can carry.
_RECORD_V1_V2_PROVIDERS: Final = {"claude-api": PROVIDER_CLAUDE, "vlm-role": PROVIDER_LOCAL}
# Protocol-bound statuses of a keyword's ``context`` block.
CONTEXT_SENT: Final = "sent"
CONTEXT_NOT_REQUESTED: Final = "not_requested"
CONTEXT_UNAVAILABLE_KEYWORD_ONLY: Final = "context_unavailable_keyword_only"
CONTEXT_STATUSES: Final = (
    CONTEXT_SENT,
    CONTEXT_NOT_REQUESTED,
    CONTEXT_UNAVAILABLE_KEYWORD_ONLY,
    CONTEXT_UNAVAILABLE,
)
_SHA256_PATTERN: Final = r"^[0-9a-f]{64}$"

# Protocol-bound closed codes of why a route-A reply was invalid (decision 446 follow-up). Parser
# codes come from ``SelectionPrompt.parse_with_code``, provider codes from the route-A capture
# wrapper (``route_a_reply_capture.classify_message``, pinned against the client by a test).
REPLY_SCHEMA_FIELDS: Final = ("keys", "picks", "reason", "reading", "relations")
REPLY_PARSER_CODES: Final = (
    "reply_too_large",
    "not_json",
    "json_too_deep",
    "duplicate_key",
    "non_finite_number",
    "not_object",
    *(f"schema_violation:{name}" for name in REPLY_SCHEMA_FIELDS),
    "unknown_concept_id",
)
REPLY_PROVIDER_CODES: Final = (
    "truncated",
    "model_mismatch",
    "stop_reason_unexpected",
    "content_blocks_invalid",
    "text_block_invalid",
    "credential_in_reply",
    "http200_unreadable",
    # An OpenAI-compatible reply carrying reasoning text the profile did not enable, or the
    # reasoning field of another runtime (the local client refuses both).
    "reasoning_unexpected",
)
# The client could say nothing about the cause (a test double, a provider failure without a code).
REPLY_UNCLASSIFIED: Final = "response_unclassified"
REPLY_FAILURE_CODES: Final = (*REPLY_PARSER_CODES, *REPLY_PROVIDER_CODES, REPLY_UNCLASSIFIED)
# The codes the pipeline writes as ``stage_outcome`` when the whole stage fails or overruns.
STAGE_OUTCOMES: Final = (STAGE_TIMEOUT, STAGE_ERROR)

# Protocol-bound parser limits: the pool wire carries at most 256 concepts and a catalogue concept
# at most this many assets; a record asset list is cut by no one, so a longer one is refused.
MAX_RECORD_ASSETS: Final = 4_096
MAX_RECORD_ROWS: Final = 4_096
# Safety-bound: the free-text fields of a record are cut to this many characters.
MAX_RECORD_TEXT: Final = 300

AssetId = Annotated[StrictStr, Field(min_length=1, max_length=256)]
AssetList = Annotated[list[AssetId], Field(max_length=MAX_RECORD_ASSETS)]


class _Model(BaseModel):
    model_config = ConfigDict(
        extra="forbid", frozen=True, hide_input_in_errors=True, allow_inf_nan=False
    )


class SelectionBatchPolicy(_Model):
    max_keywords_per_call: Annotated[StrictInt, Field(ge=1)]
    max_candidates_per_call: Annotated[StrictInt, Field(ge=1)]
    max_payload_characters: Annotated[StrictInt, Field(ge=1)]
    on_invalid_reply: Literal["split_to_single", "no_pick"]


def batch_call_id(
    form: str,
    user_text_sha256: str,
    payload_characters: int,
    roster: Sequence[tuple[str, str | None, Sequence[str]]],
) -> str:
    """Bind a logical dispatch to its form, payload and ordered keyword/pool/candidate roster."""

    data = json.dumps((form, user_text_sha256, payload_characters, roster), separators=(",", ":"))
    return hashlib.sha256(data.encode("utf-8")).hexdigest()


PARSED_BATCH_CALL: Final = "reply_parsed"
BATCH_RECORD_DIGEST: Final = "concept_selection_sha256"
_PARSED_ROW_OUTCOMES: Final = frozenset(
    {PICKED, PICKED_NONE, PICK_AMBIGUOUS, BINDING_REFUSED, STAGE_OVERRUN}
)
_FAILED_BATCH_CALLS: Final = frozenset(
    {
        CLAUDE_ERROR,
        CLAUDE_REFUSAL,
        CLAUDE_TIMEOUT,
        PROVIDER_ERROR,
        PROVIDER_TIMEOUT,
        LEDGER_REFUSED,
        REPLY_INVALID,
        MODEL_UNVERIFIED,
        STAGE_ERROR,
        STAGE_TIMEOUT,
    }
)


class SelectionBatchCall(_Model):
    batch_id: Annotated[StrictStr, Field(pattern=_SHA256_PATTERN)]
    form: Literal["batch", "single"]
    keyword_ids: Annotated[list[StrictStr], Field(min_length=1)]
    user_text_sha256: Annotated[StrictStr, Field(pattern=_SHA256_PATTERN)]
    payload_characters: Annotated[StrictInt, Field(ge=1)]
    reply_sha256: Annotated[StrictStr, Field(pattern=_SHA256_PATTERN)] | None
    outcome: StrictStr
    elapsed_seconds: Annotated[StrictFloat, Field(ge=0)]

    @model_validator(mode="after")
    def validate_call(self) -> Self:
        if self.outcome == PARSED_BATCH_CALL:
            if self.reply_sha256 is None:
                raise ValueError("a parsed batch call carries a reply digest")
        elif self.outcome not in _FAILED_BATCH_CALLS:
            raise ValueError("unknown batch call outcome")
        return self


def _sorted_unique(values: list[str], name: str) -> None:
    if values != sorted(set(values)):
        raise ValueError(f"{name} must be sorted and unique")


class CandidateRecord(_Model):
    wire_id: StrictStr
    concept_id: StrictStr
    name: StrictStr
    score: StrictFloat | StrictInt
    asset_ids: AssetList

    @model_validator(mode="after")
    def validate_assets(self) -> Self:
        _sorted_unique(self.asset_ids, "asset_ids")
        return self


class ContextRecord(_Model):
    """Which text a keyword's call carried (record version 2): the sentence is not stored, it is
    ``raw[start:end]`` of the named source prompt; ``span_start``/``span_end`` are the keyword's
    planner offsets it was cut around, so a verifier recomputes the cut and compares ``sha256``;
    ``user_text_sha256`` binds the exact payload sent (``None``: no call)."""

    status: Literal[
        "sent", "not_requested", "context_unavailable_keyword_only", "context_unavailable"
    ]
    # Closed code of why no sentence was available (never free text); ``None`` otherwise.
    reason: Annotated[StrictStr, Field(min_length=1, max_length=64)] | None = None
    source: Literal["original", "caller_enhanced"] | None = None
    start: Annotated[StrictInt, Field(ge=0)] | None = None
    end: Annotated[StrictInt, Field(ge=0)] | None = None
    span_start: Annotated[StrictInt, Field(ge=0)] | None = None
    span_end: Annotated[StrictInt, Field(ge=0)] | None = None
    sha256: Annotated[StrictStr, Field(pattern=_SHA256_PATTERN)] | None = None
    source_sha256: Annotated[StrictStr, Field(pattern=_SHA256_PATTERN)] | None = None
    user_text_sha256: Annotated[StrictStr, Field(pattern=_SHA256_PATTERN)] | None = None

    @model_validator(mode="after")
    def validate_context(self) -> Self:
        located = (
            self.source,
            self.start,
            self.end,
            self.span_start,
            self.span_end,
            self.sha256,
            self.source_sha256,
        )
        if self.status == CONTEXT_SENT:
            if any(item is None for item in located) or self.reason is not None:
                raise ValueError("a sent context names its source, offsets and digests")
            assert self.start is not None and self.end is not None
            assert self.span_start is not None and self.span_end is not None
            if not self.start <= self.span_start < self.span_end <= self.end:
                raise ValueError("a sent context holds its keyword span")
            return self
        if any(item is not None for item in located):
            raise ValueError("only a sent context carries a location")
        unavailable = self.status in (CONTEXT_UNAVAILABLE, CONTEXT_UNAVAILABLE_KEYWORD_ONLY)
        if unavailable != (self.reason is not None):
            raise ValueError("an unavailable context carries its reason code, no other does")
        if self.status == CONTEXT_UNAVAILABLE and self.user_text_sha256 is not None:
            raise ValueError("a skipped keyword sent no payload")
        return self


class ReplyFailureRecord(_Model):
    """Why a ``reply_invalid`` row was invalid: a closed ``code`` and, when the client kept the
    text, a bounded redacted ``excerpt`` (UTF-8, at most the profile's ``reply_excerpt_bytes``) with
    its digest. ``cut`` says the excerpt is shorter than the redacted reply; ``redactions`` counts
    the spans replaced. No excerpt (``None``) when no text exists or the profile cap is 0."""

    code: StrictStr
    excerpt: StrictStr | None = None
    excerpt_bytes: Annotated[StrictInt, Field(ge=0)] = 0
    excerpt_sha256: Annotated[StrictStr, Field(pattern=_SHA256_PATTERN)] | None = None
    cut: StrictBool = False
    redactions: Annotated[StrictInt, Field(ge=0)] = 0
    # The closed code set of the record; a role record (``reply_failure_evidence``) narrows it.
    allowed_codes: ClassVar[tuple[str, ...]] = REPLY_FAILURE_CODES

    @model_validator(mode="after")
    def validate_failure(self) -> Self:
        if self.code not in self.allowed_codes:
            raise ValueError("unknown reply failure code")
        if self.excerpt is None:
            if self.excerpt_bytes or self.excerpt_sha256 is not None or self.cut:
                raise ValueError("a failure without an excerpt carries no excerpt facts")
            return self
        data = self.excerpt.encode("utf-8")
        if (
            self.excerpt_bytes != len(data)
            or self.excerpt_sha256 != hashlib.sha256(data).hexdigest()
        ):
            raise ValueError("the excerpt length and digest must match its text")
        if credential_shaped(self.excerpt):
            raise ValueError("an excerpt holds no credential shape")
        return self


class KeywordRecord(_Model):
    keyword_id: StrictStr
    requirement_id: StrictStr
    query: Annotated[StrictStr, Field(max_length=MAX_RECORD_TEXT)]
    outcome: StrictStr
    pool_sha256: StrictStr | None
    restoration: StrictStr | None
    candidates: Annotated[list[CandidateRecord], Field(max_length=MAX_RECORD_ROWS)]
    relations: dict[StrictStr, StrictStr]
    reading: Annotated[StrictStr, Field(max_length=MAX_RECORD_TEXT)] | None
    pick: StrictStr | None
    reply_sha256: StrictStr | None
    calls: Annotated[StrictInt, Field(ge=0)]
    bound_records: Annotated[list[StrictStr], Field(max_length=MAX_RECORD_ROWS)]
    reference_outcomes: dict[StrictStr, StrictStr]
    bound_assets: AssetList
    detail: StrictStr | None = None
    # Record version 2 only (decision 446): the keyword's place in the spend order, its pool's top
    # score and which text its call carried. ``None`` on a version-1 record.
    pool_rank: Annotated[StrictInt, Field(ge=1)] | None = None
    rank_score: StrictFloat | StrictInt | None = None
    context: ContextRecord | None = None
    # Why a ``reply_invalid`` row was invalid; ``None`` on every other outcome and on rows written
    # before the field existed.
    reply_failure: ReplyFailureRecord | None = None

    @model_validator(mode="after")
    def validate_row(self) -> Self:
        if self.outcome not in OUTCOMES:
            raise ValueError("unknown outcome code")
        if self.reply_failure is not None and self.outcome != REPLY_INVALID:
            raise ValueError("only a reply_invalid row carries a reply failure")
        _sorted_unique(self.bound_assets, "bound_assets")
        picked = [item for item in self.candidates if item.asset_ids]
        if self.outcome != PICKED:
            if picked or self.bound_assets:
                raise ValueError("assets are empty on every outcome but picked")
            return self
        if self.pick is None or len(picked) != 1 or picked[0].concept_id != self.pick:
            raise ValueError("a picked row carries the assets of exactly its picked candidate")
        return self


class ConceptSelectionRecord(_Model):
    """The full ``record["concept_selection"]`` block of a job whose stage ran."""

    label: StrictStr
    evidence_class: Literal[
        "experimental_claude_route_a",
        "experimental_local_route_a",
        "experimental_gemini_route_a",
        "experimental_openai_route_a",
    ]
    qwen_2b_evidence: Literal[False]
    route: Literal["primary_cloud", "local", "gemini_cloud", "openai_cloud"]
    provider_id: StrictStr
    model_id: StrictStr
    # The arm, window and arm role exist only on the metered Claude provider (``None`` on a local
    # one, as on the verifier's local route).
    arm_id: StrictStr | None
    window_decision: StrictStr | None
    arm_role: StrictStr | None
    prompt_id: StrictStr
    prompt_sha256: StrictStr
    parser_version: StrictStr
    pick_relations: list[StrictStr]
    pool_contract: StrictStr
    # The integer cap, or ``unlimited`` for a profile whose per-job cap is ``null`` (decision 457).
    max_calls_per_job: (
        Annotated[StrictInt, Field(ge=1, le=CALL_LIMIT_STORAGE_BOUND)] | Literal["unlimited"]
    )
    calls_dispatched: Annotated[StrictInt, Field(ge=0)]
    calls_ok: Annotated[StrictInt, Field(ge=0)]
    ledger_calls: Annotated[StrictInt, Field(ge=0)] | None
    keywords: Annotated[list[KeywordRecord], Field(max_length=MAX_RECORD_ROWS)]
    refusal: StrictStr | None = None
    stage_outcome: Literal["stage_timeout", "stage_error"] | None = None
    # Decision 446. Version 1 (the default, every record written before) has none of the fields
    # below; version 2 has all of them, copied from the profile that ran.
    record_version: Literal["1", "2", "3", "4", "5", "6"] = RECORD_VERSION_1
    order_policy: StrictStr | None = None
    context_mode: StrictStr | None = None
    context_max_characters: Annotated[StrictInt, Field(ge=1)] | None = None
    missing_context: StrictStr | None = None
    pool_concurrency: Annotated[StrictInt, Field(ge=1)] | None = None
    # The profile's byte cap of a reply excerpt (version 2; a failure excerpt never exceeds it).
    reply_excerpt_bytes: Annotated[StrictInt, Field(ge=0)] | None = None
    # Decision 450: the VLM role a ``local`` provider served the calls through (``None`` on the
    # Claude provider, and on every record written before the field existed).
    vlm_stage: StrictStr | None = None
    batch: SelectionBatchPolicy | None = Field(default=None, exclude_if=lambda value: value is None)
    batch_calls: list[SelectionBatchCall] | None = Field(
        default=None, exclude_if=lambda value: value is None
    )

    @model_validator(mode="after")
    def validate_calls(self) -> Self:
        if self.calls_ok > self.calls_dispatched:
            raise ValueError("calls_ok cannot exceed calls_dispatched")
        if self.refusal is not None and self.refusal not in OUTCOMES:
            raise ValueError("unknown refusal code")
        self._validate_provider()
        self._validate_version()
        self._validate_batches()
        return self

    def _validate_provider(self) -> None:
        """The provider decides the whole metered/unmetered shape: no mixed record parses."""

        arm = (self.arm_id, self.window_decision, self.arm_role)
        # Versions 3 and 4 name the current ids only; versions 1 and 2 were written before the
        # rename and name the retired ones, so no record parses under a spelling of another
        # version. Only version 4 may name ``gemini`` (a version 3 record predates its adapter).
        if self.record_version == RECORD_VERSION_6:
            current = self.provider_id if self.provider_id in BATCH_PROVIDERS else None
        elif self.record_version == RECORD_VERSION_5:
            current = self.provider_id if self.provider_id == PROVIDER_OPENAI else None
        elif self.record_version == RECORD_VERSION_4:
            current = (
                self.provider_id
                if self.provider_id in (*_RECORD_V3_PROVIDERS, PROVIDER_GEMINI)
                else None
            )
        elif self.record_version == RECORD_VERSION_3:
            current = self.provider_id if self.provider_id in _RECORD_V3_PROVIDERS else None
        else:
            current = _RECORD_V1_V2_PROVIDERS.get(self.provider_id)
        if current not in PROVIDERS:
            raise ValueError("unknown route-A provider")
        if current == PROVIDER_CLAUDE:
            if (
                self.evidence_class != EVIDENCE_CLASS
                or self.route != ROUTE_PRIMARY_CLOUD
                or any(item is None for item in arm)
                or self.vlm_stage is not None
            ):
                raise ValueError("a Claude route-A record names its arm and no VLM role")
        elif current == PROVIDER_LOCAL:
            if (
                self.evidence_class != EVIDENCE_CLASS_LOCAL
                or self.route != ROUTE_LOCAL
                or any(item is not None for item in arm)
                or not self.vlm_stage
            ):
                raise ValueError("a local route-A record names its VLM role and no arm")
        elif current == PROVIDER_OPENAI:
            if (
                self.evidence_class != EVIDENCE_CLASS_OPENAI
                or self.route != ROUTE_OPENAI_CLOUD
                or any(item is None for item in arm)
                or self.arm_role not in OPENAI_CONCEPT_ROLES
                or self.vlm_stage is not None
            ):
                raise ValueError("OpenAI route A must name its catalogue role and window")
        elif current == PROVIDER_GEMINI:
            if (
                self.evidence_class != EVIDENCE_CLASS_GEMINI
                or self.route != ROUTE_GEMINI_CLOUD
                or any(item is None for item in arm)
                or self.arm_role not in GEMINI_CONCEPT_STAGES
                or self.vlm_stage is not None
            ):
                raise ValueError(
                    "a Gemini route-A record names its window and stage and no VLM role"
                )
        else:
            raise ValueError("unknown route-A provider")

    def _validate_version(self) -> None:
        profile = (
            self.order_policy,
            self.context_mode,
            self.context_max_characters,
            self.missing_context,
            self.pool_concurrency,
        )
        per_row = [
            (row.pool_rank, row.rank_score, row.context, row.reply_failure) for row in self.keywords
        ]
        if self.record_version == RECORD_VERSION_1:
            if (
                any(item is not None for item in profile)
                or self.reply_excerpt_bytes is not None
                or any(item is not None for row in per_row for item in row)
            ):
                raise ValueError("a version-1 record carries no ordering or context field")
            return
        if (
            any(item is None for item in profile)
            or self.reply_excerpt_bytes is None
            or any(row[2] is None for row in per_row)
        ):
            raise ValueError("a version-2 record carries every ordering and context field")
        for row in self.keywords:
            failure = row.reply_failure
            if (row.outcome == REPLY_INVALID) != (failure is not None):
                raise ValueError("a version-2 reply_invalid row carries its reply failure")
            if failure is not None and failure.excerpt_bytes > self.reply_excerpt_bytes:
                raise ValueError("a reply excerpt exceeds the recorded byte cap")
        if (
            self.order_policy not in ORDER_POLICIES
            or self.context_mode not in CONTEXT_MODES
            or self.missing_context not in MISSING_CONTEXT_POLICIES
        ):
            raise ValueError("a version-2 record names an unknown policy or mode")

    def _validate_batches(self) -> None:
        if self.record_version != RECORD_VERSION_6:
            if {"batch", "batch_calls"} & self.model_fields_set:
                raise ValueError("a legacy selection record carries no batch fields")
            return
        from image_correction.concept_selection_prompts import (
            BATCH_PARSER_VERSION,
            BATCH_PROMPT_ID,
            BATCH_PROMPT_SHA256,
        )

        policy, calls = self.batch, self.batch_calls
        if (
            policy is None
            or calls is None
            or self.pool_contract not in POOL_CONTRACT_VERSIONS
            or (self.prompt_id, self.prompt_sha256, self.parser_version)
            != (BATCH_PROMPT_ID, BATCH_PROMPT_SHA256, BATCH_PARSER_VERSION)
        ):
            raise ValueError("a batch record binds its policy and protocol revision")
        if (
            self.calls_dispatched != len(calls)
            or self.calls_ok != sum(call.outcome == PARSED_BATCH_CALL for call in calls)
            or len({call.batch_id for call in calls}) != len(calls)
            or (isinstance(self.max_calls_per_job, int) and len(calls) > self.max_calls_per_job)
        ):
            raise ValueError("batch call counts do not match dispatches and cap")
        rows = {row.keyword_id: row for row in self.keywords}
        if len(rows) != len(self.keywords) or len(
            {row.requirement_id for row in rows.values()}
        ) != len(rows):
            raise ValueError("batch keyword identities must be unique")
        last: dict[str, SelectionBatchCall] = {}
        counts: Counter[str] = Counter()
        batch_rank = retry_rank = 0
        parent: SelectionBatchCall | None = None
        for call in calls:
            members = [rows.get(key) for key in call.keyword_ids]
            if any(row is None for row in members):
                raise ValueError("foreign batch keyword")
            known = [row for row in members if row is not None]
            ranks = [row.pool_rank or 0 for row in known]
            roster = [
                (row.keyword_id, row.pool_sha256, [item.concept_id for item in row.candidates])
                for row in known
            ]
            if (
                ranks != sorted(set(ranks))
                or any(not pool or not candidates for _, pool, candidates in roster)
                or len(ranks) > policy.max_keywords_per_call
                or sum(len(candidates) for _, _, candidates in roster)
                > policy.max_candidates_per_call
                or call.payload_characters > policy.max_payload_characters
                or call.batch_id
                != batch_call_id(call.form, call.user_text_sha256, call.payload_characters, roster)
            ):
                raise ValueError("batch call roster does not match its limits or digest")
            if call.form == "batch":
                if ranks[0] <= batch_rank:
                    raise ValueError("batch calls must follow spend order")
                parent, batch_rank, retry_rank = call, ranks[-1], 0
            else:
                if (
                    policy.on_invalid_reply != "split_to_single"
                    or parent is None
                    or parent.outcome != REPLY_INVALID
                    or len(ranks) != 1
                    or ranks[0] <= retry_rank
                    or call.keyword_ids[0] not in parent.keyword_ids
                ):
                    raise ValueError("a single retry needs an invalid parent in spend order")
                retry_rank = ranks[0]
            for key in call.keyword_ids:
                last[key] = call
                counts[key] += 1
        for key, row in rows.items():
            if row.calls != counts[key]:
                raise ValueError("keyword call count disagrees with batch membership")
            final_call = last.get(key)
            if final_call is None:
                if row.outcome in _PARSED_ROW_OUTCOMES or row.reply_sha256 is not None:
                    raise ValueError("a keyword without a batch call has no reply")
            elif (
                row.reply_sha256 != final_call.reply_sha256
                or row.context is None
                or row.context.user_text_sha256 != final_call.user_text_sha256
                or (
                    row.outcome not in _PARSED_ROW_OUTCOMES
                    if final_call.outcome == PARSED_BATCH_CALL
                    else row.outcome != final_call.outcome
                )
            ):
                raise ValueError("keyword reply does not match its last batch call")


class StageFailureRecord(_Model):
    """The block of a job whose stage failed or overran before it left a record."""

    label: StrictStr
    evidence_class: Literal[
        "experimental_claude_route_a",
        "experimental_local_route_a",
        "experimental_gemini_route_a",
        "experimental_openai_route_a",
    ]
    qwen_2b_evidence: StrictBool
    arm_role: StrictStr | None
    window_decision: StrictStr | None
    stage_outcome: Literal["stage_timeout", "stage_error"]

    @model_validator(mode="after")
    def validate_label(self) -> Self:
        if self.qwen_2b_evidence is not False:
            raise ValueError("a route-A record is never Qwen 2B evidence")
        has_arm = self.arm_role is not None and self.window_decision is not None
        has_none = self.arm_role is None and self.window_decision is None
        if (
            (
                self.evidence_class
                in (EVIDENCE_CLASS, EVIDENCE_CLASS_GEMINI, EVIDENCE_CLASS_OPENAI)
                and not has_arm
            )
            or (
                self.evidence_class == EVIDENCE_CLASS_OPENAI
                and self.arm_role not in OPENAI_CONCEPT_ROLES
            )
            or (self.evidence_class == EVIDENCE_CLASS_LOCAL and not has_none)
            or (
                self.evidence_class == EVIDENCE_CLASS_GEMINI
                and self.arm_role not in GEMINI_CONCEPT_STAGES
            )
        ):
            raise ValueError("a failure block names an arm exactly when its provider is metered")
        return self


RECORD_KEYS: Final = frozenset(ConceptSelectionRecord.model_fields)
KEYWORD_KEYS: Final = frozenset(KeywordRecord.model_fields)
CANDIDATE_KEYS: Final = frozenset(CandidateRecord.model_fields)


def parse_record(document: Mapping[str, Any]) -> ConceptSelectionRecord | StageFailureRecord:
    """The validated block (either shape); raises ``pydantic.ValidationError`` on any deviation."""

    if "keywords" in document:
        return ConceptSelectionRecord.model_validate(dict(document))
    return StageFailureRecord.model_validate(dict(document))


def selection_record_sha256(document: Mapping[str, Any]) -> str:
    data = json.dumps(dict(document), sort_keys=True, separators=(",", ":"), allow_nan=False)
    return hashlib.sha256(data.encode("utf-8")).hexdigest()


def assets_outside_pick(record: ConceptSelectionRecord) -> dict[str, tuple[str, ...]]:
    """Per requirement id, the bound assets that are not assets of the keyword's picked concept.

    Empty when the invariant holds; a keyword that is not ``picked`` has no bound assets, so a
    non-empty ``bound_assets`` there is also reported (the schema refuses it first).
    """

    outside: dict[str, tuple[str, ...]] = {}
    for row in record.keywords:
        allowed = (
            {asset for candidate in row.candidates for asset in candidate.asset_ids}
            if row.outcome == PICKED
            else set()
        )
        stray = tuple(asset for asset in row.bound_assets if asset not in allowed)
        if stray:
            outside[row.requirement_id] = stray
    return outside


__all__ = [
    "BINDING_REFUSED",
    "BUDGET_EXHAUSTED",
    "CANDIDATE_KEYS",
    "CLAUDE_ERROR",
    "CLAUDE_REFUSAL",
    "CLAUDE_TIMEOUT",
    "CLOUD_NOT_ALLOWED",
    "CONTEXT_MODES",
    "CONTEXT_NONE",
    "CONTEXT_NOT_REQUESTED",
    "CONTEXT_SENT",
    "CONTEXT_SENTENCE",
    "CONTEXT_STATUSES",
    "CONTEXT_UNAVAILABLE",
    "CONTEXT_UNAVAILABLE_KEYWORD_ONLY",
    "CURRENT_RECORD_VERSION",
    "EVIDENCE_CLASS",
    "EVIDENCE_CLASS_GEMINI",
    "EVIDENCE_CLASS_LOCAL",
    "GEMINI_CONCEPT_STAGE",
    "JOB_CAP",
    "JOB_NOT_REGISTERED",
    "KEYWORD_KEYS",
    "LEDGER_REFUSED",
    "LOCAL_VLM_STAGES",
    "MAX_RECORD_ASSETS",
    "MAX_RECORD_ROWS",
    "MAX_RECORD_TEXT",
    "MISSING_CONTEXT_POLICIES",
    "MISSING_KEYWORD_ONLY",
    "MISSING_SKIP",
    "MODEL_UNVERIFIED",
    "NOT_ATTEMPTED",
    "NO_REFERENCE_BOUND",
    "ORDER_PLANNER",
    "ORDER_POLICIES",
    "ORDER_SCORE",
    "OUTCOMES",
    "PICKED",
    "PICKED_NONE",
    "PICK_AMBIGUOUS",
    "POOL_EMPTY",
    "POOL_FAILED",
    "POOL_TOO_LARGE",
    "POOL_UNAVAILABLE",
    "PROVIDERS",
    "PROVIDER_CLAUDE",
    "PROVIDER_ERROR",
    "PROVIDER_GEMINI",
    "PROVIDER_LOCAL",
    "PROVIDER_TIMEOUT",
    "RECORD_KEYS",
    "RECORD_VERSION_1",
    "RECORD_VERSION_2",
    "RECORD_VERSION_3",
    "RECORD_VERSION_4",
    "REPLY_FAILURE_CODES",
    "REPLY_INVALID",
    "REPLY_PARSER_CODES",
    "REPLY_PROVIDER_CODES",
    "REPLY_SCHEMA_FIELDS",
    "REPLY_UNCLASSIFIED",
    "RESUMED_JOB",
    "ROUTE_GEMINI_CLOUD",
    "ROUTE_LOCAL",
    "ROUTE_PRIMARY_CLOUD",
    "SETUP_REFUSED",
    "STAGE_ERROR",
    "STAGE_OUTCOMES",
    "STAGE_OVERRUN",
    "STAGE_TIMEOUT",
    "USD_BUDGET_EXHAUSTED",
    "WINDOW_EXHAUSTED",
    "CandidateRecord",
    "ConceptSelectionRecord",
    "ContextRecord",
    "KeywordRecord",
    "ReplyFailureRecord",
    "StageFailureRecord",
    "assets_outside_pick",
    "evidence_class_of",
    "parse_record",
    "record_version_of",
    "route_of",
]
