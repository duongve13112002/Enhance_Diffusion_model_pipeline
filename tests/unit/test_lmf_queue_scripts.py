"""Labelled CPU doubles for T-LMF-QUEUE scripts; no model or provider call."""

from __future__ import annotations

import argparse
import asyncio
import json
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from scripts import qwen21_generation_smoke as smoke


@pytest.mark.parametrize("count", [0, -1, True, 1.5, "9", None])
def test_smoke_refuses_invalid_count_before_preflight(count: object) -> None:
    with pytest.raises(ValueError, match="positive integer"):
        asyncio.run(
            smoke.run(argparse.Namespace(project_root=Path(__file__).parents[2], count=count))
        )


def test_smoke_count_above_eight_reaches_the_configured_client_double(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    calls: list[dict[str, Any]] = []
    request = SimpleNamespace(seed=17, n=2, output_format="png")
    generator = SimpleNamespace(
        client=SimpleNamespace(runtime="double", identity="double", request=request)
    )
    resolved = SimpleNamespace(
        settings=SimpleNamespace(
            generation_pipeline=SimpleNamespace(
                select_generator=lambda selected: (selected, generator)
            )
        )
    )

    class ClientDouble:
        async def __aenter__(self) -> ClientDouble:
            return self

        async def __aexit__(self, *_args: Any) -> None:
            pass

        async def generate(self, prompt: str, **kwargs: Any) -> dict[str, Any]:
            calls.append({"prompt": prompt, **kwargs})
            return {"images": [], "evidence": "CPU client double"}

    monkeypatch.setattr(smoke, "enforce_preflight", lambda *_args: None)
    monkeypatch.setattr(
        smoke, "resolve_project_path", lambda *_args, **_kwargs: project_tmp / "out"
    )
    monkeypatch.setattr(smoke, "load_runtime_settings", lambda *_args: resolved)
    monkeypatch.setattr(smoke, "_package_version", lambda _name: "CPU double")
    monkeypatch.setattr(
        smoke.AsyncImageGenerationClient, "from_resolved", lambda *_args, **_kwargs: ClientDouble()
    )
    args = argparse.Namespace(
        project_root=Path(__file__).parents[2],
        count=9,
        config=["test-profile"],
        preflight_profile="test-gate",
        output="runs/test-only",
        generator="selected",
        prompt="文 bản mixed",
        enhanced_prompt=None,
    )
    assert asyncio.run(smoke.run(args)) == 0
    assert len(calls) == 9
    assert [call["seed"] for call in calls] == [17 + index * 2 for index in range(9)]
    assert {call["prompt"] for call in calls} == {args.prompt}
    record = json.loads(
        (project_tmp / "out/environment-and-results.json").read_text(encoding="utf-8")
    )
    assert len(record["runs"][0]["results"]) == 9
