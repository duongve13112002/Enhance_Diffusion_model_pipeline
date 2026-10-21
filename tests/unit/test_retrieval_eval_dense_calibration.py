"""Dense-threshold calibration of the keyword query path (R3-COSINE-CALIB; R-261, R-225).

Labelled test double: the embedder is a table of fixed unit vectors (no model, no GPU). The
query-set loader, snapshot loader, identity check, scorer, selection rule, bootstrap and
writers are the real ones. Vectors have four dimensions: the three snapshot concepts sit on
axes 0-2 and a query at cosine ``c`` to a concept is ``(c, ..., sqrt(1 - c^2))``.
"""

from __future__ import annotations

import asyncio
import csv
import hashlib
import json
import math
from collections.abc import Sequence
from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest
from hypothesis import given
from hypothesis import strategies as st

from image_correction.concept_decision import ScoreIdentity
from scripts.retrieval_eval import dense_calibration as calibration
from scripts.retrieval_eval.dense_calibration import (
    CalibQuery,
    CalibrationError,
    Policy,
    Scored,
    b2_reasons,
    build_report,
    check_identity,
    load_queryset,
    load_snapshot,
    propose,
    run,
    write_outputs,
)
from scripts.retrieval_eval.metrics import rate_with_bounds

SNAPSHOT_ID = "snapshot-test"
FROZEN_QUERYSET = Path(__file__).resolve().parents[2] / "evaluation-data" / "r3-cosine-calib"
FROZEN_SHA256 = "faba269d430e4dea27800500f6a35cee4183447262a427596819185dc4a3b331"
POLICY = Policy(
    confidence=0.95,
    margin=0.05,
    decimals=2,
    bootstrap_resamples=50,
    bootstrap_seed=7,
    max_bootstrap_sd=0.5,
)
IDENTITY = ScoreIdentity(
    family="qwen3_embedding",
    model="m",
    revision="r",
    dimensions=4,
    input_kind="query",
    instruction_sha256="a" * 64,
    text_form="prompt_nfc_v1",
    dtype="float16",
    allow_tf32=False,
    max_length_tokens=8192,
    device_kind="cuda",
)
SNAPSHOT_IDENTITY = {
    "family": "qwen3_embedding",
    "model": "m",
    "revision": "r",
    "dimensions": 4,
    "dtype": "float16",
    "allow_tf32": False,
    "max_length_tokens": 8192,
    "query_prompt_sha256": "a" * 64,
}
AXES = {"concept-a": 0, "concept-b": 1, "concept-c": 2}


def at_cosine(concept: str, cosine: float) -> tuple[float, ...]:
    vector = [0.0, 0.0, 0.0, math.sqrt(1.0 - cosine**2)]
    vector[AXES[concept]] = cosine
    return tuple(vector)


def write_snapshot(path: Path, *, snapshot_id: str = SNAPSHOT_ID, count: int | None = None) -> None:
    records = []
    for concept, axis in AXES.items():
        vector = [0.0] * 4
        vector[axis] = 1.0
        document = {"evidence": [{"subject": {"concept_id": concept}}]}
        records.append(
            {
                "record_id": f"asset-{concept}:illustration",
                "evidence_document": json.dumps(document),
                "vector": vector,
            }
        )
    path.write_text(
        json.dumps(
            {
                "contract_version": calibration.SNAPSHOT_CONTRACT,
                "descriptor": {
                    "snapshot_id": snapshot_id,
                    "dimensions": 4,
                    "record_count": len(records) if count is None else count,
                },
                "embedding_identity": SNAPSHOT_IDENTITY,
                "records": records,
            }
        ),
        encoding="utf-8",
    )


def write_queryset(path: Path, rows: Sequence[tuple[str, str, str]]) -> str:
    """Rows are (text, class, expected ids joined by '|'); returns the file's sha256."""

    with path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.writer(handle, lineterminator="\n")
        writer.writerow(calibration.QUERY_COLUMNS)
        for number, (text, klass, expected) in enumerate(rows):
            writer.writerow(
                [f"q{number:03d}", text, text.casefold(), "en", klass, expected, "", "test"]
            )
    return hashlib.sha256(path.read_bytes()).hexdigest()


class TableEmbedder:
    def __init__(self, table: dict[str, tuple[float, ...]]) -> None:
        self.table = table
        self.calls: list[list[str]] = []

    async def __call__(self, texts: Sequence[str]) -> dict[str, tuple[float, ...]]:
        self.calls.append(list(texts))
        return {text: self.table[text] for text in texts}


def calibrate(
    tmp_path: Path,
    rows: Sequence[tuple[str, str, str, tuple[float, ...]]],
    *,
    identity: ScoreIdentity = IDENTITY,
    policy: Policy = POLICY,
) -> tuple[TableEmbedder, list[Scored], dict[str, Any]]:
    snapshot = tmp_path / "snapshot.json"
    write_snapshot(snapshot)
    queryset = tmp_path / "queries.csv"
    digest = write_queryset(
        queryset, [(text, klass, expected) for text, klass, expected, _ in rows]
    )
    embedder = TableEmbedder({text.casefold(): vector for text, _, _, vector in rows})
    scored, report = asyncio.run(
        run(
            queryset_path=queryset,
            queryset_sha256=digest,
            snapshot_path=snapshot,
            expected_snapshot_id=SNAPSHOT_ID,
            query_identity=identity,
            embedder=embedder,
            policy=policy,
        )
    )
    return embedder, scored, report


def separable_rows(negative_cosine: float = 0.5) -> list[tuple[str, str, str, tuple[float, ...]]]:
    return [
        ("alpha", "pos_exact", "concept-a", at_cosine("concept-a", 0.9)),
        ("beta", "pos_exact", "concept-b", at_cosine("concept-b", 0.8)),
        ("gamma", "pos_fold", "concept-c", at_cosine("concept-c", 0.85)),
        ("n one", "neg_easy", "", at_cosine("concept-a", 0.3)),
        ("n two", "neg_hard_hypernym", "", at_cosine("concept-b", negative_cosine)),
        ("n three", "neg_hard_sibling", "", at_cosine("concept-c", 0.2)),
    ]


def test_selection_rule_adds_the_margin_to_the_highest_negative(tmp_path: Path) -> None:
    embedder, scored, report = calibrate(tmp_path, separable_rows())

    assert embedder.calls == [["alpha", "beta", "gamma", "n one", "n two", "n three"]]
    assert report["verdict"] == "threshold proposed"
    assert report["proposed_min_dense_cosine"] == 0.55
    assert report["max_negative_s1"] == pytest.approx(0.5)
    classes = report["classes"]
    assert classes["pos_exact"]["recall"] == rate_with_bounds(2, 2, 0.95)
    assert classes["pos_exact"]["margin"] == pytest.approx(0.8 - 0.5)
    assert classes["neg_hard_hypernym"]["false_match"] == rate_with_bounds(0, 1, 0.95)
    assert all(row.correct for row in scored if not row.query.negative)


def test_the_proposed_value_rounds_up_to_the_configured_decimals() -> None:
    assert propose(0.512, POLICY) == 0.57
    assert propose(0.512, replace(POLICY, decimals=3)) == 0.562
    assert propose(0.5, replace(POLICY, margin=0.1)) == 0.6


def test_a_negative_at_the_lowest_exact_positive_is_b2_and_proposes_nothing(
    tmp_path: Path,
) -> None:
    _, _, report = calibrate(tmp_path, separable_rows(negative_cosine=0.8))

    assert report["verdict"] == "threshold alone cannot fix it (B2)"
    assert report["proposed_min_dense_cosine"] is None
    assert report["stats_threshold_is_diagnostic_only"] is True
    assert report["b2_reasons"][0]["code"] == "negative_at_or_above_exact_positive"


def test_a_wrong_top1_concept_on_a_core_class_is_b2(tmp_path: Path) -> None:
    rows = separable_rows()
    rows[1] = ("beta", "pos_exact", "concept-b", at_cosine("concept-c", 0.8))
    _, _, report = calibrate(tmp_path, rows)

    assert report["verdict"] == "threshold alone cannot fix it (B2)"
    reasons = report["b2_reasons"]
    assert {"code": "sibling_top1_error", "query_ids": ["q001"]} in reasons
    # The diagnostic statistics still count a high-scoring wrong concept as a miss, not a hit.
    exact = report["classes"]["pos_exact"]
    assert exact["recall"]["count"] == 1
    assert exact["wrong_top1_above_threshold"] == 1


def test_a_truncated_label_accepts_either_sibling(tmp_path: Path) -> None:
    rows = [
        *separable_rows(),
        ("delta", "amb_sibling", "concept-a|concept-b", at_cosine("concept-b", 0.7)),
    ]
    _, scored, report = calibrate(tmp_path, rows)

    assert scored[-1].correct and scored[-1].top1 == "concept-b"
    assert report["proposed_min_dense_cosine"] == 0.55


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("family", "embeddinggemma2"),
        ("model", "other"),
        ("revision", "other"),
        ("dimensions", 8),
        ("dtype", "float32"),
        ("allow_tf32", True),
        ("max_length_tokens", 512),
        ("instruction_sha256", "b" * 64),
    ],
)
def test_an_identity_mismatch_refuses_before_the_embedder_runs(
    tmp_path: Path, field: str, value: object
) -> None:
    embedder = TableEmbedder({})
    snapshot = tmp_path / "snapshot.json"
    write_snapshot(snapshot)
    queryset = tmp_path / "queries.csv"
    digest = write_queryset(
        queryset, [("alpha", "pos_exact", "concept-a"), ("n one", "neg_easy", "")]
    )

    with pytest.raises(CalibrationError, match=field):
        asyncio.run(
            run(
                queryset_path=queryset,
                queryset_sha256=digest,
                snapshot_path=snapshot,
                expected_snapshot_id=SNAPSHOT_ID,
                query_identity=replace(IDENTITY, **{field: value}),
                embedder=embedder,
                policy=POLICY,
            )
        )
    assert embedder.calls == []


def test_every_identity_field_is_compared() -> None:
    assert set(calibration.IDENTITY_KEYS) == {
        "family",
        "model",
        "revision",
        "dimensions",
        "dtype",
        "allow_tf32",
        "max_length_tokens",
        "instruction_sha256",
    }
    check_identity(IDENTITY, SNAPSHOT_IDENTITY)


def test_the_snapshot_must_be_the_expected_window_snapshot(tmp_path: Path) -> None:
    path = tmp_path / "snapshot.json"
    write_snapshot(path, snapshot_id="snapshot-other")
    with pytest.raises(CalibrationError, match="snapshot id"):
        load_snapshot(path, SNAPSHOT_ID)
    write_snapshot(path, count=4)
    with pytest.raises(CalibrationError, match="record count"):
        load_snapshot(path, SNAPSHOT_ID)
    write_snapshot(path)
    assert [r.concept_id for r in load_snapshot(path, SNAPSHOT_ID).records] == list(AXES)


def test_the_query_set_is_bound_to_its_sha256_and_the_production_normaliser(
    tmp_path: Path,
) -> None:
    path = tmp_path / "queries.csv"
    digest = write_queryset(path, [("alpha", "pos_exact", "concept-a"), ("n one", "neg_easy", "")])
    assert [q.text for q in load_queryset(path, digest)] == ["alpha", "n one"]
    with pytest.raises(CalibrationError, match="sha256"):
        load_queryset(path, "0" * 64)
    text = path.read_text(encoding="utf-8").replace("q000,alpha,alpha,", "q000,alpha,ALPHA,")
    path.write_text(text, encoding="utf-8")
    digest = hashlib.sha256(path.read_bytes()).hexdigest()
    with pytest.raises(CalibrationError, match="production form"):
        load_queryset(path, digest)


@pytest.mark.parametrize(
    "rows",
    [
        [("alpha", "pos_exact", ""), ("n one", "neg_easy", "")],
        [("alpha", "pos_exact", "concept-a"), ("n one", "neg_easy", "concept-a")],
        [("alpha", "pos_exact", "concept-a"), ("n one", "mystery_easy", "x")],
        [("alpha", "pos_exact", "concept-a"), ("alpha", "pos_fold", "concept-a")],
        [("alpha", "pos_exact", "concept-a")],
    ],
)
def test_a_malformed_query_set_is_refused(tmp_path: Path, rows: list[tuple[str, str, str]]) -> None:
    path = tmp_path / "queries.csv"
    with pytest.raises(CalibrationError):
        load_queryset(path, write_queryset(path, rows))


def test_the_frozen_query_set_matches_its_recorded_hash_and_counts() -> None:
    queries = load_queryset(FROZEN_QUERYSET / "queryset-v1.csv", FROZEN_SHA256)

    assert len(queries) == 172
    assert sum(q.negative for q in queries) == 86
    assert {q.klass for q in queries if q.query_id in {"cc067", "cc068"}} == {"neg_truncated"}


def test_the_bootstrap_is_reproducible_and_flags_a_wide_threshold(tmp_path: Path) -> None:
    _, scored, report = calibrate(tmp_path, separable_rows())
    again = build_report(scored, POLICY)
    assert again["bootstrap"] == report["bootstrap"]
    assert (
        again["bootstrap"] != build_report(scored, replace(POLICY, bootstrap_seed=8))["bootstrap"]
    )
    strict = build_report(scored, replace(POLICY, max_bootstrap_sd=1e-9))
    assert strict["bootstrap"]["sd_within_limit"] is False


def test_outputs_are_written_once_and_never_overwritten(tmp_path: Path) -> None:
    _, scored, report = calibrate(tmp_path, separable_rows())
    target = tmp_path / "out"

    write_outputs(target, scored, report, {"snapshot_id": SNAPSHOT_ID})

    assert sorted(p.name for p in target.iterdir()) == [
        "manifest.json",
        "report.json",
        "report.md",
        "scores.jsonl",
    ]
    assert "threshold proposed" in (target / "report.md").read_text(encoding="utf-8")
    with pytest.raises(FileExistsError):
        write_outputs(target, scored, report, {})


def test_the_cli_requires_every_selection_value() -> None:
    parser = calibration._parser()
    with pytest.raises(SystemExit):
        parser.parse_args(["--margin", "0.05"])


def _scored(klass: str, s1: float, top1: str, expected: tuple[str, ...]) -> Scored:
    return Scored(CalibQuery(f"{klass}-{s1}", f"{klass}{s1}", klass, expected), s1, top1, s1)


@given(
    negatives=st.lists(st.floats(0.0, 0.99), min_size=1, max_size=12),
    positives=st.lists(st.floats(0.0, 1.0), min_size=1, max_size=12),
)
def test_a_proposed_threshold_keeps_the_margin_and_admits_no_negative(
    negatives: list[float], positives: list[float]
) -> None:
    scored = [_scored("neg_easy", s1, "concept-a", ()) for s1 in negatives] + [
        _scored("pos_exact", s1, "concept-a", ("concept-a",)) for s1 in positives
    ]
    report = build_report(scored, POLICY)
    top = max(negatives)

    assert (report["proposed_min_dense_cosine"] is None) == (top >= min(positives))
    if report["proposed_min_dense_cosine"] is not None:
        proposed = report["proposed_min_dense_cosine"]
        # The proposal rounds the sum at 1e-6 of a decimal step before it rounds up.
        assert proposed - top >= POLICY.margin - 1e-8
        assert all(s1 < proposed for s1 in negatives)
        assert report["classes"]["neg_easy"]["false_match"]["count"] == 0


def test_b2_reasons_are_empty_for_a_separable_set() -> None:
    scored = [
        _scored("neg_easy", 0.4, "concept-a", ()),
        _scored("pos_exact", 0.9, "concept-a", ("concept-a",)),
        _scored("pos_typo", 0.2, "concept-b", ("concept-a",)),
    ]

    assert b2_reasons(scored, 0.4) == []
