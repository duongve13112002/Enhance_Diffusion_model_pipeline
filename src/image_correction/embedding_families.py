"""Approved embedding families, their immutable identities and prompt identity.

Three families are approved (user decisions 160 and 558): ``qwen3_embedding``
(Qwen3-Embedding-0.6B, the default of every shipped profile), ``embeddinggemma2``
(``google/embeddinggemma-2``, text and image) and ``qwen3_vl_embedding``
(``Qwen/Qwen3-VL-Embedding-2B``, text and image in one space; a selectable family, never
a shipped default). Model constants in this module are ``artifact-bound`` or
``protocol-bound`` (N060 sections 2, 3 and 8). Execution dtype and TF32 are configurable.

``EmbeddingPromptIdentity`` is the interface the A2 threshold-set digest v2 binds (PM
decision 162c): family, model, revision, dtype, token limit, dimensions, modalities, the
prompt template id and the SHA-256 of the exact query and document prompt prefixes.
"""

from __future__ import annotations

import hashlib
import unicodedata
from dataclasses import dataclass
from typing import Any, Final, Literal

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    StrictBool,
    StrictInt,
    field_validator,
    model_validator,
)

from image_correction.contracts import Sha256Digest
from image_correction.knowledge_contracts import canonical_json_bytes

EmbeddingFamily = Literal["qwen3_embedding", "embeddinggemma2", "qwen3_vl_embedding"]
EmbeddingModality = Literal["text", "image"]
# The request role selects the prompt: queries and documents are text, images take none.
EmbeddingRole = Literal["query", "document", "image"]

QWEN3_EMBEDDING_FAMILY: Final = "qwen3_embedding"
EMBEDDINGGEMMA2_FAMILY: Final = "embeddinggemma2"
QWEN3_VL_EMBEDDING_FAMILY: Final = "qwen3_vl_embedding"

QWEN3_EMBEDDING_MODEL_ID: Final = "Qwen/Qwen3-Embedding-0.6B"
QWEN3_EMBEDDING_REVISION_ID: Final = "97b0c614be4d77ee51c0cef4e5f07c00f9eb65b3"
EMBEDDINGGEMMA2_MODEL: Final = "google/embeddinggemma-2"
EMBEDDINGGEMMA2_REVISION: Final = "914f7f89142e33e77833254d9c9b90c3cef7303b"
QWEN3_VL_EMBEDDING_MODEL: Final = "Qwen/Qwen3-VL-Embedding-2B"
QWEN3_VL_EMBEDDING_REVISION: Final = "9f2f7e710d6d81056aa5c0a4f04764fec6bb7bda"

APPROVED_EMBEDDING_IDENTITIES: Final[dict[str, tuple[str, str]]] = {
    QWEN3_EMBEDDING_FAMILY: (QWEN3_EMBEDDING_MODEL_ID, QWEN3_EMBEDDING_REVISION_ID),
    EMBEDDINGGEMMA2_FAMILY: (EMBEDDINGGEMMA2_MODEL, EMBEDDINGGEMMA2_REVISION),
    QWEN3_VL_EMBEDDING_FAMILY: (QWEN3_VL_EMBEDDING_MODEL, QWEN3_VL_EMBEDDING_REVISION),
}
# The families that can serve the image modality (a managed service only).
IMAGE_EMBEDDING_FAMILIES: Final = frozenset({EMBEDDINGGEMMA2_FAMILY, QWEN3_VL_EMBEDDING_FAMILY})

# Artifact-bound Qwen3-VL-Embedding-2B properties (model card, ``1_Pooling/config.json``,
# ``config.json``; T-VL-EMBED research evidence): the Matryoshka range 64..2048, the 32k
# context, the dtypes (bfloat16 is the checkpoint dtype; float16 is not qualified), the
# 32 x 32 pixel patch after the 2 x 2 merge, and the default instruction of
# ``config_sentence_transformers.json``, which also prefixes documents and images.
QWEN3_VL_MIN_DIMENSIONS: Final = 64
QWEN3_VL_NATIVE_DIMENSIONS: Final = 2_048
QWEN3_VL_MAX_LENGTH_TOKENS: Final = 32_768
QWEN3_VL_DTYPES: Final = frozenset({"bfloat16", "float32"})
QWEN3_VL_PIXELS_PER_TOKEN: Final = 1_024
# Chat framing around an image sample (system turn, vision markers, generation prompt),
# a conservative upper bound; the backend still checks every real token count.
QWEN3_VL_IMAGE_TOKEN_OVERHEAD: Final = 32
QWEN3_VL_DEFAULT_INSTRUCTION: Final = "Represent the user's input."
QWEN3_VL_MAX_IMAGES_PER_INPUT: Final = 1
# Image preprocessing of the model card's official path (qwen-vl-utils 0.0.14 ``smart_resize``
# plus a Pillow resize, alpha pasted on white, processor ``do_resize=False``). The version
# names that exact pipeline: any change to the pixels a vector is built from bumps it, so an
# index built under another preprocessing is never taken for the same population (reviews A F-4
# and B B-6). The grid factor (patch 16 x merge 2) and the minimum pixel count are the card's.
QWEN3_VL_IMAGE_PREPROCESSING_VERSION: Final = "qwen-vl-utils-0.0.14-card-v1"
QWEN3_VL_RESIZE_FACTOR: Final = 32
QWEN3_VL_MIN_IMAGE_PIXELS: Final = 4_096

# Artifact-bound Gemma properties (N060 sections 3 and 8, model card): the Matryoshka
# truncations, the documented 8,192-token context, the image processor's accepted
# soft-token budgets, and the dtypes the card allows (float16 overflows to NaN).
EMBEDDINGGEMMA2_DIMENSIONS: Final = frozenset({128, 256, 512, 768})
EMBEDDINGGEMMA2_NATIVE_DIMENSIONS: Final = 768
EMBEDDINGGEMMA2_MAX_LENGTH_TOKENS: Final = 8_192
EMBEDDINGGEMMA2_IMAGE_SOFT_TOKENS: Final = frozenset({70, 140, 280, 560, 1120})
# An image sample adds <bos>, <boi>, <eoi> and <eos> around its soft tokens (the pinned
# tokenizer and processor, read on CPU in R3-E2); images are never truncated.
EMBEDDINGGEMMA2_IMAGE_TOKEN_OVERHEAD: Final = 4
EMBEDDINGGEMMA2_DTYPES: Final = frozenset({"bfloat16", "float32"})
# The closed prompt-name sets of PM decision 4 and N060 section 12.3; the strings are
# read from the verified snapshot, never typed by an operator.
EMBEDDINGGEMMA2_QUERY_PROMPT_NAMES: Final = (
    "SearchQuery",
    "QuestionAnswering",
    "FactChecking",
    "CodeRetrieval",
)
EMBEDDINGGEMMA2_DOCUMENT_PROMPT_NAMES: Final = ("Document",)
# The only image encodings the wire accepts (N060 section 6.4); each has a structural
# signature check and a Pillow decoder.
EMBEDDING_IMAGE_MEDIA_TYPES: Final = frozenset({"image/png", "image/jpeg", "image/webp"})
# E2 serves one image per input; mixed text and image input is unsupported (PM decision 3).
EMBEDDINGGEMMA2_MAX_IMAGES_PER_INPUT: Final = 1
# Bounded parser limits for the configurable image bounds: the largest HTTP request body
# the embedding service accepts and the largest image the knowledge importer accepts.
MAX_EMBEDDING_IMAGE_BYTES: Final = 268_435_456
MAX_EMBEDDING_IMAGE_PIXELS: Final = 67_108_864

QWEN3_PROMPT_TEMPLATE_ID: Final = "qwen3-instruct-envelope-v1"
EMBEDDINGGEMMA2_PROMPT_TEMPLATE_ID: Final = "embeddinggemma2-prompt-v1"
QWEN3_VL_PROMPT_TEMPLATE_ID: Final = "qwen3-vl-system-instruction-v1"
# Protocol-bound opt-in: legacy responses retain their exact bytes and header set.
EMBEDDING_IDENTITY_REQUEST_HEADER: Final = "X-Image-Correction-Bind-Identity"
EMBEDDING_IDENTITY_RESPONSE_HEADER: Final = "X-Image-Correction-Identity-SHA256"
EMBEDDING_IDENTITY_SCHEMA: Final = "0.2"


def approved_identity(family: str) -> tuple[str, str]:
    """Return the approved ``(model, revision)`` of one family or fail closed."""

    try:
        return APPROVED_EMBEDDING_IDENTITIES[family]
    except KeyError:
        raise ValueError("embedding family is not approved") from None


def validate_embedding_family_contract(
    *,
    family: str,
    model: str,
    revision: str | None,
    managed: bool,
    instruction: str | None,
    query_prompt_name: str | None,
    document_prompt_name: str | None,
    dimensions: int,
    dtype: str | None,
    max_length_tokens: int | None,
    modalities: tuple[str, ...],
    image_max_soft_tokens: int | None,
    max_images_per_input: int | None,
    max_image_bytes: int | None,
    max_image_pixels: int | None,
    allowed_image_media_types: tuple[str, ...],
    prompt_owner: str | None = None,
    backend_extension_policy: str | None = None,
) -> None:
    """Fail closed unless the family, identity, prompts, dtype and modalities agree.

    One function serves the profile schema and the injected managed settings, so the two
    can never disagree. ``managed`` selects the in-process or ``embed-serve`` worker; an
    external provider instead declares who applies the prompts (``prompt_owner``).
    """

    approved = approved_identity(family)
    _validate_modalities(modalities)
    image_values = (image_max_soft_tokens, max_images_per_input, max_image_bytes, max_image_pixels)
    if "image" in modalities:
        if family not in IMAGE_EMBEDDING_FAMILIES or not managed:
            raise ValueError(
                "image embeddings require a managed embeddinggemma2 service "
                "or a managed qwen3_vl_embedding service"
            )
        _validate_image_bounds(
            family=family,
            image_max_soft_tokens=image_max_soft_tokens,
            max_images_per_input=max_images_per_input,
            max_image_bytes=max_image_bytes,
            max_image_pixels=max_image_pixels,
            allowed_image_media_types=allowed_image_media_types,
            max_length_tokens=max_length_tokens,
        )
    elif any(value is not None for value in image_values) or allowed_image_media_types:
        raise ValueError("embedding image bounds require the image modality")
    if managed and (model, revision) != approved:
        raise ValueError("managed embedding identity must match the approved artifact")
    if family == QWEN3_EMBEDDING_FAMILY:
        if model in {EMBEDDINGGEMMA2_MODEL, QWEN3_VL_EMBEDDING_MODEL}:
            raise ValueError("embedding family does not match the model identity")
        if query_prompt_name is not None or document_prompt_name is not None:
            raise ValueError("qwen3_embedding takes no embeddinggemma2 prompt names")
        if managed and instruction is None:
            raise ValueError("qwen3_embedding requires its query instruction")
    elif family == QWEN3_VL_EMBEDDING_FAMILY:
        if model != QWEN3_VL_EMBEDDING_MODEL:
            raise ValueError("embedding family does not match the model identity")
        if query_prompt_name is not None or document_prompt_name is not None:
            raise ValueError("qwen3_vl_embedding takes no embeddinggemma2 prompt names")
        if not QWEN3_VL_MIN_DIMENSIONS <= dimensions <= QWEN3_VL_NATIVE_DIMENSIONS:
            raise ValueError("qwen3_vl_embedding dimensions must be between 64 and 2048")
        if managed:
            if instruction is None or not instruction.strip():
                raise ValueError("qwen3_vl_embedding requires its query instruction")
            if dtype not in QWEN3_VL_DTYPES:
                raise ValueError("qwen3_vl_embedding supports only bfloat16 or float32")
            if max_length_tokens is None or max_length_tokens > QWEN3_VL_MAX_LENGTH_TOKENS:
                raise ValueError("qwen3_vl_embedding max_length_tokens must not exceed 32768")
    else:
        if model != EMBEDDINGGEMMA2_MODEL:
            raise ValueError("embedding family does not match the model identity")
        if instruction is not None:
            raise ValueError(
                "embeddinggemma2 takes no instruction; its prompts come from the snapshot"
            )
        if dimensions not in EMBEDDINGGEMMA2_DIMENSIONS:
            raise ValueError("embeddinggemma2 dimensions must be one of 128, 256, 512 or 768")
        if managed:
            if query_prompt_name not in EMBEDDINGGEMMA2_QUERY_PROMPT_NAMES:
                raise ValueError("embeddinggemma2 query prompt name is outside the closed set")
            if document_prompt_name not in EMBEDDINGGEMMA2_DOCUMENT_PROMPT_NAMES:
                raise ValueError("embeddinggemma2 document prompt name is outside the closed set")
            if dtype not in EMBEDDINGGEMMA2_DTYPES:
                raise ValueError("embeddinggemma2 rejects float16; use bfloat16 or float32")
            if max_length_tokens is None or max_length_tokens > EMBEDDINGGEMMA2_MAX_LENGTH_TOKENS:
                raise ValueError("embeddinggemma2 max_length_tokens must not exceed 8192")
        elif query_prompt_name is not None or document_prompt_name is not None:
            raise ValueError("an external embeddinggemma2 service owns its prompt names")
    if managed:
        return
    # External provider: exactly one owner applies prompts on each path (PM decision 1).
    if prompt_owner == "client":
        if family != QWEN3_EMBEDDING_FAMILY:
            raise ValueError("only qwen3_embedding prompts can be applied by the client")
        if backend_extension_policy != "forbid" or instruction is None:
            raise ValueError("client-owned prompts require the forbid policy and an instruction")
    elif prompt_owner == "server":
        if backend_extension_policy != "input_kind_header_v1" or instruction is not None:
            raise ValueError(
                "server-owned prompts require the input_kind_header_v1 policy and no instruction"
            )
    else:
        raise ValueError("external embedding prompt_owner must be client or server")


def _validate_modalities(modalities: tuple[str, ...]) -> None:
    if not modalities or len(set(modalities)) != len(modalities):
        raise ValueError("embedding modalities must be a non-empty unique list")
    unsupported = [item for item in modalities if item not in {"text", "image"}]
    if unsupported:
        # Decision 160c: video and audio are unsupported; any other value is unknown.
        raise ValueError(f"embedding modality {unsupported[0]!r} is unsupported")
    if "text" not in modalities:
        raise ValueError("embedding modalities must include text for queries and documents")


def _validate_image_bounds(
    *,
    family: str,
    image_max_soft_tokens: int | None,
    max_images_per_input: int | None,
    max_image_bytes: int | None,
    max_image_pixels: int | None,
    allowed_image_media_types: tuple[str, ...],
    max_length_tokens: int | None,
) -> None:
    if (
        image_max_soft_tokens is None
        or max_images_per_input is None
        or max_image_bytes is None
        or max_image_pixels is None
        or not allowed_image_media_types
    ):
        raise ValueError("image embeddings require every image bound")
    is_vl = family == QWEN3_VL_EMBEDDING_FAMILY
    if is_vl:
        # Qwen3-VL has no closed soft-token set: the cap is the visual-token count after the
        # 2 x 2 merge (max pixels = tokens x 1024), any positive count the context can hold.
        if isinstance(image_max_soft_tokens, bool) or image_max_soft_tokens < 1:
            raise ValueError("image_max_soft_tokens must be a positive visual-token count")
    elif image_max_soft_tokens not in EMBEDDINGGEMMA2_IMAGE_SOFT_TOKENS:
        raise ValueError("image_max_soft_tokens must be one of 70, 140, 280, 560 or 1120")
    if max_images_per_input != EMBEDDINGGEMMA2_MAX_IMAGES_PER_INPUT:
        raise ValueError("max_images_per_input must be 1 (mixed or multi-image input)")
    if not 1 <= max_image_bytes <= MAX_EMBEDDING_IMAGE_BYTES:
        raise ValueError("max_image_bytes is outside its supported range")
    if not 1 <= max_image_pixels <= MAX_EMBEDDING_IMAGE_PIXELS:
        raise ValueError("max_image_pixels is outside its supported range")
    if len(set(allowed_image_media_types)) != len(allowed_image_media_types) or not set(
        allowed_image_media_types
    ).issubset(EMBEDDING_IMAGE_MEDIA_TYPES):
        raise ValueError("allowed_image_media_types must be unique PNG, JPEG or WebP types")
    overhead = QWEN3_VL_IMAGE_TOKEN_OVERHEAD if is_vl else EMBEDDINGGEMMA2_IMAGE_TOKEN_OVERHEAD
    if max_length_tokens is not None and image_max_soft_tokens + overhead > max_length_tokens:
        raise ValueError(
            f"max_length_tokens must hold image_max_soft_tokens plus {overhead} framing tokens"
        )


def qwen3_query_prompt_prefix(instruction: str) -> str:
    """The exact text the Qwen envelope puts before a query.

    ``format_qwen_embedding_query(instruction, query)`` equals this prefix plus the
    query; a property test keeps the two in lockstep.
    """

    return f"Instruct: {instruction.strip()}\nQuery:"


def qwen3_vl_system_prompt(instruction: str) -> str:
    """The system-turn text of one Qwen3-VL instruction, as the card's embedder builds it.

    The instruction is stripped and gets a final period unless it already ends in
    punctuation (``scripts/qwen3_vl_embedding.py`` of the pinned snapshot). Its SHA-256 is
    the prompt hash of the role. Documents and images use ``QWEN3_VL_DEFAULT_INSTRUCTION``.
    """

    text = instruction.strip()
    if not text:
        raise ValueError("a Qwen3-VL instruction must not be empty")
    return text if unicodedata.category(text[-1]).startswith("P") else f"{text}."


def prompt_sha256(prefix: str) -> str:
    """SHA-256 of the UTF-8 bytes of one exact prompt prefix."""

    return hashlib.sha256(prefix.encode("utf-8")).hexdigest()


class EmbeddingRunIdentity(BaseModel):
    """Strict schema-0.2 evidence; every digest input is required, with no aliases.

    Approved identities and family limits are artifact-bound. Ordered modalities,
    template ids and role separation are protocol-bound. Unknown evidence is refused.
    """

    model_config = ConfigDict(extra="forbid", frozen=True, hide_input_in_errors=True)

    family: EmbeddingFamily
    model: str
    revision: str
    dtype: Literal["float32", "float16", "bfloat16"]
    allow_tf32: StrictBool
    max_length_tokens: StrictInt = Field(ge=1)
    dimensions: StrictInt = Field(ge=1)
    modalities: tuple[EmbeddingModality, ...]
    prompt_template_id: Literal[
        "qwen3-instruct-envelope-v1",
        "embeddinggemma2-prompt-v1",
        "qwen3-vl-system-instruction-v1",
    ]
    query_prompt_sha256: Sha256Digest
    document_prompt_sha256: Sha256Digest

    @field_validator("modalities", mode="before")
    @classmethod
    def validate_ordered_modalities(cls, value: object) -> object:
        if not isinstance(value, (tuple, list)):
            raise ValueError("embedding modalities must be an ordered sequence")
        return value

    @model_validator(mode="after")
    def validate_identity(self) -> EmbeddingRunIdentity:
        if (self.model, self.revision) != approved_identity(self.family):
            raise ValueError("embedding run identity must match the approved artifact")
        if self.modalities not in (("text",), ("text", "image")):
            raise ValueError("embedding modalities must have canonical protocol order")
        if self.query_prompt_sha256 == self.document_prompt_sha256:
            raise ValueError("embedding query and document roles must have distinct hashes")
        if self.family == QWEN3_EMBEDDING_FAMILY:
            if (
                self.prompt_template_id != QWEN3_PROMPT_TEMPLATE_ID
                or self.modalities != ("text",)
                or self.document_prompt_sha256 != prompt_sha256("")
            ):
                raise ValueError("Qwen embedding prompt roles or modalities are invalid")
        elif self.family == QWEN3_VL_EMBEDDING_FAMILY:
            if (
                self.prompt_template_id != QWEN3_VL_PROMPT_TEMPLATE_ID
                or self.dtype not in QWEN3_VL_DTYPES
                or not QWEN3_VL_MIN_DIMENSIONS <= self.dimensions <= QWEN3_VL_NATIVE_DIMENSIONS
                or self.max_length_tokens > QWEN3_VL_MAX_LENGTH_TOKENS
                or self.document_prompt_sha256
                != prompt_sha256(qwen3_vl_system_prompt(QWEN3_VL_DEFAULT_INSTRUCTION))
            ):
                raise ValueError("Qwen3-VL embedding run identity is invalid")
        elif (
            self.prompt_template_id != EMBEDDINGGEMMA2_PROMPT_TEMPLATE_ID
            or self.dtype not in EMBEDDINGGEMMA2_DTYPES
            or self.dimensions not in EMBEDDINGGEMMA2_DIMENSIONS
            or self.max_length_tokens > EMBEDDINGGEMMA2_MAX_LENGTH_TOKENS
            or self.query_prompt_sha256 == prompt_sha256("")
            or self.document_prompt_sha256 == prompt_sha256("")
        ):
            raise ValueError("Gemma embedding run identity is invalid")
        return self

    @classmethod
    def from_service_info(cls, value: object) -> EmbeddingRunIdentity:
        """Admit only E2 schema 0.2 with consistent top-level identity echoes."""

        if not isinstance(value, dict) or value.get("schema_version") != "0.2":
            raise ValueError("embedding service-info schema 0.2 required")
        identity = cls.model_validate(value.get("identity"))
        for name in ("family", "model", "dimensions", "modalities"):
            expected = getattr(identity, name)
            if name == "modalities":
                expected = list(expected)
            if type(value.get(name)) is not type(expected) or value[name] != expected:
                raise ValueError("embedding service-info identity echoes disagree")
        if identity.family == QWEN3_VL_EMBEDDING_FAMILY and "image" in identity.modalities:
            cls.image_preprocessing_of(value)
        return identity

    @staticmethod
    def image_preprocessing_of(value: object) -> dict[str, object]:
        """The echoed image pipeline of an image-serving Qwen3-VL service, or a refusal.

        The block must be exactly what this build would derive from the echoed visual-token
        budget: another preprocessing version, grid factor or pixel bound is a different vector
        population and is refused.
        """

        block = value.get("image_preprocessing") if isinstance(value, dict) else None
        if not isinstance(block, dict):
            raise ValueError("an image-serving Qwen3-VL service-info must echo image_preprocessing")
        tokens = block.get("image_max_soft_tokens")
        if type(tokens) is not int or block != qwen3_vl_image_preprocessing(tokens):
            raise ValueError("embedding service-info image preprocessing differs from this build")
        return dict(block)

    def sha256(self) -> str:
        validated = type(self).model_validate(self.model_dump(mode="python"))
        return hashlib.sha256(canonical_json_bytes(validated.model_dump(mode="python"))).hexdigest()


@dataclass(frozen=True, slots=True)
class EmbeddingPromptIdentity:
    """Exact served embedding identity, the binding set of the A2 digest v2.

    Derivation (decision 162c):

    - ``qwen3_embedding``: template ``qwen3-instruct-envelope-v1``;
      ``query_prompt_sha256 = sha256(utf8("Instruct: " + instruction.strip() + "\\nQuery:"))``;
      ``document_prompt_sha256 = sha256(b"")`` because documents take no prefix.
    - ``embeddinggemma2``: template ``embeddinggemma2-prompt-v1``; each hash is the SHA-256
      of the UTF-8 prompt string that the configured prompt name selects in the verified
      ``config_sentence_transformers.json``. Images take no prefix.
    """

    family: str
    model: str
    revision: str
    dtype: str
    max_length_tokens: int
    dimensions: int
    modalities: tuple[str, ...]
    prompt_template_id: str
    query_prompt_sha256: str
    document_prompt_sha256: str
    allow_tf32: bool

    def as_dict(self) -> dict[str, Any]:
        return {
            "allow_tf32": self.allow_tf32,
            "family": self.family,
            "model": self.model,
            "revision": self.revision,
            "dtype": self.dtype,
            "max_length_tokens": self.max_length_tokens,
            "dimensions": self.dimensions,
            "modalities": list(self.modalities),
            "prompt_template_id": self.prompt_template_id,
            "query_prompt_sha256": self.query_prompt_sha256,
            "document_prompt_sha256": self.document_prompt_sha256,
        }


def qwen3_prompt_identity(
    *,
    instruction: str,
    dtype: str,
    max_length_tokens: int,
    dimensions: int,
    allow_tf32: bool,
) -> EmbeddingPromptIdentity:
    """Identity of the Qwen envelope for one configured instruction."""

    return EmbeddingPromptIdentity(
        family=QWEN3_EMBEDDING_FAMILY,
        model=QWEN3_EMBEDDING_MODEL_ID,
        revision=QWEN3_EMBEDDING_REVISION_ID,
        dtype=dtype,
        allow_tf32=allow_tf32,
        max_length_tokens=max_length_tokens,
        dimensions=dimensions,
        modalities=("text",),
        prompt_template_id=QWEN3_PROMPT_TEMPLATE_ID,
        query_prompt_sha256=prompt_sha256(qwen3_query_prompt_prefix(instruction)),
        document_prompt_sha256=prompt_sha256(""),
    )


def embeddinggemma2_prompt_identity(
    *,
    query_prompt: str,
    document_prompt: str,
    dtype: str,
    max_length_tokens: int,
    dimensions: int,
    modalities: tuple[str, ...],
    allow_tf32: bool,
) -> EmbeddingPromptIdentity:
    """Identity of the Gemma prompts read from the verified snapshot."""

    return EmbeddingPromptIdentity(
        family=EMBEDDINGGEMMA2_FAMILY,
        model=EMBEDDINGGEMMA2_MODEL,
        revision=EMBEDDINGGEMMA2_REVISION,
        dtype=dtype,
        allow_tf32=allow_tf32,
        max_length_tokens=max_length_tokens,
        dimensions=dimensions,
        modalities=modalities,
        prompt_template_id=EMBEDDINGGEMMA2_PROMPT_TEMPLATE_ID,
        query_prompt_sha256=prompt_sha256(query_prompt),
        document_prompt_sha256=prompt_sha256(document_prompt),
    )


def qwen3_vl_prompt_identity(
    *,
    instruction: str,
    dtype: str,
    max_length_tokens: int,
    dimensions: int,
    modalities: tuple[str, ...],
    allow_tf32: bool,
) -> EmbeddingPromptIdentity:
    """Identity of the Qwen3-VL system-instruction template for one query instruction.

    The query hash covers the normalised query instruction; documents and images share the
    card default instruction, so one document hash serves both roles.
    """

    return EmbeddingPromptIdentity(
        family=QWEN3_VL_EMBEDDING_FAMILY,
        model=QWEN3_VL_EMBEDDING_MODEL,
        revision=QWEN3_VL_EMBEDDING_REVISION,
        dtype=dtype,
        allow_tf32=allow_tf32,
        max_length_tokens=max_length_tokens,
        dimensions=dimensions,
        modalities=modalities,
        prompt_template_id=QWEN3_VL_PROMPT_TEMPLATE_ID,
        query_prompt_sha256=prompt_sha256(qwen3_vl_system_prompt(instruction)),
        document_prompt_sha256=prompt_sha256(qwen3_vl_system_prompt(QWEN3_VL_DEFAULT_INSTRUCTION)),
    )


def qwen3_vl_image_preprocessing(image_max_soft_tokens: int) -> dict[str, object]:
    """The pixel pipeline and bounds an image vector of this family is built under.

    Echoed by the image-serving service, compared by the client at build time and bound into
    the image-channel digest. ``max_pixels`` follows the configured visual-token budget.
    """

    if isinstance(image_max_soft_tokens, bool) or image_max_soft_tokens < 1:
        raise ValueError("image_max_soft_tokens must be a positive visual-token count")
    return {
        "version": QWEN3_VL_IMAGE_PREPROCESSING_VERSION,
        "resize_factor": QWEN3_VL_RESIZE_FACTOR,
        "min_pixels": QWEN3_VL_MIN_IMAGE_PIXELS,
        "max_pixels": image_max_soft_tokens * QWEN3_VL_PIXELS_PER_TOKEN,
        "image_max_soft_tokens": image_max_soft_tokens,
    }


__all__ = [
    "APPROVED_EMBEDDING_IDENTITIES",
    "EMBEDDINGGEMMA2_DIMENSIONS",
    "EMBEDDINGGEMMA2_DOCUMENT_PROMPT_NAMES",
    "EMBEDDINGGEMMA2_DTYPES",
    "EMBEDDINGGEMMA2_FAMILY",
    "EMBEDDINGGEMMA2_IMAGE_SOFT_TOKENS",
    "EMBEDDINGGEMMA2_IMAGE_TOKEN_OVERHEAD",
    "EMBEDDINGGEMMA2_MAX_IMAGES_PER_INPUT",
    "EMBEDDINGGEMMA2_MAX_LENGTH_TOKENS",
    "EMBEDDINGGEMMA2_MODEL",
    "EMBEDDINGGEMMA2_NATIVE_DIMENSIONS",
    "EMBEDDINGGEMMA2_PROMPT_TEMPLATE_ID",
    "EMBEDDINGGEMMA2_QUERY_PROMPT_NAMES",
    "EMBEDDINGGEMMA2_REVISION",
    "EMBEDDING_IMAGE_MEDIA_TYPES",
    "IMAGE_EMBEDDING_FAMILIES",
    "MAX_EMBEDDING_IMAGE_BYTES",
    "MAX_EMBEDDING_IMAGE_PIXELS",
    "QWEN3_EMBEDDING_FAMILY",
    "QWEN3_EMBEDDING_MODEL_ID",
    "QWEN3_EMBEDDING_REVISION_ID",
    "QWEN3_PROMPT_TEMPLATE_ID",
    "QWEN3_VL_DEFAULT_INSTRUCTION",
    "QWEN3_VL_DTYPES",
    "QWEN3_VL_EMBEDDING_FAMILY",
    "QWEN3_VL_EMBEDDING_MODEL",
    "QWEN3_VL_EMBEDDING_REVISION",
    "QWEN3_VL_IMAGE_PREPROCESSING_VERSION",
    "QWEN3_VL_IMAGE_TOKEN_OVERHEAD",
    "QWEN3_VL_MAX_IMAGES_PER_INPUT",
    "QWEN3_VL_MAX_LENGTH_TOKENS",
    "QWEN3_VL_MIN_DIMENSIONS",
    "QWEN3_VL_MIN_IMAGE_PIXELS",
    "QWEN3_VL_NATIVE_DIMENSIONS",
    "QWEN3_VL_PIXELS_PER_TOKEN",
    "QWEN3_VL_PROMPT_TEMPLATE_ID",
    "QWEN3_VL_RESIZE_FACTOR",
    "EmbeddingFamily",
    "EmbeddingModality",
    "EmbeddingPromptIdentity",
    "EmbeddingRole",
    "approved_identity",
    "embeddinggemma2_prompt_identity",
    "prompt_sha256",
    "qwen3_prompt_identity",
    "qwen3_query_prompt_prefix",
    "qwen3_vl_image_preprocessing",
    "qwen3_vl_prompt_identity",
    "qwen3_vl_system_prompt",
    "validate_embedding_family_contract",
]
