"""T-LANG-MODEL-FIRST part 6 step 4: a failed call keeps its exception class and HTTP status.

Run 2 recorded ``dev-vi-en-01`` as ``provider_failure`` in 0.007 s with no way to say why. The
ledger holds one ``succeeded`` row for that unit's call id, reserved before the record was
written, and a second reservation of an existing call id is refused without a request
(``ClaudeLedgerError``, mapped to ``provider_failure``). That fast path is reproduced below with a
labelled double; it is a candidate cause that the diagnostic now lets a record confirm or refute,
not a proven one. The detail is a class name and a status code: never a message, body or URL.
"""

from __future__ import annotations

import re
from pathlib import Path

import anthropic
import httpx2
import pytest
from hypothesis import given
from hypothesis import strategies as st
from pydantic import ValidationError

from image_correction.claude_call_ledger import read_ledger_call_ids
from image_correction.claude_requirement_provider import (
    ClaudeRequirementPlannerProvider,
    planner_call_id_prefix,
)
from image_correction.requirement_ledger import (
    PROVIDER_FAILURE_DETAIL_PATTERN,
    PlannerAttemptEvidence,
    PlannerAttemptKind,
    PlannerAttemptOutcome,
)
from image_correction.requirement_planner import PlannerProviderError, provider_failure_detail
from tests.unit.claude_fixtures import DUMMY_KEY, FakeClient, client, message, request
from tests.unit.claude_fixtures import settings as claude_settings
from tests.unit.test_claude_roles import service
from tests.unit.test_requirement_planner import invocation, valid_payload

URL = "https://example.invalid/v1/messages?key=secret-query"


def _status_error(status: int) -> anthropic.APIStatusError:
    response = httpx2.Response(status, request=httpx2.Request("POST", URL))
    return anthropic.APIStatusError(
        DUMMY_KEY, response=response, body={"error": {"message": DUMMY_KEY}}
    )


@pytest.mark.asyncio
@pytest.mark.parametrize("status", [400, 401, 403, 404, 413, 429, 500, 503, 504, 529])
async def test_an_http_status_error_records_its_class_and_status_only(
    tmp_path: Path, status: int
) -> None:
    transport, _ledger, _ = client(tmp_path, fake=FakeClient(error=_status_error(status)))
    with pytest.raises(PlannerProviderError) as raised:
        await transport.complete(request(), dict)
    assert raised.value.provider_detail == f"APIStatusError:{status}"
    for text in (raised.value.provider_detail, str(raised.value), repr(raised.value)):
        for private in (DUMMY_KEY, "example.invalid", "secret-query"):
            assert private not in text


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("error", "detail"),
    [
        (TimeoutError(), "TimeoutError"),
        (
            anthropic.APITimeoutError(request=httpx2.Request("POST", URL)),
            "APITimeoutError",
        ),
        (
            anthropic.APIConnectionError(request=httpx2.Request("POST", URL)),
            "APIConnectionError",
        ),
        (RuntimeError(DUMMY_KEY), "RuntimeError"),
    ],
)
async def test_a_transport_failure_records_its_class(
    tmp_path: Path, error: Exception, detail: str
) -> None:
    transport, _ledger, _ = client(tmp_path, fake=FakeClient(error=error))
    with pytest.raises(PlannerProviderError) as raised:
        await transport.complete(request(), dict)
    assert raised.value.provider_detail == detail
    assert DUMMY_KEY not in repr(raised.value.provider_detail)


@pytest.mark.asyncio
async def test_a_second_plan_of_the_same_request_fails_fast_and_says_why(tmp_path: Path) -> None:
    """The fast path of ``dev-vi-en-01``: the ledger refuses a call id it already holds."""

    fake = FakeClient(message(valid_payload()))
    transport, ledger, _ = client(tmp_path, fake=fake)
    provider = ClaudeRequirementPlannerProvider(transport)
    first = await service(provider).plan(invocation(allow_cloud=True))
    assert first.ledger.planner_attempts[0].outcome is PlannerAttemptOutcome.SUCCEEDED
    assert first.ledger.planner_attempts[0].provider_failure_detail is None
    second = await service(provider).plan(invocation(allow_cloud=True))
    (attempt,) = second.ledger.planner_attempts
    # No request was sent: one reservation, one call, a refusal named by its class.
    assert len(fake.calls) == 1 and ledger.counts()["successful"] == 1
    assert attempt.attempt is PlannerAttemptKind.NORMAL
    assert attempt.outcome is PlannerAttemptOutcome.PROVIDER_FAILURE
    assert attempt.provider_failure_detail == "ClaudeLedgerError"
    assert attempt.model_dump(mode="json")["provider_failure_detail"] == "ClaudeLedgerError"


@pytest.mark.asyncio
async def test_the_ledger_call_ids_are_the_ones_a_resume_looks_for(tmp_path: Path) -> None:
    fake = FakeClient(message(valid_payload()))
    transport, ledger, _ = client(tmp_path, fake=fake)
    one = invocation(allow_cloud=True)
    await service(ClaudeRequirementPlannerProvider(transport)).plan(one)
    held = read_ledger_call_ids(ledger._path, claude_settings().ledger)
    assert held == {f"{planner_call_id_prefix(one.request_id)}normal"}
    absent = tmp_path / "absent.sqlite3"
    assert read_ledger_call_ids(absent, claude_settings().ledger) == frozenset()
    assert not absent.exists()  # a read never creates a ledger


@pytest.mark.asyncio
async def test_an_http_error_reaches_the_attempt_record(tmp_path: Path) -> None:
    transport, _ledger, _ = client(tmp_path, fake=FakeClient(error=_status_error(529)))
    result = await service(ClaudeRequirementPlannerProvider(transport)).plan(
        invocation(allow_cloud=True)
    )
    (attempt,) = result.ledger.planner_attempts
    assert attempt.outcome is PlannerAttemptOutcome.PROVIDER_FAILURE
    assert attempt.provider_failure_detail == "APIStatusError:529"


def test_the_detail_is_omitted_while_absent_so_stored_attempts_keep_their_bytes() -> None:
    base = {
        "provider_id": "claude",
        "model_id": "claude-haiku-5-5",
        "attempt": "normal",
        "outcome": "provider_failure",
    }
    assert "provider_failure_detail" not in PlannerAttemptEvidence(**base).model_dump(mode="json")
    set_ = PlannerAttemptEvidence(**base, provider_failure_detail="APIStatusError:529")
    assert set_.model_dump(mode="json")["provider_failure_detail"] == "APIStatusError:529"


@pytest.mark.parametrize(
    "bad", ["", "a b", "x:99", "x:600", "x:", "1x", "x" * 49, "x\n", "has/slash", "x:5xx"]
)
def test_the_detail_grammar_refuses_anything_but_a_class_and_a_status(bad: str) -> None:
    with pytest.raises(ValidationError):
        PlannerAttemptEvidence(
            provider_id="claude",
            model_id="claude-haiku-5-5",
            attempt="normal",
            outcome="provider_failure",
            provider_failure_detail=bad,
        )


def test_a_parsed_attempt_cannot_carry_a_failure_detail() -> None:
    with pytest.raises(ValidationError, match="failed attempt"):
        PlannerAttemptEvidence(
            provider_id="claude",
            model_id="claude-haiku-5-5",
            attempt="normal",
            outcome="domain_failure",
            no_detail_reason="identity_mismatch",
            provider_failure_detail="Exception",
        )


class _NamedError(Exception):
    status_code: object = None


@given(
    name=st.text(max_size=80).filter(lambda value: "\x00" not in value),
    status=st.one_of(st.none(), st.integers(-10, 1000), st.text(max_size=5), st.booleans()),
)
def test_whatever_the_error_is_the_detail_fits_the_grammar(name: str, status: object) -> None:
    error = type(name or "x", (_NamedError,), {"status_code": status})("message text")
    detail = provider_failure_detail(error)
    assert re.fullmatch(PROVIDER_FAILURE_DETAIL_PATTERN, detail), detail
    assert "message text" not in detail
