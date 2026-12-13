"""``QwenAuditService.replan_region``: one hinted edit call, no repair, own artifact namespace.

The transport is the labelled scripted double of ``test_observation_audit``; no model runs.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from image_correction.audit_plan import RegionKind
from image_correction.audit_service import AuditExecutionError, QwenAuditService
from image_correction.evaluation_replay import canonical_plan_sha256
from image_correction.observation_audit import render_edit_prompt
from image_correction.region_replan import RegionHint
from tests.unit.test_observation_audit import (
    PROMPT,
    ScriptedTransport,
    _invocation,
    _service,
    ledger,
    observations,
    policy,
)

FIRST_EDIT = {
    "r0": {
        "requirement": "a red fox",
        "instruction": "Make the fox red.",
        "action": "existing_object:attribute",
        "target": "fox",
        "selection": "one",
    }
}


def _edit(target: str, instruction: str = "Make the animal red.") -> str:
    return json.dumps({"r0": {**FIRST_EDIT["r0"], "target": target, "instruction": instruction}})


def _first_replies() -> list[str]:
    verdicts = observations(
        "no - shown but different",
        "yes - clearly shown",
        "yes - it is absent",
        "yes - clearly shown",
    )
    return [json.dumps(verdicts), json.dumps(FIRST_EDIT)]


def _audited(
    root: Path, replies: list[str]
) -> tuple[QwenAuditService, Any, Any, ScriptedTransport]:
    transport = ScriptedTransport([*_first_replies(), *replies])
    service = _service(root, transport, "observation_first_v1")
    invocation = _invocation(root, ledger())
    first = service.audit(invocation)
    assert first.observation is not None and len(first.observation) == 4
    return service, invocation, first, transport


def _hint(*targets: str) -> RegionHint:
    return RegionHint(box_percent_xyxy=(10, 20, 60, 70), avoid_targets=targets)


def test_replan_makes_one_hinted_edit_call_and_binds_its_own_receipt(project_tmp: Path) -> None:
    service, invocation, first, transport = _audited(project_tmp, [_edit("meadow")])

    result = service.replan_region(
        invocation, verdicts=first.observation, hint=_hint("fox"), attempt=1, timeout_seconds=30.0
    )

    assert len(transport.calls) == 3  # verdicts, first edit call, one hinted edit call
    assert [region.sam_text for region in result.plan.regions] == ["meadow"]
    assert result.plan.regions[0].kind is RegionKind.EXISTING
    assert result.observation == first.observation
    assert result.reconciliation is not None and result.reconciliation.edit_authorized
    assert result.qwen_live_receipt is not None
    assert result.qwen_live_receipt.plan_sha256 == canonical_plan_sha256(result.plan)
    assert result.qwen_live_receipt.response_sha256 == result.raw_response_artifacts[-1].sha256
    assert len(result.raw_response_artifacts) == 1 and not result.repaired
    assert "replan-region-01" in result.raw_response_artifacts[0].relative_path
    assert transport.calls[2]["timeout_seconds"] <= 30.0


def test_the_hint_is_prompt_text_only_and_the_first_calls_stay_unhinted(
    project_tmp: Path,
) -> None:
    service, invocation, first, transport = _audited(project_tmp, [_edit("meadow")])
    service.replan_region(
        invocation, verdicts=first.observation, hint=_hint("fox"), attempt=1, timeout_seconds=None
    )

    texts = [json.dumps(call["messages"], ensure_ascii=False) for call in transport.calls]
    assert "allowed_region" not in texts[0] and "allowed_region" not in texts[1]
    assert "allowed_region" in texts[2]
    assert "[10,20,60,70]" in texts[2] and "targets_not_allowed" in texts[2]
    # The schema the reply is held to is the first call's: the hint cannot loosen it.
    assert transport.calls[2]["response_schema"] == transport.calls[1]["response_schema"]


@pytest.mark.parametrize("target", ["con mèo", "chat à côté", "猫の隣", "ôtô"])
def test_non_ascii_avoid_targets_reach_the_prompt_verbatim(project_tmp: Path, target: str) -> None:
    service, invocation, first, transport = _audited(project_tmp, [_edit("meadow")])
    service.replan_region(
        invocation, verdicts=first.observation, hint=_hint(target), attempt=1, timeout_seconds=None
    )

    assert target in json.dumps(transport.calls[2]["messages"], ensure_ascii=False)


def test_without_a_hint_the_edit_prompt_has_no_region_text() -> None:
    trusted = ledger()
    from image_correction.audit_plan import ObservationType, RequirementStatus
    from image_correction.observation_audit import ObservationVerdict
    from image_correction.vlm_prompts import ImageManifestEntry

    verdicts = tuple(
        ObservationVerdict(
            RequirementStatus.VIOLATED if index == 0 else RequirementStatus.SATISFIED,
            ObservationType.VISIBLE,
            "Seen.",
        )
        for index in range(4)
    )
    source = ImageManifestEntry(
        label="SOURCE", image_id="source-1", sha256="a" * 64, width=8, height=8
    )
    plain, _ = render_edit_prompt(
        ledger=trusted,
        verdicts=verdicts,
        violated_indices=(0,),
        original_prompt=PROMPT,
        policy=policy(),
        source=source,
    )
    hinted, _ = render_edit_prompt(
        ledger=trusted,
        verdicts=verdicts,
        violated_indices=(0,),
        original_prompt=PROMPT,
        policy=policy(),
        source=source,
        region_hint=_hint("fox"),
    )
    assert "allowed_region" not in plain.user_text + plain.system_text
    assert "allowed_region" in hinted.user_text + hinted.system_text
    assert hinted.system_text.startswith(plain.system_text)


def test_a_malformed_replan_reply_raises_and_keeps_the_raw_reply(project_tmp: Path) -> None:
    service, invocation, first, transport = _audited(project_tmp, ['{"r0": 1}'])

    with pytest.raises(AuditExecutionError) as error:
        service.replan_region(
            invocation,
            verdicts=first.observation,
            hint=_hint("fox"),
            attempt=2,
            timeout_seconds=None,
        )

    assert error.value.code in {"response_validation_failed", "observation-audit-plan-invalid"}
    assert len(transport.calls) == 3  # no repair call
    assert all("replan-region-02" in item.relative_path for item in error.value.artifacts)


@pytest.mark.parametrize(
    "reply",
    [
        "Sorry, I cannot do that.",
        '{"r0": {"requirement": "a red fox"',
        json.dumps({"r0": {**FIRST_EDIT["r0"], "mask": "iVBORw0KGgo="}}),
        json.dumps({**FIRST_EDIT, "r9": FIRST_EDIT["r0"]}),
        json.dumps({"r0": {**FIRST_EDIT["r0"], "requirement": "something else"}}),
        json.dumps({"r0": {**FIRST_EDIT["r0"], "action": "needs_human"}}),
        "[]",
        "overlong",
    ],
    ids=lambda reply: reply[:24],
)
def test_a_reply_outside_the_closed_grammar_is_a_failed_attempt(
    project_tmp: Path, reply: str
) -> None:
    """The reply cannot smuggle a mask, a new requirement or a changed requirement text."""

    service, invocation, first, transport = _audited(
        project_tmp, ["x" * 100_000 if reply == "overlong" else reply]
    )

    try:
        result = service.replan_region(
            invocation,
            verdicts=first.observation,
            hint=_hint("fox"),
            attempt=1,
            timeout_seconds=None,
        )
    except AuditExecutionError:
        assert len(transport.calls) == 3  # never a repair call
        return
    # needs_human is a legal reading that makes a review plan, never an authorized EDIT plan.
    assert result.reconciliation is not None and not result.reconciliation.edit_authorized


@pytest.mark.parametrize(
    "changes",
    [
        {"attempt": 0},
        {"attempt": True},
        {"attempt": 1.0},
        {"timeout_seconds": 0.0},
        {"timeout_seconds": -1.0},
        {"timeout_seconds": float("nan")},
        {"timeout_seconds": float("inf")},
        {"hint": "not a hint"},
        {"verdicts": ()},
    ],
)
def test_unsupported_arguments_are_refused_before_any_call(
    project_tmp: Path, changes: dict[str, Any]
) -> None:
    service, invocation, first, transport = _audited(project_tmp, [_edit("meadow")])
    arguments: dict[str, Any] = {
        "verdicts": first.observation,
        "hint": _hint("fox"),
        "attempt": 1,
        "timeout_seconds": 30.0,
        **changes,
    }
    with pytest.raises(AuditExecutionError) as error:
        service.replan_region(invocation, **arguments)
    assert error.value.code == "region-replan-unsupported"
    assert len(transport.calls) == 2


def test_the_full_audit_protocol_refuses_the_replan(project_tmp: Path) -> None:
    transport = ScriptedTransport([])
    service = _service(project_tmp, transport, "full_audit_plan_v06")
    with pytest.raises(AuditExecutionError) as error:
        service.replan_region(
            _invocation(project_tmp, ledger()),
            verdicts=(),
            hint=_hint(),
            attempt=1,
            timeout_seconds=None,
        )
    assert error.value.code == "region-replan-unsupported" and transport.calls == []


def test_a_job_with_nothing_violated_has_nothing_to_replan(project_tmp: Path) -> None:
    from image_correction.audit_plan import ObservationType, RequirementStatus
    from image_correction.observation_audit import ObservationVerdict

    transport = ScriptedTransport([])
    service = _service(project_tmp, transport, "observation_first_v1")
    satisfied = tuple(
        ObservationVerdict(RequirementStatus.SATISFIED, ObservationType.VISIBLE, "Seen.")
        for _ in range(4)
    )
    with pytest.raises(AuditExecutionError) as error:
        service.replan_region(
            _invocation(project_tmp, ledger()),
            verdicts=satisfied,
            hint=_hint(),
            attempt=1,
            timeout_seconds=None,
        )
    assert error.value.code == "region-replan-unsupported" and transport.calls == []


def test_the_hint_rejects_a_box_outside_the_image_and_too_many_targets() -> None:
    for box in ((0, 0, 0, 5), (10, 10, 5, 20), (-1, 0, 5, 5), (0, 0, 101, 5)):
        with pytest.raises(ValueError):
            RegionHint(box_percent_xyxy=box, avoid_targets=())
    with pytest.raises(ValueError):
        RegionHint(box_percent_xyxy=(0, 0, 5, 5), avoid_targets=tuple(str(n) for n in range(17)))
