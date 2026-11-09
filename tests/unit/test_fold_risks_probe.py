"""The T-FOLD-RISKS checker probe: its pre-registered file and its pure helpers (no model call).

The live calls (``scripts/r3_a0/fold_risks_probe.py``) are covered by the probe run itself;
here only the fixture shape, the candidate assembly, the confusion matrix and the refusals.
"""

from __future__ import annotations

import hashlib
import importlib.util
import json
import sys
from pathlib import Path
from typing import Any

import pytest

ROOT = Path(__file__).resolve().parents[2]
PATH = ROOT / "tests" / "fixtures" / "fold_risks_checker_probe_1.json"
SCRIPT = ROOT / "scripts" / "r3_a0" / "fold_risks_probe.py"
PROBE_SHA256 = "a034a4ea0a5ae27c97fc8052f74d035d19066c073ae9284337598f7ec011af96"


def load_script() -> Any:
    sys.path.insert(0, str(SCRIPT.parent))
    try:
        spec = importlib.util.spec_from_file_location("fold_risks_probe_under_test", SCRIPT)
        assert spec is not None
        assert spec.loader is not None
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
    finally:
        sys.path.remove(str(SCRIPT.parent))
    return module


PROBE = load_script()


def load_live_script() -> Any:
    path = ROOT / "scripts" / "r3_a0" / "fold_risks_live.py"
    sys.path.insert(0, str(path.parent))
    try:
        spec = importlib.util.spec_from_file_location("fold_risks_live_for_probe", path)
        assert spec is not None and spec.loader is not None
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
    finally:
        sys.path.remove(str(path.parent))
    return module


LIVE_SCRIPT = load_live_script()


def items() -> list[dict[str, Any]]:
    return list(json.loads(PATH.read_text(encoding="utf-8"))["items"])


def test_the_probe_file_is_the_pinned_one() -> None:
    assert hashlib.sha256(PATH.read_bytes()).hexdigest() == PROBE_SHA256
    assert len(PROBE.load_probe(PATH, PROBE_SHA256)) == 20
    with pytest.raises(SystemExit, match="sha256 mismatch"):
        PROBE.load_probe(PATH, "0" * 64)


PATH_2 = ROOT / "tests" / "fixtures" / "fold_risks_checker_probe_2.json"
PROBE_2_SHA256 = "7cb28de028eb6abc87ef4643d5a97b23a4ed4699a85b695a6c675a519f8af039"


def items_2() -> list[dict[str, Any]]:
    return list(json.loads(PATH_2.read_text(encoding="utf-8"))["items"])


def test_the_second_probe_file_is_the_pinned_one_and_keeps_its_id() -> None:
    assert hashlib.sha256(PATH_2.read_bytes()).hexdigest() == PROBE_2_SHA256
    probe_id, rows = PROBE.load_probe_file(PATH_2, PROBE_2_SHA256)
    assert probe_id == "FOLD-RISKS-CHECKER-PROBE-2"
    assert len(rows) == 60
    with pytest.raises(SystemExit, match="sha256 mismatch"):
        PROBE.load_probe_file(PATH_2, PROBE_SHA256)


def test_a_file_with_an_unregistered_probe_id_is_refused(tmp_path: Path) -> None:
    other = tmp_path / "other.json"
    other.write_text(json.dumps({"set_id": "SOMETHING-ELSE", "items": []}), encoding="utf-8")
    with pytest.raises(SystemExit, match="not a pre-registered probe file"):
        PROBE.load_probe_file(other, hashlib.sha256(other.read_bytes()).hexdigest())


def test_the_second_probe_has_thirty_replace_depictions_thirty_orders_and_six_languages() -> None:
    rows = items_2()
    assert len({row["id"] for row in rows}) == 60
    assert [row["label"] for row in rows].count("depiction") == 30
    assert [row["label"] for row in rows].count("order") == 30
    assert len({row["lang"] for row in rows}) >= 6
    for label in ("depiction", "order"):
        assert len({r["lang"] for r in rows if r["label"] == label}) >= 6
    shapes = {s: [r["subtype"] for r in rows].count(s) for s in {r["subtype"] for r in rows}}
    assert shapes == {
        "bare": 9, "clause": 5, "medium": 8, "reflection_story": 8,
        "replace": 16, "add_replace": 14,
    }  # fmt: skip
    for row in rows:
        assert (row["label"] == "order") == ("expected_taken" in row)
        candidate = PROBE.build_candidate(row)
        assert candidate.segment_text[candidate.start : candidate.end] == row["excerpt"]
        spans = [(start, end) for start, end, _ in candidate.entities]
        assert len(set(spans)) == len(spans)
        # An entity never overlaps the flagged verb, and an order takes a listed entity.
        assert all(end <= candidate.start or start >= candidate.end for start, end in spans)
        for index in row.get("expected_taken", ()):
            assert 0 <= index < len(candidate.entities)


PATH_3 = ROOT / "tests" / "fixtures" / "fold_risks_checker_probe_3.json"
PROBE_3_SHA256 = "6478ba793ca6484ad3a66e0d64b3ef24a10c1117a441cdbf5b9531130cc10038"


def test_the_third_probe_is_pinned_and_matches_its_pre_registered_shape() -> None:
    assert hashlib.sha256(PATH_3.read_bytes()).hexdigest() == PROBE_3_SHA256
    probe_id, rows = PROBE.load_probe_file(PATH_3, PROBE_3_SHA256)
    assert probe_id == "FOLD-RISKS-CHECKER-PROBE-3"
    assert len({row["id"] for row in rows}) == len(rows) == 60
    assert [row["label"] for row in rows].count("depiction") == 30
    subtypes = {s: [r["subtype"] for r in rows].count(s) for s in {r["subtype"] for r in rows}}
    assert subtypes == {
        "bare": 14, "clause": 4, "medium": 6, "reflection_story": 6,
        "separated_participle": 13, "replace": 8, "add_replace": 9,
    }  # fmt: skip
    assert len({row["lang"] for row in rows}) == 10
    # Nothing is copied from the earlier probes (a copied sentence would not be a new test).
    earlier = {
        r["segment"]
        for path in (PATH, PATH_2)
        for r in json.loads(path.read_text("utf-8"))["items"]
    }
    assert not earlier & {row["segment"] for row in rows}
    for row in rows:
        assert (row["label"] == "order") == ("expected_taken" in row)
        candidate = PROBE.build_candidate(row)
        spans = [(start, end) for start, end, _ in candidate.entities]
        assert len(set(spans)) == len(spans)
        assert all(end <= candidate.start or start >= candidate.end for start, end in spans)
        for index in row.get("expected_taken", ()):
            assert 0 <= index < len(candidate.entities)


PATH_4 = ROOT / "tests" / "fixtures" / "fold_risks_checker_probe_4.json"
PROBE_4_SHA256 = "e826c665a74e2e443a45bb00e00a73b7b2afd9670f91abe1d685baaa0f6bf579"


def test_the_fourth_probe_is_pinned_and_matches_its_pre_registered_shape() -> None:
    assert hashlib.sha256(PATH_4.read_bytes()).hexdigest() == PROBE_4_SHA256
    probe_id, rows = PROBE.load_probe_file(PATH_4, PROBE_4_SHA256)
    assert probe_id == "FOLD-RISKS-CHECKER-PROBE-4"
    assert len({row["id"] for row in rows}) == len(rows) == 60
    assert [row["label"] for row in rows].count("depiction") == 30
    subtypes = {s: [r["subtype"] for r in rows].count(s) for s in {r["subtype"] for r in rows}}
    assert subtypes == {
        "bare": 14, "clause": 6, "medium": 6, "reflection_story": 4,
        "separated_participle": 18, "replace": 8, "add_replace": 4,
    }  # fmt: skip
    languages = {row["lang"] for row in rows}
    assert len(languages) == 12 and {"ru", "de"} <= languages
    for lang in ("ru", "de"):  # the mandatory-comma languages appear on both sides
        assert {row["label"] for row in rows if row["lang"] == lang} == {"depiction", "order"}
    earlier = {
        r["segment"]
        for path in (PATH, PATH_2, PATH_3)
        for r in json.loads(path.read_text("utf-8"))["items"]
    }
    assert not earlier & {row["segment"] for row in rows}
    # The rule examples of V02 and V03 (child, toy, book, vase) appear in no English item.
    english = " ".join(row["segment"].lower() for row in rows if row["lang"] == "en")
    assert not any(word in english for word in ("child", " toy", "book", "vase"))
    for row in rows:
        assert (row["label"] == "order") == ("expected_taken" in row)
        candidate = PROBE.build_candidate(row)
        spans = [(start, end) for start, end, _ in candidate.entities]
        assert len(set(spans)) == len(spans)
        assert all(end <= candidate.start or start >= candidate.end for start, end in spans)
        for index in row.get("expected_taken", ()):
            assert 0 <= index < len(candidate.entities)


def test_select_items_keeps_the_file_order_and_refuses_unknown_ids() -> None:
    rows = items_2()
    assert [r["id"] for r in PROBE.select_items(rows, [], [])] == [r["id"] for r in rows]
    assert [r["id"] for r in PROBE.select_items(rows, ["O02", "D01"], [])] == ["D01", "O02"]
    rest = PROBE.select_items(rows, [], ["D01"])
    assert len(rest) == 59
    assert "D01" not in {r["id"] for r in rest}
    assert PROBE.select_items(rows, ["D01", "D02"], ["D02"]) == [rows[0]]
    for only, skip in ((["X99"], []), ([], ["X99"])):
        with pytest.raises(SystemExit, match="unknown probe item ids"):
            PROBE.select_items(rows, only, skip)


def test_the_probe_has_ten_depictions_ten_orders_and_five_or_more_languages() -> None:
    rows = items()
    assert len({row["id"] for row in rows}) == 20
    assert [row["label"] for row in rows].count("depiction") == 10
    assert [row["label"] for row in rows].count("order") == 10
    assert len({row["lang"] for row in rows}) >= 5
    subtypes = {s: [r["subtype"] for r in rows].count(s) for s in ("explicit", "bare", "order")}
    assert subtypes == {"explicit": 7, "bare": 3, "order": 10}
    for row in rows:
        assert (row["label"] == "order") == ("expected_taken" in row)
        assert (row["label"] == "order") == (row["subtype"] == "order")


def test_every_item_builds_a_candidate_whose_spans_read_back_from_the_sentence() -> None:
    for row in items():
        candidate = PROBE.build_candidate(row)
        assert candidate.segment_text[candidate.start : candidate.end] == row["excerpt"]
        assert [text for _, _, text in candidate.entities] == row["entities"]
        for start, end, text in candidate.entities:
            assert candidate.segment_text[start:end] == text
        spans = [(start, end) for start, end, _ in candidate.entities]
        assert len(set(spans)) == len(spans)
        for index in row.get("expected_taken", ()):
            assert 0 <= index < len(candidate.entities)


def test_the_checker_prompt_of_an_item_carries_the_sentence_the_excerpt_and_the_entities() -> None:
    from image_correction.fold_order_check import render_order_check

    row = items()[0]
    prompt = render_order_check([PROBE.build_candidate(row)])
    assert row["segment"] in prompt.user_text
    assert f'"excerpt":"{row["excerpt"]}"' in prompt.user_text
    for entity in row["entities"]:
        assert entity in prompt.user_text


def test_an_excerpt_that_is_missing_or_repeated_is_refused() -> None:
    base = {"id": "X", "segment": "Remove the hat. Remove it.", "entities": ["the hat"]}
    for excerpt in ("Delete", "Remove"):
        with pytest.raises(ValueError, match="exactly once"):
            PROBE.build_candidate({**base, "excerpt": excerpt})
    with pytest.raises(ValueError, match="not in the segment"):
        PROBE.build_candidate(
            {"id": "X", "segment": "Remove the hat.", "excerpt": "Remove", "entities": ["a cat"]}
        )


def test_taken_spans_map_back_to_entity_indexes() -> None:
    candidate = PROBE.build_candidate(items()[10])  # O01 "Remove the vase from the shelf."
    spans = [(entity[0], entity[1]) for entity in candidate.entities]
    assert PROBE.taken_indexes(candidate, (spans[1],)) == [1]
    assert PROBE.taken_indexes(candidate, ()) == []


def test_the_call_cap_allows_exactly_the_remaining_calls() -> None:
    assert PROBE.call_allowed(0, 20) is True
    assert PROBE.call_allowed(19, 20) is True
    assert PROBE.call_allowed(20, 20) is False
    assert PROBE.call_allowed(21, 20) is False


def test_taken_as_expected_compares_the_index_sets() -> None:
    assert PROBE.taken_as_expected([1, 0], [0, 1]) is True
    assert PROBE.taken_as_expected([0], [0, 1]) is False
    assert PROBE.taken_as_expected([0, 1], [0]) is False
    assert PROBE.taken_as_expected([], [0]) is False
    assert PROBE.taken_as_expected(None, [0]) is False


def test_the_confusion_matrix_counts_true_label_by_returned_role() -> None:
    def row(label: str, subtype: str, role: str | None, taken_ok: bool | None = None) -> Any:
        item: dict[str, Any] = {"label": label, "subtype": subtype, "role": role}
        if taken_ok is not None:
            item["taken_as_expected"] = taken_ok
        return item

    rows = [
        row("depiction", "explicit", "depiction"),
        row("depiction", "explicit", "order"),
        row("depiction", "bare", "unsure"),
        row("depiction", "bare", None),
        row("order", "order", "order", True),
        row("order", "order", "order", False),
        row("order", "order", "depiction", None),
    ]
    result = PROBE.confusion(rows)
    assert result["overall"] == {
        "order": {"order": 2, "depiction": 1},
        "depiction": {"depiction": 1, "order": 1, "unsure": 1, "none": 1},
    }
    assert result["by_subtype"]["explicit"]["depiction"] == {"depiction": 1, "order": 1}
    assert result["by_subtype"]["bare"]["depiction"] == {"unsure": 1, "none": 1}
    assert result["depiction_answered_depiction"] == 1
    assert result["depiction_answered_order"] == 1
    assert result["order_answered_order"] == 2
    assert result["order_taken_as_expected"] == 1


def test_the_probe_refuses_a_cap_below_the_item_count_and_a_path_outside_the_root(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root, elsewhere = tmp_path / "root", tmp_path / "elsewhere"
    root.mkdir()
    elsewhere.mkdir()
    (root / "probe.json").write_bytes(PATH.read_bytes())
    monkeypatch.chdir(elsewhere)

    def arguments(max_calls: int, out: str, revision: str = "FOLD_ORDER_CHECK_V02") -> list[str]:
        return [
            "--profile", "p.yaml", "--project-root", str(root), "--probe-file", "probe.json",
            "--route", "claude", "--probe-sha256", PROBE_SHA256, "--max-calls", str(max_calls),
            "--out", out, "--revision", revision,
        ]  # fmt: skip

    with pytest.raises(SystemExit, match="must cover one checker call"):
        PROBE.main(arguments(19, "o"))
    with pytest.raises(SystemExit, match="path argument refused"):
        PROBE.main(arguments(20, str(elsewhere / "o")))
    with pytest.raises(SystemExit) as stop:
        PROBE.main(arguments(0, "o"))
    assert stop.value.code == 2
    # An unknown revision stops before the profile is read (the profile does not exist here).
    with pytest.raises(SystemExit, match="--revision refused: unknown order check revision"):
        PROBE.main(arguments(20, "o", "FOLD_ORDER_CHECK_V04"))
    with pytest.raises(SystemExit, match="no probe item selected"):
        PROBE.main([*arguments(20, "o"), "--only-ids", "D01", "--skip-ids", "D01"])
    with pytest.raises(SystemExit) as missing:  # the revision is required, never defaulted
        PROBE.main(arguments(20, "o")[:-2])
    assert missing.value.code == 2


# --- route local (T-FOLD-ADOPT, decision 570): the L40S pre-step, labelled doubles, no model ---


def route_arguments(root: Path, *extra: str) -> list[str]:
    return [
        "--profile", "configs/p.yaml", "--project-root", str(root), "--probe-file", "probe.json",
        "--route", "claude", "--probe-sha256", PROBE_SHA256, "--max-calls", "3", "--out", "out",
        "--revision", "FOLD_ORDER_CHECK_V03", "--only-ids", "D01,D02,D03", *extra,
    ]  # fmt: skip


def test_the_ledger_is_never_an_argument_and_an_unknown_route_is_refused() -> None:
    common = [
        *("--profile", "p", "--project-root", ".", "--probe-file", "f", "--max-calls", "1"),
        *("--route", "claude", "--probe-sha256", "x", "--out", "o", "--revision", "r"),
    ]
    for ledger_flag in ("--claude-ledger", "--ledger"):  # the profile names the file (R1)
        with pytest.raises(SystemExit) as named:
            PROBE.main([*common, ledger_flag, "l.sqlite3"])
        assert named.value.code == 2
    with pytest.raises(SystemExit) as unknown:
        PROBE.main([*common, "--route", "gemini"])
    assert unknown.value.code == 2


@pytest.fixture
def local_root(tmp_path: Path) -> Path:
    import yaml

    from tests.support.tracked_configs import copy_tracked_tree

    profiles = load_profiles_script()
    root = tmp_path / "root"
    for name in ("configs", "prompts", "contracts"):
        copy_tracked_tree(ROOT, root, name)
    (root / "probe.json").write_bytes(PATH.read_bytes())
    (root / "configs/p.yaml").write_text(
        yaml.safe_dump(profiles.build_profile(ROOT, "qwen", 0), sort_keys=False), encoding="utf-8"
    )
    return root


def load_profiles_script() -> Any:
    path = ROOT / "scripts" / "r3_a0" / "fold_risks_profiles.py"
    sys.path.insert(0, str(path.parent))
    try:
        spec = importlib.util.spec_from_file_location("fold_risks_profiles_for_probe", path)
        assert spec is not None and spec.loader is not None
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
    finally:
        sys.path.remove(str(path.parent))
    return module


def test_route_claude_refuses_a_local_profile_and_route_local_a_claude_profile(
    local_root: Path,
) -> None:
    import yaml

    with pytest.raises(SystemExit, match="route claude needs the Claude primary planner"):
        PROBE.main(route_arguments(local_root))
    claude_profile = load_profiles_script().build_profile(ROOT, "haiku", 5)
    (local_root / "configs/p.yaml").write_text(
        yaml.safe_dump(claude_profile, sort_keys=False), encoding="utf-8"
    )
    with pytest.raises(SystemExit, match="route local needs a profile whose primary planner"):
        PROBE.main(route_arguments(local_root, "--route", "local"))


def test_route_local_asks_the_local_primary_and_makes_no_ledger_call(
    local_root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A labelled double stands in for the rental's 27B; the real runner and parser run."""

    from types import SimpleNamespace

    from image_correction import requirement_runtime
    from image_correction.requirement_planner import PlannerProviderCompletion

    class Primary:
        def __init__(self) -> None:
            self.calls: list[dict[str, Any]] = []

        async def check_order(self, **kwargs: Any) -> PlannerProviderCompletion:
            self.calls.append(kwargs)
            body = json.dumps({"verdicts": [{"candidate": 0, "role": "depiction", "taken": []}]})
            return PlannerProviderCompletion(
                provider_id="double",
                model_id="double",
                content=body,
                sha256=hashlib.sha256(body.encode()).hexdigest(),
            )

    primary, closed = Primary(), []

    async def aclose() -> None:
        closed.append(True)

    runtime = SimpleNamespace(planner=SimpleNamespace(_primary=primary), aclose=aclose)
    monkeypatch.setattr(
        requirement_runtime, "requirement_audit_runtime_from_settings", lambda resolved: runtime
    )
    recorder = PROBE.Recorder
    caps = []

    def configured_recorder(*args: Any, **kwargs: Any) -> Any:
        caps.append(kwargs["max_calls"])
        return recorder(*args, **kwargs)

    monkeypatch.setattr(PROBE, "Recorder", configured_recorder)
    code = PROBE.main(route_arguments(local_root, "--route", "local", "--max-calls", "23"))
    assert caps == [23]
    assert code == 0
    report = json.loads((local_root / "out" / "results.json").read_text(encoding="utf-8"))
    assert report["route"] == "local"
    assert report["stopped"] is None
    assert len(report["cases"]) == 3 == len(primary.calls)  # one checker call per selected item
    assert report["claude_calls_total"] == 0 and report["ledger_counts_before"] == {}
    assert all(call["allow_cloud"] is False for call in primary.calls)
    assert closed == [True]
    # Probe 1 has no registered gate; the run record names the fixture and writes no ledger sidecar.
    assert report["gate"] == {"status": "none_registered"}
    assert report["preregistration"]["sha256"] == PROBE_SHA256
    record = json.loads((local_root / "out" / "preregistration.json").read_text(encoding="utf-8"))
    assert record == report["preregistration"] and record["route"] == "local"
    assert not list(local_root.rglob("*.preregistration.jsonl"))


# --- the paid-call loop (review B-F1/F2, class R3): a labelled double, the real loop and ledger


def claude_runtime(root: Path, state: dict[str, Any], *, per_check: int, book: bool = True) -> Any:
    """A runtime double whose checker books ``per_check`` calls (a repair counts) into ``state``."""

    from types import SimpleNamespace

    from image_correction.requirement_planner import PlannerProviderCompletion

    ledger = root / "runs/claude-provider/call-ledger-fold-risks.sqlite3"

    class Primary:
        async def check_order(self, **kwargs: Any) -> PlannerProviderCompletion:
            # The fixture is on record before this first call (R4).
            assert (root / "out" / "preregistration.json").exists()
            assert Path(str(ledger) + ".preregistration.jsonl").exists()
            assert kwargs["allow_cloud"] is True
            state["calls"] += per_check
            state["made"] += 1
            if book:
                ledger.parent.mkdir(parents=True, exist_ok=True)
                ledger.write_bytes(b"x")
            body = json.dumps({"verdicts": [{"candidate": 0, "role": "depiction", "taken": []}]})
            return PlannerProviderCompletion(
                provider_id="double",
                model_id="double",
                content=body,
                sha256=hashlib.sha256(body.encode()).hexdigest(),
            )

    async def aclose() -> None:
        state["closed"] = True

    return SimpleNamespace(planner=SimpleNamespace(_primary=Primary()), aclose=aclose)


@pytest.fixture
def claude_root(local_root: Path) -> Path:
    import yaml

    claude_profile = load_profiles_script().build_profile(ROOT, "haiku", 5)
    (local_root / "configs/p.yaml").write_text(
        yaml.safe_dump(claude_profile, sort_keys=False), encoding="utf-8"
    )
    return local_root


def drive_claude(
    root: Path, monkeypatch: pytest.MonkeyPatch, *extra: str, per_check: int, book: bool = True
) -> tuple[dict[str, Any], dict[str, Any]]:
    from image_correction import requirement_runtime

    state: dict[str, Any] = {"calls": 0, "made": 0, "closed": False}
    runtime = claude_runtime(root, state, per_check=per_check, book=book)
    monkeypatch.setattr(
        requirement_runtime, "requirement_audit_runtime_from_settings", lambda resolved: runtime
    )
    monkeypatch.setattr(
        PROBE, "ledger_counts", lambda ledger, settings: {"planner/succeeded": state["calls"]}
    )
    assert PROBE.main(route_arguments(root, *extra)) == 0
    report = json.loads((root / "out" / "results.json").read_text(encoding="utf-8"))
    return report, state


def test_the_claude_loop_stops_before_a_call_the_cap_no_longer_allows(
    claude_root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Cap 3, two booked calls per check (a repair counts): the second check starts at 2 of 3
    # booked, the third is refused. Without the admission check all three items would run.
    report, state = drive_claude(claude_root, monkeypatch, per_check=2)
    assert state["made"] == 2 and len(report["cases"]) == 2
    assert report["stopped"] == "call cap reached"
    assert report["claude_calls_total"] == 4 and state["closed"] is True
    assert report["route"] == "claude"
    sidecar = Path(str(claude_root / "runs/claude-provider/call-ledger-fold-risks.sqlite3"))
    lines = Path(str(sidecar) + ".preregistration.jsonl").read_text(encoding="utf-8").splitlines()
    assert [json.loads(line)["sha256"] for line in lines] == [PROBE_SHA256]


def test_the_claude_loop_counts_one_booked_call_per_check_and_runs_every_item(
    claude_root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    report, state = drive_claude(claude_root, monkeypatch, per_check=1)
    assert state["made"] == 3 == len(report["cases"]) and report["stopped"] is None
    assert report["claude_calls_total"] == 3


def test_the_claude_loop_stops_when_the_profile_ledger_file_is_absent_after_a_call(
    claude_root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # An absent file reads as zero booked calls: the loop may not go on uncounted.
    report, state = drive_claude(claude_root, monkeypatch, per_check=1, book=False)
    assert state["made"] == 1 and len(report["cases"]) == 1
    assert report["stopped"] == "the profile's call ledger file is absent after a call"


def test_a_cap_above_the_profile_window_is_refused_before_any_call(
    claude_root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from image_correction import requirement_runtime

    def never(resolved: Any) -> Any:
        raise AssertionError("the runtime must not start")

    monkeypatch.setattr(requirement_runtime, "requirement_audit_runtime_from_settings", never)
    arguments = route_arguments(claude_root)
    arguments[arguments.index("--max-calls") + 1] = "6"  # the profile's window holds 5
    with pytest.raises(SystemExit, match="exceeds the profile's planner window of 5"):
        PROBE.main(arguments)
    assert not (claude_root / "out" / "preregistration.json").exists()


# --- the pre-registration list (class R4) and the gate (review B-F5/F6) ---


def test_a_fixture_outside_the_committed_list_is_refused_before_any_profile_is_read(
    tmp_path: Path,
) -> None:
    root = tmp_path / "root"
    root.mkdir()
    edited = PATH.read_bytes() + b" "
    (root / "probe.json").write_bytes(edited)
    sha = hashlib.sha256(edited).hexdigest()
    arguments = [
        *("--profile", "p.yaml", "--project-root", str(root), "--probe-file", "probe.json"),
        *("--route", "claude", "--probe-sha256", sha, "--max-calls", "20", "--out", "o"),
        *("--revision", "FOLD_ORDER_CHECK_V02"),
    ]
    with pytest.raises(SystemExit, match="not in the committed pre-registration list"):
        PROBE.main(arguments)
    assert not (root / "o").exists()


def test_every_listed_fixture_matches_its_file_and_names_its_set_id() -> None:
    entries = LIVE_SCRIPT.load_preregistration()
    assert len({entry["sha256"] for entry in entries}) == len(entries) == 5
    for entry in entries:
        path = ROOT / entry["file"]
        assert hashlib.sha256(path.read_bytes()).hexdigest() == entry["sha256"]
        assert json.loads(path.read_text(encoding="utf-8"))["set_id"] == entry["set_id"]
    probe_ids = {entry["set_id"] for entry in entries if "PROBE" in entry["set_id"]}
    assert probe_ids == set(PROBE.PROBE_IDS)


def test_a_listed_sha_under_another_set_id_is_refused() -> None:
    with pytest.raises(SystemExit, match="set id differs"):
        LIVE_SCRIPT.require_preregistered(PROBE_SHA256, "FOLD-RISKS-CHECKER-PROBE-2")


def test_probes_three_and_four_register_the_same_gate_and_probes_one_and_two_none() -> None:
    by_id = {entry["set_id"]: entry for entry in LIVE_SCRIPT.load_preregistration()}
    gate = {"max_depiction_answered_order": 1, "min_order_taken_as_expected": 27}
    assert by_id["FOLD-RISKS-CHECKER-PROBE-3"]["gate"] == gate
    assert by_id["FOLD-RISKS-CHECKER-PROBE-4"]["gate"] == gate
    assert by_id["FOLD-RISKS-CHECKER-PROBE-1"]["gate"] is None
    assert by_id["FOLD-RISKS-CHECKER-PROBE-2"]["gate"] is None


def test_the_only_prompt_shared_by_the_probe_fixtures_and_set_one_is_the_noted_copy() -> None:
    """Review B-F7: the overlap is known, one entry, and the list says so."""

    set_rows = json.loads((ROOT / "tests/fixtures/fold_risks_set_1.json").read_text("utf-8"))
    set_prompts = {row["prompt"] for row in set_rows["prompts"]}
    shared: list[str] = []
    for name in ("checker_probe_1", "checker_probe_2", "checker_probe_3", "checker_probe_4"):
        loaded = json.loads((ROOT / f"tests/fixtures/fold_risks_{name}.json").read_text("utf-8"))
        shared += [item["segment"] for item in loaded["items"] if item["segment"] in set_prompts]
    assert len(shared) == 1
    notes = [entry.get("note", "") for entry in LIVE_SCRIPT.load_preregistration()]
    assert any("D23" in note for note in notes)


GATE = {"max_depiction_answered_order": 1, "min_order_taken_as_expected": 27}


def matrix(answered_order: int, taken: int) -> dict[str, Any]:
    return {"depiction_answered_order": answered_order, "order_taken_as_expected": taken}


@pytest.mark.parametrize(
    ("answered", "taken", "run", "status"),
    [
        (1, 27, 60, "PASS"),
        (0, 30, 60, "PASS"),
        (2, 30, 60, "FAIL"),  # one depiction too many answered as an order
        (1, 26, 60, "FAIL"),  # one order too few taken as expected
        (0, 30, 59, "INCOMPLETE"),  # a run that left an item out cannot pass
    ],
)
def test_the_gate_applies_the_registered_rule_and_never_passes_an_incomplete_run(
    answered: int, taken: int, run: int, status: str
) -> None:
    result = PROBE.gate_result(GATE, matrix(answered, taken), items_run=run, items_total=60)
    assert result["status"] == status
    assert result["complete_run"] is (run == 60)
    assert result["depiction_answered_order"] == answered
    assert result["min_order_taken_as_expected"] == 27


def test_a_fixture_without_a_registered_gate_reports_none_registered() -> None:
    assert PROBE.gate_result(None, matrix(0, 30), items_run=60, items_total=60) == {
        "status": "none_registered"
    }


def test_a_row_that_is_not_an_order_reading_is_not_counted_as_taken_as_expected() -> None:
    rows = [
        {"label": "order", "subtype": "o", "role": "depiction", "taken_as_expected": True},
        {"label": "order", "subtype": "o", "role": "order", "taken_as_expected": True},
    ]
    assert PROBE.confusion(rows)["order_taken_as_expected"] == 1
