"""Qwen3-VL-Embedding-2B family contract and prompt identity (T-VL-EMBED, decision 558).

Evidence class: ``unit``. The contract is the one fail-closed function the profile schema and the
managed settings share; this file pins the VL family's approved pair, its dimension range, the
image bounds and the prompt identity that binds an index to the instruction.
"""

from __future__ import annotations

from typing import Any

import pytest
from hypothesis import given
from hypothesis import strategies as st

from image_correction.embedding_families import (
    IMAGE_EMBEDDING_FAMILIES,
    QWEN3_EMBEDDING_FAMILY,
    QWEN3_VL_DEFAULT_INSTRUCTION,
    QWEN3_VL_EMBEDDING_FAMILY,
    QWEN3_VL_EMBEDDING_MODEL,
    QWEN3_VL_EMBEDDING_REVISION,
    QWEN3_VL_MAX_LENGTH_TOKENS,
    EmbeddingRunIdentity,
    approved_identity,
    prompt_sha256,
    qwen3_prompt_identity,
    qwen3_vl_prompt_identity,
    qwen3_vl_system_prompt,
    validate_embedding_family_contract,
)

APPROVED_REVISION = "9f2f7e710d6d81056aa5c0a4f04764fec6bb7bda"


def _vl(**overrides: object) -> dict[str, Any]:
    values: dict[str, Any] = {
        "family": QWEN3_VL_EMBEDDING_FAMILY,
        "model": QWEN3_VL_EMBEDDING_MODEL,
        "revision": QWEN3_VL_EMBEDDING_REVISION,
        "managed": True,
        "instruction": "Retrieve images or text relevant to the user's query.",
        "query_prompt_name": None,
        "document_prompt_name": None,
        "dimensions": 2048,
        "dtype": "bfloat16",
        "max_length_tokens": 8192,
        "modalities": ("text", "image"),
        "image_max_soft_tokens": 1280,
        "max_images_per_input": 1,
        "max_image_bytes": 16_777_216,
        "max_image_pixels": 16_777_216,
        "allowed_image_media_types": ("image/png", "image/jpeg", "image/webp"),
    }
    values.update(overrides)
    return values


def test_the_approved_pair_is_the_pinned_revision() -> None:
    assert approved_identity(QWEN3_VL_EMBEDDING_FAMILY) == (
        "Qwen/Qwen3-VL-Embedding-2B",
        APPROVED_REVISION,
    )
    assert QWEN3_VL_EMBEDDING_FAMILY in IMAGE_EMBEDDING_FAMILIES
    assert QWEN3_EMBEDDING_FAMILY not in IMAGE_EMBEDDING_FAMILIES


def test_a_valid_managed_profile_is_accepted() -> None:
    validate_embedding_family_contract(**_vl())
    validate_embedding_family_contract(**_vl(dimensions=1024))
    validate_embedding_family_contract(**_vl(dimensions=64, dtype="float32"))


@pytest.mark.parametrize(
    "update",
    [
        {"model": "Qwen/Qwen3-VL-Embedding-8B"},
        {"revision": "0" * 40},
        {"dimensions": 63},
        {"dimensions": 2049},
        {"dtype": "float16"},
        {"dtype": None},
        {"max_length_tokens": QWEN3_VL_MAX_LENGTH_TOKENS + 1},
        {"max_length_tokens": None},
        {"max_length_tokens": 1000},
        {"instruction": None},
        {"instruction": "   "},
        {"query_prompt_name": "SearchQuery"},
        {"document_prompt_name": "Document"},
        {"image_max_soft_tokens": 0},
        {"image_max_soft_tokens": None},
        {"max_images_per_input": 2},
        {"allowed_image_media_types": ()},
        {"allowed_image_media_types": ("image/gif",)},
        {"allowed_image_media_types": ("image/png", "image/png")},
        {"modalities": ("image",)},
    ],
)
def test_contract_refuses_each_invalid_field(update: dict[str, Any]) -> None:
    with pytest.raises(ValueError):
        validate_embedding_family_contract(**_vl(**update))


def test_image_bounds_without_the_image_modality_are_refused() -> None:
    with pytest.raises(ValueError, match="image modality"):
        validate_embedding_family_contract(**_vl(modalities=("text",)))
    validate_embedding_family_contract(
        **_vl(
            modalities=("text",),
            image_max_soft_tokens=None,
            max_images_per_input=None,
            max_image_bytes=None,
            max_image_pixels=None,
            allowed_image_media_types=(),
        )
    )


def test_an_external_provider_cannot_claim_the_image_modality() -> None:
    with pytest.raises(ValueError, match="managed"):
        validate_embedding_family_contract(
            **_vl(
                managed=False,
                prompt_owner="server",
                backend_extension_policy="input_kind_header_v1",
            )
        )


def test_a_text_family_may_not_carry_the_vl_model() -> None:
    with pytest.raises(ValueError):
        validate_embedding_family_contract(
            **_vl(
                family=QWEN3_EMBEDDING_FAMILY,
                modalities=("text",),
                image_max_soft_tokens=None,
                max_images_per_input=None,
                max_image_bytes=None,
                max_image_pixels=None,
                allowed_image_media_types=(),
            )
        )


def test_system_prompt_is_stripped_and_punctuated_like_the_card() -> None:
    assert qwen3_vl_system_prompt("  Find a picture ") == "Find a picture."
    assert qwen3_vl_system_prompt("Find a picture?") == "Find a picture?"
    assert qwen3_vl_system_prompt(QWEN3_VL_DEFAULT_INSTRUCTION) == QWEN3_VL_DEFAULT_INSTRUCTION
    with pytest.raises(ValueError):
        qwen3_vl_system_prompt("  ")


def _identity(**updates: Any) -> Any:
    values: dict[str, Any] = {
        "instruction": "Retrieve images or text relevant to the user's query.",
        "dtype": "bfloat16",
        "max_length_tokens": 8192,
        "dimensions": 2048,
        "modalities": ("text", "image"),
        "allow_tf32": False,
    }
    values.update(updates)
    return qwen3_vl_prompt_identity(**values)


def test_identity_binds_instruction_and_serving_parameters() -> None:
    base = _identity()
    assert base.query_prompt_sha256 == prompt_sha256(
        qwen3_vl_system_prompt("Retrieve images or text relevant to the user's query.")
    )
    assert base.document_prompt_sha256 == prompt_sha256(
        qwen3_vl_system_prompt(QWEN3_VL_DEFAULT_INSTRUCTION)
    )
    for update in (
        {"instruction": "Another instruction"},
        {"dtype": "float32"},
        {"max_length_tokens": 4096},
        {"dimensions": 1024},
        {"modalities": ("text",)},
        {"allow_tf32": True},
    ):
        assert _identity(**update).as_dict() != base.as_dict()


def test_an_index_built_under_the_old_0_6b_binding_can_never_match_the_vl_default() -> None:
    # Decision 560: the knowledge service refuses an active index whose recorded run identity
    # differs from the served one (knowledge_production.py, embedding_identity_mismatch), so the
    # old 0.6B/1024 identity and the committed VL/1024 identity must never compare equal.
    old = qwen3_prompt_identity(
        instruction="Given an image-correction requirement, retrieve applicable authoritative "
        "reference evidence.",
        dtype="float16",
        max_length_tokens=8192,
        dimensions=1024,
        allow_tf32=False,
    )
    new = _identity(dimensions=1024, modalities=("text",))
    old_run = EmbeddingRunIdentity.model_validate(old.as_dict())
    new_run = EmbeddingRunIdentity.model_validate(new.as_dict())

    assert old.dimensions == new.dimensions == 1024
    assert old_run != new_run and old_run.sha256() != new_run.sha256()
    assert (old.family, old.model, old.revision) != (new.family, new.model, new.revision)


@given(st.text(min_size=1, max_size=40).filter(lambda value: value.strip()))
def test_the_query_hash_depends_only_on_the_normalised_instruction(instruction: str) -> None:
    padded = _identity(instruction=f"  {instruction}\n")
    assert padded.query_prompt_sha256 == _identity(instruction=instruction).query_prompt_sha256
    # The document and image roles never follow the configured query instruction.
    assert padded.document_prompt_sha256 == _identity().document_prompt_sha256
