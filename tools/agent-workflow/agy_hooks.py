"""Host-owned Agy PreToolUse declaration and exact permission grants."""

from __future__ import annotations

import contextlib
import hashlib
import importlib.util
import json
import os
import shlex
import sys
import uuid
from pathlib import Path
from typing import Any


def backend() -> Any:
    if "agy_backend" not in sys.modules:
        spec = importlib.util.spec_from_file_location(
            "agy_backend", Path(__file__).with_name("agy_backend.py")
        )
        if spec is None or spec.loader is None:
            raise ValueError("missing Agy backend")
        module = importlib.util.module_from_spec(spec)
        sys.modules["agy_backend"] = module
        spec.loader.exec_module(module)
    return sys.modules["agy_backend"]


def settings(ax: dict[str, Any]) -> dict[str, Any]:
    b = backend()
    b.validate_binding(ax)
    root, cwd = Path(ax["root"]), Path(ax["cwd"])
    rt = ax["config"]["runtime"]
    container = b.contained(root, rt["acl"]["worktrees_dir"])
    siblings = [entry for entry in container.iterdir() if entry.is_dir() and entry.resolve() != cwd]
    grants = [Path(ax["scratch"]), *map(Path, ax["shared"]), *map(Path, ax["reports"])]
    if ax["settings"]["access"] == "write":
        grants.append(cwd)
    allow = [f"read_file({p.as_posix()})" for p in (root, cwd)]
    allow += [f"write_file({p.as_posix()})" for p in grants]
    deny = [f"write_file({p.as_posix()})" for p in siblings]
    for path in rt["external_deny_paths"]:
        deny += [f"{action}({Path(path).as_posix()})" for action in ("read_file", "write_file")]
    read_denies = {".secrets", ".claude", ".codex", ".gemini"}
    for base in (root, cwd, *siblings):
        for rel in sorted(read_denies | set(rt["extra_deny_paths"])):
            for action in ("read_file", "write_file"):
                deny.append(f"{action}({(base / rel).as_posix()})")
        # A read-only path stays readable (a tool the worker runs reads it); only writes are denied.
        for rel in rt["read_only_paths"]:
            deny.append(f"write_file({(base / rel).as_posix()})")
        for rel in (".git", ".agents"):
            deny.append(f"write_file({(base / rel).as_posix()})")
    for p in (
        root / "tools/agent-workflow",
        b.contained(root, rt["venv_dir"]),
        root / ".venv",
        Path(ax["config_path"]),
        b.contained(root, rt["qualification_file"]),
        b.contained(root, rt["hooks"]["policy_dir"]),
        b.contained(root, rt["acl"]["lease_dir"]),
        b.contained(root, rt["hooks"]["guard_config"]),
    ):
        deny.append(f"write_file({p.as_posix()})")
    return {
        "enableTerminalSandbox": True,
        "toolPermission": "proceed-in-sandbox",
        "allowNonWorkspaceAccess": False,
        "permissions": {"allow": allow, "ask": [], "deny": list(dict.fromkeys(deny))},
    }


def settings_text(ax: dict[str, Any]) -> str:
    return json.dumps(settings(ax), separators=(",", ":"))


def settings_path(policy_file: Path) -> Path:
    """The per-turn session settings file lives beside the launch policy."""
    return policy_file.with_suffix(".settings.json")


# Process-local record of the bytes `write_settings` wrote, keyed by normalized path. The launch
# checks the file against this record, never against a recomputation (the sibling-worktree list
# moves under it).
WRITTEN: dict[str, str] = {}


def written_key(path: Path) -> str:
    return os.path.normcase(str(path))


def write_settings(ax: dict[str, Any], path: Path) -> str:
    """Create the settings file exclusively and record the sha256 of exactly the bytes written."""
    backend().module("worktree_acl").no_links(path)
    data = settings_text(ax).encode("utf8")
    with path.open("xb") as handle:
        handle.write(data)
    WRITTEN[written_key(path)] = hashlib.sha256(data).hexdigest()
    return WRITTEN[written_key(path)]


def verify_settings_file(ax: dict[str, Any], path: Path) -> str:
    """Refuse a settings file outside this launch's policy directory, not written by
    `write_settings`, linked, or whose bytes differ from the recorded sha256; returns that
    sha256."""
    b = backend()
    root, hooks = Path(ax["root"]), ax["config"]["runtime"]["hooks"]
    if path.resolve().parent != b.contained(root, hooks["policy_dir"]):
        raise ValueError("agy settings file is outside this launch's policy directory")
    b.module("worktree_acl").no_links(path)
    if not path.is_file() or path.stat().st_nlink != 1:
        raise ValueError("agy settings file missing or linked")
    expected = WRITTEN.get(written_key(path))
    if expected is None:
        raise ValueError("agy settings file was not written by this host")
    if hashlib.sha256(path.read_bytes()).hexdigest() != expected:
        raise ValueError("agy settings file changed after the host wrote it")
    return expected


def discard_settings(path: Path) -> None:
    """Delete the per-turn settings file once its turn is over (the post-turn pin has been read)."""
    WRITTEN.pop(written_key(path), None)
    path.unlink(missing_ok=True)


# Process-local sha256 of the `.agents/hooks.json` bytes `prepare` wrote, keyed like WRITTEN.
HOOKS_WRITTEN: dict[str, str] = {}


def discard_workspace_hooks(cwd: Path, policy_file: Path) -> bool:
    """Remove the workspace hooks file this launch wrote once its turn is over, so a finished
    turn leaves no untracked `.agents/hooks.json` (the next launch writes it again). Only the
    exact bytes `prepare` recorded are removed; a changed, linked or unrecorded file is
    refused and left for the PM. An emptied `.agents` folder is removed too; a non-empty one
    is kept."""
    expected = HOOKS_WRITTEN.pop(written_key(policy_file), None)
    target = cwd / ".agents/hooks.json"
    backend().module("worktree_acl").no_links(target)
    if not target.exists():
        return False
    if expected is None:
        raise ValueError("workspace hooks file was not written by this launch; left in place")
    if target.stat().st_nlink != 1 or hashlib.sha256(target.read_bytes()).hexdigest() != expected:
        raise ValueError("workspace hooks file changed after the host wrote it; left in place")
    target.unlink()
    with contextlib.suppress(OSError):  # a non-empty (tracked `.agents`) folder stays
        target.parent.rmdir()
    return True


def prepare(worker: dict[str, Any]) -> Path:
    b = backend()
    ax = b.require_worker(worker, launch=True)
    root, cwd = Path(ax["root"]), Path(ax["cwd"])
    # Running a worktree's copy would let its worker modify the executing guard.
    if (root / ".git").is_file() or Path(__file__).resolve().is_relative_to(cwd):
        raise ValueError("launch Agy only from the canonical root checkout")
    hooks = ax["config"]["runtime"]["hooks"]
    directory: Path = b.contained(root, hooks["policy_dir"])
    directory.mkdir(parents=True, exist_ok=True)
    policy_file = directory / (uuid.uuid4().hex + ".json")
    body = {
        "schema": "agy-hook-policy/1",
        "launch": policy_file.stem,
        "binding": ax,
        "guard_sha256": b.guard_digest(ax["config"], root),
    }
    _, python = b.module("codex_backend").venv_layout(
        b.contained(root, ax["config"]["runtime"]["venv_dir"])
    )
    matcher = b.current_build(ax["config"]["runtime"], {"probed", "probe"})["matcher"]

    def hook_command(event: str) -> str:
        argv = [
            str(python),
            "-B",
            "-I",
            str(Path(__file__).parent / "hooks/agy_guard.py"),
            "--policy",
            str(policy_file),
            "--deny-exit",
            str(hooks["deny_exit_code"]),
            "--event",
            event,
        ]
        if os.name == "nt" and any(any(c in part for c in ' \t"&|<>^%') for part in argv):
            raise ValueError("unmeasured Windows hook command quoting refused")
        return " ".join(argv) if os.name == "nt" else shlex.join(argv)

    def entry(event: str) -> list[dict[str, Any]]:
        return [
            {
                "matcher": matcher,
                "hooks": [
                    {
                        "type": "command",
                        "command": hook_command(event),
                        "timeout": hooks["timeout_seconds"],
                    }
                ],
            }
        ]

    table = {"PreToolUse": entry("pre"), "PostToolUse": entry("post")}
    # The host creates the receipts folder; a hook never creates it, so a missing folder is itself evidence.
    receipts = policy_file.with_suffix(".receipts")
    b.module("worktree_acl").no_links(receipts)
    receipts.mkdir(exist_ok=True)
    # The deny list grows with every sibling worktree and no longer fits a command line, so the
    # JSON is a file next to the policy (exclusive create, no links). Launch checks it against the
    # recorded sha256, the snapshot pins it, and the turn teardown deletes it.
    write_settings(ax, settings_path(policy_file))
    hook_path = cwd / ".agents/hooks.json"
    b.module("worktree_acl").no_links(hook_path)
    if hook_path.exists():
        existing = b.read_json(hook_path, hooks["max_input_bytes"], hooks["max_depth"])
        if not isinstance(existing, dict) or set(existing) - {hooks["hook_name"]}:
            raise ValueError("conflicting workspace hooks refused; PM must reconcile them")
    hook_path.parent.mkdir(parents=True, exist_ok=True)
    hook_path.write_text(json.dumps({hooks["hook_name"]: table}), encoding="utf8", newline="\n")
    body["workspace_hooks_sha256"] = hashlib.sha256(hook_path.read_bytes()).hexdigest()
    HOOKS_WRITTEN[written_key(policy_file)] = body["workspace_hooks_sha256"]
    policy_file.write_text(json.dumps(body, allow_nan=False), encoding="utf8", newline="\n")
    return policy_file


def verify_declaration(ax: dict[str, Any], policy: dict[str, Any]) -> None:
    b = backend()
    target = Path(ax["cwd"]) / ".agents/hooks.json"
    b.module("worktree_acl").no_links(target)
    if not target.is_file() or target.stat().st_nlink != 1:
        raise ValueError("workspace hooks missing or linked")
    if hashlib.sha256(target.read_bytes()).hexdigest() != policy["workspace_hooks_sha256"]:
        raise ValueError("workspace hooks changed during turn")
