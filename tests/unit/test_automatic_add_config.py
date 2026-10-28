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
    "count_reading",
    "multi_kind_mode",
    "max_placement_context_bytes",
    "review_page_enabled",
    "review_page_name",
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
    assert declared.count_reading == "vlm_reading"
    assert declared.multi_kind_mode == "one_pass"
    assert declared.max_placement_context_bytes == 4096
    assert declared.review_page_enabled is True
    assert declared.review_page_name == "add-review.html"


def test_every_automatic_review_profile_adds_several_objects_through_the_reading_planner() -> None:
    # R3-POLICY-CHOICES (decision 319(1)): several objects per edit stay the default, since
    # the closed grammar places one group per audit (invariant I1).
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
        assert block["count_reading"] == "vlm_reading", path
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
        ("min_aspect", 1.5),
        ("max_aspect", 0.5),
        ("max_aspect", float("nan")),
        ("max_aspect", float("inf")),
        ("ordinal_requests", 1),
        ("ordinal_requests", "true"),
        ("count_reading", "VLM_READING"),
        ("count_reading", "any_language"),
        ("count_reading", True),
        ("count_reading", None),
        ("multi_kind_mode", "SEQUENTIAL"),
        ("multi_kind_mode", "parallel"),
        ("multi_kind_mode", None),
        ("max_placement_context_bytes", 255),
        ("max_placement_context_bytes", "4096"),
        ("max_placement_context_bytes", 4096.0),
        ("max_placement_context_bytes", None),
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
    automatic_add(data)["max_placement_context_bytes"] = size
    automatic_add(data)["count_reading"] = "vlm_reading"
    review = RuntimeSettings.model_validate(data).correction.review  # type: ignore[union-attr]
    declared = review.automatic_add
    assert declared.max_placement_context_bytes == size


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
        count_reading="closed_grammar",
        max_placement_context_bytes=None,
        review_page_enabled=False,
        review_page_name="other-page.html",
    )
    # The closed grammar places one object kind (I1, decision 282b).
    data["placement_planning"]["max_placements_per_audit"] = 1
    loaded = RuntimeSettings.model_validate(data)
    assert loaded.correction is not None
    declared = loaded.correction.review.automatic_add
    assert declared is not None
    assert (declared.min_area_fraction, declared.max_area_fraction) == (0.01, 0.2)
    assert (declared.min_aspect, declared.max_aspect) == (0.5, 2.0)
    assert declared.ordinal_requests is False
    assert declared.count_reading == "closed_grammar"
    assert declared.review_page_enabled is False
    assert declared.review_page_name == "other-page.html"


def test_closed_grammar_refuses_a_context_byte_bound() -> None:
    data = payload()
    automatic_add(data).update(count_reading="closed_grammar", max_placement_context_bytes=4096)
    data["placement_planning"]["max_placements_per_audit"] = 1
    with pytest.raises(ValueError, match="required for vlm_reading and null for closed_grammar"):
        RuntimeSettings.model_validate(data)


def test_the_context_byte_bound_override_reaches_the_settings() -> None:
    data = payload()
    automatic_add(data)["max_placement_context_bytes"] = 8192
    loaded = RuntimeSettings.model_validate(data)
    assert loaded.correction is not None
    declared = loaded.correction.review.automatic_add
    assert declared is not None and declared.max_placement_context_bytes == 8192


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


def test_sequential_mode_requires_the_count_reading() -> None:
    data = _with_multipass(payload(), 3)
    automatic_add(data).update(
        multi_kind_mode="sequential",
        count_reading="closed_grammar",
        max_placement_context_bytes=None,
    )
    data["placement_planning"]["max_placements_per_audit"] = 1
    with pytest.raises(ValueError, match="sequential multi-kind mode requires vlm_reading"):
        RuntimeSettings.model_validate(data)


def test_the_object_kind_setting_stays_one_with_the_count_reading() -> None:
    # I1 holds for the F4 path and the closed grammar; the reading planner ignores it.
    data = payload()
    assert data["placement_planning"]["max_placements_per_audit"] == 1
    assert automatic_add(data)["count_reading"] == "vlm_reading"
    data["placement_planning"]["max_placements_per_audit"] = 2
    with pytest.raises(ValueError, match="is not implemented"):
        RuntimeSettings.model_validate(data)


def test_profiles_without_the_block_keep_automatic_add_off() -> None:
    data = payload()
    del data["correction"]["review"]["automatic_add"]
    data["placement_planning"]["max_placements_per_audit"] = 1
    loaded = RuntimeSettings.model_validate(data)
    assert loaded.correction is not None and loaded.correction.review.automatic_add is None
