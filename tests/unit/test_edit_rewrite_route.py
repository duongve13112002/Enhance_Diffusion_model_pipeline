"""The route-attempt seam of the bound edit rewrite (R3-MERGED-VLM M3b).

Pre-mortem classes 4 (rounds, passes, SDXL), 5 (the registry re-read and its digest refusal) and
the references narrowing. The registry, composer and transport are labelled doubles of the
existing route tests; the seam helper, the registry method and the route code are the real ones.
Nothing here is live evidence.
"""

from __future__ import annotations

import hashlib
from dataclasses import dataclass
from types import SimpleNamespace
from typing import Any

import pytest

import image_correction.openai_images_correction_route as route_module
from image_correction.edit_compiler import compile_edit_instruction
from image_correction.edit_rewrite_execution import (
    APPLIED,
    EDIT_REWRITE_CHANGED,
    MERGED_OFF,
    NO_REWRITE,
    NO_REWRITE_FORM,
    REFERENCES_PRESENT,
    EditRewriteChangedError,
    prepare_edit_rewrite_support,
)
from image_correction.merged_vlm_edit import EditRewriteBinding
from image_correction.qwen_prompt_tokens import QwenPromptCounter
from image_correction.reviewed_authorizations import (
    ReviewedAuthorizationError,
    ReviewedExecutionRegistry,
)
from tests.unit.test_openai_images_correction_route import qwen_dispatch

TEXT = "entity:cat"


def binding(*, pose: bool = False, layout: bool = False) -> EditRewriteBinding:
    return EditRewriteBinding(
        text=TEXT,
        text_sha256=hashlib.sha256(TEXT.encode()).hexdigest(),
        ledger_sha256="a" * 64,
        original_prompt_sha256="b" * 64,
        allow_pose_change=pose,
        allow_layout_change=layout,
        check_reason="preservation_proven",
        leak_min_span_bytes=24,
    )


# ----------------------------------------------------------------------------- the seam helper


@dataclass(frozen=True)
class Support:
    """Labelled double of the support request fields the seam reads."""

    job_id: str
    reviewed_plan: Any
    policy: Any
    evidence: Any = None
    auto_references: Any = None
    auto_reference_use: Any = None
    rewritten_intent: Any = None


def plan(*, reference_ids: tuple[str, ...] = ()) -> Any:
    return SimpleNamespace(
        plan=SimpleNamespace(edits=(SimpleNamespace(reference_ids=reference_ids),))
    )


def seam(
    *,
    stored: Any = None,
    mode: str | None = "on",
    form: bool = True,
    pose: bool = False,
    layout: bool = False,
    reference_ids: tuple[str, ...] = (),
    evidence: Any = None,
    auto: Any = None,
    auto_use: Any = None,
    registry_error: Exception | None = None,
    plan_changed: bool = False,
    policy_changed: bool = False,
) -> tuple[Any, Any, list[Any]]:
    policy = SimpleNamespace(allow_pose_change=pose, allow_layout_change=layout)
    reviewed = plan(reference_ids=reference_ids)
    support = Support(
        "job-1",
        reviewed,
        policy,
        evidence=evidence,
        auto_references=auto,
        auto_reference_use=auto_use,
    )
    # What the authorization was minted against; the attempt's support must still equal it.
    minted = Support(
        "job-1",
        SimpleNamespace(plan=SimpleNamespace(edits=())) if plan_changed else reviewed,
        SimpleNamespace(allow_pose_change=not pose, allow_layout_change=layout)
        if policy_changed
        else policy,
    )
    authorization = SimpleNamespace(job_id="job-1", support_request=minted)
    reads: list[Any] = []

    def edit_rewrite(item: Any) -> Any:
        reads.append(item)
        if registry_error is not None:
            raise registry_error
        return stored

    registry = SimpleNamespace(edit_rewrite=edit_rewrite)
    resolved = SimpleNamespace(
        settings=SimpleNamespace(merged_vlm=None if mode is None else SimpleNamespace(mode=mode))
    )
    result = prepare_edit_rewrite_support(
        registry=registry,  # type: ignore[arg-type]
        authorization=authorization,  # type: ignore[arg-type]
        support=support,  # type: ignore[arg-type]
        resolved=resolved,  # type: ignore[arg-type]
        route_has_rewrite_form=form,
    )
    return result[0], result[1], reads


def test_a_bound_rewrite_reaches_the_first_pass_with_the_permissions_of_the_policy() -> None:
    support, decision, reads = seam(stored=binding())

    assert decision.applied and decision.reason == APPLIED and len(reads) == 1
    assert support.rewritten_intent == binding().intent()
    assert support.rewritten_intent.keep_pose and support.rewritten_intent.keep_layout


def test_an_allowed_permission_adds_no_keep_line_and_a_forbidden_one_adds_it() -> None:
    allowed, _, _ = seam(stored=binding(pose=True, layout=True), pose=True, layout=True)
    forbidden, _, _ = seam(stored=binding(pose=True), pose=True)

    assert (allowed.rewritten_intent.keep_pose, allowed.rewritten_intent.keep_layout) == (
        False,
        False,
    )
    assert (forbidden.rewritten_intent.keep_pose, forbidden.rewritten_intent.keep_layout) == (
        False,
        True,
    )


@pytest.mark.parametrize("mode", [None, "off"])
def test_the_step_off_is_the_identity_and_never_reads_the_registry(mode: str | None) -> None:
    support, decision, reads = seam(stored=binding(), mode=mode)

    assert (decision.applied, decision.reason) == (False, MERGED_OFF)
    assert support.rewritten_intent is None and reads == []


def test_sdxl_clears_rewrite_and_records_route_has_no_rewrite_form() -> None:
    support, decision, reads = seam(stored=binding(), form=False)

    assert (decision.applied, decision.reason) == (False, NO_REWRITE_FORM)
    assert support.rewritten_intent is None and reads == []


def test_a_bundle_without_a_rewrite_changes_nothing() -> None:
    support, decision, reads = seam(stored=None)

    assert (decision.applied, decision.reason) == (False, NO_REWRITE) and len(reads) == 1
    assert support.rewritten_intent is None


@pytest.mark.parametrize(
    "case",
    [
        {"reference_ids": ("reference-1",)},
        {"evidence": SimpleNamespace(reference_bindings=("x",), reference_images=())},
        {"evidence": SimpleNamespace(reference_bindings=(), reference_images=("x",))},
        {"auto": object()},
        # F5: the registry-minted use authority alone is also a reference-carrying job.
        {"auto_use": object()},
    ],
)
def test_a_job_with_references_gets_no_rewrite(case: dict[str, Any]) -> None:
    """The pre-review token count equals the final prompt only without references."""

    support, decision, _ = seam(stored=binding(), **case)

    assert (decision.applied, decision.reason) == (False, REFERENCES_PRESENT)
    assert support.rewritten_intent is None


@pytest.mark.parametrize(
    "case",
    [
        {"pose": True},
        {"layout": True},
        {"plan_changed": True},
        {"policy_changed": True},
    ],
)
def test_a_binding_that_no_longer_matches_the_verified_request_fails_the_attempt(
    case: dict[str, Any],
) -> None:
    with pytest.raises(EditRewriteChangedError) as caught:
        seam(stored=binding(), **case)

    assert str(caught.value) == EDIT_REWRITE_CHANGED


@pytest.mark.parametrize("error", [ReviewedAuthorizationError("x"), ValueError("y")])
def test_a_registry_refusal_is_the_closed_edit_rewrite_changed_failure(error: Exception) -> None:
    with pytest.raises(EditRewriteChangedError) as caught:
        seam(stored=binding(), registry_error=error)

    assert str(caught.value) == EDIT_REWRITE_CHANGED
    assert "x" not in str(caught.value).replace("edit_rewrite_changed", "")


def test_modified_edit_rewrite_fails_bundle_sha256_with_edit_rewrite_changed() -> None:
    """Class 5 at the registry: a bundle whose digest differs from the authorization is refused."""

    stored = {"sha256": "1" * 64, "edit_rewrite": binding()}
    registry = object.__new__(ReviewedExecutionRegistry)
    registry._stored_review_binding = lambda *_args: stored  # type: ignore[method-assign]
    authorization = SimpleNamespace(
        job_id="job-1", audit_context=object(), review_bundle_sha256="1" * 64
    )

    assert registry.edit_rewrite(authorization) == binding()  # type: ignore[arg-type]
    swapped = SimpleNamespace(**{**vars(authorization), "review_bundle_sha256": "2" * 64})
    with pytest.raises(ReviewedAuthorizationError):
        registry.edit_rewrite(swapped)  # type: ignore[arg-type]
    stored["edit_rewrite"] = {"text": TEXT}
    with pytest.raises(ReviewedAuthorizationError):
        registry.edit_rewrite(authorization)  # type: ignore[arg-type]
    stored["edit_rewrite"] = None
    assert registry.edit_rewrite(authorization) is None  # type: ignore[arg-type]


def test_the_durable_path_carries_the_rewrite_through_a_real_store_and_registry(
    tmp_path: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    """F1: a real ``CorrectionJobStore`` and ``ReviewedExecutionRegistry`` round trip.

    The review bundle of the job carries the rewrite; the registry re-reads it from the stored
    bytes, the digest the authority minted equals the digest of those bytes, and a digest of
    another bundle is refused. Only the review-bundle builder is patched (to add the rewrite).
    """

    from test_support_assembly import _request

    import tests.registry_authority_fixtures as fixtures
    from image_correction.audit_plan import AuditPlanValidationContext

    support = _request("global")
    built: list[Any] = []
    make = fixtures.review_bundle

    def with_rewrite(plan: Any, context: Any = None) -> Any:
        bundle = make(plan, context)
        record = binding().model_copy(
            update={
                "ledger_sha256": bundle.ledger_sha256,
                "original_prompt_sha256": bundle.original_prompt_sha256,
            }
        )
        built.append(record)
        return bundle.model_copy(update={"edit_rewrite": record})

    monkeypatch.setattr(fixtures, "review_bundle", with_rewrite)
    context = AuditPlanValidationContext.model_validate(
        {**fixtures.review_context().model_dump(mode="python"), "policy": support.policy}
    )
    with fixtures.review_registry(tmp_path, support.reviewed_plan, policy=support.policy) as pair:
        registry, authority = pair
        assert authority is not None
        authorization = SimpleNamespace(
            job_id="job-1",
            audit_context=context,
            review_bundle_sha256=authority.review_bundle_sha256,
        )

        stored = registry.edit_rewrite(authorization)  # type: ignore[arg-type]

        assert stored == built[0] and isinstance(stored, EditRewriteBinding)
        swapped = SimpleNamespace(**{**vars(authorization), "review_bundle_sha256": "2" * 64})
        with pytest.raises(ReviewedAuthorizationError, match="review bundle hash changed"):
            registry.edit_rewrite(swapped)  # type: ignore[arg-type]


@pytest.mark.parametrize("field", ["rewritten_intent"])
def test_a_stored_authorization_never_carries_the_rewrite_overlay(field: str) -> None:
    """F7: the rewrite is route-only; an authorization that holds one is refused at encode time."""

    from image_correction.reviewed_authorizations import _encode_authorization

    support = SimpleNamespace(
        auto_references=None,
        auto_reference_use=None,
        user_mask=None,
        dropped_edit_ids=None,
        user_references=None,
        **{field: binding().intent()},
    )

    with pytest.raises(ReviewedAuthorizationError, match="route overlay"):
        _encode_authorization(SimpleNamespace(support_request=support))  # type: ignore[arg-type]


def test_a_decoded_authorization_cannot_hold_the_rewrite_overlay() -> None:
    """F7, decode side: the strict wire type of the stored support admits only ``None`` here."""

    from image_correction.reviewed_authorizations import _SupportWire

    for name in ("rewritten_intent", "auto_references", "auto_reference_use", "user_mask"):
        assert _SupportWire.model_fields[name].annotation is type(None), name


# ----------------------------------------------------------------------------- the real route


def _dispatch(monkeypatch: pytest.MonkeyPatch, **options: Any) -> tuple[list[Any], list[Any]]:
    from test_qwen_condition_size import FakeTokenizer, contract, request

    req = request("runtime_default")
    composed: list[Any] = []
    rounds: list[dict[str, Any]] = []

    def spy(**kwargs: Any) -> Any:
        rounds.append(kwargs)
        return kwargs["first"]

    monkeypatch.setattr(route_module, "run_edit_rounds", spy)
    qwen_dispatch(
        monkeypatch,
        req,
        compile_edit_instruction(req),
        QwenPromptCounter(FakeTokenizer(), contract("runtime_default")),
        compose_requests=composed,
        **options,
    )
    return composed, rounds


def test_the_route_composes_the_first_pass_with_the_rewrite_and_rounds_without_it(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Class 4: only the first full-plan pass carries it; re-edit rounds never do."""

    composed, rounds = _dispatch(monkeypatch, merged_mode="on", rewrite_binding=binding())

    assert [item.rewritten_intent for item in composed] == [binding().intent()]
    (round_call,) = rounds
    assert round_call["support"].rewritten_intent is None


def test_the_route_leaves_the_first_pass_untouched_when_the_step_is_off(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    composed, rounds = _dispatch(monkeypatch, rewrite_binding=binding())

    assert [item.rewritten_intent for item in composed] == [None]
    assert rounds[0]["support"].rewritten_intent is None


def test_the_sdxl_route_never_receives_the_rewrite(monkeypatch: pytest.MonkeyPatch) -> None:
    composed, _ = _dispatch(
        monkeypatch,
        merged_mode="on",
        rewrite_binding=binding(),
        prompt_projection="sdxl_clip_v1",
    )

    assert [item.rewritten_intent for item in composed] == [None]


def test_the_route_fails_the_attempt_when_the_stored_rewrite_changed(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def refuse(_authorization: Any) -> Any:
        raise ReviewedAuthorizationError("bundle hash changed")

    monkeypatch.setattr(
        route_module,
        "prepare_edit_rewrite_support",
        lambda **kwargs: prepare_edit_rewrite_support(
            **{**kwargs, "registry": SimpleNamespace(edit_rewrite=refuse)}
        ),
    )

    with pytest.raises(EditRewriteChangedError):
        _dispatch(monkeypatch, merged_mode="on", rewrite_binding=binding())
