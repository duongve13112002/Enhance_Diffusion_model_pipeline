"""Decision 1011 (T3): the planner runs on exactly one backend, never on a chain.

The file keeps its historical name (R3-POLICY-CHOICES (d), decision 319(4)): it used to pin the
ordered planner chain and its fallbacks. The chain, the Gemini fallback and the decision-236
escalation are retired; the planner is the one backend ``vlm_role_backends.edit_planner`` names, a
failing backend ends in a review ledger and no second provider is ever called.
"""

from __future__ import annotations

import copy
import inspect
import json
from pathlib import Path
from typing import Any

import pytest
import yaml
from hypothesis import given, settings
from hypothesis import strategies as st
from pydantic import ValidationError

from image_correction.config import RequirementPlannerSettings, RuntimeSettings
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
    RequirementPlannerService,
    render_requirement_planner_prompt,
)
from image_correction.vlm_backends import role_readings
from tests.config_factories import make_requirement_planner_service
from tests.sqlite_support import TEST_SQLITE_POLICY
from tests.support.r1_gemini_planner import gemini_primary_example
from tests.support.tracked_configs import tracked_configs
from tests.support.vlm_backend_profiles import with_claude_planner, with_gemini_planner
from tests.unit.test_requirement_planner import ScriptedProvider, invocation, valid_payload

ROOT = Path(__file__).resolve().parents[2]
GEMINI = PlannerProviderKind.GEMINI
QWEN = PlannerProviderKind.LOCAL
CLAUDE = PlannerProviderKind.CLAUDE
RETIRED_PLANNER_KEYS = ("chain", "gemini_fallback")


def readable_refusal() -> str:
    """A parseable v4 reply the schema refuses (the required coverage flag is missing)."""

    payload = json.loads(valid_payload())
    del payload["coverage_complete"]
    return json.dumps(payload)


def service(
    primary: ScriptedProvider,
    *,
    repair: int = 0,
    local_attempts: int = 2,
    max_attempts: int = 4,
):
    return make_requirement_planner_service(
        primary=primary,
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
@pytest.mark.parametrize(
    "reply",
    [
        "not json",
        PlannerProviderError(PlannerAttemptOutcome.RATE_LIMITED),
        PlannerProviderError(PlannerAttemptOutcome.PROVIDER_FAILURE),
    ],
    ids=["unreadable", "rate_limited", "provider_failure"],
)
async def test_a_failing_gemini_ends_in_review_and_no_other_provider_runs(
    reply: str | PlannerProviderError,
) -> None:
    gemini = ScriptedProvider(GEMINI, [reply])
    result = await service(gemini).plan(invocation(allow_cloud=True))
    assert gemini.calls == [PlannerAttemptKind.NORMAL]
    assert result.decision is PlannerServiceDecision.NEEDS_REVIEW
    assert result.fallback_used is False
    assert {a.provider_id for a in result.ledger.planner_attempts} <= {
        gemini.descriptor.provider_id
    }


@pytest.mark.asyncio
async def test_a_failing_local_planner_ends_in_review_and_no_cloud_provider_runs() -> None:
    local = ScriptedProvider(QWEN, [readable_refusal(), readable_refusal()])
    result = await service(local).plan(invocation(allow_cloud=True))
    assert len(local.calls) == 2
    assert result.decision is PlannerServiceDecision.NEEDS_REVIEW
    assert result.fallback_used is False
    assert {a.provider_id for a in result.ledger.planner_attempts} == {local.descriptor.provider_id}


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


def test_the_service_has_one_provider_and_refuses_a_second_by_construction() -> None:
    parameters = inspect.signature(RequirementPlannerService.__init__).parameters
    assert "primary" in parameters
    assert not {"fallback", "fallback_enabled", "escalation"} & set(parameters)
    with pytest.raises(TypeError):
        make_requirement_planner_service(
            primary=ScriptedProvider(QWEN, []),
            fallback=ScriptedProvider(GEMINI, []),
            include_source_image=False,
            primary_repair_attempts=0,
            local_attempts=2,
            max_attempts=4,
        )


def test_the_service_refuses_an_unsupported_attempt_shape() -> None:
    local = ScriptedProvider(QWEN, [])
    with pytest.raises(ValueError, match="structured_repair capability"):
        service(local, repair=1)
    with pytest.raises(ValueError, match="local attempts"):
        service(local, local_attempts=3)
    with pytest.raises(ValueError, match="local attempts"):
        service(local, local_attempts=0)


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
async def test_the_gemini_provider_has_only_the_primary_position(project_tmp: Path) -> None:
    ledger = ledger_for(project_tmp, "position", 10)
    work = invocation("positioned")
    delegate = ScriptedProvider(GEMINI, [valid_payload()])
    provider = GeminiLedgerPlannerProvider(
        provider=delegate, call_ledger=ledger, position="primary"
    )
    # A fallback-kind attempt is refused before any delegate call or reservation.
    with pytest.raises(ValueError, match="does not accept fallback as primary"):
        await provider.complete(
            invocation=work,
            prompt=prompt_for(work, PlannerAttemptKind.FALLBACK),
            attempt=PlannerAttemptKind.FALLBACK,
        )
    assert delegate.calls == []
    await provider.complete(
        invocation=work,
        prompt=prompt_for(work, PlannerAttemptKind.NORMAL),
        attempt=PlannerAttemptKind.NORMAL,
    )
    assert delegate.calls == [PlannerAttemptKind.NORMAL]
    assert await ledger.used(GeminiCallRole.PLANNER) == 1
    # The retired fallback position (and any other) cannot be constructed.
    for position in ("fallback", "middle"):
        with pytest.raises(ValueError, match="position"):
            GeminiLedgerPlannerProvider(
                provider=ScriptedProvider(GEMINI, []),
                call_ledger=ledger,
                position=position,  # type: ignore[arg-type]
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


def test_committed_profiles_bind_one_planner_backend_and_carry_no_chain() -> None:
    r1 = RuntimeSettings.model_validate(profile())
    assert r1.requirement_planner is not None
    assert r1.requirement_planner.planner_provider_id == "local"
    assert r1.requirement_planner.local_attempts == 2
    assert r1.requirement_planner.gemini_planner is None
    gemini = RuntimeSettings.model_validate(gemini_primary_example(ROOT))
    assert gemini.requirement_planner is not None
    assert gemini.requirement_planner.planner_provider_id == "gemini"
    assert gemini.requirement_planner.gemini_planner is not None
    assert gemini.requirement_planner.gemini_planner.response_format_mode == "prompt_only"
    assert gemini.policy == r1.policy
    assert gemini.requirement_planner.gemini_planner_logical_call_limit == 12
    assert gemini.requirement_planner.local_attempts is None
    local = RuntimeSettings.model_validate(profile("dev.yaml"))
    assert local.requirement_planner is not None
    assert local.requirement_planner.planner_provider_id == "local"
    assert local.requirement_planner.local_attempts == 2
    assert local.requirement_planner.gemini_planner is None
    # The planner role reads as one member on one backend.
    for settings_ in (r1, gemini, local):
        reading = role_readings(settings_)["edit_planner"]
        assert len(reading.members) == 1


def committed_planner_profiles() -> list[Path]:
    paths = [
        *tracked_configs(ROOT, "*.yaml", recursive=False),
        *tracked_configs(ROOT, "*.yaml", subdir="configs/evaluation", recursive=False),
    ]
    found = []
    for path in sorted(set(paths)):
        loaded = yaml.safe_load(path.read_text("utf-8"))
        if isinstance(loaded, dict) and loaded.get("requirement_planner"):
            found.append(path)
    return found


def test_every_committed_planner_profile_binds_its_planner_and_audit_roles() -> None:
    paths = committed_planner_profiles()
    assert paths, "no committed planner profile found"
    for path in paths:
        raw = yaml.safe_load(path.read_text("utf-8"))
        planner = raw["requirement_planner"]
        assert not set(RETIRED_PLANNER_KEYS) & set(planner), path.name
        assert "planner_provider_id" not in planner, path.name
        bindings = raw["vlm_role_backends"]
        assert bindings["edit_planner"] in raw["vlm_backends"], path.name
        assert bindings["audit"] in raw["vlm_backends"], path.name
        assert isinstance(bindings["edit_planner"], str), path.name
        claude = raw.get("claude") or {}
        assert "planner_fallback" not in (claude.get("roles") or {}), path.name
        escalation_roles = (claude.get("escalation") or {}).get("roles") or {}
        assert "planner" not in escalation_roles, path.name


@pytest.mark.parametrize("key", RETIRED_PLANNER_KEYS)
def test_a_retired_planner_chain_key_is_refused(key: str) -> None:
    payload = profile("dev.yaml")
    payload["requirement_planner"][key] = (
        [{"member": "local_vlm", "attempts": 2}] if key == "chain" else {"enabled": False}
    )
    assert "vlm_backend_fallback_refused" in refusal(payload)


def test_a_retired_claude_planner_fallback_or_escalation_role_is_refused() -> None:
    payload = profile("evaluation/r3-gen-8gb.example.yaml")
    RuntimeSettings.model_validate(payload)
    fallback = copy.deepcopy(payload)
    fallback["claude"]["roles"]["planner_fallback"] = {"enabled": False}
    assert refusal(fallback)
    escalation = copy.deepcopy(payload)
    escalation["claude"]["escalation"]["roles"]["planner"] = {"enabled": False}
    assert refusal(escalation)


def test_an_unbound_planner_or_audit_role_is_refused_at_load() -> None:
    for role in ("edit_planner", "audit"):
        payload = profile("dev.yaml")
        del payload["vlm_role_backends"][role]
        message = refusal(payload)
        assert "vlm_role_backend_missing" in message and role in message
    payload = profile("dev.yaml")
    del payload["vlm_role_backends"]
    del payload["vlm_backends"]
    assert "vlm_role_backend_missing" in refusal(payload)


def test_a_planner_role_naming_an_unknown_or_second_backend_is_refused() -> None:
    payload = profile("dev.yaml")
    payload["vlm_role_backends"]["edit_planner"] = "ghost"
    message = refusal(payload)
    assert "vlm_backend_unknown" in message or "vlm_role_backend_missing" in message
    payload = profile("dev.yaml")
    payload["vlm_role_backends"]["edit_planner"] = ["local_vlm", "local_vlm"]
    assert "vlm_backend_fallback_refused" in refusal(payload)
    for retired in ("default", "fallback"):
        payload = profile("dev.yaml")
        payload["vlm_role_backends"][retired] = "local_vlm"
        assert refusal(payload)


def test_the_planner_provider_fields_follow_the_bound_backend() -> None:
    payload = profile("dev.yaml")
    payload["requirement_planner"]["local_attempts"] = None
    assert refusal(payload)
    payload = profile("dev.yaml")
    payload["requirement_planner"]["gemini_planner"] = copy.deepcopy(
        gemini_primary_example(ROOT)["requirement_planner"]["gemini_planner"]
    )
    assert refusal(payload)
    payload = gemini_primary_example(ROOT)
    payload["requirement_planner"]["local_attempts"] = 2
    assert refusal(payload)
    payload = gemini_primary_example(ROOT)
    payload["requirement_planner"]["gemini_planner"] = None
    assert refusal(payload)


def test_the_gemini_planner_picture_bound_is_a_required_profile_value() -> None:
    def load(change: dict[str, Any] | None) -> RuntimeSettings:
        payload = gemini_primary_example(ROOT)
        block = payload["requirement_planner"]["gemini_planner"]
        if change is None:
            del block["image_transfer"]
        else:
            block["image_transfer"] = block["image_transfer"] | change
        return RuntimeSettings.model_validate(payload)

    settings_ = load({"max_edge_px": 777})
    assert settings_.requirement_planner is not None
    assert settings_.requirement_planner.gemini_planner is not None
    assert settings_.requirement_planner.gemini_planner.image_transfer.max_edge_px == 777
    with pytest.raises(ValidationError, match="must declare every setting explicitly"):
        load(None)
    for bad in ({"max_edge_px": 0}, {"min_edge_px": 2048}, {"max_aspect_error": 1.0}):
        with pytest.raises(ValidationError, match="image_transfer"):
            load(bad)


def test_local_attempts_override_and_refusals() -> None:
    payload = profile("dev.yaml")
    payload["requirement_planner"]["local_attempts"] = 1
    loaded = RuntimeSettings.model_validate(payload)
    assert loaded.requirement_planner is not None
    assert loaded.requirement_planner.local_attempts == 1
    for bad in (0, 3, True, "2", None):
        payload = profile("dev.yaml")
        payload["requirement_planner"]["local_attempts"] = bad
        assert refusal(payload), bad
    payload = profile("dev.yaml")
    del payload["requirement_planner"]["local_attempts"]
    assert "every setting explicitly" in refusal(payload)
    payload = profile("dev.yaml")
    payload["requirement_planner"]["max_attempts"] = 1
    assert "max_attempts 1 is below the 2 attempts" in refusal(payload)


def test_a_planner_block_cannot_declare_itself_disabled() -> None:
    # Planning is switched off by omitting the block (null), never by ``enabled: false``.
    payload = profile()
    payload["requirement_planner"]["enabled"] = False
    assert "enabled" in refusal(payload)


def test_a_gemini_planner_needs_the_deployment_cloud_permission() -> None:
    payload = gemini_primary_example(ROOT)
    payload["policy"]["allow_cloud"] = False
    assert "allow_cloud" in refusal(payload)


def test_gemini_planner_overrides_load_and_repair_is_budgeted() -> None:
    payload = with_gemini_planner(profile("dev.yaml"), max_output_tokens=4096)
    loaded = RuntimeSettings.model_validate(payload)
    assert loaded.requirement_planner is not None
    assert loaded.requirement_planner.gemini_planner is not None
    assert loaded.requirement_planner.gemini_planner.max_output_tokens == 4096
    for bad in (-1, 2, True):
        payload = with_gemini_planner(profile("dev.yaml"), repair_attempts=bad)
        assert refusal(payload), bad
    # A Gemini repair counts as an attempt of the one backend (2 > max_attempts 1) and as a
    # reserved logical call of the job budget.
    payload = with_gemini_planner(profile("dev.yaml"), repair_attempts=1)
    payload["requirement_planner"]["max_attempts"] = 1
    assert "max_attempts 1 is below the 2 attempts" in refusal(payload)
    payload = with_gemini_planner(profile("dev.yaml"), repair_attempts=1)
    payload["correction"]["cloud_budget"]["max_planner_logical_calls"] = 1
    assert "max_planner_logical_calls is below the 2 Gemini planner calls" in refusal(payload)


def test_a_claude_planner_is_one_backend_and_needs_its_own_switch() -> None:
    payload = with_claude_planner(profile("dev.yaml"))
    loaded = RuntimeSettings.model_validate(payload)
    assert loaded.requirement_planner is not None
    assert loaded.requirement_planner.planner_provider_id == "claude"
    assert loaded.requirement_planner.local_attempts is None
    off = with_claude_planner(profile("dev.yaml"), repair_attempts=0)
    off["claude"]["roles"]["planner_primary"]["enabled"] = False
    assert refusal(off)
    # The Claude switch on while the edit_planner role names the local backend is refused.
    local_with_switch = with_claude_planner(profile("dev.yaml"), repair_attempts=0)
    local_with_switch["vlm_role_backends"]["edit_planner"] = "local_vlm"
    local_with_switch["requirement_planner"]["planner_provider_id"] = "local"
    local_with_switch["requirement_planner"]["local_attempts"] = 2
    assert "claude.roles.planner_primary.enabled must be on exactly when" in refusal(
        local_with_switch
    )


# --- property: one backend per used role, never a second provider -----------------------------


_PLANNER_ROLES = ("edit_planner", "audit", "edit_verifier", "count", "sam_concept")


def _dev_with_bindings(choice: dict[str, str | None]) -> dict[str, Any]:
    payload = profile("dev.yaml")
    bindings = payload["vlm_role_backends"]
    for role, value in choice.items():
        if value is None:
            bindings.pop(role, None)
        else:
            bindings[role] = value
    return payload


@given(
    st.fixed_dictionaries(
        {role: st.sampled_from(["local_vlm", None, "ghost"]) for role in _PLANNER_ROLES}
    )
)
@settings(max_examples=60, deadline=None)
def test_a_profile_loads_exactly_when_every_used_role_names_one_known_backend(
    choice: dict[str, str | None],
) -> None:
    payload = _dev_with_bindings(choice)
    used = set(role_readings(RuntimeSettings.model_validate(profile("dev.yaml"))))
    expected_ok = all(choice[role] == "local_vlm" for role in _PLANNER_ROLES if role in used)
    try:
        loaded = RuntimeSettings.model_validate(payload)
    except ValidationError as error:
        assert not expected_ok, str(error)
        text = str(error)
        assert "vlm_role_backend_missing" in text or "vlm_backend_unknown" in text
        return
    assert expected_ok
    planner = loaded.requirement_planner
    assert planner is not None
    # One provider family per planner and audit role, equal to the bound backend's provider.
    assert planner.planner_provider_id == "local"
    assert planner.audit_provider_id == "local"
    readings = role_readings(loaded)
    for role in ("edit_planner", "audit"):
        assert len(readings[role].members) == 1


@given(st.sampled_from(["local", "gemini", "claude"]))
@settings(max_examples=10, deadline=None)
def test_the_planner_backend_alone_decides_the_provider_fields(provider: str) -> None:
    base = profile("dev.yaml")
    builders = {
        "local": lambda raw: raw,
        "gemini": lambda raw: with_gemini_planner(raw),
        "claude": lambda raw: with_claude_planner(raw),
    }
    loaded = RuntimeSettings.model_validate(builders[provider](copy.deepcopy(base)))
    planner = loaded.requirement_planner
    assert planner is not None
    assert planner.planner_provider_id == provider
    # Exactly one planner path is active: local attempts, a Gemini block or the Claude switch.
    active = [
        planner.local_attempts is not None,
        planner.gemini_planner is not None,
        loaded.claude is not None
        and loaded.claude.enabled
        and loaded.claude.roles.planner_primary.enabled,
    ]
    assert sum(active) == 1
    assert len(role_readings(loaded)["edit_planner"].members) == 1


@given(
    st.lists(
        st.sampled_from(["chain", "gemini_fallback", "escalation_planner", "planner_fallback"]),
        min_size=1,
        max_size=4,
        unique=True,
    )
)
@settings(max_examples=30, deadline=None)
def test_any_retired_second_provider_switch_is_refused(keys: list[str]) -> None:
    payload = profile("evaluation/r3-gen-8gb.example.yaml")
    planner = payload["requirement_planner"]
    if "chain" in keys:
        planner["chain"] = [{"member": "local_vlm", "attempts": 2}, {"member": "gemini"}]
    if "gemini_fallback" in keys:
        planner["gemini_fallback"] = {"enabled": True}
    if "escalation_planner" in keys:
        payload["claude"]["escalation"]["roles"]["planner"] = {"enabled": True}
    if "planner_fallback" in keys:
        payload["claude"]["roles"]["planner_fallback"] = {"enabled": True}
    with pytest.raises(ValidationError):
        RuntimeSettings.model_validate(payload)


@pytest.mark.asyncio
@given(
    st.lists(
        st.sampled_from(["valid", "unreadable", "refused", "rate_limited", "provider_failure"]),
        min_size=1,
        max_size=4,
    ),
    st.sampled_from([1, 2]),
    st.sampled_from([QWEN, GEMINI]),
)
@settings(max_examples=40, deadline=None)
async def test_a_run_never_reaches_a_second_provider_whatever_the_backend_does(
    replies: list[str], local_attempts: int, kind: PlannerProviderKind
) -> None:
    scripted: list[str | PlannerProviderError] = []
    for reply in replies:
        scripted.append(
            {
                "valid": valid_payload(),
                "unreadable": "not json",
                "refused": readable_refusal(),
                "rate_limited": PlannerProviderError(PlannerAttemptOutcome.RATE_LIMITED),
                "provider_failure": PlannerProviderError(PlannerAttemptOutcome.PROVIDER_FAILURE),
            }[reply]
        )
    primary = ScriptedProvider(kind, scripted + [valid_payload()] * 4)
    result = await service(primary, local_attempts=local_attempts).plan(
        invocation(allow_cloud=True)
    )
    # Every attempt belongs to the one provider; the result never reports a fallback.
    assert {a.provider_id for a in result.ledger.planner_attempts} <= {
        primary.descriptor.provider_id
    }
    assert result.fallback_used is False
    assert len(primary.calls) <= local_attempts


def test_planner_settings_refuse_construction_without_the_provider_id() -> None:
    raw = profile("dev.yaml")["requirement_planner"]
    with pytest.raises(ValidationError):
        RequirementPlannerSettings.model_validate(raw)
