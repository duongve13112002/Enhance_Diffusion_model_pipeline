"""Decision-712 edit second-reader measurement set: load, verify, score (R-261; dec. 712, 717).

The frozen 45-row edit-instruction set (``tests/fixtures/edit712/edit-set-v1.json``) is read only
through ``load_set``, which refuses any byte that differs from the pinned SHA-256, any row whose
entity span is not the exact code point slice of its instruction and any call cap that is not
rows x calls per row. ``score`` decides each labelled entity from the requested-keyword outcome of
a job and applies the decision-717 pass bar (``PASS_BAR_717``, artifact-bound; the command line
cannot soften it and ``score`` flags and echoes any other bar). ``calls_used`` is read from the
window ledger, never typed in. No word, script or language rule is read.

Entity labels: ``wanted`` and ``kept`` must be requested; ``excluded`` (negated, removed or
replaced) and ``deictic`` must never be requested. The pass bar of decision 712 is 0 excluded or
deictic entities requested and an entity accuracy at or above the threshold, both read from the
final stage evidence of the edit path (the requested keywords), never from a text-only replay.

This module makes no provider call, no network call and uses no GPU. The live run (45 rows, at most
135 Haiku calls in window ``c11-edit712``) is ``not_run`` until both reviews pass and the user
gives the go with the call count (decision 717); its driver is not part of this file.

``plan`` (default) verifies the frozen set and prints the row, entity and call counts; ``score``
reads ``--outcomes`` (JSON ``{"<row id>": {"requested": ["<entity text>", ...]}}``) and the call
count of ``--runtime-profile``'s ledger, writes nothing and exits 0 only on ``passes_717_bar``.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Any, Final

if TYPE_CHECKING:
    from image_correction.claude_settings import ClaudeLedgerSettings

# Artifact-bound: the pinned identity of the frozen set (the user-approved draft, decision 717).
# The file's own ``status`` label still says ``draft_not_frozen``: its bytes are the approved ones
# and are frozen by this hash, not by that label.
FROZEN_SET_SHA256: Final = "111e745894fd8e11e35d4c9352c67bd46d9e1bdcee2701043e6c1174484240c8"
FROZEN_SET_PATH: Final = "tests/fixtures/edit712/edit-set-v1.json"
# Protocol-bound: the ledger states that hold a call against the cap (it may have been billed).
SPEND_STATES: Final = frozenset({"succeeded", "ambiguous", "reserved", "dispatch_started"})


@dataclass(frozen=True, slots=True)
class PassBar:
    max_admitted_excluded: int
    min_entity_accuracy: float


# Artifact-bound: the pass bar the user approved in decision 717 (0 excluded or deictic items
# admitted, at least 90% of the entities correct). Any other bar passed to ``score`` is an
# override, flagged in the report (``matches_717_bar``) and never the 717 pass.
PASS_BAR_717: Final = PassBar(max_admitted_excluded=0, min_entity_accuracy=0.9)
# Protocol-bound: the closed label vocabulary of the set.
REQUESTED_LABELS: Final = frozenset({"wanted", "kept"})
NEVER_REQUESTED_LABELS: Final = frozenset({"excluded", "deictic"})


class Edit712Error(RuntimeError):
    """The set, its binding or an outcome table is not what the measurement needs."""


@dataclass(frozen=True, slots=True)
class Entity:
    text: str
    label: str
    start: int
    end: int
    expect_request: bool
    count: int | None


@dataclass(frozen=True, slots=True)
class Row:
    row_id: str
    instruction: str
    entities: tuple[Entity, ...]


@dataclass(frozen=True, slots=True)
class FrozenEditSet:
    sha256: str
    window: str
    calls_per_row: int
    call_cap: int
    rows: tuple[Row, ...]


def _entity(raw: Any, instruction: str, row_id: str) -> Entity:
    if not isinstance(raw, dict):
        raise Edit712Error(f"{row_id}: an entity is an object")
    text, label = raw.get("text"), raw.get("label")
    start, end = raw.get("start"), raw.get("end")
    expect = raw.get("expect_request")
    count = raw.get("count")
    if (
        not isinstance(text, str)
        or not text
        or label not in REQUESTED_LABELS | NEVER_REQUESTED_LABELS
        or type(start) is not int
        or type(end) is not int
        or type(expect) is not bool
        or not (count is None or type(count) is int)
    ):
        raise Edit712Error(f"{row_id}: an entity is malformed")
    if instruction[start:end] != text or not 0 <= start < end <= len(instruction):
        raise Edit712Error(f"{row_id}: entity span is not the exact slice {text!r}")
    if expect != (label in REQUESTED_LABELS):
        raise Edit712Error(f"{row_id}: expect_request contradicts the label {label}")
    return Entity(text, label, start, end, expect, count)


def parse_set(data: bytes) -> FrozenEditSet:
    """Parse and validate the set bytes; ``load_set`` adds the digest binding."""

    try:
        document = json.loads(data.decode("utf-8"))
    except (UnicodeDecodeError, ValueError) as error:
        raise Edit712Error("the edit set is not UTF-8 JSON") from error
    if not isinstance(document, dict) or not isinstance(document.get("rows"), list):
        raise Edit712Error("the edit set has no rows")
    cap = document.get("call_cap")
    window = document.get("window")
    if (
        not isinstance(cap, dict)
        or not isinstance(window, str)
        or not window
        or any(type(cap.get(key)) is not int for key in ("per_row", "rows", "total"))
    ):
        raise Edit712Error("the edit set has no call cap and window")
    rows: list[Row] = []
    for raw in document["rows"]:
        if not isinstance(raw, dict):
            raise Edit712Error("a row is an object")
        row_id, instruction, entities = raw.get("id"), raw.get("instruction"), raw.get("entities")
        if not isinstance(row_id, str) or not isinstance(instruction, str) or not entities:
            raise Edit712Error("a row needs an id, an instruction and entities")
        rows.append(
            Row(row_id, instruction, tuple(_entity(item, instruction, row_id) for item in entities))
        )
    if len({row.row_id for row in rows}) != len(rows):
        raise Edit712Error("row ids repeat")
    if cap["rows"] != len(rows) or cap["total"] != cap["per_row"] * len(rows):
        raise Edit712Error("the call cap is not rows x calls per row")
    return FrozenEditSet(
        hashlib.sha256(data).hexdigest(), window, cap["per_row"], cap["total"], tuple(rows)
    )


def load_set(root: Path, relative: str = FROZEN_SET_PATH) -> FrozenEditSet:
    """The frozen set, only when its bytes hash to the pinned digest."""

    data = (root / relative).read_bytes()
    found = hashlib.sha256(data).hexdigest()
    if found != FROZEN_SET_SHA256:
        raise Edit712Error(f"the edit set differs from its pinned sha256 ({found})")
    return parse_set(data)


def ledger_calls_used(path: Path, ledger: ClaudeLedgerSettings) -> int:
    """Calls the window ledger holds against its cap: the counter of record (decision 717).

    Read-only through the ledger's own ``mode=ro`` reader. Every reservation row is a call, so a
    planner repair (its own row) counts and a reservation that was never settled still counts.
    """

    from image_correction.claude_call_ledger import read_ledger_state_counts

    # The reader returns no rows for an absent file; a missing ledger is not a valid zero.
    if not path.is_file():
        raise Edit712Error(f"the window ledger file does not exist: {path.name}")
    counts = read_ledger_state_counts(path, ledger)
    return sum(total for (_role, state), total in counts.items() if state in SPEND_STATES)


def score(
    frozen: FrozenEditSet,
    outcomes: Mapping[str, Mapping[str, Sequence[str]]],
    *,
    calls_used: int,
    bar: PassBar,
) -> dict[str, Any]:
    """The pass-bar verdict of one complete run; every row must have an outcome.

    The report always echoes the thresholds it used and ``matches_717_bar`` says whether they are
    ``PASS_BAR_717``, so a softer bar can never read as the 717 pass; ``passes_717_bar`` is the
    only verdict to quote.
    """

    if not isinstance(outcomes, Mapping) or set(outcomes) != {row.row_id for row in frozen.rows}:
        raise Edit712Error("the outcomes must name every row exactly once")
    if type(calls_used) is not int or calls_used < 1:
        raise Edit712Error(
            "calls_used must be a ledger count of at least 1: a scored run spent no ledger call"
        )
    if calls_used > frozen.call_cap:
        raise Edit712Error("the run spent more calls than the window cap")
    correct = admitted_excluded = total = 0
    wrong: list[dict[str, str]] = []
    unlabelled: list[dict[str, str]] = []
    for row in frozen.rows:
        requested = _requested(outcomes[row.row_id], row.row_id)
        known = {entity.text for entity in row.entities}
        # A requested keyword the set does not label is reported, never dropped.
        unlabelled.extend(
            {"row": row.row_id, "keyword": text} for text in sorted(requested - known)
        )
        for entity in row.entities:
            total += 1
            asked = entity.text in requested
            if asked == entity.expect_request:
                correct += 1
                continue
            if asked and entity.label in NEVER_REQUESTED_LABELS:
                admitted_excluded += 1
            wrong.append({"row": row.row_id, "entity": entity.text, "label": entity.label})
    accuracy = correct / total
    passed = admitted_excluded <= bar.max_admitted_excluded and accuracy >= bar.min_entity_accuracy
    matches = bar == PASS_BAR_717
    # Only the pinned bytes can be the 717 set: a set parsed from other bytes is flagged here.
    pinned = frozen.sha256 == FROZEN_SET_SHA256
    return {
        "frozen_set_sha256": frozen.sha256,
        "frozen_set_pinned": pinned,
        "window": frozen.window,
        "entities": total,
        "correct": correct,
        "entity_accuracy": accuracy,
        "admitted_excluded": admitted_excluded,
        "unlabelled_requested": unlabelled,
        "calls_used": calls_used,
        "call_cap": frozen.call_cap,
        "wrong": wrong,
        "max_admitted_excluded": bar.max_admitted_excluded,
        "min_entity_accuracy": bar.min_entity_accuracy,
        "matches_717_bar": matches,
        "passed": passed,
        "passes_717_bar": passed and matches and pinned,
    }


def _requested(entry: Any, row_id: str) -> set[str]:
    """The requested keywords of one row, only from a ``requested`` list of strings.

    A missing key, a bare string (it would iterate into characters) or a non-string item is a
    refusal, never an empty or character-wise default.
    """

    if (
        not isinstance(entry, Mapping)
        or "requested" not in entry
        or not isinstance(entry["requested"], list | tuple)
        or not all(isinstance(item, str) for item in entry["requested"])
    ):
        raise Edit712Error(f"{row_id}: the outcome needs a 'requested' list of strings")
    return set(entry["requested"])


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0] if __doc__ else "")
    parser.add_argument("command", nargs="?", choices=("plan", "score"), default="plan")
    parser.add_argument("--root", type=Path, required=True, help="the project root")
    parser.add_argument("--outcomes", type=Path)
    parser.add_argument(
        "--runtime-profile",
        type=Path,
        help="the composed edit runtime profile under configs/: its Claude ledger is the "
        "counter of record for calls_used (the 717 pass bar has no command-line override)",
    )
    args = parser.parse_args(argv)
    try:
        return _run(args, parser)
    except Edit712Error as error:
        # A refusal is its own exit code (3), distinct from a failed bar (1) and a usage error (2).
        print(f"edit712: refused: {error}", file=sys.stderr)
        return 3


def _run(args: argparse.Namespace, parser: argparse.ArgumentParser) -> int:
    frozen = load_set(args.root.resolve())
    if args.command == "plan":
        entities = sum(len(row.entities) for row in frozen.rows)
        print(
            json.dumps(
                {
                    "sha256": frozen.sha256,
                    "rows": len(frozen.rows),
                    "entities": entities,
                    "window": frozen.window,
                    "call_cap": frozen.call_cap,
                    "live_run": "not_run",
                }
            )
        )
        return 0
    if args.outcomes is None or args.runtime_profile is None:
        parser.error("score needs --outcomes and --runtime-profile")
    root = args.root.resolve()
    ledger_path, ledger_settings = _window_ledger(root, args.runtime_profile, frozen)
    try:
        loaded = json.loads(args.outcomes.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, ValueError) as error:
        raise Edit712Error(
            f"the outcomes file is not readable UTF-8 JSON: {args.outcomes.name}"
        ) from error
    report = score(
        frozen,
        loaded,
        calls_used=ledger_calls_used(ledger_path, ledger_settings),
        bar=PASS_BAR_717,
    )
    # The report names the ledger it counted (relative to the root, so no machine path leaks).
    report["ledger_path"] = ledger_path.relative_to(root).as_posix()
    print(json.dumps(report, ensure_ascii=False, indent=1))
    return 0 if report["passes_717_bar"] else 1


def _window_ledger(
    root: Path, profile: Path, frozen: FrozenEditSet
) -> tuple[Path, ClaudeLedgerSettings]:
    """The profile's Claude ledger, only when it is the set's own window inside the root."""

    from image_correction.config import load_runtime_settings

    claude = load_runtime_settings(profile, root).settings.claude
    if claude is None:
        raise Edit712Error("the runtime profile has no claude block, so no ledger counts calls")
    path = (root / claude.ledger.path).resolve()
    if not path.is_relative_to(root) or path.stem != frozen.window:
        raise Edit712Error(f"the profile's ledger is not the inside window {frozen.window}")
    return path, claude.ledger


if __name__ == "__main__":
    sys.exit(main())
