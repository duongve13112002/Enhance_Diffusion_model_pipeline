"""T-LANG-MODEL-FIRST B7: reader 2 of a model-stated image number at the two served call sites.

Real coordinator and real pipeline stage; the planner, auditor and judge are labelled doubles (the
model's answers are the one thing a test must choose). Fail-closed invariants: a number reader 1
missed goes to review before any audit or retrieval call; equal sets pass; ``unknown``, a failed
call and a missing reader go to review; one call per request on the final ledger.
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any, ClassVar

import pytest

from image_correction.audit_service import UNGATED_CHANGE_KINDS, AuditInvocation
from image_correction.auto_reference_negation_judge import NegationJudgeReply
from image_correction.config import ImageReaderSettings
from image_correction.contracts import CorrectionPolicy, CorrectionRequest, ImageSize
from image_correction.correction_gate import (
    CorrectionGateInvocation,
    PreEditorStatus,
    RequirementAuditCoordinator,
)
from image_correction.image_references import (
    IMAGE_READER_MISMATCH,
    IMAGE_READER_UNAVAILABLE,
    IMAGE_READER_UNKNOWN,
)
from image_correction.prompts import PromptFormat, PromptRole, build_prompt_envelope
from image_correction.qwen_client import LocalImageAttachment
from image_correction.reader_judges import READER_REQUEST_ALLOW_CLOUD
from image_correction.requirement_ledger import (
    LanguageImageRecord,
    LanguageItemRecord,
    build_structured_requirement_ledger,
)
from image_correction.requirement_planner import (
    PlannerImage,
    PlannerServiceDecision,
    RequirementPlannerService,
    RequirementPlanningInvocation,
    RequirementPlanningResult,
)
from image_correction.vlm_prompts import ImageManifestEntry
from tests.config_factories import make_requirement_planner_service
from tests.unit.test_correction_gate import (
    PROMPT,
    SOURCE,
    SOURCE_SHA,
    ScriptedAuditor,
    UnusedQwenProvider,
)
from tests.unit.test_language_fields_image_carrier import BASE_LEDGER

# The ``reader_judges.reader_identity_record`` of the labelled judge double.
IDENTITY = {
    "provider_id": "local",
    "model_id": "judge",
    "relation": "same_model",
    "same_model": True,
    "require_different_model": False,
}


def settings(mode: str = "judge", *, max_calls: int = 1, timeout: float = 6.0) -> Any:
    return ImageReaderSettings(
        mode=mode,  # type: ignore[arg-type]
        provider_id="local",
        role="audit",
        require_different_model=False,
        timeout_seconds=timeout,
        max_calls=max_calls,
    )


class Judge:
    """Labelled double of the judge: one scripted verdict per image-number question."""

    def __init__(self, affirmed: tuple[int, ...] = (), *, unknown: tuple[int, ...] = ()) -> None:
        self.affirmed, self.unknown = affirmed, unknown
        self.calls: list[dict[str, Any]] = []
        self.events: list[str] | None = None

    def __call__(self, *, user_text: str, timeout_seconds: float, **_: Any) -> NegationJudgeReply:
        payload = json.loads(user_text)
        self.calls.append(
            {
                "numbers": [item["object"] for item in payload["keywords"]],
                "timeout": timeout_seconds,
                "request_veto": READER_REQUEST_ALLOW_CLOUD.get(),
            }
        )
        if self.events is not None:
            self.events.append("read")

        def verdict(requirement_id: str) -> str:
            number = int(requirement_id.rsplit("-", 1)[1])
            return (
                "unknown"
                if number in self.unknown
                else "affirmed"
                if number in self.affirmed
                else "negated"
            )

        content = json.dumps(
            {
                "request_sha256": payload["request_sha256"],
                "verdicts": [
                    {
                        "keyword_id": item["keyword_id"],
                        "verdict": verdict(item["requirement_id"]),
                        "reason": "r",
                    }
                    for item in payload["keywords"]
                ],
            }
        )
        return NegationJudgeReply(
            content=content, sha256=hashlib.sha256(content.encode()).hexdigest(), model="judge"
        )


class StatingPlanner(RequirementPlannerService):
    """Labelled double of the VLM planner: a structured ledger that states ``stated`` numbers."""

    stated: ClassVar[tuple[int, ...]] = ()
    attempts: ClassVar[int] = 1
    events: ClassVar[list[str] | None] = None

    async def plan(self, invocation: RequirementPlanningInvocation) -> RequirementPlanningResult:
        for _ in range(type(self).attempts):
            # A planner repair is more than one attempt inside this one call.
            ledger = build_structured_requirement_ledger(
                invocation.original_prompt, max_atomic_excerpt_units=4
            )
        record = BASE_LEDGER.language_fields
        assert record is not None
        items = tuple(
            LanguageItemRecord(
                item=index,
                segment=0,
                status="ok",
                image_index=LanguageImageRecord(index=number, start=0, end=3),
            )
            for index, number in enumerate(type(self).stated)
        )
        if items:
            ledger = ledger.model_copy(
                update={"language_fields": record.model_copy(update={"items": items, "shapes": ()})}
            )
        if type(self).events is not None:
            type(self).events.append("plan")
        return RequirementPlanningResult(
            ledger=ledger, decision=PlannerServiceDecision.COMPLETE, fallback_used=False
        )


def gate(
    *,
    stated: tuple[int, ...] = (),
    judge: Judge | None = None,
    reader_settings: Any = None,
    attempts: int = 1,
    events: list[str] | None = None,
) -> tuple[RequirementAuditCoordinator, ScriptedAuditor]:
    auditor = ScriptedAuditor(mode="edit")
    planner = make_requirement_planner_service(
        type(
            "ScriptedStatingPlanner",
            (StatingPlanner,),
            {"stated": stated, "attempts": attempts, "events": events},
        ),
        qwen=UnusedQwenProvider(),
        include_source_image=False,
        max_atomic_excerpt_units=4,
        min_blocking_uncovered_run_units=1,
        max_uncovered_unit_fraction=0.34,
        primary_repair_attempts=0,
        max_attempts=4,
    )
    return (
        RequirementAuditCoordinator(
            planner=planner,
            auditor=auditor,
            image_reader=judge,
            image_reader_settings=reader_settings if reader_settings is not None else settings(),
            image_reader_identity=IDENTITY,
        ),
        auditor,
    )


def invocation(tmp_path: Path, *, references: int, allow_cloud: bool = False) -> Any:
    ids = tuple(f"ref-{index}" for index in range(1, references + 1))
    request = CorrectionRequest(
        request_id="gate-job",
        original_prompt=PROMPT,
        enhanced_prompt=None,
        source_image_id="source-1",
        source_sha256=SOURCE_SHA,
        source_size=ImageSize(width=8, height=8),
        user_selections={},
        explicit_reference_ids=ids,
        policy=CorrectionPolicy(
            preservation_mode="pixel_exact", max_extra_vlm_calls=0, allow_cloud=allow_cloud
        ),
        provider_profile_id="test-profile",
        output_dir="runs/gate-job",
        upstream_metadata={"fixture": "gate"},
    )

    def attach(name: str, image_id: str, label: str) -> LocalImageAttachment:
        path = tmp_path / f"{name}.png"
        path.write_bytes(SOURCE)
        return LocalImageAttachment(
            ImageManifestEntry(
                label=label, image_id=image_id, sha256=SOURCE_SHA, width=8, height=8
            ),
            path,
        )

    refs = tuple(attach(item, item, f"REFERENCE:{item}") for item in ids)
    planning = RequirementPlanningInvocation(
        edit_instruction=False,
        request_id=request.request_id,
        allow_cloud=allow_cloud,
        original_prompt=build_prompt_envelope(
            prompt_id="original-prompt",
            role=PromptRole.ORIGINAL,
            raw_content=request.original_prompt,
            declared_format=PromptFormat.TAGS,
        ),
        source_image=PlannerImage(
            image_id="source-1",
            sha256=SOURCE_SHA,
            media_type="image/png",
            width=8,
            height=8,
            data=SOURCE,
        ),
    )
    return CorrectionGateInvocation(
        request=request,
        planning=planning,
        audit=AuditInvocation(
            request=request,
            source_image=attach("source", "source-1", "SOURCE"),
            reference_images=refs,
            reference_requirement_allowlist=dict.fromkeys(ids, ()),
            change_kind_ceiling=UNGATED_CHANGE_KINDS,
        ),
    )


@pytest.mark.asyncio
async def test_a_number_reader_one_missed_stops_the_edit_before_any_audit_call(
    tmp_path: Path,
) -> None:
    judge = Judge(affirmed=(2,))
    coordinator, auditor = gate(judge=judge)
    outcome = await coordinator.run(invocation(tmp_path, references=2))
    assert outcome.status is PreEditorStatus.NEEDS_REVIEW
    assert outcome.reason_codes == (IMAGE_READER_MISMATCH,)
    assert (auditor.calls, len(judge.calls), outcome.review_bundle) == (0, 1, None)
    # The source is image 1 and the two references are images 2 and 3.
    assert judge.calls[0]["numbers"] == ["image number 1", "image number 2", "image number 3"]


@pytest.mark.asyncio
async def test_equal_sets_pass_to_the_audit(tmp_path: Path) -> None:
    judge = Judge(affirmed=(2,))
    coordinator, auditor = gate(stated=(2,), judge=judge)
    outcome = await coordinator.run(invocation(tmp_path, references=3))
    assert IMAGE_READER_MISMATCH not in outcome.reason_codes
    assert (auditor.calls, len(judge.calls)) == (1, 1) and outcome.review_bundle is not None


@pytest.mark.asyncio
async def test_a_request_naming_no_image_passes_with_one_call(tmp_path: Path) -> None:
    judge = Judge()
    coordinator, auditor = gate(judge=judge)
    outcome = await coordinator.run(invocation(tmp_path, references=2))
    assert (auditor.calls, len(judge.calls)) == (1, 1) and outcome.review_bundle is not None


@pytest.mark.asyncio
async def test_unknown_goes_to_review(tmp_path: Path) -> None:
    coordinator, auditor = gate(stated=(2,), judge=Judge(affirmed=(2,), unknown=(1,)))
    outcome = await coordinator.run(invocation(tmp_path, references=2))
    assert (outcome.reason_codes, auditor.calls) == ((IMAGE_READER_UNKNOWN,), 0)


@pytest.mark.asyncio
async def test_a_failed_call_goes_to_review(tmp_path: Path) -> None:
    def broken(**_: Any) -> NegationJudgeReply:
        raise RuntimeError("transport")

    coordinator, auditor = gate(judge=broken)  # type: ignore[arg-type]
    outcome = await coordinator.run(invocation(tmp_path, references=2))
    assert outcome.status is PreEditorStatus.NEEDS_REVIEW and auditor.calls == 0
    assert outcome.reason_codes == ("image_reader_failed",)


@pytest.mark.asyncio
async def test_a_missing_reader_goes_to_review_while_judge_is_configured(tmp_path: Path) -> None:
    coordinator, auditor = gate(judge=None)
    outcome = await coordinator.run(invocation(tmp_path, references=2))
    assert (outcome.reason_codes, auditor.calls) == ((IMAGE_READER_UNAVAILABLE,), 0)


@pytest.mark.asyncio
async def test_off_makes_no_call_and_leaves_no_evidence(tmp_path: Path) -> None:
    judge = Judge(affirmed=(1,))
    coordinator, auditor = gate(judge=judge, reader_settings=settings("off"))
    outcome = await coordinator.run(invocation(tmp_path, references=2))
    assert (auditor.calls, len(judge.calls)) == (1, 0) and outcome.review_bundle is not None
    # Off keeps every old byte: no evidence key on the outcome or the bundle.
    assert outcome.image_reading is None and outcome.review_bundle.image_reading is None
    assert "image_reading" not in outcome.model_dump_json()
    assert "image_reading" not in outcome.review_bundle.model_dump_json()


@pytest.mark.asyncio
async def test_a_source_only_edit_still_has_one_image_a_user_can_number(tmp_path: Path) -> None:
    # No reference at all: the source is image 1, so one question is asked, never none.
    judge = Judge(affirmed=(1,))
    coordinator, auditor = gate(stated=(1,), judge=judge)
    outcome = await coordinator.run(invocation(tmp_path, references=0))
    assert judge.calls[0]["numbers"] == ["image number 1"]
    assert (auditor.calls, outcome.reason_codes) == (1, ("reviewed_replay_required",))


@pytest.mark.asyncio
async def test_the_source_counts_as_image_one_and_a_reference_number_stands(
    tmp_path: Path,
) -> None:
    # Source + 2 references: "image 3" is the second reference, and the planner's number is the
    # number as written, so reader 1 and reader 2 agree on 3.
    judge = Judge(affirmed=(3,))
    coordinator, auditor = gate(stated=(3,), judge=judge)
    outcome = await coordinator.run(invocation(tmp_path, references=2))
    assert outcome.review_bundle is not None and auditor.calls == 1
    assert outcome.review_bundle.image_reading.attached_images == 3  # type: ignore[union-attr]


@pytest.mark.asyncio
async def test_a_number_beyond_the_source_and_references_goes_to_review(tmp_path: Path) -> None:
    judge = Judge(affirmed=())
    coordinator, auditor = gate(stated=(4,), judge=judge)
    outcome = await coordinator.run(invocation(tmp_path, references=2))
    assert (outcome.reason_codes, auditor.calls) == ((IMAGE_READER_MISMATCH,), 0)


@pytest.mark.asyncio
async def test_a_passing_reading_is_in_the_bundle_and_the_outcome(tmp_path: Path) -> None:
    coordinator, _ = gate(stated=(2,), judge=Judge(affirmed=(2,)))
    outcome = await coordinator.run(invocation(tmp_path, references=2))
    bundle = outcome.review_bundle
    assert bundle is not None and bundle.image_reading is not None
    reading = bundle.image_reading
    assert outcome.image_reading == reading
    assert (reading.stated, reading.confirmed, reading.unknown) == ((2,), (2,), ())
    assert (reading.calls, reading.review, reading.attached_images) == (1, None, 3)
    assert reading.reader is not None and reading.reader.same_model is True
    assert reading.reader.model_id == "judge" and reading.reader.relation == "same_model"
    # The bundle bytes (and so the digest every authorization binds) carry the evidence.
    assert '"image_reading"' in bundle.model_dump_json()
    without = bundle.model_copy(update={"image_reading": None})
    assert without.model_dump_json() != bundle.model_dump_json()


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("stated", "judge", "reason"),
    [
        ((), Judge(affirmed=(2,)), IMAGE_READER_MISMATCH),
        ((2,), Judge(affirmed=(2,), unknown=(1,)), IMAGE_READER_UNKNOWN),
        ((), Judge(), None),
    ],
)
async def test_every_reader_outcome_is_recorded_on_the_stopped_or_passed_outcome(
    tmp_path: Path, stated: tuple[int, ...], judge: Judge, reason: str | None
) -> None:
    coordinator, _ = gate(stated=stated, judge=judge)
    outcome = await coordinator.run(invocation(tmp_path, references=2))
    reading = outcome.image_reading
    assert reading is not None and reading.review == reason and reading.calls == 1
    assert reading.reader is not None and reading.stated == stated
    if reason is not None:
        assert outcome.reason_codes == (reason,) and outcome.review_bundle is None


@pytest.mark.asyncio
async def test_a_failed_call_and_a_missing_reader_are_recorded(tmp_path: Path) -> None:
    def broken(**_: Any) -> NegationJudgeReply:
        raise RuntimeError("transport")

    failed, _ = gate(judge=broken)  # type: ignore[arg-type]
    outcome = await failed.run(invocation(tmp_path, references=1))
    assert outcome.image_reading is not None
    assert (outcome.image_reading.review, outcome.image_reading.calls) == ("image_reader_failed", 1)
    assert outcome.image_reading.failure is not None
    missing, _ = gate(judge=None)
    outcome = await missing.run(invocation(tmp_path, references=1))
    assert outcome.image_reading is not None
    assert (outcome.image_reading.review, outcome.image_reading.calls) == (
        IMAGE_READER_UNAVAILABLE,
        0,
    )


@pytest.mark.asyncio
async def test_a_bundle_whose_reading_was_tampered_with_is_refused(tmp_path: Path) -> None:
    coordinator, _ = gate(stated=(2,), judge=Judge(affirmed=(2,)))
    outcome = await coordinator.run(invocation(tmp_path, references=2))
    bundle = outcome.review_bundle
    assert bundle is not None and bundle.image_reading is not None
    fields = {name: getattr(bundle, name) for name in type(bundle).model_fields}
    good = bundle.image_reading
    # A reading that stopped the job can never sit in a bundle of an authorized edit.
    stopped = good.model_copy(update={"review": IMAGE_READER_MISMATCH, "confirmed": ()})
    with pytest.raises(ValueError, match="image reading"):
        type(bundle)(**{**fields, "image_reading": stopped})
    # Reader 1's numbers are the ledger's own: another set is not this ledger's reading.
    forged = good.model_copy(update={"stated": (1, 2), "confirmed": (1, 2)})
    with pytest.raises(ValueError, match="image reading"):
        type(bundle)(**{**fields, "image_reading": forged})
    # The outcome must carry the bundle's reading.
    with pytest.raises(ValueError, match="image reading"):
        type(outcome)(**{**dict(outcome), "image_reading": None})


@pytest.mark.asyncio
async def test_a_planner_repair_makes_no_second_reader_call(tmp_path: Path) -> None:
    events: list[str] = []
    judge = Judge(affirmed=(2,))
    judge.events = events
    coordinator, auditor = gate(stated=(2,), judge=judge, attempts=3, events=events)
    original_audit = auditor.audit

    def audit(invocation_: Any) -> Any:
        events.append("audit")
        return original_audit(invocation_)

    auditor.audit = audit  # type: ignore[method-assign]
    await coordinator.run(invocation(tmp_path, references=3))
    assert events == ["plan", "read", "audit"]


@pytest.mark.asyncio
@pytest.mark.parametrize("allow_cloud", [True, False])
async def test_the_requests_cloud_veto_is_bound_inside_the_call(
    tmp_path: Path, allow_cloud: bool
) -> None:
    judge = Judge(affirmed=(2,))
    coordinator, _ = gate(stated=(2,), judge=judge)
    await coordinator.run(invocation(tmp_path, references=3, allow_cloud=allow_cloud))
    assert judge.calls[0]["request_veto"] is allow_cloud


@pytest.mark.asyncio
@pytest.mark.parametrize(("timeout", "cap"), [(1.5, 1.5), (6.0, 6.0)])
async def test_the_profile_timeout_bounds_the_call(
    tmp_path: Path, timeout: float, cap: float
) -> None:
    judge = Judge(affirmed=(2,))
    coordinator, _ = gate(stated=(2,), judge=judge, reader_settings=settings(timeout=timeout))
    await coordinator.run(invocation(tmp_path, references=3))
    assert judge.calls[0]["timeout"] == cap
