"""Planner payloads as a model authors them under wire v13 / prompt V27 (R-261, decisions 628-633).

The A2 ledger trusts only model-authored declarations: ``atomic`` per item, an exact NFC quote
that identifies one span of its segment, the entity references of a dependent kind, the carriers
of a flagged command event and ``coverage_complete``. This module builds such a payload for a
test and refuses to build one that no model could have authored:

* every ``atomic: true`` excerpt is NFC and an exact, unique substring of the named segment
  (the same ``excerpt_occurrences`` the ledger binds with);
* a dependent kind states ``depends_on`` and a flagged event states ``covered_by``; nothing is
  defaulted, because a default would synthesize a binding the test did not state;
* ``coverage_complete`` is emitted ``true`` only when every segment holds an atomic item or a
  ``non_visual`` row, and the version is always ``"3"``.

The builder reads no prose: kind, excerpt, change kind and edges come from the test author, and
whether a quote is one obligation (not "cat and dog", "no hat", "two cups") is the author's
declaration, never detected here. An item a test needs to be refused is written with
``atomic=False`` or as a plain dict, and the test asserts the refusal it was written for.
It is additive: no existing helper under ``tests`` is changed by it.
"""

from __future__ import annotations

import unicodedata
from collections.abc import Mapping, Sequence
from typing import Any, Final

from image_correction.audit_plan import RequirementKind
from image_correction.prompt_segments import excerpt_occurrences
from image_correction.prompts import (
    PromptEnvelope,
    PromptFormat,
    PromptRole,
    build_prompt_envelope,
)
from image_correction.requirement_ledger import (
    _DEPENDENT_KINDS,
    PLANNER_PAYLOAD_CONTRACT_VERSION,
    ExtractionMethod,
    RequirementLedger,
    RequirementPlannerPayload,
    ledger_from_planner_payload,
    planner_segments,
)

# Wire constants of the payload this module emits (protocol-bound).
CONTRACT_VERSION: Final = "3"
STAGE: Final = "requirement_planning"
_FLAGGABLE_KINDS: Final = frozenset({RequirementKind.NEGATIVE, RequirementKind.EVENT})


class PlannerFixtureError(ValueError):
    """The fixture is not a payload a model could have authored."""


class UnboundQuoteError(PlannerFixtureError):
    """An atomic excerpt is not an exact, unique NFC substring of its segment."""


class _Missing:
    """Marks an edge list the test did not state; ``None`` or ``()`` would read as a statement."""

    def __repr__(self) -> str:
        return "MISSING"


MISSING: Final = _Missing()


def current_planner_reply(body: Mapping[str, Any]) -> dict[str, Any]:
    """Project a live provider double to the current wire."""
    return {
        **body,
        "contract_version": PLANNER_PAYLOAD_CONTRACT_VERSION,
        "source_selectors": body.get("source_selectors", []),
        "requirements": [
            {"negative_target": "none", **row}
            if row["kind"] in _DEPENDENT_KINDS and row["kind"] != RequirementKind.NEGATIVE
            else dict(row)
            for row in body["requirements"]
        ],
    }


Prompt = str | PromptEnvelope


def prompt_envelope(prompt: Prompt) -> PromptEnvelope:
    """The envelope the application builds for an original natural-language prompt."""

    if isinstance(prompt, PromptEnvelope):
        return prompt
    return build_prompt_envelope(
        prompt_id="original_prompt",
        role=PromptRole.ORIGINAL,
        raw_content=prompt,
        declared_format=PromptFormat.NATURAL_LANGUAGE,
    )


def require_bound_quote(prompt: Prompt, segment: int, excerpt: str) -> None:
    """Raise ``UnboundQuoteError`` unless ``excerpt`` is NFC and names one span of the segment."""

    if not isinstance(excerpt, str) or not excerpt.strip():
        raise UnboundQuoteError("an excerpt must be non-blank text")
    if not unicodedata.is_normalized("NFC", excerpt):
        raise UnboundQuoteError(f"excerpt is not NFC: {excerpt!r}")
    envelope = prompt_envelope(prompt)
    by_index = {item.index: item for item in planner_segments(envelope)}
    if segment not in by_index:
        raise UnboundQuoteError(f"segment {segment} does not exist")
    found = excerpt_occurrences(envelope.raw_content, by_index[segment], excerpt)
    if not found:
        raise UnboundQuoteError(f"excerpt {excerpt!r} is not in segment {segment}")
    if len(found) > 1:
        raise UnboundQuoteError(f"excerpt {excerpt!r} is ambiguous in segment {segment}")


def _kind(value: object) -> RequirementKind:
    try:
        return RequirementKind(value)
    except ValueError as error:
        raise PlannerFixtureError(f"unknown requirement kind {value!r}") from error


def require_stated_edges(item: Mapping[str, Any]) -> None:
    kind = _kind(item.get("kind"))
    if kind in _DEPENDENT_KINDS and item.get("depends_on") is None:
        raise PlannerFixtureError(
            f"a {kind.value} item must state depends_on (target indexes, or [] with a reason)"
        )
    if kind is RequirementKind.EVENT and item.get("requested_edit") and not item.get("covered_by"):
        raise PlannerFixtureError("a flagged event item must state a non-empty covered_by")


def require_authored(prompt: Prompt, item: Mapping[str, Any]) -> None:
    """The checks an ``atomic: true`` item must pass; a refusal fixture is not atomic."""

    segment = item.get("segment")
    if type(segment) is not int:
        raise PlannerFixtureError("an item must name its segment as an integer")
    if item.get("atomic") is True:
        require_bound_quote(prompt, segment, item.get("excerpt"))  # type: ignore[arg-type]
        require_stated_edges(item)
    else:
        _kind(item.get("kind"))


def model_item(
    prompt: Prompt,
    excerpt: str,
    kind: str,
    *,
    segment: int = 0,
    atomic: bool | None = True,
    change_kind: str | None = None,
    requested_edit: bool = False,
    depends_on: Sequence[int] | _Missing = MISSING,
    covered_by: Sequence[int] | _Missing = MISSING,
    **declared: Any,
) -> dict[str, Any]:
    """One planner item. ``atomic=True`` (default) is checked; ``False``/``None`` is a refusal.

    ``depends_on`` and ``covered_by`` are written only when the test states them; an explicit
    ``[]`` declares "no participant" and the test says why.
    """

    item: dict[str, Any] = {"segment": segment}
    if atomic is not None:
        item["atomic"] = atomic
    item["kind"] = _kind(kind).value
    item["excerpt"] = excerpt
    if change_kind is not None:
        item["change_kind"] = change_kind
    if requested_edit:
        item["requested_edit"] = True
    if not isinstance(depends_on, _Missing):
        item["depends_on"] = list(depends_on)
    if not isinstance(covered_by, _Missing):
        item["covered_by"] = list(covered_by)
    item.update(declared)
    require_authored(prompt, item)
    return item


def model_non_visual(prompt: Prompt, excerpt: str, *, segment: int = 0) -> dict[str, Any]:
    """Words the model declares to carry no visual obligation; the quote is checked as an item's."""

    require_bound_quote(prompt, segment, excerpt)
    return {"segment": segment, "excerpt": excerpt}


def uncovered_segments(
    prompt: Prompt,
    items: Sequence[Mapping[str, Any]],
    non_visual: Sequence[Mapping[str, Any]] = (),
) -> list[int]:
    """Segment indexes with neither an atomic item nor a ``non_visual`` row (the ledger's rule)."""

    represented = {row["segment"] for row in items if row.get("atomic") is True}
    represented.update(row["segment"] for row in non_visual)
    return [
        item.index
        for item in planner_segments(prompt_envelope(prompt))
        if item.index not in represented
    ]


def model_payload(
    prompt: Prompt,
    items: Sequence[Mapping[str, Any]],
    *,
    non_visual: Sequence[Mapping[str, Any]] = (),
    coverage_complete: bool | None = True,
) -> dict[str, Any]:
    """The wire dict of a v3 reply. Nothing is added to the items; everything is checked.

    ``coverage_complete=True`` is refused unless every segment holds an atomic item or a
    ``non_visual`` row; ``False`` and ``None`` (omitted) are written as given, for a refusal test.
    """

    envelope = prompt_envelope(prompt)
    rows = [dict(item) for item in items]
    for row in rows:
        require_authored(envelope, row)
    nonvisual = [dict(row) for row in non_visual]
    for row in nonvisual:
        require_bound_quote(envelope, row["segment"], row["excerpt"])
    if coverage_complete is True:
        missing = uncovered_segments(envelope, rows, nonvisual)
        if missing:
            raise PlannerFixtureError(f"coverage_complete needs an item for segments {missing}")
    body: dict[str, Any] = {"contract_version": CONTRACT_VERSION, "stage": STAGE}
    if coverage_complete is not None:
        body["coverage_complete"] = coverage_complete
    body["requirements"] = rows
    if nonvisual:
        body["non_visual"] = nonvisual
    if any("negative_target" in row for row in rows):
        body = current_planner_reply(body)
    RequirementPlannerPayload.model_validate(body)
    return body


def model_ledger(
    prompt: Prompt,
    items: Sequence[Mapping[str, Any]],
    *,
    edit_instruction: bool = False,
    non_visual: Sequence[Mapping[str, Any]] = (),
    coverage_complete: bool | None = True,
    enhanced: PromptEnvelope | None = None,
    provider_id: str = "qwen-requirement-planner",
) -> RequirementLedger:
    """The ledger the application binds from such a reply (a labelled double, not live evidence)."""

    return ledger_from_planner_payload(
        edit_instruction=edit_instruction,
        original=prompt_envelope(prompt),
        enhanced=enhanced,
        payload=RequirementPlannerPayload.model_validate(
            model_payload(prompt, items, non_visual=non_visual, coverage_complete=coverage_complete)
        ),
        extraction_method=ExtractionMethod.LOCAL,
        provider_id=provider_id,
        attempts=(),
        order_verdicts=None,
    )
