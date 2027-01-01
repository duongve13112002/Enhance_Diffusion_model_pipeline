"""Every audit-dependent feature with a Claude and a Gemini audit (decision 555; R-261, R-236).

Labelled doubles only (see ``audit_provider_rig``): the scripted SDK of each provider, a real
``QwenAuditService`` over the real cloud adapter and real ledger files below the test's project
directory. Each feature runs once per provider. The assertions are the same for both: the feature
behaves as it does on the local audit, every counted call is one ledger row, and the receipt that
binds the calls verifies through the one shared check.

Features: placement planning, the editor-placed ADD, automatic count removal, the placement
re-plan of a fallback route and the hinted region re-plan.
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest

from image_correction import audit_service
from image_correction.audit_plan import RegionKind
from image_correction.audit_receipt import ConfiguredAuditIdentity, verify_audit_receipt
from image_correction.audit_service import (
    AuditExecution,
    AuditExecutionError,
    AuditInvocation,
    execution_audit_receipt,
)
from image_correction.observation_audit import EditProposal
from image_correction.paths import ProjectPaths
from image_correction.region_replan import RegionHint
from image_correction.safe_artifact_io import NoClobberPublishUnsupportedError
from tests.support.count_model_context import explicit_count_models  # noqa: F401
from tests.support.network_guard import no_network  # noqa: F401
from tests.unit.audit_provider_rig import (
    PROVIDERS,
    CloudAudit,
    audit_ledger_row_count,
    cloud_audit,
    cloud_invocation,
)
from tests.unit.test_auto_reference_synthesis import CAT_ID, LEDGER, UNCHANGED, _decide, _keyword
from tests.unit.test_count_removal import (
    COUNT_REGION,
    T1_PROMPT,
    _audit_calls,
    count_plan,
    t1_ledger,
    task_for,
)
from tests.unit.test_count_removal import LIMITS as COUNT_LIMITS
from tests.unit.test_count_removal import reply as selection_reply
from tests.unit.test_missing_object_placement import (
    CAT_PROMPT,
    _scripted_cat_calls,
    approved,
    cat_case,
    cat_ledger,
    cat_reply,
    reviewed,
)
from tests.unit.test_missing_object_placement import LIMITS as PLACEMENT_LIMITS

pytestmark = [
    pytest.mark.usefixtures("no_network"),
    pytest.mark.usefixtures("explicit_count_models"),
]


def _with(
    invoked: AuditInvocation, *, prompt: str, ledger: Any, policy: Any, name: str | None = None
) -> AuditInvocation:
    request = invoked.request.model_copy(
        update={
            "original_prompt": prompt,
            "policy": policy.model_copy(update={"allow_cloud": True}),
        }
    )
    return replace(invoked, request=request, trusted_requirement_ledger=ledger)


def cat_invocation(root: Path, policy: Any) -> AuditInvocation:
    return _with(
        cloud_invocation(root), prompt=CAT_PROMPT, ledger=cat_ledger(tagged=True), policy=policy
    )


def cup_invocation(root: Path) -> AuditInvocation:
    return _with(
        cloud_invocation(root),
        prompt=T1_PROMPT,
        ledger=t1_ledger(),
        policy=approved(max_extra_vlm_calls=1),
    )


def build(
    provider: str,
    root: Path,
    invoked: AuditInvocation,
    replies: list[str],
    **kwargs: Any,
) -> CloudAudit:
    return cloud_audit(provider, root, replies, "observation_first_v1", invoked, **kwargs)


def identity(audit: CloudAudit) -> ConfiguredAuditIdentity:
    return ConfiguredAuditIdentity(
        audit.provider_id, f"{audit.provider_id}_live", audit.model_id, 1_048_576
    )


def verify(
    audit: CloudAudit, invoked: AuditInvocation, execution: AuditExecution, **where: Any
) -> Any:
    receipt = execution_audit_receipt(execution)
    assert receipt is not None and execution.qwen_live_receipt is None
    return verify_audit_receipt(
        ProjectPaths(audit.root),
        receipt,
        invoked.request.output_dir,
        expected=identity(audit),
        **where,
    )


@pytest.mark.parametrize("provider", PROVIDERS)
@pytest.mark.parametrize("operation", ["audit", "full_plan", "region", "route", "count"])
def test_preflight_detects_unavailable_no_clobber_publication(
    provider: str, operation: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    invoked = (
        cup_invocation(tmp_path)
        if operation == "count"
        else cat_invocation(tmp_path, reviewed(max_extra_vlm_calls=1))
    )
    run_directory = tmp_path / "runs" / "publication-probe"
    invoked = replace(
        invoked,
        request=invoked.request.model_copy(
            update={"output_dir": (run_directory / "nested").relative_to(tmp_path).as_posix()}
        ),
    )
    protocol = "full_audit_plan_v06" if operation == "full_plan" else "observation_first_v1"
    audit = cloud_audit(
        provider,
        tmp_path,
        ["{}"],
        protocol,
        invoked,
        placement=PLACEMENT_LIMITS if operation == "route" else None,
        count_removal=COUNT_LIMITS if operation == "count" else None,
    )
    service = audit.service
    attempts: list[tuple[Path, Path]] = []

    def unavailable(partial: Path, target: Path) -> bool:
        assert partial.read_bytes()
        attempts.append((partial, target))
        raise NoClobberPublishUnsupportedError("publication unavailable on this filesystem double")

    def unexpected_client() -> Any:
        pytest.fail("audit opened its credential-loading client before checking publication")

    monkeypatch.setattr(audit_service, "publish_no_clobber", unavailable)
    monkeypatch.setattr(service, "_client_context", unexpected_client)
    verdicts, proposals = _cat_readings()
    with pytest.raises(AuditExecutionError) as refused:
        if operation == "region":
            service.replan_region(
                invoked,
                verdicts=verdicts,
                hint=RegionHint(box_percent_xyxy=(10, 20, 60, 70), avoid_targets=()),
                attempt=1,
                timeout_seconds=30.0,
            )
        elif operation == "route":
            service.replan_placement(
                invoked,
                verdicts=verdicts,
                proposals=proposals,
                route_index=1,
                budget_seconds=40.0,
                extra_call_budget=1,
            )
        elif operation == "count":
            service.select_count_removal(
                invoked, task_for(count_plan(t1_ledger(), T1_PROMPT)), deadline_seconds=40.0
            )
        else:
            service.audit(invoked)

    assert refused.value.code == "raw-response-path-unavailable"
    ((partial, target),) = attempts
    assert partial.parent == target.parent
    assert not run_directory.exists()
    assert audit.sdk_calls() == [] and audit.ledger_rows() == []


@pytest.mark.parametrize("provider", PROVIDERS)
@pytest.mark.parametrize("allowance", [2, 3])
def test_placement_planning_spends_one_counted_call_and_binds_it(
    provider: str, tmp_path: Path, allowance: int
) -> None:
    from image_correction.claude_settings import ClaudeSettings
    from tests.unit.claude_fixtures import profile

    # Exercise the ledger even when given the allowance an older full profile could admit.
    limits: dict[str, Any]
    if provider == "claude":
        raw = profile()
        raw["ledger"]["role_limits"]["audit"] = allowance
        limits = {"configured": ClaudeSettings.model_validate(raw)}
    else:
        limits = {"stage_limit": allowance}
    invoked = cat_invocation(tmp_path, reviewed(max_extra_vlm_calls=1))
    audit = build(
        provider,
        tmp_path,
        invoked,
        [*_scripted_cat_calls(), json.dumps(cat_reply())],
        placement=PLACEMENT_LIMITS,
        **limits,
    )

    if allowance == 2:
        with pytest.raises(AuditExecutionError) as refused:
            audit.service.audit(invoked)
        assert refused.value.code == "audit_budget_exhausted"
        assert audit_ledger_row_count(audit) == len(audit.sdk_calls()) == 2
        return

    execution = audit.service.audit(invoked)

    # The accepted reply is a frozen, non-executable proposal exactly as on the local audit.
    assert execution.placement_proposal is not None
    assert execution.plan.recommendation.value == "review"
    assert len(execution.raw_response_artifacts) == 3
    assert audit_ledger_row_count(audit) == 3 and len(audit.sdk_calls()) == 3
    view = verify(audit, invoked, execution)
    assert view.stages == ("observations", "edit_proposals", "placement")
    assert execution.answerers == (audit.model_id,)


@pytest.mark.parametrize("provider", PROVIDERS)
def test_an_approved_scope_spends_no_placement_call(provider: str, tmp_path: Path) -> None:
    invoked = cat_invocation(tmp_path, approved(max_extra_vlm_calls=1))
    audit = build(provider, tmp_path, invoked, _scripted_cat_calls(), placement=PLACEMENT_LIMITS)

    execution = audit.service.audit(invoked)

    assert execution.placement_proposal is None
    assert audit_ledger_row_count(audit) == 2
    assert verify(audit, invoked, execution).stages == ("observations", "edit_proposals")


@pytest.mark.parametrize("provider", PROVIDERS)
def test_a_placement_reply_the_validator_refuses_is_not_repaired_or_trusted(
    provider: str, tmp_path: Path
) -> None:
    broken = cat_reply()
    del broken["scene_objects"]
    invoked = cat_invocation(tmp_path, reviewed(max_extra_vlm_calls=1))
    audit = build(
        provider,
        tmp_path,
        invoked,
        [*_scripted_cat_calls(), json.dumps(broken)],
        placement=PLACEMENT_LIMITS,
    )

    execution = audit.service.audit(invoked)

    # A cloud audit makes exactly one counted call per stage, so the slip is not repaired: the
    # placement is refused by name and no proposal exists.
    assert execution.placement_proposal is None
    assert audit_ledger_row_count(audit) == 3
    assert execution.review_reason_codes


@pytest.mark.parametrize("provider", PROVIDERS)
def test_editor_placed_add_plans_a_mask_free_region_without_a_placement_call(
    provider: str, tmp_path: Path
) -> None:
    invoked = cat_invocation(tmp_path, approved(max_extra_vlm_calls=1))
    audit = build(provider, tmp_path, invoked, _scripted_cat_calls(), editor_placed=True)

    execution = audit.service.audit(invoked)

    assert execution.plan.schema_version == "0.6"
    assert [region.kind for region in execution.plan.regions] == [RegionKind.EDITOR_PLACED]
    assert [edit.operation.value for edit in execution.plan.edits] == ["add"]
    assert audit_ledger_row_count(audit) == 2
    assert verify(audit, invoked, execution).stages == ("observations", "edit_proposals")


@pytest.mark.parametrize("provider", PROVIDERS)
def test_automatic_count_removal_offers_remove_count_and_picks_the_instance(
    provider: str, tmp_path: Path
) -> None:
    invoked = cup_invocation(tmp_path)
    audit = build(
        provider,
        tmp_path,
        invoked,
        [*_audit_calls(), json.dumps(selection_reply(3, ("c3",)))],
        count_removal=COUNT_LIMITS,
    )

    execution = audit.service.audit(invoked)

    region = next(item for item in execution.plan.regions if item.id == COUNT_REGION)
    assert (region.selection.value, region.selection_count) == ("count", 1)
    assert execution.plan.schema_version == "0.7"
    assert audit_ledger_row_count(audit) == 2  # no placement call rides with a counted removal
    verify(audit, invoked, execution)

    task = task_for(count_plan(t1_ledger(), T1_PROMPT))
    outcome, digest = audit.service.select_count_removal(invoked, task, deadline_seconds=40.0)

    assert outcome.selected_candidate_ids == ("cand-03",) and digest is not None
    assert audit_ledger_row_count(audit) == 3
    stored = list(
        (tmp_path / "runs" / invoked.request.request_id / "vlm").glob("count-removal-*/*")
    )
    assert len(stored) == 1
    assert hashlib.sha256(stored[0].read_bytes()).hexdigest() == digest


@pytest.mark.parametrize("provider", PROVIDERS)
def test_a_count_selection_the_parser_refuses_is_one_billed_call_and_a_named_refusal(
    provider: str, tmp_path: Path
) -> None:
    invoked = cup_invocation(tmp_path)
    audit = build(
        provider,
        tmp_path,
        invoked,
        [json.dumps({"visible_count": 3})],
        count_removal=COUNT_LIMITS,
    )

    outcome, digest = audit.service.select_count_removal(
        invoked, task_for(count_plan(t1_ledger(), T1_PROMPT)), deadline_seconds=40.0
    )

    assert (outcome.refusal, digest) == ("count_removal_reply_invalid", None)
    assert audit_ledger_row_count(audit) == 1 and len(audit.sdk_calls()) == 1


@pytest.mark.parametrize("provider", PROVIDERS)
def test_a_count_selection_past_the_deadline_spends_nothing(provider: str, tmp_path: Path) -> None:
    invoked = cup_invocation(tmp_path)
    audit = build(provider, tmp_path, invoked, ["{}"], count_removal=COUNT_LIMITS)

    outcome, digest = audit.service.select_count_removal(
        invoked, task_for(count_plan(t1_ledger(), T1_PROMPT)), deadline_seconds=0.0
    )

    assert (outcome.refusal, digest) == ("count_removal_deadline_exceeded", None)
    assert audit.ledger_rows() == [] and not audit.sdk_calls()


def _cat_readings() -> tuple[Any, dict[int, EditProposal]]:
    _ledger, observed, proposals = cat_case()
    return observed, proposals


class _AdvancingClock:
    """Labelled stand-in for ``time.monotonic``: every reading is a little later than the last.

    A real Linux clock has nanosecond resolution, so ``elapsed`` is never zero; the 15.6 ms tick
    of a Windows clock often reads zero. Pinning an advancing clock makes the budget-edge tests
    behave the same on both (R3-CI-FIX11: the original budget equalled the worst case exactly).
    """

    def __init__(self) -> None:
        self.now = 1_000.0

    def monotonic(self) -> float:
        self.now += 0.001
        return self.now


@pytest.fixture
def advancing_clock(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(audit_service, "time", _AdvancingClock())


def _placement_worst_case(extra_call_budget: int) -> float:
    """Worst case of one placement call: the call and its repairs at the full timeout."""

    repairs = min(PLACEMENT_LIMITS.max_schema_repairs, extra_call_budget)
    return (1 + repairs) * PLACEMENT_LIMITS.request_timeout_seconds


@pytest.mark.usefixtures("advancing_clock")
@pytest.mark.parametrize("provider", PROVIDERS)
def test_a_replan_budget_equal_to_the_worst_case_is_refused_and_spends_nothing(
    provider: str, tmp_path: Path
) -> None:
    # The runtime rule is strict: the worst case must fit after the time already spent.
    invoked = cat_invocation(tmp_path, reviewed(max_extra_vlm_calls=1))
    audit = build(provider, tmp_path, invoked, _scripted_cat_calls(), placement=PLACEMENT_LIMITS)
    audit.service.audit(invoked)
    observed, proposals = _cat_readings()
    spent = audit_ledger_row_count(audit)

    with pytest.raises(AuditExecutionError) as refused:
        audit.service.replan_placement(
            invoked,
            verdicts=observed,
            proposals=proposals,
            route_index=1,
            budget_seconds=_placement_worst_case(1),
            extra_call_budget=1,
        )

    assert refused.value.code == "placement-replan-deadline-exceeded"
    assert audit_ledger_row_count(audit) == spent


@pytest.mark.usefixtures("advancing_clock")
@pytest.mark.parametrize("provider", PROVIDERS)
def test_a_placement_replan_spends_fresh_calls_and_binds_its_route_receipt(
    provider: str, tmp_path: Path
) -> None:
    invoked = cat_invocation(tmp_path, reviewed(max_extra_vlm_calls=1))
    audit = build(
        provider,
        tmp_path,
        invoked,
        [*_scripted_cat_calls(), json.dumps(cat_reply()), json.dumps(cat_reply())],
        placement=PLACEMENT_LIMITS,
    )
    audit.service.audit(invoked)
    observed, proposals = _cat_readings()

    result = audit.service.replan_placement(
        invoked,
        verdicts=observed,
        proposals=proposals,
        route_index=1,
        budget_seconds=_placement_worst_case(1) + 30.0,  # headroom: the worst case fits
        extra_call_budget=1,
    )

    assert result.placement_proposal is not None
    assert audit_ledger_row_count(audit) == 4  # three first-plan calls, one fresh placement
    view = verify(audit, invoked, result, replan_route=1)
    assert view.stages == ("placement",)
    assert "replan-01" in view.artifacts[0][0]


@pytest.mark.parametrize("provider", PROVIDERS)
def test_a_placement_replan_without_budget_spends_nothing(provider: str, tmp_path: Path) -> None:
    invoked = cat_invocation(tmp_path, reviewed(max_extra_vlm_calls=1))
    audit = build(
        provider, tmp_path, invoked, [json.dumps(cat_reply())], placement=PLACEMENT_LIMITS
    )
    observed, proposals = _cat_readings()

    with pytest.raises(AuditExecutionError) as refused:
        audit.service.replan_placement(
            invoked,
            verdicts=observed,
            proposals=proposals,
            route_index=1,
            budget_seconds=0.001,
            extra_call_budget=1,
        )

    assert refused.value.code == "placement-replan-deadline-exceeded"
    assert audit.ledger_rows() == []


def _auto_reference_placement(
    audit: CloudAudit,
    invoked: AuditInvocation,
    provider: str,
    *,
    max_extra_calls: int = 0,
    allow_cloud: bool | None = True,
) -> Any:
    """Absent-object ADD synthesis whose one placement call is the provider's audit client.

    ``allow_cloud`` is the request policy's permission the stage hands the transport; ``None``
    leaves the context variable unset, as a caller that never told the transport would.
    """

    from image_correction.audit_plan import EditOperationKind
    from image_correction.auto_reference_synthesis import (
        PLACEMENT_ALLOW_CLOUD,
        PLACEMENT_ORIGINAL_PROMPT_SHA256,
        PlacementSupport,
        SynthesisSettings,
        qwen_placement_transport,
    )
    from image_correction.vlm_prompts import VlmPromptRenderer
    from tests.unit.audit_provider_rig import ROOT, prompt_digest

    support = PlacementSupport(
        limits=PLACEMENT_LIMITS,
        transport=qwen_placement_transport(
            audit.client_context, VlmPromptRenderer(ROOT), provider_id=provider
        ),
        source=invoked.source_image,
        original_prompt=CAT_PROMPT,
        owner_run_id=f"{invoked.request.request_id}.auto-reference-placement",
        max_extra_calls=max_extra_calls,
        writer_provider_id=provider,
    )
    token = PLACEMENT_ORIGINAL_PROMPT_SHA256.set(prompt_digest(invoked))
    cloud_token = PLACEMENT_ALLOW_CLOUD.set(allow_cloud) if allow_cloud is not None else None
    try:
        return _decide(
            [_keyword("K1", CAT_ID, "absent", query="cat")],
            settings=SynthesisSettings("on_vlm_mismatch", False, EditOperationKind.REPLACE, True),
            placement=support,
        )
    finally:
        if cloud_token is not None:
            PLACEMENT_ALLOW_CLOUD.reset(cloud_token)
        PLACEMENT_ORIGINAL_PROMPT_SHA256.reset(token)


@pytest.mark.parametrize("provider", PROVIDERS)
def test_auto_reference_placement_is_one_counted_provider_call_with_a_v2_receipt(
    provider: str, tmp_path: Path
) -> None:
    from image_correction.audit_receipt import (
        AuditExecutionReceiptV2,
        audit_receipt_view,
        parse_audit_receipt,
        stored_reply_locator,
    )
    from image_correction.auto_reference_stage import (
        _cloud_placement_calls,
        _cloud_placement_receipt,
    )

    invoked = cat_invocation(tmp_path, reviewed(max_extra_vlm_calls=0))
    audit = build(provider, tmp_path, invoked, [json.dumps(cat_reply(object="a cat"))])

    result = _auto_reference_placement(audit, invoked, provider)

    assert result.placement_proposal is not None and len(result.placement_replies) == 1
    reply = result.placement_replies[0]
    assert reply.provider_id == provider and reply.model == audit.model_id
    assert audit_ledger_row_count(audit) == 1 and len(audit.sdk_calls()) == 1
    assert result.placement_prompt is not None
    receipt = _cloud_placement_receipt(
        request=invoked.request,
        ledger=LEDGER,
        plan=UNCHANGED,
        provider=provider,
        calls=_cloud_placement_calls(result.placement_replies, result.placement_prompt),
    )
    assert isinstance(receipt, AuditExecutionReceiptV2)
    assert (receipt.provider_id, receipt.model_id) == (provider, audit.model_id)
    (call,) = receipt.calls
    assert (call.stage, call.response_sha256) == ("placement", reply.sha256)
    assert call.call_id_sha256 == reply.call_id_sha256
    assert call.request_sha256 == reply.request_sha256
    view = audit_receipt_view(receipt)
    assert view.picture_evidence == "bound"
    assert call.response_artifact_relative_path == stored_reply_locator(
        1, reply.sha256, view.picture_proofs[0]
    )
    assert [(item.label, item.original_sha256) for item in call.image_transfers or ()] == [
        ("SOURCE", invoked.request.source_sha256)
    ]
    # The stored form re-reads to the same receipt through the one shared parser.
    assert parse_audit_receipt(receipt.model_dump(mode="json")) == receipt


@pytest.mark.parametrize("provider", PROVIDERS)
def test_an_auto_reference_placement_the_validator_refuses_is_billed_and_caps(
    provider: str, tmp_path: Path
) -> None:
    broken = cat_reply()
    del broken["scene_objects"]
    invoked = cat_invocation(tmp_path, reviewed(max_extra_vlm_calls=1))
    audit = build(provider, tmp_path, invoked, [json.dumps(broken)])

    result = _auto_reference_placement(audit, invoked, provider, max_extra_calls=1)

    # One counted call and no repair; the refused reply is kept and no proposal is published.
    assert result.placement_proposal is None
    assert audit_ledger_row_count(audit) == 1 and len(audit.sdk_calls()) == 1
    assert len(result.placement_replies) == 1


@pytest.mark.parametrize("provider", PROVIDERS)
@pytest.mark.parametrize("allowed", [False, None], ids=["policy-forbids", "never-told"])
def test_a_cloud_placement_call_without_the_policys_permission_sends_nothing(
    provider: str, allowed: bool | None, tmp_path: Path
) -> None:
    invoked = cat_invocation(tmp_path, reviewed(max_extra_vlm_calls=0))
    audit = build(provider, tmp_path, invoked, [json.dumps(cat_reply())])

    result = _auto_reference_placement(audit, invoked, provider, allow_cloud=allowed)

    # The keyword is capped: no provider call, no ledger row, no proposal, no reply kept.
    assert result.placement_proposal is None and result.placement_replies == ()
    assert audit.sdk_calls() == [] and audit.ledger_rows() == []


@pytest.mark.parametrize("provider", PROVIDERS)
def test_the_cloud_placement_receipt_refuses_replies_that_are_not_one_verified_provider(
    provider: str, tmp_path: Path
) -> None:
    from dataclasses import replace as replace_reply

    from image_correction.auto_reference_stage import (
        _cloud_placement_calls,
        _cloud_placement_receipt,
    )

    invoked = cat_invocation(tmp_path, reviewed(max_extra_vlm_calls=0))
    audit = build(provider, tmp_path, invoked, [json.dumps(cat_reply(object="a cat"))])
    result = _auto_reference_placement(audit, invoked, provider)
    (reply,) = result.placement_replies
    prompt = result.placement_prompt
    assert prompt is not None
    other = "gemini" if provider == "claude" else "claude"

    def make(*replies: Any) -> Any:
        calls = _cloud_placement_calls(replies, prompt)
        return _cloud_placement_receipt(
            request=invoked.request, ledger=LEDGER, plan=UNCHANGED, provider=provider, calls=calls
        )

    assert len(make(reply).calls) == 1
    (shown,) = reply.image_transfers
    for broken in (
        replace_reply(reply, image_transfers=()),
        replace_reply(reply, image_transfers=(shown, shown)),
        replace_reply(reply, image_transfers=(dict(shown) | {"original_sha256": "0" * 64},)),
        replace_reply(reply, provider_id=None),
        replace_reply(reply, identity_verified=False),
        replace_reply(reply, call_id_sha256=None),
        replace_reply(reply, request_sha256=None),
        replace_reply(reply, prompt_revision=None),
    ):
        with pytest.raises(ValueError):
            make(broken)
    with pytest.raises(ValueError):
        make(reply, replace_reply(reply, provider_id=other))
    with pytest.raises(ValueError):
        make(
            reply,
            replace_reply(reply, call_id_sha256="c" * 64, model_identity="another-model"),
        )


def test_the_gemini_projection_keeps_an_integer_constant_as_a_one_value_range() -> None:
    from image_correction.gemini_flash_lite_planner import _project_provider_json_schema

    assert _project_provider_json_schema({"type": "integer", "const": 1}, {}) == {
        "type": "integer",
        "minimum": 1,
        "maximum": 1,
    }
    for refused in (
        {"type": "integer", "const": True},
        {"type": "integer", "const": 1.5},
        {"type": "integer", "const": 1, "minimum": 0},
        {"type": "integer", "const": 1, "enum": [1]},
    ):
        with pytest.raises(ValueError):
            _project_provider_json_schema(refused, {})


@pytest.mark.parametrize("provider", PROVIDERS)
def test_a_region_replan_is_one_hinted_call_in_its_own_namespace(
    provider: str, tmp_path: Path
) -> None:
    from tests.unit.test_cloud_audit_service import EDIT_REPLY, ONE_WRONG
    from tests.unit.test_observation_audit import ledger as trusted_ledger
    from tests.unit.test_observation_audit import observations

    invoked = replace(
        cloud_invocation(tmp_path), trusted_requirement_ledger=trusted_ledger(tagged=True)
    )
    audit = build(
        provider,
        tmp_path,
        invoked,
        [json.dumps(observations(*ONE_WRONG)), json.dumps(EDIT_REPLY), json.dumps(EDIT_REPLY)],
    )
    first = audit.service.audit(invoked)
    assert first.observation is not None

    result = audit.service.replan_region(
        invoked,
        verdicts=first.observation,
        hint=RegionHint(box_percent_xyxy=(10, 20, 60, 70), avoid_targets=("scene",)),
        attempt=1,
        timeout_seconds=30.0,
    )

    assert audit_ledger_row_count(audit) == 3
    receipt = execution_audit_receipt(result)
    assert receipt is not None and [item.stage for item in receipt.calls] == ["edit_proposals"]
    assert "replan-region-01" in receipt.calls[0].response_artifact_relative_path
    verify(audit, invoked, result, region_attempt=1)
    # The first audit's receipt is not a re-plan's: the namespace decides what it may bind.
    with pytest.raises(Exception, match="audit"):
        verify(audit, invoked, first, region_attempt=1)
