# ruff: noqa: RUF001
# Exact multilingual and confusable fixture text is intentional.
"""R-260 / R-070: the planner's clarification in the ledger, wire, merged plan and stored record.

Contract, wire and refusal tests only; the gate, runtime and receipt behaviour is in
``test_clarification_flow.py``. A question is advisory model output: it never changes the
ledger status, coverage or any requirement, and every malformed form is refused whole.
"""
# The fixtures carry verbatim multilingual text and invisible separators on purpose.

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest
from pydantic import ValidationError
from test_candidate_coordinator import job_store, queue_candidate
from test_merged_vlm_contract import reply_for, request
from test_planner_contract_v3 import VASE, VASE_ITEMS, build, env, wire

from image_correction.automatic_review import (
    CLARIFICATION_MEDIA_TYPE,
    CLARIFICATION_SCHEMA,
    AutomaticReviewError,
    read_clarification,
    write_clarification,
)
from image_correction.correction_jobs import CorrectionArtifactKind
from image_correction.deliverable_label import (
    REASON_INTERPRETATION_UNCONFIRMED,
    REASON_REQUEST_AMBIGUOUS,
)
from image_correction.gemini_flash_lite_planner import _provider_response_json_schema
from image_correction.merged_vlm_contract import (
    MergedReplyError,
    project_merged_reply_schema,
    validate_merged_payload,
)
from image_correction.planner_wire_schema import (
    excerpt_character_pattern,
    project_requirement_planner_wire_schema,
)
from image_correction.requirement_ledger import (
    CLARIFICATION_CLEAR,
    CLARIFICATION_NONE,
    CLARIFICATION_USABLE,
    ExtractionMethod,
    PlannerClarification,
    RequirementLedger,
    RequirementPlannerPayload,
    ledger_from_planner_payload,
    question_text_is_safe,
    raw_selector_baseline,
)
from image_correction.requirement_planner import _PLANNER_SYSTEM_TEXT, PLANNER_PROMPT_REVISION

QUESTION = "Lighting, colour or style?"
ENTITY = {"segment": 0, "excerpt": "bé", "kind": "entity"}


def with_clarification(interpretation: str = "usable", question: str = QUESTION) -> dict[str, Any]:
    body = wire(VASE_ITEMS)
    body["clarification"] = {"interpretation": interpretation, "question": question}
    return body


def ledger(body: dict[str, Any]):  # type: ignore[no-untyped-def]
    return ledger_from_planner_payload(
        edit_instruction=False,
        original=env(VASE),
        enhanced=None,
        payload=RequirementPlannerPayload.model_validate(body),
        extraction_method=ExtractionMethod.LOCAL,
        provider_id="qwen-requirement-planner",
        attempts=(),
        order_verdicts=None,
    )


@pytest.mark.parametrize("interpretation", [CLARIFICATION_USABLE, CLARIFICATION_NONE])
def test_a_payload_carries_the_question_into_the_ledger(interpretation: str) -> None:
    built = ledger(with_clarification(interpretation))
    assert built.clarification == PlannerClarification(
        interpretation=interpretation,  # type: ignore[arg-type]
        question=QUESTION,
    )


def test_the_question_changes_neither_the_status_nor_the_requirements() -> None:
    plain, asked = build(VASE, VASE_ITEMS), ledger(with_clarification())
    assert (asked.status, asked.coverage_verdict) == (plain.status, plain.coverage_verdict)
    assert asked.requirements == plain.requirements


def test_an_absent_question_keeps_the_ledger_bytes_and_digest() -> None:
    plain = build(VASE, VASE_ITEMS)
    assert plain.clarification is None
    assert "clarification" not in plain.model_dump(mode="json")
    assert "clarification" not in json.loads(plain.model_dump_json())


def test_a_present_question_is_part_of_the_ledger_digest() -> None:
    assert ledger(with_clarification()).sha256 != build(VASE, VASE_ITEMS).sha256


@pytest.mark.parametrize(
    "clarification",
    [
        {"interpretation": "usable"},
        {"question": QUESTION},
        {"interpretation": "maybe", "question": QUESTION},
        {"interpretation": "Usable", "question": QUESTION},
        {"interpretation": "usable", "question": ""},
        {"interpretation": "usable", "question": " "},
        {"interpretation": "usable", "question": "a\nb"},
        {"interpretation": "usable", "question": "a\tb"},
        {"interpretation": "usable", "question": "a b"},
        {"interpretation": "usable", "question": "‮evil"},
        {"interpretation": "usable", "question": "a\ud800b"},
        {"interpretation": "usable", "question": "x" * 4097},
        {"interpretation": "usable", "question": 7},
        {"interpretation": "usable", "question": QUESTION, "extra": 1},
        {"interpretation": None, "question": QUESTION},
        None,
        "usable",
        [],
    ],
)
def test_a_malformed_clarification_refuses_the_whole_payload(clarification: object) -> None:
    body = wire(VASE_ITEMS)
    body["clarification"] = clarification
    if clarification is None:
        # An explicit null is the same as omitting the optional key.
        assert RequirementPlannerPayload.model_validate(body).clarification is None
        return
    with pytest.raises(ValidationError):
        RequirementPlannerPayload.model_validate(body)


def test_a_version_two_payload_cannot_carry_a_clarification() -> None:
    body = {
        "contract_version": "2",
        "requirements": [ENTITY],
        "clarification": {"interpretation": "usable", "question": QUESTION},
    }
    with pytest.raises(ValidationError, match="planner_binding_version"):
        RequirementPlannerPayload.model_validate(body)
    del body["clarification"]
    assert RequirementPlannerPayload.model_validate(body).clarification is None


@pytest.mark.parametrize(
    ("text", "safe"),
    [
        (QUESTION, True),
        ("Où faut-il le placer ?", True),
        ("Bạn muốn đặt nó ở đâu?", True),
        ("你想把它放在哪里？", True),
        ("", False),
        ("   ", False),
        ("​", False),
        ("a\r", False),
        ("a\x00", False),
        ("a‪b", False),
        ("a⁦b", False),
        ("a\U000e0041b", False),
        ("a\ud800", False),
    ],
)
def test_the_question_text_check_admits_only_one_visible_line(text: str, safe: bool) -> None:
    assert question_text_is_safe(text) is safe


def test_the_wire_schema_admits_the_optional_closed_clarification_object() -> None:
    schema = project_requirement_planner_wire_schema([0], excerpt_character_pattern(["red car"]))
    assert "clarification" not in schema["required"]
    block = schema["properties"]["clarification"]
    assert block["type"] == "object" and block["additionalProperties"] is False
    assert block["required"] == ["interpretation", "question"]
    assert block["properties"]["interpretation"]["enum"] == ["clear", "usable", "none"]
    assert block["properties"]["question"]["type"] == "string"


def test_the_merged_plan_accepts_a_clarification_and_refuses_a_bad_one() -> None:
    req = request(plan_required=True)
    base = reply_for(req)

    def plan_with(clarification: object) -> dict[str, Any]:
        payload = json.loads(json.dumps(base))
        payload["plan"] = {
            "requirements": [{**ENTITY, "atomic": True}],
            "coverage_complete": True,
            "non_visual": [{"segment": 0, "excerpt": "Cho"}],
            "source_selectors": [],
            "clarification": clarification,
        }
        return payload

    good = {"interpretation": "usable", "question": QUESTION}
    plan = validate_merged_payload(plan_with(good), req, reply_sha256="0" * 64).plan
    assert plan is not None and plan.clarification == PlannerClarification(**good)
    for bad in (
        {"interpretation": "maybe", "question": QUESTION},
        {"interpretation": "none", "question": ""},
        {"interpretation": "none"},
        "none",
    ):
        with pytest.raises(MergedReplyError) as caught:
            validate_merged_payload(plan_with(bad), req, reply_sha256="0" * 64)
        assert caught.value.code == "plan_invalid"


def test_the_gemini_projection_keeps_the_optional_clarification_property() -> None:
    schema = _provider_response_json_schema()
    assert "clarification" in schema["properties"]
    assert "clarification" not in schema.get("required", [])
    assert schema["properties"]["clarification"] == {"$ref": "#/$defs/PlannerClarification"}
    assert set(schema["$defs"]["PlannerClarification"]["properties"]) == {
        "interpretation",
        "question",
    }
    assert schema["$defs"]["PlannerClarification"]["properties"]["interpretation"]["enum"] == [
        "clear",
        "usable",
        "none",
    ]


def test_the_two_terminal_tokens_are_the_planned_wire_strings() -> None:
    assert REASON_REQUEST_AMBIGUOUS == "request_ambiguous"
    assert REASON_INTERPRETATION_UNCONFIRMED == "interpretation_unconfirmed"


def test_the_prompt_text_asks_for_a_question_only_when_truly_unclear() -> None:
    prompt = (Path(__file__).resolve().parents[2] / "prompts/vlm/requirement-planner.md").read_text(
        encoding="utf-8"
    )
    assert PLANNER_PROMPT_REVISION == "REQUIREMENT_LEDGER_V53"
    assert "## V35 (wire v15)" in prompt.splitlines()
    assert (
        "Clarification (prompt language): clear if unambiguous (or omit), "
        "usable if best reading works, none if unexecutable."
    ) in _PLANNER_SYSTEM_TEXT


def seeded(project_tmp: Path, job_id: str = "clar-job"):  # type: ignore[no-untyped-def]
    store = job_store(project_tmp)
    job = queue_candidate(store, job_id, "sdxl", candidate_review_mode="automatic")
    return store, job


@pytest.mark.parametrize("interpretation", [CLARIFICATION_USABLE, CLARIFICATION_NONE])
def test_a_stored_question_round_trips_with_its_wire_version(
    project_tmp: Path, interpretation: str
) -> None:
    store, job = seeded(project_tmp)
    assert read_clarification(store, job.job_id) is None
    write_clarification(store, job.job_id, interpretation=interpretation, question=QUESTION)
    assert read_clarification(store, job.job_id) == {
        "schema_version": "1",
        "interpretation": interpretation,
        "question": QUESTION,
    }
    (record,) = [
        item
        for item in store.artifacts_for_job(job.job_id)
        if item.kind is CorrectionArtifactKind.CLARIFICATION
    ]
    assert record.media_type == CLARIFICATION_MEDIA_TYPE
    assert json.loads(store.read_artifact(record.artifact_id))["schema"] == CLARIFICATION_SCHEMA


@pytest.mark.parametrize(
    ("interpretation", "question"),
    [("maybe", QUESTION), ("usable", ""), ("none", "a\nb"), ("", QUESTION), ("USABLE", QUESTION)],
)
def test_writing_an_invalid_question_is_refused_and_stores_nothing(
    project_tmp: Path, interpretation: str, question: str
) -> None:
    store, job = seeded(project_tmp)
    with pytest.raises(AutomaticReviewError):
        write_clarification(store, job.job_id, interpretation=interpretation, question=question)
    assert read_clarification(store, job.job_id) is None


@pytest.mark.parametrize(
    "document",
    [
        {"schema": "other", "schema_version": "1", "interpretation": "none", "question": QUESTION},
        {"schema": CLARIFICATION_SCHEMA, "schema_version": "2", "interpretation": "none"},
        {"schema": CLARIFICATION_SCHEMA, "schema_version": "1", "job_id": "someone-else"},
        {
            "schema": CLARIFICATION_SCHEMA,
            "schema_version": "1",
            "job_id": "clar-job",
            "interpretation": "maybe",
            "question": QUESTION,
        },
        {
            "schema": CLARIFICATION_SCHEMA,
            "schema_version": "1",
            "job_id": "clar-job",
            "interpretation": "none",
            "question": "a\nb",
        },
        {
            "schema": CLARIFICATION_SCHEMA,
            "schema_version": "1",
            "job_id": "clar-job",
            "interpretation": "none",
            "question": 3,
        },
    ],
)
def test_a_forged_or_foreign_record_reads_as_no_question(
    project_tmp: Path, document: dict[str, object]
) -> None:
    store, job = seeded(project_tmp)
    store.add_artifact(
        job.job_id,
        CorrectionArtifactKind.CLARIFICATION,
        CLARIFICATION_MEDIA_TYPE,
        json.dumps(document).encode(),
    )
    assert read_clarification(store, job.job_id) is None


def test_an_oversize_or_unparseable_record_reads_as_no_question(project_tmp: Path) -> None:
    for index, data in enumerate((b"not json", b"[]", b"{" * 5000, b" " * 40_000)):
        store, job = seeded(project_tmp, f"clar-bad-{index}")
        store.add_artifact(
            job.job_id, CorrectionArtifactKind.CLARIFICATION, CLARIFICATION_MEDIA_TYPE, data
        )
        assert read_clarification(store, job.job_id) is None


def test_clear_clarification_normalises_to_none_and_matches_omitted_ledger_digest(
    project_tmp: Path,
) -> None:
    plain_payload = RequirementPlannerPayload.model_validate(wire(VASE_ITEMS))
    clear_payload = RequirementPlannerPayload.model_validate(
        with_clarification(CLARIFICATION_CLEAR)
    )
    assert clear_payload.clarification is None
    assert clear_payload == plain_payload

    plain_ledger = build(VASE, VASE_ITEMS)
    clear_ledger = ledger(with_clarification(CLARIFICATION_CLEAR, "No clarification needed."))
    assert clear_ledger.clarification is None
    assert clear_ledger.sha256 == plain_ledger.sha256

    direct = RequirementLedger.model_validate(
        {
            **plain_ledger.model_dump(mode="json"),
            "clarification": {"interpretation": CLARIFICATION_CLEAR, "question": QUESTION},
        }
    )
    assert direct.clarification is None

    v2 = {
        "contract_version": "2",
        "requirements": [ENTITY],
        "clarification": {"interpretation": CLARIFICATION_CLEAR, "question": QUESTION},
    }
    with pytest.raises(ValidationError, match="planner_binding_version"):
        RequirementPlannerPayload.model_validate(v2)

    req = request(plan_required=True)
    merged_schema = project_merged_reply_schema(req)
    assert merged_schema["properties"]["plan"]["properties"]["clarification"]["properties"][
        "interpretation"
    ] == {"type": "string", "enum": ["clear", "usable", "none"]}
    base = reply_for(req)
    base["plan"] = {
        "requirements": [{**ENTITY, "atomic": True}],
        "coverage_complete": True,
        "non_visual": [{"segment": 0, "excerpt": "Cho"}],
        "source_selectors": [],
        "clarification": {"interpretation": CLARIFICATION_CLEAR, "question": QUESTION},
    }
    parsed_merged = validate_merged_payload(base, req, reply_sha256="0" * 64)
    assert parsed_merged.plan is not None and parsed_merged.plan.clarification is None

    raw_v16 = {
        "contract_version": "6",
        "stage": "requirement_planning",
        "coverage_complete": True,
        "non_visual": [],
        "source_selectors": [],
        "requirements": [
            {
                "segment": 0,
                "excerpt": "vase",
                "kind": "entity",
                "change_kind": "object_add",
                "atomic": True,
                "role": "final",
                "left_context": "a ",
                "right_context": "",
            }
        ],
    }
    raw_v16_clear = {
        **raw_v16,
        "clarification": {"interpretation": CLARIFICATION_CLEAR, "question": "Clear."},
    }
    assert raw_selector_baseline(env(VASE), raw_v16_clear) == raw_selector_baseline(
        env(VASE), raw_v16
    )

    store, job = seeded(project_tmp, "clar-clear-refused")
    with pytest.raises(AutomaticReviewError):
        write_clarification(
            store, job.job_id, interpretation=CLARIFICATION_CLEAR, question=QUESTION
        )
    store.add_artifact(
        job.job_id,
        CorrectionArtifactKind.CLARIFICATION,
        CLARIFICATION_MEDIA_TYPE,
        json.dumps(
            {
                "schema": CLARIFICATION_SCHEMA,
                "schema_version": "1",
                "job_id": job.job_id,
                "interpretation": CLARIFICATION_CLEAR,
                "question": QUESTION,
            }
        ).encode(),
    )
    assert read_clarification(store, job.job_id) is None
