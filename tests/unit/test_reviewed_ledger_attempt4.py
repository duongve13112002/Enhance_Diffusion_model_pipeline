"""R-261: structured key spelling supplies no affirmative/negative authority.

These are labelled model/reader doubles, not live semantic evidence. They replace
the retired structure-name allowlist and compatibility-fold view tests.
"""

import json

import pytest

from image_correction.prompts import PromptFormat
from image_correction.requirement_ledger import planner_segments
from image_correction.reviewed_ledger import ReviewedLedgerError, reviewed_negative_scope
from tests.unit.test_reviewed_ledger_attempt3 import AFFIRMED, _fields_ledger, _fields_wide
from tests.unit.test_reviewed_ledger_simulation import _build, _envelope


@pytest.mark.parametrize(
    "key", ["forbidden", "negative", "sin", "without", "東京15", "123", "user_custom"]
)
@pytest.mark.parametrize("polarity", ["affirmative", "negative"])
def test_model_polarity_controls_a_value_under_any_user_key(key, polarity):
    original = _envelope(json.dumps({key: "red logo"}, ensure_ascii=False), PromptFormat.JSON)
    (segment,) = planner_segments(original)
    entry = {
        "segment": segment.index,
        "kind": "attribute",
        "excerpt": "red logo",
        "depends_on": [],
        "polarity": polarity,
    }
    if polarity == "negative":
        entry["negation_quote"] = "red logo"
    ledger = _fields_ledger(original, [entry], typed=True)
    scope = reviewed_negative_scope(
        ledger, original=original, settings=_fields_wide(), authority=AFFIRMED
    )
    assert scope == (
        frozenset(item.id for item in ledger.requirements)
        if polarity == "negative"
        else frozenset()
    )


@pytest.mark.parametrize(
    "raw,fmt",
    [
        ('{"entity":"red logo"}', PromptFormat.JSON),
        ("<entity>red logo</entity>", PromptFormat.XML),
        ("entity:red logo", PromptFormat.TAGS),
    ],
)
def test_structural_declaration_without_model_polarity_does_not_grant_authority(raw, fmt):
    original = _envelope(raw, fmt)
    (segment,) = planner_segments(original)
    ledger = _build(original, [{"segment": segment.index, "kind": "entity", "excerpt": "red logo"}])
    with pytest.raises(ReviewedLedgerError, match="ledger_negation_unsupported"):
        reviewed_negative_scope(
            ledger, original=original, settings=_fields_wide(), authority=AFFIRMED
        )
