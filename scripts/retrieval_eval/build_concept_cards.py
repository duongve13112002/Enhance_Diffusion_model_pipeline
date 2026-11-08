"""Concept-card runner for the retrieval evaluation (R3-CONCEPT-RETRIEVAL; R-258, R-261).

Subcommands:

- ``generate``: one local VLM card per real keyword folder (keyword, description and the
  first images in name order) through the managed Qwen pool of a runtime profile, stage
  ``concept_cards``. One server stays up for the run (outer lease) and is stopped at the end.
- ``embed``: the generated names (query side) and the base concept texts (document side)
  into the evaluation vector cache, under the embedding family's own interpreter.
- ``accept``: model-free acceptance (folded-name collision, self-retrieval rank 1 from the
  cached vectors), near neighbours by document cosine, and the final ``concept_card_v1``
  records.
- ``plan-escalation``: the Haiku run for the failed cards, written as "paid run pending
  user permission". It makes no API call and opens the Claude ledger read-only. A card
  that already has a Haiku row (a merged set) is deferred, never planned again.
- ``run-escalation``: the paid Haiku calls of one plan, run only after the user allowed that
  run (decision 365); role ``concept_card`` under the Claude ledger and USD guard. Writes a
  merged card set (local rows plus Haiku rows) that ``accept`` reads like any other.

Every path stays inside the project root; every output lives under the card profile's
``card_store_path`` and is written once. Cards are sidecars: nothing here writes
``infor.txt``, the knowledge store or the curator, and nothing approves a record.
"""

from __future__ import annotations

import argparse
import asyncio
import datetime as dt
import hashlib
import io
import json
import math
import sys
import time
from collections.abc import Mapping, Sequence
from contextlib import closing
from fractions import Fraction
from pathlib import Path
from typing import Any

import yaml

from image_correction.call_limits import UNLIMITED_LABEL, admits, record_limit
from image_correction.claude_settings import ClaudeLedgerSettings, ClaudeUsdBudget
from image_correction.concept_cards import (
    FAIL_NO_VALID_RESPONSE,
    REJECT_SELF_RETRIEVAL,
    CardContent,
    ConceptCard,
    ConceptCardError,
    ConceptCardSettings,
    Rejection,
    apply_rejections,
    card_failure,
    card_image_count,
    card_input_sha256,
    card_response_schema,
    card_user_text,
    parse_card_response,
    reject_folded_collisions,
    self_retrieval_rejections,
)
from image_correction.rights_classes import RightsClassUse

from .store import (
    ID_PATTERN,
    INFOR_NAME,
    REAL_CATEGORY,
    Concept,
    StoreError,
    inside,
    load_base,
    load_real_concepts,
    read_bound,
    resolve_root,
    write_bound,
)

RESPONSES_NAME = "responses.jsonl"
CARDS_NAME = "cards.jsonl"
PLAN_NAME = "haiku-plan.json"
CARD_PROFILE_KEY = "concept_cards"
# Protocol-bound plan status (decision 367).
PLAN_STATUS = "paid run pending user permission"
# Protocol-bound: the images a keyword folder may hold, by suffix.
_IMAGE_SUFFIXES = {".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".png": "image/png"}
# Runtime-bound: llama.cpp decodes images with stb_image, which has no WebP decoder, so a
# WebP file is sent as lossless PNG of the same pixels (A0 finding).
_CONVERTED_SUFFIXES = {".webp"}
# Claude ledger states that stand for a dispatched or held call; only ``cancelled`` (never
# dispatched) is left out, so the day count can only over-count.
_LEDGER_UNCOUNTED_STATES = ("cancelled",)
# Protocol-bound bound of a card profile file.
_MAX_PROFILE_BYTES = 262_144
# Protocol-bound: the card routes a response row may name (``concept_card_v1``).
HAIKU_ROUTE = "haiku_escalation"
_CARD_ROUTES = ("local_vlm", HAIKU_ROUTE)
# Protocol-bound labels: the attempt error of a planned card the Claude client refused before
# any reservation, and the plan deferral of a card that already has a Haiku row (a card is
# escalated once per input; a retry needs its own plan on the local set).
CLIENT_REFUSED_ERROR = "claude:request_refused_before_call"
DEFER_ALREADY_ESCALATED = "already_escalated"
DEFER_BUDGET = "cloud_budget_exhausted"
# Protocol-bound: the Claude receipt usage fields a card row keeps.
_USAGE_KEYS = (
    "input_tokens",
    "output_tokens",
    "cache_creation_input_tokens",
    "cache_read_input_tokens",
)


class CardRunError(RuntimeError):
    """The card run refused its inputs or could not complete."""


def _identifier(value: str) -> str:
    if ID_PATTERN.fullmatch(value) is None:
        raise argparse.ArgumentTypeError("identifiers use letters, digits, '_', '.' and '-'")
    return value


def _positive_int(value: str) -> int:
    number = int(value)
    if number < 1:
        raise argparse.ArgumentTypeError("must be a positive integer")
    return number


def load_card_settings(root: Path, profile: Path) -> ConceptCardSettings:
    """The ``concept_cards`` block of a project-local YAML profile (duplicate keys refused)."""

    from image_correction.config import UniqueKeySafeLoader

    path = inside(root, profile, base=root / "configs")
    data = path.read_bytes()
    if not 0 < len(data) <= _MAX_PROFILE_BYTES:
        raise CardRunError("the card profile is empty or too large")
    try:
        raw = yaml.load(data.decode("utf-8"), Loader=UniqueKeySafeLoader)
    except (UnicodeError, yaml.YAMLError) as error:
        raise CardRunError("the card profile is not valid YAML") from error
    if not isinstance(raw, dict) or set(raw) != {CARD_PROFILE_KEY}:
        raise CardRunError(f"the card profile holds exactly one {CARD_PROFILE_KEY!r} block")
    return ConceptCardSettings.model_validate(raw[CARD_PROFILE_KEY])


def _store(root: Path, settings: ConceptCardSettings) -> Path:
    return inside(root, Path(settings.card_store_path), base=root / "runs")


def _image_files(folder: Path) -> list[Path]:
    files = []
    for entry in sorted(folder.iterdir(), key=lambda item: item.name):
        if entry.name == INFOR_NAME:
            continue
        suffix = entry.suffix.lower()
        if suffix not in _IMAGE_SUFFIXES and suffix not in _CONVERTED_SUFFIXES:
            raise CardRunError(f"{folder.name}/{entry.name}: unsupported image file")
        if entry.is_symlink() or not entry.is_file():
            raise CardRunError(f"{folder.name}/{entry.name}: only plain image files are read")
        files.append(entry)
    return files


def _image_payload(path: Path) -> tuple[bytes, dict[str, Any]]:
    """The bytes a card call sends for one image file, and their manifest record."""

    from PIL import Image

    source = path.read_bytes()
    with Image.open(io.BytesIO(source)) as opened:
        opened.load()
        width, height = opened.size
        if path.suffix.lower() in _CONVERTED_SUFFIXES:
            buffer = io.BytesIO()
            opened.save(buffer, format="PNG")
            data, media_type = buffer.getvalue(), "image/png"
        else:
            data, media_type = source, _IMAGE_SUFFIXES[path.suffix.lower()]
    record = {
        "file": path.name,
        "source_sha256": hashlib.sha256(source).hexdigest(),
        "sent_sha256": hashlib.sha256(data).hexdigest(),
        "media_type": media_type,
        "width": width,
        "height": height,
    }
    return data, record


def _attachment(path: Path, label: str) -> tuple[Any, dict[str, Any]]:
    from image_correction.qwen_client import InlineImageAttachment

    data, record = _image_payload(path)
    attachment = InlineImageAttachment(
        label=label,
        image_id=record["sent_sha256"],
        sha256=record["sent_sha256"],
        media_type=record["media_type"],
        width=record["width"],
        height=record["height"],
        data=data,
    )
    return attachment, record


def command_generate(arguments: argparse.Namespace) -> dict[str, Any]:
    from image_correction.config import load_runtime_settings
    from image_correction.qwen_client import (
        ManagedQwenClientPool,
        QwenClientError,
        parse_single_json_object,
    )
    from image_correction.qwen_service import managed_qwen_supervisor_pool

    root = resolve_root(arguments.project_root)
    settings = load_card_settings(root, arguments.card_profile)
    if not settings.allows(RightsClassUse.LOCAL_VLM):
        raise CardRunError("the source rights class does not permit local_vlm")
    database = inside(root, arguments.real_database)
    concepts = load_real_concepts(
        database,
        max_bytes=arguments.infor_max_bytes,
        max_description_characters=arguments.infor_max_description_characters,
    )
    target = inside(
        root, _store(root, settings) / arguments.card_set_id, base=_store(root, settings)
    )
    if target.exists():
        raise CardRunError(f"{target} exists; card sets are written once")
    resolved = load_runtime_settings(inside(root, arguments.runtime_profile), root)
    vlm = resolved.settings.vlm
    if vlm is None:
        raise CardRunError("the runtime profile has no vlm selection")
    descriptor = vlm.descriptor("concept_cards")
    max_response_bytes = resolved.settings.require_vision().max_response_bytes
    pool = managed_qwen_supervisor_pool(resolved)
    clients = ManagedQwenClientPool(resolved, pool=pool)
    rows: list[dict[str, Any]] = []
    started = time.perf_counter()
    try:
        # The outer lease keeps one server for the whole run; each card leases it again.
        with pool.lease():
            for concept in concepts:
                rows.append(
                    _generate_one(
                        concept,
                        database / concept.concept_id,
                        settings,
                        clients,
                        descriptor,
                        owner_run_id=arguments.card_set_id,
                        max_response_bytes=max_response_bytes,
                        parse=parse_single_json_object,
                        client_error=QwenClientError,
                    )
                )
    finally:
        clients.stop()
    manifest = write_bound(
        target,
        RESPONSES_NAME,
        rows,
        {
            "card_set_id": arguments.card_set_id,
            "settings_sha256": settings.digest(),
            "route": "local_vlm",
            "provider_id": descriptor.provider_id,
            "model_id": descriptor.model_id,
            "artifact_repository": descriptor.artifact_repository,
            "artifact_revision": descriptor.artifact_revision,
            "quantization": descriptor.quantization,
            "runtime_revision": descriptor.runtime_revision,
            "generated_at": dt.datetime.now(dt.UTC).isoformat(),
            "seconds": time.perf_counter() - started,
        },
    )
    return {
        "card_set": str(target),
        "concepts": len(rows),
        "parsed": sum(row["status"] == "parsed" for row in rows),
        "failed": sum(row["status"] == "failed" for row in rows),
        "sha256": manifest["sha256"],
    }


def _generate_one(
    concept: Concept,
    folder: Path,
    settings: ConceptCardSettings,
    clients: Any,
    descriptor: Any,
    *,
    owner_run_id: str,
    max_response_bytes: int,
    parse: Any,
    client_error: type[Exception],
) -> dict[str, Any]:
    files = _image_files(folder)
    count = card_image_count(len(files), settings)
    built = [_attachment(path, f"image_{index}") for index, path in enumerate(files[:count], 1)]
    images = [item for item, _ in built]
    records = [record for _, record in built]
    input_sha = card_input_sha256(
        concept_id=concept.concept_id,
        keyword=concept.keyword,
        description=concept.description,
        image_sha256=[record["sent_sha256"] for record in records],
        settings=settings,
    )
    user_text = card_user_text(
        keyword=concept.keyword,
        description=concept.description,
        settings=settings,
        image_count=count,
    )
    schema = card_response_schema(settings, count)
    attempts: list[dict[str, Any]] = []
    content: CardContent | None = None
    for _ in range(settings.local_attempts):
        started = time.perf_counter()
        try:
            with clients.session(stage="concept_cards") as session:
                raw = session.client.request_inline_completion(
                    system_text=settings.prompt_text,
                    user_text=user_text,
                    images=images,
                    owner_run_id=owner_run_id,
                    stage="concept_cards",
                    response_schema=schema,
                    timeout_seconds=settings.deadline_seconds,
                )
        except client_error as error:
            code = getattr(error, "code", type(error).__name__)
            attempts.append({"error": f"client:{code}", "seconds": time.perf_counter() - started})
            continue
        entry: dict[str, Any] = {
            "response_sha256": raw.sha256,
            "finish_reason": raw.finish_reason,
            "seconds": time.perf_counter() - started,
        }
        try:
            content = parse_card_response(
                parse(raw.content, max_response_bytes), settings=settings, image_count=count
            )
        except (ConceptCardError, client_error) as error:
            entry["error"] = f"parse:{getattr(error, 'code', type(error).__name__)}"
            attempts.append(entry)
            continue
        attempts.append(entry)
        break
    return {
        "concept_id": concept.concept_id,
        "status": "failed" if content is None else "parsed",
        "failure_reason": FAIL_NO_VALID_RESPONSE if content is None else None,
        "input_sha256": input_sha,
        "prompt_revision": settings.prompt_revision,
        "prompt_sha256": settings.prompt_sha256,
        "model_id": descriptor.model_id,
        "model_revision": descriptor.artifact_revision,
        "images": records,
        "attempts": attempts,
        "names": {} if content is None else {k: list(v) for k, v in content.names},
        "captions": [] if content is None else list(content.captions),
    }


def _load_responses(
    root: Path, settings: ConceptCardSettings, card_set: Path
) -> tuple[list[dict[str, Any]], dict[str, Any], Path]:
    directory = inside(root, card_set, base=_store(root, settings))
    rows, manifest = read_bound(directory, RESPONSES_NAME)
    if manifest.get("settings_sha256") != settings.digest():
        raise CardRunError("the card set was generated under other card settings")
    return rows, manifest, directory


def _parsed_contents(
    rows: Sequence[Mapping[str, Any]], settings: ConceptCardSettings
) -> dict[str, CardContent]:
    contents: dict[str, CardContent] = {}
    for row in rows:
        if row["status"] != "parsed":
            continue
        contents[row["concept_id"]] = parse_card_response(
            {"names": row["names"], "captions": row["captions"]},
            settings=settings,
            image_count=len(row["captions"]),
        )
    return contents


def _base(arguments: argparse.Namespace, root: Path) -> tuple[Concept, ...]:
    concepts, _ = load_base(
        root,
        arguments.base,
        arguments.real_database,
        max_bytes=arguments.infor_max_bytes,
        max_description_characters=arguments.infor_max_description_characters,
    )
    return concepts


def _embedding_inputs(
    arguments: argparse.Namespace, root: Path
) -> tuple[Any, Path, list[str], dict[str, str], dict[str, CardContent], list[dict[str, Any]]]:
    from .evaluate_concept_retrieval import _knowledge_settings
    from .store import store_root
    from .vectors import concept_text

    settings = load_card_settings(root, arguments.card_profile)
    rows, _, _ = _load_responses(root, settings, arguments.card_set)
    contents = _parsed_contents(rows, settings)
    knowledge = _knowledge_settings(root, inside(root, arguments.profile))
    vectors_root = inside(root, arguments.vectors_root, base=store_root(root))
    documents = {
        concept.concept_id: concept_text(concept, knowledge.retrieval.text_projection)
        for concept in _base(arguments, root)
    }
    if not set(contents) <= set(documents):
        raise CardRunError("a card names a concept outside the base")
    names = sorted({name for content in contents.values() for _, n in content.names for name in n})
    return knowledge, vectors_root, names, documents, contents, rows


def command_embed(arguments: argparse.Namespace) -> dict[str, Any]:
    from .evaluate_concept_retrieval import embed_texts

    root = resolve_root(arguments.project_root)
    knowledge, vectors_root, names, documents, _, _ = _embedding_inputs(arguments, root)
    # No lease and no pacing: a GPU profile is refused here (card names embed on the CPU).
    return asyncio.run(
        embed_texts(
            knowledge,
            vectors_root,
            names,
            sorted(set(documents.values())),
            project_root=root,
            gpu_sharing=None,
            pacing=None,
        )
    )


def _cosine(left: Sequence[float], right: Sequence[float]) -> float:
    dot = math.fsum(a * b for a, b in zip(left, right, strict=True))
    norm = math.sqrt(math.fsum(a * a for a in left)) * math.sqrt(math.fsum(b * b for b in right))
    if not math.isfinite(norm) or norm == 0:
        raise CardRunError("a cached vector is zero or not finite")
    return dot / norm


def command_accept(arguments: argparse.Namespace) -> dict[str, Any]:
    from .vectors import read_vector, score_identities

    root = resolve_root(arguments.project_root)
    settings = load_card_settings(root, arguments.card_profile)
    knowledge, vectors_root, _, documents, contents, rows = _embedding_inputs(arguments, root)
    _, manifest, directory = _load_responses(root, settings, arguments.card_set)
    target = inside(root, directory / "accepted" / arguments.accepted_id, base=directory)
    if target.exists():
        raise CardRunError(f"{target} exists; accepted sets are written once")
    query_identity, document_identity = score_identities(
        knowledge.managed_embedding, knowledge.retrieval.text_projection
    )
    document_vectors = {
        concept_id: read_vector(vectors_root, document_identity, text)
        for concept_id, text in documents.items()
    }
    keywords = {concept.concept_id: concept.keyword for concept in _base(arguments, root)}
    accepted: dict[str, tuple[CardContent, tuple[Rejection, ...]]] = (
        reject_folded_collisions(contents, keywords)
        if "no_folded_collision" in settings.acceptance_rules
        else {concept_id: (content, ()) for concept_id, content in contents.items()}
    )
    records: list[dict[str, Any]] = []
    for row in rows:
        concept_id = row["concept_id"]
        own = document_vectors[concept_id]
        neighbours = sorted(
            (other for other in document_vectors if other != concept_id),
            key=lambda other: (-_cosine(own, document_vectors[other]), other),
        )[: settings.neighbour_count]
        rejections: tuple[Rejection, ...] = ()
        failure: str | None = row["failure_reason"]
        content = CardContent(
            names=tuple((lang, ()) for lang in settings.language_list), captions=()
        )
        if concept_id in accepted:
            content, rejections = accepted[concept_id]
            if "self_retrieval_rank_1" in settings.acceptance_rules:
                scores = {
                    name: {
                        other: _cosine(read_vector(vectors_root, query_identity, name), vector)
                        for other, vector in document_vectors.items()
                    }
                    for _, names in content.names
                    for name in names
                }
                content, dropped = apply_rejections(
                    content,
                    self_retrieval_rejections(concept_id, scores, settings.self_retrieval_max_rank),
                    REJECT_SELF_RETRIEVAL,
                )
                rejections = (*rejections, *dropped)
            failure = card_failure(content, settings)
        if failure is not None:
            content = CardContent(
                names=tuple((lang, ()) for lang in settings.language_list), captions=()
            )
        # A merged set names each row's route; a single-route set names it once.
        route = row["route"] if "route" in row else manifest["route"]
        if route not in _CARD_ROUTES:
            raise CardRunError(f"{concept_id}: unknown card route")
        card = ConceptCard(
            concept_id=concept_id,
            route=route,
            model_id=row["model_id"],
            model_revision=row["model_revision"],
            prompt_revision=row["prompt_revision"],
            prompt_sha256=row["prompt_sha256"],
            input_sha256=row["input_sha256"],
            settings_sha256=settings.digest(),
            status="failed" if failure is not None else "accepted",
            failure_reason=failure,
            content=content,
            neighbours=tuple(neighbours),
            rejections=rejections,
            attempts=len(row["attempts"]),
        )
        records.append(card.as_record())
    written = write_bound(
        target,
        CARDS_NAME,
        records,
        {
            "accepted_id": arguments.accepted_id,
            "responses_sha256": manifest["sha256"],
            "settings_sha256": settings.digest(),
            "base": str(inside(root, arguments.base)),
            "acceptance_rules": list(settings.acceptance_rules),
            # Accept-only: outside ``settings_sha256`` (``ConceptCardSettings.digest``).
            "self_retrieval_max_rank": settings.self_retrieval_max_rank,
        },
    )
    return {
        "accepted": str(target),
        "cards": len(records),
        "accepted_cards": sum(record["status"] == "accepted" for record in records),
        "failed": {
            r["concept_id"]: r["failure_reason"] for r in records if r["status"] == "failed"
        },
        "rejected_names": sum(len(record["rejections"]) for record in records),
        "sha256": written["sha256"],
    }


def calendar_day_calls(
    ledger: Path, zone_name: str, now: float, settings: ClaudeLedgerSettings
) -> int:
    """Claude calls (any purpose, weighted by attempts) reserved since local midnight.

    Read-only (``mode=ro``) through the qualified driver of the profile's ledger settings (the
    only SQLite import chokepoint); a row without a timestamp counts, so the result can only
    over-count. A missing ledger means no call was ever made on this host.
    """

    from image_correction.claude_usd_budget import resolve_time_zone
    from image_correction.sqlite_driver import SqliteDriver

    if not ledger.exists():
        return 0
    zone = resolve_time_zone(zone_name)
    midnight = dt.datetime.fromtimestamp(now, zone).replace(
        hour=0, minute=0, second=0, microsecond=0
    )
    uri = ledger.resolve().as_uri() + "?mode=ro"
    placeholders = ",".join("?" for _ in _LEDGER_UNCOUNTED_STATES)
    driver = SqliteDriver(settings.sqlite_policy())
    try:
        with closing(
            driver.connect(uri, uri=True, timeout=settings.busy_timeout_ms / 1000)
        ) as connection:
            value = connection.execute(
                "SELECT COALESCE(SUM(COALESCE(s.attempts, 1)), 0) FROM claude_call_reservations "
                "r LEFT JOIN claude_escalation_spend s ON s.call_id = r.call_id "
                f"WHERE (r.reserved_at IS NULL OR r.reserved_at >= ?) "
                f"AND r.state NOT IN ({placeholders})",
                (midnight.timestamp(), *_LEDGER_UNCOUNTED_STATES),
            ).fetchone()[0]
    except driver.Error as error:
        raise CardRunError(f"the Claude ledger cannot be read: {error}") from None
    return int(value)


def _escalation_order(failed: Sequence[str], categories: Mapping[str, str], seed: int) -> list[str]:
    """Real concepts first, then the rest; a seeded hash orders each group."""

    def key(concept_id: str) -> tuple[int, str]:
        digest = hashlib.sha256(f"{seed}:{concept_id}".encode()).hexdigest()
        return (0 if categories[concept_id] == REAL_CATEGORY else 1, digest)

    return sorted(failed, key=key)


def _month_credit(usd: ClaudeUsdBudget, now: float) -> float | str | None:
    """The month's credit: USD, ``unlimited`` for an explicit null, ``None`` when the month
    is not in the profile (the guard then refuses every call)."""

    from image_correction.claude_usd_budget import resolve_time_zone

    month = dt.datetime.fromtimestamp(now, resolve_time_zone(usd.time_zone)).strftime("%Y-%m")
    if month not in usd.monthly_credit_usd:
        return None
    credit = usd.monthly_credit_usd[month]
    return UNLIMITED_LABEL if credit is None else credit


def command_plan_escalation(arguments: argparse.Namespace) -> dict[str, Any]:
    from image_correction.claude_usd_budget import (
        ClaudeUsdCall,
        attempt_worst_case,
        price_for,
    )
    from image_correction.config import load_runtime_settings

    root = resolve_root(arguments.project_root)
    settings = load_card_settings(root, arguments.card_profile)
    if settings.cloud_route != "haiku_escalation":
        raise CardRunError("the card profile allows no cloud route")
    if not settings.allows(RightsClassUse.CLOUD_VLM):
        raise CardRunError("the source rights class does not permit cloud_vlm")
    rows, _, directory = _load_responses(root, settings, arguments.card_set)
    accepted_dir = inside(root, directory / "accepted" / arguments.accepted_id, base=directory)
    cards, accepted_manifest = read_bound(accepted_dir, CARDS_NAME)
    target = inside(root, accepted_dir / "plans" / arguments.plan_id, base=accepted_dir)
    if target.exists():
        raise CardRunError(f"{target} exists; plans are written once")
    claude = load_runtime_settings(inside(root, arguments.runtime_profile), root).settings.claude
    if claude is None:
        raise CardRunError("the runtime profile has no claude block")
    model_id = claude.escalation.model_id
    price = price_for(claude.escalation.budget.usd, model_id)
    concepts = {concept.concept_id: concept for concept in _base(arguments, root)}
    by_id = {row["concept_id"]: row for row in rows}
    failed = {
        card["concept_id"]: card["failure_reason"]
        for card in cards
        if card["status"] == "failed" and by_id[card["concept_id"]].get("route") != HAIKU_ROUTE
    }
    escalated = sorted(
        card["concept_id"]
        for card in cards
        if card["status"] == "failed" and by_id[card["concept_id"]].get("route") == HAIKU_ROUTE
    )
    order = _escalation_order(
        list(failed), {cid: concepts[cid].category for cid in failed}, settings.escalation_seed
    )
    ledger = inside(root, Path(claude.ledger.path))
    now = time.time()
    spent_today = calendar_day_calls(ledger, settings.calendar_day_zone, now, claude.ledger)
    attempts = claude.attempts_per_call
    day_cap = settings.max_cloud_calls_per_calendar_day
    run_cap = settings.max_cloud_calls_per_run
    # ``null`` caps leave only the number of failed cards to plan.
    room = len(order) if day_cap is None else max(0, day_cap - spent_today) // attempts
    planned_count = min(len(order), len(order) if run_cap is None else run_cap, room)
    calls: list[dict[str, Any]] = []
    total = Fraction(0)
    for concept_id in order[:planned_count]:
        concept, row = concepts[concept_id], by_id[concept_id]
        image_count = len(row["images"])
        user_text = card_user_text(
            keyword=concept.keyword,
            description=concept.description,
            settings=settings,
            image_count=image_count,
        )
        schema_bytes = len(
            json.dumps(card_response_schema(settings, image_count), separators=(",", ":"))
        )
        # The claude_client bound: UTF-8 bytes of every text block plus the schema, and
        # ceil(w/28) * ceil(h/28) per image at its source geometry (resizing only lowers it).
        text_upper = (
            len(settings.prompt_text.encode())
            + len(user_text.encode())
            + sum(len(f"IMAGE_LABEL: image_{i}".encode()) for i in range(1, image_count + 1))
            + schema_bytes
        )
        image_upper = sum(
            ((image["width"] + 27) // 28) * ((image["height"] + 27) // 28)
            for image in row["images"]
        )
        call = ClaudeUsdCall(
            model_id,
            text_upper + image_upper,
            claude.max_output_tokens,
            claude.inference_geo == "us",
            attempts,
        )
        cost = attempt_worst_case(price, call) * attempts
        total += cost
        calls.append(
            {
                "concept_id": concept_id,
                "category": concept.category,
                "local_failure": failed[concept_id],
                "input_sha256": row["input_sha256"],
                "images": [
                    {key: image[key] for key in ("file", "source_sha256", "width", "height")}
                    for image in row["images"]
                ],
                "input_tokens_upper": text_upper + image_upper,
                "max_output_tokens": claude.max_output_tokens,
                "worst_case_usd": f"{float(cost):.6f}",
            }
        )
    plan = {
        "status": PLAN_STATUS,
        "purpose": "concept cards for concepts whose local card failed (decision 236 route)",
        "model_id": model_id,
        "claude_call_role": "concept_card",
        "prompt_revision": settings.prompt_revision,
        "prompt_sha256": settings.prompt_sha256,
        "settings_sha256": settings.digest(),
        "accepted_sha256": accepted_manifest["sha256"],
        "failed_local_cards": len(order),
        "planned_calls": len(calls),
        "attempts_per_call": attempts,
        "deferred": [{"concept_id": cid, "reason": DEFER_BUDGET} for cid in order[planned_count:]]
        + [{"concept_id": cid, "reason": DEFER_ALREADY_ESCALATED} for cid in escalated],
        "calendar_day_zone": settings.calendar_day_zone,
        "calls_today_before_run": spent_today,
        "max_cloud_calls_per_run": record_limit(settings.max_cloud_calls_per_run),
        "max_cloud_calls_per_calendar_day": record_limit(settings.max_cloud_calls_per_calendar_day),
        "worst_case_usd_total": f"{float(total):.6f}",
        # The USD guard refuses every call of a month whose credit is absent or too small.
        "monthly_credit_usd": _month_credit(claude.escalation.budget.usd, now),
        "planned_at": dt.datetime.fromtimestamp(now, dt.UTC).isoformat(),
        "calls": calls,
    }
    target.mkdir(parents=True, exist_ok=False)
    (target / PLAN_NAME).write_text(
        json.dumps(plan, ensure_ascii=False, indent=1, sort_keys=True) + "\n", encoding="utf-8"
    )
    return {key: plan[key] for key in ("status", "planned_calls", "worst_case_usd_total")} | {
        "plan": str(target / PLAN_NAME),
        "calls_today_before_run": spent_today,
        "deferred": len(plan["deferred"]),
    }


def _read_plan(path: Path) -> dict[str, Any]:
    try:
        plan = json.loads(path.read_bytes().decode("utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as error:
        raise CardRunError("the escalation plan is not readable JSON") from error
    if not isinstance(plan, dict) or not isinstance(plan.get("calls"), list):
        raise CardRunError("the escalation plan has no call list")
    return plan


def _escalation_images(
    folder: Path, planned: Sequence[Mapping[str, Any]]
) -> tuple[list[tuple[bytes, dict[str, Any]]], list[str]]:
    """The planned images, re-read from the keyword folder and checked against the plan."""

    files = {path.name: path for path in _image_files(folder)}
    payloads = []
    for image in planned:
        path = files.get(image["file"])
        if path is None:
            raise CardRunError(f"{folder.name}/{image['file']}: planned image is missing")
        data, record = _image_payload(path)
        if record["source_sha256"] != image["source_sha256"]:
            raise CardRunError(f"{folder.name}/{image['file']}: image changed since the plan")
        payloads.append((data, record))
    return payloads, [record["sent_sha256"] for _, record in payloads]


async def _run_escalation_calls(
    plan: Mapping[str, Any],
    by_id: Mapping[str, dict[str, Any]],
    concepts: Mapping[str, Concept],
    database: Path,
    settings: ConceptCardSettings,
    client: Any,
    *,
    run_id: str,
    model_revision: str,
    price: Any,
    us_inference: bool,
    rows: list[dict[str, Any]],
) -> None:
    """Appends one row per planned call to ``rows`` as it settles, so an aborted run keeps
    the rows of the calls it already paid for.

    Every planned card is read, bound to the plan and checked by the client's own offline
    request checks (``ClaudeStageClient.prepare``: snapshot image limits, byte and context
    bounds) before the first call. A changed input refuses the run before anything is paid;
    a card the client would refuse is written as a failed row without a call, so it can
    neither stop the run half-way nor be reserved.
    """

    from image_correction.claude_capabilities import ClaudeSetupError
    from image_correction.claude_client import (
        ClaudeEscalationTicket,
        ClaudeImage,
        ClaudeStageRequest,
    )
    from image_correction.claude_usd_budget import settled_cost
    from image_correction.requirement_planner import PlannerProviderError

    prepared: list[tuple[str, str, int, list[dict[str, Any]], Any, str | None]] = []
    for call in plan["calls"]:
        concept_id = call["concept_id"]
        concept, local = concepts[concept_id], by_id[concept_id]
        payloads, sent = _escalation_images(database / concept_id, call["images"])
        count = card_image_count(len(payloads), settings)
        if count != len(payloads):
            raise CardRunError(f"{concept_id}: the plan sends more images than the card allows")
        input_sha = card_input_sha256(
            concept_id=concept_id,
            keyword=concept.keyword,
            description=concept.description,
            image_sha256=sent,
            settings=settings,
        )
        if input_sha != call["input_sha256"] or input_sha != local["input_sha256"]:
            raise CardRunError(f"{concept_id}: the card input changed since the plan")
        request = ClaudeStageRequest(
            role="concept_card",
            call_id=f"{run_id}.{concept_id}",
            prompt_revision=settings.prompt_revision,
            system_text=settings.prompt_text,
            user_text=card_user_text(
                keyword=concept.keyword,
                description=concept.description,
                settings=settings,
                image_count=count,
            ),
            schema=card_response_schema(settings, count),
            images=tuple(
                ClaudeImage(
                    label=f"REFERENCE:image_{index}",
                    image_id=record["sent_sha256"],
                    media_type=record["media_type"],
                    width=record["width"],
                    height=record["height"],
                    sha256=record["sent_sha256"],
                    data=data,
                )
                for index, (data, record) in enumerate(payloads, 1)
            ),
        )
        try:
            client.prepare(request, escalation=True)
            refusal = None
        except ClaudeSetupError as error:
            refusal = str(error)
        images = [record for _, record in payloads]
        prepared.append((concept_id, input_sha, count, images, request, refusal))
    for concept_id, input_sha, count, images, request, refusal in prepared:
        # One escalation job per failed card: the per-job cap meters one card's calls.
        ticket = ClaudeEscalationTicket(job_id=f"{run_id}.{concept_id}", trigger="per_request")
        loop = asyncio.get_running_loop()
        started = time.perf_counter()
        attempt: dict[str, Any] = {"call_id": request.call_id}
        content: CardContent | None = None
        completion: Any = None
        try:
            if refusal is not None:
                # Neither sent nor reserved; the client's closed setup message names the limit.
                attempt |= {"error": CLIENT_REFUSED_ERROR, "detail": refusal}
            else:
                completion = await client.complete(
                    request,
                    lambda payload, n=count: parse_card_response(
                        payload, settings=settings, image_count=n
                    ),
                    deadline=loop.time() + settings.deadline_seconds,
                    escalation=ticket,
                )
        except PlannerProviderError as error:
            attempt["error"] = f"claude:{error.outcome.value}"
            if error.escalation_failure_code is not None:
                attempt["escalation_failure"] = error.escalation_failure_code.value
            if error.response_sha256 is not None:
                attempt["response_sha256"] = error.response_sha256
        if completion is not None:
            content = completion.value
            receipt = completion.receipt
            attempt["response_sha256"] = completion.sha256
            for key in ("message_id", "request_id", "stop_reason", "response_identity_verified"):
                if key in receipt:
                    attempt[key] = receipt[key]
            attempt["usage"] = usage = {
                key: receipt[key] for key in _USAGE_KEYS if isinstance(receipt.get(key), int)
            }
            if "input_tokens" in usage and "output_tokens" in usage:
                cost = settled_cost(
                    price,
                    input_tokens=usage["input_tokens"],
                    output_tokens=usage["output_tokens"],
                    cache_write_tokens=usage.get("cache_creation_input_tokens", 0),
                    cache_read_tokens=usage.get("cache_read_input_tokens", 0),
                    us_inference=us_inference,
                )
                attempt["settled_usd"] = f"{float(cost):.6f}"
        attempt["seconds"] = time.perf_counter() - started
        rows.append(
            {
                "concept_id": concept_id,
                "route": HAIKU_ROUTE,
                "status": "failed" if content is None else "parsed",
                "failure_reason": FAIL_NO_VALID_RESPONSE if content is None else None,
                "input_sha256": input_sha,
                "prompt_revision": settings.prompt_revision,
                "prompt_sha256": settings.prompt_sha256,
                "model_id": client.settings.model_id,
                "model_revision": model_revision,
                "images": images,
                "attempts": [attempt],
                "names": {} if content is None else {k: list(v) for k, v in content.names},
                "captions": [] if content is None else list(content.captions),
            }
        )


def recorded_settled_usd(rows: Sequence[Mapping[str, Any]]) -> float:
    """Sum recorded settled costs; refused-before-call rows prove no call was sent."""
    costs = []
    for row in rows:
        attempts = row.get("attempts")
        if not isinstance(attempts, list) or not attempts:
            raise CardRunError("settled_cost_missing")
        for attempt in attempts:
            if not isinstance(attempt, dict):
                raise CardRunError("settled_cost_missing")
            if attempt.get("error") == CLIENT_REFUSED_ERROR:
                continue
            value = attempt.get("settled_usd")
            if isinstance(value, bool) or not isinstance(value, (str, int, float)):
                raise CardRunError("settled_cost_missing")
            try:
                cost = float(value)
            except (ValueError, OverflowError) as error:
                raise CardRunError("settled_cost_invalid") from error
            if not math.isfinite(cost) or cost < 0:
                raise CardRunError("settled_cost_invalid")
            costs.append(cost)
    try:
        return math.fsum(costs)
    except OverflowError as error:
        raise CardRunError("settled_cost_invalid") from error


def command_run_escalation(arguments: argparse.Namespace) -> dict[str, Any]:
    """The paid Haiku card calls of one plan, after the user's permission for that run.

    Every call is reserved in the Claude ledger (per-card job cap, rolling-day cap, API-error
    stop) and priced by the monthly USD guard before it is sent; the plan's card count and the
    calendar-day cap are checked again here. The merged card set holds the local rows of every
    other concept and the Haiku rows of the planned ones (a planned card the client refused
    before any call is a failed Haiku row without a call, listed in ``refused_before_call``).
    """

    from image_correction.claude_call_ledger import ClaudeCallLedger
    from image_correction.claude_runtime import claude_stage_client_from_settings
    from image_correction.claude_usd_budget import price_for
    from image_correction.config import load_runtime_settings

    root = resolve_root(arguments.project_root)
    settings = load_card_settings(root, arguments.card_profile)
    if settings.cloud_route != "haiku_escalation":
        raise CardRunError("the card profile allows no cloud route")
    if not settings.allows(RightsClassUse.CLOUD_VLM):
        raise CardRunError("the source rights class does not permit cloud_vlm")
    rows, manifest, directory = _load_responses(root, settings, arguments.card_set)
    accepted_dir = inside(root, directory / "accepted" / arguments.accepted_id, base=directory)
    _, accepted_manifest = read_bound(accepted_dir, CARDS_NAME)
    plan_path = inside(
        root, accepted_dir / "plans" / arguments.plan_id / PLAN_NAME, base=accepted_dir
    )
    plan = _read_plan(plan_path)
    target = inside(
        root, _store(root, settings) / arguments.merged_set_id, base=_store(root, settings)
    )
    if target.exists():
        raise CardRunError(f"{target} exists; card sets are written once")
    resolved = load_runtime_settings(inside(root, arguments.runtime_profile), root)
    claude = resolved.settings.claude
    if claude is None or not claude.escalation.allows("concept_card"):
        raise CardRunError("the runtime profile does not enable the concept_card escalation")
    if (
        plan.get("status") != PLAN_STATUS
        or plan.get("claude_call_role") != "concept_card"
        or plan.get("settings_sha256") != settings.digest()
        or plan.get("accepted_sha256") != accepted_manifest["sha256"]
        or plan.get("prompt_sha256") != settings.prompt_sha256
        or plan.get("model_id") != claude.escalation.model_id
        or plan.get("attempts_per_call") != claude.attempts_per_call
    ):
        raise CardRunError("the plan does not match this card set, profile or Claude route")
    calls = plan["calls"]
    by_id = {row["concept_id"]: row for row in rows}
    planned = [call["concept_id"] for call in calls]
    if len(set(planned)) != len(planned) or not set(planned) <= set(by_id):
        raise CardRunError("the plan names a concept twice or outside the card set")
    weight = len(calls) * claude.attempts_per_call
    if not admits(len(calls), settings.max_cloud_calls_per_run):
        raise CardRunError("the plan exceeds max_cloud_calls_per_run")
    ledger_path = inside(root, Path(claude.ledger.path))
    spent_today = calendar_day_calls(
        ledger_path, settings.calendar_day_zone, time.time(), claude.ledger
    )
    if not admits(spent_today + weight, settings.max_cloud_calls_per_calendar_day):
        raise CardRunError(
            f"{spent_today} calls today plus {weight} exceed max_cloud_calls_per_calendar_day"
        )
    concepts = {concept.concept_id: concept for concept in _base(arguments, root)}
    database = inside(root, arguments.real_database)
    ledger = ClaudeCallLedger(resolved.project_paths, claude.ledger)
    client = claude_stage_client_from_settings(resolved, ledger=ledger)
    usd_before = ledger.usd_status(claude.escalation.budget).as_record()
    run_id = f"concept-card.{arguments.merged_set_id}"
    started = time.perf_counter()
    escalated: list[dict[str, Any]] = []
    aborted: BaseException | None = None
    try:
        asyncio.run(
            _run_escalation_calls(
                plan,
                by_id,
                concepts,
                database,
                settings,
                client,
                run_id=run_id,
                model_revision=f"capability-snapshot:{claude.capability_snapshot_sha256}",
                price=price_for(claude.escalation.budget.usd, claude.escalation.model_id),
                us_inference=claude.inference_geo == "us",
                rows=escalated,
            )
        )
    except Exception as error:
        # The calls that already settled are written below; the run then fails.
        aborted = error
    refused = [
        row["concept_id"]
        for row in escalated
        if row["attempts"][0].get("error") == CLIENT_REFUSED_ERROR
    ]
    replaced = {row["concept_id"]: row for row in escalated}
    merged = [
        replaced.get(
            row["concept_id"], row if "route" in row else row | {"route": manifest["route"]}
        )
        for row in rows
    ]
    usd_after = ledger.usd_status(claude.escalation.budget).as_record()
    settled: float | None = None
    try:
        settled = recorded_settled_usd(escalated)
    except CardRunError as cost_error:
        # Preserve completed evidence, but never publish a complete run with unknown spend.
        if aborted is None:
            aborted = cost_error
    written = write_bound(
        target,
        RESPONSES_NAME,
        merged,
        {
            "card_set_id": arguments.merged_set_id,
            "settings_sha256": settings.digest(),
            "route": "merged",
            "local_responses_sha256": manifest["sha256"],
            "plan_sha256": hashlib.sha256(plan_path.read_bytes()).hexdigest(),
            "user_permission": arguments.user_permission,
            "claude_model_id": client.settings.model_id,
            "claude_call_role": "concept_card",
            "calls_today_before_run": spent_today,
            "planned_calls": len(calls),
            "settled_calls": sum(
                "settled_usd" in attempt for row in escalated for attempt in row["attempts"]
            ),
            "settled_usd": settled,
            "refused_before_call": refused,
            "aborted": None if aborted is None else type(aborted).__name__,
            "usd_before": usd_before,
            "usd_after": usd_after,
            "generated_at": dt.datetime.now(dt.UTC).isoformat(),
            "seconds": time.perf_counter() - started,
        },
    )
    if aborted is not None:
        raise CardRunError(
            f"the run stopped after {len(escalated) - len(refused)} of {len(calls)} calls; "
            f"{target} keeps them"
        ) from aborted
    assert settled is not None
    return {
        "card_set": str(target),
        "calls": len(escalated) - len(refused),
        "refused_before_call": refused,
        "parsed": sum(row["status"] == "parsed" for row in escalated),
        "failed": {
            row["concept_id"]: row["attempts"][0].get("error")
            for row in escalated
            if row["status"] == "failed"
        },
        "settled_usd": f"{settled:.6f}",
        "month_to_date_usd": [usd_before["month_to_date_usd"], usd_after["month_to_date_usd"]],
        "sha256": written["sha256"],
    }


def _common(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--project-root", type=Path, required=True)
    parser.add_argument("--real-database", type=Path, required=True)
    parser.add_argument("--infor-max-bytes", type=_positive_int, required=True)
    parser.add_argument("--infor-max-description-characters", type=_positive_int, required=True)
    parser.add_argument("--card-profile", type=Path, required=True)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    commands = parser.add_subparsers(dest="command", required=True)

    generate = commands.add_parser("generate", help="local VLM cards for the real concepts")
    _common(generate)
    generate.add_argument("--runtime-profile", type=Path, required=True)
    generate.add_argument("--card-set-id", type=_identifier, required=True)
    generate.set_defaults(handler=command_generate)

    for name, handler, help_text in (
        ("embed", command_embed, "embed card names and base texts (family interpreter)"),
        ("accept", command_accept, "model-free acceptance and neighbours from the cache"),
    ):
        sub = commands.add_parser(name, help=help_text)
        _common(sub)
        sub.add_argument("--card-set", type=Path, required=True)
        sub.add_argument("--base", type=Path, required=True)
        sub.add_argument("--profile", type=Path, required=True)
        sub.add_argument("--vectors-root", type=Path, required=True)
        if name == "accept":
            sub.add_argument("--accepted-id", type=_identifier, required=True)
        sub.set_defaults(handler=handler)

    plan = commands.add_parser("plan-escalation", help="the Haiku plan; makes no API call")
    _common(plan)
    plan.add_argument("--card-set", type=Path, required=True)
    plan.add_argument("--base", type=Path, required=True)
    plan.add_argument("--accepted-id", type=_identifier, required=True)
    plan.add_argument("--runtime-profile", type=Path, required=True)
    plan.add_argument("--plan-id", type=_identifier, required=True)
    plan.set_defaults(handler=command_plan_escalation)

    run = commands.add_parser(
        "run-escalation", help="the paid Haiku calls of one plan (needs the user's go)"
    )
    _common(run)
    run.add_argument("--card-set", type=Path, required=True)
    run.add_argument("--base", type=Path, required=True)
    run.add_argument("--accepted-id", type=_identifier, required=True)
    run.add_argument("--plan-id", type=_identifier, required=True)
    run.add_argument("--runtime-profile", type=Path, required=True)
    run.add_argument("--merged-set-id", type=_identifier, required=True)
    # The user's permission for this run (a decision id), recorded in the merged manifest.
    run.add_argument("--user-permission", type=_identifier, required=True)
    run.set_defaults(handler=command_run_escalation)
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    arguments = build_parser().parse_args(argv)
    try:
        summary = arguments.handler(arguments)
    except (ValueError, RuntimeError, OSError, StoreError) as error:
        print(f"refused: {error}", file=sys.stderr)
        return 2
    print(json.dumps(summary, ensure_ascii=False, indent=1, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
