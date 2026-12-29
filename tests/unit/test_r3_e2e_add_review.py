"""Offline ADD review/hash/statistics contracts using synthetic pixels only."""

from __future__ import annotations

import hashlib
import json
import re
import shutil
import subprocess
from pathlib import Path

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st
from PIL import Image
from test_r3_e2e_collector import REPO

from scripts.r3_e2e import add_review as a
from scripts.r3_e2e import generate_label_page as g
from scripts.r3_e2e import unblind_e2e_results as u
from scripts.r3_e2e.tool_config import EvaluationConfig, configured_prompts
from tests.support.c56_policy_fixtures import metric_targets


def add_fixture(root: Path, statuses=("completed_unverified",)):
    private = root / "data/private/r3-e2e"
    private.mkdir(parents=True, exist_ok=True)
    for name, color in (("source", "red"), ("candidate", "blue")):
        Image.new("RGB", (8, 8), color).save(private / f"{name}.png")
    hashes = {}
    for name in ("source", "candidate"):
        with g.decode_pixels(private / f"{name}.png") as pixels:
            hashes[name] = g.pixel_hash(pixels)
    cases = []
    reviews = []
    for n, status in enumerate(statuses):
        case = {
            "case_id": f"add-{n}",
            "source_image_path": "source.png",
            "candidate_image_path": "candidate.png",
            "source_pixel_hash": hashes["source"],
            "candidate_pixel_hash": hashes["candidate"],
            "added_object_text": "Add a bell.",
            "target_count": 1,
            "target_placement": {"region": "center"},
            "unverifiable_reasons": ["count verifier unqualified"],
            "job_status": status,
        }
        case["evidence_hash"] = a.evidence_hash(case)
        cases.append(case)
        reviews.append(
            {
                **{
                    k: case[k]
                    for k in (
                        "case_id",
                        "source_pixel_hash",
                        "candidate_pixel_hash",
                        "evidence_hash",
                    )
                },
                "verdict": "added_correctly",
                "rater_id": "user",
                "timestamp": "2026-10-09T00:00:00+00:00",
            }
        )
    manifest = private / "add.json"
    export = private / "reviews.json"
    manifest.write_text(json.dumps(cases), encoding="utf-8")
    g.generate_add_page(
        root, manifest, private / "fixture-page", binding_dir=private / "add-display-bindings"
    )
    receipt_path = next((private / "add-display-bindings").glob("*.json"))
    receipt = json.loads(receipt_path.read_text(encoding="utf-8"))
    for review, display_id in zip(reviews, receipt["cases"], strict=True):
        review["case_id"] = display_id
        review["binding_id"] = receipt["binding_id"]
    export.write_text(json.dumps(reviews), encoding="utf-8")
    return manifest, export, cases, reviews


@pytest.mark.parametrize("missing", list(a.AddCase.model_fields))
def test_add_manifest_validation(tmp_path, missing):
    manifest, _, cases, _ = add_fixture(tmp_path)
    del cases[0][missing]
    manifest.write_text(json.dumps(cases), encoding="utf-8")
    with pytest.raises(ValueError):
        a.load_add_cases(tmp_path, manifest)


@pytest.mark.parametrize(
    "fault",
    [
        "pixels",
        "evidence",
        "source_hash",
        "candidate_hash",
        "export_evidence",
        "extra",
        "duplicate",
    ],
)
def test_add_hash_mismatch_rejected(tmp_path, fault):
    manifest, export, cases, reviews = add_fixture(tmp_path)
    if fault == "pixels":
        Image.new("RGB", (8, 8), "green").save(manifest.parent / "candidate.png")
    elif fault == "evidence":
        cases[0]["target_count"] = 2
        manifest.write_text(json.dumps(cases), encoding="utf-8")
    elif fault == "extra":
        reviews[0]["job_status"] = "passed"
    elif fault == "duplicate":
        reviews.append(reviews[0])
    else:
        field = {
            "source_hash": "source_pixel_hash",
            "candidate_hash": "candidate_pixel_hash",
            "export_evidence": "evidence_hash",
        }[fault]
        reviews[0][field] = "0" * 64
    export.write_text(json.dumps(reviews), encoding="utf-8")
    with pytest.raises(ValueError):
        a.verify_add_reviews(
            tmp_path,
            manifest,
            export,
            binding_dir=manifest.parent / "add-display-bindings",
            confidence_alpha=0.05,
            false_pass_target_rate=0.05,
        )


def test_add_non_retroactive_gate_and_cannot_judge(tmp_path):
    manifest, export, _cases, reviews = add_fixture(
        tmp_path, ("completed_unverified", "passed", "passed", "passed")
    )
    reviews[1]["verdict"] = "wrong_count"
    reviews[2]["verdict"] = "cannot_judge"
    export.write_text(json.dumps(reviews), encoding="utf-8")
    before = manifest.read_bytes()
    audit = a.verify_add_reviews(
        tmp_path,
        manifest,
        export,
        binding_dir=manifest.parent / "add-display-bindings",
        confidence_alpha=0.05,
        false_pass_target_rate=0.05,
    )
    assert audit["false_pass"]["k"] == 1
    assert audit["false_pass"]["n"] == 2
    assert audit["cannot_judge"] == 1
    assert audit["cases"][0]["job_status"] == "completed_unverified"
    assert audit["completed_unverified"] == 1 and before == manifest.read_bytes()


def test_add_zero_denominator_not_passed(tmp_path):
    manifest, export, _, reviews = add_fixture(tmp_path)
    reviews[0]["verdict"] = "cannot_judge"
    export.write_text(json.dumps(reviews), encoding="utf-8")
    audit = a.verify_add_reviews(
        tmp_path,
        manifest,
        export,
        binding_dir=manifest.parent / "add-display-bindings",
        confidence_alpha=0.05,
        false_pass_target_rate=0.05,
    )
    assert audit["false_pass"] == {
        "k": 0,
        "n": 0,
        "observed_rate": None,
        "confidence_level": 0.95,
        "cp_upper_bound": None,
        "target": 0.05,
        "passed": None,
    }


@pytest.mark.parametrize("count,passed", [(58, False), (59, True), (60, True)])
def test_false_pass_cp_boundary(tmp_path, count, passed):
    manifest, export, _, _ = add_fixture(tmp_path, tuple("passed" for _ in range(count)))
    audit = a.verify_add_reviews(
        tmp_path,
        manifest,
        export,
        binding_dir=manifest.parent / "add-display-bindings",
        confidence_alpha=0.05,
        false_pass_target_rate=0.05,
    )
    assert audit["false_pass"]["passed"] is passed
    assert audit["false_pass"]["cp_upper_bound"] == pytest.approx(1 - 0.05 ** (1 / count))


@pytest.mark.parametrize("path", ["../../../../../../outside.png", "../outside.png"])
def test_add_path_containment_refusal(tmp_path, path):
    manifest, _, cases, _ = add_fixture(tmp_path)
    cases[0]["source_image_path"] = path
    cases[0]["evidence_hash"] = a.evidence_hash(cases[0])
    manifest.write_text(json.dumps(cases), encoding="utf-8")
    # The second path is contained but missing; it still refuses without fallback.
    with pytest.raises((ValueError, OSError)):
        a.load_add_cases(tmp_path, manifest)


def test_add_html_xss_escaping_and_export_hash_binding(tmp_path):
    manifest, _, cases, _ = add_fixture(tmp_path)
    payload = "<script>alert(1)</script><img src=x onerror=alert(2)>"
    cases[0]["added_object_text"] = payload
    cases[0]["unverifiable_reasons"] = [payload]
    cases[0]["evidence_hash"] = a.evidence_hash(cases[0])
    manifest.write_text(json.dumps(cases), encoding="utf-8")
    page = g.generate_add_page(
        tmp_path, manifest, tmp_path / "page", binding_dir=manifest.parent / "add-display-bindings"
    )
    html = page.read_text(encoding="utf-8")
    assert payload not in html
    assert "\\u003cscript\\u003e" in html
    assert "textContent" in html and "connect-src 'none'" in html
    assert not re.search(r"https?://|fetch\(|WebSocket", html)
    with g.decode_pixels(page.parent / "assets/add_000_candidate.png") as pixels:
        assert g.pixel_hash(pixels) == cases[0]["candidate_pixel_hash"]
    assert "verdict" in html and cases[0]["evidence_hash"] in html


def test_add_dom_export_executes_offline(tmp_path):
    """Execute the real section script on a labelled minimal DOM double in Node."""
    node = shutil.which("node")
    if node is None:
        pytest.skip("Node unavailable; browser export execution not_run")
    manifest, export, _, _ = add_fixture(tmp_path)
    receipt = json.loads(
        next((manifest.parent / "add-display-bindings").glob("*.json")).read_text(encoding="utf-8")
    )
    display = [item["display"] for item in receipt["cases"].values()]
    section = g.build_add_section(display)
    script = section.split("<script>", 1)[1].split("</script>", 1)[0]
    harness = r"""
const nodes = [];
class Node {
  constructor(tag) {this.tag=tag;this.children=[];this.style={};this.events={};this.value="";}
  append(...items) {this.children.push(...items);}
  addEventListener(type,fn) {this.events[type]=fn;}
  click() {if(this.events.click) this.events.click();}
}
const ids={};
for(const name of ["add-cases","add-rater","add-export"]) ids[name]=new Node(name);
ids["add-rater"].value="rater";
global.document={getElementById:n=>ids[n],createTextNode:t=>t,createElement:t=>{
  const n=new Node(t);nodes.push(n);return n;
}};
global.localStorage={getItem:()=>null,setItem:()=>{}};
global.alert=()=>{throw Error("unexpected incomplete export");};
let saved;
global.Blob=class {constructor(parts){saved=parts.join("");}};
global.URL={createObjectURL:()=>"blob:offline",revokeObjectURL:()=>{}};
"""
    path = tmp_path / "export.js"
    path.write_text(
        harness
        + script
        + """
const radio=nodes.find(n=>n.tag==="input" && n.value==="added_correctly");
radio.events.change();
ids["add-export"].events.click();
process.stdout.write(saved);
""",
        encoding="utf-8",
    )
    result = subprocess.run(
        [str(Path(node).resolve()), str(path)],
        capture_output=True,
        text=True,
        # Bound a hung Node process without timing cold startup on shared CI runners.
        timeout=120,
        check=True,
    )
    rows = json.loads(result.stdout)
    export.write_text(json.dumps(rows), encoding="utf-8")
    audit = a.verify_add_reviews(
        tmp_path,
        manifest,
        export,
        binding_dir=manifest.parent / "add-display-bindings",
        confidence_alpha=0.05,
        false_pass_target_rate=0.05,
    )
    assert audit["human_correct"] == 1 and audit["cases"][0]["rater_id"] == "rater"


@settings(max_examples=25, derandomize=True, database=None)
@given(st.text(min_size=1).filter(lambda s: bool(s.strip())))
def test_add_evidence_hash_binding_property(text):
    inputs = {"added_object_text": text, "target_count": 1}
    assert a.evidence_hash(inputs) != a.evidence_hash({**inputs, "target_count": 2})
    assert a.evidence_hash(inputs) == a.evidence_hash(dict(reversed(list(inputs.items()))))


def test_configured_sixty_prompt_label_join(tmp_path):
    import yaml

    # The configured file (.tmp/pm-input/E2E_PROMPTS.json) is private and untracked, so the
    # test binds a synthetic 60-row set through the same file, hash and count fields.
    raw = yaml.safe_load(
        (REPO / "configs/evaluation/r3-e2e-collector.example.yaml").read_text(encoding="utf-8")
    )
    synthetic = [
        {
            "id": f"synthetic-{n:02d}",
            "prompt": f"Synthetic prompt {n}.",
            "needs_reference": n % 3 == 0,
            "reference_queries": ["synthetic query"] if n % 3 == 0 else [],
            "checkable_requirements": [f"requirement {n}.1", f"requirement {n}.2"],
            "classes": [],
            "preferred_edit_scope": "global" if n % 4 == 0 else "local",
        }
        for n in range(60)
    ]
    prompt_path = tmp_path / "prompts.json"
    prompt_path.write_text(json.dumps(synthetic), encoding="utf-8")
    raw["prompt_set"] = {
        "file": "prompts.json",
        "sha256": hashlib.sha256(prompt_path.read_bytes()).hexdigest(),
        "expected_count": 60,
    }
    cfg = EvaluationConfig.model_validate(raw)
    rows = configured_prompts(tmp_path, cfg.prompt_set)
    assert len(rows) == 60
    source = tmp_path / "source.png"
    candidate = tmp_path / "candidate.png"
    Image.new("RGB", (8, 8), "red").save(source)
    Image.new("RGB", (8, 8), "blue").save(candidate)
    manifest_rows = [
        {
            "case_id": r["id"],
            "original_prompt": r["prompt"],
            "checkable_requirements": r["checkable_requirements"],
            "edit_scope": r["preferred_edit_scope"],
            "generation_image_path": str(source),
            "corrected_image_path": str(candidate),
            "needs_reference": r["needs_reference"],
            "reference_images": [
                {"path": str(source), "license": "CC-BY-SA-4.0", "attribution": "Synthetic author"}
            ]
            if r["needs_reference"]
            else [],
        }
        for r in rows
    ]
    manifest = tmp_path / "manifest.json"
    manifest.write_text(json.dumps(manifest_rows), encoding="utf-8")
    add_manifest, add_export, _, _ = add_fixture(tmp_path)
    raw["add_review"].update(manifest_file=str(add_manifest), export_file=str(add_export))
    cfg = EvaluationConfig.model_validate(raw)
    html, keypath = g.generate_label_page(
        manifest,
        205,
        tmp_path / "page",
        root_dir=tmp_path,
        key_dir=tmp_path / "key",
        evaluation_config=cfg,
        add_manifest_path=add_manifest,
    )
    assert 'id="add-review"' in html.read_text(encoding="utf-8")
    assert "Case 1 of 60" in html.read_text(encoding="utf-8")
    key = json.loads(keypath.read_text(encoding="utf-8"))
    assert key["prompt_set"] == cfg.prompt_set.model_dump()
    response = {
        "seed": 205,
        "page_version": "1.0.0",
        "display_digest": key["display_evidence"]["digest"],
        "timestamp": "2026-10-09T00:00:00Z",
        "rater_id": "user",
        "responses": [
            {
                "case_id": r["id"],
                "ratings_a": {
                    "requirements": ["satisfied"] * len(r["checkable_requirements"]),
                    "artefact": "none",
                    "usable": "usable",
                },
                "ratings_b": {
                    "requirements": ["satisfied"] * len(r["checkable_requirements"]),
                    "artefact": "none",
                    "usable": "usable",
                },
                "exterior_preservation": "not_applicable"
                if r["preferred_edit_scope"] == "global"
                else "preserved",
            }
            for r in rows
        ],
    }
    ratings = tmp_path / "ratings.json"
    ratings.write_text(json.dumps(response), encoding="utf-8")
    result, _report = u.unblind_and_evaluate(
        ratings,
        keypath,
        prompt_path,
        root_dir=tmp_path,
        evaluation_config=cfg,
        include_add_review=True,
        confidence_alpha=0.05,
        metric_targets=metric_targets(),
    )
    assert result["metrics"]["r_usable_e2e"]["n"] == 60
    assert result["add_audit"]["completed_unverified"] == 1
    key["prompt_set"]["sha256"] = "0" * 64
    keypath.write_text(json.dumps(key), encoding="utf-8")
    with pytest.raises(u.ValidationError, match="binding"):
        u.unblind_and_evaluate(
            ratings,
            keypath,
            prompt_path,
            root_dir=tmp_path,
            evaluation_config=cfg,
            confidence_alpha=0.05,
            metric_targets=metric_targets(),
        )
    manifest_rows[0]["checkable_requirements"] = ["unapproved requirement"]
    manifest.write_text(json.dumps(manifest_rows), encoding="utf-8")
    with pytest.raises(ValueError, match="requirements"):
        g.generate_label_page(
            manifest,
            205,
            tmp_path / "other-page",
            root_dir=tmp_path,
            key_dir=tmp_path / "other-key",
            evaluation_config=cfg,
        )
