"""Direct sample edits bind current verifier destination, semantic roles and authority."""

from __future__ import annotations

import json
from dataclasses import replace

import pytest

from image_correction.generation_acceptance import attested_violation_rows
from image_correction.generation_pipeline import PlanOutcome, StageContext
from image_correction.generation_pipeline_runtime import _edit_comparisons
from image_correction.generation_request_images import user_reference_subject
from image_correction.generation_verifier_route import LocalGenerationVerifierSource
from image_correction.visual_composition import _reference_role
from tests.unit.generation_acceptance_doubles import (
    DIFFERENT,
    LISTED_GATE,
    ScriptedTransport,
    real_verifier,
)
from tests.unit.test_edit_comparison import _ledger, _request
from tests.unit.test_generation_pipeline_runtime import stages
from tests.unit.test_support_assembly import _request as support_request
from tests.unit.test_user_supplied_references import MULTIPLE, assemble, user_reference

PROMPT = "Change the case using the fabric sample for its body and the trim sample for its rim."


def _labelled(ctx: StageContext, labels: tuple[str, ...]) -> StageContext:
    declared = tuple(
        replace(item, label=label)
        for item, label in zip(ctx.submission.user_references or (), labels, strict=True)
    )
    samples = tuple(
        replace(item, subject=user_reference_subject(label)[0])
        for item, label in zip(ctx.user_references, labels, strict=True)
    )
    return replace(
        ctx,
        user_references=samples,
        submission=replace(
            ctx.submission,
            requested=replace(ctx.submission.requested, user_references=declared),
            user_references=declared,
        ),
    )


@pytest.mark.parametrize(
    "destination,cloud,granted,visible",
    [
        ("local", True, False, True),
        ("local", False, False, True),
        ("claude", True, True, True),
        ("claude", True, False, False),
        ("gemini", False, False, False),
        ("unknown", True, True, False),
        # An unscoped custom client keeps the ambient grant conservative: no per-sample grant.
        (None, True, False, False),
        (None, True, True, True),
    ],
)
def test_only_the_current_destination_controls_comparisons(
    destination: str | None, cloud: bool, granted: bool, visible: bool
) -> None:
    ctx, candidate = _request(PROMPT, ("red", "gold"), cloud=cloud, opt_in=granted)
    refs = _edit_comparisons(
        ctx,
        _ledger(PROMPT, "case", "attribute"),
        (candidate,),
        96 * 64,
        verifier_provider_id=destination,
    )
    assert len(refs) == (2 if visible else 0)


@pytest.mark.asyncio
async def test_labels_change_the_local_verifier_evidence_and_limit_violation_authority() -> None:
    # The planner can use the cloud. No grant was supplied to send these samples remotely.
    original, candidate = _request(PROMPT, ("red", "gold"), cloud=True)
    ledger = _ledger(PROMPT, "case", "attribute")
    plan = PlanOutcome(ledger, None, "claude", "planner-double")
    transport = ScriptedTransport({"r1": DIFFERENT})
    source = LocalGenerationVerifierSource(
        real_verifier(transport),
        provider_id="local",
        model_id="qwen-model",
        attesting_providers=("local",),
    )
    verdicts = []
    labels = ("fabric sample", "trim sample")
    for roles in (labels, labels[::-1]):
        ctx = _labelled(original, roles)
        built, _, _ = stages(verifier_source=source, count_gate=LISTED_GATE)
        result = await built.accept(
            ctx, plan, candidates=(candidate,), references=(), cap_reasons=()
        )
        images = transport.calls[-1].images
        assert [item.sha256 for item in images[1:]] == [
            ref.sha256 for ref in original.user_references
        ]
        for image, role in zip(images[1:], roles, strict=True):
            assert role in (image.role_description or "")
        assert result.best.verifier_listed
        assert attested_violation_rows(result.best, ledger, required_samples=ctx.user_references)
        verdicts.append(result.best)
    first, second = verdicts
    assert first.comparison_roster_sha256 != second.comparison_roster_sha256
    assert not attested_violation_rows(first, ledger, required_samples=ctx.user_references)
    assert not attested_violation_rows(second, ledger, required_samples=ctx.user_references[::-1])

    # A single verifier without a per-job source still binds its own current destination
    # (``local`` here): the canvas and the declared samples reach it, so its finding carries
    # sample authority. A destination that cannot be bound is refused before any call is made.
    single = ScriptedTransport({"r1": DIFFERENT})
    stages_single, _, _ = stages(transport=single, count_gate=LISTED_GATE)
    result = await stages_single.accept(
        ctx, plan, candidates=(candidate,), references=(), cap_reasons=()
    )
    assert len(single.calls[0].images) == 1 + len(ctx.user_references)
    assert [item.sha256 for item in single.calls[0].images[1:]] == [
        ref.sha256 for ref in original.user_references
    ]
    assert attested_violation_rows(result.best, ledger)
    assert attested_violation_rows(result.best, ledger, required_samples=ctx.user_references)


def test_post_edit_verification_binds_user_labels_to_the_existing_image_order() -> None:
    roles = ("fabric sample", "trim sample")
    descriptions = []
    digests = []
    for order in (roles, roles[::-1]):
        samples = tuple(user_reference(i, label) for i, label in enumerate(order, start=1))
        support = replace(support_request(capabilities=MULTIPLE), user_references=samples)
        request = assemble(support).edit_request
        assert request is not None
        payloads = [json.loads(_reference_role(ref)) for ref in request.references]
        assert tuple(role["user_label_data_only"] for role in payloads) == order
        assert all(not role["allowed_transfers"] for role in payloads)
        descriptions.append(payloads)
        digests.append([ref.image.descriptor.sha256 for ref in request.references])
    assert digests[0] == digests[1] and descriptions[0] != descriptions[1]


def test_unusable_label_is_neutral_in_comparison_data() -> None:
    ctx, candidate = _request(PROMPT, ("red",))
    ctx = _labelled(ctx, ("image 2",))
    refs = _edit_comparisons(
        ctx,
        _ledger(PROMPT, "case", "attribute"),
        (candidate,),
        96 * 64,
        verifier_provider_id="local",
    )
    assert user_reference_subject(None)[0] in refs[0].role_description
    assert "image 2" not in refs[0].role_description
