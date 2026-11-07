"""The model's checked count readings, carried beside a reviewed plan (T-LANG-MODEL-FIRST G2d).

The edit side holds a plan, the authorization and the stored support evidence, never the
requirement ledger the plan was reviewed from. The ledger's checked readings
(``language_fields.ledger_count_readings``) and the planner's language tags therefore travel in the
authorization's support evidence, derived from the ledger when the authorization is minted and bound
by a digest that is recomputed wherever the evidence is rebuilt or read. They never ride in the
plan: a plan is a model reply, so a plan field could be forged to attest itself. A reading that does
not equal the ledger's, a digest that does not match, an id the plan does not hold or a malformed
tag refuses; a legacy evidence without the fields carries no reading and gains no authority.

No word of a prompt is read here: a reading is a record the checked planner reply produced.
"""

from __future__ import annotations

import hashlib
import json
import re
from collections.abc import Collection, Iterable, Mapping
from dataclasses import dataclass
from typing import Annotated, Any, Final

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    StrictBool,
    StrictInt,
    ValidationError,
)

from image_correction.contracts import RegistryId
from image_correction.json_depth import MAX_STORED_JSON_DEPTH, validate_json_bounded
from image_correction.language_fields import CountReading, ledger_count_readings
from image_correction.requirement_ledger import (
    LANGUAGE_TAG_PATTERN,
    MAX_FIELD_COUNT_VALUE,
    MAX_LEDGER_REQUIREMENTS,
    MAX_LEDGER_TEXT,
    MAX_PAYLOAD_LANGUAGES,
    CountBasisName,
    CountUnitName,
    RequirementLedger,
)

_TAG: Final = re.compile(LANGUAGE_TAG_PATTERN)


class CountReadingCarrierError(ValueError):
    """A stored carrier does not match its digest or the plan it travels with."""


class CountReadingApproval(BaseModel):
    """One checked reading of one requirement, as the ledger stated it at authorization time."""

    model_config = ConfigDict(
        extra="forbid", frozen=True, strict=True, hide_input_in_errors=True, allow_inf_nan=False
    )

    requirement_id: RegistryId
    basis: CountBasisName
    value: StrictInt = Field(ge=0, le=MAX_FIELD_COUNT_VALUE)
    value_high: StrictInt | None = Field(
        default=None, ge=0, le=MAX_FIELD_COUNT_VALUE, exclude_if=lambda value: value is None
    )
    unit: CountUnitName
    digit_bound: StrictBool
    # The planner's verbatim quote of the thing counted; left off while None, so the digest of a
    # carrier minted from an older reply keeps its bytes.
    noun_quote: Annotated[str, Field(min_length=1, max_length=MAX_LEDGER_TEXT)] | None = Field(
        default=None, exclude_if=lambda value: value is None
    )

    def reading(self) -> CountReading:
        return CountReading(
            self.basis,
            self.value,
            self.value_high,
            self.unit,
            self.digit_bound,
            self.noun_quote,
        )


@dataclass(frozen=True, slots=True)
class CountReadingCarrier:
    """The readings and the language tags of a ledger; empty when the ledger carried none."""

    readings: tuple[CountReadingApproval, ...] = ()
    languages: tuple[str, ...] = ()

    @property
    def present(self) -> bool:
        """Whether the ledger carried the checked fields (a ``required`` ledger), even if empty."""

        return bool(self.readings or self.languages)

    def by_requirement(self) -> Mapping[str, CountReading]:
        return {item.requirement_id: item.reading() for item in self.readings}

    def digest(self) -> str | None:
        return readings_digest(self.readings, self.languages) if self.present else None


def _tags_valid(tags: object) -> bool:
    return (
        isinstance(tags, tuple)
        and len(tags) <= MAX_PAYLOAD_LANGUAGES
        and all(isinstance(tag, str) and _TAG.fullmatch(tag) for tag in tags)
    )


def readings_digest(readings: Iterable[CountReadingApproval], languages: Iterable[str]) -> str:
    """The canonical digest of a carrier: readings in requirement order, then the tags."""

    body = {
        "languages": list(languages),
        "readings": [
            item.model_dump(mode="json") for item in sorted(readings, key=_by_requirement)
        ],
    }
    encoded = json.dumps(body, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(encoded.encode("utf-8")).hexdigest()


def _by_requirement(item: CountReadingApproval) -> str:
    return item.requirement_id


def carrier_from_ledger(ledger: RequirementLedger | None) -> CountReadingCarrier:
    """A ledger's checked fields, ready to store; nothing for ``off`` or a legacy ledger."""

    if ledger is None or ledger.language_fields is None:
        return CountReadingCarrier()
    found = ledger_count_readings(ledger)
    readings = tuple(
        CountReadingApproval(
            requirement_id=key,
            basis=reading.basis,  # type: ignore[arg-type]  # checked against the wire enum upstream
            value=reading.value,
            value_high=reading.value_high,
            unit=reading.unit,  # type: ignore[arg-type]
            digit_bound=reading.digit_bound,
            noun_quote=reading.noun,
        )
        for key, reading in sorted(found.items())
    )
    return CountReadingCarrier(readings, tuple(ledger.language_fields.language or ()))


def check_carrier(
    readings: object,
    languages: object,
    digest: object,
    requirement_ids: Collection[str] | None = None,
) -> CountReadingCarrier:
    """Validate a carrier (a mismatch refuses); ``requirement_ids`` are the plan's, when known."""

    if (
        not isinstance(readings, tuple)
        or len(readings) > MAX_LEDGER_REQUIREMENTS
        or not all(type(item) is CountReadingApproval for item in readings)
        or not _tags_valid(languages)
    ):
        raise CountReadingCarrierError("count readings are invalid")
    assert isinstance(languages, tuple)
    ids = [item.requirement_id for item in readings]
    if len(set(ids)) != len(ids):
        raise CountReadingCarrierError("count readings must name each requirement once")
    if requirement_ids is not None and not set(ids) <= set(requirement_ids):
        raise CountReadingCarrierError("a count reading names a requirement the plan lacks")
    carrier = CountReadingCarrier(tuple(readings), languages)
    if digest != carrier.digest():
        raise CountReadingCarrierError("count readings do not match their digest")
    return carrier


def stored_carrier(
    evidence: Any, requirement_ids: Collection[str] | None = None
) -> CountReadingCarrier | None:
    """The carrier of a stored ``support_request.evidence`` dump.

    Absent fields are an empty carrier (a legacy evidence: no reading, no language); anything
    malformed, with a wrong digest or naming an id the plan lacks is ``None`` and refuses the count.
    """

    if not isinstance(evidence, dict):
        return CountReadingCarrier()
    names = ("count_readings", "count_languages", "count_readings_sha256")
    if not any(name in evidence for name in names):
        return CountReadingCarrier()
    raw = evidence.get("count_readings", [])
    languages = evidence.get("count_languages", [])
    if not isinstance(raw, list) or not isinstance(languages, list):
        return None
    try:
        readings = tuple(
            validate_json_bounded(
                CountReadingApproval,
                json.dumps(item, allow_nan=False),
                max_depth=MAX_STORED_JSON_DEPTH,
            )
            for item in raw
        )
        return check_carrier(
            readings, tuple(languages), evidence.get("count_readings_sha256"), requirement_ids
        )
    except (ValidationError, TypeError, ValueError):
        return None


__all__ = [
    "CountReadingApproval",
    "CountReadingCarrier",
    "CountReadingCarrierError",
    "carrier_from_ledger",
    "check_carrier",
    "readings_digest",
    "stored_carrier",
]
