"""R3-VLMN-R3 A3 configuration: a route A served by the profile's own ``gemini_vlm`` block.

The route-A block of a Gemini deployment names the same identity as the ``gemini_vlm`` block it
books into (model, window); nothing is read from two places. Every rule below has an override row
(the value that is valid) and a refusal row (the value that is not), the committed profiles keep
the block absent (Gemini is off wherever it is not declared), and no key is read or socket opened.

Invariant under test: a ``gemini`` route A loads only when ``gemini_vlm`` is enabled for the stage,
the cloud policy and the merged step are on, the identity values equal the block's and the cap
fits; any other state is refused with its own message.
"""

from __future__ import annotations

import copy
from typing import Any

import pytest
import yaml
from pydantic import ValidationError

from image_correction.concept_selection_schema import GEMINI_CONCEPT_STAGE
from image_correction.config import GenerationConceptSelectionSettings, RuntimeSettings
from image_correction.gemini_vlm_settings import GEMINI_VLM_STAGE_MODES, GEMINI_VLM_STAGES
from tests.support.network_guard import no_network  # noqa: F401
from tests.unit.claude_fixtures import ROOT
from tests.unit.test_claude_escalation import merged
from tests.unit.test_route_a_config import stack

pytestmark = pytest.mark.usefixtures("no_network")

GEMINI_OVERLAY = ROOT / "configs/overlays/gemini-vlm.example.yaml"
MODEL = "gemini-3.1-flash-lite"
LABEL = "experimental_gemini_route_a"
SELECTION = "generation_pipeline.retrieval.concept_selection"


def gemini_stack() -> dict[str, Any]:
    raw = stack(("merged-concepts", "route-a-generation"))
    approved = list(raw["gemini"]["approved_models"])
    raw = merged(raw, yaml.safe_load(GEMINI_OVERLAY.read_text(encoding="utf-8")))
    # The overlay says to keep the models other blocks already list.
    raw["gemini"]["approved_models"] = sorted({*approved, MODEL})
    selection = raw["generation_pipeline"]["retrieval"]["concept_selection"]
    selection.update(
        {
            "label": LABEL,
            "provider_id": "gemini",
            "model_id": MODEL,
            "arm_role": GEMINI_CONCEPT_STAGE,
            "window_key": "475",
            "vlm_stage": None,
            "max_calls_per_job": 3,
        }
    )
    return raw


def changed(path: str, value: Any) -> dict[str, Any]:
    raw = gemini_stack()
    node = raw
    *parents, leaf = path.split(".")
    for part in parents:
        node = node[part]
    node[leaf] = value
    return raw


def test_the_gemini_stack_loads_and_names_the_block_it_books_into() -> None:
    settings = RuntimeSettings.model_validate(gemini_stack())

    selection = settings.generation_pipeline.retrieval.concept_selection  # type: ignore[union-attr]
    assert selection is not None and settings.gemini_vlm is not None
    assert (selection.label, selection.provider_id, selection.model_id) == (LABEL, "gemini", MODEL)
    assert (selection.arm_role, selection.window_key, selection.vlm_stage) == (
        GEMINI_CONCEPT_STAGE,
        settings.gemini_vlm.window.authorizing_decision,
        None,
    )


def test_the_stage_name_is_the_one_the_gemini_block_and_the_manifest_mode_know() -> None:
    assert GEMINI_CONCEPT_STAGE == GEMINI_VLM_STAGES[0] == "concept_select"
    assert GEMINI_CONCEPT_STAGE in GEMINI_VLM_STAGE_MODES


# --- overrides: each value is a profile value ----------------------------------------------------


@pytest.mark.parametrize(
    ("path", "value"),
    [
        (f"{SELECTION}.max_calls_per_job", 1),
        (f"{SELECTION}.max_calls_per_job", 4),
        (f"{SELECTION}.call_timeout_seconds", 12.5),
        (f"{SELECTION}.max_pool_candidates", 8),
        ("gemini_vlm.max_calls_per_job", 40),
    ],
)
def test_a_non_default_value_is_taken_from_the_profile(path: str, value: Any) -> None:
    settings = RuntimeSettings.model_validate(changed(path, value))

    node: Any = settings
    for part in path.split("."):
        node = getattr(node, part)
    assert node == value


def test_a_null_route_cap_needs_a_null_block_cap() -> None:
    raw = changed(f"{SELECTION}.max_calls_per_job", None)
    with pytest.raises(ValidationError, match="cannot hold"):
        RuntimeSettings.model_validate(raw)

    raw["gemini_vlm"]["max_calls_per_job"] = None
    raw["gemini_vlm"]["max_calls_per_day"] = None
    raw["gemini_vlm"]["max_calls_per_key_per_day"] = None
    raw["gemini_vlm"]["stage_limits"][GEMINI_CONCEPT_STAGE] = None
    assert RuntimeSettings.model_validate(raw).gemini_vlm is not None


# --- refusals: one per rule ----------------------------------------------------------------------


@pytest.mark.parametrize(
    ("path", "value", "message"),
    [
        (f"{SELECTION}.label", "experimental_claude_route_a", "label must be"),
        (f"{SELECTION}.label", "experimental_local_route_a", "label must be"),
        (f"{SELECTION}.arm_role", "concept_select_primary", "arm_role"),
        (f"{SELECTION}.arm_role", None, "arm_role"),
        (f"{SELECTION}.window_key", None, "window_key"),
        (f"{SELECTION}.vlm_stage", "planner", "vlm_stage"),
        (f"{SELECTION}.window_key", "476", "must equal gemini_vlm"),
        (f"{SELECTION}.window_key", "439", "must equal gemini_vlm"),
        (f"{SELECTION}.model_id", "gemini-other", "must equal gemini_vlm"),
        (f"{SELECTION}.max_calls_per_job", 5, "cannot hold"),
        ("gemini_vlm.enabled", False, "needs an enabled gemini_vlm"),
        ("policy.allow_cloud", False, "allow_cloud"),
        ("merged_vlm", None, "merged_vlm.mode on"),
    ],
)
def test_each_rule_of_the_gemini_route_is_refused_with_its_own_message(
    path: str, value: Any, message: str
) -> None:
    with pytest.raises(ValidationError, match=message):
        RuntimeSettings.model_validate(changed(path, value))


def test_a_missing_gemini_block_is_refused() -> None:
    raw = gemini_stack()
    del raw["gemini_vlm"]

    with pytest.raises(ValidationError, match="needs an enabled gemini_vlm"):
        RuntimeSettings.model_validate(raw)


@pytest.mark.parametrize("field", ["label", "provider_id", "model_id", "arm_role", "window_key"])
def test_a_missing_route_field_is_refused_never_filled(field: str) -> None:
    raw = gemini_stack()
    del raw["generation_pipeline"]["retrieval"]["concept_selection"][field]

    with pytest.raises(ValidationError):
        RuntimeSettings.model_validate(raw)


def test_a_claude_block_with_the_gemini_provider_is_refused_for_its_label() -> None:
    values = copy.deepcopy(gemini_stack()["generation_pipeline"]["retrieval"]["concept_selection"])
    values.update({"label": "experimental_claude_route_a"})

    with pytest.raises(ValidationError, match="label must be experimental_gemini_route_a"):
        GenerationConceptSelectionSettings.model_validate(values)


# --- Gemini is off wherever it is not declared ---------------------------------------------------


@pytest.mark.parametrize("name", ["dev", "linux-h200"])
def test_no_committed_profile_declares_a_gemini_route_a(name: str) -> None:
    raw = yaml.safe_load((ROOT / f"configs/{name}.yaml").read_text(encoding="utf-8"))

    assert "gemini_vlm" not in raw
    retrieval = (raw.get("generation_pipeline") or {}).get("retrieval") or {}
    assert (retrieval.get("concept_selection") or {}).get("provider_id") != "gemini"
