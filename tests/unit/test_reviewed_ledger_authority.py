# ruff: noqa: RUF001
"""T-LANG-MODEL-FIRST G1: a reviewed ledger's authority comes from checked model fields.

The module under test holds no word list. Every prompt below is test data in its own language
(and one mixed-language prompt); the typing a reader would produce (polarity, quote) is written by
hand as a labelled double, and the judge is a boolean in ``ReviewedAuthority``. Nothing here is
live evidence and no test depends on the source knowing a language.
"""

from __future__ import annotations

from functools import cache
from typing import Any

import pytest
from hypothesis import given
from hypothesis import strategies as st

from image_correction.audit_plan import EditOperationKind, RequirementKind
from image_correction.config import RequirementPlannerSettings
from image_correction.language_fields import AuthorityScope
from image_correction.requirement_ledger import RequirementLedger
from image_correction.reviewed_ledger import (
    ReviewedAuthority,
    ReviewedLedgerError,
    construct_reviewed_ledger,
    require_reviewed_negative_operations,
    reviewed_negative_scope,
    reviewed_segment_decisions,
    structural_negative_scope,
)
from image_correction.reviewed_plan_lineage import (
    ReviewedLedgerLineage,
    reviewed_authority_from_lineage,
)
from tests.unit.test_language_fields_runtime import JUDGE, settings_with
from tests.unit.test_reviewed_ledger_simulation import _attempts, _envelope, _proposal

LISTED = ("local", "gpt-6.1-sol")
LISTED_ROW = {
    "provider_id": LISTED[0],
    "model": LISTED[1],
    "report_path": "runs/r.json",
    "report_sha256": "0" * 64,
}

# (first sentence, subject of the second, denial span, the word that carries the negation)
PROMPTS = [
    ("A red cup.", "The cat", "has no hat", "no"),
    ("Một cái cốc đỏ.", "Con mèo", "không có mũ", "không"),
    ("一个红色的杯子。", "猫", "没有帽子", "没有"),
    ("Kırmızı bir fincan.", "Kedi", "şapkasız", "sız"),
    ("Красная чашка.", "Кот", "без шляпы", "без"),
    # mixed language and script inside one sentence
    ("A red cup.", "猫", "không đội mũ", "không"),
]


def _settings(**fields: Any) -> RequirementPlannerSettings:
    values: dict[str, Any] = {
        "mode": "required",
        "reviewed_second_reader": JUDGE,
        "authority": [LISTED_ROW],
        **fields,
    }
    return settings_with(**values).model_copy(update={"max_atomic_excerpt_units": 16})


@cache
def _default_settings() -> RequirementPlannerSettings:
    return _settings()


@cache
def _unlisted_settings() -> RequirementPlannerSettings:
    return _settings(authority=[])


def _items(first: str, subject: str, denial: str, quote: str) -> list[dict[str, Any]]:
    return [
        {"segment": 0, "kind": "entity", "excerpt": first.rstrip(".。"), "polarity": "affirmative"},
        {"segment": 1, "kind": "entity", "excerpt": subject, "polarity": "affirmative"},
        {
            "segment": 1,
            "kind": "negative",
            "excerpt": denial,
            "polarity": "negative",
            "negation_quote": quote,
            "depends_on": [1],
        },
    ]


@cache
def _build_default(case: tuple[str, str, str, str]) -> tuple[Any, RequirementLedger]:
    original, ledger, _ = _build(case, _default_settings())
    return original, ledger


def _build(
    case: tuple[str, str, str, str], settings: RequirementPlannerSettings | None = None
) -> tuple[Any, RequirementLedger, RequirementPlannerSettings]:
    first, subject, denial, quote = case
    text = f"{first} {subject} {denial}"
    original = _envelope(text)
    planner = _default_settings() if settings is None else settings
    ledger = construct_reviewed_ledger(
        _proposal(original, _items(first, subject, denial, quote)),
        original=original,
        enhanced=None,
        settings=planner,
        policy=_policy(),
        provider_id="codex-replay",
    )
    return original, ledger, planner


def _policy() -> Any:
    from image_correction.contracts import CorrectionPolicy

    return CorrectionPolicy()


def _authority(
    *, affirmed: bool, human: bool = True, produced_by: tuple[str, str] = LISTED
) -> ReviewedAuthority:
    return ReviewedAuthority(
        produced_by=produced_by, human_reviewed=human, second_reader_affirmed=affirmed
    )


def _first_sentence_ids(ledger: RequirementLedger, first: str) -> set[str]:
    limit = len(first)
    return {
        item.id
        for item in ledger.requirements
        if item.source.end is not None and item.source.end <= limit
    }


@pytest.mark.parametrize("case", PROMPTS)
def test_two_readers_free_the_affirmative_segment_and_keep_the_denial_removal_only(
    case: tuple[str, str, str, str],
) -> None:
    original, ledger, planner = _build(case)
    free = _first_sentence_ids(ledger, case[0])
    assert free and len(free) < len(ledger.requirements)
    scope = reviewed_negative_scope(
        ledger, original=original, settings=planner, authority=_authority(affirmed=True)
    )
    assert scope.isdisjoint(free)
    denial = {item.id for item in ledger.requirements if item.kind is RequirementKind.NEGATIVE}
    assert denial <= scope
    assert scope == {item.id for item in ledger.requirements} - free


@pytest.mark.parametrize("case", PROMPTS)
@pytest.mark.parametrize("kind", ["one_reader", "no_record", "simulation_unlisted"])
def test_anything_short_of_two_readers_leaves_every_segment_removal_only(
    case: tuple[str, str, str, str], kind: str
) -> None:
    original, ledger, planner = _build(case)
    authority = {
        "one_reader": _authority(affirmed=False),
        "no_record": None,
        "simulation_unlisted": _authority(affirmed=True, human=False, produced_by=("x", "y")),
    }[kind]
    scope = reviewed_negative_scope(
        ledger, original=original, settings=planner, authority=authority
    )
    assert scope == {item.id for item in ledger.requirements}


@pytest.mark.parametrize("case", PROMPTS[:3])
def test_a_listed_simulation_earns_authority_like_a_human_reviewer(
    case: tuple[str, str, str, str],
) -> None:
    original, ledger, planner = _build(case)
    scope = reviewed_negative_scope(
        ledger,
        original=original,
        settings=planner,
        authority=_authority(affirmed=True, human=False),
    )
    assert scope.isdisjoint(_first_sentence_ids(ledger, case[0]))


def test_mode_off_grants_nothing_even_with_a_recorded_authority() -> None:
    original, ledger, _ = _build(PROMPTS[1])
    off = settings_with(mode="off", reviewed_second_reader={"mode": "off", "timeout_seconds": 5.0})
    off = off.model_copy(update={"max_atomic_excerpt_units": 16})
    assert (
        reviewed_segment_decisions(
            ledger, original=original, settings=off, authority=_authority(affirmed=True)
        )
        is None
    )
    scope = reviewed_negative_scope(
        ledger, original=original, settings=off, authority=_authority(affirmed=True)
    )
    assert scope == {item.id for item in ledger.requirements}


def test_a_ledger_without_a_checked_record_proves_nothing() -> None:
    original, ledger, planner = _build(PROMPTS[2])
    bare = ledger.model_copy(update={"language_fields": None})
    assert (
        reviewed_segment_decisions(
            bare, original=original, settings=planner, authority=_authority(affirmed=True)
        )
        is None
    )


def test_a_refused_shape_refuses_the_ledger() -> None:
    case = PROMPTS[1]
    original, ledger, planner = _build(case, _settings(max_quote_characters=2))
    assert ledger.language_fields is not None
    assert any(item.shape == "refused" for item in ledger.language_fields.shapes)
    with pytest.raises(ReviewedLedgerError, match="ledger_negation_unsupported"):
        reviewed_negative_scope(
            ledger, original=original, settings=planner, authority=_authority(affirmed=True)
        )


@pytest.mark.parametrize("case", PROMPTS)
@pytest.mark.parametrize("operation", list(EditOperationKind))
def test_only_removal_may_touch_a_removal_only_requirement(
    case: tuple[str, str, str, str], operation: EditOperationKind
) -> None:
    from types import SimpleNamespace
    from typing import cast

    from image_correction.audit_plan import AuditPlan

    original, ledger, planner = _build(case)
    denied = next(item for item in ledger.requirements if item.kind is RequirementKind.NEGATIVE)
    plan = cast(
        AuditPlan,
        SimpleNamespace(
            edits=(SimpleNamespace(requirement_ids=(denied.id,), operation=operation),)
        ),
    )
    call = lambda: require_reviewed_negative_operations(  # noqa: E731
        ledger,
        plan,
        original=original,
        settings=planner,
        authority=_authority(affirmed=True),
    )
    if operation is EditOperationKind.REMOVE:
        call()
    else:
        with pytest.raises(ReviewedLedgerError, match="ledger_negative_operation_not_allowed"):
            call()


@pytest.mark.parametrize("case", PROMPTS)
def test_the_structural_scope_alone_never_frees_a_denied_requirement(
    case: tuple[str, str, str, str],
) -> None:
    original, ledger, planner = _build(case)
    scope = structural_negative_scope(ledger, original=original, settings=planner)
    denial = {item.id for item in ledger.requirements if item.kind is RequirementKind.NEGATIVE}
    assert denial <= scope


# ---- lineage marker: legacy stored bytes keep no authority ---------------------------------------


def _lineage(**overrides: Any) -> ReviewedLedgerLineage:
    original = _envelope("A red cup.")
    values: dict[str, Any] = {
        "source": "reviewer_corrected",
        "planner_provider_id": LISTED[0],
        "planner_model_id": LISTED[1],
        "reviewer_id": "reviewer-1",
        "parent_expected_etag": "a" * 64,
        "parent_attempts": _attempts(),
        "proposal": _proposal(original, [{"segment": 0, "kind": "entity", "excerpt": "cup"}]),
        "child_ledger_id": "ledger-child",
        "child_ledger_sha256": "b" * 64,
        **overrides,
    }
    return ReviewedLedgerLineage.model_validate(values)


def test_a_legacy_lineage_carries_no_authority() -> None:
    legacy = _lineage()
    assert legacy.authority_basis is None and legacy.second_reader_affirmed is False
    assert reviewed_authority_from_lineage(legacy) is None
    assert reviewed_authority_from_lineage(None) is None


def test_a_fields_lineage_replays_its_recorded_authority() -> None:
    stored = _lineage(authority_basis="fields_v1", second_reader_affirmed=True)
    assert reviewed_authority_from_lineage(stored) == ReviewedAuthority(
        produced_by=LISTED, human_reviewed=True, second_reader_affirmed=True
    )
    simulated = _lineage(source="stronger_model_simulation", authority_basis="fields_v1")
    assert reviewed_authority_from_lineage(simulated) == ReviewedAuthority(
        produced_by=LISTED,
        human_reviewed=False,
        second_reader_affirmed=False,
    )


def test_a_recorded_reader_without_a_basis_is_refused() -> None:
    with pytest.raises(ValueError, match="authority_basis"):
        _lineage(second_reader_affirmed=True)


# ---- the agreement rule as a property ------------------------------------------------------------


@given(
    case=st.sampled_from(PROMPTS),
    affirmed=st.booleans(),
    human=st.booleans(),
    listed=st.booleans(),
)
def test_property_a_requirement_is_free_only_when_every_condition_holds(
    case: tuple[str, str, str, str], affirmed: bool, human: bool, listed: bool
) -> None:
    """Free (outside the removal-only scope) implies fields, reader and identity at once."""

    original, ledger = _build_default(case)
    planner = _default_settings()
    configured = planner if listed else _unlisted_settings()
    scope = reviewed_negative_scope(
        ledger,
        original=original,
        settings=configured,
        authority=_authority(affirmed=affirmed, human=human),
    )
    free = {item.id for item in ledger.requirements} - scope
    denial = {item.id for item in ledger.requirements if item.kind is RequirementKind.NEGATIVE}
    assert denial.isdisjoint(free)
    if free:
        assert affirmed and (human or listed)
        decisions = reviewed_segment_decisions(
            ledger,
            original=original,
            settings=configured,
            authority=_authority(affirmed=affirmed, human=human),
        )
        assert decisions is not None
        assert any(item.scope is AuthorityScope.NON_REMOVAL for item in decisions.values())
    assert planner.language_fields.mode == "required"
