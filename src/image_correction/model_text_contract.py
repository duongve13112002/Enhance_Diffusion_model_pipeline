"""Versioned, text-free receipts for model-written image-reference readings (R-255)."""

from __future__ import annotations

import hashlib
import json
import unicodedata
from collections.abc import Sequence
from dataclasses import dataclass
from typing import TYPE_CHECKING, Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, StrictBool, StrictInt, StrictStr, ValidationError

from image_correction.config import ImageReaderSettings
from image_correction.json_depth import MAX_STORED_JSON_DEPTH, JsonDepthError, loads_bounded
from image_correction.references import (
    ReferenceBinding,
    StoreReaderPolicy,
    StoreTransferBatch,
    StoreTransferProof,
    StoreTransferSource,
)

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


class RefusedReading(ContractValue):
    """An earlier reply of the same read that was refused as unbound (decision 936).

    Audit evidence only: the accepted reply is ``ReadingReceipt.response_json`` and nothing
    in this record ever supplies an answer. The reply is index-only JSON, never field text.
    """

    code: Literal["unbound"]
    response_sha256: Digest
    response_json: StrictStr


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
    # Replies refused as unbound before ``response_json`` was accepted, oldest first. Absent from
    # the dump while empty, so a receipt from a single reply keeps its bytes.
    refused: tuple[RefusedReading, ...] = Field(default=(), exclude_if=lambda value: not value)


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


class ReplyValidationError(ValueError):
    """A model-text reply refusal described only by a contract location or check."""


# Protocol-bound schema names. Pydantic locations can also contain keys from the reply.
_REPLY_SCHEMA_FIELDS = frozenset(
    {
        "request_sha256",
        "binding_sha256",
        "fields",
        "field_id",
        "presence",
        "outside_roster",
        "indexes",
        "index",
        "verdict",
    }
)


def _unique_object(pairs: list[tuple[str, object]]) -> dict[str, object]:
    result: dict[str, object] = {}
    for key, value in pairs:
        if key in result:
            raise ReplyValidationError("json.duplicate_key")
        result[key] = value
    return result


def _reject_constant(value: str) -> None:
    raise ReplyValidationError("json.nonfinite_number")


def parse_reply(content: str) -> ReadingReply:
    try:
        payload = loads_bounded(
            content,
            max_depth=MAX_STORED_JSON_DEPTH,
            object_pairs_hook=_unique_object,
            parse_constant=_reject_constant,
        )
    except ReplyValidationError:
        raise
    except JsonDepthError:
        raise ReplyValidationError("json.depth") from None
    except json.JSONDecodeError:
        raise ReplyValidationError("json.syntax") from None
    except ValueError:
        # For example, the decoder's integer conversion can refuse an oversized number.
        raise ReplyValidationError("json.value") from None
    try:
        return ReadingReply.model_validate(payload)
    except ValidationError as error:
        issue = error.errors(include_input=False, include_context=False, include_url=False)[0]
        location = issue["loc"]
        path = ["schema"]
        if issue["type"] == "extra_forbidden":
            location = (*location[:-1], "extra_field")
        for part in location:
            if isinstance(part, int):
                path.append(str(part))
            else:
                path.append(part if part in _REPLY_SCHEMA_FIELDS else "extra_field")
        raise ReplyValidationError(".".join(path)) from None


class ReadingAnswerError(ValueError):
    """Validated diagnostic sets only; a refused answer is never a receipt.

    ``detail`` (set for an unresolved answer) lists the refused answer's enumerated values, never
    field text, so a failed job record shows which value the reader gave.
    """

    def __init__(
        self,
        code: str,
        confirmed: tuple[int, ...],
        unknown: tuple[int, ...],
        detail: str | None = None,
    ) -> None:
        self.code, self.confirmed, self.unknown, self.detail = code, confirmed, unknown, detail
        super().__init__(code)


def _unresolved_detail(position: int, answer: FieldAnswer, unknown: tuple[int, ...]) -> str:
    """Only closed vocabularies and integers: presence, outside_roster, unknown indexes."""

    outside = "null" if answer.outside_roster is None else str(answer.outside_roster).lower()
    listed = ",".join(str(index) for index in unknown) or "-"
    return (
        f"field=F{position + 1} presence={answer.presence} outside_roster={outside} "
        f"unknown_indexes={listed}"
    )


def _outside_roster_resolved(answer: FieldAnswer, roster_size: int) -> bool:
    """True when ``outside_roster`` settles that no reference names an unaligned image.

    ``false`` always does. ``null`` means "unknown alignment" (the reader prompt allows it only
    with listed images); it settles the question only when nothing is referenced at all, because
    then no alignment can be unknown: a listed roster, presence ``absent`` and every listed image
    ``absent``. ``true`` and every other ``null`` stay unresolved (fail closed). An empty roster
    never takes the null path: its prompt rule is "true or false, never null".
    """

    if answer.outside_roster is False:
        return True
    return (
        answer.outside_roster is None
        and roster_size > 0
        and answer.presence == "absent"
        and all(item.verdict == "absent" for item in answer.indexes)
    )


def require_complete_answers(
    answers: Sequence[FieldAnswer],
    fields: Sequence[ModelTextField | UserTextField],
    roster: Sequence[str],
) -> None:
    ids = [f"F{index}" for index in range(1, len(fields) + 1)]
    if [answer.field_id for answer in answers] != ids:
        raise ReplyValidationError("fields.field_id_order")
    for position, (answer, field) in enumerate(zip(answers, fields, strict=True)):
        if [item.index for item in answer.indexes] != list(range(1, len(roster) + 1)):
            raise ReplyValidationError(f"fields.{position}.indexes_order")
        mentioned = tuple(
            item.index for item in answer.indexes if item.verdict in {"affirmed", "negated"}
        )
        unknown = tuple(item.index for item in answer.indexes if item.verdict == "unknown")
        if (
            answer.presence == "unknown"
            or not _outside_roster_resolved(answer, len(roster))
            or any(item.verdict == "unknown" for item in answer.indexes)
        ):
            raise ReadingAnswerError(
                "unknown" if unknown else "unbound",
                mentioned,
                unknown,
                _unresolved_detail(position, answer, unknown),
            )
        if (answer.presence == "present") != bool(mentioned):
            raise ReplyValidationError(f"fields.{position}.presence_consistency")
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
        expected = configured_reader_identity(
            resolved, planner.language_fields.model_text_reader, backend_role="model_text_reader"
        )
        return (
            proof.settings == planner.language_fields.model_text_reader
            and proof.max_envelope_bytes == planner.max_response_bytes
            and proof.allow_cloud == (allow_cloud is True)
            and proof.receipt.reader_provider_id == expected.provider_id
            and proof.receipt.reader_model_id == expected.model_id
        )
    except (TypeError, ValueError, KeyError):
        return False


def _refused_replies_valid(
    receipt: ReadingReceipt,
    fields: Sequence[ModelTextField | UserTextField],
    roster: Sequence[str],
    settings: ImageReaderSettings,
    request_sha256: str,
    max_envelope_bytes: int,
) -> bool:
    """Every recorded earlier reply is a real unbound refusal of this very request and binding.

    Fail closed: a record that is not refused as exactly ``unbound`` under the strict contract,
    belongs to another request or binding, or exceeds the profile's re-read count voids the
    receipt, so a receipt cannot carry an answer other than the accepted one.
    """
    if len(receipt.refused) > settings.max_unbound_rereads:
        return False
    for item in receipt.refused:
        raw = item.response_json.encode("utf-8")
        if len(raw) > max_envelope_bytes or hashlib.sha256(raw).hexdigest() != item.response_sha256:
            return False
        earlier = parse_reply(item.response_json)
        if (
            earlier.request_sha256 != request_sha256
            or earlier.binding_sha256 != receipt.binding_sha256
        ):
            return False
        try:
            require_complete_answers(earlier.fields, fields, roster)
        except ReadingAnswerError as refusal:
            if refusal.code != "unbound":
                return False
        else:
            return False
    return True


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
        if not _refused_replies_valid(
            receipt, fields, roster, settings, request_sha256, max_envelope_bytes
        ):
            return False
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


class StoreTransferSetupError(ValueError):
    """A store has no current reader policy; it requires explicit re-stamping."""


def store_digest(value: object) -> str:
    from image_correction.knowledge_contracts import canonical_json_bytes

    return hashlib.sha256(canonical_json_bytes(value)).hexdigest()


def store_batch_binding(
    policy: StoreReaderPolicy,
    sources: Sequence[StoreTransferSource],
    phrases: Sequence[str],
) -> tuple[str, str]:
    """Canonical store hashing; phrase identities always refer to the original UTF-8 bytes."""
    request = store_digest(
        {
            "contract_version": "store-transfer-reading/1",
            "policy": policy.model_dump(mode="python"),
            "sources": [source.model_dump(mode="python") for source in sources],
        }
    )
    return request, store_digest({"request_sha256": request, "phrase_sha256": list(phrases)})


def require_store_reader_policy(
    actual: StoreReaderPolicy | None,
    expected: StoreReaderPolicy | None,
    *,
    has_phrases: bool,
) -> None:
    if has_phrases and (
        actual is None or expected is None or expected.mode != "judge" or actual != expected
    ):
        raise StoreTransferSetupError(
            "store_transfer_reader_policy_stale: explicit re-stamp required"
        )


def store_batch_answers(batch: StoreTransferBatch) -> tuple[FieldAnswer, ...]:
    """Recheck durable response/bindings; semantic refusals are complete answers, not errors."""
    if batch.contract_version != "store-transfer-reading/1":
        raise ValueError("store reading contract version changed")
    phrase_ids = batch.phrase_sha256
    if not phrase_ids or len(set(phrase_ids)) != len(phrase_ids):
        raise ValueError("store reading phrase coverage is not unique")
    if len(set(batch.sources)) != len(batch.sources) or not batch.sources:
        raise ValueError("store reading sources are not unique")
    if {source.phrase_sha256 for source in batch.sources} != set(phrase_ids):
        raise ValueError("store reading sources and phrases differ")
    request, binding = store_batch_binding(batch.policy, batch.sources, phrase_ids)
    response = batch.response_json.encode("utf-8")
    if (
        len(response) > batch.policy.max_envelope_bytes
        or hashlib.sha256(response).hexdigest() != batch.response_sha256
        or (batch.request_sha256, batch.binding_sha256) != (request, binding)
    ):
        raise ValueError("store reading response or binding changed")
    reply = parse_reply(batch.response_json)
    if (reply.request_sha256, reply.binding_sha256) != (request, binding):
        raise ValueError("store reading reply belongs to another batch")
    if tuple(answer.field_id for answer in reply.fields) != tuple(
        f"F{index}" for index in range(1, len(phrase_ids) + 1)
    ) or any(answer.indexes for answer in reply.fields):
        raise ValueError("store reading requires complete ordered, roster-free answers")
    return reply.fields


def verify_store_transfer(
    proof: StoreTransferProof | None,
    text: str,
    transfer_role: Literal["allowed", "prohibited"],
    expected: StoreReaderPolicy,
) -> bool:
    """Offline phrase allowlist; no model, language, spelling or number checker."""
    if not isinstance(proof, StoreTransferProof) or expected.mode != "judge":
        return False
    try:
        phrase_hash = hashlib.sha256(text.encode("utf-8")).hexdigest()
        source = StoreTransferSource(
            record_id=proof.record_id,
            payload_sha256=proof.payload_sha256,
            transfer_role=transfer_role,
            phrase_sha256=phrase_hash,
        )
        matches = []
        for batch in proof.batches:
            if batch.policy != expected or source not in batch.sources:
                continue
            answers = store_batch_answers(batch)
            answer = answers[batch.phrase_sha256.index(phrase_hash)]
            matches.append(answer.presence == "absent" and answer.outside_roster is False)
        return len(matches) == 1 and matches[0]
    except (ValueError, TypeError, UnicodeError):
        return False


def certified_store_binding(
    binding: ReferenceBinding, expected: StoreReaderPolicy
) -> ReferenceBinding | None:
    """Project prompt text without rewriting the frozen source policy or its evidence."""
    from image_correction.auto_reference_safety import transfer_text_is_safe

    proof = binding.store_transfer_proof
    if any(
        not transfer_text_is_safe(text)
        or not verify_store_transfer(proof, text, "prohibited", expected)
        for text in binding.prohibited_transfers
    ):
        return None
    allowed = frozenset(
        text
        for text in binding.allowed_transfers
        if transfer_text_is_safe(text) and verify_store_transfer(proof, text, "allowed", expected)
    )
    return ReferenceBinding.model_validate(
        {**binding.model_dump(mode="python"), "allowed_transfers": allowed}
    )


def certified_prompt_binding(binding: ReferenceBinding) -> ReferenceBinding | None:
    """A projection of upstream profile-checked store evidence, without changing raw bindings."""
    from image_correction.model_text_reader import MODEL_TEXT_TEMPLATE_SHA256

    proof = binding.store_transfer_proof
    if proof is None or not proof.batches:
        return None
    policy = proof.batches[0].policy
    if policy.template_sha256 != MODEL_TEXT_TEMPLATE_SHA256 or any(
        batch.policy != policy for batch in proof.batches
    ):
        return None
    return certified_store_binding(binding, policy)


def require_certified_editor_transfers(reference: object) -> None:
    """Recheck store-derived prompt bytes, including a caller that bypassed model validation."""
    proof = getattr(reference, "store_transfer_proof", None)
    if proof is None:
        # User-only references and application-owned fixture scopes have no store writer.
        return
    if not isinstance(proof, StoreTransferProof) or not proof.batches:
        raise ValueError("reference_transfer_unsafe")
    from image_correction.model_text_reader import MODEL_TEXT_TEMPLATE_SHA256

    policy = proof.batches[0].policy
    if policy.template_sha256 != MODEL_TEXT_TEMPLATE_SHA256:
        raise ValueError("reference_transfer_unsafe")
    for text in getattr(reference, "allowed_transfers", ()):
        if not verify_store_transfer(proof, text, "allowed", policy):
            raise ValueError("reference_transfer_unsafe")
    for text in getattr(reference, "do_not_transfer", ()):
        # Protocol-bound: support assembly's exact application-owned default-deny instruction.
        if text == "all properties not explicitly allowed":
            continue
        if not verify_store_transfer(proof, text, "prohibited", policy):
            raise ValueError("reference_transfer_unsafe")
