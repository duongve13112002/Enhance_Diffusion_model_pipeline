"""Test-only byte change of one package module, as the reference fingerprint reads it."""

from __future__ import annotations

from collections.abc import Callable, Generator
from pathlib import Path

import pytest

from image_correction import generation_keyword_evidence as evidence

SourceEdit = Callable[[str], None]


@pytest.fixture
def source_edit(monkeypatch: pytest.MonkeyPatch) -> Generator[SourceEdit, None, None]:
    """Append one comment to the named module as a new process would read it; no file changes."""

    fingerprint = evidence._reference_source_sha256
    original = Path.read_bytes

    def edit(name: str) -> None:
        target = Path(evidence.__file__).resolve().with_name(name)
        assert target.is_file()

        def changed(path: Path) -> bytes:
            data = original(path)
            return data + b"\n# changed\n" if path == target else data

        monkeypatch.setattr(Path, "read_bytes", changed)
        fingerprint.cache_clear()

    fingerprint.cache_clear()
    yield edit
    fingerprint.cache_clear()
