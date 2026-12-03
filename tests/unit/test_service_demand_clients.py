"""R3-SERVICE-RESOURCES S6 fix round 1 (decisions 112, 130, 371, 418): clients feed the gauge.

Two bug classes the gauge unit tests cannot see:

* **Wiring.** Each of the five production pools (SAM 3, DINO, Images Generations, embedding, VLM)
  must name its target service, or the correction process exports no ``service_demand_waiting``
  for it (or exports it under another service's name).
* **Release on cancel.** Every client that pauses while a call waits must close its dispatch run
  when the pause is interrupted or cancelled, or a cancelled call stays counted as waiting until
  its deadline.

The transports are labelled doubles (``httpx.MockTransport`` and scripted nodes); nothing opens a
socket.
"""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from typing import Any

import httpx
import pytest

from image_correction.client_dispatch import EndpointPool
from image_correction.endpoint_settings import DispatchSettings
from image_correction.generation_http_client import HttpGenerationService
from image_correction.openai_embeddings import OpenAIEmbeddingClient
from image_correction.qwen_client import QwenClient
from image_correction.sam3_client import Sam3ExternalClient
from image_correction.service_demand import PROCESS_DEMAND, DemandGauge
from tests.config_factories import TestQwenClientConfig as QwenClientConfig
from tests.config_factories import endpoint_dispatch_payload, make_sam3_external_client_config
from tests.unit.test_dino_identity_client import _client as dino_client
from tests.unit.test_dino_identity_client import _png
from tests.unit.test_generation_http_client import client_settings as generation_settings
from tests.unit.test_openai_embeddings import config as embedding_config
from tests.unit.test_sam3_client import work_item
from tests.unit.test_sam3_client_dispatch import A, Node, Transport
from tests.unit.test_sam3_client_dispatch import Clock as SamClock

SAM3 = "sam3-segmentation"
VLM = "qwen-vlm-gateway"
EMBEDDING = "managed-embedding"
DINO = "dino"
CORRECTION = "correction"
EMBEDDING_URL = "https://embeddings.internal.example:8443/v1"
VLM_URL = "http://127.0.0.1:8080/v1"


class Cancelled(BaseException):
    pass


def dispatch_settings() -> DispatchSettings:
    return DispatchSettings.model_validate(
        endpoint_dispatch_payload(readings="none", policy="ordered", max_endpoint_attempts=3)
    )


def refuse_once(pool: EndpointPool, clock: Callable[[], float]) -> None:
    """Leave the pool's endpoint cooling, so the next logical call has to wait."""
    first = pool.run(clock() + 100)
    step = first.step()
    assert step.kind == "send" and step.url is not None
    first.finish(step.url, "refused_before_start", "1")


@pytest.fixture
def pools(monkeypatch: pytest.MonkeyPatch) -> list[EndpointPool]:
    """Every ``EndpointPool`` built while the fixture is active (the class is not replaced)."""
    created: list[EndpointPool] = []
    original = EndpointPool.__init__

    def recording(self: EndpointPool, *args: Any, **kwargs: Any) -> None:
        original(self, *args, **kwargs)
        created.append(self)

    monkeypatch.setattr(EndpointPool, "__init__", recording)
    return created


# --- each production pool names its target service ------------------------------------------


def sam3_config(**overrides: Any) -> Any:
    return make_sam3_external_client_config(
        base_url=A, authorization_value="opaque-test-authorization", **overrides
    )


def build_sam3() -> Any:
    return Sam3ExternalClient(sam3_config(), transport=Transport({A: Node()}))


def build_sam3_with_dispatch() -> Any:
    config = sam3_config(endpoints=(A,), dispatch=dispatch_settings())
    return Sam3ExternalClient(config, transport=Transport({A: Node()}))


def build_dino() -> Any:
    return dino_client("dino-model", httpx.MockTransport(lambda request: httpx.Response(500)))


def build_generation() -> Any:
    return HttpGenerationService(
        generation_settings(api_key_file=None),
        authorization=None,
        ca_bundle=None,
        transport=httpx.MockTransport(lambda request: httpx.Response(500)),
    )


def build_embedding() -> Any:
    config = embedding_config(
        endpoints=(EMBEDDING_URL,), dispatch=dispatch_settings(), base_url=EMBEDDING_URL
    )
    return OpenAIEmbeddingClient(config, lambda: "unit-test-secret-never-expose")


def build_vlm() -> Any:
    config = QwenClientConfig(
        base_url=VLM_URL,
        expected_model="qwen-local",
        endpoints=(VLM_URL,),
        dispatch=dispatch_settings(),
    )
    return QwenClient(project_root=Path.cwd(), config=config, credential_provider=None)


PRODUCTION_POOLS = [
    pytest.param(build_sam3, SAM3, id="sam3-without-dispatch-block"),
    pytest.param(build_sam3_with_dispatch, SAM3, id="sam3-with-dispatch-block"),
    pytest.param(build_dino, DINO, id="dino"),
    pytest.param(build_generation, CORRECTION, id="generation"),
    pytest.param(build_embedding, EMBEDDING, id="embedding"),
    pytest.param(build_vlm, VLM, id="vlm"),
]


@pytest.mark.parametrize(("build", "label"), PRODUCTION_POOLS)
def test_each_production_pool_names_its_target_service_and_uses_the_process_gauge(
    pools: list[EndpointPool], build: Callable[[], Any], label: str
) -> None:
    client = build()
    try:
        assert len(pools) == 1
        assert pools[0]._service == label
        assert pools[0]._demand is PROCESS_DEMAND
    finally:
        close = getattr(client, "close", None)
        if close is not None:
            close()


# --- a cancelled pause releases the waiting call -----------------------------------------------


def test_a_cancelled_sam3_pause_closes_the_run_and_ends_the_count() -> None:
    clock = SamClock()
    config = sam3_config(endpoints=(A,), dispatch=dispatch_settings())
    client = Sam3ExternalClient(
        config, transport=Transport({A: Node()}), clock=clock, sleep=clock.sleep
    )
    gauge = DemandGauge()
    gauge.declare(SAM3)
    client._pool._demand = gauge
    refuse_once(client._pool, clock)

    def interrupted(seconds: float) -> None:
        assert gauge.snapshot() == {SAM3: 1}
        raise Cancelled

    client._sleep = interrupted
    with pytest.raises(Cancelled):
        client.segment(work_item())
    assert gauge.snapshot() == {SAM3: 0}


@pytest.mark.asyncio
async def test_a_cancelled_dino_pause_closes_the_run_and_ends_the_count() -> None:
    client = dino_client("dino-model", httpx.MockTransport(lambda request: httpx.Response(500)))
    gauge = DemandGauge()
    gauge.declare(DINO)
    client._pool._demand = gauge
    refuse_once(client._pool, client._monotonic)

    async def interrupted(seconds: float) -> None:
        assert gauge.snapshot() == {DINO: 1}
        raise Cancelled

    client._sleep = interrupted
    with pytest.raises(Cancelled):
        await client.embed([_png("red")])
    assert gauge.snapshot() == {DINO: 0}


@pytest.mark.asyncio
async def test_a_cancelled_generation_pause_closes_the_run_and_ends_the_count() -> None:
    http = build_generation()
    gauge = DemandGauge()
    gauge.declare(CORRECTION)
    http._pool._demand = gauge
    refuse_once(http._pool, http._monotonic)

    async def interrupted(seconds: float) -> None:
        assert gauge.snapshot() == {CORRECTION: 1}
        raise Cancelled

    http._sleep = interrupted
    try:
        with pytest.raises(Cancelled):
            await http.start()
        assert gauge.snapshot() == {CORRECTION: 0}
    finally:
        await http.aclose()
