"""Versioned wire contract of the knowledge service's concept-pool route (R3-ROUTE-A W1).

The route turns one keyword text into a small pool of catalogue concepts for a VLM to pick from
(decision 435; the measured route A). The pool is the top-k concepts whose best cosine over their
label and label-plus-description vectors reaches the threshold t. The response models the whole
evidence: the normalized query, the restoration outcome and text, every pooled concept with its
score and the catalogue's asset ids (v1) or its representatives and asset count (v2), the k, t
and scoring settings the pool was cut with, and the
identity of everything that produced it. ``pool_sha256`` binds all of that, so a later
auto-bundle request can name exactly this result (``knowledge_auto_bundles`` request v3).

Every model is strict and refuses unknown fields. A failed pool returns no concepts and names its
closed failure code; an ok pool is internally consistent (ranks, scores, size, digest), so a lying
or buggy peer cannot make a concept look pooled. A pool that failed because no catalogue was usable
also names the ``catalogue_state``, so the caller knows whether asking again can help. The field is
left out of every other answer; a caller of an earlier build refuses an answer that carries it.
"""

from __future__ import annotations

import hashlib
import json
import math
from typing import Annotated, Final, Literal, Self, get_args

from pydantic import Field, StrictBool, StrictFloat, StrictInt, StrictStr, model_validator

from image_correction.concept_retrieval_contracts import (
    MAX_WIRE_ASSET_IDS,
    MAX_WIRE_NAME_CHARACTERS,
    MAX_WIRE_TEXT_CHARACTERS,
    WireModel,
)
from image_correction.references import MAX_CONCEPT_DESCRIPTION_CHARACTERS

# Protocol-bound wire version of request and response.
CONCEPT_POOL_CONTRACT_VERSION: Final = "concept-pool-v1"
CONCEPT_POOL_CONTRACT_V2: Final = "concept-pool-v2"
PoolContractVersion = Literal["concept-pool-v1", "concept-pool-v2"]
POOL_CONTRACT_VERSIONS: Final[tuple[PoolContractVersion, ...]] = get_args(PoolContractVersion)
CONTRACT_VERSION_UNSUPPORTED: Final = "contract_version_unsupported"
# Protocol-bound: at most this many concepts travel in one pool (the profile's k refuses earlier).
MAX_WIRE_POOL_CONCEPTS: Final = 256
_JOB_ID = r"^[A-Za-z0-9][A-Za-z0-9._:-]{0,127}$"
_CONCEPT_ID = r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$"
_ASSET_ID = r"^[A-Za-z0-9][A-Za-z0-9._:-]{0,127}$"
_SHA256 = r"^[0-9a-f]{64}$"
# Protocol-bound: the restoration outcomes the route may report beside its two own decisions.
_RESTORATION = r"^[a-z][a-z_]{0,63}$"
RESTORATION_OFF: Final = "off"
RESTORATION_NOT_ELIGIBLE: Final = "not_eligible"
RESTORATION_RESTORED: Final = "restored"
ConceptRestoredScoring = Literal["max_of_original_and_restored", "original_only"]

# Protocol-bound closed failure codes of a pool that produced no concepts.
POOL_FAILURES: Final[tuple[str, ...]] = (
    "text_unusable",
    "prompt_too_long",
    "catalogue_unusable",
    "embedder_failed",
    "restorer_failed",
    "retrieval_timeout",
    "retrieval_busy",
    "internal_error",
)
PoolFailure = Literal[
    "text_unusable",
    "prompt_too_long",
    "catalogue_unusable",
    "embedder_failed",
    "restorer_failed",
    "retrieval_timeout",
    "retrieval_busy",
    "internal_error",
]
# Protocol-bound states of the service's concept catalogue. ``not_built``: none is usable and no
# build runs, the next pool request starts one; ``empty``: no index, or an index without concepts;
# ``failed``: the build attempts are spent; ``closed``: the service is stopping.
CATALOGUE_NOT_BUILT: Final = "not_built"
CATALOGUE_BUILDING: Final = "building"
CATALOGUE_ACTIVE: Final = "active"
CATALOGUE_EMPTY: Final = "empty"
CATALOGUE_FAILED: Final = "failed"
CATALOGUE_CLOSED: Final = "closed"
CatalogueState = Literal["not_built", "building", "active", "empty", "failed", "closed"]


def configured_pool_version(*, has_reference_selection: bool) -> PoolContractVersion:
    return CONCEPT_POOL_CONTRACT_V2 if has_reference_selection else CONCEPT_POOL_CONTRACT_VERSION


class PoolContractMismatchError(ValueError):
    """A supported version was sent to a peer configured for the other contract."""

    def __init__(self, expected: PoolContractVersion, received: PoolContractVersion) -> None:
        super().__init__(f"Concept pool expects {expected}, received {received}.")


class ConceptPoolRequest(WireModel):
    contract_version: PoolContractVersion
    job_id: Annotated[StrictStr, Field(pattern=_JOB_ID)]
    text: Annotated[StrictStr, Field(min_length=1, max_length=MAX_WIRE_TEXT_CHARACTERS)]

    def sha256(self) -> str:
        return pool_request_sha256(self.job_id, self.text, contract_version=self.contract_version)


def pool_request_sha256(
    job_id: str, text: str, *, contract_version: PoolContractVersion = CONCEPT_POOL_CONTRACT_VERSION
) -> str:
    """The digest the response echoes, so a reply is bound to exactly this request."""

    return _digest({"contract_version": contract_version, "job_id": job_id, "text": text})


def query_sha256(normalized_text: str) -> str:
    """The digest of the normalized keyword text (what an auto-bundle keyword binds to)."""

    return hashlib.sha256(normalized_text.encode("utf-8")).hexdigest()


class _PoolConcept(WireModel):
    concept_id: Annotated[StrictStr, Field(pattern=_CONCEPT_ID)]
    name: Annotated[StrictStr, Field(min_length=1, max_length=MAX_WIRE_NAME_CHARACTERS)]
    # The first sentence of the concept description the second vector was built from.
    description: Annotated[StrictStr, Field(max_length=MAX_CONCEPT_DESCRIPTION_CHARACTERS)]
    rank: Annotated[StrictInt, Field(ge=1)]
    score: Annotated[StrictFloat, Field(ge=-1.0, le=1.0)]


PoolAssetIds = Annotated[
    tuple[Annotated[StrictStr, Field(pattern=_ASSET_ID)], ...],
    Field(min_length=1, max_length=MAX_WIRE_ASSET_IDS),
]


class PoolConceptWire(_PoolConcept):
    # A pooled concept has at least one asset: the catalogue lists no other.
    asset_ids: PoolAssetIds

    @model_validator(mode="after")
    def check_concept(self) -> Self:
        if len(set(self.asset_ids)) != len(self.asset_ids):
            raise ValueError("asset ids must be unique")
        return self


class PoolConceptWireV2(_PoolConcept):
    representative_asset_ids: PoolAssetIds
    asset_count: Annotated[StrictInt, Field(ge=1)]

    @property
    def asset_ids(self) -> tuple[str, ...]:
        """The ids available to selection callers. This accessor is absent from the v2 wire."""
        return self.representative_asset_ids

    @model_validator(mode="after")
    def check_concept(self) -> Self:
        ids = self.representative_asset_ids
        if len(set(ids)) != len(ids):
            raise ValueError("representative asset ids must be unique")
        if len(ids) > self.asset_count:
            raise ValueError("representative asset ids exceed the asset count")
        return self


class PoolSettingsWire(WireModel):
    """The values the pool was cut with, echoed so a result names its own rule."""

    k: Annotated[StrictInt, Field(ge=1)]
    t: Annotated[StrictFloat, Field(ge=-1.0, le=1.0)]
    restoration: StrictBool
    description_max_characters: Annotated[StrictInt, Field(ge=1)]
    # Absent when restoration is off or from a historical producer without scoring metadata.
    restored_prompt_scoring: ConceptRestoredScoring | None = Field(
        default=None, exclude_if=lambda value: value is None
    )


class ConceptPoolIdentity(WireModel):
    snapshot_id: Annotated[StrictStr, Field(pattern=_ASSET_ID)]
    catalogue_sha256: Annotated[StrictStr, Field(pattern=_SHA256)]
    embedder_identity_sha256: Annotated[StrictStr, Field(pattern=_SHA256)]
    # None when the profile runs no restorer.
    restorer_identity_sha256: Annotated[StrictStr, Field(pattern=_SHA256)] | None
    profile_sha256: Annotated[StrictStr, Field(pattern=_SHA256)]


class ConceptPoolResponse(WireModel):
    contract_version: PoolContractVersion
    job_id: Annotated[StrictStr, Field(pattern=_JOB_ID)]
    request_sha256: Annotated[StrictStr, Field(pattern=_SHA256)]
    status: Literal["ok", "failed"]
    failure: PoolFailure | None
    # The digest of the normalized text the pool was scored for (None: nothing was scored).
    query_sha256: Annotated[StrictStr, Field(pattern=_SHA256)] | None
    identity: ConceptPoolIdentity | None
    settings: PoolSettingsWire | None
    restoration: Annotated[StrictStr, Field(pattern=_RESTORATION)] | None
    restored_text: (
        Annotated[StrictStr, Field(min_length=1, max_length=MAX_WIRE_TEXT_CHARACTERS)] | None
    )
    pool: Annotated[
        tuple[PoolConceptWire | PoolConceptWireV2, ...], Field(max_length=MAX_WIRE_POOL_CONCEPTS)
    ]
    pool_sha256: Annotated[StrictStr, Field(pattern=_SHA256)] | None
    seconds: StrictFloat
    # Only on a failed pool, and only when the catalogue is why it failed.
    catalogue_state: CatalogueState | None = Field(
        default=None, exclude_if=lambda value: value is None
    )

    @model_validator(mode="after")
    def check_response(self) -> Self:
        if not math.isfinite(self.seconds) or self.seconds < 0.0:
            raise ValueError("seconds must be a finite non-negative number")
        if (self.status == "ok") != (self.failure is None):
            raise ValueError("a response is ok exactly when it names no failure")
        if self.status == "failed":
            if self.pool or self.pool_sha256 is not None or self.restored_text is not None:
                raise ValueError("a failed pool returns no concepts and no digest")
            return self
        if self.catalogue_state is not None:
            raise ValueError("only a failed pool names a catalogue state")
        if (
            self.identity is None
            or self.settings is None
            or self.restoration is None
            or self.query_sha256 is None
            or self.pool_sha256 is None
        ):
            raise ValueError("an ok pool binds its query, identity, settings and digest")
        if (self.restored_text is not None) != (self.restoration == RESTORATION_RESTORED):
            raise ValueError(
                "restored text exists exactly when the restoration outcome is restored"
            )
        if self.settings.restoration == (self.restoration == RESTORATION_OFF):
            raise ValueError("the restoration outcome and setting disagree")
        candidate_type = (
            PoolConceptWireV2
            if self.contract_version == CONCEPT_POOL_CONTRACT_V2
            else PoolConceptWire
        )
        if any(not isinstance(item, candidate_type) for item in self.pool):
            raise ValueError("pool candidates must match the response contract version")
        ids = [item.concept_id for item in self.pool]
        if len(set(ids)) != len(ids):
            raise ValueError("concept ids must be unique")
        if len(self.pool) > self.settings.k:
            raise ValueError("the pool is larger than its k")
        if [item.rank for item in self.pool] != list(range(1, len(self.pool) + 1)):
            raise ValueError("pool ranks are consecutive from 1")
        scores = [item.score for item in self.pool]
        if scores != sorted(scores, reverse=True) or any(s < self.settings.t for s in scores):
            raise ValueError("pool scores are descending and reach the threshold")
        if self.pool_sha256 != pool_sha256(self):
            raise ValueError("the pool digest does not match its content")
        return self


def pool_sha256(response: ConceptPoolResponse) -> str:
    """The digest of everything that makes a pool what it is (not the timing and not itself)."""

    body = response.model_dump(mode="json", exclude={"seconds", "pool_sha256", "status", "failure"})
    return _digest(body)


def failed_pool_response(
    request: ConceptPoolRequest,
    failure: str,
    *,
    seconds: float,
    catalogue_state: CatalogueState | None = None,
) -> ConceptPoolResponse:
    """The closed answer of a pool that produced nothing; ``catalogue_state`` when that is why."""

    if failure not in POOL_FAILURES:
        raise ValueError("failure is outside the closed vocabulary")
    return ConceptPoolResponse.model_validate(
        {
            "contract_version": request.contract_version,
            "job_id": request.job_id,
            "request_sha256": request.sha256(),
            "status": "failed",
            "failure": failure,
            "query_sha256": None,
            "identity": None,
            "settings": None,
            "restoration": None,
            "restored_text": None,
            "pool": (),
            "pool_sha256": None,
            "seconds": seconds,
            "catalogue_state": catalogue_state,
        }
    )


def ok_pool_response(
    request: ConceptPoolRequest,
    *,
    query: str,
    identity: ConceptPoolIdentity,
    settings: PoolSettingsWire,
    restoration: str,
    restored_text: str | None,
    pool: tuple[PoolConceptWire | PoolConceptWireV2, ...],
    seconds: float,
) -> ConceptPoolResponse:
    """An ok pool with its digest computed; the validator re-checks every invariant."""

    body: dict[str, object] = {
        "contract_version": request.contract_version,
        "job_id": request.job_id,
        "request_sha256": request.sha256(),
        "query_sha256": query_sha256(query),
        "identity": identity.model_dump(mode="json"),
        "settings": settings.model_dump(mode="json"),
        "restoration": restoration,
        "restored_text": restored_text,
        "pool": [item.model_dump(mode="json") for item in pool],
    }
    return ConceptPoolResponse.model_validate(
        {
            **body,
            "status": "ok",
            "failure": None,
            "pool_sha256": _digest(body),
            "seconds": seconds,
        }
    )


def canonical_pool_response_bytes(response: ConceptPoolResponse) -> bytes:
    """The one byte form of a response (sorted keys, no spaces, UTF-8)."""

    return json.dumps(
        response.model_dump(mode="json"),
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
        allow_nan=False,
    ).encode("utf-8")


def _digest(body: object) -> str:
    data = json.dumps(
        body, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False
    )
    return hashlib.sha256(data.encode("utf-8")).hexdigest()


__all__ = [
    "CATALOGUE_ACTIVE",
    "CATALOGUE_BUILDING",
    "CATALOGUE_CLOSED",
    "CATALOGUE_EMPTY",
    "CATALOGUE_FAILED",
    "CATALOGUE_NOT_BUILT",
    "CONCEPT_POOL_CONTRACT_V2",
    "CONCEPT_POOL_CONTRACT_VERSION",
    "CONTRACT_VERSION_UNSUPPORTED",
    "MAX_WIRE_POOL_CONCEPTS",
    "POOL_CONTRACT_VERSIONS",
    "POOL_FAILURES",
    "RESTORATION_NOT_ELIGIBLE",
    "RESTORATION_OFF",
    "RESTORATION_RESTORED",
    "CatalogueState",
    "ConceptPoolIdentity",
    "ConceptPoolRequest",
    "ConceptPoolResponse",
    "ConceptRestoredScoring",
    "PoolConceptWire",
    "PoolConceptWireV2",
    "PoolContractMismatchError",
    "PoolContractVersion",
    "PoolSettingsWire",
    "canonical_pool_response_bytes",
    "configured_pool_version",
    "failed_pool_response",
    "ok_pool_response",
    "pool_request_sha256",
    "pool_sha256",
    "query_sha256",
]
