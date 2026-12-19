"""CPU tests of the decision-295 F2 counted removal past selection: assembly, operator, config.

SAM responses and VLM selections are labelled doubles; no model, GPU or provider runs.
"""

from __future__ import annotations

import base64
import copy
import hashlib
import io
from dataclasses import replace
from datetime import UTC, datetime
from pathlib import Path
from types import SimpleNamespace
from typing import Any, cast

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st
from PIL import Image
from pydantic import ValidationError

import image_correction.correction_review_operator as operator_module
from image_correction.audit_plan import (
    AuditPlan,
    EditOperationKind,
    RegionKind,
    RegionSelection,
    RequirementStatus,
)
from image_correction.automatic_review import (
    AUTOMATIC_PLURAL_APPROVAL_UNAVAILABLE,
    AUTOMATIC_REVIEWER_ID,
    AUTOMATIC_SAM_REVIEW_REQUIRED,
    AutomaticRefusal,
)
from image_correction.config import (
    AutomaticCountRemovalSettings,
    RuntimeSettings,
    load_runtime_settings,
)
from image_correction.correction_pipeline import SupportStatus
from image_correction.correction_review_operator import _count_selection_approval
from image_correction.count_observation import CountBound
from image_correction.count_removal import (
    CountSelectionOutcome,
    bind_selection,
)
from image_correction.deterministic_composite import NATIVE_ONLY_PRESERVATION
from image_correction.editor_contracts import MaskTransport
from image_correction.evaluation_replay import canonical_plan_sha256
from image_correction.language_fields import CountReading, ledger_count_readings
from image_correction.masking import combine_masks
from image_correction.reviewed_authorizations import (
    ReviewedAuthorizationError,
    ReviewedExecutionRegistry,
)
from image_correction.support_assembly import assemble_correction_pipeline_input
from image_correction.support_preview import (
    CountSelectionApproval,
    FrozenSupportPreview,
    PluralCandidateApproval,
    create_support_preview,
)
from tests.support.count_model_context import explicit_count_models, removal_task  # noqa: F401
from tests.support.field_readings import (
    count_check_status,
    fielded_ledger,
    observe_count,
)
from tests.support.partial_off import without_partial_results
from tests.support.vlm_backend_profiles import bind_role_to_cloud, bind_used_roles
from tests.unit.test_count_removal import (
    COUNT_REGION,
    COUNTED,
    SIDE,
    T1_PROMPT,
    column_masks,
    count_plan,
    make_ledger,
    sam_candidates,
    t1_ledger,
)
from tests.unit.test_deterministic_composite import _strategy
from tests.unit.test_missing_object_placement import SAT, WRONG, validate_plan, verdicts
from tests.unit.test_support_assembly import SamExecutor, _capabilities, _mask, _request
from tests.unit.test_support_preview import settings as preview_settings

ROOT = Path(__file__).resolve().parents[2]
pytestmark = pytest.mark.usefixtures("explicit_count_models")
EVIDENCE = "e" * 64


def count_request(
    *,
    masks: tuple[bytes, ...] | None = None,
    selected: tuple[str, ...] = ("candidate-2",),
    plan: AuditPlan | None = None,
    capabilities: Any = None,
    approval_update: dict[str, Any] | None = None,
) -> tuple[Any, SamExecutor, FrozenSupportPreview]:
    """A frozen-preview support request whose count region carries a bound k-selection."""

    base = _request(selection="all", capabilities=capabilities)
    plan = plan or count_plan(t1_ledger(), T1_PROMPT)
    replay = base.reviewed_plan.model_copy(
        update={
            "plan": plan,
            "provenance": base.reviewed_plan.provenance.model_copy(
                update={"plan_sha256": canonical_plan_sha256(plan)}
            ),
        }
    )
    request = replace(
        base,
        reviewed_plan=replay,
        support_preview_settings=preview_settings(),
        evidence=replace(base.evidence, plan_sha256=canonical_plan_sha256(plan)),
    )
    executor = SamExecutor(masks if masks is not None else column_masks(3))
    payload = create_support_preview(request, executor, max_bytes=1_000_000)
    preview = FrozenSupportPreview.model_validate_json(payload, strict=True)
    assert preview.response is not None
    candidates = preview.response.results[0].candidates
    task = removal_task(
        plan,
        COUNT_REGION,
        candidates,
        width=SIDE,
        height=SIDE,
        tie_break_policy="refuse_ambiguous",
    )
    binding = bind_selection(
        task, selected, candidates, width=SIDE, height=SIDE, selection_evidence_sha256=EVIDENCE
    )
    selection = CountSelectionApproval.model_validate(
        {
            "requirement_id": binding.requirement_id,
            "selection_count": binding.selection_count,
            "selected_candidate_ids": binding.selected_candidate_ids,
            "selected_mask_sha256s": binding.selected_mask_sha256s,
            "union_mask_sha256": binding.union_mask_sha256,
            "request_sha256": binding.request_sha256,
            "selection_evidence_sha256": binding.selection_evidence_sha256,
        }
        | (approval_update or {})
    )
    approval = PluralCandidateApproval(
        region_id=COUNT_REGION,
        candidate_ids=preview.regions[0].candidate_ids,
        sam_response_sha256=preview.sam_response_sha256,
        approve_envelope=False,
        count_selection=selection,
    )
    evidence = replace(
        request.evidence,
        preview_artifact_id="preview-1",
        preview_sha256=hashlib.sha256(payload).hexdigest(),
        plural_candidates={COUNT_REGION: approval},
    )
    return (
        replace(
            request,
            evidence=evidence,
            frozen_support_preview=payload,
            count_removal_tie_break_policy="refuse_ambiguous",
        ),
        executor,
        preview,
    )


def assemble(request: Any, strategy: Any = NATIVE_ONLY_PRESERVATION) -> Any:
    return assemble_correction_pipeline_input(
        request, preservation_strategy=strategy, host_contact_base_fraction=1.0
    )


def test_import_origin_is_the_worktree() -> None:
    import image_correction

    assert Path(image_correction.__file__).resolve().parent == ROOT / "src" / "image_correction"


def test_assembly_edits_exactly_the_selected_union_from_the_frozen_response() -> None:
    request, executor, preview = count_request()
    work = assemble(request)
    assert work.support_status is SupportStatus.READY, work.support_reason_code
    # No live SAM call: the frozen response is the only instance source.
    assert executor.calls == 1
    assert preview.response is not None
    masks = {
        item.candidate_id: base64.b64decode(item.mask_png_base64)
        for item in preview.response.results[0].candidates
    }
    selected = combine_masks((masks["candidate-2"],), width=SIDE, height=SIDE).sha256
    everything = combine_masks(tuple(masks.values()), width=SIDE, height=SIDE).sha256
    assert work.edit_request.native_mask.image.descriptor.sha256 == selected != everything


@pytest.mark.parametrize(
    "update,code",
    [
        ({"request_sha256": "f" * 64}, "count_selection_request_mismatch"),
        ({"union_mask_sha256": "f" * 64}, "count_selection_union_mismatch"),
        ({"selected_mask_sha256s": ("f" * 64,)}, "count_selection_mask_mismatch"),
        ({"requirement_id": "q-other"}, "count_selection_requirement_mismatch"),
        # Another real instance id: its recomputed mask digest differs from the approved one.
        ({"selected_candidate_ids": ("candidate-1",)}, "count_selection_mask_mismatch"),
    ],
)
def test_a_tampered_selection_never_edits(update: dict[str, Any], code: str) -> None:
    request, _, _ = count_request(approval_update=update)
    work = assemble(request)
    assert (work.support_status, work.support_reason_code) == (SupportStatus.NEEDS_REVIEW, code)


def test_a_selection_naming_no_frozen_instance_is_refused_at_construction() -> None:
    with pytest.raises(ValueError, match="proper subset"):
        count_request(approval_update={"selected_candidate_ids": ("candidate-9",)})


def test_a_selection_bound_to_another_plan_never_edits() -> None:
    # Same k, ids and masks; only the keep requirement differs, so the request digest does.
    prompt = "two cups, the red cup on the shelf"
    ledger = make_ledger(
        prompt,
        [("count", "two cups"), ("entity", "cups"), ("relation", "the red cup on the shelf")],
        max_excerpt_units=8,
        participants={0: (1,)},
    )
    ledger = fielded_ledger(
        ledger,
        ("en",),
        readings={
            ledger.requirements[0].id: CountReading("total", 2, None, "single", False, "cups"),
        },
        max_quote_characters=64,
    )
    other, _, _ = count_request(plan=count_plan(ledger, prompt))
    request, _, _ = count_request()
    stolen = request.evidence.plural_candidates[COUNT_REGION].model_copy(
        update={"count_selection": other.evidence.plural_candidates[COUNT_REGION].count_selection}
    )
    request = replace(
        request, evidence=replace(request.evidence, plural_candidates={COUNT_REGION: stolen})
    )
    work = assemble(request)
    assert (work.support_status, work.support_reason_code) == (
        SupportStatus.NEEDS_REVIEW,
        "count_selection_request_mismatch",
    )


def test_a_count_region_without_its_selection_or_a_plain_region_with_one_refuses() -> None:
    request, _, _ = count_request()
    bare = request.evidence.plural_candidates[COUNT_REGION].model_copy(
        update={"count_selection": None}
    )
    missing = replace(
        request, evidence=replace(request.evidence, plural_candidates={COUNT_REGION: bare})
    )
    assert assemble(missing).support_reason_code == "count_selection_approval_mismatch"
    # The same approval on an ``all`` region (G29 plural) is never a count selection.
    plan = request.reviewed_plan.plan
    regions = tuple(
        item.model_copy(update={"selection": RegionSelection.ALL}) for item in plan.regions
    )
    altered = plan.model_copy(update={"regions": regions})
    replay = request.reviewed_plan.model_copy(
        update={
            "plan": altered,
            "provenance": request.reviewed_plan.provenance.model_copy(
                update={"plan_sha256": canonical_plan_sha256(altered)}
            ),
        }
    )
    plural = replace(request, reviewed_plan=replay)
    assert assemble(plural).support_status is not SupportStatus.READY


@pytest.mark.parametrize("transport", [MaskTransport.VISUAL_HINT, MaskTransport.NONE])
def test_a_route_without_a_native_mask_refuses_by_name(transport: MaskTransport) -> None:
    request, _, _ = count_request(capabilities=_capabilities(transport))
    work = assemble(request)
    assert work.support_status is SupportStatus.UNSUPPORTED
    assert work.support_reason_code in {
        "count_removal_mask_unsupported",
        "mask_transport_unavailable",
    }
    if transport is MaskTransport.VISUAL_HINT:
        assert work.support_reason_code == "count_removal_mask_unsupported"


def test_a_dilated_composite_mask_refuses() -> None:
    request, _, _ = count_request()
    work = assemble(request, replace(_strategy(), mask_dilation_px=1))
    assert (work.support_status, work.support_reason_code) == (
        SupportStatus.UNSUPPORTED,
        "count_removal_dilation_forbidden",
    )


def test_the_approval_is_a_proper_subset_without_an_envelope() -> None:
    request, _, _ = count_request()
    approval = request.evidence.plural_candidates[COUNT_REGION]
    assert approval.count_selection is not None
    data = dict(approval)
    with pytest.raises(ValueError, match="proper subset"):
        PluralCandidateApproval(**(data | {"approve_envelope": True}))
    everything = data | {"candidate_ids": approval.count_selection.selected_candidate_ids}
    with pytest.raises(ValueError, match="proper subset"):
        PluralCandidateApproval(**everything)
    selection = dict(approval.count_selection)
    with pytest.raises(ValueError, match="k sorted unique"):
        CountSelectionApproval(**(selection | {"selection_count": 2}))
    # An approval without a count selection keeps its pre-F2 canonical bytes.
    plain = approval.model_copy(update={"count_selection": None})
    assert "count_selection" not in plain.model_dump(mode="json")


def mixed(request: Any, kind: str = "global") -> Any:
    """The same bound request whose plan also carries another edit (validator bypassed).

    ``model_copy`` skips validation on purpose: it stands for a plan that reached assembly
    without the schema-0.7 rule, so the assembly defense is tested on its own.
    """

    plan = request.reviewed_plan.plan
    (counted,) = plan.edits
    other_id = next(item.id for item in plan.requirements if item.id not in counted.requirement_ids)
    region = plan.regions[0].model_copy(
        update={
            "id": "region_other",
            "kind": RegionKind(kind),
            "selection": None if kind == "global" else RegionSelection.ALL,
            "selection_count": None,
            "target_entity_ids": () if kind == "global" else plan.regions[0].target_entity_ids,
            "sam_text": None if kind == "global" else "red cup",
        }
    )
    edit = counted.model_copy(
        update={
            "id": "edit_other",
            "requirement_ids": (other_id,),
            "operation": EditOperationKind.GLOBAL
            if kind == "global"
            else EditOperationKind.ATTRIBUTE,
            "target_entity_ids": region.target_entity_ids,
            "region_ids": (region.id,),
        }
    )
    altered = plan.model_copy(
        update={"regions": (*plan.regions, region), "edits": (*plan.edits, edit)}
    )
    digest = canonical_plan_sha256(altered)
    replay = request.reviewed_plan.model_copy(
        update={
            "plan": altered,
            "provenance": request.reviewed_plan.provenance.model_copy(
                update={"plan_sha256": digest}
            ),
        }
    )
    return replace(
        request, reviewed_plan=replay, evidence=replace(request.evidence, plan_sha256=digest)
    )


@pytest.mark.parametrize(
    "kind,code",
    [
        ("global", "global_edit_not_permitted"),
        ("existing", "plural_candidate_approval_incomplete"),
    ],
)
def test_an_unapproved_second_edit_refuses_by_its_own_name(kind: str, code: str) -> None:
    # Decision 302b: no mixed-plan refusal remains; the other edit's own missing approval
    # still keeps the request away from the editor.
    request, _, _ = count_request()
    work = assemble(mixed(request, kind))
    assert work.support_reason_code == code
    assert work.edit_request is None


OTHER_REGION = "region_target_0"


class PerQuerySam(SamExecutor):
    """Labelled SAM double: one scripted mask set per query id of the batched request."""

    def __init__(self, masks: dict[str, tuple[bytes, ...]]) -> None:
        super().__init__(())
        self.by_query = masks

    def response_for(self, work_item):  # type: ignore[no-untyped-def]
        from image_correction.sam3_contracts import SamQueryResult, SamResponse
        from tests.unit.test_support_assembly import _sam_provenance

        results = []
        for number, query in enumerate(work_item.request.queries):
            # Candidate ids stay unique across the response (query n uses ``cand-n..``).
            candidates = tuple(
                item.model_copy(update={"candidate_id": f"cand-{number}{index + 1}"})
                for index, item in enumerate(
                    sam_candidates(self.by_query[query.query_id], query.query_id)
                )
            )
            results.append(
                SamQueryResult(query_id=query.query_id, status=self.status, candidates=candidates)
            )
        return SamResponse(
            request_id=work_item.request.request_id,
            image_id=work_item.request.image_id,
            results=tuple(results),
            provenance=_sam_provenance(),
        )


def mixed_count_request(other_mask: bytes, *, selected: tuple[str, ...] = ("cand-02",)) -> Any:
    """A count removal plus an approved local edit of the red cup, from one frozen preview."""

    from image_correction.audit_plan import RegionSelection
    from image_correction.observation_audit import EditProposal, assemble_audit_plan

    ledger = t1_ledger()
    other = EditProposal(
        "existing_object",
        "red cup",
        EditOperationKind.ATTRIBUTE,
        "Make the red cup blue.",
        selection=RegionSelection.ALL,
    )
    plan = validate_plan(
        assemble_audit_plan(
            ledger=ledger, verdicts=verdicts(WRONG, SAT, WRONG), proposals={0: COUNTED, 2: other}
        ),
        T1_PROMPT,
    )
    base = _request(selection="all")
    digest = canonical_plan_sha256(plan)
    replay = base.reviewed_plan.model_copy(
        update={
            "plan": plan,
            "provenance": base.reviewed_plan.provenance.model_copy(update={"plan_sha256": digest}),
        }
    )
    request = replace(
        base,
        reviewed_plan=replay,
        support_preview_settings=preview_settings(),
        evidence=replace(base.evidence, plan_sha256=digest),
    )
    executor = PerQuerySam({COUNT_REGION: column_masks(3), OTHER_REGION: (other_mask,)})
    payload = create_support_preview(request, executor, max_bytes=1_000_000)
    preview = FrozenSupportPreview.model_validate_json(payload, strict=True)
    assert preview.response is not None
    found = {item.query_id: item.candidates for item in preview.response.results}
    task = removal_task(
        plan,
        COUNT_REGION,
        found[COUNT_REGION],
        width=SIDE,
        height=SIDE,
        readings=ledger_count_readings(ledger),
        tie_break_policy="refuse_ambiguous",
    )
    binding = bind_selection(
        task,
        selected,
        found[COUNT_REGION],
        width=SIDE,
        height=SIDE,
        selection_evidence_sha256=EVIDENCE,
    )
    approvals = {
        item.region_id: PluralCandidateApproval(
            region_id=item.region_id,
            candidate_ids=item.candidate_ids,
            sam_response_sha256=preview.sam_response_sha256,
            approve_envelope=False,
            count_selection=(
                CountSelectionApproval.model_validate(
                    {name: getattr(binding, name) for name in CountSelectionApproval.model_fields}
                )
                if item.region_id == COUNT_REGION
                else None
            ),
        )
        for item in preview.regions
    }
    evidence = replace(
        request.evidence,
        preview_artifact_id="preview-1",
        preview_sha256=hashlib.sha256(payload).hexdigest(),
        plural_candidates=approvals,
    )
    return (
        replace(
            request,
            evidence=evidence,
            frozen_support_preview=payload,
            count_removal_tie_break_policy="refuse_ambiguous",
        ),
        preview,
    )


def test_a_mixed_count_plan_edits_the_count_union_and_an_overlapping_region() -> None:
    # Decision 302b: the removal shares one editor request with another edit, even when
    # that edit's region covers a kept instance (column 0) and the removed one (column 1);
    # no overlap guard moves it. The kept instance is the verifier's to check.
    other = _mask((0, 0, 2, 4))
    request, _ = mixed_count_request(other)
    work = assemble(request)
    assert work.support_status is SupportStatus.READY, work.support_reason_code
    removed = column_masks(3)[1]
    expected = combine_masks((removed, other), width=SIDE, height=SIDE)
    assert work.edit_request.native_mask.image.descriptor.sha256 == expected.sha256
    assert [item.edit_id for item in work.edit_request.edits] == [
        "edit_requirement_0",
        "edit_requirement_2",
    ]


@settings(max_examples=40, deadline=None)
@given(
    total=st.integers(min_value=1, max_value=3),
    surplus=st.integers(min_value=1, max_value=3),
    mixed_kind=st.sampled_from((None, "global", "existing")),
    data=st.data(),
)
def test_assembly_edits_only_the_approved_k_property(
    total: int, surplus: int, mixed_kind: str | None, data: Any
) -> None:
    # Decision 130 invariant: the edit mask is exactly the union of the approved k
    # instances; a plan that mixes in another, unapproved edit edits nothing (decision
    # 302b: the refusal is that edit's own, never a mixed-plan refusal).
    words = {1: "one", 2: "two", 3: "three"}
    prompt = f"{words[total]} cups, the red cup on the table"
    observed = total + surplus
    ids = tuple(f"candidate-{index + 1}" for index in range(observed))
    selected = tuple(
        sorted(
            data.draw(
                st.lists(st.sampled_from(ids), min_size=surplus, max_size=surplus, unique=True)
            )
        )
    )
    request, _, preview = count_request(
        plan=count_plan(t1_ledger(prompt, f"{words[total]} cups", total=total), prompt, k=surplus),
        masks=column_masks(observed),
        selected=selected,
    )
    if mixed_kind is not None:
        work = assemble(mixed(request, mixed_kind))
        assert work.support_status is not SupportStatus.READY and work.edit_request is None
        return
    work = assemble(request)
    assert work.support_status is SupportStatus.READY
    assert preview.response is not None
    chosen = tuple(
        base64.b64decode(item.mask_png_base64)
        for item in preview.response.results[0].candidates
        if item.candidate_id in selected
    )
    union = combine_masks(chosen, width=SIDE, height=SIDE)
    native = work.edit_request.native_mask.image
    assert native.descriptor.sha256 == union.sha256
    # Pixel form of the same invariant: no edited pixel lies outside the approved union.
    edited = Image.open(io.BytesIO(native.data)).convert("L")
    allowed = Image.open(io.BytesIO(union.png)).convert("L")
    assert all(
        not edited.getpixel((x, y)) or allowed.getpixel((x, y))
        for y in range(SIDE)
        for x in range(SIDE)
    )


def _preview_double(candidates: Any, region_id: str = COUNT_REGION) -> Any:
    # Labelled double: ``_count_selection_approval`` reads only ``response.results``.
    result = SimpleNamespace(query_id=region_id, candidates=candidates)
    return SimpleNamespace(response=SimpleNamespace(results=(result,)))


# A real ledger (no checked fields, so the word grammar keeps reading): the approval derives its
# count carrier from it.
LEDGER = t1_ledger()


def _approve(selector: Any, *, candidates: Any = None, region_id: str = COUNT_REGION) -> Any:
    candidates = candidates if candidates is not None else sam_candidates(column_masks(3))
    return _count_selection_approval(
        count_plan(t1_ledger(), T1_PROMPT),
        LEDGER,
        COUNT_REGION,
        _preview_double(candidates, region_id),
        selector,
        width=SIDE,
        height=SIDE,
        deadline_seconds=37.5,
        tie_break_policy="refuse_ambiguous",
    )


def test_operator_binds_the_vlm_selection_to_ids_masks_and_request() -> None:
    seen: list[tuple[Any, Any, float]] = []

    def selector(task: Any, ledger: Any, deadline: float) -> Any:
        seen.append((task, ledger, deadline))
        return CountSelectionOutcome(("cand-03",), None), EVIDENCE

    approval = _approve(selector)
    task, ledger, deadline = seen[0]
    assert (ledger, deadline, task.selection_count) == (LEDGER, 37.5, 1)
    assert approval.selected_candidate_ids == ("cand-03",)
    assert approval.selected_mask_sha256s == (task.mask_sha256s[2],)
    assert approval.request_sha256 == task.request_sha256
    assert approval.selection_evidence_sha256 == EVIDENCE
    assert (
        approval.union_mask_sha256
        == combine_masks((_mask((2, 0, 3, SIDE)),), width=SIDE, height=SIDE).sha256
    )


@pytest.mark.parametrize(
    "reply,reason",
    [
        (
            (CountSelectionOutcome(None, "count_removal_selection_ambiguous"), EVIDENCE),
            "automatic_count_removal_selection_ambiguous",
        ),
        (
            (CountSelectionOutcome(None, "count_removal_visible_unknown"), EVIDENCE),
            "automatic_count_removal_visible_unknown",
        ),
        (
            (CountSelectionOutcome(None, "Not A Safe Code!"), EVIDENCE),
            AUTOMATIC_PLURAL_APPROVAL_UNAVAILABLE,
        ),
        ((CountSelectionOutcome(None, None), EVIDENCE), "automatic_count_removal_selection_failed"),
        (
            (CountSelectionOutcome(("cand-01",), None), None),
            "automatic_count_removal_selection_failed",
        ),
        (
            (CountSelectionOutcome(("cand-01", "cand-02"), None), EVIDENCE),
            "automatic_count_removal_selection_invalid",
        ),
        (
            (CountSelectionOutcome(("cand-09",), None), EVIDENCE),
            "automatic_count_removal_selection_invalid",
        ),
    ],
)
def test_operator_refuses_every_unbound_selection_at_g29(reply: Any, reason: str) -> None:
    with pytest.raises(AutomaticRefusal) as caught:
        _approve(lambda *_args: reply)
    assert (caught.value.gate_id, caught.value.reason_code) == ("G29", reason)


def test_operator_proceeds_on_kept_overlap_and_refuses_untyped_trigger_and_absence() -> None:
    def never(*_args: Any) -> Any:
        raise AssertionError("the VLM must not be asked")

    # Decision 307: two instances share a pixel; the removal is still approved and the
    # editor runs, so a lost kept cup is caught by the count verification instead.
    first = _mask((0, 0, 2, SIDE))
    merged = sam_candidates((first, _mask((1, 0, 3, SIDE)), _mask((5, 0, 6, SIDE))))
    approval = _approve(
        lambda *_args: (CountSelectionOutcome(("cand-01",), None), EVIDENCE), candidates=merged
    )
    assert approval.selected_candidate_ids == ("cand-01",)
    assert approval.union_mask_sha256 == combine_masks((first,), width=SIDE, height=SIDE).sha256
    reading = CountReading("total", 2, None, "single", False, "cups")
    lost = observe_count("two cups", CountBound.EXACT, 2, 1, ("cups",), reading=reading)
    satisfied = RequirementStatus.SATISFIED
    assert (
        count_check_status(satisfied, "two cups", lost, ("cups",), reading=reading) is not satisfied
    )
    # Two visible for "two cups" is no surplus: no selection call is spent.
    with pytest.raises(AutomaticRefusal) as exact:
        _approve(never, candidates=sam_candidates(column_masks(2)))
    assert exact.value.gate_id == "G29"
    with pytest.raises(AutomaticRefusal) as absent:
        _approve(never, region_id="region-other")
    assert (absent.value.gate_id, absent.value.reason_code) == (
        "G30",
        AUTOMATIC_SAM_REVIEW_REQUIRED,
    )


def _authorization(request: Any) -> Any:
    return SimpleNamespace(support_request=request)


@pytest.mark.parametrize("reviewer", ["reviewer-1", "automatic-mode-not"])
def test_a_counted_removal_is_authorized_only_by_the_automatic_reviewer(
    reviewer: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    import image_correction.reviewed_authorizations as authorizations

    def stored_preview(*_args: Any) -> bytes:
        raise ValueError("labelled double: no store in this unit test")

    monkeypatch.setattr(authorizations, "load_stored_preview", stored_preview)
    request, _, _ = count_request()
    human = replace(request, evidence=replace(request.evidence, reviewed_by=reviewer))
    registry = object.__new__(ReviewedExecutionRegistry)
    registry._store = None  # type: ignore[assignment]  # labelled double: the read is patched
    with pytest.raises(ReviewedAuthorizationError, match="count selection is automatic only"):
        registry._validate_support_evidence(_authorization(human), {})
    automatic = replace(
        request, evidence=replace(request.evidence, reviewed_by=AUTOMATIC_REVIEWER_ID)
    )
    # Past the count rule the frozen-preview store check runs (the labelled double refuses).
    with pytest.raises(ReviewedAuthorizationError, match="frozen support changed"):
        registry._validate_support_evidence(_authorization(automatic), {})


def _dev_review() -> dict[str, Any]:
    return load_runtime_settings("configs/dev.yaml", ROOT).settings.model_dump(mode="python")


def test_the_committed_default_is_on_with_explicit_values() -> None:
    settings_ = load_runtime_settings("configs/dev.yaml", ROOT).settings
    assert settings_.correction is not None
    count = settings_.correction.review.automatic_count_removal
    assert count is not None and count.enabled
    assert (count.request_timeout_seconds, count.max_schema_repairs, count.tie_break_policy) == (
        120.0,
        1,
        "refuse_ambiguous",
    )
    assert {
        "enabled",
        "request_timeout_seconds",
        "max_schema_repairs",
        "tie_break_policy",
    } <= count.model_fields_set


def test_a_non_default_override_reaches_the_settings() -> None:
    payload = _dev_review()
    payload["correction"]["review"]["automatic_count_removal"] = {
        "enabled": False,
        "request_timeout_seconds": 45.5,
        "max_schema_repairs": 0,
        "tie_break_policy": "select_eligible",
    }
    loaded = RuntimeSettings.model_validate(payload)
    assert loaded.correction is not None
    count = loaded.correction.review.automatic_count_removal
    assert count is not None
    assert (
        count.enabled,
        count.request_timeout_seconds,
        count.max_schema_repairs,
        count.tie_break_policy,
    ) == (
        False,
        45.5,
        0,
        "select_eligible",
    )


@pytest.mark.parametrize(
    "field,value",
    [
        ("request_timeout_seconds", 0.0),
        ("request_timeout_seconds", float("nan")),
        ("request_timeout_seconds", float("inf")),
        ("request_timeout_seconds", "30"),
        ("max_schema_repairs", 2),
        ("max_schema_repairs", -1),
        ("max_schema_repairs", True),
        ("enabled", "yes"),
        ("unknown_key", 1),
    ],
)
def test_invalid_values_are_refused(field: str, value: object) -> None:
    payload = _dev_review()
    payload["correction"]["review"]["automatic_count_removal"][field] = value
    with pytest.raises(ValueError):
        RuntimeSettings.model_validate(payload)


@pytest.mark.parametrize("value", [600.5, 1e9, 1e18])
def test_request_timeout_has_no_source_ceiling(value: float) -> None:
    payload = _dev_review()
    payload["correction"]["review"]["automatic_count_removal"]["request_timeout_seconds"] = value
    settings = RuntimeSettings.model_validate(payload)
    assert settings.correction is not None
    count = settings.correction.review.automatic_count_removal
    assert count is not None and count.request_timeout_seconds == value


def test_missing_values_are_refused_never_defaulted() -> None:
    for field in ("enabled", "request_timeout_seconds", "max_schema_repairs", "tie_break_policy"):
        payload = _dev_review()
        del payload["correction"]["review"]["automatic_count_removal"][field]
        with pytest.raises(ValueError):
            RuntimeSettings.model_validate(payload)


def test_the_switch_needs_automatic_mode_and_the_observation_first_qwen_audit() -> None:
    payload = _dev_review()
    review = payload["correction"]["review"]
    review["mode"] = "always_review"
    without_partial_results(payload)
    for key in (
        "automatic_protected_evidence",
        "automatic_global_pass",
        "automatic_plural_approval",
        "automatic_add",
    ):
        review.pop(key)
    payload["placement_planning"]["max_placements_per_audit"] = 1
    with pytest.raises(ValueError, match="automatic_count_removal review settings require"):
        RuntimeSettings.model_validate(payload)
    protocol = _dev_review()
    protocol["requirement_planner"]["audit_protocol"] = "full_audit_plan_v06"
    protocol["placement_planning"] = None
    protocol["correction"]["review"]["automatic_add"]["enabled"] = False
    with pytest.raises(ValueError, match="requires the observation_first_v1 audit"):
        RuntimeSettings.model_validate(protocol)
    # Switched off, the legacy protocol is accepted again (the gate is the switch).
    off = copy.deepcopy(protocol)
    off["correction"]["review"]["automatic_count_removal"]["enabled"] = False
    RuntimeSettings.model_validate(off)


def test_the_switch_loads_with_a_claude_audit_provider() -> None:
    # Decision 555: the counted-removal selection is an audit call like the others, so it runs on
    # a Claude audit (counted in the Claude ledger, role ``audit``) exactly as on the local one.
    payload = load_runtime_settings("configs/dev.yaml", ROOT).settings.model_dump(mode="python")
    assert payload["correction"]["review"]["automatic_count_removal"]["enabled"] is True
    payload["policy"]["allow_cloud"] = True
    payload["claude"]["enabled"] = True
    payload["claude"]["roles"]["audit"]["enabled"] = True
    payload["requirement_planner"]["audit_provider_id"] = "claude"
    bind_role_to_cloud(payload, "audit", "claude")
    payload["correction"]["review"]["automatic_add"]["post_edit_verification"]["verifiers"] = [
        {"provider_id": "local", "model_id": payload["verification"]["model_id"]}
    ]
    settings_ = RuntimeSettings.model_validate(bind_used_roles(payload))
    assert settings_.requirement_planner is not None
    assert settings_.requirement_planner.audit_provider_id == "claude"


def test_the_switch_still_needs_the_observation_first_audit_with_a_cloud_provider() -> None:
    payload = load_runtime_settings("configs/dev.yaml", ROOT).settings.model_dump(mode="python")
    payload["policy"]["allow_cloud"] = True
    payload["claude"]["enabled"] = True
    payload["claude"]["roles"]["audit"]["enabled"] = True
    payload["requirement_planner"]["audit_provider_id"] = "claude"
    payload["requirement_planner"]["audit_protocol"] = "full_audit_plan_v06"
    with pytest.raises(ValidationError, match="observation_first_v1"):
        RuntimeSettings.model_validate(payload)


def _with_count_settings(h: Any, count: AutomaticCountRemovalSettings | None) -> None:
    # Labelled setup: the validated automatic fixture with only the F2 switch replaced.
    settings_ = h.composition.resolved.settings
    review = settings_.correction.review.model_copy(update={"automatic_count_removal": count})
    correction = settings_.correction.model_copy(update={"review": review})
    h.composition = replace(
        h.composition,
        resolved=replace(
            h.composition.resolved,
            settings=settings_.model_copy(update={"correction": correction}),
        ),
    )


def _counted(region: Any) -> Any:
    return region.model_copy(update={"selection": RegionSelection.COUNT})


ON = AutomaticCountRemovalSettings(
    enabled=True,
    request_timeout_seconds=120.0,
    max_schema_repairs=1,
    tie_break_policy="refuse_ambiguous",
)


@pytest.mark.parametrize(
    "count,with_selector",
    [
        (ON, False),
        (None, True),
        (ON.model_copy(update={"enabled": False}), True),
    ],
)
@pytest.mark.asyncio
async def test_the_mint_refuses_a_count_region_unless_switched_on_with_a_selector(
    project_tmp: Path,
    project_root: Path,
    monkeypatch: pytest.MonkeyPatch,
    count: AutomaticCountRemovalSettings | None,
    with_selector: bool,
) -> None:
    from tests.unit import test_automatic_mint as mint_tests

    def never(*_args: Any) -> Any:
        raise AssertionError("the VLM must not be asked")

    h = await mint_tests.planned(project_tmp, project_root, monkeypatch)
    _with_count_settings(h, count)
    sam = mint_tests.SamDouble(count=3)
    monkeypatch.setattr(
        operator_module,
        "_durable_review_bundle",
        mint_tests._mutated_bundle(operator_module._durable_review_bundle, _counted),
    )
    try:
        with pytest.raises(AutomaticRefusal) as caught:
            operator_module.register_automatic_plan(
                h.composition,
                h.parent_id,
                evaluated_at=datetime.now(UTC),
                sam_executor=sam,
                count_selector=never if with_selector else None,
            )
        assert (caught.value.gate_id, caught.value.reason_code) == (
            "G29",
            AUTOMATIC_PLURAL_APPROVAL_UNAVAILABLE,
        )
        assert sam.calls == 0 and mint_tests.routes_of(h) == []
    finally:
        await h.runtime.close()


def _never(*_args: Any) -> Any:
    raise AssertionError("the VLM must not be asked")


@pytest.mark.asyncio
async def test_a_placement_job_never_carries_a_counted_removal(
    project_tmp: Path, project_root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Review F-03: the placement-job half of the G29 gate, with the switch on and a selector.
    from tests.unit import test_automatic_mint as mint_tests

    h = await mint_tests.planned(project_tmp, project_root, monkeypatch)
    _with_count_settings(h, ON)
    # Labelled double: the registry reports an automatic placement job.
    facts = SimpleNamespace(derived=SimpleNamespace(host_region_ids=frozenset()))
    monkeypatch.setattr(
        ReviewedExecutionRegistry, "automatic_placement_facts", lambda *_a, **_k: facts
    )
    monkeypatch.setattr(
        operator_module,
        "_durable_review_bundle",
        mint_tests._mutated_bundle(operator_module._durable_review_bundle, _counted),
    )
    sam = mint_tests.SamDouble(count=3)
    try:
        with pytest.raises(AutomaticRefusal) as caught:
            operator_module.register_automatic_plan(
                h.composition,
                h.parent_id,
                evaluated_at=datetime.now(UTC),
                sam_executor=sam,
                count_selector=_never,
            )
        assert (caught.value.gate_id, caught.value.reason_code) == (
            "G29",
            AUTOMATIC_PLURAL_APPROVAL_UNAVAILABLE,
        )
        assert sam.calls == 0 and mint_tests.routes_of(h) == []
    finally:
        await h.runtime.close()


@pytest.mark.parametrize("lost_grant", [False, True])
@pytest.mark.asyncio
async def test_a_resume_holding_every_route_grant_spends_no_sam_or_selection(
    project_tmp: Path, project_root: Path, monkeypatch: pytest.MonkeyPatch, lost_grant: bool
) -> None:
    # Review F4: the grants of this exact bundle and config already exist, so the resume
    # reuses them; a grant that vanishes after that check is refused, never re-derived.
    from tests.unit import test_automatic_mint as mint_tests

    h = await mint_tests.planned(project_tmp, project_root, monkeypatch)
    _with_count_settings(h, ON)
    # The registry binds the config hash of the switched-on settings (as `planned` does).
    resolved = h.composition.resolved
    h.composition = replace(
        h.composition,
        registry=ReviewedExecutionRegistry(
            h.runtime.store,
            config_sha256=mint_tests.runtime_config_sha256(resolved),
            resolved=resolved,
        ),
    )
    try:
        first = operator_module.register_automatic_plan(
            h.composition,
            h.parent_id,
            evaluated_at=datetime.now(UTC),
            sam_executor=mint_tests.SamDouble(count=1),
        )
        # Labelled setup: the same stored bundle now reads as a counted removal.
        monkeypatch.setattr(
            operator_module,
            "_durable_review_bundle",
            mint_tests._mutated_bundle(operator_module._durable_review_bundle, _counted),
        )
        store_type = type(h.runtime.store)
        if lost_grant:
            real = store_type.authorization_for_job_route
            seen: list[int] = []

            def vanishing(self: Any, job_id: str, service_id: str) -> Any:
                seen.append(1)
                return real(self, job_id, service_id) if len(seen) == 1 else None

            monkeypatch.setattr(store_type, "authorization_for_job_route", vanishing)
        sam = mint_tests.SamDouble(fail=True)
        if lost_grant:
            with pytest.raises(AutomaticRefusal) as caught:
                operator_module.register_automatic_plan(
                    h.composition,
                    h.parent_id,
                    evaluated_at=datetime.now(UTC),
                    sam_executor=sam,
                    count_selector=_never,
                )
            assert (caught.value.gate_id, caught.value.reason_code) == (
                "G36",
                "automatic_authorization_refused",
            )
        else:
            again = operator_module.register_automatic_plan(
                h.composition,
                h.parent_id,
                evaluated_at=datetime.now(UTC),
                sam_executor=sam,
                count_selector=_never,
            )
            assert again.authorization_ids == first.authorization_ids
        assert sam.calls == 0 and len(mint_tests.routes_of(h)) == 1
    finally:
        await h.runtime.close()


@pytest.mark.parametrize(
    ("where", "error"),
    [
        ("store", OSError("labelled disk failure")),
        ("store", "store_error"),
        ("assets", "runtime_error"),
        ("assets", OSError("labelled source read failure")),
    ],
)
def test_an_unreadable_store_or_source_is_a_named_selection_failure(where: str, error: Any) -> None:
    # Review F6: an I/O or store failure inside the production selector is a named
    # selection failure (G29 at the mint), never an unmapped exception.
    from image_correction.audit_service import QwenAuditService
    from image_correction.correction_jobs import CorrectionArtifactKind, CorrectionJobStoreError
    from image_correction.correction_production import _count_selector
    from image_correction.correction_runtime import CorrectionRuntimeError

    failure = {
        "store_error": CorrectionJobStoreError("labelled store failure"),
        "runtime_error": CorrectionRuntimeError("labelled runtime failure"),
    }.get(error, error)

    def broken(*_args: Any, **_kwargs: Any) -> Any:
        raise failure

    source = SimpleNamespace(kind=CorrectionArtifactKind.SOURCE_IMAGE, artifact_id="source-1")
    store = SimpleNamespace(
        artifacts_for_job=broken if where == "store" else (lambda _job_id: [source]),
        artifact_path=broken,
    )
    # Labelled doubles: an uninitialised auditor of the exact type; it is never called.
    runtime = SimpleNamespace(store=store, load_request_assets=broken)
    requirement_runtime = SimpleNamespace(auditor=object.__new__(QwenAuditService))
    select = _count_selector(cast(Any, runtime), cast(Any, requirement_runtime), "job-1")
    outcome, evidence = select(cast(Any, None), cast(Any, None), 40.0)
    assert (outcome.selected_candidate_ids, outcome.refusal, evidence) == (
        None,
        "count_removal_selection_failed",
        None,
    )


def test_count_removal_dilation_scope_admits_remove_only_and_refuses_all() -> None:
    from dataclasses import replace

    from image_correction.deterministic_composite import (
        CandidateColorMetadata,
        PreservationStrategy,
        PreservationStrategyName,
    )

    request, _, _ = count_request()
    all_scope = PreservationStrategy(
        name=PreservationStrategyName.DETERMINISTIC_COMPOSITE,
        inner_feather_px=0,
        png_compress_level=6,
        max_final_bytes=1 << 20,
        max_image_pixels=1 << 20,
        max_feather_pixel_passes=1 << 30,
        candidate_color_metadata=CandidateColorMetadata.UNDECLARED,
        restore_resample="bicubic",
        source_resample="bicubic",
        mask_dilation_px=16,
        max_resolution=None,
        mask_dilation_scope="all",
    )
    refused = assemble(request, all_scope)
    assert (refused.support_status, refused.support_reason_code) == (
        SupportStatus.UNSUPPORTED,
        "count_removal_dilation_forbidden",
    )

    remove_only = replace(all_scope, mask_dilation_scope="remove_only")
    admitted = assemble(request, remove_only)
    assert admitted.support_status is SupportStatus.READY
    assert admitted.support_reason_code is None
