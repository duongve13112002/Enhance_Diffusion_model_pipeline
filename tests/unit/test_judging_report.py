"""R-261: the three-verdict judging report (synthetic run folders, no model, no network).

Fail-closed allowlist invariant: only a driver row that is ``completed``, ``passed: true`` and
labelled ``passed`` (or unlabelled) is an automatic pass; a missing verdict is pending and never
a pass; a verdict file counts only when it names this run's ``report_digest``, known case ids
(each once) and allowlisted values; every text on the page is escaped.
"""

from __future__ import annotations

import copy
import hashlib
import html
import json
import re
from collections.abc import Callable
from dataclasses import replace
from html.parser import HTMLParser
from pathlib import Path
from typing import Any

import pytest
import yaml
from hypothesis import given, settings
from hypothesis import strategies as st
from pydantic import ValidationError

from image_correction.generation_pipeline import StageReviewError, _incident_terminal
from image_correction.judging_report import (
    AGENT_VERDICTS_SCHEMA,
    CANVAS_LABEL,
    CASES_SCHEMA,
    LEGACY_AGENT_VERDICTS_SCHEMA,
    LEGACY_USER_VERDICTS_SCHEMA,
    MAX_NOTE_CHARACTERS,
    MODEL_MEMORY_LABEL,
    USER_VERDICTS_SCHEMA,
    Automatic,
    Case,
    JudgingProfile,
    Report,
    ReportError,
    Verdict,
    _read_case_file,
    automatic_verdict,
    build_report,
    export_document,
    load_profile,
    report_digest,
    summarise,
)
from image_correction.judging_report_html import render_page
from scripts.r3_e2e.run_generation_e2e import _label_fields
from tests.unit.generation_pipeline_doubles import ROOT

PROFILE_PATH = ROOT / "configs" / "evaluation" / "r3-judging-report.example.yaml"
CLI = ROOT / "scripts" / "r3_e2e" / "judging_report.py"


def profile(**top: Any) -> JudgingProfile:
    loaded = load_profile(PROFILE_PATH.read_bytes())
    return loaded.model_copy(update=top) if top else loaded


# --- a synthetic run folder ------------------------------------------------------------------


def row_pass(wall: float = 10.0, **extra: Any) -> dict[str, Any]:
    return {
        "status": "completed",
        "pipeline_passed": True,
        "deliverable_label": "passed",
        "deliverable_reason_codes": [],
        "caps": [],
        "reason_code": None,
        "driver_wall_seconds": wall,
        "deliverable_file": "deliverable.png",
        "candidate_files": ["candidates/candidate-0.png"],
        "generation": {},
        "correction": None,
        **extra,
    }


def row_fail(wall: float = 10.0, **extra: Any) -> dict[str, Any]:
    values: dict[str, Any] = {
        "pipeline_passed": False,
        "deliverable_label": "not_met",
        "deliverable_reason_codes": ["requirement_unmet"],
        "deliverable_file": None,
        **extra,
    }
    return row_pass(wall, **values)


def row_review(wall: float = 10.0) -> dict[str, Any]:
    return row_pass(
        wall,
        pipeline_passed=False,
        deliverable_label="awaiting_review",
        deliverable_reason_codes=["review_pending"],
        deliverable_file=None,
    )


def make_run(root: Path, rows: dict[str, dict[str, Any] | None], name: str = "run-a") -> Path:
    run = root / "runs" / name
    for case_id, row in rows.items():
        case_dir = run / case_id
        (case_dir / "candidates").mkdir(parents=True)
        (case_dir / "candidates" / "candidate-0.png").write_bytes(b"png")
        (case_dir / "deliverable.png").write_bytes(b"png")
        if row is not None:
            (case_dir / "terminal.json").write_text(json.dumps(row), encoding="utf-8")
    return run


def cases_doc(entries: list[dict[str, Any]]) -> bytes:
    return json.dumps({"schema": CASES_SCHEMA, "cases": entries}).encode("utf-8")


def case_entry(case_id: str, flow: str = "generation", **extra: Any) -> dict[str, Any]:
    return {"case_id": case_id, "flow": flow, **extra}


def verdicts_doc(
    report: Report, kind: str, entries: list[dict[str, Any]], reviewer: str = "pm"
) -> bytes:
    document: dict[str, Any] = {
        "schema": USER_VERDICTS_SCHEMA if kind == "user" else AGENT_VERDICTS_SCHEMA,
        "run_id": report.run_id,
        "report_digest": report.report_digest,
        "verdicts": entries,
    }
    if kind == "agent":
        document["reviewer"] = reviewer
    return json.dumps(document).encode("utf-8")


def verdict(case_id: str, value: str, **extra: Any) -> dict[str, Any]:
    return {"case_id": case_id, "verdict": value, **extra}


def three_verdict_run(root: Path) -> tuple[Path, bytes]:
    run = make_run(
        root,
        {
            "g1": row_pass(),
            "g2": row_pass(),
            "g3": row_review(),
            "g4": row_pass(),
            "e1": row_fail(unverified_reason=None),
            "c1": row_pass(),
        },
    )
    cases = cases_doc(
        [
            case_entry("g1", prompt="một con mèo"),
            case_entry("g2"),
            case_entry("g3"),
            case_entry("g4"),
            case_entry("e1", "edit"),
            case_entry("c1", "generate_edit", labels=[CANVAS_LABEL]),
        ]
    )
    return run, cases


def three_verdict_report(root: Path) -> Report:
    run, cases = three_verdict_run(root)
    first = build_report(run, profile(), hardware="h200", cases_data=cases)
    agent = verdicts_doc(
        first, "agent", [verdict("g1", "fail", note="mèo sai"), verdict("g4", "pass")]
    )
    user = verdicts_doc(
        first,
        "user",
        [
            verdict("g2", "fail", criteria={"T4": "fail"}),
            verdict("g3", "pass"),
            verdict("g4", "pass", criteria={"T4": "pass", "T7": "pass"}),
            verdict("c1", "pass", criteria={"T4": "pass"}),
        ],
    )
    return build_report(
        run, profile(), hardware="h200", cases_data=cases, agent_data=agent, user_data=user
    )


# --- an HTML reader --------------------------------------------------------------------------


class Page(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.tags: list[tuple[str, dict[str, str | None]]] = []
        self.rows: dict[str, list[dict[str, Any]]] = {}
        self.form: dict[str, dict[str, Any]] = {}
        self._row: str | None = None
        self._cell: dict[str, Any] | None = None
        self._select: str | None = None
        self._textarea = False
        self.headings: list[tuple[str, int]] = []
        self._heading: str | None = None

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        attributes = dict(attrs)
        self.tags.append((tag, attributes))
        if tag == "h2":
            self._heading = ""
            self.headings.append(("", len(self.tags)))
        if tag == "tr" and "data-case" in attributes:
            self._row = str(attributes["data-case"])
            self.rows.setdefault(self._row, [])
            self.form[self._row] = {"radio": "", "criteria": {}, "note": ""}
            self.headings[-1] = (self.headings[-1][0], self.headings[-1][1])
        if tag == "td" and self._row is not None:
            self._cell = {"class": attributes.get("class", ""), "spans": [], "text": ""}
            self.rows[self._row].append(self._cell)
        if tag == "span" and self._cell is not None:
            self._cell["spans"].append(attributes.get("class", ""))
        is_radio = tag == "input" and attributes.get("type") == "radio"
        if self._row is not None and is_radio and "checked" in attributes:
            self.form[self._row]["radio"] = attributes["value"]
        if self._row is not None and tag == "select":
            self._select = str(attributes["data-criterion"])
        chosen = tag == "option" and "selected" in attributes and attributes["value"]
        if self._row is not None and self._select is not None and chosen:
            self.form[self._row]["criteria"][self._select] = attributes["value"]
        if tag == "textarea":
            self._textarea = True

    def handle_endtag(self, tag: str) -> None:
        if tag == "h2":
            self._heading = None
        if tag == "tr":
            self._row = None
            self._cell = None
        if tag == "select":
            self._select = None
        if tag == "textarea":
            self._textarea = False

    def handle_data(self, data: str) -> None:
        if self._heading is not None:
            self.headings[-1] = (self.headings[-1][0] + data, self.headings[-1][1])
        if self._cell is not None:
            self._cell["text"] += data
        if self._textarea and self._row is not None:
            self.form[self._row]["note"] += data


def parse(report: Report) -> tuple[str, Page]:
    page = render_page(report)
    reader = Page()
    reader.feed(page)
    return page, reader


# --- the profile -----------------------------------------------------------------------------


def test_the_committed_profile_holds_the_r261_values() -> None:
    loaded = profile()
    assert loaded.min_jobs_per_flow == 30
    assert loaded.gate_hardware == ["l40s"]
    targets = loaded.targets
    assert (
        targets.t1_intent_min_percent,
        targets.t2_max_false_pass,
        targets.t3_agreement_min_percent,
        targets.t4_preservation_min_percent,
        targets.t5_cultural_min_percent,
        targets.t6_max_messy_drop_points,
        targets.t7_max_leaks,
        targets.t9_max_review_required,
    ) == (90, 1, 85, 80, 80, 10, 0, 0)
    h200 = loaded.latency.hardware["h200"]
    assert (h200.generation_seconds, h200.edit_seconds, h200.generate_edit_seconds) == (30, 30, 40)
    assert h200.hard_limit_seconds == 60
    assert loaded.latency.hardware["l40s"] == h200
    assert loaded.report_locale == "vi"
    assert set(loaded.locale_labels) == {"en", "vi"}
    assert loaded.locale_labels["vi"].keys() == loaded.locale_labels["en"].keys()


def test_hardware_gate_badge_uses_selected_hardware(tmp_path: Path) -> None:
    run = make_run(tmp_path, {"g1": row_pass()})
    hardware = {"alternate": profile().latency.hardware["h200"]}
    chosen = profile(gate_hardware=["alternate"])
    chosen = chosen.model_copy(
        update={"latency": chosen.latency.model_copy(update={"hardware": hardware})}
    )
    report = build_report(run, chosen, hardware="alternate")
    assert report.is_gate
    assert "Cổng (ALTERNATE)" in render_page(report)


def _without(path: tuple[str, ...]) -> bytes:
    raw = yaml.safe_load(PROFILE_PATH.read_text(encoding="utf-8"))
    node = raw
    for key in path[:-1]:
        node = node[key]
    del node[path[-1]]
    return yaml.safe_dump(raw).encode("utf-8")


@pytest.mark.parametrize(
    "path",
    [
        ("schema",),
        ("min_jobs_per_flow",),
        ("gate_hardware",),
        ("targets",),
        ("targets", "t1_intent_min_percent"),
        ("targets", "t2_max_false_pass"),
        ("targets", "t3_agreement_min_percent"),
        ("targets", "t6_max_messy_drop_points"),
        ("targets", "t9_max_review_required"),
        ("latency", "percentile"),
        ("latency", "hardware", "h200", "generate_edit_seconds"),
        ("latency", "hardware", "h200", "hard_limit_seconds"),
        ("report_locale",),
        ("locale_labels",),
        ("locale_labels", "vi"),
        ("locale_labels", "vi", "report_heading"),
        ("locale_labels", "en", "message_bad"),
    ],
)
def test_a_profile_missing_a_key_is_refused(path: tuple[str, ...]) -> None:
    with pytest.raises(ReportError) as refused:
        load_profile(_without(path))
    assert refused.value.code == "profile_invalid"


def _changed(path: tuple[str, ...], value: Any) -> bytes:
    raw = yaml.safe_load(PROFILE_PATH.read_text(encoding="utf-8"))
    node = raw
    for key in path[:-1]:
        node = node[key]
    node[path[-1]] = value
    return yaml.safe_dump(raw).encode("utf-8")


@pytest.mark.parametrize(
    ("path", "value"),
    [
        (("targets", "t1_intent_min_percent"), 101),
        (("targets", "t1_intent_min_percent"), -1),
        (("targets", "t1_intent_min_percent"), "90"),
        (("targets", "t2_max_false_pass"), True),
        (("targets", "t2_max_false_pass"), -1),
        (("min_jobs_per_flow"), 0),
        (("gate_hardware",), ["tpu"]),
        (("latency", "percentile"), 0),
        (("latency", "hardware", "h200", "generation_seconds"), 0),
        (("latency", "hardware", "h200", "extra"), 1),
        (("schema",), "other"),
        (("report_locale",), "unconfigured"),
        (("report_locale",), False),
        (("locale_labels",), {}),
        (("locale_labels", "vi"), {}),
        (("locale_labels", "vi", "flow_edit"), False),
        (("locale_labels", "en", "flow_edit"), ""),
        (("locale_labels", "en", "flow_edit"), "  "),
        (("locale_labels", "en", "flow_edit"), "line\nheading"),
        (("locale_labels", "en", "flow_edit"), "nul\x00heading"),
        (("locale_labels", "en", "flow_edit"), "\ud800"),
        (("locale_labels", "en", "unknown_slot"), "heading"),
        (("locale_labels", "en", "report_heading"), "Missing required field"),
        (("locale_labels", "en", "report_heading"), "{run_id} {unknown}"),
        (("locale_labels", "vi", "message_note_too_long"), "{case_id!r}"),
        (("locale_labels", "vi", "message_note_too_long"), "{case_id.__class__}"),
        (("locale_labels", "vi", "message_note_too_long"), "{case_id[0]}"),
        (("locale_labels", "vi", "message_note_too_long"), "{case_id:>10000000}"),
        (("locale_labels", "vi", "message_note_too_long"), "{case_id:{width}}"),
        (("locale_labels", "vi", "message_note_too_long"), "{{case_id}}"),
        (("locale_labels", "vi", "message_note_too_long"), "{} {case_id}"),
    ],
)
def test_a_profile_with_an_invalid_value_is_refused(
    path: tuple[str, ...] | str, value: Any
) -> None:
    keys = (path,) if isinstance(path, str) else path
    with pytest.raises(ReportError):
        load_profile(_changed(keys, value))


def test_a_profile_refuses_even_an_inactive_table_with_an_invalid_language_tag() -> None:
    labels = profile().locale_labels
    with pytest.raises(ReportError, match="profile_invalid"):
        load_profile(_changed(("locale_labels",), {**labels, '"><img src=x>': labels["en"]}))


def test_the_selected_locale_is_a_configurable_tag_and_every_override_reaches_the_report() -> None:
    raw = profile().model_dump(by_alias=True)
    raw["report_locale"] = "en-CA"
    raw["locale_labels"]["en-CA"] = {
        **raw["locale_labels"]["en"],
        "report_heading": "{run_id} — configured heading",
        "metric_t2_detail": "Waiting {waiting}, reasons missing {unreasoned}",
        "export_button": "Configured export",
        "verdict_accessible": "{verdict} selection for {case_id}",
        "message_bad": "Configured JSON message",
    }
    tuned = load_profile(yaml.safe_dump(raw).encode("utf-8"))
    report = summarise("r", "h200", "d" * 64, tuned, (_case(0, "pass", None),), None, False)
    page, parsed = parse(report)
    assert '<html lang="en-CA">' in page
    assert "<h1>r — configured heading</h1>" in page
    assert "Waiting 1, reasons missing 0" in page
    assert "Configured export" in page
    assert any(attrs.get("aria-label") == "Pass selection for c0" for _, attrs in parsed.tags)
    data = json.loads(page.split('id="report-data">')[1].split("</script>")[0])
    assert data["messages"]["bad"] == "Configured JSON message"


def test_a_non_default_profile_value_changes_the_verdict(tmp_path: Path) -> None:
    run = make_run(tmp_path, {f"g{i}": row_pass() for i in range(3)})
    base = build_report(run, profile(min_jobs_per_flow=1), hardware="h200")
    users = verdicts_doc(
        base, "user", [verdict("g0", "pass"), verdict("g1", "pass"), verdict("g2", "fail")]
    )

    def t1(minimum: int) -> str:
        loaded = profile(min_jobs_per_flow=1)
        targets = loaded.targets.model_copy(update={"t1_intent_min_percent": minimum})
        tuned = loaded.model_copy(update={"targets": targets})
        report = build_report(run, tuned, hardware="h200", user_data=users)
        return {m.code: m.status for m in report.flows[0].metrics}["T1"]

    # 2 of 3 is 66.7 %: the bound from the profile decides, not a constant in the source.
    assert t1(60) == "met" and t1(90) == "not_met"


# --- the automatic verdict -------------------------------------------------------------------


@pytest.mark.parametrize(
    ("row", "state"),
    [
        (row_pass(), "pass"),
        (row_pass(deliverable_label=None), "pass"),
        (row_fail(), "fail"),
        (row_review(), "unverified"),
        (row_pass(deliverable_label="unverified", pipeline_passed=False), "unverified"),
        (row_pass(pipeline_passed=False), "fail"),
        (row_pass(pipeline_passed="true"), "fail"),
        (row_pass(pipeline_passed=None), "fail"),
        (row_pass(deliverable_label="not_edited"), "fail"),
        (row_pass(status="failed"), "fail"),
        (row_pass(status="deadline_not_terminal_job"), "fail"),
        (row_pass(status="evidence_incomplete"), "no_result"),
        (row_pass(status="skipped_run_deadline"), "no_result"),
        (row_pass(status="submit_refused"), "no_result"),
        (row_pass(status="service_error"), "no_result"),
        ({"case_id": "x"}, "no_result"),
        (None, "no_result"),
        ("not a row", "no_result"),
    ],
)
def test_only_a_completed_passed_unlabelled_or_passed_row_is_an_automatic_pass(
    tmp_path: Path, row: Any, state: str
) -> None:
    assert automatic_verdict(tmp_path, "x", row).state == state


# --- three verdicts, agreement, false pass, pending ---------------------------------------


def test_three_verdicts_render_and_count_agreement_and_false_pass(tmp_path: Path) -> None:
    report = three_verdict_report(tmp_path)
    page, reader = parse(report)
    agreement = report.agreement
    # judged cases: g2 (auto pass, user fail), g3 (unverified, user pass), g4 and the canvas c1
    # (both agree; decision 493 leaves a canvas case out of the main T4 only).
    assert (agreement.pairs, agreement.agree, agreement.false_pass) == (4, 2, 1)
    assert (agreement.agent_pairs, agreement.agent_agree) == (1, 1)
    assert "2/4" in page
    # g1: automatic pass, PM fail, no user verdict: three distinct cells, user still pending.
    cells = reader.rows["g1"]
    assert "auto" in cells[2]["class"] and "pass" in cells[2]["class"]
    assert cells[3]["class"] == "agent" and "b fail" in cells[3]["spans"]
    assert cells[4]["class"] == "user"
    assert reader.form["g1"]["radio"] == ""
    # T1, T2 and T3 of g1 are pending, not pass.
    assert [cell["class"] for cell in cells[5:8]] == ["t pending"] * 3
    # g3: missed pass is a disagreement, and its review shows in T9.
    assert reader.rows["g3"][7]["class"] == "t fail"
    assert reader.rows["g3"][13]["class"] == "t fail"


def test_a_missing_pm_file_shows_pending_cells(tmp_path: Path) -> None:
    run, cases = three_verdict_run(tmp_path)
    plain = build_report(run, profile(), hardware="h200", cases_data=cases)
    page, reader = parse(plain)
    assert "chưa có tệp PM/agent" in page
    assert "b pending" in reader.rows["g1"][3]["spans"]


def test_the_pm_verdict_never_changes_a_flow_metric(tmp_path: Path) -> None:
    run, cases = three_verdict_run(tmp_path)
    first = build_report(run, profile(), hardware="h200", cases_data=cases)
    user = verdicts_doc(first, "user", [verdict("g2", "fail"), verdict("g4", "pass")])
    without = build_report(run, profile(), hardware="h200", cases_data=cases, user_data=user)
    agent = verdicts_doc(first, "agent", [verdict(c, "pass") for c in ("g1", "g2", "g3", "g4")])
    with_pm = build_report(
        run, profile(), hardware="h200", cases_data=cases, user_data=user, agent_data=agent
    )
    assert without.flows == with_pm.flows
    assert without.agreement.pairs == with_pm.agreement.pairs


def test_nothing_judged_is_pending_never_met(tmp_path: Path) -> None:
    run = make_run(tmp_path, {f"g{i}": row_pass() for i in range(30)})
    report = build_report(run, profile(), hardware="h200")
    flow = report.flows[0]
    assert flow.flow == "generation" and flow.total == 30
    assert flow.status == "pending"
    statuses = {m.code: m.status for m in flow.metrics}
    for code in ("T1", "T2", "T3", "T4", "T5", "T6", "T7"):
        assert statuses[code] in {"pending", "na"}
    assert "met" not in {m.status for m in flow.metrics if m.code in {"T1", "T2", "T3", "T4", "T7"}}


def _full_flow(tmp_path: Path, count: int = 30) -> tuple[Path, bytes, Report]:
    ids = [f"g{i:02d}" for i in range(count)]
    run = make_run(tmp_path, {case_id: row_pass() for case_id in ids})
    cases = cases_doc(
        [case_entry(c, cohort="clean" if i % 2 == 0 else "messy") for i, c in enumerate(ids)]
    )
    first = build_report(run, profile(), hardware="h200", cases_data=cases)
    return run, cases, first


def test_a_fully_judged_flow_at_the_thresholds_is_met(tmp_path: Path) -> None:
    run, cases, first = _full_flow(tmp_path)
    entries = [
        verdict(f"g{i:02d}", "pass", criteria={"T4": "pass", "T5": "na", "T7": "pass"})
        for i in range(30)
    ]
    report = build_report(
        run,
        profile(),
        hardware="h200",
        cases_data=cases,
        user_data=verdicts_doc(first, "user", entries),
    )
    flow = report.flows[0]
    assert {m.code: m.status for m in flow.metrics} == {
        "T1": "met",
        "T2": "met",
        "T3": "met",
        "T4": "met",
        "T5": "na",
        "T6": "met",
        "T7": "met",
        "T8": "met",
        "T9": "met",
    }
    assert flow.status == "met"


def test_judging_runbook_hardware_matches_supplied_profile() -> None:
    readme = (CLI.parent / "README.md").read_text(encoding="utf-8")
    command = next(line for line in readme.splitlines() if f"r3_e2e/{CLI.name} --" in line)
    hardware = command.split("--hardware ", 1)[1].split()[0]
    assert [hardware] == profile().gate_hardware, "Runbook must select the supplied gate"


@pytest.mark.parametrize("flow_name", ["generation", "edit", "generate_edit"])
def test_pre_candidate_review_from_driver_fails_t9_and_flow(tmp_path: Path, flow_name: str) -> None:
    # Use the incident's real terminal classification and the driver's real no-image projection.
    incident = StageReviewError("likeness_unverified")
    job_state, reason = _incident_terminal(
        cancelled=False,
        deadline=False,
        shutdown=False,
        failure=None,
        review=incident.code,
        candidates=0,
    )
    loaded = profile()
    ids = [f"g{i:02d}" for i in range(loaded.min_jobs_per_flow)]
    rows = {case_id: row_pass() for case_id in ids}
    rows[ids[0]] = {
        "status": job_state.value,
        "state": job_state.value,
        "reason_code": reason,
        "pipeline_passed": None,
        "generation": None,
        "driver_wall_seconds": 10.0,
        **_label_fields(None),
    }
    run = make_run(tmp_path, rows)
    cases = cases_doc(
        [
            case_entry(case_id, flow_name, cohort="clean" if i % 2 == 0 else "messy")
            for i, case_id in enumerate(ids)
        ]
    )
    initial = build_report(run, loaded, hardware="l40s", cases_data=cases)
    entries = [
        verdict(
            case_id,
            "pass" if i else "fail",
            criteria={"T4": "pass", "T5": "na", "T7": "pass"},
        )
        for i, case_id in enumerate(ids)
    ]
    report = build_report(
        run,
        loaded,
        hardware="l40s",
        cases_data=cases,
        user_data=verdicts_doc(initial, "user", entries),
    )
    flow = next(flow for flow in report.flows if flow.flow == flow_name)
    t9 = next(metric for metric in flow.metrics if metric.code == "T9")
    assert (t9.value, t9.status) == ("1", "not_met"), "A no-image review must block T9"
    assert flow.status == "not_met"
    review_case = report.cases[0]
    assert review_case.automatic.state == "fail"
    assert review_case.automatic.final_image is None
    assert review_case.user is not None and review_case.user.verdict == "fail"
    _, reader = parse(report)
    assert reader.rows[ids[0]][13]["class"] == "t fail"


@pytest.mark.parametrize(
    ("status", "job_state", "label", "expected", "cell"),
    [
        ("completed", None, "awaiting_review", "1", "fail"),
        ("needs_review", "needs_review", "awaiting_review", "1", "fail"),
        ("needs_review", None, "unverified", "1", "fail"),
        ("awaiting_selection", "awaiting_selection", None, "1", "fail"),
        ("deadline_not_terminal", "awaiting_selection", None, "1", "fail"),
        ("evidence_incomplete", "needs_review", None, "1", "fail"),
        ("awaiting_plan_review", "awaiting_plan_review", None, "1", "fail"),
        ("awaiting_route_authorization", "awaiting_route_authorization", None, "1", "fail"),
        ("awaiting_candidate_review", "awaiting_candidate_review", None, "1", "fail"),
        ("awaiting_plan_review", None, None, "1", "fail"),
        ("deadline_not_terminal", "awaiting_route_authorization", None, "1", "fail"),
        ("completed_unverified", None, "unverified", "0", "pass"),
        ("failed", "failed", None, "0", "pass"),
        ("evidence_incomplete", "completed", "unverified", "0", "pending"),
        ("evidence_incomplete", "awaiting_unknown_review", None, "0", "pending"),
        (None, None, None, "0", "pending"),
    ],
)
def test_t9_review_evidence_counts_once(
    tmp_path: Path,
    status: str | None,
    job_state: str | None,
    label: str | None,
    expected: str,
    cell: str,
) -> None:
    row = {
        "status": status,
        "state": job_state,
        "pipeline_passed": False,
        "unverified_reason": None,
    }
    if label is not None:
        row["deliverable_label"] = label
    report = build_report(make_run(tmp_path, {"g1": row}), profile(), hardware="l40s")
    edit = next(flow for flow in report.flows if flow.flow == "edit")
    t9 = next(metric for metric in edit.metrics if metric.code == "T9")
    assert t9.value == expected, "Each case contributes at most one explicit review"
    _, reader = parse(report)
    assert reader.rows["g1"][13]["class"] == f"t {cell}"


def test_two_false_passes_break_t2_and_one_does_not(tmp_path: Path) -> None:
    run, cases, first = _full_flow(tmp_path)

    def statuses(failures: int) -> dict[str, str]:
        entries = [
            verdict(
                f"g{i:02d}",
                "fail" if i < failures else "pass",
                criteria={"T4": "pass", "T5": "na", "T7": "pass"},
            )
            for i in range(30)
        ]
        report = build_report(
            run,
            profile(),
            hardware="h200",
            cases_data=cases,
            user_data=verdicts_doc(first, "user", entries),
        )
        return {m.code: m.status for m in report.flows[0].metrics}

    assert statuses(1)["T2"] == "met"
    assert statuses(2)["T2"] == "not_met"
    # 28/30 = 93.3 % intent and 93.3 % agreement still meet the bounds; 26/30 = 86.7 % does not.
    assert statuses(2)["T1"] == "met"
    assert statuses(4)["T1"] == "not_met" and statuses(4)["T3"] == "met"


def test_a_non_pass_without_reasons_breaks_t2_even_when_every_pass_is_judged(
    tmp_path: Path,
) -> None:
    def t2(reasons: list[str]) -> tuple[str, str]:
        ids = [f"g{i:02d}" for i in range(31)]
        rows = {case_id: row_pass() for case_id in ids[:30]}
        rows[ids[30]] = row_fail(deliverable_reason_codes=reasons)
        run = make_run(tmp_path / str(len(reasons)), rows)
        cases = cases_doc([case_entry(case_id) for case_id in ids])
        first = build_report(run, profile(), hardware="h200", cases_data=cases)
        entries = [
            verdict(case_id, "pass", criteria={"T4": "pass", "T5": "na", "T7": "pass"})
            for case_id in ids[:30]
        ]
        report = build_report(
            run,
            profile(),
            hardware="h200",
            cases_data=cases,
            user_data=verdicts_doc(first, "user", entries),
        )
        metric = next(m for m in report.flows[0].metrics if m.code == "T2")
        return metric.status, metric.detail

    # Every automatic pass is judged and passed, so only the reasonless non-pass can fail T2.
    assert t2([]) == ("not_met", "1 không lý do; 0 chờ")
    assert t2(["requirement_unmet"]) == ("met", "0 không lý do; 0 chờ")


def test_too_few_jobs_never_reach_met(tmp_path: Path) -> None:
    run, cases, first = _full_flow(tmp_path, count=29)
    entries = [
        verdict(f"g{i:02d}", "pass", criteria={"T4": "pass", "T5": "na", "T7": "pass"})
        for i in range(29)
    ]
    report = build_report(
        run,
        profile(),
        hardware="h200",
        cases_data=cases,
        user_data=verdicts_doc(first, "user", entries),
    )
    flow = report.flows[0]
    assert flow.status == "pending"
    assert {m.status for m in flow.metrics} <= {"pending", "na"}
    assert "Thiếu job: 29/30" in render_page(report)


def test_the_messy_drop_is_measured_in_points(tmp_path: Path) -> None:
    run, cases, first = _full_flow(tmp_path)

    def t6(messy_failures: int) -> str:
        messy = [i for i in range(30) if i % 2 == 1][:messy_failures]
        entries = [
            verdict(
                f"g{i:02d}",
                "fail" if i in messy else "pass",
                criteria={"T4": "pass", "T5": "na", "T7": "pass"},
            )
            for i in range(30)
        ]
        report = build_report(
            run,
            profile(),
            hardware="h200",
            cases_data=cases,
            user_data=verdicts_doc(first, "user", entries),
        )
        return {m.code: m.status for m in report.flows[0].metrics}["T6"]

    # 15 clean (all pass) against 15 messy: 1 failure = 6.7 points, 2 = 13.3 points (> 10).
    assert t6(0) == "met" and t6(1) == "met" and t6(2) == "not_met"


def test_latency_uses_the_profile_percentile_and_the_hardware_row(tmp_path: Path) -> None:
    ids = [f"g{i:02d}" for i in range(30)]

    def t8(slow: int, hardware: str = "h200") -> tuple[str, str]:
        rows = {c: row_pass(45.0 if i < slow else 10.0) for i, c in enumerate(ids)}
        run = make_run(tmp_path / f"{slow}-{hardware}", rows)
        report = build_report(run, profile(), hardware=hardware)
        metric = {m.code: m for m in report.flows[0].metrics}["T8"]
        return metric.status, metric.threshold

    # nearest-rank p95 of 30 is the 29th value: one slow job is outside it, two are inside.
    assert t8(1)[0] == "met"
    assert t8(2)[0] == "not_met"
    assert t8(0)[1] == "p95 ≤ 30 s"
    assert t8(0, "8gb")[1] == "p95 ≤ 180 s"


def test_a_hard_limit_breach_and_a_deadline_status_fail_t8(tmp_path: Path) -> None:
    ids = [f"g{i:02d}" for i in range(30)]
    rows = {c: row_pass(10.0) for c in ids}
    rows["g00"] = row_pass(61.0)
    run = make_run(tmp_path, rows)
    metric = {m.code: m for m in build_report(run, profile(), hardware="h200").flows[0].metrics}[
        "T8"
    ]
    assert metric.status == "not_met" and "1 > 60 s" in metric.detail
    rows = {c: row_pass(10.0) for c in ids}
    rows["g00"] = row_pass(10.0, status="deadline_not_terminal_job")
    rows["g01"] = row_pass(10.0, status="deadline_not_terminal_job")
    run = make_run(tmp_path / "x", rows)
    assert {m.code: m for m in build_report(run, profile(), hardware="h200").flows[0].metrics}[
        "T8"
    ].status == "not_met"


def test_the_generate_edit_flow_proves_the_step_limit_from_its_total_or_stays_pending(
    tmp_path: Path,
) -> None:
    ids = [f"f{i:02d}" for i in range(30)]
    cases = cases_doc([case_entry(c, "generate_edit") for c in ids])

    def t8(rows: dict[str, dict[str, Any] | None], hardware: str = "h200") -> Any:
        run = make_run(tmp_path / f"{len(list(tmp_path.iterdir()))}", rows)
        report = build_report(run, profile(), hardware=hardware, cases_data=cases)
        return {m.code: m for m in report.flows[2].metrics}["T8"]

    assert t8({c: row_pass(35.0) for c in ids}).status == "met"
    assert t8({c: row_pass(41.0) for c in ids}).status == "not_met"
    mixed = {c: row_pass(10.0) for c in ids}
    mixed["f00"] = row_pass(65.0)
    pending = t8(mixed)
    assert pending.status == "pending" and "1 job có tổng > 60 s" in pending.detail
    assert t8({c: row_pass(500.0) for c in ids}, "8gb").status == "na"


def test_the_8gb_hardware_is_report_only(tmp_path: Path) -> None:
    run = make_run(tmp_path, {"g1": row_pass()})
    report = build_report(run, profile(), hardware="8gb")
    page = render_page(report)
    assert report.is_gate is False
    assert "Chỉ báo cáo (không phải cổng)" in page
    assert build_report(run, profile(), hardware="h200").is_gate is False
    assert render_page(build_report(run, profile(), hardware="l40s")).count("Cổng (L40S)") == 1
    historical = build_report(run, profile(gate_hardware=["h200"]), hardware="h200")
    assert render_page(historical).count("Cổng (H200)") == 1
    with pytest.raises(ReportError) as refused:
        build_report(run, profile(), hardware="tpu")
    assert refused.value.code == "hardware_unknown"


# --- the canvas arm --------------------------------------------------------------------------


def test_a_canvas_case_has_its_own_table_but_counts_in_its_flow(tmp_path: Path) -> None:
    report = three_verdict_report(tmp_path)
    canvas = report.canvas
    assert (canvas.total, canvas.automatic_pass, canvas.user_pass, canvas.judged) == (1, 1, 1, 1)
    assert canvas.preservation_pass == 1
    assert [flow.flow for flow in report.flows if flow.total] == [
        "generation",
        "edit",
        "generate_edit",
    ]
    ge = next(f for f in report.flows if f.flow == "generate_edit")
    assert (ge.total, ge.canvas_cases, ge.judged) == (1, 1, 1)
    # Decision 493 takes the canvas case out of the main T4 only: c1 is in the agreement count.
    assert report.agreement.pairs == 4
    t4 = next(m for m in ge.metrics if m.code == "T4")
    assert t4.status == "na" and "1 ca canvas tính riêng" in t4.detail
    page = render_page(report)
    assert page.count('data-case="c1"') == 1
    assert page.index('data-case="c1"') > page.index("Nhánh canvas")
    for case_id in ("g1", "g4", "e1"):
        assert page.index(f'data-case="{case_id}"') < page.index("Nhánh canvas")


def test_the_canvas_label_is_read_from_the_terminal_row_when_no_cases_file(tmp_path: Path) -> None:
    run = make_run(
        tmp_path,
        {
            "a": row_pass(labels=[CANVAS_LABEL]),
            "b": row_pass(canvas={"label": CANVAS_LABEL}),
            "c": row_pass(),
        },
    )
    report = build_report(run, profile(), hardware="h200")
    assert {c.case_id for c in report.cases if c.is_canvas} == {"a", "b"}
    assert (report.flows[0].total, report.flows[0].canvas_cases) == (3, 2)


def test_model_memory_cases_are_counted_apart_and_never_as_reference_verified(
    tmp_path: Path,
) -> None:
    run = make_run(
        tmp_path,
        {
            "a": row_pass(labels=[MODEL_MEMORY_LABEL]),
            "b": row_pass(),
            "c": row_pass(labels=[CANVAS_LABEL]),
        },
    )
    report = build_report(run, profile(), hardware="h200")
    assert MODEL_MEMORY_LABEL == "verified by model memory, no reference"
    assert {c.case_id for c in report.cases if c.is_model_memory} == {"a"}
    flow = report.flows[0]
    assert (flow.total, flow.model_memory_cases, flow.canvas_cases) == (3, 1, 1)
    page = render_page(report)
    assert MODEL_MEMORY_LABEL in page
    assert "1 ca mang nhãn" in page
    assert "không được tính là bằng chứng đó" in page
    other = make_run(tmp_path, {"b": row_pass()}, "run-b")
    assert MODEL_MEMORY_LABEL not in render_page(build_report(other, profile(), hardware="h200"))


def _canvas_run(tmp_path: Path, *, main: int = 30, canvas: int = 3) -> tuple[Path, bytes, Report]:
    rows = {f"g{i:02d}": row_pass() for i in range(main)}
    rows |= {f"k{i:02d}": row_pass() for i in range(canvas)}
    run = make_run(tmp_path, rows)
    entries = [case_entry(f"g{i:02d}") for i in range(main)]
    entries += [case_entry(f"k{i:02d}", labels=[CANVAS_LABEL]) for i in range(canvas)]
    cases = cases_doc(entries)
    return run, cases, build_report(run, profile(), hardware="h200", cases_data=cases)


def test_canvas_false_passes_and_leaks_still_gate_their_flow(tmp_path: Path) -> None:
    # The reviewer's probe: 30 judged passes plus 3 canvas auto passes the user failed, with leaks.
    run, cases, first = _canvas_run(tmp_path)
    entries = [
        verdict(f"g{i:02d}", "pass", criteria={"T4": "pass", "T5": "na", "T7": "pass"})
        for i in range(30)
    ]
    entries += [
        verdict(f"k{i:02d}", "fail", criteria={"T4": "fail", "T5": "na", "T7": "fail"})
        for i in range(3)
    ]
    report = build_report(
        run,
        profile(),
        hardware="h200",
        cases_data=cases,
        user_data=verdicts_doc(first, "user", entries),
    )
    flow = report.flows[0]
    metrics = {m.code: m for m in flow.metrics}
    assert (metrics["T2"].value, metrics["T2"].status) == ("3", "not_met")
    assert (metrics["T7"].value, metrics["T7"].status) == ("3", "not_met")
    assert metrics["T1"].value.startswith("30/33")  # the canvas cases are in the T1 denominator
    assert flow.status == "not_met"
    assert (report.canvas.false_pass, report.canvas.leaks) == (3, 3)
    assert report.agreement.false_pass == 3


def test_canvas_preservation_leaves_only_the_main_t4(tmp_path: Path) -> None:
    run, cases, first = _canvas_run(tmp_path)
    entries = [
        verdict(f"g{i:02d}", "pass", criteria={"T4": "pass", "T5": "na", "T7": "pass"})
        for i in range(30)
    ]
    entries += [
        verdict(f"k{i:02d}", "pass", criteria={"T4": "fail", "T5": "na", "T7": "pass"})
        for i in range(3)
    ]
    report = build_report(
        run,
        profile(),
        hardware="h200",
        cases_data=cases,
        user_data=verdicts_doc(first, "user", entries),
    )
    metrics = {m.code: m for m in report.flows[0].metrics}
    assert (metrics["T4"].value, metrics["T4"].status) == ("30/30 (100.0%)", "met")
    assert "3 ca canvas tính riêng" in metrics["T4"].detail
    assert metrics["T7"].status == "met" and metrics["T2"].status == "met"
    assert (report.canvas.preservation_pass, report.canvas.preservation_fail) == (0, 3)


# --- flows without a cases file --------------------------------------------------------------


def test_flows_are_derived_from_the_row_and_unknown_ones_are_listed(tmp_path: Path) -> None:
    run = make_run(
        tmp_path,
        {
            "g": row_pass(),
            "e": {**row_pass(), "unverified_reason": None},
            "ge": {**row_pass(), "correction": {"x": 1}},
            "u": {"status": "skipped_run_deadline"},
        },
    )
    report = build_report(run, profile(), hardware="h200")
    flows = {case.case_id: case.flow for case in report.cases}
    assert flows == {"g": "generation", "e": "edit", "ge": "generate_edit", "u": "unclassified"}
    assert report.unclassified == ("u",)
    assert "chưa biết luồng" in render_page(report)


def test_a_case_without_terminal_json_is_a_no_result_not_a_pass(tmp_path: Path) -> None:
    run = make_run(tmp_path, {"g1": None, "g2": row_pass()})
    report = build_report(
        run, profile(), hardware="h200", cases_data=cases_doc([case_entry("g1"), case_entry("g2")])
    )
    by_id = {c.case_id: c for c in report.cases}
    assert by_id["g1"].automatic.state == "no_result"
    assert by_id["g1"].automatic.reasons == ("terminal_unreadable",)


# --- verdict files ---------------------------------------------------------------------------


def test_a_verdict_file_of_another_run_or_changed_evidence_is_refused(tmp_path: Path) -> None:
    run, cases = three_verdict_run(tmp_path)
    first = build_report(run, profile(), hardware="h200", cases_data=cases)
    good = verdicts_doc(first, "user", [verdict("g2", "pass")])
    build_report(run, profile(), hardware="h200", cases_data=cases, user_data=good)
    document = json.loads(good)
    for key, value in (("report_digest", "0" * 64), ("run_id", "run-b")):
        changed = {**document, key: value}
        with pytest.raises(ReportError) as refused:
            build_report(
                run,
                profile(),
                hardware="h200",
                cases_data=cases,
                user_data=json.dumps(changed).encode(),
            )
        assert refused.value.code == "verdicts_bound_to_other_run"
    # Changing a terminal.json changes the digest, so the old file no longer binds.
    (run / "g2" / "terminal.json").write_text(json.dumps(row_fail()), encoding="utf-8")
    with pytest.raises(ReportError) as refused:
        build_report(run, profile(), hardware="h200", cases_data=cases, user_data=good)
    assert refused.value.code == "verdicts_bound_to_other_run"


@pytest.mark.parametrize(
    "mutate",
    [
        lambda d: d["verdicts"].append(d["verdicts"][0]),
        lambda d: d["verdicts"].append(verdict("unknown", "pass")),
        lambda d: d["verdicts"].append(verdict("g3", "PASS")),
        lambda d: d["verdicts"].append(verdict("g3", "pending")),
        lambda d: d["verdicts"].append(verdict("g3", "pass", criteria={"T1": "pass"})),
        lambda d: d["verdicts"].append(verdict("g3", "pass", criteria={"T4": "maybe"})),
        lambda d: d["verdicts"].append(verdict("g3", "pass", note="x" * 4001)),
        lambda d: d["verdicts"].append(verdict("g3", "pass", note="a\x00b")),
        lambda d: d["verdicts"].append(verdict("g3", "pass", extra=1)),
        lambda d: d.update(schema="judging-user-verdicts/3"),
        lambda d: d.update(extra=1),
        lambda d: d.pop("verdicts"),
    ],
)
def test_an_invalid_user_verdict_file_is_refused(
    tmp_path: Path, mutate: Callable[[dict[str, Any]], object]
) -> None:
    run, cases = three_verdict_run(tmp_path)
    first = build_report(run, profile(), hardware="h200", cases_data=cases)
    document = json.loads(verdicts_doc(first, "user", [verdict("g2", "pass")]))
    mutate(document)
    with pytest.raises(ReportError) as refused:
        build_report(
            run,
            profile(),
            hardware="h200",
            cases_data=cases,
            user_data=json.dumps(document).encode(),
        )
    assert refused.value.code == "user_verdicts_invalid"


def test_an_agent_file_needs_a_reviewer_and_is_not_a_user_file(tmp_path: Path) -> None:
    run, cases = three_verdict_run(tmp_path)
    first = build_report(run, profile(), hardware="h200", cases_data=cases)
    agent = json.loads(verdicts_doc(first, "agent", [verdict("g2", "pass")]))
    del agent["reviewer"]
    with pytest.raises(ReportError):
        build_report(
            run, profile(), hardware="h200", cases_data=cases, agent_data=json.dumps(agent).encode()
        )
    user_file = verdicts_doc(first, "user", [verdict("g2", "pass")])
    with pytest.raises(ReportError):
        build_report(run, profile(), hardware="h200", cases_data=cases, agent_data=user_file)


def test_an_invalid_cases_file_is_refused(tmp_path: Path) -> None:
    run, _ = three_verdict_run(tmp_path)
    for bad in (
        cases_doc([case_entry("g1"), case_entry("g1")]),
        cases_doc([case_entry("a<b")]),
        cases_doc([case_entry("g1", "sideways")]),
        cases_doc([case_entry("g1", cohort="dirty")]),
        b"{",
        json.dumps({"schema": "x", "cases": []}).encode(),
    ):
        with pytest.raises(ReportError) as refused:
            build_report(run, profile(), hardware="h200", cases_data=bad)
        assert refused.value.code == "cases_invalid"


# --- the export round trip -------------------------------------------------------------------


def test_the_export_json_round_trips_through_the_page(tmp_path: Path) -> None:
    run, cases = three_verdict_run(tmp_path)
    first = build_report(run, profile(), hardware="h200", cases_data=cases)
    wanted = {
        "g2": Verdict("fail", {"T4": "fail", "T7": "na"}, "ghi chú: <đỏ> & “xanh”"),
        "g4": Verdict("pass", {}, ""),
    }
    exported = json.dumps(export_document(first, wanted), ensure_ascii=False).encode("utf-8")
    loaded = build_report(run, profile(), hardware="h200", cases_data=cases, user_data=exported)
    by_id = {c.case_id: c for c in loaded.cases}
    assert by_id["g2"].user == wanted["g2"] and by_id["g4"].user == wanted["g4"]
    assert by_id["g3"].user is None and by_id["g1"].user is None
    # The page shows the loaded verdicts in its form, and the form's state exports the same file.
    _, reader = parse(loaded)
    state = {
        case_id: Verdict(f["radio"], f["criteria"], f["note"])  # type: ignore[arg-type]
        for case_id, f in reader.form.items()
        if f["radio"]
    }
    assert state == wanted
    assert export_document(loaded, state) == json.loads(exported)
    # Pending cases export nothing: a pending case can never be exported as a pass.
    assert {"g1", "g3", "e1", "c1"}.isdisjoint(state)


def test_english_and_vietnamese_share_scoring_evidence_and_export(tmp_path: Path) -> None:
    run, cases = three_verdict_run(tmp_path)
    vi = load_profile(PROFILE_PATH.read_bytes())
    en = load_profile(_changed(("report_locale",), "en"))
    base = build_report(run, vi, hardware="l40s", cases_data=cases)
    wanted = {
        "g2": Verdict("fail", {"T4": "fail", "T7": "na"}, "ghi chú <đỏ>"),
        "g4": Verdict("pass", {}, ""),
        "c1": Verdict("pass", {"T4": "pass"}, "canvas"),
    }
    exported = export_document(base, wanted)
    user_data = json.dumps(exported, ensure_ascii=False).encode("utf-8")
    agent_data = verdicts_doc(base, "agent", [verdict("g2", "pass", note="agent evidence")])

    def report(tuned: JudgingProfile) -> Report:
        return build_report(
            run,
            tuned,
            hardware="l40s",
            cases_data=cases,
            user_data=user_data,
            agent_data=agent_data,
        )

    vietnamese, english = report(vi), report(en)
    assert vietnamese.report_digest == english.report_digest == base.report_digest
    assert vietnamese.cases == english.cases
    assert vietnamese.agreement == english.agreement and vietnamese.canvas == english.canvas
    for left, right in zip(vietnamese.flows, english.flows, strict=True):
        assert (left.flow, left.status, left.total, left.judged) == (
            right.flow,
            right.status,
            right.total,
            right.judged,
        )
        assert [(m.code, m.status) for m in left.metrics] == [
            (m.code, m.status) for m in right.metrics
        ]
        assert [(m.value, m.threshold) for m in left.metrics if m.code not in {"T6", "T8"}] == [
            (m.value, m.threshold) for m in right.metrics if m.code not in {"T6", "T8"}
        ]

    vi_page, vi_parsed = parse(vietnamese)
    en_page, en_parsed = parse(english)
    assert (
        vi_page.split("<head>")[0].splitlines()[-1],
        en_page.split("<head>")[0].splitlines()[-1],
    ) == ('<html lang="vi">', '<html lang="en">')
    for page, parsed, texts, image_alt, note, accessible in (
        (
            vi_page,
            vi_parsed,
            ("Ba luồng", "Nhánh canvas", "Xuất JSON", "Cổng (L40S)", "thiếu job"),
            "Kết quả",
            "Ghi chú cho ca g2",
            "Ca g2, T4: Giữ nguyên phần không yêu cầu",
        ),
        (
            en_page,
            en_parsed,
            ("Three flows", "Canvas arm", "Export JSON", "Gate (L40S)", "too few jobs"),
            "Result",
            "Note for case g2",
            "Case g2, T4: Preservation of unrequested content",
        ),
    ):
        assert all(text in page for text in texts)
        assert any(tag == "img" and attrs.get("alt") == image_alt for tag, attrs in parsed.tags)
        assert any(
            tag == "textarea" and attrs.get("aria-label") == note for tag, attrs in parsed.tags
        )
        assert any(
            tag == "select" and attrs.get("aria-label") == accessible for tag, attrs in parsed.tags
        )
        assert "một con mèo" in page and "agent evidence" in page and "requirement_unmet" in page
        state = {
            case_id: Verdict(f["radio"], f["criteria"], f["note"])
            for case_id, f in parsed.form.items()
            if f["radio"]
        }
        assert export_document(english, state) == exported
    for text in (
        "Báo cáo chấm điểm",
        "Chưa chấm",
        "Người dùng",
        "ca canvas tính riêng",
        " thiếu job",
    ):
        assert text not in en_page
    assert all(
        text in en_page
        for text in ("Not judged", "1 canvas case(s) counted separately", "no applicable cases")
    )
    en_data = json.loads(en_page.split('id="report-data">')[1].split("</script>")[0])
    vi_data = json.loads(vi_page.split('id="report-data">')[1].split("</script>")[0])
    assert en_data["messages"]["bad"] == "The file is not valid JSON."
    assert vi_data["messages"]["bad"] == "Tệp không phải JSON hợp lệ."
    assert en_data["messages"].keys() == vi_data["messages"].keys()
    assert {key: value for key, value in en_data.items() if key != "messages"} == {
        key: value for key, value in vi_data.items() if key != "messages"
    }


def test_the_page_script_uses_the_same_schema_and_keys_as_the_python_export(tmp_path: Path) -> None:
    report = three_verdict_report(tmp_path)
    page = render_page(report)
    data = json.loads(page.split('id="report-data">')[1].split("</script>")[0])
    assert data["user_schema"] == USER_VERDICTS_SCHEMA
    assert data["run_id"] == report.run_id and data["report_digest"] == report.report_digest
    script = page.split("<script>")[1]
    for key in (
        "schema",
        "run_id",
        "report_digest",
        "verdicts",
        "case_id",
        "verdict",
        "criteria",
        "note",
    ):
        assert key in script


# --- escaping and no network -----------------------------------------------------------------

HOSTILE = [
    "<script>alert(1)</script>",
    '"><img src=x onerror=alert(1)>',
    "</script><script>alert(2)</script>",
    "'; alert(3); '",
    "<svg onload=alert(4)>",
]


def test_every_input_text_is_escaped_and_the_page_has_no_network_reference(tmp_path: Path) -> None:
    run = make_run(
        tmp_path,
        {
            "g1": row_pass(
                deliverable_reason_codes=[HOSTILE[4]],
                caps=[HOSTILE[3]],
                status="completed",
                deliverable_label="passed",
            ),
            "g2": row_fail(deliverable_reason_codes=[HOSTILE[1]], reason_code=HOSTILE[0]),
        },
    )
    cases = cases_doc(
        [
            case_entry("g1", prompt=HOSTILE[0], labels=[HOSTILE[1], HOSTILE[2]]),
            case_entry("g2", prompt=HOSTILE[2]),
        ]
    )
    first = build_report(run, profile(), hardware="h200", cases_data=cases)
    agent = verdicts_doc(
        first, "agent", [verdict("g1", "fail", note=HOSTILE[1])], reviewer=HOSTILE[0]
    )
    user = verdicts_doc(first, "user", [verdict("g2", "fail", note=HOSTILE[2])])
    report = build_report(
        run, profile(), hardware="h200", cases_data=cases, agent_data=agent, user_data=user
    )
    page, reader = parse(report)
    for text in HOSTILE:
        assert text not in page
    assert "&lt;script&gt;alert(1)&lt;/script&gt;" in page
    # Exactly the data block and the fixed script; no inline event handler, no external reference.
    assert [attrs.get("type") for tag, attrs in reader.tags if tag == "script"] == [
        "application/json",
        None,
    ]
    assert not [name for _, attrs in reader.tags for name in attrs if name.startswith("on")]
    for forbidden in (
        "http://",
        "https://",
        "<link",
        "<iframe",
        "<form",
        "@import",
        "url(",
        "<base",
    ):
        assert forbidden not in page
    for tag, attrs in reader.tags:
        if tag == "img":
            assert not str(attrs["src"]).startswith(("http", "//", "data:", "javascript:"))
    data = json.loads(page.split('id="report-data">')[1].split("</script>")[0])
    assert data["run_id"] == "run-a"


def test_a_data_block_cannot_close_its_script() -> None:
    hostile = "r</script><b>&"
    report = summarise(hostile, "h200", "d" * 64, profile(), (_case(0, "pass", None),), None, False)
    page = render_page(report)
    assert page.count("</script>") == 2
    assert hostile not in page
    data = json.loads(page.split('id="report-data">')[1].split("</script>")[0])
    assert data["run_id"] == hostile


def test_configured_labels_and_interpolated_values_are_escaped_in_html_and_json() -> None:
    raw = profile().model_dump(by_alias=True)
    hostile = '"><img src=x onerror=alert(1)></script><script>alert(2)</script>&'
    labels = raw["locale_labels"]["vi"]
    labels.update(
        {
            "report_heading": hostile + " {run_id}",
            "note": hostile,
            "note_accessible": hostile + " {case_id}",
            "image_result": hostile,
            "metric_t2_detail": hostile + " {unreasoned}/{waiting}",
            "message_bad": hostile,
            "message_note_too_long": hostile + " {case_id}",
        }
    )
    tuned = load_profile(yaml.safe_dump(raw).encode("utf-8"))
    case = _case(0, "pass", None)
    case = replace(case, automatic=replace(case.automatic, final_image="c0/result.png"))
    report = summarise(hostile, "h200", "d" * 64, tuned, (case,), None, False)
    page, parsed = parse(report)
    assert hostile not in page and html.escape(hostile) in page
    assert page.count("</script>") == 2
    assert not [name for _, attrs in parsed.tags for name in attrs if name.startswith("on")]
    assert [attrs.get("src") for tag, attrs in parsed.tags if tag == "img"] == ["c0/result.png"]
    assert any(tag == "img" and attrs.get("alt") == hostile for tag, attrs in parsed.tags)
    assert any(
        tag == "textarea" and attrs.get("placeholder") == hostile for tag, attrs in parsed.tags
    )
    assert any(
        tag == "textarea" and attrs.get("aria-label") == hostile + " c0"
        for tag, attrs in parsed.tags
    )
    assert html.escape(hostile + " 0/1") in page
    data = json.loads(page.split('id="report-data">')[1].split("</script>")[0])
    assert data["messages"]["bad"] == hostile
    assert data["messages"]["note_too_long"] == hostile + " {case_id}"
    assert "split('{case_id}').join(result.too_long)" in page


def test_only_images_inside_the_run_folder_are_linked(tmp_path: Path) -> None:
    run = make_run(
        tmp_path,
        {
            "g1": row_pass(
                deliverable_file="../g1/deliverable.png",
                candidate_files=[
                    "candidates/candidate-0.png",
                    "../../escape.png",
                    "/abs/path.png",
                    "candidates/missing.png",
                    "candidates/candidate-0.txt",
                    "http://x/y.png",
                    "candidates/a b.png",
                ],
            )
        },
    )
    (tmp_path / "escape.png").write_bytes(b"png")
    with pytest.raises(ReportError, match="displayed_artifact_unreadable"):
        build_report(run, profile(), hardware="h200")


def _page_attribute(page: str, tag: str, name: str) -> str:
    match = re.search(rf"<{tag}\b[^>]*\b{name}=\"([^\"]*)\"", page)
    assert match is not None, (tag, name)
    return match.group(1)


def test_the_page_policy_denies_everything_it_does_not_need(tmp_path: Path) -> None:
    page = render_page(three_verdict_report(tmp_path))
    policy = {
        part.split(" ", 1)[0]: part.split(" ", 1)[1]
        for part in _page_attribute(page, "meta", "content").split("; ")
    }
    assert policy["default-src"] == "'none'"
    assert policy["script-src"] == "'unsafe-inline'" and policy["style-src"] == "'unsafe-inline'"
    assert policy["img-src"] == "'self' file:"
    for denied in ("connect-src", "form-action", "base-uri", "frame-src", "object-src"):
        assert policy[denied] == "'none'"
    assert not {"font-src", "media-src", "worker-src", "manifest-src"} & set(policy)


def test_the_note_field_is_capped_at_the_loader_limit_and_the_export_refuses_a_longer_note(
    tmp_path: Path,
) -> None:
    page = render_page(three_verdict_report(tmp_path))
    assert _page_attribute(page, "textarea", "maxlength") == str(MAX_NOTE_CHARACTERS) == "4000"
    data = json.loads(page.split('id="report-data">', 1)[1].split("</script>", 1)[0])
    assert data["max_note_characters"] == MAX_NOTE_CHARACTERS
    # The export stops (no download link) on a note a programmatic import made longer than the
    # field allows, and names the case; the loader still refuses a hand-edited over-long file.
    assert "Array.from(note).length > data.max_note_characters" in page
    assert "link.hidden = true;" in page.split("result.too_long !== undefined", 1)[1][:200]
    assert data["messages"]["note_too_long"]
    run, cases = three_verdict_run(tmp_path / "second")
    first = build_report(run, profile(), hardware="h200", cases_data=cases)
    edge = verdicts_doc(first, "user", [verdict("g2", "pass", note="x" * MAX_NOTE_CHARACTERS)])
    loaded = build_report(run, profile(), hardware="h200", cases_data=cases, user_data=edge)
    case = next(c for c in loaded.cases if c.case_id == "g2")
    assert len(case.user.note) == 4000  # type: ignore[union-attr]


@pytest.mark.parametrize("case_id", ["..", ".", "../x", "a/b", "a\\b", "", ".hidden", "x" * 129])
def test_a_case_id_that_is_not_one_safe_segment_is_refused(tmp_path: Path, case_id: str) -> None:
    run = make_run(tmp_path, {"g1": row_pass()})
    (tmp_path / "runs" / "terminal.json").write_text(json.dumps(row_pass()), encoding="utf-8")
    with pytest.raises(ReportError) as refused:
        build_report(run, profile(), hardware="h200", cases_data=cases_doc([case_entry(case_id)]))
    assert refused.value.code == "cases_invalid"


def test_no_file_outside_the_run_folder_is_read_by_case_id(tmp_path: Path) -> None:
    run = make_run(tmp_path, {"g1": row_pass()})
    (run.parent / "terminal.json").write_text(json.dumps(row_pass()), encoding="utf-8")
    for case_id in ("..", ".", "../run-a", "g1/..", "g1/../../run-a"):
        assert _read_case_file(run, case_id, "terminal.json") is None
    assert _read_case_file(run, "g1", "terminal.json") is not None
    assert _read_case_file(run, "g1", "../terminal.json") is None
    # Ids that stay inside the run folder are still refused unless they are one safe segment.
    for inside in ("g1/sub", ".hidden", "x" * 129):
        folder = run.joinpath(*inside.split("/"))
        folder.mkdir(parents=True, exist_ok=True)
        (folder / "terminal.json").write_text(json.dumps(row_pass()), encoding="utf-8")
        assert _read_case_file(run, inside, "terminal.json") is None, inside
    # Without a cases file the listing finds only real child folders of the run.
    assert [case.case_id for case in build_report(run, profile(), hardware="h200").cases] == ["g1"]


def test_a_symlinked_case_folder_or_terminal_file_is_not_read(tmp_path: Path) -> None:
    run = make_run(tmp_path, {"g1": row_pass()})
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "terminal.json").write_text(json.dumps(row_pass()), encoding="utf-8")
    try:
        (run / "linked").symlink_to(outside, target_is_directory=True)
        (run / "g1" / "other.json").symlink_to(outside / "terminal.json")
    except OSError:
        pytest.skip("symlinks unavailable on this host")
    assert _read_case_file(run, "linked", "terminal.json") is None
    assert _read_case_file(run, "g1", "other.json") is None


def test_a_symlinked_image_is_not_linked(tmp_path: Path) -> None:
    run = make_run(tmp_path, {"g1": row_pass(candidate_files=["candidates/link.png"])})
    target = tmp_path / "outside.png"
    target.write_bytes(b"png")
    try:
        (run / "g1" / "candidates" / "link.png").symlink_to(target)
    except OSError:
        pytest.skip("symlinks unavailable on this host")
    with pytest.raises(ReportError, match="displayed_artifact_unreadable"):
        build_report(run, profile(), hardware="h200")


@pytest.mark.parametrize(
    "path",
    ["source.png", "ref-a.png", "ref-b.png", "g1/deliverable.png", "g1/candidates/candidate-0.png"],
)
def test_v2_label_refuses_changed_and_missing_displayed_bytes(tmp_path: Path, path: str) -> None:
    run = make_run(tmp_path, {"g1": row_pass()})
    for name in ("source.png", "ref-a.png", "ref-b.png"):
        (run / name).write_bytes(b"input")
    cases = cases_doc(
        [case_entry("g1", source_image="source.png", reference_images=["ref-a.png", "ref-b.png"])]
    )
    report = build_report(run, profile(), hardware="l40s", cases_data=cases)
    page = render_page(report)
    assert 'src="ref-a.png"' in page and 'src="ref-b.png"' in page
    user = verdicts_doc(report, "user", [verdict("g1", "pass")])
    (run / path).write_bytes(b"other")
    assert report_digest(run, cases) != report.report_digest
    with pytest.raises(ReportError, match="verdicts_bound_to_other_run"):
        build_report(run, profile(), hardware="l40s", cases_data=cases, user_data=user)
    (run / path).unlink()
    with pytest.raises(ReportError, match="displayed_artifact_unreadable"):
        report_digest(run, cases)


def test_legacy_label_is_readable_and_excluded_from_acceptance(tmp_path: Path) -> None:
    run = make_run(tmp_path, {"g1": row_pass()})
    terminal_hash = hashlib.sha256((run / "g1" / "terminal.json").read_bytes()).hexdigest()
    legacy_preimage = json.dumps([["g1", terminal_hash]], separators=(",", ":")).encode("ascii")
    legacy_digest = hashlib.sha256(legacy_preimage).hexdigest()
    document = {
        "schema": LEGACY_USER_VERDICTS_SCHEMA,
        "run_id": run.name,
        "report_digest": legacy_digest,
        "verdicts": [verdict("g1", "pass", note="historical observation")],
    }
    report = build_report(
        run,
        profile(min_jobs_per_flow=1),
        hardware="l40s",
        user_data=json.dumps(document).encode(),
        agent_data=json.dumps(
            document | {"schema": LEGACY_AGENT_VERDICTS_SCHEMA, "reviewer": "pm"}
        ).encode(),
    )
    assert report.cases[0].legacy_user is not None and report.cases[0].legacy_agent is not None
    assert report.cases[0].user is None and report.cases[0].agent is None
    assert report.legacy_user_excluded == 1 and report.agreement.pairs == 0
    assert report.flows[0].judged == 0 and report.flows[0].status == "pending"
    page = render_page(report)
    assert "<b>phán quyết cũ</b>" in page and "historical observation" in page
    assert not re.search(r'<input type="radio"[^>]+value="pass" checked', page)
    with pytest.raises(ReportError, match="verdicts_bound_to_other_run"):
        build_report(
            run,
            profile(),
            hardware="l40s",
            user_data=json.dumps(document | {"schema": USER_VERDICTS_SCHEMA}).encode(),
        )


@given(
    st.dictionaries(
        st.from_regex(r"[a-z]{1,4}", fullmatch=True), st.text(), min_size=2, max_size=6
    ),
    st.data(),
)
def test_property_display_preimage_is_canonical_and_roles_are_bound(
    prompts: dict[str, str], data: st.DataObject
) -> None:
    from image_correction.judging_evidence import evidence_digest

    ids = list(prompts)
    permuted_ids = data.draw(st.permutations(ids))
    roles = {"source": ["source.png", "sha-a"], "deliverable": ["result.png", "sha-b"]}
    cases = {case_id: {"prompt": prompts[case_id], "images": roles} for case_id in ids}
    canonical = evidence_digest("judging-test/2", cases)
    reordered = {
        case_id: {"images": dict(reversed(roles.items())), "prompt": prompts[case_id]}
        for case_id in permuted_ids
    }
    assert evidence_digest("judging-test/2", reordered) == canonical
    reordered[ids[0]]["images"] = {
        "source": roles["deliverable"],
        "deliverable": roles["source"],
    }
    assert evidence_digest("judging-test/2", reordered) != canonical
    assert evidence_digest("judging-test/1", cases) != canonical


# --- properties ------------------------------------------------------------------------------

_STATES = st.sampled_from(["pass", "fail", "unverified", "no_result"])
_USER = st.sampled_from([None, "pass", "fail"])


def _case(index: int, state: str, user: str | None, flow: str = "generation") -> Case:
    auto = Automatic(
        state, "completed", None, ("r",) if state != "pass" else (), 10.0, False, False, None, ()
    )  # type: ignore[arg-type]
    return Case(
        f"c{index}",
        flow,
        None,
        None,
        (),
        None,
        auto,
        None,
        None if user is None else Verdict(user, {}, ""),
    )  # type: ignore[arg-type]


def test_each_configured_display_slot_is_observable_in_the_selected_locale() -> None:
    raw = profile().model_dump(by_alias=True)
    labels = raw["locale_labels"]["en"]
    raw["report_locale"] = "en"
    raw["locale_labels"]["en"] = {key: f"[slot-{key}] {value}" for key, value in labels.items()}
    tuned = load_profile(yaml.safe_dump(raw).encode("utf-8"))

    clean = _case(0, "pass", "pass")
    clean = replace(
        clean,
        cohort="clean",
        automatic=replace(clean.automatic, label="passed"),
        user=Verdict("pass", {"T4": "pass", "T5": "pass", "T7": "pass"}, ""),
        labels=(MODEL_MEMORY_LABEL,),
    )
    messy = replace(_case(1, "pass", "fail"), cohort="messy")
    canvas = replace(_case(2, "pass", None), labels=(CANVAS_LABEL,))
    pending = _case(3, "pass", None)
    missing = _case(4, "no_result", None, "edit")
    missing = replace(missing, automatic=replace(missing.automatic, wall_seconds=None))
    review = _case(5, "unverified", None, "edit")
    overdue = _case(6, "fail", None, "generate_edit")
    overdue = replace(overdue, automatic=replace(overdue.automatic, deadline_exceeded=True))
    unknown = replace(_case(7, "fail", None, "unclassified"), legacy_user=Verdict("fail", {}, ""))
    cases = (clean, messy, canvas, pending, missing, review, overdue, unknown)

    def rendered(
        selected: JudgingProfile, hardware: str, rows: tuple[Case, ...], reviewer: str | None
    ) -> str:
        return render_page(summarise("r", hardware, "d" * 64, selected, rows, reviewer, False))

    pages = rendered(tuned, "h200", cases, None)
    enough = tuned.model_copy(update={"min_jobs_per_flow": 1})
    pages += rendered(enough, "l40s", cases, "reviewer")
    pages += rendered(enough, "8gb", (clean,), None)
    assert not [key for key in labels if f"[slot-{key}]" not in pages]


@settings(max_examples=30, derandomize=True)
@given(
    st.from_regex(r"[a-z][a-z0-9_]{0,12}", fullmatch=True).filter(lambda field: field != "run_id"),
    st.sampled_from(("unknown", "attribute", "index", "conversion", "format", "nested")),
)
def test_property_templates_refuse_every_non_plain_named_field(field: str, form: str) -> None:
    raw = profile().model_dump(by_alias=True)
    unsafe = {
        "unknown": f"{{{field}}}",
        "attribute": f"{{run_id.{field}}}",
        "index": f"{{run_id[{field}]}}",
        "conversion": "{run_id!r}",
        "format": "{run_id:100000000}",
        "nested": f"{{run_id:{{{field}}}}}",
    }
    raw["locale_labels"]["en"]["report_heading"] = "{run_id}" + unsafe[form]
    with pytest.raises(ValidationError):
        JudgingProfile.model_validate(raw)


@settings(max_examples=30, derandomize=True)
@given(st.text(alphabet="<>&\"'abcĐé ", min_size=1, max_size=24), st.booleans())
def test_property_valid_templates_interpolate_once_and_escape_as_text(
    prefix: str, reverse: bool
) -> None:
    raw = profile().model_dump(by_alias=True)
    raw["report_locale"] = "en"
    fields = "{pairs}|{agree}|{reviewer}" if reverse else "{reviewer}|{agree}|{pairs}"
    raw["locale_labels"]["en"]["agent_agreement"] = prefix + fields
    tuned = JudgingProfile.model_validate(raw)
    hostile = "</script><img src=x onerror=alert(1)>{agree}"
    expected = prefix + ("0|0|" + hostile if reverse else hostile + "|0|0")
    report = summarise("r", "h200", "d" * 64, tuned, (), hostile, False)
    page, parsed = parse(report)
    assert html.escape(expected) in page
    assert hostile not in page and page.count("</script>") == 2
    assert not [name for _, attrs in parsed.tags for name in attrs if name.startswith("on")]


@settings(max_examples=150, derandomize=True)
@given(st.lists(st.tuples(_STATES, _USER), min_size=1, max_size=12))
def test_property_an_unjudged_case_blocks_every_met_rate_and_agreement_counts_pairs(
    pairs: list[tuple[str, str | None]],
) -> None:
    cases = tuple(_case(i, s, u) for i, (s, u) in enumerate(pairs))
    report = summarise("r", "h200", "d" * 64, profile(min_jobs_per_flow=1), cases, None, False)
    flow = report.flows[0]
    metrics = {m.code: m.status for m in flow.metrics}
    if any(u is None for _, u in pairs):
        assert metrics["T1"] != "met" and metrics["T3"] != "met"
        assert flow.status != "met"
    judged = [(s, u) for s, u in pairs if u is not None]
    assert report.agreement.pairs == len(judged)
    assert report.agreement.agree == sum((s == "pass") == (u == "pass") for s, u in judged)
    assert report.agreement.false_pass == sum(s == "pass" and u == "fail" for s, u in judged)
    # Only an automatic pass the user failed is a false pass; every other disagreement is a miss.
    assert report.agreement.agree + report.agreement.false_pass <= report.agreement.pairs


@settings(max_examples=100, derandomize=True)
@given(st.lists(st.tuples(_STATES, _USER), min_size=1, max_size=8))
def test_property_a_canvas_label_changes_only_the_main_t4(
    pairs: list[tuple[str, str | None]],
) -> None:
    plain = tuple(_case(i, s, u) for i, (s, u) in enumerate(pairs))

    def labelled(label: tuple[str, ...]) -> tuple[Case, ...]:
        return tuple(
            Case(c.case_id + "k", c.flow, None, None, label, None, c.automatic, None, c.user)
            for c in plain
        )

    def summary(cases: tuple[Case, ...]) -> Report:
        return summarise("r", "h200", "d" * 64, profile(min_jobs_per_flow=1), cases, None, False)

    unlabelled = summary(plain + labelled(()))
    canvas = summary(plain + labelled((CANVAS_LABEL,)))
    for with_label, without in zip(canvas.flows, unlabelled.flows, strict=True):
        assert (with_label.total, with_label.judged) == (without.total, without.judged)
        assert [m for m in with_label.metrics if m.code != "T4"] == [
            m for m in without.metrics if m.code != "T4"
        ]
    assert canvas.agreement == unlabelled.agreement
    assert canvas.canvas.total == len(plain)


# --- the script ------------------------------------------------------------------------------


def run_cli(root: Path, *extra: str) -> tuple[int, dict[str, Any]]:
    import importlib.util
    import io
    from contextlib import redirect_stdout

    spec = importlib.util.spec_from_file_location("judging_report_cli", CLI)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    profile_copy = root / "configs" / "evaluation" / "r3-judging-report.example.yaml"
    profile_copy.parent.mkdir(parents=True, exist_ok=True)
    if not profile_copy.exists():
        profile_copy.write_bytes(PROFILE_PATH.read_bytes())
    buffer = io.StringIO()
    with redirect_stdout(buffer):
        code = module.main(
            [
                "--project-root",
                str(root),
                "--profile",
                "configs/evaluation/r3-judging-report.example.yaml",
                *extra,
            ]
        )
    return code, json.loads(buffer.getvalue())


def test_the_script_writes_a_create_only_page_and_names_the_digest(tmp_path: Path) -> None:
    run, cases = three_verdict_run(tmp_path)
    (run / "cases.json").write_bytes(cases)
    args = ["--run-dir", "runs/run-a", "--hardware", "h200", "--cases", "runs/run-a/cases.json"]
    code, out = run_cli(tmp_path, *args, "--output", "judging.html")
    assert code == 0 and out["status"] == "written"
    assert out["output"] == "runs/run-a/judging.html"
    page = (run / "judging.html").read_text(encoding="utf-8")
    assert out["report_digest"] in page
    # g3 awaits a review, so T9 (no per-job review) is already violated.
    assert out["flows"]["generation"] == "not_met"
    # Create-only: a second write to the same name is refused and the first page is untouched.
    code, refusal = run_cli(tmp_path, *args, "--output", "judging.html")
    assert (code, refusal["reason"]) == (2, "output_exists")
    assert (run / "judging.html").read_text(encoding="utf-8") == page


@pytest.mark.parametrize(
    ("args", "reason"),
    [
        (
            ["--run-dir", "runs/run-a", "--hardware", "h200", "--output", "../x.html"],
            "output_name_invalid",
        ),
        (
            ["--run-dir", "runs/run-a", "--hardware", "h200", "--output", "x.txt"],
            "output_name_invalid",
        ),
        (
            ["--run-dir", "runs/run-a", "--hardware", "tpu", "--output", "x.html"],
            "hardware_unknown",
        ),
        (["--run-dir", "configs", "--hardware", "h200", "--output", "x.html"], "path_refused"),
        (["--run-dir", "runs/missing", "--hardware", "h200", "--output", "x.html"], "path_refused"),
        (["--run-dir", "../outside", "--hardware", "h200", "--output", "x.html"], "path_refused"),
        (
            [
                "--run-dir",
                "runs/run-a",
                "--hardware",
                "h200",
                "--output",
                "x.html",
                "--user-verdicts",
                "runs/run-a/missing.json",
            ],
            "user_verdicts_unreadable",
        ),
    ],
)
def test_the_script_refuses_with_a_fixed_reason(
    tmp_path: Path, args: list[str], reason: str
) -> None:
    make_run(tmp_path, {"g1": row_pass()})
    code, out = run_cli(tmp_path, *args)
    assert (code, out["reason"]) == (2, reason)


def test_the_script_reports_a_profile_without_a_key(tmp_path: Path) -> None:
    make_run(tmp_path, {"g1": row_pass()})
    broken = copy.deepcopy(yaml.safe_load(PROFILE_PATH.read_text(encoding="utf-8")))
    del broken["targets"]["t3_agreement_min_percent"]
    target = tmp_path / "configs" / "evaluation" / "r3-judging-report.example.yaml"
    target.parent.mkdir(parents=True)
    target.write_text(yaml.safe_dump(broken), encoding="utf-8")
    code, out = run_cli(
        tmp_path, "--run-dir", "runs/run-a", "--hardware", "h200", "--output", "x.html"
    )
    assert (code, out["reason"]) == (2, "profile_invalid")
    assert not (tmp_path / "runs" / "run-a" / "x.html").exists()
