"""CPU evidence for the versioned FLUX correction projection and token budget."""

from __future__ import annotations

import copy
import hashlib
from datetime import UTC, datetime
from pathlib import Path
from types import SimpleNamespace

import pytest
import yaml
from pydantic import ValidationError
from test_audit_plan import valid_plan, validate, validation_context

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
from image_correction.reference_prompt_compiler import reference_subject
from image_correction.references import ReferenceRole

ROOT = Path(__file__).resolve().parents[2]
TOKENIZER = ROOT / "models/editors/flux2-klein-native-mask/components/tokenizer"


def job_f_plan() -> SimpleNamespace:
    """Text-only, test-owned reconstruction of the exact saved job-f edit plan."""

    return SimpleNamespace(
        requirements=[
            SimpleNamespace(id="req-mug", text="white ceramic mug"),
            SimpleNamespace(id="req-handle", text="red handle"),
            SimpleNamespace(id="req-table", text="wooden table"),
            SimpleNamespace(id="req-light", text="soft window light"),
        ],
        edits=[
            SimpleNamespace(
                id="edit-handle",
                requirement_ids=("req-handle",),
                region_ids=("region-handle",),
                reference_ids=(),
                change_instruction="Change the handle color from white to red.",
                preserve_content=("white ceramic mug", "wooden table", "soft window light"),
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
        native_mask=None,
        selected_mask_transport=MaskTransport.NATIVE_MASK,
        source=SimpleNamespace(descriptor=SimpleNamespace()),
        prompt_revision="V06",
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
    return plan, SimpleNamespace(destination_bindings=(binding,))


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
    return plan, SimpleNamespace(destination_bindings=(binding, second_binding))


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

    from image_correction.correction_production import (
        _candidate_flux_budget_fits,
        _flux_route_budget_fits,
    )

    plan, context = _reference_plan_and_context()
    prompt = compile_flux_plan_prompt(
        plan,  # type: ignore[arg-type]
        projection="flux_reference_compact_v2",
        mask_transport=MaskTransport.NATIVE_MASK,
        references=context,  # type: ignore[arg-type]
    )
    # The subject is the ENTITY text q2 depends on (a legacy sentence-style fixture).
    assert (
        "Image 2 shows the person is present. Use it for the component it shows; "
        "take only its shirt color." in prompt
    )
    routes = {
        "reference": (
            fake_counter(limit=512),
            "flux_reference_compact_v2",
            MaskTransport.NATIVE_MASK,
            16_384,
        ),
        "compact": (
            fake_counter(limit=512),
            "flux_correction_compact_v1",
            MaskTransport.NATIVE_MASK,
            16_384,
        ),
    }
    assert _flux_route_budget_fits(plan, "reference", context, routes)  # type: ignore[arg-type]
    assert not _flux_route_budget_fits(plan, "compact", context, routes)  # type: ignore[arg-type]
    assert _candidate_flux_budget_fits(
        plan,  # type: ignore[arg-type]
        ("compact", "reference"),
        lambda _service: context,  # type: ignore[arg-type]
        routes,
    )


@pytest.mark.parametrize("projection", ["flux_correction_compact_v1", "flux_reference_compact_v2"])
def test_character_cap_is_checked_at_review_and_exact_boundary(projection: str) -> None:
    from prompt_token_fakes import fake_counter

    from image_correction.correction_production import (
        _candidate_flux_budget_fits,
        _flux_route_budget_fits,
    )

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
    at_limit = {"selected": (counter, projection, mask, len(prompt))}
    below_limit = {"selected": (counter, projection, mask, len(prompt) - 1)}
    assert _flux_route_budget_fits(plan, "selected", context, at_limit)  # type: ignore[arg-type]
    assert _candidate_flux_budget_fits(
        plan,
        ("selected",),
        lambda _service: context,
        at_limit,  # type: ignore[arg-type]
    )
    assert not _flux_route_budget_fits(
        plan,
        "selected",
        context,
        below_limit,  # type: ignore[arg-type]
    )
    assert not _candidate_flux_budget_fits(
        plan,
        ("selected",),
        lambda _service: context,
        below_limit,  # type: ignore[arg-type]
    )
    assert _candidate_flux_budget_fits(
        plan,
        ("selected", "other"),
        lambda _service: context,
        below_limit,  # type: ignore[arg-type]
    )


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
        support_request=SimpleNamespace(reviewed_plan=SimpleNamespace(plan=plan)),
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
            return SimpleNamespace(references=context)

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
        flux_budget_routes={"selected": (counter, projection, MaskTransport.NATIVE_MASK, 1)},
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

    from image_correction.correction_production import _flux_route_budget_fits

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
        "reference": (
            fake_counter(limit=512),
            "flux_reference_compact_v2",
            MaskTransport.NATIVE_MASK,
            16_384,
        )
    }
    assert _flux_route_budget_fits(
        literal_plan,
        "reference",
        context,
        routes,  # type: ignore[arg-type]
    )
    from image_correction.reference_prompt_compiler import ReferencePromptError

    with pytest.raises(ReferencePromptError) as raised:
        _flux_route_budget_fits(
            indexed_plan,
            "reference",
            context,
            routes,  # type: ignore[arg-type]
        )
    assert raised.value.code == "prompt_index_token_in_plan_text"


@pytest.mark.parametrize("later", ["absent", "compiler", "budget", "fits"])
def test_candidate_budget_helper_preserves_compiler_reason_without_budget_masking(
    monkeypatch: pytest.MonkeyPatch, later: str
) -> None:
    import image_correction.correction_production as production
    from image_correction.reference_prompt_compiler import ReferencePromptError

    error = ReferencePromptError("reference_subject_missing", "test-owned compiler refusal")

    def check_double(_plan, service_id, _references, _routes):
        if service_id == "first" or later == "compiler":
            raise error
        return later == "fits"

    monkeypatch.setattr(production, "_flux_route_budget_fits", check_double)
    services = ("first",) if later == "absent" else ("first", "second")
    routes = dict.fromkeys(services, object())
    if later in {"absent", "compiler", "budget"}:
        with pytest.raises(ReferencePromptError) as raised:
            production._candidate_flux_budget_fits(None, services, lambda _service: None, routes)
        assert raised.value is error
    else:
        assert production._candidate_flux_budget_fits(
            None, services, lambda _service: None, routes
        ) is (later == "fits")


def test_overlong_validated_reference_plan_is_refused_before_authorization() -> None:
    from image_correction.correction_production import (
        _candidate_flux_budget_fits,
        _flux_route_budget_fits,
    )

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
        "reference": (counter, "flux_reference_compact_v2", MaskTransport.NATIVE_MASK, 16_384)
    }
    assert not _flux_route_budget_fits(
        long_plan,
        "reference",
        context,
        routes,  # type: ignore[arg-type]
    )
    assert not _candidate_flux_budget_fits(
        long_plan,
        ("reference",),
        lambda _service: context,  # type: ignore[arg-type]
        routes,
    )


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
        support_request=SimpleNamespace(reviewed_plan=SimpleNamespace(plan=plan)),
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
    routes = {"reference": (counter, "flux_reference_compact_v2", MaskTransport.NONE, 16_384)}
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
            return SimpleNamespace(references=context)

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
        flux_budget_routes=routes,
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
            .flux_prompt_contract.max_tokens,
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
    route = payload["editor"]["openai_images_routes"]["flux2-klein-images-edit"]
    listener["flux_prompt_contract"]["max_tokens"] = 384
    route["flux_prompt_contract"]["max_tokens"] = 384
    validated = RuntimeSettings.model_validate(payload)
    assert validated.editor.local_services["flux2-klein"].flux_prompt_contract.max_tokens == 384
    mismatch = copy.deepcopy(payload)
    mismatch["editor"]["openai_images_routes"]["flux2-klein-images-edit"]["flux_prompt_contract"][
        "max_tokens"
    ] = 383
    with pytest.raises(ValidationError, match="prompt identity differs"):
        RuntimeSettings.model_validate(mismatch)
    changed_template = copy.deepcopy(payload)
    changed_template["editor"]["local_services"]["flux2-klein"]["flux_prompt_contract"]["files"][
        "chat_template.jinja"
    ] = "0" * 64
    with pytest.raises(ValidationError, match="tokenizer or chat template differs"):
        RuntimeSettings.model_validate(changed_template)
    above_model_limit = copy.deepcopy(payload)
    above_model_limit["editor"]["local_services"]["flux2-klein"]["flux_prompt_contract"][
        "max_tokens"
    ] = 513
    with pytest.raises(ValidationError, match="currently qualified project ceiling"):
        RuntimeSettings.model_validate(above_model_limit)


def test_declared_tokenizer_files_equal_the_approved_component_manifest() -> None:
    import json

    manifest = json.loads((ROOT / FLUX2_KLEIN_COMPONENT_MANIFEST_PATH).read_text(encoding="utf-8"))
    observed = {
        item["filename"].removeprefix("tokenizer/"): item["sha256"]
        for item in manifest["files"]
        if item["role"] == "tokenizer"
    }
    assert observed == FLUX_TOKENIZER_FILES
