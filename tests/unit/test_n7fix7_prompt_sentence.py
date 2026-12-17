"""n7fix7: the v15 structure text states how coordinated negatives are written.

After n7fix6 told the planner that a negative target lies inside the negative's own excerpt, Haiku
nested coordinated negatives on one clause (``negative_scope_fold`` wants one excerpt for them).
One structural sentence: no word list and no per-language rule (decisions 576, 589). n7fix7's
second sentence (a relation negative names both participants) made Haiku emit a predicate negative
that depends on the excluded entity, which the payload model refuses; n7fix8 replaced it (see
``test_n7fix8_relation_negative.py``). CPU only.
"""

from __future__ import annotations

import pytest

from image_correction.prompts import PromptFormat, PromptRole, build_prompt_envelope
from image_correction.requirement_ledger import PlannerAttemptKind
from image_correction.requirement_planner import (
    _PLANNER_V15_STRUCTURE_TEXT,
    render_requirement_planner_prompt_for_envelopes,
)

SHARED_CLAUSE = "Negatives sharing one negation clause all use that whole clause as the excerpt."


def _render(wire: str, *, edit: bool, attempt: PlannerAttemptKind = PlannerAttemptKind.NORMAL):
    return render_requirement_planner_prompt_for_envelopes(
        build_prompt_envelope(
            prompt_id="n7fix7",
            role=PromptRole.ORIGINAL,
            raw_content="A rabbit sitting on grass, not a cat.",
            declared_format=PromptFormat.NATURAL_LANGUAGE,
        ),
        None,
        source_image=None,
        edit_instruction=edit,
        attempt=attempt,
        previous_content=None if attempt is PlannerAttemptKind.NORMAL else "{}",
        language_fields=True,
        count_noun=True,
        relation=True,
        wire_revision=wire,  # type: ignore[arg-type]
    )


def test_the_structure_text_carries_the_shared_clause_after_the_own_excerpt_sentence() -> None:
    assert SHARED_CLAUSE in _PLANNER_V15_STRUCTURE_TEXT
    own_excerpt = _PLANNER_V15_STRUCTURE_TEXT.index("negative's own excerpt")
    assert own_excerpt < _PLANNER_V15_STRUCTURE_TEXT.index(SHARED_CLAUSE)


@pytest.mark.parametrize("edit", [False, True])
@pytest.mark.parametrize("attempt", [PlannerAttemptKind.NORMAL, PlannerAttemptKind.REPAIR])
def test_the_shared_clause_renders_on_wire_v15_and_not_on_wire_v16(
    edit: bool, attempt: PlannerAttemptKind
) -> None:
    v15 = _render("v15", edit=edit, attempt=attempt).system_text
    v16 = _render("v16", edit=edit, attempt=attempt).system_text
    assert SHARED_CLAUSE in v15
    assert SHARED_CLAUSE not in v16


def test_the_shared_clause_names_no_word_of_any_language() -> None:
    assert SHARED_CLAUSE.isascii()
    # Structural vocabulary only: no quoted example, no language name.
    assert '"' not in SHARED_CLAUSE and "'" not in SHARED_CLAUSE
    assert "negation clause" in SHARED_CLAUSE
