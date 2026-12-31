"""R3-ROUTE-A-W2: the explicit binding of a route-A pick to the references it governs.

A leaf module beside ``merged_concept_evidence``. The merged survival rule keeps a reference only
when exactly one merged concept owns it and the merged call said ``wanted``. A route-A pick is a
concept the merged call may never have seen (the pool is found by the route-A stage, not by the
concept-retrieval route), so its references would be dropped as ``unbound``. The pick therefore
becomes an explicit, validated row of the generation bundle (``RouteAConceptRow``): the keyword,
the concept, the digest of the pool the pick came from and the records of the bundle it governs.

Fail-closed invariant (an allowlist, never weaker than the merged rule for anything the merged
call judged):

* a record is governed by a route-A row only when its asset is one of the row's pool asset ids;
* the merged call must have been applied (an unavailable call drops the reference and caps the job);
* a merged row of the SAME concept decides (``wanted`` keeps; ``excluded`` and ``unclear`` drop);
* a merged row of ANOTHER concept that also owns the record makes it ``ambiguous`` (dropped and
  capped);
* with no merged row for the concept, the pick is the concept verdict for its own references;
  the caller binds a pick only after the ledger's checked record proved its requirement positive
  (``concept_authority.proven_positive_requirements``), so no pick is bound without a model reading.

With no route-A row the functions here equal the merged rule exactly (``route_a=()`` is the old
code path), so a job without route A keeps its bytes and digest.
"""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from typing import Annotated, Final, Self

from pydantic import BaseModel, ConfigDict, Field, model_validator

from image_correction.contracts import RegistryId, Sha256Digest
from image_correction.merged_concept_evidence import (
    MergedConceptEvidence,
    TargetOutcome,
    combine_outcomes,
    owners_of,
    target_outcome,
)

_CONCEPT_ID_PATTERN: Final = r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$"
BoundRecord = Annotated[str, Field(min_length=1, max_length=256)]
# Parser limits of a stored row, refused by name when exceeded (fail-closed). ``asset_ids`` come
# from one pooled concept; ``bound`` holds the keyword's records, which follow the bundle's
# allocations. Those have no source ceiling (c13le): the profile's ``per_keyword_max_references``
# bounds them (committed profiles: 1-2), so a profile above 4,096 per keyword would be refused here.
MAX_ROUTE_A_ASSETS: Final = 4_096
MAX_ROUTE_A_RECORDS: Final = 4_096


class _Model(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, hide_input_in_errors=True)


@dataclass(frozen=True, slots=True)
class RouteAPick:
    """What the route-A stage hands the bundle: one keyword's pick and its pool's assets."""

    requirement_id: str
    concept_id: str
    pool_sha256: str
    asset_ids: tuple[str, ...]


class RouteAConceptRow(_Model):
    """One pick and the records it governs, as stored in the generation bundle."""

    keyword_id: str = Field(min_length=1, max_length=64)
    requirement_id: RegistryId
    concept_id: str = Field(pattern=_CONCEPT_ID_PATTERN)
    pool_sha256: Sha256Digest
    asset_ids: tuple[RegistryId, ...] = Field(min_length=1, max_length=MAX_ROUTE_A_ASSETS)
    bound: tuple[BoundRecord, ...] = Field(min_length=1, max_length=MAX_ROUTE_A_RECORDS)

    @model_validator(mode="after")
    def validate_row(self) -> Self:
        if len(set(self.asset_ids)) != len(self.asset_ids):
            raise ValueError("a route-A row names an asset twice")
        if len(set(self.bound)) != len(self.bound) or list(self.bound) != sorted(self.bound):
            raise ValueError("route-A bound records are unique and sorted")
        return self


def route_a_target_outcome(
    target: str,
    row: RouteAConceptRow,
    record: MergedConceptEvidence,
    *,
    co_bound: frozenset[str] = frozenset(),
) -> TargetOutcome:
    """The fate of one record governed by a route-A row (see the module invariant)."""

    if record.status != "applied":
        return "unavailable"
    owners = owners_of(target, record)
    if any(
        owner.concept_id != row.concept_id and owner.concept_id not in co_bound for owner in owners
    ):
        return "ambiguous"
    for owner in record.rows:
        if owner.concept_id == row.concept_id:
            if owner.keep:
                return "keep"
            return "unclear" if owner.drop_code == "vlm_unclear" else "excluded"
    return "keep"


def picture_binding_outcome(
    keyword_id: str, target: str, record: MergedConceptEvidence, rows: Sequence[RouteAConceptRow]
) -> TargetOutcome:
    """Only the catalogue row of this keyword may authorize its picture binding."""

    owners = tuple(row for row in rows if target in row.bound)
    row = next((item for item in owners if item.keyword_id == keyword_id), None)
    if row is None:
        return "unavailable" if record.status != "applied" else "unbound"
    return route_a_target_outcome(
        target, row, record, co_bound=frozenset(item.concept_id for item in owners)
    )


def governed_outcome(
    target: str, record: MergedConceptEvidence, rows: Sequence[RouteAConceptRow]
) -> TargetOutcome:
    """The fate of one record: a route-A row governs it, else the merged survival rule."""

    for row in rows:
        if target in row.bound:
            return route_a_target_outcome(target, row, record)
    return target_outcome(target, record)


def route_a_reference_outcome(
    targets: Iterable[str], record: MergedConceptEvidence, rows: Sequence[RouteAConceptRow]
) -> TargetOutcome:
    """The survival rule for one reference governed by several records (merged and route A)."""

    return combine_outcomes({governed_outcome(target, record, rows) for target in targets})


def build_route_a_rows(
    keywords: Iterable[tuple[str, str]],
    allocations: Iterable[tuple[str, str, str, str]],
    picks: Iterable[RouteAPick],
    *,
    per_keyword: bool = False,
) -> tuple[RouteAConceptRow, ...]:
    """The rows of the picks that govern at least one sent record.

    ``keywords`` are ``(keyword_id, requirement_id)`` of the bundle; ``allocations`` are
    ``(keyword_id, record_id, reference_asset_id, outcome)``. A record is bound only when its
    keyword is the picked one, it is ``sent`` and its asset is one of the pick's pool assets;
    a pick that governs nothing has no row (it left no reference to judge).
    """

    keyword_of = {requirement_id: keyword_id for keyword_id, requirement_id in keywords}
    sent = [item for item in allocations if item[3] == "sent"]
    rows: list[RouteAConceptRow] = []
    claimed: set[str] = set()
    for pick in picks:
        keyword_id = keyword_of.get(pick.requirement_id)
        if keyword_id is None:
            continue
        assets = set(pick.asset_ids)
        bound = sorted(
            {record for kid, record, asset, _ in sent if kid == keyword_id and asset in assets}
        )
        if not bound:
            continue
        if not per_keyword and claimed & set(bound):
            raise ValueError("a record is governed by one route-A pick")
        claimed |= set(bound)
        rows.append(
            RouteAConceptRow(
                keyword_id=keyword_id,
                requirement_id=pick.requirement_id,
                concept_id=pick.concept_id,
                pool_sha256=pick.pool_sha256,
                asset_ids=pick.asset_ids,
                bound=tuple(bound),
            )
        )
    return tuple(rows)


__all__ = [
    "RouteAConceptRow",
    "RouteAPick",
    "build_route_a_rows",
    "governed_outcome",
    "picture_binding_outcome",
    "route_a_reference_outcome",
    "route_a_target_outcome",
]
