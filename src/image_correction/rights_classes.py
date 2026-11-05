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
    # The asset's image pixels are embedded into the retrieval index (decision 558); separate
    # from ``text_index``, which only lets the asset's metadata text be embedded. The pixels are
    # sent to the configured embedding service, which may be a remote host over HTTPS, so this
    # use also covers that transfer: a class that allows only local processing of its pixels
    # must not list it when the embedding service is not on the same host (review B B-9).
    IMAGE_INDEX = "image_index"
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


# Safety-bound: scripts that hold Latin look-alike letters. An id that mixes ASCII letters with
# one of these cannot be told from a spoof without the UTS #39 confusables table, which the
# standard library lacks, so it is treated as a look-alike marker (fail closed).
_LOOKALIKE_SCRIPTS = frozenset({"CYRILLIC", "GREEK", "COPTIC", "ARMENIAN", "CHEROKEE"})
_MARKER_SKELETON = "".join(char for char in RIGHTS_CLASS_PREFIX if char.isalnum())


def _looks_like_class_marker(license_id: str) -> bool:
    """Whether the id reads as the class marker, whatever is inserted between its letters.

    The check is by class of character, not by a list. NFKC maps full-width and other
    compatibility forms, casefolding drops case and NFKD splits off accents. Then every
    control, format, space, mark, punctuation, dash and symbol character is dropped, so any
    separator or invisible insertion leaves only letters and digits. A non-ASCII letter
    whose Unicode name ends in one Latin letter (for example the Cyrillic dotted ``i`` or the
    dotless ``i``) counts as that letter. The id is a look-alike when the remaining skeleton
    holds ``rightsclass``, or when ASCII letters are mixed with letters of a script that has
    Latin look-alikes (see ``_LOOKALIKE_SCRIPTS``).
    """

    text = unicodedata.normalize("NFKD", unicodedata.normalize("NFKC", license_id).casefold())
    skeleton: list[str] = []
    has_ascii_letter = has_lookalike_script = False
    for char in text:
        category = unicodedata.category(char)
        if char.isascii():
            if char.isalnum():
                skeleton.append(char)
                has_ascii_letter = has_ascii_letter or char.isalpha()
            continue
        if category[0] != "L":
            continue
        name = unicodedata.name(char, "")
        has_lookalike_script = has_lookalike_script or name.split(" ", 1)[0] in _LOOKALIKE_SCRIPTS
        last = name.rsplit(" ", 1)[-1]
        if len(last) == 1 and last.isascii() and last.isalpha():
            skeleton.append(last.lower())
    return _MARKER_SKELETON in "".join(skeleton) or (has_ascii_letter and has_lookalike_script)


def class_permits(policy: RightsPolicy, use: RightsClassUse, uses: RightsClassUses) -> bool:
    """Whether ``use`` is permitted by the policy's class; an unclassed policy is unaffected."""

    return license_class_permits(policy.license_id, use, uses)


def license_class_permits(
    license_id: str | None, use: RightsClassUse, uses: RightsClassUses
) -> bool:
    """``class_permits`` for a frozen licence id (bundle entries carry only the id)."""

    name = _class_name(license_id)
    return name is None or use in uses.get(name, frozenset())


def is_rights_class_license(license_id: str | None) -> bool:
    """Whether a frozen licence id is an exact ``rights-class:`` marker.

    Provenance uses this, not :func:`license_class_permits`: a look-alike marker is refused as a
    permission but is not a user-declared class, so a duty it carries is still recorded."""

    return license_id is not None and license_id.startswith(RIGHTS_CLASS_PREFIX)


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
    "is_rights_class_license",
    "license_class_permits",
    "parse_rights_class_uses",
    "rights_class_license_id",
    "rights_class_of",
    "validate_rights_class_name",
]
