"""R3-COLLECTOR-YIELD a2: decision-site evidence at every scan site (field and bounded text
window), the jurisdiction-port allowlist, metadata-only report hygiene and the report directory.
Synthetic API replay only; no network.

Source for the port codes: scripts/r3_e2e/collect_references.py, comment at PORTS.
"""

from __future__ import annotations

import json
import socket
from pathlib import Path
from typing import Any

import pytest
from test_r3_e2e_collector import ReplayClient, commons, config, openverse, prompts
from test_r3_e2e_yield import REPORT, OpenverseReplay, rejected_page

from scripts.r3_e2e import collect_references as c
from scripts.r3_e2e.tool_config import EvaluationConfig, ToolError


@pytest.fixture(autouse=True)
def forbid_network(monkeypatch: pytest.MonkeyPatch) -> None:
    def forbidden(*args: Any, **kwargs: Any) -> None:
        raise AssertionError("No live transport in yield tests")

    monkeypatch.setattr(socket, "getaddrinfo", forbidden)
    monkeypatch.setattr(socket, "create_connection", forbidden)
    monkeypatch.setattr(c.OfficialClient, "_exchange", forbidden)


def entry_of(tmp_path: Path, page: dict[str, Any]) -> dict[str, Any]:
    report = c.collect(tmp_path, config().collector, prompts(), ReplayClient(records=[page]))
    (entry,) = report["rejections"]
    return dict(entry)


def categorised(*titles: str, **fields: str) -> dict[str, Any]:
    page = rejected_page(**fields)
    page["categories"] = [{"title": f"Category:{title}"} for title in titles]
    return page


# ---------------------------------------------------------------------------------------------
# F-1: every refusal site that scans a keyed record names the field and a text window.
# ---------------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("field", "text"),
    [
        ("Credit", "Photo by Joe Smith, NC"),
        ("Artist", "© Joe Smith"),
        ("ImageDescription", "A dog, CC BY 4.0, 2019"),
        ("ObjectName", "Basenji NC"),
    ],
)
def test_non_rights_extmetadata_refusal_names_the_field_and_its_text(
    tmp_path: Path, field: str, text: str
) -> None:
    entry = entry_of(tmp_path, rejected_page(**{field: text}))
    assert entry["reason"] == "multiple_license_claims"
    assert entry["field"] == f"extmetadata.{field}"
    assert text in entry["context"] and entry["site"] is not None


def test_the_text_window_is_bounded_and_keeps_the_matched_word(tmp_path: Path) -> None:
    text = "dog " * 300 + "NC" + " cat" * 300
    entry = entry_of(tmp_path, rejected_page(ImageDescription=text))
    assert entry["field"] == "extmetadata.ImageDescription" and entry["excerpt"] == "nc"
    assert len(entry["context"]) <= c.EVIDENCE_TEXT and "NC" in entry["context"]


@pytest.mark.parametrize(
    ("title", "site"),
    [
        ("Dual licensed files", "multi_licence_signal"),
        ("GPL files", "other_licence_token"),
        ("CC BY 3.0 images", "unreconciled_cc_claim"),
        ("See https://creativecommons.org/licenses/by/3.0/ now", "unreconciled_cc_claim"),
    ],
)
def test_whole_evidence_regex_sites_name_the_category_they_matched(
    tmp_path: Path, title: str, site: str
) -> None:
    entry = entry_of(tmp_path, categorised(title))
    assert entry["site"] == site and entry["field"] == "categories"
    assert title in entry["context"]


def test_whole_evidence_regex_sites_name_the_extmetadata_field(tmp_path: Path) -> None:
    for value, site in (
        ("Basenji|Dual licensed", "multi_licence_signal"),
        ("Basenji|FAL", "other_licence_token"),
    ):
        page = rejected_page(Categories=value)
        entry = entry_of(tmp_path, page)
        assert (entry["site"], entry["field"]) == (site, "extmetadata.Categories")
        assert value in entry["context"]


@pytest.mark.parametrize(
    ("title", "site"),
    [
        ("PD-old", "category_licence"),
        ("Licensed under terms", "category_licence_word"),
        ("Photo by NC", "glued_code"),
        ("Photo bync", "element_run"),
    ],
)
def test_category_sites_name_the_category(tmp_path: Path, title: str, site: str) -> None:
    entry = entry_of(tmp_path, categorised(title))
    assert entry["field"] == "categories" and title in entry["context"]
    assert entry["site"] == site


def test_title_refusal_keeps_its_site_instead_of_an_invalid_candidate(tmp_path: Path) -> None:
    page = commons(title="File:Photo NC 4.0.jpg")
    entry = entry_of(tmp_path, page)
    assert entry["reason"] == "multiple_license_claims"
    assert (entry["field"], entry["site"]) == ("title", "glued_code")
    assert "File:Photo NC 4.0.jpg" in entry["context"]


def test_policy_refusal_names_the_path_of_the_field(tmp_path: Path) -> None:
    entry = entry_of(tmp_path, rejected_page(Credit="Getty Images"))
    assert (entry["reason"], entry["site"]) == ("prohibited_metadata", "policy_word")
    assert entry["field"] == "imageinfo[0].extmetadata.Credit.value"
    assert "Getty" in entry["context"]
    page = commons()
    page["imageinfo"][0]["extmetadata"]["Brand"] = {"value": "x"}
    entry = entry_of(tmp_path, page)
    assert entry["field"] == "imageinfo[0].extmetadata.Brand" and entry["context"] == "Brand"


@pytest.mark.parametrize("field", ["Permission", "DeletionReason"])
def test_rights_field_refusals_name_the_field(tmp_path: Path, field: str) -> None:
    entry = entry_of(tmp_path, rejected_page(**{field: "Own work"}))
    assert entry["field"] == field and entry["context"] == "Own work"


def test_openverse_refusal_names_the_record_field(tmp_path: Path) -> None:
    record = {**openverse(), "title": "Basenji NC 4.0", "tags": [{"name": "dog"}]}
    report = c.collect(tmp_path, config().collector, prompts(), OpenverseReplay([record]))
    (entry,) = report["rejections"]
    assert entry["field"] == "title" and "Basenji NC 4.0" in entry["context"]
    nested = {**openverse(), "tags": [{"name": "NC"}]}
    report = c.collect(tmp_path, config().collector, prompts(), OpenverseReplay([nested]))
    assert report["rejections"][0]["field"] == "tags"


def test_a_refusal_without_a_scan_has_no_field(tmp_path: Path) -> None:
    entry = entry_of(tmp_path, rejected_page(UsageTerms="Something else"))
    assert entry["reason"] == "usage_terms_mismatch"
    assert (entry["field"], entry["context"]) == (None, None)


def test_list_valued_restrictions_are_reported_as_a_bounded_list(tmp_path: Path) -> None:
    page = commons()
    page["imageinfo"][0]["extmetadata"]["Restrictions"] = {
        "value": ["trademarked", "x" * 500, ["nested"]] + ["y"] * 100
    }
    entry = entry_of(tmp_path, page)
    restrictions = entry["rights"]["Restrictions"]
    assert restrictions[:2] == ["trademarked", "x" * c.EVIDENCE_TEXT]
    assert restrictions[2] is None and len(restrictions) == c.EVIDENCE_CATEGORIES


# ---------------------------------------------------------------------------------------------
# N-1: a jurisdiction port is an allowlisted code, never a licence element.
# ---------------------------------------------------------------------------------------------


def test_the_port_allowlist_has_no_licence_element_code() -> None:
    assert {"nc", "nd", "sa", "by", "cc", "pd", "zero"}.isdisjoint(c.PORTS)
    assert all(code == "scotland" or len(code) == 2 for code in c.PORTS)
    assert {"de", "uk", "scotland", "at", "pl", "fr"} <= c.PORTS


@pytest.mark.parametrize("element", ["nc", "nd", "sa", "by", "cc", "zz", "xx", "qq"])
@pytest.mark.parametrize("name", ["cc-by-3.0", "cc-by-sa-3.0", "cc-by-2.5", "cc-by-sa-2.0"])
def test_a_licence_element_or_unknown_code_is_not_a_port(name: str, element: str) -> None:
    with pytest.raises(ToolError, match="invalid_machine_license"):
        c.machine_identity(f"{name}-{element}")


@pytest.mark.parametrize("element", ["nc", "by", "cc", "zz"])
def test_license_identity_refuses_a_port_outside_the_allowlist(element: str) -> None:
    deed = f"https://creativecommons.org/licenses/by/3.0/{element}"
    with pytest.raises(ToolError, match="invalid_license"):
        c.license_identity("CC-BY-3.0", deed, element)


def test_a_listed_port_is_admitted_by_the_machine_name() -> None:
    assert c.machine_identity("CC-BY-SA-3.0-DE") == ("CC-BY-SA-3.0", "de")
    assert c.machine_identity("cc-by-2.5-scotland") == ("CC-BY-2.5", "scotland")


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
