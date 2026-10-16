"""Pure rules of the plan-less best-effort edit (R3-ALWAYS-IMAGE E5, E7, E8; decisions 375-384).

No route, store or network: the trigger allowlists, the stored-request facts, the route choice
over a job's ordered chain, the plan-less editor request and the technical check of a result.
"""

from __future__ import annotations

import hashlib
import io
import json
from typing import Any

import pytest
from hypothesis import given
from hypothesis import strategies as st
from PIL import Image
from test_editor_contracts import capabilities

from image_correction import best_effort_edit as effort
from image_correction.contracts import CorrectionPolicy, ImageSize
from image_correction.deliverable_label import (
    REASON_EDITOR_MASK_REQUIRED,
    REASON_MASK_FREE_BEST_EFFORT,
    REASON_USER_MASK_BEST_EFFORT,
)
from image_correction.edit_compiler import compile_edit_instruction
from image_correction.editor_contracts import (
    EditorResult,
    EditorResultStatus,
    ImageDescriptor,
    ImageMediaType,
    ImagePayload,
    ImageRole,
    MaskTransport,
)

SIZE = (16, 8)


def png(size: tuple[int, int] = SIZE, *, mode: str = "RGB", color: Any = (10, 20, 30)) -> bytes:
    buffer = io.BytesIO()
    Image.new(mode, size, color).save(buffer, format="PNG")
    return buffer.getvalue()


def mask_png(size: tuple[int, int] = SIZE) -> bytes:
    image = Image.new("L", size, 0)
    image.paste(255, (2, 1, 9, 6))
    buffer = io.BytesIO()
    image.save(buffer, format="PNG")
    return buffer.getvalue()


def source_payload(data: bytes | None = None) -> ImagePayload:
    return effort.image_payload(
        data or png(), image_id="src", role=ImageRole.SOURCE, max_image_pixels=1_000_000
    )


def route(**changes: Any) -> effort.BestEffortRoute:
    facts: dict[str, Any] = {
        "production": True,
        "editor_placed_only": False,
        "has_hook": True,
        "mask_free": True,
        "soft_mask": False,
        "cloud_boundary": False,
    }
    facts.update(changes)
    return effort.BestEffortRoute(**facts)


def choose(
    routes: list[effort.BestEffortRoute],
    *,
    user_mask: bool = False,
    allow_cloud: bool = False,
    cloud_calls: int = 1,
) -> effort.BestEffortChoice:
    return effort.choose_route(
        routes, user_mask=user_mask, allow_cloud=allow_cloud, cloud_calls=cloud_calls
    )


# --- triggers -----------------------------------------------------------------------------------


@pytest.mark.parametrize("code", sorted(effort.PLANNING_TRIGGERS))
def test_every_planning_trigger_is_accepted_alone(code: str) -> None:
    assert effort.planning_trigger((code,)) == code


def test_the_audit_error_detail_rides_with_its_audit_failure() -> None:
    codes = ("audit_execution_failed", "audit_error:transport_timeout")
    assert effort.planning_trigger(codes) == "audit_execution_failed"


@pytest.mark.parametrize(
    "codes",
    [
        (),
        ("planning_requires_review",),
        ("planner_incomplete", "add_count_unestablished"),
        ("audit_error:transport_timeout",),
        ("audit_execution_failed", "audit_error:bad detail"),
        ("audit_execution_failed", "user_mask_editor_unsupported"),
        ("global_edit_not_permitted",),
        ("rights_refused",),
    ],
)
def test_a_reason_outside_the_allowlist_never_triggers(codes: tuple[str, ...]) -> None:
    assert effort.planning_trigger(codes) is None


@pytest.mark.parametrize("code", sorted(effort.SUPPORT_TRIGGERS))
def test_every_support_trigger_is_accepted_alone(code: str) -> None:
    assert effort.support_trigger((code,)) == code


def test_planning_and_support_triggers_do_not_overlap() -> None:
    assert not effort.PLANNING_TRIGGERS & effort.SUPPORT_TRIGGERS
    assert effort.planning_trigger(("sam_executor_unavailable",)) is None
    assert effort.support_trigger(("planner_incomplete",)) is None


@given(st.lists(st.text(max_size=40), max_size=6))
def test_property_only_an_all_allowlisted_set_triggers(codes: list[str]) -> None:
    """Fail-closed invariant: one reason outside the allowlist keeps the old refusal."""

    allowed = set(effort.PLANNING_TRIGGERS)
    result = effort.planning_trigger(tuple(codes))
    if result is not None:
        assert result in allowed
        assert all(code in allowed or code.startswith("audit_error:") for code in codes)
    if codes and all(code in allowed for code in codes):
        assert result is not None


def planning_evidence(**changes: Any) -> bytes:
    document: dict[str, Any] = {
        "status": "needs_review",
        "reason_codes": ["planner_incomplete"],
        "placement_proposal": None,
    }
    document.update(changes)
    return json.dumps(document).encode()


def test_the_trigger_is_re_read_from_the_stored_planning_evidence() -> None:
    assert effort.planning_evidence_trigger(planning_evidence()) == "planner_incomplete"
    for broken in (
        b"not json",
        planning_evidence(status="ready"),
        planning_evidence(reason_codes=["planner_incomplete", "other"]),
        planning_evidence(placement_proposal={"x": 1}),
        b"[]",
    ):
        assert effort.planning_evidence_trigger(broken) is None


# --- stored request facts -----------------------------------------------------------------------


def request_bytes(**policy: Any) -> bytes:
    body: dict[str, Any] = {
        "policy": {"allow_cloud": False, "preservation_mode": "semantic", **policy},
        "explicit_reference_ids": [],
    }
    return json.dumps(body).encode()


def facts_of(data: bytes) -> effort.RequestFacts:
    facts = effort.request_facts(data)
    assert facts is not None
    return facts


def test_request_facts_read_the_policy_and_references() -> None:
    assert facts_of(request_bytes()) == effort.RequestFacts(
        allow_cloud=False,
        semantic=True,
        has_references=False,
        allow_pose_change=False,
        allow_layout_change=False,
    )
    assert facts_of(request_bytes(allow_cloud=True)).allow_cloud is True
    assert facts_of(request_bytes(preservation_mode="strict")).semantic is False
    with_ids = json.loads(request_bytes())
    with_ids["explicit_reference_ids"] = ["ref-1"]
    assert facts_of(json.dumps(with_ids).encode()).has_references is True
    with_bundle = json.loads(request_bytes())
    with_bundle["reference_bundle"] = {"bundle_id": "b"}
    assert facts_of(json.dumps(with_bundle).encode()).has_references is True


@pytest.mark.parametrize(
    "data",
    [
        b"",
        b"not json",
        b"[]",
        json.dumps({"policy": {"allow_cloud": "yes"}, "explicit_reference_ids": []}).encode(),
        json.dumps({"policy": {"allow_cloud": False}}).encode(),
        json.dumps({"explicit_reference_ids": []}).encode(),
    ],
)
def test_an_unreadable_request_has_no_facts(data: bytes) -> None:
    assert effort.request_facts(data) is None


@pytest.mark.parametrize("key", ["allow_pose_change", "allow_layout_change"])
def test_the_pose_and_layout_permissions_are_read_from_the_stored_policy(key: str) -> None:
    other = "allow_layout_change" if key == "allow_pose_change" else "allow_pose_change"
    allowed = facts_of(request_bytes(**{key: True}))
    assert getattr(allowed, key) is True and getattr(allowed, other) is False
    assert getattr(facts_of(request_bytes(**{key: False})), key) is False


@pytest.mark.parametrize("key", ["allow_pose_change", "allow_layout_change"])
def test_a_missing_permission_is_the_request_models_default_which_keeps_it(key: str) -> None:
    """Decision 409: ``CorrectionPolicy`` defaults both flags to ``False`` (keep), so an absent
    key is that stored default and never an allowance."""

    assert CorrectionPolicy.model_fields[key].default is False
    assert getattr(facts_of(request_bytes()), key) is False


@pytest.mark.parametrize("key", ["allow_pose_change", "allow_layout_change"])
@pytest.mark.parametrize("value", ["yes", 1, 0, None, "false", []])
def test_a_non_boolean_permission_makes_the_request_unreadable(key: str, value: Any) -> None:
    assert effort.request_facts(request_bytes(**{key: value})) is None


# --- route choice -------------------------------------------------------------------------------


def test_a_job_without_a_mask_runs_the_first_mask_free_production_route() -> None:
    chain = [route(mask_free=False), route(mask_free=True), route(mask_free=True)]
    assert choose(chain) == effort.BestEffortChoice("run", 1)


def test_a_masked_job_never_runs_a_mask_free_route() -> None:
    chain = [route(mask_free=True), route(mask_free=False), route(mask_free=False, soft_mask=True)]
    assert choose(chain, user_mask=True) == effort.BestEffortChoice("run", 1)
    assert choose([route(mask_free=True)], user_mask=True) == effort.BestEffortChoice(
        "none", reason=effort.REFUSED_NO_ROUTE
    )


def test_a_hard_mask_only_chain_without_a_mask_returns_the_source() -> None:
    """E8: SDXL (a hard-mask route) cannot run without a mask."""

    chain = [route(mask_free=False)]
    assert choose(chain) == effort.BestEffortChoice("source", reason=REASON_EDITOR_MASK_REQUIRED)


def test_the_same_chain_with_a_mask_runs_the_hard_mask_route() -> None:
    assert choose([route(mask_free=False)], user_mask=True) == effort.BestEffortChoice("run", 0)


@pytest.mark.parametrize("field", ["production", "has_hook"])
def test_a_route_that_is_not_production_or_has_no_hook_never_runs(field: str) -> None:
    chain = [route(**{field: False})]
    assert choose(chain).action != "run"


def test_an_evaluation_only_chain_keeps_the_old_refusal() -> None:
    """Q1: Gemini and third-party routes are evaluation-only, so nothing is chosen."""

    assert choose([route(production=False, has_hook=False)]) == effort.BestEffortChoice(
        "none", reason=effort.REFUSED_NO_ROUTE
    )


def test_an_editor_placed_only_route_is_never_chosen() -> None:
    assert choose([route(editor_placed_only=True)]).action == "none"


def test_a_mask_free_hookless_route_is_not_a_reason_to_return_the_source() -> None:
    chain = [route(mask_free=True, has_hook=False), route(mask_free=False)]
    assert choose(chain).action == "none"


def test_a_cloud_route_needs_allow_cloud_and_a_call_budget() -> None:
    chain = [route(cloud_boundary=True)]
    assert choose(chain) == effort.BestEffortChoice("none", reason=effort.REFUSED_CLOUD)
    assert choose(chain, allow_cloud=True, cloud_calls=0) == effort.BestEffortChoice(
        "none", reason=effort.REFUSED_CLOUD_BUDGET
    )
    assert choose(chain, allow_cloud=True) == effort.BestEffortChoice("run", 0)


def test_a_self_hosted_route_behind_a_cloud_route_runs_without_allow_cloud() -> None:
    chain = [route(cloud_boundary=True), route(cloud_boundary=False)]
    assert choose(chain) == effort.BestEffortChoice("run", 1)


# --- reasons ------------------------------------------------------------------------------------


def test_the_delivery_token_names_the_mask_or_its_absence() -> None:
    assert effort.delivery_reasons(user_mask=False) == (REASON_MASK_FREE_BEST_EFFORT,)
    assert effort.delivery_reasons(user_mask=True) == (REASON_USER_MASK_BEST_EFFORT,)


# --- the plan-less request ----------------------------------------------------------------------


def build(
    transport: MaskTransport,
    user_mask: bytes | None,
    prompt: str = "Make the sky purple.",
    *,
    allow_pose_change: bool = True,
    allow_layout_change: bool = True,
) -> Any:
    return effort.build_edit_request(
        job_id="job-1",
        prompt=prompt,
        source=source_payload(),
        capabilities=capabilities(mask_transport=transport),
        user_mask=user_mask,
        max_image_pixels=1_000_000,
        allow_pose_change=allow_pose_change,
        allow_layout_change=allow_layout_change,
    )


KEEP_POSE = effort._KEEP_POSE_TEXT
KEEP_LAYOUT = effort._KEEP_LAYOUT_TEXT


@pytest.mark.parametrize(
    ("pose", "layout"), [(True, True), (False, True), (True, False), (False, False)]
)
def test_a_forbidden_pose_or_layout_change_is_asked_to_be_kept_in_the_instruction(
    pose: bool, layout: bool
) -> None:
    """Decision 409: each false permission adds its keep text to the compiled instruction."""

    request = build(MaskTransport.NONE, None, allow_pose_change=pose, allow_layout_change=layout)
    text = compile_edit_instruction(request).text
    assert (KEEP_POSE in text) is (not pose)
    assert (KEEP_LAYOUT in text) is (not layout)
    assert "Make the sky purple." in text
    bound = {item.text for item in request.preservation}
    assert (KEEP_POSE in bound) is (not pose) and (KEEP_LAYOUT in bound) is (not layout)
    # Every preservation binding is referenced by the edit, so none is editor-inert.
    assert {item.preservation_id for item in request.preservation} == set(
        request.edits[0].preservation_ids
    )
    assert all(item.mandatory for item in request.preservation)


def test_the_pose_and_layout_texts_reach_a_hard_mask_request_too() -> None:
    request = build(
        MaskTransport.NATIVE_MASK, mask_png(), allow_pose_change=False, allow_layout_change=False
    )
    text = compile_edit_instruction(request).text
    assert KEEP_POSE in text and KEEP_LAYOUT in text


def test_a_mask_free_request_carries_the_prompt_and_no_mask() -> None:
    request = build(MaskTransport.NONE, None)
    assert request.native_mask is None and request.region_guide is None
    assert request.requirements[0].text == "Make the sky purple."
    assert request.edits[0].change_instruction == "Make the sky purple."
    compiled = compile_edit_instruction(request)
    assert "Make the sky purple." in compiled.text
    assert request.regions[0].support_kind.value == "global"


def test_a_hard_mask_request_carries_exactly_the_user_mask() -> None:
    mask = mask_png()
    request = build(MaskTransport.NATIVE_MASK, mask)
    assert request.region_guide is None and request.native_mask is not None
    assert request.native_mask.image.data == mask
    assert request.native_mask.image.descriptor.sha256 == hashlib.sha256(mask).hexdigest()
    assert request.native_mask.image.descriptor.role is ImageRole.NATIVE_MASK
    assert request.regions[0].support_kind.value == "visible"


def test_a_soft_guide_request_carries_the_user_mask_as_a_guide() -> None:
    mask = mask_png()
    request = build(MaskTransport.VISUAL_HINT, mask)
    assert request.native_mask is None and request.region_guide is not None
    assert request.region_guide.image.data == mask


def test_a_mask_and_a_mask_free_capability_never_meet() -> None:
    with pytest.raises(effort.BestEffortError) as masked:
        build(MaskTransport.NONE, mask_png())
    assert masked.value.code == effort.FAILED_MASK
    with pytest.raises(effort.BestEffortError) as missing:
        build(MaskTransport.NATIVE_MASK, None)
    assert missing.value.code == effort.FAILED_MASK


def test_a_mask_of_another_size_is_refused() -> None:
    with pytest.raises(effort.BestEffortError) as error:
        build(MaskTransport.NATIVE_MASK, mask_png((8, 8)))
    assert error.value.code == effort.FAILED_MASK


@pytest.mark.parametrize("prompt", ["", "   ", "x" * 4097])
def test_an_unusable_prompt_is_refused(prompt: str) -> None:
    with pytest.raises(effort.BestEffortError) as error:
        build(MaskTransport.NONE, None, prompt=prompt)
    assert error.value.code == effort.FAILED_PROMPT_TOO_LONG


def test_an_undecodable_source_is_refused() -> None:
    with pytest.raises(effort.BestEffortError):
        effort.image_payload(
            b"not an image", image_id="src", role=ImageRole.SOURCE, max_image_pixels=1_000_000
        )


# --- the result check ---------------------------------------------------------------------------


def output(
    data: bytes | None = None,
    *,
    status: EditorResultStatus = EditorResultStatus.COMPLETED,
    size: tuple[int, int] = SIZE,
    claimed_sha: str | None = None,
) -> effort.BestEffortOutput:
    candidate = None
    if data is not None:
        # model_construct: the check must hold even for a payload the contract did not vet.
        candidate = ImagePayload.model_construct(
            descriptor=ImageDescriptor.model_construct(
                image_id="candidate",
                role=ImageRole.CANDIDATE,
                sha256=claimed_sha or hashlib.sha256(data).hexdigest(),
                media_type=ImageMediaType.PNG,
                size=ImageSize(width=size[0], height=size[1]),
                byte_count=len(data),
            ),
            data=data,
        )
    result = EditorResult.model_construct(
        request_id="r", capability_id="c", status=status, candidate=candidate, reason_codes=()
    )
    return effort.BestEffortOutput(
        result=result,
        source_sha256="a" * 64,
        source_size=ImageSize(width=SIZE[0], height=SIZE[1]),
        user_mask_sha256=None,
        instruction_sha256=None,
        allow_pose_change=False,
        allow_layout_change=True,
    )


def test_a_sound_candidate_of_the_source_canvas_passes_the_technical_check() -> None:
    assert effort.check_candidate(output(png(color=(1, 2, 3)))) is None


@pytest.mark.parametrize(
    "case",
    [
        output(),
        output(png(), status=EditorResultStatus.UNSUPPORTED),
        output(png(), status=EditorResultStatus.CANCELLED),
        output(png((8, 8)), size=(8, 8)),
        output(b"not an image"),
        output(png(), claimed_sha="f" * 64),
    ],
)
def test_an_unsound_candidate_is_refused(case: effort.BestEffortOutput) -> None:
    assert effort.check_candidate(case) is not None


def test_the_summary_binds_the_candidate_and_never_claims_a_pass() -> None:
    data = png(color=(9, 9, 9))
    summary = effort.candidate_summary(
        output(data),
        job_id="job-1",
        service_id="svc",
        capability_id="cap",
        trigger="planner_incomplete",
        reasons=(REASON_MASK_FREE_BEST_EFFORT,),
    )
    digest = hashlib.sha256(data).hexdigest()
    assert summary["candidate"]["sha256"] == digest
    assert summary["technical_report"]["candidate_sha256"] == digest
    assert summary["technical_report"]["source_sha256"] == "a" * 64
    assert summary["technical_report"]["outcome"] != "passed"
    assert summary["status"] != "passed_automated_checks"
    assert summary["best_effort"]["trigger"] == "planner_incomplete"
    # Decision 409: the permissions the instruction was built with are recorded on the job.
    assert summary["best_effort"]["allow_pose_change"] is False
    assert summary["best_effort"]["allow_layout_change"] is True
