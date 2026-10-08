"""Contract tests for the approved embedding families and their served identity (R3-E2).

Evidence class: ``unit``. The family contract is one fail-closed function shared by the
profile schema and the injected managed settings; the identity is the binding set of the
A2 threshold-set digest v2 (PM decision 162c).
"""

from __future__ import annotations

import hashlib
from typing import Any

import pytest
from hypothesis import given
from hypothesis import strategies as st

from image_correction.embedding_families import (
    EMBEDDINGGEMMA2_FAMILY,
    EMBEDDINGGEMMA2_MODEL,
    EMBEDDINGGEMMA2_PROMPT_TEMPLATE_ID,
    EMBEDDINGGEMMA2_REVISION,
    QWEN3_EMBEDDING_FAMILY,
    QWEN3_EMBEDDING_MODEL_ID,
    QWEN3_EMBEDDING_REVISION_ID,
    QWEN3_PROMPT_TEMPLATE_ID,
    approved_identity,
    embeddinggemma2_prompt_identity,
    prompt_sha256,
    qwen3_prompt_identity,
    qwen3_query_prompt_prefix,
    validate_embedding_family_contract,
)
from image_correction.qwen_embedding_backend import format_qwen_embedding_query

# The exact prompt strings of the pinned snapshot's config_sentence_transformers.json
# (read on CPU in R3-E2); the identity hashes are derived from these bytes.
GEMMA_QUERY_PROMPT = "task: search result | query: "
GEMMA_DOCUMENT_PROMPT = "title: none | text: "

_IMAGE_BOUNDS: dict[str, Any] = {
    "image_max_soft_tokens": 280,
    "max_images_per_input": 1,
    "max_image_bytes": 16_777_216,
    "max_image_pixels": 16_777_216,
    "allowed_image_media_types": ("image/png", "image/jpeg", "image/webp"),
}
_TEXT_ONLY: dict[str, Any] = {
    "modalities": ("text",),
    "image_max_soft_tokens": None,
    "max_images_per_input": None,
    "max_image_bytes": None,
    "max_image_pixels": None,
    "allowed_image_media_types": (),
}
_SERVER_OWNED: dict[str, Any] = {
    "managed": False,
    "prompt_owner": "server",
    "backend_extension_policy": "input_kind_header_v1",
}


def _gemma(**overrides: object) -> dict[str, Any]:
    values: dict[str, Any] = {
        "family": EMBEDDINGGEMMA2_FAMILY,
        "model": EMBEDDINGGEMMA2_MODEL,
        "revision": EMBEDDINGGEMMA2_REVISION,
        "managed": True,
        "instruction": None,
        "query_prompt_name": "SearchQuery",
        "document_prompt_name": "Document",
        "dimensions": 768,
        "dtype": "bfloat16",
        "max_length_tokens": 8_192,
        "modalities": ("text", "image"),
        **_IMAGE_BOUNDS,
    }
    values.update(overrides)
    return values


def _external_gemma(**overrides: object) -> dict[str, Any]:
    return _gemma(
        **{
            **_TEXT_ONLY,
            **_SERVER_OWNED,
            "revision": "external-backend-revision",
            "query_prompt_name": None,
            "document_prompt_name": None,
            "dtype": None,
            "max_length_tokens": None,
            **overrides,
        }
    )


def _qwen(**overrides: object) -> dict[str, Any]:
    values: dict[str, Any] = {
        "family": QWEN3_EMBEDDING_FAMILY,
        "model": QWEN3_EMBEDDING_MODEL_ID,
        "revision": QWEN3_EMBEDDING_REVISION_ID,
        "managed": True,
        "instruction": "Retrieve evidence.",
        "query_prompt_name": None,
        "document_prompt_name": None,
        "dimensions": 1_024,
        "dtype": "float16",
        "max_length_tokens": 512,
        **_TEXT_ONLY,
    }
    values.update(overrides)
    return values


def test_approved_identities_are_the_pinned_revisions() -> None:
    assert approved_identity(QWEN3_EMBEDDING_FAMILY) == (
        "Qwen/Qwen3-Embedding-0.6B",
        "97b0c614be4d77ee51c0cef4e5f07c00f9eb65b3",
    )
    assert approved_identity(EMBEDDINGGEMMA2_FAMILY) == (
        "google/embeddinggemma-2",
        "914f7f89142e33e77833254d9c9b90c3cef7303b",
    )
    for unknown in ("", "EmbeddingGemma2", "embeddinggemma", "qwen3"):
        with pytest.raises(ValueError, match="not approved"):
            approved_identity(unknown)


@pytest.mark.parametrize(
    "values",
    [
        _gemma(),
        _gemma(**_TEXT_ONLY),
        _gemma(dtype="float32", dimensions=128, query_prompt_name="CodeRetrieval"),
        _gemma(query_prompt_name="QuestionAnswering", dimensions=256),
        _gemma(query_prompt_name="FactChecking", dimensions=512),
        _gemma(image_max_soft_tokens=1_120, max_length_tokens=1_124),
        _external_gemma(),
        _qwen(),
        _qwen(managed=False, prompt_owner="client", backend_extension_policy="forbid"),
        _qwen(instruction=None, **_SERVER_OWNED),
    ],
)
def test_valid_family_contracts_are_accepted(values: dict[str, Any]) -> None:
    validate_embedding_family_contract(**values)


@pytest.mark.parametrize(
    ("values", "message"),
    [
        (_gemma(dtype="float16"), "rejects float16"),
        (_gemma(dtype=None), "rejects float16"),
        (_gemma(modalities=("text", "video")), "'video' is unsupported"),
        (_gemma(modalities=("text", "audio")), "'audio' is unsupported"),
        (_gemma(modalities=("text", "IMAGE")), "'IMAGE' is unsupported"),
        (_gemma(modalities=("image",)), "must include text"),
        (_gemma(modalities=()), "non-empty unique"),
        (_gemma(modalities=("text", "text")), "non-empty unique"),
        (_gemma(query_prompt_name="Document"), "query prompt name"),
        (_gemma(query_prompt_name="searchquery"), "query prompt name"),
        (_gemma(query_prompt_name=None), "query prompt name"),
        (_gemma(document_prompt_name="SearchQuery"), "document prompt name"),
        (_gemma(document_prompt_name="Retrieval-document"), "document prompt name"),
        (_gemma(document_prompt_name=None), "document prompt name"),
        (_gemma(revision="0" * 40), "approved artifact"),
        (_gemma(revision=QWEN3_EMBEDDING_REVISION_ID), "approved artifact"),
        (_gemma(model=QWEN3_EMBEDDING_MODEL_ID), "approved artifact"),
        (_external_gemma(model=QWEN3_EMBEDDING_MODEL_ID), "does not match the model"),
        (_gemma(instruction="Retrieve evidence."), "takes no instruction"),
        (_gemma(dimensions=1_024), "dimensions must be one of"),
        (_gemma(dimensions=64), "dimensions must be one of"),
        (_external_gemma(dimensions=1_024), "dimensions must be one of"),
        (_gemma(max_length_tokens=8_193), "must not exceed 8192"),
        (_gemma(max_length_tokens=None), "must not exceed 8192"),
        (_gemma(image_max_soft_tokens=100), "70, 140, 280, 560 or 1120"),
        (_gemma(image_max_soft_tokens=280, max_length_tokens=283), "plus 4 framing tokens"),
        (_gemma(max_images_per_input=2), "must be 1"),
        (_gemma(max_image_bytes=0), "max_image_bytes"),
        (_gemma(max_image_bytes=268_435_457), "max_image_bytes"),
        (_gemma(max_image_pixels=0), "max_image_pixels"),
        (_gemma(max_image_pixels=67_108_865), "max_image_pixels"),
        (_gemma(allowed_image_media_types=("image/gif",)), "PNG, JPEG or WebP"),
        (_gemma(allowed_image_media_types=("image/png", "image/png")), "PNG, JPEG or WebP"),
        (_gemma(allowed_image_media_types=()), "every image bound"),
        (_gemma(max_image_pixels=None), "every image bound"),
        (_gemma(image_max_soft_tokens=None), "every image bound"),
        (_gemma(modalities=("text",)), "require the image modality"),
        (_qwen(modalities=("text", "image"), **_IMAGE_BOUNDS), "managed embeddinggemma2"),
        (_qwen(max_image_bytes=1), "require the image modality"),
        (_qwen(model=EMBEDDINGGEMMA2_MODEL, managed=False), "does not match the model"),
        (_qwen(query_prompt_name="SearchQuery"), "takes no embeddinggemma2 prompt names"),
        (_qwen(document_prompt_name="Document"), "takes no embeddinggemma2 prompt names"),
        (_qwen(instruction=None), "requires its query instruction"),
        (_qwen(revision=EMBEDDINGGEMMA2_REVISION), "approved artifact"),
    ],
)
def test_invalid_family_contracts_fail_closed(values: dict[str, Any], message: str) -> None:
    with pytest.raises(ValueError, match=message):
        validate_embedding_family_contract(**values)


@pytest.mark.parametrize(
    ("values", "message"),
    [
        # Exactly one prompt owner per path (PM decision 1): double prefixing is refused.
        (_qwen(managed=False, prompt_owner=None), "must be client or server"),
        (_qwen(managed=False, prompt_owner="both"), "must be client or server"),
        (
            _qwen(
                managed=False,
                prompt_owner="client",
                backend_extension_policy="input_kind_header_v1",
            ),
            "forbid policy",
        ),
        (
            _qwen(
                managed=False,
                instruction=None,
                prompt_owner="client",
                backend_extension_policy="forbid",
            ),
            "forbid policy and an instruction",
        ),
        (_qwen(**_SERVER_OWNED), "no instruction"),
        (
            _qwen(**{**_SERVER_OWNED, "instruction": None, "backend_extension_policy": "forbid"}),
            "input_kind_header_v1 policy",
        ),
        (
            _external_gemma(prompt_owner="client", backend_extension_policy="forbid"),
            "only qwen3_embedding prompts",
        ),
        (
            _external_gemma(query_prompt_name="SearchQuery", document_prompt_name="Document"),
            "owns its prompt names",
        ),
        (
            _external_gemma(modalities=("text", "image"), **_IMAGE_BOUNDS),
            "managed embeddinggemma2 service",
        ),
    ],
)
def test_external_prompt_owner_rules_fail_closed(values: dict[str, Any], message: str) -> None:
    with pytest.raises(ValueError, match=message):
        validate_embedding_family_contract(**values)


def test_qwen_identity_derivation_is_exact() -> None:
    identity = qwen3_prompt_identity(
        allow_tf32=False,
        instruction="  Retrieve applicable evidence.  ",
        dtype="float16",
        max_length_tokens=512,
        dimensions=1_024,
    )

    assert identity.as_dict() == {
        "allow_tf32": False,
        "family": "qwen3_embedding",
        "model": "Qwen/Qwen3-Embedding-0.6B",
        "revision": "97b0c614be4d77ee51c0cef4e5f07c00f9eb65b3",
        "dtype": "float16",
        "max_length_tokens": 512,
        "dimensions": 1_024,
        "modalities": ["text"],
        "prompt_template_id": "qwen3-instruct-envelope-v1",
        "query_prompt_sha256": hashlib.sha256(
            b"Instruct: Retrieve applicable evidence.\nQuery:"
        ).hexdigest(),
        "document_prompt_sha256": hashlib.sha256(b"").hexdigest(),
    }
    assert QWEN3_PROMPT_TEMPLATE_ID == "qwen3-instruct-envelope-v1"


def test_gemma_identity_derivation_is_exact() -> None:
    identity = embeddinggemma2_prompt_identity(
        allow_tf32=False,
        query_prompt=GEMMA_QUERY_PROMPT,
        document_prompt=GEMMA_DOCUMENT_PROMPT,
        dtype="bfloat16",
        max_length_tokens=8_192,
        dimensions=256,
        modalities=("text", "image"),
    )

    assert identity.as_dict() == {
        "allow_tf32": False,
        "family": "embeddinggemma2",
        "model": "google/embeddinggemma-2",
        "revision": "914f7f89142e33e77833254d9c9b90c3cef7303b",
        "dtype": "bfloat16",
        "max_length_tokens": 8_192,
        "dimensions": 256,
        "modalities": ["text", "image"],
        "prompt_template_id": "embeddinggemma2-prompt-v1",
        "query_prompt_sha256": hashlib.sha256(GEMMA_QUERY_PROMPT.encode()).hexdigest(),
        "document_prompt_sha256": hashlib.sha256(GEMMA_DOCUMENT_PROMPT.encode()).hexdigest(),
    }
    assert EMBEDDINGGEMMA2_PROMPT_TEMPLATE_ID == "embeddinggemma2-prompt-v1"
    # Another served prompt or dtype is another identity.
    other = embeddinggemma2_prompt_identity(
        allow_tf32=False,
        query_prompt="task: question answering | query: ",
        document_prompt=GEMMA_DOCUMENT_PROMPT,
        dtype="float32",
        max_length_tokens=8_192,
        dimensions=256,
        modalities=("text", "image"),
    )
    assert other.query_prompt_sha256 != identity.query_prompt_sha256
    assert other != identity


@given(
    instruction=st.text(min_size=1, max_size=64).filter(lambda value: value.strip() != ""),
    query=st.text(max_size=64),
)
def test_qwen_prefix_identity_tracks_the_runtime_envelope(instruction: str, query: str) -> None:
    prefix = qwen3_query_prompt_prefix(instruction)
    # The hashed prefix is exactly what the runtime puts before every query.
    assert format_qwen_embedding_query(instruction, query) == prefix + query
    assert prompt_sha256(prefix) == hashlib.sha256(prefix.encode("utf-8")).hexdigest()
