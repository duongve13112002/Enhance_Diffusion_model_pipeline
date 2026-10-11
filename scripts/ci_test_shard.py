"""Select one deterministic shard of the pytest files for a CI job (decision 269).

The CI matrix passes the shard index and count; this script writes the selected test
files, one per line, to an argument file that pytest reads with ``@<file>``. Files are
assigned greedily by size (largest first, to the lightest shard), a cheap, stable proxy
for run time; every test file lands in exactly one shard.
"""

from __future__ import annotations

import argparse
import sys
from collections.abc import Sequence
from pathlib import Path

# Pytest's default ``python_files`` patterns; pyproject.toml does not override them.
TEST_FILE_PATTERNS = ("test_*.py", "*_test.py")
MAX_SHARDS = 64  # Bounded argument limit: a matrix larger than this is a configuration error.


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


def select_shard(test_root: Path, index: int, total: int) -> list[Path]:
    """Return the files of 1-based shard ``index`` out of ``total``."""
    if not 1 <= total <= MAX_SHARDS:
        raise ValueError(f"total must be between 1 and {MAX_SHARDS}")
    if not 1 <= index <= total:
        raise ValueError("index must be between 1 and total")
    files = discover_test_files(test_root)
    if not files:
        raise ValueError(f"no test files under {test_root}")
    weights = [path.stat().st_size for path in files]
    return assign_shards(files, total, weights)[index - 1]


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--index", type=int, required=True, help="1-based shard index")
    parser.add_argument("--total", type=int, required=True, help="number of shards")
    parser.add_argument("--test-root", type=Path, default=Path("tests"))
    parser.add_argument("--output", type=Path, required=True, help="pytest argument file")
    args = parser.parse_args(argv)
    try:
        selected = select_shard(args.test_root, args.index, args.total)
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
