"""R-193..R-195 configuration: explicit profile block, validation and cross-checks.

Every operational value of the automatic ADD path is declared in the committed profiles,
validated, and has a non-default override test.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
import yaml

from image_correction.config import RuntimeSettings, load_runtime_settings
from tests.support.partial_off import without_partial_results
from tests.support.tracked_configs import tracked_configs
from tests.support.tracked_profiles import is_partial_overlay

ROOT = Path(__file__).resolve().parents[2]
PROFILES = (
    "configs/dev.yaml",
    "configs/linux-h200.yaml",
    "configs/services/correction.example.yaml",
    "configs/evaluation/r3-gen-8gb.example.yaml",
)
FIELDS = (
    "enabled",
    "min_area_fraction",
    "max_area_fraction",
    "min_aspect",
    "max_aspect",
    "ordinal_requests",
    "multi_kind_mode",
    "review_page_enabled",
    "review_page_name",
    "post_edit_verification",  # decision 502
)
# R-255: declared by every profile; ``editor_placed`` is an explicit null when unused.
ADD_PLACEMENT_FIELDS = frozenset(
    {"placement_fallback", "placement_mode", "placement_mode_by_route", "editor_placed"}
)


def payload(path: str = "configs/dev.yaml") -> dict[str, Any]:
    return load_runtime_settings(path, ROOT).settings.model_dump(mode="python")


def automatic_add(data: dict[str, Any]) -> dict[str, Any]:
    block = data["correction"]["review"]["automatic_add"]
    assert isinstance(block, dict)
    return block


@pytest.mark.parametrize("path", PROFILES)
def test_committed_profiles_declare_every_automatic_add_value(path: str) -> None:
    raw = yaml.safe_load((ROOT / path).read_text(encoding="utf-8"))
    block = raw["correction"]["review"]["automatic_add"]
    # R-255: the placement keys are required in every profile (tested in test_explicit_config_r255).
    assert set(block) - ADD_PLACEMENT_FIELDS == set(FIELDS)
    assert set(block) >= ADD_PLACEMENT_FIELDS
    settings = load_runtime_settings(path, ROOT).settings
    assert settings.correction is not None
    declared = settings.correction.review.automatic_add
    assert declared is not None and declared.enabled is True
    assert (declared.min_area_fraction, declared.max_area_fraction) == (0.002, 0.25)
    assert (declared.min_aspect, declared.max_aspect) == (0.25, 4.0)
    assert declared.ordinal_requests is True
    assert declared.multi_kind_mode == "one_pass"
    assert settings.placement_planning.max_placement_context_bytes == 4096
    assert declared.review_page_enabled is True
    assert declared.review_page_name == "add-review.html"
    # Decision 502: every committed profile lists the independent verifier explicitly.
    assert declared.post_edit_verification.pass_policy == "independent"
    assert [(v.provider_id, v.model_id) for v in declared.post_edit_verification.verifiers] == [
        ("claude", "claude-haiku-5-5")
    ]


def test_every_automatic_review_profile_adds_several_objects_through_the_reading_planner() -> None:
    # R3-POLICY-CHOICES (decision 319(1)): several objects per edit stay the default.
    swept = []
    for path in sorted(tracked_configs(ROOT, "*.yaml")):
        if path.name.endswith(".local.yaml"):
            continue
        raw = yaml.safe_load(path.read_text(encoding="utf-8"))
        review = (raw.get("correction") or {}).get("review") if isinstance(raw, dict) else None
        if not isinstance(review, dict) or review.get("mode") != "automatic":
            continue
        block = review.get("automatic_add")
        if block is None or block.get("enabled") is not True:
            continue
        swept.append(path.name)
        assert block["multi_kind_mode"] == "one_pass", path
    assert len(swept) >= len(PROFILES)


@pytest.mark.parametrize("field", FIELDS)
def test_a_missing_value_is_refused_not_defaulted(field: str) -> None:
    data = payload()
    del automatic_add(data)[field]
    with pytest.raises(ValueError, match="must declare every setting explicitly"):
        RuntimeSettings.model_validate(data)


def test_an_unknown_value_is_refused() -> None:
    data = payload()
    automatic_add(data)["margin"] = 0.1
    with pytest.raises(ValueError, match="margin"):
        RuntimeSettings.model_validate(data)


@pytest.mark.parametrize(
    ("field", "invalid"),
    [
        ("enabled", "true"),
        ("enabled", 1),
        ("min_area_fraction", 0.0),
        ("min_area_fraction", 1.0),
        ("min_area_fraction", "0.002"),
        ("max_area_fraction", 0.0),
        ("max_area_fraction", 1.5),
        ("min_aspect", 0.0),
        # No source ceiling (4E G01): 1.5 is valid; a value above max_aspect (4.0 here) is not.
        ("min_aspect", 5.0),
        ("max_aspect", 0.5),
        ("max_aspect", float("nan")),
        ("max_aspect", float("inf")),
        ("ordinal_requests", 1),
        ("ordinal_requests", "true"),
        ("multi_kind_mode", "SEQUENTIAL"),
        ("multi_kind_mode", "parallel"),
        ("multi_kind_mode", None),
        ("review_page_enabled", 1),
        ("review_page_name", "../escape.html"),
        ("review_page_name", "sub/page.html"),
        ("review_page_name", "sub\\page.html"),
        ("review_page_name", "page.txt"),
        ("review_page_name", ".hidden.html"),
        ("review_page_name", ""),
        ("review_page_name", "a" * 70 + ".html"),
    ],
)
def test_invalid_values_are_refused(field: str, invalid: object) -> None:
    data = payload()
    automatic_add(data)[field] = invalid
    with pytest.raises(ValueError):
        RuntimeSettings.model_validate(data)


@pytest.mark.parametrize(("field", "large"), [("max_aspect", 1_001.0), ("max_aspect", 1e18)])
def test_the_aspect_bound_has_no_source_ceiling(field: str, large: float) -> None:
    # Decision 315: the planner's aspect window is a deployment choice; the floor (>= 1) and
    # NaN/inf refusals stay in the table above.
    data = payload()
    automatic_add(data)[field] = large
    review = RuntimeSettings.model_validate(data).correction.review  # type: ignore[union-attr]
    declared = review.automatic_add
    assert declared.max_aspect == large


@pytest.mark.parametrize("size", [262_145, 10**9])
def test_the_placement_context_budget_has_no_source_ceiling(size: int) -> None:
    # Decision 315: the budget follows the deployed VLM's context window per slot.
    data = payload()
    data["placement_planning"]["max_placement_context_bytes"] = size
    loaded = RuntimeSettings.model_validate(data)
    assert loaded.placement_planning.max_placement_context_bytes == size


@pytest.mark.parametrize("invalid", [255, "4096", 4096.0, None])
def test_an_invalid_placement_context_budget_is_refused(invalid: object) -> None:
    data = payload()
    data["placement_planning"]["max_placement_context_bytes"] = invalid
    with pytest.raises(ValueError, match="max_placement_context_bytes"):
        RuntimeSettings.model_validate(data)


def test_a_missing_placement_context_budget_is_refused() -> None:
    data = payload()
    del data["placement_planning"]["max_placement_context_bytes"]
    with pytest.raises(ValueError, match="declare every setting explicitly"):
        RuntimeSettings.model_validate(data)


@pytest.mark.parametrize("key", ["count_reading", "max_placement_context_bytes"])
def test_a_removed_automatic_add_key_is_refused(key: str) -> None:
    data = payload()
    automatic_add(data)[key] = "vlm_reading" if key == "count_reading" else 4096
    with pytest.raises(ValueError, match=key):
        RuntimeSettings.model_validate(data)


@pytest.mark.parametrize(
    "path",
    (*PROFILES, "configs/evaluation/r3-gen-8gb-correction.example.yaml"),
)
def test_every_placement_profile_declares_its_context_budget(path: str) -> None:
    raw = yaml.safe_load((ROOT / path).read_text(encoding="utf-8"))
    assert raw["placement_planning"]["max_placement_context_bytes"] == 4096


def test_the_minimum_area_must_stay_below_the_maximum() -> None:
    data = payload()
    automatic_add(data).update(min_area_fraction=0.2, max_area_fraction=0.2)
    with pytest.raises(ValueError, match="minimum area must be below the maximum"):
        RuntimeSettings.model_validate(data)


def test_automatic_add_requires_review_mode_automatic() -> None:
    data = payload()
    review = data["correction"]["review"]
    review["mode"] = "always_review"
    without_partial_results(data)
    review.pop("automatic_protected_evidence")
    review.pop("automatic_global_pass")
    review.pop("automatic_plural_approval")
    with pytest.raises(ValueError, match="require review mode automatic"):
        RuntimeSettings.model_validate(data)


def test_enabled_automatic_add_requires_enabled_placement_planning() -> None:
    data = payload()
    data["placement_planning"] = None
    with pytest.raises(ValueError, match="requires enabled placement planning"):
        RuntimeSettings.model_validate(data)
    automatic_add(data)["enabled"] = False
    assert RuntimeSettings.model_validate(data).placement_planning is None


@pytest.mark.parametrize("key", ["max_placements", "max_added_instances", "max_count"])
def test_a_removed_count_limit_is_refused_in_both_blocks(key: str) -> None:
    # R-195: the user's quantity has no configuration ceiling, so no key may reintroduce one.
    data = payload()
    automatic_add(data)[key] = 3
    with pytest.raises(ValueError, match=key):
        RuntimeSettings.model_validate(data)
    data = payload()
    data["placement_planning"][key] = 3
    with pytest.raises(ValueError, match=key):
        RuntimeSettings.model_validate(data)


@pytest.mark.parametrize("path", (*PROFILES, "configs/external-qwen.example.yaml"))
def test_no_committed_profile_declares_a_removed_count_limit(path: str) -> None:
    text = (ROOT / path).read_text(encoding="utf-8")
    assert "max_placements:" not in text
    assert "max_added_instances" not in text


@pytest.mark.parametrize(
    "changes",
    [{"min_area_fraction": 0.001}, {"max_area_fraction": 0.3}],
)
def test_area_bounds_cannot_widen_the_placement_planning_bounds(changes: dict[str, float]) -> None:
    data = payload()
    automatic_add(data).update(changes)
    with pytest.raises(ValueError, match="area bounds must stay inside"):
        RuntimeSettings.model_validate(data)


def test_non_default_values_are_accepted_and_reach_the_settings() -> None:
    data = payload()
    automatic_add(data).update(
        min_area_fraction=0.01,
        max_area_fraction=0.2,
        min_aspect=0.5,
        max_aspect=2.0,
        ordinal_requests=False,
        review_page_enabled=False,
        review_page_name="other-page.html",
    )
    loaded = RuntimeSettings.model_validate(data)
    assert loaded.correction is not None
    declared = loaded.correction.review.automatic_add
    assert declared is not None
    assert (declared.min_area_fraction, declared.max_area_fraction) == (0.01, 0.2)
    assert (declared.min_aspect, declared.max_aspect) == (0.5, 2.0)
    assert declared.ordinal_requests is False
    assert declared.review_page_enabled is False
    assert declared.review_page_name == "other-page.html"


def test_the_context_byte_bound_override_reaches_the_settings() -> None:
    data = payload()
    data["placement_planning"]["max_placement_context_bytes"] = 8192
    loaded = RuntimeSettings.model_validate(data)
    assert loaded.placement_planning.max_placement_context_bytes == 8192


def _with_multipass(data: dict[str, Any], max_passes: int) -> dict[str, Any]:
    # The loaded dump omits the off-mode reference block, so take the declared one.
    raw = yaml.safe_load((ROOT / "configs/dev.yaml").read_text(encoding="utf-8"))
    references = raw["correction"]["references"]
    references["multipass"].update(enabled=True, max_passes=max_passes)
    data["correction"]["references"] = references
    # The legacy multipass sequential path runs without an ``edit_batching`` block
    # (decision 301d's sequential batching is test_edit_batching_config).
    data["correction"].pop("edit_batching")
    return data


@pytest.mark.parametrize("max_passes", [1, 3])
def test_sequential_mode_loads_without_a_kind_count(max_passes: int) -> None:
    # Decision 282b: no kind cap at load; a plan with more kinds than max_passes refuses
    # at run time (test_reference_multipass_a2, multipass_pass_limit_exceeded).
    data = _with_multipass(payload(), max_passes)
    automatic_add(data)["multi_kind_mode"] = "sequential"
    loaded = RuntimeSettings.model_validate(data)
    assert loaded.correction is not None
    declared = loaded.correction.review.automatic_add
    assert declared is not None and declared.multi_kind_mode == "sequential"


def test_sequential_mode_requires_enabled_multipass() -> None:
    data = payload()
    data["correction"].pop("edit_batching")
    automatic_add(data)["multi_kind_mode"] = "sequential"
    with pytest.raises(ValueError, match=r"requires enabled correction.references.multipass"):
        RuntimeSettings.model_validate(data)


def test_the_object_kind_setting_stays_one_for_the_human_attestation() -> None:
    # The one-kind rule of human F4 is a validated profile rule; the automatic plan ignores it.
    data = payload()
    assert data["placement_planning"]["max_placements_per_audit"] == 1
    data["placement_planning"]["max_placements_per_audit"] = 2
    with pytest.raises(ValueError, match="one object kind"):
        RuntimeSettings.model_validate(data)


def test_profiles_without_the_block_keep_automatic_add_off() -> None:
    data = payload()
    del data["correction"]["review"]["automatic_add"]
    data["placement_planning"]["max_placements_per_audit"] = 1
    loaded = RuntimeSettings.model_validate(data)
    assert loaded.correction is not None and loaded.correction.review.automatic_add is None


# Decision 502 (R-261): the independent post-edit verifier list is a validated profile value.

HAIKU_ENTRY = {"provider_id": "claude", "model_id": "claude-haiku-5-5"}
ZERO_WIDTH = chr(0x200B)
CYRILLIC_A = chr(0x430)
FULLWIDTH_Q = chr(0xFF51)


def post_edit(data: dict[str, Any]) -> dict[str, Any]:
    block = automatic_add(data)["post_edit_verification"]
    assert isinstance(block, dict)
    return block


@pytest.mark.parametrize("field", ["pass_policy", "verifiers", "not_applicable_kinds"])
def test_a_missing_post_edit_verification_field_is_refused(field: str) -> None:
    data = payload()
    del post_edit(data)[field]
    with pytest.raises(ValueError, match=field):
        RuntimeSettings.model_validate(data)


@pytest.mark.parametrize(
    ("changes", "message"),
    [
        ({"pass_policy": "trusted"}, "pass_policy"),
        ({"pass_policy": "Independent"}, "pass_policy"),
        ({"pass_policy": None}, "pass_policy"),
        ({"verifiers": None}, "verifiers"),
        ({"verifiers": "claude"}, "verifiers"),
        ({"verifiers": []}, "exactly when pass_policy is independent"),
        ({"pass_policy": "unverified"}, "exactly when pass_policy is independent"),
        ({"verifiers": [HAIKU_ENTRY, HAIKU_ENTRY]}, "must be unique"),
        ({"verifiers": [{"provider_id": "claude"}]}, "model_id"),
        ({"verifiers": [{"model_id": "claude-haiku-5-5"}]}, "provider_id"),
        ({"verifiers": [{**HAIKU_ENTRY, "note": "x"}]}, "note"),
        ({"verifiers": [{**HAIKU_ENTRY, "provider_id": "claude-api"}]}, "provider"),
        ({"verifiers": [{**HAIKU_ENTRY, "provider_id": "Claude"}]}, "provider"),
        ({"verifiers": [{**HAIKU_ENTRY, "provider_id": "openai"}]}, "provider"),
        ({"verifiers": [{**HAIKU_ENTRY, "provider_id": "gemini_vlm"}]}, "provider"),
        ({"verifiers": [{**HAIKU_ENTRY, "model_id": "Claude-Haiku-5-5"}]}, "model_id"),
        ({"verifiers": [{**HAIKU_ENTRY, "model_id": f"claude-haiku-5{ZERO_WIDTH}-5"}]}, "model_id"),
        ({"verifiers": [{**HAIKU_ENTRY, "model_id": f"cl{CYRILLIC_A}ude-haiku-5-5"}]}, "model_id"),
        ({"verifiers": [{**HAIKU_ENTRY, "model_id": f"{FULLWIDTH_Q}wen35-2b"}]}, "model_id"),
        ({"verifiers": [{**HAIKU_ENTRY, "model_id": "ab"}]}, "model_id"),
        ({"verifiers": [{**HAIKU_ENTRY, "model_id": ""}]}, "model_id"),
        # T-PLACE-NA: the kinds the verifier may itself judge not_applicable.
        ({"not_applicable_kinds": None}, "not_applicable_kinds"),
        ({"not_applicable_kinds": "global"}, "not_applicable_kinds"),
        ({"not_applicable_kinds": ["mood"]}, "unique requirement kinds"),
        ({"not_applicable_kinds": ["Global"]}, "unique requirement kinds"),
        ({"not_applicable_kinds": ["global", "global"]}, "unique requirement kinds"),
        ({"not_applicable_kinds": ["negative"]}, "negative or count"),
        ({"not_applicable_kinds": ["global", "count"]}, "negative or count"),
        ({"not_applicable_kinds": [3]}, "not_applicable_kinds"),
    ],
)
def test_an_invalid_post_edit_verification_value_is_refused(
    changes: dict[str, Any], message: str
) -> None:
    data = payload()
    post_edit(data).update(changes)
    with pytest.raises(ValueError, match=message):
        RuntimeSettings.model_validate(data)


@pytest.mark.parametrize("padded", ["claude-haiku-5-5 ", " claude-haiku-5-5", "claude-haiku-5-5\n"])
def test_a_padded_model_id_is_stored_as_the_exact_id(padded: str) -> None:
    # The config model strips surrounding whitespace, so the stored id is the clean one and
    # the judge's exact list match never sees the padding.
    data = payload()
    post_edit(data)["verifiers"] = [{**HAIKU_ENTRY, "model_id": padded}]
    loaded = RuntimeSettings.model_validate(data)
    declared = loaded.correction.review.automatic_add  # type: ignore[union-attr]
    assert [item.model_id for item in declared.post_edit_verification.verifiers] == [
        "claude-haiku-5-5"
    ]


def test_a_listed_verifier_equal_to_the_planner_model_is_refused_at_load() -> None:
    data = payload()
    loaded = RuntimeSettings.model_validate(data)
    planner = loaded.vlm.descriptor("planner").model_id  # type: ignore[union-attr]
    post_edit(data)["verifiers"] = [{"provider_id": "local", "model_id": planner}]
    with pytest.raises(ValueError, match="differ from the model that placed"):
        RuntimeSettings.model_validate(data)


@pytest.mark.parametrize("planner_id", ["Qwen35-2B", "qwen35-2b", " qwen35-2b ", "QWEN35-2b"])
def test_case_and_spacing_variants_of_the_planner_id_are_the_planner(planner_id: str) -> None:
    # PM answer 3: the load-time check compares the normal form, so a list entry that spells
    # the planner differently is still refused (the pattern only admits the lowercase form).
    from types import SimpleNamespace

    from image_correction.config import PostEditVerificationSettings

    stub = SimpleNamespace(
        claude=None,
        vlm=SimpleNamespace(descriptor=lambda _role: SimpleNamespace(model_id=planner_id)),
    )
    block = PostEditVerificationSettings.model_validate(
        {
            "pass_policy": "independent",
            "verifiers": [{"provider_id": "local", "model_id": "qwen35-2b"}],
            "not_applicable_kinds": [],
        }
    )
    with pytest.raises(ValueError, match="differ from the model that placed"):
        RuntimeSettings._validate_post_edit_verifiers(stub, block)  # type: ignore[arg-type]


def test_non_default_post_edit_verification_reaches_the_coordinator_policy() -> None:
    from image_correction.candidate_coordinator import _placement_verification_policy

    data = payload()
    post_edit(data).update(
        verifiers=[
            HAIKU_ENTRY,
            {"provider_id": "gemini", "model_id": "gemini-3.1-flash-lite"},
            {"provider_id": "local", "model_id": "other-verifier-7b"},
        ]
    )
    loaded = RuntimeSettings.model_validate(data)
    declared = loaded.correction.review.automatic_add  # type: ignore[union-attr]
    policy = _placement_verification_policy(declared)
    assert policy.pass_policy == "independent"
    assert [(item.provider_id, item.model_id) for item in policy.verifiers] == [
        ("claude", "claude-haiku-5-5"),
        ("gemini", "gemini-3.1-flash-lite"),
        ("local", "other-verifier-7b"),
    ]
    off = payload()
    post_edit(off).update(pass_policy="unverified", verifiers=[])
    loaded_off = RuntimeSettings.model_validate(off)
    declared = loaded_off.correction.review.automatic_add  # type: ignore[union-attr]
    assert _placement_verification_policy(declared).pass_policy == "unverified"
    assert _placement_verification_policy(declared).verifiers == ()


@pytest.mark.parametrize(
    ("kinds", "expected"),
    [
        ([], frozenset()),
        (["global"], {"global"}),
        (["global", "attribute"], {"global", "attribute"}),
    ],
)
def test_non_default_not_applicable_kinds_reach_the_policy_and_the_verifier(
    kinds: list[str], expected: set[str]
) -> None:
    # T-PLACE-NA override test: the profile list is the one source of both the judge's kinds and
    # the kinds the verifier request offers the not_applicable answer on.
    from image_correction.candidate_coordinator import _placement_verification_policy

    data = payload()
    post_edit(data)["not_applicable_kinds"] = kinds
    loaded = RuntimeSettings.model_validate(data)
    declared = loaded.correction.review.automatic_add  # type: ignore[union-attr]
    assert _placement_verification_policy(declared).not_applicable_kinds == frozenset(expected)
    assert frozenset(declared.post_edit_verification.not_applicable_kinds) == frozenset(expected)


def test_every_committed_profile_with_automatic_add_lists_its_post_edit_verifiers() -> None:
    swept = []
    for path in sorted(tracked_configs(ROOT, "*.yaml")):
        if is_partial_overlay(path.relative_to(ROOT).as_posix()):
            continue
        raw = yaml.safe_load(path.read_text(encoding="utf-8"))
        review = (raw.get("correction") or {}).get("review") if isinstance(raw, dict) else None
        block = review.get("automatic_add") if isinstance(review, dict) else None
        if not isinstance(block, dict):
            continue
        swept.append(path.name)
        declared = block["post_edit_verification"]
        assert declared["pass_policy"] in ("unverified", "independent"), path
        assert bool(declared["verifiers"]) == (declared["pass_policy"] == "independent"), path
        # T-PLACE-NA: every committed profile declares the list, today's value is [global].
        assert declared["not_applicable_kinds"] == ["global"], path
    assert len(swept) >= len(PROFILES)


@pytest.mark.parametrize("path", PROFILES)
def test_a_verification_block_outside_the_verifier_list_fails_closed_with_a_named_reason(
    path: str,
) -> None:
    # F3 (QA round 1, PL-6/PL-18 refusal kept): no load-time relation between ``verification``
    # and the list; the mismatch ends G17 at run time with one closed reason, never a pass.
    from image_correction import placement_verification as pv
    from image_correction.candidate_coordinator import _placement_verification_policy

    loaded = RuntimeSettings.model_validate(payload(path))
    declared = loaded.correction.review.automatic_add  # type: ignore[union-attr]
    verification = loaded.verification
    if declared is None or verification is None or loaded.vlm is None:
        pytest.skip("profile has no automatic ADD block, verification block or planner role")
    policy = _placement_verification_policy(declared)
    planner = ("local", loaded.vlm.descriptor("planner").model_id)
    verifier = (verification.provider_id, verification.model_id)
    assert verifier not in {(item.provider_id, item.model_id) for item in policy.verifiers}
    same = pv.normalized_model_id(verifier[1]) == pv.normalized_model_id(planner[1])
    facts = pv.VerifierFacts(
        planner=planner,
        verifier=verifier,
        members=(verifier,),
        relation="same_model" if same else "same_provider_different_model",
        independent=not same,
        live=True,
        candidate_sha256="c" * 64,
    )
    checks = pv.CheckFacts(
        full_pass=True,
        trusted=True,
        decision_candidate_sha256="c" * 64,
        requirements=(("q0", "satisfied"),),
        preservation=("passed",),
        required_ids=("q0",),
        plan_bound=True,
    )
    judgement = pv.judge_placement_verification(
        policy=policy, placers=frozenset({planner}), verifier=facts, checks=checks
    )
    assert judgement.reasons == (
        pv.REASON_NOT_INDEPENDENT if same else pv.REASON_VERIFIER_NOT_LISTED,
    )


def test_placement_route_map_has_no_entry_count_ceiling_and_refuses_bad_ids() -> None:
    from image_correction.config import AutomaticAddSettings

    # Decision 315: the former 64-entry cap is gone; an unknown route is refused at load.
    many = {f"route-{index}": "boxes" for index in range(65)}
    assert AutomaticAddSettings.validate_route_ids(many) == many  # type: ignore[arg-type]
    for bad in ("FLUX", "../flux", "", "a" * 129):
        with pytest.raises(ValueError, match="route ID is invalid"):
            AutomaticAddSettings.validate_route_ids({bad: "boxes"})  # type: ignore[arg-type]
