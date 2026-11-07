"""Window-stage rankings of the concept-retrieval evaluation (R3-CONCEPT-RETRIEVAL batch 2).

The implementation moved to ``image_correction.concept_window_stage`` (R3-CONCEPT-WIRING C1)
so the product shares it; this module only re-exports it under the names the evaluation
commands and their tests use. The negation-scope policies left with ``concept-retrieval-v2``.
"""

from __future__ import annotations

from image_correction.concept_window_stage import (
    DENSE,
    FUSED,
    LEXICAL,
    LEXICAL_INPUTS,
    STAGES,
    LexicalInput,
    WindowBest,
    WindowSettings,
    accept,
    check_channel_weights,
    fused_group_top,
    lexical_texts,
    plan_windows,
    stage_rankings,
    whole_prompt_ranking,
    window_texts,
)

__all__ = [
    "DENSE",
    "FUSED",
    "LEXICAL",
    "LEXICAL_INPUTS",
    "STAGES",
    "LexicalInput",
    "WindowBest",
    "WindowSettings",
    "accept",
    "check_channel_weights",
    "fused_group_top",
    "lexical_texts",
    "plan_windows",
    "stage_rankings",
    "whole_prompt_ranking",
    "window_texts",
]
