"""``service-signals/1`` wire types: capacity block, health, ready, replication (S0)."""

from __future__ import annotations

from typing import Any

import pytest
from hypothesis import given
from hypothesis import strategies as st
from pydantic import ValidationError

from image_correction.service_signals import (
    KEYED_SIGNAL_PATHS,
    PUBLIC_SIGNAL_PATHS,
    SIGNAL_PATHS,
    CapacitySnapshot,
    HealthBody,
    Replication,
    check_replicas,
    parse_ready_reading,
    ready_body,
)

S0_KEYS = {
    "unit": "images",
    "replica_id": "ocr-a1",
    "retry_after_seconds": 2,
    "cold_start_seconds_last": None,
    "cold_starts_total": 0,
}


def _ocr_capacity() -> dict[str, Any]:
    """Labelled fixture: the key set of the OCR ``capacity()`` block (ocr_service.py)."""
    return {
        "state": "serving",
        "accepting": True,
        "saturated": False,
        "requests_limit": 4,
        "requests_active": 1,
        "requests_free": 3,
        "queue_limit": 8,
        "queue_depth": 2,
        "queue_free": 6,
        "images_per_request_limit": 16,
        "batch_images_limit": 32,
        "slots_total": 2,
        "slots_busy": 1,
        "batches_in_flight": 1,
        "loaded": True,
        "loading": False,
    }


def _capacity(**overrides: Any) -> dict[str, Any]:
    return _ocr_capacity() | S0_KEYS | overrides


# --- capacity block (U8) ------------------------------------------------------------------


def test_ocr_shaped_block_with_s0_keys_is_accepted_and_extra_keys_ignored() -> None:
    snapshot = CapacitySnapshot.model_validate(_capacity())
    assert snapshot.requests_free == 3
    assert "images_per_request_limit" not in snapshot.model_dump()


@pytest.mark.parametrize("missing", sorted(S0_KEYS))
def test_ocr_shaped_block_without_an_s0_key_is_refused(missing: str) -> None:
    payload = _capacity()
    del payload[missing]
    with pytest.raises(ValidationError):
        CapacitySnapshot.model_validate(payload)


@pytest.mark.parametrize(
    "overrides",
    [
        {"requests_free": 2},
        {"queue_free": 5},
        {"saturated": True},
        {"accepting": False},
        {"state": "draining"},
        {"slots_busy": 3},
        {"replica_id": "-lead"},
        {"replica_id": "a" * 65},
        {"replica_id": "a/b"},
        {"cold_start_seconds_last": 1.5},
        {"cold_starts_total": 1},
        {"cold_starts_total": 1, "cold_start_seconds_last": float("nan")},
        {"cold_starts_total": 1, "cold_start_seconds_last": -1.0},
        {"requests_limit": 0, "requests_active": 0, "requests_free": 0, "saturated": True},
        {"requests_active": True},
        {"requests_active": 1.0},
        {"unit": "tokens"},
        {"retry_after_seconds": -1},
    ],
)
def test_inconsistent_or_malformed_capacity_is_refused(overrides: dict[str, Any]) -> None:
    with pytest.raises(ValidationError):
        CapacitySnapshot.model_validate(_capacity(**overrides))


def test_cold_start_figures_accept_an_integer_duration_and_a_count() -> None:
    snapshot = CapacitySnapshot.model_validate(
        _capacity(cold_starts_total=3, cold_start_seconds_last=42)
    )
    assert snapshot.cold_start_seconds_last == 42.0


def _takes_one_more(raw: dict[str, Any]) -> bool:
    """Domain rule: a free request slot, plus a queue place unless the service has no queue."""
    has_queue_place = raw["queue_limit"] == 0 or raw["queue_depth"] < raw["queue_limit"]
    return bool(raw["requests_active"] < raw["requests_limit"] and has_queue_place)


def test_an_unqueued_service_is_saturated_only_by_its_request_slots() -> None:
    idle = _capacity(queue_limit=0, queue_depth=0, queue_free=0)
    assert not CapacitySnapshot.model_validate(idle).saturated
    full = idle | {"requests_active": 4, "requests_free": 0, "saturated": True}
    assert CapacitySnapshot.model_validate(full).saturated
    with pytest.raises(ValidationError, match="saturated"):
        CapacitySnapshot.model_validate(idle | {"saturated": True})
    queued_full = _capacity(queue_depth=8, queue_free=0)
    with pytest.raises(ValidationError, match="saturated"):
        CapacitySnapshot.model_validate(queued_full)
    assert CapacitySnapshot.model_validate(queued_full | {"saturated": True}).saturated


def _oracle_consistent(raw: dict[str, Any]) -> bool:
    """Independent restatement of the block's arithmetic from its source counters."""
    requests_free = raw["requests_limit"] - raw["requests_active"]
    queue_free = raw["queue_limit"] - raw["queue_depth"]
    requests_free = requests_free if requests_free > 0 else 0
    queue_free = queue_free if queue_free > 0 else 0
    return (
        raw["requests_free"] == requests_free
        and raw["queue_free"] == queue_free
        and raw["saturated"] is not _takes_one_more(raw)
        and raw["accepting"] is (raw["state"] == "serving")
        and raw["slots_busy"] <= raw["slots_total"]
    )


@given(
    state=st.sampled_from(["starting", "serving", "draining", "closed", "failed"]),
    counts=st.tuples(*(st.integers(0, 6) for _ in range(6))),
    limit=st.integers(1, 6),
    flags=st.tuples(st.booleans(), st.booleans()),
    derived=st.tuples(st.integers(0, 6), st.integers(0, 6)),
    honest=st.booleans(),
)
def test_capacity_validation_matches_arithmetic_oracle(
    state: str,
    counts: tuple[int, ...],
    limit: int,
    flags: tuple[bool, bool],
    derived: tuple[int, int],
    honest: bool,
) -> None:
    active, queue_limit, depth, slots_total, slots_busy, _ = counts
    raw = _capacity(
        state=state,
        requests_limit=limit,
        requests_active=active,
        queue_limit=queue_limit,
        queue_depth=depth,
        slots_total=slots_total,
        slots_busy=slots_busy,
        accepting=flags[0],
        saturated=flags[1],
        requests_free=derived[0],
        queue_free=derived[1],
    )
    if honest:
        raw["requests_free"] = max(0, limit - active)
        raw["queue_free"] = max(0, queue_limit - depth)
        raw["saturated"] = not _takes_one_more(raw)
        raw["accepting"] = state == "serving"
    try:
        CapacitySnapshot.model_validate(raw)
    except ValidationError:
        assert not _oracle_consistent(raw)
    else:
        assert _oracle_consistent(raw)


# --- health is public and carries no capacity (class 11) ----------------------------------


def test_signal_paths_split_public_liveness_from_keyed_capacity() -> None:
    assert {"/health"} == PUBLIC_SIGNAL_PATHS
    assert not PUBLIC_SIGNAL_PATHS & KEYED_SIGNAL_PATHS
    assert {"/ready", "/v1/service-info", "/metrics"} <= KEYED_SIGNAL_PATHS
    assert SIGNAL_PATHS == PUBLIC_SIGNAL_PATHS | KEYED_SIGNAL_PATHS


def test_health_body_refuses_capacity_keys_and_binds_reason_to_status() -> None:
    base = {"status": "ok", "service": "ocr", "protocol_version": "service-signals/1"}
    assert HealthBody.model_validate(base | {"reason": None}).http_status == 200
    down = HealthBody.model_validate(base | {"status": "unavailable", "reason": "worker_dead"})
    assert down.http_status == 503
    for bad in (
        base | {"reason": None, "requests_free": 3},
        base | {"reason": None, "queue_depth": 0},
        base | {"reason": "x"},
        base | {"status": "unavailable", "reason": None},
        base | {"reason": None, "protocol_version": "service-signals/2"},
        base | {"reason": None, "service": ""},
    ):
        with pytest.raises(ValidationError):
            HealthBody.model_validate(bad)


def test_health_body_accepts_the_design_note_bodies() -> None:
    # Review S4 F5: the note's 200 body has no reason and its 503 body may carry only the
    # status and reason (R3-service-scaling-design.md, endpoint table).
    ok = {"status": "ok", "service": "embedding", "protocol_version": "service-signals/1"}
    down = {"status": "unavailable", "reason": "gpu_lease_stranded"}
    assert HealthBody.model_validate(ok).wire() == ok
    assert HealthBody.model_validate(down).wire() == down
    assert HealthBody.model_validate(down).http_status == 503
    named = down | {"service": "embedding", "protocol_version": "service-signals/1"}
    assert HealthBody.model_validate(named).wire() == named
    for bad in (
        {"status": "ok", "service": "embedding"},
        {"status": "ok", "protocol_version": "service-signals/1"},
        {"status": "unavailable"},
        {"status": "unavailable", "reason": ""},
        down | {"service": ""},
        down | {"protocol_version": "service-signals/2"},
        down | {"requests_free": 3},
    ):
        with pytest.raises(ValidationError):
            HealthBody.model_validate(bad)


# --- /ready body and checked reading ------------------------------------------------------


def test_ready_body_status_follows_ready_and_refuses_ready_outside_serving() -> None:
    serving = CapacitySnapshot.model_validate(_capacity())
    assert ready_body(True, serving)[0] == 200
    # OCR reports not ready while serving when a reader process is stranded.
    status, body = ready_body(False, serving)
    assert (status, body["ready"], body["state"]) == (503, False, "serving")
    draining = CapacitySnapshot.model_validate(_capacity(state="draining", accepting=False))
    with pytest.raises(ValueError, match="serving"):
        ready_body(True, draining)
    assert ready_body(False, draining)[0] == 503


@pytest.mark.parametrize(
    "status, body",
    [
        (200, {"ready": False} | _capacity()),
        (503, {"ready": True} | _capacity()),
        (500, {"ready": True} | _capacity()),
        (429, {"ready": False} | _capacity()),
        (200, {"ready": 1} | _capacity()),
        (200, _capacity()),
        (200, [("ready", True)]),
        (200, "ready"),
        (200, {"ready": True} | _capacity(requests_free=0)),
        (200, {"ready": True} | _capacity(state="draining", accepting=False)),
        (200, {"ready": True} | _capacity(cold_starts_total=None)),
    ],
)
def test_untrusted_ready_reading_is_unknown(status: int, body: object) -> None:
    assert parse_ready_reading(status, body) is None


def test_service_starting_reading_is_known_and_not_ready() -> None:
    body = {"ready": False} | _capacity(state="starting", accepting=False, loading=True)
    reading = parse_ready_reading(503, body)
    assert reading is not None
    assert (reading.ready, reading.capacity.state) == (False, "starting")


_snapshots = st.builds(
    lambda state, limit, active, qlimit, depth, total, cold: CapacitySnapshot.model_validate(
        _capacity(
            state=state,
            accepting=state == "serving",
            requests_limit=limit,
            requests_active=active,
            requests_free=max(0, limit - active),
            queue_limit=qlimit,
            queue_depth=depth,
            queue_free=max(0, qlimit - depth),
            saturated=limit - active <= 0 or (qlimit > 0 and qlimit - depth <= 0),
            cold_starts_total=total,
            cold_start_seconds_last=None if total == 0 else cold,
        )
    ),
    st.sampled_from(["starting", "serving", "draining", "closed", "failed"]),
    st.integers(1, 8),
    st.integers(0, 10),
    st.integers(0, 8),
    st.integers(0, 10),
    st.integers(0, 3),
    st.floats(0.0, 1e6, allow_nan=False),
)


@given(snapshot=_snapshots, ready=st.booleans())
def test_ready_body_round_trips_through_parse(snapshot: CapacitySnapshot, ready: bool) -> None:
    if ready and snapshot.state != "serving":
        with pytest.raises(ValueError):
            ready_body(ready, snapshot)
        return
    status, body = ready_body(ready, snapshot)
    reading = parse_ready_reading(status, body)
    assert reading is not None
    assert (reading.ready, reading.capacity) == (ready, snapshot)
    flipped = 503 if status == 200 else 200
    assert parse_ready_reading(flipped, body) is None


# --- replication (class 1) ----------------------------------------------------------------


def test_max_replicas_above_one_refused_for_local_store_service() -> None:
    gateway = Replication(replicable=False, local_stores=("JobStore", "IdempotencyStore"))
    check_replicas(gateway, 1)
    with pytest.raises(ValueError, match="JobStore, IdempotencyStore"):
        check_replicas(gateway, 2)
    stateless = Replication(replicable=True, local_stores=())
    check_replicas(stateless, 16)


@pytest.mark.parametrize("value", [0, -1, True, 2.0, "2", None])
def test_max_replicas_must_be_a_positive_integer(value: object) -> None:
    with pytest.raises(ValueError, match="positive integer"):
        check_replicas(Replication(replicable=True, local_stores=()), value)


@pytest.mark.parametrize(
    "replicable, stores",
    [
        (True, ("JobStore",)),
        (False, ()),
        (False, ("JobStore", "JobStore")),
        # Sibling of review F4: a dataclass does not check its Literal fields by itself.
        (False, ("jobstore",)),
        (False, ("SessionStore",)),
        (0, ("JobStore",)),
        (1, ()),
        ("false", ("JobStore",)),
    ],
)
def test_replication_declaration_must_name_its_stores(
    replicable: bool, stores: tuple[Any, ...]
) -> None:
    with pytest.raises(ValueError):
        Replication(replicable=replicable, local_stores=stores)
