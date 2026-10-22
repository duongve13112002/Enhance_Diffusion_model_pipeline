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
from test_local_editor import image_payload, png
from test_private_flux_evaluation import _stubbed_reports

from image_correction.config import FLUX_REFERENCE_MAX_PIXELS, load_runtime_settings
from image_correction.editor_client import _request_metadata
from image_correction.editor_contracts import EditRequest, ImageRole
from image_correction.editor_service import EditorServiceConfig, create_editor_app
from image_correction.flux2_editor import FLUX2_MODEL_ID
from image_correction.local_editor import EditorBackendRegistry, LocalEditorError
from image_correction.private_flux_evaluation import (
    REFERENCE_TOO_LARGE_CODE,
    FluxReferenceListenerService,
    FluxRouteError,
    flux_service_from_settings,
    load_flux_route_binding,
)
from image_correction.reference_downscale import (
    REFERENCE_GEOMETRY_MISMATCH,
    REFERENCE_SIZE_NOT_MULTIPLE,
)
from tests.config_factories import make_editor_service_config

# The shared reference request carries 16x16 references (256 pixels each).
REFERENCE_PIXELS = 16 * 16
# A test multiple whose square fits below REFERENCE_PIXELS, so a cap one pixel under the
# reference area stays valid; the configured FLUX.2 Klein multiple is 16.
TEST_MULTIPLE = 8


class _ImagesEdit:
    """Duck-typed ``ManagedImagesEditSettings`` for app construction."""

    mask_encoding = "openai_alpha"
    extension_fields = ("seed",)


def _config(*, references: bool = True) -> EditorServiceConfig:
    return make_editor_service_config(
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
    cap: int,
    *,
    references: bool = True,
    record: dict[str, Any] | None = None,
    multiple: Any = TEST_MULTIPLE,
    policy: Any = "one_size",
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
        reference_size_multiple=multiple,
        reference_size_policy=policy,
    )


@pytest.mark.parametrize("policy", [None, "", "uniform", "per-reference", 1])
def test_listener_refuses_a_missing_or_unknown_size_policy(policy: Any) -> None:
    with pytest.raises(ValueError, match="reference size policy is invalid"):
        _listener(REFERENCE_PIXELS, policy=policy)


@pytest.mark.parametrize("cap", [0, -1, True, 1.5, "256", FLUX_REFERENCE_MAX_PIXELS + 1])
def test_listener_refuses_an_invalid_cap(cap: Any) -> None:
    with pytest.raises(ValueError, match="per-reference pixel cap is invalid"):
        _listener(cap)


@pytest.mark.parametrize("multiple", [0, -1, True, 1.5, "8", 17])
def test_listener_refuses_an_invalid_size_multiple(multiple: Any) -> None:
    """WP12-B2e: the multiple is a positive integer whose square fits under the cap."""

    with pytest.raises(ValueError, match="reference size multiple is invalid"):
        _listener(REFERENCE_PIXELS, multiple=multiple)
    # The largest valid multiple for this cap: 16 * 16 == 256.
    _listener(REFERENCE_PIXELS, multiple=16).close()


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


def _sized_request(*sizes: tuple[int, int]) -> EditRequest:
    """The shared reference request with one reference of each size, in order."""

    request = _reference_request(len(sizes))
    references = tuple(
        reference.model_copy(
            update={
                "image": image_payload(
                    f"reference-image-{index}",
                    ImageRole.REFERENCE,
                    png(*size, color=(index + 10, index + 20, index + 30)),
                )
            }
        )
        for index, (reference, size) in enumerate(zip(request.references, sizes, strict=True))
    )
    return EditRequest.model_validate(
        {**request.model_dump(mode="python"), "references": references}
    )


def _mismatched_request() -> EditRequest:
    """The shared two-reference request with its second reference at 16 x 8."""

    return _sized_request((16, 16), (16, 8))


def test_listener_refuses_references_of_different_sizes_before_admission() -> None:
    """WP12-B2d (PM decision): the pinned pipeline would crop them, so none is admitted."""

    record = _record()
    listener = _listener(REFERENCE_PIXELS, record=record)
    try:
        with pytest.raises(LocalEditorError) as caught:
            listener.edit(_mismatched_request())
        assert caught.value.code == REFERENCE_GEOMETRY_MISMATCH == "reference_geometry_mismatch"
        assert record["batches"] == [] and not listener.model_resident
        # The cap check runs first, so an oversized reference keeps its precise code.
        tight = _listener(REFERENCE_PIXELS - 1, record=record)
        try:
            with pytest.raises(LocalEditorError) as oversized:
                tight.edit(_mismatched_request())
            assert oversized.value.code == REFERENCE_TOO_LARGE_CODE
        finally:
            tight.close()
        # A set of one size is admitted unchanged.
        assert listener.edit(_reference_request(2)).request_id
    finally:
        listener.close()
    assert len(record["batches"]) == 1


def test_per_reference_listener_admits_references_of_different_sizes() -> None:
    """Decision 447: ``per_reference`` drops the geometry refusal, not the cap or multiple."""

    record = _record()
    listener = _listener(REFERENCE_PIXELS, record=record, policy="per_reference")
    try:
        assert listener.edit(_mismatched_request()).request_id
        # The cap check still comes first, with its precise code.
        tight = _listener(REFERENCE_PIXELS - 1, record=record, policy="per_reference")
        try:
            with pytest.raises(LocalEditorError) as oversized:
                tight.edit(_mismatched_request())
            assert oversized.value.code == REFERENCE_TOO_LARGE_CODE
        finally:
            tight.close()
    finally:
        listener.close()
    assert len(record["batches"]) == 1


@pytest.mark.asyncio
async def test_both_endpoints_refuse_references_of_different_sizes_with_422() -> None:
    request = _mismatched_request()
    record = _record()
    listener = _listener(REFERENCE_PIXELS, record=record)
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
        assert response.status_code == 422, response.text
        assert response.json()["error"]["code"] == REFERENCE_GEOMETRY_MISMATCH
    assert project.json()["error"]["retryable"] is False
    assert record["batches"] == []


def test_listener_refuses_a_non_multiple_reference_before_admission() -> None:
    """WP12-B2e (Codex medium): the pipeline would crop it, so it is never admitted."""

    record = _record()
    listener = _listener(REFERENCE_PIXELS, record=record, multiple=16)
    try:
        for sizes in (((12, 16),), ((16, 12),), ((16, 16), (12, 12))):
            with pytest.raises(LocalEditorError) as caught:
                listener.edit(_sized_request(*sizes))
            assert caught.value.code == REFERENCE_SIZE_NOT_MULTIPLE
            assert caught.value.code == "reference_size_not_multiple"
        assert record["batches"] == [] and not listener.model_resident
        # The cap check runs first: an oversized non-multiple reference is too large.
        tight = _listener(12 * 12 - 1, record=record)
        try:
            with pytest.raises(LocalEditorError) as oversized:
                tight.edit(_sized_request((12, 12)))
            assert oversized.value.code == REFERENCE_TOO_LARGE_CODE
        finally:
            tight.close()
        # Non-default multiple: 12 x 12 is refused at 16 and admitted unchanged at 4.
        coarse = _listener(REFERENCE_PIXELS, record=record, multiple=4)
        try:
            request = _sized_request((12, 12), (12, 12))
            assert coarse.edit(request).request_id == request.request_id
        finally:
            coarse.close()
        # The geometry check runs last: multiples of different sizes keep its code.
        fine = _listener(REFERENCE_PIXELS, record=record, multiple=8)
        try:
            with pytest.raises(LocalEditorError) as mismatched:
                fine.edit(_sized_request((16, 16), (8, 8)))
            assert mismatched.value.code == REFERENCE_GEOMETRY_MISMATCH
        finally:
            fine.close()
    finally:
        listener.close()
    ((received,),) = record["batches"]
    assert [item.image.descriptor.size.width for item in received.references] == [12, 12]


@pytest.mark.asyncio
async def test_both_endpoints_refuse_a_non_multiple_reference_with_422() -> None:
    request = _sized_request((16, 16), (12, 12))
    record = _record()
    listener = _listener(REFERENCE_PIXELS, record=record, multiple=16)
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
        assert response.status_code == 422, response.text
        assert response.json()["error"]["code"] == REFERENCE_SIZE_NOT_MULTIPLE
    assert project.json()["error"]["retryable"] is False
    assert record["batches"] == []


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


def test_route_capability_binds_the_reference_size_policy(
    project_root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    resolved = load_runtime_settings(
        "configs/r1-private-flux-evaluation.example.yaml", project_root
    )
    _stubbed_reports(monkeypatch, resolved)
    first = load_flux_route_binding(resolved, "flux2-klein").capabilities.capability_id
    editor = resolved.settings.editor
    local = editor.local_services["flux2-klein"].model_copy(
        update={"reference_size_policy": "one_size"}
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


@pytest.mark.parametrize("multiple", [16, 32])
def test_the_route_listener_takes_its_size_multiple_from_the_route(
    project_root: Path, monkeypatch: pytest.MonkeyPatch, multiple: int
) -> None:
    """WP12-B2e: the listener's multiple is the route's ``source_size_multiple``.

    16 is the r1-private value; 32 is a non-default override. A route that lacks the
    multiple or the cap (settings built without validation) fails closed instead of
    falling back to a default.
    """

    import image_correction.editor_service as service_module
    import image_correction.private_flux_evaluation as private_module

    resolved = load_runtime_settings(
        "configs/r1-private-flux-evaluation.example.yaml", project_root
    )
    captured: dict[str, Any] = {}

    class _RecordingListener:
        def __init__(self, *_args: Any, **kwargs: Any) -> None:
            captured.update(kwargs)

    monkeypatch.setattr(private_module, "FluxReferenceListenerService", _RecordingListener)
    monkeypatch.setattr(
        service_module, "editor_service_config_from_settings", lambda *_a, **_k: _config()
    )
    monkeypatch.setattr(
        service_module, "editor_resource_envelope_from_settings", lambda *_a, **_k: None
    )
    monkeypatch.setattr(
        service_module,
        "_registry_factory_from_settings",
        lambda *_a, **_k: lambda _slot: EditorBackendRegistry(),
    )

    def route_with(**update: Any) -> Any:
        editor = resolved.settings.editor
        local = editor.local_services["flux2-klein"].model_copy(update=update)
        changed = replace(
            resolved,
            settings=resolved.settings.model_copy(
                update={
                    "editor": editor.model_copy(
                        update={
                            "local": local,
                            "local_services": {**editor.local_services, "flux2-klein": local},
                        }
                    )
                }
            ),
        )
        _stubbed_reports(monkeypatch, changed)
        return changed

    flux_service_from_settings(route_with(source_size_multiple=multiple), "flux2-klein")
    assert captured["reference_size_multiple"] == multiple
    assert captured["max_pixels_per_reference"] == FLUX_REFERENCE_MAX_PIXELS
    assert captured["reference_size_policy"] == "per_reference"
    flux_service_from_settings(
        route_with(source_size_multiple=multiple, reference_size_policy="one_size"), "flux2-klein"
    )
    assert captured["reference_size_policy"] == "one_size"
    with pytest.raises(FluxRouteError, match="lacks its reference size policy"):
        flux_service_from_settings(route_with(reference_size_policy=None), "flux2-klein")
    with pytest.raises(FluxRouteError, match="lacks its size multiple"):
        flux_service_from_settings(route_with(source_size_multiple=None), "flux2-klein")
    with pytest.raises(FluxRouteError, match="lacks its per-reference pixel cap"):
        flux_service_from_settings(route_with(max_pixels_per_reference=None), "flux2-klein")
