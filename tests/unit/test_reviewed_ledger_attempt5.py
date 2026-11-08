"""R-261: model evidence survives arbitrary structure names; malformed input reviews.

Replaces private JSON/XML taint parsers. Model fields and reader authority are
labelled doubles; Unicode keys are source data, never a language vocabulary.
"""

import json

import pytest
from hypothesis import given
from hypothesis import strategies as st

from image_correction.prompts import PromptFormat
from image_correction.requirement_ledger import planner_segments
from image_correction.reviewed_ledger import ReviewedLedgerError, reviewed_negative_scope
from tests.unit.test_reviewed_ledger_attempt3 import AFFIRMED, _fields_ledger, _fields_wide
from tests.unit.test_reviewed_ledger_simulation import _build, _envelope


@given(st.text(alphabet=st.characters(categories=("L", "M", "N")), min_size=1, max_size=24))
def test_user_key_cannot_override_checked_model_reading(key):
    original = _envelope(
        json.dumps({"user_" + key: "red logo"}, ensure_ascii=False), PromptFormat.JSON
    )
    (segment,) = planner_segments(original)
    ledger = _fields_ledger(
        original,
        [
            {
                "segment": segment.index,
                "kind": "attribute",
                "excerpt": "red logo",
                "depends_on": [],
                "polarity": "affirmative",
            }
        ],
        typed=True,
    )
    assert (
        reviewed_negative_scope(
            ledger, original=original, settings=_fields_wide(), authority=AFFIRMED
        )
        == frozenset()
    )


@pytest.mark.parametrize(
    "raw,fmt",
    [
        ('{"item":"red logo"', PromptFormat.JSON),
        ("<root><item>red logo</root>", PromptFormat.XML),
    ],
)
def test_unparsed_structure_never_earns_trust(raw, fmt):
    original = _envelope(raw, fmt)
    with pytest.raises(ReviewedLedgerError, match="ledger_structure_unparsed"):
        _build(original, [{"segment": 0, "kind": "global", "excerpt": "red logo"}])
