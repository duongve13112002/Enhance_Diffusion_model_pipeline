"""Decision 300: the FLUX listener enforces the capacity one its global projection declares.

Requirements: R-193, R-194, R-195. A concurrent second global (mask-free) edit is refused with
the typed 429 ``overloaded`` contract of the capacity-one listener, never queued. Native-mask
edits and generations keep the listener-wide admission and the micro-batching unchanged. The
pipeline is the labelled CPU double of ``test_flux2_generation``; no GPU, no live endpoint.
"""

from __future__ import annotations

import asyncio
import io
import threading
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import httpx
from PIL import Image
from test_flux2_generation import (
    RegularPipeline,
    backend,
    global_policy,
    global_request,
    policy,
    service,
)
from test_local_editor import png

from image_correction.editor_client import _request_metadata
from image_correction.editor_service import create_editor_app
from image_correction.service_signal_front import SignalContext, SignalPolicy
from image_correction.service_signals import Replication

OVERLOADED = "overloaded"


def _alpha_mask(size: int = 16) -> bytes:
    image = Image.new("RGBA", (size, size), (0, 0, 0, 255))
    for x in range(4, 8):
        for y in range(4, 8):
            image.putpixel((x, y), (0, 0, 0, 0))
    buffer = io.BytesIO()
    image.save(buffer, format="PNG")
    return buffer.getvalue()


def _app(
    project_tmp: Path, pipe: RegularPipeline, signals: SignalContext | None = None
) -> tuple[Any, Any]:
    core = backend(project_tmp, pipe)
    managed = service(core)
    app = create_editor_app(
        managed,
        signals=signals,
        images_edit=SimpleNamespace(
            mask_encoding="openai_alpha", extension_fields=("seed", "strength")
        ),
        images_generations=policy(),
        generation_root=project_tmp,
        generation_deployment={},
        flux_global_edit=global_policy(),
        global_configuration={},
    )
    return app, managed


def _global_form(managed: Any, prompt: str) -> dict[str, Any]:
    return {
        "data": {"model": managed.capabilities.model_id, "prompt": prompt},
        "files": [("image[]", ("source.png", png(16, 16, color=(1, 2, 3)), "image/png"))],
    }


def _native_form(managed: Any, prompt: str) -> dict[str, Any]:
    form = _global_form(managed, prompt)
    form["files"].append(("mask", ("000-native-mask.png", _alpha_mask(), "image/png")))
    return form


def _active(info: dict[str, Any]) -> int:
    return int(info["active_endpoint_requests"])


def test_a_concurrent_second_global_edit_is_refused_and_the_first_is_served(
    project_tmp: Path,
) -> None:
    async def run() -> None:
        pipe = RegularPipeline()
        pipe.entered, pipe.release = threading.Event(), threading.Event()
        app, managed = _app(project_tmp, pipe)
        try:
            async with httpx.AsyncClient(
                transport=httpx.ASGITransport(app=app), base_url="http://test"
            ) as client:
                held = asyncio.create_task(
                    client.post("/v1/images/edits", **_global_form(managed, "held"))
                )
                assert await asyncio.to_thread(pipe.entered.wait, 30)
                second = await client.post("/v1/images/edits", **_global_form(managed, "second"))
                assert second.status_code == 429
                assert second.json()["error"]["code"] == OVERLOADED
                pipe.release.set()
                served = await held
                assert served.status_code == 200, served.text
                assert len(pipe.calls) == 1 and pipe.calls[0]["prompt"] == ["held"]
                # The admission is released: a later global edit is not refused as overloaded
                # (the one-shot double cannot reload, so it fails past admission instead).
                again = await client.post("/v1/images/edits", **_global_form(managed, "again"))
                assert again.status_code != 429, again.text
                info = (await client.get("/v1/service-info")).json()
                assert _active(info) == 0
        finally:
            pipe.release.set()
            managed.close(timeout_seconds=30)

    asyncio.run(run())


def test_a_native_mask_edit_beside_a_held_global_edit_keeps_the_listener_admission(
    project_tmp: Path,
) -> None:
    async def run() -> None:
        pipe = RegularPipeline()
        pipe.entered, pipe.release = threading.Event(), threading.Event()
        app, managed = _app(project_tmp, pipe)
        try:
            async with httpx.AsyncClient(
                transport=httpx.ASGITransport(app=app), base_url="http://test"
            ) as client:
                held = asyncio.create_task(
                    client.post("/v1/images/edits", **_global_form(managed, "held"))
                )
                assert await asyncio.to_thread(pipe.entered.wait, 30)
                native = asyncio.create_task(
                    client.post("/v1/images/edits", **_native_form(managed, "native"))
                )
                for _ in range(200):
                    info = (await client.get("/v1/service-info")).json()
                    if _active(info) == 2:
                        break
                    await asyncio.sleep(0.05)
                assert _active(info) == 2, "the native-mask edit must be admitted beside it"
                # Listener-wide capacity (2) is exhausted: this one is refused by the old rule.
                third = await client.post("/v1/images/edits", **_native_form(managed, "third"))
                assert (third.status_code, third.json()["error"]["code"]) == (429, OVERLOADED)
                pipe.release.set()
                assert (await held).status_code == 200
                result = await native
                assert result.status_code != 429, result.text
        finally:
            pipe.release.set()
            managed.close(timeout_seconds=30)

    asyncio.run(run())


def test_a_global_edit_is_not_refused_by_native_mask_traffic(project_tmp: Path) -> None:
    async def run() -> None:
        pipe = RegularPipeline()
        pipe.entered, pipe.release = threading.Event(), threading.Event()
        app, managed = _app(project_tmp, pipe)
        try:
            async with httpx.AsyncClient(
                transport=httpx.ASGITransport(app=app), base_url="http://test"
            ) as client:
                native = asyncio.create_task(
                    client.post("/v1/images/edits", **_native_form(managed, "native"))
                )
                for _ in range(200):
                    if _active((await client.get("/v1/service-info")).json()) == 1:
                        break
                    await asyncio.sleep(0.05)
                glob = asyncio.create_task(
                    client.post("/v1/images/edits", **_global_form(managed, "global"))
                )
                for _ in range(200):
                    info = (await client.get("/v1/service-info")).json()
                    if _active(info) == 2:
                        break
                    await asyncio.sleep(0.05)
                assert _active(info) == 2, "the global edit must be admitted beside native"
                pipe.release.set()
                results = await asyncio.gather(native, glob)
                assert all(item.status_code != 429 for item in results)
        finally:
            pipe.release.set()
            managed.close(timeout_seconds=30)

    asyncio.run(run())


def test_ready_counts_the_taken_global_slot_against_the_free_requests(project_tmp: Path) -> None:
    """S1 fix round 1 (F6): the capacity-one projection narrows ``requests_free`` of ``/ready``."""

    async def run() -> None:
        pipe = RegularPipeline()
        pipe.entered, pipe.release = threading.Event(), threading.Event()
        signals = SignalContext(SignalPolicy(7, False, False), Replication(True, ()))
        app, managed = _app(project_tmp, pipe, signals)
        try:
            async with httpx.AsyncClient(
                transport=httpx.ASGITransport(app=app), base_url="http://test"
            ) as client:
                idle = (await client.get("/ready")).json()
                assert (idle["requests_limit"], idle["requests_free"]) == (2, 2)
                held = asyncio.create_task(
                    client.post("/v1/images/edits", **_global_form(managed, "held"))
                )
                assert await asyncio.to_thread(pipe.entered.wait, 30)
                # The endpoint still has a slot, but a global edit would be refused: no room.
                full = (await client.get("/ready")).json()
                assert _active((await client.get("/v1/service-info")).json()) == 1
                assert (full["requests_active"], full["requests_free"]) == (2, 0)
                assert full["saturated"] is True and full["ready"] is True
                pipe.release.set()
                assert (await held).status_code == 200
                after = (await client.get("/ready")).json()
                assert (after["requests_active"], after["requests_free"]) == (0, 2)
        finally:
            pipe.release.set()
            managed.close(timeout_seconds=30)

    asyncio.run(run())


def test_the_global_admission_is_released_on_a_refused_or_failing_request(
    project_tmp: Path,
) -> None:
    async def run() -> None:
        pipe = RegularPipeline()
        pipe.raise_error = RuntimeError("synthetic backend failure")
        app, managed = _app(project_tmp, pipe)
        try:
            async with httpx.AsyncClient(
                transport=httpx.ASGITransport(app=app), base_url="http://test"
            ) as client:
                for _ in range(3):
                    failed = await client.post("/v1/images/edits", **_global_form(managed, "boom"))
                    assert failed.status_code != 429, failed.text
                pipe.raise_error = None
                later = await client.post("/v1/images/edits", **_global_form(managed, "ok"))
                assert later.status_code != 429, later.text
                assert _active((await client.get("/v1/service-info")).json()) == 0
        finally:
            managed.close(timeout_seconds=30)

    asyncio.run(run())


def test_the_editor_route_cannot_carry_the_global_projection(project_tmp: Path) -> None:
    # ``/v1/edit`` requires a mask part from a mask-capable listener, so a global (mask-free)
    # request never reaches the service there: the one global admission lives on Images Edit.
    async def run() -> None:
        pipe = RegularPipeline()
        app, managed = _app(project_tmp, pipe)
        request = global_request()
        try:
            async with httpx.AsyncClient(
                transport=httpx.ASGITransport(app=app), base_url="http://test"
            ) as client:
                for mask in (None, _alpha_mask()):
                    files = [
                        ("metadata", ("r.json", _request_metadata(request), "application/json")),
                        ("source", ("source.png", request.source.data, "image/png")),
                    ]
                    if mask is not None:
                        files.append(("mask", ("mask.png", mask, "image/png")))
                    response = await client.post("/v1/edit", files=files)
                    assert response.status_code == 422, response.text
                assert pipe.calls == []
        finally:
            managed.close(timeout_seconds=30)

    asyncio.run(run())


def test_a_listener_without_a_global_projection_has_no_global_admission(
    project_tmp: Path,
) -> None:
    async def run() -> None:
        pipe = RegularPipeline()
        managed = service(backend(project_tmp, pipe))
        app = create_editor_app(
            managed,
            images_edit=SimpleNamespace(mask_encoding="openai_alpha", extension_fields=("seed",)),
            images_generations=policy(),
            generation_root=project_tmp,
            generation_deployment={},
            flux_global_edit=global_policy(mode="disabled"),
            global_configuration={},
        )
        assert managed.global_capabilities is None
        try:
            async with httpx.AsyncClient(
                transport=httpx.ASGITransport(app=app), base_url="http://test"
            ) as client:
                refused = await client.post("/v1/images/edits", **_global_form(managed, "x"))
                assert (refused.status_code, refused.json()["error"]["code"]) == (
                    503,
                    "global_edit_disabled",
                )
                assert _active((await client.get("/v1/service-info")).json()) == 0
        finally:
            managed.close(timeout_seconds=30)

    asyncio.run(run())


def test_generations_are_not_subject_to_the_global_admission(project_tmp: Path) -> None:
    async def run() -> None:
        pipe = RegularPipeline()
        pipe.entered, pipe.release = threading.Event(), threading.Event()
        app, managed = _app(project_tmp, pipe)
        try:
            async with httpx.AsyncClient(
                transport=httpx.ASGITransport(app=app), base_url="http://test"
            ) as client:
                held = asyncio.create_task(
                    client.post("/v1/images/edits", **_global_form(managed, "held"))
                )
                assert await asyncio.to_thread(pipe.entered.wait, 30)
                # A wrong-model generation reaches request validation (400), not the 429.
                probe = await client.post(
                    "/v1/images/generations", json={"model": "wrong", "prompt": "x"}
                )
                assert probe.status_code == 400, probe.text
                pipe.release.set()
                assert (await held).status_code == 200
        finally:
            pipe.release.set()
            managed.close(timeout_seconds=30)

    asyncio.run(run())
