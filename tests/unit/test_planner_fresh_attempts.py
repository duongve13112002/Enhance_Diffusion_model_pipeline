"""Fresh normal calls after an unusable first planner reply (plretry, R-261, Q114 option A).

Capture gen-neg-03-r25: the Haiku planner's only reply failed the v6 role check on a negative
row, the repair is never run for that (the negation guard), and the primary arm has no local
fallback, so the job ended ``planner_identity_missing`` with no image. With
``claude.roles.planner_primary.max_fresh_attempts_after_unusable_reply`` N >= 1 the planner may make
up to N further NORMAL calls (same provider, model, prompt and contract; no repair of a negative
row). Test doubles are labelled; nothing here is live inference.
"""

from __future__ import annotations

import copy
import json
from collections import deque
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
import yaml
from pydantic import ValidationError

from image_correction.claude_requirement_provider import (
    ClaudeRequirementPlannerProvider,
    claude_planner_descriptor,
)
from image_correction.claude_runtime import NamedEditStageClient
from image_correction.claude_settings import ClaudeSettings
from image_correction.config import RuntimeSettings
from image_correction.mixed_span_repair import ledger_planner_identity
from image_correction.requirement_ledger import (
    PlannerAttemptKind,
    PlannerAttemptOutcome,
)
from image_correction.requirement_planner import (
    PlannerProviderCompletion,
    PlannerProviderError,
    PlannerProviderKind,
    PlannerServiceDecision,
    RenderedPlannerPrompt,
    RequirementPlannerService,
)
from image_correction.vast_flow_profile import merge_overlay
from tests.config_factories import make_requirement_planner_service
from tests.unit.claude_fixtures import FakeClient, client, message, profile, settings
from tests.unit.test_planner_v16_role_conflict_repair import (
    PROMPT,
    captured_reply,
    repaired_reply,
)
from tests.unit.test_requirement_planner import ScriptedProvider, invocation

SKIP_CODE = "planner_repair_skipped_undeclared_negative"
KEY = "max_fresh_attempts_after_unusable_reply"


def skipped_reply() -> dict[str, Any]:
    """A role conflict on a negative row: the repair is refused by design, the reply unusable."""

    body = captured_reply()
    body["requirements"][-1]["role"] = "final"
    return body


def plan_args(*, allow_cloud: bool = True) -> Any:
    return invocation(raw=PROMPT, allow_cloud=allow_cloud).model_copy(
        update={"edit_instruction": False}
    )


class LabelledClaudeDouble(ScriptedProvider):
    """Test double with the Claude descriptor; records each call's kind, ordinal and prompt."""

    fresh_attempts = True

    def __init__(self, outputs: list[str | PlannerProviderError]) -> None:
        super().__init__(PlannerProviderKind.LOCAL, outputs)
        self.descriptor = claude_planner_descriptor("claude-haiku-5-5")
        self.outputs = deque(outputs)
        self.ordinals: list[int] = []
        self.prompts: list[RenderedPlannerPrompt] = []

    async def complete(self, **kwargs: Any) -> PlannerProviderCompletion:
        self.ordinals.append(kwargs["prompt"].fresh_ordinal)
        self.prompts.append(kwargs["prompt"])
        return await super().complete(**kwargs)


def service(
    provider: Any, *, fresh: int, repair: int = 1, max_attempts: int | None = None
) -> RequirementPlannerService:
    return make_requirement_planner_service(
        primary=provider,
        wire_revision="v16",
        include_source_image=False,
        local_attempts=1,
        max_attempts=max_attempts if max_attempts is not None else 1 + repair + fresh,
        primary_repair_attempts=repair,
        primary_fresh_attempts=fresh,
        language_fields_mode="required",
        language_fields_max_quote_characters=64,
    )


def text(body: dict[str, Any]) -> str:
    return json.dumps(body)


NORMAL, REPAIR, FRESH = (
    PlannerAttemptKind.NORMAL,
    PlannerAttemptKind.REPAIR,
    PlannerAttemptKind.FRESH,
)


@pytest.mark.asyncio
async def test_zero_fresh_attempts_keep_the_skip_and_the_missing_identity() -> None:
    provider = LabelledClaudeDouble([text(skipped_reply()), text(repaired_reply())])
    result = await service(provider, fresh=0).plan(plan_args())
    assert provider.calls == [NORMAL]
    assert result.decision is PlannerServiceDecision.NEEDS_REVIEW
    assert not result.ledger.requirements
    assert result.ledger.planner_attempts[0].repair_skip_reason == SKIP_CODE
    assert ledger_planner_identity(result.ledger) is None


@pytest.mark.asyncio
async def test_one_fresh_attempt_after_a_skipped_repair_yields_the_ledger() -> None:
    provider = LabelledClaudeDouble([text(skipped_reply()), text(repaired_reply())])
    result = await service(provider, fresh=1).plan(plan_args())
    assert provider.calls == [NORMAL, FRESH]
    assert provider.ordinals == [0, 1]
    assert result.decision is PlannerServiceDecision.COMPLETE, result.ledger.diagnostics
    assert result.ledger.requirements
    kinds = [item.attempt for item in result.ledger.planner_attempts]
    assert kinds == [NORMAL, FRESH]
    # The skip stays on the first attempt, the fresh one is a real success.
    assert result.ledger.planner_attempts[0].repair_skip_reason == SKIP_CODE
    assert result.ledger.planner_attempts[1].outcome is PlannerAttemptOutcome.SUCCEEDED
    assert ledger_planner_identity(result.ledger) == ("claude", "claude-haiku-5-5")
    # Same prompt: the fresh call asks the NORMAL question, byte for byte.
    first, fresh = provider.prompts
    assert (fresh.system_text, fresh.user_text, fresh.sha256) == (
        first.system_text,
        first.user_text,
        first.sha256,
    )
    assert json.loads(fresh.user_text)["attempt"] == "normal"


@pytest.mark.asyncio
async def test_every_attempt_is_recorded_when_all_fresh_attempts_fail() -> None:
    provider = LabelledClaudeDouble([text(skipped_reply()), text(skipped_reply())])
    result = await service(provider, fresh=1).plan(plan_args())
    assert provider.calls == [NORMAL, FRESH]
    assert result.decision is PlannerServiceDecision.NEEDS_REVIEW
    assert not result.ledger.requirements
    assert [item.attempt for item in result.ledger.planner_attempts] == [NORMAL, FRESH]
    outcomes = [item.outcome for item in result.ledger.planner_attempts]
    assert outcomes[0] is outcomes[1]
    assert outcomes[0] in {
        PlannerAttemptOutcome.SCHEMA_FAILURE,
        PlannerAttemptOutcome.RESPONSE_FAILURE,
    }
    assert any(item.code == SKIP_CODE for item in result.ledger.diagnostics)
    assert ledger_planner_identity(result.ledger) is None


@pytest.mark.asyncio
async def test_a_second_fresh_attempt_has_its_own_ordinal_and_may_succeed() -> None:
    provider = LabelledClaudeDouble(
        [text(skipped_reply()), text(skipped_reply()), text(repaired_reply())]
    )
    result = await service(provider, fresh=2).plan(plan_args())
    assert provider.calls == [NORMAL, FRESH, FRESH]
    assert provider.ordinals == [0, 1, 2]
    assert result.decision is PlannerServiceDecision.COMPLETE
    assert [item.attempt for item in result.ledger.planner_attempts] == [NORMAL, FRESH, FRESH]


@pytest.mark.asyncio
async def test_the_configured_count_is_never_exceeded() -> None:
    provider = LabelledClaudeDouble([text(skipped_reply())] * 5)
    result = await service(provider, fresh=2).plan(plan_args())
    assert provider.calls == [NORMAL, FRESH, FRESH]
    assert result.decision is PlannerServiceDecision.NEEDS_REVIEW
    assert len(result.ledger.planner_attempts) == 3


@pytest.mark.asyncio
async def test_a_usable_first_reply_never_triggers_a_fresh_attempt() -> None:
    provider = LabelledClaudeDouble([text(repaired_reply())])
    result = await service(provider, fresh=2).plan(plan_args())
    assert provider.calls == [NORMAL]
    assert result.decision is PlannerServiceDecision.COMPLETE


@pytest.mark.asyncio
async def test_a_repairable_failure_uses_the_repair_not_a_fresh_attempt() -> None:
    provider = LabelledClaudeDouble([text(captured_reply()), text(repaired_reply())])
    result = await service(provider, fresh=1).plan(plan_args())
    assert provider.calls == [NORMAL, REPAIR]
    assert result.decision is PlannerServiceDecision.COMPLETE, result.ledger.diagnostics


@pytest.mark.asyncio
async def test_a_failed_repair_is_followed_by_a_fresh_attempt_and_no_second_repair() -> None:
    provider = LabelledClaudeDouble(
        [text(captured_reply()), "not json at all", text(repaired_reply())]
    )
    result = await service(provider, fresh=1).plan(plan_args())
    assert provider.calls == [NORMAL, REPAIR, FRESH]
    assert result.decision is PlannerServiceDecision.COMPLETE, result.ledger.diagnostics
    assert [item.attempt for item in result.ledger.planner_attempts] == [NORMAL, REPAIR, FRESH]


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "outcome",
    [
        PlannerAttemptOutcome.PROVIDER_FAILURE,
        PlannerAttemptOutcome.RATE_LIMITED,
        PlannerAttemptOutcome.DEADLINE_EXCEEDED,
    ],
)
async def test_a_refused_or_failed_call_ends_the_sequence(outcome: PlannerAttemptOutcome) -> None:
    provider = LabelledClaudeDouble(
        [
            text(skipped_reply()),
            PlannerProviderError(outcome, request_sent=False),
            text(repaired_reply()),
        ]
    )
    result = await service(provider, fresh=2).plan(plan_args())
    # The refused call is recorded and counted; the next one is never asked.
    assert provider.calls == [NORMAL, FRESH]
    assert result.decision is PlannerServiceDecision.NEEDS_REVIEW
    first, last = (item.outcome for item in result.ledger.planner_attempts)
    assert first in {PlannerAttemptOutcome.SCHEMA_FAILURE, PlannerAttemptOutcome.RESPONSE_FAILURE}
    assert last is outcome


@pytest.mark.asyncio
async def test_a_first_call_that_is_not_an_unusable_reply_gets_no_fresh_attempt() -> None:
    provider = LabelledClaudeDouble([PlannerProviderError(PlannerAttemptOutcome.PROVIDER_FAILURE)])
    result = await service(provider, fresh=2).plan(plan_args())
    assert provider.calls == [NORMAL]
    assert result.decision is PlannerServiceDecision.NEEDS_REVIEW


def test_the_attempt_cap_must_hold_the_normal_call_its_repair_and_its_fresh_calls() -> None:
    provider = LabelledClaudeDouble([])
    with pytest.raises(ValueError, match="attempt cap is below"):
        service(provider, fresh=2, repair=1, max_attempts=3)
    assert service(provider, fresh=2, repair=1, max_attempts=4).max_attempts == 4


@pytest.mark.parametrize("bad", [-1, True, 1.0, "1", None])
def test_a_malformed_fresh_count_is_refused(bad: Any) -> None:
    with pytest.raises(ValueError, match="non-negative integer"):
        service(LabelledClaudeDouble([]), fresh=bad, max_attempts=4)


def test_fresh_attempts_are_refused_where_nothing_would_run_them() -> None:
    local = ScriptedProvider(PlannerProviderKind.LOCAL, [])
    with pytest.raises(ValueError, match="need a cloud primary"):
        service(local, fresh=1, repair=0, max_attempts=2)
    cloud_first = ScriptedProvider(PlannerProviderKind.GEMINI, [])
    cloud_first.fresh_attempts = True  # type: ignore[attr-defined]
    with pytest.raises(ValueError, match="need a cloud primary"):
        service(cloud_first, fresh=1, max_attempts=3)
    unnamed = LabelledClaudeDouble([])
    unnamed.fresh_attempts = False
    with pytest.raises(ValueError, match="need a cloud primary"):
        service(unnamed, fresh=1, max_attempts=3)


class _Replies(FakeClient):
    """Labelled transport double: each ``create`` answers the next scripted reply."""

    def __init__(self, *replies: dict[str, Any]) -> None:
        super().__init__()
        self._replies = iter(replies)

    async def create(self, **kwargs: Any) -> Any:
        self.reply = message(json.dumps(next(self._replies)))
        return await super().create(**kwargs)


def real_provider_service(
    project_tmp: Path, fake: FakeClient, *, fresh: int, planner_limit: int | None = None
) -> tuple[RequirementPlannerService, Any]:
    raw = profile()
    raw["roles"]["planner_primary"].update(repair_attempts=1, **{KEY: fresh})
    if planner_limit is not None:
        raw["ledger"]["role_limits"]["planner"] = planner_limit
    transport, store, _ = client(
        project_tmp,
        fake=fake,
        configured=ClaudeSettings.model_validate(raw),
    )
    return (
        service(ClaudeRequirementPlannerProvider(transport), fresh=fresh),
        store,
    )


@pytest.mark.asyncio
async def test_the_claude_provider_names_each_fresh_call_apart_and_counts_it(
    project_tmp: Path,
) -> None:
    fake = _Replies(skipped_reply(), skipped_reply(), repaired_reply())
    planner, store = real_provider_service(project_tmp, fake, fresh=2)
    result = await planner.plan(plan_args())
    assert result.decision is PlannerServiceDecision.COMPLETE, result.ledger.diagnostics
    assert len(fake.calls) == 3
    # Three distinct paid reservations in the one ledger: normal, fresh1, fresh2.
    assert store.counts()["consumed_or_held"] == 3
    assert [item.attempt for item in result.ledger.planner_attempts] == [NORMAL, FRESH, FRESH]


@pytest.mark.asyncio
async def test_an_exhausted_planner_window_refuses_the_extra_call_and_never_exceeds_it(
    project_tmp: Path,
) -> None:
    fake = _Replies(skipped_reply(), repaired_reply())
    planner, store = real_provider_service(project_tmp, fake, fresh=1, planner_limit=1)
    result = await planner.plan(plan_args())
    assert len(fake.calls) == 1
    assert store.counts()["consumed_or_held"] == 1
    assert result.decision is PlannerServiceDecision.NEEDS_REVIEW
    kinds = [item.attempt for item in result.ledger.planner_attempts]
    outcomes = [item.outcome for item in result.ledger.planner_attempts]
    assert kinds == [NORMAL, FRESH]
    assert outcomes == [PlannerAttemptOutcome.RESPONSE_FAILURE, PlannerAttemptOutcome.RATE_LIMITED]


@pytest.mark.asyncio
async def test_the_claude_provider_offers_fresh_only_when_the_profile_grants_it(
    project_tmp: Path,
) -> None:
    fake = _Replies(skipped_reply(), repaired_reply())
    raw = profile()
    raw["roles"]["planner_primary"].update(repair_attempts=1, **{KEY: 0})
    transport, _, _ = client(project_tmp, fake=fake, configured=ClaudeSettings.model_validate(raw))
    provider = ClaudeRequirementPlannerProvider(transport)
    # A service built for fresh calls over a profile that grants none: the call is refused
    # before any request is sent, and the sequence ends there.
    result = await service(provider, fresh=1).plan(plan_args())
    assert len(fake.calls) == 1
    assert result.decision is PlannerServiceDecision.NEEDS_REVIEW
    assert [item.outcome for item in result.ledger.planner_attempts][-1] is (
        PlannerAttemptOutcome.PROVIDER_FAILURE
    )


def test_the_job_call_budget_counts_the_fresh_calls() -> None:
    raw = profile()
    raw["roles"]["planner_primary"].update(repair_attempts=1, **{KEY: 2})
    configured = ClaudeSettings.model_validate(raw)
    assert configured.roles.planner_primary.calls_per_job == 4
    assert (
        settings().roles.planner_primary.calls_per_job
        == 1 + settings().roles.planner_primary.repair_attempts
    )


@pytest.mark.asyncio
async def test_the_ledger_refuses_a_fresh_attempt_that_follows_no_normal_attempt() -> None:
    provider = LabelledClaudeDouble([text(skipped_reply()), text(repaired_reply())])
    result = await service(provider, fresh=1).plan(plan_args())
    normal, fresh = result.ledger.planner_attempts
    assert (normal.attempt, fresh.attempt) == (NORMAL, FRESH)
    with pytest.raises(ValidationError, match="follows a normal attempt"):
        result.ledger.model_copy(update={"planner_attempts": (fresh,)}).model_validate(
            result.ledger.model_copy(update={"planner_attempts": (fresh,)}).model_dump(mode="json")
        )
    # Repeated fresh attempts of one provider are allowed (the uniqueness rule exempts them).
    assert fresh.model_copy() == fresh


ROOT = Path(__file__).resolve().parents[2]
PROFILES = (
    "configs/evaluation/r3-gen-8gb.example.yaml",
    "configs/overlays/demo-8gb-generation-flow.yaml",
    "configs/overlays/c11-haiku-laptop-gen.example.yaml",
)


def haiku_profile() -> dict[str, Any]:
    """The Haiku primary laptop composition: a Claude-only planner chain (max_attempts 4)."""

    document: dict[str, Any] = {}
    for position, name in enumerate(PROFILES):
        loaded = yaml.safe_load((ROOT / name).read_text(encoding="utf-8"))
        if position == 0:
            document = loaded
        else:
            merge_overlay(document, copy.deepcopy(loaded))
    return document


def load_with(fresh: Any, max_attempts: int | None = None) -> RuntimeSettings:
    document = haiku_profile()
    document["claude"]["roles"]["planner_primary"][KEY] = fresh
    if max_attempts is not None:
        document["requirement_planner"]["max_attempts"] = max_attempts
    return RuntimeSettings.model_validate(document)


def test_the_committed_haiku_profile_grants_no_fresh_attempt_and_overrides_load() -> None:
    assert haiku_profile()["claude"]["roles"]["planner_primary"][KEY] == 0
    assert load_with(0).claude is not None
    loaded = load_with(1)
    assert loaded.claude is not None
    assert loaded.claude.roles.planner_primary.calls_per_job == 3


PLANNER_OFF_PROFILES = (
    "configs/linux-h200.yaml",
    "configs/dev.yaml",
    "configs/claude-vlm.example.yaml",
    "configs/evaluation/r3-gen-8gb.example.yaml",
    "configs/evaluation/r3-gen-8gb-correction.example.yaml",
)


@pytest.mark.parametrize("name", PLANNER_OFF_PROFILES)
def test_a_committed_profile_with_the_planner_off_keeps_zero_and_refuses_a_fresh_call(
    name: str,
) -> None:
    # Audit row 28: decision 941's value 1 belongs to a profile whose Claude primary planner runs.
    # The L40S profile and the base profiles keep it off, so 0 is the only loadable value; a
    # composition that turns the planner on (a Haiku overlay) sets 1 beside it.
    claude = yaml.safe_load((ROOT / name).read_text(encoding="utf-8"))["claude"]
    primary = claude["roles"]["planner_primary"]
    assert primary["enabled"] is False and primary[KEY] == 0
    assert (
        ClaudeSettings.model_validate(copy.deepcopy(claude)).roles.planner_primary.enabled is False
    )
    claude["roles"]["planner_primary"][KEY] = 1
    with pytest.raises(ValidationError, match="fresh attempts need the primary planner role"):
        ClaudeSettings.model_validate(claude)


@pytest.mark.parametrize(
    "name",
    (
        "configs/evaluation/r3-gen-8gb.example.yaml",
        "configs/evaluation/r3-gen-8gb-correction.example.yaml",
    ),
)
def test_turning_the_planner_on_beside_value_one_loads_from_the_committed_profile(
    name: str,
) -> None:
    claude = yaml.safe_load((ROOT / name).read_text(encoding="utf-8"))["claude"]
    # Decision 1011: the committed profile keeps Claude off; a Claude role needs claude.enabled.
    claude["enabled"] = True
    claude["roles"]["planner_primary"].update(enabled=True, **{KEY: 1})
    loaded = ClaudeSettings.model_validate(claude)
    assert loaded.roles.planner_primary.calls_per_job == 2


def test_the_profile_refuses_fresh_calls_the_planner_chain_cannot_hold() -> None:
    # 1 normal + 1 repair + 3 fresh = 5 calls against max_attempts 4: a member would be unreachable.
    with pytest.raises(ValidationError, match="max_attempts 4 is below the 5 attempts"):
        load_with(3)
    with pytest.raises(ValidationError, match="is below the 3 attempts"):
        load_with(1, max_attempts=2)
    assert load_with(1, max_attempts=3).claude is not None


@pytest.mark.parametrize("bad", [-1, True, 1.5, "1", None])
def test_the_profile_refuses_a_malformed_fresh_count(bad: Any) -> None:
    with pytest.raises(ValidationError):
        load_with(bad)


def test_the_profile_refuses_a_missing_fresh_count() -> None:
    document = haiku_profile()
    del document["claude"]["roles"]["planner_primary"][KEY]
    with pytest.raises(ValidationError, match="declare every setting"):
        RuntimeSettings.model_validate(document)


class _NamedEditClient(NamedEditStageClient):
    """Labelled double of the named-edit transport: only the settings the provider reads."""

    def __init__(self, configured: ClaudeSettings) -> None:
        self._configured = configured

    @property
    def settings(self) -> ClaudeSettings:  # type: ignore[override]
        return self._configured


@pytest.mark.asyncio
async def test_a_named_edit_slot_is_never_offered_a_fresh_call(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    raw = profile()
    raw["roles"]["planner_primary"].update(repair_attempts=1, **{KEY: 1})
    configured = ClaudeSettings.model_validate(raw)
    args = plan_args().model_copy(
        update={"edit_instruction": True, "escalation_job_id": "job-1", "enhanced_prompt": None}
    )
    assert args.source_image is not None
    source = SimpleNamespace(
        owner="job-1",
        job=SimpleNamespace(
            prompt_sha256=args.original_prompt.sha256, source_sha256=args.source_image.sha256
        ),
    )
    monkeypatch.setattr(
        "image_correction.named_edit_verification.current_edit_source", lambda: source
    )
    provider = ClaudeRequirementPlannerProvider(_NamedEditClient(configured))
    # The refusal comes before the prompt is read, so only its ordinal is given.
    prompt: Any = SimpleNamespace(fresh_ordinal=1)
    with pytest.raises(PlannerProviderError) as caught:
        await provider.complete(invocation=args, prompt=prompt, attempt=FRESH)
    assert caught.value.request_sent is False
    assert caught.value.pre_dispatch is not None
    assert caught.value.pre_dispatch.refusal_code == "named_edit_call_refused"
