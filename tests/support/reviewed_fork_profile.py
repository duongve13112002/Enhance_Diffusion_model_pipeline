"""Shared fixtures for reviewed-fork tests under ``language_fields.mode: required``.

T-LANG-MODEL-FIRST (decision 588): a reviewed child earns non-removal authority only from the
model's checked fields plus a recorded second reader. The committed profiles keep ``off`` (every
segment removal-only), so a test that needs a non-removal edit builds the harness with
``language_fields=required_language_fields()`` and passes a labelled judge double. Nothing here is
live evidence; the doubles never speak for a model.
"""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any

# The reviewer is the first reader, so no identity needs listing (a person typed the proposal).
HUMAN_REVIEWED_PACKET: dict[str, Any] = {
    "ledger_source": "reviewer_corrected",
    "plan_source": "reviewer_corrected",
    "planner_provider_id": "human-review",
    "planner_model_id": "reviewer-1",
}


def required_language_fields(
    *,
    authority: Sequence[tuple[str, str]] = (),
    reader: bool = True,
    timeout_seconds: float = 7.5,
    max_quote_characters: int = 64,
) -> dict[str, Any]:
    """A ``language_fields`` profile with the structure check on and the judge as second reader."""

    return {
        "mode": "required",
        "max_quote_characters": max_quote_characters,
        "authority": [
            {
                "provider_id": provider,
                "model": model,
                "report_path": "runs/r.json",
                "report_sha256": "0" * 64,
            }
            for provider, model in authority
        ],
        "reviewed_second_reader": {
            "mode": "judge" if reader else "off",
            "provider_id": "local",
            "role": "audit",
            "require_different_model": False,
            "timeout_seconds": timeout_seconds,
        },
        "model_text_reader": {
            "mode": "off",
            "provider_id": "local",
            "role": "audit",
            "require_different_model": False,
            "timeout_seconds": 30.0,
            "max_calls": 1,
        },
        "image_reader": {
            "mode": "off",
            "provider_id": "local",
            "role": "audit",
            "require_different_model": False,
            "timeout_seconds": 30.0,
            "max_calls": 1,
        },
    }


def affirmative_items(items: Sequence[dict[str, Any]]) -> list[dict[str, Any]]:
    """Add the checked polarity field to proposal items that carry none (negatives keep theirs)."""

    return [item if "polarity" in item else {**item, "polarity": "affirmative"} for item in items]
