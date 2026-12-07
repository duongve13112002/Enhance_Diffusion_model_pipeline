"""R-261: the static HTML page of the three-verdict judging report.

One self-contained file: inline style, one JSON data block and one fixed script; no network
reference of any kind. Every text taken from a run file or a verdict file goes through
``html.escape``; the data block escapes ``<``, ``>`` and ``&``; the script reads and writes
``textContent`` and form values only. Images are relative paths of the run folder (validated by
``judging_report``), so the page belongs in that folder. User-facing labels are Vietnamese; the
code and identifiers are English.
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

FLOW_LABELS: Final = {
    "generation": "Tạo ảnh",
    "edit": "Sửa ảnh",
    "generate_edit": "Tạo rồi sửa",
    "unclassified": "Chưa rõ luồng",
}
STATE_LABELS: Final = {
    "pass": "Đạt",
    "fail": "Không đạt",
    "unverified": "Chưa xác minh",
    "pending": "Chưa chấm",
    "na": "Không áp dụng",
    "no_result": "Không có kết quả",
}
METRIC_LABELS: Final = {
    "met": "Đạt",
    "not_met": "Không đạt",
    "pending": "Đang chờ",
    "na": "Không áp dụng",
}
T_TITLES: Final = {
    "T1": "Đúng ý",
    "T2": "Đạt giả",
    "T3": "Khớp giám khảo",
    "T4": "Giữ nguyên phần không yêu cầu",
    "T5": "Đúng văn hoá",
    "T6": "Đầu vào lỗi",
    "T7": "Rò chữ/watermark",
    "T8": "Độ trễ",
    "T9": "Tự động hoàn toàn",
}


def esc(value: object) -> str:
    return html.escape(str(value), quote=True)


def _badge(state: str, labels: dict[str, str] = STATE_LABELS) -> str:
    return f'<span class="b {esc(state)}">{esc(labels.get(state, state))}</span>'


def _images(report_case: Case) -> str:
    parts: list[str] = []
    groups = (
        ("Ảnh gốc", (report_case.source_image,) if report_case.source_image else ()),
        ("Ảnh tham chiếu", report_case.reference_images),
        (
            "Kết quả",
            (report_case.automatic.final_image,) if report_case.automatic.final_image else (),
        ),
        ("Ứng viên / tốt nhất có thể", report_case.automatic.candidate_images),
    )
    for title, paths in groups:
        body = "".join(
            f'<a href="{esc(quote(path, safe="/"))}"><img loading="lazy" '
            f'src="{esc(quote(path, safe="/"))}" alt="{esc(title)}"></a>'
            for path in paths
            if path is not None
        )
        parts.append(f'<div class="im"><h4>{esc(title)}</h4>{body or "<i>thiếu ảnh</i>"}</div>')
    return "".join(parts)


def _t_cells(case: Case, report: Report) -> str:
    # T6 is a cohort statistic (clean against messy inputs): the case cell shows its cohort.
    cohort = {"clean": "nhóm sạch", "messy": "nhóm lỗi"}.get(case.cohort or "", "—")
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
        f'<td class="t {esc(state)}">{esc(text or STATE_LABELS[state])}</td>'
        for state, text in states
    )


def _automatic_cell(case: Case) -> str:
    auto = case.automatic
    state = esc(auto.state)
    reasons = "".join(f"<li>{esc(reason)}</li>" for reason in auto.reasons)
    label = f"<div>nhãn: {esc(auto.label)}</div>" if auto.label else ""
    status = f"<div>trạng thái: {esc(auto.status)}</div>" if auto.status else ""
    wall = "" if auto.wall_seconds is None else f"<div>{auto.wall_seconds:.1f} s</div>"
    return (
        f'<td class="auto {state}"><h4>Tự động</h4>{_badge(auto.state)}{label}{status}{wall}'
        f"<ul>{reasons}</ul></td>"
    )


def _agent_cell(case: Case, reviewer: str | None) -> str:
    who = "" if reviewer is None else f"<div>{esc(reviewer)}</div>"
    if case.agent is None:
        return (
            f'<td class="agent"><h4>PM/agent</h4>{_badge("pending")}{who}'
            f"{_legacy_verdict(case.legacy_agent)}</td>"
        )
    crit = "".join(
        f"<li>{esc(key)}: {esc(STATE_LABELS.get(value, value))}</li>"
        for key, value in sorted(case.agent.criteria.items())
    )
    note = f"<p>{esc(case.agent.note)}</p>" if case.agent.note else ""
    return (
        f'<td class="agent"><h4>PM/agent</h4>{_badge(case.agent.verdict)}{who}'
        f"<ul>{crit}</ul>{note}</td>"
    )


def _legacy_verdict(verdict: Verdict | None) -> str:
    if verdict is None:
        return ""
    criteria = ", ".join(f"{key} {STATE_LABELS[value]}" for key, value in verdict.criteria.items())
    return (
        f"<p><b>legacy</b> — {esc(STATE_LABELS[verdict.verdict])} {esc(criteria)}"
        f"<br>{esc(verdict.note)}</p>"
    )


def _user_cell(case: Case) -> str:
    verdict = case.user.verdict if case.user is not None else ""
    name = f"v-{case.case_id}"
    radios = "".join(
        f'<label><input type="radio" name="{esc(name)}" value="{esc(value)}"'
        f"{' checked' if verdict == value else ''}> {esc(text)}</label> "
        for value, text in (("", "chưa chấm"), ("pass", "đạt"), ("fail", "không đạt"))
    )
    selects = []
    for key in CRITERIA:
        current = case.user.criteria.get(key, "") if case.user is not None else ""
        options = "".join(
            f'<option value="{esc(value)}"{" selected" if current == value else ""}>'
            f"{esc(text)}</option>"
            for value, text in (("", "—"), ("pass", "đạt"), ("fail", "không đạt"), ("na", "n/a"))
        )
        selects.append(
            f'<label>{esc(key)} <select data-criterion="{esc(key)}">{options}</select></label>'
        )
    note = case.user.note if case.user is not None else ""
    return (
        f'<td class="user"><h4>Người dùng</h4>{radios}<div>{"".join(selects)}</div>'
        f'<textarea rows="2" maxlength="{MAX_NOTE_CHARACTERS}" placeholder="ghi chú">'
        f"{esc(note)}</textarea>{_legacy_verdict(case.legacy_user)}</td>"
    )


def _case_row(case: Case, report: Report) -> str:
    prompt = "" if case.prompt is None else f'<p class="prompt">{esc(case.prompt)}</p>'
    labels = "".join(f'<span class="tag">{esc(label)}</span>' for label in case.labels)
    return (
        f'<tr data-case="{esc(case.case_id)}">'
        f'<td class="id"><b>{esc(case.case_id)}</b>'
        f"<div>{esc(FLOW_LABELS.get(case.flow, case.flow))}</div>"
        f"{labels}{prompt}</td>"
        f'<td class="imgs">{_images(case)}</td>'
        f"{_automatic_cell(case)}{_agent_cell(case, report.agent_reviewer)}{_user_cell(case)}"
        f"{_t_cells(case, report)}</tr>"
    )


def _case_table(cases: Sequence[Case], report: Report, title: str) -> str:
    head = "".join(f"<th>{esc(code)}<br>{esc(T_TITLES[code])}</th>" for code in T_TITLES)
    rows = "".join(_case_row(case, report) for case in cases)
    return (
        f"<h2>{esc(title)} ({len(cases)})</h2>"
        '<table class="cases"><thead><tr><th>Ca</th><th>Ảnh</th><th>Tự động</th>'
        f"<th>PM/agent</th><th>Người dùng</th>{head}</tr></thead><tbody>{rows}</tbody></table>"
    )


def _metric_rows(metrics: Sequence[Metric]) -> str:
    return "".join(
        f'<tr class="m {esc(metric.status)}">'
        f"<td>{esc(metric.code)} {esc(T_TITLES[metric.code])}</td>"
        f"<td>{esc(metric.value)}</td><td>{esc(metric.threshold)}</td>"
        f"<td>{_badge(metric.status, METRIC_LABELS)}</td><td>{esc(metric.detail)}</td></tr>"
        for metric in metrics
    )


def _model_memory_note(summary: FlowSummary) -> str:
    if not summary.model_memory_cases:
        return ""
    return (
        f"<p>{summary.model_memory_cases} ca mang nhãn «{esc(MODEL_MEMORY_LABEL)}»: đây không "
        "phải kết quả đã xác minh bằng ảnh tham chiếu và không được tính là bằng chứng đó.</p>"
    )


def _flow_table(summary: FlowSummary, report: Report) -> str:
    minimum = report.profile.min_jobs_per_flow
    short = (
        f'<p class="warn">Thiếu job: {summary.total}/{minimum}</p>'
        if summary.total < minimum
        else ""
    )
    return (
        f"<h3>{esc(FLOW_LABELS[summary.flow])} — {_badge(summary.status, METRIC_LABELS)}</h3>"
        f"<p>{summary.total} ca ({summary.canvas_cases} ca canvas, bảng riêng bên dưới), "
        f"{summary.judged} đã được người dùng chấm.</p>{_model_memory_note(summary)}{short}"
        '<table class="flow"><thead><tr><th>Tiêu chí</th><th>Giá trị</th><th>Ngưỡng</th>'
        f"<th>Trạng thái</th><th>Chi tiết</th></tr></thead><tbody>{_metric_rows(summary.metrics)}"
        "</tbody></table>"
    )


def _canvas_section(report: Report) -> str:
    canvas = report.canvas
    cases = [case for case in report.cases if case.is_canvas]
    body = (
        "<p>Chưa có ca nào mang nhãn canvas.</p>"
        if not cases
        else (
            '<table class="flow"><tbody>'
            f"<tr><td>Số ca</td><td>{canvas.total}</td></tr>"
            f"<tr><td>Tự động đạt</td><td>{canvas.automatic_pass}</td></tr>"
            f"<tr><td>Người dùng chấm</td><td>{canvas.judged}/{canvas.total}</td></tr>"
            "<tr><td>Người dùng đạt / không đạt</td>"
            f"<td>{canvas.user_pass} / {canvas.user_fail}</td></tr>"
            f"<tr><td>Đạt giả</td><td>{canvas.false_pass}</td></tr>"
            f"<tr><td>Rò chữ/watermark (không đạt)</td><td>{canvas.leaks}</td></tr>"
            f"<tr><td>Giữ nguyên so với ảnh tham chiếu (đạt / không)</td>"
            f"<td>{canvas.preservation_pass} / {canvas.preservation_fail}</td></tr></tbody></table>"
            + _case_table(cases, report, "Các ca nhánh canvas")
        )
    )
    return (
        "<h2>Nhánh canvas (ảnh tham chiếu làm nền)</h2>"
        "<p>Chỉ T4 được tách riêng khỏi bảng chính (độ giữ nguyên đo so với ảnh tham chiếu, "
        "không phải ảnh người dùng gửi); các ca này vẫn tính vào T1-T3 và T5-T9 của luồng.</p>"
        + body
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
      out.value = data.messages.note_too_long + ' ' + result.too_long;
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
    data = {
        "run_id": report.run_id,
        "report_digest": report.report_digest,
        "user_schema": USER_VERDICTS_SCHEMA,
        "max_note_characters": MAX_NOTE_CHARACTERS,
        "messages": {
            "bad": "Tệp không phải JSON hợp lệ.",
            "other_run": "Tệp thuộc một lần chạy khác (run_id hoặc report_digest khác).",
            "note_too_long": "Ghi chú quá dài, chưa xuất. Rút ngắn ghi chú của ca:",
            "loaded": "Đã nạp. Bấm “Xuất JSON” để xuất lại.",
        },
    }
    text = json.dumps(data, ensure_ascii=True, sort_keys=True)
    return text.replace("<", "\\u003c").replace(">", "\\u003e").replace("&", "\\u0026")


def render_page(report: Report) -> str:
    """The page for ``report`` as one HTML document."""

    agreement = report.agreement
    gate = (
        f"Cổng ({report.hardware.upper()})" if report.is_gate else "Chỉ báo cáo (không phải cổng)"
    )
    flows = "".join(_flow_table(summary, report) for summary in report.flows)
    main = [case for case in report.cases if not case.is_canvas]
    warning = ""
    if report.unclassified:
        warning = (
            '<p class="warn">Có ca chưa biết luồng (không tính vào cổng): '
            + ", ".join(esc(case_id) for case_id in report.unclassified)
            + "</p>"
        )
    tables = "".join(
        _case_table([case for case in main if case.flow == flow], report, FLOW_LABELS[flow])
        for flow in (*FLOWS, "unclassified")
        if any(case.flow == flow for case in main)
    )
    agent_line = (
        "chưa có tệp PM/agent"
        if report.agent_reviewer is None
        else f"PM/agent: {esc(report.agent_reviewer)}; khớp với người dùng "
        f"{agreement.agent_agree}/{agreement.agent_pairs}"
    )
    return (
        "<!DOCTYPE html>\n"
        '<html lang="vi"><head><meta charset="utf-8">'
        f'<meta http-equiv="Content-Security-Policy" content="{CONTENT_SECURITY_POLICY}">'
        f"<title>R-261 — {esc(report.run_id)}</title><style>{_STYLE}</style></head><body>"
        f"<h1>Báo cáo chấm điểm R-261: {esc(report.run_id)}</h1>"
        f"<p>Phần cứng: <b>{esc(report.hardware)}</b> — {esc(gate)}. "
        f"Mã gắn kết (report_digest): <code>{esc(report.report_digest)}</code></p>"
        '<p class="summary">'
        "<span>Giám khảo tự động khớp người dùng: "
        f"<b>{agreement.agree}/{agreement.pairs}</b></span>"
        f"<span>Đạt giả (tự động đạt, người dùng không đạt): <b>{agreement.false_pass}</b></span>"
        f"<span>Nhãn legacy không tính vào R-261: <b>{report.legacy_user_excluded}</b></span>"
        f"<span>{agent_line}</span></p>"
        "<p>Ô trống luôn là <b>chưa chấm</b>, không bao giờ là đạt.</p>"
        f"{warning}<h2>Ba luồng</h2>{flows}{tables}{_canvas_section(report)}"
        "<h2>Xuất / nạp phán quyết của người dùng</h2>"
        '<p><button id="export" type="button">Xuất JSON</button> '
        '<a id="download" hidden>Tải xuống</a> '
        '<label>Nạp JSON đã xuất: <input id="import" type="file" '
        'accept="application/json"></label></p>'
        '<textarea id="out" readonly></textarea>'
        f'<script type="application/json" id="report-data">{_data_block(report)}</script>'
        f"<script>{_SCRIPT}</script></body></html>\n"
    )
