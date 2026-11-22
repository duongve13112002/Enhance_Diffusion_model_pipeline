"""Audit siblings: explicit evidence and plan values; no model, GPU or network."""

import json
from pathlib import Path
from types import SimpleNamespace

import pytest
from pydantic import TypeAdapter

from scripts import claude_vlm_smoke as smoke
from scripts.r3_e2e import generate_count_sets as counts
from scripts.r3_e2e import tool_config as config
from tests.unit.test_r3_e2e_collector import prompts


@pytest.mark.parametrize("component", [".secrets", ".SeCrEtS", ".SECRETS"])
def test_secret_path_spelling_is_refused_without_filesystem_access(
    tmp_path, component, monkeypatch
):
    def unexpected(*_args, **_kwargs):
        pytest.fail("path syntax must refuse before inspecting any file")

    monkeypatch.setattr(Path, "lstat", unexpected)
    with pytest.raises(config.ToolError, match="unsafe_path"):
        config.project_path(tmp_path, component + "/dummy")


@pytest.mark.parametrize("field", ["classes", "checkable_requirements"])
@pytest.mark.parametrize("value", [None, "text", [None], [" "]])
def test_missing_or_malformed_hard_case_evidence_refuses(field, value):
    rows = prompts()
    if value is None:
        del rows[0][field]
    else:
        rows[0][field] = value
    with pytest.raises(config.ToolError, match="invalid_prompt_annotations"):
        config.parse_prompts(json.dumps(rows).encode())
    policy = config.HardCaseConfig(
        classes=["negation"], minimum_requirements=1, references_per_prompt=1
    )
    with pytest.raises(config.ToolError, match="invalid_prompt_annotations"):
        config.hard_case_selection(policy, rows, {}, 3)


def test_explicit_empty_and_nondefault_annotations_change_selection():
    rows = prompts()
    policy = config.HardCaseConfig(
        classes=["negation"], minimum_requirements=2, references_per_prompt=1
    )
    assert config.hard_case_selection(policy, rows, {}, 3)["prompts"] == {}
    rows[0].update(classes=["negation"], checkable_requirements=["first", "second"])
    result = config.hard_case_selection(
        policy, config.parse_prompts(json.dumps(rows).encode()), {}, 3
    )
    assert result["prompts"]["e2e-0"]["reasons"] == ["negation", "requirement_count"]


def test_count_tool_does_not_pin_configured_prompt_geometry_or_count_choices():
    profile = (
        Path(__file__).resolve().parents[2]
        / "configs/evaluation/count-verifier-generation-plan.example.json"
    )
    raw = json.loads(profile.read_text(encoding="utf-8"))["defaults"]
    configured = counts.Defaults.model_validate(
        {**raw, "cool_below_celsius": 123, "size": "100000x1"}
    )
    assert configured.cool_below_celsius == 123 and configured.size == "100000x1"
    assert counts.parse_count("1000", "fixture") == 1000
    assert len(TypeAdapter(counts.Text).validate_python("x" * 2001)) == 2001
    assert counts.ClaimNumeral(value=1001, quote="x" * 257).value == 1001
    for key in ("cool_below_celsius", "size"):
        missing = dict(raw)
        del missing[key]
        with pytest.raises(ValueError):
            counts.Defaults.model_validate(missing)


@pytest.mark.asyncio
async def test_smoke_missing_endpoint_refuses_before_credentials_or_provider(monkeypatch):
    configured = SimpleNamespace(
        enabled=True, base_url=None, roles=SimpleNamespace(allows=lambda _: True)
    )
    resolved = SimpleNamespace(
        settings=SimpleNamespace(claude=configured, policy=SimpleNamespace(allow_cloud=True))
    )
    monkeypatch.setattr(
        smoke, "refuse_sdk_environment", lambda: pytest.fail("must refuse before side effects")
    )
    with pytest.raises(ValueError, match="claude_smoke_endpoint_required"):
        await smoke.run_live(resolved, "planner", 1)
