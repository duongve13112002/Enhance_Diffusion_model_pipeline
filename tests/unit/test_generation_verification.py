"""Generation verification request, call builder, output validation and edit-path isolation.

The transport is a labelled double (``ScriptedTransport``); no live verifier is called.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import time
import unicodedata
from pathlib import Path
from typing import Any

import pytest
from pydantic import ValidationError

from image_correction.claude_visual_transport import ClaudeVisualVerifierTransport
from image_correction.editor_contracts import ImageRole
from image_correction.generation_acceptance import (
    GenerationCandidate,
    build_generation_verification_request,
)
from image_correction.immutables import deep_thaw
from image_correction.language_fields import CountReading
from image_correction.observation_verify import (
    GEN_BLIND_VERIFY_SYSTEM_TEXT,
    GEN_COUNT_SYSTEM_TEXT,
    GEN_COUNT_VERIFY_REVISION,
    GEN_OBSERVATION_VERIFY_REVISION,
    GEN_VERIFY_SYSTEM_TEXT,
    VERIFY_SYSTEM_TEXT,
    ObservationVerifyError,
    assemble_generation_verification_payload,
    assemble_verification_payload,
)
from image_correction.requirement_ledger import RequirementKind
from image_correction.visual_verifier import (
    CLAUDE_RUNTIME_REVISION,
    GenerationVerificationRequest,
    VerificationReference,
    VerificationRequirementInput,
    VisualVerifier,
    VisualVerifierError,
)
from tests.unit.claude_fixtures import ROOT, FakeClient, client, message, settings
from tests.unit.generation_acceptance_doubles import (
    DIFFERENT,
    JOB_ID,
    MISSING,
    NEGATIVE_VIOLATED,
    PROMPT_TAGS,
    UNCLEAR,
    ScriptedTransport,
    count_ledger,
    generation_candidate,
    image_payload,
    observation_reply,
    real_verifier,
    reference_item,
    tags_ledger,
    verifier_settings,
)

PROMPT, LEDGER = tags_ledger()
FOLDED = LEDGER.negative_carrier_ids()
IDS = tuple(item.id for item in LEDGER.requirements if item.id not in FOLDED)


def _request(
    candidate: GenerationCandidate | None = None,
    *,
    references: tuple[Any, ...] = (),
    job: str = JOB_ID,
) -> GenerationVerificationRequest:
    return build_generation_verification_request(
        job_id=job,
        candidate=candidate or generation_candidate(0, "red"),
        ledger=LEDGER,
        original_prompt=PROMPT,
        references=references,
        planner_provider_id="qwen",
        planner_model_id="qwen-planner",
    )


def _requirement(**overrides: Any) -> VerificationRequirementInput:
    values: dict[str, Any] = {
        "requirement_id": "req_x",
        "kind": RequirementKind.ENTITY,
        "text": "a horse",
        "mandatory": True,
        "applicable": True,
    }
    values.update(overrides)
    return VerificationRequirementInput(**values)


def _model_copy_request(**update: Any) -> GenerationVerificationRequest:
    base = _request()
    return GenerationVerificationRequest.model_validate({**base.model_dump(), **update})


# --- request model -----------------------------------------------------------------------


def test_request_refuses_optional_or_inapplicable_requirements() -> None:
    # An enhancer-added detail would arrive as optional; it can never become a check.
    for bad in (_requirement(mandatory=False), _requirement(applicable=False)):
        with pytest.raises(ValidationError, match="mandatory applicable"):
            _model_copy_request(requirements=(bad,))


def test_request_refuses_a_non_candidate_image_and_blank_prompt() -> None:
    reference_role = image_payload("cand-x", ImageRole.REFERENCE, "red")
    with pytest.raises(ValidationError, match="candidate-role"):
        _model_copy_request(candidate=reference_role)
    with pytest.raises(ValidationError, match="blank"):
        _model_copy_request(original_prompt="   ")


def test_request_refuses_duplicate_ids_and_unknown_requirements() -> None:
    first = _requirement(requirement_id="req_a")
    with pytest.raises(ValidationError, match="unique"):
        _model_copy_request(requirements=(first, first))
    ref = reference_item("k1", "blue", ["req_missing"])
    with pytest.raises(ValidationError, match="unknown verification requirement"):
        _model_copy_request(
            requirements=(first,),
            references=(
                VerificationReference(
                    reference_id="k1",
                    image=ref.image,
                    role_description="d",
                    requirement_ids=("req_missing",),
                ),
            ),
        )


def test_request_refuses_a_reference_with_preservation_ids() -> None:
    ref = reference_item("k1", "blue", [IDS[0]])
    reference = VerificationReference(
        reference_id="k1",
        image=ref.image,
        role_description="d",
        requirement_ids=(IDS[0],),
        preservation_ids=("keep_1",),
    )
    with pytest.raises(ValidationError, match="no preservation goals"):
        _model_copy_request(references=(reference,))


def test_request_has_no_preservation_goals_or_structure() -> None:
    request = _request()
    assert request.preservation_goals == () and request.requires_global_structure is False
    context = request.validation_context()
    assert tuple(item.requirement_id for item in context.requirements) == IDS


# --- call builder ------------------------------------------------------------------------


def test_generation_call_has_candidate_and_references_but_no_source() -> None:
    refs = (reference_item("k1", "blue", [IDS[0]]),)
    request = _request(references=refs)
    call = real_verifier(ScriptedTransport()).build_generation_call(request)
    assert [item.label for item in call.images] == ["CANDIDATE", "REFERENCE:k1"]
    assert [item.order for item in call.images] == [0, 1]
    # The default ledger has no COUNT item, so the call does not read counts (decision 295 F1).
    assert call.prompt_revision == GEN_OBSERVATION_VERIFY_REVISION == "GEN_OBSERVATION_VERIFY_V01"
    assert call.system_text == GEN_VERIFY_SYSTEM_TEXT
    assert GEN_VERIFY_SYSTEM_TEXT != VERIFY_SYSTEM_TEXT
    assert "SOURCE" in GEN_VERIFY_SYSTEM_TEXT and "no SOURCE image" in GEN_VERIFY_SYSTEM_TEXT
    assert call.request_id == request.request_id == f"{JOB_ID}-c0"
    assert call.evidence_source == "local_live"
    body = json.loads(call.user_text)
    assert body["protocol_revision"] == GEN_OBSERVATION_VERIFY_REVISION
    assert body["original_prompt"] == PROMPT
    assert [item["key"] for item in body["requirements"]] == ["r0", "r1", "r2", "r3"]
    assert set(body) == {
        "protocol_revision",
        "original_prompt",
        "requirements",
        "images",
        "output_schema",
    }
    assert all(item.get("preservation_ids", []) == [] for item in body["images"])
    assert "SOURCE" not in call.user_text


def test_a_count_ledger_call_reads_counts() -> None:
    prompt, ledger = count_ledger(readings=None, tags=("en",))
    request = build_generation_verification_request(
        job_id=JOB_ID,
        candidate=generation_candidate(0, "red"),
        ledger=ledger,
        original_prompt=prompt,
        references=(),
        planner_provider_id="qwen",
        planner_model_id="qwen-planner",
    )
    call = real_verifier(ScriptedTransport()).build_generation_call(request)
    # The planner-bound ledger has a COUNT item ("Two horses"), so the call reads counts.
    assert call.prompt_revision == GEN_COUNT_VERIFY_REVISION == "GEN_OBSERVATION_VERIFY_V04"
    # Decision 940: a count call drops the number clause from the base text (blind head).
    assert call.system_text == GEN_BLIND_VERIFY_SYSTEM_TEXT + "\n\n" + GEN_COUNT_SYSTEM_TEXT
    assert GEN_BLIND_VERIFY_SYSTEM_TEXT != GEN_VERIFY_SYSTEM_TEXT
    assert "requested number" not in call.system_text
    assert json.loads(call.user_text)["protocol_revision"] == GEN_COUNT_VERIFY_REVISION


@pytest.mark.parametrize("mode", ["json_schema", "prompt_only"])
@pytest.mark.parametrize("observed", [1, True], ids=["wrong-count", "wrong-type"])
async def test_claude_generation_count_keeps_local_validation(
    tmp_path: Path, mode: str, observed: int | bool
) -> None:
    prompt, ledger = count_ledger(
        readings={1: CountReading("total", 2, None, "single", False, "horses")}, tags=("en",)
    )
    request = build_generation_verification_request(
        job_id=JOB_ID,
        candidate=generation_candidate(0, "red"),
        ledger=ledger,
        original_prompt=prompt,
        references=(),
        planner_provider_id="qwen",
        planner_model_id="qwen-planner",
        allow_cloud=True,
    )
    fake = FakeClient()
    stage, store, _ = client(tmp_path, configured=settings(response_format_mode=mode), fake=fake)
    verifier = VisualVerifier(
        ROOT,
        verifier_settings(
            verifier_provider_id="claude",
            verifier_model_id=stage.settings.model_id,
            verifier_runtime_revision=CLAUDE_RUNTIME_REVISION,
        ),
        ClaudeVisualVerifierTransport(stage, allow_cloud=True),
    )
    call = verifier.build_generation_call(request)
    (key,) = (
        k
        for k, prop in call.response_schema["properties"].items()
        if "counted" in prop["properties"]
    )
    fake.reply = message(
        observation_reply(
            call,
            {key: DIFFERENT},
            counts={key: {"counted": observed}},
        )
    )
    if type(observed) is bool:
        with pytest.raises(VisualVerifierError, match="strict validation"):
            await verifier.verify_generation_live(request)
    else:
        report = await verifier.verify_generation_live(request)
        (check,) = (check for check in report.payload.checks if check.count is not None)
        assert check.count is not None and check.count.observed == observed
        assert check.status.value == "violated"
    (sent,) = fake.calls
    if mode == "prompt_only":
        assert "one bare JSON object" in sent["system"]
        blocks = sent["messages"][0]["content"]
        assert json.loads(blocks[-2]["text"].split("\n", 1)[1]) == deep_thaw(call.response_schema)
    assert store.counts()["successful"] == 1 and fake.closed


def test_generation_call_images_are_the_exact_unmodified_bytes() -> None:
    candidate = generation_candidate(0, "red")
    call = real_verifier(ScriptedTransport()).build_generation_call(_request(candidate))
    assert call.images[0].content == candidate.image.data
    assert (
        call.images[0].sha256
        == candidate.image.descriptor.sha256
        == hashlib.sha256(candidate.image.data).hexdigest()
    )


def test_schema_uses_the_negative_answer_set_for_negative_requirements() -> None:
    # NEG-01: the negative requirement offers present/absent answers, not yes/no.
    call = real_verifier(ScriptedTransport()).build_generation_call(_request())
    props = call.response_schema["properties"]
    negative = props["r2"]["properties"]["answer"]["enum"]
    plain = props["r0"]["properties"]["answer"]["enum"]
    assert "yes - forbidden item absent" in negative and "yes - clearly shown" not in negative
    assert "yes - clearly shown" in plain and "yes - forbidden item absent" not in plain
    (carrier_id,) = FOLDED
    assert (
        props["r2"]["properties"]["requirement"]["const"]
        == f"spoon [Excluded entity: {carrier_id} (spoon)]"
    )
    assert set(props) == {"r0", "r1", "r2", "r3", "other"}


def test_generation_call_refuses_unqualified_protocols_and_providers() -> None:
    request = _request()
    full = real_verifier(ScriptedTransport(), protocol="full_payload_v06")
    with pytest.raises(VisualVerifierError) as protocol:
        full.build_generation_call(request)
    assert protocol.value.code == "generation_verification_protocol_unsupported"
    claude = real_verifier(
        ScriptedTransport(),
        verifier_provider_id="claude",
        verifier_runtime_revision=CLAUDE_RUNTIME_REVISION,
    )
    # Decision 248: Claude is admitted only for a request that allows the cloud (the labelled
    # escalation); without that policy the call is refused before any image is read.
    with pytest.raises(VisualVerifierError) as provider:
        claude.build_generation_call(request)
    assert provider.value.code == "claude_cloud_not_allowed"
    cloud = build_generation_verification_request(
        job_id=JOB_ID,
        candidate=generation_candidate(0, "red"),
        ledger=LEDGER,
        original_prompt=PROMPT,
        references=(),
        planner_provider_id="qwen",
        planner_model_id="qwen-planner",
        allow_cloud=True,
    )
    assert claude.build_generation_call(cloud).evidence_source == "claude_live"
    assert real_verifier(ScriptedTransport()).build_generation_call(request).evidence_source != (
        "claude_live"
    )
    with pytest.raises(TypeError):
        real_verifier(ScriptedTransport()).build_generation_call(object())  # type: ignore[arg-type]


def test_uni02_multibyte_prompt_is_measured_in_bytes_against_the_budget() -> None:
    # UNI-02: the same number of characters costs more bytes when they are multibyte, so a
    # budget that fits the ASCII prompt refuses the accented one before any transport call.
    def request_for(text: str) -> GenerationVerificationRequest:
        prompt, ledger = tags_ledger(text)
        return build_generation_verification_request(
            job_id=JOB_ID,
            candidate=generation_candidate(0, "red"),
            ledger=ledger,
            original_prompt=prompt,
            references=(),
            planner_provider_id="qwen",
            planner_model_id="qwen-planner",
        )

    ascii_request = request_for("entity:" + "a" * 60)
    multibyte_request = request_for("entity:" + "é" * 60)
    probe = real_verifier(ScriptedTransport()).build_generation_call(ascii_request)
    ascii_bytes = len(probe.system_text.encode()) + len(probe.user_text.encode())
    transport = ScriptedTransport()
    tight = real_verifier(transport, max_prompt_bytes=ascii_bytes + 20)
    assert tight.build_generation_call(ascii_request).prompt_sha256
    with pytest.raises(VisualVerifierError) as caught:
        tight.build_generation_call(multibyte_request)
    assert caught.value.code == "visual_prompt_too_large"
    assert transport.calls == []


# --- live verification -------------------------------------------------------------------


@pytest.mark.asyncio
async def test_live_report_binds_request_ledger_bytes_and_revision() -> None:
    candidate = generation_candidate(3, "green")
    request = _request(candidate)
    transport = ScriptedTransport()
    report = await real_verifier(transport).verify_generation_live(request)
    provenance = report.provenance
    assert (provenance.request_id, provenance.ledger_sha256) == (
        f"{JOB_ID}-c3",
        LEDGER.sha256,
    )
    assert provenance.candidate_sha256 == candidate.image.descriptor.sha256
    assert provenance.prompt_revision == GEN_OBSERVATION_VERIFY_REVISION
    assert provenance.prompt_sha256 == transport.calls[0].prompt_sha256
    assert provenance.verifier_provider_id == "local" and provenance.is_trusted_verifier
    assert [item.status.value for item in report.payload.checks] == ["satisfied"] * 4
    assert len(transport.calls) == 1


@pytest.mark.asyncio
async def test_live_answers_map_to_statuses_by_kind() -> None:
    transport = ScriptedTransport({"r0": MISSING, "r2": NEGATIVE_VIOLATED, "r3": UNCLEAR})
    report = await real_verifier(transport).verify_generation_live(_request())
    assert [item.status.value for item in report.payload.checks] == [
        "violated",
        "satisfied",
        "violated",
        "unverifiable",
    ]


@pytest.mark.asyncio
async def test_untrusted_scope_is_recorded_not_trusted() -> None:
    report = await real_verifier(
        ScriptedTransport(), independence_scope="model"
    ).verify_generation_live(_request())
    assert report.provenance.relation == "same_provider_different_model"
    assert report.provenance.is_trusted_verifier is True
    same = await real_verifier(
        ScriptedTransport(), independence_scope="model", verifier_model_id="qwen-planner"
    ).verify_generation_live(_request())
    assert same.provenance.relation == "same_model" and not same.provenance.is_trusted_verifier


def _mutate(edit: Any) -> Any:
    def per_call(call: Any) -> str:
        reply = json.loads(observation_reply(call, None))
        edit(reply)
        return json.dumps(reply, ensure_ascii=False)

    return per_call


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "edit",
    [
        lambda r: r.pop("r1"),
        lambda r: r.pop("other"),
        lambda r: r.update(
            r4={"requirement": "x", "evidence": "e", "answer": "yes - clearly shown"}
        ),
        lambda r: r["r0"].update(requirement="a different horse"),
        lambda r: r["r0"].update(answer="maybe"),
        lambda r: r["r2"].update(answer="yes - clearly shown"),
        lambda r: r["r0"].update(evidence=""),
        lambda r: r["r0"].update(extra="field"),
        lambda r: r["other"].update(answer="no - missing"),
    ],
)
async def test_invalid_replies_are_refused_with_one_fixed_code(edit: Any) -> None:
    with pytest.raises(VisualVerifierError) as caught:
        await real_verifier(ScriptedTransport(per_call=_mutate(edit))).verify_generation_live(
            _request()
        )
    assert caught.value.code == "visual_verifier_output_invalid"


@pytest.mark.asyncio
@pytest.mark.parametrize("raw", [None, b"{}", 3, "[]", "not json", '{"r0":1}'])
async def test_non_object_json_text_is_refused(raw: object) -> None:
    with pytest.raises(VisualVerifierError) as caught:
        await real_verifier(
            ScriptedTransport(raw=raw if raw is not None else 0)
        ).verify_generation_live(_request())
    assert caught.value.code == "visual_verifier_output_invalid"


@pytest.mark.asyncio
async def test_duplicate_json_keys_in_a_reply_are_refused() -> None:
    def per_call(call: Any) -> str:
        text = observation_reply(call, None)
        return text[:-1] + ',"r0":' + json.dumps(json.loads(text)["r0"]) + "}"

    with pytest.raises(VisualVerifierError):
        await real_verifier(ScriptedTransport(per_call=per_call)).verify_generation_live(_request())


@pytest.mark.asyncio
async def test_expired_deadline_fails_before_any_transport_call() -> None:
    transport = ScriptedTransport()
    with pytest.raises(VisualVerifierError) as caught:
        await real_verifier(transport).verify_generation_live(
            _request(), deadline_monotonic=time.monotonic() - 1.0
        )
    assert caught.value.code == "visual_verifier_timeout"
    assert transport.calls == []


@pytest.mark.asyncio
async def test_transport_errors_are_mapped_and_cancellation_propagates() -> None:
    with pytest.raises(VisualVerifierError):
        await real_verifier(
            ScriptedTransport(error=RuntimeError("secret C:\\path"))
        ).verify_generation_live(_request())
    with pytest.raises(asyncio.CancelledError):
        await real_verifier(
            ScriptedTransport(error=asyncio.CancelledError())
        ).verify_generation_live(_request())


@pytest.mark.asyncio
async def test_each_candidate_call_carries_its_own_request_id() -> None:
    transport = ScriptedTransport()
    verifier = real_verifier(transport)
    await verifier.verify_generation_live(_request(generation_candidate(0, "red")))
    await verifier.verify_generation_live(_request(generation_candidate(1, "green")))
    assert [call.request_id for call in transport.calls] == [f"{JOB_ID}-c0", f"{JOB_ID}-c1"]
    assert transport.calls[0].images[0].sha256 != transport.calls[1].images[0].sha256


# --- the assembler: generation mode versus the unchanged edit mode -----------------------


def _assembled(label: str, restated: str, *, generation: bool) -> Any:
    requirements = (("req_a", label, True, True, RequirementKind.ENTITY),)
    reply = {
        "r0": {"requirement": restated, "evidence": "It shows.", "answer": "yes - clearly shown"},
        "other": {"evidence": "Nothing.", "answer": "no other damage"},
    }
    if generation:
        return assemble_generation_verification_payload(reply, requirements=requirements)
    return assemble_verification_payload(
        reply, requirements=requirements, preservation_goals=(), require_global_structure=False
    )


def test_uni01_generation_restatement_is_nfc_equivalent_but_not_nfkc_folded() -> None:
    label = "caf\u00e9"
    decomposed = unicodedata.normalize("NFD", label)
    assert decomposed != label
    assert _assembled(label, decomposed, generation=True)["checks"][0]["status"] == "satisfied"
    for lookalike in ("\uff43af\u00e9", "cafe\u0301 ", "caf\u00e9\u200b"):
        with pytest.raises(ObservationVerifyError, match="did not restate"):
            _assembled(label, lookalike, generation=True)


def test_edit_assembler_keeps_exact_restatement() -> None:
    label = "caf\u00e9"
    assert _assembled(label, label, generation=False)["checks"][0]["status"] == "satisfied"
    with pytest.raises(ObservationVerifyError, match="did not restate"):
        _assembled(label, unicodedata.normalize("NFD", label), generation=False)


def test_edit_system_text_still_speaks_of_source_and_edit() -> None:
    assert "SOURCE is the image before the edit" in VERIFY_SYSTEM_TEXT
    assert "GEN_" not in VERIFY_SYSTEM_TEXT


def test_settings_default_provider_budget_is_shared_with_the_edit_path() -> None:
    settings = verifier_settings()
    assert settings.max_images == 66 and PROMPT_TAGS
