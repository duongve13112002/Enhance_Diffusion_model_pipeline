"""GEN-RETRIEVAL keyword set, planner budget and retrieval flow (R-219, R-225, R-227, R-229).

Fail-closed invariant under test (``generation_retrieval``): references enter the frozen
bundle only from a bundle that the generation-principal client retrieved, that names that
principal as owner and that passes every allocation test; any other path yields text-only
evidence with its reason. No keyword and no match above the threshold are text-only and
not capped; an unavailable retrieval is text-only and capped (R-229). Keywords come from
the ORIGINAL prompt ledger; caller-enhanced keywords rank after them (PM answer Q1: no
caller prompt means ``enhanced_keywords_source: none``, and a VLM-written prompt never
creates a keyword).

Pre-mortem map (``gen-w2-premortem-gemini-20261010.md``, section 1):

- ATK-RET-UNI-01: test_model_declared_mixed_script_queries_are_preserved
- ATK-RET-UNI-02: test_query_wire_length_is_checked_without_casefold_expansion
- ATK-RET-UNI-03: test_caller_queries_preserve_case_and_spaces_and_dedupe_only_exact_nfc
- ATK-RET-NEG-01: test_caller_keywords_never_name_an_object_the_original_negates
- ATK-RET-NEG-02: test_zero_count_entities_yield_no_keyword_from_either_prompt
- ATK-RET-NEG-03: tests/unit/test_generation_references.py (over-cap allocation)
- ATK-RET-ID-01: test_a_bundle_of_the_other_principal_is_refused_in_both_directions
- ATK-RET-ID-02, ID-03, FAIL-02, PROT-01: tests/unit/test_generation_references.py
- ATK-RET-FAIL-01: test_no_match_is_text_only_and_not_capped and
  test_an_unavailable_retrieval_is_text_only_and_capped
- ATK-RET-CYC-01 (GPU lease release): rejected here. This module opens no GPU lease; the
  knowledge service owns its embedding lease and its lifecycle tests live in
  ``test_knowledge_runtime.py``. The retrieval stage only calls the HTTP client, which holds
  no device resource, and a stage-boundary lease spy belongs to the orchestrator task.
- ATK-RET-CYC-02: rejected as stated and replaced. Keyword extraction is pure Python, but
  the caller-enhanced prompt needs one planner ledger of its own because the planner is
  the only source of requirement kinds. The invocations are bounded by the explicit
  ``enhanced_keyword_budget_calls`` (default path: zero) and the original prompt keeps its
  single GEN-PLANNER call: test_the_planner_budget_bounds_every_enhanced_invocation.
- ATK-RET-PROT-02 (CA bundle path): rejected here. The path form is validated by the shared
  ``validate_ca_bundle_setting`` that the correction client already tests on Windows and
  Linux; the generation client subclasses those settings.
"""

from __future__ import annotations

import json
from collections.abc import Callable
from datetime import timedelta
from typing import Any

import httpx
import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

import image_correction.auto_reference_keywords as keywords_module
import image_correction.generation_retrieval as generation_retrieval
from image_correction.auto_reference_client import (
    AutoReferenceClientError,
    AutoReferenceKnowledgeClient,
    RetrievedBundle,
)
from image_correction.config import (
    GenerationRetrievalKnowledgeSettings,
    GenerationRetrievalSettings,
)
from image_correction.generation_planning import GenerationPlanningError
from image_correction.generation_references import (
    LEDGER_UNTRUSTED,
    GenerationKeyword,
    GenerationReferenceError,
)
from image_correction.generation_retrieval import (
    BUNDLE_INVALID,
    CLIENT_PRINCIPAL_INVALID,
    CLIENT_SETUP_FAILED,
    ENHANCED_REQUIREMENT_PREFIX,
    NEGATED_IN_ORIGINAL,
    RETRIEVAL_FAILED,
    EnhancedKeywordPlan,
    GenerationRetrievalDisabledError,
    GenerationRetrievalOutcome,
    build_generation_keyword_set,
    build_retrieval_request,
    combined_ledger_sha256,
    plan_caller_enhanced_keywords,
    retrieve_generation_references,
)
from image_correction.knowledge_auto_bundles import (
    AutoBundleRequest,
    auto_bundle_request_sha256,
    normalize_auto_bundle_request,
)
from image_correction.prompts import PromptEnvelope, PromptFormat, PromptRole, build_prompt_envelope
from image_correction.requirement_ledger import (
    CoverageVerdict,
    LedgerStatus,
    PlannerAttemptOutcome,
    RequirementKind,
    RequirementLedger,
)
from image_correction.requirement_planner import PlannerBusyError, PlannerProviderError
from image_correction.rights_classes import RightsClassUses
from tests.support.generation_polarity import required_planner, stated_ledger
from tests.support.generation_prose import prose_ledger as _prose
from tests.support.model_ledger_fixtures import annotated_model_ledger
from tests.unit.auto_reference_doubles import JOB_ID, NOW, Ref, build_bundle
from tests.unit.generation_retrieval_doubles import GENERATION
from tests.unit.test_reviewed_ledger_simulation import _settings as planner_settings

# ``required`` listing the labelled planner double (tests/support/generation_polarity.py): the
# keyword path admits nothing without the checked polarity record of a listed identity (G5).
PLANNER = required_planner(planner_settings())
DUMMY_KEY = "test-owned-dummy-generation-key-0123456789"
PREFIX = "/knowledge-v1/auto-bundles"


def _tags(
    text: str, prompt_id: str = "original-prompt"
) -> tuple[PromptEnvelope, RequirementLedger]:
    envelope = build_prompt_envelope(
        prompt_id=prompt_id,
        role=PromptRole.ORIGINAL,
        raw_content=text,
        declared_format=PromptFormat.TAGS,
    )
    # Labelled double: a caller-typed tags ledger earns no keyword, so it carries the checked
    # item record a served planner would state (decisions 576, 589).
    ledger = annotated_model_ledger(envelope)
    # The typed negative's excluded entity is the denied object, so the double states it negative.
    known = {row.id for row in ledger.requirements}
    denied = {
        row.negative_target
        for row in ledger.requirements
        if row.kind is RequirementKind.NEGATIVE and row.negative_target in known
    }
    return envelope, stated_ledger(ledger, negative_ids=denied)


KNOWLEDGE: dict[str, Any] = {
    "base_url": "http://127.0.0.1:8092",
    "allow_remote_endpoint": False,
    "api_key_file": ".secrets/generation-retrieval.key",
    "tls_ca_bundle_file": None,
    "connect_timeout_seconds": 2.0,
    "read_timeout_seconds": 5.0,
    "total_deadline_seconds": 30.0,
    "max_attempts": 1,
    "retry_backoff_seconds": 0.0,
    "cancel_poll_interval_seconds": 0.05,
    "max_bundle_bytes": 1_048_576,
    "max_blob_bytes": 65_536,
    "max_total_blob_bytes": 262_144,
    "allowed_media_types": ("image/png", "image/jpeg", "image/webp"),
}
SECOND_LOOK_OFF: dict[str, Any] = {
    "mode": "off",
    "template_id": "generation_reference_second_look_v01",
    "max_rows_per_call": 1,
    "max_calls_per_job": None,
    "timeout_seconds": 60,
    "max_reason_characters": 400,
    "max_image_pixels": 4096 * 4096,
    "max_image_bytes": 65_536,
}
REFERENCE_VERIFICATION: dict[str, Any] = {
    "mode": "on",
    "vlm_stage": "verification",
    "template_id": "generation_reference_verify_v02",
    "timeout_seconds": 30,
    "max_references_per_call": 2,
    "max_image_pixels": 4096 * 4096,
    "max_image_bytes": 65_536,
    "reply_excerpt_bytes": 512,
    # The shared fixture is the 286b baseline (no refill); the refill tests set their own value.
    "provider_id": "local",
    "max_refills_per_concept": 0,
    "max_calls_per_job": None,
    # Decision 945: the second look is off in the shared fixture; its tests set their own block.
    "second_look": SECOND_LOOK_OFF,
}


# Decisions 531, 532: the untrusted-ledger block every profile declares. One keyword keeps it valid
# under any ``max_keywords`` a test sets; tests of the path override single fields.
UNTRUSTED_LEDGER: dict[str, Any] = {
    "mode": "on",
    "max_keywords": 1,
    "windows": {
        "max_windows": 256,
    },
    "negation_judge": {"timeout_seconds": 20, "unknown_policy": "exclude"},
}


# The limits a request built for ``retrieval_settings()`` states (decision 740).
LIMITS = {"max_bundle_bytes": 1_048_576, "per_keyword_max_references": 2}


def retrieval_settings(**updates: Any) -> GenerationRetrievalSettings:
    values: dict[str, Any] = {
        "mode": "auto",
        "max_keywords": 4,
        "per_keyword_max_references": 2,
        "total_reference_limit": 6,
        "keyword_source": "original",
        "enhanced_keyword_budget_calls": 0,
        "pre_check": "off",
        "max_keyword_characters": 128,
        "entity_span_rows": True,
        "catalogue_required": False,
        "knowledge": KNOWLEDGE,
        # Pre-existing retrieval tests stay unverified; R3-REF-VERIFY tests opt in.
        "reference_verification": {**REFERENCE_VERIFICATION, "mode": "off"},
        "untrusted_ledger": UNTRUSTED_LEDGER,
    }
    values.update(updates)
    if values["keyword_source"] != "original" and "enhanced_keyword_budget_calls" not in updates:
        values["enhanced_keyword_budget_calls"] = 1
    return GenerationRetrievalSettings.model_validate(values)


ENHANCED_OPTION = {"keyword_source": "original_plus_caller_enhanced"}


def _keyword_set(
    original_tags: str,
    *,
    enhanced_tags: str | None = None,
    source_settings: GenerationRetrievalSettings | None = None,
    plan: EnhancedKeywordPlan | None = None,
):
    original, ledger = _tags(original_tags)
    chosen = source_settings or retrieval_settings(**(ENHANCED_OPTION if enhanced_tags else {}))
    if enhanced_tags is not None and plan is None:
        envelope, enhanced_ledger = _tags(enhanced_tags, "caller-enhanced")
        plan = EnhancedKeywordPlan("caller_enhanced", 1, enhanced_ledger, envelope)
    return build_generation_keyword_set(
        ledger, original=original, planner_settings=PLANNER, settings=chosen, enhanced=plan
    )


def _queries(keyword_set: Any, *, source: str | None = None) -> list[str]:
    return [item.query for item in keyword_set.keywords if source is None or item.source == source]


# Keyword source and lineage (R-225, PM answer Q1).


def test_keywords_come_from_the_original_ledger_by_default() -> None:
    keyword_set = _keyword_set("entity:cat, entity:police officer, global:park")
    assert [(item.keyword_id, item.query, item.source) for item in keyword_set.keywords] == [
        ("G1", "cat", "original"),
        ("G2", "police officer", "original"),
    ]
    assert keyword_set.keyword_source == "original"
    assert keyword_set.enhanced_keywords_source == "none"
    assert keyword_set.enhanced_planner_calls == 0
    assert keyword_set.enhanced_prompt_sha256 is None
    assert keyword_set.failure is None and keyword_set.cap_reasons == ()
    original, ledger = _tags("entity:cat, entity:police officer, global:park")
    assert keyword_set.ledger_sha256 == ledger.sha256
    assert keyword_set.original_prompt_sha256 == original.sha256
    assert all(item.mandatory for item in keyword_set.keywords)
    assert [item.requirement_id for item in keyword_set.keywords] == [
        item.id for item in ledger.requirements if item.kind.value == "entity"
    ]


def test_an_enhanced_plan_is_refused_when_the_source_is_original() -> None:
    original, ledger = _tags("entity:cat")
    envelope, enhanced_ledger = _tags("entity:cat, entity:cup", "caller-enhanced")
    plan = EnhancedKeywordPlan("caller_enhanced", 1, enhanced_ledger, envelope)
    with pytest.raises(ValueError, match="does not accept an enhanced keyword plan"):
        build_generation_keyword_set(
            ledger,
            original=original,
            planner_settings=PLANNER,
            settings=retrieval_settings(),
            enhanced=plan,
        )


def test_the_option_without_a_caller_prompt_keeps_the_original_keywords_q1() -> None:
    keyword_set = _keyword_set(
        "entity:cat, entity:police officer", source_settings=retrieval_settings(**ENHANCED_OPTION)
    )
    assert keyword_set.keyword_source == "original_plus_caller_enhanced"
    assert _queries(keyword_set) == ["cat", "police officer"]
    # The lineage field records that no caller prompt contributed (never a VLM prompt).
    assert keyword_set.enhanced_keywords_source == "none"
    assert keyword_set.enhanced_planner_calls == 0 and keyword_set.enhanced_prompt_sha256 is None
    _, ledger = _tags("entity:cat, entity:police officer")
    assert keyword_set.ledger_sha256 == ledger.sha256


@pytest.mark.parametrize("source", ["caller_enhanced_unavailable", "caller_enhanced_untrusted"])
def test_a_failed_caller_plan_is_recorded_and_adds_no_keyword(source: str) -> None:
    keyword_set = _keyword_set(
        "entity:cat",
        source_settings=retrieval_settings(**ENHANCED_OPTION, enhanced_keyword_budget_calls=2),
        plan=EnhancedKeywordPlan(source, 2),  # type: ignore[arg-type]
    )
    assert _queries(keyword_set) == ["cat"]
    assert keyword_set.enhanced_keywords_source == source
    assert keyword_set.enhanced_planner_calls == 2 and keyword_set.cap_reasons == ()


def test_caller_enhanced_keywords_are_ranked_after_every_original_keyword() -> None:
    caller = "entity:wooden chair, entity:cat, entity:red scarf"
    keyword_set = _keyword_set("entity:cat, entity:hat", enhanced_tags=caller)
    assert [(item.keyword_id, item.query, item.source) for item in keyword_set.keywords] == [
        ("G1", "cat", "original"),
        ("G2", "hat", "original"),
        ("G3", "wooden chair", "caller_enhanced"),
        ("G4", "red scarf", "caller_enhanced"),
    ]
    assert [item.mandatory for item in keyword_set.keywords] == [True, True, False, False]
    assert all(
        item.requirement_id.startswith(ENHANCED_REQUIREMENT_PREFIX)
        for item in keyword_set.keywords
        if item.source == "caller_enhanced"
    )
    assert [(item.source, item.reason) for item in keyword_set.excluded] == [
        ("caller_enhanced", "duplicate_of_original")
    ]
    assert keyword_set.enhanced_keywords_source == "caller_enhanced"
    assert keyword_set.enhanced_planner_calls == 1 and keyword_set.enhanced_prompt_sha256
    _, ledger = _tags("entity:cat, entity:hat")
    _, enhanced_ledger = _tags(caller, "caller-enhanced")
    assert keyword_set.ledger_sha256 == combined_ledger_sha256(
        ledger.sha256, enhanced_ledger.sha256
    )
    assert keyword_set.ledger_sha256 != ledger.sha256
    request = build_retrieval_request(keyword_set, job_id=JOB_ID, **LIMITS)
    assert request.destination == "local" and request.job_id == JOB_ID
    assert [item.query for item in request.keywords] == [
        "cat",
        "hat",
        "wooden chair",
        "red scarf",
    ]
    assert len({item.requirement_id for item in request.keywords}) == 4


def test_the_keyword_limit_cuts_the_lowest_ranked_and_records_it() -> None:
    keyword_set = _keyword_set(
        "entity:cat, entity:hat",
        enhanced_tags="entity:cup, entity:scarf",
        source_settings=retrieval_settings(**ENHANCED_OPTION, max_keywords=3),
    )
    assert [(item.query, item.status) for item in keyword_set.keywords] == [
        ("cat", "request"),
        ("hat", "request"),
        ("cup", "request"),
        ("scarf", "keyword_limit_exceeded"),
    ]
    assert [item.query for item in keyword_set.requested] == ["cat", "hat", "cup"]
    tight = _keyword_set(
        "entity:cat, entity:hat",
        enhanced_tags="entity:cup",
        source_settings=retrieval_settings(**ENHANCED_OPTION, max_keywords=1),
    )
    assert [(item.query, item.status) for item in tight.keywords] == [
        ("cat", "request"),
        ("hat", "keyword_limit_exceeded"),
        ("cup", "keyword_limit_exceeded"),
    ]


def test_caller_queries_preserve_case_and_spaces_and_dedupe_only_exact_nfc() -> None:
    keyword_set = _keyword_set("entity:Red Hat", enhanced_tags="entity:red  hat")
    assert _queries(keyword_set) == ["Red Hat", "red  hat"]
    assert keyword_set.excluded == ()
    composed = "m" + chr(0xE8) + "o"
    decomposed = "me" + chr(0x300) + "o"
    accents = _keyword_set(f"entity:{composed}", enhanced_tags=f"entity:{decomposed}")
    assert _queries(accents) == [composed]
    assert [(item.source, item.reason) for item in accents.excluded] == [
        ("caller_enhanced", "duplicate_of_original")
    ]
    filler = chr(0x3164)
    padded = _keyword_set("entity:wooden chair", enhanced_tags=f"entity:wooden{filler}chair")
    assert _queries(padded) == ["wooden chair", f"wooden{filler}chair"]
    assert padded.excluded == ()


def test_model_declared_mixed_script_queries_are_preserved() -> None:
    medal = "m" + chr(0x435) + "d" + chr(0x430) + "l"
    keyword_set = _keyword_set(
        "entity:red dog", enhanced_tags=f"entity:red dog, entity:red {medal}"
    )
    assert [item.query for item in keyword_set.requested] == ["red dog", f"red {medal}"]
    assert keyword_set.cap_reasons == ()
    original = _keyword_set(f"entity:red dog, entity:red {medal}")
    assert [item.query for item in original.requested] == ["red dog", f"red {medal}"]
    assert original.cap_reasons == ()


def test_query_wire_length_is_checked_without_casefold_expansion(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(keywords_module, "KNOWLEDGE_AUTO_BUNDLE_MAX_QUERY_CHARACTERS", 8)
    original = _keyword_set("entity:wooden chair")
    assert [item.status for item in original.keywords] == ["query_unsupported"]
    assert original.requested == () and original.cap_reasons == ("query_unsupported",)
    optional = _keyword_set("entity:cat", enhanced_tags="entity:wooden chair")
    assert [(item.source, item.status) for item in optional.keywords] == [
        ("original", "request"),
        ("caller_enhanced", "query_unsupported"),
    ]
    assert optional.cap_reasons == ()
    at_bound = _keyword_set("entity:" + chr(0x1E9E) * 8)
    assert [(item.query, item.status) for item in at_bound.keywords] == [
        (chr(0x1E9E) * 8, "request")
    ]
    over_bound = _keyword_set("entity:" + chr(0x1E9E) * 9)
    assert [item.status for item in over_bound.keywords] == ["query_unsupported"]
    assert over_bound.requested == () and over_bound.cap_reasons == ("query_unsupported",)


@pytest.mark.parametrize("caller", ["entity:dog", "entity:dogs", "entity:red dog"])
def test_caller_keywords_never_name_an_object_the_original_negates(caller: str) -> None:
    # G5: the model types the denial NEGATIVE (the structural form). ``entity:no dog`` held the
    # denial inside an entity text, which a cue table used to read; that form reaches the second
    # reader now (``test_generation_polarity_judge_migration``).
    keyword_set = _keyword_set(
        "entity:table, negative:dog", enhanced_tags=f"entity:table, {caller}, entity:bird"
    )
    # The original denies something, so no extra of the caller's prompt is admitted at all.
    assert _queries(keyword_set) == ["table"]
    reasons = {(item.source, item.reason) for item in keyword_set.excluded}
    assert ("caller_enhanced", NEGATED_IN_ORIGINAL) in reasons
    assert all("dog" not in query for query in _queries(keyword_set))


def test_a_zero_count_the_model_states_as_a_removal_yields_no_keyword_from_either_prompt() -> None:
    # G5: ``entity:zero dogs`` is no typed denial and no cue is read; the stated removal is.
    keyword_set = _keyword_set(
        "entity:tree, negative:zero dogs", enhanced_tags="entity:tree, entity:dogs, entity:bird"
    )
    assert _queries(keyword_set) == ["tree"]
    assert {item.reason for item in keyword_set.excluded} >= {NEGATED_IN_ORIGINAL}


@pytest.mark.parametrize(
    "original",
    [
        "entity:table, negative:dog",
        "negative:dog, entity:table",
        "entity:table, negative:dogs",
        "entity:table, global:park, negative:dog",
    ],
)
@pytest.mark.parametrize("caller", ["entity:dog", "entity:dogs", "entity:red dog"])
def test_a_negative_kind_requirement_blocks_the_same_object_from_the_caller_prompt(
    original: str, caller: str
) -> None:
    # F1: the negative scope holds requirements of every kind, not only ENTITY ones.
    keyword_set = _keyword_set(original, enhanced_tags=f"entity:table, {caller}, entity:bird")
    assert _queries(keyword_set) == ["table"]
    assert ("caller_enhanced", NEGATED_IN_ORIGINAL) in {
        (item.source, item.reason) for item in keyword_set.excluded
    }


@pytest.mark.parametrize(
    "update",
    [
        {"coverage_verdict": CoverageVerdict.NEEDS_REVIEW},
        {"status": LedgerStatus.NEEDS_REVIEW},
        {"status": LedgerStatus.NEEDS_REVIEW, "coverage_verdict": CoverageVerdict.NEEDS_REVIEW},
    ],
)
@pytest.mark.parametrize("with_caller_prompt", [False, True])
def test_an_untrusted_original_ledger_retrieves_nothing_and_is_capped(
    update: dict[str, Any], with_caller_prompt: bool
) -> None:
    # F4 (N078 section 5): a ledger that is not COMPLETE and TRUSTED gets no retrieval.
    original, ledger = _tags("entity:cat, entity:hat")
    plan = None
    chosen = retrieval_settings()
    if with_caller_prompt:
        envelope, enhanced_ledger = _tags("entity:cup", "caller-enhanced")
        plan = EnhancedKeywordPlan("caller_enhanced", 1, enhanced_ledger, envelope)
        chosen = retrieval_settings(**ENHANCED_OPTION)
    keyword_set = build_generation_keyword_set(
        ledger.model_copy(update=update),
        original=original,
        planner_settings=PLANNER,
        settings=chosen,
        enhanced=plan,
    )
    assert keyword_set.keywords == () and keyword_set.requested == ()
    assert keyword_set.failure == LEDGER_UNTRUSTED
    assert keyword_set.cap_reasons == (LEDGER_UNTRUSTED,)
    assert keyword_set.enhanced_keywords_source == "none"
    assert keyword_set.enhanced_prompt_sha256 is None
    calls: list[str] = []

    def factory() -> Any:
        calls.append("client")
        raise AssertionError("an untrusted ledger must not reach the knowledge service")

    outcome = _retrieve(keyword_set, factory, config=chosen)
    assert calls == []
    assert outcome.bundle.status == "text_only" and outcome.bundle.references == ()
    assert outcome.bundle.cap_reasons == (LEDGER_UNTRUSTED,)
    assert outcome.bundle.retrieval_failure is None and outcome.images == {}


def test_a_trusted_ledger_is_not_capped_by_the_trust_check() -> None:
    keyword_set = _keyword_set("entity:cat, entity:hat")
    assert keyword_set.failure is None and LEDGER_UNTRUSTED not in keyword_set.cap_reasons


@pytest.mark.parametrize(
    "update",
    [
        {"coverage_verdict": CoverageVerdict.NEEDS_REVIEW},
        {"status": LedgerStatus.NEEDS_REVIEW},
    ],
)
def test_a_hand_built_plan_with_an_untrusted_caller_ledger_admits_nothing(
    update: dict[str, Any],
) -> None:
    original, ledger = _tags("entity:cat")
    envelope, enhanced_ledger = _tags("entity:cup", "caller-enhanced")
    plan = EnhancedKeywordPlan(
        "caller_enhanced", 1, enhanced_ledger.model_copy(update=update), envelope
    )
    keyword_set = build_generation_keyword_set(
        ledger,
        original=original,
        planner_settings=PLANNER,
        settings=retrieval_settings(**ENHANCED_OPTION),
        enhanced=plan,
    )
    assert _queries(keyword_set) == ["cat"]
    assert keyword_set.enhanced_keywords_source == "caller_enhanced_untrusted"
    assert keyword_set.cap_reasons == () and keyword_set.ledger_sha256 == ledger.sha256


def _without_record(ledger: Any) -> Any:
    """A ledger whose language record is missing: the polarity of its segments is unproven.

    Natural-language ledgers need a record (a TAGS ledger is typed by structure and needs none),
    so the callers below build them with the labelled planner double ``_prose``."""

    return ledger.model_copy(update={"language_fields": None})


def _prose_ledger(text: str, prompt_id: str = "original-prompt") -> tuple[Any, Any]:
    return _prose(
        text, [("entity", "A cup", None), ("relation", "on a mat", [])], prompt_id=prompt_id
    )


def test_an_unproven_caller_scope_admits_nothing_and_never_caps() -> None:
    # G5: ``lacking hat`` was a cue; the unproven scope is now a caller ledger with no language
    # record (no decision, so nothing is admitted from it). The original stays untouched.
    original, ledger = _tags("entity:cat")
    envelope, enhanced_ledger = _prose_ledger("A cup on a mat.", "caller-enhanced")
    plan = EnhancedKeywordPlan("caller_enhanced", 1, _without_record(enhanced_ledger), envelope)
    keyword_set = build_generation_keyword_set(
        ledger,
        original=original,
        planner_settings=PLANNER,
        settings=retrieval_settings(**ENHANCED_OPTION),
        enhanced=plan,
    )
    assert [item.query for item in keyword_set.requested] == ["cat"]
    assert keyword_set.cap_reasons == ()


def test_an_unproven_original_scope_yields_no_keyword_and_ignores_the_caller_prompt() -> None:
    original, ledger = _prose_ledger("A cup on a mat.")
    envelope, enhanced_ledger = _tags("entity:cat, entity:cup", "caller-enhanced")
    keyword_set = build_generation_keyword_set(
        _without_record(ledger),
        original=original,
        planner_settings=PLANNER,
        settings=retrieval_settings(**ENHANCED_OPTION),
        enhanced=EnhancedKeywordPlan("caller_enhanced", 1, enhanced_ledger, envelope),
    )
    assert keyword_set.requested == ()
    assert keyword_set.excluded == ()
    assert keyword_set.cap_reasons == ("negation_scope_unproven",)
    # The caller's prompt was planned, so the sent call is counted although nothing came of it.
    assert keyword_set.enhanced_planner_calls == 1
    assert keyword_set.enhanced_keywords_source == "none"
    assert keyword_set.enhanced_prompt_sha256 is None


def test_an_unbound_ledger_or_plan_is_refused() -> None:
    original, ledger = _tags("entity:cat")
    other, _ = _tags("entity:dog")
    with pytest.raises(GenerationReferenceError, match="not bound to the original prompt"):
        build_generation_keyword_set(
            ledger, original=other, planner_settings=PLANNER, settings=retrieval_settings()
        )
    envelope, enhanced_ledger = _tags("entity:cup", "caller-enhanced")
    _, unrelated = _tags("entity:scarf", "caller-enhanced")
    for plan in (
        EnhancedKeywordPlan("caller_enhanced", 1, unrelated, envelope),
        EnhancedKeywordPlan("caller_enhanced", 1, enhanced_ledger, None),
        EnhancedKeywordPlan("caller_enhanced_untrusted", 1, enhanced_ledger, envelope),
    ):
        with pytest.raises(GenerationReferenceError, match="not bound to the caller prompt"):
            build_generation_keyword_set(
                ledger,
                original=original,
                planner_settings=PLANNER,
                settings=retrieval_settings(**ENHANCED_OPTION),
                enhanced=plan,
            )


_NOUNS = ("cat", "dog", "hat", "cup", "bird", "horse", "table", "chair", "coat", "tree")


@settings(max_examples=40, deadline=None)
@given(
    st.sampled_from([item for item in _NOUNS if item != "bird"]),
    # G5: ``entity:no {n}`` is a cue word inside a typed entity; the second reader owns it
    # (``test_generation_polarity_judge_migration``). Only the structural denial is a property.
    st.sampled_from(["negative:{n}"]),
    st.sampled_from(["", ", global:park", ", attribute:red"]),
    st.sampled_from(["{n}", "red {n}"]),
)
def test_no_requirement_kind_of_a_denial_lets_the_object_return_through_the_caller_prompt(
    denied: str, form: str, bystander: str, caller_form: str
) -> None:
    other = next(item for item in _NOUNS if item not in (denied, "bird"))
    keyword_set = _keyword_set(
        f"entity:{other}, {form.format(n=denied)}{bystander}",
        enhanced_tags=f"entity:{caller_form.format(n=denied)}, entity:bird",
    )
    # Beside any denial the caller's prompt adds nothing (the whole extra set is dropped).
    assert _queries(keyword_set, source="caller_enhanced") == []
    assert _queries(keyword_set, source="original") == [other]
    assert (
        "caller_enhanced",
        NEGATED_IN_ORIGINAL,
    ) in {(item.source, item.reason) for item in keyword_set.excluded}


@settings(max_examples=40, deadline=None)
@given(
    st.lists(st.sampled_from(_NOUNS), min_size=1, max_size=5, unique=True),
    st.lists(st.sampled_from(_NOUNS), max_size=5, unique=True),
    st.integers(min_value=1, max_value=6),
)
def test_keyword_ranking_and_budget_properties(
    originals: list[str], enhanced: list[str], limit: int
) -> None:
    keyword_set = _keyword_set(
        ", ".join(f"entity:{item}" for item in originals),
        enhanced_tags=", ".join(f"entity:{item}" for item in enhanced) or "global:park",
        source_settings=retrieval_settings(**ENHANCED_OPTION, max_keywords=limit),
    )
    sources = [item.source for item in keyword_set.keywords]
    assert sources == sorted(sources, key=lambda value: value != "original")
    assert len({item.keyword_id for item in keyword_set.keywords}) == len(keyword_set.keywords)
    assert len({item.requirement_id for item in keyword_set.keywords}) == len(keyword_set.keywords)
    assert len(keyword_set.requested) <= limit
    assert _queries(keyword_set, source="original") == originals
    original_queries = set(originals)
    assert all(
        query not in original_queries for query in _queries(keyword_set, source="caller_enhanced")
    )
    # Requested keywords are always the first ones in rank order.
    statuses = [item.status for item in keyword_set.keywords]
    assert statuses == sorted(statuses, key=lambda value: value != "request")


# Planner budget for the caller-enhanced prompt (ATK-RET-CYC-02 replacement).


class ScriptedPlanner:
    """Labelled double replacing ``plan_generation_prompt``: scripted outcomes per call."""

    def __init__(self, script: list[object]) -> None:
        self.script = list(script)
        self.calls: list[dict[str, Any]] = []

    async def __call__(self, service: object, **kwargs: Any) -> RequirementLedger:
        self.calls.append(kwargs)
        item = self.script.pop(0)
        if isinstance(item, BaseException):
            raise item
        assert isinstance(item, RequirementLedger)
        return item


def _busy() -> PlannerBusyError:
    return PlannerBusyError("queue full")


def _provider() -> PlannerProviderError:
    return PlannerProviderError(PlannerAttemptOutcome.PROVIDER_FAILURE)


async def _plan(
    monkeypatch: pytest.MonkeyPatch, script: list[object], budget: int, request_id: str = "job-1"
) -> tuple[EnhancedKeywordPlan, ScriptedPlanner]:
    planner = ScriptedPlanner(script)
    monkeypatch.setattr(generation_retrieval, "plan_generation_prompt", planner)
    plan = await plan_caller_enhanced_keywords(
        object(),  # type: ignore[arg-type]
        request_id=request_id,
        caller_enhanced_prompt="entity:cat, entity:cup",
        allow_cloud=False,
        budget_calls=budget,
        source_image=None,
        edit_job=False,
    )
    return plan, planner


async def test_the_planner_budget_bounds_every_enhanced_invocation(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _, ledger = _tags("entity:cat, entity:cup")
    plan, planner = await _plan(monkeypatch, [], 0)
    assert (plan.source, plan.calls) == ("caller_enhanced_unavailable", 0) and planner.calls == []
    plan, planner = await _plan(monkeypatch, [_busy(), ledger], 2)
    assert (plan.source, plan.calls, plan.ledger) == ("caller_enhanced", 2, ledger)
    assert plan.envelope is not None and plan.envelope.raw_content == "entity:cat, entity:cup"
    assert [call["request_id"] for call in planner.calls] == ["job-1-enhanced"] * 2
    plan, planner = await _plan(monkeypatch, [_busy(), ledger], 1)
    assert (plan.source, plan.calls, len(planner.calls)) == ("caller_enhanced_unavailable", 1, 1)
    plan, planner = await _plan(monkeypatch, [_provider(), _provider()], 2)
    assert (plan.source, plan.calls) == ("caller_enhanced_unavailable", 2)
    # A binding failure is not retried: the ledger would be refused again.
    plan, planner = await _plan(monkeypatch, [GenerationPlanningError("unbound"), ledger], 2)
    assert (plan.source, plan.calls, len(planner.calls)) == ("caller_enhanced_unavailable", 1, 1)


async def test_an_untrusted_caller_ledger_adds_no_keyword(monkeypatch: pytest.MonkeyPatch) -> None:
    _, ledger = _tags("entity:cat, entity:cup")
    monkeypatch.setattr(generation_retrieval, "is_trusted_generation_ledger", lambda _ledger: False)
    plan, _ = await _plan(monkeypatch, [ledger], 1)
    assert (plan.source, plan.calls, plan.ledger) == ("caller_enhanced_untrusted", 1, None)


@pytest.mark.parametrize("budget", [-1, True, 1.0, None])
async def test_the_planner_budget_must_be_a_non_negative_integer(budget: object) -> None:
    with pytest.raises(ValueError, match="non-negative integer"):
        await plan_caller_enhanced_keywords(
            object(),  # type: ignore[arg-type]
            request_id="job-1",
            caller_enhanced_prompt="entity:cat",
            allow_cloud=False,
            budget_calls=budget,  # type: ignore[arg-type]
            source_image=None,
            edit_job=False,
        )


@pytest.mark.parametrize("missing", ["source_image", "edit_job"])
async def test_the_job_facts_of_an_enhanced_plan_have_no_default(missing: str) -> None:
    facts: dict[str, Any] = {"source_image": None, "edit_job": False}
    del facts[missing]
    with pytest.raises(TypeError, match=missing):
        await plan_caller_enhanced_keywords(
            object(),  # type: ignore[arg-type]
            request_id="job-1",
            caller_enhanced_prompt="entity:cat",
            allow_cloud=False,
            budget_calls=1,
            **facts,
        )


async def test_the_enhanced_request_id_must_fit_the_registry_bound() -> None:
    with pytest.raises(ValueError, match="too long"):
        await plan_caller_enhanced_keywords(
            object(),  # type: ignore[arg-type]
            request_id="r" * 125,
            caller_enhanced_prompt="entity:cat",
            allow_cloud=False,
            budget_calls=1,
            source_image=None,
            edit_job=False,
        )
    with pytest.raises(TypeError, match="must be a string"):
        await plan_caller_enhanced_keywords(
            object(),  # type: ignore[arg-type]
            request_id="job-1",
            caller_enhanced_prompt=b"entity:cat",  # type: ignore[arg-type]
            allow_cloud=False,
            budget_calls=1,
            source_image=None,
            edit_job=False,
        )


@settings(max_examples=30, deadline=None)
@given(
    st.integers(min_value=0, max_value=2),
    st.lists(st.sampled_from(["busy", "provider", "ok"]), min_size=2, max_size=2),
)
def test_planner_invocations_never_exceed_the_budget_property(
    budget: int, script: list[str]
) -> None:
    import asyncio

    _, ledger = _tags("entity:cat, entity:cup")
    outcomes: dict[str, object] = {"busy": _busy(), "provider": _provider(), "ok": ledger}
    planner = ScriptedPlanner([outcomes[item] for item in script])
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(generation_retrieval, "plan_generation_prompt", planner)
        plan = asyncio.run(
            plan_caller_enhanced_keywords(
                object(),  # type: ignore[arg-type]
                request_id="job-1",
                caller_enhanced_prompt="entity:cat",
                allow_cloud=False,
                budget_calls=budget,
                source_image=None,
                edit_job=False,
            )
        )
    assert len(planner.calls) == plan.calls <= budget
    assert (plan.source == "caller_enhanced") == (plan.ledger is not None)


# Retrieval flow with the real generation-principal client over a labelled service double.


class Service:
    """Knowledge-service double: builds the bundle for each request with the real freezer.

    ``signer`` is the principal the double signs bundles as; a service that returns a
    bundle of the other principal models a misrouted or replayed bundle.
    """

    def __init__(
        self,
        refs: dict[str, list[Ref]],
        *,
        signer: str = GENERATION,
        min_cosine: float = 0.5,
        status: int | None = None,
        error: Exception | None = None,
        rights_class_uses: RightsClassUses | None = None,
    ) -> None:
        self.refs = refs
        self.signer = signer
        self.min_cosine = min_cosine
        self.status = status
        self.error = error
        self.rights_class_uses = rights_class_uses
        self.requests: list[httpx.Request] = []
        self.built: Any = None

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        if self.error is not None:
            raise self.error
        if self.status is not None:
            return httpx.Response(self.status, json={"error": {"code": "x", "message": "x"}})
        if request.method == "POST" and request.url.path == PREFIX:
            parsed = AutoBundleRequest.model_validate(json.loads(request.content))
            normalized = normalize_auto_bundle_request(
                parsed,
                max_keywords=len(parsed.keywords),
                max_query_characters=retrieval_settings().max_keyword_characters,
            )
            specs = [
                (item.requirement_id, item.query_text, self.refs.get(item.requirement_id, []))
                for item in normalized
            ]
            self.built = build_bundle(
                specs,
                job_id=parsed.job_id,
                ledger_sha256=parsed.ledger_sha256,
                principal_id=self.signer,
                min_cosine=self.min_cosine,
                per_keyword=parsed.per_keyword_max_references if parsed.reserve_per_keyword else 3,
                reserve_per_keyword=parsed.reserve_per_keyword,
                facets={item.requirement_id: item.facets for item in normalized},
                destination=parsed.destination,
                request_digest=auto_bundle_request_sha256(self.signer, parsed, normalized),
                rights_class_uses=self.rights_class_uses,
            )
            return httpx.Response(
                200,
                content=self.built.bundle_bytes,
                headers={"content-type": "application/json"},
            )
        marker = "/blobs/"
        if request.method == "GET" and marker in request.url.path and self.built is not None:
            blob_id = request.url.path.rsplit(marker, 1)[1]
            return httpx.Response(
                200,
                content=self.built.blobs[blob_id],
                headers={"content-type": "image/png", "x-content-sha256": blob_id},
            )
        return httpx.Response(404, json={"error": {"code": "bundle_not_found", "message": "x"}})


def _client(service: Service, principal_id: str = GENERATION) -> AutoReferenceKnowledgeClient:
    return AutoReferenceKnowledgeClient(
        GenerationRetrievalKnowledgeSettings.model_validate(KNOWLEDGE),
        authorization=f"Bearer {DUMMY_KEY}".encode("ascii"),
        ca_bundle=None,
        transport=httpx.MockTransport(service),
        sleep=lambda _seconds: None,
        principal_id=principal_id,
    )


def _retrieve(
    keyword_set: Any,
    factory: Callable[[], Any],
    *,
    config: GenerationRetrievalSettings | None = None,
    **kwargs: Any,
) -> GenerationRetrievalOutcome:
    from tests.support.store_transfer import fixture_store_policy

    values: dict[str, Any] = {
        "job_id": JOB_ID,
        "now": NOW,
        "horizon": NOW,
        "generator_max_reference_images": 8,
        "cloud_route": False,
        "transfer_reader_policy": fixture_store_policy(),
    }
    values.update(kwargs)
    return retrieve_generation_references(
        keyword_set, settings=config or retrieval_settings(), client_factory=factory, **values
    )


def _two_keywords() -> Any:
    return _keyword_set("entity:cat, entity:hat")


def _refs(keyword_set: Any) -> dict[str, list[Ref]]:
    cat, hat = (item.requirement_id for item in keyword_set.keywords)
    return {
        cat: [Ref("cat-1", raw=0.9), Ref("cat-2", raw=0.8)],
        hat: [Ref("hat-1", raw=0.85)],
    }


def test_a_match_freezes_an_ordered_bundle_with_the_images_it_sends() -> None:
    keyword_set = _two_keywords()
    service = Service(_refs(keyword_set))
    outcome = _retrieve(keyword_set, lambda: _client(service))
    bundle = outcome.bundle
    assert bundle.status == "references" and bundle.principal_id == "generation_retrieval"
    assert bundle.destination == "local" and bundle.retrieval_failure is None
    assert bundle.cap_reasons == () and bundle.cap == 6
    assert [item.record_id for item in bundle.references] == ["cat-1", "hat-1", "cat-2"]
    assert [item.roster_index for item in bundle.references] == [1, 2, 3]
    assert bundle.service_bundle_id == service.built.bundle.bundle_id
    assert bundle.request_sha256 == service.built.bundle.request_sha256
    assert bundle.threshold_set_digest == service.built.bundle.threshold_set_digest
    assert bundle.expires_at == service.built.bundle.expires_at
    assert set(outcome.images) == {item.blob_id for item in bundle.references}
    assert all(
        outcome.images[item.blob_id] == service.built.blobs[item.blob_id]
        for item in bundle.references
    )
    assert outcome.service_bundle_bytes == service.built.bundle_bytes
    # Keyword to requirement binding: every record names the requirement it was found for.
    assert {item.keyword_id: item.requirement_id for item in bundle.keywords} == {
        "G1": keyword_set.keywords[0].requirement_id,
        "G2": keyword_set.keywords[1].requirement_id,
    }
    assert all(item.resolution == "matched" for item in bundle.keywords)
    assert {item.record_id: item.keyword_ids for item in bundle.references} == {
        "cat-1": ("G1",),
        "hat-1": ("G2",),
        "cat-2": ("G1",),
    }
    post = service.requests[0]
    assert (post.method, post.url.path) == ("POST", PREFIX)
    assert post.headers["authorization"] == f"Bearer {DUMMY_KEY}"
    assert json.loads(post.content)["destination"] == "local"
    assert all(request.url.path.startswith(PREFIX) for request in service.requests)
    with pytest.raises(TypeError):
        outcome.images["x"] = b""  # type: ignore[index]
    with pytest.raises(Exception, match="frozen"):
        bundle.job_id = "other"  # type: ignore[misc]


def test_a_second_retrieval_of_the_same_job_returns_the_same_frozen_bundle() -> None:
    keyword_set = _two_keywords()
    first = _retrieve(keyword_set, lambda: _client(Service(_refs(keyword_set))))
    second = _retrieve(keyword_set, lambda: _client(Service(_refs(keyword_set))))
    assert first.bundle == second.bundle and first.bundle.sha256 == second.bundle.sha256


def test_caller_enhanced_keywords_join_the_request_after_the_original_ones() -> None:
    keyword_set = _keyword_set("entity:cat", enhanced_tags="entity:cup")
    cat, cup = (item.requirement_id for item in keyword_set.keywords)
    service = Service({cat: [Ref("cat-1", raw=0.5)], cup: [Ref("cup-1", raw=0.99)]})
    outcome = _retrieve(
        keyword_set,
        lambda: _client(service),
        config=retrieval_settings(
            **ENHANCED_OPTION, total_reference_limit=1, per_keyword_max_references=1
        ),
    )
    bundle = outcome.bundle
    assert bundle.enhanced_keywords_source == "caller_enhanced"
    assert bundle.keyword_source == "original_plus_caller_enhanced"
    assert bundle.enhanced_planner_calls == 1 and bundle.enhanced_prompt_sha256
    assert bundle.ledger_sha256 == keyword_set.ledger_sha256
    # The original keyword keeps the single slot although the caller one scores higher.
    assert [item.record_id for item in bundle.references] == ["cat-1"]
    assert {item.keyword_id: item.source for item in bundle.keywords} == {
        "G1": "original",
        "G2": "caller_enhanced",
    }
    assert bundle.cap_reasons == ()
    body = json.loads(service.requests[0].content)
    assert [item["requirement_id"] for item in body["keywords"]] == [cat, cup]


def test_no_match_is_text_only_and_not_capped() -> None:
    keyword_set = _two_keywords()
    cat, hat = (item.requirement_id for item in keyword_set.keywords)
    service = Service({cat: [Ref("weak", raw=0.2)], hat: [Ref("weaker", raw=0.1)]})
    outcome = _retrieve(keyword_set, lambda: _client(service))
    bundle = outcome.bundle
    assert bundle.status == "text_only" and bundle.references == () and outcome.images == {}
    assert bundle.retrieval_failure is None and bundle.cap_reasons == ()
    assert {item.resolution for item in bundle.keywords} == {"no_match_above_threshold"}
    assert bundle.service_bundle_id is not None
    assert outcome.above_threshold_counts == (0, 0)


def test_a_service_drop_is_distinguishable_from_an_empty_pool() -> None:
    keyword_set = _two_keywords()
    entity = keyword_set.requested[0].requirement_id
    service = Service({entity: [Ref("withheld", expires_at=NOW - timedelta(seconds=1))]})
    outcome = _retrieve(keyword_set, lambda: _client(service))
    assert outcome.bundle.status == "text_only"
    assert set(outcome.above_threshold_counts or ()) == {0, 1}
    assert any(keyword.drops for keyword in service.built.bundle.keywords)


@pytest.mark.parametrize(
    "service",
    [
        Service({}, error=httpx.ConnectError("down")),
        Service({}, error=httpx.ReadTimeout("slow")),
        Service({}, status=503),
        Service({}, status=401),
        Service({}, status=403),
    ],
    ids=["connect_error", "timeout", "http_503", "http_401", "http_403"],
)
def test_an_unavailable_retrieval_is_text_only_and_capped(service: Service) -> None:
    keyword_set = _two_keywords()
    outcome = _retrieve(keyword_set, lambda: _client(service))
    bundle = outcome.bundle
    assert bundle.status == "text_only" and bundle.references == () and outcome.images == {}
    assert bundle.cap_reasons == ("retrieval_unavailable",)
    assert bundle.retrieval_failure and bundle.service_bundle_id is None
    assert {item.resolution for item in bundle.keywords} == {"retrieval_unavailable"}
    assert outcome.service_bundle_bytes is None
    assert outcome.above_threshold_counts is None


def test_setup_and_unexpected_failures_are_unavailable_never_a_crash() -> None:
    keyword_set = _two_keywords()

    def broken_factory() -> Any:
        raise RuntimeError("secret file is missing")

    outcome = _retrieve(keyword_set, broken_factory)
    assert outcome.bundle.retrieval_failure == CLIENT_SETUP_FAILED
    assert outcome.bundle.cap_reasons == ("retrieval_unavailable",)

    class Exploding:
        principal_id = GENERATION

        def retrieve(self, *_args: object, **_kwargs: object) -> Any:
            raise RuntimeError("boom")

    outcome = _retrieve(keyword_set, Exploding)
    assert outcome.bundle.retrieval_failure == RETRIEVAL_FAILED
    assert outcome.bundle.cap_reasons == ("retrieval_unavailable",)
    assert "secret file" not in outcome.bundle.model_dump_json()


def test_a_service_bundle_that_does_not_match_the_request_is_unavailable() -> None:
    keyword_set = _two_keywords()
    service = Service(_refs(keyword_set))
    good = _retrieve(keyword_set, lambda: _client(service)).bundle
    assert good.status == "references"

    class MissingBlobs:
        principal_id = GENERATION

        def retrieve(self, *_args: object, **_kwargs: object) -> RetrievedBundle:
            return RetrievedBundle(bundle=service.built.bundle, bundle_bytes=b"{}", blobs={})

    outcome = _retrieve(keyword_set, MissingBlobs)
    assert outcome.bundle.retrieval_failure == BUNDLE_INVALID
    assert outcome.bundle.cap_reasons == ("retrieval_unavailable",)
    assert outcome.bundle.references == ()
    assert outcome.above_threshold_counts is None


def test_a_partial_knowledge_reply_never_supplies_pool_counts() -> None:
    keyword_set = _two_keywords()

    class PartialReply(Service):
        def __call__(self, request: httpx.Request) -> httpx.Response:
            posted = AutoBundleRequest.model_validate_json(request.content)
            normalized = normalize_auto_bundle_request(
                posted,
                max_keywords=len(posted.keywords),
                max_query_characters=retrieval_settings().max_keyword_characters,
            )
            first = normalized[0]
            partial = build_bundle(
                [(first.requirement_id, first.query_text, [])],
                job_id=posted.job_id,
                ledger_sha256=posted.ledger_sha256,
                principal_id=GENERATION,
                request_digest=auto_bundle_request_sha256(GENERATION, posted, normalized),
            )
            return httpx.Response(
                200, content=partial.bundle_bytes, headers={"content-type": "application/json"}
            )

    outcome = _retrieve(keyword_set, lambda: _client(PartialReply({})))
    assert outcome.bundle.retrieval_failure == "bundle_keyword_mismatch"
    assert outcome.above_threshold_counts is None


def test_a_bundle_of_the_other_principal_is_refused_in_both_directions() -> None:
    keyword_set = _two_keywords()
    refs = _refs(keyword_set)
    # Direction 1: the generation client is handed a bundle signed as the correction
    # principal (a replay or a misrouted bundle): text-only, capped, no image survives.
    replay = Service(refs, signer="correction_retrieval")
    outcome = _retrieve(keyword_set, lambda: _client(replay))
    assert outcome.bundle.retrieval_failure == "bundle_binding_mismatch"
    assert outcome.bundle.cap_reasons == ("retrieval_unavailable",)
    assert outcome.bundle.references == () and outcome.images == {}
    assert not any("/blobs/" in request.url.path for request in replay.requests)
    # Direction 2: a correction client refuses a bundle signed as the generation principal.
    request = build_retrieval_request(keyword_set, job_id=JOB_ID, **LIMITS)
    reverse = Service(refs, signer=GENERATION)
    with pytest.raises(AutoReferenceClientError) as raised:
        _client(reverse, "correction_retrieval").retrieve(request, now=NOW)
    assert raised.value.code == "bundle_binding_mismatch"
    assert not any("/blobs/" in item.url.path for item in reverse.requests)
    # Both directions accept their own bundle.
    own = Service(refs, signer="correction_retrieval")
    assert _client(own, "correction_retrieval").retrieve(
        request, now=NOW
    ).bundle.owner_principal == ("correction_retrieval")


def test_a_client_of_another_principal_is_never_used_to_retrieve() -> None:
    keyword_set = _two_keywords()
    service = Service(_refs(keyword_set))
    outcome = _retrieve(keyword_set, lambda: _client(service, "correction_retrieval"))
    assert outcome.bundle.retrieval_failure == CLIENT_PRINCIPAL_INVALID
    assert outcome.bundle.cap_reasons == ("retrieval_unavailable",)
    assert service.requests == []

    class Anonymous:
        def retrieve(self, *_args: object, **_kwargs: object) -> Any:
            raise AssertionError("must not be called")

    assert _retrieve(keyword_set, Anonymous).bundle.retrieval_failure == CLIENT_PRINCIPAL_INVALID
    with pytest.raises(ValueError, match="not a protocol principal"):
        _client(service, "someone_else")


def test_no_requested_keyword_is_text_only_without_a_service_call_and_not_capped(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(keywords_module, "KNOWLEDGE_AUTO_BUNDLE_MAX_QUERY_CHARACTERS", 8)
    keyword_set = _keyword_set("global:park, entity:wooden chair")
    assert keyword_set.requested == ()
    calls: list[int] = []

    def factory() -> Any:
        calls.append(1)
        raise AssertionError("no client may be built without a keyword")

    outcome = _retrieve(keyword_set, factory)
    assert outcome.above_threshold_counts is None
    assert calls == [] and outcome.bundle.status == "text_only"
    assert outcome.bundle.retrieval_failure is None
    # An unsupported ORIGINAL keyword is a verification gap and caps, but never retrieves.
    assert outcome.bundle.cap_reasons == ("query_unsupported",)
    empty = _keyword_set("global:park")
    assert _retrieve(empty, factory).bundle.cap_reasons == ()
    with pytest.raises(GenerationReferenceError, match="no keyword"):
        build_retrieval_request(empty, job_id=JOB_ID, **LIMITS)


def test_an_unproven_negative_scope_caps_and_never_retrieves() -> None:
    original, ledger = _prose_ledger("A cup on a mat.")
    keyword_set = build_generation_keyword_set(
        _without_record(ledger),
        original=original,
        planner_settings=PLANNER,
        settings=retrieval_settings(),
    )
    outcome = _retrieve(keyword_set, lambda: pytest.fail("no client may be built"))
    assert outcome.bundle.status == "text_only"
    assert outcome.bundle.cap_reasons == ("negation_scope_unproven",)


def test_a_cloud_generator_gets_no_reference_from_the_retrieval() -> None:
    keyword_set = _two_keywords()
    service = Service(_refs(keyword_set))
    outcome = _retrieve(keyword_set, lambda: _client(service), cloud_route=True)
    assert outcome.bundle.status == "text_only" and outcome.images == {}
    assert outcome.bundle.cap_reasons == ("cloud_references_forbidden",)
    assert outcome.bundle.destination == "local"


def test_a_bundle_that_ends_before_the_horizon_is_never_dispatched_and_names_its_ttl() -> None:
    """Runtime double of a remote service whose age limit is shorter than the job horizon."""

    keyword_set = _two_keywords()
    service = Service(_refs(keyword_set))
    outcome = _retrieve(keyword_set, lambda: _client(service), horizon=NOW.replace(year=2030))
    assert outcome.bundle.status == "text_only" and outcome.images == {}
    assert outcome.bundle.cap_reasons == ("bundle_ttl_insufficient",)
    assert {item.outcome for item in outcome.bundle.allocations} == {
        "dropped_bundle_ttl_insufficient"
    }
    # The service bundle stays bound to the record, so its expiry is evidence.
    assert outcome.bundle.expires_at is not None


def test_an_entry_rights_expiry_before_the_horizon_stays_a_rights_expiry() -> None:
    keyword_set = _two_keywords()
    cat, hat = (item.requirement_id for item in keyword_set.keywords)
    soon = NOW + timedelta(seconds=500)
    refs = {cat: [Ref("cat-1", raw=0.9, expires_at=soon)], hat: [Ref("hat-1", raw=0.85)]}
    service = Service(refs)
    outcome = _retrieve(keyword_set, lambda: _client(service), horizon=soon)
    assert outcome.bundle.status == "text_only"
    assert outcome.bundle.cap_reasons == ("reference_rights_expiring",)
    assert {item.outcome for item in outcome.bundle.allocations} == {"dropped_rights_expiring"}


def test_retrieval_refuses_a_disabled_mode_and_a_mismatched_keyword_set() -> None:
    keyword_set = _two_keywords()
    off = retrieval_settings(mode="off", knowledge=None)
    with pytest.raises(GenerationRetrievalDisabledError):
        _retrieve(keyword_set, lambda: pytest.fail("no client"), config=off)
    with pytest.raises(ValueError, match="another keyword source"):
        _retrieve(
            keyword_set,
            lambda: pytest.fail("no client"),
            config=retrieval_settings(**ENHANCED_OPTION),
        )
    with pytest.raises(ValueError, match="exceeds the configured keyword limit"):
        _retrieve(
            keyword_set, lambda: pytest.fail("no client"), config=retrieval_settings(max_keywords=1)
        )


def test_cancellation_is_passed_to_the_client() -> None:
    keyword_set = _two_keywords()
    seen: list[object] = []

    class Spy:
        principal_id = GENERATION

        def retrieve(self, request: AutoBundleRequest, *, now: Any, cancelled: Any) -> Any:
            seen.append(cancelled)
            raise AutoReferenceClientError("job_cancelled")

    def cancel() -> bool:
        return True

    outcome = _retrieve(keyword_set, Spy, cancelled=cancel)
    assert seen == [cancel] and outcome.bundle.retrieval_failure == "job_cancelled"


def test_the_request_binds_the_principal_into_its_digest() -> None:
    from tests.unit.auto_reference_doubles import request_sha256

    pairs = [("req-1", "cat")]
    assert request_sha256(pairs, principal_id=GENERATION) != request_sha256(
        pairs, principal_id="correction_retrieval"
    )


def test_generation_keywords_are_plain_data_with_a_fixed_shape() -> None:
    keyword = GenerationKeyword(
        keyword_id="G1",
        requirement_id="req-1",
        ledger_requirement_id="req-1",
        source="original",
        query="cat",
        status="request",
        subject="cat",
    )
    with pytest.raises(Exception, match=r"frozen|cannot assign"):
        keyword.query = "dog"  # type: ignore[misc]
    assert keyword.mandatory
