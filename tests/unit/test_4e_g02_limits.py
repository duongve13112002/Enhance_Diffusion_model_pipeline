"""R3-T93 4E group G02: source ceilings removed from five modules (decision 315).

Each class below states what the removed ceiling was, what now bounds the value, and what
still refuses. The committed profiles are not touched: no row needed a profile key.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
from collections.abc import AsyncIterator
from copy import deepcopy
from pathlib import Path
from typing import Annotated, Any

import annotated_types
import pytest
from hypothesis import given
from hypothesis import strategies as st
from pydantic import TypeAdapter, ValidationError
from pydantic.fields import FieldInfo
from test_flux2_private_http import _report_payload
from test_method_comparison import _reuse_pair, refusal, write_spec

from image_correction.config import FLUX2_KLEIN_MAX_REFERENCE_IMAGES
from image_correction.contracts import RegistryId
from image_correction.correction_pipeline import CorrectionPipelineInput, CorrectionPipelineResult
from image_correction.flux2_private_http import (
    FluxHttpReport,
    HttpReferenceCase,
    HttpSentReference,
)
from image_correction.images_edit_endpoint import (
    ImagesEditInputError,
    ImagesEditLimits,
    read_images_edit_upload,
)
from image_correction.method_comparison import (
    ComparisonRunSpec,
    ComparisonSpec,
    _LabelsDocument,
    nearest_rank,
    read_spec,
)
from image_correction.paths import ProjectPaths
from image_correction.verification_contracts import FrozenPreservationGoal

# --- method_comparison: counts, widths and the percentile ---------------------------------


def _spec_document(**changes: Any) -> dict[str, Any]:
    document: dict[str, Any] = {
        "schema": "method-comparison-spec/1",
        "latency_target_seconds": 40.0,
        "target_percentile": 95,
        "small_n_threshold": 2,
        "runs": [{"run_directory": "runs/e2e/r1", "state": "warm", "labels": None}],
    }
    return document | changes


@pytest.mark.parametrize("count", [65, 200])
def test_a_spec_may_name_more_runs_than_the_old_source_ceiling(
    project_tmp: Path, count: int
) -> None:
    runs = [{"run_directory": f"runs/e2e/r{index}"} for index in range(count)]
    path = write_spec(project_tmp, runs)
    spec, _digest = read_spec(ProjectPaths(project_tmp), path)
    assert len(spec.runs) == count


def test_a_spec_still_refuses_an_empty_run_list_and_a_repeated_run(project_tmp: Path) -> None:
    with pytest.raises(ValidationError):
        ComparisonSpec.model_validate(_spec_document(runs=[]))
    runs = [{"run_directory": "runs/e2e/r1"}, {"run_directory": "runs/e2e/r1"}]
    path = write_spec(project_tmp, runs)
    with pytest.raises(Exception, match="spec_duplicate_run"):
        read_spec(ProjectPaths(project_tmp), path)


@pytest.mark.parametrize("case_count", [10_001, 12_000])
def test_a_case_selection_above_the_old_ceiling_is_matched_against_the_plan(
    project_tmp: Path, case_count: int
) -> None:
    reused, variant = _reuse_pair(project_tmp, ["case-0", "case-1"])
    reused["case_ids"] = [f"case-{index}" for index in range(case_count)]
    # Parsed (no count ceiling), then refused by the plan check, never by the width.
    assert refusal(project_tmp, reused, variant) == "case_ids_unknown"


def test_a_case_id_longer_than_the_old_width_is_matched_not_clamped(project_tmp: Path) -> None:
    reused, variant = _reuse_pair(project_tmp, ["case-0", "case-1"])
    reused["case_ids"] = ["c" * 129]
    assert refusal(project_tmp, reused, variant) == "case_ids_unknown"


@pytest.mark.parametrize("length", [513, 5_000])
def test_a_path_longer_than_the_old_width_is_parsed_and_refused_by_containment(
    length: int,
) -> None:
    parsed = ComparisonRunSpec.model_validate(
        {"run_directory": "r" * length, "state": "warm", "labels": "l" * length}
    )
    assert len(parsed.run_directory) == length and parsed.labels is not None


@pytest.mark.parametrize("field", ["run_directory", "labels"])
def test_an_empty_path_is_still_refused(field: str) -> None:
    document: dict[str, Any] = {"run_directory": "runs/e2e/r1", "state": "warm", "labels": None}
    document[field] = ""
    with pytest.raises(ValidationError):
        ComparisonRunSpec.model_validate(document)


def test_a_labels_document_beyond_the_old_widths_validates() -> None:
    labels = {f"case-{index}": "usable" for index in range(10_001)}
    document = _LabelsDocument.model_validate(
        {
            "schema": "method-comparison-labels/1",
            "run_id": "r" * 65,
            "plan_sha256": "a" * 64,
            "labels": labels,
        }
    )
    assert len(document.run_id) == 65 and len(document.labels) == 10_001


@pytest.mark.parametrize("bad", ["", None, 5, True])
def test_a_labels_document_still_refuses_an_invalid_run_id(bad: Any) -> None:
    with pytest.raises(ValidationError):
        _LabelsDocument.model_validate(
            {
                "schema": "method-comparison-labels/1",
                "run_id": bad,
                "plan_sha256": "a" * 64,
                "labels": {},
            }
        )


@pytest.mark.parametrize("percentile", [1, 50, 75, 90, 95, 99, 100])
def test_a_spec_accepts_any_percentile_the_report_can_compute(percentile: int) -> None:
    spec = ComparisonSpec.model_validate(_spec_document(target_percentile=percentile))
    assert spec.target_percentile == percentile
    assert nearest_rank([1.0, 2.0, 3.0], percentile) in {1.0, 2.0, 3.0}


@pytest.mark.parametrize("bad", [0, -1, 101, 95.0, "95", True, None])
def test_a_spec_refuses_an_invalid_percentile(bad: Any) -> None:
    with pytest.raises(ValidationError):
        ComparisonSpec.model_validate(_spec_document(target_percentile=bad))


def test_a_spec_without_a_percentile_is_refused() -> None:
    document = _spec_document()
    del document["target_percentile"]
    with pytest.raises(ValidationError):
        ComparisonSpec.model_validate(document)


@given(st.integers(min_value=-1_000, max_value=1_000))
def test_the_spec_percentile_domain_equals_the_nearest_rank_domain(percentile: int) -> None:
    try:
        nearest_rank([1.0], percentile)
        computable = True
    except ValueError:
        computable = False
    try:
        ComparisonSpec.model_validate(_spec_document(target_percentile=percentile))
        accepted = True
    except ValidationError:
        accepted = False
    assert accepted == computable


def test_an_old_spec_still_reads_with_an_unchanged_digest(project_tmp: Path) -> None:
    # Digest recorded on the pre-change module for this exact document (decision 702).
    path = write_spec(project_tmp, [{"run_directory": "runs/e2e/r1"}], target_percentile=50)
    spec, digest = read_spec(ProjectPaths(project_tmp), path)
    assert spec.target_percentile == 50
    assert digest == _OLD_SPEC_DIGEST


_OLD_SPEC_DIGEST = "5762289f1391263ad1237e9c191bb4fe436b5c939ed74fc58c01f375d8b21820"


# --- flux2_private_http: reference counts follow the model-card bound ----------------------


def _sent(index: int) -> dict[str, Any]:
    return {
        "order_index": index,
        "original_file": f"reference-original-{index}.png",
        "sent_file": f"reference-sent-{index}.png",
        "record": {
            "reference_id": f"reference-{index}",
            "original_image_id": f"reference-image-{index}",
            "original_sha256": f"{index:x}" * 64,
            "original_width": 1536,
            "original_height": 1024,
            "original_byte_count": 4096,
            "sent_image_id": f"reference-image-{index}-sent",
            "sent_sha256": f"{index + 8:x}" * 64,
            "sent_width": 1248,
            "sent_height": 832,
            "sent_byte_count": 2048,
            "max_pixels": 1_048_576,
        },
    }


def _case(count: int) -> dict[str, Any]:
    sent = [_sent(index) for index in range(count)]
    return {
        "request_id": "flux-http-reference",
        "source_sha256": "6" * 64,
        "mask_sha256": "7" * 64,
        "reference_sha256s": [item["record"]["sent_sha256"] for item in sent],
        "seed": 3,
        "output_file": "candidate-flux-http-reference.png",
        "provenance_file": "provenance-flux-http-reference.json",
        "image_sha256": "d" * 64,
        "provenance_sha256": "e" * 64,
        "byte_count": 64,
        "width": 64,
        "height": 64,
        "submitted_monotonic": 4.0,
        "completed_monotonic": 5.0,
        "raw_candidate_retained": True,
        "prompt_projection": "flux_reference_compact_v2",
        "prompt_sha256": "8" * 64,
        "prompt_characters": 900,
        "max_pixels_per_reference": 1_048_576,
        "reference_size_policy": "one_size",
        "sent_references": sent,
    }


_REFUSAL = {
    "request_id": "flux-http-reference-cap-probe",
    "status_code": 422,
    "code": "reference_too_large",
    "retryable": False,
    "reference_width": 1040,
    "reference_height": 1040,
    "max_pixels_per_reference": 1_048_576,
    "admission_unchanged": True,
}


def _report(count: int) -> dict[str, Any]:
    return {
        **_report_payload(),
        "exercised_reference_count": count,
        "reference_case": _case(count),
        "reference_cap_refusal": deepcopy(_REFUSAL),
        "scheduler_admitted": 3,
        "scheduler_completed": 3,
    }


def test_the_model_card_bound_is_above_the_old_three_reference_ceiling() -> None:
    assert FLUX2_KLEIN_MAX_REFERENCE_IMAGES > 3


@pytest.mark.parametrize("count", [1, 2, 3])
def test_an_old_report_with_up_to_three_references_still_reads(count: int) -> None:
    report = FluxHttpReport.model_validate(_report(count))
    assert report.exercised_reference_count == count
    assert tuple(item.order_index for item in report.reference_case.sent_references) == tuple(  # type: ignore[union-attr]
        range(count)
    )


def test_an_old_three_reference_report_serialises_to_its_recorded_bytes() -> None:
    # The digest was taken from the pre-change module on the same payload (decision 702).
    report = FluxHttpReport.model_validate(_report(3))
    canonical = json.dumps(report.model_dump(mode="json"), sort_keys=True, separators=(",", ":"))
    assert hashlib.sha256(canonical.encode("utf-8")).hexdigest() == _OLD_THREE_REFERENCE_DIGEST


_OLD_THREE_REFERENCE_DIGEST = "f6d98051150491db61e6613cb7d58174df2cac586443cac6544bb97f47dc7842"


def test_a_report_may_carry_a_fourth_reference() -> None:
    report = FluxHttpReport.model_validate(_report(FLUX2_KLEIN_MAX_REFERENCE_IMAGES))
    assert report.exercised_reference_count == FLUX2_KLEIN_MAX_REFERENCE_IMAGES
    case = report.reference_case
    assert case is not None and len(case.sent_references) == FLUX2_KLEIN_MAX_REFERENCE_IMAGES


def test_a_report_above_the_model_card_bound_is_refused() -> None:
    above = FLUX2_KLEIN_MAX_REFERENCE_IMAGES + 1
    with pytest.raises(ValidationError):
        FluxHttpReport.model_validate(_report(above))
    with pytest.raises(ValidationError):
        HttpReferenceCase.model_validate(_case(above))
    with pytest.raises(ValidationError):
        HttpSentReference.model_validate(_sent(FLUX2_KLEIN_MAX_REFERENCE_IMAGES))


def test_a_sent_reference_file_name_must_follow_its_index() -> None:
    HttpSentReference.model_validate(_sent(3))
    for change in (
        {"original_file": "reference-original-2.png"},
        {"sent_file": "../reference-sent-3.png"},
        {"original_file": ""},
        {"sent_file": 3},
        {"order_index": -1},
        {"order_index": True},
    ):
        with pytest.raises(ValidationError):
            HttpSentReference.model_validate({**_sent(3), **change})


# --- correction_pipeline: result and input lists carry no source count ---------------------


def _max_lengths(model: type[Any], name: str) -> list[int]:
    return [
        item.max_length
        for item in model.model_fields[name].metadata
        if isinstance(item, annotated_types.MaxLen)
    ]


def _adapter(field: FieldInfo) -> TypeAdapter[Any]:
    """A validator for one field's type with the field's own constraints."""

    if not field.metadata:
        return TypeAdapter(field.annotation)
    return TypeAdapter(Annotated[field.annotation, *field.metadata])  # type: ignore[misc]


@pytest.mark.parametrize(
    ("model", "name"),
    [
        (CorrectionPipelineInput, "preservation_goals"),
        (CorrectionPipelineInput, "user_reference_ids"),
        (CorrectionPipelineResult, "edit_rounds"),
        (CorrectionPipelineResult, "multipass"),
        (CorrectionPipelineResult, "multipass_final_verifications"),
        (CorrectionPipelineResult, "multipass_verification_reference_inputs"),
    ],
)
def test_the_field_carries_no_source_count_ceiling(model: type[Any], name: str) -> None:
    assert _max_lengths(model, name) == []


@pytest.mark.parametrize("count", [513, 5_000])
def test_the_pipeline_input_accepts_more_ids_and_goals_than_the_old_512(count: int) -> None:
    for name, values in (
        ("user_reference_ids", tuple(f"user-ref-{index}" for index in range(count))),
        (
            "preservation_goals",
            tuple(
                FrozenPreservationGoal(preservation_id=f"goal-{index}", mandatory=True)
                for index in range(count)
            ),
        ),
    ):
        field = CorrectionPipelineInput.model_fields[name]
        assert len(_adapter(field).validate_python(values)) == count


def test_the_pipeline_input_still_refuses_an_invalid_reference_id() -> None:
    adapter = _adapter(CorrectionPipelineInput.model_fields["user_reference_ids"])
    for bad in (("",), ("a b",), ("x" * 129,), (3,), ("-lead",)):
        with pytest.raises(ValidationError):
            adapter.validate_python(bad)


def test_the_round_count_stays_a_profile_value_not_a_result_ceiling() -> None:
    # The deployment key is ``ge=1`` only; the runtime refuses a request above it, so the
    # result model must not clamp a larger configured value.
    from image_correction.config import ExecutionSettings

    assert not [
        item
        for item in ExecutionSettings.model_fields["max_edit_rounds"].metadata
        if isinstance(item, annotated_types.Le)
    ]


# --- images_edit_endpoint: the model field follows the registry id -------------------------


class _Headers:
    def __init__(self, content_type: str) -> None:
        self._content_type = content_type

    def getlist(self, name: str) -> list[str]:
        return [self._content_type] if name == "content-type" else []


class _Request:
    def __init__(self, fields: dict[str, str]) -> None:
        boundary = "g02boundary"
        parts = [
            f'--{boundary}\r\nContent-Disposition: form-data; name="{name}"\r\n\r\n{value}\r\n'
            for name, value in fields.items()
        ]
        parts.append(
            f'--{boundary}\r\nContent-Disposition: form-data; name="image"; filename="a.png"\r\n'
            "Content-Type: image/png\r\n\r\nPNGDATA\r\n"
        )
        parts.append(f"--{boundary}--\r\n")
        self._body = "".join(parts).encode()
        self.headers = _Headers(f"multipart/form-data; boundary={boundary}")

    async def stream(self) -> AsyncIterator[bytes]:
        yield self._body


_LIMITS = ImagesEditLimits(max_image_bytes=1_000, max_request_body_bytes=100_000, max_images=2)


def _upload(fields: dict[str, str]) -> dict[str, str]:
    return asyncio.run(read_images_edit_upload(_Request(fields), _LIMITS)).fields  # type: ignore[arg-type]


def _refused_code(fields: dict[str, str]) -> tuple[str, int]:
    with pytest.raises(ImagesEditInputError) as caught:
        _upload(fields)
    return caught.value.code, caught.value.status


def test_the_wire_model_field_admits_the_longest_registry_id() -> None:
    width = TypeAdapter(RegistryId).json_schema()["maxLength"]
    assert width > 64
    assert _upload({"model": "m" * width})["model"] == "m" * width
    assert _upload({"model": "m" * 64})["model"] == "m" * 64
    assert _refused_code({"model": "m" * (width + 1)}) == ("part_too_large", 413)


@pytest.mark.parametrize("name", ["size", "seed", "strength", "n", "response_format"])
def test_the_other_short_fields_keep_their_parser_bound(name: str) -> None:
    assert _upload({name: "9" * 64})[name] == "9" * 64
    assert _refused_code({name: "9" * 65}) == ("part_too_large", 413)
