"""Separate-process loopback qualification for production external embeddings."""

from __future__ import annotations

import asyncio
import contextlib
import hashlib
import http.client
import json
import multiprocessing
import os
import threading
import time
from dataclasses import replace
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from queue import Empty
from typing import Any

import pytest

from image_correction.config import (
    RuntimeSettings,
    load_runtime_settings,
    resolve_runtime_settings,
)
from image_correction.knowledge_production import compose_production_embedding_runtime
from image_correction.knowledge_runtime import (
    ExternalEmbeddingRuntime,
    KnowledgeRuntimeConfigurationError,
    assemble_knowledge_runtime_settings,
)
from image_correction.openai_embeddings import EmbeddingProbeEvidence, OpenAIEmbeddingConfig
from image_correction.secrets import LoadedSecret, SecretLoadError


class _DummySecretLoader:
    def __init__(self, value: str = "dummy-loopback-key") -> None:
        self.value = value
        self.loaded_paths: list[str | Path] = []

    def load(self, configured_path: str | Path) -> LoadedSecret:
        self.loaded_paths.append(configured_path)
        return LoadedSecret(self.value)


def _wait_for_http_readiness(port: int) -> None:
    deadline = time.monotonic() + 10.0
    while time.monotonic() < deadline:
        connection = http.client.HTTPConnection("127.0.0.1", port, timeout=1.0)
        try:
            connection.request("GET", "/health")
            response = connection.getresponse()
            response.read()
            return
        except OSError:
            time.sleep(0.05)
        finally:
            connection.close()
    raise AssertionError("loopback embedding process did not become HTTP-ready")


def _serve_loopback_embeddings(
    messages: Any,
    stop: Any,
) -> None:
    active = 0
    maximum_active = 0
    request_count = 0
    observed_inputs: list[list[str]] = []
    observed_authorization: list[bool] = []
    lock = threading.Lock()
    # Hold each request until both are in flight, so overlap does not depend on runner
    # speed. A serializing client breaks the barrier and leaves maximum_active at 1.
    overlap = threading.Barrier(2, timeout=10.0)

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self) -> None:
            nonlocal active, maximum_active, request_count
            if self.path != "/v1/embeddings":
                self.send_error(404)
                return
            length = int(self.headers.get("content-length", "0"))
            payload = json.loads(self.rfile.read(length))
            inputs = payload["input"]
            if isinstance(inputs, str):
                inputs = [inputs]
            with lock:
                active += 1
                maximum_active = max(maximum_active, active)
                request_count += 1
                observed_inputs.append(list(inputs))
                observed_authorization.append(
                    self.headers.get("authorization") == "Bearer dummy-loopback-key"
                )
            try:
                with contextlib.suppress(threading.BrokenBarrierError):
                    overlap.wait()
                body = json.dumps(
                    {
                        "object": "list",
                        "model": payload["model"],
                        "data": [
                            {
                                "object": "embedding",
                                "index": index,
                                "embedding": [1.0, float(index), 0.0, 0.0],
                            }
                            for index, _ in enumerate(inputs)
                        ],
                        "usage": {
                            "prompt_tokens": len(inputs),
                            "total_tokens": len(inputs),
                        },
                    },
                    separators=(",", ":"),
                ).encode("utf-8")
                self.send_response(200)
                self.send_header("content-type", "application/json")
                self.send_header("content-length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)
            finally:
                with lock:
                    active -= 1

        def log_message(self, _format: str, *args: object) -> None:
            del args

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    server.timeout = 0.05
    messages.put(("ready", os.getpid(), server.server_port))
    while not stop.is_set():
        server.handle_request()
    server.server_close()
    messages.put(
        (
            "result",
            os.getpid(),
            maximum_active,
            request_count,
            observed_inputs,
            observed_authorization,
        )
    )


@pytest.mark.asyncio
async def test_external_production_runtime_crosses_a_real_process_boundary(
    project_root: Path,
    project_tmp: Path,
) -> None:
    context = multiprocessing.get_context("spawn")
    messages = context.Queue()
    stop = context.Event()
    process = context.Process(target=_serve_loopback_embeddings, args=(messages, stop))
    process.start()
    try:
        ready = messages.get(timeout=10)
        assert ready[0] == "ready"
        process_a_pid = ready[1]
        port = ready[2]
        _wait_for_http_readiness(port)
        base_url = f"http://127.0.0.1:{port}/v1"

        evidence_path = project_tmp / "runs" / "loopback-embedding-evidence.json"
        evidence_path.parent.mkdir(parents=True, exist_ok=True)
        config = OpenAIEmbeddingConfig(
            protocol="openai_embeddings",
            protocol_revision="openai-3.13.0",
            endpoint_route="/embeddings",
            base_url=base_url,
            model="loopback-embedding",
            dimensions=4,
            encoding_format="float",
            max_batch_size=4,
            max_concurrent_requests=2,
            request_timeout_seconds=10.0,
            max_input_characters=1_024,
            max_response_bytes=65_536,
            transport_retries=0,
            backend_extension_policy="forbid",
        )
        evidence = EmbeddingProbeEvidence(
            probe_revision="openai_embeddings_probe_v2",
            protocol="openai_embeddings",
            protocol_revision="openai-3.13.0",
            endpoint_route="/embeddings",
            base_url=base_url,
            model=config.model,
            backend_revision="loopback-transport-v1",
            dimensions=4,
            encoding_format="float",
            observed_batch_size=2,
            response_sha256="a" * 64,
        )
        encoded_evidence = evidence.model_dump_json().encode("utf-8")
        evidence_path.write_bytes(encoded_evidence)
        external = ExternalEmbeddingRuntime(
            config=config,
            project_root=project_root,
            instruction="Represent this query for retrieval:",
            credential_configured_path=".secrets/loopback-embedding.key",
            capability_evidence_path=evidence_path,
            capability_evidence_sha256=hashlib.sha256(encoded_evidence).hexdigest(),
            backend_revision="loopback-transport-v1",
            close_timeout_seconds=10.0,
            max_queue_requests=2,
            max_total_characters=2_048,
            family="qwen3_embedding",
            prompt_owner="client",
        )
        base_runtime = assemble_knowledge_runtime_settings(
            load_runtime_settings("configs/dev.yaml", project_root)
        )
        runtime = replace(
            base_runtime,
            managed_embedding=None,
            external_embedding=external,
            retrieval=base_runtime.retrieval.model_copy(
                update={
                    "embedding_model": config.model,
                    "embedding_revision": external.backend_revision,
                    "dimensions": 4,
                }
            ),
        )
        secret_loader = _DummySecretLoader()
        embeddings = compose_production_embedding_runtime(runtime, secret_loader=secret_loader)

        query_result, document_result = await asyncio.gather(
            embeddings.embed(("alpha",), input_kind="query"),
            embeddings.embed(("beta",), input_kind="document"),
        )
        await embeddings.close()

        assert query_result.dimensions == document_result.dimensions == 4
        assert process_a_pid != os.getpid()
        assert secret_loader.loaded_paths == [".secrets/loopback-embedding.key"]
    finally:
        stop.set()
        process.join(timeout=10)
        if process.is_alive():
            process.terminate()
            process.join(timeout=5)
    assert process.exitcode == 0
    try:
        result = messages.get(timeout=5)
    except Empty as error:
        raise AssertionError("loopback process did not return qualification evidence") from error
    assert result[0] == "result"
    assert result[1] == process_a_pid
    assert result[2] == 2
    assert result[3] == 2
    flattened_inputs = [item for batch in result[4] for item in batch]
    assert "Instruct: Represent this query for retrieval:\nQuery:alpha" in flattened_inputs
    assert "beta" in flattened_inputs
    assert result[5] == [True, True]


def test_external_production_runtime_requires_redacted_secret_loader(
    project_root: Path,
    project_tmp: Path,
) -> None:
    # The plain client-owned policy: its probe evidence below is the plain ``probe_v2`` shape
    # (the shipped example is server-owned since decision 426).
    payload = load_runtime_settings(
        "configs/external-knowledge.example.yaml", project_root
    ).settings.model_dump(mode="python")
    payload["knowledge"]["embedding"].update(
        # Decision 560: client-owned prompts exist for the text family only.
        family="qwen3_embedding",
        model="Qwen/Qwen3-Embedding-0.6B",
        backend_revision="qwen3-embedding-service-2026-09-19",
        prompt_owner="client",
        backend_extension_policy="forbid",
        instruction="Given an image-correction requirement, retrieve applicable authoritative "
        "reference evidence.",
    )
    base_runtime = assemble_knowledge_runtime_settings(
        resolve_runtime_settings(RuntimeSettings.model_validate(payload), project_root)
    )
    external = base_runtime.external_embedding
    assert external is not None
    evidence = EmbeddingProbeEvidence(
        probe_revision="openai_embeddings_probe_v2",
        protocol="openai_embeddings",
        protocol_revision=external.config.protocol_revision,
        endpoint_route=external.config.endpoint_route,
        base_url=external.config.base_url,
        model=external.config.model,
        backend_revision=external.backend_revision,
        dimensions=external.config.dimensions,
        encoding_format=external.config.encoding_format,
        observed_batch_size=1,
        response_sha256="a" * 64,
    )
    evidence_path = project_tmp / "runs" / "redacted-evidence.json"
    evidence_path.parent.mkdir(parents=True, exist_ok=True)
    encoded = evidence.model_dump_json().encode("utf-8")
    evidence_path.write_bytes(encoded)
    external = replace(
        external,
        capability_evidence_path=evidence_path,
        capability_evidence_sha256=hashlib.sha256(encoded).hexdigest(),
    )
    runtime = replace(base_runtime, external_embedding=external)

    with pytest.raises(KnowledgeRuntimeConfigurationError, match="project secret loader"):
        compose_production_embedding_runtime(runtime)

    class RejectingLoader:
        def load(self, configured_path: str | Path) -> LoadedSecret:
            del configured_path
            raise SecretLoadError

    embeddings = compose_production_embedding_runtime(
        runtime,
        secret_loader=RejectingLoader(),
    )
    with pytest.raises(ValueError, match="could not load the service credential") as error:
        asyncio.run(embeddings.embed(("dummy",), input_kind="document"))
    assert "dummy" not in str(error.value)
    assert external.credential_configured_path not in str(error.value)
