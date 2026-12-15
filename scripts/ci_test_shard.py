"""Select one deterministic shard of the pytest files for a CI job (decisions 269, 982).

The CI matrix passes the shard index and count; this script writes the selected test
files, one per line, to an argument file that pytest reads with ``@<file>``. Files are
assigned greedily (heaviest first, to the lightest shard) using measured duration
overrides from ``ci_shard_weights.json`` when listed and falling back to file size;
every test file lands in exactly one shard.
"""

from __future__ import annotations

import argparse
import json
import sys
from collections.abc import Mapping, Sequence
from pathlib import Path, PurePosixPath

# Pytest's default ``python_files`` patterns; pyproject.toml does not override them.
TEST_FILE_PATTERNS = ("test_*.py", "*_test.py")
BUILTIN_WEIGHTS_PATH = Path(__file__).resolve().with_name("ci_shard_weights.json")
WEIGHTS_SCHEMA = "ci-shard-weights-v1"


def _validate_weight_entry(key: object, value: object) -> tuple[str, int]:
    """Validate one relative POSIX path weight override and its positive integer weight."""
    if not isinstance(key, str) or not key:
        raise ValueError(f"invalid shard weight key {key!r}: expected non-empty string")
    if key.startswith("/") or "\\" in key or ":" in key:
        raise ValueError(f"invalid shard weight key {key!r}: expected relative POSIX path")
    posix = PurePosixPath(key)
    if (
        ".." in posix.parts
        or "." in posix.parts
        or posix.as_posix() != key
        or not key.endswith(".py")
    ):
        raise ValueError(f"invalid shard weight key {key!r}: expected canonical relative .py path")
    if type(value) is not int or value < 1:
        raise ValueError(f"invalid shard weight for {key!r}: expected positive int, got {value!r}")
    return key, value


def load_weight_overrides(weights_path: Path) -> dict[str, int]:
    """Load and validate checked-in or explicit runtime-duration shard weights."""
    try:
        raw_text = weights_path.read_text(encoding="utf-8")
    except OSError as exc:
        raise ValueError(f"cannot read shard weights {weights_path}: {exc}") from None
    try:
        data = json.loads(raw_text)
    except json.JSONDecodeError as exc:
        raise ValueError(f"invalid shard weights JSON in {weights_path}: {exc}") from None
    if not isinstance(data, dict):
        raise ValueError(f"shard weights in {weights_path} must be a JSON object")
    unknown = set(data) - {"schema", "unit", "source", "_comment", "weights"}
    if unknown:
        raise ValueError(
            f"unknown keys in shard weights {weights_path}: {', '.join(sorted(unknown))}"
        )
    if data.get("schema") != WEIGHTS_SCHEMA:
        raise ValueError(
            f"unexpected shard weights schema in {weights_path}: expected {WEIGHTS_SCHEMA!r}"
        )
    raw_weights = data.get("weights")
    if not isinstance(raw_weights, dict):
        raise ValueError(f"shard weights in {weights_path} must map 'weights' to a JSON object")
    validated: dict[str, int] = {}
    for key, value in raw_weights.items():
        clean_key, clean_value = _validate_weight_entry(key, value)
        validated[clean_key] = clean_value
    return validated


def discover_test_files(test_root: Path) -> list[Path]:
    """Return every pytest file under ``test_root``, sorted by relative POSIX path."""
    if not test_root.is_dir():
        raise ValueError(f"test root is not a directory: {test_root}")
    found: set[Path] = set()
    for pattern in TEST_FILE_PATTERNS:
        found.update(path for path in test_root.rglob(pattern) if path.is_file())
    return sorted(found, key=lambda path: path.relative_to(test_root).as_posix())


def assign_shards(files: Sequence[Path], total: int, weights: Sequence[int]) -> list[list[Path]]:
    """Greedy longest-first assignment; ties break on path order, so the result is stable."""
    if total < 1:
        raise ValueError("total must be at least 1")
    if len(files) != len(weights):
        raise ValueError("files and weights differ in length")
    order = sorted(range(len(files)), key=lambda i: (-weights[i], files[i].as_posix()))
    shards: list[list[Path]] = [[] for _ in range(total)]
    loads = [0] * total
    for i in order:
        target = min(range(total), key=lambda s: (loads[s], s))
        shards[target].append(files[i])
        loads[target] += max(weights[i], 1)
    return [sorted(shard, key=lambda path: path.as_posix()) for shard in shards]


def file_weights(
    test_root: Path, files: Sequence[Path], overrides: Mapping[str, int] | None = None
) -> list[int]:
    """Return per-file shard weights using ``overrides`` when listed else ``st_size``."""
    resolved = (
        dict(_validate_weight_entry(key, value) for key, value in overrides.items())
        if overrides is not None
        else {}
    )
    weights: list[int] = []
    for path in files:
        rel = path.relative_to(test_root).as_posix()
        weights.append(resolved[rel] if rel in resolved else path.stat().st_size)
    return weights


def select_shard(
    test_root: Path,
    index: int,
    total: int,
    *,
    weights_path: Path | None = BUILTIN_WEIGHTS_PATH,
    weight_overrides: Mapping[str, int] | None = None,
) -> list[Path]:
    """Return the files of 1-based shard ``index`` out of ``total``."""
    if total < 1:
        raise ValueError("total must be positive")
    if not 1 <= index <= total:
        raise ValueError("index must be between 1 and total")
    files = discover_test_files(test_root)
    if not files:
        raise ValueError(f"no test files under {test_root}")
    if weight_overrides is not None:
        overrides: Mapping[str, int] | None = weight_overrides
    elif weights_path is not None:
        overrides = load_weight_overrides(weights_path)
    else:
        overrides = None
    weights = file_weights(test_root, files, overrides)
    return assign_shards(files, total, weights)[index - 1]


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--index", type=int, required=True, help="1-based shard index")
    parser.add_argument("--total", type=int, required=True, help="number of shards")
    parser.add_argument("--test-root", type=Path, default=Path("tests"))
    parser.add_argument("--output", type=Path, required=True, help="pytest argument file")
    parser.add_argument(
        "--weights",
        type=Path,
        default=BUILTIN_WEIGHTS_PATH,
        help="JSON file mapping test_root-relative paths to integer duration weights",
    )
    parser.add_argument(
        "--no-weights",
        action="store_true",
        help="ignore runtime-duration weight overrides and use file size only",
    )
    args = parser.parse_args(argv)
    try:
        selected = select_shard(
            args.test_root,
            args.index,
            args.total,
            weights_path=None if args.no_weights else args.weights,
        )
    except ValueError as exc:
        print(f"ci_test_shard: {exc}", file=sys.stderr)
        return 2
    if not selected:
        print("ci_test_shard: selected shard is empty; lower the shard count", file=sys.stderr)
        return 2
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(
        "".join(f"{path.as_posix()}\n" for path in selected), encoding="utf-8", newline="\n"
    )
    print(f"ci_test_shard: shard {args.index}/{args.total} has {len(selected)} files")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
