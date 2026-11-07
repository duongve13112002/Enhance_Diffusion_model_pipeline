"""Attempt 6: CDATA and the XML declaration give no structural proof unless closed.

F1 (Opus attempt-5 review, P2): a CDATA section continues the surrounding XML character
data, but the segmenter cuts the run at its edges, so a cue split across a CDATA edge
(`wi<![CDATA[thout]]> red logo`) was in no segment and the denied content kept full
authority. Any CDATA section now leaves every leaf of the prompt without proof.

F2 (P3): the XML declaration was exempted by its offset only. Only one closed form at
offset 0 is exempted now (version 1.0, optional UTF-8 encoding in any letter case,
optional standalone yes or no); any other declaration leaves the prompt without proof.

Labelled doubles in this file: the stale operator guard (registry tests only).
"""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest
from hypothesis import event, given
from hypothesis import strategies as st

from image_correction.correction_review_operator import OperatorReviewError
from image_correction.prompts import ParseStatus, PromptFormat
from image_correction.reviewed_authorizations import ReviewedAuthorizationError
from image_correction.reviewed_ledger import (
    ReviewedLedgerError,
    _structure_tainted,
    _typed_segments,
)
from tests.support.reviewed_fork_profile import affirmative_items, required_language_fields
from tests.unit.test_language_fields_runtime import Judge
from tests.unit.test_reviewed_fork import _decision, _register
from tests.unit.test_reviewed_ledger_attempt3 import NO_AUTHORITY, _wide
from tests.unit.test_reviewed_ledger_attempt4 import _structure_packet
from tests.unit.test_reviewed_ledger_attempt5 import (
    _ledger_removal_only,
    _registry_refusal,
    _segment_is_removal_only,
    _typed_for,
)
from tests.unit.test_reviewed_ledger_simulation import (
    _envelope,
    _parent,
    _settings,
    fork_reviewed_child,
)

BODY = "<request><subject>mug</subject><description>{}</description></request>"

# F1: the two Opus reproductions and the split siblings of its sweep.
CDATA_SPLITS: dict[str, str] = {
    "opus_wi_thout": "wi<![CDATA[thout]]> red logo",
    "opus_empty_sections": "with<![CDATA[]]>out<![CDATA[]]> red logo",
    "split_n_ot": "n<![CDATA[ot]]> red logo",
    "leading_n": "<![CDATA[n]]>ot red logo",
    "tail_out_red_logo": "with<![CDATA[out red logo]]>",
    "tail_o_red_logo": "n<![CDATA[o red logo]]>",
    "empty_inside_not": "n<![CDATA[]]>ot red logo",
    "split_absence_key": "neg<![CDATA[ative]]>: red logo",
}

# Own siblings: CDATA anywhere, even without a split cue, gives no proof (over-refusal).
CDATA_ANYWHERE: dict[str, str] = {
    "whole_value": BODY.format("<![CDATA[red logo]]>"),
    "other_element": (
        "<request><subject><![CDATA[mug]]></subject><description>red logo</description></request>"
    ),
    "empty_section_after_value": BODY.format("red logo<![CDATA[]]>"),
    "markup_inside": BODY.format("red logo <![CDATA[<b>x</b>]]>"),
}


def _segments_all_unproven(raw: str) -> None:
    """Every segment of the prompt is tainted, or the ledger refuses."""

    original = _envelope(raw, PromptFormat.XML)
    try:
        typed = _typed_segments(original, _wide())
        verdicts = [_structure_tainted(item) for item in typed]
    except ReviewedLedgerError:
        return
    assert typed
    assert all(verdicts), raw


def _segment_with_red(raw: str) -> str:
    original = _envelope(raw, PromptFormat.XML)
    texts = [item.segment.text for item in _typed_segments(original, _wide())]
    matches = [text for text in texts if "red" in text]
    assert len(matches) == 1, texts
    return matches[0]


@pytest.mark.parametrize("name", sorted(CDATA_SPLITS))
def test_a_cue_split_by_cdata_leaves_no_segment_proven(name: str) -> None:
    raw = BODY.format(CDATA_SPLITS[name])
    assert _envelope(raw, PromptFormat.XML).parse_status is ParseStatus.PARSED
    _segments_all_unproven(raw)


@pytest.mark.parametrize("name", sorted(CDATA_SPLITS))
def test_a_cue_split_by_cdata_is_removal_only_in_the_ledger(name: str) -> None:
    raw = BODY.format(CDATA_SPLITS[name])
    _ledger_removal_only(raw, PromptFormat.XML, _segment_with_red(raw))


@pytest.mark.parametrize("name", sorted(CDATA_ANYWHERE))
def test_any_cdata_section_leaves_no_segment_proven(name: str) -> None:
    raw = CDATA_ANYWHERE[name]
    assert _envelope(raw, PromptFormat.XML).parse_status is ParseStatus.PARSED
    _segments_all_unproven(raw)


def test_the_same_text_without_cdata_is_one_segment_and_the_tag_name_taints() -> None:
    # Non-vacuity: the plain spelling parses to one segment (no refusal); G5i: the tag names
    # on its path are what leave it removal-only.
    plain = BODY.format("red logo")
    typed = _typed_for(_envelope(plain, PromptFormat.XML), "red logo")
    assert typed.segment.text == "red logo"
    assert _structure_tainted(typed)


@given(
    st.text(alphabet="abcdefghijklmnopqrstuvwxyz ", min_size=1, max_size=24),
    st.integers(min_value=0, max_value=24),
    st.integers(min_value=0, max_value=24),
)
def test_property_any_cdata_split_of_a_value_proves_nothing(
    text: str, first: int, second: int
) -> None:
    low, high = sorted((min(first, len(text)), min(second, len(text))))
    inner = f"{text[:low]}<![CDATA[{text[low:high]}]]>{text[high:]}"
    _segments_all_unproven(BODY.format(inner))


# F2: only the closed XML declaration form at offset 0 is exempted.

DECLARED = "<request><subject>mug</subject><description>red logo</description></request>"

CLOSED_DECLARATIONS = (
    '<?xml version="1.0"?>',
    "<?xml version='1.0'?>",
    '<?xml version="1.0" encoding="UTF-8"?>',
    "<?xml version='1.0' encoding='utf-8'?>",
    '<?xml version="1.0" encoding="UtF-8" standalone="yes"?>',
    '<?xml version = "1.0" standalone="no" ?>',
)

OPEN_DECLARATIONS = (
    '<?xml version="1.0" encoding="no-red-logo"?>',
    '<?xml version="1.0" encoding="not-red"?>',
    '<?xml version="1.0" encoding="ISO-8859-1"?>',
    '<?xml version="1.0" encoding="UTF-16"?>',
    '<?xml version="1.0" encoding="UTF8"?>',
    '<?xml version="1.1"?>',
    '<?xml version="1.0" standalone="no" encoding="UTF-8"?>',
)


@pytest.mark.parametrize("declaration", CLOSED_DECLARATIONS)
def test_the_closed_xml_declaration_is_read_and_the_tag_name_taints(declaration: str) -> None:
    # G5i: the closed form is still parsed (no refusal); the tag names leave the segment
    # removal-only, as for the same prompt without a declaration.
    raw = declaration + DECLARED
    original = _envelope(raw, PromptFormat.XML)
    assert original.parse_status is ParseStatus.PARSED
    typed = _typed_for(original, "red logo")
    assert typed.segment.text == "red logo"
    assert _structure_tainted(typed)


@pytest.mark.parametrize("declaration", OPEN_DECLARATIONS)
def test_any_other_xml_declaration_gives_no_proof(declaration: str) -> None:
    raw = declaration + DECLARED
    _segment_is_removal_only(raw, PromptFormat.XML)
    _segments_all_unproven(raw)


@given(
    version=st.sampled_from(("1.0", "1.1", "1.00", "2.0")),
    encoding=st.one_of(
        st.none(),
        st.sampled_from(("UTF-8", "utf-8", "Utf-8", "no-red-logo", "latin-1", "UTF8", "utf-16")),
    ),
    standalone=st.one_of(st.none(), st.sampled_from(("yes", "no", "YES", "maybe"))),
    quote=st.sampled_from(('"', "'")),
    space=st.sampled_from((" ", "  ", "\t", "\n")),
)
def test_property_a_declaration_is_read_only_in_the_closed_form(
    version: str, encoding: str | None, standalone: str | None, quote: str, space: str
) -> None:
    parts = [f"<?xml{space}version={quote}{version}{quote}"]
    if encoding is not None:
        parts.append(f"{space}encoding={quote}{encoding}{quote}")
    if standalone is not None:
        parts.append(f"{space}standalone={quote}{standalone}{quote}")
    raw = "".join(parts) + "?>" + DECLARED
    # Test-owned oracle restating the closed form.
    closed = (
        version == "1.0"
        and (encoding is None or encoding.lower() == "utf-8")
        and standalone in (None, "yes", "no")
    )
    original = _envelope(raw, PromptFormat.XML)
    try:
        typed = _typed_for(original, "red logo")
        tainted = _structure_tainted(typed)
    except ReviewedLedgerError:
        event("refused by the parser or the ledger")
        assert not closed, raw
        return
    # G5i: the tag names on the path leave every segment tainted; only the closed form is read.
    event("closed, read" if closed else "open, tainted")
    assert tainted, raw


# End to end through the real fork, registration and registry paths.

E2E_PROMPTS: dict[str, str] = {
    **{f"cdata_{name}": BODY.format(inner) for name, inner in CDATA_SPLITS.items()},
    "declaration_encoding_label": '<?xml version="1.0" encoding="no-red-logo"?>' + DECLARED,
}


def _e2e_items(raw: str) -> list[dict[str, Any]]:
    """Requirements that cover every segment, with `red` depending on `logo`."""

    original = _envelope(raw, PromptFormat.XML)
    items: list[dict[str, Any]] = []
    for item in _typed_segments(original, _settings()):
        if item.segment.declared_kind is not None:
            continue
        index, text = item.segment.index, item.segment.text
        if "red logo" not in text:
            items.append({"segment": index, "kind": "attribute", "excerpt": text})
            continue
        prefix = text[: text.index("red logo")].strip()
        if any(character.isalnum() for character in prefix):
            items.append({"segment": index, "kind": "attribute", "excerpt": prefix})
        items.append({"segment": index, "kind": "entity", "excerpt": "logo"})
        items.append(
            {
                "segment": index,
                "kind": "attribute",
                "excerpt": "red",
                "depends_on": [len(items) - 1],
            }
        )
    return items


async def _e2e_parent(
    project_tmp: Path, project_root: Path, monkeypatch: pytest.MonkeyPatch, raw: str
) -> Any:
    # ``required`` profile: with a human packet and an affirming reader only the structure
    # proof can refuse the non-removal edit.
    return await _parent(
        project_tmp,
        project_root,
        monkeypatch,
        text=raw,
        fmt=PromptFormat.XML,
        requirements=affirmative_items(_e2e_items(raw)),
        language_fields=required_language_fields(),
    )


@pytest.mark.asyncio
@pytest.mark.parametrize("name", sorted(E2E_PROMPTS))
async def test_operator_denies_non_removal_edit_under_cdata_or_an_open_declaration(
    project_tmp: Path, project_root: Path, monkeypatch: pytest.MonkeyPatch, name: str
) -> None:
    raw = E2E_PROMPTS[name]
    h, proposal = await _e2e_parent(project_tmp, project_root, monkeypatch, raw)
    try:
        packet = _structure_packet(h, proposal, "markup", edited="red")
        # Removal-only, or refused when the structure check cannot read the cut text.
        with pytest.raises(OperatorReviewError, match=NO_AUTHORITY):
            fork_reviewed_child(
                h.composition, packet, evaluated_at=datetime.now(UTC), second_reader=Judge()
            )
        assert h.runtime.store.get_job(packet.child_job_id) is None
        assert h.qwen_calls == []
    finally:
        await h.runtime.close()


@pytest.mark.asyncio
@pytest.mark.parametrize("name", sorted(E2E_PROMPTS))
async def test_registry_repeats_the_markup_proof_when_the_operator_is_stale(
    project_tmp: Path, project_root: Path, monkeypatch: pytest.MonkeyPatch, name: str
) -> None:
    raw = E2E_PROMPTS[name]
    h, proposal = await _e2e_parent(project_tmp, project_root, monkeypatch, raw)
    try:
        packet = _structure_packet(h, proposal, "stale-markup", edited="red")
        # Labelled double: an operator build without the guard. The registry must still refuse.
        with monkeypatch.context() as scope:
            scope.setattr(
                "image_correction.correction_review_operator.require_reviewed_negative_operations",
                lambda *args, **kwargs: None,
            )
            result = fork_reviewed_child(
                h.composition, packet, evaluated_at=datetime.now(UTC), second_reader=Judge()
            )
            with pytest.raises((ReviewedLedgerError, ReviewedAuthorizationError)) as caught:
                _register(h, _decision(h, result.child_job_id, "stale-markup"))
        _registry_refusal(caught.value, NO_AUTHORITY)
        assert h.qwen_calls == []
    finally:
        await h.runtime.close()
