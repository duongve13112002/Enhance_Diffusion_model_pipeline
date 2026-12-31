"""GEN-RETRIEVAL allocation, roster and frozen bundle (R-219, R-225, R-227, R-229, R-232).

Fail-closed invariant under test (``generation_references``): a retrieved image reaches
the generator only when the bundle is owned by the generation principal, the image is a
rights-cleared editor input with an accepted, requirement- and blob-bound binding and
image-name-free transfer text, its keyword has a safe single subject (PM answer Q2), the
route is local and the bundle outlives the job horizon (PM answer Q3), and it fits the
cap of distinct assets with tops first. Every other image gets exactly one recorded
outcome. Pre-mortem map (``gen-w2-premortem-gemini-20261010.md``, section 1; the
dispositions are in ``tasks/archive/closed-20261231/R3_GEN_RETRIEVAL_TASK.md``):

- ATK-RET-NEG-03: test_over_the_cap_the_lowest_keywords_are_dropped_not_the_last_image
- ATK-RET-ID-01 (bundle level): test_a_bundle_of_another_principal_is_refused_both_ways
- ATK-RET-ID-02: test_roster_indexes_start_at_one_for_every_style and the roster properties
- ATK-RET-ID-03: test_a_divergent_identity_extra_is_dropped_as_a_binding_conflict
- ATK-RET-PROT-01: test_a_cloud_route_receives_no_reference_and_caps_with_a_reason
- ATK-RET-FAIL-02: test_an_expiring_bundle_drops_every_reference_and_caps
- Q2: test_an_unresolved_or_unsafe_subject_is_refused_never_guessed
- the allocation rules equal the correction allocator for original keywords:
  test_original_keyword_allocation_equals_the_correction_allocator_property

Every bundle is built by the real R3-A2 freezing code over labelled in-memory records.
"""

from __future__ import annotations

import hashlib
import json
from datetime import timedelta
from typing import Any

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st
from pydantic import ValidationError

import image_correction.generation_references as generation_references
from image_correction.audit_plan import EditOperationKind
from image_correction.contracts import CorrectionPolicy
from image_correction.generation_references import (
    CAP_REASONS,
    ROSTER_STYLES,
    GenerationBundleMaterial,
    GenerationKeywordRecord,
    GenerationReferenceBundle,
    GenerationReferenceBundleBody,
    GenerationReferenceError,
    allocate_generation_references,
    build_generation_bundle,
    compile_generation_roster,
    generation_bundle_sha256,
    prompt_conflicts_with_roster,
)
from image_correction.knowledge_contracts import canonical_json_bytes
from image_correction.references import BindingDecision
from tests.unit.auto_reference_doubles import NOW, Ref, capabilities_double, plan_double
from tests.unit.generation_retrieval_doubles import (
    allocate,
    built_bundle,
    by_record,
    keyword,
    keywords_for,
    material_for,
    outcomes,
    reference_record,
)
from tests.unit.test_auto_references import _allocate as correction_allocate
from tests.unit.test_auto_references import _covered, _evidence
from tests.unit.test_auto_references import _material as correction_material


def _four_keywords():
    specs = [
        ("req-1", "hat", [Ref("k1a", raw=0.95), Ref("k1b", raw=0.9)]),
        ("req-2", "cat", [Ref("k2a", raw=0.85), Ref("k2b", raw=0.8)]),
        ("req-3", "dog", [Ref("k3a", raw=0.78)]),
        ("req-4", "cup", [Ref("k4a", raw=0.76)]),
    ]
    return specs, built_bundle(specs)


def test_over_the_cap_the_lowest_keywords_are_dropped_not_the_last_image() -> None:
    specs, built = _four_keywords()
    result = allocate(material_for(built, keywords_for(specs)), total=3)
    assert outcomes(result) == {
        ("G1", "k1a"): "sent",
        ("G2", "k2a"): "sent",
        ("G3", "k3a"): "sent",
        ("G4", "k4a"): "dropped_by_cap",
        ("G1", "k1b"): "dropped_by_cap",
        ("G2", "k2b"): "dropped_by_cap",
    }
    assert [item.record_id for item in result.references] == ["k1a", "k2a", "k3a"]
    # The user's rule: over the cap keeps one image per keyword by score and the job still
    # runs and passes, so a configured-total drop is NOT a verification gap.
    assert result.cap == 3 and result.cap_reasons == ()


def test_extras_fill_only_the_slots_left_after_every_top() -> None:
    specs, built = _four_keywords()
    result = allocate(material_for(built, keywords_for(specs)), total=5)
    assert by_record(result) == {
        "k1a": "sent",
        "k2a": "sent",
        "k3a": "sent",
        "k4a": "sent",
        "k1b": "sent",
        "k2b": "dropped_by_cap",
    }
    assert [item.roster_index for item in result.references] == [1, 2, 3, 4, 5]
    assert result.references[-1].record_id == "k1b"


def test_the_per_keyword_limit_counts_the_top_and_is_not_a_cap_reason() -> None:
    specs, built = _four_keywords()
    result = allocate(material_for(built, keywords_for(specs)), per_keyword=1)
    assert by_record(result)["k1b"] == "dropped_by_keyword_limit"
    assert by_record(result)["k2b"] == "dropped_by_keyword_limit"
    assert result.cap_reasons == ()


def test_the_generator_limit_below_the_configured_total_is_a_capped_shortfall() -> None:
    specs, built = _four_keywords()
    material = material_for(built, keywords_for(specs))
    result = allocate(material, total=6, generator=2)
    assert result.cap == 2
    assert by_record(result)["k3a"] == "dropped_generator_reference_limit"
    assert result.cap_reasons == ("generator_reference_limit",)
    # A generator that takes no reference image at all drops every top the same way.
    none = allocate(material, total=6, generator=0)
    assert none.references == () and none.cap == 0
    assert set(by_record(none).values()) == {"dropped_generator_reference_limit"}
    assert none.cap_reasons == ("generator_reference_limit",)
    # Equal limits are the configured total, which never caps.
    equal = allocate(material, total=2, generator=2)
    assert by_record(equal)["k3a"] == "dropped_by_cap" and equal.cap_reasons == ()


@given(cap=st.integers(0, 8), total=st.integers(1, 8))
def test_editor_allocation_has_the_same_bound_and_names_the_actual_receiver(
    cap: int, total: int
) -> None:
    specs, built = _four_keywords()
    material = material_for(built, keywords_for(specs))
    generation = allocate(material, total=total, generator=cap)
    editing = allocate(material, total=total, generator=cap, receiver="editor")
    assert editing.cap == generation.cap == min(total, cap)
    assert editing.references == generation.references
    assert len(editing.references) <= editing.cap
    assert by_record(editing) == {
        key: "dropped_editor_reference_limit"
        if value == "dropped_generator_reference_limit"
        else value
        for key, value in by_record(generation).items()
    }
    assert set(editing.cap_reasons) == {
        "editor_reference_limit" if reason == "generator_reference_limit" else reason
        for reason in generation.cap_reasons
    }


def test_editor_allocation_cannot_claim_the_generator_cloud_destination() -> None:
    specs, built = _four_keywords()
    material = material_for(built, keywords_for(specs))
    with pytest.raises(ValueError, match="invalid reference receiver"):
        allocate(material, receiver="editor", cloud=True)


def test_caller_enhanced_keywords_rank_after_every_original_keyword() -> None:
    specs = [
        ("req-1", "hat", [Ref("orig", raw=0.6)]),
        ("enhanced:req-1", "cat", [Ref("enh", raw=0.99)]),
    ]
    built = built_bundle(specs)
    keywords = keywords_for(specs, sources={"enhanced:req-1": "caller_enhanced"})
    material = material_for(built, keywords)
    one = allocate(material, total=1)
    # The higher scoring enhanced image never displaces the lower scoring original one,
    # and the dropped optional keyword is not a cap reason.
    assert by_record(one) == {"orig": "sent", "enh": "dropped_by_cap"}
    assert one.cap_reasons == ()
    two = allocate(material, total=2)
    assert [item.record_id for item in two.references] == ["orig", "enh"]
    limited = allocate(material, total=4, generator=1)
    assert by_record(limited)["enh"] == "dropped_generator_reference_limit"
    assert limited.cap_reasons == ()


def test_a_cloud_route_receives_no_reference_and_caps_with_a_reason() -> None:
    specs, built = _four_keywords()
    material = material_for(built, keywords_for(specs))
    result = allocate(material, cloud=True)
    assert result.references == ()
    assert set(by_record(result).values()) == {"dropped_cloud_destination"}
    assert result.cap_reasons == ("cloud_references_forbidden",)
    optional = material_for(
        built_bundle(specs[:1]),
        keywords_for(specs[:1], sources={"req-1": "caller_enhanced"}),
    )
    assert allocate(optional, cloud=True).cap_reasons == ()


def test_a_bundle_whose_age_limit_ends_first_drops_every_reference_and_caps() -> None:
    """Runtime double: no entry's rights expire, so only the age limit can end the bundle."""

    specs, built = _four_keywords()
    material = material_for(built, keywords_for(specs))
    expires = built.bundle.expires_at
    for horizon in (expires, expires + timedelta(seconds=1)):
        result = allocate(material, horizon=horizon)
        assert result.references == ()
        assert set(by_record(result).values()) == {"dropped_bundle_ttl_insufficient"}
        assert result.cap_reasons == ("bundle_ttl_insufficient",)
    alive = allocate(material, horizon=expires - timedelta(seconds=1))
    assert len(alive.references) == 6 and alive.cap_reasons == ()


def test_a_bundle_whose_entry_rights_end_first_stays_a_rights_expiry() -> None:
    """Runtime double: true per-asset rights expiry keeps its own outcome and cap."""

    specs = [("req-1", "cat", [Ref("cat-1", raw=0.9, expires_at=NOW + timedelta(seconds=500))])]
    built = built_bundle(specs, max_age_seconds=10_000)
    assert built.bundle.expires_at == NOW + timedelta(seconds=500)
    result = allocate(
        material_for(built, keywords_for(specs)), horizon=NOW + timedelta(seconds=500)
    )
    assert result.references == ()
    assert set(by_record(result).values()) == {"dropped_rights_expiring"}
    assert result.cap_reasons == ("reference_rights_expiring",)


@pytest.mark.parametrize("subject", [None, "", "   ", "image 2", "the <image1>", "a" * 400])
def test_an_unresolved_or_unsafe_subject_is_refused_never_guessed(subject: str | None) -> None:
    specs = [("req-1", "hat", [Ref("a", raw=0.9), Ref("b", raw=0.8)])]
    built = built_bundle(specs)
    material = material_for(built, [keyword(1, "req-1", "hat", subject=subject)])
    result = allocate(material)
    assert result.references == ()
    assert by_record(result) == {
        "a": "dropped_subject_unresolved",
        "b": "dropped_subject_unresolved",
    }
    assert result.cap_reasons == ("reference_subject_unresolved",)


@pytest.mark.parametrize("subject", ["hat 2", "B52", "Tokyo 101", "\u6771\u4eac B52"])
def test_numeric_and_mixed_script_model_subjects_reach_allocation(subject: str) -> None:
    built = built_bundle([("req-1", "query", [Ref("a")])])
    result = allocate(material_for(built, [keyword(1, "req-1", "query", subject=subject)]))
    assert result.references[0].subject == subject
    assert by_record(result) == {"a": "sent"}


def test_a_refused_subject_does_not_stop_the_other_keywords() -> None:
    specs = [
        ("req-1", "hat", [Ref("a", raw=0.9)]),
        ("req-2", "cat", [Ref("b", raw=0.8)]),
    ]
    built = built_bundle(specs)
    keywords = (keyword(1, "req-1", "hat", subject=None), keyword(2, "req-2", "cat"))
    result = allocate(material_for(built, keywords))
    assert by_record(result) == {"a": "dropped_subject_unresolved", "b": "sent"}
    assert [item.record_id for item in result.references] == ["b"]


def test_a_keyword_without_an_editor_input_is_recorded_and_caps() -> None:
    from image_correction.references import RightsDecision

    specs = [
        ("req-1", "hat", [Ref("v", raw=0.9, editor=RightsDecision.DENIED)]),
        ("req-2", "cat", [Ref("e", raw=0.8)]),
    ]
    result = allocate(material_for(built_bundle(specs), keywords_for(specs)))
    assert by_record(result) == {"v": "dropped_not_editor_input", "e": "sent"}
    assert result.cap_reasons == ("reference_not_usable",)


def test_no_match_above_the_threshold_is_not_a_cap_reason() -> None:
    specs = [("req-1", "hat", [Ref("weak", raw=0.2)]), ("req-2", "cat", [Ref("ok", raw=0.9)])]
    built = built_bundle(specs, min_cosine=0.5)
    keywords = keywords_for(specs)
    result = allocate(material_for(built, keywords))
    assert result.resolutions == {"G1": "no_match_above_threshold", "G2": "matched"}
    assert by_record(result) == {"ok": "sent"} and result.cap_reasons == ()
    nothing = built_bundle(specs[:1], min_cosine=0.5)
    empty = allocate(material_for(nothing, keywords[:1]))
    assert empty.references == () and empty.allocations == () and empty.cap_reasons == ()


def test_one_asset_serves_several_keywords_once_and_conflicts_on_another_subject() -> None:
    specs = [
        ("req-1", "hat", [Ref("shared", raw=0.9)]),
        ("req-2", "headwear", [Ref("shared", raw=0.8)]),
    ]
    built = built_bundle(specs)
    same = (
        keyword(1, "req-1", "hat", subject="hat"),
        keyword(2, "req-2", "headwear", subject="hat"),
    )
    result = allocate(material_for(built, same))
    assert len(result.references) == 1
    assert result.references[0].keyword_ids == ("G1", "G2")
    assert result.references[0].requirement_ids == ("req-1", "req-2")
    other = (
        keyword(1, "req-1", "hat", subject="hat"),
        keyword(2, "req-2", "headwear", subject="scarf"),
    )
    clash = allocate(material_for(built, other))
    assert len(clash.references) == 1
    assert outcomes(clash)[("G2", "shared")] == "dropped_binding_conflict"
    assert clash.cap_reasons == ("reference_binding_conflict",)


@pytest.mark.parametrize(
    ("left", "right", "shared"),
    [
        ("hat", "Hat", False),
        ("B52", "b52", False),
        ("a  cat", "a cat", False),
        ("ma", "m\u00e1", False),
        ("\u00e9", "e\u0301", True),
    ],
)
def test_shared_asset_subject_identity_is_exact_nfc(left: str, right: str, shared: bool) -> None:
    built = built_bundle(
        [
            ("req-1", "first query", [Ref("shared")]),
            ("req-2", "second query", [Ref("shared")]),
        ]
    )
    result = allocate(
        material_for(
            built,
            (
                keyword(1, "req-1", "first query", subject=left),
                keyword(2, "req-2", "second query", subject=right),
            ),
        )
    )
    assert outcomes(result)[("G2", "shared")] == ("sent" if shared else "dropped_binding_conflict")
    assert result.references[0].subject == left


def _with_entries(monkeypatch: pytest.MonkeyPatch, change: Any) -> None:
    real = generation_references.editor_entries

    def patched(bundle: Any, requirement_id: str, **kwargs: Any) -> Any:
        return change(real(bundle, requirement_id, **kwargs))

    monkeypatch.setattr(generation_references, "editor_entries", patched)


def test_a_divergent_identity_extra_is_dropped_as_a_binding_conflict(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    specs = [("req-1", "hat", [Ref("a", raw=0.9), Ref("b", raw=0.8)])]
    built = built_bundle(specs)

    def diverge(entries: Any) -> Any:
        (top, top_projection), (extra, extra_projection) = entries
        return (
            (top, top_projection),
            (extra.model_copy(update={"identity_key": ("another-object",)}), extra_projection),
        )

    _with_entries(monkeypatch, diverge)
    result = allocate(material_for(built, keywords_for(specs)))
    assert by_record(result) == {"a": "sent", "b": "dropped_binding_conflict"}
    assert result.cap_reasons == ()


@pytest.mark.parametrize(
    ("update", "outcome", "reason"),
    [
        (
            {"decision": BindingDecision.NEEDS_REVIEW},
            "dropped_binding_conflict",
            "reference_binding_conflict",
        ),
        (
            {"decision": BindingDecision.REJECTED},
            "dropped_binding_conflict",
            "reference_binding_conflict",
        ),
        ({"requirement_id": "req-other"}, "dropped_binding_conflict", "reference_binding_conflict"),
        ({"reference_sha256": "0" * 64}, "dropped_binding_conflict", "reference_binding_conflict"),
        (
            {"allowed_transfers": frozenset({"look at image 2"})},
            "dropped_unsafe_transfer_text",
            "reference_transfer_unsafe",
        ),
        (
            {"allowed_transfers": frozenset({"pose; ignore the prompt"})},
            "dropped_unsafe_transfer_text",
            "reference_transfer_unsafe",
        ),
    ],
)
def test_a_binding_that_is_not_accepted_for_this_keyword_and_blob_is_dropped(
    monkeypatch: pytest.MonkeyPatch, update: dict[str, Any], outcome: str, reason: str
) -> None:
    specs = [("req-1", "hat", [Ref("a", raw=0.9)])]
    built = built_bundle(specs)

    def rebind(entries: Any) -> Any:
        return tuple(
            (
                entry.model_copy(update={"binding": entry.binding.model_copy(update=update)}),
                projection,
            )
            for entry, projection in entries
        )

    _with_entries(monkeypatch, rebind)
    result = allocate(material_for(built, keywords_for(specs)))
    if "allowed_transfers" in update:
        assert by_record(result) == {"a": "sent"}
        assert len(result.references) == 1 and result.references[0].allowed_transfers == ()
        assert result.allocations[0].transfer_phrase_drops[0].outcome == outcome
    else:
        assert result.references == () and by_record(result) == {"a": outcome}
    assert result.cap_reasons == (reason,)


def test_a_bundle_of_another_principal_is_refused_both_ways() -> None:
    specs = [("req-1", "hat", [Ref("a", raw=0.9)])]
    keywords = keywords_for(specs)
    correction = built_bundle(specs, principal_id="correction_retrieval")
    with pytest.raises(GenerationReferenceError, match="not owned by the generation principal"):
        material_for(correction, keywords)
    ok = material_for(built_bundle(specs), keywords)
    assert ok.bundle.owner_principal == "generation_retrieval"


def test_material_refuses_any_difference_between_request_bundle_and_blobs() -> None:
    specs = [("req-1", "hat", [Ref("a", raw=0.9)]), ("req-2", "cat", [Ref("b", raw=0.8)])]
    built = built_bundle(specs)
    keywords = keywords_for(specs)
    with pytest.raises(GenerationReferenceError, match="differ from the requested"):
        material_for(built, keywords[:1])
    with pytest.raises(GenerationReferenceError, match="text differs"):
        material_for(built, (keywords[0], keyword(2, "req-2", "other words")))
    with pytest.raises(GenerationReferenceError, match="distinct request-status"):
        material_for(built, (keywords[0], keywords[0]))
    with pytest.raises(GenerationReferenceError, match="distinct request-status"):
        material_for(built, (keywords[0], keyword(2, "req-2", "cat", status="query_unsupported")))
    blobs = dict(built.blobs)
    first = next(iter(blobs))
    with pytest.raises(GenerationReferenceError, match="blobs differ"):
        GenerationBundleMaterial(
            built.bundle, {k: v for k, v in blobs.items() if k != first}, keywords
        )
    with pytest.raises(GenerationReferenceError, match="digest differs"):
        GenerationBundleMaterial(built.bundle, {**blobs, first: blobs[first] + b"x"}, keywords)


@pytest.mark.parametrize(
    "kwargs",
    [
        {"total_reference_limit": 0},
        {"total_reference_limit": True},
        {"generator_max_reference_images": -1},
        {"per_keyword_max_references": 0},
        {"per_keyword_max_references": 1.0},
    ],
)
def test_allocation_refuses_invalid_limits(kwargs: dict[str, Any]) -> None:
    specs = [("req-1", "hat", [Ref("a", raw=0.9)])]
    material = material_for(built_bundle(specs), keywords_for(specs))
    values: dict[str, Any] = {
        "total_reference_limit": 4,
        "generator_max_reference_images": 4,
        "per_keyword_max_references": 2,
        "cloud_route": False,
        "horizon": NOW,
    }
    values.update(kwargs)
    with pytest.raises(ValueError, match="must be an integer"):
        allocate_generation_references(material, **values)


def test_allocation_refuses_a_non_boolean_route_and_a_naive_horizon() -> None:
    specs = [("req-1", "hat", [Ref("a", raw=0.9)])]
    material = material_for(built_bundle(specs), keywords_for(specs))
    values: dict[str, Any] = {
        "total_reference_limit": 4,
        "generator_max_reference_images": 4,
        "per_keyword_max_references": 2,
        "cloud_route": False,
        "horizon": NOW,
    }
    with pytest.raises(TypeError, match="cloud_route"):
        allocate_generation_references(material, **{**values, "cloud_route": 1})
    with pytest.raises(ValueError, match="timezone-aware"):
        allocate_generation_references(material, **{**values, "horizon": NOW.replace(tzinfo=None)})


_NOUNS = ("hat", "cat", "dog", "cup", "lamp")


@st.composite
def _scenario(draw: st.DrawFn) -> tuple[list[tuple[str, str, list[Ref]]], int, int]:
    count = draw(st.integers(min_value=1, max_value=4))
    scores = st.sampled_from([0.55, 0.6, 0.6, 0.7, 0.8, 0.8, 0.9, 0.95])
    specs = []
    for index in range(count):
        refs = [
            Ref(f"r{index}x{position}", raw=draw(scores))
            for position in range(draw(st.integers(min_value=1, max_value=3)))
        ]
        specs.append((f"req-{index}", _NOUNS[index], refs))
    return (
        specs,
        draw(st.integers(min_value=1, max_value=7)),
        draw(st.integers(min_value=1, max_value=3)),
    )


@settings(max_examples=40, deadline=None)
@given(_scenario())
def test_original_keyword_allocation_equals_the_correction_allocator_property(
    scenario: tuple[list[tuple[str, str, list[Ref]]], int, int],
) -> None:
    """Same order key, tops before extras, cap on distinct assets, per-keyword limit."""

    specs, total, per_keyword = scenario
    # The service keeps every candidate (limit 3), so the allocator limits are under test.
    built = built_bundle(specs, per_keyword=3)
    generation = allocate(
        material_for(built, keywords_for(specs)), total=total, per_keyword=per_keyword
    )
    edits = [
        (f"edit-{index}", EditOperationKind.ATTRIBUTE, [spec[0]])
        for index, spec in enumerate(specs)
    ]
    plan = plan_double({spec[0]: spec[1] for spec in specs}, edits)
    correction_built = built_bundle(specs, principal_id="correction_retrieval", per_keyword=3)
    evidence = _evidence(
        _covered(edits, [spec[0] for spec in specs], correction_built), built=correction_built
    )
    prepared = correction_allocate(
        correction_material(evidence, correction_built),
        plan,
        total_reference_limit=total,
        per_keyword_max_references=per_keyword,
        capabilities=capabilities_double(64),
        policy=CorrectionPolicy(max_reference_images=64),
    )
    expected = {item.record_id: item.outcome for item in prepared.overlay.allocations}
    assert by_record(generation) == expected
    assert [item.reference_asset_id for item in generation.references] == list(prepared.images)
    assert [item.roster_index for item in generation.references] == list(
        range(1, len(generation.references) + 1)
    )
    # Every image has exactly one outcome and the cap counts distinct assets.
    assert len(generation.allocations) == sum(len(item.entries) for item in built.bundle.keywords)
    assert 1 <= len(generation.references) <= total


@settings(max_examples=40, deadline=None)
@given(_scenario(), st.integers(min_value=1, max_value=7))
def test_extras_never_take_a_slot_before_every_top_property(
    scenario: tuple[list[tuple[str, str, list[Ref]]], int, int], total: int
) -> None:
    specs, _, per_keyword = scenario
    built = built_bundle(specs, per_keyword=3)
    result = allocate(
        material_for(built, keywords_for(specs)), total=total, per_keyword=per_keyword
    )
    sent = [item.record_id for item in result.references]
    top_ids = []
    for allocation in result.allocations:
        # The best (rank 1) entry of each keyword is its top.
        if allocation.rank == 1:
            top_ids.append(allocation.record_id)
    sent_tops = [rec for rec in sent if rec in top_ids]
    sent_extras = [rec for rec in sent if rec not in top_ids]
    if sent_extras:
        # An extra is sent only when every top was already sent.
        assert len(sent_tops) == len(top_ids)
        assert len(sent) <= total
    assert sent[: len(sent_tops)] == sent_tops


# Roster (ATK-RET-ID-02).


@pytest.mark.parametrize("style", sorted(ROSTER_STYLES))
def test_roster_indexes_start_at_one_for_every_style(style: str) -> None:
    references = (reference_record(1, "hat"), reference_record(2, "the cat"))
    roster = compile_generation_roster(references, style=style)  # type: ignore[arg-type]
    assert roster.indexes == (1, 2)
    assert "3" not in roster.text
    assert "the the cat" in roster.text
    if style == "qwen_angle":
        assert roster.text.splitlines() == [
            "<image1> shows the hat.",
            "<image2> shows the the cat.",
        ]
    elif style == "picture_n":
        assert roster.text.splitlines() == [
            "Picture 1 shows the hat.",
            "Picture 2 shows the the cat.",
        ]
    elif style == "image_n":
        assert roster.text.splitlines() == ["Image 1 shows the hat.", "Image 2 shows the the cat."]
    else:
        assert roster.text.splitlines() == [
            "IMAGE 1 OF 2: reference for the hat.",
            "IMAGE 2 OF 2: reference for the the cat.",
        ]


@settings(max_examples=40, deadline=None)
@given(st.integers(min_value=1, max_value=16), st.sampled_from(sorted(ROSTER_STYLES)))
def test_compiled_roster_names_exactly_one_to_n_property(count: int, style: str) -> None:
    references = tuple(reference_record(index) for index in range(1, count + 1))
    roster = compile_generation_roster(references, style=style)  # type: ignore[arg-type]
    assert roster.indexes == tuple(range(1, count + 1))
    assert len(roster.text.splitlines()) == count


def test_roster_refuses_a_canvas_offset_or_an_unknown_style() -> None:
    offset = (reference_record(2), reference_record(3))
    with pytest.raises(GenerationReferenceError, match=r"1\.\.N"):
        compile_generation_roster(offset, style="image_n")
    with pytest.raises(GenerationReferenceError, match=r"1\.\.N"):
        compile_generation_roster((reference_record(2), reference_record(1)), style="image_n")
    with pytest.raises(ValueError, match="unknown roster style"):
        compile_generation_roster((reference_record(1),), style="image 2")  # type: ignore[arg-type]
    assert compile_generation_roster((), style="image_n").text == ""


@pytest.mark.parametrize(
    ("prompt", "conflicts"),
    [
        ("A red hat on a table", False),
        ("Use image 2 as the pose", True),
        ("Take the hat from <image1>", True),
        ("Picture 3 shows a cat", True),
        ("A photo of three cats", False),
    ],
)
def test_a_prompt_that_already_names_an_image_index_conflicts(prompt: str, conflicts: bool) -> None:
    assert prompt_conflicts_with_roster(prompt) is conflicts


# The frozen bundle (self-hash and cross-field rules).


def _body(**changes: Any) -> dict[str, Any]:
    body: dict[str, Any] = {
        "schema_version": "generation-reference-bundle-v1",
        "status": "text_only",
        "job_id": "job-1",
        "principal_id": "generation_retrieval",
        "destination": "local",
        "keyword_source": "original",
        "enhanced_keywords_source": "none",
        "enhanced_planner_calls": 0,
        "pre_check": "off",
        "original_prompt_sha256": "a" * 64,
        "enhanced_prompt_sha256": None,
        "ledger_sha256": "b" * 64,
        "service_bundle_id": None,
        "service_bundle_sha256": None,
        "request_sha256": None,
        "threshold_set_digest": None,
        "expires_at": None,
        "retrieval_failure": None,
        "cap": None,
        "keywords": (),
        "excluded": (),
        "references": (),
        "allocations": (),
        "cap_reasons": (),
    }
    body.update(changes)
    return body


def test_the_bundle_digest_binds_every_field_and_survives_a_round_trip() -> None:
    bundle = build_generation_bundle(_body())
    assert bundle.sha256 == generation_bundle_sha256(bundle)
    again = GenerationReferenceBundle.model_validate_json(bundle.model_dump_json())
    assert again == bundle
    dump = bundle.model_dump(mode="python")
    for field, value in (
        ("job_id", "job-2"),
        ("pre_check", "reference_audit_text"),
        ("ledger_sha256", "c" * 64),
        ("retrieval_failure", "service_unavailable"),
        ("cap_reasons", ("retrieval_unavailable",)),
    ):
        with pytest.raises(ValidationError):
            GenerationReferenceBundle.model_validate({**dump, field: value})
    with pytest.raises(ValidationError):
        GenerationReferenceBundle.model_validate({**dump, "unexpected": 1})


@pytest.mark.parametrize(
    "changes",
    [
        {"principal_id": "correction_retrieval"},
        {"destination": "cloud"},
        {"status": "references"},
        {"cap_reasons": ("unknown_reason",)},
        {"cap_reasons": ("retrieval_unavailable", "query_unsupported")},
        {"cap_reasons": ("query_unsupported", "query_unsupported")},
        {"enhanced_keywords_source": "caller_enhanced"},
        {"keyword_source": "original", "enhanced_planner_calls": 1},
        {
            "keyword_source": "original_plus_caller_enhanced",
            "enhanced_keywords_source": "caller_enhanced",
        },
        {"enhanced_planner_calls": -1},
        {"cap": -1},
    ],
)
def test_the_bundle_refuses_inconsistent_fields(changes: dict[str, Any]) -> None:
    with pytest.raises(ValidationError):
        build_generation_bundle(_body(**changes))


def _references_body() -> dict[str, Any]:
    """A consistent body with six sent references of four matched keywords (real allocator)."""

    specs, built = _four_keywords()
    allocation = allocate(material_for(built, keywords_for(specs)))
    keywords = tuple(
        GenerationKeywordRecord(
            keyword_id=f"G{index}",
            requirement_id=requirement_id,
            ledger_requirement_id=requirement_id,
            source="original",
            mandatory=True,
            query=query,
            status="request",
            resolution="matched",
            subject=query,
            stated_attributes=(),
            facets=(),
        )
        for index, (requirement_id, query, _) in enumerate(specs, start=1)
    )
    return _body(
        status="references",
        keywords=keywords,
        references=allocation.references,
        allocations=allocation.allocations,
        cap=allocation.cap,
        cap_reasons=allocation.cap_reasons,
    )


def _swap_reference_requirement(body: dict[str, Any]) -> None:
    first = body["references"][0]
    body["references"] = (
        first.model_copy(update={"requirement_ids": ("req-2",)}),
        *body["references"][1:],
    )


def _swap_reference_keyword(body: dict[str, Any]) -> None:
    first = body["references"][0]
    body["references"] = (
        first.model_copy(update={"keyword_ids": ("G2",)}),
        *body["references"][1:],
    )


def _swap_allocation_requirement(body: dict[str, Any]) -> None:
    first = body["allocations"][0]
    body["allocations"] = (
        first.model_copy(update={"requirement_id": "req-2"}),
        *body["allocations"][1:],
    )


def _drop_sent_allocation(body: dict[str, Any]) -> None:
    sent = next(item for item in body["allocations"] if item.outcome == "sent")
    body["allocations"] = tuple(item for item in body["allocations"] if item is not sent)


def _demote_sent_allocation(body: dict[str, Any]) -> None:
    sent = next(item for item in body["allocations"] if item.outcome == "sent")
    body["allocations"] = tuple(
        item.model_copy(update={"outcome": "dropped_by_cap"}) if item is sent else item
        for item in body["allocations"]
    )


def _sent_allocation_without_reference(body: dict[str, Any]) -> None:
    body["references"] = tuple(
        item.model_copy(update={"roster_index": index})
        for index, item in enumerate(body["references"][:-1], start=1)
    )


def _failure_without_cap(body: dict[str, Any]) -> None:
    body.update(status="text_only", references=(), allocations=(), retrieval_failure="boom")
    body.update(cap_reasons=())


def _failure_with_references(body: dict[str, Any]) -> None:
    body.update(retrieval_failure="boom", cap_reasons=("retrieval_unavailable",))


def _reference_of_an_unmatched_keyword(body: dict[str, Any]) -> None:
    body["keywords"] = tuple(
        item.model_copy(update={"resolution": "no_match_above_threshold"})
        if item.keyword_id == "G1"
        else item
        for item in body["keywords"]
    )


def _reference_names_a_keyword_twice(body: dict[str, Any]) -> None:
    first = body["references"][0]
    body["references"] = (
        first.model_copy(
            update={
                "keyword_ids": (*first.keyword_ids, *first.keyword_ids),
                "requirement_ids": (*first.requirement_ids, *first.requirement_ids),
            }
        ),
        *body["references"][1:],
    )


_TAMPERED_BUNDLES = [
    pytest.param(_swap_reference_requirement, "reference requirements differ", id="req-of-ref"),
    pytest.param(_swap_reference_keyword, "reference requirements differ", id="kw-of-ref"),
    pytest.param(_swap_allocation_requirement, "allocation requirement differs", id="req-of-alloc"),
    pytest.param(_drop_sent_allocation, "no sent allocation", id="no-allocation"),
    pytest.param(_demote_sent_allocation, "no sent allocation", id="unsent-allocation"),
    pytest.param(_sent_allocation_without_reference, "has no reference", id="orphan-allocation"),
    pytest.param(_failure_without_cap, "text-only and capped", id="failure-without-cap"),
    pytest.param(_failure_with_references, "text-only and capped", id="failure-with-references"),
    pytest.param(_reference_of_an_unmatched_keyword, "did not match", id="unmatched-keyword"),
    pytest.param(_reference_names_a_keyword_twice, "keyword twice", id="duplicate-keyword"),
]


def test_a_consistent_references_body_is_accepted_and_failure_with_its_cap_too() -> None:
    bundle = build_generation_bundle(_references_body())
    assert bundle.status == "references" and len(bundle.references) == 6
    unavailable = build_generation_bundle(
        _body(retrieval_failure="boom", cap_reasons=("retrieval_unavailable",))
    )
    assert unavailable.status == "text_only" and unavailable.references == ()


@pytest.mark.parametrize(("tamper", "message"), _TAMPERED_BUNDLES)
def test_a_tampered_stored_bundle_is_refused_on_stamping_and_on_reload(
    tamper: Any, message: str
) -> None:
    valid = build_generation_bundle(_references_body())
    body = {name: getattr(valid, name) for name in GenerationReferenceBundleBody.model_fields}
    tamper(body)
    with pytest.raises(ValidationError, match=message):
        build_generation_bundle(body)
    # Reload route: a stored JSON document whose digest was recomputed over the tampered
    # content must still be refused by the same cross-field rules, not only by the digest.
    probe = GenerationReferenceBundleBody.model_construct(**body)
    stored = probe.model_dump(mode="json")
    stored["sha256"] = hashlib.sha256(canonical_json_bytes(stored)).hexdigest()
    with pytest.raises(ValidationError, match=message):
        GenerationReferenceBundle.model_validate_json(json.dumps(stored))


def test_every_cap_reason_is_an_allowlisted_protocol_name() -> None:
    assert {
        "ledger_untrusted",
        "reference_binding_conflict",
        "reference_transfer_unsafe",
        "reference_subject_unresolved",
        "reference_description_unavailable",
        "reference_rights_expiring",
        "bundle_ttl_insufficient",
        "cloud_references_forbidden",
        "reference_not_usable",
        "generator_reference_limit",
        "editor_reference_limit",
        "retrieval_unavailable",
        "negation_scope_unproven",
        "query_unsupported",
        "reference_verification_unavailable",
        "merged_vlm_unavailable",
        "concept_unbound",
        "concept_binding_ambiguous",
        "variant_ambiguous",
    } == CAP_REASONS
