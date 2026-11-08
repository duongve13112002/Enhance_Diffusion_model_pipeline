"""Explicit labelled model-output doubles, never licence/policy text interpreters."""

from __future__ import annotations

import json
import unicodedata
from pathlib import Path
from typing import Any

from scripts.r3_e2e.licence_model import MEANING_FIELDS, RightsModelConfig, RightsSession

# Synthetic wire examples for parametrized tests, never the runtime licence policy.
LICENSES = frozenset(
    {"CC0-1.0"}
    | {
        f"CC-{kind}-{version}"
        for kind in ("BY", "BY-SA")
        for version in ("1.0", "2.0", "2.5", "3.0", "4.0")
    }
)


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
            "evidence": {
                **{key: [quote] for key in MEANING_FIELDS},
                "jurisdiction": [quote] if self.fields["jurisdiction"] is not None else None,
            },
        }


def model_session(**fields: Any) -> RightsSession:
    # A fixed synthetic assessment, not a claim about the title's actual meaning.
    output = {
        "license_id": "CC-BY-4.0",
        "license_url": "https://creativecommons.org/licenses/by/4.0/",
        "jurisdiction": None,
        "attribution_duty": True,
        "share_alike": False,
        "commercial_use": True,
        "derivative_use": True,
        "policy_allowed": True,
        **fields,
    }
    return RightsSession(model_config(), FixedModel(output))


def licence_session(code: str, *, jurisdiction: str | None = None, **fields: Any) -> RightsSession:
    """Declare a synthetic wire identity explicitly; never extract it from metadata."""
    family, version = code.rsplit("-", 1)
    path = "publicdomain/zero" if family == "CC0" else "licenses/" + family[3:].lower()
    suffix = "" if jurisdiction is None else jurisdiction + "/"
    return model_session(
        license_id=code,
        license_url=f"https://creativecommons.org/{path}/{version}/{suffix}",
        jurisdiction=jurisdiction,
        **fields,
    )
