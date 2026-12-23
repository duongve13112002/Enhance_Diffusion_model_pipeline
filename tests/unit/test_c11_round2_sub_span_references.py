"""C11 round 2: several affirmed edit sub-spans each reach the covering edit as a reference.

R-261. The real ``AutoReferenceStage.run`` on the recorded C11 sentence with one disputed
affirmative ENTITY over the whole sentence (``runs/demo684/.../demo-c11/job.json``). Every model,
reader, judge, splitter and knowledge service here is a labelled test double: no GPU, provider or
network call, and no number here is live inference evidence.
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from pydantic import ValidationError

from image_correction import auto_reference_stage as stage_module
from image_correction.audit_plan import (
    AuditPlan,
    AuditPlanValidationContext,
    EditOperationKind,
    ObservationType,
    RegionSelection,
    RequirementStatus,
)
from image_correction.auto_reference_evidence import (
    AutoKeywordOutcome,
    AutoMixedSpanRepair,
    AutoReferenceEvidence,
    split_key,
)
from image_correction.auto_reference_stage import AutoReferenceStage
from image_correction.auto_reference_synthesis import (
    INSTRUCTION_TEMPLATES,
    MULTI_INSTRUCTION_TEMPLATES,
    SUBJECT_JOINER,
    edit_subjects,
    instruction_for,
    verify_auto_plan,
)
from image_correction.config import LanguageFieldsSettings
from image_correction.contracts import CorrectionPolicy
from image_correction.knowledge_auto_bundles import normalize_ingress_text
from image_correction.observation_audit import EditProposal, ObservationVerdict, assemble_audit_plan
from image_correction.prompts import PromptFormat, PromptRole, build_prompt_envelope
from image_correction.requirement_ledger import (
    ExtractionMethod,
    RequirementPlannerPayload,
    ledger_from_planner_payload,
)
from tests.support.generation_polarity import stated_ledger
from tests.support.model_text import FIXTURE_WRITER, clear_reader, reading_job
from tests.support.reviewed_fork_profile import required_language_fields
from tests.unit.auto_reference_doubles import (
    NOW,
    Ref,
    ScriptedJudge,
    build_bundle,
    capabilities_double,
)
from tests.unit.test_auto_reference_client import Service
from tests.unit.test_auto_reference_client import _client as knowledge_client
from tests.unit.test_auto_reference_stage import PLANNER, _references, _request, _source
from tests.unit.test_auto_references import _allocate, _material
from tests.unit.test_c11_e3_split_repair import IDENTITY, _reply, _SyncSplitter
from tests.unit.test_correction_negation_judgement import VLM, NegationDouble

C11 = "Cô gái mặc áo dài đỏ, không đội nón lá"
# Artifact-bound pins (sha256 of the sorted JSON of each template table). SINGLE equals the
# base commit 63789d52 tables (unchanged); MULTI pins the new C11 round-2 list templates.
SINGLE_PIN = "271211142fecaf6a1281e8e656d09328792d7622d5d7da6cfb352f4dd2d2b511"
MULTI_PIN = "51c5d2720e5c9f2ac60c11b58d2aa260089273a05bcfdf45fd31fc14efa40dbf"
C11_SPLIT = [
    ("Cô gái", "entity", "affirmative", -1),
    ("mặc", "other", "affirmative", -1),
    ("áo dài", "entity", "affirmative", -1),
    ("đỏ", "attribute", "affirmative", 2),
    ("không đội", "other", "negative", -1),
    ("nón lá", "entity", "negative", -1),
]


CAT = "con mèo"
TAIL = f" và {CAT}"


def _ledger(prompt: str) -> tuple[Any, Any]:
    """One affirmative ENTITY over the C11 sentence, as the recorded C11 planner reply.

    A ``prompt`` that continues past C11 (``TAIL``) adds a second, separate ENTITY.
    """

    excerpts = [C11] + ([CAT] if prompt != C11 else [])
    original = build_prompt_envelope(
        prompt_id="original-prompt",
        role=PromptRole.ORIGINAL,
        raw_content=prompt,
        declared_format=PromptFormat.NATURAL_LANGUAGE,
    )
    ledger = ledger_from_planner_payload(
        original=original,
        enhanced=None,
        payload=RequirementPlannerPayload.model_validate(
            {
                "contract_version": "3",
                "coverage_complete": True,
                "requirements": [
                    {"segment": 0, "kind": "entity", "excerpt": excerpt, "atomic": True}
                    for excerpt in excerpts
                ],
            }
        ),
        extraction_method=ExtractionMethod.LOCAL,
        provider_id="local",
        attempts=(),
        edit_instruction=False,
        order_verdicts=None,
    )
    return original, stated_ledger(ledger)


def _plan(ledger: Any, prompt: str, policy: CorrectionPolicy) -> AuditPlan:
    payload = assemble_audit_plan(
        ledger=ledger,
        verdicts=(
            ObservationVerdict(RequirementStatus.VIOLATED, ObservationType.VISIBLE, "Seen."),
            *(
                ObservationVerdict(RequirementStatus.SATISFIED, ObservationType.VISIBLE, "Seen.")
                for _ in ledger.requirements[1:]
            ),
        ),
        proposals={
            0: EditProposal(
                "existing_object",
                "girl",
                EditOperationKind.ATTRIBUTE,
                "Correct the outfit.",
                selection=RegionSelection.ONE,
            )
        },
    )
    payload["edits"][0]["id"] = "edit-c11"
    return AuditPlan.validate_payload(
        payload, context=AuditPlanValidationContext(original_prompt=prompt, policy=policy)
    )


def c11_edit_run(
    root: Path,
    monkeypatch: pytest.MonkeyPatch,
    *,
    rejudge: dict[str, str],
    keys: tuple[str, ...],
    repair_budget: int = 1,
    first_verdict: str = "negated",
    reuse_policy: str = "refuse",
    frozen: Any = None,
    with_cat: bool = False,
) -> tuple[Any, Any, NegationDouble, Service]:
    """Run the real stage on C11; ``rejudge`` maps a sub-span query to its re-judge verdict.

    ``keys`` names the knowledge keys the service double answers (``parent`` for the parent id).
    ``first_verdict`` is the judgement of the whole sentence; ``frozen`` is a frozen-bundle input.
    ``with_cat`` appends a second ENTITY the judge leaves ``unknown`` (never a sub-span).
    """

    prompt = C11 + TAIL if with_cat else C11
    original, ledger = _ledger(prompt)
    parent = ledger.requirements[0]

    def answer(item: str) -> str:
        # Call 1 disputes the whole sentence; call 2 (the split re-judge) answers per sub-span.
        if len(double.calls) == 1:
            return "unknown" if CAT in item else first_verdict
        return rejudge.get(item, "unknown")

    double = NegationDouble(answer=answer)
    queries = {"parent": "áo dài đỏ", "split1": "Cô gái", "split2": "áo dài đỏ"}
    built = build_bundle(
        [
            (
                parent.id if key == "parent" else f"{parent.id}.{key}",
                # The service binds the normalized (casefolded NFC) query text.
                normalize_ingress_text(queries[key], field="keyword"),
                [Ref(f"{key}-1", raw=0.9)],
            )
            for key in keys
        ],
        job_id="auto-job",
        ledger_sha256=ledger.sha256,
        request_k=2,  # the stage states k = 2 (decision 740)
    )
    service = Service(built)
    fields = LanguageFieldsSettings.model_validate(
        required_language_fields(repair_max_calls=repair_budget, reader_max_calls=2)
    )
    splitter = _SyncSplitter(_reply(prompt, C11_SPLIT))
    stage = AutoReferenceStage(
        settings=_references(
            negation_judgement=VLM, trigger="always", frozen_reuse_unproven_negation=reuse_policy
        ),
        planner_settings=PLANNER.model_copy(update={"language_fields": fields}),
        client_factory=lambda: knowledge_client(service),
        judge=ScriptedJudge(default="mismatch"),
        negation_judge=double,
        project_root=root,
        max_source_bytes=1_000_000,
        clock=lambda: NOW,
        span_splitter=splitter,
        model_text_reader=clear_reader(),  # type: ignore[no-untyped-call]
    )
    monkeypatch.setattr(stage_module, "polarity_decisions", lambda *a: {parent.id: "ok"})
    monkeypatch.setattr(stage_module, "checked_item_ok", lambda decision: decision == "ok")
    monkeypatch.setattr(stage_module, "_ledger_identity", lambda value: IDENTITY)
    policy = CorrectionPolicy(max_extra_vlm_calls=3)
    request = _request(original_prompt=prompt, policy=policy)
    with reading_job(prompt):
        result = stage.run(
            request=request,
            original=original,
            source=_source(root),
            explicit_references=False,
            frozen=frozen,
            ledger=ledger,
            plan=_plan(ledger, prompt, policy),
            context=AuditPlanValidationContext(original_prompt=prompt, policy=policy),
            model_writer=FIXTURE_WRITER,
        )
    return result, parent, double, service


BOTH = {"Cô gái": "affirmed", "áo dài đỏ": "affirmed"}


def _sent(evidence: Any) -> list[tuple[str, str, tuple[str, ...]]]:
    return [
        (item.requirement_id, item.subject, item.edit_ids)
        for item in evidence.keywords
        if item.decision == "reference_edit"
    ]


def test_c11_both_affirmed_sub_spans_reach_the_covering_edit(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Measured before this round: 0 references (``split_several_affirmed``); see the task file.
    result, parent, double, _ = c11_edit_run(
        project_tmp, monkeypatch, rejudge=BOTH, keys=("split1", "split2")
    )
    evidence = result.evidence
    assert _sent(evidence) == [
        (split_key(parent.id, 1), "Cô gái", ("edit-c11",)),
        (split_key(parent.id, 2), "áo dài", ("edit-c11",)),
    ]
    assert [item.ledger_requirement_id for item in evidence.keywords] == [parent.id] * 2
    # The negated item is never asked again and never a keyword, subject or instruction.
    asked = [item["object"] for item in double.calls[1]["payload"]["keywords"]]
    assert asked == ["Cô gái", "áo dài đỏ"]
    [edit] = result.plan.edits
    assert edit.change_instruction == (
        "Change the Cô gái; áo dài so that they meet the requirements listed for this change."
    )
    assert "nón" not in edit.change_instruction and "nón" not in str(_sent(evidence))
    # The gate's replay of the frozen plan accepts it (one edit, one ledger requirement).
    assert verify_auto_plan(evidence, result.plan)
    assert AutoReferenceEvidence.model_validate(evidence.model_dump(mode="json")) == evidence


def test_c11_a_negated_sub_span_never_reaches_the_editor(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    result, parent, _, _ = c11_edit_run(
        project_tmp,
        monkeypatch,
        rejudge={"Cô gái": "negated", "áo dài đỏ": "affirmed"},
        keys=("split2",),
    )
    evidence = result.evidence
    assert _sent(evidence) == [(split_key(parent.id, 2), "áo dài", ("edit-c11",))]
    # One subject: the unchanged single-subject template.
    [edit] = result.plan.edits
    assert edit.change_instruction == instruction_for(EditOperationKind.ATTRIBUTE, "áo dài")


def _dumped(project_tmp: Path, monkeypatch: pytest.MonkeyPatch) -> tuple[dict[str, Any], Any]:
    result, _parent, _, _ = c11_edit_run(
        project_tmp, monkeypatch, rejudge=BOTH, keys=("split1", "split2")
    )
    return result.evidence.model_dump(mode="json"), result


def _keyword(document: dict[str, Any], index: int, **update: Any) -> dict[str, Any]:
    keywords = [dict(item) for item in document["keywords"]]
    keywords[index].update(update)
    return {**document, "keywords": keywords}


def test_forged_or_unbound_sub_span_keywords_are_refused(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    document, result = _dumped(project_tmp, monkeypatch)
    parent = result.evidence.keywords[0].ledger_requirement_id
    rows = {
        # A forged split key without the recorded split.
        "no_repair": {**document, "mixed_span_repair": None},
        # A sub-span beyond the recorded ones (outside its parent's split).
        "beyond": _keyword(document, 1, requirement_id=split_key(parent, 3)),
        # A key that is not its ledger id and split number.
        "foreign_key": _keyword(document, 0, requirement_id="req_other.split1"),
        "zero_padded": _keyword(document, 0, requirement_id=f"{parent}.split01"),
        # The subject is not the sub-span's own text.
        "subject_length": _keyword(document, 0, subject="Cô"),
        "subject_without_ledger": _keyword(document, 0, ledger_requirement_id=None),
        # An affirmed sub-span left without its keyword.
        "missing_keyword": _keyword(
            document, 1, requirement_id=split_key(parent, 1), subject="Cô gái"
        ),
    }
    for name, row in rows.items():
        with pytest.raises(ValidationError):
            AutoReferenceEvidence.model_validate(row)
        assert name  # every row is refused
    # Dropping one of the two affirmed sub-spans (a subset of them) is refused by the exact-set
    # check, not by a duplicate-key check: the kept keyword stands alone and is itself valid.
    with pytest.raises(ValidationError, match="every affirmed sub-span of a repaired"):
        AutoReferenceEvidence.model_validate({**document, "keywords": document["keywords"][:1]})
    # A sub-span keyword is never also excluded under its ledger id.
    excluded = {**document, "excluded": [{"requirement_id": parent, "reason": "negated"}]}
    with pytest.raises(ValidationError):
        AutoReferenceEvidence.model_validate(excluded)


def test_a_non_noun_phrase_quote_or_two_requirements_on_one_edit_are_refused(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _, result = _dumped(project_tmp, monkeypatch)
    plan, parent = result.plan, result.evidence.keywords[0].ledger_requirement_id
    assert edit_subjects(plan, [(parent, "Cô gái"), (parent, "áo dài")]) == ("Cô gái", "áo dài")
    assert edit_subjects(plan, [(parent, "áo dài, đỏ")]) is None
    assert edit_subjects(plan, [(parent, "Cô gái"), ("req_other", "áo dài")]) is None
    assert edit_subjects(plan, [(parent, "Cô gái"), (parent, "Cô gái")]) is None
    assert edit_subjects(plan, [(parent, None), (parent, "áo dài")]) is None
    assert edit_subjects(plan, []) is None


def test_r1_two_outcomes_never_share_one_split_call(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Fix round F2: identity is the call, not the reply bytes (equal parent text, equal bytes).
    document, _ = _dumped(project_tmp, monkeypatch)
    repair = dict(document["mixed_span_repair"])
    [outcome] = repair["outcomes"]
    twin = {
        **outcome,
        "requirement_id": "req_twin",
        "code": "split_not_affirmed",
        "sub_spans": [],
    }
    with pytest.raises(ValidationError, match="each split call belongs to exactly one"):
        AutoMixedSpanRepair.model_validate({**repair, "outcomes": [outcome, twin]})
    second_call = {
        **repair,
        "split_calls": 2,
        "split_request_sha256s": repair["split_request_sha256s"] * 2,
        "split_reply_sha256s": repair["split_reply_sha256s"] * 2,
        "outcomes": [outcome, {**twin, "split_call": 1}],
    }
    AutoMixedSpanRepair.model_validate(second_call)
    AutoMixedSpanRepair.model_validate({**repair, "outcomes": [outcome]})


def test_r2_a_receipt_with_one_extra_failed_negation_call_is_refused(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from image_correction.auto_reference_judge_receipt import (
        KIND_AUDIT,
        KIND_NEGATION,
        JudgeCallRecord,
        JudgeExecutionReceipt,
    )

    _, result = _dumped(project_tmp, monkeypatch)
    evidence = result.evidence
    model = evidence.negation_judgement.model
    kinds: tuple[tuple[Any, str], ...] = (
        *((KIND_NEGATION, item) for item in evidence.negation_judgement.reply_sha256s),
        *((KIND_NEGATION, item) for item in evidence.mixed_span_repair.rejudge_reply_sha256s),
        *((KIND_AUDIT, item) for item in evidence.audit_response_sha256s),
    )
    # Labelled receipt double: the judgement, the re-judge, then the audit calls, all answered.
    receipt = JudgeExecutionReceipt(
        provider_id="gemini",
        evidence_source="gemini_live",
        request_id="req-test",
        ledger_sha256=evidence.ledger_sha256,
        original_prompt_sha256="c" * 64,
        model_id=model,
        calls=tuple(
            JudgeCallRecord(
                kind=kind,
                prompt_revision="test-double",
                call_id_sha256=hashlib.sha256(f"call{index}".encode()).hexdigest(),
                request_sha256="b" * 64,
                outcome="answered",
                response_sha256=digest,
                answering_model_id=model,
                identity_verified=True,
            )
            for index, (kind, digest) in enumerate(kinds)
        ),
    )
    accepted = {
        **evidence.model_dump(mode="python"),
        "destination": "cloud",
        "judge_receipt": receipt,
    }
    AutoReferenceEvidence.model_validate(accepted)
    extra = receipt.calls[0].model_copy(
        update={
            "outcome": "failed",
            "response_sha256": None,
            "call_id_sha256": hashlib.sha256(b"extra").hexdigest(),
        }
    )
    # The reply digests still match; only the evidence's call count tells the extra call apart
    # (``model_copy`` skips the receipt's own grammar check, so this reaches the count check).
    widened = receipt.model_copy(update={"calls": (*receipt.calls[:2], extra, *receipt.calls[2:])})
    assert widened.replies("negation") == receipt.replies("negation")
    # Measured: on repaired evidence the receipt's own grammar (at most 2 leading negation calls)
    # refuses the extra call first, so the evidence count check is shadowed here; the count-check
    # killing row on unrepaired evidence is still owed (task file, open item 3).
    with pytest.raises(ValidationError, match="judge call sequence is not one"):
        AutoReferenceEvidence.model_validate({**accepted, "judge_receipt": widened})


def test_q5_frozen_reuse_never_carries_a_sub_span_keyword(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    document, result = _dumped(project_tmp, monkeypatch)
    key = result.evidence.keywords[0].requirement_id
    row = {
        **document,
        "frozen_reused_under_unproven_negation": True,
        "frozen_unproven_requirement_ids": [key],
    }
    with pytest.raises(ValidationError, match="frozen reuse never carries a sub-span keyword"):
        AutoReferenceEvidence.model_validate(row)


def test_q5_stage_refuses_frozen_reuse_for_a_split_run_instead_of_dropping_sub_spans(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from image_correction.auto_reference_evidence import FROZEN_BUNDLE_KEYWORD_MISMATCH
    from image_correction.auto_reference_stage import FrozenBundleInput

    # The whole sentence is unproven (``unknown``) and repaired into two sub-spans, a second
    # ENTITY stays unproven, the opt-in frozen reuse is allowed and the frozen input holds no
    # bundle. Without the Q5 guard the stage would enter the allow branch, report
    # ``frozen_bundle_absent`` and mark the reuse; with it, the split keywords are refused as a
    # keyword mismatch against the frozen bundle (no sub-span is silently dropped).
    frozen = FrozenBundleInput(
        retrieved=None, owner_principal="owner", job_id="auto-job", request_sha256="a" * 64
    )
    result, _parent, _, service = c11_edit_run(
        project_tmp,
        monkeypatch,
        rejudge=BOTH,
        keys=("split1", "split2"),
        first_verdict="unknown",
        reuse_policy="allow",
        frozen=frozen,
        with_cat=True,
    )
    evidence = result.evidence
    assert evidence.retrieval_failure == FROZEN_BUNDLE_KEYWORD_MISMATCH
    assert [item.ledger_requirement_id is not None for item in evidence.keywords] == [True, True]
    assert not evidence.frozen_reuse_refused_under_unproven_negation
    assert not evidence.frozen_reused_under_unproven_negation
    assert _sent(evidence) == [] and service.requests == []


def test_unsplit_outcomes_keep_their_digest_bytes() -> None:
    base = {
        "keyword_id": "K1",
        "requirement_id": "req_a",
        "query": "hat",
        "resolution": "no_match_above_threshold",
        "audit_verdict": "not_audited",
        "decision": "no_reference",
        "decision_reason": "no_match_above_threshold",
    }
    dumped = AutoKeywordOutcome.model_validate(base).model_dump_json()
    assert "ledger_requirement_id" not in dumped and '"subject"' not in dumped
    explicit = {**base, "ledger_requirement_id": None, "subject": None}
    assert AutoKeywordOutcome.model_validate(explicit).model_dump_json() == dumped


def test_instruction_templates_are_pinned() -> None:
    def digest(templates: Any) -> str:
        text = json.dumps({key.value: value for key, value in templates.items()}, sort_keys=True)
        return hashlib.sha256(text.encode()).hexdigest()

    # Artifact-bound pins: the single-subject templates are unchanged; the new list templates.
    assert digest(INSTRUCTION_TEMPLATES) == SINGLE_PIN
    assert digest(MULTI_INSTRUCTION_TEMPLATES) == MULTI_PIN
    assert SUBJECT_JOINER == "; "


def _editor_references(result: Any, service: Service) -> Any:
    """Real allocation, then the real support-assembly binding step.

    Labelled double: ``SimpleNamespace`` stands in for the ``SupportAssemblyRequest`` fields the
    binding step reads (reviewed plan, capabilities, policy, evidence); the full
    ``assemble_correction_pipeline_input`` route (placement, masks) is not exercised here.
    """

    from image_correction.support_assembly import _reference_bindings

    prepared = _allocate(_material(result.evidence, service.built), result.plan)
    request = SimpleNamespace(
        reviewed_plan=SimpleNamespace(plan=result.plan),
        edit_reference_plan=None,
        # The committed correction.editor_text values yield no editor text plan.
        editor_text=None,
        auto_references=prepared.overlay,
        user_references=(),
        capabilities=capabilities_double(4),
        policy=CorrectionPolicy(max_reference_images=8),
        max_image_pixels=4_096 * 4_096,  # test-only bound, far above the 8x8 doubles
        evidence=SimpleNamespace(
            reference_bindings=prepared.bindings, reference_images=dict(prepared.images)
        ),
    )
    return prepared, _reference_bindings(request, None)  # type: ignore[arg-type]


def test_c11_end_to_end_attaches_both_sub_span_references_to_the_editor_request(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Measured before this hop: 0 attached. Allocation raised ``keyword outcome differs from its
    # bundle`` (raw vs casefolded query), and a binding that keeps the split key is refused here
    # (``reference_assignment_mismatch``, the next test).
    result, parent, _, service = c11_edit_run(
        project_tmp, monkeypatch, rejudge=BOTH, keys=("split1", "split2")
    )
    prepared, bound = _editor_references(result, service)
    assert [item.outcome for item in prepared.overlay.allocations] == ["sent", "sent"]
    assert {item.requirement_id for item in prepared.bindings} == {parent.id}
    assert isinstance(bound, tuple), bound
    assert [(item.subject, item.requirement_ids, item.edit_ids) for item in bound] == [
        ("Cô gái", (parent.id,), ("edit-c11",)),
        ("áo dài", (parent.id,), ("edit-c11",)),
    ]
    assert not any("nón" in (item.subject or "") for item in bound)


def test_an_unrepaired_split_key_binding_stays_unbound_and_is_refused(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Fail closed: a keyword outcome without its recorded split (no ledger id) keeps the
    # service's split-looking key, which names no plan requirement of the edit.
    result, _, _, service = c11_edit_run(
        project_tmp, monkeypatch, rejudge=BOTH, keys=("split1", "split2")
    )
    keywords = tuple(
        item.model_copy(update={"ledger_requirement_id": None, "subject": None})
        for item in result.evidence.keywords
    )
    # ``model_copy`` skips the evidence validator, which would refuse this record outright.
    forged = SimpleNamespace(
        evidence=result.evidence.model_copy(update={"keywords": keywords}), plan=result.plan
    )
    _, bound = _editor_references(forged, service)
    assert not isinstance(bound, tuple)
    assert bound.reason == "reference_assignment_mismatch"


def test_r2_count_check_refuses_one_extra_failed_negation_call_on_unrepaired_evidence(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from image_correction.auto_reference_judge_receipt import (
        KIND_NEGATION,
        JudgeCallRecord,
        JudgeExecutionReceipt,
    )

    result, _, _, _ = c11_edit_run(
        project_tmp, monkeypatch, rejudge=BOTH, keys=("split1",), repair_budget=0
    )
    evidence = result.evidence
    assert evidence.mixed_span_repair is None and evidence.negation_judgement.calls == 1
    model = evidence.negation_judgement.model

    def call(index: int, digest: str | None) -> Any:
        return JudgeCallRecord(
            kind=KIND_NEGATION,
            prompt_revision="test-double",
            call_id_sha256=hashlib.sha256(f"call{index}".encode()).hexdigest(),
            request_sha256="b" * 64,
            outcome="answered" if digest else "failed",
            response_sha256=digest,
            answering_model_id=model if digest else None,
            identity_verified=digest is not None,
        )

    [reply] = evidence.negation_judgement.reply_sha256s

    def payload(*calls: Any) -> dict[str, Any]:
        receipt = JudgeExecutionReceipt(
            provider_id="gemini",
            evidence_source="gemini_live",
            request_id="req-test",
            ledger_sha256=evidence.ledger_sha256,
            original_prompt_sha256="c" * 64,
            model_id=model,
            calls=calls,
        )
        return {
            **evidence.model_dump(mode="python"),
            "destination": "cloud",
            "judge_receipt": receipt,
        }

    AutoReferenceEvidence.model_validate(payload(call(0, reply)))
    # Two leading negation calls pass the receipt grammar and the reply digests still match, so
    # only the evidence's negation call count refuses the extra failed call.
    with pytest.raises(ValidationError, match="differs from the recorded judge replies"):
        AutoReferenceEvidence.model_validate(payload(call(0, reply), call(1, None)))
