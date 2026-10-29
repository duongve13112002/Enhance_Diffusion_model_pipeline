"""The expected-text plan of a job: what the final image must show or lose (T-E2d; R-262 case 6).

The plan reads two sources and never trusts a string a model typed:

* the trusted requirement ledger: identity items (the text must appear) and edit-flagged negative
  items (the old text must go) that the planner tagged ``text``. The expected text is the prompt's
  own bytes at the span the application bound, joined over adjacent pieces (``text_carriers``);
* the request's ``expected_text`` entries: present texts, each a verbatim excerpt of the prompt.

Fail-closed allowlist invariant: an expectation is produced only if its text is a verbatim prompt
excerpt (``extract_prompt_excerpt``), on a word boundary (a planner span and a request text
alike), from a carrier of a known kind and polarity, with no unbound text item on the ledger,
no contradiction or overlap between texts (one exception, in either direction: a present and
an absent text may contain one another, as in a replacement "OPEN" -> "OPEN NOW", because the
judge reads an absent text only outside the whole-line runs of the verified present texts)
and within the profile's count and size limits. Anything else is ``problems``, and the job's
text result is ``unverified``. A missing or untrusted ledger is ``planner_unavailable`` (never
"no text was asked"); only a trusted ledger with no carrier and no request text is ``none``.
Texts of one polarity that agree under the lenient key merge into one expectation; when a
request text and a planner text merge, the request's spelling is kept (it is the user's own
statement) and the provenance says ``both``.

The plan is pure: no I/O, no configuration, no language table.
"""

from __future__ import annotations

import hashlib
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any, Final, Literal

from image_correction.change_kinds import ChangeScope
from image_correction.requirement_ledger import CoverageVerdict, LedgerStatus, RequirementLedger
from image_correction.text_carriers import (
    CarrierPiece,
    carrier_role,
    join_carriers,
    occurs_on_unit_boundary,
    on_unit_boundary,
)
from image_correction.text_check import (
    TEXT_INVALID_EXPECTED,
    TextExpectation,
    extract_prompt_excerpt,
    lenient_key,
)

Provenance = Literal["planner", "request", "both"]
PlanStatus = Literal["none", "expectations", "problems", "planner_unavailable"]
PlannerState = Literal["trusted", "untrusted", "absent"]

# Protocol-bound problem codes (stable, searchable); the text-check codes of ``text_check`` are
# reused for an excerpt that is not verbatim or is empty.
TEXT_PLANNER_UNBOUND: Final = "text_planner_unbound"
TEXT_CARRIER_KIND_INVALID: Final = "text_carrier_kind_invalid"
TEXT_CARRIER_SPAN_INVALID: Final = "text_carrier_span_invalid"
TEXT_EXPECTATION_CONFLICT: Final = "text_expectation_conflict"
TEXT_EXPECTATION_LIMIT: Final = "text_expectation_limit"
TEXT_PROMPT_MISMATCH: Final = "text_prompt_mismatch"
TEXT_PLAN_PROBLEMS: Final = frozenset(
    {
        TEXT_PLANNER_UNBOUND,
        TEXT_CARRIER_KIND_INVALID,
        TEXT_CARRIER_SPAN_INVALID,
        TEXT_EXPECTATION_CONFLICT,
        TEXT_EXPECTATION_LIMIT,
        TEXT_PROMPT_MISMATCH,
    }
)


@dataclass(frozen=True, slots=True)
class PlannedExpectation:
    """One text to verify, with where it came from.

    ``requirement_ids`` are the ledger requirements it joins (empty for a request-only text) and
    ``scope`` their change scope (``target`` for a text; None for a request-only text, which has no
    edit region), so the coordinator can apply the region rule of decision 515 per text.
    """

    expectation: TextExpectation
    requirement_ids: tuple[str, ...]
    scope: ChangeScope | None
    provenance: Provenance
    quotes_stripped: tuple[str, str] | None
    inner_quotes: tuple[str, ...]
    span: tuple[int, int] | None


@dataclass(frozen=True, slots=True)
class TextExpectationPlan:
    """``expectations`` to verify, ``problems`` (then none) or why nothing is to be verified."""

    status: PlanStatus
    expectations: tuple[PlannedExpectation, ...]
    problems: tuple[str, ...]
    planner: PlannerState

    @property
    def texts(self) -> tuple[TextExpectation, ...]:
        """The expectations in the form ``verify_text`` takes."""

        return tuple(found.expectation for found in self.expectations)


def _problem(codes: set[str], planner: PlannerState) -> TextExpectationPlan:
    return TextExpectationPlan("problems", (), tuple(sorted(codes)), planner)


def _positive(name: str, value: object) -> int:
    if type(value) is not int or value < 1:
        raise ValueError(f"{name} must be a positive integer")
    return value


def _is_trusted(ledger: RequirementLedger) -> bool:
    return (
        ledger.status is LedgerStatus.COMPLETE
        and ledger.coverage_verdict is CoverageVerdict.TRUSTED
        and ledger.upgraded_from_version is None
    )


@dataclass(slots=True)
class _Item:
    text: str
    polarity: Literal["present", "absent"]
    ids: tuple[str, ...]
    provenance: Provenance
    quotes_stripped: tuple[str, str] | None
    inner_quotes: tuple[str, ...]
    span: tuple[int, int] | None


def _planner_items(ledger: RequirementLedger, prompt: str, problems: set[str]) -> list[_Item]:
    if ledger.original_prompt_sha256 != hashlib.sha256(prompt.encode("utf-8")).hexdigest():
        problems.add(TEXT_PROMPT_MISMATCH)
        return []
    if ledger.unbound_text_items:
        problems.add(TEXT_PLANNER_UNBOUND)
    pieces: list[CarrierPiece] = []
    for requirement in ledger.requirements:
        role = carrier_role(
            kind=requirement.kind,
            change_kind=requirement.change_kind,
            requested_edit=requirement.requested_edit,
        )
        if role == "not_text":
            continue
        if role == "invalid":
            problems.add(TEXT_CARRIER_KIND_INVALID)
            continue
        start, end = requirement.source.start, requirement.source.end
        if (
            start is None
            or end is None
            or prompt[start:end] != requirement.source.excerpt
            or not on_unit_boundary(prompt, start, end)
        ):
            problems.add(TEXT_CARRIER_SPAN_INVALID)
            continue
        segment = requirement.source.locator.rpartition("[")[0]
        pieces.append(CarrierPiece(segment, start, end, role, requirement.id))
    items: list[_Item] = []
    for joined in join_carriers(prompt, pieces):
        check = extract_prompt_excerpt(prompt, prompt[joined.start : joined.end])
        if check.excerpt is None:
            problems.add(check.reason_code or TEXT_INVALID_EXPECTED)
            continue
        items.append(
            _Item(
                check.excerpt.text,
                joined.polarity,
                joined.requirement_ids,
                "planner",
                check.excerpt.quotes_stripped,
                check.excerpt.inner_quotes,
                (joined.start, joined.end),
            )
        )
    return items


def _request_items(prompt: str, request_texts: Sequence[Any], problems: set[str]) -> list[_Item]:
    items: list[_Item] = []
    for value in request_texts:
        if not isinstance(value, str):
            problems.add(TEXT_INVALID_EXPECTED)
            continue
        check = extract_prompt_excerpt(prompt, value)
        if check.excerpt is None:
            problems.add(check.reason_code or TEXT_INVALID_EXPECTED)
            continue
        if not occurs_on_unit_boundary(prompt, check.excerpt.text):
            # The text is in the prompt, but only inside a longer word (OPEN in REOPENED).
            problems.add(TEXT_INVALID_EXPECTED)
            continue
        items.append(
            _Item(
                check.excerpt.text,
                "present",
                (),
                "request",
                check.excerpt.quotes_stripped,
                check.excerpt.inner_quotes,
                None,
            )
        )
    return items


def _merge(items: list[_Item]) -> list[_Item]:
    """Texts of one polarity with the same lenient key merge (Gemini F-02, step 0 rule Q5).

    The same text with both polarities is not merged: ``_conflicts`` refuses it. A request text
    keeps its spelling over a planner text it merges with.
    """

    merged: dict[tuple[str, str], _Item] = {}
    for item in items:
        key = (item.polarity, lenient_key(item.text) or item.text)
        kept = merged.get(key)
        if kept is None:
            merged[key] = item
            continue
        kept.ids = (*kept.ids, *(i for i in item.ids if i not in kept.ids))
        if kept.provenance != item.provenance:
            kept.provenance = "both"
            if item.provenance == "request":
                kept.text = item.text
                kept.quotes_stripped = item.quotes_stripped
                kept.inner_quotes = item.inner_quotes
        kept.span = kept.span or item.span
    return list(merged.values())


def _keys(left: str, right: str) -> tuple[str, str]:
    # The lenient fold collides most, so it is the conservative test; a text that folds to nothing
    # (punctuation only) falls back to the strict text.
    lenient = (lenient_key(left), lenient_key(right))
    return lenient if all(lenient) else (left, right)


def _conflicts(items: list[_Item]) -> bool:
    for index, first in enumerate(items):
        for second in items[index + 1 :]:
            left, right = _keys(first.text, second.text)
            if first.span is not None and second.span is not None:
                (a, b), (c, d) = first.span, second.span
                if a < d and c < b:
                    return True
            if left == right:
                return True
            if (left in right or right in left) and first.polarity == second.polarity:
                return True
            # Opposite polarities with one text inside the other, in either direction, are no
            # conflict: for a replacement ("OPEN" -> "OPEN NOW") the judge reads the old text only
            # outside the verified new text, and an old text that is longer than the new one
            # ("OPEN NOW" gone, "OPEN" shown) is never excused by the shorter run.
    return False


def plan_text_expectations(
    *,
    ledger: RequirementLedger | None,
    prompt: str,
    request_texts: Sequence[Any] = (),
    max_expected_texts: int,
    max_expected_text_characters: int,
) -> TextExpectationPlan:
    """The plan for one job: ledger carriers plus request texts, under the profile's limits.

    ``ledger`` None (no planner ran) or an untrusted ledger yields no planner texts; request texts
    are still planned, so a planner-bypassed job with ``expected_text`` is still checked. The two
    limits are required (no default, decision 315) and must be positive integers.
    """

    most = _positive("max_expected_texts", max_expected_texts)
    longest = _positive("max_expected_text_characters", max_expected_text_characters)
    if isinstance(request_texts, (str, bytes)):
        raise ValueError("request_texts must be a sequence of texts, not one text")
    state: PlannerState = (
        "absent" if ledger is None else "trusted" if _is_trusted(ledger) else "untrusted"
    )
    problems: set[str] = set()
    if type(prompt) is not str or not prompt:
        return _problem({TEXT_INVALID_EXPECTED}, state)
    items: list[_Item] = []
    if ledger is not None and state == "trusted":
        items.extend(_planner_items(ledger, prompt, problems))
    items.extend(_request_items(prompt, request_texts, problems))
    if problems:
        return _problem(problems, state)
    items = _merge(items)
    if len(items) > most or any(len(item.text) > longest for item in items):
        return _problem({TEXT_EXPECTATION_LIMIT}, state)
    if _conflicts(items):
        return _problem({TEXT_EXPECTATION_CONFLICT}, state)
    if not items:
        status: PlanStatus = "none" if state == "trusted" else "planner_unavailable"
        return TextExpectationPlan(status, (), (), state)
    items.sort(key=lambda item: (item.span is None, item.span or (0, 0)))
    return TextExpectationPlan(
        "expectations",
        tuple(
            PlannedExpectation(
                TextExpectation(item.polarity, item.text),
                item.ids,
                ChangeScope.TARGET if item.ids else None,
                item.provenance,
                item.quotes_stripped,
                item.inner_quotes,
                item.span,
            )
            for item in items
        ),
        (),
        state,
    )
