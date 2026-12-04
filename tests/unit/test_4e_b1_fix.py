"""T93 4E batch B1 fix round: a limit widened at intake must not be refused by a later stage.

Class: B1 widened or moved a limit to the profile at one stage while a later stage (result
construction, qualification, licence record, wire) still enforced the old bound. Every test uses
the exact input of the review finding (F1-F5) or of a sibling site the sweep found.
"""

from __future__ import annotations

import copy
import json
from pathlib import Path
from types import SimpleNamespace
from typing import Annotated, Any, get_args

import pytest
from pydantic import TypeAdapter, ValidationError
from test_4e_g02_limits import _spec_document
from test_images_edit_qualification import (
    ROOT,
    ROUTE,
    _plan_inputs,
    _tmp_project,
)
from test_reference_generation import enabled_variant, flux_profile

import image_correction.images_edit_qualification as qualification
import image_correction.vast_flow_profile as vast_flow_profile
from image_correction.audit_plan import EditOperation
from image_correction.config import LocalEditorSettings, load_runtime_settings
from image_correction.correction_pipeline import CorrectionPipelineInput
from image_correction.editor_contracts import MAX_BINDINGS, MAX_TRANSPORT_PROMPT, EditRequest
from image_correction.generation_references import GenerationReferenceRecord
from image_correction.images_edit_qualification import (
    MAX_SEED,
    ImagesEditQualificationError,
    plan_images_edit_qualification,
    select_served_binding,
)
from image_correction.licence_provenance import LicenceEntry, licence_entry
from image_correction.method_comparison import ComparisonSpec, nearest_rank
from image_correction.reference_generation import reference_generation_advertisement
from image_correction.support_assembly import _preservation_bindings
from image_correction.verification_contracts import (
    MAX_VERIFICATION_ITEMS,
    FrozenPreservationGoal,
    FrozenRequirement,
    VerificationValidationContext,
)
from tests.support.qualification import TEST_QUALIFICATION  # noqa: F401  (fixture parity)

pytestmark = pytest.mark.usefixtures("stub_served_runtime_metadata")


@pytest.fixture(scope="module")
def dev() -> Any:
    return load_runtime_settings(ROOT / "configs" / "dev.yaml", ROOT)


@pytest.fixture(autouse=True)
def _never_spawn(monkeypatch: pytest.MonkeyPatch) -> None:
    """Planning must never start a process (the review's point: refuse before setup)."""

    def refuse(*_args: Any, **_kwargs: Any) -> None:
        raise AssertionError("qualification planning must not start a process")

    monkeypatch.setattr(qualification, "WindowsJob", refuse)


# --- F1: the preservation union follows the verifier wire bound ----------------------------------


def _goal(index: int) -> FrozenPreservationGoal:
    return FrozenPreservationGoal(preservation_id=f"goal-{index}", mandatory=True)


def test_the_union_bound_is_one_number_on_every_stage_of_the_chain() -> None:
    def limits(model: Any, name: str) -> list[int]:
        return [
            item.max_length
            for item in model.model_fields[name].metadata
            if getattr(item, "max_length", None) is not None
        ]

    assert limits(CorrectionPipelineInput, "preservation_goals") == [MAX_VERIFICATION_ITEMS]
    assert limits(EditRequest, "preservation") == [MAX_BINDINGS] == [MAX_VERIFICATION_ITEMS]
    assert limits(VerificationValidationContext, "preservation_goals") == [MAX_VERIFICATION_ITEMS]


def test_512_goals_reach_a_terminal_result_context_and_513_are_refused_at_intake() -> None:
    goals = tuple(_goal(index) for index in range(512))
    requirement = FrozenRequirement(requirement_id="req-1", mandatory=True)
    context = VerificationValidationContext(requirements=(requirement,), preservation_goals=goals)
    assert len(context.preservation_goals) == 512
    field = CorrectionPipelineInput.model_fields["preservation_goals"]
    adapter = TypeAdapter(Annotated[field.annotation, *field.metadata])
    assert len(adapter.validate_python(goals)) == 512
    with pytest.raises(ValidationError, match="at most 512"):
        adapter.validate_python((*goals, _goal(512)))
    with pytest.raises(ValidationError, match="at most 512"):
        VerificationValidationContext(
            requirements=(requirement,), preservation_goals=(*goals, _goal(512))
        )


def _legacy_edit(texts: list[str]) -> EditOperation:
    return EditOperation.model_validate(
        {
            "id": "edit-1",
            "requirement_ids": ["req-1"],
            "operation": "attribute",
            "target_entity_ids": ["entity-1"],
            "region_ids": ["region-1"],
            "reference_ids": [],
            "change_instruction": "Apply the reviewed edit.",
            "preserve_content": texts,
        }
    )


def _plan_with_texts(counts: tuple[int, ...]) -> Any:
    """Edits with ``counts[i]`` distinct preserve texts each (the review's 512 + 1 shape)."""

    edits = []
    seen = 0
    for count in counts:
        edits.append(_legacy_edit([f"keep text {seen + i}" for i in range(count)]))
        seen += count
    return SimpleNamespace(edits=edits)


def test_support_assembly_refuses_the_513_union_by_name_and_accepts_512() -> None:
    bindings, frozen, by_text = _preservation_bindings(_plan_with_texts((511, 1)))
    assert len(bindings) == len(frozen) == len(by_text) == 512
    with pytest.raises(ValueError, match="distinct preservation texts exceed"):
        _preservation_bindings(_plan_with_texts((512, 1)))  # the review's exact input


def test_a_repeated_text_across_edits_does_not_count_twice() -> None:
    plan = SimpleNamespace(
        edits=[
            _legacy_edit([f"keep {i}" for i in range(512)]),
            _legacy_edit(["keep 0", "keep 511"]),
        ]
    )
    assert len(_preservation_bindings(plan)[0]) == 512


# --- F1 sibling: the licence record keeps the widths of its durable record ----------------------


def _reference_record(**changes: Any) -> GenerationReferenceRecord:
    from test_4e_g03_limits import reference_record

    return reference_record(**changes)


@pytest.mark.parametrize(
    "changes",
    [
        {"license_id": "L" * 513},
        {"rights_holder": "H" * 1_025},
        {"attribution_duties": tuple(f"d{i}" for i in range(33))},
    ],
)
def test_a_rights_copy_the_licence_record_would_refuse_is_refused_at_the_record(
    changes: dict[str, Any],
) -> None:
    with pytest.raises(ValidationError):
        _reference_record(**changes)


def test_a_record_at_the_widths_builds_its_licence_entry() -> None:
    # The widest record the intake admits (512 / 1,024 / 32, duties of 1,024) must be recordable.
    record = _reference_record(
        license_id="CC-BY-" + "L" * 506,
        attribution_duties=tuple("d" * 1_024 for _ in range(32)),
    )
    entry = licence_entry(
        reference_asset_id=record.reference_asset_id,
        use="generator",
        license_id=record.license_id,
        rights_holder=record.rights_holder,
        attribution_duties=record.attribution_duties,
        rights_policy_id=record.rights_policy_id,
        rights_version_id=record.rights_version_id,
        rights_payload_sha256=record.rights_payload_sha256,
        roster_index=1,
    )
    assert entry is not None and entry["license_id"] == record.license_id


# --- F2: profile load and qualification apply one reference-count policy ------------------------


@pytest.mark.parametrize("count", [1, 4, 6, 10, 11, 64])
def test_a_flux_count_the_profile_loads_is_the_count_qualification_reads(count: int) -> None:
    # Decision 229 / R-235: the FLUX count is a validated operator value (provisional four).
    local = LocalEditorSettings.model_validate(
        enabled_variant(flux_profile(), limit=count, total=count * 4096**2)
    )
    advertised = reference_generation_advertisement(local.reference_generation, None)
    assert advertised["max_reference_images"] == count
    projected = qualification._project_reference_generation(advertised)
    assert projected["max_reference_images"] == count


def test_the_qwen_count_above_its_card_is_still_refused_at_load() -> None:
    from test_reference_generation import qwen_profile

    with pytest.raises(ValidationError):
        LocalEditorSettings.model_validate(enabled_variant(qwen_profile(), limit=11))


@pytest.mark.parametrize("bad", [0, -1, True, 1.5, "4", None, 1 << 63])
def test_qualification_still_refuses_an_invalid_advertised_count(bad: Any) -> None:
    advertised = reference_generation_advertisement(enabled_variant_settings(4), None)
    advertised["max_reference_images"] = bad
    with pytest.raises(ImagesEditQualificationError, match="max_reference_images"):
        qualification._project_reference_generation(advertised)


def enabled_variant_settings(count: int) -> Any:
    local = LocalEditorSettings.model_validate(
        enabled_variant(flux_profile(), limit=count, total=count * 4096**2)
    )
    return local.reference_generation


# --- F3: seed range and prompt wire bound are checked before qualification runs -----------------


def _concurrency(dev: Any) -> int:
    return select_served_binding(dev.settings, ROUTE)[0].max_concurrent_requests


def test_the_derived_seed_range_must_fit_the_wire(dev: Any, tmp_path: Path) -> None:
    callers = _concurrency(dev)
    assert callers >= 2, "the dev route must serve concurrent callers for this boundary"
    resolved, sha256 = _tmp_project(dev, tmp_path)
    last_fitting = MAX_SEED - (callers - 1)
    plan = plan_images_edit_qualification(resolved, **_plan_inputs(sha256, seed=last_fitting))
    assert plan.probe.seed + plan.probe.concurrency - 1 == MAX_SEED
    for seed in (last_fitting + 1, MAX_SEED):
        with pytest.raises(ImagesEditQualificationError, match="seed range"):
            plan_images_edit_qualification(resolved, **_plan_inputs(sha256, seed=seed))


def _settings_with_prompt_limits(dev: Any, limit: int) -> Any:
    editor = dev.settings.editor
    binding = editor.openai_images_routes[ROUTE].model_copy(update={"max_prompt_characters": limit})
    _binding, local = select_served_binding(dev.settings, ROUTE)
    key = next(name for name, item in editor.local_services.items() if item == local)
    widened = local.model_copy(update={"max_prompt_characters": limit})
    return dev.settings.model_copy(
        update={
            "editor": editor.model_copy(
                update={
                    "openai_images_routes": {**editor.openai_images_routes, ROUTE: binding},
                    "local_services": {**editor.local_services, key: widened},
                    # The listener scan matches ``editor.local`` too: keep one listener.
                    "local": widened if editor.local == local else editor.local,
                }
            )
        }
    )


def test_a_prompt_above_the_editor_wire_bound_is_refused_before_setup(
    dev: Any, tmp_path: Path
) -> None:
    settings = _settings_with_prompt_limits(dev, MAX_TRANSPORT_PROMPT + 1)
    resolved, sha256 = _tmp_project(dev, tmp_path, settings=settings)
    plan = plan_images_edit_qualification(
        resolved, **_plan_inputs(sha256, prompt="p" * MAX_TRANSPORT_PROMPT)
    )
    assert len(plan.probe.prompt) == MAX_TRANSPORT_PROMPT
    with pytest.raises(ImagesEditQualificationError, match="editor wire bound"):
        plan_images_edit_qualification(
            resolved, **_plan_inputs(sha256, prompt="p" * (MAX_TRANSPORT_PROMPT + 1))
        )


def test_the_profile_prompt_limit_still_applies_below_the_wire_bound(
    dev: Any, tmp_path: Path
) -> None:
    resolved, sha256 = _tmp_project(dev, tmp_path)
    with pytest.raises(ImagesEditQualificationError, match="prompt exceeds the configured"):
        plan_images_edit_qualification(resolved, **_plan_inputs(sha256, prompt="x" * 20_000))


# --- F5: the flow profile and the report reader share one percentile domain --------------------


def _flow_spec(percentile: Any) -> Any:
    raw = json.loads((ROOT / "configs/vast/flow-profiles.json").read_text("utf-8"))
    raw = copy.deepcopy(raw)
    raw["comparison"]["target_percentile"] = percentile
    return vast_flow_profile.parse_spec(raw)


def _report_spec(percentile: Any) -> ComparisonSpec:
    return ComparisonSpec.model_validate(_spec_document(target_percentile=percentile))


def _accepts(call: Any) -> bool:
    try:
        call()
    except (ValueError, ValidationError):
        return False
    return True


@pytest.mark.parametrize(
    "value", [-1, 0, 1, 50, 95, 99, 100, 101, 1000, 95.0, True, False, "95", None]
)
def test_flow_loader_report_spec_and_nearest_rank_agree_on_every_percentile(value: Any) -> None:
    flow = _accepts(lambda: _flow_spec(value))
    reader = _accepts(lambda: vast_flow_profile.require_percentile(value))
    rank = _accepts(lambda: nearest_rank([1.0, 2.0], value))
    assert flow == reader == rank == _accepts(lambda: _report_spec(value)), value
    assert flow == (type(value) is int and 1 <= value <= 100)


def test_the_committed_flow_profile_keeps_its_percentile() -> None:
    raw = json.loads((ROOT / "configs/vast/flow-profiles.json").read_text("utf-8"))
    assert raw["comparison"]["target_percentile"] == 95
    assert _flow_spec(95).comparison["target_percentile"] == 95


def test_the_report_spec_refuses_101_like_the_flow_loader() -> None:
    with pytest.raises(ValidationError):
        _report_spec(101)
    assert _report_spec(100).target_percentile == 100


# --- Fix round 2: per-duty width on the record, 513 preservation items on the request -----------


def _duty_limits(model: Any) -> list[Any]:
    item = get_args(model.model_fields["attribution_duties"].annotation)[0]
    return [getattr(meta, "max_length", None) for meta in get_args(item)[1:]]


def test_the_record_and_the_durable_licence_entry_share_one_duty_width() -> None:
    # The record copies the licence record's own duty type, so the two cannot drift apart.
    assert _duty_limits(GenerationReferenceRecord) == _duty_limits(LicenceEntry) == [1_024]


@pytest.mark.parametrize(
    "duties", [("d" * 1_025,), ("ok", "d" * 1_025), ("d" * 1_024, "d" * 2_048)]
)
def test_a_duty_wider_than_the_licence_record_is_refused_at_the_record(
    duties: tuple[str, ...],
) -> None:
    # The B1 class on the item width: the count was bound, the width was not (it passed early and
    # failed when the result recorded its licence). Both stages now refuse the same input.
    with pytest.raises(ValidationError):
        _reference_record(attribution_duties=duties)
    with pytest.raises(ValidationError):
        licence_entry(
            reference_asset_id="asset-1",
            use="generator",
            license_id="CC-BY-4.0",
            rights_holder="holder",
            attribution_duties=duties,
            rights_policy_id="policy-1",
            rights_version_id="rv-1",
            rights_payload_sha256="a" * 64,
            roster_index=1,
        )


def test_a_record_with_a_1024_character_holder_and_duty_is_accepted_and_recorded() -> None:
    record = _reference_record(rights_holder="H" * 1_024, attribution_duties=("d" * 1_024,))
    assert len(record.rights_holder or "") == 1_024
    entry = licence_entry(
        reference_asset_id=record.reference_asset_id,
        use="generator",
        license_id=record.license_id,
        rights_holder=record.rights_holder,
        attribution_duties=record.attribution_duties,
        rights_policy_id=record.rights_policy_id,
        rights_version_id=record.rights_version_id,
        rights_payload_sha256=record.rights_payload_sha256,
        roster_index=1,
    )
    assert entry is not None and entry["rights_holder"] == "H" * 1_024


def _edit_request_with_preservation(count: int) -> Any:
    from test_editor_contracts import request_payload

    from image_correction.editor_contracts import PreservationBinding

    payload = request_payload()
    items = tuple(
        PreservationBinding(preservation_id=f"keep-{index}", text=f"keep {index}", mandatory=True)
        for index in range(count)
    )
    edit = payload["edits"][0].model_copy(  # type: ignore[index,union-attr]
        update={"preservation_ids": tuple(item.preservation_id for item in items)}
    )
    payload["preservation"] = items
    payload["edits"] = (edit,)
    return EditRequest.model_validate(payload)


def test_an_edit_request_accepts_512_preservation_items_and_refuses_513() -> None:
    # Only the field schema was pinned before; this validates a request that carries the 513th.
    assert len(_edit_request_with_preservation(MAX_BINDINGS).preservation) == 512
    with pytest.raises(ValidationError, match="at most 512"):
        _edit_request_with_preservation(MAX_BINDINGS + 1)
