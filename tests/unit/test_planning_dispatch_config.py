"""``correction.planning_dispatch``: declared, overridable, refused if absent or bad.

Decisions 1048, 1052, 1065 and 1066.
The path A and path B keys reach ``CandidateCoordinatorSettings``; the four generation-leg keys
and the three extension keys extend path B. These tests prove the profile contract, the
combinations refused at load, the identity digest staying put while the keys are off, and that
only the dispatch paths read them.
"""

from __future__ import annotations

import ast
from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest
import yaml

from image_correction.candidate_coordinator import (
    CandidateCoordinatorSettings,
    candidate_settings_from_runtime,
)
from image_correction.config import (
    CorrectionPlanningDispatchSettings,
    CorrectionSettings,
    RuntimeSettings,
    load_runtime_settings,
    runtime_settings_identity_payload,
)
from image_correction.generation_pipeline_runtime import _planless_edit_options
from image_correction.planning_dispatch import (
    EXTENSION_DISPATCH_KEYS,
    GENERATION_DISPATCH_KEYS,
    enabled_extension_keys,
    enabled_generation_keys,
)
from tests.support.source_root import source_root
from tests.support.tracked_configs import tracked_configs
from tests.support.tracked_profiles import is_partial_overlay

ROOT = Path(__file__).resolve().parents[2]
KEYS = ("after_open_questions", "unplanned_with_user_scope")
FROM_GENERATION = "unplanned_from_generation"
DEPENDENT_KEYS = (
    "implied_whole_image_scope",
    "after_unplanned_violation",
    "deliver_unplanned_edit",
)
LEG_KEYS = (FROM_GENERATION, *DEPENDENT_KEYS)
# Each extension key and the key it extends.
EXTENSION_KEYS = {
    "after_unobserved_target": "unplanned_with_user_scope",
    "carry_unsent_inputs": "unplanned_with_user_scope",
    "after_unusable_planner_reply": FROM_GENERATION,
}
OLDER_KEYS = (*KEYS, *LEG_KEYS)
ALL_KEYS = (*OLDER_KEYS, *EXTENSION_KEYS)
# A committed profile that corrects after generation; the generation leg exists only there.
LEG_PROFILE = "configs/evaluation/r3-gen-8gb-correction.example.yaml"


def _correction_blocks() -> dict[str, dict[str, Any]]:
    blocks = {}
    for path in tracked_configs(ROOT, "*.yaml"):
        relative = path.relative_to(ROOT).as_posix()
        document = yaml.safe_load(path.read_text(encoding="utf-8"))
        if is_partial_overlay(relative) or not isinstance(document, dict):
            continue
        if isinstance(document.get("correction"), dict):
            blocks[relative] = document["correction"]
    return blocks


def dev_payload() -> dict[str, Any]:
    return load_runtime_settings("configs/dev.yaml", ROOT).settings.model_dump(mode="python")


def automatic(payload: dict[str, Any]) -> dict[str, Any]:
    payload["correction"]["review"]["mode"] = "automatic"
    return payload


def human_review(payload: dict[str, Any], mode: str) -> dict[str, Any]:
    """A human review mode; the automatic-only review settings are dropped with it."""

    review = payload["correction"]["review"]
    review["mode"] = mode
    for key in (
        "automatic_add",
        "automatic_count_removal",
        "automatic_protected_evidence",
        "automatic_global_pass",
        "automatic_plural_approval",
    ):
        review[key] = None
    return payload


def leg_payload(**keys: bool) -> dict[str, Any]:
    """``LEG_PROFILE`` with path B, the generation leg and ``keys`` on."""

    payload = load_runtime_settings(LEG_PROFILE, ROOT).settings.model_dump(mode="python")
    payload["correction"]["planning_dispatch"].update(
        {"unplanned_with_user_scope": True, FROM_GENERATION: True, **keys}
    )
    return payload


def test_every_profile_with_best_effort_declares_every_key_off() -> None:
    blocks = _correction_blocks()
    with_best_effort = {name for name, block in blocks.items() if "best_effort_edit" in block}
    with_dispatch = {name for name, block in blocks.items() if "planning_dispatch" in block}
    assert with_best_effort and with_dispatch == with_best_effort
    expected = dict.fromkeys(ALL_KEYS, False)
    other = {name for name in with_dispatch if blocks[name]["planning_dispatch"] != expected}
    assert sorted(other) == []


@pytest.mark.parametrize(
    "values", [(True, False), (False, True), (True, True)], ids=["path-a", "path-b", "both"]
)
def test_a_true_key_loads_with_automatic_review_and_reaches_the_coordinator(
    values: tuple[bool, bool],
) -> None:
    payload = automatic(dev_payload())
    payload["correction"]["planning_dispatch"].update(zip(KEYS, values, strict=True))
    settings = RuntimeSettings.model_validate(payload)
    assert settings.correction is not None
    block = settings.correction.planning_dispatch
    assert (block.after_open_questions, block.unplanned_with_user_scope) == values
    resolved = replace(load_runtime_settings("configs/dev.yaml", ROOT), settings=settings)
    coordinator = candidate_settings_from_runtime(resolved)
    assert coordinator.planning_dispatch_after_open_questions is values[0]
    assert coordinator.planning_dispatch_unplanned_with_user_scope is values[1]


def test_the_committed_off_values_reach_the_coordinator() -> None:
    coordinator = candidate_settings_from_runtime(load_runtime_settings("configs/dev.yaml", ROOT))
    assert coordinator.planning_dispatch_after_open_questions is False
    assert coordinator.planning_dispatch_unplanned_with_user_scope is False
    assert coordinator.planning_dispatch_generation_keys == frozenset()
    assert coordinator.planning_dispatch_extension_keys == frozenset()


@pytest.mark.parametrize("key", EXTENSION_KEYS)
def test_an_extension_key_loads_and_reaches_its_consumers(key: str) -> None:
    settings = RuntimeSettings.model_validate(leg_payload(**{key: True}))
    resolved = replace(load_runtime_settings(LEG_PROFILE, ROOT), settings=settings)
    coordinator = candidate_settings_from_runtime(resolved)
    assert coordinator.planning_dispatch_extension_keys == {f"correction.planning_dispatch.{key}"}
    options = _planless_edit_options(resolved)
    assert options.after_unusable_reply is (key == "after_unusable_planner_reply")
    assert options.carry_unsent_inputs is (key == "carry_unsent_inputs")
    on = runtime_settings_identity_payload(settings)["correction"]["planning_dispatch"]
    assert on == {
        **dict.fromkeys(OLDER_KEYS, False),
        "unplanned_with_user_scope": True,
        FROM_GENERATION: True,
        key: True,
    }


@pytest.mark.parametrize(("key", "needs"), EXTENSION_KEYS.items())
def test_an_extension_key_needs_the_key_it_extends(key: str, needs: str) -> None:
    payload = automatic(dev_payload())
    payload["correction"]["planning_dispatch"][key] = True
    with pytest.raises(ValueError, match=f"{key} requires {needs}"):
        RuntimeSettings.model_validate(payload)


@pytest.mark.parametrize("key", ["after_unobserved_target", "carry_unsent_inputs"])
def test_a_path_b_extension_works_without_the_generation_leg(key: str) -> None:
    payload = automatic(dev_payload())
    payload["correction"]["planning_dispatch"].update(
        {"unplanned_with_user_scope": True, key: True}
    )
    correction = RuntimeSettings.model_validate(payload).correction
    assert correction is not None
    assert enabled_extension_keys(correction.planning_dispatch) == {
        f"correction.planning_dispatch.{key}"
    }


def test_the_unusable_reply_key_cannot_run_beside_a_likeness_block() -> None:
    """Without a usable reply nothing reads the likeness intent, so such a job always stops."""

    payload = leg_payload(after_unusable_planner_reply=True)
    payload["generation_pipeline"]["likeness"]["block_named_persons"] = True
    with pytest.raises(ValueError, match=r"likeness\.block_named_persons false"):
        RuntimeSettings.model_validate(payload)


@pytest.mark.parametrize("key", [None, *DEPENDENT_KEYS])
def test_a_generation_key_loads_and_reaches_its_consumers(key: str | None) -> None:
    settings = RuntimeSettings.model_validate(leg_payload(**({} if key is None else {key: True})))
    resolved = replace(load_runtime_settings(LEG_PROFILE, ROOT), settings=settings)
    names = {FROM_GENERATION} | ({key} if key else set())
    coordinator = candidate_settings_from_runtime(resolved)
    assert coordinator.planning_dispatch_generation_keys == {
        f"correction.planning_dispatch.{name}" for name in names - {"deliver_unplanned_edit"}
    }
    assert coordinator.planning_dispatch_generation_keys <= GENERATION_DISPATCH_KEYS
    options = _planless_edit_options(resolved)
    assert options.from_generation is True
    assert options.implied_whole_image_scope is (key == "implied_whole_image_scope")
    assert options.deliver_edit is (key == "deliver_unplanned_edit")


def test_the_generation_key_needs_path_b() -> None:
    payload = leg_payload(unplanned_with_user_scope=False)
    with pytest.raises(ValueError, match="unplanned_from_generation requires"):
        RuntimeSettings.model_validate(payload)


@pytest.mark.parametrize("key", DEPENDENT_KEYS)
def test_a_dependent_key_needs_the_generation_key(key: str) -> None:
    payload = leg_payload(**{FROM_GENERATION: False, key: True})
    with pytest.raises(ValueError, match=f"{key} requires unplanned_from_generation"):
        RuntimeSettings.model_validate(payload)


def test_the_generation_key_needs_a_whole_image_permission() -> None:
    """A mask can scope the edit even when the deployment forbids whole-image dispatch."""

    payload = leg_payload()
    policy = payload["policy"]
    policy["allow_global_edit"] = False
    policy["change_kind_ceiling"] = [
        item for item in policy["change_kind_ceiling"] if item["scope"] != "whole_image"
    ]
    permissions = payload["generation_pipeline"]["correction"]["permissions"]
    permissions["global_edit"] = False
    permissions["change_kind_ceiling"] = [
        item for item in permissions["change_kind_ceiling"] if item["scope"] != "whole_image"
    ]
    assert RuntimeSettings.model_validate(payload).policy.allow_global_edit is False
    payload["correction"]["planning_dispatch"]["implied_whole_image_scope"] = True
    with pytest.raises(ValueError, match=r"requires policy\.allow_global_edit"):
        RuntimeSettings.model_validate(payload)


def test_the_generation_key_needs_a_correction_after_generation() -> None:
    payload = automatic(dev_payload())
    assert payload["generation_pipeline"]["correction"]["mode"] == "off"
    payload["correction"]["planning_dispatch"].update(
        {"unplanned_with_user_scope": True, FROM_GENERATION: True}
    )
    with pytest.raises(ValueError, match=r"requires generation_pipeline\.correction\.mode"):
        RuntimeSettings.model_validate(payload)


@pytest.mark.parametrize("key", KEYS)
@pytest.mark.parametrize("mode", ["always_review", "policy_selectable"])
def test_a_true_key_without_automatic_review_is_refused(key: str, mode: str) -> None:
    # The correction block alone: runtime-level rules elsewhere also tie other settings (the
    # dev profile's partial results) to automatic review, and are not this rule.
    correction = human_review(dev_payload(), mode)["correction"]
    # The same block with both keys off loads, so the refusal below is this rule alone.
    CorrectionSettings.model_validate(correction)
    correction["planning_dispatch"][key] = True
    with pytest.raises(ValueError, match=r"planning_dispatch requires correction\.review\.mode"):
        CorrectionSettings.model_validate(correction)


def test_the_validation_gate_refuses_each_key_without_automatic_review() -> None:
    """Either key needs automatic review: elsewhere nothing would act on it."""

    for enabled in (
        {"after_open_questions": True, "unplanned_with_user_scope": False},
        {"after_open_questions": False, "unplanned_with_user_scope": True},
    ):
        correction = human_review(dev_payload(), "always_review")["correction"]
        correction["planning_dispatch"].update(enabled)
        with pytest.raises(ValueError, match=r"requires correction\.review\.mode automatic"):
            CorrectionSettings.model_validate(correction)


def test_a_profile_without_the_block_is_refused() -> None:
    payload = dev_payload()
    del payload["correction"]["planning_dispatch"]
    with pytest.raises(ValueError, match="must declare every setting explicitly"):
        RuntimeSettings.model_validate(payload)


@pytest.mark.parametrize("key", ALL_KEYS)
def test_a_missing_key_is_refused(key: str) -> None:
    payload = dev_payload()
    del payload["correction"]["planning_dispatch"][key]
    with pytest.raises(ValueError, match=key):
        RuntimeSettings.model_validate(payload)


@pytest.mark.parametrize("key", ALL_KEYS)
@pytest.mark.parametrize("value", ["true", "false", 1, 0, None, "", [], {}, 1.0])
def test_a_non_boolean_key_is_refused(key: str, value: object) -> None:
    payload = automatic(dev_payload())
    payload["correction"]["planning_dispatch"][key] = value
    with pytest.raises(ValueError, match=key):
        RuntimeSettings.model_validate(payload)


def test_an_extra_key_is_refused() -> None:
    payload = dev_payload()
    payload["correction"]["planning_dispatch"]["max_dispatches"] = 1
    with pytest.raises(ValueError, match="max_dispatches"):
        RuntimeSettings.model_validate(payload)


def test_the_block_model_is_strict_and_frozen() -> None:
    off = dict.fromkeys(ALL_KEYS, False)
    block = CorrectionPlanningDispatchSettings(**off)
    assert block.any_enabled is False
    assert enabled_generation_keys(block) == frozenset()
    for key in GENERATION_DISPATCH_KEYS:
        # model_construct: one key alone, which validation refuses for two of them.
        one = {**off, key.rpartition(".")[2]: True}
        lone = CorrectionPlanningDispatchSettings.model_construct(**one)
        assert enabled_generation_keys(lone) == {key}
        assert enabled_extension_keys(lone) == frozenset()
    assert enabled_extension_keys(block) == frozenset()
    for key in EXTENSION_DISPATCH_KEYS:
        lone = CorrectionPlanningDispatchSettings.model_construct(
            **{**off, key.rpartition(".")[2]: True}
        )
        assert enabled_extension_keys(lone) == {key}
        assert enabled_generation_keys(lone) == frozenset()
    with pytest.raises(ValueError):
        CorrectionPlanningDispatchSettings.model_validate({**off, "after_open_questions": "yes"})
    with pytest.raises(ValueError):
        setattr(block, "after_open_questions", True)  # noqa: B010 - frozen-model probe


def test_the_identity_digest_moves_only_when_a_key_is_on() -> None:
    """Both off is inert and left out, so no committed identity digest moves; on is bound."""

    payload = automatic(dev_payload())
    off = runtime_settings_identity_payload(RuntimeSettings.model_validate(payload))
    assert "planning_dispatch" not in off["correction"]
    for key in KEYS:
        changed = automatic(dev_payload())
        changed["correction"]["planning_dispatch"][key] = True
        on = runtime_settings_identity_payload(RuntimeSettings.model_validate(changed))
        # Exactly the block of a build that knew only the two older keys.
        assert on["correction"]["planning_dispatch"] == {name: name == key for name in KEYS}
    leg = RuntimeSettings.model_validate(leg_payload())
    # A build that knew no extension key has this same digest: they are left out while off.
    assert set(runtime_settings_identity_payload(leg)["correction"]["planning_dispatch"]) == set(
        OLDER_KEYS
    )


@pytest.mark.parametrize(
    "field",
    ["planning_dispatch_after_open_questions", "planning_dispatch_unplanned_with_user_scope"],
)
@pytest.mark.parametrize("value", [1, "true", None])
def test_the_coordinator_refuses_a_non_boolean_setting(field: str, value: object) -> None:
    base = candidate_settings_from_runtime(load_runtime_settings("configs/dev.yaml", ROOT))
    changes: dict[str, Any] = {field: value}
    with pytest.raises(ValueError, match="planning dispatch settings must be boolean"):
        replace(base, **changes)
    assert isinstance(base, CandidateCoordinatorSettings)


@pytest.mark.parametrize("value", [None, set(), ("x",), frozenset({"unknown"})])
def test_the_coordinator_refuses_unknown_generation_keys(value: object) -> None:
    base = candidate_settings_from_runtime(load_runtime_settings("configs/dev.yaml", ROOT))
    changes: dict[str, Any] = {"planning_dispatch_generation_keys": value}
    with pytest.raises(ValueError, match="planning dispatch generation keys are invalid"):
        replace(base, **changes)
    changes = {"planning_dispatch_extension_keys": value}
    with pytest.raises(ValueError, match="planning dispatch extension keys are invalid"):
        replace(base, **changes)


def test_only_the_two_dispatch_paths_read_the_keys() -> None:
    """T1 wired both keys into the coordinator; T2 reads path A's key in the runtime (job facts)
    and the gate. T3 reads path B's key in the same two places and again in the Images Edit route,
    which re-verifies the dispatch right before it sends. The generation-leg keys are read only
    by the settings model, by ``enabled_generation_keys`` (the set every later reader takes) and
    by the generation service's wiring (``PlanlessEditOptions``); the extension keys likewise,
    through ``enabled_extension_keys``."""

    readers: dict[str, set[str]] = {}
    names = {
        *KEYS,
        "planning_dispatch_after_open_questions",
        "planning_dispatch_unplanned_with_user_scope",
        *LEG_KEYS,
        *EXTENSION_KEYS,
    }
    package = source_root() / "image_correction"
    for path in sorted(package.rglob("*.py")):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if isinstance(node, ast.Attribute) and node.attr in names:
                readers.setdefault(path.name, set()).add(node.attr)
            elif isinstance(node, ast.keyword) and node.arg in names:
                readers.setdefault(path.name, set()).add(node.arg)
    assert readers == {
        "config.py": {*ALL_KEYS},
        "candidate_coordinator.py": names - {*LEG_KEYS, *EXTENSION_KEYS},
        "correction_gate.py": {*KEYS},
        "correction_runtime.py": names - {*LEG_KEYS, *EXTENSION_KEYS},
        # The ``PlanlessEditOptions`` of the same names.
        "generation_pipeline.py": {"implied_whole_image_scope", "carry_unsent_inputs"},
        "generation_pipeline_runtime.py": (
            {*LEG_KEYS, "carry_unsent_inputs", "after_unusable_planner_reply"}
            - {"after_unplanned_violation"}
        ),
        "openai_images_correction_route.py": {"unplanned_with_user_scope"},
        "planning_dispatch.py": {*LEG_KEYS, *EXTENSION_KEYS} - {"deliver_unplanned_edit"},
    }
