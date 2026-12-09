"""PreToolUse deny-path admission for the non-shell tools of interactive Claude Code workers (decisions 911-915).

Shell tools (Bash, PowerShell, Monitor) are judged by `tool_guard.py --deny-guard`, which parses the command; every
other tool's input is scanned key-agnostically by `deny_paths.check_tool_input` (decision 913: no per-version tool
schema; only the configured content keys are skipped). Fail closed: an unreadable event, a broken configuration or
an exception blocks the call (exit 2, reason on stderr), unlike tool_guard, which never blocks the file tools.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
try:
    import agent_names
    import deny_paths
    import guard_config as gc
    import process_guard as pg
except BaseException:
    if __name__ == "__main__":
        sys.stderr.write("BLOCKED by deny_guard: host hook import failed\n")
        raise SystemExit(2) from None
    raise


def parse_args(argv: list[str] | None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__, exit_on_error=False)
    parser.add_argument(
        "--config", help="guard config (default tools/agent-workflow/guard_config.json)"
    )
    parser.add_argument(
        "--deny-extra", action="append", default=[], help="extra absolute deny path"
    )
    args = parser.parse_args(argv)
    if any(not Path(p).is_absolute() for p in args.deny_extra):
        raise ValueError("--deny-extra must be absolute")
    return args


def decide(argv: list[str] | None, root: Path) -> list[str]:
    """Refusal reasons for the event on stdin (empty: admitted); any failure raises."""
    args = parse_args(argv)
    cfg = gc.load(gc.resolve_path(args.config))
    event = pg.read_tool_event()
    tool = event["tool_name"]
    if tool in agent_names.SHELL_TOOLS:
        return []  # judged by tool_guard.py --deny-guard (same settings file)
    if cfg["deny_guard"]["mode"] == "off":
        return []
    cwd_text = event.get("cwd")
    if not isinstance(cwd_text, str) or not Path(cwd_text).is_absolute():
        raise ValueError("event cwd must be an absolute path")
    cwd = Path(cwd_text)
    policy = deny_paths.policy(
        cfg["deny_guard"],
        root=root,
        cwd=cwd,
        home=Path.home(),
        extra=args.deny_extra,
        launchers=cfg["pytest_slot"]["launchers"],
    )
    reasons = deny_paths.check_tool_input(tool, event.get("tool_input"), cwd, policy)
    return reasons if cfg["deny_guard"]["mode"] == "block" else []


def main(argv: list[str] | None = None, root: Path = gc.ROOT) -> int:
    try:
        reasons = decide(argv, root)
    except BaseException as exc:
        sys.stderr.write(
            f"BLOCKED by deny_guard: the call cannot be classified ({type(exc).__name__})\n"
        )
        return 2
    if reasons:
        sys.stderr.write(
            "BLOCKED by deny_guard: "
            + "; ".join(reasons[:5])
            + ". Protected paths (.secrets, CLI homes, the worktree lease directory, configured extras) are "
            "off limits; report the block instead of working around it.\n"
        )
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
