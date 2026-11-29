"""Labelled planner fixture for the generation retrieval tests."""

from collections.abc import Sequence
from typing import Any

from image_correction.prompts import PromptEnvelope, PromptFormat, PromptRole, build_prompt_envelope
from image_correction.requirement_ledger import (
    CoverageVerdict,
    ExtractionMethod,
    LedgerStatus,
    RequirementLedger,
    RequirementPlannerPayload,
    ledger_from_planner_payload,
    planner_segments,
)
from tests.support.generation_polarity import carry, with_fields
from tests.support.planner_payload import current_planner_reply

Item = tuple[str, str, Sequence[int] | None]


def prose_ledger(
    text: str,
    items: Sequence[Item],
    *,
    prompt_id: str = "original-prompt",
    negation_quotes: dict[int, str] | None = None,
    negative_items: dict[int, str] | None = None,
    negative_targets: dict[int, int | str] | None = None,
    require_trusted: bool = True,
) -> tuple[PromptEnvelope, RequirementLedger]:
    """Labelled planner double: an explicit payload bound by the real ledger code.

    Each item is (kind, verbatim excerpt, reply-local dependency indexes or None). Without
    ``negative_targets`` the payload is the legacy v3 shape; with it the payload is projected to
    v4 and each entry maps a negative item index to its declared scope: the excluded entity's
    item index, ``"predicate"`` or ``"text"``.
    """

    envelope = build_prompt_envelope(
        prompt_id=prompt_id,
        role=PromptRole.ORIGINAL,
        raw_content=text,
        declared_format=PromptFormat.NATURAL_LANGUAGE,
    )
    segments = planner_segments(envelope)
    requirements: list[dict[str, Any]] = []
    for index, (kind, excerpt, depends_on) in enumerate(items):
        segment = next(item.index for item in segments if excerpt in item.text)
        entry: dict[str, Any] = {"segment": segment, "kind": kind, "excerpt": excerpt}
        if kind in {"entity", "global"}:
            assert not depends_on, "a fixture root item cannot declare participants"
        elif depends_on is not None:
            entry["depends_on"] = list(depends_on)
        if negative_items is not None and index in negative_items:
            entry.update(polarity="negative", negation_quote=negative_items[index])
        if negative_targets is not None and index in negative_targets:
            entry["negative_target"] = negative_targets[index]
        requirements.append(entry)
    body = {
        "contract_version": "3",
        "coverage_complete": True,
        "requirements": with_fields(requirements, negation_quotes=negation_quotes),
    }
    payload = RequirementPlannerPayload.model_validate(
        current_planner_reply(body) if negative_targets is not None else body
    )
    ledger = ledger_from_planner_payload(
        edit_instruction=False,
        original=envelope,
        enhanced=None,
        payload=payload,
        extraction_method=ExtractionMethod.LOCAL,
        provider_id="planner-double",
        attempts=(),
        # Test-only: the model explicitly declares atomicity and coverage for these excerpts.
        order_verdicts=None,
    )
    if require_trusted:
        # ``require_trusted=False`` lets a test inspect a legacy untyped-negative ledger, which the
        # runtime sends to review.
        assert ledger.status is LedgerStatus.COMPLETE
        assert ledger.coverage_verdict is CoverageVerdict.TRUSTED, ledger.diagnostics
    # The double's reply also carries the model-stated polarity, checked into the ledger's record.
    return envelope, carry(ledger, payload, envelope)
