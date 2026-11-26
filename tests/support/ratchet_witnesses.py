"""Frozen source evidence for C13 and C25. Classifications remain in their registries."""

from __future__ import annotations

import argparse
import json
import os
import shutil
import stat
import sys
import tempfile
from collections import Counter, defaultdict
from collections.abc import Iterable
from dataclasses import dataclass
from hashlib import sha256
from itertools import batched
from pathlib import Path
from typing import Any

from tests.support import ast_bindings, language_table_scan, le_cap_inventory, le_cap_scan

SLICE_SIZE = 100  # Review scheduling only. Every occurrence is emitted.
# Digest prefix and manifest status of a row whose read has no single proven binding. Such a row
# is frozen with its refusal and the digest of every candidate, so any new refused row, or a
# changed refusal or candidate, fails the gate; it is reviewed by hand, never resolved by a guess.
REFUSED = "refused: "
# Derived, not a second literal: a module-level one-word string would join the C25 census.
REFUSED_STATUS = REFUSED.removesuffix(": ")


@dataclass(frozen=True)
class Witness:
    key: str
    ordinal: int
    line: int
    entries: int | None
    digest: str

    @property
    def identity(self) -> tuple[str, int]:
        return self.key, self.ordinal

    @property
    def refused(self) -> bool:
        return self.digest.startswith(REFUSED)


def _json(value: object) -> str:
    return json.dumps(value, ensure_ascii=True, sort_keys=True, separators=(",", ":"))


def _digest(value: object) -> str:
    return sha256(_json(value).encode("ascii")).hexdigest()


class WitnessError(AssertionError):
    """A source witness gate failed. Raised explicitly, so ``python -O`` cannot skip a gate."""


class UnboundOwnerError(WitnessError):
    """A reviewed site reads a name that no binding form of its module defines."""


def _require(condition: bool, message: str) -> None:
    if not condition:
        raise WitnessError(message)


def _witness_digest(
    key: str,
    line: int,
    unbound: tuple[str, ...],
    refusals: tuple[ast_bindings.Refusal, ...],
    payload: object,
) -> str:
    """Digest of a proven row, or the refusal text plus candidate digest of a refused one.

    A name nothing binds is a source defect (Python raises ``NameError``), so it fails here
    instead of becoming a reviewable refused row.
    """
    described = {refusal.name for refusal in refusals}
    missing = [name for name in unbound if name not in described]
    unbound_names = [refusal.name for refusal in refusals if refusal.form == "unbound"]
    if missing or unbound_names:
        raise UnboundOwnerError(
            f"unbound owner(s) {[*missing, *unbound_names]} for {key} (line {line})"
        )
    if not refusals:
        return _digest(payload)
    # Line numbers stay out of the frozen text, as for every witness; the manifest row carries the
    # read's line and ``describe`` the binding line in failure messages.
    reasons = "; ".join(f"{refusal.name}: {refusal.form}" for refusal in refusals)
    return f"{REFUSED}{reasons} {_digest(payload)}"


def refused_rows(rows: Iterable[Witness]) -> list[str]:
    """``key#ordinal line N: refusal`` for every refused witness, for failure messages."""
    return [
        f"{row.key}#{row.ordinal} line {row.line}: {row.digest[len(REFUSED) :]}"
        for row in rows
        if row.refused
    ]


def cap_witnesses(caps: Iterable[le_cap_scan.Cap]) -> list[Witness]:
    rows = []
    for cap in caps:
        digest = _witness_digest(
            cap.key, cap.line, cap.unbound, cap.refusals, (cap.call, cap.binding_evidence)
        )
        rows.append(Witness(cap.key, 1, cap.line, None, digest))
    return rows


def table_witnesses(occurrences: Iterable[language_table_scan.TableOccurrence]) -> list[Witness]:
    seen: Counter[str] = Counter()
    rows = []
    for hit in occurrences:
        key = f"{hit.table.file}::{hit.table.name}"
        seen[key] += 1
        # A statement that reads no bound name keeps its statement-only digest, so a digest moves
        # only when the statement or an owner it reads moves.
        payload = (hit.statement, hit.binding_evidence) if hit.binding_evidence else hit.statement
        digest = _witness_digest(key, hit.line, hit.unbound, hit.refusals, payload)
        rows.append(Witness(key, seen[key], hit.line, hit.table.entries, digest))
    return rows


def load_manifest() -> dict[str, Any]:
    path = Path(__file__).resolve().parents[2] / "tasks" / "R3_T93_RATCHET_SLICES.json"
    document: dict[str, Any] = json.loads(path.read_text(encoding="utf-8"))
    return document


def manifest_witnesses(document: dict[str, Any], cluster: str) -> list[Witness]:
    """Read live witnesses. A dead row has no source occurrence."""
    _require(document["schema"] == "ratchet-source-witnesses-v1", "unknown manifest schema")
    rows = []
    for review_slice in document["slices"]:
        if review_slice["cluster"] != cluster:
            continue
        for key, ordinal, line, entries, digest, status, _ in review_slice["rows"]:
            if status == "dead":
                _require((ordinal, line, entries, digest) == (None, None, None, None), key)
                continue
            _require(type(ordinal) is int and ordinal > 0 and type(line) is int and line > 0, key)
            _require(isinstance(digest, str), key)
            # A refused row is frozen only under the refused status, and only refused rows are.
            _require((status == REFUSED_STATUS) == digest.startswith(REFUSED), key)
            _require(
                (cluster == "C13" and entries is None)
                or (cluster == "C25" and type(entries) is int and entries > 0),
                key,
            )
            rows.append(Witness(key, ordinal, line, entries, digest))
    return rows


def assert_source_witnesses(found: Iterable[Witness], frozen: Iterable[Witness]) -> None:
    """Compare every occurrence, excluding line numbers used only to navigate source."""

    def indexed(rows: Iterable[Witness]) -> dict[tuple[str, int], tuple[int | None, str]]:
        result = {}
        for row in rows:
            _require(row.identity not in result, f"duplicate source witness: {row.identity!r}")
            result[row.identity] = (row.entries, row.digest)
        return result

    found = list(found)
    actual = indexed(found)
    expected = indexed(frozen)
    # A refused row that the frozen manifest does not hold verbatim is named with its file, line,
    # name and form before the generic missing or changed failure.
    new_refusals = refused_rows(
        row for row in found if expected.get(row.identity) != (row.entries, row.digest)
    )
    _require(
        not new_refusals,
        f"refused source witness(es) ({len(new_refusals)}): {new_refusals[:5]}",
    )
    missing = actual.keys() - expected.keys()
    _require(not missing, f"missing source witness(es) ({len(missing)}): {sorted(missing)[:5]}")
    dead = expected.keys() - actual.keys()
    _require(not dead, f"stale source witness(es) ({len(dead)}): {sorted(dead)[:5]}")
    changed = sorted(key for key, value in actual.items() if value != expected[key])
    _require(not changed, f"changed source witness(es) ({len(changed)}): {changed[:5]}")


def _groups_for(cluster: str, key: str, status: str) -> str:
    path = key.split("::", 1)[0]
    if cluster == "C13":
        if status != "unregistered":
            return "4B-existing"
        return "4B-config" if path == "image_correction/config.py" else "4B-runtime"
    if path.startswith("scripts/") and status != "unchanged":
        return "4C-scripts"
    if path.startswith("src/") and status != "unchanged":
        return "4C-runtime"
    if status == "unchanged":
        return "4C-existing"
    if path.startswith("tests/"):
        return "4D-tests"
    if path.startswith("tools/"):
        return "4D-workflow-tests" if "tests" in Path(path).parts else "4D-tools"
    return "4D-other"


def build_manifest(
    caps: Iterable[le_cap_scan.Cap],
    tables: Iterable[language_table_scan.TableOccurrence],
    cap_registry: dict[str, Any],
    table_registry: dict[str, Any],
) -> dict[str, Any]:
    """Partition the live and old-only rows without proposing new classifications."""
    caps = list(caps)
    cap_rows = {row["key"]: row for row in cap_registry["rows"]}
    _require(len(cap_rows) == len(cap_registry["rows"]), "duplicate C13 registry key")
    table_rows = {f"{row['file']}::{row['name']}": row for row in table_registry["tables"]}
    _require(len(table_rows) == len(table_registry["tables"]), "duplicate C25 registry key")
    cap_changed = {
        row.key
        for row in caps
        if row.key in cap_rows
        and (row.file, row.scope, row.field, row.value, row.bounds)
        != tuple(
            cap_rows[row.key][field] for field in ("file", "scope", "field", "value", "bounds")
        )
    }
    reasons = sorted(
        {(row["class"], row["reason"]) for row in cap_rows.values()}
        | {
            (row["class"], table_registry["reasons"].get(row["reason"], row["reason"]))
            for row in table_rows.values()
        }
    )
    reason_id = {reason: index for index, reason in enumerate(reasons, start=1)}
    queues: dict[str, list[tuple[Any, ...]]] = defaultdict(list)
    clusters: dict[str, str] = {}

    def append(cluster: str, status: str, witness: Witness | None, key: str) -> None:
        prior = (cap_rows if cluster == "C13" else table_rows).get(key)
        reason = None
        if prior is not None:
            description = prior["reason"]
            if cluster == "C25":
                description = table_registry["reasons"].get(description, description)
            reason = reason_id[(prior["class"], description)]
        group = _groups_for(cluster, key, status)
        clusters[group] = cluster
        if witness is not None and witness.refused:
            # The slice still follows the registry status; the row shows it is refused.
            status = REFUSED_STATUS
        site: tuple[int | None, int | None, int | None, str | None] = (None, None, None, None)
        if witness is not None:
            site = (witness.ordinal, witness.line, witness.entries, witness.digest)
        queues[group].append((key, *site, status, reason))

    for cluster, live, registry in (
        ("C13", cap_witnesses(caps), cap_rows),
        ("C25", table_witnesses(tables), table_rows),
    ):
        found = set()
        for witness in live:
            key = witness.key
            found.add(key)
            status = "unregistered"
            if key in registry:
                changed = (
                    key in cap_changed
                    if cluster == "C13"
                    else witness.entries != registry[key]["entries"]
                )
                status = "changed" if changed else "unchanged"
            append(cluster, status, witness, key)
        for key in registry.keys() - found:
            append(cluster, "dead", None, key)

    slices = [
        {"id": f"{group}-{number:02d}", "cluster": clusters[group], "rows": rows}
        for group, queue in sorted(queues.items())
        for number, rows in enumerate(
            batched(sorted(queue, key=lambda row: (row[0], row[1] or 0)), SLICE_SIZE), start=1
        )
    ]
    return {"schema": "ratchet-source-witnesses-v1", "reasons": reasons, "slices": slices}


def render_manifest(document: dict[str, Any]) -> str:
    """Keep diffs local to a witness row and its reason index."""
    lines = ["{", f'  "schema": {_json(document["schema"])},', '  "reasons": [']
    lines.append(",\n".join(f"    {_json(reason)}" for reason in document["reasons"]))
    lines.extend(("  ],", '  "slices": ['))
    slices = []
    for review_slice in document["slices"]:
        header = (
            f'    {{"id": {_json(review_slice["id"])}, '
            f'"cluster": {_json(review_slice["cluster"])}, "rows": ['
        )
        rows = ",\n".join(f"      {_json(row)}" for row in review_slice["rows"])
        slices.append(f"{header}\n{rows}\n    ]}}")
    lines.extend((",\n".join(slices), "  ]", "}", ""))
    return "\n".join(lines)


def write_manifest_file(rendered: str, root: Path, output: Path) -> Path:
    """Write the rendered bytes to ``output`` (relative to ``root``) and return the written path.

    The target is resolved first, so a ``..`` segment or a link or junction that leaves the root is
    refused before anything is written. The parent directory must already exist. The bytes go to a
    fresh sibling file that then replaces the directory entry, so an existing hard link to a file
    elsewhere keeps its old content instead of being written through.
    """
    base = root.resolve()
    target = (base / output).resolve()
    if not target.is_relative_to(base):
        raise WitnessError(f"output path {output} resolves outside the root {base}")
    descriptor, temporary_name = tempfile.mkstemp(
        dir=target.parent, prefix=f".{target.name}.", suffix=".tmp"
    )
    temporary = Path(temporary_name)
    try:
        with os.fdopen(descriptor, "wb") as handle:
            handle.write(rendered.encode("ascii"))
        if target.exists():
            shutil.copymode(target, temporary)
        else:
            temporary.chmod(0o644)
        os.replace(temporary, target)
    except BaseException:
        _discard(temporary)
        raise
    return target


def _discard(path: Path) -> None:
    """Remove a temporary file; the mode copied from a read-only target blocks that on Windows."""
    try:
        path.unlink(missing_ok=True)
    except PermissionError:
        path.chmod(stat.S_IREAD | stat.S_IWRITE)
        path.unlink(missing_ok=True)


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path, help="repository root to read")
    parser.add_argument(
        "--output",
        type=Path,
        help="write the manifest to this path inside the root instead of standard output",
    )
    args = parser.parse_args(argv)
    root = args.root.resolve()
    table_registry = json.loads(
        (root / "tests/fixtures/language_table_registry.json").read_text(encoding="utf-8")
    )
    document = build_manifest(
        le_cap_scan.scan(root / "src"),
        language_table_scan.scan_language_occurrences(root),
        le_cap_inventory.load(root / "tests/support/le_cap_inventory.json"),
        table_registry,
    )
    rendered = render_manifest(document)
    if args.output is None:
        sys.stdout.buffer.write(rendered.encode("ascii"))
    else:
        write_manifest_file(rendered, root, args.output)


if __name__ == "__main__":
    main()
