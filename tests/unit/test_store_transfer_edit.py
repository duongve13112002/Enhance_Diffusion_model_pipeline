"""Edit admission and zero-runtime-call sweep with labelled store-reader fixtures."""

import pytest

from image_correction.model_text_reader import ModelTextReader
from tests.unit.auto_reference_doubles import Ref, build_bundle, plan_double
from tests.unit.test_auto_references import (
    ATTRIBUTE,
    ENTITIES,
    _allocate,
    _covered,
    _evidence,
    _material,
    _outcomes,
)


@pytest.mark.parametrize("role", ["allowed", "prohibited"])
def test_edit_admission_drops_only_allowed_phrase_but_entire_uncertified_restriction(
    monkeypatch, role
):
    import image_correction.auto_references as edit

    built = build_bundle([("req-hat", "hat", [Ref("hat")])])
    edits = [("edit-hat", ATTRIBUTE, ["req-hat"])]
    evidence = _evidence(_covered(edits, ["req-hat"], built), built=built)
    material = _material(evidence, built)
    original = edit.editor_entries

    def changed(*args, **kwargs):
        field = "allowed_transfers" if role == "allowed" else "prohibited_transfers"
        return tuple(
            (
                entry.model_copy(
                    update={
                        "binding": entry.binding.model_copy(
                            update={field: getattr(entry.binding, field) | {"unstamped phrase"}}
                        )
                    }
                ),
                projection,
            )
            for entry, projection in original(*args, **kwargs)
        )

    monkeypatch.setattr(edit, "editor_entries", changed)
    result = _allocate(material, plan_double(ENTITIES, edits))
    if role == "allowed":
        assert _outcomes(result) == {"hat": "sent"}
        assert result.bindings[0].allowed_transfers == frozenset({"geometry"})
        assert (
            result.overlay.allocations[0].transfer_phrase_drops[0].outcome
            == "dropped_unsafe_transfer_text"
        )
    else:
        assert _outcomes(result) == {"hat": "dropped_unsafe_transfer_text"}
        assert result.bindings == ()


def test_edit_and_generation_admit_current_receipts_with_zero_runtime_reader_calls(monkeypatch):
    from tests.unit.generation_retrieval_doubles import (
        allocate,
        built_bundle,
        keywords_for,
        material_for,
    )

    built = build_bundle([("req-hat", "hat", [Ref("hat")])])
    edits = [("edit-hat", ATTRIBUTE, ["req-hat"])]
    evidence = _evidence(_covered(edits, ["req-hat"], built), built=built)
    specs = [("q1", "hat", [Ref("hat")])]
    generation = built_bundle(specs)

    def forbidden(*args, **kwargs):
        raise AssertionError("runtime attempted a per-job Reader 2 call")

    monkeypatch.setattr(ModelTextReader, "read", forbidden)
    monkeypatch.setattr(ModelTextReader, "stamp_store", forbidden)
    assert _allocate(_material(evidence, built), plan_double(ENTITIES, edits)).bindings
    assert allocate(material_for(generation, keywords_for(specs))).references


@pytest.mark.asyncio
async def test_generation_enhancer_and_roster_never_receive_transfer_metadata():
    from image_correction.prompt_enhancement import EnhancementResult
    from tests.unit.test_generation_pipeline_runtime import (
        FakeEnhancer,
        context,
        references_and_images,
        stages,
        tags_plan,
    )

    enhancer = FakeEnhancer(
        result=EnhancementResult("a better horse", {"composed_prompt_fits": True})
    )
    built, _, _ = stages(enhancer=enhancer)
    records, images = references_and_images()
    marker = "uncertified curator transfer marker"
    records = tuple(item.model_copy(update={"allowed_transfers": (marker,)}) for item in records)
    outcome = await built.prepare_prompt(context(), tags_plan(), records, images)
    call = enhancer.calls[0]
    assert marker not in call["original"]
    assert marker not in call["compose"]("a horse")
    assert all(marker not in item.label for item in call["references"])
    assert marker not in outcome.generator_prompt
