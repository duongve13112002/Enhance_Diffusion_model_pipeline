"""Focused regression, contract, config, and property tests for T19 (RC-4 and RC-5)."""

from __future__ import annotations

import base64
import hashlib
import inspect
import io
import json
from dataclasses import replace
from pathlib import Path
from typing import Any, cast

import pytest
import yaml
from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st
from PIL import Image
from pydantic import ValidationError

from image_correction.add_counts import EDIT_COUNT_VERDICT_REQUIRED, PromptCountVerdict
from image_correction.audit_plan import (
    AuditPlan,
    AuditPlanValidationContext,
    EditOperationKind,
    RequirementKind,
)
from image_correction.audit_service import QwenAuditService
from image_correction.auto_reference_negation_judge import (
    _COUNT_ONLY_SYSTEM,
    _SYSTEM,
    NegationJudgeReply,
    NegationQuestion,
    NegationRun,
    run_negation_judgement,
)
from image_correction.config import (
    AutomaticCountRemovalSettings,
    CountReaderFailureCaptureSettings,
    RequirementPlannerSettings,
    RuntimeSettings,
)
from image_correction.contracts import COUNT_REMOVAL_TIE_BREAK_POLICIES, CorrectionPolicy
from image_correction.correction_review_operator import (
    OperatorReviewError,
    require_reviewed_second_reader,
)
from image_correction.count_observation import (
    CountBound,
    CountDirection,
    CountObservation,
)
from image_correction.count_reader import (
    COUNT_READER_REJECTION_CODES,
    COUNT_READER_REVISION,
    CountReader,
    StagedCountReview,
    count_targets,
)
from image_correction.count_reader_failure_capture import (
    COUNT_READER_CAPTURE_SCHEMA_VERSION,
    CountReaderFailureCapture,
    FailedCountReaderReply,
    count_reader_failure_capture_from_settings,
)
from image_correction.count_reading_carrier import carrier_from_ledger
from image_correction.count_removal import (
    COUNT_REMOVAL_SELECT_ELIGIBLE_REVISION,
    COUNT_REMOVAL_SELECT_REVISION,
    CountRemovalError,
    CountRemovalLimits,
    CountRemovalTask,
    concept_recorded,
    count_bindings,
    parse_selection,
    removal_attested,
    removal_task,
    render_selection_prompt,
    stored_removal_source,
)
from image_correction.count_source import plan_relative_targets
from image_correction.evaluation_replay import (
    PlannerEvidenceSource,
    ReviewedPlanProvenance,
    ReviewedPlanReplay,
    canonical_plan_sha256,
)
from image_correction.generation_pipeline import StageContext
from image_correction.generation_pipeline_runtime import ProductionGenerationStages
from image_correction.generation_references import GenerationKeyword
from image_correction.generation_retrieval import GenerationKeywordSet
from image_correction.generation_untrusted_keywords import (
    _ENTITY_JUDGE_SYSTEM,
    _JUDGE_SYSTEM,
    judge_segments,
)
from image_correction.language_fields import CountReading as FieldCountReading
from image_correction.language_fields import ledger_count_readings
from image_correction.masking import combine_masks, validate_mask_png
from image_correction.observation_audit import (
    _PLACE_SYSTEM_TEXT,
    _REMOVE_COUNT_TEXT,
    _TARGET_QUOTE_TEXT,
    COUNT_REMOVAL_EDIT_REVISION,
    COUNT_REMOVAL_QUOTE_REVISION,
    PLACEMENT_REVISION,
    CountForm,
    CountReading,
    EditProposal,
    ObservationType,
    ObservationVerdict,
    PlacementCode,
    PlacementGroup,
    PlacementLimits,
    PlacementReply,
    RequirementStatus,
    assemble_audit_plan,
    placement_proposal_groups,
    validate_placement,
)
from image_correction.paths import ProjectPaths
from image_correction.prompt_segments import spans_coincide
from image_correction.prompts import (
    PromptEnvelope,
    PromptFormat,
    PromptRole,
    build_prompt_envelope,
)
from image_correction.reader_judges import reader_as_verifier
from image_correction.requirement_ledger import (
    BoundEditCount,
    CoverageVerdict,
    ExtractionMethod,
    LanguageCountRecord,
    LanguageFieldsRecord,
    LanguageItemRecord,
    LanguageShapeRecord,
    RequirementLedger,
    ledger_from_planner_payload,
)
from image_correction.requirement_planner import decode_planner_reply
from image_correction.sam3_contracts import PixelBox, SamCandidate
from image_correction.support_assembly import (
    SupportAssemblyEvidence,
    SupportAssemblyRequest,
    SupportStatus,
    _count_selection_problem,
)
from image_correction.support_preview import CountSelectionApproval, PluralCandidateApproval
from image_correction.vlm_prompts import ImageManifestEntry
from tests.support.reviewed_fork_profile import required_language_fields
from tests.unit.generation_acceptance_doubles import ScriptedTransport, real_verifier
from tests.unit.generation_budget_doubles import word_budget_factory
from tests.unit.generation_pipeline_doubles import pipeline_settings, resolved_submission

WORKTREE_ROOT = Path(__file__).resolve().parents[2]
MODEL_ID = "qwen3.5-2b-test"
PLACEMENT_LIMITS = PlacementLimits(
    max_placements_per_audit=1,
    min_box_area_fraction=0.002,
    max_box_area_fraction=0.25,
    max_occlusion_fraction=0.25,
    min_host_contact_fraction=0.5,
    host_match_min_iou=0.5,
    max_adjacency_gap_fraction=0.2,
    max_instance_scale_ratio=4.0,
    max_schema_repairs=1,
    request_timeout_seconds=30.0,
    max_placement_context_bytes=4096,
    ordinal_requests=False,
    automatic=False,
    planning_budget_seconds=None,
)


def _count_index(ledger: RequirementLedger) -> int:
    return next(i for i, row in enumerate(ledger.requirements) if row.kind is RequirementKind.COUNT)


def _envelope(raw: str) -> PromptEnvelope:
    return build_prompt_envelope(
        prompt_id="prompt-t19",
        role=PromptRole.ORIGINAL,
        raw_content=raw,
        declared_format=PromptFormat.NATURAL_LANGUAGE,
    )


def _v6_payload(
    *items: dict[str, Any],
    selectors: list[dict[str, Any]] | None = None,
    non_visual: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    return {
        "contract_version": "6",
        "stage": "requirement_planning",
        "coverage_complete": True,
        "requirements": list(items),
        "source_selectors": [] if selectors is None else selectors,
        "non_visual": [] if non_visual is None else non_visual,
    }


def _v6_item(
    excerpt: str,
    kind: str,
    *,
    role: str = "final",
    change_kind: str = "attribute",
    requested_edit: bool = False,
    depends_on: list[int] | None = None,
    left_context: str = "",
    right_context: str = "",
    **extra: Any,
) -> dict[str, Any]:
    item: dict[str, Any] = {
        "segment": 0,
        "excerpt": excerpt,
        "left_context": left_context,
        "right_context": right_context,
        "kind": kind,
        "role": role,
        "change_kind": change_kind,
        "requested_edit": requested_edit,
        "atomic": True,
    }
    if depends_on is not None:
        item["depends_on"] = depends_on
        item.setdefault("negative_target", "none")
    item.update(extra)
    return item


def _with_language_counts(
    ledger: RequirementLedger,
    *entries: tuple[int, str, str, int, str],
) -> RequirementLedger:
    items = []
    for item_index, noun_quote, basis, value, unit in entries:
        row = ledger.requirements[item_index]
        assert row.source.start is not None and row.source.end is not None
        items.append(
            LanguageItemRecord(
                item=item_index,
                segment=0,
                status="ok",
                count=LanguageCountRecord(
                    noun_quote=noun_quote,
                    basis=cast(Any, basis),
                    value=value,
                    unit=cast(Any, unit),
                    digit_bound=False,
                    start=row.source.start,
                    end=row.source.end,
                ),
            )
        )
    record = LanguageFieldsRecord(
        max_quote_characters=64,
        items=tuple(items),
        shapes=(LanguageShapeRecord(segment=0, shape="affirmative"),),
    )
    return ledger.model_copy(update={"language_fields": record})


def _make_candidates(count: int, *, width: int = 32, height: int = 32) -> tuple[SamCandidate, ...]:
    buf = io.BytesIO()
    Image.new("L", (width, height), 255).save(buf, format="PNG")
    png = buf.getvalue()
    mask_sha = validate_mask_png(png, width=width, height=height).sha256
    mask_b64 = base64.b64encode(png).decode("ascii")
    return tuple(
        SamCandidate(
            candidate_id=f"cand_{idx + 1}",
            query_id="q1",
            score=0.95,
            box=PixelBox(x0=idx * 4, y0=0, x1=idx * 4 + 4, y1=8),
            area_pixels=32,
            mask_png_base64=mask_b64,
            mask_sha256=mask_sha,
        )
        for idx in range(count)
    )


def _source_manifest(width: int = 32, height: int = 32) -> ImageManifestEntry:
    return ImageManifestEntry(
        label="SOURCE",
        image_id="src_img_1",
        sha256="a" * 64,
        width=width,
        height=height,
    )


class _ScriptedCountJudge:
    def __init__(self, reply_fn: Any) -> None:
        self._reply_fn = reply_fn
        self.calls: list[dict[str, Any]] = []

    def __call__(self, **call: Any) -> NegationJudgeReply:
        self.calls.append(call)
        return cast(NegationJudgeReply, self._reply_fn(call))


# ---------------------------------------------------------------------------
# RC-4: Structural span containment, BoundEditCount, and Hypothesis Attack A2
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("text", "outer", "inner", "expected"),
    [
        ("Remove one of the five birds.", "one of", "one", True),
        ("Remove one of the five birds.", "the five birds", "birds", True),
        ("Add three more oranges.", "three more", "three", True),
        ("Add three more oranges.", "more oranges", "oranges", True),
        ("Thêm ba quả cam.", "ba quả", "ba", True),
        ("Thêm ba quả cam.", "quả cam", "cam", True),
        ("Entferne eine der Tassen.", "eine der", "eine", True),
        ("Entferne eine der Tassen.", "der Tassen", "Tassen", True),
        ("3羽の猫", "3羽", "3", True),
        ("3羽の猫", "の猫", "猫", True),
        ("Remove (birds).", "(birds)", "birds", True),
        # Partial mid-word / mid-number / mid-grapheme splits must refuse:
        ("Remove one of the birds.", "one", "ne", False),
        ("Remove one of the birds.", "birds", "ird", False),
        ("Add 12 birds.", "12", "1", False),
        ("x e\u0301 y", "e\u0301", "e", False),
        ("mot mo\u0302\u0323t cam", "mo\u0302\u0323t", "t", False),
    ],
)
def test_spans_coincide_structural_containment_and_clean_cuts(
    text: str, outer: str, inner: str, expected: bool
) -> None:
    o_start = text.index(outer)
    o_span = (o_start, o_start + len(outer))
    i_rel = outer.index(inner)
    i_span = (o_start + i_rel, o_start + i_rel + len(inner))
    assert spans_coincide(o_span, i_span, owner=o_span, text=text) is expected
    assert spans_coincide(i_span, o_span, owner=o_span, text=text) is expected


def test_spans_coincide_rejects_out_of_owner_straddle_and_cross_clause() -> None:
    text = "2 cats and 2 dogs"
    first_two = (0, 1)
    second_two = (11, 12)
    assert not spans_coincide(first_two, second_two, owner=(0, len(text)), text=text)
    assert not spans_coincide((2, 6), (2, 10), owner=(0, 6), text=text)
    assert not spans_coincide((2, 7), (4, 10), owner=(0, len(text)), text=text)


def test_bound_edit_count_agrees_with_determiner_variance_and_rejects_defects() -> None:
    prompt = "Thêm cả ba quả cam vào giỏ."
    digest = hashlib.sha256(prompt.encode()).hexdigest()
    q_inner = (prompt.index("ba"), prompt.index("ba") + 2)
    q_outer = (prompt.index("cả ba"), prompt.index("cả ba") + len("cả ba"))
    n_inner = (prompt.index("cam"), prompt.index("cam") + 3)
    n_outer = (prompt.index("quả cam"), prompt.index("quả cam") + len("quả cam"))

    claim = BoundEditCount(
        requirement_id="req_c1",
        target_ids=("req_e0",),
        basis="added",
        value=3,
        quantity_span=q_inner,
        noun_span=n_inner,
    )
    valid = PromptCountVerdict(digest, ("req_e0",), "added", "single", 3, None, q_outer, n_outer)
    assert claim.agrees_with(digest, valid, prompt)

    assert not claim.agrees_with(
        digest, replace(valid, quantity_span=(q_inner[0] + 1, q_inner[1])), prompt
    )
    assert not claim.agrees_with(digest, replace(valid, value=2), prompt)
    assert not claim.agrees_with(digest, replace(valid, basis="total"), prompt)
    assert not claim.agrees_with(digest, replace(valid, unit="pair"), prompt)
    assert not claim.agrees_with(digest, replace(valid, noun_span=q_outer), prompt)
    assert not claim.agrees_with(digest, replace(valid, target_ids=("req_other",)), prompt)


@settings(
    max_examples=25,
    deadline=None,
    database=None,
    suppress_health_check=[HealthCheck.too_slow],
)
@given(
    det=st.text(alphabet="abcdefghij", min_size=2, max_size=4),
    core=st.text(alphabet="klmnopqrst", min_size=3, max_size=6),
    mod=st.text(alphabet="uvwxyz", min_size=2, max_size=4),
    other=st.text(alphabet="ABCDEF", min_size=3, max_size=5),
)
def test_hypothesis_spans_coincide_attack_a2_invariants(
    det: str, core: str, mod: str, other: str
) -> None:
    text = f"{det} {core} {mod} and {other}"
    core_span = (len(det) + 1, len(det) + 1 + len(core))
    det_core_span = (0, core_span[1])
    core_mod_span = (core_span[0], len(det) + 1 + len(core) + 1 + len(mod))
    owner = (0, core_mod_span[1])
    other_start = len(det) + 1 + len(core) + 1 + len(mod) + 5
    other_span = (other_start, other_start + len(other))

    assert spans_coincide(core_span, det_core_span, owner=owner, text=text)
    assert spans_coincide(core_span, core_mod_span, owner=owner, text=text)
    assert not spans_coincide(det_core_span, other_span, owner=owner, text=text)
    assert not spans_coincide(det_core_span, core_mod_span, owner=owner, text=text)
    assert not spans_coincide(core_span, (core_span[0] + 1, core_span[1]), owner=owner, text=text)


# ---------------------------------------------------------------------------
# RC-4: CountReader prompt_count_reader_v02, cnt-02 r3, cnt-01 r4, vn-04 r3
# ---------------------------------------------------------------------------


def _birds_removal_ledger() -> tuple[str, RequirementLedger]:
    raw = "Remove one of the five birds near the wire."
    body = _v6_payload(
        _v6_item(
            "Remove",
            "event",
            role="command",
            change_kind="object_remove",
            depends_on=[1],
            requested_edit=True,
            covered_by=[2],
            left_context="",
            right_context=" one",
        ),
        _v6_item(
            "birds",
            "entity",
            role="final",
            change_kind="object_remove",
            left_context="five ",
            right_context=" near",
        ),
        _v6_item(
            "one of the five birds",
            "count",
            role="counted_removal",
            change_kind="object_remove",
            depends_on=[1],
            left_context="Remove ",
            right_context=" near",
            count_basis="removed",
            count_value=1,
            count_unit="single",
            count_quote="one",
            count_noun_quote="birds",
        ),
        _v6_item(
            "the wire",
            "entity",
            role="retained",
            change_kind="attribute",
            left_context="near ",
            right_context=".",
        ),
        selectors=[
            {
                "segment": 0,
                "excerpt": "near the wire",
                "left_context": "birds ",
                "right_context": ".",
                "edit_carrier": 2,
                "source_target": 1,
                "retained_anchors": [3],
            }
        ],
    )
    ledger = ledger_from_planner_payload(
        original=_envelope(raw),
        enhanced=None,
        payload=decode_planner_reply(body, "v16"),
        extraction_method=ExtractionMethod.CLAUDE,
        provider_id="claude",
        attempts=(),
        edit_instruction=True,
        order_verdicts=None,
        stage_count_review=True,
    )
    assert not ledger.diagnostics, ledger.diagnostics
    return raw, ledger


@pytest.mark.parametrize("with_questions", [False, True])
def test_count_reader_uses_dedicated_count_only_system_when_questions_empty(
    with_questions: bool,
) -> None:
    assert COUNT_READER_REVISION == "prompt_count_reader_v02"
    raw, ledger = _birds_removal_ledger()
    targets = count_targets(ledger)
    assert targets[0].target_texts == ("birds",)

    def reply_fn(call: dict[str, Any]) -> NegationJudgeReply:
        req = json.loads(call["user_text"])
        qs = req.get("keywords", [])
        body = json.dumps(
            {
                "request_sha256": req["request_sha256"],
                "count_request_sha256": req["count_request_sha256"],
                "verdicts": [
                    {"keyword_id": q["keyword_id"], "verdict": "affirmed", "reason": "ok"}
                    for q in qs
                ],
                "counts": [
                    {
                        "count_id": "C1",
                        "reading": {
                            "basis": "removed",
                            "value": 1,
                            "unit": "single",
                            "quantity_quote": "one of",
                            "noun_quote": "the five birds",
                        },
                    }
                ],
            }
        )
        return NegationJudgeReply(
            body, hashlib.sha256(body.encode()).hexdigest(), MODEL_ID, MODEL_ID
        )

    judge = _ScriptedCountJudge(reply_fn)
    reader = CountReader(
        judge,
        prompt=raw,
        job_id="cnt-02-r3",
        model=MODEL_ID,
        targets=targets,
        max_reply_bytes=65536,
    )
    keep_row = next(r for r in ledger.requirements if r.text == "the wire")
    questions = (
        (NegationQuestion(keep_row.id, keep_row.text, (keep_row.text,)),) if with_questions else ()
    )
    outcome = run_negation_judgement(
        reader,
        questions=questions,
        request_text=raw,
        ledger=ledger,
        timeout_seconds=10.0,
        owner_run_id="job.negation",
        count_enabled=True,
    )
    assert outcome.failure is None
    assert len(reader.verdicts) == 1
    assert reader.rejection_codes == ()
    call = judge.calls[0]
    sent = json.loads(call["user_text"])
    assert sent["count_targets"][0]["target_texts"] == ["birds"]
    if with_questions:
        assert _SYSTEM in call["system_text"]
        assert "Judge only the listed keywords" in call["system_text"]
    else:
        assert call["system_text"].startswith(_COUNT_ONLY_SYSTEM)
        assert "Judge only the listed keywords" not in call["system_text"]
        assert "'negated'" not in call["system_text"]

    count_idx = _count_index(ledger)
    statuses = tuple(
        ObservationVerdict(
            RequirementStatus.VIOLATED if i == count_idx else RequirementStatus.SATISFIED,
            ObservationType.VISIBLE,
            "ok",
        )
        for i in range(len(ledger.requirements))
    )
    plan = assemble_audit_plan(
        ledger=ledger,
        verdicts=statuses,
        proposals={
            count_idx: EditProposal(
                "existing_object",
                "birds",
                EditOperationKind.REMOVE,
                "Remove one of the five birds.",
                1,
                "birds",
                (0.1, 0.2, 0.8, 0.8),
            )
        },
        original_prompt=raw,
        count_verdicts=reader.verdicts,
    )
    assert plan["recommendation"] == "edit"
    assert plan["regions"][0]["selection"] == "count"
    assert plan["regions"][0]["selection_count"] == 1


def test_cnt_01_r4_placement_entity_expands_owner_to_enclosing_count_or_segment() -> None:
    raw = "Add three more oranges to the basket."
    env_prompt = _envelope(raw)
    body = _v6_payload(
        _v6_item(
            "oranges",
            "entity",
            change_kind="object_add",
            left_context="more ",
            right_context=" to",
        ),
        _v6_item(
            "three more oranges",
            "count",
            change_kind="object_add",
            depends_on=[0],
            left_context="Add ",
            right_context=" to",
            count_basis="added",
            count_value=3,
            count_unit="single",
            count_quote="three",
            count_noun_quote="oranges",
        ),
        _v6_item("the basket", "entity", role="retained", left_context="to ", right_context="."),
        non_visual=[
            {"segment": 0, "excerpt": "Add", "left_context": "", "right_context": " three"},
            {"segment": 0, "excerpt": "to", "left_context": "oranges ", "right_context": " the"},
        ],
    )
    ledger = ledger_from_planner_payload(
        original=env_prompt,
        enhanced=None,
        payload=decode_planner_reply(body, "v16"),
        extraction_method=ExtractionMethod.CLAUDE,
        provider_id="claude",
        attempts=(),
        edit_instruction=True,
        order_verdicts=None,
        stage_count_review=True,
    )
    entity_row = next(r for r in ledger.requirements if r.text == "oranges")
    basket_idx = next(i for i, r in enumerate(ledger.requirements) if r.text == "the basket")
    targets = count_targets(ledger, placement_ids=frozenset({entity_row.id}), original=env_prompt)
    count_target = next(t for t in targets if t.target_ids == (entity_row.id,))
    owner_slice = raw[count_target.owner[0] : count_target.owner[1]]
    assert "three more oranges" in owner_slice

    entity_only_body = _v6_payload(
        _v6_item(
            "oranges",
            "entity",
            change_kind="object_add",
            left_context="more ",
            right_context=" to",
        ),
        _v6_item("the basket", "entity", role="retained", left_context="to ", right_context="."),
        non_visual=[
            {
                "segment": 0,
                "excerpt": "Add three more",
                "left_context": "",
                "right_context": " oranges",
            },
            {"segment": 0, "excerpt": "to", "left_context": "oranges ", "right_context": " the"},
        ],
    )
    entity_only_ledger = ledger_from_planner_payload(
        original=env_prompt,
        enhanced=None,
        payload=decode_planner_reply(entity_only_body, "v16"),
        extraction_method=ExtractionMethod.CLAUDE,
        provider_id="claude",
        attempts=(),
        edit_instruction=True,
        order_verdicts=None,
    )
    e0_only = next(r for r in entity_only_ledger.requirements if r.text == "oranges").id
    expanded = count_targets(
        entity_only_ledger, placement_ids=frozenset({e0_only}), original=env_prompt
    )
    assert raw[expanded[0].owner[0] : expanded[0].owner[1]] == raw

    q_start = raw.index("three")
    n_start = raw.index("more oranges")
    verdict = PromptCountVerdict(
        env_prompt.sha256,
        (entity_row.id,),
        "added",
        "single",
        3,
        None,
        (q_start, q_start + len("three")),
        (n_start, n_start + len("more oranges")),
    )
    entity_idx = next(i for i, r in enumerate(ledger.requirements) if r.id == entity_row.id)
    count_idx = _count_index(ledger)
    observations = tuple(
        ObservationVerdict(
            RequirementStatus.SATISFIED if i == basket_idx else RequirementStatus.VIOLATED,
            ObservationType.VISIBLE if i == basket_idx else ObservationType.NOT_OBSERVED,
            "ok",
        )
        for i in range(len(ledger.requirements))
    )
    grouped = placement_proposal_groups(
        ledger=ledger,
        verdicts=observations,
        proposals={
            idx: EditProposal(
                "add_missing_object", "oranges", EditOperationKind.ADD, "Add oranges."
            )
            for idx in (count_idx, entity_idx)
        },
        policy=CorrectionPolicy(placement_approval="review_required"),
        limits=PLACEMENT_LIMITS,
    )
    assert not grouped.failures, grouped.failures
    (group,) = grouped.groups
    reply = PlacementReply(
        visible_count=0,
        existing_boxes=(),
        anchor=None,
        anchor_keep_index=None,
        keep_boxes={basket_idx: ((0.05, 0.05, 0.18, 0.18),)},
        scene_boxes=(),
        forbidden_conflict=None,
        new_boxes=((0.3, 0.3, 0.4, 0.4), (0.45, 0.3, 0.55, 0.4), (0.6, 0.3, 0.7, 0.4)),
        status="proposed",
        reading=CountReading(CountForm.DELTA, 3, "three more oranges"),
    )
    assert (
        validate_placement(
            ledger, group, reply, PLACEMENT_LIMITS, original_prompt=raw, count_verdicts=(verdict,)
        ).code
        is None
    )


def test_vn_04_r3_unquantified_singular_object_add_and_attack_a3() -> None:
    assert PLACEMENT_REVISION == "PLACEMENT_REFINE_V12"
    assert "unquantified" in _PLACE_SYSTEM_TEXT

    raw = "doi nen phia sau thanh Vinh Ha Long."
    env_prompt = _envelope(raw)
    body = _v6_payload(
        _v6_item(
            "Vinh Ha Long",
            "entity",
            change_kind="object_add",
            left_context="thanh ",
            right_context=".",
        ),
        non_visual=[
            {
                "segment": 0,
                "excerpt": "doi nen phia sau thanh",
                "left_context": "",
                "right_context": " Vinh",
            }
        ],
    )
    ledger = ledger_from_planner_payload(
        original=env_prompt,
        enhanced=None,
        payload=decode_planner_reply(body, "v16"),
        extraction_method=ExtractionMethod.CLAUDE,
        provider_id="claude",
        attempts=(),
        edit_instruction=True,
        order_verdicts=None,
    )
    ledger_with_implicit_one = _with_language_counts(
        ledger, (0, "Vinh Ha Long", "total", 1, "single")
    )
    group = PlacementGroup(
        slot=0, target="Vinh Ha Long", indices=(0,), keep_indices=(), forbidden_indices=()
    )
    unquantified = PlacementReply(
        visible_count=0,
        existing_boxes=(),
        anchor=None,
        anchor_keep_index=None,
        keep_boxes={},
        scene_boxes=(),
        forbidden_conflict=None,
        new_boxes=((0.2, 0.2, 0.6, 0.6),),
        status="proposed",
        reading=CountReading(CountForm.UNQUANTIFIED, 1, "Vinh Ha Long"),
    )
    assert (
        validate_placement(
            ledger_with_implicit_one,
            group,
            unquantified,
            PLACEMENT_LIMITS,
            original_prompt=raw,
            count_verdicts=(),
        ).code
        is None
    )

    for bad_reading in (
        CountReading(CountForm.UNQUANTIFIED, 2, "Vinh Ha Long"),
        CountReading(CountForm.TOTAL, 1, "Vinh Ha Long"),
        CountReading(CountForm.DELTA, 1, "Vinh Ha Long"),
    ):
        assert (
            validate_placement(
                ledger_with_implicit_one,
                group,
                replace(
                    unquantified,
                    new_boxes=unquantified.new_boxes * bad_reading.value,
                    reading=bad_reading,
                ),
                PLACEMENT_LIMITS,
                original_prompt=raw,
                count_verdicts=(),
            ).code
            is PlacementCode.COUNT_VERDICT_REQUIRED
        )
    for bad_ledger in (
        _with_language_counts(ledger, (0, "Vinh Ha Long", "added", 1, "single")),
        _with_language_counts(ledger, (0, "Vinh Ha Long", "total", 2, "single")),
        _with_language_counts(ledger, (0, "Vinh Ha Long", "total", 1, "pair")),
    ):
        assert (
            validate_placement(
                bad_ledger, group, unquantified, PLACEMENT_LIMITS, original_prompt=raw
            ).code
            is PlacementCode.COUNT_VERDICT_REQUIRED
        )


# ---------------------------------------------------------------------------
# RC-4: Rejection diagnostics and bounded CountReaderFailureCapture
# ---------------------------------------------------------------------------


def test_count_reader_rejection_codes_and_abstain_distinction() -> None:
    raw, ledger = _birds_removal_ledger()
    targets = count_targets(ledger)

    def _run_defect(defect: str) -> CountReader:
        def reply_fn(call: dict[str, Any]) -> NegationJudgeReply:
            req = json.loads(call["user_text"])
            if defect == "not_json":
                body = "not json at all"
            else:
                reading: dict[str, Any] | None = {
                    "basis": "removed",
                    "value": 1,
                    "unit": "single",
                    "quantity_quote": "one",
                    "noun_quote": "birds",
                }
                if defect == "abstain":
                    reading = None
                elif defect == "missing_quote":
                    assert reading is not None
                    reading["noun_quote"] = "unicorns"
                elif defect == "overlap":
                    assert reading is not None
                    reading["quantity_quote"] = "one of the"
                    reading["noun_quote"] = "the five birds"
                elif defect == "schema_bool":
                    assert reading is not None
                    reading["value"] = True
                body = json.dumps(
                    {
                        "request_sha256": req["request_sha256"],
                        "count_request_sha256": (
                            "0" * 64 if defect == "digest" else req["count_request_sha256"]
                        ),
                        "verdicts": [],
                        "counts": [{"count_id": "C1", "reading": reading}],
                    }
                )
            return NegationJudgeReply(
                body, hashlib.sha256(body.encode()).hexdigest(), MODEL_ID, MODEL_ID
            )

        reader = CountReader(
            _ScriptedCountJudge(reply_fn),
            prompt=raw,
            job_id="diag-job",
            model=MODEL_ID,
            targets=targets,
            max_reply_bytes=65536,
        )
        run_negation_judgement(
            reader,
            questions=(),
            request_text=raw,
            ledger=ledger,
            timeout_seconds=10.0,
            owner_run_id="job.negation",
            count_enabled=True,
        )
        return reader

    abstain_reader = _run_defect("abstain")
    assert abstain_reader.verdicts == ()
    assert abstain_reader.abstained_ids == (targets[0].requirement_id,)
    assert abstain_reader.rejection_codes == ()

    for defect, expected_code in (
        ("not_json", "reply_not_json"),
        ("digest", "digest_mismatch"),
        ("missing_quote", "quote_not_in_owner"),
        ("overlap", "spans_overlap"),
        ("schema_bool", "schema_invalid"),
    ):
        reader = _run_defect(defect)
        assert expected_code in reader.rejection_codes
        assert expected_code in COUNT_READER_REJECTION_CODES
        assert reader.failed_reply_content is not None
        assert reader.failed_reply_sha256 is not None

    staged = StagedCountReview(
        questions=(),
        run=NegationRun({}, None, 1, None, ()),
        verdicts=(),
        count_request_sha256="a" * 64,
        reply_sha256="b" * 64,
        model_id=MODEL_ID,
        rejection_codes=("quote_not_in_owner",),
        capture_label="written",
        capture_sha256="c" * 64,
    )
    diag = QwenAuditService._count_review_diagnostic_codes(staged)
    assert diag == ("count_reader:quote_not_in_owner", "count_reader_capture:written")


def test_count_reader_failure_capture_disabled_written_exists_too_large_and_redacted(
    tmp_path: Path,
) -> None:
    paths = ProjectPaths(root=tmp_path)
    dev_planner = yaml.safe_load((WORKTREE_ROOT / "configs/dev.yaml").read_text(encoding="utf-8"))[
        "requirement_planner"
    ]
    disabled_settings = RequirementPlannerSettings(
        **{
            **dev_planner,
            "planner_provider_id": "local",
            "count_reader_failure_capture": {
                "enabled": False,
                "directory": "./runs/cr-cap",
                "max_bytes": 4096,
            },
        }
    )
    assert count_reader_failure_capture_from_settings(paths, disabled_settings) is None

    enabled_settings = CountReaderFailureCaptureSettings(
        enabled=True, directory="./runs/cr-cap", max_bytes=1024
    )
    capture = CountReaderFailureCapture(
        paths=paths, directory=enabled_settings.directory, max_bytes=1024
    )
    failed = FailedCountReaderReply(
        content='{"raw": "secret prompt body"}',
        model_id=MODEL_ID,
        model_identity=MODEL_ID,
        prompt_revision=COUNT_READER_REVISION,
        prompt_sha256="a" * 64,
        rejection_codes=("quote_not_in_owner",),
        abstained_ids=(),
    )
    assert "secret prompt body" not in repr(failed)

    first = capture.save(failed)
    assert first.label == "written"
    written_files = list((tmp_path / "runs/cr-cap").glob("*.json"))
    assert len(written_files) == 1
    payload = json.loads(written_files[0].read_text(encoding="utf-8"))
    assert payload["schema_version"] == COUNT_READER_CAPTURE_SCHEMA_VERSION
    assert payload["rejection_codes"] == ["quote_not_in_owner"]

    second = capture.save(failed)
    assert second.label == "exists" and second.response_sha256 == first.response_sha256

    oversized = FailedCountReaderReply(
        content="x" * 2048,
        model_id=MODEL_ID,
        model_identity=None,
        prompt_revision=COUNT_READER_REVISION,
        prompt_sha256="d" * 64,
        rejection_codes=("reply_too_large",),
    )
    too_large = capture.save(oversized)
    assert too_large.label == "too_large"


# ---------------------------------------------------------------------------
# RC-5: v6 kind=COUNT basis="removed" (single & merged), tie_break_policy, A4-A7
# ---------------------------------------------------------------------------


def _birds_validated_plan(
    raw: str, ledger: RequirementLedger, *, tie_verdicts: tuple[PromptCountVerdict, ...]
) -> AuditPlan:
    count_idx = _count_index(ledger)
    raw_plan = assemble_audit_plan(
        ledger=ledger,
        verdicts=tuple(
            ObservationVerdict(
                RequirementStatus.VIOLATED if i == count_idx else RequirementStatus.SATISFIED,
                ObservationType.VISIBLE,
                "ok",
            )
            for i in range(len(ledger.requirements))
        ),
        proposals={
            count_idx: EditProposal(
                "existing_object",
                "birds",
                EditOperationKind.REMOVE,
                "Remove one bird.",
                1,
                "birds",
                (0.1, 0.1, 0.9, 0.9),
            )
        },
        original_prompt=raw,
        count_verdicts=tie_verdicts,
    )
    return AuditPlan.validate_payload(
        raw_plan,
        context=AuditPlanValidationContext(original_prompt=raw, policy=CorrectionPolicy()),
    )


def test_v6_counted_removal_kind_count_basis_removed_single_and_m_minus_k() -> None:
    raw, ledger = _birds_removal_ledger()
    birds_idx = next(i for i, r in enumerate(ledger.requirements) if r.text == "birds")
    count_idx = _count_index(ledger)
    ledger = _with_language_counts(ledger, (count_idx, "birds", "removed", 1, "single"))
    readings = ledger_count_readings(ledger)
    verdict = PromptCountVerdict(
        ledger.original_prompt_sha256,
        (ledger.requirements[birds_idx].id,),
        "removed",
        "single",
        1,
        None,
        (raw.index("one"), raw.index("one") + 3),
        (raw.index("birds"), raw.index("birds") + 5),
    )
    plan = _birds_validated_plan(raw, ledger, tie_verdicts=(verdict,))
    assert plan.regions[0].selection is not None
    assert plan.regions[0].selection.value == "count"  # Attack A4

    bindings = count_bindings(plan, readings)
    req_id = ledger.requirements[count_idx].id
    birds_binding = bindings[req_id]
    assert birds_binding.removed == 1
    assert birds_binding.region_id == plan.regions[0].id
    assert plan_relative_targets(plan, readings) == ()

    candidates = _make_candidates(5)
    task = removal_task(
        plan,
        plan.regions[0].id,
        candidates,
        width=32,
        height=32,
        readings=readings,
        tie_break_policy="select_eligible",
    )
    assert task.payload["protocol_revision"] == COUNT_REMOVAL_SELECT_ELIGIBLE_REVISION
    prompt_obj, _ = render_selection_prompt(task, _source_manifest())
    assert "remove_exactly" in prompt_obj.system_text
    assert (
        "Never remove an object that a keep requirement describes or needs"
        in prompt_obj.system_text
    )

    with pytest.raises(CountRemovalError, match="count_removal_not_surplus"):
        removal_task(
            plan,
            plan.regions[0].id,
            _make_candidates(1),
            width=32,
            height=32,
            readings=readings,
            tie_break_policy="select_eligible",
        )

    outcome = parse_selection(task, {"visible_count": 5, "remove": ["c2"]})
    assert outcome.selected_candidate_ids == ("cand_2",)
    assert outcome.refusal is None

    # Attack A7 fail-closed: returning fewer than k labels fails selection:
    ambig = parse_selection(task, {"visible_count": 5, "remove": []})
    assert ambig.selected_candidate_ids is None
    assert ambig.refusal == "count_removal_selection_ambiguous"

    # Stored removal source & M - k verification:
    approval_dump = {
        "region_id": plan.regions[0].id,
        "candidate_ids": [c.candidate_id for c in candidates],
        "sam_response_sha256": "c" * 64,
        "approve_envelope": False,
        "count_selection": {
            "requirement_id": req_id,
            "selection_count": 1,
            "selected_candidate_ids": ["cand_2"],
            "selected_mask_sha256s": [candidates[1].mask_sha256],
            "union_mask_sha256": candidates[1].mask_sha256,
            "request_sha256": task.request_sha256,
            "selection_evidence_sha256": "b" * 64,
        },
    }
    stored_m = stored_removal_source(
        {"plural_candidates": {plan.regions[0].id: approval_dump}}, req_id, birds_binding
    )
    assert stored_m == 5

    obs_ok = CountObservation(
        form=CountBound.RELATIVE,
        requested=1,
        observed=4,
        typed=True,
        direction=CountDirection.MATCH,
        delta=0,
        source=5,
        change=-1,
    )
    obs_bad = CountObservation(
        form=CountBound.RELATIVE,
        requested=1,
        observed=5,
        typed=True,
        direction=CountDirection.SURPLUS,
        delta=1,
        source=5,
        change=-1,
    )
    assert removal_attested(plan.requirements[count_idx].text, obs_ok, birds_binding, stored_m)
    assert not removal_attested(plan.requirements[count_idx].text, obs_bad, birds_binding, stored_m)


def test_v6_counted_removal_merged_two_kind_count_removed_members() -> None:
    raw = "Remove one bird and remove two birds near the wire."
    body = _v6_payload(
        _v6_item(
            "Remove",
            "event",
            role="command",
            change_kind="object_remove",
            depends_on=[1],
            requested_edit=True,
            covered_by=[2],
            left_context="",
            right_context=" one",
        ),
        _v6_item(
            "bird",
            "entity",
            role="final",
            change_kind="object_remove",
            left_context="one ",
            right_context=" and",
        ),
        _v6_item(
            "one bird",
            "count",
            role="counted_removal",
            change_kind="object_remove",
            depends_on=[1],
            left_context="Remove ",
            right_context=" and",
            count_basis="removed",
            count_value=1,
            count_unit="single",
            count_quote="one",
            count_noun_quote="bird",
        ),
        _v6_item(
            "remove",
            "event",
            role="command",
            change_kind="object_remove",
            depends_on=[1],
            requested_edit=True,
            covered_by=[4],
            left_context="and ",
            right_context=" two",
        ),
        _v6_item(
            "two birds",
            "count",
            role="counted_removal",
            change_kind="object_remove",
            depends_on=[1],
            left_context="remove ",
            right_context=" near",
            count_basis="removed",
            count_value=2,
            count_unit="single",
            count_quote="two",
            count_noun_quote="birds",
        ),
        _v6_item(
            "the wire",
            "entity",
            role="retained",
            change_kind="attribute",
            left_context="near ",
            right_context=".",
        ),
        non_visual=[
            {"segment": 0, "excerpt": "and", "left_context": "bird ", "right_context": " remove"},
            {"segment": 0, "excerpt": "near", "left_context": "birds ", "right_context": " the"},
        ],
    )
    ledger = ledger_from_planner_payload(
        original=_envelope(raw),
        enhanced=None,
        payload=decode_planner_reply(body, "v16"),
        extraction_method=ExtractionMethod.CLAUDE,
        provider_id="claude",
        attempts=(),
        edit_instruction=True,
        order_verdicts=None,
        stage_count_review=True,
    )
    assert not ledger.diagnostics, ledger.diagnostics
    c1_idx, c2_idx = (
        i for i, r in enumerate(ledger.requirements) if r.kind is RequirementKind.COUNT
    )
    birds_idx = next(i for i, r in enumerate(ledger.requirements) if r.text == "bird")
    ledger = _with_language_counts(
        ledger,
        (c1_idx, "bird", "removed", 1, "single"),
        (c2_idx, "birds", "removed", 2, "single"),
    )
    readings = ledger_count_readings(ledger)
    e0_id = ledger.requirements[birds_idx].id
    verdicts = (
        PromptCountVerdict(
            ledger.original_prompt_sha256,
            (e0_id,),
            "removed",
            "single",
            1,
            None,
            (raw.index("one"), raw.index("one") + 3),
            (raw.index("bird"), raw.index("bird") + 4),
        ),
        PromptCountVerdict(
            ledger.original_prompt_sha256,
            (e0_id,),
            "removed",
            "single",
            2,
            None,
            (raw.index("two"), raw.index("two") + 3),
            (raw.index("birds"), raw.index("birds") + 5),
        ),
    )
    statuses = tuple(
        ObservationVerdict(
            RequirementStatus.VIOLATED if i in (c1_idx, c2_idx) else RequirementStatus.SATISFIED,
            ObservationType.VISIBLE,
            "ok",
        )
        for i in range(len(ledger.requirements))
    )
    raw_plan = assemble_audit_plan(
        ledger=ledger,
        verdicts=statuses,
        proposals={
            c1_idx: EditProposal(
                "existing_object",
                "birds",
                EditOperationKind.REMOVE,
                "Remove one bird.",
                1,
                "bird",
            ),
            c2_idx: EditProposal(
                "existing_object",
                "birds",
                EditOperationKind.REMOVE,
                "Remove two birds.",
                2,
                "birds",
            ),
        },
        original_prompt=raw,
        count_verdicts=verdicts,
    )
    assert raw_plan["recommendation"] == "edit", raw_plan["open_questions"]
    removed_ids = frozenset({ledger.requirements[c1_idx].id, ledger.requirements[c2_idx].id})
    plan = AuditPlan.validate_payload(
        raw_plan,
        context=AuditPlanValidationContext(
            original_prompt=raw,
            policy=CorrectionPolicy(),
            removed_count_requirement_ids=removed_ids,
        ),
    )
    assert len(plan.regions) == 1
    bindings = count_bindings(plan, readings)
    assert bindings[ledger.requirements[c1_idx].id].removed == 3
    assert bindings[ledger.requirements[c2_idx].id].removed == 3
    task = removal_task(
        plan,
        plan.regions[0].id,
        _make_candidates(6),
        width=32,
        height=32,
        readings=readings,
        tie_break_policy="select_eligible",
    )
    assert task.selection_count == 3


def test_attack_a6_kind_count_total_never_enters_t2_removed_branch() -> None:
    raw = "Keep two birds on the wire."
    body = _v6_payload(
        _v6_item("birds", "entity", left_context="two ", right_context=" on"),
        _v6_item(
            "two birds",
            "count",
            depends_on=[0],
            left_context="Keep ",
            right_context=" on",
        ),
        _v6_item("the wire", "entity", left_context="on ", right_context="."),
        non_visual=[
            {"segment": 0, "excerpt": "Keep", "left_context": "", "right_context": " two"},
            {"segment": 0, "excerpt": "on", "left_context": "birds ", "right_context": " the"},
        ],
    )
    ledger = ledger_from_planner_payload(
        original=_envelope(raw),
        enhanced=None,
        payload=decode_planner_reply(body, "v16"),
        extraction_method=ExtractionMethod.LOCAL,
        provider_id="local",
        attempts=(),
        edit_instruction=False,
        order_verdicts=None,
    )
    c1 = next(r for r in ledger.requirements if r.kind is RequirementKind.COUNT)
    c1_idx = ledger.requirements.index(c1)
    e2 = next(r for r in ledger.requirements if r.text == "the wire")
    ledger = _with_language_counts(ledger, (c1_idx, "birds", "total", 2, "single"))
    readings = ledger_count_readings(ledger)
    plan_payload = {
        "schema_version": "0.7",
        "stage": "audit_plan",
        "recommendation": "edit",
        "open_questions": [],
        "coverage_notes": "Keep check",
        "entities": [
            {
                "id": "ent_birds",
                "description": "birds",
                "visibility": "visible",
                "box_xyxy_norm": [0.1, 0.1, 0.9, 0.9],
            }
        ],
        "knowledge_decisions": [],
        "regions": [
            {
                "id": "R1",
                "kind": "existing",
                "target_entity_ids": ["ent_birds"],
                "sam_text": "birds",
                "selection": "count",
                "selection_count": 1,
                "selector_box_xyxy_norm": None,
                "parent_region_id": None,
                "box_xyxy_norm": None,
                "purpose": "Remove counted birds.",
            }
        ],
        "edits": [
            {
                "id": "E1",
                "region_ids": ["R1"],
                "target_entity_ids": ["ent_birds"],
                "operation": "remove",
                "requirement_ids": [c1.id],
                "reference_ids": [],
                "change_instruction": "Remove.",
                "preserve_content": [e2.text],
            }
        ],
        "retrieval_requests": [],
        "requirements": [
            {
                "id": r.id,
                "kind": r.kind.value,
                "text": r.text,
                "source": {
                    "kind": "user_prompt",
                    "ref": "original_prompt",
                    "span": r.text,
                    "start": r.source.start,
                    "end": r.source.end,
                },
                "depends_on": list(r.depends_on),
                "status": "violated" if r.id == c1.id else "satisfied",
                "evidence": "ok",
                "observation_type": "visible",
            }
            for r in ledger.requirements
        ],
    }
    plan = AuditPlan.validate_payload(
        plan_payload,
        context=AuditPlanValidationContext(original_prompt=raw, policy=CorrectionPolicy()),
    )
    with pytest.raises(CountRemovalError, match="count_removal_count_mismatch"):
        removal_task(
            plan,
            "R1",
            _make_candidates(5),
            width=32,
            height=32,
            readings=readings,
            tie_break_policy="refuse_ambiguous",
        )


def test_tie_break_policy_config_prompt_digest_mismatch_and_audit_revisions() -> None:
    assert COUNT_REMOVAL_TIE_BREAK_POLICIES == ("refuse_ambiguous", "select_eligible")
    assert COUNT_REMOVAL_EDIT_REVISION == "OBSERVATION_AUDIT_COUNT_V04"
    assert COUNT_REMOVAL_QUOTE_REVISION == "OBSERVATION_AUDIT_QUOTE_V04"
    assert "whole countable group" in _REMOVE_COUNT_TEXT
    assert "whole countable group" in _TARGET_QUOTE_TEXT

    with pytest.raises(ValidationError):
        AutomaticCountRemovalSettings.model_validate(
            {
                "max_concurrent_jobs": 1,
                "max_edits_per_job": 1,
                "max_removed_per_edit": 4,
                "request_timeout_seconds": 30.0,
                "max_schema_repairs": 1,
            }
        )
    with pytest.raises(ValidationError):
        AutomaticCountRemovalSettings.model_validate(
            {
                "max_concurrent_jobs": 1,
                "max_edits_per_job": 1,
                "max_removed_per_edit": 4,
                "request_timeout_seconds": 30.0,
                "max_schema_repairs": 1,
                "tie_break_policy": "pick_first",
            }
        )
    with pytest.raises(ValueError, match="tie-break policy"):
        CountRemovalLimits(15.0, 0, cast(Any, "pick_first"))
    with pytest.raises(ValueError, match="tie-break policy"):
        SupportAssemblyRequest(
            job_id="job1",
            source_image_id="src1",
            source_bytes=b"bytes",
            reviewed_plan=cast(Any, object()),
            capabilities=None,
            policy=CorrectionPolicy(),
            evidence=None,
            expected_sam_provenance=None,
            max_image_pixels=1024,
            sam_timeout_seconds=10.0,
            sam_max_candidates=4,
            count_removal_tie_break_policy=cast(Any, "pick_first"),
        )

    dev_payload = yaml.safe_load((WORKTREE_ROOT / "configs/dev.yaml").read_text(encoding="utf-8"))
    refuse_cfg = RuntimeSettings.model_validate(dev_payload)
    select_payload = yaml.safe_load(
        (WORKTREE_ROOT / "configs/dev.yaml").read_text(encoding="utf-8")
    )
    select_payload["correction"]["review"]["automatic_count_removal"]["tie_break_policy"] = (
        "select_eligible"
    )
    select_payload["requirement_planner"]["count_reader_failure_capture"]["enabled"] = True
    select_cfg = RuntimeSettings.model_validate(select_payload)
    assert refuse_cfg.model_dump_json() != select_cfg.model_dump_json()
    assert (
        refuse_cfg.correction.review.automatic_count_removal.tie_break_policy == "refuse_ambiguous"
    )
    assert (
        select_cfg.correction.review.automatic_count_removal.tie_break_policy == "select_eligible"
    )
    assert select_cfg.requirement_planner.count_reader_failure_capture.enabled is True

    raw, ledger = _birds_removal_ledger()
    birds_idx = next(i for i, r in enumerate(ledger.requirements) if r.text == "birds")
    count_idx = _count_index(ledger)
    ledger = _with_language_counts(ledger, (count_idx, "birds", "removed", 1, "single"))
    readings = ledger_count_readings(ledger)
    verdict = PromptCountVerdict(
        ledger.original_prompt_sha256,
        (ledger.requirements[birds_idx].id,),
        "removed",
        "single",
        1,
        None,
        (raw.index("one"), raw.index("one") + 3),
        (raw.index("birds"), raw.index("birds") + 5),
    )
    plan = _birds_validated_plan(raw, ledger, tie_verdicts=(verdict,))
    candidates = _make_candidates(5)
    refuse_task = removal_task(
        plan,
        plan.regions[0].id,
        candidates,
        width=32,
        height=32,
        readings=readings,
        tie_break_policy="refuse_ambiguous",
    )
    select_task = removal_task(
        plan,
        plan.regions[0].id,
        candidates,
        width=32,
        height=32,
        readings=readings,
        tie_break_policy="select_eligible",
    )
    assert refuse_task.payload["protocol_revision"] == COUNT_REMOVAL_SELECT_REVISION
    assert select_task.payload["protocol_revision"] == COUNT_REMOVAL_SELECT_ELIGIBLE_REVISION
    assert refuse_task.request_sha256 != select_task.request_sha256
    refuse_prompt, _ = render_selection_prompt(refuse_task, _source_manifest())
    assert "list fewer labels" in refuse_prompt.system_text

    mismatched_payload = replace(
        select_task,
        payload={**select_task.payload, "protocol_revision": COUNT_REMOVAL_SELECT_REVISION},
    )
    with pytest.raises(CountRemovalError, match="count_removal_plan_invalid"):
        render_selection_prompt(mismatched_payload, _source_manifest())


def test_concept_recorded_structural_containment() -> None:
    readings = {
        "m1": FieldCountReading(
            basis="removed",
            value=1,
            value_high=None,
            unit="single",
            noun="birds",
            digit_bound=False,
        )
    }
    assert concept_recorded(
        "birds",
        ("the birds",),
        ("m1",),
        readings,
        member_texts={"m1": "Remove one of the birds."},
    )
    assert not concept_recorded(
        "birds",
        ("cats",),
        ("m1",),
        readings,
        member_texts={"m1": "Remove one of the birds."},
    )
    assert not concept_recorded("birds", ("the birds",), ("m1",), readings, member_texts=None)


def test_count_reader_failure_capture_config_refusals() -> None:
    base = yaml.safe_load((WORKTREE_ROOT / "configs/dev.yaml").read_text(encoding="utf-8"))
    missing = {**base, "requirement_planner": dict(base["requirement_planner"])}
    missing["requirement_planner"].pop("count_reader_failure_capture")
    with pytest.raises(ValidationError):
        RuntimeSettings.model_validate(missing)

    overlap = {**base, "requirement_planner": dict(base["requirement_planner"])}
    overlap["requirement_planner"]["count_reader_failure_capture"] = {
        "enabled": True,
        "directory": base["requirement_planner"]["schema_failure_capture"]["directory"],
        "max_bytes": 4096,
    }
    with pytest.raises(ValidationError):
        RuntimeSettings.model_validate(overlap)

    outside = {**base, "requirement_planner": dict(base["requirement_planner"])}
    outside["requirement_planner"]["count_reader_failure_capture"] = {
        "enabled": True,
        "directory": "../outside",
        "max_bytes": 4096,
    }
    with pytest.raises(ValidationError):
        RuntimeSettings.model_validate(outside)

    for bad_capture in (
        {"enabled": "true", "directory": "./runs/cr-cap", "max_bytes": 4096},
        {"enabled": True, "directory": "./runs/cr-cap", "max_bytes": 0},
        {"enabled": True, "directory": "./runs/cr-cap", "max_bytes": True},
    ):
        with pytest.raises(ValidationError):
            CountReaderFailureCaptureSettings.model_validate(bad_capture)


def test_attack_a5_support_assembly_count_selection_policy_drift_and_unconfigured() -> None:
    raw, ledger = _birds_removal_ledger()
    count_idx = _count_index(ledger)
    birds_idx = next(i for i, r in enumerate(ledger.requirements) if r.text == "birds")
    ledger = _with_language_counts(ledger, (count_idx, "birds", "removed", 1, "single"))
    readings = ledger_count_readings(ledger)
    verdict = PromptCountVerdict(
        ledger.original_prompt_sha256,
        (ledger.requirements[birds_idx].id,),
        "removed",
        "single",
        1,
        None,
        (raw.index("one"), raw.index("one") + 3),
        (raw.index("birds"), raw.index("birds") + 5),
    )
    plan = _birds_validated_plan(raw, ledger, tie_verdicts=(verdict,))
    region_id = plan.regions[0].id
    req_id = ledger.requirements[count_idx].id
    candidates = _make_candidates(5)
    select_task = removal_task(
        plan,
        region_id,
        candidates,
        width=32,
        height=32,
        readings=readings,
        tie_break_policy="select_eligible",
    )
    plan_digest = canonical_plan_sha256(plan)
    replay = ReviewedPlanReplay(
        plan=plan,
        provenance=ReviewedPlanProvenance(
            replay_id="replay1",
            plan_id="plan1",
            evidence_source=PlannerEvidenceSource.CLAUDE_LIVE,
            planner_provider_id="claude",
            planner_model_id=MODEL_ID,
            prompt_revision="V06",
            prompt_sha256=ledger.original_prompt_sha256,
            source_sha256="a" * 64,
            config_sha256="b" * 64,
            plan_sha256=plan_digest,
            reviewed=True,
            frozen=True,
            reviewed_by="automatic_review",
        ),
    )
    carrier = carrier_from_ledger(ledger)
    union_digest = combine_masks(
        (base64.b64decode(candidates[1].mask_png_base64),), width=32, height=32
    ).sha256
    approval = PluralCandidateApproval(
        region_id=region_id,
        candidate_ids=tuple(c.candidate_id for c in candidates),
        sam_response_sha256="c" * 64,
        approve_envelope=False,
        count_selection=CountSelectionApproval(
            requirement_id=req_id,
            selection_count=1,
            selected_candidate_ids=("cand_2",),
            selected_mask_sha256s=(candidates[1].mask_sha256,),
            union_mask_sha256=union_digest,
            request_sha256=select_task.request_sha256,
            selection_evidence_sha256="d" * 64,
        ),
    )
    evidence = SupportAssemblyEvidence(
        evidence_id="ev1",
        plan_sha256=plan_digest,
        source_image_id="src1",
        source_sha256="a" * 64,
        config_sha256="b" * 64,
        policy_sha256="e" * 64,
        reviewed_by="automatic_review",
        reviewed=True,
        frozen=True,
        plural_candidates={region_id: approval},
        preview_artifact_id="preview1",
        preview_sha256="f" * 64,
        count_readings=carrier.readings,
        count_languages=carrier.languages,
        count_readings_sha256=carrier.digest(),
    )

    def _request(policy_val: Any) -> SupportAssemblyRequest:
        return SupportAssemblyRequest(
            job_id="job1",
            source_image_id="src1",
            source_bytes=b"pngbytes",
            reviewed_plan=replay,
            capabilities=None,
            policy=CorrectionPolicy(),
            evidence=evidence,
            expected_sam_provenance=None,
            max_image_pixels=4096,
            sam_timeout_seconds=10.0,
            sam_max_candidates=8,
            count_removal_tie_break_policy=policy_val,
        )

    unconfigured = _count_selection_problem(
        _request(None), region_id, candidates, width=32, height=32
    )
    assert unconfigured is not None
    assert unconfigured.status is SupportStatus.NEEDS_REVIEW
    assert unconfigured.reason == "count_removal_unconfigured"

    drifted = _count_selection_problem(
        _request("refuse_ambiguous"), region_id, candidates, width=32, height=32
    )
    assert drifted is not None
    assert drifted.status is SupportStatus.NEEDS_REVIEW
    assert drifted.reason == "count_selection_request_mismatch"

    matched = _count_selection_problem(
        _request("select_eligible"), region_id, candidates, width=32, height=32
    )
    assert matched is None


# ---------------------------------------------------------------------------
# Fix round 1 (t19rev findings) regressions
# ---------------------------------------------------------------------------


def _planner_reader_settings(capture_dir: str = "./runs/cr-cap") -> RequirementPlannerSettings:
    dev = yaml.safe_load((WORKTREE_ROOT / "configs/dev.yaml").read_text(encoding="utf-8"))
    raw_planner = dict(dev["requirement_planner"])
    raw_planner["planner_provider_id"] = "local"
    raw_planner["wire_revision"] = "v16"
    raw_planner["count_verdict"] = {"route": "reader"}
    raw_planner["language_fields"] = required_language_fields()
    raw_planner["count_reader_failure_capture"] = {
        "enabled": True,
        "directory": capture_dir,
        "max_bytes": 65536,
    }
    return RequirementPlannerSettings.model_validate(raw_planner)


def test_fix1_concept_recorded_rejects_mid_word_span_even_when_equal() -> None:
    same_mid = {
        "m1": FieldCountReading(
            basis="total",
            value=2,
            value_high=None,
            unit="single",
            noun="up",
            digit_bound=False,
        )
    }
    full_noun = {
        "m1": FieldCountReading(
            basis="total",
            value=2,
            value_high=None,
            unit="single",
            noun="cups",
            digit_bound=False,
        )
    }
    assert not concept_recorded("cups", ("up",), ("m1",), same_mid, member_texts={"m1": "two cups"})
    assert not concept_recorded(
        "cups", ("up",), ("m1",), full_noun, member_texts={"m1": "two cups"}
    )
    assert concept_recorded("cups", ("cups",), ("m1",), full_noun, member_texts={"m1": "two cups"})


@pytest.mark.parametrize(
    ("quantity_quote", "noun_quote"),
    [("ne", "birds"), ("one", "ir"), ("ne", "ir")],
)
def test_fix2_count_reader_rejects_mid_word_quotes_with_closed_code(
    quantity_quote: str, noun_quote: str
) -> None:
    assert "quote_unclean_cut" in COUNT_READER_REJECTION_CODES
    raw, ledger = _birds_removal_ledger()
    targets = count_targets(ledger)

    def reply_fn(call: dict[str, Any]) -> NegationJudgeReply:
        req = json.loads(call["user_text"])
        body = json.dumps(
            {
                "request_sha256": req["request_sha256"],
                "count_request_sha256": req["count_request_sha256"],
                "verdicts": [],
                "counts": [
                    {
                        "count_id": "C1",
                        "reading": {
                            "basis": "removed",
                            "value": 1,
                            "unit": "single",
                            "quantity_quote": quantity_quote,
                            "noun_quote": noun_quote,
                        },
                    }
                ],
            }
        )
        return NegationJudgeReply(
            body, hashlib.sha256(body.encode()).hexdigest(), MODEL_ID, MODEL_ID
        )

    reader = CountReader(
        _ScriptedCountJudge(reply_fn),
        prompt=raw,
        job_id="fix2-reader",
        model=MODEL_ID,
        targets=targets,
        max_reply_bytes=65536,
    )
    run_negation_judgement(
        reader,
        questions=(),
        request_text=raw,
        ledger=ledger,
        timeout_seconds=10.0,
        owner_run_id="job.negation",
        count_enabled=True,
    )
    assert reader.rejection_codes == ("quote_unclean_cut",)
    assert reader.verdicts == ()
    assert reader.failed_reply_content is not None


def test_fix2_bound_edit_counts_and_require_reviewed_second_reader_reject_mid_word_spans() -> None:
    raw, ledger = _birds_removal_ledger()
    digest = ledger.original_prompt_sha256
    assert inspect.signature(BoundEditCount.agrees_with).parameters["prompt"].default is (
        inspect.Parameter.empty
    )

    ne_span = (raw.index("ne"), raw.index("ne") + 2)
    ir_span = (raw.index("ir"), raw.index("ir") + 2)
    birds_id = next(r.id for r in ledger.requirements if r.text == "birds")
    mid_claim = BoundEditCount(
        requirement_id=ledger.bound_edit_counts[0].requirement_id,
        target_ids=(birds_id,),
        basis="removed",
        value=1,
        quantity_span=ne_span,
        noun_span=ir_span,
    )
    mid_verdict = PromptCountVerdict(
        digest, (birds_id,), "removed", "single", 1, None, ne_span, ir_span
    )
    assert not mid_claim.agrees_with(digest, mid_verdict, raw)
    assert not ledger.bound_edit_counts[0].agrees_with(digest, mid_verdict, raw + " ")

    with pytest.raises(TypeError):
        mid_claim.agrees_with(digest, mid_verdict)  # type: ignore[call-arg]

    mid_body = _v6_payload(
        _v6_item("birds", "entity", left_context="five ", right_context=" near"),
        _v6_item(
            "Remove one of the five birds",
            "count",
            role="counted_removal",
            change_kind="object_remove",
            depends_on=[0],
            left_context="",
            right_context=" near",
            count_basis="removed",
            count_value=1,
            count_unit="single",
            count_quote="ne",
            count_noun_quote="ir",
        ),
        _v6_item("the wire", "entity", role="retained", left_context="near ", right_context="."),
        non_visual=[
            {"segment": 0, "excerpt": "near", "left_context": "birds ", "right_context": " the"}
        ],
    )
    mid_ledger = ledger_from_planner_payload(
        original=_envelope(raw),
        enhanced=None,
        payload=decode_planner_reply(mid_body, "v16"),
        extraction_method=ExtractionMethod.CLAUDE,
        provider_id="claude",
        attempts=(),
        edit_instruction=True,
        order_verdicts=None,
        stage_count_review=False,
    )
    assert mid_ledger.coverage_verdict is CoverageVerdict.NEEDS_REVIEW
    assert any(item.code == EDIT_COUNT_VERDICT_REQUIRED for item in mid_ledger.diagnostics)

    planner = _planner_reader_settings()

    def make_reader_judge(qty_quote: str, noun_quote: str) -> _ScriptedCountJudge:
        def reply_fn(call: dict[str, Any]) -> NegationJudgeReply:
            req = json.loads(call["user_text"])
            verdicts = [
                {"keyword_id": q["keyword_id"], "verdict": "affirmed", "reason": "ok"}
                for q in req.get("keywords", [])
            ]
            body = json.dumps(
                {
                    "request_sha256": req["request_sha256"],
                    "count_request_sha256": req["count_request_sha256"],
                    "verdicts": verdicts,
                    "counts": [
                        {
                            "count_id": "C1",
                            "reading": {
                                "basis": "removed",
                                "value": 1,
                                "unit": "single",
                                "quantity_quote": qty_quote,
                                "noun_quote": noun_quote,
                            },
                        }
                    ],
                }
            )
            return NegationJudgeReply(
                body, hashlib.sha256(body.encode()).hexdigest(), MODEL_ID, MODEL_ID
            )

        return _ScriptedCountJudge(reply_fn)

    assert (
        require_reviewed_second_reader(
            planner,
            ledger,
            request_text=raw,
            parent_job_id="parent-ok",
            second_reader=make_reader_judge("one", "birds"),
            request_allow_cloud=False,
            count_reader_model=MODEL_ID,
        )
        is True
    )

    with pytest.raises(OperatorReviewError, match=EDIT_COUNT_VERDICT_REQUIRED):
        require_reviewed_second_reader(
            planner,
            ledger,
            request_text=raw,
            parent_job_id="parent-mid-reader",
            second_reader=make_reader_judge("ne", "ir"),
            request_allow_cloud=False,
            count_reader_model=MODEL_ID,
        )

    forged_mid_ledger = ledger.model_copy(update={"bound_edit_counts": (mid_claim,)})
    with pytest.raises(OperatorReviewError, match=EDIT_COUNT_VERDICT_REQUIRED):
        require_reviewed_second_reader(
            planner,
            forged_mid_ledger,
            request_text=raw,
            parent_job_id="parent-mid-claim",
            second_reader=make_reader_judge("one", "birds"),
            request_allow_cloud=False,
            count_reader_model=MODEL_ID,
        )


def test_fix3_count_removal_task_and_removal_task_require_explicit_tie_break_policy() -> None:
    assert (
        inspect.signature(CountRemovalTask).parameters["tie_break_policy"].default
        is inspect.Parameter.empty
    )
    assert (
        inspect.signature(removal_task).parameters["tie_break_policy"].default
        is inspect.Parameter.empty
    )

    raw, ledger = _birds_removal_ledger()
    birds_idx = next(i for i, r in enumerate(ledger.requirements) if r.text == "birds")
    count_idx = _count_index(ledger)
    ledger = _with_language_counts(ledger, (count_idx, "birds", "removed", 1, "single"))
    readings = ledger_count_readings(ledger)
    verdict = PromptCountVerdict(
        ledger.original_prompt_sha256,
        (ledger.requirements[birds_idx].id,),
        "removed",
        "single",
        1,
        None,
        (raw.index("one"), raw.index("one") + 3),
        (raw.index("birds"), raw.index("birds") + 5),
    )
    plan = _birds_validated_plan(raw, ledger, tie_verdicts=(verdict,))
    candidates = _make_candidates(5)

    with pytest.raises(TypeError):
        removal_task(  # type: ignore[call-arg]
            plan,
            plan.regions[0].id,
            candidates,
            width=32,
            height=32,
            readings=readings,
        )

    with pytest.raises(TypeError):
        CountRemovalTask(  # type: ignore[call-arg]
            region_id=plan.regions[0].id,
            requirement_id=ledger.requirements[count_idx].id,
            selection_count=1,
            candidate_ids=tuple(item.candidate_id for item in candidates),
            labels=tuple(f"c{idx}" for idx in range(1, 6)),
            mask_sha256s=tuple(item.mask_sha256 for item in candidates),
            payload={},
            request_sha256="a" * 64,
        )

    for bad_policy in ("invalid_policy", None, 123):
        with pytest.raises(CountRemovalError, match="count_removal_plan_invalid"):
            removal_task(
                plan,
                plan.regions[0].id,
                candidates,
                width=32,
                height=32,
                readings=readings,
                tie_break_policy=cast(Any, bad_policy),
            )
        with pytest.raises(CountRemovalError, match="count_removal_plan_invalid"):
            CountRemovalTask(
                region_id=plan.regions[0].id,
                requirement_id=ledger.requirements[count_idx].id,
                selection_count=1,
                candidate_ids=tuple(item.candidate_id for item in candidates),
                labels=tuple(f"c{idx}" for idx in range(1, 6)),
                mask_sha256s=tuple(item.mask_sha256 for item in candidates),
                payload={},
                request_sha256="a" * 64,
                tie_break_policy=cast(Any, bad_policy),
            )


@pytest.mark.parametrize("mode", ["negation_failure", "count_rejection"])
@pytest.mark.asyncio
async def test_fix4_judge_and_repair_captures_non_empty_replies_and_model_identity(
    tmp_path: Path, mode: str
) -> None:
    raw, ledger = _birds_removal_ledger()
    wire_req = next(r for r in ledger.requirements if r.text == "the wire")
    kw = GenerationKeyword(
        keyword_id="kw1",
        requirement_id=wire_req.id,
        ledger_requirement_id=wire_req.id,
        source="original",
        query="the wire",
        status="request",
        subject="wire",
        source_span=(wire_req.source.start or 0, wire_req.source.end or len(raw)),
    )
    before = GenerationKeywordSet(
        keywords=(kw,),
        excluded=(),
        failure=None,
        ledger_sha256=ledger.sha256,
        keyword_source="original",
        enhanced_keywords_source="none",
        enhanced_planner_calls=0,
        original_prompt_sha256=ledger.original_prompt_sha256,
        enhanced_prompt_sha256=None,
    )
    capture_dir = f"./runs/cr-cap-{mode}"
    planner_settings = _planner_reader_settings(capture_dir)
    capture = count_reader_failure_capture_from_settings(
        ProjectPaths(root=tmp_path), planner_settings
    )
    assert capture is not None

    sent_bodies: list[str] = []

    def reply_fn(call: dict[str, Any]) -> NegationJudgeReply:
        req = json.loads(call["user_text"])
        bad_request_sha = "0" * 64 if mode == "negation_failure" else req["request_sha256"]
        qty = "one" if mode == "negation_failure" else "ne"
        noun = "birds" if mode == "negation_failure" else "ir"
        body = json.dumps(
            {
                "request_sha256": bad_request_sha,
                "count_request_sha256": req["count_request_sha256"],
                "verdicts": [
                    {"keyword_id": q["keyword_id"], "verdict": "affirmed", "reason": "ok"}
                    for q in req.get("keywords", [])
                ],
                "counts": [
                    {
                        "count_id": "C1",
                        "reading": {
                            "basis": "removed",
                            "value": 1,
                            "unit": "single",
                            "quantity_quote": qty,
                            "noun_quote": noun,
                        },
                    }
                ],
            }
        )
        sent_bodies.append(body)
        return NegationJudgeReply(
            body, hashlib.sha256(body.encode()).hexdigest(), MODEL_ID, MODEL_ID
        )

    judge = _ScriptedCountJudge(reply_fn)
    gen_settings = pipeline_settings()
    stages = ProductionGenerationStages(
        settings=gen_settings,
        planner_settings=planner_settings,
        planner=cast(Any, object()),
        enhancer=None,
        clients=cast(Any, lambda _g: None),
        retrieval_client_factory=lambda: None,
        verifier=real_verifier(ScriptedTransport()),
        judge=None,
        dino_factory=lambda: None,
        prompt_budgets=word_budget_factory(gen_settings),
        second_reader=judge,
        second_reader_identity={"model_id": MODEL_ID},
        count_reader_capture=capture,
    )
    job_id = "gen-0123456789abcdef01234567"
    context = StageContext(
        job_id=job_id,
        submission=resolved_submission(raw, None, 1, "flux2-klein", None, False),
        deadline_monotonic=1e12,
        cancelled=lambda: False,
    )
    count_reader = stages._prompt_count_reader(context, ledger)
    assert count_reader is not None

    await stages._judge_and_repair(
        context,
        ledger,
        before,
        identity=("claude", MODEL_ID),
        merged=None,
        count_reader=count_reader,
    )
    assert count_reader.verdicts == ()
    assert len(count_reader.replies) == 1

    saved_files = list((tmp_path / "runs" / f"cr-cap-{mode}").glob("*.json"))
    assert len(saved_files) == 1
    captured = json.loads(saved_files[0].read_text(encoding="utf-8"))
    assert captured["schema_version"] == COUNT_READER_CAPTURE_SCHEMA_VERSION
    assert captured["model_id"] == MODEL_ID
    assert captured["model_identity"] == MODEL_ID
    assert captured["response_text"] == sent_bodies[0]
    if mode == "count_rejection":
        assert "quote_unclean_cut" in captured["rejection_codes"]
    else:
        assert captured["rejection_codes"]


@pytest.mark.parametrize("entity_span_rows", [False, True])
def test_count_reader_preserves_caller_system_text_for_generation_segments(
    entity_span_rows: bool,
) -> None:
    raw, ledger = _birds_removal_ledger()
    targets = count_targets(ledger)
    wire_req = next(r for r in ledger.requirements if r.text == "the wire")
    assert wire_req.source.start is not None and wire_req.source.end is not None
    kw = GenerationKeyword(
        keyword_id="kw1",
        requirement_id=wire_req.id,
        ledger_requirement_id=wire_req.id,
        source="original",
        query="the wire",
        status="request",
        subject="wire",
        source_span=(wire_req.source.start, wire_req.source.end),
        entity_span_query="wire" if entity_span_rows else None,
        entity_span=(raw.index("wire"), raw.index("wire") + 4) if entity_span_rows else None,
    )
    keyword_set = GenerationKeywordSet(
        keywords=(kw,),
        excluded=(),
        failure=None,
        ledger_sha256=ledger.sha256,
        keyword_source="original",
        enhanced_keywords_source="none",
        enhanced_planner_calls=0,
        original_prompt_sha256=ledger.original_prompt_sha256,
        enhanced_prompt_sha256=None,
    )

    def reply_fn(call: dict[str, Any]) -> NegationJudgeReply:
        req = json.loads(call["user_text"])
        assert req["segments"]
        assert "keywords" not in req and "requirements" not in req
        body = json.dumps(
            {
                "request_sha256": req["request_sha256"],
                "count_request_sha256": req["count_request_sha256"],
                "verdicts": [{"id": seg["id"], "verdict": "affirmed"} for seg in req["segments"]],
                "counts": [
                    {
                        "count_id": "C1",
                        "reading": {
                            "basis": "removed",
                            "value": 1,
                            "unit": "single",
                            "quantity_quote": "one",
                            "noun_quote": "birds",
                        },
                    }
                ],
            }
        )
        return NegationJudgeReply(
            body, hashlib.sha256(body.encode()).hexdigest(), MODEL_ID, MODEL_ID
        )

    judge = _ScriptedCountJudge(reply_fn)
    reader = CountReader(
        judge,
        prompt=raw,
        job_id="gen-seg-count",
        model=MODEL_ID,
        targets=targets,
        max_reply_bytes=65536,
    )
    verifier = reader_as_verifier(reader, request_sha256=keyword_set.original_prompt_sha256)
    outcome = judge_segments(
        keyword_set,
        prompt=raw,
        exposed=frozenset(),
        verifier=verifier,
        owner_run_id="job.gen-seg",
        timeout_seconds=10.0,
        remaining_seconds=lambda: 10.0,
        cancelled=lambda: False,
        entity_span_rows=entity_span_rows,
        count_enabled=True,
    )
    assert outcome.failure is None
    expected_verdicts = (
        {"kw1": "affirmed", "entity:kw1": "affirmed"} if entity_span_rows else {"kw1": "affirmed"}
    )
    assert outcome.verdicts == expected_verdicts
    assert len(reader.verdicts) == 1
    assert reader.verdicts[0].basis == "removed"
    assert reader.verdicts[0].value == 1
    assert reader.rejection_codes == ()
    assert len(judge.calls) == 1
    system_sent = judge.calls[0]["system_text"]
    expected_system = _ENTITY_JUDGE_SYSTEM if entity_span_rows else _JUDGE_SYSTEM
    assert system_sent.startswith(expected_system)
    assert not system_sent.startswith(_COUNT_ONLY_SYSTEM)
    assert "leave verdicts as []" not in system_sent
    assert _COUNT_ONLY_SYSTEM not in system_sent


@pytest.mark.parametrize(
    "extra_fields",
    [
        {"segments": []},
        {"keywords": [], "requirements": [], "segments": []},
    ],
)
def test_count_reader_uses_count_only_system_when_segments_empty(
    extra_fields: dict[str, Any],
) -> None:
    raw, ledger = _birds_removal_ledger()
    targets = count_targets(ledger)
    digest = ledger.original_prompt_sha256

    def reply_fn(call: dict[str, Any]) -> NegationJudgeReply:
        req = json.loads(call["user_text"])
        body = json.dumps(
            {
                "request_sha256": req["request_sha256"],
                "count_request_sha256": req["count_request_sha256"],
                "verdicts": [],
                "counts": [
                    {
                        "count_id": "C1",
                        "reading": {
                            "basis": "removed",
                            "value": 1,
                            "unit": "single",
                            "quantity_quote": "one",
                            "noun_quote": "birds",
                        },
                    }
                ],
            }
        )
        return NegationJudgeReply(
            body, hashlib.sha256(body.encode()).hexdigest(), MODEL_ID, MODEL_ID
        )

    judge = _ScriptedCountJudge(reply_fn)
    reader = CountReader(
        judge,
        prompt=raw,
        job_id="gen-seg-empty",
        model=MODEL_ID,
        targets=targets,
        max_reply_bytes=65536,
    )
    user_payload = {"request_text": raw, "request_sha256": digest, **extra_fields}
    response_schema = {
        "type": "object",
        "additionalProperties": False,
        "required": ["request_sha256", "verdicts"],
        "properties": {
            "request_sha256": {"type": "string", "enum": [digest]},
            "verdicts": {"type": "array", "minItems": 0, "maxItems": 0},
        },
    }
    reader(
        system_text=_JUDGE_SYSTEM,
        user_text=json.dumps(user_payload),
        owner_run_id="job.empty-seg",
        response_schema=response_schema,
        timeout_seconds=10.0,
    )
    assert len(judge.calls) == 1
    system_sent = judge.calls[0]["system_text"]
    assert system_sent.startswith(_COUNT_ONLY_SYSTEM)
    assert "leave verdicts as []" in system_sent
    assert _JUDGE_SYSTEM not in system_sent
    assert len(reader.verdicts) == 1
    assert reader.verdicts[0].basis == "removed"
    assert reader.verdicts[0].value == 1
    assert reader.rejection_codes == ()
