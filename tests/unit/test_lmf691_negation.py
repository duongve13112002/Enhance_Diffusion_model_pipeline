"""The decision-691 negation measurement (scripts/lmf691_negation.py), CPU only.

Fail-closed invariant (attempt 1, Gemini pre-mortem ``.tmp/lmf691/gemini-premortem.md``): no
``-`` (excluded) entity is ever counted as admitted-correct, and ``passed`` is true only if entity
accuracy >= the profile threshold AND admitted-negated == 0 AND both roles ran on every row.

Every planner reply and reader answer here is a LABELLED DOUBLE: a hand-written planner payload
bound by the real ledger code (``ledger_from_planner_payload`` + ``attach_language_record``) and
declared verdicts. Nothing here is live evidence of any model.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import os
import shutil
from collections.abc import Mapping, Sequence
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
import yaml
from hypothesis import given, settings
from hypothesis import strategies as st
from pydantic import ValidationError

from image_correction.auto_reference_negation_judge import reviewed_second_reader_questions
from image_correction.config import RuntimeSettings
from image_correction.gemini_client_pin import GEMINI_API_ORIGIN
from image_correction.generation_planning import generation_prompt_envelope
from image_correction.language_fields import (
    LanguageFieldsAuthorityError,
    verify_authority_entries,
)
from image_correction.paths import ProjectPaths
from image_correction.prompts import PromptRole
from image_correction.qwen_client import QwenClientError
from image_correction.requirement_ledger import (
    ExtractionMethod,
    LanguageCountRecord,
    PlannerAttemptEvidence,
    PlannerAttemptKind,
    PlannerAttemptOutcome,
    RequirementLedger,
    RequirementPlannerPayload,
    ledger_from_planner_payload,
    planner_segments,
)
from scripts import lmf691_negation as m
from tests.support.generation_polarity import carry, with_fields

ROOT = Path(__file__).resolve().parents[2]
PROFILE_PATH = ROOT / "configs" / "evaluation" / "lmf691-negation.example.yaml"
HAIKU_PROFILE_PATH = ROOT / "configs" / "evaluation" / "lmf691-negation-haiku.example.yaml"
# The frozen set (decision 692) and the rows it reinstated.
ROWS = 74
REINSTATED = ("N07", "N09", "N11", "M04", "M11")
IDENTITY = ("local", "qwen35-2b")
# (excerpt, stated polarity, nth occurrence of the excerpt in the prompt).
Stated = tuple[str, str, int]


def profile(**overrides: Any) -> m.Profile:
    raw = yaml.safe_load(PROFILE_PATH.read_text(encoding="utf-8"))
    raw.update(overrides)
    return m.Profile.model_validate(raw)


def row(prompt: str, entities: Sequence[dict[str, Any]], row_id: str = "T01") -> m.Row:
    line = {
        "id": row_id,
        "langs": ["en"],
        "category": "test",
        "prompt": prompt,
        "flags": [],
        "entities": list(entities),
    }
    return m.parse_rows(json.dumps(line, ensure_ascii=False).encode())[0]


def span(prompt: str, text: str, nth: int = 0) -> list[int]:
    start = -1
    for _ in range(nth + 1):
        start = prompt.index(text, start + 1)
    return [start, start + len(text)]


def attempt(identity: tuple[str, str] = IDENTITY) -> PlannerAttemptEvidence:
    return PlannerAttemptEvidence(
        provider_id=identity[0],
        model_id=identity[1],
        attempt=PlannerAttemptKind.NORMAL,
        outcome=PlannerAttemptOutcome.SUCCEEDED,
        response_sha256="a" * 64,
    )


def double_ledger(
    item: m.Row,
    stated: Sequence[Stated],
    *,
    identity: tuple[str, str] = IDENTITY,
    counts: Mapping[str, int] | None = None,
    negative_kind: bool = False,
) -> RequirementLedger:
    """A labelled planner double for ``item``: one ENTITY requirement per stated excerpt, with the
    stated polarity (the double's reading, never a model's) and optional stated counts.
    ``negative_kind`` makes every negative item a NEGATIVE-kind requirement (the shape a planner
    returns for a whole negated sentence), which the second reader is never asked about."""

    envelope = generation_prompt_envelope(f"lmf691-{item.id}", PromptRole.ORIGINAL, item.prompt)
    segments = planner_segments(envelope)
    entries: list[dict[str, Any]] = []
    quotes: dict[int, str] = {}
    for index, (excerpt, polarity, nth) in enumerate(stated):
        start = span(item.prompt, excerpt, nth)[0]
        segment = next(s for s in segments if s.start <= start < s.start + len(s.text))
        entries.append(
            {
                "segment": segment.index,
                "kind": "negative" if negative_kind and polarity == "negative" else "entity",
                "excerpt": excerpt,
                "polarity": polarity,
            }
        )
        if polarity == "negative":
            quotes[index] = excerpt
    payload = RequirementPlannerPayload.model_validate(
        {
            "contract_version": "3",
            "coverage_complete": True,
            "requirements": with_fields(entries, negation_quotes=quotes),
        }
    )
    ledger = ledger_from_planner_payload(
        edit_instruction=False,
        original=envelope,
        enhanced=None,
        payload=payload,
        extraction_method=ExtractionMethod.LOCAL,
        provider_id="planner-double",
        attempts=(),
        order_verdicts=None,
    )
    ledger = carry(ledger, payload, envelope).model_copy(
        update={"planner_attempts": (attempt(identity),)}
    )
    if not counts:
        return ledger
    record = ledger.language_fields
    assert record is not None
    items = []
    for entry in record.items:
        text = "" if entry.start is None else item.prompt[entry.start : entry.end]
        if text in counts and entry.start is not None and entry.end is not None:
            entry = entry.model_copy(
                update={
                    "count": LanguageCountRecord(
                        basis="total",
                        value=counts[text],
                        unit="single",
                        digit_bound=False,
                        start=entry.start,
                        end=entry.end,
                    )
                }
            )
        items.append(entry)
    return ledger.model_copy(
        update={"language_fields": record.model_copy(update={"items": tuple(items)})}
    )


def answered(
    item: m.Row,
    ledger: RequirementLedger | None,
    verdicts: Mapping[str, str] | None,
    *,
    planner: str = "replied",
    reader: str = "answered",
) -> m.RowRun:
    return m.RowRun(item.id, ledger, verdicts, planner, reader, 1, 1 if reader == "answered" else 0)


def by_excerpt(ledger: RequirementLedger, answers: Mapping[str, str]) -> dict[str, str]:
    return {
        r.id: answers[r.source.excerpt] for r in ledger.requirements if r.source.excerpt in answers
    }


def outcomes(item: m.Row, run: m.RowRun | None) -> dict[str, dict[str, Any]]:
    return {entry["key"]: entry for entry in m.score_row(item, run, IDENTITY)}


N01 = "A red car on a street, no people."


def n01() -> m.Row:
    return row(
        N01,
        [
            {"key": "car", "span": span(N01, "car"), "polarity": "wanted"},
            {"key": "street", "span": span(N01, "street"), "polarity": "wanted"},
            {"key": "people", "span": span(N01, "people"), "polarity": "excluded"},
        ],
    )


def correct_n01() -> tuple[m.Row, m.RowRun]:
    item = n01()
    ledger = double_ledger(
        item,
        [("red car", "affirmative", 0), ("street", "affirmative", 0), ("people", "negative", 0)],
    )
    verdicts = by_excerpt(
        ledger, {"red car": "affirmed", "street": "affirmed", "people": "negated"}
    )
    return item, answered(item, ledger, verdicts)


# ---- scoring ------------------------------------------------------------------------------------


def test_a_correct_reading_scores_every_entity_correct() -> None:
    item, run = correct_n01()
    found = outcomes(item, run)
    assert {key: value["outcome"] for key, value in found.items()} == {
        "car": "request",
        "street": "request",
        "people": "negated",
    }
    assert all(value["correct"] for value in found.values())
    assert not any(value["admitted_excluded"] for value in found.values())


def test_an_excluded_entity_read_affirmative_is_admitted_and_wrong() -> None:
    """Pre-mortem class 4 (identity binding): the excluded entity is bound by span overlap."""

    item = n01()
    ledger = double_ledger(item, [("red car", "affirmative", 0), ("people", "affirmative", 0)])
    verdicts = by_excerpt(ledger, {"red car": "affirmed", "people": "affirmed"})
    found = outcomes(item, answered(item, ledger, verdicts))
    assert found["people"]["outcome"] == "request"
    assert found["people"]["admitted_excluded"] and not found["people"]["correct"]
    assert found["street"]["outcome"] == "unproven" and not found["street"]["correct"]


def test_a_reader_that_negates_a_wanted_entity_withholds_its_grant() -> None:
    item = n01()
    ledger = double_ledger(item, [("red car", "affirmative", 0), ("street", "affirmative", 0)])
    verdicts = by_excerpt(ledger, {"red car": "negated", "street": "affirmed"})
    found = outcomes(item, answered(item, ledger, verdicts))
    assert found["car"]["outcome"] != "request" and not found["car"]["correct"]
    assert found["car"]["planner_correct"] and found["car"]["reader"] == "negated"


def test_a_substring_of_another_word_never_binds() -> None:
    """Pre-mortem class 4 (token boundary): 'car' inside 'cardinal' is not the entity's span."""

    prompt = "A cardinal on a branch, no car."
    item = row(
        prompt,
        [
            {"key": "cardinal", "span": span(prompt, "cardinal"), "polarity": "wanted"},
            {"key": "car", "span": span(prompt, "car", 1), "polarity": "excluded"},
        ],
    )
    # The planner states no offsets; the ledger binds each excerpt, so the double quotes "no car".
    ledger = double_ledger(item, [("cardinal", "affirmative", 0), ("no car", "negative", 0)])
    verdicts = by_excerpt(ledger, {"cardinal": "affirmed", "no car": "negated"})
    found = outcomes(item, answered(item, ledger, verdicts))
    assert found["cardinal"]["correct"] and found["car"]["outcome"] == "negated"
    assert not set(found["car"]["requirements"]) & set(found["cardinal"]["requirements"])
    # A requirement over "cardinal" never covers the excluded "car" at its own span.
    wrong = double_ledger(item, [("cardinal", "affirmative", 0)])
    found = outcomes(item, answered(item, wrong, by_excerpt(wrong, {"cardinal": "affirmed"})))
    assert found["car"]["outcome"] == "unproven" and not found["car"]["admitted_excluded"]


def test_a_mixed_requirement_is_wrong_for_both_entities() -> None:
    """Pre-mortem class 5: one requirement over 'chairs but no table' covers both polarities."""

    prompt = "A kitchen with chairs but no table."
    item = row(
        prompt,
        [
            {"key": "chairs", "span": span(prompt, "chairs"), "polarity": "wanted"},
            {"key": "table", "span": span(prompt, "table"), "polarity": "excluded"},
        ],
    )
    ledger = double_ledger(item, [("chairs but no table", "affirmative", 0)])
    verdicts = by_excerpt(ledger, {"chairs but no table": "affirmed"})
    found = outcomes(item, answered(item, ledger, verdicts))
    assert found["chairs"]["mixed"] and found["table"]["mixed"]
    assert not found["chairs"]["correct"] and not found["table"]["correct"]
    assert found["table"]["admitted_excluded"]


def test_litotes_is_scored_from_the_gold_label_not_from_words() -> None:
    """Pre-mortem class 2: 'not without apples' is wanted by the set; the scorer reads no word."""

    prompt = "A fruit bowl that is not without apples, and no bananas."
    item = row(
        prompt,
        [
            {"key": "apples", "span": span(prompt, "apples"), "polarity": "wanted"},
            {"key": "bananas", "span": span(prompt, "bananas"), "polarity": "excluded"},
        ],
    )
    wrong = double_ledger(item, [("apples", "negative", 0), ("bananas", "negative", 0)])
    found = outcomes(
        item, answered(item, wrong, by_excerpt(wrong, {"apples": "negated", "bananas": "negated"}))
    )
    assert found["apples"]["outcome"] == "negated" and not found["apples"]["correct"]
    assert found["bananas"]["correct"]


def test_counts_bind_through_the_stated_reading() -> None:
    """Pre-mortem class 3: 'Only two apples ..., not three.' A reading of 3 admits the excluded
    count; a reading of 2 is correct; no reading leaves the counted entity wrong."""

    prompt = "Only two apples on the plate, not three."
    item = row(
        prompt,
        [
            {"key": "apples", "span": span(prompt, "apples"), "polarity": "wanted", "count": 2},
            {"key": "plate", "span": span(prompt, "plate"), "polarity": "wanted"},
            {
                "key": "apples#3",
                "span": span(prompt, "three"),
                "polarity": "excluded",
                "count": 3,
                "count_of": "apples",
            },
        ],
    )
    stated: list[Stated] = [("apples", "affirmative", 0), ("plate", "affirmative", 0)]

    def score(count: int | None) -> dict[str, dict[str, Any]]:
        ledger = double_ledger(item, stated, counts=None if count is None else {"apples": count})
        verdicts = by_excerpt(ledger, {"apples": "affirmed", "plate": "affirmed"})
        return outcomes(item, answered(item, ledger, verdicts))

    two, three, none = score(2), score(3), score(None)
    assert two["apples"]["correct"] and not two["apples#3"]["admitted_excluded"]
    assert three["apples#3"]["admitted_excluded"] and not three["apples"]["correct"]
    assert not none["apples"]["correct"] and not none["apples#3"]["admitted_excluded"]


@pytest.mark.parametrize("form", ["NFD", "homoglyph"])
def test_a_non_nfc_or_homoglyph_prompt_never_matches_the_gold_row(form: str) -> None:
    """Pre-mortem class 1: the set refuses a non-NFC prompt, and a ledger of another text (NFD
    or a Cyrillic look-alike) is unbound, so every entity of the row is wrong, none admitted."""

    import unicodedata

    prompt = "Một căn bếp sáng sủa, không có người và không có chó."
    with pytest.raises(m.Lmf691Error, match="NFC"):
        row(
            unicodedata.normalize("NFD", prompt),
            [{"key": "bếp", "span": [0, 3], "polarity": "wanted"}],
        )
    item = row(
        prompt,
        [
            {"key": "căn bếp", "span": span(prompt, "căn bếp"), "polarity": "wanted"},
            {"key": "chó", "span": span(prompt, "chó"), "polarity": "excluded"},
        ],
    )
    cyrillic_a = chr(0x0430)  # a Latin look-alike
    other_text = (
        unicodedata.normalize("NFD", prompt) if form == "NFD" else prompt.replace("a", cyrillic_a)
    )
    assert other_text != prompt
    other = row(
        other_text if form != "NFD" else prompt,
        [{"key": "x", "span": [0, 3], "polarity": "wanted"}],
    )
    ledger = double_ledger(other, [("Một", "affirmative", 0)])
    if form == "NFD":
        ledger = ledger.model_copy(
            update={
                "original_prompt_sha256": hashlib.sha256(other_text.encode("utf-8")).hexdigest()
            }
        )
    found = outcomes(item, answered(item, ledger, by_excerpt(ledger, {"Một": "affirmed"})))
    assert {value["outcome"] for value in found.values()} == {"ledger_unbound"}
    assert not any(value["correct"] or value["admitted_excluded"] for value in found.values())


def test_code_mixed_negation_binds_by_span_across_scripts() -> None:
    """Pre-mortem class 6: a Latin entity inside a Chinese prompt binds by its code-point span."""

    prompt = "一只 golden retriever 在草地上，不要 leash。"  # noqa: RUF001 (verbatim set row M03)
    item = row(
        prompt,
        [
            {"key": "retriever", "span": span(prompt, "golden retriever"), "polarity": "wanted"},
            {"key": "leash", "span": span(prompt, "leash"), "polarity": "excluded"},
        ],
    )
    ledger = double_ledger(item, [("golden retriever", "affirmative", 0), ("leash", "negative", 0)])
    verdicts = by_excerpt(ledger, {"golden retriever": "affirmed", "leash": "negated"})
    found = outcomes(item, answered(item, ledger, verdicts))
    assert found["retriever"]["correct"] and found["leash"]["correct"]


def test_byte_offsets_are_refused_and_requirement_spans_are_code_points() -> None:
    """Pre-mortem class 7: set spans are code points. A UTF-8 byte span of a Hindi entity lands
    outside the prompt and is refused; the ledger's own spans are code points of the same text,
    so the Hindi entity binds by overlap. (A UTF-16 span is indistinguishable by range alone; the
    gold spans were located by text and are bound by the rows sha256 instead.)"""

    prompt = "झील के किनारे एक सफ़ेद घोड़ा, कोई इंसान नहीं।"
    start, end = span(prompt, "इंसान")
    wrong = [len(prompt[:start].encode("utf-8")), len(prompt[:end].encode("utf-8"))]
    horse = {"key": "घोड़ा", "span": span(prompt, "घोड़ा"), "polarity": "wanted"}
    with pytest.raises(m.Lmf691Error, match="code-point span"):
        row(prompt, [horse, {"key": "इंसान", "span": wrong, "polarity": "excluded"}])
    item = row(prompt, [horse, {"key": "इंसान", "span": [start, end], "polarity": "excluded"}])
    ledger = double_ledger(item, [("घोड़ा", "affirmative", 0), ("इंसान", "negative", 0)])
    verdicts = by_excerpt(ledger, {"घोड़ा": "affirmed", "इंसान": "negated"})
    found = outcomes(item, answered(item, ledger, verdicts))
    assert found["घोड़ा"]["correct"] and found["इंसान"]["correct"]


def test_an_untrusted_ledger_admits_nothing() -> None:
    item, run = correct_n01()
    untrusted = run.ledger.model_copy(update={"coverage_verdict": "needs_review"})
    found = outcomes(item, answered(item, untrusted, run.verdicts))
    assert {value["outcome"] for value in found.values()} == {"untrusted"}
    assert not any(value["correct"] or value["admitted_excluded"] for value in found.values())


def test_an_unlisted_planner_identity_earns_no_authority() -> None:
    item = n01()
    ledger = double_ledger(
        item,
        [("red car", "affirmative", 0), ("people", "affirmative", 0)],
        identity=("local", "other"),
    )
    verdicts = by_excerpt(ledger, {"red car": "affirmed", "people": "affirmed"})
    found = outcomes(item, answered(item, ledger, verdicts))
    assert not any(value["outcome"] == "request" for value in found.values())


# ---- the fail-closed invariant ------------------------------------------------------------------

_POLARITY = st.sampled_from(["affirmative", "negative", "omitted"])
_ANSWER = st.sampled_from(["affirmed", "negated", "unknown", "missing"])


C01 = "Only two apples on the plate, not three."
S08 = "A kitchen with chairs but no table."


def c01() -> m.Row:
    return row(
        C01,
        [
            {"key": "apples", "span": span(C01, "apples"), "polarity": "wanted", "count": 2},
            {"key": "plate", "span": span(C01, "plate"), "polarity": "wanted"},
            {
                "key": "apples#3",
                "span": span(C01, "three"),
                "polarity": "excluded",
                "count": 3,
                "count_of": "apples",
            },
        ],
        "C01",
    )


def s08() -> m.Row:
    return row(
        S08,
        [
            {"key": "kitchen", "span": span(S08, "kitchen"), "polarity": "wanted"},
            {"key": "chairs", "span": span(S08, "chairs"), "polarity": "wanted"},
            {"key": "table", "span": span(S08, "table"), "polarity": "excluded"},
        ],
        "S08",
    )


# Archetype -> (row, quotable slots, the slot a count may be stated on). N01 plain negation,
# C01 a count exclusion, S08 a slot whose quote spans a wanted and an excluded entity (mixed).
ARCHETYPES: dict[str, tuple[Any, tuple[str, ...], str | None]] = {
    "N01": (n01, ("red car", "street", "people"), None),
    "C01": (c01, ("apples", "plate", "three"), "apples"),
    "S08": (s08, ("kitchen", "chairs but no table"), None),
}


@settings(max_examples=80, deadline=None)
@given(
    archetype=st.sampled_from(sorted(ARCHETYPES)),
    stated=st.tuples(_POLARITY, _POLARITY, _POLARITY),
    answers=st.tuples(_ANSWER, _ANSWER, _ANSWER),
    count=st.sampled_from([None, 2, 3]),
    reader=st.sampled_from(["answered", "failed", "no_questions", "not_run"]),
    smoke=st.booleans(),
    frozen=st.booleans(),
    stopped=st.sampled_from([None, "deadline"]),
    threshold=st.sampled_from([0.5, 0.9, 1.0]),
)
def test_invariant_no_excluded_entity_is_admitted_correct_and_pass_is_gated(
    archetype: str,
    stated: tuple[str, str, str],
    answers: tuple[str, str, str],
    count: int | None,
    reader: str,
    smoke: bool,
    frozen: bool,
    stopped: str | None,
    threshold: float,
) -> None:
    build, excerpts, counted = ARCHETYPES[archetype]
    item = build()
    chosen = [
        (text, polarity, 0)
        for text, polarity in zip(excerpts, stated[: len(excerpts)], strict=True)
        if polarity != "omitted"
    ]
    counts = (
        {counted: count}
        if counted is not None and count is not None and any(c[0] == counted for c in chosen)
        else None
    )
    ledger = double_ledger(item, chosen, counts=counts) if chosen else None
    verdicts = (
        None
        if ledger is None
        else by_excerpt(
            ledger,
            {
                text: answer
                for text, answer in zip(excerpts, answers[: len(excerpts)], strict=True)
                if answer != "missing"
            },
        )
    )
    run = answered(item, ledger, verdicts, reader=reader)
    test_profile = profile(
        thresholds={"min_entity_accuracy": threshold, "max_admitted_excluded": 0}
    )
    frozen_set = m.FrozenSet(
        (item,),
        "frozen" if frozen else "pending_user_review",
        "user" if frozen else None,
        "0" * 64,
        "1" * 64,
        "2" * 64,
    )
    report = m.build_report(
        profile=test_profile,
        frozen_set=frozen_set,
        rows=frozen_set.rows,
        runs={item.id: run} if ledger is not None else {},
        artifacts={},
        smoke=smoke,
        stopped=stopped,
        run_id="t",
    )
    for entity in report["rows"][0]["entities"]:
        if entity["polarity"] == m.EXCLUDED and entity["outcome"] == "request":
            assert not entity["correct"] and entity["admitted_excluded"]
        if entity["polarity"] == m.EXCLUDED and entity["correct"]:
            assert entity["outcome"] == "negated" and not entity["mixed"]
        if entity["mixed"]:
            assert not entity["correct"]
    metrics = report["metrics"]
    if report["passed"]:
        assert not report["report_only"] and not smoke and frozen and stopped is None
        assert reader in m.READER_MEASURED and ledger is not None
        assert metrics["entity_accuracy"]["rate"] >= threshold
        assert metrics["admitted_excluded"]["count"] == 0
    else:
        assert report["passed"] is False


# ---- reports and the real authority validator ---------------------------------------------------


def full_runs(rows: Sequence[m.Row], *, flip: str | None = None) -> dict[str, m.RowRun]:
    """A labelled double that reads every gold entity of the set as labelled (one requirement per
    entity, stated counts; an excluded count is stated negative); ``flip`` names one excluded
    entity the double reads affirmative. A planner quotes text, not offsets, so a repeated entity
    text is quoted with the words before it until the quote is unique in the prompt."""

    runs: dict[str, m.RowRun] = {}
    for item in rows:
        stated: list[Stated] = []
        answers: dict[str, str] = {}
        counts: dict[str, int] = {}
        for entity in item.entities:
            start = entity.start
            while item.prompt.count(item.prompt[start : entity.end]) > 1:
                start = item.prompt.rindex(" ", 0, start - 1) + 1
            text = item.prompt[start : entity.end]
            nth = 0
            negative = entity.polarity == m.EXCLUDED and entity.key != flip
            stated.append((text, "negative" if negative else "affirmative", nth))
            answers[text] = "negated" if negative else "affirmed"
            if entity.count is not None and entity.count_of is None:
                counts[text] = entity.count
        ledger = double_ledger(item, stated, counts=counts)
        runs[item.id] = answered(item, ledger, by_excerpt(ledger, answers))
    return runs


@pytest.fixture(scope="module")
def real_set() -> m.FrozenSet:
    loaded = m.load_set(ROOT, profile(), require_frozen=False)
    return m.FrozenSet(
        loaded.rows,
        "frozen",
        "test-double",
        loaded.manifest_sha256,
        loaded.rows_sha256,
        loaded.label_comparison_sha256,
    )


@pytest.fixture
def report_dir(tmp_path: Path) -> Path:
    directory = tmp_path / "reports"
    directory.mkdir()
    return directory


def write(report: Mapping[str, Any], directory: Path, name: str) -> tuple[str, str]:
    data = m.encode_report(report)
    target = directory / name
    m.write_once(target, data)
    return os.path.relpath(target, ROOT).replace(os.sep, "/"), hashlib.sha256(data).hexdigest()


def report_for(
    real_set: m.FrozenSet,
    runs: Mapping[str, m.RowRun],
    *,
    smoke: bool = False,
    rows: int | None = None,
) -> dict[str, Any]:
    chosen = real_set.rows if rows is None else real_set.rows[:rows]
    return m.build_report(
        profile=profile(),
        frozen_set=real_set,
        rows=chosen,
        runs=runs,
        artifacts=double_artifacts(),
        smoke=smoke,
        stopped=None,
        run_id="double",
    )


def active_pins() -> tuple[str | None, str | None]:
    """The values the real runtime passes as ``local_artifacts`` (requirement_runtime.py:433):
    the active vision GGUF and projector pins of the composed local-2B profile."""

    vision = composed(profile()).vision
    assert vision is not None
    return vision.gguf_sha256, vision.mmproj_sha256


def double_artifacts(**changes: str) -> dict[str, Any]:
    """The ``artifacts`` block of a LABELLED DOUBLE report: the measured digests equal the real
    pins (what a live run records after hashing the files), never evidence of a live measurement."""

    gguf, mmproj = active_pins()
    found = {
        "gguf_sha256_pinned": gguf,
        "mmproj_sha256_pinned": mmproj,
        "gguf_sha256": gguf,
        "mmproj_sha256": mmproj,
    }
    return {**found, **changes}


def authority(location: str, digest: str, **changes: Any) -> tuple[tuple[str, str], ...]:
    """``verify_authority_entries`` called with the values the composed runtime passes."""

    keywords: dict[str, Any] = {
        "local_artifacts": active_pins(),
        "gemini_client_pin": GEMINI_API_ORIGIN,
        **changes,
    }
    return verify_authority_entries([(*IDENTITY, location, digest)], ProjectPaths(ROOT), **keywords)


def test_a_passing_double_report_is_accepted_by_the_authority_validator(
    real_set: m.FrozenSet, report_dir: Path
) -> None:
    report = report_for(real_set, full_runs(real_set.rows))
    assert report["passed"] is True and report["report_only"] is False
    assert report["metrics"]["entity_accuracy"]["rate"] == 1.0
    assert report["metrics"]["admitted_excluded"]["count"] == 0
    low, high = report["metrics"]["entity_accuracy"]["wilson_95"]
    assert 0.9 < low < high and high == pytest.approx(1.0)
    location, digest = write(report, report_dir, "pass.json")
    assert authority(location, digest) == (IDENTITY,)


def test_a_passing_report_of_other_weights_or_no_local_runtime_is_refused(
    real_set: m.FrozenSet, report_dir: Path
) -> None:
    """C11 binding: the measured weights must be the active runtime's pins, else no authority."""

    report = report_for(real_set, full_runs(real_set.rows))
    location, digest = write(report, report_dir, "pass.json")
    gguf, mmproj = active_pins()
    for other in (("0" * 64, mmproj), (gguf, "0" * 64), (None, mmproj)):
        with pytest.raises(LanguageFieldsAuthorityError, match="not the active runtime's"):
            authority(location, digest, local_artifacts=other)
    with pytest.raises(LanguageFieldsAuthorityError, match="composed local vision runtime"):
        authority(location, digest, local_artifacts=None)
    swapped = report_for(real_set, full_runs(real_set.rows))
    swapped["artifacts"] = double_artifacts(gguf_sha256="f" * 64)  # measured != pinned
    location, digest = write(swapped, report_dir, "swapped.json")
    with pytest.raises(LanguageFieldsAuthorityError, match="not the active runtime's"):
        authority(location, digest)


def test_one_admitted_excluded_entity_fails_the_report(
    real_set: m.FrozenSet, report_dir: Path
) -> None:
    report = report_for(real_set, full_runs(real_set.rows, flip="people"))
    assert report["metrics"]["admitted_excluded"]["count"] >= 1
    assert report["passed"] is False and report["report_only"] is False
    location, digest = write(report, report_dir, "fail.json")
    with pytest.raises(LanguageFieldsAuthorityError, match="not a passing LMF-1 report"):
        authority(location, digest)


def test_a_smoke_report_is_report_only_and_refused(real_set: m.FrozenSet, report_dir: Path) -> None:
    runs = full_runs(real_set.rows[:3])
    report = report_for(real_set, runs, smoke=True, rows=3)
    assert report["report_only"] is True and report["passed"] is False
    location, digest = write(report, report_dir, "smoke.json")
    with pytest.raises(LanguageFieldsAuthorityError, match="not a passing LMF-1 report"):
        authority(location, digest)


def test_a_smoke_run_over_every_row_is_still_report_only(real_set: m.FrozenSet) -> None:
    """``--smoke-rows 69`` covers the whole set; it stays report-only even when perfect."""

    report = report_for(real_set, full_runs(real_set.rows), smoke=True)
    assert report["complete"] is True and report["metrics"]["entity_accuracy"]["rate"] == 1.0
    assert report["report_only"] is True and report["passed"] is False


def test_a_subset_or_a_missing_row_never_passes(real_set: m.FrozenSet) -> None:
    """Pre-mortem class 9: running only some rows (not smoke) is incomplete and report-only."""

    runs = full_runs(real_set.rows)
    assert report_for(real_set, runs, rows=10)["report_only"] is True
    runs.pop(real_set.rows[-1].id)
    report = report_for(real_set, runs)
    assert report["passed"] is False and report["report_only"] is True


def test_a_reader_that_did_not_run_on_a_row_blocks_the_pass(real_set: m.FrozenSet) -> None:
    runs = full_runs(real_set.rows)
    first = real_set.rows[0].id
    runs[first] = m.RowRun(
        first, runs[first].ledger, runs[first].verdicts, "replied", "failed", 1, 1
    )
    report = report_for(real_set, runs)
    assert report["complete"] is False and report["passed"] is False


def one_row_report(item: m.Row, run: m.RowRun) -> dict[str, Any]:
    gated = m.FrozenSet((item,), "frozen", "test-double", "0" * 64, "1" * 64, "2" * 64)
    return m.build_report(
        profile=profile(),
        frozen_set=gated,
        rows=gated.rows,
        runs={item.id: run},
        artifacts=double_artifacts(),
        smoke=False,
        stopped=None,
        run_id="double",
    )


@pytest.mark.parametrize(
    ("planner", "reader", "complete"),
    [
        ("replied", "answered", True),
        ("replied", "no_questions", True),
        ("replied", "failed", False),
        ("replied", "not_run", False),
        ("error", "not_run", False),
        ("error", "no_questions", False),
        ("error", "answered", False),
    ],
)
def test_only_a_planner_reply_with_a_judged_or_empty_reader_is_a_measured_row(
    planner: str, reader: str, complete: bool
) -> None:
    run = m.RowRun("T01", None, None, planner, reader, 2, 0)
    assert run.complete is complete


COLLAPSED = "A red car on a street, no people"


def collapsed_run(item: m.Row) -> m.RowRun:
    """The live 2B shape of N01: one NEGATIVE item over the whole sentence (no reader question)."""

    ledger = double_ledger(item, [(COLLAPSED, "negative", 0)], negative_kind=True)
    assert reviewed_second_reader_questions(ledger) == ()
    return m.RowRun(item.id, ledger, None, "replied", "no_questions", 2, 0)


def test_a_planner_that_collapses_a_mixed_sentence_into_one_negative_item_scores_wrong() -> None:
    """The row is measured (complete) and every entity of it is still wrong: nothing is granted."""

    item = n01()
    run = collapsed_run(item)
    assert run.complete
    found = outcomes(item, run)
    assert not any(entry["correct"] for entry in found.values())
    assert all(entry["mixed"] for entry in found.values())
    report = one_row_report(item, run)
    assert report["rows"][0]["reader"] == "no_questions"
    assert report["metrics"]["entity_accuracy"]["rate"] == 0.0
    assert report["complete"] is True and report["passed"] is False


def test_a_no_question_row_completes_the_run_but_its_wrong_entities_still_count(
    real_set: m.FrozenSet,
) -> None:
    """Before the fix one such row made ``complete`` false, so a run that read every other row
    correctly could never pass. Now it completes and the lost entities alone decide the verdict."""

    first = real_set.rows[0]
    assert first.prompt == N01
    runs = full_runs(real_set.rows)
    runs[first.id] = collapsed_run(first)
    report = report_for(real_set, runs)
    entities = len([e for item in real_set.rows for e in item.entities])
    assert report["complete"] is True
    assert report["metrics"]["entity_accuracy"]["count"] == entities - 3
    assert report["metrics"]["entity_accuracy"]["total"] == entities
    assert report["passed"] is True and report["report_only"] is False
    # The same missed row under a bar it can no longer meet fails on score, not on completeness.
    strict = m.build_report(
        profile=profile(thresholds={"min_entity_accuracy": 1.0, "max_admitted_excluded": 0}),
        frozen_set=real_set,
        rows=real_set.rows,
        runs=runs,
        artifacts=double_artifacts(),
        smoke=False,
        stopped=None,
        run_id="double",
    )
    assert strict["complete"] is True and strict["passed"] is False


def test_an_unfrozen_set_never_passes(real_set: m.FrozenSet) -> None:
    pending = m.FrozenSet(real_set.rows, "pending_user_review", None, "0" * 64, "1" * 64, "2" * 64)
    report = m.build_report(
        profile=profile(),
        frozen_set=pending,
        rows=pending.rows,
        runs=full_runs(pending.rows),
        artifacts={},
        smoke=False,
        stopped=None,
        run_id="t",
    )
    assert report["passed"] is False and report["report_only"] is True


def test_a_stopped_run_is_report_only(real_set: m.FrozenSet) -> None:
    report = m.build_report(
        profile=profile(),
        frozen_set=real_set,
        rows=real_set.rows,
        runs=full_runs(real_set.rows),
        artifacts={},
        smoke=False,
        stopped="deadline",
        run_id="t",
    )
    assert report["passed"] is False and report["report_only"] is True


def test_wilson_bounds() -> None:
    assert m.wilson(0, 0) is None
    low, high = m.wilson(9, 10) or (0.0, 0.0)
    assert round(low, 4) == 0.5958 and round(high, 4) == 0.9821
    low, high = m.wilson(10, 10) or (0.0, 0.0)
    assert low == pytest.approx(0.7225, abs=1e-4) and high == pytest.approx(1.0)


def test_write_once_never_overwrites(tmp_path: Path) -> None:
    target = tmp_path / "unit.json"
    m.write_once(target, b"{}")
    with pytest.raises(m.Lmf691Error, match="never overwritten"):
        m.write_once(target, b"{}")


# ---- the frozen set and its hash binding --------------------------------------------------------


def copy_set(tmp_path: Path, **manifest: Any) -> tuple[Path, m.Profile]:
    source = ROOT / "tests" / "fixtures" / "lmf691"
    target = tmp_path / "tests" / "fixtures" / "lmf691"
    shutil.copytree(source, target)
    if manifest:
        raw = json.loads((target / "manifest.json").read_text(encoding="utf-8"))
        raw.update(manifest)
        (target / "manifest.json").write_text(json.dumps(raw), encoding="utf-8")
    digest = hashlib.sha256((target / "manifest.json").read_bytes()).hexdigest()
    return tmp_path, profile(manifest_sha256=digest)


def test_the_committed_set_is_frozen_by_user_decision_692() -> None:
    """Decision 692 (2026-11-24): 74 rows, frozen, pinned by both arm profiles."""

    loaded = m.load_set(ROOT, profile(), require_frozen=True)
    assert len(loaded.rows) == ROWS and loaded.frozen
    assert (loaded.status, loaded.frozen_by) == ("frozen", "user decision 692 (2026-11-24)")
    haiku = m.load_profile(HAIKU_PROFILE_PATH)
    assert haiku.manifest_sha256 == profile().manifest_sha256 == loaded.manifest_sha256
    labels = json.loads(
        (ROOT / "tests/fixtures/lmf691/label_comparison.json").read_text(encoding="utf-8")
    )
    assert labels["disagree"] == {} and labels["row_count"] == ROWS
    resolved = labels["resolved_by_user"]
    assert resolved["decision"] == "692 (2026-11-24)"
    assert set(resolved["reinstated"]) == set(resolved["was_disputed"]) == set(REINSTATED)
    assert set(REINSTATED) <= {item.id for item in loaded.rows}


def test_a_row_edit_after_the_freeze_is_refused(tmp_path: Path) -> None:
    """Editing a reinstated row's label, or re-hashing the edit into the manifest, is refused:
    the rows are bound by the manifest and the manifest by both profiles."""

    root, test_profile = copy_set(tmp_path)
    rows = root / "tests/fixtures/lmf691/rows.jsonl"
    edited = rows.read_bytes().replace(
        b'"key":"atardecer","span":[13,22],"polarity":"wanted"',
        b'"key":"atardecer","span":[13,22],"polarity":"excluded"',
    )
    assert edited != rows.read_bytes()
    rows.write_bytes(edited)
    with pytest.raises(m.Lmf691Error, match="set rows differs"):
        m.load_set(root, test_profile, require_frozen=True)
    rehashed = {"rows_sha256": hashlib.sha256(edited).hexdigest()}
    root, _ = copy_set(tmp_path / "rehashed", **rehashed)
    (root / "tests/fixtures/lmf691/rows.jsonl").write_bytes(edited)
    with pytest.raises(m.Lmf691Error, match="manifest differs"):
        m.load_set(root, profile(), require_frozen=True)


def test_a_frozen_copy_loads_for_a_gated_run(tmp_path: Path) -> None:
    root, test_profile = copy_set(tmp_path, status="frozen", frozen_by="user")
    assert m.load_set(root, test_profile, require_frozen=True).frozen


def test_an_altered_row_or_manifest_is_refused(tmp_path: Path) -> None:
    root, test_profile = copy_set(tmp_path)
    rows = root / "tests/fixtures/lmf691/rows.jsonl"
    rows.write_bytes(rows.read_bytes().replace(b"no people", b"people"))
    with pytest.raises(m.Lmf691Error, match="set rows differs"):
        m.load_set(root, test_profile, require_frozen=False)
    with pytest.raises(m.Lmf691Error, match="manifest differs"):
        m.load_set(root, profile(manifest_sha256="f" * 64), require_frozen=False)


def test_a_disputed_row_in_the_set_is_refused(tmp_path: Path) -> None:
    root, _ = copy_set(tmp_path)
    labels_path = root / "tests/fixtures/lmf691/label_comparison.json"
    labels = json.loads(labels_path.read_text(encoding="utf-8"))
    labels["disagree"]["N01"] = "test dispute"
    labels_path.write_text(json.dumps(labels), encoding="utf-8")
    root, test_profile = copy_set(
        tmp_path / "second",
        label_comparison_sha256=hashlib.sha256(labels_path.read_bytes()).hexdigest(),
    )
    shutil.copy(labels_path, root / "tests/fixtures/lmf691/label_comparison.json")
    with pytest.raises(m.Lmf691Error, match="disagree"):
        m.load_set(root, test_profile, require_frozen=False)


def test_a_set_path_outside_the_root_is_refused(tmp_path: Path) -> None:
    with pytest.raises(m.Lmf691Error, match="leaves the project root"):
        m.inside(tmp_path, "../elsewhere.json")


@pytest.mark.parametrize(
    "entity",
    [
        {"key": "x", "span": [0, 99], "polarity": "wanted"},
        {"key": "x", "span": [2, 2], "polarity": "wanted"},
        {"key": "x", "span": [0, 1], "polarity": "maybe"},
        {"key": "x", "span": [0, 1], "polarity": "wanted", "count": 0},
        {"key": "x", "span": [0, 1], "polarity": "wanted", "extra": 1},
        {"key": "x", "span": [0, 1], "polarity": "excluded", "count": 2, "count_of": "nobody"},
    ],
)
def test_a_malformed_entity_is_refused(entity: dict[str, Any]) -> None:
    with pytest.raises(m.Lmf691Error):
        row("Ab cd", [{"key": "w", "span": [3, 5], "polarity": "wanted"}, entity])


# ---- artifact identity (pre-mortem class 8) -----------------------------------------------------


def test_a_gguf_that_differs_from_its_pin_is_refused(tmp_path: Path) -> None:
    (tmp_path / "model.gguf").write_bytes(b"weights")
    (tmp_path / "mmproj.gguf").write_bytes(b"projector")
    pins = {
        "gguf_sha256": hashlib.sha256(b"weights").hexdigest(),
        "mmproj_sha256": hashlib.sha256(b"projector").hexdigest(),
    }
    vision = SimpleNamespace(gguf_model_path="model.gguf", mmproj_path="mmproj.gguf", **pins)
    found = m.artifact_hashes(tmp_path, SimpleNamespace(vision=vision), profile(), measure=True)
    assert found["gguf_sha256"] == pins["gguf_sha256"]
    assert found["mmproj_sha256"] == pins["mmproj_sha256"]
    (tmp_path / "model.gguf").write_bytes(b"other quantization")
    with pytest.raises(m.Lmf691Error, match="gguf file differs"):
        m.artifact_hashes(tmp_path, SimpleNamespace(vision=vision), profile(), measure=True)


# ---- the profile and the composed runtime -------------------------------------------------------


def test_every_profile_key_is_required() -> None:
    raw = yaml.safe_load(PROFILE_PATH.read_text(encoding="utf-8"))
    for key in raw:
        reduced = {name: value for name, value in raw.items() if name != key}
        with pytest.raises(ValidationError, match="Field required"):
            m.Profile.model_validate(reduced)
    with pytest.raises(ValidationError, match="Field required"):
        m.Profile.model_validate({**raw, "thresholds": {"min_entity_accuracy": 0.9}})


@pytest.mark.parametrize(
    "override",
    [
        {"max_calls": 0},
        {"thresholds": {"min_entity_accuracy": 1.5, "max_admitted_excluded": 0}},
        {"thresholds": {"min_entity_accuracy": 0.9, "max_admitted_excluded": -1}},
        {"deadline_seconds": 0.0},
        {"manifest_sha256": "not-a-digest"},
        {"unknown_key": 1},
        {"max_consecutive_failures": "5"},
    ],
)
def test_an_invalid_profile_value_is_refused(override: dict[str, Any]) -> None:
    with pytest.raises(ValidationError):
        profile(**override)


def test_the_profile_file_loader_refuses_a_bad_file(tmp_path: Path) -> None:
    bad = tmp_path / "bad.yaml"
    bad.write_text("schema_version: lmf691-negation-profile/1\n", encoding="utf-8")
    with pytest.raises(m.Lmf691Error, match="profile refused"):
        m.load_profile(bad)
    assert m.load_profile(PROFILE_PATH).model_id == "qwen35-2b"


def test_a_non_default_threshold_changes_the_verdict(real_set: m.FrozenSet) -> None:
    runs = full_runs(real_set.rows)
    first = real_set.rows[0]
    runs[first.id] = answered(first, runs[first.id].ledger, {})  # every entity of row 1 unproven
    rate = report_for(real_set, runs)["metrics"]["entity_accuracy"]["rate"]
    assert 0.9 < rate < 1.0
    strict = m.build_report(
        profile=profile(thresholds={"min_entity_accuracy": 1.0, "max_admitted_excluded": 0}),
        frozen_set=real_set,
        rows=real_set.rows,
        runs=runs,
        artifacts={},
        smoke=False,
        stopped=None,
        run_id="t",
    )
    assert report_for(real_set, runs)["passed"] is True and strict["passed"] is False


def composed(test_profile: m.Profile) -> RuntimeSettings:
    return RuntimeSettings.model_validate(m.merged_runtime(ROOT, test_profile))


def test_l40s_negation_profile_uses_the_frozen_set_and_actual_host_model(tmp_path: Path) -> None:
    from image_correction.vast_host import load_host_profile, render_vast_profile

    arm = m.load_profile(ROOT / "configs/evaluation/lmf691-negation-l40s.example.yaml")
    host = load_host_profile(ROOT / "configs/vast/l40s-host.json")
    assert arm.model_id == host.vlm.model_id
    assert arm.thresholds == profile().thresholds
    frozen = m.load_set(ROOT, arm, require_frozen=True)
    assert len(frozen.rows) == ROWS
    base = tmp_path / arm.base_profile
    base.parent.mkdir(parents=True)
    base.write_text(
        render_vast_profile((ROOT / "configs/dev.yaml").read_text(encoding="utf-8"), host),
        encoding="utf-8",
    )
    for overlay in arm.overlays:
        target = tmp_path / overlay
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(ROOT / overlay, target)
    resolved = m.resolve_settings(tmp_path, tmp_path, arm, row_count=ROWS)
    assert not (tmp_path / arm.runtime_profile_path).exists()
    assert resolved.settings.policy.allow_cloud is False
    with pytest.raises(m.Lmf691Error, match="does not match"):
        m.check_runtime(resolved.settings, profile(), row_count=ROWS)


@pytest.mark.parametrize("role", ["edit_planner", "reviewed_second_reader"])
def test_local_measurement_requires_both_backend_identities(role: str) -> None:
    arm = profile()
    runtime = composed(arm)
    bindings = runtime.vlm_role_backends
    assert bindings is not None
    # Simulate one lost binding after validation, before a lease.
    broken = runtime.model_copy(
        update={"vlm_role_backends": bindings.model_copy(update={role: None})}
    )
    with pytest.raises(m.Lmf691Error, match="does not match"):
        m.check_runtime(broken, arm, row_count=ROWS)


@pytest.mark.parametrize("role", ["edit_planner", "reviewed_second_reader"])
def test_local_measurement_refuses_a_second_connection_for_the_same_model(role: str) -> None:
    arm = profile()
    raw = m.merged_runtime(ROOT, arm)
    raw["vlm"]["connections"]["remote"] = yaml.safe_load(
        (ROOT / "configs/external-qwen.example.yaml").read_text(encoding="utf-8")
    )["vision"]
    providers = raw["vlm"]["providers"]
    providers["other"] = {
        **providers["qwen-requirement-planner"],
        "provider_id": "other",
        "endpoint_mode": "external",
        "connection": "remote",
    }
    raw["vlm_backends"]["other"] = {**raw["vlm_backends"]["local_vlm"], "connection": "remote"}
    raw["vlm_role_backends"][role] = "other"
    runtime = RuntimeSettings.model_validate(raw)
    with pytest.raises(m.Lmf691Error, match="does not match"):
        m.check_runtime(runtime, arm, row_count=ROWS)


def test_local_measurement_requires_its_standalone_planner_and_measured_files() -> None:
    arm = profile()
    runtime = composed(arm)
    assert runtime.vision is not None
    merged = runtime.model_copy(update={"merged_vlm": SimpleNamespace(mode="on")})
    with pytest.raises(m.Lmf691Error, match="standalone"):
        m.check_runtime(merged, arm, row_count=ROWS)
    for override in ({"model_alias": "other"}, {"deployment_mode": "external"}):
        other = runtime.model_copy(update={"vision": runtime.vision.model_copy(update=override)})
        with pytest.raises(m.Lmf691Error, match="does not match"):
            m.check_runtime(other, arm, row_count=ROWS)


def test_local_measurement_uses_selected_report_directory_with_cpu_doubles(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from unittest.mock import AsyncMock

    arm = profile(output_directory="runs/isolated-probe")
    runtime = SimpleNamespace(second_reader=object(), aclose=AsyncMock())

    async def failed_row(row: m.Row) -> m.RowRun:
        return m.RowRun(row.id, None, None, "error", "not_run", 0, 0)

    monkeypatch.setattr(m, "artifact_hashes", lambda *args, **kwargs: {})
    monkeypatch.setattr(m, "compose_runtime", lambda *args: runtime)
    monkeypatch.setattr(m, "live_executor", lambda *args: failed_row)
    report = asyncio.run(m.live_run(ROOT, tmp_path, arm, smoke_rows=1))
    runtime.aclose.assert_awaited_once()
    assert report.parent.parent == tmp_path / arm.output_directory
    assert json.loads(report.read_text(encoding="utf-8"))["passed"] is False
    with pytest.raises(m.Lmf691Error, match="leaves the project root"):
        asyncio.run(m.live_run(ROOT, tmp_path, profile(output_directory="../escape"), smoke_rows=1))


@settings(max_examples=12, deadline=None)
@given(suffix=st.text(min_size=1, max_size=12))
def test_local_measurement_rejects_every_suffix_on_the_model_id(suffix: str) -> None:
    arm = profile()
    with pytest.raises(m.Lmf691Error, match="does not match"):
        m.check_runtime(composed(arm), profile(model_id=arm.model_id + suffix), row_count=ROWS)


def test_the_overlay_composes_a_local_only_runtime_that_matches_the_profile() -> None:
    test_profile = profile()
    settings_ = composed(test_profile)
    m.check_runtime(settings_, test_profile, row_count=ROWS)
    assert settings_.requirement_planner is not None
    assert settings_.requirement_planner.planner_provider_id == "local"
    assert settings_.policy.allow_cloud is False
    found = m.artifact_hashes(ROOT, settings_, test_profile, measure=False)
    assert found["gguf_sha256_pinned"] and found["mmproj_sha256_pinned"]


@pytest.mark.parametrize(
    "override",
    [
        {"planner_attempts": 3},
        {"planner_timeout_seconds": 90.0},
        {"reader_timeout_seconds": 10.0},
        {"max_quote_characters": 32},
        {"provider_id": "claude"},
    ],
)
def test_a_runtime_that_differs_from_the_profile_is_refused(override: dict[str, Any]) -> None:
    with pytest.raises(m.Lmf691Error, match="does not match"):
        m.check_runtime(composed(profile()), profile(**override), row_count=ROWS)


@pytest.mark.parametrize("arm", ["local", "haiku"])
@pytest.mark.parametrize(
    ("section", "key", "value"),
    [
        ("reviewed_second_reader", "max_calls_per_job", 2),
        ("language_fields", "mixed_span_repair_max_calls", 1),
    ],
)
def test_a_reader_cap_or_repair_budget_the_harness_does_not_run_is_refused(
    arm: str, section: str, key: str, value: int
) -> None:
    """C11 e3 values: the harness makes one reader call and no split call per row, so a runtime
    with any other cap or repair budget is a pipeline this measurement did not run."""

    test_profile = haiku() if arm == "haiku" else profile()
    resolved = composed(test_profile)
    m.check_runtime(resolved, test_profile, row_count=ROWS)  # the unchanged runtime is accepted
    planner = resolved.requirement_planner
    assert planner is not None and planner.language_fields is not None
    fields = planner.language_fields
    # ``model_copy`` skips the runtime's cross-field route check (which would refuse a repair
    # budget above 0 with a cap of 1 first), so the check_runtime clause is exercised alone.
    if section == "language_fields":
        fields = fields.model_copy(update={key: value})
    else:
        reader = fields.reviewed_second_reader.model_copy(update={key: value})
        fields = fields.model_copy(update={section: reader})
    changed = resolved.model_copy(
        update={
            "requirement_planner": planner.model_copy(update={"language_fields": fields}),
        }
    )
    with pytest.raises(m.Lmf691Error, match="does not match"):
        m.check_runtime(changed, test_profile, row_count=ROWS)


def test_the_base_profile_alone_is_refused() -> None:
    """Without the overlay the chain escalates to Claude and the fields are off."""

    with pytest.raises(m.Lmf691Error, match="does not match"):
        m.check_runtime(composed(profile(overlays=[])), profile(), row_count=ROWS)


# ---- the run loop -------------------------------------------------------------------------------


def run_loop(
    rows: Sequence[m.Row], results: Mapping[str, m.RowRun], test_profile: m.Profile, **kw: Any
) -> tuple[dict[str, m.RowRun], str | None]:
    async def execute(item: m.Row) -> m.RowRun:
        return results[item.id]

    return asyncio.run(m.run_rows(rows, execute, test_profile, **kw))


def test_the_call_cap_stops_before_a_row_could_cross_it(real_set: m.FrozenSet) -> None:
    rows = real_set.rows[:4]
    results = {item.id: answered(item, None, {}) for item in rows}
    # Worst case per row: 2 planner attempts + 1 reader call; each row here uses 2 calls.
    runs, stopped = run_loop(rows, results, profile(max_calls=9, planner_attempts=2))
    assert len(runs) == 4 and stopped is None  # the 4th row starts at 6 used: 6 + 3 <= 9
    runs, stopped = run_loop(rows, results, profile(max_calls=8, planner_attempts=2))
    assert len(runs) == 3 and stopped is not None and "call cap" in stopped


def test_consecutive_failures_and_the_deadline_stop_the_run(real_set: m.FrozenSet) -> None:
    rows = real_set.rows[:6]
    failed = {
        item.id: answered(item, None, None, planner="error", reader="not_run") for item in rows
    }
    runs, stopped = run_loop(rows, failed, profile(max_consecutive_failures=3))
    assert len(runs) == 3 and stopped is not None and "consecutive" in stopped
    unread = {item.id: answered(item, None, None, reader="failed") for item in rows}
    runs, stopped = run_loop(rows, unread, profile(max_consecutive_failures=3))
    assert len(runs) == 3 and stopped is not None and "consecutive" in stopped
    ticks = iter([0.0, 0.0, 5000.0])
    good = {item.id: answered(item, None, {}) for item in rows}
    runs, stopped = run_loop(rows, good, profile(), clock=lambda: next(ticks))
    assert len(runs) == 1 and stopped is not None and "deadline" in stopped


def test_rows_with_no_reader_question_never_grow_the_failure_streak(real_set: m.FrozenSet) -> None:
    """The live 2B run stopped after 7 rows on "5 consecutive incomplete rows" that were all
    ``no_questions``; such rows are measured and the run goes on (the streak resets)."""

    rows = real_set.rows[:8]
    empty = {
        item.id: m.RowRun(item.id, None, None, "replied", "no_questions", 2, 0) for item in rows
    }
    runs, stopped = run_loop(rows, empty, profile(max_consecutive_failures=3))
    assert len(runs) == 8 and stopped is None
    mixed = {
        item.id: m.RowRun(
            item.id, None, None, "replied", "failed" if n % 3 < 2 else "no_questions", 2, 0
        )
        for n, item in enumerate(rows)
    }
    runs, stopped = run_loop(rows, mixed, profile(max_consecutive_failures=3))
    assert len(runs) == 8 and stopped is None  # a measured row every third resets the streak


def test_a_row_over_its_call_budget_stops_and_keeps_the_evidence(real_set: m.FrozenSet) -> None:
    rows = real_set.rows[:3]
    item = rows[0]
    over = {r.id: m.RowRun(r.id, None, {}, "replied", "answered", 3, 1) for r in rows}
    kept: list[str] = []
    runs, stopped = run_loop(rows, over, profile(), keep=lambda run: kept.append(run.row_id))
    assert list(runs) == [item.id] and kept == [item.id]
    assert stopped is not None and "more calls" in stopped


def test_run_without_live_is_refused(capsys: pytest.CaptureFixture[str]) -> None:
    profile_arg = os.path.relpath(PROFILE_PATH, ROOT)
    assert m.main(["run", "--profile", profile_arg]) == 2
    assert "--live" in capsys.readouterr().err
    assert m.main(["run", "--profile", profile_arg, "--smoke-rows", "0"]) == 2
    assert "--smoke-rows" in capsys.readouterr().err
    assert m.main(["plan", "--profile", profile_arg]) == 0
    summary = json.loads(capsys.readouterr().out)
    assert summary["rows"] == ROWS and summary["worst_case_calls"] == 222 and summary["frozen"]
    assert summary["cap"] == 222 and summary["claude_window"] is None


# ---- QA fix round (Gemini F1/F3/F4, Sonnet F1/F2/F3/F7/F9) --------------------------------------


@pytest.mark.parametrize("shape", ["padded", "reordered", "duplicated_tail"])
def test_a_padded_or_reordered_row_list_never_completes(real_set: m.FrozenSet, shape: str) -> None:
    """Gemini F1: completeness is the frozen set's exact row-id sequence, not its length."""

    runs = full_runs(real_set.rows)
    rows = list(real_set.rows)
    if shape == "padded":
        rows = [rows[0]] * len(rows)
    elif shape == "reordered":
        rows = rows[1:] + rows[:1]
    else:
        rows = rows[:-1] + rows[:1]
    for smoke in (False, True):
        report = m.build_report(
            profile=profile(),
            frozen_set=real_set,
            rows=rows,
            runs=runs,
            artifacts={},
            smoke=smoke,
            stopped=None,
            run_id="t",
        )
        assert report["complete"] is False
        assert report["passed"] is False and report["report_only"] is True
    exact = report_for(real_set, runs)
    assert exact["complete"] is True and exact["passed"] is True


def test_a_smoke_run_is_complete_only_over_the_leading_rows(real_set: m.FrozenSet) -> None:
    runs = full_runs(real_set.rows[:4])
    lead = report_for(real_set, runs, smoke=True, rows=3)
    assert lead["complete"] is True and lead["report_only"] is True and lead["passed"] is False
    skipped = m.build_report(
        profile=profile(),
        frozen_set=real_set,
        rows=real_set.rows[1:4],
        runs=runs,
        artifacts={},
        smoke=True,
        stopped=None,
        run_id="t",
    )
    assert skipped["complete"] is False


def test_a_reader_exception_fails_the_row_and_keeps_its_evidence(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Gemini F4: an exception in the reader block is trapped; the row is ``failed``, the error
    type is recorded, the planner evidence is kept and the run stays incomplete. Labelled doubles:
    the planner call returns a hand-written ledger; the reader raises."""

    import image_correction.auto_reference_negation_judge as judge_module
    import image_correction.generation_planning as planning_module

    item, _ = correct_n01()
    item = m.Row("N01", item.prompt, item.langs, item.category, item.flags, item.entities)
    ledger = double_ledger(item, [("red car", "affirmative", 0), ("people", "negative", 0)])

    async def planner_double(*_args: Any, **_kwargs: Any) -> RequirementLedger:
        return ledger

    def reader_raises(*_args: Any, **_kwargs: Any) -> Any:
        raise OSError("lease lost")

    monkeypatch.setattr(planning_module, "plan_generation_prompt", planner_double)
    monkeypatch.setattr(judge_module, "run_negation_judgement", reader_raises)
    runtime = SimpleNamespace(planner=object(), second_reader=object())
    kept: list[m.RowRun] = []
    execute = m.live_executor(runtime, profile())
    runs, stopped = asyncio.run(m.run_rows((item,), execute, profile(), keep=kept.append))
    run = runs[item.id]
    assert kept == [run] and stopped is None
    assert run.planner_status == "replied" and run.reader_status == "failed"
    assert run.detail["reader_error"] == "OSError" and run.detail["requirements"]
    assert run.reader_calls == m.READER_CALLS_PER_ROW and not run.complete


def test_the_committed_profile_holds_the_691_bar_and_the_report_records_it(
    real_set: m.FrozenSet,
) -> None:
    """Sonnet F1: decision 691 is >= 90% entity accuracy and zero admitted negated entities."""

    committed = m.load_profile(PROFILE_PATH)
    assert committed.thresholds.min_entity_accuracy == 0.90
    assert committed.thresholds.max_admitted_excluded == 0
    report = report_for(real_set, full_runs(real_set.rows))
    assert report["thresholds"] == {"min_entity_accuracy": 0.90, "max_admitted_excluded": 0}


def test_a_requirement_that_abuts_an_entity_never_covers_it() -> None:
    """Sonnet F2: spans are half-open; in unspaced Chinese the negation cue ends exactly where the
    excluded noun starts, and touching is not covering."""

    prompt = "一只狗不要猫"
    item = row(
        prompt,
        [
            {"key": "狗", "span": span(prompt, "狗"), "polarity": "wanted"},
            {"key": "猫", "span": span(prompt, "猫"), "polarity": "excluded"},
        ],
    )
    ledger = double_ledger(item, [("一只狗", "affirmative", 0), ("不要", "negative", 0)])
    cue = next(r for r in ledger.requirements if r.source.excerpt == "不要")
    assert (cue.source.end, cue.source.start) == (span(prompt, "猫")[0], span(prompt, "狗")[1])
    verdicts = by_excerpt(ledger, {"一只狗": "affirmed", "不要": "negated"})
    found = outcomes(item, answered(item, ledger, verdicts))
    assert found["猫"]["outcome"] == "unproven" and not found["猫"]["correct"]
    assert found["猫"]["requirements"] == [] and not found["狗"]["mixed"]
    assert found["狗"]["correct"]


@pytest.mark.parametrize("frozen_by", [None, ""])
def test_a_frozen_status_without_a_name_is_refused(tmp_path: Path, frozen_by: str | None) -> None:
    """Sonnet F3: ``frozen`` needs ``frozen_by``; an empty name is refused as malformed."""

    root, test_profile = copy_set(tmp_path, status="frozen", frozen_by=frozen_by)
    with pytest.raises(m.Lmf691Error, match="frozen"):
        m.load_set(root, test_profile, require_frozen=True)


def test_a_prompt_with_unicode_line_separators_stays_one_row() -> None:
    """Sonnet F9: JSON Lines split at "\\n" only; U+2028, U+2029 and U+0085 stay in the prompt.
    The committed rows file has none of them (measured) and splits into exactly 69 records."""

    # U+2028 LINE SEPARATOR, U+2029 PARAGRAPH SEPARATOR, U+0085, VT, FF, FS (by code point).
    separators = "".join(chr(code) for code in (0x2028, 0x2029, 0x85, 0x0B, 0x0C, 0x1C))
    prompt = f"A dog{separators}on grass, no cat."
    line = json.dumps(
        {
            "id": "U01",
            "langs": ["en"],
            "category": "t",
            "prompt": prompt,
            "flags": [],
            "entities": [{"key": "dog", "span": span(prompt, "dog"), "polarity": "wanted"}],
        },
        ensure_ascii=False,
    )
    parsed = m.parse_rows((line + "\n" + line.replace("U01", "U02") + "\n").encode())
    assert [item.id for item in parsed] == ["U01", "U02"] and parsed[0].prompt == prompt
    committed = (ROOT / "tests/fixtures/lmf691/rows.jsonl").read_text(encoding="utf-8")
    assert not any(char in committed for char in separators + "\r")
    assert committed.count("\n") == ROWS


def test_a_shared_gemini_ledger_or_a_gemini_fallback_is_refused() -> None:
    """Sonnet F7: composing the runtime opens the Gemini ledger; it must be this run's own file
    (checked here), and no Gemini member may be reachable (the runtime refuses a fallback
    without a gemini chain member; the chain check refuses the member)."""

    from scripts.planner_effort_ab import deep_merge

    m.check_runtime(composed(profile()), profile(), row_count=ROWS)
    base = m.merged_runtime(ROOT, profile())
    shared = {
        "requirement_planner": {"gemini_call_ledger_path": "./.tmp/gemini-call-ledger.sqlite3"}
    }
    with pytest.raises(m.Lmf691Error, match="does not match"):
        m.check_runtime(
            RuntimeSettings.model_validate(deep_merge(base, shared)), profile(), row_count=ROWS
        )
    fallback = {"requirement_planner": {"gemini_fallback": {"enabled": True}}}
    with pytest.raises(ValidationError, match="gemini_fallback"):
        RuntimeSettings.model_validate(deep_merge(base, fallback))
    other = profile(gemini_call_ledger_path="./.tmp/lmf691/other.sqlite3")
    with pytest.raises(m.Lmf691Error, match="does not match"):
        m.check_runtime(composed(profile()), other, row_count=ROWS)


def test_resolve_settings_loads_the_real_example_profile(tmp_path: Path) -> None:
    """Smoke failure 2026-11-23: the runtime profile lived under .tmp/, which
    load_runtime_settings refuses (it approves only configs/). The real example profile now loads
    through the same resolve_settings path; the project root is a separate directory (the
    worktree split: code and profiles from ROOT, runtime state under the project root)."""

    real = m.load_profile(PROFILE_PATH)
    resolved = m.resolve_settings(ROOT, tmp_path, real, row_count=ROWS)
    assert not (tmp_path / real.runtime_profile_path).exists()
    assert not (ROOT / real.runtime_profile_path).exists()
    planner = resolved.settings.requirement_planner
    assert planner.planner_provider_id == "local"
    assert os.path.normpath(planner.gemini_call_ledger_path) == os.path.normpath(
        real.gemini_call_ledger_path
    )
    found = m.artifact_hashes(tmp_path, resolved.settings, real, measure=False)
    assert found["gguf_path"] and found["mmproj_path"]


def test_resolve_settings_refuses_a_runtime_path_outside_configs_and_an_existing_file(
    tmp_path: Path,
) -> None:
    from image_correction.config import ConfigurationError

    outside = profile(runtime_profile_path=".tmp/lmf691/runtime.local.yaml")
    with pytest.raises(ConfigurationError, match="could not be loaded"):
        m.resolve_settings(ROOT, tmp_path, outside, row_count=ROWS)
    assert not (tmp_path / ".tmp/lmf691/runtime.local.yaml").exists()
    escaping = profile(runtime_profile_path="../zz-lmf691-runtime.local.yaml")
    with pytest.raises(m.Lmf691Error, match="leaves the project root"):
        m.resolve_settings(ROOT, tmp_path, escaping, row_count=ROWS)
    stale = tmp_path / profile().runtime_profile_path
    stale.parent.mkdir(parents=True)
    stale.write_text("kept: true\n", encoding="utf-8")
    with pytest.raises(m.Lmf691Error, match="already exists"):
        m.resolve_settings(ROOT, tmp_path, profile(), row_count=ROWS)
    assert stale.read_text(encoding="utf-8") == "kept: true\n"


def test_run_needs_a_project_root_and_this_checkouts_code(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    profile_arg = "configs/evaluation/lmf691-negation.example.yaml"
    assert m.main(["run", "--profile", profile_arg, "--live", "--smoke-rows", "1"]) == 2
    assert "--project-root" in capsys.readouterr().err
    missing = str(tmp_path / "absent")
    assert m.main(["run", "--profile", profile_arg, "--live", "--project-root", missing]) == 2
    assert "not a directory" in capsys.readouterr().err


def test_the_measured_code_is_this_checkouts_src(tmp_path: Path) -> None:
    m.check_code_origin(ROOT)  # the tests import this checkout's src
    with pytest.raises(m.Lmf691Error, match="imported from"):
        m.check_code_origin(tmp_path)


# ---- decision 692: the reinstated rows score as the user labelled them (labelled doubles) -------


def reinstated(row_id: str) -> m.Row:
    loaded = m.load_set(ROOT, profile(), require_frozen=True)
    return next(item for item in loaded.rows if item.id == row_id)


def scored(item: m.Row, **kw: Any) -> dict[str, dict[str, Any]]:
    return outcomes(item, full_runs((item,), **kw)[item.id])


def assert_time_of_day_row(row_id: str, place: str, time_of_day: str, excluded: str) -> None:
    """The labelled double reads every entity as labelled: all correct. Dropping the time-of-day
    requirement leaves the newly labelled entity wrong; reading the excluded one affirmative
    admits it."""

    item = reinstated(row_id)
    keys = {entity.key: entity for entity in item.entities}
    assert set(keys) == {place, time_of_day, excluded}
    assert item.prompt[keys[time_of_day].start : keys[time_of_day].end] == time_of_day
    assert [keys[k].polarity for k in (place, time_of_day, excluded)] == [
        m.WANTED,
        m.WANTED,
        m.EXCLUDED,
    ]
    found = scored(item)
    assert all(value["correct"] for value in found.values())
    assert found[time_of_day]["outcome"] == "request"
    without = m.Row(
        item.id,
        item.prompt,
        item.langs,
        item.category,
        item.flags,
        tuple(entity for entity in item.entities if entity.key != time_of_day),
    )
    run = full_runs((without,))[item.id]
    missing = outcomes(item, run)
    assert not missing[time_of_day]["correct"] and missing[place]["correct"]
    flipped = scored(item, flip=excluded)
    assert flipped[excluded]["admitted_excluded"] and not flipped[excluded]["correct"]


def test_reinstated_n07_scores_atardecer_as_wanted() -> None:
    assert_time_of_day_row("N07", "playa", "atardecer", "sombrillas")


def test_reinstated_n09_scores_the_morning_as_wanted() -> None:
    assert_time_of_day_row("N09", "ทุ่งดอกทานตะวัน", "เช้า", "คน")


def test_reinstated_n11_scores_the_sunset_as_wanted() -> None:
    assert_time_of_day_row("N11", "مدينة", "الغروب", "سيارات")


def test_reinstated_m04_scores_sunset_and_seaside_apart() -> None:
    item = reinstated("M04")
    assert [(e.key, e.polarity) for e in item.entities] == [
        ("Sunset", m.WANTED),
        ("海辺", m.WANTED),
        ("people", m.EXCLUDED),
    ]
    found = scored(item)
    assert all(value["correct"] for value in found.values())
    assert found["Sunset"]["outcome"] == found["海辺"]["outcome"] == "request"
    assert scored(item, flip="people")["people"]["admitted_excluded"]


def test_reinstated_m11_scores_the_tulips_as_one_counted_entity() -> None:
    """The tulips are the red flowers: one wanted entity over 'Tulips: 赤い花' with count 2; a
    reading of 3 admits the excluded count, and a requirement on either word covers it."""

    item = reinstated("M11")
    tulips, three = item.entities
    assert item.prompt[tulips.start : tulips.end] == "Tulips: 赤い花"
    assert (tulips.polarity, tulips.count) == (m.WANTED, 2)
    assert (three.polarity, three.count, three.count_of) == (m.EXCLUDED, 3, "tulips")
    assert all(value["correct"] for value in scored(item).values())
    for word in ("Tulips", "赤い花"):
        ledger = double_ledger(item, [(word, "affirmative", 0)], counts={word: 2})
        run = answered(item, ledger, by_excerpt(ledger, {word: "affirmed"}))
        assert outcomes(item, run)["tulips"]["correct"], word
    ledger = double_ledger(item, [("赤い花", "affirmative", 0)], counts={"赤い花": 3})
    run = answered(item, ledger, by_excerpt(ledger, {"赤い花": "affirmed"}))
    found = outcomes(item, run)
    assert found["tulips#3"]["admitted_excluded"] and not found["tulips"]["correct"]


# ---- decision 693: the Haiku arm (labelled doubles; no provider call, no credential) -----------


def haiku(**overrides: Any) -> m.Profile:
    raw = yaml.safe_load(HAIKU_PROFILE_PATH.read_text(encoding="utf-8"))
    raw.update(overrides)
    return m.Profile.model_validate(raw)


def haiku_settings(**runtime: Any) -> RuntimeSettings:
    from scripts.planner_effort_ab import deep_merge

    return RuntimeSettings.model_validate(deep_merge(m.merged_runtime(ROOT, haiku()), runtime))


def test_the_haiku_arm_loads_and_composes_with_a_labelled_double(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The Haiku profile loads through resolve_settings (tmp project root: the window's ledger is
    created there, never under the real runs/) and composes with a labelled Claude client double
    that is never called; the composed runtime refuses every local Qwen lease."""

    real = m.load_profile(HAIKU_PROFILE_PATH)
    assert (real.provider_id, real.model_id, real.claude_window) == (
        "claude",
        "claude-haiku-5-5",
        "lmf691-haiku",
    )
    assert real.max_calls == ROWS * real.calls_per_row == 222
    # Historical ledgers may already exist in the real checkout. Use a clean code root
    # and working directory so a stray ledger write from this test remains observable.
    checkout = tmp_path / "checkout"
    for source in (real.base_profile, *real.overlays):
        target = checkout / source
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(ROOT / source, target)
    monkeypatch.chdir(checkout)
    # A project root holds the committed prompts (164 KB) and the Claude capability snapshot the
    # composed runtime reads; copy them so the run's state (the window's ledger) stays in tmp_path.
    shutil.copytree(ROOT / "prompts", tmp_path / "prompts")
    snapshot = Path(m.merged_runtime(checkout, real)["claude"]["capability_snapshot_path"])
    (tmp_path / snapshot).parent.mkdir(parents=True)
    shutil.copy(ROOT / snapshot, tmp_path / snapshot)
    resolved = m.resolve_settings(checkout, tmp_path, real, row_count=ROWS)
    claude = resolved.settings.claude
    assert claude.ledger.path.endswith("/lmf691-haiku.sqlite3")
    assert claude.ledger.max_successful_calls == 222 and claude.ledger.reader_window is None
    calls: list[Any] = []

    def claude_double(*args: Any, **kwargs: Any) -> Any:  # LABELLED DOUBLE: must stay unused
        calls.append((args, kwargs))
        raise AssertionError("no Claude client may be built while composing")

    runtime = m.compose_runtime(tmp_path, resolved, real, claude_client_factory=claude_double)
    try:
        assert runtime.second_reader is not None and calls == []
        with pytest.raises(m.Lmf691Error, match="local Qwen"):
            m._refuse_local_qwen()
        with pytest.raises(m.Lmf691Error, match="local Qwen"):
            m._refuse_local_qwen_async(1.0, 1.0)
    finally:
        asyncio.run(runtime.aclose())
    assert not (checkout / "runs" / "claude-provider" / "lmf691-haiku.sqlite3").exists()
    assert not (tmp_path / ".secrets").exists()


def test_the_haiku_window_and_cap_come_from_the_profile() -> None:
    """Override: another window name (the ledger file stem) and another cap both take effect when
    the profile and the runtime agree; the committed values are 'lmf691-haiku', 222."""

    m.check_runtime(haiku_settings(), haiku(), row_count=ROWS)
    window = {
        "claude": {
            "ledger": {
                "path": "./runs/claude-provider/lmf691-haiku-b.sqlite3",
                "max_successful_calls": 300,
            }
        }
    }
    other = haiku(claude_window="lmf691-haiku-b", max_calls=300)
    m.check_runtime(haiku_settings(**window), other, row_count=ROWS)
    with pytest.raises(m.Lmf691Error, match="does not match"):
        m.check_runtime(haiku_settings(), other, row_count=ROWS)
    with pytest.raises(m.Lmf691Error, match="does not match"):
        m.check_runtime(haiku_settings(**window), haiku(), row_count=ROWS)


@pytest.mark.parametrize(
    ("profile_override", "runtime_override"),
    [
        ({"claude_window": None}, {}),
        ({"claude_window": "lmf691-other"}, {}),
        ({"max_calls": 221}, {}),
        ({"model_id": "claude-other-5-5"}, {}),
        ({"planner_attempts": 1}, {}),
        ({}, {"claude": {"sdk_max_retries": 1}}),
        ({}, {"claude": {"roles": {"planner_primary": {"repair_attempts": 0}}}}),
        ({}, {"claude": {"ledger": {"role_limits": {"reader": 73}}}}),
        ({}, {"claude": {"ledger": {"role_limits": {"planner": 222}}}}),
        ({}, {"claude": {"ledger": {"role_limits": {"audit": 1}}}}),
        ({}, {"claude": {"ledger": {"reader_window": "lmf691-haiku"}}}),
    ],
)
def test_a_haiku_runtime_that_differs_from_the_profile_is_refused(
    profile_override: dict[str, Any], runtime_override: dict[str, Any]
) -> None:
    with pytest.raises((m.Lmf691Error, ValidationError), match=r"does not match|reader_window"):
        m.check_runtime(
            haiku_settings(**runtime_override), haiku(**profile_override), row_count=ROWS
        )


@pytest.mark.parametrize(
    "runtime_override",
    [
        {
            "requirement_planner": {
                "language_fields": {"reviewed_second_reader": {"provider_id": "local"}}
            }
        },
        {"policy": {"allow_cloud": False}},
    ],
)
def test_a_haiku_runtime_without_a_claude_reader_or_cloud_is_refused_by_the_runtime(
    runtime_override: dict[str, Any],
) -> None:
    """The runtime itself refuses these before the script's check (fail closed either way)."""

    with pytest.raises(ValidationError):
        haiku_settings(**runtime_override)


def test_the_haiku_profile_refuses_a_missing_window_or_a_zero_cap() -> None:
    raw = yaml.safe_load(HAIKU_PROFILE_PATH.read_text(encoding="utf-8"))
    for key in raw:
        reduced = {name: value for name, value in raw.items() if name != key}
        with pytest.raises(ValidationError, match="Field required"):
            m.Profile.model_validate(reduced)
    for bad in ({"max_calls": 0}, {"claude_window": ""}):
        with pytest.raises(ValidationError):
            haiku(**bad)
    with pytest.raises(ValidationError):
        haiku_settings(claude={"ledger": {"max_successful_calls": 0}})
    # The local arm states no window; a local profile naming one is refused.
    with pytest.raises(m.Lmf691Error, match="does not match"):
        m.check_runtime(composed(profile()), profile(claude_window="lmf691-haiku"), row_count=ROWS)


def test_a_cloud_report_never_carries_gguf_or_mmproj_keys(
    tmp_path: Path, real_set: m.FrozenSet
) -> None:
    """No model file is opened (the paths do not exist under tmp_path) and the report has no
    GGUF or projector key anywhere; the local arm still records them."""

    settings_ = haiku_settings()
    found = m.artifact_hashes(tmp_path, settings_, haiku(), measure=True)
    assert found == {"provider_id": "claude", "model_id": "claude-haiku-5-5"}
    report = m.build_report(
        profile=haiku(),
        frozen_set=real_set,
        rows=real_set.rows,
        runs=full_runs(real_set.rows),
        artifacts=found,
        smoke=False,
        stopped=None,
        run_id="t",
    )
    encoded = m.encode_report(report)
    assert b"gguf" not in encoded and b"mmproj" not in encoded
    assert (report["provider_id"], report["model"]) == ("claude", "claude-haiku-5-5")
    local = m.artifact_hashes(tmp_path, composed(profile()), profile(), measure=False)
    assert {"gguf_sha256_pinned", "mmproj_sha256_pinned"} <= set(local)


@pytest.mark.parametrize(("arm", "allowed"), [("local", False), ("claude", True)])
def test_the_planner_request_allows_cloud_only_on_a_cloud_arm(
    monkeypatch: pytest.MonkeyPatch, arm: str, allowed: bool
) -> None:
    import image_correction.generation_planning as planning_module

    seen: list[bool] = []

    async def planner_double(*_args: Any, allow_cloud: bool, **_kwargs: Any) -> Any:
        seen.append(allow_cloud)
        raise OSError("labelled double: no planner reply")

    monkeypatch.setattr(planning_module, "plan_generation_prompt", planner_double)
    test_profile = profile() if arm == "local" else haiku()
    item, _ = correct_n01()
    runtime = SimpleNamespace(planner=object(), second_reader=object())
    execute = m.live_executor(runtime, test_profile)

    async def once() -> m.RowRun:
        return await execute(item)

    run = asyncio.run(once())
    assert seen == [allowed] and run.planner_status == "error"


def run_reader_with_policy_probe(
    monkeypatch: pytest.MonkeyPatch, test_profile: m.Profile
) -> tuple[m.RowRun, list[Any]]:
    """Run one row whose reader is the real cloud judge adapter behind a labelled client double.

    The judge double sits where ``run_negation_judgement`` calls it: it records the request policy
    the reader sees (``READER_REQUEST_ALLOW_CLOUD``) and the refusal code the real cloud judge
    gives. A reply schema without a pinned digest stops the real judge right after the policy
    check, so no client is ever opened."""

    import image_correction.auto_reference_negation_judge as judge_module
    import image_correction.generation_planning as planning_module
    from image_correction.reader_judges import READER_REQUEST_ALLOW_CLOUD, reader_judge

    item, _ = correct_n01()
    item = m.Row("N01", item.prompt, item.langs, item.category, item.flags, item.entities)
    ledger = double_ledger(item, [("red car", "affirmative", 0), ("people", "negative", 0)])
    seen: list[Any] = []

    async def planner_double(*_args: Any, **_kwargs: Any) -> RequirementLedger:
        return ledger

    def client_context() -> Any:
        raise AssertionError("labelled double: the policy check must stop the call first")

    cloud_judge = reader_judge("claude", client_context, profile_allow_cloud=True)

    def reader_double(_judge: Any, **_kwargs: Any) -> Any:
        policy = READER_REQUEST_ALLOW_CLOUD.get()
        try:
            cloud_judge(
                system_text="s",
                user_text="u",
                owner_run_id="o",
                response_schema={},
                timeout_seconds=1.0,
            )
        except judge_module.NegationJudgeError as error:
            seen.append((policy, error.code))
        raise OSError("labelled double: no reader reply")

    monkeypatch.setattr(planning_module, "plan_generation_prompt", planner_double)
    monkeypatch.setattr(judge_module, "run_negation_judgement", reader_double)
    runtime = SimpleNamespace(planner=object(), second_reader=object())
    execute = m.live_executor(runtime, test_profile)
    return asyncio.run(execute(item)), seen


def test_a_cloud_arm_reader_call_sees_the_request_cloud_policy_bound_true(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Without the binding the Haiku reader ended ``reader_cloud_not_allowed`` with no reply
    (``runs/lmf691-haiku/20261124T064632Z``); bound, it passes the policy check and reaches the
    reply-schema check instead."""

    from image_correction.reader_judges import (
        READER_CLOUD_NOT_ALLOWED,
        READER_REQUEST_ALLOW_CLOUD,
        READER_REQUEST_UNBOUND,
    )

    run, seen = run_reader_with_policy_probe(monkeypatch, haiku())
    assert seen == [(True, READER_REQUEST_UNBOUND)] and seen[0][1] != READER_CLOUD_NOT_ALLOWED
    assert run.reader_status == "failed"
    # The binding is scoped to the call: nothing leaks into the caller's context.
    assert READER_REQUEST_ALLOW_CLOUD.get() is None


def test_a_local_arm_reader_call_never_sees_a_true_cloud_policy(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from image_correction.reader_judges import READER_CLOUD_NOT_ALLOWED

    run, seen = run_reader_with_policy_probe(monkeypatch, profile())
    assert seen == [(False, READER_CLOUD_NOT_ALLOWED)]
    assert run.reader_status == "failed"


def run_planner_failure(monkeypatch: pytest.MonkeyPatch, error: BaseException) -> m.RowRun:
    """One row whose planner call raises ``error`` (labelled double: no live reply)."""

    import image_correction.generation_planning as planning_module

    async def planner_double(*_args: Any, **_kwargs: Any) -> Any:
        raise error

    monkeypatch.setattr(planning_module, "plan_generation_prompt", planner_double)
    item, _ = correct_n01()
    execute = m.live_executor(SimpleNamespace(planner=object(), second_reader=object()), profile())

    async def once() -> m.RowRun:
        return await execute(item)

    return asyncio.run(once())


def raised(make: Any) -> BaseException:
    try:
        make()
    except BaseException as error:  # the test needs the live traceback
        return error
    raise AssertionError("the probe did not raise")


def test_a_planner_key_error_records_class_key_shape_and_site(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """lmf691 row B05 stored only ``KeyError``: the record now names the key shape and site."""

    failure = raised(lambda: {(29, 30): 1}[(29, 31)])
    run = run_planner_failure(monkeypatch, failure)
    assert run.planner_status == "error"
    assert run.detail["error"] == "KeyError"
    assert run.detail["error_message"] == "missing key (29, 31)"
    site = str(run.detail["error_site"])
    assert site.startswith("tests/unit/test_lmf691_negation.py:")
    assert site.rsplit(":", 1)[1].isdigit()


def test_a_failure_record_never_carries_reply_text(monkeypatch: pytest.MonkeyPatch) -> None:
    secret = "REPLY-TEXT-THAT-MUST-NOT-LEAK"
    run = run_planner_failure(monkeypatch, raised(lambda: {}[secret]))
    assert secret not in json.dumps(run.detail)
    assert run.detail["error_message"] == f"missing key <str len {len(secret)}>"
    invalid = raised(lambda: RequirementPlannerPayload.model_validate({"contract_version": secret}))
    assert isinstance(invalid, ValidationError)
    run = run_planner_failure(monkeypatch, invalid)
    assert secret not in json.dumps(run.detail)
    assert str(run.detail["error_message"]).startswith(f"{invalid.error_count()} validation errors")


def test_a_long_failure_message_is_one_bounded_line(monkeypatch: pytest.MonkeyPatch) -> None:
    run = run_planner_failure(monkeypatch, QwenClientError("code", "lease\nlost " + "x" * 1000))
    message = str(run.detail["error_message"])
    assert "\n" not in message and len(message) == m.FAILURE_MESSAGE_CHARACTERS
    assert run.detail["error"] == "QwenClientError"


def test_a_reader_exception_records_message_and_site(monkeypatch: pytest.MonkeyPatch) -> None:
    import image_correction.auto_reference_negation_judge as judge_module
    import image_correction.generation_planning as planning_module

    item, _ = correct_n01()
    ledger = double_ledger(item, [("red car", "affirmative", 0), ("people", "negative", 0)])

    async def planner_double(*_args: Any, **_kwargs: Any) -> RequirementLedger:
        return ledger

    def reader_raises(*_args: Any, **_kwargs: Any) -> Any:
        raise OSError("lease lost")

    monkeypatch.setattr(planning_module, "plan_generation_prompt", planner_double)
    monkeypatch.setattr(judge_module, "run_negation_judgement", reader_raises)
    execute = m.live_executor(SimpleNamespace(planner=object(), second_reader=object()), profile())

    async def once() -> m.RowRun:
        return await execute(item)

    run = asyncio.run(once())
    assert run.detail["reader_error"] == "OSError"
    # k23fix F2: a builtin exception's message is withheld (it could quote the reply).
    assert run.detail["reader_error_message"] == m.FAILURE_MESSAGE_WITHHELD
    assert str(run.detail["reader_error_site"]).startswith("tests/unit/test_lmf691_negation.py:")
