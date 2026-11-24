"""Conditional licence provenance of generated and edited results (R-238, decision 240).

A result records the licence and the attribution or ShareAlike duty of a reference only when a
reference carrying such a duty was actually used. A reference without a duty (the user's own
images, a CC0 asset, a ``rights-class:*`` declaration, a user-supplied request image) adds
nothing, and a result that used none has no ``licence`` list at all.

Fail-closed invariant (an allowlist): an entry exists only for a frozen rights policy that is
not a rights-class marker and either carries a non-blank duty string or names an attribution
licence (``CC-BY*``). The values always come from the frozen bundle, never from a later
registry read, and are bound to the policy id, version and payload digest of that moment.
One entry per ``rights_version_id``: the same version used twice (two passes, generation and
edit) is one entry that lists every use.
"""

from __future__ import annotations

import re
from collections.abc import Iterable, Mapping, Sequence
from typing import Annotated, Any, Final, Literal

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    StrictInt,
    StringConstraints,
    model_validator,
)

from image_correction.contracts import RegistryId, Sha256Digest
from image_correction.rights_classes import is_rights_class_license

# Protocol-bound: the ways a result can have used a duty-carrying reference, in record order.
LicenceUse = Literal["generator", "editor", "enhancer_only"]
LICENCE_USES: Final[tuple[LicenceUse, ...]] = ("generator", "editor", "enhancer_only")

# Protocol-bound: the stored-record bounds of the frozen rights fields (the bundle's own).
_MAX_LICENCE_ID: Final = 512
_MAX_HOLDER: Final = 1_024
_MAX_DUTIES: Final = 32
_MAX_DUTY_CHARACTERS: Final = 1_024

# One attribution duty at the stored-record width; the generation reference record copies it.
LicenceDuty = Annotated[str, StringConstraints(max_length=_MAX_DUTY_CHARACTERS)]

# Safety-bound: an attribution licence is a duty even when its duty string is missing; CC0 and
# every other licence need an explicit duty string. NC/ND licences never reach the store.
_ATTRIBUTION_FAMILY: Final = re.compile(r"CC[-_ ]?BY(?![A-Za-z])", re.IGNORECASE)


class LicenceProvenanceError(ValueError):
    """A stored licence entry is malformed or two entries of one rights version disagree."""


class LicenceEntry(BaseModel):
    """One duty-carrying reference a delivered result used, as recorded on the result."""

    model_config = ConfigDict(extra="forbid", frozen=True, hide_input_in_errors=True)

    reference_asset_id: RegistryId
    use: LicenceUse
    uses: tuple[LicenceUse, ...] = Field(min_length=1, max_length=len(LICENCE_USES))
    license_id: str | None = Field(max_length=_MAX_LICENCE_ID)
    rights_holder: str | None = Field(max_length=_MAX_HOLDER)
    attribution_duties: tuple[LicenceDuty, ...] = Field(max_length=_MAX_DUTIES)
    rights_policy_id: RegistryId
    rights_version_id: RegistryId
    rights_payload_sha256: Sha256Digest
    # Present on a generation roster entry only; absent from an edit-side entry.
    roster_index: StrictInt | None = Field(
        default=None, ge=1, exclude_if=lambda value: value is None
    )

    @model_validator(mode="before")
    @classmethod
    def fill_uses(cls, value: object) -> object:
        """A record written before ``uses`` existed lists exactly its one ``use``."""

        if isinstance(value, Mapping) and "uses" not in value and "use" in value:
            return {**value, "uses": (value["use"],)}
        return value

    @model_validator(mode="after")
    def validate_uses(self) -> LicenceEntry:
        if self.uses != tuple(item for item in LICENCE_USES if item in self.uses):
            raise ValueError("licence uses must be unique and in record order")
        if self.use != self.uses[0]:
            raise ValueError("the licence use is the first of its uses")
        return self

    def record(self) -> dict[str, Any]:
        document = self.model_dump(mode="json")
        document["uses"] = list(self.uses)
        document["attribution_duties"] = list(self.attribution_duties)
        return document


def has_licence_duty(license_id: str | None, attribution_duties: Sequence[str]) -> bool:
    """Whether a frozen rights policy carries an attribution or ShareAlike duty."""

    if is_rights_class_license(license_id):
        return False
    if any(item.strip() for item in attribution_duties):
        return True
    return license_id is not None and _ATTRIBUTION_FAMILY.match(license_id.strip()) is not None


def licence_entry(
    *,
    reference_asset_id: str,
    use: LicenceUse,
    license_id: str | None,
    rights_holder: str | None,
    attribution_duties: Sequence[str],
    rights_policy_id: str,
    rights_version_id: str,
    rights_payload_sha256: str,
    roster_index: int | None = None,
) -> dict[str, Any] | None:
    """The record entry of one used reference, or ``None`` when it carries no duty."""

    if not has_licence_duty(license_id, attribution_duties):
        return None
    return LicenceEntry(
        reference_asset_id=reference_asset_id,
        use=use,
        uses=(use,),
        license_id=license_id,
        rights_holder=rights_holder,
        attribution_duties=tuple(attribution_duties),
        rights_policy_id=rights_policy_id,
        rights_version_id=rights_version_id,
        rights_payload_sha256=rights_payload_sha256,
        roster_index=roster_index,
    ).record()


def merge_licence(*groups: Iterable[Mapping[str, Any]]) -> list[dict[str, Any]]:
    """One deduplicated list: one entry per ``rights_version_id``, first-seen order, with the
    union of the uses. Every entry is validated; two entries of one version that differ in
    their frozen payload, licence or duties are a binding error (a version never changes)."""

    merged: dict[str, LicenceEntry] = {}
    for group in groups:
        if not isinstance(group, (list, tuple)):
            raise LicenceProvenanceError("a licence list is not a list")
        for raw in group:
            if not isinstance(raw, Mapping):
                raise LicenceProvenanceError("a licence entry is not an object")
            try:
                entry = LicenceEntry.model_validate(dict(raw))
            except (ValueError, TypeError) as error:
                raise LicenceProvenanceError("a licence entry is malformed") from error
            prior = merged.get(entry.rights_version_id)
            if prior is None:
                merged[entry.rights_version_id] = entry
                continue
            if _identity(prior) != _identity(entry):
                raise LicenceProvenanceError("one rights version carries two different terms")
            uses = tuple(item for item in LICENCE_USES if item in {*prior.uses, *entry.uses})
            merged[entry.rights_version_id] = prior.model_copy(
                update={"uses": uses, "use": uses[0]}
            )
    return [entry.record() for entry in merged.values()]


def _identity(entry: LicenceEntry) -> tuple[object, ...]:
    return (
        entry.reference_asset_id,
        entry.license_id,
        entry.rights_holder,
        entry.attribution_duties,
        entry.rights_policy_id,
        entry.rights_payload_sha256,
    )


def licence_from_summary(summary: Mapping[str, Any]) -> list[dict[str, Any]]:
    """The edit-side entries of one stored candidate summary: its own automatic-reference
    record plus that of every pass of a multi-pass or batched chain (a chain copies its
    terminal pass, so the merge sees it once)."""

    if not isinstance(summary, Mapping):
        raise LicenceProvenanceError("a candidate summary is not an object")
    groups: list[Sequence[Mapping[str, Any]]] = []
    _collect(summary, 0, groups)
    return merge_licence(*groups)


# Safety-bound: the nesting a candidate summary can have (chain, pass); deeper is malformed.
_MAX_SUMMARY_DEPTH: Final = 4


def _collect(node: Mapping[str, Any], depth: int, groups: list[Sequence[Any]]) -> None:
    """Each pass in execution order, then the node's own record: a chain copies its terminal
    pass, so the copy comes last and the first-seen order is the order the passes ran in. Only
    ``multipass`` nests passes (a same-editor edit round never runs on an automatic-reference
    route, ``edit_rounds.py``, so no ``edit_rounds`` record carries one)."""

    if depth > _MAX_SUMMARY_DEPTH:
        raise LicenceProvenanceError("a candidate summary nests too deeply")
    children = node.get("multipass", [])
    if not isinstance(children, list):
        raise LicenceProvenanceError("a stored pass list is not a list")
    for child in children:
        if not isinstance(child, Mapping):
            raise LicenceProvenanceError("a stored pass is not an object")
        _collect(child, depth + 1, groups)
    if "auto_references" not in node:
        return
    auto = node["auto_references"]
    if not isinstance(auto, Mapping):
        raise LicenceProvenanceError("a stored automatic-reference record is not an object")
    entries = auto.get("licence", [])
    if not isinstance(entries, list):
        raise LicenceProvenanceError("a stored licence list is not a list")
    groups.append(entries)


__all__ = [
    "LICENCE_USES",
    "LicenceEntry",
    "LicenceProvenanceError",
    "LicenceUse",
    "has_licence_duty",
    "licence_entry",
    "licence_from_summary",
    "merge_licence",
]
