"""Pool-deadline headroom on the 8 GB board (retfix, R-261, R-262).

Live job lr779-gen-cnt-04-r15: one pool request loads the restorer and then the embedder under the
one GPU lease, a slow start pushed a four-keyword pool past 60 s and every keyword came back
``retrieval_timeout``. The committed 8 GB overlays now carry 100.0 and the client deadlines sit
above it. CPU only: schema validation of composed dictionaries, no service, no GPU.
"""

from __future__ import annotations

import copy
import math
import re
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
import yaml

from image_correction import config
from image_correction.config import RuntimeSettings
from tests.unit.test_demo_overlay_655 import FLOWS, _flow, _load

ROOT = Path(__file__).resolve().parents[2]
ROUTE_A_OVERLAY = ROOT / "configs/overlays/concept-pool-route-a.example.yaml"
# Measured on 12-08 (4-keyword stages: 28.2 s and 38.3 s) plus the ~27 s start lost on 12-10.
HEADROOM_POOL_SECONDS = 100.0


def _selection(settings: RuntimeSettings) -> tuple[Any, int]:
    """The route-A selection the flow uses and the keyword count it must hold."""

    pipeline = settings.generation_pipeline
    if pipeline is not None and pipeline.enabled:
        assert pipeline.retrieval.concept_selection is not None
        return pipeline.retrieval.concept_selection, pipeline.retrieval.max_keywords
    correction = settings.correction
    assert correction is not None and correction.references is not None
    assert correction.references.catalogue is not None
    return correction.references.catalogue.selection, correction.references.max_keywords


@pytest.mark.parametrize("path", [*FLOWS.values(), ROUTE_A_OVERLAY], ids=lambda path: path.name)
def test_every_8gb_overlay_carries_the_headroom_pool_deadline(path: Path) -> None:
    raw = yaml.safe_load(path.read_text(encoding="utf-8"))

    assert raw["knowledge"]["concept_pool"]["pool_seconds"] == HEADROOM_POOL_SECONDS
    assert raw["knowledge"]["concept_pool"]["model_pool_profile"] == (
        "configs/services/concept-models.dev-8gb.example.yaml"
    )


@pytest.mark.parametrize("name", sorted(FLOWS))
def test_the_flow_pool_deadline_sits_below_the_api_deadline_and_the_client_above_it(
    name: str,
) -> None:
    settings = RuntimeSettings.model_validate(_flow(name))

    assert settings.knowledge is not None and settings.knowledge.concept_pool is not None
    pool_seconds = settings.knowledge.concept_pool.pool_seconds
    assert pool_seconds == HEADROOM_POOL_SECONDS
    assert pool_seconds < settings.knowledge.api.request_timeout_seconds
    selection, keywords = _selection(settings)
    # The service's own retrieval_timeout answer must arrive before the client gives up.
    assert selection.pool_timeout_seconds > pool_seconds
    selection.require_stage_capacity(keywords)


@pytest.mark.parametrize("name", sorted(FLOWS))
def test_a_flow_pool_deadline_override_is_stored(name: str) -> None:
    overlay = _load(FLOWS[name])
    overlay["knowledge"]["concept_pool"]["pool_seconds"] = 30.0

    settings = RuntimeSettings.model_validate(_flow(name, flow_overlay=overlay))

    assert settings.knowledge is not None and settings.knowledge.concept_pool is not None
    assert settings.knowledge.concept_pool.pool_seconds == 30.0


@pytest.mark.parametrize("name", sorted(FLOWS))
def test_a_flow_pool_deadline_at_the_api_deadline_is_refused(name: str) -> None:
    base = RuntimeSettings.model_validate(_flow(name))
    assert base.knowledge is not None
    overlay = _load(FLOWS[name])
    api_deadline = base.knowledge.api.request_timeout_seconds
    overlay["knowledge"]["concept_pool"]["pool_seconds"] = api_deadline

    with pytest.raises(ValueError, match="pool_seconds must be below"):
        RuntimeSettings.model_validate(_flow(name, flow_overlay=overlay))


@pytest.mark.parametrize("name", sorted(FLOWS))
def test_a_flow_without_a_pool_deadline_is_refused(name: str) -> None:
    overlay = _load(FLOWS[name])
    del overlay["knowledge"]["concept_pool"]["pool_seconds"]

    with pytest.raises(ValueError):
        RuntimeSettings.model_validate(_flow(name, flow_overlay=overlay))


def test_the_edit_flow_stage_cannot_shrink_below_its_pool_rounds() -> None:
    # Eight keywords at four concurrent pools are two rounds of 105.0 s plus three 50.0 s calls, on
    # top of the 900.0 s catalogue wait; the generation stage's 1200 s does not hold that, so the
    # catalogue selection has its own.
    document = _flow("r3-gen-8gb-correction")
    selection = document["correction"]["references"]["catalogue"]["selection"]
    assert selection["stage_seconds"] == 1300
    held = copy.deepcopy(document)
    held["correction"]["references"]["catalogue"]["selection"]["stage_seconds"] = 1200

    with pytest.raises(ValueError, match="stage_seconds cannot hold"):
        RuntimeSettings.model_validate(held)


# The edit planning gate: its limit holds the catalogue stage and every other step of planning.

EDIT = "r3-gen-8gb-correction"
PLANNING_REFUSED = r"planning_timeout_seconds \(\S+\) must hold .*selection\.stage_seconds \(\S+\)"


def _set(document: dict[str, Any], path: str, value: Any) -> None:
    *parents, last = path.split(".")
    for name in parents:
        document = document[name]
    assert last in document, path
    document[last] = value


def _edit_flow(**changes: Any) -> dict[str, Any]:
    document = _flow(EDIT)
    for path, value in changes.items():
        _set(document, path, value)
    return document


def _smallest_planning_limit(document: dict[str, Any]) -> float:
    """The limit the refusal asks for; the document must load with exactly that much."""

    _set(document, "correction.service.planning_timeout_seconds", 720.0)
    with pytest.raises(ValueError, match=PLANNING_REFUSED) as refused:
        RuntimeSettings.model_validate(document)
    found = re.search(r"needs at least (\S+) seconds", str(refused.value))
    assert found is not None
    needed = float(found.group(1))
    _set(document, "correction.service.planning_timeout_seconds", needed)
    _set(document, "scaling.drain_deadline_seconds", math.ceil(needed))
    RuntimeSettings.model_validate(document)
    return needed


def test_the_edit_planning_limit_is_the_smallest_that_holds_the_catalogue_stage() -> None:
    document = _flow(EDIT)
    committed = document["correction"]["service"]["planning_timeout_seconds"]
    assert committed == 2595.0
    RuntimeSettings.model_validate(document)
    _set(document, "correction.service.planning_timeout_seconds", committed - 0.5)

    with pytest.raises(ValueError, match=PLANNING_REFUSED) as refused:
        RuntimeSettings.model_validate(document)

    assert "correction.service.planning_timeout_seconds (2594.5)" in str(refused.value)
    assert "correction.references.catalogue.selection.stage_seconds (1300)" in str(refused.value)
    assert "needs at least 2595 seconds" in str(refused.value)


SELECTION = "correction.references.catalogue.selection"


@pytest.mark.parametrize(
    ("changes", "difference"),
    [
        pytest.param({f"{SELECTION}.stage_seconds": 1400}, 100, id="catalogue-stage"),
        pytest.param(
            {"requirement_planner.language_fields.model_text_reader.max_unbound_rereads": 2},
            30,
            id="text-reader-calls",
        ),
        pytest.param(
            {"correction.references.synthesize_absent_add": True}, 180, id="second-placement"
        ),
        pytest.param({"placement_planning.max_schema_repairs": 0}, -90, id="placement-repair"),
        pytest.param(
            {"correction.references.max_audit_reference_images": 1}, 240, id="audit-batches"
        ),
        pytest.param({f"{SELECTION}.max_calls_per_job": 2}, -240, id="fewer-picks"),
        pytest.param(
            {"correction.references.catalogue.reserve_per_keyword": 0}, -240, id="no-reserves"
        ),
    ],
)
def test_every_step_beside_the_catalogue_moves_the_smallest_limit(
    changes: dict[str, Any], difference: float
) -> None:
    assert _smallest_planning_limit(_edit_flow(**changes)) == 2595.0 + difference


@pytest.mark.parametrize(
    ("provider", "seconds"), [("claude", 30.0), ("gemini", 7.0), ("local", 120.0)]
)
def test_the_audit_counts_at_the_limit_of_the_provider_that_serves_it(
    monkeypatch: pytest.MonkeyPatch, provider: str, seconds: float
) -> None:
    # Labelled stand-ins for the audit binding and the two cloud blocks: only the arithmetic runs.
    settings = RuntimeSettings.model_validate(_flow(EDIT)).model_copy(
        update={
            "claude": SimpleNamespace(attempts_per_call=3, request_timeout_seconds=10.0),
            "gemini_vlm": SimpleNamespace(timeout_seconds=7.0),
        }
    )
    if provider != "local":  # The committed flow already serves the audit locally.
        monkeypatch.setattr(
            config, "bound_backend", lambda _settings, _role: SimpleNamespace(provider=provider)
        )

    assert settings._audit_request_seconds() == seconds


def test_a_correction_without_automatic_references_keeps_its_shorter_planning_limit() -> None:
    # The committed generation flow has an edit catalogue block, and its automatic references are
    # off: nothing waits inside its planning gate.
    settings = RuntimeSettings.model_validate(_flow("r3-gen-8gb"))

    assert settings.correction is not None and settings.correction.references is not None
    assert settings.correction.references.mode == "off"
    assert settings.correction.references.catalogue is not None
    assert settings.correction.service.planning_timeout_seconds == 720.0


@pytest.mark.parametrize("name", sorted(FLOWS))
def test_a_flow_whose_caller_gives_up_before_one_catalogue_build_is_refused(name: str) -> None:
    # Decision 1075: the committed wait holds exactly one whole build attempt of this profile.
    overlay = _load(FLOWS[name])
    pool = overlay["knowledge"]["concept_pool"]
    assert pool["catalogue_build_seconds"] == 900.0
    RuntimeSettings.model_validate(_flow(name, flow_overlay=overlay))
    pool["catalogue_build_seconds"] = 900.5

    with pytest.raises(ValueError, match=r"catalogue_wait_seconds .* must be at least"):
        RuntimeSettings.model_validate(_flow(name, flow_overlay=overlay))
