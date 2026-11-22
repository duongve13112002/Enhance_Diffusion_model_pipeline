"""R3-CONCEPT-SRC-FIX: pin for Gemini review finding F6 (window limit before window building).

F6 was not reproduced as a defect (linear memory and time); this test pins the invariant that
a plan over the window limit is refused before any window is built (decisions 130, 385).
The shared cue table is gone: the window plan is negation-blind (decisions 576, 577).
"""

from __future__ import annotations

import pytest

import image_correction.concept_mentions as mentions
from image_correction.concept_mentions import normalize_query, word_windows


def test_refused_plan_never_builds_windows(monkeypatch: pytest.MonkeyPatch) -> None:
    def forbidden(*args: object, **kwargs: object) -> None:
        raise AssertionError("windows were built before the limit check")

    monkeypatch.setattr(mentions, "MentionWindow", forbidden)
    quotes = tuple(f"qa{index}x" for index in range(300))
    text = " ".join(quotes)
    plan = word_windows(
        normalize_query(text),
        max_windows=200,
        model_quotes=quotes,
    )
    assert plan.refusal == mentions.WINDOW_LIMIT_EXCEEDED
