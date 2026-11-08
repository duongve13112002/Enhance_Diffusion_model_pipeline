"""Offline analysis of the T-FOLD-RISKS live harness (``scripts/r3_a0/fold_risks_live.py``).

The set loader (hash refusal), the per-case flag-only versus checked fold of one recorded reply
pair, the gate numbers, the project-root path resolution, the per-call log and the profile
deriver's paths. The glue that starts the runtime and calls a model is covered by the live smoke
only. Labelled doubles only.
"""

from __future__ import annotations

import argparse
import asyncio
import hashlib
import importlib.util
import json
import sys
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
import yaml

from tests.unit import ledger_fold_shapes as shapes
from tests.unit.test_fold_order_check import (
    DEPICTION_TEXT,
    HAT,
    HAT_REPLY,
    ORDER_TEXT,
)
from tests.unit.test_fold_risks_set import PATH as SET_PATH
from tests.unit.test_fold_risks_set import SET_SHA256

SCRIPT = Path(__file__).resolve().parents[2] / "scripts" / "r3_a0" / "fold_risks_live.py"
LIMITS: dict[str, Any] = {
    "max_atomic_excerpt_units": 4,
    "min_blocking_uncovered_run_units": 1,
    "max_uncovered_unit_fraction": 0.34,
    "max_response_bytes": 65_536,
}


def load_script() -> Any:
    sys.path.insert(0, str(SCRIPT.parent))
    try:
        spec = importlib.util.spec_from_file_location("fold_risks_live_under_test", SCRIPT)
        assert spec is not None
        assert spec.loader is not None
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
    finally:
        sys.path.remove(str(SCRIPT.parent))
    return module


LIVE = load_script()


def row(stratum: str = "T") -> dict[str, Any]:
    return {"id": "X-1", "stratum": stratum, "prompt": HAT, "verb": "Remove"}


def analyse(check_reply: str | None, planner_reply: str | None = HAT_REPLY) -> dict[str, Any]:
    result: dict[str, Any] = LIVE.analyse_case(
        row(), shapes.envelope(HAT), planner_reply, check_reply, **LIMITS
    )
    return result


def test_the_set_loader_accepts_the_pinned_file_and_refuses_any_other_hash() -> None:
    assert len(LIVE.load_set(SET_PATH, SET_SHA256)) == 72
    with pytest.raises(SystemExit, match="sha256 mismatch"):
        LIVE.load_set(SET_PATH, "0" * 64)


def test_an_order_reading_drops_the_verb_in_both_folds() -> None:
    result = analyse(ORDER_TEXT)
    assert result["verb_dropped_flag_only"] is True
    assert result["verb_dropped_checked"] is True
    assert result["candidates"][0]["role"] == "order"
    assert result["candidates"][0]["on_labelled_verb"] is True


def test_a_depiction_reading_keeps_the_verb_that_the_flag_alone_would_drop() -> None:
    result = analyse(DEPICTION_TEXT)
    assert result["verb_dropped_flag_only"] is True
    assert result["verb_dropped_checked"] is False


def test_a_missing_or_garbled_check_reply_keeps_the_event() -> None:
    for reply in (None, "not json", '{"verdicts": [{"candidate": 9, "role": "order"}]}'):
        result = analyse(reply)
        assert result["verb_dropped_flag_only"] is True
        # Without any reply the offline checked fold equals the flag-only one only when no
        # check ran (None); a reply that fails the strict parser confirms nothing.
        assert result["verb_dropped_checked"] is (reply is None)


def test_an_unparsed_planner_reply_is_recorded_and_not_analysed() -> None:
    assert analyse(ORDER_TEXT, planner_reply="not json")["planner_reply_parsed"] is False
    assert analyse(ORDER_TEXT, planner_reply=None)["planner_reply_parsed"] is False


def test_the_summary_counts_gates_per_stratum() -> None:
    def case(stratum: str, check: str, ident: str) -> dict[str, Any]:
        item = {**row(stratum), "id": ident}
        item["analysis"] = LIVE.analyse_case(item, shapes.envelope(HAT), HAT_REPLY, check, **LIMITS)
        return item

    rows = [
        case("T", ORDER_TEXT, "T1"),
        case("T", DEPICTION_TEXT, "T2"),
        case("D", DEPICTION_TEXT, "D1"),
        case("D", ORDER_TEXT, "D2"),
    ]
    summary = LIVE.summarise(rows)
    assert summary["G3_true_command_cases"] == 2
    assert summary["G3_true_command_fold_flag_only"] == 2
    assert summary["G3_true_command_fold_checked"] == 1
    assert summary["G3_ratio_checked_to_flag_only"] == 0.5
    assert summary["G1_lookalike_cases"] == 2
    assert summary["G1_lookalike_dropped_flag_only"] == 2
    assert summary["G1_lookalike_dropped_checked"] == 1
    assert summary["flag_recall_T"] == 2
    json.dumps(summary)


BASE_ARGS = [
    "--profile", "p.yaml", "--project-root", ".", "--set-file", "s.json", "--set-sha256", "0",
    "--arm", "Q", "--concurrency", "1", "--gpu-sample-seconds", "1", "--out", "o",
]  # fmt: skip


CLAUDE = ["--route", "claude"]


@pytest.mark.parametrize(
    "extra",
    [
        ["--route", "claude"],  # no cases
        ["--route", "claude", "--cases", "en-T1", "--max-calls", "1"],  # below two per case
        ["--route", "claude", "--cases", "en-T1"],  # the paid-call cap is required, no default
        ["--route", "local", "--max-calls", "5"],  # a local route makes no paid call
    ],
)
def test_the_harness_refuses_an_unbounded_or_inconsistent_paid_call_cap(extra: list[str]) -> None:
    with pytest.raises(SystemExit) as stop:
        LIVE.main([*BASE_ARGS, *extra])
    assert stop.value.code == 2


def ledger_window(total: int | None, planner: int | None) -> SimpleNamespace:
    """The two limit fields of ``claude.ledger`` that the cap pre-check reads."""

    return SimpleNamespace(max_successful_calls=total, role_limits=SimpleNamespace(planner=planner))


@pytest.mark.parametrize(
    ("total", "planner", "ceiling"),
    [(10, 3, 3), (3, 10, 3), (7, 7, 7), (10, None, 10), (None, 4, 4), (None, None, None)],
)
def test_the_planner_call_ceiling_is_the_lowest_of_the_window_limits(
    total: int | None, planner: int | None, ceiling: int | None
) -> None:
    assert LIVE.planner_call_ceiling(ledger_window(total, planner)) == ceiling


@pytest.mark.parametrize(
    ("total", "planner", "max_calls", "refused"),
    [
        (10, 3, 4, True),
        (10, 3, 3, False),
        (3, 10, 4, True),
        (3, 10, 3, False),
        (None, None, 99, False),
    ],
)
def test_a_cap_above_the_lowest_window_limit_is_refused_before_any_paid_call(
    total: int | None, planner: int | None, max_calls: int, refused: bool
) -> None:
    window = ledger_window(total, planner)
    if not refused:
        LIVE.require_cap_within_window(max_calls, window)
        return
    with pytest.raises(SystemExit, match="exceeds the profile's planner window"):
        LIVE.require_cap_within_window(max_calls, window)


def test_the_set_file_is_the_one_the_harness_pins() -> None:
    assert json.loads(SET_PATH.read_text(encoding="utf-8"))["set_id"] == LIVE.SET_ID


# --- path arguments: read against --project-root, contained in it (never the working directory)


def path_args(root: Path, **override: str) -> argparse.Namespace:
    values = {"profile": "p.yaml", "set_file": "s.json", "out": "o"}
    values.update(override)
    return argparse.Namespace(
        project_root=root, **{key: Path(value) for key, value in values.items()}
    )


@pytest.fixture
def two_trees(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> tuple[Path, Path]:
    root, elsewhere = tmp_path / "root", tmp_path / "elsewhere"
    root.mkdir()
    elsewhere.mkdir()
    monkeypatch.chdir(elsewhere)
    return root, elsewhere


def test_every_path_argument_is_read_against_the_project_root_not_the_working_directory(
    two_trees: tuple[Path, Path],
) -> None:
    root, _ = two_trees
    paths = LIVE.resolve_paths(path_args(root))
    resolved = root.resolve()
    assert paths.root == resolved
    assert paths.profile == resolved / "p.yaml"
    assert paths.set_file == resolved / "s.json"
    assert paths.out == resolved / "o"
    assert "claude_ledger" not in paths._fields  # the profile names the ledger, not an argument


@pytest.mark.parametrize("field", ["profile", "set_file", "out"])
@pytest.mark.parametrize("bad", ["../escape.yaml", "ABSOLUTE_OUTSIDE"])
def test_a_path_argument_outside_the_project_root_is_refused(
    two_trees: tuple[Path, Path], field: str, bad: str
) -> None:
    root, elsewhere = two_trees
    value = str(elsewhere / "x.yaml") if bad == "ABSOLUTE_OUTSIDE" else bad
    with pytest.raises(SystemExit, match="path argument refused"):
        LIVE.resolve_paths(path_args(root, **{field: value}))


def test_an_absolute_path_inside_the_project_root_is_kept(two_trees: tuple[Path, Path]) -> None:
    root, _ = two_trees
    inside = root / "configs" / "p.yaml"
    assert LIVE.resolve_paths(path_args(root, profile=str(inside))).profile == inside.resolve()


def test_a_missing_project_root_is_refused(tmp_path: Path) -> None:
    with pytest.raises(SystemExit, match="path argument refused"):
        LIVE.resolve_paths(path_args(tmp_path / "absent"))


def run_args(root: Path, *extra: str) -> list[str]:
    return [
        "--profile", "configs/p.yaml", "--project-root", str(root), "--set-file", "s.json",
        "--set-sha256", SET_SHA256, "--arm", "Q", "--route", "local", "--concurrency", "1",
        "--gpu-sample-seconds", "1", "--out", "o", *extra,
    ]  # fmt: skip


def test_the_run_reads_the_set_file_and_the_profile_from_the_project_root(
    two_trees: tuple[Path, Path], monkeypatch: pytest.MonkeyPatch
) -> None:
    root, _ = two_trees
    (root / "s.json").write_bytes(SET_PATH.read_bytes())
    seen: list[tuple[Path, Path]] = []

    def capture(profile: Path, project_root: Path) -> Any:
        seen.append((profile, project_root))
        raise SystemExit("captured")

    import image_correction.config as config

    monkeypatch.setattr(config, "load_runtime_settings", capture)
    with pytest.raises(SystemExit, match="captured"):
        LIVE.main(run_args(root))
    assert seen == [(root.resolve() / "configs" / "p.yaml", root.resolve())]


def test_the_run_refuses_an_out_path_outside_the_root_before_any_model_call(
    two_trees: tuple[Path, Path],
) -> None:
    root, elsewhere = two_trees
    arguments = run_args(root)
    arguments[arguments.index("o")] = str(elsewhere / "o")
    with pytest.raises(SystemExit, match="path argument refused"):
        LIVE.main(arguments)


# --- the call log: one entry per call, in call order, with the prompt text


class FakeInner:
    """A labelled double of the primary provider: scripted replies, no model."""

    def __init__(self, planner: list[str], checker: str | BaseException) -> None:
        self.planner, self.checker = list(planner), checker

    async def complete(self, **kwargs: Any) -> Any:
        return SimpleNamespace(content=self.planner.pop(0))

    async def check_order(self, **kwargs: Any) -> Any:
        if isinstance(self.checker, BaseException):
            raise self.checker
        return SimpleNamespace(content=self.checker)


def planner_prompt(text: str) -> Any:
    return SimpleNamespace(
        prompt_revision="rev-p",
        sha256="a" * 64,
        system_text=f"sys {text}",
        user_text=f"user {text}",
    )


def checker_prompt() -> Any:
    from image_correction.fold_order_check import render_order_check
    from image_correction.requirement_ledger import (
        RequirementPlannerPayload,
        planner_order_candidates,
    )

    payload = RequirementPlannerPayload.model_validate_json(HAT_REPLY)
    candidates = planner_order_candidates(
        shapes.envelope(HAT), payload, max_atomic_excerpt_units=LIMITS["max_atomic_excerpt_units"]
    )
    return render_order_check(candidates)


def recorder_for(planner: list[str], checker: str | BaseException) -> Any:
    return LIVE.Recorder(
        FakeInner(planner, checker), max_response_bytes=LIMITS["max_response_bytes"], max_calls=None
    )


def call_planner(recorder: Any, request_id: str, kind: Any, text: str) -> Any:
    return asyncio.run(
        recorder.complete(
            invocation=SimpleNamespace(request_id=request_id),
            prompt=planner_prompt(text),
            attempt=kind,
        )
    )


def call_checker(recorder: Any, request_id: str, prompt: Any) -> Any:
    return asyncio.run(recorder.check_order(request_id=request_id, attempt="normal", prompt=prompt))


def test_two_planner_attempts_and_a_checker_call_keep_three_ordered_entries_with_prompts() -> None:
    from image_correction.requirement_ledger import PlannerAttemptKind

    recorder = recorder_for(["not json", HAT_REPLY], ORDER_TEXT)
    call_planner(recorder, "r1", PlannerAttemptKind.NORMAL, "one")
    call_planner(recorder, "r1", PlannerAttemptKind.REPAIR, "two")
    prompt = checker_prompt()
    call_checker(recorder, "r1", prompt)
    first, second, third = recorder.for_request("r1")
    assert [e["seq"] for e in (first, second, third)] == [1, 2, 3]
    assert [(e["role"], e["attempt"]) for e in (first, second, third)] == [
        ("planner", "normal"),
        ("planner", "repair"),
        ("fold_check", "normal"),
    ]
    assert first["reply"] == "not json"
    assert first["parsed"]["payload_valid"] is False
    assert second["reply"] == HAT_REPLY
    assert second["parsed"] == {"payload_valid": True, "errors": []}
    assert (first["system_text"], first["user_text"]) == ("sys one", "user one")
    assert (second["system_text"], second["user_text"]) == ("sys two", "user two")
    assert first["text_sha256"] == LIVE.text_sha256("sys one", "user one")
    assert third["system_text"] == prompt.system_text
    assert third["user_text"] == prompt.user_text
    assert third["prompt_sha256"] == prompt.sha256
    assert third["text_sha256"] == LIVE.text_sha256(prompt.system_text, prompt.user_text)
    assert third["reply_sha256"] == hashlib.sha256(ORDER_TEXT.encode()).hexdigest()
    assert third["parsed"]["reply_valid"] is True
    assert third["parsed"]["verdicts"][0]["role"] == "order"
    assert third["parsed"]["verdicts"][0]["taken"]
    assert all(isinstance(e["latency_ms"], int) for e in (first, second, third))
    assert LIVE.accepted_replies([first, second, third]) == (HAT_REPLY, ORDER_TEXT)


def test_entries_of_interleaved_requests_are_selected_by_request_id() -> None:
    from image_correction.requirement_ledger import PlannerAttemptKind

    recorder = recorder_for([HAT_REPLY, HAT_REPLY], ORDER_TEXT)
    call_planner(recorder, "a", PlannerAttemptKind.NORMAL, "a")
    call_planner(recorder, "b", PlannerAttemptKind.NORMAL, "b")
    call_checker(recorder, "a", checker_prompt())
    assert [e["seq"] for e in recorder.for_request("a")] == [1, 3]
    assert [e["seq"] for e in recorder.for_request("b")] == [2]


def test_an_unparseable_checker_reply_is_recorded_not_lost() -> None:
    recorder = recorder_for([], "garbage")
    call_checker(recorder, "r", checker_prompt())
    (entry,) = recorder.for_request("r")
    assert entry["reply"] == "garbage"
    assert entry["parsed"]["reply_valid"] is False
    assert entry["parsed"]["error"]


def test_a_failed_call_leaves_its_entry_with_the_error_and_is_raised_again() -> None:
    recorder = recorder_for([], TimeoutError("slow"))
    with pytest.raises(TimeoutError):
        call_checker(recorder, "r", checker_prompt())
    (entry,) = recorder.for_request("r")
    assert entry["reply"] is None
    assert entry["error"] == "TimeoutError: slow"
    assert isinstance(entry["latency_ms"], int)
    assert entry["system_text"]


def test_the_accepted_planner_reply_is_the_last_valid_one_and_none_without_a_valid_one() -> None:
    def entry(reply: str | None, valid: bool | None = None) -> dict[str, Any]:
        parsed = None if valid is None else {"payload_valid": valid}
        return {"role": "planner", "reply": reply, "parsed": parsed}

    assert LIVE.accepted_replies([entry("bad", False), entry("ok", True)]) == ("ok", None)
    assert LIVE.accepted_replies([entry("ok", True), entry("bad", False)])[0] == "ok"
    assert LIVE.accepted_replies([entry("one", True), entry("two", True)])[0] == "two"
    assert LIVE.accepted_replies([entry("bad", False)]) == (None, None)
    assert LIVE.accepted_replies([entry(None)]) == (None, None)


def test_the_summary_reports_schema_failures_and_the_checker_time_added_per_job() -> None:
    def planner(valid: bool) -> dict[str, Any]:
        return {"role": "planner", "latency_ms": 5, "parsed": {"payload_valid": valid}}

    def checker(ms: int, valid: bool = True) -> dict[str, Any]:
        return {"role": "fold_check", "latency_ms": ms, "parsed": {"reply_valid": valid}}

    rows = [
        {"id": "a", "stratum": "T", "calls": [planner(True), checker(100)]},
        {"id": "b", "stratum": "T", "calls": [planner(False), planner(False)]},
        {"id": "c", "stratum": "D", "calls": [planner(False), planner(True), checker(300, False)]},
        {"id": "d", "stratum": "M", "calls": [planner(True), checker(200)]},
        {"id": "e", "stratum": "C", "status": "not_run"},
    ]
    summary = LIVE.summarise(rows)
    assert summary["cases"] == 5
    assert summary["cases_with_planner_call"] == 4
    assert summary["planner_schema_failure_cases"] == ["b"]
    assert summary["planner_schema_failure_rate"] == 0.25
    assert summary["cases_reaching_checker"] == 3
    assert summary["checker_calls"] == 3
    assert summary["checker_replies_parsed"] == 2
    assert summary["checker_ms_median"] == 200
    assert summary["checker_ms_p95"] == 300
    json.dumps(summary)


def test_the_checker_time_of_a_job_is_the_sum_of_its_checker_calls() -> None:
    calls = [
        {"role": "planner", "latency_ms": 9},
        {"role": "fold_check", "latency_ms": 40},
        {"role": "fold_check", "latency_ms": 2},
    ]
    assert LIVE.checker_ms_per_job({"calls": calls}) == 42
    assert LIVE.checker_ms_per_job({"calls": calls[:1]}) is None
    assert LIVE.checker_ms_per_job({"calls": [{"role": "fold_check", "latency_ms": None}]}) is None


def test_nearest_rank_percentile() -> None:
    assert LIVE.percentile([], 0.95) is None
    assert LIVE.percentile([7], 0.95) == 7
    assert LIVE.percentile(list(range(1, 21)), 0.95) == 19
    assert LIVE.percentile(list(range(1, 21)), 0.5) == 10


# --- enum and verdict fields: compared with the enum members, every analysed field asserted

# HAT_REPLY plus the relation "from": every unit of the sentence is covered, so the ledger is
# trusted (HAT_REPLY alone leaves "from" uncovered, which the one-unit blocking run refuses).
COVERED_REPLY = json.dumps(
    {
        **json.loads(HAT_REPLY),
        "requirements": [
            *json.loads(HAT_REPLY)["requirements"],
            {
                "segment": 0,
                "kind": "relation",
                "excerpt": "from",
                "change_kind": "layout",
                "depends_on": [0, 1],
            },
        ],
    }
)

# One requirement over the host entity only: the instruction text stays uncovered.
INCOMPLETE_REPLY = json.dumps(
    {
        "contract_version": "3",
        "stage": "requirement_planning",
        "requirements": [{"segment": 0, "kind": "entity", "excerpt": "the cat"}],
    }
)


def test_a_complete_reply_reads_as_trusted_in_both_folds() -> None:
    result = analyse(ORDER_TEXT, planner_reply=COVERED_REPLY)
    assert result["coverage_flag_only"] == "trusted"
    assert result["coverage_checked"] == "trusted"
    assert result["trusted_flag_only"] is True
    assert result["trusted_checked"] is True


def test_an_incomplete_reply_reads_as_needs_review_not_trusted() -> None:
    result = analyse(None, planner_reply=INCOMPLETE_REPLY)
    assert result["planner_reply_parsed"] is True
    assert result["coverage_flag_only"] == "needs_review"
    assert result["coverage_checked"] == "needs_review"
    assert result["trusted_flag_only"] is False
    assert result["trusted_checked"] is False
    # One uncovered unit ("from") is already enough to refuse trust.
    assert analyse(ORDER_TEXT)["trusted_checked"] is False


def test_the_trusted_fields_follow_the_enum_member_not_a_string() -> None:
    from image_correction.requirement_ledger import CoverageVerdict

    assert CoverageVerdict.TRUSTED.value == "trusted"
    assert {member.value for member in CoverageVerdict} == {"trusted", "needs_review"}


def test_every_analysed_field_of_an_order_and_a_depiction_reading() -> None:
    order = analyse(ORDER_TEXT, planner_reply=COVERED_REPLY)
    assert order["candidates"] == [
        {"excerpt": "Remove", "span": [0, 6], "on_labelled_verb": True, "role": "order"}
    ]
    assert order["flag_only_dropped"] == [(0, 6)]
    assert order["checked_dropped"] == [(0, 6)]
    assert order["fragments_flag_only"] == ["edit_verb_event"]
    assert order["fragments_checked"] == ["edit_verb_event"]
    depiction = analyse(DEPICTION_TEXT, planner_reply=COVERED_REPLY)
    assert depiction["candidates"][0]["role"] == "depiction"
    assert depiction["flag_only_dropped"] == [(0, 6)]
    assert depiction["checked_dropped"] == []
    assert depiction["fragments_flag_only"] == ["edit_verb_event"]
    assert depiction["fragments_checked"] == []
    assert depiction["trusted_flag_only"] is True
    assert depiction["trusted_checked"] is True


def test_the_string_literals_the_harness_compares_are_members_of_their_types() -> None:
    from typing import get_args

    from image_correction.config import EditFoldCheckSettings
    from image_correction.fold_order_types import ORDER_ROLES
    from image_correction.requirement_ledger import FoldReason

    assert "edit_verb_event" in get_args(FoldReason)
    assert "cross_check" in get_args(EditFoldCheckSettings.model_fields["mode"].annotation)
    assert set(ORDER_ROLES) == {"order", "depiction", "unsure"}


def test_each_fold_reports_its_own_verdict(monkeypatch: pytest.MonkeyPatch) -> None:
    """A checked ledger that differs from the flag-only one is reported as its own verdict."""

    import image_correction.requirement_ledger as ledger_module

    original = ledger_module.ledger_from_planner_payload

    def checked_needs_review(*args: Any, **kwargs: Any) -> Any:
        ledger = original(*args, **kwargs)
        if kwargs.get("order_verdicts") is None:
            return ledger
        return ledger.model_copy(
            update={"coverage_verdict": ledger_module.CoverageVerdict.NEEDS_REVIEW}
        )

    monkeypatch.setattr(ledger_module, "ledger_from_planner_payload", checked_needs_review)
    result = analyse(ORDER_TEXT, planner_reply=COVERED_REPLY)
    assert (result["coverage_flag_only"], result["coverage_checked"]) == ("trusted", "needs_review")
    assert (result["trusted_flag_only"], result["trusted_checked"]) == (True, False)


def test_the_summary_keeps_the_two_trusted_counts_apart() -> None:
    def analysed(stratum: str, flag_only: bool, checked: bool) -> dict[str, Any]:
        analysis = {
            "planner_reply_parsed": True,
            "candidates": [],
            "fragments_checked": [],
            "trusted_flag_only": flag_only,
            "trusted_checked": checked,
        }
        return {"id": stratum, "stratum": stratum, "analysis": analysis}

    summary = LIVE.summarise(
        [analysed("C", True, False), analysed("D", True, False), analysed("M", False, True)]
    )
    assert summary["G4_trusted_flag_only_C_D_M"] == 2
    assert summary["G4_trusted_checked_C_D_M"] == 1


def test_the_summary_counts_trusted_cases_for_both_folds() -> None:
    def case(stratum: str, planner_reply: str, ident: str) -> dict[str, Any]:
        item = {**row(stratum), "id": ident}
        item["analysis"] = LIVE.analyse_case(
            item, shapes.envelope(HAT), planner_reply, None, **LIMITS
        )
        return item

    rows = [
        case("C", COVERED_REPLY, "C1"),
        case("D", COVERED_REPLY, "D1"),
        case("M", INCOMPLETE_REPLY, "M1"),
        case("T", COVERED_REPLY, "T1"),
    ]
    summary = LIVE.summarise(rows)
    assert summary["G4_cases_C_D_M"] == 3
    assert summary["G4_trusted_flag_only_C_D_M"] == 2
    assert summary["G4_trusted_checked_C_D_M"] == 2


# --- the profile deriver reads and writes against --project-root as well

PROFILES = SCRIPT.parent / "fold_risks_profiles.py"


def load_profiles() -> Any:
    sys.path.insert(0, str(SCRIPT.parent))
    try:
        spec = importlib.util.spec_from_file_location("fold_risks_profiles_under_test", PROFILES)
        assert spec is not None
        assert spec.loader is not None
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
    finally:
        sys.path.remove(str(SCRIPT.parent))
    return module


def stage_base(checkout: Path) -> None:
    target = checkout / "configs" / "evaluation"
    target.mkdir(parents=True)
    name = "r3-gen-8gb.example.yaml"
    source = Path(__file__).resolve().parents[2] / "configs" / "evaluation" / name
    (target / name).write_bytes(source.read_bytes())


def test_the_deriver_writes_under_the_project_root_and_reads_its_base_there(
    two_trees: tuple[Path, Path],
) -> None:
    root, _ = two_trees
    stage_base(root)
    arguments = ["--project-root", str(root), "--arm", "qwen", "--out", "configs/d.yaml"]
    assert load_profiles().main(arguments) == 0
    derived = yaml.safe_load((root / "configs" / "d.yaml").read_text(encoding="utf-8"))
    assert derived["requirement_planner"]["edit_fold_check"]["mode"] == "cross_check"


def test_the_deriver_reads_the_base_of_a_named_checkout_inside_the_root(
    two_trees: tuple[Path, Path],
) -> None:
    root, _ = two_trees
    stage_base(root / "checkout")
    arguments = ["--project-root", str(root), "--arm", "qwen", "--out", "configs/d.yaml"]
    assert load_profiles().main([*arguments, "--base-root", "checkout"]) == 0
    assert (root / "configs" / "d.yaml").is_file()


@pytest.mark.parametrize("flag", ["--out", "--base-root"])
def test_the_deriver_refuses_a_path_outside_the_project_root(
    two_trees: tuple[Path, Path], flag: str
) -> None:
    root, elsewhere = two_trees
    stage_base(root)
    command = ["--project-root", str(root), "--arm", "qwen", "--out", "configs/d.yaml"]
    index = command.index(flag) + 1 if flag in command else len(command)
    if flag == "--out":
        command[index] = str(elsewhere / "x")
    else:
        command += [flag, str(elsewhere)]
    with pytest.raises(SystemExit, match="path argument refused"):
        load_profiles().main(command)
    assert not (elsewhere / "x").exists()
    assert not (root / "configs" / "d.yaml").exists()


# --- the paid-call loop (review B-F1/F2, class R3): labelled doubles, the real loop and ledger path


@pytest.fixture
def live_root(tmp_path: Path) -> Path:
    from tests.support.tracked_configs import copy_tracked_tree

    root = tmp_path / "root"
    for name in ("configs", "prompts", "contracts"):
        copy_tracked_tree(SCRIPT.parents[2], root, name)
    (root / "s.json").write_bytes(SET_PATH.read_bytes())
    return root


def write_profile(root: Path, arm: str, max_calls: int) -> None:
    profile = load_profiles().build_profile(SCRIPT.parents[2], arm, max_calls)
    (root / "configs/p.yaml").write_text(yaml.safe_dump(profile, sort_keys=False), encoding="utf-8")


class StubSampler:
    """Labelled double: the loop under test starts no ``nvidia-smi`` thread."""

    def __init__(self, interval: float) -> None:
        self.interval = interval

    def sample_once(self) -> dict[str, Any]:
        return {}

    def summary(self) -> dict[str, Any]:
        return {}

    def __enter__(self) -> StubSampler:
        return self

    def __exit__(self, *exc: object) -> None:
        return None


def drive_live(
    root: Path,
    monkeypatch: pytest.MonkeyPatch,
    arguments: list[str],
    *,
    per_case: int,
    book: bool = True,
) -> tuple[dict[str, Any], list[str]]:
    """Run ``LIVE.main`` with a planner double that books ``per_case`` calls per case."""

    from image_correction import requirement_runtime

    state = {"calls": 0}
    planned: list[str] = []
    ledger = root / "runs/claude-provider/call-ledger-fold-risks.sqlite3"

    class Inner:
        async def complete(self, **kwargs: Any) -> Any:
            await asyncio.sleep(0)
            state["calls"] += 1
            if book:
                ledger.parent.mkdir(parents=True, exist_ok=True)
                ledger.write_bytes(b"x")
            return SimpleNamespace(content=HAT_REPLY)

    class Planner:
        _primary: Any = Inner()

        async def plan(self, invocation: Any) -> Any:
            # The fixture is on record before the first paid call (R4).
            assert (root / "o" / "preregistration.json").exists()
            planned.append(invocation.request_id)
            from image_correction.requirement_ledger import PlannerAttemptKind

            for _ in range(per_case):
                await self._primary.complete(
                    invocation=invocation,
                    attempt=PlannerAttemptKind.NORMAL,
                    prompt=planner_prompt(invocation.request_id),
                )
            return SimpleNamespace(ledger=SimpleNamespace(folded_fragments=[], planner_attempts=[]))

    async def aclose() -> None:
        return None

    runtime = SimpleNamespace(planner=Planner(), aclose=aclose)
    monkeypatch.setattr(
        requirement_runtime, "requirement_audit_runtime_from_settings", lambda resolved: runtime
    )
    monkeypatch.setattr(LIVE, "GpuSampler", StubSampler)
    monkeypatch.setattr(
        LIVE, "ledger_counts", lambda path, settings: {"planner/ok": state["calls"]}
    )
    assert LIVE.main(arguments) == 0
    report = json.loads((root / "o" / "results.json").read_text(encoding="utf-8"))
    return report, planned


def claude_arguments(root: Path, *extra: str) -> list[str]:
    return [
        *("--profile", "configs/p.yaml", "--project-root", str(root), "--set-file", "s.json"),
        *("--set-sha256", SET_SHA256, "--arm", "Q", "--route", "claude", "--concurrency", "1"),
        *("--gpu-sample-seconds", "1", "--out", "o", *extra),
    ]


def test_the_claude_loop_stops_when_one_more_case_could_pass_the_cap(
    live_root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Cap 4: case one books three calls (planner, a repair, checker). Three used plus the two a
    # further case needs is five, over the cap, so case two must not start.
    write_profile(live_root, "haiku", 5)
    arguments = claude_arguments(live_root, "--cases", "en-T1", "en-T2", "--max-calls", "4")
    report, planned = drive_live(live_root, monkeypatch, arguments, per_case=3)
    assert len(planned) == 1
    statuses = {case["id"]: case["status"] for case in report["cases"]}
    assert statuses == {"en-T1": "planned", "en-T2": "not_run"}
    assert report["stopped"].startswith("claude call cap reached")
    assert report["claude_calls_total"] == 3
    assert report["preregistration"]["sha256"] == SET_SHA256
    assert report["claude_ledger"].endswith("call-ledger-fold-risks.sqlite3")


def test_the_claude_loop_runs_every_case_while_each_one_fits_the_cap(
    live_root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    write_profile(live_root, "haiku", 5)
    arguments = claude_arguments(live_root, "--cases", "en-T1", "en-T2", "--max-calls", "4")
    report, planned = drive_live(live_root, monkeypatch, arguments, per_case=2)
    assert len(planned) == 2 and report["stopped"] is None
    assert report["claude_calls_total"] == 4
    assert [case["claude_calls"] for case in report["cases"]] == [2, 2]


def test_concurrent_paid_calls_overlap_and_never_exceed_the_explicit_cap() -> None:
    from image_correction.requirement_ledger import PlannerAttemptKind

    active = peak = called = 0

    class Inner:
        async def complete(self, **kwargs: Any) -> Any:
            nonlocal active, peak, called
            active += 1
            peak = max(peak, active)
            called += 1
            await asyncio.sleep(0)
            active -= 1
            return SimpleNamespace(content=HAT_REPLY)

    recorder = LIVE.Recorder(Inner(), max_response_bytes=LIMITS["max_response_bytes"], max_calls=3)

    async def exercise() -> list[Any]:
        return await asyncio.gather(
            *(
                recorder.complete(
                    invocation=SimpleNamespace(request_id=f"r{i}"),
                    attempt=PlannerAttemptKind.NORMAL,
                    prompt=planner_prompt(str(i)),
                )
                for i in range(5)
            ),
            return_exceptions=True,
        )

    results = asyncio.run(exercise())
    assert called == peak == len(recorder.entries) == 3
    assert sum(isinstance(result, RuntimeError) for result in results) == 2
    assert {entry["request_id"] for entry in recorder.entries} == {"r0", "r1", "r2"}


def test_the_claude_loop_stops_when_the_profile_ledger_file_is_absent_after_a_case(
    live_root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    write_profile(live_root, "haiku", 5)
    arguments = claude_arguments(live_root, "--cases", "en-T1", "en-T2", "--max-calls", "4")
    report, planned = drive_live(live_root, monkeypatch, arguments, per_case=1, book=False)
    assert len(planned) == 1
    assert report["stopped"] == "the profile's call ledger file is absent after a case"
    assert report["cases"][1]["status"] == "not_run"


def test_a_cap_above_the_profile_window_is_refused_before_any_call(
    live_root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from image_correction import requirement_runtime

    def never(resolved: Any) -> Any:
        raise AssertionError("the runtime must not start")

    monkeypatch.setattr(requirement_runtime, "requirement_audit_runtime_from_settings", never)
    write_profile(live_root, "haiku", 5)
    arguments = claude_arguments(live_root, "--cases", "en-T1", "--max-calls", "6")
    with pytest.raises(SystemExit, match="exceeds the profile's planner window of 5"):
        LIVE.main(arguments)
    assert not (live_root / "o").exists()


def test_the_local_loop_stops_on_a_cloud_call_and_sends_none(
    live_root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    write_profile(live_root, "qwen", 0)
    arguments = [*run_args(live_root), "--cases", "en-T1", "en-T2"]
    report, planned = drive_live(live_root, monkeypatch, arguments, per_case=1)
    assert len(planned) == 1
    assert report["stopped"] == "a cloud call was recorded on the local route"
    assert report["allow_cloud"] is False and report["route"] == "local"
    assert not list(live_root.rglob("*.preregistration.jsonl"))  # a local run writes no sidecar


def test_an_unlisted_set_is_refused_before_the_profile_is_read(live_root: Path) -> None:
    edited = SET_PATH.read_bytes() + b" "
    (live_root / "s.json").write_bytes(edited)
    arguments = run_args(live_root)
    arguments[arguments.index(SET_SHA256)] = hashlib.sha256(edited).hexdigest()
    # The file hash matches its argument, yet the sha256 has no committed pre-registration entry.
    with pytest.raises(SystemExit, match="not in the committed pre-registration list"):
        LIVE.main(arguments)
    assert not (live_root / "o").exists()
