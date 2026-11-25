"""CPU tests of the decision-712 live runner (R-261; decisions 712, 717). Fake provider only: no
provider call, no credential read, no network."""

from __future__ import annotations

import asyncio
import json
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from hypothesis import given
from hypothesis import strategies as st

from scripts import edit712_run as run
from scripts.edit712_measurement import load_set

ROOT = Path(__file__).resolve().parents[2]


def entity(text: str, start: int, end: int, expect: bool = True) -> Any:
    return SimpleNamespace(text=text, start=start, end=end, expect_request=expect)


def keyword(reason: str) -> Any:
    return SimpleNamespace(decision_reason=reason, keyword_id="k1")


def test_plan_makes_no_call_and_reports_the_pinned_set(capsys: pytest.CaptureFixture[str]) -> None:
    assert run.main(["plan", "--root", str(ROOT)]) == 0
    out = json.loads(capsys.readouterr().out)
    assert (out["rows"], out["call_cap"], out["calls_per_row"], out["live_run"]) == (
        45,
        135,
        3,
        "not_run",
    )
    assert out["plan_source"] == "none"


@pytest.mark.parametrize("composition", ["full", "smoke"])
def test_both_compositions_pass_the_runtime_check(composition: str) -> None:
    frozen = load_set(ROOT)
    resolved = run.resolve_settings(ROOT, ROOT, composition)
    run.check_runtime(resolved.settings, frozen, composition)
    ledger = resolved.settings.claude.ledger
    assert ledger.max_successful_calls == (135 if composition == "full" else 3)
    assert not (ROOT / run.RUNTIME_PROFILE).exists()


def test_runtime_check_refuses_a_cap_that_is_not_the_pre_registered_one() -> None:
    frozen = load_set(ROOT)
    resolved = run.resolve_settings(ROOT, ROOT, "smoke")
    # The smoke cap (3) is not the full cap: checking it as the full composition must refuse.
    with pytest.raises(run.Edit712RunError):
        run.check_runtime(resolved.settings, frozen, "full")


@pytest.mark.parametrize(
    "argv",
    [
        ["run", "--root", "."],
        ["run", "--root", ".", "--live"],
        [
            "run",
            "--root",
            ".",
            "--live",
            "--project-root",
            ".",
            "--composition",
            "full",
            "--max-calls",
            "0",
            "--deadline-seconds",
            "10",
            "--max-consecutive-failures",
            "1",
            "--output-directory",
            ".tmp/x",
        ],
        [
            "run",
            "--root",
            ".",
            "--live",
            "--project-root",
            ".",
            "--composition",
            "full",
            "--max-calls",
            "5",
            "--deadline-seconds",
            "10",
            "--max-consecutive-failures",
            "1",
        ],
    ],
)
def test_run_refuses_without_live_or_without_a_required_flag(argv: list[str]) -> None:
    assert run.main(argv) == 3


def test_outside_path_is_refused(tmp_path: Path) -> None:
    with pytest.raises(run.Edit712RunError):
        run.inside(tmp_path, "../elsewhere")


def test_row_filter_refuses_unknown_and_repeated_rows() -> None:
    frozen = load_set(ROOT)
    assert [r.row_id for r in run.select_rows(frozen, ["E02", "E01"])] == ["E01", "E02"]
    for bad in (["E01", "NOPE"], ["E01", "E01"], []):
        with pytest.raises(run.Edit712RunError):
            run.select_rows(frozen, bad)


def test_requested_allowlist_refuses_an_unplanned_reason() -> None:
    asked, other = run.requested_from_evidence(
        [keyword("retrieval_unavailable"), keyword("query_unsupported")]
    )
    assert (len(asked), len(other)) == (1, 1)
    with pytest.raises(run.Edit712RunError):
        run.requested_from_evidence([keyword("retrieved")])


def test_exact_span_equality_and_unlabelled() -> None:
    entities = [entity("cat", 4, 7), entity("hat", 10, 13)]
    labelled, unlabelled = run.map_requested(
        [(4, 7, "cat"), (4, 8, "cats"), (4, 7, "cat")], entities
    )
    assert labelled == ["cat"]
    assert unlabelled == [{"start": 4, "end": 8, "excerpt": "cats"}]


@given(
    st.lists(st.tuples(st.integers(0, 30), st.integers(0, 30)), max_size=8, unique=True),
    st.lists(st.tuples(st.integers(0, 30), st.integers(0, 30)), max_size=8),
)
def test_property_every_requested_span_is_labelled_or_unlabelled_never_lost(
    entity_spans: list[tuple[int, int]], requested: list[tuple[int, int]]
) -> None:
    entities = [entity(f"e{i}", a, b) for i, (a, b) in enumerate(entity_spans)]
    labelled, unlabelled = run.map_requested([(a, b, "x") for a, b in requested], entities)
    known = set(entity_spans)
    assert len(unlabelled) == sum(1 for span in requested if span not in known)
    assert set(labelled) <= {e.text for e in entities}
    assert all((u["start"], u["end"]) not in known for u in unlabelled)


def test_placeholder_png_is_a_valid_deterministic_png() -> None:
    data = run.placeholder_png()
    assert data == run.placeholder_png() and data.startswith(b"\x89PNG\r\n\x1a\n")


def test_write_once_never_overwrites(tmp_path: Path) -> None:
    target = tmp_path / "units" / "E01.json"
    run.write_once(target, b"1")
    with pytest.raises(run.Edit712RunError):
        run.write_once(target, b"2")
    assert target.read_bytes() == b"1"


def test_resume_classification_record_lost_or_run(tmp_path: Path) -> None:
    prefixes = run.owned_prefixes("E01", "claude")
    held = frozenset({prefixes[0] + "1", prefixes[1] + "abcd"})
    assert run.classify_unit(tmp_path, "E01", frozenset(), "claude") is None
    assert (
        run.classify_unit(tmp_path, "E01", frozenset({prefixes[0] + "1"}), "claude")
        == run.UNIT_LOST
    )
    assert (
        run.classify_unit(tmp_path, "E01", frozenset({prefixes[1] + "x"}), "claude")
        == run.UNIT_LOST
    )
    assert run.classify_unit(tmp_path, "E02", held, "claude") is None
    run.write_once(tmp_path / "units" / "E01.json", b"{}")
    assert run.classify_unit(tmp_path, "E01", held, "claude") == run.UNIT_RECORDED


def frozen_two() -> Any:
    rows = (
        SimpleNamespace(row_id="E01", entities=(entity("cat", 0, 3, True),)),
        SimpleNamespace(row_id="E02", entities=(entity("dog", 0, 3, False),)),
    )
    return SimpleNamespace(rows=rows, calls_per_row=3, call_cap=135)


def test_outcomes_json_only_for_a_complete_run(tmp_path: Path) -> None:
    frozen = frozen_two()
    classes = {"E01": "add", "E02": "remove"}
    unit = {"status": "measured", "requested": ["cat"], "unlabelled": []}
    first = run.write_outcomes(tmp_path, frozen, classes, {"E01": unit})
    assert first["complete"] is False and (tmp_path / run.PARTIAL_FILE).exists()
    assert not (tmp_path / run.OUTCOMES_FILE).exists()
    full = tmp_path / "full"
    failed = {"status": "failed", "requested": [], "unlabelled": []}
    done = run.write_outcomes(full, frozen, classes, {"E01": unit, "E02": failed})
    assert done["complete"] is True and done["failed_count"] == 1
    assert json.loads((full / run.OUTCOMES_FILE).read_text()) == {
        "E01": {"requested": ["cat"]},
        "E02": {"requested": []},
    }
    assert done["class_breakdown"] == {
        "add": {"rows": 1, "entities": 1, "correct": 1},
        "remove": {"rows": 1, "entities": 1, "correct": 1},
    }


class FakeLedger:
    """Stands in for the ledger file: ``run_row`` is replaced, so only the loop is under test."""


def loop_fixture(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, statuses: dict[str, str], held: set[str]
) -> tuple[list[str], Any]:
    seen: list[str] = []

    async def fake_run_row(_runtime: Any, row: Any, **_kw: Any) -> dict[str, Any]:
        seen.append(row.row_id)
        status = statuses.get(row.row_id, "measured")
        return {"row": row.row_id, "status": status, "requested": [], "unlabelled": []}

    monkeypatch.setattr(run, "run_row", fake_run_row)
    monkeypatch.setattr(run, "ledger_file", lambda *_: tmp_path / "ledger.sqlite3")
    monkeypatch.setattr(run, "ledger_ids", lambda *_: frozenset(held))
    monkeypatch.setattr(run, "ledger_spent", lambda *_: 0)
    settings = SimpleNamespace(
        requirement_planner=SimpleNamespace(
            language_fields=SimpleNamespace(
                reviewed_second_reader=SimpleNamespace(provider_id="claude")
            )
        )
    )
    return seen, settings


def run_loop(settings: Any, tmp_path: Path, **limits: Any) -> tuple[dict[str, Any], str | None]:
    values = {"max_calls": 135, "deadline_seconds": 1e9, "max_consecutive_failures": 5} | limits
    return asyncio.run(
        run.run_rows(
            None,
            frozen_two().rows,
            frozen_two(),
            settings=settings,
            project_root=tmp_path,
            directory=tmp_path / "out",
            limits=run.RunLimits(**values),
        )
    )


def test_loop_stops_on_consecutive_failures_and_records_each_row(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    seen, settings = loop_fixture(monkeypatch, tmp_path, {"E01": "failed", "E02": "failed"}, set())
    done, stopped = run_loop(settings, tmp_path, max_consecutive_failures=1)
    assert seen == ["E01"] and stopped is not None and list(done) == ["E01"]
    assert (tmp_path / "out" / "units" / "E01.json").exists()


def test_loop_stops_before_a_row_that_could_cross_the_cap(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    seen, settings = loop_fixture(monkeypatch, tmp_path, {}, set())
    _done, stopped = run_loop(settings, tmp_path, max_calls=2)
    assert seen == [] and stopped is not None and "cap" in stopped


def test_loop_makes_no_new_call_for_a_lost_row(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    owned = run.owned_prefixes("E01", "claude")[0] + "1"
    seen, settings = loop_fixture(monkeypatch, tmp_path, {}, {owned})
    _done, stopped = run_loop(settings, tmp_path)
    assert seen == [] and stopped is not None and "no record" in stopped


def test_loop_skips_a_recorded_row_and_runs_the_next(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    seen, settings = loop_fixture(monkeypatch, tmp_path, {}, set())
    run.write_once(tmp_path / "out" / "units" / "E01.json", b"{}")
    _done, stopped = run_loop(settings, tmp_path)
    assert seen == ["E02"] and stopped is None


def test_loop_stops_on_the_deadline(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    seen, settings = loop_fixture(monkeypatch, tmp_path, {}, set())
    ticks = iter([0.0, 5.0, 5.0, 5.0])
    _done, stopped = asyncio.run(
        run.run_rows(
            None,
            frozen_two().rows,
            frozen_two(),
            settings=settings,
            project_root=tmp_path,
            directory=tmp_path / "out",
            limits=run.RunLimits(135, 1.0, 5),
            clock=lambda: next(ticks),
        )
    )
    assert seen == [] and stopped is not None and "deadline" in stopped


def test_failed_planner_row_is_recorded_with_empty_requested(tmp_path: Path) -> None:
    async def broken(_runtime: Any, _invocation: Any) -> Any:
        raise RuntimeError("provider down")

    row = SimpleNamespace(row_id="E01", instruction="remove the cat", entities=())
    record = asyncio.run(
        run.run_row(None, row, project_root=tmp_path, work=tmp_path / "w", planner=broken)
    )
    assert record["status"] == "failed" and record["requested"] == []
    assert record["failure"] == "planner_error:RuntimeError" and record["plan_source"] == "none"


# One row through the REAL stage (composed runtime) with a labelled fake at the SDK seam.


class ReaderClient:
    """LABELLED FAKE at the Claude SDK seam (``messages.create``); answers the reader call."""

    def __init__(self, verdicts: dict[str, str]) -> None:
        self.verdicts = verdicts
        self.messages = self
        self.calls: list[dict[str, Any]] = []

    async def create(self, **kwargs: Any) -> Any:
        from tests.unit import claude_fixtures as fixtures

        self.calls.append(kwargs)
        payload = json.loads(kwargs["messages"][0]["content"][0]["text"])
        reply = {
            "request_sha256": payload["request_sha256"],
            "verdicts": [
                {
                    "keyword_id": item["keyword_id"],
                    "verdict": self.verdicts.get(item["object"], "unknown"),
                    "reason": "fixture reason",
                }
                for item in payload["keywords"]
            ],
        }
        return fixtures.message(json.dumps(reply))

    async def close(self) -> None:
        return None


async def fake_planner(_runtime: Any, invocation: Any) -> Any:
    """LABELLED FAKE planner seam: a real ledger carrying the identity the profile lists."""

    from image_correction.requirement_ledger import ExtractionMethod, ledger_from_planner_payload
    from image_correction.requirement_planner import (
        PlannerAttemptEvidence,
        PlannerAttemptKind,
        PlannerAttemptOutcome,
        RequirementPlannerPayload,
    )
    from tests.support.generation_polarity import stated_ledger

    payload = RequirementPlannerPayload.model_validate(
        {
            "contract_version": "3",
            "coverage_complete": True,
            "requirements": [
                {"segment": 0, "kind": "entity", "excerpt": word, "atomic": True}
                for word in ("hat", "cat")
            ],
        }
    )
    ledger = ledger_from_planner_payload(
        original=invocation.original_prompt,
        enhanced=None,
        payload=payload,
        extraction_method=ExtractionMethod.LOCAL,
        provider_id="claude",
        attempts=(),
        edit_instruction=False,
        order_verdicts=None,
    )
    attempt = PlannerAttemptEvidence(
        provider_id="claude",
        model_id="claude-haiku-5-5",
        attempt=PlannerAttemptKind.NORMAL,
        outcome=PlannerAttemptOutcome.SUCCEEDED,
        response_sha256="a" * 64,
    )
    ledger = stated_ledger(ledger).model_copy(update={"planner_attempts": (attempt,)})
    return SimpleNamespace(ledger=ledger, decision=SimpleNamespace(value="complete"))


def stage_project(tmp_path: Path) -> Path:
    import shutil

    from tests.unit import claude_fixtures as fixtures

    project = tmp_path / "project"
    project.mkdir()
    fixtures.paths(project)
    shutil.copytree(ROOT / "prompts", project / "prompts")
    (project / "configs/authority").mkdir(parents=True)
    shutil.copy(
        ROOT / "configs/authority/lmf691-haiku-20261124T070033Z.json", project / "configs/authority"
    )
    return project


def run_stage_row(
    tmp_path: Path, verdicts: dict[str, str]
) -> tuple[dict[str, Any], Any, Path, Any]:
    from tests.unit import claude_fixtures as fixtures

    project = stage_project(tmp_path)
    resolved = run.resolve_settings(ROOT, project, "full")
    client = ReaderClient(verdicts)
    runtime = run.compose_runtime(
        project,
        resolved,
        claude_client_factory=lambda **_kw: client,
        secret_loader=fixtures.DummySecretLoader(),
    )
    row = SimpleNamespace(
        row_id="E01",
        instruction="put the hat on the cat",
        entities=(entity("hat", 8, 11, True), entity("cat", 19, 22, False)),
    )
    try:
        record = asyncio.run(
            run.run_row(
                runtime, row, project_root=project, work=project / "runs/w", planner=fake_planner
            )
        )
    finally:
        asyncio.run(runtime.aclose())
    return record, resolved, project, client


def test_one_row_through_the_real_stage_and_a_real_ledger(tmp_path: Path) -> None:
    verdicts = {"hat": "affirmed", "cat": "negated"}
    record, resolved, project, client = run_stage_row(tmp_path, verdicts)
    assert record["status"] == "measured" and record["failure"] is None, record["failure"]
    assert record["plan_source"] == "none" and record["placeholder_source"] is True
    assert record["retrieval_failure"] == "client_setup_failed"
    asked = [k for k in record["keywords"] if k["decision_reason"] == run.REQUESTED_REASON]
    assert [k["requirement_id"] for k in asked] == [record["requirements"][0]["id"]]
    assert record["requested"] == ["hat"] and record["unlabelled"] == []
    judgement = record["negation_judgement"]
    assert judgement["calls"] == 1 and judgement["failure"] is None and len(client.calls) == 1
    path = run.ledger_file(project, resolved.settings)
    assert run.ledger_spent(path, resolved.settings) == 1
    ids = run.ledger_ids(path, resolved.settings)
    assert len(ids) == 1 and next(iter(ids)).startswith(run.owned_prefixes("E01", "claude")[1])


def test_a_reader_that_affirms_nothing_requests_nothing_and_is_not_a_failure(
    tmp_path: Path,
) -> None:
    record, _resolved, _project, _client = run_stage_row(tmp_path, {})
    assert record["status"] == "measured" and record["requested"] == []


def perfect_units(frozen: Any) -> dict[str, dict[str, Any]]:
    return {
        row.row_id: {
            "status": "measured",
            "unlabelled": [],
            "requested": [e.text for e in row.entities if e.expect_request],
        }
        for row in frozen.rows
    }


def test_725_bar_is_judged_on_the_rows_outside_remove_and_replace(tmp_path: Path) -> None:
    frozen = load_set(ROOT)
    classes = run.row_classes(ROOT)
    summary = run.write_outcomes(tmp_path, frozen, classes, perfect_units(frozen), calls_used=135)
    bar = summary["bar_725"]
    audit_rows = sum(1 for name in classes.values() if name in run.AUDIT_PATH_CLASSES)
    assert (bar["rows_judged"], audit_rows) == (34, 11)
    assert (
        bar["score"]["passes_717_bar"] is True
        and bar["score"]["correct"] == bar["score"]["entities"]
    )
    assert set(bar["audit_path_not_measured"]) == run.AUDIT_PATH_CLASSES
    assert {v["label"] for v in bar["audit_path_not_measured"].values()} == {
        "audit path not measured"
    }
    assert sum(v["rows"] for v in bar["audit_path_not_measured"].values()) == 11


def test_725_a_wrong_answer_in_an_audit_path_row_never_changes_the_bar(tmp_path: Path) -> None:
    frozen = load_set(ROOT)
    classes = run.row_classes(ROOT)
    units = perfect_units(frozen)
    victim = next(r for r in frozen.rows if classes[r.row_id] in run.AUDIT_PATH_CLASSES)
    units[victim.row_id]["requested"] = [e.text for e in victim.entities]
    bar = run.write_outcomes(tmp_path, frozen, classes, units, calls_used=135)["bar_725"]
    assert bar["score"]["passes_717_bar"] is True
    shown = bar["audit_path_not_measured"][classes[victim.row_id]]
    assert shown["correct"] < shown["entities"]


def test_725_an_admitted_excluded_entity_outside_those_classes_fails_the_bar(
    tmp_path: Path,
) -> None:
    frozen = load_set(ROOT)
    classes = run.row_classes(ROOT)
    units = perfect_units(frozen)
    row = next(
        r
        for r in frozen.rows
        if classes[r.row_id] not in run.AUDIT_PATH_CLASSES
        and any(e.label in {"excluded", "deictic"} for e in r.entities)
    )
    units[row.row_id]["requested"] = [e.text for e in row.entities]
    summary = run.write_outcomes(tmp_path, frozen, classes, units, calls_used=135)
    assert summary["bar_725"]["score"]["passes_717_bar"] is False
    assert summary["bar_725"]["score"]["admitted_excluded"] >= 1


def test_725_failed_rows_are_counted_beside_the_bar_and_a_partial_run_has_none(
    tmp_path: Path,
) -> None:
    frozen = load_set(ROOT)
    classes = run.row_classes(ROOT)
    units = perfect_units(frozen)
    first = frozen.rows[0].row_id
    units[first] = {"status": "failed", "unlabelled": [], "requested": []}
    summary = run.write_outcomes(tmp_path / "a", frozen, classes, units, calls_used=3)
    assert summary["failed_rows"] == [first] and summary["bar_725"] is not None
    partial = run.write_outcomes(tmp_path / "b", frozen, classes, {first: units[first]}, 3)
    assert partial["bar_725"] is None and partial["complete"] is False


def test_a_ledger_created_by_the_smoke_cap_refuses_the_full_cap(tmp_path: Path) -> None:
    """Q2 (measured): the window file binds the profile that created it, so a smoke on the
    ``c11-edit712`` file would block the 135-call run."""

    import hashlib

    from image_correction.claude_call_ledger import ClaudeCallLedger, ClaudeLedgerError
    from image_correction.claude_usd_budget import ClaudeUsdCall

    project = stage_project(tmp_path)
    smoke = run.resolve_settings(ROOT, project, "smoke")
    full = run.resolve_settings(ROOT, project, "full")
    usd = smoke.settings.claude.escalation.budget.usd
    call = ClaudeUsdCall("claude-haiku-5-5", 1_000, 4_096, False)
    store = ClaudeCallLedger(smoke.project_paths, smoke.settings.claude.ledger)
    reservation = store.reserve("probe-1", hashlib.sha256(b"p1").hexdigest(), "planner", usd, call)
    store.settle(reservation, "succeeded", None)
    assert smoke.settings.claude.ledger.path == full.settings.claude.ledger.path
    with pytest.raises(ClaudeLedgerError):
        ClaudeCallLedger(full.project_paths, full.settings.claude.ledger)
    ClaudeCallLedger(smoke.project_paths, smoke.settings.claude.ledger)


def test_the_unaudited_plan_is_a_valid_no_edit_plan() -> None:
    from image_correction.contracts import CorrectionPolicy
    from image_correction.generation_planning import generation_prompt_envelope
    from image_correction.prompts import PromptRole

    envelope = generation_prompt_envelope(
        "edit712-E01", PromptRole.ORIGINAL, "put the hat on the cat"
    )
    ledger = asyncio.run(fake_planner(None, SimpleNamespace(original_prompt=envelope))).ledger
    plan = run.unaudited_plan(ledger, "put the hat on the cat", CorrectionPolicy(allow_cloud=True))
    assert plan.edits == () and plan.recommendation.value == "review"
    assert {item.status.value for item in plan.requirements} == {"unverifiable"}
