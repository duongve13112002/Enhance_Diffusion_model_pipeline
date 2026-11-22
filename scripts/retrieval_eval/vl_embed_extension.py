"""Generic query-block coverage and slices; language labels are supplied metadata."""

from __future__ import annotations

from collections import Counter
from collections.abc import Mapping, Sequence

from .vl_embed_plan import EvaluationPlan
from .vl_embed_queries import QuerySetError, fold


def _block(
    data: Sequence[Mapping[str, object]], block: str, first_number: int
) -> list[dict[str, object]]:
    selected = [dict(row) for row in data if row["block"] == block]
    for offset, row in enumerate(selected):
        row["query_id"] = f"vlq-{first_number + offset:04d}"
    return selected


def build_extension_rows(
    confirm: Sequence[str], first_number: int, *, data: Sequence[Mapping[str, object]]
) -> list[dict[str, object]]:
    rows = _block(data, "extension", first_number)
    if any(row["concept_id"] not in set(confirm) for row in rows):
        raise QuerySetError("an extension query names a concept outside the confirm side")
    return rows


def build_negative_rows(
    first_number: int, *, data: Sequence[Mapping[str, object]]
) -> list[dict[str, object]]:
    return _block(data, "n059", first_number)


def row_languages(row: Mapping[str, object], *, plan: EvaluationPlan) -> frozenset[str]:
    raw = (
        str(row["mix_family"]).split("+") if row["language"] == "mixed" else [str(row["language"])]
    )
    return frozenset(plan.language_aliases.get(code, code) for code in raw)


def slice_names(row: Mapping[str, object], *, plan: EvaluationPlan) -> list[str]:
    languages = row_languages(row, plan=plan)
    mixed = row["language"] == "mixed"
    names = ["overall", f"lang:{row['language']}"]
    if mixed:
        names += ["mixed", f"mix_family:{row['mix_family']}"]
    for group in plan.slice_groups:
        if group.scope != "all" and (group.scope == "mixed") != mixed:
            continue
        if group.languages_any and not languages.intersection(group.languages_any):
            continue
        if languages.intersection(group.languages_none):
            continue
        names.append(group.name)
    return names


def required_slices(*, plan: EvaluationPlan) -> list[str]:
    return list(plan.required_slices)


def validate_extension(
    rows: Sequence[Mapping[str, object]],
    *,
    confirm: Sequence[str],
    minimum: int,
    plan: EvaluationPlan,
) -> None:
    extension = [row for row in rows if row["block"] == "extension"]
    if any(row["concept_id"] not in set(confirm) for row in extension):
        raise QuerySetError("an extension query names a concept outside the confirm side")
    cells = Counter(
        str(row["mix_family"] if row["language"] == "mixed" else row["language"])
        for row in extension
    )
    if dict(cells) != plan.extension_cells:
        raise QuerySetError("extension cell counts differ from the declared plan")
    if any(size < minimum for size in plan.extension_cells.values()):
        raise QuerySetError("an extension cell holds fewer queries than language_min_queries")
    negatives = [row for row in rows if row["block"] == "n059"]
    if dict(Counter(str(row["kind"]) for row in negatives)) != plan.negative_counts:
        raise QuerySetError("negative set counts differ from the declared plan")
    if len({row["cluster"] for row in negatives}) != len(negatives):
        raise QuerySetError("negative queries must be independent (one cluster each)")
    if any(row["concept_id"] is not None for row in negatives):
        raise QuerySetError("a negative query must not carry a gold concept")
    texts = [fold(str(row["text"])) for row in rows]
    if len(set(texts)) != len(texts):
        raise QuerySetError("the combined query set holds duplicate texts")
    counts: Counter[str] = Counter()
    for row in rows:
        if row["kind"] == "positive" and row["concept_id"] in set(confirm):
            counts.update(slice_names(row, plan=plan))
    missing = [name for name in plan.required_slices if counts[name] < minimum]
    if missing:
        raise QuerySetError(f"required slices below minimum or absent: {missing}")
