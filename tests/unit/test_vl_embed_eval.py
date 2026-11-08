"""The T-VL-EMBED evaluation driver: query set, fusion, slices and verdict (CPU only).

Evidence class: ``unit``. No model, store or image is touched; the driver's pure parts are fed
synthetic vectors and tables. The pre-registered shape of the query set is pinned here so an edit to
it after the freeze is a visible test change as well as a hash change.
"""

from __future__ import annotations

import json
from collections import Counter
from pathlib import Path
from typing import Any

import numpy as np
import pytest

from scripts.retrieval_eval import vl_embed_eval as ev
from scripts.retrieval_eval.vl_embed_queries import (
    QuerySetError,
    fold,
    mix_family,
)
from tests.support.vl_embed_plan import PER_CONCEPT, PLAN, QUERIES, build_rows, validate_rows

LABELS = {concept: [f"label {concept}"] for concept in QUERIES}


def test_the_query_set_has_the_pre_registered_shape() -> None:
    rows = build_rows()

    assert len(QUERIES) == 27 and len(rows) == 27 * PER_CONCEPT == 378
    assert [row["query_id"] for row in rows] == [f"vlq-{i:04d}" for i in range(1, 379)]
    for concept, items in QUERIES.items():
        tags = Counter(("mixed" if tag.startswith("mix:") else tag) for tag, _ in items)
        assert tags["vi"] == 2 and tags["vi_plain"] == 1 and tags["en"] == 2
        assert tags["mixed"] == 7
        assert sum(tags.values()) == PER_CONCEPT, concept
    languages = Counter(row["language"] for row in rows)
    assert languages["mixed"] == 189 and languages["vi"] == 54 and languages["vi_plain"] == 27
    families = {row["mix_family"] for row in rows if row["mix_family"]}
    # Mixing is not limited to Vietnamese-English: pairs without Vietnamese are covered too.
    assert len(families) >= 20 and {"en+zh", "en+th", "en+ja", "ja+zh"} <= families
    assert all(row["mix_family"] is None for row in rows if row["language"] != "mixed")


def test_the_query_set_passes_its_own_validation_and_is_deterministic() -> None:
    first = build_rows()
    validate_rows(first, LABELS, ["concept-", ".png"])
    assert first == build_rows()


def test_mix_family_is_the_sorted_code_string() -> None:
    assert mix_family("mix:vi+en") == "en+vi"
    assert mix_family("mix:zh+ja+ko") == "ja+ko+zh"
    assert mix_family("vi") is None


def test_validation_refuses_leaks_duplicates_and_a_changed_concept_set() -> None:
    rows = build_rows()
    with pytest.raises(QuerySetError, match="names an id"):
        validate_rows(rows, LABELS, [str(rows[0]["text"])[:12]])
    named = {**LABELS, "concept-1321bfc6ce2d84f6": [str(rows[0]["text"])]}
    with pytest.raises(QuerySetError, match="stored label"):
        validate_rows(rows, named, [])
    with pytest.raises(QuerySetError, match="duplicate"):
        validate_rows([*rows, rows[0]], LABELS, [])
    with pytest.raises(QuerySetError, match="concept set"):
        validate_rows(rows, {**LABELS, "concept-extra": ["x"]}, [])


def test_fold_uses_generic_unicode_without_language_transliteration() -> None:
    assert fold("Cầu  Vàng Đà Nẵng") == "cau vang đa nang"


def _scores(values: list[float]) -> Any:
    return np.asarray(values, dtype=np.float64)


def test_outcomes_rank_assets_and_concepts_with_deterministic_ties() -> None:
    concepts = ["c1", "c1", "c2", "c3"]
    scores = _scores([[0.2, 0.2, 0.9, 0.1], [0.5, 0.4, 0.1, 0.0]])
    out = ev._query_outcomes(scores, None, concepts, ["c1", "c1"], np.ones(4, bool))

    assert out[0]["asset_rank"] == 2 and out[0]["concept_rank"] == 2
    assert out[1]["asset_rank"] == 1 and out[1]["concept_rank"] == 1
    # An ineligible asset leaves the ranking.
    only = np.array([False, True, True, True])
    assert ev._query_outcomes(scores, None, concepts, ["c1", "c1"], only)[1]["asset_rank"] == 1


def test_summary_reports_the_count_beside_every_rate_in_every_slice() -> None:
    queries = [
        {"language": "vi", "mix_family": None},
        {"language": "mixed", "mix_family": "en+vi"},
        {"language": "mixed", "mix_family": "en+zh"},
    ]
    outcomes = [
        {"asset_rank": 1, "concept_rank": 1, "top_score": 0.9},
        {"asset_rank": 3, "concept_rank": 2, "top_score": 0.5},
        {"asset_rank": None, "concept_rank": None, "top_score": 0.1},
    ]
    table = ev._summarise(queries, outcomes, ["fit", "confirm", "confirm"], 0.95, plan=PLAN)

    assert table["all|overall"]["queries"] == 3
    assert table["all|overall"]["asset"]["recall_at_1"]["count"] == 1
    assert table["all|overall"]["asset"]["recall_at_5"]["count"] == 2
    assert table["confirm|mixed"]["queries"] == 2
    assert (
        table["all|mixed_with_vi"]["queries"] == 1 and table["all|mixed_without_vi"]["queries"] == 1
    )
    assert table["all|vietnamese"]["queries"] == 1
    assert table["all|mix_family:en+zh"]["asset"]["recall_at_5"]["count"] == 0
    assert table["all|overall"]["wrong_top1"]["count"] == 2
    for entry in table.values():
        assert entry["asset"]["recall_at_1"]["trials"] == entry["queries"]


def _table(first: float, fifth: float, n: int = 20, upper: float | None = None) -> dict[str, Any]:
    rate = {"rate": first}
    return {
        "queries": n,
        "asset": {
            "recall_at_1": rate,
            "recall_at_5": {"rate": fifth, "upper": fifth if upper is None else upper},
            "mrr": 0.5,
        },
        "wrong_top1": {"rate": 1.0 - first},
    }


REQUIRED = ["overall", "vietnamese", "lang:vi", "lang:vi_plain", "lang:en"]


def _tables(
    a0: tuple[float, float], a1: tuple[float, float], upper: float | None = None
) -> dict[str, Any]:
    keys = (*REQUIRED, "mix_family:en+fr")
    return {
        "a0": {f"confirm|{k}": _table(*a0) for k in keys},
        "a1_2048": {f"confirm|{k}": _table(*a1, upper=upper) for k in keys},
    }


def test_verdict_passes_only_when_every_frozen_check_holds() -> None:
    better = ev._verdict(_tables((0.5, 0.8), (0.6, 0.9)), 0.02, 10, REQUIRED, plan=PLAN)["a1_2048"]
    assert better["text_default_candidate"]
    assert not better["slices_more_than_margin_worse_need_written_cause"]
    worse_first = ev._verdict(_tables((0.6, 0.8), (0.5, 0.9)), 0.02, 10, REQUIRED, plan=PLAN)[
        "a1_2048"
    ]
    assert not worse_first["text_default_candidate"]
    worse_fifth = ev._verdict(_tables((0.5, 0.9), (0.6, 0.8)), 0.02, 10, REQUIRED, plan=PLAN)[
        "a1_2048"
    ]
    assert not worse_fifth["text_default_candidate"]
    written = worse_fifth["slices_more_than_margin_worse_need_written_cause"]
    assert {item["slice"] for item in written} == {*REQUIRED, "mix_family:en+fr"}


def test_a_required_slice_below_the_minimum_or_missing_fails_the_rule() -> None:
    tiny = _tables((0.5, 0.9), (0.6, 0.95))
    tiny["a1_2048"]["confirm|lang:vi"]["queries"] = 5
    result = ev._verdict(tiny, 0.02, 10, REQUIRED, plan=PLAN)["a1_2048"]
    assert not result["text_default_candidate"]
    assert result["missing_required_slices"] == ["lang:vi"]
    absent = _tables((0.5, 0.9), (0.6, 0.95))
    del absent["a0"]["confirm|mix_family:en+fr"]
    # A slice outside the required list never blocks, whatever it holds.
    assert ev._verdict(absent, 0.02, 10, REQUIRED, plan=PLAN)["a1_2048"]["text_default_candidate"]
    widened = [*REQUIRED, "mix_family:en+fr"]
    assert not ev._verdict(absent, 0.02, 10, widened, plan=PLAN)["a1_2048"][
        "text_default_candidate"
    ]


def test_a_regression_whose_upper_bound_stays_below_the_baseline_blocks() -> None:
    family = "mix_family:en+fr"
    required = [*REQUIRED, family]

    def tables(upper: float) -> dict[str, Any]:
        built = _tables((0.5, 0.9), (0.6, 0.9))
        # Only the family slice is worse: within the margin by point rate (0.89 >= 0.88).
        built["a1_2048"][f"confirm|{family}"] = _table(0.6, 0.89, upper=upper)
        return built

    # The bound stays below the baseline rate: a blocker even though the margin is not exceeded.
    result = ev._verdict(tables(0.895), 0.02, 10, required, plan=PLAN)["a1_2048"]
    assert not result["slices_more_than_margin_worse_need_written_cause"]
    assert [item["slice"] for item in result["blocking_regressions"]] == [family]
    assert not result["text_default_candidate"]
    # A wide interval that still reaches the baseline rate is not a blocker.
    wide = ev._verdict(tables(0.97), 0.02, 10, required, plan=PLAN)["a1_2048"]
    assert not wide["blocking_regressions"]
    assert wide["text_default_candidate"]
    # A slice outside the required list is never a blocker.
    unrequired = ev._verdict(tables(0.895), 0.02, 10, REQUIRED, plan=PLAN)["a1_2048"]
    assert not unrequired["blocking_regressions"]


def test_the_image_channel_needs_to_beat_both_text_arms_and_not_raise_wrong_top1() -> None:
    tables = _tables((0.5, 0.8), (0.6, 0.9))
    tables["a3_2048"] = {k: _table(0.7, 0.95) for k in tables["a1_2048"]}
    verdict = ev._verdict(tables, 0.02, 10, REQUIRED, plan=PLAN)
    assert verdict["a3_2048"]["image_channel_default_on_candidate"]
    tables["a3_2048"] = {k: _table(0.55, 0.95) for k in tables["a1_2048"]}
    verdict = ev._verdict(tables, 0.02, 10, REQUIRED, plan=PLAN)
    assert not verdict["a3_2048"]["image_channel_default_on_candidate"]
    # A required slice missing from the channel arm fails it.
    tables["a3_2048"] = {k: _table(0.7, 0.95) for k in tables["a1_2048"]}
    del tables["a3_2048"]["confirm|lang:vi"]
    verdict = ev._verdict(tables, 0.02, 10, REQUIRED, plan=PLAN)
    assert not verdict["a3_2048"]["image_channel_default_on_candidate"]


def test_normalised_slices_renormalise_and_refuse_a_zero_vector() -> None:
    matrix = np.array([[3.0, 4.0, 12.0], [0.0, 3.0, 4.0]])
    sliced = ev._normalised(matrix, 2)
    assert np.allclose(np.linalg.norm(sliced[0]), 1.0)
    with pytest.raises(ev.EvaluationError):
        ev._normalised(np.array([[0.0, 0.0, 1.0]]), 2)


def _freeze_fixture(run: Path) -> dict[str, str]:
    run.mkdir()
    files = {}
    for name in ev._FROZEN:
        (run / name).write_bytes(name.encode())
        files[name] = ev._sha256(name.encode())
    manifest = {"kind": ev.FREEZE_KIND, "files": files, "code": ev._code_hashes()}
    (run / ev.FREEZE_NAME).write_text(json.dumps(manifest), encoding="utf-8")
    return files


def test_a_frozen_file_that_changed_is_refused(tmp_path: Path) -> None:
    run = tmp_path / "run"
    files = _freeze_fixture(run)

    assert ev.verify_freeze(run)["files"] == files
    (run / ev.QUERIES_NAME).write_bytes(b"edited")
    with pytest.raises(ev.EvaluationError, match="changed after the freeze"):
        ev.verify_freeze(run)


def test_a_changed_scoring_code_or_an_old_freeze_kind_is_refused(tmp_path: Path) -> None:
    run = tmp_path / "run"
    _freeze_fixture(run)
    manifest = json.loads((run / ev.FREEZE_NAME).read_text(encoding="utf-8"))
    manifest["code"]["vl_embed_scoring.py"] = "0" * 64
    (run / ev.FREEZE_NAME).write_text(json.dumps(manifest), encoding="utf-8")
    with pytest.raises(ev.EvaluationError, match=r"code file vl_embed_scoring\.py changed"):
        ev.verify_freeze(run)
    manifest["kind"] = "vl-embed-freeze-v1"
    (run / ev.FREEZE_NAME).write_text(json.dumps(manifest), encoding="utf-8")
    with pytest.raises(ev.EvaluationError, match="not a v3 freeze"):
        ev.verify_freeze(run)


def test_a_frozen_file_is_never_rewritten(tmp_path: Path) -> None:
    target = tmp_path / "corpus.json"
    ev._write_readonly(target, b"{}")
    with pytest.raises(ev.EvaluationError):
        ev._write_readonly(target, b"{}")


def test_the_knowledge_heads_are_read_through_the_qualified_sqlite_driver(tmp_path: Path) -> None:
    from image_correction.sqlite_driver import SqliteDriver, SqlitePolicy

    # A fixture-only policy: the stdlib engine with an explicit accepted-risk reason.
    policy = SqlitePolicy("stdlib", "3.0.0", "unit fixture, not a deployment policy")
    database = tmp_path / "knowledge.sqlite3"
    connection = SqliteDriver(policy).connect(str(database))
    connection.executescript(
        "CREATE TABLE knowledge_heads (version_id INTEGER);"
        "CREATE TABLE knowledge_records (version_id INTEGER, record_kind TEXT, record_json TEXT);"
        "INSERT INTO knowledge_heads VALUES (1);"
        "INSERT INTO knowledge_records VALUES (1, 'concept', '{\"record_id\": \"c1\"}');"
        "INSERT INTO knowledge_records VALUES (2, 'concept', '{\"record_id\": \"stale\"}');"
    )
    connection.commit()
    connection.close()

    heads = ev._load_heads(database, policy)

    assert heads == {"concept": [{"record_id": "c1"}]}
    with pytest.raises(ev.EvaluationError, match="missing"):
        ev._load_heads(tmp_path / "absent.sqlite3", policy)


def test_the_fusion_grid_and_protocol_are_frozen_values() -> None:
    assert len(ev._grid(PLAN)) == 27
    assert PLAN.model_dump(mode="json")["fusion_grid"] == PLAN.fusion_grid.model_dump(mode="json")
    assert "Adopt rule" in ev.spec_document(PLAN)
