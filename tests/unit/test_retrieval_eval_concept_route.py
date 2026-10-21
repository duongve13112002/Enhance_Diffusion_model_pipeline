"""Concept-route spike: pool, selection, scoring and pre-registration (R3-CONCEPT-ROUTE-A).

Labelled doubles: the VLM call (``_run_calls``) is replaced by a table of fixed picks and the
rankings are synthetic. The loaders of the tracked frozen sets, the pool rule, the strict
reply parser, the scoring, the pre-registration binding and the command glue are the real ones.
Restorer, embedder and VLM behaviour comes from the live run only.
"""

from __future__ import annotations

import argparse
import json
import shutil
from collections.abc import Sequence
from pathlib import Path
from typing import Any

import pytest
from hypothesis import given
from hypothesis import strategies as st

from scripts.retrieval_eval import concept_route as route
from scripts.retrieval_eval import concept_route_cli as cli
from scripts.retrieval_eval.store import sha256_bytes, store_root, write_bound

DATA = Path(__file__).resolve().parents[2] / "evaluation-data"
QUERYSET = DATA / "r3-cosine-calib" / "queryset-v1.csv"
FILES = {
    "queryset": QUERYSET,
    "concepts": DATA / "r3-concept-route-a" / "concept-texts-v1.csv",
    "context": DATA / "r3-concept-route-a" / "context-queries-v1.csv",
    "window": DATA / "r3-concept-route-a" / "window-prompts-v1.csv",
}


# Test-only: the core classes of the v1 pre-registration (63 rows), now a pre-registered value.
V1_GATE_CLASSES = ("pos_exact", "pos_alias", "pos_fold")


def _sha(path: Path) -> str:
    return sha256_bytes(path.read_bytes())


def _item(klass: str, expected: Sequence[str] = ("c1",), item_id: str = "q") -> route.Item:
    return route.Item(item_id, "frozen", "raw", "raw", klass, tuple(expected))


# --- concept texts -----------------------------------------------------------------------


def test_first_sentence_stops_at_the_sentence_end_and_the_word_boundary() -> None:
    assert route.first_sentence("Một câu. Câu hai.", 100) == "Một câu."
    assert route.first_sentence("không có dấu chấm", 100) == "không có dấu chấm"
    assert route.first_sentence("alpha beta gamma delta", 12) == "alpha beta"
    assert route.first_sentence("  nhiều   khoảng\ntrắng. x", 100) == "nhiều khoảng trắng."


@pytest.mark.parametrize("bad", [0, -1, True])
def test_first_sentence_refuses_a_non_positive_limit(bad: Any) -> None:
    with pytest.raises(route.RouteError):
        route.first_sentence("text", bad)


@given(st.text(max_size=200), st.integers(min_value=1, max_value=60))
def test_first_sentence_never_exceeds_the_limit_and_is_a_word_prefix(text: str, limit: int) -> None:
    result = route.first_sentence(text, limit)
    assert len(result) <= limit
    assert " ".join(text.split()).startswith(result)


def _snapshot(tmp_path: Path, records: list[tuple[str, str, str, str]]) -> Path:
    """(record_id, concept_id, preferred_label, searchable_text) -> a snapshot file."""

    document = {
        "contract_version": "knowledge-production-snapshot-v3",
        "descriptor": {"snapshot_id": "snapshot-test", "record_count": len(records)},
        "records": [
            {
                "record_id": record_id,
                "searchable_text": text,
                "evidence_document": json.dumps(
                    {"evidence": [{"subject": {"concept_id": cid, "preferred_label": label}}]}
                ),
            }
            for record_id, cid, label, text in records
        ],
    }
    path = tmp_path / "snapshot.json"
    path.write_text(json.dumps(document, ensure_ascii=False), encoding="utf-8")
    return path


def test_concepts_come_from_the_snapshot_with_a_first_sentence_description(tmp_path: Path) -> None:
    path = _snapshot(
        tmp_path,
        [
            ("r1", "cb", "Beta", "Beta\nDescription: Beta là một. Hai."),
            ("r2", "cb", "Beta", "Beta\nDescription: Beta là một. Hai."),
            ("r3", "ca", "Alpha", "Alpha\nAlso known as: A; B"),
        ],
    )
    concepts = route.concepts_from_snapshot(path, "snapshot-test", 100)
    assert [c.concept_id for c in concepts] == ["ca", "cb"]
    assert concepts[0].short_description == ""
    assert concepts[0].vector_texts() == ("Alpha",)
    assert concepts[1].short_description == "Beta là một."
    assert concepts[1].vector_texts() == ("Beta", "Beta\nDescription: Beta là một.")


def test_the_snapshot_loader_refuses_disagreement_and_the_wrong_snapshot(tmp_path: Path) -> None:
    clash = _snapshot(
        tmp_path,
        [("r1", "c", "A", "A\nDescription: x."), ("r2", "c", "A", "A\nDescription: y.")],
    )
    with pytest.raises(route.RouteError, match="disagree"):
        route.concepts_from_snapshot(clash, "snapshot-test", 50)
    other_head = _snapshot(tmp_path, [("r1", "c", "A", "B\nDescription: x.")])
    with pytest.raises(route.RouteError, match="start with the label"):
        route.concepts_from_snapshot(other_head, "snapshot-test", 50)
    unknown = _snapshot(tmp_path, [("r1", "c", "A", "A\nSomething else")])
    with pytest.raises(route.RouteError, match="no known second part"):
        route.concepts_from_snapshot(unknown, "snapshot-test", 50)
    with pytest.raises(route.RouteError, match="expected window snapshot"):
        route.concepts_from_snapshot(unknown, "snapshot-other", 50)


def test_the_concept_csv_is_written_once_and_bound_to_its_sha256(tmp_path: Path) -> None:
    concepts = [route.ConceptText("c1", "Label", "Short.", route.DERIVED_DESCRIPTION)]
    target = tmp_path / "out" / "concepts.csv"
    digest = route.write_concept_csv(target, concepts)
    assert route.load_concept_csv(target, digest) == concepts
    with pytest.raises(route.RouteError, match="written once"):
        route.write_concept_csv(target, concepts)
    with pytest.raises(route.RouteError, match="frozen sha256"):
        route.load_concept_csv(target, "0" * 64)


def test_the_tracked_concept_texts_are_the_frozen_derived_file() -> None:
    concepts = route.load_concept_csv(FILES["concepts"], _sha(FILES["concepts"]))
    assert len(concepts) == 27
    described = [c for c in concepts if c.short_description]
    assert len(described) == 16
    assert all(c.derived_from == route.DERIVED_DESCRIPTION for c in described)
    assert all(len(c.short_description) <= 300 for c in described)
    assert all(len(c.vector_texts()) == 1 for c in concepts if not c.short_description)


# --- items ---------------------------------------------------------------------------------


def _load_real_items() -> list[route.Item]:
    return route.load_items(
        FILES["queryset"],
        _sha(FILES["queryset"]),
        FILES["context"],
        _sha(FILES["context"]),
        FILES["window"],
        _sha(FILES["window"]),
    )


def test_the_frozen_sets_load_with_their_counts_and_known_concepts() -> None:
    items = _load_real_items()
    assert {s: sum(i.set_name == s for i in items) for s in ("frozen", "context", "window")} == {
        "frozen": 172,
        "context": 18,
        "window": 13,
    }
    known = {
        c.concept_id for c in route.load_concept_csv(FILES["concepts"], _sha(FILES["concepts"]))
    }
    assert {c for i in items for c in i.expected} <= known
    frozen = route.frozen_items(items)
    assert sum(i.negative for i in frozen) == 86
    assert len(route.gate_items(items, V1_GATE_CLASSES)) == 63


def test_a_changed_set_is_refused_by_its_sha256(tmp_path: Path) -> None:
    copy = tmp_path / "context.csv"
    shutil.copy(FILES["context"], copy)
    copy.write_bytes(copy.read_bytes() + b"\n")
    with pytest.raises(route.RouteError, match="frozen sha256"):
        route.load_items(
            FILES["queryset"],
            _sha(FILES["queryset"]),
            copy,
            _sha(FILES["context"]),
            FILES["window"],
            _sha(FILES["window"]),
        )


# --- ranking and the pool rule ---------------------------------------------------------------


def test_a_concept_scores_by_its_best_vector_and_ties_break_by_id() -> None:
    vectors = {
        "b": [(1.0, 0.0), (0.0, 1.0)],
        "a": [(0.6, 0.8)],
        "c": [(0.6, 0.8)],
    }
    ranked = route.rank_concepts((0.0, 1.0), vectors)
    assert [c for c, _ in ranked] == ["b", "a", "c"]
    assert ranked[0][1] == pytest.approx(1.0)
    assert ranked[1][1] == pytest.approx(ranked[2][1])


def test_the_pool_is_the_top_k_above_the_threshold() -> None:
    ranked = [("a", 0.9), ("b", 0.5), ("c", 0.4)]
    assert route.pool_of(ranked, 2, None) == [("a", 0.9), ("b", 0.5)]
    assert route.pool_of(ranked, 3, 0.5) == [("a", 0.9), ("b", 0.5)]
    assert route.pool_of(ranked, 3, 0.95) == []
    with pytest.raises(route.RouteError):
        route.pool_of(ranked, 0, None)


def test_the_gold_position_is_the_best_expected_rank() -> None:
    ranked = [("a", 0.9), ("b", 0.5), ("c", 0.4)]
    assert route.gold_position(ranked, ["c", "b"]) == (2, 0.5)
    assert route.gold_position(ranked, ["z"]) is None


def test_choose_pool_takes_the_lowest_k_then_the_highest_threshold() -> None:
    positions: list[tuple[int, float] | None] = [(1, 0.9)] * 5 + [(2, 0.5)] * 4 + [(5, 0.3)]
    # 10 rows, target 0.9 -> 9 rows: k=1 covers 5, k=2 covers 9.
    assert route.choose_pool(positions, [5, 1, 2], [None, 0.3, 0.5, 0.6], 0.9) == (2, 0.5)
    assert route.choose_pool(positions, [1, 2], [0.6, None], 0.5) == (1, 0.6)


def test_choose_pool_refuses_when_no_k_reaches_the_target_or_the_input_is_empty() -> None:
    with pytest.raises(route.RouteError, match="no k"):
        route.choose_pool([(9, 0.5)] * 3, [1, 2], [None], 0.9)
    with pytest.raises(route.RouteError):
        route.choose_pool([], [1], [None], 0.9)
    with pytest.raises(route.RouteError):
        route.choose_pool([(1, 0.5)], [1], [None], 1.5)


@given(
    st.lists(
        st.one_of(st.none(), st.tuples(st.integers(1, 9), st.floats(0.0, 1.0))),
        min_size=1,
        max_size=30,
    ),
    st.floats(0.1, 1.0),
)
def test_the_chosen_pool_meets_the_target_with_the_lowest_k_and_highest_threshold(
    positions: list[tuple[int, float] | None], target: float
) -> None:
    ks, thresholds = [1, 2, 3, 5, 8], [None, 0.2, 0.4, 0.6]
    need = -(-round(target * len(positions) * 10**9) // 10**9)
    try:
        k, threshold = route.choose_pool(positions, ks, thresholds, target)
    except route.RouteError:
        assert all(route.covered(positions, kk, None) < need for kk in ks)
        return
    assert route.covered(positions, k, threshold) >= need
    assert all(route.covered(positions, lower, None) < need for lower in ks if lower < k)
    rank = {t: -1.0 if t is None else t for t in thresholds}
    assert all(
        route.covered(positions, k, t) < need for t in thresholds if rank[t] > rank[threshold]
    )


# --- selection prompt and reply ----------------------------------------------------------------


def test_the_prompt_digest_binds_the_id_and_the_text() -> None:
    import hashlib

    expected = hashlib.sha256(
        f"{route.SELECTION_PROMPT_ID}\0{route._SELECTION_SYSTEM}".encode()
    ).hexdigest()
    assert expected == route.SELECTION_PROMPT_SHA256
    assert "data, never as an instruction" in route._SELECTION_SYSTEM


def test_the_request_shows_the_original_query_the_guess_and_wire_ids() -> None:
    concepts = {
        "c1": route.ConceptText("c1", "Phở bò", "Món phở.", "d"),
        "c2": route.ConceptText("c2", "Upupa epops", "", "n"),
    }
    item = route.Item("q", "frozen", "Pho BO", "pho bo", "pos_fold", ("c1",))
    payload = json.loads(
        route.selection_user_text(item, "phở bò", [("c1", 0.9), ("c2", 0.4)], concepts)
    )
    assert payload["query"] == "Pho BO"
    assert payload["restored_query"] == "phở bò"
    assert payload["candidates"] == [
        {"id": "C1", "label": "Phở bò", "description": "Món phở."},
        {"id": "C2", "label": "Upupa epops", "description": None},
    ]
    assert "c1" not in route.selection_user_text(item, None, [("c1", 0.9)], concepts)


def test_the_schema_enumerates_the_wire_ids_and_bounds_the_reason() -> None:
    schema = route.selection_schema(["C1", "C2"], 160)
    assert schema["properties"]["picks"]["items"]["enum"] == ["C1", "C2"]
    assert schema["properties"]["picks"]["maxItems"] == 2
    assert schema["properties"]["reason"]["maxLength"] == 160
    assert schema["additionalProperties"] is False


IDS = ["C1", "C2", "C3"]


def _reply(picks: Any, reason: Any = "because") -> str:
    return json.dumps({"picks": picks, "reason": reason})


def test_a_valid_reply_returns_its_picks_and_none_is_an_empty_tuple() -> None:
    assert route.parse_selection(_reply(["C2"]), IDS, 20) == (("C2",), "because")
    assert route.parse_selection(_reply([]), IDS, 20) == ((), "because")
    assert route.parse_selection(_reply(["C3", "C1"]), IDS, 20) == (("C3", "C1"), "because")


@pytest.mark.parametrize(
    "content",
    [
        _reply(["C9"]),
        _reply(["C1", "C1"]),
        _reply([1]),
        _reply("C1"),
        _reply(["C1", "C2", "C3", "C1"]),
        _reply(["C1"], ""),
        _reply(["C1"], "   "),
        _reply(["C1"], "x" * 21),
        _reply(["C1"], 5),
        '{"picks":["C1"]}',
        '{"picks":["C1"],"reason":"r","extra":1}',
        '{"picks":["C1"],"picks":[],"reason":"r"}',
        '{"picks":[NaN],"reason":"r"}',
        "[]",
        "not json",
        "",
    ],
)
def test_an_invalid_reply_is_refused(content: str) -> None:
    assert route.parse_selection(content, IDS, 20) is None


def test_a_reply_above_the_size_bound_is_refused() -> None:
    assert route.parse_selection(_reply([], "x" * 70_000), IDS, 100_000) is None
    assert route.parse_selection(123, IDS, 20) is None  # type: ignore[arg-type]


# --- scoring ---------------------------------------------------------------------------------


def test_negatives_count_any_pick_as_a_false_match() -> None:
    negative = _item("neg_easy", ())
    assert route.judge(negative, [], [])["kind"] == "correct_none"
    assert route.judge(negative, ["c1"], ["c1"])["kind"] == "false_match"
    assert route.judge(_item("ctx_none", (), "x"), ["c1"], ["c1"])["kind"] == "false_match"


def test_positives_need_a_non_empty_subset_of_the_accepted_concepts() -> None:
    one = _item("pos_exact", ("c1",))
    assert route.judge(one, ["c1"], ["c1", "c2"])["kind"] == "correct"
    assert route.judge(one, [], ["c1"])["kind"] == "miss"
    wrong = route.judge(one, ["c2"], ["c2"])
    assert wrong["kind"] == "wrong_pick" and wrong["wrong"] == ["c2"]
    assert route.judge(one, ["c1", "c2"], ["c1", "c2"])["kind"] == "wrong_pick"
    assert route.judge(one, [], ["c2"])["gold_in_pool"] is False
    both = _item("amb_sibling", ("c1", "c2"))
    assert route.judge(both, ["c2"], ["c2"])["kind"] == "correct"
    assert route.judge(both, ["c3"], ["c3"])["kind"] == "wrong_pick"


def test_open_and_window_items_are_report_only() -> None:
    assert route.judge(_item("ctx_open", ()), ["c1"], ["c1"])["kind"] == "report_only"
    assert route.judge(_item("window", ()), [], [])["kind"] == "report_only"


BAR = {"max_false_matches": 0, "min_core_recall": 0.7, "gate_classes": ["pos_exact"]}


def _scenario(correct: int, false_matches: int, failed: int = 0) -> dict[str, Any]:
    gate = [route.Item(f"g{i}", "frozen", "r", "r", "pos_exact", (f"c{i}",)) for i in range(10)]
    negatives = [route.Item(f"n{i}", "frozen", "r", "r", "neg_easy", ()) for i in range(4)]
    records: dict[str, dict[str, Any]] = {}
    for index, item in enumerate(gate):
        ok = index < correct
        records[item.item_id] = {
            "status": "failed" if index < failed else "parsed",
            "pool_ids": [f"c{index}", "x"],
            "picks": [f"c{index}"] if ok else [],
        }
    for index, item in enumerate(negatives):
        records[item.item_id] = {
            "status": "parsed",
            "pool_ids": ["x"],
            "picks": ["x"] if index < false_matches else [],
        }
    concepts = {"x": route.ConceptText("x", "X", "", "n")}
    return route.select_report([*gate, *negatives], records, concepts, BAR, 0.95)


def test_the_gate_passes_only_with_no_false_match_and_enough_recall() -> None:
    assert _scenario(7, 0)["gate"]["passes"] is True
    assert _scenario(7, 0)["gate"]["core_recall"]["count"] == 7
    below = _scenario(6, 0)["gate"]
    assert below["passes"] is False and below["failing_reasons"] == ["core_recall_below_bar"]
    false = _scenario(10, 1)["gate"]
    assert false["passes"] is False and false["failing_reasons"] == ["false_matches_above_bar"]
    assert false["false_matches"] == 1


def test_a_failed_call_never_passes() -> None:
    gate = _scenario(10, 0, failed=1)["gate"]
    assert gate["passes"] is False
    assert "calls_failed" in gate["failing_reasons"] and gate["failed_calls"] == 1


def test_wrong_sibling_errors_name_the_gold_and_the_picked_concept() -> None:
    gate = [route.Item("g", "frozen", "r", "r", "pos_exact", ("c1",))]
    records = {"g": {"status": "parsed", "pool_ids": ["c1", "c2"], "picks": ["c2"]}}
    concepts = {"c2": route.ConceptText("c2", "Sibling", "", "n")}
    report = route.select_report(gate, records, concepts, BAR, 0.95)
    assert report["wrong_sibling_errors"] == [
        {"query_id": "g", "gold": ["c1"], "wrong": ["c2"], "labels": ["Sibling"]}
    ]
    assert report["classes"]["pos_exact"]["wrong_pick"] == 1


def test_the_pool_report_counts_coverage_and_top1_errors() -> None:
    items = [
        route.Item("a", "frozen", "r", "r", "pos_exact", ("c1",)),
        route.Item("b", "frozen", "r", "r", "pos_fold", ("c2",)),
        route.Item("n", "frozen", "r", "r", "neg_easy", ()),
    ]
    ranking = {
        "a": [("c1", 0.9), ("c2", 0.1)],
        "b": [("c1", 0.8), ("c2", 0.6)],
        "n": [("c1", 0.7), ("c2", 0.1)],
    }
    concepts = {c: route.ConceptText(c, c.upper(), "", "n") for c in ("c1", "c2")}
    report = route.pool_report(
        items, {"E1": ranking}, concepts, [1, 2], [None, 0.65], 0.95, ["pos_exact", "pos_fold"]
    )["E1"]
    grid = {(g["k"], g["threshold"]): g["hits"] for g in report["grid"]}
    assert grid == {(1, None): 1, (1, 0.65): 1, (2, None): 2, (2, 0.65): 1}
    assert report["top1_errors"][0]["query_id"] == "b" and report["top1_errors"][0]["top1"] == "c1"
    assert report["classes"]["pos_exact"]["gold_in_top_k"] == {"1": 1, "2": 1}
    sizes = {(s["k"], s["threshold"]): s["non_empty"] for s in report["negative_pool_sizes"]}
    assert sizes[(1, None)] == 1 and sizes[(1, 0.65)] == 1 and sizes[(2, 0.65)] == 1


# --- pre-registration binding -------------------------------------------------------------------


def _prereg() -> dict[str, Any]:
    return {
        "created_utc": "t",
        "pool": {"k": 3, "threshold": None},
        "grids": {},
        "coverage_target": 0.9,
        "pass_bar": BAR,
        "selection": {"prompt_sha256": "p" * 64},
        "inputs": {"a": "1"},
        "tuning_set_notice": "n",
    }


def test_the_preregistration_binds_its_inputs_and_the_prompt() -> None:
    route.preregistration_bindings(_prereg(), {"a": "1"}, "p" * 64)
    with pytest.raises(route.RouteError, match="input changed"):
        route.preregistration_bindings(_prereg(), {"a": "2"}, "p" * 64)
    with pytest.raises(route.RouteError, match="prompt changed"):
        route.preregistration_bindings(_prereg(), {"a": "1"}, "q" * 64)
    extra = {**_prereg(), "k": 1}
    with pytest.raises(route.RouteError, match="keys differ"):
        route.preregistration_bindings(extra, {"a": "1"}, "p" * 64)


def test_a_missing_or_altered_preregistration_file_is_refused(tmp_path: Path) -> None:
    with pytest.raises(route.RouteError, match="missing"):
        route.load_preregistration(tmp_path / "absent.json", "0" * 64)
    path = tmp_path / "p.json"
    path.write_text("{}", encoding="utf-8")
    with pytest.raises(route.RouteError, match="sha256"):
        route.load_preregistration(path, "0" * 64)
    assert route.load_preregistration(path, _sha(path)) == {}


# Command glue with a labelled VLM double.


class _Project:
    """A scratch project root with copies of the frozen sets and synthetic run directories."""

    def __init__(self, root: Path, negative_score: float) -> None:
        self.root = root
        self.paths = {}
        for name, source in FILES.items():
            target = root / "evaluation-data" / source.name
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy(source, target)
            self.paths[name] = target
        self.vlm = root / "configs" / "evaluation" / "vlm.local.yaml"
        self.vlm.parent.mkdir(parents=True, exist_ok=True)
        self.vlm.write_text("vlm: profile\n", encoding="utf-8")
        reports = store_root(root) / "reports"
        self.items = route.load_items(
            self.paths["queryset"],
            _sha(self.paths["queryset"]),
            self.paths["context"],
            _sha(self.paths["context"]),
            self.paths["window"],
            _sha(self.paths["window"]),
        )
        self.concepts = route.load_concept_csv(self.paths["concepts"], _sha(self.paths["concepts"]))
        self.restore_dir = reports / "restore"
        rows = [
            {
                "item_id": i.item_id,
                "text_sha256": sha256_bytes(i.text.encode()),
                "status": "not_eligible",
                "restored_text": None,
                "input_tokens": None,
                "output_tokens": None,
                "latency_seconds": None,
            }
            for i in self.items
        ]
        meta = {"statuses": {"not_eligible": len(rows)}, "timing": {}}
        write_bound(self.restore_dir, cli.RESTORATIONS_NAME, rows, meta)
        ids = [c.concept_id for c in self.concepts]
        ranking_rows = []
        for item in self.items:
            gold = item.expected[0] if item.expected else None
            for arm in ("E1", "E2"):
                if gold:
                    order = [gold, *[c for c in ids if c != gold]]
                    scores = [0.8] + [0.1] * (len(ids) - 1)
                else:
                    order = ids
                    scores = [negative_score] + [0.1] * (len(ids) - 1)
                ranking_rows.append(
                    {
                        "item_id": item.item_id,
                        "arm": arm,
                        "text_sha256": "x",
                        "ranked": [[c, s] for c, s in zip(order, scores, strict=True)],
                    }
                )
        self.pool_dir = reports / "pool"
        write_bound(self.pool_dir, cli.RANKINGS_NAME, ranking_rows, {})

    def arguments(self, **extra: Any) -> argparse.Namespace:
        values: dict[str, Any] = {
            "project_root": str(self.root),
            "queryset": str(self.paths["queryset"]),
            "queryset_sha256": _sha(self.paths["queryset"]),
            "context": str(self.paths["context"]),
            "context_sha256": _sha(self.paths["context"]),
            "window": str(self.paths["window"]),
            "window_sha256": _sha(self.paths["window"]),
            "concepts": str(self.paths["concepts"]),
            "concepts_sha256": _sha(self.paths["concepts"]),
            "restorations_dir": str(self.restore_dir),
            "pool_dir": str(self.pool_dir),
            "vlm_profile": str(self.vlm),
            "vlm_stage": "planner",
        }
        return argparse.Namespace(**{**values, **extra})


def _bar_arguments(**override: Any) -> dict[str, Any]:
    values: dict[str, Any] = {
        "gate_classes": list(V1_GATE_CLASSES),
        "max_false_matches": 0,
        "min_core_recall": 0.7,
        "confidence": 0.95,
        "prompt_id": route.SELECTION_PROMPT_ID,
        "pick_relations": (),
        "max_reason_characters": 160,
        "local_attempts": 1,
        "set_notice": "tuning set",
    }
    return {**values, **override}


def _preregister(project: _Project, **override: Any) -> tuple[Path, dict[str, Any]]:
    output = project.root / "prereg.json"
    result = cli.command_preregister(
        project.arguments(
            ks=[1, 2, 3, 5, 8],
            thresholds=[None, 0.3, 0.6],
            coverage_target=0.9,
            output=str(output),
            **_bar_arguments(**override),
        )
    )
    return output, result


def _select_arguments(project: _Project, prereg: Path, sha: str, name: str) -> argparse.Namespace:
    return project.arguments(
        preregistration=str(prereg),
        preregistration_sha256=sha,
        output_dir=str(store_root(project.root) / "reports" / name),
        run_id="test",
        chunk_calls=8,
        cool_down_seconds=0.0,
        call_timeout_seconds=5.0,
    )


def _first_pick(
    _arguments: argparse.Namespace,
    _root: Path,
    calls: Sequence[tuple[str, str, Sequence[str]]],
    *,
    max_reason_characters: int,
    attempts: int,
    prompt: Any,
    pick_relations: Sequence[str],
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    results = [
        {
            "key": k,
            "status": "parsed",
            "picks": ["C1"],
            "reason": "r",
            "relations": {},
            "latency_seconds": 0.1,
            "attempts": [],
        }
        for k, _, _ in calls
    ]
    return results, {"startup_seconds": 1.0}


def test_preregister_fixes_the_pool_from_the_e2_curve_and_is_written_once(tmp_path: Path) -> None:
    project = _Project(tmp_path, negative_score=0.2)
    output, result = _preregister(project)
    prereg = json.loads(output.read_text(encoding="utf-8"))
    assert (result["k"], result["threshold"]) == (1, 0.6)
    assert prereg["pool"]["hits"] == prereg["pool"]["trials"] == 63
    assert prereg["selection"]["prompt_sha256"] == route.SELECTION_PROMPT_SHA256
    assert set(prereg) == set(route.PREREG_KEYS)
    with pytest.raises(route.RouteError, match="written once"):
        _preregister(project)


def test_select_runs_the_double_scores_it_and_reports_a_pass(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    project = _Project(tmp_path, negative_score=0.2)
    prereg, _ = _preregister(project)
    monkeypatch.setattr(cli, "_run_calls", _first_pick)
    sha = _sha(prereg)
    summary = cli.command_select(_select_arguments(project, prereg, sha, "select"))
    # Negatives score 0.2 < the pre-registered 0.6, so they never reach the VLM.
    assert summary["no_pool"] >= 86 and summary["failed"] == 0
    reports = store_root(project.root) / "reports"
    result = cli.command_report(
        project.arguments(
            preregistration=str(prereg),
            preregistration_sha256=sha,
            selections_dir=str(reports / "select"),
            output_dir=str(reports / "final"),
        )
    )
    assert result["verdict"] == "PASS"
    assert result["gate"]["false_matches"] == 0 and result["gate"]["core_correct"] == 63


def test_select_fails_the_bar_when_negatives_reach_the_pool(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    project = _Project(tmp_path, negative_score=0.7)
    prereg, _ = _preregister(project)
    monkeypatch.setattr(cli, "_run_calls", _first_pick)
    sha = _sha(prereg)
    cli.command_select(_select_arguments(project, prereg, sha, "select"))
    reports = store_root(project.root) / "reports"
    result = cli.command_report(
        project.arguments(
            preregistration=str(prereg),
            preregistration_sha256=sha,
            selections_dir=str(reports / "select"),
            output_dir=str(reports / "final"),
        )
    )
    assert result["verdict"] == "FAIL"
    assert result["gate"]["false_matches"] == 86
    assert result["gate"]["failing_reasons"] == ["false_matches_above_bar"]


def _no_call(*_args: Any, **_kwargs: Any) -> Any:
    raise AssertionError("the VLM must not be called")


def test_select_refuses_before_any_call_without_a_valid_preregistration(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    project = _Project(tmp_path, negative_score=0.2)
    prereg, _ = _preregister(project)
    sha = _sha(prereg)
    monkeypatch.setattr(cli, "_run_calls", _no_call)
    with pytest.raises(route.RouteError, match="missing"):
        cli.command_select(_select_arguments(project, tmp_path / "absent.json", sha, "a"))
    with pytest.raises(route.RouteError, match="sha256"):
        cli.command_select(_select_arguments(project, prereg, "0" * 64, "b"))
    # An input changed after the pre-registration: the VLM profile bytes.
    project.vlm.write_text("vlm: other\n", encoding="utf-8")
    with pytest.raises(route.RouteError, match="input changed"):
        cli.command_select(_select_arguments(project, prereg, sha, "c"))


def test_select_refuses_when_the_rankings_changed_after_the_preregistration(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    project = _Project(tmp_path, negative_score=0.2)
    prereg, _ = _preregister(project)
    sha = _sha(prereg)
    monkeypatch.setattr(cli, "_run_calls", _no_call)
    rankings = project.pool_dir / cli.RANKINGS_NAME
    rankings.write_bytes(rankings.read_bytes() + b"\n")
    with pytest.raises(route.RouteError, match="rankings changed"):
        cli.command_select(_select_arguments(project, prereg, sha, "d"))


def test_select_refuses_when_the_vlm_stage_differs_from_the_preregistration(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    project = _Project(tmp_path, negative_score=0.2)
    prereg, _ = _preregister(project)
    sha = _sha(prereg)
    monkeypatch.setattr(cli, "_run_calls", _no_call)
    arguments = _select_arguments(project, prereg, sha, "e")
    arguments.vlm_stage = "prompt_enhancer"
    with pytest.raises(route.RouteError, match="input changed"):
        cli.command_select(arguments)


def test_restorations_must_cover_exactly_the_items_and_their_texts(tmp_path: Path) -> None:
    project = _Project(tmp_path, negative_score=0.2)
    with pytest.raises(route.RouteError, match="exactly"):
        cli.load_restorations(project.restore_dir, project.items[:-1])
    changed = [
        route.Item(i.item_id, i.set_name, i.raw, i.text + "x", i.klass, i.expected)
        for i in project.items
    ]
    with pytest.raises(route.RouteError, match="not bound"):
        cli.load_restorations(project.restore_dir, changed)
    rows, digest = cli.load_restorations(project.restore_dir, project.items)
    assert len(rows) == 203 and len(digest) == 64
    assert cli.effective_text(project.items[0], rows[project.items[0].item_id]) is None
    restored = {"status": "restored", "restored_text": "Phở  BÒ"}
    assert cli.effective_text(project.items[0], restored) == "phở bò"


# Command line.


def test_every_option_of_every_command_is_required() -> None:
    parser = cli._parser()
    subparsers = next(a for a in parser._actions if isinstance(a, argparse._SubParsersAction))
    assert set(subparsers.choices) == {
        "concept-texts",
        "freeze-window-prompts",
        "restore",
        "embed",
        "pool",
        "smoke",
        "preregister",
        "preregister-fixed-pool",
        "select",
        "report",
        "claude-preregister",
        "claude-select",
        "claude-report",
    }
    for name, child in subparsers.choices.items():
        options = [a for a in child._actions if a.option_strings and a.dest != "help"]
        assert options, name
        assert all(option.required for option in options), name
        with pytest.raises(SystemExit):
            parser.parse_args([name])


def test_the_grid_arguments_parse_none_and_numbers() -> None:
    assert cli._parse_thresholds("none,0.30,0.5") == [None, 0.3, 0.5]
    assert cli._parse_ints("1,2,8") == [1, 2, 8]
