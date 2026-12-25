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
import json
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
import yaml
from pydantic import ValidationError

import image_correction.gemini_vlm_provider as gemini_provider
from image_correction.concept_selection_schema import (
    GEMINI_CONCEPT_STAGE,
    GEMINI_EDIT_CONCEPT_STAGE,
    JOB_NOT_REGISTERED,
    PICKED,
    WINDOW_EXHAUSTED,
)
from image_correction.config import GenerationConceptSelectionSettings, RuntimeSettings
from image_correction.gemini_vlm_settings import GEMINI_VLM_STAGE_MODES, GEMINI_VLM_STAGES
from image_correction.generation_concept_selection import ConceptSelectionStage
from image_correction.route_a_provider import route_a_provider_from_registry
from tests.support.network_guard import no_network  # noqa: F401
from tests.support.vlm_backend_profiles import bind_used_roles
from tests.unit.claude_fixtures import ROOT
from tests.unit.gemini_edit_rig import edit_digest, make_edit_rig
from tests.unit.route_a_doubles import PoolDouble, concept, keyword
from tests.unit.test_claude_escalation import merged
from tests.unit.test_gemini_vlm_provider import DUMMY_KEY, SpyLoader, response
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
            # The 900 s catalogue wait, 4 pool requests of 105 s and 4 calls of 60 s: room for the
            # cap-4 and null variants.
            "stage_seconds": 1560,
        }
    )
    return bind_used_roles(raw)


@pytest.mark.parametrize("stage", ["edit_concept_select", GEMINI_CONCEPT_STAGE])
def test_edit_catalogue_requires_its_own_hosted_stage_grant(stage: str) -> None:
    from tests.unit.test_auto_reference_stage import _references

    raw = gemini_stack()
    correction = raw["correction"]
    selection = copy.deepcopy(raw["generation_pipeline"]["retrieval"]["concept_selection"])
    raw["generation_pipeline"] = None
    raw["merged_vlm"] = None
    selection.update(arm_role="edit_concept_select", max_calls_per_job=1)
    correction["references"] = _references(
        max_keywords=2,
        negation_judgement={"mode": "second_reader", "timeout_seconds": None},
    ).model_dump(mode="json")
    correction["references"]["knowledge"]["base_url"] = "http://127.0.0.1:18095"
    reader = raw["requirement_planner"]["language_fields"]["reviewed_second_reader"]
    reader["max_calls_per_job"] = 1
    correction["references"]["catalogue"] = {"selection": selection, "reserve_per_keyword": 0}
    # The planning gate holds the 1560 s catalogue stage and the 780 s of its other steps.
    correction["service"]["planning_timeout_seconds"] = 2340.0
    raw["scaling"]["drain_deadline_seconds"] = 2340
    bind_used_roles(raw)
    if stage == "edit_concept_select":
        raw["gemini_vlm"]["stages"].append(stage)
        raw["gemini_vlm"]["stage_limits"][stage] = 1
        bind_used_roles(raw)
        settings = RuntimeSettings.model_validate(raw)
        assert settings.correction is not None and settings.correction.references is not None
        assert settings.correction.references.catalogue is not None
        assert settings.correction.references.catalogue.selection.arm_role == stage
    else:
        with pytest.raises(ValidationError, match="edit_concept_select"):
            RuntimeSettings.model_validate(raw)


def test_edit_stage_uses_registry_grant_and_keeps_generation_mode_separate(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import image_correction.route_a_provider as providers
    from image_correction.vlm_providers import ProviderSetupError

    generation = GenerationConceptSelectionSettings.model_validate(
        gemini_stack()["generation_pipeline"]["retrieval"]["concept_selection"]
    )
    edited = generation.model_copy(update={"arm_role": "edit_concept_select"})
    builds: list[Any] = []

    def registry_double(_provider: str, _resolved: Any, build: Any, **_kwargs: Any) -> Any:
        builds.append(build)
        return object()

    monkeypatch.setattr(providers, "provider_from_registry", registry_double)
    resolved = SimpleNamespace()
    providers.route_a_provider_from_registry(resolved, generation)
    providers.route_a_provider_from_registry(resolved, edited, edit_catalogue=True)
    with pytest.raises(ProviderSetupError, match="own provider role"):
        providers.route_a_provider_from_registry(resolved, generation, edit_catalogue=True)
    assert [call.gemini_stage for call in builds] == ["concept_select", "edit_concept_select"]
    assert len({call.call_prefix for call in builds}) == 2


@pytest.mark.parametrize("grant", ["edit", "missing", "exhausted", "generation_only"])
@pytest.mark.asyncio
async def test_edit_selector_meters_only_its_own_available_grant(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, grant: str
) -> None:
    stage_name = GEMINI_EDIT_CONCEPT_STAGE
    prompt_sha = edit_digest(0)
    digests = (edit_digest(1),) if grant == "missing" else (prompt_sha,)
    rig = make_edit_rig(
        tmp_path,
        response(
            json.dumps({"reading": "The query names the concept.", "relations": {"C1": "same"}})
        ),
        key=None,
        mode="generate" if grant == "generation_only" else "edit",
        digests=digests,
        stages=[stage_name],
        stage_limits={stage_name: 1},
        **{"window.max_window_calls": 1},
    )
    monkeypatch.setattr(SpyLoader, "load", lambda *_args: SimpleNamespace(value=DUMMY_KEY))

    def offline_provider(_resolved: Any, *, stage: str, model_id: str, call_prefix: str) -> Any:
        assert model_id == rig.settings.model
        return rig.provider(stage, call_prefix)

    monkeypatch.setattr(gemini_provider, "gemini_provider_from_settings", offline_provider)
    raw = gemini_stack()["generation_pipeline"]["retrieval"]["concept_selection"]
    selection = GenerationConceptSelectionSettings.model_validate(
        raw | {"arm_role": stage_name, "max_calls_per_job": 1}
    )
    resolved = SimpleNamespace(settings=SimpleNamespace(gemini_vlm=rig.settings))
    provider = route_a_provider_from_registry(resolved, selection, edit_catalogue=True)
    pool = PoolDouble(default=[concept(1)])
    selector = ConceptSelectionStage(
        settings=selection,
        provider=provider,
        pool_client=pool,  # type: ignore[arg-type]  # Labelled pool client double.
    )
    item = keyword(1)

    async def select(job_id: str) -> tuple[str, int]:
        record = selector.new_record()
        result = await selector.select(
            job_id=job_id,
            allow_cloud=True,
            original_prompt_sha256=prompt_sha,
            keywords=(item,),
            record=record,
        )
        return result.outcome_for(item.requirement_id), record.calls_dispatched

    try:
        if grant == "exhausted":
            assert await select("seed-job") == (PICKED, 1)
        before = rig.rows(), len(rig.calls)
        outcome = await select("edit-job")
        if grant == "edit":
            assert outcome == (PICKED, 1)
            assert rig.stages() == [stage_name]
            assert [state for _, state, _ in rig.rows()] == ["succeeded"]
            assert len(rig.calls) == 1
            assert all(part.inline_data is None for part in rig.calls[0]["contents"].parts)
        else:
            code = WINDOW_EXHAUSTED if grant == "exhausted" else JOB_NOT_REGISTERED
            assert outcome == (code, 0)
            assert (rig.rows(), len(rig.calls)) == before
    finally:
        await selector.close()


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


@pytest.mark.parametrize("field", ["label", "arm_role", "window_key"])
def test_a_missing_route_field_is_refused_never_filled(field: str) -> None:
    raw = gemini_stack()
    del raw["generation_pipeline"]["retrieval"]["concept_selection"][field]

    with pytest.raises(ValidationError):
        RuntimeSettings.model_validate(raw)


@pytest.mark.parametrize("field", ["provider_id", "model_id"])
def test_a_missing_route_identity_is_compiled_from_the_role_binding(field: str) -> None:
    # Decision 1011: the identity of a role comes from its one bound backend, never from a default.
    raw = gemini_stack()
    del raw["generation_pipeline"]["retrieval"]["concept_selection"][field]

    pipeline = RuntimeSettings.model_validate(raw).generation_pipeline
    selection = pipeline.retrieval.concept_selection  # type: ignore[union-attr]
    assert selection is not None
    assert (selection.provider_id, selection.model_id) == ("gemini", MODEL)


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
