"""Evidence hash scopes cover every module on the served correction path (P3-d)."""

from __future__ import annotations

from pathlib import Path

import pytest

import image_correction
from image_correction import (
    editor_concurrency_smoke,
    flux2_private_http,
    flux2_service_concurrency_smoke,
    qwen21_qualification,
)

SOURCE = Path(image_correction.__file__).parent

# The Images Edit correction path: a change to any of these must stale HTTP evidence.
HTTP_REQUIRED = {
    "images_edit_endpoint.py",
    "openai_images_editor.py",
    "openai_images_correction_route.py",
    "composite_transport.py",
    "deterministic_composite.py",
    "correction_pipeline.py",
    "correction_production.py",
    "correction_composition.py",
    "editor_service.py",
    "image_headers.py",
    "masking.py",
}
# The editor service listener serves /v1/images/edits beside /v1/edit.
SERVICE_REQUIRED = {"editor_service.py", "images_edit_endpoint.py"}


@pytest.mark.parametrize(
    ("scope", "required"),
    [
        (flux2_private_http.IMPLEMENTATION_FILES, HTTP_REQUIRED),
        (qwen21_qualification.HTTP_IMPLEMENTATION_FILES, HTTP_REQUIRED),
        (qwen21_qualification.SERVICE_IMPLEMENTATION_FILES, SERVICE_REQUIRED),
        (flux2_service_concurrency_smoke.SERVICE_IMPLEMENTATION_FILES, SERVICE_REQUIRED),
        (editor_concurrency_smoke.SERVICE_IMPLEMENTATION_FILES, SERVICE_REQUIRED),
    ],
    ids=["flux-http", "qwen-http", "qwen-service", "flux-service", "local-service"],
)
def test_evidence_hash_scope_names_every_required_module(
    scope: tuple[str, ...], required: set[str]
) -> None:
    assert required <= set(scope), sorted(required - set(scope))
    assert len(scope) == len(set(scope))
    for name in scope:
        assert (SOURCE / name).is_file(), name


@pytest.mark.parametrize(
    "module", [flux2_service_concurrency_smoke, editor_concurrency_smoke], ids=["flux", "local"]
)
def test_service_hash_reads_exactly_the_declared_scope(
    module: object, monkeypatch: pytest.MonkeyPatch
) -> None:
    before = module._service_implementation_sha256()  # type: ignore[attr-defined]
    files = module.SERVICE_IMPLEMENTATION_FILES  # type: ignore[attr-defined]
    monkeypatch.setattr(module, "SERVICE_IMPLEMENTATION_FILES", tuple(files[:-1]))
    assert module._service_implementation_sha256() != before  # type: ignore[attr-defined]
