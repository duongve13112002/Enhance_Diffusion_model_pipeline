"""Prompt values that live in source are registered, versioned rows of prompts/README.md."""

from __future__ import annotations

from pathlib import Path

import pytest

from image_correction import best_effort_edit, editor_contracts, images_edit_endpoint
from image_correction import requirement_planner as planner

ROOT = Path(__file__).resolve().parents[2]
REGISTRY = (ROOT / "prompts" / "README.md").read_text(encoding="utf-8")

REGISTERED = {
    editor_contracts.EDIT_TEMPLATE_VALUES_REVISION: "editor_contracts.py",
    best_effort_edit.BEST_EFFORT_VALUES_REVISION: "best_effort_edit.py",
    images_edit_endpoint.PLACEHOLDER_VALUES_REVISION: "images_edit_endpoint.py",
    planner.PLANNER_ILLUSTRATIONS_REVISION: "requirement_planner.py",
}


@pytest.mark.parametrize(("revision", "module"), sorted(REGISTERED.items()))
def test_a_source_prompt_value_is_a_registry_row_naming_its_code(
    revision: str, module: str
) -> None:
    rows = [line for line in REGISTRY.splitlines() if line.startswith(f"| `{revision}`")]
    assert len(rows) == 1
    assert f"Code: `{module}`" in rows[0]
    assert (ROOT / "src" / "image_correction" / module).is_file()


def test_the_planner_illustrations_are_not_a_single_language_set() -> None:
    # Structure only: one illustration is written in ASCII, another is not, so the planner never
    # sees one language as the model of an excerpt (decision 534).
    sentences = [sentence for _segment, sentence, _items in planner.PLANNER_ILLUSTRATIONS]
    assert len(sentences) >= 2
    assert any(sentence.isascii() for sentence in sentences)
    assert any(not sentence.isascii() for sentence in sentences)


def test_an_illustration_sentence_is_rendered_into_the_planner_system_text() -> None:
    rendered = planner._render_illustrations()
    for _segment, sentence, _items in planner.PLANNER_ILLUSTRATIONS:
        assert sentence in rendered
