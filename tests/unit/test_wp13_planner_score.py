"""Synthetic contract tests for WP13 scoring; no live provider calls."""

from __future__ import annotations

import copy
import json
import unicodedata
from pathlib import Path

import pytest

from scripts import wp13_planner_score as scorer
from tests.support.wp13_case_fixtures import labelled_fixture

PROMPT = "Two cups sit on the table."


def item(item_id: str, kind: str, excerpt: str, *, binding: dict | None = None) -> dict:
    start = PROMPT.index(excerpt)
    result = {
        "id": item_id,
        "kind": kind,
        "segment_index": 0,
        "excerpt": excerpt,
        "start": start,
        "end": start + len(excerpt),
    }
    if binding is not None:
        result["binding"] = binding
    return result


def actual(
    gold_item: dict, *, depends: list[str] | None = None, item_id: str | None = None
) -> dict:
    return {
        key: value for key, value in gold_item.items() if key not in {"binding", "alternatives"}
    } | {"id": item_id or gold_item["id"], "depends_on": depends or []}


def documents() -> tuple[dict, dict]:
    gold = [
        item("cups", "entity", "cups"),
        item("two", "count", "Two cups", binding={"role": "entity", "targets": ["cups"]}),
        item("table", "entity", "table"),
        item(
            "sit",
            "relation",
            "cups sit on the table",
            binding={"role": "participants", "targets": ["cups", "table"]},
        ),
    ]
    run = [
        actual(gold[0]),
        actual(gold[1], depends=["cups"]),
        actual(gold[2]),
        actual(gold[3], depends=["cups", "table"]),
    ]
    return (
        {
            "schema": "planner-gold-wp13-v2",
            "cases": [
                {
                    "evaluation_path": "qwen_path",
                    "id": "case",
                    "format": "natural_language",
                    "prompt": PROMPT,
                    "gold": gold,
                }
            ],
        },
        {
            "schema": "planner-run-wp13-v1",
            "cases": [
                {
                    "id": "case",
                    "ledger_status": "complete",
                    "qwen_call_count": 1,
                    "issue_codes": [],
                    "repair_used": False,
                    "max_atomic_excerpt_units": 4,
                    "requirements": run,
                }
            ],
        },
    )


def test_complete_binding_and_alternative_span() -> None:
    gold, run = documents()
    alternate = item("two", "count", "Two")
    gold["cases"][0]["gold"][1]["alternatives"] = [
        {key: alternate[key] for key in ("segment_index", "excerpt", "start", "end")}
    ]
    run["cases"][0]["requirements"][1] = actual(alternate)
    # The short alternative cannot structurally carry the cups dependency.
    result = scorer.score(gold, run)["cases"][0]
    assert result["unscorable_bindings"] == ["two"]
    assert result["effective_complete"] and not result["missing_gold"]
    run["cases"][0]["requirements"][1] = actual(gold["cases"][0]["gold"][1], depends=["cups"])
    result = scorer.score(gold, run)["cases"][0]
    assert result["effective_complete"] and result["strict_complete"]
    assert result["gold_mandatory_recall_by_kind"]["count"]["recall"] == 1


def test_explicit_standalone_binding_checks_gold_and_missing_target() -> None:
    gold, run = documents()
    short = item("two", "count", "Two", binding={"role": "entity", "targets": ["cups"]})
    gold["cases"][0]["gold"][1] = short
    row = run["cases"][0]
    row["planner_payload_version"] = "3"
    row["requirements"][1] = actual(short, depends=["cups"]) | {
        "binding_evidence": "explicit_no_inference"
    }
    assert scorer.score(gold, run)["cases"][0]["binding_results"]["two"] == "passed"
    row["requirements"][1]["depends_on"] = ["table"]
    assert scorer.score(gold, run)["cases"][0]["binding_results"]["two"] == "failed"
    row["requirements"][1]["depends_on"] = []
    row["requirements"] = [entry for entry in row["requirements"] if entry["id"] != "cups"]
    row["requirements"][-1]["depends_on"] = ["table"]
    assert scorer.score(gold, run)["cases"][0]["binding_results"]["two"] == "missing_target"


def test_v3_omitted_standalone_binding_is_scorable_and_missing() -> None:
    gold, run = documents()
    short = item("two", "count", "Two", binding={"role": "entity", "targets": ["cups"]})
    gold["cases"][0]["gold"][1] = short
    row = run["cases"][0]
    row["planner_payload_version"] = "3"
    row["requirements"][1] = actual(short)
    result = scorer.score(gold, run)["cases"][0]
    assert result["binding_results"]["two"] == "failed"
    assert "two" in {entry["id"] for entry in result["missing_gold"]}
    row["planner_payload_version"] = "invalid"
    with pytest.raises(ValueError, match="unsupported planner payload version"):
        scorer.score(gold, run)


@pytest.mark.parametrize("scope", ["cross_segment", "non_entity"])
def test_v3_unsupported_gold_binding_stays_unscorable(scope: str) -> None:
    gold, run = documents()
    count = item("two", "count", "Two", binding={"role": "entity", "targets": ["table"]})
    cups = item("cups", "entity", "cups")
    table = {
        "id": "table",
        "kind": "entity",
        "segment_index": 1,
        "excerpt": "Table",
        "start": 10,
        "end": 15,
    }
    prompt = "Two cups. Table."
    if scope == "non_entity":
        count["binding"]["targets"] = ["cups"]
        cups["kind"] = "global"
    gold["cases"][0].update(prompt=prompt, gold=[count, cups, table])
    run["cases"][0].update(
        planner_payload_version="3",
        requirements=[
            actual(count) | {"binding_evidence": "explicit_no_inference"},
            actual(cups),
            actual(table),
        ],
    )
    result = scorer.score(gold, run)["cases"][0]
    assert result["binding_results"]["two"] == "unscorable"
    assert "two" not in {entry["id"] for entry in result["missing_gold"]}


@pytest.mark.parametrize(
    "rule", ["evidence", "kind", "duplicate", "self", "target_kind", "inference", "label"]
)
def test_explicit_scorer_evidence_refusals(rule: str) -> None:
    gold, run = documents()
    row = run["cases"][0]
    row["planner_payload_version"] = "3"
    count = row["requirements"][1]
    count["binding_evidence"] = "explicit_agrees"
    if rule in {"evidence", "target_kind"}:
        count.update(actual(item("two", "count", "Two"), depends=["cups"]))
        count["binding_evidence"] = "explicit_no_inference"
    if rule == "evidence":
        count["binding_evidence"] = "invented"
    elif rule == "kind":
        count["kind"] = "global"
    elif rule == "duplicate":
        count["depends_on"] = ["cups", "cups"]
    elif rule == "self":
        count["depends_on"] = ["two"]
    elif rule == "target_kind":
        count["depends_on"] = ["sit"]
    elif rule == "inference":
        count["depends_on"] = ["table"]
    elif rule == "label":
        count["binding_evidence"] = "explicit_no_inference"
    with pytest.raises(ValueError, match="explicit binding"):
        scorer.score(gold, run)


@pytest.mark.parametrize("evidence", [None, [], 1])
def test_scorer_rejects_non_string_binding_evidence(evidence: object) -> None:
    gold, run = documents()
    run["cases"][0]["requirements"][1] = actual(item("two", "count", "Two"), depends=["cups"]) | {
        "binding_evidence": evidence
    }
    with pytest.raises(ValueError, match="invalid explicit binding evidence"):
        scorer.score(gold, run)


def test_scorer_refuses_actual_cross_segment_binding() -> None:
    gold, run = documents()
    run["cases"][0]["planner_payload_version"] = "3"
    count = item("two", "count", "Two")
    cups = item("cups", "entity", "cups")
    table = {
        "id": "table",
        "kind": "entity",
        "segment_index": 1,
        "excerpt": "Table",
        "start": 10,
        "end": 15,
    }
    gold["cases"][0].update(prompt="Two cups. Table.", gold=[count, cups, table])
    run["cases"][0]["requirements"] = [
        actual(count, depends=["table"]) | {"binding_evidence": "explicit_no_inference"},
        actual(cups),
        actual(table),
    ]
    with pytest.raises(ValueError, match="explicit binding requires same-segment entities"):
        scorer.score(gold, run)


@pytest.mark.parametrize("rule", ["cycle", "self", "duplicate", "kind", "target_kind", "segment"])
def test_v3_graph_is_checked_without_item_evidence(rule: str) -> None:
    gold, run = documents()
    row = run["cases"][0]
    row["planner_payload_version"] = "3"
    cups, count, table, relation = row["requirements"]
    if rule == "cycle":
        cups["depends_on"] = ["table"]
        table["depends_on"] = ["cups"]
    elif rule == "self":
        cups["depends_on"] = ["cups"]
    elif rule == "duplicate":
        count["depends_on"] = ["cups", "cups"]
    elif rule == "kind":
        cups["depends_on"] = ["table"]
    elif rule == "target_kind":
        count["depends_on"] = [relation["id"]]
    else:
        prompt = "Two cups. Table."
        gold["cases"][0].update(prompt=prompt)
        row["requirements"] = [
            actual(item("two", "count", "Two"), depends=["table"]),
            actual(item("cups", "entity", "cups")),
            {
                "id": "table",
                "kind": "entity",
                "segment_index": 1,
                "excerpt": "Table",
                "start": 10,
                "end": 15,
                "depends_on": [],
            },
        ]
        # Direct validation isolates the actual graph from the unrelated gold spans.
    assert all("binding_evidence" not in entry for entry in row["requirements"])
    with pytest.raises(ValueError, match="explicit binding"):
        scorer._validate_actual(gold["cases"][0], row)
    if rule == "cycle":
        with pytest.raises(ValueError, match="acyclic"):
            scorer.score(gold, run)


def test_item_binding_evidence_requires_v3_row_provenance() -> None:
    gold, run = documents()
    row = run["cases"][0]
    row["requirements"][1]["binding_evidence"] = "explicit_agrees"
    with pytest.raises(ValueError, match="requires planner payload v3"):
        scorer.score(gold, run)
    row["planner_payload_version"] = "3"
    assert scorer.score(gold, run)["cases"][0]["strict_complete"]
    row["requirements"][1].pop("binding_evidence")
    assert scorer.score(gold, run)["cases"][0]["strict_complete"]


@pytest.mark.parametrize("rule", ["standalone", "wrong_contained", "extra", "missing"])
def test_v3_item_without_evidence_must_equal_span_inference(rule: str) -> None:
    gold, run = documents()
    row = run["cases"][0]
    row["planner_payload_version"] = "3"
    count, relation = row["requirements"][1], row["requirements"][3]
    # Control: the structurally inferred graph needs no item evidence.
    assert scorer._validate_actual(gold["cases"][0], row)
    if rule == "standalone":
        # "Two" contains no entity, so a nonempty graph is explicit and needs provenance.
        row["requirements"][1] = actual(item("two", "count", "Two"), depends=["cups"])
    elif rule == "wrong_contained":
        count["depends_on"] = ["table"]
    elif rule == "extra":
        count["depends_on"] = ["cups", "table"]
    else:
        relation["depends_on"] = ["cups"]
    assert all("binding_evidence" not in entry for entry in row["requirements"])
    with pytest.raises(ValueError, match="explicit binding without evidence"):
        scorer._validate_actual(gold["cases"][0], row)
    with pytest.raises(ValueError, match="explicit binding without evidence"):
        scorer.score(gold, run)


def test_unversioned_row_keeps_legacy_structural_validation() -> None:
    gold, run = documents()
    row = run["cases"][0]
    row["requirements"][1] = actual(item("two", "count", "Two"), depends=["cups"])
    assert scorer._validate_actual(gold["cases"][0], row)


def test_dependent_with_the_span_of_an_entity_does_not_infer_that_entity() -> None:
    gold, run = documents()
    row = run["cases"][0]
    row["planner_payload_version"] = "3"
    row["requirements"][1] = actual(item("two", "count", "cups"))
    assert scorer._validate_actual(gold["cases"][0], row)


RELATION_PROMPT = "A cup on the table."


def relation_documents(
    depends: list[str],
    *,
    version: str | None,
    evidence: str | None = None,
    targets: tuple[str, ...] = ("cup", "table"),
) -> tuple[dict, dict]:
    def span(item_id: str, kind: str, excerpt: str) -> dict:
        start = RELATION_PROMPT.index(excerpt)
        return {
            "id": item_id,
            "kind": kind,
            "segment_index": 0,
            "excerpt": excerpt,
            "start": start,
            "end": start + len(excerpt),
        }

    entities = [span("cup", "entity", "cup"), span("table", "entity", "table")]
    relation = span("on", "relation", "on the table")
    reply = relation | {"depends_on": depends}
    if evidence is not None:
        reply["binding_evidence"] = evidence
    gold_relation = relation | {"binding": {"role": "participants", "targets": list(targets)}}
    row: dict = {
        "id": "case",
        "ledger_status": "complete",
        "qwen_call_count": 1,
        "issue_codes": [],
        "repair_used": False,
        "max_atomic_excerpt_units": 4,
        "requirements": [*(entity | {"depends_on": []} for entity in entities), reply],
    }
    if version is not None:
        row["planner_payload_version"] = version
    case = {
        "evaluation_path": "qwen_path",
        "id": "case",
        "format": "natural_language",
        "prompt": RELATION_PROMPT,
        "gold": [*entities, gold_relation],
    }
    return (
        {"schema": "planner-gold-wp13-v2", "cases": [case]},
        {"schema": "planner-run-wp13-v1", "cases": [row]},
    )


@pytest.mark.parametrize(
    ("version", "evidence"), [("3", None), ("3", "explicit_agrees"), (None, None)]
)
def test_relation_span_with_entity_leaves_outside_participant_unscorable(
    version: str | None, evidence: str | None
) -> None:
    # The ledger accepts only the entities inside the span, so "cup" is unreachable.
    gold, run = relation_documents(["table"], version=version, evidence=evidence)
    result = scorer.score(gold, run)["cases"][0]
    assert result["binding_results"]["on"] == "unscorable"
    assert result["unscorable_bindings"] == ["on"]
    assert result["effective_complete"] and result["strict_complete"]
    assert not result["missing_gold"]


@pytest.mark.parametrize("evidence", [None, "explicit_agrees"])
def test_v3_relation_naming_outside_participant_is_refused(evidence: str | None) -> None:
    gold, run = relation_documents(["cup", "table"], version="3", evidence=evidence)
    with pytest.raises(ValueError, match="explicit binding"):
        scorer.score(gold, run)


def test_relation_span_with_all_gold_targets_inside_still_passes() -> None:
    gold, run = relation_documents(
        ["table"], version="3", evidence="explicit_agrees", targets=("table",)
    )
    assert scorer.score(gold, run)["cases"][0]["binding_results"]["on"] == "passed"
    run["cases"][0]["requirements"][2]["depends_on"] = []
    run["cases"][0]["requirements"][2].pop("binding_evidence")
    run["cases"][0].pop("planner_payload_version")
    assert scorer.score(gold, run)["cases"][0]["binding_results"]["on"] == "failed"


@pytest.mark.parametrize("status", ["complete", "failed"])
def test_missing_qwen_call_count_invalidates_comparison(status: str) -> None:
    gold, run = documents()
    del run["cases"][0]["qwen_call_count"]
    run["cases"][0]["ledger_status"] = status
    result = scorer.score(gold, run)
    assert not result["comparison_valid"]
    assert (
        result["cases"][0]["comparison_invalid_reason"]
        == "missing qwen_call_count on Qwen-path row"
    )
    gold["cases"][0]["evaluation_path"] = "deterministic_path"
    assert scorer.score(gold, run)["comparison_valid"]


@pytest.mark.parametrize("count", [None, True, "1", -1])
def test_invalid_qwen_call_count_invalidates_comparison(count: object) -> None:
    gold, run = documents()
    run["cases"][0]["qwen_call_count"] = count
    result = scorer.score(gold, run)
    assert not result["comparison_valid"]
    assert (
        result["cases"][0]["comparison_invalid_reason"]
        == "invalid qwen_call_count on Qwen-path row"
    )


def test_wrong_dependency_and_wrong_span_do_not_pass() -> None:
    gold, run = documents()
    run["cases"][0]["requirements"][1]["depends_on"] = ["table"]
    result = scorer.score(gold, run)["cases"][0]
    assert result["binding_results"]["two"] == "failed"
    assert not result["effective_complete"]
    run["cases"][0]["requirements"][1] = actual(item("two", "count", "cups"))
    result = scorer.score(gold, run)["cases"][0]
    assert result["missing_gold"] and result["invented_requirements"]


def test_duplicate_invented_and_status_checks() -> None:
    gold, run = documents()
    requirements = run["cases"][0]["requirements"]
    requirements.append(actual(gold["cases"][0]["gold"][0], item_id="duplicate"))
    requirements.append(actual(item("extra", "entity", "sit")))
    result = scorer.score(gold, run)["cases"][0]
    assert len(result["duplicate_requirements"]) == 1
    assert len(result["invented_requirements"]) == 1
    assert result["effective_complete"] and not result["strict_complete"]
    run["cases"][0]["issue_codes"] = ["segment_not_atomic"]
    result = scorer.score(gold, run)["cases"][0]
    assert not result["effective_complete"]
    assert not result["status_agrees_with_issues"]
    run["cases"][0]["issue_codes"] = ["planner_deadline_exceeded"]
    assert not scorer.score(gold, run)["cases"][0]["effective_complete"]


def test_atomic_units_and_unscorable_scope() -> None:
    gold, run = documents()
    run["cases"][0]["max_atomic_excerpt_units"] = 1
    result = scorer.score(gold, run)["cases"][0]
    assert result["invalid_excerpt_units"] and not result["effective_complete"]
    gold["cases"][0]["gold"].append(
        item("scope", "negative", "sit", binding={"role": "scope", "targets": []})
    )
    run["cases"][0]["requirements"].append(actual(gold["cases"][0]["gold"][-1]))
    run["cases"][0]["max_atomic_excerpt_units"] = 4
    result = scorer.score(gold, run)["cases"][0]
    assert result["unscorable_bindings"] == ["scope"]
    assert result["effective_complete"] and not result["missing_gold"]


@pytest.mark.parametrize("extra", ["duplicate", "invention"])
def test_strict_completion_rejects_each_extra_independently(extra: str) -> None:
    gold, run = documents()
    added = gold["cases"][0]["gold"][0] if extra == "duplicate" else item("x", "entity", "sit")
    run["cases"][0]["requirements"].append(actual(added, item_id="extra"))
    result = scorer.score(gold, run)["cases"][0]
    assert result["effective_complete"] and not result["strict_complete"]
    assert result["duplicate_count"] == (extra == "duplicate")
    assert result["invented_count"] == (extra == "invention")


def test_partial_binding_checks_expressible_participant() -> None:
    gold, run = documents()
    relation = item("sit", "relation", "sit on the table")
    gold["cases"][0]["gold"][3].update(relation)
    run["cases"][0]["requirements"][3] = actual(relation, depends=["table"])
    result = scorer.score(gold, run)["cases"][0]
    assert result["binding_results"]["sit"] == "unscorable"
    assert result["effective_complete"]
    run["cases"][0]["requirements"][3]["depends_on"] = ["cups"]
    result = scorer.score(gold, run)["cases"][0]
    assert result["binding_results"]["sit"] == "failed"
    assert not result["effective_complete"]


def test_unexpressible_missing_target_does_not_make_matched_span_missing() -> None:
    gold, run = documents()
    short = item("two", "count", "Two", binding={"role": "entity", "targets": ["cups"]})
    gold["cases"][0]["gold"][1] = short
    row = run["cases"][0]
    row["requirements"][1] = actual(short)
    row["requirements"] = [entry for entry in row["requirements"] if entry["id"] != "cups"]
    row["requirements"][-1]["depends_on"] = ["table"]
    result = scorer.score(gold, run)["cases"][0]
    assert result["binding_results"]["two"] == "unscorable"
    assert "two" not in {entry["id"] for entry in result["missing_gold"]}
    assert not result["effective_complete"]


def test_identical_excerpt_in_wrong_segment_is_not_coverage() -> None:
    gold, run = documents()
    entry = {
        "id": "cup",
        "kind": "entity",
        "excerpt": "Cup",
        "segment_index": 1,
        "start": 5,
        "end": 8,
    }
    gold["cases"][0].update(prompt="Cup. Cup.", gold=[entry])
    wrong = actual(entry) | {"segment_index": 0, "start": 0, "end": 3}
    run["cases"][0]["requirements"] = [wrong]
    result = scorer.score(gold, run)["cases"][0]
    assert not result["effective_complete"] and result["missing_gold"] == [entry]


FIXTURES = [
    labelled_fixture(name) for name in ("planner_heldout_wp13.json", "planner_tuning_wp13.json")
]
CASES = [case for fixture in FIXTURES for case in fixture["cases"]]


def oracle(case: dict) -> dict:
    """Synthetic exact-gold ledger with the runtime's structural dependency rule."""
    requirements = [actual(entry) for entry in case["gold"]]
    for entry in requirements:
        if entry["kind"] not in {"attribute", "count", "identity", "relation", "event", "negative"}:
            continue
        entry["depends_on"] = [
            entity["id"]
            for entity in requirements
            if entity["kind"] == "entity"
            and entity["segment_index"] == entry["segment_index"]
            and entry["start"] <= entity["start"] < entity["end"] <= entry["end"]
            and (entity["start"], entity["end"]) != (entry["start"], entry["end"])
        ]
    return {
        "id": case["id"],
        "requirements": requirements,
        "ledger_status": "complete",
        "issue_codes": [],
        "repair_used": False,
        "max_atomic_excerpt_units": 4,
        "qwen_call_count": 0 if case.get("evaluation_path") == "deterministic_path" else 1,
    }


@pytest.mark.parametrize("case", CASES, ids=lambda case: case["id"])
def test_every_gold_span_and_binding_audit(case: dict) -> None:
    gold = scorer._validate_gold(case)
    prompt = case["prompt"]
    for entry in gold:
        for choice in [entry, *entry.get("alternatives", [])]:
            excerpt, start, end = choice["excerpt"], choice["start"], choice["end"]

            # A Latin word cannot accidentally select a substring of another word.
            def latin_letter(char: str) -> bool:
                return char.isalpha() and "LATIN" in unicodedata.name(char, "")

            assert not (start and latin_letter(excerpt[0]) and latin_letter(prompt[start - 1]))
            assert not (
                end < len(prompt) and latin_letter(excerpt[-1]) and latin_letter(prompt[end])
            )
            if entry["kind"] in scorer.ATOMIC_KINDS:
                assert scorer.excerpt_units(excerpt) <= 4
        if "binding" in entry:
            assert entry["id"] not in entry["binding"]["targets"]
    if case["id"] == "ja-hat-lettering":
        child = next(entry for entry in gold if entry["id"] == "child")
        assert prompt[child["start"] - 1 : child["end"] + 1] == "の子が"
        assert (child["start"], child["end"]) == (5, 6)
    if case["id"] == "en-repeated-cup":
        selected = next(entry for entry in gold if entry["id"] == "selected_cup")
        assert prompt[selected["start"] : selected["end"] + 16] == "cup behind the lamp"


@pytest.mark.parametrize("case", CASES, ids=lambda case: case["id"])
def test_exact_gold_oracle_and_every_single_mandatory_omission(case: dict) -> None:
    gold = {"schema": "planner-gold-wp13-v2", "cases": [case]}
    row = oracle(case)
    run = {"schema": "planner-run-wp13-v1", "cases": [row]}
    result = scorer.score(gold, run)["cases"][0]
    assert result["effective_complete"] and result["strict_complete"]
    assert not result["missing_gold"]
    for removed in row["requirements"]:
        incomplete = copy.deepcopy(row)
        incomplete["requirements"] = [
            entry for entry in incomplete["requirements"] if entry["id"] != removed["id"]
        ]
        for entry in incomplete["requirements"]:
            entry["depends_on"] = [dep for dep in entry["depends_on"] if dep != removed["id"]]
        result = scorer.score(gold, {"schema": "planner-run-wp13-v1", "cases": [incomplete]})[
            "cases"
        ][0]
        assert not result["effective_complete"], (case["id"], removed["id"])
        assert removed["id"] in {entry["id"] for entry in result["missing_gold"]}


def test_deterministic_controls_excluded_from_decision_57_rates() -> None:
    gold = FIXTURES[0]
    run = {"schema": "planner-run-wp13-v1", "cases": [oracle(case) for case in gold["cases"]]}
    result = scorer.score(gold, run)
    assert result["total_cases"] == result["effective_complete_cases"] == 10
    assert result["deterministic_path"]["total_cases"] == 2
    assert result["deterministic_path"]["effective_complete_cases"] == 2
    assert result["all_cases"] == 12 and result["comparison_valid"]
    for row in run["cases"]:
        if row["qwen_call_count"] == 0:
            row["ledger_status"] = "failed"
    assert scorer.score(gold, run)["effective_complete_rate"] == 1
    run["cases"][0]["qwen_call_count"] = 0
    result = scorer.score(gold, run)
    assert not result["comparison_valid"] and result["cases"][0]["complete_without_qwen"]


@pytest.mark.parametrize(
    ("area", "value"),
    [
        ("gold", "runs/gold.json"),
        ("gold", ".secrets/gold.json"),
        ("run", "tests/fixtures/planner_heldout_wp13.json"),
        ("run", ".secrets/run.json"),
        ("output", "tests/fixtures/planner_heldout_wp13.json"),
        ("output", ".secrets/out.json"),
        ("output", "../../outside.json"),
    ],
)
def test_path_refusals(area: str, value: str) -> None:
    with pytest.raises(ValueError, match="path"):
        scorer.project_file(value, area=area, must_exist=area != "output")


def test_output_must_be_new(project_tmp: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(scorer, "ROOT", project_tmp)
    output = project_tmp / "runs" / "out.json"
    output.parent.mkdir()
    output.write_text("already exists", encoding="utf-8")
    with pytest.raises(ValueError, match="must not exist"):
        scorer.project_file("runs/out.json", area="output", must_exist=False)


def test_frozen_fixture_exact_spans_and_bindings() -> None:
    fixture = json.loads(
        (Path(__file__).parents[1] / "fixtures" / "planner_heldout_wp13.json").read_text(
            encoding="utf-8"
        )
    )
    assert len(fixture["cases"]) == 12
    assert sum(len(scorer._validate_gold(case)) for case in fixture["cases"]) >= 60


def test_oversize_before_parse(project_tmp: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    path = project_tmp / "oversize.json"
    path.write_text("invalid-json", encoding="utf-8")
    monkeypatch.setattr(scorer, "MAX_INPUT_BYTES", 8)
    with pytest.raises(ValueError, match="exceeds 8 bytes"):
        scorer.load_json(path)
