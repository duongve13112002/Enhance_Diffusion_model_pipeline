"""Security and boundary tests for knowledge JSONL and asset-bundle imports."""

from __future__ import annotations

import base64
import hashlib
import json
import stat
import zipfile
from datetime import UTC, datetime
from pathlib import Path

import pytest
from pydantic import ValidationError

from image_correction.knowledge_contracts import (
    ApplicabilityPayload,
    AssetPayload,
    EdgePayload,
    FacetState,
    FacetValue,
    KnowledgeDomain,
    KnowledgeLifecycleState,
    KnowledgePayload,
    KnowledgeRecord,
    PublisherPayload,
    ReviewDecision,
    ReviewState,
    RightsPolicyPayload,
    TransferPolicyPayload,
    knowledge_payload_sha256,
    payload_identity,
)
from image_correction.knowledge_import import (
    KnowledgeImportError,
    KnowledgeImportLimits,
    KnowledgeImportValidator,
)
from image_correction.references import (
    EdgeType,
    LifecycleState,
    ReferenceAsset,
    ReferenceEdge,
    ReferenceRole,
    RightsAction,
    RightsDecision,
    RightsPolicy,
    TransferPolicy,
)

NOW = datetime(2026, 9, 19, 9, 0, tzinfo=UTC)
PNG = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAIAAAACCAIAAAD91JpzAAAAEklEQVR4nGPkUbJgYGBgYgADAATGAGqWLTkE"
    "AAAAAElFTkSuQmCC"
)
PNG_ALTERNATE = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAIAAAACCAIAAAD91JpzAAAAEElEQVR4nGP8zwACTGCSAQANHQEDgslx/wAA"
    "AABJRU5ErkJggg=="
)
JPEG = base64.b64decode(
    "/9j/4AAQSkZJRgABAQAAAQABAAD/2wBDAAgGBgcGBQgHBwcJCQgKDBQNDAsLDBkSEw8UHRofHh0aHBwg"
    "JC4nICIsIxwcKDcpLDAxNDQ0Hyc5PTgyPC4zNDL/2wBDAQkJCQwLDBgNDRgyIRwhMjIyMjIyMjIyMjIy"
    "MjIyMjIyMjIyMjIyMjIyMjIyMjIyMjIyMjIyMjIyMjIyMjIyMjL/wAARCAACAAIDASIAAhEBAxEB/8QA"
    "HwAAAQUBAQEBAQEAAAAAAAAAAAECAwQFBgcICQoL/8QAtRAAAgEDAwIEAwUFBAQAAAF9AQIDAAQRBRIh"
    "MUEGE1FhByJxFDKBkaEII0KxwRVS0fAkM2JyggkKFhcYGRolJicoKSo0NTY3ODk6Q0RFRkdISUpTVFVW"
    "V1hZWmNkZWZnaGlqc3R1dnd4eXqDhIWGh4iJipKTlJWWl5iZmqKjpKWmp6ipqrKztLW2t7i5usLDxMXG"
    "x8jJytLT1NXW19jZ2uHi4+Tl5ufo6erx8vP09fb3+Pn6/8QAHwEAAwEBAQEBAQEBAQAAAAAAAAECAwQF"
    "BgcICQoL/8QAtREAAgECBAQDBAcFBAQAAQJ3AAECAxEEBSExBhJBUQdhcRMiMoEIFEKRobHBCSMzUvAV"
    "YnLRChYkNOEl8RcYGRomJygpKjU2Nzg5OkNERUZHSElKU1RVVldYWVpjZGVmZ2hpanN0dXZ3eHl6goOE"
    "hYaHiImKkpOUlZaXmJmaoqOkpaanqKmqsrO0tba3uLm6wsPExcbHyMnK0tPU1dbX2Nna4uPk5ebn6Onq"
    "8vP09fb3+Pn6/9oADAMBAAIRAxEAPwDx2iiiu04z/9k="
)
WEBP = base64.b64decode(
    "UklGRjAAAABXRUJQVlA4ICQAAABQAQCdASoCAAIAAUAmJQBOgC6gAP77LkvF3YjjJ4dVU9ffoAA="
)


def limits(**overrides: object) -> KnowledgeImportLimits:
    values: dict[str, object] = {
        "max_jsonl_bytes": 8_321,
        "max_line_bytes": 4_321,
        "max_records": 7,
        "max_archive_bytes": 5_123,
        "max_archive_members": 5,
        "max_archive_uncompressed_bytes": 2_123,
        "max_asset_bytes": 1_123,
        "max_total_asset_bytes": 1_321,
        "max_compression_ratio": 23.5,
        "max_image_pixels": 4,
        "allowed_media_types": (
            "application/json",
            "image/jpeg",
            "image/png",
            "image/webp",
            "text/plain",
        ),
    }
    values.update(overrides)
    return KnowledgeImportLimits.model_validate(values)


def approved() -> ReviewDecision:
    return ReviewDecision(
        state=ReviewState.APPROVED,
        reviewed_by="reviewer-1",
        reviewed_at=NOW,
    )


def record_for(payload: KnowledgePayload, version_id: str) -> KnowledgeRecord:
    return KnowledgeRecord(
        record_id=payload_identity(payload),
        version_id=version_id,
        domain=KnowledgeDomain.VIETNAMESE_UNIFORM,
        revision_number=1,
        revision_of=None,
        created_at=NOW,
        created_by="curator-1",
        lifecycle_state=KnowledgeLifecycleState.ACTIVE,
        review=approved(),
        payload_sha256=knowledge_payload_sha256(payload),
        payload=payload,
    )


def publisher_record() -> KnowledgeRecord:
    return record_for(
        PublisherPayload(
            publisher_id="publisher-1",
            name="Official Publisher",
            authority_tier="official",
        ),
        "publisher-v1",
    )


def asset_record(
    data: bytes = PNG,
    *,
    content_type: str = "image/png",
    bundle_path: str = "assets/example.png",
) -> KnowledgeRecord:
    digest = hashlib.sha256(data).hexdigest()
    return record_for(
        AssetPayload(
            asset=ReferenceAsset(
                asset_id="asset-1",
                version_id="asset-reference-v1",
                sha256=digest,
                content_type=content_type,
                roles=(ReferenceRole.COMPONENT_EVIDENCE,),
                rights_policy_id="rights-1",
                lifecycle_state=LifecycleState.ACTIVE,
            ),
            bundle_path=bundle_path,
            applicability_id="applicability-1",
            transfer_policy_id="transfer-1",
        ),
        "asset-v1",
    )


def asset_records(
    data: bytes = PNG,
    *,
    content_type: str = "image/png",
    bundle_path: str = "assets/example.png",
) -> tuple[KnowledgeRecord, ...]:
    applicability = record_for(
        ApplicabilityPayload(
            applicability_id="applicability-1",
            subject_id="asset-1",
            facets={"domain": FacetValue(state=FacetState.KNOWN, value="pilot")},
        ),
        "applicability-v1",
    )
    transfer = record_for(
        TransferPolicyPayload(
            transfer_policy_id="transfer-1",
            subject_id="asset-1",
            transfer_policy=TransferPolicy(allowed_properties={"geometry"}),
        ),
        "transfer-v1",
    )
    rights = record_for(
        RightsPolicyPayload(
            rights_policy=RightsPolicy(
                policy_id="rights-1",
                version_id="rights-reference-v1",
                permissions={RightsAction.STORE: RightsDecision.GRANTED},
            )
        ),
        "rights-v1",
    )
    return (
        applicability,
        transfer,
        rights,
        asset_record(
            data,
            content_type=content_type,
            bundle_path=bundle_path,
        ),
    )


def write_jsonl(path: Path, records: tuple[KnowledgeRecord, ...]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        "".join(f"{record.model_dump_json()}\n" for record in records),
        encoding="utf-8",
    )


def write_zip(path: Path, members: dict[str, bytes]) -> None:
    with zipfile.ZipFile(path, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        for name, data in members.items():
            archive.writestr(name, data)


def test_valid_import_is_bounded_hash_verified_and_does_not_activate_itself(
    project_root: Path,
    project_tmp: Path,
) -> None:
    jsonl = project_tmp / "knowledge.jsonl"
    bundle = project_tmp / "assets.zip"
    records = (publisher_record(), *asset_records())
    write_jsonl(jsonl, records)
    write_zip(bundle, {"assets/example.png": PNG})

    validated = KnowledgeImportValidator(project_root, limits()).validate(jsonl, bundle)

    assert validated.records == records
    assert validated.records[0].lifecycle_state is KnowledgeLifecycleState.ACTIVE
    assert validated.assets["assets/example.png"].data == PNG
    assert len(validated.jsonl_sha256) == 64
    assert validated.archive_sha256 is not None
    with pytest.raises(TypeError):
        validated.assets["new"] = validated.assets["assets/example.png"]  # type: ignore[index]


@pytest.mark.parametrize(
    ("content_type", "suffix", "data"),
    [
        ("application/json", "json", b'{"name":"valid","values":[1,true,null]}'),
        ("image/jpeg", "jpg", JPEG),
        ("image/png", "png", PNG),
        ("image/webp", "webp", WEBP),
        ("text/plain", "txt", "Reference text \u0111\u00e3 ki\u1ec3m tra".encode()),
    ],
)
def test_each_configured_media_type_requires_valid_structure(
    project_root: Path,
    project_tmp: Path,
    content_type: str,
    suffix: str,
    data: bytes,
) -> None:
    bundle_path = f"assets/example.{suffix}"
    jsonl = project_tmp / f"valid-{suffix}.jsonl"
    bundle = project_tmp / f"valid-{suffix}.zip"
    write_jsonl(
        jsonl,
        asset_records(data, content_type=content_type, bundle_path=bundle_path),
    )
    write_zip(bundle, {bundle_path: data})

    validated = KnowledgeImportValidator(project_root, limits()).validate(jsonl, bundle)

    assert validated.assets[bundle_path].content_type == content_type


@pytest.mark.parametrize(
    ("label", "data"),
    [
        ("truncated-png", PNG[:-12]),
        ("truncated-jpeg", JPEG[:-2]),
        ("truncated-webp", WEBP[:-1]),
        ("png-polyglot", PNG + b'{"hidden":true}'),
        ("jpeg-polyglot", JPEG + b"<script>ignored()</script>\xff\xd9"),
        ("webp-polyglot", WEBP + b"hidden"),
    ],
)
def test_images_reject_truncation_and_trailing_polyglot_content(
    project_root: Path,
    project_tmp: Path,
    label: str,
    data: bytes,
) -> None:
    image_kind = label.replace("truncated-", "").replace("-polyglot", "")
    content_type = "image/jpeg" if image_kind == "jpeg" else f"image/{image_kind}"
    jsonl = project_tmp / f"{label}.jsonl"
    bundle = project_tmp / f"{label}.zip"
    write_jsonl(jsonl, asset_records(data, content_type=content_type))
    write_zip(bundle, {"assets/example.png": data})

    with pytest.raises(KnowledgeImportError, match=r"truncated|trailing|decoded"):
        KnowledgeImportValidator(project_root, limits()).validate(jsonl, bundle)


@pytest.mark.parametrize(
    ("data", "declared_type"),
    [
        (PNG, "image/jpeg"),
        (b'{"valid":true}', "text/plain"),
        (b"plain text", "application/json"),
    ],
)
def test_structural_type_mismatch_is_rejected(
    project_root: Path,
    project_tmp: Path,
    data: bytes,
    declared_type: str,
) -> None:
    label = hashlib.sha256(data + declared_type.encode()).hexdigest()[:8]
    jsonl = project_tmp / f"mismatch-{label}.jsonl"
    bundle = project_tmp / f"mismatch-{label}.zip"
    write_jsonl(jsonl, asset_records(data, content_type=declared_type))
    write_zip(bundle, {"assets/example.png": data})

    with pytest.raises(KnowledgeImportError, match="does not match"):
        KnowledgeImportValidator(project_root, limits()).validate(jsonl, bundle)


@pytest.mark.parametrize(
    "data, expected_message",
    [
        (b'{"duplicate":1,"duplicate":2}', "does not match"),
        (b'{"not_finite":NaN}', "does not match"),
        (("[" * 130 + "0" + "]" * 130).encode(), "JSON nesting exceeds the security bound"),
    ],
)
def test_json_rejects_ambiguous_or_excessively_nested_documents(
    project_root: Path,
    project_tmp: Path,
    data: bytes,
    expected_message: str,
) -> None:
    label = hashlib.sha256(data).hexdigest()[:8]
    jsonl = project_tmp / f"invalid-json-{label}.jsonl"
    bundle = project_tmp / f"invalid-json-{label}.zip"
    write_jsonl(jsonl, asset_records(data, content_type="application/json"))
    write_zip(bundle, {"assets/example.png": data})

    with pytest.raises(KnowledgeImportError, match=expected_message):
        KnowledgeImportValidator(
            project_root,
            limits(max_compression_ratio=10_000.0),
        ).validate(jsonl, bundle)


def test_image_decode_respects_configured_pixel_bound(
    project_root: Path,
    project_tmp: Path,
) -> None:
    jsonl = project_tmp / "pixel-bound.jsonl"
    bundle = project_tmp / "pixel-bound.zip"
    write_jsonl(jsonl, asset_records())
    write_zip(bundle, {"assets/example.png": PNG})

    with pytest.raises(KnowledgeImportError, match="pixel bound"):
        KnowledgeImportValidator(project_root, limits(max_image_pixels=3)).validate(jsonl, bundle)


@pytest.mark.parametrize(
    ("override", "message"),
    [
        ({"max_jsonl_bytes": 5}, "JSONL violates"),
        ({"max_line_bytes": 5}, "line exceeds"),
        ({"max_records": 1}, "record bound"),
    ],
)
def test_jsonl_limits_are_explicit_and_fail_closed(
    project_root: Path,
    project_tmp: Path,
    override: dict[str, int],
    message: str,
) -> None:
    jsonl = project_tmp / f"bounded-{next(iter(override))}.jsonl"
    write_jsonl(jsonl, (publisher_record(), *asset_records()))

    with pytest.raises(KnowledgeImportError, match=message):
        KnowledgeImportValidator(project_root, limits(**override)).validate(jsonl, None)


def test_import_rejects_duplicate_versions_and_poisoned_hierarchy(
    project_root: Path,
    project_tmp: Path,
) -> None:
    duplicate = project_tmp / "duplicate.jsonl"
    record = publisher_record()
    write_jsonl(duplicate, (record, record))
    with pytest.raises(KnowledgeImportError, match="unique"):
        KnowledgeImportValidator(project_root, limits()).validate(duplicate, None)

    def edge(edge_id: str, source: str, target: str) -> KnowledgeRecord:
        return record_for(
            EdgePayload(
                edge=ReferenceEdge(
                    edge_id=edge_id,
                    source_id=source,
                    relationship=EdgeType.PART_OF,
                    target_id=target,
                    version_id=f"{edge_id}-reference-v1",
                    sha256="b" * 64,
                )
            ),
            f"{edge_id}-v1",
        )

    poisoned = project_tmp / "poisoned.jsonl"
    write_jsonl(poisoned, (edge("edge-a", "a", "b"), edge("edge-b", "b", "a")))
    with pytest.raises(KnowledgeImportError, match="cycle"):
        KnowledgeImportValidator(project_root, limits()).validate(poisoned, None)


def test_import_requires_explicit_validated_domain(
    project_root: Path,
    project_tmp: Path,
) -> None:
    missing = project_tmp / "missing-domain.jsonl"
    payload = publisher_record().model_dump(mode="json")
    del payload["domain"]
    missing.write_text(f"{json.dumps(payload)}\n", encoding="utf-8")

    with pytest.raises(KnowledgeImportError, match="record 1 is invalid"):
        KnowledgeImportValidator(project_root, limits()).validate(missing, None)


@pytest.mark.parametrize(
    ("member", "data", "expected"),
    [
        ("../escape.png", PNG, "path is unsafe"),
        ("assets/example.png", b"MZ-unsupported", "media type"),
        ("assets/extra.png", PNG, "unreferenced"),
    ],
)
def test_asset_bundle_rejects_traversal_unsupported_and_unreferenced_content(
    project_root: Path,
    project_tmp: Path,
    member: str,
    data: bytes,
    expected: str,
) -> None:
    jsonl = project_tmp / f"hostile-{hashlib.sha256(member.encode()).hexdigest()[:8]}.jsonl"
    bundle = jsonl.with_suffix(".zip")
    write_jsonl(jsonl, asset_records())
    write_zip(bundle, {member: data})

    with pytest.raises(KnowledgeImportError, match=expected):
        KnowledgeImportValidator(project_root, limits()).validate(jsonl, bundle)


def test_asset_bundle_rejects_hash_mismatch_symlink_and_expansion_ratio(
    project_root: Path,
    project_tmp: Path,
) -> None:
    jsonl = project_tmp / "asset-security.jsonl"
    write_jsonl(jsonl, asset_records())

    mismatch = project_tmp / "mismatch.zip"
    write_zip(mismatch, {"assets/example.png": PNG_ALTERNATE})
    with pytest.raises(KnowledgeImportError, match="hash"):
        KnowledgeImportValidator(project_root, limits()).validate(jsonl, mismatch)

    symlink = project_tmp / "symlink.zip"
    info = zipfile.ZipInfo("assets/example.png")
    info.create_system = 3
    info.external_attr = (stat.S_IFLNK | 0o777) << 16
    with zipfile.ZipFile(symlink, "w") as archive:
        archive.writestr(info, b"target.png")
    with pytest.raises(KnowledgeImportError, match="symlink"):
        KnowledgeImportValidator(project_root, limits()).validate(jsonl, symlink)

    expanded = project_tmp / "expanded.zip"
    write_zip(expanded, {"assets/example.png": b"A" * 1_000})
    with pytest.raises(KnowledgeImportError, match="expansion ratio"):
        KnowledgeImportValidator(project_root, limits(max_compression_ratio=2.0)).validate(
            jsonl,
            expanded,
        )


@pytest.mark.parametrize(
    ("override", "members", "expected"),
    [
        ({"max_archive_bytes": 5}, {"assets/example.png": PNG}, "archive byte"),
        (
            {"max_archive_members": 1},
            {"assets/example.png": PNG, "assets/extra.png": PNG},
            "member bound",
        ),
        (
            {"max_archive_uncompressed_bytes": 5},
            {"assets/example.png": PNG},
            "expansion bound",
        ),
        ({"max_asset_bytes": 5}, {"assets/example.png": PNG}, "asset exceeds"),
        (
            {"max_total_asset_bytes": 5},
            {"assets/example.png": PNG},
            "aggregate byte",
        ),
    ],
)
def test_each_archive_and_asset_bound_is_enforced(
    project_root: Path,
    project_tmp: Path,
    override: dict[str, int],
    members: dict[str, bytes],
    expected: str,
) -> None:
    label = next(iter(override))
    jsonl = project_tmp / f"{label}.jsonl"
    bundle = project_tmp / f"{label}.zip"
    write_jsonl(jsonl, asset_records())
    write_zip(bundle, members)

    with pytest.raises(KnowledgeImportError, match=expected):
        KnowledgeImportValidator(project_root, limits(**override)).validate(jsonl, bundle)


@pytest.mark.parametrize(
    "field",
    [
        "max_jsonl_bytes",
        "max_line_bytes",
        "max_records",
        "max_archive_bytes",
        "max_archive_members",
        "max_archive_uncompressed_bytes",
        "max_asset_bytes",
        "max_total_asset_bytes",
        "max_image_pixels",
    ],
)
def test_integer_import_bounds_reject_zero(field: str) -> None:
    with pytest.raises(ValidationError):
        limits(**{field: 0})


def test_ratio_and_media_policy_require_explicit_valid_values() -> None:
    with pytest.raises(ValidationError):
        limits(max_compression_ratio=0.5)
    with pytest.raises(ValidationError):
        limits(allowed_media_types=())
    with pytest.raises(ValidationError, match="structural validation"):
        limits(allowed_media_types=("application/pdf",))


def test_import_paths_reject_network_locator_outside_root_and_symlink_escape(
    project_tmp: Path,
) -> None:
    root = project_tmp / "root"
    root.mkdir()
    validator = KnowledgeImportValidator(root, limits())
    with pytest.raises(KnowledgeImportError, match="network locator"):
        validator.validate("https://example.test/knowledge.jsonl", None)

    outside = project_tmp / "outside.jsonl"
    write_jsonl(outside, (publisher_record(),))
    with pytest.raises(KnowledgeImportError, match="inside the project"):
        validator.validate(outside, None)

    link = root / "linked.jsonl"
    try:
        link.symlink_to(outside)
    except (NotImplementedError, OSError):
        pytest.skip("file symlinks are unavailable on this host")
    with pytest.raises(KnowledgeImportError, match="inside the project"):
        validator.validate(link, None)


@pytest.mark.parametrize("kind", ["asset_region", "conflict"])
def test_file_import_refuses_curator_owned_kinds(
    project_root: Path, project_tmp: Path, kind: str
) -> None:
    from image_correction.knowledge_contracts import (
        AssetRegionPayload,
        ConflictPayload,
        NormalizedRegionBox,
    )

    if kind == "asset_region":
        box = NormalizedRegionBox(x0=0.0, y0=0.0, x1=0.5, y1=0.5)
        payload = AssetRegionPayload(
            region_id="region-1",
            asset_id="asset-1",
            asset_version_id="asset-v1",
            asset_sha256="a" * 64,
            label="badge",
            role="component_evidence",
            geometry=box,
            selector=box.selector,
        )
    else:
        payload = ConflictPayload(
            conflict_id="conflict-1",
            conflict_type="identity",
            member_record_ids=("a", "b"),
            member_version_ids={"a": "a-v1", "b": "b-v1"},
            summary="Dispute",
        )
    record = record_for(payload, "curation-v1")
    path = project_tmp / "curation.jsonl"
    path.write_text(record.model_dump_json() + "\n", encoding="utf-8")
    with pytest.raises(KnowledgeImportError, match="dedicated curator routes"):
        KnowledgeImportValidator(project_root, limits()).validate(path, None)
