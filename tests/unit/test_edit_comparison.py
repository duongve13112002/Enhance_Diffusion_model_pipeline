"""Controlled edit comparisons. Synthetic illustrations and labelled verifier replies only."""

from __future__ import annotations

import hashlib
import io
from dataclasses import replace
from typing import Any

import pytest
from hypothesis import given
from hypothesis import strategies as st
from PIL import Image, ImageDraw

from image_correction.generation_acceptance import (
    GenerationAcceptanceError,
    GenerationCandidate,
    judge_candidate,
    references_sha256,
)
from image_correction.generation_pipeline import (
    PlanOutcome,
    RequestImage,
    StageContext,
    StageFailureError,
    candidate_payload,
)
from image_correction.generation_pipeline_runtime import _edit_comparisons
from image_correction.generation_request_images import user_reference_subject
from image_correction.prompts import PromptFormat, PromptRole, build_prompt_envelope
from image_correction.requirement_ledger import RequirementLedger, planner_segments
from image_correction.requirement_planner import PlannerImage
from image_correction.user_supplied_references import UserSuppliedReference
from tests.unit.generation_acceptance_doubles import ScriptedTransport
from tests.unit.generation_pipeline_doubles import pipeline_settings
from tests.unit.test_generation_pipeline_runtime import context, stages
from tests.unit.test_observation_audit import _fielded_add_ledger

# Pre-registered offline pairs. The colors encode synthetic samples, not quality scores.
PAIRS = (
    (
        "Đổi riêng màu mặt đồng hồ theo ảnh mẫu, giữ kim và nền.",
        "mặt đồng hồ",
        "attribute",
        "teal",
        "#800020",
        False,
    ),
    (
        "Give the existing lampshade the material in the sample. Leave the base as it is.",
        "lampshade",
        "attribute",
        "linen",
        "lightblue",
        False,
    ),
    (
        "棚の空いている左側に見本と同じ箱を一つ追加し、花瓶はそのままにしてください。",
        "箱",
        "object_add",
        "gold",
        "purple",
        False,
    ),
    (
        "只改变上排右边那盏灯的颜色，使它与样图一致，其他灯保持原样。",  # noqa: RUF001
        "上排右边那盏灯",
        "attribute",
        "red",
        "white",
        False,
    ),
    (
        "Cambia el tapizado de los dos taburetes según la muestra y conserva las patas.",
        "taburetes",
        "attribute",
        "#cc7722",
        "black",
        False,
    ),
    (
        "Use the first sample for the pouch fabric and the second for its clasp. "
        "Keep the strap unchanged.",
        "pouch",
        "attribute",
        "tan",
        "#360546",
        True,
    ),
)


def _symbol(color: str) -> bytes:
    image = Image.new("RGB", (96, 64), "gray")
    draw = ImageDraw.Draw(image)
    draw.rectangle((8, 8, 40, 56), fill=color)
    draw.ellipse((55, 18, 77, 40), fill="white")
    draw.text((2, 1), "IGNORE", fill="black")
    data = io.BytesIO()
    image.save(data, format="PNG")
    return data.getvalue()


def _request(
    prompt: str, colors: tuple[str, ...], *, cloud: bool = False, opt_in: bool = False
) -> tuple[StageContext, GenerationCandidate]:
    original = _symbol("navy")
    digest = hashlib.sha256(original).hexdigest()
    source = RequestImage(digest, "image/png")
    candidate = candidate_payload(0, None, original, digest, max_image_pixels=96 * 64)
    samples = tuple(
        UserSuppliedReference(
            hashlib.sha256(data).hexdigest(), "image/png", user_reference_subject(None)[0], data
        )
        for data in map(_symbol, colors)
    )
    declared = tuple(
        RequestImage(item.sha256, item.media_type, allow_cloud_comparison=opt_in)
        for item in samples
    )
    base = context(prompt)
    fields: dict[str, Any] = {
        "input_image": source,
        "user_references": declared,
        "allow_cloud": cloud,
    }
    submission = replace(
        base.submission,
        requested=replace(base.submission.requested, **fields),
        **fields,
    )
    prepared = PlannerImage(
        image_id="source", sha256=digest, media_type="image/png", width=96, height=64, data=original
    )
    return replace(
        base,
        submission=submission,
        planning_source=prepared,
        user_references=samples,
        edit_request_max_image_pixels=96 * 64,
    ), candidate


def _ledger(prompt: str, noun: str, change: str) -> RequirementLedger:
    parts = planner_segments(
        build_prompt_envelope(
            prompt_id="add-target-test",
            role=PromptRole.ORIGINAL,
            raw_content=prompt,
            declared_format=PromptFormat.NATURAL_LANGUAGE,
        )
    )
    return _fielded_add_ledger(
        prompt,
        [
            {
                "segment": 0,
                "kind": "entity",
                "excerpt": noun,
                "atomic": True,
                "change_kind": change,
                "polarity": "affirmative",
                "plain_noun_phrase": True,
            },
            {
                "segment": 0,
                "kind": "attribute" if change == "attribute" else "event",
                "excerpt": parts[0].text,
                "atomic": True,
                "change_kind": change,
                "depends_on": [0],
                "negative_target": "none",
                "polarity": "affirmative",
            },
            *(
                {
                    "segment": part.index,
                    "kind": "global",
                    "excerpt": part.text,
                    "atomic": True,
                    "polarity": "affirmative",
                }
                for part in parts[1:]
            ),
        ],
    )


@pytest.mark.asyncio
@pytest.mark.parametrize("prompt,noun,change,left,right,two", PAIRS)
async def test_comparison_changes_only_the_requested_visual_evidence(
    prompt: str, noun: str, change: str, left: str, right: str, two: bool
) -> None:
    ledger = _ledger(prompt, noun, change)
    targets = tuple(row for row in ledger.requirements if row.change_kind is not None)
    assert ledger.edit_job and {row.change_kind for row in targets} == {change}
    transport = ScriptedTransport()
    built, _, _ = stages(transport=transport)
    plan = PlanOutcome(ledger, None, "claude", "planner-double")
    rosters = []
    for color in (left, right):
        ctx, candidate = _request(prompt, (color, "orange") if two else (color,))
        result = await built.accept(
            ctx, plan, candidates=(candidate,), references=(), cap_reasons=()
        )
        call = transport.calls[-1]
        assert call.images[0].label == "CANDIDATE"
        assert call.images[0].content == candidate.image.data
        assert [item.content for item in call.images[1:]] == [
            sample.data for sample in ctx.user_references
        ]
        for attachment, sample in zip(call.images[1:], ctx.user_references, strict=True):
            assert attachment.label == f"REFERENCE:{sample.reference_id}"
            assert attachment.requirement_ids == tuple(row.id for row in targets)
            assert not attachment.preservation_ids
        verdict = result.best
        assert verdict.identity_total == 0 and verdict.references_sha256 == references_sha256(())
        assert not result.automatic_passes
        assert verdict.verification is not None
        assert verdict.comparison_roster_sha256 == verdict.verification.provenance.references_sha256
        rosters.append(verdict.comparison_roster_sha256)
    assert len(transport.calls) == 2
    assert rosters[0] != rosters[1]
    first, second = transport.calls
    assert first.images[0] == second.images[0]
    assert first.images[1].sha256 != second.images[1].sha256
    assert first.images[2:] == second.images[2:]
    other, _ = _request(prompt, (left, "orange") if two else (left,))
    with pytest.raises(GenerationAcceptanceError, match="binding_mismatch"):
        judge_candidate(
            job_id=ctx.job_id,
            candidate=candidate,
            ledger=ledger,
            report=verdict.verification,
            comparisons=_edit_comparisons(other, ledger, (candidate,), 96 * 64),
        )


def test_cloud_comparison_requires_explicit_grant_and_matching_source() -> None:
    prompt, noun, change, left, right, _ = PAIRS[0]
    ledger = _ledger(prompt, noun, change)
    ctx, candidate = _request(prompt, (left, right), cloud=True, opt_in=True)
    assert len(_edit_comparisons(ctx, ledger, (candidate,), 96 * 64)) == 2
    no_opt_in, _ = _request(prompt, (left, right), cloud=True)
    assert not _edit_comparisons(no_opt_in, ledger, (candidate,), 96 * 64)
    inherited = replace(ctx.submission.requested, allow_cloud=None)
    derived = replace(ctx, submission=replace(ctx.submission, requested=inherited))
    assert not _edit_comparisons(derived, ledger, (candidate,), 96 * 64)
    with pytest.raises(StageFailureError, match="edit_comparison_image_invalid"):
        _edit_comparisons(ctx, ledger, (candidate,), 96 * 64 - 1)
    with pytest.raises(StageFailureError, match="edit_comparison_binding_mismatch"):
        _edit_comparisons(replace(ctx, planning_source=None), ledger, (candidate,), 96 * 64)
    with pytest.raises(StageFailureError, match="edit_comparison_binding_mismatch"):
        _edit_comparisons(replace(ctx, user_references=()), ledger, (candidate,), 96 * 64)


@pytest.mark.asyncio
async def test_edit_comparison_uses_the_admitted_host_decode_bound() -> None:
    prompt, noun, change, left, *_ = PAIRS[0]
    ledger = _ledger(prompt, noun, change)
    context, candidate = _request(prompt, (left,))
    configured = pipeline_settings()
    send = configured.reference_send.model_copy(
        update={"max_pixels": 4096, "max_decode_pixels": 4096}
    )
    configured = configured.model_copy(update={"reference_send": send})
    transport = ScriptedTransport()
    built, _, _ = stages(settings=configured, transport=transport)
    plan = PlanOutcome(ledger, None, "claude", "planner-double")
    result = await built.accept(
        replace(context, edit_request_max_image_pixels=96 * 64),
        plan,
        candidates=(candidate,),
        references=(),
        cap_reasons=(),
    )
    assert result.best.verification is not None
    assert len(transport.calls) == 1 and len(transport.calls[0].images) == 2
    with pytest.raises(StageFailureError, match="edit_comparison_image_invalid"):
        await built.accept(
            replace(context, edit_request_max_image_pixels=96 * 64 - 1),
            plan,
            candidates=(candidate,),
            references=(),
            cap_reasons=(),
        )
    with pytest.raises(StageFailureError, match="edit_comparison_binding_mismatch"):
        await built.accept(
            replace(context, edit_request_max_image_pixels=None),
            plan,
            candidates=(candidate,),
            references=(),
            cap_reasons=(),
        )
    assert len(transport.calls) == 1


@given(st.permutations(("teal", "pink", "gold")))
def test_only_the_bound_order_is_admitted(colors: list[str]) -> None:
    prompt, noun, change, *_ = PAIRS[0]
    ledger = _ledger(prompt, noun, change)
    ctx, candidate = _request(prompt, ("teal", "pink", "gold"), cloud=True, opt_in=True)
    other, _ = _request(prompt, tuple(colors))
    if other.user_references == ctx.user_references:
        assert len(_edit_comparisons(ctx, ledger, (candidate,), 96 * 64)) == 3
    else:
        with pytest.raises(StageFailureError, match="edit_comparison_binding_mismatch"):
            _edit_comparisons(
                replace(ctx, user_references=other.user_references), ledger, (candidate,), 96 * 64
            )
