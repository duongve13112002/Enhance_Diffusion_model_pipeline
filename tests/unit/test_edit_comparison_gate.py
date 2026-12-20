"""Transport-free reviewer doubles never establish a user-image comparison."""

import hashlib
from dataclasses import replace
from pathlib import Path

import pytest

from image_correction.correction_gate import PreEditorStatus
from image_correction.qwen_client import LocalImageAttachment
from image_correction.user_supplied_references import (
    UserSuppliedReference,
    declare_user_references,
)
from image_correction.vlm_prompts import ImageManifestEntry
from tests.unit.generation_acceptance_doubles import png_bytes
from tests.unit.test_correction_gate import ScriptedAuditor, _coordinator, _gate_invocation


@pytest.mark.asyncio
@pytest.mark.parametrize("recommendation", ["no_op", "edit"])
async def test_comparison_requires_receipt_for_both_actions(
    tmp_path: Path, recommendation: str
) -> None:
    gate = _gate_invocation(tmp_path)
    image = png_bytes("gold", (8, 8))
    sample = UserSuppliedReference(hashlib.sha256(image).hexdigest(), "image/png", "cat", image)
    path = tmp_path / "sample.png"
    path.write_bytes(image)
    attachment = LocalImageAttachment(
        ImageManifestEntry(
            label=f"REFERENCE:{sample.reference_id}",
            image_id=sample.image_id,
            sha256=sample.sha256,
            width=8,
            height=8,
        ),
        path,
    )
    request = gate.request.model_copy(
        update={"upstream_metadata": declare_user_references((sample,))}
    )
    audit = replace(
        gate.audit,
        request=request,
        user_reference_images=(attachment,),
        user_reference_subjects={sample.reference_id: sample.subject},
    )
    assert audit.has_reference_images and not audit.reference_images
    assert audit.images == (audit.source_image, attachment)
    auditor = ScriptedAuditor(mode=recommendation)
    outcome = await _coordinator(auditor).run(replace(gate, request=request, audit=audit))
    assert auditor.calls == 1
    assert outcome.status is PreEditorStatus.NEEDS_REVIEW
    assert outcome.reason_codes == ("audit_comparison_binding_mismatch",)
    assert outcome.review_bundle is None
