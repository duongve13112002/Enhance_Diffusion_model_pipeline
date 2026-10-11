"""Integration parser regressions: synthetic trees, policy bytes and process/HTTP doubles."""

from __future__ import annotations

import json
from dataclasses import replace
from types import SimpleNamespace
from typing import Any

import pytest
from test_image_generation import settings
from test_qwen21_editor import qwen_config

from image_correction.config import MAX_CONFIG_BYTES
from image_correction.editor_process import EditorProcessAdapter
from image_correction.image_generation import (
    GenerationRequest,
    GenerationResult,
    normalize_generation,
    parse_generation_requests,
)
from image_correction.json_depth import MAX_STORED_JSON_DEPTH, JsonDepthError
from image_correction.qwen21_editor import Qwen21ReferenceEditBackend, _generation_precision_scope


def nested() -> Any:
    value: Any = 0
    for _ in range(MAX_STORED_JSON_DEPTH + 1):
        value = [value]
    return value


def test_worker_request_depth_refuses_before_model_parser(monkeypatch: pytest.MonkeyPatch) -> None:
    from image_correction.editor_worker_protocol import envelope

    monkeypatch.setattr(
        GenerationRequest,
        "model_validate_json",
        lambda *_a, **_k: pytest.fail("unguarded request parser"),
    )
    with pytest.raises(JsonDepthError):
        parse_generation_requests(
            envelope(1, "run_generation", requests=[nested()]),
            1,
        )


def test_worker_result_depth_refuses_before_model_parser(monkeypatch: pytest.MonkeyPatch) -> None:
    from image_correction.editor_worker_protocol import envelope

    monkeypatch.setattr(
        GenerationResult,
        "model_validate_json",
        lambda *_a, **_k: pytest.fail("unguarded result parser"),
    )
    adapter = object.__new__(EditorProcessAdapter)
    adapter._generation = 1
    # Result decoding reads the admission backend for the identity check; a neutral object is
    # neither a FLUX.2 nor a Qwen backend, so only the depth guard can refuse.
    adapter._admission = object()
    request = normalize_generation({"prompt": "p"}, settings())
    with pytest.raises(JsonDepthError):
        adapter._decode_generation_result(
            envelope(1, "result", generation_results=[nested()]), (request,)
        )


@pytest.mark.parametrize("stage", ["config", "backend", "precision"])
@pytest.mark.parametrize("failure", ["depth", "bytes"])
def test_policy_parse_is_bounded_at_every_entry(stage: str, failure: str, project_tmp) -> None:
    policy = settings().model_dump(mode="json")
    if failure == "depth":
        policy["surplus"] = nested()
        raw = json.dumps(policy)
        expected: type[ValueError] = JsonDepthError
        match = "nesting"
    else:
        raw = json.dumps(policy) + " " * MAX_CONFIG_BYTES
        expected = ValueError
        match = "configuration byte limit"
    with pytest.raises(expected, match=match):
        if stage == "config":
            replace(qwen_config(project_tmp), dtype="float32", generation_settings_json=raw)
        elif stage == "backend":
            backend = object.__new__(Qwen21ReferenceEditBackend)
            backend.config = SimpleNamespace(generation_settings_json=raw)
            backend.generation_settings()
        else:
            with _generation_precision_scope(SimpleNamespace(generation_settings_json=raw), None):
                pytest.fail("unbounded policy reached precision setup")


def test_policy_accepts_the_exact_configuration_byte_bound() -> None:
    raw = settings().model_dump_json()
    raw += " " * (MAX_CONFIG_BYTES - len(raw.encode("utf-8")))
    backend = object.__new__(Qwen21ReferenceEditBackend)
    backend.config = SimpleNamespace(generation_settings_json=raw)
    assert backend.generation_settings() == settings()
