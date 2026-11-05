"""R-267: settings, id grammars, paid gate and labels of the R3 test UI (no server, no network).

Every configuration row has an override test and a refusal test; the id and path grammars carry
Hypothesis properties of their invariant; the paid gate and the label store are tried with the
attack classes of the pre-mortem (replay, expiry, wrong profile, overwrite, drift, traversal).
"""

from __future__ import annotations

import copy
import hashlib
import json
import threading
from pathlib import Path
from typing import Any

import pytest
import yaml
from hypothesis import given
from hypothesis import strategies as st

from image_correction.config import ConfigurationError
from image_correction.judging_report import report_digest
from image_correction.paths import ProjectPaths
from image_correction.test_ui.ids import (
    IdRefusedError,
    check_case_id,
    check_profile_id,
    check_run_id,
    contained_child,
)
from image_correction.test_ui.labels import LabelRefusedError, LabelStore
from image_correction.test_ui.paid_gate import (
    PaidGate,
    PaidGateRefusedError,
    WindowReading,
    WindowUnreadableError,
)
from image_correction.test_ui.settings import (
    RUN_ID,
    ProfileSettings,
    UiSettings,
    load_ui_settings,
)

ROOT = Path(__file__).resolve().parents[2]
EXAMPLE = "configs/evaluation/r3-test-ui.example.yaml"


def raw_settings() -> dict[str, Any]:
    return yaml.safe_load((ROOT / EXAMPLE).read_text("utf-8"))


def ui_settings(**updates: Any) -> UiSettings:
    return UiSettings.model_validate(raw_settings() | updates)


def profile_with(index: int = 0, **updates: Any) -> dict[str, Any]:
    return raw_settings()["profiles"][index] | updates


# --- settings ----------------------------------------------------------------------------


def test_the_committed_example_loads_with_the_8gb_profile_and_an_ungranted_haiku_entry() -> None:
    loaded = load_ui_settings(ProjectPaths(ROOT), EXAMPLE)
    assert [item.profile_id for item in loaded.profiles] == ["local-8gb", "haiku-primary-arm"]
    free, paid = loaded.profiles
    assert free.paid is None and set(free.flows) == {"generation", "edit", "generate_edit"}
    assert paid.paid is not None and paid.paid.window_decision is None
    assert loaded.profile("nope") is None


@pytest.mark.parametrize("field", sorted(UiSettings.model_fields))
def test_every_ui_setting_must_be_declared(field: str) -> None:
    values = raw_settings()
    del values[field]
    with pytest.raises(ValueError, match="declare every setting"):
        UiSettings.model_validate(values)


@pytest.mark.parametrize("field", sorted(ProfileSettings.model_fields))
def test_every_profile_setting_must_be_declared(field: str) -> None:
    values = profile_with()
    del values[field]
    with pytest.raises(ValueError, match="declare every setting"):
        ProfileSettings.model_validate(values)


def test_non_default_values_are_accepted() -> None:
    chosen = ui_settings(
        port=9100,
        allowed_hosts=["127.0.0.1:9100"],
        allowed_origins=["http://127.0.0.1:9100"],
        max_concurrent_runs=3,
        max_prompt_characters=10,
        max_upload_bytes=1_000,
        max_upload_pixels=2_000,
        max_note_characters=0,
        max_request_bytes=5_000,
        confirm_token_lifetime_seconds=5.5,
        shutdown_grace_seconds=0.0,
        runs_subdir="runs/other/ui",
    )
    assert (chosen.port, chosen.max_concurrent_runs, chosen.runs_subdir) == (
        9100,
        3,
        "runs/other/ui",
    )
    changed = ProfileSettings.model_validate(
        profile_with(flows=["edit"], images=3, seed=7, poll_interval_seconds=0.5)
    )
    assert (changed.flows, changed.images, changed.seed) == (("edit",), 3, 7)


@pytest.mark.parametrize(
    "updates",
    [
        {"bind_host": "0.0.0.0"},
        {"bind_host": "localhost"},
        {"bind_host": "::ffff:127.0.0.1"},
        {"bind_host": "10.0.0.5"},
        {"allowed_hosts": ["127.0.0.1:1"]},
        {"allowed_hosts": ["evil.example.test:8765"]},
        {"allowed_hosts": ["127.0.0.1:8765", "127.0.0.1:8765"]},
        {"allowed_hosts": []},
        {"allowed_origins": ["http://evil.example.test:8765"]},
        {"allowed_origins": ["https://127.0.0.1:8765"]},
        {"allowed_origins": []},
        {"max_concurrent_runs": 0},
        {"max_concurrent_runs": True},
        {"max_prompt_characters": 0},
        {"max_upload_bytes": 0},
        {"max_request_bytes": 0},
        {"confirm_token_lifetime_seconds": 0.0},
        {"confirm_token_lifetime_seconds": float("inf")},
        {"shutdown_grace_seconds": -1.0},
        {"port": 0},
        {"port": 70_000},
        {"runs_subdir": "data/test-ui"},
        {"runs_subdir": "runs/../x"},
        {"runs_subdir": "/runs/x"},
        {"runs_subdir": "runs/"},
        {"contract": "r3-test-ui/2"},
        {"profiles": []},
        {"unknown_setting": 1},
    ],
)
def test_an_unsafe_or_incomplete_ui_configuration_is_refused(updates: dict[str, Any]) -> None:
    with pytest.raises(ValueError):
        ui_settings(**updates)


def test_duplicate_profile_ids_are_refused() -> None:
    profiles = raw_settings()["profiles"]
    with pytest.raises(ValueError):
        ui_settings(profiles=[profiles[0], profiles[0]])


@pytest.mark.parametrize(
    "updates",
    [
        {"profile_id": "Upper"},
        {"profile_id": "-x"},
        {"flows": []},
        {"flows": ["edit", "edit"]},
        {"flows": ["export"]},
        {"run_deadline_seconds": 10.0, "job_deadline_seconds": 20.0},
        {"job_deadline_seconds": 0.0},
        {"poll_interval_seconds": 0.0},
        {"images": 0},
        {"seed": -1},
        {"aspect_ratio": "1:1", "size": "512x512"},
        {"generation_runtime_profile": "../x.yaml"},
        {"edit_runtime_profile": "configs/x.json"},
        {"edit_policy": {"allow_cloud": False}},
        {"paid": {"provider": "Claude", "window_decision": None, "calls_per_run": 1}},
        {"paid": {"provider": "claude", "window_decision": None, "calls_per_run": 0}},
        {"paid": {"provider": "claude", "window_decision": "bad id", "calls_per_run": 1}},
        {"paid": {"provider": "claude", "window_decision": None}},
    ],
)
def test_an_unsafe_profile_is_refused(updates: dict[str, Any]) -> None:
    with pytest.raises(ValueError):
        ProfileSettings.model_validate(profile_with() | updates)


def test_the_loader_refuses_unreadable_oversized_and_non_mapping_files(tmp_path: Path) -> None:
    paths = ProjectPaths(tmp_path)
    (tmp_path / "configs").mkdir()
    (tmp_path / "configs" / "list.yaml").write_text("- 1\n", encoding="utf-8")
    (tmp_path / "configs" / "dup.yaml").write_text("a: 1\na: 2\n", encoding="utf-8")
    (tmp_path / "configs" / "partial.yaml").write_text("contract: r3-test-ui/1\n", "utf-8")
    for name in ("list", "dup", "partial", "absent"):
        with pytest.raises(ConfigurationError):
            load_ui_settings(paths, f"configs/{name}.yaml")
    with pytest.raises(ConfigurationError):
        load_ui_settings(paths, "elsewhere/ui.yaml")


# --- ids and paths -----------------------------------------------------------------------


@given(st.text(max_size=80))
def test_a_run_id_is_accepted_only_if_it_matches_the_ascii_grammar(value: str) -> None:
    try:
        checked = check_run_id(value)
    except IdRefusedError:
        assert RUN_ID.fullmatch(value) is None or not value.isascii()
    else:
        assert checked == value and RUN_ID.fullmatch(value) and "." not in value
        assert "/" not in value and "\\" not in value and ".." not in value


@given(st.text(max_size=80))
def test_profile_and_case_ids_never_admit_a_separator_or_a_dot(value: str) -> None:
    for check in (check_profile_id, check_case_id):
        try:
            checked = check(value)
        except IdRefusedError:
            continue
        assert checked == value
        assert not set(checked) & set("/\\.:\x00 ")


@pytest.fixture(scope="module")
def shared_root(tmp_path_factory: pytest.TempPathFactory) -> Path:
    return tmp_path_factory.mktemp("contained")


@given(parts=st.lists(st.text(max_size=12), min_size=1, max_size=4))
def test_a_contained_child_never_leaves_its_root(shared_root: Path, parts: list[str]) -> None:
    try:
        child = contained_child(shared_root, *parts)
    except IdRefusedError:
        return
    assert child.resolve().is_relative_to(shared_root.resolve())
    assert child.parent.resolve().is_relative_to(shared_root.resolve())


@pytest.mark.parametrize("name", ["..", ".", "a/b", "a\\b", "", "C:x", "x\x00y", "a:b"])
def test_contained_child_refuses_traversal_spellings(tmp_path: Path, name: str) -> None:
    with pytest.raises(IdRefusedError):
        contained_child(tmp_path, name)


def test_contained_child_refuses_a_link_out_of_the_root(tmp_path: Path) -> None:
    outside = tmp_path / "outside"
    outside.mkdir()
    root = tmp_path / "root"
    root.mkdir()
    link = root / "link"
    try:
        link.symlink_to(outside, target_is_directory=True)
    except OSError:
        pytest.skip("symlinks are not available here")
    with pytest.raises(IdRefusedError):
        contained_child(root, "link", "x")


# --- paid gate ---------------------------------------------------------------------------


_GRANTED_READING = WindowReading(0, 60)


class Window:
    def __init__(self, reading: WindowReading | None = _GRANTED_READING) -> None:
        self.reading: WindowReading | Exception | None = reading

    def __call__(self, _paid: Any) -> WindowReading | None:
        if isinstance(self.reading, Exception):
            raise self.reading
        return self.reading


class Clock:
    def __init__(self) -> None:
        self.now = 1000.0

    def __call__(self) -> float:
        return self.now


def granted_profile(**paid: Any) -> ProfileSettings:
    base = {"provider": "claude", "window_decision": "ui-1", "calls_per_run": 60}
    return ProfileSettings.model_validate(profile_with(1, paid=base | paid))


def make_gate(window: Window, clock: Clock | None = None, lifetime: float = 120.0) -> PaidGate:
    return PaidGate(window, lifetime_seconds=lifetime, monotonic=clock or Clock())


def test_a_token_is_single_use_and_spends_the_allowance_until_released() -> None:
    window, profile = Window(), granted_profile()
    gate = make_gate(window)
    token, calls, lifetime = gate.issue(profile)
    assert (calls, lifetime) == (60, 120.0)
    gate.reserve(profile, token, "ui-1")
    assert gate.reserved_runs == 1
    with pytest.raises(PaidGateRefusedError) as replay:
        gate.reserve(profile, token, "ui-2")
    assert replay.value.code == "paid_token_invalid"
    # The reserved calls are held: nothing is left for a second run of the same window.
    with pytest.raises(PaidGateRefusedError) as low:
        gate.issue(profile)
    assert low.value.code == "paid_allowance_too_low"
    gate.release(profile.profile_id, "ui-1")
    assert gate.reserved_runs == 0
    gate.issue(profile)


@pytest.mark.parametrize(
    ("reading", "code"),
    [
        (None, "paid_window_not_granted"),
        (WindowUnreadableError(), "paid_ledger_unreadable"),
        (WindowReading(0, None), "paid_window_unbounded"),
        (WindowReading(10, 60), "paid_allowance_too_low"),
        (WindowReading(61, 60), "paid_allowance_too_low"),
        (WindowReading(-1, 60), "paid_ledger_unreadable"),
    ],
)
def test_an_unusable_window_refuses_with_one_fixed_code(reading: Any, code: str) -> None:
    with pytest.raises(PaidGateRefusedError) as caught:
        make_gate(Window(reading)).issue(granted_profile())
    assert caught.value.code == code


def test_the_shipped_haiku_entry_has_no_window_and_is_always_refused() -> None:
    shipped = load_ui_settings(ProjectPaths(ROOT), EXAMPLE).profiles[1]
    calls: list[Any] = []

    def reader(paid: Any) -> WindowReading:
        calls.append(paid)
        return WindowReading(0, 100)

    with pytest.raises(PaidGateRefusedError) as caught:
        PaidGate(reader, lifetime_seconds=5.0).issue(shipped)
    assert caught.value.code == "paid_window_not_granted"
    assert calls == []  # no decision, so the ledger is not even asked


def test_a_free_profile_never_gets_a_token() -> None:
    free = load_ui_settings(ProjectPaths(ROOT), EXAMPLE).profiles[0]
    with pytest.raises(PaidGateRefusedError) as caught:
        make_gate(Window()).issue(free)
    assert caught.value.code == "profile_not_paid"


def test_an_expired_foreign_or_unknown_token_is_refused() -> None:
    clock, window, profile = Clock(), Window(), granted_profile()
    gate = make_gate(window, clock, lifetime=10.0)
    token, _, _ = gate.issue(profile)
    clock.now += 10.0
    with pytest.raises(PaidGateRefusedError):
        gate.reserve(profile, token, "ui-1")
    token, _, _ = gate.issue(profile)
    other = granted_profile(calls_per_run=30)
    with pytest.raises(PaidGateRefusedError):
        gate.reserve(other, token, "ui-1")  # bound to the calls the token was issued for
    for bad in (None, "", 5, "not-a-token", b"x"):
        with pytest.raises(PaidGateRefusedError):
            gate.reserve(profile, bad, "ui-1")


def test_the_window_is_read_again_when_the_token_is_spent() -> None:
    window, profile = Window(), granted_profile()
    gate = make_gate(window)
    token, _, _ = gate.issue(profile)
    window.reading = WindowReading(55, 60)  # another consumer used the allowance meanwhile
    with pytest.raises(PaidGateRefusedError) as caught:
        gate.reserve(profile, token, "ui-1")
    assert caught.value.code == "paid_allowance_too_low"
    assert gate.reserved_runs == 0


def test_the_gate_needs_a_positive_lifetime() -> None:
    with pytest.raises(ValueError):
        PaidGate(Window(), lifetime_seconds=0.0)


# --- labels ------------------------------------------------------------------------------


def make_run(
    runs: Path, run_id: str = "ui-run-1", case_id: str = "case-1", body: str = "{}"
) -> Path:
    case = runs / run_id / case_id
    case.mkdir(parents=True)
    (case / "terminal.json").write_text(body, encoding="utf-8")
    return runs / run_id


@pytest.fixture
def store(tmp_path: Path) -> tuple[LabelStore, Path, Path]:
    runs, labels = tmp_path / "runs", tmp_path / "labels"
    runs.mkdir()
    labels.mkdir()
    return LabelStore(labels, runs, max_note_characters=40), runs, tmp_path / "exports"


def test_a_label_is_create_only_and_the_newest_wins(store: tuple[LabelStore, Path, Path]) -> None:
    labels, runs, _ = store
    make_run(runs)
    first = labels.add("ui-run-1", "case-1", verdict="pass", criteria={"T4": "pass"}, note="ok")
    second = labels.add("ui-run-1", "case-1", verdict="fail", criteria={}, note="changed my mind")
    assert (first, second) == (1, 2)
    latest = labels.latest("ui-run-1", "case-1")
    assert latest is not None and latest["verdict"] == "fail" and latest["ordinal"] == 2
    # The first file is untouched.
    first_file = next((labels._labels / "ui-run-1" / "case-1").glob("user-label.1.json"))
    assert json.loads(first_file.read_text("utf-8"))["verdict"] == "pass"


def test_concurrent_labels_get_distinct_ordinals(store: tuple[LabelStore, Path, Path]) -> None:
    labels, runs, _ = store
    make_run(runs)
    seen: list[int] = []

    def work() -> None:
        seen.append(labels.add("ui-run-1", "case-1", verdict="pass", criteria={}, note=""))

    threads = [threading.Thread(target=work) for _ in range(8)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert sorted(seen) == list(range(1, 9))


@pytest.mark.parametrize(
    "bad",
    [
        {"verdict": "maybe"},
        {"verdict": None},
        {"criteria": {"T9": "pass"}},
        {"criteria": {"T4": "great"}},
        {"criteria": []},
        {"note": "x" * 41},
        {"note": "nul\x00"},
        {"note": "bell\x07"},
        {"note": 5},
    ],
)
def test_an_invalid_label_is_refused_and_stores_nothing(
    store: tuple[LabelStore, Path, Path], bad: dict[str, Any]
) -> None:
    labels, runs, _ = store
    make_run(runs)
    fields: dict[str, Any] = {"verdict": "pass", "criteria": {}, "note": ""} | bad
    with pytest.raises(LabelRefusedError):
        labels.add("ui-run-1", "case-1", **fields)
    assert labels.latest("ui-run-1", "case-1") is None


@pytest.mark.parametrize(
    ("run_id", "case_id"),
    [("../x", "case-1"), ("ui-run-1", "../x"), ("ui-run-1", "a/b"), ("UI", "case-1"), ("", "c")],
)
def test_label_ids_cannot_traverse(
    store: tuple[LabelStore, Path, Path], run_id: str, case_id: str
) -> None:
    labels, runs, _ = store
    make_run(runs)
    with pytest.raises(IdRefusedError):
        labels.add(run_id, case_id, verdict="pass", criteria={}, note="")


def test_a_label_for_an_unknown_case_is_refused(store: tuple[LabelStore, Path, Path]) -> None:
    labels, runs, _ = store
    make_run(runs)
    with pytest.raises(LabelRefusedError) as caught:
        labels.add("ui-run-1", "case-2", verdict="pass", criteria={}, note="")
    assert caught.value.code == "label_case_unknown"


def test_the_export_binds_the_run_digest_and_is_create_only(
    store: tuple[LabelStore, Path, Path],
) -> None:
    labels, runs, exports = store
    run_dir = make_run(runs, body='{"a": 1}')
    labels.add("ui-run-1", "case-1", verdict="pass", criteria={"T7": "na"}, note="n")
    first = labels.export("ui-run-1", exports)
    second = labels.export("ui-run-1", exports)
    assert first != second and first.exists() and second.exists()
    document = json.loads(first.read_text("utf-8"))
    assert document["schema"] == "judging-user-verdicts/1"
    assert document["run_id"] == "ui-run-1"
    assert document["report_digest"] == report_digest(run_dir)
    assert document["verdicts"] == [
        {"case_id": "case-1", "verdict": "pass", "criteria": {"T7": "na"}, "note": "n"}
    ]


def test_an_export_refuses_a_label_whose_evidence_changed(
    store: tuple[LabelStore, Path, Path],
) -> None:
    labels, runs, exports = store
    run_dir = make_run(runs, body='{"a": 1}')
    labels.add("ui-run-1", "case-1", verdict="pass", criteria={}, note="")
    (run_dir / "case-1" / "terminal.json").write_text('{"a": 2}', encoding="utf-8")
    with pytest.raises(LabelRefusedError) as caught:
        labels.export("ui-run-1", exports)
    assert caught.value.code == "label_evidence_changed"
    assert not exports.exists() or not list(exports.iterdir())


def test_an_export_without_labels_or_without_a_run_is_refused(
    store: tuple[LabelStore, Path, Path],
) -> None:
    labels, runs, exports = store
    make_run(runs)
    for run_id in ("ui-run-1", "ui-run-9"):
        with pytest.raises(LabelRefusedError):
            labels.export(run_id, exports)


def test_the_note_limit_is_a_setting() -> None:
    with pytest.raises(ValueError):
        LabelStore(Path("a"), Path("b"), max_note_characters=-1)


def test_report_digest_is_the_digest_build_report_binds(tmp_path: Path) -> None:
    run_dir = make_run(tmp_path, body="{}")
    other = copy.copy(run_dir)
    digest = report_digest(other)
    assert len(digest) == 64
    (run_dir / "case-1" / "terminal.json").write_text('{"x":1}', encoding="utf-8")
    assert report_digest(run_dir) != digest
    expected_row = [["case-1", hashlib.sha256(b'{"x":1}').hexdigest()]]
    text = json.dumps(expected_row, separators=(",", ":"), ensure_ascii=True)
    assert report_digest(run_dir) == hashlib.sha256(text.encode("ascii")).hexdigest()
