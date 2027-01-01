"""Route-A capture of the reply a Claude call received (decision 446 follow-up).

``ClaudeStageClient.complete`` discards the reply text and the cause when it ends a call as
``RESPONSE_FAILURE``. That file is hashed into the implementation digests of other qualification
reports, so it stays untouched: the route-A composition passes the client a factory that wraps the
SDK client, and the wrapper reads the raw message the SDK's create call returns, before the client
looks at it. The result goes to the ``ReplyCapture`` the calling task opened (a context variable, so
concurrent calls never mix); a call outside ``capturing()`` records nothing.

The wrapper repeats the client's own message checks (``claude_client._response_text``) to name the
cause; a test pins the two against each other. The text is attached only when it holds no form of
the configured key (the client's raw and JSON-decoded checks, plus escaped, case-changed and
split forms). The key is read from the factory call and goes nowhere else.
"""

from __future__ import annotations

import base64
import inspect
from collections.abc import Callable, Iterator, Mapping
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass, field
from typing import Any, Final

from image_correction.claude_client import ClaudeClientFactory, ClaudeHttp200Error
from image_correction.image_transfer import SentPicture
from image_correction.route_a_credential_shape import contains_key

# Protocol-bound: the closed reply-failure code (a member of ``REPLY_PROVIDER_CODES``, pinned by a
# test) for a reply that held a form of the configured key.
CREDENTIAL_IN_REPLY: Final = "credential_in_reply"


@dataclass(slots=True)
class ReplyCapture:
    """What the wrapper saw of one call: the closed cause the client cannot report (``None``: the
    reply was readable or nothing was seen) and the reply text (``None``: no text, or it held the
    key)."""

    code: str | None = None
    # Kept out of the repr so a logged capture never echoes a reply.
    text: str | None = field(default=None, repr=False)
    # What a provider that fits its images before sending recorded per image (decision 555, 1B:
    # the Gemini adapter, so a reference sent to a third party is in the job record); empty
    # otherwise. The digests and sizes only, never bytes.
    image_transfers: tuple[Mapping[str, Any], ...] = ()
    # The pictures of the outgoing request in order, measured from that request and not from the
    # records above, so a proof can compare the two. Digests and sizes only.
    sent_pictures: tuple[SentPicture, ...] = ()
    sent: bool = False
    # OpenAI records this only when the initial attempt settled successfully.
    initial_response_id_sha256: str | None = None
    initial_wire_binding_sha256: str | None = None


_CAPTURE: ContextVar[ReplyCapture | None] = ContextVar("route_a_reply_capture", default=None)


@contextmanager
def capturing(capture: ReplyCapture | None = None) -> Iterator[ReplyCapture]:
    """Open ``capture`` (a new one by default) for the calls this task makes inside the block."""

    capture = ReplyCapture() if capture is None else capture
    token = _CAPTURE.set(capture)
    try:
        yield capture
    finally:
        _CAPTURE.reset(token)


def classify_message(
    message: Any, model_id: str, max_response_bytes: int, api_key: str
) -> tuple[str | None, str | None]:
    """``(code, text)`` of a returned message: a closed provider code and no text for a message the
    client refuses, ``(None, text)`` for one it reads, ``(None, None)`` for a refusal stop (the
    client ends that as a safety block, not a reply failure)."""

    if getattr(message, "model", None) != model_id:
        return "model_mismatch", None
    stop = getattr(message, "stop_reason", None)
    if stop == "refusal":
        return None, None
    if stop == "max_tokens":
        return "truncated", None
    if stop != "end_turn":
        return "stop_reason_unexpected", None
    blocks = getattr(message, "content", None)
    if not isinstance(blocks, list) or any(
        getattr(block, "type", None) not in {"text", "thinking", "redacted_thinking"}
        for block in blocks
    ):
        return "content_blocks_invalid", None
    texts = [
        getattr(block, "text", None) for block in blocks if getattr(block, "type", None) == "text"
    ]
    if (
        len(texts) != 1
        or not isinstance(texts[0], str)
        or not texts[0].strip()
        or len(texts[0].encode("utf-8")) > max_response_bytes
    ):
        return "text_block_invalid", None
    if contains_key(texts[0], api_key):
        return CREDENTIAL_IN_REPLY, None
    return None, texts[0]


def _unreadable_200(error: Exception) -> bool:
    """Whether ``create`` failed on a 200 response the SDK could not read (the client's cases)."""

    if isinstance(error, ClaudeHttp200Error):
        return True
    import anthropic

    return isinstance(error, anthropic.APIResponseValidationError) or (
        isinstance(error, anthropic.APIStatusError) and error.status_code == 200
    )


def _image_texts(messages: Any) -> tuple[str, ...]:
    """The base64 text of every image block of a Claude request, in order."""

    return tuple(
        block["source"]["data"]
        for message in messages
        if isinstance(message["content"], list)
        for block in message["content"]
        if block["type"] == "image"
    )


class _CapturingMessages:
    def __init__(self, inner: Any, model_id: str, max_response_bytes: int, api_key: str) -> None:
        self._inner = inner
        # The key lives only in this closure, so ``vars()``, ``repr`` and a pickle never reach it.
        self._classify: Callable[[Any], tuple[str | None, str | None]] = lambda message: (
            classify_message(message, model_id, max_response_bytes, api_key)
        )

    async def create(self, **kwargs: Any) -> Any:
        capture = _CAPTURE.get()
        outgoing: tuple[str, ...] = ()
        if capture is not None:
            capture.code, capture.text, capture.sent_pictures = None, None, ()
            # Taken before the send; measured after the reply, so the call is not delayed.
            outgoing = _image_texts(kwargs.get("messages", ()))
        try:
            message = await self._inner.create(**kwargs)
        except Exception as error:
            if capture is not None and _unreadable_200(error):
                capture.code = "http200_unreadable"
            raise
        if capture is not None:
            capture.sent_pictures = tuple(
                SentPicture.of(base64.b64decode(text)) for text in outgoing
            )
            capture.code, capture.text = self._classify(message)
        return message

    def __repr__(self) -> str:
        return "_CapturingMessages(credentials=<redacted>)"


class _CapturingClient:
    """The SDK client with a capturing ``messages``; every other attribute (``close``, the
    client's 200-received flags) is the inner client's."""

    def __init__(self, inner: Any, messages: _CapturingMessages) -> None:
        self._inner = inner
        self.messages = messages

    async def close(self) -> None:
        await self._inner.close()

    def __getattr__(self, name: str) -> Any:
        if name == "_inner":
            raise AttributeError(name)
        return getattr(self._inner, name)


def capturing_client_factory(inner: ClaudeClientFactory, model_id: str) -> ClaudeClientFactory:
    """``inner`` with every client it makes wrapped as above; ``model_id`` is the profile's model
    (the identity the client checks the reply against)."""

    async def factory(
        *, api_key: str, base_url: str, timeout: float, max_retries: int, max_response_bytes: int
    ) -> _CapturingClient:
        created = inner(
            api_key=api_key,
            base_url=base_url,
            timeout=timeout,
            max_retries=max_retries,
            max_response_bytes=max_response_bytes,
        )
        client = await created if inspect.isawaitable(created) else created
        return _CapturingClient(
            client, _CapturingMessages(client.messages, model_id, max_response_bytes, api_key)
        )

    return factory


__all__ = [
    "CREDENTIAL_IN_REPLY",
    "ReplyCapture",
    "capturing",
    "capturing_client_factory",
    "classify_message",
]
