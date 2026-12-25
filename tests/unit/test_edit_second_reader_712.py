"""Decision 712: the edit-path second reader (R-261).

``correction.references.negation_judgement.mode: second_reader`` admits an edit keyword only when
the planner's checked item at its exact span is affirmative AND the profile's reviewed second
reader affirms it (generation's rule). The rows of the task file's pre-mortem are tracked here by
their ids (N, M, I, L, F, C). Everything is CPU only: real ledgers, extraction,
judgement runner, evidence models and stage; the reader is ``NegationDouble`` (a labelled test
double, never live inference) and the cloud client is a labelled double that counts its calls.
Fail-closed invariant: a keyword is requested only if one listed planner producer's checked item is
affirmative at its span, no removal/negative/count-zero/unproven exclusion applies, the span is a
plain noun phrase, and one valid digest-bound reader reply from the configured reader says
``affirmed``; every other state yields no keyword.
"""

from __future__ import annotations

import copy
import hashlib
import json
import threading
from collections.abc import Callable, Mapping
from contextlib import contextmanager
from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest
from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st
from pydantic import ValidationError

import image_correction.auto_reference_keywords as keywords_module
import image_correction.auto_reference_stage as stage_module
from image_correction.audit_plan import EditOperationKind, RequirementKind
from image_correction.auto_reference_evidence import AutoNegationJudgement, AutoNegationReader
from image_correction.auto_reference_keywords import (
    KeywordExtraction,
    NegationQuestion,
    extract_reference_keywords,
)
from image_correction.auto_reference_negation_judge import (
    NegationJudgeReply,
    NegationRun,
    run_negation_judgement,
)
from image_correction.auto_reference_stage import READER_MODEL_MISMATCH, AutoReferenceStage
from image_correction.config import ReviewedSecondReaderSettings
from image_correction.contracts import CorrectionPolicy
from image_correction.language_fields import CountReading
from image_correction.prompts import PromptFormat, PromptRole, build_prompt_envelope
from image_correction.qwen_client import QwenClientError
from image_correction.reader_judges import (
    READER_CLOUD_NOT_ALLOWED,
    READER_REQUEST_ALLOW_CLOUD,
    ReaderIdentity,
    reader_identity_record,
    reader_judge,
)
from image_correction.requirement_ledger import (
    PlannerAttemptEvidence,
    PlannerAttemptKind,
    PlannerAttemptOutcome,
    RequirementLedger,
)
from tests.support.generation_polarity import stated_ledger, with_test_authority
from tests.support.model_ledger_fixtures import annotated_model_ledger
from tests.unit.auto_reference_doubles import NOW, plan_double
from tests.unit.claude_fixtures import paths as claude_paths
from tests.unit.claude_fixtures import settings as claude_settings
from tests.unit.test_auto_reference_client import _client as knowledge_client
from tests.unit.test_auto_reference_stage import (
    PLANNER,
    Harness,
    _references,
    _request,
    _run,
    _source,
)
from tests.unit.test_c11_e3_split_repair import IDENTITY, _reply, _SyncSplitter
from tests.unit.test_c11_haiku_laptop_overlay import (
    EDIT_BASE,
    EDIT_FLOW,
    MERGED_WRITER_AUTHORITY_CAUSE,
    _composed,
    _drop,
    _fields,
    _load,
    _set,
    _yaml,
)
from tests.unit.test_claude_call_ledger import ledger as claude_ledger
from tests.unit.test_claude_call_ledger import reserve
from tests.unit.test_correction_negation_judgement import DOUBLE_MODEL, NegationDouble

OVERLAY = "configs/overlays/c11-haiku-laptop-edit.example.yaml"
SECOND = {"mode": "second_reader", "timeout_seconds": None}
READER_TIMEOUT = 17.0
READER_RECORD = reader_identity_record(
    ReaderIdentity("local", DOUBLE_MODEL), "different_provider", require_different_model=False
)
PLANNER_SR = PLANNER.model_copy(
    update={
        "language_fields": PLANNER.language_fields.model_copy(
            update={
                "reviewed_second_reader": ReviewedSecondReaderSettings(
                    mode="judge",
                    provider_id="local",
                    role="audit",
                    require_different_model=False,
                    timeout_seconds=READER_TIMEOUT,
                    max_calls_per_job=1,
                )
            }
        )
    }
)


def _compose() -> dict[str, Any]:
    return _composed(EDIT_BASE, (EDIT_FLOW, OVERLAY))


# Configuration: loads, own window, every refusal (C3, C4, C6) and each override.


def test_the_edit_overlay_loads_with_the_second_reader_mode() -> None:
    loaded = _load(_compose())
    assert loaded.correction is not None and loaded.correction.references is not None
    references = loaded.correction.references
    assert references.mode == "auto"
    assert references.negation_judgement.mode == "second_reader"
    assert references.negation_judgement.timeout_seconds is None
    assert references.frozen_reuse_unproven_negation == "refuse"
    assert loaded.requirement_planner is not None
    fields = loaded.requirement_planner.language_fields
    assert fields.reviewed_second_reader.mode == "judge"
    assert fields.mixed_span_repair_max_calls == 0
    assert loaded.merged_vlm is not None and loaded.merged_vlm.mode == "off"


def test_the_edit_window_is_its_own_and_holds_three_calls_per_row() -> None:
    ledger = _compose()["claude"]["ledger"]
    assert Path(ledger["path"]).stem == "c11-edit712"
    rows = 45
    assert ledger["max_successful_calls"] == 3 * rows
    limits = ledger["role_limits"]
    assert (limits["planner"], limits["reader"]) == (2 * rows, rows)
    assert (limits["audit"], limits["verification"]) == (0, 0)
    assert sum(limits.values()) <= ledger["max_successful_calls"]
    for other in ("c11-haiku-laptop", "lmf691-haiku", "store-transfer-649"):
        assert other not in str(_compose()["claude"])


def test_second_reader_values_come_from_the_profile() -> None:
    data = _compose()
    _set(
        ("requirement_planner", "language_fields", "reviewed_second_reader", "timeout_seconds"),
        45.0,
    )(data)
    # A longer reader needs a longer planning gate, and the drain holds the gate.
    _set(("correction", "service", "planning_timeout_seconds"), 2605.0)(data)
    _set(("scaling", "drain_deadline_seconds"), 2605)(data)
    loaded = _load(data)
    assert loaded.requirement_planner is not None
    reader = loaded.requirement_planner.language_fields.reviewed_second_reader
    # The per-job cap is honoured only as 1 (the stage makes one call); see the refusal cases.
    assert (reader.timeout_seconds, reader.max_calls_per_job) == (45.0, 1)


def test_second_reader_other_reader_provider_loads() -> None:
    data = _compose()
    reader = _fields(data)["reviewed_second_reader"]
    reader["provider_id"] = "local"
    # Decision 1011: the reader's provider is the one bound backend, so the binding moves too.
    data["vlm_role_backends"]["reviewed_second_reader"] = "local_vlm"
    data["claude"]["roles"]["reader"]["enabled"] = False
    data["claude"]["ledger"]["role_limits"]["reader"] = 0
    loaded = _load(data)
    assert loaded.requirement_planner is not None
    assert loaded.requirement_planner.language_fields.reviewed_second_reader.provider_id == "local"


SR = "negation_judgement.mode second_reader"
REFUSALS: list[tuple[str, Callable[[dict[str, Any]], None], str]] = [
    (
        "frozen_reuse_allow",
        _set(("correction", "references", "frozen_reuse_unproven_negation"), "allow"),
        "needs frozen_reuse_unproven_negation refuse",
    ),
    (
        "split_budget_above_0",
        _set(("requirement_planner", "language_fields", "mixed_span_repair_max_calls"), 1),
        "mixed_span_repair_max_calls must be 0",
    ),
    ("merged_vlm_on", _set(("merged_vlm", "mode"), "on"), MERGED_WRITER_AUTHORITY_CAUSE),
    (
        "reader_off",
        lambda data: _fields(data)["reviewed_second_reader"].update(
            mode="off", max_calls_per_job=None
        ),
        "reviewed_second_reader.mode judge",
    ),
    (
        "authority_empty_frozen_refuse",
        _set(("requirement_planner", "language_fields", "authority"), []),
        # With frozen reuse refused (the mandatory value) the older can-never-admit rule fires.
        "can never admit a keyword",
    ),
    (
        "authority_empty_reaches_the_second_reader_rule",
        lambda data: (
            _set(("requirement_planner", "language_fields", "authority"), [])(data),
            _set(("correction", "references", "frozen_reuse_unproven_negation"), "allow")(data),
        )[0],
        # Frozen reuse allowed skips the older rule, so the second_reader rule names the cause.
        "an authority entry that lists a configured planner identity",
    ),
    (
        "reader_calls_per_job_2",
        _set(
            (
                "requirement_planner",
                "language_fields",
                "reviewed_second_reader",
                "max_calls_per_job",
            ),
            2,
        ),
        "reviewed_second_reader.max_calls_per_job must be 1",
    ),
    (
        "reader_calls_per_job_3",
        _set(
            (
                "requirement_planner",
                "language_fields",
                "reviewed_second_reader",
                "max_calls_per_job",
            ),
            3,
        ),
        "reviewed_second_reader.max_calls_per_job must be 1",
    ),
    (
        "timeout_set",
        _set(("correction", "references", "negation_judgement", "timeout_seconds"), 30),
        "only negation judgement mode vlm takes timeout_seconds",
    ),
    (
        "cloud_not_allowed",
        _set(("policy", "allow_cloud"), False),
        "requires policy.allow_cloud",
    ),
    (
        "reader_ceiling_0",
        _set(("claude", "ledger", "role_limits", "reader"), 0),
        "role_limits.reader is not 0",
    ),
    (
        "references_off",
        lambda data: data["correction"]["references"].update(mode="off", knowledge=None),
        "needs references mode auto",
    ),
]


@pytest.mark.parametrize(
    ("edit", "match"), [item[1:] for item in REFUSALS], ids=[item[0] for item in REFUSALS]
)
def test_second_reader_refusals_name_their_cause(
    edit: Callable[[dict[str, Any]], None], match: str
) -> None:
    data = _compose()
    edit(data)
    with pytest.raises(ValidationError, match=match):
        _load(data)


def test_merged_vlm_still_refuses_second_reader_with_matching_writer_authority() -> None:
    data = _compose()
    data["merged_vlm"]["mode"] = "on"
    # The matching test-only authority isolates the merged/second-reader incompatibility.
    with_test_authority(data)
    with pytest.raises(
        ValidationError,
        match=r"merged_vlm\.mode on replaces the negation judge: it is refused beside "
        r"correction\.references\.negation_judgement\.mode second_reader",
    ):
        _load(data)


def test_second_reader_with_the_gemini_judge_is_refused() -> None:
    data = _compose()
    references = data["correction"]["references"]
    references["catalogue"] = None
    references["judge_provider_id"] = "gemini"
    with pytest.raises(ValidationError, match=r"refused beside a cloud reference judge"):
        _load(data)


def test_catalogue_with_the_gemini_judge_is_refused() -> None:
    data = _compose()
    references = data["correction"]["references"]
    assert references["catalogue"] is not None
    references["judge_provider_id"] = "gemini"
    with pytest.raises(
        ValidationError, match="correction reference catalogue requires a local reference audit"
    ):
        _load(data)


def test_ledger_mode_with_a_listed_authority_is_still_refused() -> None:
    data = _compose()
    data["correction"]["references"]["negation_judgement"] = {
        "mode": "ledger",
        "timeout_seconds": None,
    }
    with pytest.raises(ValidationError, match="admits a keyword on the planner's checked item"):
        _load(data)


def test_second_reader_key_is_required_and_a_missing_value_is_refused() -> None:
    data = _compose()
    _drop(("correction", "references", "negation_judgement", "mode"))(data)
    with pytest.raises(ValidationError, match="declare every setting"):
        _load(data)
    assert _yaml(OVERLAY)["correction"]["references"]["negation_judgement"] == SECOND


# Extraction: the pre-mortem rows at the keyword level (reader is a labelled double).


def _build(
    text: str,
    *,
    negative: tuple[str, ...] = (),
    not_ok: tuple[str, ...] = (),
    plain: dict[str, bool] | None = None,
    attempts: tuple[PlannerAttemptEvidence, ...] | None = None,
    tie_counts: bool = False,
) -> tuple[Any, RequirementLedger, dict[str, str]]:
    original = build_prompt_envelope(
        prompt_id="original-prompt",
        role=PromptRole.ORIGINAL,
        raw_content=text,
        declared_format=PromptFormat.TAGS,
    )
    base = annotated_model_ledger(original)
    by_text = {item.text: item.id for item in base.requirements}
    ledger = stated_ledger(base, negative_ids=[by_text[name] for name in negative])
    names = [item.text for item in ledger.requirements]
    assert ledger.language_fields is not None
    items = []
    for index, item in enumerate(ledger.language_fields.items):
        update: dict[str, Any] = {}
        if names[index] in not_ok:
            update["status"] = "unknown"
        if plain is not None and names[index] in plain:
            update["plain_noun_phrase"] = plain[names[index]]
        items.append(item.model_copy(update=update))
    record = ledger.language_fields.model_copy(update={"items": tuple(items)})
    update_ledger: dict[str, Any] = {"language_fields": record}
    if attempts is not None:
        update_ledger["planner_attempts"] = attempts
    if tie_counts:
        # The tag fixture cannot declare a COUNT's dependency; tie each COUNT to the entities.
        entity_ids = tuple(
            item.id for item in ledger.requirements if item.kind is RequirementKind.ENTITY
        )
        update_ledger["requirements"] = tuple(
            item.model_copy(update={"depends_on": entity_ids})
            if item.kind is RequirementKind.COUNT
            else item
            for item in ledger.requirements
        )
    return original, ledger.model_copy(update=update_ledger), by_text


def _extract(
    text: str,
    double: NegationDouble,
    *,
    plan: Any = None,
    removed: tuple[str, ...] = (),
    **build: Any,
) -> tuple[KeywordExtraction, list[NegationRun], RequirementLedger, dict[str, str]]:
    original, ledger, ids = _build(text, **build)
    runs: list[NegationRun] = []

    def judge(questions: tuple[NegationQuestion, ...]) -> Any:
        run = run_negation_judgement(
            double,
            questions=questions,
            request_text=original.raw_content,
            ledger=ledger,
            timeout_seconds=READER_TIMEOUT,
            owner_run_id="job.negation",
        )
        runs.append(run)
        return run.verdicts

    result = extract_reference_keywords(
        ledger,
        plan if plan is not None else plan_double({}),
        original=original,
        planner_settings=PLANNER_SR,
        max_keywords=8,
        negation_judge=judge,
        second_reader=True,
        removed_requirement_ids=tuple(ids[name] for name in removed),
    )
    return result, runs, ledger, ids


def _requested(result: KeywordExtraction, ids: Mapping[str, str]) -> set[str]:
    by_id = {value: key for key, value in ids.items()}
    return {by_id[item.requirement_id] for item in result.requested}


def _asked(double: NegationDouble) -> list[str]:
    return [item["object"] for call in double.calls for item in call["payload"]["keywords"]]


def _says(**verdicts: str) -> NegationDouble:
    return NegationDouble(answer=lambda name: verdicts.get(name, "affirmed"))


def test_edit_second_reader_instead_of_only_wanted_admitted() -> None:  # N1
    result, _, _, ids = _extract("entity:bike, entity:car", _says(car="negated"))
    assert _requested(result, ids) == {"bike"}
    assert [(item.reason) for item in result.excluded] == ["negated"]


def test_edit_removed_entity_never_sent_to_reader() -> None:  # N3
    double = _says()
    result, _, _, ids = _extract("entity:cat, entity:lamp", double, removed=("cat",))
    assert _requested(result, ids) == {"lamp"}
    assert _asked(double) == ["lamp"]
    assert [(item.requirement_id, item.reason) for item in result.excluded] == [
        (ids["cat"], "removed")
    ]


def test_edit_replace_source_is_not_excluded_by_the_replace_edit_alone() -> None:  # N2
    # A REPLACE edit names the requirement it satisfies (the replacement), so it is never an
    # exclusion: the replaced source has no structural guard and rests on planner polarity and the
    # reader. The measurement (rows E09-E14) reports whether that is enough; it is not assumed.
    _, _, ids = _build("entity:stool, entity:chair")
    plan = plan_double({}, [("e1", EditOperationKind.REPLACE, [ids["stool"]])])
    result, _, _, ids = _extract("entity:stool, entity:chair", _says(chair="negated"), plan=plan)
    assert _requested(result, ids) == {"stool"}


@pytest.mark.parametrize(
    ("reading", "verdict", "expected_reason", "asked"),
    [
        (CountReading("total", 0, None, "item", True), "affirmed", "count_zero", []),
        (None, "negated", "negated", ["cats"]),
        (None, "unknown", "negation_scope_unproven", ["cats"]),
        (CountReading("total", 2, None, "item", True), "negated", "negated", ["cats"]),
    ],
    ids=["carried_zero", "no_reading_negated", "no_reading_unknown", "nonzero_negated"],
)
def test_edit_count_zero_is_never_admitted(
    monkeypatch: pytest.MonkeyPatch,
    reading: CountReading | None,
    verdict: str,
    expected_reason: str,
    asked: list[str],
) -> None:  # N6
    # A carried total of zero excludes before the reader is asked, even if the reader would affirm;
    # without a reading only planner polarity plus the reader decide, and a reader that does not
    # affirm excludes. No row admits the entity.
    double = _says(cats=verdict)
    count_id = next(
        item.id
        for item in _build("entity:cats, count:Two cats", tie_counts=True)[1].requirements
        if item.kind is RequirementKind.COUNT
    )
    carried = {} if reading is None else {count_id: reading}
    monkeypatch.setattr(keywords_module, "ledger_count_readings", lambda _ledger: carried)
    result, _, _, ids = _extract("entity:cats, count:Two cats", double, tie_counts=True)
    assert result.requested == ()
    assert _requested(result, ids) == set()
    assert [item.reason for item in result.excluded] == [expected_reason]
    assert _asked(double) == asked


def test_edit_count_zero_beside_a_wanted_entity_keeps_only_the_wanted_one(
    monkeypatch: pytest.MonkeyPatch,
) -> None:  # N6 sibling: the exclusion is per entity, not per request
    double = _says()
    count_id = next(
        item.id
        for item in _build("entity:cats, count:Two cats, entity:lamp", tie_counts=True)[
            1
        ].requirements
        if item.kind is RequirementKind.COUNT
    )
    zero = {count_id: CountReading("total", 0, None, "item", True)}
    monkeypatch.setattr(keywords_module, "ledger_count_readings", lambda _ledger: zero)
    text = "entity:cats, count:Two cats, entity:lamp"
    result, _, _, ids = _extract(text, double, tie_counts=True)
    assert "cats" not in _requested(result, ids)
    assert "cats" not in _asked(double)


def test_edit_planner_negative_never_overridden_by_reader() -> None:  # N4
    double = _says()
    result, _, _, ids = _extract("entity:dog, entity:cat", double, negative=("dog",))
    assert _requested(result, ids) == {"cat"}
    assert _asked(double) == ["cat"]
    assert [item.reason for item in result.excluded] == ["negated"]


def test_edit_keep_entity_requested_when_planner_and_reader_affirm() -> None:  # N5
    result, _, _, ids = _extract("entity:armchair", _says())
    assert _requested(result, ids) == {"armchair"}


@pytest.mark.parametrize("verdict", ["unknown", "negated"])
def test_edit_reader_not_affirming_excludes_and_unknown_is_unproven(verdict: str) -> None:  # F2
    result, _, _, ids = _extract("entity:cup, entity:bowl", _says(cup=verdict))
    assert _requested(result, ids) == {"bowl"}
    expected = {"unknown": "negation_scope_unproven", "negated": "negated"}[verdict]
    assert [item.reason for item in result.excluded] == [expected]


def test_edit_reader_affirmed_but_planner_item_not_ok_excluded_and_not_asked() -> None:  # F3
    double = _says()
    result, _, _, ids = _extract("entity:cup, entity:bowl", double, not_ok=("cup",))
    assert _requested(result, ids) == {"bowl"}
    assert _asked(double) == ["bowl"]
    assert [item.reason for item in result.excluded] == ["negation_scope_unproven"]


def test_edit_escalated_ledger_admits_nothing() -> None:  # I6
    other = PlannerAttemptEvidence(
        provider_id="other",
        model_id="other-model",
        attempt=PlannerAttemptKind.NORMAL,
        outcome=PlannerAttemptOutcome.SUCCEEDED,
        response_sha256="b" * 64,
    )
    double = _says()
    result, runs, _, ids = _extract("entity:cup", double, attempts=(other,))
    assert _requested(result, ids) == set()
    assert double.calls == [] and runs == []


def test_edit_image_pointing_span_not_requested() -> None:  # M6
    double = _says()
    result, _, _, ids = _extract("entity:this dog, entity:lamp", double, plain={"this dog": False})
    assert _requested(result, ids) == {"lamp"}
    assert _asked(double) == ["lamp"]
    statuses = {item.requirement_id: item.status for item in result.candidates}
    assert statuses[ids["this dog"]] == "query_unsupported"


def test_edit_format_char_span_never_requested_even_if_reader_affirms() -> None:  # M3
    result, _, _, ids = _extract("entity:ca‍t", _says())
    assert _requested(result, ids) == set()
    assert [item.status for item in result.candidates] == ["query_unsupported"]


def test_edit_unproven_count_withholds_the_entity_before_the_reader() -> None:  # N8
    # The entity is ok and the reader would affirm it, but the COUNT tied to it is not proven (it
    # may zero or deny the entity), so the entity is withheld and the reader is never asked.
    double = _says()
    _, ledger, _ = _build("entity:cats, count:Two cats", tie_counts=True)
    count = next(item for item in ledger.requirements if item.kind is RequirementKind.COUNT)
    result, _, _, ids = _extract(
        "entity:cats, count:Two cats", double, tie_counts=True, not_ok=(count.text,)
    )
    assert result.requested == () and _requested(result, ids) == set()
    assert _asked(double) == []
    reasons = {item.requirement_id: item.reason for item in result.excluded}
    assert reasons[ids["cats"]] == "negation_scope_unproven"


def test_edit_second_reader_never_emits_sub_span_keyword() -> None:  # I8
    result, _, _, _ = _extract("entity:cup, entity:bowl", _says(cup="negated"))
    assert all(item.ledger_requirement_id is None for item in result.candidates)


def test_second_reader_extraction_refuses_frozen_reuse_and_a_missing_judge() -> None:  # C1
    original, ledger, _ = _build("entity:cup")
    common: dict[str, Any] = {
        "original": original,
        "planner_settings": PLANNER_SR,
        "max_keywords": 8,
        "second_reader": True,
    }
    with pytest.raises(ValueError, match="no frozen reuse"):
        extract_reference_keywords(
            ledger,
            plan_double({}),
            negation_judge=lambda _q: {},
            frozen_requirement_ids=frozenset(),
            **common,
        )
    with pytest.raises(ValueError, match="needs its judge"):
        extract_reference_keywords(ledger, plan_double({}), **common)


@pytest.mark.parametrize(
    "double",
    [
        NegationDouble(error=RuntimeError("boom")),
        NegationDouble(raw="not json"),
        NegationDouble(raw=json.dumps({"request_sha256": "0" * 64, "verdicts": []})),
        NegationDouble(sha256="0" * 64),
        NegationDouble(raw="{" + " " * 70_000 + "}"),
    ],
    ids=["error", "invalid_json", "wrong_digest", "unbound", "oversize"],
)
def test_edit_reader_failure_modes_yield_zero_keywords(double: NegationDouble) -> None:  # F1
    result, _, _, _ = _extract("entity:cup, entity:bowl", double)
    assert result.requested == () and result.failure == "negation_scope_unproven"


def test_edit_reader_reason_has_no_character_cap() -> None:  # M5; cap removed in 668f82e5
    def reason(length: int) -> Callable[[dict[str, Any]], dict[str, Any]]:
        def mutate(body: dict[str, Any]) -> dict[str, Any]:
            for entry in body["verdicts"]:
                entry["reason"] = "汉" * length
            return body

        return mutate

    ok, _, _, ids = _extract("entity:cup", NegationDouble(mutate=reason(512)))
    assert _requested(ok, ids) == {"cup"}
    # The former 512-character cap is gone (decision 744): only the wire size bounds the reason.
    longer, _, _, longer_ids = _extract("entity:cup", NegationDouble(mutate=reason(513)))
    assert _requested(longer, longer_ids) == {"cup"}


def test_edit_same_object_text_twice_verdicts_follow_wire_ids() -> None:  # I2
    first = {"seen": 0}

    def answer(_name: str) -> str:
        first["seen"] += 1
        return "negated" if first["seen"] == 1 else "affirmed"

    result, _, ledger, _ = _extract("entity:dog, entity:dog", NegationDouble(answer=answer))
    ids = [item.id for item in ledger.requirements]
    assert [item.requirement_id for item in result.requested] == [ids[1]]


_STATES = st.sampled_from(["ok", "negative", "not_ok"])
_VERDICTS = st.sampled_from(["affirmed", "negated", "unknown"])


# The example count belongs to the Hypothesis profile (``ci`` derandomized, ``explore`` wider).
@settings(deadline=None, suppress_health_check=[HealthCheck.too_slow])
@given(
    planner=st.lists(_STATES, min_size=3, max_size=3),
    reader=st.lists(_VERDICTS, min_size=3, max_size=3),
    removed=st.lists(st.booleans(), min_size=3, max_size=3),
)
def test_property_admitted_iff_planner_ok_and_reader_affirms_and_not_excluded(
    planner: list[str], reader: list[str], removed: list[bool]
) -> None:
    names = ("aa", "bb", "cc")
    text = ", ".join(f"entity:{name}" for name in names)
    verdicts = dict(zip(names, reader, strict=True))
    result, _, _, ids = _extract(
        text,
        NegationDouble(answer=lambda name: verdicts[name]),
        negative=tuple(n for n, s in zip(names, planner, strict=True) if s == "negative"),
        not_ok=tuple(n for n, s in zip(names, planner, strict=True) if s == "not_ok"),
        removed=tuple(n for n, flag in zip(names, removed, strict=True) if flag),
    )
    expected = {
        name
        for name, state, verdict, gone in zip(names, planner, reader, removed, strict=True)
        if state == "ok" and verdict == "affirmed" and not gone
    }
    assert _requested(result, ids) == expected


# Stage: evidence, identity, timeout (F7), cancellation (L3), the cloud policy (L1, F5), lifecycle.


def _identified(
    judge: Callable[..., NegationJudgeReply], identity: str | None = DOUBLE_MODEL
) -> Callable[..., NegationJudgeReply]:
    """Labelled double wrapper: the proven ``model_identity`` the Claude and Gemini clients set."""

    def call(**kwargs: Any) -> NegationJudgeReply:
        return replace(judge(**kwargs), model_identity=identity)

    return call


def _harness(
    root: Path,
    double: Any,
    *,
    text: str = "entity:hat, entity:cat",
    references: dict[str, Any] | None = None,
    reader_identity: Mapping[str, Any] | None = READER_RECORD,
    identity: str | None = DOUBLE_MODEL,
) -> tuple[Harness, Any, RequirementLedger]:
    original, ledger, _ = _build(text)
    double = _identified(double, identity)
    harness = Harness(root, ledger)
    harness.stage = AutoReferenceStage(
        settings=_references(negation_judgement=SECOND, **(references or {})),
        planner_settings=PLANNER_SR,
        client_factory=lambda: knowledge_client(harness.service),
        judge=harness.judge,
        negation_judge=double,
        reader_identity=reader_identity,
        project_root=root,
        max_source_bytes=1_000_000,
        clock=lambda: NOW,
    )
    return harness, original, ledger


def test_stage_second_reader_records_the_reader_and_uses_its_timeout(project_tmp: Path) -> None:
    double = NegationDouble()
    harness, original, ledger = _harness(project_tmp, double)
    result = _run(harness, ledger, original, _source(project_tmp))
    record = result.evidence.negation_judgement
    assert record is not None and record.mode == "second_reader" and record.failure is None
    assert record.reader == AutoNegationReader(**READER_RECORD)
    assert record.model == DOUBLE_MODEL and record.calls == 1
    # F7: the negation timeout is null, so the reader's own timeout is the one the call gets.
    assert double.calls[0]["timeout_seconds"] == READER_TIMEOUT
    assert [item.keyword_id for item in result.evidence.keywords] == ["K1", "K2"]
    dumped = result.evidence.model_dump(mode="json")
    assert dumped["negation_judgement"]["reader"]["provider_id"] == "local"
    assert type(result.evidence).model_validate(dumped) == result.evidence


@pytest.mark.parametrize(
    ("alias", "identity"),
    [
        ("some-other-model", DOUBLE_MODEL),
        (DOUBLE_MODEL, "some-other-model"),
        (DOUBLE_MODEL, None),
    ],
    ids=["other_alias", "other_identity", "alias_only_no_identity"],
)
def test_stage_reply_from_another_model_than_the_reader_requests_nothing(
    project_tmp: Path, alias: str, identity: str | None
) -> None:  # I4, A F3: the proof is model_identity, and the recorded model must agree
    inner = NegationDouble()

    def reply(**kwargs: Any) -> NegationJudgeReply:
        return replace(inner(**kwargs), model=alias)

    harness, original, ledger = _harness(project_tmp, reply, identity=identity)
    result = _run(harness, ledger, original, _source(project_tmp))
    record = result.evidence.negation_judgement
    assert record is not None and record.failure == READER_MODEL_MISMATCH and record.verdicts == ()
    assert result.evidence.keywords == () and harness.service.requests == []


@pytest.mark.parametrize("reader_first", [True, False], ids=["reader_first", "reader_last"])
def test_stage_a_run_with_several_replies_is_not_accepted_on_one_reader_reply(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch, reader_first: bool
) -> None:  # agy call 5, P3: the check is for exactly one reply, not "any reply"
    def two_replies(*args: Any, **kwargs: Any) -> Any:
        run = run_negation_judgement(*args, **kwargs)
        (own,) = run.replies
        stranger = replace(own, model="some-other-model", model_identity="some-other-model")
        return replace(run, replies=(own, stranger) if reader_first else (stranger, own))

    # The evidence record holds one reply digest, so it cannot even be built from two replies; the
    # run the stage settled is therefore observed where the record is made.
    seen: list[Any] = []
    record_of = AutoReferenceStage._negation_record

    def spy(self: Any, ledger: Any, run: Any, **kwargs: Any) -> Any:
        if run is not None:
            seen.append(run)
        return None

    monkeypatch.setattr(stage_module, "run_negation_judgement", two_replies)
    monkeypatch.setattr(AutoReferenceStage, "_negation_record", spy)
    harness, original, ledger = _harness(project_tmp, NegationDouble())
    _run(harness, ledger, original, _source(project_tmp))
    assert record_of is not spy and len(seen) == 1
    assert len(seen[0].replies) == 2
    assert seen[0].verdicts is None and seen[0].failure == READER_MODEL_MISMATCH
    assert harness.service.requests == []


def test_stage_cancel_during_the_reader_call_starts_no_retrieval(project_tmp: Path) -> None:  # L3
    state = {"cancelled": False}
    inner = NegationDouble()

    def cancelling(**kwargs: Any) -> NegationJudgeReply:
        state["cancelled"] = True
        return inner(**kwargs)

    harness, original, ledger = _harness(project_tmp, cancelling)
    result = _run(
        harness, ledger, original, _source(project_tmp), cancelled=lambda: state["cancelled"]
    )
    assert harness.service.requests == [] and result.evidence.keywords == ()
    record = result.evidence.negation_judgement
    assert record is not None and record.failure == "cancelled"


def test_stage_unaffirmed_keyword_is_never_requested_and_no_second_call(
    project_tmp: Path,
) -> None:  # C1, L4, I8
    double = NegationDouble(answer=lambda name: "unknown" if name == "hat" else "affirmed")
    harness, original, ledger = _harness(project_tmp, double)
    result = _run(harness, ledger, original, _source(project_tmp))
    assert len(double.calls) == 1
    assert [item.reason for item in result.evidence.excluded] == ["negation_scope_unproven"]
    assert len(result.evidence.keywords) == 1
    assert result.evidence.mixed_span_repair is None


def test_stage_second_reader_never_routes_a_split_even_with_a_budget(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch
) -> None:  # I8, L7 (kills the open split route)
    # Defence in depth: config refuses a split budget beside this mode, but a stage built with a
    # budget of 1, a disputed span and a working splitter must still make no split and no second
    # reader call, and the disputed keyword stays excluded.
    text = "entity:hat, entity:red cat"
    original, ledger, _ = _build(text)
    cat = next(item for item in ledger.requirements if item.text == "red cat")
    monkeypatch.setattr(stage_module, "_ledger_identity", lambda value: IDENTITY)
    double = NegationDouble(answer=lambda name: "negated" if "cat" in name else "affirmed")
    splitter = _SyncSplitter(
        _reply(text, [("red", "attribute", "affirmative", 1), ("cat", "entity", "affirmative", -1)])
    )
    budget_fields = PLANNER_SR.language_fields.model_copy(
        update={
            "mixed_span_repair_max_calls": 1,
            "mixed_span_repair_timeout_seconds": 5.0,
            "mixed_span_repair_max_split_items": 64,
        }
    )
    harness = Harness(project_tmp, ledger)
    harness.stage = AutoReferenceStage(
        settings=_references(negation_judgement=SECOND),
        planner_settings=PLANNER_SR.model_copy(update={"language_fields": budget_fields}),
        client_factory=lambda: knowledge_client(harness.service),
        judge=harness.judge,
        negation_judge=_identified(double),
        reader_identity=READER_RECORD,
        project_root=project_tmp,
        max_source_bytes=1_000_000,
        clock=lambda: NOW,
        span_splitter=splitter,
    )
    request = _request(original_prompt=text, policy=CorrectionPolicy(max_extra_vlm_calls=3))
    result = _run(harness, ledger, original, _source(project_tmp), request=request)
    assert splitter.calls == 0 and len(double.calls) == 1
    assert result.evidence.mixed_span_repair is None
    assert cat.id in {item.requirement_id for item in result.evidence.excluded}
    assert cat.id not in {item.ledger_id for item in result.evidence.keywords}


def test_stage_contract_refusals(project_tmp: Path) -> None:  # C5
    values: dict[str, Any] = {
        "planner_settings": PLANNER_SR,
        "client_factory": lambda: None,
        "judge": lambda **_kwargs: None,
        "project_root": project_tmp,
        "max_source_bytes": 1_000,
    }
    double = NegationDouble()
    settings_ = _references(negation_judgement=SECOND)
    with pytest.raises(ValueError, match="exactly in negation mode vlm or second_reader"):
        AutoReferenceStage(settings=settings_, reader_identity=READER_RECORD, **values)
    with pytest.raises(ValueError, match="reviewed second reader identity"):
        AutoReferenceStage(settings=settings_, negation_judge=double, **values)
    with pytest.raises(ValueError, match="frozen_reuse_unproven_negation refuse"):
        AutoReferenceStage(
            settings=_references(negation_judgement=SECOND, frozen_reuse_unproven_negation="allow"),
            negation_judge=double,
            reader_identity=READER_RECORD,
            **values,
        )
    with pytest.raises(ValueError, match="reviewed second reader identity"):
        AutoReferenceStage(
            settings=settings_,
            negation_judge=double,
            reader_identity=READER_RECORD,
            **{**values, "planner_settings": PLANNER},
        )
    with pytest.raises(ValueError, match="only in negation mode second_reader"):
        AutoReferenceStage(
            settings=_references(negation_judgement={"mode": "vlm", "timeout_seconds": 30}),
            negation_judge=double,
            reader_identity=READER_RECORD,
            **values,
        )


class _CloudClient:
    """A labelled double of the cloud reader client: counts entries, never answers."""

    def __init__(self) -> None:
        self.entered = 0
        self.lock = threading.Lock()

    @contextmanager
    def __call__(self) -> Any:
        with self.lock:
            self.entered += 1
        raise QwenClientError("double_refused", "a labelled double does not answer")
        yield  # pragma: no cover


def _cloud_harness(root: Path, client: _CloudClient) -> tuple[Harness, Any, RequirementLedger]:
    judge = reader_judge("claude", client, profile_allow_cloud=True)
    return _harness(
        root,
        judge,
        reader_identity=reader_identity_record(
            ReaderIdentity("claude", "claude-haiku-5-5"),
            "different_provider",
            require_different_model=False,
        ),
    )


@pytest.mark.parametrize(("allow_cloud", "entered"), [(False, 0), (True, 1)])
def test_edit_reader_allow_cloud_is_bound_per_job(
    project_tmp: Path, allow_cloud: bool, entered: int
) -> None:  # L1, F5
    client = _CloudClient()
    harness, original, ledger = _cloud_harness(project_tmp, client)
    request = _request(policy=CorrectionPolicy(max_extra_vlm_calls=1, allow_cloud=allow_cloud))
    result = _run(harness, ledger, original, _source(project_tmp), request=request)
    assert client.entered == entered
    assert result.evidence.keywords == () and harness.service.requests == []
    record = result.evidence.negation_judgement
    assert record is not None and record.verdicts == () and record.failure is not None
    if not allow_cloud:
        assert record.failure == f"vlm_{READER_CLOUD_NOT_ALLOWED}"
    # The binding never leaks out of the job, on success or on an exception.
    assert READER_REQUEST_ALLOW_CLOUD.get() is None


def test_edit_reader_cloud_policy_per_thread(project_tmp: Path) -> None:  # L1
    clients = {flag: _CloudClient() for flag in (False, True)}
    errors: list[BaseException] = []

    def job(flag: bool) -> None:
        try:
            root = project_tmp / f"job-{flag}"
            root.mkdir()
            harness, original, ledger = _cloud_harness(root, clients[flag])
            request = _request(policy=CorrectionPolicy(max_extra_vlm_calls=1, allow_cloud=flag))
            _run(harness, ledger, original, _source(root), request=request)
        except BaseException as error:
            errors.append(error)

    threads = [threading.Thread(target=job, args=(flag,)) for flag in (False, True)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=120)
    assert errors == []
    assert (clients[False].entered, clients[True].entered) == (0, 1)


# Evidence: the record is consistent and cannot be swapped for another mode (I5).


def _judgement(**updates: Any) -> dict[str, Any]:
    values: dict[str, Any] = {
        "mode": "second_reader",
        "reader": READER_RECORD,
        "template_id": "correction_negation_judge_v01",
        "template_sha256": "a" * 64,
        "request_sha256": "b" * 64,
        "calls": 0,
    }
    values.update(updates)
    return values


def test_second_reader_evidence_records_provider_model_and_relation() -> None:  # I4, I5
    record = AutoNegationJudgement.model_validate(_judgement())
    assert record.reader is not None
    assert (record.reader.provider_id, record.reader.model_id, record.reader.relation) == (
        "local",
        DOUBLE_MODEL,
        "different_provider",
    )
    assert AutoNegationJudgement.model_validate(record.model_dump(mode="json")) == record
    cloud = copy.deepcopy(READER_RECORD)
    cloud.update(provider_id="claude", relation="same_model", same_model=True)
    assert AutoNegationJudgement.model_validate(_judgement(reader=cloud)).reader is not None


@pytest.mark.parametrize(
    "updates",
    [
        {"reader": None},
        {"mode": "vlm"},
        {"reader": {**READER_RECORD, "same_model": True}},
        {"reader": {**READER_RECORD, "relation": "other"}},
        {"reader": {**READER_RECORD, "extra": 1}},
        {"reader": {k: v for k, v in READER_RECORD.items() if k != "provider_id"}},
    ],
    ids=["no_reader", "vlm_with_reader", "relation_flag", "relation_value", "extra", "no_provider"],
)
def test_a_swapped_or_incomplete_reader_record_is_refused(updates: dict[str, Any]) -> None:
    with pytest.raises(ValidationError):
        AutoNegationJudgement.model_validate(_judgement(**updates))


def _completed(**updates: Any) -> dict[str, Any]:
    values: dict[str, Any] = {
        "calls": 1,
        "reply_sha256s": ["c" * 64],
        "model": DOUBLE_MODEL,
        "verdicts": [{"requirement_id": "R-1", "verdict": "affirmed"}],
    }
    values.update(updates)
    return _judgement(**values)


def test_a_completed_second_reader_record_ties_its_model_to_the_reader() -> None:  # B P3-4
    assert AutoNegationJudgement.model_validate(_completed()).model == DOUBLE_MODEL
    with pytest.raises(ValidationError, match="configured model"):
        AutoNegationJudgement.model_validate(_completed(model="some-other-model"))
    # A failed call records no verdict, so there is no reading to tie.
    failed = _judgement(calls=1, failure="vlm_failed", model="some-other-model")
    assert AutoNegationJudgement.model_validate(failed).failure == "vlm_failed"


def test_vlm_mode_evidence_bytes_are_unchanged() -> None:
    record = AutoNegationJudgement.model_validate(_judgement(mode="vlm", reader=None))
    assert "reader" not in record.model_dump(mode="json")


# The frozen edit set and its measurement harness (decision 717): bytes, spans, cap and scoring.

ROOT = Path(__file__).resolve().parents[2]


def _harness_module() -> Any:
    import importlib.util

    spec = importlib.util.spec_from_file_location(
        "edit712_measurement", ROOT / "scripts" / "edit712_measurement.py"
    )
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    import sys

    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def test_the_frozen_edit_set_is_the_pinned_bytes_and_binds_its_spans_and_cap() -> None:
    module = _harness_module()
    data = (ROOT / module.FROZEN_SET_PATH).read_bytes()
    assert hashlib.sha256(data).hexdigest() == module.FROZEN_SET_SHA256
    frozen = module.load_set(ROOT)
    assert (len(frozen.rows), frozen.call_cap, frozen.window) == (45, 135, "c11-edit712")
    assert sum(len(row.entities) for row in frozen.rows) == 83
    # The window the overlay opens is the set's window and its total is the set's cap.
    ledger = _compose()["claude"]["ledger"]
    assert Path(ledger["path"]).stem == frozen.window
    assert ledger["max_successful_calls"] == frozen.call_cap


def test_one_changed_byte_of_the_edit_set_is_refused(tmp_path: Path) -> None:
    module = _harness_module()
    data = bytearray((ROOT / module.FROZEN_SET_PATH).read_bytes())
    data[len(data) // 2] ^= 0x01
    target = tmp_path / module.FROZEN_SET_PATH
    target.parent.mkdir(parents=True)
    target.write_bytes(bytes(data))
    with pytest.raises(module.Edit712Error, match="differs from its pinned sha256"):
        module.load_set(tmp_path)


def _perfect(frozen: Any) -> dict[str, dict[str, list[str]]]:
    return {
        row.row_id: {"requested": [e.text for e in row.entities if e.expect_request]}
        for row in frozen.rows
    }


def test_the_717_bar_constants_are_the_user_approved_values() -> None:
    module = _harness_module()
    # Decision 717: 0 excluded or deictic items admitted, at least 90% of the entities correct.
    assert (
        module.PASS_BAR_717.max_admitted_excluded,
        module.PASS_BAR_717.min_entity_accuracy,
    ) == (0, 0.9)


def test_scoring_applies_the_717_bar_and_echoes_it() -> None:
    module = _harness_module()
    frozen = module.load_set(ROOT)
    bar = module.PASS_BAR_717
    good = module.score(frozen, _perfect(frozen), calls_used=100, bar=bar)
    assert good["passed"] is True and good["entity_accuracy"] == 1.0
    assert good["passes_717_bar"] is True and good["matches_717_bar"] is True
    assert (good["max_admitted_excluded"], good["min_entity_accuracy"]) == (0, 0.9)
    leaked = _perfect(frozen)
    leaked["E19"]["requested"].append("dog")
    bad = module.score(frozen, leaked, calls_used=100, bar=bar)
    assert bad["passed"] is False and bad["admitted_excluded"] == 1
    assert bad["passes_717_bar"] is False
    partial = _perfect(frozen)
    del partial["E01"]
    with pytest.raises(module.Edit712Error, match="every row"):
        module.score(frozen, partial, calls_used=1, bar=bar)


def test_a_softer_bar_never_reads_as_the_717_pass() -> None:  # B P2-2
    module = _harness_module()
    frozen = module.load_set(ROOT)
    leaked = _perfect(frozen)
    leaked["E19"]["requested"].append("dog")
    softer = module.PassBar(max_admitted_excluded=1, min_entity_accuracy=0.5)
    report = module.score(frozen, leaked, calls_used=100, bar=softer)
    # The softer bar passes by its own words, but the report says it is not the 717 bar.
    assert report["passed"] is True
    assert report["matches_717_bar"] is False and report["passes_717_bar"] is False
    assert (report["max_admitted_excluded"], report["min_entity_accuracy"]) == (1, 0.5)
    # Each threshold alone makes the bar differ from 717.
    for other in (module.PassBar(0, 0.5), module.PassBar(1, 0.9)):
        assert (
            module.score(frozen, _perfect(frozen), calls_used=1, bar=other)["matches_717_bar"]
            is False
        )


def test_the_pass_bar_has_no_command_line_override(tmp_path: Path) -> None:  # B P2-2
    module = _harness_module()
    outcomes = tmp_path / "outcomes.json"
    outcomes.write_text("{}", encoding="utf-8")
    for flag, value in (
        ("--max-admitted-excluded", "3"),
        ("--min-entity-accuracy", "0.5"),
        ("--calls-used", "1"),
    ):
        with pytest.raises(SystemExit) as stop:
            module.main(["score", "--root", str(ROOT), "--outcomes", str(outcomes), flag, value])
        assert stop.value.code == 2


def test_the_accuracy_bar_is_inclusive_at_its_boundary() -> None:  # B mutant M1 (>= vs >)
    module = _harness_module()
    frozen = module.load_set(ROOT)
    missed = _perfect(frozen)
    assert len(missed["E01"]["requested"]) == 1
    missed["E01"]["requested"].pop()  # one wanted entity not requested: 82 of 83 correct
    exact = module.PassBar(max_admitted_excluded=0, min_entity_accuracy=82 / 83)
    report = module.score(frozen, missed, calls_used=1, bar=exact)
    assert report["entity_accuracy"] == 82 / 83 and report["admitted_excluded"] == 0
    assert report["passed"] is True
    above = module.PassBar(max_admitted_excluded=0, min_entity_accuracy=82 / 83 + 1e-9)
    assert module.score(frozen, missed, calls_used=1, bar=above)["passed"] is False


def test_the_excluded_count_bar_is_inclusive_at_its_boundary() -> None:  # sibling of M1
    module = _harness_module()
    frozen = module.load_set(ROOT)
    leaked = _perfect(frozen)
    leaked["E19"]["requested"].append("dog")
    one = module.PassBar(max_admitted_excluded=1, min_entity_accuracy=0.9)
    assert module.score(frozen, leaked, calls_used=1, bar=one)["passed"] is True
    zero = module.PassBar(max_admitted_excluded=0, min_entity_accuracy=0.9)
    assert module.score(frozen, leaked, calls_used=1, bar=zero)["passed"] is False


def test_the_call_cap_is_inclusive_and_calls_are_a_count() -> None:  # B mutant M2 (> vs >=), P3-2
    module = _harness_module()
    frozen = module.load_set(ROOT)
    bar = module.PASS_BAR_717
    assert module.score(frozen, _perfect(frozen), calls_used=135, bar=bar)["calls_used"] == 135
    for bad in (136, 0, -1, True, 1.5):
        with pytest.raises(module.Edit712Error, match=r"calls_used|more calls than the window cap"):
            module.score(frozen, _perfect(frozen), calls_used=bad, bar=bar)


def test_requested_keywords_the_set_does_not_label_are_reported() -> None:  # B P3-1
    module = _harness_module()
    frozen = module.load_set(ROOT)
    outcomes = _perfect(frozen)
    outcomes["E02"]["requested"] += ["hallucinated keyword", "another one"]
    report = module.score(frozen, outcomes, calls_used=1, bar=module.PASS_BAR_717)
    assert report["unlabelled_requested"] == [
        {"row": "E02", "keyword": "another one"},
        {"row": "E02", "keyword": "hallucinated keyword"},
    ]
    clean = module.score(frozen, _perfect(frozen), calls_used=1, bar=module.PASS_BAR_717)
    assert clean["unlabelled_requested"] == []


def test_calls_used_comes_from_the_window_ledger_and_a_repair_counts(tmp_path: Path) -> None:
    module = _harness_module()
    store = claude_ledger(tmp_path)
    first = reserve(store, "edit-job-1", "planner")
    store.dispatch(first)
    store.settle(first, "succeeded")
    reserve(store, "edit-job-1-repair", "planner")  # the planner repair is its own call
    reserve(store, "edit-job-1-reader", "audit")
    path = store._path
    assert module.ledger_calls_used(path, claude_settings().ledger) == 3
    path.unlink()
    # A missing ledger is not a valid zero (agy call 5, P2): it is refused and nothing is created.
    with pytest.raises(module.Edit712Error, match="ledger file does not exist"):
        module.ledger_calls_used(path, claude_settings().ledger)
    assert not path.exists()


# Delta fix round (agy call 5): every input the report depends on is refused, never defaulted.

WINDOW_LEDGER = "runs/c11-edit712.sqlite3"


def _window_store(root: Path, calls: int) -> Any:
    """A real ledger file named for the edit window, holding ``calls`` settled reservations."""

    from image_correction.claude_call_ledger import ClaudeCallLedger

    configured = claude_settings().ledger.model_dump()
    configured.update(
        path=WINDOW_LEDGER,
        max_successful_calls=5,
        role_limits={"planner": 5, "audit": 5, "verification": 5, "reader": 0},
    )
    ledger_settings = claude_settings(ledger=configured).ledger
    store = ClaudeCallLedger(claude_paths(root), ledger_settings)
    for index in range(calls):
        call = reserve(store, f"edit-job-{index}", "planner")
        store.dispatch(call)
        store.settle(call, "succeeded")
    return ledger_settings


def _scoring_root(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, ledger_settings: Any) -> Path:
    """A tmp root holding the frozen set; the profile loader is a labelled double that serves the
    ledger settings (the ledger file and the scoring are real)."""

    from types import SimpleNamespace

    module = _harness_module()
    target = tmp_path / module.FROZEN_SET_PATH
    target.parent.mkdir(parents=True)
    target.write_bytes((ROOT / module.FROZEN_SET_PATH).read_bytes())
    claude = SimpleNamespace(ledger=ledger_settings)
    monkeypatch.setattr(
        "image_correction.config.load_runtime_settings",
        lambda profile, root: SimpleNamespace(settings=SimpleNamespace(claude=claude)),
    )
    return tmp_path


def _score_args(root: Path, outcomes: Path) -> list[str]:
    return [
        "score",
        "--root",
        str(root),
        "--outcomes",
        str(outcomes),
        "--runtime-profile",
        "configs/profile-double.yaml",
    ]


def _write_outcomes(path: Path, outcomes: Any) -> Path:
    path.write_text(json.dumps(outcomes), encoding="utf-8")
    return path


def test_main_score_passes_and_echoes_ledger_window_and_frozen_sha(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    module = _harness_module()
    root = _scoring_root(tmp_path, monkeypatch, _window_store(tmp_path, 3))
    outcomes = _write_outcomes(tmp_path / "o.json", _perfect(module.load_set(ROOT)))
    assert module.main(_score_args(root, outcomes)) == 0
    report = json.loads(capsys.readouterr().out)
    assert report["calls_used"] == 3 and report["passes_717_bar"] is True
    assert report["ledger_path"] == WINDOW_LEDGER and report["window"] == "c11-edit712"
    assert report["frozen_set_sha256"] == module.FROZEN_SET_SHA256
    assert report["frozen_set_pinned"] is True


def test_main_score_exits_one_when_the_bar_is_missed(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    module = _harness_module()
    root = _scoring_root(tmp_path, monkeypatch, _window_store(tmp_path, 3))
    leaked = _perfect(module.load_set(ROOT))
    leaked["E19"]["requested"].append("dog")
    assert module.main(_score_args(root, _write_outcomes(tmp_path / "o.json", leaked))) == 1
    assert json.loads(capsys.readouterr().out)["passes_717_bar"] is False


def test_main_score_refuses_a_missing_window_ledger(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    module = _harness_module()
    ledger_settings = _window_store(tmp_path, 3)
    root = _scoring_root(tmp_path, monkeypatch, ledger_settings)
    (tmp_path / WINDOW_LEDGER).unlink()
    outcomes = _write_outcomes(tmp_path / "o.json", _perfect(module.load_set(ROOT)))
    assert module.main(_score_args(root, outcomes)) == 3
    captured = capsys.readouterr()
    assert captured.out == "" and "ledger file does not exist" in captured.err


def test_main_score_refuses_an_empty_window_ledger(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    module = _harness_module()
    root = _scoring_root(tmp_path, monkeypatch, _window_store(tmp_path, 0))
    assert (tmp_path / WINDOW_LEDGER).is_file()
    outcomes = _write_outcomes(tmp_path / "o.json", _perfect(module.load_set(ROOT)))
    assert module.main(_score_args(root, outcomes)) == 3
    captured = capsys.readouterr()
    assert captured.out == "" and "at least 1" in captured.err


@pytest.mark.parametrize(
    "bad",
    ["not json {", [], {"E01": {"requested": "dog"}}],
    ids=["not_json", "not_an_object", "partial_and_string"],
)
def test_main_score_refuses_a_malformed_outcomes_file(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    bad: Any,
) -> None:
    module = _harness_module()
    root = _scoring_root(tmp_path, monkeypatch, _window_store(tmp_path, 3))
    target = tmp_path / "o.json"
    target.write_text(bad if isinstance(bad, str) else json.dumps(bad), encoding="utf-8")
    assert module.main(_score_args(root, target)) == 3
    assert capsys.readouterr().out == ""
    missing = module.main(_score_args(root, tmp_path / "absent.json"))
    assert missing == 3 and "outcomes file" in capsys.readouterr().err


def test_main_score_needs_the_outcomes_and_the_runtime_profile(tmp_path: Path) -> None:
    module = _harness_module()
    for argv in (["score", "--root", str(ROOT)], ["score", "--root", str(ROOT), "--outcomes", "x"]):
        with pytest.raises(SystemExit) as stop:
            module.main(argv)
        assert stop.value.code == 2


def test_window_ledger_is_the_sets_own_window_inside_the_root() -> None:
    from image_correction.claude_settings import ClaudeLedgerSettings

    module = _harness_module()
    frozen = module.load_set(ROOT)
    overlay_ledger = ClaudeLedgerSettings.model_validate(_compose()["claude"]["ledger"])
    from types import SimpleNamespace

    claude = SimpleNamespace(ledger=overlay_ledger)
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(
            "image_correction.config.load_runtime_settings",
            lambda profile, root: SimpleNamespace(settings=SimpleNamespace(claude=claude)),
        )
        path, ledger = module._window_ledger(ROOT.resolve(), Path("p.yaml"), frozen)
        assert path.stem == "c11-edit712" and path.is_relative_to(ROOT.resolve())
        assert ledger is overlay_ledger
        other = replace(frozen, window="another-window")
        with pytest.raises(module.Edit712Error, match="not the inside window another-window"):
            module._window_ledger(ROOT.resolve(), Path("p.yaml"), other)
        outside = SimpleNamespace(
            ledger=overlay_ledger.model_copy(update={"path": "../x/c11-edit712.sqlite3"})
        )
        patch.setattr(
            "image_correction.config.load_runtime_settings",
            lambda profile, root: SimpleNamespace(settings=SimpleNamespace(claude=outside)),
        )
        with pytest.raises(module.Edit712Error, match="not the inside window"):
            module._window_ledger(ROOT.resolve(), Path("p.yaml"), frozen)
        patch.setattr(
            "image_correction.config.load_runtime_settings",
            lambda profile, root: SimpleNamespace(settings=SimpleNamespace(claude=None)),
        )
        with pytest.raises(module.Edit712Error, match="no claude block"):
            module._window_ledger(ROOT.resolve(), Path("p.yaml"), frozen)


@pytest.mark.parametrize(
    "entry",
    [{}, {"requested": "dog"}, {"requested": None}, {"requested": ["dog", 3]}, None, ["dog"]],
    ids=["missing_key", "bare_string", "null", "non_string_item", "entry_null", "entry_list"],
)
def test_a_missing_or_mistyped_requested_field_is_refused(entry: Any) -> None:
    module = _harness_module()
    frozen = module.load_set(ROOT)
    outcomes: dict[str, Any] = _perfect(frozen)
    outcomes["E19"] = entry
    with pytest.raises(module.Edit712Error, match="E19: the outcome needs a 'requested' list"):
        module.score(frozen, outcomes, calls_used=1, bar=module.PASS_BAR_717)


def test_outcomes_that_are_not_an_object_are_refused() -> None:
    module = _harness_module()
    frozen = module.load_set(ROOT)
    with pytest.raises(module.Edit712Error, match="every row"):
        module.score(frozen, [], calls_used=1, bar=module.PASS_BAR_717)


def test_the_report_echoes_the_frozen_sha_and_window_and_flags_an_unpinned_set() -> None:
    module = _harness_module()
    frozen = module.load_set(ROOT)
    report = module.score(frozen, _perfect(frozen), calls_used=1, bar=module.PASS_BAR_717)
    assert (
        report["frozen_set_sha256"] == module.FROZEN_SET_SHA256
        and report["window"] == "c11-edit712"
    )
    assert report["frozen_set_pinned"] is True
    # The same rows parsed from other bytes are a valid set but never the 717 set.
    data = (ROOT / module.FROZEN_SET_PATH).read_bytes() + b"\n"
    unpinned = module.parse_set(data)
    other = module.score(unpinned, _perfect(unpinned), calls_used=1, bar=module.PASS_BAR_717)
    assert other["frozen_set_pinned"] is False and other["passed"] is True
    assert other["passes_717_bar"] is False


def test_an_empty_window_name_or_row_that_is_not_an_object_is_refused() -> None:
    module = _harness_module()
    document = json.loads((ROOT / module.FROZEN_SET_PATH).read_text(encoding="utf-8"))
    for key, value, message in (
        ("window", "", "no call cap and window"),
        ("rows", [*document["rows"], 5], "a row is an object"),
    ):
        changed = dict(document, **{key: value})
        with pytest.raises(module.Edit712Error, match=message):
            module.parse_set(json.dumps(changed).encode("utf-8"))
