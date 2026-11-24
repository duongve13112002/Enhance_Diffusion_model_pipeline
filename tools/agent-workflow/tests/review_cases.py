"""Shared cases for the `antigravity.review` profile loaders (decision 713).

Both loaders (`cli_binary.validate_review` and `agy-binary.ps1 Get-AgyReviewBlock`) are one rule. The Windows parity
test drives every case through both; `test_cli_binary_checks.py` runs the same data through the Python loader alone,
so Ubuntu CI (which cannot run PowerShell 5.1) still covers the platform-neutral loader on every push.
"""

from __future__ import annotations

from typing import Any

SHA_A = "a" * 64
OK_BUILD = {"sha256": SHA_A, "matcher": "*", "status": "probed"}

# label -> (review key, invalid value). Every label must be refused by both loaders.
REVIEW_MUTATIONS: dict[str, tuple[str, Any]] = {
    "model dash": ("model", "-x"),
    "model trailing newline": ("model", "a\n"),
    "model empty": ("model", ""),
    "model null": ("model", None),
    "model path": ("model", "a/b"),
    "timeout zero": ("timeout_minutes", 0),
    "timeout bool": ("timeout_minutes", True),
    "timeout string": ("timeout_minutes", "5"),
    "timeout float": ("timeout_minutes", 1.5),
    "deadline zero": ("deadline_seconds", 0),
    "deadline null": ("deadline_seconds", None),
    "hook timeout zero": ("hook_timeout_seconds", 0),
    "hook timeout negative": ("hook_timeout_seconds", -3),
    "files zero": ("max_snapshot_files", 0),
    "bytes negative": ("max_snapshot_bytes", -1),
    # B3 / B4(c): one integer ceiling per field in both loaders (.NET Int32 ms, Int32, Int64)
    "deadline above the int ms limit": ("deadline_seconds", 2147484),
    "timeout above int32": ("timeout_minutes", 2147483648),
    "hook timeout above int32": ("hook_timeout_seconds", 2147483648),
    "files above int64": ("max_snapshot_files", 9223372036854775808),
    "bytes above int64": ("max_snapshot_bytes", 9223372036854775808),
    "names empty": ("agent_config_names", []),
    "names without .agents": ("agent_config_names", [".gemini"]),
    "names duplicate by case": ("agent_config_names", [".agents", ".AGENTS"]),
    "names a path": ("agent_config_names", [".agents", "a/b"]),
    "names string": ("agent_config_names", ".agents"),
    "names placeholder": ("agent_config_names", [".agents", "<x>"]),
    # B4(a)/(b): Unicode white space is refused by both; one ASCII fold, so U+017F is not "s"
    "names no-break space": ("agent_config_names", [".agents", ".x\u00a0y"]),
    "names ideographic space": ("agent_config_names", [".agents", ".x\u3000y"]),
    "names line separator": ("agent_config_names", [".agents", ".x\u2028y"]),
    "names next line": ("agent_config_names", [".agents", ".x\u0085y"]),
    "names long s is not an s": ("agent_config_names", [".agent\u017f"]),
    "builds empty": ("builds", []),
    "builds string": ("builds", "x"),
    "builds upper-case sha": ("builds", [{**OK_BUILD, "sha256": "A" * 64}]),
    "builds short sha": ("builds", [{**OK_BUILD, "sha256": "a" * 63}]),
    "builds duplicate sha": ("builds", [OK_BUILD] * 2),
    "builds bad status": ("builds", [{**OK_BUILD, "status": "measured"}]),
    "builds matcher with a space": ("builds", [{**OK_BUILD, "matcher": "a b"}]),
    "builds matcher empty": ("builds", [{**OK_BUILD, "matcher": ""}]),
    "builds extra key": ("builds", [{**OK_BUILD, "x": 1}]),
    "builds missing status": ("builds", [{"sha256": SHA_A, "matcher": "*"}]),
}

# A non-default profile that both loaders accept and return unchanged.
REVIEW_OVERRIDE: dict[str, Any] = {
    "model": "other-model.2", "timeout_minutes": 7, "deadline_seconds": 11, "hook_timeout_seconds": 3,
    "max_snapshot_files": 4, "max_snapshot_bytes": 99, "agent_config_names": [".agents", ".x", "RULES.md"],
    "builds": [{"sha256": "b" * 64, "matcher": ".*", "status": "probed"},
               {"sha256": "c" * 64, "matcher": "*", "status": "unprobed"}],
}  # fmt: skip

# The largest accepted value of each number, and a name that differs from `.agents` only by U+017F (one ASCII fold).
REVIEW_BOUNDARY: dict[str, Any] = {
    **REVIEW_OVERRIDE, "timeout_minutes": 2147483647, "deadline_seconds": 2147483,
    "hook_timeout_seconds": 2147483647, "max_snapshot_files": 9223372036854775807,
    "max_snapshot_bytes": 9223372036854775807, "agent_config_names": [".agents", ".agent\u017f"],
}  # fmt: skip
