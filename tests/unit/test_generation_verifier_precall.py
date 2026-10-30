"""Decision 537 on the generation path: an unlisted verifier makes no call (T-VERIFIER-PRECALL).

A verifier's verdict attests only when its provider is listed in
``verification.attesting_providers``. Fix round 2 ended an unlisted verifier's candidate as
``completed_unverified`` / ``verifier_not_listed``, but only after the verifier had already run
(for Claude: a paid, window-counted call). The generation verifier sources now refuse in
``session`` before any ledger access, transport or verifier call, so an unlisted provider spends
nothing and the candidate still ends unverified with the same reason.

Fail-closed invariant under test: a generation verifier dispatches (and a Claude arm reserves) only
when ``verifier_may_attest(provider, attesting_providers)``; every other list, including the empty
one, a retired or unknown spelling and a list that names only other providers, refuses first.
CPU only: ``ScriptedClaude`` and ``ScriptedTransport`` are labelled doubles over the real SQLite
ledger; nothing here is live evidence.
"""

from __future__ import annotations

import asyncio
from collections.abc import Sequence
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from hypothesis import given
from hypothesis import strategies as st

from image_correction.claude_settings import CLAUDE_PRIMARY_VERIFY_ROLE
from image_correction.generation_verifier_route import (
    REFUSAL_CLOUD_NOT_ALLOWED,
    REFUSAL_JOB_NOT_REGISTERED,
    REFUSAL_VERIFIER_NOT_LISTED,
    ClaudeArmGenerationVerifierSource,
    LocalGenerationVerifierSource,
)
from image_correction.result_gate import FinalResultStatus
from image_correction.verifier_attestation import (
    VERIFIER_NOT_LISTED_REASON,
    VERIFIER_PROVIDER_RULES,
    verifier_may_attest,
)
from image_correction.visual_verifier import VisualVerifierError
from tests.support.network_guard import no_network  # noqa: F401
from tests.unit.generation_acceptance_doubles import ScriptedTransport
from tests.unit.test_generation_pipeline_runtime import JOB, stages
from tests.unit.test_generation_verification_escalation import claude_reply
from tests.unit.test_generation_verifier_select import (
    LISTED,
    PRIMARY_GATE,
    RECORD_KEYS,
    accept,
    request_of,
    rows,
    source_for,
    verify,
)

pytestmark = pytest.mark.usefixtures("no_network")

KNOWN = tuple(VERIFIER_PROVIDER_RULES)
# Lists a profile might choose that do not list ``claude`` / ``local`` respectively.
CLAUDE_UNLISTED = [(), ("local",), ("gemini",), ("local", "gemini")]
LOCAL_UNLISTED = [(), ("claude",), ("gemini",), ("claude", "gemini")]


def test_the_reason_is_the_one_the_edit_path_records() -> None:
    assert REFUSAL_VERIFIER_NOT_LISTED == VERIFIER_NOT_LISTED_REASON == "verifier_not_listed"


# --- the Claude arm verifier: no call, no reservation, no window ---------------------------------


@pytest.mark.asyncio
@pytest.mark.parametrize("attesting", CLAUDE_UNLISTED)
async def test_an_unlisted_claude_arm_verifier_makes_no_call_and_books_nothing(
    project_tmp: Path, attesting: tuple[str, ...]
) -> None:
    source, store, fake = source_for(project_tmp, claude_reply(request_of()), attesting=attesting)

    record, outcomes = await verify(source, candidates=2)

    assert [type(o) for o in outcomes] == [VisualVerifierError, VisualVerifierError]
    assert {o.code for o in outcomes} == {REFUSAL_VERIFIER_NOT_LISTED}
    assert fake.calls == [] and rows(store) == []
    assert store.arm_window_status("412") is None  # the window is not even opened
    assert (record.calls_dispatched, record.calls_ok) == (0, 0)
    assert record.refusal == REFUSAL_VERIFIER_NOT_LISTED
    assert record.as_record()["refusal"] == REFUSAL_VERIFIER_NOT_LISTED


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "attesting", [("local", "claude"), ("claude", "local"), ("claude",), ("claude", "gemini")]
)
async def test_a_listed_claude_arm_verifier_still_calls_once_and_books_one_row(
    project_tmp: Path, attesting: tuple[str, ...]
) -> None:
    source, store, fake = source_for(project_tmp, claude_reply(request_of()), attesting=attesting)

    record, outcomes = await verify(source)

    assert len(fake.calls) == 1 and not isinstance(outcomes[0], Exception)
    assert rows(store) == [(CLAUDE_PRIMARY_VERIFY_ROLE, "succeeded", JOB, "412")]
    assert record.refusal is None and record.calls_ok == 1


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("allow_cloud", "registered"), [(False, True), (True, False), (False, False)]
)
async def test_the_listing_is_checked_before_the_cloud_and_manifest_refusals(
    project_tmp: Path, allow_cloud: bool, registered: bool
) -> None:
    # The profile-level fact wins: an unlisted verifier is named as such whatever else is wrong.
    source, store, fake = source_for(project_tmp, registered=registered, attesting=("local",))

    record, outcomes = await verify(source, allow_cloud=allow_cloud)

    assert isinstance(outcomes[0], VisualVerifierError)
    assert outcomes[0].code == REFUSAL_VERIFIER_NOT_LISTED
    assert fake.calls == [] and rows(store) == [] and record.refusal == REFUSAL_VERIFIER_NOT_LISTED
    # A listed claude keeps the older refusals exactly as before.
    listed, _, _ = source_for(project_tmp, registered=registered, attesting=LISTED)
    _, older = await verify(listed, allow_cloud=allow_cloud)
    assert older[0].code in {REFUSAL_CLOUD_NOT_ALLOWED, REFUSAL_JOB_NOT_REGISTERED}


@pytest.mark.asyncio
async def test_an_unlisted_claude_candidate_ends_unverified_with_the_reason_and_no_row(
    project_tmp: Path,
) -> None:
    built, _, _ = stages()
    source, store, fake = source_for(project_tmp, claude_reply(request_of()), attesting=("local",))
    built._verifier_source = source
    built._count_gate = PRIMARY_GATE

    result = await accept(built, allow_cloud=True)

    best = result.best
    assert best is not None and best.status is FinalResultStatus.COMPLETED_UNVERIFIED
    assert VERIFIER_NOT_LISTED_REASON in best.reason_codes
    assert best.passed is False and best.verifier_listed is False and best.verification is None
    assert fake.calls == [] and rows(store) == []
    record = built.verifier_record(JOB)
    assert record is not None and record["refusal"] == REFUSAL_VERIFIER_NOT_LISTED
    assert (record["calls_dispatched"], record["calls_ok"]) == (0, 0)


# --- the local verifier: the shared Qwen verifier is not run for a verdict nobody can use --------


@pytest.mark.asyncio
@pytest.mark.parametrize("attesting", LOCAL_UNLISTED)
async def test_an_unlisted_local_verifier_does_not_run_and_the_candidate_is_unverified(
    attesting: tuple[str, ...],
) -> None:
    transport = ScriptedTransport()
    built, _, _ = stages(transport=transport)
    built._verifier_source = LocalGenerationVerifierSource(
        built._verifier, provider_id="local", model_id="qwen35-2b", attesting_providers=attesting
    )

    result = await accept(built, allow_cloud=False)

    assert transport.calls == []
    best = result.best
    assert best is not None and best.status is FinalResultStatus.COMPLETED_UNVERIFIED
    assert VERIFIER_NOT_LISTED_REASON in best.reason_codes and not best.passed
    record = built.verifier_record(JOB)
    assert record == {
        "provider_id": "local",
        "model_id": "qwen35-2b",
        "route": "local",
        "calls_dispatched": 0,
        "calls_ok": 0,
        "arm_id": None,
        "window_decision": None,
        "refusal": REFUSAL_VERIFIER_NOT_LISTED,
    }
    assert set(record) == RECORD_KEYS | {"refusal"}


@pytest.mark.asyncio
@pytest.mark.parametrize("attesting", [("local",), ("claude", "local"), ("local", "gemini")])
async def test_a_listed_local_verifier_still_runs_once(attesting: tuple[str, ...]) -> None:
    transport = ScriptedTransport()
    built, _, _ = stages(transport=transport)
    built._verifier_source = LocalGenerationVerifierSource(
        built._verifier, provider_id="local", model_id="qwen35-2b", attesting_providers=attesting
    )

    result = await accept(built, allow_cloud=False)

    assert len(transport.calls) == 1 and result.best is not None
    record = built.verifier_record(JOB)
    assert record is not None and "refusal" not in record and record["calls_ok"] == 1


@pytest.mark.asyncio
async def test_a_refused_local_verifier_does_not_open_the_claude_escalation() -> None:
    # The refusal code is no local VLM failure, so the decision-248 escalation has nothing to lift.
    from image_correction.claude_visual_transport import local_verification_failed

    verified: list[object] = []

    class Escalation:
        per_request = True

        async def window_route(self, job_id: str) -> None:
            return None

        async def record_local(self, job_id: str, *, failed: bool) -> None:
            return None

        def local_failed(self, report: Any, error: Any) -> bool | None:
            return local_verification_failed(report, error)

        async def verify(self, *args: Any, **kwargs: Any) -> Any:
            verified.append(args)
            raise AssertionError("the escalation must not be asked")

    transport = ScriptedTransport()
    built, _, _ = stages(transport=transport)
    built._verifier_source = LocalGenerationVerifierSource(
        built._verifier, provider_id="local", model_id="qwen35-2b", attesting_providers=("claude",)
    )
    built._escalation_factory = Escalation

    result = await accept(built, allow_cloud=True)

    assert verified == [] and transport.calls == [] and result.best is not None


# --- property: dispatch happens only for a known AND listed provider -----------------------------


class _Counting:
    def __init__(self) -> None:
        self.calls = 0

    async def verify_generation_live(self, request: Any, **_: Any) -> Any:
        self.calls += 1
        raise VisualVerifierError("stub_ran", "the stub verifier ran")


def _session_outcome(source: Any) -> tuple[str | None, str | None]:
    """The code the first candidate is refused with (``None`` when the verifier was reached)."""

    async def run() -> tuple[str | None, str | None]:
        record = source.new_record()
        async with source.session(
            job_id="job-1", allow_cloud=True, original_prompt_sha256="0" * 64, record=record
        ) as verifier:
            try:
                await verifier.verify_generation_live(
                    SimpleNamespace(request_id="r-1")  # type: ignore[arg-type]
                )
            except VisualVerifierError as error:
                return error.code, record.refusal
        return None, record.refusal

    return asyncio.run(run())


_PROVIDERS = st.sampled_from([*KNOWN, "gemini_vlm", "openai", "qwen", "claude-api", "Local", ""])
_LISTS = st.lists(_PROVIDERS, max_size=6).map(tuple)


@given(provider=_PROVIDERS, listed=_LISTS)
def test_property_a_local_source_dispatches_only_for_a_known_and_listed_provider(
    provider: str, listed: Sequence[str]
) -> None:
    inner = _Counting()
    source = LocalGenerationVerifierSource(
        inner,  # type: ignore[arg-type]
        provider_id=provider,
        model_id="m",
        attesting_providers=tuple(listed),
    )

    code, refusal = _session_outcome(source)

    if verifier_may_attest(provider, tuple(listed)):
        assert (inner.calls, code, refusal) == (1, "stub_ran", None)
    else:
        assert (inner.calls, code, refusal) == (0, REFUSAL_VERIFIER_NOT_LISTED, code)


class _Untouchable:
    """A controller or ledger the session must not reach when it refuses."""

    def __getattr__(self, name: str) -> Any:
        raise AssertionError(f"the refused session touched {name}")


@given(provider=_PROVIDERS, listed=_LISTS)
def test_property_a_claude_arm_session_reaches_neither_ledger_nor_transport_unless_listed(
    provider: str, listed: Sequence[str]
) -> None:
    source = object.__new__(ClaudeArmGenerationVerifierSource)
    source._controller = _Untouchable()  # type: ignore[assignment]
    source._manifest = SimpleNamespace(admits=lambda **_: False)  # type: ignore[assignment]
    source._settings = SimpleNamespace(  # type: ignore[assignment]
        verifier=SimpleNamespace(verifier_provider_id=provider),
        attesting_providers=tuple(listed),
        arm_id="arm",
        authorizing_decision="412",
    )
    source._transfers = None  # type: ignore[assignment]
    record = SimpleNamespace(refusal=None, ledger_calls=None)
    source.new_record = lambda: record  # type: ignore[method-assign]

    code, refusal = _session_outcome(source)

    # Listed: the next gate (the manifest, here closed) refuses; unlisted: this one does, first.
    expected = (
        REFUSAL_JOB_NOT_REGISTERED
        if verifier_may_attest(provider, tuple(listed))
        else REFUSAL_VERIFIER_NOT_LISTED
    )
    assert (code, refusal) == (expected, expected)
