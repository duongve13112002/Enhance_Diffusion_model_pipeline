"""R3-MASKFREE-ROUTES (decision 299c): the per-editor ADD placement default.

Requirements: R-193, R-194, R-195, R-235. ``placement_mode_by_route`` maps a configured
editor route to ``boxes`` or ``editor_placed``; the first ordered route (a placement job runs
that route alone) resolves the deployment mode through ``CorrectionSettings.editor_placed_mode``.
An entry is a preference, never a capability: route eligibility stays with the qualified
capability (``test_editor_placed_routes``). Committed profiles are read as written; overrides
change a validated dump.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
from pydantic import ValidationError

from image_correction.config import (
    AutomaticAddSettings,
    RuntimeSettings,
    load_runtime_settings,
)
from image_correction.editor_placed_exterior import editor_placed_verification

ROOT = Path(__file__).resolve().parents[2]
FLUX_NATIVE = "flux2-klein-images-edit"
FLUX_GLOBAL = "flux2-klein-global-images-edit"
QWEN_DEV = ("qwen-image-images-edit", "qwen-image-base-images-edit", "qwen-image-2048-images-edit")
H200_FLUX = "flux2-klein-4b-images-edit"
H200_QWEN = "qwen-image-2.1-images-edit"
# test-only: a deadline inside the candidate timeout of configs/dev.yaml (1400 s).
TIMEOUT = 45.0


def dumped(path: str = "configs/dev.yaml") -> dict[str, Any]:
    return load_runtime_settings(path, ROOT).settings.model_dump(mode="python")


def add_block(payload: dict[str, Any]) -> dict[str, Any]:
    block: dict[str, Any] = payload["correction"]["review"]["automatic_add"]
    return block


def refuse(payload: dict[str, Any], match: str) -> None:
    with pytest.raises(ValidationError, match=match):
        RuntimeSettings.model_validate(payload)


@pytest.mark.parametrize(
    ("path", "mapped", "unmapped"),
    [
        ("configs/dev.yaml", (FLUX_GLOBAL, *QWEN_DEV), (FLUX_NATIVE, "sdxl-images-edit")),
        ("configs/linux-h200.yaml", (H200_FLUX, H200_QWEN), ("sdxl-images-edit",)),
    ],
)
def test_committed_profiles_default_flux_and_qwen_to_editor_placed_only(
    path: str, mapped: tuple[str, ...], unmapped: tuple[str, ...]
) -> None:
    settings = load_runtime_settings(path, ROOT).settings
    assert settings.correction is not None
    automatic = settings.correction.review.automatic_add
    assert automatic is not None
    assert automatic.placement_mode == "boxes"
    assert automatic.placement_mode_by_route == dict.fromkeys(mapped, "editor_placed")
    for route in mapped:
        assert automatic.editor_placed_for(route)
    for route in unmapped:
        assert route in settings.editor.services and not automatic.editor_placed_for(route)
    # Decision 291a: the pass policy is not flipped by the per-editor default.
    assert automatic.editor_placed is not None
    assert automatic.editor_placed.pass_policy == "unverified"
    # Neither committed profile orders a mapped route first (they are unqualified or absent
    # from the order), so the deployment places by boxes and never falls back silently.
    assert not settings.correction.editor_placed_mode
    assert settings.correction.candidate_policy.ordered_service_ids[0] not in mapped


def test_the_h200_mask_free_routes_send_no_mask_and_stay_unqualified() -> None:
    settings = load_runtime_settings("configs/linux-h200.yaml", ROOT).settings
    for route in (H200_FLUX, H200_QWEN):
        images = settings.editor.openai_images_for_route(route)
        assert images is not None
        assert images.mask_encoding == "none"
        assert images.production_qualification == "none"
        assert not settings.editor.services[route].production_eligible


def test_the_entry_resolves_by_the_first_ordered_route() -> None:
    settings = load_runtime_settings("configs/dev.yaml", ROOT).settings
    correction = settings.correction
    assert correction is not None
    for first, expected in ((QWEN_DEV[0], True), (FLUX_NATIVE, False)):
        policy = correction.candidate_policy.model_copy(update={"ordered_service_ids": (first,)})
        assert (
            correction.model_copy(update={"candidate_policy": policy}).editor_placed_mode
            is expected
        )
    # Only the first of several ordered routes decides, whichever side the mapped one is on.
    for ordered, expected in (
        ((QWEN_DEV[0], FLUX_NATIVE), True),
        ((FLUX_NATIVE, QWEN_DEV[0]), False),
    ):
        policy = correction.candidate_policy.model_copy(update={"ordered_service_ids": ordered})
        assert (
            correction.model_copy(update={"candidate_policy": policy}).editor_placed_mode
            is expected
        )
    # A mapped route that is not first never decides: only the first ordered route runs.
    policy = correction.candidate_policy.model_copy(
        update={"ordered_service_ids": (FLUX_NATIVE,), "fallback_service_ids": (QWEN_DEV[0],)}
    )
    assert not correction.model_copy(update={"candidate_policy": policy}).editor_placed_mode


def test_a_route_entry_overrides_the_profile_mode_in_both_directions() -> None:
    payload = dumped()
    add_block(payload)["placement_mode"] = "editor_placed"
    add_block(payload)["placement_mode_by_route"] = {FLUX_NATIVE: "boxes"}
    settings = RuntimeSettings.model_validate(payload)
    assert settings.correction is not None
    assert settings.correction.editor_placed_mode is False
    # The profile mode answers for an unmapped primary route.
    add_block(payload)["placement_mode_by_route"] = {QWEN_DEV[0]: "boxes"}
    correction = RuntimeSettings.model_validate(payload).correction
    assert correction is not None and correction.editor_placed_mode


@pytest.mark.parametrize("policy", ["unverified", "visual"])
def test_a_non_default_entry_reaches_the_verification(policy: str) -> None:
    payload = dumped()
    add_block(payload)["placement_mode_by_route"] = {FLUX_NATIVE: "editor_placed"}
    add_block(payload)["editor_placed"] = {"timeout_seconds": TIMEOUT, "pass_policy": policy}
    settings = RuntimeSettings.model_validate(payload)
    assert settings.correction is not None and settings.correction.editor_placed_mode
    verification = editor_placed_verification(settings, None)
    assert verification is not None
    assert (verification.policy, verification.timeout_seconds) == (policy, TIMEOUT)


def test_an_empty_map_is_declared_in_the_dump_and_the_frozen_behaviour_holds() -> None:
    payload = dumped()
    add_block(payload)["placement_mode_by_route"] = {}
    add_block(payload)["editor_placed"] = None
    settings = RuntimeSettings.model_validate(payload)
    assert settings.correction is not None and not settings.correction.editor_placed_mode
    assert add_block(settings.model_dump(mode="python"))["placement_mode_by_route"] == {}
    # R-255: a stored dump that predates the key is refused, not silently defaulted.
    del add_block(payload)["placement_mode_by_route"]
    with pytest.raises(ValueError, match="declare every setting explicitly"):
        RuntimeSettings.model_validate(payload)


@pytest.mark.parametrize(
    ("entries", "match"),
    [
        ({"no-such-route": "editor_placed"}, "unknown editor route"),
        ({"FLUX": "editor_placed"}, "route ID is invalid"),
        ({"../flux": "editor_placed"}, "route ID is invalid"),
        ({FLUX_NATIVE: "anywhere"}, "placement_mode_by_route"),
        ({FLUX_NATIVE: None}, "placement_mode_by_route"),
    ],
)
def test_an_invalid_entry_is_refused_not_ignored(entries: dict[str, Any], match: str) -> None:
    payload = dumped()
    add_block(payload)["placement_mode_by_route"] = entries
    refuse(payload, match)


def test_the_route_map_has_no_source_size_ceiling() -> None:
    block = add_block(dumped())
    block["placement_mode_by_route"].update({f"route-{index}": "boxes" for index in range(65)})
    configured = AutomaticAddSettings.model_validate(block)
    assert all(
        configured.placement_mode_by_route[f"route-{index}"] == "boxes" for index in range(65)
    )


def test_the_block_deadline_is_checked_while_the_entry_is_inert() -> None:
    # The Qwen routes are not first in dev, yet reordering would make the deadline binding.
    payload = dumped()
    add_block(payload)["editor_placed"]["timeout_seconds"] = 1_400.5
    refuse(payload, "cannot exceed the candidate timeout")


@pytest.mark.parametrize(
    ("change", "match"),
    [
        ({"placement_fallback": "replan"}, "replan requires boxes"),
        ({"multi_kind_mode": "sequential"}, "requires multi_kind_mode one_pass"),
    ],
)
def test_a_resolved_editor_placed_primary_refuses_incompatible_settings(
    change: dict[str, Any], match: str
) -> None:
    payload = dumped()
    add_block(payload)["placement_mode_by_route"] = {FLUX_NATIVE: "editor_placed"}
    add_block(payload).update(change)
    if change.get("multi_kind_mode") == "sequential":
        # Decision 301d: the batching mode matches, so the editor-placed rule is the refusal.
        payload["correction"]["edit_batching"]["mode"] = "sequential"
    refuse(payload, match)


def test_an_inert_entry_does_not_constrain_a_boxes_deployment() -> None:
    payload = dumped()
    add_block(payload)["enabled"] = False
    settings = RuntimeSettings.model_validate(payload)
    assert settings.correction is not None
    automatic = settings.correction.review.automatic_add
    assert automatic is not None and not automatic.editor_placed_for(QWEN_DEV[0])
    assert not settings.correction.editor_placed_mode


def test_the_declaration_helper_names_the_profile_mode_and_any_entry() -> None:
    base: dict[str, Any] = {
        "enabled": True,
        "min_area_fraction": 0.01,
        "max_area_fraction": 0.2,
        "min_aspect": 0.5,
        "max_aspect": 2.0,
        "ordinal_requests": False,
        "multi_kind_mode": "one_pass",
        "review_page_enabled": False,
        "review_page_name": "page.html",
        "placement_mode": "boxes",
        "placement_fallback": "primary_only",
        "placement_mode_by_route": {},
        "editor_placed": None,
        "post_edit_verification": {
            "pass_policy": "independent",
            "verifiers": [{"provider_id": "claude", "model_id": "claude-haiku-5-5"}],
            "not_applicable_kinds": ["global"],
        },
    }
    block = {"timeout_seconds": 1.0, "pass_policy": "unverified"}
    assert not AutomaticAddSettings.model_validate(base).declares_editor_placed
    mapped = AutomaticAddSettings.model_validate(
        {**base, "placement_mode_by_route": {"a": "editor_placed"}, "editor_placed": block}
    )
    assert mapped.declares_editor_placed and mapped.editor_placed_for("a")
    assert not mapped.editor_placed_for("b")
