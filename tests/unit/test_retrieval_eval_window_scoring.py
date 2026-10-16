"""Guards of the bulk window scorer (R3-CONCEPT-RETRIEVAL); parity runs in the CLI tests."""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace
from typing import Any

import numpy as np
import pytest

from scripts.retrieval_eval.window_scoring import (
    COSINE_PARITY_TOLERANCE,
    ProductionCheck,
    WindowScorer,
    WindowScoringError,
    clamped_cosines,
    unit_rows,
)


def production(concept: str, cosine: float, lexical: float = 0.0) -> Any:
    return SimpleNamespace(
        record=SimpleNamespace(record_id=concept), raw_cosine=cosine, lexical_score=lexical
    )


def test_scorer_refuses_a_snapshot_file_that_differs_from_the_active_snapshot(
    project_tmp: Path,
) -> None:
    path = project_tmp / "snapshot.sqlite3"
    path.write_bytes(b"changed")
    snapshot = SimpleNamespace(
        records=(SimpleNamespace(record_id="a", vector=(1.0, 0.0)),),
        descriptor=SimpleNamespace(database_path=path),
        database_bytes=b"original",
    )
    with pytest.raises(WindowScoringError, match="does not match"):
        WindowScorer(snapshot, SimpleNamespace())


def test_cosines_are_clamped_like_the_production_cosine() -> None:
    # One multiplication of exact values, so the raw product is the same on every BLAS kernel
    # (a unit row's norm and dot depend on the summation order of the CPU kernel).
    over = np.array([[1.0 + 2.0**-52]])
    one = np.array([[1.0]])
    assert float((over @ one.T)[0, 0]) > 1.0 and float((-over @ one.T)[0, 0]) < -1.0
    assert float(clamped_cosines(over, one)[0, 0]) == 1.0
    assert float(clamped_cosines(-over, one)[0, 0]) == -1.0


def test_an_in_range_cosine_passes_the_clamp_unchanged() -> None:
    # Each product has one nonzero term, so it is exact and the same on every kernel.
    windows = unit_rows([(3.0, 4.0)])
    records = unit_rows([(1.0, 0.0), (0.0, 1.0), (-1.0, 0.0)])
    raw = windows @ records.T
    assert (np.abs(raw) < 1.0).all()
    assert (clamped_cosines(windows, records) == raw).all()


def test_check_samples_every_nth_sorted_text_from_the_first() -> None:
    assert ProductionCheck(2).sample(["d", "b", "a", "c", "a"]) == {"a", "c"}
    assert ProductionCheck(1).sample(["b", "a"]) == {"a", "b"}
    for every in (0, -1, True):
        with pytest.raises(ValueError):
            ProductionCheck(every)


def test_check_compares_every_record_and_its_lexical_score() -> None:
    check = ProductionCheck(1)
    ids = ("a", "b")
    exact = [production("a", 0.5, 1.0), production("b", -0.25)]
    check.compare(ids, [0.5, -0.25 + COSINE_PARITY_TOLERANCE / 2], {"a": 1.0}, exact)
    assert check.summary()["texts"] == 1
    assert 0.0 < check.summary()["max_raw_cosine_difference"] <= COSINE_PARITY_TOLERANCE
    with pytest.raises(WindowScoringError, match="raw cosine of b"):
        check.compare(ids, [0.5, -0.25 + 2 * COSINE_PARITY_TOLERANCE], {"a": 1.0}, exact)
    # A record production did not match lexically must be absent (0.0) on the fast side too.
    with pytest.raises(WindowScoringError, match="lexical score of b"):
        check.compare(ids, [0.5, -0.25], {"a": 1.0, "b": 0.5}, exact)
    with pytest.raises(WindowScoringError, match="another record set"):
        check.compare(ids, [0.5, -0.25], {"a": 1.0}, [exact[0], production("c", -0.25)])
    assert check.summary()["texts"] == 1
