"""User-declared rights classes and the per-profile uses each class permits (R3-KB-IMPORT).

A rights class names a user decision about a whole data set (for example ``rnd_noncommercial``)
rather than a public licence. A rights policy carries its class in ``license_id`` as
``rights-class:<name>``; a policy without the prefix is an ordinary licence and keeps its
legacy behaviour. Which uses a class permits is a deployment choice (decision 315): every
knowledge profile states the full ``rights_class_uses`` map, a missing map is refused, and a
class absent from the map permits nothing, so its records are skipped and counted, never used.

The record-level ``RightsPolicy`` grants still apply; a class use only narrows them. This module
is pure (standard library and Pydantic types only) so configuration, the index builder and the
automatic bundles share one parser.
"""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Mapping
from enum import StrEnum
from types import MappingProxyType

from image_correction.references import RightsPolicy

# Protocol-bound: the licence-id marker of a user-declared rights class.
RIGHTS_CLASS_PREFIX = "rights-class:"
# Protocol-bound: class names are short lowercase identifiers so a marker is unambiguous.
RIGHTS_CLASS_NAME = re.compile(r"[a-z][a-z0-9_]{0,63}")
# Protocol-bound parser bound on the number of declared classes in one profile.
MAX_RIGHTS_CLASSES = 64


class RightsClassUse(StrEnum):
    """A use of a class-marked record that a profile may permit."""

    TEXT_INDEX = "text_index"
    EDITOR_REFERENCE = "editor_reference"
    LOCAL_VLM = "local_vlm"
    CLOUD_VLM = "cloud_vlm"
    # A cloud editor (for example Gemini) receiving the image; separate from ``cloud_vlm``.
    CLOUD_EDITOR_REFERENCE = "cloud_editor_reference"
    PUBLISH = "publish"
    TRAINING = "training"


RightsClassUses = Mapping[str, frozenset[RightsClassUse]]


class RightsClassError(ValueError):
    """A rights-class name or use map is invalid."""


def validate_rights_class_name(value: str) -> str:
    if RIGHTS_CLASS_NAME.fullmatch(value) is None:
        raise RightsClassError("rights class names must be lowercase identifiers")
    return value


def parse_rights_class_uses(value: object) -> RightsClassUses:
    """Validate a profile map ``{class: [use, ...]}``; ``None`` (a missing map) is refused."""

    if value is None:
        raise RightsClassError("rights_class_uses is required; state an empty map for none")
    if not isinstance(value, Mapping):
        raise RightsClassError("rights_class_uses must map class names to use lists")
    if len(value) > MAX_RIGHTS_CLASSES:
        raise RightsClassError("rights_class_uses declares too many classes")
    parsed: dict[str, frozenset[RightsClassUse]] = {}
    for name, uses in value.items():
        if not isinstance(name, str):
            raise RightsClassError("rights class names must be strings")
        validate_rights_class_name(name)
        if isinstance(uses, (str, bytes)) or not isinstance(uses, (list, tuple, frozenset, set)):
            raise RightsClassError(f"uses of rights class {name!r} must be a list")
        items = list(uses)
        try:
            parsed_uses = [RightsClassUse(item) for item in items]
        except ValueError:
            raise RightsClassError(f"rights class {name!r} names an unknown use") from None
        if len(parsed_uses) != len(set(parsed_uses)):
            raise RightsClassError(f"uses of rights class {name!r} must be unique")
        parsed[name] = frozenset(parsed_uses)
    return MappingProxyType(dict(sorted(parsed.items())))


def canonical_rights_class_uses(uses: RightsClassUses) -> dict[str, list[str]]:
    """The sorted JSON form that digests and configuration echoes bind."""

    return {name: sorted(item.value for item in uses[name]) for name in sorted(uses)}


def rights_class_of(policy: RightsPolicy) -> str | None:
    """The class a policy declares, or ``None`` for an ordinary licence.

    A prefixed id whose name is not a valid class name is still a class marker; it resolves to
    the invalid name, which no validated map can hold, so it permits nothing (fail closed).
    """

    return _class_name(policy.license_id)


def _class_name(license_id: str | None) -> str | None:
    if license_id is None:
        return None
    if license_id.startswith(RIGHTS_CLASS_PREFIX):
        return license_id[len(RIGHTS_CLASS_PREFIX) :]
    if _looks_like_class_marker(license_id):
        # Fail closed (CF-1): a look-alike marker is a class with an invalid name, which no
        # validated map can hold, never an ordinary licence that every use is allowed for.
        return _SPOOFED_CLASS
    return None


# Safety-bound: a name no validated map holds (it fails ``RIGHTS_CLASS_NAME``).
_SPOOFED_CLASS = "?spoofed-marker"


def _looks_like_class_marker(license_id: str) -> bool:
    """Whether the id reads as the class marker after Unicode folding.

    NFKC maps full-width forms to ASCII, casefolding drops case, and whitespace, format
    characters (zero-width) and dash punctuation are normalised or removed, so ``Rights-Class:x``,
    a zero-width or full-width variant and a Unicode hyphen all read as the marker.
    """

    folded = unicodedata.normalize("NFKC", license_id).casefold()
    kept: list[str] = []
    for char in folded:
        category = unicodedata.category(char)
        if category == "Cf" or char.isspace():
            continue
        kept.append("-" if category == "Pd" else char)
    return RIGHTS_CLASS_PREFIX in "".join(kept)


def class_permits(policy: RightsPolicy, use: RightsClassUse, uses: RightsClassUses) -> bool:
    """Whether ``use`` is permitted by the policy's class; an unclassed policy is unaffected."""

    return license_class_permits(policy.license_id, use, uses)


def license_class_permits(
    license_id: str | None, use: RightsClassUse, uses: RightsClassUses
) -> bool:
    """``class_permits`` for a frozen licence id (bundle entries carry only the id)."""

    name = _class_name(license_id)
    return name is None or use in uses.get(name, frozenset())


def rights_class_license_id(name: str) -> str:
    return RIGHTS_CLASS_PREFIX + validate_rights_class_name(name)


__all__ = [
    "MAX_RIGHTS_CLASSES",
    "RIGHTS_CLASS_PREFIX",
    "RightsClassError",
    "RightsClassUse",
    "RightsClassUses",
    "canonical_rights_class_uses",
    "class_permits",
    "license_class_permits",
    "parse_rights_class_uses",
    "rights_class_license_id",
    "rights_class_of",
    "validate_rights_class_name",
]
