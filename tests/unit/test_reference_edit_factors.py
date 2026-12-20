"""Factorial CPU control with labelled model outputs, not an estimate of live model quality."""

import hashlib

from image_correction.audit_plan import RequirementKind, RequirementStatus
from image_correction.observation_audit import (
    AuditComparisonReference,
    ObservationType,
    ObservationVerdict,
    render_edit_prompt,
)
from image_correction.vlm_prompts import ImageManifestEntry
from tests.support.planner_payload import model_item, model_ledger
from tests.unit.test_edit_comparison import _symbol
from tests.unit.test_observation_audit import policy


def test_ledger_operation_and_visual_access_are_independent_factors() -> None:
    # Hold the instruction, canvas, policy and observed defect fixed. The two labelled
    # planner outputs reproduce a new object vs a retained object, not a model prediction.
    prompt = "Match the seat fabric to the sample"
    source = ImageManifestEntry(
        label="SOURCE",
        image_id="canvas",
        width=96,
        height=64,
        sha256=hashlib.sha256(_symbol("navy")).hexdigest(),
    )
    sample = AuditComparisonReference(
        image=ImageManifestEntry(
            label="REFERENCE:sample",
            image_id="sample",
            width=96,
            height=64,
            sha256=hashlib.sha256(_symbol("gold")).hexdigest(),
        ),
        subject="fabric",
    )
    for edit in (False, True):
        operation = "attribute" if edit else "object_add"
        ledger = model_ledger(
            prompt,
            [
                model_item(prompt, "seat", "entity", change_kind=operation),
                model_item(
                    prompt,
                    "fabric to the sample",
                    "attribute",
                    change_kind=operation,
                    depends_on=[0],
                ),
            ],
            edit_instruction=edit,
        )
        target = next(
            i for i, row in enumerate(ledger.requirements) if row.kind is RequirementKind.ATTRIBUTE
        )
        verdicts = tuple(
            ObservationVerdict(
                RequirementStatus.VIOLATED if i == target else RequirementStatus.SATISFIED,
                ObservationType.VISIBLE,
                "Controlled visible source observation.",
            )
            for i in range(len(ledger.requirements))
        )
        for visible in (False, True):
            rendered, schema = render_edit_prompt(
                ledger=ledger,
                verdicts=verdicts,
                violated_indices=(target,),
                original_prompt=prompt,
                policy=policy(),
                source=source,
                comparisons=(sample,) if visible else (),
            )
            actions = schema["properties"][f"r{target}"]["properties"]["action"]["enum"]
            assert ("existing_object:attribute" in actions) is edit
            assert rendered.images == ((source, sample.image) if visible else (source,))
            # Neither factor by itself makes both comparison and in-place editing possible.
            assert (
                ("existing_object:attribute" in actions) and sample.image in rendered.images
            ) == (edit and visible)
