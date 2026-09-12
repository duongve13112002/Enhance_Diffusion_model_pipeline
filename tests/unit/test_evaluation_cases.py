"""Adversarial tests for the metadata-only and strict-live C01-C14 manifest."""

from __future__ import annotations

import hashlib
from copy import deepcopy
from io import BytesIO
from pathlib import Path

import pytest
import yaml
from PIL import Image
from pydantic import ValidationError

from image_correction.evaluation_cases import (
    EXPECTED_CASE_IDS,
    EvaluationSuite,
    ExpectedRoute,
    build_audit_invocation,
    build_correction_request,
    load_evaluation_suite,
)
from image_correction.paths import ProjectPathError


def production_suite(project_root: Path) -> EvaluationSuite:
    return load_evaluation_suite(project_root)


def write_manifest(project_tmp: Path, payload: object) -> Path:
    path = project_tmp / "evaluation.yaml"
    path.write_text(yaml.safe_dump(payload, sort_keys=False, allow_unicode=True), encoding="utf-8")
    return path


def suite_payload(project_root: Path) -> dict[str, object]:
    return production_suite(project_root).model_dump(mode="json")


def write_strict_fixture_suite(
    project_root: Path,
    project_tmp: Path,
) -> tuple[dict[str, object], Path, str]:
    payload = suite_payload(project_root)
    encoded = BytesIO()
    Image.new("RGB", (2, 3), color=(23, 45, 67)).save(encoded, format="PNG")
    image_bytes = encoded.getvalue()
    digest = hashlib.sha256(image_bytes).hexdigest()
    cases = payload["cases"]
    assert isinstance(cases, list)
    for case in cases:
        assert isinstance(case, dict)
        source = case["source"]
        references = case["references"]
        assert isinstance(source, dict) and isinstance(references, list)
        assets = [source]
        for reference in references:
            assert isinstance(reference, dict)
            asset = reference["asset"]
            assert isinstance(asset, dict)
            assets.append(asset)
        for asset in assets:
            asset_id = str(asset["asset_id"])
            relative = f"outputs/sprint4/fixtures/{asset_id}.png"
            asset.update(
                {
                    "path": relative,
                    "sha256": digest,
                    "width": 2,
                    "height": 3,
                    "media_type": "image/png",
                }
            )
            destination = project_tmp / relative
            destination.parent.mkdir(parents=True, exist_ok=True)
            destination.write_bytes(image_bytes)
    return payload, write_manifest(project_tmp, payload), digest


def test_manifest_contains_exact_ordered_c01_c14_and_all_prompt_formats(
    project_root: Path,
) -> None:
    suite = production_suite(project_root)

    assert tuple(item.case_id for item in suite.cases) == EXPECTED_CASE_IDS
    assert {item.prompt.declared_format.value for item in suite.cases} == {
        "natural_language",
        "tags",
        "json",
        "xml",
    }
    assert sum(item.providers.max_gemini_calls for item in suite.cases) == 6
    assert suite.planner_boundary.primary == "qwen_live"
    assert suite.planner_boundary.max_schema_repair_calls == 1
    assert suite.planner_boundary.fallback == "luna_agent_simulation"
    assert not suite.planner_boundary.fallback_is_runtime_service


def test_original_prompt_and_structured_format_bytes_are_preserved_exactly(
    project_root: Path,
) -> None:
    suite = production_suite(project_root)

    assert suite.case("C02").prompt.original_prompt == (
        "lakeside_house, two_story, balcony, mountains, lake"
    )
    assert suite.case("C03").prompt.original_prompt == (
        '{"scene":"mountain lake","requirement":"mountains reflected clearly in the lake"}'
    )
    assert suite.case("C04").prompt.original_prompt == (
        "<request><subjects>children</subjects><action>playing together</action></request>"
    )
    assert suite.case("C05").prompt.enhanced_prompt == (
        "A lively yard scene with exactly three distinct children interacting through play."
    )


def test_metadata_only_load_does_not_require_ignored_image_files(
    project_root: Path,
    project_tmp: Path,
) -> None:
    payload = suite_payload(project_root)
    payload["cases"][6]["source"]["path"] = (  # type: ignore[index]
        "outputs/sprint4/fixtures/not-present-in-ci.png"
    )
    manifest = write_manifest(project_tmp, payload)

    loaded = load_evaluation_suite(project_root, manifest, strict_live=False)
    assert loaded.case("C07").source.path.endswith("not-present-in-ci.png")
    with pytest.raises(ValueError, match="fixture is missing"):
        load_evaluation_suite(project_root, manifest, strict_live=True)


def test_strict_live_load_verifies_all_actual_hashes_and_headers(
    project_root: Path,
    project_tmp: Path,
) -> None:
    _, manifest, digest = write_strict_fixture_suite(project_root, project_tmp)
    suite = load_evaluation_suite(project_tmp, manifest, strict_live=True)

    assert suite.case("C01").source.sha256 == digest
    assert (suite.case("C01").source.width, suite.case("C01").source.height) == (2, 3)


@pytest.mark.parametrize("mutation", ["hash", "width", "media_type"])
def test_strict_live_rejects_hash_and_header_metadata_mismatch(
    project_root: Path,
    project_tmp: Path,
    mutation: str,
) -> None:
    payload, _, _ = write_strict_fixture_suite(project_root, project_tmp)
    source = payload["cases"][6]["source"]  # type: ignore[index]
    if mutation == "hash":
        source["sha256"] = "f" * 64
    elif mutation == "width":
        source["width"] = 1535
    else:
        source["media_type"] = "image/jpeg"
    manifest = write_manifest(project_tmp, payload)

    with pytest.raises(ValueError, match=r"digest|dimensions|media type"):
        load_evaluation_suite(project_tmp, manifest, strict_live=True)


@pytest.mark.parametrize("mode", ["missing", "duplicate", "out_of_order"])
def test_missing_duplicate_or_out_of_order_case_ids_are_rejected(
    project_root: Path,
    project_tmp: Path,
    mode: str,
) -> None:
    payload = suite_payload(project_root)
    cases = payload["cases"]  # type: ignore[assignment]
    if mode == "missing":
        cases.pop()  # type: ignore[union-attr]
    elif mode == "duplicate":
        cases[-1]["case_id"] = "C13"  # type: ignore[index]
    else:
        cases[0], cases[1] = cases[1], cases[0]  # type: ignore[index]
    manifest = write_manifest(project_tmp, payload)

    with pytest.raises(ValidationError, match=r"14 items|ordered unique"):
        load_evaluation_suite(project_root, manifest)


@pytest.mark.parametrize(
    "injected",
    [
        "../outside.png",
        "C:/outside.png",
        "outputs/sprint4/fixtures/../../outside.png",
        "https://example.invalid/source.png",
    ],
)
def test_fixture_path_injection_is_rejected(
    project_root: Path,
    project_tmp: Path,
    injected: str,
) -> None:
    payload = suite_payload(project_root)
    payload["cases"][0]["source"]["path"] = injected  # type: ignore[index]
    manifest = write_manifest(project_tmp, payload)

    with pytest.raises(ValidationError, match="fixture path"):
        load_evaluation_suite(project_root, manifest)


def test_manifest_itself_must_remain_inside_the_project(project_root: Path) -> None:
    outside = project_root.parent / "outside-evaluation.yaml"
    with pytest.raises(ProjectPathError, match="inside the project root"):
        load_evaluation_suite(project_root, outside)


def test_route_provider_policy_and_gemini_budget_contradictions_fail_closed(
    project_root: Path,
    project_tmp: Path,
) -> None:
    base = suite_payload(project_root)

    route = deepcopy(base)
    route["cases"][0]["providers"]["local_editor"] = False  # type: ignore[index]
    with pytest.raises(ValidationError, match="local editor eligibility"):
        load_evaluation_suite(project_root, write_manifest(project_tmp, route))

    cloud = deepcopy(base)
    cloud["cases"][2]["policy"]["allow_cloud"] = False  # type: ignore[index]
    with pytest.raises(ValidationError, match="cloud policy"):
        load_evaluation_suite(project_root, write_manifest(project_tmp, cloud))

    budget = deepcopy(base)
    budget["cases"][2]["providers"]["max_gemini_calls"] = 3  # type: ignore[index]
    with pytest.raises(ValidationError, match="call ceiling"):
        load_evaluation_suite(project_root, write_manifest(project_tmp, budget))

    local_reference = deepcopy(base)
    local_reference["cases"][0]["references"][0]["send_to_editor"] = True  # type: ignore[index]
    with pytest.raises(ValidationError, match="SDXL route"):
        load_evaluation_suite(
            project_root,
            write_manifest(project_tmp, local_reference),
        )


def test_requirement_spans_references_and_unknown_fields_are_validated(
    project_root: Path,
    project_tmp: Path,
) -> None:
    span = suite_payload(project_root)
    requirements = span["cases"][0]["requirements"]  # type: ignore[index]
    requirements[0]["source_span"] = "invented translation"
    with pytest.raises(ValidationError, match="source spans"):
        load_evaluation_suite(project_root, write_manifest(project_tmp, span))

    reference = suite_payload(project_root)
    reference["cases"][0]["references"][0]["requirement_ids"] = ["unknown"]  # type: ignore[index]
    with pytest.raises(ValidationError, match="unknown requirement"):
        load_evaluation_suite(project_root, write_manifest(project_tmp, reference))

    extra = suite_payload(project_root)
    source = extra["cases"][0]["source"]  # type: ignore[index]
    source["url"] = "https://example.invalid/private.png"
    with pytest.raises(ValidationError, match="Extra inputs"):
        load_evaluation_suite(project_root, write_manifest(project_tmp, extra))


def test_c11_c13_and_c14_fail_safe_invariants_are_mandatory(project_root: Path) -> None:
    suite = production_suite(project_root)
    c11 = suite.case("C11")
    c13 = suite.case("C13")
    c14 = suite.case("C14")

    assert c11.expected_route is ExpectedRoute.REVIEW
    assert c11.selection is not None and c11.selection.evidence_required
    assert c11.selection.evidence_id is None
    assert c13.references[0].rejection_reason == "wrong_version"
    assert not c13.references[0].send_to_editor
    assert c14.requirements[0].expected_status.value == "unverifiable"
    assert c14.requirements[0].expected_observation.value == "too_small"


def test_request_and_audit_helpers_preserve_source_reference_order_without_plans(
    project_root: Path,
) -> None:
    suite = production_suite(project_root)
    case = suite.case("C13")
    request = build_correction_request(case)
    invocation = build_audit_invocation(project_root, case)

    assert request.original_prompt is case.prompt.original_prompt
    assert request.explicit_reference_ids == ("asset-cap-wrong-version",)
    assert [item.manifest.label for item in invocation.images] == [
        "SOURCE",
        "REFERENCE:asset-cap-wrong-version",
    ]
    assert invocation.validation_context().reference_ids == frozenset({"asset-cap-wrong-version"})
    assert not hasattr(invocation, "plan")


def test_shared_asset_id_cannot_change_hash_or_geometry(
    project_root: Path,
    project_tmp: Path,
) -> None:
    payload = suite_payload(project_root)
    payload["cases"][7]["references"][0]["asset"]["sha256"] = "f" * 64  # type: ignore[index]
    manifest = write_manifest(project_tmp, payload)

    with pytest.raises(ValueError, match="immutable metadata"):
        load_evaluation_suite(project_root, manifest)


def test_shared_fixture_path_and_cross_case_requirement_ids_are_stable(
    project_root: Path,
    project_tmp: Path,
) -> None:
    path_alias = suite_payload(project_root)
    path_alias["cases"][7]["references"][0]["asset"]["asset_id"] = "alias-id"  # type: ignore[index]
    with pytest.raises(ValueError, match="immutable asset identity"):
        load_evaluation_suite(project_root, write_manifest(project_tmp, path_alias))

    duplicate_requirement = suite_payload(project_root)
    requirements = duplicate_requirement["cases"][1]["requirements"]  # type: ignore[index]
    requirements[0]["requirement_id"] = "c01-q1"
    with pytest.raises(ValidationError, match="unique across cases"):
        load_evaluation_suite(
            project_root,
            write_manifest(project_tmp, duplicate_requirement),
        )
