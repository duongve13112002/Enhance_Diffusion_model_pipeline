"""No script family is evidence about a model-read subject (decisions 629-631)."""

import pytest
from hypothesis import given
from hypothesis import strategies as st

from image_correction.generation_keyword_gate import KeywordGate, keyword_refusal


@pytest.mark.parametrize(
    "text",
    [
        "кошка cat",
        "\N{CYRILLIC SMALL LETTER ES}at",
        "고양이 ねこ cat",
        "γάτα кошка",
        "ᏣᎳᎩ",
        "ⵜⴰⵎⴰⵣⵉⵖⵜ",
        "ꆈꌠ",
        "кошки ٣",
        "बिल्ली ३",
        "แมว ๒",
    ],
)
def test_numeric_and_mixed_script_model_fields_reach_structural_admission(text: str) -> None:
    assert keyword_refusal([text], text, KeywordGate(128)) is None


@given(
    st.text(alphabet=st.characters(categories=("L", "M", "N", "P", "S")), min_size=1, max_size=40)
)
def test_structural_admission_does_not_depend_on_letter_family(text: str) -> None:
    # Exclude invisible display characters: these remain an explicit structural refusal.
    from image_correction.generation_keyword_gate import has_invisible

    if not has_invisible(text):
        assert keyword_refusal([text], text, KeywordGate(40)) is None
