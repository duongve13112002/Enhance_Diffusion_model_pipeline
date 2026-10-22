"""Bulk window scoring for concept retrieval, checked against production (moved by C1).

The production ``score_records_async`` costs about 0.2 s per call on the 515-record base
(pure-Python cosine per record, plus a snapshot hash and a fresh SQLite connection per
call), which is about 6 hours per window run. This scorer computes the same two values per
record and window text:

- ``raw_cosine``: the clamped cosine of the cached vectors, as one NumPy matrix product;
- the lexical score: ``1 / rank`` of the production FTS5 query (``lexical_match_expression``,
  the same bm25 column weights, order and ``candidate_limit``) on one read-only connection
  to the snapshot file through the profile's ``SqliteDriver``; the file bytes are checked
  once against the active snapshot.

``ProductionCheck`` compares sampled texts with ``score_records_async`` and refuses any
difference, so the shortcut cannot drift from the production scorer unnoticed.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from types import TracebackType
from typing import Any

import numpy as np

from image_correction.concept_window_stage import WindowBest
from image_correction.knowledge_text_projection import LEXICAL_FORM_COLUMNS
from image_correction.reference_retrieval import lexical_match_expression
from image_correction.sqlite_driver import SqliteDriver
from image_correction.wait_limits import bounded_wait

# Safety-bound: the largest raw-cosine difference allowed against the production scorer.
# Summation order alone stays near 1e-16; a looser bound could hide a real divergence.
COSINE_PARITY_TOLERANCE = 1e-9
# Protocol-bound label of this scoring method in the report settings.
WINDOW_SCORING = "numpy_cosine_production_fts_v1"


class WindowScoringError(RuntimeError):
    """The bulk scorer refused its snapshot or disagreed with the production scorer."""


def unit_rows(vectors: Sequence[Sequence[float]]) -> np.ndarray:
    rows = np.asarray(vectors, dtype=np.float64)
    units: np.ndarray = rows / np.linalg.norm(rows, axis=1, keepdims=True)
    return units


def clamped_cosines(windows: np.ndarray, records: np.ndarray) -> np.ndarray:
    """Cosine per unit window row and unit record row, clamped to [-1, 1] as production
    clamps it (rounding can put a self-cosine at 1 + 2**-52)."""

    clipped: np.ndarray = np.clip(windows @ records.T, -1.0, 1.0)
    return clipped


class WindowScorer:
    """Raw cosines and lexical scores of window texts on one active snapshot."""

    def __init__(self, snapshot: Any, settings: Any) -> None:
        self.record_ids: tuple[str, ...] = tuple(record.record_id for record in snapshot.records)
        self._matrix = unit_rows([record.vector for record in snapshot.records])
        path = snapshot.descriptor.database_path
        if path.read_bytes() != snapshot.database_bytes:
            raise WindowScoringError("the snapshot file does not match the active snapshot")
        self._form = settings.lexical_form
        weights = ", ".join(
            repr(float(settings.lexical_column_weights[column]))
            for column in LEXICAL_FORM_COLUMNS[self._form]
        )
        # The production statement (``_lexical_scores_cancellable``), unchanged.
        self._statement = (
            "SELECT record_id FROM search_index WHERE search_index MATCH ? "
            f"ORDER BY bm25(search_index, 0.0, {weights}), record_id LIMIT ?"
        )
        self._limit = settings.candidate_limit
        # The profile's SQLite driver policy, as the production retriever uses it.
        self._connection = SqliteDriver(settings.sqlite_policy).connect(
            f"{path.resolve().as_uri()}?mode=ro&immutable=1",
            uri=True,
            timeout=bounded_wait(settings.sqlite_timeout_seconds),
        )
        self._lexical: dict[str, dict[str, float]] = {}

    def __enter__(self) -> WindowScorer:
        return self

    def __exit__(
        self,
        kind: type[BaseException] | None,
        error: BaseException | None,
        trace: TracebackType | None,
    ) -> None:
        self._connection.close()

    def cosines(self, vectors: Sequence[Sequence[float]]) -> np.ndarray:
        """Raw cosine per window (rows) and record (columns)."""

        return clamped_cosines(unit_rows(vectors), self._matrix)

    def lexical(self, text: str) -> Mapping[str, float]:
        """``1 / rank`` per matched record; a record the query does not match is absent."""

        cached = self._lexical.get(text)
        if cached is not None:
            return cached
        expression = lexical_match_expression(text, self._form)
        scores: dict[str, float] = {}
        if expression is not None:
            rows = self._connection.execute(self._statement, (expression, self._limit))
            scores = {str(row[0]): 1.0 / rank for rank, row in enumerate(rows, start=1)}
        self._lexical[text] = scores
        return scores

    def forget_lexical(self) -> None:
        """Drop the per-text lexical cache; a long-lived scorer calls it after each prompt so
        the cache holds one prompt's texts, never every text it has seen."""

        self._lexical.clear()

    def window_best(self, cosines: np.ndarray, lexical_inputs: Sequence[str]) -> WindowBest:
        """The best scores over the windows whose ``cosines`` rows the caller computed (the
        best cosine per record) and the lexical scores of ``lexical_inputs``."""

        lexical = [self.lexical(text) for text in lexical_inputs]
        best_cosine = dict(zip(self.record_ids, cosines.max(axis=0).tolist(), strict=True))
        return WindowBest.of(best_cosine, lexical)

    def whole_cosines(self, vector: Sequence[float]) -> dict[str, float]:
        """The raw cosine of one (whole-prompt) vector per record."""

        return dict(zip(self.record_ids, self.cosines([vector])[0].tolist(), strict=True))


class ProductionCheck:
    """Compares sampled window texts with the production ``ScoredQueryResult``."""

    def __init__(self, every: int) -> None:
        if isinstance(every, bool) or every < 1:
            raise ValueError("every must be a positive integer")
        self.every = every
        self.texts = 0
        self.max_cosine_difference = 0.0

    def sample(self, texts: Sequence[str]) -> set[str]:
        """Every ``every``-th text in sorted order, starting with the first."""

        return set(sorted(set(texts))[:: self.every])

    def compare(
        self,
        record_ids: Sequence[str],
        cosines: Sequence[float],
        lexical: Mapping[str, float],
        production_records: Sequence[Any],
    ) -> None:
        fast = dict(zip(record_ids, cosines, strict=True))
        if {item.record.record_id for item in production_records} != set(fast):
            raise WindowScoringError("the production scorer ranked another record set")
        for item in production_records:
            concept = item.record.record_id
            difference = abs(item.raw_cosine - fast[concept])
            self.max_cosine_difference = max(self.max_cosine_difference, difference)
            if difference > COSINE_PARITY_TOLERANCE:
                raise WindowScoringError(f"raw cosine of {concept} differs from production")
            if item.lexical_score != lexical.get(concept, 0.0):
                raise WindowScoringError(f"lexical score of {concept} differs from production")
        self.texts += 1

    def summary(self) -> dict[str, Any]:
        return {
            "every": self.every,
            "texts": self.texts,
            "max_raw_cosine_difference": self.max_cosine_difference,
            "tolerance": COSINE_PARITY_TOLERANCE,
        }


__all__ = [
    "COSINE_PARITY_TOLERANCE",
    "WINDOW_SCORING",
    "ProductionCheck",
    "WindowScorer",
    "WindowScoringError",
    "clamped_cosines",
    "unit_rows",
]
