"""Validated, explicit inputs for a retrieval experiment; no language inference."""

from __future__ import annotations

import hashlib
from pathlib import Path
from typing import Annotated, Literal

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    StrictFloat,
    StrictInt,
    StrictStr,
    model_validator,
)

from image_correction.json_depth import MAX_STORED_JSON_DEPTH, loads_bounded

Text = Annotated[StrictStr, Field(min_length=1)]
PositiveInt = Annotated[StrictInt, Field(gt=0)]
PositiveFloat = Annotated[StrictFloat, Field(gt=0, allow_inf_nan=False)]
Probability = Annotated[StrictFloat, Field(gt=0, lt=1, allow_inf_nan=False)]
Texts = Annotated[tuple[Text, ...], Field(min_length=1)]
Integers = Annotated[tuple[PositiveInt, ...], Field(min_length=1)]


class PlanValue(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, hide_input_in_errors=True)


class QueryRow(PlanValue):
    query_id: Text
    concept_id: Text | None
    position: PositiveInt | None
    text: Text
    language: Text
    mix_family: Text | None
    block: Literal["base", "extension", "n059"]
    kind: Literal["positive", "no_match", "near_miss"]
    cluster: Text | None

    @model_validator(mode="after")
    def gold_and_cluster(self) -> QueryRow:
        if self.kind == "positive":
            if self.concept_id is None or self.cluster is not None or self.block == "n059":
                raise ValueError("positive rows need gold and no negative cluster")
        elif self.concept_id is not None or self.cluster is None or self.block != "n059":
            raise ValueError("negative rows need a cluster, no gold and the n059 block")
        if (self.language == "mixed") != (self.mix_family is not None):
            raise ValueError("mixed rows require exactly their declared family")
        return self


class SliceGroup(PlanValue):
    name: Text
    scope: Literal["all", "mono", "mixed"]
    languages_any: tuple[Text, ...]
    languages_none: tuple[Text, ...]


class FusionGrid(PlanValue):
    rrf_k: Integers
    image_weight: Annotated[tuple[PositiveFloat, ...], Field(min_length=1)]
    top_k: Integers


class NegativePolicy(PlanValue):
    false_accept_bound: Probability
    min_no_match: PositiveInt
    min_near_miss: PositiveInt


class EvaluationPlan(PlanValue):
    # Protocol identity, independent of the selected corpus/languages/model widths.
    schema_version: Literal["vl-embed-plan/1"]
    query_file: Text
    query_sha256: Annotated[StrictStr, Field(pattern=r"^[0-9a-f]{64}$")]
    max_data_bytes: PositiveInt
    spec_text: Text
    labels: Text
    seed: StrictInt
    fit_concepts: PositiveInt
    negative_fit_clusters: PositiveInt
    language_codes: Texts
    language_aliases: dict[Text, Text]
    tag_groups: dict[Text, Text]
    base_shape: dict[Text, PositiveInt]
    min_query_characters: PositiveInt
    max_query_characters: PositiveInt
    min_mix_languages: PositiveInt
    max_mix_languages: PositiveInt
    extension_cells: dict[Text, PositiveInt]
    negative_counts: dict[Literal["no_match", "near_miss"], PositiveInt]
    slice_groups: tuple[SliceGroup, ...]
    required_slices: Texts
    text_point_checks: dict[Text, Text]
    image_point_slices: Texts
    ks: Integers
    gate_k: PositiveInt
    fit_objectives: Texts
    confidence: Probability
    language_margin: Annotated[StrictFloat, Field(ge=0, le=1, allow_inf_nan=False)]
    language_min_queries: PositiveInt
    query_leak_ngram: PositiveInt
    forbidden_fragments: tuple[Text, ...]
    native_dimensions: PositiveInt
    slice_dimensions: Integers
    arm_families: dict[Literal["a0", "a1"], Text]
    device_id: Text
    fusion_grid: FusionGrid
    scorer: Literal["production_hybrid_v1"]
    n059: NegativePolicy

    @model_validator(mode="after")
    def consistent_choices(self) -> EvaluationPlan:
        if self.min_query_characters > self.max_query_characters:
            raise ValueError("query character interval is empty")
        if not 1 < self.min_mix_languages <= self.max_mix_languages:
            raise ValueError("a mix must declare multiple distinct languages")
        if set(self.arm_families) != {"a0", "a1"}:
            raise ValueError("both comparison arms need explicit families")
        if set(self.negative_counts) != {"no_match", "near_miss"}:
            raise ValueError("both negative kinds need explicit counts")
        if not self.tag_groups or set(self.tag_groups.values()) != set(self.base_shape):
            raise ValueError("base shape groups must be exactly the declared tag groups")
        if not self.extension_cells or not self.text_point_checks:
            raise ValueError("coverage and point-comparison obligations cannot be empty")
        codes = set(self.language_codes)
        if len(codes) != len(self.language_codes) or "mixed" in codes:
            raise ValueError("language codes must be unique and exclude the mixed wire marker")
        if any("+" in code or ":" in code or code.strip() != code for code in codes):
            raise ValueError("language metadata codes must be unambiguous protocol identifiers")
        if (
            not set(self.language_aliases) <= codes
            or not set(self.language_aliases.values()) <= codes
        ):
            raise ValueError("aliases must name declared language metadata")
        if set(self.language_aliases.values()) & set(self.language_aliases):
            raise ValueError("aliases must point directly to canonical metadata codes")
        if not set(self.tag_groups) <= codes | {"mixed"}:
            raise ValueError("tag groups must name declared metadata")
        group_names = [group.name for group in self.slice_groups]
        if len(set(group_names)) != len(group_names):
            raise ValueError("slice group names must be unique")
        if any(
            name in {"overall", "mixed"} or name.startswith(("lang:", "mix_family:"))
            for name in group_names
        ):
            raise ValueError("custom slice groups cannot shadow protocol slices")
        for group in self.slice_groups:
            if not set(group.languages_any + group.languages_none) <= codes:
                raise ValueError("slice group names an undeclared language")
            if set(group.languages_any) & set(group.languages_none):
                raise ValueError("slice group language constraints conflict")
        for values in (self.ks, self.slice_dimensions, self.required_slices, self.fit_objectives):
            if len(set(values)) != len(values):
                raise ValueError("experiment lists must not contain duplicate choices")
        metrics = {"mrr", *(f"recall_at_{k}" for k in self.ks)}
        if self.gate_k not in self.ks or not set(self.fit_objectives) <= metrics:
            raise ValueError("gate and fit objectives must be reported metrics")
        if max(self.slice_dimensions) > self.native_dimensions:
            raise ValueError("a slice cannot exceed the declared native width")
        if not set(self.text_point_checks.values()) | set(self.image_point_slices) <= set(
            self.required_slices
        ):
            raise ValueError("point comparisons must be required coverage slices")
        if not 0 < self.negative_fit_clusters < sum(self.negative_counts.values()):
            raise ValueError("negative split must leave both sides nonempty")
        return self


def _unique_object(pairs: list[tuple[str, object]]) -> dict[str, object]:
    result: dict[str, object] = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("duplicate experiment JSON key")
        result[key] = value
    return result


def _reject_constant(value: str) -> None:
    raise ValueError("nonfinite experiment JSON number")


def _contained(root: Path, value: str) -> Path:
    path = (root / value).resolve()
    if (
        not path.is_relative_to(root)
        or not path.is_relative_to((root / "configs").resolve())
        or not path.is_file()
    ):
        raise ValueError("experiment input must be a file inside project configs")
    return path


def _json(raw: bytes) -> object:
    return loads_bounded(
        raw,
        max_depth=MAX_STORED_JSON_DEPTH,
        object_pairs_hook=_unique_object,
        parse_constant=_reject_constant,
    )


def frozen_plan(path: Path) -> EvaluationPlan:
    # Parser-bound bootstrap envelope; material query-data budgets are explicit plan values.
    with path.open("rb") as source:
        raw = source.read(1_048_577)
    if len(raw) > 1_048_576:
        raise ValueError("experiment plan exceeds its parser envelope")
    return EvaluationPlan.model_validate(_json(raw))


def load_plan(root: Path, value: str) -> EvaluationPlan:
    return frozen_plan(_contained(root.resolve(), value))


def load_queries(root: Path, plan: EvaluationPlan) -> list[dict[str, object]]:
    path = _contained(root.resolve(), plan.query_file)
    with path.open("rb") as source:
        raw = source.read(plan.max_data_bytes + 1)
    if len(raw) > plan.max_data_bytes:
        raise ValueError("query data exceeds its explicit byte budget")
    if hashlib.sha256(raw).hexdigest() != plan.query_sha256:
        raise ValueError("query data digest mismatch")
    rows = [
        QueryRow.model_validate(_json(line)).model_dump(mode="json") for line in raw.splitlines()
    ]
    ids = [row["query_id"] for row in rows]
    if not rows or len(set(ids)) != len(ids):
        raise ValueError("query ids must be nonempty and unique")
    return rows
