"""RC-3 (planner preservation contradiction + repair skip) and RC-6 (G29 automatic ALL)."""

from __future__ import annotations

import json
from copy import deepcopy
from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st
from pydantic import ValidationError

from image_correction.audit_plan import EditOperationKind, RegionSelection
from image_correction.automatic_review import (
    AUTOMATIC_PLURAL_APPROVAL_UNAVAILABLE,
    AUTOMATIC_SAM_REVIEW_REQUIRED,
    AutomaticRefusal,
)
from image_correction.change_kinds import ChangeKind
from image_correction.claude_requirement_provider import claude_planner_descriptor
from image_correction.config import RuntimeSettings, load_runtime_settings
from image_correction.planner_schema_diagnostics import classify_failed_planner_text
from image_correction.prompts import (
    PromptEnvelope,
    PromptFormat,
    PromptRole,
    build_prompt_envelope,
)
from image_correction.requirement_ledger import (
    CoverageVerdict,
    PlannerAttemptKind,
    PlannerAttemptOutcome,
    decode_contextual_repair_baseline,
    decode_planner_reply,
)
from image_correction.requirement_planner import (
    PLANNER_PROMPT_REVISION,
    PlannerProviderCompletion,
    PlannerProviderError,
    PlannerProviderKind,
    PlannerServiceDecision,
    _reply_negative_scopes,
    render_requirement_planner_prompt_for_envelopes,
)
from image_correction.reviewed_authorizations import runtime_config_sha256
from tests.config_factories import make_requirement_planner_service
from tests.unit.test_requirement_planner import ScriptedProvider, invocation

ROOT = Path(__file__).resolve().parents[2]
NEG01_FIXTURE = ROOT / "tests" / "fixtures" / "negplan_neg01_r3_reply.json"
PLANFAIL_FIXTURE = ROOT / "tests" / "fixtures" / "planfail_haiku_edit_replies.json"


def _env(prompt: str) -> PromptEnvelope:
    return build_prompt_envelope(
        prompt_id="original_prompt",
        role=PromptRole.ORIGINAL,
        raw_content=prompt,
        declared_format=PromptFormat.NATURAL_LANGUAGE,
    )


def _edit_invocation(prompt: str) -> Any:
    return invocation(raw=prompt).model_copy(
        update={
            "original_prompt": _env(prompt),
            "edit_instruction": True,
            "enhanced_prompt": None,
        }
    )


def _v16_service(
    provider: ScriptedProvider, *, local_attempts: int = 2, max_attempts: int = 4
) -> Any:
    provider.descriptor = provider.descriptor.model_copy(update={"structured_repair": True})
    return make_requirement_planner_service(
        qwen=provider,
        fallback=None,
        fallback_enabled=False,
        include_source_image=False,
        primary_repair_attempts=1,
        local_attempts=local_attempts,
        max_attempts=max_attempts,
        wire_revision="v16",
        language_fields_mode="required",
        language_fields_max_quote_characters=64,
    )


class _ClaudeRefusingFirstProvider(ScriptedProvider):
    """Test double mimicking Claude's RESPONSE_FAILURE with classification on invalid v16 JSON."""

    def __init__(self, outputs: list[str]) -> None:
        super().__init__(PlannerProviderKind.LOCAL, outputs)
        self.descriptor = claude_planner_descriptor("claude-haiku-5-5").model_copy(
            update={"cloud_first": False}
        )

    async def complete(self, **kwargs: Any) -> PlannerProviderCompletion:
        completion = await super().complete(**kwargs)
        try:
            decode_planner_reply(json.loads(completion.content), "v16")
        except ValidationError:
            classification = classify_failed_planner_text(completion.content, 1_048_576)
            raise PlannerProviderError(
                PlannerAttemptOutcome.RESPONSE_FAILURE,
                response_sha256=completion.sha256,
                schema_classification=classification,
                refused_content=completion.content,
            ) from None
        return completion


def _neg01_case() -> tuple[str, dict[str, Any]]:
    data = json.loads(NEG01_FIXTURE.read_text(encoding="utf-8"))
    return data["prompt"], deepcopy(data["reply"])


def _neg01_repaired(*, merge_and: bool = False) -> tuple[str, dict[str, Any]]:
    prompt, reply = _neg01_case()
    reply["requirements"] = [
        row for row in reply["requirements"] if row["kind"] != "negative" or row["requested_edit"]
    ]
    if merge_and:
        reply["non_visual"] = [row for row in reply["non_visual"] if row["excerpt"] != "and"]
        excerpt = "and keep the rest unchanged."
        start = prompt.index(excerpt)
        reply["non_visual"].append(
            {
                "segment": 0,
                "excerpt": excerpt,
                "left_context": prompt[:start],
                "right_context": prompt[start + len(excerpt) :],
            }
        )
    else:
        excerpt = "keep the rest unchanged"
        start = prompt.index(excerpt)
        reply["non_visual"].append(
            {
                "segment": 0,
                "excerpt": excerpt,
                "left_context": prompt[:start],
                "right_context": prompt[start + len(excerpt) :],
            }
        )
    return prompt, reply


def _neg03_r4_case() -> tuple[str, dict[str, Any]]:
    entry = json.loads(PLANFAIL_FIXTURE.read_text(encoding="utf-8"))["neg-03-r4"]
    return entry["prompt"], deepcopy(entry["reply"])


def _neg03_r4_repaired() -> tuple[str, dict[str, Any]]:
    prompt, reply = _neg03_r4_case()
    reply["requirements"] = [row for row in reply["requirements"] if row["kind"] != "negative"]
    pres = "đừng thêm hay đổi gì khác"
    pres_start = prompt.index(pres)
    reply["non_visual"].append(
        {
            "segment": 0,
            "excerpt": pres,
            "left_context": prompt[:pres_start],
            "right_context": prompt[pres_start + len(pres) :],
        }
    )
    removal = "xóa chiếc xe máy ở góc trái"
    rem_start = prompt.index(removal)
    reply["requirements"].append(
        {
            "segment": 0,
            "excerpt": removal,
            "kind": "negative",
            "change_kind": "object_remove",
            "atomic": True,
            "depends_on": [0],
            "negative_target": 0,
            "requested_edit": True,
            "polarity": "negative",
            "left_context": prompt[:rem_start],
            "right_context": prompt[rem_start + len(removal) :],
            "role": "negative",
        }
    )
    reply["requirements"][1]["covered_by"] = [0, 2]
    return prompt, reply


# RC-3 prompt alignment


def test_contextual_prompt_aligns_preservation_rules_and_bumps_v16_revisions() -> None:
    kwargs: dict[str, Any] = {
        "source_image": None,
        "attempt": PlannerAttemptKind.NORMAL,
        "previous_content": None,
        "language_fields": True,
        "count_noun": True,
        "relation": True,
    }
    v16_edit = render_requirement_planner_prompt_for_envelopes(
        _env("Remove all the people."), None, edit_instruction=True, wire_revision="v16", **kwargs
    )
    v16_gen = render_requirement_planner_prompt_for_envelopes(
        _env("A beach."), None, edit_instruction=False, wire_revision="v16", **kwargs
    )
    v15_edit = render_requirement_planner_prompt_for_envelopes(
        _env("Remove all the people."), None, edit_instruction=True, wire_revision="v15", **kwargs
    )
    assert v16_edit.prompt_revision == "REQUIREMENT_LEDGER_V48"
    assert v16_gen.prompt_revision == "REQUIREMENT_LEDGER_V47"
    assert v15_edit.prompt_revision == PLANNER_PROMPT_REVISION == "REQUIREMENT_LEDGER_V35"
    for rendered in (v16_edit, v16_gen):
        assert "A preservation constraint is an unflagged negative." not in rendered.system_text
        assert "Cover all meaningful edit text" not in rendered.system_text
        assert (
            "if it names no entity, list it under non_visual instead of negative"
            in rendered.system_text
        )
        assert (
            "put participantless clauses that keep or forbid change without naming a thing"
            " in non_visual" in rendered.system_text
        )
    assert "Wire v16:" not in v15_edit.system_text


# RC-3 recorded regressions


@pytest.mark.parametrize("merge_and", [False, True])
@pytest.mark.parametrize("provider_kind", ["local", "claude"])
@pytest.mark.asyncio
async def test_neg01_r3_recorded_reply_repairs_to_complete_trusted_ledger(
    merge_and: bool, provider_kind: str
) -> None:
    prompt, first = _neg01_case()
    _, repaired = _neg01_repaired(merge_and=merge_and)
    with pytest.raises(ValidationError):
        decode_planner_reply(first, "v16")
    assert decode_contextual_repair_baseline(first) is not None
    scope = _reply_negative_scopes(
        _env(prompt), json.dumps(first), 1_048_576, edit_instruction=True, wire_revision="v16"
    )
    assert scope.repair_skip_reason is None
    assert len(scope.participantless_predicate_spans) == 1

    outputs = [json.dumps(first), json.dumps(repaired)]
    provider: ScriptedProvider = (
        _ClaudeRefusingFirstProvider(outputs)
        if provider_kind == "claude"
        else ScriptedProvider(PlannerProviderKind.LOCAL, outputs)
    )
    result = await _v16_service(provider, local_attempts=1, max_attempts=2).plan(
        _edit_invocation(prompt)
    )
    assert provider.calls == [PlannerAttemptKind.NORMAL, PlannerAttemptKind.REPAIR]
    assert result.decision is PlannerServiceDecision.COMPLETE, result.ledger.diagnostics
    assert result.ledger.coverage_verdict is CoverageVerdict.TRUSTED
    assert not result.ledger.diagnostics
    assert any(
        fragment.change_kind is ChangeKind.OBJECT_REMOVE
        for fragment in result.ledger.folded_fragments
    )


@pytest.mark.parametrize("provider_kind", ["local", "claude"])
@pytest.mark.asyncio
async def test_neg03_r4_recorded_reply_repairs_to_complete_trusted_ledger(
    provider_kind: str,
) -> None:
    prompt, first = _neg03_r4_case()
    _, repaired = _neg03_r4_repaired()
    with pytest.raises(ValidationError):
        decode_planner_reply(first, "v16")
    scope = _reply_negative_scopes(
        _env(prompt),
        json.dumps(first, ensure_ascii=False),
        1_048_576,
        edit_instruction=True,
        wire_revision="v16",
    )
    assert scope.repair_skip_reason is None
    assert len(scope.participantless_predicate_spans) == 2

    outputs = [json.dumps(first, ensure_ascii=False), json.dumps(repaired, ensure_ascii=False)]
    provider: ScriptedProvider = (
        _ClaudeRefusingFirstProvider(outputs)
        if provider_kind == "claude"
        else ScriptedProvider(PlannerProviderKind.LOCAL, outputs)
    )
    result = await _v16_service(provider, local_attempts=1, max_attempts=2).plan(
        _edit_invocation(prompt)
    )
    assert provider.calls == [PlannerAttemptKind.NORMAL, PlannerAttemptKind.REPAIR]
    assert result.decision is PlannerServiceDecision.COMPLETE, result.ledger.diagnostics
    assert result.ledger.coverage_verdict is CoverageVerdict.TRUSTED
    assert not result.ledger.diagnostics
    assert any(
        fragment.change_kind is ChangeKind.OBJECT_REMOVE
        for fragment in result.ledger.folded_fragments
    )


@pytest.mark.parametrize(
    "damage",
    ["steal_from_non_visual", "move_retained_to_non_visual", "drop_carrier_on_neg03"],
)
@pytest.mark.asyncio
async def test_negplan_repair_stays_fail_closed_on_scope_or_carrier_tampering(damage: str) -> None:
    if damage == "drop_carrier_on_neg03":
        prompt, first = _neg03_r4_case()
        _, repaired = _neg03_r4_repaired()
        repaired["requirements"] = repaired["requirements"][:2]
        repaired["requirements"][1]["covered_by"] = [0]
    elif damage == "steal_from_non_visual":
        prompt, first = _neg01_case()
        _, repaired = _neg01_repaired()
        repaired["non_visual"] = [row for row in repaired["non_visual"] if row["excerpt"] != "from"]
    else:
        prompt, first = _neg01_case()
        _, repaired = _neg01_repaired()
        repaired["requirements"] = [
            row for row in repaired["requirements"] if row["excerpt"] != "the beach"
        ]
        start = prompt.index("the beach")
        repaired["non_visual"].append(
            {
                "segment": 0,
                "excerpt": "the beach",
                "left_context": prompt[:start],
                "right_context": prompt[start + len("the beach") :],
            }
        )
    provider = ScriptedProvider(
        PlannerProviderKind.LOCAL,
        [json.dumps(first, ensure_ascii=False), json.dumps(repaired, ensure_ascii=False)],
    )
    result = await _v16_service(provider, local_attempts=1, max_attempts=2).plan(
        _edit_invocation(prompt)
    )
    assert result.decision is PlannerServiceDecision.NEEDS_REVIEW
    assert result.ledger.coverage_verdict is CoverageVerdict.NEEDS_REVIEW


# Hypothesis property on repair-skip


@settings(max_examples=80, deadline=None, derandomize=True)
@given(
    negative_target=st.sampled_from(["predicate", "none", "text", 0, 99, None]),
    depends_on=st.sampled_from([(), (0,), (99,)]),
    requested_edit=st.booleans(),
    change_kind=st.sampled_from(["attribute", "object_remove", "text"]),
    role=st.sampled_from(["negative", "preservation", "final"]),
)
def test_property_repair_skip_allows_only_omitted_target_or_unflagged_empty_predicate(
    negative_target: str | int | None,
    depends_on: tuple[int, ...],
    requested_edit: bool,
    change_kind: str,
    role: str,
) -> None:
    prompt = "A cat and keep the rest unchanged."
    cat_start = prompt.index("cat")
    rest_start = prompt.index("keep the rest unchanged")
    neg_row: dict[str, Any] = {
        "segment": 0,
        "excerpt": "keep the rest unchanged",
        "kind": "negative",
        "change_kind": change_kind,
        "atomic": True,
        "depends_on": list(depends_on),
        "requested_edit": requested_edit,
        "polarity": "negative",
        "left_context": prompt[:rest_start],
        "right_context": prompt[rest_start + len("keep the rest unchanged") :],
        "role": role,
    }
    if negative_target is not None:
        neg_row["negative_target"] = negative_target
    body: dict[str, Any] = {
        "contract_version": "6",
        "stage": "requirement_planning",
        "coverage_complete": True,
        "source_selectors": [],
        "non_visual": [],
        "requirements": [
            {
                "segment": 0,
                "excerpt": "cat",
                "kind": "entity",
                "change_kind": "background",
                "atomic": True,
                "polarity": "affirmative",
                "left_context": prompt[:cat_start],
                "right_context": prompt[cat_start + 3 :],
                "role": "retained",
            },
            neg_row,
        ],
    }
    # Verify strict decoder vs repair-baseline decoder & skip decision.
    try:
        decode_planner_reply(body, "v16")
        strict_valid = True
    except ValidationError:
        strict_valid = False
    scope = _reply_negative_scopes(
        _env(prompt), json.dumps(body), 1_048_576, edit_instruction=False, wire_revision="v16"
    )
    valid_role = role == "negative" or (role == "preservation" and not requested_edit)
    expected_participantless = (
        negative_target == "predicate"
        and depends_on == ()
        and not requested_edit
        and change_kind != "text"
        and valid_role
    )
    # Omitted negative_target (decision 795): recoverable only with text or valid participant.
    expected_omitted_target = (
        negative_target is None
        and valid_role
        and (
            (depends_on == (0,) and (not requested_edit or change_kind == "object_remove"))
            or (depends_on == () and change_kind == "text" and False)  # no quoted string in excerpt
        )
    )
    expected_predicate_valid = (
        negative_target == "predicate"
        and depends_on == (0,)
        and valid_role
        and not requested_edit
        and change_kind != "text"
    )
    if (
        (strict_valid and not isinstance(negative_target, int) and negative_target != "text")
        or expected_predicate_valid
        or expected_participantless
        or expected_omitted_target
    ):
        assert scope.repair_skip_reason is None
    else:
        assert scope.repair_skip_reason == "planner_repair_skipped_undeclared_negative"


# RC-6 config and G29 gate tests


def _dev_payload() -> dict[str, Any]:
    return load_runtime_settings("configs/dev.yaml", ROOT).settings.model_dump(mode="python")


def test_automatic_plural_approval_override_and_refusal() -> None:
    committed = load_runtime_settings("configs/dev.yaml", ROOT).settings
    assert committed.correction is not None
    assert committed.correction.review.automatic_plural_approval == "refuse"

    enabled = _dev_payload()
    enabled["correction"]["review"]["automatic_plural_approval"] = "allow_all_within_limits"
    loaded = RuntimeSettings.model_validate(enabled)
    assert loaded.correction is not None
    assert loaded.correction.review.automatic_plural_approval == "allow_all_within_limits"

    missing = _dev_payload()
    del missing["correction"]["review"]["automatic_plural_approval"]
    with pytest.raises(ValidationError, match="automatic_plural_approval"):
        RuntimeSettings.model_validate(missing)

    for bad in (None, "allow", True, 1):
        invalid = _dev_payload()
        invalid["correction"]["review"]["automatic_plural_approval"] = bad
        with pytest.raises(ValidationError):
            RuntimeSettings.model_validate(invalid)


def _set_plural_policy(
    h: Any,
    policy: str,
    *,
    max_plural_candidates: int | None = None,
) -> None:
    settings_ = h.composition.resolved.settings
    review = settings_.correction.review.model_copy(update={"automatic_plural_approval": policy})
    preview = settings_.correction.support_preview
    if max_plural_candidates is not None:
        preview = preview.model_copy(update={"max_plural_candidates": max_plural_candidates})
    correction = settings_.correction.model_copy(
        update={"review": review, "support_preview": preview}
    )
    new_resolved = replace(
        h.composition.resolved,
        settings=settings_.model_copy(update={"correction": correction}),
    )
    h.composition = replace(
        h.composition,
        resolved=new_resolved,
    )


def _patch_scripted_auditor_plan(
    monkeypatch: pytest.MonkeyPatch,
    *,
    selection: RegionSelection,
    operation: EditOperationKind,
) -> None:
    from tests.unit import test_reviewed_fork as fork_module

    original_audit = fork_module.ScriptedAuditor.audit

    def wrapped_audit(self: Any, inv: Any) -> Any:
        execution = original_audit(self, inv)
        regions = tuple(
            region.model_copy(update={"selection": selection}) for region in execution.plan.regions
        )
        edits = tuple(
            edit.model_copy(update={"operation": operation}) for edit in execution.plan.edits
        )
        plan = execution.plan.model_copy(update={"regions": regions, "edits": edits})
        return replace(execution, plan=plan)

    monkeypatch.setattr(fork_module.ScriptedAuditor, "audit", wrapped_audit)


@pytest.mark.parametrize(
    ("policy", "sam_count", "max_plural", "expected_gate", "expected_reason"),
    [
        ("refuse", 3, 128, "G29", AUTOMATIC_PLURAL_APPROVAL_UNAVAILABLE),
        ("allow_all_within_limits", 3, 128, None, None),
        ("allow_all_within_limits", 4, 3, "G30", AUTOMATIC_SAM_REVIEW_REQUIRED),
    ],
)
@pytest.mark.asyncio
async def test_g29_automatic_plural_approval_policy_gates_all_selection(
    project_tmp: Path,
    project_root: Path,
    monkeypatch: pytest.MonkeyPatch,
    policy: str,
    sam_count: int,
    max_plural: int,
    expected_gate: str | None,
    expected_reason: str | None,
) -> None:
    from image_correction.reviewed_authorizations import ReviewedExecutionRegistry
    from tests.unit import test_automatic_mint as mint_tests

    _patch_scripted_auditor_plan(
        monkeypatch,
        selection=RegionSelection.ALL,
        operation=EditOperationKind.REMOVE,
    )
    h = await mint_tests.planned(project_tmp, project_root, monkeypatch)
    _set_plural_policy(h, policy, max_plural_candidates=max_plural)
    h.composition = replace(
        h.composition,
        registry=ReviewedExecutionRegistry(
            h.runtime.store,
            config_sha256=runtime_config_sha256(h.composition.resolved),
            resolved=h.composition.resolved,
        ),
    )
    sam = mint_tests.SamDouble(count=sam_count)
    try:
        if expected_gate is not None:
            with pytest.raises(AutomaticRefusal) as caught:
                mint_tests.mint(h, sam)
            assert (caught.value.gate_id, caught.value.reason_code) == (
                expected_gate,
                expected_reason,
            )
            if policy == "refuse":
                assert sam.calls == 0
            assert mint_tests.routes_of(h) == []
        else:
            result = mint_tests.mint(h, sam)
            assert sam.calls == 1
            assert result.authorization_ids
            stored = h.composition.registry.resolve(result.authorization_ids[0], actor_id="actor-1")
            evidence = stored.support_request.evidence
            assert evidence is not None
            # Verify the minted plural approval covers all 3 SAM candidates within limit.
            assert len(evidence.plural_candidates) == 1
            approval = next(iter(evidence.plural_candidates.values()))
            assert len(approval.candidate_ids) == sam_count
            assert approval.approve_envelope is False
    finally:
        await h.runtime.close()


@pytest.mark.asyncio
async def test_g29_enabled_still_refuses_multi_candidate_layout_changing_all_operation(
    project_tmp: Path,
    project_root: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from image_correction.contracts import CorrectionRequestV06
    from image_correction.reviewed_authorizations import ReviewedExecutionRegistry
    from tests.unit import test_automatic_mint as mint_tests
    from tests.unit import test_reviewed_fork as fork_module

    _patch_scripted_auditor_plan(
        monkeypatch,
        selection=RegionSelection.ALL,
        operation=EditOperationKind.INTERACTION,
    )
    mint_tests.automatic_fixture(monkeypatch)
    base_request = fork_module._planned_parent.__globals__["_v06_request"]

    def layout_request(source: bytes, *, output_dir: str) -> Any:
        base = base_request(source, output_dir=output_dir)
        payload = base.model_dump(mode="python")
        payload["policy"]["allow_layout_change"] = True
        return CorrectionRequestV06.model_validate(payload)

    base_runtime_settings = fork_module._planned_parent.__globals__["runtime_settings"]

    def layout_runtime_settings() -> Any:
        return replace(base_runtime_settings(), allow_layout_change=True)

    monkeypatch.setitem(fork_module._planned_parent.__globals__, "_v06_request", layout_request)
    monkeypatch.setitem(
        fork_module._planned_parent.__globals__, "runtime_settings", layout_runtime_settings
    )
    h = await fork_module._planned_parent(project_tmp, project_root, monkeypatch)
    _set_plural_policy(h, "allow_all_within_limits")
    preview = h.composition.resolved.settings.correction.support_preview.model_copy(
        update={"envelope_dilation_px": 0, "max_envelope_fraction": 0.99}
    )
    correction = h.composition.resolved.settings.correction.model_copy(
        update={"support_preview": preview}
    )
    h.composition = replace(
        h.composition,
        resolved=replace(
            h.composition.resolved,
            settings=h.composition.resolved.settings.model_copy(update={"correction": correction}),
        ),
    )
    h.composition = replace(
        h.composition,
        registry=ReviewedExecutionRegistry(
            h.runtime.store,
            config_sha256=runtime_config_sha256(h.composition.resolved),
            resolved=h.composition.resolved,
        ),
    )
    sam = mint_tests.SamDouble(count=2)
    try:
        with pytest.raises(AutomaticRefusal) as caught:
            mint_tests.mint(h, sam)
        assert caught.value.gate_id == "G36"
        assert caught.value.reason_code == "automatic_interaction_envelope_not_approved"
    finally:
        await h.runtime.close()
