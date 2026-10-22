"""The one composition of a generator prompt: the candidate text plus the sent-reference roster.

The runtime composes with :func:`compose_prompt` and records :func:`roster_basis` (the roster style
and the asset id and subject of each sent reference, in send order) on the prompt lineage. A reader
that holds the original prompt, such as the run preflight, recomputes the roster from that record
with :func:`recompute_roster` and the same join, so no second copy of the roster grammar exists.
Record only: the prompt the generator receives is unchanged.
"""

from __future__ import annotations

import unicodedata
from collections.abc import Mapping, Sequence
from typing import Any, Final, cast

from image_correction.generation_references import (
    ROSTER_STYLES,
    GenerationReferenceError,
    GenerationReferenceRecord,
    RosterStyle,
    compile_generation_roster,
)

# Protocol-bound: the lineage key and the field names of the roster record.
ROSTER_LINEAGE_KEY: Final = "roster"
_BASIS_KEYS: Final = frozenset({"style", "sent"})
_SENT_KEYS: Final = frozenset({"reference_asset_id", "subject"})
# Protocol-bound: `GenerationReferenceRecord.subject` length bound.
_MAX_SUBJECT_CHARACTERS: Final = 256


class RosterBasisError(ValueError):
    """A recorded roster basis that the runtime could not have written."""


def compose_prompt(candidate: str, roster_text: str) -> str:
    """The candidate, then the roster on its own lines; no roster leaves the candidate as is."""

    return f"{candidate}\n{roster_text}" if roster_text else candidate


def roster_basis(
    references: Sequence[GenerationReferenceRecord], style: RosterStyle
) -> dict[str, Any]:
    """The record of the references whose roster the prompt carries (none: an empty ``sent``)."""

    return {
        "style": style,
        "sent": [
            {"reference_asset_id": item.reference_asset_id, "subject": item.subject}
            for item in references
        ],
    }


def recompute_roster(basis: object) -> tuple[tuple[str, ...], str]:
    """The asset ids in send order and the roster text a recorded basis stands for.

    Fail closed: any shape, style, id, subject or order the runtime does not write raises
    :class:`RosterBasisError`; the text comes from :func:`compile_generation_roster` itself."""

    if not isinstance(basis, Mapping) or set(basis) != _BASIS_KEYS:
        raise RosterBasisError("roster_basis_shape")
    style, sent = basis["style"], basis["sent"]
    if not isinstance(style, str) or style not in ROSTER_STYLES:
        raise RosterBasisError("roster_style")
    if not isinstance(sent, list):
        raise RosterBasisError("roster_sent_shape")
    ids: list[str] = []
    stand_ins: list[GenerationReferenceRecord] = []
    for position, item in enumerate(sent, 1):
        if not isinstance(item, Mapping) or set(item) != _SENT_KEYS:
            raise RosterBasisError("roster_sent_shape")
        asset_id, subject = item["reference_asset_id"], item["subject"]
        if not isinstance(asset_id, str) or not asset_id or not _is_recorded_subject(subject):
            raise RosterBasisError("roster_sent_value")
        ids.append(asset_id)
        # The compiler reads only the index and the subject; a record built without validation
        # keeps one compile function for the runtime and the reader.
        stand_ins.append(
            GenerationReferenceRecord.model_construct(roster_index=position, subject=subject)
        )
    if len(set(ids)) != len(ids):
        raise RosterBasisError("roster_duplicate_asset")
    try:
        text = compile_generation_roster(stand_ins, style=cast(RosterStyle, style)).text
    except (GenerationReferenceError, ValueError) as error:
        raise RosterBasisError("roster_not_compilable") from error
    return tuple(ids), text


def _is_recorded_subject(subject: object) -> bool:
    # The runtime records the whitespace-collapsed display of a safe, non-empty subject: any
    # other spacing, a newline or a control character is not a value it wrote.
    return (
        isinstance(subject, str)
        and 0 < len(subject) <= _MAX_SUBJECT_CHARACTERS
        and subject == " ".join(subject.split())
        and not any(unicodedata.category(char) == "Cc" for char in subject)
    )


__all__ = [
    "ROSTER_LINEAGE_KEY",
    "RosterBasisError",
    "compose_prompt",
    "recompute_roster",
    "roster_basis",
]
