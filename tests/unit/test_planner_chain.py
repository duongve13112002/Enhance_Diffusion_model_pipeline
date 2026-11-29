"""R3-POLICY-CHOICES (d): the ordered planner chain and the Gemini primary (decision 319(4))."""

from __future__ import annotations

import copy
import json
from pathlib import Path
from typing import Any

import pytest
import yaml
from hypothesis import given, settings
from hypothesis import strategies as st
from pydantic import ValidationError

from image_correction.config import (
    PLANNER_CHAIN_COMBINATIONS,
    PlannerChainMember,
    RequirementPlannerSettings,
    RuntimeSettings,
)
from image_correction.gemini_call_ledger import GeminiCallLedger, GeminiCallRole
from image_correction.gemini_requirement_provider import GeminiLedgerPlannerProvider
from image_correction.requirement_ledger import (
    LedgerStatus,
    PlannerAttemptKind,
    PlannerAttemptOutcome,
)
from image_correction.requirement_planner import (
    PLANNER_CLOUD_NOT_PERMITTED_CODE,
    PlannerProviderError,
    PlannerProviderKind,
    PlannerServiceDecision,
    render_requirement_planner_prompt,
)
from tests.config_factories import make_requirement_planner_service
from tests.sqlite_support import TEST_SQLITE_POLICY
from tests.unit.test_requirement_planner import ScriptedProvider, invocation, valid_payload

ROOT = Path(__file__).resolve().parents[2]
GEMINI = PlannerProviderKind.GEMINI
QWEN = PlannerProviderKind.LOCAL
CLAUDE = PlannerProviderKind.CLAUDE


def readable_refusal() -> str:
    """A parseable v4 reply the schema refuses (the required coverage flag is missing)."""

    payload = json.loads(valid_payload())
    del payload["coverage_complete"]
    return json.dumps(payload)


def service(
    primary: ScriptedProvider,
    fallback: ScriptedProvider | None = None,
    *,
    repair: int = 0,
    local_attempts: int = 2,
    max_attempts: int = 4,
):
    return make_requirement_planner_service(
        primary=primary,
        fallback=fallback,
        fallback_enabled=fallback is not None,
        include_source_image=False,
        primary_repair_attempts=repair,
        local_attempts=local_attempts,
        max_attempts=max_attempts,
    )


@pytest.mark.asyncio
async def test_a_gemini_primary_makes_one_normal_call_and_completes() -> None:
    gemini = ScriptedProvider(GEMINI, [valid_payload()])
    result = await service(gemini).plan(invocation(allow_cloud=True))
    assert gemini.calls == [PlannerAttemptKind.NORMAL]
    assert result.decision is PlannerServiceDecision.COMPLETE
    assert result.fallback_used is False
    assert [a.provider_id for a in result.ledger.planner_attempts] == [
        gemini.descriptor.provider_id
    ]


@pytest.mark.asyncio
async def test_a_lone_gemini_without_the_request_cloud_permission_ends_in_review() -> None:
    gemini = ScriptedProvider(GEMINI, [valid_payload()])
    result = await service(gemini).plan(invocation(allow_cloud=False))
    assert gemini.calls == []
    assert result.decision is PlannerServiceDecision.NEEDS_REVIEW
    assert result.ledger.status is LedgerStatus.NEEDS_REVIEW
    assert PLANNER_CLOUD_NOT_PERMITTED_CODE in {d.code for d in result.ledger.diagnostics}
    assert result.ledger.planner_attempts == ()


@pytest.mark.asyncio
async def test_gemini_then_local_goes_straight_to_local_without_cloud_permission() -> None:
    gemini = ScriptedProvider(GEMINI, [valid_payload()])
    local = ScriptedProvider(QWEN, [valid_payload()])
    result = await service(gemini, local).plan(invocation(allow_cloud=False))
    assert gemini.calls == []
    assert local.calls == [PlannerAttemptKind.NORMAL]
    assert result.decision is PlannerServiceDecision.COMPLETE
    assert result.fallback_used is False
    assert {a.provider_id for a in result.ledger.planner_attempts} == {local.descriptor.provider_id}


@pytest.mark.asyncio
async def test_gemini_then_local_falls_back_after_an_unreadable_gemini_reply() -> None:
    gemini = ScriptedProvider(GEMINI, ["not json"])
    local = ScriptedProvider(QWEN, [valid_payload()])
    result = await service(gemini, local).plan(invocation(allow_cloud=True))
    assert gemini.calls == [PlannerAttemptKind.NORMAL]
    assert local.calls == [PlannerAttemptKind.NORMAL]
    assert result.decision is PlannerServiceDecision.COMPLETE
    assert result.fallback_used is True
    assert [a.provider_id for a in result.ledger.planner_attempts] == [
        gemini.descriptor.provider_id,
        local.descriptor.provider_id,
    ]


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "outcome",
    [PlannerAttemptOutcome.RATE_LIMITED, PlannerAttemptOutcome.PROVIDER_FAILURE],
)
async def test_a_refused_or_rate_limited_gemini_never_moves_the_job_to_the_local_planner(
    outcome: PlannerAttemptOutcome,
) -> None:
    gemini = ScriptedProvider(GEMINI, [PlannerProviderError(outcome)])
    local = ScriptedProvider(QWEN, [valid_payload()])
    result = await service(gemini, local).plan(invocation(allow_cloud=True))
    assert local.calls == []
    assert result.decision is PlannerServiceDecision.NEEDS_REVIEW


@pytest.mark.asyncio
async def test_the_local_member_behind_gemini_honours_its_attempts() -> None:
    for local_attempts, expected in ((1, 1), (2, 2)):
        gemini = ScriptedProvider(GEMINI, ["not json"])
        # Planner v4 retries only a readable refused reply; unreadable text skips the retry.
        local = ScriptedProvider(QWEN, [readable_refusal(), readable_refusal()])
        result = await service(gemini, local, local_attempts=local_attempts).plan(
            invocation(allow_cloud=True)
        )
        assert len(local.calls) == expected
        assert result.decision is PlannerServiceDecision.NEEDS_REVIEW


@pytest.mark.asyncio
async def test_a_gemini_repair_is_a_distinct_attempt_under_the_cap() -> None:
    incomplete = json.loads(valid_payload())
    incomplete["coverage_complete"] = False
    incomplete = json.dumps(incomplete)
    gemini = ScriptedProvider(GEMINI, [incomplete, valid_payload()])
    result = await service(gemini, repair=1).plan(invocation(allow_cloud=True))
    assert gemini.calls == [PlannerAttemptKind.NORMAL, PlannerAttemptKind.REPAIR]
    assert result.decision is PlannerServiceDecision.COMPLETE

    capped = ScriptedProvider(GEMINI, [incomplete, valid_payload()])
    result = await service(capped, repair=1, max_attempts=1).plan(invocation(allow_cloud=True))
    assert capped.calls == [PlannerAttemptKind.NORMAL]
    assert result.decision is PlannerServiceDecision.NEEDS_REVIEW


@pytest.mark.asyncio
async def test_a_local_primary_with_one_attempt_makes_no_retry() -> None:
    local = ScriptedProvider(QWEN, [readable_refusal(), valid_payload()])
    result = await service(local, local_attempts=1).plan(invocation())
    assert local.calls == [PlannerAttemptKind.NORMAL]
    assert result.decision is PlannerServiceDecision.NEEDS_REVIEW

    retried = ScriptedProvider(QWEN, [readable_refusal(), valid_payload()])
    result = await service(retried, local_attempts=2).plan(invocation())
    assert len(retried.calls) == 2
    assert result.decision is PlannerServiceDecision.COMPLETE


def test_the_service_refuses_an_unsupported_chain_shape() -> None:
    local = ScriptedProvider(QWEN, [])
    with pytest.raises(ValueError, match="structured_repair capability"):
        service(local, repair=1)
    with pytest.raises(ValueError, match="local attempts"):
        service(local, local_attempts=3)
    with pytest.raises(ValueError, match="local attempts"):
        service(local, local_attempts=0)
    with pytest.raises(ValueError, match="production fallback"):
        service(ScriptedProvider(CLAUDE, []), ScriptedProvider(QWEN, []))


def ledger_for(project_tmp: Path, name: str, planner_limit: int) -> GeminiCallLedger:
    return GeminiCallLedger(
        project_tmp,
        f".tmp/{name}.sqlite3",
        sqlite_policy=TEST_SQLITE_POLICY,
        image_edit_limit=5,
        planner_limit=planner_limit,
        busy_timeout_ms=5_000,
    )


def prompt_for(work: Any, attempt: PlannerAttemptKind) -> Any:
    return render_requirement_planner_prompt(
        work,
        attempt=attempt,
        previous_content=None if attempt is not PlannerAttemptKind.REPAIR else "{}",
        include_source_image=True,
    )


@pytest.mark.asyncio
async def test_a_gemini_position_accepts_exactly_its_own_attempts(project_tmp: Path) -> None:
    ledger = ledger_for(project_tmp, "position", 10)
    work = invocation("positioned")
    for position, accepted, refused in (
        ("primary", PlannerAttemptKind.NORMAL, PlannerAttemptKind.FALLBACK),
        ("fallback", PlannerAttemptKind.FALLBACK, PlannerAttemptKind.NORMAL),
    ):
        delegate = ScriptedProvider(GEMINI, [valid_payload()])
        provider = GeminiLedgerPlannerProvider(
            provider=delegate,
            call_ledger=ledger,
            position=position,  # type: ignore[arg-type]
        )
        with pytest.raises(ValueError, match=f"does not accept {refused.value} as {position}"):
            await provider.complete(
                invocation=work, prompt=prompt_for(work, refused), attempt=refused
            )
        assert delegate.calls == []
        await provider.complete(
            invocation=work, prompt=prompt_for(work, accepted), attempt=accepted
        )
        assert delegate.calls == [accepted]
    assert await ledger.used(GeminiCallRole.PLANNER) == 2
    with pytest.raises(ValueError, match="position"):
        GeminiLedgerPlannerProvider(
            provider=ScriptedProvider(GEMINI, []),
            call_ledger=ledger,
            position="middle",  # type: ignore[arg-type]
        )


@pytest.mark.asyncio
async def test_a_primary_reserves_one_logical_call_per_attempt_and_the_ledger_stops_the_sixth(
    project_tmp: Path,
) -> None:
    ledger = ledger_for(project_tmp, "sixth", 5)
    delegate = ScriptedProvider(GEMINI, [valid_payload() for _ in range(6)])
    provider = GeminiLedgerPlannerProvider(
        provider=delegate, call_ledger=ledger, position="primary"
    )
    for index in range(5):
        work = invocation(f"live-{index}")
        await provider.complete(
            invocation=work,
            prompt=prompt_for(work, PlannerAttemptKind.NORMAL),
            attempt=PlannerAttemptKind.NORMAL,
        )
    assert await ledger.used(GeminiCallRole.PLANNER) == 5
    work = invocation("live-5")
    with pytest.raises(PlannerProviderError) as refused:
        await provider.complete(
            invocation=work,
            prompt=prompt_for(work, PlannerAttemptKind.NORMAL),
            attempt=PlannerAttemptKind.NORMAL,
        )
    assert refused.value.outcome is PlannerAttemptOutcome.RATE_LIMITED
    assert len(delegate.calls) == 5
    # Distinct attempts of one request are distinct reservations; a replay is not a new call.
    first = await ledger.reserve(
        GeminiCallRole.PLANNER, "live-0:requirement-planner-primary-normal"
    )
    assert first.state == "completed"


def profile(name: str = "r1-gemini-planner-e2e.example.yaml") -> dict[str, Any]:
    return copy.deepcopy(yaml.safe_load((ROOT / "configs" / name).read_text("utf-8")))


def refusal(payload: dict[str, Any]) -> str:
    with pytest.raises(ValidationError) as caught:
        RuntimeSettings.model_validate(payload)
    return str(caught.value)


def set_chain(payload: dict[str, Any], *members: str, gemini: bool | None = None) -> None:
    payload["requirement_planner"]["chain"] = [
        {"member": m, **({"attempts": 2} if m == "local_vlm" else {})} for m in members
    ]
    if gemini is not None:
        payload["requirement_planner"]["gemini_fallback"]["enabled"] = gemini


def test_committed_profiles_state_the_chain_they_always_had() -> None:
    assert [m["member"] for m in profile()["requirement_planner"]["chain"]] == [
        "local_vlm",
        "gemini",
    ]
    RuntimeSettings.model_validate(profile())
    assert [m["member"] for m in profile("dev.yaml")["requirement_planner"]["chain"]] == [
        "local_vlm"
    ]
    RuntimeSettings.model_validate(profile("dev.yaml"))


def test_a_gemini_primary_chain_is_accepted_and_orders_the_planner() -> None:
    payload = profile()
    set_chain(payload, "gemini", gemini=True)
    settings_ = RuntimeSettings.model_validate(payload)
    assert settings_.requirement_planner is not None
    assert settings_.requirement_planner.chain_kinds == ("gemini",)
    assert settings_.requirement_planner.local_attempts == 0

    payload = profile()
    set_chain(payload, "gemini", "local_vlm", gemini=True)
    assert RuntimeSettings.model_validate(payload).requirement_planner.local_attempts == 2


def test_config_refuses_a_missing_chain_and_a_malformed_member() -> None:
    payload = profile()
    del payload["requirement_planner"]["chain"]
    assert "every setting explicitly" in refusal(payload)

    payload = profile()
    payload["requirement_planner"]["chain"] = []
    assert "at least 1 item" in refusal(payload)

    payload = profile()
    payload["requirement_planner"]["chain"] = [{"member": "local_vlm"}, {"member": "gemini"}]
    assert "must declare its attempts" in refusal(payload)

    for attempts in (0, 3, True):
        payload = profile()
        payload["requirement_planner"]["chain"][0]["attempts"] = attempts
        assert refusal(payload)

    payload = profile()
    payload["requirement_planner"]["chain"][1]["attempts"] = 1
    assert "only a local_vlm chain member declares attempts" in refusal(payload)


def test_config_refuses_duplicates_unsupported_orders_and_three_members() -> None:
    payload = profile()
    set_chain(payload, "gemini", "gemini", gemini=True)
    assert "repeats a member" in refusal(payload)

    payload = profile()
    set_chain(payload, "claude_escalation", "local_vlm", gemini=False)
    assert "chain_combination_unsupported" in refusal(payload)

    payload = profile()
    set_chain(payload, "local_vlm", "gemini", "claude")
    assert "at most 2 items" in refusal(payload)


def test_a_planner_block_cannot_declare_itself_disabled() -> None:
    # Planning is switched off by omitting the block (null), never by ``enabled: false``.
    payload = profile()
    payload["requirement_planner"]["enabled"] = False
    assert "enabled" in refusal(payload)


def test_config_refuses_the_legacy_gemini_switch_disagreeing_with_the_chain() -> None:
    payload = profile()
    payload["requirement_planner"]["gemini_fallback"]["enabled"] = False
    assert "must match the chain" in refusal(payload)

    payload = profile()
    set_chain(payload, "local_vlm", gemini=True)
    assert "must match the chain" in refusal(payload)


def test_config_refuses_cloud_chain_members_without_deployment_allow_cloud() -> None:
    payload = profile()
    payload["policy"]["allow_cloud"] = False
    message = refusal(payload)
    assert "allow_cloud" in message


def test_config_refuses_a_chain_that_disagrees_with_the_claude_switches() -> None:
    payload = profile("evaluation/r3-gen-8gb.example.yaml")
    RuntimeSettings.model_validate(payload)
    set_chain(payload, "local_vlm")
    assert "disagrees with the Claude planner switches" in refusal(payload)

    payload = profile("evaluation/r3-gen-8gb.example.yaml")
    set_chain(payload, "gemini", gemini=True)
    # The long-standing Claude/Gemini exclusion fires first; the chain rule backs it.
    assert "excludes" in refusal(payload)


def test_config_validates_chain_attempts_sum_against_max_attempts() -> None:
    payload = profile()
    payload["requirement_planner"]["max_attempts"] = 2
    assert "unreachable" in refusal(payload)

    # Gemini repair counts as an attempt of its member (3 > 2 here).
    payload = profile()
    set_chain(payload, "gemini", gemini=True)
    payload["requirement_planner"]["gemini_fallback"]["repair_attempts"] = 1
    payload["requirement_planner"]["max_attempts"] = 1
    assert "unreachable" in refusal(payload)

    # An escalation repair is counted too: local 2 + escalation 1 + repair 1 = 4.
    payload = profile("evaluation/r3-gen-8gb.example.yaml")
    payload["claude"]["escalation"]["triggers"]["per_request"]["repair_attempts"] = 1
    payload["requirement_planner"]["max_attempts"] = 3
    assert "unreachable" in refusal(payload)


def test_gemini_repair_is_refused_where_it_is_not_implemented_or_not_budgeted() -> None:
    payload = profile()
    payload["requirement_planner"]["gemini_fallback"]["repair_attempts"] = 1
    assert "Gemini primary only" in refusal(payload)

    payload = profile()
    set_chain(payload, "gemini", gemini=True)
    payload["requirement_planner"]["gemini_fallback"]["repair_attempts"] = 1
    assert "max_planner_logical_calls is below the 2 Gemini planner calls" in refusal(payload)

    payload = profile("dev.yaml")
    payload["requirement_planner"]["gemini_fallback"]["repair_attempts"] = 1
    assert "needs the gemini chain member" in refusal(payload)


def test_legacy_claude_switch_and_chain_must_agree_for_a_claude_primary() -> None:
    members = PLANNER_CHAIN_COMBINATIONS
    assert ("claude", "gemini") in members and ("gemini", "local_vlm") in members
    assert ("gemini", "claude") not in members and ("local_vlm", "claude_escalation") in members


@given(
    st.lists(
        st.sampled_from(["local_vlm", "gemini", "claude", "claude_escalation"]),
        min_size=1,
        max_size=2,
    )
)
@settings(max_examples=60, deadline=None)
def test_only_the_allowlisted_orders_ever_validate(kinds: list[str]) -> None:
    payload = profile()["requirement_planner"]
    payload["chain"] = [
        {"member": kind, **({"attempts": 2} if kind == "local_vlm" else {})} for kind in kinds
    ]
    payload["gemini_fallback"]["enabled"] = "gemini" in kinds
    try:
        planner = RequirementPlannerSettings.model_validate(payload)
    except ValidationError:
        assert (
            tuple(kinds) not in PLANNER_CHAIN_COMBINATIONS
            or len(set(kinds)) != len(kinds)
            or (payload["gemini_fallback"]["repair_attempts"] != 0)
        )
    else:
        assert planner.chain_kinds == tuple(kinds)
        assert planner.chain_kinds in PLANNER_CHAIN_COMBINATIONS
        assert json.loads(planner.model_dump_json())["chain"]


def test_a_chain_member_model_stays_frozen() -> None:
    member = PlannerChainMember(member="local_vlm", attempts=1)
    with pytest.raises(ValidationError):
        member.attempts = 2  # type: ignore[misc]
