"""T-LANG-MODEL-FIRST: the ``language_fields.mode: required`` planner prompt against the slot.

``test_planner_wf_fix`` pins the ``off`` prompt (V22, 3 720 system bytes) at 10 bytes of headroom in
every committed profile's slot. The ``required`` prompt (V23) is larger, and since wire-v9 (24 item
branches, the schema is part of the prompt) it no longer fits the 2B slot: only the pre-registered
8-branch fallback does. No committed profile enables ``required`` (the test below refuses one that
would not fit). Two bounds:

* **Byte bound** (every profile): the prompt's UTF-8 bytes, an upper bound on tokens that needs no
  tokenizer. It says no committed profile fits, but it overstates the use about 3.7 times.
* **Measured tokens** (profiles whose ``vision.gguf_sha256`` is the Qwen3.5-2B file): the real count
  from ``scripts/gguf_token_counter.py``, a BPE rebuilt offline from that GGUF's own metadata and
  proven id-for-id against the canonical CPU ``llama-server`` ``/tokenize`` (29 of 29 texts, see
  ``tasks/R3_LANG_MODEL_FIRST_TASK.md``). Its numbers are pinned here so CI (no model file) still
  checks the fit; where the file is local the pins are recomputed. A profile whose model has no
  proven local tokenizer (the 27B) keeps only the byte bound.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
import yaml

from image_correction import planner_wire_schema as wire
from image_correction.config import VisionSettings
from image_correction.requirement_ledger import PlannerAttemptKind
from image_correction.requirement_planner import render_requirement_planner_prompt
from scripts import wp13_qwen_live as runner
from tests.unit.test_planner_contract_v3 import ROOT
from tests.unit.test_planner_wf_fix import PROFILES

PROBE_PROMPTS = ("red cup plate", "蓝色杯子", "cốc xanh")
# Measured 2026-11-06 with the three probe prompts: the V23 system prompt and the slack of the
# byte bound in the committed 14 336-token slot (context 14 336, one slot, 8 192 output tokens).
V23_SYSTEM_BYTES = 5035
# Wire-v9, 24 item branches (the v8 flat schema was -2890); the 8-branch fallback is -10708.
V23_BYTE_SLACK = -28388

# Artifact-bound: the Qwen3.5-2B GGUF the committed profiles pin, and the measured tokens of the
# V23 prompt (system + user text) with the proven counter: the V23 system text alone, and the
# worst of the probes and the 84 frozen LMF-1 prompts.
QWEN35_2B_GGUF_SHA256 = "dbcf28421dece9c86884f9da5a2291c8214be7920623f1fcb663ed8f58b38ccb"
QWEN35_2B_GGUF = Path("models/qwen35-2b/Qwen3.5-2B-UD-Q2_K_XL.gguf")
V23_SYSTEM_TOKENS = 1120
# Wire-v9 with 24 item branches (v8 flat schema: 2 429) and the pre-registered 8-branch fallback
# (count group left flat, ``discriminated_counts=False``).
V23_WORST_PROMPT_TOKENS = 11574
V23_FALLBACK_WORST_PROMPT_TOKENS = 5296
# Ids the CPU llama-server returned for these strings; the rebuilt counter reproduced them.
SERVER_IDS = {
    "red cup plate": [1114, 10212, 11629],
    "蓝色杯子": [104145, 116995],
    "cốc xanh": [66, 149274, 171104],
    "Add a bowl, not a plate.": [2143, 264, 18632, 11, 524, 264, 11629, 13],
}


def _render(profile_config: dict[str, Any], prompt: str, *, language_fields: bool) -> Any:
    planner = profile_config["requirement_planner"]
    work, _segments = runner._invocation(
        {"id": "budget", "format": "natural_language", "prompt": prompt}
    )
    return render_requirement_planner_prompt(
        work,
        attempt=PlannerAttemptKind.NORMAL,
        previous_content=None,
        include_source_image=planner["include_source_image"],
        max_atomic_excerpt_units=planner["max_atomic_excerpt_units"],
        language_fields=language_fields,
    )


def _slot(config: dict[str, Any]) -> tuple[int, int, int]:
    """``(slot context, planner output limit, image budget)`` of one profile."""

    vision, planner = config["vision"], config["requirement_planner"]
    output_limit = (
        VisionSettings.model_validate(vision).request_parameters("planner").max_output_tokens
    )
    image_budget = vision["image_max_tokens"] if planner["include_source_image"] else 0
    return vision["context_size"] // vision["server_parallel_slots"], output_limit, image_budget


def slack(profile: Path, *, language_fields: bool) -> tuple[int, int]:
    """``(system bytes, slack)`` of the worst probe prompt for ``profile``."""

    config = yaml.safe_load(profile.read_text(encoding="utf-8"))
    slot_context, output_limit, image_budget = _slot(config)
    results = []
    for prompt in PROBE_PROMPTS:
        rendered = _render(config, prompt, language_fields=language_fields)
        bound = len((rendered.system_text + rendered.user_text).encode("utf-8"))
        results.append(
            (
                len(rendered.system_text.encode("utf-8")),
                slot_context - bound - output_limit - image_budget,
            )
        )
    return results[0][0], min(value for _system, value in results)


def token_slack(profile: Path, *, worst_prompt_tokens: int = V23_WORST_PROMPT_TOKENS) -> int | None:
    """Slack in tokens with the pinned measured count, or ``None`` without a proven tokenizer."""

    config = yaml.safe_load(profile.read_text(encoding="utf-8"))
    if config["vision"].get("gguf_sha256") != QWEN35_2B_GGUF_SHA256:
        return None
    slot_context, output_limit, image_budget = _slot(config)
    return slot_context - worst_prompt_tokens - output_limit - image_budget


def _local_gguf() -> Path | None:
    """The 2B GGUF in this checkout or in the canonical root that owns this worktree."""

    for base in (ROOT, *(ROOT.parents[2:3] if ROOT.parent.name == "worktrees" else ())):
        candidate = base / QWEN35_2B_GGUF
        if candidate.is_file():
            return candidate
    return None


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
def test_the_measured_token_fit_of_each_committed_profile(profile: Path) -> None:
    """No Qwen3.5-2B profile holds the wire-v9 V23 prompt, only its 8-branch fallback does.

    The 27B has no proven counter and keeps the (negative) byte bound.
    """

    margin = token_slack(profile)
    config = yaml.safe_load(profile.read_text(encoding="utf-8"))
    if config["vision"]["model_alias"] == "qwen35-2b":
        assert margin is not None and margin < 0, profile.name
        assert margin == 14336 - V23_WORST_PROMPT_TOKENS - 8192 == -5430, profile.name
        fallback = token_slack(profile, worst_prompt_tokens=V23_FALLBACK_WORST_PROMPT_TOKENS)
        assert fallback == 14336 - V23_FALLBACK_WORST_PROMPT_TOKENS - 8192 == 848, profile.name
    else:
        assert margin is None, profile.name
        assert slack(profile, language_fields=True)[1] < 0, profile.name


def test_a_larger_prompt_or_output_budget_flips_the_token_fit() -> None:
    two_b = next(
        path
        for path in PROFILES
        if yaml.safe_load(path.read_text(encoding="utf-8"))["vision"]["model_alias"] == "qwen35-2b"
    )
    assert token_slack(two_b, worst_prompt_tokens=6144) == 0
    assert (token_slack(two_b, worst_prompt_tokens=6145) or 0) < 0


@pytest.mark.parametrize("profile", PROFILES, ids=lambda path: path.relative_to(ROOT).as_posix())
def test_a_committed_profile_may_enable_required_only_when_its_slot_holds_the_prompt(
    profile: Path,
) -> None:
    config = yaml.safe_load(profile.read_text(encoding="utf-8"))
    mode = config["requirement_planner"].get("language_fields", {}).get("mode", "off")
    if mode == "required":
        margin = token_slack(profile)
        # Tokens where a proven counter exists; otherwise the byte bound must hold.
        assert (margin if margin is not None else slack(profile, language_fields=True)[1]) >= 0
    else:
        assert mode == "off", profile.name


def test_the_pinned_token_numbers_are_reproduced_where_the_model_file_is_local() -> None:
    gguf = _local_gguf()
    if gguf is None:
        pytest.skip("the Qwen3.5-2B GGUF is not in this checkout (CI): pinned numbers only")
    from scripts import gguf_token_counter as counter_module
    from scripts import lmf1_experiment as harness

    counter = counter_module.load_counter(gguf)
    for text, ids in SERVER_IDS.items():
        assert counter.ids(text) == ids, text
    config = yaml.safe_load(PROFILES[0].read_text(encoding="utf-8"))
    profile = harness.load_profile(ROOT / "configs/evaluation/lmf1-experiment.example.yaml")
    inputs = harness.load_inputs(ROOT, profile)
    prompts = [*PROBE_PROMPTS, *(row["prompt"] for row in inputs.rows)]
    worst = 0
    for prompt in prompts:
        rendered = _render(config, prompt, language_fields=True)
        assert counter.count(rendered.system_text) == V23_SYSTEM_TOKENS
        worst = max(worst, counter.count(rendered.system_text) + counter.count(rendered.user_text))
    assert worst == V23_WORST_PROMPT_TOKENS


def test_the_pinned_fallback_token_number_is_reproduced_where_the_model_file_is_local(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    gguf = _local_gguf()
    if gguf is None:
        pytest.skip("the Qwen3.5-2B GGUF is not in this checkout (CI): pinned numbers only")
    from scripts import gguf_token_counter as counter_module
    from scripts import lmf1_experiment as harness

    counter = counter_module.load_counter(gguf)
    config = yaml.safe_load(PROFILES[0].read_text(encoding="utf-8"))
    profile = harness.load_profile(ROOT / "configs/evaluation/lmf1-experiment.example.yaml")
    inputs = harness.load_inputs(ROOT, profile)
    prompts = [*PROBE_PROMPTS, *(row["prompt"] for row in inputs.rows)]
    # The request code passes no flag, so the fallback is reached by flipping the default.
    monkeypatch.setattr(
        wire.project_planner_requirement_item_schema,
        "__kwdefaults__",
        {
            **(wire.project_planner_requirement_item_schema.__kwdefaults__ or {}),
            "discriminated_counts": False,
        },
    )
    worst = 0
    for prompt in prompts:
        rendered = _render(config, prompt, language_fields=True)
        worst = max(worst, counter.count(rendered.system_text) + counter.count(rendered.user_text))
    assert worst == V23_FALLBACK_WORST_PROMPT_TOKENS


def test_the_pinned_gguf_identity_is_the_one_the_committed_profiles_name() -> None:
    names = {
        yaml.safe_load(path.read_text(encoding="utf-8"))["vision"]["gguf_sha256"]
        for path in PROFILES
    }
    assert QWEN35_2B_GGUF_SHA256 in names and len(names) == 2
