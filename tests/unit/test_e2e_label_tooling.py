"""Unit and acceptance tests for R3-E2E label page tooling.

Tests all acceptance criteria from Spec Section 7, path containment, and invalid
enum refusal using tiny synthetic fixtures in tmp_path (offline, no network).

Primary sources:
  - .tmp/pm-input/E2E_LABEL_PAGE_SPEC.md (section 7)
  - .tmp/pm-input/QUALITY_ACCEPTANCE_PROTOCOL.md (sections 1-3)
  - .tmp/pm-input/E2E_PROMPTS.json
"""

import csv
import importlib.util
import json
import math
import re
import sys
from pathlib import Path
from typing import Any

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st
from PIL import Image, PngImagePlugin

from tests.support.c56_policy_fixtures import metric_targets
from tests.support.tracked_configs import copy_tracked_tree

# Dynamically load script modules from path via importlib.util without modifying sys.path
_SCRIPTS_DIR = Path(__file__).resolve().parents[2] / "scripts" / "r3_e2e"
_GEN_SCRIPT_PATH = _SCRIPTS_DIR / "generate_label_page.py"
_UNBLIND_SCRIPT_PATH = _SCRIPTS_DIR / "unblind_e2e_results.py"


def _load_module_by_path(module_name: str, file_path: Path) -> Any:
    """Load a module dynamically from an absolute file path."""
    spec = importlib.util.spec_from_file_location(module_name, file_path)
    if spec is None or spec.loader is None:
        raise ImportError(f"Cannot load spec for module '{module_name}' from {file_path}")
    mod = importlib.util.module_from_spec(spec)
    sys.modules[module_name] = mod
    spec.loader.exec_module(mod)
    return mod


_gen_mod = _load_module_by_path("scripts.r3_e2e.generate_label_page", _GEN_SCRIPT_PATH)
_unblind_mod = _load_module_by_path("scripts.r3_e2e.unblind_e2e_results", _UNBLIND_SCRIPT_PATH)

PathContainmentError = _gen_mod.PathContainmentError
generate_label_page = _gen_mod.generate_label_page
sanitize_and_copy_png = _gen_mod.sanitize_and_copy_png
validate_path_containment = _gen_mod.validate_path_containment

IncompleteEvaluationError = _unblind_mod.IncompleteEvaluationError
InvalidEnumError = _unblind_mod.InvalidEnumError
ValidationError = _unblind_mod.ValidationError
clopper_pearson_lower_bound = _unblind_mod.clopper_pearson_lower_bound
compute_protocol_metrics = _unblind_mod.compute_protocol_metrics
unblind_and_evaluate = _unblind_mod.unblind_and_evaluate


def _create_synthetic_environment(tmp_path: Path) -> dict[str, Any]:
    """Helper to build a complete 50-case synthetic dataset with tiny images."""
    root_dir = tmp_path / "workspace"
    root_dir.mkdir(parents=True, exist_ok=True)

    images_dir = root_dir / "test_images"
    images_dir.mkdir(parents=True, exist_ok=True)

    # Create tiny synthetic images
    gen_img_path = images_dir / "raw_generation.png"
    corr_img_path = images_dir / "corrected_pipeline.png"
    ref_img_path = images_dir / "ref_concept.png"

    # Save images with metadata chunks to test sanitization
    meta = PngImagePlugin.PngInfo()
    meta.add_text("SensitiveModelInfo", "Qwen-Secret-Route-42")
    img_a = Image.new("RGB", (16, 16), color=(255, 0, 0))
    img_a.save(gen_img_path, "PNG", pnginfo=meta)

    img_b = Image.new("RGB", (16, 16), color=(0, 255, 0))
    img_b.save(corr_img_path, "PNG")

    img_ref = Image.new("RGB", (16, 16), color=(0, 0, 255))
    img_ref.save(ref_img_path, "PNG")

    # Build 50 synthetic manifest cases
    manifest_cases = []
    prompts_cases = []
    for i in range(1, 51):
        case_id = f"e2e-{i:03d}"
        is_ref = 41 <= i <= 50
        scope = "global" if i in (10, 22, 25, 38, 39, 40, 47) else "local"
        reqs = [
            f"Atomic requirement 1 for {case_id}",
            f"Atomic requirement 2 for {case_id}",
            f"Atomic requirement 3 for {case_id}",
        ]

        ref_list = []
        if is_ref:
            ref_list.append(
                {
                    "path": str(ref_img_path.relative_to(root_dir)),
                }
            )

        # Manifest item (includes sensitive fields that must be blinded)
        manifest_cases.append(
            {
                "case_id": case_id,
                "original_prompt": f"Test prompt description for {case_id}",
                "checkable_requirements": reqs,
                "edit_scope": scope,
                "generation_image_path": str(gen_img_path.relative_to(root_dir)),
                "corrected_image_path": str(corr_img_path.relative_to(root_dir)),
                "reference_images": ref_list,
                "needs_reference": is_ref,
                "hidden_arm_identity": {
                    "route_id": f"route_inpaint_flux_{i:03d}",
                    "generator_model": "Qwen-Image-2.1-7B",
                    "editor_model": "FLUX.2-Fill-Control",
                    "hashes": {
                        "sha256_raw": f"hash_gen_{case_id}_abcdef123456",
                        "sha256_corr": f"hash_corr_{case_id}_fedcba654321",
                    },
                },
            }
        )

        # Ground truth prompt item
        prompts_cases.append(
            {
                "id": case_id,
                "prompt": f"Test prompt description for {case_id}",
                "checkable_requirements": reqs,
                "needs_reference": is_ref,
                "classes": [],
                "reference_queries": ["synthetic concept"] if is_ref else [],
                "preferred_edit_scope": scope,
            }
        )

    manifest_file = root_dir / "manifest.json"
    with open(manifest_file, "w", encoding="utf-8") as f:
        json.dump(manifest_cases, f, indent=2)

    prompts_file = root_dir / "E2E_PROMPTS.json"
    with open(prompts_file, "w", encoding="utf-8") as f:
        json.dump(prompts_cases, f, indent=2)

    return {
        "root_dir": root_dir,
        "manifest_file": manifest_file,
        "prompts_file": prompts_file,
        "manifest_cases": manifest_cases,
        "prompts_cases": prompts_cases,
        "gen_img_path": gen_img_path,
        "corr_img_path": corr_img_path,
    }


# ==============================================================================
# Spec Section 7 Acceptance Tests
# ==============================================================================


def test_generator_blinding_integrity(tmp_path: Path) -> None:
    """Acceptance test 1: Generated HTML contains zero strings matching model

    names, routes, paths, or hashes.
    """
    env = _create_synthetic_environment(tmp_path)
    output_dir = env["root_dir"] / "label_page"
    seed = 20261008

    html_path, key_path = generate_label_page(
        manifest_path=env["manifest_file"],
        seed=seed,
        output_dir=output_dir,
        key_dir=output_dir.parent / (output_dir.name + "_keys"),
        page_version="1.0.0",
        root_dir=env["root_dir"],
    )

    html_content = html_path.read_text(encoding="utf-8")

    # Assert no sensitive model names
    assert "qwen" not in html_content.lower()
    assert "flux" not in html_content.lower()

    # Assert no route IDs
    assert "route_inpaint" not in html_content
    assert "route_flux" not in html_content

    # Assert no raw source image paths or directory names
    assert "test_images" not in html_content
    assert "raw_generation.png" not in html_content
    assert "corrected_pipeline.png" not in html_content

    # Assert no hash signatures
    assert "abcdef123456" not in html_content
    assert "fedcba654321" not in html_content

    # Blinding key MUST preserve them
    key_content = key_path.read_text(encoding="utf-8")
    assert "Qwen-Image-2.1-7B" in key_content
    assert "FLUX.2-Fill-Control" in key_content
    assert "route_inpaint_flux_001" in key_content


def test_generator_deterministic_seed(tmp_path: Path) -> None:
    """Acceptance test 2: Identical seed yields identical HTML markup, case order,

    and A/B coin-flips.
    """
    env = _create_synthetic_environment(tmp_path)
    seed = 998877

    out1 = env["root_dir"] / "run1"
    out2 = env["root_dir"] / "run2"

    html1, key1 = generate_label_page(
        manifest_path=env["manifest_file"],
        seed=seed,
        output_dir=out1,
        key_dir=out1.parent / (out1.name + "_keys"),
        page_version="1.0.0",
        root_dir=env["root_dir"],
    )

    html2, key2 = generate_label_page(
        manifest_path=env["manifest_file"],
        seed=seed,
        output_dir=out2,
        key_dir=out2.parent / (out2.name + "_keys"),
        page_version="1.0.0",
        root_dir=env["root_dir"],
    )

    # Identical HTML markup
    assert html1.read_text(encoding="utf-8") == html2.read_text(encoding="utf-8")

    # Identical case order and A/B coin-flips in key
    data1 = json.loads(key1.read_text(encoding="utf-8"))
    data2 = json.loads(key2.read_text(encoding="utf-8"))

    assert data1["case_order"] == data2["case_order"]
    assert data1["ab_assignment"] == data2["ab_assignment"]


def test_generator_offline_assets(tmp_path: Path) -> None:
    """Acceptance test 3: Regex verifies HTML contains no http://, https://,

    Google Fonts, or external scripts.
    """
    env = _create_synthetic_environment(tmp_path)
    output_dir = env["root_dir"] / "label_page_offline"

    html_path, _ = generate_label_page(
        manifest_path=env["manifest_file"],
        seed=12345,
        output_dir=output_dir,
        key_dir=output_dir.parent / (output_dir.name + "_keys"),
        page_version="1.0.0",
        root_dir=env["root_dir"],
    )

    content = html_path.read_text(encoding="utf-8")

    # Offline inspection assertions
    assert "http://" not in content
    assert "https://" not in content
    assert "googleapis.com" not in content
    assert "gstatic.com" not in content

    # Assert no remote script or link tags
    remote_script_pattern = re.compile(r'<script[^>]+src=["\'](http|https|\/\/)', re.IGNORECASE)
    remote_link_pattern = re.compile(r'<link[^>]+href=["\'](http|https|\/\/)', re.IGNORECASE)
    assert not remote_script_pattern.search(content)
    assert not remote_link_pattern.search(content)


def test_generator_reference_cases(tmp_path: Path) -> None:
    """Acceptance test 4: Exactly cases e2e-041..050 contain reference drawers with

    local image paths without credit metadata.
    """
    env = _create_synthetic_environment(tmp_path)
    output_dir = env["root_dir"] / "label_page_refs"

    html_path, _ = generate_label_page(
        manifest_path=env["manifest_file"],
        seed=42,
        output_dir=output_dir,
        key_dir=output_dir.parent / (output_dir.name + "_keys"),
        page_version="1.0.0",
        root_dir=env["root_dir"],
    )

    content = html_path.read_text(encoding="utf-8")

    # Extract embedded JSON data
    match = re.search(
        r'<script id="evaluation-data" type="application/json">\s*(\{.*?\})\s*<\/script>',
        content,
        re.DOTALL,
    )
    if not match:
        # Array format check
        match = re.search(
            r'<script id="evaluation-data" type="application/json">\s*(\[.*?\])\s*<\/script>',
            content,
            re.DOTALL,
        )

    assert match is not None, "Evaluation data JSON block not found in HTML"
    cases_in_html = json.loads(match.group(1))

    ref_cases_found = set()
    for c in cases_in_html:
        if c.get("needs_reference") and len(c.get("references", [])) > 0:
            ref_cases_found.add(c["case_id"])
            # The page exposes only the local image reference.
            for r in c["references"]:
                assert set(r) == {"path"}

    key = json.loads(
        (output_dir.parent / (output_dir.name + "_keys") / "blinding_key.json").read_text(
            encoding="utf-8"
        )
    )
    expected_refs = {key["blind_ids"][f"e2e-{i:03d}"] for i in range(41, 51)}
    assert ref_cases_found == expected_refs, f"Expected {expected_refs}, got {ref_cases_found}"


def test_unblind_seed_mismatch_fails(tmp_path: Path) -> None:
    """Acceptance test 5: Raises ValidationError when rater export seed differs

    from blinding_key.json.
    """
    env = _create_synthetic_environment(tmp_path)
    output_dir = env["root_dir"] / "label_page"
    seed = 20261008

    _, key_path = generate_label_page(
        manifest_path=env["manifest_file"],
        seed=seed,
        output_dir=output_dir,
        key_dir=output_dir.parent / (output_dir.name + "_keys"),
        page_version="1.0.0",
        root_dir=env["root_dir"],
    )

    # Fabricate export with wrong seed
    bad_export = {
        "page_version": "1.0.0",
        "seed": 99999999,  # Mismatch!
        "timestamp": "2026-10-08T12:00:00Z",
        "rater_id": "test_user",
        "responses": [],
    }
    bad_export_file = env["root_dir"] / "bad_export.json"
    bad_export_file.write_text(json.dumps(bad_export), encoding="utf-8")

    with pytest.raises(ValidationError, match="Seed mismatch"):
        unblind_and_evaluate(
            ratings_path=bad_export_file,
            blinding_key_path=key_path,
            prompts_path=env["prompts_file"],
            root_dir=env["root_dir"],
            confidence_alpha=0.05,
            metric_targets=metric_targets(),
        )


def test_unblind_missing_case_fails(tmp_path: Path) -> None:
    """Acceptance test 6: Raises IncompleteEvaluationError when rater export

    contains < 50 completed cases.
    """
    env = _create_synthetic_environment(tmp_path)
    output_dir = env["root_dir"] / "label_page"
    seed = 20261008

    _, key_path = generate_label_page(
        manifest_path=env["manifest_file"],
        seed=seed,
        output_dir=output_dir,
        key_dir=output_dir.parent / (output_dir.name + "_keys"),
        page_version="1.0.0",
        root_dir=env["root_dir"],
    )

    # Provide only 49 cases
    partial_responses = []
    for i in range(1, 50):  # 1 to 49
        cid = f"e2e-{i:03d}"
        partial_responses.append(
            {
                "case_id": cid,
                "ratings_a": {
                    "requirements": ["satisfied", "satisfied", "satisfied"],
                    "artefact": "none",
                    "usable": "usable",
                },
                "ratings_b": {
                    "requirements": ["satisfied", "satisfied", "satisfied"],
                    "artefact": "none",
                    "usable": "usable",
                },
                "exterior_preservation": (
                    "not_applicable"
                    if env["prompts_cases"][i - 1]["preferred_edit_scope"] == "global"
                    else "preserved"
                ),
                "notes": "",
            }
        )

    partial_export = {
        "page_version": "1.0.0",
        "seed": seed,
        "timestamp": "2026-10-08T12:00:00Z",
        "rater_id": "test_user",
        "responses": partial_responses,
    }
    partial_export_file = env["root_dir"] / "partial_export.json"
    partial_export_file.write_text(json.dumps(partial_export), encoding="utf-8")

    with pytest.raises(
        IncompleteEvaluationError,
        match="Expected 50 answered cases, but found 49",
    ):
        unblind_and_evaluate(
            ratings_path=partial_export_file,
            blinding_key_path=key_path,
            prompts_path=env["prompts_file"],
            root_dir=env["root_dir"],
            confidence_alpha=0.05,
            metric_targets=metric_targets(),
        )


def test_unblind_metric_calculation(tmp_path: Path) -> None:
    """Acceptance test 7: Synthetic ground-truth fixtures produce exact

    Clopper-Pearson bounds matching Protocol Section 3.
    """
    # 1. Expected values come from an independent mpmath regularized incomplete-beta root
    # (mpmath.betainc, bisection), not from the protocol draft table, whose rounded
    # bounds were wrong for several rows (PM check, 2026-10-08).
    # Row 1: Gen Usable Rate (N=50, target 70.0% -> k=35): bound >= 57.6%
    cp_gen_usable = clopper_pearson_lower_bound(35, 50, alpha=0.05)
    assert math.isclose(cp_gen_usable, 0.576267, abs_tol=1e-4)

    # Row 2: Gen Requirement Satisfaction (n=160, target 85.0% -> k=136): bound >= 79.56%
    cp_req_sat = clopper_pearson_lower_bound(136, 160, alpha=0.05)
    assert math.isclose(cp_req_sat, 0.795582, abs_tol=1e-4)

    # Row 3: Correction Defect Repair (n=25, target 70.0% -> k=17.5): bound >= 51.69%
    cp_repair = clopper_pearson_lower_bound(17.5, 25, alpha=0.05)
    assert math.isclose(cp_repair, 0.516926, abs_tol=1e-4)

    # Row 4: Exterior Preservation (n=25, target 85.0% -> k=21.25): bound >= 68.21%
    cp_pres = clopper_pearson_lower_bound(21.25, 25, alpha=0.05)
    assert math.isclose(cp_pres, 0.682147, abs_tol=1e-4)

    # Row 5: Validated No-Op Accuracy (n=25, target 90.0% -> k=22.5): bound >= 74.32%
    cp_noop = clopper_pearson_lower_bound(22.5, 25, alpha=0.05)
    assert math.isclose(cp_noop, 0.743205, abs_tol=1e-4)

    # Row 6: End-to-End Usable Rate (N=50, target 80.0% -> k=40): bound >= 68.44%
    cp_e2e_usable = clopper_pearson_lower_bound(40, 50, alpha=0.05)
    assert math.isclose(cp_e2e_usable, 0.684404, abs_tol=1e-4)

    # Zero failures special case: k=50, n=50 -> 0.05^(1/50) = 94.2%
    cp_zero_failures = clopper_pearson_lower_bound(50, 50, alpha=0.05)
    assert math.isclose(cp_zero_failures, 0.05 ** (1.0 / 50.0), rel_tol=1e-7)
    assert math.isclose(cp_zero_failures, 0.9419, abs_tol=0.001)

    # 2. End-to-end fixture execution
    env = _create_synthetic_environment(tmp_path)
    output_dir = env["root_dir"] / "label_page"
    seed = 20261008

    _, key_path = generate_label_page(
        manifest_path=env["manifest_file"],
        seed=seed,
        output_dir=output_dir,
        key_dir=output_dir.parent / (output_dir.name + "_keys"),
        page_version="1.0.0",
        root_dir=env["root_dir"],
    )

    with open(key_path, encoding="utf-8") as f:
        key_data = json.load(f)

    # Fabricate 50 completed responses where exactly 40/50 are usable in final plane
    full_responses = []
    for i in range(1, 51):
        cid = f"e2e-{i:03d}"
        assign = key_data["ab_assignment"][cid]
        # Make exactly 40 cases usable on final correction plane
        is_corr_usable = "usable" if i <= 40 else "unusable"

        if assign["A"] == "generation":
            ra = {
                "requirements": ["satisfied", "satisfied", "satisfied"],
                "artefact": "none",
                "usable": "usable",
            }
            rb = {
                "requirements": ["satisfied", "satisfied", "satisfied"],
                "artefact": "none",
                "usable": is_corr_usable,
            }
        else:
            rb = {
                "requirements": ["satisfied", "satisfied", "satisfied"],
                "artefact": "none",
                "usable": "usable",
            }
            ra = {
                "requirements": ["satisfied", "satisfied", "satisfied"],
                "artefact": "none",
                "usable": is_corr_usable,
            }

        full_responses.append(
            {
                "case_id": cid,
                "ratings_a": ra,
                "ratings_b": rb,
                "exterior_preservation": (
                    "not_applicable"
                    if env["prompts_cases"][i - 1]["preferred_edit_scope"] == "global"
                    else "preserved"
                ),
                "notes": "",
            }
        )

    export_payload = {
        "page_version": "1.0.0",
        "seed": seed,
        "timestamp": "2026-10-08T12:00:00Z",
        "rater_id": "test_user",
        "display_digest": key_data["display_evidence"]["digest"],
        "responses": full_responses,
    }
    export_file = env["root_dir"] / "full_export.json"
    export_file.write_text(json.dumps(export_payload), encoding="utf-8")

    out_json = env["root_dir"] / "unblinded_out.json"
    out_rep = env["root_dir"] / "unblinded_rep.md"

    unblinded_data, report_md = unblind_and_evaluate(
        ratings_path=export_file,
        blinding_key_path=key_path,
        prompts_path=env["prompts_file"],
        output_json_path=out_json,
        output_report_path=out_rep,
        root_dir=env["root_dir"],
        confidence_alpha=0.05,
        metric_targets=metric_targets(),
    )

    metrics = unblinded_data["metrics"]
    assert metrics["r_usable_e2e"]["k"] == 40
    assert metrics["r_usable_e2e"]["n"] == 50
    assert math.isclose(metrics["r_usable_e2e"]["observed_rate"], 0.80, abs_tol=1e-5)
    assert math.isclose(metrics["r_usable_e2e"]["cp_lower_bound"], 0.684404, abs_tol=1e-4)
    assert metrics["r_usable_e2e"]["passed"] is True
    assert "End-to-End Usable Rate" in report_md


# ==============================================================================
# Path Containment & Invalid Enum Tests
# ==============================================================================


def test_path_containment_violation_fails(tmp_path: Path) -> None:
    """Test that specifying paths escaping configured root raises PathContainmentError."""
    jail_root = tmp_path / "jail"
    jail_root.mkdir()
    outside_dir = tmp_path / "outside"
    outside_dir.mkdir()

    outside_file = outside_dir / "secret.json"
    outside_file.write_text("{}", encoding="utf-8")

    with pytest.raises(PathContainmentError):
        validate_path_containment(outside_file, jail_root)

    with pytest.raises(PathContainmentError):
        generate_label_page(
            manifest_path=outside_file,
            seed=1,
            output_dir=jail_root / "out",
            key_dir=jail_root / "keys",
            root_dir=jail_root,
        )


def test_unblind_invalid_enum_fails(tmp_path: Path) -> None:
    """Test that unrecognized enum literals in ratings raise InvalidEnumError."""
    env = _create_synthetic_environment(tmp_path)
    output_dir = env["root_dir"] / "label_page"
    seed = 20261008

    _, key_path = generate_label_page(
        manifest_path=env["manifest_file"],
        seed=seed,
        output_dir=output_dir,
        key_dir=output_dir.parent / (output_dir.name + "_keys"),
        page_version="1.0.0",
        root_dir=env["root_dir"],
    )

    bad_responses = []
    for i in range(1, 51):
        cid = f"e2e-{i:03d}"
        bad_responses.append(
            {
                "case_id": cid,
                "ratings_a": {
                    # Invalid requirement fidelity enum: "somewhat"
                    "requirements": [
                        "somewhat" if i == 1 else "satisfied",
                        "satisfied",
                        "satisfied",
                    ],
                    "artefact": "none",
                    "usable": "usable",
                },
                "ratings_b": {
                    "requirements": ["satisfied", "satisfied", "satisfied"],
                    "artefact": "none",
                    "usable": "usable",
                },
                "exterior_preservation": (
                    "not_applicable"
                    if env["prompts_cases"][i - 1]["preferred_edit_scope"] == "global"
                    else "preserved"
                ),
                "notes": "",
            }
        )

    bad_enum_export = {
        "page_version": "1.0.0",
        "seed": seed,
        "timestamp": "2026-10-08T12:00:00Z",
        "rater_id": "test_user",
        "responses": bad_responses,
    }
    bad_enum_file = env["root_dir"] / "bad_enum.json"
    bad_enum_file.write_text(json.dumps(bad_enum_export), encoding="utf-8")

    with pytest.raises(InvalidEnumError, match="Invalid requirement fidelity 'somewhat'"):
        unblind_and_evaluate(
            ratings_path=bad_enum_file,
            blinding_key_path=key_path,
            prompts_path=env["prompts_file"],
            root_dir=env["root_dir"],
            confidence_alpha=0.05,
            metric_targets=metric_targets(),
        )


def test_unblind_csv_export_format(tmp_path: Path) -> None:
    """Test that CSV export format is correctly parsed and unblinded."""
    env = _create_synthetic_environment(tmp_path)
    output_dir = env["root_dir"] / "label_page"
    seed = 20261008

    _, key_path = generate_label_page(
        manifest_path=env["manifest_file"],
        seed=seed,
        output_dir=output_dir,
        key_dir=output_dir.parent / (output_dir.name + "_keys"),
        page_version="1.0.0",
        root_dir=env["root_dir"],
    )

    # Build CSV export matching Section 4 schema
    csv_rows = [
        [
            "case_id",
            "page_version",
            "seed",
            "timestamp",
            "req_idx",
            "a_req_fidelity",
            "b_req_fidelity",
            "a_artefact",
            "b_artefact",
            "exterior_preservation",
            "a_usable",
            "b_usable",
            "notes",
        ]
    ]

    for i in range(1, 51):
        cid = f"e2e-{i:03d}"
        for r_idx in range(3):
            csv_rows.append(
                [
                    cid,
                    "1.0.0",
                    str(seed),
                    "2026-10-08T12:00:00Z",
                    str(r_idx),
                    "satisfied",
                    "satisfied",
                    "none",
                    "none",
                    (
                        "not_applicable"
                        if env["prompts_cases"][i - 1]["preferred_edit_scope"] == "global"
                        else "preserved"
                    ),
                    "usable",
                    "usable",
                    "clean run",
                ]
            )

    key = json.loads(key_path.read_text(encoding="utf-8"))
    csv_rows[0].append("display_digest")
    for row in csv_rows[1:]:
        row.append(key["display_evidence"]["digest"])
    csv_file = env["root_dir"] / "ratings.csv"
    with open(csv_file, "w", newline="", encoding="utf-8") as f:
        writer = csv.writer(f)
        writer.writerows(csv_rows)

    unblinded_data, _ = unblind_and_evaluate(
        ratings_path=csv_file,
        blinding_key_path=key_path,
        prompts_path=env["prompts_file"],
        root_dir=env["root_dir"],
        confidence_alpha=0.05,
        metric_targets=metric_targets(),
    )

    assert len(unblinded_data["cases"]) == 50
    assert unblinded_data["metrics"]["r_usable_e2e"]["k"] == 50
    assert unblinded_data["metrics"]["r_usable_e2e"]["observed_rate"] == 1.0


def test_generator_strips_png_metadata(tmp_path: Path) -> None:
    """Test that sanitize_and_copy_png strips all EXIF and text metadata chunks."""
    src_img = tmp_path / "metadata_src.png"
    dst_img = tmp_path / "clean_dst.png"

    # Save image with sensitive text chunk
    meta = PngImagePlugin.PngInfo()
    meta.add_text("InternalModelName", "SuperSecretGeneratorV9")
    meta.add_text("PromptHash", "0123456789abcdef")

    img = Image.new("RGB", (32, 32), color=(128, 128, 128))
    img.save(src_img, "PNG", pnginfo=meta)

    # Sanitize
    sanitize_and_copy_png(src_img, dst_img)

    # Inspect cleaned image
    with Image.open(dst_img) as cleaned:
        assert "InternalModelName" not in cleaned.info
        assert "PromptHash" not in cleaned.info
        assert cleaned.getexif() == {}


def test_unblind_requirement_count_mismatch_fails(tmp_path: Path) -> None:
    """Test that mismatched checkable requirement counts raise IncompleteEvaluationError."""
    env = _create_synthetic_environment(tmp_path)
    output_dir = env["root_dir"] / "label_page"
    seed = 20261008

    _, key_path = generate_label_page(
        manifest_path=env["manifest_file"],
        seed=seed,
        output_dir=output_dir,
        key_dir=output_dir.parent / (output_dir.name + "_keys"),
        page_version="1.0.0",
        root_dir=env["root_dir"],
    )

    # Build 50 cases but make case e2e-001 have 2 requirements instead of 3
    mismatched_responses = []
    for i in range(1, 51):
        cid = f"e2e-{i:03d}"
        req_count = 2 if i == 1 else 3
        reqs = ["satisfied"] * req_count
        mismatched_responses.append(
            {
                "case_id": cid,
                "ratings_a": {
                    "requirements": reqs,
                    "artefact": "none",
                    "usable": "usable",
                },
                "ratings_b": {
                    "requirements": reqs,
                    "artefact": "none",
                    "usable": "usable",
                },
                "exterior_preservation": (
                    "not_applicable"
                    if env["prompts_cases"][i - 1]["preferred_edit_scope"] == "global"
                    else "preserved"
                ),
                "notes": "",
            }
        )

    export_data = {
        "page_version": "1.0.0",
        "seed": seed,
        "timestamp": "2026-10-08T12:00:00Z",
        "rater_id": "test_user",
        "responses": mismatched_responses,
    }
    export_file = env["root_dir"] / "mismatched_export.json"
    export_file.write_text(json.dumps(export_data), encoding="utf-8")

    with pytest.raises(
        IncompleteEvaluationError,
        match=re.escape(
            "Case 'e2e-001' Candidate A requirement count mismatch: expected 3, got 2."
        ),
    ):
        unblind_and_evaluate(
            ratings_path=export_file,
            blinding_key_path=key_path,
            prompts_path=env["prompts_file"],
            root_dir=env["root_dir"],
            confidence_alpha=0.05,
            metric_targets=metric_targets(),
        )

    # Also test compute_protocol_metrics directly with mismatched unblinded cases
    with open(env["prompts_file"], encoding="utf-8") as f:
        prompts_data = json.load(f)

    unblinded_cases = []
    for i in range(1, 51):
        cid = f"e2e-{i:03d}"
        req_count = 2 if i == 1 else 3
        unblinded_cases.append(
            {
                "case_id": cid,
                "ratings_gen": {"requirements": ["satisfied"] * req_count, "usable": "usable"},
                "ratings_corr": {"requirements": ["satisfied"] * req_count, "usable": "usable"},
                "exterior_preservation": (
                    "not_applicable"
                    if env["prompts_cases"][i - 1]["preferred_edit_scope"] == "global"
                    else "preserved"
                ),
            }
        )

    with pytest.raises(
        IncompleteEvaluationError,
        match=re.escape("Case 'e2e-001' generation requirement count mismatch: expected 3, got 2."),
    ):
        compute_protocol_metrics(
            unblinded_cases, prompts_data, confidence_alpha=0.05, metric_targets=metric_targets()
        )


def test_clopper_pearson_validation() -> None:
    """Test parameter validation in clopper_pearson_lower_bound."""
    # n <= 0 raises ValueError
    with pytest.raises(ValueError, match="Sample size n must be positive"):
        clopper_pearson_lower_bound(k=5, n=0, alpha=0.05)

    with pytest.raises(ValueError, match="Sample size n must be positive"):
        clopper_pearson_lower_bound(k=5, n=-10, alpha=0.05)

    # k < 0 raises ValueError
    with pytest.raises(ValueError, match="Successes k must be in range"):
        clopper_pearson_lower_bound(k=-1, n=50, alpha=0.05)

    with pytest.raises(ValueError, match="Successes k must be in range"):
        clopper_pearson_lower_bound(k=-0.25, n=50, alpha=0.05)

    # k > n raises ValueError
    with pytest.raises(ValueError, match="Successes k must be in range"):
        clopper_pearson_lower_bound(k=51, n=50, alpha=0.05)

    with pytest.raises(ValueError, match="Successes k must be in range"):
        clopper_pearson_lower_bound(k=50.1, n=50, alpha=0.05)

    # k == 0 boundary
    assert clopper_pearson_lower_bound(k=0, n=50, alpha=0.05) == 0.0
    assert clopper_pearson_lower_bound(k=0.0, n=50, alpha=0.05) == 0.0

    # k == n boundary
    assert math.isclose(
        clopper_pearson_lower_bound(k=50, n=50, alpha=0.05),
        0.05 ** (1.0 / 50.0),
        rel_tol=1e-7,
    )

    # Fractional k in [0, n] is valid
    frac_bound = clopper_pearson_lower_bound(k=17.5, n=25, alpha=0.05)
    assert 0.0 < frac_bound < 1.0


# Attempt-3 regression coverage: synthetic offline images/labels, no inference.
def _rating(requirements: list[str], artefact: str = "none", usable: str = "usable") -> dict:
    return {"requirements": requirements, "artefact": artefact, "usable": usable}


def _pixel_evidence(noop: bool) -> dict:
    return {
        "is_noop": noop,
        "generation_pixel_sha256": "a" * 64,
        "correction_pixel_sha256": ("a" if noop else "b") * 64,
    }


def _mixed_cases() -> tuple[list[dict], list[dict]]:
    sat = ["satisfied"] * 3
    data = [
        (
            "local",
            ["partly", "violated", "satisfied"],
            ["satisfied", "partly", "satisfied"],
            "minor",
            "unusable",
            "usable",
            "mild_drift",
            False,
        ),
        (
            "local",
            ["violated", "satisfied", "satisfied"],
            ["satisfied", "satisfied", "violated"],
            "severe",
            "usable",
            "unusable",
            "preserved",
            False,
        ),
        ("global", sat, sat, "none", "usable", "usable", "not_applicable", False),
        ("local", sat, sat, "none", "usable", "usable", "preserved", True),
    ]
    cases, prompts = [], []
    for i, (scope, gen, corr, art, gu, cu, pres, noop) in enumerate(data, 1):
        cid = f"e2e-{i:03d}"
        cases.append(
            {
                "case_id": cid,
                "ratings_gen": _rating(gen, art, gu),
                "ratings_corr": _rating(corr, usable=cu),
                "exterior_preservation": pres,
                "no_op": _pixel_evidence(noop),
            }
        )
        prompts.append(
            {"id": cid, "checkable_requirements": ["r1", "r2", "r3"], "preferred_edit_scope": scope}
        )
    return cases, prompts


def test_mixed_protocol_metrics() -> None:
    cases, prompts = _mixed_cases()
    metrics = compute_protocol_metrics(
        cases, prompts, confidence_alpha=0.05, metric_targets=metric_targets()
    )
    expected = {
        "m_req_sat": (9.5, 12),
        "r_repair": (2, 3),
        "r_preserve": (1, 2),
        "r_usable_corr": (2, 3),
        "r_usable_gen": (3, 4),
        "r_usable_e2e": (3, 4),
        "r_clean_gen": (2, 4),
        "r_noop": (1, 2),
    }
    for name, (k, n) in expected.items():
        row = metrics[name]
        assert (row["k"], row["n"]) == (k, n)
        assert row["observed_rate"] == pytest.approx(k / n)
        assert row["cp_lower_bound"] == pytest.approx(clopper_pearson_lower_bound(k, n, alpha=0.05))
        assert "target_cp" not in row
    assert metrics["delta_y"]["observed_rate"] == 0
    assert metrics["delta_y"]["target"] is None
    cases[0]["ratings_corr"]["usable"] = "unusable"
    metrics = compute_protocol_metrics(
        cases, prompts, confidence_alpha=0.05, metric_targets=metric_targets()
    )
    assert metrics["delta_y"]["observed_rate"] == -0.25
    assert metrics["delta_y"]["passed"] is None
    assert metrics["delta_y"]["status"] == "info"


@pytest.mark.parametrize("population", ["clean_noops", "defective", "empty"])
def test_empty_denominators_not_evaluable(population: str) -> None:
    cases, prompts = _mixed_cases()
    if population == "empty":
        cases, prompts = [], []
    elif population == "clean_noops":
        for c in cases:
            c["ratings_gen"] = _rating(["satisfied"] * 3)
            c["no_op"] = _pixel_evidence(True)
    else:
        for c in cases:
            c["ratings_gen"] = _rating(["violated"] * 3)
    metrics = compute_protocol_metrics(
        cases, prompts, confidence_alpha=0.05, metric_targets=metric_targets()
    )
    zeros = [row for row in metrics.values() if row["n"] == 0]
    assert zeros
    for row in zeros:
        assert row["observed_rate"] is None
        assert row["cp_lower_bound"] is None
        assert row["passed"] is None
        assert row["status"] == "not_evaluable"
    report = _unblind_mod.generate_markdown_report(metrics, "test", 5, "v2", "now")
    assert "n/a (n=0)" in report
    assert "not_evaluable" in report


@pytest.fixture
def join_bundle(tmp_path: Path) -> tuple[dict, dict, dict]:
    env = _create_synthetic_environment(tmp_path)
    _, key_path = generate_label_page(
        env["manifest_file"],
        17,
        env["root_dir"] / "public",
        page_version="2.3",
        root_dir=env["root_dir"],
        key_dir=env["root_dir"] / "private",
    )
    key = json.loads(key_path.read_text(encoding="utf-8"))
    export: dict[str, Any] = {
        "page_version": "2.3",
        "seed": 17,
        "display_digest": key["display_evidence"]["digest"],
        "responses": [],
    }
    for prompt in env["prompts_cases"]:
        export["responses"].append(
            {
                "case_id": prompt["id"],
                "ratings_a": _rating(["satisfied"] * 3),
                "ratings_b": _rating(["satisfied"] * 3),
                "exterior_preservation": "not_applicable"
                if prompt["preferred_edit_scope"] == "global"
                else "preserved",
            }
        )
    env["key_path"] = key_path
    return env, key, export


@pytest.mark.parametrize("asset", ["image_a", "image_b", "reference", "page"])
def test_blind_display_verification_refuses_changed_and_missing_bytes(
    join_bundle: tuple, asset: str
) -> None:
    env, key, export = join_bundle
    root = env["root_dir"]
    receipt = key["display_evidence"]
    directory = root / receipt["directory"]
    display = receipt["cases"][0]["display"]
    if asset == "reference":
        display = next(row["display"] for row in receipt["cases"] if row["display"]["references"])
        path = directory / display["references"][0]["path"]
    elif asset == "page":
        path = directory / "index.html"
    else:
        path = directory / display[asset]
    assert not _unblind_mod.verify_blind_display(root, key, export)
    with pytest.raises(ValidationError, match="digest is missing or mismatched"):
        _unblind_mod.verify_blind_display(root, key, export | {"display_digest": "0" * 64})
    path.write_bytes(path.read_bytes() + b"changed")
    with pytest.raises(ValidationError, match="evidence changed"):
        _unblind_mod.verify_blind_display(root, key, export)
    path.unlink()
    with pytest.raises(ValidationError, match="evidence is unreadable"):
        _unblind_mod.verify_blind_display(root, key, export)


def test_blind_legacy_export_remains_readable_with_no_acceptance(join_bundle: tuple) -> None:
    env, key, export = join_bundle
    del key["display_evidence"]
    del export["display_digest"]
    env["key_path"].write_text(json.dumps(key), encoding="utf-8")
    path = env["root_dir"] / "legacy-ratings.json"
    path.write_text(json.dumps(export), encoding="utf-8")
    data, report = unblind_and_evaluate(
        path,
        env["key_path"],
        env["prompts_file"],
        root_dir=env["root_dir"],
        confidence_alpha=0.05,
        metric_targets=metric_targets(),
    )
    assert data["metadata"]["label_evidence"] == "legacy"
    assert data["metadata"]["legacy_excluded"] == len(data["cases"])
    assert data["metrics"]["r_usable_e2e"]["passed"] is None
    assert "Legacy labels excluded from acceptance" in report


@pytest.mark.parametrize(
    "fault",
    [
        "duplicate",
        "duplicate_bad_first",
        "unknown",
        "nonobject",
        "bad_container",
        "bad_rating",
        "key_extra",
        "key_missing",
        "bad_role",
        "missing_noop",
        "inconsistent_noop",
        "bad_hash",
        "duplicate_prompt",
        "duplicate_order",
    ],
)
def test_join_refuses_unvalidated_rows(join_bundle: tuple, fault: str) -> None:
    env, key, export = join_bundle
    rows = export["responses"]
    cid = rows[0]["case_id"]
    if fault.startswith("duplicate"):
        rows.append(dict(rows[0]))
        if fault == "duplicate_bad_first":
            rows[0] = {**rows[0], "ratings_a": _rating(["bogus"])}
    elif fault == "unknown":
        rows.append({**rows[0], "case_id": "e2e-999"})
    elif fault == "nonobject":
        rows[0] = "bad"
    elif fault == "bad_container":
        rows[0]["ratings_a"] = ["bad"]
    elif fault == "bad_rating":
        rows[0]["ratings_b"]["requirements"][0] = ["satisfied"]
    elif fault == "key_extra":
        key["ab_assignment"]["e2e-999"] = key["ab_assignment"][cid]
    elif fault == "key_missing":
        del key["ab_assignment"][cid]
    elif fault == "bad_role":
        key["ab_assignment"][cid] = {"A": "typo", "B": "generation"}
    elif fault == "missing_noop":
        del key["no_op"][cid]
    elif fault == "inconsistent_noop":
        key["no_op"][cid]["is_noop"] = True
    elif fault == "bad_hash":
        key["no_op"][cid]["generation_pixel_sha256"] = "bad"
    elif fault == "duplicate_prompt":
        env["prompts_cases"].append(env["prompts_cases"][0])
    else:
        key["case_order"][0] = key["case_order"][1]
    with pytest.raises(ValidationError):
        _unblind_mod.verify_evaluation_integrity(export, key, env["prompts_cases"])


@pytest.mark.parametrize(
    "scope,label",
    [
        ("local", "not_applicable"),
        ("global", "preserved"),
        ("global", "corrupted"),
        ("global", "mild_drift"),
    ],
)
def test_scope_is_registry_owned(join_bundle: tuple, scope: str, label: str) -> None:
    env, key, export = join_bundle
    index = next(
        i for i, p in enumerate(env["prompts_cases"]) if p["preferred_edit_scope"] == scope
    )
    export["responses"][index]["exterior_preservation"] = label
    export["responses"][index]["edit_scope"] = "global" if scope == "local" else "local"
    with pytest.raises(ValidationError, match="registered"):
        _unblind_mod.verify_evaluation_integrity(export, key, env["prompts_cases"])


def test_page_version_from_key(join_bundle: tuple) -> None:
    env, key, export = join_bundle
    path = env["root_dir"] / "ratings.json"
    path.write_text(json.dumps(export), encoding="utf-8")
    data, _ = unblind_and_evaluate(
        path,
        env["key_path"],
        env["prompts_file"],
        root_dir=env["root_dir"],
        confidence_alpha=0.05,
        metric_targets=metric_targets(),
    )
    assert data["metadata"]["page_version"] == "2.3"
    for version in ("1.0.0", "", None):
        key["page_version"] = version
        with pytest.raises(ValidationError, match="version"):
            _unblind_mod.verify_evaluation_integrity(export, key, env["prompts_cases"])


@pytest.mark.parametrize(
    "fault",
    [
        "missing_scope",
        "invalid_scope",
        "duplicate",
        "missing_id",
        "missing_image",
        "empty_ref",
        "missing_ref_flag",
        "bad_ref_path",
    ],
)
def test_manifest_refusals(tmp_path: Path, fault: str) -> None:
    env = _create_synthetic_environment(tmp_path)
    cases = env["manifest_cases"]
    if fault == "missing_scope":
        del cases[0]["edit_scope"]
    elif fault == "invalid_scope":
        cases[0]["edit_scope"] = "other"
    elif fault == "duplicate":
        cases.append(cases[0])
    elif fault == "missing_id":
        del cases[0]["case_id"]
    elif fault == "missing_image":
        del cases[0]["generation_image_path"]
    elif fault in ("empty_ref", "missing_ref_flag"):
        cases[40]["reference_images"] = []
        if fault == "empty_ref":
            cases[40]["needs_reference"] = True
    else:
        cases[40]["reference_images"][0]["path"] = ""
    env["manifest_file"].write_text(json.dumps(cases), encoding="utf-8")
    with pytest.raises(ValueError):
        generate_label_page(
            env["manifest_file"],
            1,
            env["root_dir"] / "public",
            root_dir=env["root_dir"],
            key_dir=env["root_dir"] / "private",
        )
    assert not (env["root_dir"] / "public").exists()


def test_noop_uses_decoded_pixels_and_geometry(tmp_path: Path) -> None:
    env = _create_synthetic_environment(tmp_path)
    cases = env["manifest_cases"][:3]
    same = env["root_dir"] / "same.png"
    Image.new("RGBA", (16, 16), (255, 0, 0, 255)).save(same)
    resized = env["root_dir"] / "reshaped.png"
    Image.new("RGBA", (8, 32), (255, 0, 0, 255)).save(resized)
    cases[0]["corrected_image_path"] = str(same)
    cases[1]["corrected_image_path"] = str(resized)
    cases[2]["hidden_arm_identity"]["route_id"] = "noop"
    env["manifest_file"].write_text(json.dumps(cases), encoding="utf-8")
    html, key_path = generate_label_page(
        env["manifest_file"],
        1,
        env["root_dir"] / "public",
        root_dir=env["root_dir"],
        key_dir=env["root_dir"] / "keys",
    )
    key = json.loads(key_path.read_text(encoding="utf-8"))
    assert [key["no_op"][c["case_id"]]["is_noop"] for c in cases] == [True, False, False]
    for row in key["no_op"].values():
        assert row["is_noop"] == (row["generation_pixel_sha256"] == row["correction_pixel_sha256"])
    for path in (html.parent / "assets").iterdir():
        with Image.open(path) as image:
            assert image.info == {}
    assert "pixel_sha256" not in html.read_text(encoding="utf-8")


def test_html_data_is_safe_literal_text() -> None:
    evil = '</script><img src=x onerror=alert(1)> & " \\ \u2028\u2029'
    cases = [
        {
            "prompt": evil,
            "checkable_requirements": [evil],
            "references": [{"path": "assets/ref.png"}],
        }
    ]
    page = _gen_mod.build_html_page(evil, 12, cases)
    block = re.search(
        r'<script id="evaluation-data" type="application/json">(.*?)</script>', page, re.S
    )
    assert block is not None
    assert json.loads(block[1]) == cases
    assert not any(c in block[1] for c in "<>&\u2028\u2029")
    assert "<img src=x" not in page
    assert "innerHTML" not in page
    assert "text.textContent" in page
    assert "credit.textContent" not in page


def test_hotkey_guards_and_focused_row_source() -> None:
    page = _gen_mod.build_html_page("2.3", 12, [])
    handler = page[page.index('window.addEventListener("keydown"') :]
    assert handler.index("e.ctrlKey || e.altKey || e.metaKey") < handler.index("const key =")
    assert 'target.type !== "radio"' in handler
    assert '"TEXTAREA", "SELECT"' in handler
    assert 'target.tagName === "BUTTON" && [" ", "Enter"]' in handler
    assert "row ? Number(row.dataset.requirementIndex) : null" in handler
    assert "target.isContentEditable" in handler
    assert "focusedRequirementIndex === null" in handler
    assert '"_" + focusedRequirementIndex' in handler
    assert '"req_a_0"' not in handler
    assert 'document.addEventListener("focusin", rememberFocus)' in handler
    assert 'document.addEventListener("click", rememberFocus)' in handler
    assert '["P", "M", "C", "O"]' not in handler


@pytest.mark.parametrize(
    "field,value",
    [
        ("seed", True),
        ("seed", "2"),
        ("page_version", " "),
        ("root_dir", ""),
        ("manifest_path", "outside"),
        ("output_dir", "outside"),
        ("key_dir", "outside"),
        ("key_dir", "same"),
    ],
)
def test_generator_configuration_refusal(tmp_path: Path, field: str, value: Any) -> None:
    env = _create_synthetic_environment(tmp_path)
    kwargs = {
        "manifest_path": env["manifest_file"],
        "seed": 4,
        "output_dir": env["root_dir"] / "public",
        "key_dir": env["root_dir"] / "keys",
        "page_version": "9.8",
        "root_dir": env["root_dir"],
    }
    if value == "outside":
        value = tmp_path / "outside"
    elif value == "same":
        value = kwargs["output_dir"]
    kwargs[field] = value
    with pytest.raises((ValueError, FileNotFoundError)):
        generate_label_page(**kwargs)


def test_separate_key_and_create_only_outputs(join_bundle: tuple) -> None:
    env, _, _ = join_bundle
    assert env["key_path"].parent == env["root_dir"] / "private"
    assert not (env["root_dir"] / "public" / "blinding_key.json").exists()
    with pytest.raises(ValueError, match="overwrite"):
        generate_label_page(
            env["manifest_file"],
            17,
            env["root_dir"] / "public",
            root_dir=env["root_dir"],
            key_dir=env["root_dir"] / "private",
        )


@pytest.mark.parametrize(
    "fault", ["duplicate", "short", "long", "index", "negative", "gap", "metadata", "conflict"]
)
def test_csv_row_integrity(tmp_path: Path, fault: str) -> None:
    header = [
        "case_id",
        "page_version",
        "seed",
        "timestamp",
        "req_idx",
        "a_req_fidelity",
        "b_req_fidelity",
        "a_artefact",
        "b_artefact",
        "exterior_preservation",
        "a_usable",
        "b_usable",
        "notes",
    ]
    row = [
        "e2e-001",
        "2.3",
        "17",
        "now",
        "0",
        "satisfied",
        "satisfied",
        "none",
        "none",
        "preserved",
        "usable",
        "usable",
        "",
    ]
    rows = [row.copy(), row.copy()]
    rows[1][4] = "1"
    if fault == "duplicate":
        rows[1][4] = "0"
    elif fault == "short":
        rows[0].pop()
    elif fault == "long":
        rows[0].append("extra")
    elif fault == "index":
        rows[0][4] = "bad"
    elif fault == "negative":
        rows[0][4] = "-1"
    elif fault == "gap":
        rows[1][4] = "2"
    elif fault == "metadata":
        rows[1][1] = "other"
    else:
        rows[1][7] = "minor"
    path = tmp_path / "ratings.csv"
    with path.open("w", newline="", encoding="utf-8") as stream:
        csv.writer(stream).writerows([header, *rows])
    with pytest.raises(ValidationError):
        _unblind_mod.parse_ratings_file(path)


@pytest.mark.parametrize("location", ["output", "assets", "key", "input", "root"])
def test_junction_components_refused(tmp_path: Path, location: str) -> None:
    import os
    import subprocess

    env = _create_synthetic_environment(tmp_path)
    output, keys = env["root_dir"] / "public", env["root_dir"] / "private"
    target = env["root_dir"] / "target"
    target.mkdir()
    if location == "assets":
        output.mkdir()
        link = output / "assets"
    elif location == "output":
        link = output
    elif location == "key":
        link = keys
    else:
        link = env["root_dir"] / "linked"
    if os.name == "nt":
        result = subprocess.run(
            ["cmd", "/c", "mklink", "/J", str(link), str(target)],
            capture_output=True,
            text=True,
            timeout=30,
            check=False,
        )
        assert result.returncode == 0, result.stderr
    else:
        link.symlink_to(target, target_is_directory=True)
    try:
        kwargs = {
            "manifest_path": env["manifest_file"],
            "seed": 3,
            "output_dir": output,
            "root_dir": env["root_dir"],
            "key_dir": keys,
        }
        if location == "input":
            copied = target / "manifest.json"
            copied.write_text(env["manifest_file"].read_text(encoding="utf-8"), encoding="utf-8")
            kwargs["manifest_path"] = link / "manifest.json"
        elif location == "root":
            kwargs["root_dir"] = link
        with pytest.raises(PathContainmentError, match="Links/reparse"):
            generate_label_page(**kwargs)
        with pytest.raises(_unblind_mod.PathContainmentError, match="Links/reparse"):
            _unblind_mod.validate_path_containment(link / "child", env["root_dir"])
        assert list(target.iterdir()) == ([target / "manifest.json"] if location == "input" else [])
    finally:
        # Remove the link itself, never walk its target.
        if os.name == "nt":
            os.rmdir(link)
        else:
            link.unlink()


@pytest.mark.parametrize(
    "argument",
    [
        "ratings_path",
        "blinding_key_path",
        "prompts_path",
        "output_json_path",
        "output_report_path",
        "root_dir",
    ],
)
def test_unblind_path_overrides_and_refusals(join_bundle: tuple, argument: str) -> None:
    env, _, export = join_bundle
    root = env["root_dir"]
    ratings = root / "custom-ratings.json"
    ratings.write_text(json.dumps(export), encoding="utf-8")
    kwargs = {
        "ratings_path": ratings,
        "blinding_key_path": env["key_path"],
        "prompts_path": env["prompts_file"],
        "output_json_path": root / "custom.json",
        "output_report_path": root / "custom.md",
        "root_dir": root,
    }
    kwargs[argument] = "" if argument == "root_dir" else root.parent / "outside"
    with pytest.raises(_unblind_mod.PathContainmentError):
        unblind_and_evaluate(**kwargs, confidence_alpha=0.05, metric_targets=metric_targets())
    assert not (root / "custom.json").exists()
    assert not (root / "custom.md").exists()


def test_unblind_all_path_overrides(join_bundle: tuple) -> None:
    env, _, export = join_bundle
    root = env["root_dir"]
    ratings = root / "override-ratings.json"
    ratings.write_text(json.dumps(export), encoding="utf-8")
    key = root / "override-key.json"
    key.write_text(env["key_path"].read_text(encoding="utf-8"), encoding="utf-8")
    prompts = root / "override-prompts.json"
    prompts.write_text(env["prompts_file"].read_text(encoding="utf-8"), encoding="utf-8")
    output = root / "override-results.json"
    report = root / "override-report.md"
    data, text = unblind_and_evaluate(
        ratings,
        key,
        prompts,
        output,
        report,
        root,
        confidence_alpha=0.05,
        metric_targets=metric_targets(),
    )
    assert json.loads(output.read_text(encoding="utf-8")) == data
    assert report.read_text(encoding="utf-8") == text


def test_orientation_and_pixel_hash_alpha(tmp_path: Path) -> None:
    source = tmp_path / "oriented.png"
    image = Image.new("RGBA", (2, 3), (12, 13, 14, 255))
    exif = Image.Exif()
    exif[274] = 6  # Test-only EXIF orientation: rotate 90 degrees clockwise.
    image.save(source, exif=exif)
    dest = tmp_path / "clean.png"
    sanitize_and_copy_png(source, dest)
    with Image.open(dest) as clean:
        assert clean.size == (3, 2)
        assert clean.info == {}
    with _gen_mod.decode_pixels(source) as decoded:
        before = _gen_mod.pixel_hash(decoded)
        decoded.putpixel((0, 0), (12, 13, 14, 0))
        assert _gen_mod.pixel_hash(decoded) != before


@pytest.mark.parametrize("field", ["ratings_gen", "ratings_corr"])
def test_direct_metrics_validate_all_rows(field: str) -> None:
    cases, prompts = _mixed_cases()
    cases.append(dict(cases[0]))
    cases[0][field] = _rating(["bad"])
    with pytest.raises(ValidationError, match="Duplicate"):
        compute_protocol_metrics(
            cases, prompts, confidence_alpha=0.05, metric_targets=metric_targets()
        )


def test_generator_cli_overrides_and_refusals(tmp_path: Path) -> None:
    import os
    import subprocess

    env = _create_synthetic_environment(tmp_path)
    root = env["root_dir"]
    source_root = Path(__file__).resolve().parents[2] / "src"
    process_env = {
        **os.environ,
        "PYTHONNOUSERSITE": "1",
        "PYTHONDONTWRITEBYTECODE": "1",
        "PYTHONPATH": source_root.as_posix(),
        "PYTHONFAULTHANDLER": "1",
        "TEMP": str(tmp_path),
        "TMP": str(tmp_path),
    }
    runner = (
        "import pathlib,runpy,sys,image_correction; "
        f"assert pathlib.Path(image_correction.__file__).resolve().is_relative_to("
        f"pathlib.Path({str(source_root)!r})); "
        "sys.argv=sys.argv[1:];sys.path.insert(0,str(pathlib.Path(sys.argv[0]).parent));"
        "runpy.run_path(sys.argv[0],run_name='__main__')"
    )
    args = [
        "--manifest",
        str(env["manifest_file"]),
        "--seed",
        "876",
        "--output-dir",
        str(root / "cli-public"),
        "--key-dir",
        str(root / "cli-key"),
        "--page-version",
        "4.2",
        "--root-dir",
        str(root),
    ]
    import hashlib

    import yaml

    raw = yaml.safe_load(
        (_SCRIPTS_DIR.parents[1] / "configs/evaluation/r3-e2e-collector.example.yaml").read_text(
            encoding="utf-8"
        )
    )
    raw["prompt_set"] = {
        "file": "E2E_PROMPTS.json",
        "expected_count": 50,
        "sha256": hashlib.sha256(env["prompts_file"].read_bytes()).hexdigest(),
    }
    # The fresh CLI process names this root as its language data root (tool_config.load_config).
    copy_tracked_tree(_SCRIPTS_DIR.parents[1], root, "configs/languages")
    (root / "configs").mkdir(parents=True, exist_ok=True)
    (root / "configs/evaluation.yaml").write_text(yaml.safe_dump(raw), encoding="utf-8")
    args += ["--config", "configs/evaluation.yaml"]
    command = [sys.executable, "-X", "faulthandler", "-c", runner, str(_GEN_SCRIPT_PATH)]
    result = subprocess.run(
        command + args, env=process_env, text=True, capture_output=True, timeout=30, check=False
    )
    assert result.returncode == 0, result.stderr
    key = json.loads((root / "cli-key" / "blinding_key.json").read_text(encoding="utf-8"))
    assert (key["seed"], key["page_version"]) == (876, "4.2")
    for flag, bad in (
        ("--seed", "abc"),
        ("--page-version", ""),
        ("--root-dir", ""),
        ("--manifest", str(tmp_path / "outside")),
        ("--output-dir", str(tmp_path / "outside")),
        ("--key-dir", str(tmp_path / "outside")),
    ):
        invalid = args.copy()
        invalid[invalid.index(flag) + 1] = bad
        result = subprocess.run(
            command + invalid,
            env=process_env,
            text=True,
            capture_output=True,
            timeout=30,
            check=False,
        )
        assert result.returncode != 0, flag
        assert "Traceback" not in result.stderr


def test_an_empty_evaluation_config_is_refused(tmp_path: Path) -> None:
    from scripts.r3_e2e.tool_config import load_config

    (tmp_path / "configs").mkdir()
    (tmp_path / "configs/empty.yaml").write_text("{}\n", encoding="utf-8")
    with pytest.raises(ValueError):
        load_config(tmp_path, "configs/empty.yaml")


def test_output_targets_are_create_only(join_bundle: tuple) -> None:
    env, _, export = join_bundle
    root = env["root_dir"]
    ratings = root / "ratings.json"
    ratings.write_text(json.dumps(export), encoding="utf-8")
    target = root / "existing.json"
    target.write_text("keep", encoding="utf-8")
    with pytest.raises(ValidationError, match="overwrite"):
        unblind_and_evaluate(
            ratings,
            env["key_path"],
            env["prompts_file"],
            target,
            root / "report.md",
            root,
            confidence_alpha=0.05,
            metric_targets=metric_targets(),
        )
    assert target.read_text(encoding="utf-8") == "keep"
    with pytest.raises(ValidationError, match="overwrite"):
        unblind_and_evaluate(
            ratings,
            env["key_path"],
            env["prompts_file"],
            root / "same",
            root / "same",
            root,
            confidence_alpha=0.05,
            metric_targets=metric_targets(),
        )


@settings(max_examples=50, derandomize=True, database=None, deadline=None)
@given(st.text())
def test_script_json_roundtrip_property(text: str) -> None:
    encoded = _gen_mod.script_json({"text": text})
    assert json.loads(encoded) == {"text": text}
    assert not any(char in encoded for char in "<>&\u2028\u2029")


@settings(max_examples=50, derandomize=True, database=None, deadline=None)
@given(st.lists(st.integers(min_value=1, max_value=50), min_size=1, max_size=30))
def test_unique_case_join_property(ids: list[int]) -> None:
    rows = [{"case_id": f"e2e-{i:03d}"} for i in ids]
    if len(ids) != len(set(ids)):
        with pytest.raises(ValidationError, match="Duplicate"):
            _unblind_mod.unique_rows(rows, "case_id")
    else:
        assert len(_unblind_mod.unique_rows(rows, "case_id")) == len(ids)


@pytest.mark.parametrize("identity", [[], {"e2e-001": []}])
def test_hidden_identity_malformed_refused(join_bundle: tuple, identity: Any) -> None:
    _, key, export = join_bundle
    key["hidden_arm_identity"] = identity
    with pytest.raises(ValidationError, match="hidden_arm_identity"):
        _unblind_mod.unblind_responses(export["responses"], key)


def test_seed_and_root_overrides_are_effective(tmp_path: Path) -> None:
    env = _create_synthetic_environment(tmp_path)
    root = env["root_dir"]
    keys = []
    for seed in (17, 876):
        _, key = generate_label_page(
            env["manifest_file"],
            seed,
            root / f"public-{seed}",
            root_dir=root,
            key_dir=root / f"keys-{seed}",
            page_version="2.3.1",
        )
        keys.append(json.loads(key.read_text(encoding="utf-8")))
    assert keys[0]["case_order"] != keys[1]["case_order"]
    assert keys[0]["ab_assignment"] != keys[1]["ab_assignment"]
    narrow = root / "narrow"
    narrow.mkdir()
    with pytest.raises(PathContainmentError, match="escapes root"):
        generate_label_page(
            env["manifest_file"], 5, narrow / "public", root_dir=narrow, key_dir=narrow / "private"
        )


@pytest.mark.parametrize("seed", [2**53, -(2**53), True])
def test_seed_identity_refusal(join_bundle: tuple, seed: int) -> None:
    env, key, export = join_bundle
    key["seed"] = export["seed"] = seed
    with pytest.raises(ValidationError, match="Seed"):
        _unblind_mod.verify_evaluation_integrity(export, key, env["prompts_cases"])
    with pytest.raises(ValueError, match="Seed"):
        generate_label_page(
            env["manifest_file"],
            seed,
            env["root_dir"] / "safe-seed-public",
            root_dir=env["root_dir"],
            key_dir=env["root_dir"] / "safe-seed-key",
        )
