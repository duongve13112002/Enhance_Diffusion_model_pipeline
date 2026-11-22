"""Profile overrides/refusals and CPU-only numerical evidence for hardcode repairs."""

from __future__ import annotations

import copy
import math
import unicodedata
from pathlib import Path
from types import SimpleNamespace

import pytest
import yaml
from hypothesis import assume, given
from hypothesis import strategies as st

from image_correction.config import load_runtime_settings
from image_correction.rights_classes import _looks_like_class_marker
from scripts.r3_e2e import add_review, tool_config, unblind_e2e_results
from tests.unit.test_r3_e2e_add_review import add_fixture

ROOT = Path(__file__).resolve().parents[2]
EXAMPLE = ROOT / "configs/evaluation/r3-e2e-collector.example.yaml"


def test_confidence_and_false_pass_target_are_profile_owned_and_effective(
    project_tmp: Path,
) -> None:
    raw = yaml.safe_load(EXAMPLE.read_text(encoding="utf-8"))
    raw["confidence_alpha"] = 0.1
    raw["add_review"]["false_pass_target_rate"] = 0.08
    settings = tool_config.EvaluationConfig.model_validate(raw)
    manifest, export, _, _ = add_fixture(project_tmp, ("passed",) * 30)
    report = add_review.verify_add_reviews(
        project_tmp,
        manifest,
        export,
        binding_dir=manifest.parent / "add-display-bindings",
        confidence_alpha=settings.confidence_alpha,
        false_pass_target_rate=settings.add_review.false_pass_target_rate,
    )
    assert report["schema_version"] == "r3-e2e-add-audit-v2"
    assert report["false_pass"]["confidence_level"] == 0.9
    assert report["false_pass"]["target"] == 0.08
    assert report["false_pass"]["cp_upper_bound"] == pytest.approx(1 - math.pow(0.1, 1 / 30))
    assert report["false_pass"]["passed"] is True


@pytest.mark.parametrize("field", ["confidence_alpha", "false_pass_target_rate"])
@pytest.mark.parametrize("value", [None, -0.1, 1.1, float("nan"), float("inf"), True])
def test_statistical_policy_refuses_invalid_values(field: str, value: object) -> None:
    raw = yaml.safe_load(EXAMPLE.read_text(encoding="utf-8"))
    owner = raw if field == "confidence_alpha" else raw["add_review"]
    owner[field] = value
    with pytest.raises(ValueError):
        tool_config.EvaluationConfig.model_validate(raw)


@pytest.mark.parametrize("field", ["confidence_alpha", "false_pass_target_rate"])
def test_statistical_policy_refuses_omission(field: str) -> None:
    raw = yaml.safe_load(EXAMPLE.read_text(encoding="utf-8"))
    owner = raw if field == "confidence_alpha" else raw["add_review"]
    del owner[field]
    with pytest.raises(ValueError):
        tool_config.EvaluationConfig.model_validate(raw)


@pytest.mark.parametrize("alpha", [0.0, 1.0, float("nan"), -0.1])
def test_the_statistic_refuses_invalid_confidence_even_at_zero_successes(alpha: float) -> None:
    with pytest.raises(ValueError, match="alpha"):
        unblind_e2e_results.clopper_pearson_lower_bound(0, 10, alpha=alpha)


def test_an_unknown_memory_confirmer_never_enters_the_claude_branch() -> None:
    settings = load_runtime_settings("configs/dev.yaml", ROOT).settings
    pipeline = copy.copy(settings.generation_pipeline)
    assert pipeline is not None
    block = SimpleNamespace(mode="on", confirmers=(SimpleNamespace(provider_id="future"),))
    pipeline = pipeline.model_copy(update={"model_memory_pass": block})
    changed = settings.model_copy(update={"generation_pipeline": pipeline})
    with pytest.raises(ValueError, match="unsupported model_memory_pass confirmer provider"):
        changed.validate_model_memory_confirmers()


@given(st.characters(categories=("Ll", "Lu", "Lo")))
def test_rights_marker_refusal_has_no_handselected_script_exceptions(character: str) -> None:
    normalized = unicodedata.normalize("NFKD", unicodedata.normalize("NFKC", character).casefold())
    assume(any(c.isalpha() and not c.isascii() for c in normalized))
    assert _looks_like_class_marker("marker" + character)
