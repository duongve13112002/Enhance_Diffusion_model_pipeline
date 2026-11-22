"""Required experiment choices and authoritative floors; CPU doubles, no provider calls."""

import asyncio
import dataclasses
import json

import pytest
from pydantic import ValidationError

from image_correction import gemini_reference_smoke as smoke
from image_correction.qualification_settings import QualificationFixturePlan
from tests.unit import test_gemini_reference_smoke as smoke_fixture
from tests.unit.test_gemini_reference_smoke import (
    options,
    reference_profile,
)

project_root = smoke_fixture.project_root


def _write(root, payload):
    path = root / "configs/reference-plan-test.json"
    path.write_text(json.dumps(payload), encoding="utf-8")
    return path


@pytest.mark.parametrize("key", tuple(smoke.GeminiReferenceOptions.model_fields))
def test_run_plan_refuses_each_absent_choice(project_root, project_tmp, key):
    payload = options(project_tmp).model_dump(mode="json")
    del payload[key]
    with pytest.raises(ValidationError):
        smoke.load_reference_run_plan(project_root, _write(project_root, payload))


def test_run_plan_preserves_alternative_choices(project_root, project_tmp):
    selected = options(
        project_tmp, color_distance=0.04, minimum_fraction=0.8, minimum_ab_margin=0.7
    )
    assert (
        smoke.load_reference_run_plan(
            project_root, _write(project_root, selected.model_dump(mode="json"))
        )
        == selected
    )
    path = _write(project_root, selected.model_dump(mode="json"))
    path.write_bytes(b'{"experiment":null,"experiment":null}')
    with pytest.raises(ValueError):
        smoke.load_reference_run_plan(project_root, path)
    path.write_bytes(b"[" * 65 + b"0" + b"]" * 65)
    with pytest.raises(ValueError):
        smoke.load_reference_run_plan(project_root, path)
    with pytest.raises(ValueError):
        smoke.load_reference_run_plan(project_root, "../outside.json")
    path.write_bytes(b" " * (smoke._MAX_REPORT_BYTES + 1))
    with pytest.raises(smoke.GeminiReferenceError, match="parser bound"):
        smoke.load_reference_run_plan(project_root, path)


@pytest.mark.parametrize(
    "field,value", [("minimum_fraction_floor", 0.75), ("minimum_ab_margin_floor", 0.7)]
)
def test_profile_floor_override_refuses_before_accounting_or_client(
    project_root, project_tmp, monkeypatch, field, value
):
    resolved = reference_profile(project_root)
    criteria = resolved.settings.qualification
    plan = QualificationFixturePlan.model_validate(
        {**criteria.fixture_plan.model_dump(mode="json"), field: value}
    )
    resolved = dataclasses.replace(
        resolved,
        settings=resolved.settings.model_copy(
            update={"qualification": criteria.model_copy(update={"fixture_plan": plan})}
        ),
    )
    monkeypatch.setattr(smoke, "_invocation_lock", lambda *_: pytest.fail("accounting reached"))
    with pytest.raises(smoke.GeminiReferenceError, match="configured floors"):
        asyncio.run(smoke.run_reference_qualification(resolved, options(project_tmp)))


def test_profile_floor_can_change_without_a_source_floor(project_root, project_tmp):
    resolved = reference_profile(project_root)
    criteria = resolved.settings.qualification
    plan = QualificationFixturePlan.model_validate(
        {
            **criteria.fixture_plan.model_dump(mode="json"),
            "minimum_fraction_floor": 0.3,
            "minimum_ab_margin_floor": 0.1,
        }
    )
    resolved = dataclasses.replace(
        resolved,
        settings=resolved.settings.model_copy(
            update={"qualification": criteria.model_copy(update={"fixture_plan": plan})}
        ),
    )
    smoke._require_options_policy(
        resolved, options(project_tmp, minimum_fraction=0.4, minimum_ab_margin=0.15)
    )


def test_cli_cloud_veto_in_the_plan_refuses_before_settings_or_provider(
    project_root, project_tmp, monkeypatch
):
    plan = _write(project_root, options(project_tmp, allow_cloud=False).model_dump(mode="json"))
    monkeypatch.setattr(
        smoke, "load_runtime_settings", lambda *_: pytest.fail("settings load reached")
    )
    assert (
        smoke.main(
            [
                "--config",
                "unused.yaml",
                "--project-root",
                str(project_root),
                "--run-plan",
                str(plan),
                "--allow-cloud",
            ]
        )
        == 1
    )
