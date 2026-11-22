"""The pre-registered requested_edit probe (F-REMOVAL): fixture, scorer and refusal to run.

CPU only. The live run itself is ``not_run``; these tests pin the pre-registration (prompt list,
expected flags, pass rule) and the scorer on labelled synthetic runner output.
"""

from __future__ import annotations

import copy
import importlib.util
import json
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest

from image_correction.prompt_segments import segment_prompt
from image_correction.prompts import PromptFormat, PromptRole, build_prompt_envelope

ROOT = Path(__file__).resolve().parents[2]
SCRIPT = ROOT / "scripts" / "removal_flag_probe.py"
FIXTURE = ROOT / "tests" / "fixtures" / "removal_flag_probe_v1.json"


def load_script() -> ModuleType:
    spec = importlib.util.spec_from_file_location("removal_flag_probe_under_test", SCRIPT)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


probe = load_script()


def document() -> dict[str, Any]:
    return json.loads(FIXTURE.read_text(encoding="utf-8"))


def run_for(
    doc: dict[str, Any], flagged: dict[str, list[str]], *, extra_negative: bool = False
) -> dict[str, Any]:
    """Synthetic runner output: the listed spans of each case come back as flagged negatives."""

    cases = []
    for case in doc["cases"]:
        prompt = case["prompt"]
        rows = []
        for text in flagged.get(case["id"], []):
            start = prompt.index(text)
            rows.append(
                {
                    "kind": "negative",
                    "start": start,
                    "end": start + len(text),
                    "requested_edit": True,
                }
            )
        if extra_negative:
            rows.append({"kind": "negative", "start": 0, "end": 1})
        cases.append({"id": case["id"], "ledger_status": "complete", "requirements": rows})
    return {"schema": "planner-run-wp13-v1", "cases": cases}


def expected(doc: dict[str, Any]) -> dict[str, list[str]]:
    return {case["id"]: case["flag_spans"] for case in doc["cases"] if case["flag_spans"]}


def test_the_fixture_is_valid_and_covers_three_languages_and_every_category() -> None:
    counts = probe.check_fixture(document(), minimum_cases=30)
    assert counts["language"] == {"en": 10, "vi": 10, "ja": 10}
    assert set(counts["category"]) == set(document()["probe"]["categories"])
    assert sum(counts["language"].values()) >= 30


def test_every_probe_prompt_is_one_segment() -> None:
    # Commas keep a prompt in one segment, so a case never splits a flag span across segments.
    for case in document()["cases"]:
        envelope = build_prompt_envelope(
            prompt_id=case["id"],
            role=PromptRole.ORIGINAL,
            raw_content=case["prompt"],
            declared_format=PromptFormat(case["format"]),
        )
        assert len(segment_prompt(envelope)) == 1, case["id"]


def test_the_fixture_expects_no_flag_for_a_plain_no_x_and_a_prohibition() -> None:
    for case in document()["cases"]:
        if case["category"] in {"plain_absence", "prohibition", "double_negation"}:
            assert case["flag_spans"] == []


@pytest.mark.parametrize(
    "change",
    [
        lambda doc: doc.update(schema="other"),
        lambda doc: doc["cases"].pop(),
        lambda doc: doc["cases"][0].update(flag_spans=["not in the prompt"]),
        lambda doc: doc["cases"][1].update(id=doc["cases"][0]["id"]),
        lambda doc: doc["probe"]["pass_rule"].update(max_false_flags="0"),
    ],
)
def test_check_refuses_a_malformed_fixture(change: Any) -> None:
    doc = copy.deepcopy(document())
    change(doc)
    with pytest.raises(probe.ProbeError):
        probe.check_fixture(doc, minimum_cases=30)


def test_a_run_that_flags_exactly_the_expected_spans_passes() -> None:
    doc = document()
    result = probe.score_run(doc, run_for(doc, expected(doc)), minimum_cases=30)
    assert result["passed"] and result["false_flags"] == []
    assert set(result["recall_by_language"].values()) == {1.0}


def test_a_flag_on_a_plain_no_x_is_a_false_flag_and_fails_the_probe() -> None:
    doc = document()
    flagged = {**expected(doc), "en-05": ["no hat"]}
    result = probe.score_run(doc, run_for(doc, flagged), minimum_cases=30)
    assert not result["passed"]
    assert [item["id"] for item in result["false_flags"]] == ["en-05"]


def test_an_unflagged_negative_beside_an_order_is_not_a_false_flag() -> None:
    doc = document()
    result = probe.score_run(
        doc, run_for(doc, expected(doc), extra_negative=True), minimum_cases=30
    )
    assert result["passed"] and result["false_flags"] == []


def test_missing_flags_below_the_recall_floor_fail_the_probe() -> None:
    doc = document()
    ordered = {key: value for key, value in expected(doc).items() if not key.startswith("vi-")}
    result = probe.score_run(doc, run_for(doc, ordered), minimum_cases=30)
    assert not result["passed"] and result["recall_by_language"]["vi"] == 0.0
    assert result["recall_by_language"]["en"] == 1.0


def test_a_run_that_does_not_cover_the_fixture_cases_is_refused() -> None:
    doc = document()
    short = run_for(doc, expected(doc))
    short["cases"].pop()
    with pytest.raises(probe.ProbeError):
        probe.score_run(doc, short, minimum_cases=30)


def test_missing_positive_evidence_cannot_pass_by_empty_recall() -> None:
    doc = document()
    for case in doc["cases"]:
        if case["language"] == "en":
            case["flag_spans"] = []
    with pytest.raises(probe.ProbeError) as error:
        probe.score_run(doc, run_for(doc, expected(doc)), minimum_cases=30)
    assert str(error.value) == "recall_evidence_missing"


def test_the_live_run_refuses_without_the_explicit_live_confirmation(
    capsys: pytest.CaptureFixture[str],
) -> None:
    code = probe.main(
        [
            "--minimum-cases",
            "30",
            "run",
            "--config",
            "configs/evaluation/wp13-removal.local.yaml",
            "--label",
            "removal",
            "--output-root",
            "runs/removal-flag-probe",
            "--preflight-profile",
            "configs/preflight/none.yaml",
            "--gpu-memory-tolerance-mib",
            "256",
        ]
    )
    assert code == 2
    assert "live probe not run" in capsys.readouterr().err
    assert not (ROOT / "runs" / "removal-flag-probe").exists()
