"""R3-FIX-282-B: the sweep logic of ``scripts/generation_batch_measure.py``.

The generator is a labelled test double (``EndpointDouble``); no service, model or network
runs, so nothing here is a live measurement.
"""

from __future__ import annotations

import argparse
import asyncio
import importlib.util
import json
from pathlib import Path
from types import ModuleType, SimpleNamespace
from typing import Any

import pytest

from image_correction.generation_registry import batch_measurement_binding
from image_correction.image_generation import GenerationError
from tests.unit.generation_pipeline_doubles import pipeline_settings
from tests.unit.gpu_preflight_support import DOUBLE_PROFILE, preflight_gate_passes


def _script() -> ModuleType:
    root = Path(__file__).resolve().parents[2]
    spec = importlib.util.spec_from_file_location(
        "generation_batch_measure_double_test", root / "scripts/generation_batch_measure.py"
    )
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class EndpointDouble:
    """Test double: accepts n up to ``limit`` and records every call."""

    def __init__(self, limit: int) -> None:
        self.limit = limit
        self.calls: list[tuple[int, int]] = []
        self.active = 0
        self.peak = 0

    async def generate(self, prompt: str, *, n: int, seed: int) -> dict[str, Any]:
        self.calls.append((n, seed))
        self.active += 1
        self.peak = max(self.peak, self.active)
        await asyncio.sleep(0)
        self.active -= 1
        if n > self.limit:
            raise GenerationError("worker_overloaded", 503)
        return {
            "request": {"n": n, "seed": seed},
            "image_sha256s": [f"{seed + index:064x}" for index in range(n)],
            "qualified": True,
            "images": [b"x"] * n,
        }


def _measure(double: EndpointDouble, max_n: int, parallel: int = 1) -> dict[str, Any]:
    return asyncio.run(
        _script().measure(
            double.generate, prompt="a cat", max_n=max_n, base_seed=10, parallel=parallel
        )
    )


def test_the_sweep_stops_at_the_first_failure_with_its_code() -> None:
    double = EndpointDouble(limit=3)
    result = _measure(double, max_n=8)
    assert [item["n"] for item in result["sweep"]] == [1, 2, 3, 4]
    assert result["sweep"][-1]["failure_code"] == "worker_overloaded"
    assert result["largest_passing_n"] == 3
    assert result["seconds_per_call_at_largest_n"] == result["sweep"][2]["seconds"]
    # Hashes only: no image bytes enter the record.
    assert all("images" not in item for item in result["sweep"])


@pytest.mark.parametrize(("parallel", "needed"), [(1, 10), (2, 18), (3, 22)])
def test_seeds_never_repeat_and_match_the_upfront_count(parallel: int, needed: int) -> None:
    script = _script()
    double = EndpointDouble(limit=8)
    result = _measure(double, max_n=4, parallel=parallel)
    seeds = [seed + index for n, seed in double.calls for index in range(n)]
    # 1 + 2 + 3 + 4 sweep seeds, plus parallel * 4 probe seeds when a probe runs.
    assert len(seeds) == len(set(seeds)) == script.seeds_needed(4, parallel) == needed
    assert max(seeds) == 10 + needed - 1
    probe = result["concurrent"]
    assert probe is None if parallel == 1 else probe["all_passed"] and probe["n"] == 4


def test_the_concurrent_probe_overlaps_its_calls() -> None:
    double = EndpointDouble(limit=8)
    result = _measure(double, max_n=2, parallel=4)
    assert len(result["concurrent"]["results"]) == 4
    assert double.peak == 4


def test_no_probe_without_a_passing_n_or_with_one_call() -> None:
    assert _measure(EndpointDouble(limit=0), max_n=4, parallel=4)["concurrent"] is None
    failed = _measure(EndpointDouble(limit=0), max_n=4)
    assert failed["largest_passing_n"] == 0 and failed["seconds_per_call_at_largest_n"] is None
    assert _measure(EndpointDouble(limit=8), max_n=2)["concurrent"] is None


@pytest.mark.parametrize(("max_n", "parallel"), [(0, 1), (1, 0)])
def test_a_non_positive_bound_is_refused(max_n: int, parallel: int) -> None:
    with pytest.raises(ValueError, match="must be positive"):
        _measure(EndpointDouble(limit=8), max_n=max_n, parallel=parallel)


class ClientDouble:
    """Test double of ``AsyncImageGenerationClient.from_resolved``: counts the clients built."""

    def __init__(self, generate: Any) -> None:
        self.generate = generate
        self.built = 0

    def from_resolved(self, *_: Any, **__: Any) -> ClientDouble:
        self.built += 1
        return self

    async def __aenter__(self) -> ClientDouble:
        return self

    async def __aexit__(self, *_: Any) -> None:
        return None


def _run(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, generate: Any
) -> tuple[ModuleType, ClientDouble, Path, Any]:
    """``run`` over the dev profile's generator with the client and the paths patched."""

    script = _script()
    settings = pipeline_settings()
    resolved = SimpleNamespace(settings=SimpleNamespace(generation_pipeline=settings))
    client = ClientDouble(generate)
    preflight_gate_passes(monkeypatch, script)
    output = tmp_path / "record.json"
    monkeypatch.setattr(script, "load_runtime_settings", lambda *_: resolved)
    monkeypatch.setattr(script, "resolve_project_path", lambda *_, **__: output)
    monkeypatch.setattr(script, "runtime_config_sha256", lambda _: "c" * 64)
    monkeypatch.setattr(script, "AsyncImageGenerationClient", client)
    args = argparse.Namespace(
        project_root=str(Path(__file__).resolve().parents[2]),
        config="configs/dev.yaml",
        generator=None,
        prompt="a cat",
        output="runs/record.json",
        max_n=None,
        parallel=1,
        preflight_profile=DOUBLE_PROFILE,
    )
    return script, client, output, args


def test_an_existing_record_is_refused_before_any_call(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Review P3-i: the record path is reserved before the client is built.
    script, client, output, args = _run(tmp_path, monkeypatch, EndpointDouble(8).generate)
    output.write_bytes(b"earlier record")
    with pytest.raises(FileExistsError):
        asyncio.run(script.run(args))
    assert client.built == 0 and output.read_bytes() == b"earlier record"


def test_a_failed_run_keeps_its_own_error_and_writes_the_bound_record(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def broken(*_: Any, **__: Any) -> Any:
        raise RuntimeError("transport broke")

    script, client, output, args = _run(tmp_path, monkeypatch, broken)
    with pytest.raises(RuntimeError, match="transport broke"):
        asyncio.run(script.run(args))
    record = json.loads(output.read_text(encoding="utf-8"))
    assert client.built == 1 and "result" not in record
    generator = pipeline_settings().select_generator(None)[1]
    assert record["measured_binding_sha256"] == batch_measurement_binding(generator.client)

    passing = tmp_path / "pass"
    passing.mkdir()
    script, _, output, args = _run(passing, monkeypatch, EndpointDouble(8).generate)
    assert asyncio.run(script.run(args)) == 0
    assert json.loads(output.read_text(encoding="utf-8"))["result"]["largest_passing_n"] == 2
