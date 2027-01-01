"""R3-QUAL-SIGNALS: the editor ``service-info`` ``signals`` block and the served-capacity digest.

The qualifiers must accept the real served listener and refuse anything it serves outside a
closed schema (the attack classes are catalogued in
``tasks/archive/closed-20261231/R3_QUAL_SIGNALS_TASK.md``).
"""

from __future__ import annotations

import asyncio
import concurrent.futures
import dataclasses
import functools
import hashlib
import json
import re
from collections.abc import Callable
from typing import Any

import httpx
import pytest
from hypothesis import given
from hypothesis import strategies as st
from test_images_edit_qualification import _record, _served_app

import image_correction.images_edit_qualification as driver
from image_correction.editor_service import EditorServiceConfig, EditorWarmPolicy
from image_correction.json_depth import loads_bounded
from image_correction.service_cold_start import LoadReading
from image_correction.service_demand import DEMAND_SERVICES, DemandGauge
from image_correction.service_signal_front import (
    SignalContext,
    SignalCounters,
    SignalFront,
    SignalPolicy,
)
from image_correction.service_signals import SERVICE_SIGNALS_PROTOCOL, Replication

SECRET = "sk-qual-signals-dummy-0123456789"


@functools.cache
def _read_real_app() -> tuple[str, EditorServiceConfig]:
    """The ``service-info`` text of the real editor app (signal front attached) and its config."""

    signals = SignalContext(SignalPolicy(19, False, False), Replication(True, ()))
    served, managed = _served_app(_record(), window=0.0, signals=signals)

    async def read() -> str:
        transport = httpx.ASGITransport(app=served)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            return (await client.get("/v1/service-info")).text

    try:
        with concurrent.futures.ThreadPoolExecutor(max_workers=1) as pool:
            return pool.submit(lambda: asyncio.run(read())).result(), managed.config
    finally:
        managed.close()


def _real_document_text() -> str:
    return _read_real_app()[0]


def served_capacity_and_config() -> tuple[dict[str, Any], EditorServiceConfig]:
    """The ``capacity`` block the real app serves and the config it serves from."""

    text, config = _read_real_app()
    return json.loads(text)["capacity"], config


def served_service_configs() -> tuple[EditorServiceConfig, EditorServiceConfig]:
    """The same editor service config without and with a warm-pool policy (decision 320)."""

    plain = EditorServiceConfig(
        edit_source_orientation="preserve_bytes",
        max_image_bytes=1_000_000,
        max_image_pixels=4_000_000,
        max_request_body_bytes=3_000_000,
        max_output_bytes=8_000_000,
        max_queue_size=4,
        max_batch_size=2,
        max_concurrent_requests=2,
        batch_window_seconds=0.1,
        request_deadline_seconds=60.0,
        worker_count=1,
        worker_startup_timeout_seconds=30.0,
        shutdown_timeout_seconds=5.0,
        reference_evaluation_enabled=False,
        reference_hard_limit=0,
        reference_soft_limit=0,
        reference_overflow_mode="strict",
        max_total_reference_pixels=1_000_000,
    )
    warm = EditorWarmPolicy(
        idle_grace_seconds=45.0,
        max_resident_workers=1,
        ram_budget_bytes=8_589_934_592,
        vram_budget_bytes=6_442_450_944,
        cpu_threads_budget=2,
        worker_cpu_threads=1,
        shared_gpu_residency="allow",
        contention_poll_seconds=1.0,
        approval_decision="320b",
        profile_label="test.warm",
        peer_labels=(),
    )
    return plain, dataclasses.replace(plain, warm=warm)


def _document() -> dict[str, Any]:
    return json.loads(_real_document_text())


def _refused(document: Any, *, secrets: tuple[str, ...] = ()) -> str:
    with pytest.raises(driver.ServiceInfoShapeError) as caught:
        driver.project_service_info(document, secrets=secrets)
    return str(caught.value)


def test_the_real_served_signals_payload_is_accepted_and_not_persisted() -> None:
    document = _document()
    signals = document["signals"]
    assert signals["protocol"] == SERVICE_SIGNALS_PROTOCOL
    assert set(signals) == driver._INFO_SIGNALS_REQUIRED_KEYS
    assert signals["capacity"] is not None and signals["cold_start"]["seconds_last"] is None
    projected = driver.project_service_info(document)
    assert "signals" not in projected
    # The same document without the block (a listener without a front) is still accepted.
    del document["signals"]
    assert driver.project_service_info(document) == projected


def test_a_shape_refusal_is_a_service_info_refusal_but_not_the_reverse() -> None:
    """Callers that catch ``ServiceInfoRefusedError`` keep working; only a shape error is final."""

    assert issubclass(driver.ServiceInfoShapeError, driver.ServiceInfoRefusedError)
    assert issubclass(driver.ServiceInfoShapeError, driver.ImagesEditQualificationError)
    assert not issubclass(driver.ServiceInfoRefusedError, driver.ServiceInfoShapeError)
    document = _document()
    document["signals"]["protocol"] = "x"
    with pytest.raises(driver.ServiceInfoRefusedError):
        driver.project_service_info(document)


def test_an_unknown_top_level_key_is_still_refused() -> None:
    document = _document()
    document["signals_v2"] = {}
    assert _refused(document) == "service-info document is invalid"


# Each mutator breaks one part of the closed schema. The id names the attack class.
_MUTATIONS: dict[str, Callable[[dict[str, Any]], None]] = {
    "protocol-other": lambda s: s.update(protocol="service-signals/2"),
    "protocol-missing": lambda s: s.pop("protocol"),
    "key-unknown": lambda s: s.update(extra=1),
    "key-nonascii": lambda s: s.update(**{"kapazität": 1}),
    "replicable-int": lambda s: s.update(replicable=1),
    "replicable-with-stores": lambda s: s.update(local_stores=["JobStore"]),
    "stores-unknown": lambda s: s.update(replicable=False, local_stores=["Disk"]),
    "stores-duplicate": lambda s: s.update(replicable=False, local_stores=["JobStore"] * 2),
    "stores-not-list": lambda s: s.update(local_stores="JobStore"),
    "stores-nested": lambda s: s.update(replicable=False, local_stores=[["JobStore"]]),
    "capacity-string": lambda s: s.update(capacity="serving"),
    "capacity-key-unknown": lambda s: s["capacity"].update(extra=1),
    "capacity-key-missing": lambda s: s["capacity"].pop("queue_free"),
    "capacity-bool-as-int": lambda s: s["capacity"].update(requests_limit=True),
    "capacity-float-as-int": lambda s: s["capacity"].update(requests_limit=1.0),
    "capacity-state-unknown": lambda s: s["capacity"].update(state="warming"),
    "capacity-inconsistent": lambda s: s["capacity"].update(requests_free=99),
    "capacity-replica-id": lambda s: s["capacity"].update(replica_id="a b"),
    "capacity-huge-int": lambda s: s["capacity"].update(
        requests_limit=1 << 70, requests_free=(1 << 70) - s["capacity"]["requests_active"]
    ),
    "capacity-nan": lambda s: s["capacity"].update(cold_start_seconds_last=float("nan")),
    "cold-start-null": lambda s: s.update(cold_start=None),
    "cold-start-key-unknown": lambda s: s["cold_start"].update(extra=1),
    "cold-start-key-missing": lambda s: s["cold_start"].pop("load_scope"),
    "cold-start-basis": lambda s: s["cold_start"].update(basis="boot"),
    "cold-start-digest": lambda s: s["cold_start"].update(profile_sha256="A" * 64),
    "cold-start-replica": lambda s: s["cold_start"].update(replica_id="../x"),
    "cold-start-scope": lambda s: s["cold_start"].update(load_scope="Model Load"),
    "cold-start-total-bool": lambda s: s["cold_start"].update(cold_starts_total=False),
    "cold-start-total-huge": lambda s: s["cold_start"].update(cold_starts_total=1 << 70),
    "cold-start-seconds-inf": lambda s: s["cold_start"].update(seconds_last=float("inf")),
    "cold-start-seconds-negative": lambda s: s["cold_start"].update(seconds_last=-1.0),
    "cold-start-seconds-huge": lambda s: s["cold_start"].update(load_seconds_last=1e300),
    "cold-start-seconds-string": lambda s: s["cold_start"].update(seconds_last="1.5"),
    "demand-label-unknown": lambda s: s.update(demand_waiting={"sam2": 0}),
    "demand-not-mapping": lambda s: s.update(demand_waiting=[0]),
    "demand-negative": lambda s: s.update(demand_waiting={DEMAND_SERVICES[0]: -1}),
    "demand-bool": lambda s: s.update(demand_waiting={DEMAND_SERVICES[0]: True}),
    "demand-huge": lambda s: s.update(demand_waiting={DEMAND_SERVICES[0]: 1 << 70}),
    "demand-string": lambda s: s.update(demand_waiting={DEMAND_SERVICES[0]: "1"}),
}


@pytest.mark.parametrize("name", sorted(_MUTATIONS))
def test_a_signals_block_outside_the_closed_schema_is_refused(name: str) -> None:
    document = _document()
    _MUTATIONS[name](document["signals"])
    message = _refused(document)
    # The refusal names a field of the schema and never echoes a served value.
    assert message.startswith("service-info signals")
    assert message.endswith(" is invalid")


@pytest.mark.parametrize("value", [None, [], "ready", 1, True])
def test_a_signals_block_that_is_not_an_object_is_refused(value: Any) -> None:
    document = _document()
    document["signals"] = value
    assert _refused(document) == "service-info signals is invalid"


def test_a_declared_demand_gauge_with_valid_counts_is_accepted() -> None:
    document = _document()
    document["signals"]["demand_waiting"] = {
        name: index for index, name in enumerate(DEMAND_SERVICES)
    }
    assert "signals" not in driver.project_service_info(document)


def test_a_credential_reflected_inside_signals_refuses_the_whole_document() -> None:
    document = _document()
    document["signals"]["capacity"]["replica_id"] = SECRET
    assert _refused(document, secrets=(SECRET,)) == "service-info document is invalid"
    document = _document()
    document["signals"]["cold_start"]["replica_id"] = SECRET
    assert _refused(document, secrets=(SECRET,)) == "service-info document is invalid"


def test_a_duplicate_key_is_decided_by_the_surviving_value() -> None:
    """``json.loads`` keeps the last duplicate; that surviving value is what gets validated."""

    document = _document()
    signals = document.pop("signals")
    head = json.dumps(document)[:-1]
    good, bad = json.dumps(signals), json.dumps({**signals, "protocol": "x"})
    survived = loads_bounded(f'{head}, "signals": {bad}, "signals": {good}}}', max_depth=64)
    assert "signals" not in driver.project_service_info(survived)
    poisoned = loads_bounded(f'{head}, "signals": {good}, "signals": {bad}}}', max_depth=64)
    assert _refused(poisoned) == "service-info signals is invalid"


# Locations inside ``signals`` where an extra key must always be refused.
_LEVELS = (
    (),
    ("capacity",),
    ("cold_start",),
    ("demand_waiting",),
)
_KNOWN_KEYS = (
    driver._INFO_SIGNALS_REQUIRED_KEYS
    | driver._INFO_SIGNALS_CAPACITY_KEYS
    | driver._INFO_COLD_START_KEYS
    | set(DEMAND_SERVICES)
    | {"demand_waiting"}
)


def _with_demand() -> dict[str, Any]:
    document = _document()
    document["signals"]["demand_waiting"] = dict.fromkeys(DEMAND_SERVICES, 0)
    return document


@given(
    level=st.sampled_from(_LEVELS),
    key=st.text(max_size=24).filter(lambda text: text not in _KNOWN_KEYS),
    value=st.recursive(
        st.none() | st.booleans() | st.integers() | st.floats() | st.text(max_size=8),
        lambda inner: st.lists(inner, max_size=3) | st.dictionaries(st.text(max_size=4), inner),
        max_leaves=6,
    ),
)
def test_property_any_served_key_outside_the_closed_schema_is_refused(
    level: tuple[str, ...], key: str, value: Any
) -> None:
    document = _with_demand()
    block: Any = document["signals"]
    for part in level:
        block = block[part]
    block[key] = value
    _refused(document)


_PATHS = (
    ("protocol",),
    ("replicable",),
    ("local_stores",),
    ("capacity",),
    *(("capacity", key) for key in sorted(driver._INFO_SIGNALS_CAPACITY_KEYS)),
    ("cold_start",),
    *(("cold_start", key) for key in sorted(driver._INFO_COLD_START_KEYS)),
    ("demand_waiting",),
    *(("demand_waiting", name) for name in DEMAND_SERVICES),
)


@given(
    path=st.sampled_from(_PATHS),
    value=st.recursive(
        st.none()
        | st.booleans()
        | st.integers(min_value=-(1 << 80), max_value=1 << 80)
        | st.floats(allow_nan=True, allow_infinity=True)
        | st.text(max_size=12),
        lambda inner: st.lists(inner, max_size=3) | st.dictionaries(st.text(max_size=6), inner),
        max_leaves=6,
    ),
)
def test_property_a_replaced_value_is_accepted_or_refused_by_the_typed_error_only(
    path: tuple[str, ...], value: Any
) -> None:
    """Fail closed: no kind of served value escapes as a ``TypeError`` or ``OverflowError``."""

    document = _with_demand()
    block: Any = document["signals"]
    for part in path[:-1]:
        block = block[part]
    block[path[-1]] = value
    try:
        driver.project_service_info(document)
    except driver.ServiceInfoShapeError as error:
        assert str(error).startswith("service-info signals")


def test_the_closed_schema_equals_what_the_producers_serve() -> None:
    """A producer's next wire change fails here, by key, instead of in a live window."""

    signals = _document()["signals"]
    assert set(signals["capacity"]) == driver._INFO_SIGNALS_CAPACITY_KEYS
    assert set(signals["cold_start"]) == driver._INFO_COLD_START_KEYS
    assert {
        "JobStore",
        "IdempotencyStore",
        "KnowledgeStore",
        "BudgetLedger",
    } == driver._INFO_SIGNALS_STORES
    # A front with a demand gauge adds ``demand_waiting`` for exactly the declared services.
    gauge = DemandGauge()
    for name in DEMAND_SERVICES:
        gauge.declare(name)
    context = SignalContext(SignalPolicy(19, False, False), Replication(True, ()))

    class _Source:
        def counters(self) -> Any:
            raise RuntimeError("no counters in this probe")

    block = context.front("local-editor", _Source(), demand=gauge).info_block()
    assert block["capacity"] is None
    assert set(block) == driver._INFO_SIGNALS_REQUIRED_KEYS | {"demand_waiting"}
    assert set(block["demand_waiting"]) == set(DEMAND_SERVICES)
    document = _document()
    document["signals"] = json.loads(json.dumps(block))
    assert "signals" not in driver.project_service_info(document)


def _warmed_block(state: Any = "serving") -> dict[str, Any]:
    """A ``signals`` block after one cold start, built by the real front and recorder."""

    scope = "worker_spawn_to_ready_slowest"
    ticks = iter((10.0, 14.0))

    class _Source:
        def counters(self) -> SignalCounters:
            return SignalCounters(
                state=state,
                requests_limit=2,
                requests_active=0,
                queue_limit=4,
                queue_depth=0,
                slots_total=1,
                slots_busy=0,
                loaded=True,
                unit="requests",
                load=LoadReading(1, 2.5, scope),
            )

    front = SignalFront(
        service="local-editor",
        source=_Source(),
        policy=SignalPolicy(19, False, False),
        replication=Replication(True, ()),
        replica_id="replica-0123",
        profile_sha256=hashlib.sha256(b"profile").hexdigest(),
        cold_start_clock=lambda: next(ticks),
    )
    ticket = front.cold_start.open(
        serving=True, loaded=False, loading=False, load=LoadReading(0, None, scope)
    )
    assert ticket is not None
    assert front.cold_start.close(ticket, status=200, load=LoadReading(1, 2.5, scope))
    return json.loads(json.dumps(front.info_block()))


@pytest.mark.parametrize("state", ["serving", "closed", "failed"])
def test_a_producer_built_warmed_block_is_accepted(state: str) -> None:
    """The mid-run reading (after the first request) carries every non-null kind."""

    block = _warmed_block(state)
    cold = block["cold_start"]
    assert cold["cold_starts_total"] == 1 and isinstance(cold["seconds_last"], float)
    assert re.fullmatch(r"[0-9a-f]{64}", cold["profile_sha256"])
    assert cold["load_scope"] == "worker_spawn_to_ready_slowest"
    assert isinstance(block["capacity"]["cold_start_seconds_last"], float)
    assert block["capacity"]["state"] == state
    document = _document()
    document["signals"] = block
    assert "signals" not in driver.project_service_info(document)


_WARMED_MUTATIONS: dict[str, Callable[[dict[str, Any]], None]] = {
    "digest-uppercase": lambda s: s["cold_start"].update(profile_sha256="A" * 64),
    "digest-short": lambda s: s["cold_start"].update(profile_sha256="a" * 63),
    "digest-int": lambda s: s["cold_start"].update(profile_sha256=5),
    "scope-uppercase": lambda s: s["cold_start"].update(load_scope="Worker Spawn"),
    "scope-int": lambda s: s["cold_start"].update(load_scope=3),
    "cold-key-extra": lambda s: s["cold_start"].update(extra=1),
    "cold-key-missing": lambda s: s["cold_start"].pop("load_scope"),
    "seconds-string": lambda s: s["cold_start"].update(seconds_last="4.0"),
    "seconds-negative": lambda s: s["cold_start"].update(seconds_last=-4.0),
    "load-seconds-string": lambda s: s["cold_start"].update(load_seconds_last="2.5"),
    "capacity-seconds-none": lambda s: s["capacity"].update(cold_start_seconds_last=None),
    "capacity-huge-float": lambda s: s["capacity"].update(cold_start_seconds_last=1e300),
    "capacity-key-extra": lambda s: s["capacity"].update(extra=1),
}


@pytest.mark.parametrize("name", sorted(_WARMED_MUTATIONS))
def test_one_changed_field_of_a_warmed_block_is_refused(name: str) -> None:
    block = _warmed_block()
    _WARMED_MUTATIONS[name](block)
    document = _document()
    document["signals"] = block
    assert _refused(document).startswith("service-info signals")


def test_a_consistent_warmed_capacity_with_a_huge_float_is_refused_by_the_bound() -> None:
    """Pydantic accepts a finite 1e300; only the projection's number bound refuses it."""

    block = _warmed_block()
    assert block["capacity"]["cold_starts_total"] == 1
    block["capacity"]["cold_start_seconds_last"] = 1e300
    message = _refused({**_document(), "signals": block})
    assert message == "service-info signals.capacity.cold_start_seconds_last is invalid"
