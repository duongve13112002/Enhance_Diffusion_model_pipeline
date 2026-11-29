# ruff: noqa: RUF001
# Exact multilingual and confusable fixture text is intentional.
"""T-LANG-MODEL-FIRST S4: a relation envelope on a planner-made ledger needs the second reader.

A planner-made ledger has no lineage authority. The application asks the profile's configured
second reader once and stamps the ledger digest it affirmed on the approval; the gate then frees
the relation group only from that stamp plus a listed planner identity. Prompts are test data in
several languages and one mixed sentence; the model's typing (polarity, quote) is written by hand
and the judge is the labelled ``Judge`` double. Nothing here is live evidence and the source under
test holds no word list.
"""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any, cast

import pytest
from hypothesis import given
from hypothesis import strategies as st

import image_correction.correction_review_operator as operator_module
from image_correction.audit_plan import AuditPlan, EditOperationKind, RequirementKind
from image_correction.config import RequirementPlannerSettings
from image_correction.correction_review_operator import OperatorReviewError
from image_correction.reader_judges import READER_REQUEST_ALLOW_CLOUD
from image_correction.requirement_ledger import (
    LOCAL_PLANNER_PROVIDER_ID,
    RequirementLedger,
)
from image_correction.reviewed_ledger import (
    ReviewedAuthority,
    ReviewedLedgerError,
    construct_reviewed_ledger,
    relation_reader_authority,
    require_affirmative_relation_group,
)
from tests.unit.test_language_fields_runtime import JUDGE, NO_READER, Judge, settings_with
from tests.unit.test_reviewed_ledger_simulation import (
    QWEN_MODEL_ID,
    _attempts,
    _envelope,
    _proposal,
)

LISTED = (LOCAL_PLANNER_PROVIDER_ID, QWEN_MODEL_ID)

# (relation sentence, subject, object, relation excerpt, denial subject, denial span, quote)
CASES = [
    ("A man holding a cup.", "A man", "a cup", "holding", "The cat", "has no hat", "no"),
    (
        "Người đàn ông cầm cái cốc.",
        "Người đàn ông",
        "cái cốc",
        "cầm",
        "Con mèo",
        "không có mũ",
        "không",
    ),
    ("男人拿着杯子。", "男人", "杯子", "拿着", "猫", "没有帽子", "没有"),
    ("Adam bardağı tutuyor.", "Adam", "bardağı", "tutuyor", "Kedi", "şapkasız", "sız"),
    ("Мужчина держит чашку.", "Мужчина", "чашку", "держит", "Кот", "без шляпы", "без"),
    # mixed languages and scripts inside one sentence
    ("Man 拿着 một cái cốc.", "Man", "một cái cốc", "拿着", "猫", "không đội mũ", "không"),
]
Case = tuple[str, str, str, str, str, str, str]


def _settings(*, listed: bool = True, reader: dict[str, Any] | None = None) -> Any:
    row = {
        "provider_id": LISTED[0],
        "model": LISTED[1],
        "report_path": "runs/r.json",
        "report_sha256": "0" * 64,
    }
    planner = settings_with(
        mode="required",
        reviewed_second_reader=JUDGE if reader is None else reader,
        authority=[row] if listed else [],
    )
    return planner.model_copy(update={})


def _items(case: Case) -> list[dict[str, Any]]:
    _, subject, thing, relation, cat, denial, quote = case
    return [
        {"segment": 0, "kind": "entity", "excerpt": subject, "polarity": "affirmative"},
        {"segment": 0, "kind": "entity", "excerpt": thing, "polarity": "affirmative"},
        {
            "segment": 0,
            "kind": "relation",
            "excerpt": relation,
            "polarity": "affirmative",
            "depends_on": [0, 1],
        },
        {"segment": 1, "kind": "entity", "excerpt": cat, "polarity": "affirmative"},
        {
            "segment": 1,
            "kind": "negative",
            "excerpt": denial,
            "polarity": "negative",
            "negation_quote": quote,
            "depends_on": [3],
            "negative_target": "predicate",
        },
    ]


def _live(case: Case, planner: RequirementPlannerSettings) -> tuple[Any, RequirementLedger, Any]:
    """A planner-made ledger: checked record plus its own planner attempts, no lineage."""

    text = f"{case[0]} {case[4]} {case[5]}"
    original = _envelope(text)
    built = construct_reviewed_ledger(
        _proposal(original, _items(case)),
        original=original,
        enhanced=None,
        settings=planner,
        policy=_policy(),
        provider_id="codex-replay",
    )
    ledger = built.model_copy(update={"planner_attempts": _attempts()})
    hold = next(item for item in ledger.requirements if item.kind is RequirementKind.RELATION)
    return original, ledger, hold


def _policy() -> Any:
    from image_correction.contracts import CorrectionPolicy

    return CorrectionPolicy()


def _plan(ledger: RequirementLedger, hold_id: str) -> AuditPlan:
    # Labelled narrow double: only requirement identities/kinds and edit operations are read.
    return cast(
        AuditPlan,
        SimpleNamespace(
            requirements=tuple(SimpleNamespace(id=i.id, kind=i.kind) for i in ledger.requirements),
            edits=(
                SimpleNamespace(
                    requirement_ids=(hold_id,), operation=EditOperationKind.INTERACTION
                ),
            ),
        ),
    )


def _gate(
    case: Case,
    planner: RequirementPlannerSettings,
    stamps: tuple[str | None, ...] | None,
    *,
    stored: ReviewedAuthority | None = None,
) -> None:
    original, ledger, hold = _live(case, planner)
    given_stamps = (ledger.sha256,) if stamps is None else stamps
    authority = relation_reader_authority(ledger, stored, given_stamps)
    require_affirmative_relation_group(
        ledger,
        _plan(ledger, hold.id),
        (hold.id, *hold.depends_on),
        original=original,
        settings=planner,
        authority=authority,
    )


@pytest.mark.parametrize("case", CASES)
def test_the_affirmed_reader_frees_the_relation_group(case: Case) -> None:
    _gate(case, _settings(), None)


@pytest.mark.parametrize("case", CASES)
@pytest.mark.parametrize("kind", ["no_stamp", "null_stamp", "other_ledger", "mixed", "unlisted"])
def test_nothing_short_of_a_bound_stamp_and_a_listed_identity_frees_it(
    case: Case, kind: str
) -> None:
    planner = _settings(listed=kind != "unlisted")
    _, ledger, _ = _live(case, planner)
    stamps: dict[str, tuple[str | None, ...] | None] = {
        "no_stamp": (),
        "null_stamp": (None,),
        # A verdict recorded for a different ledger digest never carries over.
        "other_ledger": ("0" * 64,),
        # One approval unstamped among stamped ones leaves the whole group removal-only.
        "mixed": (ledger.sha256, None),
        "unlisted": None,
    }
    with pytest.raises(ReviewedLedgerError, match="relation_envelope_negative_scope"):
        _gate(case, planner, stamps[kind])


@pytest.mark.parametrize("case", CASES[:3])
def test_an_affirming_reader_never_frees_the_denial_itself(case: Case) -> None:
    planner = _settings()
    original, ledger, _ = _live(case, planner)
    denial = next(item for item in ledger.requirements if item.kind is RequirementKind.NEGATIVE)
    with pytest.raises(ReviewedLedgerError, match="relation_envelope_negative_scope"):
        require_affirmative_relation_group(
            ledger,
            _plan(ledger, denial.id),
            (denial.id,),
            original=original,
            settings=planner,
            authority=relation_reader_authority(ledger, None, (ledger.sha256,)),
        )


def test_the_stored_lineage_authority_wins_over_any_stamp() -> None:
    planner = _settings()
    _, ledger, _ = _live(CASES[0], planner)
    stored = ReviewedAuthority(
        produced_by=LISTED, human_reviewed=True, second_reader_affirmed=False
    )
    assert relation_reader_authority(ledger, stored, (ledger.sha256,)) is stored
    assert relation_reader_authority(ledger, None, ()) is None
    live = relation_reader_authority(ledger, None, (ledger.sha256,))
    assert live == ReviewedAuthority.live(second_reader_affirmed=True)


@given(
    stamps=st.lists(st.sampled_from(["same", "other", None]), max_size=4),
    stored=st.booleans(),
)
def test_property_authority_needs_a_stored_record_or_only_bound_stamps(
    stamps: list[str | None], stored: bool
) -> None:
    _, ledger, _ = _CACHE
    record = (
        ReviewedAuthority(produced_by=LISTED, human_reviewed=True, second_reader_affirmed=True)
        if stored
        else None
    )
    values = [ledger.sha256 if item == "same" else item for item in stamps]
    values = [("f" * 64) if item == "other" else item for item in values]
    got = relation_reader_authority(ledger, record, tuple(values))
    bound = bool(values) and all(item == ledger.sha256 for item in values)
    assert (got is not None) == (stored or bound)
    if got is not None and not stored:
        assert got.human_reviewed is False and got.second_reader_affirmed is True


_CACHE = _live(CASES[0], _settings())


# ---- the application's own call: _live_reader_stamp ---------------------------------------------


def _stamp(
    case: Case,
    planner: RequirementPlannerSettings,
    judge: Any,
    monkeypatch: pytest.MonkeyPatch,
    *,
    stored: ReviewedAuthority | None = None,
    allow_cloud: bool = True,
) -> str | None:
    original, ledger, _ = _live(case, planner)
    # Labelled doubles: the bundle only supplies its ledger, and the request parse is replaced by
    # the original prompt envelope the ledger was built from.
    monkeypatch.setattr(operator_module, "request_prompt_envelopes", lambda _: (original, None))
    return operator_module._live_reader_stamp(
        cast(Any, SimpleNamespace(second_reader=None)),
        planner,
        cast(Any, SimpleNamespace(ledger=ledger)),
        cast(Any, SimpleNamespace(policy=SimpleNamespace(allow_cloud=allow_cloud))),
        stored,
        job_id="job-1",
        second_reader=judge,
    )


@pytest.mark.parametrize("case", CASES)
def test_the_reader_runs_once_and_stamps_the_ledger_it_affirmed(
    case: Case, monkeypatch: pytest.MonkeyPatch
) -> None:
    planner = _settings()
    judge = Judge()
    stamp = _stamp(case, planner, judge, monkeypatch)
    assert stamp == _live(case, planner)[1].sha256
    assert judge.timeouts == [7.5]


@pytest.mark.parametrize("case", CASES[:2])
@pytest.mark.parametrize(
    ("judge", "code"),
    [
        (Judge("negated"), "reviewed_second_reader_not_affirmed"),
        (Judge("unknown"), "reviewed_second_reader_not_affirmed"),
        (Judge(broken=True), "reviewed_second_reader_not_affirmed"),
        (None, "reviewed_second_reader_unavailable"),
    ],
)
def test_a_reader_that_disagrees_or_is_missing_refuses_instead_of_stamping(
    case: Case, judge: Any, code: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    with pytest.raises(OperatorReviewError, match=code):
        _stamp(case, _settings(), judge, monkeypatch)


@pytest.mark.parametrize("case", CASES[:2])
def test_a_profile_with_no_reader_stamps_nothing_and_the_gate_refuses(
    case: Case, monkeypatch: pytest.MonkeyPatch
) -> None:
    planner = _settings(reader=NO_READER)
    judge = Judge("negated")
    assert _stamp(case, planner, judge, monkeypatch) is None
    assert judge.timeouts == []
    with pytest.raises(ReviewedLedgerError, match="relation_envelope_negative_scope"):
        _gate(case, planner, ())


@pytest.mark.parametrize("allow_cloud", [True, False])
def test_the_applications_reader_call_binds_the_requests_cloud_permission(
    allow_cloud: bool, monkeypatch: pytest.MonkeyPatch
) -> None:
    seen: list[bool | None] = []

    class Spy(Judge):
        def __call__(self, **kwargs: Any) -> Any:
            seen.append(READER_REQUEST_ALLOW_CLOUD.get())
            return super().__call__(**kwargs)

    _stamp(CASES[0], _settings(), Spy(), monkeypatch, allow_cloud=allow_cloud)
    assert seen == [allow_cloud]
    assert READER_REQUEST_ALLOW_CLOUD.get() is None


def test_a_reviewed_child_asks_no_second_reader_here(monkeypatch: pytest.MonkeyPatch) -> None:
    judge = Judge("negated")
    stored = ReviewedAuthority(produced_by=LISTED, human_reviewed=True, second_reader_affirmed=True)
    assert _stamp(CASES[0], _settings(), judge, monkeypatch, stored=stored) is None
    assert judge.timeouts == []


def test_the_composition_reader_is_the_fallback_when_none_is_passed(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    planner = _settings()
    original, ledger, _ = _live(CASES[0], planner)
    monkeypatch.setattr(operator_module, "request_prompt_envelopes", lambda _: (original, None))
    judge = Judge()
    stamp = operator_module._live_reader_stamp(
        cast(Any, SimpleNamespace(second_reader=judge)),
        planner,
        cast(Any, SimpleNamespace(ledger=ledger)),
        cast(Any, SimpleNamespace(policy=SimpleNamespace(allow_cloud=True))),
        None,
        job_id="job-1",
        second_reader=None,
    )
    assert stamp == ledger.sha256 and judge.timeouts == [7.5]
