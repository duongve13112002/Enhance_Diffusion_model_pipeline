"""The managed FLUX.2 Klein reference listener's per-reference refusal (decision 59).

Evidence class: ``unit`` and ``mock_contract``. The real ``FluxReferenceListenerService``
and the real ASGI app serve both endpoints; the backend is the explicit test double of
``test_flux2_multireference`` and no model, GPU or network is used.
"""

from __future__ import annotations

import base64
import io
from dataclasses import replace
from pathlib import Path
from typing import Any

import httpx
import pytest
from PIL import Image
from test_flux2_editor import flux_capabilities
from test_flux2_multireference import _experimental_capabilities, _reference_request
from test_images_edit_endpoint import RecordingBackend, _record
from test_private_flux_evaluation import _stubbed_reports

from image_correction.config import FLUX_REFERENCE_MAX_PIXELS, load_runtime_settings
from image_correction.editor_client import _request_metadata
from image_correction.editor_contracts import EditRequest
from image_correction.editor_service import EditorServiceConfig, create_editor_app
from image_correction.flux2_editor import FLUX2_MODEL_ID
from image_correction.local_editor import EditorBackendRegistry, LocalEditorError
from image_correction.private_flux_evaluation import (
    REFERENCE_TOO_LARGE_CODE,
    FluxReferenceListenerService,
    load_flux_route_binding,
)

# The shared reference request carries 16x16 references (256 pixels each).
REFERENCE_PIXELS = 16 * 16


class _ImagesEdit:
    """Duck-typed ``ManagedImagesEditSettings`` for app construction."""

    mask_encoding = "openai_alpha"
    extension_fields = ("seed",)


def _config(*, references: bool = True) -> EditorServiceConfig:
    return EditorServiceConfig(
        max_image_bytes=1_000_000,
        max_image_pixels=1_000_000,
        max_request_body_bytes=2_000_000,
        max_output_bytes=1_000_000,
        max_queue_size=4,
        max_batch_size=2,
        max_concurrent_requests=2,
        batch_window_seconds=0,
        request_deadline_seconds=3,
        worker_startup_timeout_seconds=2.0,
        worker_count=1,
        reference_evaluation_enabled=references,
        reference_hard_limit=3 if references else 0,
        reference_soft_limit=1 if references else 0,
        reference_overflow_mode="warning",
        max_total_reference_pixels=REFERENCE_PIXELS * 3,
    )


def _listener(
    cap: int, *, references: bool = True, record: dict[str, Any] | None = None
) -> FluxReferenceListenerService:
    capabilities = _experimental_capabilities() if references else flux_capabilities()
    recorded = _record() if record is None else record

    def factory(_slot: int) -> EditorBackendRegistry:
        registry = EditorBackendRegistry()
        registry.register(RecordingBackend(capabilities.backend_id, recorded))
        return registry

    return FluxReferenceListenerService(
        _config(references=references),
        capabilities,
        factory,
        max_pixels_per_reference=cap,
    )


@pytest.mark.parametrize("cap", [0, -1, True, 1.5, "256", FLUX_REFERENCE_MAX_PIXELS + 1])
def test_listener_refuses_an_invalid_cap(cap: Any) -> None:
    with pytest.raises(ValueError, match="per-reference pixel cap is invalid"):
        _listener(cap)


def test_listener_cap_needs_a_reference_route() -> None:
    with pytest.raises(ValueError, match="needs a reference route"):
        _listener(REFERENCE_PIXELS, references=False)


def test_listener_refuses_a_reference_above_its_cap_before_admission() -> None:
    request = _reference_request(2)
    record = _record()
    refusing = _listener(REFERENCE_PIXELS - 1, record=record)
    try:
        with pytest.raises(LocalEditorError) as caught:
            refusing.edit(request)
        assert caught.value.code == REFERENCE_TOO_LARGE_CODE
        # Refused before admission: the backend never saw the request.
        assert record["batches"] == [] and not refusing.model_resident
    finally:
        refusing.close()
    # Non-default cap: exactly the reference area is admitted and never resized.
    admitting = _listener(REFERENCE_PIXELS, record=record)
    try:
        assert admitting.edit(request).request_id == request.request_id
    finally:
        admitting.close()
    ((received,),) = record["batches"]
    assert [item.image.data for item in received.references] == [
        item.image.data for item in request.references
    ]


def _edit_parts(request: EditRequest) -> tuple[tuple[str, tuple[str, bytes, str]], ...]:
    assert request.native_mask is not None
    return (
        ("metadata", ("request.json", _request_metadata(request), "application/json")),
        ("source", ("source.png", request.source.data, "image/png")),
        ("mask", ("mask.png", request.native_mask.image.data, "image/png")),
        *(
            (f"reference-{index}", (f"reference-{index}.png", item.image.data, "image/png"))
            for index, item in enumerate(request.references)
        ),
    )


def _alpha_mask(size: tuple[int, int]) -> bytes:
    image = Image.new("RGBA", size, (0, 0, 0, 255))
    image.putpixel((1, 1), (0, 0, 0, 0))
    buffer = io.BytesIO()
    image.save(buffer, format="PNG")
    return buffer.getvalue()


def _images_form(request: EditRequest) -> tuple[dict[str, str], list[Any]]:
    size = request.source.descriptor.size
    data = {
        "prompt": "Paint the mug cobalt blue.",
        "model": FLUX2_MODEL_ID,
        "n": "1",
        "response_format": "b64_json",
        "output_format": "png",
        "size": f"{size.width}x{size.height}",
        "stream": "false",
    }
    files: list[Any] = [("image[]", ("000-source.png", request.source.data, "image/png"))]
    files.extend(
        ("image[]", (f"{index + 1:03d}-reference.png", item.image.data, "image/png"))
        for index, item in enumerate(request.references)
    )
    files.append(
        ("mask", ("000-native-mask.png", _alpha_mask((size.width, size.height)), "image/png"))
    )
    return data, files


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("cap", "refused"), [(REFERENCE_PIXELS - 1, True), (REFERENCE_PIXELS, False)]
)
async def test_both_endpoints_refuse_an_oversized_reference_with_422(
    cap: int, refused: bool
) -> None:
    """Decision 59: ``/v1/edit`` and ``/v1/images/edits`` map the refusal to HTTP 422."""

    request = _reference_request(2)
    record = _record()
    listener = _listener(cap, record=record)
    app = create_editor_app(
        listener,
        authorization_value=None,
        images_edit=_ImagesEdit(),  # type: ignore[arg-type]
    )
    transport = httpx.ASGITransport(app=app)
    try:
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            project = await client.post(
                "/v1/edit",
                headers={"X-Editor-Contract-Version": request.schema_version},
                files=_edit_parts(request),
            )
            data, files = _images_form(request)
            images = await client.post("/v1/images/edits", data=data, files=files)
    finally:
        listener.close()
    for response in (project, images):
        if refused:
            assert response.status_code == 422, response.text
            assert response.json()["error"]["code"] == REFERENCE_TOO_LARGE_CODE
        else:
            assert response.status_code == 200, response.text
    if refused:
        # The project contract marks the refusal non-retryable; nothing was admitted.
        assert project.json()["error"]["retryable"] is False
        assert record["batches"] == []
        return
    candidate = base64.b64decode(images.json()["data"][0]["b64_json"])
    assert candidate.startswith(b"\x89PNG")
    # Both admitted requests reached the backend with the references as sent.
    sent = [item.image.data for item in request.references]
    received = [request for batch in record["batches"] for request in batch]
    assert len(received) == 2
    assert all([item.image.data for item in each.references] == sent for each in received)


def test_route_capability_binds_the_listener_cap(
    project_root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The refusal bound is route identity: another cap mints another capability."""

    resolved = load_runtime_settings(
        "configs/r1-private-flux-evaluation.example.yaml", project_root
    )
    _stubbed_reports(monkeypatch, resolved)
    first = load_flux_route_binding(resolved, "flux2-klein").capabilities.capability_id
    editor = resolved.settings.editor
    local = editor.local_services["flux2-klein"].model_copy(
        update={"max_pixels_per_reference": 262_144}
    )
    changed = replace(
        resolved,
        settings=resolved.settings.model_copy(
            update={
                "editor": editor.model_copy(
                    update={"local_services": {**editor.local_services, "flux2-klein": local}}
                )
            }
        ),
    )
    _stubbed_reports(monkeypatch, changed)
    assert load_flux_route_binding(changed, "flux2-klein").capabilities.capability_id != first
