"""COLLECTOR a8: export of the approved references as a knowledge-v1 import package.

Fixtures are tiny synthetic PNGs and a store promoted through the labelled agent-review path;
no provider, no network, no embedding service. The invariant: every exported asset grants exactly
index_text and use_as_editor_input, comes from an accepted licence with full attribution metadata,
and is bound only to the concepts its review shows.
"""

from __future__ import annotations

import json
import shutil
import sys
import zipfile
from datetime import UTC, datetime
from pathlib import Path
from types import SimpleNamespace
from typing import Any
from urllib.parse import urlsplit

import pytest
import yaml
from hypothesis import given, settings
from hypothesis import strategies as st
from test_r3_e2e_collector import EXAMPLE, REPO, prompts, reviewed_assets
from test_r3_e2e_collector_a7 import LABEL, NOW, agent_config, verdict, write_inputs

from image_correction import knowledge_index
from image_correction.knowledge_contracts import (
    ApplicabilityPayload,
    AssertionPayload,
    AssetPayload,
    ConceptPayload,
    ProvenanceActivityPayload,
    PublisherPayload,
    RightsPolicyPayload,
)
from image_correction.knowledge_import import KnowledgeImportLimits, KnowledgeImportValidator
from image_correction.references import ReferenceRole, RightsAction, RightsDecision
from scripts.r3_e2e import knowledge_export as k
from scripts.r3_e2e import review_references as r
from scripts.r3_e2e.tool_config import EvaluationConfig, KnowledgeExportConfig, ToolError
from tests.support.reference_model import model_session

DEV_PROFILE = REPO / "configs/dev.yaml"
PACKAGE_JSONL = "data/private/r3-e2e/knowledge-import/knowledge-import.jsonl"


def promoted_store(root: Path) -> tuple[EvaluationConfig, str]:
    cfg, assets = reviewed_assets(root, 1)
    digest = next(iter(assets))
    acfg = agent_config(cfg, "agent")
    write_inputs(root, acfg, [verdict(digest)])
    r.bound_selection(
        root,
        acfg,
        r.cached_assets(
            root,
            root / cfg.review.quarantine_directory,
            cfg.collector,
            rights_model=model_session(),
        ),
        prompts(),
        persist=True,
        rights_model=model_session(),
    )
    r.promote_agent_review(root, acfg, rights_model=model_session())
    (root / "configs").mkdir(exist_ok=True)
    shutil.copy(DEV_PROFILE, root / "configs/dev.yaml")
    return acfg, digest


@pytest.fixture(scope="module")
def store(tmp_path_factory: pytest.TempPathFactory) -> Any:
    root = tmp_path_factory.mktemp("export")
    cfg, digest = promoted_store(root)
    report = k.export_knowledge(root, cfg, rights_model=model_session())
    return root, cfg, digest, report


def load_package(root: Path, cfg: EvaluationConfig) -> list[dict[str, Any]]:
    assert cfg.knowledge_export is not None
    text = (root / cfg.knowledge_export.jsonl_file).read_text(encoding="ascii")
    return [json.loads(line) for line in text.splitlines()]


def test_export_writes_a_package_the_real_validator_accepts(store: Any) -> None:
    root, cfg, digest, report = store
    assert report["asset_records"] == 1 and report["validated_assets"] == 1
    assert report["records"] == report["validated_records"] == 9
    assert report["images_per_concept"] == {"e2e-0": 1}
    export = cfg.knowledge_export
    limits = k.knowledge_limits(root, export)
    validated = KnowledgeImportValidator(root, limits).validate(
        export.jsonl_file, export.assets_file
    )
    assert validated.jsonl_sha256 == report["jsonl_sha256"]
    assert set(validated.assets) == {f"assets/{digest}.png"}
    with zipfile.ZipFile(root / export.assets_file) as bundle:
        assert bundle.namelist() == [f"assets/{digest}.png"]
        assert (
            bundle.read(bundle.namelist()[0])
            == (root / cfg.review.approved_directory / digest / "image.png").read_bytes()
        )
    assert not list((root / export.jsonl_file).parent.glob("*.part"))


def test_rights_grant_exactly_index_text_and_editor_input(store: Any) -> None:
    root, cfg, _, _ = store
    rights = [
        r_["payload"]["rights_policy"]
        for r_ in load_package(root, cfg)
        if r_["payload"]["kind"] == "rights_policy"
    ]
    assert len(rights) == 1
    granted = {a for a, d in rights[0]["permissions"].items() if d == "granted"}
    assert granted == {RightsAction.INDEX_TEXT.value, RightsAction.USE_AS_EDITOR_INPUT.value}
    assert set(rights[0]["permissions"]) == granted
    assert rights[0]["license_id"] == "CC-BY-4.0"
    assert "Fixture author" in rights[0]["rights_holder"]
    duty = rights[0]["attribution_duties"][0]
    assert "https://creativecommons.org/licenses/by/4.0" in duty and "commons.wikimedia.org" in duty
    assert rights[0]["commercial_use_allowed"] is None


class Snapshot:
    """Labelled stand-in: the package has no provenance input versions to resolve."""

    def get_version(self, version_id: str) -> None:
        return None


def test_package_projects_into_the_index_and_binds_the_shown_concept(store: Any) -> None:
    root, cfg, digest, _ = store
    export = cfg.knowledge_export
    validated = KnowledgeImportValidator(root, k.knowledge_limits(root, export)).validate(
        export.jsonl_file, export.assets_file
    )
    documents = knowledge_index._project_snapshot(
        Snapshot(),
        validated.records,
        evaluated_at=datetime.now(UTC),
        projection="canonical_json_v1",
        rights_class_uses={},
    )
    assert [d.record_id for d in documents] == [f"asset-{digest[:12]}:illustration"]
    document = documents[0]
    assert document.candidate.reference_role is ReferenceRole.ILLUSTRATION
    assert document.evidence.subject_ids == {f"asset-{digest[:12]}", "concept-e2e-0"}
    assert document.rights_policy.decision_for(RightsAction.USE_AS_EDITOR_INPUT) is (
        RightsDecision.GRANTED
    )
    assert document.candidate.transfer_policy.allows("shape")
    assert not document.candidate.transfer_policy.allows("pose")
    # Reviewer free text and quality notes never reach the searchable text.
    assert "synthetic note" not in document.searchable_text
    assert "synthetic reason" not in document.searchable_text
    assert "Fixture author" in document.searchable_text
    kinds = {type(r_.payload) for r_ in validated.records}
    assert {AssetPayload, AssertionPayload, ConceptPayload, ApplicabilityPayload} <= kinds
    assertion = next(r_ for r_ in validated.records if isinstance(r_.payload, AssertionPayload))
    assert assertion.payload.assertion.subject_id == "concept-e2e-0"
    assert assertion.payload.assertion.object_or_value == "Basenji"


def test_provenance_carries_the_review_lineage_without_free_text(store: Any) -> None:
    root, cfg, digest, report = store
    method = next(
        r_["payload"]["method"]
        for r_ in load_package(root, cfg)
        if r_["payload"]["kind"] == "provenance_activity"
    )
    record = r.read_records(root, cfg)[digest]
    prov = record.agent_provenance
    assert prov is not None
    assert method == f"agent_review by {LABEL}; pm spot check no"
    # Hashes stay out of every embedded payload except the contract-required sha256 fields.
    embedded = json.dumps(
        [r_["payload"] for r_ in load_package(root, cfg) if r_["payload"]["kind"] != "asset"]
    )
    assert prov.verdict_sha256 not in embedded and prov.batch_sha256 not in embedded
    row = report["provenance"][0]
    assert (row["sha256"], row["id_key"]) == (digest, digest[:12])
    assert row["verdict_sha256"] == prov.verdict_sha256
    assert row["batch_sha256"] == prov.batch_sha256
    assert row["verdict_file"] == prov.verdict_file


def test_export_is_reproducible_for_the_same_input(store: Any) -> None:
    root, cfg, _, report = store
    again = k.export_knowledge(root, cfg, rights_model=model_session())
    assert (again["jsonl_sha256"], again["archive_sha256"]) == (
        report["jsonl_sha256"],
        report["archive_sha256"],
    )


def test_export_without_the_block_is_refused(store: Any) -> None:
    root, cfg, _, _ = store
    with pytest.raises(ToolError, match="knowledge_export_not_configured"):
        k.export_knowledge(
            root, cfg.model_copy(update={"knowledge_export": None}), rights_model=model_session()
        )


def with_export(cfg: EvaluationConfig, **changes: Any) -> EvaluationConfig:
    assert cfg.knowledge_export is not None
    return cfg.model_copy(
        update={"knowledge_export": cfg.knowledge_export.model_copy(update=changes)}
    )


@pytest.mark.parametrize(
    ("changes", "match"),
    [
        ({"accepted_licenses": ["CC0-1.0"]}, "export_license_not_accepted"),
        ({"publisher_hosts": {"other.example": "wikimedia"}}, "export_publisher_unmapped"),
        ({"publisher_hosts": {"commons.wikimedia.org": "gone"}}, "export_publisher_unmapped"),
    ],
)
def test_licence_and_publisher_outside_the_configuration_are_refused(
    store: Any, changes: dict[str, Any], match: str, tmp_path: Path
) -> None:
    root, cfg, _, _ = store
    with pytest.raises(ToolError, match=match):
        k.export_knowledge(root, with_export(cfg, **changes), rights_model=model_session())


def test_tampered_approved_bytes_fail_closed(tmp_path: Path) -> None:
    cfg, digest = promoted_store(tmp_path)
    image = tmp_path / cfg.review.approved_directory / digest / "image.png"
    image.write_bytes(image.read_bytes() + b"\x00")
    with pytest.raises(ToolError):
        k.export_knowledge(tmp_path, cfg, rights_model=model_session())
    assert not (tmp_path / cfg.knowledge_export.jsonl_file).exists()


def test_validator_limits_come_from_the_configured_profile(tmp_path: Path) -> None:
    cfg, _ = promoted_store(tmp_path)
    profile = (tmp_path / "configs/dev.yaml").read_text(encoding="utf-8")
    assert "    max_records: 1000\n" in profile
    (tmp_path / "configs/dev.yaml").write_text(
        profile.replace("    max_records: 1000\n", "    max_records: 3\n", 1), encoding="utf-8"
    )
    with pytest.raises(ToolError, match="knowledge_import_validation_failed"):
        k.export_knowledge(tmp_path, cfg, rights_model=model_session())
    assert not (tmp_path / cfg.knowledge_export.jsonl_file).exists()
    assert not list((tmp_path / cfg.knowledge_export.jsonl_file).parent.glob("*.part"))


@pytest.mark.parametrize(
    "shown", [{}, {"e2e-9": ["Basenji"]}, {"e2e-0": ["Not configured"]}, {"e2e-0": []}]
)
def test_concepts_must_be_configured_queries(store: Any, shown: dict[str, list[str]]) -> None:
    root, cfg, _, _ = store
    with pytest.raises(ToolError, match="export_concept_unbound"):
        k.concept_texts(root, cfg, shown)
    assert k.concept_texts(root, cfg, {"e2e-0": ["Basenji"]}) == {"e2e-0": ["Basenji"]}


def test_export_mode_through_main_prints_the_report(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr(r, "load_session", lambda *_: model_session())
    cfg, _ = promoted_store(tmp_path)
    raw = yaml.safe_load(EXAMPLE.read_text(encoding="utf-8"))
    raw.update(prompt_set=cfg.prompt_set.model_dump())
    raw["review"].update(batch_size=1, max_claude_calls=1)
    (tmp_path / "configs/evaluation").mkdir(parents=True)
    (tmp_path / "configs/evaluation/export.yaml").write_text(yaml.safe_dump(raw), encoding="utf-8")
    argv = [
        "review_references.py",
        "export-knowledge",
        "--project-root",
        str(tmp_path),
        "--config",
        "configs/evaluation/export.yaml",
        "--rights-model-config",
        "fixture-model",
    ]
    monkeypatch.setattr(sys, "argv", argv)
    assert r.main() == 0
    assert json.loads(capsys.readouterr().out)["validated_assets"] == 1
    monkeypatch.setattr(sys, "argv", [*argv, "--dry-run", "--rights-model-config", "fixture-model"])
    assert r.main() != 0


def fixture_manifest(**changes: Any) -> Any:
    fields: dict[str, Any] = {
        "api": "wikimedia",
        "license": "CC-BY-4.0",
        "license_url": "https://creativecommons.org/licenses/by/4.0",
        "source_url": "https://commons.wikimedia.org/wiki/File:Dog.png",
        "author_or_attribution": "Fixture author",
    }
    fields.update(changes)
    return SimpleNamespace(**fields)


def fixture_review(sha: str, concepts: dict[str, list[str]]) -> r.ReviewRecord:
    return r.ReviewRecord(
        sha256=sha,
        manifest_sha256="3" * 64,
        context_sha256="4" * 64,
        concepts=concepts,
        decision="approved",
        reviewer="fixture reviewer",
        reason="synthetic",
        timestamp=NOW,
    )


def export_settings() -> KnowledgeExportConfig:
    raw = yaml.safe_load(EXAMPLE.read_text(encoding="utf-8"))
    return KnowledgeExportConfig.model_validate(raw["knowledge_export"])


CONCEPT_IDS = st.sampled_from(["e2e-1", "e2e-2", "e2e-3"])
LICENSES = st.sampled_from(
    ["CC-BY-4.0", "CC-BY-SA-4.0", "CC0-1.0"] * 3 + ["CC-BY-NC-4.0", "GPL-3.0", ""]
)
CREATORS = st.sampled_from(["Fixture author"] * 6 + ["", "  ", "<a>Markup</a>"])


@settings(max_examples=150, deadline=None, derandomize=True)
@given(
    licence=LICENSES,
    creator=CREATORS,
    url=st.sampled_from(["https://creativecommons.org/licenses/by/4.0"] * 6 + ["", " "]),
    source=st.sampled_from(["https://commons.wikimedia.org/wiki/File:Dog.png"] * 6 + ["", " "]),
    concepts=st.sets(CONCEPT_IDS, min_size=1),
    host=st.sampled_from(["commons.wikimedia.org"] * 4 + ["www.flickr.com", "example.org"]),
)
def test_rights_and_concept_binding_invariant(
    licence: str, creator: str, url: str, source: str, concepts: set[str], host: str
) -> None:
    config = export_settings()
    sha = "a" * 64
    shown = {c: [f"{c} query"] for c in concepts}
    manifest = fixture_manifest(
        license=licence,
        author_or_attribution=creator,
        license_url=url,
        source_url=source.replace("commons.wikimedia.org", host),
    )
    mapped = urlsplit(manifest.source_url).hostname in config.publisher_hosts
    try:
        records = k.build_records(
            config,
            {sha: manifest},
            {sha: fixture_review(sha, shown)},
            {c: [f"{c} query"] for c in concepts},
            {sha: "image/png"},
        )
    except (ToolError, ValueError):
        # Refused: an unaccepted licence, missing metadata or an unmapped API never exports.
        assert (
            licence not in config.accepted_licenses
            or not creator.strip()
            or "<" in creator
            or not url.strip()
            or not source.strip()
            or not mapped
        )
        return
    assert licence in config.accepted_licenses and mapped
    assert creator.strip() and "<" not in creator and url.strip() and source.strip()
    rights = [r_.payload for r_ in records if isinstance(r_.payload, RightsPolicyPayload)]
    assert len(rights) == 1
    policy = rights[0].rights_policy
    assert policy.license_id == licence
    # A ShareAlike licence records the obligation as a duty entry, never as an extra grant.
    assert (len(policy.attribution_duties) == 2) == ("-SA-" in licence)
    assert all("ShareAlike" in d for d in policy.attribution_duties[1:])
    assert {a for a, d in policy.permissions.items() if d is RightsDecision.GRANTED} == set(
        k.GRANTED_ACTIONS
    )
    assert set(policy.permissions) == set(k.GRANTED_ACTIONS)
    assertions = [
        r_.payload.assertion for r_ in records if isinstance(r_.payload, AssertionPayload)
    ]
    assert {a.subject_id for a in assertions} == {f"concept-{c}" for c in concepts}
    concept_ids = {
        r_.payload.concept.concept_id for r_ in records if isinstance(r_.payload, ConceptPayload)
    }
    assert concept_ids == {f"concept-{c}" for c in concepts}
    asset = next(r_.payload for r_ in records if isinstance(r_.payload, AssetPayload))
    assert set(asset.asset.assertion_ids) == {a.assertion_id for a in assertions}


def example_with(**changes: Any) -> dict[str, Any]:
    raw = yaml.safe_load(EXAMPLE.read_text(encoding="utf-8"))
    raw["knowledge_export"] = {**raw["knowledge_export"], **changes}
    return raw


def test_example_declares_the_knowledge_export_block() -> None:
    cfg = EvaluationConfig.model_validate(example_with())
    assert cfg.knowledge_export is not None
    assert cfg.knowledge_export.reference_role == "illustration"
    assert "wikimedia" in cfg.knowledge_export.publishers
    assert cfg.knowledge_export.publisher_hosts == {"commons.wikimedia.org": "wikimedia"}
    assert cfg.knowledge_export.user_reviewer_id != cfg.knowledge_export.reviewer_id


OVERRIDES = {
    "knowledge_profile": "configs/other.yaml",
    "jsonl_file": "data/private/r3-e2e/other/pkg.jsonl",
    "assets_file": "data/private/r3-e2e/other/pkg.zip",
    "report_file": "data/private/r3-e2e/other/report.json",
    "accepted_licenses": ["CC-BY-4.0"],
    "publishers": {"flickr": "Flickr"},
    "publisher_hosts": {"www.flickr.com": "flickr"},
    "authority_tier": "other_tier",
    "curator_id": "other-curator",
    "reviewer_id": "other-reviewer",
    "user_reviewer_id": "other-user",
    "reference_role": "identity_reference",
    "assertion_status": "expert_curated",
    "allowed_transfer_properties": ["silhouette"],
}


@pytest.mark.parametrize(("field", "value"), OVERRIDES.items())
def test_knowledge_export_override(tmp_path: Path, field: str, value: Any) -> None:
    # Hosts must name a listed publisher, so the two mappings are overridden together.
    paired = {
        "publishers": {"publisher_hosts": {"www.flickr.com": "flickr"}},
        "publisher_hosts": {"publishers": {"flickr": "Flickr"}},
    }.get(field, {})
    cfg = EvaluationConfig.model_validate(example_with(**{field: value}, **paired))
    cfg.validate_paths(tmp_path)
    assert getattr(cfg.knowledge_export, field) == value


def test_overrides_change_the_exported_records(tmp_path: Path) -> None:
    settings_ = KnowledgeExportConfig.model_validate(example_with(**OVERRIDES)["knowledge_export"])
    sha = "b" * 64
    records = k.build_records(
        settings_.model_copy(
            update={
                "accepted_licenses": ["CC-BY-4.0"],
                "publishers": {"wikimedia": "Other"},
                "publisher_hosts": {"commons.wikimedia.org": "wikimedia"},
            }
        ),
        {sha: fixture_manifest()},
        {sha: fixture_review(sha, {"e2e-1": ["q"]})},
        {"e2e-1": ["q"]},
        {sha: "image/jpeg"},
    )
    by_kind = {type(r_.payload).__name__: r_ for r_ in records}
    assert by_kind["AssetPayload"].payload.bundle_path == f"assets/{sha}.jpg"
    assert by_kind["AssetPayload"].payload.asset.asset_id == f"asset-{sha[:12]}"
    assert by_kind["AssetPayload"].payload.asset.roles == (ReferenceRole.IDENTITY_REFERENCE,)
    assert by_kind["PublisherPayload"].payload.name == "Other"
    assert by_kind["PublisherPayload"].payload.authority_tier == "other_tier"
    assert by_kind["TransferPolicyPayload"].payload.transfer_policy.allowed_properties == {
        "silhouette"
    }
    assertion = by_kind["AssertionPayload"].payload.assertion
    assert (assertion.status.value, assertion.asserted_by) == ("expert_curated", "other-curator")
    assert by_kind["AssetPayload"].created_by == "other-curator"
    assert by_kind["AssetPayload"].review.reviewed_by == "other-reviewer"


@pytest.mark.parametrize("field", OVERRIDES)
def test_knowledge_export_field_is_required_and_typed(field: str) -> None:
    raw = example_with()
    del raw["knowledge_export"][field]
    with pytest.raises(ValueError):
        EvaluationConfig.model_validate(raw)
    with pytest.raises(ValueError):
        EvaluationConfig.model_validate(example_with(**{field: None}))


@pytest.mark.parametrize(
    "changes",
    [
        {"accepted_licenses": []},
        {"accepted_licenses": ["CC-BY-4.0", "CC-BY-4.0"]},
        {"accepted_licenses": [" CC-BY-4.0"]},
        {"publishers": {}},
        {"publishers": {"bad id": "Name"}},
        {"publishers": {"wikimedia": " "}},
        {"publisher_hosts": {}},
        {"publisher_hosts": {"Commons.Wikimedia.org": "wikimedia"}},
        {"publisher_hosts": {"commons.wikimedia.org/path": "wikimedia"}},
        {"publisher_hosts": {"commons.wikimedia.org": "unlisted"}},
        {"user_reviewer_id": "claude-haiku-5-5-agent-review"},
        {"user_reviewer_id": "has space"},
        {"authority_tier": ""},
        {"curator_id": "has space"},
        {"reviewer_id": ""},
        {"reference_role": "not_a_role"},
        {"reference_role": "negative_example"},
        {"reference_role": "verification_only"},
        {"assertion_status": "unverified"},
        {"assertion_status": "trusted"},
        {"allowed_transfer_properties": []},
        {"allowed_transfer_properties": ["shape", "shape"]},
        {"allowed_transfer_properties": ["pose"]},
        {"allowed_transfer_properties": ["shape."]},
        {"allowed_transfer_properties": ["the dog photo.png"]},
    ],
)
def test_knowledge_export_refusals(changes: dict[str, Any]) -> None:
    with pytest.raises(ValueError):
        EvaluationConfig.model_validate(example_with(**changes))


@pytest.mark.parametrize("field", ["jsonl_file", "assets_file", "report_file"])
def test_knowledge_export_outputs_must_stay_outside_the_stores(tmp_path: Path, field: str) -> None:
    raw = example_with(**{field: "data/private/r3-e2e/references/approved/out.bin"})
    with pytest.raises(ToolError):
        EvaluationConfig.model_validate(raw).validate_paths(tmp_path)


def test_knowledge_export_outputs_must_be_distinct(tmp_path: Path) -> None:
    raw = example_with(assets_file=example_with()["knowledge_export"]["jsonl_file"])
    with pytest.raises(ToolError, match="knowledge_export_overlaps_outputs"):
        EvaluationConfig.model_validate(raw).validate_paths(tmp_path)


def test_knowledge_export_block_is_optional() -> None:
    raw = yaml.safe_load(EXAMPLE.read_text(encoding="utf-8"))
    del raw["knowledge_export"]
    assert EvaluationConfig.model_validate(raw).knowledge_export is None


def test_limits_type_is_the_real_import_limits(store: Any) -> None:
    root, cfg, _, _ = store
    assert isinstance(k.knowledge_limits(root, cfg.knowledge_export), KnowledgeImportLimits)


def build_one(
    sha: str = "a" * 64, *, reviewer: str = "fixture reviewer", **manifest_changes: Any
) -> list[Any]:
    review = fixture_review(sha, {"e2e-1": ["q"]}).model_copy(update={"reviewer": reviewer})
    return k.build_records(
        export_settings(),
        {sha: fixture_manifest(**manifest_changes)},
        {sha: review},
        {"e2e-1": ["q", "q two"]},
        {sha: "image/png"},
    )


def test_ids_are_short_and_a_shared_prefix_is_refused() -> None:
    sha = "ab" * 32
    ids = {r_.record_id for r_ in build_one(sha)}
    assert f"asset-{sha[:12]}" in ids and all(sha not in i for i in ids)
    assert all(len(i) < 40 for i in ids)
    other = sha[:12] + "0" * 52
    reviews = {h: fixture_review(h, {"e2e-1": ["q"]}) for h in (sha, other)}
    with pytest.raises(ToolError, match="export_id_collision"):
        k.build_records(
            export_settings(),
            {sha: fixture_manifest(), other: fixture_manifest()},
            reviews,
            {"e2e-1": ["q"]},
            {sha: "image/png", other: "image/png"},
        )


def test_only_contract_required_fields_carry_the_digest() -> None:
    sha = "cd" * 32
    records = build_one(sha)
    plain = [r_ for r_ in records if not isinstance(r_.payload, (AssetPayload, AssertionPayload))]
    assert sha not in " ".join(json.dumps(r_.payload.model_dump(mode="json")) for r_ in plain)
    source = next(r_.payload for r_ in records if hasattr(r_.payload, "source_locator"))
    assert source.title == "Reference image of q"


def test_description_names_the_label_and_a_differing_approved_query() -> None:
    labels = {"e2e-1": "q", "e2e-2": "q"}
    text = k.reference_description({"e2e-1": ["q two"], "e2e-2": ["q"]}, labels)
    assert text == "Reference image of q (q two); q"


def test_user_approval_is_recorded_with_the_user_reviewer_id() -> None:
    config = export_settings()
    for reviewer, expected in (
        (r.USER_REVIEWER, config.user_reviewer_id),
        ("agent", config.reviewer_id),
    ):
        records = build_one(reviewer=reviewer)
        per_image = [
            x for x in records if not isinstance(x.payload, (ConceptPayload, PublisherPayload))
        ]
        assert {x.review.reviewed_by for x in per_image} == {expected}
        assertion = next(x for x in records if isinstance(x.payload, AssertionPayload))
        assert assertion.payload.assertion.reviewed_by == expected
        activity = next(x for x in records if isinstance(x.payload, ProvenanceActivityPayload))
        assert activity.payload.agent_id == config.reviewer_id


def test_user_reviewer_id_override_reaches_the_records() -> None:
    sha = "a" * 64
    review = fixture_review(sha, {"e2e-1": ["q"]}).model_copy(update={"reviewer": r.USER_REVIEWER})
    records = k.build_records(
        export_settings().model_copy(update={"user_reviewer_id": "someone-else"}),
        {sha: fixture_manifest()},
        {sha: review},
        {"e2e-1": ["q"]},
        {sha: "image/png"},
    )
    asset = next(x for x in records if isinstance(x.payload, AssetPayload))
    assert asset.review.reviewed_by == "someone-else"


def test_publisher_follows_the_source_host_not_the_discovery_api() -> None:
    records = build_one(api="openverse")
    publisher = next(x.payload for x in records if isinstance(x.payload, PublisherPayload))
    assert (publisher.publisher_id, publisher.name) == ("publisher-wikimedia", "Wikimedia Commons")
    with pytest.raises(ToolError, match="export_publisher_unmapped"):
        build_one(source_url="https://example.org/File:Dog.png")


@pytest.mark.parametrize(
    ("licence", "url", "share_alike"),
    [
        ("CC-BY-SA-4.0", "https://creativecommons.org/licenses/by-sa/4.0", True),
        ("CC-BY-SA-2.0", "https://creativecommons.org/licenses/by-sa/2.0", True),
        ("CC-BY-4.0", "https://creativecommons.org/licenses/by/4.0", False),
        ("CC0-1.0", "https://creativecommons.org/publicdomain/zero/1.0", False),
    ],
)
def test_share_alike_is_recorded_as_a_duty_without_new_grants(
    licence: str, url: str, share_alike: bool
) -> None:
    records = build_one(license=licence, license_url=url)
    policy = next(
        x.payload.rights_policy for x in records if isinstance(x.payload, RightsPolicyPayload)
    )
    duties = policy.attribution_duties
    assert ("ShareAlike" in " ".join(duties)) is share_alike
    assert len(duties) == (2 if share_alike else 1)
    if share_alike:
        assert licence in duties[1]
    assert set(policy.permissions) == set(k.GRANTED_ACTIONS)
