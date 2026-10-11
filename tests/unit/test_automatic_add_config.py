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
    "review_page_enabled",
    "review_page_name",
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
    assert set(block) == set(FIELDS)
    settings = load_runtime_settings(path, ROOT).settings
    assert settings.correction is not None
    declared = settings.correction.review.automatic_add
    assert declared is not None and declared.enabled is True
    assert (declared.min_area_fraction, declared.max_area_fraction) == (0.002, 0.25)
    assert (declared.min_aspect, declared.max_aspect) == (0.25, 4.0)
    assert declared.ordinal_requests is True
    assert declared.review_page_enabled is True
    assert declared.review_page_name == "add-review.html"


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
        ("max_aspect", 1_001.0),
        ("ordinal_requests", 1),
        ("ordinal_requests", "true"),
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


def test_the_minimum_area_must_stay_below_the_maximum() -> None:
    data = payload()
    automatic_add(data).update(min_area_fraction=0.2, max_area_fraction=0.2)
    with pytest.raises(ValueError, match="minimum area must be below the maximum"):
        RuntimeSettings.model_validate(data)


def test_automatic_add_requires_review_mode_automatic() -> None:
    data = payload()
    review = data["correction"]["review"]
    review["mode"] = "always_review"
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


def test_profiles_without_the_block_keep_automatic_add_off() -> None:
    data = payload()
    del data["correction"]["review"]["automatic_add"]
    loaded = RuntimeSettings.model_validate(data)
    assert loaded.correction is not None and loaded.correction.review.automatic_add is None
