"""R3-A2 configuration, raster validation and content-addressed blob reads.

Images are generated in memory with Pillow; blobs live in a test-owned store under the
per-test project-local temporary directory. No key file is created or read here.
"""

from __future__ import annotations

import hashlib
import io
import math
import os
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest
import yaml
from hypothesis import given
from hypothesis import strategies as st
from PIL import Image
from pydantic import ValidationError

from image_correction.config import RuntimeSettings
from image_correction.knowledge_import import KnowledgeImportError, validate_raster_image
from image_correction.knowledge_store import (
    KnowledgeBlobTooLargeError,
    KnowledgeBlobUnavailableError,
    KnowledgeStore,
)
from tests.support.embedding_service_profile import managed_knowledge_dev_payload
from tests.support.tracked_configs import tracked_configs
from tests.unit import test_knowledge_auto_bundle_service as service_fixture
from tests.unit import test_knowledge_index as index_fixture

ALL_SCOPES = ["auto_bundles:create", "auto_bundles:read", "auto_bundles:blobs:read"]


def _payload(project_root: Path) -> dict[str, Any]:
    # The managed knowledge embedding the dev profile carried before decision 426.
    return managed_knowledge_dev_payload(project_root)


def _enabled(payload: dict[str, Any]) -> dict[str, Any]:
    payload["knowledge"]["auto_bundle"].update(
        enabled=True,
        principals={
            "correction_retrieval": {
                "api_key_file": ".secrets/knowledge-service.key",
                "scopes": ALL_SCOPES,
            },
            "generation_retrieval": {
                "api_key_file": ".secrets/knowledge-generation.key",
                "scopes": ALL_SCOPES,
            },
        },
    )
    return payload


# Profiles and overrides.


def test_every_knowledge_profile_declares_the_route_disabled(project_root: Path) -> None:
    declared = 0
    for path in sorted(tracked_configs(project_root, "*.yaml")):
        raw = yaml.safe_load(path.read_text(encoding="utf-8"))
        # Overlay fragments (no schema_version) enable a route on purpose and never load alone.
        if not isinstance(raw, dict) or "schema_version" not in raw:
            continue
        knowledge = raw.get("knowledge")
        if not isinstance(knowledge, dict):
            continue
        auto = knowledge.get("auto_bundle")
        assert isinstance(auto, dict), path
        assert auto["enabled"] is False, path
        assert "service_principal" not in auto, path
        assert set(auto["principals"]) <= {"correction_retrieval", "generation_retrieval"}, path
        assert "correction_retrieval" in auto["principals"], path
        assert all(item["api_key_file"] is None for item in auto["principals"].values()), path
        assert set(auto) == {
            "enabled",
            "min_dense_cosine",
            "per_keyword_max_references",
            "max_keywords",
            "max_age_seconds",
            "min_rights_validity_seconds",
            "deadline_margin_seconds",
            "principals",
            "blobs",
        }, path
        declared += 1
    # Standalone embedding profiles (decision 364) carry no knowledge section and are not counted.
    assert declared >= 13


def test_dev_profile_values_and_a_full_override(project_root: Path) -> None:
    dev = RuntimeSettings.model_validate(_payload(project_root)).knowledge
    assert dev is not None
    auto = dev.auto_bundle
    assert (auto.enabled, auto.min_dense_cosine, auto.per_keyword_max_references) == (
        False,
        0.42,  # decision 566: the user's N059 dense gate for the VL-2B engine (profile value)
        2,
    )
    assert (
        auto.max_keywords,
        auto.max_age_seconds,
        auto.min_rights_validity_seconds,
        auto.deadline_margin_seconds,
    ) == (8, 7800, 7800, 600)
    assert set(auto.principals) == {"correction_retrieval", "generation_retrieval"}
    for principal in auto.principals.values():
        assert principal.api_key_file is None
        assert principal.scopes == tuple(ALL_SCOPES)
    assert auto.blobs.max_blob_bytes == 16_777_216
    assert auto.blobs.allowed_media_types == ("image/png", "image/jpeg", "image/webp")
    payload = _enabled(_payload(project_root))
    payload["knowledge"]["auto_bundle"].update(
        min_dense_cosine=-0.25,
        per_keyword_max_references=16,
        max_keywords=32,
        max_age_seconds=31_536_000,
        min_rights_validity_seconds=31_535_999,
        deadline_margin_seconds=1,
        blobs={"max_blob_bytes": 1, "allowed_media_types": ["image/webp"]},
    )
    payload["knowledge"]["auto_bundle"]["principals"]["correction_retrieval"]["scopes"] = [
        "auto_bundles:read"
    ]
    overridden = RuntimeSettings.model_validate(payload).knowledge
    assert overridden is not None
    auto = overridden.auto_bundle
    assert (auto.enabled, auto.min_dense_cosine, auto.per_keyword_max_references) == (
        True,
        -0.25,
        16,
    )
    assert (
        auto.max_keywords,
        auto.max_age_seconds,
        auto.min_rights_validity_seconds,
        auto.deadline_margin_seconds,
    ) == (32, 31_536_000, 31_535_999, 1)
    correction = auto.principals["correction_retrieval"]
    assert correction.api_key_file == ".secrets/knowledge-service.key"
    assert correction.scopes == ("auto_bundles:read",)
    assert auto.principals["generation_retrieval"].scopes == tuple(ALL_SCOPES)
    assert (auto.blobs.max_blob_bytes, auto.blobs.allowed_media_types) == (1, ("image/webp",))


Mutation = Callable[[dict[str, Any]], None]


def _auto_set(**values: object) -> Mutation:
    def mutate(payload: dict[str, Any]) -> None:
        payload["knowledge"]["auto_bundle"].update(values)

    return mutate


def _principal_set(principal_id: str = "correction_retrieval", **values: object) -> Mutation:
    def mutate(payload: dict[str, Any]) -> None:
        payload["knowledge"]["auto_bundle"]["principals"][principal_id].update(values)

    return mutate


def _blobs_set(**values: object) -> Mutation:
    def mutate(payload: dict[str, Any]) -> None:
        payload["knowledge"]["auto_bundle"]["blobs"].update(values)

    return mutate


def _section_set(section: str, **values: object) -> Mutation:
    def mutate(payload: dict[str, Any]) -> None:
        payload["knowledge"][section].update(values)

    return mutate


def _drop(name: str) -> Mutation:
    def mutate(payload: dict[str, Any]) -> None:
        del payload["knowledge"]["auto_bundle"][name]

    return mutate


@pytest.mark.parametrize(
    ("mutation", "message"),
    [
        (_principal_set(api_key_file=None), "requires a service key file"),
        (_auto_set(enabled="true"), "valid boolean"),
        (_principal_set(api_key_file=".secrets/nested/service.key"), "direct child of .secrets"),
        (_principal_set(api_key_file="keys/service.key"), "direct child of .secrets"),
        (_principal_set(api_key_file="/abs/.secrets/service.key"), "direct child of .secrets"),
        (_principal_set(scopes=[]), "at least 1 item"),
        (_principal_set(scopes=["auto_bundles:read", "auto_bundles:read"]), "must be unique"),
        (_principal_set(scopes=["auto_bundles:read", "curator:write"]), "not a protocol scope"),
        (_blobs_set(allowed_media_types=[]), "at least 1 item"),
        (_blobs_set(allowed_media_types=["image/gif"]), "no raster decode check"),
        (_blobs_set(allowed_media_types=["image/png", "image/png"]), "must be unique"),
        (_blobs_set(max_blob_bytes=0), "greater than or equal to 1"),
        (_blobs_set(max_blob_bytes=67_108_865), "API response boundary"),
        (_auto_set(min_dense_cosine=1.5), "less than or equal to 1"),
        (_auto_set(min_dense_cosine=-1.5), "greater than or equal to -1"),
        (_auto_set(min_dense_cosine=math.nan), "min_dense_cosine"),
        (_auto_set(per_keyword_max_references=0), "greater than or equal to 1"),
        (_auto_set(per_keyword_max_references=-1), "greater than or equal to 1"),
        # Decision 315: no source ceiling of 16; the index candidate limit is the relation.
        (_auto_set(per_keyword_max_references=1_000_000), "exceeds the index candidate limit"),
        (_auto_set(per_keyword_max_references="2"), "valid integer"),
        (_auto_set(max_keywords=33), "one embedding batch"),
        (_auto_set(max_age_seconds=0), "greater than or equal to 1"),
        (_auto_set(min_rights_validity_seconds=-1), "greater than or equal to 0"),
        (_auto_set(deadline_margin_seconds=0), "greater than or equal to 1"),
        (_auto_set(deadline_margin_seconds="600"), "valid integer"),
        (_auto_set(fused_threshold=0.7), "Extra inputs are not permitted"),
        (_drop("max_age_seconds"), "declare every setting explicitly"),
        (_drop("deadline_margin_seconds"), "declare every setting explicitly"),
        (
            _section_set("api", enable_index=False, enable_retrieval=False, enable_bundles=False),
            "requires the knowledge index, retrieval and bundle service",
        ),
        (
            lambda payload: (
                _auto_set(max_keywords=9)(payload),
                _section_set("embedding", max_total_characters=32_768)(payload),
            ),
            "embedding character budget",
        ),
        (
            _section_set("api", inbound_api_key_file=".secrets/knowledge-service.key"),
            "must not be shared",
        ),
    ],
)
def test_enabled_route_configuration_fails_closed(
    project_root: Path, mutation: Mutation, message: str
) -> None:
    payload = _enabled(_payload(project_root))
    mutation(payload)
    with pytest.raises(ValidationError, match=message):
        RuntimeSettings.model_validate(payload)


def test_disabled_route_cannot_claim_a_service_key(project_root: Path) -> None:
    payload = _payload(project_root)
    _principal_set(api_key_file=".secrets/knowledge-service.key")(payload)
    with pytest.raises(ValidationError, match="cannot claim a service key"):
        RuntimeSettings.model_validate(payload)


def test_disabled_route_skips_the_cross_component_checks(project_root: Path) -> None:
    # A disabled route drives no component, so a smaller embedding batch elsewhere in the
    # profile stays valid; enabling the same profile fails before any listener starts.
    payload = _payload(project_root)
    _section_set("embedding", max_batch_inputs=4)(payload)
    knowledge = RuntimeSettings.model_validate(payload).knowledge
    assert knowledge is not None
    assert knowledge.auto_bundle.max_keywords > knowledge.embedding.max_batch_inputs
    with pytest.raises(ValidationError, match="one embedding batch"):
        RuntimeSettings.model_validate(_enabled(payload))


@pytest.mark.parametrize("references", [17, 20])
def test_per_keyword_k_above_the_former_ceiling_of_16_loads_within_the_candidate_limit(
    project_root: Path, references: int
) -> None:
    # Decision 315: the source ceiling of 16 is gone; only the index candidate limit (the
    # profile's own value, at least 20) bounds the field, so 17 and the limit itself load.
    payload = _enabled(_payload(project_root))
    payload["knowledge"]["auto_bundle"]["per_keyword_max_references"] = references
    knowledge = RuntimeSettings.model_validate(payload).knowledge
    assert knowledge is not None
    assert knowledge.auto_bundle.per_keyword_max_references == references
    assert references <= knowledge.index.candidate_limit


def test_per_keyword_k_is_bounded_by_the_index_candidate_limit(project_root: Path) -> None:
    # The field has no source ceiling (decision 315); the cross-check against the profile's
    # index candidate limit is the only upper bound.
    knowledge = RuntimeSettings.model_validate(_enabled(_payload(project_root))).knowledge
    assert knowledge is not None
    narrowed = knowledge.model_copy(
        update={"index": knowledge.index.model_copy(update={"candidate_limit": 1})}
    )
    with pytest.raises(ValueError, match="index candidate limit"):
        narrowed._validate_auto_bundle_limits()


# Raster validation (ATK-PRO-04; the decode pixel bound also guards ATK-PRO-03).


def _image(fmt: str, size: tuple[int, int] = (4, 3), **save: Any) -> bytes:
    buffer = io.BytesIO()
    Image.new("RGB", size, (90, 40, 10)).save(buffer, format=fmt, **save)
    return buffer.getvalue()


@pytest.mark.parametrize(
    ("fmt", "media"), [("PNG", "image/png"), ("JPEG", "image/jpeg"), ("WEBP", "image/webp")]
)
def test_allowed_rasters_decode_with_their_container_type(fmt: str, media: str) -> None:
    raster = validate_raster_image(_image(fmt), max_image_pixels=12)
    assert (raster.media_type, raster.width, raster.height) == (media, 4, 3)
    with pytest.raises(KnowledgeImportError):
        validate_raster_image(_image(fmt), max_image_pixels=11)


def _apng() -> bytes:
    buffer = io.BytesIO()
    frames = [Image.new("RGB", (4, 3), color) for color in ((1, 2, 3), (4, 5, 6))]
    frames[0].save(buffer, format="PNG", save_all=True, append_images=frames[1:])
    return buffer.getvalue()


@pytest.mark.parametrize(
    "data",
    [
        b"",
        b'<svg xmlns="http://www.w3.org/2000/svg" width="4" height="3"></svg>',
        b"<!doctype html><html><body>not an image</body></html>",
        b"%PDF-1.7\n%\xe2\xe3\xcf\xd3\n",
        b"GIF89a\x04\x00\x03\x00\x00\x00\x00;",
        _image("PNG")[:-8],
        _image("PNG") + b"<script>alert(1)</script>",
        _image("JPEG") + _image("PNG"),
        b"\xff\xd8\xff" + _image("PNG"),
        b"\x89PNG\r\n\x1a\n" + _image("JPEG"),
        _image("WEBP")[:-4],
        _apng(),
    ],
    ids=[
        "empty",
        "svg",
        "html",
        "pdf",
        "gif",
        "png-truncated",
        "png-trailing-script",
        "jpeg-png-polyglot",
        "jpeg-magic-png-body",
        "png-magic-jpeg-body",
        "webp-truncated",
        "animated-png",
    ],
)
def test_non_rasters_polyglots_and_truncations_are_refused(data: bytes) -> None:
    with pytest.raises(KnowledgeImportError):
        validate_raster_image(data, max_image_pixels=1_000_000)


_VALID_PNG = _image("PNG")


@given(st.integers(min_value=0, max_value=len(_VALID_PNG) - 1), st.integers(1, 255))
def test_corrupted_rasters_fail_only_with_the_import_error_property(
    position: int, flip: int
) -> None:
    data = bytearray(_VALID_PNG)
    data[position] ^= flip
    try:
        raster = validate_raster_image(bytes(data), max_image_pixels=1_000_000)
    except KnowledgeImportError:
        return
    # A surviving mutation (an ancillary byte) still decodes as the same PNG geometry.
    assert (raster.media_type, raster.width, raster.height) == ("image/png", 4, 3)


# Content-addressed blob reads (ATK-PRO-02, PRO-03, PRO-05).


def _blob_store(project_root: Path, project_tmp: Path) -> tuple[KnowledgeStore, bytes, str]:
    store = index_fixture._store(project_root, project_tmp)
    data = _image("PNG")
    digest = service_fixture._seed(store, data)
    return store, data, digest


def test_read_blob_returns_verified_bytes_within_the_bound(
    project_root: Path, project_tmp: Path
) -> None:
    store, data, digest = _blob_store(project_root, project_tmp)
    assert store.read_blob(digest, max_bytes=len(data)) == data
    with pytest.raises(KnowledgeBlobTooLargeError):
        store.read_blob(digest, max_bytes=len(data) - 1)
    missing = hashlib.sha256(b"absent").hexdigest()
    with pytest.raises(KnowledgeBlobUnavailableError) as caught:
        store.read_blob(missing, max_bytes=len(data))
    assert not isinstance(caught.value, KnowledgeBlobTooLargeError)


@pytest.mark.parametrize(
    "blob_id",
    [
        "",
        "../" + "a" * 61,
        "A" * 64,
        "a" * 63,
        "a" * 65,
        "a" * 63 + "/",
        "a" * 63 + "\\",
        "..\\" + "a" * 61,
        None,
        7,
    ],
)
def test_read_blob_accepts_only_a_lowercase_sha256(
    project_root: Path, project_tmp: Path, blob_id: object
) -> None:
    store, data, _ = _blob_store(project_root, project_tmp)
    with pytest.raises(KnowledgeBlobUnavailableError):
        store.read_blob(blob_id, max_bytes=len(data))  # type: ignore[arg-type]


@pytest.mark.parametrize("bound", [0, -1, True, 1.5, None])
def test_read_blob_requires_a_positive_integer_bound(
    project_root: Path, project_tmp: Path, bound: object
) -> None:
    store, _, digest = _blob_store(project_root, project_tmp)
    with pytest.raises(ValueError):
        store.read_blob(digest, max_bytes=bound)  # type: ignore[arg-type]


def test_read_blob_refuses_changed_content_without_poisoning_the_store(
    project_root: Path, project_tmp: Path
) -> None:
    store, data, digest = _blob_store(project_root, project_tmp)
    path = next(store.blob_root.rglob(digest))
    path.write_bytes(data[:-1] + bytes([data[-1] ^ 1]))
    with pytest.raises(KnowledgeBlobUnavailableError):
        store.read_blob(digest, max_bytes=len(data))
    path.write_bytes(data)
    assert store.read_blob(digest, max_bytes=len(data)) == data


def test_read_blob_refuses_a_link_in_place_of_the_blob(
    project_root: Path, project_tmp: Path
) -> None:
    store, data, digest = _blob_store(project_root, project_tmp)
    path = next(store.blob_root.rglob(digest))
    target = project_tmp / "outside.png"
    target.write_bytes(data)
    path.unlink()
    try:
        os.symlink(target, path)
    except OSError as error:
        pytest.skip(f"symbolic links are unavailable on this host: {error.__class__.__name__}")
    with pytest.raises(KnowledgeBlobUnavailableError):
        store.read_blob(digest, max_bytes=len(data))
