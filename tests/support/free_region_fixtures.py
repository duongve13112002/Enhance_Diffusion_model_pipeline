"""Synthetic planner fixtures for the X01 placement regression."""

from __future__ import annotations

from typing import Any

from image_correction.contracts import PlannerWireRevision
from image_correction.language_fields import attach_language_record
from image_correction.requirement_ledger import (
    ExtractionMethod,
    RequirementLedger,
    analyse_planner_reply,
    decode_planner_reply,
    ledger_from_planner_payload,
)
from image_correction.vlm_prompts import ImageManifestEntry
from tests.support.planner_payload import prompt_envelope

ORIGINAL = prompt_envelope("Add a bowl on the empty right area.")
SOURCE = ImageManifestEntry("SOURCE", "source", "f" * 64, 1000, 1000)
ANCHOR_BOX = [560, 450, 960, 900]


def planner_payload(
    wire: PlannerWireRevision = "v15",
    role: str | None = "free_region",
    *,
    relation_change_kind: str = "layout",
) -> dict[str, Any]:
    rows = [
        {"kind": "entity", "change_kind": "object_add", "excerpt": "bowl"},
        {
            "kind": "relation",
            "change_kind": relation_change_kind,
            "excerpt": "on the empty right area",
            "depends_on": [0, 2],
            "negative_target": "none",
            "requested_edit": False,
            "relation_type": "on",
            "relation_anchor": 2,
        },
        {"kind": "entity", "change_kind": "layout", "excerpt": "empty right area"},
    ]
    if role is not None:
        rows[1]["relation_anchor_role"] = role
    non_visual = [{"segment": 0, "excerpt": "Add a"}]
    for row in rows:
        row.update(segment=0, atomic=True, polarity="affirmative")
    if wire == "v16":
        for row, row_role in zip(rows, ("final", "final", "retained"), strict=True):
            row.update(role=row_role, left_context="", right_context="")
        non_visual[0].update(left_context="", right_context="")
    return {
        "contract_version": "6" if wire == "v16" else "5",
        "stage": "requirement_planning",
        "requirements": rows,
        "non_visual": non_visual,
        "coverage_complete": True,
        "source_selectors": [],
    }


def placed_ledger(
    role: str | None = "free_region", *, relation_change_kind: str = "layout"
) -> RequirementLedger:
    payload = decode_planner_reply(
        planner_payload(role=role, relation_change_kind=relation_change_kind),
        "v15",
        anchor_roles=role is not None,
    )
    analysis = analyse_planner_reply(ORIGINAL, payload, edit_instruction=True)
    ledger = ledger_from_planner_payload(
        original=ORIGINAL,
        enhanced=None,
        payload=payload,
        extraction_method=ExtractionMethod.LOCAL,
        provider_id="offline-fixture",
        attempts=(),
        order_verdicts=None,
        edit_instruction=True,
        analysis=analysis,
    )
    return attach_language_record(
        ledger, payload, ORIGINAL, max_quote_characters=256, source_spans=analysis.source_spans
    )
