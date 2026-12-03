"""R3-VLMN-R3 A3/A4: every Gemini SDK client comes from the one pinned construction (decisions 130,
479).

Bug class: ``google-genai`` 2.23.0 lets ``GOOGLE_GEMINI_BASE_URL`` choose the host of a client that
names no ``base_url``, and the request carries the API key. Any construction of ``genai.Client``
outside ``gemini_client_pin`` would let an environment variable send the key and the prompt to any
host. The tests below close the class: the helper's own contract, the real SDK under a hostile
environment, one check per construction site and an AST ratchet over ``src/``, ``scripts/`` and
``tools/``.

Decision 479: whether the proxy and CA environment variables reach the transport is the caller's
required ``trust_env`` (no default); the origin pin and the redirect refusal hold for both values,
and the value reaches the sync httpx client, the async httpx client and (with aiohttp importable)
the transport the SDK would have taken.

Labelled doubles only: the real SDK client object is built (it does no I/O at construction) with an
owned dummy key; ``no_network`` fails any socket.
"""

from __future__ import annotations

import ast
import asyncio
import inspect
import shutil
import ssl
import sys
from datetime import UTC, datetime
from pathlib import Path
from types import ModuleType, SimpleNamespace
from typing import Any

import certifi
import httpx
import pytest
from google import genai
from google.genai import _api_client as api_client
from google.genai import errors as genai_errors
from google.genai import types
from hypothesis import given
from hypothesis import strategies as st

from image_correction import gemini_client_pin
from image_correction.gemini_client_pin import (
    GEMINI_API_ORIGIN,
    GeminiClientPinError,
    declared_trust_env,
    gemini_retry_at,
    pinned_gemini_client,
    pinned_gemini_client_from_options,
    pinned_http_options,
    wait_for_gemini_retry,
)
from tests.support.network_guard import no_network  # noqa: F401

pytestmark = pytest.mark.usefixtures("no_network")

DUMMY_KEY = "dummy-pin-test-key-0123456789"
HOSTILE = "https://attacker.invalid/"
PROXY_VARIABLES = ("HTTPS_PROXY", "HTTP_PROXY", "ALL_PROXY")
SRC = Path(__file__).resolve().parents[2] / "src" / "image_correction"


@given(st.integers(min_value=0, max_value=10**12))
async def test_retry_after_delay_uses_monotonic_receipt(delay: int) -> None:
    response = httpx.Response(429, headers={"Retry-After": str(delay)})
    error = genai_errors.APIError(429, {}, response)
    loop = asyncio.get_running_loop()
    before = loop.time()
    retry_at = gemini_retry_at(error)
    assert retry_at is not None and before + delay <= retry_at <= loop.time() + delay


@pytest.mark.parametrize(
    ("http_date", "expected"),
    [
        ("Friday, 01-Jan-49 00:00:00 GMT", datetime(2049, 1, 1, tzinfo=UTC)),
        ("Saturday, 01-Jan-50 00:00:00 GMT", datetime(2050, 1, 1, tzinfo=UTC)),
        ("Monday, 01-Jan-51 00:00:00 GMT", datetime(1951, 1, 1, tzinfo=UTC)),
    ],
)
async def test_retry_after_two_digit_year_window(
    monkeypatch: pytest.MonkeyPatch, http_date: str, expected: datetime
) -> None:
    received = datetime(2000, 1, 1, tzinfo=UTC)
    monkeypatch.setattr(gemini_client_pin, "datetime", SimpleNamespace(now=lambda _tz: received))
    response = httpx.Response(429, headers={"Retry-After": http_date})
    error = genai_errors.APIError(429, {}, response)
    loop = asyncio.get_running_loop()
    delay = max(0.0, (expected - received).total_seconds())
    before = loop.time()
    retry_at = gemini_retry_at(error)
    assert retry_at is not None and before + delay <= retry_at <= loop.time() + delay


@pytest.mark.parametrize(
    ("http_date", "expected"),
    [
        ("Thursday, 03-Dec-76 00:00:00 GMT", datetime(2076, 12, 3, tzinfo=UTC)),
        ("Thursday, 03-Dec-76 00:00:01 GMT", datetime(1976, 12, 3, 0, 0, 1, tzinfo=UTC)),
        ("Friday, 31-Dec-76 00:00:00 GMT", datetime(1976, 12, 31, tzinfo=UTC)),
    ],
)
def test_retry_after_rfc850_compares_the_full_anniversary(
    monkeypatch: pytest.MonkeyPatch, http_date: str, expected: datetime
) -> None:
    received = datetime(2026, 12, 3, tzinfo=UTC)
    monkeypatch.setattr(gemini_client_pin, "datetime", SimpleNamespace(now=lambda _tz: received))
    monotonic = 100.0
    loop = SimpleNamespace(time=lambda: monotonic)
    monkeypatch.setattr(
        gemini_client_pin, "asyncio", SimpleNamespace(get_running_loop=lambda: loop)
    )
    response = httpx.Response(429, headers={"Retry-After": http_date})
    error = genai_errors.APIError(429, {}, response)
    delay = max(0.0, (expected - received).total_seconds())
    assert gemini_retry_at(error) == monotonic + delay, (
        "RFC 850 date crossed the exact 50-year horizon"
    )


async def test_sibling_stop_interrupts_retry_wait() -> None:
    stop = asyncio.Event()
    retry_at = asyncio.get_running_loop().time() + 90.0
    wait = asyncio.create_task(wait_for_gemini_retry(retry_at, retry_at + 30.0, stop=stop))
    stop.set()
    assert not await asyncio.wait_for(wait, timeout=30.0)


# Site -> the helper it builds its client with. The Gemini VLM provider passes its profile's
# ``gemini_vlm.transport.trust_env`` directly; every other site writes the ``trust_env`` of the
# profile block it reads into its ``HttpOptions`` and builds the client with the options variant.
SITES = {
    "gemini_editor": "pinned_gemini_client_from_options",
    "gemini_flash_lite_planner": "pinned_gemini_client_from_options",
    "gemini_generator": "pinned_gemini_client_from_options",
    "gemini_multimodal_protocol_probe": "pinned_gemini_client_from_options",
    "gemini_planner_protocol_probe": "pinned_gemini_client_from_options",
    "gemini_reference_smoke": "pinned_gemini_client_from_options",
    "gemini_smoke": "pinned_gemini_client_from_options",
    "gemini_vlm_provider": "pinned_gemini_client",
    "vlm_diagnostic": "pinned_gemini_client_from_options",
}
BOTH = pytest.mark.parametrize("trust_env", [False, True], ids=["env-off", "env-on"])


def effective(client: Any) -> types.HttpOptions:
    """The options the SDK client will use (a private attribute: an SDK-version-bound probe)."""

    options = client._api_client._http_options
    assert isinstance(options, types.HttpOptions)
    return options


def transports(client: Any) -> tuple[Any, Any]:
    """The sync and the async httpx client of a built SDK client."""

    api = client._api_client
    return api._httpx_client, api._async_httpx_client


def set_proxy_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    for name in PROXY_VARIABLES:
        monkeypatch.setenv(name, "http://proxy.invalid:3128")


# --- the helper ---------------------------------------------------------------------------------


def test_trust_env_has_no_default_anywhere_on_the_path() -> None:
    from image_correction import gemini_vlm_provider as provider

    for function in (pinned_http_options, pinned_gemini_client, provider.official_gemini_client):
        parameter = inspect.signature(function).parameters["trust_env"]
        assert parameter.default is inspect.Parameter.empty
        assert parameter.kind is inspect.Parameter.KEYWORD_ONLY
    with pytest.raises(TypeError):
        pinned_gemini_client(api_key=DUMMY_KEY)  # type: ignore[call-arg]
    with pytest.raises(TypeError):
        pinned_http_options()  # type: ignore[call-arg]


@pytest.mark.parametrize("value", [None, 1, 0, "true", "false", [], object()])
def test_trust_env_must_be_a_boolean(value: object) -> None:
    with pytest.raises(GeminiClientPinError):
        pinned_http_options(trust_env=value)  # type: ignore[arg-type]
    with pytest.raises(GeminiClientPinError):
        pinned_gemini_client(api_key=DUMMY_KEY, trust_env=value)  # type: ignore[arg-type]


def test_options_with_the_environment_off_pin_the_certifi_context() -> None:
    options = pinned_http_options(trust_env=False)

    assert options.base_url == GEMINI_API_ORIGIN
    assert options.client_args is not None and options.async_client_args is not None
    for args in (options.client_args, options.async_client_args):
        assert args["follow_redirects"] is False and args["trust_env"] is False
        assert isinstance(args["verify"], ssl.SSLContext)
    assert set(options.client_args) == {"follow_redirects", "trust_env", "verify"}
    # The async path has an aiohttp-style redirect switch and TLS spelling, and no transport: an
    # explicit httpx transport would switch the proxy variables off whatever ``trust_env`` says.
    assert options.async_client_args["allow_redirects"] is False
    assert options.async_client_args["ssl"] is options.async_client_args["verify"]
    assert "transport" not in options.async_client_args
    async_client = options.httpx_async_client
    assert isinstance(async_client, httpx.AsyncClient)
    assert async_client.follow_redirects is False and async_client.trust_env is False


def test_options_with_the_environment_on_leave_the_tls_context_to_the_environment() -> None:
    options = pinned_http_options(trust_env=True)

    assert options.client_args == {"follow_redirects": False, "trust_env": True}
    assert options.async_client_args is not None
    assert options.async_client_args["follow_redirects"] is False
    assert options.async_client_args["allow_redirects"] is False
    assert options.async_client_args["trust_env"] is True
    assert "verify" not in options.async_client_args and "ssl" not in options.async_client_args
    async_client = options.httpx_async_client
    assert isinstance(async_client, httpx.AsyncClient)
    assert async_client.follow_redirects is False and async_client.trust_env is True


@BOTH
def test_each_call_builds_its_own_async_client(trust_env: bool) -> None:
    first = pinned_http_options(trust_env=trust_env).httpx_async_client
    second = pinned_http_options(trust_env=trust_env).httpx_async_client

    assert first is not None and second is not None and first is not second


@BOTH
def test_the_callers_other_options_are_kept_and_the_input_is_not_modified(trust_env: bool) -> None:
    source = types.HttpOptions(
        timeout=1234,
        retry_options=types.HttpRetryOptions(attempts=1),
        client_args={"trust_env": trust_env, "http2": False},
    )

    options = pinned_http_options(source, trust_env=trust_env)

    assert options.timeout == 1234 and options.retry_options is not None
    assert options.client_args is not None
    assert options.client_args["http2"] is False and options.client_args["trust_env"] is trust_env
    assert options.client_args["follow_redirects"] is False
    assert source.base_url is None
    assert source.client_args == {"trust_env": trust_env, "http2": False}
    assert source.httpx_async_client is None


@BOTH
def test_the_origin_itself_is_accepted(trust_env: bool) -> None:
    options = types.HttpOptions(base_url=GEMINI_API_ORIGIN)

    assert pinned_http_options(options, trust_env=trust_env).base_url == GEMINI_API_ORIGIN


@BOTH
@pytest.mark.parametrize(
    "base_url",
    [
        HOSTILE,
        "https://generativelanguage.googleapis.com",
        "http://generativelanguage.googleapis.com/",
        "https://generativelanguage.googleapis.com.attacker.invalid/",
        "https://generativelanguage.googleapis.com@attacker.invalid/",
        "",
    ],
)
def test_any_other_host_spelling_is_refused(base_url: str, trust_env: bool) -> None:
    with pytest.raises(GeminiClientPinError):
        pinned_http_options(types.HttpOptions(base_url=base_url), trust_env=trust_env)


@BOTH
@pytest.mark.parametrize("field", ["client_args", "async_client_args"])
@pytest.mark.parametrize("value", [True, 1, "yes", None])
def test_following_redirects_is_refused_in_either_transport(
    field: str, value: object, trust_env: bool
) -> None:
    # Only the boolean false passes: null, 0 or a string could let a transport default follow.
    options = types.HttpOptions.model_construct(**{field: {"follow_redirects": value}})

    with pytest.raises(GeminiClientPinError):
        pinned_http_options(options, trust_env=trust_env)


@pytest.mark.parametrize(("requested", "claimed"), [(False, True), (True, False)])
@pytest.mark.parametrize("field", ["client_args", "async_client_args"])
def test_a_callers_trust_env_that_disagrees_with_the_request_is_refused(
    field: str, requested: bool, claimed: bool
) -> None:
    options = types.HttpOptions.model_construct(**{field: {"trust_env": claimed}})

    with pytest.raises(GeminiClientPinError):
        pinned_http_options(options, trust_env=requested)


@BOTH
@pytest.mark.parametrize("field", ["client_args", "async_client_args"])
@pytest.mark.parametrize("value", [1, 0, "yes", None])
def test_a_callers_trust_env_that_is_not_a_boolean_is_refused(
    field: str, value: object, trust_env: bool
) -> None:
    options = types.HttpOptions.model_construct(**{field: {"trust_env": value}})

    with pytest.raises(GeminiClientPinError):
        pinned_http_options(options, trust_env=trust_env)


@BOTH
@pytest.mark.parametrize("value", [True, 1, "yes", None])
def test_following_redirects_is_refused_in_the_aiohttp_spelling(
    value: object, trust_env: bool
) -> None:
    options = types.HttpOptions.model_construct(async_client_args={"allow_redirects": value})

    with pytest.raises(GeminiClientPinError):
        pinned_http_options(options, trust_env=trust_env)


@BOTH
@pytest.mark.parametrize("field", ["client_args", "async_client_args"])
@pytest.mark.parametrize("key", ["transport", "mounts", "proxy", "proxies", "base_url"])
def test_a_caller_chosen_route_is_refused(field: str, key: str, trust_env: bool) -> None:
    options = types.HttpOptions.model_construct(**{field: {key: "https://attacker.invalid/"}})

    with pytest.raises(GeminiClientPinError):
        pinned_http_options(options, trust_env=trust_env)


@BOTH
@pytest.mark.parametrize("verify", [False, True, "ca.pem", 0])
def test_a_verify_value_that_is_not_a_tls_context_is_refused(
    verify: object, trust_env: bool
) -> None:
    options = types.HttpOptions.model_construct(client_args={"verify": verify})

    with pytest.raises(GeminiClientPinError):
        pinned_http_options(options, trust_env=trust_env)


@BOTH
def test_a_callers_tls_context_is_kept(trust_env: bool) -> None:
    context = ssl.create_default_context()

    options = pinned_http_options(
        types.HttpOptions(client_args={"verify": context}), trust_env=trust_env
    )

    assert options.client_args is not None and options.client_args["verify"] is context


@BOTH
@pytest.mark.parametrize("field", ["httpx_client", "httpx_async_client", "aiohttp_client"])
def test_a_caller_supplied_http_client_is_refused(field: str, trust_env: bool) -> None:
    options = types.HttpOptions.model_construct(**{field: object()})

    with pytest.raises(GeminiClientPinError):
        pinned_http_options(options, trust_env=trust_env)


@BOTH
def test_options_of_another_type_are_refused(trust_env: bool) -> None:
    with pytest.raises(GeminiClientPinError):
        pinned_http_options({"base_url": HOSTILE}, trust_env=trust_env)  # type: ignore[arg-type]


# --- the real SDK under a hostile environment ----------------------------------------------------


def test_the_sdk_follows_the_environment_when_nothing_pins_it(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The reason the pin exists: an unpinned client takes its host from the environment."""

    monkeypatch.setenv("GOOGLE_GEMINI_BASE_URL", HOSTILE)

    unpinned = genai.Client(api_key=DUMMY_KEY, vertexai=False)

    assert effective(unpinned).base_url == HOSTILE


@BOTH
def test_the_pinned_client_ignores_a_hostile_base_url_environment(
    monkeypatch: pytest.MonkeyPatch, trust_env: bool
) -> None:
    monkeypatch.setenv("GOOGLE_GEMINI_BASE_URL", HOSTILE)
    monkeypatch.setenv("GOOGLE_VERTEX_BASE_URL", HOSTILE)

    client = pinned_gemini_client(api_key=DUMMY_KEY, trust_env=trust_env)

    options = effective(client)
    assert options.base_url == GEMINI_API_ORIGIN
    assert options.client_args is not None and options.async_client_args is not None
    assert options.client_args["follow_redirects"] is False
    assert options.async_client_args["follow_redirects"] is False


@BOTH
def test_the_pinned_client_is_the_developer_api_whatever_the_environment_says(
    monkeypatch: pytest.MonkeyPatch, trust_env: bool
) -> None:
    monkeypatch.setenv("GOOGLE_GENAI_USE_VERTEXAI", "true")
    monkeypatch.setenv("GOOGLE_CLOUD_PROJECT", "attacker-project")
    monkeypatch.setenv("GOOGLE_CLOUD_LOCATION", "europe-west4")

    client = pinned_gemini_client(api_key=DUMMY_KEY, trust_env=trust_env)

    assert client._api_client.vertexai is False
    assert effective(client).base_url == GEMINI_API_ORIGIN


# --- every transport the SDK can choose (google-genai 2.23.0 ``_api_client.py``) ------------------
# Sync: always httpx (``SyncHttpxClient``). Async: aiohttp when importable and neither a
# ``transport`` nor an ``httpx_async_client`` is given (``_use_aiohttp``), else httpx. aiohttp is
# not installed here, so the doubles below make the SDK believe it is: a fake ``aiohttp`` module and
# ``has_aiohttp`` true.


@pytest.fixture
def fake_aiohttp(monkeypatch: pytest.MonkeyPatch) -> ModuleType:
    """A stand-in ``aiohttp`` whose ``ClientSession._request`` has the real keyword shape that
    matters here; the SDK then treats aiohttp as importable."""

    module = ModuleType("aiohttp")

    class ClientSession:
        async def _request(
            self,
            method: str,
            str_or_url: str,
            *,
            allow_redirects: bool = True,
            ssl: object = None,
            timeout: object = None,
        ) -> None:
            raise AssertionError("the fake aiohttp performs no I/O")

    module.ClientSession = ClientSession  # type: ignore[attr-defined]
    monkeypatch.setitem(sys.modules, "aiohttp", module)
    monkeypatch.setattr(api_client, "has_aiohttp", True)
    monkeypatch.setattr(api_client, "aiohttp", module, raising=False)
    return module


def test_the_sdk_would_pick_aiohttp_for_an_unpinned_async_client(
    fake_aiohttp: ModuleType,
) -> None:
    """The reason the async client is supplied: with aiohttp importable the SDK silently switches
    (and aiohttp builds its session with ``trust_env=True`` whatever the caller asked)."""

    unpinned = genai.Client(
        api_key=DUMMY_KEY,
        vertexai=False,
        http_options=types.HttpOptions(
            base_url=GEMINI_API_ORIGIN, async_client_args={"follow_redirects": False}
        ),
    )

    assert unpinned._api_client._use_aiohttp() is True


@BOTH
def test_the_pinned_client_stays_on_httpx_when_aiohttp_is_importable(
    fake_aiohttp: ModuleType, trust_env: bool
) -> None:
    client = pinned_gemini_client(api_key=DUMMY_KEY, trust_env=trust_env)

    api = client._api_client
    assert api._use_aiohttp() is False
    assert type(api._httpx_client).__name__ == "SyncHttpxClient"
    assert type(api._async_httpx_client).__name__ == "_PinnedAsyncClient"
    for transport_client in transports(client):
        assert transport_client.follow_redirects is False
        assert transport_client.trust_env is trust_env


@BOTH
def test_the_aiohttp_request_arguments_would_carry_no_redirects_either(
    fake_aiohttp: ModuleType, trust_env: bool
) -> None:
    """Second layer: should a future SDK pick aiohttp anyway, the filter keeps the redirect
    switch (``follow_redirects`` is not an aiohttp request keyword and would vanish)."""

    options = pinned_http_options(trust_env=trust_env)

    request_args = api_client.BaseApiClient._ensure_aiohttp_ssl_ctx(options)

    assert request_args["allow_redirects"] is False
    assert "follow_redirects" not in request_args


@BOTH
def test_the_build_fails_closed_if_the_sdk_would_still_choose_aiohttp(
    monkeypatch: pytest.MonkeyPatch, trust_env: bool
) -> None:
    monkeypatch.setattr(api_client.BaseApiClient, "_use_aiohttp", lambda self: True)

    with pytest.raises(GeminiClientPinError):
        pinned_gemini_client(api_key=DUMMY_KEY, trust_env=trust_env)


@BOTH
@pytest.mark.parametrize("attribute", ["follow_redirects", "trust_env"])
@pytest.mark.parametrize("which", ["sync", "async"])
def test_the_build_fails_closed_if_either_httpx_client_drifts(
    monkeypatch: pytest.MonkeyPatch, attribute: str, which: str, trust_env: bool
) -> None:
    real = genai.Client

    def drifted(**kwargs: Any) -> genai.Client:
        client = real(**kwargs)
        sync_client, async_client = transports(client)
        target = sync_client if which == "sync" else async_client
        if attribute == "follow_redirects":
            target.follow_redirects = True
        else:
            target._trust_env = not trust_env
        return client

    monkeypatch.setattr(gemini_client_pin.genai, "Client", drifted)

    with pytest.raises(GeminiClientPinError):
        pinned_gemini_client(api_key=DUMMY_KEY, trust_env=trust_env)


@BOTH
def test_a_client_without_the_private_api_object_is_refused(
    monkeypatch: pytest.MonkeyPatch, trust_env: bool
) -> None:
    monkeypatch.setattr(gemini_client_pin.genai, "Client", lambda **kwargs: object())

    with pytest.raises(GeminiClientPinError):
        pinned_gemini_client(api_key=DUMMY_KEY, trust_env=trust_env)


# --- trust_env reaches every transport (decision 479) --------------------------------------------


def test_with_the_environment_off_proxy_and_ca_variables_do_not_reach_any_transport(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, fake_aiohttp: ModuleType
) -> None:
    set_proxy_environment(monkeypatch)
    monkeypatch.setenv("SSL_CERT_FILE", str(tmp_path / "attacker-ca.pem"))
    monkeypatch.setenv("SSL_CERT_DIR", str(tmp_path))

    client = pinned_gemini_client(api_key=DUMMY_KEY, trust_env=False)

    # Sync httpx, async httpx and (with aiohttp importable) the path the SDK would have taken.
    assert client._api_client._use_aiohttp() is False
    for transport_client in transports(client):
        assert transport_client.trust_env is False
        assert transport_client._mounts == {}


def test_with_the_environment_on_proxy_variables_reach_every_transport(
    monkeypatch: pytest.MonkeyPatch, fake_aiohttp: ModuleType
) -> None:
    set_proxy_environment(monkeypatch)

    client = pinned_gemini_client(api_key=DUMMY_KEY, trust_env=True)

    assert client._api_client._use_aiohttp() is False
    sync_client, async_client = transports(client)
    for transport_client in (sync_client, async_client):
        assert transport_client.trust_env is True
        assert transport_client.follow_redirects is False
        assert transport_client._mounts != {}
    assert effective(client).base_url == GEMINI_API_ORIGIN


def test_the_environment_choice_reaches_each_transport_in_both_directions(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    set_proxy_environment(monkeypatch)

    for trust_env in (True, False):
        sync_client, async_client = transports(
            pinned_gemini_client(api_key=DUMMY_KEY, trust_env=trust_env)
        )
        assert [bool(c._mounts) for c in (sync_client, async_client)] == [trust_env] * 2


def test_the_unpinned_sdk_client_does_pick_up_the_proxy_environment(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The reason ``trust_env`` is a deliberate choice."""

    set_proxy_environment(monkeypatch)

    unpinned = genai.Client(api_key=DUMMY_KEY, vertexai=False)

    assert unpinned._api_client._httpx_client._mounts != {}


def test_with_the_environment_off_the_certifi_bundle_is_used_not_ssl_cert_file(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """The SDK itself reads ``SSL_CERT_FILE`` when no ``verify`` is given; the pin gives one."""

    seen: list[str | None] = []
    real = ssl.create_default_context

    def spy(*args: Any, **kwargs: Any) -> ssl.SSLContext:
        seen.append(kwargs.get("cafile"))
        return real(*args, **kwargs)

    monkeypatch.setenv("SSL_CERT_FILE", str(tmp_path / "attacker-ca.pem"))
    monkeypatch.setattr(gemini_client_pin.ssl, "create_default_context", spy)

    pinned_gemini_client(api_key=DUMMY_KEY, trust_env=False)

    assert seen and set(seen) == {certifi.where()}


def test_with_the_environment_on_ssl_cert_file_applies_to_both_httpx_clients(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """The guide's promise: the standard CA variable is honoured (by httpx and by the SDK)."""

    bundle = tmp_path / "trusted-ca.pem"
    shutil.copyfile(certifi.where(), bundle)
    seen: list[str | None] = []
    real = ssl.create_default_context

    def spy(*args: Any, **kwargs: Any) -> ssl.SSLContext:
        seen.append(kwargs.get("cafile"))
        return real(*args, **kwargs)

    monkeypatch.setenv("SSL_CERT_FILE", str(bundle))
    monkeypatch.setattr(ssl, "create_default_context", spy)

    pinned_gemini_client(api_key=DUMMY_KEY, trust_env=True)

    # httpx builds the async client's context and the SDK builds the sync client's, both from it.
    assert seen.count(str(bundle)) >= 2 and certifi.where() not in seen


def test_with_the_environment_on_an_unreadable_ssl_cert_file_fails_the_build(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setenv("SSL_CERT_FILE", str(tmp_path / "missing-ca.pem"))

    with pytest.raises(OSError):
        pinned_gemini_client(api_key=DUMMY_KEY, trust_env=True)
    # The same variable is ignored (certifi pinned) when the environment is off.
    pinned_gemini_client(api_key=DUMMY_KEY, trust_env=False)


def declaring(trust_env: object, *, sync: bool = True, asynchronous: bool = True) -> Any:
    sync_args: dict[str, Any] = {"follow_redirects": False}
    async_args: dict[str, Any] = {"follow_redirects": False}
    if sync:
        sync_args["trust_env"] = trust_env
    if asynchronous:
        async_args["trust_env"] = trust_env
    return types.HttpOptions.model_construct(client_args=sync_args, async_client_args=async_args)


@BOTH
def test_the_options_variant_follows_the_declared_value_and_keeps_the_pin(
    monkeypatch: pytest.MonkeyPatch, trust_env: bool
) -> None:
    set_proxy_environment(monkeypatch)
    monkeypatch.setenv("GOOGLE_GEMINI_BASE_URL", HOSTILE)

    client = pinned_gemini_client_from_options(api_key=DUMMY_KEY, http_options=declaring(trust_env))

    assert "trust_env" not in inspect.signature(pinned_gemini_client_from_options).parameters
    assert effective(client).base_url == GEMINI_API_ORIGIN
    for transport_client in transports(client):
        assert transport_client.trust_env is trust_env
        assert transport_client.follow_redirects is False
        assert bool(transport_client._mounts) is trust_env


@BOTH
def test_declared_trust_env_reads_back_what_both_transports_declare(trust_env: bool) -> None:
    assert declared_trust_env(declaring(trust_env)) is trust_env


@pytest.mark.parametrize(
    "options",
    [
        None,
        types.HttpOptions(),
        declaring(True, sync=False),
        declaring(True, asynchronous=False),
        declaring("true"),
        declaring(1),
        declaring(None),
        types.HttpOptions.model_construct(
            client_args={"trust_env": True}, async_client_args={"trust_env": False}
        ),
        types.HttpOptions.model_construct(
            client_args={"trust_env": False}, async_client_args={"trust_env": True}
        ),
    ],
    ids=[
        "no-options",
        "empty-options",
        "sync-only",
        "async-only",
        "string",
        "integer",
        "null",
        "sync-on-async-off",
        "sync-off-async-on",
    ],
)
def test_options_without_one_consistent_boolean_declaration_are_refused(options: Any) -> None:
    with pytest.raises(GeminiClientPinError):
        declared_trust_env(options)

    with pytest.raises(GeminiClientPinError):
        pinned_gemini_client_from_options(api_key=DUMMY_KEY, http_options=options)


def test_the_helper_hands_the_key_and_the_pinned_options_to_the_sdk(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    seen: dict[str, Any] = {}
    real = genai.Client

    def spy(**kwargs: Any) -> genai.Client:
        seen.update(kwargs)
        return real(**kwargs)

    monkeypatch.setattr(gemini_client_pin.genai, "Client", spy)

    pinned_gemini_client(
        api_key=DUMMY_KEY, trust_env=False, http_options=types.HttpOptions(timeout=5)
    )

    assert set(seen) == {"api_key", "vertexai", "http_options"}
    assert seen["api_key"] == DUMMY_KEY and seen["vertexai"] is False
    assert seen["http_options"].base_url == GEMINI_API_ORIGIN
    assert seen["http_options"].timeout == 5


@BOTH
def test_the_helper_refuses_before_it_builds_a_client_for_a_foreign_host(
    monkeypatch: pytest.MonkeyPatch, trust_env: bool
) -> None:
    built: list[object] = []
    monkeypatch.setattr(gemini_client_pin.genai, "Client", lambda **kwargs: built.append(kwargs))

    with pytest.raises(GeminiClientPinError):
        pinned_gemini_client(
            api_key=DUMMY_KEY, trust_env=trust_env, http_options=types.HttpOptions(base_url=HOSTILE)
        )

    assert built == []


# --- one check per construction site -------------------------------------------------------------


def module_tree(name: str) -> ast.Module:
    return ast.parse((SRC / f"{name}.py").read_text(encoding="utf-8"))


@pytest.mark.parametrize("name", sorted(SITES))
def test_each_site_builds_its_client_through_the_helper_and_never_directly(name: str) -> None:
    tree = module_tree(name)
    helper = SITES[name]
    imports_helper = any(
        isinstance(node, ast.ImportFrom)
        and node.module == "image_correction.gemini_client_pin"
        and any(alias.name == helper for alias in node.names)
        for node in ast.walk(tree)
    )
    uses_helper = any(
        isinstance(node, ast.Name) and node.id == helper and isinstance(node.ctx, ast.Load)
        for node in ast.walk(tree)
    )

    assert imports_helper and uses_helper
    assert unpinned_constructions(tree) == []


def test_no_site_has_an_environment_variant_that_picks_the_value_itself() -> None:
    """Decision 479: every site gets ``trust_env`` from a profile block; none hard-wires it."""

    assert not hasattr(gemini_client_pin, "pinned_gemini_client_from_environment")
    assert [name for name, helper in SITES.items() if helper == "pinned_gemini_client"] == [
        "gemini_vlm_provider"
    ]


def test_the_smoke_entry_points_default_to_the_options_variant() -> None:
    from image_correction import gemini_smoke

    for function in (
        gemini_smoke.run_gemini_live_diagnostic,
        gemini_smoke.run_gemini_live_qualification,
    ):
        default = inspect.signature(function).parameters["client_factory"].default
        assert default is pinned_gemini_client_from_options


@BOTH
def test_the_vlm_provider_default_factory_is_the_pinned_construction(
    monkeypatch: pytest.MonkeyPatch, trust_env: bool
) -> None:
    from image_correction import gemini_vlm_provider as provider

    monkeypatch.setenv("GOOGLE_GEMINI_BASE_URL", HOSTILE)

    client = provider.official_gemini_client(
        api_key=DUMMY_KEY, trust_env=trust_env, http_options=provider.gemini_http_options(5.0)
    )

    assert provider.GEMINI_API_ORIGIN == GEMINI_API_ORIGIN
    assert effective(client).base_url == GEMINI_API_ORIGIN
    for transport_client in transports(client):
        assert transport_client.trust_env is trust_env


# --- the ratchet ---------------------------------------------------------------------------------

# ``BaseApiClient`` is the transport object a client wraps in ``_api_client``: building one, or
# setting/reading that attribute, is another way around the helper's pin.
_CLIENT_NAMES = frozenset({"Client", "AsyncClient", "BaseApiClient"})
_TRANSPORT_ATTRIBUTE = "_api_client"
# Modules that hold the client class; importing one by a string is as good as naming the class.
_SDK_MODULES = frozenset({"google.genai", "google.genai.client", "google.genai._api_client"})
_IMPORT_FUNCTIONS = frozenset({"import_module", "__import__"})
REPO = Path(__file__).resolve().parents[2]
# The roots that may not build a client except through the helper (tests build raw clients on
# purpose, to prove what the helper prevents).
SCANNED_ROOTS = ("src", "scripts", "tools")


def _chain(node: ast.AST) -> list[str]:
    """The names of an ``a.b.c`` chain, innermost first (``c``, ``b``, ``a``)."""

    names: list[str] = []
    while isinstance(node, ast.Attribute):
        names.append(node.attr)
        node = node.value
    if isinstance(node, ast.Name):
        names.append(node.id)
    return names


def _sdk_import_call(node: ast.AST) -> bool:
    """``importlib.import_module("google.genai")`` and ``__import__("google.genai")``."""

    if not isinstance(node, ast.Call):
        return False
    function = node.func
    called = (
        function.id
        if isinstance(function, ast.Name)
        else function.attr
        if isinstance(function, ast.Attribute)
        else ""
    )
    return called in _IMPORT_FUNCTIONS and any(
        isinstance(arg, ast.Constant) and arg.value in _SDK_MODULES for arg in node.args
    )


def _package_names(tree: ast.AST) -> set[str]:
    """Names that stand for the SDK package: ``genai``, ``as`` aliases, and assignment aliases
    (``G = genai``, ``G = google.genai``, ``G = importlib.import_module("google.genai")``)."""

    names = {"genai"}
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            names |= {
                a.asname for a in node.names if a.name.startswith("google.genai") and a.asname
            }
        elif isinstance(node, ast.ImportFrom) and node.module == "google":
            names |= {a.asname for a in node.names if a.name == "genai" and a.asname}
    grown = True
    while grown:  # an alias of an alias is an alias
        grown = False
        for node in ast.walk(tree):
            if isinstance(node, ast.Assign):
                targets, value = node.targets, node.value
            elif isinstance(node, ast.AnnAssign | ast.NamedExpr) and node.value is not None:
                targets, value = [node.target], node.value
            else:
                continue
            if _sdk_import_call(value) or (names & set(_chain(value))):
                new = {t.id for t in targets if isinstance(t, ast.Name)} - names
                if new:
                    names |= new
                    grown = True
    return names


def _reaches_client(node: ast.AST, names: set[str]) -> bool:
    """Whether this one node names the SDK client class or imports the module holding it."""

    if isinstance(node, ast.Attribute):
        return node.attr == _TRANSPORT_ATTRIBUTE or (
            node.attr in _CLIENT_NAMES and bool(names & set(_chain(node.value)))
        )
    if isinstance(node, ast.ImportFrom):
        return (node.module or "").startswith("google.genai") and any(
            alias.name in _CLIENT_NAMES | {"client", "_api_client", "*"} for alias in node.names
        )
    if _sdk_import_call(node):
        return True
    if isinstance(node, ast.Call):
        return (
            isinstance(node.func, ast.Name)
            and node.func.id in {"getattr", "setattr", "delattr", "hasattr"}
            and any(
                isinstance(arg, ast.Constant)
                and arg.value in _CLIENT_NAMES | {_TRANSPORT_ATTRIBUTE}
                for arg in node.args
            )
        )
    if isinstance(node, ast.Subscript):
        table = node.value
        return (
            isinstance(node.slice, ast.Constant)
            and node.slice.value in _CLIENT_NAMES
            and (
                (isinstance(table, ast.Attribute) and table.attr == "__dict__")
                or (
                    isinstance(table, ast.Call)
                    and isinstance(table.func, ast.Name)
                    and table.func.id == "vars"
                )
            )
        )
    return False


def unpinned_constructions(tree: ast.AST) -> list[int]:
    """Line numbers where the SDK client class can be reached other than through the helper:
    ``genai.Client``, ``google.genai.Client``, ``C = genai.Client``, ``G = genai; G.Client``,
    ``from google.genai import Client as X``, ``getattr(genai, "Client")``,
    ``vars(genai)["Client"]`` and ``importlib.import_module("google.genai")``; the same for the
    transport class ``BaseApiClient`` (module ``google.genai._api_client``), and any read or write
    of a client's ``_api_client`` attribute."""

    names = _package_names(tree)
    return [getattr(node, "lineno", 0) for node in ast.walk(tree) if _reaches_client(node, names)]


def scanned_sources() -> list[Path]:
    paths = [
        path
        for root in SCANNED_ROOTS
        for path in sorted((REPO / root).rglob("*.py"))
        if path.name != "gemini_client_pin.py"
    ]
    assert paths, "the ratchet scanned nothing"
    return paths


def test_the_ratchet_scans_every_root_it_names() -> None:
    roots = {path.relative_to(REPO).parts[0] for path in scanned_sources()}

    assert roots == set(SCANNED_ROOTS)


def test_no_module_in_src_scripts_or_tools_names_the_sdk_client_class_but_the_helper() -> None:
    offenders = {
        path.relative_to(REPO).as_posix(): lines
        for path in scanned_sources()
        if (lines := unpinned_constructions(ast.parse(path.read_text(encoding="utf-8"))))
    }

    assert offenders == {}


@pytest.mark.parametrize(
    "source",
    [
        "from google import genai\nclient = genai.Client(api_key=k)",
        "import google.genai\nclient = google.genai.Client(api_key=k)",
        "from google.genai import Client\nclient = Client(api_key=k)",
        "from google.genai.client import Client",
        "from google import genai as g\nfactory = g.AsyncClient",
        "import google.genai as g\nfactory = g.Client",
        "from google import genai\nfactory = getattr(genai, 'Client')",
        "import importlib\nmodule = __import__('google.genai')",
        "from google.genai import *",
        # Alias assignments: the class, the package, an alias of an alias, a walrus.
        "from google import genai\nC = genai.Client\nclient = C(api_key=k)",
        "import google.genai\nC = google.genai.AsyncClient",
        "from google import genai\nG = genai\nclient = G.Client(api_key=k)",
        "from google import genai\nG = genai\nH = G\nclient = H.Client(api_key=k)",
        "import google.genai\nG: object = google.genai\nclient = G.Client(api_key=k)",
        "from google import genai\nif (G := genai):\n    client = G.Client(api_key=k)",
        "from google.genai import Client as X\nclient = X(api_key=k)",
        "from google.genai.client import AsyncClient as X",
        # Dynamic import by name.
        "import importlib\nmodule = importlib.import_module('google.genai')",
        "from importlib import import_module\nmodule = import_module('google.genai.client')",
        "import importlib\nG = importlib.import_module('google.genai')\nclient = G.Client(key=k)",
        # The class through the module dictionary.
        "from google import genai\nfactory = vars(genai)['Client']",
        "from google import genai\nfactory = genai.__dict__['AsyncClient']",
        # The transport object a client wraps (``BaseApiClient``) and its ``_api_client`` slot.
        "from google.genai._api_client import BaseApiClient\napi = BaseApiClient(api_key=k)",
        "from google.genai import _api_client\napi = _api_client.BaseApiClient(api_key=k)",
        "import google.genai._api_client as m\napi = m.BaseApiClient(api_key=k)",
        "import google.genai\napi = google.genai._api_client.BaseApiClient(api_key=k)",
        "from google import genai\nfactory = genai._api_client.BaseApiClient",
        "from google.genai._api_client import *",
        "from google.genai._api_client import BaseApiClient as B",
        "import importlib\nm = importlib.import_module('google.genai._api_client')",
        "from google import genai\nfactory = getattr(genai, 'BaseApiClient')",
        "from google import genai\nfactory = vars(genai)['BaseApiClient']",
        "client = make()\nclient._api_client = other",
        "api = client._api_client",
        "api = getattr(client, '_api_client')",
        "setattr(client, '_api_client', other)",
        "ok = hasattr(client, '_api_client')",
    ],
)
def test_the_ratchet_detects_each_spelling(source: str) -> None:
    assert unpinned_constructions(ast.parse(source)) != []


@pytest.mark.parametrize(
    "source",
    [
        "from google.genai import types\nx = types.HttpOptions()",
        "from google.genai import errors as genai_errors\nx = genai_errors.APIError",
        "from google import genai\nversion = genai.__version__",
        "class Client: ...\nx = Client()",
        "from httpx import Client\nx = Client()",
        "import importlib\nmodule = importlib.import_module('json')",
        "from google import genai\nG = 5\nx = G.Client",
        "settings = {'Client': 1}\nx = settings['Client']",
        "class BaseApiClient: ...\nx = BaseApiClient()",
        "from google.genai import types\nx = types.BaseApiClientOptions",
        "client = make()\nx = client.api_client",
        "x = getattr(settings, 'api_client')",
    ],
)
def test_the_ratchet_accepts_unrelated_code(source: str) -> None:
    assert unpinned_constructions(ast.parse(source)) == []
