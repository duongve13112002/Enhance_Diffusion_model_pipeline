"""The concept-retrieval evaluation CLI end to end (R3-CONCEPT-RETRIEVAL; R-258, R-261).

Labelled test doubles: the profile loader returns real ``HybridRetrievalSettings`` and a
structural embedding-settings namespace; the Qwen backend factory is a scripted double
whose vectors follow fixed substring rules; the Torch precision baseline is a recorder.
The store, projection, snapshot, scorer, acceptance and report code are the real ones.
"""

from __future__ import annotations

import json
import math
import struct
from collections.abc import Sequence
from pathlib import Path
from types import SimpleNamespace
from typing import Any, ClassVar

import pytest

import image_correction.qwen_embedding_backend as qwen_backend
import image_correction.resources as resources
from image_correction.concept_decision import vector_cache_path
from image_correction.managed_embeddings import ManagedEmbeddingBackendResult
from image_correction.reference_retrieval import HybridRetrievalSettings
from scripts.retrieval_eval import evaluate_concept_retrieval as cli
from scripts.retrieval_eval.metrics import clopper_pearson_upper
from scripts.retrieval_eval.store import store_root
from scripts.retrieval_eval.vectors import (
    VectorCacheError,
    bind_identity,
    read_vector,
    score_identities,
    write_vector,
)
from tests.sqlite_support import TEST_SQLITE_POLICY
from tests.unit.test_retrieval_eval_store import (
    LIMITS,
    make_gemini_base,
    make_real,
    query_row,
    write_jsonl,
)

INSTRUCTION = "Find the named concept"
# Substring rules of the scripted backend, first match wins.
RULES = (
    ("phở bò", (1.0, 0.0, 0.0)),
    ("phở gà", (0.8, 0.6, 0.0)),
    ("cầu vàng", (0.0, 1.0, 0.0)),
    ("nón lá", (0.0, 0.0, 1.0)),
)
OTHER = (0.5, 0.5, 0.7)
QUERIES = {
    "positives_real.jsonl": [
        query_row("q1", "Một bát phở bò nóng hổi", gold=("pho_bo",), slice_name="positives_real"),
        query_row("q2", "Cầu Vàng lúc bình minh", gold=("cau_vang",), slice_name="positives_real"),
        query_row("q7", "something unusual", gold=("cau_vang",), slice_name="positives_real"),
    ],
    "positives_mock.jsonl": [query_row("q4", "Nón lá trên bàn", gold=("non_la",))],
    "multi_concept.jsonl": [],
    "negation.jsonl": [
        query_row(
            "q5",
            "không có phở gà, chỉ có phở bò",
            gold=("pho_bo",),
            forbid=("pho_ga",),
            slice_name="negation",
        )
    ],
    "negatives.jsonl": [
        query_row("q3", "a cat on a sofa", slice_name="negatives"),
        query_row("q6", "không đội nón lá", forbid=("non_la",), slice_name="negatives"),
    ],
}


def vector_for(text: str) -> tuple[float, ...]:
    folded = text.casefold()
    return next((vector for needle, vector in RULES if needle in folded), OTHER)


class ScriptedBackend:
    def __init__(self, calls: list[tuple[int, str | None]]) -> None:
        self.calls = calls
        self.closed = False

    async def encode(
        self, input_texts: Sequence[str], *, instruction: str | None
    ) -> ManagedEmbeddingBackendResult:
        self.calls.append((len(input_texts), instruction))
        return ManagedEmbeddingBackendResult(
            vectors=tuple(vector_for(text) for text in input_texts),
            token_counts=tuple(1 for _ in input_texts),
        )

    async def aclose(self) -> None:
        self.closed = True


class ScriptedFactory:
    # Reset by the ``workspace`` fixture; the CLI constructs the factory itself.
    backends: ClassVar[list[ScriptedBackend]] = []
    calls: ClassVar[list[tuple[int, str | None]]] = []

    async def __call__(self, settings: Any, *, device_id: str) -> ScriptedBackend:
        assert device_id == "cpu"
        backend = ScriptedBackend(self.calls)
        self.backends.append(backend)
        return backend


def knowledge(root: Path, *, devices: tuple[str, ...] = ("cpu",)) -> SimpleNamespace:
    managed = SimpleNamespace(
        family="qwen3_embedding",
        instruction=INSTRUCTION,
        dtype="float32",
        max_length_tokens=512,
        dimensions=3,
        allow_tf32=False,
        device_ids=devices,
        max_batch_inputs=2,
        modalities=("text",),
    )
    retrieval = HybridRetrievalSettings(
        project_root=root,
        snapshot_path=root / "unused" / "index.sqlite3",
        embedding_model="test/explicit-embedding",
        embedding_revision="revision-2026-09",
        dimensions=3,
        lexical_backend="sqlite_fts5",
        text_projection="semantic_text_v3",
        lexical_form="exact_folded_vi_v1",
        lexical_column_weights={"exact": 2.0, "folded": 1.0},
        rights_class_uses={},
        dense_backend="exact_cosine",
        fusion_algorithm="weighted_sum_v1",
        lexical_weight=0.45,
        dense_weight=0.55,
        candidate_limit=20,
        per_requirement_limit=20,
        max_query_characters=512,
        sqlite_timeout_seconds=1.0,
        sqlite_policy=TEST_SQLITE_POLICY,
    )
    return SimpleNamespace(
        managed_embedding=managed,
        retrieval=retrieval,
        auto_bundle=SimpleNamespace(min_dense_cosine=0.9),
    )


@pytest.fixture
def workspace(project_tmp: Path, monkeypatch: pytest.MonkeyPatch) -> dict[str, Any]:
    ScriptedFactory.backends = []
    ScriptedFactory.calls = []
    precision: list[tuple[tuple[bool, ...], str]] = []
    monkeypatch.setattr(cli, "_knowledge_settings", lambda root, profile: knowledge(root))
    monkeypatch.setattr(qwen_backend, "TransformersQwenEmbeddingBackendFactory", ScriptedFactory)
    monkeypatch.setattr(
        resources,
        "initialize_owned_torch_precision",
        lambda policies, entrypoint: precision.append((policies, entrypoint)),
    )
    database = make_real(project_tmp)
    profile = project_tmp / "profile.yaml"
    profile.write_text("fixture profile\n", encoding="utf-8")
    common = [
        "--project-root",
        str(project_tmp),
        "--real-database",
        str(database),
        "--infor-max-bytes",
        str(LIMITS["max_bytes"]),
        "--infor-max-description-characters",
        str(LIMITS["max_description_characters"]),
    ]
    gemini = make_gemini_base(project_tmp)
    assert (
        cli.main(
            [
                "import-base",
                *common,
                "--gemini-out",
                str(gemini),
                "--author",
                "t",
                "--base-id",
                "b1",
            ]
        )
        == 0
    )
    base = store_root(project_tmp) / "base" / "b1"
    queries_out = project_tmp / "gemini" / "queries"
    for name, rows in QUERIES.items():
        write_jsonl(queries_out / name, rows)
    assert (
        cli.main(
            [
                "import-queries",
                *common,
                "--base",
                str(base),
                "--gemini-out",
                str(queries_out),
                "--set-id",
                "s1",
            ]
        )
        == 0
    )
    return {
        "root": project_tmp,
        "common": common,
        "base": base,
        "queries": store_root(project_tmp) / "queries" / "s1",
        "vectors": store_root(project_tmp) / "vectors",
        "profile": profile,
        "precision": precision,
    }


def _embed(space: dict[str, Any]) -> int:
    return cli.main(
        [
            "embed",
            *space["common"],
            "--profile",
            str(space["profile"]),
            "--base",
            str(space["base"]),
            "--queries",
            str(space["queries"]),
            "--vectors-root",
            str(space["vectors"]),
        ]
    )


def _evaluate(space: dict[str, Any], run_id: str, *extra: str) -> int:
    return cli.main(
        [
            "evaluate",
            *space["common"],
            "--profile",
            str(space["profile"]),
            "--base",
            str(space["base"]),
            "--queries",
            str(space["queries"]),
            "--vectors-root",
            str(space["vectors"]),
            "--run-id",
            run_id,
            "--k",
            "1",
            "--k",
            "3",
            "--confidence",
            "0.95",
            "--rate-target",
            "0.05",
            "--overlap-jaccard",
            "0.5",
            "--query-deadline-seconds",
            "30",
            *extra,
        ]
    )


def test_evaluate_refuses_before_the_embed_phase(workspace: dict[str, Any]) -> None:
    assert _evaluate(workspace, "r0", "--no-split") == 2
    assert not (store_root(workspace["root"]) / "reports").exists()
    assert not (store_root(workspace["root"]) / "index").exists()


def test_embed_then_evaluate_reports_outcomes_and_bounds(
    workspace: dict[str, Any], capsys: pytest.CaptureFixture[str]
) -> None:
    assert _embed(workspace) == 0
    assert workspace["precision"] == [((False,), "embedding_server")]
    assert all(backend.closed for backend in ScriptedFactory.backends)
    # Queries carry the instruction and documents none; chunks respect max_batch_inputs.
    assert {instruction for _, instruction in ScriptedFactory.calls} == {INSTRUCTION, None}
    assert max(size for size, _ in ScriptedFactory.calls) == 2
    capsys.readouterr()

    # A second embed finds every vector cached and loads no backend.
    loaded = len(ScriptedFactory.backends)
    assert _embed(workspace) == 0
    assert len(ScriptedFactory.backends) == loaded
    summary = json.loads(capsys.readouterr().out)
    assert summary["embedded"] == {"query": 0, "document": 0}

    root = workspace["root"]
    assert (
        cli.main(
            [
                "split",
                *workspace["common"],
                "--base",
                str(workspace["base"]),
                "--queries",
                str(workspace["queries"]),
                "--seed",
                "7",
                "--fit-fraction",
                "0.5",
                "--split-id",
                "p1",
            ]
        )
        == 0
    )
    split = store_root(root) / "splits" / "p1" / cli.SPLIT_NAME
    assert _evaluate(workspace, "r1", "--split", str(split)) == 0
    report_dir = store_root(root) / "reports" / "r1"
    report = json.loads((report_dir / cli.REPORT_NAME).read_text(encoding="utf-8"))
    rows = {
        row["query_id"]: row
        for row in map(
            json.loads, (report_dir / cli.PER_QUERY_NAME).read_text("utf-8").splitlines()
        )
    }
    assert {name: row["outcome"] for name, row in rows.items()} == {
        "q1": cli.CORRECT,
        "q2": cli.CORRECT,
        "q3": cli.FALSE_ACCEPT,
        "q4": cli.CORRECT,
        "q5": cli.CORRECT,
        "q6": cli.FORBID_HIT,
        "q7": cli.WRONG,
    }
    assert rows["q3"]["accepted"] == "red_bicycle"
    assert rows["q7"]["gold_ranks"]["cau_vang"] > 1
    overall = report["all"]
    assert overall["correct_top1"]["count"] == 4 and overall["correct_top1"]["trials"] == 5
    # A forbidden concept accepted on a negative is a false accept too.
    assert overall["false_accept_on_negative"]["count"] == 2
    assert overall["false_accept_on_negative"]["trials"] == 2
    assert overall["forbid_hit"]["count"] == 1 and overall["forbid_hit"]["trials"] == 2
    assert overall["wrong_accept_on_positive"]["count"] == 1
    assert overall["wrong_accept_on_positive"]["upper"] == pytest.approx(
        clopper_pearson_upper(1, 5, 0.95)
    )
    assert overall["under_powered"]["false_accept_on_negative"] is True
    assert report["settings"]["minimum_trials_for_rate_target"] == 59
    assert set(report["by_side"]) <= {"fit", "confirm"}
    assert report["inputs"]["split_sha256"] is not None
    assert report["concepts"] == {"all": 5, "synthetic": 3}
    assert rows["q1"]["side"] == rows["q5"]["side"]

    # A run id is never reused, even when only its index directory is left.
    assert _evaluate(workspace, "r1", "--no-split") == 2
    (store_root(root) / "index" / "r9").mkdir(parents=True)
    assert _evaluate(workspace, "r9", "--no-split") == 2
    assert not (store_root(root) / "reports" / "r9").exists()


@pytest.mark.parametrize("field", ["base_sha256", "queries_sha256"])
def test_split_for_another_base_or_query_set_is_refused(
    workspace: dict[str, Any], field: str
) -> None:
    assert _embed(workspace) == 0
    splits = store_root(workspace["root"]) / "splits"
    arguments = ["split", *workspace["common"], "--base", str(workspace["base"])]
    arguments += ["--queries", str(workspace["queries"]), "--seed", "7"]
    assert cli.main([*arguments, "--fit-fraction", "0.5", "--split-id", "p1"]) == 0
    payload = json.loads((splits / "p1" / cli.SPLIT_NAME).read_text(encoding="utf-8"))
    payload[field] = "0" * 64
    (splits / "forged").mkdir()
    (splits / "forged" / cli.SPLIT_NAME).write_text(json.dumps(payload), encoding="utf-8")
    assert _evaluate(workspace, "r2", "--split", str(splits / "forged" / cli.SPLIT_NAME)) == 2
    assert _evaluate(workspace, "r3", "--split", str(splits / "p1" / cli.SPLIT_NAME)) == 0


def test_cached_vectors_refuse_zero_truncated_and_non_finite_files(project_tmp: Path) -> None:
    identity, _ = score_identities(knowledge(project_tmp).managed_embedding, "semantic_text_v3")
    root = store_root(project_tmp) / "vectors"
    bind_identity(root, identity)
    with pytest.raises(VectorCacheError, match="zero magnitude"):
        write_vector(root, identity, "t", (0.0, 0.0, 0.0))
    with pytest.raises(VectorCacheError, match="run the embed phase"):
        read_vector(root, identity, "t")
    path = vector_cache_path(root, identity, "t")
    for data, message in (
        (struct.pack("<3d", 0.0, 0.0, 0.0), "non-finite or zero"),
        (struct.pack("<3d", math.nan, 1.0, 1.0), "non-finite or zero"),
        (struct.pack("<2d", 1.0, 1.0), "does not hold 3"),
    ):
        path.write_bytes(data)
        with pytest.raises(VectorCacheError, match=message):
            read_vector(root, identity, "t")
    write_vector(root, identity, "t", (1.0, 0.0, 0.0))
    assert read_vector(root, identity, "t") == (1.0, 0.0, 0.0)


def test_embed_without_queries_fills_documents_then_queries_fill_only_the_gap(
    workspace: dict[str, Any], capsys: pytest.CaptureFixture[str]
) -> None:
    argv = [
        "embed",
        *workspace["common"],
        "--profile",
        str(workspace["profile"]),
        "--base",
        str(workspace["base"]),
        "--vectors-root",
        str(workspace["vectors"]),
    ]
    capsys.readouterr()
    assert cli.main(argv) == 0
    first = json.loads(capsys.readouterr().out)
    assert first["query_texts"] == 0 and first["embedded"]["query"] == 0
    assert first["embedded"]["document"] == first["document_texts"] > 0
    assert _embed(workspace) == 0
    second = json.loads(capsys.readouterr().out)
    assert second["embedded"] == {"query": second["query_texts"], "document": 0}
    assert second["query_texts"] > 0


def test_embed_refuses_more_than_one_device(
    workspace: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(
        cli, "_knowledge_settings", lambda root, profile: knowledge(root, devices=("cpu", "CUDA0"))
    )
    assert _embed(workspace) == 2
    assert ScriptedFactory.backends == []


@pytest.mark.parametrize(
    "arguments",
    [
        ["--confidence", "1.0"],
        ["--rate-target", "0"],
        ["--overlap-jaccard", "1.5"],
        ["--query-deadline-seconds", "0"],
        ["--k", "0"],
    ],
)
def test_evaluate_arguments_are_validated(workspace: dict[str, Any], arguments: list[str]) -> None:
    with pytest.raises(SystemExit):
        _evaluate(workspace, "r3", "--no-split", *arguments)


def test_evaluate_requires_an_explicit_split_choice(workspace: dict[str, Any]) -> None:
    with pytest.raises(SystemExit):
        _evaluate(workspace, "r4")


def test_leak_check_writes_matches(workspace: dict[str, Any]) -> None:
    root = workspace["root"]
    write_jsonl(root / "reference.jsonl", [{"text": "Một bát phở bò nóng hổi"}])
    write_jsonl(root / "cards.jsonl", [{"concept_id": "pho_bo", "visual": "mot bat pho bo"}])
    assert (
        cli.main(
            [
                "leak-check",
                "--project-root",
                str(root),
                "--reference-file",
                str(root / "reference.jsonl"),
                "--reference-text-key",
                "text",
                "--generated",
                str(root / "cards.jsonl"),
                "--generated-id-key",
                "concept_id",
                "--generated-text-key",
                "visual",
                "--leak-ngram-words",
                "3",
                "--run-id",
                "l1",
            ]
        )
        == 0
    )
    payload = json.loads(
        (store_root(root) / "leak-checks" / "l1" / "leak.json").read_text(encoding="utf-8")
    )
    assert payload["matches"] == [
        {"source": "pho_bo:visual", "ngram": "bat pho bo"},
        {"source": "pho_bo:visual", "ngram": "mot bat pho"},
    ]


def _gemini(slug: str, group: str, near_of: str | None) -> dict[str, Any]:
    return {
        "slug": slug,
        "keyword": slug.replace("_", " "),
        "description": "x",
        "group": group,
        "near_of": near_of,
        "why_distinct": None if near_of is None else "different dish",
    }


def test_import_applies_the_pm_id_rules_and_records_them_in_the_manifests(
    workspace: dict[str, Any], project_tmp: Path
) -> None:
    out = project_tmp / "rules"
    write_jsonl(out / "near.jsonl", [_gemini("bun_rieu", "near_neighbour", "PHO_BO")])
    write_jsonl(out / "cultural.jsonl", [_gemini("cau_vang", "cultural", None)])
    write_jsonl(out / "generic.jsonl", [_gemini("blue_kite", "generic", None)])
    common = workspace["common"]
    argv = ["import-base", *common, "--gemini-out", str(out), "--author", "t", "--base-id", "b3"]
    assert cli.main(argv) == 0
    base = store_root(project_tmp) / "base" / "b3"
    manifest = json.loads((base / "manifest.json").read_text(encoding="utf-8"))
    assert manifest["excluded"] == [{"concept_id": "cau_vang", "reason": "collides_with_real_id"}]
    assert manifest["id_resolution"] == {"PHO_BO": "pho_bo"}
    rows = [json.loads(line) for line in (base / "concepts.jsonl").read_text("utf-8").splitlines()]
    assert [(row["concept_id"], row["neighbour_of"]) for row in rows] == [
        ("bun_rieu", "pho_bo"),
        ("blue_kite", None),
    ]
    queries_out = project_tmp / "rules-queries"
    write_jsonl(
        queries_out / "positives_real.jsonl",
        [query_row("q1", "Cầu Vàng", gold=("Cau_Vang",), slice_name="positives_real")],
    )
    write_jsonl(queries_out / "positives_mock.jsonl", [query_row("q2", "x", gold=("nope",))])
    for name in ("multi_concept.jsonl", "negation.jsonl", "negatives.jsonl"):
        write_jsonl(queries_out / name, [])
    argv = ["import-queries", *common, "--base", str(base), "--gemini-out", str(queries_out)]
    assert cli.main([*argv, "--set-id", "s3"]) == 0
    target = store_root(project_tmp) / "queries" / "s3"
    manifest = json.loads((target / "manifest.json").read_text(encoding="utf-8"))
    assert manifest["excluded"] == [
        {"query_id": "q2", "reason": "unresolved_concept_id", "gold": "nope"}
    ]
    assert manifest["id_resolution"] == {"Cau_Vang": "cau_vang"} and manifest["lines"] == 1
    assert json.loads((target / "queries.jsonl").read_text("utf-8"))["gold"] == ["cau_vang"]


def test_import_base_refuses_a_collision_with_a_real_keyword(
    workspace: dict[str, Any], project_tmp: Path
) -> None:
    rows = {
        "near.jsonl": [],
        "cultural.jsonl": [],
        "generic.jsonl": [
            {
                "slug": "beef_pho",
                "keyword": "PHO BO",
                "description": "x",
                "group": "generic",
                "near_of": None,
                "why_distinct": None,
            }
        ],
    }
    out = project_tmp / "second"
    for name, items in rows.items():
        write_jsonl(out / name, items)
    assert (
        cli.main(
            [
                "import-base",
                *workspace["common"],
                "--gemini-out",
                str(out),
                "--author",
                "t",
                "--base-id",
                "b2",
            ]
        )
        == 2
    )
    assert not (store_root(project_tmp) / "base" / "b2").exists()
