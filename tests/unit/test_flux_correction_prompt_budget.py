"""CPU evidence for the versioned FLUX correction projection and token budget."""

from __future__ import annotations

import copy
import hashlib
from datetime import UTC, datetime
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
import yaml
from pydantic import ValidationError
from test_audit_plan import valid_plan, validate, validation_context

from image_correction.audit_plan import EditOperationKind, RequirementKind, RequirementStatus
from image_correction.config import (
    FLUX2_KLEIN_COMPONENT_MANIFEST_PATH,
    RuntimeSettings,
    load_runtime_settings,
)
from image_correction.edit_compiler import compile_flux_correction_edit_instruction
from image_correction.editor_contracts import (
    MaskTransport,
    RegionSupportKind,
    RequirementDisposition,
)
from image_correction.flux_correction_prompt import (
    FLUX_CORRECTION_PROJECTION,
    compile_flux_correction_plan,
)
from image_correction.flux_prompt_contract import FLUX_TOKENIZER_FILES
from image_correction.flux_prompt_preflight import compile_flux_plan_prompt
from image_correction.flux_prompt_tokens import (
    FluxPromptTokenizerError,
    load_flux_prompt_token_counter,
)
from image_correction.paths import ProjectPaths
from image_correction.prompt_budget import PromptBudgetRoute
from image_correction.reference_prompt_compiler import reference_subject
from image_correction.references import ReferenceRole
from tests.unit.test_reference_prompt_compiler import build_request

ROOT = Path(__file__).resolve().parents[2]
PARTIAL_MASK_REQUEST = build_request(transport=MaskTransport.NATIVE_MASK)


def _route(
    counter: Any,
    projection: str,
    mask_transport: MaskTransport,
    max_characters: int,
    route_id: str = "selected",
) -> PromptBudgetRoute:
    """One guarded route of the single budget map (n7gen1) over a test counter."""

    return PromptBudgetRoute(
        route_id=route_id,
        model_family=counter.model_family,
        counter=counter,
        projection=projection,
        mask_transport=mask_transport,
        max_prompt_characters=max_characters,
        max_reference_images=2,
        size_multiple=1,
        max_resolution=None,
        reference_tag_style=None,
    )


def _route_fits(
    plan: Any, route_id: str, context: Any, routes: dict[str, PromptBudgetRoute]
) -> bool:
    from image_correction.correction_production import _route_budget_finding

    size = SimpleNamespace(width=64, height=64)
    finding = _route_budget_finding(
        routes,
        route_id,
        plan,
        size,  # type: ignore[arg-type]
        context,
    )
    return finding is None


TOKENIZER = ROOT / "models/editors/flux2-klein-native-mask/components/tokenizer"


def job_f_plan() -> SimpleNamespace:
    """Text-only, test-owned reconstruction of the exact saved job-f edit plan."""

    def row(identifier: str, text: str, status: RequirementStatus) -> SimpleNamespace:
        return SimpleNamespace(
            id=identifier,
            text=text,
            status=status,
            kind=RequirementKind.ENTITY,
            depends_on=(),
            source=SimpleNamespace(start=None, end=None),
            requested_edit=False,
            negative_target=None,
        )

    return SimpleNamespace(
        edit_job=None,
        requirements=[
            row("req-mug", "white ceramic mug", RequirementStatus.SATISFIED),
            row("req-handle", "red handle", RequirementStatus.VIOLATED),
            row("req-table", "wooden table", RequirementStatus.SATISFIED),
            row("req-light", "soft window light", RequirementStatus.SATISFIED),
        ],
        edits=[
            SimpleNamespace(
                id="edit-handle",
                requirement_ids=("req-handle",),
                region_ids=("region-handle",),
                reference_ids=(),
                change_instruction="Change the handle color from white to red.",
                preserve_content=("white ceramic mug", "wooden table", "soft window light"),
                preserve_requirement_ids=None,
                replacement_source_id=None,
                operation=EditOperationKind.ATTRIBUTE,
                change_kind=None,
            )
        ],
        regions=[
            SimpleNamespace(
                id="region-handle", kind="existing", purpose="Visible handle selected for the edit."
            )
        ],
    )


def job_f_request() -> SimpleNamespace:
    """Test double of support assembly's text bindings, not model inference."""

    plan = job_f_plan()
    repairs = {item for edit in plan.edits for item in edit.requirement_ids}
    return SimpleNamespace(
        requirements=[
            SimpleNamespace(
                requirement_id=item.id,
                text=item.text,
                disposition=(
                    RequirementDisposition.REPAIR
                    if item.id in repairs
                    else RequirementDisposition.PROTECT
                ),
                mandatory=True,
            )
            for item in plan.requirements
        ],
        edits=[
            SimpleNamespace(
                edit_id=item.id,
                requirement_ids=item.requirement_ids,
                region_ids=item.region_ids,
                reference_ids=item.reference_ids,
                preservation_ids=("preserve-mug", "preserve-table", "preserve-light"),
                change_instruction=item.change_instruction,
            )
            for item in plan.edits
        ],
        regions=[
            SimpleNamespace(
                region_id=item.id,
                description=item.purpose,
                support_kind=SimpleNamespace(value="visible"),
                edit_ids=("edit-handle",),
                requirement_ids=("req-handle",),
            )
            for item in plan.regions
        ],
        preservation=[
            SimpleNamespace(preservation_id=f"preserve-{index}", text=text, mandatory=True)
            for index, text in enumerate(plan.edits[0].preserve_content)
        ],
        references=(),
        region_guide=None,
        native_mask=PARTIAL_MASK_REQUEST.native_mask,
        soft_mask=None,
        selected_mask_transport=MaskTransport.NATIVE_MASK,
        source=PARTIAL_MASK_REQUEST.source,
        prompt_revision="V06",
        rewritten_intent=None,
    )


def test_job_f_plan_is_complete_and_hash_bound() -> None:
    plan = job_f_plan()
    text = compile_flux_correction_plan(plan)
    compiled = compile_flux_correction_edit_instruction(job_f_request())
    assert compiled.text == text
    assert compiled.prompt_id == "FLUX_CORRECTION_COMPACT_V1"
    assert compiled.sha256 == hashlib.sha256(text.encode("utf-8")).hexdigest()
    assert FLUX_CORRECTION_PROJECTION == "flux_correction_compact_v1"
    for item in plan.requirements:
        assert item.text in text
    for item in plan.edits:
        assert item.change_instruction in text
        for preserved in item.preserve_content:
            assert preserved in text
    for item in plan.regions:
        assert item.purpose in text
    assert "req-" not in text and "preserve-" not in text
    assert "surface curvature, occlusion and lighting" in text
    assert "geometry changes" in text
    assert "requested size and aspect" in text


def test_literal_template_marker_compiles_at_a_and_b() -> None:
    plan = job_f_plan()
    request = job_f_request()
    plan.edits[0].change_instruction = "Paint {{REPAIRS}} on sign"
    request.edits[0].change_instruction = plan.edits[0].change_instruction
    at_a = compile_flux_correction_plan(plan)
    at_b = compile_flux_correction_edit_instruction(request).text
    assert at_a == at_b
    assert "Paint {{REPAIRS}} on sign" in at_b


def test_check_a_implies_identical_final_text_for_placement_shape() -> None:
    plan = job_f_plan()
    request = job_f_request()
    plan.regions[0].kind = "placement"
    request.regions[0].support_kind = RegionSupportKind.PLACEMENT
    at_a = compile_flux_correction_plan(plan)
    at_b = compile_flux_correction_edit_instruction(request).text
    assert at_a == at_b
    assert "geometry changes" in at_a
    assert "Area: placement:" in at_a


def test_swapped_edit_requirement_and_target_bindings_change_text() -> None:
    plan = job_f_plan()
    plan.requirements[0].text = "red apple"
    plan.requirements[1].text = "blue pear"
    plan.edits[0].requirement_ids = ("req-mug",)
    plan.edits.append(
        SimpleNamespace(
            id="edit-pear",
            requirement_ids=("req-handle",),
            region_ids=("region-handle",),
            reference_ids=(),
            change_instruction="Paint the fruit in the foreground.",
            preserve_content=("wooden table",),
            preserve_requirement_ids=None,
            replacement_source_id=None,
            operation=EditOperationKind.ATTRIBUTE,
            change_kind=None,
        )
    )
    original = compile_flux_correction_plan(plan)
    swapped = copy.deepcopy(plan)
    swapped.edits[0].requirement_ids = ("req-handle",)
    swapped.edits[1].requirement_ids = ("req-mug",)
    assert original != compile_flux_correction_plan(swapped)
    assert "For: red apple" in original
    assert "For: blue pear" in original
    assert "Area: visible: Visible handle selected for the edit." in original


def _reference_plan_and_context() -> tuple[object, SimpleNamespace]:
    payload = valid_plan()
    plan = validate(payload)
    binding = SimpleNamespace(
        reference_asset_id="reference-1",
        requirement_id="q2",
        reference_version_id="version-1",
        reference_sha256="a" * 64,
        reference_role=ReferenceRole.COMPONENT_EVIDENCE,
        allowed_transfers=frozenset({"shirt color"}),
        prohibited_transfers=frozenset({"background"}),
        decision=SimpleNamespace(value="accepted"),
    )
    from tests.support.store_transfer import fixture_store_policy, stamp_fixture_namespace

    return plan, SimpleNamespace(
        destination_bindings=(stamp_fixture_namespace(binding),),
        transfer_reader_policy=fixture_store_policy(),
    )


def _two_edit_reference_plan(
    *, two_references: bool = False, literal_marker: bool = False
) -> tuple[object, SimpleNamespace]:
    payload = valid_plan()
    payload["requirements"].append(  # type: ignore[union-attr]
        {
            "id": "q3",
            "kind": "attribute",
            "text": "The person has blue sleeves",
            "source": {"kind": "user_prompt", "ref": "original_prompt", "span": "blue sleeves"},
            "depends_on": ["q1"],
            "status": "violated",
            "evidence": "The visible sleeves are green rather than blue.",
            "observation_type": "visible",
        }
    )
    payload["edits"][0]["change_instruction"] = (  # type: ignore[index]
        "Paint the shirt red with {REPAIRS} lettering."
        if literal_marker
        else "Paint the shirt red."
    )
    second = copy.deepcopy(payload["edits"][0])  # type: ignore[index]
    second.update(
        id="ed2",
        requirement_ids=["q3"],
        change_instruction="Paint the sleeves blue.",
        preserve_content=["The park and camera view"],
    )
    if two_references:
        second["reference_ids"] = ["reference-2"]
    payload["edits"].append(second)  # type: ignore[union-attr]
    context = validation_context(
        original_prompt="a person wearing a red shirt with blue sleeves in a park",
        reference_ids={"reference-1", "reference-2"} if two_references else {"reference-1"},
        reference_requirement_allowlist=(
            {"reference-1": {"q2"}, "reference-2": {"q3"}}
            if two_references
            else {"reference-1": {"q2", "q3"}}
        ),
    )
    plan = validate(payload, context)
    binding = SimpleNamespace(
        reference_asset_id="reference-1",
        requirement_id="q2",
        reference_version_id="version-1",
        reference_sha256="a" * 64,
        reference_role=ReferenceRole.COMPONENT_EVIDENCE,
        allowed_transfers=frozenset({"shirt and sleeve colors"}),
        prohibited_transfers=frozenset({"background"}),
        decision=SimpleNamespace(value="accepted"),
    )
    second_binding = SimpleNamespace(**{**vars(binding), "requirement_id": "q3"})
    if two_references:
        second_binding.reference_asset_id = "reference-2"
        second_binding.reference_version_id = "version-2"
        second_binding.reference_sha256 = "b" * 64
        second_binding.allowed_transfers = frozenset({"sleeve color"})
    from tests.support.store_transfer import fixture_store_policy, stamp_fixture_namespace

    return plan, SimpleNamespace(
        destination_bindings=tuple(map(stamp_fixture_namespace, (binding, second_binding))),
        transfer_reader_policy=fixture_store_policy(),
    )


def test_reference_projection_binds_each_validated_edit_to_its_requirement() -> None:
    plan, context = _two_edit_reference_plan()
    original = compile_flux_plan_prompt(
        plan,  # type: ignore[arg-type]
        projection="flux_reference_compact_v2",
        mask_transport=MaskTransport.NATIVE_MASK,
        references=context,  # type: ignore[arg-type]
    )
    first, second = (line for line in original.splitlines() if line.startswith(("1. ", "2. ")))
    assert "Paint the shirt red. For: The person wears a red shirt Area:" in first
    assert "Paint the sleeves blue. For: The person has blue sleeves Area:" in second
    # R3-A1: each change line uses the reference by its sent position.
    assert first.endswith(" from image 2.") and second.endswith(" from image 2.")
    swapped = plan.model_dump(mode="python")
    swapped["edits"][0]["requirement_ids"] = ["q3"]
    swapped["edits"][1]["requirement_ids"] = ["q2"]
    changed = validate(
        swapped,
        validation_context(
            original_prompt="a person wearing a red shirt with blue sleeves in a park",
            reference_requirement_allowlist={"reference-1": {"q2", "q3"}},
        ),
    )
    projected = compile_flux_plan_prompt(
        changed,
        projection="flux_reference_compact_v2",
        mask_transport=MaskTransport.NATIVE_MASK,
        references=context,  # type: ignore[arg-type]
    )
    assert projected != original
    assert "Paint the shirt red. For: The person has blue sleeves Area:" in projected
    assert "Paint the sleeves blue. For: The person wears a red shirt Area:" in projected


def test_reference_plan_uses_its_own_exact_compiler_and_budget() -> None:
    from prompt_token_fakes import fake_counter

    plan, context = _reference_plan_and_context()
    prompt = compile_flux_plan_prompt(
        plan,  # type: ignore[arg-type]
        projection="flux_reference_compact_v2",
        mask_transport=MaskTransport.NATIVE_MASK,
        references=context,  # type: ignore[arg-type]
    )
    # The subject is the ENTITY text q2 depends on (a legacy sentence-style fixture).
    assert (
        "Image 2 shows the A person is present. Use it for the component it shows; "
        "take only its shirt color." in prompt
    )
    routes = {
        "reference": _route(
            fake_counter(limit=512),
            "flux_reference_compact_v2",
            MaskTransport.NATIVE_MASK,
            16_384,
            "reference",
        ),
        "compact": _route(
            fake_counter(limit=512),
            "flux_correction_compact_v1",
            MaskTransport.NATIVE_MASK,
            16_384,
            "compact",
        ),
    }
    assert _route_fits(plan, "reference", context, routes)
    assert not _route_fits(plan, "compact", context, routes)


@pytest.mark.parametrize("projection", ["flux_correction_compact_v1", "flux_reference_compact_v2"])
def test_character_cap_is_checked_at_review_and_exact_boundary(projection: str) -> None:
    from prompt_token_fakes import fake_counter

    if projection == "flux_reference_compact_v2":
        plan, context = _two_edit_reference_plan()
    else:
        payload = valid_plan()
        payload["edits"][0]["reference_ids"] = []  # type: ignore[index]
        plan, context = validate(payload), None
    mask = MaskTransport.NATIVE_MASK
    prompt = compile_flux_plan_prompt(
        plan,  # type: ignore[arg-type]
        projection=projection,
        mask_transport=mask,
        references=context,  # type: ignore[arg-type]
    )
    counter = fake_counter(limit=512)
    assert counter.fits(prompt)
    at_limit = {"selected": _route(counter, projection, mask, len(prompt))}
    below_limit = {"selected": _route(counter, projection, mask, len(prompt) - 1)}
    assert _route_fits(plan, "selected", context, at_limit)
    assert not _route_fits(plan, "selected", context, below_limit)


@pytest.mark.parametrize("projection", ["flux_correction_compact_v1", "flux_reference_compact_v2"])
def test_trusted_character_cap_refuses_registration_and_import(
    monkeypatch: pytest.MonkeyPatch, projection: str
) -> None:
    from prompt_token_fakes import fake_counter

    import image_correction.correction_production as production

    if projection == "flux_reference_compact_v2":
        plan, context = _two_edit_reference_plan()
    else:
        payload = valid_plan()
        payload["edits"][0]["reference_ids"] = []  # type: ignore[index]
        plan, context = validate(payload), None
    prompt = compile_flux_plan_prompt(
        plan,  # type: ignore[arg-type]
        projection=projection,
        mask_transport=MaskTransport.NATIVE_MASK,
        references=context,  # type: ignore[arg-type]
    )
    counter = fake_counter(limit=512)
    assert counter.fits(prompt) and len(prompt) > 1
    authorization = SimpleNamespace(
        actor_id="actor-1",
        job_id="job-1",
        service_id="selected",
        capability_id="capability-1",
        support_request=SimpleNamespace(reviewed_plan=SimpleNamespace(plan=plan), editor_text=None),
    )
    resolved = SimpleNamespace(
        settings=SimpleNamespace(
            editor=SimpleNamespace(
                services={"selected": object()},
                route_uses_cloud_boundary=lambda _service: False,
            )
        )
    )
    calls: list[str] = []

    class Runtime:
        def load_request_assets(self, *_args: object, **_kwargs: object) -> SimpleNamespace:
            return SimpleNamespace(
                references=context,
                request=SimpleNamespace(source_size=SimpleNamespace(width=64, height=64)),
            )

    class Registry:
        def register(self, *_args: object, **_kwargs: object) -> None:
            calls.append("register")

        def import_manifest(self, *_args: object, **_kwargs: object) -> None:
            calls.append("import")

    composition = production.CorrectionProductionComposition(
        app=object(),  # type: ignore[arg-type]
        runtime=Runtime(),  # type: ignore[arg-type]
        registry=Registry(),  # type: ignore[arg-type]
        resolved=resolved,
        route_capability_ids={"selected": "capability-1"},
        budget_routes={"selected": _route(counter, projection, MaskTransport.NATIVE_MASK, 1)},
    )
    now = datetime(2028, 1, 1, tzinfo=UTC)
    with pytest.raises(production.CorrectionProductionError, match="budget is unsupported"):
        composition.register_reviewed_authorization(
            authorization,  # type: ignore[arg-type]
            idempotency_key="register-1",
            evaluated_at=now,
        )
    monkeypatch.setattr(
        production, "decode_reviewed_execution_authorization", lambda _: authorization
    )
    with pytest.raises(production.CorrectionProductionError, match="budget is unsupported"):
        composition.import_reviewed_authorization(
            b"manifest",
            idempotency_key="import-1",
            actor_id="actor-1",
            job_id="job-1",
            evaluated_at=now,
        )
    assert calls == []


@pytest.mark.parametrize("two_references", [False, True])
@pytest.mark.parametrize("literal_marker", [False, True])
@pytest.mark.parametrize("mask_transport", [MaskTransport.NATIVE_MASK, MaskTransport.NONE])
def test_reference_check_a_matches_the_final_transport_compiler(
    two_references: bool, literal_marker: bool, mask_transport: MaskTransport
) -> None:
    from image_correction.flux_reference_prompt import compile_flux_reference_instruction

    plan, context = _two_edit_reference_plan(
        two_references=two_references, literal_marker=literal_marker
    )
    binding = context.destination_bindings[0]
    repair_ids = {item for edit in plan.edits for item in edit.requirement_ids}

    def subject(asset_id: str) -> str | None:
        bound = {
            item.requirement_id
            for item in context.destination_bindings
            if item.reference_asset_id == asset_id
        }
        return reference_subject(
            plan.requirements, tuple(item.id for item in plan.requirements if item.id in bound)
        )

    final = SimpleNamespace(
        requirements=tuple(
            SimpleNamespace(
                requirement_id=item.id,
                text=item.text,
                disposition=(
                    RequirementDisposition.REPAIR
                    if item.id in repair_ids
                    else RequirementDisposition.PROTECT
                ),
                mandatory=True,
            )
            for item in plan.requirements
        ),
        edits=tuple(
            SimpleNamespace(
                change_instruction=edit.change_instruction,
                requirement_ids=edit.requirement_ids,
                region_ids=edit.region_ids,
                reference_ids=edit.reference_ids,
            )
            for edit in plan.edits
        ),
        regions=tuple(
            SimpleNamespace(
                region_id=region.id,
                support_kind=RegionSupportKind.VISIBLE,
                description=region.purpose,
            )
            for region in plan.regions
        ),
        preservation=tuple(
            SimpleNamespace(text=text, mandatory=True)
            for text in dict.fromkeys(text for edit in plan.edits for text in edit.preserve_content)
        ),
        references=tuple(
            SimpleNamespace(
                reference_id=item.reference_asset_id,
                role=item.reference_role,
                role_description="Approved style.",
                subject=subject(item.reference_asset_id),
                allowed_transfers=tuple(sorted(item.allowed_transfers)),
                do_not_transfer=("background", "all properties not explicitly allowed"),
            )
            for item in (binding, context.destination_bindings[1])
            if not (item is context.destination_bindings[1] and not two_references)
        ),
        selected_mask_transport=mask_transport,
        region_guide=None,
        native_mask=PARTIAL_MASK_REQUEST.native_mask,
        soft_mask=None,
        source=PARTIAL_MASK_REQUEST.source,
        rewritten_intent=None,
    )
    at_a = compile_flux_plan_prompt(
        plan,  # type: ignore[arg-type]
        projection="flux_reference_compact_v2",
        mask_transport=mask_transport,
        references=context,  # type: ignore[arg-type]
    )
    assert at_a == compile_flux_reference_instruction(final)  # type: ignore[arg-type]
    assert ("The native mask marks" in at_a) == (mask_transport is MaskTransport.NATIVE_MASK)
    if literal_marker:
        assert "{REPAIRS} lettering" in at_a
    if two_references:
        lines = [line for line in at_a.splitlines() if line.startswith(("1. ", "2. "))]
        assert lines[0].endswith(" from image 2.")
        assert lines[1].endswith(" from image 3.")


def test_reference_compile_failure_is_refused_at_check_a() -> None:
    """Check A runs the route's own compiler, so its refusal refuses the plan.

    Before R3-A1 the reference route also bound the V06 instruction, whose unresolved
    ``{{VAR}}`` refusal check A mirrored. The route now binds only the indexed v2
    projection, which carries that text verbatim; its own refusal (plan text that
    already names an image index) is the one check A must mirror.
    """

    from prompt_token_fakes import fake_counter

    plan, context = _reference_plan_and_context()
    payload = plan.model_dump(mode="python")
    payload["edits"][0]["change_instruction"] = "Paint {{REPAIRS}} on the shirt"
    literal_plan = validate(payload)
    literal = compile_flux_plan_prompt(
        literal_plan,
        projection="flux_reference_compact_v2",
        mask_transport=MaskTransport.NATIVE_MASK,
        references=context,  # type: ignore[arg-type]
    )
    assert "1. Paint {{REPAIRS}} on the shirt For:" in literal
    payload["edits"][0]["change_instruction"] = "Paint the shirt like image 3"
    indexed_plan = validate(payload)
    with pytest.raises(ValueError, match="only the compiler assigns image indexes"):
        compile_flux_plan_prompt(
            indexed_plan,
            projection="flux_reference_compact_v2",
            mask_transport=MaskTransport.NATIVE_MASK,
            references=context,  # type: ignore[arg-type]
        )
    routes = {
        "reference": _route(
            fake_counter(limit=512),
            "flux_reference_compact_v2",
            MaskTransport.NATIVE_MASK,
            16_384,
            "reference",
        )
    }
    assert _route_fits(literal_plan, "reference", context, routes)
    from image_correction.reference_prompt_compiler import ReferencePromptError

    with pytest.raises(ReferencePromptError) as raised:
        _route_fits(indexed_plan, "reference", context, routes)
    assert raised.value.code == "prompt_index_token_in_plan_text"


def test_overlong_validated_reference_plan_is_refused_before_authorization() -> None:
    plan, context = _reference_plan_and_context()
    payload = plan.model_dump(mode="python")
    payload["edits"][0]["change_instruction"] = "Change the shirt " + " red" * 490
    long_plan = validate(payload)
    if not TOKENIZER.is_dir():
        pytest.skip("approved project-local FLUX tokenizer is absent")
    counter = load_flux_prompt_token_counter(
        ProjectPaths(ROOT),
        model_variant="flux2-klein-4b",
        tokenizer_path=TOKENIZER,
        limit=512,
    )
    prompt = compile_flux_plan_prompt(
        long_plan,
        projection="flux_reference_compact_v2",
        mask_transport=MaskTransport.NATIVE_MASK,
        references=context,  # type: ignore[arg-type]
    )
    assert counter.count(prompt) > counter.limit
    routes = {
        "reference": _route(
            counter, "flux_reference_compact_v2", MaskTransport.NATIVE_MASK, 16_384, "reference"
        )
    }
    assert not _route_fits(long_plan, "reference", context, routes)


def test_trusted_reference_registration_and_import_refuse_before_registry(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from prompt_token_fakes import fake_counter

    import image_correction.correction_production as production

    plan, context = _reference_plan_and_context()
    payload = plan.model_dump(mode="python")
    payload["edits"][0]["change_instruction"] = "Change the shirt " + " red" * 490
    plan = validate(payload)
    authorization = SimpleNamespace(
        authorization_id="authorization-1",
        actor_id="actor-1",
        job_id="job-1",
        service_id="reference",
        capability_id="capability-1",
        support_request=SimpleNamespace(reviewed_plan=SimpleNamespace(plan=plan), editor_text=None),
    )
    counter = fake_counter(limit=512)
    assert (
        counter.count(
            compile_flux_plan_prompt(
                plan,
                projection="flux_reference_compact_v2",
                mask_transport=MaskTransport.NONE,
                references=context,  # type: ignore[arg-type]
            )
        )
        > counter.limit
    )
    routes = {
        "reference": _route(
            counter, "flux_reference_compact_v2", MaskTransport.NONE, 16_384, "reference"
        )
    }
    resolved = SimpleNamespace(
        settings=SimpleNamespace(
            editor=SimpleNamespace(
                services={"reference": object()},
                route_uses_cloud_boundary=lambda _service: False,
            )
        )
    )

    class Runtime:
        def load_request_assets(self, *_args: object, **_kwargs: object) -> SimpleNamespace:
            return SimpleNamespace(
                references=context,
                request=SimpleNamespace(source_size=SimpleNamespace(width=64, height=64)),
            )

    class Registry:
        def register(self, *_args: object, **_kwargs: object) -> None:
            raise AssertionError("authorization must not be registered")

        def import_manifest(self, *_args: object, **_kwargs: object) -> None:
            raise AssertionError("authorization must not be imported")

    composition = production.CorrectionProductionComposition(
        app=object(),  # type: ignore[arg-type]
        runtime=Runtime(),  # type: ignore[arg-type]
        registry=Registry(),  # type: ignore[arg-type]
        resolved=resolved,
        route_capability_ids={"reference": "capability-1"},
        budget_routes=routes,
    )
    now = datetime(2028, 1, 1, tzinfo=UTC)
    with pytest.raises(production.CorrectionProductionError, match="budget is unsupported"):
        composition.register_reviewed_authorization(
            authorization,  # type: ignore[arg-type]
            idempotency_key="register-1",
            evaluated_at=now,
        )
    monkeypatch.setattr(
        production, "decode_reviewed_execution_authorization", lambda _data: authorization
    )
    with pytest.raises(production.CorrectionProductionError, match="budget is unsupported"):
        composition.import_reviewed_authorization(
            b"manifest",
            idempotency_key="import-1",
            actor_id="actor-1",
            job_id="job-1",
            evaluated_at=now,
        )


def test_job_f_plan_fits_the_real_project_local_tokenizer() -> None:
    if not TOKENIZER.is_dir():
        pytest.skip("approved project-local FLUX tokenizer is absent")
    try:
        counter = load_flux_prompt_token_counter(
            ProjectPaths(ROOT),
            model_variant="flux2-klein-4b",
            tokenizer_path=TOKENIZER,
            limit=load_runtime_settings("configs/dev.yaml", ROOT)
            .settings.editor.openai_images_routes["flux2-klein-images-edit"]
            .prompt_contract.max_prompt_tokens,
        )
    except FluxPromptTokenizerError as error:
        pytest.skip(f"approved project-local FLUX tokenizer is unavailable: {error}")
    assert counter.count(compile_flux_correction_plan(job_f_plan())) <= counter.limit


def test_missing_preservation_marker_fails_coverage_guard(monkeypatch: pytest.MonkeyPatch) -> None:
    import image_correction.flux_correction_prompt as projection

    monkeypatch.setattr(
        projection,
        "FLUX_CORRECTION_TEMPLATE_V1",
        projection.FLUX_CORRECTION_TEMPLATE_V1.replace("{{PRESERVATION}}", ""),
    )
    with pytest.raises(ValueError, match="lost a reviewed requirement"):
        compile_flux_correction_plan(job_f_plan())


def test_missing_change_marker_fails_coverage_guard(monkeypatch: pytest.MonkeyPatch) -> None:
    import image_correction.flux_correction_prompt as projection

    monkeypatch.setattr(
        projection,
        "FLUX_CORRECTION_TEMPLATE_V1",
        projection.FLUX_CORRECTION_TEMPLATE_V1.replace("{{CHANGES}}", ""),
    )
    with pytest.raises(ValueError, match="lost a reviewed requirement"):
        compile_flux_correction_plan(job_f_plan())


def test_lost_preservation_text_fails_coverage_guard(monkeypatch: pytest.MonkeyPatch) -> None:
    import image_correction.flux_correction_prompt as projection

    original = projection.re.sub

    def omit_preservation(*args: object) -> str:
        return original(*args).replace("soft window light", "")  # type: ignore[arg-type]

    monkeypatch.setattr(projection.re, "sub", omit_preservation)
    with pytest.raises(ValueError, match="lost a reviewed requirement"):
        compile_flux_correction_plan(job_f_plan())


@pytest.mark.parametrize(
    ("profile", "route_name"),
    [
        ("configs/dev.yaml", "flux2-klein-images-edit"),
        ("configs/external-vllm-omni-flux2-klein.example.yaml", None),
    ],
)
def test_character_cap_is_validated_in_both_flux_profile_forms(
    profile: str, route_name: str | None
) -> None:
    payload = yaml.safe_load((ROOT / profile).read_text(encoding="utf-8"))
    images = (
        payload["editor"]["openai_images_routes"][route_name]
        if route_name is not None
        else payload["editor"]["openai_images"]
    )
    images["max_prompt_characters"] = 1
    validated = RuntimeSettings.model_validate(payload)
    selected = (
        validated.editor.openai_images_routes[route_name]
        if route_name is not None
        else validated.editor.openai_images
    )
    assert selected.max_prompt_characters == 1
    images["max_prompt_characters"] = "1"
    with pytest.raises(ValidationError):
        RuntimeSettings.model_validate(payload)


def test_non_default_budget_and_route_listener_identity_mismatch() -> None:
    payload = yaml.safe_load((ROOT / "configs/dev.yaml").read_text(encoding="utf-8"))
    listener = payload["editor"]["local_services"]["flux2-klein"]
    listener["prompt_contract"]["max_prompt_tokens"] = 384
    # Every route on this listener (the masked and the global FLUX route) binds its identity.
    served = [
        route
        for route in payload["editor"]["openai_images_routes"].values()
        if route["base_url"] == listener["base_url"]
    ]
    assert len(served) == 2
    for route in served:
        route["prompt_contract"]["max_prompt_tokens"] = 384
    validated = RuntimeSettings.model_validate(payload)
    assert validated.editor.local_services["flux2-klein"].prompt_contract.max_prompt_tokens == 384
    mismatch = copy.deepcopy(payload)
    mismatch["editor"]["openai_images_routes"]["flux2-klein-images-edit"]["prompt_contract"][
        "max_prompt_tokens"
    ] = 383
    with pytest.raises(ValidationError, match="prompt identity differs"):
        RuntimeSettings.model_validate(mismatch)
    changed_template = copy.deepcopy(payload)
    changed_template["editor"]["local_services"]["flux2-klein"]["prompt_contract"]["tokenizer"][
        "files"
    ]["chat_template.jinja"] = "0" * 64
    with pytest.raises(ValidationError, match="tokenizer or template differs"):
        RuntimeSettings.model_validate(changed_template)
    above_model_limit = copy.deepcopy(payload)
    above_model_limit["editor"]["local_services"]["flux2-klein"]["prompt_contract"][
        "max_prompt_tokens"
    ] = 513
    # cd343b60 removed the source ceiling on purpose (decision 315): a listener-only change is
    # refused as an identity mismatch, and a budget above 512 on listener and routes validates.
    with pytest.raises(ValidationError, match="prompt identity differs"):
        RuntimeSettings.model_validate(above_model_limit)
    for route in above_model_limit["editor"]["openai_images_routes"].values():
        if route["base_url"] == listener["base_url"]:
            route["prompt_contract"]["max_prompt_tokens"] = 513
    accepted = RuntimeSettings.model_validate(above_model_limit)
    assert accepted.editor.local_services["flux2-klein"].prompt_contract.max_prompt_tokens == 513


def test_declared_tokenizer_files_equal_the_approved_component_manifest() -> None:
    import json

    manifest = json.loads((ROOT / FLUX2_KLEIN_COMPONENT_MANIFEST_PATH).read_text(encoding="utf-8"))
    observed = {
        item["filename"].removeprefix("tokenizer/"): item["sha256"]
        for item in manifest["files"]
        if item["role"] == "tokenizer"
    }
    assert observed == FLUX_TOKENIZER_FILES


def _required_results_section(prompt: str) -> str:
    marker = "Required results:\n"
    if marker not in prompt:
        return ""
    after = prompt.split(marker, 1)[1]
    return after.split("\nChanges and permitted areas:", 1)[0]


def _recorded_removal_plan(
    *,
    prompt: str,
    target_span: str,
    entity_span: str,
    change_instruction: str,
    region_purpose: str,
) -> object:
    from image_correction.audit_plan import (
        AuditPlan,
        AuditPlanValidationContext,
        ObservationType,
        RegionSelection,
    )
    from image_correction.change_kinds import (
        ChangeKind,
        ChangeKindGate,
        ChangeScope,
        grants_from_pairs,
    )
    from image_correction.contracts import CorrectionPolicy
    from image_correction.observation_audit import (
        EditProposal,
        ObservationVerdict,
        assemble_audit_plan,
    )
    from tests.support.planner_payload import model_item, model_ledger

    rows = [
        model_item(
            prompt,
            target_span,
            "negative",
            change_kind="object_remove",
            requested_edit=True,
            depends_on=(1,),
            negative_target=1,
        ),
        model_item(
            prompt,
            entity_span,
            "entity",
            change_kind="object_add",
        ),
    ]
    trusted = model_ledger(prompt, rows, edit_instruction=True)
    verdicts = (
        ObservationVerdict(RequirementStatus.VIOLATED, ObservationType.VISIBLE, "Seen."),
        ObservationVerdict(RequirementStatus.SATISFIED, ObservationType.VISIBLE, "Seen."),
    )
    proposals = {
        0: EditProposal(
            "existing_object",
            target_span,
            EditOperationKind.REMOVE,
            change_instruction,
            selection=RegionSelection.ONE,
        )
    }
    payload = assemble_audit_plan(ledger=trusted, verdicts=verdicts, proposals=proposals)
    payload["regions"][0]["purpose"] = region_purpose
    allowed = grants_from_pairs([(ChangeKind.OBJECT_REMOVE, ChangeScope.TARGET)])
    gate = ChangeKindGate(
        requested=allowed,
        ceiling=allowed,
        requirement_kinds={item.id: item.change_kind for item in trusted.requirements},
        negative_requirement_ids=frozenset(
            item.id for item in trusted.requirements if item.kind.value == "negative"
        ),
        requested_edit_requirement_ids=frozenset(
            item.id for item in trusted.requirements if item.requested_edit
        ),
    )
    return AuditPlan.validate_payload(
        payload,
        context=AuditPlanValidationContext(
            original_prompt=prompt,
            policy=CorrectionPolicy(max_extra_vlm_calls=0, change_kinds=()),
            change_kind_gate=gate,
        ),
    )


@pytest.mark.parametrize(
    ("prompt", "target_span", "entity_span", "instruction", "purpose"),
    [
        (
            "Chỉ xóa chiếc xe máy ở góc trái, đừng thêm hay đổi gì khác.",
            "chiếc xe máy ở góc trái",
            "xe máy",
            "Remove the black and red scooter parked against the left wall, including its "
            "kickstand and shadow, and fill the area with the matching wall and pavement.",
            "Visible black and red scooter parked against the left wall selected for the edit.",
        ),
        (
            "Remove the bicycle leaning against the wall.",
            "the bicycle leaning against the wall",
            "bicycle",
            "Remove the red vintage bicycle with the wicker basket leaning against the white "
            "brick wall, and fill the area with the matching white brick wall and cobblestone "
            "pavement.",
            "Visible red vintage bicycle with wicker basket leaning against the white brick wall "
            "selected for the edit.",
        ),
    ],
)
def test_recorded_removal_prompts_express_removal_and_omit_required_results(
    prompt: str, target_span: str, entity_span: str, instruction: str, purpose: str
) -> None:
    from image_correction.editor_projection import (
        editor_requirements,
        membership_targets,
        preservation_bindings,
        scope_preservation,
    )

    plan = _recorded_removal_plan(
        prompt=prompt,
        target_span=target_span,
        entity_span=entity_span,
        change_instruction=instruction,
        region_purpose=purpose,
    )
    rendered = compile_flux_correction_plan(plan)  # type: ignore[arg-type]
    assert "Required results:" not in rendered
    assert f"- {target_span}" not in rendered
    assert f"  For: {target_span}" not in rendered
    assert f"  Remove: {target_span}" in rendered
    assert f"- {instruction}" in rendered

    # Check A == Check B parity via real EditRequest bindings.
    requirements, excluded = editor_requirements(plan, plan.edits)  # type: ignore[attr-defined]
    all_pres, preservation_ids = preservation_bindings(plan.edits)  # type: ignore[attr-defined]
    preservation = scope_preservation(all_pres, excluded)
    retained = {item.preservation_id for item in preservation}
    edits = tuple(
        SimpleNamespace(
            edit_id=edit.id,
            change_instruction=edit.change_instruction,
            requirement_ids=edit.requirement_ids,
            region_ids=edit.region_ids,
            reference_ids=edit.reference_ids,
            preservation_ids=tuple(
                preservation_ids[text]
                for text in edit.preserve_content
                if preservation_ids[text] in retained
            ),
            membership_target_ids=membership_targets(edit),
        )
        for edit in plan.edits  # type: ignore[attr-defined]
    )
    regions = tuple(
        SimpleNamespace(
            region_id=region.id,
            support_kind=RegionSupportKind.VISIBLE,
            description=region.purpose,
            edit_ids=(plan.edits[0].id,),  # type: ignore[attr-defined]
            requirement_ids=plan.edits[0].requirement_ids,  # type: ignore[attr-defined]
        )
        for region in plan.regions  # type: ignore[attr-defined]
    )
    req_double = SimpleNamespace(
        requirements=requirements,
        regions=regions,
        edits=edits,
        preservation=preservation,
        references=(),
        region_guide=None,
        native_mask=PARTIAL_MASK_REQUEST.native_mask,
        soft_mask=None,
        selected_mask_transport=MaskTransport.NATIVE_MASK,
        source=PARTIAL_MASK_REQUEST.source,
        prompt_revision="V06",
        rewritten_intent=None,
    )
    compiled = compile_flux_correction_edit_instruction(req_double)  # type: ignore[arg-type]
    assert compiled.text == rendered
    assert (
        compiled.template_sha256 != hashlib.sha256(b"Edit the SOURCE image in place.").hexdigest()
    )


def test_flux_prompt_class_sweep_across_operations_and_keep_constraints() -> None:
    from image_correction.change_kinds import ChangeKind
    from image_correction.editor_projection import editor_requirements

    def row(
        identifier: str,
        kind: RequirementKind,
        text: str,
        *,
        status: RequirementStatus = RequirementStatus.VIOLATED,
        depends_on: tuple[str, ...] = (),
        requested_edit: bool = False,
    ) -> SimpleNamespace:
        return SimpleNamespace(
            id=identifier,
            kind=kind,
            text=text,
            status=status,
            depends_on=depends_on,
            requested_edit=requested_edit,
            negative_target=None,
            source=SimpleNamespace(start=None, end=None),
        )

    def _plan_ns(**fields: object) -> SimpleNamespace:
        ns = SimpleNamespace(**fields)
        ns.model_copy = lambda *, update: _plan_ns(**{**fields, **update})
        return ns

    # 1. Replace: old removed negative excluded from Required results, new item kept there.
    replace_plan = _plan_ns(
        edit_job="edit-v1",
        requirements=[
            row("r-old-neg", RequirementKind.NEGATIVE, "bát mì trên bàn", requested_edit=True),
            row("r-new-ent", RequirementKind.ENTITY, "một bát phở bò"),
            row(
                "r-keep-neg",
                RequirementKind.NEGATIVE,
                "no extra bowls",
                status=RequirementStatus.SATISFIED,
            ),
        ],
        edits=[
            SimpleNamespace(
                id="ed-replace",
                requirement_ids=("r-old-neg", "r-new-ent"),
                operation=EditOperationKind.REPLACE,
                change_kind=ChangeKind.OBJECT_REPLACE,
                target_entity_ids=("e1",),
                region_ids=("reg1",),
                reference_ids=(),
                change_instruction="Replace the noodle bowl with beef pho.",
                preserve_content=("table surface",),
                preserve_requirement_ids=None,
                replacement_source_id=None,
            )
        ],
        regions=[SimpleNamespace(id="reg1", kind="existing", purpose="Bowl area.")],
    )
    replace_text = compile_flux_correction_plan(replace_plan)  # type: ignore[arg-type]
    required = _required_results_section(replace_text)
    assert "một bát phở bò" in required
    assert "bát mì trên bàn" not in required
    assert "no extra bowls" not in required
    assert "  Remove: bát mì trên bàn" in replace_text
    assert "  For: một bát phở bò" in replace_text
    assert "Keep absent:\n- no extra bowls\n" in replace_text

    # 2. Counted removal (`kind=COUNT`, `operation=REMOVE`, `change_kind=OBJECT_REMOVE`).
    cnt_plan = _plan_ns(
        edit_job="edit-v1",
        requirements=[row("r-cnt", RequirementKind.COUNT, "one of the birds")],
        edits=[
            SimpleNamespace(
                id="ed-cnt",
                requirement_ids=("r-cnt",),
                operation=EditOperationKind.REMOVE,
                change_kind=ChangeKind.OBJECT_REMOVE,
                target_entity_ids=("e1",),
                region_ids=("reg1",),
                reference_ids=(),
                change_instruction="Remove the middle sparrow from the wire.",
                preserve_content=("wire and sky",),
                preserve_requirement_ids=None,
                replacement_source_id=None,
            )
        ],
        regions=[SimpleNamespace(id="reg1", kind="existing", purpose="Middle sparrow.")],
    )
    cnt_text = compile_flux_correction_plan(cnt_plan)  # type: ignore[arg-type]
    assert "Required results:" not in cnt_text
    assert "  Remove: one of the birds" in cnt_text

    # 3. Positive ADD and GLOBAL operations stay in Required results / For.
    for op, ck, label_text, region_kind in (
        (EditOperationKind.ADD, ChangeKind.OBJECT_ADD, "a small potted plant", "placement"),
        (EditOperationKind.GLOBAL, ChangeKind.BACKGROUND, "Ha Long Bay background", "global"),
    ):
        pos_plan = _plan_ns(
            edit_job="edit-v1",
            requirements=[row("r-pos", RequirementKind.ENTITY, label_text)],
            edits=[
                SimpleNamespace(
                    id="ed-pos",
                    requirement_ids=("r-pos",),
                    operation=op,
                    change_kind=ck,
                    target_entity_ids=("e1",) if op is not EditOperationKind.GLOBAL else (),
                    region_ids=("reg1",),
                    reference_ids=(),
                    change_instruction=f"Update scene for {label_text}.",
                    preserve_content=("subject pose",),
                    preserve_requirement_ids=None,
                    replacement_source_id=None,
                )
            ],
            regions=[SimpleNamespace(id="reg1", kind=region_kind, purpose="Target area.")],
        )
        bindings, _ = editor_requirements(pos_plan, pos_plan.edits)  # type: ignore[arg-type]
        assert not bindings[0].removal
        pos_text = compile_flux_correction_plan(
            pos_plan,  # type: ignore[arg-type]
            mask_transport=(
                MaskTransport.NONE if op is EditOperationKind.GLOBAL else MaskTransport.NATIVE_MASK
            ),
        )
        assert label_text in _required_results_section(pos_text)
        assert f"  For: {label_text}" in pos_text


def _safe_target_strategy():
    import unicodedata

    from hypothesis import strategies as st

    return (
        st.text(
            alphabet=st.characters(
                whitelist_categories=("Ll", "Lu"),
                whitelist_characters=" ",
            ),
            min_size=3,
            max_size=24,
        )
        .map(lambda s: unicodedata.normalize("NFC", " ".join(s.split())))
        .filter(
            lambda s: (
                len(s) >= 3
                and "the" not in s.lower()
                and "remove" not in s.lower()
                and "add" not in s.lower()
                and "green" not in s.lower()
                and "lamp" not in s.lower()
                and s not in "remove the , add green lamp"
            )
        )
    )


def _hypothesis_object_remove_property() -> None:
    from hypothesis import given
    from hypothesis import strategies as st

    @given(entity=_safe_target_strategy(), add_positive=st.booleans())
    def _check(entity: str, add_positive: bool) -> None:
        from image_correction.audit_plan import (
            AuditPlan,
            AuditPlanValidationContext,
            ObservationType,
            RegionSelection,
        )
        from image_correction.change_kinds import (
            ChangeKind,
            ChangeKindGate,
            ChangeScope,
            grants_from_pairs,
        )
        from image_correction.contracts import CorrectionPolicy
        from image_correction.observation_audit import (
            EditProposal,
            ObservationVerdict,
            assemble_audit_plan,
        )
        from tests.support.planner_payload import model_item, model_ledger

        target = f"the {entity}"
        add_text = "green lamp"
        if add_positive:
            prompt = f"remove {target}, {add_text}"
            rows = [
                model_item(
                    prompt,
                    target,
                    "negative",
                    change_kind="object_remove",
                    requested_edit=True,
                    depends_on=(2,),
                    negative_target=2,
                ),
                model_item(
                    prompt,
                    add_text,
                    "attribute",
                    change_kind="attribute",
                    depends_on=(3,),
                ),
                model_item(prompt, entity, "entity", change_kind="object_add"),
                model_item(prompt, "lamp", "entity", change_kind="object_add"),
            ]
        else:
            prompt = f"remove {target}"
            rows = [
                model_item(
                    prompt,
                    target,
                    "negative",
                    change_kind="object_remove",
                    requested_edit=True,
                    depends_on=(1,),
                    negative_target=1,
                ),
                model_item(prompt, entity, "entity", change_kind="object_add"),
            ]
        trusted = model_ledger(prompt, rows, edit_instruction=True)
        verdict_by_text = {
            target: ObservationVerdict(
                RequirementStatus.VIOLATED, ObservationType.VISIBLE, "Seen."
            ),
            entity: ObservationVerdict(
                RequirementStatus.SATISFIED, ObservationType.VISIBLE, "Seen."
            ),
        }
        proposal_by_text = {
            target: EditProposal(
                "existing_object",
                target,
                EditOperationKind.REMOVE,
                "Remove target.",
                selection=RegionSelection.ONE,
            ),
        }
        if add_positive:
            verdict_by_text[add_text] = ObservationVerdict(
                RequirementStatus.VIOLATED, ObservationType.VISIBLE, "Blue."
            )
            verdict_by_text["lamp"] = ObservationVerdict(
                RequirementStatus.SATISFIED, ObservationType.VISIBLE, "Seen."
            )
            proposal_by_text[add_text] = EditProposal(
                "existing_object",
                "lamp",
                EditOperationKind.ATTRIBUTE,
                "Paint lamp green.",
                selection=RegionSelection.ONE,
            )
        verdicts = tuple(verdict_by_text[item.text] for item in trusted.requirements)
        proposals = {
            index: proposal_by_text[item.text]
            for index, item in enumerate(trusted.requirements)
            if item.text in proposal_by_text
        }
        payload = assemble_audit_plan(ledger=trusted, verdicts=verdicts, proposals=proposals)
        allowed = grants_from_pairs(
            [
                (ChangeKind.OBJECT_REMOVE, ChangeScope.TARGET),
                (ChangeKind.OBJECT_ADD, ChangeScope.TARGET),
                (ChangeKind.ATTRIBUTE, ChangeScope.TARGET),
            ]
        )
        gate = ChangeKindGate(
            requested=allowed,
            ceiling=allowed,
            requirement_kinds={item.id: item.change_kind for item in trusted.requirements},
            negative_requirement_ids=frozenset(
                item.id for item in trusted.requirements if item.kind.value == "negative"
            ),
            requested_edit_requirement_ids=frozenset(
                item.id for item in trusted.requirements if item.requested_edit
            ),
        )
        plan = AuditPlan.validate_payload(
            payload,
            context=AuditPlanValidationContext(
                original_prompt=prompt,
                policy=CorrectionPolicy(max_extra_vlm_calls=0, change_kinds=()),
                change_kind_gate=gate,
            ),
        )
        assert plan.edits
        rendered = compile_flux_correction_plan(plan)
        assert target not in _required_results_section(rendered)
        assert f"  Remove: {target}" in rendered
        if add_positive:
            assert add_text in _required_results_section(rendered)
        else:
            assert "Required results:" not in rendered

    _check()


def test_hypothesis_object_remove_target_never_in_required_results() -> None:
    _hypothesis_object_remove_property()


def _section_between(text: str, start_marker: str, stop_markers: tuple[str, ...]) -> str:
    if start_marker not in text:
        return ""
    after = text.split(start_marker, 1)[1]
    end = len(after)
    for marker in stop_markers:
        pos = after.find(marker)
        if pos != -1 and pos < end:
            end = pos
    return after[:end]


def _compile_all_routes(request: Any) -> dict[str, str]:
    from image_correction.edit_compiler import compile_edit_instruction
    from image_correction.local_editor import compile_sdxl_clip_instruction
    from image_correction.openai_images_editor import compile_images_edit_instruction
    from image_correction.reference_prompt_compiler import (
        FLUX_DIRECT_PROMPT_ID,
        GEMINI_DIRECT_PROMPT_ID,
        OPENAI_IMAGE_DIRECT_PROMPT_ID,
        QWEN_DIRECT_PROMPT_ID,
        ROUTE_PROMPT_IDS,
        compile_gemini_instruction,
        compile_openai_image_instruction,
    )

    masked = request.model_copy(
        update={
            "selected_mask_transport": MaskTransport.NATIVE_MASK,
            "region_guide": None,
        }
    )
    unmasked = request.model_copy(
        update={
            "selected_mask_transport": MaskTransport.NONE,
            "native_mask": None,
            "region_guide": None,
        }
    )
    compiled = {
        "FLUX_CORRECTION_COMPACT_V1": compile_images_edit_instruction(
            masked, projection="flux_correction_compact_v1", reference_tag_style=None
        ).text,
        "FLUX_REFERENCE_COMPACT_V2": compile_images_edit_instruction(
            masked, projection="flux_reference_compact_v2", reference_tag_style=None
        ).text,
        "QWEN_IMAGE_INDEXED_V1": compile_images_edit_instruction(
            unmasked, projection="qwen_image_indexed_v1", reference_tag_style="qwen_angle"
        ).text,
        "GEMINI_INDEXED_V1": compile_gemini_instruction(unmasked).text,
        "OPENAI_IMAGE_INDEXED_V1": compile_openai_image_instruction(unmasked).text,
        "EDIT_INSTRUCTION_V06": compile_edit_instruction(masked).text,
        "SDXL_CLIP_V1": compile_sdxl_clip_instruction(masked).text,
    }
    # The direct forms need a user sentence and print no plan row (test_editor_text_direct.py).
    direct = {
        FLUX_DIRECT_PROMPT_ID,
        QWEN_DIRECT_PROMPT_ID,
        GEMINI_DIRECT_PROMPT_ID,
        OPENAI_IMAGE_DIRECT_PROMPT_ID,
    }
    assert direct < ROUTE_PROMPT_IDS
    assert frozenset(compiled) == ROUTE_PROMPT_IDS - direct
    return compiled


@pytest.mark.parametrize(
    ("count_text", "entity_text", "instruction"),
    [
        ("Three red apples", "red apple", "Remove the extra apple so three red apples remain."),
        ("3 quả táo đỏ", "quả táo đỏ", "Xóa bớt một quả táo để còn lại 3 quả táo đỏ."),
    ],
)
def test_t1_count_surplus_remove_stays_positive_across_all_route_compilers(
    count_text: str, entity_text: str, instruction: str
) -> None:
    from image_correction.change_kinds import ChangeKind
    from image_correction.editor_contracts import (
        EditBinding,
        RegionBinding,
        RegionSupportKind,
        RequirementBinding,
        RequirementDisposition,
        requirement_is_absence,
        requirement_is_positive_repair,
    )
    from image_correction.editor_projection import editor_requirements

    plan = SimpleNamespace(
        requirements=[
            SimpleNamespace(
                id="r-count",
                kind=RequirementKind.COUNT,
                text=count_text,
                status=RequirementStatus.VIOLATED,
                depends_on=("r-ent",),
                requested_edit=False,
                negative_target=None,
            ),
            SimpleNamespace(
                id="r-ent",
                kind=RequirementKind.ENTITY,
                text=entity_text,
                status=RequirementStatus.SATISFIED,
                depends_on=(),
                requested_edit=False,
                negative_target=None,
            ),
        ],
        edits=[
            SimpleNamespace(
                id="ed-count",
                requirement_ids=("r-count",),
                operation=EditOperationKind.REMOVE,
                change_kind=ChangeKind.COUNT,
                target_entity_ids=("e-apple",),
                region_ids=("reg1",),
                reference_ids=(),
                change_instruction=instruction,
                preserve_content=("wooden bowl",),
                preserve_requirement_ids=None,
                replacement_source_id=None,
            )
        ],
        regions=[SimpleNamespace(id="reg1", kind="existing", purpose="One surplus red apple.")],
    )
    plan.model_copy = lambda *, update: plan
    bindings, _ = editor_requirements(plan, tuple(plan.edits))  # type: ignore[arg-type]
    by_id = {item.requirement_id: item for item in bindings}
    assert by_id["r-count"].disposition is RequirementDisposition.REPAIR
    assert not by_id["r-count"].removal
    assert not requirement_is_absence(by_id["r-count"])
    assert requirement_is_positive_repair(by_id["r-count"])

    base = build_request(transport=MaskTransport.NATIVE_MASK)
    req = base.model_copy(
        update={
            "requirements": (
                RequirementBinding(
                    requirement_id="r-count",
                    text=count_text,
                    disposition=RequirementDisposition.REPAIR,
                    mandatory=True,
                    removal=by_id["r-count"].removal,
                ),
                RequirementBinding(
                    requirement_id="r-ent",
                    text=entity_text,
                    disposition=RequirementDisposition.PROTECT,
                    mandatory=True,
                ),
            ),
            "regions": (
                RegionBinding(
                    region_id="reg1",
                    support_kind=RegionSupportKind.VISIBLE,
                    requirement_ids=("r-count",),
                    edit_ids=("ed-count",),
                    source_sha256=base.source.descriptor.sha256,
                    description="One surplus red apple.",
                ),
            ),
            "edits": (
                EditBinding(
                    edit_id="ed-count",
                    requirement_ids=("r-count",),
                    region_ids=("reg1",),
                    preservation_ids=("preserve-1",),
                    change_instruction=instruction,
                ),
            ),
            "native_mask": base.native_mask.model_copy(  # type: ignore[union-attr]
                update={"region_ids": ("reg1",), "edit_ids": ("ed-count",)}
            ),
        }
    )
    rendered = _compile_all_routes(req)
    assert f"- {count_text}" in _required_results_section(rendered["FLUX_CORRECTION_COMPACT_V1"])
    assert f"  For: {count_text}" in rendered["FLUX_CORRECTION_COMPACT_V1"]
    assert f"Remove: {count_text}" not in rendered["FLUX_CORRECTION_COMPACT_V1"]
    for prompt_id in ("FLUX_REFERENCE_COMPACT_V2", "QWEN_IMAGE_INDEXED_V1", "GEMINI_INDEXED_V1"):
        outcomes = _section_between(rendered[prompt_id], "Required outcomes:\n", ("\nChanges:",))
        assert f"- {count_text}" in outcomes
        assert f"For: {count_text}" in rendered[prompt_id]
        assert f"Remove: {count_text}" not in rendered[prompt_id]
    assert f"- [r-count] (repair, mandatory) {count_text}" in rendered["EDIT_INSTRUCTION_V06"]
    assert f"Remove: {count_text}" not in rendered["EDIT_INSTRUCTION_V06"]
    assert rendered["SDXL_CLIP_V1"].startswith(count_text)


def test_constraint_negatives_and_sdxl_removals_across_all_route_compilers() -> None:
    from image_correction.editor_contracts import (
        EditBinding,
        RegionBinding,
        RegionSupportKind,
        RequirementBinding,
        RequirementDisposition,
    )

    removed_target = "the bicycle leaning against the wall."
    text_constraint = '"SALE"'
    vi_constraint = "không có người đi bộ"
    instruction = "Clean brick wall filling the left edge."
    base = build_request(transport=MaskTransport.NATIVE_MASK)
    req = base.model_copy(
        update={
            "requirements": (
                RequirementBinding(
                    requirement_id="req-rem",
                    text=removed_target,
                    disposition=RequirementDisposition.REPAIR,
                    mandatory=True,
                    removal=True,
                ),
                RequirementBinding(
                    requirement_id="req-sale",
                    text=text_constraint,
                    disposition=RequirementDisposition.CONSTRAINT,
                    mandatory=True,
                ),
                RequirementBinding(
                    requirement_id="req-vi",
                    text=vi_constraint,
                    disposition=RequirementDisposition.CONSTRAINT,
                    mandatory=True,
                ),
                RequirementBinding(
                    requirement_id="req-keep",
                    text="Brick wall stays intact.",
                    disposition=RequirementDisposition.PROTECT,
                    mandatory=True,
                ),
            ),
            "regions": (
                RegionBinding(
                    region_id="reg1",
                    support_kind=RegionSupportKind.VISIBLE,
                    requirement_ids=("req-rem",),
                    edit_ids=("ed1",),
                    source_sha256=base.source.descriptor.sha256,
                    description="Left brick wall area.",
                ),
            ),
            "edits": (
                EditBinding(
                    edit_id="ed1",
                    requirement_ids=("req-rem",),
                    region_ids=("reg1",),
                    preservation_ids=("preserve-1",),
                    change_instruction=instruction,
                ),
            ),
            "native_mask": base.native_mask.model_copy(  # type: ignore[union-attr]
                update={"region_ids": ("reg1",), "edit_ids": ("ed1",)}
            ),
        }
    )
    rendered = _compile_all_routes(req)
    compact = rendered["FLUX_CORRECTION_COMPACT_V1"]
    assert "Required results:" not in compact
    assert f"  Remove: {removed_target}" in compact
    assert f"Keep absent:\n- {text_constraint}\n- {vi_constraint}\n" in compact

    for prompt_id in ("FLUX_REFERENCE_COMPACT_V2", "QWEN_IMAGE_INDEXED_V1", "GEMINI_INDEXED_V1"):
        text = rendered[prompt_id]
        assert "Required outcomes:" not in text
        assert f"Remove: {removed_target}" in text
        keep_absent = _section_between(text, "Keep absent:\n", ("\nReturn ", "\nKeep "))
        assert f"- {text_constraint}" in keep_absent
        assert f"- {vi_constraint}" in keep_absent
    for negative in ("do not", "don't", "never", "avoid", "no "):
        assert negative not in rendered["FLUX_REFERENCE_COMPACT_V2"].casefold()

    v06 = rendered["EDIT_INSTRUCTION_V06"]
    assert f"- [req-rem] (remove, mandatory) Remove: {removed_target}" in v06
    assert f"- [req-sale] (constraint, mandatory) Keep absent: {text_constraint}" in v06
    assert f"- [req-vi] (constraint, mandatory) Keep absent: {vi_constraint}" in v06
    assert f"(constraint, mandatory) {text_constraint}" not in v06

    sdxl = rendered["SDXL_CLIP_V1"]
    assert removed_target.rstrip(".") not in sdxl
    assert text_constraint not in sdxl
    assert vi_constraint not in sdxl
    assert sdxl == f"{instruction.rstrip('.')}."


def test_hypothesis_polarity_across_all_route_prompt_ids() -> None:
    from hypothesis import given
    from hypothesis import strategies as st

    from image_correction.change_kinds import ChangeKind
    from image_correction.editor_contracts import (
        EditBinding,
        RegionBinding,
        RegionSupportKind,
        RequirementBinding,
        RequirementDisposition,
        requirement_is_absence,
        requirement_is_positive_repair,
    )
    from image_correction.editor_projection import editor_requirements

    base = build_request(transport=MaskTransport.NATIVE_MASK)

    @given(
        kind=st.sampled_from(tuple(RequirementKind)),
        disposition=st.sampled_from(tuple(RequirementDisposition)),
        operation=st.sampled_from(tuple(EditOperationKind)),
        change_kind=st.sampled_from((None, *tuple(ChangeKind))),
        vi_mode=st.booleans(),
    )
    def _check(
        kind: RequirementKind,
        disposition: RequirementDisposition,
        operation: EditOperationKind,
        change_kind: ChangeKind | None,
        vi_mode: bool,
    ) -> None:
        item_text = "mục tiêu thử nghiệm độc nhất" if vi_mode else "unique target token xyz"
        pos_text = "kết quả dương tính cố định" if vi_mode else "baseline positive state abc"

        if disposition is RequirementDisposition.REPAIR:
            plan_req = SimpleNamespace(
                id="r-subject",
                kind=kind,
                text=item_text,
                status=RequirementStatus.VIOLATED,
                depends_on=(),
                requested_edit=(kind is RequirementKind.NEGATIVE),
                negative_target=None,
            )
            plan_edit = SimpleNamespace(
                id="ed-1",
                requirement_ids=("r-subject",),
                operation=operation,
                change_kind=change_kind,
                target_entity_ids=("e-1",) if operation is not EditOperationKind.GLOBAL else (),
                region_ids=("reg-1",),
                reference_ids=(),
                change_instruction="Perform the requested visual change.",
                preserve_content=("scene background",),
                preserve_requirement_ids=None,
                replacement_source_id=None,
            )
            plan = SimpleNamespace(
                requirements=[plan_req],
                edits=[plan_edit],
                regions=[SimpleNamespace(id="reg-1", kind="existing", purpose="Target region.")],
            )
            plan.model_copy = lambda *, update: plan
            bindings, _ = editor_requirements(plan, (plan_edit,))  # type: ignore[arg-type]
            subject_binding = bindings[0]
            expected_removal = (
                kind is RequirementKind.NEGATIVE
                or change_kind is ChangeKind.OBJECT_REMOVE
                or (
                    change_kind is None
                    and operation is EditOperationKind.REMOVE
                    and kind is not RequirementKind.COUNT
                )
            )
            assert subject_binding.disposition is RequirementDisposition.REPAIR
            assert subject_binding.removal is expected_removal
            expected_absence = expected_removal
        else:
            subject_binding = RequirementBinding(
                requirement_id="r-subject",
                text=item_text,
                disposition=disposition,
                mandatory=True,
                removal=False,
            )
            expected_absence = disposition is RequirementDisposition.CONSTRAINT

        assert requirement_is_absence(subject_binding) is expected_absence
        assert requirement_is_positive_repair(subject_binding) is (
            disposition is RequirementDisposition.REPAIR and not expected_absence
        )

        # Keep one independent positive repair so every EditRequest stays valid across compilers.
        pos_binding = RequirementBinding(
            requirement_id="r-pos",
            text=pos_text,
            disposition=RequirementDisposition.REPAIR,
            mandatory=True,
            removal=False,
        )
        edit_reqs = (
            ("r-pos", "r-subject") if disposition is RequirementDisposition.REPAIR else ("r-pos",)
        )
        req = base.model_copy(
            update={
                "requirements": (pos_binding, subject_binding),
                "regions": (
                    RegionBinding(
                        region_id="reg-1",
                        support_kind=RegionSupportKind.VISIBLE,
                        requirement_ids=edit_reqs,
                        edit_ids=("ed-1",),
                        source_sha256=base.source.descriptor.sha256,
                        description="Target region.",
                    ),
                ),
                "edits": (
                    EditBinding(
                        edit_id="ed-1",
                        requirement_ids=edit_reqs,
                        region_ids=("reg-1",),
                        preservation_ids=("preserve-1",),
                        change_instruction="Perform the requested visual change.",
                    ),
                ),
                "native_mask": base.native_mask.model_copy(  # type: ignore[union-attr]
                    update={"region_ids": ("reg-1",), "edit_ids": ("ed-1",)}
                ),
            }
        )
        rendered = _compile_all_routes(req)

        compact = rendered["FLUX_CORRECTION_COMPACT_V1"]
        compact_req = _required_results_section(compact)
        compact_absent = _section_between(compact, "Keep absent:\n", ("\nMatch ",))
        if requirement_is_positive_repair(subject_binding):
            assert f"- {item_text}" in compact_req
            assert f"  For: {item_text}" in compact
            assert item_text not in compact_absent
        elif disposition is RequirementDisposition.CONSTRAINT:
            assert item_text not in compact_req
            assert f"- {item_text}" in compact_absent
        elif expected_absence:
            assert item_text not in compact_req
            assert f"  Remove: {item_text}" in compact
            assert item_text not in compact_absent
        else:
            assert item_text not in compact_req
            assert item_text not in compact_absent

        for prompt_id in (
            "FLUX_REFERENCE_COMPACT_V2",
            "QWEN_IMAGE_INDEXED_V1",
            "GEMINI_INDEXED_V1",
        ):
            text = rendered[prompt_id]
            outcomes = _section_between(text, "Required outcomes:\n", ("\nChanges:",))
            keep_absent = _section_between(text, "Keep absent:\n", ("\nReturn ",))
            if requirement_is_positive_repair(subject_binding):
                assert f"- {item_text}" in outcomes
                assert f"For: {item_text}" in text
                assert item_text not in keep_absent
            elif disposition is RequirementDisposition.CONSTRAINT:
                assert item_text not in outcomes
                assert f"- {item_text}" in keep_absent
            elif expected_absence:
                assert item_text not in outcomes
                assert f"Remove: {item_text}" in text
                assert item_text not in keep_absent
            else:
                assert item_text not in outcomes
                assert item_text not in keep_absent

        v06 = rendered["EDIT_INSTRUCTION_V06"]
        if disposition is RequirementDisposition.CONSTRAINT:
            assert f"- [r-subject] (constraint, mandatory) Keep absent: {item_text}" in v06
        elif expected_absence:
            assert f"- [r-subject] (remove, mandatory) Remove: {item_text}" in v06
        elif disposition is RequirementDisposition.REPAIR:
            assert f"- [r-subject] (repair, mandatory) {item_text}" in v06
        else:
            assert f"- [r-subject] (protect, mandatory) {item_text}" in v06

        sdxl = rendered["SDXL_CLIP_V1"]
        if requirement_is_positive_repair(subject_binding):
            assert item_text in sdxl
        else:
            assert item_text not in sdxl

    _check()
