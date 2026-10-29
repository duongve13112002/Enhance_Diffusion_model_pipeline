"""R3-EDIT-BATCHING (decision 301d, R-252): the per-editor edit batching settings.

Committed profiles are read as written; overrides and refusals change a validated dump of
``configs/dev.yaml``. CPU only, no provider.
"""

from __future__ import annotations

import copy
import math
import re
from pathlib import Path
from typing import Any

import pytest
from pydantic import ValidationError

from image_correction.config import (
    CorrectionEditBatchingSettings,
    RuntimeSettings,
    load_runtime_settings,
)
from tests.support.tracked_configs import tracked_configs
from tests.support.tracked_profiles import is_partial_overlay

ROOT = Path(__file__).resolve().parents[2]
PROFILES = sorted(
    path.relative_to(ROOT).as_posix()
    for path in tracked_configs(ROOT, "*.yaml")
    if not is_partial_overlay(path.relative_to(ROOT).as_posix())
    and re.search(r"^correction:", path.read_text(encoding="utf-8"), re.MULTILINE)
)
DEV_ROUTES = (
    "flux2-klein-global-images-edit",
    "flux2-klein-images-edit",
    "qwen-image-images-edit",
    "sdxl-images-edit",
)
# The user's default (decision 301d).
DEFAULT_MAXIMUM = 5


def dumped() -> dict[str, Any]:
    payload: dict[str, Any] = load_runtime_settings("configs/dev.yaml", ROOT).settings.model_dump(
        mode="python"
    )
    return payload


def block(payload: dict[str, Any]) -> dict[str, Any]:
    value: dict[str, Any] = payload["correction"]["edit_batching"]
    return value


def refuse(payload: dict[str, Any], match: str) -> None:
    with pytest.raises(ValidationError, match=match):
        RuntimeSettings.model_validate(payload)


def test_every_correction_profile_is_inventoried() -> None:
    assert "configs/dev.yaml" in PROFILES and "configs/linux-h200.yaml" in PROFILES
    assert len(PROFILES) >= 12


@pytest.mark.parametrize("path", PROFILES)
def test_every_correction_profile_batches_five_edits_per_verified_route(path: str) -> None:
    settings = load_runtime_settings(path, ROOT).settings
    correction = settings.correction
    assert correction is not None and correction.edit_batching is not None
    batching = correction.edit_batching
    assert batching.mode == "batched"
    assert batching.max_edits_per_request_by_route == dict.fromkeys(
        correction.technical_verification, DEFAULT_MAXIMUM
    )
    for route in correction.candidate_policy.route_chain:
        assert batching.max_edits_for(route) == DEFAULT_MAXIMUM
    service = correction.service
    assert (
        service.support_timeout_seconds
        + 2 * 2 * batching.pass_timeout_seconds
        + service.cleanup_timeout_seconds
        <= service.candidate_timeout_seconds
    )


def test_the_dev_profile_keys_every_verified_route() -> None:
    settings = load_runtime_settings("configs/dev.yaml", ROOT).settings
    assert settings.correction is not None and settings.correction.edit_batching is not None
    assert tuple(sorted(settings.correction.edit_batching.max_edits_per_request_by_route)) == (
        DEV_ROUTES
    )


@pytest.mark.parametrize("mode", ["batched", "one_pass", "sequential"])
def test_a_non_default_override_reaches_the_settings(mode: str) -> None:
    payload = dumped()
    block(payload).update(
        {
            "mode": mode,
            "max_edits_per_request_by_route": {
                route: index + 1 for index, route in enumerate(DEV_ROUTES)
            },
            "pass_timeout_seconds": 180.0,
        }
    )
    if mode == "sequential":
        # The automatic ADD mode must agree (validated below).
        payload["correction"]["review"]["automatic_add"]["multi_kind_mode"] = "sequential"
    correction = RuntimeSettings.model_validate(payload).correction
    assert correction is not None and correction.edit_batching is not None
    batching = correction.edit_batching
    assert (batching.mode, batching.pass_timeout_seconds) == (mode, 180.0)
    assert [batching.max_edits_for(route) for route in DEV_ROUTES] == [1, 2, 3, 4]


@pytest.mark.parametrize("edits", [64, 65, 10**9, 10**400])
def test_a_route_maximum_has_no_source_ceiling(edits: int) -> None:
    payload = dumped()
    block(payload)["max_edits_per_request_by_route"][DEV_ROUTES[0]] = edits
    RuntimeSettings.model_validate(payload)


@pytest.mark.parametrize("edits", [0, -1, True, 1.5])
def test_a_route_maximum_below_its_floor_is_refused(edits: object) -> None:
    payload = dumped()
    block(payload)["max_edits_per_request_by_route"][DEV_ROUTES[0]] = edits
    refuse(payload, "max_edits_per_request_by_route")


@pytest.mark.parametrize("field", ["mode", "max_edits_per_request_by_route"])
def test_a_missing_setting_is_refused_never_defaulted(field: str) -> None:
    payload = dumped()
    del block(payload)[field]
    refuse(payload, "must declare every setting")


def test_a_missing_timeout_is_refused_never_defaulted() -> None:
    payload = dumped()
    del block(payload)["pass_timeout_seconds"]
    refuse(payload, "must declare every setting")


@pytest.mark.parametrize(
    ("field", "value", "match"),
    [
        ("mode", "parallel", "mode"),
        ("mode", None, "mode"),
        ("pass_timeout_seconds", 0.0, "pass_timeout_seconds"),
        ("pass_timeout_seconds", -1.0, "pass_timeout_seconds"),
        ("pass_timeout_seconds", math.inf, "pass_timeout_seconds"),
        ("pass_timeout_seconds", math.nan, "pass_timeout_seconds"),
        ("pass_timeout_seconds", "270", "pass_timeout_seconds"),
        ("unknown_setting", 1, "unknown_setting"),
        # R-248: the pass count has no product cap; a stale key is refused, never ignored.
        ("max_passes", 2, "max_passes"),
    ],
)
def test_invalid_block_values_are_refused(field: str, value: object, match: str) -> None:
    payload = dumped()
    block(payload)[field] = value
    refuse(payload, match)


@pytest.mark.parametrize("seconds", [7_200.5, 1e18])
def test_a_pass_timeout_is_limited_only_by_the_candidate_deadline(seconds: float) -> None:
    # No field ceiling: the profile relation (the shortest chain must fit) is the only refusal.
    payload = dumped()
    block(payload)["pass_timeout_seconds"] = seconds
    refuse(payload, "cannot fit candidate deadline")


@pytest.mark.parametrize("value", [0, -1, True, 5.0, "5", None])
def test_an_invalid_route_maximum_is_refused(value: object) -> None:
    payload = dumped()
    block(payload)["max_edits_per_request_by_route"][DEV_ROUTES[1]] = value
    refuse(payload, "max_edits_per_request_by_route")


@pytest.mark.parametrize(
    ("routes", "match"),
    [
        # A verified route without its own maximum would need a hidden default.
        (dict.fromkeys(DEV_ROUTES[1:], 5), "exactly the verified routes"),
        # An entry for an unknown route would be an ignored setting.
        ({**dict.fromkeys(DEV_ROUTES, 5), "no-such-route": 5}, "exactly the verified routes"),
        ({**dict.fromkeys(DEV_ROUTES, 5), "FLUX": 5}, "route ID is invalid"),
        ({**dict.fromkeys(DEV_ROUTES, 5), "../flux": 5}, "route ID is invalid"),
        ({}, "max_edits_per_request_by_route"),
        ({f"route-{index}": 5 for index in range(65)}, "max_edits_per_request_by_route"),
    ],
)
def test_the_route_map_must_name_exactly_the_verified_routes(
    routes: dict[str, int], match: str
) -> None:
    payload = dumped()
    block(payload)["max_edits_per_request_by_route"] = routes
    refuse(payload, match)


def test_the_shortest_chain_must_fit_the_candidate_deadline_at_the_exact_bound() -> None:
    # dev: support 300 + 2 x 2 passes (the shortest chain) x 270 + cleanup 20 = 1400 =
    # the candidate timeout; a longer chain is refused at run time by its real deadline.
    payload = dumped()
    service = payload["correction"]["service"]
    batching = block(payload)
    assert (
        service["support_timeout_seconds"]
        + 2 * 2 * batching["pass_timeout_seconds"]
        + service["cleanup_timeout_seconds"]
        == service["candidate_timeout_seconds"]
    )
    RuntimeSettings.model_validate(payload)
    changed = copy.deepcopy(payload)
    block(changed)["pass_timeout_seconds"] = 270.001
    refuse(changed, "shortest chain and final verification cannot fit candidate deadline")


@pytest.mark.parametrize(
    ("batching_mode", "add_mode"),
    [("sequential", "one_pass"), ("batched", "sequential"), ("one_pass", "sequential")],
)
def test_the_automatic_add_sequential_mode_must_match(batching_mode: str, add_mode: str) -> None:
    payload = dumped()
    block(payload)["mode"] = batching_mode
    payload["correction"]["review"]["automatic_add"]["multi_kind_mode"] = add_mode
    refuse(payload, "must match edit batching mode sequential")


def test_an_absent_block_keeps_one_request_and_is_left_out_of_the_dump() -> None:
    payload = dumped()
    del payload["correction"]["edit_batching"]
    settings = RuntimeSettings.model_validate(payload)
    assert settings.correction is not None and settings.correction.edit_batching is None
    assert "edit_batching" not in settings.model_dump(mode="python")["correction"]


def test_a_route_without_a_maximum_gets_no_default() -> None:
    batching = CorrectionEditBatchingSettings.model_validate(
        {
            "mode": "batched",
            "max_edits_per_request_by_route": {"route-a": 2},
            "pass_timeout_seconds": 10.0,
        }
    )
    assert batching.max_edits_for("route-a") == 2
    with pytest.raises(ValueError, match="no maximum for this editor route"):
        batching.max_edits_for("route-b")
