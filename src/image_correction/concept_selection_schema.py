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
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Annotated, Any, Final, Literal, Self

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

# Protocol-bound: the evidence class written to the job record; the arm is never Qwen evidence.
EVIDENCE_CLASS: Final = "experimental_claude_route_a"
ROUTE_PRIMARY_CLOUD: Final = "primary_cloud"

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
WINDOW_EXHAUSTED: Final = "window_exhausted"
BUDGET_EXHAUSTED: Final = "budget_exhausted"
USD_BUDGET_EXHAUSTED: Final = "usd_budget_exhausted"
CLAUDE_ERROR: Final = "claude_error"
CLAUDE_TIMEOUT: Final = "claude_timeout"
CLAUDE_REFUSAL: Final = "claude_refusal"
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
    WINDOW_EXHAUSTED,
    BUDGET_EXHAUSTED,
    USD_BUDGET_EXHAUSTED,
    CLAUDE_ERROR,
    CLAUDE_TIMEOUT,
    CLAUDE_REFUSAL,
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
)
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
    model_config = ConfigDict(extra="forbid", frozen=True, hide_input_in_errors=True)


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

    @model_validator(mode="after")
    def validate_row(self) -> Self:
        if self.outcome not in OUTCOMES:
            raise ValueError("unknown outcome code")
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
    evidence_class: Literal["experimental_claude_route_a"]
    qwen_2b_evidence: Literal[False]
    route: Literal["primary_cloud"]
    provider_id: StrictStr
    model_id: StrictStr
    arm_id: StrictStr
    window_decision: StrictStr
    arm_role: StrictStr
    prompt_id: StrictStr
    prompt_sha256: StrictStr
    parser_version: StrictStr
    pick_relations: list[StrictStr]
    pool_contract: StrictStr
    max_calls_per_job: Annotated[StrictInt, Field(ge=1)]
    calls_dispatched: Annotated[StrictInt, Field(ge=0)]
    calls_ok: Annotated[StrictInt, Field(ge=0)]
    ledger_calls: Annotated[StrictInt, Field(ge=0)] | None
    keywords: Annotated[list[KeywordRecord], Field(max_length=MAX_RECORD_ROWS)]
    refusal: StrictStr | None = None
    stage_outcome: Literal["stage_timeout", "stage_error"] | None = None

    @model_validator(mode="after")
    def validate_calls(self) -> Self:
        if self.calls_ok > self.calls_dispatched:
            raise ValueError("calls_ok cannot exceed calls_dispatched")
        if self.refusal is not None and self.refusal not in OUTCOMES:
            raise ValueError("unknown refusal code")
        return self


class StageFailureRecord(_Model):
    """The block of a job whose stage failed or overran before it left a record."""

    label: StrictStr
    evidence_class: Literal["experimental_claude_route_a"]
    qwen_2b_evidence: StrictBool
    arm_role: StrictStr
    window_decision: StrictStr
    stage_outcome: Literal["stage_timeout", "stage_error"]

    @model_validator(mode="after")
    def validate_label(self) -> Self:
        if self.qwen_2b_evidence is not False:
            raise ValueError("a route-A record is never Qwen 2B evidence")
        return self


RECORD_KEYS: Final = frozenset(ConceptSelectionRecord.model_fields)
KEYWORD_KEYS: Final = frozenset(KeywordRecord.model_fields)
CANDIDATE_KEYS: Final = frozenset(CandidateRecord.model_fields)


def parse_record(document: Mapping[str, Any]) -> ConceptSelectionRecord | StageFailureRecord:
    """The validated block (either shape); raises ``pydantic.ValidationError`` on any deviation."""

    if "keywords" in document:
        return ConceptSelectionRecord.model_validate(dict(document))
    return StageFailureRecord.model_validate(dict(document))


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
    "EVIDENCE_CLASS",
    "JOB_CAP",
    "JOB_NOT_REGISTERED",
    "KEYWORD_KEYS",
    "LEDGER_REFUSED",
    "MAX_RECORD_ASSETS",
    "MAX_RECORD_ROWS",
    "MAX_RECORD_TEXT",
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
    "RECORD_KEYS",
    "REPLY_INVALID",
    "RESUMED_JOB",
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
    "KeywordRecord",
    "StageFailureRecord",
    "assets_outside_pick",
    "parse_record",
]
