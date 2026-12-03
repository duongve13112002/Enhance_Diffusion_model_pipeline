"""The one place a Gemini SDK client is built (decisions 130, 454, 456, 479).

``google-genai`` 2.23.0 lets ``GOOGLE_GEMINI_BASE_URL`` choose the host of a client that names no
``base_url``, and the request carries the API key in a header: an environment variable could send
the key and the prompt to any host. Every client of this project therefore comes from
``pinned_gemini_client``, which names the Google origin and the Gemini Developer API explicitly,
refuses a caller-supplied host, proxy, transport or HTTP client and turns redirects off. A test
scans ``src/``, ``scripts/`` and ``tools/`` and fails on any other way to reach ``genai.Client``.

Whether the standard proxy and CA variables (``HTTPS_PROXY``, ``SSL_CERT_FILE``, ...) reach the
transport is the caller's required ``trust_env`` argument, never a default (decision 479). False
keeps the environment out and pins the certifi CA bundle; true lets httpx read the variables (a
proxy and a custom CA can then see the traffic). The origin pin and the redirect refusal apply
either way. The value is a profile field of every Gemini block (``gemini_vlm.transport``,
``editor.gemini``, ``requirement_planner.gemini_fallback``, ``vlm_diagnostic``, a ``gemini``
generator entry); the sites other than the VLM provider write it into ``client_args`` and
``async_client_args`` of their ``HttpOptions`` and ``pinned_gemini_client_from_options`` reads it
back, refusing a missing, non-boolean or disagreeing declaration.

Transports (SDK source ``_api_client.py``, 2.23.0): the sync path is always httpx; the async path
is aiohttp when ``aiohttp`` is importable and neither ``async_client_args['transport']`` nor
``httpx_async_client`` is given (``_use_aiohttp``). aiohttp drops ``follow_redirects`` and builds
its session with ``trust_env=True``, so the async path is forced onto httpx with an
``httpx.AsyncClient`` built here (an explicit httpx ``transport`` would switch the environment
proxies off, so none is used); ``allow_redirects=False`` is also written for any aiohttp
request-argument filter. After construction the built client is inspected; a client whose
transport cannot be proven fails closed.
"""

from __future__ import annotations

import asyncio
import re
import ssl
from calendar import monthrange
from datetime import UTC, datetime
from email.utils import parsedate_to_datetime
from typing import Any, Final

import certifi
import httpx
from google import genai
from google.genai import types

# Protocol-bound: the Gemini Developer API origin (the SDK's own default host, written out so the
# environment cannot replace it).
GEMINI_API_ORIGIN: Final = "https://generativelanguage.googleapis.com/"

# Keys that choose where a request goes or which transport carries it; the pin owns all of them.
_ROUTE_KEYS: Final = frozenset({"transport", "mounts", "proxy", "proxies", "base_url"})

# Protocol-bound: allow one bounded HTTP field and the RFC 9110 HTTP-date forms.
_RETRY_AFTER_MAX_CHARS = 128
_RFC850_FUTURE_YEARS = 50
_HTTP_DAY = r"(?:Mon|Tue|Wed|Thu|Fri|Sat|Sun)"
_HTTP_LONG_DAY = r"(?:Monday|Tuesday|Wednesday|Thursday|Friday|Saturday|Sunday)"
_HTTP_TIME = r"[0-9]{2}:[0-9]{2}:[0-9]{2}"
_HTTP_DATE = re.compile(
    rf"(?:{_HTTP_DAY}, [0-9]{{2}} [A-Z][a-z]{{2}} [0-9]{{4}} {_HTTP_TIME} GMT"
    rf"|{_HTTP_LONG_DAY}, [0-9]{{2}}-[A-Z][a-z]{{2}}-[0-9]{{2}} {_HTTP_TIME} GMT"
    rf"|{_HTTP_DAY} [A-Z][a-z]{{2}} (?: [0-9]|[0-9]{{2}}) {_HTTP_TIME} [0-9]{{4}})"
)


def gemini_retry_at(error: object) -> float | None:
    """Read one Retry-After header on a caller-classified explicit rate limit."""

    response = getattr(error, "response", None)
    if not isinstance(response, httpx.Response) or response.status_code != 429:
        return None
    headers = response.headers.get_list("retry-after")
    if len(headers) != 1 or len(headers[0]) > _RETRY_AFTER_MAX_CHARS:
        return None
    value = headers[0].strip(" \t")
    now = asyncio.get_running_loop().time()
    if value.isascii() and value.isdecimal():
        return now + int(value)
    if not _HTTP_DATE.fullmatch(value):
        return None
    wall = datetime.now(UTC)
    try:
        date = parsedate_to_datetime(value)
        if "-" in value:
            # RFC 9110 rolls dates more than 50 years ahead back by a century.
            year = wall.year + (date.year - wall.year) % 100
            horizon_year = wall.year + _RFC850_FUTURE_YEARS
            horizon_day = min(wall.day, monthrange(horizon_year, wall.month)[1])
            if (year, date.month, date.day, date.time()) > (
                horizon_year,
                wall.month,
                horizon_day,
                wall.time(),
            ):
                year -= 100
            date = date.replace(year=year)
        return now + max(0.0, (date.replace(tzinfo=UTC) - wall).total_seconds())
    except (TypeError, ValueError, OverflowError):
        return None


async def wait_for_gemini_retry(
    retry_at: float | None, deadline: float, *, stop: asyncio.Event | None = None
) -> bool:
    """Wait after attempt cleanup, then admit a claim only while work can still start."""

    task = asyncio.current_task()
    if task is not None and task.cancelling():
        raise asyncio.CancelledError
    if retry_at is None or retry_at >= deadline:
        return False
    loop = asyncio.get_running_loop()
    while (delay := retry_at - loop.time()) > 0:
        if stop is None:
            await asyncio.sleep(delay)
        else:
            try:
                async with asyncio.timeout_at(retry_at):
                    await stop.wait()
                return False
            except TimeoutError:
                pass
    return loop.time() < deadline and (stop is None or not stop.is_set())


class GeminiClientPinError(ValueError):
    """The requested client would leave the pinned origin, follow a redirect or take its
    transport policy from somewhere other than the caller's ``trust_env``."""


class _PinnedAsyncClient(httpx.AsyncClient):
    """The async httpx client of the pin; like the SDK's own, it closes itself when collected
    (the SDK leaves a client it was handed to its owner)."""

    def __del__(self) -> None:
        try:
            if self.is_closed:
                return
            asyncio.get_running_loop().create_task(self.aclose())
        except Exception:  # collection time: no loop, or the client is half built
            pass


def pinned_http_options(
    options: types.HttpOptions | None = None, *, trust_env: bool
) -> types.HttpOptions:
    """``options`` with the origin pinned, redirects off and the transport fixed; any other host,
    proxy, transport or HTTP client is refused.

    ``trust_env`` is the caller's choice (profile value ``gemini_vlm.transport.trust_env``): it
    reaches the sync httpx client, the async httpx client built here and, for the websocket
    spelling, the SDK. The caller's own HTTP client objects are refused: they would carry their own
    redirect and host policy, which this module cannot vouch for.
    """

    if not isinstance(trust_env, bool):
        raise GeminiClientPinError("trust_env must be a boolean")
    source = options if options is not None else types.HttpOptions()
    if not isinstance(source, types.HttpOptions):
        raise GeminiClientPinError("the client needs SDK HttpOptions")
    if source.base_url not in (None, GEMINI_API_ORIGIN):
        raise GeminiClientPinError("the client names a host other than the Gemini API origin")
    if (
        source.httpx_client is not None
        or source.httpx_async_client is not None
        or source.aiohttp_client is not None
    ):
        raise GeminiClientPinError("the client brings its own HTTP client")
    client_args = _pinned_args(source.client_args, trust_env)
    async_client_args = _pinned_args(source.async_client_args, trust_env)
    async_client_args["allow_redirects"] = _only_false(async_client_args, "allow_redirects")
    if not trust_env:
        # ``ssl`` is the aiohttp/websocket spelling of ``verify``; without it the SDK builds a
        # context from ``SSL_CERT_FILE`` even for the websocket path this project never opens.
        async_client_args["ssl"] = async_client_args["verify"]
    return source.model_copy(
        update={
            "base_url": GEMINI_API_ORIGIN,
            "client_args": client_args,
            "async_client_args": async_client_args,
            "httpx_async_client": _PinnedAsyncClient(**_async_client_kwargs(async_client_args)),
        }
    )


def _async_client_kwargs(async_client_args: dict[str, Any]) -> dict[str, Any]:
    """The httpx keyword arguments of ``async_client_args`` (the aiohttp-only keys dropped). Like
    the SDK's own client, no client-wide timeout: each request carries its own deadline."""

    kwargs = {k: v for k, v in async_client_args.items() if k not in {"allow_redirects", "ssl"}}
    kwargs.setdefault("timeout", None)
    return kwargs


def _only_false(args: dict[str, Any], key: str) -> bool:
    """False when ``key`` is absent or the boolean false; any other value is refused."""

    if args.get(key, False) is not False:
        raise GeminiClientPinError(f"the client sets {key} to something other than false")
    return False


def _pinned_args(args: dict[str, Any] | None, trust_env: bool) -> dict[str, Any]:
    """The transport arguments with redirects off and the environment policy of ``trust_env``.

    False keeps ``HTTP(S)_PROXY`` out and gives one explicit certifi context, which also keeps
    ``SSL_CERT_FILE``/``SSL_CERT_DIR`` out (the SDK reads them itself when no ``verify`` is given).
    True leaves the proxy variables and the CA variables to httpx.
    """

    merged = dict(args or {})
    if _ROUTE_KEYS & merged.keys():
        raise GeminiClientPinError("the client sets a host, proxy or transport of its own")
    if merged.get("follow_redirects", False) is not False:
        raise GeminiClientPinError("the client asks to follow redirects")
    if merged.get("trust_env", trust_env) is not trust_env:
        raise GeminiClientPinError("the client sets trust_env against the requested policy")
    merged["follow_redirects"] = False
    merged["trust_env"] = trust_env
    if trust_env:
        if merged.get("verify") is not None and not isinstance(merged["verify"], ssl.SSLContext):
            raise GeminiClientPinError("the client sets TLS verification to a non-context")
        return merged
    context = merged.get("verify")
    if context is None:
        context = ssl.create_default_context(cafile=certifi.where())
    elif not isinstance(context, ssl.SSLContext):
        raise GeminiClientPinError("the client sets TLS verification to something but a context")
    merged["verify"] = context
    return merged


def _prove_pinned(client: genai.Client, trust_env: bool) -> None:
    """Fail closed unless the built client uses httpx on both paths with redirects off and the
    requested environment policy (a private-attribute probe, bound to the pinned SDK revision)."""

    api = getattr(client, "_api_client", None)
    try:
        proven = (
            api is not None
            and api._use_aiohttp() is False
            and api._httpx_client.follow_redirects is False
            and api._httpx_client.trust_env is trust_env
            and api._async_httpx_client.follow_redirects is False
            and api._async_httpx_client.trust_env is trust_env
        )
    except AttributeError:
        proven = False
    if not proven:
        raise GeminiClientPinError("the built client's transport could not be proven pinned")


def pinned_gemini_client(
    *, api_key: str, trust_env: bool, http_options: types.HttpOptions | None = None
) -> genai.Client:
    """The SDK client of the Gemini Developer API: the key is the one credential argument, the
    API is chosen explicitly (never from the ``GOOGLE_GENAI_USE_*`` environment) and the origin,
    redirect policy and transport are pinned (``pinned_http_options``, proven after the build).
    ``trust_env`` has no default: the caller states whether the proxy and CA variables apply."""

    client = genai.Client(
        api_key=api_key,
        vertexai=False,
        http_options=pinned_http_options(http_options, trust_env=trust_env),
    )
    _prove_pinned(client, trust_env)
    return client


def declared_trust_env(options: types.HttpOptions | None) -> bool:
    """The profile's ``trust_env`` as a site declared it in both ``client_args`` and
    ``async_client_args``; absent, non-boolean or disagreeing values are refused (no default)."""

    sync_value = ((options.client_args if options is not None else None) or {}).get("trust_env")
    async_value = ((options.async_client_args if options is not None else None) or {}).get(
        "trust_env"
    )
    if not isinstance(sync_value, bool) or not isinstance(async_value, bool):
        raise GeminiClientPinError("the client does not declare trust_env in both transports")
    if sync_value is not async_value:
        raise GeminiClientPinError("the client declares different trust_env values per transport")
    return sync_value


def pinned_gemini_client_from_options(
    *, api_key: str, http_options: types.HttpOptions
) -> genai.Client:
    """``pinned_gemini_client`` for the sites that already hand their ``HttpOptions`` to a client
    factory (planner, editor, generator, smokes, probes, the diagnostic arm): each site writes its
    profile block's ``trust_env`` into ``client_args`` and ``async_client_args``, and this reads it
    back. There is no default: options without the declaration are refused (decision 479)."""

    return pinned_gemini_client(
        api_key=api_key, trust_env=declared_trust_env(http_options), http_options=http_options
    )


__all__ = [
    "GEMINI_API_ORIGIN",
    "GeminiClientPinError",
    "declared_trust_env",
    "gemini_retry_at",
    "pinned_gemini_client",
    "pinned_gemini_client_from_options",
    "pinned_http_options",
    "wait_for_gemini_retry",
]
