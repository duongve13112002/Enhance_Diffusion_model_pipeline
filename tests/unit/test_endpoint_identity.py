"""Replica identity from keyed service-info (pre-mortem class 16, labelled documents only)."""

from __future__ import annotations

from typing import Any

import pytest
from hypothesis import given
from hypothesis import strategies as st

from image_correction.endpoint_identity import (
    dino_identity_of,
    embedding_identity_of,
    ocr_identity_of,
    sam3_identity_of,
    vlm_identity_of,
)

DOCS: list[tuple[Any, dict[str, Any], str]] = [
    (
        dino_identity_of,
        {"schema": "dino-v1", "identity_sha256": "a" * 64, "model": "m", "dimensions": 8},
        "model",
    ),
    (
        embedding_identity_of,
        {
            "service": "managed-embedding",
            "model": "m",
            "dimensions": 8,
            "family": "f",
            "identity": "i",
        },
        "family",
    ),
    (sam3_identity_of, {"service": "sam3-segmentation", "provenance": "p"}, "provenance"),
    (vlm_identity_of, {"service": "qwen-vlm-gateway", "model": "m"}, "model"),
    (
        ocr_identity_of,
        {"schema": "ocr-v1", "identity_sha256": "b" * 64, "model": "m", "reader": "surya"},
        "reader",
    ),
]


@pytest.mark.parametrize(("identity_of", "document", "field"), DOCS)
def test_the_identity_is_a_digest_of_artifact_fields_only(
    identity_of: Any, document: dict[str, Any], field: str
) -> None:
    identity = identity_of(document)
    assert isinstance(identity, str) and len(identity) == 64
    # Per-process values never change it (replica id, counters, capacity, residency).
    noisy = {**document, "replica_id": "r9", "signals": {"capacity": {"requests_active": 3}}}
    assert identity_of(noisy) == identity
    assert identity_of({**document, field: "different"}) != identity


@pytest.mark.parametrize(("identity_of", "document", "field"), DOCS)
def test_a_document_that_is_not_the_expected_service_or_is_incomplete_has_no_identity(
    identity_of: Any, document: dict[str, Any], field: str
) -> None:
    key = "schema" if "schema" in document else "service"
    assert identity_of({**document, key: "someone-else"}) is None
    assert identity_of({k: v for k, v in document.items() if k != field}) is None
    assert identity_of({**document, field: None}) is None
    assert identity_of({**document, field: True}) is None
    assert identity_of({}) is None


@given(
    st.dictionaries(st.text(max_size=6), st.one_of(st.none(), st.integers(), st.text(max_size=6)))
)
def test_property_an_arbitrary_document_never_raises_and_never_verifies_a_stranger(
    document: dict[str, Any],
) -> None:
    for identity_of, _, _ in DOCS:
        assert identity_of(document) is None or document.get("service", document.get("schema")) in {
            "dino-v1",
            "ocr-v1",
            "managed-embedding",
            "sam3-segmentation",
            "qwen-vlm-gateway",
        }


def test_two_services_with_equal_fields_do_not_share_an_identity() -> None:
    first = vlm_identity_of({"service": "qwen-vlm-gateway", "model": "m"})
    other = sam3_identity_of({"service": "sam3-segmentation", "provenance": "m"})
    assert first != other
