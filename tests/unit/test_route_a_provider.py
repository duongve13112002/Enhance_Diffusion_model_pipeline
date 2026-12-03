"""Decision 450: route A is provider-neutral (the Claude arm and a configured VLM role).

CPU only. The stage under test is the real ``ConceptSelectionStage`` with the real prompt, strict
parser, ``missing_context`` handling and ``reply_failure`` capture; only the provider differs. The
Claude provider runs over the labelled ``ScriptedClaude`` double and the real ledger; the
``local`` provider runs over a labelled ``VlmClientDouble`` that stands in for the leased
``AsyncQwenClient`` (it returns real ``OwnedRawResponse`` values or raises the client's real
``QwenClientError``). Nothing here is live evidence of what a model does.

Invariants under test:

* the same reply text gives the same outcome, pick and ``reply_failure`` code on both providers;
* a local record names its VLM role and no arm, never claims Qwen 2B evidence, and a Claude record
  keeps run 439's keys;
* every ``QwenClientError`` code that carries a reply keeps its closed ``reply_failure`` code and
  text; one that carries none is a ``provider_error`` / ``provider_timeout`` with no reply code;
* a reply that holds a credential shape is never stored;
* a job never exceeds the profile's per-job cap, and concurrent jobs never share a client.
"""

from __future__ import annotations

import asyncio
import json
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st
from pydantic import ValidationError

from image_correction.claude_capabilities import ClaudeSetupError
from image_correction.concept_selection_schema import (
    EVIDENCE_CLASS_LOCAL,
    PROVIDER_ERROR,
    PROVIDER_LOCAL,
    PROVIDER_TIMEOUT,
    REPLY_INVALID,
    ROUTE_LOCAL,
    ConceptSelectionRecord,
    parse_record,
)
from image_correction.generation_concept_selection import (
    MODEL_UNVERIFIED,
    PICKED,
    PICKED_NONE,
    SETUP_REFUSED,
    ConceptSelectionStage,
)
from image_correction.qwen_client import OwnedRawResponse, QwenClientError
from image_correction.route_a_provider import (
    VLM_ROLE_CALL_PREFIX,
    SelectionRequest,
    SelectionSetupError,
    VlmRoleSelectionProvider,
)
from image_correction.route_a_reply_capture import ReplyCapture
from tests.support.network_guard import no_network  # noqa: F401
from tests.unit.claude_fixtures import message
from tests.unit.route_a_doubles import (
    PoolDouble,
    concept,
    selection_settings,
    stage_for,
)
from tests.unit.test_generation_concept_selection import JOB, run

pytestmark = pytest.mark.usefixtures("no_network")

LOCAL_MODEL = "qwen35-2b"
POOL = [concept(1), concept(2)]


def good(*same_ids: str) -> str:
    wires = ("C1", "C2")
    return json.dumps(
        {
            "reading": "The query names the concept.",
            "relations": {w: "same" if w in same_ids else "unrelated" for w in wires},
        }
    )


def owned(text: str, *, identity: str | None = LOCAL_MODEL) -> OwnedRawResponse:
    return OwnedRawResponse(
        owner_run_id="owner",
        stage="planner",
        content=text,
        sha256="0" * 64,
        utf8_bytes=len(text.encode("utf-8")),
        response_id=None,
        model=LOCAL_MODEL,
        finish_reason="stop",
        model_identity=identity,
    )


class VlmClientDouble:
    """The leased ``AsyncQwenClient``: scripted replies (the last repeats) or raised errors."""

    def __init__(self, *steps: Any) -> None:
        self.steps = list(steps)
        self.calls: list[dict[str, Any]] = []
        self.delay = 0.0

    async def request_inline_completion(self, **kwargs: Any) -> OwnedRawResponse:
        self.calls.append(kwargs)
        if self.delay:
            await asyncio.sleep(self.delay)
        step = self.steps.pop(0) if len(self.steps) > 1 else self.steps[0]
        if isinstance(step, BaseException):
            raise step
        return step  # type: ignore[no-any-return]


class Lease:
    """The managed pool's ``lease`` shape: ``(shutdown_deadline, work_deadline)`` -> a client."""

    def __init__(self, *clients: VlmClientDouble, fail: bool = False) -> None:
        self.clients = list(clients)
        self.fail = fail
        self.entered: list[tuple[float, float]] = []
        self.left = 0

    @asynccontextmanager
    async def __call__(self, shutdown: float, work: float) -> AsyncIterator[VlmClientDouble]:
        if self.fail:
            raise RuntimeError("no server")
        self.entered.append((shutdown, work))
        client = self.clients.pop(0) if len(self.clients) > 1 else self.clients[0]
        try:
            yield client
        finally:
            self.left += 1


def local_settings(**updates: Any) -> Any:
    return selection_settings(
        **{
            "label": EVIDENCE_CLASS_LOCAL,
            "provider_id": PROVIDER_LOCAL,
            "model_id": LOCAL_MODEL,
            "arm_role": None,
            "window_key": None,
            "vlm_stage": "planner",
            **updates,
        }
    )


def local_stage(
    lease: Lease, *, pool: PoolDouble | None = None, **updates: Any
) -> tuple[ConceptSelectionStage, VlmRoleSelectionProvider]:
    provider = VlmRoleSelectionProvider(
        model_id=LOCAL_MODEL,
        vlm_stage="planner",
        client_context=lease,
        cleanup_timeout_seconds=5.0,
    )
    stage = ConceptSelectionStage(
        settings=local_settings(**updates),
        provider=provider,
        pool_client=(pool or PoolDouble(default=POOL)),  # type: ignore[arg-type]
    )
    return stage, provider


# A local pick, its record and the request it sends.


@pytest.mark.asyncio
async def test_a_local_pick_is_recorded_as_a_vlm_role_record_without_an_arm() -> None:
    client = VlmClientDouble(owned(good("C2")))
    stage, _ = local_stage(Lease(client))

    selection, record = await run(stage)

    pick = selection.picks["R1"]
    assert pick.concept_id == "concept-2" and pick.keyword_id == "k1"
    document = record.as_record()
    assert document["evidence_class"] == EVIDENCE_CLASS_LOCAL
    assert (document["route"], document["qwen_2b_evidence"]) == (ROUTE_LOCAL, False)
    assert (document["provider_id"], document["model_id"]) == (PROVIDER_LOCAL, LOCAL_MODEL)
    assert document["vlm_stage"] == "planner"
    assert (document["arm_id"], document["window_decision"], document["arm_role"]) == (
        None,
        None,
        None,
    )
    # The in-process tally stands in for the ledger count of the metered arm.
    assert (document["calls_dispatched"], document["calls_ok"], document["ledger_calls"]) == (
        1,
        1,
        1,
    )
    assert document["keywords"][0]["outcome"] == PICKED
    assert isinstance(parse_record(document), ConceptSelectionRecord)


@pytest.mark.asyncio
async def test_the_local_request_is_text_only_on_the_configured_role_with_the_schema(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # The CI clock value can round 60 s upward when represented as an absolute deadline.
    monkeypatch.setattr(asyncio.get_running_loop(), "time", lambda: 1999.9999999999998)
    client = VlmClientDouble(owned(good("C1")))
    lease = Lease(client)
    stage, _ = local_stage(lease)

    await run(stage)

    (call,) = client.calls
    assert call["images"] == () and call["stage"] == "planner"
    assert call["owner_run_id"].startswith(f"{VLM_ROLE_CALL_PREFIX}:")
    assert call["response_schema"]["type"] == "object"
    assert 0 < call["timeout_seconds"] <= 60.0
    # One lease per job's calls: opened before the first call, released after the last.
    assert len(lease.entered) == 1 and lease.left == 1


@pytest.mark.asyncio
async def test_the_local_request_respects_a_non_default_call_timeout(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(asyncio.get_running_loop(), "time", lambda: 1999.9999999999998)
    client = VlmClientDouble(owned(good("C1")))
    timeout = 79.0
    stage, _ = local_stage(Lease(client), call_timeout_seconds=timeout)

    await run(stage)

    (call,) = client.calls
    assert 0 < call["timeout_seconds"] <= timeout


@pytest.mark.asyncio
async def test_a_job_with_no_cloud_permission_and_no_manifest_entry_still_runs_locally() -> None:
    # A configured VLM role is the profile's own model: no cloud permission or window applies.
    client = VlmClientDouble(owned(good("C1")))
    stage, _ = local_stage(Lease(client))

    selection, _ = await run(stage, allow_cloud=False)

    assert "R1" in selection.picks and len(client.calls) == 1


@pytest.mark.asyncio
async def test_a_pool_that_gives_no_candidates_opens_no_session_and_makes_no_call() -> None:
    client = VlmClientDouble(owned(good("C1")))
    lease = Lease(client)
    stage, _ = local_stage(lease, pool=PoolDouble(default=[]))

    await run(stage)

    assert client.calls == [] and lease.entered == []


# The same replies give the same outcomes on both providers.

REPLIES = {
    "same-c2": good("C2"),
    "same-none": good(),
    "same-both": good("C1", "C2"),
    "not-json": "I think the answer is C2.",
    "json-list": "[1, 2]",
    "wrong-ids": json.dumps({"reading": "x", "relations": {"C1": "same", "C9": "unrelated"}}),
    "bad-relation": json.dumps({"reading": "x", "relations": {"C1": "equal", "C2": "unrelated"}}),
    "missing-reading": json.dumps({"relations": {"C1": "same", "C2": "unrelated"}}),
    "empty": "{}",
}


def _summary(document: dict[str, Any]) -> tuple[Any, ...]:
    row = document["keywords"][0]
    failure = row.get("reply_failure")
    return (
        row["outcome"],
        row["pick"],
        document["calls_ok"],
        None if failure is None else failure["code"],
    )


@pytest.mark.asyncio
@pytest.mark.parametrize("name", sorted(REPLIES))
async def test_the_same_reply_text_gives_the_same_outcome_on_both_providers(
    project_tmp: Path, name: str
) -> None:
    text = REPLIES[name]
    claude_stage, _, _, _ = stage_for(project_tmp, message(text), pool=PoolDouble(default=POOL))
    local, _ = local_stage(Lease(VlmClientDouble(owned(text))))

    _, claude_record = await run(claude_stage)
    _, local_record = await run(local)

    assert _summary(local_record.as_record()) == _summary(claude_record.as_record())


@pytest.mark.asyncio
async def test_a_reply_from_an_unverified_model_identity_picks_nothing_locally() -> None:
    stage, _ = local_stage(Lease(VlmClientDouble(owned(good("C1"), identity=None))))

    selection, record = await run(stage)

    assert selection.picks == {}
    assert record.as_record()["keywords"][0]["outcome"] == MODEL_UNVERIFIED


@pytest.mark.asyncio
async def test_a_none_pick_is_recorded_like_the_claude_one() -> None:
    stage, _ = local_stage(Lease(VlmClientDouble(owned(good()))))

    selection, record = await run(stage)

    assert selection.picks == {}
    assert record.as_record()["keywords"][0]["outcome"] == PICKED_NONE


# Failures: closed codes; the reply the endpoint did send is kept.


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("client_code", "reply_code"),
    [
        ("truncated_response", "truncated"),
        ("model_mismatch", "model_mismatch"),
        ("unsupported_finish_state", "stop_reason_unexpected"),
        ("invalid_completion", "content_blocks_invalid"),
        ("response_too_large", "reply_too_large"),
        ("runtime_response_mismatch", "reasoning_unexpected"),
        ("unexpected_reasoning_output", "reasoning_unexpected"),
    ],
)
async def test_a_client_error_that_carries_a_reply_keeps_its_closed_code_and_text(
    client_code: str, reply_code: str
) -> None:
    error = QwenClientError(
        client_code,
        "x",
        raw_responses=(owned('{"reading": "cut off'),),  # a partial reply
    )
    stage, _ = local_stage(Lease(VlmClientDouble(error)), reply_excerpt_bytes=256)

    selection, record = await run(stage)

    row = record.as_record()["keywords"][0]
    assert selection.picks == {} and row["outcome"] == REPLY_INVALID
    assert row["reply_failure"]["code"] == reply_code
    assert "cut off" in row["reply_failure"]["excerpt"]
    assert len(row["reply_sha256"]) == 64


@pytest.mark.asyncio
@pytest.mark.parametrize("client_code", ["connection_failed", "http_error", "something_new"])
async def test_a_client_error_without_a_reply_is_a_provider_error_with_no_reply_code(
    client_code: str,
) -> None:
    stage, _ = local_stage(Lease(VlmClientDouble(QwenClientError(client_code, "x"))))

    _, record = await run(stage)

    row = record.as_record()["keywords"][0]
    assert row["outcome"] == PROVIDER_ERROR
    assert row.get("reply_failure") is None


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "error", [QwenClientError("deadline_exceeded", "x"), TimeoutError()], ids=["client", "asyncio"]
)
async def test_a_local_deadline_is_a_provider_timeout(error: BaseException) -> None:
    stage, _ = local_stage(Lease(VlmClientDouble(error)))

    _, record = await run(stage)

    assert record.as_record()["keywords"][0]["outcome"] == PROVIDER_TIMEOUT


@pytest.mark.asyncio
async def test_a_reply_that_holds_a_credential_shape_is_never_stored() -> None:
    secret = "sk-ant-api03-" + "a1b2c3d4" * 4
    error = QwenClientError(
        "truncated_response", "x", raw_responses=(owned('{"reading": "' + secret),)
    )
    stage, _ = local_stage(Lease(VlmClientDouble(error)), reply_excerpt_bytes=512)

    _, record = await run(stage)

    text = json.dumps(record.as_record())
    assert secret not in text and "a1b2c3d4" not in text


@pytest.mark.asyncio
async def test_a_successful_reply_with_a_credential_shape_is_refused_without_text() -> None:
    secret = "sk-ant-api03-" + "a1b2c3d4" * 4
    bad = json.dumps({"reading": secret, "relations": {"C1": "same", "C2": "unrelated"}})
    stage, _ = local_stage(Lease(VlmClientDouble(owned(bad))), reply_excerpt_bytes=512)

    selection, record = await run(stage)

    row = record.as_record()["keywords"][0]
    assert selection.picks == {} and row["outcome"] == REPLY_INVALID
    assert row["reply_failure"]["code"] == "credential_in_reply"
    assert secret not in json.dumps(record.as_record())


@pytest.mark.asyncio
async def test_a_session_that_cannot_open_ends_every_keyword_setup_refused_with_no_call() -> None:
    client = VlmClientDouble(owned(good("C1")))
    stage, _ = local_stage(Lease(client, fail=True))

    selection, record = await run(stage, 2)

    rows = record.as_record()["keywords"]
    assert selection.picks == {} and client.calls == []
    assert [(row["outcome"], row["detail"]) for row in rows] == [
        (SETUP_REFUSED, "provider_session_failed")
    ] * 2
    assert record.as_record()["calls_dispatched"] == 0


# The cap, the tally and the isolation of concurrent jobs.


@pytest.mark.asyncio
async def test_the_job_never_exceeds_the_profile_cap_and_the_tally_is_the_ledger_count() -> None:
    client = VlmClientDouble(owned(good("C1")))
    stage, provider = local_stage(Lease(client), max_calls_per_job=2)

    _, record = await run(stage, 4)

    document = record.as_record()
    assert len(client.calls) == 2 and document["calls_dispatched"] == 2
    assert document["ledger_calls"] == 2 == await provider.reservations(JOB)


@pytest.mark.asyncio
async def test_the_provider_refuses_a_call_past_the_cap_itself() -> None:
    client = VlmClientDouble(owned(good("C1")))
    lease = Lease(client)
    _, provider = local_stage(lease)
    request = SelectionRequest("call-1", "rev", "system", "user", {"type": "object"})

    async with provider.session(30.0):
        await _complete(provider, request)
        with pytest.raises(SelectionSetupError, match="cap"):
            await _complete(provider, request)

    assert len(client.calls) == 1


@pytest.mark.asyncio
async def test_a_call_with_no_open_session_is_refused() -> None:
    _, provider = local_stage(Lease(VlmClientDouble(owned(good("C1")))))
    request = SelectionRequest("call-1", "rev", "system", "user", {"type": "object"})

    with pytest.raises(SelectionSetupError, match="no open session"):
        await _complete(provider, request)


@pytest.mark.asyncio
async def test_concurrent_jobs_use_their_own_leased_client() -> None:
    first, second = VlmClientDouble(owned(good("C1"))), VlmClientDouble(owned(good("C2")))
    first.delay = second.delay = 0.05
    stage, _ = local_stage(Lease(first, second))

    (_, one), (_, two) = await asyncio.gather(
        run(stage, job_id="job-a"), run(stage, job_id="job-b")
    )

    assert len(first.calls) == 1 and len(second.calls) == 1
    assert {row["keywords"][0]["pick"] for row in (one.as_record(), two.as_record())} == {
        "concept-1",
        "concept-2",
    }


@pytest.mark.asyncio
async def test_a_null_cap_never_refuses_and_every_call_is_still_counted() -> None:
    # MERGE-VLMN (decisions 315, 457): ``None`` is unlimited, never a type error or a refusal.
    client = VlmClientDouble(owned(good("C1")))
    _, provider = local_stage(Lease(client))
    request = SelectionRequest("call-1", "rev", "system", "user", {"type": "object"})

    async with provider.session(30.0):
        for _ in range(5):
            await _complete(provider, request, cap=None)

    assert len(client.calls) == 5 == await provider.reservations("j")


@pytest.mark.asyncio
async def test_a_zero_cap_refuses_every_call_and_counts_none() -> None:
    client = VlmClientDouble(owned(good("C1")))
    _, provider = local_stage(Lease(client))
    request = SelectionRequest("call-1", "rev", "system", "user", {"type": "object"})

    async with provider.session(30.0):
        with pytest.raises(SelectionSetupError, match="cap"):
            await _complete(provider, request, cap=0)

    assert client.calls == [] and await provider.reservations("j") == 0


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("cap", "prior", "callers"),
    [(2, 1, 2), (3, 2, 5), (1, 0, 4), (4, 3, 2), (None, 3, 6)],
    ids=["cap-minus-one-two", "cap-minus-one-five", "empty-four", "room-for-both", "no-cap"],
)
async def test_concurrent_callers_at_the_cap_admit_only_the_remaining_calls(
    cap: int | None, prior: int, callers: int
) -> None:
    # MERGE-VLMN review P3-2: the call is booked before dispatch, with no await between the cap
    # check and the increment, so callers that overlap at cap - 1 cannot over-admit. Booking
    # after the dispatch awaits would let every overlapping caller pass the check.
    client = VlmClientDouble(owned(good("C1")))
    client.delay = 0.05
    _, provider = local_stage(Lease(client))
    request = SelectionRequest("call-1", "rev", "system", "user", {"type": "object"})

    async with provider.session(30.0):
        for _ in range(prior):
            await _complete(provider, request, cap=cap)
        outcomes = await asyncio.gather(
            *(_complete(provider, request, cap=cap) for _ in range(callers)),
            return_exceptions=True,
        )

    refused = [item for item in outcomes if isinstance(item, SelectionSetupError)]
    assert len(refused) + len([o for o in outcomes if not isinstance(o, BaseException)]) == callers
    admitted = callers - len(refused)
    expected = callers if cap is None else min(callers, cap - prior)
    assert admitted == expected
    assert len(client.calls) == prior + admitted == await provider.reservations("j")


@settings(max_examples=40, deadline=None)
@given(cap=st.one_of(st.none(), st.integers(min_value=0, max_value=6)), attempts=st.integers(0, 8))
def test_admitted_calls_never_exceed_the_cap_and_the_tally_equals_the_admitted_calls(
    cap: int | None, attempts: int
) -> None:
    async def scenario() -> tuple[int, int, int | None]:
        client = VlmClientDouble(owned(good("C1")))
        _, provider = local_stage(Lease(client))
        request = SelectionRequest("call-1", "rev", "system", "user", {"type": "object"})
        admitted = 0
        async with provider.session(30.0):
            for _ in range(attempts):
                try:
                    await _complete(provider, request, cap=cap)
                except SelectionSetupError:
                    continue
                admitted += 1
        return admitted, len(client.calls), await provider.reservations("j")

    admitted, sent, counted = asyncio.run(scenario())

    expected = attempts if cap is None else min(attempts, cap)
    assert admitted == sent == counted == expected


async def _complete(
    provider: VlmRoleSelectionProvider, request: SelectionRequest, *, cap: int | None = 1
) -> Any:
    return await provider.complete(
        request,
        lambda payload: payload,
        job_id="j",
        deadline=asyncio.get_running_loop().time() + 30.0,
        role_cap=cap,
        seen=ReplyCapture(),
    )


# Construction rules.


def test_a_stage_is_built_from_a_provider_or_a_controller_never_both_or_neither(
    project_tmp: Path,
) -> None:
    _, provider = local_stage(Lease(VlmClientDouble(owned(good("C1")))))
    claude_stage, *_ = stage_for(project_tmp)

    with pytest.raises(ClaudeSetupError, match="not both"):
        ConceptSelectionStage(
            settings=local_settings(),
            provider=provider,
            controller=claude_stage._provider._controller,  # type: ignore[attr-defined]
            manifest=claude_stage._provider._manifest,  # type: ignore[attr-defined]
            pool_client=PoolDouble(default=POOL),  # type: ignore[arg-type]
        )
    with pytest.raises(ClaudeSetupError, match="needs a provider"):
        ConceptSelectionStage(
            settings=local_settings(),
            pool_client=PoolDouble(default=POOL),  # type: ignore[arg-type]
        )


def test_a_stage_whose_settings_name_another_provider_or_model_than_its_provider_is_refused() -> (
    None
):
    lease = Lease(VlmClientDouble(owned(good("C1"))))
    provider = VlmRoleSelectionProvider(
        model_id="another-model",
        vlm_stage="planner",
        client_context=lease,
        cleanup_timeout_seconds=5.0,
    )

    with pytest.raises(ClaudeSetupError, match="another provider or model"):
        ConceptSelectionStage(
            settings=local_settings(),
            provider=provider,
            pool_client=PoolDouble(default=POOL),  # type: ignore[arg-type]
        )


# The schema rules of a mixed record.


@pytest.mark.asyncio
async def test_a_local_record_cannot_name_an_arm_and_a_claude_record_cannot_name_a_vlm_role(
    project_tmp: Path,
) -> None:
    stage, _ = local_stage(Lease(VlmClientDouble(owned(good("C1")))))
    _, local_record = await run(stage)
    claude_stage, *_ = stage_for(project_tmp, message(good("C1")), pool=PoolDouble(default=POOL))
    _, claude_record = await run(claude_stage)

    local_doc = local_record.as_record()
    claude_doc = claude_record.as_record()
    assert "vlm_stage" not in claude_doc
    for updates in (
        {"arm_id": "arm"},
        {"window_decision": "451"},
        {"arm_role": "concept_select_primary"},
        {"vlm_stage": None},
        {"evidence_class": "experimental_claude_route_a"},
        {"route": "primary_cloud"},
    ):
        with pytest.raises(ValidationError):
            ConceptSelectionRecord.model_validate({**local_doc, **updates})
    for updates in (
        {"vlm_stage": "planner"},
        {"arm_id": None},
        {"window_decision": None},
        {"arm_role": None},
        {"provider_id": "local"},
        # A v3 record takes current ids only: the retired spellings are for v1/v2 records.
        {"provider_id": "vlm-role"},
        {"provider_id": "claude-api"},
        {"provider_id": "other"},
        {"evidence_class": EVIDENCE_CLASS_LOCAL},
        {"route": ROUTE_LOCAL},
    ):
        with pytest.raises(ValidationError):
            ConceptSelectionRecord.model_validate({**claude_doc, **updates})
