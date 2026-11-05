"""Decision 555 (1A) part C: the Gemini planning judges (pre-mortem C7-C20).

The Gemini SDK is a labelled double; the ledger is the real SQLite one. No network, no key.
"""

from __future__ import annotations

import asyncio
import hashlib
from pathlib import Path
from typing import Any

import pytest

from image_correction.auto_reference_access import ReferenceWireValue
from image_correction.auto_reference_audit import JudgeReplyError
from image_correction.auto_reference_judge_receipt import (
    KIND_AUDIT,
    KIND_NEGATION,
    JudgeReceiptError,
    verify_judge_receipt,
)
from image_correction.auto_reference_negation_judge import NegationJudgeError
from image_correction.gemini_vlm_ledger import GeminiVlmCallLedger
from image_correction.gemini_vlm_manifest import parse_gemini_job_manifest
from image_correction.gemini_vlm_provider import GeminiVlmProvider
from image_correction.gemini_vlm_settings import GEMINI_REFERENCE_JUDGE_STAGE
from image_correction.paths import ProjectPaths
from image_correction.qwen_client import InlineImageAttachment
from image_correction.reference_judge_providers import (
    GEMINI_REFERENCE_JUDGE_CALL_PREFIX,
    GeminiJudgeRefusedError,
    GeminiReferenceJudge,
    bound_judge_session,
)
from image_correction.secrets import SecretLoader
from tests.support.network_guard import no_network  # noqa: F401
from tests.unit import gemini_vlm_fixtures as fx
from tests.unit.test_gemini_vlm_provider import (
    DUMMY_KEY,
    IMAGES,
    FakeClient,
    png,
    response,
    write_key,
)
from tests.unit.test_vlm_gaps_1a_ledger_modes import ModeRig

pytestmark = pytest.mark.usefixtures("no_network")

REQUEST = "req-judge-e"
LEDGER = hashlib.sha256(b"ledger").hexdigest()
VERDICTS = '{"verdicts": []}'
SCHEMA = {"type": "object", "properties": {"verdicts": {"type": "array"}}}


def rig_for(root: Path, *, stage_limit: int = 20) -> ModeRig:
    raw = fx.with_changes(
        {
            "stages": [GEMINI_REFERENCE_JUDGE_STAGE],
            "stage_limits": {GEMINI_REFERENCE_JUDGE_STAGE: stage_limit},
            "send_images": True,
            "images": IMAGES,
            "max_calls_per_job": 8,
        }
    )
    settings, data = fx.bound(raw, [("edit", fx.job_digest(0)), ("generate", fx.job_digest(1))])
    manifest = parse_gemini_job_manifest(data, settings)
    root.mkdir(parents=True, exist_ok=True)
    write_key(root, DUMMY_KEY + "\n")
    paths = ProjectPaths(root)
    ledger = GeminiVlmCallLedger(paths, settings, manifest, clock=fx.Clock())
    return ModeRig(root, settings, manifest, ledger, paths)


def judge_for(
    rig: ModeRig, behaviours: list[Any], *, mode: str = "edit", role_cap: int | None = None
) -> tuple[GeminiReferenceJudge, list[FakeClient]]:
    clients: list[FakeClient] = []
    queue = list(behaviours)

    def factory(**_kwargs: Any) -> FakeClient:
        behaviour = queue.pop(0) if len(queue) > 1 else queue[0]
        client = FakeClient(behaviour)
        clients.append(client)
        return client

    provider = GeminiVlmProvider(
        settings=rig.settings,
        manifest=rig.manifest,
        ledger=rig.ledger,
        secret_loader=SecretLoader(rig.paths),
        stage=GEMINI_REFERENCE_JUDGE_STAGE,
        call_prefix=GEMINI_REFERENCE_JUDGE_CALL_PREFIX,
        model_id=rig.settings.model,
        client_factory=factory,
    )
    return GeminiReferenceJudge(provider, mode=mode, role_cap=role_cap), clients


def session_of(
    judge: GeminiReferenceJudge, *, digest_index: int = 0, allow_cloud: bool = True
) -> Any:
    return judge.new_session(
        request_id=REQUEST,
        ledger_sha256=LEDGER,
        original_prompt_sha256=fx.job_digest(digest_index),
        allow_cloud=allow_cloud,
    )


def ask_negation(judge: GeminiReferenceJudge) -> Any:
    return judge.negation_judge()(
        system_text="system",
        user_text="user",
        owner_run_id="owner",
        response_schema=SCHEMA,
        timeout_seconds=20.0,
    )


def reference_image(label: str = "SOURCE", name: str = "source-image") -> InlineImageAttachment:
    data = png()
    return InlineImageAttachment(
        label, name, hashlib.sha256(data).hexdigest(), "image/png", 256, 256, data
    )


def ask_audit(judge: GeminiReferenceJudge, images: tuple[Any, ...] | None = None) -> Any:
    return judge.audit_judge()(
        system_text="system",
        user_text="user",
        images=(reference_image(),) if images is None else images,
        owner_run_id="owner",
        response_schema=SCHEMA,
    )


def test_a_negation_call_is_one_ledger_row_under_the_judge_stage_and_the_stated_mode(
    project_tmp: Path,
) -> None:
    rig = rig_for(project_tmp)
    judge, clients = judge_for(rig, [response(VERDICTS)])
    session = session_of(judge)
    with bound_judge_session(session):
        reply = ask_negation(judge)

    assert reply.model == rig.settings.model and reply.content == VERDICTS
    assert rig.rows() == [(REQUEST, "edit", GEMINI_REFERENCE_JUDGE_STAGE)]
    assert len(clients) == 1
    (record,) = session.records
    assert (record.kind, record.outcome, record.identity_verified) == (
        KIND_NEGATION,
        "answered",
        True,
    )
    assert record.response_sha256 == reply.sha256


def test_the_receipt_verifies_and_every_call_names_a_ledger_row(project_tmp: Path) -> None:
    rig = rig_for(project_tmp)
    judge, _ = judge_for(rig, [response(VERDICTS)])
    session = session_of(judge)
    with bound_judge_session(session):
        negation = ask_negation(judge)
        audit = ask_audit(judge)

    receipt = judge.finish(session)
    booked = {
        hashlib.sha256(item.encode()).hexdigest()
        for item in judge._provider.booked_call_ids(REQUEST)
    }
    verified = verify_judge_receipt(
        receipt,
        expected=judge.identity,
        request_id=REQUEST,
        ledger_sha256=LEDGER,
        original_prompt_sha256=fx.job_digest(0),
        reply_digests={KIND_NEGATION: [negation.sha256], KIND_AUDIT: [audit[1]]},
        ledger_call_hashes=booked,
    )
    assert [item.kind for item in verified.calls] == [KIND_NEGATION, KIND_AUDIT]
    assert len(booked) == 2


def test_a_receipt_entry_without_a_ledger_row_is_refused_at_finish(project_tmp: Path) -> None:
    rig = rig_for(project_tmp)
    judge, _ = judge_for(rig, [response(VERDICTS)])
    other, _ = judge_for(rig_for(project_tmp / "other"), [response(VERDICTS)])
    session = session_of(judge)
    with bound_judge_session(session):
        ask_negation(judge)
    foreign = session_of(other)
    foreign.records.extend(session.records)

    # The other ledger never booked that call: its row list cannot name the entry.
    with pytest.raises(JudgeReceiptError, match="row"):
        other.finish(foreign)


def test_a_ledger_row_without_a_receipt_entry_is_refused_at_finish(project_tmp: Path) -> None:
    # A-F6, the other direction: the ledger counted the call, so the receipt must name it.
    rig = rig_for(project_tmp)
    judge, _ = judge_for(rig, [response(VERDICTS)])
    session = session_of(judge)
    with bound_judge_session(session):
        ask_negation(judge)
        ask_audit(judge)
    assert len(rig.rows()) == 2 and len(session.records) == 2
    session.records.pop()

    with pytest.raises(JudgeReceiptError, match="no judge call entry"):
        judge.finish(session)


def test_a_session_that_booked_nothing_finishes_with_an_empty_receipt(project_tmp: Path) -> None:
    rig = rig_for(project_tmp)
    judge, _ = judge_for(rig, [response(VERDICTS)])
    session = session_of(judge)

    assert judge.finish(session).calls == ()
    assert rig.rows() == []


@pytest.mark.parametrize(("role_cap", "second_call_booked"), [(1, False), (2, True), (None, True)])
def test_the_profile_limit_reaches_the_ledger_as_the_stage_role_cap(
    project_tmp: Path, role_cap: int | None, second_call_booked: bool
) -> None:
    # A-F5: judge_max_calls_per_job is the ledger's role cap of this stage for the job.
    rig = rig_for(project_tmp)
    judge, _ = judge_for(rig, [response(VERDICTS)], role_cap=role_cap)
    session = session_of(judge)
    with bound_judge_session(session):
        ask_negation(judge)
        if second_call_booked:
            ask_audit(judge)
        else:
            with pytest.raises(GeminiJudgeRefusedError):
                ask_audit(judge)
    assert len(rig.rows()) == (2 if second_call_booked else 1)
    assert len(judge.finish(session).calls) == len(rig.rows())


# C18: a surrogate, a depth bomb and a non-object are rejected replies, never a crash or a pass.
HOSTILE_REPLIES = {
    "depth_bomb": "[" * 5000 + "]" * 5000,
    "object_depth_bomb": '{"a":' * 3000 + "1" + "}" * 3000,
    "non_object": "7",
    "empty": "",
    "bom_prefixed": "\ufeff" + VERDICTS,
    "trailing_garbage": VERDICTS + " x",
}


def test_a_lone_surrogate_reply_is_kept_with_its_digest_and_never_crashes(
    project_tmp: Path,
) -> None:
    # The adapter only reads a JSON object; the strict parser downstream owns the verdict text.
    rig = rig_for(project_tmp)
    reply_text = '{"verdicts": [{"note": "\\ud800"}]}'
    judge, _ = judge_for(rig, [response(reply_text)])
    session = session_of(judge)
    with bound_judge_session(session):
        reply = ask_negation(judge)
    assert reply.content == reply_text
    (record,) = session.records
    assert record.outcome in {"answered", "rejected"} and len(rig.rows()) == 1
    assert len(judge.finish(session).calls) == 1


@pytest.mark.parametrize("name", sorted(HOSTILE_REPLIES))
def test_a_hostile_reply_is_a_rejected_or_failed_call_that_still_names_its_row(
    project_tmp: Path, name: str
) -> None:
    rig = rig_for(project_tmp)
    judge, _ = judge_for(rig, [response(HOSTILE_REPLIES[name])])
    session = session_of(judge)
    with bound_judge_session(session), pytest.raises(NegationJudgeError):
        ask_negation(judge)
    (record,) = session.records
    assert record.outcome in {"rejected", "failed"}
    assert len(rig.rows()) == 1
    # The receipt still verifies against the ledger: nothing vanished and nothing was attested.
    receipt = judge.finish(session)
    assert receipt.answered(KIND_NEGATION) == 0


def test_every_call_books_its_own_stage_never_another(project_tmp: Path) -> None:
    rig = rig_for(project_tmp)
    judge, _ = judge_for(rig, [response(VERDICTS)])
    session = session_of(judge)
    with bound_judge_session(session):
        ask_negation(judge)
        ask_audit(judge)
    assert {stage for _, _, stage in rig.rows()} == {GEMINI_REFERENCE_JUDGE_STAGE}
    assert len(rig.rows()) == 2


def test_the_generate_mode_is_refused_at_construction(project_tmp: Path) -> None:
    # A-F3: the planning judges run only in an edit job; the unused generate mode is not
    # silently accepted (no generation judge exists, generation retrieval freezes local bundles).
    rig = rig_for(project_tmp)
    with pytest.raises(ValueError, match="mode"):
        judge_for(rig, [response(VERDICTS)], mode="generate")
    assert rig.rows() == []


def test_a_job_registered_for_the_other_mode_is_not_admitted(project_tmp: Path) -> None:
    rig = rig_for(project_tmp)
    judge, clients = judge_for(rig, [response(VERDICTS)], mode="edit")
    session = session_of(judge, digest_index=1)  # registered for generate only
    with bound_judge_session(session), pytest.raises(NegationJudgeError) as caught:
        ask_negation(judge)
    assert caught.value.code == "judge_job_not_admitted"
    assert rig.rows() == [] and clients == [] and session.records == []


def test_no_session_means_no_call(project_tmp: Path) -> None:
    rig = rig_for(project_tmp)
    judge, clients = judge_for(rig, [response(VERDICTS)])
    with pytest.raises(NegationJudgeError) as caught:
        ask_negation(judge)
    assert caught.value.code == "judge_session_missing"
    with pytest.raises(GeminiJudgeRefusedError):
        ask_audit(judge)
    assert rig.rows() == [] and clients == []


def test_a_session_of_another_judge_identity_is_not_used(project_tmp: Path) -> None:
    rig = rig_for(project_tmp)
    judge, clients = judge_for(rig, [response(VERDICTS)])
    session = session_of(judge)
    session.identity = type(session.identity)("gemini", "gemini_live", "x")
    with bound_judge_session(session), pytest.raises(NegationJudgeError) as caught:
        ask_negation(judge)
    assert caught.value.code == "judge_session_missing" and clients == []


@pytest.mark.parametrize("flag", [False, None, 1, "true"])
def test_cloud_not_allowed_makes_no_call_and_no_row(project_tmp: Path, flag: object) -> None:
    rig = rig_for(project_tmp)
    judge, clients = judge_for(rig, [response(VERDICTS)])
    session = session_of(judge)
    session.allow_cloud = flag
    with bound_judge_session(session):
        with pytest.raises(NegationJudgeError) as caught:
            ask_negation(judge)
        with pytest.raises(GeminiJudgeRefusedError):
            ask_audit(judge)
    assert caught.value.code == "judge_cloud_not_allowed"
    assert rig.rows() == [] and clients == [] and session.records == []


def test_a_judge_inside_a_running_loop_is_refused_before_any_call(project_tmp: Path) -> None:
    rig = rig_for(project_tmp)
    judge, clients = judge_for(rig, [response(VERDICTS)])
    session = session_of(judge)

    async def inside() -> str:
        with bound_judge_session(session):
            try:
                ask_negation(judge)
            except NegationJudgeError as error:
                return error.code
        return "answered"

    assert asyncio.run(inside()) == "judge_in_event_loop"
    assert rig.rows() == [] and clients == []


def test_an_unverified_model_keeps_the_reply_but_supports_no_verdict(project_tmp: Path) -> None:
    rig = rig_for(project_tmp)
    judge, _ = judge_for(rig, [response(VERDICTS, model_version="some-other-model")])
    session = session_of(judge)
    with bound_judge_session(session):
        with pytest.raises(NegationJudgeError) as caught:
            ask_negation(judge)
        with pytest.raises(JudgeReplyError) as audit_caught:
            ask_audit(judge)

    assert caught.value.code == "model_mismatch" and len(caught.value.replies) == 1
    assert audit_caught.value.code == "model_mismatch" and len(audit_caught.value.replies) == 1
    assert [(item.outcome, item.identity_verified) for item in session.records] == [
        ("rejected", False),
        ("rejected", False),
    ]
    assert judge.finish(session).answered(KIND_AUDIT) == 0


def test_a_reply_that_is_not_a_json_object_is_a_rejected_call_with_its_text(
    project_tmp: Path,
) -> None:
    rig = rig_for(project_tmp)
    judge, _ = judge_for(rig, [response("[1, 2]")])
    session = session_of(judge)
    with bound_judge_session(session), pytest.raises(JudgeReplyError) as caught:
        ask_audit(judge)
    (kept,) = caught.value.replies
    assert kept.content == "[1, 2]"
    assert kept.sha256 == hashlib.sha256(b"[1, 2]").hexdigest()
    (record,) = session.records
    assert record.outcome == "rejected" and record.response_sha256 == kept.sha256


def test_a_provider_failure_is_a_failed_entry_that_still_names_its_row(project_tmp: Path) -> None:
    rig = rig_for(project_tmp)
    judge, _ = judge_for(rig, [RuntimeError("boom")])
    session = session_of(judge)
    with bound_judge_session(session), pytest.raises(NegationJudgeError) as caught:
        ask_negation(judge)
    assert caught.value.code == "judge_provider_failure" and caught.value.replies == ()
    (record,) = session.records
    assert (record.outcome, record.response_sha256, record.answering_model_id) == (
        "failed",
        None,
        None,
    )
    assert len(rig.rows()) == 1
    assert len(judge.finish(session).calls) == 1


def test_a_budget_refusal_leaves_no_row_and_no_receipt_entry(project_tmp: Path) -> None:
    rig = rig_for(project_tmp, stage_limit=1)
    judge, clients = judge_for(rig, [response(VERDICTS)])
    session = session_of(judge)
    with bound_judge_session(session):
        ask_negation(judge)
        with pytest.raises(NegationJudgeError) as caught:
            ask_negation(judge)
    assert caught.value.code == "judge_budget_refused"
    # The provider builds its client before reserving (by design), so count what was SENT.
    sent = [call for client in clients for call in client.models.calls]
    assert len(rig.rows()) == 1 and len(sent) == 1 and len(session.records) == 1


def test_error_text_never_carries_prompt_keyword_or_key(project_tmp: Path) -> None:
    rig = rig_for(project_tmp)
    judge, _ = judge_for(rig, [RuntimeError(f"secret {DUMMY_KEY} red hat")])
    session = session_of(judge)
    with bound_judge_session(session), pytest.raises(NegationJudgeError) as caught:
        judge.negation_judge()(
            system_text="system",
            user_text="a red hat on the table",
            owner_run_id="owner",
            response_schema=SCHEMA,
            timeout_seconds=20.0,
        )
    rendered = repr(caught.value) + str(caught.value) + repr(session.records)
    assert DUMMY_KEY not in rendered and "red hat" not in rendered


def test_a_non_positive_timeout_is_refused_without_a_call(project_tmp: Path) -> None:
    rig = rig_for(project_tmp)
    judge, clients = judge_for(rig, [response(VERDICTS)])
    session = session_of(judge)
    with bound_judge_session(session), pytest.raises(NegationJudgeError):
        judge.negation_judge()(
            system_text="s",
            user_text="u",
            owner_run_id="owner",
            response_schema=SCHEMA,
            timeout_seconds=0.0,
        )
    assert clients == [] and rig.rows() == []


def test_concurrent_requests_keep_their_calls_in_their_own_sessions(project_tmp: Path) -> None:
    import threading

    rig = rig_for(project_tmp)
    judge, _ = judge_for(rig, [response(VERDICTS)])
    first, second = session_of(judge), session_of(judge)
    second.request_id = "req-judge-other"

    def run(session: Any) -> None:
        with bound_judge_session(session):
            ask_negation(judge)

    threads = [threading.Thread(target=run, args=(item,)) for item in (first, second)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert len(first.records) == 1 and len(second.records) == 1
    assert first.records[0].call_id_sha256 != second.records[0].call_id_sha256


def test_a_guarded_reference_reaches_the_provider_only_through_the_release_gate(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import image_correction.reference_judge_providers as module
    from tests.unit.test_vlm_image_transfer_fidelity import guarded_attachment

    rig = rig_for(project_tmp)
    judge, clients = judge_for(rig, [response(VERDICTS)])
    session = session_of(judge)
    guarded, descriptor = guarded_attachment()
    seen: list[Any] = []
    released = png(256, 256)

    def gate(plan: Any, invoke: Any) -> Any:
        # Labelled double of the gate: the plan must hold the plain source as bytes and the guarded
        # reference only as an opaque wire value; the gate resolves it for the transport.
        seen.append(plan)
        return invoke(
            tuple(released if isinstance(item, ReferenceWireValue) else item for item in plan)
        )

    monkeypatch.setattr(module, "release_to_transport", gate)
    with bound_judge_session(session):
        ask_audit(judge, (reference_image(), guarded))

    (plan,) = seen
    assert isinstance(plan[0], bytes) and isinstance(plan[1], ReferenceWireValue)
    assert descriptor.sha256 not in repr(plan[1])
    assert len(clients) == 1 and len(session.records) == 1


def test_a_revoked_reference_authority_propagates_and_makes_no_call(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import image_correction.reference_judge_providers as module
    from image_correction.correction_jobs import AutoReferenceRevokedError

    rig = rig_for(project_tmp)
    judge, clients = judge_for(rig, [response(VERDICTS)])
    session = session_of(judge)

    def gate(plan: Any, invoke: Any) -> Any:
        raise AutoReferenceRevokedError("revoked")

    monkeypatch.setattr(module, "release_to_transport", gate)
    with bound_judge_session(session), pytest.raises(AutoReferenceRevokedError):
        ask_audit(judge)
    assert clients == [] and rig.rows() == [] and session.records == []


def test_the_mode_and_stage_of_the_constructor_are_checked(project_tmp: Path) -> None:
    rig = rig_for(project_tmp)
    judge, _ = judge_for(rig, [response(VERDICTS)])
    with pytest.raises(ValueError):
        GeminiReferenceJudge(judge._provider, mode="review", role_cap=None)
    with pytest.raises(ValueError):
        GeminiReferenceJudge(object(), mode="edit", role_cap=None)  # type: ignore[arg-type]
