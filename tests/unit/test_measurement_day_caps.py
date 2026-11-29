"""R3-D453 (decision 453): the day caps are 40 in the window-451 measurement stacks only.

The caps are profile values (``claude.escalation.budget``) counted over the ledger's shared rolling
24 h, not a property of a window, so the measurement overlay carries them and no source constant
does. Run 439 and every other profile keep their own. CPU only; configuration tests, no ledger.
"""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any

import pytest
import yaml

from image_correction.claude_capabilities import ClaudeSetupError
from image_correction.config import RuntimeSettings
from image_correction.generation_concept_selection import ConceptSelectionStage
from tests.support.tracked_configs import tracked_configs
from tests.support.tracked_profiles import C11_SECOND_WINDOW_OVERLAY, C11_THIRD_WINDOW_OVERLAY
from tests.unit.claude_fixtures import ROOT
from tests.unit.test_route_a_config import stack

BASE = (
    "merged-concepts",
    "claude-haiku-primary-arm",
    "claude-haiku-primary-verifier",
    "route-a-generation",
)
PC_R1 = (*BASE, "route-a-measurement")
PC_R2 = (*BASE, "route-a-generation-context", "route-a-measurement")


def _settings(names: tuple[str, ...]) -> RuntimeSettings:
    return RuntimeSettings.model_validate(stack(names))


def _day_caps(names: tuple[str, ...]) -> tuple[int, int]:
    claude = _settings(names).claude
    assert claude is not None
    budget = claude.escalation.budget
    return budget.max_calls_per_day, budget.max_calls_per_key_per_day


def test_the_day_caps_are_40_in_the_measurement_stacks_and_30_in_run_439() -> None:
    assert _day_caps(PC_R1) == _day_caps(PC_R2) == (40, 40)
    assert _day_caps(BASE) == (30, 30)
    run_439 = _settings(BASE).claude
    assert run_439 is not None
    for names in (PC_R1, PC_R2):
        claude = _settings(names).claude
        assert claude is not None
        # Nothing else of the budget moved, and the measurement has no SDK retry (a retry weighs
        # the day cap): the 40 planned calls are the 40 booked ones.
        before = run_439.escalation.budget
        after = claude.escalation.budget
        assert (
            after.model_copy(update={"max_calls_per_day": 30, "max_calls_per_key_per_day": 30})
            == before
        )
        assert claude.sdk_max_retries == 0
        assert claude.escalation.primary_vlm_arm.max_window_calls == 1000


def test_only_the_measurement_overlay_raises_the_day_caps_above_the_run_cap() -> None:
    raised = {}
    for path in tracked_configs(ROOT, "*.example.yaml", subdir="configs/overlays", recursive=False):
        budget = (
            (yaml.safe_load(path.read_text("utf-8")) or {})
            .get("claude", {})
            .get("escalation", {})
            .get("budget", {})
        )
        caps = (budget.get("max_calls_per_day", 0), budget.get("max_calls_per_key_per_day", 0))
        if any(
            budget.get(key, 0) > 30 for key in ("max_calls_per_day", "max_calls_per_key_per_day")
        ):
            raised[path.name] = caps
    assert raised == {
        "route-a-measurement.example.yaml": (40, 40),
        C11_SECOND_WINDOW_OVERLAY: (160, 160),
        C11_THIRD_WINDOW_OVERLAY: (160, 160),
    }
    text = (ROOT / "configs/overlays/route-a-measurement.example.yaml").read_text("utf-8")
    assert "decision 453" in text.lower()


@pytest.mark.parametrize(
    ("per_day", "per_key"),
    [pytest.param(12, 20, id="below-the-run"), pytest.param(55, 60, id="above-the-measurement")],
)
def test_the_measurement_day_caps_take_a_non_default_override(per_day: int, per_key: int) -> None:
    raw = stack(PC_R1)
    raw["claude"]["escalation"]["budget"].update(
        max_calls_per_day=per_day, max_calls_per_key_per_day=per_key
    )

    claude = RuntimeSettings.model_validate(raw).claude
    assert claude is not None
    assert (
        claude.escalation.budget.max_calls_per_day,
        claude.escalation.budget.max_calls_per_key_per_day,
    ) == (per_day, per_key)


@pytest.mark.parametrize(
    ("per_day", "per_key", "message"),
    [
        pytest.param(41, 40, "per-day share", id="share-above-the-key-ceiling"),
        pytest.param(2, 40, "per-job cap", id="below-the-job-cap"),
        pytest.param(0, 40, "per_day", id="zero-share"),
        pytest.param(40, 0, "max_calls_per_key_per_day", id="zero-ceiling"),
        pytest.param("40", 40, "max_calls_per_day", id="share-as-text"),
    ],
)
def test_an_invalid_measurement_day_cap_is_refused(
    per_day: Any, per_key: Any, message: str
) -> None:
    raw = stack(PC_R1)
    raw["claude"]["escalation"]["budget"].update(
        max_calls_per_day=per_day, max_calls_per_key_per_day=per_key
    )

    with pytest.raises(ValueError, match=message):
        RuntimeSettings.model_validate(raw)


@pytest.mark.parametrize("field", ["max_calls_per_day", "max_calls_per_key_per_day"])
def test_a_missing_measurement_day_cap_is_refused(field: str) -> None:
    raw = stack(PC_R1)
    del raw["claude"]["escalation"]["budget"][field]

    with pytest.raises(ValueError, match="declare every setting"):
        RuntimeSettings.model_validate(raw)


def test_route_a_has_no_repair_call_so_a_repair_cannot_outrun_the_plan() -> None:
    pipeline = _settings(PC_R1).generation_pipeline
    selection = pipeline.retrieval.concept_selection  # type: ignore[union-attr]
    assert selection.repair_attempts == 0
    provider = SimpleNamespace(provider_id=selection.provider_id, model_id=selection.model_id)

    with pytest.raises(ClaudeSetupError, match="no repair call"):
        ConceptSelectionStage(
            settings=selection.model_copy(update={"repair_attempts": 1}),
            provider=provider,  # type: ignore[arg-type]
            pool_client=lambda: None,  # type: ignore[arg-type, return-value]
        )
