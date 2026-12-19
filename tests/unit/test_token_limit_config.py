"""R3-TOKEN-CONFIG: every model's output-token limit and the planner attempt cap are config.

Each value is declared in every committed profile at 8192 (user decision 299a), has a
non-default override test and a refusal test, and a managed-local context that cannot hold the
limit plus the stage images fails at load instead of being clamped (CLAUDE.md section 5).
"""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
import yaml

from image_correction.config import RuntimeSettings, load_runtime_settings
from image_correction.contracts import PLANNER_ATTEMPT_PROTOCOL_LIMIT
from image_correction.requirement_ledger import MAX_PLANNER_ATTEMPTS
from tests.support.tracked_configs import tracked_configs
from tests.support.tracked_profiles import C11_SECOND_WINDOW_OVERLAY
from tests.support.vlm_backend_profiles import with_gemini_planner

ROOT = Path(__file__).resolve().parents[2]
TOKEN_LIMIT = 8_192
# Decision 540 raised the Claude cap to 16384 (thinking counts toward it, 8192 cut Haiku planner
# replies); decision 543 re-pinned the byte-pinned decision-412 arm overlay to the same value, so
# no committed Claude block keeps 8192.
CLAUDE_TOKEN_LIMIT = 16_384
MANAGED_PROFILES = (
    "configs/dev.yaml",
    "configs/linux-h200.yaml",
    "configs/evaluation/r3-gen-8gb.example.yaml",
    "configs/evaluation/r3-gen-8gb-correction.example.yaml",
)


def _payload(path: str) -> dict[str, Any]:
    return load_runtime_settings(path, ROOT).settings.model_dump(mode="python")


def _committed_profiles() -> Iterator[tuple[str, dict[str, Any]]]:
    for path in sorted(tracked_configs(ROOT, "*.yaml")):
        raw = yaml.safe_load(path.read_text(encoding="utf-8"))
        if isinstance(raw, dict):
            yield path.relative_to(ROOT).as_posix(), raw


def test_protocol_limit_bounds_the_evidence_schema() -> None:
    assert MAX_PLANNER_ATTEMPTS == PLANNER_ATTEMPT_PROTOCOL_LIMIT == 4


def test_every_committed_profile_declares_8192_output_limits() -> None:
    checked = 0
    for name, raw in _committed_profiles():
        vision = raw.get("vision")
        if isinstance(vision, dict) and "max_output_tokens" in vision:
            assert vision["max_output_tokens"] == TOKEN_LIMIT, name
            for stage, override in (vision.get("stage_overrides") or {}).items():
                if isinstance(override, dict) and "max_output_tokens" in override:
                    assert override["max_output_tokens"] == TOKEN_LIMIT, (name, stage)
            checked += 1
        enhancement = (raw.get("vlm") or {}).get("enhancement")
        if isinstance(enhancement, dict) and "max_output_tokens" in enhancement:
            if name == f"configs/overlays/{C11_SECOND_WINDOW_OVERLAY}":
                assert enhancement["max_output_tokens"] == 1024, name
                assert enhancement["same_intent"]["max_output_tokens"] == 1024, name
            else:
                assert enhancement["max_output_tokens"] == TOKEN_LIMIT, name
            checked += 1
        claude = raw.get("claude")
        if isinstance(claude, dict) and "max_output_tokens" in claude:
            assert claude["max_output_tokens"] == CLAUDE_TOKEN_LIMIT, name
            checked += 1
        thinking = raw.get("thinking")
        if isinstance(thinking, dict) and "max_output_tokens" in thinking:
            assert thinking["max_output_tokens"] == TOKEN_LIMIT, name
            checked += 1
        planner = raw.get("requirement_planner")
        # Overlays carry only the chain; full profiles declare the attempt cap and limits.
        fallback = planner.get("gemini_fallback") if isinstance(planner, dict) else None
        # A bare ``{enabled: false}`` fallback is the switch-off of an overlay (the 691 overlays),
        # not a declaration of the fallback's limits. The overlays also state ``trust_env: false``
        # (test_gemini_trust_env_blocks owns that value), which does not make them a declaration.
        if isinstance(fallback, dict) and set(fallback) - {"trust_env"} != {"enabled"}:
            assert planner["max_attempts"] == 4, name
            assert planner["gemini_fallback"]["max_output_tokens"] == TOKEN_LIMIT, name
            checked += 1
    assert checked >= 60


@pytest.mark.parametrize("profile", MANAGED_PROFILES)
def test_managed_profiles_hold_the_limit_in_the_per_slot_context(profile: str) -> None:
    payload = _payload(profile)
    vision = payload["vision"]
    assert vision["max_output_tokens"] == TOKEN_LIMIT
    assert vision["context_size"] // vision["server_parallel_slots"] > (
        TOKEN_LIMIT + vision["image_max_tokens"]
    )
    assert payload["vlm"]["enhancement"]["max_output_tokens"] == TOKEN_LIMIT


def test_undersized_context_fails_validation_instead_of_clamping() -> None:
    payload = _payload("configs/dev.yaml")
    payload["vision"]["context_size"] = 16_384
    with pytest.raises(ValueError, match="fit below per-slot context"):
        RuntimeSettings.model_validate(payload)

    payload = _payload("configs/dev.yaml")
    payload["vision"]["stage_overrides"]["planner"] = {"max_output_tokens": 14_336}
    with pytest.raises(ValueError, match="fit below per-slot context"):
        RuntimeSettings.model_validate(payload)


def test_vision_output_limit_override_and_refusals() -> None:
    payload = _payload("configs/dev.yaml")
    payload["vision"]["max_output_tokens"] = 2_048
    configured = RuntimeSettings.model_validate(payload)
    assert configured.vision.request_parameters("audit").max_output_tokens == 2_048

    for invalid in (0, 65_537, True, 8_192.0, None):
        payload = _payload("configs/dev.yaml")
        payload["vision"]["max_output_tokens"] = invalid
        with pytest.raises(ValueError):
            RuntimeSettings.model_validate(payload)


def test_enhancer_output_limit_override_and_refusals() -> None:
    payload = _payload("configs/dev.yaml")
    payload["vlm"]["enhancement"]["max_output_tokens"] = 1_024
    configured = RuntimeSettings.model_validate(payload)
    assert configured.vlm is not None
    assert configured.vlm.enhancement.max_output_tokens == 1_024

    # Decision 315: no source ceiling; a value above the former 65,536 bound loads.
    payload = _payload("configs/dev.yaml")
    payload["vlm"]["enhancement"]["max_output_tokens"] = 65_537
    above = RuntimeSettings.model_validate(payload)
    assert above.vlm is not None
    assert above.vlm.enhancement.max_output_tokens == 65_537

    for invalid in (0, -1, True, 8_192.0, None):
        payload = _payload("configs/dev.yaml")
        payload["vlm"]["enhancement"]["max_output_tokens"] = invalid
        with pytest.raises(ValueError):
            RuntimeSettings.model_validate(payload)


def test_planner_attempt_cap_override_and_refusals() -> None:
    payload = _payload("configs/dev.yaml")
    assert payload["requirement_planner"]["max_attempts"] == 4
    for allowed in (2, 3):
        payload["requirement_planner"]["max_attempts"] = allowed
        configured = RuntimeSettings.model_validate(payload)
        assert configured.requirement_planner is not None
        assert configured.requirement_planner.max_attempts == allowed
    # The dev planner backend makes two local attempts: a cap of one would leave one unreachable.
    payload["requirement_planner"]["max_attempts"] = 1
    with pytest.raises(ValueError, match="below the 2 attempts the planner backend can make"):
        RuntimeSettings.model_validate(payload)

    for invalid in (0, -1, PLANNER_ATTEMPT_PROTOCOL_LIMIT + 1, True, 4.0, "4", None):
        payload = _payload("configs/dev.yaml")
        payload["requirement_planner"]["max_attempts"] = invalid
        with pytest.raises(ValueError):
            RuntimeSettings.model_validate(payload)

    raw = yaml.safe_load((ROOT / "configs/dev.yaml").read_text(encoding="utf-8"))
    del raw["requirement_planner"]["max_attempts"]
    with pytest.raises(ValueError):
        RuntimeSettings.model_validate(raw)


def test_gemini_planner_output_limit_override_and_refusals() -> None:
    # Decision 1011: the Gemini planner block exists only when the planner role binds Gemini.
    base = _payload("configs/dev.yaml")
    payload = with_gemini_planner(base, max_output_tokens=4_096)
    configured = RuntimeSettings.model_validate(payload)
    assert configured.requirement_planner is not None
    assert configured.requirement_planner.gemini_planner is not None
    assert configured.requirement_planner.gemini_planner.max_output_tokens == 4_096

    # Decision 315: no source ceiling; a value above the former 65,536 bound loads.
    above = RuntimeSettings.model_validate(with_gemini_planner(base, max_output_tokens=65_537))
    assert above.requirement_planner is not None
    assert above.requirement_planner.gemini_planner is not None
    assert above.requirement_planner.gemini_planner.max_output_tokens == 65_537

    for invalid in (0, -1, True, 8_192.0, None):
        with pytest.raises(ValueError):
            RuntimeSettings.model_validate(with_gemini_planner(base, max_output_tokens=invalid))

    raw = with_gemini_planner(base)
    del raw["requirement_planner"]["gemini_planner"]["max_output_tokens"]
    with pytest.raises(ValueError):
        RuntimeSettings.model_validate(raw)


def test_claude_output_limit_override_and_refusals() -> None:
    payload = _payload("configs/dev.yaml")
    assert payload["claude"]["max_output_tokens"] == CLAUDE_TOKEN_LIMIT
    payload["claude"]["max_output_tokens"] = 2_048
    configured = RuntimeSettings.model_validate(payload)
    assert configured.claude is not None
    assert configured.claude.max_output_tokens == 2_048

    for invalid in (0, True, 8_192.0, None):
        payload = _payload("configs/dev.yaml")
        payload["claude"]["max_output_tokens"] = invalid
        with pytest.raises(ValueError):
            RuntimeSettings.model_validate(payload)
