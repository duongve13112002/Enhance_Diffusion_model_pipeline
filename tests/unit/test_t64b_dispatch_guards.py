"""Spend and acceptance regressions with the real edit judge and ledgers."""

from __future__ import annotations

import hashlib
import json
import sqlite3
import time
from collections.abc import Callable
from contextlib import closing
from pathlib import Path
from typing import Any

import pytest

from image_correction import claude_client
from image_correction.auto_reference_artifacts import (
    StoredReply,
    StoredReplyError,
    judge_reply_binding,
    store_replies,
    verify_stored_judge_replies,
)
from image_correction.auto_reference_audit import _AUDIT_SYSTEM, _judgement_request
from image_correction.auto_reference_judge_receipt import KIND_AUDIT
from image_correction.auto_reference_negation_judge import _SYSTEM, response_schema
from image_correction.claude_call_ledger import ClaudeCallLedger
from image_correction.config import ResolvedRuntimeSettings
from image_correction.generation_concept_selection import ConceptSelectionStage
from image_correction.openai_vlm_ledger import OpenAILedger
from image_correction.openai_vlm_settings import registered_stage
from image_correction.reference_judge_providers import (
    CloudReferenceJudge,
    GeminiJudgeRefusedError,
    JudgeSession,
    bound_judge_session,
    hosted_reference_judge_from_settings,
)
from image_correction.route_a_provider import route_a_provider_from_registry
from tests.support.network_guard import no_network  # noqa: F401
from tests.unit import claude_fixtures
from tests.unit.route_a_doubles import PoolDouble, concept, keyword
from tests.unit.test_correction_jobs import create_job, store
from tests.unit.test_openai_vlm import mock_sdk
from tests.unit.test_t64b_edit_planning import (
    AUDITED,
    EDIT,
    JOB,
    JUDGE,
    ORIGINAL,
    PROMPT,
    configure,
    deploy,
    image,
    transport,
)

pytestmark = pytest.mark.usefixtures("no_network")


def audit(
    tmp_path: Path,
    provider: str,
    *,
    cap: int = 2,
    description: str = "Blue lantern",
    cancelled: Callable[[], bool] | None = None,
    grant: str = ORIGINAL,
    additional_group: bool = False,
) -> tuple[CloudReferenceJudge, JudgeSession, Callable[[], tuple[str, str]]]:
    pictures = (image("SOURCE", "red"), image("REFERENCE k1", "blue"))
    raw = configure(provider, JUDGE, cap=4)
    raw["correction"]["references"]["judge_max_calls_per_job"] = cap
    granted = pictures
    if additional_group:
        pictures = (pictures[0], image("REFERENCE k1", "green"))
        granted = (*granted, *pictures)
    profile = deploy(tmp_path, provider, JUDGE, raw, granted, grant_digest=grant)
    judge = hosted_reference_judge_from_settings(profile)
    session = judge.new_session(
        request_id=JOB,
        ledger_sha256="a" * 64,
        original_prompt_sha256=ORIGINAL,
        allow_cloud=True,
        source_sha256=pictures[0].sha256,
        deadline=time.monotonic() + 30,
        cancelled=cancelled,
    )
    text, schema = _judgement_request(
        KIND_AUDIT,
        "SOURCE",
        [("k1", description, ())],
        ("matches", "mismatch", "absent"),
    )
    call = judge.audit_judge()

    def ask() -> tuple[str, str]:
        with bound_judge_session(session):
            return call(
                system_text=_AUDIT_SYSTEM,
                user_text=text,
                images=pictures,
                owner_run_id=f"{JOB}.auto-reference-audit",
                response_schema=schema,
            )

    return judge, session, ask


@pytest.mark.parametrize("provider", ["openai", "claude"])
@pytest.mark.parametrize("cap", [2, 3])
def test_judge_call_cap_override_changes_dispatch(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, provider: str, cap: int
) -> None:
    calls, _ = transport(monkeypatch, provider, *([AUDITED] * cap))
    judge, session, ask = audit(tmp_path, provider, cap=cap)
    for _ in range(cap):
        content, digest = ask()
        assert hashlib.sha256(content.encode()).hexdigest() == digest
    with pytest.raises(GeminiJudgeRefusedError):
        ask()
    assert len(calls) == len(judge.finish(session).calls) == cap


def test_openai_dispatch_uses_the_reviewed_picture_group(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    calls, _ = transport(monkeypatch, "openai", AUDITED)
    judge, session, ask = audit(tmp_path, "openai", additional_group=True)
    ask()
    assert len(calls) == len(judge.finish(session).calls) == 1


@pytest.mark.parametrize("provider", ["openai", "claude"])
@pytest.mark.parametrize(
    "case", ["size", "grant", "pre-mark", "post-mark", "post-reply", "post-provider"]
)
def test_judge_refusals_preserve_spend_and_verdict_boundaries(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, provider: str, case: str
) -> None:
    expired = False
    calls, reads = transport(monkeypatch, provider, AUDITED)
    judge, session, ask = audit(
        tmp_path,
        provider,
        description="x" * 700_000 if case == "size" else "Blue lantern",
        cancelled=lambda: expired,
        grant="b" * 64 if case == "grant" else ORIGINAL,
    )
    if case in {"pre-mark", "post-mark", "post-reply"}:
        ledger_type = OpenAILedger if provider == "openai" else ClaudeCallLedger
        hook = "settle" if case == "post-reply" else "dispatch"
        original = getattr(ledger_type, hook)

        def cross_deadline(*args: Any, **kwargs: Any) -> Any:
            nonlocal expired
            if case == "pre-mark":
                session.deadline = time.monotonic() - 1
            result = original(*args, **kwargs)
            expired = True
            return result

        monkeypatch.setattr(ledger_type, hook, cross_deadline)
    if case == "post-provider":
        provider_type = type(judge._provider)
        complete = provider_type.complete

        async def cross_deadline_after_reply(*args: Any, **kwargs: Any) -> Any:
            reply = await complete(*args, **kwargs)
            session.deadline = time.monotonic() - 1
            return reply

        monkeypatch.setattr(provider_type, "complete", cross_deadline_after_reply)
    with pytest.raises(GeminiJudgeRefusedError):
        ask()
    expected = int(case in {"post-reply", "post-provider"})
    assert len(calls) == len(judge.finish(session).calls) == expected
    if case in {"size", "grant"}:
        assert not reads
    if expected:
        assert judge.finish(session).answered(KIND_AUDIT) == 0


@pytest.mark.parametrize("provider", ["openai", "claude"])
def test_judge_call_timeout_starts_after_ledger_handoff(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, provider: str
) -> None:
    reply = {
        "request_sha256": ORIGINAL,
        "verdicts": [{"keyword_id": "N1", "verdict": "affirmed", "reason": "Requested."}],
    }
    calls, _ = transport(monkeypatch, provider, reply)
    judge, session, _ = audit(tmp_path, provider)
    ledger_type = OpenAILedger if provider == "openai" else ClaudeCallLedger
    dispatch = ledger_type.dispatch

    def delay_dispatch(*args: Any, **kwargs: Any) -> Any:
        time.sleep(0.45)
        return dispatch(*args, **kwargs)

    monkeypatch.setattr(ledger_type, "dispatch", delay_dispatch)
    with bound_judge_session(session):
        result = judge.negation_judge()(
            system_text=_SYSTEM,
            user_text=json.dumps(
                {
                    "task": "correction_negation_judgement",
                    "request_text": PROMPT,
                    "request_sha256": ORIGINAL,
                    "requirements": [],
                    "keywords": [{"keyword_id": "N1"}],
                },
                separators=(",", ":"),
                sort_keys=True,
            ),
            owner_run_id=f"{JOB}.auto-reference-negation",
            response_schema=response_schema(["N1"], ORIGINAL),
            timeout_seconds=0.25,
        )
    assert len(calls) == 1 and json.loads(result.content) == reply


def window_debits(profile: ResolvedRuntimeSettings, provider: str, role: str) -> int:
    """The calls of ``role`` that the provider's window still counts for the job."""

    if provider == "openai":
        block = profile.settings.openai_vlm
        assert block is not None
        return OpenAILedger(
            profile.project_paths, block, stage=registered_stage(role, "edit")
        ).reservations(JOB)
    claude = profile.settings.claude
    assert claude is not None
    path = profile.project_paths.resolve(claude.ledger.path, approved_directories={"runs"})
    with closing(sqlite3.connect(path)) as connection:
        row = connection.execute(
            "SELECT COUNT(*) FROM claude_arm_calls c JOIN claude_call_reservations r "
            "ON r.call_id=c.call_id WHERE r.job_id=? AND r.role=? AND r.state!='cancelled'",
            (JOB, role),
        ).fetchone()
    return int(row[0])


@pytest.mark.asyncio
@pytest.mark.parametrize("provider", ["openai", "claude"])
@pytest.mark.parametrize("sent", [False, True], ids=["expired-after-debit", "no-response"])
async def test_an_edit_selector_debit_stays_only_when_the_call_may_have_been_sent(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, provider: str, sent: bool
) -> None:
    profile = deploy(tmp_path, provider, EDIT, configure(provider, EDIT))
    calls = silent_transport(monkeypatch, provider)
    expired = False
    committed: list[int] = []
    ledger_type = OpenAILedger if provider == "openai" else ClaudeCallLedger
    dispatch = ledger_type.dispatch

    def commit(*args: Any, **kwargs: Any) -> Any:
        nonlocal expired
        result = dispatch(*args, **kwargs)
        committed.append(1)
        expired = not sent
        return result

    monkeypatch.setattr(ledger_type, "dispatch", commit)
    selection = profile.settings.correction.references.catalogue.selection
    stage = ConceptSelectionStage(
        settings=selection,
        pool_client=PoolDouble(default=[concept(1), concept(2)]),
        provider=route_a_provider_from_registry(profile, selection, edit_catalogue=True),
        edit_catalogue=True,
    )
    result = await stage.select(
        job_id=JOB,
        allow_cloud=True,
        original_prompt_sha256=ORIGINAL,
        keywords=(keyword(1),),
        record=stage.new_record(),
        deadline_monotonic=time.monotonic() + 30,
        cancelled=lambda: expired,
    )
    assert not result.picks and committed == [1]
    assert len(calls) == window_debits(profile, provider, EDIT) == int(sent)


@pytest.mark.parametrize("provider", ["openai", "claude"])
def test_a_reference_judge_call_without_a_response_stays_charged(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, provider: str
) -> None:
    calls = silent_transport(monkeypatch, provider)
    judge, session, ask = audit(tmp_path, provider)
    with pytest.raises(GeminiJudgeRefusedError):
        ask()
    assert len(calls) == len(judge.finish(session).calls) == 1


def silent_transport(monkeypatch: pytest.MonkeyPatch, provider: str) -> list[dict[str, Any]]:
    """An SDK double that takes the request and never answers it."""

    transport(monkeypatch, provider)
    lost = TimeoutError("offline SDK double received the request without a response")
    if provider == "openai":
        return mock_sdk(monkeypatch, [lost])
    fake = claude_fixtures.FakeClient()

    async def create(**kwargs: Any) -> Any:
        fake.calls.append(kwargs)
        raise lost

    monkeypatch.setattr(fake, "create", create)
    monkeypatch.setattr(claude_client, "official_claude_client", claude_fixtures.FakeFactory(fake))
    return fake.calls


def test_a_stored_reply_cannot_attest_for_a_renamed_request(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    transport(monkeypatch, "openai", AUDITED)
    judge, session, ask = audit(project_tmp, "openai")
    text, digest = ask()
    receipt = judge.finish(session)
    job_store = store(project_tmp)
    create_job(job_store, JOB)
    binding = judge_reply_binding(receipt)
    store_replies(job_store, JOB, [StoredReply(KIND_AUDIT, digest, text, receipt_sha256=binding)])
    verify_stored_judge_replies(job_store, JOB, receipt)
    call = receipt.calls[0]
    changed = (
        None,
        receipt.model_copy(update={"calls": ()}),
        receipt.model_copy(update={"original_prompt_sha256": "1" * 64}),
        receipt.model_copy(update={"calls": (call.model_copy(update={"wire_sha256": "1" * 64}),)}),
        receipt.model_copy(
            update={"calls": (call.model_copy(update={"media": tuple(reversed(call.media))}),)}
        ),
    )
    for forged in changed:
        with pytest.raises(StoredReplyError, match="different request"):
            verify_stored_judge_replies(job_store, JOB, forged)
