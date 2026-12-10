"""Pool-deadline headroom on the 8 GB board (retfix, R-261, R-262).

Live job lr779-gen-cnt-04-r15: one pool request loads the restorer and then the embedder under the
one GPU lease, a slow start pushed a four-keyword pool past 60 s and every keyword came back
``retrieval_timeout``. The committed 8 GB overlays now carry 100.0 and the client deadlines sit
above it. CPU only: schema validation of composed dictionaries, no service, no GPU.
"""

from __future__ import annotations

import copy
from pathlib import Path
from typing import Any

import pytest
import yaml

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
    # Eight keywords at four concurrent pools are two rounds of 105.0 s plus three 50.0 s calls;
    # the generation stage's 300 s no longer holds that, so the catalogue selection has its own.
    document = _flow("r3-gen-8gb-correction")
    selection = document["correction"]["references"]["catalogue"]["selection"]
    assert selection["stage_seconds"] == 400
    held = copy.deepcopy(document)
    held["correction"]["references"]["catalogue"]["selection"]["stage_seconds"] = 300

    with pytest.raises(ValueError, match="stage_seconds cannot hold"):
        RuntimeSettings.model_validate(held)
