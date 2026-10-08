"""E3 CPU contracts; all vectors, child handles and HTTP services below are labelled doubles."""

from __future__ import annotations

import ast
import hashlib
import importlib.util
import json
import math
import os
import subprocess
from contextlib import nullcontext
from pathlib import Path
from typing import Any, ClassVar

import httpx
import pytest
import yaml
from hypothesis import given
from hypothesis import strategies as st
from pydantic import ValidationError

import image_correction
import image_correction.embedding_comparison as comparison_module
from image_correction.embedding_comparison import (
    CalibrationConfig,
    ComparisonConfig,
    Query,
    Record,
    ReferenceConfig,
    binomial_upper,
    bootstrap_ranking,
    calibrate,
    cosine,
    fit_threshold,
    lexical_diagnostics,
    load_dataset,
    operating_counts,
    quantile,
    ranking_metrics,
    score_rows,
    separation,
    verify_dataset_manifest,
)
from tests.unit.e3_platform_contracts import adapt_staging, assert_staging_cleanup

ROOT = Path(__file__).resolve().parents[2]
EXAMPLE = ROOT / "configs/evaluation/r3-e3.example.yaml"
DATA = ROOT / "evaluation-data/r3-e3-v1"
SCRIPT = ROOT / "scripts/r3_e3_compare_embeddings.py"
EXPECTED_SOURCE = Path(os.environ.get("PYTHONPATH", str(ROOT / "src"))).resolve()
# Each pytest worker checks origin during collection, before executing any case.
assert Path(image_correction.__file__).resolve().parent.parent == EXPECTED_SOURCE
assert Path(comparison_module.__file__).resolve().parent.parent == EXPECTED_SOURCE


@pytest.fixture
def config() -> ComparisonConfig:
    return ComparisonConfig.model_validate(yaml.safe_load(EXAMPLE.read_text()))


@pytest.fixture
def runner() -> Any:
    selected = Path(os.environ.get("E3_RUNNER_PATH", str(SCRIPT)))
    specification = importlib.util.spec_from_file_location("e3_test_runner", selected)
    assert specification and specification.loader
    module = importlib.util.module_from_spec(specification)
    specification.loader.exec_module(module)
    return adapt_staging(module)


def record(rid: str, split: str = "calibration") -> Record:
    return Record.model_validate(
        {
            "kind": "record",
            "id": rid,
            "title": rid,
            "alias_vi": "mẫu",
            "category": "control",
            "facets": {"color": "red"},
            "description": rid,
            "siblings": [],
            "split": split,
            "synthetic_test_data": True,
        }
    )


def query(
    qid: str,
    target: list[str],
    *,
    label: str = "positive",
    split: str = "calibration",
    near: list[str] | None = None,
    cluster: str | None = None,
) -> Query:
    return Query.model_validate(
        {
            "kind": "query",
            "id": qid,
            "text": qid,
            "category": "control",
            "phrasing": "en_keyword",
            "label": label,
            "acceptable": target,
            "near_miss": near or [],
            "cluster": cluster or qid,
            "split": split,
            "synthetic_test_data": True,
        }
    )


def test_source_origin() -> None:
    # pytest pythonpath and child PYTHONPATH must both point at the selected source.
    expected = EXPECTED_SOURCE
    assert Path(image_correction.__file__).resolve().parent.parent == expected
    import image_correction.embedding_comparison as module

    assert Path(module.__file__).resolve().parent.parent == expected


def test_frozen_dataset_and_verbatim_smoke() -> None:
    from image_correction.embedding_live_smoke import _DOCUMENT_PAIRS, _QUERIES

    verify_dataset_manifest(DATA / "manifest.json", DATA / "synthetic-v1.jsonl")
    records, queries = load_dataset(DATA / "synthetic-v1.jsonl")
    assert {c: sum(r.category == c for r in records) for c in {r.category for r in records}} == {
        "uniforms": 12,
        "hanoi_landmarks": 10,
        "foods": 12,
        "cultural_items": 6,
        "generic_control": 8,
    }
    assert sum(q.label == "positive" for q in queries) == 192
    assert sum(q.label == "near_miss" for q in queries) == 24
    negatives = [q for q in queries if q.label == "no_match"]
    assert len(negatives) == 80
    assert sum(q.phrasing == "en" for q in negatives) == 40
    assert sum(q.category == "out_of_domain" for q in negatives) == 16
    assert sum(q.split == "calibration" for q in negatives) == 56
    assert len({q.cluster for q in queries if q.label == "positive"}) == 48
    smoke_records, smoke_queries = load_dataset(DATA / "sanity-v1.jsonl")
    assert [r.description for r in smoke_records] == [
        text for pair in _DOCUMENT_PAIRS for text in pair
    ]
    assert tuple(q.text for q in smoke_queries) == _QUERIES
    assert all(q.acceptable == [f"smoke-{i}-0"] for i, q in enumerate(smoke_queries))


# Every setting has an explicit non-default roundtrip; effect tests follow for consumers.
OVERRIDES = {
    "source_root": "another-source",
    "dataset": "fixture.jsonl",
    "dataset_manifest": "fixture-manifest.json",
    "sanity_dataset": "sanity.jsonl",
    "k_values": [1, 2],
    "query_limit": 300,
    "batch_size": 2,
    "concurrency": 3,
    "qwen_candidate_instruction": "Retrieve the named synthetic object.",
    "warmup_count": 0,
    "latency_repetitions": 2,
    "latency_batch_sizes": [1, 2],
    "startup_seconds": 90.0,
    "request_seconds": 200.0,
    "shutdown_seconds": 25.0,
    "poll_seconds": 0.1,
    "resource_probe_seconds": 2.0,
    "sample_seconds": 0.2,
    "cooldown_seconds": 301.0,
    "lease_seconds": 10.0,
    "baseline_max_mib": 123,
    "return_tolerance_mib": 32,
    "unit_norm_tolerance": 0.0001,
    "output_parent": "runs/r3-e3/another",
    "temp_parent": ".tmp/another",
    "cache_parent": ".cache/another",
}


@pytest.mark.parametrize("name,value", OVERRIDES.items())
def test_nondefault_settings_roundtrip(config: ComparisonConfig, name: str, value: Any) -> None:
    raw = config.model_dump()
    raw[name] = value
    assert getattr(ComparisonConfig.model_validate(raw), name) == value


@pytest.mark.parametrize("name", list(CalibrationConfig.model_fields))
def test_calibration_setting_override(config: ComparisonConfig, name: str) -> None:
    raw = config.calibration.model_dump()
    if name == "bootstrap_seed":
        value: Any = 7
    elif name == "bootstrap_repetitions":
        value = 4
    elif name == "bootstrap_high":
        value = 0.8
    else:
        value = raw[name] / 2
    raw[name] = value
    assert getattr(CalibrationConfig.model_validate(raw), name) == value


@pytest.mark.parametrize(
    "raw",
    [
        {"concurrency": True},
        {"sample_seconds": float("nan")},
        {"cooldown_seconds": 299.0},
        {"k_values": [2, 1]},
        {"k_values": [1, 1]},
        {"batch_size": 0},
        {"concurrency": 1},
        {"gemma_arms": ["titled", "baseline"]},
        {"text_forms": ["prose_v1"]},
        {"embedding_passes": 1},
        {"reference": {"enabled": True, "device": "cuda", "dtype": "float16", "allow_tf32": False}},
        {"reference": {"enabled": 1, "device": "cuda", "dtype": "float32", "allow_tf32": False}},
        {"gemma_cpu_float32_reference": True},
        {"gemma_mrl_dimensions": [128]},
        {"poll_seconds": 999.0},
        {"lease_seconds": 601.0},
        {"latency_batch_sizes": [1, 1]},
        {"unknown": "ignored"},
    ],
)
def test_invalid_config_fails(config: ComparisonConfig, raw: dict[str, Any]) -> None:
    with pytest.raises(ValidationError):
        ComparisonConfig.model_validate(config.model_dump() | raw)


@pytest.mark.parametrize("name", list(ComparisonConfig.model_fields))
def test_every_operational_value_is_required(config: ComparisonConfig, name: str) -> None:
    raw = config.model_dump()
    del raw[name]
    with pytest.raises(ValidationError):
        ComparisonConfig.model_validate(raw)


def test_backend_and_calibration_failures(config: ComparisonConfig) -> None:
    raw = config.model_dump()
    raw["backends"][1]["port"] = raw["backends"][0]["port"]
    with pytest.raises(ValidationError, match="ports must differ"):
        ComparisonConfig.model_validate(raw)
    raw["backends"].reverse()
    with pytest.raises(ValidationError, match="Qwen then Gemma"):
        ComparisonConfig.model_validate(raw)
    for field in ("alpha", "negative_quantile", "gap_fraction"):
        with pytest.raises(ValidationError):
            CalibrationConfig.model_validate(
                config.calibration.model_dump() | {field: float("inf")}
            )
    with pytest.raises(ValidationError):
        CalibrationConfig.model_validate(config.calibration.model_dump() | {"bootstrap_high": 0.01})


def test_paths_reject_escapes_and_wrong_output(config: ComparisonConfig, tmp_path: Path) -> None:
    for folder in (
        "code/src/image_correction",
        ".venv/Scripts",
        ".venv-gemma/Scripts",
        "configs/custom",
    ):
        (tmp_path / folder).mkdir(parents=True)
    for name in (
        "code/src/image_correction/__init__.py",
        ".venv/Scripts/python.exe",
        ".venv-gemma/Scripts/python.exe",
        "dataset",
        "manifest",
        "sanity",
        "configs/custom/qwen.yaml",
        "configs/custom/gemma.yaml",
    ):
        (tmp_path / name).write_text("test-only")
    raw = config.model_dump() | {
        "source_root": "code",
        "dataset": "dataset",
        "dataset_manifest": "manifest",
        "sanity_dataset": "sanity",
    }
    raw["backends"][0].update(
        profile="configs/custom/qwen.yaml", interpreter=".venv/Scripts/python.exe"
    )
    raw["backends"][1].update(
        profile="configs/custom/gemma.yaml", interpreter=".venv-gemma/Scripts/python.exe"
    )
    valid = ComparisonConfig.model_validate(raw)
    assert valid.resolve_paths(tmp_path)["source_root"] == tmp_path / "code"
    assert (
        valid.resolve_paths(tmp_path)["qwen3_embedding_profile"]
        == tmp_path / "configs/custom/qwen.yaml"
    )
    selected_profile = tmp_path / "code/configs/qwen.yaml"
    selected_profile.parent.mkdir(parents=True)
    selected_profile.write_text("selected source profile")
    raw["backends"][0]["profile"] = "code/configs/qwen.yaml"
    assert (
        ComparisonConfig.model_validate(raw).resolve_paths(tmp_path)["qwen3_embedding_profile"]
        == selected_profile
    )
    misplaced = tmp_path / "code/not-configs/qwen.yaml"
    misplaced.parent.mkdir(parents=True)
    misplaced.write_text("test-only")
    raw["backends"][0]["profile"] = "code/not-configs/qwen.yaml"
    with pytest.raises(ValueError, match="selected source configs"):
        ComparisonConfig.model_validate(raw).resolve_paths(tmp_path)
    raw["backends"][0]["profile"] = "configs/custom/qwen.yaml"
    for name, value in [
        ("output_parent", "runs/other"),
        ("temp_parent", "../outside"),
        ("source_root", "../outside"),
        ("dataset", "../dataset"),
        ("cache_parent", ".tmp/cache"),
    ]:
        with pytest.raises(ValueError):
            ComparisonConfig.model_validate(raw | {name: value}).resolve_paths(tmp_path)


def test_metrics_against_hand_computed_values() -> None:
    records = [record("a"), record("b"), record("c")]
    queries = [query("q1", ["a", "c"]), query("q2", ["b"]), query("q3", [], label="no_match")]
    rows = score_rows(
        records,
        queries,
        [[1.0, 0.0], [0.0, 1.0], [-1.0, 0.0]],
        [[1.0, 0.0], [1.0, 0.0], [0.0, 1.0]],
        [1, 2, 3],
    )
    result = ranking_metrics(rows, [1, 2, 3])
    # q1 ranks a,b,c: recall 1/2,1/2,1; q2 ranks a,b,c: 0,1,1; MRR=(1+1/2)/2.
    assert result["positive_queries"] == 2
    assert result["recall"] == {"1": 0.25, "2": 0.75, "3": 1.0}
    assert result["mrr"] == 0.75
    assert rows[0]["ndcg10"] == pytest.approx((1 + 1 / math.log2(4)) / (1 + 1 / math.log2(3)))
    assert rows[2]["recall"] == {}
    assert rows[0]["scores"] == {"a": 1.0, "b": 0.0, "c": -1.0}
    assert quantile([0.0, 1.0, 2.0, 3.0], 0.95) == pytest.approx(2.85)
    assert cosine([3.0, 4.0], [0.0, 2.0]) == 0.8
    assert separation(rows)["relevant_pairs"]["count"] == 3
    assert separation(rows)["irrelevant_pairs"]["count"] == 6


@pytest.mark.parametrize(
    "a,b", [([], []), ([0.0], [1.0]), ([1.0], [1.0, 0.0]), ([float("nan")], [1.0])]
)
def test_invalid_vectors(a: list[float], b: list[float]) -> None:
    with pytest.raises(ValueError):
        cosine(a, b)


def test_threshold_exact_bounds_margin_and_inclusive_ties(config: ComparisonConfig) -> None:
    for n in (24, 56, 80):
        assert binomial_upper(0, n, 0.05) == pytest.approx(1 - 0.05 ** (1 / n), abs=1e-12)
    # P(X<=1) = 1-p^2 = alpha with n=2.
    assert binomial_upper(1, 2, 0.05) == pytest.approx(math.sqrt(0.95))
    assert binomial_upper(2, 2, 0.05) == 1.0
    cfg = config.calibration
    clean = fit_threshold([0.8] * 40, [0.2] * 56, cfg)
    assert clean["threshold"] == pytest.approx(0.2 + 0.6 * (0.8 - 0.2))
    weak = fit_threshold([0.52] * 40, [0.5] * 56, cfg)
    assert weak["threshold"] == 0.52  # .5 admits all negatives (inclusive), so cannot qualify.
    assert weak["status"] == "weak_separation"
    failed = fit_threshold([0.5] * 40, [0.5] * 56, cfg)
    assert failed["threshold"] is None
    assert failed["status"] == "not_useful"
    changed = CalibrationConfig.model_validate(cfg.model_dump() | {"gap_fraction": 0.8})
    assert fit_threshold([0.8] * 40, [0.2] * 56, changed)["threshold"] == pytest.approx(0.68)


def test_confirmation_is_never_used_to_fit_and_near_misses_excluded(
    config: ComparisonConfig,
) -> None:
    cfg = CalibrationConfig.model_validate(
        config.calibration.model_dump() | {"bootstrap_repetitions": 8}
    )
    rows = []
    for i in range(36):
        rows.append({"query": query(f"p{i}", ["a"]).model_dump(), "s_true": 0.8, "s1": 0.8})
    for i in range(56):
        rows.append(
            {"query": query(f"n{i}", [], label="no_match").model_dump(), "s_true": None, "s1": 0.2}
        )
    held: list[dict[str, Any]] = [
        {"query": query("hp", ["a"], split="confirmation").model_dump(), "s_true": 0.1, "s1": 0.1},
        {
            "query": query("hn", [], label="no_match", split="confirmation").model_dump(),
            "s_true": None,
            "s1": 0.9,
        },
    ]
    rows.append(
        {
            "query": query("near", [], label="near_miss", near=["a"]).model_dump(),
            "s_true": None,
            "s1": 1.0,
        }
    )
    result = calibrate(rows + held, cfg)
    assert result["fit"]["threshold"] == pytest.approx(0.56)
    assert result["confirmation_passed"] is False
    assert result["calibration"]["near_miss_admission_before_gates"] == 1
    assert result["stability"]["repetitions"] == 8
    assert result["stability"]["distribution"]["sd"] == pytest.approx(0.0, abs=1e-12)
    assert result["stability"]["stable"] is True


def test_cluster_counts_and_paired_bootstrap(config: ComparisonConfig) -> None:
    records = [record("a"), record("b")]
    queries = [query("p1", ["a"], cluster="object"), query("p2", ["a"], cluster="object")]
    rows = score_rows(records, queries, [[1.0, 0.0], [0.0, 1.0]], [[1.0, 0.0], [0.0, 1.0]], [1, 2])
    counts = operating_counts(rows, 0.8, config.calibration)
    assert counts["query_recall"]["rate"] == 0.5
    assert counts["object_recall_all_phrasings"]["n"] == 1
    assert counts["object_recall_all_phrasings"]["rate"] == 0.0
    cfg = CalibrationConfig.model_validate(
        config.calibration.model_dump() | {"bootstrap_repetitions": 8}
    )
    difference = bootstrap_ranking(rows, [1, 2], cfg, rows)
    assert difference["mrr"]["mean"] == 0
    assert difference["recall@1"]["sd"] == 0
    with pytest.raises(ValueError):
        bootstrap_ranking(rows, [1, 2], cfg, rows[:1])


def test_lexical_fusion_and_rescue_have_raw_cosine_threshold() -> None:
    records = [record("a"), record("b")]
    queries = [query("red", ["a"])]
    rows = score_rows(records, queries, [[1.0, 0.0], [0.0, 1.0]], [[0.0, 1.0]], [1, 2])
    diagnostic = lexical_diagnostics(
        records,
        ["red", "blue"],
        rows,
        candidate_limit=1,
        lexical_weight=0.9,
        dense_weight=0.1,
        threshold=0.5,
    )[0]
    assert diagnostic["lexical_rank"] == ["a"]
    assert diagnostic["fused_scores"]["a"] == pytest.approx(0.95)
    assert diagnostic["fused_ranking"] == ["a", "b"]
    assert diagnostic["lexical_rescue"] is True
    assert diagnostic["fused_recall"] == {"1": 1.0, "2": 1.0}


@pytest.mark.parametrize("failure", [False, True])
def test_owned_process_stops_and_reaps_on_success_and_failure(runner: Any, failure: bool) -> None:
    events = []

    # Labelled process double: no process and no GPU are started.
    def start() -> str:
        events.append("start")
        return "dummy-child"

    def stop() -> None:
        events.append("stop")

    def reap(process: str) -> None:
        assert process == "dummy-child"
        events.append("reap")

    with (
        pytest.raises(RuntimeError) if failure else nullcontext(),
        runner.owned_process(start, stop, reap),
    ):
        events.append("run")
        if failure:
            raise RuntimeError("labelled failure")
    assert events == ["start", "run", "stop", "reap"]


def test_stop_failure_still_reaps(runner: Any) -> None:
    events = []

    def stop() -> None:
        raise RuntimeError("labelled stop failure")

    with (
        pytest.raises(RuntimeError),
        runner.owned_process(lambda: "double", stop, lambda p: events.append(p)),
    ):
        pass
    assert events == ["double"]


def test_request_grammar_role_echo_and_vector_checks(runner: Any) -> None:
    observed = []

    def handle(request: httpx.Request) -> httpx.Response:
        observed.append(json.loads(request.content))
        return httpx.Response(
            200,
            headers={"X-Image-Correction-Input-Kind": "document-v1"},
            json={"model": "double", "data": [{"index": 0, "embedding": [1.0, 0.0]}]},
        )

    with httpx.Client(
        transport=httpx.MockTransport(handle), base_url="https://127.0.0.1:8094"
    ) as client:
        identity = {"model": "double", "dimensions": 2}
        assert runner.request_embeddings(
            client, "qwen3_embedding", identity, ["raw"], "document", 0.0001
        )[0] == [[1.0, 0.0]]
        runner.request_embeddings(client, "embeddinggemma2", identity, ["raw"], "document", 0.0001)
        assert observed[0]["input"] == ["raw"]
        assert observed[1]["messages"] == [
            [{"role": "user", "content": [{"type": "text", "text": "raw"}]}]
        ]
        with pytest.raises(RuntimeError, match="role not acknowledged"):
            runner.request_embeddings(client, "embeddinggemma2", identity, ["raw"], "query", 0.0001)


def test_environment_is_offline_and_project_local(runner: Any, tmp_path: Path) -> None:
    env = runner.environment(tmp_path, tmp_path / "code", tmp_path / ".tmp/e3")
    assert env["PYTHONNOUSERSITE"] == "1"
    assert env["PYTHONDONTWRITEBYTECODE"] == "1"
    assert env["HF_HUB_OFFLINE"] == env["TRANSFORMERS_OFFLINE"] == "1"
    assert env["TEMP"] == str(tmp_path / ".tmp/e3")
    assert env["PYTHONPATH"] == str(tmp_path / "code/src")
    with pytest.raises(RuntimeError):
        runner.environment(tmp_path, tmp_path / "code", tmp_path.parent / "outside")


def test_reaper_forces_only_owned_tree(runner: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    events = []

    class ChildDouble:
        def terminate(self) -> None:
            events.append("terminate-descendant")

        def kill(self) -> None:
            events.append("kill-descendant")

    descendant = ChildDouble()

    class ProcessDouble:
        pid = 42
        returncode = 0
        waits = 0

        def wait(self, timeout: float) -> None:
            assert timeout == 7.0
            self.waits += 1
            if self.waits == 1:
                raise subprocess.TimeoutExpired("double", timeout)

        def terminate(self) -> None:
            events.append("terminate-parent")

    class PsutilDouble:
        def children(self, recursive: bool) -> list[ChildDouble]:
            assert recursive
            return [descendant]

    monkeypatch.setattr(runner.psutil, "Process", lambda pid: PsutilDouble())
    monkeypatch.setattr(runner.psutil, "wait_procs", lambda procs, timeout: (procs, []))
    result = runner.reap_tree(ProcessDouble(), 7.0)
    assert result["forced"] is True
    assert events == ["terminate-descendant", "terminate-parent"]


def test_embedding_batches_consume_config_and_persist_raw(
    runner: Any, config: ComparisonConfig, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    cfg = ComparisonConfig.model_validate(config.model_dump() | {"batch_size": 2})
    observed = []

    def double(
        client: Any, family: str, identity: Any, texts: list[str], role: str, norm: float
    ) -> Any:
        observed.append((list(texts), role, norm))
        return [[1.0, 0.0] for _ in texts], 0.3

    monkeypatch.setattr(runner, "request_embeddings", double)
    vectors = runner.embed_all(
        None, cfg, {"family": "double"}, ["a", "b", "c"], "document", tmp_path / "raw.jsonl"
    )
    assert len(vectors) == 3
    assert [v[0] for v in observed] == [["a", "b"], ["c"]]
    assert len((tmp_path / "raw.jsonl").read_text().splitlines()) == 3


def test_latency_consumes_config_with_labelled_request_double(
    runner: Any, config: ComparisonConfig, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    cfg = ComparisonConfig.model_validate(
        config.model_dump()
        | {
            "warmup_count": 2,
            "latency_repetitions": 2,
            "latency_batch_sizes": [1, 2],
            "concurrency": 3,
        }
    )
    calls = []

    def request_double(
        client: Any, family: str, identity: Any, texts: list[str], role: str, norm: float
    ) -> Any:
        calls.append(len(texts))
        return [[1.0, 0.0] for _ in texts], len(texts) * 0.1

    monkeypatch.setattr(runner, "request_embeddings", request_double)
    runner.latency(None, cfg, {"family": "labelled-double"}, ["a", "b"], tmp_path)
    raw = json.loads((tmp_path / "latency.json").read_text())
    assert len(calls) == 2 + 2 * 2 * (1 + 3)
    assert len(raw["raw_trials"]) == 8
    assert raw["groups"]["concurrent/2"]["p95"] == 0.2
    assert "not_run" in raw["warm_latency"]


@pytest.mark.parametrize("reference,allow_tf32", [(False, False), (True, False), (True, True)])
@pytest.mark.parametrize(
    "failure_mode",
    [
        "request",
        "timeout",
        "interrupt",
        "child_exit",
        "doctor",
        "configuration",
        "success",
        "scratch_before",
        "scratch_after",
        "request_scratch",
        "reap_runtime",
        "reap_permission",
        "reap_interrupt",
        "reap_remaining",
        "reap_missing_evidence",
        "reap_nonzero_evidence",
        "reap_secondary",
        "start",
    ],
)
def test_live_variant_request_failure_reaps_and_preserves_evidence(
    runner: Any,
    config: ComparisonConfig,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    failure_mode: str,
    reference: bool,
    allow_tf32: bool,
) -> None:
    import image_correction.b3_cluster_smoke as b3
    import image_correction.cli as cli
    import image_correction.config as runtime_config

    config = ComparisonConfig.model_validate(
        config.model_dump()
        | {"reference": config.reference.model_dump() | {"allow_tf32": allow_tf32}}
    )
    monkeypatch.setenv("TORCH_ALLOW_TF32_CUBLAS_OVERRIDE", "1")
    backend = config.backends[1 if reference else 0]
    variant_name = (
        backend.family
        + "-baseline-current-"
        + (
            "reference-cuda-float32" + ("-tf32" if allow_tf32 else "")
            if reference
            else "gpu"
            if runner.retaining
            else "cuda-float16"
        )
    )
    events = []
    reaper_faults: dict[str, BaseException] = {
        "reap_runtime": RuntimeError("owned descendants remain"),
        "reap_permission": PermissionError("labelled reaper permission failure"),
        "reap_interrupt": KeyboardInterrupt("labelled reaper interrupt"),
        "reap_secondary": RuntimeError("owned descendants remain"),
    }
    unresolved = failure_mode.startswith("reap_")
    reaped = False
    payload = b"labelled running child scratch"
    sample = {"boards": [{"index": 0, "used_mib": 10}], "compute_processes_csv": ""}

    def gpu_double(seconds: float) -> dict[str, Any]:
        if reaped and failure_mode == "reap_secondary":
            raise OSError("labelled resource finalizer failure")
        return sample

    monkeypatch.setattr(runner, "gpu_sample", gpu_double)
    monkeypatch.setattr(runner, "port_free", lambda port: True)
    admitted: list[Path] = []

    def doctor_double(args: list[str], *, config_bytes: bytes) -> int:
        assert args[0] == "doctor"
        profile = Path(args[args.index("--config") + 1])
        # Real production admission, with a canonical-shaped root; no model/credential I/O.
        resolved = runtime_config.load_runtime_settings(
            profile, tmp_path, config_bytes=config_bytes
        )
        assert resolved.config_path == profile
        assert profile.parent == tmp_path / "configs/evaluation"
        assert len(list(profile.parent.glob("*.local.yaml"))) == 2
        admitted.append(profile)
        events.append("doctor")
        return 1 if failure_mode == "doctor" else 0

    monkeypatch.setattr(cli, "main", doctor_double)

    class ScratchDouble:
        root = tmp_path

        def __init__(self) -> None:
            self.actual = b3.OwnedScratch.create(tmp_path)
            self.run = self.actual.run
            (self.run / "child-bytes").write_bytes(payload)

        tokens: ClassVar[dict[str, str]] = {
            "embedding": "generated-dummy-token-for-labelled-double"
        }

        def add_tree(self, path: Path) -> None:
            self.actual.add_tree(path)
            (path / "child-bytes").write_bytes(payload)

        def remove(self) -> int:
            if admitted:
                assert all(profile.is_file() for profile in admitted)
            events.append("scratch-remove")
            if failure_mode in {"scratch_before", "request_scratch"}:
                raise OSError("labelled scratch cleanup failure")
            removed = self.actual.remove()
            if failure_mode == "scratch_after":
                raise OSError("labelled scratch cleanup failure")
            return removed

        @property
        def trees(self) -> dict[Path, tuple[int, int]]:
            # The profile must survive until all owned teardown has completed.
            if admitted:
                assert all(profile.is_file() for profile in admitted)
            return self.actual.trees

    owned = ScratchDouble()
    monkeypatch.setattr(b3.OwnedScratch, "create", lambda root: owned)
    monkeypatch.setattr(b3, "generate_material", lambda *args: None)
    if failure_mode == "configuration":
        real_overlay = runner.overlay

        def invalid_overlay(*args: Any, **kwargs: Any) -> dict[str, Any]:
            raw: dict[str, Any] = real_overlay(*args, **kwargs)
            del raw["service_profile"]
            return raw

        monkeypatch.setattr(runner, "overlay", invalid_overlay)
    monkeypatch.setattr(runner.ssl, "create_default_context", lambda **kwargs: None)
    identity = {
        "family": backend.family,
        "model": "labelled-double",
        "dimensions": 2,
        "dtype": "float32" if reference else "float16",
    }
    monkeypatch.setattr(
        runner.EmbeddingRunIdentity,
        "from_service_info",
        lambda value: type("IdentityDouble", (), {"model_dump": lambda self, **kwargs: identity})(),
    )

    class PopenDouble:
        pid = 987654321
        returncode = 0

        def poll(self) -> None:
            return None

        def wait(self, *, timeout: float) -> None:
            assert timeout == config.shutdown_seconds

    def popen_double(command: list[str], **kwargs: Any) -> PopenDouble:
        child_profile = Path(command[command.index("--profile") + 1])
        assert child_profile == admitted[0]
        assert (
            runtime_config.load_runtime_settings(child_profile, tmp_path).config_path
            == child_profile
        )
        if failure_mode == "start":
            raise PermissionError("labelled start failure")
        output = Path(command[command.index("--output") + 1])
        if reference:
            assert command[command.index("--allow-tf32") + 1] == str(allow_tf32).lower()
            assert "TORCH_ALLOW_TF32_CUBLAS_OVERRIDE" not in kwargs["env"]
            runner.write_json(
                output / "child-environment.json",
                {
                    "precision": {
                        "device": "cuda",
                        "device_ids": ["CUDA0"],
                        "dtype": "float32",
                        "tf32": {
                            "requested_allow_tf32": allow_tf32,
                            "cuda_matmul_allow_tf32": allow_tf32,
                            "cudnn_allow_tf32": allow_tf32,
                        },
                    }
                },
            )
        else:
            assert "--allow-tf32" not in command
            assert kwargs["env"]["TORCH_ALLOW_TF32_CUBLAS_OVERRIDE"] == "1"
        return PopenDouble()

    monkeypatch.setattr(runner.subprocess, "Popen", popen_double)
    monkeypatch.setattr(
        runner.subprocess,
        "run",
        lambda command, **kwargs: subprocess.CompletedProcess(
            command, 0, (ROOT / command[2].removeprefix("HEAD:")).read_bytes()
        ),
    )

    actual_reap = runner.reap_tree

    class DescendantDouble:
        def kill(self) -> None:
            events.append("kill-descendant")

    descendant = DescendantDouble()
    if failure_mode == "reap_remaining":
        monkeypatch.setattr(
            runner.psutil,
            "Process",
            lambda pid: type(
                "ParentDouble", (), {"children": lambda self, **kwargs: [descendant]}
            )(),
        )
        monkeypatch.setattr(runner.psutil, "wait_procs", lambda children, **kwargs: ([], children))

    def reap(process: Any, seconds: float) -> dict[str, Any]:
        nonlocal reaped
        assert (owned.run / "stop").is_file()
        assert admitted[0].is_file()
        events.append("reap")
        reaped = True
        if failure_mode in reaper_faults:
            raise reaper_faults[failure_mode]
        if failure_mode == "reap_remaining":
            evidence: dict[str, Any] = actual_reap(process, seconds)
            return evidence
        if failure_mode == "reap_missing_evidence":
            return {"forced": False, "exit_code": 0}
        if failure_mode == "reap_nonzero_evidence":
            return {"forced": False, "exit_code": 0, "descendants_remaining": 1}
        if failure_mode in {"child_exit", "success", "scratch_before", "scratch_after"}:
            # A healthy-looking final snapshot must not override a failed process exit.
            target = tmp_path / "runs" / variant_name / "child-lifecycle.json"
            target.write_text(
                json.dumps(
                    {
                        "closed": True,
                        "worker_count": 0,
                        "cleanup_error_code": None,
                        "max_observed_batch_requests": 2,
                    }
                )
            )
        return {
            "forced": False,
            "exit_code": 2 if failure_mode == "child_exit" else 0,
            "descendants_remaining": 0,
        }

    monkeypatch.setattr(runner, "reap_tree", reap)

    class ClientDouble:
        def __enter__(self) -> ClientDouble:
            return self

        def __exit__(self, *args: Any) -> None:
            events.append("http-close")

        def get(self, *args: Any, **kwargs: Any) -> httpx.Response:
            return httpx.Response(200, json={}, request=httpx.Request("GET", "https://127.0.0.1"))

    monkeypatch.setattr(runner.httpx, "Client", lambda **kwargs: ClientDouble())

    def fail(*args: Any) -> Any:
        if failure_mode in {"request", "request_scratch"} or unresolved:
            raise RuntimeError("labelled inference failure")
        if failure_mode == "timeout":
            raise TimeoutError("labelled timeout")
        if failure_mode == "interrupt":
            raise KeyboardInterrupt("labelled interrupt")
        return [[1.0, 0.0] for _ in args[3]], 0.1

    monkeypatch.setattr(runner, "request_embeddings", fail)
    monkeypatch.setattr(runner, "evaluate", lambda *args: [])
    real_dataset_loader = runner.load_dataset

    def frozen_dataset_loader(encoded: bytes) -> Any:
        assert isinstance(encoded, bytes), "variant reopened a dataset path after verification"
        return real_dataset_loader(encoded)

    monkeypatch.setattr(runner, "load_dataset", frozen_dataset_loader)
    run_dir = tmp_path / "runs"
    run_dir.mkdir()
    base_profile = (
        ROOT
        / "configs/services"
        / ("embedding-gemma2.example.yaml" if reference else "embedding-b3-single-gpu.example.yaml")
    )
    paths = {
        backend.family + "_profile": base_profile,
        backend.family + "_interpreter": tmp_path / "python",
        "temp_parent": tmp_path / ".tmp/e3",
        "cache_parent": tmp_path / ".cache/e3",
        "dataset": DATA / "synthetic-v1.jsonl",
        "sanity_dataset": DATA / "sanity-v1.jsonl",
    }
    reasons = {
        "request": "labelled inference failure",
        "child_exit": "lifecycle gate failed",
        "doctor": "doctor failed",
        "configuration": "must declare service_profile",
        "timeout": "labelled timeout",
        "interrupt": "labelled interrupt",
        "scratch_before": "labelled scratch cleanup failure",
        "scratch_after": "labelled scratch cleanup failure",
        "request_scratch": "labelled inference failure",
        "reap_runtime": "owned descendants remain",
        "reap_permission": "labelled reaper permission failure",
        "reap_interrupt": "labelled reaper interrupt",
        "reap_remaining": "owned descendants remain",
        "reap_missing_evidence": "owned process closure evidence missing",
        "reap_nonzero_evidence": "owned process closure evidence missing",
        "reap_secondary": "owned descendants remain",
        "start": "labelled start failure",
    }
    expected_error = {
        "configuration": runtime_config.ConfigurationError,
        "timeout": TimeoutError,
        "interrupt": KeyboardInterrupt,
        "scratch_before": OSError,
        "scratch_after": OSError,
        "reap_permission": PermissionError,
        "reap_interrupt": KeyboardInterrupt,
        "start": PermissionError,
    }.get(failure_mode, RuntimeError)
    if runner.retaining:
        with pytest.raises(
            runner.CleanupUnsupportedError, match="shared_namespace_binding_unavailable"
        ):
            runner.run_variant(
                tmp_path,
                ROOT,
                run_dir,
                config,
                paths,
                backend,
                "baseline",
                False,
                False,
                reference=reference,
            )
        directory = run_dir / variant_name
        assert not events
        assert not (directory / "baseline.json").exists()
        assert json.loads((directory / "failure.json").read_bytes())["reason"] == (
            "E3 live cleanup unsupported: shared_namespace_binding_unavailable"
        )
        assert not list((tmp_path / "configs/evaluation").glob("*"))
        return
    real_write_json = runner.write_json

    def write_double(path: Path, value: Any) -> None:
        real_write_json(path, value)
        if failure_mode == "reap_secondary" and path.name == "cleanup.json":
            raise ValueError("labelled cleanup evidence write failure")

    monkeypatch.setattr(runner, "write_json", write_double)
    with (
        runner.tracked_inputs(
            tmp_path,
            ROOT,
            run_dir,
            [base_profile, paths["dataset"], paths["sanity_dataset"]],
            config.resource_probe_seconds,
        ),
        nullcontext()
        if failure_mode == "success"
        else pytest.raises(expected_error, match=reasons[failure_mode]) as caught,
    ):
        result = runner.run_variant(
            tmp_path,
            ROOT,
            run_dir,
            config,
            paths,
            backend,
            "baseline",
            False,
            False,
            reference=reference,
        )
    directory = run_dir / variant_name
    assert (directory / "failure.json").is_file() == (failure_mode != "success")
    if failure_mode == "success" and reference:
        expected_precision = {
            "device": "cuda",
            "device_ids": ["CUDA0"],
            "dtype": "float32",
            "tf32": {
                "requested_allow_tf32": allow_tf32,
                "cuda_matmul_allow_tf32": allow_tf32,
                "cudnn_allow_tf32": allow_tf32,
            },
        }
        assert json.loads((directory / "precision.json").read_bytes()) == expected_precision
        assert result["precision"] == expected_precision
    if failure_mode == "configuration":
        failure = json.loads((directory / "failure.json").read_text())
        assert failure["reason"] == "configuration must declare service_profile explicitly"
        assert failure["cause_type"] is None
    cleanup_report = json.loads((directory / "cleanup.json").read_text())
    if failure_mode == "reap_secondary":
        assert "vram_returned" not in cleanup_report
        assert "port_free" not in cleanup_report
    else:
        assert cleanup_report["vram_returned"] is True
        assert cleanup_report["port_free"] is True
    if unresolved or failure_mode == "start":
        # Check preservation before additive metadata so the historical control
        # fails on wrongful deletion itself, rather than on a missing new field.
        assert all((tree / "child-bytes").read_bytes() == payload for tree in owned.actual.trees)
        assert cleanup_report["process_start_attempted"] is True
        assert cleanup_report["process_started"] is (failure_mode != "start")
        if failure_mode == "start":
            assert "pid" not in cleanup_report
            assert cleanup_report["process_start_error_class"] == "PermissionError"
            assert "process_closure_error_class" not in cleanup_report
        else:
            assert cleanup_report["pid"] == PopenDouble.pid
            assert cleanup_report["process_closure_error_class"] == expected_error.__name__
        assert cleanup_report["processes_closed"] is False
        assert "descendants_remaining" not in cleanup_report
        assert "exit_code" not in cleanup_report
        assert cleanup_report["scratch_removed_bytes"] == 0
        assert cleanup_report["scratch_retained"] == [
            {
                "path": tree.relative_to(tmp_path).as_posix(),
                "reason": "owned_process_closure_unconfirmed",
            }
            for tree in owned.actual.trees
        ]
        if failure_mode in reaper_faults:
            assert caught is not None
            assert caught.value is reaper_faults[failure_mode]
        failure = json.loads((directory / "failure.json").read_bytes())
        assert failure["reason_type"] == expected_error.__name__
        if failure_mode == "reap_secondary":
            assert failure["cleanup_error_classes"] == ["OSError", "ValueError"]
        else:
            assert "cleanup_error_classes" not in failure
    elif failure_mode in {"scratch_before", "scratch_after", "request_scratch"}:
        # A remover that raises may have made partial progress; no byte count
        # is confirmed until it returns successfully.
        assert "scratch_removed_bytes" not in cleanup_report
        assert cleanup_report["scratch_retained"] == [
            {"path": tree.relative_to(tmp_path).as_posix(), "reason": "scratch_cleanup_failed"}
            for tree in owned.actual.trees
        ]
        if failure_mode == "request_scratch":
            failure = json.loads((directory / "failure.json").read_bytes())
            assert failure["reason_type"] == "RuntimeError"
            assert failure["cleanup_error_classes"] == ["OSError"]
        assert owned.run.exists() == (failure_mode != "scratch_after")
    else:
        assert cleanup_report["scratch_removed_bytes"] >= 0
        assert all(not tree.exists() for tree in owned.actual.trees)
        assert "scratch_retained" not in cleanup_report
        assert not owned.run.exists()
    if not unresolved:
        started = failure_mode not in {"configuration", "doctor", "start"}
        assert cleanup_report["process_started"] is started
        assert cleanup_report["processes_closed"] is started
        assert "process_closure_error_class" not in cleanup_report
        assert cleanup_report["process_start_attempted"] is (
            failure_mode not in {"configuration", "doctor"}
        )
    assert_staging_cleanup(runner, tmp_path)
    assert_staging_cleanup(runner, tmp_path)
    encoded = (directory / "profile.yaml").read_bytes()
    assert (directory / "base/profile.yaml").read_bytes() == base_profile.read_bytes()
    base_manifest = json.loads((directory / "base/profile-sha256.json").read_text())
    assert base_manifest["sha256"] == hashlib.sha256(base_profile.read_bytes()).hexdigest()
    manifest = json.loads((directory / "profile-sha256.json").read_text())
    assert manifest["sha256"] == hashlib.sha256(encoded).hexdigest()
    assert manifest["config_path"].startswith("configs/evaluation/r3-e3-runs-")
    if failure_mode == "configuration":
        assert events == ["scratch-remove"]
    elif failure_mode == "doctor":
        assert events == ["doctor", "scratch-remove"]
    elif failure_mode == "start":
        assert events == ["doctor"]
    elif unresolved:
        assert events == ["doctor", "http-close", "reap"] + (
            ["kill-descendant"] if failure_mode == "reap_remaining" else []
        )
    else:
        assert events == ["doctor", "http-close", "reap", "scratch-remove"]


@pytest.mark.parametrize("fail", [False, True])
def test_variant_profile_exact_bytes_and_cleanup(runner: Any, tmp_path: Path, fail: bool) -> None:
    output = tmp_path / "runs/custom-run/custom-arm"
    output.mkdir(parents=True)
    with (
        pytest.raises(RuntimeError, match="labelled body failure") if fail else nullcontext(),
        runner.variant_profile(
            tmp_path, output.parent, output, "custom-arm", {"text": "mẫu\nnext"}
        ) as profile,
    ):
        assert profile.parent == tmp_path / "configs/evaluation"
        assert profile.read_bytes() == (output / "profile.yaml").read_bytes()
        assert b"\r\n" not in profile.read_bytes()
        if fail:
            raise RuntimeError("labelled body failure")
    if runner.retaining:
        assert profile.read_bytes() == (output / "profile.yaml").read_bytes()
        assert_staging_cleanup(runner, tmp_path)
    else:
        assert not profile.exists()
    assert (output / "profile.yaml").is_file()


def test_variant_profile_collision_preserves_existing_file(runner: Any, tmp_path: Path) -> None:
    output = tmp_path / "runs/custom-run/custom-arm"
    output.mkdir(parents=True)
    profile = tmp_path / "configs/evaluation/r3-e3-custom-run-custom-arm.local.yaml"
    profile.parent.mkdir(parents=True)
    profile.write_bytes(b"existing test-owned profile")
    with (
        pytest.raises(FileExistsError),
        runner.variant_profile(tmp_path, output.parent, output, "custom-arm", {}),
    ):
        pytest.fail("must refuse occupied profile")
    assert profile.read_bytes() == b"existing test-owned profile"


def test_variant_profile_evidence_failure_removes_config(runner: Any, tmp_path: Path) -> None:
    output = tmp_path / "runs/custom-run/custom-arm"
    output.mkdir(parents=True)
    (output / "profile.yaml").write_bytes(b"existing evidence")
    with (
        pytest.raises(FileExistsError),
        runner.variant_profile(tmp_path, output.parent, output, "custom-arm", {}),
    ):
        pytest.fail("must refuse occupied evidence")
    assert_staging_cleanup(runner, tmp_path)
    assert (output / "profile.yaml").read_bytes() == b"existing evidence"


def test_variant_profile_changed_identity_is_retained(runner: Any, tmp_path: Path) -> None:
    output = tmp_path / "runs/custom-run/custom-arm"
    output.mkdir(parents=True)
    with (
        pytest.raises(
            RuntimeError,
            match=(
                "shared_namespace_binding_unavailable"
                if runner.retaining
                else "identity changed; retained"
            ),
        ),
        runner.variant_profile(tmp_path, output.parent, output, "custom-arm", {}) as profile,
    ):
        profile.unlink()
        profile.write_bytes(b"foreign profile must survive")
    assert profile.is_file()
    assert profile.read_bytes() == b"foreign profile must survive"


@pytest.mark.parametrize("mode", ["path", "yaml", "schema"])
def test_configuration_error_cli_reports_controlled_reason_and_cause(
    runner: Any,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    mode: str,
) -> None:
    from image_correction.config import ConfigurationError, load_runtime_settings

    invalid = tmp_path / ("runs/profile.yaml" if mode == "path" else "configs/profile.yaml")
    invalid.parent.mkdir()
    invalid.write_text(
        "service_profile: embedding\nvlm_diagnostic: null\nprivate-payload-marker: true"
        if mode == "schema"
        else "private-payload-marker: ["
    )

    def refused(args: Any) -> None:
        load_runtime_settings(invalid, tmp_path)

    monkeypatch.setattr(runner, "run", refused)
    monkeypatch.setattr(runner.sys, "argv", ["e3", "--root", str(tmp_path)])
    assert runner.main() == 2
    detail = json.loads(capsys.readouterr().out)
    assert {key: detail[key] for key in ("status", "reason_type", "reason", "cause_type")} == {
        "status": "failed",
        "reason_type": "ConfigurationError",
        "reason": (
            "configuration did not pass validation"
            if mode == "schema"
            else "configuration could not be loaded"
        ),
        "cause_type": {
            "path": "ProjectPathError",
            "yaml": "ParserError",
            "schema": "ValidationError",
        }[mode],
    }
    assert "private-payload-marker" not in json.dumps(detail)
    assert detail["frames"]
    assert all(set(frame) == {"file", "line"} for frame in detail["frames"])
    try:
        raise ValueError("private-validation-payload-marker")
    except ValueError as cause:
        error = ConfigurationError("configuration did not pass validation")
        error.__cause__ = cause
    safe = runner.failure_reason(error)
    assert {key: safe[key] for key in ("reason_type", "reason", "cause_type")} == {
        "reason_type": "ConfigurationError",
        "reason": "configuration did not pass validation",
        "cause_type": "ValueError",
    }
    assert "private-validation-payload-marker" not in json.dumps(safe)


def test_manifest_corruption_is_refused(tmp_path: Path) -> None:
    altered = tmp_path / "altered.jsonl"
    altered.write_bytes((DATA / "synthetic-v1.jsonl").read_bytes() + b"\n")
    with pytest.raises(ValueError, match="hash mismatch"):
        verify_dataset_manifest(DATA / "manifest.json", altered)


def test_allocator_stats_are_device_bound_and_cpu_refuses_cuda(runner: Any) -> None:
    events: list[str | int] = []

    class CudaDouble:
        available = False

        def is_available(self) -> bool:
            return self.available

        def init(self) -> None:
            events.append("init")

        def reset_peak_memory_stats(self, device: int) -> None:
            events.append(device)

    cuda = CudaDouble()
    torch = type("TorchDouble", (), {"cuda": cuda})()
    assert runner.prepare_allocator_stats(torch, "CUDA2") == 2
    assert events == ["init", 2]
    assert runner.prepare_allocator_stats(torch, "cpu") is None
    cuda.available = True
    with pytest.raises(RuntimeError, match="still sees CUDA"):
        runner.prepare_allocator_stats(torch, "cpu")


@pytest.mark.parametrize(
    "family,cpu",
    [("qwen3_embedding", False), ("embeddinggemma2", False), ("embeddinggemma2", True)],
)
def test_overlay_overrides_reach_validated_service_schema(
    runner: Any, config: ComparisonConfig, tmp_path: Path, family: str, cpu: bool
) -> None:
    from types import SimpleNamespace

    from image_correction.config import RuntimeSettings, resolve_runtime_settings

    raw_config = config.model_dump() | {
        "lease_seconds": 5.0,
        "cache_parent": ".cache/custom-evaluation",
        "qwen_candidate_instruction": "Retrieve the named synthetic object.",
    }
    position = 0 if family == "qwen3_embedding" else 1
    raw_config["backends"][position]["port"] = 18093 + position
    cfg = ComparisonConfig.model_validate(raw_config)
    backend = cfg.backends[position]
    owned = SimpleNamespace(
        root=tmp_path, run=tmp_path / ".tmp/b3-20261008t000000-0000000000000000"
    )
    owned.run.mkdir(parents=True)
    name = (
        "embedding-b3-single-gpu.example.yaml" if position == 0 else "embedding-gemma2.example.yaml"
    )
    raw = runner.overlay(
        ROOT / "configs/services" / name,
        tmp_path,
        owned,
        cfg,
        backend,
        family == "qwen3_embedding",
        cpu,
    )
    settings = RuntimeSettings.model_validate(raw)
    resolved = resolve_runtime_settings(settings, tmp_path)
    assert settings.knowledge is not None
    embedding = settings.knowledge.embedding
    api = settings.knowledge.embedding_service
    assert api.bind_host == "127.0.0.1"
    assert api.port == 18093 + position
    assert api.tls is not None
    assert api.tls.mode == "service"
    assert api.allow_remote_bind is False
    assert settings.model_setup is not None
    assert settings.model_setup.allow_network is False
    assert settings.model_setup.hf_token_file is None
    assert embedding.cache_path == str(tmp_path / cfg.cache_parent / owned.run.name)
    assert resolved.component_paths["knowledge_embedding_cache"] == Path(embedding.cache_path)
    assert embedding.temp_path == str(owned.run / "temp")
    if cpu:
        assert embedding.device_ids == ("cpu",)
        assert embedding.dtype == "float32"
        assert embedding.gpu_sharing is None
        assert embedding.max_vram_bytes_per_worker == 0
    else:
        assert embedding.gpu_sharing is not None
        assert embedding.gpu_sharing.lease_timeout_seconds == 5.0
        base = yaml.safe_load((ROOT / "configs/services" / name).read_bytes())
        assert (
            embedding.max_vram_bytes_per_worker
            == base["knowledge"]["embedding"]["max_vram_bytes_per_worker"]
        )
    if position == 0:
        assert embedding.instruction == cfg.qwen_candidate_instruction


def test_cooldown_consumes_override_without_real_sleep(
    runner: Any, config: ComparisonConfig, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    cfg = ComparisonConfig.model_validate(config.model_dump() | {"cooldown_seconds": 301.0})
    elapsed = [0.0]

    def sleep_double(seconds: float) -> None:
        assert 0 < seconds <= 30.0
        elapsed[0] += seconds

    monkeypatch.setattr(runner.time, "monotonic", lambda: elapsed[0])
    monkeypatch.setattr(runner.time, "sleep", sleep_double)
    runner.cooldown(cfg, tmp_path, 1)
    assert elapsed == [301.0]
    assert json.loads((tmp_path / "cooldown-1-start.json").read_text())["seconds"] == 301.0
    assert (tmp_path / "cooldown-1-end.json").is_file()


@pytest.mark.parametrize("inherited_vram", [1, 3_221_225_472])
@pytest.mark.parametrize("original_profile", [False, True])
def test_cpu_profile_first_request_admission_and_error_mapping(
    runner: Any,
    config: ComparisonConfig,
    tmp_path: Path,
    inherited_vram: int,
    original_profile: bool,
) -> None:
    """Real admission/scheduler/HTTP; labelled inventory and model, no live inference."""
    from types import SimpleNamespace

    from fastapi.testclient import TestClient

    from image_correction.config import RuntimeSettings, resolve_runtime_settings
    from image_correction.embedding_gemma2_artifacts import EmbeddingGemma2Prompts
    from image_correction.embedding_gemma2_backend import (
        EmbeddingGemma2BackendError,
        _admit_resources,
    )
    from image_correction.embedding_server import create_managed_embedding_app
    from image_correction.knowledge_runtime import assemble_knowledge_runtime_settings
    from image_correction.managed_embeddings import (
        ManagedEmbeddingBackendResult,
        ManagedEmbeddingService,
        ManagedEmbeddingSettings,
    )
    from image_correction.qwen_embedding_backend import _DeviceSelection
    from image_correction.resource_envelope import HostMemory, ResourceInventory

    base = yaml.safe_load((ROOT / "configs/services/embedding-gemma2.example.yaml").read_bytes())
    base["knowledge"]["embedding"]["max_vram_bytes_per_worker"] = inherited_vram
    owned_run = tmp_path / ".tmp/owned-double"
    owned_run.mkdir(parents=True)
    raw = runner.overlay(
        yaml.safe_dump(base).encode(),
        tmp_path,
        SimpleNamespace(run=owned_run),
        config,
        config.backends[1],
        False,
        True,
    )
    # All comparison inputs, budgets and deadlines stay explicit and byte-value equal.
    expected = base["knowledge"]["embedding"]
    for key in (
        "max_batch_inputs",
        "max_length_tokens",
        "max_concurrent_requests",
        "worker_count",
        "request_timeout_seconds",
        "max_ram_bytes",
        "modalities",
        "snapshot_path",
    ):
        assert raw["knowledge"]["embedding"][key] == expected[key]
    assert raw["knowledge"]["embedding_service"]["request_timeout_seconds"] == 65.0
    if original_profile:
        raw["knowledge"]["embedding"]["max_vram_bytes_per_worker"] = inherited_vram
    resolved = resolve_runtime_settings(RuntimeSettings.model_validate(raw), tmp_path)
    runtime = assemble_knowledge_runtime_settings(resolved)
    settings = runtime.managed_embedding
    assert settings is not None
    dimensions = settings.dimensions
    events: list[str] = []

    class ModelDouble:
        async def encode_role(self, texts: Any, *, role: str) -> ManagedEmbeddingBackendResult:
            assert list(texts) == ["startup probe"] and role == "query"
            events.append("encode")
            return ManagedEmbeddingBackendResult(
                vectors=((1.0, *([0.0] * (dimensions - 1))),), token_counts=(3,)
            )

        async def aclose(self) -> None:
            events.append("close")

    async def factory(settings: ManagedEmbeddingSettings, *, device_id: str) -> Any:
        assert device_id == "cpu"
        events.append("worker-start")
        try:
            _admit_resources(
                settings,
                _DeviceSelection(torch_device="cpu", inventory_id=None),
                ResourceInventory(HostMemory(32_000_000_000, 16_000_000_000), ()),
                images_enabled=True,
            )
        except EmbeddingGemma2BackendError as error:
            events.append(error.code)
            raise
        events.append("load-double")
        return ModelDouble()

    service = ManagedEmbeddingService(settings=settings, backend_factory=factory)
    app = create_managed_embedding_app(
        service=service,
        api_settings=runtime.managed_embedding_api,
        model=settings.model,
        dimensions=settings.dimensions,
        prompts=EmbeddingGemma2Prompts(
            query_prompt_name="SearchQuery",
            query="task: search result | query: ",
            document_prompt_name="Document",
            document="title: none | text: ",
        ),
    )
    with TestClient(app) as client:
        identity = client.get("/v1/service-info").json()["identity"]

        class HttpxBoundaryDouble:
            def post(self, *args: Any, **kwargs: Any) -> httpx.Response:
                # Installed Starlette's in-process client uses httpx2; production E3
                # uses pinned httpx. Adapt only that test transport, keeping HTTP bytes.
                response = client.post(*args, **kwargs)
                return httpx.Response(
                    response.status_code,
                    content=response.content,
                    headers=response.headers,
                    request=httpx.Request("POST", "https://127.0.0.1/v1/embeddings"),
                )

        boundary = HttpxBoundaryDouble()
        if original_profile:
            with (
                pytest.raises(httpx.HTTPStatusError) as caught,
                runner.failure_scope(tmp_path, "parent_variant"),
            ):
                runner.request_embeddings(
                    boundary, settings.family, identity, ["startup probe"], "query", 1e-5
                )
            assert caught.value.response.status_code == 503
            failure = json.loads((tmp_path / "failure.json").read_text())
            assert failure["http_status_code"] == 503
            assert failure["service_error_code"] == "managed_embedding_backend_unavailable"
            assert events == ["worker-start", "managed_embedding_vram_invalid"]
        else:
            vectors, _ = runner.request_embeddings(
                boundary, settings.family, identity, ["startup probe"], "query", 1e-5
            )
            assert len(vectors) == 1
    assert service.snapshot().closed and service.snapshot().worker_count == 0
    assert service.snapshot().admitted == service.snapshot().completed == 1
    if not original_profile:
        assert events == ["worker-start", "load-double", "encode", "close"]


@pytest.mark.parametrize(
    "status,code",
    [
        (400, "invalid_request"),
        (503, "service_busy"),
        (504, "managed_embedding_timeout"),
        (504, "request_timeout"),
        (400, "managed_embedding_close_timeout"),
        (400, "managed_embedding_modality_unsupported"),
    ],
)
def test_http_failure_evidence_persists_status_code_without_payload(
    runner: Any, tmp_path: Path, status: int, code: str
) -> None:
    response = httpx.Response(
        status,
        json={"error": {"code": code, "message": "private-body-marker"}},
        headers={"x-request-id": "private-header-marker"},
        request=httpx.Request("POST", "https://127.0.0.1/private-url-marker"),
    )
    with (
        pytest.raises(httpx.HTTPStatusError) as caught,
        runner.failure_scope(tmp_path, "parent_variant"),
    ):
        response.raise_for_status()
    failure = json.loads((tmp_path / "failure.json").read_text())
    assert failure["http_status_code"] == status
    assert failure["service_error_code"] == code
    assert "private-" not in json.dumps(failure)
    assert failure["reason"] == "exception message redacted; inspect traceback frame locations"
    outer = RuntimeError("owned process closure evidence missing")
    outer.__cause__ = caught.value
    chain = runner.failure_reason(outer)
    assert chain["reason"] == "owned process closure evidence missing"
    assert chain["prior_failure"]["http_status_code"] == status
    assert chain["prior_failure"]["service_error_code"] == code


@pytest.mark.parametrize(
    "body",
    [
        b"not JSON private-marker",
        b"[]",
        b"null",
        b'"text"',
        b'{"error":null}',
        b'{"error":[]}',
        b'{"error":{"code":[]}}',
        b'{"error":{"code":"private-marker"}}',
        b'{"error":{"code":"request_timeout "}}',
        b'{"error":{"code":"request_timeout"},"padding":"' + b"x" * 4096 + b'"}',
        b"[" * 1000 + b"]" * 1000,
    ],
)
def test_http_failure_evidence_rejects_untrusted_body_shapes(runner: Any, body: bytes) -> None:
    response = httpx.Response(502, content=body, request=httpx.Request("POST", "https://127.0.0.1"))
    with pytest.raises(httpx.HTTPStatusError) as caught:
        response.raise_for_status()
    detail = runner.failure_reason(caught.value)
    assert detail["http_status_code"] == 502
    assert detail["service_error_code"] == "unrecognized_service_error"
    assert "private-marker" not in json.dumps(detail)


def test_http_failure_unread_stream_does_not_mask_original_exception(runner: Any) -> None:
    response = httpx.Response(
        503,
        stream=httpx.ByteStream(b"private-body-marker"),
        request=httpx.Request("POST", "https://127.0.0.1"),
    )
    with pytest.raises(httpx.HTTPStatusError) as caught:
        response.raise_for_status()
    detail = runner.failure_reason(caught.value)
    assert detail["http_status_code"] == 503
    assert detail["service_error_code"] == "unrecognized_service_error"
    assert "private-body-marker" not in json.dumps(detail)


def test_http_failure_allowlist_covers_public_service_source_codes(runner: Any) -> None:
    managed = ast.parse((EXPECTED_SOURCE / "image_correction/managed_embeddings.py").read_text())
    managed_codes = {
        node.value
        for node in ast.walk(managed)
        if isinstance(node, ast.Constant)
        and isinstance(node.value, str)
        and node.value.startswith("managed_embedding_")
    }
    # Vector validation errors collapse to managed_embedding_failed in _run_batch.
    internal_codes = {"managed_embedding_invalid_response"}
    assert internal_codes <= managed_codes
    public_codes = managed_codes - internal_codes
    server = ast.parse((EXPECTED_SOURCE / "image_correction/embedding_server.py").read_text())
    for node in ast.walk(server):
        if not isinstance(node, ast.Call) or not isinstance(node.func, ast.Name):
            continue
        index = {"_error_response": 1, "_send_error": 2}.get(node.func.id)
        if index is not None and len(node.args) > index:
            code = node.args[index]
            if isinstance(code, ast.Constant) and isinstance(code.value, str):
                public_codes.add(code.value)
    assert public_codes <= runner.SAFE_SERVICE_ERROR_CODES
    assert not internal_codes & runner.SAFE_SERVICE_ERROR_CODES


@given(code=st.text())
def test_http_failure_code_projection_is_an_exact_allowlist(code: str) -> None:
    specification = importlib.util.spec_from_file_location(
        "e3_failure_property", Path(os.environ.get("E3_RUNNER_PATH", str(SCRIPT)))
    )
    assert specification and specification.loader
    runner = importlib.util.module_from_spec(specification)
    specification.loader.exec_module(runner)
    response = httpx.Response(
        503,
        json={"error": {"code": code, "message": "private-marker"}},
        request=httpx.Request("POST", "https://127.0.0.1"),
    )
    error = httpx.HTTPStatusError("private-marker", request=response.request, response=response)
    assert runner.http_failure_evidence(error) == {
        "http_status_code": 503,
        "service_error_code": code
        if code in runner.SAFE_SERVICE_ERROR_CODES
        else "unrecognized_service_error",
    }


@pytest.mark.parametrize(
    "name,value",
    [("enabled", False), ("device", "cpu"), ("dtype", "bfloat16"), ("allow_tf32", True)],
)
def test_reference_nondefault_override(config: ComparisonConfig, name: str, value: Any) -> None:
    raw = config.model_dump()
    raw["reference"][name] = value
    selected = ComparisonConfig.model_validate(raw).reference
    assert getattr(selected, name) == value
    suffix = "-tf32" if selected.device == "cuda" and selected.allow_tf32 else ""
    assert selected.result_key == f"gemma-reference-{selected.device}-{selected.dtype}{suffix}"


@pytest.mark.parametrize("name", list(ReferenceConfig.model_fields))
def test_reference_fields_require_explicit_profile_values(
    config: ComparisonConfig, name: str
) -> None:
    raw = config.model_dump()
    del raw["reference"][name]
    with pytest.raises(ValidationError):
        ComparisonConfig.model_validate(raw)


@pytest.mark.parametrize(
    "change",
    [
        {"dtype": "float16"},
        {"device": "CUDA0"},
        {"allow_tf32": 0},
        {"enabled": "false"},
        {"extra": 1},
    ],
)
def test_reference_rejects_invalid_values(config: ComparisonConfig, change: dict[str, Any]) -> None:
    raw = config.model_dump()
    raw["reference"].update(change)
    with pytest.raises(ValidationError):
        ComparisonConfig.model_validate(raw)


@pytest.mark.parametrize("device", ["cpu", "cuda"])
@pytest.mark.parametrize("dtype", ["float32", "bfloat16"])
@pytest.mark.parametrize("allow_tf32", [False, True])
@pytest.mark.parametrize("enabled", [False, True])
def test_reference_names_never_relabel_precision(
    device: str, dtype: str, allow_tf32: bool, enabled: bool
) -> None:
    selected = ReferenceConfig.model_validate(
        {"enabled": enabled, "device": device, "dtype": dtype, "allow_tf32": allow_tf32}
    )
    suffix = "-tf32" if device == "cuda" and allow_tf32 else ""
    assert selected.precision_name == f"{device}-{dtype}{suffix}"
    assert selected.result_key == f"gemma-reference-{device}-{dtype}{suffix}"


@pytest.mark.parametrize("device", ["cpu", "cuda"])
@pytest.mark.parametrize("dtype", ["float32", "bfloat16"])
@pytest.mark.parametrize("allow_tf32", [False, True])
def test_reference_overlay_reaches_real_service_configuration(
    runner: Any, config: ComparisonConfig, tmp_path: Path, device: str, dtype: str, allow_tf32: bool
) -> None:
    from types import SimpleNamespace

    from image_correction.config import RuntimeSettings, resolve_runtime_settings
    from image_correction.knowledge_runtime import assemble_knowledge_runtime_settings

    raw_config = config.model_dump()
    raw_config["reference"] = {
        "enabled": True,
        "device": device,
        "dtype": dtype,
        "allow_tf32": allow_tf32,
    }
    cfg = ComparisonConfig.model_validate(raw_config)
    profile = ROOT / "configs/services/embedding-gemma2.example.yaml"
    base = yaml.safe_load(profile.read_bytes())["knowledge"]["embedding"]
    owned = SimpleNamespace(run=tmp_path / ".tmp/dummy-owner")
    owned.run.mkdir(parents=True)
    raw = runner.overlay(
        profile, tmp_path, owned, cfg, cfg.backends[1], False, device == "cpu", reference=True
    )
    resolved = resolve_runtime_settings(RuntimeSettings.model_validate(raw), tmp_path)
    managed = assemble_knowledge_runtime_settings(resolved).managed_embedding
    assert managed is not None
    assert managed.dtype == dtype
    assert managed.device_ids == (("cpu",) if device == "cpu" else ("CUDA0",))
    assert managed.max_ram_bytes == base["max_ram_bytes"]
    if device == "cpu":
        assert managed.max_vram_bytes_per_worker == 0
        assert resolved.settings.knowledge is not None
        assert resolved.settings.knowledge.embedding.gpu_sharing is None
    else:
        assert managed.max_vram_bytes_per_worker == base["max_vram_bytes_per_worker"]
        assert resolved.settings.knowledge is not None
        sharing = resolved.settings.knowledge.embedding.gpu_sharing
        assert sharing is not None and sharing.mode == "host_lease"
        assert sharing.lease_timeout_seconds == cfg.lease_seconds


@pytest.mark.parametrize("enabled", [False, True])
@pytest.mark.parametrize("device", ["cpu", "cuda"])
@pytest.mark.parametrize("dtype", ["float32", "bfloat16"])
@pytest.mark.parametrize("allow_tf32", [False, True])
def test_reference_variant_schedule_and_result_keys(
    runner: Any,
    config: ComparisonConfig,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    enabled: bool,
    device: str,
    dtype: str,
    allow_tf32: bool,
) -> None:
    cfg = ComparisonConfig.model_validate(
        config.model_dump()
        | {
            "reference": {
                "enabled": enabled,
                "device": device,
                "dtype": dtype,
                "allow_tf32": allow_tf32,
            }
        }
    )
    calls: list[Any] = []

    def measured(*args: Any, **kwargs: Any) -> dict[str, Any]:
        is_reference = kwargs["reference"]
        calls.append(("variant", args[5].family, args[8], is_reference))
        assert kwargs["frozen_inputs"] == {"frozen": b"input"}
        assert args[8] is (is_reference and device == "cpu")
        score = 0.50 if is_reference else 0.10 if args[6] == "titled" else 0.75
        value: dict[str, Any] = {form: [{"scores": {"record": score}}] for form in cfg.text_forms}
        value["precision"] = {
            "device": device if is_reference else "cuda",
            "dtype": dtype if is_reference else "bfloat16",
        }
        if is_reference:
            value["precision"]["tf32"] = {
                "requested_allow_tf32": allow_tf32,
                "cuda_matmul_allow_tf32": allow_tf32,
                "cudnn_allow_tf32": allow_tf32,
            }
        return value

    monkeypatch.setattr(runner, "run_variant", measured)
    monkeypatch.setattr(runner, "cooldown", lambda *args: calls.append(("cooldown", args[2])))
    bootstrap_pairs = []

    def bootstrap_double(*args: Any) -> dict[str, Any]:
        bootstrap_pairs.append((args[0], args[3]))
        assert args[0][0]["scores"]["record"] == 0.75
        assert args[3][0]["scores"]["record"] == 0.75
        return {"labelled_double": True}

    monkeypatch.setattr(runner, "bootstrap_ranking", bootstrap_double)
    results, paired = runner.measure_variants(
        tmp_path, ROOT, tmp_path, cfg, {}, {"frozen": b"input"}
    )
    assert len(results) == (5 if enabled else 4)
    assert "qwen-current-cuda-bfloat16" in results
    assert "gemma-baseline-cuda-bfloat16" in results
    assert "gemma-titled-cuda-bfloat16" in results
    assert len(bootstrap_pairs) == len(cfg.text_forms)
    for form, (qwen_rows, gemma_rows) in zip(cfg.text_forms, bootstrap_pairs, strict=True):
        assert qwen_rows is results["qwen-current-cuda-bfloat16"][form]
        assert gemma_rows is results["gemma-baseline-cuda-bfloat16"][form]
    assert [call[1] for call in calls if call[0] == "cooldown"] == (
        [1, 2, 3, 4] if enabled and device == "cuda" else [1, 2, 3]
    )
    if enabled:
        assert cfg.reference.result_key in results
        assert calls[-1] == ("variant", "embeddinggemma2", device == "cpu", True)
        for row in paired.values():
            suffix = "-tf32" if device == "cuda" and allow_tf32 else ""
            assert row[f"gemma-bfloat16-vs-{device}-{dtype}{suffix}-max-cosine-drift"] == 0.25
    else:
        assert all("reference" not in key for key in results)
        assert all(row["reference_drift"].startswith("not_run:") for row in paired.values())


@pytest.mark.parametrize("allow_tf32", [False, True])
def test_reference_result_key_requires_returned_tf32_policy_to_match_configuration(
    runner: Any,
    config: ComparisonConfig,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    allow_tf32: bool,
) -> None:
    cfg = ComparisonConfig.model_validate(
        config.model_dump()
        | {"reference": config.reference.model_dump() | {"allow_tf32": allow_tf32}}
    )

    def measured(*args: Any, **kwargs: Any) -> dict[str, Any]:
        precision: dict[str, Any] = {"device": "cuda", "dtype": "float32"}
        if kwargs["reference"]:
            precision["tf32"] = {
                "requested_allow_tf32": not allow_tf32,
                "cuda_matmul_allow_tf32": not allow_tf32,
                "cudnn_allow_tf32": not allow_tf32,
            }
        return {"precision": precision} | {
            form: [{"scores": {"record": 0.75}}] for form in cfg.text_forms
        }

    monkeypatch.setattr(runner, "run_variant", measured)
    monkeypatch.setattr(runner, "cooldown", lambda *args: None)
    monkeypatch.setattr(runner, "bootstrap_ranking", lambda *args: {})
    with pytest.raises(RuntimeError, match="served precision mismatch"):
        runner.measure_variants(tmp_path, ROOT, tmp_path, cfg, {}, {})


@pytest.mark.parametrize("allow_tf32", [False, True, None])
def test_tf32_policy_sets_both_backends_and_records_readback(
    runner: Any, allow_tf32: bool | None
) -> None:
    from types import SimpleNamespace

    torch = SimpleNamespace(
        backends=SimpleNamespace(
            cuda=SimpleNamespace(matmul=SimpleNamespace(allow_tf32=True)),
            cudnn=SimpleNamespace(allow_tf32=True),
        )
    )
    evidence = runner.tf32_policy(torch, allow_tf32)
    expected = True if allow_tf32 is None else allow_tf32
    assert evidence == {
        "requested_allow_tf32": allow_tf32,
        "cuda_matmul_allow_tf32": expected,
        "cudnn_allow_tf32": expected,
    }


@pytest.mark.parametrize("backend", ["cuda_matmul", "cudnn"])
def test_tf32_policy_refuses_ineffective_setter(runner: Any, backend: str) -> None:
    from types import SimpleNamespace

    class RefusingBackend:
        @property
        def allow_tf32(self) -> bool:
            return True

        @allow_tf32.setter
        def allow_tf32(self, value: bool) -> None:
            pass  # Labelled runtime double refuses this policy.

    torch = SimpleNamespace(
        backends=SimpleNamespace(
            cuda=SimpleNamespace(
                matmul=RefusingBackend()
                if backend == "cuda_matmul"
                else SimpleNamespace(allow_tf32=True)
            ),
            cudnn=RefusingBackend() if backend == "cudnn" else SimpleNamespace(allow_tf32=True),
        )
    )
    with pytest.raises(RuntimeError, match="reference TF32 policy was not applied"):
        runner.tf32_policy(torch, False)


@pytest.mark.parametrize(
    "field,value,error",
    [
        ("dtype", "bfloat16", "served precision mismatch"),
        ("device", "cpu", "served precision mismatch"),
        ("device_ids", ["CUDA1"], "served precision mismatch"),
        ("requested_allow_tf32", True, "reference TF32 policy was not applied"),
        ("cuda_matmul_allow_tf32", True, "reference TF32 policy was not applied"),
        ("cudnn_allow_tf32", True, "reference TF32 policy was not applied"),
        ("cudnn_allow_tf32", 0, "reference TF32 policy was not applied"),
        ("cudnn_allow_tf32", None, "reference TF32 policy was not applied"),
    ],
)
def test_parent_reference_precision_evidence_refuses_mismatch(
    runner: Any, tmp_path: Path, field: str, value: Any, error: str
) -> None:
    selected = {"device": "cuda", "device_ids": ["CUDA0"], "dtype": "float32"}
    actual: dict[str, Any] = {
        **selected,
        "tf32": {
            "requested_allow_tf32": False,
            "cuda_matmul_allow_tf32": False,
            "cudnn_allow_tf32": False,
        },
    }
    if field in selected:
        actual[field] = value
    else:
        actual["tf32"][field] = value
    runner.write_json(tmp_path / "child-environment.json", {"precision": actual})
    with pytest.raises(RuntimeError, match=error):
        runner.reference_precision_evidence(tmp_path, selected, False)


@pytest.mark.parametrize("dtype", ["float32", "bfloat16"])
def test_reference_gpu_admission_uses_selected_weight_precision(
    runner: Any, config: ComparisonConfig, tmp_path: Path, dtype: str
) -> None:
    from types import SimpleNamespace

    from image_correction.config import RuntimeSettings, resolve_runtime_settings
    from image_correction.embedding_gemma2_backend import (
        EMBEDDINGGEMMA2_TEXT_IMAGE_WEIGHT_BYTES,
        EmbeddingGemma2BackendError,
        _admit_resources,
    )
    from image_correction.knowledge_runtime import assemble_knowledge_runtime_settings
    from image_correction.managed_embeddings import ManagedEmbeddingSettings
    from image_correction.qwen_embedding_backend import _DeviceSelection
    from image_correction.resource_envelope import DeviceMemory, HostMemory, ResourceInventory

    cfg = ComparisonConfig.model_validate(
        config.model_dump()
        | {
            "reference": {
                "enabled": True,
                "device": "cuda",
                "dtype": dtype,
                "allow_tf32": False,
            }
        }
    )
    owned = SimpleNamespace(run=tmp_path / ".tmp/dummy-owner")
    owned.run.mkdir(parents=True)
    raw = runner.overlay(
        ROOT / "configs/services/embedding-gemma2.example.yaml",
        tmp_path,
        owned,
        cfg,
        cfg.backends[1],
        False,
        False,
        reference=True,
    )
    resolved = resolve_runtime_settings(RuntimeSettings.model_validate(raw), tmp_path)
    settings = assemble_knowledge_runtime_settings(resolved).managed_embedding
    assert settings is not None
    # Labelled inventory only: no discovery, CUDA use or model load.
    inventory = ResourceInventory(
        HostMemory(32_000_000_000, 16_000_000_000), (DeviceMemory(0, 8_000_000_000, 8_000_000_000),)
    )
    selection = _DeviceSelection(torch_device="cuda:0", inventory_id=0)
    required = EMBEDDINGGEMMA2_TEXT_IMAGE_WEIGHT_BYTES * (2 if dtype == "float32" else 1)
    for budget in (required - 1, required):
        selected = ManagedEmbeddingSettings.model_validate(
            settings.model_dump() | {"max_vram_bytes_per_worker": budget}
        )
        if budget < required:
            with pytest.raises(EmbeddingGemma2BackendError) as caught:
                _admit_resources(selected, selection, inventory, images_enabled=True)
            assert caught.value.code == "managed_embedding_vram_unavailable"
        else:
            _admit_resources(selected, selection, inventory, images_enabled=True)


@pytest.mark.parametrize(
    "family,dtype",
    [
        ("qwen3_embedding", "float16"),
        ("qwen3_embedding", "float32"),
        ("qwen3_embedding", "bfloat16"),
        ("embeddinggemma2", "float32"),
        ("embeddinggemma2", "bfloat16"),
    ],
)
def test_regular_variants_preserve_user_selected_model_precision(
    runner: Any, config: ComparisonConfig, tmp_path: Path, family: str, dtype: str
) -> None:
    from types import SimpleNamespace

    from image_correction.config import RuntimeSettings, resolve_runtime_settings
    from image_correction.knowledge_runtime import assemble_knowledge_runtime_settings

    backend = next(backend for backend in config.backends if backend.family == family)
    name = "embedding-gemma2" if family == "embeddinggemma2" else "embedding-b3-single-gpu"
    raw = yaml.safe_load((ROOT / f"configs/services/{name}.example.yaml").read_bytes())
    raw["knowledge"]["embedding"]["dtype"] = dtype
    owned = SimpleNamespace(run=tmp_path / ".tmp/dummy-owner")
    owned.run.mkdir(parents=True)
    raw = runner.overlay(
        yaml.safe_dump(raw).encode(), tmp_path, owned, config, backend, False, False
    )
    resolved = resolve_runtime_settings(RuntimeSettings.model_validate(raw), tmp_path)
    managed = assemble_knowledge_runtime_settings(resolved).managed_embedding
    assert managed is not None and managed.dtype == dtype


def test_unsafe_precision_name_refused_before_resource_or_process_work(
    runner: Any, config: ComparisonConfig, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    backend = config.backends[0]
    profile = ROOT / "configs/services/embedding-b3-single-gpu.example.yaml"
    raw = yaml.safe_load(profile.read_bytes())
    raw["knowledge"]["embedding"]["dtype"] = "../untrusted-marker"
    monkeypatch.setattr(runner, "require_removal_support", lambda *args: None)

    def forbidden(*args: Any, **kwargs: Any) -> Any:
        pytest.fail("Invalid precision must refuse before resource admission or child start")

    monkeypatch.setattr(runner, "gpu_sample", forbidden)
    monkeypatch.setattr(runner.subprocess, "Popen", forbidden)
    run_dir = tmp_path / "runs"
    run_dir.mkdir()
    with pytest.raises(RuntimeError, match="profile precision invalid"):
        runner.run_variant(
            tmp_path,
            ROOT,
            run_dir,
            config,
            {backend.family + "_profile": profile},
            backend,
            "baseline",
            False,
            False,
            frozen_inputs={profile.relative_to(ROOT).as_posix(): yaml.safe_dump(raw).encode()},
        )
    failure = json.loads(
        (run_dir / "qwen3_embedding-baseline-current-gpu/failure.json").read_bytes()
    )
    assert failure["reason"] == "profile precision invalid"
    assert "untrusted-marker" not in json.dumps(failure)
