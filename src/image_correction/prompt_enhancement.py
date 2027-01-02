"""Optional generation-only prompt enhancement: R-184 as amended by R-187 and R-188.

The configured mode (``off``, ``caller_supplied`` or ``vlm``) is the only authority; a
request can never change it. A rewrite is used only after a ledger check: the enhancer
role extracts a requirement ledger of the candidate text in the same lease (one call, no
repair) and the candidate's structure must match the trusted ledger of the original
prompt. Every failure falls back to the plain prompt and records the cause. The check
compares every requirement (kind and NFC value, so objects, counts, attributes,
identity, relations, negation and global context), binding evidence, dependency
structure; it excludes IDs, source offsets and excerpt hashes. A
reworded or added requirement therefore falls back to the plain prompt (conservative:
an unverifiable rewrite never passes). Verifiers always judge against the original
prompt's ledger.

Generation pipeline (R-226, R-231). With ``GenerationEnhancementSettings`` the mode may
also be ``caller_or_vlm`` (a caller prompt wins; otherwise the role writes it), the role
sees the allocated reference images and a template of the generator's family, and the
ledger check may be ``additive`` (R-187 and R-200 amended for generation only). Additive
fail-closed invariant, an allowlist: a candidate is accepted only if it contains no image
index phrase, its ledger is complete and trusted, every original COUNT and NEGATIVE
requirement is present and no other one is added, every other original requirement and
binding is preserved, and each added requirement is of an
addable kind and inside the allowed scope (it is then recorded as a non-mandatory
detail). The scope rule: when the original has any NEGATIVE or COUNT requirement no
ENTITY may be added, and an added ATTRIBUTE, RELATION or EVENT may bind only to entities
that no original NEGATIVE binds. Anything else falls back to the plain prompt. Without
these settings every behaviour above is unchanged.

Untrusted ledger (decision 1071). ``enhancement.untrusted_ledger: same_intent_check`` lets the
role rewrite a prompt whose ledger is valid and of this prompt but not trusted. Fail-closed
invariant: such a rewrite is accepted only on the bound ``same`` verdict of the same-intent
judge, which reads the original and the rewrite and no ledger. No ledger check can run, so the
lineage records them as not applicable and ``verified`` stays false. An invalid ledger, one of
another prompt or none at all stays refused, as does every caller-supplied or merged candidate.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import math
import time
import unicodedata
from collections import Counter
from collections.abc import Awaitable, Callable, Mapping, Sequence
from contextlib import AbstractAsyncContextManager
from contextvars import ContextVar
from dataclasses import dataclass, field, replace
from functools import partial
from pathlib import Path
from typing import TYPE_CHECKING, Any, Final, Literal, Protocol

from pydantic import BaseModel, ConfigDict, StrictStr, ValidationError

from image_correction.json_depth import MAX_STORED_JSON_DEPTH, loads_bounded, validate_json_bounded

from .audit_plan import RequirementKind
from .contracts import ENHANCER_LEDGER_CALLS, ENHANCER_REWRITE_CALLS, PlannerWireRevision
from .gemini_vlm_settings import (
    GEMINI_ENHANCEMENT_STAGE,
    GEMINI_VLM_RUNTIME_REVISION,
    GEMINI_VLM_STAGE_MODES,
)
from .generation_media_authority import (
    CLOUD_MEDIA_NOT_AUTHORIZED,
    GenerationMediaAuthority,
    external_media_permitted,
)
from .image_references import (
    IMAGE_INDEX_UNBOUND,
    EnhancerImageReference,
    image_references_problem,
)
from .job_manifest import reject_duplicate_keys
from .language_fields import attach_language_record, refuse_ignored_fields
from .merged_reference_leak import carries_image_text
from .model_text_contract import ModelTextField, ReadingReceipt, verify_receipt
from .model_text_reader import (
    ModelTextReader,
    ModelTextReadingError,
    bound_model_text_candidate,
    current_model_text_session,
    model_text_session_bound,
    read_model_text_async,
)
from .prompts import PromptEnvelope, PromptFormat, PromptRole, build_prompt_envelope
from .qwen_service import SHARED_STARTUP_BUDGET, STARTUP_TIMING
from .reader_judges import ReaderIdentity
from .reference_image_text import (
    REFERENCE_TEXT_UNREADABLE,
    ReferenceImageTextReader,
    ReferenceTextUnreadableError,
)
from .reference_prompt_compiler import prompt_image_indexes
from .requirement_ledger import (
    CONTEXTUAL_PLANNER_PAYLOAD_VERSION,
    LOCAL_PLANNER_PROVIDER_ID,
    CoverageVerdict,
    ExtractionMethod,
    LedgerRequirement,
    LedgerStatus,
    PlannerAttemptEvidence,
    PlannerAttemptKind,
    PlannerAttemptOutcome,
    PlannerEscalationFailureCode,
    RequirementLedger,
    RequirementPlannerPayload,
    analyse_planner_reply,
    build_structured_requirement_ledger,
    decode_planner_reply,
    ledger_from_planner_payload,
)
from .vlm_backends import VlmBackendDefinition, backend_image_refusal, bound_backend
from .vlm_prompts import (
    REFERENCED_NAMES_PROMPT_IDS,
    PromptTemplateProvenance,
    VlmPromptRenderer,
)
from .vlm_provider_ids import PROVIDER_CLAUDE, PROVIDER_GEMINI, PROVIDER_OPENAI, may_attest
from .vlm_selection import PromptEnhancementSettings, identity_digest

if TYPE_CHECKING:
    from .config import (
        GenerationEnhancementSettings,
        GenerationPromptTextRecordSettings,
        ResolvedRuntimeSettings,
    )
    from .csv_glossary import CompiledGlossary
    from .merged_vlm_service import MergedTextSession
    from .qwen_client import InlineImageAttachment
    from .text_check import TextReader

    MergedCheckSession = Callable[[float], AbstractAsyncContextManager[MergedTextSession]]

# Protocol-bound mode vocabulary of the generation pipeline: modes that admit a caller
# prompt, and modes that may let the enhancer role write one.
_GENERATION_CALLER_MODES: Final = frozenset({"caller_supplied", "caller_or_vlm"})
# Requirement kinds a rewrite may add as non-mandatory details (an allowlist). COUNT and
# NEGATIVE are never added, and IDENTITY is not a detail: a name read off a reference
# image would become an identity claim the prompt never made.
_ADDABLE_KINDS: Final = frozenset(
    {
        RequirementKind.ENTITY,
        RequirementKind.ATTRIBUTE,
        RequirementKind.RELATION,
        RequirementKind.EVENT,
        RequirementKind.GLOBAL,
    }
)
# Added kinds that bind to entities through ``depends_on`` (safety-bound scope rule).
_BOUND_ADDITIONS: Final = frozenset(
    {RequirementKind.ATTRIBUTE, RequirementKind.RELATION, RequirementKind.EVENT}
)


# Protocol-bound request-stage labels recorded by the VLM evidence sink.
REWRITE_STAGE = "prompt_enhancement"
SAME_INTENT_STAGE = "prompt_enhancement_same_intent"
LEDGER_STAGE = "prompt_enhancement_ledger"
# The closed refusal a local candidate ledger that is incomplete or untrusted ends with.
LEDGER_UNTRUSTED: Final = "candidate_ledger_untrusted"
# The one ledger refusal ``enhancement.untrusted_ledger`` may lift: valid, of this prompt, but
# not trusted.
ORIGINAL_LEDGER_UNTRUSTED: Final = "original_ledger_untrusted"
# Protocol-bound (decision 1071): the lineage row of a rewrite made on an untrusted ledger, the
# reason it is accepted with (its own, so no reader takes it for a ledger-checked rewrite), the
# check that accepted it, and the mark of a check that needs a trusted ledger and did not run.
UNTRUSTED_LEDGER_KEY: Final = "untrusted_ledger"
UNTRUSTED_LEDGER_REWRITE_ACCEPTED: Final = "same_intent_verified_untrusted_ledger"
UNTRUSTED_LEDGER_REWRITE_UNCHANGED: Final = "untrusted_ledger_rewrite_unchanged"
_ACCEPTED_BY_SAME_INTENT: Final = "same_intent"
_CHECK_NOT_APPLICABLE: Final = "not_applicable"
# Protocol-bound: the refusal of such a rewrite when the judge call itself raised. The provider's
# own code stays in ``reason_detail``. The second name marks the attempt until its result is built
# and is never recorded.
SAME_INTENT_CALL_FAILED: Final = "same_intent_call_failed"
_JUDGE_CALL_RAISED: Final = "judge_call_raised"
# Protocol-bound closed reason (decision 760): a rewrite carries text read in a kept reference.
REFERENCE_TEXT_COPIED: Final = "reference_text_copied"
# The redacted client failure codes that may enter lineage are the one closed export of the client
# that raises them (``qwen_client.QWEN_CLIENT_FAILURE_CODES``); this module keeps no copy. A code
# outside it is recorded as ``refused_unknown``.
# Infrastructure deadlines of the local attempt: the managed server did not start, or the GPU
# lease was not granted, in time, or the client teardown overran. They cap the job and take the
# original-prompt fallback (decision 186); no other backend is tried (decision 1011).
ENHANCER_STARTUP_TIMEOUT: Final = "enhancer_startup_timeout"
ENHANCER_SHUTDOWN_TIMEOUT: Final = "enhancer_shutdown_timeout"
# Reasons that mean the enhancement ran out of time (the stage timer, the enhancer's own
# work deadline, a startup or GPU-lease deadline, or a call bound). The pipeline caps a job
# whose enhancement overran; it never reports it as a plain completion.
ENHANCEMENT_OVERRUN_REASONS: Final = frozenset(
    {
        "timeout",
        "same_intent_timeout",
        "refused_deadline_exceeded",
        ENHANCER_STARTUP_TIMEOUT,
        ENHANCER_SHUTDOWN_TIMEOUT,
    }
)
# Fail-closed cap rule (decisions 130, 375, E3): an enhancement that ends without an enhanced
# prompt falls back to the plain prompt, and the job is capped ``enhancement_unavailable`` (an
# overrun keeps its own cap) so it never ends as a plain completion. Only a fallback that
# nothing failed in is exempt: the caller or the profile chose no enhancement and no enhancer
# ran. This is the whole allowlist; every other reason, including one added later or one this
# module has never emitted, caps. A working enhancer whose answer the checks rejected
# (``invalid_output``, ``candidate_*``) is capped too: its plain fallback is a degraded run.
ENHANCEMENT_SKIPPED_REASONS: Final = frozenset({"disabled", "no_enhanced_prompt_supplied"})
ORIGINAL_WITH_REFERENCES: Final = "original_with_references"
# Startup outcomes of the managed server that are deadline overruns, not server defects.
_STARTUP_DEADLINE_OUTCOMES: Final = frozenset({"gpu_lease_timeout", "readiness_deadline_exceeded"})
# A caller that must keep the local attempt's timing even when it cancels this call (the
# generation stage deadline) sets a mutable mapping; ``_local`` fills it as it finishes.
ENHANCEMENT_TIMING_SINK: ContextVar[dict[str, Any] | None] = ContextVar(
    "enhancement_timing_sink", default=None
)
# (shutdown deadline, work deadline) in event-loop time, as the planner provider uses.
EnhancerClientContext = Callable[[float, float], AbstractAsyncContextManager[Any]]


async def _timed[T](timing: dict[str, Any] | None, key: str, call: Awaitable[T]) -> T:
    """Await ``call`` and record its wall seconds under ``key`` even when it fails."""

    began = time.monotonic()
    try:
        return await call
    finally:
        if timing is not None:
            timing[key] = max(0.0, time.monotonic() - began)


def _finite_seconds(value: Any) -> float | None:
    """A recorded duration or ``None``: telemetry never carries NaN, infinity or a negative."""

    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    return float(value) if math.isfinite(value) and value >= 0 else None


class EnhancementOutput(BaseModel):
    """The enhancer's reply: the rewrite and every image number the model says it names.

    ``image_references`` is required in every ``language_fields`` mode (one wire). The code reads
    no number word: a number is accepted only as the model's own statement with a quote that
    ``image_references_problem`` checks structurally.
    """

    model_config = ConfigDict(extra="forbid", frozen=True, hide_input_in_errors=True)
    prompt: StrictStr
    image_references: tuple[EnhancerImageReference, ...]


class SameIntentOutput(BaseModel):
    """Only a bound, explicit same verdict can promote a changed rewrite."""

    model_config = ConfigDict(extra="forbid", strict=True)

    request_sha256: StrictStr
    verdict: Literal["same", "different", "uncertain"]
    # The judge's own one-sentence reason (data for attribution only; the verdict alone gates).
    reason: StrictStr

    @classmethod
    def read(cls, content: str) -> SameIntentOutput:
        return cls.model_validate(
            loads_bounded(
                content,
                max_depth=MAX_STORED_JSON_DEPTH,
                object_pairs_hook=reject_duplicate_keys,
            )
        )


def same_intent_request(
    original: str, candidate: str, template_sha256: str, max_reason_characters: int
) -> dict[str, str | int]:
    pair = {"original_prompt": original, "rewritten_prompt": candidate}
    # The reason bound is a profile value shown to the judge; the binding covers the pair and the
    # template only, so it is unchanged by the bound.
    return (
        pair
        | {"max_reason_characters": max_reason_characters}
        | {"request_sha256": identity_digest(pair | {"template_sha256": template_sha256})}
    )


def same_intent_user_text(request: Mapping[str, str | int]) -> str:
    """The one wire spelling of a judge request; the OpenAI codec rebuilds and compares it."""

    return json.dumps(request, ensure_ascii=False)


def _bounded_record_text(text: str, limit: int) -> tuple[str, bool]:
    """``text`` cut to ``limit`` characters and whether it was cut (lineage record only)."""

    return (text[:limit], True) if len(text) > limit else (text, False)


class GeneratorPromptBudget(Protocol):
    """The selected generator's own tokenizer and configured ceiling."""

    @property
    def identity(self) -> dict[str, str]: ...

    @property
    def limit(self) -> int: ...

    def count(self, prompt: str) -> int: ...


@dataclass(frozen=True, slots=True)
class EnhancementResult:
    enhanced_prompt: str | None
    lineage: dict[str, Any]


@dataclass(frozen=True, slots=True)
class LedgerExtractionLimits:
    """The planner profile's own extraction limits, reused for the candidate ledger."""

    max_response_bytes: int
    # ``requirement_planner.language_fields.max_quote_characters`` in every mode: the bound of the
    # quote that backs an image number the rewrite states (``image_references``, one wire).
    image_reference_max_quote_characters: int
    wire_revision: PlannerWireRevision
    # The same bound under ``required`` only, else None.
    # When set, candidate extraction asks for V27's additional language fields and the
    # candidate ledger carries the same record the planner's ledger does.
    language_fields_max_quote_characters: int | None = None
    merged_check_output_tokens: Mapping[str, int] = field(default_factory=dict)

    def __post_init__(self) -> None:
        bound = self.language_fields_max_quote_characters
        if bound is not None and (type(bound) is not int or bound < 1):
            raise ValueError("language_fields_max_quote_characters must be a positive integer")
        quote_bound = self.image_reference_max_quote_characters
        if type(quote_bound) is not int or quote_bound < 1:
            raise ValueError("image_reference_max_quote_characters must be a positive integer")


def original_ledger_refusal(original: str, ledger: RequirementLedger) -> str | None:
    """Return a precise refusal when the original prompt's ledger cannot anchor a check."""
    try:
        checked = validate_json_bounded(
            RequirementLedger, ledger.model_dump_json(), max_depth=MAX_STORED_JSON_DEPTH
        )
    except (ValueError, TypeError, AttributeError):
        return "original_ledger_invalid"
    if checked.original_prompt_sha256 != hashlib.sha256(original.encode()).hexdigest():
        return "ledger_prompt_mismatch"
    if (
        checked.status != LedgerStatus.COMPLETE
        or checked.coverage_verdict != CoverageVerdict.TRUSTED
    ):
        return ORIGINAL_LEDGER_UNTRUSTED
    return None


def untrusted_ledger_record(ledger: RequirementLedger) -> dict[str, Any]:
    """The lineage row of a rewrite attempt on an untrusted ledger; nothing is accepted yet."""

    return {
        "status": ledger.status.value,
        "coverage_verdict": ledger.coverage_verdict.value,
        "ledger_comparison": _CHECK_NOT_APPLICABLE,
        "candidate_ledger": _CHECK_NOT_APPLICABLE,
        "accepted_by": None,
    }


def untrusted_ledger_rewrite_accepted(lineage: Mapping[str, Any]) -> bool:
    """Whether a lineage states exactly an untrusted-ledger rewrite the judge accepted.

    The statement alone: ``verify_model_text_reading`` recomputes the verdict it rests on.
    """

    row = lineage.get(UNTRUSTED_LEDGER_KEY)
    verdict = lineage.get("same_intent")
    return (
        lineage.get("reason") == UNTRUSTED_LEDGER_REWRITE_ACCEPTED
        and lineage.get("origin") == "vlm"
        and lineage.get("verified") is False
        and lineage.get("ledger_check") == _CHECK_NOT_APPLICABLE
        and lineage.get("candidate_ledger_sha256") is None
        and isinstance(row, Mapping)
        and row.get("ledger_comparison") == _CHECK_NOT_APPLICABLE
        and row.get("candidate_ledger") == _CHECK_NOT_APPLICABLE
        and row.get("accepted_by") == _ACCEPTED_BY_SAME_INTENT
        and isinstance(verdict, Mapping)
        and verdict.get("verdict") == "same"
    )


def _clear_acceptance(lineage: dict[str, Any], *, generation: bool) -> None:
    """A fallback never keeps evidence of an accepted candidate."""

    lineage["verified"] = False
    lineage.pop("model_text_reading", None)
    lineage.pop("model_text_writer", None)
    lineage.pop("model_text_roster", None)
    if generation:
        lineage["added_details"] = []
        for key in ("composed_prompt_refusal", "roster_over_budget"):
            lineage.pop(key, None)
        lineage["composed_prompt_sha256"] = None
        lineage["composed_prompt_fits"] = None


def refused_untrusted_ledger_rewrite(lineage: Mapping[str, Any], reason: str) -> dict[str, Any]:
    """The fallback lineage of an accepted untrusted-ledger rewrite the pipeline did not send.

    The judge's verdict stays as evidence of what ran; nothing states an acceptance any more.
    """

    refused = dict(lineage)
    _clear_acceptance(refused, generation=True)
    return refused | {
        "enhanced_prompt_sha256": None,
        "enhancement_status": "fallback",
        "reason": reason,
        UNTRUSTED_LEDGER_KEY: {**refused[UNTRUSTED_LEDGER_KEY], "accepted_by": None},
    }


def _provenance_record(provenance: PromptTemplateProvenance) -> dict[str, str]:
    return {
        "prompt_id": provenance.prompt_id,
        "revision": provenance.revision,
        "sha256": provenance.sha256,
    }


def _value(text: str) -> str:
    return unicodedata.normalize("NFC", text)


def ledger_mismatch(original: RequirementLedger, candidate: RequirementLedger) -> str | None:
    """Compare a rewrite's ledger with the original's (R-187); None means equivalent.

    Compared: status and verdict (both trusted and complete), the multiset of
    ``(kind, normalized value)`` over all requirements (COUNT and NEGATIVE values
    first, because they invert meaning), the multiset of ``(kind, value, binding
    evidence, dependency targets)``. Excluded: requirement IDs,
    source locators, offsets and excerpt hashes, ledger and prompt IDs, planner attempts
    and diagnostics. Structured field identity uses NFC only; no script is inferred.
    """
    untrusted = _untrusted_ledger(original, candidate)
    if untrusted is not None:
        return untrusted
    inverting = frozenset({RequirementKind.COUNT, RequirementKind.NEGATIVE})
    if _values(original, inverting) != _values(candidate, inverting):
        return "candidate_count_or_negation_differs"
    if _values(original) != _values(candidate):
        return "candidate_requirements_differ"
    if _bindings(original) != _bindings(candidate):
        return "candidate_binding_structure_differs"
    return None


def _untrusted_ledger(original: RequirementLedger, candidate: RequirementLedger) -> str | None:
    for ledger in (original, candidate):
        if (
            ledger.status != LedgerStatus.COMPLETE
            or ledger.coverage_verdict != CoverageVerdict.TRUSTED
        ):
            return LEDGER_UNTRUSTED if ledger is candidate else "original_ledger_untrusted"
    return None


def _values(
    ledger: RequirementLedger, only: frozenset[RequirementKind] | None = None
) -> Counter[tuple[str, str]]:
    return Counter(
        (item.kind.value, _value(item.text))
        for item in ledger.requirements
        if only is None or item.kind in only
    )


def _bindings(
    ledger: RequirementLedger,
) -> Counter[tuple[str, str, str | None, tuple[tuple[str, str], ...], tuple[str, str] | None]]:
    by_id = {item.id: item for item in ledger.requirements}
    return Counter(
        (
            item.kind.value,
            _value(item.text),
            None if item.binding_evidence is None else _value(item.binding_evidence),
            tuple(
                sorted(
                    (by_id[target].kind.value, _value(by_id[target].text))
                    for target in item.depends_on
                )
            ),
            _negative_binding(item.negative_target, by_id),
        )
        for item in ledger.requirements
    )


def _negative_binding(
    target: str | None, by_id: Mapping[str, LedgerRequirement]
) -> tuple[str, str] | None:
    if target is None:
        return None
    if target in ("predicate", "text"):
        return target, ""
    return "entity", _value(by_id[target].text)


def ledger_additive_mismatch(
    original: RequirementLedger, candidate: RequirementLedger
) -> str | None:
    """Compare a generation rewrite's ledger with the original's, allowing added details.

    None means the candidate keeps every original requirement and adds at most
    non-mandatory details of an addable kind inside the allowed scope. The first failing
    rule names the cause: ``count_changed`` (the COUNT multiset differs: a count was
    dropped, changed, duplicated or added), ``negation_added`` (a NEGATIVE requirement not
    in the original), ``requirement_dropped`` (an original NEGATIVE or other requirement is
    missing), ``requirement_changed`` (one is missing while the same kind has a new value),
    ``identity_added`` or ``requirement_kind_not_addable`` (a new requirement of a kind
    outside the allowlist), the scope causes of ``_addition_scope_refusal``,
    or ``binding_changed`` (an original requirement lost or changed its dependency
    structure). Values use NFC as in ``ledger_mismatch``.
    """
    untrusted = _untrusted_ledger(original, candidate)
    if untrusted is not None:
        return untrusted
    inverting = frozenset({RequirementKind.COUNT, RequirementKind.NEGATIVE})
    if _values(original, frozenset({RequirementKind.COUNT})) != _values(
        candidate, frozenset({RequirementKind.COUNT})
    ):
        return "count_changed"
    negatives = frozenset({RequirementKind.NEGATIVE})
    if _values(candidate, negatives) - _values(original, negatives):
        return "negation_added"
    if _values(original, negatives) - _values(candidate, negatives):
        return "requirement_dropped"
    others = frozenset(RequirementKind) - inverting
    missing = _values(original, others) - _values(candidate, others)
    added = _values(candidate, others) - _values(original, others)
    if missing:
        added_kinds = {kind for kind, _text in added}
        if any(kind in added_kinds for kind, _text in missing):
            return "requirement_changed"
        return "requirement_dropped"
    for kind, _text in added:
        added_kind = RequirementKind(kind)
        if added_kind not in _ADDABLE_KINDS:
            if added_kind == RequirementKind.IDENTITY:
                return "identity_added"
            return "requirement_kind_not_addable"
    scope = _addition_scope_refusal(original, candidate, frozenset(added))
    if scope is not None:
        return scope
    if _bindings(original) - _bindings(candidate):
        return "binding_changed"
    return None


def _addition_scope_refusal(
    original: RequirementLedger,
    candidate: RequirementLedger,
    added: frozenset[tuple[str, str]],
) -> str | None:
    """Refuse additions that could contradict a negation or a count of the original.

    A fail-closed allowlist (PM decision pending user review), anchored on the ledger
    and independent of language. When the original has any NEGATIVE requirement no ENTITY
    may be added (``entity_added_in_negation_scope``), and likewise when it has any COUNT
    (``entity_added_beside_count``): a new entity can re-introduce what was excluded or
    exceed what was counted. An added ATTRIBUTE, RELATION or EVENT may bind only to
    entities (``addition_binding_not_entity``) that no original NEGATIVE binds
    (``addition_bound_to_negated_entity``). Binding to a counted entity is allowed
    because the COUNT multiset is already required to be equal. Every candidate copy of
    an added ``(kind, value)`` is checked, so a duplicate cannot hide behind an original.
    """
    kinds = {item.kind for item in original.requirements}
    original_by_id = {item.id: item for item in original.requirements}
    negated_entities = {
        (
            original_by_id[item.negative_target].kind.value,
            _value(original_by_id[item.negative_target].text),
        )
        for item in original.requirements
        if item.negative_target is not None and item.negative_target not in ("predicate", "text")
    }
    candidate_by_id = {item.id: item for item in candidate.requirements}
    for item in candidate.requirements:
        if (item.kind.value, _value(item.text)) not in added:
            continue
        if item.kind == RequirementKind.ENTITY:
            if RequirementKind.NEGATIVE in kinds:
                return "entity_added_in_negation_scope"
            if RequirementKind.COUNT in kinds:
                return "entity_added_beside_count"
        elif item.kind in _BOUND_ADDITIONS:
            for target_id in item.depends_on:
                target = candidate_by_id[target_id]
                if target.kind != RequirementKind.ENTITY:
                    return "addition_binding_not_entity"
                if (target.kind.value, _value(target.text)) in negated_entities:
                    return "addition_bound_to_negated_entity"
    return None


def ledger_added_details(
    original: RequirementLedger, candidate: RequirementLedger
) -> tuple[tuple[str, str], ...]:
    """Return the ``(kind, normalized value)`` requirements a candidate adds, sorted.

    Call it only after ``ledger_additive_mismatch`` returned None. These are non-mandatory
    details: they are recorded as such and never reach a verifier as requirements.
    """
    return tuple(sorted((_values(candidate) - _values(original)).elements()))


def stated_image_indexes(
    text: str, references: Sequence[EnhancerImageReference] = ()
) -> tuple[int, ...]:
    """The sorted distinct image numbers a text names: the code's own tag styles plus the
    numbers the model stated (``image_references``). No number word is read here.
    """
    return tuple(
        sorted({*prompt_image_indexes(text), *(reference.index for reference in references)})
    )


def image_index_refusal(
    text: str,
    reference_count: int,
    *,
    subject: str,
    references: Sequence[EnhancerImageReference] = (),
    max_quote_characters: int | None = None,
) -> str | None:
    """Refuse an image index in a prompt that the code will tag with its own roster.

    The reference roster compiler is the only source of index tokens, so a prompt that
    already names an index would duplicate or contradict it. The index comes from the
    compiler's tag styles (``prompt_image_indexes``) and from ``references``, the numbers
    the model stated for its own rewrite; a caller prompt or an original has no model
    statement and passes none. Every stated reference is machine-checked first
    (``image_references_problem``): a claim that fails the check is refused as
    ``image_reference_invalid`` and recorded as unreliable. ``image_index_unbound`` marks a
    number that names no supplied reference at all (``reference_count`` is how many exist);
    ``contains_image_index`` a number that would collide with the roster. A model that states
    nothing for a prose reference has supplied no semantic evidence: ``None`` here is only a
    structural result. Model-written acceptance also requires the complete Reader 2 receipt.
    """
    if references:
        if max_quote_characters is None:
            raise ValueError("stated image references need max_quote_characters")
        problem = image_references_problem(
            text,
            tuple(references),
            attached_images=reference_count,
            max_quote_characters=max_quote_characters,
        )
        if problem not in (None, IMAGE_INDEX_UNBOUND):
            return f"{subject}_image_reference_invalid"
    indexes = stated_image_indexes(text, references)
    if not indexes:
        return None
    if any(index < 1 or index > reference_count for index in indexes):
        return f"{subject}_image_index_unbound"
    return f"{subject}_contains_image_index"


def _supplied_references(
    references: Sequence[InlineImageAttachment],
) -> tuple[InlineImageAttachment, ...]:
    from .qwen_client import InlineImageAttachment

    items = tuple(references)
    if not all(isinstance(item, InlineImageAttachment) for item in items):
        raise ValueError("references must be InlineImageAttachment values")
    return items


def _reference_refusal(
    supplied: Sequence[InlineImageAttachment], sent: Sequence[InlineImageAttachment]
) -> str | None:
    """Refuse references the enhancer role cannot be shown without ambiguity."""
    if len({item.image_id for item in supplied}) != len(supplied):
        return "reference_images_duplicate"
    # The role reads each label, so a label naming an index would teach it a token.
    if any(prompt_image_indexes(item.label) for item in sent):
        return "reference_label_contains_image_index"
    return None


def prompt_budget_refusal(
    budget: GeneratorPromptBudget,
    prompt: str,
    generator_identity: dict[str, str],
    generator_limit: int,
) -> str | None:
    """Return why ``prompt`` cannot be measured against the generator's own budget."""
    if budget.identity != generator_identity or budget.limit != generator_limit:
        return "generator_token_budget_identity_mismatch"
    try:
        count = budget.count(prompt)
    except Exception:
        return "generator_token_budget_unavailable"
    if type(count) is not int or count <= 0:
        return "generator_token_budget_invalid"
    if count > generator_limit:
        return "generator_token_budget_overflow"
    return None


def check_structured_edit_candidate(
    candidate: str,
    *,
    original: str,
    ledger: RequirementLedger,
    original_format: PromptFormat = PromptFormat.NATURAL_LANGUAGE,
) -> tuple[bool, str]:
    """The edit-side candidate check of the merged step: structured ledger equivalence only.

    No model is called. The candidate must be the original text, or its structured ledger must
    be complete and equivalent to the trusted ledger of the original (strict, as the edit may
    not gain or lose a requirement). Anything else returns the closed refusal reason.
    """

    refusal = original_ledger_refusal(original, ledger)
    if refusal is not None:
        return False, refusal
    if candidate == original:
        return True, "preservation_proven"
    try:
        envelope = build_prompt_envelope(
            prompt_id="enhancement-candidate",
            role=PromptRole.ORIGINAL,
            raw_content=candidate,
            declared_format=original_format,
        )
    except ValueError:
        return False, "candidate_prompt_invalid"
    structured = build_structured_requirement_ledger(envelope)
    if structured.status is not LedgerStatus.COMPLETE:
        return False, "candidate_ledger_structured_incomplete"
    mismatch = ledger_mismatch(ledger, structured)
    if mismatch is not None:
        return False, mismatch
    return True, "ledger_equivalence_verified"


def candidate_ledger_from_reply(
    envelope: PromptEnvelope,
    content: str,
    *,
    response_sha256: str,
    max_response_bytes: int,
    provider_id: str,
    model_id: str,
    runtime_revision: str | None,
    method: ExtractionMethod,
    language_fields_max_quote_characters: int | None = None,
    wire_revision: PlannerWireRevision = "v15",
) -> tuple[RequirementLedger | None, str]:
    """The candidate ledger a model's planner-payload reply describes, or the closed refusal.

    The one reply-to-ledger path of the candidate check: the enhancer (generation) and the merged
    edit rewrite check both call it, carrying the model's coverage declarations. The ledger is
    not yet trusted; the caller compares it and ``ledger_mismatch`` or the edit rules refuse an
    untrusted one. ``language_fields_max_quote_characters`` is set exactly when the profile says
    ``language_fields.mode: required``: the extraction asked for the fields, a reply without them
    keeps an ``absent`` record, and the ledger carries the record (the planner's own path).
    Under ``off`` any field in the reply is refused.
    """

    from .qwen_client import parse_single_json_object

    try:
        raw = parse_single_json_object(content, max_response_bytes)
        if (
            wire_revision == "v16"
            or raw.get("contract_version") == CONTEXTUAL_PLANNER_PAYLOAD_VERSION
        ):
            payload = decode_planner_reply(raw, wire_revision)
        else:
            payload = RequirementPlannerPayload.model_validate(raw)
    except (ValueError, ValidationError):
        return None, "candidate_verification_invalid_json"
    except Exception as error:
        if getattr(error, "code", None) in {"invalid_json_structure", "invalid_json"}:
            return None, "candidate_verification_invalid_json"
        raise
    if refuse_ignored_fields(
        payload, "required" if language_fields_max_quote_characters is not None else "off"
    ) or any(row.count_scope is not None for row in payload.requirements):
        # Off omits the optional language fields; v13 coverage declarations remain required.
        # This extraction never asks for a count scope, so a reply cannot bind one.
        return None, "candidate_verification_invalid_json"
    analysis = analyse_planner_reply(envelope, payload)
    if analysis.outcome is PlannerAttemptOutcome.DOMAIN_FAILURE:
        # The reply's detail overran a protocol bound: it cannot be recorded, so it is refused.
        return None, "candidate_ledger_invalid"
    attempt = PlannerAttemptEvidence(
        provider_id=provider_id,
        model_id=model_id,
        runtime_revision=runtime_revision,
        attempt=PlannerAttemptKind.NORMAL,
        outcome=analysis.outcome,
        response_sha256=response_sha256,
        **analysis.evidence_fields(),
    )
    try:
        extracted = ledger_from_planner_payload(
            original=envelope,
            enhanced=None,
            payload=payload,
            extraction_method=method,
            provider_id=provider_id,
            attempts=(attempt,),
            # T-LEDGER-FOLD: a prompt-enhancement candidate describes an image to generate.
            edit_instruction=False,
            order_verdicts=None,
        )
    except (ValueError, ValidationError):
        return None, "candidate_ledger_invalid"
    if language_fields_max_quote_characters is not None:
        extracted = attach_language_record(
            extracted,
            payload,
            envelope,
            max_quote_characters=language_fields_max_quote_characters,
            source_spans=analysis.source_spans if wire_revision == "v16" else None,
        )
    return extracted, ""


# Protocol-bound call-id prefix of the Gemini enhancer (the provider's ledger row ids).
GEMINI_ENHANCEMENT_CALL_PREFIX: Final = "gemini-prompt-enhancement"


class GeminiEnhancementRefusedError(RuntimeError):
    """The Gemini enhancer refused a call before anything was sent (a closed code, no text)."""

    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


@dataclass(frozen=True, slots=True)
class GeminiEnhancerRoute:
    """The Gemini ``prompt_enhancement`` stage an enhancer runs on (decision 555, 1A).

    ``provider`` is the stage's ``GeminiVlmProvider`` (the window ledger and pinned job list are
    its own); ``allow_cloud`` is the profile's cloud policy at composition;
    ``max_check_input_bytes`` (``verification.max_prompt_bytes``, as the decision-672 rewrite
    check) prices each candidate-ledger check before the rewrite spends and bounds its text.
    """

    provider: Any
    allow_cloud: bool
    max_check_input_bytes: int


class GeminiEnhancementClient:
    """Inline-completion adapter that runs the enhancer's own checks on Gemini output.

    Text only. Every call is admitted again for the job's mode (``generate``) and the ORIGINAL
    prompt's digest, in the calling task: the candidate-ledger call is bound to the original
    prompt too, never to the rewrite it checks. A refusal sends nothing.
    """

    def __init__(
        self,
        route: GeminiEnhancerRoute,
        *,
        job_id: str,
        original_prompt_sha256: str,
        role_cap: int | None,
        deadline: float | None = None,
        check_calls: int = ENHANCER_LEDGER_CALLS,
    ) -> None:
        self._route = route
        self._job_id = job_id
        self._original_sha256 = original_prompt_sha256
        # The profile limit per job of this stage (vlm.enhancement.gemini_max_calls_per_job;
        # None is unlimited, the window ledger still caps every call).
        self._role_cap = role_cap
        self._deadline = deadline
        self._check_calls = check_calls
        # The ledger call id of every call that reached the provider reservation step; the
        # lineage stores only their SHA-256 digests.
        self.call_ids: list[str] = []
        self.image_transfers: list[Any] = []

    @property
    def planner_identity(self) -> tuple[str, str, str]:
        """Provider, model and runtime revision that author a candidate ledger."""

        return (PROVIDER_GEMINI, self._route.provider.model_id, GEMINI_VLM_RUNTIME_REVISION)

    async def request_inline_completion(
        self,
        *,
        system_text: str,
        user_text: str,
        images: Sequence[Any],
        owner_run_id: str,
        stage: str,
        response_schema: Mapping[str, Any],
        timeout_seconds: float | None = None,
        max_output_tokens: int | None = None,
    ) -> Any:
        from .claude_escalation import EscalatedRawResponse
        from .route_a_reply_capture import ReplyCapture
        from .vlm_providers import ProviderImage, ProviderRequest

        if images and stage != REWRITE_STAGE:
            # Decision 755 (C7): only the rewrite reads the references; a ledger call never does.
            raise GeminiEnhancementRefusedError("images_unsupported")
        provider = self._route.provider
        if images:
            # Decision 755 (scenarios 11, 12): refused before any call id or ledger row, never
            # truncated and never retried text-only; the code names the cause.
            capacity = provider.images_per_call
            if capacity == 0:
                raise GeminiEnhancementRefusedError("provider_images_unsupported")
            if len(images) > capacity:
                raise GeminiEnhancementRefusedError("images_over_provider_cap")
        refusal = provider.admission_refusal(
            allow_cloud=self._route.allow_cloud,
            original_prompt_sha256=self._original_sha256,
            mode=GEMINI_VLM_STAGE_MODES[GEMINI_ENHANCEMENT_STAGE],
        )
        if refusal is not None:
            raise GeminiEnhancementRefusedError(str(refusal))
        loop = asyncio.get_running_loop()
        remaining = provider.timeout_seconds
        if timeout_seconds is not None:
            remaining = min(remaining, timeout_seconds)
        deadline = loop.time() + remaining
        if self._deadline is not None:
            deadline = min(deadline, self._deadline)
        call_id = await provider.call_id(self._job_id, f"{owner_run_id}:{stage}")
        request = ProviderRequest(
            call_id=call_id,
            prompt_revision=stage[:128],
            system_text=system_text,
            user_text=user_text,
            schema=response_schema,
            # Closed labels ``REFERENCE:<send order>`` as on the Claude route (decision 755, D1);
            # the provider fits each image to its own transfer bound and refuses an excess count.
            images=tuple(
                ProviderImage(f"REFERENCE:{order}", item.media_type, item.data)
                for order, item in enumerate(images, start=1)
            ),
            max_output_tokens=max_output_tokens,
        )
        check_bytes = self._route.max_check_input_bytes
        if stage == REWRITE_STAGE:
            # Decision 755 (C7, rules 672/673): the rewrite spends only when it and its ledger
            # check fit together, the rewrite priced with the images it really sends.
            shortfall = await provider.rewrite_with_checks_refusal(
                self._job_id, request, self._check_calls, check_bytes
            )
            if shortfall is not None:
                raise GeminiEnhancementRefusedError(f"rewrite_check_capacity_short:{shortfall}")
        elif provider.usd_call(request).input_tokens_upper > check_bytes:
            # The check was priced at this bound before the rewrite spent; a longer one is refused.
            raise GeminiEnhancementRefusedError("ledger_check_over_projection")
        self.call_ids.append(call_id)
        seen = ReplyCapture()
        try:
            reply = await provider.complete(
                request,
                dict,
                job_id=self._job_id,
                deadline=deadline,
                role_cap=self._role_cap,
                seen=seen,
            )
        finally:
            # Original and sent hashes of each image (no bytes), recorded once a request went out.
            self.image_transfers.extend(seen.image_transfers or ())
        if not reply.identity_verified:
            # Billed, but a reply that does not prove the profile's model is no evidence.
            raise GeminiEnhancementRefusedError("model_mismatch")
        return EscalatedRawResponse(reply.content, reply.sha256, provider.model_id)


@dataclass(frozen=True, slots=True)
class ClaudePrimaryRewriteRoute:
    """Decision 755: the named-window Claude rewrite an enhancer runs on (``provider_id`` claude).

    ``controller`` admits the ``prompt_enhancement_primary`` role, ``manifest`` is the grant's
    pinned job list and ``allow_cloud`` is the profile's cloud policy at composition.
    """

    controller: Any
    manifest: Any
    allow_cloud: bool


# Closed lineage codes of the decision-755 rewrite's output bound (D4): the reply was cut by the
# profile's ``max_output_tokens``; generation then uses the plain prompt (decision 186).
REWRITE_OUTPUT_TRUNCATED: Final = "rewrite_output_truncated"

# The ledger's reservation refusal codes (the merged edit check keeps its own copy).
_ESCALATION_BUDGET_REFUSALS: Final = frozenset(
    {
        PlannerEscalationFailureCode.BUDGET_EXHAUSTED,
        PlannerEscalationFailureCode.USD_BUDGET_EXHAUSTED,
        PlannerEscalationFailureCode.ARM_WINDOW_EXHAUSTED,
    }
)


def _rewrite_cut_record(
    error: Exception, bound: int | None, *, openai_wire_api: str | None = None
) -> dict[str, Any] | None:
    """The record of a rewrite reply cut at its profile bound, or ``None`` for another failure.

    Local: the client's closed ``truncated_response`` (finish ``length``) with the usage of the
    reply when one arrived; Gemini: the provider's ``OUTPUT_TRUNCATED`` (finish ``MAX_TOKENS``);
    OpenAI, named by ``openai_wire_api``: the same code with the stop word of that wire API.
    Only a bounded rewrite call maps here; any other cut keeps its own failure code.
    """

    from .qwen_client import QwenClientError
    from .requirement_planner import PlannerProviderError

    if bound is None:
        return None
    if isinstance(error, QwenClientError) and error.code == "truncated_response":
        replies = getattr(error, "raw_responses", ()) or ()
        usage = getattr(replies[0], "usage", None) if replies else None
        return {
            "provider_id": "local",
            "finish_reason": "length",
            "max_output_tokens": bound,
            "completion_tokens": getattr(usage, "completion_tokens", None),
            "prompt_tokens": getattr(usage, "prompt_tokens", None),
        }
    if (
        isinstance(error, PlannerProviderError)
        and error.escalation_failure_code is PlannerEscalationFailureCode.OUTPUT_TRUNCATED
    ):
        provider_id, finish_reason = PROVIDER_GEMINI, "MAX_TOKENS"
        if openai_wire_api is not None:
            provider_id = PROVIDER_OPENAI
            finish_reason = (
                "length" if openai_wire_api == "chat_completions" else "max_output_tokens"
            )
        return {
            "provider_id": provider_id,
            "finish_reason": finish_reason,
            "max_output_tokens": bound,
            "completion_tokens": None,
            "prompt_tokens": None,
        }
    return None


class PromptEnhancer:
    """Separately budgeted calls inside one lease, with no repair and no model ownership."""

    def __init__(
        self,
        settings: PromptEnhancementSettings,
        *,
        client_context: EnhancerClientContext | None,
        call_identity: dict[str, Any],
        project_root: Path,
        limits: LedgerExtractionLimits | None,
        cleanup_timeout_seconds: float,
        generation: GenerationEnhancementSettings | None = None,
        gemini: GeminiEnhancerRoute | None = None,
        model_text_reader: ModelTextReader | None = None,
        claude_primary: ClaudePrimaryRewriteRoute | None = None,
        openai_route: ResolvedRuntimeSettings | None = None,
        reference_text_reader: ReferenceImageTextReader | None = None,
        attesting_providers: tuple[str, ...] = (),
        prompt_text_record: GenerationPromptTextRecordSettings | None = None,
        glossary: CompiledGlossary | None = None,
        backend: VlmBackendDefinition | None = None,
    ) -> None:
        self.settings = PromptEnhancementSettings.model_validate(settings.model_dump())
        self._backend = backend
        # None (the default) records no rewritten text: the opt-in is the profile's, never implied.
        self._prompt_text_record = prompt_text_record
        self._glossary = glossary
        on_gemini = self.settings.provider_id == PROVIDER_GEMINI
        on_claude = self.settings.provider_id == PROVIDER_CLAUDE
        on_openai = self.settings.provider_id == PROVIDER_OPENAI
        if (openai_route is not None and not on_openai) or (
            on_openai
            and (client_context is not None or gemini is not None or claude_primary is not None)
        ):
            raise ValueError("the enhancer route must be the provider vlm.enhancement names")
        if (claude_primary is not None and not on_claude) or (
            on_claude and (client_context is not None or gemini is not None)
        ):
            # Decision 755 (C3): the Claude primary rewrite is the one author; no local lease and
            # no Gemini route beside it (decision 1011: one backend, no fallback).
            raise ValueError("the enhancer route must be the provider vlm.enhancement names")
        if (gemini is not None and not on_gemini) or (on_gemini and client_context is not None):
            # A route beside a local profile, or a local lease beside a Gemini profile, would run
            # the enhancer on a provider the profile does not name.
            raise ValueError("the enhancer route must be the provider vlm.enhancement names")
        self._gemini = gemini
        self._claude_primary = claude_primary
        self._openai_route = openai_route
        self._model_text_reader = model_text_reader
        self._reference_text_reader = reference_text_reader
        self._attesting_providers = attesting_providers
        self._generation: GenerationEnhancementSettings | None = None
        if generation is not None:
            from .config import GenerationEnhancementSettings

            self._generation = GenerationEnhancementSettings.model_validate(generation.model_dump())
        self._managed_clients: Any = None
        self._context = client_context
        self._setup_reason = "enhancer_instance_unavailable"
        self._limits = limits
        self._cleanup_seconds = float(cleanup_timeout_seconds)
        # Snapshot evidence inputs before awaiting or accepting concurrent calls.
        self._identity_json = json.dumps(call_identity, allow_nan=False)
        renderer = VlmPromptRenderer(project_root)
        system_text, provenance = renderer.prompt_enhancer_system()
        self._system_text = system_text
        self._system_prompt = _provenance_record(provenance)
        self._same_intent_prompt = (
            renderer.rewrite_same_intent_system() if self.settings.same_intent.enabled else None
        )
        # One approved template per generator family, resolved once from configuration.
        self._family_prompts: dict[str, tuple[str, dict[str, str]]] = {}
        if self._generation is not None:
            for family, prompt_id in self._generation.prompt_ids.items():
                text, family_provenance = renderer.generation_enhancer_system(prompt_id)
                self._family_prompts[family] = (text, _provenance_record(family_provenance))

    @property
    def mode(self) -> str:
        """The configured mode: the generation setting when present, else the role setting."""
        return self.settings.mode if self._generation is None else self._generation.mode

    @property
    def can_check_with_vlm(self) -> bool:
        """Whether this enhancer can ask a VLM to extract an existing candidate's ledger.

        The named Claude primary route writes the prompt and checks its structured ledger.
        A VLM check dispatched through a merged session belongs to that session.
        """

        return (self._context is not None or self._gemini is not None) and self._limits is not None

    @property
    def generation_pipeline(self) -> bool:
        """True when built with generation settings, which ``enhance`` then requires."""
        return self._generation is not None

    @property
    def _verify_caller(self) -> bool:
        if self._generation is not None:
            return self._generation.verify_caller_supplied
        return self.settings.verify_caller_supplied

    @property
    def _untrusted_ledger_check(self) -> bool:
        """Whether the profile lets the role rewrite on an untrusted ledger (decision 1071)."""

        generation = self._generation
        return generation is not None and generation.untrusted_ledger == "same_intent_check"

    @classmethod
    def from_resolved(
        cls,
        resolved: Any,
        *,
        managed_clients: Any = None,
        generation: GenerationEnhancementSettings | None = None,
        gemini_client_factory: Any = None,
        gemini_secret_loader: Any = None,
        model_text_reader: ModelTextReader | None = None,
        text_readers: Sequence[TextReader] | None = None,
    ) -> PromptEnhancer:
        from contextlib import asynccontextmanager

        from .config import ConfigurationError
        from .qwen_client import (
            async_managed_qwen_client_pool_from_settings,
            async_qwen_client_from_settings,
        )
        from .vlm_backends import local_backend_override
        from .vlm_selection import (
            backend_descriptor,
            connection_payload,
            role_call_identity,
            role_settings,
        )

        selection = resolved.settings.vlm
        if selection is None:
            raise ValueError("VLM enhancement selection is not configured")
        enhancement = selection.enhancement
        planner = resolved.settings.requirement_planner
        if model_text_reader is None:
            from .requirement_runtime import configured_model_text_reader

            model_text_reader = configured_model_text_reader(
                resolved,
                managed_clients=managed_clients,
                gemini_client_factory=gemini_client_factory,
                secret_loader=gemini_secret_loader,
            )
        limits = (
            None
            if planner is None
            else LedgerExtractionLimits(
                max_response_bytes=planner.max_response_bytes,
                image_reference_max_quote_characters=planner.language_fields.max_quote_characters,
                wire_revision=planner.wire_revision,
                language_fields_max_quote_characters=(
                    planner.language_fields.max_quote_characters
                    if planner.language_fields.mode == "required"
                    else None
                ),
                merged_check_output_tokens={
                    provider_id: block.max_output_tokens
                    for provider_id, block in (
                        (PROVIDER_CLAUDE, resolved.settings.claude),
                        (PROVIDER_GEMINI, resolved.settings.gemini_vlm),
                        (PROVIDER_OPENAI, resolved.settings.openai_vlm),
                    )
                    if block is not None
                },
            )
        )
        # The pool belongs to the planner profile, so its cleanup budget bounds ours.
        cleanup = 0.0 if planner is None else planner.cleanup_timeout_seconds
        root = resolved.project_paths.root
        # The profile's own opt-in decides whether a refused rewrite's text reaches the record.
        pipeline_settings = resolved.settings.generation_pipeline
        text_record = None if pipeline_settings is None else pipeline_settings.prompt_text_record
        glossary: CompiledGlossary | None = getattr(resolved, "glossary", None)
        backend = bound_backend(resolved.settings, "prompt_enhancement")
        override = local_backend_override(
            resolved.settings, "prompt_enhancement", "prompt_enhancer"
        )
        configured_descriptor = (
            selection.descriptor("prompt_enhancer")
            if override is None
            else backend_descriptor(resolved.settings, "prompt_enhancer", override)
        )
        configured = {"configured_descriptor": configured_descriptor.model_dump(mode="json")}

        def unavailable(reason: str, identity: dict[str, Any]) -> PromptEnhancer:
            instance = cls(
                enhancement,
                client_context=None,
                call_identity=identity,
                project_root=root,
                limits=limits,
                cleanup_timeout_seconds=cleanup,
                generation=generation,
                model_text_reader=model_text_reader,
                glossary=glossary,
                backend=backend,
            )
            instance._setup_reason = reason
            return instance

        # The generation settings, when given, replace the role's mode and verify option.
        mode = enhancement.mode if generation is None else generation.mode
        verify = (
            enhancement.verify_caller_supplied
            if generation is None
            else generation.verify_caller_supplied
        )
        if mode == "off" or (mode == "caller_supplied" and not verify):
            return unavailable("enhancer_instance_unavailable", configured)
        if limits is None:
            return unavailable("enhancer_planner_not_configured", configured)
        reference_text_reader: ReferenceImageTextReader | None = None
        if generation is not None and generation.reference_text_check:
            # Decision 760: only the configured text_verification readers read reference text.
            from .ocr_client import OcrClientError, text_readers_from_settings

            try:
                readers = (
                    text_readers_from_settings(resolved) if text_readers is None else text_readers
                )
                reference_text_reader = ReferenceImageTextReader(
                    readers, cloud_authorized=resolved.settings.policy.allow_cloud
                )
            except (OcrClientError, ValueError):
                return unavailable("reference_text_reader_unavailable", configured)
        if enhancement.provider_id == PROVIDER_GEMINI:
            block = resolved.settings.gemini_vlm
            identity = {
                "identity_source": "configured_gemini_vlm_stage",
                "descriptor": {
                    "provider_id": PROVIDER_GEMINI,
                    "model_id": None if block is None else block.model,
                    "runtime_revision": GEMINI_VLM_RUNTIME_REVISION,
                },
                "stage": GEMINI_ENHANCEMENT_STAGE,
            }
            if block is None or not block.enabled or GEMINI_ENHANCEMENT_STAGE not in block.stages:
                return unavailable("enhancer_gemini_unavailable", identity)
            try:
                # Lazy: the module imports ``google-genai``; a missing SDK is a setup refusal.
                from .gemini_vlm_provider import gemini_provider_from_settings
                from .vlm_providers import ProviderSetupError

                provider = gemini_provider_from_settings(
                    resolved,
                    stage=GEMINI_ENHANCEMENT_STAGE,
                    model_id=block.model,
                    call_prefix=GEMINI_ENHANCEMENT_CALL_PREFIX,
                    client_factory=gemini_client_factory,
                    secret_loader=gemini_secret_loader,
                )
            except (ImportError, ProviderSetupError):
                return unavailable("enhancer_gemini_unavailable", identity)
            return cls(
                enhancement,
                client_context=None,
                call_identity=identity,
                project_root=root,
                limits=limits,
                cleanup_timeout_seconds=cleanup,
                generation=generation,
                gemini=GeminiEnhancerRoute(
                    provider,
                    resolved.settings.policy.allow_cloud is True,
                    resolved.settings.verification.max_prompt_bytes,
                ),
                model_text_reader=model_text_reader,
                reference_text_reader=reference_text_reader,
                attesting_providers=resolved.settings.verification.attesting_providers,
                prompt_text_record=text_record,
                glossary=glossary,
                backend=backend,
            )
        if enhancement.provider_id == PROVIDER_OPENAI:
            from .openai_vlm_settings import SDK_VERSION

            block = resolved.settings.openai_vlm
            if block is None or backend is None or backend.provider != PROVIDER_OPENAI:
                return unavailable("enhancer_setup_unsupported", configured)
            return cls(
                enhancement,
                client_context=None,
                call_identity={
                    "descriptor": {
                        "provider_id": PROVIDER_OPENAI,
                        "model_id": block.model,
                        "runtime_revision": f"openai-{SDK_VERSION}",
                    }
                },
                project_root=root,
                limits=limits,
                cleanup_timeout_seconds=cleanup,
                generation=generation,
                openai_route=resolved,
                model_text_reader=model_text_reader,
                reference_text_reader=reference_text_reader,
                attesting_providers=resolved.settings.verification.attesting_providers,
                prompt_text_record=text_record,
                glossary=glossary,
                backend=backend,
            )
        if enhancement.provider_id == PROVIDER_CLAUDE:
            # Decision 755: the named-window Claude rewrite; no local lease is composed.
            from .claude_arm_manifest import load_named_primary_manifest
            from .claude_capabilities import ClaudeSetupError
            from .claude_escalation import escalation_controller_from_settings
            from .claude_settings import CLAUDE_PRIMARY_REWRITE_ROLE

            claude = resolved.settings.claude
            descriptor: dict[str, Any] = {
                "provider_id": PROVIDER_CLAUDE,
                "model_id": None if claude is None else claude.model_id,
                "runtime_revision": None,
            }
            claude_identity: dict[str, Any] = {
                "identity_source": "configured_claude_primary_rewrite",
                "descriptor": descriptor,
            }
            try:
                controller = escalation_controller_from_settings(
                    resolved, CLAUDE_PRIMARY_REWRITE_ROLE
                )
                if controller is None or claude is None:
                    return unavailable("enhancer_claude_primary_unavailable", claude_identity)
                manifest = load_named_primary_manifest(resolved.project_paths, claude)
            except (ClaudeSetupError, ConfigurationError, OSError, ValueError):
                return unavailable("enhancer_claude_primary_unavailable", claude_identity)
            descriptor["runtime_revision"] = controller.runtime_revision
            return cls(
                enhancement,
                client_context=None,
                call_identity=claude_identity,
                project_root=root,
                limits=limits,
                cleanup_timeout_seconds=cleanup,
                generation=generation,
                model_text_reader=model_text_reader,
                reference_text_reader=reference_text_reader,
                attesting_providers=resolved.settings.verification.attesting_providers,
                prompt_text_record=text_record,
                claude_primary=ClaudePrimaryRewriteRoute(
                    controller, manifest, resolved.settings.policy.allow_cloud is True
                ),
                glossary=glossary,
                backend=backend,
            )
        try:
            selected = role_settings(resolved, "prompt_enhancer", backend_role=override)
        except ConfigurationError:
            # A tampered or stale credential context is a refusal, not an unsupported setup.
            return unavailable("enhancer_credential_context_refused", configured)
        except ValueError:
            return unavailable("enhancer_setup_unsupported", configured)
        clients: Any = None
        context: EnhancerClientContext | None = None
        if selected.settings.require_vision().deployment_mode == "managed_local":
            if managed_clients is not None:
                identity = role_call_identity(resolved, "prompt_enhancer", backend_role=override)
                if managed_clients.connection_digest != identity_digest(
                    connection_payload(selected.settings.require_vision())
                ):
                    return unavailable("planner_instance_identity_mismatch", identity)
                clients = async_managed_qwen_client_pool_from_settings(
                    selected,
                    pool=managed_clients.pool,
                    stage="prompt_enhancer",
                    backend_role=override,
                )
                if clients.cleanup_reserve_seconds >= cleanup:
                    return unavailable("enhancer_cleanup_budget_insufficient", identity)
                context = clients.lease
        else:

            @asynccontextmanager
            async def external_context(_shutdown_deadline: float, _work_deadline: float) -> Any:
                async with async_qwen_client_from_settings(
                    selected, stage="prompt_enhancer", backend_role=override
                ) as client:
                    yield client

            context = external_context
        instance = cls(
            enhancement,
            client_context=context,
            call_identity=role_call_identity(resolved, "prompt_enhancer", backend_role=override),
            project_root=root,
            limits=limits,
            cleanup_timeout_seconds=cleanup,
            generation=generation,
            model_text_reader=model_text_reader,
            reference_text_reader=reference_text_reader,
            attesting_providers=resolved.settings.verification.attesting_providers,
            prompt_text_record=text_record,
            glossary=glossary,
            backend=backend,
        )
        instance._managed_clients = clients
        return instance

    async def close(self) -> None:
        if self._managed_clients is not None:
            await self._managed_clients.drain_cleanup()

    def verify_model_text_reading(
        self,
        *,
        candidate: str,
        lineage: Mapping[str, Any],
        roster: tuple[str, ...],
        request_sha256: str,
        allow_cloud: bool,
        merged_writer: ReaderIdentity | None,
        original: str | None = None,
    ) -> bool:
        """Recompute a stored enhancement receipt using current configured policy; no calls."""
        from .model_text_reader import MODEL_TEXT_TEMPLATE_SHA256

        configured = self._model_text_reader
        if configured is None:
            return False
        if (
            UNTRUSTED_LEDGER_KEY in lineage
            or lineage.get("reason") == UNTRUSTED_LEDGER_REWRITE_ACCEPTED
        ) and not (
            untrusted_ledger_rewrite_accepted(lineage)
            and self._same_intent_prompt is not None
            and self._untrusted_ledger_check
            and original not in (None, candidate)
        ):
            # Decision 1071: this verdict is the rewrite's only check, so it must be recomputable
            # (below) under a profile that still admits it.
            return False
        try:
            claimed = lineage["model_text_writer"]
            writer = ReaderIdentity(claimed["provider_id"], claimed["model_id"])
            if lineage.get("origin") == "merged_vlm":
                if merged_writer is None or writer != merged_writer:
                    return False
            elif lineage.get("origin") == "vlm":
                identity = loads_bounded(self._identity_json, max_depth=MAX_STORED_JSON_DEPTH)
                descriptor = identity.get("descriptor", identity.get("configured_descriptor", {}))
                allowed = {(descriptor.get("provider_id"), descriptor.get("model_id"))}
                if self._gemini is not None:
                    allowed.add((PROVIDER_GEMINI, self._gemini.provider.model_id))
                if self._claude_primary is not None:
                    allowed.add((PROVIDER_CLAUDE, self._claude_primary.controller.model_id))
                if (writer.provider_id, writer.model_id) not in allowed:
                    return False
                if self._same_intent_prompt is not None and (
                    original is None
                    or (
                        original != candidate
                        and not self._verify_same_intent(
                            original, candidate, writer.model_id, lineage
                        )
                    )
                ):
                    return False
            else:
                return False
            if tuple(lineage["model_text_roster"]) != roster:
                return False
            receipt = ReadingReceipt.model_validate(lineage["model_text_reading"])
            return verify_receipt(
                receipt,
                fields=(ModelTextField("enhancer.candidate", candidate, writer, ()),),
                roster=roster,
                settings=configured.settings,
                reader=configured.reader,
                request_sha256=request_sha256,
                template_sha256=MODEL_TEXT_TEMPLATE_SHA256,
                allow_cloud=allow_cloud,
                max_envelope_bytes=configured.max_envelope_bytes,
            )
        except (KeyError, TypeError, ValueError):
            return False

    def _verify_same_intent(
        self, original: str, candidate: str, model_id: str, lineage: Mapping[str, Any]
    ) -> bool:
        assert self._same_intent_prompt is not None
        _, provenance = self._same_intent_prompt
        record = lineage.get("same_intent")
        provider_id = self.settings.provider_id
        if (
            not may_attest(provider_id, self._attesting_providers)
            or not isinstance(record, Mapping)
            or record.get("provider_id") != provider_id
            or record.get("model_id") != model_id
            or record.get("verdict") != "same"
            or lineage.get("verification_prompt") != _provenance_record(provenance)
        ):
            return False
        reason_limit = self.settings.same_intent.max_reason_characters
        assert reason_limit is not None
        binding = same_intent_request(original, candidate, provenance.sha256, reason_limit)[
            "request_sha256"
        ]
        content = record.get("response_json")
        if (
            record.get("request_sha256") != binding
            or not isinstance(content, str)
            or hashlib.sha256(content.encode("utf-8")).hexdigest() != record.get("response_sha256")
        ):
            return False
        reply = SameIntentOutput.read(content)
        return reply.request_sha256 == binding and reply.verdict == "same"

    async def enhance(
        self,
        original: str,
        *,
        supplied: str | None = None,
        ledger: RequirementLedger | None,
        budget: GeneratorPromptBudget | None,
        generator_identity: dict[str, str],
        generator_limit: int,
        request_id: str,
        original_format: PromptFormat = PromptFormat.NATURAL_LANGUAGE,
        references: Sequence[InlineImageAttachment] = (),
        generator_family: str | None = None,
        compose: Callable[[str], str] | None = None,
        escalation_job_id: str | None = None,
        merged_candidate: str | None = None,
        merged_structured_only: bool = True,
        merged_image_references: tuple[EnhancerImageReference, ...] | None = None,
        merged_writer_identity: ReaderIdentity | None = None,
        merged_check_session: MergedCheckSession | None = None,
        glossary_hints: Mapping[str, str] | None = None,
        allow_cloud: bool = False,
        media_authority: GenerationMediaAuthority | None = None,
    ) -> EnhancementResult:
        """Resolve the prompt to generate from; a failure is a recorded plain-prompt fallback.

        ``merged_candidate`` (R3-MERGED-VLM) is the prompt the merged VLM step wrote: no rewrite
        call is made and it goes through the same index, budget, ledger and composition checks.
        With ``merged_structured_only`` the ledger check uses the structured ledger alone (no
        lease, no second VLM call; an uncovered rewrite falls back); otherwise a candidate the
        structured ledger cannot cover is checked by one planner-style call on the accepted
        author's route. The caller decides whether the configured mode admits a merged candidate.
        ``merged_image_references`` is the list of image numbers the merged reply stated for that
        candidate (required with ``merged_candidate``, refused otherwise): it is machine-checked
        like the rewrite's own list.

        ``escalation_job_id`` names the job whose named-window admission the Claude primary
        rewrite shares with every other role (decision 755); the request id is used when absent.

        ``references``, ``generator_family`` and ``compose`` belong to the generation
        pipeline and need ``GenerationEnhancementSettings``. ``references`` are the allocated
        images in roster order; the enhancer role sees the first ``max_reference_images``. A
        template in ``REFERENCED_NAMES_PROMPT_IDS`` also gets the unique labels of all of them
        as ``referenced_names`` (decision 1090): their looks come from the pictures.
        ``generator_family`` selects the template. ``compose`` maps a candidate to the
        final prompt the generator receives (the candidate plus the code-owned reference
        roster); its token count is measured against the generator budget.
        """
        mode = self.mode
        generation = self._generation
        if generation is None and (references or generator_family is not None or compose):
            raise ValueError("references, generator_family and compose need generation settings")
        supplied_references: tuple[InlineImageAttachment, ...] = ()
        system_text, system_prompt = self._system_text, self._system_prompt
        if generation is not None:
            if generator_family is None or generator_family not in self._family_prompts:
                raise ValueError("generator_family is not a configured generator family")
            system_text, system_prompt = self._family_prompts[generator_family]
            supplied_references = _supplied_references(references)
        # Every supplied reference counts, also one whose image the role is not shown.
        referenced_names = (
            tuple(dict.fromkeys(item.label for item in supplied_references))
            if system_prompt["prompt_id"] in REFERENCED_NAMES_PROMPT_IDS
            else ()
        )
        identity = loads_bounded(self._identity_json, max_depth=MAX_STORED_JSON_DEPTH)
        descriptor = identity.get("descriptor", identity.get("configured_descriptor", {}))
        lineage: dict[str, Any] = {
            "mode": mode,
            "origin": "none",
            "verified": False,
            "original_prompt_sha256": hashlib.sha256(original.encode()).hexdigest(),
            "candidate_prompt_sha256": None,
            "enhanced_prompt_sha256": None,
            "original_ledger_sha256": None if ledger is None else ledger.sha256,
            "candidate_ledger_sha256": None,
            "calls": 0,
            "verification_calls": 0,
            "role_identity": identity,
            "enhancer_provider_id": descriptor.get("provider_id"),
            "enhancer_model_id": descriptor.get("model_id"),
            "runtime_revision": descriptor.get("runtime_revision"),
            "call_budget": self.settings.calls_per_request,
            "verification_call_budget": self.settings.verification_calls_per_request,
            "enhancer_prompt": system_prompt,
            "verification_prompt": None,
            "generator_identity_sha256": identity_digest(generator_identity),
            "generator_token_limit": generator_limit,
            "enhancement_status": "fallback",
        }
        if generation is not None:
            lineage |= {
                "ledger_check": generation.ledger_check,
                "generator_family": generator_family,
                "references_available": len(supplied_references),
                "reference_images": [],
                "references_omitted": 0,
                "added_details": [],
                "composed_prompt_sha256": None,
                "composed_prompt_fits": None,
            }

        def result(reason: str, prompt: str | None = None) -> EnhancementResult:
            if prompt is not None and "model_text_reading" in lineage:
                try:
                    current_model_text_session().require_active()
                except ModelTextReadingError as error:
                    reason, prompt = error.code, None
                    if error.detail is not None:
                        lineage["reason_detail"] = error.detail
            if lineage.pop(_JUDGE_CALL_RAISED, False):
                # An overrun keeps an overrun reason, so the job keeps the timeout cap.
                lineage["reason_detail"] = reason
                reason = (
                    "same_intent_timeout"
                    if reason in ENHANCEMENT_OVERRUN_REASONS
                    else SAME_INTENT_CALL_FAILED
                )
            lineage["reason"] = reason
            if UNTRUSTED_LEDGER_KEY in lineage:
                lineage[UNTRUSTED_LEDGER_KEY]["accepted_by"] = (
                    None if prompt is None else _ACCEPTED_BY_SAME_INTENT
                )
            if prompt is not None:
                lineage["enhancement_status"] = "accepted"
                lineage["enhanced_prompt_sha256"] = hashlib.sha256(prompt.encode()).hexdigest()
            else:
                _clear_acceptance(lineage, generation=generation is not None)
            return EnhancementResult(prompt, dict(lineage))

        caller_modes = _GENERATION_CALLER_MODES if generation is not None else {"caller_supplied"}
        merged = merged_candidate is not None
        if merged != (merged_image_references is not None):
            raise ValueError("merged_image_references go with a merged candidate and only with it")
        if self.settings.provider_id == PROVIDER_OPENAI and merged:
            return result("openai_enhancement_unsupported")
        if merged:
            if generation is None or supplied is not None:
                raise ValueError(
                    "a merged candidate needs generation settings and no caller prompt"
                )
            assert merged_candidate is not None
            supplied = merged_candidate
            lineage["origin"] = "merged_vlm"
            lineage["ledger_check"] = "strict"
            lineage["candidate_prompt_sha256"] = hashlib.sha256(supplied.encode()).hexdigest()
            lineage["merged_candidate_check"] = (
                "structured_only" if merged_structured_only else "structured_then_vlm"
            )
        elif supplied is not None:
            if mode not in caller_modes:
                raise ValueError(
                    "an enhanced prompt is accepted only in "
                    + (" or ".join(sorted(caller_modes)) + " mode")
                )
            lineage["origin"] = "caller"
            lineage["candidate_prompt_sha256"] = hashlib.sha256(supplied.encode()).hexdigest()
        elif mode == "off":
            return result("disabled")
        elif mode == "caller_supplied":
            return result("no_enhanced_prompt_supplied")
        else:
            lineage["origin"] = "vlm"
        if (
            generation is not None
            and generation.with_references == "original"
            and supplied_references
        ):
            return result(ORIGINAL_WITH_REFERENCES)
        needs_check = lineage["origin"] in {"vlm", "merged_vlm"} or self._verify_caller
        if not needs_check:
            # R-188: a caller-supplied prompt is trusted unless the check is required.
            assert supplied is not None
            if generation is not None:
                refusal = image_index_refusal(
                    supplied, len(supplied_references), subject="candidate"
                )
                if refusal is not None:
                    lineage["image_index_tokens"] = list(stated_image_indexes(supplied))
                    return result(refusal)
            if budget is not None:
                reason = self._budget_refusal(budget, supplied, generator_identity, generator_limit)
                if reason is not None:
                    return result(reason)
            try:
                self._record_composition(
                    lineage, compose, supplied, budget, generator_identity, generator_limit
                )
            except Exception as error:
                return result(self._failure_reason(error))
            return result("caller_supplied_trusted", supplied)
        if ledger is None:
            return result("original_ledger_unavailable")
        refusal = original_ledger_refusal(original, ledger)
        ledger_untrusted = (
            refusal == ORIGINAL_LEDGER_UNTRUSTED
            and self._untrusted_ledger_check
            and lineage["origin"] == "vlm"
        )
        if refusal is not None and not ledger_untrusted:
            return result(refusal)
        if ledger_untrusted:
            lineage["ledger_check"] = _CHECK_NOT_APPLICABLE
            lineage[UNTRUSTED_LEDGER_KEY] = untrusted_ledger_record(ledger)
            if self._same_intent_prompt is None:
                # The loader refuses this profile; a hand-built enhancer spends no rewrite call.
                return result("same_intent_unavailable")
        if budget is None:
            return result("generator_token_budget_unavailable")
        if budget.identity != generator_identity or budget.limit != generator_limit:
            return result("generator_token_budget_identity_mismatch")
        sent_references: tuple[InlineImageAttachment, ...] = ()
        if generation is not None and lineage["origin"] in {"vlm", "merged_vlm"}:
            # A token already in the original names no reference of this roster (the code
            # owns the tags), and no rewrite could keep it, so the role is not called.
            refusal = image_index_refusal(
                original, len(supplied_references), subject="original_prompt"
            )
            if refusal is not None:
                lineage["image_index_tokens"] = list(stated_image_indexes(original))
                return result(refusal)
            sent_references = supplied_references[: generation.max_reference_images]
            # A rewrite that is told the referenced names reads every label, not only those
            # of the images it is shown.
            labels_read = (
                supplied_references if referenced_names and not merged else sent_references
            )
            refusal = _reference_refusal(supplied_references, labels_read)
            if refusal is not None:
                return result(refusal)
            if merged:
                # The merged call showed no reference image: the candidate is checked as text.
                sent_references = ()
            capacity = backend_image_refusal(self._backend, len(sent_references))
            if capacity is not None:
                return result(capacity)
        # A merged check may use its own session or just the structured ledger.
        has_merged_check = merged and (merged_structured_only or merged_check_session is not None)
        if merged and not has_merged_check:
            return result(self._setup_reason)
        if (
            self._context is None
            and self._gemini is None
            and self._openai_route is None
            and (self._claude_primary is None or merged)
            and not has_merged_check
        ):
            return result(self._setup_reason)
        if self._limits is None:
            return result("enhancer_planner_not_configured")
        job_id = escalation_job_id or request_id
        if allow_cloud is True and model_text_session_bound():
            try:
                session = current_model_text_session()
            except ModelTextReadingError as error:
                return result(error.code)
            allow_cloud = (
                session.allow_cloud is True
                and session.request_sha256 == lineage["original_prompt_sha256"]
                and (not session.generation or session.request_id == job_id)
            )
        if not merged and self._openai_route is not None:
            if (
                allow_cloud is not True
                or self._openai_route.settings.policy.allow_cloud is not True
            ):
                return result("openai_cloud_not_allowed")
            if supplied is not None:
                return result("openai_enhancement_unsupported")
            disclosed = supplied_references if referenced_names else sent_references
            if disclosed and not external_media_permitted(
                media_authority,
                job_id=job_id,
                prompt_sha256=lineage["original_prompt_sha256"],
                references=(item.sha256 for item in disclosed),
            ):
                return result(CLOUD_MEDIA_NOT_AUTHORIZED)
        if not merged and (self._gemini is not None or self._claude_primary is not None):
            provider = self.settings.provider_id
            route = self._gemini if self._gemini is not None else self._claude_primary
            assert route is not None
            if allow_cloud is not True or route.allow_cloud is not True:
                return result(f"{provider}_cloud_not_allowed")
            if sent_references and not external_media_permitted(
                media_authority,
                job_id=job_id,
                prompt_sha256=lineage["original_prompt_sha256"],
                references=(item.sha256 for item in sent_references),
            ):
                return result(CLOUD_MEDIA_NOT_AUTHORIZED)
        resolved_glossary_hints: dict[str, str] | None = None
        if lineage["origin"] == "vlm":
            if glossary_hints is not None:
                resolved_glossary_hints = {
                    key: value
                    for key, value in glossary_hints.items()
                    if isinstance(key, str) and key and isinstance(value, str) and value
                }
                if resolved_glossary_hints:
                    lineage["glossary"] = {
                        "sha256": None if self._glossary is None else self._glossary.sha256,
                        "render_mode": (
                            None if self._glossary is None else self._glossary.render_mode
                        ),
                        "match_count": len(resolved_glossary_hints),
                    }
            elif self._glossary is not None:
                matched_hints = self._glossary.hints(original)
                if matched_hints:
                    resolved_glossary_hints = {item.matched: item.target for item in matched_hints}
                lineage["glossary"] = {
                    "sha256": self._glossary.sha256,
                    "render_mode": self._glossary.render_mode,
                    "match_count": len(matched_hints),
                }
        call_kwargs: dict[str, Any] = {
            "original": original,
            "supplied": supplied,
            "ledger": ledger,
            "ledger_untrusted": ledger_untrusted,
            "budget": budget,
            "generator_identity": generator_identity,
            "generator_limit": generator_limit,
            "request_id": request_id,
            "original_format": original_format,
            "system_text": system_text,
            "references": sent_references,
            "reference_count": len(supplied_references),
            "compose": compose,
            "image_references": merged_image_references or (),
            "reference_roster": tuple(item.sha256 for item in supplied_references),
            "model_writer": merged_writer_identity,
            # Decision 760: one read per reference image for the whole job (every attempt).
            "reference_text_cache": {},
            "glossary_hints": resolved_glossary_hints,
            "referenced_names": referenced_names,
            "allow_cloud": allow_cloud,
            "media_authority": media_authority,
            "media_job_id": job_id,
        }
        if merged and merged_structured_only:
            return await self._check_merged_structured(call_kwargs, lineage, result)
        if merged and merged_check_session is not None:
            try:
                prompt, reason = await self._calls(
                    None,
                    **call_kwargs,
                    work_deadline=asyncio.get_running_loop().time() + self.settings.timeout_seconds,
                    lineage=lineage,
                    merged_check_session=merged_check_session,
                )
            except Exception as error:
                return result(self._failure_reason(error), None)
            return result(reason, prompt)
        if self._gemini is not None:
            # Decision 555 (1A): the profile's one author. No local lease, no Claude, no fallback
            # to another provider; a failure is the recorded plain-prompt fallback. Decision 755
            # (C7): the references go with the rewrite; the window's image budget is checked at
            # load and by the provider, which refuses an excess (never a text-only resend).
            prompt, reason = await self._gemini_attempt(call_kwargs, lineage, job_id)
            return result(reason, prompt)
        if self._claude_primary is not None:
            # Decision 755 (C3): the one author, images included; no local lease, no recheck and
            # no other provider after a failure: a failure is the recorded plain prompt (186).
            prompt, reason = await self._claude_primary_attempt(call_kwargs, lineage, job_id)
            return result(reason, prompt)
        if self.settings.provider_id == PROVIDER_OPENAI:
            prompt, reason = await self._openai_attempt(call_kwargs, lineage, job_id)
            return result(reason, prompt)
        # Decision 1011: the one local backend; a failure is the recorded plain-prompt fallback.
        outcome = await self._local(call_kwargs, lineage)
        return result(outcome[1], outcome[0])

    async def _openai_attempt(
        self, call_kwargs: dict[str, Any], lineage: dict[str, Any], job_id: str
    ) -> tuple[str | None, str]:
        from .openai_audit_enhancement import ENHANCEMENT_STAGE, EnhancementClient, role_provider
        from .openai_vlm_ledger import LedgerError
        from .openai_vlm_settings import Mode
        from .requirement_planner import PlannerProviderError
        from .resources import run_non_abandonable_thread
        from .vlm_providers import ProviderSetupError

        resolved = self._openai_route
        output_bound = self.settings.rewrite_max_output_tokens
        if resolved is None or resolved.settings.openai_vlm is None or output_bound is None:
            return None, "enhancer_setup_unsupported"
        block = resolved.settings.openai_vlm
        mode: Mode = "edit" if call_kwargs["ledger"].edit_job is not None else "generate"
        lineage["enhancer_provider_id"] = PROVIDER_OPENAI
        lineage["enhancer_model_id"] = block.model
        deadline = asyncio.get_running_loop().time() + self.settings.timeout_seconds
        client = None
        try:
            client = EnhancementClient(
                await run_non_abandonable_thread(role_provider, resolved, ENHANCEMENT_STAGE, mode),
                job_id=job_id,
                original=call_kwargs["original"],
                allow_cloud=call_kwargs["allow_cloud"],
                timeout_seconds=self.settings.call_timeout_seconds,
                deadline=deadline,
                check_output_tokens=(
                    self.settings.max_output_tokens
                    if self._same_intent_prompt is None
                    else self.settings.same_intent.max_output_tokens
                ),
                same_intent_prompt=self._same_intent_prompt,
            )
            async with asyncio.timeout_at(deadline):
                return await self._calls(
                    client,
                    **call_kwargs,
                    work_deadline=deadline,
                    lineage=lineage,
                    rewrite_max_output_tokens=output_bound,
                )
        except (ProviderSetupError, LedgerError):
            return None, "openai_enhancement_setup_refused"
        except PlannerProviderError as error:
            if error.escalation_failure_code is PlannerEscalationFailureCode.OUTPUT_TRUNCATED:
                # ``_calls`` names a cut rewrite. Here the check of the rewrite was cut.
                return None, "openai_enhancement_" + error.escalation_failure_code.value
            if error.escalation_failure_code in _ESCALATION_BUDGET_REFUSALS:
                return None, "openai_enhancement_budget_exhausted"
            if error.outcome == PlannerAttemptOutcome.DEADLINE_EXCEEDED:
                return None, "refused_deadline_exceeded"
            return None, "openai_enhancement_" + error.outcome.value
        except TimeoutError:
            return None, "timeout"
        except Exception as error:
            return None, self._failure_reason(error)
        finally:
            if client is not None:
                lineage["calls"] = int(client.attempted_rewrite)
                lineage["verification_calls"] = int(client.attempted_check)
                lineage["reference_image_transfers"] = [
                    dict(item) for item in client.image_transfers
                ]
                await client.release_check()

    async def _local(
        self, call_kwargs: dict[str, Any], lineage: dict[str, Any]
    ) -> tuple[str | None, str]:
        """The bounded local attempt; every failure becomes a fallback reason."""

        assert self._context is not None
        loop = asyncio.get_running_loop()
        began = loop.time()
        work_deadline = began + self.settings.timeout_seconds
        shutdown_deadline = work_deadline + self._cleanup_seconds
        outcome: tuple[str | None, str] = (None, "enhancer_failed")
        # The supervisor fills ``startup`` when this lease starts the server (GPU wait, load).
        startup: dict[str, Any] = {}
        timing: dict[str, Any] = {}
        token = STARTUP_TIMING.set(startup)
        shared_token = SHARED_STARTUP_BUDGET.set(True)
        timer = "none"
        entered: float | None = None
        calls_done = calls_failed = False
        try:
            async with asyncio.timeout_at(shutdown_deadline):
                async with self._context(shutdown_deadline, work_deadline) as client:
                    entered = loop.time()
                    try:
                        async with asyncio.timeout_at(work_deadline):
                            try:
                                outcome = await self._calls(
                                    client,
                                    **call_kwargs,
                                    work_deadline=work_deadline,
                                    lineage=lineage,
                                    timing=timing,
                                    rewrite_max_output_tokens=(
                                        self.settings.rewrite_max_output_tokens
                                    ),
                                )
                            except Exception:
                                calls_failed = True
                                raise
                            calls_done = True
                    except TimeoutError:
                        outcome = (None, "timeout")
                        timer = "work_deadline"
        except TimeoutError:
            # A work-deadline timeout already decided the outcome (the model ran out of
            # time); only an otherwise unexplained overrun is the infrastructure's. A loop
            # stall can make both deadlines due in one iteration: both timers then cancel
            # the task, the inner one re-raises ``CancelledError`` instead of ``TimeoutError``
            # and only this outer handler sees it. The work deadline is the earlier one, so
            # calls that had started and neither returned nor failed ran out of time first.
            if entered is not None and not (calls_done or calls_failed):
                outcome, timer = (None, "timeout"), "work_deadline"
            elif timer != "work_deadline":
                reason = ENHANCER_STARTUP_TIMEOUT if entered is None else ENHANCER_SHUTDOWN_TIMEOUT
                outcome, timer = (None, reason), "shutdown_deadline"
        except asyncio.CancelledError:
            # The pipeline's stage timer (or a job cancel) ended the attempt from outside.
            outcome, timer = (None, "cancelled"), "cancelled"
            raise
        except ValidationError:
            outcome = (None, "invalid_output")
        except Exception as error:
            if startup.get("startup_outcome") in _STARTUP_DEADLINE_OUTCOMES:
                # A startup or GPU-lease deadline is an overrun, not a server defect and not
                # a local model failure.
                outcome = (None, ENHANCER_STARTUP_TIMEOUT)
                timer = (
                    "work_deadline"
                    if startup.get("startup_bounded_by_work_deadline")
                    else str(startup["startup_outcome"])
                )
            elif timer == "work_deadline":
                # The work deadline already decided the outcome; a later teardown error
                # (cleanup past its reserve) does not relabel it.
                pass
            else:
                outcome = (None, self._failure_reason(error))
                if outcome[1] == "refused_deadline_exceeded" and entered is None:
                    # The lease pre-check found no time left: no call ran.
                    outcome, timer = (None, ENHANCER_STARTUP_TIMEOUT), "lease_deadline"
                elif outcome[1] == "refused_deadline_exceeded" and calls_done:
                    # The calls returned; the client teardown overran its reserve.
                    outcome, timer = (None, ENHANCER_SHUTDOWN_TIMEOUT), "cleanup_deadline"
                elif outcome[1] in ENHANCEMENT_OVERRUN_REASONS:
                    timer = "call_deadline"
        finally:
            STARTUP_TIMING.reset(token)
            SHARED_STARTUP_BUDGET.reset(shared_token)
            reader_failure = timing.get("candidate_reader_failure")
            if reader_failure is not None:
                outcome = (None, reader_failure)
            record = {
                "reason": outcome[1],
                "timer_fired": timer,
                "local_total_seconds": _finite_seconds(loop.time() - began),
                "lease_acquire_seconds": _finite_seconds(
                    None if entered is None else entered - began
                ),
                "server_started": bool(startup.get("server_started", False)),
                "startup_outcome": startup.get("startup_outcome"),
                "gpu_lease_wait_seconds": _finite_seconds(startup.get("gpu_lease_wait_seconds")),
                "vlm_load_seconds": _finite_seconds(startup.get("vlm_load_seconds")),
                "rewrite_call_seconds": _finite_seconds(timing.get("rewrite_call_seconds")),
                "ledger_call_seconds": _finite_seconds(timing.get("ledger_call_seconds")),
                "configured": {
                    "timeout_seconds": self.settings.timeout_seconds,
                    "call_timeout_seconds": self.settings.call_timeout_seconds,
                    "deadline_margin_seconds": self.settings.deadline_margin_seconds,
                    "cleanup_seconds": self._cleanup_seconds,
                    "startup_timeout_seconds": _finite_seconds(
                        startup.get("startup_timeout_seconds")
                    ),
                },
            }
            lineage["timing"] = record
            sink = ENHANCEMENT_TIMING_SINK.get()
            if sink is not None:
                sink["timing"] = record
        return outcome

    async def _claude_primary_attempt(
        self, call_kwargs: dict[str, Any], lineage: dict[str, Any], job_id: str
    ) -> tuple[str | None, str]:
        """Decision 755: one image-aware Claude rewrite; every failure is a closed reason.

        The same-intent verdict uses the same named role and job admission as the rewrite.
        """

        from .claude_call_ledger import ClaudeBudgetExhaustedError, ClaudeLedgerError
        from .claude_capabilities import ClaudeSetupError
        from .claude_escalation import ClaudePrimaryRewriteClient
        from .requirement_planner import PlannerProviderError

        route = self._claude_primary
        assert route is not None
        lineage["enhancer_provider_id"] = PROVIDER_CLAUDE
        lineage["enhancer_model_id"] = route.controller.model_id
        lineage["runtime_revision"] = route.controller.runtime_revision
        work_deadline = asyncio.get_running_loop().time() + self.settings.timeout_seconds
        try:
            client = ClaudePrimaryRewriteClient(
                route.controller,
                route.manifest,
                job_id=job_id,
                original_prompt_sha256=lineage["original_prompt_sha256"],
                allow_cloud=route.allow_cloud is True and call_kwargs.get("allow_cloud") is True,
                rewrite_stage=REWRITE_STAGE,
                deadline=work_deadline,
                same_intent_stage=SAME_INTENT_STAGE,
                same_intent=self.settings.same_intent,
            )
        except ClaudeSetupError:
            return None, "claude_setup_refused"
        refusal = client.admission_refusal()
        if refusal is not None:
            return None, f"claude_{refusal}"
        try:
            try:
                async with asyncio.timeout_at(work_deadline):
                    return await self._calls(
                        client,
                        **call_kwargs,
                        work_deadline=work_deadline,
                        lineage=lineage,
                    )
            finally:
                # Original and sent hashes, sizes and media types of each image (no bytes).
                lineage["reference_image_transfers"] = [
                    dict(item) for item in client.image_transfers
                ]
        except TimeoutError:
            return None, "timeout"
        except PlannerProviderError as error:
            code = error.escalation_failure_code
            if code is PlannerEscalationFailureCode.OUTPUT_TRUNCATED:
                lineage["rewrite_output_bound"] = {"finish_reason": "max_tokens"}
                return None, REWRITE_OUTPUT_TRUNCATED
            return None, f"claude_{(code or error.outcome).value}"
        except ClaudeSetupError:
            return None, "claude_setup_refused"
        except ClaudeBudgetExhaustedError:
            return None, "claude_rewrite_check_capacity_short"
        except ClaudeLedgerError:
            return None, "claude_ledger_refused"
        except ValidationError:
            return None, "invalid_output"
        except Exception as error:
            return None, self._failure_reason(error)

    async def _gemini_attempt(
        self, call_kwargs: dict[str, Any], lineage: dict[str, Any], job_id: str
    ) -> tuple[str | None, str]:
        """Run the same calls and checks through the Gemini stage; no source is trusted.

        Every failure is a closed reason (no reply text, prompt or credential in it).
        """

        from .requirement_planner import PlannerProviderError
        from .vlm_providers import ProviderSetupError

        route = self._gemini
        assert route is not None
        # The lineage names the author of this attempt: the profile's Gemini stage.
        lineage["enhancer_provider_id"] = PROVIDER_GEMINI
        lineage["enhancer_model_id"] = route.provider.model_id
        lineage["runtime_revision"] = GEMINI_VLM_RUNTIME_REVISION
        work_deadline = asyncio.get_running_loop().time() + self.settings.timeout_seconds
        client = GeminiEnhancementClient(
            replace(
                route,
                allow_cloud=route.allow_cloud is True and call_kwargs.get("allow_cloud") is True,
            ),
            job_id=job_id,
            original_prompt_sha256=lineage["original_prompt_sha256"],
            role_cap=self.settings.gemini_max_calls_per_job,
            deadline=work_deadline,
            check_calls=(
                self.settings.same_intent.max_calls_per_job
                if self.settings.same_intent.enabled
                else ENHANCER_LEDGER_CALLS
            ),
        )
        try:
            try:
                async with asyncio.timeout_at(work_deadline):
                    return await self._calls(
                        client,
                        **call_kwargs,
                        work_deadline=work_deadline,
                        lineage=lineage,
                        rewrite_max_output_tokens=self.settings.rewrite_max_output_tokens,
                    )
            finally:
                lineage["gemini_call_ids"] = [
                    hashlib.sha256(call_id.encode("utf-8")).hexdigest()
                    for call_id in client.call_ids
                ]
        except TimeoutError:
            return None, "timeout"
        except GeminiEnhancementRefusedError as error:
            return None, f"gemini_{error.code}"
        except PlannerProviderError as error:
            code = error.escalation_failure_code
            return None, f"gemini_{(code or error.outcome).value}"
        except ProviderSetupError:
            return None, "gemini_setup_refused"
        except ValidationError:
            return None, "invalid_output"
        except Exception as error:
            return None, self._failure_reason(error)

    def _budget_refusal(
        self,
        budget: GeneratorPromptBudget,
        prompt: str | None,
        generator_identity: dict[str, str],
        generator_limit: int,
    ) -> str | None:
        assert prompt is not None
        return prompt_budget_refusal(budget, prompt, generator_identity, generator_limit)

    def _record_composition(
        self,
        lineage: dict[str, Any],
        compose: Callable[[str], str] | None,
        candidate: str,
        budget: GeneratorPromptBudget | None,
        generator_identity: dict[str, str],
        generator_limit: int,
    ) -> None:
        """Measure the composed prompt (candidate plus roster) against the generator budget.

        Generation only. An overflow does not reject the candidate: the caller drops the
        roster and the references and generates from the candidate alone
        (``roster_over_budget``). A composed prompt that cannot be measured (no composer or
        no budget) is recorded as not fitting with ``composed_prompt_unmeasured``, so
        ``composed_prompt_fits`` is True only for a measured fit. A composer that raises
        propagates; the callers turn it into a plain-prompt fallback.
        """
        if self._generation is None:
            return
        if compose is None or budget is None:
            lineage["composed_prompt_fits"] = False
            lineage["composed_prompt_refusal"] = "composed_prompt_unmeasured"
            return
        composed = compose(candidate)
        refusal = prompt_budget_refusal(budget, composed, generator_identity, generator_limit)
        lineage["composed_prompt_sha256"] = hashlib.sha256(composed.encode()).hexdigest()
        lineage["composed_prompt_fits"] = refusal is None
        if refusal is not None:
            lineage["composed_prompt_refusal"] = refusal
            lineage["roster_over_budget"] = refusal == "generator_token_budget_overflow"

    def _remaining(self, work_deadline: float) -> float:
        remaining = work_deadline - asyncio.get_running_loop().time()
        if remaining <= 0:
            raise TimeoutError
        return min(self.settings.call_timeout_seconds, remaining)

    async def _check_merged_structured(
        self,
        call_kwargs: dict[str, Any],
        lineage: dict[str, Any],
        result: Callable[[str, str | None], EnhancementResult],
    ) -> EnhancementResult:
        """Check a merged candidate with the structured ledger alone: no lease, no model call."""

        work_deadline = asyncio.get_running_loop().time() + self.settings.timeout_seconds
        try:
            prompt, reason = await self._calls(
                None,
                **call_kwargs,
                work_deadline=work_deadline,
                lineage=lineage,
                structured_only=True,
            )
        except Exception as error:
            return result(self._failure_reason(error), None)
        return result(reason, prompt)

    async def _calls(
        self,
        client: Any,
        *,
        original: str,
        supplied: str | None,
        ledger: RequirementLedger,
        ledger_untrusted: bool,
        budget: GeneratorPromptBudget,
        generator_identity: dict[str, str],
        generator_limit: int,
        request_id: str,
        original_format: PromptFormat,
        work_deadline: float,
        lineage: dict[str, Any],
        system_text: str,
        references: Sequence[InlineImageAttachment],
        reference_count: int,
        compose: Callable[[str], str] | None,
        reference_roster: tuple[str, ...],
        model_writer: ReaderIdentity | None,
        image_references: tuple[EnhancerImageReference, ...] = (),
        timing: dict[str, Any] | None = None,
        structured_only: bool = False,
        merged_check_session: MergedCheckSession | None = None,
        rewrite_max_output_tokens: int | None = None,
        reference_text_cache: dict[str, tuple[str, ...]] | None = None,
        glossary_hints: Mapping[str, str] | None = None,
        referenced_names: tuple[str, ...] = (),
        allow_cloud: bool = False,
        media_authority: GenerationMediaAuthority | None = None,
        media_job_id: str = "",
    ) -> tuple[str | None, str]:
        generation = self._generation
        candidate = supplied
        if candidate is None:
            # The job can expire while the selected cloud adapter is prepared. Recheck the
            # exact media before its first request, also after the earlier whole-attempt gate.
            disclosed = (
                reference_roster
                if self._openai_route is not None and referenced_names
                else tuple(item.sha256 for item in references)
            )
            if (
                disclosed
                and (
                    self._gemini is not None
                    or self._claude_primary is not None
                    or self._openai_route is not None
                )
                and not external_media_permitted(
                    media_authority,
                    job_id=media_job_id,
                    prompt_sha256=lineage["original_prompt_sha256"],
                    references=disclosed,
                )
            ):
                return None, CLOUD_MEDIA_NOT_AUTHORIZED
            lineage["calls"] = ENHANCER_REWRITE_CALLS
            if generation is not None:
                lineage["reference_images"] = [
                    {
                        "order": order,
                        "label": item.label,
                        "image_id": item.image_id,
                        "sha256": item.sha256,
                        "media_type": item.media_type,
                        "width": item.width,
                        "height": item.height,
                    }
                    for order, item in enumerate(references, start=1)
                ]
                lineage["references_omitted"] = reference_count - len(references)
            bound = (
                {}
                if rewrite_max_output_tokens is None
                else {"max_output_tokens": rewrite_max_output_tokens}
            )
            # Protocol-bound: the message is the plain prompt, or JSON once it carries data.
            rewrite_data: dict[str, Any] = {}
            if referenced_names:
                rewrite_data["referenced_names"] = list(referenced_names)
            if glossary_hints:
                rewrite_data["glossary_hints"] = dict(glossary_hints)
            rewrite_user_text = (
                json.dumps(
                    {"original_prompt": original, **rewrite_data},
                    ensure_ascii=False,
                    sort_keys=True,
                    separators=(",", ":"),
                    allow_nan=False,
                )
                if rewrite_data
                else original
            )
            try:
                raw = await _timed(
                    timing,
                    "rewrite_call_seconds",
                    client.request_inline_completion(
                        system_text=system_text,
                        user_text=rewrite_user_text,
                        images=tuple(references),
                        owner_run_id=request_id,
                        stage=REWRITE_STAGE,
                        response_schema=EnhancementOutput.model_json_schema(),
                        timeout_seconds=self._remaining(work_deadline),
                        **bound,
                    ),
                )
            except Exception as error:
                route = self._openai_route
                block = None if route is None else route.settings.openai_vlm
                cut = _rewrite_cut_record(
                    error,
                    rewrite_max_output_tokens,
                    openai_wire_api=None if block is None else block.wire_api,
                )
                if cut is None:
                    raise
                # Decision 755 (D4): a reply cut at the bound is refused even when its prefix
                # parses; no retry of any kind, generation uses the plain prompt (186).
                lineage["rewrite_output_bound"] = cut
                return None, REWRITE_OUTPUT_TRUNCATED
            output = validate_json_bounded(
                EnhancementOutput, raw.content, max_depth=MAX_STORED_JSON_DEPTH
            )
            candidate = output.prompt
            image_references = output.image_references
            actual_model = getattr(raw, "model_identity", None)
            if (
                actual_model != lineage.get("enhancer_model_id")
                or not actual_model
                or not isinstance(lineage.get("enhancer_provider_id"), str)
                or not lineage["enhancer_provider_id"]
            ):
                return None, "candidate_writer_identity_unverified"
            model_writer = ReaderIdentity(str(lineage["enhancer_provider_id"]), actual_model)
            lineage["candidate_prompt_sha256"] = hashlib.sha256(candidate.encode()).hexdigest()
        if generation is not None:
            # Wire claims and invisible controls can refuse before spending a reading call.
            # An empty structural claim still needs Reader 2 before any acceptance below.
            assert self._limits is not None
            refusal = image_index_refusal(
                candidate,
                reference_count,
                subject="candidate",
                references=image_references,
                max_quote_characters=self._limits.image_reference_max_quote_characters,
            )
            if refusal is not None:
                lineage["image_index_tokens"] = list(
                    stated_image_indexes(candidate, image_references)
                )
                return None, refusal
        same_intent_applies = ledger_untrusted or (
            lineage["origin"] == "vlm"
            and (self.settings.same_intent.enabled or self._claude_primary is not None)
        )
        read_candidate: Callable[[], Awaitable[str | None]] | None = None
        if lineage["origin"] in {"vlm", "merged_vlm"}:
            if self._model_text_reader is None or model_writer is None:
                return None, "model_text_reader_unavailable"
            read_candidate = partial(
                self._read_candidate,
                self._model_text_reader,
                candidate,
                model_writer,
                image_references,
                reference_roster,
                lineage,
                timing,
            )
        # An unchanged rewrite of a trusted ledger is accepted without the same-intent check, and
        # its consumer needs the reader's receipt, so there the reader always runs first.
        same_intent_first = (
            self.settings.rewrite_check_order == "same_intent_first"
            and read_candidate is not None
            and same_intent_applies
            and (ledger_untrusted or candidate != original)
        )
        if read_candidate is not None and not same_intent_first:
            refusal = await read_candidate()
            if refusal is not None:
                return None, refusal
        refusal = self._budget_refusal(budget, candidate, generator_identity, generator_limit)
        if refusal is not None:
            return None, refusal
        if ledger_untrusted and candidate == original:
            # Nothing was rewritten and no judge ran, so there is no rewrite to accept.
            return None, UNTRUSTED_LEDGER_REWRITE_UNCHANGED
        if candidate == original:
            self._record_composition(
                lineage, compose, candidate, budget, generator_identity, generator_limit
            )
            lineage["verified"] = True
            return candidate, "preservation_proven"
        if same_intent_first:
            assert read_candidate is not None
            refusal = await self._check_same_intent(
                client, original, candidate, request_id, work_deadline, lineage
            )
            if refusal is None:
                refusal = await read_candidate()
            if refusal is not None:
                return None, refusal
        if generation is not None and generation.reference_text_check:
            text_refusal = await self._reference_text_refusal(
                candidate,
                original,
                references,
                reference_text_cache,
                lineage,
                allow_cloud=allow_cloud,
                media_authority=media_authority,
                job_id=media_job_id,
            )
            if text_refusal is not None:
                return None, text_refusal
        if same_intent_applies:
            if not same_intent_first:
                reason = await self._check_same_intent(
                    client, original, candidate, request_id, work_deadline, lineage
                )
                if reason is not None:
                    return None, reason
            self._record_composition(
                lineage, compose, candidate, budget, generator_identity, generator_limit
            )
            if ledger_untrusted:
                return candidate, UNTRUSTED_LEDGER_REWRITE_ACCEPTED
            lineage["verified"] = True
            return candidate, "same_intent_verified"
        extracted, reason = await self._candidate_ledger(
            client,
            candidate=candidate,
            original_format=original_format,
            request_id=request_id,
            work_deadline=work_deadline,
            lineage=lineage,
            timing=timing,
            structured_only=structured_only,
            merged_check_session=merged_check_session,
        )
        if extracted is None:
            return None, reason
        return self._judge_candidate(
            candidate,
            ledger,
            extracted,
            lineage=lineage,
            compose=compose,
            budget=budget,
            generator_identity=generator_identity,
            generator_limit=generator_limit,
        )

    async def _read_candidate(
        self,
        reader: ModelTextReader,
        candidate: str,
        writer: ReaderIdentity,
        image_references: tuple[EnhancerImageReference, ...],
        reference_roster: tuple[str, ...],
        lineage: dict[str, Any],
        timing: dict[str, Any] | None,
    ) -> str | None:
        """Read the rewrite with the model text reader and keep its receipt, or name the refusal.

        The reader's own call share is first checked here, after the rewrite call: the Claude
        capacity preview before that call covers the rewrite role only. A spent reader share
        therefore costs one rewrite call, and the rewrite is still refused.
        """
        try:
            with bound_model_text_candidate() as attempt:
                receipt = await read_model_text_async(
                    reader,
                    (
                        ModelTextField(
                            "enhancer.candidate",
                            candidate,
                            writer,
                            tuple(item.index for item in image_references),
                        ),
                    ),
                    reference_roster,
                )
                attempt.require_active()
        except ModelTextReadingError as error:
            if error.detail is not None:
                lineage["reason_detail"] = error.detail
            if timing is not None:
                # Lease teardown can report its own error after the read has failed.
                timing["candidate_reader_failure"] = error.code
            return error.code
        if receipt.fields[0].presence != "absent":
            return "candidate_contains_image_index"
        lineage["model_text_reading"] = receipt.model_dump(mode="json")
        lineage["model_text_writer"] = {
            "provider_id": writer.provider_id,
            "model_id": writer.model_id,
        }
        lineage["model_text_roster"] = list(reference_roster)
        return None

    async def _check_same_intent(
        self,
        client: Any,
        original: str,
        candidate: str,
        request_id: str,
        work_deadline: float,
        lineage: dict[str, Any],
    ) -> str | None:
        config = self.settings.same_intent
        provider_id = self.settings.provider_id
        if self._same_intent_prompt is None:
            return "same_intent_unavailable"
        if not may_attest(provider_id, self._attesting_providers):
            return "same_intent_provider_unlisted"
        if lineage["verification_calls"] >= config.max_calls_per_job:
            return "same_intent_budget_exhausted"
        system_text, provenance = self._same_intent_prompt
        reason_limit = config.max_reason_characters
        candidate_limit = config.max_rejected_candidate_characters
        if reason_limit is None or candidate_limit is None:
            return "same_intent_unavailable"
        request = same_intent_request(original, candidate, provenance.sha256, reason_limit)
        binding = str(request["request_sha256"])
        timeout = min(config.timeout_seconds, work_deadline - asyncio.get_running_loop().time())
        if timeout <= 0:
            return "same_intent_timeout"
        lineage["verification_calls"] += 1
        lineage["verification_call_budget"] = config.max_calls_per_job
        lineage["verification_prompt"] = _provenance_record(provenance)
        try:
            async with asyncio.timeout(timeout):
                raw = await client.request_inline_completion(
                    system_text=system_text,
                    user_text=same_intent_user_text(request),
                    images=(),
                    owner_run_id=request_id,
                    stage=SAME_INTENT_STAGE,
                    response_schema=SameIntentOutput.model_json_schema(),
                    timeout_seconds=timeout,
                    max_output_tokens=config.max_output_tokens,
                )
        except TimeoutError:
            return "same_intent_timeout"
        except Exception:
            # The route's own handler maps the error to its closed code; the mark tells the result
            # that the judge failed, not the rewrite. A trusted-ledger record keeps its old reason.
            if UNTRUSTED_LEDGER_KEY in lineage:
                lineage[_JUDGE_CALL_RAISED] = True
            raise
        if getattr(raw, "model_identity", None) != lineage.get("enhancer_model_id"):
            return "same_intent_identity_unverified"
        response_sha256 = hashlib.sha256(raw.content.encode("utf-8")).hexdigest()
        if response_sha256 != raw.sha256:
            return "same_intent_binding_mismatch"
        try:
            verdict = SameIntentOutput.read(raw.content)
        except ValueError:
            return "same_intent_reply_invalid"
        if verdict.request_sha256 != binding:
            return "same_intent_binding_mismatch"
        reason, reason_cut = _bounded_record_text(verdict.reason, reason_limit)
        record: dict[str, Any] = {
            "provider_id": provider_id,
            "model_id": raw.model_identity,
            "request_sha256": binding,
            "response_sha256": response_sha256,
            "response_json": raw.content,
            "verdict": verdict.verdict,
            "reason": reason,
            "reason_truncated": reason_cut,
        }
        text_record = self._prompt_text_record
        if verdict.verdict != "same" and text_record is not None and text_record.enabled:
            # Decision 567: the rewritten prompt text reaches the job record only under the
            # ``prompt_text_record`` opt-in (the refused rewrite's digest is already in
            # ``candidate_prompt_sha256``). Keep it beside the judge's reason, so a wrong rewrite
            # and a wrong judgement can be told apart: cut to the profile's character bound, then
            # named, never cut, when its UTF-8 size exceeds the record's ``max_bytes``.
            text, text_cut = _bounded_record_text(candidate, candidate_limit)
            if len(text.encode("utf-8", "surrogatepass")) > text_record.max_bytes:
                from .config import PROMPT_TEXT_TOO_LARGE

                record["rejected_candidate_omitted"] = PROMPT_TEXT_TOO_LARGE
            else:
                record["rejected_candidate"] = text
                record["rejected_candidate_truncated"] = text_cut
        lineage["same_intent"] = record
        if verdict.verdict != "same":
            return f"same_intent_{verdict.verdict}"
        return None

    async def _reference_text_refusal(
        self,
        candidate: str,
        original: str,
        references: Sequence[InlineImageAttachment],
        cache: dict[str, tuple[str, ...]] | None,
        lineage: dict[str, Any],
        *,
        allow_cloud: bool,
        media_authority: GenerationMediaAuthority | None,
        job_id: str,
    ) -> str | None:
        """Decision 760: refuse a rewrite that copies text read in a reference the rewrite saw.

        Only runs when the profile's ``reference_text_check`` is true. The record row holds
        hashes, reader ids and counts, never the read text; the row stays when the rewrite is
        refused, so the plain-prompt fallback names the cause.
        """

        generation = self._generation
        assert generation is not None and generation.reference_text_min_span_bytes is not None
        min_span = generation.reference_text_min_span_bytes
        row: dict[str, Any] = {
            "status": "no_reference",
            "min_span_bytes": min_span,
            "readers": [],
            "images": [],
        }
        lineage["reference_text_check"] = row
        if not references:
            return None
        reader = self._reference_text_reader
        if reader is None:
            # The loader refuses this profile without readers; a hand-built enhancer fails closed.
            row["status"] = "reader_unavailable"
            return REFERENCE_TEXT_UNREADABLE
        row["readers"] = list(reader.reader_ids)
        prompt_sha256 = hashlib.sha256(original.encode()).hexdigest()
        if not reader.permitted(
            (item.sha256 for item in references),
            allow_cloud=allow_cloud,
            media_authority=media_authority,
            job_id=job_id,
            prompt_sha256=prompt_sha256,
        ):
            row["status"] = "unreadable"
            row["failed_reader"] = CLOUD_MEDIA_NOT_AUTHORIZED
            return CLOUD_MEDIA_NOT_AUTHORIZED
        read_texts: list[str] = []
        shared = {} if cache is None else cache
        try:
            for item in references:
                texts = await reader.texts(
                    item.sha256,
                    item.data,
                    shared,
                    allow_cloud=allow_cloud,
                    media_authority=media_authority,
                    job_id=job_id,
                    prompt_sha256=prompt_sha256,
                )
                row["images"].append(
                    {"sha256": item.sha256, "characters": [len(text) for text in texts]}
                )
                read_texts.extend(texts)
        except ReferenceTextUnreadableError as error:
            row["status"] = "unreadable"
            row["failed_reader"] = str(error)
            return REFERENCE_TEXT_UNREADABLE
        if carries_image_text(
            candidate, original=original, image_texts=read_texts, min_span_bytes=min_span
        ):
            row["status"] = "copied"
            return REFERENCE_TEXT_COPIED
        row["status"] = "passed"
        return None

    def _judge_candidate(
        self,
        candidate: str,
        ledger: RequirementLedger,
        extracted: RequirementLedger,
        *,
        lineage: dict[str, Any],
        compose: Callable[[str], str] | None,
        budget: GeneratorPromptBudget,
        generator_identity: dict[str, str],
        generator_limit: int,
    ) -> tuple[str | None, str]:
        """Compare the candidate's ledger with the original's and accept or refuse the candidate."""

        generation = self._generation
        lineage["candidate_ledger_sha256"] = extracted.sha256
        if (
            generation is not None
            and generation.ledger_check == "additive"
            and lineage.get("origin") != "merged_vlm"
        ):
            mismatch = ledger_additive_mismatch(ledger, extracted)
            if mismatch is not None:
                lineage["rejection_class"] = "ledger_additive_mismatch"
                return None, mismatch
            added_details = [
                {"kind": kind, "value": value, "mandatory": False}
                for kind, value in ledger_added_details(ledger, extracted)
            ]
            accepted = "ledger_additive_verified"
        else:
            mismatch = ledger_mismatch(ledger, extracted)
            if mismatch is not None:
                return None, mismatch
            added_details = []
            accepted = "ledger_equivalence_verified"
        # The last fallible step comes first: the lineage claims acceptance only after it.
        self._record_composition(
            lineage, compose, candidate, budget, generator_identity, generator_limit
        )
        lineage["verified"] = True
        if generation is not None:
            lineage["added_details"] = added_details
        return candidate, accepted

    async def _candidate_ledger(
        self,
        client: Any,
        *,
        candidate: str,
        original_format: PromptFormat,
        request_id: str,
        work_deadline: float,
        lineage: dict[str, Any],
        timing: dict[str, Any] | None = None,
        structured_only: bool = False,
        stage: str = LEDGER_STAGE,
        merged_check_session: MergedCheckSession | None = None,
    ) -> tuple[RequirementLedger | None, str]:
        from .requirement_planner import render_requirement_planner_prompt_for_envelopes

        limits = self._limits
        assert limits is not None
        try:
            envelope = build_prompt_envelope(
                prompt_id="enhancement-candidate",
                role=PromptRole.ORIGINAL,
                raw_content=candidate,
                declared_format=original_format,
            )
        except ValueError:
            return None, "candidate_prompt_invalid"
        structured = build_structured_requirement_ledger(envelope)
        if structured.status is LedgerStatus.COMPLETE:
            return structured, ""
        if structured_only:
            # The merged check makes no second VLM call: an uncovered rewrite falls back.
            return None, "candidate_ledger_structured_incomplete"
        rendered = render_requirement_planner_prompt_for_envelopes(
            envelope,
            None,
            source_image=None,
            attempt=PlannerAttemptKind.NORMAL,
            previous_content=None,
            language_fields=limits.language_fields_max_quote_characters is not None,
            wire_revision=limits.wire_revision,
        )
        lineage["verification_prompt"] = {
            "revision": rendered.prompt_revision,
            "sha256": rendered.sha256,
        }
        if merged_check_session is not None:
            from .merged_vlm_equivalence import CANDIDATE_STAGE
            from .merged_vlm_service import MergedEscalationError

            descriptor = None
            try:
                remaining = work_deadline - asyncio.get_running_loop().time()
                if remaining <= 0:
                    return None, "candidate_check_deadline"
                async with merged_check_session(remaining) as session:
                    descriptor = session.descriptor
                    try:
                        reply = await session.complete(
                            system_text=rendered.system_text,
                            user_text=rendered.user_text,
                            response_schema=rendered.response_schema,
                            stage=CANDIDATE_STAGE,
                            prompt_revision=rendered.prompt_revision,
                        )
                    finally:
                        lineage["verification_calls"] = session.sent
            except MergedEscalationError as error:
                if error.escalation_failure_code is PlannerEscalationFailureCode.OUTPUT_TRUNCATED:
                    if descriptor is not None:
                        provider_id = descriptor.provider_id
                        lineage["candidate_check_output_bound"] = {
                            "provider_id": provider_id,
                            "max_output_tokens": limits.merged_check_output_tokens.get(provider_id),
                        }
                    return None, "candidate_check_output_truncated"
                if error.escalation_failure_code in _ESCALATION_BUDGET_REFUSALS:
                    return None, "candidate_check_budget_exhausted"
                return None, error.code
            return candidate_ledger_from_reply(
                envelope,
                reply.content,
                response_sha256=reply.sha256,
                max_response_bytes=limits.max_response_bytes,
                provider_id=descriptor.provider_id,
                model_id=descriptor.model_id,
                runtime_revision=descriptor.runtime_revision,
                method=ExtractionMethod(descriptor.provider_kind.value),
                language_fields_max_quote_characters=limits.language_fields_max_quote_characters,
            )
        lineage["verification_calls"] = ENHANCER_LEDGER_CALLS
        if self._openai_route is not None:
            completion = client.request_candidate_ledger(
                envelope,
                rendered,
                owner_run_id=request_id,
                timeout_seconds=self._remaining(work_deadline),
            )
        else:
            completion = client.request_inline_completion(
                system_text=rendered.system_text,
                user_text=rendered.user_text,
                images=(),
                owner_run_id=request_id,
                stage=stage,
                response_schema=rendered.response_schema,
                timeout_seconds=self._remaining(work_deadline),
            )
        raw = await _timed(timing, "ledger_call_seconds", completion)
        identity = loads_bounded(self._identity_json, max_depth=MAX_STORED_JSON_DEPTH)
        descriptor = identity.get("descriptor", identity.get("configured_descriptor", {}))
        # An escalation client names its own author; a local client is the Qwen role.
        escalated = getattr(client, "planner_identity", None)
        if escalated is not None:
            provider_id, model_id, runtime_revision = escalated
            # The client names its own author: claude (escalation) or gemini (primary).
            method = ExtractionMethod(provider_id)
        else:
            provider_id = LOCAL_PLANNER_PROVIDER_ID
            model_id = descriptor.get("model_id") or "enhancer-role"
            runtime_revision = descriptor.get("runtime_revision")
            method = ExtractionMethod.LOCAL
        return candidate_ledger_from_reply(
            envelope,
            raw.content,
            response_sha256=raw.sha256,
            max_response_bytes=limits.max_response_bytes,
            provider_id=provider_id,
            model_id=model_id,
            runtime_revision=runtime_revision,
            method=method,
            language_fields_max_quote_characters=limits.language_fields_max_quote_characters,
            wire_revision=limits.wire_revision,
        )

    @staticmethod
    def _failure_reason(error: Exception) -> str:
        from . import qwen_client

        if isinstance(error, qwen_client.QwenClientError):
            known = qwen_client.QWEN_CLIENT_FAILURE_CODES
            code = error.code if error.code in known else "unknown"
            return "refused_" + code
        if isinstance(error, (ValueError, TypeError, AttributeError)):
            return "invalid_output"
        return "enhancer_failed"
