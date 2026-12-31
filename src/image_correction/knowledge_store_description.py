"""Pre-PIN representative description schedule and reply validation."""

from __future__ import annotations

from collections import Counter, defaultdict
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, replace
from hashlib import sha256
from typing import Any

from pydantic import ValidationError

from image_correction.concept_selection_prompts import read_strict_reply
from image_correction.knowledge_contracts import ConceptPayload, canonical_json_bytes
from image_correction.knowledge_curator_import import (
    CuratorImportError,
    PlannedImport,
    draft_record,
)
from image_correction.knowledge_declared_names_settings import StoreDescriptionSettings
from image_correction.knowledge_store_description_wire import (
    DESCRIPTION_PROTOCOL,
    DESCRIPTION_SYSTEM,
    DescriptionReply,
    description_request_sha256,
)
from image_correction.reference_representatives import (
    ReferenceSelectionSettings,
    RepresentativePicture,
    select_representatives,
)
from image_correction.references import ReferenceConcept


@dataclass(frozen=True, slots=True)
class DescriptionItem:
    concept_id: str
    keyword: str
    context: str
    pictures: tuple[str, ...]
    max_characters: int

    def prompt_data(self) -> dict[str, Any]:
        return {
            "concept_id": self.concept_id,
            "keyword": self.keyword,
            "context": self.context,
            "picture_sha256": self.pictures,
            "max_description_characters": self.max_characters,
        }


@dataclass(frozen=True, slots=True)
class DescriptionPicture:
    path: str
    sha256: str
    size: int


@dataclass(frozen=True, slots=True)
class DescriptionCall:
    folder: str
    items: tuple[DescriptionItem, ...]
    pictures: tuple[DescriptionPicture, ...]
    max_description_characters: int

    def user_text(self) -> str:
        return canonical_json_bytes(
            {
                "max_description_characters": self.max_description_characters,
                "items": [item.prompt_data() for item in self.items],
            }
        ).decode("utf-8")

    @property
    def sha256(self) -> str:
        return description_request_sha256(
            self.user_text(), tuple(picture.sha256 for picture in self.pictures)
        )

    def report(self) -> dict[str, Any]:
        return {
            "folder": self.folder,
            "concept_ids": [item.concept_id for item in self.items],
            "pictures": [
                {"path": picture.path, "sha256": picture.sha256, "bytes": picture.size}
                for picture in self.pictures
            ],
            "request_sha256": self.sha256,
        }


@dataclass(frozen=True, slots=True)
class DescriptionSchedule:
    provider: str
    model: str
    paid: bool
    source_sha256: str
    config_sha256: str
    vector_sha256: str
    call_limit: int
    calls: tuple[DescriptionCall, ...]
    released_claims: tuple[str, ...] = ()
    full_schedule_sha256: str | None = None

    def content(self) -> dict[str, Any]:
        per_folder: dict[str, int] = defaultdict(int)
        for call in self.calls:
            per_folder[call.folder] += 1
        content = {
            "version": DESCRIPTION_PROTOCOL,
            "provider": self.provider,
            "model": self.model,
            "source_sha256": self.source_sha256,
            "config_sha256": self.config_sha256,
            "vector_sha256": self.vector_sha256,
            "budget": {
                "max_calls": self.call_limit,
                "planned_calls": len(self.calls),
                "paid_calls": len(self.calls) if self.paid else 0,
            },
            "calls_by_provider": {self.provider: len(self.calls)},
            "calls_by_folder": dict(per_folder),
            "calls": [call.report() for call in self.calls],
        }
        if self.released_claims:
            content["released_claims"] = self.released_claims
        if self.full_schedule_sha256 is not None:
            content["full_schedule_sha256"] = self.full_schedule_sha256
        return content

    @property
    def sha256(self) -> str:
        return digest(self.content())

    def report(self) -> dict[str, Any]:
        return {**self.content(), "schedule_sha256": self.sha256}


def digest(value: object) -> str:
    return sha256(canonical_json_bytes(value)).hexdigest()


def plan_description_calls(
    planned: PlannedImport,
    settings: StoreDescriptionSettings,
    selection: ReferenceSelectionSettings,
    read_vector: Callable[[str], tuple[float, ...] | None],
    *,
    source_sha256: str,
    config_sha256: str,
    provider: str,
    model: str,
    paid: bool,
    max_description_characters: int,
) -> DescriptionSchedule:
    """Select on cached vectors, then pack whole pictures and items in stable folder order."""
    by_folder: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for topic in planned.origin.get("drafts", ()):
        by_folder[topic["folder"]].append(topic)
    eligible = {folder: rows for folder, rows in by_folder.items() if len(rows) > 1}
    occurrences = Counter(topic["concept_id"] for rows in eligible.values() for topic in rows)
    fixed: dict[str, set[str]] = defaultdict(set)
    for rows in by_folder.values():
        if len(rows) == 1:
            fixed[rows[0]["concept_id"]].add(rows[0]["description"])
    allowances = {}
    for concept_id, count in occurrences.items():
        texts = fixed[concept_id]
        fixed_length = sum(map(len, texts)) + 2 * (len(texts) + count - 1)
        available = max_description_characters - fixed_length
        if available < count:
            raise CuratorImportError(
                f"max_description_characters={max_description_characters} for {concept_id} "
                f"needs at least {fixed_length + count} characters across {count} model rows"
            )
        allowances[concept_id] = available // count
    pictures: dict[str, list[RepresentativePicture]] = defaultdict(list)
    by_path: dict[str, str] = {}
    vectors: dict[str, tuple[float, ...]] = {}
    missing = 0
    for picture in planned.origin.get("pictures", ()):
        folder, _ = picture["path"].split("/", 1)
        if folder not in eligible:
            continue
        picture_sha256 = picture["sha256"]
        vector = read_vector(picture_sha256)
        if vector is None:
            missing += 1
            continue
        vectors[picture_sha256] = vector
        path = picture["path"]
        concept_ids = tuple(sorted({link["concept_id"] for link in picture["links"]}))
        pictures[folder].append(
            RepresentativePicture(
                record_id=path, picture_sha256=picture_sha256, concept_ids=concept_ids
            )
        )
        by_path[path] = picture_sha256
    if missing:
        raise CuratorImportError(
            f"description representative cache is missing {missing} picture vectors"
        )
    sizes = {source.sha256: source.size for source in planned.sources.values()}
    calls: list[DescriptionCall] = []
    for folder, topics in sorted(eligible.items()):
        chosen = select_representatives(pictures[folder], vectors, selection)
        batch: list[DescriptionItem] = []
        for topic in topics:
            concept_id = topic["concept_id"]
            paths = chosen.get(concept_id)
            if not paths:
                raise CuratorImportError("description item has no representative picture")
            item = DescriptionItem(
                concept_id,
                topic["keyword"],
                topic["description"],
                tuple(by_path[path] for path in paths),
                allowances[concept_id],
            )
            trial = _make_call(
                folder, (*batch, item), pictures[folder], sizes, max_description_characters
            )
            if _fits(trial, settings):
                batch.append(item)
                continue
            if batch:
                calls.append(
                    _make_call(folder, batch, pictures[folder], sizes, max_description_characters)
                )
            trial = _make_call(folder, (item,), pictures[folder], sizes, max_description_characters)
            if not _fits(trial, settings):
                raise CuratorImportError("description item exceeds the configured request envelope")
            batch = [item]
        if batch:
            calls.append(
                _make_call(folder, batch, pictures[folder], sizes, max_description_characters)
            )
    return DescriptionSchedule(
        provider,
        model,
        paid,
        source_sha256,
        config_sha256,
        digest((settings.vector_binding_sha256, selection.sha256(), vectors)),
        settings.max_calls,
        tuple(calls),
    )


def require_description_reply_capacity(
    calls: Sequence[DescriptionCall], max_bytes: int, *, key: str = "max_reply_bytes"
) -> None:
    for call in calls:
        # Valid description characters occupy at most four bytes in canonical UTF-8 JSON.
        peak = len(
            canonical_json_bytes(
                {
                    "items": [
                        {
                            "concept_id": item.concept_id,
                            "picture_sha256": item.pictures,
                            "description": MAX_UTF8_CHARACTER * item.max_characters,
                        }
                        for item in call.items
                    ]
                }
            )
        )
        # A null value takes four bytes versus the six bytes for one maximum-width character.
        if peak > max_bytes:
            raise CuratorImportError(
                f"{key}={max_bytes} needs {peak} canonical bytes for {call.folder}"
            )


def _make_call(
    folder: str,
    items: Sequence[DescriptionItem],
    pictures: Sequence[RepresentativePicture],
    sizes: Mapping[str, int],
    max_characters: int,
) -> DescriptionCall:
    by_sha = {picture.picture_sha256: picture.record_id for picture in pictures}
    ordered = dict.fromkeys(sha for item in items for sha in item.pictures)
    return DescriptionCall(
        folder,
        tuple(items),
        tuple(DescriptionPicture(by_sha[sha], sha, sizes[sha]) for sha in ordered),
        max_characters,
    )


def _fits(call: DescriptionCall, settings: StoreDescriptionSettings) -> bool:
    return (
        len(call.items) <= settings.max_items_per_call
        and len(call.pictures) <= settings.max_images_per_call
        and sum(picture.size for picture in call.pictures) <= settings.max_image_bytes_per_call
        and len(
            canonical_json_bytes(
                (DESCRIPTION_SYSTEM, call.user_text(), DescriptionReply.model_json_schema())
            )
        )
        <= settings.max_prompt_bytes
    )


MAX_UTF8_CHARACTER = "\U00020000"


def validate_description_reply(
    content: str, call: DescriptionCall, max_bytes: int
) -> dict[str, str | None]:
    raw, failure = read_strict_reply(content, max_bytes=max_bytes)
    if failure is not None:
        raise CuratorImportError(f"description reply refused ({failure})")
    try:
        reply = DescriptionReply.model_validate(raw)
    except ValidationError:
        raise CuratorImportError("description reply shape refused") from None
    expected = {item.concept_id: item for item in call.items}
    actual: dict[str, str | None] = {}
    for item in reply.items:
        planned = expected.get(item.concept_id)
        if (
            planned is None
            or item.concept_id in actual
            or planned.pictures != tuple(item.picture_sha256)
        ):
            raise CuratorImportError("description reply roster mismatch")
        value = item.description
        if value is not None and len(value) > planned.max_characters:
            raise CuratorImportError("description reply contains an unverifiable item")
        try:
            ReferenceConcept.validate_description(value)
        except ValueError:
            raise CuratorImportError("description reply contains invalid concept text") from None
        actual[item.concept_id] = value
    if actual.keys() != expected.keys():
        raise CuratorImportError("description reply roster mismatch")
    return actual


def apply_descriptions(
    planned: PlannedImport,
    replies: Mapping[tuple[str, str], str | None],
    evidence: Sequence[dict[str, Any]],
    *,
    single_name_folder_first: bool,
    max_characters: int,
    upper_bound: bool = False,
) -> PlannedImport:
    """Rebuild concept drafts and review rows using the same validated descriptions."""
    drafts = planned.origin["drafts"]
    per_folder: dict[str, int] = defaultdict(int)
    for draft in drafts:
        per_folder[draft["folder"]] += 1
    grouped: dict[str, list[tuple[bool, str]]] = defaultdict(list)
    updated_topics = []
    for draft in drafts:
        key = (draft["folder"], draft["concept_id"])
        multi_name = per_folder[key[0]] > 1
        description = replies[key] if multi_name else draft["description"]
        if description is not None:
            grouped[key[1]].append((multi_name, description))
        updated_topics.append(
            {
                **draft,
                "description": description,
                "description_characters": 0 if description is None else len(description),
                "description_sha256": (
                    None if description is None else sha256(description.encode("utf-8")).hexdigest()
                ),
            }
        )
    records = []
    concepts = []
    for record in planned.records:
        payload = record.payload
        if isinstance(payload, ConceptPayload):
            entries = grouped.get(record.record_id, [])
            if single_name_folder_first:
                entries = sorted(entries, key=lambda entry: entry[0])
            if upper_bound:
                fixed_values = dict.fromkeys(value for multi, value in entries if not multi)
                values = [*fixed_values, *(value for multi, value in entries if multi)]
            else:
                values = list(dict.fromkeys(value for _, value in entries))
            description = "\n\n".join(values) or None
            if description is not None and len(description) > max_characters:
                raise CuratorImportError("merged model description exceeds the configured limit")
            concept = type(payload.concept).model_validate(
                {**payload.concept.model_dump(), "description": description}
            )
            record = draft_record(
                ConceptPayload(concept=concept),
                domain=record.domain,
                importer_id=record.created_by,
                now=record.created_at,
            )
            concepts.append(
                {
                    "concept_id": record.record_id,
                    "preferred_label": concept.preferred_label,
                    "description": description,
                    "payload_sha256": record.payload_sha256,
                }
            )
        records.append(record)
    return replace(
        planned,
        records=tuple(records),
        origin={
            **planned.origin,
            "drafts": updated_topics,
            "concepts": concepts,
            "description_evidence": list(evidence),
        },
    )
