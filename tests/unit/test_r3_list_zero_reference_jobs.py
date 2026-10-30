"""R3-ROUTEA-CONTEXT: the read-only list of run jobs that sent no reference (decision 446).

Synthetic run directories only; the tool reads ``job.json`` files, never writes, never follows a
link and refuses anything it cannot read. CPU only, no network, no key.

Invariant under test: every case's latest attempt with zero references (or no retrieval) is listed
with its cause and route-A facts, a case with references is not, and the output is a pure function
of the files.
"""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any, get_args

import pytest

from image_correction.auto_reference_evidence import ExclusionReason
from image_correction.auto_reference_keywords import KeywordStatus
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
