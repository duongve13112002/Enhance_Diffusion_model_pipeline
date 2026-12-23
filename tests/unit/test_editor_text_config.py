"""``correction.editor_text``: declared, overridable, refused if absent or bad (decision 1064)."""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
import yaml

from image_correction.config import (
    DIRECT_EDITOR_TEXT_PROJECTIONS,
    CorrectionEditorTextSettings,
    RuntimeSettings,
    load_runtime_settings,
    runtime_settings_identity_payload,
)
from image_correction.editor_projection import editor_text_plan
from tests.support.tracked_configs import tracked_configs

ROOT = Path(__file__).resolve().parents[2]
# A profile whose ordered route compiles ``qwen_image_indexed_v1``, one with a direct form.
DIRECT_PROFILE = "configs/external-sglang-qwen-image-2-1.example.yaml"
# A profile whose ordered routes have none.
PLAIN_PROFILE = "configs/dev.yaml"
TODAY = {"form": "checklist", "exclude_changed_from_keep": False}


def payload_for(profile: str, **changes: Any) -> dict[str, Any]:
    payload = load_runtime_settings(profile, ROOT).settings.model_dump(mode="python")
    payload["correction"]["editor_text"].update(changes)
    return payload


def job(**changes: Any) -> dict[str, Any]:
    """The job facts the plan is derived from (labelled doubles of a plan and a request)."""

    return {
        "plan": SimpleNamespace(edit_job="edit-v1"),
        "request": SimpleNamespace(original_prompt="Đổi khăn sang màu xanh", upstream_metadata={}),
        **changes,
    }


def test_every_profile_that_declares_the_correction_policy_states_todays_values() -> None:
    blocks = {}
    for path in tracked_configs(ROOT, "*.yaml"):
        document = yaml.safe_load(path.read_text(encoding="utf-8"))
        correction = document.get("correction") if isinstance(document, dict) else None
        if isinstance(correction, dict) and "planning_dispatch" in correction:
            blocks[path.relative_to(ROOT).as_posix()] = correction.get("editor_text")
    assert len(blocks) == 12
    assert {name for name, block in blocks.items() if block != TODAY} == set()


def test_todays_values_are_inert_and_every_other_value_moves_the_identity() -> None:
    today = runtime_settings_identity_payload(
        RuntimeSettings.model_validate(payload_for(DIRECT_PROFILE))
    )
    assert "editor_text" not in today["correction"]
    for changes in (
        {"exclude_changed_from_keep": True},
        {"form": "direct", "exclude_changed_from_keep": True},
    ):
        settings = RuntimeSettings.model_validate(payload_for(DIRECT_PROFILE, **changes))
        identity = runtime_settings_identity_payload(settings)
        assert identity["correction"].pop("editor_text") == {**TODAY, **changes}
        assert identity == today


def test_each_value_selects_its_own_editor_text() -> None:
    """The non-default override of both keys, through the one function every caller uses."""

    def derived(**changes: Any) -> Any:
        settings = RuntimeSettings.model_validate(payload_for(DIRECT_PROFILE, **changes))
        assert settings.correction is not None
        route = settings.correction.candidate_policy.route_chain[0]
        return editor_text_plan(settings, service_id=route, **job())

    assert derived() is None
    cleaned = derived(exclude_changed_from_keep=True)
    assert cleaned is not None and cleaned.sentence is None
    direct = derived(form="direct", exclude_changed_from_keep=True)
    assert direct is not None and direct.sentence == "Đổi khăn sang màu xanh"


def test_the_sentence_is_left_out_for_a_scene_job_and_for_a_route_without_a_direct_form() -> None:
    settings = RuntimeSettings.model_validate(
        payload_for(DIRECT_PROFILE, form="direct", exclude_changed_from_keep=True)
    )
    assert settings.correction is not None
    route = settings.correction.candidate_policy.route_chain[0]
    scene = editor_text_plan(settings, service_id=route, **job(plan=SimpleNamespace(edit_job=None)))
    assert scene is not None and scene.sentence is None
    unknown = editor_text_plan(settings, service_id="no-such-route", **job())
    assert unknown is not None and unknown.sentence is None


def test_the_direct_form_needs_the_exclusion_and_a_route_that_has_it() -> None:
    with pytest.raises(ValueError, match="form direct requires exclude_changed_from_keep"):
        RuntimeSettings.model_validate(payload_for(DIRECT_PROFILE, form="direct"))
    with pytest.raises(ValueError, match=r"editor_text\.form direct needs a Gemini route"):
        RuntimeSettings.model_validate(
            payload_for(PLAIN_PROFILE, form="direct", exclude_changed_from_keep=True)
        )
    # The same profile accepts the cleaned checklist, so the refusal is the direct form alone.
    RuntimeSettings.model_validate(payload_for(PLAIN_PROFILE, exclude_changed_from_keep=True))


@pytest.mark.parametrize("projection", ["flux_correction_compact_v1", "sdxl_clip_v1"])
def test_a_projection_without_a_direct_renderer_is_not_listed(projection: str) -> None:
    assert projection not in DIRECT_EDITOR_TEXT_PROJECTIONS


def test_a_missing_block_or_key_is_refused() -> None:
    payload = payload_for(DIRECT_PROFILE)
    del payload["correction"]["editor_text"]
    with pytest.raises(ValueError, match="must declare every setting explicitly"):
        RuntimeSettings.model_validate(payload)
    for key in TODAY:
        with pytest.raises(ValueError, match=key):
            CorrectionEditorTextSettings.model_validate(
                {name: value for name, value in TODAY.items() if name != key}
            )


@pytest.mark.parametrize(
    ("key", "value"),
    [
        *[("form", value) for value in ("Direct", "direct ", "", None, True, "auto", ["direct"])],
        *[("exclude_changed_from_keep", value) for value in ("true", 1, 0, None, "", [])],
        ("max_words", 10),
    ],
)
def test_an_invalid_value_is_refused(key: str, value: object) -> None:
    with pytest.raises(ValueError, match=key):
        CorrectionEditorTextSettings.model_validate({**TODAY, key: value})
