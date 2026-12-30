"""Validated settings for the declared-name folder import."""

from __future__ import annotations

import unicodedata
from typing import Literal

from pydantic import BaseModel, ConfigDict, StrictStr, field_validator

from image_correction.knowledge_unicode import is_default_ignorable


class DeclaredNamesSettings(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, hide_input_in_errors=True)

    separator: StrictStr
    visibility_mode: Literal["trust_declaration", "model_check"]
    description_mode: Literal["shared_paragraph", "model_extract", "model_describe"]
    description_order: Literal["folder_order", "single_name_folder_first"]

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
        if value in {"model_check", "model_extract", "model_describe"}:
            raise ValueError(f"{value} is not implemented yet")
        return value
