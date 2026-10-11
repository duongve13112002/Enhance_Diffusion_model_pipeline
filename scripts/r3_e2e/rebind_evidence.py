"""Rebind one requalified evidence report in every profile that cites it (R3 final GPU batch).

Replaces the ``<name>_evidence_path`` value and the digest on the next line
(``<name>_evidence_sha256``) wherever a profile spells the old report path, in all named profiles
in one run. It reads and writes only the named profiles and the new report under ``runs/``; it
loads no model and makes no network call. Each profile must contain exactly the expected number of
matching pairs, and nothing is written unless every profile passes.

Directory mode (before an HTTP qualification run) points ``output_directory: ./<old dir>``
lines at a new run directory that must not exist yet; it cannot be combined with pair mode.

Usage:
  rebind_evidence.py --project-root . --old runs/<old report> --new runs/<new report>
      --target configs/dev.yaml=1 --target configs/evaluation/<e2e profile>.yaml=1
  rebind_evidence.py --project-root . --output-dir runs/<old dir> runs/<new dir>
      --target configs/dev.yaml=1 --target configs/evaluation/<e2e profile>.yaml=1

Exit codes: 0 rebound, 2 refused (nothing written).
"""

from __future__ import annotations

import argparse
import hashlib
import re
import sys
from collections.abc import Sequence
from pathlib import Path

# Protocol-bound: evidence reports live under this directory of the project root.
EVIDENCE_ROOT = "runs"
# Protocol-bound: the placeholder digest a profile uses for an evidence slot not yet bound.
PLACEHOLDER_SHA256 = "0" * 64
_PATH_LINE = re.compile(r"^(?P<indent>\s*)(?P<name>\w+_evidence)_path: (?P<value>\S+)$")
_DIGEST_LINE = re.compile(
    r"^(?P<indent>\s*)(?P<name>\w+_evidence)_sha256: (?P<quote>['\"]?)(?P<digest>[0-9a-f]{64})"
    r"(?P=quote)(?P<comment>\s+#.*)?$"
)
_CHUNK_BYTES = 1024 * 1024


class RebindError(ValueError):
    """The request or a profile is not safe to rewrite; nothing was written."""


def _relative_runs_path(value: str, label: str) -> str:
    if value.startswith("./"):
        value = value[2:]
    parts = value.split("/")
    if (
        not value.startswith(f"{EVIDENCE_ROOT}/")
        or "\\" in value
        or any(part in ("", ".", "..") for part in parts)
    ):
        raise RebindError(f"{label} must be a forward-slash path under {EVIDENCE_ROOT}/: {value!r}")
    return value


def _contained(root: Path, relative: str, label: str) -> Path:
    resolved = (root / relative).resolve()
    if not resolved.is_relative_to(root):
        raise RebindError(f"{label} resolves outside the project root: {relative!r}")
    return resolved


def file_sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        while chunk := stream.read(_CHUNK_BYTES):
            digest.update(chunk)
    return digest.hexdigest()


def rebind_text(text: str, old: str, new: str, new_digest: str) -> tuple[str, int]:
    """Rewrite each ``*_evidence_path`` / ``*_evidence_sha256`` pair whose path is ``old``."""
    lines = text.split("\n")
    count = 0
    for index, line in enumerate(lines):
        path_match = _PATH_LINE.match(line)
        if path_match is None or path_match["value"] not in (old, f"./{old}"):
            continue
        if index + 1 >= len(lines):
            raise RebindError(f"line {index + 1}: evidence path has no digest line")
        digest_match = _DIGEST_LINE.match(lines[index + 1])
        if (
            digest_match is None
            or digest_match["name"] != path_match["name"]
            or digest_match["indent"] != path_match["indent"]
        ):
            raise RebindError(f"line {index + 2}: no matching {path_match['name']}_sha256 line")
        # A stale "set after ..." note on a placeholder digest is dropped with the placeholder.
        comment = "" if digest_match["digest"] == PLACEHOLDER_SHA256 else digest_match["comment"]
        quote = digest_match["quote"]
        lines[index] = f"{path_match['indent']}{path_match['name']}_path: ./{new}"
        lines[index + 1] = (
            f"{digest_match['indent']}{digest_match['name']}_sha256: "
            f"{quote}{new_digest}{quote}{comment or ''}"
        )
        count += 1
    return "\n".join(lines), count


def redirect_output_directory(text: str, old_dir: str, new_dir: str) -> tuple[str, int]:
    """Point whole-value ``output_directory: ./<old_dir>`` lines at ``new_dir``."""
    lines = text.split("\n")
    count = 0
    for index, line in enumerate(lines):
        match = re.match(r"^(\s*)output_directory: (\S+)$", line)
        if match is not None and match.group(2) in (old_dir, f"./{old_dir}"):
            lines[index] = f"{match.group(1)}output_directory: ./{new_dir}"
            count += 1
    return "\n".join(lines), count


def _parse_target(value: str) -> tuple[str, int]:
    name, separator, count = value.rpartition("=")
    if not separator or not name or not count.isdigit():
        raise RebindError(f"--target must be PROFILE=COUNT, got {value!r}")
    return name, int(count)


def _read_profile(root: Path, name: str) -> tuple[Path, str]:
    profile = _contained(root, name, "--target")
    if not profile.is_file():
        raise RebindError(f"profile not found: {name}")
    raw = profile.read_bytes().decode("utf-8")
    if "\r" in raw:
        raise RebindError(f"{name}: CRLF line endings are not rewritten")
    return profile, raw


def _check_targets(targets: Sequence[tuple[str, int]]) -> None:
    if not targets:
        raise RebindError("at least one --target is required")
    if len({name for name, _ in targets}) != len(targets):
        raise RebindError("a profile is named twice")


def rebind_profiles(
    project_root: Path, old: str, new: str, targets: Sequence[tuple[str, int]]
) -> list[str]:
    """Rewrite the evidence pair in every target profile or in none; one report line each."""
    root = project_root.resolve()
    old = _relative_runs_path(old, "--old")
    new = _relative_runs_path(new, "--new")
    _check_targets(targets)
    new_file = _contained(root, new, "--new")
    if not new_file.is_file():
        raise RebindError(f"--new is not a file: {new}")
    digest = file_sha256(new_file)
    rewritten: list[tuple[Path, str]] = []
    report: list[str] = []
    for name, expected in targets:
        profile, raw = _read_profile(root, name)
        text, count = rebind_text(raw, old, new, digest)
        if count != expected:
            raise RebindError(f"{name}: found {count} pair(s) for {old}, expected {expected}")
        rewritten.append((profile, text))
        report.append(f"{name}: rebound {count} pair(s) -> {new} {digest}")
    for profile, text in rewritten:
        profile.write_bytes(text.encode("utf-8"))
    return report


def redirect_profiles(
    project_root: Path, old_dir: str, new_dir: str, targets: Sequence[tuple[str, int]]
) -> list[str]:
    """Point the output directory of an HTTP qualification at a run directory that is new."""
    root = project_root.resolve()
    old_dir = _relative_runs_path(old_dir, "--output-dir old")
    new_dir = _relative_runs_path(new_dir, "--output-dir new")
    _check_targets(targets)
    if _contained(root, new_dir, "--output-dir new").exists():
        raise RebindError(f"the new output directory already exists: {new_dir}")
    rewritten: list[tuple[Path, str]] = []
    report: list[str] = []
    for name, expected in targets:
        profile, raw = _read_profile(root, name)
        text, count = redirect_output_directory(raw, old_dir, new_dir)
        if count != expected:
            raise RebindError(
                f"{name}: found {count} output_directory line(s), expected {expected}"
            )
        rewritten.append((profile, text))
        report.append(f"{name}: output_directory -> {new_dir} ({count})")
    for profile, text in rewritten:
        profile.write_bytes(text.encode("utf-8"))
    return report


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawTextHelpFormatter
    )
    parser.add_argument("--project-root", type=Path, required=True)
    parser.add_argument("--old", help="old report path under runs/ (pair mode)")
    parser.add_argument("--new", help="new report path under runs/ (pair mode)")
    parser.add_argument(
        "--output-dir",
        nargs=2,
        metavar=("OLD_DIR", "NEW_DIR"),
        help="directory mode: redirect output_directory lines (COUNT in --target is theirs)",
    )
    parser.add_argument("--target", action="append", default=[], help="PROFILE=EXPECTED_COUNT")
    args = parser.parse_args(argv)
    try:
        targets = [_parse_target(value) for value in args.target]
        if args.output_dir is not None:
            if args.old is not None or args.new is not None:
                raise RebindError("--output-dir cannot be combined with --old/--new")
            report = redirect_profiles(
                args.project_root, args.output_dir[0], args.output_dir[1], targets
            )
        elif args.old is not None and args.new is not None:
            report = rebind_profiles(args.project_root, args.old, args.new, targets)
        else:
            raise RebindError("give --old and --new, or --output-dir")
    except (RebindError, OSError, UnicodeDecodeError) as error:
        print(f"refused: {error}", file=sys.stderr)
        return 2
    print("\n".join(report))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
