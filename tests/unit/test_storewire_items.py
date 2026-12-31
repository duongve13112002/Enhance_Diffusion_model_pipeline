"""What the editor is told about each item of a stored picture (T22b S9 part 2, items 3 to 6).

R-206, R-261, R-267. Labelled doubles only: synthetic pictures and bundles and an editor double
that records its request. The store, the registry, the allocation, the support assembly and the
prompt compilers are the real ones. Nothing here is live model evidence.
"""

from __future__ import annotations

from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest

import image_correction.support_assembly as assembly_module
from image_correction.audit_plan import AuditPlan, EditOperationKind
from image_correction.auto_reference_synthesis import edit_instruction
from image_correction.correction_jobs import AutoReferenceRevokedError
from image_correction.correction_pipeline import CorrectionPipeline
from image_correction.deterministic_composite import NATIVE_ONLY_PRESERVATION
from image_correction.edit_compiler import (
    compile_edit_instruction,
    compile_flux_correction_edit_instruction,
)
from image_correction.editor_contracts import MaskTransport, ReferenceSupport
from image_correction.evaluation_replay import ReviewedPlanReplay, canonical_plan_sha256
from image_correction.flux_correction_prompt import compile_flux_correction_instruction
from image_correction.local_editor import compile_sdxl_clip_instruction
from image_correction.reference_prompt_compiler import (
    ReferencePromptError,
    compile_flux_reference_edit_instruction,
    compile_flux_reference_text,
    compile_gemini_instruction,
    compile_openai_image_instruction,
    compile_qwen_indexed_instruction,
)
from image_correction.support_assembly import (
    CandidateApproval,
    assemble_correction_pipeline_input,
    policy_sha256,
)
from image_correction.user_mask import OUT_OF_REGION_UNSUPPORTED
from tests.unit import test_auto_reference_execution as execution
from tests.unit.auto_reference_doubles import capabilities_double
from tests.unit.out_of_region_fixtures import masked_request
from tests.unit.test_storeedit import (
    BOTH,
    BOTH_ASSET,
    EDITS,
    HAT,
    HAT_NAME,
    NAMES,
    ROBE,
    ROBE_NAME,
    allocate,
    outcomes,
    representative,
    two_item_store,
    two_item_support,
)
from tests.unit.test_storewire import sent_request
from tests.unit.test_support_assembly import SamExecutor, _capabilities, _mask


def says_take_only(text: str) -> bool:
    return "take only the requested concepts from this picture" in text


# Item 6: a user mask leaves one of the two edits.


def two_region_support() -> tuple[Any, Any]:
    """``two_item_support`` with each edit on its own region, so a mask can drop one of them."""

    capabilities = _capabilities().model_copy(
        update={"reference_support": ReferenceSupport.MULTIPLE, "max_reference_images": 4}
    )
    base, sam = masked_request(None, capabilities=capabilities)
    payload = base.reviewed_plan.plan.model_dump(mode="json")
    for requirement, edit, name in zip(
        payload["requirements"], payload["edits"], (ROBE_NAME, HAT_NAME), strict=True
    ):
        requirement.update({"kind": "entity", "text": name})
        edit["preserve_content"] = ["all image content that the change instruction does not name"]
        edit["operation"] = "replace"
        edit["change_instruction"] = edit_instruction(EditOperationKind.REPLACE, (name,))
    policy = base.policy.model_copy(update={"max_reference_images": 4})
    plan = AuditPlan.validate_payload(
        payload, context=execution.review_context().model_copy(update={"policy": policy})
    )
    digest = canonical_plan_sha256(plan)
    config = execution._support(EditOperationKind.REPLACE).reviewed_plan.provenance.config_sha256
    provenance = base.reviewed_plan.provenance.model_copy(
        update={"plan_sha256": digest, "config_sha256": config}
    )
    assert base.evidence is not None
    base = replace(
        base,
        reviewed_plan=ReviewedPlanReplay(plan=plan, provenance=provenance),
        policy=policy,
        evidence=replace(
            base.evidence,
            plan_sha256=digest,
            config_sha256=config,
            policy_sha256=policy_sha256(policy),
        ),
    )
    source = assembly_module._source_payload(base)
    regions = tuple(item for item in plan.regions if item.kind.value == "existing")
    response = sam.response_for(assembly_module._sam_work_item(base, source, regions))
    reply = assembly_module._sam_response_sha256(response)
    approvals = {
        region.id: CandidateApproval(
            candidate_id=f"candidate-{region.id}", sam_response_sha256=reply
        )
        for region in regions
    }
    assert base.evidence is not None
    return replace(base, evidence=replace(base.evidence, accepted_candidates=approvals)), sam


def masked_attempt(
    root: Path, monkeypatch: pytest.MonkeyPatch, mask: bytes, **store: Any
) -> tuple[Any, Any, Any]:
    support, sam = two_region_support()
    stored = two_item_store(root, support, monkeypatch, **store)
    return stored, replace(support, user_mask=mask), sam


@pytest.mark.parametrize(
    ("box", "kept", "dropped"),
    [((0, 0, 4, 4), ROBE, HAT), ((4, 4, 8, 8), HAT, ROBE)],
)
def test_a_mask_that_drops_one_edit_leaves_only_the_other_item_in_the_prompt(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, box: Any, kept: str, dropped: str
) -> None:
    stored, support, sam = masked_attempt(tmp_path, monkeypatch, _mask(box))
    request, _ = sent_request(stored, support, sam)
    (reference,) = request.references
    assert reference.subject == NAMES[kept]
    assert reference.requirement_ids == (kept,) and reference.edit_ids == (EDITS[kept],)
    # The picture still shows the other item, so the prompt says which part to take.
    (part,) = request.item_parts
    assert (part.reference_id, part.subject, part.description) == (
        BOTH_ASSET,
        NAMES[kept],
        f"description of {kept}",
    )
    text = compile_flux_reference_text(request)
    assert says_take_only(text)
    assert NAMES[kept] in text and f"description of {kept}" in text
    assert NAMES[dropped] not in text and f"description of {dropped}" not in text


def test_a_mask_over_both_edits_keeps_both_names(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    stored, support, sam = masked_attempt(tmp_path, monkeypatch, _mask((0, 0, 8, 8)))
    request, _ = sent_request(stored, support, sam)
    assert request.references[0].subject == f"{ROBE_NAME}, {HAT_NAME}"
    # Nothing un-asked is shown: names only, as the generation prompt does.
    assert request.item_parts is None
    assert "item_parts" not in request.model_dump()


def test_a_picture_of_the_dropped_edit_alone_refuses_the_drop_by_name(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    stored, support, sam = masked_attempt(
        tmp_path,
        monkeypatch,
        _mask((0, 0, 4, 4)),
        pictures={ROBE: ("robe",), HAT: ("hat",)},
    )
    routed, prepared = execution._prepare(stored, support, execution._resolved())
    assert len(prepared.images) == 2
    work = assemble_correction_pipeline_input(
        routed,
        sam_executor=sam,
        preservation_strategy=NATIVE_ONLY_PRESERVATION,
        host_contact_base_fraction=1.0,
    )
    assert work.support_status.value == "needs_review" and work.edit_request is None
    assert work.support_reason_code == OUT_OF_REGION_UNSUPPORTED


# Item 3: every prompt form states the items, and a request without them keeps its bytes.


def _forms(request: Any) -> dict[str, Any]:
    unmasked = request.model_copy(
        update={"selected_mask_transport": MaskTransport.NONE, "native_mask": None}
    )
    return {
        "qwen": compile_qwen_indexed_instruction(request, reference_tag_style="picture_n"),
        "flux": compile_flux_reference_edit_instruction(request),
        "gemini": compile_gemini_instruction(unmasked),
        "openai": compile_openai_image_instruction(unmasked),
        "v06": compile_edit_instruction(request),
    }


def test_every_reference_prompt_form_states_the_item_and_hashes_its_template(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    stored, support, sam = masked_attempt(tmp_path, monkeypatch, _mask((0, 0, 4, 4)))
    request, _ = sent_request(stored, support, sam)
    stated, plain = _forms(request), _forms(request.model_copy(update={"item_parts": None}))
    for name, compiled in stated.items():
        assert says_take_only(compiled.text), name
        assert f"description of {ROBE}" in compiled.text, name
        assert not says_take_only(plain[name].text), name
        assert compiled.template_sha256 != plain[name].template_sha256, name


def test_items_delivered_as_text_reach_the_prompt_and_forms_without_them_refuse(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    executor = SamExecutor((_mask((1, 1, 5, 6)),))
    support = two_item_support(executor, route_max=4)
    stored = two_item_store(tmp_path, support, monkeypatch, delivery="description_only")
    request, prepared = sent_request(stored, support, executor)
    assert request.references == () and not prepared.images
    assert set(outcomes(prepared).values()) == {"description_only"}
    assert [(item.reference_id, item.subject) for item in request.item_parts] == [
        (None, ROBE_NAME),
        (None, HAT_NAME),
    ]
    text = compile_edit_instruction(request).text
    assert "Use these descriptions for the requested concepts." in text
    assert all(f"description of {key}" in text for key in NAMES)
    for compact in (compile_flux_correction_instruction, compile_sdxl_clip_instruction):
        with pytest.raises(ReferencePromptError) as refused:
            compact(request)
        assert refused.value.code == "prompt_item_parts_unsupported"


@pytest.mark.parametrize(
    "compiler", [compile_flux_correction_edit_instruction, compile_sdxl_clip_instruction]
)
def test_a_job_whose_prompt_form_has_no_item_text_names_that_reason(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, compiler: Any
) -> None:
    executor = SamExecutor((_mask((1, 1, 5, 6)),))
    support = two_item_support(executor, route_max=4)
    stored = two_item_store(tmp_path, support, monkeypatch, delivery="description_only")
    routed, _ = execution._prepare(stored, support, execution._resolved())
    work = assemble_correction_pipeline_input(
        routed,
        sam_executor=executor,
        preservation_strategy=NATIVE_ONLY_PRESERVATION,
        host_contact_base_fraction=1.0,
    )

    def never(*_args: object, **_kwargs: object) -> Any:
        pytest.fail("the refusal comes before the editor and the verifiers")

    result = CorrectionPipeline(
        editor=never,
        technical_verifier=never,
        visual_verifier=never,
        compiler=compiler,
        preservation=NATIVE_ONLY_PRESERVATION,
        auto_reference_store=stored.store,
    ).run(work)
    assert result.reason_codes == ("instruction_compile_failed", "prompt_item_parts_unsupported")


# Item 5: the attempt's editor takes fewer pictures than the freeze assumed.


# Equal scores rank by record name, so each item's first choice is the shared picture or its own.
@pytest.mark.parametrize("shared", [BOTH, "shared"], ids=["ranked_first", "ranked_last"])
def test_an_editor_with_one_slot_gets_the_picture_that_covers_both_items(shared: str) -> None:
    built = representative({ROBE: ("robe", shared), HAT: ("hat", shared)})
    full = allocate(built, capabilities=capabilities_double(4))
    assert "asset-robe" in full.images and len(full.images) >= 2
    one = allocate(built, capabilities=capabilities_double(1))
    assert set(one.images) == {f"asset-{shared}"}
    found = outcomes(one)
    assert found[(ROBE, shared)] == found[(HAT, shared)] == "sent"
    # What was withheld is recorded, one row per item and picture.
    assert found.keys() == outcomes(full).keys()
    assert all(value != "sent" for key, value in found.items() if key[1] != shared)


@pytest.mark.parametrize("slots", [1, 2, 3])
def test_never_more_pictures_than_the_editor_reports(slots: int) -> None:
    built = representative({ROBE: ("robe", BOTH), HAT: ("hat", BOTH)})
    for reserved in range(slots + 1):
        prepared = allocate(built, capabilities=capabilities_double(slots), reserved_slots=reserved)
        assert len(prepared.images) <= slots - reserved


# Item 4: the child job of an attested parent.


def test_the_correction_of_a_generation_is_no_child_of_another_job(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """One slot and two separate pictures: the item left out is recorded, the edit goes on."""

    generation = "gen-0123456789abcdef01234567"
    executor = SamExecutor((_mask((1, 1, 5, 6)),))
    support = replace(two_item_support(executor, route_max=1), job_id=f"{generation}-correction")
    stored = two_item_store(
        tmp_path,
        support,
        monkeypatch,
        pictures={ROBE: ("robe",), HAT: ("hat",)},
        correction_of=generation,
    )
    _, prepared = execution._prepare(stored, support, execution._resolved())
    assert len(prepared.images) == 1
    assert sorted(value == "sent" for value in outcomes(prepared).values()) == [False, True]


@pytest.mark.parametrize(
    ("descriptions", "continues"),
    [(None, True), ({ROBE: "a long robe", HAT: None}, False)],
)
def test_a_child_continues_only_when_every_text_item_reached_the_editor(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, descriptions: Any, continues: bool
) -> None:
    executor = SamExecutor((_mask((1, 1, 5, 6)),))
    support = two_item_support(executor, route_max=4)
    stored = two_item_store(
        tmp_path, support, monkeypatch, delivery="description_only", descriptions=descriptions
    )
    # Labelled double: the same verified material, owned by a parent job. The authority mint is
    # out of scope here; the parent tests of the placement child cover it.
    material = replace(
        stored.registry.auto_reference_material(stored.authorization), owner_job_id="parent-job"
    )
    monkeypatch.setattr(stored.registry, "auto_reference_material", lambda _claim: material)
    monkeypatch.setattr(stored.registry, "auto_reference_use", lambda *_args: None)
    if continues:
        _, prepared = execution._prepare(stored, support, execution._resolved())
        assert len(prepared.overlay.item_parts) == 2
    else:
        with pytest.raises(AutoReferenceRevokedError, match="allocation refused"):
            execution._prepare(stored, support, execution._resolved())
