"""Execute the configured named-person policy from model-read identity and polarity."""

from __future__ import annotations

from typing import TYPE_CHECKING, Final

if TYPE_CHECKING:
    from image_correction.merged_vlm_contract import IntentReading

# Protocol-bound job/review reason codes, never a list of names to search in prose.
LIKENESS_REFUSAL_CODE: Final = "named_person_likeness_blocked"
LIKENESS_UNVERIFIED_CODE: Final = "named_person_intent_unverified"


def likeness_refusal(*, enabled: bool, intent: IntentReading | None) -> str | None:
    """A disabled policy permits; enabled requires an explicit complete model reading."""

    if not enabled:
        return None
    if intent is None or not intent.complete:
        return LIKENESS_UNVERIFIED_CODE
    persons = [item for item in intent.identities if item.kind == "person" and item.named]
    if any(item.polarity == "affirmed" for item in persons):
        return LIKENESS_REFUSAL_CODE
    if any(item.polarity == "unknown" for item in persons):
        return LIKENESS_UNVERIFIED_CODE
    return None


__all__ = ["LIKENESS_REFUSAL_CODE", "LIKENESS_UNVERIFIED_CODE", "likeness_refusal"]
