"""CPU contract for host mailbox traffic during a synthetic Antigravity turn."""

from __future__ import annotations

import contextlib
import copy
import json
import sys
from importlib import import_module
from pathlib import Path, PurePosixPath, PureWindowsPath
from typing import Any

import agy_guard
import pytest
from conftest import make_link
from hypothesis import given
from hypothesis import strategies as st
from test_agy_turn_check import tc
from test_agy_turn_check import tree as tree
from test_cli_worker_agy import agy_world as agy_world

agy = import_module("agy_backend")
TOOLS = Path(__file__).resolve().parents[1]
LEGACY_INBOX = ".tmp/pm-state/inbox"


@pytest.fixture
def pinned_tree(tree: Any) -> Any:
    profile = json.loads((TOOLS / "agy_profiles.json").read_bytes())
    tree.td.update(profile["runtime"]["turn_check"])
    return tree


def test_supervisor_poll_keeps_turn_pins_clean(
    pinned_tree: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    tree = pinned_tree
    events = agy.module("supervisor_events")
    state = tree.root / ".tmp/pm-state"
    monkeypatch.setattr(events, "STATE", state)
    registry = state / "cli-workers.json"
    worker = {"status": "busy", "session_id": "other-session", "turns": 1}
    registry.write_text(json.dumps({"other": worker}), encoding="utf-8")
    assert events.main(["poll"]) == 0
    before = tree.snap()

    worker.update(status="idle", turns=2)
    registry.write_text(json.dumps({"other": worker}), encoding="utf-8")
    assert events.main(["poll"]) == 0
    queued = list(state.glob(f"**/{events.PM_EVENTS_NAME}"))
    assert len(queued) == 1 and "turn done: other" in queued[0].read_text(encoding="utf-8")
    assert tc.diff_snapshots(before, tree.snap(), readonly_paths=None) == []


@pytest.fixture
def mailbox_consumers(
    pinned_tree: Any, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> tuple[Any, Any, Any, Path]:
    import ctx_nudge

    worker = agy.module("cli_worker")
    events = agy.module("supervisor_events")
    memory = agy.module("memory_hooks_config")
    state = pinned_tree.root / ".tmp/pm-state"
    profile = tmp_path / "memory.json"
    monkeypatch.setattr(memory, "CONFIG_PATH", profile)
    monkeypatch.setenv("AGENT_WORKFLOW_STATE_DIR", str(state))
    monkeypatch.setattr(events, "STATE", state)
    monkeypatch.setattr(ctx_nudge, "STATE_DIR", state)
    monkeypatch.setattr(ctx_nudge, "DEFAULT_STATE", state / "ctx-nudge")
    monkeypatch.delenv(ctx_nudge.WORKER_ENV_FLAG, raising=False)
    monkeypatch.setattr(ctx_nudge, "settings", memory.load)
    monkeypatch.setattr(ctx_nudge, "read_event", lambda: '{"session_id":"other-session"}')
    monkeypatch.setattr(worker, "RegistryLock", contextlib.nullcontext)
    monkeypatch.setattr(
        worker,
        "load",
        lambda: {
            "other": {
                "status": "busy",
                "session_id": "other-session",
                "hooks": {"loop_window": 1},
            }
        },
    )
    return worker, events, ctx_nudge, profile


@pytest.mark.parametrize("queue", ["queue-live", "queue-overridden"])
def test_live_mailbox_queue_routes_all_consumers_without_changing_pins(
    queue: str,
    pinned_tree: Any,
    mailbox_consumers: tuple[Any, Any, Any, Path],
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    worker, events, hook, profile = mailbox_consumers
    config = json.loads((TOOLS / "memory_hooks.json").read_bytes())
    if queue != "queue-live":
        config["mailbox_queue"] = queue
    profile.write_text(json.dumps(config), encoding="utf-8")
    state = pinned_tree.root / ".tmp/pm-state"
    inbox = state / "mailboxes" / queue
    legacy = pinned_tree.root / LEGACY_INBOX
    legacy.mkdir()
    (legacy / "other-session.md").write_text("legacy worker message", encoding="utf-8")
    (legacy / events.PM_EVENTS_NAME).write_text("legacy PM event", encoding="utf-8")
    registry = state / "cli-workers.json"
    registry.write_text(
        '{"other":{"status":"busy","session_id":"other-session"}}', encoding="utf-8"
    )
    assert events.main(["poll", "--config", str(profile)]) == 0
    before = pinned_tree.snap()

    registry.write_text(
        '{"other":{"status":"idle","session_id":"other-session","turns":1}}', encoding="utf-8"
    )
    assert events.main(["poll", "--config", str(profile)]) == 0
    assert worker.notify("other", "new worker message") == 0
    assert (inbox / events.PM_EVENTS_NAME).is_file()
    assert (inbox / "other-session.md").is_file()
    assert tc.diff_snapshots(before, pinned_tree.snap(), readonly_paths=None) == []

    capsys.readouterr()
    for role, expected, pending in (
        ("worker", "new worker message", inbox / "other-session.md"),
        ("pm", "turn done: other", inbox / events.PM_EVENTS_NAME),
    ):
        monkeypatch.setattr(sys, "argv", ["ctx_nudge", "--role", role])
        assert hook.main() == 0
        assert expected in capsys.readouterr().out
        assert not pending.exists()
        assert hook.main() == 0
        assert expected not in capsys.readouterr().out
    assert tc.diff_snapshots(before, pinned_tree.snap(), readonly_paths=None) == []


@pytest.mark.parametrize("invalid", [None, "inbox", "queue-../other", "queue-a\\b", "QUEUE-A", 1])
def test_live_mailbox_refuses_missing_or_invalid_settings(
    invalid: object,
    mailbox_consumers: tuple[Any, Any, Any, Path],
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    worker, events, hook, profile = mailbox_consumers
    config = json.loads((TOOLS / "memory_hooks.json").read_bytes())
    if invalid is None:
        del config["mailbox_queue"]
    else:
        config["mailbox_queue"] = invalid
    profile.write_text(json.dumps(config), encoding="utf-8")
    assert events.main(["poll", "--config", str(profile)]) == 2
    assert "not configured: mailbox_queue" in capsys.readouterr().err
    with pytest.raises(SystemExit, match="not configured: mailbox_queue"):
        worker.notify("other", "reject")
    monkeypatch.setattr(sys, "argv", ["ctx_nudge"])
    assert hook.main() == 0
    assert "not configured: mailbox_queue" in capsys.readouterr().out
    assert not (events.STATE / "mailboxes").exists()


@pytest.mark.parametrize("consumer", ["notify", "supervisor", "hook"])
@pytest.mark.parametrize("link_at", ["mailboxes", "queue-live"])
def test_linked_live_mailbox_is_refused_without_writing(
    consumer: str,
    link_at: str,
    tmp_path: Path,
    mailbox_consumers: tuple[Any, Any, Any, Path],
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    worker, events, hook, profile = mailbox_consumers
    profile.write_bytes((TOOLS / "memory_hooks.json").read_bytes())
    inbox = events.STATE / "mailboxes" / "queue-live"
    link = inbox.parent if link_at == "mailboxes" else inbox
    link.parent.mkdir(parents=True, exist_ok=True)
    target = tmp_path / "outside-mailboxes"
    target.mkdir()
    if not make_link(link, target, record=True):
        pytest.skip("OS refused fixture directory link creation")

    if consumer == "hook":
        monkeypatch.setattr(sys, "argv", ["ctx_nudge", "--role", "pm"])
        assert hook.main() == 0
        assert "linked shared-file path refused" in capsys.readouterr().out
    else:
        with pytest.raises(OSError, match="linked shared-file path refused"):
            if consumer == "notify":
                worker.notify("other", "refused")
            else:
                events.append_events(inbox, ["- refused"], 100)
    assert not list(target.iterdir()), f"{consumer} must leave the link target empty"


@pytest.mark.parametrize("name", ["pm.events.md", "other-session.md"])
@pytest.mark.parametrize("operation", ["inject", "append", "replace", "remove", "claim"])
def test_foreign_inbox_write_fails_turn(pinned_tree: Any, name: str, operation: str) -> None:
    legacy = pinned_tree.root / LEGACY_INBOX
    legacy.mkdir()
    pending = legacy / name
    if operation != "inject":
        pending.write_bytes(b"original message\n")
    before = pinned_tree.snap()
    if operation == "inject":
        pending.write_bytes(b"forged message\n")
    elif operation == "append":
        with pending.open("ab") as handle:
            handle.write(b"forged append\n")
    elif operation == "replace":
        pending.write_bytes(b"replaced message\n")
    elif operation == "remove":
        pending.unlink()
    else:
        pending.rename(pending.with_suffix(".claimed"))
    reasons = tc.diff_snapshots(before, pinned_tree.snap(), readonly_paths=None)
    assert any(f"pin:{LEGACY_INBOX}/{name}" in reason for reason in reasons)


@given(st.one_of(st.from_regex(r"queue-[a-z0-9_-]{1,32}", fullmatch=True), st.text(max_size=80)))
def test_mailbox_name_stays_in_reserved_subtree(name: str) -> None:
    memory = agy.module("memory_hooks_config")
    try:
        queue = memory.SPEC["mailbox_queue"](name)
    except ValueError:
        return
    for path_type in (PurePosixPath, PureWindowsPath):
        path = path_type(queue)
        assert path.name == queue and path.parent == path_type(".")
    assert name.isascii() and name.startswith("queue-")


def test_live_mailboxes_have_no_agy_write_grant(agy_world: Any) -> None:
    world = agy_world
    base = world.root / ".tmp/pm-state/mailboxes"
    assert all(not base.is_relative_to(grant) for grant in agy.write_grants(world.ax))
    permissions = agy.module("agy_hooks").settings(world.ax)["permissions"]
    assert f"write_file({base.as_posix()})" in permissions["deny"]
    for name in ("pm.events.md", "other-session.md", "other-session.md.mutex"):
        with pytest.raises(ValueError):
            agy_guard.path_target(str(base / "queue-live" / name), world.ax, True)


def test_live_mailbox_shared_write_grant_is_refused(agy_world: Any) -> None:
    world = agy_world
    config = copy.deepcopy(world.cfg)
    config["runtime"]["shared_write_paths"].append(".tmp/PM-State/Mailboxes/queue-other")
    world.config.write_text(json.dumps(config), encoding="utf-8")
    with pytest.raises(ValueError, match=r"read_only_paths.*shared_write_paths"):
        agy.load_config(world.config, root=world.root)
