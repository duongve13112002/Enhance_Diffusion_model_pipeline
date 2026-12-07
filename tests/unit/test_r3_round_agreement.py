"""CPU tests for the round wiring of the judge-versus-user agreement (decision 483, G14).

The judge rows, the user labels and the run records are small synthetic files: nothing here calls a
model. The statistics are the A0 ``agreement.compare`` (tested in ``test_r3_a0_scripts``);
these tests prove the wiring: the rubric made from the registered sets, the relation copied from the
runs' records, the refusal of a missing label, and the option-B rule.

Fail-closed allowlist invariant: a report is written only when (a) every judged job states exactly
one verifier relation and scope, equal to the expected one, (b) the user answered every requirement
and the quality question of every judged image, and (c) the rubric, labels and judge file all carry
the digest the operator named. Every other input is a closed refusal and writes no report.
"""

from __future__ import annotations

import hashlib
import importlib.util
import json
import sys
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from image_correction.judging_evidence import PART_A_LABEL_SCHEMA, part_a_display_digest
from image_correction.round_agreement import (
    REQUIREMENTS_SCHEMA,
    RoundAgreementError,
    SetImage,
    build_round_rubric,
    check_relation,
    option_b_required,
    parse_requirements,
    verifier_relations,
)

_REPOSITORY = Path(__file__).resolve().parents[2]
_SCRIPT = _REPOSITORY / "scripts" / "r3_e2e" / "round_agreement.py"


def _load() -> ModuleType:
    name = "r3_round_agreement_under_test"
    spec = importlib.util.spec_from_file_location(name, _SCRIPT)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


script = _load()

BASE: dict[str, Any] = {
    "judge_protocol": {"question_template": "Does it satisfy {requirement}?"},
    "answer_values": ["pass", "fail", "unsure"],
    "decision_rules": {"intent_met": "all pass"},
}
IMAGE = b"\x89PNG\r\n\x1a\nimage"
IMAGE_SHA = hashlib.sha256(IMAGE).hexdigest()
CASES = {"gen": ["g-1", "g-2", "g-3"], "edit": ["e-1", "e-2", "e-3"]}
RELATION = {
    "record": {"verification": {"relation": "same_model", "independence_scope": "trust_all"}}
}


def _bytes(document: Any) -> bytes:
    return json.dumps(document, ensure_ascii=False).encode("utf-8")


def _requirements(expected: dict[str, list[str]] | None = None) -> dict[str, Any]:
    return {
        "schema": REQUIREMENTS_SCHEMA,
        "sets": {
            key: {case_id: [f"{case_id} shows the subject"] for case_id in ids}
            for key, ids in (expected or CASES).items()
        },
    }


# --- requirements -----------------------------------------------------------------------------


def test_requirements_cover_exactly_the_expected_sets_and_cases() -> None:
    parsed = parse_requirements(_bytes(_requirements()), CASES)
    assert parsed["gen"]["g-1"] == ("g-1 shows the subject",)


@pytest.mark.parametrize(
    ("mutate", "code"),
    [
        (lambda d: d.update(schema="x"), "requirements_schema_unsupported"),
        (lambda d: d.update(extra=1), "requirements_keys_invalid"),
        (lambda d: d["sets"].pop("edit"), "requirements_sets_differ"),
        (lambda d: d["sets"].update(other={}), "requirements_sets_differ"),
        (lambda d: d["sets"]["gen"].pop("g-1"), "requirements_cases_differ"),
        (lambda d: d["sets"]["gen"].update({"g-9": ["x"]}), "requirements_cases_differ"),
        (lambda d: d["sets"]["gen"].update({"g-1": []}), "requirements_list_invalid"),
        (lambda d: d["sets"]["gen"].update({"g-1": [" "]}), "requirements_list_invalid"),
        (lambda d: d["sets"]["gen"].update({"g-1": ["a", "a"]}), "requirements_list_invalid"),
        (lambda d: d["sets"]["gen"].update({"g-1": [3]}), "requirements_list_invalid"),
        (lambda d: d["sets"]["gen"].update({"g-1": "text"}), "requirements_list_invalid"),
        (lambda d: d["sets"]["gen"].update({"g-1": ["x" * 600]}), "requirements_list_invalid"),
        (lambda d: d["sets"].update(gen=[]), "requirements_set_invalid"),
    ],
)
def test_requirements_refuse_each_malformed_shape(mutate: Any, code: str) -> None:
    document = _requirements()
    mutate(document)
    with pytest.raises(RoundAgreementError) as error:
        parse_requirements(_bytes(document), CASES)
    assert error.value.code == code


@pytest.mark.parametrize(
    ("data", "code"),
    [
        (b"\xff", "requirements_not_utf8"),
        (b"{", "requirements_not_json"),
        (b'{"schema": NaN}', "requirements_not_json"),
        pytest.param(b"[" * 65 + b"]" * 65, "requirements_not_json", id="too-deep"),
        (b'{"a": 1, "a": 2}', "requirements_duplicate_key"),
        (b"[]", "requirements_keys_invalid"),
    ],
)
def test_requirements_refuse_bad_bytes(data: bytes, code: str) -> None:
    with pytest.raises(RoundAgreementError) as error:
        parse_requirements(data, CASES)
    assert error.value.code == code


# --- rubric -----------------------------------------------------------------------------------


def test_the_rubric_copies_the_protocol_and_lists_jobs_without_an_image() -> None:
    images = {
        "gen": [SetImage("g-1", "p1", "runs/g/g-1/d.png"), SetImage("g-2", "p2", None)],
    }
    requirements = {"gen": {"g-1": ("r a", "r b"), "g-2": ("r c",)}}
    rubric, without = build_round_rubric(BASE, images, requirements)
    assert without == ["gen:g-2"]
    assert rubric["images"] == [
        {"image_id": "gen:g-1", "path": "runs/g/g-1/d.png", "case": "gen:g-1"}
    ]
    assert rubric["cases"] == {"gen:g-1": {"prompt": "p1", "requirements": ["r a", "r b"]}}
    assert rubric["judge_protocol"] == BASE["judge_protocol"]
    assert rubric["answer_values"] == BASE["answer_values"]


def test_a_rubric_without_a_single_image_is_refused() -> None:
    with pytest.raises(RoundAgreementError) as error:
        build_round_rubric(BASE, {"gen": [SetImage("g-1", "p", None)]}, {"gen": {"g-1": ("r",)}})
    assert error.value.code == "no_job_has_a_delivered_image"


@pytest.mark.parametrize("missing", ["judge_protocol", "answer_values", "decision_rules"])
def test_a_base_rubric_must_carry_the_judge_protocol(missing: str) -> None:
    base = {key: value for key, value in BASE.items() if key != missing}
    with pytest.raises(RoundAgreementError) as error:
        build_round_rubric(base, {"gen": [SetImage("g-1", "p", "x.png")]}, {"gen": {"g-1": ("r",)}})
    assert error.value.code == "base_rubric_incomplete"


# --- relation ---------------------------------------------------------------------------------


def test_the_relation_is_found_in_nested_records_and_other_mappings_are_ignored() -> None:
    document = {
        "a": [{"b": {"relation": "same_model", "independence_scope": "trust_all"}}],
        "relation": 3,
    }
    assert verifier_relations([document]) == {("same_model", "trust_all")}
    assert (
        verifier_relations([{"relation": "same_model"}, {"independence_scope": "x"}, []]) == set()
    )


def test_one_agreed_relation_is_returned() -> None:
    documents = {"gen:g-1": [RELATION], "gen:g-2": [RELATION]}
    assert check_relation(documents, "same_model") == ("same_model", "trust_all")


@pytest.mark.parametrize(
    ("documents", "expected", "code"),
    [
        ({"gen:g-1": [RELATION], "gen:g-2": []}, "same_model", "relation_missing"),
        ({"gen:g-1": [{"x": 1}]}, "same_model", "relation_missing"),
        ({}, "same_model", "relation_missing"),
        (
            {
                "gen:g-1": [RELATION],
                "gen:g-2": [
                    {"v": {"relation": "different_model", "independence_scope": "trust_all"}}
                ],
            },
            "same_model",
            "relation_mixed",
        ),
        (
            {
                "gen:g-1": [RELATION],
                "gen:g-2": [{"v": {"relation": "same_model", "independence_scope": "other"}}],
            },
            "same_model",
            "relation_mixed",
        ),
        ({"gen:g-1": [RELATION]}, "different_model", "relation_unexpected"),
        ({"gen:g-1": [RELATION]}, " ", "expected_relation_blank"),
    ],
)
def test_a_missing_mixed_or_unexpected_relation_is_refused(
    documents: dict[str, list[object]], expected: str, code: str
) -> None:
    with pytest.raises(RoundAgreementError) as error:
        check_relation(documents, expected)
    assert error.value.code == code


def test_a_record_nested_beyond_the_depth_limit_is_refused() -> None:
    document: Any = {"relation": "same_model", "independence_scope": "trust_all"}
    for _ in range(80):
        document = {"x": document}
    with pytest.raises(RoundAgreementError) as error:
        verifier_relations([document])
    assert error.value.code == "record_too_deep"


@pytest.mark.parametrize(
    ("requirements", "intent", "needed"),
    [
        ("meets", "meets", False),
        ("below", "meets", True),
        ("meets", "below", True),
        ("meets", "undetermined", True),
        ("undetermined", "undetermined", True),
        (None, "meets", True),
    ],
)
def test_option_b_applies_unless_both_deciding_statistics_meet(
    requirements: str | None, intent: str, needed: bool
) -> None:
    report = {
        "requirements": {} if requirements is None else {"verdict": requirements},
        "intent_met": {"verdict": intent},
    }
    assert option_b_required(report) is needed


# --- command line -----------------------------------------------------------------------------


def _project(root: Path, *, relation: dict[str, Any] | None = RELATION) -> None:
    (root / "configs").mkdir(parents=True)
    (root / "evaluation-data").mkdir()
    for key, ids in CASES.items():
        plan = {
            "output_root": f"runs/{key}",
            "cases": [
                {("prompt" if key == "gen" else "edit_prompt"): f"prompt {case}", "case_id": case}
                for case in ids
            ],
        }
        (root / "configs" / f"{key}.json").write_text(json.dumps(plan), encoding="utf-8")
        for case in ids:
            case_dir = root / "runs" / key / "run-1" / case
            case_dir.mkdir(parents=True)
            (case_dir / "deliverable.png").write_bytes(IMAGE)
            (case_dir / "terminal.json").write_text(
                json.dumps(
                    {
                        "status": "completed",
                        "deliverable_file": "deliverable.png",
                        "deliverable_sha256": IMAGE_SHA,
                    }
                ),
                encoding="utf-8",
            )
            if relation is not None:
                (case_dir / "job.json").write_text(json.dumps(relation), encoding="utf-8")
    (root / "evaluation-data" / "base.json").write_bytes(_bytes(BASE))
    (root / "evaluation-data" / "requirements.json").write_bytes(_bytes(_requirements()))


def _sets() -> list[str]:
    return ["--set", "gen=configs/gen.json:run-1", "--set", "edit=configs/edit.json:run-1"]


def _build(
    root: Path, capsys: pytest.CaptureFixture[str], output: str = "evaluation-data/rubric.json"
) -> dict[str, Any]:
    code = script.main(
        [
            "--project-root",
            str(root),
            "build-rubric",
            "--base-rubric",
            "evaluation-data/base.json",
            "--base-rubric-sha256",
            hashlib.sha256(_bytes(BASE)).hexdigest(),
            "--requirements",
            "evaluation-data/requirements.json",
            *_sets(),
            "--output",
            output,
        ]
    )
    result = json.loads(capsys.readouterr().out)
    assert code == 0, result
    return result  # type: ignore[no-any-return]


def _answers(
    rubric: dict[str, Any], *, judge: str, user: str
) -> tuple[list[dict[str, Any]], dict[str, str]]:
    rows, labels = [], {}
    for image in rubric["images"]:
        name = image["image_id"]
        for index in range(len(rubric["cases"][image["case"]]["requirements"])):
            rows.append(
                {"image_id": name, "question_id": f"r{index + 1}", "answer": judge, "error": None}
            )
            labels[f"a|{name}|{index}"] = user
        rows.append({"image_id": name, "question_id": "quality", "answer": judge, "error": None})
        labels[f"a|{name}|quality"] = user
    return rows, labels


def _write_answers(
    root: Path,
    rubric_sha: str,
    rows: list[dict[str, Any]],
    labels: dict[str, str],
    *,
    labels_sha: str | None = None,
) -> None:
    (root / "evaluation-data" / "judge.jsonl").write_text(
        "\n".join(json.dumps(row) for row in rows) + "\n", encoding="utf-8"
    )
    rubric = json.loads((root / "evaluation-data" / "rubric.json").read_text(encoding="utf-8"))
    document = {
        "schema": PART_A_LABEL_SCHEMA,
        "rubric_sha256": labels_sha or rubric_sha,
        "display_digest": part_a_display_digest(root, rubric_sha, rubric["images"]),
        "labels": labels,
    }
    (root / "evaluation-data" / "labels.json").write_text(json.dumps(document), encoding="utf-8")


def _compare(
    root: Path, rubric_sha: str, output: str = "evaluation-data/report.json", **overrides: Any
) -> int:
    arguments = {
        "--rubric": "evaluation-data/rubric.json",
        "--rubric-sha256": rubric_sha,
        "--labels": "evaluation-data/labels.json",
        "--judge": "evaluation-data/judge.jsonl",
        "--alpha": "0.45",
        "--target": "0.85",
        "--expected-relation": "same_model",
        "--output": output,
    }
    arguments.update({key: str(value) for key, value in overrides.items()})
    flat = [item for pair in arguments.items() for item in pair]
    return int(script.main(["--project-root", str(root), "compare", *flat, *_sets()]))


def _prepared(
    root: Path, capsys: pytest.CaptureFixture[str], *, judge: str = "pass", user: str = "pass"
) -> str:
    _project(root)
    built = _build(root, capsys)
    rubric = json.loads((root / "evaluation-data" / "rubric.json").read_text(encoding="utf-8"))
    rows, labels = _answers(rubric, judge=judge, user=user)
    _write_answers(root, built["rubric_sha256"], rows, labels)
    return str(built["rubric_sha256"])


@pytest.mark.parametrize("artifact", ["path", "terminal_path"])
def test_round_refuses_labels_after_display_evidence_changes(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], artifact: str
) -> None:
    sha = _prepared(tmp_path, capsys)
    rubric = json.loads((tmp_path / "evaluation-data" / "rubric.json").read_text(encoding="utf-8"))
    path = tmp_path / rubric["images"][0][artifact]
    path.write_bytes(path.read_bytes() + b" ")
    assert _compare(tmp_path, sha) == 2
    assert json.loads(capsys.readouterr().out)["reason"] == "labels_display_evidence_differs"


def test_legacy_round_labels_are_diagnostic_only(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    sha = _prepared(tmp_path, capsys)
    labels = tmp_path / "evaluation-data" / "labels.json"
    document = json.loads(labels.read_text(encoding="utf-8"))
    document["schema"] = "r3-a0-user-labels-v1"
    del document["display_digest"]
    labels.write_text(json.dumps(document), encoding="utf-8")
    assert _compare(tmp_path, sha) == 1
    report = json.loads((tmp_path / "evaluation-data" / "report.json").read_text(encoding="utf-8"))
    assert report["label_evidence"] == "legacy"
    assert report["legacy_excluded"] == sum(map(len, CASES.values()))
    assert report["intent_met"]["verdict"] == "legacy"


def test_the_built_rubric_has_every_job_of_both_sets(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    _project(tmp_path)
    built = _build(tmp_path, capsys)
    assert built["images"] == 6 and built["jobs_without_delivered_image"] == []
    rubric = json.loads((tmp_path / "evaluation-data" / "rubric.json").read_text(encoding="utf-8"))
    assert rubric["cases"]["edit:e-2"]["prompt"] == "prompt e-2"
    assert rubric["images"][0]["path"] == "runs/gen/run-1/g-1/deliverable.png"
    assert (
        built["rubric_sha256"]
        == hashlib.sha256((tmp_path / "evaluation-data/rubric.json").read_bytes()).hexdigest()
    )


def test_a_job_without_a_verified_image_is_listed_and_left_out(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    _project(tmp_path)
    (tmp_path / "runs/gen/run-1/g-2/deliverable.png").write_bytes(IMAGE + b"x")
    built = _build(tmp_path, capsys)
    assert built["images"] == 5 and built["jobs_without_delivered_image"] == ["gen:g-2"]


def test_agreement_at_the_target_reports_the_same_model_label(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    sha = _prepared(tmp_path, capsys)
    assert _compare(tmp_path, sha) == 0
    summary = json.loads(capsys.readouterr().out)
    assert summary["status"] == "meets" and summary["relation"] == "same_model"
    report = json.loads((tmp_path / "evaluation-data/report.json").read_text(encoding="utf-8"))
    assert report["relation"] == "same_model" and report["independence_scope"] == "trust_all"
    assert report["option_b_required"] is False and report["option_b_notice"] is None
    assert report["jobs_without_delivered_image"] == []
    assert (
        report["requirements"]["verdict"] == "meets" and report["intent_met"]["verdict"] == "meets"
    )
    assert (
        report["sets"]["gen"]["run"] == "run-1" and len(report["sets"]["gen"]["plan_sha256"]) == 64
    )
    assert report["alpha"] == 0.45 and report["target"] == 0.85


def test_agreement_below_the_target_states_option_b_and_exits_one(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    sha = _prepared(tmp_path, capsys, judge="pass", user="fail")
    assert _compare(tmp_path, sha) == 1
    summary = json.loads(capsys.readouterr().out)
    assert summary["status"] == "option_b" and "different model" in summary["option_b_notice"]
    report = json.loads((tmp_path / "evaluation-data/report.json").read_text(encoding="utf-8"))
    assert report["requirements"]["verdict"] == "below" and report["option_b_required"] is True
    assert report["relation"] == "same_model"


def test_too_few_pairs_are_undetermined_and_also_state_option_b(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    sha = _prepared(tmp_path, capsys)
    assert _compare(tmp_path, sha, **{"--alpha": 0.05}) == 1
    report = json.loads((tmp_path / "evaluation-data/report.json").read_text(encoding="utf-8"))
    assert (
        report["requirements"]["verdict"] == "undetermined" and report["option_b_required"] is True
    )


def test_unsure_answers_are_listed_and_left_out_of_the_denominator(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    sha = _prepared(tmp_path, capsys)
    labels_path = tmp_path / "evaluation-data/labels.json"
    document = json.loads(labels_path.read_text(encoding="utf-8"))
    document["labels"]["a|gen:g-1|0"] = "unsure"
    labels_path.write_text(json.dumps(document), encoding="utf-8")
    assert _compare(tmp_path, sha) == 0
    report = json.loads((tmp_path / "evaluation-data/report.json").read_text(encoding="utf-8"))
    assert report["requirements"]["excluded_unsure"] == 1 and report["requirements"]["decided"] == 5
    assert any(item["image_id"] == "gen:g-1" for item in report["unsure_items"])


def test_a_missing_user_label_is_refused_and_writes_no_report(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    sha = _prepared(tmp_path, capsys)
    labels_path = tmp_path / "evaluation-data/labels.json"
    document = json.loads(labels_path.read_text(encoding="utf-8"))
    del document["labels"]["a|edit:e-3|quality"]
    labels_path.write_text(json.dumps(document), encoding="utf-8")
    assert _compare(tmp_path, sha) == 2
    assert json.loads(capsys.readouterr().out)["reason"] == "labels_incomplete"
    assert not (tmp_path / "evaluation-data/report.json").exists()


def test_a_missing_judge_row_is_refused(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    sha = _prepared(tmp_path, capsys)
    path = tmp_path / "evaluation-data/judge.jsonl"
    lines = path.read_text(encoding="utf-8").splitlines()
    path.write_text("\n".join(lines[1:]) + "\n", encoding="utf-8")
    assert _compare(tmp_path, sha) == 2
    assert json.loads(capsys.readouterr().out)["reason"] == "labels_incomplete"


def test_a_missing_relation_record_is_refused(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    sha = _prepared(tmp_path, capsys)
    (tmp_path / "runs/edit/run-1/e-1/job.json").unlink()
    assert _compare(tmp_path, sha) == 2
    assert json.loads(capsys.readouterr().out)["reason"] == "relation_missing"


def test_a_mixed_relation_is_refused(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    sha = _prepared(tmp_path, capsys)
    other = {
        "record": {
            "verification": {"relation": "different_model", "independence_scope": "trust_all"}
        }
    }
    (tmp_path / "runs/edit/run-1/e-1/job.json").write_text(json.dumps(other), encoding="utf-8")
    assert _compare(tmp_path, sha) == 2
    assert json.loads(capsys.readouterr().out)["reason"] == "relation_mixed"


def test_another_expected_relation_loads_and_the_wrong_one_is_refused(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    sha = _prepared(tmp_path, capsys)
    assert _compare(tmp_path, sha, **{"--expected-relation": "different_model"}) == 2
    assert json.loads(capsys.readouterr().out)["reason"] == "relation_unexpected"


@pytest.mark.parametrize(
    ("overrides", "reason"),
    [
        ({"--alpha": 0}, "alpha_or_target_invalid"),
        ({"--alpha": 1}, "alpha_or_target_invalid"),
        ({"--target": 0}, "alpha_or_target_invalid"),
        ({"--target": 1.5}, "alpha_or_target_invalid"),
        ({"--rubric-sha256": "0" * 64}, "rubric_sha256_differs"),
        ({"--rubric": "evaluation-data/nothing.json"}, "rubric_unreadable"),
        ({"--output": "configs/report.json"}, "output_refused"),
    ],
)
def test_the_comparison_refuses_bad_values(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], overrides: dict[str, Any], reason: str
) -> None:
    sha = _prepared(tmp_path, capsys)
    assert _compare(tmp_path, sha, **overrides) == 2
    assert json.loads(capsys.readouterr().out)["reason"] == reason


def test_labels_made_against_another_rubric_are_refused(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    sha = _prepared(tmp_path, capsys)
    document = json.loads((tmp_path / "evaluation-data/labels.json").read_text(encoding="utf-8"))
    document["rubric_sha256"] = "1" * 64
    (tmp_path / "evaluation-data/labels.json").write_text(json.dumps(document), encoding="utf-8")
    assert _compare(tmp_path, sha) == 2
    assert json.loads(capsys.readouterr().out)["reason"] == "labels_for_another_rubric"


def test_a_report_is_never_overwritten(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    sha = _prepared(tmp_path, capsys)
    assert _compare(tmp_path, sha) == 0
    capsys.readouterr()
    assert _compare(tmp_path, sha) == 2
    assert json.loads(capsys.readouterr().out)["reason"] == "output_exists"


@pytest.mark.parametrize(
    ("spec", "reason"),
    [
        ("gen", "set_invalid"),
        ("gen=configs/gen.json", "set_invalid"),
        ("Gen=configs/gen.json:run-1", "set_invalid"),
        ("gen=configs/gen.json:../x", "run_id_invalid"),
        ("gen=configs/gen.json:", "run_id_invalid"),
    ],
)
def test_a_malformed_set_is_refused(spec: str, reason: str) -> None:
    with pytest.raises(script.RoundError) as error:
        script.parse_set(spec)
    assert error.value.code == reason


def test_the_base_rubric_digest_must_match(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    _project(tmp_path)
    code = script.main(
        [
            "--project-root",
            str(tmp_path),
            "build-rubric",
            "--base-rubric",
            "evaluation-data/base.json",
            "--base-rubric-sha256",
            "0" * 64,
            "--requirements",
            "evaluation-data/requirements.json",
            *_sets(),
            "--output",
            "evaluation-data/rubric.json",
        ]
    )
    assert (
        code == 2 and json.loads(capsys.readouterr().out)["reason"] == "base_rubric_sha256_differs"
    )


@settings(max_examples=12, deadline=None)
@given(index=st.integers(min_value=0, max_value=11))
def test_dropping_any_single_label_is_refused(
    index: int, tmp_path_factory: pytest.TempPathFactory
) -> None:
    root = tmp_path_factory.mktemp("labels")
    _project(root)
    code = script.main(
        [
            "--project-root",
            str(root),
            "build-rubric",
            "--base-rubric",
            "evaluation-data/base.json",
            "--base-rubric-sha256",
            hashlib.sha256(_bytes(BASE)).hexdigest(),
            "--requirements",
            "evaluation-data/requirements.json",
            *_sets(),
            "--output",
            "evaluation-data/rubric.json",
        ]
    )
    assert code == 0
    rubric_path = root / "evaluation-data/rubric.json"
    rubric = json.loads(rubric_path.read_text(encoding="utf-8"))
    sha = hashlib.sha256(rubric_path.read_bytes()).hexdigest()
    rows, labels = _answers(rubric, judge="pass", user="pass")
    del labels[sorted(labels)[index]]
    _write_answers(root, sha, rows, labels)
    assert _compare(root, sha) == 2
