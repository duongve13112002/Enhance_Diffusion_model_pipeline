"""Move closed or long rows out of `tasks/DECISIONS_INDEX.md` verbatim, and prove nothing was lost (decision 165, 263).

`close`: rows with a valid `applied: <files>` marker whose files all exist and are tracked by Git move, byte for byte,
to the shard `tasks/archive/DECISIONS_INDEX-closed-<date>.md` (read by `decision_rows.py`, which fails closed);
the live index keeps one pointer paragraph. `close` never moves `pending` rows. Pending rows archived by hand for the
live budget sit in `tasks/archive/DECISIONS_INDEX-pending-old-<date>.md` (also read by `decision_rows.py`, any marker
state, so they stay `pending` for `decisions_applied.py` and the session hook); `verify --pending FILE` proves them.
`condense`: the rule cell of each `pending` row named in `--map` (JSON, id -> hand-written rule text; the tool has no
cutter and no length cap) is replaced by that text plus ` [full]`; the verbatim row goes to
`tasks/archive/DECISIONS_INDEX-full-pending-<date>.md`. The id, date and `applied:` marker must stay equal and the new
cell must be shorter than the old one, else the tool refuses. Whether the text keeps every number, limit, negation and
scope is a human judgement (the per-row table of the task), not a machine check.
`verify`: closed rows byte for byte in the closed shards; pending-shard rows byte for byte except that a relative
`](archive/` link base becomes `](` (the shard sits in `tasks/archive/`); condensed rows keep id, date and marker and their `[full]`
target holds the original row byte for byte; non-row lines unchanged but for the pointer lines; the live size is
printed against the budget of `doc_budgets.json`.

Both writers are dry runs into `--out DIR` (inside the root) unless `--apply` is given; `--apply` writes the root's
own index and refuses to overwrite a shard. The index is PM-owned: apply only when the task names the edit.
Standard library only (`python -B -I`).

Usage: decisions_archive.py close --root R --date YYYYMMDD[a-z] (--out DIR | --apply) [--index P] [--config C]
       decisions_archive.py condense --root R --date YYYYMMDD[a-z] --map FILE (--out DIR | --apply) [--index P]
       decisions_archive.py verify --old FILE --live FILE [--closed FILE ...] [--pending FILE ...] [--full FILE ...]
                                   [--budgets FILE]
"""

from __future__ import annotations

import argparse
import datetime
import importlib.util
import json
import os
import re
import subprocess
import sys
from collections import Counter
from collections.abc import Callable
from pathlib import Path
from types import ModuleType

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
DATE = re.compile(r"\d{8}[a-z]?")
FULL_DEF = re.compile(r"^\[full\]: archive/(DECISIONS_INDEX-full-pending-\d{8}[a-z]?\.md)$")
PRESERVED = re.compile(
    r"DECISIONS_INDEX-(?:closed|pending-old|full-pending)-\d{8}[a-z]?\.md|^\[full\]:"
)
LINK_BASE = re.compile(
    r"\]\(archive/"
)  # a link written for tasks/ becomes `](` inside tasks/archive/


def rebase(row: str) -> str:
    """The row as it reads inside `tasks/archive/`: relative `](archive/...)` links lose the `archive/` base."""
    return LINK_BASE.sub("](", row)


def load(name: str) -> ModuleType:
    spec = importlib.util.spec_from_file_location(name, HERE / f"{name}.py")
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


spawn_flags = sys.modules.get("spawn_flags") or load(
    "spawn_flags"
)  # decision 756: git child, no window
sys.modules["spawn_flags"] = (
    spawn_flags  # one shared instance, like every other loader of this module
)
applied = load("decisions_applied")
rows_mod = load("decision_rows")


def iso(date: str) -> str:
    return f"{date[:4]}-{date[4:6]}-{date[6:8]}"


def check_date(date: str) -> str:
    if not DATE.fullmatch(date):
        raise ValueError(f"--date must be YYYYMMDD with an optional letter: {date!r}")
    datetime.date.fromisoformat(iso(date))
    return date


def is_row(line: str) -> bool:
    return bool(rows_mod.ROW_START.match(line.strip()))


def table_header(lines: list[str]) -> int:
    for number, line in enumerate(lines):
        if line.startswith("| Id |"):
            return number
    raise ValueError("the live index has no `| Id |` table header to put the pointer before")


def tracked_files(root: Path, items: set[str]) -> set[str]:
    """Items (files or `dir/`) that Git tracks; Git errors fail closed (nothing is tracked)."""
    if not items:
        return set()
    done = subprocess.run(
        ["git", "-C", str(root), "ls-files", "-z", "--", *sorted(items)],
        capture_output=True,
        check=True,
        timeout=60,
        **spawn_flags.with_no_window(),
    )
    listed = {p for p in done.stdout.decode("utf-8").split("\0") if p}
    return {
        i for i in items if i in listed or any(p.startswith(i.rstrip("/") + "/") for p in listed)
    }


def shard_text(title: str, intro: str, rows: list[str], manifest: str | None) -> str:
    head = [f"# {title}", "", intro, ""]
    if manifest:
        head += [manifest, ""]
    head += ["| Id | Date | Rule (one line) | Where it lives now |", "|---|---|---|---|"]
    return "\n".join(head + rows) + "\n"


def plan_close(
    text: str, from_decision: int, root: Path, date: str, tracked: Callable[[set[str]], set[str]]
) -> tuple[str, str, list[str]] | None:
    """(new live text, shard text, moved ids), or None when no row is closable."""
    lines = text.split("\n")
    rows = applied.scan(text, from_decision, root)
    ok = [r for r in rows if r.state == "applied"]
    safe = tracked({f for r in ok for f in r.files})
    moved = [r for r in ok if all(f in safe for f in r.files)]
    if not moved:
        return None
    drop = {r.line for r in moved}
    keep = [line for number, line in enumerate(lines, start=1) if number not in drop]
    name = f"DECISIONS_INDEX-closed-{date}.md"
    ids = [r.ident for r in moved]
    pointer = (
        f"Closed rows {', '.join(ids)} archived verbatim {iso(date)} (each cites tracked files): "
        f"[archive/{name}](archive/{name})."
    )
    at = table_header(keep)
    keep[at:at] = [pointer, ""]
    row_lines = [lines[r.line - 1].rstrip("\r") for r in moved]
    shard = shard_text(
        f"Decisions Index: closed rows {iso(date)}",
        "Rows moved verbatim out of [DECISIONS_INDEX.md](../DECISIONS_INDEX.md) (decisions 165, 263). Read by "
        "`tools/agent-workflow/decision_rows.py`; change only through `decisions_archive.py`.",
        row_lines,
        rows_mod.manifest_line(row_lines),
    )
    return "\n".join(keep), shard, ids


def replace_rule(line: str, text: str) -> str:
    """The row with its rule cell replaced by the hand-written `text` plus `[full]`; id, date and marker must not
    change, the marker must sit in a later cell, and the new cell must be shorter than the old one."""
    cr = "\r" if line.endswith("\r") else ""
    body = line[: -len(cr)] if cr else line
    parts = body.split("|")
    if not body.startswith("|") or len(parts) < 5:
        raise ValueError(f"not a table row with a later marker cell: {body[:60]!r}")
    if text != text.strip() or not text or "|" in text or "\n" in text or "\r" in text:
        raise ValueError(f"condensed text must be one trimmed line without `|`: {text[:60]!r}")
    if applied.parse_marker(parts[3])[0] != "missing":
        raise ValueError(f"the marker sits in the rule cell: {body[:60]!r}")
    new_cell = f" {text} [full] "
    if len(new_cell) >= len(parts[3]):
        raise ValueError(f"the condensed cell is not shorter than the original: {text[:60]!r}")
    parts[3] = new_cell
    new = "|".join(parts) + cr
    old_match, new_match = rows_mod.ROW.match(body.strip()), rows_mod.ROW.match(new.strip())
    if not old_match or not new_match:
        raise ValueError(f"row no longer parses: {text[:60]!r}")
    same = old_match.group(1, 2, 3) == new_match.group(1, 2, 3) and applied.parse_marker(
        old_match[4]
    ) == applied.parse_marker(new_match[4])
    if not same:
        raise ValueError(f"id, date or marker would change: {text[:60]!r}")
    return new


def plan_condense(
    text: str, from_decision: int, mapping: dict[str, str], date: str
) -> tuple[str, str, list[str]] | None:
    """Replace the rule cell of each pending row named in `mapping` (id -> hand-written text); the verbatim rows go
    to the full shard. A mapped id that is not a pending row is an error."""
    lines = text.split("\n")
    changed: list[tuple[int, str]] = []
    pending = {r.ident: r.line for r in applied.scan(text, from_decision) if r.state == "pending"}
    unknown = sorted(set(mapping) - set(pending))
    if unknown:
        raise ValueError(f"mapped ids that are not pending rows: {', '.join(unknown)}")
    for ident, number in pending.items():
        if ident in mapping:
            changed.append((number, replace_rule(lines[number - 1], mapping[ident])))
    if not changed:
        return None
    originals = [lines[number - 1].rstrip("\r") for number, _ in changed]
    for number, new in changed:
        lines[number - 1] = new
    name = f"DECISIONS_INDEX-full-pending-{date}.md"
    at = table_header(lines)
    lines[at:at] = [
        f"Rule cells of {len(changed)} pending rows condensed by hand {iso(date)} (every number, limit, negation and "
        f"scope kept; quoted user words and detail only in the full row); `[full]` links the verbatim row in "
        f"[archive/{name}](archive/{name}).",
        "",
        f"[full]: archive/{name}",
        "",
    ]
    ids = [rows_mod.ROW.match(o.strip()).group(1, 2) for o in originals]
    shard = shard_text(
        f"Decisions Index: full text of condensed pending rows {iso(date)}",
        "Verbatim copies of rows of [DECISIONS_INDEX.md](../DECISIONS_INDEX.md) whose rule cell was condensed "
        "(decisions 165, 263). Not read by `decision_rows.py`; searchable with `recall.py`.",
        originals,
        None,
    )
    return "\n".join(lines), shard, ["".join(i) for i in ids]


def size_of(path: Path) -> int:
    """The session-start budget counter (`hooks/session_context.py`)."""
    return len(path.read_text(encoding="utf-8-sig", errors="replace"))


def row_lines(text: str) -> list[str]:
    return [line.rstrip("\r") for line in text.split("\n") if is_row(line)]


def verify_split(
    old: str,
    live: str,
    closed: list[str],
    full: list[str],
    full_names: list[str] | None = None,
    pending: list[str] | None = None,
) -> list[str]:
    """Problems found when comparing the old index with the live index plus shard texts; empty means: closed rows
    byte for byte in the closed shards, pending-shard rows byte for byte but for the `](archive/` link base
    (`rebase`), every other old row unchanged live or condensed with id, date and marker
    equal, its `[full]` target (the `[full]: archive/<name>` line) naming a given full shard that holds the original
    row byte for byte, and the non-row lines unchanged but for pointer lines. The wording of a condensed rule is
    hand-written and NOT checked here. `full_names` are the file names of `full`, in the same order."""
    if full and (full_names is None or len(full_names) != len(full)):
        raise ValueError("full shard texts need their file names (`full_names`)")
    problems: list[str] = []
    if old.endswith("\n") != live.endswith("\n") or ("\r\n" in old) != ("\r\n" in live):
        problems.append("line ending or trailing newline changed")
    old_rows, live_rows = row_lines(old), row_lines(live)
    closed_rows = Counter(r for t in closed for r in row_lines(t))
    pending_rows = Counter(r for t in pending or [] for r in row_lines(t))
    full_rows = Counter(r for t in full for r in row_lines(t))
    left = Counter(old_rows)
    live_ids = {m.group(1, 2) for m in map(rows_mod.ROW.match, (r.strip() for r in live_rows)) if m}
    by_id: dict[tuple[str, str], list[str]] = {}
    definitions = [
        m[1] for m in map(FULL_DEF.match, (x.rstrip("\r") for x in live.split("\n"))) if m
    ]
    target_rows: Counter[str] = Counter()
    if len(definitions) == 1 and definitions[0] in (full_names or []):
        target_rows = Counter(row_lines(full[(full_names or []).index(definitions[0])]))
    for row in target_rows.elements():
        match = rows_mod.ROW.match(row.strip())
        if match:
            by_id.setdefault(match.group(1, 2), []).append(row)
    target_reported = False
    for row in live_rows:
        if left[row] > 0:
            left[row] -= 1
            continue
        if not target_rows and not target_reported:
            target_reported = True
            problems.append(
                f"`[full]` target: expected exactly one `[full]: archive/<name>` line naming a given full shard, "
                f"found {definitions} for {full_names}"
            )
        match = rows_mod.ROW.match(row.strip())
        origin = (
            next((o for o in by_id.get(match.group(1, 2), []) if left[o] > 0), None)
            if match
            else None
        )
        if (
            origin is None
            or "[full]" not in row
            or applied.parse_marker(rows_mod.ROW.match(origin.strip())[4])
            != applied.parse_marker(match[4])
            or rows_mod.ROW.match(origin.strip()).group(3) != match[3]
        ):
            problems.append(f"live row without a verbatim origin: {row[:70]!r}")
            continue
        left[origin] -= 1  # the verbatim origin is accounted for by the full shard
        full_rows[origin] -= 1
    for row, count in (+left).items():
        for _ in range(count):
            if closed_rows[row] > 0:
                closed_rows[row] -= 1
            elif pending_rows[rebase(row)] > 0:
                pending_rows[rebase(row)] -= 1
            else:
                problems.append(f"old row missing from live and shards: {row[:70]!r}")
                continue
            match = rows_mod.ROW.match(row.strip())
            if match and match.group(1, 2) in live_ids:
                problems.append(f"row {''.join(match.group(1, 2))} is in the shard and still live")
    for row, count in (+closed_rows).items():
        problems.append(f"shard row not in the old index (x{count}): {row[:70]!r}")
    for row, count in (+pending_rows).items():
        problems.append(f"pending-shard row not in the old index (x{count}): {row[:70]!r}")
    for row, count in (+full_rows).items():
        problems.append(f"full-shard row not condensed live (x{count}): {row[:70]!r}")
    old_non = [x.rstrip("\r") for x in old.split("\n") if not is_row(x)]
    live_non = [x.rstrip("\r") for x in live.split("\n") if not is_row(x)]
    i = 0
    extras: list[str] = []
    for line in live_non:
        if i < len(old_non) and line == old_non[i]:
            i += 1
        else:
            extras.append(line)
    if i != len(old_non):
        problems.append(
            f"{len(old_non) - i} old non-row line(s) changed or lost, first near {old_non[i][:60]!r}"
        )
    for line in extras:
        if line.strip() and not PRESERVED.search(line):
            problems.append(f"unexpected new non-row line: {line[:70]!r}")
    return problems


def write_out(
    root: Path,
    out: Path | None,
    apply: bool,
    live: str,
    name: str,
    shard: str,
    index: Path,
    replace: bool = False,
) -> None:
    archive = root / "tasks" / "archive"
    if apply == (out is not None):
        raise ValueError("give exactly one of --out DIR (dry run) or --apply")
    # `--apply` writes the root's own index (the input `--index` may be another file, e.g. a dry-run output).
    real = root / "tasks" / "DECISIONS_INDEX.md"
    target_live, target_shard = (real, archive / name) if apply else (out / index.name, out / name)  # type: ignore[operator]
    for path in (target_live, target_shard):
        if not path.resolve().is_relative_to(root.resolve()):
            raise ValueError(f"refusing to write outside the root: {path}")
    if target_shard.exists() and not replace:
        raise ValueError(f"refusing to overwrite {target_shard} (condense: --replace-shard)")
    target_shard.parent.mkdir(parents=True, exist_ok=True)
    for path, text in ((target_shard, shard), (target_live, live)):
        tmp = path.with_name(f"{path.name}.{os.getpid()}.tmp")
        try:
            tmp.write_bytes(text.encode("utf-8"))
            os.replace(tmp, path)
        finally:
            tmp.unlink(missing_ok=True)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    sub = parser.add_subparsers(dest="command", required=True)
    for command in ("close", "condense"):
        sp = sub.add_parser(command)
        sp.add_argument("--root", type=Path, default=ROOT)
        sp.add_argument("--index", type=Path, default=None)
        sp.add_argument("--config", type=Path, default=None)
        sp.add_argument("--date", required=True)
        sp.add_argument("--out", type=Path, default=None)
        sp.add_argument("--apply", action="store_true")
        if command == "condense":
            sp.add_argument(
                "--replace-shard",
                action="store_true",
                help="overwrite an existing full shard (it is not read by decision_rows.py)",
            )
            sp.add_argument(
                "--map",
                type=Path,
                required=True,
                help="JSON object: decision id -> hand-written rule text (no default, no length cap)",
            )
    ver = sub.add_parser("verify")
    ver.add_argument("--old", type=Path, required=True)
    ver.add_argument("--live", type=Path, required=True)
    ver.add_argument("--closed", type=Path, action="append", default=[])
    ver.add_argument("--pending", type=Path, action="append", default=[])
    ver.add_argument("--full", type=Path, action="append", default=[])
    ver.add_argument("--budgets", type=Path, default=HERE / "doc_budgets.json")
    args = parser.parse_args(argv)
    try:
        if args.command == "verify":
            return run_verify(args)
        return run_write(args)
    except (OSError, ValueError, subprocess.SubprocessError) as exc:
        print(f"decisions_archive: {type(exc).__name__}: {exc}", file=sys.stderr)
        return 2


def read(path: Path) -> str:
    """Strict UTF-8 decode (BOM dropped, no replacement characters)."""
    return path.read_text(encoding="utf-8-sig")


def run_verify(args: argparse.Namespace) -> int:
    closed = [read(p) for p in args.closed]
    for path, text in zip(args.closed, closed, strict=True):
        rows_mod.parse_shard(path.name, text)  # manifest, markers, ids
    pending = [read(p) for p in args.pending]
    for path, text in zip(args.pending, pending, strict=True):
        if not rows_mod.is_pending_shard(path.name):
            raise ValueError(
                f"--pending file is not a `DECISIONS_INDEX-pending-old-*` shard: {path.name}"
            )
        rows_mod.parse_shard(path.name, text)  # manifest, ids
    problems = verify_split(
        read(args.old),
        read(args.live),
        closed,
        [read(p) for p in args.full],
        [p.name for p in args.full],
        pending,
    )
    for problem in problems:
        print(f"FAIL {problem}")
    size = size_of(args.live)
    budgets = json.loads(args.budgets.read_text(encoding="utf-8-sig"))["project"]
    limit = budgets["tasks/DECISIONS_INDEX.md"]
    proves = (
        "verify OK: closed rows byte for byte in the closed shards (pending-shard rows too, but for the link base); condensed rows keep id, date and marker and "
        "their `[full]` target holds the original row byte for byte (the condensed wording is hand-written, "
        "not checked here)"
    )
    print(
        f"{'verify FAILED' if problems else proves}; "
        f"live size {size} characters against budget {limit} ({'within' if size <= limit else 'over by ' + str(size - limit)})"
    )
    return 1 if problems else 0


def run_write(args: argparse.Namespace) -> int:
    check_date(args.date)
    if args.apply == (args.out is not None):
        raise ValueError("give exactly one of --out DIR (dry run) or --apply")
    root = args.root.resolve()
    index = args.index or root / "tasks" / "DECISIONS_INDEX.md"
    text = index.read_text(encoding="utf-8-sig")
    from_decision = applied.load_settings(args.config).int_("applied_from_decision")
    if args.command == "close":
        plan = plan_close(
            text, from_decision, root, args.date, lambda items: tracked_files(root, items)
        )
        name = f"DECISIONS_INDEX-closed-{args.date}.md"
    else:
        mapping = json.loads(args.map.read_text(encoding="utf-8-sig"))
        if not isinstance(mapping, dict) or not all(
            isinstance(k, str) and isinstance(v, str) for k, v in mapping.items()
        ):
            raise ValueError("--map must be a JSON object of id -> text")
        plan = plan_condense(text, from_decision, mapping, args.date)
        name = f"DECISIONS_INDEX-full-pending-{args.date}.md"
    if plan is None:
        print(f"decisions_archive {args.command}: no row to move; nothing written")
        return 0
    live, shard, ids = plan
    # A shard written now must be readable by the strict reader the moment it is linked.
    write_out(
        root, args.out, args.apply, live, name, shard, index, getattr(args, "replace_shard", False)
    )
    print(
        f"{args.command}: {len(ids)} row(s) ({', '.join(ids)}); {'applied' if args.apply else 'dry run'}"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
