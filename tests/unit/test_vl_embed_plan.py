"""CPU synthetic policy tests; declared language metadata is never live model evidence."""

import hashlib
import json
import random
from argparse import Namespace
from types import SimpleNamespace

import pytest
from hypothesis import given
from hypothesis import strategies as st
from pydantic import ValidationError

from scripts.retrieval_eval import vl_embed_eval as ev
from scripts.retrieval_eval.vl_embed_extension import slice_names
from scripts.retrieval_eval.vl_embed_plan import EvaluationPlan, load_plan, load_queries
from scripts.retrieval_eval.vl_embed_queries import QuerySetError, validate_rows
from tests.support.vl_embed_plan import DATA, PLAN


def encoded_rows(rows):
    return "".join(
        json.dumps(row, ensure_ascii=False, sort_keys=True) + "\n" for row in rows
    ).encode()


@pytest.mark.parametrize("key", EvaluationPlan.model_fields)
def test_every_plan_choice_is_required(key):
    raw = PLAN.model_dump(mode="json")
    del raw[key]
    with pytest.raises(ValidationError):
        EvaluationPlan.model_validate(raw)


def test_external_rows_preserve_the_original_migration_witness():
    # Exact pre-removal export, including original ids, text, clusters and metadata.
    assert hashlib.sha256(encoded_rows(DATA)).hexdigest() == PLAN.query_sha256
    assert len(DATA) == 934


def alternative(tmp_path):
    codes = ["tr", "ar", "uk", "sw"]
    ids = ["c-one", "c-two"]
    random.Random(13).shuffle(ids)
    rows = []

    def row(text, language, concept, block, kind="positive", cluster=None, family=None):
        rows.append(
            {
                "query_id": f"vlq-{len(rows) + 1:04d}",
                "concept_id": concept,
                "position": None,
                "text": text,
                "language": language,
                "mix_family": family,
                "block": block,
                "kind": kind,
                "cluster": cluster,
            }
        )

    row("synthetic first subject", "tr", "c-one", "base")
    row("synthetic second subject", "ar", "c-two", "base")
    family = "+".join(sorted(codes))
    row("synthetic confirm subject first", "mixed", ids[1], "extension", family=family)
    row("synthetic confirm subject second", "mixed", ids[1], "extension", family=family)
    for kind in ("no_match", "near_miss"):
        for index in range(2):
            row(f"synthetic negative {kind} {index}", "uk", None, "n059", kind, f"{kind}-{index}")
    raw = PLAN.model_dump(mode="json")
    raw.update(
        seed=13,
        fit_concepts=1,
        negative_fit_clusters=2,
        query_file="configs/queries.jsonl",
        query_sha256=hashlib.sha256(encoded_rows(rows)).hexdigest(),
        language_codes=codes,
        language_aliases={},
        tag_groups=dict.fromkeys(codes, "declared") | {"mixed": "declared"},
        base_shape={"declared": 1},
        min_query_characters=1,
        max_query_characters=300,
        max_mix_languages=4,
        extension_cells={family: 2},
        negative_counts={"no_match": 2, "near_miss": 2},
        slice_groups=[
            {"name": "quad", "scope": "mixed", "languages_any": [], "languages_none": []}
        ],
        required_slices=["overall", "quad", f"mix_family:{family}"],
        text_point_checks={"whole": "overall", "declared": "quad"},
        image_point_slices=["overall", "quad"],
        ks=[2, 3],
        gate_k=3,
        fit_objectives=["mrr", "recall_at_2"],
        language_min_queries=1,
        native_dimensions=6,
        slice_dimensions=[4, 2],
        fusion_grid={"rrf_k": [7], "image_weight": [0.75], "top_k": [2]},
        n059={"false_accept_bound": 0.15, "min_no_match": 1, "min_near_miss": 1},
    )
    configs = tmp_path / "configs"
    configs.mkdir()
    (configs / "queries.jsonl").write_bytes(encoded_rows(rows))
    (configs / "plan.json").write_text(json.dumps(raw), encoding="utf-8")
    corpus = {
        "concepts": [
            {
                "concept_id": concept,
                "preferred_label": f"gold {concept}",
                "labels": [],
                "description": None,
            }
            for concept in ids
        ],
        "assets": [],
    }
    return load_plan(tmp_path, "configs/plan.json"), rows, corpus


def test_alternative_corpus_four_language_mix_and_policy_reach_real_consumers(tmp_path):
    plan, original, corpus = alternative(tmp_path)
    data = load_queries(tmp_path, plan)
    rows, split = ev.plan_queries(corpus, plan=plan, data=data)
    assert rows == original
    assert len(split["fit"]) == 1 and len(split["negative_clusters"]["fit"]) == 2
    assert "quad" in slice_names(rows[2], plan=plan)
    assert ev._grid(plan) == [{"rrf_k": 7, "image_weight": 0.75, "top_k": 2}]
    outcomes = [{"asset_rank": 2, "concept_rank": 2}, {"asset_rank": 3, "concept_rank": 3}]
    table = ev._summarise(rows[:2], outcomes, ["fit", "confirm"], plan.confidence, plan=plan)
    assert "recall_at_1" not in table["all|overall"]["asset"]
    assert table["all|overall"]["asset"]["recall_at_2"]["count"] == 1
    assert ev._score_key(outcomes, plan=plan) == (pytest.approx((1 / 2 + 1 / 3) / 2), 0.5)


def test_changed_actual_rows_not_a_global_table_drive_shape_refusal(tmp_path):
    plan, rows, corpus = alternative(tmp_path)
    labels = {row["concept_id"]: [row["preferred_label"]] for row in corpus["concepts"]}
    changed = [dict(row) for row in rows]
    changed[0]["block"] = "extension"
    with pytest.raises(QuerySetError, match="concept set"):
        validate_rows(changed, labels, [], plan=plan)
    changed = [dict(row) for row in rows]
    changed[0]["language"] = "mixed"
    changed[0]["mix_family"] = "ar+ar"
    with pytest.raises(QuerySetError, match="metadata"):
        validate_rows(changed, labels, [], plan=plan)


def test_missing_confirm_coverage_and_wrong_data_hash_refuse(tmp_path):
    plan, rows, corpus = alternative(tmp_path)
    with pytest.raises(ev.EvaluationError, match="cell counts"):
        ev.plan_queries(corpus, plan=plan, data=rows[:3] + rows[4:])
    (tmp_path / plan.query_file).write_bytes(b"[]\n")
    with pytest.raises(ValueError, match="digest"):
        load_queries(tmp_path, plan)


def test_freeze_binds_complete_plan_and_refuses_rewrite(tmp_path, monkeypatch):
    from image_correction import config

    plan, _rows, corpus = alternative(tmp_path)
    # Labelled store double; real freeze, containment, hashing and validation paths.
    knowledge = SimpleNamespace(store=SimpleNamespace(sqlite_policy=object()))
    monkeypatch.setattr(
        config,
        "load_runtime_settings",
        lambda *args: SimpleNamespace(settings=SimpleNamespace(knowledge=knowledge)),
    )
    monkeypatch.setattr(ev, "export_corpus", lambda *args: corpus)
    args = Namespace(
        root=tmp_path,
        out_dir="run",
        data_root="data",
        rights_class_uses="rights.json",
        profile="fixture.yaml",
        plan="configs/plan.json",
    )
    manifest = ev.command_freeze(args)
    run = tmp_path / "run"
    assert ev.verify_freeze(run) == manifest
    assert json.loads((run / ev.PROTOCOL_NAME).read_bytes()) == plan.model_dump(mode="json")
    with pytest.raises(ev.EvaluationError, match="exists"):
        ev.command_freeze(args)
    # Undo only the test-created readonly mode so normal pytest cleanup can remove it.
    for file in run.iterdir():
        file.chmod(0o600)


@pytest.mark.parametrize(
    "content", ['{"seed":1,"seed":2}', "[" * 65 + "0" + "]" * 65, '{"seed":NaN}']
)
def test_malformed_duplicate_deep_nonfinite_plan_refuses(tmp_path, content):
    (tmp_path / "configs").mkdir()
    (tmp_path / "configs/plan.json").write_text(content, encoding="utf-8")
    with pytest.raises(ValueError):
        load_plan(tmp_path, "configs/plan.json")


def test_outside_input_and_data_budget_refuse(tmp_path):
    plan, _, _ = alternative(tmp_path)
    with pytest.raises(ValueError, match="inside"):
        load_plan(tmp_path, "../plan.json")
    limited = EvaluationPlan.model_validate({**plan.model_dump(mode="json"), "max_data_bytes": 1})
    with pytest.raises(ValueError, match="byte budget"):
        load_queries(tmp_path, limited)


@given(st.sampled_from(["overall", "mixed", "lang:tr", "mix_family:tr+uk"]))
def test_custom_slice_cannot_inflate_coverage_by_shadowing_protocol(name):
    raw = PLAN.model_dump(mode="json")
    raw["slice_groups"][0]["name"] = name
    with pytest.raises(ValidationError, match="shadow"):
        EvaluationPlan.model_validate(raw)
