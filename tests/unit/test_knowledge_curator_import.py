"""Curator import: catalogue parsing, drafts-only invariant, idempotency and re-import."""

from __future__ import annotations

import dataclasses
import hashlib
import json
import re
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st
from pydantic import ValidationError

import image_correction.knowledge_curator_import as importer
from image_correction.knowledge_contracts import (
    AssertionPayload,
    AssetPayload,
    KnowledgeLifecycleState,
    KnowledgeRecord,
    KnowledgeRecordKind,
    ProvenanceActivityPayload,
    ReviewDecision,
    ReviewState,
    RightsPolicyPayload,
    TransferPolicyPayload,
    knowledge_payload_sha256,
)
from image_correction.knowledge_curator_import import (
    CATALOGUE_COLUMNS,
    CuratorImportError,
    CuratorImportProfile,
    ImportChunk,
    execute_import,
    load_import_profile,
    neutralize_records,
    parse_catalogue,
    plan_chunks,
    plan_folder_import,
    plan_reimport,
    rights_permissions,
)
from image_correction.knowledge_import import KnowledgeImportLimits
from image_correction.knowledge_store import KnowledgeStore
from image_correction.references import (
    STANDARD_PROHIBITED_TRANSFERS,
    AssertionStatus,
    RightsAction,
    RightsDecision,
)
from tests.knowledge_curator_support import (
    COMMONS,
    EXAMPLE_PROFILE,
    animated_png_bytes,
    catalogue_text,
    csv_row,
    example_profile,
    import_limits,
    import_profile_payload,
    jpeg_bytes,
    link_directory,
    make_store,
    png_bytes,
    remove_link,
    write_folder,
    write_import_set,
)
from tests.support.tracked_profiles import NON_RUNTIME_TRACKED_PROFILES

NOW = datetime(2026, 10, 11, 9, 0, tzinfo=UTC)
AGENT_REVIEWER = "claude-haiku-5-5-agent-review"
AGENT_AUTHOR = "r3-e2e-collector"


@pytest.fixture
def profile(project_root: Path) -> CuratorImportProfile:
    return example_profile(project_root)


def _rel(project_root: Path, path: Path) -> str:
    return path.relative_to(project_root).as_posix()


def _profile_in(project_root: Path, project_tmp: Path, **overrides: Any) -> CuratorImportProfile:
    staging = _rel(project_root, project_tmp / "staging")
    # The committed example is opt-out of the cloud (decision 499(3)); these tests opt in.
    overrides.setdefault("cloud_use", "granted")
    return example_profile(project_root, staging_dir=staging, **overrides)


def _plan(
    profile: CuratorImportProfile,
    project_root: Path,
    folder: Path,
    limits: KnowledgeImportLimits | None = None,
) -> importer.PlannedImport:
    return plan_folder_import(
        profile,
        project_root=project_root,
        source_dir=folder,
        catalogue=None,
        limits=limits or import_limits(),
        now=NOW,
    )


def _run(
    store: KnowledgeStore,
    planned: importer.PlannedImport,
    profile: CuratorImportProfile,
    project_root: Path,
    *,
    limits: KnowledgeImportLimits | None = None,
    commit: bool = True,
    per_transaction: int = 200,
) -> dict[str, Any]:
    return execute_import(
        store,
        planned,
        profile,
        project_root=project_root,
        limits=limits or import_limits(),
        max_records_per_transaction=per_transaction,
        max_read_records=2_000,
        commit=commit,
        command="test",
    )


def _two_images(folder: Path) -> Path:
    return write_folder(
        folder,
        {"dogs/a.png": png_bytes((250, 0, 0)), "dogs/b.png": png_bytes((0, 250, 0))},
        [
            csv_row("dogs/a.png", "Corgi dog", "welsh corgi|corgi"),
            csv_row("dogs/b.png", "Beagle dog", "", license_id="CC0-1.0"),
        ],
    )


def _identity_text(record: KnowledgeRecord) -> str:
    """Record JSON without the provenance method text, which cites the discarded review."""

    text = record.model_dump_json()
    if isinstance(record.payload, ProvenanceActivityPayload):
        text = text.replace(json.dumps(record.payload.method)[1:-1], "")
    return text


def _codes(issues: Any) -> list[str]:
    return [issue.code for issue in issues]


# --- profile -----------------------------------------------------------------------------


def test_example_profile_loads_and_no_row_grants_cloud(profile: CuratorImportProfile) -> None:
    # Decision 498: the cloud grant is the profile's cloud_use, never a licence row.
    assert profile.licenses
    # The committed example is opt-out of the cloud (decision 499(3)); granted is a profile edit.
    assert profile.cloud_use == "denied"
    for rule in profile.licenses.values():
        assert RightsAction.SEND_TO_CLOUD not in rule.granted_actions
        committed = rights_permissions(rule, profile.cloud_use)
        assert committed[RightsAction.SEND_TO_CLOUD] is RightsDecision.DENIED
        granted = rights_permissions(rule, "granted")
        assert granted[RightsAction.SEND_TO_CLOUD] is RightsDecision.GRANTED


def test_profile_rejects_cloud_grant_and_overlapping_identities(project_root: Path) -> None:
    base = import_profile_payload(example_profile(project_root))
    rule = base["licenses"]["CC0-1.0"] | {"granted_actions": ["send_to_cloud"]}
    with pytest.raises(ValidationError):
        CuratorImportProfile.model_validate({**base, "licenses": {"CC0-1.0": rule}})
    with pytest.raises(ValidationError):
        CuratorImportProfile.model_validate({**base, "curator_ids": [base["importer_id"]]})
    with pytest.raises(ValidationError):
        CuratorImportProfile.model_validate({**base, "assertion_status": "user_approved"})
    with pytest.raises(ValidationError):
        CuratorImportProfile.model_validate({**base, "unexpected": 1})


@pytest.mark.parametrize(
    ("limit", "patterns"),
    [
        ("max_refused_identity_patterns", ("a", "b")),
        ("max_refused_identity_pattern_characters", ("^a",)),
    ],
)
def test_identity_pattern_limits_are_required_and_control_validation(
    profile: CuratorImportProfile, limit: str, patterns: tuple[str, ...]
) -> None:
    payload = import_profile_payload(profile) | {
        limit: 2,
        "refused_identity_patterns": patterns,
    }
    assert CuratorImportProfile.model_validate(payload).refused_identity_patterns == patterns
    with pytest.raises(ValidationError, match=limit):
        CuratorImportProfile.model_validate(payload | {limit: 1})
    with pytest.raises(ValidationError, match=limit):
        CuratorImportProfile.model_validate(payload | {limit: "2"})
    del payload[limit]
    with pytest.raises(ValidationError, match=limit):
        CuratorImportProfile.model_validate(payload)


def test_source_title_template_uses_the_required_profile_limit(
    profile: CuratorImportProfile,
) -> None:
    limit = "max_source_title_template_characters"
    payload = import_profile_payload(profile)
    template = "x" * profile.max_source_title_template_characters + "{concept}"
    with pytest.raises(ValidationError, match=limit):
        CuratorImportProfile.model_validate(payload | {"source_title_template": template})
    payload["source_title_template"] = template
    payload[limit] = len(template)
    assert CuratorImportProfile.model_validate(payload).source_title_template == template
    with pytest.raises(ValidationError, match=limit):
        CuratorImportProfile.model_validate(payload | {limit: 0})
    del payload[limit]
    with pytest.raises(ValidationError, match=limit):
        CuratorImportProfile.model_validate(payload)


@pytest.mark.parametrize(
    ("field", "limit"),
    [
        ("name", "max_publisher_name_characters"),
        ("jurisdiction", "max_publisher_jurisdiction_characters"),
    ],
)
@pytest.mark.parametrize("placement", ["host", "default", "rights_class"])
def test_publisher_text_uses_the_required_profile_limit(
    profile: CuratorImportProfile, field: str, limit: str, placement: str
) -> None:
    payload = import_profile_payload(profile)
    host = payload["publishers"]["commons.wikimedia.org"]
    rights_class = payload["rights_classes"]["rnd_noncommercial"]
    text = "x" * (payload[limit] + 1)
    if placement == "host":
        host[field] = text
    elif placement == "default":
        payload["default_publisher"] = host | {field: text}
    else:
        rights_class["publisher"][field] = text
    with pytest.raises(ValidationError, match=limit):
        CuratorImportProfile.model_validate(payload)
    payload[limit] = len(text)
    validated = CuratorImportProfile.model_validate(payload)
    assert getattr(validated, limit) == len(text)
    with pytest.raises(ValidationError, match=limit):
        CuratorImportProfile.model_validate(payload | {limit: str(len(text))})
    del payload[limit]
    with pytest.raises(ValidationError, match=limit):
        CuratorImportProfile.model_validate(payload)


def _licence_profile(project_root: Path, license_id: str, **flags: bool) -> CuratorImportProfile:
    """The example profile with one licence row under ``license_id`` (flags default to CC BY)."""

    base = import_profile_payload(example_profile(project_root))
    rule = base["licenses"]["CC-BY-4.0"] | flags
    return CuratorImportProfile.model_validate({**base, "licenses": {license_id: rule}})


R230_VERSIONS = ("2.0", "2.5", "3.0", "4.0")


def test_every_registered_non_runtime_profile_is_a_loadable_curator_profile(
    project_root: Path,
) -> None:
    # tests/support/tracked_profiles.py lets runtime-profile sweeps skip these files.
    assert set(NON_RUNTIME_TRACKED_PROFILES) == {EXAMPLE_PROFILE}
    for name in NON_RUNTIME_TRACKED_PROFILES:
        assert (
            load_import_profile(name, project_root).schema_version == "knowledge-curator-import-v1"
        )


def test_example_profile_is_the_r230_allowlist(profile: CuratorImportProfile) -> None:
    allowed = set(profile.licenses)
    assert "CC0-1.0" in allowed
    for version in R230_VERSIONS:
        assert {f"CC-BY-{version}", f"CC-BY-SA-{version}"} <= allowed
    assert any(re.fullmatch(r"CC-BY(-SA)?-[23]\.\d-[A-Z]{2}", name) for name in allowed)
    assert not any(name.endswith("-4.0") and re.search(r"-4\.0-", name) for name in allowed)


@pytest.mark.parametrize(
    "license_id",
    [
        "CC-BY-NC-4.0",
        "CC-BY-ND-4.0",
        "CC-BY-NC-SA-4.0",
        "CC-BY-NC-ND-3.0",
        "PDM-1.0",
        "CC-PDM-1.0",
        "PUBLICDOMAIN",
        "CC-BY-4.0-DE",
        "CC-BY-1.0",
        "CC0-2.0",
        "cc-by-4.0",
        "CC-BY-3.0-de",
        "CC-BY-3.0-DEU",
        "CC-BY-4.0 ",
        "CC-BY-4.0\n",
        "CC-BY\u20134.0",
        "CC-BY-\uff14.0",
        "CC-BY-SA",
        # Opus a2 review N1: licence elements in the port position are not jurisdictions.
        "CC-BY-3.0-NC",
        "CC-BY-SA-3.0-ND",
        "CC-BY-2.5-PD",
        "CC-BY-2.0-SA",
        "CC-BY-SA-2.5-BY",
    ],
)
def test_profile_refuses_licence_ids_outside_the_r230_families(
    project_root: Path, license_id: str
) -> None:
    with pytest.raises(ValidationError, match="outside the allowed"):
        _licence_profile(project_root, license_id)


@pytest.mark.parametrize("license_id", ["CC-BY-NC-4.0", "CC-BY-ND-4.0", "PDM-1.0"])
def test_profile_names_the_refused_mark(project_root: Path, license_id: str) -> None:
    mark = "PDM" if license_id.startswith("PDM") else license_id.split("-")[2]
    with pytest.raises(ValidationError, match=f"{mark} licences are never allowed"):
        _licence_profile(project_root, license_id)


def test_refused_license_marks_are_a_profile_value_that_only_words_the_refusal(
    project_root: Path,
) -> None:
    """Override: a profile naming no marks still refuses the id, without naming a mark."""

    base = import_profile_payload(example_profile(project_root))
    assert base["refused_license_marks"] == ("NC", "ND", "PDM", "PD", "PUBLICDOMAIN")
    rule = base["licenses"]["CC-BY-4.0"]
    for marks, named in (((), False), (("ND",), False), (("NC",), True)):
        payload = {**base, "refused_license_marks": marks, "licenses": {"CC-BY-NC-4.0": rule}}
        with pytest.raises(ValidationError, match="outside the allowed") as refusal:
            CuratorImportProfile.model_validate(payload)
        assert ("NC licences are never allowed" in str(refusal.value)) is named


@pytest.mark.parametrize("bad", [("nc",), ("N C",), ("",), ("NC", "NC"), ("N1",)])
def test_refused_license_marks_refuse_invalid_marks(
    project_root: Path, bad: tuple[str, ...]
) -> None:
    base = import_profile_payload(example_profile(project_root))
    with pytest.raises(ValidationError, match="refused_license_marks"):
        CuratorImportProfile.model_validate({**base, "refused_license_marks": bad})


def test_refused_license_marks_are_required(project_root: Path) -> None:
    base = import_profile_payload(example_profile(project_root))
    del base["refused_license_marks"]
    with pytest.raises(ValidationError, match="refused_license_marks"):
        CuratorImportProfile.model_validate(base)


@pytest.mark.parametrize(
    ("license_id", "flags"),
    [
        ("CC-BY-4.0", {"share_alike": True}),
        ("CC-BY-SA-4.0", {"share_alike": False}),
        ("CC-BY-4.0", {"attribution_required": False}),
        ("CC0-1.0", {"attribution_required": True}),
        ("CC0-1.0", {"attribution_required": False, "share_alike": True}),
    ],
)
def test_profile_refuses_flags_that_contradict_the_licence_id(
    project_root: Path, license_id: str, flags: dict[str, bool]
) -> None:
    with pytest.raises(ValidationError, match="contradict its id"):
        _licence_profile(project_root, license_id, **flags)


@pytest.mark.parametrize(
    ("license_id", "flags"),
    [
        ("CC-BY-2.5", {}),
        ("CC-BY-3.0-DE", {}),
        ("CC-BY-SA-2.0-UK", {"share_alike": True}),
        ("CC-BY-SA-4.0", {"share_alike": True}),
        ("CC0-1.0", {"attribution_required": False}),
    ],
)
def test_profile_accepts_the_r230_families_and_ports(
    project_root: Path, license_id: str, flags: dict[str, bool]
) -> None:
    assert license_id in _licence_profile(project_root, license_id, **flags).licenses


def _oracle_allows(name: str) -> bool:
    """Independent, token-based statement of R-230 (no regular expression)."""

    if name == "CC0-1.0":
        return True
    tokens = name.split("-")
    if tokens[:2] != ["CC", "BY"]:
        return False
    rest = tokens[2:]
    if rest[:1] == ["SA"]:
        rest = rest[1:]
    if len(rest) == 1:
        return rest[0] in {"2.0", "2.5", "3.0", "4.0"}
    if len(rest) == 2:
        port = rest[1]
        is_port = len(port) == 2 and port.isascii() and port.isalpha() and port.isupper()
        return rest[0] in {"2.0", "2.5", "3.0"} and is_port
    return False


@settings(max_examples=300)
@given(
    st.one_of(
        st.text(alphabet="CBYSAN0D-.1234567PMLUKDEcby \n", max_size=18),
        st.builds(
            "-".join,
            st.tuples(
                st.sampled_from(["CC", "CC0", "cc"]),
                st.sampled_from(["BY", "BY-SA", "BY-NC", "BY-ND", "PDM", "1.0"]),
                st.sampled_from(["1.0", "2.0", "2.5", "3.0", "4.0", "5.0"]),
                st.sampled_from(["", "DE", "UK", "de", "DEU", "X"]),
            ).map(lambda parts: tuple(part for part in parts if part)),
        ),
    )
)
def test_property_licence_validation_matches_the_independent_oracle(name: str) -> None:
    rule = importer.LicenseRule(
        url="https://example.org/licence",
        commercial_use_allowed=True,
        attribution_required="CC0" not in name,
        share_alike="-SA-" in name,
        granted_actions=(RightsAction.INDEX_TEXT,),
    )
    try:
        importer._check_license_family(name, rule, ("NC", "ND", "PDM", "PD", "PUBLICDOMAIN"))
        accepted = True
    except ValueError:
        accepted = False
    assert accepted == _oracle_allows(name)


def test_profile_loader_is_project_bound_and_strict(project_root: Path, project_tmp: Path) -> None:
    with pytest.raises(CuratorImportError):
        load_import_profile("configs/does-not-exist.yaml", project_root)
    outside = project_tmp / "profile.yaml"
    outside.write_text("knowledge_curator_import: {}\n", encoding="utf-8")
    with pytest.raises(CuratorImportError):
        load_import_profile(outside, project_root)


# --- catalogue parsing -------------------------------------------------------------------


def test_catalogue_parses_and_canonicalizes_licence(profile: CuratorImportProfile) -> None:
    text = catalogue_text(
        [csv_row("a.png", aliases=" corgi | Corgi |welsh corgi|", license_id="cc-by-sa-4.0")]
    )
    rows, issues = parse_catalogue(text.encode("utf-8-sig"), profile)
    assert not issues
    assert rows[0].license_id == "CC-BY-SA-4.0"
    assert rows[0].aliases == ("corgi", "welsh corgi")


@pytest.mark.parametrize("missing", CATALOGUE_COLUMNS)
def test_missing_column_is_refused(profile: CuratorImportProfile, missing: str) -> None:
    header = [name for name in CATALOGUE_COLUMNS if name != missing]
    rows, issues = parse_catalogue(catalogue_text([], header).encode(), profile)
    assert not rows
    assert _codes(issues) == ["missing_column"]
    assert missing in issues[0].message


def test_unknown_and_duplicate_columns_are_refused(profile: CuratorImportProfile) -> None:
    _, extra = parse_catalogue(catalogue_text([], (*CATALOGUE_COLUMNS, "notes")).encode(), profile)
    assert _codes(extra) == ["unknown_column"]
    _, duplicate = parse_catalogue(
        catalogue_text([], (*CATALOGUE_COLUMNS, "file")).encode(), profile
    )
    assert "duplicate_column" in _codes(duplicate)


def test_duplicate_file_is_refused_ignoring_case_and_dot_forms(
    profile: CuratorImportProfile,
) -> None:
    rows, issues = parse_catalogue(
        catalogue_text([csv_row("a.png"), csv_row("A.PNG", "Other")]).encode(), profile
    )
    assert _codes(issues) == ["duplicate_file"]
    assert issues[0].row == 3
    assert len(rows) == 1


def test_unknown_licence_is_refused(profile: CuratorImportProfile) -> None:
    rows, issues = parse_catalogue(
        catalogue_text([csv_row("a.png", license_id="All-Rights-Reserved")]).encode(), profile
    )
    assert not rows
    assert _codes(issues) == ["unknown_license"]


@pytest.mark.parametrize(
    "name",
    [
        "../x.png",
        "a/../../x.png",
        "/abs/x.png",
        "C:/x.png",
        "C:x.png",
        "\\\\host\\share\\x.png",
        "//host/share/x.png",
        "a\\b.png",
        "a//b.png",
        "./x.png",
        "file:///etc/passwd",
        "dir/",
    ],
)
def test_path_traversal_and_unsafe_names_are_refused(
    profile: CuratorImportProfile, name: str
) -> None:
    rows, issues = parse_catalogue(catalogue_text([csv_row(name)]).encode(), profile)
    assert not rows
    assert _codes(issues) == ["unsafe_file_path"]


def test_malformed_rows_empty_fields_and_controls_are_refused(
    profile: CuratorImportProfile,
) -> None:
    header = ",".join(CATALOGUE_COLUMNS)
    short = f"{header}\na.png,Corgi\n"
    assert _codes(parse_catalogue(short.encode(), profile)[1]) == ["malformed_row"]
    empty = catalogue_text([csv_row("a.png", author="  ")])
    assert _codes(parse_catalogue(empty.encode(), profile)[1]) == ["empty_field"]
    control = catalogue_text([csv_row("a.png", concept="Cor\x07gi")])
    assert _codes(parse_catalogue(control.encode(), profile)[1]) == ["control_character"]
    assert _codes(parse_catalogue(b"", profile)[1]) == ["catalogue_empty"]
    assert _codes(parse_catalogue(b"\xff\xfe\x00", profile)[1]) == ["catalogue_encoding"]


def test_catalogue_size_and_row_bounds(project_root: Path) -> None:
    small = example_profile(project_root, max_catalogue_bytes=64, max_rows=2)
    assert _codes(parse_catalogue(b"x" * 65, small)[1]) == ["catalogue_too_large"]
    wide = example_profile(project_root, max_rows=2)
    rows = [csv_row(f"{index}.png") for index in range(4)]
    parsed, issues = parse_catalogue(catalogue_text(rows).encode(), wide)
    assert "too_many_rows" in _codes(issues)
    assert len(parsed) <= 2


# --- image validation --------------------------------------------------------------------


def test_non_image_bytes_are_refused_and_nothing_is_written(
    project_root: Path, project_tmp: Path
) -> None:
    profile = _profile_in(project_root, project_tmp)
    folder = write_folder(
        project_tmp / "src",
        {"a.png": b"<svg xmlns='http://www.w3.org/2000/svg'/>", "b.png": png_bytes()},
        [csv_row("a.png"), csv_row("b.png", "Beagle dog")],
    )
    store = make_store(project_root, project_tmp)
    planned = _plan(profile, project_root, folder)
    assert _codes(planned.issues) == ["invalid_image"]
    report = _run(store, planned, profile, project_root)
    assert report["status"] == "refused"
    assert store.list_current(100, require_complete=True) == ()


def test_declared_extension_never_decides_the_media_type(
    project_root: Path, project_tmp: Path
) -> None:
    profile = _profile_in(project_root, project_tmp)
    folder = write_folder(project_tmp / "src", {"photo.png": jpeg_bytes()}, [csv_row("photo.png")])
    planned = _plan(profile, project_root, folder)
    assert not planned.issues
    asset = next(r for r in planned.records if isinstance(r.payload, AssetPayload))
    assert asset.payload.asset.content_type == "image/jpeg"
    assert asset.payload.bundle_path.endswith(".jpg")


def test_oversize_pixel_and_animated_images_are_refused(
    project_root: Path, project_tmp: Path
) -> None:
    profile = _profile_in(project_root, project_tmp)
    folder = write_folder(
        project_tmp / "src",
        {
            "big.png": png_bytes(size=(200, 200)),
            "anim.png": animated_png_bytes(),
            "ok.png": png_bytes(),
        },
        [csv_row("big.png"), csv_row("anim.png", "B"), csv_row("ok.png", "C")],
    )
    pixels = _plan(profile, project_root, folder, import_limits(max_image_pixels=4_096))
    assert _codes(pixels.issues) == ["invalid_image", "invalid_image"]
    assert any(issue.file == "big.png" for issue in pixels.issues)
    assert any(issue.file == "anim.png" for issue in pixels.issues)
    sized = _plan(profile, project_root, folder, import_limits(max_asset_bytes=100))
    assert "asset_too_large" in _codes(sized.issues)


def test_media_type_outside_the_allowlist_is_refused(project_root: Path, project_tmp: Path) -> None:
    profile = _profile_in(project_root, project_tmp)
    folder = write_folder(project_tmp / "src", {"a.png": jpeg_bytes()}, [csv_row("a.png")])
    limits = import_limits(allowed_media_types=("text/plain", "image/png"))
    assert _codes(_plan(profile, project_root, folder, limits).issues) == ["media_type_not_allowed"]


def test_missing_file_and_escaping_link_are_refused(project_root: Path, project_tmp: Path) -> None:
    profile = _profile_in(project_root, project_tmp)
    outside = project_tmp / "outside.png"
    outside.write_bytes(png_bytes())
    folder = write_folder(project_tmp / "src", {}, [csv_row("gone.png"), csv_row("link.png", "B")])
    try:
        (folder / "link.png").symlink_to(outside)
    except OSError:
        pytest.skip("symbolic links are not available on this host")
    planned = _plan(profile, project_root, folder)
    assert sorted(_codes(planned.issues)) == ["file_missing", "file_outside_source"]


def test_escaping_directory_link_or_junction_is_refused(
    project_root: Path, project_tmp: Path
) -> None:
    profile = _profile_in(project_root, project_tmp)
    outside = project_tmp / "outside"
    outside.mkdir()
    (outside / "x.png").write_bytes(png_bytes())
    folder = write_folder(project_tmp / "src", {}, [csv_row("linked/x.png")])
    link_directory(folder / "linked", outside)
    try:
        planned = _plan(profile, project_root, folder)
        assert _codes(planned.issues) == ["file_outside_source"]
    finally:
        remove_link(folder / "linked")
    assert (outside / "x.png").is_file()


def test_source_folder_outside_the_project_is_refused(
    project_root: Path, profile: CuratorImportProfile
) -> None:
    with pytest.raises(CuratorImportError):
        _plan(profile, project_root, project_root.parent)


def test_identical_bytes_with_conflicting_metadata_are_refused(
    project_root: Path, project_tmp: Path
) -> None:
    profile = _profile_in(project_root, project_tmp)
    same = png_bytes()
    folder = write_folder(
        project_tmp / "src",
        {"a.png": same, "b.png": same},
        [csv_row("a.png", author="One"), csv_row("b.png", "Beagle dog", author="Two")],
    )
    assert _codes(_plan(profile, project_root, folder).issues) == ["conflicting_duplicate_bytes"]


def test_same_bytes_for_two_concepts_merge_into_one_asset(
    project_root: Path, project_tmp: Path
) -> None:
    profile = _profile_in(project_root, project_tmp)
    same = png_bytes()
    url = f"{COMMONS}Pair.png"
    folder = write_folder(
        project_tmp / "src",
        {"a.png": same, "b.png": same},
        [
            csv_row("a.png", "Corgi dog", source_url=url),
            csv_row("b.png", "Beagle dog", source_url=url),
        ],
    )
    planned = _plan(profile, project_root, folder)
    assert not planned.issues
    kinds = [r.kind for r in planned.records]
    assert kinds.count(KnowledgeRecordKind.ASSET) == 1
    assert kinds.count(KnowledgeRecordKind.ASSERTION) == 2
    assert kinds.count(KnowledgeRecordKind.CONCEPT) == 2


def test_bytes_of_an_existing_asset_under_a_new_identity_are_refused(
    project_root: Path, project_tmp: Path
) -> None:
    profile = _profile_in(project_root, project_tmp)
    store = make_store(project_root, project_tmp)
    first = write_folder(project_tmp / "one", {"a.png": png_bytes((9, 9, 9))}, [csv_row("a.png")])
    planned = _plan(profile, project_root, first)
    assert _run(store, planned, profile, project_root)["records_created"]
    before = store.list_current(200, require_complete=True)
    # The same bytes planned under another asset id (as a re-imported legacy set would be).
    asset = next(r for r in planned.records if isinstance(r.payload, AssetPayload))
    renamed = asset.model_copy(
        update={"record_id": "asset-legacy", "version_id": "asset-legacy-v1"}
    )
    other = dataclasses.replace(planned, records=(renamed,))
    report = _run(store, other, profile, project_root)
    assert report["status"] == "refused"
    assert [issue["code"] for issue in report["issues"]] == ["duplicate_of_existing_asset"]
    assert store.list_current(200, require_complete=True) == before


def test_execute_import_refuses_anything_but_importer_owned_pending_drafts(
    project_root: Path, project_tmp: Path
) -> None:
    profile = _profile_in(project_root, project_tmp)
    store = make_store(project_root, project_tmp)
    planned = _plan(profile, project_root, _two_images(project_tmp / "src"))
    first = planned.records[0]
    approved = first.model_copy(
        update={
            "lifecycle_state": KnowledgeLifecycleState.ACTIVE,
            "review": ReviewDecision(
                state=ReviewState.APPROVED, reviewed_by="mary", reviewed_at=NOW
            ),
        }
    )
    foreign = first.model_copy(update={"created_by": "someone-else"})
    for tampered in (approved, foreign):
        bad = dataclasses.replace(planned, records=(tampered, *planned.records[1:]))
        with pytest.raises(CuratorImportError, match="importer-owned pending drafts"):
            _run(store, bad, profile, project_root)
    assert store.list_current(200, require_complete=True) == ()


def test_unknown_publisher_host_is_refused(project_root: Path, project_tmp: Path) -> None:
    profile = _profile_in(project_root, project_tmp)
    folder = write_folder(
        project_tmp / "src",
        {"a.png": png_bytes()},
        [csv_row("a.png", source_url="https://example.com/a.png")],
    )
    assert _codes(_plan(profile, project_root, folder).issues) == ["unknown_publisher"]


# --- record set, rights mapping ----------------------------------------------------------


def test_folder_import_builds_the_full_linked_draft_set(
    project_root: Path, project_tmp: Path
) -> None:
    profile = _profile_in(project_root, project_tmp)
    folder = _two_images(project_tmp / "src")
    store = make_store(project_root, project_tmp)
    report = _run(store, _plan(profile, project_root, folder), profile, project_root)
    assert report["status"] == "imported"
    assert report["stored_state"] == {"lifecycle": "draft", "review": "pending_review"}
    # 2 images x 6 per-image records (rights, applicability, transfer, activity, assertion,
    # asset, source = 7) plus 2 concepts and 1 shared publisher.
    heads = store.list_current(100, require_complete=True)
    kinds = [record.kind for record in heads]
    assert len(heads) == report["records_created"] == 2 * 7 + 2 + 1
    assert kinds.count(KnowledgeRecordKind.PUBLISHER) == 1
    assert kinds.count(KnowledgeRecordKind.CONCEPT) == 2
    for record in heads:
        assert record.lifecycle_state is KnowledgeLifecycleState.DRAFT
        assert record.review.state is ReviewState.PENDING_REVIEW
        assert record.review.reviewed_by is None
        assert record.created_by == profile.importer_id
    asset = next(r for r in heads if isinstance(r.payload, AssetPayload))
    stored = store.read_blob(asset.payload.asset.sha256, max_bytes=65_536)
    assert hashlib.sha256(stored).hexdigest() == asset.payload.asset.sha256
    events = store.list_audit_events(200)
    assert len(events) >= 2


def test_records_carry_source_licence_author_and_standard_prohibitions(
    project_root: Path, project_tmp: Path
) -> None:
    profile = _profile_in(project_root, project_tmp)
    folder = _two_images(project_tmp / "src")
    planned = _plan(profile, project_root, folder)
    by_kind: dict[Any, list[KnowledgeRecord]] = {}
    for record in planned.records:
        by_kind.setdefault(record.kind, []).append(record)
    sha_a = hashlib.sha256(png_bytes((250, 0, 0))).hexdigest()
    asset = next(r for r in by_kind[KnowledgeRecordKind.ASSET] if sha_a in r.payload.asset.sha256)
    assert asset.payload.asset.content_type == "image/png"
    assert asset.payload.bundle_path == f"assets/{sha_a}.png"
    source = next(
        r
        for r in by_kind[KnowledgeRecordKind.SOURCE_DOCUMENT]
        if asset.record_id[6:] in r.record_id
    )
    assert source.payload.source_locator == f"{COMMONS}a.png"
    rights = next(
        r for r in by_kind[KnowledgeRecordKind.RIGHTS_POLICY] if asset.record_id[6:] in r.record_id
    )
    assert isinstance(rights.payload, RightsPolicyPayload)
    policy = rights.payload.rights_policy
    assert (policy.license_id, policy.rights_holder) == ("CC-BY-SA-4.0", "A. Photographer")
    assert any("ShareAlike" in duty for duty in policy.attribution_duties)
    assert policy.permissions[RightsAction.SEND_TO_CLOUD] is RightsDecision.GRANTED
    assert policy.cloud_retention_allowed is True
    transfers = [r.payload for r in by_kind[KnowledgeRecordKind.TRANSFER_POLICY]]
    for transfer in transfers:
        assert isinstance(transfer, TransferPolicyPayload)
        assert transfer.transfer_policy.prohibited_properties >= STANDARD_PROHIBITED_TRANSFERS
        assert not (
            transfer.transfer_policy.allowed_properties
            & transfer.transfer_policy.prohibited_properties
        )
    for record in by_kind[KnowledgeRecordKind.ASSERTION]:
        assertion = record.payload.assertion
        assert assertion.predicate == "depicts"
        assert assertion.reviewed_by is None
        assert assertion.asserted_by == profile.importer_id
    activity = by_kind[KnowledgeRecordKind.PROVENANCE_ACTIVITY][0].payload
    assert isinstance(activity, ProvenanceActivityPayload)
    assert activity.agent_id == profile.importer_id


@pytest.mark.parametrize(
    "license_id", sorted(example_profile(Path(__file__).resolve().parents[2]).licenses)
)
def test_every_allowlisted_licence_maps_with_the_profile_cloud_grant(
    project_root: Path, project_tmp: Path, license_id: str
) -> None:
    profile = _profile_in(project_root, project_tmp)
    rule = profile.licenses[license_id]
    folder = write_folder(
        project_tmp / "src", {"a.png": png_bytes()}, [csv_row("a.png", license_id=license_id)]
    )
    planned = _plan(profile, project_root, folder)
    policy = next(
        r.payload.rights_policy
        for r in planned.records
        if isinstance(r.payload, RightsPolicyPayload)
    )
    assert policy.license_id == license_id
    assert policy.permissions == rights_permissions(rule, profile.cloud_use)
    assert policy.permissions[RightsAction.SEND_TO_CLOUD] is RightsDecision.GRANTED
    assert policy.cloud_retention_allowed is True
    granted = {a for a, d in policy.permissions.items() if d is RightsDecision.GRANTED}
    assert granted == set(rule.granted_actions) | {RightsAction.SEND_TO_CLOUD}
    assert policy.commercial_use_allowed == rule.commercial_use_allowed
    assert any("ShareAlike" in d for d in policy.attribution_duties) == rule.share_alike


def test_licence_override_changes_the_stored_permissions(
    project_root: Path, project_tmp: Path
) -> None:
    base = _profile_in(project_root, project_tmp)
    narrow = base.licenses["CC0-1.0"].model_copy(
        update={"granted_actions": (RightsAction.INDEX_TEXT,)}
    )
    profile = base.model_copy(update={"licenses": {**base.licenses, "CC0-1.0": narrow}})
    folder = write_folder(
        project_tmp / "src", {"a.png": png_bytes()}, [csv_row("a.png", license_id="CC0-1.0")]
    )
    policy = next(
        r.payload.rights_policy
        for r in _plan(profile, project_root, folder).records
        if isinstance(r.payload, RightsPolicyPayload)
    )
    assert RightsAction.USE_AS_EDITOR_INPUT not in policy.permissions
    # A narrower licence row does not narrow the profile-wide cloud choice (decision 498).
    assert policy.permissions[RightsAction.SEND_TO_CLOUD] is RightsDecision.GRANTED


# --- idempotency, dry run, conflicts -----------------------------------------------------


def test_reimport_of_the_same_folder_is_idempotent_and_keeps_curator_decisions(
    project_root: Path, project_tmp: Path
) -> None:
    profile = _profile_in(project_root, project_tmp)
    folder = _two_images(project_tmp / "src")
    store = make_store(project_root, project_tmp)
    first = _run(store, _plan(profile, project_root, folder), profile, project_root)
    heads_before = {
        r.record_id: r.version_id for r in store.list_current(100, require_complete=True)
    }
    events_before = len(store.list_audit_events(500))
    second = _run(store, _plan(profile, project_root, folder), profile, project_root)
    assert (first["status"], second["status"]) == ("imported", "imported")
    assert second["records_created"] == 0
    assert second["already_present"] == len(heads_before)
    heads_after = {
        r.record_id: r.version_id for r in store.list_current(100, require_complete=True)
    }
    assert heads_after == heads_before
    assert len(store.list_audit_events(500)) == events_before


def test_dry_run_validates_everything_and_writes_nothing(
    project_root: Path, project_tmp: Path
) -> None:
    profile = _profile_in(project_root, project_tmp)
    folder = _two_images(project_tmp / "src")
    store = make_store(project_root, project_tmp)
    report = _run(store, _plan(profile, project_root, folder), profile, project_root, commit=False)
    assert report["status"] == "dry_run"
    assert report["records_created"] == report["records_planned"]
    assert store.list_current(100, require_complete=True) == ()
    assert not list((project_tmp / "staging").glob("*"))


def test_changed_catalogue_for_an_existing_record_is_a_conflict_that_writes_nothing(
    project_root: Path, project_tmp: Path
) -> None:
    profile = _profile_in(project_root, project_tmp)
    store = make_store(project_root, project_tmp)
    _run(
        store, _plan(profile, project_root, _two_images(project_tmp / "src")), profile, project_root
    )
    before = store.list_current(100, require_complete=True)
    changed = write_folder(
        project_tmp / "src2",
        {"dogs/a.png": png_bytes((250, 0, 0))},
        [csv_row("dogs/a.png", "Corgi dog", "a different alias")],
    )
    report = _run(store, _plan(profile, project_root, changed), profile, project_root)
    assert report["status"] == "refused"
    assert report["conflicts"]
    assert store.list_current(100, require_complete=True) == before


def test_issue_in_any_row_refuses_the_whole_import(project_root: Path, project_tmp: Path) -> None:
    profile = _profile_in(project_root, project_tmp)
    folder = write_folder(
        project_tmp / "src",
        {"a.png": png_bytes()},
        [csv_row("a.png"), csv_row("b.png", "Beagle dog", license_id="nope")],
    )
    store = make_store(project_root, project_tmp)
    report = _run(store, _plan(profile, project_root, folder), profile, project_root)
    assert report["status"] == "refused"
    assert store.list_current(100, require_complete=True) == ()


# --- chunking ----------------------------------------------------------------------------


def _three_images(folder: Path) -> Path:
    colors = [(250, 0, 0), (0, 250, 0), (0, 0, 250)]
    return write_folder(
        folder,
        {f"i{n}.png": png_bytes(color) for n, color in enumerate(colors)},
        [csv_row(f"i{n}.png", f"Concept {n}") for n in range(3)],
    )


def test_large_sets_are_split_by_image_under_the_existing_limits(
    project_root: Path, project_tmp: Path
) -> None:
    profile = _profile_in(project_root, project_tmp)
    folder = _three_images(project_tmp / "src")
    limits = import_limits(max_records=10)
    store = make_store(project_root, project_tmp, max_records_per_transaction=10)
    planned = _plan(profile, project_root, folder, limits)
    report = _run(store, planned, profile, project_root, limits=limits, per_transaction=10)
    assert report["status"] == "imported"
    assert report["chunks"] >= 2
    heads = store.list_current(100, require_complete=True)
    assert len(heads) == len(planned.records) == 3 * 7 + 3 + 1
    ids = [r.record_id for r in heads]
    assert len(ids) == len(set(ids))


def test_chunks_keep_every_image_group_whole(project_root: Path, project_tmp: Path) -> None:
    profile = _profile_in(project_root, project_tmp)
    planned = _plan(profile, project_root, _three_images(project_tmp / "src"))
    chunks = plan_chunks(
        planned.records,
        planned.sources,
        limits=import_limits(max_records=10),
        max_records_per_transaction=200,
    )
    assert all(isinstance(chunk, ImportChunk) for chunk in chunks)
    for chunk in chunks:
        assets = [r for r in chunk.records if isinstance(r.payload, AssetPayload)]
        assert len(chunk.sources) == len(assets)
        assert len(chunk.records) <= 10


def test_a_group_that_cannot_fit_any_limit_is_refused(
    project_root: Path, project_tmp: Path
) -> None:
    profile = _profile_in(project_root, project_tmp)
    planned = _plan(profile, project_root, _three_images(project_tmp / "src"))
    with pytest.raises(CuratorImportError):
        plan_chunks(
            planned.records,
            planned.sources,
            limits=import_limits(max_records=5),
            max_records_per_transaction=200,
        )
    with pytest.raises(CuratorImportError):
        plan_chunks(
            planned.records,
            planned.sources,
            limits=import_limits(max_total_asset_bytes=300),
            max_records_per_transaction=200,
        )


# --- re-import of a pre-approved set -----------------------------------------------------


def _approved_copy(record: KnowledgeRecord, reviewer: str = AGENT_REVIEWER) -> KnowledgeRecord:
    payload = record.payload
    if isinstance(payload, AssertionPayload):
        payload = AssertionPayload(
            assertion=payload.assertion.model_copy(
                update={
                    "reviewed_by": reviewer,
                    "reviewed_at": NOW,
                    "asserted_by": AGENT_AUTHOR,
                    "status": AssertionStatus.USER_APPROVED,
                }
            )
        )
    if isinstance(payload, ProvenanceActivityPayload):
        payload = payload.model_copy(
            update={"agent_id": reviewer, "activity_type": "reference_review"}
        )
    return KnowledgeRecord(
        record_id=record.record_id,
        version_id=record.version_id,
        domain=record.domain,
        revision_number=1,
        revision_of=None,
        created_at=NOW,
        created_by=AGENT_AUTHOR,
        lifecycle_state=KnowledgeLifecycleState.ACTIVE,
        review=ReviewDecision(state=ReviewState.APPROVED, reviewed_by=reviewer, reviewed_at=NOW),
        payload_sha256=knowledge_payload_sha256(payload),
        payload=payload,
    )


def _approved_set(
    project_root: Path, project_tmp: Path, *, reviewer: str = AGENT_REVIEWER
) -> tuple[Path, Path, importer.PlannedImport]:
    profile = _profile_in(project_root, project_tmp)
    planned = _plan(profile, project_root, _two_images(project_tmp / "src"))
    records = [_approved_copy(record, reviewer) for record in planned.records]
    assets = {path: source.read() for path, source in planned.sources.items()}
    jsonl, archive = write_import_set(
        project_tmp / "approved", [r.model_dump_json() for r in records], assets
    )
    return jsonl, archive, planned


def _reimport(
    project_root: Path, project_tmp: Path, jsonl: Path, archive: Path, **profile_overrides: Any
) -> tuple[importer.PlannedImport, CuratorImportProfile]:
    profile = _profile_in(project_root, project_tmp, **profile_overrides)
    planned = plan_reimport(
        profile,
        project_root=project_root,
        jsonl=jsonl,
        assets=archive,
        limits=import_limits(),
        now=NOW,
    )
    return planned, profile


def test_reimport_strips_every_approval_and_reports_them(
    project_root: Path, project_tmp: Path
) -> None:
    jsonl, archive, original = _approved_set(project_root, project_tmp)
    planned, profile = _reimport(project_root, project_tmp, jsonl, archive)
    assert not planned.issues
    assert len(planned.records) == len(original.records)
    for record in planned.records:
        assert record.lifecycle_state is KnowledgeLifecycleState.DRAFT
        assert record.review.state is ReviewState.PENDING_REVIEW
        assert record.created_by == profile.importer_id
        text = _identity_text(record)
        assert AGENT_REVIEWER not in text
        assert record.review.reviewed_by is None
    store = make_store(project_root, project_tmp)
    report = _run(store, planned, profile, project_root)
    assert report["status"] == "imported"
    ignored = report["ignored_input_approvals"]
    assert ignored["count"] == len(original.records)
    assert ignored["by_reviewer"] == {f"approved by {AGENT_REVIEWER}": len(original.records)}
    assert ignored["record_ids"]
    for record in store.list_current(100, require_complete=True):
        assert record.lifecycle_state is KnowledgeLifecycleState.DRAFT
        assert record.review.state is ReviewState.PENDING_REVIEW


def test_reimport_rewrites_agent_provenance_and_assertion_review(
    project_root: Path, project_tmp: Path
) -> None:
    jsonl, archive, _ = _approved_set(project_root, project_tmp)
    planned, profile = _reimport(project_root, project_tmp, jsonl, archive)
    for record in planned.records:
        payload = record.payload
        if isinstance(payload, ProvenanceActivityPayload):
            assert payload.agent_id == profile.importer_id
            assert payload.activity_type == "curator_reimport"
            assert payload.input_version_ids == ()
        if isinstance(payload, AssertionPayload):
            assert payload.assertion.reviewed_by is None
            assert payload.assertion.reviewed_at is None
            assert payload.assertion.status is AssertionStatus.UNVERIFIED


def test_reimport_of_unknown_licence_is_an_issue_and_cloud_grants_are_replaced(
    project_root: Path, project_tmp: Path
) -> None:
    jsonl, archive, original = _approved_set(project_root, project_tmp)
    tampered: list[str] = []
    for line in jsonl.read_text(encoding="utf-8").splitlines():
        record = KnowledgeRecord.model_validate_json(line)
        if isinstance(record.payload, RightsPolicyPayload):
            policy = record.payload.rights_policy
            granted = {**policy.permissions, RightsAction.SEND_TO_CLOUD: RightsDecision.GRANTED}
            payload = RightsPolicyPayload(
                rights_policy=policy.model_copy(update={"permissions": granted})
            )
            record = record.model_copy(
                update={"payload": payload, "payload_sha256": knowledge_payload_sha256(payload)}
            )
        tampered.append(record.model_dump_json())
    sources = {path: source.read() for path, source in original.sources.items()}
    jsonl2, archive2 = write_import_set(project_tmp / "tampered", tampered, sources)
    # The grant comes from the profile only (decision 498): a denied profile replaces it ...
    planned, _ = _reimport(project_root, project_tmp, jsonl2, archive2, cloud_use="denied")
    assert not planned.issues
    for record in planned.records:
        if isinstance(record.payload, RightsPolicyPayload):
            policy = record.payload.rights_policy
            assert policy.permissions[RightsAction.SEND_TO_CLOUD] is RightsDecision.DENIED
            assert policy.cloud_retention_allowed is None
    assert any(note.code == "rights_permissions_replaced" for note in planned.notes)
    # ... and a granted profile writes both the grant and the retention statement.
    granted_plan, _ = _reimport(project_root, project_tmp, jsonl2, archive2)
    for record in granted_plan.records:
        if isinstance(record.payload, RightsPolicyPayload):
            policy = record.payload.rights_policy
            assert policy.permissions[RightsAction.SEND_TO_CLOUD] is RightsDecision.GRANTED
            assert policy.cloud_retention_allowed is True
    narrow = {n: r for n, r in example_profile(project_root).licenses.items() if n != "CC0-1.0"}
    unknown, _ = _reimport(project_root, project_tmp, jsonl, archive, licenses=narrow)
    assert "unknown_license" in _codes(unknown.issues)
    assert unknown.records == ()


def test_reimport_is_idempotent(project_root: Path, project_tmp: Path) -> None:
    jsonl, archive, _ = _approved_set(project_root, project_tmp)
    planned, profile = _reimport(project_root, project_tmp, jsonl, archive)
    store = make_store(project_root, project_tmp)
    first = _run(store, planned, profile, project_root)
    again, _ = _reimport(project_root, project_tmp, jsonl, archive)
    second = _run(store, again, profile, project_root)
    assert first["records_created"] == len(planned.records)
    assert second["records_created"] == 0
    assert second["status"] == "imported"


def test_reimport_validates_the_source_with_the_real_import_validator(
    project_root: Path, project_tmp: Path
) -> None:
    jsonl, archive, _ = _approved_set(project_root, project_tmp)
    profile = _profile_in(project_root, project_tmp)
    with pytest.raises(CuratorImportError):
        plan_reimport(
            profile,
            project_root=project_root,
            jsonl=jsonl,
            assets=None,
            limits=import_limits(),
            now=NOW,
        )
    archive.write_bytes(archive.read_bytes()[:-30])
    with pytest.raises(CuratorImportError):
        plan_reimport(
            profile,
            project_root=project_root,
            jsonl=jsonl,
            assets=archive,
            limits=import_limits(),
            now=NOW,
        )


def test_reimport_refuses_revision_chains_and_non_importable_lifecycles(
    project_root: Path, project_tmp: Path
) -> None:
    jsonl, _archive, _ = _approved_set(project_root, project_tmp)
    profile = _profile_in(project_root, project_tmp)
    records = [
        KnowledgeRecord.model_validate_json(line)
        for line in jsonl.read_text(encoding="utf-8").splitlines()
    ]
    withdrawn = records[0].model_copy(update={"lifecycle_state": KnowledgeLifecycleState.WITHDRAWN})
    _, _, issues = neutralize_records([withdrawn], profile, now=NOW)
    assert _codes(issues) == ["non_importable_lifecycle"]
    revised = records[0].model_copy(update={"revision_number": 2, "revision_of": "earlier-v1"})
    _, _, chain = neutralize_records([revised], profile, now=NOW)
    assert _codes(chain) == ["revision_chain_unsupported"]


# --- drafts-only invariant (property) ----------------------------------------------------

_REVIEWER = st.from_regex(r"zz[a-z0-9]{6,20}", fullmatch=True)


@settings(max_examples=40, deadline=None)
@given(
    reviewer=_REVIEWER,
    author=_REVIEWER,
    lifecycle=st.sampled_from([KnowledgeLifecycleState.ACTIVE, KnowledgeLifecycleState.DRAFT]),
    keep=st.lists(st.booleans(), min_size=1, max_size=40),
)
def test_property_no_imported_record_is_ever_approved_or_active(
    reviewer: str, author: str, lifecycle: KnowledgeLifecycleState, keep: list[bool]
) -> None:
    root = Path(__file__).resolve().parents[2]
    profile = example_profile(root)
    base = _BASE_RECORDS()
    chosen = [record for record, flag in zip(base, keep * len(base), strict=False) if flag] or base[
        :1
    ]
    approved = []
    for record in chosen:
        copy = _approved_copy(record, reviewer)
        approved.append(copy.model_copy(update={"created_by": author}))
    neutral, notes, issues = neutralize_records(approved, profile, now=NOW)
    assert not issues
    assert len(neutral) == len(approved)
    assert len(notes) >= len(approved)
    for record in neutral:
        assert record.lifecycle_state is KnowledgeLifecycleState.DRAFT
        assert record.review.state is ReviewState.PENDING_REVIEW
        assert record.review.reviewed_by is None and record.review.reviewed_at is None
        assert record.created_by == profile.importer_id
        dumped = _identity_text(record)
        assert reviewer not in dumped
        assert author not in dumped
        assert record.payload_sha256 == knowledge_payload_sha256(record.payload)


_CACHE: list[KnowledgeRecord] = []


def _BASE_RECORDS() -> list[KnowledgeRecord]:  # noqa: N802
    if not _CACHE:
        root = Path(__file__).resolve().parents[2]
        profile = example_profile(root, cloud_use="granted")
        folder_files = {"a.png": png_bytes((9, 9, 9)), "b.png": png_bytes((99, 9, 9))}
        # Planning needs real files; build them in memory through the profile builders.
        import tempfile

        with tempfile.TemporaryDirectory(dir=root / ".tmp") as scratch:
            folder = write_folder(
                Path(scratch) / "src",
                folder_files,
                [
                    csv_row("a.png", "Corgi dog"),
                    csv_row("b.png", "Beagle dog", license_id="CC0-1.0"),
                ],
            )
            planned = plan_folder_import(
                profile,
                project_root=root,
                source_dir=folder,
                catalogue=None,
                limits=import_limits(),
                now=NOW,
            )
        _CACHE.extend(planned.records)
    return list(_CACHE)


_NAMES = st.text(
    alphabet=st.characters(whitelist_categories=("Lu", "Ll", "Nd"), max_codepoint=0x24F),
    min_size=1,
    max_size=24,
).filter(lambda value: value.strip() == value and value)


@settings(max_examples=25, deadline=None)
@given(concepts=st.lists(_NAMES, min_size=1, max_size=3, unique_by=str.casefold))
def test_property_folder_import_only_produces_pending_drafts(concepts: list[str]) -> None:
    root = Path(__file__).resolve().parents[2]
    profile = example_profile(root, cloud_use="granted")
    import tempfile

    with tempfile.TemporaryDirectory(dir=root / ".tmp") as scratch:
        images = {f"i{n}.png": png_bytes((n * 40 + 5, 10, 10)) for n in range(len(concepts))}
        folder = write_folder(
            Path(scratch) / "src",
            images,
            [csv_row(f"i{n}.png", name) for n, name in enumerate(concepts)],
        )
        planned = plan_folder_import(
            profile,
            project_root=root,
            source_dir=folder,
            catalogue=None,
            limits=import_limits(),
            now=NOW,
        )
    assert not planned.issues
    assert planned.records
    for record in planned.records:
        assert record.lifecycle_state is KnowledgeLifecycleState.DRAFT
        assert record.review.state is ReviewState.PENDING_REVIEW
        assert record.review.reviewed_by is None
        if isinstance(record.payload, RightsPolicyPayload):
            permissions = record.payload.rights_policy.permissions
            assert permissions[RightsAction.SEND_TO_CLOUD] is RightsDecision.GRANTED


def test_the_import_stamps_the_concept_kind_on_an_asset_only_when_the_profile_says_so(
    project_root: Path, project_tmp: Path
) -> None:
    folder = _two_images(project_tmp / "src")

    def asset_kinds(profile: CuratorImportProfile) -> set[Any]:
        planned = _plan(profile, project_root, folder)
        return {
            record.payload.asset.concept_kind
            for record in planned.records
            if record.kind is KnowledgeRecordKind.ASSET
        }

    off = _profile_in(project_root, project_tmp)
    assert off.stamp_asset_concept_kind is False
    assert asset_kinds(off) == {None}
    on = _profile_in(project_root, project_tmp, stamp_asset_concept_kind=True)
    assert asset_kinds(on) == {on.concept_kind}
    # Off keeps the stored asset bytes (no new key), so no stored digest moves by default.
    planned = _plan(off, project_root, folder)
    for record in planned.records:
        if record.kind is KnowledgeRecordKind.ASSET:
            assert "concept_kind" not in record.payload.asset.model_dump(mode="json")
