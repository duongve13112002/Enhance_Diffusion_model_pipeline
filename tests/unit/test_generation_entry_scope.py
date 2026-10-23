"""Decision 449: the generation pipeline mount freezes the source scope at start, when enabled."""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from image_correction import generation_entry, generation_pipeline_runtime
from image_correction import image_generation as generation
from image_correction.correction_production import CorrectionProductionError
from image_correction.image_generation import GenerationError


@pytest.fixture(autouse=True)
def fresh_scope(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    generation.reset_source_scope_for_tests()
    # The mount stops after the freeze: no service is configured, so no route is mounted.
    monkeypatch.setattr(generation_entry, "_corrector", lambda context: None)
    monkeypatch.setattr(
        generation_pipeline_runtime, "generation_service_from_runtime", lambda *a, **k: None
    )
    yield
    generation.reset_source_scope_for_tests()


def _context(pipeline: Any) -> Any:
    settings = SimpleNamespace(generation_pipeline=pipeline)
    return SimpleNamespace(
        resolved=SimpleNamespace(settings=settings),
        requirement_runtime=None,
        config_sha256="0" * 64,
    )


def test_an_enabled_pipeline_freezes_the_scope_before_the_service_is_built() -> None:
    generation_entry.mount_generation_pipeline(_context(SimpleNamespace(enabled=True)))

    assert generation._frozen_scope is not None


@pytest.mark.parametrize("pipeline", [None, SimpleNamespace(enabled=False)])
def test_a_disabled_or_absent_pipeline_walks_no_scope(pipeline: Any) -> None:
    generation_entry.mount_generation_pipeline(_context(pipeline))

    assert generation._frozen_scope is None


@pytest.mark.parametrize(
    "error",
    [GenerationError("generation_scope_missing", 503), OSError("unreadable"), SyntaxError("bad")],
)
def test_a_scope_that_cannot_be_frozen_is_a_setup_error_and_caches_nothing(
    monkeypatch: pytest.MonkeyPatch, error: Exception
) -> None:
    def broken() -> tuple[Path, ...]:
        raise error

    monkeypatch.setattr(generation, "_walk_implementation_files", broken)

    with pytest.raises(CorrectionProductionError, match="generation_scope_unreadable"):
        generation_entry.mount_generation_pipeline(_context(SimpleNamespace(enabled=True)))
    assert generation._frozen_scope is None
