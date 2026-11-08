"""R3-COLLECTOR-YIELD a5: the byte cap leaves room for the final report.

The live download run filled `max_total_bytes` with images, and the final report write then raised
`total_byte_cap_exceeded`: the run ended without a report. These tests pin the report reserve,
the compact fallback, the stale-report rule and the rerun at the cap.

Fixtures are a labelled replay double (`ColorClient`): distinct 8x8 PNGs per record, no network.
"""

from __future__ import annotations

import json
import socket
from pathlib import Path
from typing import Any

import pytest
import yaml
from test_r3_e2e_collector import EXAMPLE, ReplayClient, commons, config, png, prompts

from scripts.r3_e2e import collect_references as c
from scripts.r3_e2e.tool_config import EvaluationConfig, ToolError
from tests.support.reference_model import model_session

COLORS = ["red", "green", "blue", "yellow"]
CAP = "total_byte_cap_exceeded"


@pytest.fixture(autouse=True)
def forbid_network(monkeypatch: pytest.MonkeyPatch) -> None:
    def refused(*args: Any, **kwargs: Any) -> None:
        raise AssertionError("No live transport in a5 tests")

    monkeypatch.setattr(socket, "create_connection", refused)
    monkeypatch.setattr(c.OfficialClient, "_exchange", refused)


def url(n: int) -> str:
    return f"https://upload.wikimedia.org/wikipedia/commons/a/ab/dog{n}.png"


class ColorClient(ReplayClient):
    """Replay of `count` distinct files; counts every image fetch."""

    def __init__(self, count: int) -> None:
        super().__init__(
            records=[
                commons(title=f"File:Basenji{n}.png", url=url(n), data=png(COLORS[n]))
                for n in range(count)
            ]
        )

    def get(
        self, url_: str, *, image: bool = False, source: str | None = None
    ) -> tuple[dict[str, str], bytes]:
        self.downloads += 1
        return {"content-type": "image/png"}, png(COLORS[int(url_.rsplit("dog", 1)[1][0])])


def limits(count: int, **collector: Any) -> Any:
    return config(
        per_concept_limit=count, total_limit=count, minimum_total=1, **collector
    ).collector


def run(root: Path, cfg: Any, client: Any, rows: Any = None, **kwargs: Any) -> dict[str, Any]:
    root.mkdir(parents=True, exist_ok=True)
    return c.collect(root, cfg, rows or prompts(), client, **kwargs, rights_model=model_session())


def report_file(root: Path, cfg: Any) -> Path:
    return root / cfg.output_directory / "collection-report.json"


def measure(tmp_path: Path) -> tuple[int, int]:
    """Bytes of one stored image plus manifest, and of the full three-image report."""
    one = limits(1)
    first = run(tmp_path / "one", one, ColorClient(1))
    three = limits(3)
    run(tmp_path / "three", three, ColorClient(3))
    size = report_file(tmp_path / "three", three).stat().st_size
    return first["stored_bytes_before_report"], size


def test_cap_reached_still_writes_the_incomplete_report(tmp_path: Path) -> None:
    unit, report_size = measure(tmp_path)
    reserve = report_size * 2
    cfg = limits(3, max_total_bytes=unit * 2 + reserve + unit // 2, report_reserve_bytes=reserve)
    client = ColorClient(3)
    report = run(tmp_path / "run", cfg, client, prompts(2))
    saved = json.loads(report_file(tmp_path / "run", cfg).read_text(encoding="utf-8"))
    assert saved["status"] == report["status"] == "incomplete"
    assert saved["cap_reached"] is True
    assert saved["total_images"] == 2
    assert [x["reason"] for x in saved["rejections"]] == [CAP]
    assert client.downloads == 3
    # Admission stopped: the second concept never searched and says why.
    assert len(client.searches) == 1
    assert saved["concepts"][1]["stop_reason"] == CAP
    stored = c.storage_bytes(tmp_path / "run", [tmp_path / "run" / cfg.output_directory])
    assert stored <= cfg.max_total_bytes
    # Images stayed out of the reserve; the report used it.
    assert saved["stored_bytes_before_report"] <= cfg.max_total_bytes - cfg.report_reserve_bytes


def test_reserve_is_a_setting_with_an_effect(tmp_path: Path) -> None:
    unit, report_size = measure(tmp_path)
    cap = unit * 3 + report_size * 2
    small = limits(3, max_total_bytes=cap, report_reserve_bytes=report_size)
    large = limits(3, max_total_bytes=cap, report_reserve_bytes=report_size + unit * 2)
    assert run(tmp_path / "small", small, ColorClient(3))["total_images"] == 3
    assert run(tmp_path / "large", large, ColorClient(3))["total_images"] == 1


def test_rerun_at_the_cap_reuses_files_and_writes_its_report(tmp_path: Path) -> None:
    unit, report_size = measure(tmp_path)
    first_cfg = limits(
        2, max_total_bytes=unit * 2 + report_size * 2, report_reserve_bytes=report_size
    )
    run(tmp_path, first_cfg, ColorClient(2))
    # The quarantine now sits inside the reserve: only the report room remains.
    stored = (
        c.storage_bytes(tmp_path, [tmp_path / first_cfg.output_directory])
        - report_file(tmp_path, first_cfg).stat().st_size
    )
    tight = first_cfg.model_copy(update={"max_total_bytes": stored + report_size + 64})
    client = ColorClient(2)
    report = run(tmp_path, tight, client)
    assert client.downloads == 0
    assert report["status"] == "complete" and report["total_images"] == 2
    assert (
        json.loads(report_file(tmp_path, tight).read_text(encoding="utf-8"))["status"] == "complete"
    )


def test_compact_report_when_the_evidence_exceeds_the_reserve(tmp_path: Path) -> None:
    class Noisy(ColorClient):
        def __init__(self) -> None:
            super().__init__(1)
            bad = commons(title="File:Bad.png", url=url(0))
            bad["imageinfo"][0]["width"] = 0
            self.records += [dict(bad, title=f"File:Bad{n}.png", pageid=n) for n in range(8)]

    cfg = limits(2)
    run(tmp_path / "full", cfg, Noisy())
    full = report_file(tmp_path / "full", cfg)
    assert len(json.loads(full.read_text(encoding="utf-8"))["rejections"]) == 8
    before = json.loads(full.read_text(encoding="utf-8"))["stored_bytes_before_report"]
    tight = cfg.model_copy(
        update={"max_total_bytes": before + full.stat().st_size - 1500, "report_reserve_bytes": 1}
    )
    report = run(tmp_path / "tight", tight, Noisy())
    saved = json.loads(report_file(tmp_path / "tight", tight).read_text(encoding="utf-8"))
    assert saved["report_compacted"] is True and saved["status"] == "incomplete"
    assert saved["rejections"] == [] and sum(saved["rejection_reasons"].values()) == 8
    assert report["total_images"] == 1
    # The printed totals come from the report's own counts, not the emptied list.
    assert c.rejection_summary(report) == (8, saved["rejection_reasons"])
    rows = [{"reason": "b"}, {"reason": "a"}, {"reason": "b"}]
    assert c.rejection_summary({"rejections": rows}) == (3, {"a": 1, "b": 2})


def test_stale_report_is_removed_when_the_run_dies_after_starting(tmp_path: Path) -> None:
    cfg = limits(1)
    run(tmp_path, cfg, ColorClient(1))
    assert report_file(tmp_path, cfg).exists()
    cfg = cfg.model_copy(update={"total_limit": 3})

    class Dies(ColorClient):
        def search(self, *args: Any) -> dict[str, Any]:
            raise OSError("fixture")

    # An OSError is a concept failure and still reports; an unexpected error must not.
    class Crashes(ColorClient):
        def search(self, *args: Any) -> dict[str, Any]:
            raise RuntimeError("fixture")

    other = prompts(2)[1:]  # a concept the quarantine does not already satisfy
    with pytest.raises(RuntimeError):
        run(tmp_path, cfg, Crashes(1), other)
    assert not report_file(tmp_path, cfg).exists()
    report = run(tmp_path, cfg, Dies(1), other)
    assert report["concepts"][0]["status"] == "failed"
    assert report_file(tmp_path, cfg).exists()


def test_start_up_refusal_touches_nothing_and_keeps_the_valid_report(tmp_path: Path) -> None:
    cfg = limits(1)
    run(tmp_path, cfg, ColorClient(1))
    before = report_file(tmp_path, cfg).read_bytes()
    tiny = cfg.model_copy(update={"max_total_bytes": 1})
    client = ColorClient(1)
    with pytest.raises(ToolError, match=CAP):
        run(tmp_path, tiny, client)
    assert not client.searches and client.downloads == 0
    assert report_file(tmp_path, cfg).read_bytes() == before


def test_missing_selection_seed_fails_before_any_storage(tmp_path: Path) -> None:
    cfg = limits(1)
    client = ColorClient(1)
    with pytest.raises(ToolError, match="selection_seed_required"):
        run(tmp_path, cfg, client, hard_cases=config().hard_cases, selection_seed=None)
    assert not client.searches
    assert not (tmp_path / cfg.output_directory / "collection-report.json").exists()
    assert not list((tmp_path / cfg.output_directory).glob("*/image.png"))


def test_hard_case_failure_after_storage_is_reported(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def broken(*args: Any, **kwargs: Any) -> None:
        raise ToolError("fixture_selection_failure")

    monkeypatch.setattr(c, "hard_case_selection", broken)
    cfg = limits(1)
    report = run(tmp_path, cfg, ColorClient(1), hard_cases=config().hard_cases, selection_seed=3)
    saved = json.loads(report_file(tmp_path, cfg).read_text(encoding="utf-8"))
    assert saved["hard_cases_failure"] == "fixture_selection_failure"
    assert saved["status"] == report["status"] == "incomplete"
    assert saved["total_images"] == 1


def example_with(**collector: Any) -> dict[str, Any]:
    raw = yaml.safe_load(EXAMPLE.read_text(encoding="utf-8"))
    raw["collector"].update(collector)
    return raw


def test_example_declares_the_reserve() -> None:
    cfg = EvaluationConfig.model_validate(example_with()).collector
    assert 0 < cfg.report_reserve_bytes < cfg.max_total_bytes


def test_reserve_is_required() -> None:
    raw = example_with()
    del raw["collector"]["report_reserve_bytes"]
    with pytest.raises(ValueError):
        EvaluationConfig.model_validate(raw)


@pytest.mark.parametrize("value", [0, -1, True, 1.5, "10", 600_000_000, None])
def test_reserve_refusals(value: Any) -> None:
    with pytest.raises(ValueError):
        EvaluationConfig.model_validate(example_with(report_reserve_bytes=value))


def test_reserve_must_leave_room_for_images() -> None:
    with pytest.raises(ValueError, match="invalid_report_reserve"):
        EvaluationConfig.model_validate(
            example_with(max_total_bytes=5_000_000, report_reserve_bytes=5_000_000)
        )
    ok = EvaluationConfig.model_validate(
        example_with(max_total_bytes=5_000_001, report_reserve_bytes=5_000_000)
    )
    assert ok.collector.report_reserve_bytes == 5_000_000
