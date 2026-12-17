"""n7fix7: the v15 structure text states how coordinated and relation negatives are written.

After n7fix6 told the planner that a negative target lies inside the negative's own excerpt, Haiku
nested coordinated negatives on one clause (``negative_scope_fold`` wants one excerpt for them) and
Sonnet wrote a relation negative as an entity target (``negative_target_binding``). One structural
sentence each: no word list and no per-language rule (decisions 576, 589). CPU only.
"""

from __future__ import annotations

import pytest

from image_correction.merged_vlm_contract import (
    _SELECTOR_TEMPLATE_DIGESTS,
    MERGED_VLM_TEMPLATE_ID,
    MERGED_VLM_TEMPLATE_ID_V2,
)
from image_correction.prompts import PromptFormat, PromptRole, build_prompt_envelope
from image_correction.requirement_ledger import PlannerAttemptKind
from image_correction.requirement_planner import (
    _PLANNER_V15_STRUCTURE_TEXT,
    PLANNER_PROMPT_REVISION,
    PLANNER_RETAG_REPAIR_REVISION,
    render_requirement_planner_prompt_for_envelopes,
)

SHARED_CLAUSE = "Negatives sharing one negation clause all use that whole clause as the excerpt."
RELATION_NEGATIVE = "(a negative about where or how something is names both participants)"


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


def test_the_structure_text_carries_both_sentences_after_the_n7fix6_sentences() -> None:
    assert SHARED_CLAUSE in _PLANNER_V15_STRUCTURE_TEXT
    assert RELATION_NEGATIVE in _PLANNER_V15_STRUCTURE_TEXT
    own_excerpt = _PLANNER_V15_STRUCTURE_TEXT.index("negative's own excerpt")
    assert own_excerpt < _PLANNER_V15_STRUCTURE_TEXT.index(RELATION_NEGATIVE)
    assert _PLANNER_V15_STRUCTURE_TEXT.index(RELATION_NEGATIVE) < _PLANNER_V15_STRUCTURE_TEXT.index(
        SHARED_CLAUSE
    )


@pytest.mark.parametrize("edit", [False, True])
@pytest.mark.parametrize("attempt", [PlannerAttemptKind.NORMAL, PlannerAttemptKind.REPAIR])
def test_both_sentences_render_on_wire_v15_and_not_on_wire_v16(
    edit: bool, attempt: PlannerAttemptKind
) -> None:
    v15 = _render("v15", edit=edit, attempt=attempt).system_text
    v16 = _render("v16", edit=edit, attempt=attempt).system_text
    assert SHARED_CLAUSE in v15 and RELATION_NEGATIVE in v15
    assert SHARED_CLAUSE not in v16 and RELATION_NEGATIVE not in v16


def test_the_new_sentences_name_no_word_of_any_language() -> None:
    added = SHARED_CLAUSE + RELATION_NEGATIVE
    assert added.isascii()
    # Structural vocabulary only: no quoted example, no language name.
    assert '"' not in added and "'" not in added
    assert "negation clause" in added and "participants" in added


def test_the_revisions_moved_with_the_prompt_bytes() -> None:
    assert PLANNER_PROMPT_REVISION == "REQUIREMENT_LEDGER_V53"
    assert PLANNER_RETAG_REPAIR_REVISION == "REQUIREMENT_LEDGER_RETAG_REPAIR_V55"
    assert _render("v15", edit=False).prompt_revision == PLANNER_PROMPT_REVISION
    assert (MERGED_VLM_TEMPLATE_ID, MERGED_VLM_TEMPLATE_ID_V2) == (
        "merged_vlm_v24",
        "merged_vlm_v25",
    )
    # The retired templates keep the digests their stored evidence was written under.
    assert {"merged_vlm_v22", "merged_vlm_v23"} <= set(_SELECTOR_TEMPLATE_DIGESTS)
