"""Per-field plan evidence using committed examples; CPU only, no provider calls."""

from __future__ import annotations

import json
from copy import deepcopy
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pytest
from pydantic import BaseModel, ValidationError

from image_correction.gemini_reference_smoke import GeminiReferenceOptions
from image_correction.qualification_settings import QualificationFixturePlan, ReferenceVariant
from image_correction.sam3_parity import ParityFixturePlan
from scripts.retrieval_eval.vl_embed_plan import (
    EvaluationPlan,
    FusionGrid,
    NegativePolicy,
    SliceGroup,
)
from scripts.wp13_qwen_live import RunPlan, SyntheticSource
from tests.support.qualification import TEST_FIXTURE_PLAN

ROOT = Path(__file__).resolve().parents[2]


def example(name: str) -> dict[str, Any]:
    result: dict[str, Any] = json.loads(
        (ROOT / "configs/evaluation" / name).read_text(encoding="utf-8")
    )
    return result


@dataclass(frozen=True)
class FieldCase:
    row: str
    model: type[BaseModel]
    document: dict[str, Any]
    field: str


WP13 = example("wp13-run-plan.example.json")
RETRIEVAL = example("vl-embed-plan.example.json")
QUALIFICATION = TEST_FIXTURE_PLAN.model_dump(mode="json")
PARITY = example("sam3-parity-fixture.example.json")
GEMINI = example("gemini-reference-run-plan.example.json")


def cases(first: int, model: type[BaseModel], document: dict[str, Any]) -> list[FieldCase]:
    return [
        FieldCase(f"C{first + index:03d}", model, document, field)
        for index, field in enumerate(model.model_fields)
    ]


FIELD_CASES = [
    *cases(7, RunPlan, WP13),
    *cases(17, SyntheticSource, WP13["synthetic_source"]),
    *cases(20, EvaluationPlan, RETRIEVAL),
    *cases(58, SliceGroup, RETRIEVAL["slice_groups"][0]),
    *cases(62, FusionGrid, RETRIEVAL["fusion_grid"]),
    *cases(65, NegativePolicy, RETRIEVAL["n059"]),
    *cases(68, QualificationFixturePlan, QUALIFICATION),
    *cases(86, ReferenceVariant, QUALIFICATION["reference_variants"][0]),
    *cases(90, ParityFixturePlan, PARITY),
    *cases(98, GeminiReferenceOptions, GEMINI),
]


@pytest.mark.parametrize("case", FIELD_CASES, ids=lambda case: case.row)
@pytest.mark.parametrize("mode", ["missing", "invalid"])
def test_field_refusal(case: FieldCase, mode: str) -> None:
    """A missing/invalid sibling cannot accidentally satisfy this field's evidence."""
    case.model.model_validate(deepcopy(case.document))
    document = deepcopy(case.document)
    if mode == "missing":
        del document[case.field]
    else:
        # Nullable fields still need an invalid structural/type witness.
        document[case.field] = (
            {} if document[case.field] is None or case.field == "synthetic_source" else None
        )
    with pytest.raises(ValidationError) as caught:
        case.model.model_validate(document)
    assert any(error["loc"][:1] == (case.field,) for error in caught.value.errors())


@pytest.mark.parametrize(
    "model,document,changes",
    [
        (RunPlan, WP13, {"base_profile": "configs/alternative.yaml"}),
        (EvaluationPlan, RETRIEVAL, {"labels": "Test-owned alternative provenance."}),
        (ReferenceVariant, QUALIFICATION["reference_variants"][0], {"label": "alternative"}),
        (ParityFixturePlan, PARITY, {"case_id": "alternative-case"}),
    ],
    ids=["C008-plan", "C025-plan", "C086-plan", "C091-plan"],
)
def test_record_metadata_round_trip(
    model: type[BaseModel], document: dict[str, Any], changes: dict[str, Any]
) -> None:
    selected = deepcopy(document)
    selected.update(changes)
    assert all(document[key] != value for key, value in changes.items())
    produced = model.model_validate(selected).model_dump_json()
    restored = model.model_validate_json(produced).model_dump(mode="json")
    for key, value in changes.items():
        assert restored[key] == value


def test_protocol_identities_have_no_deployment_override() -> None:
    """C007/C020/C090 are wire identities, not mutable deployment values."""
    for model, document in (
        (RunPlan, WP13),
        (EvaluationPlan, RETRIEVAL),
        (ParityFixturePlan, PARITY),
    ):
        with pytest.raises(ValidationError):
            model.model_validate({**document, "schema_version": "other-protocol/2"})
