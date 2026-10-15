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
  user permission". It makes no API call and opens the Claude ledger read-only.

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
import sqlite3
import sys
import time
from collections.abc import Mapping, Sequence
from fractions import Fraction
from pathlib import Path
from typing import Any

import yaml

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


def _attachment(path: Path, label: str) -> tuple[Any, dict[str, Any]]:
    from PIL import Image

    from image_correction.qwen_client import InlineImageAttachment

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
    sent_sha = hashlib.sha256(data).hexdigest()
    record = {
        "file": path.name,
        "source_sha256": hashlib.sha256(source).hexdigest(),
        "sent_sha256": sent_sha,
        "media_type": media_type,
        "width": width,
        "height": height,
    }
    attachment = InlineImageAttachment(
        label=label,
        image_id=sent_sha,
        sha256=sent_sha,
        media_type=media_type,
        width=width,
        height=height,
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
    return asyncio.run(embed_texts(knowledge, vectors_root, names, sorted(set(documents.values()))))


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
                    content, self_retrieval_rejections(concept_id, scores), REJECT_SELF_RETRIEVAL
                )
                rejections = (*rejections, *dropped)
            failure = card_failure(content, settings)
        if failure is not None:
            content = CardContent(
                names=tuple((lang, ()) for lang in settings.language_list), captions=()
            )
        card = ConceptCard(
            concept_id=concept_id,
            route="local_vlm",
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


def calendar_day_calls(ledger: Path, zone_name: str, now: float) -> int:
    """Claude calls (any purpose, weighted by attempts) reserved since local midnight.

    Read-only (``mode=ro``); a row without a timestamp counts, so the result can only
    over-count. A missing ledger means no call was ever made on this host.
    """

    from image_correction.claude_usd_budget import resolve_time_zone

    if not ledger.exists():
        return 0
    zone = resolve_time_zone(zone_name)
    midnight = dt.datetime.fromtimestamp(now, zone).replace(
        hour=0, minute=0, second=0, microsecond=0
    )
    uri = ledger.resolve().as_uri() + "?mode=ro"
    placeholders = ",".join("?" for _ in _LEDGER_UNCOUNTED_STATES)
    connection = sqlite3.connect(uri, uri=True)
    try:
        value = connection.execute(
            "SELECT COALESCE(SUM(COALESCE(s.attempts, 1)), 0) FROM claude_call_reservations r "
            "LEFT JOIN claude_escalation_spend s ON s.call_id = r.call_id "
            f"WHERE (r.reserved_at IS NULL OR r.reserved_at >= ?) "
            f"AND r.state NOT IN ({placeholders})",
            (midnight.timestamp(), *_LEDGER_UNCOUNTED_STATES),
        ).fetchone()[0]
    finally:
        connection.close()
    return int(value)


def _escalation_order(failed: Sequence[str], categories: Mapping[str, str], seed: int) -> list[str]:
    """Real concepts first, then the rest; a seeded hash orders each group."""

    def key(concept_id: str) -> tuple[int, str]:
        digest = hashlib.sha256(f"{seed}:{concept_id}".encode()).hexdigest()
        return (0 if categories[concept_id] == REAL_CATEGORY else 1, digest)

    return sorted(failed, key=key)


def command_plan_escalation(arguments: argparse.Namespace) -> dict[str, Any]:
    from image_correction.claude_usd_budget import (
        ClaudeUsdCall,
        attempt_worst_case,
        price_for,
        resolve_time_zone,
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
        card["concept_id"]: card["failure_reason"] for card in cards if card["status"] == "failed"
    }
    order = _escalation_order(
        list(failed), {cid: concepts[cid].category for cid in failed}, settings.escalation_seed
    )
    ledger = inside(root, Path(claude.ledger.path))
    now = time.time()
    spent_today = calendar_day_calls(ledger, settings.calendar_day_zone, now)
    attempts = claude.attempts_per_call
    room = max(0, settings.max_cloud_calls_per_calendar_day - spent_today) // attempts
    planned_count = min(len(order), settings.max_cloud_calls_per_run, room)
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
        "deferred": [
            {"concept_id": cid, "reason": "cloud_budget_exhausted"} for cid in order[planned_count:]
        ],
        "calendar_day_zone": settings.calendar_day_zone,
        "calls_today_before_run": spent_today,
        "max_cloud_calls_per_run": settings.max_cloud_calls_per_run,
        "max_cloud_calls_per_calendar_day": settings.max_cloud_calls_per_calendar_day,
        "worst_case_usd_total": f"{float(total):.6f}",
        # The USD guard refuses every call of a month whose credit is absent or too small.
        "monthly_credit_usd": claude.escalation.budget.usd.monthly_credit_usd.get(
            dt.datetime.fromtimestamp(
                now, resolve_time_zone(claude.escalation.budget.usd.time_zone)
            ).strftime("%Y-%m")
        ),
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
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    arguments = build_parser().parse_args(argv)
    try:
        summary = arguments.handler(arguments)
    except (ValueError, RuntimeError, OSError, sqlite3.Error, StoreError) as error:
        print(f"refused: {error}", file=sys.stderr)
        return 2
    print(json.dumps(summary, ensure_ascii=False, indent=1, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
