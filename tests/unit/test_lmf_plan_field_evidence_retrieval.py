"""Retrieval plan values at real CPU consumers, with labelled storage/scorer doubles."""

from __future__ import annotations

import asyncio
import hashlib
import json
from argparse import Namespace
from copy import deepcopy
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import numpy as np
import pytest

from image_correction import config, knowledge_runtime
from scripts.retrieval_eval import vl_embed_eval as ev
from scripts.retrieval_eval import vl_embed_extension as extension
from scripts.retrieval_eval.metrics import leak_matches
from scripts.retrieval_eval.vl_embed_plan import EvaluationPlan
from scripts.retrieval_eval.vl_embed_queries import QuerySetError, validate_rows
from tests.unit import test_vl_embed_plan as fixtures
from tests.unit.test_lmf_plan_field_evidence_validation import RETRIEVAL

# Existing synthetic fixture builder is untyped; its values are deliberately test-owned.
FIXTURES: Any = fixtures


def changed(**updates: Any) -> EvaluationPlan:
    return EvaluationPlan.model_validate({**deepcopy(RETRIEVAL), **updates})


def test_spec_and_labels_reach_frozen_artifacts(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    plan, _, corpus = FIXTURES.alternative(tmp_path)
    raw = plan.model_dump(mode="json")
    raw.update(
        spec_text="Test-owned alternate experiment specification.", labels="Alternate provenance."
    )
    (tmp_path / "configs/plan.json").write_text(json.dumps(raw), encoding="utf-8")
    monkeypatch.setattr(ev, "export_corpus", lambda *_: corpus)
    monkeypatch.setattr(
        config,
        "load_runtime_settings",
        lambda *_: SimpleNamespace(
            settings=SimpleNamespace(
                knowledge=SimpleNamespace(store=SimpleNamespace(sqlite_policy=None))
            )
        ),
    )
    manifest = ev.command_freeze(
        Namespace(
            root=tmp_path,
            out_dir="run",
            data_root="data",
            rights_class_uses="rights.json",
            profile="fixture.yaml",
            plan="configs/plan.json",
        )
    )
    run = tmp_path / "run"
    try:
        assert manifest["labels"] == "Alternate provenance."
        assert (run / ev.SPEC_NAME).read_text(encoding="utf-8").startswith(raw["spec_text"])
        assert json.loads((run / ev.PROTOCOL_NAME).read_bytes())["labels"] == raw["labels"]
    finally:
        for file in run.iterdir():
            file.chmod(0o600)


@pytest.mark.parametrize(
    "field,value,text,family",
    [
        ("min_query_characters", 1, "x", "en+fr"),
        ("max_query_characters", 500, "x" * 201, "en+fr"),
        ("min_mix_languages", 3, "Test-owned metadata fixture", "en+fr"),
    ],
    ids=["C033", "C034", "C035"],
)
def test_query_bounds_reach_validation(field: str, value: int, text: str, family: str) -> None:
    row = {
        "query_id": "q",
        "concept_id": "gold",
        "position": None,
        "text": text,
        "language": "mixed",
        "mix_family": family,
        "block": "base",
        "kind": "positive",
        "cluster": None,
    }
    baseline = changed(tag_groups={"mixed": "synthetic"}, base_shape={"synthetic": 1})
    selected = changed(
        tag_groups={"mixed": "synthetic"}, base_shape={"synthetic": 1}, **{field: value}
    )
    accepting, refusing = (
        (baseline, selected) if field == "min_mix_languages" else (selected, baseline)
    )
    validate_rows([row], {"gold": ["Test-owned gold label"]}, [], plan=accepting)
    with pytest.raises(QuerySetError, match=r"metadata|length"):
        validate_rows([row], {"gold": ["Test-owned gold label"]}, [], plan=refusing)


def test_language_alias_reaches_slice_membership() -> None:
    row = {"language": "vi_plain", "mix_family": None}
    assert extension.row_languages(row, plan=changed(language_aliases={"vi_plain": "fr"})) == {"fr"}
    assert extension.row_languages(row, plan=changed()) == {"vi"}


@pytest.mark.parametrize(
    "field,value,expected",
    [
        ("name", "renamed", True),
        ("scope", "mixed", False),
        ("languages_any", ["fr"], False),
        ("languages_none", ["en"], False),
    ],
    ids=["C058", "C059", "C060", "C061"],
)
def test_slice_group_field_reaches_membership(field: str, value: Any, expected: bool) -> None:
    group = {"name": "audit-slice", "scope": "all", "languages_any": [], "languages_none": []}
    row = {"language": "en", "mix_family": None}
    baseline = changed(slice_groups=[group])
    selected = changed(slice_groups=[{**group, field: value}])
    assert "audit-slice" in extension.slice_names(row, plan=baseline)
    names = extension.slice_names(row, plan=selected)
    if expected:
        assert (str(value) if field == "name" else "audit-slice") in names
    else:
        assert "audit-slice" not in names
    if field == "name":
        assert "audit-slice" not in names


@pytest.mark.parametrize(
    "field,value",
    [("rrf_k", [17]), ("image_weight", [0.3]), ("top_k", [2])],
    ids=["C062", "C063", "C064"],
)
def test_fusion_field_reaches_candidate_grid(field: str, value: list[Any]) -> None:
    original = deepcopy(RETRIEVAL["fusion_grid"])
    assert original[field] != value
    original[field] = value
    grid = ev._grid(changed(fusion_grid=original))
    assert {row[field] for row in grid} == set(value)


@pytest.mark.parametrize(
    "field,value",
    [("query_leak_ngram", 11), ("forbidden_fragments", ["fixture-ban"])],
    ids=["C049", "C050"],
)
def test_query_policy_reaches_its_consumer(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, field: str, value: Any
) -> None:
    plan, data, corpus = FIXTURES.alternative(tmp_path)
    raw = plan.model_dump(mode="json")
    raw[field] = value
    selected = EvaluationPlan.model_validate(raw)
    observed: dict[str, Any] = {}
    real_validate, real_leaks = validate_rows, leak_matches

    def validation(*args: Any, **kwargs: Any) -> Any:
        observed["forbidden_fragments"] = args[2]
        return real_validate(*args, **kwargs)

    def leaks(*args: Any, **kwargs: Any) -> Any:
        observed["query_leak_ngram"] = args[2]
        return real_leaks(*args, **kwargs)

    monkeypatch.setattr(ev, "validate_rows", validation)
    monkeypatch.setattr(ev, "leak_matches", leaks)
    ev.plan_queries(corpus, plan=selected, data=data)
    if field == "query_leak_ngram":
        assert observed[field] == value
    else:
        assert observed[field][:1] == value


@pytest.mark.parametrize(
    "field,value,arm,message",
    [
        ("native_dimensions", 4096, "a1", "native width"),
        ("arm_families", {"a0": "test-family", "a1": "qwen3_vl_embedding"}, "a0", "test-family"),
        ("device_id", "CUDA7", "a0", "evaluation device"),
    ],
    ids=["C051", "C053", "C054"],
)
def test_embedding_plan_choices_reach_admission(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, field: str, value: Any, arm: str, message: str
) -> None:
    selected = changed(**{field: value})
    monkeypatch.setattr(ev, "verify_freeze", lambda _: {})
    monkeypatch.setattr(ev, "load_run", lambda _: ({}, [], {}))
    monkeypatch.setattr(ev, "frozen_plan", lambda _: selected)
    monkeypatch.setattr(config, "load_runtime_settings", lambda *_: object())
    monkeypatch.setattr(
        knowledge_runtime,
        "assemble_embedding_service_settings",
        lambda _: (
            SimpleNamespace(
                family="qwen3_vl_embedding" if arm == "a1" else "qwen3_embedding",
                dimensions=2048,
                device_ids=("CUDA0",),
            ),
            None,
        ),
    )
    with pytest.raises(ev.EvaluationError, match=message):
        ev.command_embed(
            Namespace(run_dir=tmp_path, root=tmp_path, profile="fixture.yaml", arm=arm)
        )


def test_width_choices_reach_each_scoring_arm(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    plan = changed(native_dimensions=6, slice_dimensions=[4, 2])
    observed: dict[str, tuple[int, int]] = {}

    async def scorer(*args: Any, **kwargs: Any) -> list[Any]:
        observed[kwargs["identity"]] = (
            kwargs["documents"].shape[1],
            kwargs["query_vectors"].shape[1],
        )
        return []

    monkeypatch.setattr(ev, "score_hybrid", scorer)
    text = "Synthetic document."
    data = {
        arm: {"query": np.ones((1, 6)), "document": np.ones((1, 6)), "image": np.ones((1, 6))}
        for arm in ("a0", "a1")
    }
    meta = {
        arm: {
            "document_keys": [hashlib.sha256(text.encode()).hexdigest()],
            "image_keys": ["hash"],
            "model": "test-only",
        }
        for arm in data
    }
    asyncio.run(
        ev._score_arms(
            tmp_path,
            object(),
            [{"doc_text": text, "sha256": "hash", "image_permitted": True}],
            [{"text": "Synthetic query"}],
            data,
            meta,
            plan=plan,
        )
    )
    assert observed == {"a0": (6, 6), "a1_4": (4, 4), "a1_2": (2, 2)}


def test_required_slices_reach_coverage_verdict() -> None:
    selected = changed(
        required_slices=["audit-missing"],
        text_point_checks={"test-only": "audit-missing"},
        image_point_slices=["audit-missing"],
    )
    assert extension.required_slices(plan=selected) == ["audit-missing"]
    verdict = ev._verdict(
        {"a0": {}, "a1_2048": {}},
        selected.language_margin,
        selected.language_min_queries,
        extension.required_slices(plan=selected),
        plan=selected,
    )
    assert verdict["a1_2048"]["missing_required_slices"] == ["audit-missing"]
    assert not verdict["a1_2048"]["checks"]["required_slices_present"]


def test_verdict_obligations_and_margin_change_the_outcome() -> None:
    """C042/C044/C047 select real verdict obligations and regression diagnostics."""

    def entry(first: float, fifth: float) -> dict[str, Any]:
        return {
            "queries": 20,
            "asset": {
                "recall_at_1": {"rate": first, "upper": 1.0},
                "recall_at_5": {"rate": fifth, "upper": 1.0},
            },
            "wrong_top1": {"rate": 0.2},
        }

    tables = {
        "a0": {"confirm|overall": entry(0.8, 0.8), "confirm|audit-region": entry(0.9, 0.8)},
        "a1_2048": {"confirm|overall": entry(0.8, 0.8), "confirm|audit-region": entry(0.2, 0.7)},
        "a3_2048": {"confirm|overall": entry(0.8, 0.8), "confirm|audit-region": entry(0.1, 0.6)},
    }

    def verdict(**updates: Any) -> dict[str, Any]:
        raw = {
            **deepcopy(RETRIEVAL),
            "language_margin": 0.3,
            "gate_k": 1,
            "required_slices": ["overall", "audit-region"],
            "text_point_checks": {"summary": "overall"},
            "image_point_slices": ["overall"],
            **updates,
        }
        plan = EvaluationPlan.model_validate(raw)
        return ev._verdict(
            tables, plan.language_margin, plan.language_min_queries, plan.required_slices, plan=plan
        )

    baseline = verdict()
    assert baseline["a3_2048"]["image_channel_default_on_candidate"]
    assert not verdict(image_point_slices=["audit-region"])["a3_2048"][
        "image_channel_default_on_candidate"
    ]
    key = "slices_more_than_margin_worse_need_written_cause"
    assert [item["slice"] for item in baseline["a1_2048"][key]] == ["audit-region"]
    assert verdict(gate_k=5)["a1_2048"][key] == []
    assert verdict(language_margin=0.8)["a1_2048"][key] == []


def test_evaluation_choices_reach_metrics_and_verdict(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    plan, rows, corpus = FIXTURES.alternative(tmp_path)
    raw = plan.model_dump(mode="json")
    raw.update(
        confidence=0.8,
        language_margin=0.3,
        gate_k=2,
        text_point_checks={"alternate": "overall"},
        image_point_slices=["overall"],
        n059={"false_accept_bound": 0.8, "min_no_match": 2, "min_near_miss": 2},
    )
    plan = EvaluationPlan.model_validate(raw)
    _, split = ev.plan_queries(corpus, plan=plan, data=rows)
    assets = [
        {"asset_id": "asset-a", "concept_id": "c-one", "image_permitted": True, "sha256": "a" * 64},
        {"asset_id": "asset-b", "concept_id": "c-two", "image_permitted": True, "sha256": "b" * 64},
    ]
    corpus["assets"] = assets
    (tmp_path / ev.FREEZE_NAME).write_bytes(b"test-only freeze")
    vectors = tmp_path / ev.VECTORS_DIR
    vectors.mkdir()
    for arm in ev.ARMS:
        np.savez(vectors / f"{arm}.npz", query=np.ones((len(rows), 4)))
        (vectors / f"{arm}.json").write_text("{}", encoding="utf-8")
    monkeypatch.setattr(
        ev,
        "verify_freeze",
        lambda _: {
            "counts": {
                "queries": len(rows),
                "by_block": {},
                "concepts": 2,
                "assets": 2,
                "image_permitted_assets": 2,
            },
            "labels": "test-only",
        },
    )
    monkeypatch.setattr(ev, "load_run", lambda _: (corpus, rows, split))
    monkeypatch.setattr(ev, "frozen_plan", lambda _: plan)
    monkeypatch.setattr(
        ev,
        "_production_settings",
        lambda _: (
            SimpleNamespace(lexical_form="test-only", lexical_weight=1.0, dense_weight=1.0),
            0.9,
            "a" * 64,
        ),
    )

    async def scores(*args: Any, **kwargs: Any) -> dict[str, Any]:
        return {
            "scored": {name: list(range(len(rows))) for name in ("a0", "a1_4", "a1_2")},
            "queries": {
                name: np.ones((len(rows), width)) for name, width in (("a1_4", 4), ("a1_2", 2))
            },
            "images": lambda width: np.ones((2, width)),
        }

    def matrices(results: list[Any], *args: Any) -> tuple[Any, Any, Any]:
        matrix = np.tile([1.0, 0.1], (len(results), 1))
        return matrix, matrix, [("asset-a", 0.2) for _ in results]

    monkeypatch.setattr(ev, "_score_arms", scores)
    monkeypatch.setattr(ev, "matrices", matrices)
    monkeypatch.setattr(ev, "with_image_channel", lambda results, *_args, **_kwargs: results)
    observed: dict[str, Any] = {}
    real_verdict = ev._verdict

    def verdict(*args: Any, **kwargs: Any) -> Any:
        observed["margin"] = args[1]
        observed["plan"] = kwargs["plan"]
        return real_verdict(*args, **kwargs)

    monkeypatch.setattr(ev, "_verdict", verdict)
    report = ev.command_evaluate(Namespace(run_dir=tmp_path, profile="fixture.yaml"))
    assert observed["margin"] == 0.3
    assert observed["plan"].gate_k == 2
    assert observed["plan"].image_point_slices == ("overall",)
    assert "point:alternate" in report["verdict"]["a1_4"]["checks"]
    for record in report["n059"].values():
        assert record["bound_target"] == 0.8
        assert record["confidence"] == 0.8
        assert record["powered"]["no_match_at_least_minimum"]
        assert record["powered"]["near_miss_at_least_minimum"]
        assert record["powered"]["confirm_negatives_for_bound"]
        assert record["fit_chosen"]["false_accept_bound_met"]
    restored = json.loads((tmp_path / ev.REPORT_NAME).read_bytes())
    assert restored["protocol"]["n059"] == raw["n059"]
