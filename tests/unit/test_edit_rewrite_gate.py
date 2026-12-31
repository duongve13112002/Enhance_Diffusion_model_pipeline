"""The edit gate binds an admitted model-written edit prompt (R3-MERGED-VLM M3b).

Pre-mortem classes 1 (Unicode and image indexes), 5 (digest binding), 6 (leak order and span),
7 (budget fit) and the byte-identity class, on the gate seam. The merged reply is the labelled
``MergedVlmDouble``; the structured admission check is the real one (a reply equal to a
structured original), and a patched check is used only to prove the order of the checks.
Nothing here is live evidence of a model.
"""

from __future__ import annotations

import asyncio
import hashlib
from pathlib import Path
from typing import Any

import pytest
from hypothesis import example, given, settings
from hypothesis import strategies as st
from pydantic import ValidationError

from image_correction import merged_vlm_edit
from image_correction.auto_reference_evidence import AutoReferenceEvidence
from image_correction.correction_gate import (
    CorrectionReviewBundle,
    PreEditorOutcome,
    PreEditorStatus,
    RequirementAuditCoordinator,
    _validate_bundle_integrity,
)
from image_correction.editor_contracts import (
    KEEP_LAYOUT_TEXT,
    KEEP_POSE_TEXT,
    RewrittenIntent,
    rewritten_intent_lines,
)
from image_correction.merged_reference_leak import REFERENCE_TEXT_LEAK
from image_correction.merged_vlm_contract import RetrievedConcept
from image_correction.merged_vlm_edit import (
    ADMITTED,
    BOUND,
    NOT_ADMITTED,
    REWRITE_BUDGET_EXCEEDED,
    REWRITE_IMAGE_INDEX,
    REWRITE_TEXT_UNSAFE,
    STRUCTURED_INCOMPLETE,
    EditRewriteBinding,
    MergedEditPlan,
    MergedEditPlanner,
    apply_rewrite_fit,
    withdraw_rewrite,
)
from image_correction.merged_vlm_service import MergedStep
from image_correction.prompts import PromptFormat
from tests.unit.merged_vlm_service_doubles import (
    FAST,
    LEAK_SPAN,
    TARGET,
    TransportDouble,
    fast_planning,
    oracle,
    service_for,
)
from tests.unit.test_correction_gate import ScriptedAuditor
from tests.unit.test_merged_vlm_gate_wiring import CAT, _base_planner, _invocation

ORIGINAL = "entity:cat"
LONG_CAT = RetrievedConcept(
    "cat_c", "Cat", "A domestic cat with thick orange stripes and bright green eyes."
)


def gate_for(
    transport: TransportDouble,
    *,
    concepts: tuple[RetrievedConcept, ...] = (CAT,),
    span: int = LEAK_SPAN,
    fit: Any = None,
    mode: str = "edit",
    candidate_check: Any = "structured_only",
) -> tuple[RequirementAuditCoordinator, ScriptedAuditor]:
    auditor = ScriptedAuditor(mode=mode)

    class CataloguePlannerDouble(MergedEditPlanner):
        """Labelled explicit catalogue contract fixture, never production raw-prompt lookup."""

        async def plan(self, planning):
            outcome = await self.service.run(
                MergedStep(
                    mode="edit",
                    job_id=planning.request_id,
                    original=planning.original_prompt,
                    enhanced=planning.enhanced_prompt,
                    source_image=planning.source_image,
                    concepts=concepts,
                    target=TARGET,
                    allow_cloud=planning.allow_cloud,
                    escalation_job_id=planning.escalation_job_id,
                    edit_instruction=planning.edit_instruction,
                )
            )
            return MergedEditPlan(
                planning=outcome.planning,
                outcome=outcome,
                concepts=concepts,
                concepts_unbound=False,
            )

    step = CataloguePlannerDouble(
        service=service_for(
            transport, planning=fast_planning(), candidate_check=candidate_check, **FAST
        ),
        target=TARGET,
        leak_min_span_bytes=span,
        candidate_check=candidate_check,
    )
    gate = RequirementAuditCoordinator(
        planner=_base_planner(), auditor=auditor, merged=step, rewrite_fit_check=fit
    )
    return gate, auditor


def run_gate(
    tmp_path: Path,
    reply: str | None,
    *,
    original: str = ORIGINAL,
    fmt: PromptFormat = PromptFormat.TAGS,
    **options: Any,
) -> PreEditorOutcome:
    gold = {"cat_c": "wanted"}
    script = oracle(gold) if reply is None else oracle(gold, prompt=reply)
    gate, _ = gate_for(TransportDouble(default=script), **options)
    return asyncio.run(gate.run(_invocation(tmp_path, original, fmt)))


def bundle_sha(bundle: CorrectionReviewBundle) -> str:
    # The digest the review store computes over the bundle bytes (``review_bundle_sha256``).
    return hashlib.sha256(bundle.model_dump_json().encode("utf-8")).hexdigest()


# ----------------------------------------------------------------------------- binding


def test_an_equivalent_rewrite_is_bound_into_the_review_bundle(tmp_path: Path) -> None:
    outcome = run_gate(tmp_path, ORIGINAL)

    assert outcome.status is PreEditorStatus.AWAITING_REVIEW
    bundle = outcome.review_bundle
    assert bundle is not None and bundle.edit_rewrite is not None
    binding = bundle.edit_rewrite
    evidence = outcome.merged_edit_rewrite
    assert evidence is not None and evidence.status == BOUND
    assert evidence.reason == "preservation_proven"
    assert (
        evidence.prompt_sha256 == binding.text_sha256 == hashlib.sha256(b"entity:cat").hexdigest()
    )
    assert binding.text == "entity:cat"
    assert binding.ledger_sha256 == bundle.ledger_sha256
    assert binding.original_prompt_sha256 == bundle.original_prompt_sha256
    # Row 409: the permissions are the policy's as the gate saw them; the code derives the lines.
    assert (binding.allow_pose_change, binding.allow_layout_change) == (False, False)
    lines = rewritten_intent_lines(binding.intent())
    assert KEEP_POSE_TEXT in lines and KEEP_LAYOUT_TEXT in lines
    assert binding.leak_min_span_bytes == LEAK_SPAN


def test_modified_edit_rewrite_fails_bundle_sha256(tmp_path: Path) -> None:
    """Class 5: any change of the bound rewrite changes the digest every authorization stores."""

    bundle = run_gate(tmp_path, ORIGINAL).review_bundle
    assert bundle is not None and bundle.edit_rewrite is not None
    binding = bundle.edit_rewrite
    plain = bundle_sha(bundle)

    variants = {
        "removed": None,
        "pose_permission": binding.model_copy(update={"allow_pose_change": True}),
        "layout_permission": binding.model_copy(update={"allow_layout_change": True}),
        "check_reason": binding.model_copy(update={"check_reason": "ledger_equivalence_verified"}),
        "leak_span": binding.model_copy(update={"leak_min_span_bytes": LEAK_SPAN + 1}),
    }
    digests = {
        name: bundle_sha(bundle.model_copy(update={"edit_rewrite": value}))
        for name, value in variants.items()
    }

    assert plain not in digests.values()
    assert len(set(digests.values())) == len(digests)
    # The bundle bytes are deterministic: the same run twice binds the same digest.
    again = run_gate(tmp_path, ORIGINAL).review_bundle
    assert again is not None and bundle_sha(again) == plain


def test_a_bundle_whose_rewrite_belongs_to_another_ledger_or_prompt_is_refused(
    tmp_path: Path,
) -> None:
    bundle = run_gate(tmp_path, ORIGINAL).review_bundle
    assert bundle is not None and bundle.edit_rewrite is not None

    _validate_bundle_integrity(bundle)
    for field in ("ledger_sha256", "original_prompt_sha256"):
        forged = bundle.model_copy(
            update={"edit_rewrite": bundle.edit_rewrite.model_copy(update={field: "f" * 64})}
        )
        with pytest.raises(ValueError, match="edit rewrite does not match"):
            _validate_bundle_integrity(forged)


def test_a_rewrite_beside_automatic_reference_evidence_is_refused_by_the_integrity_check(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """F5: no rewrite is ever bound beside automatic reference synthesis (defence in depth)."""

    from image_correction import correction_gate

    bundle = run_gate(tmp_path, ORIGINAL).review_bundle
    assert bundle is not None and bundle.edit_rewrite is not None
    # The auto-reference binding check is out of scope here: it returns the audited plan digest.
    monkeypatch.setattr(
        correction_gate, "_validate_auto_reference_binding", lambda *_a: bundle.audit_plan_sha256
    )
    evidence = AutoReferenceEvidence(
        schema_version="auto-reference-evidence-v1",
        trigger="on_vlm_mismatch",
        ledger_sha256=bundle.ledger_sha256,
        destination="local",
        keywords=(),
        excluded=(),
        audit_calls=0,
        cap_reasons=(),
    )
    with_auto = bundle.model_copy(update={"auto_references": evidence})
    without_rewrite = with_auto.model_copy(update={"edit_rewrite": None})

    _validate_bundle_integrity(without_rewrite)
    with pytest.raises(ValueError, match="edit rewrite does not match the bundle"):
        _validate_bundle_integrity(with_auto)


@pytest.mark.parametrize("invalid", [object(), {"model_text_reading": None}])
def test_bundle_schema_refuses_untyped_or_incomplete_automatic_evidence(tmp_path, invalid):
    bundle = run_gate(tmp_path, ORIGINAL).review_bundle
    assert bundle is not None
    payload = bundle.model_dump(mode="python") | {"auto_references": invalid}
    with pytest.raises(ValidationError, match="auto_references"):
        CorrectionReviewBundle.model_validate(payload)


@pytest.mark.parametrize(
    "mutate",
    [
        lambda record: {**record, "text": "entity:dog"},
        lambda record: {**record, "text_sha256": "0" * 64},
        lambda record: {**record, "text": "image 2 plus"},
        lambda record: {**record, "text": "two\nlines"},
        lambda record: {**record, "check_reason": "something_else"},
        lambda record: {**record, "leak_min_span_bytes": 0},
        lambda record: {**record, "extra_field": 1},
        lambda record: {**record, "allow_pose_change": "false"},
    ],
)
def test_a_durable_binding_that_was_tampered_with_is_refused_on_reload(
    tmp_path: Path, mutate: Any
) -> None:
    bundle = run_gate(tmp_path, ORIGINAL).review_bundle
    assert bundle is not None and bundle.edit_rewrite is not None
    record = bundle.edit_rewrite.model_dump(mode="json")

    with pytest.raises(ValidationError):
        EditRewriteBinding.model_validate(mutate(record))


def test_a_refused_rewrite_leaves_the_bundle_bytes_as_they_were(tmp_path: Path) -> None:
    """Byte identity: the bundle of a refused or absent rewrite has no rewrite key at all."""

    for reply in ("entity:dog", "a bold red cat on a throne"):
        outcome = run_gate(tmp_path, reply)
        bundle = outcome.review_bundle
        assert bundle is not None and bundle.edit_rewrite is None
        assert "edit_rewrite" not in bundle.model_dump_json()
        evidence = outcome.merged_edit_rewrite
        assert evidence is not None and evidence.status != BOUND
        assert "edit_rewrite" not in outcome.model_dump_json().replace("merged_edit_rewrite", "")


def test_an_admitted_rewrite_on_an_outcome_without_a_bundle_stays_admitted(
    tmp_path: Path,
) -> None:
    outcome = run_gate(tmp_path, ORIGINAL, mode="no_op")

    assert outcome.review_bundle is None and outcome.status is PreEditorStatus.NO_OP
    evidence = outcome.merged_edit_rewrite
    assert evidence is not None and evidence.status == ADMITTED


# ----------------------------------------------------------------------------- refusal classes


@pytest.mark.parametrize(
    ("reply", "reason"),
    [
        (f"entity:cat{chr(0x200B)}", REWRITE_TEXT_UNSAFE),
        (f"entity:cat{chr(0x202E)}", REWRITE_TEXT_UNSAFE),
        ("entity:cat {{REWRITE}}", REWRITE_TEXT_UNSAFE),
        ("entity:cat }}", REWRITE_TEXT_UNSAFE),
        ("entity:cat in image 2", REWRITE_IMAGE_INDEX),
        ("entity:cat as in Picture 1", REWRITE_IMAGE_INDEX),
    ],
)
def test_edit_rewrite_refuses_zero_width_bidi_tag_and_image_index_tokens(
    tmp_path: Path, reply: str, reason: str
) -> None:
    outcome = run_gate(tmp_path, reply)

    evidence = outcome.merged_edit_rewrite
    assert evidence is not None and evidence.status == NOT_ADMITTED
    assert evidence.reason == reason
    assert evidence.prompt_sha256 == hashlib.sha256(reply.encode("utf-8")).hexdigest()
    bundle = outcome.review_bundle
    assert bundle is not None and bundle.edit_rewrite is None
    assert reply not in outcome.model_dump_json()


@pytest.mark.parametrize(
    "stated",
    [
        [{"index": 1, "quote": "entity"}],
        [{"index": 2, "quote": "cat"}],
        [{"index": 7, "quote": "không có trong văn bản"}],
    ],
)
def test_a_rewrite_whose_reply_states_an_image_number_is_refused_in_any_wording(
    tmp_path: Path, stated: list[dict[str, object]]
) -> None:
    # The reply equals the original, so only the model's own statement can refuse it; the quote
    # is not judged here (a stated reference refuses like a tag does, in any language).
    script = oracle({"cat_c": "wanted"}, prompt=ORIGINAL, image_references=stated)
    gate, _ = gate_for(TransportDouble(default=script))

    outcome = asyncio.run(gate.run(_invocation(tmp_path, ORIGINAL, PromptFormat.TAGS)))

    evidence = outcome.merged_edit_rewrite
    assert evidence is not None and evidence.status == NOT_ADMITTED
    assert evidence.reason == REWRITE_IMAGE_INDEX
    assert outcome.review_bundle is not None and outcome.review_bundle.edit_rewrite is None


def test_a_tag_block_reply_never_becomes_a_prompt_at_all(tmp_path: Path) -> None:
    # tasks/archive/closed-20261231/R3_AUDIT_FIX_A2_TASK.md:165-166, decision 630: unavailable model
    # coverage requires review.
    outcome = run_gate(tmp_path, "entity:cat\U000e0041")

    assert outcome.status is PreEditorStatus.NEEDS_REVIEW
    assert "merged_vlm_unavailable:prompt_invalid" in outcome.reason_codes
    assert outcome.merged_edit_rewrite is None
    assert outcome.review_bundle is None


def test_a_rewrite_that_is_not_equivalent_to_the_ledger_is_refused_with_its_closed_reason(
    tmp_path: Path,
) -> None:
    outcome = run_gate(tmp_path, "entity:dog")

    evidence = outcome.merged_edit_rewrite
    assert evidence is not None and evidence.status == NOT_ADMITTED
    # PM decision pending user review: did A2 supersede M3c's structured tag equivalence?
    assert evidence.reason == STRUCTURED_INCOMPLETE
    assert outcome.review_bundle is not None and outcome.review_bundle.edit_rewrite is None


def test_a_rewrite_that_only_differs_in_whitespace_is_refused_not_collapsed(
    tmp_path: Path,
) -> None:
    # PM decision pending user review: did A2 supersede M3c's structured tag equivalence?
    outcome = run_gate(tmp_path, "  entity:cat\t")

    evidence = outcome.merged_edit_rewrite
    assert evidence is not None and evidence.status == NOT_ADMITTED
    assert evidence.reason == STRUCTURED_INCOMPLETE
    assert outcome.review_bundle is not None and outcome.review_bundle.edit_rewrite is None


@pytest.mark.parametrize(
    "prompt",
    ["Cho bé cầm một tô phở", "赤い猫を描いて", "लाल बिल्ली", "قطة حمراء", "Roter Kater, bitte"],
)
def test_a_natural_language_prompt_of_any_script_is_never_bound_without_proof(
    tmp_path: Path, prompt: str
) -> None:
    """Many languages, no per-language rules: an unproven rewrite leaves the plan as it is.

    The model-planned ledger of a natural-language prompt is not a structured one, so the
    strict check cannot prove equivalence yet (a model-checked admission is a later, separately
    measured option); the plan's own instruction stands and the reason is closed.
    """

    outcome = run_gate(tmp_path, None, original=prompt, fmt=PromptFormat.NATURAL_LANGUAGE)

    evidence = outcome.merged_edit_rewrite
    if evidence is None:
        # The double's plan did not cover this script: the gate blocked before any rewrite
        # existed, and nothing was bound.
        assert outcome.review_bundle is None
        return
    if evidence.status == BOUND:
        assert outcome.review_bundle is not None and outcome.review_bundle.edit_rewrite is not None
        assert outcome.review_bundle.edit_rewrite.text == prompt
    else:
        assert evidence.status == NOT_ADMITTED
        assert evidence.reason.startswith(("candidate_", "original_"))
        assert outcome.review_bundle is None or outcome.review_bundle.edit_rewrite is None


# ----------------------------------------------------------------------------- leak order


LEAKING = "entity:cat A domestic cat with thick orange stripes and bright green eyes."


def test_edit_rewrite_with_shown_concept_description_refused_with_reference_text_leak(
    tmp_path: Path,
) -> None:
    outcome = run_gate(tmp_path, LEAKING, concepts=(LONG_CAT,))

    evidence = outcome.merged_edit_rewrite
    assert evidence is not None and evidence.status == NOT_ADMITTED
    assert evidence.reason == REFERENCE_TEXT_LEAK
    assert outcome.review_bundle is not None and outcome.review_bundle.edit_rewrite is None


@pytest.mark.parametrize(
    "copy",
    [
        pytest.param("Meo long vang đang nam ben canh cua so", id="accent-dropped"),
        pytest.param(
            "Meo long vang dang nam ben canh cua so",
            marks=pytest.mark.xfail(
                strict=True,
                raises=AssertionError,
                reason=(
                    "U+0111 has no Unicode decomposition. S27 forbids per-language letter maps. "
                    "A model-based leak check is an open option."
                ),
            ),
            id="stroke-letter-replaced",
        ),
    ],
)
def test_edit_rewrite_refuses_an_accent_dropped_reference_copy(tmp_path: Path, copy: str) -> None:
    concept = RetrievedConcept("cat_c", "Cat", "Mèo lông vàng đang nằm bên cạnh cửa sổ")
    outcome = run_gate(tmp_path, f"entity:cat {copy}", concepts=(concept,))

    evidence = outcome.merged_edit_rewrite
    assert evidence is not None and evidence.status == NOT_ADMITTED
    assert evidence.reason == REFERENCE_TEXT_LEAK
    assert outcome.review_bundle is not None and outcome.review_bundle.edit_rewrite is None


def test_leak_check_runs_before_admission(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Even a candidate the structured check would admit is refused when it leaks the text."""

    calls: list[str] = []

    def always_admit(candidate: str, **_kwargs: Any) -> tuple[bool, str]:
        calls.append(candidate)
        return True, "ledger_equivalence_verified"

    monkeypatch.setattr(merged_vlm_edit, "check_structured_edit_candidate", always_admit)

    leaking = run_gate(tmp_path, LEAKING, concepts=(LONG_CAT,))
    clean = run_gate(tmp_path, "entity:cat equivalent", concepts=(LONG_CAT,))

    assert leaking.merged_edit_rewrite is not None
    assert leaking.merged_edit_rewrite.reason == REFERENCE_TEXT_LEAK
    assert calls == ["entity:cat equivalent"]
    assert clean.merged_edit_rewrite is not None and clean.merged_edit_rewrite.status == BOUND


def test_unspaced_script_leak_is_caught_by_the_byte_span(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Many languages, no word rules: an unspaced script leaks as a byte span all the same."""

    description = "これは長い説明文であり参照画像の外見を詳しく説明している"
    concept = RetrievedConcept("cat_c", "Cat", description)
    monkeypatch.setattr(
        merged_vlm_edit,
        "check_structured_edit_candidate",
        lambda *_a, **_k: (True, "preservation_proven"),
    )

    outcome = run_gate(tmp_path, f"entity:cat {description}", concepts=(concept,))

    assert outcome.merged_edit_rewrite is not None
    assert outcome.merged_edit_rewrite.reason == REFERENCE_TEXT_LEAK


def test_the_leak_span_is_a_profile_value_and_reaches_the_edit_path(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(
        merged_vlm_edit,
        "check_structured_edit_candidate",
        lambda *_a, **_k: (True, "preservation_proven"),
    )

    strict = run_gate(tmp_path, LEAKING, concepts=(LONG_CAT,), span=LEAK_SPAN)
    lax = run_gate(tmp_path, LEAKING, concepts=(LONG_CAT,), span=4096)

    assert strict.merged_edit_rewrite is not None
    assert strict.merged_edit_rewrite.reason == REFERENCE_TEXT_LEAK
    # A larger configured span lets the same text through to the next check, and it is recorded.
    assert lax.merged_edit_rewrite is not None and lax.merged_edit_rewrite.status == BOUND
    assert lax.review_bundle is not None and lax.review_bundle.edit_rewrite is not None
    assert lax.review_bundle.edit_rewrite.leak_min_span_bytes == 4096


@pytest.mark.parametrize("span", [0, -1, True, 2.5, "24"])
def test_the_planner_refuses_an_invalid_leak_span(span: Any) -> None:
    transport = TransportDouble(default=oracle({}))
    with pytest.raises(ValueError):
        MergedEditPlanner(
            service=service_for(transport, planning=fast_planning(), **FAST),
            target=TARGET,
            leak_min_span_bytes=span,
            candidate_check="structured_only",
        )


# ----------------------------------------------------------------------------- budget fit


def test_rewrite_exceeding_route_token_budget_dropped_cleanly(tmp_path: Path) -> None:
    seen: list[tuple[str, bool]] = []

    def too_long(plan: Any, invocation: Any, intent: RewrittenIntent) -> bool:
        seen.append((intent.text, invocation.request.request_id == "gate-job"))
        return False

    outcome = run_gate(tmp_path, ORIGINAL, fit=too_long)

    assert seen == [("entity:cat", True)]
    evidence = outcome.merged_edit_rewrite
    assert evidence is not None and evidence.status == NOT_ADMITTED
    assert evidence.reason == REWRITE_BUDGET_EXCEEDED
    assert evidence.prompt_sha256 == hashlib.sha256(b"entity:cat").hexdigest()
    # The plan stands: the job is not failed, and the bundle carries no rewrite.
    assert outcome.status is PreEditorStatus.AWAITING_REVIEW
    assert outcome.review_bundle is not None and outcome.review_bundle.edit_rewrite is None


def test_a_fit_check_that_raises_withdraws_the_rewrite_and_never_fails_the_job(
    tmp_path: Path,
) -> None:
    def broken(plan: Any, invocation: Any, intent: RewrittenIntent) -> bool:
        raise RuntimeError("tokenizer exploded with a private path")

    outcome = run_gate(tmp_path, ORIGINAL, fit=broken)

    evidence = outcome.merged_edit_rewrite
    assert evidence is not None and evidence.reason == REWRITE_BUDGET_EXCEEDED
    assert outcome.status is PreEditorStatus.AWAITING_REVIEW
    assert "private path" not in outcome.model_dump_json()


@pytest.mark.parametrize("answer", [None, 1, "yes", 0])
def test_only_an_exact_true_from_the_fit_check_keeps_the_rewrite(
    tmp_path: Path, answer: Any
) -> None:
    outcome = run_gate(tmp_path, ORIGINAL, fit=lambda *_args: answer)

    assert outcome.merged_edit_rewrite is not None
    assert outcome.merged_edit_rewrite.reason == REWRITE_BUDGET_EXCEEDED


def test_a_fitting_rewrite_is_kept_and_the_check_sees_the_final_plan(tmp_path: Path) -> None:
    plans: list[Any] = []

    def fits(plan: Any, invocation: Any, intent: RewrittenIntent) -> bool:
        plans.append(plan)
        return True

    outcome = run_gate(tmp_path, ORIGINAL, fit=fits)

    bundle = outcome.review_bundle
    assert bundle is not None and bundle.edit_rewrite is not None
    assert plans == [bundle.audit_plan]


def test_the_gate_refuses_a_fit_check_that_is_not_callable() -> None:
    with pytest.raises(TypeError):
        RequirementAuditCoordinator(
            planner=_base_planner(),
            auditor=ScriptedAuditor(),
            rewrite_fit_check="no",  # type: ignore[arg-type]
        )


# ----------------------------------------------------------------------------- auto references


def test_an_automatic_reference_route_drops_the_rewrite(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """References the rewrite does not name are sent on that route: the plan's text stands."""

    from image_correction.merged_vlm_edit import REWRITE_AUTO_REFERENCE_ROUTE
    from tests.unit.test_auto_reference_stage import ScriptedAuditor as StageAuditor
    from tests.unit.test_auto_reference_stage import _gate_invocation as stage_invocation
    from tests.unit.test_auto_reference_stage import _gate_stage
    from tests.unit.test_merged_vlm_gate_wiring import merged_gate

    monkeypatch.setattr(
        merged_vlm_edit,
        "check_structured_edit_candidate",
        lambda *_a, **_k: (True, "preservation_proven"),
    )
    harness = _gate_stage(tmp_path, raw=0.9)
    transport = TransportDouble(default=oracle({}))
    gate, _step, _src = merged_gate(StageAuditor(mode="edit"), transport, stage=harness.stage)

    outcome = asyncio.run(gate.run(stage_invocation(tmp_path)))

    evidence = outcome.merged_edit_rewrite
    assert evidence is not None and evidence.status == NOT_ADMITTED
    assert evidence.reason == REWRITE_AUTO_REFERENCE_ROUTE
    assert outcome.auto_references is not None
    bundle = outcome.review_bundle
    assert bundle is None or bundle.edit_rewrite is None


# ----------------------------------------------------------------------------- pure helpers


def test_apply_rewrite_fit_and_withdraw_never_invent_an_admission() -> None:
    refused = merged_vlm_edit.MergedEditRewrite(
        merged_vlm_edit.MergedEditRewriteEvidence(
            status=NOT_ADMITTED, reason="candidate_ledger_structured_incomplete"
        ),
        None,
    )

    assert apply_rewrite_fit(refused, lambda _intent: True) is refused
    assert withdraw_rewrite(refused, REWRITE_BUDGET_EXCEEDED) is refused
    # A missing check (no guarded route) keeps an admitted rewrite as it is.
    binding = EditRewriteBinding(
        text="entity:cat",
        text_sha256=hashlib.sha256(b"entity:cat").hexdigest(),
        ledger_sha256="a" * 64,
        original_prompt_sha256="b" * 64,
        allow_pose_change=False,
        allow_layout_change=True,
        check_reason="preservation_proven",
        leak_min_span_bytes=LEAK_SPAN,
    )
    admitted = merged_vlm_edit.MergedEditRewrite(
        merged_vlm_edit.MergedEditRewriteEvidence(
            status=ADMITTED, reason="preservation_proven", prompt_sha256=binding.text_sha256
        ),
        binding,
    )
    assert apply_rewrite_fit(admitted, None) is admitted
    intent = binding.intent()
    assert intent.keep_pose is True and intent.keep_layout is False


# ----------------------------------------------------------------------------- properties


# F3: random text is never equivalent, so the strong assertions need replies built from the
# original: whitespace around and inside it (which collapses and stays equivalent) and one
# injected piece (invisible, bidi, tag, line-breaking characters, an image index, braces).
INJECTED = (
    "",
    "",
    " ",
    chr(0x200B),
    chr(0x202E),
    chr(0x2028),
    chr(0xE0041),
    chr(0x034F),
    chr(0xFE0F),
    chr(0x2065),
    "{{",
    "}}",
    " image 2",
    "<image2>",
)


@st.composite
def replies_from_the_original(draw: st.DrawFn) -> str:
    cut = draw(st.integers(min_value=0, max_value=len(ORIGINAL)))
    padding = st.sampled_from(["", " ", "\t", "  ", "\n"])
    return (
        draw(padding)
        + ORIGINAL[:cut]
        + draw(st.sampled_from(INJECTED))
        + ORIGINAL[cut:]
        + draw(padding)
    )


@settings(deadline=None, max_examples=60)
@example(reply=ORIGINAL)  # reaches the bound branch on every run
@example(reply="  entity:cat\t")  # equivalent but not byte-identical: refused, never collapsed
@example(reply="entity:cat" + chr(0x034F))  # an invisible mark is refused, not collapsed
@given(
    reply=st.one_of(
        replies_from_the_original(),
        st.text(
            alphabet=st.characters(blacklist_categories=("Cs",), max_codepoint=0xE007F),
            max_size=30,
        ),
    )
)
def test_property_a_reply_is_bound_only_when_it_is_safe_unindexed_and_equivalent(
    tmp_path_factory: pytest.TempPathFactory, reply: str
) -> None:
    from image_correction.editor_contracts import normalize_rewrite_text
    from image_correction.reference_prompt_compiler import prompt_image_indexes

    plan = oracle({"cat_c": "wanted"}, prompt=reply or " ")
    gate, _ = gate_for(TransportDouble(default=plan))
    # The source file of the invocation is the only thing written; the factory is session scoped.
    directory = tmp_path_factory.mktemp("rewrite-property")
    outcome = asyncio.run(gate.run(_invocation(directory, ORIGINAL, PromptFormat.TAGS)))

    evidence = outcome.merged_edit_rewrite
    bundle = outcome.review_bundle
    if reply == ORIGINAL:
        # The bound branch is certain to run (and its strong assertions below are certain to hold).
        assert evidence is not None and evidence.status == BOUND
    if reply == "  entity:cat\t":
        assert evidence is not None and evidence.status == NOT_ADMITTED
        assert evidence.reason == STRUCTURED_INCOMPLETE
    if evidence is None or evidence.status != BOUND:
        assert bundle is None or bundle.edit_rewrite is None
        return
    assert bundle is not None and bundle.edit_rewrite is not None
    text = bundle.edit_rewrite.text
    assert normalize_rewrite_text(reply) == text == ORIGINAL
    assert not prompt_image_indexes(text)
    assert "{{" not in text and "}}" not in text
