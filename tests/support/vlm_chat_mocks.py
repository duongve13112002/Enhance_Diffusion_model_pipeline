"""Test-only loopback mocks of vLLM and SGLang ``POST /v1/chat/completions`` (R2 WP10).

These are test doubles, not runtime services: no source module, script or profile may
import or resolve them (``tests/unit/test_images_edit_mock_isolation.py`` enforces it).
Each profile emulates only chat-completions behavior that N030 Part A and its WP10
addendum record for the pinned runtime:

- vLLM ``v0.30.0``: unknown request fields are accepted and ignored (``extra="allow"``),
  which the mock records as ``ignored_fields``. ``thinking_token_budget`` must be a
  non-negative integer or ``-1``; a bool, float or other negative value is HTTP 400.
  ``repetition_penalty`` must be finite and positive, presence and frequency penalties
  stay in ``[-2, 2]``. Reasoning is returned in the message ``reasoning`` field and
  counted in ``usage.completion_tokens_details.reasoning_tokens``.
- SGLang ``v0.5.20``: unknown fields are silently dropped (pydantic ``extra="ignore"``),
  recorded as ``ignored_fields``. ``top_k`` must be ``-1`` or at least ``1``, so ``0`` is
  HTTP 400; ``repetition_penalty`` stays in ``(0, 2]``. ``response_format.json_schema.
  strict`` is a ``StrictBool`` (HTTP 422 for a non-boolean). Reasoning is returned in
  ``reasoning_content`` and counted in the flat ``usage.reasoning_tokens``. There is no
  per-request thinking budget, so the mock ignores ``thinking_token_budget`` like any
  unknown field.

Reasoning text is produced only when the request sets ``chat_template_kwargs.
enable_thinking`` to ``true`` and the profile models a server started with a reasoning
parser. Each whitespace-separated word counts as one token; that is a test assumption,
not a tokenizer fact. The error-body shapes and the 401 for a wrong key are test
assumptions listed in ``UNCONFIRMED_ASSUMPTIONS``.
"""

from __future__ import annotations

import json
import math
import threading
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from types import MappingProxyType
from typing import Any, Literal

ChatRuntimeName = Literal["vllm", "sglang"]

# Test-only bounds: a handler never reads more than this and never waits longer.
_MAX_TEST_REQUEST_BYTES = 8 * 1024 * 1024
_HANDLER_SOCKET_TIMEOUT_SECONDS = 5.0
_SHUTDOWN_JOIN_SECONDS = 5.0

UNCONFIRMED_ASSUMPTIONS = MappingProxyType(
    {
        "unauthorized_response": (
            "a wrong or missing bearer key returns HTTP 401; the real status and body "
            "depend on each deployment's authentication layer"
        ),
        "error_body": (
            "validation errors use an OpenAI-style error envelope; N030 records the vLLM "
            "shape but not SGLang's"
        ),
        "token_count": "one whitespace-separated word is one token",
    }
)

_COMMON_FIELDS = frozenset(
    {
        "messages",
        "model",
        "n",
        "stream",
        "response_format",
        "temperature",
        "top_p",
        "presence_penalty",
        "frequency_penalty",
        "seed",
        "stop",
        "max_completion_tokens",
        "max_tokens",
        "chat_template_kwargs",
        "top_k",
        "min_p",
        "repetition_penalty",
    }
)


@dataclass(frozen=True, slots=True)
class ChatRuntimeProfile:
    """Request and response behavior of one runtime, limited to N030's recorded facts."""

    name: ChatRuntimeName
    declared_fields: frozenset[str]
    reasoning_field: str
    top_k_zero_allowed: bool
    repetition_penalty_maximum: float | None
    strict_schema_flag: bool


VLLM_PROFILE = ChatRuntimeProfile(
    name="vllm",
    declared_fields=_COMMON_FIELDS | {"thinking_token_budget", "include_reasoning"},
    reasoning_field="reasoning",
    top_k_zero_allowed=True,
    repetition_penalty_maximum=None,
    strict_schema_flag=False,
)
SGLANG_PROFILE = ChatRuntimeProfile(
    name="sglang",
    declared_fields=_COMMON_FIELDS | {"separate_reasoning", "stream_reasoning"},
    reasoning_field="reasoning_content",
    top_k_zero_allowed=False,
    repetition_penalty_maximum=2.0,
    strict_schema_flag=True,
)


@dataclass(slots=True)
class RecordedChatRequest:
    """One received request body and the fields the runtime would have ignored."""

    body: dict[str, Any]
    authorization: str | None
    ignored_fields: frozenset[str]


@dataclass(slots=True)
class ChatScript:
    """What the next successful completion returns; tests set it explicitly."""

    answer: str = '{"ok":true}'
    reasoning_words: int = 12
    reasoning_parser: bool = True
    served_model: str | None = None
    extra_message_fields: dict[str, Any] = field(default_factory=dict)


class ChatCompletionsMockServer:
    """A bounded loopback chat-completions server for one runtime profile."""

    def __init__(self, *, profile: ChatRuntimeProfile, served_model: str, api_key: str) -> None:
        self.profile = profile
        self.served_model = served_model
        self.api_key = api_key
        self.script = ChatScript()
        self.requests: list[RecordedChatRequest] = []
        self._lock = threading.Lock()
        self._server: ThreadingHTTPServer | None = None
        self._thread: threading.Thread | None = None

    @property
    def base_url(self) -> str:
        if self._server is None:
            raise RuntimeError("chat mock is not running")
        return f"http://127.0.0.1:{self._server.server_address[1]}/v1"

    def start(self) -> None:
        server = _Server(("127.0.0.1", 0), _Handler)
        server.mock = self
        self._server = server
        self._thread = threading.Thread(
            target=server.serve_forever,
            kwargs={"poll_interval": 0.05},
            name=f"vlm-chat-mock-{self.profile.name}",
            daemon=True,
        )
        self._thread.start()

    def close(self) -> None:
        server, thread = self._server, self._thread
        if server is not None:
            server.shutdown()
            server.server_close()
        if thread is not None:
            thread.join(timeout=_SHUTDOWN_JOIN_SECONDS)
            if thread.is_alive():
                raise RuntimeError("chat mock did not stop within its bound")
        self._server = None
        self._thread = None

    def handle(self, body: dict[str, Any], authorization: str | None) -> tuple[int, dict[str, Any]]:
        ignored = frozenset(set(body) - self.profile.declared_fields)
        with self._lock:
            self.requests.append(RecordedChatRequest(body, authorization, ignored))
        if authorization != f"Bearer {self.api_key}":
            return 401, _error("Invalid API key", 401)
        error = self._validate(body)
        if error is not None:
            return error
        return 200, self._completion(body)

    def _validate(self, body: dict[str, Any]) -> tuple[int, dict[str, Any]] | None:
        profile = self.profile
        if profile.strict_schema_flag:
            response_format = body.get("response_format")
            if isinstance(response_format, dict):
                schema = response_format.get("json_schema")
                if (
                    isinstance(schema, dict)
                    and "strict" in schema
                    and type(schema["strict"]) is not bool
                ):
                    return 422, _error("strict must be a boolean", 422)
        for name in ("presence_penalty", "frequency_penalty"):
            value = body.get(name)
            if value is not None and not -2.0 <= float(value) <= 2.0:
                return 400, _error(f"{name} must be in [-2, 2]", 400)
        repetition = body.get("repetition_penalty")
        if repetition is not None:
            maximum = profile.repetition_penalty_maximum
            if not math.isfinite(float(repetition)) or float(repetition) <= 0.0:
                return 400, _error("repetition_penalty must be positive", 400)
            if maximum is not None and float(repetition) > maximum:
                return 400, _error("repetition_penalty must be in (0, 2]", 400)
        top_k = body.get("top_k")
        if top_k is not None and top_k == 0 and not profile.top_k_zero_allowed:
            return 400, _error("top_k must be -1 or at least 1", 400)
        if profile.name == "vllm" and "thinking_token_budget" in body:
            budget = body["thinking_token_budget"]
            if type(budget) is not int or budget < -1:
                return 400, _error("thinking_token_budget must be a non-negative int", 400)
        return None

    def _completion(self, body: dict[str, Any]) -> dict[str, Any]:
        script = self.script
        thinking = (body.get("chat_template_kwargs") or {}).get("enable_thinking") is True
        reasoning_words = script.reasoning_words if thinking and script.reasoning_parser else 0
        if self.profile.name == "vllm":
            budget = body.get("thinking_token_budget")
            if isinstance(budget, int) and budget >= 0:
                reasoning_words = min(reasoning_words, budget)
        limit = body.get("max_completion_tokens", body.get("max_tokens"))
        answer_tokens = len(script.answer.split())
        answer = script.answer
        finish = "stop"
        if isinstance(limit, int) and reasoning_words + answer_tokens > limit:
            reasoning_words = min(reasoning_words, limit)
            answer = ""
            finish = "length"
        reasoning = " ".join(["think"] * reasoning_words) if reasoning_words else None
        message: dict[str, Any] = {
            "role": "assistant",
            "content": answer,
            self.profile.reasoning_field: reasoning,
        }
        message.update(script.extra_message_fields)
        completion_tokens = reasoning_words + (answer_tokens if answer else 0)
        usage: dict[str, Any] = {
            "prompt_tokens": 7,
            "completion_tokens": completion_tokens,
            "total_tokens": 7 + completion_tokens,
        }
        if self.profile.name == "vllm":
            usage["completion_tokens_details"] = (
                {"reasoning_tokens": reasoning_words} if reasoning_words else None
            )
        else:
            usage["reasoning_tokens"] = reasoning_words
        return {
            "id": f"chatcmpl-{self.profile.name}-test",
            "object": "chat.completion",
            "created": 0,
            "model": script.served_model or self.served_model,
            "choices": [{"index": 0, "message": message, "finish_reason": finish}],
            "usage": usage,
        }


def _error(message: str, code: int) -> dict[str, Any]:
    return {"error": {"message": message, "type": "BadRequestError", "param": None, "code": code}}


class _Server(ThreadingHTTPServer):
    daemon_threads = True
    mock: ChatCompletionsMockServer


class _Handler(BaseHTTPRequestHandler):
    server: _Server
    timeout = _HANDLER_SOCKET_TIMEOUT_SECONDS

    def do_POST(self) -> None:
        if self.path != "/v1/chat/completions":
            self._send(404, _error("not found", 404))
            return
        length = int(self.headers.get("Content-Length", "0"))
        if not 0 < length <= _MAX_TEST_REQUEST_BYTES:
            self._send(413, _error("request too large", 413))
            return
        try:
            body = json.loads(self.rfile.read(length))
        except ValueError:
            self._send(400, _error("invalid JSON", 400))
            return
        if not isinstance(body, dict):
            self._send(422, _error("body must be an object", 422))
            return
        status, payload = self.server.mock.handle(body, self.headers.get("Authorization"))
        self._send(status, payload)

    def _send(self, status: int, payload: dict[str, Any]) -> None:
        encoded = json.dumps(payload).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(encoded)))
        self.end_headers()
        self.wfile.write(encoded)

    def log_message(self, format: str, *args: Any) -> None:
        return None


@contextmanager
def running_chat_mock(
    profile: ChatRuntimeProfile, *, served_model: str, api_key: str
) -> Iterator[ChatCompletionsMockServer]:
    """Run one chat mock for the duration of a ``with`` block and always stop it."""

    mock = ChatCompletionsMockServer(profile=profile, served_model=served_model, api_key=api_key)
    mock.start()
    try:
        yield mock
    finally:
        mock.close()
