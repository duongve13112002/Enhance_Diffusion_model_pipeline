"""R-261: XML transport boundaries cannot replace a model reading.

CDATA/declaration shapes are transport fixtures. Missing model polarity reviews;
there is no application cue reader across text or CDATA edges.
"""

import pytest

from image_correction.prompts import PromptFormat
from image_correction.requirement_ledger import planner_segments
from image_correction.reviewed_ledger import ReviewedLedgerError, reviewed_negative_scope
from tests.unit.test_reviewed_ledger_attempt3 import AFFIRMED, _fields_wide
from tests.unit.test_reviewed_ledger_simulation import _build, _envelope


@pytest.mark.parametrize(
    "body",
    [
        "wi<![CDATA[thout]]> red logo",
        "with<![CDATA[]]>out red logo",
        "n<![CDATA[ot]]> red logo",
        "<![CDATA[red logo]]>",
        "red logo",
    ],
)
@pytest.mark.parametrize("declaration", ["", '<?xml version="1.0"?>'])
def test_xml_shape_without_polarity_evidence_is_unverified(body, declaration):
    original = _envelope(
        declaration + "<request><item>" + body + "</item></request>", PromptFormat.XML
    )
    segments = planner_segments(original)
    assert segments
    ledger = _build(
        original,
        [{"segment": item.index, "kind": "global", "excerpt": item.text} for item in segments],
    )
    with pytest.raises(ReviewedLedgerError, match="ledger_negation_unsupported"):
        reviewed_negative_scope(
            ledger, original=original, settings=_fields_wide(), authority=AFFIRMED
        )
