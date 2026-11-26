"""Host-owned Agy PreToolUse declaration and exact permission grants."""

from __future__ import annotations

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
    hook_path = cwd / ".agents/hooks.json"
    b.module("worktree_acl").no_links(hook_path)
    if hook_path.exists():
        existing = b.read_json(hook_path, hooks["max_input_bytes"], hooks["max_depth"])
        if not isinstance(existing, dict) or set(existing) - {hooks["hook_name"]}:
            raise ValueError("conflicting workspace hooks refused; PM must reconcile them")
    hook_path.parent.mkdir(parents=True, exist_ok=True)
    hook_path.write_text(json.dumps({hooks["hook_name"]: table}), encoding="utf8", newline="\n")
    body["workspace_hooks_sha256"] = hashlib.sha256(hook_path.read_bytes()).hexdigest()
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
