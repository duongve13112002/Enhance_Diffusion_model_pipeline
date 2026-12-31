"""Configuration tests for the explicit per-route preservation strategy (R2 WP11)."""

from __future__ import annotations

import copy
from dataclasses import replace
from pathlib import Path

import pytest
import yaml

from image_correction.config import (
    ResolvedRuntimeSettings,
    RuntimeSettings,
    load_runtime_settings,
)
from image_correction.correction_composition import technical_profiles_from_runtime
from image_correction.deterministic_composite import (
    MAX_PNG_COMPRESS_LEVEL,
    CandidateColorMetadata,
    PreservationStrategyName,
)
from tests.support.tracked_configs import tracked_configs

ROOT = Path(__file__).resolve().parents[2]
# R-024/R-172 (decision 203a): Qwen and FLUX.2 Klein routes are native_only and SDXL keeps
# the composite, so dev mixes both; H200 composites SDXL (decision 203a, FIX-282).
# tests/unit/test_native_only_routes.py owns the full
# strategy and drift-mode table. The SGLang Qwen example refuses validation since P3
# (tests/support/tracked_profiles.py).
COMPOSITE_PROFILES = {
    "configs/dev.yaml": (
        {
            "flux2-klein-images-edit",
            # Decision 299c: the mask-free global route has its own native_only entry.
            "flux2-klein-global-images-edit",
            "sdxl-images-edit",
            "qwen-image-images-edit",
        },
        {"sdxl-images-edit"},
    ),
    "configs/linux-h200.yaml": ({"sdxl-images-edit"}, {"sdxl-images-edit"}),
}
NATIVE_PROFILES = (
    "configs/external-vllm-omni-flux2-klein-9b.example.yaml",
    "configs/external-vllm-omni-flux2-klein.example.yaml",
    "configs/r1-c06-three-route-evaluation.example.yaml",
    "configs/r1-gemini-planner-e2e.example.yaml",
    "configs/r1-private-flux-evaluation.example.yaml",
    "configs/r1-white-mug-e2e.example.yaml",
)
# The managed SDXL route writes untagged PNGs (P3-A).
# H200 SDXL colour output is not measured yet, so only the post-call comparison applies.
COMPOSITE_COLOR = {"configs/dev.yaml": "untagged", "configs/linux-h200.yaml": "undeclared"}


def _payload(path: str = "configs/dev.yaml") -> dict[str, object]:
    return load_runtime_settings(path, ROOT).settings.model_dump(mode="python")


def _preservation(payload: dict[str, object]) -> dict[str, dict[str, object]]:
    correction = payload["correction"]
    assert isinstance(correction, dict)
    preservation = correction["preservation"]
    assert isinstance(preservation, dict)
    return preservation


def _resolved(settings: RuntimeSettings) -> ResolvedRuntimeSettings:
    return replace(load_runtime_settings("configs/dev.yaml", ROOT), settings=settings)


@pytest.mark.parametrize("path", sorted(COMPOSITE_PROFILES))
def test_mixed_profiles_name_every_route_explicitly(path: str) -> None:
    resolved = load_runtime_settings(path, ROOT)
    correction = resolved.settings.correction
    assert correction is not None
    assert set(correction.preservation) == set(correction.technical_verification)
    all_routes, composite_routes = COMPOSITE_PROFILES[path]
    assert set(correction.preservation) == all_routes
    profiles = technical_profiles_from_runtime(resolved)
    for route, settings in correction.preservation.items():
        if route not in composite_routes:
            assert settings.strategy == "native_only"
            assert not profiles[route].preservation.is_composite
            continue
        assert settings.strategy == "deterministic_composite"
        assert settings.inner_feather_px == 0 and settings.png_compress_level == 6
        assert settings.max_feather_pixel_passes == 1_073_741_824
        assert settings.candidate_color_metadata == COMPOSITE_COLOR[path]
        strategy = profiles[route].preservation
        assert strategy.name is PreservationStrategyName.DETERMINISTIC_COMPOSITE
        technical = correction.technical_verification[route]
        assert strategy.max_final_bytes == technical.max_candidate_bytes
        assert strategy.max_image_pixels == technical.max_image_pixels


@pytest.mark.parametrize("path", NATIVE_PROFILES)
def test_native_profiles_stay_native_only(path: str) -> None:
    resolved = load_runtime_settings(path, ROOT)
    correction = resolved.settings.correction
    assert correction is not None
    assert {item.strategy for item in correction.preservation.values()} == {"native_only"}
    for strategy in (
        item.preservation for item in technical_profiles_from_runtime(resolved).values()
    ):
        assert not strategy.is_composite
        assert strategy.candidate_color_metadata is None


def test_non_default_feather_and_compression_reach_the_route_strategy() -> None:
    payload = _payload()
    _preservation(payload)["sdxl-images-edit"].update(inner_feather_px=8, png_compress_level=9)
    settings = RuntimeSettings.model_validate(payload)
    strategy = technical_profiles_from_runtime(_resolved(settings))["sdxl-images-edit"].preservation
    assert (strategy.inner_feather_px, strategy.png_compress_level) == (8, 9)
    # A per-route override leaves the other routes untouched (a native route has none).
    other = technical_profiles_from_runtime(_resolved(settings))[
        "flux2-klein-images-edit"
    ].preservation
    assert not other.is_composite
    assert (other.inner_feather_px, other.png_compress_level) == (None, None)


_KEEP_UNCHANGED = {
    "enabled": True,
    "difference_threshold": 15.0,
    "blur_sigma": 8.0,
    "transition_width": 60.0,
    "color_match": True,
    "max_global_restored_fraction": 0.0,
    "global_edit_policy": "skip_restore",
    "request_override": "allow",
}

NATIVE_ENTRY: dict[str, object] = {
    "keep_unchanged": _KEEP_UNCHANGED,
    "mask_dilation_px": 0,
    "mask_dilation_scope": "all",
    "max_resolution": None,
    "strategy": "native_only",
    "inner_feather_px": None,
    "png_compress_level": None,
    "max_feather_pixel_passes": None,
    "candidate_color_metadata": None,
    "restore_resample": None,
    "source_resample": None,
}


def test_candidate_color_metadata_reaches_the_route_strategy() -> None:
    # dev declares its composite SDXL route untagged (R2 WP12-A0 P3-A, pending review).
    payload = _payload()
    settings = RuntimeSettings.model_validate(payload)
    profiles = technical_profiles_from_runtime(_resolved(settings))
    assert profiles["sdxl-images-edit"].preservation.candidate_color_metadata is (
        CandidateColorMetadata.UNTAGGED
    )
    # A non-default per-route override reaches only that route.
    payload = _payload()
    _preservation(payload)["sdxl-images-edit"]["candidate_color_metadata"] = "undeclared"
    settings = RuntimeSettings.model_validate(payload)
    profiles = technical_profiles_from_runtime(_resolved(settings))
    assert profiles["sdxl-images-edit"].preservation.candidate_color_metadata is (
        CandidateColorMetadata.UNDECLARED
    )
    # A native_only route carries no colour declaration.
    assert profiles["flux2-klein-images-edit"].preservation.candidate_color_metadata is None


def test_restore_resample_override_reaches_only_its_route_and_native_refuses_it() -> None:
    payload = _payload()
    _preservation(payload)["sdxl-images-edit"]["restore_resample"] = "lanczos"
    settings = RuntimeSettings.model_validate(payload)
    profiles = technical_profiles_from_runtime(_resolved(settings))
    assert profiles["sdxl-images-edit"].preservation.restore_resample == "lanczos"
    assert profiles["flux2-klein-images-edit"].preservation.restore_resample is None
    payload = _payload()
    _preservation(payload)["flux2-klein-images-edit"]["restore_resample"] = "bicubic"
    with pytest.raises(ValueError, match="native_only preservation must set composite"):
        RuntimeSettings.model_validate(payload)


COMPOSITE_ENTRY: dict[str, object] = {
    "keep_unchanged": _KEEP_UNCHANGED,
    "mask_dilation_px": 0,
    "mask_dilation_scope": "all",
    "max_resolution": None,
    "strategy": "deterministic_composite",
    "inner_feather_px": 0,
    "png_compress_level": 6,
    "max_feather_pixel_passes": 1_073_741_824,
    "candidate_color_metadata": "untagged",
    "restore_resample": "bicubic",
    "source_resample": "bicubic",
}


def test_a_route_can_be_switched_back_to_native_only_by_configuration() -> None:
    payload = _payload()
    _preservation(payload)["sdxl-images-edit"] = dict(NATIVE_ENTRY)
    settings = RuntimeSettings.model_validate(payload)
    strategy = technical_profiles_from_runtime(_resolved(settings))["sdxl-images-edit"].preservation
    assert strategy.name is PreservationStrategyName.NATIVE_ONLY


@pytest.mark.parametrize(
    "route_id", ["qwen-image-images-edit", "flux2-klein-images-edit", "sdxl-images-edit"]
)
def test_ordered_routes_may_mix_preservation_strategies(route_id: str) -> None:
    # R-025 (decisions 156 and 203a) replaced the decision-114 one-strategy chain rule:
    # flipping any one ordered route to the other strategy is admitted on its own entry.
    payload = _payload()
    before = {key: item["strategy"] for key, item in _preservation(payload).items()}
    flipped = (
        "native_only"
        if before[route_id] == "deterministic_composite"
        else "deterministic_composite"
    )
    _preservation(payload)[route_id] = dict(
        NATIVE_ENTRY if flipped == "native_only" else COMPOSITE_ENTRY
    )
    settings = RuntimeSettings.model_validate(payload)
    assert settings.correction is not None
    after = {key: item.strategy for key, item in settings.correction.preservation.items()}
    assert after[route_id] != before[route_id]
    assert {key: value for key, value in after.items() if key != route_id} == {
        key: value for key, value in before.items() if key != route_id
    }


def test_automatic_review_loads_for_composite_routes() -> None:
    payload = _payload()
    correction = payload["correction"]
    assert isinstance(correction, dict)
    correction["review"]["mode"] = "automatic"
    resolved = _resolved(RuntimeSettings.model_validate(payload))
    assert resolved.settings.correction is not None
    assert resolved.settings.correction.review.mode == "automatic"
    from image_correction.candidate_coordinator import candidate_settings_from_runtime

    assert candidate_settings_from_runtime(resolved).review_mode.value == "automatic"


def test_feather_work_is_bounded_by_max_feather_pixel_passes() -> None:
    # dev: 67,108,864 pixels and a 2^30 budget admit a feather of at most 16.
    payload = _payload()
    _preservation(payload)["sdxl-images-edit"]["inner_feather_px"] = 16
    RuntimeSettings.model_validate(payload)
    payload = _payload()
    _preservation(payload)["sdxl-images-edit"]["inner_feather_px"] = 17
    with pytest.raises(ValueError, match="exceeds max_feather_pixel_passes"):
        RuntimeSettings.model_validate(payload)
    # A larger explicit budget admits a band wider than any former source ceiling (64 pixels),
    # and a budget above the former 2**34-scale cap; the value reaches no route default.
    wide = 1_000
    payload = _payload()
    _preservation(payload)["sdxl-images-edit"].update(
        inner_feather_px=wide,
        max_feather_pixel_passes=wide * 67_108_864,
    )
    settings = RuntimeSettings.model_validate(payload)
    correction = settings.correction
    assert correction is not None
    assert correction.preservation["sdxl-images-edit"].inner_feather_px == wide
    assert correction.preservation["sdxl-images-edit"].max_feather_pixel_passes == (
        wide * 67_108_864
    )
    huge = 10**30
    payload = _payload()
    _preservation(payload)["sdxl-images-edit"].update(
        inner_feather_px=1, max_feather_pixel_passes=huge
    )
    settings = RuntimeSettings.model_validate(payload)
    assert settings.correction is not None
    assert settings.correction.preservation["sdxl-images-edit"].max_feather_pixel_passes == huge


@pytest.mark.parametrize(
    ("updates", "message"),
    [
        ({"strategy": "composite"}, "strategy"),
        ({"inner_feather_px": -1}, "inner_feather_px"),
        ({"inner_feather_px": True}, "inner_feather_px"),
        ({"inner_feather_px": 1.0}, "inner_feather_px"),
        ({"png_compress_level": MAX_PNG_COMPRESS_LEVEL + 1}, "png_compress_level"),
        ({"max_feather_pixel_passes": -1}, "max_feather_pixel_passes"),
        ({"max_feather_pixel_passes": 1.0}, "max_feather_pixel_passes"),
        ({"inner_feather_px": None}, "requires inner_feather_px"),
        ({"png_compress_level": None}, "requires inner_feather_px"),
        ({"max_feather_pixel_passes": None}, "requires inner_feather_px"),
        ({"candidate_color_metadata": None}, "candidate_color_metadata"),
        ({"candidate_color_metadata": "srgb"}, "candidate_color_metadata"),
        ({"candidate_color_metadata": True}, "candidate_color_metadata"),
        ({"restore_resample": None}, "restore_resample"),
        ({"restore_resample": "nearest"}, "restore_resample"),
        ({"restore_resample": "BICUBIC"}, "restore_resample"),
        ({"strategy": "native_only"}, "must set composite settings to null"),
        ({"unknown": 1}, "unknown"),
    ],
)
def test_invalid_route_strategy_settings_fail(updates: dict[str, object], message: str) -> None:
    payload = _payload()
    _preservation(payload)["sdxl-images-edit"].update(updates)
    with pytest.raises(ValueError, match=message):
        RuntimeSettings.model_validate(payload)


def test_tracked_profiles_declare_no_transform_by_default() -> None:
    # R2 WP12-A2 decisions 30 and 35: dev keeps 0 and null; every route declares both.
    for path in (*COMPOSITE_PROFILES, *NATIVE_PROFILES):
        correction = load_runtime_settings(path, ROOT).settings.correction
        assert correction is not None
        for settings in correction.preservation.values():
            assert settings.mask_dilation_px == 0 and settings.max_resolution is None
            assert {"mask_dilation_px", "max_resolution"} <= settings.model_fields_set, path


def test_non_default_dilation_and_resolution_reach_only_that_route() -> None:
    payload = _payload()
    _preservation(payload)["sdxl-images-edit"].update(mask_dilation_px=4, max_resolution=1024)
    settings = RuntimeSettings.model_validate(payload)
    profiles = technical_profiles_from_runtime(_resolved(settings))
    strategy = profiles["sdxl-images-edit"].preservation
    assert (strategy.mask_dilation_px, strategy.max_resolution) == (4, 1024)
    other = profiles["flux2-klein-images-edit"].preservation
    assert (other.mask_dilation_px, other.max_resolution) == (0, None)


def test_a_profile_without_max_resolution_is_refused() -> None:
    payload = _payload()
    for entry in _preservation(payload).values():
        del entry["max_resolution"]
    with pytest.raises(ValueError, match="max_resolution"):
        RuntimeSettings.model_validate(payload)


def _dilation(payload: dict[str, object]) -> int:
    value = _preservation(payload)["sdxl-images-edit"]["mask_dilation_px"]
    assert isinstance(value, int)
    return value


def test_a_profile_without_mask_dilation_px_is_refused() -> None:
    # G9a (decision 315): mask_dilation_px is a required profile value, 0 meaning no growth.
    payload = _payload()
    del _preservation(payload)["sdxl-images-edit"]["mask_dilation_px"]
    with pytest.raises(ValueError, match="mask_dilation_px"):
        RuntimeSettings.model_validate(payload)


@pytest.mark.parametrize(
    ("updates", "message"),
    [
        ({"mask_dilation_px": 65}, "mask_dilation_px"),
        ({"mask_dilation_px": -1}, "mask_dilation_px"),
        ({"mask_dilation_px": True}, "mask_dilation_px"),
        ({"mask_dilation_px": None}, "mask_dilation_px"),
        ({"max_resolution": 0}, "max_resolution"),
        ({"max_resolution": 512.0}, "max_resolution"),
    ],
)
def test_invalid_transform_settings_fail(updates: dict[str, object], message: str) -> None:
    payload = _payload()
    _preservation(payload)["sdxl-images-edit"].update(updates)
    with pytest.raises(ValueError, match=message):
        RuntimeSettings.model_validate(payload)


@pytest.mark.parametrize("updates", [{"mask_dilation_px": 1}, {"max_resolution": 1024}])
def test_native_only_refuses_a_transform(updates: dict[str, object]) -> None:
    payload = _payload()
    _preservation(payload)["flux2-klein-images-edit"].update(updates)
    with pytest.raises(ValueError, match="require deterministic_composite"):
        RuntimeSettings.model_validate(payload)


def test_dilation_work_counts_twice_against_the_pass_budget() -> None:
    # dev: 67,108,864 pixels and a 2^30 budget admit 16 passes: 0 + 2 * 8 fits, 2 * 9 not.
    payload = _payload()
    _preservation(payload)["sdxl-images-edit"]["mask_dilation_px"] = 8
    RuntimeSettings.model_validate(payload)
    payload = _payload()
    _preservation(payload)["sdxl-images-edit"]["mask_dilation_px"] = 9
    with pytest.raises(ValueError, match=r"2 \* mask_dilation_px"):
        RuntimeSettings.model_validate(payload)
    payload = _payload()
    _preservation(payload)["sdxl-images-edit"].update(inner_feather_px=10, mask_dilation_px=3)
    RuntimeSettings.model_validate(payload)
    _preservation(payload)["sdxl-images-edit"].update(inner_feather_px=11)
    with pytest.raises(ValueError, match="exceeds max_feather_pixel_passes"):
        RuntimeSettings.model_validate(payload)


@pytest.mark.parametrize(
    "key",
    [
        "strategy",
        "inner_feather_px",
        "png_compress_level",
        "max_feather_pixel_passes",
        "candidate_color_metadata",
        "restore_resample",
        "mask_dilation_scope",
    ],
)
def test_every_strategy_key_is_required(key: str) -> None:
    payload = _payload()
    del _preservation(payload)["sdxl-images-edit"][key]
    with pytest.raises(ValueError, match=key):
        RuntimeSettings.model_validate(payload)


def test_preservation_block_and_route_entries_are_mandatory() -> None:
    payload = _payload()
    correction = payload["correction"]
    assert isinstance(correction, dict)
    missing_block = copy.deepcopy(payload)
    del missing_block["correction"]["preservation"]  # type: ignore[index]
    with pytest.raises(ValueError, match="declare every setting explicitly"):
        RuntimeSettings.model_validate(missing_block)
    missing_route = copy.deepcopy(payload)
    del _preservation(missing_route)["sdxl-images-edit"]
    with pytest.raises(ValueError, match="exactly the verified routes"):
        RuntimeSettings.model_validate(missing_route)
    missing_restoration = copy.deepcopy(payload)
    del _preservation(missing_restoration)["sdxl-images-edit"]["keep_unchanged"]
    with pytest.raises(ValueError, match="keep_unchanged"):
        RuntimeSettings.model_validate(missing_restoration)
    extra_route = copy.deepcopy(payload)
    _preservation(extra_route)["unknown-route"] = dict(
        _preservation(extra_route)["sdxl-images-edit"]
    )
    with pytest.raises(ValueError, match="exactly the verified routes"):
        RuntimeSettings.model_validate(extra_route)


def test_global_restoration_limit_must_be_explicit_and_maps_per_route() -> None:
    from image_correction.correction_composition import technical_profiles_from_runtime

    payload = _payload()
    route_id = "sdxl-images-edit"
    route = _preservation(payload)[route_id]
    route["keep_unchanged"] = dict(route["keep_unchanged"])
    del route["keep_unchanged"]["max_global_restored_fraction"]
    with pytest.raises(ValueError, match="max_global_restored_fraction"):
        RuntimeSettings.model_validate(payload)

    route["keep_unchanged"]["max_global_restored_fraction"] = 0.25
    profiles = technical_profiles_from_runtime(_resolved(RuntimeSettings.model_validate(payload)))
    assert profiles[route_id].keep_unchanged.settings.max_global_restored_fraction == 0.25
    assert all(
        profile.keep_unchanged.settings.max_global_restored_fraction == 0.0
        for service, profile in profiles.items()
        if service != route_id
    )


def test_global_edit_policy_must_be_explicit_and_maps_per_route() -> None:
    from image_correction.correction_composition import technical_profiles_from_runtime

    payload = _payload()
    route_id = "sdxl-images-edit"
    route = _preservation(payload)[route_id]
    route["keep_unchanged"] = dict(route["keep_unchanged"])
    del route["keep_unchanged"]["global_edit_policy"]
    with pytest.raises(ValueError, match="global_edit_policy"):
        RuntimeSettings.model_validate(payload)
    for invalid in ("restore", "SKIP_RESTORE", "", None, True):
        route["keep_unchanged"]["global_edit_policy"] = invalid
        with pytest.raises(ValueError, match="global_edit_policy"):
            RuntimeSettings.model_validate(payload)

    route["keep_unchanged"]["global_edit_policy"] = "restore_with_limit"
    profiles = technical_profiles_from_runtime(_resolved(RuntimeSettings.model_validate(payload)))
    assert {
        service: profile.keep_unchanged.settings.global_edit_policy
        for service, profile in profiles.items()
    } == {
        service: "restore_with_limit" if service == route_id else "skip_restore"
        for service in profiles
    }


def test_every_committed_route_leaves_a_whole_picture_edit_unrestored_by_default() -> None:
    """Decision 1212: a request that says nothing gets no restore on a whole-picture edit; a
    local or masked edit keeps it, and the request may choose either way."""
    from image_correction.keep_unchanged import KeepUnchangedSettings, restoration_enabled

    found = 0
    for path in tracked_configs(ROOT):
        document = yaml.safe_load(path.read_text(encoding="utf-8"))
        correction = document.get("correction") if isinstance(document, dict) else None
        routes = (correction or {}).get("preservation") or {}
        for route_id, route in routes.items():
            found += 1
            settings = KeepUnchangedSettings.model_validate(route["keep_unchanged"])
            choices = {
                (requested, global_edit, mask): restoration_enabled(
                    settings, requested, global_edit=global_edit, has_user_mask=mask
                )
                for requested in (None, True, False)
                for global_edit in (True, False)
                for mask in (True, False)
            }
            assert choices == {
                key: key != (None, True, False) if key[0] is None else key[0] for key in choices
            }, (path.name, route_id)
    assert found, "no committed profile states a preservation route"


def test_request_override_is_required_and_refuse_reaches_runtime() -> None:
    from image_correction.correction_runtime import correction_settings_from_runtime

    payload = _payload()
    route_id = "flux2-klein-images-edit"
    route = _preservation(payload)[route_id]["keep_unchanged"]
    del route["request_override"]
    with pytest.raises(ValueError, match="request_override"):
        RuntimeSettings.model_validate(payload)
    for invalid in ("ignore", "", None, True):
        route["request_override"] = invalid
        with pytest.raises(ValueError, match="request_override"):
            RuntimeSettings.model_validate(payload)

    route["request_override"] = "refuse"
    resolved = _resolved(RuntimeSettings.model_validate(payload))
    assert correction_settings_from_runtime(resolved).keep_unchanged_refusing_routes == (route_id,)

    # A later route of the chain refuses too: admission happens before a route is chosen.
    correction = resolved.settings.correction
    assert correction is not None
    later = "sdxl-images-edit"
    refusing = correction.preservation[later].keep_unchanged.model_copy(
        update={"request_override": "refuse"}
    )
    chained = correction.model_copy(
        update={
            "candidate_policy": correction.candidate_policy.model_copy(
                update={"fallback_service_ids": (later,)}
            ),
            "preservation": {
                **correction.preservation,
                later: correction.preservation[later].model_copy(
                    update={"keep_unchanged": refusing}
                ),
            },
        }
    )
    assert chained.keep_unchanged_refusing_routes == (route_id, later)


@pytest.mark.parametrize(
    ("primary", "fallback", "expected"),
    [
        ("deterministic_composite", "deterministic_composite", True),
        ("deterministic_composite", "native_only", False),
        ("native_only", "deterministic_composite", False),
    ],
)
def test_the_runtime_learns_whether_every_route_composites_a_local_edit(
    primary: str, fallback: str, expected: bool
) -> None:
    from image_correction.correction_runtime import correction_settings_from_runtime

    resolved = _resolved(RuntimeSettings.model_validate(_payload()))
    correction = resolved.settings.correction
    assert correction is not None
    routes = ("flux2-klein-images-edit", "sdxl-images-edit")
    strategies = dict(zip(routes, (primary, fallback), strict=True))
    chained = correction.model_copy(
        update={
            "candidate_policy": correction.candidate_policy.model_copy(
                update={"ordered_service_ids": routes[:1], "fallback_service_ids": routes[1:]}
            ),
            "preservation": {
                **correction.preservation,
                **{
                    route: correction.preservation[route].model_copy(update={"strategy": strategy})
                    for route, strategy in strategies.items()
                },
            },
        }
    )
    assert chained.candidate_policy.route_chain == routes
    settings = resolved.settings.model_copy(update={"correction": chained})
    runtime = correction_settings_from_runtime(replace(resolved, settings=settings))
    assert runtime.composites_every_local_edit is expected


def test_automatic_composite_example_override_reaches_configured_route() -> None:
    from image_correction.candidate_coordinator import (
        CandidateRouteCallbacks,
        candidate_routes_from_runtime,
        candidate_settings_from_runtime,
    )

    resolved = load_runtime_settings("configs/services/correction.example.yaml", ROOT)
    payload = resolved.settings.model_dump(mode="python")
    payload["correction"]["review"]["mode"] = "automatic"
    resolved = replace(resolved, settings=RuntimeSettings.model_validate(payload))
    assert candidate_settings_from_runtime(resolved).review_mode.value == "automatic"
    callbacks = {
        "editor-images-edit": CandidateRouteCallbacks(
            capability_id="configured-capability",
            supports=lambda _job: True,
            execute=lambda _ctx: None,
            cancel_and_cleanup=lambda _job: None,
        )
    }
    routes = candidate_routes_from_runtime(resolved, callbacks)
    assert routes[0].preservation_strategy is PreservationStrategyName.DETERMINISTIC_COMPOSITE


@pytest.mark.parametrize("strategy", [NATIVE_ENTRY, None])
def test_automatic_review_still_refuses_non_production(strategy) -> None:
    payload = _payload()
    correction = payload["correction"]
    correction["review"]["mode"] = "automatic"
    # The FLUX.2 Klein route is the dev chain (decision 280).
    payload["editor"]["services"]["flux2-klein-images-edit"].update(
        production_eligible=False,
        evaluation_only=True,
    )
    if strategy is not None:
        for route in correction["candidate_policy"]["ordered_service_ids"]:
            correction["preservation"][route] = dict(strategy)
    with pytest.raises(ValueError, match="automatic review cannot use non-production"):
        RuntimeSettings.model_validate(payload)
