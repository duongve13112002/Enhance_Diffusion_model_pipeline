"""T64 slice F: a profile whose limits cannot hold the retries of a Gemini role fails at load.

A call reserves all its attempts at once. A limit below them would refuse every call at run time,
so the load refuses it. Each row names a role's tightest limit that holds its calls once; with one
retry it must hold them twice. The profiles are the committed examples as other tests build them.
"""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest
from pydantic import ValidationError

from image_correction.config import ConfigurationError, RuntimeSettings
from tests.support import cloud_mark_lanes
from tests.support.vlm_backend_profiles import bind_used_roles
from tests.unit.test_audit_config import gemini_audit, gemini_audit_only
from tests.unit.test_gemini_edit_profiles import composed, edit_raw, with_path
from tests.unit.test_gemini_route_a_config import SELECTION, gemini_stack
from tests.unit.test_t64b_judge_reload import judge_profile
from tests.unit.test_vlm_gaps_1a_count import count_raw
from tests.unit.test_vlm_gaps_1a_enhancement import enh_raw
from tests.unit.test_vlm_gaps_1b_config import REFERENCE, reference_raw


def judge() -> dict[str, Any]:
    raw = judge_profile("gemini", split=True)
    raw["correction"]["references"]["judge_max_calls_per_job"] = 6
    return with_path(raw, "gemini_vlm.max_calls_per_job", 6)


def rewrite() -> dict[str, Any]:
    """Planning, its rewrite check, the audit and the verifier in one shared window."""

    return with_path(gemini_audit(max_calls_per_job=14), "gemini_vlm.window.max_window_calls", 28)


def count() -> dict[str, Any]:
    """The planning and verification calls of the same job need room for their retries too."""

    return with_path(count_raw(), "gemini_vlm.max_calls_per_job", 8)


def marks() -> dict[str, Any]:
    return cloud_mark_lanes.raw_settings("gemini")


def references() -> dict[str, Any]:
    return bind_used_roles(reference_raw())


@pytest.mark.parametrize(
    ("build", "path", "calls"),  # the profile, its limit and the calls of one job it must hold
    [
        pytest.param(gemini_stack, f"{SELECTION}.max_calls_per_job", 1, id="concept_select"),
        pytest.param(count, "count_verification.gemini.max_calls_per_job", 1, id="count"),
        pytest.param(
            marks,
            "correction.source_marks.mark_inventory.max_calls_per_job",
            1,
            id="mark_inventory",
        ),
        pytest.param(references, f"{REFERENCE}.max_calls_per_job", 1, id="reference_verify"),
        pytest.param(rewrite, "gemini_vlm.max_calls_per_job", 7, id="edit_planner"),
        pytest.param(gemini_audit_only, "gemini_vlm.window.max_window_calls", 3, id="audit"),
        pytest.param(
            enh_raw, "gemini_vlm.stage_limits.prompt_enhancement", 2, id="prompt_enhancement"
        ),
        pytest.param(judge, "gemini_vlm.stage_limits.reference_judge", 3, id="reference_judge"),
    ],
)
def test_a_role_limit_must_hold_every_attempt_of_its_calls(
    build: Callable[[], dict[str, Any]], path: str, calls: int
) -> None:
    once = build()
    retried = with_path(once, "gemini_vlm.transport.max_retries", 1)

    RuntimeSettings.model_validate(with_path(once, path, 2 * calls - 1))
    RuntimeSettings.model_validate(with_path(retried, path, 2 * calls))
    with pytest.raises(ValidationError, match="cannot hold"):
        RuntimeSettings.model_validate(with_path(retried, path, 2 * calls - 1))


def test_the_window_holds_every_attempt_of_the_registered_edits(project_tmp: Path) -> None:
    """Two edits of four calls each: eight window places without a retry, sixteen with one."""

    raw = with_path(edit_raw(), "gemini_vlm.transport.max_retries", 1)
    window = raw["gemini_vlm"]["window"]
    options: dict[str, Any] = {"raw": raw, "job_modes": ("edit", "edit"), "max_calls_per_job": 9}

    composed(project_tmp / "fits", 0, **options, window={**window, "max_window_calls": 16})
    with pytest.raises(ConfigurationError, match="manifest needs 16 calls, window allows 15"):
        composed(project_tmp / "short", 0, **options, window={**window, "max_window_calls": 15})
