"""WP13 plan validation and synthetic-source CPU contracts; no model/process calls."""

from __future__ import annotations

import hashlib
import io
import json
from pathlib import Path
from typing import Any

import pytest
from hypothesis import given
from hypothesis import strategies as st
from PIL import Image
from pydantic import ValidationError

from scripts import wp13_qwen_live as runner
from tests.unit.test_wp13_qwen_live import plan_document


def test_plan_digest_is_of_the_same_bounded_bytes_that_were_validated(tmp_path, monkeypatch):
    root = tmp_path / "project"
    (root / "configs").mkdir(parents=True)
    path = root / "configs/plan.json"
    raw = json.dumps(plan_document()).encode()
    path.write_bytes(raw)
    monkeypatch.setattr(runner, "ROOT", root)
    monkeypatch.setattr(
        Path, "read_bytes", lambda _: pytest.fail("plan was reopened for its digest")
    )
    _, digest = runner.load_run_plan("configs/plan.json")
    assert digest == hashlib.sha256(raw).hexdigest()


@pytest.mark.parametrize("key", list(plan_document()))
def test_run_plan_requires_every_choice(key: str) -> None:
    document = plan_document()
    del document[key]
    with pytest.raises(ValidationError):
        runner.RunPlan.model_validate(document)


@pytest.mark.parametrize(
    "key,value",
    [
        ("request_timeout_seconds", 0.0),
        ("request_timeout_seconds", float("inf")),
        ("max_input_bytes", True),
        ("max_source_pixels", 0),
        ("synthetic_source", {"width": 0, "height": 4, "fill": [0, 0, 0]}),
        ("synthetic_source", {"width": 80, "height": 80, "fill": [0, 0, 0]}),
        ("synthetic_source", {"width": 4, "height": 4, "fill": [-1, 0, 0]}),
        ("synthetic_source", {"width": 4, "height": 4, "fill": [256, 0, 0]}),
    ],
)
def test_run_plan_refuses_invalid_choices(key: str, value: Any) -> None:
    with pytest.raises(ValidationError):
        runner.RunPlan.model_validate({**plan_document(), key: value})


def test_alternative_source_geometry_fill_and_timeout_are_plan_values() -> None:
    document = {
        **plan_document(),
        "request_timeout_seconds": 1201.0,
        "synthetic_source": {"width": 20, "height": 12, "fill": [3, 47, 201]},
    }
    plan = runner.RunPlan.model_validate(document)
    image = runner._source_image({"id": "alternative"}, plan)
    assert (image.width, image.height) == (20, 12)
    with Image.open(io.BytesIO(image.data)) as decoded:
        assert decoded.getpixel((0, 0)) == (3, 47, 201)
    assert plan.request_timeout_seconds == 1201.0


def test_missing_source_is_refused_without_an_explicit_synthetic_plan() -> None:
    plan = runner.RunPlan.model_validate({**plan_document(), "synthetic_source": None})
    with pytest.raises(runner.RunnerError, match="explicit synthetic source"):
        runner._source_image({"id": "absent"}, plan)


def test_plan_loader_refuses_duplicate_and_outside_paths(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(runner, "ROOT", project_tmp)
    file = project_tmp / "configs/plan.json"
    file.parent.mkdir()
    raw = json.dumps(plan_document())
    file.write_text(raw[:-1] + ', "max_input_bytes": 17}', encoding="utf-8")
    with pytest.raises(runner.RunnerError, match="duplicate JSON key"):
        runner.load_run_plan("configs/plan.json")
    with pytest.raises(runner.RunnerError, match="outside project"):
        runner.load_run_plan("../outside.json")


def test_case_schema_and_read_budget_are_supplied_by_the_plan(project_tmp: Path) -> None:
    file = project_tmp / "alternative.json"
    file.write_text(
        json.dumps(
            {
                "schema": "alternative-cases/1",
                "cases": [
                    {
                        "id": "mix",
                        "prompt": "文 bản",
                        "format": "natural_language",
                        "evaluation_path": "qwen_path",
                    }
                ],
            }
        ),
        encoding="utf-8",
    )
    cases, heldout = runner._cases(file, schema="alternative-cases/1", max_bytes=2048)
    assert cases[0]["id"] == "mix" and not heldout
    with pytest.raises(runner.RunnerError, match="schema differs"):
        runner._cases(file, schema="another/1", max_bytes=2048)
    with pytest.raises(runner.RunnerError, match="byte limit"):
        runner._cases(file, schema="alternative-cases/1", max_bytes=1)


@given(
    width=st.integers(min_value=1, max_value=20),
    height=st.integers(min_value=1, max_value=20),
    budget=st.integers(min_value=1, max_value=400),
)
def test_a_synthetic_plan_never_admits_more_pixels_than_its_budget(
    width: int, height: int, budget: int
) -> None:
    document = {
        **plan_document(),
        "max_source_pixels": budget,
        "synthetic_source": {"width": width, "height": height, "fill": [0, 0, 0]},
    }
    if width * height > budget:
        with pytest.raises(ValidationError):
            runner.RunPlan.model_validate(document)
    else:
        plan = runner.RunPlan.model_validate(document)
        assert plan.synthetic_source is not None
        assert plan.synthetic_source.width * plan.synthetic_source.height <= budget


@pytest.mark.parametrize("site", ["bytes", "cases", "source"])
@pytest.mark.parametrize("bound", ["huge", "exact", "too_small"])
def test_configured_byte_bound_never_preallocates_it(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch, site: str, bound: str
) -> None:
    monkeypatch.setattr(runner, "ROOT", project_tmp)
    if site == "source":
        buffer = io.BytesIO()
        Image.new("RGB", (2, 3), (4, 5, 6)).save(buffer, format="PNG")
        raw = buffer.getvalue()
    else:
        raw = json.dumps(
            {
                "schema": "read-test/1",
                "cases": [{"id": "tiny", "evaluation_path": "deterministic_path"}],
            }
        ).encode()
    path = project_tmp / "runs" / "tiny.bin"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(raw)
    limit = 10**100 if bound == "huge" else len(raw) - (bound == "too_small")

    def read():
        if site == "bytes":
            return runner._read_bytes(path, limit)
        if site == "cases":
            return runner._cases(path, schema="read-test/1", max_bytes=limit)
        plan = runner.RunPlan.model_validate({**plan_document(), "max_input_bytes": limit})
        return runner._source_image({"id": "tiny", "source": "runs/tiny.bin"}, plan)

    if bound == "too_small":
        with pytest.raises(runner.RunnerError, match="configured byte limit"):
            read()
    elif site == "bytes":
        assert read() == raw
    elif site == "cases":
        assert read() == ([{"id": "tiny", "evaluation_path": "deterministic_path"}], False)
    else:
        result = read()
        assert result.data == raw
        assert (result.width, result.height, result.media_type) == (2, 3, "image/png")
