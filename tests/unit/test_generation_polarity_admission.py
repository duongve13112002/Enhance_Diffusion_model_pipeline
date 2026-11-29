"""Field-based admission of generation keywords (T-LANG-MODEL-FIRST G5, decisions 576, 577).

Invariant: a trusted generation keyword is requested only when (1) the ledger's checked language
record shows its segment affirmative and one listed planner identity produced it
(``polarity_decisions``, structure only, no word read) and (2) the second reader affirmed it
(``admitted``; the runtime's ``_judge_trusted``). One reader never admits. The planner replies and
the judge below are labelled doubles (``tests/support/generation_polarity.py``), never live
evidence. Languages: en, vi, zh, tr, ru and a mixed-script prompt.
"""

from __future__ import annotations

import hashlib
import time
from collections.abc import Callable
from dataclasses import replace
from types import SimpleNamespace
from typing import Any

import pytest
from hypothesis import given
from hypothesis import strategies as st

from image_correction.audit_plan import RequirementKind
from image_correction.auto_reference_negation_judge import NegationJudgeReply
from image_correction.generation_keywords import (
    admitted,
    extract_generation_keywords,
    original_denied_texts,
    polarity_decisions,
    polarity_ok,
)
from image_correction.generation_pipeline_runtime import ProductionGenerationStages
from image_correction.generation_retrieval import (
    EnhancedKeywordPlan,
    GenerationKeywordSet,
    build_generation_keyword_set,
    keyword_gate,
)
from image_correction.generation_untrusted_keywords import (
    TRUSTED_JUDGE_MODE,
    apply_judgement,
    judge_segments,
)
from image_correction.language_fields import AuthorityDecision, AuthorityScope
from tests.support.generation_polarity import JudgeDouble, required_planner
from tests.unit.test_generation_retrieval import (
    ENHANCED_OPTION,
    PLANNER,
    retrieval_settings,
)
from tests.unit.test_generation_retrieval_attacks import _prose

ALL_SCRIPTS = ("latin", "han", "cyrillic")

# (language, prompt, entity excerpt, other excerpt): one affirmative sentence per language.
AFFIRMED = [
    ("en", "A golden retriever in a sunny park.", "A golden retriever", "in a sunny park"),
    ("vi", "Một con mèo đen trên ghế gỗ.", "Một con mèo đen", "trên ghế gỗ"),
    ("zh", "黑猫坐在木椅上。", "黑猫", "坐在木椅上"),
    ("tr", "Parkta oturan sarı bir köpek.", "sarı bir köpek", "Parkta oturan"),  # noqa: RUF001
    ("ru", "Рыжая собака в солнечном парке.", "Рыжая собака", "в солнечном парке"),
    ("mixed", "A cat 黑猫 кошка in a park.", "A cat 黑猫 кошка", "in a park"),
]


def _stages() -> Any:
    return ProductionGenerationStages


def _keyword_set(prompt: str, entity: str, other: str, **updates: Any) -> GenerationKeywordSet:
    original, ledger = _prose(prompt, [("entity", entity, []), ("relation", other, [])])
    return build_generation_keyword_set(
        ledger,
        original=original,
        planner_settings=PLANNER,
        settings=retrieval_settings(**updates),
    )


@pytest.mark.parametrize(("language", "prompt", "entity", "other"), AFFIRMED)
def test_an_affirmative_segment_of_a_listed_identity_may_earn_a_keyword(
    language: str, prompt: str, entity: str, other: str
) -> None:
    original, ledger = _prose(prompt, [("entity", entity, []), ("relation", other, [])])
    decisions = polarity_decisions(ledger, original, PLANNER)
    assert decisions and all(polarity_ok(decision) for decision in decisions.values()), language
    keyword_set = _keyword_set(prompt, entity, other)
    assert keyword_set.excluded == (), language
    assert len(keyword_set.requested) == 1, language


# (language, prompt, entity excerpt, negation excerpt): the model states the removal on a second
# sentence, so its segment is removal-only and can never earn a keyword.
NEGATED = [
    ("en", "A table. No dog.", "A table", "No dog"),
    ("vi", "Một cái bàn. Không có chó.", "Một cái bàn", "Không có chó"),
    ("zh", "桌子。没有狗。", "桌子", "没有狗"),
    ("tr", "Bir masa. Köpek yok.", "Bir masa", "Köpek yok"),
    ("ru", "Стол. Без собаки.", "Стол", "Без собаки"),
    ("mixed", "A table. 没有 собака.", "A table", "没有 собака"),
]


@pytest.mark.parametrize(("language", "prompt", "entity", "negation"), NEGATED)
def test_a_removal_segment_earns_nothing_and_its_sentence_stays_separate(
    language: str, prompt: str, entity: str, negation: str
) -> None:
    original, ledger = _prose(
        prompt,
        [("entity", entity, []), ("negative", negation, [0])],
        negation_quotes={1: negation},
        negative_targets={1: "predicate"},
    )
    decisions = polarity_decisions(ledger, original, PLANNER)
    by_kind = {item.kind: decisions.get(item.id) for item in ledger.requirements}
    assert polarity_ok(by_kind[RequirementKind.ENTITY]), language
    assert not polarity_ok(by_kind[RequirementKind.NEGATIVE]), language
    denied = original_denied_texts(ledger, original=original, planner_settings=PLANNER)
    assert denied is not None and any(text in negation for text in denied), language


def test_a_removal_in_the_same_sentence_withholds_only_the_denied_member() -> None:
    # Polarity is read per planner item (G5e): the affirmative member beside a removal in one
    # sentence keeps its authority; only the member the removal covers is withheld. The per-language
    # matrix is in ``test_generation_polarity_per_item``.
    original, ledger = _prose(
        "A cat, without a hat",
        [("entity", "A cat", []), ("negative", "without a hat", [0])],
        negation_quotes={1: "without a hat"},
        negative_targets={1: "predicate"},
    )
    decisions = polarity_decisions(ledger, original, PLANNER)
    by_kind = {item.kind: decisions.get(item.id) for item in ledger.requirements}
    assert polarity_ok(by_kind[RequirementKind.ENTITY])
    assert not polarity_ok(by_kind[RequirementKind.NEGATIVE])


def test_no_record_means_no_decision_and_every_entity_is_excluded_unproven() -> None:
    original, ledger = _prose(
        "A golden retriever in a sunny park.",
        [("entity", "A golden retriever", []), ("relation", "in a sunny park", [])],
    )
    bare = ledger.model_copy(update={"language_fields": None})
    assert polarity_decisions(bare, original, PLANNER) == {}
    extraction = extract_generation_keywords(
        bare,
        original=original,
        planner_settings=PLANNER,
        gate=keyword_gate(retrieval_settings()),
        max_keywords=4,
    )
    assert extraction.candidates == ()
    assert extraction.failure == "negation_scope_unproven"
    assert extraction.excluded == ()


def test_mode_off_or_an_unlisted_identity_grants_nothing() -> None:
    original, ledger = _prose(
        "A cat on a mat.", [("entity", "A cat", []), ("relation", "on a mat", [])]
    )
    off = PLANNER.model_copy(
        update={"language_fields": PLANNER.language_fields.model_copy(update={"mode": "off"})}
    )
    assert not any(polarity_ok(d) for d in polarity_decisions(ledger, original, off).values())
    stranger = ledger.model_copy(
        update={
            "planner_attempts": (
                ledger.planner_attempts[0].model_copy(update={"model_id": "unlisted-model"}),
            )
        }
    )
    decisions = polarity_decisions(stranger, original, required_planner(PLANNER))
    assert decisions and not any(polarity_ok(d) for d in decisions.values())


# Property: the admission rule, exhaustively over its inputs.

_SCOPES = st.sampled_from(list(AuthorityScope))
_VERDICTS = st.sampled_from(["affirmed", "negated", "unknown", None, "AFFIRMED", ""])


@given(_SCOPES, st.text(max_size=8), _VERDICTS)
def test_property_admitted_iff_non_removal_scope_and_an_affirmed_verdict(
    scope: AuthorityScope, reason: str, verdict: str | None
) -> None:
    decision = AuthorityDecision(scope, reason)
    expected = scope is AuthorityScope.NON_REMOVAL and verdict == "affirmed"
    assert admitted(decision, verdict) is expected
    assert polarity_ok(decision) is (scope is AuthorityScope.NON_REMOVAL)


@given(_VERDICTS)
def test_property_a_missing_decision_never_admits(verdict: str | None) -> None:
    assert admitted(None, verdict) is False and polarity_ok(None) is False


# The runtime's second reader of a trusted job's keywords.


def _context(prompt: str, enhanced: str | None = None) -> Any:
    return SimpleNamespace(
        submission=SimpleNamespace(prompt=prompt, enhanced_prompt=enhanced, allow_cloud=True),
        job_id="job-1",
        deadline_monotonic=time.monotonic() + 100.0,
        cancelled=lambda: False,
    )


def as_reader(verifier: Callable[..., Any]) -> Callable[..., NegationJudgeReply]:
    """Labelled double: the ``JudgeDouble`` answers as the profile's second reader (the reader
    factory's callable shape) so the trusted judge's own path is exercised, not the verifier's."""

    def judge(
        *,
        system_text: str,
        user_text: str,
        owner_run_id: str,
        response_schema: Any,
        timeout_seconds: float,
    ) -> NegationJudgeReply:
        reply = verifier(
            system_text=system_text,
            user_text=user_text,
            images=(),
            owner_run_id=owner_run_id,
            response_schema=response_schema,
            timeout_seconds=timeout_seconds,
        )
        return NegationJudgeReply(content=reply.content, sha256=reply.sha256, model=reply.model)

    return judge


def _runtime(
    verifier: Callable[..., Any] | None, *, mode: str = "required", reader: str = "judge"
) -> Any:
    fields = PLANNER.language_fields.model_copy(
        update={
            "mode": mode,
            "reviewed_second_reader": PLANNER.language_fields.reviewed_second_reader.model_copy(
                update={"mode": reader}
            ),
        }
    )
    return SimpleNamespace(
        _settings=SimpleNamespace(retrieval=retrieval_settings()),
        _planner_settings=PLANNER.model_copy(update={"language_fields": fields}),
        # No ``_reference_verifier`` attribute: the trusted judge must not read it.
        _second_reader=None if verifier is None else as_reader(verifier),
    )


def _two_keywords() -> tuple[str, GenerationKeywordSet]:
    prompt = "A cat in a park and a lamp near a bench."
    original, ledger = _prose(
        prompt,
        [
            ("entity", "A cat", []),
            ("relation", "in a park and", []),
            ("entity", "a lamp", []),
            ("relation", "near a bench", []),
        ],
    )
    keyword_set = build_generation_keyword_set(
        ledger,
        original=original,
        planner_settings=PLANNER,
        settings=retrieval_settings(),
    )
    assert len(keyword_set.requested) == 2
    return prompt, keyword_set


def _judge(
    runtime: Any, prompt: str, keyword_set: GenerationKeywordSet, enhanced: str | None = None
) -> tuple[GenerationKeywordSet, dict[str, Any]]:
    return _stages()._judge_trusted(runtime, _context(prompt, enhanced), keyword_set)


def test_the_judge_keeps_what_it_affirms_and_excludes_what_it_negates_in_one_call() -> None:
    prompt, keyword_set = _two_keywords()
    double = JudgeDouble({"N1": "affirmed", "N2": "negated"})
    after, record = _judge(_runtime(double), prompt, keyword_set)
    assert double.calls == 1
    assert [item.query for item in after.requested] == ["A cat"]
    assert {item.reason for item in after.excluded} == {"negated_by_judge"}
    assert record["ledger_mode"] == TRUSTED_JUDGE_MODE and record["judge"]["calls"] == 1
    assert record["judge"]["unknown_policy"] == "exclude"


def test_an_unknown_verdict_excludes_unproven_whatever_the_policy_default() -> None:
    prompt, keyword_set = _two_keywords()
    after, _ = _judge(_runtime(JudgeDouble({})), prompt, keyword_set)
    assert after.requested == ()
    assert {item.reason for item in after.excluded} == {"negation_scope_unproven"}


@pytest.mark.parametrize(
    ("mode", "reader"), [("off", "judge"), ("required", "off"), ("off", "off")]
)
def test_without_a_reader_nothing_is_asked_and_every_keyword_is_excluded_and_reported(
    mode: str, reader: str
) -> None:
    prompt, keyword_set = _two_keywords()
    double = JudgeDouble({"N1": "affirmed"})
    after, record = _judge(_runtime(double, mode=mode, reader=reader), prompt, keyword_set)
    assert double.calls == 0 and after.requested == ()
    assert {item.reason for item in after.excluded} == {"negation_scope_unproven"}
    assert record["judge"]["failure"] == "judge_unavailable" and record["judge"]["calls"] == 0


def test_a_missing_verifier_is_a_reported_failure_never_an_admission() -> None:
    prompt, keyword_set = _two_keywords()
    after, record = _judge(_runtime(None), prompt, keyword_set)
    assert after.requested == () and record["judge"]["failure"] == "judge_unavailable"


def test_a_caller_enhanced_keyword_is_read_in_the_same_single_call_with_its_prompt() -> None:
    prompt = "A cat on a mat."
    original, ledger = _prose(prompt, [("entity", "A cat", []), ("relation", "on a mat", [])])
    enhanced_text = "A black cat lying on a woollen rug."
    caller_envelope, caller_ledger = _prose(
        enhanced_text,
        [("entity", "A black cat", []), ("relation", "lying on a woollen rug", [])],
        prompt_id="caller-prompt",
    )
    keyword_set = build_generation_keyword_set(
        ledger,
        original=original,
        planner_settings=PLANNER,
        settings=retrieval_settings(**ENHANCED_OPTION),
        enhanced=EnhancedKeywordPlan("caller_enhanced", 1, caller_ledger, caller_envelope),
    )
    sources = [item.source for item in keyword_set.requested]
    assert sources == ["original", "caller_enhanced"]
    double = JudgeDouble({"N1": "affirmed", "N2": "affirmed"})
    after, _ = _judge(_runtime(double), prompt, keyword_set, enhanced=enhanced_text)
    assert double.calls == 1
    seen = double.payloads[0]
    assert seen["request_text"] == prompt and seen["caller_prompt_text"] == enhanced_text
    assert [segment["source"] for segment in seen["segments"]] == ["request", "caller_prompt"]
    assert [item.source for item in after.requested] == ["original", "caller_enhanced"]


def test_a_caller_enhanced_keyword_without_its_prompt_is_a_failed_call_not_an_admission() -> None:
    prompt = "A cat on a mat."
    original, ledger = _prose(prompt, [("entity", "A cat", []), ("relation", "on a mat", [])])
    caller_envelope, caller_ledger = _prose(
        "A black cat lying on a woollen rug.",
        [("entity", "A black cat", []), ("relation", "lying on a woollen rug", [])],
        prompt_id="caller-prompt",
    )
    keyword_set = build_generation_keyword_set(
        ledger,
        original=original,
        planner_settings=PLANNER,
        settings=retrieval_settings(**ENHANCED_OPTION),
        enhanced=EnhancedKeywordPlan("caller_enhanced", 1, caller_ledger, caller_envelope),
    )
    double = JudgeDouble({"N1": "affirmed", "N2": "affirmed"})
    outcome = judge_segments(
        keyword_set,
        prompt=prompt,
        exposed=frozenset(),
        verifier=double,
        owner_run_id="job-1",
        timeout_seconds=5.0,
        remaining_seconds=lambda: 10.0,
        cancelled=lambda: False,
        caller_prompt="another prompt entirely",
    )
    assert double.calls == 0 and outcome.failure == "judge_failed"
    final = apply_judgement(keyword_set, outcome, exposed=frozenset(), unknown_policy="exclude")
    assert final.requested == ()


def test_the_judge_payload_of_a_request_without_a_caller_prompt_carries_none() -> None:
    prompt, keyword_set = _two_keywords()
    double = JudgeDouble({"N1": "affirmed", "N2": "affirmed"})
    _judge(_runtime(double), prompt, keyword_set, enhanced="ignored: no keyword reads it")
    assert "caller_prompt_text" not in double.payloads[0]
    digest = hashlib.sha256(prompt.encode("utf-8")).hexdigest()
    assert double.payloads[0]["request_sha256"] == digest


def test_a_keyword_set_without_a_requested_keyword_asks_nothing() -> None:
    prompt, keyword_set = _two_keywords()
    empty = replace(keyword_set, keywords=())
    double = JudgeDouble({"N1": "affirmed", "N2": "affirmed"})
    after, record = _judge(_runtime(double), prompt, empty)
    assert double.calls == 0 and after.requested == () and record["asked"] == 0
