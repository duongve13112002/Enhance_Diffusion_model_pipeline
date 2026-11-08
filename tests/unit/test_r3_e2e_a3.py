"""Tracked a3 regressions derived from every retained Sol probe; synthetic only."""

import hashlib
import json
import socket
from pathlib import Path

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st
from PIL import Image
from test_r3_e2e_add_review import add_fixture
from test_r3_e2e_collector import (
    ClaudeDouble,
    ReplayClient,
    claude_resolved,
    commons,
    config,
    prompts,
    reviewed_assets,
)

from scripts.r3_e2e import add_review as a
from scripts.r3_e2e import collect_references as c
from scripts.r3_e2e import generate_label_page as g
from scripts.r3_e2e import review_references as r
from scripts.r3_e2e import unblind_e2e_results as u
from scripts.r3_e2e.tool_config import project_path


@pytest.fixture(autouse=True)
def offline(monkeypatch):
    def forbidden(*args, **kwargs):
        raise AssertionError("Reviewer forbids real network")

    monkeypatch.setattr(socket, "getaddrinfo", forbidden)
    monkeypatch.setattr(socket, "create_connection", forbidden)
    monkeypatch.setattr(c.OfficialClient, "_exchange", forbidden)


@pytest.mark.parametrize("machine", [None, "cc-by-nc-4.0", "pd", "cc-by-sa-4.0"])
def test_machine_license_is_required_and_reconciled(tmp_path, machine):
    page = commons()
    page["imageinfo"][0]["extmetadata"].pop("License", None)
    if machine is not None:
        page["imageinfo"][0]["extmetadata"]["License"] = {"value": machine}
    # Display fields remain BY 4.0, including the deed and UsageTerms.
    report = c.collect(tmp_path, config().collector, prompts(), ReplayClient(records=[page]))
    assert report["total_images"] == 0, (machine, report["total_images"])


def test_lock_write_obeys_cap(tmp_path, monkeypatch):
    cfg = config().collector.model_copy(update={"max_total_bytes": 1})
    observed = []
    original = c.cached_assets

    def measured(root, output, settings):
        observed.append(c.storage_bytes(root, [output]))
        return original(root, output, settings)

    monkeypatch.setattr(c, "cached_assets", measured)
    with pytest.raises(ValueError, match="total_byte_cap_exceeded"):
        c.collect(tmp_path, cfg, prompts(), ReplayClient())
    assert max(observed) <= cfg.max_total_bytes, observed


@pytest.mark.asyncio
async def test_approved_hit_count_is_unique_per_concept(tmp_path):
    cfg, _ = reviewed_assets(tmp_path)
    await r.review(
        tmp_path, cfg, prompts(), claude_resolved(cfg), lambda _: ClaudeDouble(), lambda _: 1
    )
    r.promote(tmp_path, cfg)
    cfg = cfg.model_copy(
        update={
            "collector": cfg.collector.model_copy(
                update={
                    "per_concept_limit": 3,
                    "total_limit": 10,
                }
            )
        }
    )
    rows = prompts()
    rows[0].update(id="new-concept", reference_queries=["one", "two", "three"])
    replay = ReplayClient(
        records=[commons(url="https://upload.wikimedia.org/wikipedia/commons/a/ab/0.png")]
    )
    report = c.collect(tmp_path, cfg.collector, rows, replay, cfg.review.approved_directory)
    assert report["total_images"] == 1
    assert replay.downloads == 0
    assert report["concepts"][0]["count"] == 1, report["concepts"][0]


def test_add_verifier_rejects_changed_display_pixels(tmp_path):
    manifest, export, _, _ = add_fixture(tmp_path)
    output = manifest.parent / "page"
    g.generate_add_page(
        tmp_path, manifest, output, binding_dir=manifest.parent / "add-display-bindings"
    )
    receipt = next(
        json.loads(path.read_text(encoding="utf-8"))
        for path in (manifest.parent / "add-display-bindings").glob("*.json")
        if json.loads(path.read_text(encoding="utf-8"))["page"].endswith("/page/index.html")
    )
    rows = json.loads(export.read_text(encoding="utf-8"))
    rows[0]["binding_id"] = receipt["binding_id"]
    export.write_text(json.dumps(rows), encoding="utf-8")
    Image.new("RGB", (8, 8), "green").save(output / "assets/add_000_candidate.png")
    with pytest.raises(ValueError):
        a.verify_add_reviews(
            tmp_path,
            manifest,
            export,
            binding_dir=manifest.parent / "add-display-bindings",
            confidence_alpha=0.05,
            false_pass_target_rate=0.05,
        )


def test_add_model_identity_is_hidden(tmp_path):
    manifest, _, cases, _ = add_fixture(tmp_path)
    cases[0]["case_id"] = "case-FLUX.2-vs-Gemini"
    cases[0]["unverifiable_reasons"] = ["FLUX.2 verifier unqualified"]
    cases[0]["evidence_hash"] = a.evidence_hash(cases[0])
    manifest.write_text(json.dumps(cases), encoding="utf-8")
    output = manifest.parent / "page"
    html = g.generate_add_page(
        tmp_path, manifest, output, binding_dir=manifest.parent / "add-display-bindings"
    ).read_text(encoding="utf-8")
    assert "FLUX.2" not in html and "Gemini" not in html


@pytest.mark.parametrize(
    "name", ["CON", "NUL", "aux.txt", "COM1", "LPT1.png", "../escape", "name.", "name ", "a:b"]
)
def test_path_refuses_reserved_and_traversal(tmp_path, name):
    with pytest.raises((ValueError, OSError)):
        project_path(tmp_path, Path("data/private/r3-e2e") / name)


@pytest.mark.parametrize(
    "url",
    [
        "https://api.openverse.org.evil.test/v1/images/",
        "https://commons.wikimedia.org@evil.test/w/api.php",
        "http://commons.wikimedia.org/w/api.php",
        "https://upload.wikimedia.org:444/x",
    ],
)
def test_fake_transport_not_reached_for_bad_url(url):
    seen = []

    def exchange(*args) -> tuple[int, dict[str, str], bytes]:
        seen.append(args)
        return 200, {}, b""

    client = c.OfficialClient(config().collector, exchange=exchange)
    with pytest.raises(ValueError):
        client.get(url, image="upload" in url)
    assert not seen


def test_configured_license_subset_enforced():
    cfg = config().collector.model_copy(update={"accepted_licenses": ["CC0-1.0"]})
    with pytest.raises(ValueError, match="license_not_configured"):
        c.commons_candidate(commons(), cfg)


def test_private_area_containment_enforced(tmp_path):
    with pytest.raises(ValueError, match="outside_private_area"):
        project_path(tmp_path, "data/public/asset.png", area=Path("data/private/r3-e2e"))


@pytest.mark.asyncio
async def test_promotion_rejects_new_unreviewed_concept(tmp_path):
    cfg, assets = reviewed_assets(tmp_path)
    await r.review(
        tmp_path, cfg, prompts(), claude_resolved(cfg), lambda _: ClaudeDouble(), lambda _: 1
    )
    digest = next(iter(assets))
    rows = prompts()
    rows[0]["id"] = "new-concept"
    replay = ReplayClient(
        records=[commons(url="https://upload.wikimedia.org/wikipedia/commons/a/ab/0.png")]
    )
    c.collect(tmp_path, cfg.collector, rows, replay, cfg.review.approved_directory)
    manifest = c.cached_assets(tmp_path, tmp_path / cfg.collector.output_directory, cfg.collector)[
        digest
    ]
    assert "new-concept" in manifest.prompt_ids_requested
    with pytest.raises(ValueError):
        r.promote(tmp_path, cfg)


@pytest.mark.parametrize(
    "field,value",
    [
        ("License", "cc-by-nd-4.0"),
        ("License", "pdm"),
        ("License", "cc0"),
        ("License", "<b>cc-by-4.0</b>"),
        ("License", "cc-by-4.0|cc-by-sa-4.0"),
        ("LicenseShortName", "CC BY-SA 4.0"),
        ("LicenseShortName", "<b>CC BY 4.0</b>"),
        ("UsageTerms", "Creative Commons Attribution-Share Alike"),
        ("Copyrighted", "False"),
        ("AttributionRequired", "False"),
        ("NonFree", "True"),
        ("NonFree", "unknown"),
        ("Restrictions", "other"),
        ("Permission", "additional terms"),
        ("DeletionReason", "disputed"),
        ("LicenseExtra", "CC0"),
        ("LicenseUrl", "https://creativecommons.org/licenses/by-sa/4.0/"),
    ],
)
def test_rights_sibling_refusal_before_binary(tmp_path, field, value):
    page = commons()
    page["imageinfo"][0]["extmetadata"][field] = {"value": value}
    client = ReplayClient(records=[page])
    report = c.collect(tmp_path, config().collector, prompts(), client)
    assert report["total_images"] == 0 and client.downloads == 0


@pytest.mark.parametrize(
    "field",
    [
        "License",
        "LicenseShortName",
        "LicenseUrl",
        "UsageTerms",
        "Copyrighted",
        "AttributionRequired",
    ],
)
def test_required_rights_fields(tmp_path, field):
    page = commons()
    del page["imageinfo"][0]["extmetadata"][field]
    client = ReplayClient(records=[page])
    assert c.collect(tmp_path, config().collector, prompts(), client)["total_images"] == 0
    assert client.downloads == 0


@settings(max_examples=80, derandomize=True, database=None)
@given(st.text(max_size=50))
def test_machine_license_property(machine):
    ext = commons()["imageinfo"][0]["extmetadata"]
    ext["License"]["value"] = machine
    if machine == "cc-by-4.0":
        assert c.commons_rights(ext)[0] == "CC-BY-4.0"
    else:
        with pytest.raises(ValueError):
            c.commons_rights(ext)


@pytest.mark.parametrize("family", ["by", "by-sa"])
@pytest.mark.parametrize("version", sorted(c.VERSIONS))
def test_machine_license_versions_local_contract(family, version):
    ext = commons()["imageinfo"][0]["extmetadata"]
    code = f"CC-{family.upper()}-{version}"
    for key, value in {
        "License": code.lower(),
        "LicenseShortName": code,
        "UsageTerms": code,
        "LicenseUrl": f"https://creativecommons.org/licenses/{family}/{version}/",
    }.items():
        ext[key] = {"value": value}
    assert c.commons_rights(ext) == (code, ext["LicenseUrl"]["value"])


def test_cc0_and_attribution_override():
    page = commons()
    ext = page["imageinfo"][0]["extmetadata"]
    for key, value in {
        "License": "cc0",
        # Documented Template:Cc-zero output (a4 research, raw source 2026-10-09).
        "LicenseShortName": "CC0",
        "UsageTerms": "Creative Commons Zero, Public Domain Dedication",
        "LicenseUrl": "http://creativecommons.org/publicdomain/zero/1.0/deed.en",
        # CommonsMetadata TemplateParser.php: 'False' only for UsageTerms 'Public domain' (a5).
        "Copyrighted": "True",
        "AttributionRequired": "false",
        "Attribution": "Custom credit",
    }.items():
        ext[key] = {"value": value}
    candidate = c.commons_candidate(page, config().collector)
    assert candidate.license == "CC0-1.0" and candidate.author_or_attribution == "Custom credit"
    assert candidate.license_evidence["extmetadata"]["License"]["value"] == "cc0"


@pytest.mark.parametrize(
    "meta",
    [{"license_url": "https://creativecommons.org/licenses/by-sa/4.0/"}, {"copyright": "reserved"}],
)
def test_openverse_conflicting_rights(meta):
    from test_r3_e2e_collector import openverse

    row = openverse()
    row["meta_data"] = meta
    with pytest.raises(ValueError):
        c.openverse_candidate(row, config().collector)


@pytest.mark.parametrize("exception", [False, True])
def test_lock_near_full_and_exception_cleanup(tmp_path, exception):
    output = tmp_path / "data/private/r3-e2e/references/quarantine"
    output.mkdir(parents=True)
    (output / "existing.bin").write_bytes(b"x" * 7)
    try:
        with c.output_lock(tmp_path, output):
            assert c.storage_bytes(tmp_path, [output]) == 7
            assert (output / ".collector.lock").stat().st_size == 0
            with (
                pytest.raises(ValueError, match="already_running"),
                c.output_lock(tmp_path, output),
            ):
                pytest.fail("second owner")
            if exception:
                raise RuntimeError("synthetic")
    except RuntimeError:
        assert exception
    assert not (output / ".collector.lock").exists()
    assert c.storage_bytes(tmp_path, [output]) == 7


@pytest.mark.asyncio
@pytest.mark.parametrize("promoted", [False, True])
@pytest.mark.parametrize(
    "field", ["concept_add", "concept_remove", "source_url", "origin", "bytes", "registry"]
)
async def test_stale_approval_sweep(tmp_path, promoted, field):
    cfg, assets = reviewed_assets(tmp_path)
    await r.review(
        tmp_path, cfg, prompts(), claude_resolved(cfg), lambda _: ClaudeDouble(), lambda _: 1
    )
    if promoted:
        r.promote(tmp_path, cfg)
    digest = next(iter(assets))
    folder = (
        tmp_path
        / (cfg.review.approved_directory if promoted else cfg.review.quarantine_directory)
        / digest
    )
    path = folder / "manifest.json"
    record_bytes = (tmp_path / cfg.review.records_file).read_bytes()
    raw = json.loads(path.read_text(encoding="utf-8"))
    if field == "concept_add":
        raw["prompt_ids_requested"].append("extra")
    elif field == "concept_remove":
        raw["prompt_ids_requested"] = ["replacement"]
    elif field == "source_url":
        raw["source_url"] += "?changed=1"
        raw["origins"][0]["source_url"] = raw["source_url"]
    elif field == "origin":
        origin = dict(raw["origins"][0])
        origin["download_url"] += "?alias=1"
        raw["origins"].append(origin)
    if field == "registry":
        (tmp_path / cfg.prompt_set.file).write_bytes(b"[]")
    else:
        path.write_text(
            json.dumps(raw) if field != "bytes" else path.read_text(encoding="utf-8") + " ",
            encoding="utf-8",
        )
    with pytest.raises(ValueError):
        r.promote(tmp_path, cfg)
    assert (tmp_path / cfg.review.records_file).read_bytes() == record_bytes
    if promoted and field != "registry":
        with pytest.raises(ValueError):
            c.collect(
                tmp_path, cfg.collector, prompts(), ReplayClient(), cfg.review.approved_directory
            )


@pytest.mark.asyncio
@pytest.mark.parametrize("alias", [False, True])
async def test_pending_approval_url_and_pixel_alias(tmp_path, alias):
    cfg, _ = reviewed_assets(tmp_path)
    await r.review(
        tmp_path, cfg, prompts(), claude_resolved(cfg), lambda _: ClaudeDouble(), lambda _: 1
    )
    rows = prompts()
    rows[0]["id"] = "extra"
    client = ReplayClient(
        records=[
            commons(
                url="https://upload.wikimedia.org/wikipedia/commons/a/ab/"
                + ("alias.png" if alias else "0.png")
            )
        ]
    )
    c.collect(tmp_path, cfg.collector, rows, client, cfg.review.approved_directory)
    with pytest.raises(ValueError, match="stale_review"):
        r.promote(tmp_path, cfg)


@settings(max_examples=40, derandomize=True, database=None)
@given(
    st.sampled_from(
        ["CON", "NUL", "AUX", "PRN"] + [f"{p}{i}" for p in ("COM", "LPT") for i in range(1, 10)]
    ),
    st.text(alphabet="abcdefghijklmnopqrstuvwxyz0123456789", max_size=10),
    st.booleans(),
)
def test_reserved_path_property(device, extension, lower):
    from test_r3_e2e_collector import REPO

    value = (device.lower() if lower else device) + "." + extension + ".png"
    for validate in (
        lambda: project_path(REPO, Path("data/private/r3-e2e") / value),
        lambda: g.validate_path_containment(REPO / "data/private/r3-e2e" / value, REPO),
    ):
        with pytest.raises(ValueError):
            validate()


@pytest.mark.parametrize("field", ["source", "candidate"])
@pytest.mark.parametrize("location", ["original", "display"])
def test_add_display_and_original_drift(tmp_path, field, location):
    manifest, export, _, _ = add_fixture(tmp_path)
    binding_dir = manifest.parent / "add-display-bindings"
    assert (
        a.verify_add_reviews(
            tmp_path,
            manifest,
            export,
            binding_dir=binding_dir,
            confidence_alpha=0.05,
            false_pass_target_rate=0.05,
        )["human_correct"]
        == 1
    )
    path = manifest.parent / (
        f"{field}.png" if location == "original" else f"fixture-page/assets/add_000_{field}.png"
    )
    Image.new("RGB", (8, 8), "green").save(path)
    with pytest.raises(ValueError, match="pixel_hash"):
        a.verify_add_reviews(
            tmp_path,
            manifest,
            export,
            binding_dir=binding_dir,
            confidence_alpha=0.05,
            false_pass_target_rate=0.05,
        )


@pytest.mark.parametrize(
    "value",
    [
        {"host": "FLUX"},
        {"region": "center", "model": "Gemini"},
        {"box": [0, 0, 1, "Gemini"]},
        "FLUX verifier",
        {"region": {"model": "Gemini"}},
    ],
)
def test_unprojectable_placement_refuses(tmp_path, value):
    manifest, _, cases, _ = add_fixture(tmp_path)
    cases[0]["target_placement"] = value
    cases[0]["evidence_hash"] = a.evidence_hash(cases[0])
    manifest.write_text(json.dumps(cases), encoding="utf-8")
    with pytest.raises((ValueError, TypeError)):
        g.generate_add_page(
            tmp_path, manifest, tmp_path / "page", binding_dir=manifest.parent / "bindings"
        )
    assert not (tmp_path / "page").exists()


def test_binding_configuration_missing_override_and_overlap(tmp_path):
    from scripts.r3_e2e.tool_config import EvaluationConfig

    raw = config().model_dump()
    del raw["add_review"]["binding_directory"]
    with pytest.raises(ValueError):
        EvaluationConfig.model_validate(raw)
    raw["add_review"]["binding_directory"] = "data/private/r3-e2e/custom-bindings"
    cfg = EvaluationConfig.model_validate(raw)
    cfg.validate_paths(tmp_path)
    manifest, export, _, _ = add_fixture(tmp_path)
    g.generate_add_page(
        tmp_path,
        manifest,
        tmp_path / "custom-page",
        binding_dir=tmp_path / cfg.add_review.binding_directory,
    )
    receipt = next((tmp_path / cfg.add_review.binding_directory).glob("*.json"))
    rows = json.loads(export.read_text(encoding="utf-8"))
    rows[0]["binding_id"] = receipt.stem
    export.write_text(json.dumps(rows), encoding="utf-8")
    assert (
        a.verify_add_reviews(
            tmp_path,
            manifest,
            export,
            binding_dir=tmp_path / cfg.add_review.binding_directory,
            confidence_alpha=0.05,
            false_pass_target_rate=0.05,
        )["human_correct"]
        == 1
    )
    raw["add_review"]["binding_directory"] = raw["add_review"]["page_directory"] + "/keys"
    with pytest.raises(ValueError):
        EvaluationConfig.model_validate(raw).validate_paths(tmp_path)


def test_ready_client_reaches_labelled_transport_double(monkeypatch):
    from scripts.r3_e2e.tool_config import CollectorConfig

    raw = config().collector.model_dump()
    raw["user_agent"] = "ReviewTool/1.0 (https://contact.invalid/operator)"
    # PM readiness decision supersedes the old blanket refusal; no real exchange.
    monkeypatch.setattr(c.OfficialClient, "_exchange", lambda *args: (200, {}, b"fixture"))
    assert c.OfficialClient(CollectorConfig.model_validate(raw)).get(
        "https://commons.wikimedia.org/w/api.php"
    ) == ({}, b"fixture")


def integrated_page(root, manifest):
    """Tiny registered label page plus real integrated ADD section; no inference."""
    from scripts.r3_e2e.tool_config import EvaluationConfig

    rows = [
        {
            "id": "private-model-case",
            "prompt": "A bell.",
            "checkable_requirements": ["One bell"],
            "preferred_edit_scope": "local",
            "needs_reference": False,
            "reference_queries": [],
        }
    ]
    payload = json.dumps(rows).encode()
    registry = root / "registry.json"
    registry.write_bytes(payload)
    raw = config().model_dump()
    raw["prompt_set"] = {
        "file": str(registry),
        "sha256": hashlib.sha256(payload).hexdigest(),
        "expected_count": 1,
    }
    cfg = EvaluationConfig.model_validate(raw)
    label = manifest.parent / "label.json"
    label.write_text(
        json.dumps(
            [
                {
                    "case_id": rows[0]["id"],
                    "original_prompt": rows[0]["prompt"],
                    "checkable_requirements": rows[0]["checkable_requirements"],
                    "edit_scope": "local",
                    "generation_image_path": "source.png",
                    "corrected_image_path": "candidate.png",
                    "hidden_arm_identity": {"model": "PrivateModel"},
                    "reason": "PrivateModel diagnostics",
                }
            ]
        ),
        encoding="utf-8",
    )
    html, key = g.generate_label_page(
        label,
        19,
        root / "integrated-page",
        root_dir=root,
        key_dir=root / "keys",
        evaluation_config=cfg,
        add_manifest_path=manifest,
    )
    return html, key, cfg, registry


@pytest.mark.parametrize("field", ["source", "candidate"])
@pytest.mark.parametrize("location", ["original", "display"])
def test_integrated_display_binding_drift(tmp_path, field, location):
    manifest, export, _, _ = add_fixture(tmp_path)
    html, _, cfg, _ = integrated_page(tmp_path, manifest)
    bindings = tmp_path / cfg.add_review.binding_directory
    receipt = next(
        json.loads(path.read_text(encoding="utf-8"))
        for path in bindings.glob("*.json")
        if json.loads(path.read_text(encoding="utf-8"))["page"].endswith(
            "integrated-page/index.html"
        )
    )
    rows = json.loads(export.read_text(encoding="utf-8"))
    rows[0]["binding_id"] = receipt["binding_id"]
    export.write_text(json.dumps(rows), encoding="utf-8")
    assert (
        a.verify_add_reviews(
            tmp_path,
            manifest,
            export,
            binding_dir=bindings,
            confidence_alpha=0.05,
            false_pass_target_rate=0.05,
        )["human_correct"]
        == 1
    )
    asset = (
        manifest.parent / f"{field}.png"
        if location == "original"
        else html.parent / f"assets/add_000_{field}.png"
    )
    Image.new("RGB", (8, 8), "green").save(asset)
    with pytest.raises(ValueError, match="pixel_hash"):
        a.verify_add_reviews(
            tmp_path,
            manifest,
            export,
            binding_dir=bindings,
            confidence_alpha=0.05,
            false_pass_target_rate=0.05,
        )


def test_label_anonymous_ids_and_private_join(tmp_path):
    manifest, _, _, _ = add_fixture(tmp_path)
    html, key_path, cfg, registry = integrated_page(tmp_path, manifest)
    content = html.read_text(encoding="utf-8")
    assert "private-model-case" not in content and "PrivateModel" not in content
    key = json.loads(key_path.read_text(encoding="utf-8"))
    display_id = key["blind_ids"]["private-model-case"]
    export = {
        "page_version": "1.0.0",
        "seed": 19,
        "timestamp": "2026-10-09T00:00:00Z",
        "rater_id": "user",
        "responses": [
            {
                "case_id": display_id,
                "ratings_a": {
                    "requirements": ["satisfied"],
                    "artefact": "none",
                    "usable": "usable",
                },
                "ratings_b": {
                    "requirements": ["satisfied"],
                    "artefact": "none",
                    "usable": "usable",
                },
                "exterior_preservation": "preserved",
            }
        ],
    }
    ratings = tmp_path / "ratings.json"
    ratings.write_text(json.dumps(export), encoding="utf-8")
    result, _ = u.unblind_and_evaluate(
        ratings, key_path, registry, root_dir=tmp_path, evaluation_config=cfg, confidence_alpha=0.05
    )
    assert result["cases"][0]["case_id"] == "private-model-case"
    assert key["hidden_arm_identity"]["private-model-case"]["model"] == "PrivateModel"


@pytest.mark.parametrize(
    "fault", ["missing", "wrong_id", "page", "manifest", "mapping", "export_id"]
)
def test_display_binding_tamper_refuses(tmp_path, fault):
    manifest, export, cases, reviews = add_fixture(tmp_path)
    directory = manifest.parent / "add-display-bindings"
    path = next(directory.glob("*.json"))
    receipt = json.loads(path.read_text(encoding="utf-8"))
    if fault == "missing":
        path.unlink()
    elif fault == "wrong_id":
        reviews[0]["binding_id"] = "0" * 32
        export.write_text(json.dumps(reviews), encoding="utf-8")
    elif fault == "export_id":
        reviews[0]["case_id"] = cases[0]["case_id"]
        export.write_text(json.dumps(reviews), encoding="utf-8")
    elif fault == "page":
        (manifest.parent / "fixture-page/index.html").write_text("different page", encoding="utf-8")
    elif fault == "manifest":
        manifest.write_text(manifest.read_text(encoding="utf-8") + " ", encoding="utf-8")
    else:
        receipt["cases"]["add_001"]["case_id"] = "different-private-case"
        path.write_text(json.dumps(receipt), encoding="utf-8")
    with pytest.raises((ValueError, OSError)):
        a.verify_add_reviews(
            tmp_path,
            manifest,
            export,
            binding_dir=directory,
            confidence_alpha=0.05,
            false_pass_target_rate=0.05,
        )


def test_page_version_cannot_carry_provenance(tmp_path):
    manifest, _, _, _ = add_fixture(tmp_path)
    with pytest.raises(ValueError, match="numeric version"):
        g.generate_label_page(
            manifest,
            19,
            tmp_path / "page",
            root_dir=tmp_path,
            key_dir=tmp_path / "keys",
            page_version="FLUX-v-Gemini",
        )


@pytest.mark.parametrize("field", ["source", "candidate"])
def test_standalone_binding_private_directory(tmp_path, field):
    manifest, _, _, _ = add_fixture(tmp_path)
    output = manifest.parent / "other-page"
    with pytest.raises(ValueError, match="not_private"):
        g.generate_add_page(tmp_path, manifest, output, binding_dir=output / field)
    assert not output.exists()


@pytest.mark.asyncio
async def test_digest_count_across_sources_pages_and_pixel_aliases(tmp_path):
    from test_r3_e2e_collector import openverse

    cfg, assets = reviewed_assets(tmp_path)
    await r.review(
        tmp_path, cfg, prompts(), claude_resolved(cfg), lambda _: ClaudeDouble(), lambda _: 1
    )
    r.promote(tmp_path, cfg)
    digest = next(iter(assets))
    original = (tmp_path / cfg.review.approved_directory / digest / "manifest.json").read_bytes()
    rows = prompts()
    rows[0].update(id="pending-concept", reference_queries=["one", "two", "three"])
    collector = cfg.collector.model_copy(
        update={"per_concept_limit": 3, "total_limit": 10, "max_pages_per_query": 2}
    )

    class AliasReplay(ReplayClient):
        def search(self, api, query, page, cursor):
            url = f"https://upload.wikimedia.org/wikipedia/commons/a/ab/{api}-{query}-{page}.png"
            if api == "wikimedia":
                return {
                    "query": {"pages": {"1": commons(url=url)}},
                    "continue": {"continue": "-||", "gsroffset": page},
                }
            record = openverse()
            record["url"] = url
            return {"results": [record], "next": "opaque"}

    report = c.collect(tmp_path, collector, rows, AliasReplay(), cfg.review.approved_directory)
    concept = report["concepts"][0]
    assert concept["count"] == 1 and concept["status"] == "incomplete"
    assert report["total_images"] == 1
    assert len(concept["approved_cache_matches"]) == 12
    assert all(hit["requires_concept_review"] for hit in concept["approved_cache_matches"])
    assert (
        tmp_path / cfg.review.approved_directory / digest / "manifest.json"
    ).read_bytes() == original


@pytest.mark.parametrize("name", ["con.any.png", "NUL", "aux.TXT", "COM9.dat", "LPT9"])
def test_unblind_reserved_path_sibling(tmp_path, name):
    with pytest.raises(ValueError, match="Reserved"):
        u.validate_path_containment(tmp_path / name, tmp_path)


def test_attribution_remains_in_content_policy_scan(tmp_path):
    page = commons()
    page["imageinfo"][0]["extmetadata"]["Attribution"] = {"value": "Visible logo"}
    client = ReplayClient(records=[page])
    assert c.collect(tmp_path, config().collector, prompts(), client)["total_images"] == 0
    assert client.downloads == 0


def test_failed_context_write_does_not_count_concept(tmp_path, monkeypatch):
    cfg, _ = reviewed_assets(tmp_path)
    original = c.atomic_json

    def fail_context(root, path, value, **kwargs):
        if path.name == "manifest.json":
            raise c.ToolError("synthetic_context_write_failure")
        original(root, path, value, **kwargs)

    monkeypatch.setattr(c, "atomic_json", fail_context)
    rows = prompts()
    rows[0]["id"] = "pending"
    report = c.collect(
        tmp_path,
        cfg.collector,
        rows,
        ReplayClient(
            records=[commons(url="https://upload.wikimedia.org/wikipedia/commons/a/ab/0.png")]
        ),
    )
    assert report["concepts"][0]["count"] == 0
    assert report["concepts"][0]["status"] == "incomplete"
