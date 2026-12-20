"""Prompt-path sweep and admission precedence using explicitly labelled Reader 2 fixtures."""

from dataclasses import replace
from types import SimpleNamespace

import pytest

from image_correction.edit_compiler import _render_references
from image_correction.knowledge_auto_bundles import certified_transfer_entry
from image_correction.model_text_contract import certified_store_binding
from image_correction.reference_prompt_compiler import _named_references
from image_correction.references import BindingDecision
from image_correction.visual_composition import _reference_role
from tests.support.store_transfer import fixture_store_policy
from tests.unit.auto_reference_doubles import Ref
from tests.unit.generation_retrieval_doubles import (
    allocate,
    built_bundle,
    by_record,
    keywords_for,
    material_for,
)
from tests.unit.test_r3_e2e_preflight import (
    ASSET_B,
    AUTO_PROFILE,
    codes,
    config,
    make_tree,
    run,
    trimmed,
)
from tests.unit.test_support_assembly import _reference_binding


@pytest.mark.parametrize("role", ["allowed", "prohibited"])
@pytest.mark.parametrize("sink", [_render_references, _named_references, _reference_role])
def test_each_editor_and_verifier_sink_rejects_replayed_transfer_bytes(role, sink):
    binding = _reference_binding(BindingDecision.ACCEPTED)
    ref = SimpleNamespace(
        reference_id="ref1",
        image=SimpleNamespace(descriptor=SimpleNamespace(sha256="a" * 64)),
        subject="hat",
        role=binding.reference_role,
        role_description="synthetic role",
        edit_ids=("e1",),
        requirement_ids=("q1",),
        region_ids=(),
        allowed_transfers=tuple(binding.allowed_transfers),
        do_not_transfer=tuple(binding.prohibited_transfers),
        store_transfer_proof=binding.store_transfer_proof,
    )
    argument = ref if sink is _reference_role else SimpleNamespace(references=(ref,))
    assert sink(argument)
    if role == "allowed":
        ref.allowed_transfers += ("unstamped phrase",)
    else:
        ref.do_not_transfer += ("unstamped restriction",)
    with pytest.raises(ValueError, match="reference_transfer_unsafe"):
        sink(argument)


def test_allowed_missing_receipt_keeps_safe_sibling_but_prohibition_drops_entry():
    binding = _reference_binding(BindingDecision.ACCEPTED)
    original = binding.model_dump_json()
    changed = binding.model_copy(
        update={"allowed_transfers": binding.allowed_transfers | {"unstamped"}}
    )
    result = certified_store_binding(changed, fixture_store_policy())
    assert result is not None and result.allowed_transfers == binding.allowed_transfers
    assert binding.model_dump_json() == original
    changed = binding.model_copy(
        update={"prohibited_transfers": binding.prohibited_transfers | {"unstamped"}}
    )
    assert certified_store_binding(changed, fixture_store_policy()) is None


def test_receipt_replayed_from_another_store_record_is_not_admitted():
    built = built_bundle([("q1", "hat", [Ref("a"), Ref("b")])])
    first, second = built.bundle.keywords[0].entries
    forged = first.model_copy(
        update={
            "binding": first.binding.model_copy(
                update={"store_transfer_proof": second.transfer.proof}
            ),
            "transfer": first.transfer.model_copy(update={"proof": second.transfer.proof}),
        }
    )
    assert certified_transfer_entry(forged, fixture_store_policy(), fixture_store_policy()) is None


@pytest.mark.parametrize("expired", [False, True])
def test_generation_rights_and_ttl_precede_missing_receipts(expired, monkeypatch):
    from datetime import timedelta

    import image_correction.generation_references as generation
    from tests.unit.auto_reference_doubles import NOW

    ref = Ref("a", expires_at=NOW + timedelta(seconds=500)) if expired else Ref("a")
    specs = [("q1", "hat", [ref])]
    built = built_bundle(specs, max_age_seconds=10_000 if expired else 100)

    def must_not_reach_receipt(*args, **kwargs):
        raise AssertionError("receipt check preceded rights/TTL")

    monkeypatch.setattr(generation, "certified_transfer_entry", must_not_reach_receipt)
    material = material_for(built, keywords_for(specs))
    horizon = NOW + timedelta(seconds=500 if expired else 100)
    result = allocate(material, horizon=horizon)
    assert set(by_record(result).values()) == (
        {"dropped_rights_expiring"} if expired else {"dropped_bundle_ttl_insufficient"}
    )


def test_missing_prohibited_receipt_is_reported_as_zero_reference_failure(monkeypatch):
    import image_correction.generation_references as generation

    specs = [("q1", "hat", [Ref("a")])]
    built = built_bundle(specs)
    original = generation.editor_entries

    def changed(*args, **kwargs):
        return tuple(
            (
                entry.model_copy(
                    update={
                        "binding": entry.binding.model_copy(
                            update={"prohibited_transfers": frozenset({"unstamped restriction"})}
                        )
                    }
                ),
                projection,
            )
            for entry, projection in original(*args, **kwargs)
        )

    monkeypatch.setattr(generation, "editor_entries", changed)
    result = allocate(material_for(built, keywords_for(specs)))
    assert result.references == ()
    assert set(by_record(result).values()) == {"dropped_unsafe_transfer_text"}
    assert "reference_transfer_unsafe" in result.cap_reasons


def test_generation_structural_subject_refusal_precedes_receipt_check(monkeypatch):
    import image_correction.generation_references as generation

    specs = [("q1", "hat", [Ref("a")])]
    built = built_bundle(specs)
    keywords = tuple(replace(item, subject="bad\x00shape") for item in keywords_for(specs))

    def must_not_reach_receipt(*args, **kwargs):
        raise AssertionError("receipt check preceded structural subject validation")

    monkeypatch.setattr(generation, "certified_transfer_entry", must_not_reach_receipt)
    result = allocate(material_for(built, keywords))
    assert set(by_record(result).values()) == {"dropped_subject_unresolved"}


@pytest.mark.parametrize("allowed", [[], ["all_references_dropped"]])
def test_unsafe_transfer_drop_reaches_the_s25_preflight_gate(project_tmp, allowed):
    job, terminal = trimmed([], [(ASSET_B, "dropped_unsafe_transfer_text")])
    job_dir = make_tree(project_tmp, job, terminal)
    judge = replace(AUTO_PROFILE, transfer_reader_mode="judge")
    verdict = run(job_dir, profile=judge, cfg=config(zero_reference_allowed_reasons=allowed))
    assert ("references", "references_zero") in codes(verdict)
    assert verdict["checks"]["references"]["detail"]["zero_reason"] == "all_references_dropped"


@pytest.mark.parametrize("role", ["allowed", "prohibited"])
def test_flux_preflight_projects_allowed_phrases_and_refuses_missing_restrictions(role):
    from image_correction.editor_contracts import MaskTransport
    from image_correction.flux_prompt_preflight import compile_flux_plan_prompt
    from tests.unit.test_flux_correction_prompt_budget import _two_edit_reference_plan

    plan, context = _two_edit_reference_plan()
    binding = context.destination_bindings[0]
    field = "allowed_transfers" if role == "allowed" else "prohibited_transfers"
    changed = binding.model_copy(update={field: getattr(binding, field) | {"unstamped phrase"}})
    context.destination_bindings = (changed, context.destination_bindings[1])
    if role == "prohibited":
        with pytest.raises(ValueError, match="reference_transfer_unsafe"):
            compile_flux_plan_prompt(
                plan,
                projection="flux_reference_compact_v2",
                mask_transport=MaskTransport.NATIVE_MASK,
                references=context,
            )
    else:
        text = compile_flux_plan_prompt(
            plan,
            projection="flux_reference_compact_v2",
            mask_transport=MaskTransport.NATIVE_MASK,
            references=context,
        )
        assert "unstamped phrase" not in text and "shirt and sleeve colors" in text


def test_support_assembly_never_conveys_an_uncertified_prohibition():
    from image_correction.correction_pipeline import SupportStatus
    from image_correction.deterministic_composite import NATIVE_ONLY_PRESERVATION
    from image_correction.editor_contracts import MaskTransport, ReferenceSupport
    from image_correction.support_assembly import (
        ReferenceImageEvidence,
        assemble_correction_pipeline_input,
    )
    from tests.unit.test_support_assembly import (
        SamExecutor,
        _approved,
        _capabilities,
        _mask,
        _png,
        _request,
    )

    binding = _reference_binding(BindingDecision.ACCEPTED).model_copy(
        update={"prohibited_transfers": frozenset({"unstamped restriction"})}
    )
    sam = SamExecutor((_mask((1, 1, 7, 7)),))
    request = _request(
        reference=True,
        capabilities=_capabilities(MaskTransport.VISUAL_HINT, ReferenceSupport.MULTIPLE),
    )
    request = replace(
        request,
        evidence=replace(
            request.evidence,
            reference_bindings=(binding,),
            reference_images={
                "ref1": ReferenceImageEvidence("ref1", "reference-image-1", _png((80, 90, 100)))
            },
        ),
    )
    work = assemble_correction_pipeline_input(
        _approved(request, sam),
        sam_executor=sam,
        preservation_strategy=NATIVE_ONLY_PRESERVATION,
        host_contact_base_fraction=1.0,
    )
    assert work.support_status is SupportStatus.NEEDS_REVIEW
    assert work.support_reason_code == "reference_transfer_unsafe" and work.edit_request is None
