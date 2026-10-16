"""Score identities, concept text and the on-disk vector cache (R3-CONCEPT-RETRIEVAL).

The embed phase writes one file per text under ``vector_cache_path``; the evaluate phase
only reads them, so both phases bind to the same ``ScoreIdentity``. A file holds the
vector as little-endian float64 values; its length must equal the identity's dimensions.
"""

from __future__ import annotations

import json
import math
import os
import struct
import uuid
from dataclasses import asdict, replace
from pathlib import Path

from image_correction.concept_decision import (
    ScoreIdentity,
    score_identity_digest,
    vector_cache_path,
)
from image_correction.embedding_families import (
    EMBEDDINGGEMMA2_FAMILY,
    QWEN3_EMBEDDING_FAMILY,
    embeddinggemma2_prompt_identity,
    qwen3_prompt_identity,
)
from image_correction.knowledge_curator_import import DEPICTS_PREDICATE
from image_correction.knowledge_text_projection import (
    AssertionTextFacts,
    semantic_text_v2,
    semantic_text_v3,
)
from image_correction.managed_embeddings import ManagedEmbeddingSettings

from .store import Concept

# Protocol-bound label of the query text form: the stored NFC prompt, embedded as is.
QUERY_TEXT_FORM = "prompt_nfc_v1"
IDENTITY_NAME = "identity.json"
_FLOAT = "<d"


class VectorCacheError(ValueError):
    """A cached vector is missing, malformed or bound to another identity."""


def concept_text(concept: Concept, text_projection: str) -> str:
    """The production projection of a keyword-folder concept (kb import: one ``depicts``
    assertion whose value is the keyword, no known facets)."""

    facts = (
        AssertionTextFacts(
            preferred_label=concept.keyword,
            label_values=(),
            predicate=DEPICTS_PREDICATE,
            object_or_value=concept.keyword,
            description=concept.description,
        ),
    )
    if text_projection == "semantic_text_v3":
        return semantic_text_v3(facts, ())
    if text_projection == "semantic_text_v2":
        return semantic_text_v2(facts, ())
    raise VectorCacheError(
        f"text projection {text_projection!r} is not a semantic projection; "
        "the evaluation embeds semantic_text_v2 or semantic_text_v3 only"
    )


def single_device(settings: ManagedEmbeddingSettings) -> tuple[str, str]:
    """The one configured device and its kind; the evaluation embeds on one device."""

    if len(settings.device_ids) != 1:
        raise VectorCacheError(
            "the evaluation embed phase runs one worker; configure exactly one device id"
        )
    device_id = settings.device_ids[0]
    return device_id, "cpu" if device_id == "cpu" else "cuda"


def score_identities(
    settings: ManagedEmbeddingSettings, text_projection: str
) -> tuple[ScoreIdentity, ScoreIdentity]:
    """The (query, document) identities of the configured embedding."""

    if settings.family == QWEN3_EMBEDDING_FAMILY:
        if settings.instruction is None:
            raise VectorCacheError("a Qwen3 embedding profile needs its query instruction")
        prompt = qwen3_prompt_identity(
            instruction=settings.instruction,
            dtype=settings.dtype,
            max_length_tokens=settings.max_length_tokens,
            dimensions=settings.dimensions,
            allow_tf32=settings.allow_tf32,
        )
    elif settings.family == EMBEDDINGGEMMA2_FAMILY:
        # Reads one small hash-bound file of the snapshot; no model is loaded.
        from image_correction.embedding_gemma2_artifacts import load_embeddinggemma2_prompts

        prompts = load_embeddinggemma2_prompts(settings)
        prompt = embeddinggemma2_prompt_identity(
            query_prompt=prompts.query,
            document_prompt=prompts.document,
            dtype=settings.dtype,
            max_length_tokens=settings.max_length_tokens,
            dimensions=settings.dimensions,
            modalities=tuple(settings.modalities),
            allow_tf32=settings.allow_tf32,
        )
    else:
        raise VectorCacheError(f"embedding family {settings.family!r} is not supported")
    _, device_kind = single_device(settings)
    query = ScoreIdentity(
        family=prompt.family,
        model=prompt.model,
        revision=prompt.revision,
        dimensions=prompt.dimensions,
        input_kind="query",
        instruction_sha256=prompt.query_prompt_sha256,
        text_form=QUERY_TEXT_FORM,
        dtype=prompt.dtype,
        allow_tf32=prompt.allow_tf32,
        max_length_tokens=prompt.max_length_tokens,
        device_kind=device_kind,
    )
    document = replace(
        query,
        input_kind="document",
        instruction_sha256=prompt.document_prompt_sha256,
        text_form=text_projection,
    )
    return query, document


def bind_identity(root: Path, identity: ScoreIdentity) -> Path:
    """Create or check ``<root>/<digest>/identity.json``; returns the digest directory."""

    directory = root / score_identity_digest(identity)
    expected = json.dumps(asdict(identity), sort_keys=True, indent=1) + "\n"
    target = directory / IDENTITY_NAME
    if target.exists():
        if target.read_text(encoding="utf-8") != expected:
            raise VectorCacheError(f"{target} names another score identity")
        return directory
    directory.mkdir(parents=True, exist_ok=True)
    _atomic_write(target, expected.encode("utf-8"))
    return directory


def _atomic_write(target: Path, data: bytes) -> None:
    temporary = target.with_name(f".{target.name}.{uuid.uuid4().hex}.tmp")
    try:
        temporary.write_bytes(data)
        os.replace(temporary, target)
    finally:
        if temporary.exists():
            temporary.unlink()


def write_vector(root: Path, identity: ScoreIdentity, text: str, vector: tuple[float, ...]) -> Path:
    if len(vector) != identity.dimensions:
        raise VectorCacheError("the vector length does not match the identity's dimensions")
    if any(not math.isfinite(value) for value in vector):
        raise VectorCacheError("the vector holds a non-finite value")
    if math.sqrt(sum(value * value for value in vector)) == 0.0:
        raise VectorCacheError("the vector has zero magnitude")
    target = vector_cache_path(root, identity, text)
    _atomic_write(target, struct.pack(f"<{len(vector)}d", *vector))
    return target


def read_vector(root: Path, identity: ScoreIdentity, text: str) -> tuple[float, ...]:
    """The cached vector of ``text``; a missing or malformed file refuses."""

    target = vector_cache_path(root, identity, text)
    try:
        data = target.read_bytes()
    except FileNotFoundError:
        raise VectorCacheError(
            f"no cached {identity.input_kind} vector for a text; run the embed phase first"
        ) from None
    width = struct.calcsize(_FLOAT)
    if len(data) != width * identity.dimensions:
        raise VectorCacheError(f"{target} does not hold {identity.dimensions} values")
    vector = struct.unpack(f"<{identity.dimensions}d", data)
    if any(not math.isfinite(value) for value in vector) or not any(vector):
        raise VectorCacheError(f"{target} holds a non-finite or zero vector")
    return vector
