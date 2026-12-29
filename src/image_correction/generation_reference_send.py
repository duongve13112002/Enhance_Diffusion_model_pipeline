"""Bring a generation job's references to its generator's bound (R3-GEN-REF-DOWNSCALE).

A self-hosted FLUX.2 listener refuses a reference above its pixel budget. The correction path
sends each reference through ``reference_downscale`` (decisions 55 and 59); this module does
the same for generation with the same two functions (``planned_reference_size`` and
``downscale_reference_png``: Lanczos, never cropped, never upscaled) and the cap, size
multiple, aspect tolerance, decode bound and size policy of the validated
``generation_pipeline.reference_send`` block. The regular FLUX generation pipeline encodes
each reference at its own size (``per_reference``, decision 447); ``keep_first_size`` keeps
only the references of the first sent one's size, for a pipeline that forces that size.

The plan is a pure function of the stored original bytes and that block, so a resumed job
recomputes the same sent bytes. Every reference that is kept has a record of its original
and sent size, byte count and SHA-256; every reference that is left out has a closed reason.
The kept references are renumbered 1..N in send order, so the code-owned roster names exactly
the images the generator receives. Acceptance and reference verification keep judging the
ORIGINAL bytes (``judged_against``). A Qwen-Image generator and the hosted OpenAI editor
are never resized for: a reference above the cap is dropped (``reference_downscale_unsupported``),
the others are sent as they are.
``reference_long_side`` (decision 349) is the user's size for a FLUX reference: ``None`` never
shrinks and a reference over the hardware bound raises ``ReferenceTooLargeError`` (the job fails
``reference_too_large_for_hardware``); a value shrinks to that long side and on to the bound,
never enlarges, and is recorded in the plan document only when set. The user's own references
(``user_references``) join the plan first, as synthetic records.
A hosted generator is not handled here (its references are staged under their frozen rights).
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any, Final

from image_correction.config import GenerationReferenceSendSettings
from image_correction.generation_references import GenerationReferenceRecord
from image_correction.image_headers import read_encoded_image_header
from image_correction.reference_downscale import (
    REFERENCE_ASPECT_DISTORTED,
    REFERENCE_DOWNSCALE_UNSUPPORTED,
    ReferenceDownscaleError,
    ReferenceTooLargeError,
    downscale_reference_png,
    planned_reference_size,
)

# Protocol-bound wire tokens of the job record and the cap vocabulary.
REFERENCE_SIZE_MISMATCH: Final = "reference_size_mismatch"
CAP_REFERENCE_SEND_DROPPED: Final = "reference_send_dropped"
REFERENCE_SEND_SCHEMA: Final = "generation-reference-send-v1"
JUDGED_AGAINST: Final = "original"
# Protocol-bound generator family tokens (``generation_pipeline_runtime.FAMILY_*``).
_FLUX_FAMILY: Final = "flux2"
_QWEN_FAMILY: Final = "qwen_image"
_OPENAI_FAMILY: Final = "openai_image"
# Families whose references are sent as they are or left out, never resized. For the hosted
# service a consent names the exact bytes, so a derivative would have none.
_UNRESIZED_FAMILIES: Final = frozenset({_QWEN_FAMILY, _OPENAI_FAMILY})
# Protocol-bound value of ``GenerationReferenceSendSettings.size_policy``.
_KEEP_FIRST_SIZE: Final = "keep_first_size"
_SIZE_POLICIES: Final = frozenset({_KEEP_FIRST_SIZE, "per_reference"})
_FAMILIES: Final = _UNRESIZED_FAMILIES | {_FLUX_FAMILY}


# Protocol-bound field sets of the job-record document and its closed drop reasons.
_SENT_KEYS: Final = frozenset(
    {
        "source_roster_index",
        "reference_asset_id",
        "original_sha256",
        "original_width",
        "original_height",
        "original_byte_count",
        "sent_sha256",
        "sent_width",
        "sent_height",
        "sent_byte_count",
        "downscaled",
    }
)
_DROPPED_KEYS: Final = frozenset(
    {"source_roster_index", "reference_asset_id", "original_sha256", "reason"}
)
_LONG_SIDE_KEY: Final = "reference_long_side"
_RECORD_KEYS: Final = frozenset(
    {
        "schema",
        "family",
        "size_policy",
        "max_pixels",
        "size_multiple",
        "max_decode_pixels",
        "max_aspect_error",
        "judged_against",
        "sent",
        "dropped",
        "sha256",
        "transmitted",
    }
)
_DROP_REASONS: Final = frozenset(
    {REFERENCE_SIZE_MISMATCH, REFERENCE_DOWNSCALE_UNSUPPORTED, REFERENCE_ASPECT_DISTORTED}
)
_HEX: Final = frozenset("0123456789abcdef")


class ReferenceSendBindingError(ValueError):
    """A reference's bytes are not the ones its record names, or its family is unknown."""


@dataclass(frozen=True, slots=True)
class ReferenceSendPlan:
    """The references that are sent, their bytes and what was left out."""

    records: tuple[GenerationReferenceRecord, ...]
    payloads: tuple[bytes, ...]
    sent: tuple[dict[str, Any], ...]
    dropped: tuple[dict[str, Any], ...]
    document: dict[str, Any]

    @property
    def downscaled(self) -> bool:
        return any(item["downscaled"] for item in self.sent)

    @property
    def sha256(self) -> str:
        return str(self.document["sha256"])


def plan_reference_send(
    records: Sequence[GenerationReferenceRecord],
    images: Mapping[str, bytes],
    settings: GenerationReferenceSendSettings,
    *,
    family: str,
) -> ReferenceSendPlan:
    """Plan what a generator of ``family`` receives for ``records`` (ordered, original bytes)."""

    if family not in _FAMILIES:
        raise ReferenceSendBindingError("reference family is unknown")
    kept: list[tuple[GenerationReferenceRecord, dict[str, Any], bytes]] = []
    dropped: list[dict[str, Any]] = []
    for record in records:
        original = images.get(record.blob_id)
        if original is None or hashlib.sha256(original).hexdigest() != record.blob_id:
            raise ReferenceSendBindingError("reference bytes are not the recorded bytes")
        try:
            header = read_encoded_image_header(
                original, max_image_pixels=settings.max_decode_pixels
            )
        except ValueError:
            dropped.append(_dropped(record, REFERENCE_DOWNSCALE_UNSUPPORTED))
            continue
        size = (header.width, header.height)
        data = original
        try:
            if family in _UNRESIZED_FAMILIES:
                # Above the cap the reference is left out.
                if size[0] * size[1] > settings.max_pixels:
                    raise ReferenceDownscaleError("a reference of this family is never resized")
                target = size
            else:
                # Decision 349: with a long side chosen the reference shrinks to it (and on to
                # the hardware bound); with none chosen an over-bound reference is refused.
                target = planned_reference_size(
                    size[0],
                    size[1],
                    settings.max_pixels,
                    settings.size_multiple,
                    settings.max_aspect_error,
                    long_side=settings.reference_long_side,
                    shrink=settings.reference_long_side is not None,
                )
                if target != size:
                    data = downscale_reference_png(
                        original, target, max_decode_pixels=settings.max_decode_pixels
                    )
                    sent_header = read_encoded_image_header(
                        data, max_image_pixels=settings.max_pixels
                    )
                    if (sent_header.width, sent_header.height) != target:
                        raise ReferenceSendBindingError("downscaled reference has the wrong size")
        except ReferenceTooLargeError:
            # A refusal of the job, not a silent drop: the profile chose no long side.
            raise
        except ReferenceDownscaleError as error:
            dropped.append(_dropped(record, error.code))
            continue
        kept.append((record, _entry(record, size, original, target, data), data))

    # Only a policy that models a pipeline forcing the first size drops for a size mismatch;
    # ``per_reference`` keeps every downscaled reference at its own size.
    if family == _FLUX_FAMILY and settings.size_policy == _KEEP_FIRST_SIZE and kept:
        anchor = (kept[0][1]["sent_width"], kept[0][1]["sent_height"])
        same = [item for item in kept if (item[1]["sent_width"], item[1]["sent_height"]) == anchor]
        survivors = {id(item) for item in same}
        dropped.extend(
            _dropped(item[0], REFERENCE_SIZE_MISMATCH) for item in kept if id(item) not in survivors
        )
        kept = same
    dropped.sort(key=lambda item: item["source_roster_index"])

    sent: list[dict[str, Any]] = []
    renumbered: list[GenerationReferenceRecord] = []
    for position, (record, entry, _data) in enumerate(kept, start=1):
        sent.append({"roster_index": position, **entry})
        renumbered.append(record.model_copy(update={"roster_index": position}))
    body: dict[str, Any] = {
        "schema": REFERENCE_SEND_SCHEMA,
        "family": family,
        "size_policy": settings.size_policy,
        "max_pixels": settings.max_pixels,
        "size_multiple": settings.size_multiple,
        "max_decode_pixels": settings.max_decode_pixels,
        "max_aspect_error": settings.max_aspect_error,
        "judged_against": JUDGED_AGAINST,
        "sent": sent,
        "dropped": dropped,
    }
    if settings.reference_long_side is not None:
        # Recorded only when chosen, so the digest of a record without it is unchanged.
        body["reference_long_side"] = settings.reference_long_side
    document = {**body, "sha256": _digest(body)}
    return ReferenceSendPlan(
        records=tuple(renumbered),
        payloads=tuple(data for _, _, data in kept),
        sent=tuple(sent),
        dropped=tuple(dropped),
        document=document,
    )


def verify_sent_bytes(plan: ReferenceSendPlan, payloads: Sequence[bytes]) -> None:
    """Require the bytes about to be sent to be exactly the recorded sent bytes."""

    if len(payloads) != len(plan.sent) or any(
        hashlib.sha256(data).hexdigest() != entry["sent_sha256"]
        or len(data) != entry["sent_byte_count"]
        for data, entry in zip(payloads, plan.sent, strict=True)
    ):
        raise ReferenceSendBindingError("sent reference bytes differ from the record")


def reference_send_problem(
    value: object,
    source_asset_ids: Sequence[str],
    expected: GenerationReferenceSendSettings | None = None,
) -> str | None:
    """Why a job record's ``reference_send`` cannot be trusted, else ``None``.

    Checked from the record: the known fields and exact types, the digest recomputed over the
    body, a roster numbered 1..N in send order, every sent size within the stored cap and,
    only for the FLUX family (the only one the planner rounds), a multiple of the stored size
    multiple (one size too under ``keep_first_size``), every dropped reason a closed token
    and, together, exactly the bundle's assets (``source_asset_ids``). With ``expected`` (the
    loaded profile's block) the record's settings must equal it."""

    if not isinstance(value, Mapping) or set(value) - {_LONG_SIDE_KEY} != _RECORD_KEYS:
        return "reference_send_malformed"
    long_side = value.get(_LONG_SIDE_KEY)
    if _LONG_SIDE_KEY in value and not _positive_int(long_side):
        return "reference_send_malformed"
    family, policy = value["family"], value["size_policy"]
    if not _member(family, _FAMILIES) or not _member(policy, _SIZE_POLICIES):
        return "reference_send_malformed"
    body = {key: item for key, item in value.items() if key not in {"sha256", "transmitted"}}
    if (
        value["schema"] != REFERENCE_SEND_SCHEMA
        or value["judged_against"] != JUDGED_AGAINST
        or not isinstance(value["transmitted"], bool)
        or value["sha256"] != _digest(body)
    ):
        return "reference_send_digest_mismatch"
    sent, dropped = value["sent"], value["dropped"]
    cap, multiple = value["max_pixels"], value["size_multiple"]
    if (
        not isinstance(sent, list)
        or not isinstance(dropped, list)
        or not _positive_int(cap)
        or not _positive_int(multiple)
        or not _positive_int(value["max_decode_pixels"])
        or type(value["max_aspect_error"]) is not float
    ):
        return "reference_send_malformed"
    if expected is not None and (
        cap != expected.max_pixels
        or multiple != expected.size_multiple
        or value["max_decode_pixels"] != expected.max_decode_pixels
        or value["max_aspect_error"] != expected.max_aspect_error
        or policy != expected.size_policy
        or long_side != expected.reference_long_side
    ):
        return "reference_send_profile_mismatch"
    sizes: set[tuple[object, object]] = set()
    for position, item in enumerate(sent, start=1):
        if not isinstance(item, Mapping) or set(item) != _SENT_KEYS | {"roster_index"}:
            return "reference_send_malformed"
        width, height = item["sent_width"], item["sent_height"]
        if item["roster_index"] != position or not (_positive_int(width) and _positive_int(height)):
            return "reference_send_roster_mismatch"
        if width * height > cap or (
            family == _FLUX_FAMILY and (width % multiple or height % multiple)
        ):
            return "reference_send_over_cap"
        if long_side is not None and max(width, height) > long_side:
            return "reference_send_over_cap"
        if not _is_sha256(item["sent_sha256"]) or not _is_sha256(item["original_sha256"]):
            return "reference_send_malformed"
        if item["downscaled"] != (item["sent_sha256"] != item["original_sha256"]):
            return "reference_send_malformed"
        sizes.add((width, height))
    if family == _FLUX_FAMILY and policy == _KEEP_FIRST_SIZE and len(sizes) > 1:
        return "reference_send_sizes_differ"
    accounted: list[object] = [item.get("reference_asset_id") for item in sent]
    for item in dropped:
        if not isinstance(item, Mapping) or set(item) != _DROPPED_KEYS:
            return "reference_send_malformed"
        reason = item["reason"]
        if not _member(reason, _DROP_REASONS) or (
            reason == REFERENCE_SIZE_MISMATCH and policy != _KEEP_FIRST_SIZE
        ):
            return "reference_send_reason_unknown"
        accounted.append(item["reference_asset_id"])
    if sorted(map(str, accounted)) != sorted(source_asset_ids):
        return "reference_send_assets_mismatch"
    return None


def _positive_int(value: object) -> bool:
    return type(value) is int and value >= 1


def _member(value: object, allowed: frozenset[str]) -> bool:
    return type(value) is str and value in allowed


def _is_sha256(value: object) -> bool:
    return isinstance(value, str) and len(value) == 64 and all(c in _HEX for c in value)


def _entry(
    record: GenerationReferenceRecord,
    size: tuple[int, int],
    original: bytes,
    target: tuple[int, int],
    data: bytes,
) -> dict[str, Any]:
    return {
        "source_roster_index": record.roster_index,
        "reference_asset_id": record.reference_asset_id,
        "original_sha256": record.blob_id,
        "original_width": size[0],
        "original_height": size[1],
        "original_byte_count": len(original),
        "sent_sha256": hashlib.sha256(data).hexdigest(),
        "sent_width": target[0],
        "sent_height": target[1],
        "sent_byte_count": len(data),
        "downscaled": data is not original,
    }


def _dropped(record: GenerationReferenceRecord, reason: str) -> dict[str, Any]:
    return {
        "source_roster_index": record.roster_index,
        "reference_asset_id": record.reference_asset_id,
        "original_sha256": record.blob_id,
        "reason": reason,
    }


def _digest(body: Mapping[str, Any]) -> str:
    text = json.dumps(body, sort_keys=True, separators=(",", ":"), ensure_ascii=True)
    return hashlib.sha256(text.encode("ascii")).hexdigest()


__all__ = [
    "CAP_REFERENCE_SEND_DROPPED",
    "JUDGED_AGAINST",
    "REFERENCE_SEND_SCHEMA",
    "REFERENCE_SIZE_MISMATCH",
    "ReferenceSendBindingError",
    "ReferenceSendPlan",
    "plan_reference_send",
    "reference_send_problem",
    "verify_sent_bytes",
]
