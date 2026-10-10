"""R3 GEN-CONFIG fold-ins of the GEN-WIRE review residuals (RV-1, RV-3).

RV-1: ``EditorProcessAdapter.validate_reference_generation`` admits a reference-generation
request inside the listener's limits, refuses one above them and refuses every request as
disabled when the listener declares no limits, for both the FLUX.2 Klein and the
Qwen-Image-2.1 backend. Admission runs in the parent and starts no compute child.

RV-3: the Edit ``service-info`` projection derives its generation modes from the one
``GenerationSettings.mode`` Literal instead of copying it by hand.

Doubles are labelled: the backends are the real admission classes with the pipeline and
tokenizer replaced by the shared test doubles; nothing here is live inference.
"""

from __future__ import annotations

from dataclasses import replace
from pathlib import Path
from typing import Any, get_args

import pytest
from test_flux2_generation import RegularPipeline
from test_image_generation import settings as text_settings
from test_image_generation_fix_round import process_config
from test_qwen21_editor import _tokenizer_loader, qwen_config
from test_reference_generation import COLORS, flux_core, item_for, limits

from image_correction.editor_process import EditorProcessAdapter
from image_correction.image_generation import GenerationError, GenerationSettings

FLUX = "flux"
QWEN = "qwen"


def adapter_for(
    backend: str, root: Path, count: int | None, total: int = 100_000
) -> EditorProcessAdapter:
    """A real adapter whose parent-side admission holds the listener's limits."""

    if backend == FLUX:
        core = flux_core(root, RegularPipeline(), None)
        config = process_config(core.config)
    else:
        config = process_config(
            qwen_config(root, generation_settings_json=text_settings().model_dump_json())
        )
    if count is not None:
        config = replace(config, reference_generation=limits(count, total))
    adapter = EditorProcessAdapter(config)
    if backend == QWEN:
        # Labelled double: the real admission counts prompt tokens with this fake tokenizer.
        adapter._admission.tokenizer_loader = _tokenizer_loader  # type: ignore[union-attr]
    return adapter


def request_of(backend: str, references: int) -> Any:
    return item_for(COLORS[:references], flux=backend == FLUX).request


@pytest.mark.parametrize("backend", [FLUX, QWEN])
def test_adapter_admits_references_within_the_configured_limit(
    backend: str, project_tmp: Path
) -> None:
    adapter = adapter_for(backend, project_tmp, 3)
    for references in (1, 2, 3):
        adapter.validate_reference_generation(request_of(backend, references))
    # Admission is a parent-side check: no compute child was started.
    assert adapter.snapshot().generation == 0 and not adapter.loaded


@pytest.mark.parametrize("backend", [FLUX, QWEN])
def test_adapter_refuses_references_above_the_configured_limit(
    backend: str, project_tmp: Path
) -> None:
    adapter = adapter_for(backend, project_tmp, 3)
    with pytest.raises(GenerationError, match="reference_limit_exceeded"):
        adapter.validate_reference_generation(request_of(backend, 4))
    assert adapter.snapshot().generation == 0 and not adapter.loaded


@pytest.mark.parametrize("backend", [FLUX, QWEN])
def test_adapter_limit_is_the_configured_value_not_a_constant(
    backend: str, project_tmp: Path
) -> None:
    # Non-default override: the same three references pass at 3 and fail at 2.
    adapter_for(backend, project_tmp / "three", 3).validate_reference_generation(
        request_of(backend, 3)
    )
    with pytest.raises(GenerationError, match="reference_limit_exceeded"):
        adapter_for(backend, project_tmp / "two", 2).validate_reference_generation(
            request_of(backend, 3)
        )


@pytest.mark.parametrize("backend", [FLUX, QWEN])
def test_adapter_refuses_the_total_pixel_budget(backend: str, project_tmp: Path) -> None:
    # Each synthetic reference is 16x16 = 256 pixels.
    adapter = adapter_for(backend, project_tmp, 3, total=511)
    adapter.validate_reference_generation(request_of(backend, 1))
    with pytest.raises(GenerationError, match="reference_pixel_budget_exceeded"):
        adapter.validate_reference_generation(request_of(backend, 2))


@pytest.mark.parametrize("backend", [FLUX, QWEN])
def test_adapter_without_limits_refuses_as_disabled(backend: str, project_tmp: Path) -> None:
    adapter = adapter_for(backend, project_tmp, None)
    for references in (1, 3):
        with pytest.raises(GenerationError) as error:
            adapter.validate_reference_generation(request_of(backend, references))
        assert error.value.code == "reference_generation_disabled" and error.value.status == 503
    assert adapter.snapshot().generation == 0 and not adapter.loaded


def test_service_info_generation_modes_are_derived_from_the_settings_literal() -> None:
    from image_correction import images_edit_qualification as qualification

    derived = frozenset(get_args(GenerationSettings.model_fields["mode"].annotation))
    assert derived == qualification._INFO_GENERATION_MODES
    # Pin the current vocabulary so a Literal change is a visible, reviewed edit.
    assert derived == {"disabled", "qualification", "qualified"}
