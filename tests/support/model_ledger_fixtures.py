"""Execute explicitly annotated model fixture data; never interpret natural-language prose.

Each annotation's key is a RequirementKind wire value supplied by the test author.
Affirmative dependent annotations declare no participant. Explicit negative tags
declare an indexed exclusion of the entity named by the tag.
"""

from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any

from image_correction.audit_plan import RequirementKind
from image_correction.prompts import PromptEnvelope, TagToken
from image_correction.requirement_ledger import (
    CoverageVerdict,
    ExtractionMethod,
    LedgerStatus,
    RequirementLedger,
    RequirementPlannerPayload,
    ledger_from_planner_payload,
)


@dataclass(frozen=True)
class PlanEditDouble:
    """Edit bindings consumed by plan reconciliation tests."""

    requirement_ids: Sequence[str]
    replacement_source_id: str | None = None


def audit_proposal_row(
    *, requirement: str, instruction: str, action: str, target: str
) -> dict[str, str]:
    """Build an observation-first proposal row with no typed target binding."""
    return {
        "requirement": requirement,
        "instruction": instruction,
        "action": action,
        "target": target,
    }


def declare_all_visual_carriers(entries: Sequence[dict[str, Any]]) -> list[dict[str, Any]]:
    """Synthetic wire data: declare every retained row a carrier of each command.

    This fixture convention reads no prose and claims no semantic accuracy. Tests of
    a specific coverage graph supply covered_by explicitly, including [] or omission
    via direct payload validation when testing missing evidence.
    """
    visual = [
        index
        for index, entry in enumerate(entries)
        if not (entry["kind"] == "event" and entry.get("requested_edit", False))
    ]
    return [
        {"covered_by": visual, **entry}
        if entry["kind"] == "event" and entry.get("requested_edit", False)
        else entry
        for entry in entries
    ]


def annotated_model_ledger(envelope: PromptEnvelope, enhanced: PromptEnvelope | None = None):
    entries = []
    for index, token in enumerate(envelope.parsed_content):
        if not isinstance(token, TagToken):
            raise ValueError("fixture requires explicit wire-kind annotations")
        wire_kind, separator, quote = token.value.partition(":")
        if not separator:
            raise ValueError("fixture is missing its model-kind annotation")
        kind = RequirementKind(wire_kind.strip())
        excerpt = quote.strip()
        binding: dict[str, Any] = {}
        if kind is RequirementKind.NEGATIVE:
            target = len(entries)
            entries.append({"segment": index, "kind": "entity", "excerpt": excerpt, "atomic": True})
            binding = {"depends_on": [target], "negative_target": target}
        elif kind not in {RequirementKind.ENTITY, RequirementKind.GLOBAL}:
            binding = {"depends_on": [], "negative_target": "none"}
        entries.append(
            {
                "segment": index,
                "kind": kind.value,
                "excerpt": excerpt,
                "atomic": True,
                **binding,
            }
        )
    return ledger_from_planner_payload(
        original=envelope,
        enhanced=enhanced,
        payload=RequirementPlannerPayload.model_validate(
            {
                "contract_version": "4",
                "coverage_complete": True,
                "requirements": entries,
            }
        ),
        extraction_method=ExtractionMethod.LOCAL,
        provider_id="fixture_model",
        attempts=(),
        edit_instruction=False,
        order_verdicts=None,
    )


def declare_standalone_exclusions(ledger: RequirementLedger) -> RequirementLedger:
    """Use explicitly annotated exclusions as application-authored test data."""
    stored = ledger.model_dump(mode="python")
    for row in stored["requirements"]:
        if row["kind"] is RequirementKind.NEGATIVE:
            row["source"].update(extraction_method=ExtractionMethod.STRUCTURED, provider_id=None)
    if (
        ledger.status is LedgerStatus.COMPLETE
        and ledger.model_coverage_complete is True
        and ledger.has_untyped_model_negative
    ):
        stored["coverage_verdict"] = CoverageVerdict.TRUSTED
    return RequirementLedger.model_validate(stored)
