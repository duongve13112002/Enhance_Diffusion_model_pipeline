"""Decision 715 gate tests for test_slot.py (monkeypatched memory readers: test doubles, not live memory)."""

from __future__ import annotations

import importlib.util
import json
import os
import sys
from pathlib import Path
from types import ModuleType

import pytest

TOOLS = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(TOOLS))
import shared_file as shared  # noqa: E402

GIB = 1024**3
GRACE_SECONDS = 30


def _load() -> ModuleType:
    spec = importlib.util.spec_from_file_location("test_slot_under_test", TOOLS / "test_slot.py")
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture
def slot(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> ModuleType:
    module = _load()
    slots = tmp_path / "slots"
    slots.mkdir()
    (slots / "max").write_text("2", encoding="ascii")
    monkeypatch.setattr(module, "_limit", lambda: 2)
    config = tmp_path / "test_slot.json"
    config.write_text(json.dumps({"extra_slot_min_free_gib": 12}), encoding="utf-8")
    monkeypatch.setattr(module, "SLOTS", slots)
    monkeypatch.setattr(module, "CONFIG", config)
    monkeypatch.setattr(module, "_read_memory", lambda: (20 * GIB, 20 * GIB))
    monkeypatch.setattr(module, "_ANNOUNCED_REASONS", set())
    return module


def test_tracked_config_has_positive_threshold() -> None:
    data = json.loads((TOOLS / "test_slot.json").read_text(encoding="utf-8"))
    assert data["extra_slot_min_free_gib"] > 0


def test_memory_above_threshold_admits_slot_one(slot: ModuleType) -> None:
    assert slot._extra_slot_block() is None
    (slot.SLOTS / "slot-0.lock").write_text(f"{os.getpid()} x\n", encoding="ascii")
    got = slot._acquire(shared.lock_timing(), GRACE_SECONDS)
    assert got.path.name == "slot-1.lock"


@pytest.mark.parametrize("phys,commit", [(11 * GIB, 50 * GIB), (50 * GIB, 11 * GIB)])
def test_memory_below_threshold_refuses_slot_one(
    slot: ModuleType, monkeypatch: pytest.MonkeyPatch, phys: int, commit: int
) -> None:
    monkeypatch.setattr(slot, "_read_memory", lambda: (phys, commit))
    block = slot._extra_slot_block()
    assert block is not None and "12 GiB" in block
    (slot.SLOTS / "slot-0.lock").write_text(f"{os.getpid()} x\n", encoding="ascii")

    class WaitedError(Exception):
        pass

    def stop(_seconds: float) -> None:
        raise WaitedError

    monkeypatch.setattr(slot.time, "sleep", stop)
    with pytest.raises(WaitedError):
        slot._acquire(
            shared.lock_timing(), GRACE_SECONDS
        )  # slot 0 busy and memory low: must wait, not take slot 1
    assert not (slot.SLOTS / "slot-1.lock").exists()


def test_free_slot_zero_is_taken_when_memory_low(
    slot: ModuleType, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(slot, "_read_memory", lambda: (1 * GIB, 1 * GIB))
    assert slot._acquire(shared.lock_timing(), GRACE_SECONDS).path.name == "slot-0.lock"


@pytest.mark.parametrize(
    "content",
    [
        None,
        "not json",
        "{}",
        '{"extra_slot_min_free_gib": 0}',
        '{"extra_slot_min_free_gib": -3}',
        '{"extra_slot_min_free_gib": "12"}',
        '{"extra_slot_min_free_gib": true}',
        '{"extra_slot_min_free_gib": null}',
    ],
)
def test_bad_config_means_slot_zero_only(
    slot: ModuleType, content: str | None, capsys: pytest.CaptureFixture[str]
) -> None:
    if content is None:
        slot.CONFIG.unlink()
    else:
        slot.CONFIG.write_text(content, encoding="utf-8")
    assert slot._threshold_gib() is None
    assert slot._extra_slot_block() is not None
    slot._threshold_gib()
    assert capsys.readouterr().out.count("test_slot:") == 1  # reason printed once


def test_memory_read_failure_means_slot_zero_only(
    slot: ModuleType, monkeypatch: pytest.MonkeyPatch
) -> None:
    def boom() -> tuple[int, int]:
        raise OSError("no memory info")

    monkeypatch.setattr(slot, "_read_memory", boom)
    block = slot._extra_slot_block()
    assert block is not None and "memory read failed" in block


def test_stale_slot_one_lock_is_reclaimed(
    slot: ModuleType, monkeypatch: pytest.MonkeyPatch
) -> None:
    (slot.SLOTS / "slot-0.lock").write_text(f"{os.getpid()} x\n", encoding="ascii")
    (slot.SLOTS / "slot-1.lock").write_text("999999 x\n", encoding="ascii")
    monkeypatch.setattr(slot, "_alive", lambda pid: pid == os.getpid())
    got = slot._acquire(shared.lock_timing(), GRACE_SECONDS)
    assert got.path.name == "slot-1.lock"  # slot 0 is live, slot 1 was stale and is reclaimed
    assert slot._inspect(got.path)[2] == os.getpid()


def test_waiting_message_names_the_reason_once_per_change(
    slot: ModuleType, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    (slot.SLOTS / "slot-0.lock").write_text(f"{os.getpid()} x\n", encoding="ascii")
    readings = iter([(1 * GIB, 50 * GIB), (1 * GIB, 50 * GIB), (20 * GIB, 20 * GIB)])
    monkeypatch.setattr(slot, "_read_memory", lambda: next(readings))
    monkeypatch.setattr(slot.time, "sleep", lambda _seconds: None)
    got = slot._acquire(shared.lock_timing(), GRACE_SECONDS)
    assert got.path.name == "slot-1.lock"
    lines = [x for x in capsys.readouterr().out.splitlines() if x.startswith("test_slot:")]
    assert len(lines) == 1 and "need both >= 12 GiB" in lines[0] and "ceiling 2" in lines[0]


def test_ceiling_one_never_reads_memory(slot: ModuleType, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(slot, "_limit", lambda: 1)
    monkeypatch.setattr(slot, "_read_memory", lambda: pytest.fail("memory read with ceiling 1"))
    assert slot._acquire(shared.lock_timing(), GRACE_SECONDS).path.name == "slot-0.lock"
