"""Versioned, text-free receipts for model-written image-reference readings (R-255)."""

from __future__ import annotations

import hashlib
import json
import unicodedata
from collections.abc import Sequence
from dataclasses import dataclass
from typing import TYPE_CHECKING, Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, StrictBool, StrictInt, StrictStr

from image_correction.config import ImageReaderSettings
from image_correction.json_depth import MAX_STORED_JSON_DEPTH, loads_bounded

if TYPE_CHECKING:
    from image_correction.reader_judges import ReaderIdentity

Digest = Annotated[StrictStr, Field(pattern=r"^[0-9a-f]{64}$")]
Text = Annotated[StrictStr, Field(min_length=1)]
Index = Annotated[StrictInt, Field(ge=1)]


def digest(value: object) -> str:
    return hashlib.sha256(
        json.dumps(
            value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False
        ).encode("utf-8")
    ).hexdigest()


@dataclass(frozen=True, slots=True)
class ModelTextField:
    path: str
    text: str
    writer: ReaderIdentity
    stated_indexes: tuple[int, ...]
    additional_writers: tuple[ReaderIdentity, ...] = ()


@dataclass(frozen=True, slots=True)
class UserTextField:
    """An explicit human-authored field; never an absent model-writer identity."""

    path: str
    text: str
    stated_indexes: tuple[int, ...]


class ContractValue(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, hide_input_in_errors=True)


class IndexAnswer(ContractValue):
    index: Index
    # A negated reference is mentioned, distinct from an absent reference.
    verdict: Literal["affirmed", "negated", "absent", "unknown"]


class FieldAnswer(ContractValue):
    field_id: Text
    presence: Literal["present", "absent", "unknown"]
    outside_roster: StrictBool | None
    indexes: tuple[IndexAnswer, ...]


class ReadingReply(ContractValue):
    request_sha256: Digest
    binding_sha256: Digest
    fields: tuple[FieldAnswer, ...]


class ReadingReceipt(ContractValue):
    schema_version: Literal["model-text-reading/1"]
    request_sha256: Digest
    binding_sha256: Digest
    template_sha256: Digest
    response_sha256: Digest
    # Strict index-only JSON, never the field text. Binds stored verdicts to the exact reply.
    response_json: StrictStr
    reader_provider_id: Text
    reader_model_id: Text
    relations: tuple[
        Literal["same_model", "same_provider_different_model", "different_provider", "user_text"],
        ...,
    ]
    fields: tuple[FieldAnswer, ...]


class WriterIdentity(ContractValue):
    provider_id: Text
    model_id: Text


class FieldWriter(WriterIdentity):
    path: Text
    additional_writers: tuple[WriterIdentity, ...] = ()


class PlanTextReading(ContractValue):
    """Profile snapshot inside the existing profile-bound plan evidence, never a new policy."""

    receipt: ReadingReceipt
    plan_sha256: Digest
    settings: ImageReaderSettings
    max_envelope_bytes: Annotated[StrictInt, Field(gt=0)]
    roster: tuple[Digest, ...]
    allow_cloud: StrictBool
    writers: tuple[FieldWriter, ...]


def binding_payload(
    *,
    fields: Sequence[ModelTextField | UserTextField],
    roster: Sequence[str],
    settings: ImageReaderSettings,
    reader: ReaderIdentity,
    request_sha256: str,
    template_sha256: str,
    allow_cloud: bool,
    max_envelope_bytes: int,
) -> dict[str, object]:
    from image_correction.reader_judges import reader_relation

    if not fields or len({field.path for field in fields}) != len(fields):
        raise ValueError("model text requires unique, nonempty field coverage")
    for value in (request_sha256, template_sha256, *roster):
        if len(value) != 64 or any(char not in "0123456789abcdef" for char in value):
            raise ValueError(
                "model text requires bound request, template and ordered image digests"
            )
    records = []
    for field in fields:
        user_text = isinstance(field, UserTextField)
        writer: ReaderIdentity | None
        writers: tuple[ReaderIdentity, ...]
        if isinstance(field, ModelTextField):
            writer = field.writer
            writers = (field.writer, *field.additional_writers)
        else:
            writer, writers = None, ()
        if (
            not field.path
            or not isinstance(field.text, str)
            or (not user_text and (writer is None or not writer.provider_id or not writer.model_id))
            or any(unicodedata.category(c) in {"Cf", "Cs"} for c in field.text)
        ):
            raise ValueError(
                "model text field/writer is missing or contains invisible/invalid characters"
            )
        if any(
            type(index) is not int or not 1 <= index <= len(roster)
            for index in field.stated_indexes
        ) or len(set(field.stated_indexes)) != len(field.stated_indexes):
            raise ValueError("writer-stated image indexes are unbound or duplicated")
        if any(item is None or not item.provider_id or not item.model_id for item in writers):
            raise ValueError("model-text contributors require verified identities")
        if len({(item.provider_id, item.model_id) for item in writers}) != len(writers):
            raise ValueError("model-text contributors must be unique")
        relation = "user_text" if user_text else reader_relation(reader, writers)
        if settings.require_different_model and relation == "same_model":
            raise ValueError(
                "model text reader is the actual writer while independence is required"
            )
        records.append(
            {
                "path": field.path,
                "text_sha256": hashlib.sha256(field.text.encode("utf-8")).hexdigest(),
                "normalized_text_sha256": hashlib.sha256(
                    unicodedata.normalize("NFKC", field.text).encode("utf-8")
                ).hexdigest(),
                "writer_provider_id": None if writer is None else writer.provider_id,
                "writer_model_id": None if writer is None else writer.model_id,
                "additional_writers": [
                    {"provider_id": item.provider_id, "model_id": item.model_id}
                    for item in writers[1:]
                ],
                "stated_indexes": sorted(field.stated_indexes),
                "relation": relation,
            }
        )
    return {
        "schema_version": "model-text-reading/1",
        "request_sha256": request_sha256,
        "fields": records,
        "ordered_roster": list(roster),
        "settings": settings.model_dump(mode="json"),
        "reader_provider_id": reader.provider_id,
        "reader_model_id": reader.model_id,
        "template_sha256": template_sha256,
        "allow_cloud": allow_cloud,
        "max_envelope_bytes": max_envelope_bytes,
    }


def _unique_object(pairs: list[tuple[str, object]]) -> dict[str, object]:
    result: dict[str, object] = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("duplicate model-text reply key")
        result[key] = value
    return result


def _reject_constant(value: str) -> None:
    raise ValueError("nonfinite model-text reply number")


def parse_reply(content: str) -> ReadingReply:
    return ReadingReply.model_validate(
        loads_bounded(
            content,
            max_depth=MAX_STORED_JSON_DEPTH,
            object_pairs_hook=_unique_object,
            parse_constant=_reject_constant,
        )
    )


class ReadingAnswerError(ValueError):
    """Validated diagnostic sets only; a refused answer is never a receipt."""

    def __init__(self, code: str, confirmed: tuple[int, ...], unknown: tuple[int, ...]) -> None:
        self.code, self.confirmed, self.unknown = code, confirmed, unknown
        super().__init__(code)


def require_complete_answers(
    answers: Sequence[FieldAnswer],
    fields: Sequence[ModelTextField | UserTextField],
    roster: Sequence[str],
) -> None:
    ids = [f"F{index}" for index in range(1, len(fields) + 1)]
    if [answer.field_id for answer in answers] != ids:
        raise ValueError("reader reply field ids must match complete ordered coverage")
    for answer, field in zip(answers, fields, strict=True):
        if [item.index for item in answer.indexes] != list(range(1, len(roster) + 1)):
            raise ValueError("reader reply requires every ordered image question exactly once")
        mentioned = tuple(
            item.index for item in answer.indexes if item.verdict in {"affirmed", "negated"}
        )
        unknown = tuple(item.index for item in answer.indexes if item.verdict == "unknown")
        if (
            answer.presence == "unknown"
            or answer.outside_roster is not False
            or any(item.verdict == "unknown" for item in answer.indexes)
        ):
            raise ReadingAnswerError("unknown" if unknown else "unbound", mentioned, unknown)
        if (answer.presence == "present") != bool(mentioned):
            raise ValueError("whole-text presence and per-image reading disagree")
        if mentioned != tuple(sorted(field.stated_indexes)):
            raise ReadingAnswerError("mismatch", mentioned, ())


def plan_reading_matches_profile(
    proof: PlanTextReading, resolved: object, *, allow_cloud: bool
) -> bool:
    """A receipt's policy snapshot cannot choose its own authority during durable replay."""
    from image_correction.config import ResolvedRuntimeSettings
    from image_correction.reader_judges import configured_reader_identity

    if not isinstance(resolved, ResolvedRuntimeSettings):
        return False
    planner = resolved.settings.requirement_planner
    if planner is None:
        return False
    try:
        expected = configured_reader_identity(resolved, planner.language_fields.model_text_reader)
        return (
            proof.settings == planner.language_fields.model_text_reader
            and proof.max_envelope_bytes == planner.max_response_bytes
            and proof.allow_cloud == (allow_cloud is True)
            and proof.receipt.reader_provider_id == expected.provider_id
            and proof.receipt.reader_model_id == expected.model_id
        )
    except (TypeError, ValueError, KeyError):
        return False


def verify_receipt(
    receipt: ReadingReceipt,
    *,
    fields: Sequence[ModelTextField | UserTextField],
    roster: Sequence[str],
    settings: ImageReaderSettings,
    reader: ReaderIdentity,
    request_sha256: str,
    template_sha256: str,
    allow_cloud: bool,
    max_envelope_bytes: int,
) -> bool:
    """Replay only deterministic bindings; this function has no client or call capability."""
    from image_correction.reader_judges import reader_relation

    try:
        if settings.mode != "judge" or not isinstance(receipt, ReadingReceipt):
            return False
        payload = binding_payload(
            fields=fields,
            roster=roster,
            settings=settings,
            reader=reader,
            request_sha256=request_sha256,
            template_sha256=template_sha256,
            allow_cloud=allow_cloud,
            max_envelope_bytes=max_envelope_bytes,
        )
        response = receipt.response_json.encode("utf-8")
        if (
            len(response) > max_envelope_bytes
            or hashlib.sha256(response).hexdigest() != receipt.response_sha256
        ):
            return False
        parsed = parse_reply(receipt.response_json)
        if (
            parsed.request_sha256 != request_sha256
            or parsed.binding_sha256 != receipt.binding_sha256
            or parsed.fields != receipt.fields
        ):
            return False
        require_complete_answers(receipt.fields, fields, roster)
        return (
            receipt.request_sha256 == request_sha256
            and receipt.binding_sha256 == digest(payload)
            and receipt.template_sha256 == template_sha256
            and receipt.reader_provider_id == reader.provider_id
            and receipt.reader_model_id == reader.model_id
            and receipt.relations
            == tuple(
                "user_text"
                if isinstance(field, UserTextField)
                else reader_relation(reader, (field.writer, *field.additional_writers))
                for field in fields
            )
        )
    except (ValueError, TypeError):
        return False
