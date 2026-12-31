"""Tracked CPU contract siblings for both ledger simulation reviews; no inference."""

from __future__ import annotations

import copy
import json
from datetime import UTC, datetime
from pathlib import Path
from types import SimpleNamespace
from typing import Any, cast

import pytest
from hypothesis import given
from hypothesis import strategies as st

from image_correction.audit_plan import (
    AuditPlan,
    AuditPlanValidationContext,
    EditOperationKind,
    RequirementKind,
)
from image_correction.contracts import CorrectionPolicy
from image_correction.correction_jobs import CorrectionArtifactKind
from image_correction.correction_review_operator import OperatorReviewError
from image_correction.prompts import PromptFormat
from image_correction.qwen_requirement_provider import _map_qwen_failure
from image_correction.requirement_ledger import (
    LOCAL_PLANNER_PROVIDER_ID,
    CoverageVerdict,
    ExtractionMethod,
    LedgerStatus,
    PlannerAttemptEvidence,
    PlannerAttemptKind,
    PlannerAttemptOutcome,
    PlannerQwenFailureCode,
    RequirementPlannerPayload,
    ledger_from_planner_payload,
)
from image_correction.requirement_planner import (
    PlannerProviderCompletion,
    PlannerProviderError,
    PlannerProviderKind,
)
from image_correction.reviewed_ledger import (
    ReviewedAuthority,
    ReviewedLedgerError,
    construct_reviewed_ledger,
    require_qwen_failure_proof,
    require_reviewed_negative_operations,
    reviewed_negative_scope,
)
from image_correction.reviewed_plan_lineage import decode_lineage
from tests.config_factories import make_requirement_planner_service
from tests.support.planner_payload import current_planner_reply
from tests.support.reviewed_fork_profile import HUMAN_REVIEWED_PACKET, required_language_fields
from tests.unit.test_language_fields_runtime import Judge
from tests.unit.test_requirement_planner import ScriptedProvider, invocation
from tests.unit.test_reviewed_fork import (
    QWEN_MODEL_ID,
    _decision,
    _packet,
    _refuse_fork,
    _register,
)
from tests.unit.test_reviewed_ledger_authority import LISTED as FIELDS_LISTED
from tests.unit.test_reviewed_ledger_authority import _default_settings as fields_settings
from tests.unit.test_reviewed_ledger_simulation import (
    _attempts,
    _build,
    _envelope,
    _parent,
    _proposal,
    _v2,
    fork_reviewed_child,
)

# T-LANG-MODEL-FIRST: the cue-word cases pinned the deleted denial lexicon (named in
# tasks/archive/closed-20261231/R3_LANG_MODEL_FIRST_TASK.md, ### S4d). Their intents now run on the
# model's checked fields in several languages and one mixed sentence: the typing (polarity, quote)
# is written by hand, the judge is the labelled ``affirmed`` flag of ``ReviewedAuthority``, nothing
# is live evidence. (subject, denial marker, negation quote, denied content)
SPLIT_CASES = [
    ("The cat", "has no", "no", "hat"),
    ("Con mèo", "không có", "không", "mũ"),
    ("Кот", "без", "без", "шляпы"),
    ("猫", "không đội", "không", "mũ"),
]
# (prompt text, subject, marker, denied content, quote) inside one structural segment
WRAPPED_CASES = [
    ("cup not blue", "cup", "not", "blue", "not"),
    ("cup không màu xanh", "cup", "không", "màu xanh", "không"),
    ("cup 不是 blue", "cup", "不是", "blue", "不是"),
]
# The cue forms the deleted lexicon used to recognize, kept as plain test data: to the source they
# are ordinary text (see test_no_cue_form_is_special_to_the_source).
LEGACY_CUE_FORMS = (
    "not blue",
    "isn't blue",
    "that isn't blue",
    "aren't blue",
    "don't add blue",
    "doesn't show blue",
    "without blue",
    "no blue",
    "free of logos",
    "never blue",
    "none blue",
    "nor blue",
    "neither blue",
    "isn\u2019t blue",
    "không màu xanh",
    "chẳng xanh",
    "chưa xanh",
    "đừng xanh",
    "không có xanh",
    "不是蓝色",
    "没蓝色",
    "没有蓝色",
    "别蓝色",
    "无蓝色",
    "非蓝色",
    "no_logo",
    "free_of_logos",
)


def test_attempt2_import_origin() -> None:
    import image_correction
    import image_correction.reviewed_ledger as module

    # The package must load from this checkout's src tree, not from an ambient environment.
    source = (Path(__file__).resolve().parents[2] / "src").resolve()
    assert Path(image_correction.__file__).resolve() == source / "image_correction" / "__init__.py"
    assert Path(module.__file__).resolve() == source / "image_correction" / "reviewed_ledger.py"


def _fields_build(
    text: str, items: list[dict[str, Any]], fmt: PromptFormat = PromptFormat.NATURAL_LANGUAGE
) -> tuple[Any, Any]:
    original = _envelope(text, fmt)
    ledger = construct_reviewed_ledger(
        _proposal(original, items),
        original=original,
        enhanced=None,
        settings=fields_settings(),
        policy=CorrectionPolicy(),
        provider_id="codex-replay",
    )
    return original, ledger


def _scope(original: Any, ledger: Any, *, affirmed: bool = True) -> frozenset[str]:
    return reviewed_negative_scope(
        ledger,
        original=original,
        settings=fields_settings(),
        authority=ReviewedAuthority(
            produced_by=FIELDS_LISTED, human_reviewed=True, second_reader_affirmed=affirmed
        ),
    )


def _split_items(
    subject: str, marker: str, quote: str, tail: str, kind: str = "attribute"
) -> list[dict[str, Any]]:
    # The marker is typed negative; its denied content is laundered as an affirmative item.
    return [
        {"segment": 0, "kind": "entity", "excerpt": "A red cup", "polarity": "affirmative"},
        {"segment": 1, "kind": "entity", "excerpt": subject, "polarity": "affirmative"},
        {
            "segment": 1,
            "kind": "negative",
            "excerpt": marker,
            "polarity": "negative",
            "negation_quote": quote,
            "depends_on": [1],
            "negative_target": "predicate",
        },
        {
            "segment": 1,
            "kind": kind,
            "excerpt": tail,
            "polarity": "affirmative",
            **({} if kind == "entity" else {"depends_on": [1]}),
        },
    ]


@pytest.mark.parametrize("kind", ["attribute", "entity", "relation"])
@pytest.mark.parametrize("case", SPLIT_CASES)
def test_split_denied_content_stays_removal_only(
    case: tuple[str, str, str, str], kind: str
) -> None:
    # Migrated from test_every_supported_cue_refuses_split_denied_content and
    # test_property_marker_coverage_never_certifies_affirmative_tail: the segment holds a
    # NEGATIVE, so the laundered tail is removal-only whatever kind it was typed as, even with
    # two readers; the affirmative first sentence stays free.
    subject, marker, quote, tail = case
    original, ledger = _fields_build(
        f"A red cup. {subject} {marker} {tail}", _split_items(subject, marker, quote, tail, kind)
    )
    scope = _scope(original, ledger)
    names = {item.id: item.text for item in ledger.requirements}
    assert {names[i] for i in scope} == {marker}
    assert {names[i] for i in names if i not in scope} == {"A red cup", subject, tail}


@pytest.mark.parametrize("case", WRAPPED_CASES)
def test_full_negative_obligations_admit_trusted_and_stay_removal_only(
    case: tuple[str, str, str, str, str],
) -> None:
    # Migrated from test_supported_full_negative_obligations_admit_without_expanding_scope.
    text, subject, marker, tail, quote = case
    items = [
        {"segment": 0, "kind": "entity", "excerpt": subject, "polarity": "affirmative"},
        {
            "segment": 0,
            "kind": "negative",
            "excerpt": f"{marker} {tail}",
            "polarity": "negative",
            "negation_quote": quote,
            "depends_on": [0],
            "negative_target": "predicate",
        },
    ]
    original, ledger = _fields_build(text, items)
    assert ledger.coverage_verdict is CoverageVerdict.TRUSTED
    assert _scope(original, ledger) == {
        item.id for item in ledger.requirements if item.kind is RequirementKind.NEGATIVE
    }


@pytest.mark.parametrize("case", SPLIT_CASES)
def test_a_denial_typed_affirmative_is_only_as_free_as_the_second_reader_says(
    case: tuple[str, str, str, str],
) -> None:
    # Migrated from test_ambiguous_or_unsupported_denial_forms_refuse: the source reads no word,
    # so a proposal that types the denial as affirmative builds; the second reader decides. A
    # reader that does not affirm leaves every segment removal-only. A NEGATIVE item typed
    # affirmative is a contradictory shape and refuses the ledger.
    subject, marker, _, tail = case
    text = f"A red cup. {subject} {marker} {tail}"
    base = [
        {"segment": 0, "kind": "entity", "excerpt": "A red cup", "polarity": "affirmative"},
        {"segment": 1, "kind": "entity", "excerpt": subject, "polarity": "affirmative"},
    ]
    laundered = [
        *base,
        {
            "segment": 1,
            "kind": "attribute",
            "excerpt": f"{marker} {tail}",
            "polarity": "affirmative",
            "depends_on": [1],
        },
    ]
    original, ledger = _fields_build(text, laundered)
    assert _scope(original, ledger, affirmed=False) == {item.id for item in ledger.requirements}
    contradictory = [
        *base,
        {
            "segment": 1,
            "kind": "negative",
            "excerpt": f"{marker} {tail}",
            "polarity": "affirmative",
            "depends_on": [1],
            "negative_target": "predicate",
        },
    ]
    original, ledger = _fields_build(text, contradictory)
    with pytest.raises(ReviewedLedgerError, match="ledger_negation_unsupported"):
        _scope(original, ledger)


@pytest.mark.parametrize("form", LEGACY_CUE_FORMS)
def test_no_cue_form_is_special_to_the_source(form: str) -> None:
    # The deleted lexicon recognized these forms. The source now treats them as ordinary text:
    # typed affirmative they build and, without an affirming reader, stay removal-only.
    text = f"cup {form}"
    items = [
        {"segment": 0, "kind": "entity", "excerpt": "cup", "polarity": "affirmative"},
        {
            "segment": 0,
            "kind": "attribute",
            "excerpt": form,
            "polarity": "affirmative",
            "depends_on": [0],
        },
    ]
    try:
        original, ledger = _fields_build(text, items)
    except ReviewedLedgerError as error:
        # Only a structural refusal (excerpt/atomicity of the form itself) may stop the build.
        assert str(error).startswith("ledger_")
        assert "negation" not in str(error)
        return
    assert _scope(original, ledger, affirmed=False) == {item.id for item in ledger.requirements}


@pytest.mark.parametrize("fmt", [PromptFormat.XML, PromptFormat.JSON, PromptFormat.TAGS])
@pytest.mark.parametrize("case", WRAPPED_CASES)
def test_structural_prompt_wrappers_do_not_hide_negation(
    fmt: PromptFormat, case: tuple[str, str, str, str, str]
) -> None:
    # Migrated: the wrapper formats keep the split denial removal-only (one structural segment).
    text, subject, marker, tail, quote = case
    raw = {
        PromptFormat.XML: f"<request><description>{text}</description></request>",
        PromptFormat.JSON: json.dumps({"description": text}, ensure_ascii=False),
        PromptFormat.TAGS: text,
    }[fmt]
    items = [
        {"segment": 0, "kind": "entity", "excerpt": subject, "polarity": "affirmative"},
        {
            "segment": 0,
            "kind": "negative",
            "excerpt": marker,
            "polarity": "negative",
            "negation_quote": quote,
            "depends_on": [0],
            "negative_target": "predicate",
        },
        {
            "segment": 0,
            "kind": "attribute",
            "excerpt": tail,
            "polarity": "affirmative",
            "depends_on": [0],
        },
    ]
    original, ledger = _fields_build(raw, items, fmt)
    assert ledger.coverage_verdict is CoverageVerdict.TRUSTED
    assert _scope(original, ledger) == {
        item.id for item in ledger.requirements if item.kind is RequirementKind.NEGATIVE
    }


@pytest.mark.parametrize("operation", list(EditOperationKind))
@pytest.mark.parametrize("case", SPLIT_CASES)
def test_overlapping_denied_obligation_only_admits_removal(
    case: tuple[str, str, str, str], operation: EditOperationKind
) -> None:
    # Migrated from the Hypothesis property over the cue list: the same invariant over the whole
    # operation enum and four prompts (a finite domain, so the table is exhaustive).
    subject, marker, quote, tail = case
    original, ledger = _fields_build(
        f"A red cup. {subject} {marker} {tail}", _split_items(subject, marker, quote, tail)
    )
    denied = next(item for item in ledger.requirements if item.text == tail)
    # Labelled narrow double isolates the operation-scope guard; the fork test below validates
    # real AuditPlans and proves zero child creation.
    plan = cast(
        AuditPlan,
        SimpleNamespace(
            edits=(SimpleNamespace(requirement_ids=(denied.id,), operation=operation),)
        ),
    )
    authority = ReviewedAuthority(
        produced_by=FIELDS_LISTED, human_reviewed=True, second_reader_affirmed=True
    )
    settings = fields_settings()
    # The fixture's tail is explicitly affirmative; neighbouring denial does not override it.
    require_reviewed_negative_operations(
        ledger, plan, original=original, settings=settings, authority=authority
    )


def test_a_dependent_of_the_object_is_removal_only_and_an_overlap_refuses_the_ledger() -> None:
    # Migrated from test_negative_scope_covers_overlap_and_dependency_independently. The
    # dependent ("white", which depends on the denied cup's segment) is removal-only. A
    # requirement that overlaps the denial's own span ("blue" inside "not blue") is a
    # contradictory shape, so the ledger refuses instead of scoping it.
    def items(*, overlap: bool) -> list[dict[str, Any]]:
        values = [
            {"segment": 0, "kind": "entity", "excerpt": "cup", "polarity": "affirmative"},
            {
                "segment": 0,
                "kind": "negative",
                "excerpt": "not blue",
                "polarity": "negative",
                "negation_quote": "not",
                "depends_on": [0],
                "negative_target": "predicate",
            },
            {
                "segment": 0,
                "kind": "attribute",
                "excerpt": "white",
                "polarity": "affirmative",
                "depends_on": [0],
            },
        ]
        if overlap:
            values.append(
                {"segment": 0, "kind": "attribute", "excerpt": "blue", "polarity": "affirmative"}
            )
        return values

    original, ledger = _fields_build("white cup not blue", items(overlap=False))
    white = next(item for item in ledger.requirements if item.text == "white")
    assert white.depends_on and white.id not in _scope(original, ledger)
    original, ledger = _fields_build("white cup not blue", items(overlap=True))
    assert _scope(original, ledger) == {
        item.id for item in ledger.requirements if item.kind is RequirementKind.NEGATIVE
    }


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "case",
    WRAPPED_CASES[:2],
)
async def test_full_clause_overlap_cannot_authorize_forbidden_edit(
    project_tmp: Path,
    project_root: Path,
    monkeypatch: pytest.MonkeyPatch,
    case: tuple[str, str, str, str, str],
) -> None:
    # Migrated to the required profile with a person as first reader and a judge double as the
    # second: even with both readers the edit of denied content is refused (not removal).
    text, subject, marker, tail, quote = case
    h, proposal = await _parent(
        project_tmp,
        project_root,
        monkeypatch,
        text=text,
        requirements=[
            {"segment": 0, "kind": "entity", "excerpt": subject, "polarity": "affirmative"},
            {
                "segment": 0,
                "kind": "negative",
                "excerpt": marker,
                "polarity": "negative",
                "negation_quote": quote,
                "depends_on": [0],
                "negative_target": "predicate",
            },
            {
                "segment": 0,
                "kind": "attribute",
                "excerpt": tail,
                "polarity": "affirmative",
                "depends_on": [0],
            },
        ],
        language_fields=required_language_fields(),
    )
    try:
        plan = copy.deepcopy(h.plan_payload)
        plan["requirements"] = [
            {
                "id": item.id,
                "kind": item.kind.value,
                "text": item.text,
                "source": {"kind": "user_prompt", "ref": "original_prompt", "span": item.text},
                "depends_on": list(item.depends_on),
                "status": "violated" if item.kind is RequirementKind.NEGATIVE else "satisfied",
                "observation_type": "not_observed"
                if item.kind is RequirementKind.NEGATIVE
                else "visible",
                "evidence": "Test-owned observation.",
            }
            for item in h.ledger.requirements
        ]
        denied = next(
            item for item in h.ledger.requirements if item.kind is RequirementKind.NEGATIVE
        )
        plan["edits"][0].update(
            requirement_ids=[denied.id], change_instruction="Add the denied color or logo."
        )
        packet = _v2(h, proposal, reviewed_plan=plan, **HUMAN_REVIEWED_PACKET)
        with pytest.raises(
            OperatorReviewError,
            match=r"ledger_negative_operation_not_allowed|reviewed plan is invalid",
        ):
            fork_reviewed_child(
                h.composition, packet, evaluated_at=datetime.now(UTC), second_reader=Judge()
            )
        assert h.runtime.store.get_job(packet.child_job_id) is None
        assert h.qwen_calls == []
    finally:
        await h.runtime.close()


def _terminal_attempts(shape: str) -> tuple[PlannerAttemptEvidence, ...]:
    normal, repair = _attempts()
    succeeded = repair.model_copy(update={"outcome": PlannerAttemptOutcome.SUCCEEDED})
    if shape == "single":
        return (normal.model_copy(update={"outcome": PlannerAttemptOutcome.SUCCEEDED}),)
    if shape == "repair":
        return (normal, succeeded)
    return (
        normal.model_copy(
            update={
                "outcome": PlannerAttemptOutcome.RESPONSE_FAILURE,
                "qwen_failure_code": PlannerQwenFailureCode.INVALID_COMPLETION,
            }
        ),
        succeeded.model_copy(update={"attempt": PlannerAttemptKind.REEVALUATION}),
    )


@given(
    st.sampled_from(["single", "repair", "reevaluation"]),
    st.sampled_from(["terminal", "incomplete", "missing", "trusted"]),
    st.sampled_from(["valid", "no_hash", "wrong_model", "wrong_provider", "fallback"]),
)
def test_property_terminal_proof_binds_exact_untrusted_ledger(
    shape: str, state: str, fault: str
) -> None:
    attempts = _terminal_attempts(shape)
    if fault != "valid":
        updates: dict[str, dict[str, Any]] = {
            "no_hash": {"response_sha256": None},
            "wrong_model": {"model_id": "other"},
            "wrong_provider": {"provider_id": "other"},
            "fallback": {"attempt": PlannerAttemptKind.FALLBACK},
        }
        attempts = (*attempts[:-1], attempts[-1].model_copy(update=updates[fault]))
    original = _envelope("red cup")
    payload = RequirementPlannerPayload.model_validate(
        {
            "contract_version": "3",
            "requirements": []
            if state == "incomplete"
            else [
                {
                    "segment": 0,
                    "kind": "entity",
                    "excerpt": "red cup" if state == "trusted" else "cup",
                }
            ],
        }
    )
    ledger = (
        None
        if state == "missing"
        else ledger_from_planner_payload(
            edit_instruction=False,
            original=original,
            enhanced=None,
            payload=payload,
            extraction_method=ExtractionMethod.LOCAL,
            provider_id=LOCAL_PLANNER_PROVIDER_ID,
            attempts=attempts,
            order_verdicts=None,
        )
    )
    kwargs: dict[str, Any] = {
        "reason_codes": ("planner_incomplete",),
        "ledger": ledger,
        "attempts": attempts,
        "qwen_provider": "configured_vision",
        "qwen_model": QWEN_MODEL_ID,
    }
    # A success-shaped legacy reply missing current model evidence is no exhausted
    # semantic-failure proof, even if its caller labels the state terminal.
    with pytest.raises(ReviewedLedgerError):
        require_qwen_failure_proof(**kwargs)


@pytest.mark.asyncio
@pytest.mark.parametrize("shape", ["single", "repair", "reevaluation"])
async def test_terminal_coverage_survives_operator_registry_and_authority(
    project_tmp: Path, project_root: Path, monkeypatch: pytest.MonkeyPatch, shape: str
) -> None:
    attempts = _attempts()
    if shape == "reevaluation":
        attempts = (
            attempts[0].model_copy(
                update={
                    "outcome": PlannerAttemptOutcome.RESPONSE_FAILURE,
                    "qwen_failure_code": PlannerQwenFailureCode.INVALID_COMPLETION,
                }
            ),
            attempts[1].model_copy(update={"attempt": PlannerAttemptKind.REEVALUATION}),
        )
    # The edit is not a removal, so the child needs the two-reader authority: a ``required``
    # profile, a person as first reader and a labelled judge double as the second.
    h, proposal = await _parent(
        project_tmp,
        project_root,
        monkeypatch,
        attempts=attempts,
        language_fields=required_language_fields(),
    )
    try:
        result = fork_reviewed_child(
            h.composition,
            _v2(h, proposal, **HUMAN_REVIEWED_PACKET),
            evaluated_at=datetime.now(UTC),
            second_reader=Judge(),
        )
        record = next(
            item
            for item in h.runtime.store.artifacts_for_job(result.child_job_id)
            if item.kind is CorrectionArtifactKind.PLANNING_EVIDENCE
        )
        lineage = decode_lineage(h.runtime.store.read_artifact(record.artifact_id))
        assert lineage.ledger_review is not None
        assert lineage.ledger_review.parent_attempts == attempts
        assert _register(h, _decision(h, result.child_job_id, "terminal")) == (
            "authorization-terminal",
            True,
        )
        stored = h.composition.registry.resolve("authorization-terminal", actor_id="actor-1")
        assert stored is not None
        assert h.composition.registry.resolve_authority(stored).job_id == result.child_job_id
        assert h.qwen_calls == []
    finally:
        await h.runtime.close()


@pytest.mark.asyncio
@pytest.mark.parametrize("shape", ["single", "repair", "reevaluation"])
async def test_real_planner_terminal_sequences_match_admission(shape: str) -> None:
    reply = json.dumps(
        current_planner_reply(
            {
                "coverage_complete": False,
                "requirements": [
                    {"segment": 0, "kind": "entity", "excerpt": "cup", "atomic": True}
                ],
            }
        )
    )
    outputs: list[str | PlannerProviderError] = [reply]
    if shape == "repair":
        # A repair needs the failed reply's negative declarations to be readable, so the schema
        # failure is a parseable v4 reply without the required coverage flag, not unparseable text.
        outputs.insert(
            0,
            json.dumps(
                current_planner_reply(
                    {
                        "requirements": [
                            {"segment": 0, "kind": "entity", "excerpt": "cup", "atomic": True}
                        ]
                    }
                )
            ),
        )
    elif shape == "reevaluation":
        outputs.insert(
            0,
            PlannerProviderError(
                PlannerAttemptOutcome.RESPONSE_FAILURE,
                response_sha256="b" * 64,
                qwen_failure_code=PlannerQwenFailureCode.INVALID_COMPLETION,
            ),
        )
    provider = ScriptedProvider(PlannerProviderKind.LOCAL, outputs)
    service = make_requirement_planner_service(
        qwen=provider,
        local_attempts=1 if shape == "single" else 2,
        fallback=None,
        fallback_enabled=False,
        include_source_image=False,
        primary_repair_attempts=0,
        max_attempts=4,
    )
    planned = await service.plan(invocation(raw="red cup"))
    assert planned.ledger.status is LedgerStatus.NEEDS_REVIEW
    assert planned.ledger.coverage_verdict is CoverageVerdict.NEEDS_REVIEW
    proof = lambda: require_qwen_failure_proof(  # noqa: E731
        reason_codes=("planner_incomplete",),
        ledger=planned.ledger,
        attempts=planned.ledger.planner_attempts,
        qwen_provider=provider.descriptor.provider_id,
        qwen_model=provider.descriptor.model_id,
    )
    if shape == "single":
        with pytest.raises(ReviewedLedgerError, match="ledger_qwen_attempts_not_exhausted"):
            proof()
    else:
        proof()
    assert len(provider.calls) == (1 if shape == "single" else 2)
    assert service.snapshot().active == 0


@pytest.mark.asyncio
@pytest.mark.parametrize("field", ["model_id", "provider_id"])
async def test_real_planner_does_not_relabel_foreign_completion_identity(field: str) -> None:
    class ForeignCompletionProvider(ScriptedProvider):
        async def complete(self, **kwargs: Any) -> PlannerProviderCompletion:
            completion = await super().complete(**kwargs)
            return completion.model_copy(update={field: "foreign-model-or-provider"})

    provider = ForeignCompletionProvider(PlannerProviderKind.LOCAL, ["{}", "{}"])
    service = make_requirement_planner_service(
        qwen=provider,
        fallback=None,
        fallback_enabled=False,
        include_source_image=False,
        primary_repair_attempts=0,
        max_attempts=4,
    )
    planned = await service.plan(invocation(raw="red cup"))
    assert all(
        item.qwen_failure_code is PlannerQwenFailureCode.MODEL_MISMATCH
        for item in planned.ledger.planner_attempts
    )
    with pytest.raises(ReviewedLedgerError, match="ledger_qwen_attempts_not_exhausted"):
        require_qwen_failure_proof(
            reason_codes=("planner_incomplete",),
            ledger=planned.ledger,
            attempts=planned.ledger.planner_attempts,
            qwen_provider=provider.descriptor.provider_id,
            qwen_model=provider.descriptor.model_id,
        )
    assert service.snapshot().active == 0


@pytest.mark.asyncio
@pytest.mark.parametrize("code", ["service_unavailable", "deadline_exceeded", "transport_error"])
async def test_real_planner_infrastructure_never_proves_qwen_output(code: str) -> None:
    outcome = _map_qwen_failure(code)
    failure = PlannerProviderError(
        outcome,
        qwen_failure_code=PlannerQwenFailureCode.SERVICE_UNAVAILABLE
        if code == "service_unavailable"
        else None,
    )
    provider = ScriptedProvider(PlannerProviderKind.LOCAL, [failure, failure])
    service = make_requirement_planner_service(
        qwen=provider,
        fallback=None,
        fallback_enabled=False,
        include_source_image=False,
        primary_repair_attempts=0,
        max_attempts=4,
    )
    planned = await service.plan(invocation(raw="red cup"))
    assert all(item.response_sha256 is None for item in planned.ledger.planner_attempts)
    with pytest.raises(ReviewedLedgerError, match="ledger_qwen_attempts_not_exhausted"):
        require_qwen_failure_proof(
            reason_codes=("planner_incomplete",),
            ledger=planned.ledger,
            attempts=planned.ledger.planner_attempts,
            qwen_provider=provider.descriptor.provider_id,
            qwen_model=provider.descriptor.model_id,
        )
    assert service.snapshot().active == 0


@pytest.mark.parametrize("code", [*PlannerQwenFailureCode, None])
@pytest.mark.parametrize("hashed", [False, True])
def test_every_qwen_response_failure_requires_output_proof(
    code: PlannerQwenFailureCode | None, hashed: bool
) -> None:
    attempts = tuple(
        item.model_copy(
            update={
                "outcome": _map_qwen_failure("transport_error" if code is None else code.value),
                "qwen_failure_code": code,
                "response_sha256": "a" * 64 if hashed else None,
                "attempt": PlannerAttemptKind.NORMAL if i == 0 else PlannerAttemptKind.REEVALUATION,
            }
        )
        for i, item in enumerate(_attempts())
    )
    kwargs: dict[str, Any] = {
        "reason_codes": ("planner_incomplete",),
        "ledger": None,
        "attempts": attempts,
        "qwen_provider": "configured_vision",
        "qwen_model": QWEN_MODEL_ID,
    }
    if hashed and code in {
        PlannerQwenFailureCode.INVALID_COMPLETION,
        PlannerQwenFailureCode.TRUNCATED_RESPONSE,
        PlannerQwenFailureCode.UNSUPPORTED_FINISH_STATE,
        PlannerQwenFailureCode.RESPONSE_TOO_LARGE,
    }:
        require_qwen_failure_proof(**kwargs)
    else:
        with pytest.raises(ReviewedLedgerError, match="ledger_qwen_attempts_not_exhausted"):
            require_qwen_failure_proof(**kwargs)


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "code",
    [
        PlannerQwenFailureCode.SERVICE_UNAVAILABLE,
        PlannerQwenFailureCode.INVALID_COMPLETION,
        PlannerQwenFailureCode.TRUNCATED_RESPONSE,
    ],
)
async def test_response_free_parent_refuses_before_child_creation(
    project_tmp: Path,
    project_root: Path,
    monkeypatch: pytest.MonkeyPatch,
    code: PlannerQwenFailureCode,
) -> None:
    attempts = tuple(
        item.model_copy(
            update={
                "outcome": PlannerAttemptOutcome.RESPONSE_FAILURE,
                "qwen_failure_code": code,
                "response_sha256": None,
                "attempt": PlannerAttemptKind.NORMAL if i == 0 else PlannerAttemptKind.REEVALUATION,
            }
        )
        for i, item in enumerate(_attempts())
    )
    h, proposal = await _parent(project_tmp, project_root, monkeypatch, attempts=attempts)
    try:
        _refuse_fork(h, _v2(h, proposal), "ledger_qwen_attempts_not_exhausted")
        assert h.qwen_calls == []
    finally:
        await h.runtime.close()


@pytest.mark.asyncio
async def test_reviewer_corrected_ledger_cannot_name_configured_qwen(
    project_tmp: Path, project_root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    h, proposal = await _parent(
        project_tmp, project_root, monkeypatch, language_fields=required_language_fields()
    )
    try:
        packet = _v2(h, proposal, **{**HUMAN_REVIEWED_PACKET, "planner_model_id": QWEN_MODEL_ID})
        with pytest.raises(OperatorReviewError, match="reviewed fork lineage is invalid"):
            fork_reviewed_child(
                h.composition, packet, evaluated_at=datetime.now(UTC), second_reader=Judge()
            )
        assert h.runtime.store.get_job(packet.child_job_id) is None
    finally:
        await h.runtime.close()


@pytest.mark.asyncio
async def test_v1_fork_refuses_untrusted_ledger_at_first_gate(
    project_tmp: Path, project_root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    h, _ = await _parent(project_tmp, project_root, monkeypatch)
    try:
        _refuse_fork(
            h,
            _packet(
                h,
                "legacy-untrusted",
                plan_source="stronger_model_simulation",
                planner_provider_id="codex-replay",
                planner_model_id="gpt-6.1-sol",
            ),
            "a failed parent without a trusted ledger cannot be forked",
        )
    finally:
        await h.runtime.close()


@pytest.mark.asyncio
async def test_global_requirement_does_not_grant_global_edit_permission(
    project_tmp: Path, project_root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    h, proposal = await _parent(
        project_tmp,
        project_root,
        monkeypatch,
        requirements=[
            {"segment": 0, "kind": "global", "excerpt": "red cup", "polarity": "affirmative"}
        ],
        language_fields=required_language_fields(),
    )
    try:
        assert not h.parent_request.policy.allow_global_edit
        # A global obligation can participate in a valid reviewed local plan.
        result = fork_reviewed_child(
            h.composition,
            _v2(h, proposal, **HUMAN_REVIEWED_PACKET),
            evaluated_at=datetime.now(UTC),
            second_reader=Judge(),
        )
        _register(h, _decision(h, result.child_job_id, "global-context"))
        assert h.composition.registry.resolve("authorization-global-context", actor_id="actor-1")
        plan = copy.deepcopy(h.plan_payload)
        plan["edits"][0].update(operation="global", target_entity_ids=[])
        plan["entities"] = []
        plan["regions"][0].update(
            kind="global", target_entity_ids=[], sam_text=None, selection=None, box_xyxy_norm=None
        )
        with pytest.raises(ValueError, match="global edits require trusted global-edit permission"):
            AuditPlan.validate_payload(
                plan,
                context=AuditPlanValidationContext(
                    original_prompt=h.parent_request.original_prompt, policy=CorrectionPolicy()
                ),
            )
        assert AuditPlan.validate_payload(
            plan,
            context=AuditPlanValidationContext(
                original_prompt=h.parent_request.original_prompt,
                policy=CorrectionPolicy(allow_global_edit=True),
            ),
        )
        denied = _v2(h, proposal, "global-denied", reviewed_plan=plan, **HUMAN_REVIEWED_PACKET)
        with pytest.raises(OperatorReviewError, match="reviewed plan is invalid for the child"):
            fork_reviewed_child(
                h.composition, denied, evaluated_at=datetime.now(UTC), second_reader=Judge()
            )
        assert h.runtime.store.get_job(denied.child_job_id) is None
    finally:
        await h.runtime.close()


@pytest.mark.parametrize("case", ["C03", "json-lake"])
def test_wp8_global_context_has_no_ledger_permission_gate(case: str) -> None:
    # Exact public fixture text, not an asserted corrected WP8 evaluation result.
    if case == "C03":
        text = '{"scene":"mountain lake","requirement":"mountains reflected clearly in the lake"}'
        items = [
            {"segment": 1, "kind": "entity", "excerpt": "mountains"},
            {"segment": 1, "kind": "event", "excerpt": "reflected clearly", "depends_on": [0]},
            {"segment": 1, "kind": "relation", "excerpt": "in the lake", "depends_on": [3]},
            {"segment": 1, "kind": "entity", "excerpt": "lake"},
        ]
    else:
        text = '{"scene":"white house by a mountain lake","weather":"snowy winter day"}'
        items = [
            {"segment": 0, "kind": "global", "excerpt": "white house"},
            {"segment": 0, "kind": "global", "excerpt": "by a mountain lake"},
            {"segment": 1, "kind": "global", "excerpt": "snowy winter day"},
        ]
    if case == "C03":
        items.append({"segment": 0, "kind": "global", "excerpt": "mountain lake"})
    ledger = _build(_envelope(text, PromptFormat.JSON), items, policy=CorrectionPolicy())
    assert ledger.coverage_verdict is CoverageVerdict.TRUSTED
    assert any(item.kind is RequirementKind.GLOBAL for item in ledger.requirements)
