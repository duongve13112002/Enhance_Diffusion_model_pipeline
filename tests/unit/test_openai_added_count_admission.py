"""OpenAI's typed ADD quantity boundary with synthetic ledgers and no source media."""

from __future__ import annotations

from dataclasses import replace
from hashlib import sha256
from pathlib import Path
from types import SimpleNamespace
from typing import Any, cast

import pytest
from hypothesis import given
from hypothesis import strategies as st

from image_correction import automatic_placement, reviewed_placement
from image_correction.add_counts import CountForm, CountReading
from image_correction.audit_plan import EditOperationKind, ObservationType, RequirementStatus
from image_correction.audit_receipt import (
    AUDIT_UNSUPPORTED,
    AuditReceiptView,
    ConfiguredAuditIdentity,
)
from image_correction.audit_service import (
    UNGATED_CHANGE_KINDS,
    AuditExecutionError,
    AuditInvocation,
    QwenAuditService,
)
from image_correction.change_kinds import ChangeKind, ChangeKindGrant, ChangeScope
from image_correction.config import ResolvedRuntimeSettings
from image_correction.contracts import CorrectionPolicy, CorrectionRequest
from image_correction.observation_audit import (
    EditProposal,
    ObservationVerdict,
    PlacementCode,
    PlacementDecision,
    PlacementGroup,
    PlacementOutcome,
    PlacementReply,
    assemble_audit_plan,
    openai_added_quantities,
    validate_placement,
)
from image_correction.paths import ProjectPaths
from image_correction.qwen_client import LocalImageAttachment
from image_correction.requirement_ledger import BoundSourceSelector, RequirementLedger
from image_correction.vlm_prompts import ImageManifestEntry, VlmPromptRenderer
from tests.unit.test_missing_object_placement import LIMITS

ROOT = Path(__file__).resolve().parents[2]
NOUN = "paper kites"
OWNER_ID = "req-count"
TARGET_ID = "req-kite"


def typed_ledger(
    *, version: str = "5", amount: str = "two", noun: str = NOUN, basis: str = "added"
) -> tuple[str, RequirementLedger]:
    prompt = f"Add {amount} {noun}."
    digest = sha256(prompt.encode("utf-8")).hexdigest()
    quantity_start = len("Add ")
    quantity_end = quantity_start + len(amount)
    noun_start = quantity_end + 1
    end = len(prompt) - 1

    def row(
        identifier: str, kind: str, change_kind: str, start: int, dependencies: list[str]
    ) -> dict[str, Any]:
        excerpt = prompt[start:end]
        return {
            "model_atomic": True,
            "id": identifier,
            "kind": kind,
            "text": excerpt,
            "source": {
                "prompt_id": "test-original",
                "prompt_sha256": digest,
                "locator": f"sentence[1][{start}:{end}]",
                "start": start,
                "end": end,
                "excerpt": excerpt,
                "excerpt_sha256": sha256(excerpt.encode("utf-8")).hexdigest(),
                "extraction_method": "claude",
                "provider_id": "claude",
            },
            "depends_on": dependencies,
            **({"binding_evidence": "explicit_no_inference"} if dependencies else {}),
            "change_kind": change_kind,
        }

    data: dict[str, Any] = {
        "contract_version": "3",
        "planner_payload_version": version,
        "ledger_id": "test-ledger",
        "original_prompt_id": "test-original",
        "original_prompt_sha256": digest,
        "status": "complete",
        "coverage_verdict": "trusted",
        "model_coverage_complete": True,
        "requirements": [
            row(OWNER_ID, "count", "count", quantity_start, [TARGET_ID]),
            row(TARGET_ID, "entity", "object_add", noun_start, []),
        ],
        "edit_job": "edit-v1",
        "language_fields": {
            "max_quote_characters": 64,
            "language": ["en"],
            "items": [
                {
                    "item": 0,
                    "segment": 0,
                    "status": "ok",
                    "polarity": "affirmative",
                    "start": quantity_start,
                    "end": end,
                    "count": {
                        "basis": basis,
                        "value": 2,
                        "unit": "single",
                        "digit_bound": False,
                        "start": quantity_start,
                        "end": end,
                        "noun_quote": noun,
                    },
                },
                {
                    "item": 1,
                    "segment": 0,
                    "status": "ok",
                    "polarity": "affirmative",
                    "start": noun_start,
                    "end": end,
                    "plain_noun_phrase": True,
                },
            ],
            "shapes": [{"segment": 0, "shape": "affirmative"}],
        },
    }
    if version == "6":
        data["bound_edit_counts"] = [
            {
                "requirement_id": OWNER_ID,
                "target_ids": [TARGET_ID],
                "basis": basis,
                "value": 2,
                "quantity_span": [quantity_start, quantity_end],
                "noun_span": [noun_start, end],
            }
        ]
    return prompt, RequirementLedger.model_validate(data)


def _with_owner(ledger: RequirementLedger, **update: Any) -> RequirementLedger:
    count, target = ledger.requirements
    return ledger.model_copy(update={"requirements": (count.model_copy(update=update), target)})


def _with_count_record(ledger: RequirementLedger, **update: Any) -> RequirementLedger:
    record = ledger.language_fields
    assert record is not None
    item, target = record.items
    assert item.count is not None
    replaced = item.model_copy(update={"count": item.count.model_copy(update=update)})
    replaced_record = record.model_copy(update={"items": (replaced, target)})
    return ledger.model_copy(update={"language_fields": replaced_record})


def _audit_inputs(
    prompt: str, ledger: RequirementLedger
) -> tuple[QwenAuditService, AuditInvocation]:
    digest = sha256(b"No picture is installed for this test.").hexdigest()
    absent = ROOT / ".tmp" / "add1230" / "no-source-image"
    request = CorrectionRequest.model_validate(
        {
            "request_id": "test-quantity",
            "original_prompt": prompt,
            "source_image_id": "test-source",
            "source_sha256": digest,
            "source_size": {"width": 16, "height": 16},
            "user_selections": {},
            "explicit_reference_ids": [],
            "policy": {"allow_cloud": True, "max_extra_vlm_calls": 0},
            "provider_profile_id": "test-profile",
            "output_dir": "runs/t55h-synthetic-unused",
            "upstream_metadata": {"synthetic": True},
            "edit_job": "edit-v1",
        }
    )

    def forbidden_context() -> Any:
        pytest.fail("audit admission opened its service or provider context")

    manifest = ImageManifestEntry("SOURCE", "test-source", digest, 16, 16)
    invocation = AuditInvocation(
        request=request,
        source_image=LocalImageAttachment(manifest, absent),
        change_kind_ceiling=UNGATED_CHANGE_KINDS,
        trusted_requirement_ledger=ledger,
    )
    assert not absent.exists()
    return QwenAuditService(
        paths=ProjectPaths(ROOT),
        renderer=VlmPromptRenderer(ROOT),
        client_context=forbidden_context,
        service_context=forbidden_context,
        protocol="observation_first_v1",
        not_applicable_kinds=(),
        provider_id="openai",
        configured_model_id="synthetic-model",
    ), invocation


@pytest.mark.parametrize("version", ["5", "6"])
@pytest.mark.parametrize(
    ("basis", "form"),
    [("added", CountForm.DELTA), ("total", CountForm.TOTAL), ("ordinal", CountForm.ORDINAL)],
)
def test_admission_admits_the_typed_count_without_retagging(
    version: str, basis: str, form: CountForm
) -> None:
    prompt, ledger = typed_ledger(version=version, basis=basis)
    service, invocation = _audit_inputs(prompt, ledger)

    (quantity,) = service._admit(invocation)

    assert (quantity.owner_id, quantity.target_id) == (OWNER_ID, TARGET_ID)
    assert (quantity.form, quantity.value) == (form, 2)
    assert ledger.requirements[0].change_kind is ChangeKind.COUNT


def test_openai_has_no_counted_removal_context() -> None:
    prompt, ledger = typed_ledger(basis="removed")
    service, invocation = _audit_inputs(prompt, ledger)

    with pytest.raises(AuditExecutionError) as error:
        service.audit(invocation)

    assert error.value.code == AUDIT_UNSUPPORTED


def test_historical_add_tag_remains_supported() -> None:
    prompt, typed = typed_ledger()
    legacy = _with_owner(typed, change_kind=ChangeKind.OBJECT_ADD).model_copy(
        update={"language_fields": None}
    )
    service, invocation = _audit_inputs(prompt, legacy)

    assert service._admit(invocation) == ()


def test_cloud_consent_remains_an_independent_gate() -> None:
    prompt, ledger = typed_ledger()
    service, invocation = _audit_inputs(prompt, ledger)
    request = invocation.request.model_copy(
        update={"policy": CorrectionPolicy(max_extra_vlm_calls=0)}
    )

    with pytest.raises(AuditExecutionError) as error:
        service.audit(replace(invocation, request=request))

    assert error.value.code == "audit-cloud-not-allowed"


@pytest.mark.parametrize(
    "wrong_kind", [ChangeKind.OBJECT_REMOVE, ChangeKind.OBJECT_REPLACE, ChangeKind.ATTRIBUTE]
)
def test_count_on_a_different_operation_is_refused(wrong_kind: ChangeKind) -> None:
    prompt, ledger = typed_ledger()
    count, target = ledger.requirements
    refused = ledger.model_copy(
        update={"requirements": (count, target.model_copy(update={"change_kind": wrong_kind}))}
    )

    assert openai_added_quantities(refused, prompt) is None


@pytest.mark.parametrize("field", ["basis", "value", "noun_span", "quantity_span", "target_ids"])
def test_conflicting_bound_v6_count_is_refused(field: str) -> None:
    prompt, ledger = typed_ledger(version="6")
    (claim,) = ledger.bound_edit_counts
    conflicts = {
        "basis": "removed",
        "value": 3,
        "noun_span": claim.quantity_span,
        "quantity_span": claim.noun_span,
        "target_ids": (OWNER_ID,),
    }
    malformed = claim.model_copy(update={field: conflicts[field]})
    changed = ledger.model_copy(update={"bound_edit_counts": (malformed,)})

    assert openai_added_quantities(changed, prompt) is None


def test_counted_source_selector_cannot_ride_with_an_add() -> None:
    prompt, ledger = typed_ledger()
    selector = BoundSourceSelector(
        segment=0,
        start=8,
        end=19,
        excerpt=NOUN,
        edit_carrier=OWNER_ID,
        source_target=TARGET_ID,
        retained_anchors=(),
        remove_count=1,
    )
    counted_removal = ledger.model_copy(update={"source_selectors": (selector,)})

    assert openai_added_quantities(counted_removal, prompt) is None


@given(
    st.sampled_from(["two", "2", "hai", "٢"]),
    st.sampled_from(["paper kites", "đuốc", "cafe\u0301"]),
)
def test_one_quantity_binds_only_the_exact_affirmative_noun(amount: str, noun: str) -> None:
    prompt, ledger = typed_ledger(amount=amount, noun=noun)
    (quantity,) = openai_added_quantities(ledger, prompt) or ()
    record = ledger.language_fields
    assert record is not None
    owner, target = record.items

    assert prompt[quantity.noun_span[0] : quantity.noun_span[1]] == noun
    wrong_noun = _with_count_record(ledger, noun_quote="elsewhere")
    assert openai_added_quantities(wrong_noun, prompt) is None
    assert openai_added_quantities(_with_owner(ledger, depends_on=()), prompt) is None
    ambiguous = _with_owner(ledger, depends_on=(TARGET_ID, OWNER_ID))
    assert openai_added_quantities(ambiguous, prompt) is None
    negative = target.model_copy(update={"polarity": "negative"})
    contradicted = record.model_copy(update={"items": (owner, negative)})
    assert (
        openai_added_quantities(ledger.model_copy(update={"language_fields": contradicted}), prompt)
        is None
    )


def test_two_count_rows_for_one_added_object_are_refused() -> None:
    prompt, ledger = typed_ledger()
    owner, target = ledger.requirements
    owner_data = owner.model_dump(mode="json")
    other_owner_data = {**owner_data, "id": "req-second-count"}
    target_data = target.model_dump(mode="json")
    ledger_data = ledger.model_dump(mode="json")

    for count in (owner_data, other_owner_data):
        single = RequirementLedger.model_validate(
            {**ledger_data, "requirements": [count, target_data]}
        )
        (quantity,) = openai_added_quantities(single, prompt) or ()
        assert quantity.target_id == target.id

    duplicate = RequirementLedger.model_validate(
        {**ledger_data, "requirements": [owner_data, other_owner_data, target_data]}
    )
    assert openai_added_quantities(duplicate, prompt) is None


def _placement() -> tuple[PlacementGroup, PlacementReply]:
    group = PlacementGroup(
        slot=0, target=NOUN, indices=(0, 1), keep_indices=(), forbidden_indices=()
    )
    reply = PlacementReply(
        visible_count=0,
        existing_boxes=(),
        anchor=None,
        anchor_keep_index=None,
        keep_boxes={},
        scene_boxes=(),
        forbidden_conflict=None,
        new_boxes=((0.2, 0.2, 0.4, 0.4), (0.6, 0.6, 0.8, 0.8)),
        status="proposed",
        reading=CountReading(CountForm.DELTA, 2, "two"),
    )
    return group, reply


@pytest.mark.parametrize(
    ("form", "value", "quote"),
    [(CountForm.TOTAL, 2, "two"), (CountForm.DELTA, 3, "two"), (CountForm.DELTA, 2, NOUN)],
)
def test_box_validation_rejects_a_different_reading(
    form: CountForm, value: int, quote: str
) -> None:
    prompt, ledger = typed_ledger()
    quantities = openai_added_quantities(ledger, prompt)
    assert quantities
    group, reply = _placement()
    accepted = validate_placement(
        ledger, group, reply, LIMITS, original_prompt=prompt, added_quantities=quantities
    )
    assert accepted.code is None

    refusal = validate_placement(
        ledger,
        group,
        replace(reply, reading=CountReading(form, value, quote)),
        LIMITS,
        original_prompt=prompt,
        added_quantities=quantities,
    )

    assert refusal.code is PlacementCode.COUNT_INCONSISTENT


@pytest.mark.parametrize("editor_placed", [False, True])
def test_a_typed_count_never_grants_a_mixed_kind_edit(editor_placed: bool) -> None:
    prompt, ledger = typed_ledger()
    quantities = openai_added_quantities(ledger, prompt)
    assert quantities
    group, reply = _placement()
    accepted = PlacementDecision(group, None, new_boxes=reply.new_boxes, reading=reply.reading)
    missing = ObservationVerdict(RequirementStatus.VIOLATED, ObservationType.NOT_OBSERVED, "absent")
    proposal = EditProposal("add_missing_object", NOUN, EditOperationKind.ADD, prompt)
    grants = (
        ChangeKindGrant(kind=ChangeKind.OBJECT_ADD, scope=ChangeScope.TARGET),
        ChangeKindGrant(kind=ChangeKind.COUNT, scope=ChangeScope.TARGET),
    )
    codes: list[str] = []

    plan = assemble_audit_plan(
        ledger=ledger,
        verdicts=(missing, missing),
        proposals={0: proposal, 1: proposal},
        placements=None if editor_placed else PlacementOutcome(decisions=(accepted,)),
        editor_placed=editor_placed,
        original_prompt=prompt,
        added_quantities=quantities,
        policy=CorrectionPolicy(change_kinds=grants),
        change_kind_ceiling=grants,
        review_codes=codes,
    )

    assert plan["recommendation"] == "review"
    assert plan["edits"] == []
    if not editor_placed:
        assert "grouped_change_kind_refused" in codes


def test_automatic_replay_keeps_the_quantity_even_without_an_anchor(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    prompt, ledger = typed_ledger()
    _, invocation = _audit_inputs(prompt, ledger)
    request = invocation.request
    digest = sha256(b"synthetic plan").hexdigest()
    view = AuditReceiptView(
        provider_id="openai",
        evidence_source="openai_live",
        request_id=request.request_id,
        source_sha256=request.source_sha256,
        original_prompt_sha256=ledger.original_prompt_sha256,
        plan_sha256=digest,
        model_id="synthetic-model",
        artifacts=(),
    )
    identity = ConfiguredAuditIdentity("openai", "openai_live", "synthetic-model", 1024)
    planner = SimpleNamespace(audit_provider_id="openai")
    resolved = cast(
        ResolvedRuntimeSettings,
        SimpleNamespace(
            settings=SimpleNamespace(requirement_planner=planner),
            project_paths=ProjectPaths(ROOT),
        ),
    )
    # Receipt decoding and image verification are transport-free doubles in this test.
    # Exercise the real request binding and provider-selected quantity proof.
    monkeypatch.setattr(automatic_placement, "parse_audit_receipt", lambda _: view)
    monkeypatch.setattr(automatic_placement, "audit_receipt_view", lambda receipt: receipt)
    monkeypatch.setattr(automatic_placement, "bind_user_reference_audit", lambda *a, **kw: None)
    monkeypatch.setattr(automatic_placement, "refuse_undeclared_audit_pictures", lambda _: None)
    monkeypatch.setattr(automatic_placement, "configured_audit_identity", lambda _: identity)
    verified: list[ConfiguredAuditIdentity] = []

    def verify_receipt(*_args: Any, expected: ConfiguredAuditIdentity) -> AuditReceiptView:
        verified.append(expected)
        return view

    monkeypatch.setattr(automatic_placement, "verify_audit_receipt", verify_receipt)
    evidence = reviewed_placement.PendingPlacementEvidence.model_construct(
        anchor_observation_evidence=None
    )
    stopped = b'{"status": "needs_review", "placement_receipt": {}}'

    replay = automatic_placement.verify_placement_anchor_source(
        resolved, request, ledger, evidence, digest, stopped
    )

    assert replay is not None and not replay.observations
    assert replay.added_quantities == openai_added_quantities(ledger, prompt)
    assert verified == [identity]
    removed = _with_count_record(ledger, basis="removed")
    with pytest.raises(automatic_placement.AutomaticPlacementError):
        automatic_placement.verify_placement_anchor_source(
            resolved, request, removed, evidence, digest, stopped
        )
    assert verified == [identity]


def test_reviewed_placement_rederives_the_quantity_from_the_frozen_provider() -> None:
    prompt, ledger = typed_ledger()
    _, invocation = _audit_inputs(prompt, ledger)

    def proposal(
        provider: str, plan_ledger: RequirementLedger
    ) -> reviewed_placement.PlacementProposal:
        return reviewed_placement.PlacementProposal.model_construct(
            planner_provider_id=provider,
            ledger=plan_ledger,
            parent_request=invocation.request,
        )

    expected = openai_added_quantities(ledger, prompt)
    assert expected
    assert reviewed_placement._proposal_added_quantities(proposal("openai", ledger)) == expected
    assert reviewed_placement._proposal_added_quantities(proposal("local", ledger)) == ()
    with pytest.raises(ValueError, match="quantity is not bound"):
        reviewed_placement._proposal_added_quantities(
            proposal("openai", _with_count_record(ledger, basis="removed"))
        )
