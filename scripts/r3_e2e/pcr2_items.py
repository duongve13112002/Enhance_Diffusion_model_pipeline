"""The R3-PCR2-MEASURE item set: spec, frozen item file, pool replay, verdicts and the report.

Decisions 450-452. Twenty single-keyword items (a prompt, the keyword the planner would hand to
route A, its span in the prompt and a gold label) are judged by two guard prompts
(``concept_select_guard_pc_r1`` and the unmeasured ``pc_r2``) so the two can be compared with the
same ground truth.

Gold source, stated honestly: ``evaluation-data/r3-a0/kb-keyword-map-v1.json`` as confirmed by the
PM (a mirror of the user's cases II.1-II.13 and of the PM-drafted, user-approved extra cases IV).
It is not a user-labelled set, and the keywords and spans are hand-frozen from those prompts, not
planner output.

Two files:

* ``evaluation-data/r3-pcr2/item-spec-v1.json``: the hand-written spec (prompts, keywords, gold as
  folder names, ``context_dependent``).
* ``evaluation-data/r3-pcr2/items-v1.json``: the FROZEN item file ``build-items`` writes from the
  spec plus one live ``concept-pool-v1`` pool per distinct keyword. ``judge`` reads only this file,
  pinned by its SHA-256, and replays the pools (a labelled replay, never a double of the provider).

Pure functions and data classes only: no network, no key, no model.
"""

from __future__ import annotations

import hashlib
import json
import re
import statistics
from collections import Counter
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any, Final

from image_correction.concept_pool_client import ConceptPoolClientError
from image_correction.concept_pool_contracts import (
    ConceptPoolIdentity,
    ConceptPoolRequest,
    ConceptPoolResponse,
    PoolConceptWire,
    PoolSettingsWire,
    ok_pool_response,
)

if __package__:
    from .tool_config import ToolError, strict_json
else:
    from tool_config import ToolError, strict_json

# Protocol-bound: the two schema names and the closed item kinds of the files.
SPEC_SCHEMA: Final = "r3-pcr2-item-spec-v1"
ITEMS_SCHEMA: Final = "r3-pcr2-items-v1"
RUN_SCHEMA: Final = "r3-pcr2-run-v1"
KIND_POSITIVE: Final = "positive"
KIND_OPTIONAL: Final = "optional"
KIND_NEGATIVE: Final = "negative"
KINDS: Final = (KIND_POSITIVE, KIND_OPTIONAL, KIND_NEGATIVE)
# Safety-bound: a spec or item file larger than this is refused, never cut.
MAX_FILE_BYTES: Final = 4 * 1024 * 1024
# Protocol-bound: the verdict vocabulary of one judged item.
CORRECT: Final = "correct"
TOLERATED: Final = "tolerated"
FALSE_PICK: Final = "false_pick"
FALSE_REJECT: Final = "false_reject"
AMBIGUOUS: Final = "ambiguous"
REPLY_INVALID_VERDICT: Final = "reply_invalid"
NOT_JUDGED: Final = "not_judged"
VERDICTS: Final = (
    CORRECT,
    TOLERATED,
    FALSE_PICK,
    FALSE_REJECT,
    AMBIGUOUS,
    REPLY_INVALID_VERDICT,
    NOT_JUDGED,
)
# Protocol-bound: the stage outcomes the verdict reads (``generation_concept_selection``).
_OUTCOME_PICKED: Final = "picked"
_OUTCOME_NONE: Final = "picked_none"
_OUTCOME_POOL_EMPTY: Final = "pool_empty"
_OUTCOME_AMBIGUOUS: Final = "pick_ambiguous"
_OUTCOME_REPLY_INVALID: Final = "reply_invalid"

_ITEM_ID = re.compile(r"pcr2-\d{2}")
_CONCEPT_ID = re.compile(r"concept-[0-9a-f]{16}")
_SHA256 = re.compile(r"[0-9a-f]{64}")
_SPEC_KEYS = {
    "schema",
    "gold_source",
    "kind_vocabulary",
    "context_dependent_vocabulary",
    "concepts",
    "items",
}
_SPEC_ITEM_KEYS = {
    "item_id",
    "case",
    "prompt",
    "keyword",
    "occurrence",
    "kind",
    "accepted",
    "tolerated",
    "context_dependent",
}
_ITEMS_KEYS = {"schema", "spec_sha256", "gold_source", "concepts", "pools", "items"}
_ITEM_KEYS = {
    "item_id",
    "case",
    "prompt",
    "prompt_sha256",
    "keyword",
    "start",
    "end",
    "kind",
    "accepted",
    "tolerated",
    "context_dependent",
}
_POOL_KEYS = {
    "identity",
    "settings",
    "restoration",
    "restored_text",
    "pool",
    "live_query_sha256",
    "live_pool_sha256",
}


@dataclass(frozen=True, slots=True)
class SpecItem:
    """One hand-written item; ``accepted`` and ``tolerated`` are catalogue folder names."""

    item_id: str
    case: str
    prompt: str
    keyword: str
    start: int
    end: int
    kind: str
    accepted: tuple[str, ...]
    tolerated: tuple[str, ...]
    context_dependent: bool


@dataclass(frozen=True, slots=True)
class Spec:
    gold_source: str
    concepts: Mapping[str, str]
    items: tuple[SpecItem, ...]


@dataclass(frozen=True, slots=True)
class Item:
    """One frozen item; ``accepted`` and ``tolerated`` are concept ids."""

    item_id: str
    case: str
    prompt: str
    prompt_sha256: str
    keyword: str
    start: int
    end: int
    kind: str
    accepted: tuple[str, ...]
    tolerated: tuple[str, ...]
    context_dependent: bool

    @property
    def gated(self) -> bool:
        """An optional item is measured and reported but never counts toward accuracy."""

        return self.kind != KIND_OPTIONAL


@dataclass(frozen=True, slots=True)
class FrozenPool:
    """What a live pool said for one keyword (everything but the job-bound digest and timing)."""

    identity: ConceptPoolIdentity
    settings: PoolSettingsWire
    restoration: str
    restored_text: str | None
    concepts: tuple[PoolConceptWire, ...]
    live_query_sha256: str
    live_pool_sha256: str


@dataclass(frozen=True, slots=True)
class ItemSet:
    sha256: str
    spec_sha256: str
    gold_source: str
    concepts: Mapping[str, str]
    pools: Mapping[str, FrozenPool]
    items: tuple[Item, ...]


def sha256_hex(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _document(data: bytes, keys: set[str], schema: str) -> dict[str, Any]:
    if len(data) > MAX_FILE_BYTES:
        raise ToolError("file_too_large")
    document = strict_json(data)
    if not isinstance(document, dict) or set(document) != keys or document["schema"] != schema:
        raise ToolError("wrong_file_shape")
    return document


def _string_tuple(value: Any) -> tuple[str, ...]:
    if not isinstance(value, list) or not all(isinstance(entry, str) for entry in value):
        raise ToolError("wrong_item_shape")
    if len(set(value)) != len(value):
        raise ToolError("repeated_label")
    return tuple(value)


def _span(prompt: str, keyword: str, occurrence: int) -> tuple[int, int]:
    start = -1
    for _ in range(occurrence + 1):
        start = prompt.find(keyword, start + 1)
        if start == -1:
            raise ToolError("keyword_not_in_prompt")
    return start, start + len(keyword)


def parse_spec(data: bytes) -> Spec:
    """The spec with every rule checked: kinds, labels, spans, unique ids."""

    document = _document(data, _SPEC_KEYS, SPEC_SCHEMA)
    concepts = document["concepts"]
    if (
        not isinstance(document["gold_source"], str)
        or not isinstance(concepts, dict)
        or not concepts
        or not all(
            isinstance(folder, str) and isinstance(value, str) and _CONCEPT_ID.fullmatch(value)
            for folder, value in concepts.items()
        )
        or len(set(concepts.values())) != len(concepts)
        or not isinstance(document["items"], list)
        or not document["items"]
    ):
        raise ToolError("wrong_file_shape")
    items: list[SpecItem] = []
    for entry in document["items"]:
        if not isinstance(entry, dict) or set(entry) != _SPEC_ITEM_KEYS:
            raise ToolError("wrong_item_shape")
        occurrence = entry["occurrence"]
        accepted = _string_tuple(entry["accepted"])
        tolerated = _string_tuple(entry["tolerated"])
        if (
            not isinstance(entry["item_id"], str)
            or not _ITEM_ID.fullmatch(entry["item_id"])
            or not all(isinstance(entry[key], str) and entry[key] for key in ("case", "prompt"))
            or not isinstance(entry["keyword"], str)
            or not entry["keyword"].strip()
            or not isinstance(occurrence, int)
            or isinstance(occurrence, bool)
            or occurrence < 0
            or entry["kind"] not in KINDS
            or not isinstance(entry["context_dependent"], bool)
            or not set(accepted) | set(tolerated) <= set(concepts)
            or set(accepted) & set(tolerated)
        ):
            raise ToolError("wrong_item_shape")
        kind = entry["kind"]
        if (kind == KIND_POSITIVE) != bool(accepted) or (kind == KIND_NEGATIVE and tolerated):
            raise ToolError("kind_disagrees_with_gold")
        start, end = _span(entry["prompt"], entry["keyword"], occurrence)
        items.append(
            SpecItem(
                entry["item_id"],
                entry["case"],
                entry["prompt"],
                entry["keyword"],
                start,
                end,
                kind,
                accepted,
                tolerated,
                entry["context_dependent"],
            )
        )
    if len({item.item_id for item in items}) != len(items):
        raise ToolError("repeated_item")
    return Spec(document["gold_source"], dict(concepts), tuple(items))


def _pool_record(response: ConceptPoolResponse) -> dict[str, Any]:
    if (
        response.status != "ok"
        or response.identity is None
        or response.settings is None
        or response.restoration is None
        or response.query_sha256 is None
        or response.pool_sha256 is None
    ):
        raise ToolError("pool_not_ok")
    return {
        "identity": response.identity.model_dump(mode="json"),
        "settings": response.settings.model_dump(mode="json"),
        "restoration": response.restoration,
        "restored_text": response.restored_text,
        "pool": [item.model_dump(mode="json") for item in response.pool],
        "live_query_sha256": response.query_sha256,
        "live_pool_sha256": response.pool_sha256,
    }


def build_items_document(
    spec_bytes: bytes, spec: Spec, pools: Mapping[str, ConceptPoolResponse]
) -> dict[str, Any]:
    """The frozen item file: the spec items with resolved concept ids and one pool per keyword."""

    keywords = {item.keyword for item in spec.items}
    if set(pools) != keywords:
        raise ToolError("pool_set_differs_from_keywords")
    return {
        "schema": ITEMS_SCHEMA,
        "spec_sha256": sha256_hex(spec_bytes),
        "gold_source": spec.gold_source,
        "concepts": dict(spec.concepts),
        "pools": {keyword: _pool_record(pools[keyword]) for keyword in sorted(keywords)},
        "items": [
            {
                "item_id": item.item_id,
                "case": item.case,
                "prompt": item.prompt,
                "prompt_sha256": sha256_hex(item.prompt.encode("utf-8")),
                "keyword": item.keyword,
                "start": item.start,
                "end": item.end,
                "kind": item.kind,
                "accepted": [spec.concepts[folder] for folder in item.accepted],
                "tolerated": [spec.concepts[folder] for folder in item.tolerated],
                "context_dependent": item.context_dependent,
            }
            for item in spec.items
        ],
    }


def items_bytes(document: Mapping[str, Any]) -> bytes:
    """The one byte form of the item file (the digest the profile and the PM pin)."""

    return (
        json.dumps(document, ensure_ascii=False, sort_keys=True, indent=1, allow_nan=False) + "\n"
    ).encode("utf-8")


def _frozen_pool(record: Any) -> FrozenPool:
    if not isinstance(record, dict) or set(record) != _POOL_KEYS:
        raise ToolError("wrong_pool_shape")
    for key in ("live_query_sha256", "live_pool_sha256"):
        if not isinstance(record[key], str) or not _SHA256.fullmatch(record[key]):
            raise ToolError("wrong_pool_shape")
    restored = record["restored_text"]
    if not isinstance(record["pool"], list) or not (restored is None or isinstance(restored, str)):
        raise ToolError("wrong_pool_shape")
    return FrozenPool(
        ConceptPoolIdentity.model_validate(record["identity"]),
        PoolSettingsWire.model_validate(record["settings"]),
        str(record["restoration"]),
        restored,
        tuple(PoolConceptWire.model_validate(entry) for entry in record["pool"]),
        record["live_query_sha256"],
        record["live_pool_sha256"],
    )


def parse_items(data: bytes, expected_sha256: str) -> ItemSet:
    """The frozen item file, only when its digest is the pinned one."""

    if not isinstance(expected_sha256, str) or not _SHA256.fullmatch(expected_sha256):
        raise ToolError("item_digest_not_pinned")
    digest = sha256_hex(data)
    if digest != expected_sha256:
        raise ToolError("item_file_digest_mismatch")
    document = _document(data, _ITEMS_KEYS, ITEMS_SCHEMA)
    concepts = document["concepts"]
    if (
        not isinstance(document["spec_sha256"], str)
        or not _SHA256.fullmatch(document["spec_sha256"])
        or not isinstance(document["gold_source"], str)
        or not isinstance(concepts, dict)
        or not isinstance(document["pools"], dict)
        or not isinstance(document["items"], list)
        or not document["items"]
    ):
        raise ToolError("wrong_file_shape")
    pools = {keyword: _frozen_pool(record) for keyword, record in document["pools"].items()}
    ids = set(concepts.values())
    items: list[Item] = []
    for entry in document["items"]:
        if not isinstance(entry, dict) or set(entry) != _ITEM_KEYS:
            raise ToolError("wrong_item_shape")
        accepted, tolerated = _string_tuple(entry["accepted"]), _string_tuple(entry["tolerated"])
        start, end = entry["start"], entry["end"]
        if (
            not isinstance(entry["item_id"], str)
            or not _ITEM_ID.fullmatch(entry["item_id"])
            or not isinstance(entry["prompt"], str)
            or entry["prompt_sha256"] != sha256_hex(entry["prompt"].encode("utf-8"))
            or entry["keyword"] not in pools
            or not isinstance(start, int)
            or not isinstance(end, int)
            or isinstance(start, bool)
            or isinstance(end, bool)
            or entry["prompt"][start:end] != entry["keyword"]
            or entry["kind"] not in KINDS
            or not isinstance(entry["context_dependent"], bool)
            or not isinstance(entry["case"], str)
            or not set(accepted) | set(tolerated) <= ids
            or (entry["kind"] == KIND_POSITIVE) != bool(accepted)
        ):
            raise ToolError("wrong_item_shape")
        items.append(
            Item(
                entry["item_id"],
                entry["case"],
                entry["prompt"],
                entry["prompt_sha256"],
                entry["keyword"],
                start,
                end,
                entry["kind"],
                accepted,
                tolerated,
                entry["context_dependent"],
            )
        )
    if len({item.item_id for item in items}) != len(items):
        raise ToolError("repeated_item")
    return ItemSet(
        digest,
        document["spec_sha256"],
        document["gold_source"],
        dict(concepts),
        pools,
        tuple(items),
    )


class ReplayPoolClient:
    """The frozen pools behind the ``concept-pool-v1`` client interface (a labelled replay).

    It rebuilds a validated ``ConceptPoolResponse`` for each request (so the stage's digest rules
    are the real ones); the query digest is the one of the request text and the pool digest is
    bound to the replayed job id, so neither equals the live service's (the frozen file keeps the
    live ones). No network and no key.
    """

    def __init__(self, pools: Mapping[str, FrozenPool]) -> None:
        self._pools = pools
        self.requests: list[ConceptPoolRequest] = []

    def __call__(self) -> ReplayPoolClient:
        return self

    async def pool(self, request: ConceptPoolRequest) -> ConceptPoolResponse:
        self.requests.append(request)
        frozen = self._pools.get(request.text)
        if frozen is None:
            raise ConceptPoolClientError("replay_pool_missing")
        return ok_pool_response(
            request,
            query=request.text,
            identity=frozen.identity,
            settings=frozen.settings,
            restoration=frozen.restoration,
            restored_text=frozen.restored_text,
            pool=frozen.concepts,
            seconds=0.0,
        )


def gold_in_pool(item: Item, frozen: FrozenPool) -> bool | None:
    """Whether a concept the item accepts is among the pooled ones (``None``: nothing accepted).

    A false reject on an item whose gold is not pooled is a retrieval miss, not a judge error.
    """

    if not item.accepted:
        return None
    pooled = {concept.concept_id for concept in frozen.concepts}
    return any(concept_id in pooled for concept_id in item.accepted)


def verdict_of(item: Item, outcome: str, pick: str | None) -> str:
    """The verdict of one judged item from the stage's outcome and pick.

    A pick outside ``accepted`` and ``tolerated`` is a false pick (so any pick on a negative one);
    no pick is correct exactly when nothing is accepted. An ambiguous or invalid reply is its own
    verdict: it is never a pick, and never a correct answer.
    """

    if outcome == _OUTCOME_PICKED:
        if pick in item.accepted:
            return CORRECT
        return TOLERATED if pick in item.tolerated else FALSE_PICK
    if outcome in (_OUTCOME_NONE, _OUTCOME_POOL_EMPTY):
        return FALSE_REJECT if item.accepted else CORRECT
    if outcome == _OUTCOME_AMBIGUOUS:
        return AMBIGUOUS
    if outcome == _OUTCOME_REPLY_INVALID:
        return REPLY_INVALID_VERDICT
    return NOT_JUDGED


def judged_row(item: Item, frozen: FrozenPool, keyword_row: Mapping[str, Any]) -> dict[str, Any]:
    """One item's verdict row (the stage's keyword row is kept whole beside it)."""

    outcome = str(keyword_row["outcome"])
    pick = keyword_row.get("pick")
    failure = keyword_row.get("reply_failure")
    return {
        "item_id": item.item_id,
        "case": item.case,
        "kind": item.kind,
        "context_dependent": item.context_dependent,
        "gated": item.gated,
        "outcome": outcome,
        "pick": pick,
        "verdict": verdict_of(item, outcome, pick if isinstance(pick, str) else None),
        "gold_in_pool": gold_in_pool(item, frozen),
        "reply_failure_code": None if failure is None else failure["code"],
        "keyword_row": dict(keyword_row),
    }


def _ratio(numerator: int, denominator: int) -> float | None:
    return None if denominator == 0 else round(numerator / denominator, 4)


def _stats(values: Sequence[float]) -> dict[str, float | int | None]:
    if not values:
        return {"n": 0, "min": None, "median": None, "max": None}
    return {
        "n": len(values),
        "min": min(values),
        "median": statistics.median(values),
        "max": max(values),
    }


def arm_summary(rows: Sequence[Mapping[str, Any]], replies: Sequence[Mapping[str, Any]]) -> dict:
    """The numbers of one arm: verdict counts, accuracy over the gated items, the context-dependent
    subset, closed ``reply_failure`` codes and the observed reply sizes."""

    verdicts = Counter(row["verdict"] for row in rows)
    gated = [row for row in rows if row["gated"]]
    dependent = [row for row in gated if row["context_dependent"]]
    correct = sum(row["verdict"] == CORRECT for row in gated)
    sizes = [reply for reply in replies if reply.get("bytes") is not None]
    return {
        "items": len(rows),
        "gated_items": len(gated),
        "verdicts": {name: verdicts.get(name, 0) for name in VERDICTS},
        "correct_gated": correct,
        "accuracy_gated": _ratio(correct, len(gated)),
        "context_dependent_gated": len(dependent),
        "context_dependent_correct": sum(row["verdict"] == CORRECT for row in dependent),
        "false_picks": [
            {"item_id": row["item_id"], "pick": row["pick"]}
            for row in rows
            if row["verdict"] == FALSE_PICK
        ],
        "false_rejects": [
            {"item_id": row["item_id"], "gold_in_pool": row["gold_in_pool"]}
            for row in rows
            if row["verdict"] == FALSE_REJECT
        ],
        "reply_failure_codes": dict(
            Counter(row["reply_failure_code"] for row in rows if row["reply_failure_code"])
        ),
        "reply_bytes": _stats([float(reply["bytes"]) for reply in sizes]),
        "reply_characters": _stats([float(reply["characters"]) for reply in sizes]),
        "latency_seconds": _stats(
            [float(r["seconds"]) for r in replies if isinstance(r.get("seconds"), float)]
        ),
    }


def paired_summary(first: Mapping[str, str], second: Mapping[str, str]) -> dict[str, Any]:
    """Item-by-item agreement of two arms' verdicts (items judged by both)."""

    shared = sorted(set(first) & set(second))
    return {
        "items": len(shared),
        "both_correct": [i for i in shared if first[i] == second[i] == CORRECT],
        "only_first_correct": [i for i in shared if first[i] == CORRECT != second[i]],
        "only_second_correct": [i for i in shared if second[i] == CORRECT != first[i]],
        "neither_correct": [i for i in shared if first[i] != CORRECT and second[i] != CORRECT],
    }


__all__ = [
    "AMBIGUOUS",
    "CORRECT",
    "FALSE_PICK",
    "FALSE_REJECT",
    "ITEMS_SCHEMA",
    "KINDS",
    "NOT_JUDGED",
    "REPLY_INVALID_VERDICT",
    "RUN_SCHEMA",
    "SPEC_SCHEMA",
    "TOLERATED",
    "VERDICTS",
    "FrozenPool",
    "Item",
    "ItemSet",
    "ReplayPoolClient",
    "Spec",
    "SpecItem",
    "arm_summary",
    "build_items_document",
    "gold_in_pool",
    "items_bytes",
    "judged_row",
    "paired_summary",
    "parse_items",
    "parse_spec",
    "sha256_hex",
    "verdict_of",
]
