"""R3-ROUTEA-CONTEXT: the read-only list of run jobs that sent no reference (decision 446).

Synthetic run directories only; the tool reads ``job.json`` files, never writes, never follows a
link and refuses anything it cannot read. CPU only, no network, no key.

Invariant under test: every case's latest attempt with zero references (or no retrieval) is listed
with its cause and route-A facts, a case with references is not, and the output is a pure function
of the files.
"""

from __future__ import annotations

import copy
import hashlib
import json
import os
from pathlib import Path
from typing import Any, get_args

import pytest
from hypothesis import given
from hypothesis import strategies as st

from image_correction.auto_reference_evidence import ExclusionReason
from image_correction.auto_reference_keywords import KeywordStatus
from image_correction.concept_selection_prompts import PARSER_VERSION
from image_correction.concept_selection_schema import (
    EVIDENCE_CLASS,
    EVIDENCE_CLASS_LOCAL,
    JOB_CAP,
    PICK_AMBIGUOUS,
    PICKED,
    PICKED_NONE,
    POOL_EMPTY,
    POOL_UNAVAILABLE,
    REPLY_INVALID,
    ROUTE_LOCAL,
    ROUTE_PRIMARY_CLOUD,
)
from image_correction.generation_concept_selection import (
    ConceptSelectionJobRecord,
    KeywordSelectionRecord,
)
from image_correction.generation_keyword_evidence import reference_stage_record
from image_correction.generation_references import reference_trim_record
from scripts.r3_e2e import list_zero_reference_jobs as tool


def write_job(
    run: Path,
    case: str,
    *,
    attempt: str = "arms/haiku-gen",
    created: str = "2026-10-22T10:00:00Z",
    job_id: str = "gen-a",
    retrieval: dict[str, Any] | None = None,
    route_a: dict[str, Any] | None = None,
) -> Path:
    directory = run / attempt / case
    directory.mkdir(parents=True, exist_ok=True)
    record: dict[str, Any] = {"original_prompt_sha256": "a" * 64}
    if retrieval is not None:
        record["retrieval"] = retrieval
    if route_a is not None:
        record["concept_selection"] = route_a
    document = {
        "job_id": job_id,
        "state": "succeeded",
        "created_at": created,
        "record": record,
    }
    (directory / "job.json").write_text(json.dumps(document), encoding="utf-8")
    return directory / "job.json"


def block(*outcomes: str) -> dict[str, Any]:
    return {
        "record_version": "2",
        "calls_dispatched": 3,
        "max_calls_per_job": 3,
        "keywords": [
            {"keyword_id": f"G{index}", "outcome": outcome}
            for index, outcome in enumerate(outcomes, start=1)
        ],
    }


@pytest.fixture
def run(tmp_path: Path) -> Path:
    directory = tmp_path / "runs" / "w439"
    directory.mkdir(parents=True)
    write_job(
        directory,
        "req-gen-01",
        job_id="gen-1",
        retrieval={"status": "text_only", "references": 0},
        route_a=block("picked_none", "picked_none", "reply_invalid"),
    )
    write_job(
        directory,
        "req-gen-02",
        job_id="gen-2",
        retrieval={"status": "references", "references": 1},
        route_a=block("pool_empty", "picked_none", "picked"),
    )
    write_job(
        directory,
        "req-gen-08",
        attempt="arms/old",
        created="2026-10-22T09:00:00Z",
        job_id="gen-8a",
        retrieval={"status": "skipped", "reason": "ledger_untrusted"},
    )
    write_job(
        directory,
        "req-gen-08",
        created="2026-10-22T11:00:00Z",
        job_id="gen-8b",
        retrieval={"status": "references", "references": 1},
        route_a=block("picked", "picked_none", "job_cap"),
    )
    write_job(
        directory,
        "req-gen-09",
        job_id="gen-9",
        retrieval={"status": "references", "references": 0},
        route_a=block("picked", "job_cap", "job_cap"),
    )
    return directory


def test_the_list_holds_the_latest_attempt_of_each_case_with_no_reference(run: Path) -> None:
    report = tool.summarize(run)

    assert (report["jobs_total"], report["cases_total"]) == (5, 4)
    assert [(item["case_id"], item["job_id"], item["cause"]) for item in report["rerun_cases"]] == [
        ("req-gen-01", "gen-1", "no_reference_sent"),
        ("req-gen-09", "gen-9", "no_reference_sent"),
    ]
    # The skipped first attempt of case 08 is superseded by its later attempt, which has one.
    by_job = {item["job_id"]: item for item in report["jobs"]}
    assert (
        by_job["gen-8a"]["cause"] == "retrieval_skipped" and not by_job["gen-8a"]["latest_attempt"]
    )
    assert by_job["gen-8b"]["latest_attempt"] and by_job["gen-8b"]["cause"] == "has_references"


def test_a_row_names_the_route_a_outcomes_and_the_keywords_the_cap_left_out(run: Path) -> None:
    report = tool.summarize(run)

    nine = next(item for item in report["rerun_cases"] if item["case_id"] == "req-gen-09")
    assert nine["route_a_capped_keywords"] == ["G2", "G3"]
    one = next(item for item in report["jobs"] if item["job_id"] == "gen-1")
    assert one["route_a"]["outcomes"] == {"picked_none": 2, "reply_invalid": 1}
    assert one["route_a"]["capped_keywords"] == [] and one["references"] == 0
    assert one["original_prompt_sha256"] == "a" * 64


def test_a_skipped_retrieval_is_listed_with_its_reason_when_it_is_the_latest(
    run: Path,
) -> None:
    write_job(
        run,
        "req-gen-10",
        job_id="gen-10",
        retrieval={"status": "skipped", "reason": "ledger_untrusted"},
    )

    report = tool.summarize(run)

    skipped = [item for item in report["rerun_cases"] if item["case_id"] == "req-gen-10"]
    assert skipped == [
        {
            "case_id": "req-gen-10",
            "job_id": "gen-10",
            "cause": "retrieval_skipped",
            "original_prompt_sha256": "a" * 64,
            "route_a_capped_keywords": [],
        }
    ]
    row = next(item for item in report["jobs"] if item["job_id"] == "gen-10")
    assert row["retrieval_reason"] == "ledger_untrusted" and row["references"] is None


UNRECORDED_COUNTS = [
    pytest.param(None, id="missing"),
    pytest.param(True, id="bool-true"),
    pytest.param(False, id="bool-false"),
    pytest.param(-1, id="negative"),
    pytest.param("2", id="string"),
    pytest.param(1.0, id="float"),
    pytest.param([1], id="list"),
    pytest.param({"n": 1}, id="object"),
]


@pytest.mark.parametrize("count", UNRECORDED_COUNTS)
def test_a_count_that_is_not_a_recorded_non_negative_integer_never_counts_as_sent(
    run: Path, count: Any
) -> None:
    retrieval: dict[str, Any] = {"status": "references"}
    if count is not None:
        retrieval["references"] = count
    write_job(run, "req-gen-11", job_id="gen-11", retrieval=retrieval)

    report = tool.summarize(run)

    row = next(item for item in report["jobs"] if item["job_id"] == "gen-11")
    assert row["cause"] == "references_unrecorded" and row["references"] is None
    assert row["zero_reason"] is None
    assert [i["cause"] for i in report["rerun_cases"] if i["case_id"] == "req-gen-11"] == [
        "references_unrecorded"
    ]


def test_only_a_positive_integer_is_has_references(run: Path) -> None:
    for number, count in enumerate((0, 1, 7), start=20):
        write_job(
            run,
            f"req-gen-{number}",
            job_id=f"gen-{number}",
            retrieval={"status": "references", "references": count},
        )

    causes = {item["job_id"]: item["cause"] for item in tool.summarize(run)["jobs"]}

    assert (causes["gen-20"], causes["gen-21"], causes["gen-22"]) == (
        "no_reference_sent",
        "has_references",
        "has_references",
    )


def snapshot(root: Path) -> dict[str, bytes]:
    return {
        path.relative_to(root).as_posix(): path.read_bytes()
        for path in sorted(root.rglob("*"))
        if path.is_file()
    }


def test_the_tool_is_read_only_and_its_output_is_a_pure_function_of_the_files(
    run: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    root = run.parents[1]
    before = snapshot(root)

    assert tool.main(["--project-root", str(root), "runs/w439"]) == 0
    first = capsys.readouterr().out
    assert tool.main(["--project-root", str(root), "runs/w439"]) == 0
    second = capsys.readouterr().out

    assert first == second and json.loads(first)["rerun_cases"]
    assert snapshot(root) == before


@pytest.mark.parametrize(
    "argument",
    ["../runs/w439", "runs/missing", "w439", "runs", "C:/elsewhere", ".secrets/x"],
)
def test_a_path_outside_runs_or_missing_is_refused(
    run: Path, argument: str, capsys: pytest.CaptureFixture[str]
) -> None:
    assert tool.main(["--project-root", str(run.parents[1]), argument]) == 2
    assert "refused" in capsys.readouterr().err


@pytest.mark.parametrize(
    "content",
    ["not json", '{"a": 1, "a": 2}', "[1, 2]", '{"v": NaN}', "\ufeff"],
)
def test_a_malformed_record_is_refused_never_skipped(
    run: Path, content: str, capsys: pytest.CaptureFixture[str]
) -> None:
    (run / "arms" / "haiku-gen" / "req-gen-01" / "job.json").write_text(content, encoding="utf-8")

    assert tool.main(["--project-root", str(run.parents[1]), "runs/w439"]) == 2
    assert "refused" in capsys.readouterr().err


def test_an_oversized_record_is_refused_not_cut(
    run: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr(tool, "MAX_RECORD_BYTES", 10)

    assert tool.main(["--project-root", str(run.parents[1]), "runs/w439"]) == 2
    assert "input_too_large" in capsys.readouterr().err


def test_a_job_tree_larger_than_the_bound_is_refused(
    run: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(tool, "MAX_JOBS", 2)

    with pytest.raises(tool.ToolError, match="too_many_jobs"):
        tool.summarize(run)


def test_a_directory_the_link_test_marks_is_never_walked(
    run: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Host-independent: the walk skips whatever ``_is_link`` reports (a symlink or a junction).
    write_job(
        run,
        "req-gen-77",
        attempt="arms/linked",
        job_id="gen-77",
        retrieval={"status": "references", "references": 0},
    )
    real = tool._is_link
    monkeypatch.setattr(tool, "_is_link", lambda path: path.name == "linked" or real(path))

    report = tool.summarize(run)

    assert "gen-77" not in {item["job_id"] for item in report["jobs"]}


def test_a_linked_directory_is_never_walked(run: Path, tmp_path: Path) -> None:
    outside = tmp_path / "outside"
    write_job(
        outside, "req-gen-99", job_id="gen-99", retrieval={"status": "references", "references": 0}
    )
    link = run / "arms" / "linked"
    try:
        os.symlink(outside, link, target_is_directory=True)
    except (OSError, NotImplementedError):
        pytest.skip("symbolic links are not available on this host")

    report = tool.summarize(run)

    assert "gen-99" not in {item["job_id"] for item in report["jobs"]}


@pytest.mark.parametrize(
    ("record", "expected"),
    [
        # Skipped: a pipeline defect (S25), never an allowed reason.
        ({"retrieval": {"status": "skipped", "reason": "ledger_untrusted"}}, None),
        (
            {
                "retrieval": {"status": "text_only", "references": 0},
                "merged_vlm": {"retrieval": {"status": "ok", "sent": 0}},
            },
            "no_concept_matched",
        ),
        (
            {
                "retrieval": {
                    "status": "text_only",
                    "references": 0,
                    "reference_trim": {"dropped": [{"outcome": "dropped_by_cap"}]},
                },
                "merged_vlm": {"retrieval": {"status": "ok", "sent": 3}},
            },
            "all_references_dropped",
        ),
        ({"retrieval": {"status": "text_only", "references": 0}}, "reason_unrecorded"),
        # Concepts were found but the merged retrieval was not ok: not "no concept".
        (
            {
                "retrieval": {"status": "text_only", "references": 0},
                "merged_vlm": {"retrieval": {"status": "failed", "sent": 0}},
            },
            "reason_unrecorded",
        ),
        ({"retrieval": "x", "merged_vlm": 3}, "reason_unrecorded"),
    ],
)
def test_the_zero_reference_reason_is_read_from_the_record_alone(
    record: dict[str, Any], expected: str | None
) -> None:
    assert tool.zero_reference_reason(record) == expected


@pytest.mark.parametrize(
    ("excluded", "expected"),
    [
        (None, []),
        ("count_zero", []),
        ([], []),
        (
            [{"reason": "negated"}, {"reason": "count_zero"}, {"reason": "negated"}],
            ["count_zero", "negated"],
        ),
        (
            [{"reason": 3}, "x", {"source": "original"}, {"reason": "removed"}],
            ["removed", "unknown"],
        ),
        # Only the closed set is echoed: a foreign, long or secret-looking string is "unknown".
        (
            [
                {"reason": "negation_scope_unproven"},
                {"reason": "query_unsupported"},
                {"reason": "keyword_limit_exceeded"},
                {"reason": "count_unproven"},
                {"reason": "sk-ant-" + "x" * 500},
                {"reason": "Count_Zero"},
                {"reason": ""},
            ],
            [
                "count_unproven",
                "keyword_limit_exceeded",
                "negation_scope_unproven",
                "query_unsupported",
                "unknown",
            ],
        ),
    ],
)
def test_the_excluded_reasons_are_read_from_the_record_and_are_not_a_zero_reason(
    excluded: Any, expected: list[str]
) -> None:
    retrieval: dict[str, Any] = {"status": "text_only", "references": 0}
    if excluded is not None:
        retrieval["excluded"] = excluded
    assert tool.excluded_reasons(retrieval) == expected
    assert tool.zero_reference_reason({"retrieval": retrieval}) == "reason_unrecorded"


def test_the_row_of_a_zero_reference_job_carries_its_reason(run: Path) -> None:
    rows = {row["case_id"]: row for row in tool.summarize(run)["jobs"] if row["job_id"] != "gen-8a"}

    assert rows["req-gen-01"]["zero_reason"] == "reason_unrecorded"
    assert rows["req-gen-02"]["zero_reason"] is None
    skipped = tool.describe(
        write_job(
            run,
            "req-gen-10",
            job_id="gen-10",
            retrieval={"status": "skipped", "reason": "ledger_untrusted"},
        ),
        run,
    )
    assert skipped["cause"] == "retrieval_skipped" and skipped["zero_reason"] is None


def test_the_excluded_reason_set_mirrors_the_service_literals() -> None:
    statuses = set(get_args(KeywordStatus)) - {"request"}
    assert set(tool.EXCLUDED_REASONS) == {*get_args(ExclusionReason), *statuses}


_ABSENT = object()
_BUNDLE_SHA = "b" * 64
_PROMPT_SHA = "a" * 64
_POOL_SHA = "d" * 64
_REPLY_SHA = "e" * 64


def make_r15_route_a_record(
    outcomes: tuple[str, ...] = (PICKED_NONE, POOL_EMPTY),
    *,
    record_version: str = "3",
    provider: str = "claude",
    job_id: str = "gen-cnt-01",
) -> dict[str, Any]:
    """Synthetic r15-shaped generation record where Route-A evaluated every requested keyword."""
    req_ids = [f"req-{index}" for index in range(1, len(outcomes) + 1)]
    rows: list[KeywordSelectionRecord] = []
    dispatched = 0
    ok = 0
    for index, (req_id, outcome) in enumerate(zip(req_ids, outcomes, strict=True), start=1):
        called = outcome in (PICKED_NONE, PICKED, PICK_AMBIGUOUS, REPLY_INVALID)
        if called:
            dispatched += 1
        if outcome in (PICKED_NONE, PICKED, PICK_AMBIGUOUS):
            ok += 1
        candidates = (
            [
                {
                    "wire_id": "w1",
                    "concept_id": "concept-1",
                    "name": "Concept 1",
                    "score": 0.61,
                    "asset_ids": ["asset-1"] if outcome == PICKED else [],
                }
            ]
            if outcome != POOL_EMPTY
            else []
        )
        rows.append(
            KeywordSelectionRecord(
                keyword_id=f"G{index}",
                requirement_id=req_id,
                query=f"object {index}",
                outcome=outcome,
                pool_sha256=_POOL_SHA,
                candidates=candidates,
                relations={"concept-1": "same" if outcome == PICKED else "unrelated"}
                if outcome in (PICKED_NONE, PICKED)
                else {},
                reading="checked" if outcome in (PICKED_NONE, PICKED) else None,
                pick="concept-1" if outcome == PICKED else None,
                reply_sha256=_REPLY_SHA if called else None,
                calls=1 if called else 0,
                bound_assets=["asset-1"] if outcome == PICKED else [],
                bound_records=["record-1"] if outcome == PICKED else [],
                pool_rank=index if outcome != POOL_EMPTY else None,
                rank_score=0.61 if outcome != POOL_EMPTY else None,
                context={"status": "not_requested", "user_text_sha256": "f" * 64}
                if called
                else {"status": "not_requested"},
            )
        )
    if provider == "local":
        cs = ConceptSelectionJobRecord(
            label="experimental_local_route_a",
            provider_id="local",
            model_id="qwen35-2b",
            arm_id=None,
            window_decision=None,
            arm_role=None,
            vlm_stage="planner",
            prompt_id="concept_select_guard_pc_r1",
            prompt_sha256="c" * 64,
            pick_relations=("same",),
            max_calls_per_job=3,
            order_policy="planner_order",
            context_mode="none",
            context_max_characters=200,
            missing_context="keyword_only",
            pool_concurrency=2,
            reply_excerpt_bytes=512,
            calls_dispatched=dispatched,
            calls_ok=ok,
            ledger_calls=dispatched,
            keywords=rows,
        ).as_record()
        cs["evidence_class"] = EVIDENCE_CLASS_LOCAL
        cs["route"] = ROUTE_LOCAL
        if record_version == "2":
            cs["provider_id"] = "vlm-role"
    else:
        cs = ConceptSelectionJobRecord(
            label="experimental_claude_route_a",
            provider_id="claude",
            model_id="claude-haiku-4-5",
            arm_id="arm-896",
            window_decision="896",
            arm_role="concept_select_primary",
            prompt_id="concept_select_guard_pc_r1",
            prompt_sha256="c" * 64,
            pick_relations=("same",),
            max_calls_per_job=3,
            order_policy="planner_order",
            context_mode="none",
            context_max_characters=200,
            missing_context="keyword_only",
            pool_concurrency=2,
            reply_excerpt_bytes=512,
            calls_dispatched=dispatched,
            calls_ok=ok,
            ledger_calls=dispatched,
            keywords=rows,
        ).as_record()
        cs["evidence_class"] = EVIDENCE_CLASS
        cs["route"] = ROUTE_PRIMARY_CLOUD
        if record_version == "2":
            cs["provider_id"] = "claude-api"
    cs["record_version"] = record_version
    cs["parser_version"] = PARSER_VERSION
    return {
        "original_prompt_sha256": _PROMPT_SHA,
        "concept_selection": cs,
        "retrieval": {
            "status": "text_only",
            "failure": None,
            "bundle_sha256": _BUNDLE_SHA,
            "references": 0,
            "cap_reasons": [],
            "reference_trim": reference_trim_record(
                bundle_sha256=_BUNDLE_SHA, limit=4, sent=[], allocations=()
            ),
            "catalogue_selection": dict(zip(req_ids, outcomes, strict=True)),
            "stages": reference_stage_record(
                {
                    "job_id": job_id,
                    "profile_sha256": "1" * 64,
                    "ledger_sha256": "2" * 64,
                    "bundle_sha256": _BUNDLE_SHA,
                    "service_bundle_sha256": None,
                    "requested": req_ids,
                    "catalogue_unselected": list(req_ids),
                    "candidates": [],
                    "verification": [],
                    "kept": [],
                }
            ),
            "keyword_judge": {
                "asked": len(req_ids),
                "requested": len(req_ids),
                "segments": len(req_ids),
                "ledger_mode": "trusted_keyword_judge",
                "judge": {
                    "calls": 1,
                    "failure": None,
                    "status": "judged",
                    "unknown_policy": "exclude",
                    "verdicts": {f"G{i}": "affirmed" for i in range(1, len(req_ids) + 1)},
                },
            },
        },
    }


@pytest.mark.parametrize(
    ("outcomes", "record_version", "provider"),
    [
        ((PICKED_NONE,), "3", "claude"),
        ((POOL_EMPTY,), "3", "claude"),
        ((PICKED_NONE, POOL_EMPTY), "3", "claude"),
        ((PICKED_NONE, POOL_EMPTY, PICKED_NONE), "2", "claude"),
        ((PICKED_NONE, POOL_EMPTY), "3", "local"),
        ((POOL_EMPTY, PICKED_NONE), "2", "local"),
    ],
)
def test_route_a_all_unselected_picked_none_or_pool_empty_is_no_concept_matched(
    tmp_path: Path, outcomes: tuple[str, ...], record_version: str, provider: str
) -> None:
    record = make_r15_route_a_record(outcomes, record_version=record_version, provider=provider)
    assert tool.zero_reference_reason(record) == tool.REASON_NO_CONCEPT
    job_dir = tmp_path / "runs" / "r15" / "gen-cnt-01"
    job_dir.mkdir(parents=True)
    job_path = job_dir / tool.JOB_FILE
    job_path.write_text(
        json.dumps(
            {
                "job_id": "gen-cnt-01",
                "state": "completed_unverified",
                "created_at": "2026-12-08T00:00:00Z",
                "record": record,
            }
        ),
        encoding="utf-8",
    )
    row = tool.describe(job_path, tmp_path / "runs" / "r15")
    assert row["cause"] == tool.CAUSE_NONE_SENT
    assert row["zero_reason"] == tool.REASON_NO_CONCEPT


def _mutate_path(root: dict[str, Any], path: str, value: Any) -> None:
    target: Any = root
    *parents, leaf = path.split(".")
    for key in parents:
        target = target[int(key)] if key.isdigit() else target[key]
    if value is _ABSENT:
        del target[leaf]
    else:
        target[leaf] = value


@pytest.mark.parametrize(
    ("path", "value", "expected"),
    [
        # Sibling outcomes in both catalogue_selection and concept_selection (mismatch-free).
        ("retrieval.catalogue_selection.req-1", PICKED, tool.REASON_UNRECORDED),
        ("retrieval.catalogue_selection.req-1", PICK_AMBIGUOUS, tool.REASON_UNRECORDED),
        ("retrieval.catalogue_selection.req-1", REPLY_INVALID, tool.REASON_UNRECORDED),
        ("retrieval.catalogue_selection.req-1", JOB_CAP, tool.REASON_UNRECORDED),
        ("retrieval.catalogue_selection.req-1", POOL_UNAVAILABLE, tool.REASON_UNRECORDED),
        # Top-level retrieval / record invariants.
        ("merged_vlm", {}, tool.REASON_UNRECORDED),
        ("retrieval.untrusted", {}, tool.REASON_UNRECORDED),
        ("retrieval.status", "skipped", None),
        ("retrieval.status", "unavailable", tool.REASON_UNRECORDED),
        ("retrieval.status", "references", tool.REASON_UNRECORDED),
        ("retrieval.references", 1, tool.REASON_UNRECORDED),
        ("retrieval.references", False, tool.REASON_UNRECORDED),
        ("retrieval.failure", _ABSENT, tool.REASON_UNRECORDED),
        ("retrieval.failure", "knowledge_timeout", "retrieval_failed:knowledge_timeout"),
        ("retrieval.failure", "unexpected_code", "retrieval_failed:unknown"),
        # keyword_judge invariants.
        ("retrieval.keyword_judge.ledger_mode", "untrusted", tool.REASON_UNRECORDED),
        ("retrieval.keyword_judge.judge.status", "failed", tool.REASON_UNRECORDED),
        ("retrieval.keyword_judge.judge.failure", "timeout", tool.REASON_UNRECORDED),
        ("retrieval.keyword_judge.judge.failure", _ABSENT, tool.REASON_UNRECORDED),
        ("retrieval.keyword_judge.requested", 0, tool.REASON_UNRECORDED),
        ("retrieval.keyword_judge.requested", True, tool.REASON_UNRECORDED),
        ("retrieval.keyword_judge.requested", 3, tool.REASON_UNRECORDED),
        # reference_trim invariants.
        ("retrieval.reference_trim.sent", ["asset-1"], tool.REASON_UNRECORDED),
        (
            "retrieval.reference_trim.dropped",
            [{"keyword_id": "G1", "reference_asset_id": "a", "outcome": "dropped_by_cap"}],
            tool.REASON_ALL_DROPPED,
        ),
        ("retrieval.reference_trim.bundle_sha256", "f" * 64, tool.REASON_UNRECORDED),
        ("retrieval.reference_trim.sha256", "f" * 64, tool.REASON_UNRECORDED),
        ("retrieval.bundle_sha256", "B" * 64, tool.REASON_UNRECORDED),
        # stages invariants.
        ("retrieval.stages", _ABSENT, tool.REASON_UNRECORDED),
        ("retrieval.stages.record_version", "2", tool.REASON_UNRECORDED),
        ("retrieval.stages.record_version", 1, tool.REASON_UNRECORDED),
        ("retrieval.stages.bundle_sha256", "f" * 64, tool.REASON_UNRECORDED),
        ("retrieval.stages.sha256", "f" * 64, tool.REASON_UNRECORDED),
        ("retrieval.stages.sha256", _ABSENT, tool.REASON_UNRECORDED),
        ("retrieval.stages.source_sha256", "f" * 64, tool.REASON_UNRECORDED),
        ("retrieval.stages.job_id", "", tool.REASON_UNRECORDED),
        ("retrieval.stages.service_bundle_sha256", "f" * 64, tool.REASON_UNRECORDED),
        ("retrieval.stages.service_bundle_sha256", _ABSENT, tool.REASON_UNRECORDED),
        (
            "retrieval.stages.candidates",
            [{"requirement_id": "req-1", "eligible_pool": 0, "frozen": 0}],
            tool.REASON_UNRECORDED,
        ),
        ("retrieval.stages.kept", ["asset-1"], tool.REASON_UNRECORDED),
        (
            "retrieval.stages.verification",
            [{"asset_id": "a", "verdict": "drop"}],
            tool.REASON_UNRECORDED,
        ),
        ("retrieval.stages.catalogue_unselected", ["req-1"], tool.REASON_UNRECORDED),
        ("retrieval.stages.catalogue_unselected", ["req-2", "req-1"], tool.REASON_UNRECORDED),
        ("retrieval.stages.catalogue_unselected", _ABSENT, tool.REASON_UNRECORDED),
        ("retrieval.stages.requested", ["req-1", "req-1"], tool.REASON_UNRECORDED),
        ("retrieval.stages.requested", ["", "req-2"], tool.REASON_UNRECORDED),
        # catalogue_selection invariants.
        ("retrieval.catalogue_selection", _ABSENT, tool.REASON_UNRECORDED),
        ("retrieval.catalogue_selection", {"req-1": PICKED_NONE}, tool.REASON_UNRECORDED),
        (
            "retrieval.catalogue_selection",
            {"req-1": PICKED_NONE, "req-2": POOL_EMPTY, "req-3": POOL_EMPTY},
            tool.REASON_UNRECORDED,
        ),
        # concept_selection invariants.
        ("concept_selection", _ABSENT, tool.REASON_UNRECORDED),
        (
            "concept_selection",
            {"status": "skipped", "reason": "ledger_untrusted"},
            tool.REASON_UNRECORDED,
        ),
        ("concept_selection.record_version", "1", tool.REASON_UNRECORDED),
        ("concept_selection.record_version", "4", tool.REASON_UNRECORDED),
        ("concept_selection.refusal", "cloud_not_allowed", tool.REASON_UNRECORDED),
        ("concept_selection.stage_outcome", "stage_error", tool.REASON_UNRECORDED),
        ("concept_selection.calls_ok", 0, tool.REASON_UNRECORDED),
        ("concept_selection.calls_dispatched", True, tool.REASON_UNRECORDED),
        ("concept_selection.calls_ok", True, tool.REASON_UNRECORDED),
        ("concept_selection.ledger_calls", 0, tool.REASON_UNRECORDED),
        ("concept_selection.ledger_calls", None, tool.REASON_UNRECORDED),
        ("concept_selection.keywords.0.outcome", POOL_EMPTY, tool.REASON_UNRECORDED),
        ("concept_selection.keywords.0.outcome", PICK_AMBIGUOUS, tool.REASON_UNRECORDED),
        ("concept_selection.keywords.0.pick", "concept-1", tool.REASON_UNRECORDED),
        ("concept_selection.keywords.0.bound_assets", ["asset-1"], tool.REASON_UNRECORDED),
        ("concept_selection.keywords.0.bound_records", ["record-1"], tool.REASON_UNRECORDED),
        (
            "concept_selection.keywords.0.reference_outcomes",
            {"asset-1": "sent"},
            tool.REASON_UNRECORDED,
        ),
        ("concept_selection.keywords.1.calls", 1, tool.REASON_UNRECORDED),
        ("concept_selection.keywords.1.keyword_id", "G1", tool.REASON_UNRECORDED),
        ("concept_selection.keywords.1.requirement_id", "req-other", tool.REASON_UNRECORDED),
    ],
)
def test_route_a_fail_closed_refuses_every_deviation_from_complete_zero_proof(
    path: str, value: Any, expected: str | None
) -> None:
    record = make_r15_route_a_record((PICKED_NONE, POOL_EMPTY))
    _mutate_path(record, path, value)
    assert tool.zero_reference_reason(record) == expected


@pytest.mark.parametrize(
    "outcome", [PICKED, PICK_AMBIGUOUS, REPLY_INVALID, JOB_CAP, POOL_UNAVAILABLE]
)
def test_route_a_consistent_sibling_outcome_across_both_blocks_stays_unrecorded(
    outcome: str,
) -> None:
    record = make_r15_route_a_record((PICKED_NONE, outcome))
    assert tool.zero_reference_reason(record) == tool.REASON_UNRECORDED


def test_route_a_stage_failure_record_and_partial_rows_stay_unrecorded() -> None:
    record = make_r15_route_a_record((PICKED_NONE, POOL_EMPTY))
    stage_failure = copy.deepcopy(record)
    stage_failure["concept_selection"] = {
        "label": "experimental_claude_route_a",
        "evidence_class": EVIDENCE_CLASS,
        "qwen_2b_evidence": False,
        "arm_role": "concept_select_primary",
        "window_decision": "896",
        "stage_outcome": "stage_timeout",
    }
    assert tool.zero_reference_reason(stage_failure) == tool.REASON_UNRECORDED

    truncated_rows = copy.deepcopy(record)
    truncated_rows["concept_selection"]["keywords"].pop()
    assert tool.zero_reference_reason(truncated_rows) == tool.REASON_UNRECORDED

    zero_calls = copy.deepcopy(record)
    zero_calls["concept_selection"]["calls_dispatched"] = 0
    zero_calls["concept_selection"]["calls_ok"] = 0
    zero_calls["concept_selection"]["ledger_calls"] = 0
    assert tool.zero_reference_reason(zero_calls) == tool.REASON_UNRECORDED

    over_dispatched = copy.deepcopy(record)
    over_dispatched["concept_selection"]["keywords"][0]["calls"] = 2
    over_dispatched["concept_selection"]["calls_dispatched"] = 2
    over_dispatched["concept_selection"]["calls_ok"] = 1
    over_dispatched["concept_selection"]["ledger_calls"] = 1
    assert tool.zero_reference_reason(over_dispatched) == tool.REASON_UNRECORDED

    pool_extra_call = make_r15_route_a_record((POOL_EMPTY, POOL_EMPTY))
    pool_extra_call["concept_selection"]["calls_dispatched"] = 1
    pool_extra_call["concept_selection"]["calls_ok"] = 1
    pool_extra_call["concept_selection"]["ledger_calls"] = 1
    assert tool.zero_reference_reason(pool_extra_call) == tool.REASON_UNRECORDED

    pn_call0_no_hash = make_r15_route_a_record((PICKED_NONE, PICKED_NONE))
    pn_call0_no_hash["concept_selection"]["keywords"][0]["calls"] = 0
    pn_call0_no_hash["concept_selection"]["keywords"][0]["reply_sha256"] = None
    pn_call0_no_hash["concept_selection"]["keywords"][1]["calls"] = 2
    assert tool.zero_reference_reason(pn_call0_no_hash) == tool.REASON_UNRECORDED

    pn_bad_hash = make_r15_route_a_record((PICKED_NONE,))
    pn_bad_hash["concept_selection"]["keywords"][0]["reply_sha256"] = "BAD"
    assert tool.zero_reference_reason(pn_bad_hash) == tool.REASON_UNRECORDED

    for record_version in ("2", "3"):
        claude_ledger_none = make_r15_route_a_record(
            (PICKED_NONE, POOL_EMPTY), record_version=record_version, provider="claude"
        )
        claude_ledger_none["concept_selection"]["ledger_calls"] = None
        assert tool.zero_reference_reason(claude_ledger_none) == tool.REASON_UNRECORDED

    local_ledger_none = make_r15_route_a_record((PICKED_NONE,), provider="local")
    local_ledger_none["concept_selection"]["ledger_calls"] = None
    assert tool.zero_reference_reason(local_ledger_none) == tool.REASON_UNRECORDED

    # F3: stages canonical digest, job_id binding, and required verification == [] checks.
    def _restage(stages: dict[str, Any]) -> None:
        body = {key: value for key, value in stages.items() if key != "sha256"}
        raw = json.dumps(
            body, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False
        ).encode("utf-8")
        stages["sha256"] = hashlib.sha256(raw).hexdigest()

    missing_verification = copy.deepcopy(record)
    del missing_verification["retrieval"]["stages"]["verification"]
    _restage(missing_verification["retrieval"]["stages"])
    assert tool.zero_reference_reason(missing_verification) == tool.REASON_UNRECORDED

    tampered_stages = copy.deepcopy(record)
    tampered_stages["retrieval"]["stages"]["job_id"] = "gen-foreign"
    assert tool.zero_reference_reason(tampered_stages) == tool.REASON_UNRECORDED

    mismatched_job_id = copy.deepcopy(record)
    mismatched_job_id["retrieval"]["stages"]["job_id"] = "gen-other"
    _restage(mismatched_job_id["retrieval"]["stages"])
    assert (
        tool.zero_reference_reason(mismatched_job_id, job_id="gen-cnt-01") == tool.REASON_UNRECORDED
    )
    assert tool.zero_reference_reason(record, job_id="gen-cnt-01") == tool.REASON_NO_CONCEPT

    with_keyword_resolution = copy.deepcopy(record)
    with_keyword_resolution["retrieval"]["keyword_resolution"] = {
        "record_version": "1",
        "bundle_sha256": _BUNDLE_SHA,
        "request_sha256": "f" * 64,
        "service_bundle_sha256": None,
        "above_threshold_counts": [0, 0],
    }
    assert tool.zero_reference_reason(with_keyword_resolution) == tool.REASON_UNRECORDED


@given(
    outcomes=st.lists(
        st.sampled_from(
            [
                PICKED_NONE,
                POOL_EMPTY,
                PICKED,
                PICK_AMBIGUOUS,
                REPLY_INVALID,
                JOB_CAP,
                POOL_UNAVAILABLE,
            ]
        ),
        min_size=1,
        max_size=4,
    ),
    record_version=st.sampled_from(["1", "2", "3", "4"]),
    calls_mismatch=st.booleans(),
    partial_unselected=st.booleans(),
    non_null_service_bundle=st.booleans(),
    non_empty_candidates=st.booleans(),
    non_empty_kept=st.booleans(),
    refusal=st.one_of(st.none(), st.just("cloud_not_allowed")),
    failure=st.booleans(),
    untrusted=st.booleans(),
    merged=st.booleans(),
)
def test_property_route_a_no_concept_is_strict_fail_closed_allowlist(
    outcomes: list[str],
    record_version: str,
    calls_mismatch: bool,
    partial_unselected: bool,
    non_null_service_bundle: bool,
    non_empty_candidates: bool,
    non_empty_kept: bool,
    refusal: str | None,
    failure: bool,
    untrusted: bool,
    merged: bool,
) -> None:
    build_version = "3" if record_version == "1" else record_version
    if build_version == "4":
        record = make_r15_route_a_record(tuple(outcomes), record_version="3")
        record["concept_selection"]["record_version"] = "4"
    else:
        record = make_r15_route_a_record(tuple(outcomes), record_version=build_version)
    if record_version == "1":
        record["concept_selection"]["record_version"] = "1"
        for field in (
            "order_policy",
            "context_mode",
            "context_max_characters",
            "missing_context",
            "pool_concurrency",
            "reply_excerpt_bytes",
        ):
            record["concept_selection"][field] = None
        for row in record["concept_selection"]["keywords"]:
            row["pool_rank"] = None
            row["rank_score"] = None
            row["context"] = None
    if calls_mismatch and record["concept_selection"]["calls_dispatched"] > 0:
        record["concept_selection"]["calls_ok"] -= 1
    if partial_unselected:
        record["retrieval"]["stages"]["catalogue_unselected"] = record["retrieval"]["stages"][
            "catalogue_unselected"
        ][:-1]
    if non_null_service_bundle:
        record["retrieval"]["stages"]["service_bundle_sha256"] = "e" * 64
    if non_empty_candidates:
        record["retrieval"]["stages"]["candidates"] = [
            {"requirement_id": "req-1", "eligible_pool": 1, "frozen": 0}
        ]
    if non_empty_kept:
        record["retrieval"]["stages"]["kept"] = ["asset-1"]
    if refusal is not None:
        record["concept_selection"]["refusal"] = refusal
    if failure:
        record["retrieval"]["failure"] = "knowledge_timeout"
    if untrusted:
        record["retrieval"]["untrusted"] = {}
    if merged:
        record["merged_vlm"] = {}

    actual_calls_mismatch = (
        record["concept_selection"]["calls_ok"] != record["concept_selection"]["calls_dispatched"]
    )
    allowed = (
        all(item in (PICKED_NONE, POOL_EMPTY) for item in outcomes)
        and record_version in ("2", "3")
        and not actual_calls_mismatch
        and not partial_unselected
        and not non_null_service_bundle
        and not non_empty_candidates
        and not non_empty_kept
        and refusal is None
        and not failure
        and not untrusted
        and not merged
    )
    assert (tool.zero_reference_reason(record) == tool.REASON_NO_CONCEPT) is allowed
