"""Derived runtime profiles of the T-FOLD-RISKS live arms (decision 562); no tracked file changes.

``qwen``: ``configs/evaluation/r3-gen-8gb.example.yaml`` with
``requirement_planner.edit_fold_check`` set to ``cross_check`` (local Qwen planner and checker;
no cloud call is possible).
``haiku``: the same base plus ``configs/overlays/planner-effort-ab.example.yaml`` (Claude Haiku
5.5 as the only planner member, ``repair_attempts 0``, no escalation, SDK retries 0) with its own
call-ledger window capped at ``--max-calls`` and the same ``cross_check`` switch. The checker call
is counted in the ledger under the ``planner`` role, so one prompt costs two calls (planner and
checker).

The committed value of ``edit_fold_check.mode`` stays ``off``. The derived file goes to ``--out``,
which must be a git-ignored ``configs/evaluation/zz-*.local.yaml`` (a profile has to live under
``configs/``; the pattern of ``scripts/planner_effort_ab.py``); delete it after its run.
"""

from __future__ import annotations

import argparse
import copy
import re
import sys
from collections.abc import Mapping
from pathlib import Path
from typing import Any

import yaml

sys.path.insert(0, str(Path(__file__).resolve().parent))

from common import resolve_in_root

BASE_PROFILE = "configs/evaluation/r3-gen-8gb.example.yaml"
HAIKU_OVERLAY = "configs/overlays/planner-effort-ab.example.yaml"
LEDGER_NAME = "./runs/claude-provider/call-ledger-fold-risks.sqlite3"
EVIDENCE_DIRECTORY = "./runs/claude-provider/evidence-fold-risks"


def deep_merge(base: Mapping[str, Any], overlay: Mapping[str, Any]) -> dict[str, Any]:
    """``overlay`` over ``base``: mappings merge key by key, everything else is replaced."""

    result = copy.deepcopy(dict(base))
    for key, value in overlay.items():
        if isinstance(value, Mapping) and isinstance(result.get(key), Mapping):
            result[key] = deep_merge(result[key], value)
        else:
            result[key] = copy.deepcopy(value)
    return result


def window_paths(window: str) -> tuple[str, str]:
    """Ledger and evidence paths of a call window; an empty ``window`` is the arm's first window."""

    if not window:
        return LEDGER_NAME, EVIDENCE_DIRECTORY
    if not re.fullmatch(r"[a-z0-9]+(?:-[a-z0-9]+)*", window):
        raise SystemExit("--window must be lowercase letters, digits and single hyphens")
    return (
        LEDGER_NAME.replace(".sqlite3", f"-{window}.sqlite3"),
        f"{EVIDENCE_DIRECTORY}-{window}",
    )


def build_profile(
    root: Path, arm: str, max_calls: int, window: str = "", base_profile: str = BASE_PROFILE
) -> dict[str, Any]:
    from image_correction.config import load_profile_yaml

    profile = load_profile_yaml((root / base_profile).read_text(encoding="utf-8"))
    if arm == "haiku":
        overlay = load_profile_yaml((root / HAIKU_OVERLAY).read_text(encoding="utf-8"))
        profile = deep_merge(profile, overlay)
        ledger_path, evidence_directory = window_paths(window)
        ledger = profile["claude"]["ledger"]
        ledger["path"] = ledger_path
        ledger["max_successful_calls"] = max_calls
        # Preserve disabled roles; a new window cap never grants another provider role.
        ledger["role_limits"] = {
            role: 0 if limit == 0 else max_calls for role, limit in ledger["role_limits"].items()
        }
        profile["claude"]["evidence_directory"] = evidence_directory
    elif arm != "qwen":
        raise SystemExit("arm must be qwen or haiku")
    check = profile["requirement_planner"]["edit_fold_check"]
    check["mode"] = "cross_check"
    return profile


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--project-root", type=Path, required=True)
    parser.add_argument("--arm", choices=("qwen", "haiku"), required=True)
    parser.add_argument("--max-calls", type=int, default=0, help="haiku: ledger window cap")
    parser.add_argument(
        "--window",
        default="",
        help="haiku: name of a separate call window (own ledger and evidence files); "
        "empty is the arm's first window",
    )
    parser.add_argument(
        "--base-root",
        type=Path,
        help="checkout whose base profile and overlay are read (default: the project root); "
        "use the checkout whose code runs the profile when it is not the project root",
    )
    parser.add_argument(
        "--base-profile",
        default=BASE_PROFILE,
        help="profile under configs/ to derive from (default: the 8 GB generation example); the "
        "L40S pre-step of decision 570 passes the rendered "
        "configs/evaluation/vast-flow-*.local.yaml with --arm qwen, which makes the rental's "
        "local planner the checker",
    )
    parser.add_argument("--out", type=Path, required=True, help="derived profile (inside root)")
    args = parser.parse_args(argv)
    if args.arm == "haiku" and args.max_calls < 1:
        parser.error("arm haiku needs a positive --max-calls")
    if args.arm == "haiku" and args.base_profile != BASE_PROFILE:
        parser.error("arm haiku derives from the 8 GB generation example only")
    if not re.fullmatch(r"configs/[A-Za-z0-9._/-]+\.yaml", args.base_profile) or ".." in (
        args.base_profile.split("/")
    ):
        parser.error("--base-profile must be a .yaml file under configs/")
    try:
        root = args.project_root.resolve(strict=True)
        out = resolve_in_root(root, args.out)
        base_root = root if args.base_root is None else resolve_in_root(root, args.base_root)
    except (OSError, ValueError) as error:
        raise SystemExit(f"path argument refused: {error}") from error
    profile = build_profile(base_root, args.arm, args.max_calls, args.window, args.base_profile)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(
        yaml.safe_dump(profile, sort_keys=False, allow_unicode=True), encoding="utf-8", newline="\n"
    )
    print(out)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
