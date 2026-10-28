"""Reviewed hosted Gemini model identities (decision 319(5), R3-POLICY-CHOICES (e)).

A Gemini model id may be used only when the profile approves it (``gemini.approved_models``)
AND this module lists it as reviewed for the requested kind. The reviewed table is artifact
identity: it records what the project has actually read about each model (kind, hosted
revision, SDK revision, output sizes, input limits), never a deployment choice. Which of the
reviewed models a deployment may call is the profile's decision.
"""

from __future__ import annotations

from collections.abc import Collection, Mapping
from dataclasses import dataclass
from enum import StrEnum
from types import MappingProxyType


class GeminiModelKind(StrEnum):
    """What a reviewed Gemini model is approved to do."""

    TEXT = "text"
    IMAGE = "image"


@dataclass(frozen=True, slots=True)
class GeminiReviewedModel:
    """One hosted model the project has reviewed against the installed SDK."""

    model_id: str
    kind: GeminiModelKind
    hosted_revision: str
    sdk_revision: str
    # Output side lengths the model documents; empty for a text model.
    supported_output_resolutions: frozenset[int]
    # Documented input-image limit for one request.
    max_input_images: int


GEMINI_SDK_REVISION = "google-genai-2.23.0"

# Artifact-bound: ids reviewed on 2026-10-10 against
# https://ai.google.dev/gemini-api/docs/models/gemini-3.1-flash-lite-image and the SDK pin.
GEMINI_REVIEWED_MODELS: Mapping[str, GeminiReviewedModel] = MappingProxyType(
    {
        "gemini-3.1-flash-lite-image": GeminiReviewedModel(
            model_id="gemini-3.1-flash-lite-image",
            kind=GeminiModelKind.IMAGE,
            hosted_revision="gemini-3.1-flash-lite-image-hosted",
            sdk_revision=GEMINI_SDK_REVISION,
            supported_output_resolutions=frozenset({1024}),
            max_input_images=14,
        ),
        "gemini-3.1-flash-lite": GeminiReviewedModel(
            model_id="gemini-3.1-flash-lite",
            kind=GeminiModelKind.TEXT,
            hosted_revision="gemini-3.1-flash-lite-hosted",
            sdk_revision=GEMINI_SDK_REVISION,
            supported_output_resolutions=frozenset(),
            # Images the model reads per request: the documented request image count, see
            # docs/note/R3-vlm-image-transfer-limits.md (decision 475). It was 0 while the model
            # was text-only; the VLM adapter (``gemini_vlm_settings``) bounds a call by it.
            max_input_images=3600,
        ),
    }
)


def require_reviewed_gemini_model(
    model_id: object,
    *,
    approved: Collection[str],
    kind: GeminiModelKind,
    what: str,
) -> GeminiReviewedModel:
    """Return the reviewed model, or refuse by name unless approved AND reviewed AND of ``kind``."""

    if not isinstance(model_id, str) or not model_id:
        raise ValueError(f"{what} must name a Gemini model id")
    reviewed = GEMINI_REVIEWED_MODELS.get(model_id)
    if reviewed is None:
        raise ValueError(f"{what} {model_id!r} is not a reviewed Gemini model")
    if model_id not in approved:
        raise ValueError(f"{what} {model_id!r} is not in gemini.approved_models")
    if reviewed.kind is not kind:
        raise ValueError(
            f"{what} {model_id!r} is a {reviewed.kind.value} model, not a {kind.value} model"
        )
    return reviewed


def require_output_resolution(
    model: GeminiReviewedModel, output_resolution: int, what: str
) -> None:
    """Refuse an output size the reviewed model does not document."""

    if output_resolution not in model.supported_output_resolutions:
        raise ValueError(
            f"{what} output_resolution {output_resolution} is not supported by {model.model_id!r}"
        )
