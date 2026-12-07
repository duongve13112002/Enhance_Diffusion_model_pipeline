"""R-261 profile collections are bounded by their protocol vocabularies."""

from pathlib import Path

import pytest
from pydantic import BaseModel, ValidationError

from image_correction.config import load_runtime_settings


@pytest.mark.parametrize(
    ("profile", "section", "field", "override", "overflow"),
    [
        (
            "configs/dev.yaml",
            ("editor", "local", "images_edit"),
            "extension_fields",
            ("strength", "seed"),
            3,
        ),
        (
            "configs/external-openai-images.example.yaml",
            ("editor", "openai_images"),
            "extension_fields",
            ("seed",),
            3,
        ),
        (
            "configs/dev.yaml",
            ("knowledge", "import_limits"),
            "allowed_media_types",
            ("application/json", "text/plain", "image/jpeg", "image/png", "image/webp"),
            6,
        ),
        (
            "configs/services/embedding-gemma2.example.yaml",
            ("embedding", "engine"),
            "modalities",
            ("image", "text"),
            3,
        ),
        (
            "configs/services/embedding-gemma2.example.yaml",
            ("embedding", "engine"),
            "allowed_image_media_types",
            ("image/webp", "image/png", "image/jpeg"),
            4,
        ),
    ],
)
def test_required_collection_uses_the_protocol_domain(
    project_root: Path,
    profile: str,
    section: tuple[str, ...],
    field: str,
    override: tuple[str, ...],
    overflow: int,
) -> None:
    block: object = load_runtime_settings(profile, project_root).settings
    for name in section:
        block = getattr(block, name)
    assert isinstance(block, BaseModel)
    schema = type(block)
    values = block.model_dump(mode="python")
    assert values[field] != override
    assert getattr(schema.model_validate({**values, field: override}), field) == override

    with pytest.raises(ValidationError) as too_many:
        schema.model_validate({**values, field: [override[0]] * overflow})
    error = too_many.value.errors()[0]
    assert (error["loc"], error["type"]) == ((field,), "too_long")

    for invalid in ((override[0], override[0]), ("unsupported",)):
        with pytest.raises(ValidationError):
            schema.model_validate({**values, field: invalid})
    del values[field]
    with pytest.raises(ValidationError):
        schema.model_validate(values)
