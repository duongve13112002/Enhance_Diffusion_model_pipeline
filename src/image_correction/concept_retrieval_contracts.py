"""The concept-retrieval-v3 wire contract for model-selected quotations.

Request identity includes the original prompt and explicit model_quotes. Missing readings
produce a failed response. Candidate records carry normalized-frame spans, catalogue IDs
and retrieval/model digests; whole/restored candidates have no original-source span and
cannot manufacture one. Schema validity alone never attests user intent.
"""

from __future__ import annotations

import hashlib
import json
import math
from typing import Annotated, Final, Literal, Self

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    StrictFloat,
    StrictInt,
    StrictStr,
    model_validator,
)

from image_correction.concept_pool_stack import ADDED_ORIGINS, PLAIN
from image_correction.references import MAX_CONCEPT_DESCRIPTION_CHARACTERS

# Protocol-bound wire version of request and response.
CONCEPT_RETRIEVAL_CONTRACT_VERSION: Final = "concept-retrieval-v3"
# Protocol-bound: the original prompt envelope holds at most this many characters; the profile's
# own ``max_prompt_characters`` refuses earlier.
MAX_WIRE_TEXT_CHARACTERS: Final = 65_536
# Protocol-bound parser bounds of one concept entry (the profile caps the concept count).
MAX_WIRE_SPANS: Final = 16
MAX_WIRE_ASSET_IDS: Final = 256
# Protocol-bound: the concept name bound of ``RetrievedConcept`` and the identifier alphabets.
MAX_WIRE_NAME_CHARACTERS: Final = 200
_JOB_ID = r"^[A-Za-z0-9][A-Za-z0-9._:-]{0,127}$"
_CONCEPT_ID = r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$"
_ASSET_ID = r"^[A-Za-z0-9][A-Za-z0-9._:-]{0,127}$"
_SHA256 = r"^[0-9a-f]{64}$"

Origin = Literal["plain", "whole_only", "restored_only"]
ORIGINS: Final[tuple[str, ...]] = (PLAIN, *ADDED_ORIGINS)
# Protocol-bound: the origins whose candidates have a window of the original prompt.
SPAN_ORIGINS: Final = frozenset({PLAIN})

# Protocol-bound closed failure codes of a retrieval that produced no concepts.
RETRIEVAL_FAILURES: Final[tuple[str, ...]] = (
    "model_reading_missing",
    "model_quote_unbound",
    "no_mentions",
    "window_limit_exceeded",
    "prompt_too_long",
    "catalogue_unusable",
    "embedder_failed",
    "restorer_failed",
    "reranker_failed",
    "retrieval_timeout",
    "retrieval_busy",
    "internal_error",
)
RetrievalFailure = Literal[
    "model_reading_missing",
    "model_quote_unbound",
    "no_mentions",
    "window_limit_exceeded",
    "prompt_too_long",
    "catalogue_unusable",
    "embedder_failed",
    "restorer_failed",
    "reranker_failed",
    "retrieval_timeout",
    "retrieval_busy",
    "internal_error",
]


class WireModel(BaseModel):
    model_config = ConfigDict(
        extra="forbid", frozen=True, hide_input_in_errors=True, allow_inf_nan=False
    )


class ConceptRetrievalRequest(WireModel):
    contract_version: Literal["concept-retrieval-v3"]
    job_id: Annotated[StrictStr, Field(pattern=_JOB_ID)]
    text: Annotated[StrictStr, Field(min_length=1, max_length=MAX_WIRE_TEXT_CHARACTERS)]
    # The receiver's configured max_windows limits quote count before any retrieval work.
    model_quotes: tuple[StrictStr, ...] | None = None

    def sha256(self) -> str:
        return request_sha256(self.job_id, self.text, self.model_quotes)


def request_sha256(job_id: str, text: str, model_quotes: tuple[str, ...] | None = None) -> str:
    """The digest the response echoes, so a reply is bound to exactly this request."""

    body = json.dumps(
        {
            "contract_version": CONCEPT_RETRIEVAL_CONTRACT_VERSION,
            "job_id": job_id,
            "text": text,
            "model_quotes": model_quotes,
        },
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
        allow_nan=False,
    )
    return hashlib.sha256(body.encode("utf-8")).hexdigest()


class MentionSpanWire(WireModel):
    """A half-open span of ``normalize_query(text).text``."""

    start: Annotated[StrictInt, Field(ge=0)]
    end: Annotated[StrictInt, Field(ge=1)]

    @model_validator(mode="after")
    def non_empty(self) -> Self:
        if self.end <= self.start:
            raise ValueError("a mention span must be non-empty")
        return self


class ConceptEvidenceWire(WireModel):
    concept_id: Annotated[StrictStr, Field(pattern=_CONCEPT_ID)]
    name: Annotated[StrictStr, Field(min_length=1, max_length=MAX_WIRE_NAME_CHARACTERS)]
    description: Annotated[StrictStr, Field(max_length=MAX_CONCEPT_DESCRIPTION_CHARACTERS)]
    origin: Origin
    rank: Annotated[StrictInt, Field(ge=1)]
    rerank_probability: StrictFloat
    raw_cosine: Annotated[StrictFloat, Field(ge=-1.0, le=1.0)]
    mention_spans: Annotated[tuple[MentionSpanWire, ...], Field(max_length=MAX_WIRE_SPANS)]
    asset_ids: Annotated[
        tuple[Annotated[StrictStr, Field(pattern=_ASSET_ID)], ...],
        Field(max_length=MAX_WIRE_ASSET_IDS),
    ]

    @model_validator(mode="after")
    def check_evidence(self) -> Self:
        if not (math.isfinite(self.rerank_probability) and math.isfinite(self.raw_cosine)):
            raise ValueError("scores must be finite")
        if self.origin not in SPAN_ORIGINS and self.mention_spans:
            raise ValueError("a candidate without a source window has no mention span")
        if len(set(self.asset_ids)) != len(self.asset_ids):
            raise ValueError("asset ids must be unique")
        return self


class ConceptRetrievalIdentity(WireModel):
    snapshot_id: Annotated[StrictStr, Field(pattern=_ASSET_ID)]
    catalogue_sha256: Annotated[StrictStr, Field(pattern=_SHA256)]
    embedder_identity_sha256: Annotated[StrictStr, Field(pattern=_SHA256)]
    reranker_identity_sha256: Annotated[StrictStr, Field(pattern=_SHA256)]
    restorer_identity_sha256: Annotated[StrictStr, Field(pattern=_SHA256)]
    profile_sha256: Annotated[StrictStr, Field(pattern=_SHA256)]


class ConceptRetrievalResponse(WireModel):
    contract_version: Literal["concept-retrieval-v3"]
    job_id: Annotated[StrictStr, Field(pattern=_JOB_ID)]
    request_sha256: Annotated[StrictStr, Field(pattern=_SHA256)]
    status: Literal["ok", "failed"]
    failure: RetrievalFailure | None
    identity: ConceptRetrievalIdentity | None
    concepts: Annotated[tuple[ConceptEvidenceWire, ...], Field(max_length=256)]
    seconds: StrictFloat

    @model_validator(mode="after")
    def check_response(self) -> Self:
        if not math.isfinite(self.seconds) or self.seconds < 0.0:
            raise ValueError("seconds must be a finite non-negative number")
        if (self.status == "ok") != (self.failure is None):
            raise ValueError("a response is ok exactly when it names no failure")
        if self.status == "ok":
            if self.identity is None:
                raise ValueError("an ok response binds its identity")
        elif self.concepts:
            raise ValueError("a failed retrieval returns no concepts")
        ids = [item.concept_id for item in self.concepts]
        if len(set(ids)) != len(ids):
            raise ValueError("concept ids must be unique")
        ranks = [item.rank for item in self.concepts]
        if ranks != sorted(set(ranks)):
            raise ValueError("concepts are listed in strictly increasing rank")
        return self


def failed_response(
    request: ConceptRetrievalRequest,
    failure: str,
    *,
    seconds: float,
    identity: ConceptRetrievalIdentity | None = None,
) -> ConceptRetrievalResponse:
    """The closed answer of a retrieval that produced nothing."""

    if failure not in RETRIEVAL_FAILURES:
        raise ValueError("failure is outside the closed vocabulary")
    return ConceptRetrievalResponse.model_validate(
        {
            "contract_version": CONCEPT_RETRIEVAL_CONTRACT_VERSION,
            "job_id": request.job_id,
            "request_sha256": request.sha256(),
            "status": "failed",
            "failure": failure,
            "identity": None if identity is None else identity.model_dump(mode="python"),
            "concepts": (),
            "seconds": seconds,
        }
    )


def canonical_response_bytes(response: ConceptRetrievalResponse) -> bytes:
    """The one byte form of a response (sorted keys, no spaces, UTF-8)."""

    return json.dumps(
        response.model_dump(mode="json"),
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
        allow_nan=False,
    ).encode("utf-8")


__all__ = [
    "CONCEPT_RETRIEVAL_CONTRACT_VERSION",
    "MAX_WIRE_ASSET_IDS",
    "MAX_WIRE_NAME_CHARACTERS",
    "MAX_WIRE_SPANS",
    "MAX_WIRE_TEXT_CHARACTERS",
    "ORIGINS",
    "RETRIEVAL_FAILURES",
    "SPAN_ORIGINS",
    "ConceptEvidenceWire",
    "ConceptRetrievalIdentity",
    "ConceptRetrievalRequest",
    "ConceptRetrievalResponse",
    "MentionSpanWire",
    "canonical_response_bytes",
    "failed_response",
    "request_sha256",
]
