"""R3-COLLECTOR-YIELD a2: decision-site evidence at every scan site (field and bounded text
window), the jurisdiction-port allowlist, metadata-only report hygiene and the report directory.
Synthetic API replay only; no network.

Configured model fields and jurisdiction policy replace the obsolete prose-site expectations.
"""

from __future__ import annotations

import json
import socket
from pathlib import Path
from typing import Any

import pytest
from test_r3_e2e_collector import ReplayClient, config, prompts
from test_r3_e2e_yield import REPORT, rejected_page

from scripts.r3_e2e import collect_references as c
from scripts.r3_e2e.tool_config import EvaluationConfig, ToolError
from tests.support.reference_model import model_session


@pytest.fixture(autouse=True)
def forbid_network(monkeypatch: pytest.MonkeyPatch) -> None:
    def forbidden(*args: Any, **kwargs: Any) -> None:
        raise AssertionError("No live transport in yield tests")

    monkeypatch.setattr(socket, "getaddrinfo", forbidden)
    monkeypatch.setattr(socket, "create_connection", forbidden)
    monkeypatch.setattr(c.OfficialClient, "_exchange", forbidden)


def entry_of(tmp_path: Path, page: dict[str, Any]) -> dict[str, Any]:
    report = c.collect(
        tmp_path,
        config().collector,
        prompts(),
        ReplayClient(records=[page]),
        rights_model=model_session(),
    )
    (entry,) = report["rejections"]
    return dict(entry)


def categorised(*titles: str, **fields: str) -> dict[str, Any]:
    page = rejected_page(**fields)
    page["categories"] = [{"title": f"Category:{title}"} for title in titles]
    return page


# ---------------------------------------------------------------------------------------------
# F-1: every refusal site that scans a keyed record names the field and a text window.
# ---------------------------------------------------------------------------------------------


# ---------------------------------------------------------------------------------------------
# N-1: a jurisdiction port is an allowlisted code, never a licence element.
# ---------------------------------------------------------------------------------------------


# ---------------------------------------------------------------------------------------------
# N-9: a metadata-only report has no misleading hard cases.
# ---------------------------------------------------------------------------------------------


def test_metadata_only_report_has_no_hard_cases(tmp_path: Path) -> None:
    evaluation = config()
    report = c.collect(
        tmp_path,
        evaluation.collector,
        prompts(),
        ReplayClient(),
        hard_cases=evaluation.hard_cases,
        selection_seed=None,
        metadata_only=True,
        report_path=REPORT,
        rights_model=model_session(),
    )
    assert "hard_cases" not in report
    assert "hard_cases" not in json.loads((tmp_path / REPORT).read_text(encoding="utf-8"))


# ---------------------------------------------------------------------------------------------
# N-6: a report is a new file inside the dedicated report directory.
# ---------------------------------------------------------------------------------------------


def run_report(tmp_path: Path, path: str, **collector: Any) -> dict[str, Any]:
    return c.collect(
        tmp_path,
        config(**collector).collector,
        prompts(),
        ReplayClient(),
        metadata_only=True,
        report_path=path,
        rights_model=model_session(),
    )


def test_a_report_is_written_inside_the_report_directory(tmp_path: Path) -> None:
    report = run_report(tmp_path, "data/private/r3-e2e/reports/nested/run-1.json")
    written = json.loads(
        (tmp_path / "data/private/r3-e2e/reports/nested/run-1.json").read_text(encoding="utf-8")
    )
    assert written == json.loads(json.dumps(report))


@pytest.mark.parametrize(
    "path",
    [
        "data/private/r3-e2e/other/report.json",
        "data/private/r3-e2e/report.json",
        "data/private/r3-e2e/reports",
        "data/private/r3-e2e/reports-sibling/report.json",
        "data/private/r3-e2e/review-records.json",
    ],
)
def test_a_report_outside_the_report_directory_is_refused_before_any_request(
    tmp_path: Path, path: str
) -> None:
    client = ReplayClient()
    with pytest.raises(ToolError, match="report_file_outside_report_directory"):
        c.collect(
            tmp_path,
            config().collector,
            prompts(),
            client,
            metadata_only=True,
            report_path=path,
            rights_model=model_session(),
        )
    assert client.searches == []


def test_an_existing_report_is_never_overwritten(tmp_path: Path) -> None:
    target = tmp_path / REPORT
    target.parent.mkdir(parents=True)
    target.write_text("keep me", encoding="utf-8")
    client = ReplayClient()
    with pytest.raises(ToolError, match="report_file_exists"):
        c.collect(
            tmp_path,
            config().collector,
            prompts(),
            client,
            metadata_only=True,
            report_path=REPORT,
            rights_model=model_session(),
        )
    assert target.read_text(encoding="utf-8") == "keep me" and client.searches == []


def test_a_report_created_during_the_run_is_not_overwritten(tmp_path: Path) -> None:
    target = tmp_path / REPORT
    target.parent.mkdir(parents=True)

    class Racing(ReplayClient):
        def search(self, api: str, query: str, page: int, cursor: dict[str, Any]) -> Any:
            target.write_text("someone else", encoding="utf-8")
            return super().search(api, query, page, cursor)

    with pytest.raises(ToolError, match="report_file_exists"):
        c.collect(
            tmp_path,
            config().collector,
            prompts(),
            Racing(),
            metadata_only=True,
            report_path=REPORT,
            rights_model=model_session(),
        )
    assert target.read_text(encoding="utf-8") == "someone else"
    assert [p.name for p in target.parent.iterdir()] == [target.name]


def test_a_non_default_report_directory_moves_the_boundary(tmp_path: Path) -> None:
    other = "data/private/r3-e2e/other-reports"
    run_report(tmp_path, f"{other}/a.json", report_directory=other)
    assert (tmp_path / other / "a.json").is_file()
    with pytest.raises(ToolError, match="report_file_outside_report_directory"):
        run_report(tmp_path, REPORT, report_directory=other)


@pytest.mark.parametrize(
    ("value", "message"),
    [
        ("data/private/r3-e2e/references/quarantine/reports", "report_directory_overlaps_outputs"),
        ("data/private/r3-e2e/references", "report_directory_overlaps_outputs"),
        ("data/private/r3-e2e/generated/reports", "report_directory_overlaps_outputs"),
        ("data/private/r3-e2e", "report_directory_overlaps_outputs"),
        ("data/elsewhere/reports", "outside_private_area"),
        ("../reports", "unsafe_path"),
    ],
)
def test_the_report_directory_setting_is_validated(
    tmp_path: Path, value: str, message: str
) -> None:
    evaluation = config(report_directory=value)
    with pytest.raises(ToolError, match=message):
        evaluation.validate_paths(tmp_path)


def test_the_default_report_directory_validates_and_is_required(tmp_path: Path) -> None:
    config().validate_paths(tmp_path)
    raw = config().model_dump()
    del raw["collector"]["report_directory"]
    with pytest.raises(ValueError, match="report_directory"):
        EvaluationConfig.model_validate(raw)
