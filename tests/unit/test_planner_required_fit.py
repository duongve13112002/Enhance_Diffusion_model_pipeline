"""T-LANG-MODEL-FIRST: the ``language_fields.mode: required`` planner prompt against the slot.

``test_planner_wf_fix`` pins the ``off`` prompt (V22, 3 720 system bytes) at 10 bytes of headroom in
every committed profile's slot. The ``required`` prompt (V23, wire-v8) is larger: this test measures
it with the same byte-level upper bound (no tokenizer is available offline, so the real token use is
not measured and is lower), pins the measurement, and refuses a committed profile that enables
``required`` while its slot cannot hold the bound. The pinned numbers show that **no committed
profile can enable ``required`` unchanged**: the profile needs a larger ``context_size`` (or a
smaller ``max_output_tokens``) or a measured token count that replaces the byte bound.
"""

from __future__ import annotations

from pathlib import Path

import pytest
import yaml

from image_correction.config import VisionSettings
from image_correction.requirement_ledger import PlannerAttemptKind
from image_correction.requirement_planner import render_requirement_planner_prompt
from scripts import wp13_qwen_live as runner
from tests.unit.test_planner_wf_fix import PROFILES, ROOT

PROBE_PROMPTS = ("red cup plate", "蓝色杯子", "cốc xanh")
# Measured 2026-11-06 with the three probe prompts: the V23 system prompt and the slack of the
# byte bound in the committed 14 336-token slot (context 14 336, one slot, 8 192 output tokens).
V23_SYSTEM_BYTES = 5135
V23_BYTE_SLACK = -2990


def slack(profile: Path, *, language_fields: bool) -> tuple[int, int]:
    """``(system bytes, slack)`` of the worst probe prompt for ``profile``."""

    config = yaml.safe_load(profile.read_text(encoding="utf-8"))
    vision, planner = config["vision"], config["requirement_planner"]
    output_limit = (
        VisionSettings.model_validate(vision).request_parameters("planner").max_output_tokens
    )
    slot_context = vision["context_size"] // vision["server_parallel_slots"]
    image_budget = vision["image_max_tokens"] if planner["include_source_image"] else 0
    results = []
    for prompt in PROBE_PROMPTS:
        work, _segments = runner._invocation(
            {"id": "budget", "format": "natural_language", "prompt": prompt}
        )
        rendered = render_requirement_planner_prompt(
            work,
            attempt=PlannerAttemptKind.NORMAL,
            previous_content=None,
            include_source_image=planner["include_source_image"],
            max_atomic_excerpt_units=planner["max_atomic_excerpt_units"],
            language_fields=language_fields,
        )
        bound = len((rendered.system_text + rendered.user_text).encode("utf-8"))
        results.append(
            (
                len(rendered.system_text.encode("utf-8")),
                slot_context - bound - output_limit - image_budget,
            )
        )
    return results[0][0], min(value for _system, value in results)


@pytest.mark.parametrize("profile", PROFILES, ids=lambda path: path.relative_to(ROOT).as_posix())
def test_the_required_prompt_byte_bound_is_pinned_for_every_committed_profile(
    profile: Path,
) -> None:
    system_bytes, margin = slack(profile, language_fields=True)
    assert system_bytes == V23_SYSTEM_BYTES, profile.name
    assert margin == V23_BYTE_SLACK, (profile.name, margin)
    # The off prompt keeps its V19 prefix and headroom (test_planner_wf_fix pins the exact bytes).
    off_system, off_margin = slack(profile, language_fields=False)
    assert off_system < system_bytes and off_margin > margin


@pytest.mark.parametrize("profile", PROFILES, ids=lambda path: path.relative_to(ROOT).as_posix())
def test_a_committed_profile_may_enable_required_only_when_its_slot_holds_the_bound(
    profile: Path,
) -> None:
    config = yaml.safe_load(profile.read_text(encoding="utf-8"))
    mode = config["requirement_planner"].get("language_fields", {}).get("mode", "off")
    if mode == "required":
        assert slack(profile, language_fields=True)[1] >= 0, profile.name
    else:
        assert mode == "off", profile.name
