"""Decision 655 laptop demo overlay: the 649 Haiku store transfer reader over the 8 GB profiles.

CPU only: schema validation of composed dictionaries and file hashes. No provider call, no network.
"""

from __future__ import annotations

import copy
import hashlib
from pathlib import Path
from typing import Any

import pytest
import yaml

from image_correction.config import RuntimeSettings, references_without_store_reader
from image_correction.vast_flow_profile import merge_overlay
from tests.support.tracked_profiles import is_partial_overlay

ROOT = Path(__file__).resolve().parents[2]
OVERLAY = ROOT / "configs/overlays/demo-8gb-store-reader.yaml"
VAST_OVERLAYS = tuple(
    ROOT / f"configs/overlays/vast-{name}.yaml" for name in ("edit", "generation")
)
BASES = {
    "r3-gen-8gb": "f5cf2075c67ec9411ff08f07c0b86bcd50e04d47606102440029467d7fb3e136",
    "r3-gen-8gb-correction": "702f423944345b3faf0b73d3be440d9e2cdee7d5a9ac209642a294ab192ce64a",
}


def _load(path: Path) -> dict[str, Any]:
    loaded = yaml.safe_load(path.read_text(encoding="utf-8"))
    assert isinstance(loaded, dict)
    return loaded


def _base(name: str) -> dict[str, Any]:
    return _load(ROOT / f"configs/evaluation/{name}.example.yaml")


def _composed(name: str, *, overlay: dict[str, Any] | None = None) -> dict[str, Any]:
    document = _base(name)
    merge_overlay(document, copy.deepcopy(overlay if overlay is not None else _load(OVERLAY)))
    return document


def _with_auto_references(settings: RuntimeSettings) -> RuntimeSettings:
    """An unvalidated copy with every present automatic reference path on (labelled)."""

    update: dict[str, Any] = {}
    if settings.correction is not None and settings.correction.references is not None:
        references = settings.correction.references.model_copy(update={"mode": "auto"})
        update["correction"] = settings.correction.model_copy(update={"references": references})
    if settings.generation_pipeline is not None:
        retrieval = settings.generation_pipeline.retrieval.model_copy(update={"mode": "auto"})
        update["generation_pipeline"] = settings.generation_pipeline.model_copy(
            update={"retrieval": retrieval}
        )
    assert update, "the profile has no reference path to turn on"
    return settings.model_copy(update=update)


@pytest.mark.parametrize("name", sorted(BASES))
def test_the_committed_8gb_profile_bytes_are_unchanged(name: str) -> None:
    path = ROOT / f"configs/evaluation/{name}.example.yaml"

    assert hashlib.sha256(path.read_bytes()).hexdigest() == BASES[name]


def test_the_overlay_is_a_labelled_fragment_that_adds_only_the_reader() -> None:
    raw = _load(OVERLAY)
    text = OVERLAY.read_text(encoding="utf-8")

    assert "schema_version" not in raw and "profile" not in raw
    assert set(raw) == {"requirement_planner", "claude", "knowledge"}
    assert "decision 655" in text and "decision 649" in text
    assert is_partial_overlay("configs/overlays/demo-8gb-store-reader.yaml")
    # The USD figure is the user's: the committed value refuses every call until it is given.
    assert raw["claude"]["escalation"]["budget"]["usd"]["monthly_credit_usd"] == {"2026-11": 0.0}


@pytest.mark.parametrize("name", sorted(BASES))
def test_the_overlay_composes_on_each_8gb_profile_with_the_649_window(name: str) -> None:
    settings = RuntimeSettings.model_validate(_composed(name))

    claude = settings.claude
    assert claude is not None and claude.enabled and settings.policy.allow_cloud
    assert claude.ledger.reader_window == "store-transfer-649"
    assert claude.ledger.max_successful_calls == 5000
    assert claude.ledger.role_limits.reader == 5000
    assert claude.roles.reader.enabled
    assert not claude.escalation.enabled  # the named window is dedicated to the reader role
    planner = settings.requirement_planner
    assert planner is not None and planner.language_fields.mode == "required"
    consumer = planner.language_fields.model_text_reader
    assert (consumer.mode, consumer.provider_id) == ("judge", "claude")
    assert settings.knowledge is not None
    index = settings.knowledge.index.transfer_reader
    assert (index.mode, index.provider_id) == ("judge", "claude")
    assert claude.escalation.budget.usd.monthly_credit_usd["2026-11"] == 0.0
    # No second paid role: only the reader is on.
    assert not claude.escalation.roles.planner.enabled
    assert not any(role.enabled for role in (claude.roles.audit, claude.roles.verification))


@pytest.mark.parametrize("name", sorted(BASES))
def test_the_window_matches_the_vast_overlays_and_the_predicate_follows_the_reader(
    name: str,
) -> None:
    for path in VAST_OVERLAYS:
        window = _load(path)["claude"]["ledger"]
        ledger = _load(OVERLAY)["claude"]["ledger"]
        assert {key: ledger[key] for key in window} == window

    bare = RuntimeSettings.model_validate(_base(name))
    composed = RuntimeSettings.model_validate(_composed(name))
    # Both committed 8 GB profiles keep every automatic reference path off, so neither trips the
    # predicate; turning the paths on shows the reader is what keeps the composed profile valid.
    assert references_without_store_reader(bare) is False
    assert references_without_store_reader(composed) is False
    assert references_without_store_reader(_with_auto_references(bare)) is True
    assert references_without_store_reader(_with_auto_references(composed)) is False


@pytest.mark.parametrize("name", sorted(BASES))
def test_a_profile_without_the_window_name_or_its_ceiling_is_refused(name: str) -> None:
    for drop in ("reader_window", "role_limits"):
        overlay = _load(OVERLAY)
        if drop == "reader_window":
            del overlay["claude"]["ledger"]["reader_window"]
        else:
            overlay["claude"]["ledger"]["role_limits"]["reader"] = 0
        with pytest.raises(ValueError, match=r"reader_window|role_limits\.reader"):
            RuntimeSettings.model_validate(_composed(name, overlay=overlay))


@pytest.mark.parametrize("name", sorted(BASES))
def test_the_store_policy_must_match_the_consumer_reader(name: str) -> None:
    overlay = _load(OVERLAY)
    overlay["knowledge"]["index"]["transfer_reader"]["timeout_seconds"] = 31.0

    with pytest.raises(ValueError, match="transfer_reader must match"):
        RuntimeSettings.model_validate(_composed(name, overlay=overlay))
