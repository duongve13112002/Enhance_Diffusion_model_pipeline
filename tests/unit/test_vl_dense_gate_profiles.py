"""The N059 dense gate of the VL-2B text channel is a profile value only (decision 566).

Evidence class: ``unit``. ``knowledge.auto_bundle.min_dense_cosine`` is 0.42 in every committed
profile whose knowledge engine is Qwen3-VL-Embedding-2B at 1024 dimensions (the user's choice
against the rule value 0.4242; the false-accept upper bound 0.268 against the 0.10 target is a
recorded shortfall, not a pass). The number lives only in the profiles: the field has no source
default, a different value loads, and a missing or invalid value is refused (CLAUDE.md section 5).
"""

from __future__ import annotations

import copy
import re
from pathlib import Path
from typing import Any

import pytest
import yaml
from pydantic import ValidationError

from image_correction.config import KnowledgeAutoBundleSettings, RuntimeSettings
from tests.support.tracked_configs import tracked_configs

ROOT = Path(__file__).resolve().parents[2]
VL_MODEL = "Qwen/Qwen3-VL-Embedding-2B"
VL_WIDTH = 1024
# Test-only: the committed decision 566 value that the profiles must carry.
COMMITTED_GATE = 0.42
# A committed profile on another embedding engine must name its own calibrated floor here.
OTHER_ENGINE_FLOORS: dict[str, float] = {}


def _profiles() -> dict[str, dict[str, Any]]:
    found: dict[str, dict[str, Any]] = {}
    for path in sorted(tracked_configs(ROOT, "*.yaml")):
        text = path.read_text(encoding="utf-8")
        if not (
            re.search(r"^schema_version:", text, re.M)
            and re.search(r"^knowledge:", text, re.M)
            and re.search(r"^  auto_bundle:", text, re.M)
        ):
            continue
        payload = yaml.safe_load(text)
        if isinstance(payload, dict) and isinstance(payload.get("knowledge"), dict):
            found[path.relative_to(ROOT).as_posix()] = payload
    return found


PROFILES = _profiles()
NAMES = sorted(PROFILES)


def _is_vl(payload: dict[str, Any]) -> bool:
    embedding = payload["knowledge"]["embedding"]
    return bool(embedding["model"] == VL_MODEL and embedding["dimensions"] == VL_WIDTH)


def test_the_profile_scan_finds_the_committed_knowledge_profiles() -> None:
    assert len(NAMES) >= 13
    assert "configs/dev.yaml" in NAMES and "configs/services/knowledge.example.yaml" in NAMES


@pytest.mark.parametrize("name", NAMES)
def test_every_committed_profile_carries_its_decision_566_gate(name: str) -> None:
    gate = PROFILES[name]["knowledge"]["auto_bundle"]["min_dense_cosine"]

    if _is_vl(PROFILES[name]):
        assert gate == COMMITTED_GATE
    else:
        assert name in OTHER_ENGINE_FLOORS and gate == OTHER_ENGINE_FLOORS[name]


@pytest.mark.parametrize("name", NAMES)
def test_a_different_gate_loads_from_the_profile(name: str) -> None:
    payload = copy.deepcopy(PROFILES[name])
    payload["knowledge"]["auto_bundle"]["min_dense_cosine"] = 0.5

    settings = RuntimeSettings.model_validate(payload)

    assert settings.knowledge is not None
    assert settings.knowledge.auto_bundle.min_dense_cosine == 0.5


@pytest.mark.parametrize("name", ["configs/dev.yaml", "configs/services/knowledge.example.yaml"])
def test_a_missing_gate_is_refused(name: str) -> None:
    payload = copy.deepcopy(PROFILES[name])
    del payload["knowledge"]["auto_bundle"]["min_dense_cosine"]

    with pytest.raises(ValidationError, match="every setting explicitly"):
        RuntimeSettings.model_validate(payload)


@pytest.mark.parametrize("bad", [1.5, -1.5, float("nan"), float("inf"), "0.42", None])
def test_an_invalid_gate_is_refused(bad: object) -> None:
    payload = copy.deepcopy(PROFILES["configs/dev.yaml"])
    payload["knowledge"]["auto_bundle"]["min_dense_cosine"] = bad

    with pytest.raises(ValidationError):
        RuntimeSettings.model_validate(payload)


def test_the_gate_has_no_source_default_and_no_source_copy_of_the_value() -> None:
    assert KnowledgeAutoBundleSettings.model_fields["min_dense_cosine"].is_required()
    pattern = re.compile(
        r"min_dense_cosine[^\n]{0,60}\b0?\.42\b|\b0?\.42\b[^\n]{0,60}min_dense_cosine"
    )
    hits = [
        path.relative_to(ROOT).as_posix()
        for path in sorted((ROOT / "src").rglob("*.py"))
        if pattern.search(path.read_text(encoding="utf-8"))
    ]
    assert hits == []
