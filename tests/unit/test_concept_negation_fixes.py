"""R3-CONCEPT-SRC-FIX: pin for Gemini review finding F6 (window limit before window building).

F6 was not reproduced as a defect (linear memory and time); this test pins the invariant that
a plan over the window limit is refused before any window is built (decisions 130, 385).
F1-F3 and the shared cue table are out of scope (decision 406: the VLM judges negation).
"""

from __future__ import annotations

import pytest

import image_correction.concept_mentions as mentions
from image_correction.concept_mentions import normalize_query, word_windows


def test_refused_plan_never_builds_windows(monkeypatch: pytest.MonkeyPatch) -> None:
    def forbidden(*args: object, **kwargs: object) -> None:
        raise AssertionError("windows were built before the limit check")

    monkeypatch.setattr(mentions, "_cut", forbidden)
    text = " ".join(f"qa{chr(97 + i % 26)}x" for i in range(300))
    plan = word_windows(
        normalize_query(text),
        max_words=4,
        max_unspaced_characters=4,
        max_windows=400,
        include_whole_prompt=True,
        uncovered_script_negation="exclude",
        negation_scope="phrase_v1",
        unaccented_cue_spans="keep_flagged",
    )
    assert plan.refusal == mentions.WINDOW_LIMIT_EXCEEDED
