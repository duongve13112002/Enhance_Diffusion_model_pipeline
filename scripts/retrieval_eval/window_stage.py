"""Window-stage rankings of the concept-retrieval evaluation (R3-CONCEPT-RETRIEVAL batch 2).

The implementation moved to ``image_correction.concept_window_stage`` (R3-CONCEPT-WIRING C1)
so the product shares it; this module only re-exports it under the names the evaluation
commands and their tests use.
"""

from __future__ import annotations

from image_correction.concept_window_stage import (
    DENSE,
    FUSED,
    LEXICAL,
    LEXICAL_INPUTS,
    NEGATION_POLICIES,
    NEGATION_SCOPES,
    STAGES,
    UNACCENTED_CUE_POLICIES,
    LexicalInput,
    WindowBest,
    WindowSettings,
    accept,
    check_channel_weights,
    flagged_lexical_texts,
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
    "NEGATION_POLICIES",
    "NEGATION_SCOPES",
    "STAGES",
    "UNACCENTED_CUE_POLICIES",
    "LexicalInput",
    "WindowBest",
    "WindowSettings",
    "accept",
    "check_channel_weights",
    "flagged_lexical_texts",
    "fused_group_top",
    "lexical_texts",
    "plan_windows",
    "stage_rankings",
    "whole_prompt_ranking",
    "window_texts",
]
