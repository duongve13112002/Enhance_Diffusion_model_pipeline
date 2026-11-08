"""Execute explicitly annotated model fixture data; never interpret natural-language prose.

Each annotation's key is a RequirementKind wire value supplied by the test author.
The fixture serves that declaration as a model reply. Unknown keys are errors, not
synonyms, and dependent annotations declare no participant unless supplied separately.
This is synthetic model evidence only.
"""

from collections.abc import Sequence
from typing import Any

from image_correction.audit_plan import RequirementKind
from image_correction.prompts import PromptEnvelope, TagToken
from image_correction.requirement_ledger import (
    ExtractionMethod,
    RequirementPlannerPayload,
    ledger_from_planner_payload,
)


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
        entries.append(
            {
                "segment": index,
                "kind": kind.value,
                "excerpt": quote.strip(),
                "atomic": True,
                **(
                    {"depends_on": []}
                    if kind not in {RequirementKind.ENTITY, RequirementKind.GLOBAL}
                    else {}
                ),
            }
        )
    return ledger_from_planner_payload(
        original=envelope,
        enhanced=enhanced,
        payload=RequirementPlannerPayload.model_validate(
            {
                "contract_version": "3",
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
