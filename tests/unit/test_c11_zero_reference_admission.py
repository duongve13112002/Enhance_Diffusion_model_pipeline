"""C11 zero-reference fix (R-261, S25; decisions 538, 576, 589): per-requirement admission.

Fail-closed invariant (allowlist): an ENTITY keyword is requested only when (1) the ledger binds
to the prompt and carries the checked record, (2) the ENTITY's own exact-span items are all
``ok`` and affirmative, (3) no requirement it depends on, and none that depends on it, is
unproven, (4) it is not negated, removed or proven zero, (5) a listed identity produced the reply
and (6) the second reader affirms it. Anything else is excluded with its closed reason; an
unproven requirement withholds only itself and its neighbourhood, never another requirement. A
profile whose automatic references can never satisfy (5) and (6) is refused at load (e1), and a
diagnostic ``admission`` cause never becomes an allowed zero-reference reason (e4).

Pre-mortem classes (``.tmp/c11zero/c11pm-gemini-review.md``) as tests: Unicode NFC/NFD, negation
before/after and several negations, quantity via an unproven dependent, binding of the C11
whole-span shape to the second reader, per-requirement isolation (rows 2 and 7), concurrency,
CRLF, failure paths and the S25 reader. Planner replies and readers are labelled doubles
(``tests/support/generation_polarity.py``), never live evidence.
"""

from __future__ import annotations

import copy
import unicodedata
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from types import SimpleNamespace
from typing import Any, Literal, cast

import pytest
import yaml
from hypothesis import given
from hypothesis import strategies as st
from pydantic import ValidationError

from image_correction.auto_reference_keywords import KeywordExtraction, extract_reference_keywords
from image_correction.config import LanguageFieldAuthorityIdentity, RuntimeSettings
from image_correction.generation_keywords import (
    admitted,
    extract_generation_keywords,
    original_denied_texts,
    polarity_decisions,
)
from image_correction.generation_retrieval import build_generation_keyword_set, keyword_gate
from image_correction.polarity_authority import requirement_polarity_scope, unproven_neighbourhood
from image_correction.prompts import PromptEnvelope
from image_correction.requirement_ledger import RequirementLedger
from scripts.r3_e2e import list_zero_reference_jobs as zero_tool
from tests.support.generation_polarity import configured_local_planner
from tests.unit.test_generation_polarity_per_item import _ledger
from tests.unit.test_generation_retrieval import PLANNER, retrieval_settings

ROOT = Path(__file__).resolve().parents[2]
C11 = "Cô gái mặc áo dài đỏ, không đội nón lá"
AO_DAI = "Cô gái mặc áo dài đỏ"
NON_LA = "không đội nón lá"


def _extract(envelope: PromptEnvelope, ledger: RequirementLedger) -> KeywordExtraction:
    return extract_generation_keywords(
        ledger,
        original=envelope,
        planner_settings=PLANNER,
        gate=keyword_gate(retrieval_settings()),
        max_keywords=8,
    )


def _outcome(ledger: RequirementLedger, extraction: KeywordExtraction) -> dict[str, str]:
    """Requirement text -> candidate status or exclusion reason."""

    by_id = {item.id: item.text for item in ledger.requirements}
    found: dict[str, str] = {
        by_id[item.requirement_id]: item.status for item in extraction.candidates
    }
    found.update({by_id[item.requirement_id]: item.reason for item in extraction.excluded})
    return found


def _mark(ledger: RequirementLedger, index: int, **update: Any) -> RequirementLedger:
    """The ledger with record item ``index`` changed (a hand-edited planner record double)."""

    record = ledger.language_fields
    assert record is not None
    items = list(record.items)
    items[index] = items[index].model_copy(update=update)
    return ledger.model_copy(
        update={"language_fields": record.model_copy(update={"items": tuple(items)})}
    )


@pytest.mark.parametrize("form", ["NFC", "NFD"])
def test_c11_two_requirement_ledger_requests_ao_dai_and_negates_non_la(
    form: Literal["NFC", "NFD"],
) -> None:
    text = unicodedata.normalize(form, C11)
    wanted, denied = (unicodedata.normalize(form, item) for item in (AO_DAI, NON_LA))
    envelope, ledger = _ledger(
        text,
        [("entity", wanted, None), ("entity", denied, "negative")],
        negation_quotes={1: denied},
    )
    extraction = _extract(envelope, ledger)
    assert extraction.failure is None
    assert _outcome(ledger, extraction) == {wanted: "request", denied: "negated"}
    keyword_set = build_generation_keyword_set(
        ledger, original=envelope, planner_settings=PLANNER, settings=retrieval_settings()
    )
    assert [item.ledger_requirement_id for item in keyword_set.requested] == [
        ledger.requirements[0].id
    ]
    assert [(item.reason, item.source) for item in keyword_set.excluded] == [
        ("negated", "original")
    ]


def test_c11_whole_span_requirement_is_admitted_only_by_an_affirming_reader() -> None:
    # The recorded C11 shape: one requirement over the whole prompt. The planner's polarity alone
    # never admits it; a reader that reads the denial inside it withholds it (e3 not built).
    envelope, ledger = _ledger(C11, [("entity", C11, None)])
    decision = polarity_decisions(ledger, envelope, PLANNER)[ledger.requirements[0].id]
    assert not admitted(decision, "negated")
    assert not admitted(decision, "unknown")
    assert not admitted(decision, None)
    assert admitted(decision, "affirmed")


SIBLINGS = [
    ("en_after", "A red ao dai, no conical hat, a lamp", "A red ao dai", ["no conical hat"]),
    ("en_before", "no conical hat, a red ao dai, a lamp", "a red ao dai", ["no conical hat"]),
    ("vi_before", "không đội nón lá, cô gái mặc áo dài, cái đèn", "cô gái mặc áo dài", [NON_LA]),
    (
        "two_negations",
        "A red ao dai, no hat, no umbrella, a lamp",
        "A red ao dai",
        ["no hat", "no umbrella"],
    ),
    ("crlf", "A red ao dai,\r\nno hat,\r\na lamp", "A red ao dai", ["no hat"]),
    ("ja", "赤いアオザイ、ノンラーなし、ランプ", "赤いアオザイ", ["ノンラーなし"]),
    ("mixed_script", "A red ao dai, 没有 hat, a lamp", "A red ao dai", ["没有 hat"]),
]


@pytest.mark.parametrize(
    ("case", "text", "wanted", "denied"), SIBLINGS, ids=[s[0] for s in SIBLINGS]
)
def test_an_unproven_bystander_never_withholds_another_language_or_position(
    case: str, text: str, wanted: str, denied: list[str]
) -> None:
    bystander = text.rsplit(",", 1)[-1].strip() if "," in text else text.rsplit("、", 1)[-1]
    entries: list[tuple[str, str, str | None]] = [("entity", wanted, None)]
    entries += [("entity", item, "negative") for item in denied]
    entries.append(("entity", bystander, None))
    envelope, ledger = _ledger(
        text, entries, negation_quotes={index + 1: item for index, item in enumerate(denied)}
    )
    # The bystander's own item becomes unproven (the model said it could not tell).
    unproven = _mark(ledger, len(entries) - 1, status="unknown", polarity=None)
    extraction = _extract(envelope, unproven)
    outcome = _outcome(unproven, extraction)
    assert extraction.failure is None, case
    assert outcome[bystander] == "negation_scope_unproven", case
    assert all(outcome[item] == "negated" for item in denied), (case, outcome)
    assert outcome[wanted] in {"request", "query_unsupported"}, (case, outcome)
    if case.startswith(("en", "vi", "two", "crlf")):
        assert outcome[wanted] == "request", (case, outcome)
    assert dict(extraction.admission) == {"requirement_unproven": 1}, case
    # ATK-RET-NEG-01 stays closed: the whole-prompt proof still fails, so no caller extra.
    assert original_denied_texts(unproven, original=envelope, planner_settings=PLANNER) is None


def test_row_2_regression_one_mixed_item_excludes_only_its_own_requirement() -> None:
    envelope, ledger = _ledger(
        "A cat, a lamp", [("entity", "A cat", None), ("entity", "a lamp", "mixed")]
    )
    extraction = _extract(envelope, ledger)
    assert extraction.failure is None
    assert _outcome(ledger, extraction) == {
        "A cat": "request",
        "a lamp": "negation_scope_unproven",
    }


def test_a_failed_check_item_beside_an_ok_affirmative_one_leaves_the_requirement_unproven() -> None:
    # Fix round 1 P3 (Sonnet mutant M2 survived): one ``ok`` affirmative item plus an overlapping
    # item whose check failed must stay unproven, never proven by the ``ok`` one alone.
    envelope, ledger = _ledger(
        "A cat, a lamp", [("entity", "A cat", None), ("entity", "a lamp", None)]
    )
    record = ledger.language_fields
    assert record is not None
    failed = record.items[0].model_copy(update={"status": "unknown", "polarity": None})
    doubled = ledger.model_copy(
        update={"language_fields": record.model_copy(update={"items": (*record.items, failed)})}
    )
    scope = requirement_polarity_scope(doubled, envelope)
    assert scope is not None
    _, unproven = scope
    assert ledger.requirements[0].id in unproven
    assert ledger.requirements[1].id not in unproven


def test_the_zero_reference_list_counts_the_unrepaired_mixed_span_cause() -> None:
    # Fix round 1 P3: the C11 e3 cause is a closed admission code, never folded to ``unknown``.
    assert "mixed_span_unrepaired" in zero_tool.ADMISSION_REASONS


def test_row_7_regression_the_correction_path_keeps_the_proven_requirement() -> None:
    envelope, ledger = _ledger(
        "A cat, a lamp", [("entity", "A cat", None), ("entity", "a lamp", "mixed")]
    )
    extraction = extract_reference_keywords(
        ledger, None, original=envelope, planner_settings=PLANNER, max_keywords=4
    )
    assert extraction.failure is None
    assert _outcome(ledger, extraction) == {
        "A cat": "request",
        "a lamp": "negation_scope_unproven",
    }
    asked: list[tuple[str, ...]] = []

    def judge(questions: tuple[Any, ...]) -> dict[str, str]:
        asked.append(tuple(item.requirement_id for item in questions))
        return {item.requirement_id: "affirmed" for item in questions}

    judged = extract_reference_keywords(
        ledger,
        None,
        original=envelope,
        planner_settings=PLANNER,
        max_keywords=4,
        negation_judge=judge,
    )
    # The unproven requirement is never put to the judge, so the judge cannot admit it.
    assert asked == [(ledger.requirements[0].id,)]
    assert _outcome(ledger, judged)["a lamp"] == "negation_scope_unproven"


def test_an_unproven_dependent_attribute_withholds_its_entity_without_leaking() -> None:
    # ATK-AUTH-01 / ATK-NEG-01: an unproven ATTRIBUTE (or COUNT) of an entity may deny or zero it.
    envelope, ledger = _ledger(
        "A cat, a red collar, a lamp",
        [
            ("entity", "A cat", None),
            ("attribute", "a red collar", None),
            ("entity", "a lamp", None),
        ],
    )
    cat, collar, _lamp = ledger.requirements
    bound = ledger.model_copy(
        update={
            "requirements": (
                cat,
                collar.model_copy(update={"depends_on": (cat.id,)}),
                *ledger.requirements[2:],
            )
        }
    )
    unproven = _mark(bound, 1, status="mixed", polarity="mixed")
    extraction = _extract(envelope, unproven)
    assert _outcome(unproven, extraction) == {
        "A cat": "negation_scope_unproven",
        "a lamp": "request",
    }
    assert all("collar" not in item.query for item in extraction.candidates)


def test_unproven_neighbourhood_covers_both_dependency_directions() -> None:
    # Structural doubles: the rule reads only ``id`` and ``depends_on`` (a COUNT-shaped C1).
    entity: Any = SimpleNamespace(id="E1", depends_on=())
    count: Any = SimpleNamespace(id="C1", depends_on=("E1",))
    other: Any = SimpleNamespace(id="E2", depends_on=())
    assert unproven_neighbourhood(entity, [entity, count, other], {"C1"})
    assert not unproven_neighbourhood(other, [entity, count, other], {"C1"})
    leaning: Any = SimpleNamespace(id="E3", depends_on=("C1",))
    assert unproven_neighbourhood(leaning, [leaning, count], {"C1"})
    assert unproven_neighbourhood(entity, [entity], {"E1"})


def test_a_ledger_without_the_record_or_for_another_prompt_binds_nothing() -> None:
    envelope, ledger = _ledger(C11, [("entity", AO_DAI, None)])
    bare = ledger.model_copy(update={"language_fields": None})
    assert requirement_polarity_scope(bare, envelope) is None
    extraction = _extract(envelope, bare)
    assert extraction.candidates == ()
    assert extraction.failure == "negation_scope_unproven"
    assert dict(extraction.admission) == {"ledger_unbound": 1}
    other, _ = _ledger("A cat", [("entity", "A cat", None)])
    assert requirement_polarity_scope(ledger, other) is None


def test_an_unbound_source_span_is_unproven_for_that_requirement_only() -> None:
    envelope, ledger = _ledger(
        "A cat, a lamp", [("entity", "A cat", None), ("entity", "a lamp", None)]
    )
    lamp = ledger.requirements[1]
    shifted = lamp.model_copy(
        update={"source": lamp.source.model_copy(update={"start": 100, "end": 10})}
    )
    broken = ledger.model_copy(update={"requirements": (ledger.requirements[0], shifted)})
    scope = requirement_polarity_scope(broken, envelope)
    assert scope is not None and scope[1] == frozenset({lamp.id})
    assert _outcome(broken, _extract(envelope, broken))["A cat"] == "request"


def test_concurrent_extractions_share_no_decision() -> None:
    wanted = _ledger("A red ao dai", [("entity", "A red ao dai", None)])
    denied = _ledger(
        "no ao dai", [("entity", "no ao dai", "negative")], negation_quotes={0: "no ao dai"}
    )

    def run(index: int) -> dict[str, str]:
        envelope, ledger = wanted if index % 2 == 0 else denied
        return _outcome(ledger, _extract(envelope, ledger))

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(run, range(16)))
    assert all(item == {"A red ao dai": "request"} for item in results[::2])
    assert all(item == {"no ao dai": "negated"} for item in results[1::2])


# The S25 reader (e4): an admission cause is diagnostic and never an allowed zero reason.


def test_an_admission_only_zero_stays_reason_unrecorded() -> None:
    retrieval = {
        "status": "text_only",
        "references": 0,
        "excluded": [{"reason": "negation_scope_unproven"}],
        "admission": {"identity_unlisted": 1, "forged<code>": 2, "requirement_unproven": True},
    }
    assert zero_tool.zero_reference_reason({"retrieval": retrieval}) == "reason_unrecorded"
    assert zero_tool.admission_reasons(retrieval) == {"identity_unlisted": 1, "unknown": 2}
    assert zero_tool.admission_reasons({"admission": ["identity_unlisted"]}) == {}


def test_build_keyword_set_carries_the_admission_causes() -> None:
    envelope, ledger = _ledger(
        "A cat, a lamp", [("entity", "A cat", None), ("entity", "a lamp", "mixed")]
    )
    keyword_set = build_generation_keyword_set(
        ledger, original=envelope, planner_settings=PLANNER, settings=retrieval_settings()
    )
    assert keyword_set.admission == (("requirement_unproven", 1),)
    assert "negation_scope_unproven" in keyword_set.cap_reasons


# e1: a profile whose automatic references can never admit a keyword is refused at load.


def _merge(target: dict[str, Any], extra: dict[str, Any]) -> None:
    for key, value in extra.items():
        if isinstance(value, dict) and isinstance(target.get(key), dict):
            _merge(target[key], value)
        else:
            target[key] = copy.deepcopy(value)


def _profile(*, authority: bool, reader: str) -> dict[str, Any]:
    """The committed 8 GB generation profile with the route-A overlay's ``auto`` retrieval."""

    data: dict[str, Any] = yaml.safe_load(
        (ROOT / "configs/evaluation/r3-gen-8gb.example.yaml").read_text(encoding="utf-8")
    )
    overlay = yaml.safe_load(
        (ROOT / "configs/overlays/vast-route-a-local.yaml").read_text(encoding="utf-8")
    )
    _merge(data, overlay)
    # Isolate legacy keyword admission from the catalogue selection stage.
    data["generation_pipeline"]["retrieval"].update(
        catalogue_required=False, concept_selection=None
    )
    fields = data["requirement_planner"]["language_fields"]
    fields["mode"] = "required"
    # Test-only C11 e3 keys: no split call; the reader cap only where the reader is read.
    fields.update({"mixed_span_repair_max_calls": 0, "mixed_span_repair_timeout_seconds": 30.0})
    fields["mixed_span_repair_max_split_items"] = 64
    fields["reviewed_second_reader"]["mode"] = reader
    if reader == "judge":
        fields["reviewed_second_reader"]["max_calls_per_job"] = 2
    local = configured_local_planner(data)
    assert local is not None
    fields["authority"] = (
        [
            {
                # C11 fix D: the listed identity is the profile's own planner (load checks it).
                "provider_id": local[0],
                "model": local[1],
                "report_path": "runs/double.json",
                "report_sha256": "0" * 64,
            }
        ]
        if authority
        else []
    )
    return data


@pytest.mark.parametrize(("authority", "reader"), [(False, "judge"), (True, "off"), (False, "off")])
def test_generation_auto_that_can_never_admit_is_refused_at_load(
    authority: bool, reader: str
) -> None:
    with pytest.raises(ValidationError, match="can never admit a keyword"):
        RuntimeSettings.model_validate(_profile(authority=authority, reader=reader))


def test_generation_auto_with_a_listed_identity_and_a_judge_reader_passes_e1() -> None:
    # Full load: this overlay needs a knowledge-service route the 8 GB base lacks, so the only
    # refusal left must be that one, never e1's.
    with pytest.raises(ValidationError) as caught:
        RuntimeSettings.model_validate(_profile(authority=True, reader="judge"))
    assert "can never admit a keyword" not in str(caught.value)
    assert "auto-bundle route" in str(caught.value)
    # The rule itself on the parsed sections (mode required, listed identity, judge reader).
    base = RuntimeSettings.model_validate(
        yaml.safe_load(
            (ROOT / "configs/evaluation/r3-gen-8gb.example.yaml").read_text(encoding="utf-8")
        )
    )
    assert base.requirement_planner is not None and base.generation_pipeline is not None
    # C11 fix D: the listed identity must be one the base profile's planner writes.
    own = LanguageFieldAuthorityIdentity(
        provider_id="local",
        model="qwen35-2b",
        report_path="runs/double.json",
        report_sha256="0" * 64,
    )
    assert ("local", "qwen35-2b") in cast(Any, base)._configured_planner_identities()
    fields = PLANNER.language_fields.model_copy(
        update={
            "authority": (own,),
            "reviewed_second_reader": PLANNER.language_fields.reviewed_second_reader.model_copy(
                update={"mode": "judge"}
            ),
        }
    )
    planner = base.requirement_planner.model_copy(update={"language_fields": fields})
    retrieval = base.generation_pipeline.retrieval.model_copy(update={"mode": "auto"})
    candidate = base.model_copy(
        update={
            "requirement_planner": planner,
            "generation_pipeline": base.generation_pipeline.model_copy(
                update={"retrieval": retrieval}
            ),
        }
    )
    assert fields.authority and fields.mode == "required"
    # The validator is called on the copies directly (``model_copy`` does not validate).
    assert cast(Any, candidate).validate_reference_admission() is candidate
    unlisted = candidate.model_copy(
        update={
            "requirement_planner": planner.model_copy(
                update={"language_fields": fields.model_copy(update={"authority": ()})}
            )
        }
    )
    with pytest.raises(ValueError, match="can never admit a keyword"):
        cast(Any, unlisted).validate_reference_admission()
    # Fix D (failing before: only non-emptiness was checked): an authority list naming only an
    # identity no configured planner writes is refused, for generation and for correction.
    foreign = candidate.model_copy(
        update={
            "requirement_planner": planner.model_copy(
                update={
                    "language_fields": fields.model_copy(
                        update={"authority": PLANNER.language_fields.authority}
                    )
                }
            )
        }
    )
    with pytest.raises(ValueError, match="not the primary planner producer"):
        cast(Any, foreign).validate_reference_admission()


def _identities(kinds: tuple[str, ...], *, arm: bool = False, local: bool = True) -> Any:
    """``_configured_planner_identities`` on a labelled stand-in of the settings it reads."""

    def descriptor(stage: str) -> Any:
        if not local:
            raise ValueError("planner_role_not_configured")
        return SimpleNamespace(model_id="qwen35-2b")

    claude = SimpleNamespace(
        model_id="claude-haiku-5-5",
        escalation=SimpleNamespace(primary_vlm_arm=SimpleNamespace(declared=True) if arm else None),
    )
    settings = SimpleNamespace(
        requirement_planner=SimpleNamespace(
            chain_kinds=kinds, gemini_fallback=SimpleNamespace(model="gemini-text-model")
        ),
        claude=claude,
        vlm=SimpleNamespace(descriptor=descriptor),
    )
    return cast(Any, RuntimeSettings)._configured_planner_identities(settings)


@pytest.mark.parametrize(
    ("kinds", "arm", "local", "expected"),
    [
        (("local_vlm",), False, True, {("local", "qwen35-2b")}),
        (("claude",), False, True, {("claude", "claude-haiku-5-5")}),
        (("gemini",), False, True, {("gemini", "gemini-text-model")}),
        (
            ("local_vlm", "claude_escalation"),
            False,
            True,
            {("local", "qwen35-2b"), ("claude", "claude-haiku-5-5")},
        ),
        # The Haiku primary VLM arm (decision 412) plans as claude.model_id.
        (("local_vlm",), True, True, {("local", "qwen35-2b"), ("claude", "claude-haiku-5-5")}),
        # A local planner role that is not configured derives nothing (fail closed).
        (("local_vlm",), False, False, set()),
    ],
    ids=["local", "claude", "gemini", "local_then_escalation", "haiku_arm", "local_unset"],
)
def test_configured_planner_identities_cover_every_planner_kind(
    kinds: tuple[str, ...], arm: bool, local: bool, expected: set[tuple[str, str]]
) -> None:
    """Fix D sibling sweep: local, Claude, Gemini, escalation and merged-arm planners."""

    assert _identities(kinds, arm=arm, local=local) == frozenset(expected)


def test_the_8gb_profile_derives_its_local_and_escalation_identities() -> None:
    base = RuntimeSettings.model_validate(
        yaml.safe_load(
            (ROOT / "configs/evaluation/r3-gen-8gb.example.yaml").read_text(encoding="utf-8")
        )
    )
    found = cast(Any, base)._configured_planner_identities()
    assert found == frozenset({("local", "qwen35-2b"), ("claude", "claude-haiku-5-5")})


def _correction_profile(*, authority: bool, judgement: str) -> dict[str, Any]:
    """The 8 GB profile (generation retrieval off) with the edit overlay's ``auto`` references."""

    data = _profile(authority=authority, reader="judge")
    data["generation_pipeline"]["retrieval"] = yaml.safe_load(
        (ROOT / "configs/evaluation/r3-gen-8gb.example.yaml").read_text(encoding="utf-8")
    )["generation_pipeline"]["retrieval"]
    overlay = yaml.safe_load((ROOT / "configs/overlays/vast-edit.yaml").read_text(encoding="utf-8"))
    _merge(data, {"correction": overlay["correction"]})
    references = data["correction"]["references"]
    references["catalogue"] = None
    references["negation_judgement"] = (
        {"mode": "ledger", "timeout_seconds": None}
        if judgement == "ledger"
        else {"mode": "vlm", "timeout_seconds": 30}
    )
    return data


def test_correction_auto_with_a_ledger_judgement_and_no_identity_is_refused() -> None:
    with pytest.raises(ValidationError, match=r"correction\.references\.mode auto"):
        RuntimeSettings.model_validate(_correction_profile(authority=False, judgement="ledger"))


def test_correction_auto_with_a_ledger_judgement_and_a_foreign_identity_is_refused() -> None:
    # Fix D (failing before): a listed identity no configured planner writes admits nothing.
    data = _correction_profile(authority=True, judgement="ledger")
    data["requirement_planner"]["language_fields"]["authority"][0]["model"] = "another-model"
    with pytest.raises(ValidationError, match="not the primary planner producer"):
        RuntimeSettings.model_validate(data)


@pytest.mark.parametrize(("authority", "judgement"), [(True, "ledger"), (False, "vlm")])
def test_correction_auto_that_can_admit_is_not_refused_by_e1(
    authority: bool, judgement: str
) -> None:
    # A listed identity, or a VLM negation judge that proves the clause itself, can admit.
    try:
        RuntimeSettings.model_validate(
            _correction_profile(authority=authority, judgement=judgement)
        )
    except ValidationError as error:
        assert "can never admit a keyword" not in str(error)


# e1 sibling form (class sweep row 1): ``language_fields.mode: off`` binds no polarity at all.


def _fields_off(data: dict[str, Any]) -> dict[str, Any]:
    # Mode ``off`` takes no authority list and every reader off (its own load rule).
    fields = data["requirement_planner"]["language_fields"]
    fields.update(mode="off", authority=[])
    for key in (
        "mixed_span_repair_max_calls",
        "mixed_span_repair_timeout_seconds",
        "mixed_span_repair_max_split_items",
    ):
        fields.pop(key, None)  # refused under mode off
    fields["reviewed_second_reader"]["mode"] = "off"
    fields["reviewed_second_reader"].pop("max_calls_per_job", None)
    return data


def test_generation_auto_under_fields_mode_off_is_refused() -> None:
    data = _fields_off(_profile(authority=False, reader="off"))
    with pytest.raises(
        ValidationError, match=r"generation_pipeline\.retrieval\.mode auto can never"
    ):
        RuntimeSettings.model_validate(data)


@pytest.mark.parametrize("judgement", ["ledger", "vlm"])
def test_correction_auto_under_fields_mode_off_with_reuse_refused_is_refused(
    judgement: str,
) -> None:
    # Even a VLM negation judge is never reached: no requirement's polarity binds.
    data = _fields_off(_correction_profile(authority=False, judgement=judgement))
    with pytest.raises(ValidationError, match=r"correction\.references\.mode auto"):
        RuntimeSettings.model_validate(data)


@pytest.mark.parametrize("mode", ["off", "required"])
def test_correction_auto_with_labelled_frozen_reuse_allowed_is_not_refused_by_e1(
    mode: str,
) -> None:
    # Decision 683 ``allow`` reuses a frozen bundle's matched requirements: that path admits.
    data = _correction_profile(authority=False, judgement="ledger")
    if mode == "off":
        _fields_off(data)
    data["correction"]["references"]["frozen_reuse_unproven_negation"] = "allow"
    try:
        RuntimeSettings.model_validate(data)
    except ValidationError as error:
        assert "can never admit a keyword" not in str(error)


# Property (the invariant above, over hand-built records of three independent entities).

_STATUS = st.sampled_from(["ok", "absent", "unknown", "mixed", "refused"])
_POLARITY = st.sampled_from(["affirmative", "negative", "mixed", None])


@given(st.lists(st.tuples(_STATUS, _POLARITY), min_size=3, max_size=3))
def test_property_requests_need_own_proof_and_proof_is_never_lost_to_another(
    drawn: list[tuple[str, str | None]],
) -> None:
    envelope, ledger = _ledger(
        "A cat, a lamp, a cup",
        [("entity", "A cat", None), ("entity", "a lamp", None), ("entity", "a cup", None)],
    )
    for index, (status, polarity) in enumerate(drawn):
        ledger = _mark(ledger, index, status=status, polarity=polarity)
    outcome = _outcome(ledger, _extract(envelope, ledger))
    for (status, polarity), requirement in zip(drawn, ledger.requirements, strict=True):
        proven = status == "ok" and polarity == "affirmative"
        if outcome[requirement.text] == "request":
            assert proven, (drawn, outcome)
        if proven:
            assert outcome[requirement.text] == "request", (drawn, outcome)
        if status == "ok" and polarity == "negative":
            assert outcome[requirement.text] == "negated", (drawn, outcome)
