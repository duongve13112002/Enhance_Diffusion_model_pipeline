"""Bulk window scoring of the concept-retrieval evaluation, checked against production.

The implementation moved to ``image_correction.concept_window_scoring`` (R3-CONCEPT-WIRING
C1) so the product shares it; this module only re-exports it under the names the evaluation
commands and their tests use.
"""

from __future__ import annotations

from image_correction.concept_window_scoring import (
    COSINE_PARITY_TOLERANCE,
    WINDOW_SCORING,
    ProductionCheck,
    WindowScorer,
    WindowScoringError,
    clamped_cosines,
    unit_rows,
)

__all__ = [
    "COSINE_PARITY_TOLERANCE",
    "WINDOW_SCORING",
    "ProductionCheck",
    "WindowScorer",
    "WindowScoringError",
    "clamped_cosines",
    "unit_rows",
]
