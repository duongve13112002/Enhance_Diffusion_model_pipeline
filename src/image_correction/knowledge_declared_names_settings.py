"""Validated settings for the declared-name folder import."""

from __future__ import annotations

import unicodedata
from typing import Annotated, Literal, Self

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    StrictFloat,
    StrictInt,
    StrictStr,
    field_validator,
    model_validator,
)

from image_correction.knowledge_unicode import is_default_ignorable

DescriptionDigest = Annotated[StrictStr, Field(pattern=r"^[0-9a-f]{64}$")]


class StoreDescriptionSettings(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, hide_input_in_errors=True)

    vlm_profile: StrictStr = Field(min_length=1)
    journal_directory: StrictStr = Field(min_length=1)
    vector_binding_sha256: DescriptionDigest
    max_calls: StrictInt = Field(ge=1)
    max_items_per_call: StrictInt = Field(ge=1)
    max_images_per_call: StrictInt = Field(ge=1)
    max_image_bytes_per_call: StrictInt = Field(ge=1)
    max_prompt_bytes: StrictInt = Field(ge=1)
    max_reply_bytes: StrictInt = Field(ge=1)
    timeout_seconds: StrictFloat = Field(gt=0, allow_inf_nan=False)


class DeclaredNamesSettings(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, hide_input_in_errors=True)

    separator: StrictStr
    visibility_mode: Literal["trust_declaration", "model_check"]
    description_mode: Literal["shared_paragraph", "model_extract", "model_describe"]
    description_order: Literal["folder_order", "single_name_folder_first"]
    description: StoreDescriptionSettings | None = Field(
        default=None, exclude_if=lambda value: value is None
    )

    @field_validator("separator")
    @classmethod
    def validate_separator(cls, value: str) -> str:
        # Protocol-bound: reserve one stable punctuation or symbol in the declared-name grammar.
        if (
            len(value) != 1
            or unicodedata.category(value)[0] not in {"P", "S"}
            or unicodedata.normalize("NFKC", value) != value
            or is_default_ignorable(value)
        ):
            raise ValueError("separator must be one normalized, visible punctuation or symbol")
        return value

    @field_validator("visibility_mode", "description_mode")
    @classmethod
    def require_implemented_mode(cls, value: str) -> str:
        if value in {"model_check", "model_extract"}:
            raise ValueError(f"{value} is not implemented yet")
        return value

    @model_validator(mode="after")
    def validate_description_mode(self) -> Self:
        if (self.description_mode == "model_describe") != (self.description is not None):
            raise ValueError("description is required exactly for model_describe")
        return self
