"""``correction.declared_kind_keys``: declared, overridable, bound at load, refused if bad.

Decision 589: the structural key names that declare a requirement kind in tag, JSON and XML
prompts are a validated profile value; the source holds no key list and refuses when unbound.
"""

from __future__ import annotations

from pathlib import Path

import pytest
import yaml

from image_correction import prompt_segments
from image_correction.audit_plan import RequirementKind
from image_correction.config import RuntimeSettings, load_runtime_settings
from image_correction.production_prompt_formats import classify_legacy_prompt_format
from image_correction.prompt_segments import (
    PromptSegmentationError,
    bind_declared_kind_keys,
    declared_kind_keys,
    segment_prompt,
)
from image_correction.prompts import PromptFormat, PromptRole, build_prompt_envelope
from tests.support.tracked_configs import tracked_configs
from tests.support.tracked_profiles import is_partial_overlay

ROOT = Path(__file__).resolve().parents[2]


def _profiles() -> list[Path]:
    """Every tracked, non-overlay profile that carries a ``correction`` block."""
    found = []
    for path in tracked_configs(ROOT, "*.yaml"):
        if is_partial_overlay(path.relative_to(ROOT).as_posix()):
            continue
        loaded = yaml.safe_load(path.read_text(encoding="utf-8"))
        if isinstance(loaded, dict) and isinstance(loaded.get("correction"), dict):
            found.append(path)
    return sorted(found)


def dev_payload() -> dict[str, object]:
    return load_runtime_settings("configs/dev.yaml", ROOT).settings.model_dump(mode="python")


def _tags(raw: str) -> prompt_segments.PromptSegment:
    envelope = build_prompt_envelope(
        prompt_id="p",
        role=PromptRole.ORIGINAL,
        raw_content=raw,
        declared_format=PromptFormat.TAGS,
        content_type=None,
    )
    (first, *_rest) = segment_prompt(envelope)
    return first


def test_the_profile_set_under_test_is_not_empty() -> None:
    assert len(_profiles()) >= 12


@pytest.mark.parametrize("path", _profiles(), ids=lambda path: path.relative_to(ROOT).as_posix())
def test_every_correction_capable_profile_carries_the_same_table(path: Path) -> None:
    table = yaml.safe_load(path.read_text(encoding="utf-8"))["correction"]["declared_kind_keys"]
    reference = yaml.safe_load((ROOT / "configs/dev.yaml").read_text(encoding="utf-8"))
    assert table == reference["correction"]["declared_kind_keys"]
    assert len(table) == 16


def test_loading_a_profile_binds_its_table() -> None:
    bind_declared_kind_keys({"zzz": "entity"})
    loaded = load_runtime_settings("configs/dev.yaml", ROOT).settings
    assert loaded.correction is not None
    assert dict(declared_kind_keys()) == {
        name: RequirementKind(kind) for name, kind in loaded.correction.declared_kind_keys.items()
    }


def test_the_bound_table_decides_the_tag_span_and_kind() -> None:
    plain = _tags("thing: red cup, other")
    assert plain.declared_kind is None
    assert plain.text == "thing: red cup"
    bind_declared_kind_keys({"thing": "entity"})
    typed = _tags("thing: red cup, other")
    assert typed.declared_kind is RequirementKind.ENTITY
    assert typed.text == "red cup"
    assert classify_legacy_prompt_format("thing: red cup") is PromptFormat.TAGS


def test_an_unbound_process_refuses_to_segment_or_classify(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(prompt_segments, "_declared_kind_keys", None)
    with pytest.raises(PromptSegmentationError, match="declared_kind_keys is not bound"):
        declared_kind_keys()
    envelope = build_prompt_envelope(
        prompt_id="p",
        role=PromptRole.ORIGINAL,
        raw_content="a red cup",
        declared_format=PromptFormat.NATURAL_LANGUAGE,
        content_type=None,
    )
    with pytest.raises(PromptSegmentationError, match="not bound"):
        segment_prompt(envelope)
    with pytest.raises(PromptSegmentationError, match="not bound"):
        classify_legacy_prompt_format("entity: cup")


@pytest.mark.parametrize("bad", [{"": "entity"}, {"Entity": "entity"}, {" a": "entity"}])
def test_binding_refuses_a_name_that_is_not_case_folded(bad: dict[str, str]) -> None:
    with pytest.raises(PromptSegmentationError, match="case-folded"):
        bind_declared_kind_keys(bad)


def test_binding_refuses_an_unknown_kind() -> None:
    with pytest.raises(PromptSegmentationError, match="unknown kind"):
        bind_declared_kind_keys({"thing": "user_prompt"})


def test_dev_profile_accepts_an_override_and_refuses_an_absent_key() -> None:
    payload = dev_payload()
    baseline = RuntimeSettings.model_validate(payload)
    payload["correction"]["declared_kind_keys"] = {"thing": "entity", "never": "negative"}
    override = RuntimeSettings.model_validate(payload)
    assert override.correction is not None
    assert override.correction.declared_kind_keys == {"thing": "entity", "never": "negative"}
    assert override.model_dump(mode="json") != baseline.model_dump(mode="json")
    del payload["correction"]["declared_kind_keys"]
    with pytest.raises(ValueError, match="must declare every setting explicitly"):
        RuntimeSettings.model_validate(payload)


@pytest.mark.parametrize(
    "value",
    [{}, None, [], "entity", {"Entity": "entity"}, {"": "entity"}, {"x": "nope"}, {"x": 1}],
)
def test_an_invalid_table_is_refused(value: object) -> None:
    payload = dev_payload()
    payload["correction"]["declared_kind_keys"] = value
    with pytest.raises(ValueError, match="declared_kind_keys"):
        RuntimeSettings.model_validate(payload)
