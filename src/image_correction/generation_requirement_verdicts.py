"""The per-requirement verdicts a generation job record keeps (R-261, R-267; decision 575).

A candidate verdict reduces the verifier's report to counts and reason codes. This module keeps
what the report said for each requirement: the verdict (``met``, ``not_met``, ``unknown`` or
``not_applicable``), the verifier's own status, its short reason text, and the text of each new
issue it raised. Requirement ids only: the requirement text is prompt-derived and never enters a
record (decision 567); the service holds it in memory for the details route.

A row the second look covered (decision 945) keeps the first verifier's status in
``verifier_status`` and adds ``second_look`` (its outcome, call and digest ids and closed failure
code); when the second look lowered the row, ``verdict`` is the lowered one and ``reason`` the
second look's text.

A COUNT row the verifier satisfied but no configured route attested is ``unknown`` here exactly as
it is in the verdict's counts, with ``verifier_status`` ``satisfied`` and the route reason codes.

Texts are cut and fitted by two profile values (``generation_pipeline.admission``): a reason is
cut to ``reason_characters`` code points; the whole document is held to ``rows_bytes`` of JSON by
blanking the new-issue texts from the last backwards, then the reason texts from the last
backwards, then dropping trailing new issues (counted). Every cut or blanked text is flagged.
If the required rows cannot fit, the projection is unavailable. A byte cap smaller than the
unavailable marker leaves the field absent.
"""

from __future__ import annotations

import json
from typing import Any, Final

from image_correction.audit_plan import RequirementStatus
from image_correction.generation_acceptance import (
    COUNT_ROUTE_NONE,
    COUNT_ROUTE_NOT_ATTESTED,
    COUNT_ROUTE_UNQUALIFIED,
    CandidateVerdict,
)

# Protocol-bound: the reason codes a COUNT row without a route attestation carries.
_COUNT_REASONS: Final = frozenset(
    {COUNT_ROUTE_NOT_ATTESTED, COUNT_ROUTE_NONE, COUNT_ROUTE_UNQUALIFIED}
)
# Protocol-bound: the reading keys the row already carries (id, first status) or holds as reason.
_LOOK_ROW_KEYS: Final = frozenset({"requirement_id", "first_status", "reason"})
# Protocol-bound: the verdict word of each verifier status (decision 575, Q5).
_VERDICT_WORDS: Final = {
    RequirementStatus.SATISFIED: "met",
    RequirementStatus.VIOLATED: "not_met",
    RequirementStatus.UNVERIFIABLE: "unknown",
    RequirementStatus.NOT_APPLICABLE: "not_applicable",
}


def cut_text(text: str, limit: int) -> tuple[str, bool]:
    """``text`` cut to ``limit`` code points and whether it was cut (never splits a code point)."""

    return (text[:limit], True) if len(text) > limit else (text, False)


def _encoded_size(value: object) -> int:
    """The bytes of ``value`` as the job store writes it (ASCII-escaped, compact, sorted)."""

    return len(json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False).encode())


def requirement_verdict_record(
    verdict: CandidateVerdict, *, reason_characters: int, rows_bytes: int
) -> dict[str, Any] | None:
    """The ``requirement_verdicts`` record field of one candidate verdict.

    A verdict with no verifier report has no rows: the field then says ``available: false`` and
    carries no ``rows`` key (never an empty list), so absent evidence is not read as "no
    requirements".
    """

    if type(reason_characters) is not int or reason_characters < 1:
        raise ValueError("reason_characters must be a positive integer")
    if type(rows_bytes) is not int or rows_bytes < 1:
        raise ValueError("rows_bytes must be a positive integer")
    head = {
        "candidate_index": verdict.candidate_index,
        "candidate_sha256": verdict.candidate_sha256,
    }
    report = verdict.verification
    if report is None:
        unavailable = {**head, "available": False}
        return unavailable if _encoded_size(unavailable) <= rows_bytes else None
    unattested = frozenset(verdict.count_unattested_ids)
    unattested_codes = [code for code in verdict.reason_codes if code in _COUNT_REASONS]
    rows: list[dict[str, Any]] = []
    looks = {item.requirement_id: item for item in verdict.second_look}
    for check in report.payload.checks:
        reason, cut = cut_text(check.evidence, reason_characters)
        held = check.requirement_id in unattested
        look = looks.get(check.requirement_id)
        row: dict[str, Any] = {
            "requirement_id": check.requirement_id,
            "verdict": "unknown" if held else _VERDICT_WORDS[check.status],
            # The first verifier's own status: a second look may have lowered the row's verdict.
            "verifier_status": check.status.value if look is None else look.first_status,
            "reason": reason,
            "reason_truncated": cut,
            "reason_codes": list(unattested_codes) if held else [],
        }
        if look is not None:
            # Decision 945: what the second look said (ids, outcome and closed codes; its text is
            # the row's own ``reason`` when it lowered the row).
            row["second_look"] = {
                key: value for key, value in look.record().items() if key not in _LOOK_ROW_KEYS
            }
        rows.append(row)
    issues: list[dict[str, Any]] = []
    for issue in report.payload.new_issues:
        description, cut = cut_text(issue.description, reason_characters)
        issues.append(
            {
                "description": description,
                "description_truncated": cut,
                "severity": issue.severity.value,
                "affected_requirement_ids": list(issue.affected_requirement_ids),
            }
        )
    document: dict[str, Any] = {**head, "available": True, "rows": rows, "new_issues": issues}
    if _fit(document, rows_bytes) <= rows_bytes:
        return document
    unavailable = {**head, "available": False, "omitted": "rows_limit"}
    return unavailable if _encoded_size(unavailable) <= rows_bytes else None


def _fit(document: dict[str, Any], rows_bytes: int) -> int:
    """Fit optional text and issues in place, returning the resulting compact JSON size."""

    rows: list[dict[str, Any]] = document["rows"]
    issues: list[dict[str, Any]] = document["new_issues"]
    size = _encoded_size(document)
    if size <= rows_bytes:
        return size

    def blank(item: dict[str, Any], key: str) -> int:
        """Blank one text and return the bytes freed (0 when it is blank already)."""

        if item[key] == "":
            return 0  # nothing to give up, and a text that was empty was never cut
        before = _encoded_size(item)
        item[key] = ""
        item[key + "_truncated"] = True
        return before - _encoded_size(item)

    for issue in reversed(issues):
        if size <= rows_bytes:
            return size
        size -= blank(issue, "description")
    for row in reversed(rows):
        if size <= rows_bytes:
            return size
        size -= blank(row, "reason")
    if size <= rows_bytes:
        return size
    omitted = 0
    while issues and size > rows_bytes:
        dropped = issues.pop()
        size -= _encoded_size(dropped) + (1 if issues else 0)
        if omitted == 0:
            size += _encoded_size({"new_issues_omitted": 1}) - 1
        else:
            size += len(str(omitted + 1)) - len(str(omitted))
        omitted += 1
    if omitted:
        document["new_issues_omitted"] = omitted
    return size
