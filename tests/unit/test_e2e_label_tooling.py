"""Unit and acceptance tests for R3-E2E label page tooling.

Tests all acceptance criteria from Spec Section 7, path containment, and invalid
enum refusal using tiny synthetic fixtures in tmp_path (offline, no network).

Primary sources:
  - input/E2E_LABEL_PAGE_SPEC.md (section 7)
  - input/QUALITY_ACCEPTANCE_PROTOCOL.md (sections 1-3)
  - input/E2E_PROMPTS.json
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
from PIL import Image, PngImagePlugin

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


_gen_mod = _load_module_by_path("generate_label_page", _GEN_SCRIPT_PATH)
_unblind_mod = _load_module_by_path("unblind_e2e_results", _UNBLIND_SCRIPT_PATH)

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
                    "license": "CC0 1.0",
                    "attribution": "Wikimedia Commons test contributor",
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
        page_version="1.0.0",
        root_dir=env["root_dir"],
    )

    html2, key2 = generate_label_page(
        manifest_path=env["manifest_file"],
        seed=seed,
        output_dir=out2,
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

    license and attribution.
    """
    env = _create_synthetic_environment(tmp_path)
    output_dir = env["root_dir"] / "label_page_refs"

    html_path, _ = generate_label_page(
        manifest_path=env["manifest_file"],
        seed=42,
        output_dir=output_dir,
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
            # Assert license and attribution exist
            for r in c["references"]:
                assert r["license"] == "CC0 1.0"
                assert "Wikimedia Commons" in r["attribution"]

    expected_refs = {f"e2e-{i:03d}" for i in range(41, 51)}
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
                "exterior_preservation": "preserved",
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

    # Row 2: Gen Requirement Satisfaction (n=160, target 85.0% -> k=136): bound >= 79.8%
    cp_req_sat = clopper_pearson_lower_bound(136, 160, alpha=0.05)
    assert math.isclose(cp_req_sat, 0.795582, abs_tol=1e-4)

    # Row 3: Correction Defect Repair (n=25, target 70.0% -> k=17.5): bound >= 50.8%
    cp_repair = clopper_pearson_lower_bound(17.5, 25, alpha=0.05)
    assert math.isclose(cp_repair, 0.516926, abs_tol=1e-4)

    # Row 4: Exterior Preservation (n=25, target 85.0% -> k=21.25): bound >= 68.3%
    cp_pres = clopper_pearson_lower_bound(21.25, 25, alpha=0.05)
    assert math.isclose(cp_pres, 0.682147, abs_tol=1e-4)

    # Row 5: Validated No-Op Accuracy (n=25, target 90.0% -> k=22.5): bound >= 75.8%
    cp_noop = clopper_pearson_lower_bound(22.5, 25, alpha=0.05)
    assert math.isclose(cp_noop, 0.743205, abs_tol=1e-4)

    # Row 6: End-to-End Usable Rate (N=50, target 80.0% -> k=40): bound >= 68.8%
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
                "exterior_preservation": "preserved",
                "notes": "",
            }
        )

    export_payload = {
        "page_version": "1.0.0",
        "seed": seed,
        "timestamp": "2026-10-08T12:00:00Z",
        "rater_id": "test_user",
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
    )

    metrics = unblinded_data["metrics"]
    assert metrics["r_usable_e2e"]["k"] == 40
    assert metrics["r_usable_e2e"]["n"] == 50
    assert math.isclose(metrics["r_usable_e2e"]["observed_rate"], 0.80, abs_tol=1e-5)
    assert math.isclose(metrics["r_usable_e2e"]["cp_lower_bound_95"], 0.684404, abs_tol=1e-4)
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
                "exterior_preservation": "preserved",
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
                    "preserved",
                    "usable",
                    "usable",
                    "clean run",
                ]
            )

    csv_file = env["root_dir"] / "ratings.csv"
    with open(csv_file, "w", newline="", encoding="utf-8") as f:
        writer = csv.writer(f)
        writer.writerows(csv_rows)

    unblinded_data, _ = unblind_and_evaluate(
        ratings_path=csv_file,
        blinding_key_path=key_path,
        prompts_path=env["prompts_file"],
        root_dir=env["root_dir"],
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
                "exterior_preservation": "preserved",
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
                "exterior_preservation": "preserved",
            }
        )

    with pytest.raises(
        IncompleteEvaluationError,
        match=re.escape("Case 'e2e-001' generation requirement count mismatch: expected 3, got 2."),
    ):
        compute_protocol_metrics(unblinded_cases, prompts_data)


def test_clopper_pearson_validation() -> None:
    """Test parameter validation in clopper_pearson_lower_bound."""
    # n <= 0 raises ValueError
    with pytest.raises(ValueError, match="Sample size n must be positive"):
        clopper_pearson_lower_bound(k=5, n=0)

    with pytest.raises(ValueError, match="Sample size n must be positive"):
        clopper_pearson_lower_bound(k=5, n=-10)

    # k < 0 raises ValueError
    with pytest.raises(ValueError, match="Successes k must be in range"):
        clopper_pearson_lower_bound(k=-1, n=50)

    with pytest.raises(ValueError, match="Successes k must be in range"):
        clopper_pearson_lower_bound(k=-0.25, n=50)

    # k > n raises ValueError
    with pytest.raises(ValueError, match="Successes k must be in range"):
        clopper_pearson_lower_bound(k=51, n=50)

    with pytest.raises(ValueError, match="Successes k must be in range"):
        clopper_pearson_lower_bound(k=50.1, n=50)

    # k == 0 boundary
    assert clopper_pearson_lower_bound(k=0, n=50) == 0.0
    assert clopper_pearson_lower_bound(k=0.0, n=50) == 0.0

    # k == n boundary
    assert math.isclose(
        clopper_pearson_lower_bound(k=50, n=50, alpha=0.05),
        0.05 ** (1.0 / 50.0),
        rel_tol=1e-7,
    )

    # Fractional k in [0, n] is valid
    frac_bound = clopper_pearson_lower_bound(k=17.5, n=25, alpha=0.05)
    assert 0.0 < frac_bound < 1.0
