"""R3-SERVICE-RESOURCES S5: the attached-backend parsers, poller, pool and answer adapters.

Backend bodies are labelled doubles reconstructed from the pinned sources
(``tests/support/vlm_backend_doubles.py``); none is live evidence.
"""

from __future__ import annotations

import dataclasses
import json
import math
import re
import threading
import time
from typing import Any

import httpx
import pytest
from hypothesis import given
from hypothesis import strategies as st

from image_correction.concurrency import ServiceBusyError
from image_correction.service_drain import counters_released
from image_correction.vlm_backend import (
    KIND_PROTOCOLS,
    PROBE_BODY_BYTES,
    AttachedAdapter,
    AttachedBackend,
    AttachedBackendPool,
    AttachedBackendSpec,
    AttachedPoolError,
    BackendIdentityError,
    BackendNotReadyError,
    BackendProtocolError,
    BackendResponseRefusedError,
    BackendVersionError,
    LlamaCppAdapter,
    parse_prometheus_gauges,
    parse_reported_version,
    release_matches,
    require_listed_alias,
)
from tests.support.vlm_backend_doubles import (
    ALIAS,
    SGLANG_RELEASE,
    VLLM_METRICS_TEXT,
    VLLM_RELEASE,
    FakeClock,
    ScriptedTransport,
    chat_reply,
    connect_error,
    good_routes,
)

KINDS = ("vllm", "sglang")
RELEASES = {"vllm": VLLM_RELEASE, "sglang": SGLANG_RELEASE}
VERSION_PATHS = {"vllm": "/version", "sglang": "/server_info"}


def spec(kind: str = "vllm", **overrides: Any) -> AttachedBackendSpec:
    values: dict[str, Any] = {
        "kind": kind,
        "alias": ALIAS,
        "reported_root": None,
        "release": RELEASES[kind],
        "base_url": "http://127.0.0.1:8000/v1",
        "probe_timeout_seconds": 5.0,
        "poll_interval_seconds": 2.0,
    }
    values.update(overrides)
    return AttachedBackendSpec(**values)


def backend(
    kind: str = "vllm", transport: ScriptedTransport | None = None, **overrides: Any
) -> tuple[AttachedBackend, ScriptedTransport, FakeClock]:
    clock = FakeClock()
    scripted = transport or ScriptedTransport(good_routes(kind))
    return (
        AttachedBackend(spec(kind, **overrides), transport=scripted, clock=clock),
        scripted,
        clock,
    )


def pool(
    kind: str = "vllm", *, capacity: int = 2, queue: int | None = 4, polled: bool = True
) -> tuple[AttachedBackendPool, ScriptedTransport, FakeClock]:
    attached, scripted, clock = backend(kind)
    if polled:
        attached.poll_once()
    return (
        AttachedBackendPool(attached, capacity=capacity, max_queue_requests=queue),
        scripted,
        clock,
    )


def models_body(*identifiers: object) -> bytes:
    return json.dumps({"object": "list", "data": [{"id": item} for item in identifiers]}).encode()


# ---- /v1/models ----


def test_the_model_list_must_be_exactly_the_configured_alias() -> None:
    require_listed_alias(models_body(ALIAS), ALIAS)


@pytest.mark.parametrize(
    "body",
    [
        models_body(),
        models_body("other"),
        models_body(ALIAS, "other"),
        models_body("other", ALIAS),
        models_body(ALIAS, ALIAS),
        models_body(ALIAS.upper()),
        models_body(ALIAS + " "),
        models_body(" " + ALIAS),
        models_body(ALIAS + "\x00"),
        models_body("qwen35\u20112b"),
        models_body(ALIAS[:-1]),
    ],
)
def test_any_other_model_list_is_an_identity_mismatch(body: bytes) -> None:
    with pytest.raises(BackendIdentityError):
        require_listed_alias(body, ALIAS)


@pytest.mark.parametrize(
    "body",
    [
        b"",
        b"not json",
        b"[]",
        b'{"data": "x"}',
        b'{"object": "list"}',
        b'{"data": [1]}',
        b'{"data": [{"id": 7}]}',
        b'{"data": [{"name": "qwen35-2b"}]}',
        b'{"data": [{"id": null}]}',
        b"\xff\xfe",
        b'{"data": [{"id": "qwen35-2b"}]',
    ],
)
def test_a_malformed_model_list_is_a_protocol_error_not_a_pass(body: bytes) -> None:
    with pytest.raises(BackendProtocolError):
        require_listed_alias(body, ALIAS)


@given(st.lists(st.text(max_size=12), max_size=4), st.text(max_size=12))
def test_property_a_listing_passes_only_when_it_is_exactly_the_alias(
    identifiers: list[str], alias: str
) -> None:
    body = models_body(*identifiers)
    if identifiers == [alias]:
        require_listed_alias(body, alias)
    else:
        with pytest.raises(BackendIdentityError):
            require_listed_alias(body, alias)


# ---- version ----


@pytest.mark.parametrize(
    ("body", "version"),
    [
        (b'{"version":"0.30.0"}', "0.30.0"),
        (b'{"version":"0.30.0+cu130"}', "0.30.0+cu130"),
        (b'{"version":"0.5.20","other":1}', "0.5.20"),
    ],
)
def test_the_reported_version_is_read_from_the_version_key(body: bytes, version: str) -> None:
    assert parse_reported_version(body) == version


@pytest.mark.parametrize(
    "body",
    [
        b"{}",
        b'{"version": 30}',
        b'{"version": null}',
        b'{"version": ""}',
        b'{"version": " 0.30.0"}',
        b'{"version": "0.30.0\\n"}',
        b'{"version": "v 0.30.0"}',
        b'{"version": "' + b"9" * 65 + b'"}',
        b'{"version": "0.30.0;rm"}',
        b"[]",
        b"nope",
        b'{"version": {"a": 1}}',
    ],
)
def test_an_unreadable_version_is_refused(body: bytes) -> None:
    with pytest.raises(BackendProtocolError):
        parse_reported_version(body)


def test_an_unreadable_version_is_a_version_error() -> None:
    with pytest.raises(BackendVersionError):
        parse_reported_version(b'{"version": 3}')


@pytest.mark.parametrize(
    ("declared", "reported", "matches"),
    [
        ("v0.30.0", "0.30.0", True),
        ("v0.30.0", "0.30.0+cu130", True),
        ("v0.30.0", "0.30.0+cu130.torch2", True),
        ("v0.5.20", "0.5.20", True),
        ("v0.30.0", "0.31.0", False),
        ("v0.30.0", "0.30.1", False),
        ("v0.30.0", "0.30.0.1", False),
        ("v0.30.0", "0.30.00", False),
        ("v0.30.0", "0.30.0rc1", False),
        ("v0.30.0", "0.30.0+", False),
        ("v0.30.0", "0.30.0-dev", False),
        ("v0.30.0", "v0.30.0", False),
        ("v0.30.0", "0.3.0", False),
        ("v0.5.2", "0.5.20", False),
        ("v0.5.20", "0.5.2", False),
        ("v0.30.0", "", False),
        ("v", "", False),
        ("v0.30.0", "0.30.0 ", False),
    ],
)
def test_the_reported_release_must_be_the_declared_one(
    declared: str, reported: str, matches: bool
) -> None:
    assert release_matches(declared, reported) is matches


_PUBLIC = "0.30.0"
_LOCAL = re.compile(r"\+[0-9a-z]+([._-][0-9a-z]+)*", re.IGNORECASE)


@given(st.text(alphabet="0123456789.+abc-_", max_size=14))
def test_property_a_release_matches_only_itself_or_its_local_build(reported: str) -> None:
    expected = reported == _PUBLIC or (
        reported.startswith(_PUBLIC) and _LOCAL.fullmatch(reported[len(_PUBLIC) :]) is not None
    )
    assert release_matches("v" + _PUBLIC, reported) is expected


@given(st.text(alphabet="0123456789.", min_size=1, max_size=8))
def test_property_a_different_public_version_never_matches(public: str) -> None:
    assert release_matches("v" + _PUBLIC, public) is (public == _PUBLIC)


# ---- Prometheus gauges ----

NAMES = ("vllm:num_requests_running", "vllm:num_requests_waiting")


def test_the_gauges_of_a_recorded_exposition_are_summed_by_name() -> None:
    assert parse_prometheus_gauges(VLLM_METRICS_TEXT, NAMES) == {NAMES[0]: 2, NAMES[1]: 1}


def test_engine_series_are_summed() -> None:
    text = (
        f'{NAMES[0]}{{engine="0",model_name="m"}} 2.0\n'
        f'{NAMES[0]}{{engine="1",model_name="m"}} 3.0\n'
        f'{NAMES[1]}{{engine="0",model_name="m"}} 0\n'
    )
    assert parse_prometheus_gauges(text, NAMES) == {NAMES[0]: 5, NAMES[1]: 0}


@pytest.mark.parametrize(
    ("line", "count"),
    [
        (f"{NAMES[0]} 4", 4),
        (f"{NAMES[0]} 4.0", 4),
        (f"{NAMES[0]} 1e3", 1000),
        (f"{NAMES[0]} +7", 7),
        (f"{NAMES[0]} 4 1760000000000", 4),
        (f'{NAMES[0]}{{a="}}"}} 4', 4),
        (f'{NAMES[0]}{{a="\\"}} 9"}} 4', 4),
        (f'{NAMES[0]}{{a="x"}}\t4', 4),
        (f"  {NAMES[0]} 4\r", 4),
        (f"{NAMES[0]} 0", 0),
        (f"{NAMES[0]} {2**53}", 2**53),
    ],
)
def test_sample_syntax_variants_read_one_exact_count(line: str, count: int) -> None:
    assert parse_prometheus_gauges(line + "\n", NAMES) == {NAMES[0]: count}


@pytest.mark.parametrize(
    "line",
    [
        f"{NAMES[0]} NaN",
        f"{NAMES[0]} +Inf",
        f"{NAMES[0]} -Inf",
        f"{NAMES[0]} Inf",
        f"{NAMES[0]} -1",
        f"{NAMES[0]} 1.5",
        f"{NAMES[0]} 0x10",
        f"{NAMES[0]} 1e400",
        f"{NAMES[0]} {2**53 + 2}",
        f"{NAMES[0]} 4 5 6",
        f"{NAMES[0]} 4 notatime",
        f"{NAMES[0]} ",
        f"{NAMES[0]}",
        f'{NAMES[0]}{{a="x" 4',
        f'{NAMES[0]}{{a="x\\"}} 4',
        f"{NAMES[0]} 1,5",
        f"{NAMES[0]} ١٢",
    ],
)
def test_a_bad_requested_sample_is_a_protocol_error(line: str) -> None:
    with pytest.raises(BackendProtocolError):
        parse_prometheus_gauges(line + "\n", NAMES)


def test_a_repeated_series_is_a_protocol_error() -> None:
    text = f'{NAMES[0]}{{engine="0"}} 1\n{NAMES[0]}{{engine="0"}} 2\n'
    with pytest.raises(BackendProtocolError):
        parse_prometheus_gauges(text, NAMES)
    unlabelled = f"{NAMES[0]} 1\n{NAMES[0]} 2\n"
    with pytest.raises(BackendProtocolError):
        parse_prometheus_gauges(unlabelled, NAMES)


def test_unrequested_and_commented_lines_are_never_parsed() -> None:
    text = (
        f"# {NAMES[0]} NaN\n"
        f"{NAMES[0]}_total NaN\n"
        f"x{NAMES[0]} NaN\n"
        "vllm:other -9 garbage\n"
        "\n"
        f"{NAMES[1]} 2\n"
    )
    assert parse_prometheus_gauges(text, NAMES) == {NAMES[1]: 2}


def test_an_absent_gauge_is_absent_from_the_result() -> None:
    assert parse_prometheus_gauges("", NAMES) == {}


@given(st.text(max_size=300))
def test_property_a_scrape_is_whole_counts_or_a_protocol_error(text: str) -> None:
    try:
        result = parse_prometheus_gauges(text, NAMES)
    except BackendProtocolError:
        return
    assert set(result) <= set(NAMES)
    assert all(type(value) is int and 0 <= value <= 2**53 * 1024 for value in result.values())


@given(
    st.lists(st.integers(min_value=0, max_value=10**6), min_size=0, max_size=6),
    st.lists(st.integers(min_value=0, max_value=10**6), min_size=0, max_size=6),
)
def test_property_series_counts_add_up(running: list[int], waiting: list[int]) -> None:
    lines = [f'{NAMES[0]}{{engine="{i}"}} {value}.0' for i, value in enumerate(running)]
    lines += [f'{NAMES[1]}{{engine="{i}"}} {value}' for i, value in enumerate(waiting)]
    result = parse_prometheus_gauges("\n".join(lines), NAMES)
    assert result.get(NAMES[0]) == (sum(running) if running else None)
    assert result.get(NAMES[1]) == (sum(waiting) if waiting else None)
    assert all(math.isfinite(value) for value in result.values())


# ---- the poller ----


@pytest.mark.parametrize("kind", KINDS)
def test_a_healthy_backend_reads_ready_with_its_version_and_counts(kind: str) -> None:
    attached, transport, _ = backend(kind)
    reading = attached.poll_once()
    assert reading.ready and reading.reason is None
    assert reading.reported_version == RELEASES[kind].removeprefix("v")
    assert (reading.running, reading.waiting) == ((2, 1) if kind == "vllm" else (3, 0))
    assert transport.paths() == ["/health", "/v1/models", VERSION_PATHS[kind], "/metrics"]
    assert all(url.startswith("http://127.0.0.1:8000/") for url in transport.calls)
    assert all(limit == (5.0, PROBE_BODY_BYTES) for limit in transport.limits)


@pytest.mark.parametrize("kind", KINDS)
def test_the_kind_table_names_the_pinned_routes(kind: str) -> None:
    assert KIND_PROTOCOLS[kind].health_path == "/health"
    assert KIND_PROTOCOLS[kind].version_path == VERSION_PATHS[kind]


@pytest.mark.parametrize("kind", KINDS)
@pytest.mark.parametrize("status", [503, 500, 404, 204, 302])
def test_a_health_status_other_than_200_reads_unhealthy_and_probes_no_further(
    kind: str, status: int
) -> None:
    attached, transport, _ = backend(kind)
    transport.routes["/health"] = (status, b"")
    reading = attached.poll_once()
    assert not reading.ready and reading.reason == "backend_unhealthy"
    assert transport.paths() == ["/health"]


@pytest.mark.parametrize("kind", KINDS)
def test_a_models_status_other_than_200_reads_unhealthy(kind: str) -> None:
    attached, transport, _ = backend(kind)
    transport.routes["/v1/models"] = (503, b"{}")
    reading = attached.poll_once()
    assert not reading.ready and reading.reason == "backend_unhealthy"


@pytest.mark.parametrize("kind", KINDS)
def test_another_model_alias_reads_an_identity_mismatch(kind: str) -> None:
    attached, transport, _ = backend(kind)
    transport.routes["/v1/models"] = (200, models_body("other-model"))
    reading = attached.poll_once()
    assert not reading.ready and reading.reason == "backend_identity_mismatch"
    assert VERSION_PATHS[kind] not in transport.paths()


@pytest.mark.parametrize("kind", KINDS)
@pytest.mark.parametrize(
    "body",
    [
        b'{"version":"0.29.0"}',
        b'{"version":"9.9.9"}',
        b'{"version":"0.30.0rc1"}',
        b"{}",
        b'{"version":7}',
        b"",
    ],
)
def test_another_or_unreadable_version_reads_a_version_mismatch(kind: str, body: bytes) -> None:
    attached, transport, _ = backend(kind)
    transport.routes[VERSION_PATHS[kind]] = (200, body)
    reading = attached.poll_once()
    expected = "backend_protocol_error" if body == b"" else "backend_version_mismatch"
    assert not reading.ready and reading.reason == expected
    assert "/metrics" not in transport.paths()


@pytest.mark.parametrize("kind", KINDS)
@pytest.mark.parametrize("status", [404, 500, 503, 204, 302])
def test_a_version_route_status_other_than_200_is_transient_not_a_version_mismatch(
    kind: str, status: int
) -> None:
    # Review P3-2: a route that does not answer says nothing about the release, so it reads
    # like any other outage (``backend_unhealthy``: chat code ``upstream_unavailable`` with
    # ``Retry-After``, no fault code, no WARNING), and the next good cycle serves again.
    attached, transport, _ = backend(kind)
    transport.routes[VERSION_PATHS[kind]] = (status, b"")
    reading = attached.poll_once()
    assert not reading.ready and reading.reason == "backend_unhealthy"
    assert "/metrics" not in transport.paths()
    transport.routes[VERSION_PATHS[kind]] = good_routes(kind)[VERSION_PATHS[kind]]
    assert attached.poll_once().ready


def test_the_declared_build_label_is_accepted_for_the_declared_release() -> None:
    attached, transport, _ = backend("vllm")
    transport.routes["/version"] = (200, b'{"version":"0.30.0+cu130"}')
    assert attached.poll_once().ready


@pytest.mark.parametrize("kind", KINDS)
@pytest.mark.parametrize(
    "failure",
    [connect_error(), httpx.ReadTimeout("slow"), httpx.RemoteProtocolError("cut"), OSError("down")],
)
def test_an_unreachable_backend_reads_unreachable_on_any_route(
    kind: str, failure: BaseException
) -> None:
    for path in ("/health", "/v1/models", VERSION_PATHS[kind]):
        attached, transport, _ = backend(kind)
        transport.routes[path] = failure
        reading = attached.poll_once()
        assert not reading.ready and reading.reason == "backend_unreachable"


@pytest.mark.parametrize("kind", KINDS)
def test_truncated_non_json_and_oversize_answers_read_a_protocol_error(kind: str) -> None:
    from image_correction.vlm_backend import _ProbeTooLargeError

    for path, answer in (
        ("/v1/models", (200, b'{"data": [{"id": "qwen35-2b"')),
        ("/v1/models", (200, b"<html>")),
        ("/v1/models", _ProbeTooLargeError()),
        (VERSION_PATHS[kind], _ProbeTooLargeError()),
        (VERSION_PATHS[kind], (200, b'{"version"')),
    ):
        attached, transport, _ = backend(kind)
        transport.routes[path] = answer
        reading = attached.poll_once()
        assert not reading.ready and reading.reason == "backend_protocol_error", (path, answer)


def test_an_unexpected_probe_failure_never_escapes_the_poller() -> None:
    attached, transport, _ = backend()
    transport.routes["/health"] = RuntimeError("surprise")
    reading = attached.poll_once()
    assert not reading.ready and reading.reason == "backend_protocol_error"
    assert attached.latest() == reading


@pytest.mark.parametrize("kind", KINDS)
@pytest.mark.parametrize(
    "metrics",
    [
        (500, b""),
        (404, b""),
        (200, b"\xff\xfe"),
        (200, b"vllm:num_requests_running NaN\nsglang:num_running_reqs NaN\n"),
        (200, b"# only comments\n"),
        (200, b""),
        connect_error(),
        httpx.ReadTimeout("slow"),
        OSError("down"),
    ],
)
def test_a_failed_metrics_scrape_never_changes_readiness(kind: str, metrics: Any) -> None:
    attached, transport, _ = backend(kind)
    transport.routes["/metrics"] = metrics
    reading = attached.poll_once()
    assert reading.ready and reading.reason is None
    assert (reading.running, reading.waiting) == (None, None)


def test_a_scrape_with_only_one_gauge_reports_no_counts() -> None:
    attached, transport, _ = backend("vllm")
    transport.routes["/metrics"] = (200, b"vllm:num_requests_running 2\n")
    reading = attached.poll_once()
    assert reading.ready and (reading.running, reading.waiting) == (None, None)


@pytest.mark.parametrize("kind", KINDS)
def test_a_swapped_backend_flips_readiness_between_polls_and_back(kind: str) -> None:
    attached, transport, _ = backend(kind)
    assert attached.poll_once().ready
    transport.routes["/v1/models"] = (200, models_body("some-other-model"))
    swapped = attached.poll_once()
    assert not swapped.ready and swapped.reason == "backend_identity_mismatch"
    assert attached.latest() == swapped
    transport.routes["/v1/models"] = good_routes(kind)["/v1/models"]
    transport.routes[VERSION_PATHS[kind]] = (200, b'{"version":"0.0.1"}')
    upgraded = attached.poll_once()
    assert not upgraded.ready and upgraded.reason == "backend_version_mismatch"
    transport.routes[VERSION_PATHS[kind]] = good_routes(kind)[VERSION_PATHS[kind]]
    assert attached.poll_once().ready


def test_a_late_attached_probe_cannot_replace_a_newer_reading(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    attached, _, _ = backend()
    ready = attached.poll_once()
    entered = threading.Event()
    release = threading.Event()
    old = dataclasses.replace(ready, ready=False, reason="backend_unreachable")

    def probe(_started: float) -> Any:
        if not entered.is_set():
            entered.set()
            assert release.wait(5), "older attached probe was not released"
            return old
        return ready

    monkeypatch.setattr(attached, "_probe", probe)
    worker = threading.Thread(target=attached.poll_once)
    worker.start()
    try:
        assert entered.wait(5), "older attached probe did not enter"
        assert attached.poll_once() is ready
    finally:
        release.set()
        worker.join(5)
    assert not worker.is_alive()
    assert attached.latest() is ready, "late attached probe replaced the newer reading"


def test_a_reading_expires_after_one_poll_gap_plus_two_probe_cycles() -> None:
    attached, _, clock = backend("vllm")
    assert attached.fresh() is None and attached.latest() is None
    attached.poll_once()
    window = 2.0 + 2 * 4 * 5.0
    assert attached.spec.freshness_seconds == window
    clock.now += window
    assert attached.fresh() is not None
    clock.now += 0.001
    assert attached.fresh() is None
    assert attached.latest() is not None


@pytest.mark.parametrize("kind", KINDS)
@pytest.mark.parametrize("ready", [True, False])
def test_a_reading_is_stamped_with_the_start_of_its_probe_cycle(kind: str, ready: bool) -> None:
    attached, transport, clock = backend(kind)
    started = clock.now

    def slow() -> tuple[int, bytes]:
        clock.now += 3.0
        return (200, b"") if ready else (503, b"")

    transport.routes["/health"] = slow
    reading = attached.poll_once()
    assert reading.ready is ready
    assert clock.now == started + 3.0 and reading.checked_at == started
    assert attached.latest() == reading


@pytest.mark.parametrize("kind", KINDS)
def test_an_unexpected_failure_is_stamped_with_the_cycle_start_too(kind: str) -> None:
    attached, transport, clock = backend(kind)
    started = clock.now

    def boom() -> tuple[int, bytes]:
        clock.now += 1.0
        raise RuntimeError("surprise")

    transport.routes["/health"] = boom
    assert attached.poll_once().checked_at == started


@pytest.mark.parametrize("kind", KINDS)
@pytest.mark.parametrize("path_of", ["health", "models", "version"])
def test_a_probe_over_its_total_deadline_reads_unreachable_even_with_a_good_answer(
    kind: str, path_of: str
) -> None:
    path = {"health": "/health", "models": "/v1/models", "version": VERSION_PATHS[kind]}[path_of]
    good = good_routes(kind)[path]
    attached, transport, clock = backend(kind)

    def overdue(taken: float) -> Any:
        def answer() -> tuple[int, bytes]:
            clock.now += taken
            return good

        return answer

    transport.routes[path] = overdue(5.0)  # exactly the probe timeout: still in time
    assert attached.poll_once().ready
    transport.routes[path] = overdue(5.001)
    reading = attached.poll_once()
    assert not reading.ready and reading.reason == "backend_unreachable"


def test_a_slow_metrics_scrape_costs_only_the_counts() -> None:
    attached, transport, clock = backend("vllm")
    good = good_routes("vllm")["/metrics"]

    def overdue() -> tuple[int, bytes]:
        clock.now += 9.0
        return good

    transport.routes["/metrics"] = overdue
    reading = attached.poll_once()
    assert reading.ready and (reading.running, reading.waiting) == (None, None)


def test_the_probe_deadline_is_the_configured_probe_timeout() -> None:
    attached, transport, _ = backend("vllm", probe_timeout_seconds=17.5)
    attached.poll_once()
    assert {timeout for timeout, _ in transport.limits} == {17.5}


def test_the_root_url_drops_the_openai_prefix_and_slashes() -> None:
    assert spec(base_url="http://127.0.0.1:8000/v1").root_url == "http://127.0.0.1:8000"
    assert spec(base_url="http://127.0.0.1:8000/v1/").root_url == "http://127.0.0.1:8000"
    assert spec(base_url="http://127.0.0.1:8000").root_url == "http://127.0.0.1:8000"


def test_the_poller_thread_polls_and_leaves_nothing_after_stop() -> None:
    attached, transport, _ = backend("vllm", poll_interval_seconds=0.01, probe_timeout_seconds=0.05)
    baseline = {thread.ident for thread in threading.enumerate()}
    attached.start()
    with pytest.raises(RuntimeError, match="already started"):
        attached.start()
    deadline = time.monotonic() + 5
    while attached.latest() is None and time.monotonic() < deadline:
        time.sleep(0.005)
    assert attached.latest() is not None
    attached.stop()
    calls = len(transport.calls)
    time.sleep(0.08)
    assert len(transport.calls) == calls
    leftover = [t for t in threading.enumerate() if t.ident not in baseline and t.is_alive()]
    assert [t for t in leftover if t.name == "vlm-backend-poller"] == []
    attached.stop()


@pytest.mark.parametrize(
    ("poll", "probe"), [(2.0, 1.0e300), (1.0e300, 0.05), (1.0e300, 1.0e300)], ids=str
)
def test_a_finite_but_huge_wait_does_not_overflow_the_platform_wait_limit(
    poll: float, probe: float
) -> None:
    # Review P3-1, sibling form: a finite window above ``threading.TIMEOUT_MAX`` made
    # ``Thread.join`` / ``Event.wait`` raise ``OverflowError`` (in ``stop`` and in the poller).
    attached, _, _ = backend("vllm", poll_interval_seconds=poll, probe_timeout_seconds=probe)
    attached.start()
    deadline = time.monotonic() + 5
    while attached.latest() is None and time.monotonic() < deadline:
        time.sleep(0.005)
    assert attached.latest() is not None
    attached.stop()
    assert attached._thread is None


def test_stopping_an_unstarted_poller_is_a_noop_and_touches_nothing() -> None:
    attached, transport, _ = backend()
    attached.stop()
    assert transport.calls == []


def test_a_poller_that_will_not_stop_is_reported() -> None:
    gate = threading.Event()
    attached, transport, _ = backend("vllm", poll_interval_seconds=0.01, probe_timeout_seconds=0.01)
    transport.routes["/health"] = lambda: (gate.wait(5), (200, b""))[1]
    attached.start()
    time.sleep(0.05)
    try:
        with pytest.raises(AttachedPoolError, match="did not stop"):
            attached.stop()
        assert attached._thread is not None
    finally:
        gate.set()
        if attached._thread is not None:
            attached._thread.join(5)
        attached.stop()


# ---- the pool ----


def test_a_pool_refuses_before_the_first_poll_with_service_starting() -> None:
    attached_pool, _, _ = pool(polled=False)
    with pytest.raises(BackendNotReadyError) as raised, attached_pool.lease():
        pass
    assert raised.value.code == "service_starting"
    assert attached_pool.busy_replicas == 0


@pytest.mark.parametrize(
    ("changes", "code"),
    [
        ({"/health": (503, b"")}, "upstream_unavailable"),
        ({"/v1/models": (200, models_body("x"))}, "backend_identity_mismatch"),
        ({"/version": (200, b'{"version":"1.0.0"}')}, "backend_identity_mismatch"),
        ({"/health": connect_error()}, "upstream_unavailable"),
        # Review P3-2: a 200 the protocol refuses is a fault, a version route that does not
        # answer is an outage.
        ({"/v1/models": (200, b"junk")}, "backend_identity_mismatch"),
        ({"/version": (404, b"")}, "upstream_unavailable"),
    ],
)
def test_a_not_ready_reading_refuses_the_lease_with_a_fixed_code(
    changes: dict[str, Any], code: str
) -> None:
    attached_pool, transport, _ = pool()
    transport.routes.update(changes)
    attached_pool.backend.poll_once()
    with pytest.raises(BackendNotReadyError) as raised, attached_pool.lease():
        pass
    assert raised.value.code == code


def test_a_stale_reading_refuses_the_lease_and_reads_starting() -> None:
    attached_pool, _, clock = pool()
    with attached_pool.lease():
        pass
    clock.now += 1000
    with pytest.raises(BackendNotReadyError) as raised, attached_pool.lease():
        pass
    assert raised.value.code == "upstream_unavailable"
    info = attached_pool.backend_info()
    assert info["ready"] is False and info["reason"] == "stale_reading"
    assert attached_pool.signal_counters(2, 0).state == "starting"


def test_leases_overlap_up_to_the_capacity_then_the_next_is_busy() -> None:
    attached_pool, _, _ = pool(capacity=3)
    entered = threading.Barrier(4, timeout=5)
    release = threading.Event()
    refused: list[BaseException] = []

    def hold() -> None:
        with attached_pool.lease():
            entered.wait()
            release.wait(5)

    workers = [threading.Thread(target=hold) for _ in range(3)]
    for worker in workers:
        worker.start()
    entered.wait()
    try:
        assert attached_pool.busy_replicas == 3
        try:
            with attached_pool.lease():
                pass
        except ServiceBusyError as error:
            refused.append(error)
    finally:
        release.set()
        for worker in workers:
            worker.join(5)
    assert len(refused) == 1
    assert attached_pool.busy_replicas == 0
    with attached_pool.lease():
        assert attached_pool.busy_replicas == 1


def test_a_lease_is_returned_when_the_body_raises() -> None:
    attached_pool, _, _ = pool(capacity=1)
    with pytest.raises(ValueError), attached_pool.lease():
        raise ValueError("boom")
    assert attached_pool.busy_replicas == 0
    with attached_pool.lease():
        pass


def test_a_cancelled_request_never_takes_a_lease() -> None:
    attached_pool, _, _ = pool()
    cancel = threading.Event()
    cancel.set()
    with pytest.raises(TimeoutError), attached_pool.lease(cancel_event=cancel):
        pass
    assert attached_pool.busy_replicas == 0


def test_the_endpoint_is_the_configured_base_url_and_holds_no_gpu_lease() -> None:
    attached_pool, _, _ = pool()
    (endpoint,) = attached_pool.supervisors
    assert endpoint.base_url == "http://127.0.0.1:8000/v1"
    assert endpoint.loaded is True and endpoint.stranded is False
    assert endpoint.gpu_lease_snapshot() == {"mode": "operator_owned", "held": False}


def test_stop_closes_the_pool_and_never_touches_the_backend() -> None:
    attached_pool, transport, _ = pool()
    calls = list(transport.calls)
    attached_pool.stop()
    assert attached_pool.closed
    assert transport.calls == calls
    with pytest.raises(BackendNotReadyError) as raised, attached_pool.lease():
        pass
    assert raised.value.code == "service_closed"
    assert attached_pool.signal_counters(2, 0).state == "closed"


def test_stop_with_a_live_lease_closes_but_reports_the_stranded_lease() -> None:
    attached_pool, _, _ = pool()
    with attached_pool.lease():
        with pytest.raises(AttachedPoolError, match="request leases"):
            attached_pool.stop()
        assert attached_pool.closed
    attached_pool.stop()


def test_stop_with_a_live_lease_still_stops_the_poller() -> None:
    attached, transport, _ = backend("vllm", poll_interval_seconds=0.01, probe_timeout_seconds=0.05)
    attached_pool = AttachedBackendPool(attached, capacity=2, max_queue_requests=None)
    attached_pool.start()
    deadline = time.monotonic() + 5
    while attached.latest() is None and time.monotonic() < deadline:
        time.sleep(0.005)
    with attached_pool.lease():
        with pytest.raises(AttachedPoolError, match="request leases"):
            attached_pool.stop()
        calls = len(transport.calls)
        time.sleep(0.08)
        assert len(transport.calls) == calls  # no probe after the failed stop
        assert [t for t in threading.enumerate() if t.name == "vlm-backend-poller"] == []
    attached_pool.stop()


def test_a_closed_or_started_pool_cannot_be_started() -> None:
    attached_pool, _, _ = pool()
    attached_pool.stop()
    with pytest.raises(RuntimeError, match="cannot be started"):
        attached_pool.start()


@pytest.mark.parametrize("capacity", [0, -1, True, 1.0, "2", None])
def test_a_pool_refuses_a_capacity_that_is_not_a_positive_integer(capacity: Any) -> None:
    attached, _, _ = backend()
    with pytest.raises(ValueError, match="capacity"):
        AttachedBackendPool(attached, capacity=capacity, max_queue_requests=None)


@pytest.mark.parametrize("queue", [0, -1, True, 1.0, "2"])
def test_a_pool_refuses_a_queue_limit_that_is_not_a_positive_integer_or_null(queue: Any) -> None:
    attached, _, _ = backend()
    with pytest.raises(ValueError, match="queue limit"):
        AttachedBackendPool(attached, capacity=1, max_queue_requests=queue)


def test_an_unsupported_kind_is_refused() -> None:
    with pytest.raises(ValueError, match="not supported"):
        AttachedBackend(
            dataclasses.replace(spec("vllm"), kind="llama_cpp"),  # type: ignore[arg-type]
            transport=ScriptedTransport({}),
        )
    with pytest.raises(ValueError, match="not supported"):
        AttachedAdapter("llama_cpp", ALIAS)  # type: ignore[arg-type]


# ---- service-signals/1 mapping ----


def test_signal_counters_map_the_backend_reading_into_the_protocol_fields() -> None:
    attached_pool, _, _ = pool(capacity=8, queue=16)
    counters = attached_pool.signal_counters(8, 1)
    assert counters.state == "serving"
    assert (counters.requests_limit, counters.requests_active) == (8, 1)
    assert counters.slots_total == 8
    assert counters.slots_busy == 2  # the backend's own running count (two other clients)
    assert counters.queue_limit == 16 and counters.queue_depth == 1
    assert counters.loaded is True and counters.unit == "requests"
    assert counters.fault_code is None
    assert counters.extra["backend"]["capacity_source"] == "backend"


@pytest.mark.parametrize("kind", KINDS)
@pytest.mark.parametrize(
    ("route", "body", "mismatch"),
    [
        ("/v1/models", models_body("x"), True),
        ("version", b'{"version":"0.0.1"}', True),
        ("version", b'{"version":7}', True),
        ("/health", (503, b""), False),
        ("/v1/models", (503, b"{}"), False),
        ("version", (404, b""), False),
        ("version", (500, b""), False),
        # A 200 body the pinned protocol refuses is a configuration fault too (review P3-2).
        ("/v1/models", b"junk", True),
        ("version", b"junk", True),
    ],
)
def test_only_a_200_answer_the_protocol_refuses_carries_the_fixed_fault_code(
    kind: str, route: str, body: Any, mismatch: bool
) -> None:
    attached_pool, transport, clock = pool(kind)
    path = VERSION_PATHS[kind] if route == "version" else route
    transport.routes[path] = body if isinstance(body, tuple) else (200, body)
    attached_pool.backend.poll_once()
    counters = attached_pool.signal_counters(2, 0)
    assert counters.state == "starting"
    assert counters.fault_code == ("backend_identity_mismatch" if mismatch else None)
    # A stale mismatch reads as a stale reading, not as a permanent fault.
    clock.now += 1000
    stale = attached_pool.signal_counters(2, 0)
    assert stale.state == "starting" and stale.fault_code is None


def test_a_serving_pool_carries_no_fault_code() -> None:
    attached_pool, _, _ = pool()
    assert attached_pool.signal_counters(2, 0).fault_code is None


def test_signal_counters_fall_back_to_local_load_without_a_scrape() -> None:
    attached_pool, transport, _ = pool(capacity=4, queue=None)
    transport.routes["/metrics"] = (500, b"")
    attached_pool.backend.poll_once()
    with attached_pool.lease():
        counters = attached_pool.signal_counters(4, 1)
    assert counters.slots_busy == 1 and counters.queue_depth == 0 and counters.queue_limit == 0
    assert counters.extra["backend"]["capacity_source"] == "local"


def test_busy_slots_never_exceed_the_capacity() -> None:
    attached_pool, transport, _ = pool(capacity=2)
    transport.routes["/metrics"] = (
        200,
        b"vllm:num_requests_running 40\nvllm:num_requests_waiting 9\n",
    )
    attached_pool.backend.poll_once()
    assert attached_pool.signal_counters(2, 0).slots_busy == 2


def test_backend_load_does_not_hold_the_drain_busy_check_but_the_model_stays_loaded() -> None:
    attached_pool, _, _ = pool(capacity=8)
    assert attached_pool.signal_counters(8, 0).slots_busy == 2
    attached_pool.stop()
    closed = attached_pool.signal_counters(8, 0)
    assert closed.state == "closed" and closed.slots_busy == 0 and closed.queue_depth == 0
    # The operator's model is still resident: a close is never a release (S5 fix round 1 F1).
    assert closed.loaded is True
    assert counters_released(closed) is False


@pytest.mark.parametrize("kind", KINDS)
@pytest.mark.parametrize("closed", [False, True])
@pytest.mark.parametrize("polled", [False, True])
def test_no_counters_of_an_attached_pool_ever_prove_a_release(
    kind: str, closed: bool, polled: bool
) -> None:
    attached_pool, transport, _ = pool(kind, polled=polled)
    if polled:
        transport.routes["/v1/models"] = (200, models_body("some-other-model"))
        attached_pool.backend.poll_once()
    if closed:
        attached_pool.stop()
    counters = attached_pool.signal_counters(2, 0)
    assert counters.loaded is True
    assert counters_released(counters) is False


@pytest.mark.parametrize("kind", KINDS)
def test_the_backend_block_declares_identity_without_claiming_a_proof(kind: str) -> None:
    attached_pool, _, _ = pool(kind)
    block = attached_pool.backend_info()
    assert block == {
        "kind": kind,
        "identity": "declared",
        "version_declared": RELEASES[kind],
        "version_reported": RELEASES[kind].removeprefix("v"),
        "ready": True,
        "reason": None,
        "capacity_source": "backend",
        "gpu": "operator_owned",
    }
    assert json.dumps(block)  # plain data only


def test_the_backend_block_names_why_it_is_not_ready() -> None:
    unpolled, _, _ = pool(polled=False)
    block = unpolled.backend_info()
    assert block["ready"] is False and block["reason"] == "not_polled"
    assert unpolled.signal_counters(2, 0).state == "starting"
    mismatch, transport, _ = pool()
    transport.routes["/v1/models"] = (200, models_body("x"))
    mismatch.backend.poll_once()
    block = mismatch.backend_info()
    assert block["reason"] == "backend_identity_mismatch"
    assert mismatch.signal_counters(2, 0).state == "starting"
    assert block["version_reported"] is None


# ---- the answer adapters ----


def test_the_llama_cpp_adapter_passes_every_answer_through_unchanged() -> None:
    adapter = LlamaCppAdapter()
    assert adapter.kind == "llama_cpp"
    for status, payload in (
        (200, b"[]"),
        (503, b'{"error":"busy"}'),
        (418, b"\x00\xff"),
        (200, b""),
    ):
        assert adapter.finish(status, payload) == (status, payload)


@pytest.mark.parametrize("kind", KINDS)
def test_an_attached_adapter_passes_a_200_object_that_echoes_the_alias(kind: str) -> None:
    payload = chat_reply(usage={"total_tokens": 3})
    adapter = AttachedAdapter(kind, ALIAS)  # type: ignore[arg-type]
    assert adapter.finish(200, payload) == (200, payload)


@pytest.mark.parametrize(
    ("status", "expected"),
    [
        (400, (502, "upstream_rejected")),
        (401, (502, "upstream_rejected")),
        (404, (502, "upstream_rejected")),
        (422, (502, "upstream_rejected")),
        (204, (502, "upstream_rejected")),
        (302, (502, "upstream_rejected")),
        (429, (503, "upstream_unavailable")),
        (500, (503, "upstream_unavailable")),
        (503, (503, "upstream_unavailable")),
        (599, (503, "upstream_unavailable")),
    ],
)
def test_a_backend_error_body_is_replaced_by_a_fixed_code_and_never_echoed(
    status: int, expected: tuple[int, str]
) -> None:
    secret = b"PROMPT-TEXT-AND-ARGUMENTS-api_key=sk-test"
    adapter = AttachedAdapter("vllm", ALIAS)
    with pytest.raises(BackendResponseRefusedError) as raised:
        adapter.finish(status, b'{"error":{"message":"' + secret + b'"}}')
    assert (raised.value.status, raised.value.code) == expected
    assert secret.decode() not in str(raised.value) and secret.decode() not in repr(raised.value)


@pytest.mark.parametrize(
    "payload",
    [b"", b"[]", b"null", b'"text"', b"{", b"\xff", b"nan", b'{"model": "qwen35-2b"', b"[" * 200],
)
def test_a_200_that_is_not_a_json_object_is_an_invalid_upstream_response(payload: bytes) -> None:
    with pytest.raises(BackendResponseRefusedError) as raised:
        AttachedAdapter("sglang", ALIAS).finish(200, payload)
    assert (raised.value.status, raised.value.code) == (502, "invalid_upstream_response")


@pytest.mark.parametrize(
    "payload",
    [
        b"{}",
        chat_reply("other-model"),
        chat_reply("QWEN35-2B"),
        chat_reply(ALIAS + " "),
        b'{"model": null}',
        b'{"model": ["qwen35-2b"]}',
        b'{"choices": []}',
    ],
)
def test_a_200_that_does_not_echo_the_alias_is_an_identity_mismatch(payload: bytes) -> None:
    with pytest.raises(BackendResponseRefusedError) as raised:
        AttachedAdapter("vllm", ALIAS).finish(200, payload)
    assert (raised.value.status, raised.value.code) == (502, "backend_identity_mismatch")


@given(
    st.integers(min_value=100, max_value=599),
    st.one_of(
        st.binary(max_size=40),
        st.builds(
            lambda model, extra: json.dumps({"model": model, "x": extra}).encode(),
            st.one_of(st.none(), st.text(max_size=12), st.integers()),
            st.text(max_size=8),
        ),
    ),
)
def test_property_an_answer_passes_only_as_a_200_object_echoing_the_alias(
    status: int, payload: bytes
) -> None:
    adapter = AttachedAdapter("vllm", ALIAS)
    try:
        passed = adapter.finish(status, payload)
    except BackendResponseRefusedError as refused:
        assert refused.status in (502, 503)
        assert refused.code in {
            "upstream_unavailable",
            "upstream_rejected",
            "invalid_upstream_response",
            "backend_identity_mismatch",
        }
        return
    assert passed == (status, payload) and status == 200
    decoded = json.loads(payload)
    assert isinstance(decoded, dict) and decoded["model"] == ALIAS
