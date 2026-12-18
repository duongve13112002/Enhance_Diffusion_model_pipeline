"""One reader for the decision rows of `tasks/DECISIONS_INDEX.md` and its row shards (decision 165, 263).

Two shard families hold rows moved verbatim out of the live index into `tasks/archive/`:
`DECISIONS_INDEX-closed-YYYYMMDD[a-z].md` (strict rows whose marker is `applied`, never `pending`) and
`DECISIONS_INDEX-pending-old-YYYYMMDD[a-z].md` (older rows archived to meet the live budget; any marker state, so a
`pending` row keeps its real state for `decisions_applied.py` and the session hook). Shards are found only through
links in the live file (`archive/DECISIONS_INDEX-<family>-...md`) and cross-checked against the directory, so a
pointer without a file and a file without a pointer both fail. A shard holds exactly one manifest line
(`<!-- manifest ids=A,B; sha256=HEX -->`, the hash of its row lines joined by `\\n` plus a final `\\n`).
Any malformed row, duplicate id (live/shard or shard/shard), bad hash, id-list mismatch, path escape or non-UTF-8 byte
raises `DecisionRowsError` with file:line; nothing is skipped silently. Legacy archive families
(`001-200`, `applied-*`, `condensed-rows-*`, `pending-full-*`, `full-*`) are outside this reader: they overlap live ids by design.

Standard library only; hooks run `python -B -I`, so callers load this file by path. NamedTuple, not dataclass.
Shard links use `/` only (a `\\` link is refused), which keeps the layout platform-neutral.
"""

from __future__ import annotations

import hashlib
import importlib.util
import re
from pathlib import Path
from types import ModuleType
from typing import NamedTuple

LIVE_REL = "tasks/DECISIONS_INDEX.md"  # artifact-bound layout
ARCHIVE_REL = "tasks/archive"  # artifact-bound layout; containment is checked
SHARD_GLOBS = ("DECISIONS_INDEX-closed-*", "DECISIONS_INDEX-pending-old-*")
PENDING_PREFIX = (
    "DECISIONS_INDEX-pending-old-"  # the pending-row family; every other shard is a closed shard
)
SHARD_NAME = re.compile(r"DECISIONS_INDEX-(?:closed|pending-old)-\d{8}[a-z]?\.md")
SHARD_REF = re.compile(
    r"[^\s()\[\]<>`\"']*DECISIONS_INDEX-(?:closed|pending-old)-[^\s()\[\]<>`\"']*"
)
ROW = re.compile(r"^\|\s*(\d+)([a-z]?)\s*\|\s*(\d{4}-\d{2}-\d{2})\s*\|(.*)$")
ROW_START = re.compile(r"^\|\s*\d")
LOOSE_ID = re.compile(r"^\|\s*(\d+[a-z]?)\s*\|")
MANIFEST = re.compile(r"^<!-- manifest ids=([0-9a-z,]+); sha256=([0-9a-f]{64}) -->$")


class DecisionRowsError(ValueError):
    """A shard or pointer that cannot be trusted; the message names the file and line."""


class DecisionRow(NamedTuple):
    ident: str
    number: int
    suffix: str
    date: str
    rest: str  # text after the date cell separator (rule, marker, notes)
    line_text: str  # the full row line without a trailing CR
    source: str  # live file name, or `tasks/archive/<shard>`
    line: int


class Shard(NamedTuple):
    name: str
    rel: str
    text: str
    rows: tuple[DecisionRow, ...]


_APPLIED: ModuleType | None = None


def _applied() -> ModuleType:
    """decisions_applied, loaded by path and lazily (it loads this module the same way)."""
    global _APPLIED
    if _APPLIED is None:
        path = Path(__file__).resolve().with_name("decisions_applied.py")
        spec = importlib.util.spec_from_file_location("decisions_applied_shared", path)
        if spec is None or spec.loader is None:
            raise DecisionRowsError(f"cannot load {path.name}")
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        _APPLIED = module
    return _APPLIED


def manifest_hash(row_lines: list[str]) -> str:
    return hashlib.sha256(("\n".join(row_lines) + "\n").encode("utf-8")).hexdigest()


def manifest_line(rows: list[DecisionRow] | list[str]) -> str:
    """The manifest line for rows given as DecisionRow or as raw row lines (ids come from the strict row regex)."""
    lines = [r.line_text if isinstance(r, DecisionRow) else r for r in rows]
    ids = []
    for line in lines:
        match = ROW.match(line.strip())
        if not match:
            raise DecisionRowsError(f"not a strict decision row: {line[:60]!r}")
        ids.append(f"{match[1]}{match[2]}")
    return f"<!-- manifest ids={','.join(ids)}; sha256={manifest_hash(lines)} -->"


def pointer_names(live_text: str) -> list[str]:
    """Shard file names the live text links to; a link that is not exactly `archive/<shard name>` is an error."""
    names: list[str] = []
    for match in SHARD_REF.finditer(live_text):
        token = match.group(0).rstrip(".,;:")
        prefix = "archive/"
        if not token.startswith(prefix) or not SHARD_NAME.fullmatch(token[len(prefix) :]):
            raise DecisionRowsError(f"malformed or escaping shard link in the live index: {token}")
        if token[len(prefix) :] not in names:
            names.append(token[len(prefix) :])
    return sorted(names)


def is_pending_shard(name: str) -> bool:
    """True for the pending-row family (`DECISIONS_INDEX-pending-old-*`), judged by the file name only."""
    return Path(name.replace("\\", "/")).name.startswith(PENDING_PREFIX)


def parse_shard(rel: str, text: str) -> tuple[DecisionRow, ...]:
    applied = _applied()
    pending_family = is_pending_shard(rel)
    rows: list[DecisionRow] = []
    manifests: list[tuple[int, re.Match[str]]] = []
    for number, raw in enumerate(text.split("\n"), start=1):
        line = raw.rstrip("\r")
        stripped = line.strip()
        if stripped.startswith("<!-- manifest"):
            found = MANIFEST.fullmatch(stripped)
            if not found:
                raise DecisionRowsError(f"{rel}:{number}: malformed manifest line")
            manifests.append((number, found))
        if not ROW_START.match(stripped):
            continue
        match = ROW.match(stripped)
        if not match:
            raise DecisionRowsError(f"{rel}:{number}: malformed decision row")
        ident = f"{match[1]}{match[2]}"
        state = applied.parse_marker(match[4])[0]
        if state != "applied" and not pending_family:
            raise DecisionRowsError(
                f"{rel}:{number}: decision {ident} has a {state} marker; shards hold only `applied:` rows"
            )
        rows.append(
            DecisionRow(ident, int(match[1]), match[2], match[3], match[4], line, rel, number)
        )
    if len(manifests) != 1:
        raise DecisionRowsError(
            f"{rel}: expected exactly one manifest line, found {len(manifests)}"
        )
    if not rows:
        raise DecisionRowsError(f"{rel}: no decision rows")
    seen: set[str] = set()
    for row in rows:
        if row.ident in seen:
            raise DecisionRowsError(
                f"{rel}:{row.line}: duplicate decision {row.ident} in the shard"
            )
        seen.add(row.ident)
    where, found = manifests[0]
    if found.group(1).split(",") != [r.ident for r in rows]:
        raise DecisionRowsError(f"{rel}:{where}: manifest ids differ from the rows")
    if found.group(2) != manifest_hash([r.line_text for r in rows]):
        raise DecisionRowsError(f"{rel}:{where}: manifest sha256 differs from the rows")
    return tuple(rows)


def load_shards(root: Path, live_text: str, check_unpointed: bool = True) -> list[Shard]:
    """Every shard the live text points to, validated; errors for missing, unpointed, escaping or malformed ones.

    `check_unpointed=False` is for a stand-alone index file that is not the root's own: the root's archive then
    holds shards of another index, so only the pointers of that file are followed."""
    archive = root / ARCHIVE_REL
    names = pointer_names(live_text)
    on_disk = (
        sorted(p.name for pattern in SHARD_GLOBS for p in archive.glob(pattern))
        if check_unpointed and archive.is_dir()
        else []
    )
    for name in on_disk:
        if name not in names:
            raise DecisionRowsError(f"{ARCHIVE_REL}/{name}: shard has no pointer in the live index")
    shards: list[Shard] = []
    for name in names:
        rel = f"{ARCHIVE_REL}/{name}"
        path = archive / name
        try:
            inside = path.resolve().is_relative_to(archive.resolve())
        except (OSError, ValueError) as exc:
            raise DecisionRowsError(f"{rel}: unresolvable shard path") from exc
        if not inside:
            raise DecisionRowsError(f"{rel}: shard resolves outside {ARCHIVE_REL}")
        if not path.is_file():
            raise DecisionRowsError(f"{rel}: pointed to by the live index but missing")
        try:
            text = path.read_bytes().decode("utf-8-sig")
        except (OSError, UnicodeDecodeError) as exc:
            raise DecisionRowsError(
                f"{rel}: unreadable or not UTF-8 ({type(exc).__name__})"
            ) from exc
        shards.append(Shard(name, rel, text, parse_shard(rel, text)))
    return shards


def live_rows(live_text: str, live_name: str) -> list[DecisionRow]:
    rows: list[DecisionRow] = []
    for number, raw in enumerate(live_text.split("\n"), start=1):
        line = raw.rstrip("\r")
        match = ROW.match(line.strip())
        if match:
            rows.append(
                DecisionRow(
                    f"{match[1]}{match[2]}",
                    int(match[1]),
                    match[2],
                    match[3],
                    match[4],
                    line,
                    live_name,
                    number,
                )
            )
    return rows


def rows_from_text(
    root: Path, live_text: str, live_name: str = LIVE_REL, check_unpointed: bool = True
) -> list[DecisionRow]:
    """Live rows in file order, then shard rows in shard-name order; a live/shard or shard/shard duplicate is an error."""
    rows = live_rows(live_text, live_name)
    live_ids = {m[1] for m in (LOOSE_ID.match(s.strip()) for s in live_text.split("\n")) if m}
    first_seen = {row.ident: live_name for row in rows}
    for shard in load_shards(root, live_text, check_unpointed):
        for row in shard.rows:
            if row.ident in live_ids or row.ident in first_seen:
                other = first_seen.get(row.ident, live_name)
                raise DecisionRowsError(
                    f"{row.source}:{row.line}: decision {row.ident} is also in {other}"
                )
            first_seen[row.ident] = row.source
            rows.append(row)
    return rows


def read_rows(root: Path, live: Path | None = None) -> list[DecisionRow]:
    """Rows of `live` (default `<root>/tasks/DECISIONS_INDEX.md`) plus its shards under `<root>/tasks/archive`."""
    path = live if live is not None else root / LIVE_REL
    text = path.read_text(encoding="utf-8-sig", errors="replace")
    own = live is None or path.resolve() == (root / LIVE_REL).resolve()
    return rows_from_text(root, text, LIVE_REL if own else path.name, check_unpointed=own)


def ordered(rows: list[DecisionRow]) -> list[DecisionRow]:
    """Numeric order: (number, suffix), then source file, then line."""
    return sorted(rows, key=lambda r: (r.number, r.suffix, r.source, r.line))


def shard_row_lines(root: Path, live_text: str) -> list[str]:
    """Row lines of every validated shard (for readers that scan text, such as the newest-decisions list)."""
    return [row.line_text for shard in load_shards(root, live_text) for row in shard.rows]
