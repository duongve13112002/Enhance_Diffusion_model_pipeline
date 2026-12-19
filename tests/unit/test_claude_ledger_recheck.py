"""Decision 1011 retired the decision-547 Claude ledger recheck of the prompt enhancer.

An untrusted candidate ledger is never re-authored by a second model, so the profile key is
refused by name instead of being ignored. CPU only; no provider call.
"""

from __future__ import annotations

from typing import Any

import pytest
import yaml
from pydantic import ValidationError

from image_correction.config import GenerationEnhancementSettings
from tests.unit.claude_fixtures import ROOT


def committed_enhancement() -> dict[str, Any]:
    raw = yaml.safe_load((ROOT / "configs/dev.yaml").read_text(encoding="utf-8"))
    return dict(raw["generation_pipeline"]["enhancement"])


def test_committed_profiles_carry_no_ledger_recheck_key() -> None:
    assert "claude_ledger_recheck" not in committed_enhancement()
    GenerationEnhancementSettings.model_validate(committed_enhancement())


@pytest.mark.parametrize("value", [False, True])
def test_the_retired_ledger_recheck_key_is_refused_by_name(value: bool) -> None:
    raw = committed_enhancement() | {"claude_ledger_recheck": value}
    with pytest.raises(ValidationError, match="vlm_backend_fallback_refused"):
        GenerationEnhancementSettings.model_validate(raw)
