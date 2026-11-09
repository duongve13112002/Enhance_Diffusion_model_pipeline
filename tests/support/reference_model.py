"""Explicit labelled content-policy model doubles, never prose interpreters."""

from __future__ import annotations

import json
import unicodedata
from pathlib import Path
from typing import Any

from scripts.r3_e2e.licence_model import MEANING_FIELDS, RightsModelConfig, RightsSession


def model_config(**overrides: Any) -> RightsModelConfig:
    root = Path(__file__).resolve().parents[2]
    raw = json.loads(
        (root / "scripts/r3_e2e/rights_model.example.json").read_text(encoding="utf-8")
    )
    return RightsModelConfig.model_validate({**raw, "call_budget": 1000, **overrides})


class FixedModel:
    """The test declares every semantic answer; metadata is used only to bind evidence."""

    def __init__(self, fields: dict[str, Any]) -> None:
        self.fields, self.calls = fields, []

    def __call__(self, payload: dict[str, Any]) -> dict[str, Any]:
        self.calls.append(payload)
        metadata = json.loads(payload["messages"][1]["content"])
        text = unicodedata.normalize("NFC", metadata["title"])
        quote = {"path": ["title"], "start": 0, "end": len(text), "text": text}
        return {
            **self.fields,
            "evidence": {key: [quote] for key in MEANING_FIELDS},
        }


def model_session(**fields: Any) -> RightsSession:
    # A fixed synthetic assessment, not a claim about the title's actual meaning.
    output = {
        "policy_allowed": True,
        **fields,
    }
    return RightsSession(model_config(), FixedModel(output))
