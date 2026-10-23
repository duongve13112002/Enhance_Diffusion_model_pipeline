"""Concept cards: generated names and image captions per knowledge concept (R3-CONCEPT-RETRIEVAL).

A card adds what a curator's keyword and description lack for retrieval in other languages:
names per configured language and one caption per image, generated once per concept by the
local VLM (escalation to a cloud model only after a failed local card, by a separate paid
run). A card is a sidecar: it is never written into ``infor.txt``, the knowledge store or the
curator, and nothing here approves a record (decision 267).

Fail-closed rules:

1. Every generated value is flagged by route, model, revision, prompt hash and input hash.
2. A response is parsed strictly: exact keys, the configured languages only, bounded counts
   and lengths, no control or format characters and no ``;`` (the ``semantic_text_v4``
   list separator); anything else refuses the whole response.
3. Acceptance is model-free. A name is rejected when its fold (``trigram_fold``) equals the
   fold of another concept's keyword or of a name generated for another concept; the rule
   is symmetric, so the result never depends on card order. Self-retrieval (rank 1 for the
   own concept) is applied from scores the caller computes with the evaluated embedder.
   Rejected names are logged with their reason and never reach index text.
4. A card fails when no valid response arrived or a configured language kept no name; a
   failed card contributes no text, and the concept stays retrievable by its description.
5. ``semantic_text_v4`` is ``semantic_text_v3`` plus the accepted names and captions. The
   near-neighbour list is kept out of the text: it names other concepts and serves only as
   reranker hard negatives. A text over the projection bound is refused, never truncated.
"""

from __future__ import annotations

import hashlib
import json
import math
import re
import unicodedata
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import PurePosixPath
from typing import Any, Final, Literal, Self
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    StrictFloat,
    StrictInt,
    StrictStr,
    field_validator,
    model_validator,
)

from image_correction.call_limits import CallLimitOrZero, fits_within
from image_correction.concept_mentions import trigram_fold
from image_correction.knowledge_text_projection import (
    MAX_PROJECTION_CHARACTERS,
    TextProjectionError,
)
from image_correction.language_tag import normalize_language_tag
from image_correction.rights_classes import (
    RightsClassUse,
    RightsClassUses,
    parse_rights_class_uses,
)

# Protocol-bound ids: the card record schema and the text projection it feeds.
CARD_SCHEMA_VERSION: Final = "concept_card_v1"
SEMANTIC_TEXT_V4: Final = "semantic_text_v4"
# Protocol-bound frames of ``semantic_text_v4``; a wording change is a new projection id.
_NAMES_FRAME: Final = "Names ({language}): "
_IMAGE_FRAME: Final = "Image: "
_NAME_SEPARATOR: Final = "; "
# Protocol-bound label of a deterministic diacritic-free copy of one language's names.
FOLDED_SUFFIX: Final = "-folded"
_SHA256: Final = re.compile(r"[0-9a-f]{64}")
# Protocol-bound: the knowledge registry id grammar (``scripts/retrieval_eval/store.py``).
_IDENTIFIER: Final = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,127}")

AcceptanceRule = Literal["no_folded_collision", "self_retrieval_rank_1"]
CloudRoute = Literal["haiku_escalation", "none"]
CardRoute = Literal["local_vlm", "haiku_escalation"]
CardStatus = Literal["accepted", "failed"]
# Card settings that meter cloud spend only; ``ConceptCardSettings.digest`` leaves them out.
_BUDGET_ONLY_FIELDS: Final = (
    "max_cloud_calls_per_run",
    "max_cloud_calls_per_calendar_day",
    "calendar_day_zone",
)
# Card settings read only by ``accept``, after generation; the accepted manifest binds them
# instead of the digest, so they never orphan generated cards.
_ACCEPT_ONLY_FIELDS: Final = ("self_retrieval_max_rank",)

# Protocol-bound rejection and failure reasons.
REJECT_FOLDED_COLLISION: Final = "folded_collision"
REJECT_SELF_RETRIEVAL: Final = "self_retrieval_rank_above_max"
FAIL_NO_VALID_RESPONSE: Final = "no_valid_response"
FAIL_LANGUAGE_WITHOUT_NAME: Final = "language_without_name"

# Code-owned card prompt (prompt id -> system text). The profile names the id; the text and
# its hash are bound into every card, so a wording change is a new id.
CONCEPT_CARD_PROMPTS: Final[Mapping[str, str]] = {
    "CONCEPT_CARD_V01": (
        "You write a concept card for one knowledge concept that is used to find reference "
        "images.\n"
        "The user message is a JSON object with the concept keyword, the curator's "
        "description, a list of language codes, the maximum number of names per language "
        "and the number of attached images.\n"
        "Names: for each language code, give at most the maximum number of names that a "
        "person writing in that language uses for exactly this concept: the usual "
        "translation or transliteration and common spellings, in the language's own script. "
        "Never give the name of a broader, narrower or related concept, a description or an "
        "explanation. When you do not know a name in a language, return an empty list for "
        "that language.\n"
        "Captions: for each attached image, in order, one short English sentence that says "
        "what the image shows. Never copy text that is visible in an image.\n"
        "Return only the JSON object the response schema requires."
    ),
}


class ConceptCardError(ValueError):
    """A card setting, response or record was refused."""

    def __init__(self, code: str, detail: str) -> None:
        super().__init__(f"{code}: {detail}")
        self.code = code


class ConceptCardSettings(BaseModel):
    """Validated card profile; every key is required (no hidden defaults, decision 315)."""

    model_config = ConfigDict(
        extra="forbid", frozen=True, hide_input_in_errors=True, allow_inf_nan=False
    )

    language_list: tuple[StrictStr, ...] = Field(min_length=1)
    folded_copy_languages: tuple[StrictStr, ...]
    max_names_per_language: StrictInt = Field(ge=1)
    max_name_characters: StrictInt = Field(ge=1)
    max_captions_per_concept: StrictInt = Field(ge=0)
    max_caption_characters: StrictInt = Field(ge=1)
    neighbour_count: StrictInt = Field(ge=0)
    acceptance_rules: tuple[AcceptanceRule, ...] = Field(min_length=1)
    # Rule ``self_retrieval_rank_1`` keeps a name whose own concept ranks at most this high.
    self_retrieval_max_rank: StrictInt = Field(ge=1)
    prompt_revision: StrictStr
    local_attempts: StrictInt = Field(ge=1)
    deadline_seconds: StrictFloat = Field(gt=0)
    cloud_route: CloudRoute
    # Cloud call caps (decisions 315, 457): an integer, or an explicit ``null`` for no cap (every
    # call is still counted by the ledger; absent is refused). 0 is the documented value of
    # ``cloud_route: none`` (it allows no cloud call), so it stays valid here.
    max_cloud_calls_per_run: CallLimitOrZero
    max_cloud_calls_per_calendar_day: CallLimitOrZero
    calendar_day_zone: StrictStr
    escalation_seed: StrictInt
    card_store_path: StrictStr
    source_rights_class: StrictStr
    rights_class_uses: RightsClassUses

    @field_validator("rights_class_uses", mode="before")
    @classmethod
    def parse_uses(cls, value: object) -> RightsClassUses:
        return parse_rights_class_uses(value)

    @field_validator("language_list", "folded_copy_languages")
    @classmethod
    def language_tags(cls, value: tuple[str, ...]) -> tuple[str, ...]:
        # The shared RFC 5646 validator (R3-CONFIG-CLEANUP D6): a card language is a content
        # language like the placement guard's, stored in the one case-folded form.
        try:
            folded = tuple(normalize_language_tag(item) for item in value)
        except ValueError as error:
            raise ValueError(
                f"card language codes must be RFC 5646 language tags: {error}"
            ) from None
        if len(folded) != len(set(folded)):
            raise ValueError("card language codes must be unique")
        if any(item.endswith(FOLDED_SUFFIX) for item in folded):
            raise ValueError("folded copies are derived; name the source language instead")
        return folded

    @field_validator("acceptance_rules")
    @classmethod
    def unique_rules(cls, value: tuple[str, ...]) -> tuple[str, ...]:
        if len(value) != len(set(value)):
            raise ValueError("card acceptance rules must be unique")
        return value

    @field_validator("prompt_revision")
    @classmethod
    def known_prompt(cls, value: str) -> str:
        if value not in CONCEPT_CARD_PROMPTS:
            raise ValueError("card prompt_revision names no code-owned card prompt")
        return value

    @field_validator("calendar_day_zone")
    @classmethod
    def known_zone(cls, value: str) -> str:
        if value != "UTC":
            try:
                ZoneInfo(value)
            except (ZoneInfoNotFoundError, ValueError, OSError):
                raise ValueError("calendar_day_zone must be an available IANA zone") from None
        return value

    @field_validator("card_store_path")
    @classmethod
    def relative_store(cls, value: str) -> str:
        path = PurePosixPath(value.replace("\\", "/"))
        if path.is_absolute() or ".." in path.parts or not path.parts or path.parts[0] != "runs":
            raise ValueError("card_store_path must be a relative path under runs/")
        if ":" in value:
            raise ValueError("card_store_path must be a relative path under runs/")
        return path.as_posix()

    @model_validator(mode="after")
    def consistent(self) -> Self:
        if not math.isfinite(self.deadline_seconds):
            raise ValueError("card deadline_seconds must be finite")
        if not set(self.folded_copy_languages) <= set(self.language_list):
            raise ValueError("folded_copy_languages must be card languages")
        if self.cloud_route == "none" and self.max_cloud_calls_per_run != 0:
            raise ValueError("cloud_route none cannot allow cloud calls")
        if not fits_within(self.max_cloud_calls_per_run, self.max_cloud_calls_per_calendar_day):
            raise ValueError("a card run cannot plan more cloud calls than one calendar day")
        if self.source_rights_class not in self.rights_class_uses:
            raise ValueError("source_rights_class must be declared in rights_class_uses")
        return self

    def allows(self, use: RightsClassUse) -> bool:
        return use in self.rights_class_uses[self.source_rights_class]

    @property
    def prompt_text(self) -> str:
        return CONCEPT_CARD_PROMPTS[self.prompt_revision]

    @property
    def prompt_sha256(self) -> str:
        return hashlib.sha256(self.prompt_text.encode("utf-8")).hexdigest()

    def digest(self) -> str:
        """Binds stored cards to every setting that shapes their content.

        The cloud call caps and their calendar zone only meter spend, so a day-only cap change
        (decision 372) does not orphan cards generated under the same content settings; the
        accept-only fields are bound by the accepted manifest.
        """

        payload = self.model_dump(mode="json", exclude={*_BUDGET_ONLY_FIELDS, *_ACCEPT_ONLY_FIELDS})
        payload["rights_class_uses"] = {
            name: sorted(item.value for item in uses)
            for name, uses in sorted(self.rights_class_uses.items())
        }
        return canonical_sha256(payload)


@dataclass(frozen=True, slots=True)
class CardContent:
    """Validated generated fields: names per configured language, then captions in order."""

    names: tuple[tuple[str, tuple[str, ...]], ...]
    captions: tuple[str, ...]

    def names_for(self, language: str) -> tuple[str, ...]:
        return dict(self.names).get(language, ())


@dataclass(frozen=True, slots=True)
class Rejection:
    field: str
    value: str
    reason: str

    def as_record(self) -> dict[str, str]:
        return {"field": self.field, "value": self.value, "reason": self.reason}


def canonical_sha256(value: object) -> str:
    data = json.dumps(
        value, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False
    )
    return hashlib.sha256(data.encode("utf-8")).hexdigest()


def folded_key(value: str) -> str:
    """The collision key: ``trigram_fold`` with whitespace collapsed."""

    return " ".join(trigram_fold(value).split())


def _clean(value: str) -> str:
    return " ".join(unicodedata.normalize("NFC", value).split())


def _invisible(character: str) -> bool:
    return unicodedata.category(character) in {"Cc", "Cf", "Co", "Cs", "Cn"}


def _generated_text(value: object, *, limit: int, field: str) -> str:
    if not isinstance(value, str):
        raise ConceptCardError("invalid_response", f"{field} must be a string")
    if any(_invisible(character) for character in value if character not in " \t\n"):
        raise ConceptCardError("invalid_response", f"{field} holds a control or format character")
    cleaned = _clean(value)
    if not cleaned or len(cleaned) > limit:
        raise ConceptCardError("invalid_response", f"{field} is empty or over its length bound")
    return cleaned


def card_image_count(available: int, settings: ConceptCardSettings) -> int:
    if isinstance(available, bool) or not isinstance(available, int) or available < 0:
        raise ConceptCardError("invalid_input", "image count must be a non-negative integer")
    return min(available, settings.max_captions_per_concept)


def card_response_schema(settings: ConceptCardSettings, image_count: int) -> dict[str, Any]:
    """The strict JSON schema sent as the structured-output contract of one card call."""

    name = {"type": "string", "minLength": 1, "maxLength": settings.max_name_characters}
    caption = {"type": "string", "minLength": 1, "maxLength": settings.max_caption_characters}
    return {
        "type": "object",
        "properties": {
            "names": {
                "type": "object",
                "properties": {
                    language: {
                        "type": "array",
                        "items": name,
                        "maxItems": settings.max_names_per_language,
                    }
                    for language in settings.language_list
                },
                "required": list(settings.language_list),
                "additionalProperties": False,
            },
            "captions": {
                "type": "array",
                "items": caption,
                "minItems": image_count,
                "maxItems": image_count,
            },
        },
        "required": ["names", "captions"],
        "additionalProperties": False,
    }


def card_user_text(
    *, keyword: str, description: str, settings: ConceptCardSettings, image_count: int
) -> str:
    """The user message of one card call (canonical JSON, so its hash is stable)."""

    return json.dumps(
        {
            "keyword": keyword,
            "description": description,
            "languages": list(settings.language_list),
            "max_names_per_language": settings.max_names_per_language,
            "image_count": image_count,
        },
        ensure_ascii=False,
        sort_keys=True,
    )


def card_input_sha256(
    *,
    concept_id: str,
    keyword: str,
    description: str,
    image_sha256: Sequence[str],
    settings: ConceptCardSettings,
) -> str:
    """Binds a card to the exact concept text, images, languages and prompt it came from."""

    return canonical_sha256(
        {
            "concept_id": concept_id,
            "keyword": keyword,
            "description": description,
            "image_sha256": list(image_sha256),
            "languages": list(settings.language_list),
            "max_names_per_language": settings.max_names_per_language,
            "prompt_sha256": settings.prompt_sha256,
        }
    )


def parse_card_response(
    payload: object, *, settings: ConceptCardSettings, image_count: int
) -> CardContent:
    """Strictly validate one model answer; any deviation refuses the whole answer."""

    if not isinstance(payload, Mapping) or set(payload) != {"names", "captions"}:
        raise ConceptCardError("invalid_response", "the card must hold exactly names and captions")
    names = payload["names"]
    if not isinstance(names, Mapping) or set(names) != set(settings.language_list):
        raise ConceptCardError("invalid_response", "names must hold exactly the card languages")
    parsed: list[tuple[str, tuple[str, ...]]] = []
    for language in settings.language_list:
        values = names[language]
        if not isinstance(values, list) or len(values) > settings.max_names_per_language:
            raise ConceptCardError("invalid_response", f"names.{language} is not a bounded list")
        kept: list[str] = []
        seen: set[str] = set()
        for value in values:
            text = _generated_text(
                value, limit=settings.max_name_characters, field=f"names.{language}"
            )
            if _NAME_SEPARATOR.strip() in text:
                raise ConceptCardError("invalid_response", f"names.{language} holds a ';'")
            if text.casefold() not in seen:
                seen.add(text.casefold())
                kept.append(text)
        parsed.append((language, tuple(kept)))
    captions = payload["captions"]
    if not isinstance(captions, list) or len(captions) != image_count:
        raise ConceptCardError("invalid_response", "captions must hold one entry per image")
    return CardContent(
        names=tuple(parsed),
        captions=tuple(
            _generated_text(value, limit=settings.max_caption_characters, field="captions")
            for value in captions
        ),
    )


def reject_folded_collisions(
    cards: Mapping[str, CardContent], keywords: Mapping[str, str]
) -> dict[str, tuple[CardContent, tuple[Rejection, ...]]]:
    """Drop every name whose fold is claimed by another concept (keyword or generated name).

    ``keywords`` holds every base concept, carded or not. A fold claimed by two concepts is
    rejected for both, so the result is independent of card order.
    """

    claims: dict[str, set[str]] = {}
    for concept_id, keyword in keywords.items():
        claims.setdefault(folded_key(keyword), set()).add(concept_id)
    for concept_id, content in cards.items():
        if concept_id not in keywords:
            raise ConceptCardError("invalid_input", f"{concept_id} has a card but no keyword")
        for _language, names in content.names:
            for name in names:
                claims.setdefault(folded_key(name), set()).add(concept_id)
    result: dict[str, tuple[CardContent, tuple[Rejection, ...]]] = {}
    for concept_id, content in cards.items():
        rejected: list[Rejection] = []
        kept_names: list[tuple[str, tuple[str, ...]]] = []
        for language, names in content.names:
            kept: list[str] = []
            for name in names:
                if claims[folded_key(name)] - {concept_id}:
                    rejected.append(Rejection(f"names.{language}", name, REJECT_FOLDED_COLLISION))
                else:
                    kept.append(name)
            kept_names.append((language, tuple(kept)))
        result[concept_id] = (
            CardContent(names=tuple(kept_names), captions=content.captions),
            tuple(rejected),
        )
    return result


def self_retrieval_rejections(
    concept_id: str, scores: Mapping[str, Mapping[str, float]], max_rank: int
) -> frozenset[str]:
    """Names whose own concept ranks below ``max_rank`` (Doc2Query-- filter).

    ``scores`` maps each name to its score per base concept. The own rank counts every other
    concept scoring at least as high, so a tie ranks against the name; ``max_rank`` 1 keeps
    only a unique best. A missing own score or a non-finite score rejects the name.
    """

    if isinstance(max_rank, bool) or not isinstance(max_rank, int) or max_rank < 1:
        raise ValueError("max_rank must be a positive integer")
    rejected: set[str] = set()
    for name, per_concept in scores.items():
        values = dict(per_concept)
        own = values.get(concept_id)
        if own is None or any(not math.isfinite(value) for value in values.values()):
            rejected.add(name)
            continue
        ahead = sum(1 for other, value in values.items() if other != concept_id and value >= own)
        if ahead >= max_rank:
            rejected.add(name)
    return frozenset(rejected)


def apply_rejections(
    content: CardContent, names: Iterable[str], reason: str
) -> tuple[CardContent, tuple[Rejection, ...]]:
    dropped = set(names)
    rejected: list[Rejection] = []
    kept_names: list[tuple[str, tuple[str, ...]]] = []
    for language, values in content.names:
        kept = []
        for value in values:
            if value in dropped:
                rejected.append(Rejection(f"names.{language}", value, reason))
            else:
                kept.append(value)
        kept_names.append((language, tuple(kept)))
    return CardContent(names=tuple(kept_names), captions=content.captions), tuple(rejected)


def card_failure(content: CardContent, settings: ConceptCardSettings) -> str | None:
    """The failure reason of an accepted-names card, or None when every language kept a name."""

    for language in settings.language_list:
        if not content.names_for(language):
            return f"{FAIL_LANGUAGE_WITHOUT_NAME}:{language}"
    return None


def folded_copies(
    content: CardContent, settings: ConceptCardSettings
) -> tuple[tuple[str, tuple[str, ...]], ...]:
    """Diacritic-free copies of the configured languages' names, labelled ``<lang>-folded``."""

    copies: list[tuple[str, tuple[str, ...]]] = []
    for language in settings.folded_copy_languages:
        values: list[str] = []
        for name in content.names_for(language):
            folded = folded_key(name)
            if folded != name.casefold() and folded not in values:
                values.append(folded)
        if values:
            copies.append((language + FOLDED_SUFFIX, tuple(values)))
    return tuple(copies)


def semantic_text_v4(
    v3_text: str,
    content: CardContent,
    *,
    settings: ConceptCardSettings,
    existing_names: Sequence[str],
) -> str:
    """``semantic_text_v3`` plus accepted names (per language, then folded copies) and captions.

    ``existing_names`` are the concept's keyword and aliases already in the v3 text; a name
    equal to one of them (NFC, case-folded) is not repeated.
    """

    if not v3_text:
        raise TextProjectionError("semantic_text_v4 needs the concept's v3 text")
    seen = {_clean(value).casefold() for value in existing_names}
    lines = [v3_text]
    for language, names in (*content.names, *folded_copies(content, settings)):
        added: list[str] = []
        for name in names:
            key = _clean(name).casefold()
            if key not in seen:
                seen.add(key)
                added.append(name)
        if added:
            lines.append(_NAMES_FRAME.format(language=language) + _NAME_SEPARATOR.join(added))
    for caption in content.captions:
        key = _clean(caption).casefold()
        if key not in seen:
            seen.add(key)
            lines.append(_IMAGE_FRAME + caption)
    text = "\n".join(lines)
    if len(text) > MAX_PROJECTION_CHARACTERS:
        raise TextProjectionError("semantic_text_v4 exceeds its character bound")
    return text


@dataclass(frozen=True, slots=True)
class ConceptCard:
    """One sidecar card record (schema ``concept_card_v1``)."""

    concept_id: str
    route: CardRoute
    model_id: str
    model_revision: str
    prompt_revision: str
    prompt_sha256: str
    input_sha256: str
    settings_sha256: str
    status: CardStatus
    failure_reason: str | None
    content: CardContent
    neighbours: tuple[str, ...]
    rejections: tuple[Rejection, ...]
    attempts: int

    def __post_init__(self) -> None:
        if _IDENTIFIER.fullmatch(self.concept_id) is None:
            raise ConceptCardError("invalid_record", "concept_id is not a registry id")
        for value in (self.prompt_sha256, self.input_sha256, self.settings_sha256):
            if _SHA256.fullmatch(value) is None:
                raise ConceptCardError("invalid_record", "card hashes must be sha256 hex")
        if self.failure_reason is not None and not isinstance(self.failure_reason, str):
            raise ConceptCardError("invalid_record", "failure_reason must be a string or null")
        if (self.status == "failed") != (self.failure_reason is not None):
            raise ConceptCardError("invalid_record", "a failed card states exactly one reason")
        if self.status == "failed" and (
            self.content.captions or any(n for _, n in self.content.names)
        ):
            raise ConceptCardError("invalid_record", "a failed card carries no generated text")
        if not self.model_id or not self.model_revision:
            raise ConceptCardError("invalid_record", "a card names its model and revision")
        if type(self.attempts) is not int or self.attempts < 0:
            raise ConceptCardError("invalid_record", "attempts must be a non-negative integer")

    def as_record(self) -> dict[str, Any]:
        return {
            "schema": CARD_SCHEMA_VERSION,
            "concept_id": self.concept_id,
            "generated": True,
            "route": self.route,
            "model_id": self.model_id,
            "model_revision": self.model_revision,
            "prompt_revision": self.prompt_revision,
            "prompt_sha256": self.prompt_sha256,
            "input_sha256": self.input_sha256,
            "settings_sha256": self.settings_sha256,
            "status": self.status,
            "failure_reason": self.failure_reason,
            "names": {language: list(values) for language, values in self.content.names},
            "captions": list(self.content.captions),
            "neighbours": list(self.neighbours),
            "rejections": [item.as_record() for item in self.rejections],
            "attempts": self.attempts,
        }


_RECORD_KEYS: Final = frozenset(
    {
        "schema",
        "concept_id",
        "generated",
        "route",
        "model_id",
        "model_revision",
        "prompt_revision",
        "prompt_sha256",
        "input_sha256",
        "settings_sha256",
        "status",
        "failure_reason",
        "names",
        "captions",
        "neighbours",
        "rejections",
        "attempts",
    }
)


def load_card_record(record: object, *, settings: ConceptCardSettings) -> ConceptCard:
    """Read one stored card back; it must match the active card settings exactly."""

    if not isinstance(record, Mapping) or set(record) != _RECORD_KEYS:
        raise ConceptCardError("invalid_record", "card keys do not match concept_card_v1")
    if record["schema"] != CARD_SCHEMA_VERSION or record["generated"] is not True:
        raise ConceptCardError("invalid_record", "not a generated concept_card_v1 record")
    if record["settings_sha256"] != settings.digest():
        raise ConceptCardError("settings_mismatch", "the card was built under other settings")
    if (
        record["prompt_revision"] != settings.prompt_revision
        or record["prompt_sha256"] != settings.prompt_sha256
    ):
        raise ConceptCardError("settings_mismatch", "the card was built with another prompt")
    if record["route"] not in ("local_vlm", "haiku_escalation") or record["status"] not in (
        "accepted",
        "failed",
    ):
        raise ConceptCardError("invalid_record", "unknown card route or status")
    names = record["names"]
    if not isinstance(names, Mapping) or set(names) != set(settings.language_list):
        raise ConceptCardError("invalid_record", "card names must hold the card languages")
    content = parse_card_response(
        {
            "names": {key: list(value) for key, value in names.items()},
            "captions": record["captions"],
        },
        settings=settings,
        image_count=len(record["captions"]) if isinstance(record["captions"], list) else -1,
    )
    neighbours = record["neighbours"]
    rejections = record["rejections"]
    if not isinstance(neighbours, list) or any(
        not isinstance(item, str) or _IDENTIFIER.fullmatch(item) is None for item in neighbours
    ):
        raise ConceptCardError("invalid_record", "neighbours must be registry ids")
    if not isinstance(rejections, list) or any(
        not isinstance(item, Mapping)
        or set(item) != {"field", "value", "reason"}
        or not all(isinstance(item[key], str) for key in item)
        for item in rejections
    ):
        raise ConceptCardError("invalid_record", "rejections must be field/value/reason rows")
    return ConceptCard(
        concept_id=str(record["concept_id"]),
        route=record["route"],
        model_id=str(record["model_id"]),
        model_revision=str(record["model_revision"]),
        prompt_revision=str(record["prompt_revision"]),
        prompt_sha256=str(record["prompt_sha256"]),
        input_sha256=str(record["input_sha256"]),
        settings_sha256=str(record["settings_sha256"]),
        status=record["status"],
        failure_reason=record["failure_reason"],
        content=content,
        neighbours=tuple(neighbours),
        rejections=tuple(
            Rejection(item["field"], item["value"], item["reason"]) for item in rejections
        ),
        attempts=record["attempts"],
    )
