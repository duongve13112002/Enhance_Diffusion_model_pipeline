"""R-261 scripted observation replies. No model, provider or device calls."""

from __future__ import annotations

import hashlib
import json
from dataclasses import replace
from functools import partial
from typing import Literal

import pytest
from hypothesis import given
from hypothesis import strategies as st
from pydantic import ValidationError

from image_correction.audit_plan import RequirementKind
from image_correction.config import GenerationAcceptanceSettings
from image_correction.generation_acceptance import (
    GenerationAcceptanceError,
    accept_generation_candidates,
    build_generation_verification_request,
    judge_candidate,
    ledger_requirements_sha256,
    second_look_rows,
)
from image_correction.generation_planning import is_trusted_generation_ledger
from image_correction.observation_verify import (
    GEN_COUNT_SYSTEM_TEXT,
    GEN_OBSERVATION_VERIFY_REVISION,
    GEN_PREDICATE_REVISION,
    ObservationVerifyError,
    assemble_generation_verification_payload,
    verification_schema,
)
from image_correction.requirement_ledger import RequirementLedger
from image_correction.visual_verifier import (
    SCOPED_COUNT_TEXT,
    GenerationVerificationRequest,
    VerificationRequirementInput,
    VisualVerifierError,
)
from tests.config_factories import generation_acceptance_payload
from tests.unit.generation_acceptance_doubles import (
    JOB_ID,
    LISTED_GATE,
    NEGATIVE_SATISFIED,
    NEGATIVE_VIOLATED,
    UNCLEAR,
    ScriptedTransport,
    generation_candidate,
    real_verifier,
    reference_item,
)
from tests.unit.test_generation_polarity_per_item import _ledger as planner_ledger

checked_ledger = partial(planner_ledger, inventories={})

RESPECTED = "yes - constraint respected"
VIOLATED = "no - constraint violated"
STATE = "the right half of the canvas is left empty"
ACTION = "the cat is not sleeping"


def _ledger(clause: str) -> RequirementLedger:
    subject = "the cat" if clause == ACTION else "the canvas"
    _, ledger = checked_ledger(
        clause,
        [("entity", subject, None), ("negative", clause, None)],
        negation_quotes={1: "not" if clause == ACTION else "empty"},
        scopes={1: ("predicate", [0])},
    )
    return ledger


def _request(
    clause: str,
    *,
    predicates: bool = True,
    ledger: RequirementLedger | None = None,
    scoped_counts: bool = False,
) -> GenerationVerificationRequest:
    return build_generation_verification_request(
        job_id=JOB_ID,
        candidate=generation_candidate(0),
        ledger=_ledger(clause) if ledger is None else ledger,
        original_prompt=clause,
        references=(),
        planner_provider_id="local",
        planner_model_id="qwen-planner",
        predicates=predicates,
        scoped_counts=scoped_counts,
    )


def _key(request: GenerationVerificationRequest) -> str:
    return next(
        f"r{index}"
        for index, item in enumerate(request.requirements)
        if item.kind is RequirementKind.NEGATIVE
    )


@pytest.mark.asyncio
@pytest.mark.parametrize("clause", [STATE, ACTION])
@pytest.mark.parametrize(
    ("answer", "status"),
    [(RESPECTED, "satisfied"), (VIOLATED, "violated"), (UNCLEAR, "unverifiable")],
)
async def test_typed_clause_polarity(clause: str, answer: str, status: str) -> None:
    request = _request(clause)
    key = _key(request)
    transport = ScriptedTransport({key: answer})
    report = await real_verifier(transport).verify_generation_live(request)
    call = transport.calls[0]
    body = json.loads(call.user_text)
    assert body["protocol_revision"] == call.prompt_revision == GEN_PREDICATE_REVISION
    assert report.provenance.prompt_revision == GEN_PREDICATE_REVISION
    assert report.provenance.prompt_sha256 == call.prompt_sha256
    assert "Forbidden predicate" not in call.user_text
    assert "exact clause" in call.system_text
    assert "forbidden state" not in call.system_text
    subject = "the cat" if clause == ACTION else "the canvas"
    judged_text = next(row["requirement"] for row in body["requirements"] if row["key"] == key)
    assert judged_text == f"{clause} (about: {subject})"
    fields = body["output_schema"]["properties"][key]["properties"]
    assert tuple(fields["answer"]["enum"]) == (
        RESPECTED,
        VIOLATED,
        UNCLEAR,
    )
    judged = [
        row.status.value
        for row in report.payload.checks
        if row.requirement_id in request.predicate_ids
    ]
    assert judged == [status]
    if answer == RESPECTED:
        (identifier,) = request.predicate_ids
        refs = (reference_item("k1", "#112233", [identifier]),)
        (review,) = second_look_rows(_ledger(clause), report, refs)
        assert review.text == judged_text
    assert report.provenance.requirements_sha256 == ledger_requirements_sha256(
        _ledger(clause), predicates=True
    )


@pytest.mark.parametrize(
    ("predicates", "count", "revision", "digest"),
    [
        (False, "none", "01", "81e628a89c640ccc6ed8a55b89c02c5b4169a28ca050e7c96842b882dfc91409"),
        (False, "blind", "05", "c943e3142641d71ec6c57c4b3dfcdfe3465584e5e51be6f965f16882f2a2c96c"),
        (False, "scope", "06", "fc2ce6a7136d99fd18a8626a70317cfe7e66c3af2f36920955bbc2daa28d0bc0"),
        (True, "none", "07", "c58f2b0717a5ce22216b1ed40cd93442da3065f4459e9b2e7dfb0e99056db2df"),
        (True, "blind", "08", "9a552dd0e1ea40a5bc61c62e4474811512533a89374a0cef33a85e78cbf0c958"),
        (True, "scope", "09", "2efdc674371c103e38120c58d9d9f71df4be43059fd6d24b89ae41ff21518ce4"),
    ],
)
def test_call_bytes_and_count_grammar(
    predicates: bool, count: Literal["none", "blind", "scope"], revision: str, digest: str
) -> None:
    request = _request(STATE, predicates=predicates)
    if count != "none":
        row = VerificationRequirementInput(
            requirement_id="req_count",
            kind=RequirementKind.COUNT,
            text="two shapes",
            mandatory=True,
            count_scope="whole_scene" if count == "scope" else None,
            count_fields=count == "scope",
        )
        request = request.model_copy(update={"requirements": (*request.requirements, row)})
    call = real_verifier(ScriptedTransport()).build_generation_call(request)
    body = json.loads(call.user_text)
    assert (
        body["protocol_revision"] == call.prompt_revision == f"GEN_OBSERVATION_VERIFY_V{revision}"
    )
    wire = (call.system_text + "\x00" + call.user_text).encode()
    assert hashlib.sha256(wire).hexdigest() == call.prompt_sha256 == digest
    if count != "none":
        assert "original_prompt" not in body
        assert "two shapes" not in call.user_text
        tail = SCOPED_COUNT_TEXT if count == "scope" else GEN_COUNT_SYSTEM_TEXT
        assert call.system_text.endswith(tail)
        last = body["requirements"][-1]["key"]
        assert set(body["output_schema"]["properties"][last]["properties"]) == {
            "requirement",
            "evidence",
            "counted",
            "count_status",
        }


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("context", "revision"), [("none", "07"), ("blind", "08"), ("scope", "09")]
)
@pytest.mark.parametrize("case", ["polarity", "participant"])
async def test_checked_row_distinguishes_polarity_and_participants(
    context: str, revision: str, case: str
) -> None:
    """Scripted picture: the right side is empty, the cat sleeps and the dog is awake."""
    settings = GenerationAcceptanceSettings.model_validate(
        generation_acceptance_payload(predicate_negatives="predicate")
    )
    signatures: list[tuple[str, str]] = []
    scoped = context == "scope"
    for alternative in (False, True):
        rows: list[tuple[str, str, str | None]] = []
        if case == "polarity":
            clause = "the right half left empty"
            prefix = "Avoid" if alternative else "Required"
            prompt = f"A canvas with three balls. {prefix}: {clause}"
            rows.append(("entity", "A canvas", None))
            quote = "Avoid" if alternative else "empty"
            subject = "A canvas"
            target = 0
        else:
            clause = "is not sleeping"
            pronoun = "latter" if alternative else "former"
            prompt = f"the cat and the dog, three balls; the {pronoun} {clause}"
            rows.extend([("entity", "the cat", None), ("entity", "the dog", None)])
            quote = "not"
            subject = "the dog" if alternative else "the cat"
            target = int(alternative)
        scopes: dict[int, tuple[int | str, list[int]]] = {}
        if context != "none":
            rows.extend([("entity", "balls", None), ("count", "three balls", None)])
            scopes[len(rows) - 1] = ("none", [len(rows) - 2])
        index = len(rows)
        scopes[index] = ("predicate", [target])
        rows.append(("negative", clause, None))
        _, ledger = checked_ledger(prompt, rows, negation_quotes={index: quote}, scopes=scopes)
        assert is_trusted_generation_ledger(ledger)
        record = ledger.language_fields
        assert record is not None and all(row.status == "ok" for row in record.items)
        evidence = record.items[index]
        assert evidence.negation_span == (prompt.index(quote), prompt.index(quote) + len(quote))
        request = _request(prompt, ledger=ledger, scoped_counts=scoped)
        transport = ScriptedTransport()
        call = real_verifier(transport).build_generation_call(request)
        body = json.loads(call.user_text)
        key = _key(request)
        label = next(row["requirement"] for row in body["requirements"] if row["key"] == key)
        options = body["output_schema"]["properties"][key]["properties"]["answer"]["enum"]
        if case == "polarity" and alternative:
            assert "Forbidden predicate" in label and subject in label
            legacy = _request(prompt, predicates=False, ledger=ledger, scoped_counts=scoped)
            earlier = real_verifier(transport).build_generation_call(legacy)
            assert call.user_text == earlier.user_text and call.system_text == earlier.system_text
            assert not request.predicate_ids
            assert options == [NEGATIVE_SATISFIED, NEGATIVE_VIOLATED, UNCLEAR]
            answer = NEGATIVE_VIOLATED
        else:
            assert call.prompt_revision == f"GEN_OBSERVATION_VERIFY_V{revision}"
            assert label == f"{clause} (about: {subject})"
            assert options == [RESPECTED, VIOLATED, UNCLEAR]
            answer = VIOLATED if case == "participant" and not alternative else RESPECTED
        assert ("original_prompt" in body) == (context == "none")
        signatures.append((call.user_text, call.prompt_sha256))
        transport.answers = {key: answer}
        transport.counts = {
            f"r{i}": {"counted": 3}
            for i, item in enumerate(request.requirements)
            if item.kind is RequirementKind.COUNT
        }
        result = await accept_generation_candidates(
            job_id=JOB_ID,
            ledger=ledger,
            original_prompt=prompt,
            candidates=[generation_candidate(0)],
            references=(),
            cap_reasons=(),
            settings=settings,
            verifier=real_verifier(transport),
            judge=None,
            dino_client=None,
            planner_provider_id="local",
            planner_model_id="qwen-planner",
            max_identity_references_per_call=settings.max_identity_references_per_call,
            max_identity_extra_calls=settings.max_identity_extra_calls,
            count_gate=replace(LISTED_GATE, scoped_counts=scoped),
        )
        assert transport.calls[0].user_text == call.user_text
        if answer in (VIOLATED, NEGATIVE_VIOLATED):
            assert result.best.status.value == "not_completed" and not result.best.passed
            assert result.best.violated_count == 1
    assert signatures[0][0] != signatures[1][0]
    assert signatures[0][1] != signatures[1][1]


@pytest.mark.asyncio
@pytest.mark.parametrize("context", ["none", "blind", "scope"])
async def test_outer_and_inner_negations_cannot_pass_a_literal_reader(context: str) -> None:
    """Scripted image shows the lid open. Both cues govern the negative row."""
    prompt = (
        "A canvas. Avoid: the lid not closed"
        if context == "none"
        else "A canvas with three balls. Avoid: the lid not closed"
    )
    rows: list[tuple[str, str, str | None]] = [("entity", "A canvas", None)]
    scopes: dict[int, tuple[int | str, list[int]]] = {}
    if context != "none":
        rows.extend([("entity", "balls", None), ("count", "three balls", None)])
        scopes[2] = ("none", [1])
    index = len(rows)
    scopes[index] = ("predicate", [0])
    rows.append(("negative", "the lid not closed", None))
    _, ledger = checked_ledger(
        prompt,
        rows,
        negation_quotes={index: "not"},
        inventories={index: ("Avoid", "not")},
        scopes=scopes,
    )
    assert ledger.language_fields
    proof = ledger.language_fields.items[index].negation_evidence
    assert proof and proof.spans == tuple(
        (prompt.index(cue), prompt.index(cue) + len(cue)) for cue in ("Avoid", "not")
    )
    scoped = context == "scope"
    request = _request(prompt, ledger=ledger, scoped_counts=scoped)
    assert not request.predicate_ids
    transport = ScriptedTransport()
    call = real_verifier(transport).build_generation_call(request)
    legacy = real_verifier(transport).build_generation_call(
        _request(prompt, predicates=False, ledger=ledger, scoped_counts=scoped)
    )
    assert call.user_text == legacy.user_text and call.system_text == legacy.system_text
    assert call.prompt_sha256 == legacy.prompt_sha256
    key = _key(request)
    assert "Forbidden predicate" in call.user_text
    transport.answers = {key: NEGATIVE_VIOLATED}
    transport.counts = {
        f"r{i}": {"counted": 3}
        for i, item in enumerate(request.requirements)
        if item.kind is RequirementKind.COUNT
    }
    settings = GenerationAcceptanceSettings.model_validate(
        generation_acceptance_payload(predicate_negatives="predicate")
    )
    result = await accept_generation_candidates(
        job_id=JOB_ID,
        ledger=ledger,
        original_prompt=prompt,
        candidates=[generation_candidate(0)],
        references=(),
        cap_reasons=(),
        settings=settings,
        verifier=real_verifier(transport),
        judge=None,
        dino_client=None,
        planner_provider_id="local",
        planner_model_id="qwen-planner",
        max_identity_references_per_call=settings.max_identity_references_per_call,
        max_identity_extra_calls=settings.max_identity_extra_calls,
        count_gate=replace(LISTED_GATE, scoped_counts=scoped),
    )
    assert not result.best.passed and result.best.status.value == "not_completed"
    assert result.best.violated_count == 1


@pytest.mark.parametrize(
    "quotes",
    [("never", "never"), ("never", "never empty"), ("not", "never"), ("not", "absent")],
)
def test_unbound_or_overlapping_evidence_cannot_authorize_a_neutral_row(
    quotes: tuple[str, str],
) -> None:
    prompt = "a canvas, never empty and not blue"
    _, ledger = checked_ledger(
        prompt,
        [("entity", "a canvas", None), ("negative", "never empty and not blue", None)],
        negation_quotes={1: "never"},
        scopes={1: ("predicate", [0])},
        inventories={1: quotes},
    )
    assert ledger.language_fields
    assert ledger.language_fields.items[1].status == "refused"
    assert not _request(prompt, ledger=ledger).predicate_ids


@pytest.mark.parametrize(
    ("prompt", "clause", "cues", "eligible"),
    [
        ("a canvas, ne\u0301 pas", "ne\u0301 pas", ("né",), True),
        ("a canvas, not blue and not red", "not red", ("not",), False),
        ("a canvas, Avoid. The lid not closed", "The lid not closed", ("Avoid", "not"), False),
    ],
)
def test_inventory_checks_unique_positions_on_the_original_prompt(
    prompt: str, clause: str, cues: tuple[str, ...], eligible: bool
) -> None:
    _, ledger = checked_ledger(
        prompt,
        [("entity", "a canvas", None), ("negative", clause, None)],
        negation_quotes={1: cues[-1]},
        inventories={1: cues},
        scopes={1: ("predicate", [0])},
    )
    assert ledger.language_fields
    row = ledger.language_fields.items[1]
    if eligible:
        assert row.negation_span == (prompt.index(clause), prompt.index(" pas"))
    elif len(cues) > 1:
        begin = prompt.index(cues[0])
        assert row.negation_evidence
        assert row.negation_evidence.spans[0] == (begin, begin + len(cues[0]))
    else:
        assert row.status == "refused"
    assert bool(_request(prompt, ledger=ledger).predicate_ids) == eligible


def test_single_quote_from_previous_wire_never_claims_completeness() -> None:
    prompt = "Avoid: the lid not closed"
    for negator in ("Avoid", "not"):
        _, ledger = planner_ledger(
            prompt,
            [("entity", "the lid", None), ("negative", "the lid not closed", None)],
            negation_quotes={1: negator},
            scopes={1: ("predicate", [0])},
        )
        assert not _request(prompt, ledger=ledger).predicate_ids


@pytest.mark.parametrize("inventory", [("not",), ("Avoid",), ("Avoid", "not")])
def test_incomplete_or_external_and_two_internal_cues_keep_the_forbidden_row(
    inventory: tuple[str, ...],
) -> None:
    text = "a plate, Avoid the lid not closed"
    excerpt = "Avoid the lid not closed" if len(inventory) == 2 else "the lid not closed"
    _, ledger = checked_ledger(
        text,
        [("entity", "a plate", None), ("negative", excerpt, None)],
        negation_quotes={1: "not"},
        scopes={1: ("predicate", [0])},
        inventories={1: inventory},
    )
    record = ledger.language_fields
    assert record is not None
    row = record.items[1]
    evidence = row.negation_evidence
    assert evidence and row.status == "ok"
    if inventory == ("not",):
        row = row.model_copy(
            update={"negation_evidence": evidence.model_copy(update={"complete": False})}
        )
        ledger = ledger.model_copy(
            update={"language_fields": record.model_copy(update={"items": (record.items[0], row)})}
        )
    assert not _request(text, ledger=ledger).predicate_ids


@given(
    complete=st.booleans(),
    count=st.integers(min_value=0, max_value=4),
    spans=st.lists(
        st.tuples(st.integers(-1, len(ACTION) + 1), st.integers(-1, len(ACTION) + 1)), max_size=3
    ),
)
def test_only_a_complete_single_contained_cue_can_select_the_clause(
    complete: bool, count: int, spans: list[tuple[int, int]]
) -> None:
    ledger = _ledger(ACTION)
    fields = ledger.language_fields
    assert fields is not None
    row = fields.items[1]
    proof = row.negation_evidence
    assert proof and row.start is not None and row.end is not None
    changed = proof.model_copy(update={"complete": complete, "count": count, "spans": tuple(spans)})
    span = spans[0] if spans else None
    amended = row.model_copy(update={"negation_evidence": changed, "negation_span": span})
    record = fields.model_copy(update={"items": (fields.items[0], amended)})
    trial = ledger.model_copy(update={"language_fields": record})
    expected = (
        complete
        and count == 1
        and len(spans) == 1
        and span is not None
        and row.start <= span[0] < span[1] <= row.end
    )
    assert bool(_request(ACTION, ledger=trial).predicate_ids) is expected


def test_absent_ambiguous_and_straddling_quotes_keep_the_legacy_grammar() -> None:
    ledger = _ledger(ACTION)
    fields = ledger.language_fields
    assert fields is not None
    row = fields.items[1]
    assert row.start is not None and row.end is not None
    assert row.negation_span is not None
    dumped = ledger.model_dump(mode="json")
    single = ledger.model_dump(mode="json")
    del single["language_fields"]["items"][1]["negation_evidence"]
    previous = RequirementLedger.model_validate(single)
    assert previous.model_dump(mode="json") == single
    assert not _request(ACTION, ledger=previous).predicate_ids
    del dumped["language_fields"]["items"][1]["negation_span"]
    old = RequirementLedger.model_validate(dumped)
    assert old.model_dump(mode="json") == dumped
    assert not _request(ACTION, ledger=old).predicate_ids
    off = ledger.model_copy(update={"language_fields": None})
    assert not _request(ACTION, ledger=off).predicate_ids
    for updates in (
        {"negation_span": (row.start, row.start)},
        {"negation_span": (row.start, row.end + 1)},
        {"negation_span": (row.start - 1, row.end)},
        {"start": row.start + 1},
        {"polarity": "mixed"},
        {"status": "refused"},
    ):
        changed = row.model_copy(update=updates)
        amended = fields.model_copy(update={"items": (fields.items[0], changed)})
        clone = ledger.model_copy(update={"language_fields": amended})
        assert not _request(ACTION, ledger=clone).predicate_ids
    duplicate = row.model_copy(update={"item": len(fields.items)})
    ambiguous = fields.model_copy(update={"items": (*fields.items, duplicate)})
    clone = ledger.model_copy(update={"language_fields": ambiguous})
    assert not _request(ACTION, ledger=clone).predicate_ids


@pytest.mark.asyncio
async def test_mixed_quote_scopes_preserve_row_local_polarity_on_replay() -> None:
    prompt = "The cat is not sleeping. Avoid: the dog awake"
    _, ledger = checked_ledger(
        prompt,
        [
            ("entity", "The cat", None),
            ("entity", "the dog", None),
            ("negative", "is not sleeping", None),
            ("negative", "the dog awake", None),
        ],
        negation_quotes={2: "not", 3: "Avoid"},
        scopes={2: ("predicate", [0]), 3: ("predicate", [1])},
    )
    replay = RequirementLedger.model_validate_json(ledger.model_dump_json())
    assert replay.sha256 == ledger.sha256
    request = _request(prompt, ledger=replay)
    assert len(request.predicate_ids) == 1
    answers = {
        f"r{i}": RESPECTED if row.requirement_id in request.predicate_ids else NEGATIVE_SATISFIED
        for i, row in enumerate(request.requirements)
        if row.kind is RequirementKind.NEGATIVE
    }
    report = await real_verifier(ScriptedTransport(answers)).verify_generation_live(request)
    assert report.provenance.prompt_revision == GEN_PREDICATE_REVISION
    assert report.provenance.requirements_sha256 == ledger_requirements_sha256(
        ledger, predicates=True
    )
    for row in request.requirements:
        if row.kind is RequirementKind.NEGATIVE:
            excluded = row.requirement_id not in request.predicate_ids
            assert ("Forbidden predicate" in row.text) == excluded
    verifier = real_verifier(ScriptedTransport())
    legacy = verifier.build_generation_call(_request(prompt, predicates=False, ledger=replay))
    selected = verifier.build_generation_call(request)
    old_schema = json.loads(legacy.user_text)["output_schema"]["properties"]
    new_schema = json.loads(selected.user_text)["output_schema"]["properties"]
    assert old_schema.keys() == new_schema.keys()
    changed = {key for key in old_schema if old_schema[key] != new_schema[key]}
    assert changed == {key for key, answer in answers.items() if answer == RESPECTED}
    with pytest.raises(VisualVerifierError):
        crossed = ScriptedTransport(dict.fromkeys(answers, RESPECTED))
        await real_verifier(crossed).verify_generation_live(request)


@pytest.mark.asyncio
async def test_legacy_and_predicate_evidence_cannot_cross() -> None:
    current = _request(STATE)
    legacy = _request(STATE, predicates=False)
    key = _key(current)
    verifier = real_verifier(ScriptedTransport({key: RESPECTED}))
    new = await verifier.verify_generation_live(current)
    old = await real_verifier(ScriptedTransport({key: NEGATIVE_SATISFIED})).verify_generation_live(
        legacy
    )
    assert old.provenance.prompt_revision == GEN_OBSERVATION_VERIFY_REVISION
    assert old.provenance.prompt_sha256 != new.provenance.prompt_sha256
    assert old.provenance.requirements_sha256 != new.provenance.requirements_sha256
    # The grammar remains bound even if two rows have identical judged text.
    from image_correction.visual_verifier import generation_requirements_sha256

    identical = tuple(
        (item.requirement_id, item.kind.value, item.text) for item in current.requirements
    )
    assert new.provenance.requirements_sha256 != generation_requirements_sha256(identical)
    assert "Forbidden predicate" in verifier.build_generation_call(legacy).user_text
    wrong_revision = new.model_copy(
        update={
            "provenance": new.provenance.model_copy(
                update={"prompt_revision": old.provenance.prompt_revision}
            )
        }
    )
    legacy_wrong = old.model_copy(
        update={
            "provenance": old.provenance.model_copy(
                update={"prompt_revision": new.provenance.prompt_revision}
            )
        }
    )
    for report, predicates in (
        (new, False),
        (old, True),
        (wrong_revision, True),
        (legacy_wrong, False),
    ):
        with pytest.raises(
            GenerationAcceptanceError, match="verification_requirement_binding_mismatch"
        ):
            judge_candidate(
                job_id=JOB_ID,
                candidate=generation_candidate(0),
                ledger=_ledger(STATE),
                report=report,
                count_gate=LISTED_GATE,
                predicates=predicates,
            )


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("answer", "passed"), [(RESPECTED, True), (VIOLATED, False), (UNCLEAR, False)]
)
async def test_profile_drives_generation_acceptance(answer: str, passed: bool) -> None:
    settings = GenerationAcceptanceSettings.model_validate(
        generation_acceptance_payload(predicate_negatives="predicate")
    )
    transport = ScriptedTransport({_key(_request(STATE)): answer})
    result = await accept_generation_candidates(
        job_id=JOB_ID,
        ledger=_ledger(STATE),
        original_prompt=STATE,
        candidates=[generation_candidate(0)],
        references=(),
        cap_reasons=(),
        settings=settings,
        verifier=real_verifier(transport),
        judge=None,
        dino_client=None,
        planner_provider_id="local",
        planner_model_id="qwen-planner",
        max_identity_references_per_call=settings.max_identity_references_per_call,
        max_identity_extra_calls=settings.max_identity_extra_calls,
        count_gate=LISTED_GATE,
    )
    assert transport.calls[0].prompt_revision == GEN_PREDICATE_REVISION
    assert result.best.passed is passed


@pytest.mark.asyncio
async def test_entity_bytes_and_mixed_answer_refusal() -> None:
    prompt = "a cat with no spoon"
    _, ledger = checked_ledger(
        prompt,
        [("entity", "a cat", None), ("entity", "spoon", None), ("negative", "no spoon", None)],
        negation_quotes={2: "no"},
        scopes={2: (1, [0, 1])},
    )
    verifier = real_verifier(ScriptedTransport())
    entity_request = _request(prompt, ledger=ledger)
    legacy = verifier.build_generation_call(_request(prompt, ledger=ledger, predicates=False))
    opted = verifier.build_generation_call(entity_request)
    assert (opted.system_text, opted.user_text) == (legacy.system_text, legacy.user_text)
    assert "Excluded entity:" in opted.user_text
    for request, answer in (
        (entity_request, RESPECTED),
        (entity_request, VIOLATED),
        (_request(ACTION), NEGATIVE_SATISFIED),
        (_request(STATE), NEGATIVE_VIOLATED),
        (_request(STATE, predicates=False), RESPECTED),
    ):
        with pytest.raises(VisualVerifierError):
            await real_verifier(ScriptedTransport({_key(request): answer})).verify_generation_live(
                request
            )


@pytest.mark.asyncio
async def test_identical_text_cannot_swap_mixed_row_answers() -> None:
    current = _request(ACTION)
    exclusion = VerificationRequirementInput(
        requirement_id="req_excluded",
        kind=RequirementKind.NEGATIVE,
        mandatory=True,
        text=ACTION,
    )
    mixed = GenerationVerificationRequest.model_validate(
        dict(current.model_dump(), requirements=(exclusion, *current.requirements))
    )
    key = _key(current)
    offset = f"r{int(key[1:]) + 1}"
    for chosen, excluded in ((RESPECTED, NEGATIVE_SATISFIED), (VIOLATED, NEGATIVE_VIOLATED)):
        transport = ScriptedTransport({"r0": excluded, offset: chosen})
        await real_verifier(transport).verify_generation_live(mixed)
        with pytest.raises(VisualVerifierError):
            crossed = ScriptedTransport({"r0": chosen, offset: excluded})
            await real_verifier(crossed).verify_generation_live(mixed)


def test_unknown_or_nonnegative_predicate_id_refused() -> None:
    request = _request(STATE)
    entity_id = next(
        row.requirement_id for row in request.requirements if row.kind is RequirementKind.ENTITY
    )
    for ids in ((entity_id,), ("missing",), request.predicate_ids * 2):
        with pytest.raises(ValidationError, match="unique negative"):
            GenerationVerificationRequest.model_validate(
                dict(request.model_dump(), predicate_ids=ids)
            )


@given(
    kind=st.sampled_from(list(RequirementKind)),
    predicate=st.booleans(),
    answer=st.one_of(
        st.sampled_from(
            (
                RESPECTED,
                VIOLATED,
                NEGATIVE_SATISFIED,
                NEGATIVE_VIOLATED,
                UNCLEAR,
                "yes - clearly shown",
                "no - missing",
                "no - shown but different",
            )
        ),
        st.text(),
    ),
)
def test_only_the_row_vocabulary_is_accepted(
    kind: RequirementKind, predicate: bool, answer: str
) -> None:
    rows = frozenset({0}) if predicate else frozenset()
    text = "clause"
    requirements = ((text, True, kind),)
    if predicate and kind is not RequirementKind.NEGATIVE:
        with pytest.raises(ObservationVerifyError):
            verification_schema(requirements, (), generation=True, predicate_rows=rows)
        return
    schema = verification_schema(requirements, (), generation=True, predicate_rows=rows)
    fields = schema["properties"]["r0"]["properties"]
    if kind is RequirementKind.COUNT:
        assert "answer" not in fields and "counted" in fields
        allowed: set[str] = set()
    elif predicate:
        allowed = {RESPECTED, VIOLATED, UNCLEAR}
    elif kind is RequirementKind.NEGATIVE:
        allowed = {NEGATIVE_SATISFIED, NEGATIVE_VIOLATED, UNCLEAR}
    else:
        allowed = {"yes - clearly shown", "no - missing", "no - shown but different", UNCLEAR}
    if kind is not RequirementKind.COUNT:
        assert set(fields["answer"]["enum"]) == allowed
    payload = {
        "r0": {"requirement": text, "evidence": "Visible.", "answer": answer},
        "other": {"evidence": "Clear.", "answer": "no other damage"},
    }
    try:
        assemble_generation_verification_payload(
            payload, requirements=(("req_a", text, True, True, kind),), predicate_rows=rows
        )
    except ObservationVerifyError:
        assert answer not in allowed
    else:
        assert answer in allowed
