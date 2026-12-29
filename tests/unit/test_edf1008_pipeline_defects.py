"""Edf1008: the planner reply contract, the planner terminal reason and the verifier slot.

Three general defects of the edit flow (rca1008e causes 1 and 3): the Claude wire schema left the
pipeline-owned scalars of the planner reply free, a blocked plan was reported as a missing mask, and
a verifier slot was checked only after the edit (or never retried a transport error). Doubles here
are labelled test doubles; nothing is sent.
"""

from __future__ import annotations

import asyncio
import copy
import json
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from hypothesis import given
from hypothesis import strategies as st
from pydantic import ValidationError

from image_correction import best_effort_edit as effort
from image_correction.claude_capabilities import WINDOW_EXHAUSTED_CODE, ClaudeSetupError
from image_correction.claude_schema import (
    project_claude_response_schema,
    simplify_claude_v16_planner_schema,
)
from image_correction.config import RuntimeSettings, load_runtime_settings
from image_correction.deliverable_label import (
    REASON_EDITOR_MASK_REQUIRED,
    REASON_PLANNER_UNTRUSTED,
    REASON_TOKEN,
)
from image_correction.edit_arm_verifier import UnregisteredEditTransport
from image_correction.merged_vlm_repair import render_merged_repair
from image_correction.merged_vlm_service import _repair_issue_codes
from image_correction.planner_wire_schema import (
    EXCERPT_CHARACTER_PATTERN,
    project_requirement_planner_wire_schema,
)
from image_correction.requirement_ledger import PlannerAttemptEvidence
from image_correction.visual_composition import (
    PipelineVisualVerifier,
    visual_verifier_settings_from_runtime,
)
from image_correction.visual_verifier import (
    VisualVerifier,
    VisualVerifierError,
    VisualVerifierSettings,
)
from image_correction.window_refusal import WindowRefusedError

ROOT = Path(__file__).resolve().parents[2]


# --- 1a: the wire schema keeps the pipeline-owned scalars -----------------------------------------


def _wire(indices: list[int]) -> tuple[dict[str, Any], dict[str, Any]]:
    full = project_requirement_planner_wire_schema(
        indices, EXCERPT_CHARACTER_PATTERN, wire_revision="v16", edit_instruction=True
    )
    projected = project_claude_response_schema(full)
    kept = copy.deepcopy(projected)
    simplify_claude_v16_planner_schema(kept)
    return projected, kept


@given(st.lists(st.integers(min_value=0, max_value=40), min_size=1, max_size=6, unique=True))
def test_the_simplified_planner_wire_schema_pins_every_root_const(indices: list[int]) -> None:
    """Only root constants and row discriminator enums survive the simplification."""

    full, kept = _wire(indices)
    consts = {
        name: child["const"] for name, child in full["properties"].items() if "const" in child
    }
    assert consts and {"contract_version", "stage"} <= consts.keys()
    for name, value in consts.items():
        assert kept["properties"][name]["const"] == value
    branches = kept["properties"]["requirements"]["items"]["anyOf"]
    for branch in branches:
        assert branch["properties"]["kind"].pop("enum")
    stray = json.dumps(kept).count('"enum"') + json.dumps(kept).count('"const"')
    assert stray == len(consts)


def test_the_wire_const_rejects_a_wrong_binding_version_value() -> None:
    _, kept = _wire([0, 1])
    pinned = kept["properties"]["contract_version"]["const"]
    assert pinned == _wire([0])[0]["properties"]["contract_version"]["const"]
    assert pinned != "5"


# --- 1b: the merged repair names the validator's own codes ----------------------------------------


def _attempt(codes: tuple[str, ...]) -> PlannerAttemptEvidence:
    return SimpleNamespace(schema_error_codes=codes)  # type: ignore[return-value]


def test_the_merged_repair_names_the_failure_then_the_schema_codes() -> None:
    attempts = [_attempt(("binding_version", "field_extra", "binding_version"))]
    assert _repair_issue_codes("schema_failure", attempts, False) == (
        "schema_failure",
        "binding_version",
        "field_extra",
    )
    assert _repair_issue_codes("schema_failure", [_attempt(())], False) == ("schema_failure",)
    assert _repair_issue_codes("schema_failure", [], False) == ("schema_failure",)
    # The retag repair names its one missing destination alone.
    assert _repair_issue_codes("operation_missing_destination", attempts, True) == (
        "operation_missing_destination",
    )


def test_the_rendered_merged_repair_carries_every_issue_code() -> None:
    base = SimpleNamespace(
        system_text="system",
        user_text=json.dumps({"mode": "edit"}),
        request=SimpleNamespace(mode="edit"),
    )
    rendered = render_merged_repair(
        base,  # type: ignore[arg-type]
        previous_reply="{}",
        issue_codes=("schema_failure", "binding_kind", "field_extra"),
    )
    assert json.loads(rendered.user_text)["issues"] == [
        "schema_failure",
        "binding_kind",
        "field_extra",
    ]
    with pytest.raises(ValueError):
        render_merged_repair(base, previous_reply="{}", issue_codes=())  # type: ignore[arg-type]


# --- 1c: a blocked plan is not a missing mask -----------------------------------------------------


def test_the_reason_tokens_are_valid_and_distinct() -> None:
    assert REASON_TOKEN.fullmatch(REASON_PLANNER_UNTRUSTED)
    assert len({REASON_PLANNER_UNTRUSTED, REASON_EDITOR_MASK_REQUIRED}) == 2


@pytest.mark.parametrize("trigger", sorted(effort.PLANNING_TRIGGERS | effort.SUPPORT_TRIGGERS))
def test_only_a_planner_trigger_reports_the_planner_untrusted(trigger: str) -> None:
    planner = {"planner_execution_failed", "planner_incomplete", "planner_identity_mismatch"}
    expected = REASON_PLANNER_UNTRUSTED if trigger in planner else REASON_EDITOR_MASK_REQUIRED
    assert effort.source_reason(trigger) == expected


def test_the_planner_triggers_are_a_subset_of_the_allowlisted_planning_triggers() -> None:
    assert effort.PLANNER_UNTRUSTED_TRIGGERS <= effort.PLANNING_TRIGGERS
    assert effort.source_reason(None) == REASON_EDITOR_MASK_REQUIRED
    assert effort.source_reason("sam_execution_failed") == REASON_EDITOR_MASK_REQUIRED


# --- 3a: the verifier slot is checked before the edit ---------------------------------------------


class _Provider:
    def __init__(self, *, refusal: str | None, left: int | None) -> None:
        self._refusal = refusal
        self._left = left

    def admission_refusal(self, *, allow_cloud: bool, original_prompt_sha256: str) -> str | None:
        return self._refusal

    def window_remaining(self) -> int | None:
        return self._left


def _gemini(refusal: str | None, left: int | None) -> Any:
    from image_correction.gemini_visual_transport import GeminiVisualVerifierTransport

    transport = object.__new__(GeminiVisualVerifierTransport)
    transport._provider = _Provider(refusal=refusal, left=left)  # type: ignore[assignment]
    transport._allow_cloud = True
    transport._original_sha256 = "0" * 64
    return transport


def test_the_gemini_window_with_no_call_left_refuses_before_the_edit() -> None:
    assert _gemini(None, 0).verification_slot_refusal() == WINDOW_EXHAUSTED_CODE
    assert _gemini(None, 1).verification_slot_refusal() is None
    assert _gemini(None, None).verification_slot_refusal() is None


def test_an_unregistered_gemini_job_refuses_before_the_edit() -> None:
    from image_correction.concept_selection_schema import JOB_NOT_REGISTERED

    assert _gemini(JOB_NOT_REGISTERED, 5).verification_slot_refusal() == "arm_job_not_registered"


def test_an_unregistered_arm_job_refuses_before_the_edit() -> None:
    transport = UnregisteredEditTransport(None)  # type: ignore[arg-type]
    assert transport.verification_slot_refusal() == "arm_job_not_registered"


class _Ledger:
    def __init__(self, left: int | None) -> None:
        self._left = left

    def arm_window_status(self, decision: str) -> Any:
        return None if self._left is None else SimpleNamespace(remaining=self._left)


def _claude(left: int | None, *, attempts: int = 1, bound: bool = True) -> Any:
    from image_correction.claude_visual_transport import (
        ClaudeVisualEscalationBinding,
        ClaudeVisualVerifierTransport,
    )

    controller = SimpleNamespace(
        arm_admission=lambda: SimpleNamespace(authorizing_decision="d", ceiling=3),
        ledger=_Ledger(left),
        client=SimpleNamespace(settings=SimpleNamespace(attempts_per_call=attempts)),
    )
    transport = object.__new__(ClaudeVisualVerifierTransport)
    transport._escalation = ClaudeVisualEscalationBinding(
        controller,  # type: ignore[arg-type]
        "job",
        "primary_vlm_route",
        "verification_primary",
        None,
        bound,
    )
    return transport


def test_the_claude_arm_window_with_no_call_left_refuses_before_the_edit() -> None:
    assert _claude(0).verification_slot_refusal() == WINDOW_EXHAUSTED_CODE
    assert _claude(1, attempts=2).verification_slot_refusal() == WINDOW_EXHAUSTED_CODE
    assert _claude(2, attempts=2).verification_slot_refusal() is None
    # Before first use the window is the profile's own ceiling (3 here).
    assert _claude(None).verification_slot_refusal() is None


def test_a_binding_that_is_not_an_edit_verifier_keeps_its_reservation_time_refusal() -> None:
    assert _claude(0, bound=False).verification_slot_refusal() is None


class _NoCheckTransport:
    evidence_store = None


def test_a_local_verifier_has_no_slot_to_refuse() -> None:
    verifier = object.__new__(PipelineVisualVerifier)
    verifier._named_edit_runtime = None
    verifier._transport = _NoCheckTransport()  # type: ignore[assignment]
    assert verifier.verification_slot_refusal() is None


def test_the_pipeline_verifier_returns_its_transport_refusal() -> None:
    verifier = object.__new__(PipelineVisualVerifier)
    verifier._named_edit_runtime = None
    verifier._transport = _gemini(None, 0)
    assert verifier.verification_slot_refusal() == WINDOW_EXHAUSTED_CODE


def test_the_named_edit_claude_slot_is_checked_without_a_bound_source() -> None:
    """No bound edit source (or no named block) is the refusal the call would raise later."""

    from image_correction.named_edit_verification import edit_verification_slot_refusal

    resolved = load_runtime_settings("configs/dev.yaml", ROOT)
    assert edit_verification_slot_refusal(resolved) == "named_edit_call_refused"


# --- 3b: the transport-error retry ----------------------------------------------------------------


class _Flaky:
    def __init__(self, failures: list[BaseException]) -> None:
        self.failures = failures
        self.calls = 0
        self.evidence_store = None

    async def __call__(self, call: object) -> object:
        self.calls += 1
        if self.failures:
            raise self.failures.pop(0)
        return "ok"


def _verifier(transport: _Flaky, retries: int) -> VisualVerifier:
    verifier = object.__new__(VisualVerifier)
    verifier._transport = transport
    verifier._settings = SimpleNamespace(  # type: ignore[assignment]
        verifier_provider_id="local", transport_error_retries=retries, timeout_seconds=5.0
    )
    return verifier


def _dispatch(verifier: VisualVerifier, deadline: float | None = None) -> object:
    call = SimpleNamespace()
    return asyncio.run(verifier._send(call, 5.0, deadline))  # type: ignore[arg-type]


def test_an_unclassified_transport_error_is_retried_up_to_the_profile_count() -> None:
    flaky = _Flaky([RuntimeError("x")])
    assert _dispatch(_verifier(flaky, 1)) == "ok"
    assert flaky.calls == 2
    twice = _Flaky([RuntimeError("x"), OSError("y")])
    assert _dispatch(_verifier(twice, 2)) == "ok" and twice.calls == 3


def test_the_retry_count_is_a_hard_bound() -> None:
    flaky = _Flaky([RuntimeError("a"), RuntimeError("b"), RuntimeError("c")])
    with pytest.raises(RuntimeError):
        _dispatch(_verifier(flaky, 1))
    assert flaky.calls == 2


def test_zero_retries_sends_once() -> None:
    flaky = _Flaky([RuntimeError("x")])
    with pytest.raises(RuntimeError):
        _dispatch(_verifier(flaky, 0))
    assert flaky.calls == 1


@pytest.mark.parametrize(
    "error",
    [
        WindowRefusedError("claude", WINDOW_EXHAUSTED_CODE),
        ClaudeSetupError("named_edit_call_refused"),
        TimeoutError(),
    ],
)
def test_a_classified_failure_is_never_retried(error: BaseException) -> None:
    flaky = _Flaky([error])
    with pytest.raises(type(error)):
        _dispatch(_verifier(flaky, 3))
    assert flaky.calls == 1


def test_an_expired_deadline_stops_the_retry() -> None:
    import time

    flaky = _Flaky([RuntimeError("x")])
    with pytest.raises(RuntimeError):
        _dispatch(_verifier(flaky, 3), deadline=time.monotonic() - 1.0)
    assert flaky.calls == 1


def test_the_dispatch_maps_a_final_transport_error_as_before() -> None:
    flaky = _Flaky([RuntimeError("x"), RuntimeError("y")])
    verifier = _verifier(flaky, 1)
    with pytest.raises(VisualVerifierError) as raised:
        asyncio.run(verifier._dispatch(SimpleNamespace(), None))  # type: ignore[arg-type]
    assert raised.value.code == "visual_verifier_unavailable"
    assert flaky.calls == 2


# --- configuration audit: override, refusal, every committed profile -----------------------------


def _dev_payload() -> dict[str, Any]:
    return load_runtime_settings("configs/dev.yaml", ROOT).settings.model_dump(mode="python")


def test_the_committed_dev_profile_keeps_one_retry_and_a_override_reaches_the_verifier() -> None:
    payload = _dev_payload()
    assert payload["verification"]["transport_error_retries"] == 1
    assert (
        visual_verifier_settings_from_runtime(
            RuntimeSettings.model_validate(payload)
        ).transport_error_retries
        == 1
    )
    payload["verification"]["transport_error_retries"] = 4
    built = visual_verifier_settings_from_runtime(RuntimeSettings.model_validate(payload))
    assert built.transport_error_retries == 4
    payload["verification"]["transport_error_retries"] = 0
    off = visual_verifier_settings_from_runtime(RuntimeSettings.model_validate(payload))
    assert off.transport_error_retries == 0


@pytest.mark.parametrize("bad", ["absent", -1, 1.5, "1", True, None])
def test_a_missing_or_invalid_retry_count_is_refused(bad: object) -> None:
    payload = _dev_payload()
    if bad == "absent":
        del payload["verification"]["transport_error_retries"]
    else:
        payload["verification"]["transport_error_retries"] = bad
    with pytest.raises(ValidationError):
        RuntimeSettings.model_validate(payload)


def test_the_internal_settings_default_is_no_retry_and_refuses_a_negative_count() -> None:
    fields = VisualVerifierSettings.model_fields
    assert fields["transport_error_retries"].default == 0
    with pytest.raises(ValidationError):
        VisualVerifierSettings.model_validate(
            {
                "independence_scope": "trust_all",
                "verifier_provider_id": "local",
                "verifier_model_id": "qwen35-2b",
                "protocol": "observation_first_v1",
                "timeout_seconds": 5.0,
                "max_response_bytes": 1,
                "max_prompt_bytes": 1,
                "max_images": 2,
                "transport_error_retries": -1,
            }
        )
