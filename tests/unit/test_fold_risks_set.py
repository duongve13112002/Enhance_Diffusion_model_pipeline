"""The pre-registered prompt set FOLD-RISKS-SET-1 (T-FOLD-RISKS, decision 562; R-261).

The set is fixed before any model call: its sha256 is pinned here and in the task file, so a later
edit of a prompt or a label shows as a failing test and cannot pass as the same experiment.
"""

from __future__ import annotations

import hashlib
import json
from collections import Counter
from pathlib import Path
from typing import Any

import pytest

ROOT = Path(__file__).resolve().parents[2]
PATH = ROOT / "tests" / "fixtures" / "fold_risks_set_1.json"
# Pinned before the first live run; changing the set means a new set id, never an edit.
SET_SHA256 = "94378907a41900c18982895da799f0536378fdf3952e4409bd49686a07b74e43"
LANGUAGES = ("en", "vi", "zh", "ja", "ar", "es", "ru", "th")
STRATA = {"T": 24, "D": 24, "M": 12, "C": 12}
SHAPES = {"replace_plus_second_removal", "host_entity", "replace_two_objects"}


def rows() -> list[dict[str, Any]]:
    loaded = json.loads(PATH.read_text(encoding="utf-8"))
    assert loaded["set_id"] == "FOLD-RISKS-SET-1"
    return list(loaded["prompts"])


def test_the_set_file_is_the_pinned_one() -> None:
    assert hashlib.sha256(PATH.read_bytes()).hexdigest() == SET_SHA256


def test_the_set_has_72_prompts_nine_per_language_in_the_fixed_strata() -> None:
    data = rows()
    assert len(data) == 72 and len({row["id"] for row in data}) == 72
    assert Counter(row["language"] for row in data) == dict.fromkeys(LANGUAGES, 9)
    assert Counter(row["stratum"] for row in data) == STRATA
    for language in LANGUAGES:
        local = Counter(row["stratum"] for row in data if row["language"] == language)
        assert local["T"] == 3 and local["D"] == 3 and local["M"] + local["C"] == 3


def test_every_prompt_is_unique_and_its_verb_is_a_substring() -> None:
    data = rows()
    assert len({row["prompt"] for row in data}) == 72
    for row in data:
        assert row["id"].startswith(f"{row['language']}-{row['stratum']}")
        if row["stratum"] == "C":
            assert row["verb"] is None and row["label"] == "none"
        else:
            assert row["verb"] in row["prompt"], row["id"]


@pytest.mark.parametrize(
    ("stratum", "label"), [("T", "order"), ("D", "depiction"), ("M", "order"), ("C", "none")]
)
def test_labels_follow_the_stratum(stratum: str, label: str) -> None:
    assert {row["label"] for row in rows() if row["stratum"] == stratum} == {label}


def test_only_the_mis_tag_stratum_names_a_shape() -> None:
    for row in rows():
        if row["stratum"] == "M":
            assert row["shape"] in SHAPES
        else:
            assert "shape" not in row
