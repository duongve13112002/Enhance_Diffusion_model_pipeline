"""Validate supplied evaluation rows and declared metadata without language rules."""

from __future__ import annotations

import unicodedata
from collections import Counter, defaultdict
from collections.abc import Iterable, Mapping, Sequence

from pydantic import ValidationError

from .vl_embed_plan import EvaluationPlan, QueryRow


class QuerySetError(ValueError):
    """Rows violate their explicit experiment plan or leak rules."""


def fold(text: str) -> str:
    """Generic Unicode case/accent fold; no language-specific transliteration."""
    decomposed = unicodedata.normalize("NFKD", text.casefold())
    return " ".join("".join(c for c in decomposed if not unicodedata.combining(c)).split())


def mix_family(tag: str) -> str | None:
    return "+".join(sorted(tag[4:].split("+"))) if tag.startswith("mix:") else None


def build_rows(data: Sequence[Mapping[str, object]]) -> list[dict[str, object]]:
    return [dict(row) for row in data if row["block"] == "base"]


def validate_rows(
    rows: Sequence[Mapping[str, object]],
    labels: Mapping[str, Iterable[str]],
    forbidden_fragments: Iterable[str],
    *,
    plan: EvaluationPlan,
) -> None:
    base = [row for row in rows if row["block"] == "base"]
    if {row["concept_id"] for row in base} != set(labels):
        raise QuerySetError("the supplied query table and corpus disagree on the concept set")
    forbidden = [fragment.casefold() for fragment in forbidden_fragments if fragment]
    seen: set[str] = set()
    ids: set[str] = set()
    shapes: dict[str, Counter[str]] = defaultdict(Counter)
    for row in rows:
        try:
            checked = QueryRow.model_validate(row)
        except ValidationError as error:
            raise QuerySetError("malformed query row") from error
        language = checked.language
        if language == "mixed":
            codes = str(checked.mix_family).split("+")
            if (
                not plan.min_mix_languages <= len(codes) <= plan.max_mix_languages
                or len(set(codes)) != len(codes)
                or codes != sorted(codes)
                or not set(codes) <= set(plan.language_codes)
            ):
                raise QuerySetError("invalid declared mixed-language metadata")
        elif language not in plan.language_codes:
            raise QuerySetError("unknown declared language tag")
        text = checked.text
        key = fold(text)
        if key in seen or checked.query_id in ids:
            raise QuerySetError("duplicate query text or id")
        seen.add(key)
        ids.add(checked.query_id)
        if not plan.min_query_characters <= len(text) <= plan.max_query_characters:
            raise QuerySetError("query length is outside its declared bound")
        if any(fragment in text.casefold() for fragment in forbidden):
            raise QuerySetError("query names an id, hash or file name")
        if checked.kind == "positive":
            if checked.concept_id is None or checked.concept_id not in labels:
                raise QuerySetError("query names a concept outside the corpus")
            if key in {fold(name) for name in labels[checked.concept_id]}:
                raise QuerySetError("query equals a stored label or alias")
        if checked.block == "base":
            group = plan.tag_groups.get(language)
            if group is None:
                raise QuerySetError("base row has no declared shape group")
            shapes[str(checked.concept_id)][group] += 1
    if any(dict(shape) != plan.base_shape for shape in shapes.values()):
        raise QuerySetError("supplied base rows differ from their declared per-concept shape")
