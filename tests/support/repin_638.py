"""Rebuild a pinned branch-tree identity payload from the current one (decision 638, test-only).

``tests/fixtures/repin_638.json`` lists, per pinned profile or composition, the exact moves
between the current identity payload and the payload the A2 (``cbebd5be``) or A1
(``eba0ce82``) tree pinned: leaves a later commit made required (stripped by pattern, minus the
row's ``keep``) and retired keys (restored with their witness values). Every move names its
commit and reason; a strip count or a restore target that does not match fails loudly, so the
re-pin can never absorb an unexplained change. These values never reach RuntimeSettings.
"""

from __future__ import annotations

import copy
import json
from pathlib import Path
from typing import Any

FIXTURE: dict[str, Any] = json.loads(
    (Path(__file__).resolve().parents[1] / "fixtures/repin_638.json").read_text(encoding="utf-8")
)


_ABSENT = object()


def repin_row(target: str, key: str, fixture: dict[str, Any] | None = None) -> dict[str, Any]:
    """The one row for ``target`` (``a1`` or ``a2``) and a profile path or composition key."""
    document = FIXTURE if fixture is None else fixture
    found = [row for row in document["rows"] if row["target"] == target and row["key"] == key]
    if len(found) != 1:
        raise ValueError(f"no single decision-638 row for {target} {key}: {len(found)}")
    return found[0]


def _expand(payload: Any, parts: list[str]) -> list[list[str]]:
    if not parts:
        return [[]]
    if not isinstance(payload, dict):
        return []
    head, rest = parts[0], parts[1:]
    keys = sorted(payload) if head == "*" else ([head] if head in payload else [])
    return [[key, *tail] for key in keys for tail in _expand(payload[key], rest)]


def _parent(payload: dict[str, Any], parts: list[str]) -> dict[str, Any]:
    node: Any = payload
    for part in parts[:-1]:
        if not isinstance(node, dict) or part not in node:
            raise ValueError(f"decision-638 path has no parent: {'.'.join(parts)}")
        node = node[part]
    if not isinstance(node, dict):
        raise ValueError(f"decision-638 parent is not a mapping: {'.'.join(parts)}")
    return node


def strip_638(
    payload: dict[str, Any], target: str, key: str, fixture: dict[str, Any] | None = None
) -> dict[str, Any]:
    """Return a copy without the ``cd343b60`` leaves the row strips (no retired key restored).

    The pre-existing history chains restore the A1 and A2 retired keys themselves, so they
    continue from this payload; ``pre_638`` adds the restores for a single branch-tree pin.
    """
    document = FIXTURE if fixture is None else fixture
    return _strip(payload, repin_row(target, key, document), document, f"{target} {key}")


def _strip(
    payload: dict[str, Any], row: dict[str, Any], document: dict[str, Any], label: str
) -> dict[str, Any]:
    # Deleting keys keeps the order of every other key, so this also serves ordered dumps.
    result = copy.deepcopy(payload)
    keep = set(row["keep"])
    matched = [
        path for entry in document["strip"] for path in _expand(result, entry["pattern"].split("."))
    ]
    dotted = {".".join(path) for path in matched}
    if not keep <= dotted:
        raise ValueError(f"decision-638 keep names no stripped leaf: {sorted(keep - dotted)}")
    stripped = [path for path in matched if ".".join(path) not in keep]
    if len(stripped) != row["strip_count"]:
        raise ValueError(
            f"decision-638 strip count for {label}: {len(stripped)} != {row['strip_count']}"
        )
    for path in stripped:
        del _parent(result, path)[path[-1]]
    return result


def pre_638(
    payload: dict[str, Any], target: str, key: str, fixture: dict[str, Any] | None = None
) -> dict[str, Any]:
    """Return a copy of ``payload`` as the ``target`` tree pinned it; never mutates the input."""
    document = FIXTURE if fixture is None else fixture
    row = repin_row(target, key, document)
    result = strip_638(payload, target, key, document)
    for name in row["restore"]:
        witness = document["restore"][name]
        parts = name.split(".")
        parent = _parent(result, parts)
        if parts[-1] in parent:
            raise ValueError(f"decision-638 restore target is still present: {name}")
        parent[parts[-1]] = copy.deepcopy(witness["value"])
    return result


def pre_638_all(
    payload: dict[str, Any],
    key: str,
    base_key: str | None = None,
    fixture: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Return ``payload`` as it was before ``cd343b60`` and both audit-fix branches (decision 645).

    The pin of ``test_qualification_profile_migration`` predates all three moves, so the row's
    strip (``cd343b60``) is applied once and the A1 and A2 retired keys are both restored. The
    A1 row of ``key`` supplies the strip and the A2-retired keys; the A2 row of ``base_key``
    (the profile a composition is built on; default ``key``) supplies the A1-retired keys. The two
    restore lists must be disjoint and every target absent, so nothing is restored twice.
    """
    document = FIXTURE if fixture is None else fixture
    first = repin_row("a1", key, document)
    second = repin_row("a2", key if base_key is None else base_key, document)
    names = [*first["restore"], *second["restore"]]
    if len(set(names)) != len(names):
        raise ValueError(f"decision-645 restore lists overlap for {key}")
    result = strip_638(payload, "a1", key, document)
    section = document["composition_restore"]
    skipped = section["no_restore"]
    for name in names:
        parts = name.split(".")
        if name == skipped["path"] and key in skipped["keys"]:
            # The old tree had no such block either: only when the whole block is absent now.
            block = skipped["needs_absent"].split(".")
            if block[-1] in _parent(result, block):
                raise ValueError(f"decision-648 skipped leaf's block is present: {name}")
            continue
        parent = _parent(result, parts)
        if parts[-1] in parent:
            raise ValueError(f"decision-645 restore target is still present: {name}")
        parent[parts[-1]] = copy.deepcopy(document["restore"][name]["value"])
    # A composition applying the merged-concepts overlay also carried the retired concepts block
    # (``eba0ce82``); the witness leaves are the ones the cd343b60^ tree dumped for its profile.
    if key in section["keys"]:
        parts = section["path"].split(".")
        parent = _parent(result, parts)
        if parts[-1] in parent:
            raise ValueError(f"decision-648 restore target is still present: {section['path']}")
        parent[parts[-1]] = copy.deepcopy(section["witness"][key.split("+")[0]])
    return result


def pre_638_authorization(data: bytes, fixture: dict[str, Any] | None = None) -> bytes:
    """Canonical authorization bytes without the listed ``cd343b60`` leaves (values checked)."""
    document = FIXTURE if fixture is None else fixture
    payload = json.loads(data)
    for item in document["authorization_strip"]:
        parts = item["path"].split(".")
        parent = _parent(payload, parts)
        leaf = parent.get(parts[-1], _ABSENT)
        # Type too: ``False == 0`` must not pass as the witness.
        if type(leaf) is not type(item["value"]) or leaf != item["value"]:
            raise ValueError(f"decision-638 authorization leaf is not its witness: {item['path']}")
        del parent[parts[-1]]
    return json.dumps(
        payload, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False
    ).encode()


def stack_row(stack: str, variant: str, fixture: dict[str, Any] | None = None) -> dict[str, Any]:
    """The one stack row for a ``test_call_limit_null.STACKS`` name and dump variant."""
    document = FIXTURE if fixture is None else fixture
    found = [r for r in document["stacks"] if r["stack"] == stack and r["variant"] == variant]
    if len(found) != 1:
        raise ValueError(f"no single decision-638 stack row for {stack} {variant}: {len(found)}")
    return found[0]


def pre_638_stack(
    dump: dict[str, Any], stack: str, variant: str, fixture: dict[str, Any] | None = None
) -> dict[str, Any]:
    """Return a copy of an ordered ``model_dump`` as the A1 tree dumped it (key order kept).

    The strip is the profile rows' one; each ``stack_restore`` key is inserted right after its
    ``after`` sibling (``None``: first), because these pins hash ``json.dumps`` without
    ``sort_keys``. A missing anchor or a key still present is refused.
    """
    document = FIXTURE if fixture is None else fixture
    result = _strip(dump, stack_row(stack, variant, document), document, f"{stack} {variant}")
    for item in document["stack_restore"]:
        name, after = item["path"], item["after"]
        parts = name.split(".")
        parent = _parent(result, parts)
        if parts[-1] in parent:
            raise ValueError(f"decision-638 restore target is still present: {name}")
        if after is not None and after not in parent:
            raise ValueError(f"decision-638 restore anchor is absent: {name} after {after}")
        value = copy.deepcopy(document["restore"][name]["value"])
        if "item_order" in item:
            # The witness is stored sorted; the dump kept each element's field order.
            order = item["item_order"]
            if any(set(element) != set(order) for element in value):
                raise ValueError(f"decision-638 item_order does not fit {name}")
            value = [{key: element[key] for key in order} for element in value]
        entries = list(parent.items())
        index = 0 if after is None else [key for key, _ in entries].index(after) + 1
        entries.insert(index, (parts[-1], value))
        parent.clear()
        parent.update(entries)
    return result
