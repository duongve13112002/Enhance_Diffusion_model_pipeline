"""The one place a Gemini SDK client is built (decisions 130, 454, 456).

``google-genai`` 2.23.0 lets ``GOOGLE_GEMINI_BASE_URL`` choose the host of a client that names no
``base_url``, and the request carries the API key in a header: an environment variable could send
the key and the prompt to any host. Every client of this project therefore comes from
``pinned_gemini_client``, which names the Google origin and the Gemini Developer API explicitly,
refuses a caller-supplied host or HTTP client, and turns redirects off. A test scans ``src/`` and
fails on any other construction of ``genai.Client``.
"""

from __future__ import annotations

from typing import Final

from google import genai
from google.genai import types

# Protocol-bound: the Gemini Developer API origin (the SDK's own default host, written out so the
# environment cannot replace it).
GEMINI_API_ORIGIN: Final = "https://generativelanguage.googleapis.com/"


class GeminiClientPinError(ValueError):
    """The requested client would leave the pinned origin or follow a redirect."""


def pinned_http_options(options: types.HttpOptions | None = None) -> types.HttpOptions:
    """``options`` with the origin pinned and redirects off; any other host is refused.

    The caller's own HTTP client objects are refused too: they would carry their own redirect and
    host policy, which this module cannot vouch for.
    """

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
    client_args = _no_redirects(source.client_args)
    async_client_args = _no_redirects(source.async_client_args)
    return source.model_copy(
        update={
            "base_url": GEMINI_API_ORIGIN,
            "client_args": client_args,
            "async_client_args": async_client_args,
        }
    )


def _no_redirects(args: dict[str, object] | None) -> dict[str, object]:
    """The transport arguments with ``follow_redirects`` false; a true value is refused."""

    merged = dict(args or {})
    if merged.get("follow_redirects", False) is not False:
        raise GeminiClientPinError("the client asks to follow redirects")
    merged["follow_redirects"] = False
    return merged


def pinned_gemini_client(
    *, api_key: str, http_options: types.HttpOptions | None = None
) -> genai.Client:
    """The SDK client of the Gemini Developer API: the key is the one credential argument, the
    API is chosen explicitly (never from the ``GOOGLE_GENAI_USE_*`` environment) and the origin and
    redirect policy are pinned (``pinned_http_options``)."""

    return genai.Client(
        api_key=api_key, vertexai=False, http_options=pinned_http_options(http_options)
    )


__all__ = [
    "GEMINI_API_ORIGIN",
    "GeminiClientPinError",
    "pinned_gemini_client",
    "pinned_http_options",
]
