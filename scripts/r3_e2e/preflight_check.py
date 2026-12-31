"""One-job input gate: read one finished job's records and fail before a full run is spent.

The gate reads `job.json` and `terminal.json` of one job directory, the arm files above it
(`vlm-arm.json`, `environment.json`), the loaded runtime profile and, only when an asset was
dropped, a scratch copy of the knowledge store. It prints a JSON verdict and exits 1 on FAIL
(2 when the gate itself cannot run). The live store is never opened (its database bytes are
copied to a scratch directory below `<repo>/.tmp/`, because `KnowledgeStore` writes when it
opens), and the job directory and the profile are never written.

Invariant (an allowlist, not a denylist): a check PASSES only when its premise is positively
proven from the record. Anything unknown, missing or unclassified is a FAIL with a named reason
code: a missing or renamed field, an unknown job kind, a drop outcome that is not in
`DROP_OUTCOMES`, an asset the store does not hold, a concept count where an asset count is
needed, a verifier call the record cannot attribute.

Checks (R-261, R-225, decisions 420, 430, 236):

- references: every dropped asset is either a deliberate drop whose reason the record proves, or
  an asset the store proves unusable; a usable one that was dropped is a loss, whether or not
  another reference was sent. With the profile's `generation_pipeline.retrieval.mode` `auto`, a
  job that ends with no sent reference also FAILs `references_zero` unless the record proves a
  reason listed in `zero_reference_allowed_reasons` (S25: references 0 = pipeline bug).
- prompt: the generator prompt equals the original without an allowlisted reason. A `fallback`
  rewrite passes only with an allowlisted reason, the `enhancement_unavailable` cap, no enhanced
  prompt, and a generator prompt proven to be the original or the original plus the roster the
  runtime recorded (`lineage.roster`, recomputed here, original text from the arm's plan copy).
- verifier: the recorded verifier route differs from the profile, or it recorded no call; a
  cloud verifier also needs the profile's own window (`arm_id`, `window_decision`), no refusal and
  a ledger count that covers its reports; the run profile digest must be the given profile.
- arm_window: with a primary VLM arm declared, the generation job is in the arm's job manifest
  (edit jobs are not run under the 439 window and fail closed unless configured not applicable).
- route_a: when the profile declares `retrieval.concept_selection`, `record.concept_selection`
  exists, parses against the W2 schema (`concept_selection_schema.parse_record`), equals the
  profile and this build's parser and pool contract, sits in the arm's window, counts no fewer
  calls than its rows and the ledger show (and `calls_ok` between its replies and the ledger),
  carries only the configured accepted outcomes, proves each outcome by its relations under the
  profile's pick set, picks inside its pool, binds only assets of the pick that were sent, and
  binds at least `route_a_min_bound_keywords` keywords. With the stage off the block must be
  absent and the check is `not_applicable`; so is an edit job (route A is a generation stage).

A check that meets a record shape it did not anticipate (a `TypeError` or `ValueError`) is a FAIL
`record_unreadable` for that check, never a traceback; only a `ToolError` ends the run (exit 2).
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import shutil
import sys
import tempfile
from collections import Counter
from collections.abc import Callable, Collection, Iterator, Mapping, Sequence
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from types import MappingProxyType
from typing import TYPE_CHECKING, Any, Final, Literal

import yaml
from pydantic import Field, StrictBool, StrictInt, StrictStr, ValidationError, field_validator

from image_correction.call_limits import record_limit
from image_correction.claude_arm_manifest import load_arm_job_manifest
from image_correction.claude_capabilities import ClaudeSetupError
from image_correction.claude_settings import ArmLimits
from image_correction.claude_visual_transport import claude_evaluation_verification_id
from image_correction.concept_pool_contracts import (
    CONCEPT_POOL_CONTRACT_VERSION,
    configured_pool_version,
)
from image_correction.concept_selection_prompts import (
    BATCH_PARSER_VERSION,
    PARSER_VERSION,
    RELATIONS,
)
from image_correction.concept_selection_schema import (
    BATCH_RECORD_DIGEST,
    CONTEXT_NONE,
    CONTEXT_SENT,
    CONTEXT_SENTENCE,
    CONTEXT_UNAVAILABLE,
    CONTEXT_UNAVAILABLE_KEYWORD_ONLY,
    JOB_CAP,
    MISSING_KEYWORD_ONLY,
    MISSING_SKIP,
    ORDER_PLANNER,
    ORDER_SCORE,
    OUTCOMES,
    PICK_AMBIGUOUS,
    PICKED,
    PICKED_NONE,
    POOL_EMPTY,
    PROVIDER_CLAUDE,
    PROVIDER_GEMINI,
    RECORD_VERSION_2,
    RECORD_VERSION_3,
    RECORD_VERSION_4,
    RECORD_VERSION_6,
    ConceptSelectionRecord,
    KeywordRecord,
    SelectionBatchPolicy,
    StageFailureRecord,
    assets_outside_pick,
    parse_record,
    selection_record_sha256,
)
from image_correction.config import (
    REFERENCES_TRANSFER_READER_OFF,
    GenerationOutputSizeSettings,
    GenerationReferenceSendSettings,
    load_runtime_settings,
    references_without_store_reader,
)
from image_correction.e2e_job_evidence import (
    KIND_EDIT,
    KIND_GENERATION,
    KIND_UNKNOWN,
    PLAN_FILE,
    EvidenceError,
    kind_markers,
    plan_kind,
)
from image_correction.gemini_vlm_manifest import load_gemini_job_manifest
from image_correction.gemini_vlm_settings import GeminiVlmError
from image_correction.generation_acceptance import candidate_request_id
from image_correction.generation_output_size import (
    output_size_problem,
    output_size_profile_problem,
)
from image_correction.generation_pipeline import (
    CAP_ENHANCEMENT_UNAVAILABLE,
    GenerationPipelineError,
    recorded_prompt_texts,
)
from image_correction.generation_prompt_composition import (
    ROSTER_LINEAGE_KEY,
    RosterBasisError,
    compose_prompt,
    recompute_roster,
)
from image_correction.generation_reference_send import reference_send_problem
from image_correction.generation_reference_verification import VERDICTS as REFILL_VERDICTS
from image_correction.generation_references import reference_trim_problem
from image_correction.knowledge_contracts import (
    AssertionPayload,
    AssetPayload,
    KnowledgeLifecycleState,
    ReviewState,
    RightsPolicyPayload,
)
from image_correction.knowledge_store import (
    KnowledgeStore,
    KnowledgeStoreError,
    KnowledgeStoreLimits,
)
from image_correction.paths import ProjectPathError
from image_correction.prompt_enhancement import (
    UNTRUSTED_LEDGER_KEY,
    UNTRUSTED_LEDGER_REWRITE_ACCEPTED,
    untrusted_ledger_rewrite_accepted,
)
from image_correction.references import AssertionStatus, RightsAction, RightsDecision
from image_correction.route_a_context import ContextFailure, recompute_context
from image_correction.vlm_provider_ids import PROVIDER_OPENAI, stored_provider_id

if TYPE_CHECKING or __package__:
    from .list_zero_reference_jobs import (
        KNOWN_ZERO_REASONS,
        REASON_NO_CONCEPT,
        zero_reference_reason,
    )
    from .resolution_check import ResolutionRefusal, regular_object
    from .tool_config import StrictModel, ToolError, project_path, read_bounded, strict_json
else:
    from list_zero_reference_jobs import (
        KNOWN_ZERO_REASONS,
        REASON_NO_CONCEPT,
        zero_reference_reason,
    )
    from resolution_check import ResolutionRefusal, regular_object
    from tool_config import StrictModel, ToolError, project_path, read_bounded, strict_json

# Protocol-bound: the check names and the verdict labels printed in the JSON verdict.
CHECKS: Final = ("references", "prompt", "verifier", "arm_window", "route_a")
# Protocol-bound: process exit codes (0 pass, 1 fail, 2 the gate could not run).
EXIT_PASS: Final = 0
EXIT_FAIL: Final = 1
EXIT_UNUSABLE: Final = 2
# Protocol-bound: record file names written by the window runner (`run_generation_e2e.py`).
JOB_FILE: Final = "job.json"
TERMINAL_FILE: Final = "terminal.json"
# Protocol-bound: stage name the generation pipeline writes into `record.timeline`.
VERIFICATION_STAGE: Final = "verification"
# Protocol-bound: arm-file role name and the `enhancement_status` token of an accepted rewrite
# (`prompt_enhancement.py`).
VERIFICATION_ROLE: Final = "verification"
ACCEPTED_STATUS: Final = "accepted"
FALLBACK_STATUS: Final = "fallback"
# Protocol-bound: the Claude verifier provider id (`VerificationSettings.provider_id`). A
# verifier of this provider is billed through the ledger, so its calls need an attributed count.
# Records written before the rename (decision 456) spell it `claude-api`; they are read through
# `stored_provider_id`, so both spellings name this provider.
CLAUDE_VERIFIER: Final = PROVIDER_CLAUDE
# Protocol-bound: the route-A record versions that carry the ordering and context fields (decision
# 446); version 3 (decision 456) only renames the provider ids and version 4 (decisions 454, 456)
# adds the Gemini provider.
CONTEXT_RECORD_VERSIONS: Final = (
    RECORD_VERSION_2,
    RECORD_VERSION_3,
    RECORD_VERSION_4,
    RECORD_VERSION_6,
)
# Protocol-bound: scratch files of the knowledge store copy (SQLite database, WAL, shared memory).
STORE_DATABASE: Final = "knowledge.sqlite3"
STORE_BLOBS: Final = "blobs"
STORE_SIDE_SUFFIXES: Final = ("-wal", "-shm")
# Safety-bound: the only place the gate may write, below the repository's ignored `.tmp/`.
SCRATCH_AREA: Final = Path(".tmp")
# Protocol-bound parser limits: the YAML files read here (preflight config, profile digest).
CONFIG_READ_LIMIT: Final = 1 << 20
PROFILE_READ_LIMIT: Final = 1 << 24
# Protocol-bound: a SHA-256 digest as the pipeline writes it.
HASH_PATTERN: Final = re.compile(r"^[0-9a-f]{64}$")
# Protocol-bound: `generation_pipeline.py` (`_execute`) writes the route of the generator into the
# record key `generator_route`.
CLOUD_ROUTE: Final = "cloud"
# Protocol-bound: `retrieval.status` values of a frozen bundle (`GenerationReferenceBundle.status`)
# and the other values the pipeline writes (`generation_pipeline.py`: the `retrieval` record key in
# `_execute`, `_generate_without_planner` and `_retrieve`).
RETRIEVED_STATUSES: Final = frozenset({"references", "text_only"})
NOT_RUN_STATUSES: Final = frozenset({"off", "unavailable"})
# Every status of a retrieval stage that holds no bundle: nothing was retrieved, so nothing sent.
NOT_RETRIEVED_STATUSES: Final = NOT_RUN_STATUSES | {"skipped"}
# Protocol-bound: the value of `generation_pipeline.retrieval.mode` that turns references on
# (`GenerationRetrievalSettings.mode`); the other value is `off`.
RETRIEVAL_AUTO: Final = "auto"
# Protocol-bound: the job kinds and their positive markers (`run_generation_e2e.py:920` writes
# `deliverable_kind`; the correction job table writes `candidate_review_mode`).
# Protocol-bound: the verifier block T3 writes into the job record (PM contract, fix round 1;
# the path is configured, the keys are fixed) and its two routes.
VERIFIER_KEYS: Final = (
    "provider_id",
    "model_id",
    "route",
    "calls_dispatched",
    "calls_ok",
    "arm_id",
    "window_decision",
)
ROUTE_LOCAL: Final = "local"
ROUTE_PRIMARY_CLOUD: Final = "primary_cloud"
ROUTE_NAMED_CLAUDE: Final = "named_claude"
VERIFIER_ROUTES: Final = (ROUTE_LOCAL, ROUTE_PRIMARY_CLOUD, ROUTE_NAMED_CLAUDE)
# Protocol-bound: the arm job manifest names a job by `(mode, original prompt digest)`
# (`claude_arm_manifest.ARM_JOB_MODES`); a generation job is registered as `generate`. Edit jobs
# are not run under the 439 window, so no edit mode is mapped (fail closed unless the preflight
# config lists `arm_window` as not applicable on edit records).
ARM_MODES: Final[Mapping[str, str]] = MappingProxyType({KIND_GENERATION: "generate"})
# Protocol-bound: the allocation outcome and the record block `generation_pipeline.py` writes when
# the frozen bundle's age limit ends before the job's horizon.
TTL_OUTCOME: Final = "dropped_bundle_ttl_insufficient"
TTL_KEYS: Final = frozenset({"bundle_expires_at", "horizon"})
# Protocol-bound: the job-record key of the route-A block (`generation_pipeline.py`
# `_retrieve_with_route_a`); its schema is `image_correction.concept_selection_schema`.
CONCEPT_SELECTION_KEY: Final = "concept_selection"
# Protocol-bound: the outcomes that called the model and so left a reply digest.
CALLED_OUTCOMES: Final = (PICKED, PICKED_NONE, PICK_AMBIGUOUS)

LOSS: Final = "loss"
DELIBERATE: Final = "deliberate"

# Protocol-bound: the allocation outcomes the reference verification writes (`AllocationOutcome`).
VERIFIER_DROP_OUTCOMES: Final = frozenset(
    {"dropped_reference_conflict", "dropped_reference_off_concept"}
)

# Protocol-bound: every non-`sent` allocation outcome of `generation_references.py` (the
# `AllocationOutcome` literal) with its class. `loss` always FAILs unless the store
# proves the asset unusable; `deliberate` is allowed only with its recorded reason
# (`DELIBERATE_PROOFS`). An outcome that is not here FAILs `drop_outcome_unknown`; a test pins
# the table to `AllocationOutcome`. Sources are cited in
# `tasks/archive/closed-20261231/R3_RUN_PREFLIGHT_TASK.md`. Decision 357 (variants):
# `dropped_variant_not_selected` is deliberate (another variant of the keyword was chosen, proven by
# `record.retrieval.variants`); `dropped_variant_ambiguous` is a loss (no variant could be chosen,
# so the keyword sent nothing).
DROP_OUTCOMES: Final[Mapping[str, str]] = MappingProxyType(
    {
        "dropped_by_cap": DELIBERATE,
        "dropped_by_keyword_limit": DELIBERATE,
        "dropped_cloud_destination": DELIBERATE,
        "dropped_reference_conflict": DELIBERATE,
        "dropped_reference_off_concept": DELIBERATE,
        "dropped_concept_excluded": DELIBERATE,
        "dropped_variant_not_selected": DELIBERATE,
        "dropped_variant_ambiguous": LOSS,
        "dropped_generator_reference_limit": LOSS,
        "dropped_editor_reference_limit": LOSS,
        "dropped_binding_conflict": LOSS,
        "dropped_unsafe_transfer_text": LOSS,
        "dropped_subject_unresolved": LOSS,
        "dropped_description_unavailable": LOSS,
        "dropped_rights_expiring": LOSS,
        "dropped_bundle_ttl_insufficient": LOSS,
        "dropped_not_editor_input": LOSS,
        "dropped_reference_unknown": LOSS,
        "dropped_reference_unverified": LOSS,
        "dropped_concept_unclear": LOSS,
        "dropped_concept_unavailable": LOSS,
        "dropped_concept_unbound": LOSS,
        "dropped_concept_ambiguous": LOSS,
    }
)


class PreflightConfig(StrictModel):
    """Deployment choices of the gate; every field is required (a missing one is refused)."""

    # `lineage.reason` values that may leave the generator prompt equal to the original.
    allowed_prompt_reasons: tuple[StrictStr, ...]
    # `lineage.reason` values of a `fallback` rewrite whose plain (or roster-composed) prompt may
    # pass when the job is capped `enhancement_unavailable`; an empty list admits no fallback.
    allowed_fallback_reasons: tuple[StrictStr, ...]
    # Name of the driver's plan copy in an arm directory (searched like `arm_file_name`); its case
    # text, bound by hash to `original_prompt_sha256`, is the original of a composed prompt.
    plan_file_name: StrictStr = Field(pattern=r"^[A-Za-z0-9._-]+$")
    # False skips the prompt check (enhancement deliberately off in the profile).
    require_enhancement: StrictBool
    # Checks declared not applicable on edit records; any other check still runs and
    # fails closed on a missing field.
    edit_not_applicable_checks: tuple[Literal["references", "prompt", "arm_window"], ...]
    arm_file_name: StrictStr = Field(pattern=r"^[A-Za-z0-9._-]+$")
    environment_file_name: StrictStr = Field(pattern=r"^[A-Za-z0-9._-]+$")
    # Parent levels searched above the job directory for the arm files.
    arm_file_search_depth: StrictInt = Field(ge=0)
    max_record_bytes: StrictInt = Field(ge=1)
    # Keys from `job.json` down to the verifier block (`VERIFIER_KEYS`).
    job_verifier_path: tuple[StrictStr, ...] = Field(min_length=1)
    # Extra copy attempts when the store's files change while they are copied.
    store_copy_retries: StrictInt = Field(ge=0)
    # Concept (keyword) ids the pre-registered smoke job must have matched; an explicit empty
    # list expects no concept (zero retrieved concepts then pass).
    expected_concepts: tuple[StrictStr, ...]
    # S25 (references 0 = pipeline bug): with the profile's retrieval on, a job that ends with no
    # sent reference passes only when the record proves one of these reasons
    # (`list_zero_reference_jobs.KNOWN_ZERO_REASONS`). An explicit empty list admits none; a
    # skipped retrieval is never admitted.
    zero_reference_allowed_reasons: tuple[StrictStr, ...]
    # Keyword outcomes of the route-A block that may pass (`concept_selection_schema.OUTCOMES`);
    # any other outcome (service down, timeout, refusal, cap, stage failure) FAILs the run.
    route_a_accepted_outcomes: tuple[StrictStr, ...]
    # Route A on: at least this many keywords must carry bound assets (0 disables the floor).
    route_a_min_bound_keywords: StrictInt = Field(ge=0)
    # Relative to the repository root, and must stay below `.tmp/`.
    scratch_dir: StrictStr

    @field_validator("allowed_fallback_reasons")
    @classmethod
    def _fallback_reasons_are_distinct_and_named(cls, value: tuple[str, ...]) -> tuple[str, ...]:
        if any(not item.strip() for item in value) or len(set(value)) != len(value):
            raise ValueError("allowed_fallback_reasons needs distinct, non-empty reasons")
        return value

    @field_validator("expected_concepts")
    @classmethod
    def _concept_ids_are_distinct_and_named(cls, value: tuple[str, ...]) -> tuple[str, ...]:
        if any(not item.strip() for item in value) or len(set(value)) != len(value):
            raise ValueError("expected_concepts needs distinct, non-empty ids")
        return value

    @field_validator("zero_reference_allowed_reasons")
    @classmethod
    def _zero_reasons_are_distinct_and_known(cls, value: tuple[str, ...]) -> tuple[str, ...]:
        if len(set(value)) != len(value) or not set(value) <= set(KNOWN_ZERO_REASONS):
            raise ValueError("zero_reference_allowed_reasons needs distinct, known reason codes")
        return value

    @field_validator("route_a_accepted_outcomes")
    @classmethod
    def _outcomes_are_distinct_and_known(cls, value: tuple[str, ...]) -> tuple[str, ...]:
        if len(set(value)) != len(value) or not set(value) <= set(OUTCOMES):
            raise ValueError("route_a_accepted_outcomes needs distinct, known outcome codes")
        return value


@dataclass(frozen=True, slots=True)
class Finding:
    check: str
    code: str
    detail: dict[str, Any] = field(default_factory=dict)

    def as_json(self) -> dict[str, Any]:
        return {"check": self.check, "code": self.code, "detail": self.detail}


class _CheckError(Exception):
    """Raised inside a check to stop it with one reason code."""

    def __init__(self, code: str, **detail: Any) -> None:
        super().__init__(code)
        self.code = code
        self.detail = detail


class _NotApplicableError(Exception):
    """Raised inside a check that the record proves does not apply (a positive reason)."""

    def __init__(self, **detail: Any) -> None:
        super().__init__("not_applicable")
        self.detail = detail


class StoreCopyUnstableError(Exception):
    """The store's files kept changing while they were copied; no consistent copy exists."""


@dataclass(frozen=True, slots=True)
class ArmView:
    """The primary VLM arm window a profile declares and the jobs its manifest registers."""

    arm_id: str
    authorizing_decision: str
    jobs: frozenset[tuple[str, str]]


@dataclass(frozen=True, slots=True)
class RouteAProfile:
    """The route-A stage a profile declares (`generation_pipeline.retrieval.concept_selection`)."""

    label: str
    provider_id: str
    model_id: str
    # Decision 450: the arm values belong to the claude provider; a local profile has none
    # (``None``) and names the VLM role that served the calls instead.
    arm_role: str | None
    window_key: str | None
    prompt_id: str
    prompt_sha256: str
    pick_relations: tuple[str, ...]
    # The record's value: the integer cap, or ``unlimited`` for a ``null`` profile cap.
    max_calls_per_job: int | str
    # Decision 446: how the profile orders the cap's spend and which sentence it sends.
    order_policy: str
    context_mode: str
    context_max_characters: int
    missing_context: str
    pool_concurrency: int
    reply_excerpt_bytes: int
    vlm_stage: str | None = None
    batch: SelectionBatchPolicy | None = None
    openai_arm_id: str | None = None
    pool_contract: str = CONCEPT_POOL_CONTRACT_VERSION


@dataclass(frozen=True, slots=True)
class ProfileView:
    """What the gate needs from the loaded runtime profile (`None`: not declared)."""

    sha256: str
    verifier_provider: str
    verifier_model: str
    arm: ArmView | None = None
    route_a: RouteAProfile | None = None
    # The profile's `generation_pipeline.reference_send` block (`None`: not declared).
    reference_send: GenerationReferenceSendSettings | None = None
    # The profile's `generation_pipeline.output_size` block (`None`: not declared).
    output_size: GenerationOutputSizeSettings | None = None
    # The Gemini window of the profile's `gemini_vlm` block (decisions 454, 456); `None` when the
    # block is absent or off. Route A of provider `gemini` is proven against it, never `arm`.
    gemini_window: ArmView | None = None
    # `generation_pipeline.retrieval.mode` (`None`: no generation_pipeline block).
    retrieval_mode: str | None = None
    # `requirement_planner.language_fields.model_text_reader.mode` (`None`: no planner block).
    # Only `judge` yields a store reader policy; any other value drops every store reference.
    transfer_reader_mode: str | None = None
    named_verifier_window: str | None = None


@dataclass(frozen=True, slots=True)
class AssetFacts:
    """What the store says about one reference asset."""

    usable: bool
    problems: tuple[str, ...]
    rights_expires_at: str | None


@dataclass(frozen=True, slots=True)
class StoreSummary:
    """Store-wide facts: a copy with no approved asset cannot explain any drop."""

    records: int
    approved_assets: int
    complete: bool


@dataclass(frozen=True, slots=True)
class StoreFacts:
    assets: Mapping[str, AssetFacts]
    summary: StoreSummary


AssetLookup = Callable[[Sequence[str]], StoreFacts]
# Recorded-reason proof of a deliberate drop: (record, trim, asset ids dropped with it).
Proof = Callable[[Mapping[str, Any], Mapping[str, Any], frozenset[str]], bool]


def _need(source: object, *path: str) -> Any:
    """Read a nested mapping value; a missing key or a non-mapping parent fails closed."""

    current: Any = source
    walked: list[str] = []
    for key in path:
        walked.append(key)
        if not isinstance(current, Mapping) or key not in current:
            raise _CheckError("field_missing", field=".".join(walked))
        current = current[key]
    return current


def _need_type(source: object, kind: type | tuple[type, ...], *path: str) -> Any:
    value = _need(source, *path)
    if isinstance(value, bool) and kind is not bool:
        raise _CheckError("field_invalid", field=".".join(path))
    if not isinstance(value, kind):
        raise _CheckError("field_invalid", field=".".join(path))
    return value


def _need_hash(source: object, *path: str) -> str:
    value: str = _need_type(source, str, *path)
    if HASH_PATTERN.fullmatch(value) is None:
        raise _CheckError("field_invalid", field=".".join(path), problem="not_a_sha256")
    return value


def _find_path(source: object, path: Sequence[str]) -> tuple[bool, Any]:
    """Whether `path` exists below `source` and its value; a non-mapping parent is invalid."""

    current: Any = source
    for index, key in enumerate(path):
        if not isinstance(current, Mapping):
            raise _CheckError("field_invalid", field=".".join(path[:index]))
        if key not in current:
            return False, None
        current = current[key]
    return True, current


def _repeats_a_key(node: yaml.Node) -> bool:
    """Whether a YAML mapping repeats a key (the loader keeps the last) or has a complex key."""

    if isinstance(node, yaml.MappingNode):
        keys = [
            (key.tag, key.value) if isinstance(key, yaml.ScalarNode) else None
            for key, _ in node.value
        ]
        if None in keys or len(keys) != len(set(keys)):
            return True
        return any(_repeats_a_key(value) for _, value in node.value)
    if isinstance(node, yaml.SequenceNode):
        return any(_repeats_a_key(item) for item in node.value)
    return False


def load_config(path: Path) -> PreflightConfig:
    try:
        text = read_bounded(path, CONFIG_READ_LIMIT).decode("utf-8")
        tree = yaml.compose(text, Loader=yaml.SafeLoader)
        if tree is not None and _repeats_a_key(tree):
            raise ToolError("preflight_config_duplicate_key")
        data = yaml.safe_load(text)
    except (OSError, UnicodeError, yaml.YAMLError, ToolError) as error:
        raise ToolError("preflight_config_unreadable") from error
    if not isinstance(data, dict):
        raise ToolError("preflight_config_invalid")
    try:
        return PreflightConfig.model_validate(data)
    except ValueError as error:
        raise ToolError("preflight_config_invalid") from error


def _read_json(path: Path, limit: int) -> dict[str, Any]:
    try:
        data = strict_json(read_bounded(path, limit))
    except (OSError, ValueError) as error:  # ToolError is a ValueError
        raise _CheckError("record_unreadable", file=path.name) from error
    if not isinstance(data, dict):
        raise _CheckError("record_unreadable", file=path.name)
    return data


def _find_arm_file(job_dir: Path, name: str, depth: int) -> Path | None:
    directory = job_dir
    for _ in range(depth + 1):
        candidate = directory / name
        if candidate.is_file():
            return candidate
        if directory.parent == directory:
            return None
        directory = directory.parent
    return None


def _proof_cap(record: Mapping[str, Any], trim: Mapping[str, Any], assets: frozenset[str]) -> bool:
    # The configured total cap was binding: as many assets were sent as the cap allows.
    limit = trim["limit"]
    return type(limit) is int and len(trim["sent"]) >= limit


def _proof_keyword_limit(
    record: Mapping[str, Any], trim: Mapping[str, Any], assets: frozenset[str]
) -> bool:
    # An extra is recorded with this outcome only when its keyword's top was allocated
    # (`generation_references.py:903-908`). The top is then either sent or, once the reference
    # verification dropped it (decision 477, also with no refill): then nothing of that keyword is
    # sent, and the proof is that the same keyword carries a verifier drop.
    if len(trim["sent"]) >= 1:
        return True
    dropped = trim["dropped"]
    verifier_dropped = {
        item.get("keyword_id")
        for item in dropped
        if isinstance(item, Mapping) and item.get("outcome") in VERIFIER_DROP_OUTCOMES
    }
    limited = {
        item.get("keyword_id")
        for item in dropped
        if isinstance(item, Mapping)
        and item.get("outcome") == "dropped_by_keyword_limit"
        and item.get("reference_asset_id") in assets
    }
    return bool(limited) and limited <= verifier_dropped


def _proof_cloud(
    record: Mapping[str, Any], trim: Mapping[str, Any], assets: frozenset[str]
) -> bool:
    return record.get("generator_route") == CLOUD_ROUTE


def _verdict_proof(verdict: str) -> Proof:
    """The reference verification recorded at least one such verdict per dropped asset."""

    def proof(record: Mapping[str, Any], trim: Mapping[str, Any], assets: frozenset[str]) -> bool:
        verification = record.get("reference_verification")
        verdicts = verification.get("verdicts") if isinstance(verification, Mapping) else None
        if not isinstance(verdicts, Mapping):
            return False
        recorded: int = sum(1 for value in verdicts.values() if value == verdict)
        return recorded >= len(assets)

    return proof


# Protocol-bound: the `VariantReason` values after which one variant of the keyword is kept
# (`variant_selection.py`); a test pins this set to that literal minus `no_variants` and
# `AMBIGUOUS_REASONS`.
VARIANT_CHOSEN_REASONS: Final = frozenset(
    {"named", "most_references", "only_remaining", "tie_highest_ranked"}
)


def _proof_variant_chosen(
    record: Mapping[str, Any], trim: Mapping[str, Any], assets: frozenset[str]
) -> bool:
    # Each dropped asset's keyword has a recorded variant decision that kept a variant
    # (`retrieval.variants`, written only for keywords that had variants).
    retrieval = record.get("retrieval")
    rows = retrieval.get("variants") if isinstance(retrieval, Mapping) else None
    if not isinstance(rows, Mapping):
        return False
    keywords = {
        item.get("keyword_id")
        for item in trim["dropped"]
        if isinstance(item, Mapping)
        and item.get("outcome") == "dropped_variant_not_selected"
        and item.get("reference_asset_id") in assets
    }
    if not keywords:
        return False
    for keyword_id in keywords:
        row = rows.get(keyword_id)
        if not (
            isinstance(row, Mapping)
            and row.get("reason") in VARIANT_CHOSEN_REASONS
            and type(row.get("kept")) is int
            and row["kept"] >= 1
        ):
            return False
    return True


# Deliberate outcomes and the record field that proves the reason. `None`: the job record holds
# no per-concept verdict today (`merged_vlm` keeps counts only), so the reason cannot be proven.
DELIBERATE_PROOFS: Final[Mapping[str, Proof | None]] = MappingProxyType(
    {
        "dropped_by_cap": _proof_cap,
        "dropped_by_keyword_limit": _proof_keyword_limit,
        "dropped_cloud_destination": _proof_cloud,
        "dropped_reference_conflict": _verdict_proof("drop_conflict"),
        "dropped_reference_off_concept": _verdict_proof("drop_off_concept"),
        "dropped_concept_excluded": None,
        "dropped_variant_not_selected": _proof_variant_chosen,
    }
)

# One reason code per check; the first present in this order is the verdict's code and every
# group is listed in the detail.
_REFERENCE_CODE_ORDER: Final = (
    "drop_outcome_unknown",
    "asset_not_in_store",
    "drop_reason_unrecorded",
    "drop_reason_unproven",
)


def _concept_count_detail(record: Mapping[str, Any], *, job_id: object) -> dict[str, Any]:
    """Prove that no asset exists using the planner reply or the merged concept count."""

    merged = record.get("merged_vlm")
    retrieval = merged.get("retrieval") if isinstance(merged, Mapping) else None
    if not isinstance(retrieval, Mapping):
        if (
            "merged_vlm" not in record
            and zero_reference_reason(record, job_id=job_id) == REASON_NO_CONCEPT
        ):
            return {"note": "no concept matched; nothing dropped", "retrieval_concepts": 0}
        raise _CheckError("asset_count_unavailable", reason="no_merged_retrieval_record")
    concepts = _need_type(retrieval, int, "sent")
    if retrieval.get("status") != "ok":
        raise _CheckError(
            "asset_count_unavailable", reason="merged_retrieval_not_ok", concepts=concepts
        )
    if concepts > 0:
        raise _CheckError(
            "asset_count_unavailable",
            reason="only_the_concept_count_is_recorded",
            concepts=concepts,
        )
    return {"note": "no concept matched; nothing dropped", "retrieval_concepts": concepts}


def _instant(retrieval: Mapping[str, Any], key: str) -> datetime:
    value: str = _need_type(retrieval, str, "bundle_ttl", key)
    try:
        parsed = datetime.fromisoformat(value)
    except ValueError:
        raise _CheckError(
            "field_invalid", field=f"retrieval.bundle_ttl.{key}", problem="not_iso_8601"
        ) from None
    if parsed.tzinfo is None:
        raise _CheckError(
            "field_invalid", field=f"retrieval.bundle_ttl.{key}", problem="no_timezone"
        )
    return parsed


def _bundle_ttl_detail(
    retrieval: Mapping[str, Any], drops: Sequence[Mapping[str, Any]]
) -> dict[str, Any] | None:
    """The numbers behind a `dropped_bundle_ttl_insufficient` drop, proven from the record.

    The pipeline writes `retrieval.bundle_ttl` exactly when that drop exists, and the drop means
    the bundle's age limit ends at or before the job's horizon (`bundle_lapse`). A block without
    the drop, a malformed block or an expiry after the horizon is an inconsistent record; the
    drop without the block is named `unrecorded` (the record predates the block)."""

    dropped = any(item["outcome"] == TTL_OUTCOME for item in drops)
    if "bundle_ttl" not in retrieval:
        return {"status": "unrecorded"} if dropped else None
    block = retrieval["bundle_ttl"]
    if not isinstance(block, Mapping) or set(block) != TTL_KEYS:
        raise _CheckError("field_invalid", field="retrieval.bundle_ttl", problem="keys")
    if not dropped:
        raise _CheckError("field_inconsistent", field="retrieval.bundle_ttl", problem="no_ttl_drop")
    expires, horizon = _instant(retrieval, "bundle_expires_at"), _instant(retrieval, "horizon")
    if expires > horizon:
        raise _CheckError(
            "field_inconsistent", field="retrieval.bundle_ttl", problem="expiry_after_horizon"
        )
    return {
        "status": "recorded",
        "bundle_expires_at": block["bundle_expires_at"],
        "horizon": block["horizon"],
    }


def _first_sent_asset(record: Mapping[str, Any]) -> str | None:
    """The first reference a hosted generator received (a hosted route has no send plan).

    The pipeline writes `reference_trim` from the bundle AFTER the reference verification
    dropped and renumbered it (`generation_pipeline.py`, `_retrieve`), so `sent` is already the
    kept list in send order; the verdicts are keyed by the retrieved roster and must not be
    walked against it. Empty or malformed: no reference was sent."""

    retrieval = record.get("retrieval")
    trim = retrieval.get("reference_trim") if isinstance(retrieval, Mapping) else None
    sent = trim.get("sent") if isinstance(trim, Mapping) else None
    if not isinstance(sent, list) or not sent:
        return None
    return str(sent[0])


def _output_size_source_problem(
    size: Mapping[str, Any], send: object, record: Mapping[str, Any] | None = None
) -> str | None:
    """The applied size must follow the first reference the generator received.

    A self-hosted job proves it from the send record; a hosted job has none, so the first
    asset of its verified trim (roster 1 after verification) is compared instead."""

    source = size["source"]
    if source is None:
        return None
    if not isinstance(send, Mapping) or not send.get("sent"):
        if record is None or record.get("generator_route") != CLOUD_ROUTE:
            return "source_without_send_record"
        if (
            source.get("reference_asset_id") != _first_sent_asset(record)
            or source.get("verified_roster_index") != 1
            or source.get("ordinal") != 1
        ):
            return "source_is_not_the_first_sent_reference"
        return None
    first = send["sent"][0]
    if (
        source.get("reference_asset_id") != first["reference_asset_id"]
        or source.get("original_sha256") != first["original_sha256"]
        or (source.get("width"), source.get("height"))
        != (first["original_width"], first["original_height"])
        or source.get("verified_roster_index") != first["source_roster_index"]
    ):
        return "source_is_not_the_first_sent_reference"
    return None


def _refill_chain_end(
    step: Mapping[tuple[str, str], tuple[str, str]], keyword: str, asset: str, sent: set[str]
) -> str | None:
    """The sent asset a chain of steps of one keyword ends in, or None.

    Every hop but the last replaces a candidate that was dropped again (a non-`keep` verdict);
    the last hop is the sent asset and its verdict is `keep`. A `keep` hop that is not sent, a
    drop verdict on the sent asset and a cycle all end the chain unproven."""

    current, seen = asset, {asset}
    while (taken := step.get((keyword, current))) is not None:
        new, verdict = taken
        if new in seen:
            return None
        if new in sent:
            return new if verdict == "keep" else None
        if verdict == "keep":
            return None
        seen.add(new)
        current = new
    return None


def _refill_replacements(
    record: Mapping[str, Any], sent: set[str], bound: Mapping[str, Collection[str]]
) -> dict[tuple[str, str], str]:
    """(keyword, bound asset) -> the sent asset that took its place, from the refill rows.

    `bound` maps the keyword of each route-A row to its bound assets. A step counts only when it
    is `verified`, names the same keyword as the row that bound the asset and carries a known
    verdict; a step that is claimed twice (two rows for one asset, or two assets for one
    candidate) is ambiguous and counts for nothing. A malformed or absent row yields nothing, so
    the caller still fails the unexplained absence."""

    verification = record.get("reference_verification")
    rows = verification.get("refills") if isinstance(verification, Mapping) else None
    if not isinstance(rows, list):
        return {}
    steps: dict[tuple[str, str], list[tuple[str, str]]] = {}
    for row in rows:
        if not isinstance(row, Mapping) or row.get("status") != "verified":
            continue
        keyword, old = row.get("keyword_id"), row.get("replaces_asset_id")
        new, verdict = row.get("candidate_asset_id"), row.get("verdict")
        if (
            isinstance(keyword, str)
            and isinstance(old, str)
            and isinstance(new, str)
            and old != new
            and verdict in REFILL_VERDICTS
        ):
            steps.setdefault((keyword, old), []).append((new, verdict))
    claims = Counter(new for taken in steps.values() for new, _ in taken)
    step = {
        key: taken[0]
        for key, taken in steps.items()
        if len(taken) == 1 and claims[taken[0][0]] == 1
    }
    found: dict[tuple[str, str], str] = {}
    for keyword, assets in bound.items():
        for asset in assets:
            if asset not in sent:
                end = _refill_chain_end(step, keyword, asset, sent)
                if end is not None:
                    found[(keyword, asset)] = end
    return found


def check_references(
    job: Mapping[str, Any],
    terminal: Mapping[str, Any],
    lookup: AssetLookup,
    expected_concepts: Sequence[str],
    reference_send: GenerationReferenceSendSettings | None = None,
    output_size: GenerationOutputSizeSettings | None = None,
    *,
    retrieval_mode: str | None = None,
    zero_reference_allowed_reasons: Collection[str] = (),
    transfer_reader_mode: str | None = None,
) -> dict[str, Any]:
    """S25: zero references needs an allowed reason; unsafe transfer loss cannot be exempted."""

    detail = _check_references_core(
        job, terminal, lookup, expected_concepts, reference_send, output_size
    )
    sent = detail.get("references_sent")
    if retrieval_mode != RETRIEVAL_AUTO:
        return detail
    # Safety-bound: a failed receipt is a pipeline integrity loss, not a deliberate empty result.
    unsafe_transfer = any(
        isinstance(item, Mapping) and item.get("outcome") == "dropped_unsafe_transfer_text"
        for item in detail.get("dropped", ())
    )
    if unsafe_transfer and transfer_reader_mode != "judge":
        # Without a judge reader no store receipt is current, so every store reference is
        # dropped (usually `sent == 0`, so this runs before the count branch): a profile that
        # cannot keep approved references is refused with its own code, not `references_zero`.
        raise _CheckError(
            REFERENCES_TRANSFER_READER_OFF,
            transfer_reader_mode=transfer_reader_mode,
            **detail,
        )
    # Allowlist: only a positive integer count is "sent"; a missing or odd count is not.
    if type(sent) is int and sent > 0:
        return detail
    # No reason is looked up for a count that is not exactly 0, so an odd count can never pass.
    record = _need_type(job, dict, "record")
    reason = (
        zero_reference_reason(record, job_id=job.get("job_id"))
        if type(sent) is int and sent == 0
        else None
    )
    # A skipped retrieval already failed in the core; `None` here is fail-closed all the same.
    if unsafe_transfer or reason is None or reason not in zero_reference_allowed_reasons:
        raise _CheckError(
            "references_zero",
            zero_reason=reason,
            allowed_reasons=sorted(zero_reference_allowed_reasons),
            **detail,
        )
    return {**detail, "zero_reason": reason}


def _check_references_core(
    job: Mapping[str, Any],
    terminal: Mapping[str, Any],
    lookup: AssetLookup,
    expected_concepts: Sequence[str],
    reference_send: GenerationReferenceSendSettings | None = None,
    output_size: GenerationOutputSizeSettings | None = None,
) -> dict[str, Any]:
    record = _need_type(job, dict, "record")
    retrieval = _need_type(record, dict, "retrieval")
    status = _need_type(retrieval, str, "status")
    if status == "skipped":
        merged = record.get("merged_vlm")
        raise _CheckError(
            "retrieval_skipped",
            reason=retrieval.get("reason"),
            merged_vlm_failure=merged.get("failure") if isinstance(merged, Mapping) else None,
        )
    if status in NOT_RUN_STATUSES:
        raise _CheckError("retrieval_not_run", status=status, cause=retrieval.get("cause"))
    if status not in RETRIEVED_STATUSES:
        raise _CheckError("retrieval_status_unknown", status=status)
    problem = reference_trim_problem(retrieval)
    if problem is not None or "bundle_sha256" not in retrieval:
        raise _CheckError("reference_trim_invalid", problem=problem or "bundle_missing")
    trim = _need_type(retrieval, dict, "reference_trim")
    sent = list(_need_type(trim, list, "sent"))
    dropped = list(_need_type(trim, list, "dropped"))
    carried = _need_type(retrieval, int, "references")
    if carried != len(sent):
        raise _CheckError("field_inconsistent", references=carried, trim_sent=len(sent))
    if _need(terminal, "reference_trim") != trim:
        raise _CheckError("terminal_job_mismatch", field="reference_trim")
    drops = [dict(item) for item in dropped]
    detail: dict[str, Any] = {
        "status": status,
        "references_sent": len(sent),
        "dropped": drops,
    }
    # The pipeline plans every bundle sent to a self-hosted generator, so under a profile that
    # declares the block a missing record means the plan was bypassed (or the job predates it);
    # a cloud generator, or a profile without the block, has none. A record that exists must
    # bind the bundle's assets to the sent (downscaled) bytes and the reasons of the left-out.
    send = record.get("reference_send")
    if send is None:
        if sent and reference_send is not None and record.get("generator_route") != CLOUD_ROUTE:
            raise _CheckError("reference_send_absent", **detail)
        detail["reference_send"] = "absent"
    else:
        send_problem = reference_send_problem(send, sent, reference_send)
        if send_problem is None:
            send_problem = _transmitted_problem(record, send)
        if send_problem is not None:
            raise _CheckError("reference_send_invalid", problem=send_problem, **detail)
        detail["reference_send"] = {
            "sha256": send["sha256"],
            "family": send["family"],
            "transmitted": send["transmitted"],
            "sent": len(send["sent"]),
            "downscaled": sum(1 for item in send["sent"] if item["downscaled"]),
            "dropped": [
                {"reference_asset_id": item["reference_asset_id"], "reason": item["reason"]}
                for item in send["dropped"]
            ],
            "judged_against": send["judged_against"],
        }
    # R3-GEN-SIZE-REF: the size record binds its digest, the bound profile block, the fit it
    # recomputes and, once applied, the first SENT reference. The pipeline writes the record on
    # every route whenever a reference is sent, so under a profile that asks for the first
    # reference's aspect a missing record means the rule was bypassed (or the job predates it).
    size = record.get("output_size")
    if size is None:
        if sent and output_size is not None and output_size.policy == "first_reference":
            raise _CheckError("output_size_absent", **detail)
        detail["output_size"] = "absent"
    else:
        size_problem = output_size_problem(size)
        if size_problem is None and output_size is not None:
            size_problem = output_size_profile_problem(size, output_size)
        if size_problem is None:
            size_problem = _output_size_source_problem(size, send, record)
        if size_problem is not None:
            raise _CheckError("output_size_invalid", problem=size_problem, **detail)
        detail["output_size"] = {
            "sha256": size["sha256"],
            "reason": size["reason"],
            "size": size["size"],
            "aspect_ratio": size["aspect_ratio"],
        }
    # The record names a concept (keyword id) only on a dropped allocation; `sent` lists asset
    # ids alone, so a concept whose asset was sent is not provable as matched today.
    ttl = _bundle_ttl_detail(retrieval, drops)
    if ttl is not None:
        detail["bundle_ttl"] = ttl
    recorded = sorted({item["keyword_id"] for item in drops})
    unmatched = sorted(set(expected_concepts) - set(recorded))
    detail |= {"expected_concepts": list(expected_concepts), "concepts_recorded": recorded}
    if not drops:
        if unmatched:
            raise _CheckError("expected_concept_unmatched", unmatched=unmatched, **detail)
        if sent:
            return detail
        detail |= _concept_count_detail(record, job_id=job.get("job_id"))
        return detail

    sent_ids = frozenset(sent)
    problems: dict[str, list[str]] = {}
    loss_ids: set[str] = set()
    deliberate: dict[str, set[str]] = {}
    for item in drops:
        outcome, asset_id = item["outcome"], item["reference_asset_id"]
        rule = DROP_OUTCOMES.get(outcome)
        item["class"] = rule or "unknown"
        if rule is None:
            problems.setdefault("drop_outcome_unknown", []).append(asset_id)
        elif asset_id in sent_ids:
            item["note"] = "asset also sent for another keyword"
        elif rule == DELIBERATE:
            deliberate.setdefault(outcome, set()).add(asset_id)
        else:
            loss_ids.add(asset_id)
    for outcome, assets in sorted(deliberate.items()):
        proof = DELIBERATE_PROOFS.get(outcome)
        if proof is None:
            problems.setdefault("drop_reason_unrecorded", []).extend(sorted(assets))
        elif not proof(record, trim, frozenset(assets)):
            problems.setdefault("drop_reason_unproven", []).extend(sorted(assets))
    missing: list[str] = []
    if loss_ids:
        try:
            facts = lookup(sorted(loss_ids))
        except StoreCopyUnstableError as error:
            raise _CheckError("store_copy_unstable", **detail) from error
        except (KnowledgeStoreError, OSError, ValueError) as error:
            raise _CheckError("store_unreadable", error=type(error).__name__, **detail) from error
        _check_store_summary(facts.summary, detail)
        for item in drops:
            if item["reference_asset_id"] not in loss_ids:
                continue
            found = facts.assets.get(item["reference_asset_id"])
            if found is None or "asset_not_found" in found.problems:
                item["store"] = {"usable": False, "problems": ["asset_not_in_store"]}
                problems.setdefault("asset_not_in_store", []).append(item["reference_asset_id"])
                continue
            item["store"] = {
                "usable": found.usable,
                "problems": list(found.problems),
                "rights_expires_at": found.rights_expires_at,
            }
            if found.usable:
                missing.append(item["reference_asset_id"])
    detail["problem_assets"] = {code: sorted(set(ids)) for code, ids in problems.items()}
    for code in _REFERENCE_CODE_ORDER:
        if code in problems:
            raise _CheckError(code, **detail)
    if missing:
        detail["missing_asset_ids"] = sorted(set(missing))
        raise _CheckError("references_partial" if sent else "references_missing", **detail)
    if unmatched:
        raise _CheckError("expected_concept_unmatched", unmatched=unmatched, **detail)
    return detail


def _transmitted_problem(record: Mapping[str, Any], send: Mapping[str, Any]) -> str | None:
    """The plan's `transmitted` flag, which its digest leaves out, must equal the recorded
    `prompt.send_references`; the runtime writes both from the same value."""

    prompt = record.get("prompt")
    shown = prompt.get("send_references") if isinstance(prompt, Mapping) else None
    if type(shown) is not bool:
        return "send_references_unrecorded"
    if send["transmitted"] != shown:
        return "transmitted_differs_from_send_references"
    return None


def _check_store_summary(summary: StoreSummary, detail: Mapping[str, Any]) -> None:
    """A store copy that is empty or holds no approved asset cannot explain a drop."""

    facts = {"store_records": summary.records, "store_approved_assets": summary.approved_assets}
    if summary.records == 0:
        raise _CheckError("store_empty", **detail, **facts)
    if summary.approved_assets == 0:
        code = "store_has_no_approved_assets" if summary.complete else "store_scan_incomplete"
        raise _CheckError(code, **detail, **facts)


def _sha256_text(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _plan_cases(job_dir: Path | None, config: PreflightConfig) -> list[Any]:
    """The cases of the nearest plan copy (a copy of another job above it never rescues a wrong
    one)."""

    found = (
        None
        if job_dir is None
        else _find_arm_file(job_dir, config.plan_file_name, config.arm_file_search_depth)
    )
    if found is None:
        raise _CheckError("prompt_plan_unbound", reason="plan_missing")
    try:
        document = _read_json(found, config.max_record_bytes)
    except _CheckError as error:
        raise _CheckError("prompt_plan_unbound", reason="plan_unreadable") from error
    body = document.get("plan")
    cases = body.get("cases") if isinstance(body, Mapping) else None
    if not isinstance(cases, list):
        raise _CheckError("prompt_plan_unbound", reason="plan_shape")
    return cases


def _plan_original_text(job_dir: Path | None, config: PreflightConfig, original: str) -> str:
    """The plan case text whose UTF-8 SHA-256 is `original`; no match is a refusal.

    The text is hashed as stored: no Unicode, line-ending or whitespace folding."""

    for case in _plan_cases(job_dir, config):
        text = case.get("prompt") if isinstance(case, Mapping) else None
        if not isinstance(text, str):
            raise _CheckError("prompt_plan_unbound", reason="plan_shape")
        try:
            digest = _sha256_text(text)
        except UnicodeEncodeError as error:  # a lone surrogate cannot be the hashed prompt
            raise _CheckError("prompt_plan_unbound", reason="plan_shape") from error
        if digest == original:
            return text
    raise _CheckError("prompt_plan_unbound", reason="plan_prompt_not_found")


def _plan_enhanced_text(
    job_dir: Path | None, config: PreflightConfig, enhanced: str | None
) -> str | None:
    """The plan case `enhanced_prompt` whose SHA-256 is `enhanced`, or None when no artefact the
    gate reads holds it (the job record keeps only the digest and the length of that prompt)."""

    if enhanced is None:
        return None
    try:
        cases = _plan_cases(job_dir, config)
    except _CheckError:
        return None
    for case in cases:
        text = case.get("enhanced_prompt") if isinstance(case, Mapping) else None
        if not isinstance(text, str):
            continue
        try:
            if _sha256_text(text) == enhanced:
                return text
        except UnicodeEncodeError:
            continue
    return None


def _bind_roster_to_trim(
    record: Mapping[str, Any],
    sent_ids: Sequence[str],
    detail: Mapping[str, Any],
    *,
    send_references: bool,
) -> str | None:
    """The recorded roster ids equal the digest-bound `reference_trim.sent`, also when empty.

    A record with no retrieval stage binds only an empty roster; one that has it must carry a
    verifying trim, so references sent without a roster (or a roster without them) cannot pass.
    A retrieval stage that ran nothing (`skipped`, `off`, `unavailable`) holds no trim and binds
    an empty roster the same way; its status is returned so the verdict can name it (the
    references check fails that job on its own, with `retrieval_skipped` or `retrieval_not_run`).
    References the trim and send plan keep but the prompt did not send are their own code."""

    retrieval = record.get("retrieval")
    not_retrieved: str | None = None
    if retrieval is None:
        trim_sent: Any = []
    elif (
        isinstance(retrieval, Mapping)
        and isinstance(retrieval.get("status"), str)
        and retrieval["status"] in NOT_RETRIEVED_STATUSES
    ):
        not_retrieved = retrieval["status"]
        trim_sent = []
    elif (
        not isinstance(retrieval, Mapping)
        or "bundle_sha256" not in retrieval
        or reference_trim_problem(retrieval) is not None
    ):
        raise _CheckError("prompt_roster_unbound", field="reference_trim", **detail)
    else:
        trim_sent = retrieval["reference_trim"]["sent"]
    trim_sent = _send_plan_survivors(record, trim_sent, detail, send_references=send_references)
    if list(sent_ids) != trim_sent:
        if not sent_ids:
            raise _CheckError(
                "prompt_references_not_sent",
                field="reference_trim.sent",
                references_planned=len(trim_sent),
                **detail,
            )
        raise _CheckError("prompt_roster_unbound", field="reference_trim.sent", **detail)
    return not_retrieved


def _send_plan_survivors(
    record: Mapping[str, Any],
    trim_sent: Any,
    detail: Mapping[str, Any],
    *,
    send_references: bool,
) -> Any:
    """The trim's `sent` ids less the references the send plan left out, in send order.

    The runtime composes the roster from the renumbered survivors of `reference_send`, while the
    digest-bound trim still lists every retrieved reference; a record without a plan (an older
    job, a hosted generator) keeps the trim as it is. The plan must verify against the trim, and
    its `transmitted` flag (outside the plan digest) must equal `prompt.send_references`."""

    send = record.get("reference_send")
    if send is None:
        return trim_sent
    problem = reference_send_problem(send, trim_sent)
    if problem is not None:
        raise _CheckError(
            "prompt_roster_unbound", field="reference_send", problem=problem, **detail
        )
    if send["transmitted"] != send_references:
        raise _CheckError("prompt_binding_mismatch", field="reference_send.transmitted", **detail)
    kept = [item["reference_asset_id"] for item in send["sent"]]
    if [asset for asset in trim_sent if asset in kept] != kept:
        raise _CheckError("prompt_roster_unbound", field="reference_send.sent", **detail)
    return kept


def _roster_of(roster: object, detail: Mapping[str, Any]) -> tuple[tuple[str, ...], str]:
    """The sent ids and the text of a recorded roster; None (a job from before it) is empty."""

    if roster is None:
        return (), ""
    try:
        return recompute_roster(roster)
    except RosterBasisError as error:
        raise _CheckError("prompt_roster_invalid", problem=str(error), **detail) from error


def _recorded_roster(
    record: Mapping[str, Any],
    prompt: Mapping[str, Any],
    roster: object,
    detail: Mapping[str, Any],
) -> tuple[str, str | None]:
    """The roster text the generator prompt must carry, bound to what was sent.

    The second value is the status of a retrieval stage that ran nothing
    (`_bind_roster_to_trim`)."""

    sent_ids, roster_text = _roster_of(roster, detail)
    # The references were sent exactly when the prompt carries their roster.
    sent = prompt.get("send_references")
    if type(sent) is not bool or sent != bool(roster_text) or sent != bool(sent_ids):
        raise _CheckError("prompt_binding_mismatch", field="send_references", **detail)
    return roster_text, _bind_roster_to_trim(record, sent_ids, detail, send_references=sent)


def _bind_accepted_lineage(
    lineage: Mapping[str, Any], *, generator: str, enhanced: str, detail: Mapping[str, Any]
) -> None:
    """The lineage of a rewrite sent with a roster names that rewrite and that composed prompt.

    The enhancer writes all three digests whenever it accepts such a rewrite, so a missing or null
    one is refused too. Where a same-intent judge decided, its recorded verdict must be `same`."""

    for key, digest in (
        ("candidate_prompt_sha256", enhanced),
        ("enhanced_prompt_sha256", enhanced),
        ("composed_prompt_sha256", generator),
    ):
        if lineage.get(key) != digest:
            raise _CheckError("prompt_binding_mismatch", field=f"lineage.{key}", **detail)
    judge = lineage.get("same_intent")
    if UNTRUSTED_LEDGER_KEY in lineage or detail["reason"] == UNTRUSTED_LEDGER_REWRITE_ACCEPTED:
        judged_same = untrusted_ledger_rewrite_accepted(lineage)
    elif judge is not None or detail["reason"] == "same_intent_verified":
        judged_same = isinstance(judge, Mapping) and judge.get("verdict") == "same"
    else:  # accepted by a ledger comparison or as the caller's own prompt: no judge ran
        judged_same = True
    if not judged_same:
        raise _CheckError("prompt_binding_mismatch", field="lineage.same_intent", **detail)


def _check_composed_rewrite(
    record: Mapping[str, Any],
    prompt: Mapping[str, Any],
    lineage: Mapping[str, Any],
    *,
    generator: str,
    original: str,
    enhanced: str,
    detail: dict[str, Any],
    config: PreflightConfig,
) -> dict[str, Any]:
    """An accepted rewrite that is not the generator prompt itself was sent with a roster.

    Invariant: the generator prompt is exactly `compose_prompt(rewrite, roster)`, with the rewrite
    text from the job record (bound to its digest, no folding) and the recorded roster bound to
    the sent references as for a fallback. A record without that text proves nothing. The lineage
    must name the same rewrite and composed prompt: it says which text was judged."""

    if enhanced == original and detail["reason"] not in config.allowed_prompt_reasons:
        raise _CheckError("prompt_unenhanced", **detail)
    _bind_accepted_lineage(lineage, generator=generator, enhanced=enhanced, detail=detail)
    try:
        text = recorded_prompt_texts(prompt).get("enhanced_prompt_text")
    except (GenerationPipelineError, UnicodeEncodeError) as error:
        raise _CheckError(
            "prompt_binding_mismatch", field="enhanced_prompt_text", **detail
        ) from error
    if text is None:  # `prompt_text_record` is off, or the text was above its size bound
        raise _CheckError("prompt_binding_mismatch", field="enhanced_prompt_sha256", **detail)
    roster_text, _ = _recorded_roster(record, prompt, lineage.get(ROSTER_LINEAGE_KEY), detail)
    if _sha256_text(compose_prompt(text, roster_text)) != generator:
        raise _CheckError("prompt_binding_mismatch", field="generator_prompt_sha256", **detail)
    return {**detail, "outcome": "prompt_rewrite_composed"}


def _check_fallback_prompt(
    record: Mapping[str, Any],
    prompt: Mapping[str, Any],
    lineage: Mapping[str, Any],
    *,
    generator: str,
    original: str,
    enhanced: str | None,
    detail: dict[str, Any],
    config: PreflightConfig,
    job_dir: Path | None,
) -> dict[str, Any]:
    """A `fallback` rewrite passes only as the fail-closed plain or roster-composed prompt.

    Invariant: the reason is allowlisted, the job is capped `enhancement_unavailable`, no
    enhanced prompt exists, and the generator prompt is proven to be the original text or exactly
    `compose_prompt(original, roster)` with the roster recomputed from the recorded references of
    the digest-bound trim; `send_references` is a bool equal to "the roster is non-empty", and the
    roster ids equal `reference_trim.sent` even when both are empty; anything else FAILs with a
    named code."""

    if detail["reason"] not in config.allowed_fallback_reasons:
        raise _CheckError("prompt_fallback_reason_not_allowed", **detail)
    caps = _need_type(record, list, "caps")
    if not all(isinstance(item, str) for item in caps):
        raise _CheckError("field_invalid", field="caps")
    if CAP_ENHANCEMENT_UNAVAILABLE not in caps:
        raise _CheckError("prompt_fallback_cap_missing", caps=sorted(caps), **detail)
    if enhanced is not None or lineage.get("enhanced_prompt_sha256") is not None:
        raise _CheckError("prompt_fallback_enhanced_present", **detail)
    roster = lineage.get(ROSTER_LINEAGE_KEY)
    if roster is None and generator != original:
        # A job written before the roster record: only the bare original is provable.
        raise _CheckError("prompt_roster_unrecorded", **detail)
    roster_text, not_retrieved = _recorded_roster(record, prompt, roster, detail)
    if not roster_text:
        # Nothing was sent, so the generator prompt is the original and nothing else.
        if generator != original:
            raise _CheckError("prompt_binding_mismatch", field="generator_prompt_sha256", **detail)
        extra = {} if not_retrieved is None else {"retrieval_not_run": not_retrieved}
        return {**detail, **extra, "outcome": "prompt_fallback_plain"}
    text = _plan_original_text(job_dir, config, original)
    if _sha256_text(compose_prompt(text, roster_text)) != generator:
        raise _CheckError("prompt_binding_mismatch", field="generator_prompt_sha256", **detail)
    return {**detail, "outcome": "prompt_fallback_composed"}


def check_prompt(
    job: Mapping[str, Any], config: PreflightConfig, job_dir: Path | None = None
) -> dict[str, Any]:
    if not config.require_enhancement:
        return {"note": "enhancement not required by the preflight config"}
    record = _need_type(job, dict, "record")
    prompt = _need_type(record, dict, "prompt")
    generator = _need_hash(prompt, "generator_prompt_sha256")
    original = _need_hash(record, "original_prompt_sha256")
    lineage = _need_type(prompt, dict, "lineage")
    if "skipped" in lineage:
        raise _CheckError("prompt_enhancement_skipped", reason=lineage["skipped"])
    if not (
        original
        == _need_hash(record, "request", "prompt_sha256")
        == _need_hash(lineage, "original_prompt_sha256")
    ):
        raise _CheckError("prompt_binding_mismatch", field="original_prompt_sha256")
    status = _need_type(lineage, str, "enhancement_status")
    reason = _need_type(lineage, str, "reason")
    enhanced = _need(prompt, "enhanced_prompt_sha256")
    if enhanced is not None:
        enhanced = _need_hash(prompt, "enhanced_prompt_sha256")
    detail = {
        "enhancement_status": status,
        "reason": reason,
        "origin": lineage.get("origin"),
        "identical_to_original": generator == original,
    }
    if status == FALLBACK_STATUS:
        return _check_fallback_prompt(
            record,
            prompt,
            lineage,
            generator=generator,
            original=original,
            enhanced=enhanced,
            detail=detail,
            config=config,
            job_dir=job_dir,
        )
    if generator in (original, enhanced) and _roster_of(lineage.get(ROSTER_LINEAGE_KEY), detail)[1]:
        # The bare text was sent, but the record claims a roster was appended to it.
        raise _CheckError("prompt_binding_mismatch", field=ROSTER_LINEAGE_KEY, **detail)
    if generator == original:
        if status == ACCEPTED_STATUS and reason in config.allowed_prompt_reasons:
            return detail
        raise _CheckError("prompt_unenhanced", **detail)
    if status != ACCEPTED_STATUS or enhanced is None:
        raise _CheckError("prompt_binding_mismatch", field="enhanced_prompt_sha256", **detail)
    if enhanced != generator:
        return _check_composed_rewrite(
            record,
            prompt,
            lineage,
            generator=generator,
            original=original,
            enhanced=enhanced,
            detail=detail,
            config=config,
        )
    return detail


def _checked_block(block: object, where: str) -> Mapping[str, Any]:
    """The T3 verifier block with every key typed and the keys consistent with each other.

    The seven common keys come from `VerifierJobRecord.as_record`. A primary arm adds
    `ledger_calls` and names its arm and decision. Named evaluation adds its reader window
    and candidate call IDs. Any refused job may record its refusal code."""

    if not isinstance(block, Mapping) or not set(VERIFIER_KEYS) <= set(block):
        raise _CheckError("field_invalid", field=where, required=list(VERIFIER_KEYS))
    provider = _need_type(block, str, "provider_id")
    _need_type(block, str, "model_id")
    route = _need_type(block, str, "route")
    if route not in VERIFIER_ROUTES:
        raise _CheckError("field_invalid", field=f"{where}.route", route=route)
    dispatched = _need_type(block, int, "calls_dispatched")
    ok = _need_type(block, int, "calls_ok")
    if dispatched < 0 or ok < 0:
        raise _CheckError("field_invalid", field=f"{where}.calls")
    if ok > dispatched:
        raise _CheckError(
            "field_inconsistent", field=f"{where}.calls_ok", calls_ok=ok, dispatched=dispatched
        )
    # The cloud route is the Claude verifier and only that one (`CLAUDE_VERIFIER`).
    if (route != ROUTE_LOCAL) != (stored_provider_id(provider) == CLAUDE_VERIFIER):
        raise _CheckError(
            "field_inconsistent", field=f"{where}.route", route=route, provider=provider
        )
    if route != ROUTE_NAMED_CLAUDE and ("reader_window" in block or "evaluation_call_ids" in block):
        raise _CheckError("field_inconsistent", field=f"{where}.reader_window")
    if route in (ROUTE_LOCAL, ROUTE_NAMED_CLAUDE):
        if (block["arm_id"], block["window_decision"]) != (None, None):
            raise _CheckError("field_inconsistent", field=f"{where}.arm_id", route=route)
        if route == ROUTE_NAMED_CLAUDE:
            if not _need_type(block, str, "reader_window") or "ledger_calls" in block:
                raise _CheckError("field_invalid", field=f"{where}.reader_window")
            ids = _need_type(block, list, "evaluation_call_ids")
            if (
                any(
                    not isinstance(item, str)
                    or not item.startswith("claude-verify:")
                    or not _is_hash(item.removeprefix("claude-verify:"))
                    for item in ids
                )
                or len(set(ids)) != len(ids)
                or not ok <= len(ids) <= dispatched
            ):
                raise _CheckError("field_invalid", field=f"{where}.evaluation_call_ids")
        return block
    for name in ("arm_id", "window_decision"):
        if not _need_type(block, str, name):
            raise _CheckError("field_invalid", field=f"{where}.{name}")
    refusal = block.get("refusal")
    if refusal is not None and (not isinstance(refusal, str) or not refusal):
        raise _CheckError("field_invalid", field=f"{where}.refusal")
    return block


def _bind_run_profile(env_file: Path, config: PreflightConfig, profile: ProfileView) -> None:
    environment = _read_json(env_file, config.max_record_bytes)
    run_profile = _need_hash(environment, "config_file_sha256")
    if run_profile != profile.sha256:
        raise _CheckError("profile_not_the_run_profile", run=run_profile, given=profile.sha256)


def _recorded_identity(
    job: Mapping[str, Any], job_dir: Path, config: PreflightConfig, profile: ProfileView
) -> tuple[dict[str, str], Mapping[str, Any] | None, str]:
    """The verifier route the run recorded, the job's verifier block (if any) and its source.

    A verifier block in `job.json` wins; otherwise the arm files above the job directory name the
    route (and carry no attributed call count). Both paths bind the run's profile digest
    (`environment.json`) to the profile the gate was given."""

    arm_file = _find_arm_file(job_dir, config.arm_file_name, config.arm_file_search_depth)
    env_file = _find_arm_file(job_dir, config.environment_file_name, config.arm_file_search_depth)
    present, raw = _find_path(job, config.job_verifier_path)
    if present:
        block = _checked_block(raw, ".".join(config.job_verifier_path))
        if env_file is None:
            raise _CheckError("verifier_identity_unrecorded", missing=config.environment_file_name)
        _bind_run_profile(env_file, config, profile)
        return (
            {"provider": _current_provider(block["provider_id"]), "model": block["model_id"]},
            block,
            "job_record",
        )
    if arm_file is None:
        raise _CheckError("verifier_identity_unrecorded", missing=config.arm_file_name)
    if env_file is None:
        raise _CheckError("verifier_identity_unrecorded", missing=config.environment_file_name)
    arm = _read_json(arm_file, config.max_record_bytes)
    _bind_run_profile(env_file, config, profile)
    roles = [
        role
        for role in _need_type(arm, list, "roles")
        if isinstance(role, Mapping) and role.get("role") == VERIFICATION_ROLE
    ]
    if len(roles) != 1:
        raise _CheckError("verifier_identity_unrecorded", roles_found=len(roles))
    recorded = {
        "provider": _current_provider(_need_type(roles[0], str, "provider")),
        "model": _need_type(roles[0], str, "model"),
    }
    return recorded, None, "arm_file"


def _current_provider(recorded: str) -> str:
    """A recorded provider id read as the current id (a pre-rename record keeps its old spelling
    on disk); an id the vocabulary does not know stays as written and fails the comparison."""

    return stored_provider_id(recorded) or recorded


def _check_cloud_block(
    block: Mapping[str, Any], produced: int, profile: ProfileView, detail: dict[str, Any]
) -> None:
    """A cloud verifier is billed: a refused job, a foreign window or a miscount fails."""

    refusal = block.get("refusal")
    if refusal is not None:
        raise _CheckError("verifier_refused", refusal=refusal, **detail)
    arm = profile.arm
    if arm is None:
        raise _CheckError("window_mismatch", reason="profile_declares_no_arm", **detail)
    if (block["arm_id"], block["window_decision"]) != (arm.arm_id, arm.authorizing_decision):
        raise _CheckError(
            "window_mismatch",
            expected={"arm_id": arm.arm_id, "window_decision": arm.authorizing_decision},
            **detail,
        )
    # Every candidate needed a dispatch and at least one call must have succeeded.
    if block["calls_dispatched"] < produced:
        raise _CheckError("verifier_not_called", reason="dispatched_below_candidates", **detail)
    if block["calls_ok"] < 1:
        raise _CheckError("verifier_not_called", reason="no_successful_call", **detail)
    # The ledger's own per-job count is the billed truth; the verifier cannot have more reports.
    ledger = _need(block, "ledger_calls")
    if ledger is None:
        raise _CheckError("ledger_unreadable", **detail)
    if type(ledger) is not int or ledger < 0:
        raise _CheckError("field_invalid", field="ledger_calls", **detail)
    detail["ledger_calls"] = ledger
    if ledger < block["calls_ok"]:
        raise _CheckError("ledger_calls_mismatch", **detail)


def check_verifier(
    job: Mapping[str, Any],
    job_dir: Path,
    config: PreflightConfig,
    profile: ProfileView,
) -> dict[str, Any]:
    record = _need_type(job, dict, "record")
    produced = _need_type(record, int, "generation", "produced")
    recorded, block, source = _recorded_identity(job, job_dir, config, profile)
    configured = {"provider": profile.verifier_provider, "model": profile.verifier_model}
    detail: dict[str, Any] = {
        "recorded": recorded,
        "configured": configured,
        "identity_source": source,
        "candidates_produced": produced,
    }
    if recorded != configured:
        raise _CheckError("verifier_route_mismatch", **detail)
    if produced == 0:
        raise _CheckError("no_candidates", **detail)
    if profile.named_verifier_window is not None or (
        block is not None and block["route"] == ROUTE_NAMED_CLAUDE
    ):
        if (
            block is None
            or block["route"] != ROUTE_NAMED_CLAUDE
            or block["reader_window"] != profile.named_verifier_window
        ):
            raise _CheckError("window_mismatch", **detail)
        if block.get("refusal") is not None:
            raise _CheckError("verifier_refused", refusal=block["refusal"], **detail)
        if block["calls_dispatched"] < produced or block["calls_ok"] < 1:
            raise _CheckError("verifier_not_called", reason="named_calls_missing", **detail)
        job_id = _need_type(job, str, "job_id")
        candidates = _need_type(record, list, "generation", "candidates")
        expected = {
            claude_evaluation_verification_id(candidate_request_id(job_id, index))
            for candidate in candidates
            if (index := _need_type(candidate, int, "index")) >= 0
        }
        if len(expected) != produced or set(block["evaluation_call_ids"]) != expected:
            raise _CheckError("verifier_calls_unattributed", **detail)
        return detail | {
            "route": ROUTE_NAMED_CLAUDE,
            "reader_window": block["reader_window"],
            "calls_dispatched": block["calls_dispatched"],
            "calls_ok": block["calls_ok"],
        }
    if block is not None:
        detail |= {
            "route": block["route"],
            "calls_dispatched": block["calls_dispatched"],
            "calls_ok": block["calls_ok"],
            "arm_id": block["arm_id"],
            "window_decision": block["window_decision"],
        }
        if block["route"] == ROUTE_PRIMARY_CLOUD:
            _check_cloud_block(block, produced, profile, detail)
            return detail
    # A local verifier (or no job block): the `verification` timeline stage proves the call.
    timeline = _need_type(record, list, "timeline")
    stages = [
        item
        for item in timeline
        if isinstance(item, Mapping) and item.get("stage") == VERIFICATION_STAGE
    ]
    if not stages:
        raise _CheckError("verifier_not_called", reason="no_verification_stage", **detail)
    for stage in stages:
        started = _need_type(stage, (int, float), "started_at")
        finished = _need_type(stage, (int, float), "finished_at")
        if finished <= started:
            raise _CheckError("verifier_not_called", reason="empty_verification_stage", **detail)
    if profile.verifier_provider == CLAUDE_VERIFIER:
        # The ledger counts every escalation call of the job (including the merged-VLM Haiku
        # call), not the verification role, so the terminal count cannot prove a verifier call.
        raise _CheckError("verifier_calls_unattributed", **detail)
    return detail


def check_arm_window(job: Mapping[str, Any], kind: str, profile: ProfileView) -> dict[str, Any]:
    """With a primary VLM arm declared, the job must be one the arm's manifest registers.

    The merged VLM call of every job books the arm window whatever verifier it uses, so the
    membership is proven for any route. Only generation jobs map to a manifest mode; an edit job
    (not run under this window) fails closed unless the preflight config lists this check as not
    applicable on edit records."""

    arm = profile.arm
    if arm is None:
        return {"note": "the profile declares no primary VLM arm; no job manifest applies"}
    mode = ARM_MODES.get(kind)
    if mode is None:
        raise _CheckError("manifest_mode_unsupported", kind=kind, arm_id=arm.arm_id)
    record = _need_type(job, dict, "record")
    original = _need_hash(record, "original_prompt_sha256")
    detail = {
        "arm_id": arm.arm_id,
        "authorizing_decision": arm.authorizing_decision,
        "mode": mode,
        "original_prompt_sha256": original,
    }
    if (mode, original) not in arm.jobs:
        raise _CheckError("job_not_registered", **detail)
    return detail


def _scan_route_a_rows(block: Mapping[str, Any]) -> None:
    """Name the two failures the schema would only report as an invalid record.

    Reads the raw rows defensively (anything malformed is left to `parse_record`): an outcome
    outside `OUTCOMES`, then a pick that is not a concept of the keyword's own pool."""

    keywords = block.get("keywords")
    rows = (
        [row for row in keywords if isinstance(row, Mapping)] if isinstance(keywords, list) else []
    )
    for row in rows:
        outcome = row.get("outcome")
        if isinstance(outcome, str) and outcome not in OUTCOMES:
            raise _CheckError(
                "outcome_unknown", requirement_id=row.get("requirement_id"), outcome=outcome
            )
    for row in rows:
        pick, candidates = row.get("pick"), row.get("candidates")
        if isinstance(pick, str) and isinstance(candidates, list):
            pool = {
                item.get("concept_id")
                for item in candidates
                if isinstance(item, Mapping) and isinstance(item.get("concept_id"), str)
            }
            if pick not in pool:
                raise _CheckError(
                    "pick_outside_pool", requirement_id=row.get("requirement_id"), pick=pick
                )


def _route_a_problems(error: ValidationError) -> list[dict[str, str]]:
    # Locations and codes only: the input is never echoed into the verdict.
    return [
        {"at": ".".join(str(part) for part in item["loc"]), "type": item["type"]}
        for item in error.errors(include_input=False, include_url=False)[:8]
    ]


def _route_a_profile_differences(block: ConceptSelectionRecord, route: RouteAProfile) -> list[str]:
    recorded: dict[str, object] = {
        "label": block.label,
        # A version 1 or 2 record spells the provider as it was before the rename.
        "provider_id": _current_provider(block.provider_id),
        "model_id": block.model_id,
        "arm_role": block.arm_role,
        "vlm_stage": block.vlm_stage,
        "prompt_id": block.prompt_id,
        "prompt_sha256": block.prompt_sha256,
        "pick_relations": tuple(block.pick_relations),
        "max_calls_per_job": block.max_calls_per_job,
    }
    configured: dict[str, object] = {name: getattr(route, name) for name in recorded}
    # The parser and the pool wire contract of this build: the writer's own constants, so a job
    # run on another build never passes for the one a paid run would use.
    recorded |= {
        "parser_version": block.parser_version,
        "pool_contract": block.pool_contract,
        "batch": block.batch,
    }
    configured |= {
        "parser_version": PARSER_VERSION if route.batch is None else BATCH_PARSER_VERSION,
        "pool_contract": route.pool_contract,
        "batch": route.batch,
    }
    if block.record_version in CONTEXT_RECORD_VERSIONS:
        names = (
            "order_policy",
            "context_mode",
            "context_max_characters",
            "missing_context",
            "pool_concurrency",
            "reply_excerpt_bytes",
        )
        recorded |= {name: getattr(block, name) for name in names}
        configured |= {name: getattr(route, name) for name in names}
    elif (route.order_policy, route.context_mode) != (ORDER_PLANNER, CONTEXT_NONE):
        # A version-1 record ran the planner order with no sentence: it proves nothing for a
        # profile that orders by score or sends one.
        recorded["record_version"], configured["record_version"] = "1", RECORD_VERSION_2
    return sorted(name for name in recorded if recorded[name] != configured[name])


def _check_route_a_calls(
    block: ConceptSelectionRecord, route: RouteAProfile, detail: dict[str, Any]
) -> None:
    """The calls the block claims against its own rows and the ledger's count of the job."""

    dispatched = block.calls_dispatched
    by_keyword = sum(row.calls for row in block.keywords)
    detail |= {
        "calls_dispatched": dispatched,
        "calls_ok": block.calls_ok,
        "keyword_calls": by_keyword,
        "ledger_calls": block.ledger_calls,
    }
    if isinstance(route.max_calls_per_job, int) and dispatched > route.max_calls_per_job:
        raise _CheckError("calls_over_cap", cap=route.max_calls_per_job, **detail)
    ledger = block.ledger_calls
    if ledger is None:
        raise _CheckError("ledger_unreadable", **detail)
    # Only an undercount is a defect: a dispatched call may leave no ledger row (a duplicate call
    # id the ledger refused, a deadline that passed before the reservation), never the reverse.
    if block.batch is None and dispatched < max(by_keyword, ledger):
        raise _CheckError("calls_undercounted", **detail)
    if (
        block.batch is not None
        and isinstance(route.max_calls_per_job, int)
        and ledger > route.max_calls_per_job
    ):
        raise _CheckError("calls_over_cap", cap=route.max_calls_per_job, **detail)
    # Every called row exists only after a parsed reply, and a parsed reply was reserved.
    replies = sum(1 for row in block.keywords if row.outcome in CALLED_OUTCOMES)
    if block.batch is None and block.calls_ok < replies:
        raise _CheckError("field_inconsistent", reason="calls_ok_below_replies", **detail)
    if block.calls_ok > ledger:
        raise _CheckError("field_inconsistent", reason="calls_ok_above_ledger", **detail)


def _check_route_a_rows(
    block: ConceptSelectionRecord, route: RouteAProfile, detail: dict[str, Any]
) -> None:
    for field_name in ("keyword_id", "requirement_id"):
        ids = [getattr(row, field_name) for row in block.keywords]
        if len(set(ids)) != len(ids):
            raise _CheckError("field_inconsistent", reason=f"duplicate_{field_name}", **detail)
    for row in block.keywords:
        where = {"requirement_id": row.requirement_id, "outcome": row.outcome}
        if row.outcome in CALLED_OUTCOMES and (row.calls < 1 or not _is_hash(row.reply_sha256)):
            raise _CheckError("field_inconsistent", reason="called_row_without_a_reply", **where)
        if (row.pick is not None) != (row.outcome == PICKED):
            raise _CheckError("field_inconsistent", reason="pick_outcome_mismatch", **where)
        if row.outcome == POOL_EMPTY and row.calls != 0:
            raise _CheckError("field_inconsistent", reason="empty_pool_was_called", **where)
        if row.outcome == PICKED and not _is_hash(row.pool_sha256):
            raise _CheckError("field_inconsistent", reason="pick_without_pool_digest", **where)
        _check_route_a_relations(row, route, where)


def _check_route_a_relations(
    row: KeywordRecord, route: RouteAProfile, where: dict[str, Any]
) -> None:
    """The relations of a row prove its outcome: the pick set of the profile decides it.

    A relations-kind profile (non-empty `pick_relations`) records one known label per pooled
    concept on every called row, and the outcome follows from the labels in the pick set: exactly
    one is `picked`, two or more `pick_ambiguous`, none `picked_none`. A picks-kind profile (empty
    `pick_relations`) records no relations at all."""

    pool = {item.concept_id for item in row.candidates}
    if not route.pick_relations:
        if row.relations:
            raise _CheckError(
                "pick_relation_mismatch", reason="relations_on_a_picks_prompt", **where
            )
        return
    if not set(row.relations) <= pool:
        raise _CheckError("pick_relation_mismatch", reason="relation_outside_pool", **where)
    unknown = sorted({label for label in row.relations.values() if label not in RELATIONS})
    if unknown:
        raise _CheckError(
            "pick_relation_mismatch", reason="relation_label_unknown", labels=unknown, **where
        )
    if row.outcome not in CALLED_OUTCOMES:
        return
    if set(row.relations) != pool:
        raise _CheckError("pick_relation_mismatch", reason="relations_incomplete", **where)
    chosen = sorted(c for c, label in row.relations.items() if label in route.pick_relations)
    expected = {
        PICKED: chosen == [row.pick],
        PICKED_NONE: not chosen,
        PICK_AMBIGUOUS: len(chosen) >= 2,
    }
    if not expected[row.outcome]:
        raise _CheckError("pick_relation_mismatch", chosen=chosen, pick=row.pick, **where)


def _is_hash(value: object) -> bool:
    return isinstance(value, str) and HASH_PATTERN.fullmatch(value) is not None


def _check_route_a_context(
    block: ConceptSelectionRecord,
    route: RouteAProfile,
    record: Mapping[str, Any],
    job_dir: Path | None,
    config: PreflightConfig,
) -> None:
    """Record version 2 (decision 446): the cap was spent in the profile's order and each call
    carried the sentence the profile says, recomputed from the plan's prompt text.

    Version-1 records carry none of this and are checked by the profile equality alone."""

    if block.record_version not in CONTEXT_RECORD_VERSIONS:
        return
    texts: dict[str, str] = {}
    for row in block.keywords:
        where = {"requirement_id": row.requirement_id, "outcome": row.outcome}
        context = row.context
        if context is None:
            raise _CheckError("field_inconsistent", reason="context_missing", **where)
        status, called = context.status, row.calls >= 1
        mismatch = (
            (route.context_mode == CONTEXT_NONE and status != "not_requested")
            or (
                route.context_mode == CONTEXT_SENTENCE
                and called
                and status not in (CONTEXT_SENT, CONTEXT_UNAVAILABLE_KEYWORD_ONLY)
            )
            or (status == CONTEXT_UNAVAILABLE) != (row.outcome == CONTEXT_UNAVAILABLE)
            or (status == CONTEXT_UNAVAILABLE and route.missing_context != MISSING_SKIP)
            or (
                status == CONTEXT_UNAVAILABLE_KEYWORD_ONLY
                and route.missing_context != MISSING_KEYWORD_ONLY
            )
        )
        if mismatch:
            raise _CheckError("context_policy_mismatch", status=status, **where)
        if called and context.user_text_sha256 is None:
            raise _CheckError("field_inconsistent", reason="called_row_without_payload", **where)
        if status != CONTEXT_SENT:
            continue
        # The schema made source, offsets and digests present on a sent context.
        source, start, end = context.source, context.start, context.end
        span = (context.span_start, context.span_end)
        if source is None or start is None or end is None or None in span:
            raise _CheckError("field_inconsistent", reason="sent_context_unlocated", **where)
        if end - start > route.context_max_characters:
            raise _CheckError("context_over_limit", limit=route.context_max_characters, **where)
        original = _need_hash(record, "original_prompt_sha256")
        prompt = record.get("prompt")
        enhanced = prompt.get("enhanced_prompt_sha256") if isinstance(prompt, Mapping) else None
        if context.source_sha256 != (original if source == "original" else enhanced):
            raise _CheckError("context_source_unbound", source=source, **where)
        if source in texts:
            text = texts[source]
        elif source == "original":
            text = texts[source] = _plan_original_text(job_dir, config, original)
        else:
            held = _plan_enhanced_text(job_dir, config, context.source_sha256)
            if held is None:
                # No artefact the gate reads holds the enhanced prompt, so its sentence cannot be
                # recomputed: a sent sentence of that source is never accepted on its digests alone.
                raise _CheckError("context_enhanced_unverifiable", **where)
            text = texts[source] = held
        # The cut is a pure function of the prompt, the keyword span and the limit.
        again = recompute_context(
            {source: text},
            source,
            span[0] or 0,
            span[1] or 0,
            route.context_max_characters,
            context.source_sha256,
        )
        if isinstance(again, ContextFailure) or (again.start, again.end, again.sha256) != (
            start,
            end,
            context.sha256,
        ):
            raise _CheckError("context_text_mismatch", **where)
    _check_route_a_order(block, route)


def _check_route_a_order(block: ConceptSelectionRecord, route: RouteAProfile) -> None:
    """The ranks are 1..n, follow the profile's order policy, match each pool's top score, and a
    keyword the cap left out never ranks above one that was called."""

    ranked = [row for row in block.keywords if row.pool_rank is not None]
    ranks = sorted(row.pool_rank for row in ranked if row.pool_rank is not None)
    if ranks != list(range(1, len(ranks) + 1)):
        raise _CheckError("rank_inconsistent", ranks=ranks)
    position = {row.keyword_id: index for index, row in enumerate(block.keywords)}

    def key(row: KeywordRecord) -> tuple[float, int]:
        score = row.rank_score if route.order_policy == ORDER_SCORE and row.rank_score else 0.0
        return (-float(score), position[row.keyword_id])

    ordered = sorted(ranked, key=lambda row: row.pool_rank or 0)
    if [key(row) for row in ordered] != sorted(key(row) for row in ordered):
        raise _CheckError("rank_order_mismatch", policy=route.order_policy)
    for row in ranked:
        top = max((item.score for item in row.candidates), default=None)
        if row.rank_score != top:
            raise _CheckError("rank_score_mismatch", requirement_id=row.requirement_id)
    capped = [row.pool_rank for row in ranked if row.outcome == JOB_CAP and row.pool_rank]
    spent = [row.pool_rank for row in ranked if row.calls >= 1 and row.pool_rank]
    if capped and spent and min(capped) < max(spent):
        raise _CheckError("cap_spent_out_of_order", capped=sorted(capped), spent=sorted(spent))


def check_route_a(
    job: Mapping[str, Any],
    kind: str,
    profile: ProfileView,
    config: PreflightConfig,
    job_dir: Path | None = None,
) -> dict[str, Any]:
    """The route-A block, when the profile declares the stage, is complete and proven.

    Route A is a generation retrieval stage: with the stage off, or on an edit job, the block must
    be absent and the check does not apply. With it on, the block must parse against the W2
    schema, equal the profile, sit in the profile's window, stay inside the ledger's count and
    carry only accepted outcomes, and every bound asset must lie in the pick and in the bundle."""

    route = profile.route_a
    if route is None or kind == KIND_EDIT:
        reason = "profile_off" if route is None else "edit_job"
        held = job.get("record")
        if isinstance(held, Mapping) and CONCEPT_SELECTION_KEY in held:
            raise _CheckError("route_a_unexpected", reason=reason)
        raise _NotApplicableError(reason=reason)
    record = _need_type(job, dict, "record")
    present = CONCEPT_SELECTION_KEY in record
    if not present:
        raise _CheckError("route_a_block_missing", label=route.label)
    raw = record[CONCEPT_SELECTION_KEY]
    if not isinstance(raw, Mapping):
        raise _CheckError("route_a_record_invalid", problems=[{"at": "", "type": "not_a_mapping"}])
    _scan_route_a_rows(raw)
    try:
        block = parse_record(raw)
    except ValidationError as error:
        raise _CheckError("route_a_record_invalid", problems=_route_a_problems(error)) from error
    if isinstance(block, StageFailureRecord):
        raise _CheckError("route_a_stage_failed", stage_outcome=block.stage_outcome)
    if block.stage_outcome is not None:
        raise _CheckError("route_a_stage_failed", stage_outcome=block.stage_outcome)
    if block.refusal is not None:
        raise _CheckError("route_a_refused", refusal=block.refusal)
    detail: dict[str, Any] = {"label": block.label, "arm_id": block.arm_id}
    differences = _route_a_profile_differences(block, route)
    if differences:
        raise _CheckError("route_a_profile_mismatch", fields=differences, **detail)
    if block.batch is not None:
        retrieval = record.get("retrieval")
        if isinstance(retrieval, Mapping) and "bundle_sha256" in retrieval:
            stages = retrieval.get("stages")
            if not isinstance(stages, Mapping) or stages.get(
                BATCH_RECORD_DIGEST
            ) != selection_record_sha256(raw):
                raise _CheckError("route_a_record_invalid", reason="batch_digest_mismatch")
    if route.provider_id == PROVIDER_CLAUDE:
        arm = profile.arm
        if arm is None:
            raise _CheckError("window_mismatch", reason="profile_declares_no_arm", **detail)
        expected = {"arm_id": arm.arm_id, "window_decision": arm.authorizing_decision}
        if (block.arm_id, block.window_decision) != (arm.arm_id, arm.authorizing_decision) or (
            route.window_key != arm.authorizing_decision
        ):
            raise _CheckError("window_mismatch", expected=expected, **detail)
    elif route.provider_id == PROVIDER_GEMINI:
        # Decisions 454, 456: the record sits in the profile's Gemini window and under the stage
        # the profile names; a Claude arm window is never read for it.
        window = profile.gemini_window
        if window is None:
            raise _CheckError(
                "window_mismatch", reason="profile_declares_no_gemini_window", **detail
            )
        expected = {"arm_id": window.arm_id, "window_decision": window.authorizing_decision}
        found = (block.arm_id, block.window_decision)
        if found != (window.arm_id, window.authorizing_decision) or (
            route.window_key != window.authorizing_decision
        ):
            raise _CheckError("window_mismatch", expected=expected, **detail)
    elif route.provider_id == PROVIDER_OPENAI and route.batch is not None:
        if (block.arm_id, block.window_decision) != (route.openai_arm_id, route.window_key):
            raise _CheckError("window_mismatch", **detail)
    elif (block.arm_id, block.window_decision, block.arm_role) != (None, None, None) or (
        route.window_key is not None
    ):
        # A local block books no window (decision 450): any arm value is a record from another
        # provider, never a window to prove.
        raise _CheckError("window_mismatch", reason="local_provider_names_a_window", **detail)
    detail["window_decision"] = block.window_decision
    accepted = set(config.route_a_accepted_outcomes)
    failed = [
        {"requirement_id": row.requirement_id, "outcome": row.outcome, "detail": row.detail}
        for row in block.keywords
        if row.outcome not in accepted
    ]
    if failed:
        raise _CheckError("route_a_keyword_failed", failed=failed, **detail)
    _check_route_a_calls(block, route, detail)
    _check_route_a_rows(block, route, detail)  # also names the pick-set proof of each row
    _check_route_a_context(block, route, record, job_dir, config)
    outside = assets_outside_pick(block)
    if outside:
        raise _CheckError(
            "asset_outside_pick",
            outside={key: list(value) for key, value in outside.items()},
            **detail,
        )
    bound_by_keyword = {row.keyword_id: tuple(row.bound_assets) for row in block.keywords}
    bound = {asset for assets in bound_by_keyword.values() for asset in assets}
    if bound:
        retrieval = _need_type(record, dict, "retrieval")
        listed = _need_type(retrieval, list, "reference_trim", "sent")
        if not all(isinstance(item, str) for item in listed):
            raise _CheckError("field_invalid", field="retrieval.reference_trim.sent")
        sent = set(listed)
        if not bound <= sent:
            # The route-A rows are written at the freeze, before the reference verification. An
            # asset the verifier dropped is excused only by an explicit refill row of the same
            # keyword that replaced it with a sent asset the verifier kept (decision 477); any
            # other absence stays a failure.
            replaced = _refill_replacements(record, sent, bound_by_keyword)
            absent = sorted(
                (keyword, asset)
                for keyword, assets in bound_by_keyword.items()
                for asset in assets
                if asset not in sent
            )
            missing = sorted(
                {asset for keyword, asset in absent if (keyword, asset) not in replaced}
            )
            if missing:
                raise _CheckError("bound_asset_not_sent", missing=missing, **detail)
            detail["bound_asset_replacements"] = [
                {"keyword_id": keyword, "replaced": asset, "by": replaced[(keyword, asset)]}
                for keyword, asset in absent
            ]
    detail["keywords"] = [
        {
            "requirement_id": row.requirement_id,
            "outcome": row.outcome,
            "pick": row.pick,
            "bound_assets": list(row.bound_assets),
            "detail": row.detail,
        }
        for row in block.keywords
    ]
    # A pass with route A on must show the arm reached the generator: enough keywords whose pick
    # governs a sent reference (a pool_empty-only or a no_reference_bound run proves nothing).
    bound_keywords = sum(1 for row in block.keywords if row.bound_assets)
    detail["bound_keywords"] = bound_keywords
    if bound_keywords < config.route_a_min_bound_keywords:
        raise _CheckError("route_a_vacuous", minimum=config.route_a_min_bound_keywords, **detail)
    return detail


def detect_kind(job: Mapping[str, Any], terminal: Mapping[str, Any]) -> tuple[str, dict[str, Any]]:
    """The job kind from positive markers only; both or neither kind is `unknown`."""
    return kind_markers(job, terminal)


def evaluate(
    job_dir: Path,
    *,
    config: PreflightConfig,
    profile: ProfileView,
    lookup: AssetLookup,
    kind: str = "auto",
) -> dict[str, Any]:
    """Run the three checks on one job directory and return the verdict document."""

    findings: list[Finding] = []
    checks: dict[str, Any] = {}
    try:
        job = _read_json(job_dir / JOB_FILE, config.max_record_bytes)
        terminal = _read_json(job_dir / TERMINAL_FILE, config.max_record_bytes)
    except _CheckError as failure:
        finding = Finding("record", failure.code, failure.detail)
        return _verdict(job_dir, KIND_UNKNOWN, {}, [finding])
    resolved_kind, evidence = detect_kind(job, terminal)
    plan = job_dir.parent / PLAN_FILE
    if os.path.lexists(plan):
        try:
            expected_kind = plan_kind(
                regular_object(plan, config.max_record_bytes, "job_plan_unreadable")
            )
        except (EvidenceError, ResolutionRefusal) as error:
            detail = {"file": PLAN_FILE, "error": str(error)}
            # A bad plan fails the verdict, while the individual checks retain their diagnostics.
            findings.append(Finding("record", "job_plan_unreadable", detail))
        else:
            evidence["plan_kind"] = expected_kind
            if expected_kind != resolved_kind:
                resolved_kind = KIND_UNKNOWN
    if resolved_kind == KIND_UNKNOWN or kind not in ("auto", resolved_kind):
        findings.append(Finding("record", "job_kind_unknown", {**evidence, "requested_kind": kind}))
        resolved_kind = KIND_UNKNOWN
    try:
        if _need_type(job, str, "job_id") != _need_type(terminal, str, "job_id"):
            findings.append(Finding("record", "terminal_job_mismatch", {"field": "job_id"}))
    except _CheckError as failure:
        findings.append(Finding("record", failure.code, failure.detail))
    runners: dict[str, Callable[[], dict[str, Any]]] = {
        "references": lambda: check_references(
            job,
            terminal,
            lookup,
            config.expected_concepts,
            profile.reference_send,
            profile.output_size,
            retrieval_mode=profile.retrieval_mode,
            zero_reference_allowed_reasons=config.zero_reference_allowed_reasons,
            transfer_reader_mode=profile.transfer_reader_mode,
        ),
        "prompt": lambda: check_prompt(job, config, job_dir),
        "verifier": lambda: check_verifier(job, job_dir, config, profile),
        "arm_window": lambda: check_arm_window(job, resolved_kind, profile),
        "route_a": lambda: check_route_a(job, resolved_kind, profile, config, job_dir),
    }
    for name in CHECKS:
        if resolved_kind == KIND_EDIT and name in config.edit_not_applicable_checks:
            checks[name] = {"status": "not_applicable", "detail": {"kind": KIND_EDIT}}
            continue
        try:
            checks[name] = {"status": "pass", "detail": runners[name]()}
        except _NotApplicableError as skipped:
            checks[name] = {"status": "not_applicable", "detail": skipped.detail}
        except _CheckError as failure:
            findings.append(Finding(name, failure.code, failure.detail))
            checks[name] = {"status": "fail", "code": failure.code, "detail": failure.detail}
        except ToolError:
            raise  # the gate cannot run: main() answers it with the unusable exit code
        except (TypeError, ValueError) as error:
            # A record shape no check anticipated is still a verdict, never a traceback.
            detail = {"error": type(error).__name__}
            findings.append(Finding(name, "record_unreadable", detail))
            checks[name] = {"status": "fail", "code": "record_unreadable", "detail": detail}
    return _verdict(job_dir, resolved_kind, checks, findings)


def _verdict(
    job_dir: Path, kind: str, checks: Mapping[str, Any], findings: Sequence[Finding]
) -> dict[str, Any]:
    return {
        "verdict": "FAIL" if findings else "PASS",
        "job_dir": str(job_dir),
        "kind": kind,
        "checks": dict(checks),
        "failures": [item.as_json() for item in findings],
    }


def asset_facts(store: KnowledgeStore, asset_id: str) -> AssetFacts:
    """Whether the store holds the asset as usable generator input, with every problem named."""

    problems: list[str] = []
    expires: str | None = None
    record = store.get_current(asset_id)
    if record is None or not isinstance(record.payload, AssetPayload):
        return AssetFacts(False, ("asset_not_found",), None)
    asset = record.payload.asset
    if (
        record.lifecycle_state is not KnowledgeLifecycleState.ACTIVE
        or asset.lifecycle_state.value != "active"
    ):
        problems.append("asset_not_active")
    if record.review.state is not ReviewState.APPROVED:
        problems.append("asset_not_approved")
    approved = False
    for assertion_id in asset.assertion_ids:
        stored = store.get_current(assertion_id)
        if stored is not None and isinstance(stored.payload, AssertionPayload):
            claim = stored.payload.assertion
            if (
                claim.status is AssertionStatus.USER_APPROVED
                and not claim.withdrawn
                and stored.lifecycle_state is KnowledgeLifecycleState.ACTIVE
            ):
                approved = True
    if not approved:
        problems.append("asset_not_user_approved")
    rights = store.get_current(asset.rights_policy_id)
    if rights is None or not isinstance(rights.payload, RightsPolicyPayload):
        problems.append("rights_policy_missing")
    else:
        policy = rights.payload.rights_policy
        if policy.decision_for(RightsAction.USE_AS_EDITOR_INPUT) is not RightsDecision.GRANTED:
            problems.append("editor_use_not_granted")
        if policy.expires_at is not None:
            expires = policy.expires_at.isoformat()
    return AssetFacts(not problems, tuple(problems), expires)


def store_summary(store: KnowledgeStore, limit: int) -> StoreSummary:
    """Record and approved-asset counts of the copy, within the store's read limit."""

    records = store.list_current(limit)
    approved = sum(
        isinstance(item.payload, AssetPayload)
        and item.review.state is ReviewState.APPROVED
        and item.lifecycle_state is KnowledgeLifecycleState.ACTIVE
        for item in records
    )
    return StoreSummary(len(records), approved, len(records) < limit)


def _file_state(path: Path) -> tuple[int, int] | None:
    try:
        stat = path.stat()
    except FileNotFoundError:
        return None
    return stat.st_size, stat.st_mtime_ns


def _copy_store_files(database: Path, target: Path, retries: int) -> None:
    """Copy the database, WAL and shared-memory files; retry while the sources change.

    A copy is accepted only when every source has the same size and mtime before and after it
    and each copy has its source's size; otherwise the copy may mix two checkpoints."""

    sources = [database, *(database.with_name(database.name + s) for s in STORE_SIDE_SUFFIXES)]
    targets = [target, *(target.with_name(target.name + s) for s in STORE_SIDE_SUFFIXES)]
    for _ in range(retries + 1):
        before = [_file_state(path) for path in sources]
        shutil.copyfile(database, target)
        for source, copy in zip(sources[1:], targets[1:], strict=True):
            if source.is_file():
                shutil.copyfile(source, copy)
            else:
                copy.unlink(missing_ok=True)
        after = [_file_state(path) for path in sources]
        copied = [_file_state(path) for path in targets]
        sizes = [None if state is None else state[0] for state in before]
        if before == after and [None if s is None else s[0] for s in copied] == sizes:
            return
    raise StoreCopyUnstableError(f"store files changed during {retries + 1} copy attempts")


@contextmanager
def scratch_store(
    source_database: Path, scratch_root: Path, limits: KnowledgeStoreLimits, *, copy_retries: int
) -> Iterator[KnowledgeStore]:
    """A KnowledgeStore on a byte copy of the live database; the copy is removed on exit.

    Copying reads the source files only; the live store is never opened. The WAL and shared
    memory files are copied with the database so records committed but not yet checkpointed are
    visible, and a copy made while the sources changed is retried, then refused."""

    scratch_root.mkdir(parents=True, exist_ok=True)
    work = Path(tempfile.mkdtemp(dir=scratch_root))
    try:
        target = work / STORE_DATABASE
        _copy_store_files(source_database, target, copy_retries)
        yield KnowledgeStore(work, target, work / STORE_BLOBS, limits)
    finally:
        shutil.rmtree(work, ignore_errors=True)


def load_profile(root: Path, profile: str) -> tuple[ProfileView, Any]:
    path = project_path(root, profile, area=Path("configs"))
    try:
        resolved = load_runtime_settings(path, root)
    except Exception as error:  # any load failure makes the gate unusable
        raise ToolError("profile_unreadable") from error
    if references_without_store_reader(resolved.settings):
        # Decision 653: a profile that cannot keep an approved reference is refused up front, on
        # the edit and the generation path alike, before any job record is read.
        raise ToolError(REFERENCES_TRANSFER_READER_OFF)
    verification = resolved.settings.generation_verification
    claude = resolved.settings.claude
    digest = hashlib.sha256(read_bounded(path, PROFILE_READ_LIMIT)).hexdigest()
    view = ProfileView(
        digest,
        verification.provider_id,
        verification.model_id,
        arm_view(resolved),
        route_a_profile(resolved),
        None
        if resolved.settings.generation_pipeline is None
        else resolved.settings.generation_pipeline.reference_send,
        None
        if resolved.settings.generation_pipeline is None
        else resolved.settings.generation_pipeline.output_size,
        gemini_window_view(resolved),
        None
        if resolved.settings.generation_pipeline is None
        else resolved.settings.generation_pipeline.retrieval.mode,
        None
        if resolved.settings.requirement_planner is None
        else resolved.settings.requirement_planner.language_fields.model_text_reader.mode,
        None
        if resolved.settings.named_generation_verification is None or claude is None
        else claude.ledger.reader_window,
    )
    return view, resolved


def route_a_profile(resolved: Any) -> RouteAProfile | None:
    """The declared route-A stage (`generation_pipeline.retrieval.concept_selection`), or None."""

    pipeline = resolved.settings.generation_pipeline
    selection = None if pipeline is None else pipeline.retrieval.concept_selection
    if selection is None:
        return None
    openai = getattr(resolved.settings, "openai_vlm", None)
    knowledge = getattr(resolved.settings, "knowledge", None)
    return RouteAProfile(
        label=selection.label,
        provider_id=selection.provider_id,
        model_id=selection.model_id,
        arm_role=selection.arm_role,
        window_key=selection.window_key,
        prompt_id=selection.prompt_id,
        prompt_sha256=selection.prompt_sha256,
        pick_relations=tuple(selection.pick_relations),
        max_calls_per_job=record_limit(selection.max_calls_per_job),
        order_policy=selection.order_policy,
        context_mode=selection.context_mode,
        context_max_characters=selection.context_max_characters,
        missing_context=selection.missing_context,
        pool_concurrency=selection.pool_concurrency,
        reply_excerpt_bytes=selection.reply_excerpt_bytes,
        vlm_stage=selection.vlm_stage,
        batch=selection.batch,
        openai_arm_id=None if openai is None else openai.window.arm_id,
        pool_contract=configured_pool_version(
            has_reference_selection=(
                selection.batch is not None
                and knowledge is not None
                and knowledge.reference_selection is not None
            ),
        ),
    )


def arm_view(resolved: Any) -> ArmView | None:
    """The declared primary VLM arm window with its pinned job manifest; `None` when undeclared.

    A manifest the profile pins but that cannot be read or does not match its digest makes the
    gate unusable (exit 2), never a pass."""

    claude = resolved.settings.claude
    if claude is None:
        return None
    arm = claude.escalation.primary_vlm_arm
    if not arm.declared:
        return None
    try:
        manifest = load_arm_job_manifest(resolved.project_paths, arm, ArmLimits.of(claude))
    except (ClaudeSetupError, ProjectPathError, OSError) as error:
        raise ToolError("arm_manifest_unreadable") from error
    if arm.arm_id is None or arm.authorizing_decision is None:  # `declared` implies both
        raise ToolError("arm_manifest_unreadable")
    return ArmView(arm.arm_id, arm.authorizing_decision, manifest.jobs)


def gemini_window_view(resolved: Any) -> ArmView | None:
    """The Gemini window with its pinned job manifest; `None` when `gemini_vlm` is absent or off.

    A manifest that cannot be read or does not match its digest makes the gate unusable (exit 2),
    never a pass."""

    block = resolved.settings.gemini_vlm
    if block is None or not block.enabled:
        return None
    try:
        manifest = load_gemini_job_manifest(resolved.project_paths, block)
    except (GeminiVlmError, ProjectPathError, OSError) as error:
        raise ToolError("arm_manifest_unreadable") from error
    return ArmView(block.window.arm_id, block.window.authorizing_decision, manifest.jobs)


def store_lookup(resolved: Any, scratch_root: Path, copy_retries: int) -> AssetLookup:
    """Lookup bound to the profile's store; the scratch copy is made only when called."""

    knowledge = resolved.settings.knowledge
    if knowledge is None or not knowledge.enabled:
        raise ToolError("knowledge_not_enabled")
    settings = knowledge.store
    limits = KnowledgeStoreLimits(
        sqlite_policy=settings.sqlite_policy,
        busy_timeout_ms=settings.busy_timeout_ms,
        max_records_per_transaction=settings.max_records_per_transaction,
        max_read_records=settings.max_read_records,
        scan_page_rows=settings.scan_page_rows,
        scan_page_bytes=settings.scan_page_bytes,
        scan_timeout_seconds=settings.scan_timeout_seconds,
        max_read_connections=settings.max_read_connections,
        max_write_connections=settings.max_write_connections,
    )
    database = Path(resolved.component_paths["knowledge_database"])

    def lookup(asset_ids: Sequence[str]) -> StoreFacts:
        with scratch_store(database, scratch_root, limits, copy_retries=copy_retries) as store:
            return StoreFacts(
                {asset_id: asset_facts(store, asset_id) for asset_id in asset_ids},
                store_summary(store, limits.max_read_records),
            )

    return lookup


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0] if __doc__ else None)
    parser.add_argument("job_dir", type=Path, help="one finished job directory")
    parser.add_argument("--profile", required=True, help="runtime profile, relative to --root")
    parser.add_argument("--config", required=True, type=Path, help="preflight YAML")
    parser.add_argument("--root", type=Path, default=None, help="project root of the profile")
    parser.add_argument(
        "--kind",
        choices=("auto", KIND_GENERATION, KIND_EDIT),
        default="auto",
        help="assert the job kind; a kind the record contradicts FAILs job_kind_unknown",
    )
    args = parser.parse_args(argv)
    tool_root = Path(__file__).resolve().parents[2]
    root = (args.root or tool_root).resolve()
    try:
        config = load_config(args.config)
        scratch_root = project_path(tool_root, config.scratch_dir, area=SCRATCH_AREA)
        profile, resolved = load_profile(root, args.profile)
        lookup = store_lookup(resolved, scratch_root, config.store_copy_retries)
        verdict = evaluate(
            args.job_dir,
            config=config,
            profile=profile,
            lookup=lookup,
            kind=args.kind,
        )
    except ToolError as error:
        document = {"verdict": "FAIL", "failures": [{"check": "gate", "code": str(error)}]}
        sys.stdout.write(json.dumps(document, indent=2, sort_keys=True) + "\n")
        return EXIT_UNUSABLE
    sys.stdout.write(json.dumps(verdict, indent=2, sort_keys=True) + "\n")
    return EXIT_PASS if verdict["verdict"] == "PASS" else EXIT_FAIL


if __name__ == "__main__":
    raise SystemExit(main())
