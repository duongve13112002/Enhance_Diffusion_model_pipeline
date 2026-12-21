"""R-261: the static HTML page of the three-verdict judging report.

One self-contained file: inline style, one JSON data block and one fixed script; no network
reference of any kind. Every text taken from a run file or a verdict file goes through
``html.escape``; the data block escapes ``<``, ``>`` and ``&``; the script reads and writes
``textContent`` and form values only. Images are relative paths of the run folder (validated by
``judging_report``), so the page belongs in that folder. User-facing labels are selected from
the report profile; evidence and wire identifiers remain unchanged.
"""

from __future__ import annotations

import html
import json
from collections.abc import Sequence
from typing import Final
from urllib.parse import quote

from image_correction.judging_report import (
    CRITERIA,
    FLOWS,
    MAX_NOTE_CHARACTERS,
    MODEL_MEMORY_LABEL,
    USER_VERDICTS_SCHEMA,
    Case,
    CellState,
    FlowSummary,
    JudgingProfile,
    Metric,
    Report,
    Verdict,
    cell_criterion,
    cell_t1,
    cell_t2,
    cell_t3,
    cell_t8,
    cell_t9,
)

# default-src 'none' plus only what the page needs: its own inline style and script, and the run
# folder's images (``file:`` because the page is opened from disk next to them). No network.
CONTENT_SECURITY_POLICY: Final = (
    "default-src 'none'; img-src 'self' file:; style-src 'unsafe-inline'; "
    "script-src 'unsafe-inline'; connect-src 'none'; form-action 'none'; base-uri 'none'; "
    "frame-src 'none'; object-src 'none'"
)

# Protocol-bound: report columns follow the fixed R-261 criteria, regardless of display locale.
_METRIC_CODES: Final = ("T1", "T2", "T3", "T4", "T5", "T6", "T7", "T8", "T9")


def esc(value: object) -> str:
    return html.escape(str(value), quote=True)


def _text(profile: JudgingProfile, key: str, **values: object) -> str:
    return esc(profile.label(key, **values))


def _badge(state: str, profile: JudgingProfile, *, kind: str = "state") -> str:
    return f'<span class="b {esc(state)}">{_text(profile, f"{kind}_{state}")}</span>'


def _images(report_case: Case, profile: JudgingProfile) -> str:
    parts: list[str] = []
    groups = (
        ("image_source", (report_case.source_image,) if report_case.source_image else ()),
        ("image_reference", report_case.reference_images),
        (
            "image_result",
            (report_case.automatic.final_image,) if report_case.automatic.final_image else (),
        ),
        ("image_candidate", report_case.automatic.candidate_images),
    )
    for key, paths in groups:
        title = _text(profile, key)
        body = "".join(
            f'<a href="{esc(quote(path, safe="/"))}"><img loading="lazy" '
            f'src="{esc(quote(path, safe="/"))}" alt="{title}"></a>'
            for path in paths
            if path is not None
        )
        missing = f"<i>{_text(profile, 'image_missing')}</i>"
        parts.append(f'<div class="im"><h4>{title}</h4>{body or missing}</div>')
    return "".join(parts)


def _t_cells(case: Case, report: Report) -> str:
    # T6 is a cohort statistic (clean against messy inputs): the case cell shows its cohort.
    profile = report.profile
    cohort = profile.label(f"cohort_{case.cohort}") if case.cohort is not None else "—"
    states: list[tuple[CellState, str]] = [
        (cell_t1(case), ""),
        (cell_t2(case), ""),
        (cell_t3(case), ""),
        (cell_criterion(case, "T4"), ""),
        (cell_criterion(case, "T5"), ""),
        ("na", cohort),
        (cell_criterion(case, "T7"), ""),
        (cell_t8(case, report.profile, report.hardware), ""),
        (cell_t9(case), ""),
    ]
    return "".join(
        f'<td class="t {esc(state)}">{esc(text or profile.label(f"state_{state}"))}</td>'
        for state, text in states
    )


def _automatic_cell(case: Case, profile: JudgingProfile) -> str:
    auto = case.automatic
    state = esc(auto.state)
    reasons = "".join(f"<li>{esc(reason)}</li>" for reason in auto.reasons)
    label = (
        f"<div>{_text(profile, 'automatic_label', label=auto.label)}</div>" if auto.label else ""
    )
    status = (
        f"<div>{_text(profile, 'automatic_status', status=auto.status)}</div>"
        if auto.status
        else ""
    )
    wall = "" if auto.wall_seconds is None else f"<div>{auto.wall_seconds:.1f} s</div>"
    return (
        f'<td class="auto {state}"><h4>{_text(profile, "automatic")}</h4>'
        f"{_badge(auto.state, profile)}{label}{status}{wall}"
        f"<ul>{reasons}</ul></td>"
    )


def _agent_cell(case: Case, reviewer: str | None, profile: JudgingProfile) -> str:
    who = "" if reviewer is None else f"<div>{esc(reviewer)}</div>"
    if case.agent is None:
        return (
            f'<td class="agent"><h4>{_text(profile, "agent")}</h4>{_badge("pending", profile)}{who}'
            f"{_legacy_verdict(case.legacy_agent, profile)}</td>"
        )
    crit = "".join(
        f"<li>{esc(key)}: {_text(profile, f'state_{value}')}</li>"
        for key, value in sorted(case.agent.criteria.items())
    )
    note = f"<p>{esc(case.agent.note)}</p>" if case.agent.note else ""
    return (
        f'<td class="agent"><h4>{_text(profile, "agent")}</h4>'
        f"{_badge(case.agent.verdict, profile)}{who}"
        f"<ul>{crit}</ul>{note}</td>"
    )


def _legacy_verdict(verdict: Verdict | None, profile: JudgingProfile) -> str:
    if verdict is None:
        return ""
    criteria = ", ".join(
        f"{key} {profile.label(f'state_{value}')}" for key, value in verdict.criteria.items()
    )
    return (
        f"<p><b>{_text(profile, 'legacy')}</b> — "
        f"{_text(profile, f'state_{verdict.verdict}')} {esc(criteria)}"
        f"<br>{esc(verdict.note)}</p>"
    )


def _user_cell(case: Case, profile: JudgingProfile) -> str:
    verdict = case.user.verdict if case.user is not None else ""
    name = f"v-{case.case_id}"
    radios = []
    for value in ("", "pass", "fail"):
        text = profile.label(f"state_{value or 'pending'}")
        accessible = _text(profile, "verdict_accessible", case_id=case.case_id, verdict=text)
        radios.append(
            f'<label><input type="radio" name="{esc(name)}" value="{esc(value)}"'
            f' aria-label="{accessible}"{" checked" if verdict == value else ""}>'
            f" {esc(text)}</label> "
        )
    selects = []
    for key in CRITERIA:
        current = case.user.criteria.get(key, "") if case.user is not None else ""
        options = "".join(
            f'<option value="{esc(value)}"{" selected" if current == value else ""}>'
            f"{_text(profile, f'state_{value or "pending"}')}</option>"
            for value in ("", "pass", "fail", "na")
        )
        accessible = _text(
            profile,
            "criterion_accessible",
            case_id=case.case_id,
            criterion=key,
            title=profile.label(f"criterion_{key}"),
        )
        selects.append(
            f'<label>{esc(key)} <select data-criterion="{esc(key)}" aria-label="{accessible}">'
            f"{options}</select></label>"
        )
    note = case.user.note if case.user is not None else ""
    return (
        f'<td class="user"><h4>{_text(profile, "user")}</h4>{"".join(radios)}'
        f'<div>{"".join(selects)}</div><textarea rows="2" maxlength="{MAX_NOTE_CHARACTERS}" '
        f'placeholder="{_text(profile, "note")}" '
        f'aria-label="{_text(profile, "note_accessible", case_id=case.case_id)}">'
        f"{esc(note)}</textarea>{_legacy_verdict(case.legacy_user, profile)}</td>"
    )


def _case_row(case: Case, report: Report) -> str:
    profile = report.profile
    prompt = "" if case.prompt is None else f'<p class="prompt">{esc(case.prompt)}</p>'
    labels = "".join(f'<span class="tag">{esc(label)}</span>' for label in case.labels)
    return (
        f'<tr data-case="{esc(case.case_id)}">'
        f'<td class="id"><b>{esc(case.case_id)}</b>'
        f"<div>{_text(profile, f'flow_{case.flow}')}</div>"
        f"{labels}{prompt}</td>"
        f'<td class="imgs">{_images(case, profile)}</td>'
        f"{_automatic_cell(case, profile)}{_agent_cell(case, report.agent_reviewer, profile)}"
        f"{_user_cell(case, profile)}"
        f"{_t_cells(case, report)}</tr>"
    )


def _case_table(cases: Sequence[Case], report: Report, title: str) -> str:
    profile = report.profile
    head = "".join(
        f"<th>{esc(code)}<br>{_text(profile, f'criterion_{code}')}</th>" for code in _METRIC_CODES
    )
    rows = "".join(_case_row(case, report) for case in cases)
    return (
        f"<h2>{esc(title)} ({len(cases)})</h2>"
        '<table class="cases"><thead><tr>'
        f"<th>{_text(profile, 'case_heading')}</th><th>{_text(profile, 'images_heading')}</th>"
        f"<th>{_text(profile, 'automatic')}</th><th>{_text(profile, 'agent')}</th>"
        f"<th>{_text(profile, 'user')}</th>{head}</tr></thead><tbody>{rows}</tbody></table>"
    )


def _metric_rows(metrics: Sequence[Metric], profile: JudgingProfile) -> str:
    return "".join(
        f'<tr class="m {esc(metric.status)}">'
        f"<td>{esc(metric.code)} {_text(profile, f'criterion_{metric.code}')}</td>"
        f"<td>{esc(metric.value)}</td><td>{esc(metric.threshold)}</td>"
        f"<td>{_badge(metric.status, profile, kind='metric')}</td>"
        f"<td>{esc(metric.detail)}</td></tr>"
        for metric in metrics
    )


def _model_memory_note(summary: FlowSummary, profile: JudgingProfile) -> str:
    if not summary.model_memory_cases:
        return ""
    note = _text(
        profile, "model_memory_note", count=summary.model_memory_cases, label=MODEL_MEMORY_LABEL
    )
    return f"<p>{note}</p>"


def _flow_table(summary: FlowSummary, report: Report) -> str:
    profile = report.profile
    minimum = profile.min_jobs_per_flow
    short = (
        f'<p class="warn">{_text(profile, "short_flow", count=summary.total, minimum=minimum)}</p>'
        if summary.total < minimum
        else ""
    )
    totals = _text(
        profile,
        "flow_summary",
        count=summary.total,
        canvas=summary.canvas_cases,
        judged=summary.judged,
    )
    return (
        f"<h3>{_text(profile, f'flow_{summary.flow}')} — "
        f"{_badge(summary.status, profile, kind='metric')}</h3><p>{totals}</p>"
        f"{_model_memory_note(summary, profile)}{short}"
        '<table class="flow"><thead><tr>'
        f"<th>{_text(profile, 'metric_heading')}</th><th>{_text(profile, 'value_heading')}</th>"
        f"<th>{_text(profile, 'threshold_heading')}</th><th>{_text(profile, 'status_heading')}</th>"
        f"<th>{_text(profile, 'detail_heading')}</th></tr></thead><tbody>"
        f"{_metric_rows(summary.metrics, profile)}</tbody></table>"
    )


def _canvas_section(report: Report) -> str:
    profile = report.profile
    canvas = report.canvas
    cases = [case for case in report.cases if case.is_canvas]
    body = (
        f"<p>{_text(profile, 'canvas_empty')}</p>"
        if not cases
        else (
            '<table class="flow"><tbody>'
            f"<tr><td>{_text(profile, 'canvas_count')}</td><td>{canvas.total}</td></tr>"
            f"<tr><td>{_text(profile, 'canvas_auto_pass')}</td>"
            f"<td>{canvas.automatic_pass}</td></tr>"
            f"<tr><td>{_text(profile, 'canvas_judged')}</td>"
            f"<td>{canvas.judged}/{canvas.total}</td></tr>"
            f"<tr><td>{_text(profile, 'canvas_user_verdicts')}</td>"
            f"<td>{canvas.user_pass} / {canvas.user_fail}</td></tr>"
            f"<tr><td>{_text(profile, 'canvas_false_pass')}</td><td>{canvas.false_pass}</td></tr>"
            f"<tr><td>{_text(profile, 'canvas_leaks')}</td><td>{canvas.leaks}</td></tr>"
            f"<tr><td>{_text(profile, 'canvas_preservation')}</td>"
            f"<td>{canvas.preservation_pass} / {canvas.preservation_fail}</td></tr></tbody></table>"
            + _case_table(cases, report, profile.label("canvas_cases_heading"))
        )
    )
    return (
        f"<h2>{_text(profile, 'canvas_heading')}</h2>"
        f"<p>{_text(profile, 'canvas_explanation')}</p>" + body
    )


_STYLE: Final = """
body{font-family:system-ui,sans-serif;margin:1rem;color:#1a1a1a;background:#fff}
table{border-collapse:collapse;margin:.5rem 0;width:100%}
th,td{border:1px solid #bbb;padding:.3rem;vertical-align:top;font-size:.85rem}
th{background:#eee}
.b{display:inline-block;padding:0 .4rem;border-radius:.6rem;border:1px solid #666;font-weight:600}
.pass,.met{background:#e1f3e1}.fail,.not_met{background:#f8dcdc}
.pending,.unverified,.no_result{background:#fff3d0}.na{background:#eee}
.agent{background:#eaf0fb;border:2px dashed #3a5fa8}
.user{background:#fdf6e3}
.auto h4,.agent h4,.user h4,.im h4{margin:.1rem 0;font-size:.8rem}
.imgs img{max-width:9rem;max-height:9rem;margin:.1rem;border:1px solid #888}
.tag{border:1px solid #555;border-radius:.3rem;padding:0 .2rem;margin-right:.2rem;font-size:.75rem}
.prompt{white-space:pre-wrap;max-width:22rem}
.warn{color:#8a1c1c;font-weight:700}
.summary span{display:inline-block;margin-right:1.5rem}
#out{width:100%;height:10rem;font-family:monospace}
"""

_SCRIPT: Final = """
(function () {
  var data = JSON.parse(document.getElementById('report-data').textContent);
  var out = document.getElementById('out');
  function collect() {
    var verdicts = [];
    var rows = document.querySelectorAll('tr[data-case]');
    for (var i = 0; i < rows.length; i++) {
      var row = rows[i];
      var chosen = row.querySelector('input[type=radio]:checked');
      if (!chosen || !chosen.value) { continue; }
      var criteria = {};
      var selects = row.querySelectorAll('select[data-criterion]');
      for (var j = 0; j < selects.length; j++) {
        if (selects[j].value) {
          criteria[selects[j].getAttribute('data-criterion')] = selects[j].value;
        }
      }
      var note = row.querySelector('textarea').value;
      if (Array.from(note).length > data.max_note_characters) {
        return {too_long: row.getAttribute('data-case')};
      }
      verdicts.push({case_id: row.getAttribute('data-case'), verdict: chosen.value,
                     criteria: criteria, note: note});
    }
    return {schema: data.user_schema, run_id: data.run_id,
            report_digest: data.report_digest, verdicts: verdicts};
  }
  document.getElementById('export').addEventListener('click', function () {
    var link = document.getElementById('download');
    var result = collect();
    if (result.too_long !== undefined) {
      link.hidden = true;
      out.value = data.messages.note_too_long.split('{case_id}').join(result.too_long);
      return;
    }
    var text = JSON.stringify(result, null, 2);
    out.value = text;
    link.href = URL.createObjectURL(new Blob([text], {type: 'application/json'}));
    var safe = data.run_id.replace(/[^A-Za-z0-9._-]/g, '_');
    link.download = 'judging-user-verdicts-' + safe + '.json';
    link.hidden = false;
  });
  document.getElementById('import').addEventListener('change', function (event) {
    var file = event.target.files[0];
    if (!file) { return; }
    var reader = new FileReader();
    reader.onload = function () {
      var doc;
      try { doc = JSON.parse(reader.result); } catch (e) { out.value = data.messages.bad; return; }
      if (doc.schema !== data.user_schema || doc.run_id !== data.run_id ||
          doc.report_digest !== data.report_digest || !Array.isArray(doc.verdicts)) {
        out.value = data.messages.other_run; return;
      }
      var byId = {};
      var all = document.querySelectorAll('tr[data-case]');
      for (var r = 0; r < all.length; r++) { byId[all[r].getAttribute('data-case')] = all[r]; }
      for (var i = 0; i < doc.verdicts.length; i++) {
        var item = doc.verdicts[i];
        var known = Object.prototype.hasOwnProperty.call(byId, item.case_id);
        var row = known ? byId[item.case_id] : null;
        if (!row) { continue; }
        var radios = row.querySelectorAll('input[type=radio]');
        for (var k = 0; k < radios.length; k++) {
          radios[k].checked = radios[k].value === item.verdict;
        }
        var selects = row.querySelectorAll('select[data-criterion]');
        for (var m = 0; m < selects.length; m++) {
          var key = selects[m].getAttribute('data-criterion');
          selects[m].value = (item.criteria && item.criteria[key]) || '';
        }
        row.querySelector('textarea').value = item.note || '';
      }
      out.value = data.messages.loaded;
    };
    reader.readAsText(file);
  });
})();
"""


def _data_block(report: Report) -> str:
    profile = report.profile
    data = {
        "run_id": report.run_id,
        "report_digest": report.report_digest,
        "user_schema": USER_VERDICTS_SCHEMA,
        "max_note_characters": MAX_NOTE_CHARACTERS,
        "messages": {
            "bad": profile.label("message_bad"),
            "other_run": profile.label("message_other_run"),
            "note_too_long": profile.locale_labels[profile.report_locale]["message_note_too_long"],
            "loaded": profile.label("message_loaded"),
        },
    }
    text = json.dumps(data, ensure_ascii=True, sort_keys=True)
    return text.replace("<", "\\u003c").replace(">", "\\u003e").replace("&", "\\u0026")


def render_page(report: Report) -> str:
    """The page for ``report`` as one HTML document."""

    profile = report.profile
    agreement = report.agreement
    gate = (
        profile.label("gate", hardware=report.hardware.upper())
        if report.is_gate
        else profile.label("report_only")
    )
    flows = "".join(_flow_table(summary, report) for summary in report.flows)
    main = [case for case in report.cases if not case.is_canvas]
    warning = ""
    if report.unclassified:
        warning_text = _text(profile, "unclassified_warning", cases=", ".join(report.unclassified))
        warning = f'<p class="warn">{warning_text}</p>'
    tables = "".join(
        _case_table(
            [case for case in main if case.flow == flow], report, profile.label(f"flow_{flow}")
        )
        for flow in (*FLOWS, "unclassified")
        if any(case.flow == flow for case in main)
    )
    agent_line = (
        _text(profile, "missing_agent_file")
        if report.agent_reviewer is None
        else _text(
            profile,
            "agent_agreement",
            reviewer=report.agent_reviewer,
            agree=agreement.agent_agree,
            pairs=agreement.agent_pairs,
        )
    )
    return (
        "<!DOCTYPE html>\n"
        f'<html lang="{esc(profile.report_locale)}"><head><meta charset="utf-8">'
        f'<meta http-equiv="Content-Security-Policy" content="{CONTENT_SECURITY_POLICY}">'
        f"<title>{_text(profile, 'document_title', run_id=report.run_id)}</title>"
        f"<style>{_STYLE}</style></head><body>"
        f"<h1>{_text(profile, 'report_heading', run_id=report.run_id)}</h1>"
        f"<p>{_text(profile, 'hardware_heading')} <b>{esc(report.hardware)}</b> — {esc(gate)}. "
        f"{_text(profile, 'digest_heading')} <code>{esc(report.report_digest)}</code></p>"
        '<p class="summary">'
        f"<span>{_text(profile, 'auto_agreement')} "
        f"<b>{agreement.agree}/{agreement.pairs}</b></span>"
        f"<span>{_text(profile, 'false_pass_summary')} <b>{agreement.false_pass}</b></span>"
        f"<span>{_text(profile, 'legacy_excluded')} <b>{report.legacy_user_excluded}</b></span>"
        f"<span>{agent_line}</span></p>"
        f"<p>{_text(profile, 'pending_explanation')}</p>"
        f"{warning}<h2>{_text(profile, 'flows_heading')}</h2>{flows}{tables}"
        f"{_canvas_section(report)}"
        f"<h2>{_text(profile, 'import_export_heading')}</h2>"
        f'<p><button id="export" type="button">{_text(profile, "export_button")}</button> '
        f'<a id="download" hidden>{_text(profile, "download_link")}</a> '
        f'<label>{_text(profile, "import_label")} <input id="import" type="file" '
        'accept="application/json"></label></p>'
        f'<textarea id="out" readonly aria-label="{_text(profile, "output_accessible")}">'
        "</textarea>"
        f'<script type="application/json" id="report-data">{_data_block(report)}</script>'
        f"<script>{_SCRIPT}</script></body></html>\n"
    )
