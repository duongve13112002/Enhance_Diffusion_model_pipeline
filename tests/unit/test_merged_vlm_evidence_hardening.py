"""Evidence hardening of the M2 findings F1, F2 and F4 (R3-MERGED-VLM M3a, attack class 5).

F1: a reference governed by several records survives only if all are kept (worst outcome).
F2: the accepted reply is the parse of its stored text, never a caller's claim.
F4: the row bound of a stored record is the profile value of the call, not a source ceiling.
Property 5: any change to a stored row or a top-level field of a sealed bundle is refused.
Labelled doubles only; nothing here is live evidence of any model.
"""

from __future__ import annotations

import dataclasses
import itertools
import json
from typing import Any, get_args

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st
from pydantic import ValidationError

from image_correction.generation_references import (
    GenerationReferenceBundle,
    build_generation_bundle,
)
from image_correction.generation_retrieval import original_prompt_envelope
from image_correction.image_references import EnhancerImageReference
from image_correction.merged_concept_evidence import (
    MergedConceptEvidence,
    TargetOutcome,
    reference_outcome,
    target_outcome,
)
from image_correction.merged_vlm_contract import (
    MergedVlmLimits,
    RetrievedConcept,
    build_merged_request,
    parse_merged_reply,
    render_merged_request,
)
from image_correction.merged_vlm_references import (
    ConceptBinding,
    MergedCallResult,
    apply_concepts_to_bundle,
    build_merged_evidence,
)
from tests.support.merged_vlm_double import MergedVlmDouble
from tests.unit.auto_reference_doubles import Ref
from tests.unit.test_generation_reference_verification import PAIR, retrieved
from tests.unit.test_generation_retrieval import _keyword_set
from tests.unit.test_merged_vlm_references import (
    GEN_BINDING,
    MAX_BYTES,
    SHA_A,
    _apply,
    _gen_result,
    evidence_for,
    make_request,
    result_for,
)
from tests.unit.test_merged_vlm_references_premortem import _stored

# ----------------------------------------------------------------------------- F2


def _gold() -> dict[str, str]:
    return {"c1": "wanted", "c2": "excluded"}


def test_merged_call_result_reparses_stored_reply_and_refuses_mismatched_judgements() -> None:
    result = result_for(make_request(("c1", "c2")), _gold())
    assert result.reply is not None
    flipped = tuple(dataclasses.replace(item, verdict="wanted") for item in result.reply.judgements)
    forged = dataclasses.replace(result.reply, judgements=flipped)

    with pytest.raises(ValueError, match="differs from its stored text"):
        dataclasses.replace(result, reply=forged)


@pytest.mark.parametrize("field", ["prompt", "sha256", "image_references"])
def test_a_forged_prompt_or_digest_claim_is_refused_against_the_stored_text(field: str) -> None:
    result = result_for(make_request(("c1", "c2")), _gold())
    assert result.reply is not None
    # The stored reply states no image number: a claim that it did (or a changed prompt or
    # digest) is not the parse of the stored text.
    values: dict[str, Any] = {
        "prompt": "another prompt",
        "sha256": "f" * 64,
        "image_references": (EnhancerImageReference(index=1, quote="the first one"),),
    }
    forged = dataclasses.replace(result.reply, **{field: values[field]})

    with pytest.raises(ValueError):
        dataclasses.replace(result, reply=forged)


def test_a_reply_whose_stored_text_no_longer_parses_is_refused() -> None:
    request = make_request(("c1", "c2"))
    result = result_for(request, _gold())
    assert result.reply is not None
    broken = _stored("not json at all")
    # The digest of the claim and the stored artifact agree, but the text is not a valid reply.
    claim = dataclasses.replace(result.reply, sha256=broken.sha256)

    with pytest.raises(ValueError, match="does not parse from its stored text"):
        MergedCallResult(result.rendered, claim, None, "m", "local", 1, (broken,))


def test_the_last_stored_reply_is_the_one_the_judgements_come_from() -> None:
    request = make_request(("c1", "c2"))
    first = MergedVlmDouble(gold={"c1": "excluded", "c2": "excluded"})(
        render_merged_request(request)
    )
    final = MergedVlmDouble(gold=_gold())(render_merged_request(request))
    reply = parse_merged_reply(final, request, max_response_bytes=MAX_BYTES)

    ok = MergedCallResult(
        render_merged_request(request),
        reply,
        None,
        "m",
        "local",
        2,
        (_stored(first), _stored(final)),
    )

    assert ok.reply == reply
    with pytest.raises(ValueError, match="last received reply"):
        MergedCallResult(
            render_merged_request(request),
            reply,
            None,
            "m",
            "local",
            2,
            (_stored(final), _stored(first)),
        )


# ----------------------------------------------------------------------------- F1

OUTCOMES: tuple[str, ...] = get_args(TargetOutcome)


def _single_row_outcome(verdict: str) -> str:
    return target_outcome("t", evidence_for({"c1": verdict}, binding={"c1": ("t",)}))


def test_a_shared_reference_takes_the_worst_outcome_of_the_records_that_govern_it() -> None:
    evidence = evidence_for(
        {"c1": "wanted", "c2": "excluded", "c3": "unclear"},
        binding={"c1": ("a",), "c2": ("b",), "c3": ("c",)},
    )

    assert reference_outcome(("a",), evidence) == "keep"
    assert reference_outcome(("a", "b"), evidence) == "excluded"
    assert reference_outcome(("a", "c"), evidence) == "unclear"
    # A plain exclusion is the more severe of the two drops, in either order.
    assert reference_outcome(("c", "b"), evidence) == reference_outcome(("b", "c"), evidence)
    assert reference_outcome(("c", "b"), evidence) == "excluded"
    assert reference_outcome((), evidence) == "unbound"


def test_the_worst_outcome_does_not_depend_on_the_order_of_the_targets() -> None:
    rows = {"c1": "wanted", "c2": "excluded", "c3": "unclear"}
    evidence = evidence_for(rows, binding={"c1": ("a",), "c2": ("b",), "c3": ("c",)})

    for order in itertools.permutations(("a", "b", "c")):
        assert reference_outcome(order, evidence) == "excluded"


def test_an_unavailable_record_beats_every_other_outcome_of_a_shared_reference() -> None:
    evidence = evidence_for({"c1": "wanted", "c2": "wanted"}, unavailable=True)

    assert reference_outcome(("t-c1", "t-c2"), evidence) == "unavailable"


def test_shared_reference_with_conflicting_allocations_records_drop_cleanly() -> None:
    # One reference selected by two keywords (cat and hat) is one record id with two allocations:
    # the two concepts both claim it, so it is dropped as ambiguous and the bundle still validates.
    keyword_set = _keyword_set(PAIR)
    cat, hat = (item.requirement_id for item in keyword_set.keywords)
    bundle, _images, _ledger = retrieved(
        PAIR, refs={cat: [Ref("shared", raw=0.9)], hat: [Ref("shared", raw=0.85)]}
    )
    assert [item.record_id for item in bundle.references] == ["shared"]

    request = make_request(
        ("cat_c", "hat_c"), original=original_prompt_envelope("job-1", PAIR), mode="generate"
    )
    applied = apply_concepts_to_bundle(
        bundle,
        result_for(request, {"cat_c": "wanted", "hat_c": "excluded"}),
        rule_net={},
        binding=ConceptBinding({"cat_c": ("shared",), "hat_c": ("shared",)}),
    )

    assert applied.references == () and applied.status == "text_only"
    GenerationReferenceBundle.model_validate_json(applied.model_dump_json())
    assert applied.cap_reasons != ()


def _shared_image_bundle() -> GenerationReferenceBundle:
    """One image chosen for two keywords through two records (the allocator merges them)."""

    keyword_set = _keyword_set(PAIR)
    cat, hat = (item.requirement_id for item in keyword_set.keywords)
    bundle, _images, _ledger = retrieved(PAIR, refs={cat: [Ref("cat-1")], hat: [Ref("hat-1")]})
    body = bundle.model_dump(mode="python", exclude={"sha256"})
    first, second = body["references"]
    first["keyword_ids"] = (*first["keyword_ids"], *second["keyword_ids"])
    first["requirement_ids"] = (*first["requirement_ids"], *second["requirement_ids"])
    body["references"] = (first,)
    for allocation in body["allocations"]:
        if allocation["record_id"] == "hat-1":
            allocation["reference_asset_id"] = first["reference_asset_id"]
            allocation["blob_id"] = first["blob_id"]
    return build_generation_bundle(body)


def _apply_shared(gold: dict[str, str]) -> GenerationReferenceBundle:
    bundle = _shared_image_bundle()
    request = make_request(
        tuple(gold), original=original_prompt_envelope("job-1", PAIR), mode="generate"
    )
    return apply_concepts_to_bundle(
        bundle,
        result_for(request, gold),
        rule_net={},
        binding=ConceptBinding({"cat_c": ("cat-1",), "hat_c": ("hat-1",)}),
    )


@pytest.mark.parametrize("hat_verdict", ["excluded", "unclear"])
def test_a_shared_image_is_dropped_for_every_keyword_when_either_record_is_dropped(
    hat_verdict: str,
) -> None:
    applied = _apply_shared({"cat_c": "wanted", "hat_c": hat_verdict})

    assert applied.references == () and applied.status == "text_only"
    outcomes = {item.record_id: item.outcome for item in applied.allocations}
    # Both allocations of the one image record the same drop; the bundle validates again.
    assert outcomes["cat-1"] == outcomes["hat-1"] != "sent"
    GenerationReferenceBundle.model_validate_json(applied.model_dump_json())


def test_a_shared_image_is_kept_only_when_every_record_is_kept() -> None:
    applied = _apply_shared({"cat_c": "wanted", "hat_c": "wanted"})

    assert [item.record_id for item in applied.references] == ["cat-1"]
    assert {item.outcome for item in applied.allocations} == {"sent"}


def test_a_reference_kept_by_every_record_is_kept() -> None:
    before, after = _apply({"cat_c": "wanted", "hat_c": "wanted"})

    assert [item.record_id for item in after.references] == [
        item.record_id for item in before.references
    ]


# ----------------------------------------------------------------------------- F4


def _big_evidence(limit: int, count: int) -> MergedConceptEvidence:
    limits = MergedVlmLimits(
        max_concepts_per_call=limit, description_max_characters=40, max_reason_characters=20
    )
    request = build_merged_request(
        original_prompt_envelope("job-1", "x"),
        tuple(RetrievedConcept(f"c{k}", f"Concept {k}") for k in range(count)),
        mode="generate",
        target_family="flux2",
        max_prompt_tokens=512,
        plan_required=False,
        limits=limits,
        max_atomic_excerpt_units=4,
    )
    rendered = render_merged_request(request)
    text = MergedVlmDouble(gold=dict.fromkeys(request.concept_ids, "wanted"))(rendered)
    reply = parse_merged_reply(text, request, max_response_bytes=10_000_000)
    result = MergedCallResult(rendered, reply, None, "m", "local", 1, (_stored(text),))
    return build_merged_evidence(
        result,
        rule_net={},
        binding=ConceptBinding({item: (f"t-{item}",) for item in request.concept_ids}),
        ledger_sha256=SHA_A,
    )


def test_evidence_record_respects_profile_max_concepts_without_source_ceiling() -> None:
    evidence = _big_evidence(limit=1_500, count=1_200)

    assert len(evidence.rows) == 1_200 and evidence.max_concepts_per_call == 1_500
    assert MergedConceptEvidence.model_validate_json(evidence.model_dump_json()) == evidence


def test_a_record_with_more_rows_than_its_stored_cap_is_refused() -> None:
    payload = json.loads(_big_evidence(limit=5, count=5).model_dump_json())
    payload["max_concepts_per_call"] = 4

    with pytest.raises(ValidationError, match="stored concept cap"):
        MergedConceptEvidence.model_validate(payload)


# ----------------------------------------------------------------------------- property 5


def _sealed() -> dict[str, Any]:
    _, applied = _apply({"cat_c": "excluded", "hat_c": "wanted"})
    return json.loads(applied.model_dump_json())


def _flip(value: Any) -> Any:
    if isinstance(value, bool):
        return not value
    if isinstance(value, int):
        return value + 1
    if isinstance(value, str):
        return value[:-1] + ("0" if value[-1:] != "0" else "1") if value else "x"
    if isinstance(value, list):
        return (
            [*value, "extra-target"] if all(isinstance(item, str) for item in value) else value[:-1]
        )
    return value


def _paths(payload: dict[str, Any]) -> list[tuple[str, str | None, str]]:
    """Every non-null field of the merged record: (block field, row index, row field)."""

    found: list[tuple[str, str | None, str]] = [("", None, "sha256")]
    for key, value in payload["merged_concepts"].items():
        if key == "rows":
            found.extend(
                ("rows", str(index), name) for index, row in enumerate(value) for name in row
            )
        elif value is not None:
            found.append((key, None, key))
    return found


PATHS = _paths(_sealed())


@settings(max_examples=60, deadline=None)
@given(path=st.sampled_from(PATHS))
def test_property_tampered_evidence_row_always_fails_digest_validation(
    path: tuple[str, str | None, str],
) -> None:
    # Property 5: a sealed bundle changed in any stored merged field, row field or its digest is
    # refused on load, whether by the row invariants or by the recomputed digest.
    payload = _sealed()
    block, index, name = path
    if block == "":
        parent = payload
    elif index is None:
        parent = payload["merged_concepts"]
    else:
        parent = payload["merged_concepts"]["rows"][int(index)]
    before = parent[name]
    parent[name] = _flip(before)
    if parent[name] == before:
        parent[name] = None if before is not None else "x"

    with pytest.raises((ValidationError, ValueError)):
        GenerationReferenceBundle.model_validate_json(json.dumps(payload))


def test_the_untouched_sealed_bundle_loads_again() -> None:
    GenerationReferenceBundle.model_validate_json(json.dumps(_sealed()))


def test_the_gen_binding_fixture_matches_the_sealed_bundle_references() -> None:
    bundle, _images, _ledger = retrieved()
    assert {item.record_id for item in bundle.references} == {
        record for records in GEN_BINDING.values() for record in records
    }
    assert _gen_result(bundle, {"cat_c": "wanted", "hat_c": "wanted"}).reply is not None
