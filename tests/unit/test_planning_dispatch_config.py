"""``correction.planning_dispatch``: declared, overridable, refused if absent or bad.

Decision 1048.
T1 declares the two keys and wires them into ``CandidateCoordinatorSettings``; no caller acts on
them yet (T2 path A, T3 path B). These tests prove the profile contract, the identity digest
staying put while both keys are off, and that no editor path reads the keys.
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
from tests.support.source_root import source_root
from tests.support.tracked_configs import tracked_configs
from tests.support.tracked_profiles import is_partial_overlay

ROOT = Path(__file__).resolve().parents[2]
KEYS = ("after_open_questions", "unplanned_with_user_scope")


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


def test_every_profile_with_best_effort_declares_both_keys_off() -> None:
    blocks = _correction_blocks()
    with_best_effort = {name for name, block in blocks.items() if "best_effort_edit" in block}
    with_dispatch = {name for name, block in blocks.items() if "planning_dispatch" in block}
    assert with_best_effort and with_dispatch == with_best_effort
    for name in with_dispatch:
        assert blocks[name]["planning_dispatch"] == dict.fromkeys(KEYS, False), name


@pytest.mark.parametrize("values", [(True, False)], ids=["path-a"])
def test_a_true_key_loads_with_automatic_review_and_reaches_the_coordinator(
    values: tuple[bool, bool],
) -> None:
    payload = automatic(dev_payload())
    payload["correction"]["planning_dispatch"] = dict(zip(KEYS, values, strict=True))
    settings = RuntimeSettings.model_validate(payload)
    assert settings.correction is not None
    block = settings.correction.planning_dispatch
    assert (block.after_open_questions, block.unplanned_with_user_scope) == values
    resolved = replace(load_runtime_settings("configs/dev.yaml", ROOT), settings=settings)
    coordinator = candidate_settings_from_runtime(resolved)
    assert coordinator.planning_dispatch_after_open_questions is values[0]
    assert coordinator.planning_dispatch_unplanned_with_user_scope is values[1]


@pytest.mark.parametrize("after_open_questions", [False, True])
@pytest.mark.parametrize("mode", ["automatic", "always_review", "policy_selectable"])
def test_path_b_true_is_refused_until_it_is_built(after_open_questions: bool, mode: str) -> None:
    """Review R1: path B (T3) has no runtime reader yet, so ``true`` is refused at load in every
    review mode, alone or beside path A, instead of being silently ignored."""

    payload = dev_payload()
    correction = (automatic(payload) if mode == "automatic" else human_review(payload, mode))[
        "correction"
    ]
    correction["planning_dispatch"] = {
        "after_open_questions": after_open_questions and mode == "automatic",
        "unplanned_with_user_scope": True,
    }
    with pytest.raises(ValueError, match=r"unplanned_with_user_scope is not available yet"):
        CorrectionSettings.model_validate(correction)
    with pytest.raises(ValueError, match=r"unplanned_with_user_scope is not available yet"):
        CorrectionPlanningDispatchSettings(
            after_open_questions=after_open_questions, unplanned_with_user_scope=True
        )


def test_the_committed_off_values_reach_the_coordinator() -> None:
    coordinator = candidate_settings_from_runtime(load_runtime_settings("configs/dev.yaml", ROOT))
    assert coordinator.planning_dispatch_after_open_questions is False
    assert coordinator.planning_dispatch_unplanned_with_user_scope is False


@pytest.mark.parametrize("key", KEYS[:1])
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
    """Path A's key needs automatic review; path B's is refused before that rule (R1)."""

    for enabled, message in (
        (
            {"after_open_questions": True, "unplanned_with_user_scope": False},
            r"requires correction\.review\.mode automatic",
        ),
        (
            {"after_open_questions": False, "unplanned_with_user_scope": True},
            r"unplanned_with_user_scope is not available yet",
        ),
    ):
        correction = human_review(dev_payload(), "always_review")["correction"]
        correction["planning_dispatch"] = enabled
        with pytest.raises(ValueError, match=message):
            CorrectionSettings.model_validate(correction)


def test_a_profile_without_the_block_is_refused() -> None:
    payload = dev_payload()
    del payload["correction"]["planning_dispatch"]
    with pytest.raises(ValueError, match="must declare every setting explicitly"):
        RuntimeSettings.model_validate(payload)


@pytest.mark.parametrize("key", KEYS)
def test_a_missing_key_is_refused(key: str) -> None:
    payload = dev_payload()
    del payload["correction"]["planning_dispatch"][key]
    with pytest.raises(ValueError, match=key):
        RuntimeSettings.model_validate(payload)


@pytest.mark.parametrize("key", KEYS)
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
    block = CorrectionPlanningDispatchSettings(
        after_open_questions=False, unplanned_with_user_scope=False
    )
    assert block.any_enabled is False
    with pytest.raises(ValueError):
        CorrectionPlanningDispatchSettings(
            after_open_questions="yes",  # type: ignore[arg-type]
            unplanned_with_user_scope=False,
        )
    with pytest.raises(ValueError):
        setattr(block, "after_open_questions", True)  # noqa: B010 - frozen-model probe


def test_the_identity_digest_moves_only_when_a_key_is_on() -> None:
    """Both off is inert and left out, so no committed identity digest moves; on is bound."""

    payload = automatic(dev_payload())
    off = runtime_settings_identity_payload(RuntimeSettings.model_validate(payload))
    assert "planning_dispatch" not in off["correction"]
    for key in KEYS[:1]:  # path B's ``true`` does not load yet (R1)
        changed = automatic(dev_payload())
        changed["correction"]["planning_dispatch"][key] = True
        on = runtime_settings_identity_payload(RuntimeSettings.model_validate(changed))
        assert on["correction"]["planning_dispatch"][key] is True
        assert on != off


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


def test_only_the_path_a_wiring_reads_the_keys() -> None:
    """T1 wired both keys into the coordinator; T2 reads path A's key in the runtime (job facts)
    and the gate. Path B's key still has no reader beyond the model and the coordinator wiring."""

    readers: dict[str, set[str]] = {}
    names = {
        *KEYS,
        "planning_dispatch_after_open_questions",
        "planning_dispatch_unplanned_with_user_scope",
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
        "config.py": {*KEYS},
        "candidate_coordinator.py": set(names),
        "correction_gate.py": {"after_open_questions"},
        "correction_runtime.py": {"after_open_questions", "planning_dispatch_after_open_questions"},
    }
