"""Labelled doubles for the attached VLM backend adapters (R3-SERVICE-RESOURCES S5).

Nothing here is live evidence. The bodies below are *reconstructed from the pinned server
sources* (vLLM ``ced6857a`` = v0.30.0, SGLang ``94602c9c`` = v0.5.20; read with ``git show`` from
the project's pinned research clones on 2026-10-17, see ``docs/note/R3-s5-backend-protocols.md``),
not recorded from a running server: this machine has no Linux GPU host, so live qualification of
both servers is ``not_run``. Each constant names the source route that produces its shape.
"""

from __future__ import annotations

import json
import threading
from collections import deque
from collections.abc import Callable, Mapping
from typing import Any

import httpx

ALIAS = "qwen35-2b"
VLLM_RELEASE = "v0.30.0"
SGLANG_RELEASE = "v0.5.20"

# vllm/entrypoints/openai/api_server.py (ced6857a): ``GET /version`` -> {"version": VLLM_VERSION}.
VLLM_VERSION_BODY = b'{"version":"0.30.0"}'
# vllm/entrypoints/openai/models/protocol.py: ``ModelList`` of ``ModelCard`` (id, root,
# max_model_len, permission list).
VLLM_MODELS_BODY = json.dumps(
    {
        "object": "list",
        "data": [
            {
                "id": ALIAS,
                "object": "model",
                "created": 1760000000,
                "owned_by": "vllm",
                "root": "Qwen/Qwen3.5-2B",
                "parent": None,
                "max_model_len": 28672,
                "permission": [{"id": "modelperm-0", "object": "model_permission"}],
            }
        ],
    }
).encode()
# vllm/v1/metrics/loggers.py: per-engine gauges, one series per engine and model.
VLLM_METRICS_TEXT = (
    "# HELP vllm:num_requests_running Number of requests in model execution batches.\n"
    "# TYPE vllm:num_requests_running gauge\n"
    'vllm:num_requests_running{engine="0",model_name="qwen35-2b"} 2.0\n'
    "# HELP vllm:num_requests_waiting Number of requests waiting to be processed.\n"
    "# TYPE vllm:num_requests_waiting gauge\n"
    'vllm:num_requests_waiting{engine="0",model_name="qwen35-2b"} 1.0\n'
    "# HELP vllm:kv_cache_usage_perc KV-cache usage.\n"
    "# TYPE vllm:kv_cache_usage_perc gauge\n"
    'vllm:kv_cache_usage_perc{engine="0",model_name="qwen35-2b"} 0.25\n'
)
# sglang/srt/entrypoints/http_server.py (v0.5.20): ``/server_info`` carries the server arguments
# plus ``"version"``; ``/v1/models`` lists id, root and max_model_len.
SGLANG_SERVER_INFO_BODY = json.dumps(
    {
        "model_path": "Qwen/Qwen3.5-2B",
        "served_model_name": ALIAS,
        "tp_size": 1,
        "version": "0.5.20",
    }
).encode()
SGLANG_MODELS_BODY = json.dumps(
    {
        "object": "list",
        "data": [
            {
                "id": ALIAS,
                "object": "model",
                "created": 1760000000,
                "owned_by": "sglang",
                "root": ALIAS,
                "max_model_len": 28672,
            }
        ],
    }
).encode()
# sglang/srt/metrics/collector.py: gauges exist only with ``--enable-metrics``.
SGLANG_METRICS_TEXT = (
    "# HELP sglang:num_running_reqs The number of running requests.\n"
    "# TYPE sglang:num_running_reqs gauge\n"
    'sglang:num_running_reqs{model_name="qwen35-2b",tp_rank="0",pp_rank="0"} 3.0\n'
    "# HELP sglang:num_queue_reqs The number of requests in the waiting queue.\n"
    "# TYPE sglang:num_queue_reqs gauge\n"
    'sglang:num_queue_reqs{model_name="qwen35-2b",tp_rank="0",pp_rank="0"} 0.0\n'
)

OK = 200


def good_routes(kind: str) -> dict[str, tuple[int, bytes]]:
    """Every route of a healthy backend of ``kind`` (``vllm`` or ``sglang``)."""

    if kind == "vllm":
        return {
            "/health": (OK, b""),
            "/v1/models": (OK, VLLM_MODELS_BODY),
            "/version": (OK, VLLM_VERSION_BODY),
            "/metrics": (OK, VLLM_METRICS_TEXT.encode()),
        }
    return {
        "/health": (OK, b""),
        "/v1/models": (OK, SGLANG_MODELS_BODY),
        "/server_info": (OK, SGLANG_SERVER_INFO_BODY),
        "/metrics": (OK, SGLANG_METRICS_TEXT.encode()),
    }


Answer = tuple[int, bytes] | BaseException | Callable[[], tuple[int, bytes]]


class ScriptedTransport:
    """A ``BackendTransport`` double: per-path answers, a call log and optional queued answers.

    ``routes[path]`` is the standing answer (a tuple, an exception to raise, or a callable);
    ``queue(path, answer)`` puts a one-shot answer in front of it.
    """

    def __init__(self, routes: Mapping[str, Answer]) -> None:
        self.routes: dict[str, Answer] = dict(routes)
        self.calls: list[str] = []
        self.limits: list[tuple[float, int]] = []
        self._queued: dict[str, deque[Answer]] = {}
        self._lock = threading.Lock()

    def queue(self, path: str, answer: Answer) -> None:
        with self._lock:
            self._queued.setdefault(path, deque()).append(answer)

    def paths(self) -> list[str]:
        """The path of every call, in order (``/v1/models``, ``/health``, ...)."""

        with self._lock:
            return ["/" + call.split("//", 1)[1].split("/", 1)[1] for call in self.calls]

    def get(self, url: str, *, timeout_seconds: float, max_bytes: int) -> tuple[int, bytes]:
        path = "/" + url.split("//", 1)[1].split("/", 1)[1]
        with self._lock:
            self.calls.append(url)
            self.limits.append((timeout_seconds, max_bytes))
            queued = self._queued.get(path)
            answer = queued.popleft() if queued else self.routes.get(path, (404, b""))
        if isinstance(answer, BaseException):
            raise answer
        if callable(answer):
            return answer()
        return answer


class FakeClock:
    """A settable monotonic clock."""

    def __init__(self, now: float = 1000.0) -> None:
        self.now = now

    def __call__(self) -> float:
        return self.now


def connect_error() -> httpx.ConnectError:
    return httpx.ConnectError("refused")


def chat_reply(model: str = ALIAS, **extra: Any) -> bytes:
    return json.dumps({"model": model, "choices": [], **extra}).encode()
