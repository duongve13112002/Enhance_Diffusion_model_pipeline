"""CPU tests of the decision-712 live runner (R-261; decisions 712, 717, 725). Fake provider only:
no provider call, no credential read, no network."""

from __future__ import annotations

import argparse
import asyncio
import dataclasses
import hashlib
import json
import shutil
from collections.abc import Callable
from datetime import UTC, datetime
from functools import partial
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
import yaml
from hypothesis import given
from hypothesis import strategies as st

from image_correction import requirement_runtime
from image_correction.claude_call_ledger import ClaudeCallLedger, ClaudeUsdBudgetExhaustedError
from image_correction.claude_usd_budget import ClaudeUsdCall
from image_correction.config import CorrectionReferenceCatalogueSettings, load_profile_yaml
from scripts import edit712_run as run
from scripts.edit712_measurement import FROZEN_SET_PATH, Edit712Error, load_set
from tests.unit.claude_fixtures import credited_example_clock

ROOT = Path(__file__).resolve().parents[2]


def entity(text: str, start: int, end: int, expect: bool = True) -> Any:
    return SimpleNamespace(text=text, start=start, end=end, expect_request=expect)


def keyword(reason: str, requirement_id: str = "r1") -> Any:
    return Dump(decision_reason=reason, keyword_id="k1", requirement_id=requirement_id)


class Dump(SimpleNamespace):
    def model_dump(self, mode: str = "json") -> dict[str, Any]:
        return dict(vars(self))


def test_plan_makes_no_call_and_reports_the_pinned_set(capsys: pytest.CaptureFixture[str]) -> None:
    assert run.main(["plan", "--root", str(ROOT)]) == 0
    out = json.loads(capsys.readouterr().out)
    assert (out["rows"], out["call_cap"], out["calls_per_row"], out["live_run"]) == (
        45,
        135,
        3,
        "not_run",
    )
    assert out["plan_source"] == "none" and out["composition"] == list(run.PINNED_COMPOSITION)


def test_the_composition_is_the_one_the_edit_overlay_names_and_there_is_no_smoke() -> None:
    assert run.PINNED_COMPOSITION == (
        "configs/evaluation/r3-gen-8gb-correction.example.yaml",
        "configs/overlays/demo-8gb-edit-flow.yaml",
        "configs/overlays/c11-haiku-laptop-edit.example.yaml",
    )
    header = (ROOT / run.PINNED_COMPOSITION[2]).read_text(encoding="utf-8")
    assert run.PINNED_COMPOSITION[0] in header and run.PINNED_COMPOSITION[1] in header
    assert not hasattr(run, "COMPOSITIONS") and not hasattr(run, "SMOKE_OVERLAY")
    assert "--composition" not in run.build_parser().format_help()


def test_the_runtime_check_passes_and_leaves_no_profile_file(tmp_path: Path) -> None:
    project = stage_project(tmp_path)
    resolved = run.resolve_settings(ROOT, project)
    run.check_runtime(resolved.settings, load_set(ROOT))
    assert resolved.settings.claude.ledger.max_successful_calls == 135
    assert resolved.settings.correction.references.catalogue is None
    assert not (project / run.RUNTIME_PROFILE).exists()


def test_the_runtime_check_refuses_a_changed_expectation_or_setting(tmp_path: Path) -> None:
    project = stage_project(tmp_path)
    settings = run.resolve_settings(ROOT, project).settings
    frozen = load_set(ROOT)
    with pytest.raises(run.Edit712RunError):
        run.check_runtime(settings, dataclasses.replace(frozen, calls_per_row=4))
    sending = settings.requirement_planner.model_copy(update={"include_source_image": True})
    with pytest.raises(run.Edit712RunError):
        run.check_runtime(settings.model_copy(update={"requirement_planner": sending}), frozen)


def test_the_runtime_check_refuses_catalogue_selection(tmp_path: Path) -> None:
    settings = run.resolve_settings(ROOT, stage_project(tmp_path)).settings
    base = load_profile_yaml((ROOT / run.PINNED_COMPOSITION[0]).read_text(encoding="utf-8"))
    catalogue = CorrectionReferenceCatalogueSettings.model_validate(
        base["correction"]["references"]["catalogue"]
    )
    references = settings.correction.references.model_copy(update={"catalogue": catalogue})
    correction = settings.correction.model_copy(update={"references": references})
    with pytest.raises(run.Edit712RunError, match="pre-registered measurement"):
        run.check_runtime(settings.model_copy(update={"correction": correction}), load_set(ROOT))


def test_the_runner_requires_an_explicit_catalogue_declaration(tmp_path: Path) -> None:
    for index, name in enumerate(run.PINNED_COMPOSITION):
        text = (ROOT / name).read_text(encoding="utf-8")
        if index == 0:
            profile = load_profile_yaml(text)
            del profile["correction"]["references"]["catalogue"]
            text = yaml.safe_dump(profile)
        target = tmp_path / name
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(text, encoding="utf-8")
    with pytest.raises(
        run.Edit712RunError, match=r"must declare correction\.references\.catalogue"
    ):
        run.composed_document(tmp_path)


def full_flags(**updates: str) -> list[str]:
    values = {
        "--project-root": ".",
        "--max-calls": "5",
        "--deadline-seconds": "10",
        "--max-consecutive-failures": "1",
        "--output-directory": ".tmp/x",
    }
    values.update(updates)
    return ["run", "--root", ".", "--live", *[x for pair in values.items() for x in pair]]


@pytest.mark.parametrize(
    "argv",
    [
        ["run", "--root", "."],
        ["run", "--root", ".", "--live"],
        full_flags(**{"--max-calls": "0"}),
        full_flags(**{"--deadline-seconds": "nan"}),
        full_flags(**{"--deadline-seconds": "inf"}),
        full_flags(**{"--deadline-seconds": "-1"}),
        full_flags(**{"--output-directory": " "}),
        full_flags(**{"--max-consecutive-failures": "0"}),
        [x for x in full_flags() if x not in {"--output-directory", ".tmp/x"}],
    ],
)
def test_run_refuses_without_live_or_with_a_missing_or_invalid_flag(
    argv: list[str], capsys: pytest.CaptureFixture[str]
) -> None:
    assert run.main(argv) == 3
    assert "refused" in capsys.readouterr().err


def test_every_refusal_exits_three_without_a_traceback(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    assert run.main(["plan", "--root", str(tmp_path)]) == 3  # no set file: OSError
    bad = tmp_path / FROZEN_SET_PATH
    bad.parent.mkdir(parents=True)
    bad.write_bytes((ROOT / FROZEN_SET_PATH).read_bytes() + b" ")
    assert run.main(["plan", "--root", str(tmp_path)]) == 3  # another digest: Edit712Error
    err = capsys.readouterr().err
    assert "Traceback" not in err and err.count("refused") >= 1
    with pytest.raises(run.Edit712RunError):
        run.row_classes(tmp_path)
    with pytest.raises((run.Edit712RunError, Edit712Error)):
        run.load_pinned_set(tmp_path)


def test_outside_path_is_refused(tmp_path: Path) -> None:
    with pytest.raises(run.Edit712RunError):
        run.inside(tmp_path, "../elsewhere")


def live_args(**updates: Any) -> argparse.Namespace:
    values: dict[str, Any] = {
        "rows": ["E01"],
        "max_calls": 3,
        "deadline_seconds": 60.0,
        "max_consecutive_failures": 1,
        "output_directory": "runs/edit712-x",
    }
    values.update(updates)
    return argparse.Namespace(**values)


@pytest.mark.parametrize(
    "updates", [{"max_calls": 136}, {"max_calls": 2}, {"output_directory": "."}]
)
def test_live_run_refuses_a_bad_cap_or_the_project_root_as_output(
    tmp_path: Path, updates: dict[str, Any]
) -> None:
    project = stage_project(tmp_path)
    with pytest.raises(run.Edit712RunError):
        asyncio.run(run.live_run(live_args(**updates), ROOT, project))


def ledger_lock(project: Path) -> Path:
    path = run.ledger_file(project, run.resolve_settings(ROOT, project).settings)
    return path.with_name(f"{path.name}{run.LOCK_SUFFIX}")


def no_runtime(*_args: Any, **_kw: Any) -> Any:
    raise AssertionError("a refusal must come before the runtime is composed (no paid call)")


@pytest.mark.parametrize("directory", ["runs/edit712-x", "runs/edit712-other"])
def test_a_second_runner_is_refused_by_the_ledger_scoped_lock_in_any_directory(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, directory: str
) -> None:
    monkeypatch.setattr(run, "compose_runtime", no_runtime)
    project = stage_project(tmp_path)
    lock = ledger_lock(project)
    lock.parent.mkdir(parents=True, exist_ok=True)
    lock.write_text("1", encoding="utf-8")
    with pytest.raises(run.Edit712RunError, match="never overwritten"):
        asyncio.run(run.live_run(live_args(output_directory=directory), ROOT, project))
    assert lock.read_text(encoding="utf-8") == "1"  # the other runner's lock is left alone


def test_the_lock_is_released_after_a_refusal_and_after_a_run(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(run, "compose_runtime", no_runtime)
    project = stage_project(tmp_path)
    resolved = run.resolve_settings(ROOT, project)
    reserve_one(resolved, "audit-claude:x:1")  # a foreign id: refused after the lock was taken
    with pytest.raises(run.Edit712RunError):
        asyncio.run(run.live_run(live_args(max_calls=135), ROOT, project))
    assert not ledger_lock(project).exists()


def preflight_refusal(project: Path, monkeypatch: pytest.MonkeyPatch, match: str) -> None:
    monkeypatch.setattr(run, "compose_runtime", no_runtime)
    with pytest.raises(run.Edit712RunError, match=match):
        asyncio.run(run.live_run(live_args(max_calls=135), ROOT, project))
    assert not ledger_lock(project).exists()


def test_a_ledger_call_of_a_row_without_its_record_refuses_before_any_call(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    project = stage_project(tmp_path)
    reserve_one(run.resolve_settings(ROOT, project), run.owned_prefixes("E02", "claude")[0] + "1")
    preflight_refusal(project, monkeypatch, "E02: ledger calls without")


def test_a_foreign_ledger_call_refuses_before_any_call(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    project = stage_project(tmp_path)
    reserve_one(run.resolve_settings(ROOT, project), "audit-claude:x:1")
    preflight_refusal(project, monkeypatch, "no unit record names")


def test_a_stray_unit_file_refuses_before_any_call(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    project = stage_project(tmp_path)
    stray = project / "runs/edit712-x/units/extra.json"
    stray.parent.mkdir(parents=True)
    stray.write_text("{}", encoding="utf-8")
    preflight_refusal(project, monkeypatch, "not a row of the frozen set")


def test_a_record_naming_a_call_the_ledger_does_not_hold_refuses_before_any_call(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    project = stage_project(tmp_path)
    frozen = load_set(ROOT)
    put(
        project / "runs/edit712-x",
        unit("E01", frozen_sha256=frozen.sha256, window=frozen.window),
    )
    preflight_refusal(project, monkeypatch, "not this row's ledger call")


def resume_fixture(monkeypatch: pytest.MonkeyPatch, resolved: Any, seen: list[str]) -> None:
    """LABELLED FAKES: no runtime and no provider; a row 'pays' two real ledger entries."""

    async def fake_run_row(_runtime: Any, row: Any, **_kw: Any) -> dict[str, Any]:
        seen.append(row.row_id)
        planner, reader = run.owned_prefixes(row.row_id, "claude")
        reserve_one(resolved, planner + "1")
        reserve_one(resolved, reader + "abcd")
        return {"row": row.row_id, "status": "measured", "requested": [], "unlabelled": []}

    class FakeRuntime:
        async def aclose(self) -> None:
            return None

    monkeypatch.setattr(run, "run_row", fake_run_row)
    monkeypatch.setattr(run, "compose_runtime", lambda *_a, **_k: FakeRuntime())


def test_two_live_invocations_resume_without_paying_a_recorded_row_again(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    project = stage_project(tmp_path)
    resolved = run.resolve_settings(ROOT, project)
    seen: list[str] = []
    resume_fixture(monkeypatch, resolved, seen)
    first = asyncio.run(run.live_run(live_args(max_calls=3), ROOT, project))
    assert seen == ["E01"] and first["run_rows"] == ["E01"] and "unbound" not in first
    assert first["ledger_calls_total"] == 2 and not ledger_lock(project).exists()
    # The summary names the arm and role table of the profile it ran (claude arm report sweep).
    from image_correction.vlm_arm import vlm_arm_from_settings

    assert first["vlm_arm"] == vlm_arm_from_settings(resolved.settings).as_record()
    second = asyncio.run(run.live_run(live_args(rows=["E01", "E02"], max_calls=6), ROOT, project))
    assert seen == ["E01", "E02"] and second["run_rows"] == ["E02"]  # E01 is not paid again
    assert second["stopped"] is None and "unbound" not in second and second["rows"] == 2
    unit_dir = project / "runs/edit712-x/units"
    names = sorted(p.name for p in unit_dir.iterdir())
    assert names == ["E01.json", "E02.json"]
    record = json.loads((unit_dir / "E02.json").read_text(encoding="utf-8"))
    assert len(record["call_ids"]) == 2 and second["ledger_calls_total"] == 4


def test_call_ids_attributed_to_a_row_are_only_its_own(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    _seen, settings = loop_fixture(monkeypatch, tmp_path, {}, set())
    own = run.owned_prefixes("E01", "claude")[0] + "1"
    # the first read is the row's ``held``; the second, after the row, also shows a foreign call
    answers = iter([frozenset(), frozenset({own, "audit-claude:other:9"})])
    monkeypatch.setattr(run, "ledger_ids", lambda *_: next(answers, frozenset({own})))
    done, _stopped = asyncio.run(
        run.run_rows(
            None,
            frozen_two().rows[:1],
            frozen_two(),
            settings=settings,
            project_root=tmp_path,
            directory=tmp_path / "out",
            limits=run.RunLimits(135, 1e9, 5),
        )
    )
    assert done["E01"]["call_ids"] == [own]


def reserve_one(
    resolved: Any, call_id: str, *, clock: Callable[[], float] = credited_example_clock
) -> ClaudeCallLedger:
    ledger_settings = resolved.settings.claude.ledger
    usd = resolved.settings.claude.escalation.budget.usd
    call = ClaudeUsdCall("claude-haiku-5-5", 1_000, 4_096, False)
    store = ClaudeCallLedger(resolved.project_paths, ledger_settings, clock=clock)
    reservation = store.reserve(
        call_id, hashlib.sha256(call_id.encode()).hexdigest(), "planner", usd, call
    )
    store.settle(reservation, "succeeded", None)
    return store


def test_pinned_edit_ledger_refuses_a_call_in_an_uncredited_month(tmp_path: Path) -> None:
    project = stage_project(tmp_path)
    resolved = run.resolve_settings(ROOT, project)
    with pytest.raises(ClaudeUsdBudgetExhaustedError) as error:
        reserve_one(
            resolved,
            "outside-credit",
            clock=lambda: datetime(2026, 12, 3, 12, tzinfo=UTC).timestamp(),
        )
    assert error.value.reason == "usd_no_credit_for_month"
    assert run.ledger_spent(run.ledger_file(project, resolved.settings), resolved.settings) == 0


def test_the_row_prefixes_name_the_ledger_call_of_a_row(tmp_path: Path) -> None:
    project = stage_project(tmp_path)
    resolved = run.resolve_settings(ROOT, project)
    planner_prefix, _reader = run.owned_prefixes("E01", "claude")
    reserve_one(resolved, planner_prefix + "1")
    path = run.ledger_file(project, resolved.settings)
    held = run.ledger_ids(path, resolved.settings)
    state = run.classify_unit(
        tmp_path / "out", "E01", held, "claude", frozen_sha256="s", window="w"
    )
    assert state == run.UNIT_LOST and run.ledger_spent(path, resolved.settings) == 1


def test_an_absent_window_ledger_holds_nothing(tmp_path: Path) -> None:
    project = stage_project(tmp_path)
    settings = run.resolve_settings(ROOT, project).settings
    path = run.ledger_file(project, settings)
    assert not path.exists()
    assert run.ledger_ids(path, settings) == frozenset() and run.ledger_spent(path, settings) == 0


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


def stage_result(
    keywords: list[Any],
    *,
    failure: str | None,
    judgement: Any = "default",
    mode: str = "second_reader",
) -> Any:
    if judgement == "default":
        judgement = Dump(mode=mode, failure=None, calls=1)
    evidence = SimpleNamespace(
        keywords=keywords,
        excluded=[],
        negation_judgement=judgement,
        retrieval_failure=failure,
    )
    return SimpleNamespace(evidence=evidence, replies=[])


FAKE_LEDGER = SimpleNamespace(
    requirements=[SimpleNamespace(id="r1", source=SimpleNamespace(start=8, end=11, excerpt="hat"))]
)


def test_a_clean_stage_result_is_measured_and_maps_the_exact_span() -> None:
    result = stage_result([keyword("retrieval_unavailable")], failure=run.RETRIEVAL_REFUSED)
    got = run.interpret_stage(result, FAKE_LEDGER, [entity("hat", 8, 11)])
    assert got["status"] == "measured" and got["requested"] == ["hat"] and got["unlabelled"] == []


def test_a_wider_requested_phrase_is_unlabelled_and_kept() -> None:
    result = stage_result([keyword("retrieval_unavailable")], failure=run.RETRIEVAL_REFUSED)
    got = run.interpret_stage(result, FAKE_LEDGER, [entity("hat", 9, 11)])
    assert got["requested"] == [] and len(got["unlabelled"]) == 1


@pytest.mark.parametrize(
    "result",
    [
        # a requested keyword whose retrieval was not the refused one (mutant m3 of review B)
        stage_result([keyword("retrieval_unavailable")], failure=None),
        stage_result([keyword("retrieval_unavailable")], failure="other"),
        # a requested keyword with no reader judgement or a different judgement mode
        stage_result(
            [keyword("retrieval_unavailable")], failure=run.RETRIEVAL_REFUSED, judgement=None
        ),
        stage_result([keyword("retrieval_unavailable")], failure=run.RETRIEVAL_REFUSED, mode="vlm"),
        # an extraction failure with nothing requested (the stage never reached the reader)
        stage_result([], failure="negation_scope_unproven", judgement=None),
        # an unplanned keyword reason
        stage_result([keyword("retrieved")], failure=None),
        # the reader failed
        stage_result(
            [], failure=None, judgement=Dump(mode="second_reader", failure="vlm_reply_invalid")
        ),
    ],
)
def test_an_unexpected_stage_result_is_a_failed_row_that_keeps_its_evidence(result: Any) -> None:
    got = run.interpret_stage(result, FAKE_LEDGER, [entity("hat", 8, 11)])
    assert got["status"] == "failed" and got["failure"] and got["requested"] == []
    assert got["keywords"] == [item.model_dump() for item in result.evidence.keywords]


def test_a_mapping_error_after_the_paid_calls_is_a_failed_row_with_its_evidence() -> None:
    result = stage_result(
        [keyword("retrieval_unavailable", requirement_id="missing")],
        failure=run.RETRIEVAL_REFUSED,
    )
    got = run.interpret_stage(result, FAKE_LEDGER, [entity("hat", 8, 11)])
    assert got["status"] == "failed" and got["failure"].startswith("stage_error:KeyError")
    assert got["requested"] == [] and got["keywords"] == [result.evidence.keywords[0].model_dump()]
    assert got["negation_judgement"]["calls"] == 1


@pytest.mark.parametrize("mode", ["vlm", "none"])
def test_a_non_second_reader_judgement_fails_closed_even_when_nothing_was_asked(mode: str) -> None:
    got = run.interpret_stage(
        stage_result([], failure=None, mode=mode), FAKE_LEDGER, [entity("hat", 8, 11)]
    )
    assert got["status"] == "failed"
    assert got["failure"] == f"stage_error:unexpected_judgement_mode:{mode}"


def test_an_error_inside_the_interpretation_still_writes_a_failed_row(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def boom(*_args: Any) -> Any:
        raise RuntimeError("unexpected shape")

    monkeypatch.setattr(run, "interpret_stage", boom)
    record, resolved, project, _client = run_stage_row(tmp_path, monkeypatch, {"hat": "affirmed"})
    assert record["status"] == "failed" and record["requested"] == []
    assert record["failure"] == "stage_error:RuntimeError:unexpected shape"
    assert record["replies"]  # the paid reader reply is kept
    path = run.ledger_file(project, resolved.settings)
    assert run.ledger_spent(path, resolved.settings) == 1


def test_placeholder_png_is_a_valid_deterministic_png() -> None:
    data = run.placeholder_png()
    assert data == run.placeholder_png() and data.startswith(b"\x89PNG\r\n\x1a\n")


def test_write_once_never_overwrites_and_leaves_no_temporary(tmp_path: Path) -> None:
    target = tmp_path / "units" / "E01.json"
    run.write_once(target, b"1")
    with pytest.raises(run.Edit712RunError):
        run.write_once(target, b"2")
    assert target.read_bytes() == b"1" and [p.name for p in target.parent.iterdir()] == ["E01.json"]


def outcomes(*args: Any, **kwargs: Any) -> dict[str, Any]:
    """``write_outcomes`` with the configured provider passed explicitly (it has no default)."""

    return run.write_outcomes(*args, reader_provider="claude", **kwargs)


def test_write_outcomes_has_no_provider_default(tmp_path: Path) -> None:
    with pytest.raises(TypeError):
        run.write_outcomes(tmp_path, load_set(ROOT), {}, {})  # type: ignore[call-arg]


def unit(row_id: str, **updates: Any) -> dict[str, Any]:
    base = {
        "row": row_id,
        "frozen_sha256": "s",
        "window": "w",
        "call_ids": [run.owned_prefixes(row_id, "claude")[0] + "1"],
        "status": "measured",
        "requested": [],
        "unlabelled": [],
    }
    return base | updates


def put(directory: Path, record: dict[str, Any]) -> None:
    run.write_once(run.unit_path(directory, record["row"]), json.dumps(record).encode("utf-8"))


def test_resume_classification_record_lost_or_run(tmp_path: Path) -> None:
    prefixes = run.owned_prefixes("E01", "claude")
    held = frozenset({prefixes[0] + "1", prefixes[1] + "abcd"})
    bind = {"frozen_sha256": "s", "window": "w"}
    assert run.classify_unit(tmp_path, "E01", frozenset(), "claude", **bind) is None
    only_planner = frozenset({prefixes[0] + "1"})
    assert run.classify_unit(tmp_path, "E01", only_planner, "claude", **bind) == run.UNIT_LOST
    only_reader = frozenset({prefixes[1] + "x"})
    assert run.classify_unit(tmp_path, "E01", only_reader, "claude", **bind) == run.UNIT_LOST
    assert run.classify_unit(tmp_path, "E02", held, "claude", **bind) is None
    put(tmp_path, unit("E01"))
    assert run.classify_unit(tmp_path, "E01", held, "claude", **bind) == run.UNIT_RECORDED


@pytest.mark.parametrize(
    "bad",
    [
        b"",
        b"{",
        b"[]",
        b"{}",
        json.dumps(unit("E02")).encode(),
        json.dumps(unit("E01", frozen_sha256="other")).encode(),
        json.dumps(unit("E01", window="other")).encode(),
    ],
)
def test_an_invalid_or_foreign_unit_record_is_refused(tmp_path: Path, bad: bytes) -> None:
    run.write_once(run.unit_path(tmp_path, "E01"), bad)
    with pytest.raises(run.Edit712RunError):
        run.classify_unit(tmp_path, "E01", frozenset(), "claude", frozen_sha256="s", window="w")


@pytest.mark.parametrize(
    "bad",
    [
        {"status": 1},
        {"call_ids": None},
        {"call_ids": ""},
        {"call_ids": [1]},
        {"requested": "cat"},
        {"requested": [None]},
        {"unlabelled": None},
        {"unlabelled": "x"},
    ],
)
def test_a_unit_record_with_a_wrongly_typed_field_is_refused(
    tmp_path: Path, bad: dict[str, Any]
) -> None:
    put(tmp_path, unit("E01", **bad))
    with pytest.raises(run.Edit712RunError, match="wrong type"):
        run.read_unit(tmp_path, "E01", "s", "w")


def test_a_unit_record_without_the_unlabelled_field_is_refused(tmp_path: Path) -> None:
    record = unit("E01")
    del record["unlabelled"]
    put(tmp_path, record)
    with pytest.raises(run.Edit712RunError, match="not this row"):
        run.read_unit(tmp_path, "E01", "s", "w")


def test_a_measured_row_must_own_a_ledger_call() -> None:
    # E01 claims a measurement but owns no call; E02 owns every call the ledger holds, so the
    # set equality and the ownership test alone would pass.
    units = {"E01": unit("E01", call_ids=[]), "E02": unit("E02")}
    held = frozenset(units["E02"]["call_ids"])
    with pytest.raises(run.Edit712RunError, match="E01: a measured row owns no ledger call"):
        run.verify_units_against_ledger(units, held, "claude")


def test_a_failed_row_may_own_no_ledger_call() -> None:
    units = {"E01": unit("E01", status="failed", call_ids=[])}
    run.verify_units_against_ledger(units, frozenset(), "claude")


def test_main_exits_three_on_a_malformed_unit_record(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    project = stage_project(tmp_path)
    frozen = load_set(ROOT)
    bad = unit("E01", frozen_sha256=frozen.sha256, window=frozen.window, call_ids=None)
    put(project / "runs/edit712-x", bad)
    monkeypatch.setattr(run, "compose_runtime", no_runtime)
    argv = [
        "run",
        "--root",
        str(ROOT),
        "--live",
        "--project-root",
        str(project),
        "--max-calls",
        "3",
        "--deadline-seconds",
        "60",
        "--max-consecutive-failures",
        "1",
        "--output-directory",
        "runs/edit712-x",
        "--rows",
        "E01",
    ]
    assert run.main(argv) == 3
    err = capsys.readouterr().err
    assert "Traceback" not in err and "wrong type" in err


def frozen_two() -> Any:
    rows = (
        SimpleNamespace(row_id="E01", entities=(entity("cat", 0, 3, True),)),
        SimpleNamespace(row_id="E02", entities=(entity("dog", 0, 3, False),)),
    )
    return SimpleNamespace(rows=rows, calls_per_row=3, call_cap=135, sha256="s", window="w")


def test_outcomes_json_only_for_a_complete_run(tmp_path: Path) -> None:
    frozen = frozen_two()
    classes = {"E01": "add", "E02": "remove"}
    one = unit("E01", requested=["cat"])
    first = outcomes(tmp_path, frozen, classes, {"E01": one})
    assert first["complete"] is False and (tmp_path / run.PARTIAL_FILE).exists()
    assert not (tmp_path / run.OUTCOMES_FILE).exists()
    full = tmp_path / "full"
    failed = unit("E02", status="failed")
    done = outcomes(full, frozen, classes, {"E01": one, "E02": failed})
    assert done["complete"] is True and done["failed_count"] == 1
    assert json.loads((full / run.OUTCOMES_FILE).read_text(encoding="utf-8")) == {
        "E01": {"requested": ["cat"]},
        "E02": {"requested": []},
    }
    assert done["class_breakdown"] == {
        "add": {"rows": 1, "entities": 1, "correct": 1},
        "remove": {"rows": 1, "entities": 1, "correct": 1},
    }


def test_a_second_partial_write_replaces_and_a_complete_run_removes_it(tmp_path: Path) -> None:
    frozen = frozen_two()
    classes = {"E01": "add", "E02": "remove"}
    outcomes(tmp_path, frozen, classes, {"E01": unit("E01")})
    second = outcomes(tmp_path, frozen, classes, {"E01": unit("E01", requested=["cat"])})
    assert second["complete"] is False
    partial = json.loads((tmp_path / run.PARTIAL_FILE).read_text(encoding="utf-8"))
    assert partial["E01"] == {"requested": ["cat"]}
    units = {"E01": unit("E01", requested=["cat"]), "E02": unit("E02")}
    outcomes(tmp_path, frozen, classes, units)
    assert not (tmp_path / run.PARTIAL_FILE).exists() and (tmp_path / run.OUTCOMES_FILE).exists()
    outcomes(tmp_path, frozen, classes, units)  # an identical rewrite is accepted
    changed = {"E01": unit("E01"), "E02": unit("E02")}
    with pytest.raises(run.Edit712RunError):
        outcomes(tmp_path, frozen, classes, changed)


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
    record = json.loads((tmp_path / "out" / "units" / "E01.json").read_text(encoding="utf-8"))
    assert record["frozen_sha256"] == "s" and record["window"] == "w"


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
    assert seen == [] and stopped is not None and "E01.json" in stopped


def test_loop_skips_a_recorded_row_and_runs_the_next(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    seen, settings = loop_fixture(monkeypatch, tmp_path, {}, set())
    put(tmp_path / "out", unit("E01"))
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

    def __init__(self, verdicts: dict[str, str], *, invalid: bool = False) -> None:
        self.verdicts = verdicts
        self.invalid = invalid
        self.messages = self
        self.calls: list[dict[str, Any]] = []

    async def create(self, **kwargs: Any) -> Any:
        from tests.unit import claude_fixtures as fixtures

        self.calls.append(kwargs)
        if self.invalid:
            return fixtures.message("{}")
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

    from image_correction.requirement_ledger import (
        ExtractionMethod,
        PlannerAttemptEvidence,
        PlannerAttemptKind,
        PlannerAttemptOutcome,
        RequirementPlannerPayload,
        ledger_from_planner_payload,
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
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    verdicts: dict[str, str],
    *,
    invalid: bool = False,
) -> tuple[dict[str, Any], Any, Path, Any]:
    from tests.unit import claude_fixtures as fixtures

    project = stage_project(tmp_path)
    resolved = run.resolve_settings(ROOT, project)
    client = ReaderClient(verdicts, invalid=invalid)
    with monkeypatch.context() as patch:
        patch.setattr(
            requirement_runtime,
            "ClaudeCallLedger",
            partial(ClaudeCallLedger, clock=credited_example_clock),
        )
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


def test_one_row_through_the_real_stage_and_a_real_ledger(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    verdicts = {"hat": "affirmed", "cat": "negated"}
    record, resolved, project, client = run_stage_row(tmp_path, monkeypatch, verdicts)
    assert record["status"] == "measured" and record["failure"] is None, record["failure"]
    assert record["plan_source"] == "none" and record["placeholder_source"] is True
    assert record["retrieval_failure"] == "client_setup_failed"
    assert [a["model_id"] for a in record["planner_attempts"]] == ["claude-haiku-5-5"]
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
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    record, _resolved, _project, _client = run_stage_row(tmp_path, monkeypatch, {})
    assert record["status"] == "measured" and record["requested"] == []


def test_an_invalid_reader_reply_is_a_failed_row_that_keeps_the_paid_evidence(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    record, resolved, project, _client = run_stage_row(tmp_path, monkeypatch, {}, invalid=True)
    assert record["status"] == "failed" and record["requested"] == []
    assert record["failure"].startswith("reader_failure:")
    assert record["negation_judgement"]["calls"] == 1 and record["replies"]
    path = run.ledger_file(project, resolved.settings)
    assert run.ledger_spent(path, resolved.settings) == 1


def perfect_units(frozen: Any) -> dict[str, dict[str, Any]]:
    return {
        row.row_id: unit(
            row.row_id,
            frozen_sha256=frozen.sha256,
            window=frozen.window,
            requested=[e.text for e in row.entities if e.expect_request],
        )
        for row in frozen.rows
    }


def ledger_of(units: dict[str, dict[str, Any]]) -> frozenset[str]:
    return frozenset(call for record in units.values() for call in record["call_ids"])


def bar_of(tmp_path: Path, units: dict[str, dict[str, Any]], frozen: Any = None) -> dict[str, Any]:
    frozen = frozen or load_set(ROOT)
    summary = outcomes(
        tmp_path,
        frozen,
        run.row_classes(ROOT),
        units,
        calls_used=135,
        held=ledger_of(units),
    )
    return summary


def judged_row(frozen: Any, classes: dict[str, str], *, excluded: bool) -> Any:
    return next(
        r
        for r in frozen.rows
        if classes[r.row_id] not in run.AUDIT_PATH_CLASSES
        and any(e.label in {"excluded", "deictic"} for e in r.entities) == excluded
    )


def test_725_bar_is_judged_on_the_rows_outside_remove_and_replace(tmp_path: Path) -> None:
    frozen = load_set(ROOT)
    classes = run.row_classes(ROOT)
    bar = bar_of(tmp_path, perfect_units(frozen))["bar_725"]
    audit_rows = sum(1 for name in classes.values() if name in run.AUDIT_PATH_CLASSES)
    assert (bar["rows_judged"], audit_rows) == (34, 11)
    assert bar["passes_717_bar"] is True and bar["blocked_by"] == {}
    assert bar["score_ungated"]["correct"] == bar["score_ungated"]["entities"]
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
    bar = bar_of(tmp_path, units)["bar_725"]
    assert bar["passes_717_bar"] is True
    shown = bar["audit_path_not_measured"][classes[victim.row_id]]
    assert shown["correct"] < shown["entities"]


def test_725_an_admitted_excluded_entity_outside_those_classes_fails_the_bar(
    tmp_path: Path,
) -> None:
    frozen = load_set(ROOT)
    units = perfect_units(frozen)
    row = judged_row(frozen, run.row_classes(ROOT), excluded=True)
    units[row.row_id]["requested"] = [e.text for e in row.entities]
    bar = bar_of(tmp_path, units)["bar_725"]
    assert bar["passes_717_bar"] is False
    assert bar["score_ungated"]["admitted_excluded"] >= 1


def test_725_a_failed_judged_row_blocks_the_pass_even_when_the_score_passes(
    tmp_path: Path,
) -> None:
    frozen = load_set(ROOT)
    units = perfect_units(frozen)
    row = judged_row(frozen, run.row_classes(ROOT), excluded=True)
    units[row.row_id].update(status="failed", requested=[])
    summary = bar_of(tmp_path, units)
    bar = summary["bar_725"]
    assert bar["score_ungated"]["passes_717_bar"] is True  # the lossy projection alone passes
    assert bar["passes_717_bar"] is False and bar["blocked_by"] == {"failed_rows": [row.row_id]}
    assert summary["failed_rows"] == [row.row_id]


def test_725_an_unlabelled_request_on_a_judged_row_blocks_the_pass(tmp_path: Path) -> None:
    frozen = load_set(ROOT)
    units = perfect_units(frozen)
    row = judged_row(frozen, run.row_classes(ROOT), excluded=True)
    units[row.row_id]["unlabelled"] = [{"start": 0, "end": 99, "excerpt": "a wider phrase"}]
    bar = bar_of(tmp_path, units)["bar_725"]
    assert bar["score_ungated"]["passes_717_bar"] is True
    assert bar["passes_717_bar"] is False and bar["blocked_by"] == {"unlabelled_rows": [row.row_id]}


def test_725_a_failed_audit_path_row_does_not_block_the_judged_rows(tmp_path: Path) -> None:
    frozen = load_set(ROOT)
    classes = run.row_classes(ROOT)
    units = perfect_units(frozen)
    row = next(r for r in frozen.rows if classes[r.row_id] in run.AUDIT_PATH_CLASSES)
    units[row.row_id].update(status="failed", requested=[])
    summary = bar_of(tmp_path, units)
    assert summary["bar_725"]["passes_717_bar"] is True
    assert summary["failed_rows"] == [row.row_id]


def test_725_refuses_a_set_without_every_row_and_has_no_bar_for_a_partial_run(
    tmp_path: Path,
) -> None:
    frozen = load_set(ROOT)
    classes = run.row_classes(ROOT)
    units = perfect_units(frozen)
    with pytest.raises(run.Edit712RunError):
        run.bar_725(frozen, classes, {k: v for k, v in units.items() if k != "E01"}, 135)
    partial = {"E01": units["E01"]}
    summary = outcomes(tmp_path, frozen, classes, partial, 3, ledger_of(partial))
    assert summary["bar_725"] is None and summary["complete"] is False


def test_725_without_a_ledger_binding_there_is_no_bar(tmp_path: Path) -> None:
    frozen = load_set(ROOT)
    units = perfect_units(frozen)
    summary = outcomes(tmp_path, frozen, run.row_classes(ROOT), units, calls_used=135)
    assert summary["bar_725"] is None


def test_the_records_must_match_the_window_ledger(tmp_path: Path) -> None:
    frozen = load_set(ROOT)
    units = perfect_units(frozen)
    held = ledger_of(units)
    classes = run.row_classes(ROOT)
    with pytest.raises(run.Edit712RunError):  # a ledger call that no record names
        outcomes(tmp_path / "a", frozen, classes, units, 135, held | {"audit-claude:z:1"})
    with pytest.raises(run.Edit712RunError):  # a recorded call that the ledger does not hold
        outcomes(tmp_path / "b", frozen, classes, units, 135, held - {"x"} - {sorted(held)[0]})
    swapped = perfect_units(frozen)
    swapped["E01"]["call_ids"] = swapped["E02"]["call_ids"]  # a call of another row
    with pytest.raises(run.Edit712RunError):
        outcomes(tmp_path / "c", frozen, classes, swapped, 135, ledger_of(swapped))


def test_a_ledger_created_under_another_cap_refuses_the_pinned_cap(tmp_path: Path) -> None:
    """Q2 (measured): the window file binds the profile that created it, so no smaller-cap run on
    the ``c11-edit712`` file is possible before the 135-call run."""

    from image_correction.claude_call_ledger import ClaudeCallLedger, ClaudeLedgerError

    project = stage_project(tmp_path)
    full = run.resolve_settings(ROOT, project)
    claude = full.settings.claude
    small_ledger = claude.ledger.model_copy(
        update={
            "max_successful_calls": 3,
            "role_limits": claude.ledger.role_limits.model_copy(update={"planner": 2, "reader": 1}),
        }
    )
    small = full.settings.model_copy(
        update={"claude": claude.model_copy(update={"ledger": small_ledger})}
    )
    reserve_one(SimpleNamespace(settings=small, project_paths=full.project_paths), "probe-1")
    with pytest.raises(ClaudeLedgerError):
        ClaudeCallLedger(full.project_paths, claude.ledger)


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


# ---- fix round 3: rerun tag, review evidence, capture guard -------------------------------------


def test_a_run_tag_changes_request_ids_and_owned_prefixes_only() -> None:
    assert run.request_id_of("E05") == "edit712-E05"
    assert run.request_id_of("E05", "r3a") == "edit712-E05-r3a"
    plain, tagged = run.owned_prefixes("E05", "claude"), run.owned_prefixes("E05", "claude", "r3a")
    assert plain[0] != tagged[0] and plain[1] != tagged[1]
    assert run.owned_prefixes("E05", "claude", "") == plain


@pytest.mark.parametrize("tag", ["", "A", "a-b", "a b", "x" * 17, "é", "a/b"])
def test_an_invalid_run_tag_is_refused(tag: str) -> None:
    with pytest.raises(run.Edit712RunError):
        run.check_run_tag(tag, load_set(ROOT))


def test_a_valid_run_tag_is_returned() -> None:
    assert run.check_run_tag("r3a", load_set(ROOT)) == "r3a"


def test_an_old_unit_without_run_tag_still_reads_untagged_and_a_tag_mismatch_is_refused(
    tmp_path: Path,
) -> None:
    put(tmp_path, unit("E01"))
    assert run.read_unit(tmp_path, "E01", "s", "w")["row"] == "E01"
    with pytest.raises(run.Edit712RunError):
        run.read_unit(tmp_path, "E01", "s", "w", "r3a")
    put(tmp_path, unit("E02", run_tag="r3a"))
    with pytest.raises(run.Edit712RunError):
        run.read_unit(tmp_path, "E02", "s", "w")


def test_verification_names_superseded_records_and_each_records_own_tag() -> None:
    old = unit("E05", status="failed", call_ids=[run.owned_prefixes("E05", "claude")[0] + "1"])
    new_id = run.owned_prefixes("E05", "claude", "r3a")[0] + "1"
    new = unit("E05", run_tag="r3a", call_ids=[new_id])
    held = frozenset({old["call_ids"][0], new_id})
    run.verify_units_against_ledger({"E05": new}, held, "claude", [old])
    with pytest.raises(run.Edit712RunError):
        run.verify_units_against_ledger({"E05": new}, held, "claude")
    foreign = unit("E05", call_ids=[new_id])
    with pytest.raises(run.Edit712RunError):
        run.verify_units_against_ledger({"E05": foreign}, held, "claude", [old])


def test_a_tagged_rerun_needs_a_base_rows_and_only_failed_rows(tmp_path: Path) -> None:
    frozen = load_set(ROOT)
    args = argparse.Namespace(run_tag="r3a", base_directory=None, rows=["E05"])
    with pytest.raises(run.Edit712RunError):
        run.rerun_base(args, frozen, tmp_path, tmp_path / "new")
    args.base_directory = "base"
    stale = argparse.Namespace(run_tag=None, base_directory="base", rows=None)
    with pytest.raises(run.Edit712RunError):
        run.rerun_base(stale, frozen, tmp_path, tmp_path / "new")
    put(
        tmp_path / "base",
        unit("E05", frozen_sha256=frozen.sha256, window=frozen.window, status="measured"),
    )
    with pytest.raises(run.Edit712RunError):
        run.rerun_base(args, frozen, tmp_path, tmp_path / "new")


def test_the_runtime_check_refuses_capture_off(tmp_path: Path) -> None:
    project = stage_project(tmp_path)
    settings = run.resolve_settings(ROOT, project).settings
    frozen = load_set(ROOT)
    assert settings.requirement_planner.schema_failure_capture.enabled is True
    off = settings.requirement_planner.schema_failure_capture.model_copy(update={"enabled": False})
    planner = settings.requirement_planner.model_copy(update={"schema_failure_capture": off})
    with pytest.raises(run.Edit712RunError):
        run.check_runtime(settings.model_copy(update={"requirement_planner": planner}), frozen)


# ---- audit 730 F1: a rerun keeps its first failure in the verdict -------------------------------


def rerun_fixture(
    frozen: Any, row_id: str, *, rerun_status: str = "measured"
) -> tuple[dict[str, dict[str, Any]], dict[str, dict[str, Any]], list[dict[str, Any]]]:
    """Perfect units in which ``row_id`` failed once (earlier run) and was rerun under ``r3a``."""

    units = perfect_units(frozen)
    base = dict(units[row_id], status="failed", failure="stage_error:Boom", requested=[])
    base["call_ids"] = [run.owned_prefixes(row_id, "claude")[0] + "9"]
    new_id = run.owned_prefixes(row_id, "claude", "r3a")[0] + "1"
    units[row_id] = dict(units[row_id], run_tag="r3a", call_ids=[new_id], status=rerun_status)
    return units, {row_id: base}, run.rerun_entries(units, {row_id: base})


def rerun_summary(
    tmp_path: Path, frozen: Any, units: dict[str, Any], base: dict[str, Any], entries: Any
) -> dict[str, Any]:
    return outcomes(
        tmp_path,
        frozen,
        run.row_classes(ROOT),
        units,
        calls_used=135,
        held=ledger_of(units) | ledger_of(base),
        superseded=list(base.values()),
        reruns=entries,
    )


def test_f1_a_row_that_failed_then_passed_stays_visible_with_its_first_failure(
    tmp_path: Path,
) -> None:
    frozen = load_set(ROOT)
    row = judged_row(frozen, run.row_classes(ROOT), excluded=False).row_id
    units, base, entries = rerun_fixture(frozen, row)
    first = {"status": "failed", "failure": "stage_error:Boom", "run_tag": ""}
    assert entries == [{"row": row, "run_tag": "r3a", "first_failure": first}]
    summary = rerun_summary(tmp_path, frozen, units, base, entries)
    bar = summary["bar_725"]
    assert summary["reruns"] == entries and bar["reruns"] == [dict(entries[0], judged=True)]
    assert (summary["failed_rows"], summary["failed_count"]) == ([], 0)
    assert summary["first_attempt_failed_count"] == 1
    assert (summary["first_pass_measured"], summary["rerun_measured"]) == (44, 1)
    assert (bar["first_pass_measured"], bar["rerun_measured"]) == (33, 1)
    assert bar["rows_judged"] == 34 and bar["blocked_by"] == {}
    # The pass rule is untouched (decision 725); the alias carries the same value.
    assert bar["passes_717_bar"] is True and bar["passes_725_subset_bar"] is True


def test_f1_a_rerun_that_fails_again_is_still_a_failed_row_and_not_rerun_measured(
    tmp_path: Path,
) -> None:
    frozen = load_set(ROOT)
    row = judged_row(frozen, run.row_classes(ROOT), excluded=False).row_id
    units, base, entries = rerun_fixture(frozen, row, rerun_status="failed")
    summary = rerun_summary(tmp_path, frozen, units, base, entries)
    bar = summary["bar_725"]
    assert summary["failed_rows"] == [row] and summary["rerun_measured"] == 0
    assert summary["first_attempt_failed_count"] == 1
    assert bar["blocked_by"] == {"failed_rows": [row]} and bar["passes_717_bar"] is False
    assert bar["passes_725_subset_bar"] is False and len(bar["reruns"]) == 1


def test_f1_a_rerun_of_an_audit_path_row_is_listed_apart_from_the_judged_counts(
    tmp_path: Path,
) -> None:
    frozen = load_set(ROOT)
    classes = run.row_classes(ROOT)
    row = next(r.row_id for r in frozen.rows if classes[r.row_id] in run.AUDIT_PATH_CLASSES)
    units, base, entries = rerun_fixture(frozen, row)
    bar = rerun_summary(tmp_path, frozen, units, base, entries)["bar_725"]
    assert [(e["row"], e["judged"]) for e in bar["reruns"]] == [(row, False)]
    assert (bar["first_pass_measured"], bar["rerun_measured"]) == (34, 0)


def test_f1_a_row_that_passed_first_time_is_not_a_rerun(tmp_path: Path) -> None:
    frozen = load_set(ROOT)
    summary = bar_of(tmp_path, perfect_units(frozen))
    bar = summary["bar_725"]
    assert summary["reruns"] == [] and bar["reruns"] == []
    assert (summary["first_pass_measured"], summary["rerun_measured"]) == (45, 0)
    assert summary["first_attempt_failed_count"] == 0
    assert (bar["first_pass_measured"], bar["rerun_measured"]) == (34, 0)
    assert bar["passes_725_subset_bar"] is bar["passes_717_bar"] is True


def test_f1_a_failed_row_that_was_not_rerun_counts_as_a_first_attempt_failure(
    tmp_path: Path,
) -> None:
    frozen = load_set(ROOT)
    units = perfect_units(frozen)
    row = judged_row(frozen, run.row_classes(ROOT), excluded=True).row_id
    units[row].update(status="failed", requested=[])
    summary = bar_of(tmp_path, units)
    assert summary["first_attempt_failed_count"] == 1 and summary["failed_count"] == 1
    assert summary["first_pass_measured"] == 44 and summary["rerun_measured"] == 0


def test_f1_a_second_rerun_keeps_the_first_failure_not_the_second() -> None:
    first = {"status": "failed", "failure": "planner_error:A", "run_tag": ""}
    second = unit("E05", run_tag="r3a", status="failed", failure="stage_error:B")
    second["first_failure"] = first
    assert run.first_failure_of(second) == first
    third = unit("E05", run_tag="r3b", first_failure=first)
    assert run.rerun_entries({"E05": third}, {"E05": second}) == [
        {"row": "E05", "run_tag": "r3b", "first_failure": first}
    ]
    plain = unit("E05", run_tag="r3a", status="failed", failure="stage_error:B")
    assert run.first_failure_of(plain) == {
        "status": "failed",
        "failure": "stage_error:B",
        "run_tag": "r3a",
    }


def test_f1_a_rerun_record_without_any_first_failure_is_refused() -> None:
    with pytest.raises(run.Edit712RunError):
        run.rerun_entries({"E05": unit("E05", run_tag="r3a")}, {})
    derived = run.rerun_entries(
        {"E05": unit("E05", run_tag="r3a")}, {"E05": unit("E05", status="failed", failure="x")}
    )
    assert derived[0]["first_failure"] == {"status": "failed", "failure": "x", "run_tag": ""}
    assert run.rerun_entries({"E05": unit("E05")}, {}) == []


@pytest.mark.parametrize("which", range(len(run.PINNED_COMPOSITION)))
def test_a_duplicate_key_in_any_composed_profile_is_refused_by_the_strict_reader(
    tmp_path: Path, which: int
) -> None:
    for index, name in enumerate(run.PINNED_COMPOSITION):
        text = (ROOT / name).read_text(encoding="utf-8")
        if index == which:
            text += "\nduplicated_probe_key: 1\nduplicated_probe_key: 2\n"
        target = tmp_path / name
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(text, encoding="utf-8")
    with pytest.raises(yaml.YAMLError):
        run.composed_document(tmp_path)
    assert run.composed_document(ROOT)  # the committed composition still loads


# ---- decision 729: offline rescoring of recorded units (0 calls) --------------------------------


def ent(text: str, label: str, start: int, end: int) -> Any:
    return SimpleNamespace(text=text, label=label, start=start, end=end)


ROW729 = SimpleNamespace(
    row_id="X01",
    instruction="a" * 60,
    entities=(
        ent("cat", "wanted", 10, 13),
        ent("hat", "kept", 20, 23),
        ent("dog", "excluded", 30, 33),
        ent("this", "deictic", 40, 44),
    ),
)


def assigned(*spans: tuple[int, int]) -> dict[str, Any]:
    return run.assign_spans(ROW729, [(s, e, "x") for s, e in spans])


def test_729_a_span_containing_one_labelled_entity_is_credited_to_it() -> None:
    result = assigned((8, 15))
    assert result["credited"] == ["cat"] and result["leaked"] == []
    assert result["unassigned"] == [] and result["multi_entity"] == []
    assert assigned((10, 13))["credited"] == ["cat"]  # an exact span is the same rule


@pytest.mark.parametrize("span, name", [((28, 36), "dog"), ((38, 50), "this"), ((30, 33), "dog")])
def test_729_a_span_containing_an_excluded_or_deictic_entity_is_leaked(
    span: tuple[int, int], name: str
) -> None:
    result = assigned(span)
    assert [item["entities"] for item in result["leaked"]] == [[name]]
    assert result["credited"] == [] and result["multi_entity"] == []
    assert run.requested_729(result) == [name]  # the scorer sees it as admitted


def test_729_a_span_with_no_entity_is_unassigned_and_never_counted() -> None:
    result = assigned((0, 5), (50, 59))
    assert [(i["start"], i["end"]) for i in result["unassigned"]] == [(0, 5), (50, 59)]
    assert run.requested_729(result) == []


@pytest.mark.parametrize("span", [(11, 12), (11, 14), (9, 12), (31, 32)])
def test_729_a_span_inside_or_partly_over_an_entity_is_unassigned(span: tuple[int, int]) -> None:
    result = assigned(span)
    assert result["credited"] == [] and result["leaked"] == [] and len(result["unassigned"]) == 1


def test_729_a_span_with_two_labelled_entities_credits_no_one() -> None:
    result = assigned((8, 25))
    assert result["credited"] == [] and result["leaked"] == []
    assert [item["entities"] for item in result["multi_entity"]] == [["cat", "hat"]]
    assert run.requested_729(result) == []


def test_729_an_excluded_and_a_wanted_entity_in_one_span_is_leaked_and_multi_entity() -> None:
    result = assigned((8, 36))
    assert result["credited"] == []
    assert [item["entities"] for item in result["leaked"]] == [["dog"]]
    assert [item["entities"] for item in result["multi_entity"]] == [["cat", "hat", "dog"]]
    assert run.requested_729(result) == ["dog"]


@given(
    st.lists(
        st.tuples(st.integers(0, 59), st.integers(1, 60)).filter(lambda p: p[0] < p[1]),
        max_size=6,
    )
)
def test_property_729_every_span_lands_in_exactly_one_class(spans: list[tuple[int, int]]) -> None:
    result = assigned(*spans)
    never = {"dog", "this"}
    leaked_spans = {(i["start"], i["end"]) for i in result["leaked"]}
    unassigned_spans = {(i["start"], i["end"]) for i in result["unassigned"]}
    for start, end in spans:
        held = [e.text for e in ROW729.entities if start <= e.start and e.end <= end]
        assert ((start, end) in leaked_spans) == bool(never & set(held))
        assert ((start, end) in unassigned_spans) == (not held)
    assert not set(result["credited"]) & never
    assert set(run.requested_729(result)) >= set(result["credited"])


def project729(
    tmp_path: Path,
    edit: Any = None,
    rerun: dict[str, dict[str, Any]] | None = None,
) -> tuple[Path, Any]:
    """A project root holding ``base`` units (every frozen row, 0 calls) and an optional ``rerun``
    directory tagged ``r3a``; ``edit`` may change the base units."""

    frozen = load_set(ROOT)
    units = perfect_units(frozen)
    for record in units.values():
        record.update(ledger_calls_total=3, call_ids=[], failure=None)
    if edit is not None:
        edit(units, frozen)
    for record in units.values():
        put(tmp_path / "base", record)
    for record in (rerun or {}).values():
        put(tmp_path / "rerun", dict(record, run_tag="r3a", frozen_sha256=frozen.sha256))
    return tmp_path, frozen


def score_args(tmp_path: Path, **updates: Any) -> argparse.Namespace:
    values: dict[str, Any] = {
        "base_directory": "base",
        "rerun_directory": None,
        "run_tag": None,
        "output_directory": "out/729",
    }
    return argparse.Namespace(**(values | updates))


def widened_single(frozen: Any) -> tuple[Any, Any, tuple[int, int]]:
    """A judged row, a wanted entity of it and a strictly wider span that contains only it."""

    classes = run.row_classes(ROOT)
    for row in frozen.rows:
        if classes[row.row_id] in run.AUDIT_PATH_CLASSES:
            continue
        for item in row.entities:
            if not item.expect_request:
                continue
            span = (max(0, item.start - 1), min(len(row.instruction), item.end + 1))
            held = [e for e in row.entities if span[0] <= e.start and e.end <= span[1]]
            if held == [item] and span != (item.start, item.end):
                return row, item, span
    raise AssertionError("the frozen set has no row with a widenable single wanted entity")


def test_729_the_report_credits_a_containing_span_and_keeps_the_exact_count_unchanged(
    tmp_path: Path,
) -> None:
    frozen = load_set(ROOT)
    row, item, span = widened_single(frozen)

    def edit(units: dict[str, dict[str, Any]], _frozen: Any) -> None:
        record = units[row.row_id]
        record["requested"] = [t for t in record["requested"] if t != item.text]
        record["unlabelled"] = [{"start": span[0], "end": span[1], "excerpt": "wider"}]

    root, _ = project729(tmp_path, edit)
    summary = run.score_729(ROOT, root, score_args(root))
    report = json.loads((root / summary["file"]).read_text(encoding="utf-8"))
    mine = next(r for r in report["rows"] if r["row"] == row.row_id)
    assert mine["729"]["correct"] == mine["exact"]["correct"] + 1  # credited by containment
    assert item.text in mine["729"]["requested"] and item.text not in mine["exact"]["requested"]
    assert summary["calls"] == 0 and report["calls"] == 0 and report["provider_constructions"] == 0
    # The exact column is the existing scorer on the recorded requested lists, unchanged.
    units = perfect_units(frozen)
    recorded = {r.row_id: {"requested": list(units[r.row_id]["requested"])} for r in frozen.rows}
    recorded[row.row_id]["requested"] = [
        t for t in recorded[row.row_id]["requested"] if t != item.text
    ]
    from scripts.edit712_measurement import PASS_BAR_717, score

    expected = score(frozen, recorded, calls_used=3, bar=PASS_BAR_717)
    shown = report["score_all_rows"]["exact"]
    assert (shown["correct"], shown["entities"], shown["admitted_excluded"]) == (
        expected["correct"],
        expected["entities"],
        expected["admitted_excluded"],
    )
    assert (
        report["bar_725"]["729"]["rows_judged"] == 34 == report["bar_725"]["exact"]["rows_judged"]
    )
    assert report["ledger_binding"] == "not_checked_offline"


def test_729_an_unassigned_span_is_listed_and_does_not_block_the_729_bar(tmp_path: Path) -> None:
    def edit(units: dict[str, dict[str, Any]], frozen: Any) -> None:
        row = next(r for r in frozen.rows if len(r.instruction) > 3)
        units[row.row_id]["unlabelled"] = [{"start": 0, "end": 1, "excerpt": "x"}]

    root, frozen = project729(tmp_path, edit)
    report = json.loads(
        (root / run.score_729(ROOT, root, score_args(root))["file"]).read_text(encoding="utf-8")
    )
    classes = run.row_classes(ROOT)
    row = next(r for r in frozen.rows if len(r.instruction) > 3)
    placed_unassigned = [u for u in report["unassigned"] if u["row"] == row.row_id]
    contained = [e for e in row.entities if e.start == 0 and e.end <= 1]
    assert bool(placed_unassigned) != bool(contained)
    if classes[row.row_id] not in run.AUDIT_PATH_CLASSES and placed_unassigned:
        assert "unlabelled_rows" in report["bar_725"]["exact"]["blocked_by"]
        assert "unlabelled_rows" not in report["bar_725"]["729"]["blocked_by"]


def test_729_a_leaked_span_fails_the_729_bar_and_is_listed(tmp_path: Path) -> None:
    frozen = load_set(ROOT)
    classes = run.row_classes(ROOT)
    row = judged_row(frozen, classes, excluded=True)
    item = next(e for e in row.entities if not e.expect_request)

    def edit(units: dict[str, dict[str, Any]], _frozen: Any) -> None:
        units[row.row_id]["unlabelled"] = [{"start": item.start, "end": item.end, "excerpt": "x"}]

    root, _ = project729(tmp_path, edit)
    report = json.loads(
        (root / run.score_729(ROOT, root, score_args(root))["file"]).read_text(encoding="utf-8")
    )
    assert {"row": row.row_id, "entities": [item.text]}.items() <= report["leaked"][0].items()
    assert report["bar_725"]["729"]["passes_725_subset_bar"] is False
    assert report["score_all_rows"]["729"]["admitted_excluded"] >= 1


def test_729_a_rerun_keeps_its_first_failure_and_only_a_failed_base_row_is_rerun(
    tmp_path: Path,
) -> None:
    frozen = load_set(ROOT)
    row = judged_row(frozen, run.row_classes(ROOT), excluded=False)

    def edit(units: dict[str, dict[str, Any]], _frozen: Any) -> None:
        units[row.row_id].update(status="failed", failure="planner_incomplete", requested=[])

    fixed = perfect_units(frozen)[row.row_id] | {"ledger_calls_total": 3, "call_ids": []}
    root, _ = project729(tmp_path, edit, {row.row_id: fixed})
    summary = run.score_729(ROOT, root, score_args(root, rerun_directory="rerun", run_tag="r3a"))
    report = json.loads((root / summary["file"]).read_text(encoding="utf-8"))
    assert report["reruns"][0]["first_failure"]["failure"] == "planner_incomplete"
    assert report["failed_rows"] == [] and report["bar_725"]["729"]["rerun_measured"] == 1
    other = tmp_path / "again"
    root2, _ = project729(other, None, {row.row_id: fixed})  # base row measured: not a rerun row
    with pytest.raises(run.Edit712RunError):
        run.score_729(ROOT, root2, score_args(root2, rerun_directory="rerun", run_tag="r3a"))
    with pytest.raises(run.Edit712RunError):  # a tag without a directory
        run.score_729(ROOT, root, score_args(root, run_tag="r3a", output_directory="out/x"))


def test_729_score_constructs_no_runtime_settings_or_provider(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def boom(*_args: Any, **_kwargs: Any) -> Any:
        raise AssertionError("a provider, runtime or ledger was constructed by the offline score")

    for name in (
        "compose_runtime",
        "resolve_settings",
        "ledger_file",
        "ledger_ids",
        "real_planner",
    ):
        monkeypatch.setattr(run, name, boom)
    root, _ = project729(tmp_path)
    assert run.score_729(ROOT, root, score_args(root))["calls"] == 0


def test_729_the_output_is_written_once_and_never_inside_a_run_directory(tmp_path: Path) -> None:
    root, _ = project729(tmp_path)
    for bad in ("base", "base/sub", ".", "base/../base"):
        with pytest.raises(run.Edit712RunError):
            run.score_729(ROOT, root, score_args(root, output_directory=bad))
    (root / "runs" / "other" / "units").mkdir(parents=True)
    with pytest.raises(run.Edit712RunError):  # inside a directory that holds units
        run.score_729(ROOT, root, score_args(root, output_directory="runs/other/deeper"))
    before = {p.name: p.read_bytes() for p in (root / "base" / "units").glob("*.json")}
    first = run.score_729(ROOT, root, score_args(root))
    with pytest.raises(run.Edit712RunError):  # never replaced
        run.score_729(ROOT, root, score_args(root))
    after = {p.name: p.read_bytes() for p in (root / "base" / "units").glob("*.json")}
    written = (root / first["file"]).read_bytes()
    assert before == after and first["sha256"] == hashlib.sha256(written).hexdigest()
    assert not (root / "base" / run.SCORE729_FILE).exists()


def test_729_a_malformed_or_foreign_span_refuses_the_row() -> None:
    row = ROW729
    with pytest.raises(run.Edit712RunError):
        run.reader_spans({"requested": ["ghost"], "unlabelled": []}, row)
    for bad in (
        {"start": 5, "end": 5, "excerpt": "x"},
        {"start": 0, "end": 99, "excerpt": "x"},
        "z",
    ):
        with pytest.raises(run.Edit712RunError):
            run.reader_spans({"requested": [], "unlabelled": [bad]}, row)
    spans = run.reader_spans({"requested": ["cat"], "unlabelled": []}, row)
    assert spans == [(10, 13, "cat")]


def test_729_the_score_command_needs_no_live_and_refuses_it(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    root, _ = project729(tmp_path)
    common = ["score", "--root", str(ROOT), "--project-root", str(root), "--base-directory", "base"]
    assert run.main([*common, "--output-directory", "out/cli"]) == 0
    assert json.loads(capsys.readouterr().out)["calls"] == 0
    assert run.main([*common, "--output-directory", "out/live", "--live"]) == 3
    assert run.main(common) == 3  # no output directory


def test_f1_the_durable_stamp_wins_over_the_base_record_when_they_differ() -> None:
    stamp = {"status": "failed", "failure": "planner_error:ORIGINAL", "run_tag": ""}
    stamped = unit("E05", run_tag="r3b", first_failure=stamp)
    base = unit("E05", run_tag="r3a", status="failed", failure="stage_error:LATER")
    assert run.rerun_entries({"E05": stamped}, {"E05": base}) == [
        {"row": "E05", "run_tag": "r3b", "first_failure": stamp}
    ]
    assert run.first_failure_of(dict(base, first_failure=stamp)) == stamp


def test_f1_an_unbound_summary_says_the_reruns_are_unknown_when_their_list_was_refused() -> None:
    try:
        run.rerun_entries({"E05": unit("E05", run_tag="r3a")}, {})
    except run.Edit712RunError as error:
        refused = run.unbound_summary(error, 1, None)
    assert refused["reruns"] is None and "first failure" in refused["reruns_unknown"]
    assert refused["bar_725"] is None and refused["unbound"] == refused["reruns_unknown"]
    entry = {"row": "E05", "run_tag": "r3a", "first_failure": {"status": "failed", "run_tag": ""}}
    known = run.unbound_summary(run.Edit712RunError("ledger"), 1, [entry])
    assert known["reruns"] == [entry] and "reruns_unknown" not in known
    none = run.unbound_summary(run.Edit712RunError("ledger"), 1, [])
    assert none["reruns"] == [] and "reruns_unknown" not in none


def test_f1_the_loop_stamps_the_first_failure_into_the_rerun_record_and_it_survives_a_chain(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    _seen, settings = loop_fixture(monkeypatch, tmp_path, {"E01": "failed"}, set())

    def rerun(directory: Path, earlier: dict[str, Any], tag: str) -> dict[str, Any]:
        done, _stopped = asyncio.run(
            run.run_rows(
                None,
                frozen_two().rows,
                frozen_two(),
                settings=settings,
                project_root=tmp_path,
                directory=directory,
                limits=run.RunLimits(135, 1e9, 5),
                run_tag=tag,
                earlier=earlier,
            )
        )
        return done

    base = unit("E01", status="failed", failure="planner_error:A")
    done = rerun(tmp_path / "b", {"E01": base}, "r3a")
    stamped = json.loads((tmp_path / "b" / "units" / "E01.json").read_text(encoding="utf-8"))
    expected = {"status": "failed", "failure": "planner_error:A", "run_tag": ""}
    assert stamped["first_failure"] == expected
    assert "first_failure" not in done["E02"]  # a row the earlier run did not hold: no stamp
    again = rerun(tmp_path / "c", {"E01": stamped}, "r3b")
    assert again["E01"]["first_failure"] == expected


def test_f1_an_untagged_run_never_stamps_a_first_failure(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    _seen, settings = loop_fixture(monkeypatch, tmp_path, {}, set())
    done, _stopped = asyncio.run(
        run.run_rows(
            None,
            frozen_two().rows,
            frozen_two(),
            settings=settings,
            project_root=tmp_path,
            directory=tmp_path / "out",
            limits=run.RunLimits(135, 1e9, 5),
            earlier={"E01": unit("E01", status="failed")},
        )
    )
    assert all("first_failure" not in record for record in done.values())


def test_f1_a_malformed_first_failure_in_a_unit_record_is_refused(tmp_path: Path) -> None:
    put(tmp_path, unit("E01", first_failure="failed"))
    with pytest.raises(run.Edit712RunError):
        run.read_unit(tmp_path, "E01", "s", "w")
    put(tmp_path, unit("E02", first_failure={"status": "failed", "run_tag": ""}))
    assert run.read_unit(tmp_path, "E02", "s", "w")["first_failure"]["status"] == "failed"
