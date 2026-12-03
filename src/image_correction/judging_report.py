"""R-261: the three-verdict judging report of one R3-E2E run folder (data side).

``build_report`` reads a run folder under ``runs/`` (``<case_id>/terminal.json`` as the driver
writes it), an optional cases file, an optional PM/agent verdict file and an optional user
verdict file (the page's own export) and returns a :class:`Report`; ``judging_report_html``
renders it. The report judges nothing itself: it joins the pipeline's automatic verdict with
the two human verdicts and applies the thresholds of the profile.

Fail-closed invariants (decision 130 allowlists):

- a case is an automatic ``pass`` only when its driver status is ``completed``, the pipeline
  recorded ``passed: true`` and the deliverable label is ``passed`` or absent; every other
  state (``fail``, ``unverified``, ``no_result``) is a non-pass;
- a missing verdict is ``pending``, never a pass: a metric is ``met`` only when every case it
  needs is judged and the bound holds, and a flow with fewer than ``min_jobs_per_flow`` cases
  never reaches ``met``;
- a verdict file is accepted only when it names this run and its ``report_digest``, every
  ``case_id`` is a known case listed once, and every value is inside its allowlist;
- the PM/agent verdict never feeds T1-T9 (they compare the automatic verdict with the user's);
- a case labelled ``reference_used_as_canvas`` (decision 493) leaves only the main T4 of its
  flow (its preservation is measured against the reference photo and is reported in the canvas
  arm); it still counts in every other metric (T1-T3, T5-T9) and in the agreement line;
- every file the report reads is named by a ``case_id`` that is one safe path segment and is
  opened only after a no-link, resolve-and-contain check against the run folder;
- every threshold comes from the profile; this module holds no target number.
"""

from __future__ import annotations

import hashlib
import json
import math
import re
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from fractions import Fraction
from pathlib import Path
from typing import Annotated, Any, Final, Literal

import yaml
from pydantic import AfterValidator, BaseModel, ConfigDict, Field, ValidationError

from image_correction.config import load_profile_yaml
from image_correction.correction_jobs import CorrectionJobState
from image_correction.generation_jobs import GenerationJobState
from image_correction.json_depth import MAX_STORED_JSON_DEPTH, loads_bounded
from image_correction.model_memory_pass import LABEL
from image_correction.safe_artifact_io import read_at_most

# Protocol-bound: document schema ids and wire names (the page and the files share them).
PROFILE_SCHEMA: Final = "r3-judging-report-profile-v1"
CASES_SCHEMA: Final = "judging-report-cases/1"
USER_VERDICTS_SCHEMA: Final = "judging-user-verdicts/1"
AGENT_VERDICTS_SCHEMA: Final = "judging-agent-verdicts/1"
# Decision 493 / E1: the label of an output whose canvas was a reference photo.
CANVAS_LABEL: Final = "reference_used_as_canvas"
# T-E2f: the exact label of a pass the model-memory pass lifted (never reference-verified).
MODEL_MEMORY_LABEL: Final = LABEL
FLOWS: Final = ("generation", "edit", "generate_edit")
CRITERIA: Final = ("T4", "T5", "T7")
UNCLASSIFIED: Final = "unclassified"
_REVIEW_JOB_STATES: Final = frozenset(
    state.value
    for owner in (CorrectionJobState, GenerationJobState)
    for state in owner
    if state.is_review_pause or state is owner.NEEDS_REVIEW
)
# Parser bounds (real limits): one run document, one note, one case id.
MAX_DOCUMENT_BYTES: Final = 16_777_216
MAX_NOTE_CHARACTERS: Final = 4_000
CASE_ID: Final = re.compile(r"[A-Za-z0-9_][A-Za-z0-9._-]{0,127}")
_IMAGE_PART: Final = re.compile(r"[A-Za-z0-9._-]{1,128}")
_IMAGE_SUFFIXES: Final = frozenset({".png", ".jpg", ".jpeg", ".webp"})

CellState = Literal["pass", "fail", "unverified", "pending", "na"]


class ReportError(ValueError):
    """A refusal with a fixed ``code`` (never request text)."""

    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


# --- the profile ---------------------------------------------------------------------------


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, strict=True, allow_inf_nan=False)


def _within_percent(value: int) -> int:
    # The domain of a percentage (protocol-bound), not a deployment ceiling.
    if value > 100:
        raise ValueError("a percentage is at most 100")
    return value


Percent = Annotated[int, Field(ge=0), AfterValidator(_within_percent)]
Count = Annotated[int, Field(ge=0)]
Seconds = Annotated[int, Field(ge=1)]


class TargetSettings(_Strict):
    t1_intent_min_percent: Percent
    t2_max_false_pass: Count
    t3_agreement_min_percent: Percent
    t4_preservation_min_percent: Percent
    t5_cultural_min_percent: Percent
    t6_max_messy_drop_points: Percent
    t7_max_leaks: Count
    t9_max_review_required: Count


class LatencyTarget(_Strict):
    """Seconds per flow; ``null`` states that the requirement names no target for it."""

    generation_seconds: Seconds | None
    edit_seconds: Seconds | None
    generate_edit_seconds: Seconds | None
    hard_limit_seconds: Seconds | None


class LatencySettings(_Strict):
    percentile: Annotated[int, Field(ge=1), AfterValidator(_within_percent)]
    hardware: dict[str, LatencyTarget] = Field(min_length=1)


class JudgingProfile(_Strict):
    schema_id: Literal["r3-judging-report-profile-v1"] = Field(alias="schema")
    min_jobs_per_flow: Annotated[int, Field(ge=1)]
    gate_hardware: list[str]
    targets: TargetSettings
    latency: LatencySettings


def load_profile(data: bytes) -> JudgingProfile:
    """The profile with every key present and valid; a missing or unknown key is refused."""

    if len(data) > MAX_DOCUMENT_BYTES:
        raise ReportError("profile_invalid")
    try:
        raw = load_profile_yaml(data.decode("utf-8"))
        profile = JudgingProfile.model_validate(raw)
    except (yaml.YAMLError, ValidationError, ValueError):
        raise ReportError("profile_invalid") from None
    known = set(profile.latency.hardware)
    if any(name not in known for name in profile.gate_hardware):
        raise ReportError("profile_invalid")
    return profile


# --- the inputs ----------------------------------------------------------------------------


class _CaseEntry(_Strict):
    case_id: str
    flow: Literal["generation", "edit", "generate_edit"]
    prompt: str | None = None
    source_image: str | None = None
    cohort: Literal["clean", "messy"] | None = None
    labels: list[str] = Field(default_factory=list)


class _CasesDocument(_Strict):
    schema_id: Literal["judging-report-cases/1"] = Field(alias="schema")
    cases: list[_CaseEntry]


class _VerdictEntry(_Strict):
    case_id: str
    verdict: Literal["pass", "fail"]
    criteria: dict[Literal["T4", "T5", "T7"], Literal["pass", "fail", "na"]] = Field(
        default_factory=dict
    )
    note: Annotated[str, Field(max_length=MAX_NOTE_CHARACTERS)] = ""


class _UserDocument(_Strict):
    schema_id: Literal["judging-user-verdicts/1"] = Field(alias="schema")
    run_id: str
    report_digest: str
    verdicts: list[_VerdictEntry]


class _AgentDocument(_Strict):
    schema_id: Literal["judging-agent-verdicts/1"] = Field(alias="schema")
    reviewer: Annotated[str, Field(min_length=1, max_length=128)]
    run_id: str
    report_digest: str
    verdicts: list[_VerdictEntry]


@dataclass(frozen=True, slots=True)
class Verdict:
    verdict: Literal["pass", "fail"]
    criteria: Mapping[str, str]
    note: str


@dataclass(frozen=True, slots=True)
class Automatic:
    state: Literal["pass", "fail", "unverified", "no_result"]
    status: str | None
    label: str | None
    reasons: tuple[str, ...]
    wall_seconds: float | None
    deadline_exceeded: bool
    review_required: bool
    final_image: str | None
    candidate_images: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class Case:
    case_id: str
    flow: str
    prompt: str | None
    cohort: str | None
    labels: tuple[str, ...]
    source_image: str | None
    automatic: Automatic
    agent: Verdict | None
    user: Verdict | None

    @property
    def is_canvas(self) -> bool:
        return CANVAS_LABEL in self.labels

    @property
    def is_model_memory(self) -> bool:
        return MODEL_MEMORY_LABEL in self.labels


@dataclass(frozen=True, slots=True)
class Metric:
    code: str
    value: str
    threshold: str
    status: Literal["met", "not_met", "pending", "na"]
    detail: str = ""


@dataclass(frozen=True, slots=True)
class FlowSummary:
    flow: str
    total: int
    judged: int
    metrics: tuple[Metric, ...]
    status: Literal["met", "not_met", "pending"]
    canvas_cases: int = 0
    model_memory_cases: int = 0


@dataclass(frozen=True, slots=True)
class CanvasSummary:
    total: int
    automatic_pass: int
    user_pass: int
    user_fail: int
    judged: int
    false_pass: int
    preservation_pass: int
    preservation_fail: int
    leaks: int = 0


@dataclass(frozen=True, slots=True)
class Agreement:
    pairs: int
    agree: int
    false_pass: int
    agent_pairs: int
    agent_agree: int


@dataclass(frozen=True, slots=True)
class Report:
    run_id: str
    hardware: str
    is_gate: bool
    report_digest: str
    profile: JudgingProfile
    cases: tuple[Case, ...]
    flows: tuple[FlowSummary, ...]
    canvas: CanvasSummary
    agreement: Agreement
    agent_reviewer: str | None
    user_loaded: bool
    unclassified: tuple[str, ...] = field(default=())


# --- reading ---------------------------------------------------------------------------------


def _read_case_file(run_dir: Path, case_id: str, name: str) -> bytes | None:
    """``<run_dir>/<case_id>/<name>`` when ``case_id`` is one safe segment and the file stays
    inside the run folder (no link on the way, containment after resolve), else ``None``."""

    if CASE_ID.fullmatch(case_id) is None:
        return None
    if _contained(run_dir, (case_id, name)) is None:
        return None
    try:
        with (run_dir / case_id / name).open("rb") as stream:
            data = read_at_most(stream, MAX_DOCUMENT_BYTES + 1)
    except OSError:
        return None
    return data if len(data) <= MAX_DOCUMENT_BYTES else None


def _json(data: bytes, code: str) -> Any:
    try:
        return loads_bounded(data, max_depth=MAX_STORED_JSON_DEPTH)
    except (ValueError, RecursionError):
        raise ReportError(code) from None


def _strings(value: object) -> tuple[str, ...]:
    if not isinstance(value, list):
        return ()
    return tuple(item for item in value if isinstance(item, str) and item)


def _number(value: object) -> float | None:
    if isinstance(value, bool) or not isinstance(value, int | float):
        return None
    number = float(value)
    return number if math.isfinite(number) and number >= 0 else None


def _image_path(run_dir: Path, case_id: str, relative: object) -> str | None:
    """A run-folder-relative image path that stays inside the run folder, else ``None``."""

    if not isinstance(relative, str) or not relative or relative.startswith("/"):
        return None
    parts = relative.split("/")
    if not all(_IMAGE_PART.fullmatch(part) and part not in {".", ".."} for part in parts):
        return None
    if Path(parts[-1]).suffix.lower() not in _IMAGE_SUFFIXES:
        return None
    return _contained(run_dir, (case_id, *parts))


def _contained(run_dir: Path, parts: tuple[str, ...]) -> str | None:
    current = run_dir
    for part in parts:
        current = current / part
        try:
            if current.is_symlink():
                return None
        except OSError:
            return None
    try:
        if not current.is_file():
            return None
        current.resolve(strict=True).relative_to(run_dir.resolve(strict=True))
    except (OSError, ValueError):
        return None
    return "/".join(parts)


def _source_path(run_dir: Path, relative: str | None) -> str | None:
    if relative is None:
        return None
    parts = tuple(relative.split("/"))
    if not all(_IMAGE_PART.fullmatch(part) and part not in {".", ".."} for part in parts):
        return None
    if Path(parts[-1]).suffix.lower() not in _IMAGE_SUFFIXES:
        return None
    return _contained(run_dir, parts)


def automatic_verdict(run_dir: Path, case_id: str, row: object) -> Automatic:
    """The automatic verdict of one ``terminal.json`` row (``None`` or malformed: no result)."""

    if not isinstance(row, Mapping):
        return Automatic(
            "no_result", None, None, ("terminal_unreadable",), None, False, False, None, ()
        )
    status = row.get("status") if isinstance(row.get("status"), str) else None
    label = row.get("deliverable_label") if isinstance(row.get("deliverable_label"), str) else None
    # The driver may override status when collection fails or times out. A recorded
    # review state still proves a manual step even when the image verdict is pending.
    job_state = row.get("state")
    review_required = (
        (isinstance(job_state, str) and job_state in _REVIEW_JOB_STATES)
        or status in _REVIEW_JOB_STATES
        or label == "awaiting_review"
    )
    reasons = list(_strings(row.get("deliverable_reason_codes")))
    reasons += list(_strings(row.get("caps")))
    for key in ("reason_code", "unverified_reason"):
        if isinstance(row.get(key), str) and row[key]:
            reasons.append(row[key])
    deadline = status is not None and any(
        marker in status for marker in ("deadline", "timeout", "timed_out")
    )
    unsettled = (
        status is None
        or status in {"evidence_incomplete", "submit_refused", "service_error"}
        or status.startswith("skipped")
    )
    completed = status == "completed"
    if unsettled:
        state: Literal["pass", "fail", "unverified", "no_result"] = "no_result"
    elif label in {"unverified", "awaiting_review"} and completed:
        state = "unverified"
    elif completed and row.get("pipeline_passed") is True and label in {None, "passed"}:
        state = "pass"
    else:
        state = "fail"
    final = _image_path(run_dir, case_id, row.get("deliverable_file"))
    files = row.get("candidate_files")
    candidates = (
        tuple(
            path
            for path in (_image_path(run_dir, case_id, item) for item in files or ())
            if path is not None
        )
        if isinstance(files, list)
        else ()
    )
    return Automatic(
        state=state,
        status=status,
        label=label,
        reasons=tuple(dict.fromkeys(reasons)),
        wall_seconds=_number(row.get("driver_wall_seconds")),
        deadline_exceeded=deadline,
        review_required=review_required,
        final_image=final,
        candidate_images=candidates,
    )


def derived_flow(row: object) -> str:
    """The flow a driver row belongs to when no cases file names it."""

    if not isinstance(row, Mapping):
        return UNCLASSIFIED
    if "unverified_reason" in row:
        return "edit"
    if isinstance(row.get("correction"), Mapping):
        return "generate_edit"
    if "generation" in row:
        return "generation"
    return UNCLASSIFIED


def _row_labels(row: object) -> tuple[str, ...]:
    if not isinstance(row, Mapping):
        return ()
    labels = list(_strings(row.get("labels")))
    canvas = row.get("canvas")
    if isinstance(canvas, Mapping) and isinstance(canvas.get("label"), str):
        labels.append(canvas["label"])
    return tuple(dict.fromkeys(labels))


def _load_verdicts(
    data: bytes,
    schema: Literal["user", "agent"],
    *,
    run_id: str,
    digest: str,
    case_ids: set[str],
) -> tuple[str | None, dict[str, Verdict]]:
    code = f"{schema}_verdicts_invalid"
    payload = _json(data, code)
    try:
        document = (_UserDocument if schema == "user" else _AgentDocument).model_validate(payload)
    except ValidationError:
        raise ReportError(code) from None
    if document.run_id != run_id or document.report_digest != digest:
        raise ReportError("verdicts_bound_to_other_run")
    verdicts: dict[str, Verdict] = {}
    for entry in document.verdicts:
        if entry.case_id not in case_ids or entry.case_id in verdicts or "\x00" in entry.note:
            raise ReportError(code)
        criteria: dict[str, str] = {str(key): str(value) for key, value in entry.criteria.items()}
        verdicts[entry.case_id] = Verdict(entry.verdict, criteria, entry.note)
    reviewer = document.reviewer if isinstance(document, _AgentDocument) else None
    return reviewer, verdicts


def _case_list(run_dir: Path, cases_data: bytes | None) -> list[tuple[str, _CaseEntry | None]]:
    if cases_data is not None:
        try:
            document = _CasesDocument.model_validate(_json(cases_data, "cases_invalid"))
        except ValidationError:
            raise ReportError("cases_invalid") from None
        ids = [entry.case_id for entry in document.cases]
        if len(set(ids)) != len(ids) or not all(CASE_ID.fullmatch(item) for item in ids):
            raise ReportError("cases_invalid")
        return [(entry.case_id, entry) for entry in document.cases]
    found: list[tuple[str, _CaseEntry | None]] = []
    try:
        children = sorted(run_dir.iterdir(), key=lambda item: item.name)
    except OSError:
        raise ReportError("run_directory_unreadable") from None
    for child in children:
        if (
            CASE_ID.fullmatch(child.name)
            and child.is_dir()
            and not child.is_symlink()
            and (child / "terminal.json").is_file()
        ):
            found.append((child.name, None))
    return found


def _digest(rows: Iterable[tuple[str, bytes | None]]) -> str:
    document = [
        [case_id, None if data is None else hashlib.sha256(data).hexdigest()]
        for case_id, data in sorted(rows)
    ]
    text = json.dumps(document, separators=(",", ":"), ensure_ascii=True)
    return hashlib.sha256(text.encode("ascii")).hexdigest()


def report_digest(run_dir: Path, cases_data: bytes | None = None) -> str:
    """The digest a user-verdict file must name: the same one ``build_report`` binds.

    The R3 test UI exports its labels against it (R-267), so a label can only be read back
    for the exact ``terminal.json`` bytes it was given for."""

    listed = _case_list(run_dir, cases_data)
    if not listed:
        raise ReportError("no_cases")
    return _digest(
        (case_id, _read_case_file(run_dir, case_id, "terminal.json")) for case_id, _ in listed
    )


def build_report(
    run_dir: Path,
    profile: JudgingProfile,
    *,
    hardware: str,
    cases_data: bytes | None = None,
    agent_data: bytes | None = None,
    user_data: bytes | None = None,
) -> Report:
    """Join the automatic, PM/agent and user verdicts of ``run_dir`` under ``profile``."""

    if hardware not in profile.latency.hardware:
        raise ReportError("hardware_unknown")
    listed = _case_list(run_dir, cases_data)
    if not listed:
        raise ReportError("no_cases")
    terminal: dict[str, bytes | None] = {
        case_id: _read_case_file(run_dir, case_id, "terminal.json") for case_id, _ in listed
    }
    digest = _digest(terminal.items())
    ids = set(terminal)
    reviewer, agent = (
        (None, {})
        if agent_data is None
        else _load_verdicts(agent_data, "agent", run_id=run_dir.name, digest=digest, case_ids=ids)
    )
    _, user = (
        (None, {})
        if user_data is None
        else _load_verdicts(user_data, "user", run_id=run_dir.name, digest=digest, case_ids=ids)
    )
    cases: list[Case] = []
    for case_id, entry in listed:
        data = terminal[case_id]
        row: object = None
        if data is not None:
            try:
                row = loads_bounded(data, max_depth=MAX_STORED_JSON_DEPTH)
            except (ValueError, RecursionError):
                row = None
        labels = _row_labels(row)
        if entry is not None:
            labels = tuple(dict.fromkeys((*entry.labels, *labels)))
        cases.append(
            Case(
                case_id=case_id,
                flow=entry.flow if entry is not None else derived_flow(row),
                prompt=None if entry is None else entry.prompt,
                cohort=None if entry is None else entry.cohort,
                labels=labels,
                source_image=None if entry is None else _source_path(run_dir, entry.source_image),
                automatic=automatic_verdict(run_dir, case_id, row),
                agent=agent.get(case_id),
                user=user.get(case_id),
            )
        )
    return summarise(
        run_dir.name, hardware, digest, profile, tuple(cases), reviewer, user_data is not None
    )


# --- aggregation -----------------------------------------------------------------------------


def _is_auto_pass(case: Case) -> bool:
    return case.automatic.state == "pass"


def cell_t1(case: Case) -> CellState:
    return "pending" if case.user is None else case.user.verdict


def cell_t2(case: Case) -> CellState:
    """False pass (automatic pass, user fail) or a non-pass without reasons fails; an
    automatic pass nobody judged is pending."""

    if not _is_auto_pass(case):
        return "pass" if case.automatic.reasons else "fail"
    if case.user is None:
        return "pending"
    return "fail" if case.user.verdict == "fail" else "pass"


def cell_t3(case: Case) -> CellState:
    if case.user is None:
        return "pending"
    return "pass" if _is_auto_pass(case) == (case.user.verdict == "pass") else "fail"


def cell_criterion(case: Case, key: str) -> CellState:
    if case.user is None:
        return "pending"
    value = case.user.criteria.get(key)
    return "pending" if value is None else value  # type: ignore[return-value]


def latency_target(profile: JudgingProfile, hardware: str, flow: str) -> int | None:
    target = profile.latency.hardware[hardware]
    return {
        "generation": target.generation_seconds,
        "edit": target.edit_seconds,
        "generate_edit": target.generate_edit_seconds,
    }.get(flow)


def cell_t8(case: Case, profile: JudgingProfile, hardware: str) -> CellState:
    limit = latency_target(profile, hardware, case.flow)
    if limit is None:
        return "na"
    if case.automatic.deadline_exceeded:
        return "fail"
    wall = case.automatic.wall_seconds
    if wall is None:
        return "pending"
    return "pass" if wall <= limit else "fail"


def cell_t9(case: Case) -> CellState:
    if case.automatic.review_required:
        return "fail"
    if case.automatic.state == "no_result":
        return "pending"
    return "pass"


def _percent(numerator: int, denominator: int) -> str:
    if denominator == 0:
        return "-"
    return f"{numerator}/{denominator} ({100 * numerator / denominator:.1f}%)"


def _rate_metric(
    code: str, numerator: int, denominator: int, judged: int, minimum: int, enough: bool
) -> Metric:
    """``numerator/denominator`` against a minimum percent; met only when all are judged."""

    value = _percent(numerator, denominator)
    threshold = f"≥ {minimum}%"
    if denominator == 0 or judged < denominator or not enough:
        return Metric(code, value, threshold, "pending", f"{judged}/{denominator}")
    met = 100 * numerator >= minimum * denominator
    return Metric(code, value, threshold, "met" if met else "not_met", f"{judged}/{denominator}")


def _flow_metrics(
    cases: tuple[Case, ...], profile: JudgingProfile, hardware: str, flow: str
) -> tuple[Metric, ...]:
    targets = profile.targets
    total = len(cases)
    enough = total >= profile.min_jobs_per_flow
    users = [case for case in cases if case.user is not None]
    metrics: list[Metric] = []

    user_pass = sum(1 for case in users if case.user and case.user.verdict == "pass")
    metrics.append(
        _rate_metric("T1", user_pass, total, len(users), targets.t1_intent_min_percent, enough)
    )

    false_pass = sum(1 for case in cases if cell_t2(case) == "fail" and _is_auto_pass(case))
    unreasoned = sum(1 for case in cases if not _is_auto_pass(case) and not case.automatic.reasons)
    waiting = sum(1 for case in cases if _is_auto_pass(case) and case.user is None)
    if false_pass > targets.t2_max_false_pass or unreasoned > 0:
        t2_status: Literal["met", "not_met", "pending", "na"] = "not_met"
    elif waiting > 0 or not enough:
        t2_status = "pending"
    else:
        t2_status = "met"
    metrics.append(
        Metric(
            "T2",
            f"{false_pass}",
            f"≤ {targets.t2_max_false_pass}",
            t2_status,
            f"{unreasoned} không lý do; {waiting} chờ",
        )
    )

    agree = sum(1 for case in users if cell_t3(case) == "pass")
    metrics.append(
        _rate_metric("T3", agree, total, len(users), targets.t3_agreement_min_percent, enough)
    )

    # Decision 493: a canvas case's preservation is measured against the reference photo, so it
    # leaves the main T4 only; the canvas arm reports its own T4.
    canvas_cases = sum(1 for case in cases if case.is_canvas)
    for code, key, minimum in (
        ("T4", "T4", targets.t4_preservation_min_percent),
        ("T5", "T5", targets.t5_cultural_min_percent),
    ):
        pool = [case for case in cases if not (key == "T4" and case.is_canvas)]
        values = [cell_criterion(case, key) for case in pool]
        applicable = [value for value in values if value in {"pass", "fail"}]
        passed = sum(1 for value in applicable if value == "pass")
        open_cases = sum(1 for value in values if value == "pending")
        value_text = _percent(passed, len(applicable))
        threshold = f"≥ {minimum}%"
        outside = f"; {canvas_cases} ca canvas tính riêng" if key == "T4" and canvas_cases else ""
        if open_cases == 0 and not applicable:
            metrics.append(Metric(code, "-", threshold, "na", f"không có ca áp dụng{outside}"))
        elif open_cases > 0 or not enough:
            metrics.append(
                Metric(code, value_text, threshold, "pending", f"{open_cases} chờ{outside}")
            )
        else:
            ok = 100 * passed >= minimum * len(applicable)
            metrics.append(
                Metric(
                    code, value_text, threshold, "met" if ok else "not_met", outside.lstrip("; ")
                )
            )

    metrics.append(_t6(cases, targets.t6_max_messy_drop_points, enough))

    leaks = [cell_criterion(case, "T7") for case in cases]
    leak_count = sum(1 for value in leaks if value == "fail")
    open_leaks = sum(1 for value in leaks if value == "pending")
    if leak_count > targets.t7_max_leaks:
        t7_status: Literal["met", "not_met", "pending", "na"] = "not_met"
    elif open_leaks > 0 or not enough:
        t7_status = "pending"
    else:
        t7_status = "met"
    metrics.append(
        Metric("T7", f"{leak_count}", f"≤ {targets.t7_max_leaks}", t7_status, f"{open_leaks} chờ")
    )

    metrics.append(_t8(cases, profile, hardware, flow, enough))

    reviews = sum(1 for case in cases if case.automatic.review_required)
    unsettled = sum(1 for case in cases if case.automatic.state == "no_result")
    if reviews > targets.t9_max_review_required:
        t9_status: Literal["met", "not_met", "pending", "na"] = "not_met"
    elif unsettled > 0 or not enough:
        t9_status = "pending"
    else:
        t9_status = "met"
    metrics.append(
        Metric(
            "T9", f"{reviews}", f"≤ {targets.t9_max_review_required}", t9_status, f"{unsettled} chờ"
        )
    )
    return tuple(metrics)


def _t6(cases: tuple[Case, ...], maximum: int, enough: bool) -> Metric:
    threshold = f"≤ {maximum} điểm"
    if not enough:
        return Metric("T6", "-", threshold, "pending", "thiếu job")
    rates: dict[str, tuple[int, int]] = {}
    for cohort in ("clean", "messy"):
        group = [case for case in cases if case.cohort == cohort]
        judged = [case for case in group if case.user is not None]
        passed = sum(1 for case in judged if case.user and case.user.verdict == "pass")
        rates[cohort] = (passed, len(group))
        if not group or len(judged) < len(group):
            return Metric("T6", "-", threshold, "pending", f"nhóm {cohort} chưa đủ")
    drop = 100 * (
        Fraction(rates["clean"][0], rates["clean"][1])
        - Fraction(rates["messy"][0], rates["messy"][1])
    )
    status: Literal["met", "not_met"] = "met" if drop <= maximum else "not_met"
    return Metric("T6", f"{float(drop):.1f} điểm", threshold, status)


def _t8(
    cases: tuple[Case, ...], profile: JudgingProfile, hardware: str, flow: str, enough: bool
) -> Metric:
    limit = latency_target(profile, hardware, flow)
    percentile = profile.latency.percentile
    if limit is None:
        return Metric("T8", "-", "không có mục tiêu", "na")
    threshold = f"p{percentile} ≤ {limit} s"
    walls: list[float] = []
    missing = 0
    for case in cases:
        if case.automatic.deadline_exceeded:
            walls.append(math.inf)
        elif case.automatic.wall_seconds is None:
            missing += 1
        else:
            walls.append(case.automatic.wall_seconds)
    hard = profile.latency.hardware[hardware].hard_limit_seconds
    over_hard = sum(1 for wall in walls if hard is not None and wall > hard)
    if missing > 0 or not walls:
        return Metric("T8", "-", threshold, "pending", f"{missing} chưa đo")
    rank = max(1, math.ceil(Fraction(percentile * len(walls), 100)))
    value = sorted(walls)[rank - 1]
    shown = "quá hạn" if math.isinf(value) else f"{value:.1f} s"
    hard_note = ""
    status: Literal["met", "not_met", "pending", "na"] = "met" if value <= limit else "not_met"
    if hard is not None and flow != "generate_edit":
        hard_note = f"{over_hard} > {hard} s"
        if over_hard > 0:
            status = "not_met"
    elif hard is not None:
        # A flow total at or under the per-step limit proves every step is; a longer total
        # cannot be judged without step times (not in terminal.json), so it stays pending.
        hard_note = f"{over_hard} job có tổng > {hard} s: cần thời gian từng bước"
        if over_hard > 0 and status == "met":
            status = "pending"
    if status == "met" and not enough:
        status = "pending"
        hard_note = f"{hard_note}; thiếu job".lstrip("; ")
    return Metric("T8", shown, threshold, status, hard_note)


def summarise(
    run_id: str,
    hardware: str,
    digest: str,
    profile: JudgingProfile,
    cases: tuple[Case, ...],
    reviewer: str | None,
    user_loaded: bool,
) -> Report:
    flows: list[FlowSummary] = []
    for flow in FLOWS:
        group = tuple(case for case in cases if case.flow == flow)
        metrics = _flow_metrics(group, profile, hardware, flow)
        statuses = {metric.status for metric in metrics if metric.status != "na"}
        status: Literal["met", "not_met", "pending"] = (
            "not_met" if "not_met" in statuses else "pending" if "pending" in statuses else "met"
        )
        flows.append(
            FlowSummary(
                flow,
                len(group),
                sum(1 for c in group if c.user is not None),
                metrics,
                status,
                sum(1 for c in group if c.is_canvas),
                sum(1 for c in group if c.is_model_memory),
            )
        )
    canvas_cases = tuple(case for case in cases if case.is_canvas)
    canvas = CanvasSummary(
        total=len(canvas_cases),
        automatic_pass=sum(1 for c in canvas_cases if _is_auto_pass(c)),
        user_pass=sum(1 for c in canvas_cases if c.user and c.user.verdict == "pass"),
        user_fail=sum(1 for c in canvas_cases if c.user and c.user.verdict == "fail"),
        judged=sum(1 for c in canvas_cases if c.user is not None),
        false_pass=sum(
            1 for c in canvas_cases if _is_auto_pass(c) and c.user and c.user.verdict == "fail"
        ),
        preservation_pass=sum(1 for c in canvas_cases if cell_criterion(c, "T4") == "pass"),
        preservation_fail=sum(1 for c in canvas_cases if cell_criterion(c, "T4") == "fail"),
        leaks=sum(1 for c in canvas_cases if cell_criterion(c, "T7") == "fail"),
    )
    judged = [case for case in cases if case.user is not None]
    agent_pairs = [case for case in cases if case.user is not None and case.agent is not None]
    agreement = Agreement(
        pairs=len(judged),
        agree=sum(1 for case in judged if cell_t3(case) == "pass"),
        false_pass=sum(1 for case in judged if cell_t2(case) == "fail" and _is_auto_pass(case)),
        agent_pairs=len(agent_pairs),
        agent_agree=sum(
            1
            for case in agent_pairs
            if case.agent and case.user and case.agent.verdict == case.user.verdict
        ),
    )
    unclassified = tuple(case.case_id for case in cases if case.flow not in FLOWS)
    return Report(
        run_id=run_id,
        hardware=hardware,
        is_gate=hardware in profile.gate_hardware,
        report_digest=digest,
        profile=profile,
        cases=cases,
        flows=tuple(flows),
        canvas=canvas,
        agreement=agreement,
        agent_reviewer=reviewer,
        user_loaded=user_loaded,
        unclassified=unclassified,
    )


def export_document(report: Report, verdicts: Mapping[str, Verdict]) -> dict[str, Any]:
    """The user-verdict export the page's script produces, in Python (the reference shape)."""

    return {
        "schema": USER_VERDICTS_SCHEMA,
        "run_id": report.run_id,
        "report_digest": report.report_digest,
        "verdicts": [
            {
                "case_id": case_id,
                "verdict": verdict.verdict,
                "criteria": dict(verdict.criteria),
                "note": verdict.note,
            }
            for case_id, verdict in verdicts.items()
        ],
    }
