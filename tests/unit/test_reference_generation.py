"""R3 GEN-WIRE: reference-conditioned generation on the Images Edit wire (``canvas=none``).

Tracked pre-mortem table: ``tasks/R3_GEN_WIRE_TASK.md`` maps every attack of the Gemini
catalogue (``.tmp/pm-state/gen-w1-premortem-gemini-20261009.md``, GEN-WIRE part) to a test
below. Fail-closed invariant under test (allowlist): a request is reference generation if
and only if the form declares exactly ``canvas=none``, carries no mask or ``strength``,
names ``size`` explicitly and holds 1..limit images under one field name; the images reach
the pipeline ``image=`` list index for index with no SOURCE role; one request never shares
a pipeline batch with another; an unqualified external endpoint never advertises it.

Doubles are labelled: ``RegularPipeline`` / ``QwenPipelineDouble`` replace the Diffusers
pipelines, ``TransportBoundaryDouble`` replaces the OpenAI SDK transport, and
``ReferenceBackendDouble`` replaces a model backend for scheduling tests. Nothing here is
live inference.
"""

from __future__ import annotations

import asyncio
import base64
import hashlib
import io
import json
import random
import sys
import threading
import time
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import httpx
import pytest
from hypothesis import HealthCheck, given
from hypothesis import settings as hypothesis_settings
from hypothesis import strategies as st
from PIL import Image
from pydantic import ValidationError
from starlette.datastructures import Headers
from test_flux2_generation import RegularPipeline, global_policy, policy
from test_flux2_generation import backend as flux_backend
from test_flux2_generation import service as flux_service
from test_image_generation import client_settings, generated, image_bytes
from test_image_generation import settings as text_settings
from test_image_generation_fix_round import bind_report, process_config
from test_images_edit_endpoint import RecordingBackend, _qwen_capabilities, _record, _service
from test_local_editor import png
from test_qwen21_editor import _tokenizer_loader, fake_torch, qwen_config

from image_correction.concurrency import ServiceBusyError
from image_correction.config import (
    ConfigurationError,
    LocalEditorSettings,
    ReferenceGenerationListenerSettings,
    load_runtime_settings,
)
from image_correction.editor_contracts import ImageRole
from image_correction.editor_process import EditorProcessAdapter
from image_correction.editor_service import EditorManagedService, create_editor_app
from image_correction.editor_worker_protocol import minimum_reference_request_frame_bytes
from image_correction.flux2_image_backend import Flux2ImageBackend
from image_correction.image_generation import (
    WIRE_FIELDS,
    GenerationError,
    GenerationRequest,
    GenerationWorkItem,
    generation_batch_payload,
    normalize_generation,
)
from image_correction.image_generation_client import GenerationClientSettings
from image_correction.images_edit_endpoint import (
    ImagesEditEndpointConfig,
    ImagesEditInputError,
    ImagesEditLimits,
    ImagesEditUpload,
    build_images_edit_request,
    read_images_edit_upload,
)
from image_correction.local_editor import EditorBackendRegistry
from image_correction.process_origin import PARENT_PACKAGE_ROOT, package_root
from image_correction.qwen21_editor import (
    QWEN21_MAX_REFERENCE_IMAGES,
    Qwen21ReferenceEditBackend,
)
from image_correction.reference_generation import (
    CANVAS_NONE,
    QWEN21_MAX_CONDITION_IMAGES,
    REFERENCE_CLIENT_CODES,
    REFERENCE_ERROR_CODES,
    REFERENCE_GENERATION_CAPABILITY,
    REFERENCE_IMAGE_PIXELS_LIMIT,
    REFERENCE_MAX_SIDE,
    REFERENCE_TOTAL_PIXELS_LIMIT,
    REFERENCE_WIRE_MAX_IMAGES,
    ReferenceBinding,
    ReferenceGenerationClient,
    ReferenceGenerationClientSettings,
    ReferenceGenerationLimits,
    ReferenceGenerationRequest,
    ReferenceGenerationWorkItem,
    build_reference_generation_calls,
    parse_reference_requests,
    reference_batch_payload,
    reference_bindings,
)

ROOT = Path(__file__).resolve().parents[2]
assert Path(__import__("image_correction").__file__).resolve().is_relative_to(ROOT / "src")

MODEL = "ref-model"
COLORS = [(10, 20, 30), (40, 50, 60), (70, 80, 90), (100, 110, 120), (130, 140, 150)]


def sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def upload_of(
    colors: list[tuple[int, int, int]],
    *,
    drop: tuple[str, ...] = (),
    **fields: str,
) -> ImagesEditUpload:
    base = {
        "canvas": "none",
        "prompt": "a mug in <image1> style",
        "model": MODEL,
        "size": "32x32",
        "seed": "7",
    }
    base.update(fields)
    for key in drop:
        base.pop(key, None)
    return ImagesEditUpload(
        fields=base,
        images=tuple(("image/png", png(16, 16, color=color)) for color in colors),
        mask=None,
    )


ENDPOINT = ImagesEditEndpointConfig(mask_encoding="none", extension_fields=frozenset({"seed"}))


# Test-only budget: each synthetic reference is 16x16 (256 px), so this admits every case
# below except the ones that lower it on purpose.
TOTAL_PIXELS = 100_000


def limits(count: int = 4, total: int = TOTAL_PIXELS) -> ReferenceGenerationLimits:
    return ReferenceGenerationLimits(max_images=count, max_total_pixels=total)


def flux_core(
    root: Path, pipe: RegularPipeline, count: int | None = 4, total: int = TOTAL_PIXELS
) -> Any:
    """A FLUX backend double whose reference limits are the listener's configured ones."""

    core = flux_backend(root, pipe)
    core.reference_generation = None if count is None else limits(count, total)
    return core


def build(
    upload: ImagesEditUpload,
    *,
    limit: int = 4,
    policy_settings: Any = None,
    total: int = TOTAL_PIXELS,
) -> Any:
    calls, payloads = build_calls(upload, limit=limit, policy_settings=policy_settings, total=total)
    assert len(calls) == 1
    return calls[0], payloads


def build_calls(
    upload: ImagesEditUpload,
    *,
    limit: int = 4,
    policy_settings: Any = None,
    total: int = TOTAL_PIXELS,
) -> Any:
    return build_reference_generation_calls(
        upload,
        model_id=MODEL,
        settings=text_settings() if policy_settings is None else policy_settings,
        config=ENDPOINT,
        max_reference_images=limit,
        max_total_pixels=total,
        max_image_pixels=4096,
        request_id="req-1",
    )


# ---------------------------------------------------------------------------------------
# Request builder: the fail-closed allowlist (ATK-WIRE-UNI-01, NEG-01/02/03, ID-01/03/05,
# PROT-01/03, FAIL-01).
# ---------------------------------------------------------------------------------------


def test_builder_binds_every_image_as_an_ordered_reference_with_no_source() -> None:
    request, payloads = build(upload_of(COLORS[:3]))
    assert [p.descriptor.role for p in payloads] == [ImageRole.REFERENCE] * 3
    assert [p.descriptor.image_id for p in payloads] == [
        "reference-generation-1",
        "reference-generation-2",
        "reference-generation-3",
    ]
    assert [b.position for b in request.references] == [1, 2, 3]
    assert [b.sha256 for b in request.references] == [p.descriptor.sha256 for p in payloads]
    assert request.size == "32x32" and request.seed == 7 and request.n == 1
    # A reference request is never an edit: no SOURCE, mask or preservation fields exist.
    assert not hasattr(request, "source") and not hasattr(request, "native_mask")
    assert request.compatibility_key()[-2] == REFERENCE_GENERATION_CAPABILITY


@pytest.mark.parametrize("value", ["None", "NONE", "source", "", " none", "none ", "none\n", "0"])
def test_builder_requires_exact_canvas_none(value: str) -> None:
    with pytest.raises(ImagesEditInputError) as caught:
        build(upload_of(COLORS[:1], canvas=value))
    assert caught.value.code == "canvas_unsupported"


def test_builder_requires_the_canvas_field_itself() -> None:
    with pytest.raises(ImagesEditInputError, match="canvas_unsupported"):
        build(upload_of(COLORS[:1], drop=("canvas",)))


def test_builder_requires_explicit_size_and_never_takes_reference_geometry() -> None:
    with pytest.raises(ImagesEditInputError) as caught:
        build(upload_of(COLORS[:2], drop=("size",)))
    assert caught.value.code == "size_required"


@pytest.mark.parametrize(
    ("change", "code"),
    [
        ({"strength": "0.5"}, "unsupported_field"),
        ({"quality": "auto"}, "unsupported_field"),
        ({"image": "x"}, "unsupported_field"),
        ({"model": "other"}, "model_mismatch"),
        ({"response_format": "url"}, "response_format_unsupported"),
        ({"stream": "true"}, "stream_unsupported"),
        ({"prompt": "   "}, "prompt_required"),
        ({"prompt": "a\x00b"}, "prompt_required"),
        ({"n": "0"}, "n_invalid"),
        ({"n": "1000000"}, "n_invalid"),
        ({"n": "-1"}, "n_invalid"),
        ({"n": "1.0"}, "n_invalid"),
        ({"n": "٣"}, "n_invalid"),
        ({"n": "1\n"}, "n_invalid"),
        ({"seed": "-1"}, "seed_invalid"),
        ({"seed": "٣"}, "seed_invalid"),
    ],
)
def test_builder_allowlist_refusals(change: dict[str, str], code: str) -> None:
    with pytest.raises(ImagesEditInputError) as caught:
        build(upload_of(COLORS[:1], **change))
    assert caught.value.code == code


def test_builder_refuses_a_mask_and_an_unlisted_seed_field() -> None:
    masked = replace(upload_of(COLORS[:1]), mask=("image/png", png(16, 16, color=255)))
    with pytest.raises(ImagesEditInputError, match="mask_unsupported"):
        build(masked)
    no_seed = ImagesEditEndpointConfig(mask_encoding="none", extension_fields=frozenset())
    with pytest.raises(ImagesEditInputError, match="unsupported_field"):
        build_reference_generation_calls(
            upload_of(COLORS[:1]),
            model_id=MODEL,
            settings=text_settings(),
            config=no_seed,
            max_reference_images=4,
            max_total_pixels=TOTAL_PIXELS,
            max_image_pixels=4096,
            request_id="x",
        )


def test_builder_over_limit_is_refused_never_truncated() -> None:
    assert len(build(upload_of(COLORS[:4]), limit=4)[0].references) == 4
    for count in (5, 0):
        with pytest.raises(ImagesEditInputError) as caught:
            build(upload_of(COLORS[:count]), limit=4)
        assert caught.value.code == "reference_limit_exceeded"


def test_builder_n_within_policy_and_seed_sequence() -> None:
    request, _ = build(upload_of(COLORS[:1], n="2"))
    assert request.n == 2 and request.seed == 7


def test_builder_splits_n_above_max_n_into_consecutive_seed_calls() -> None:
    # Decision 278 (review F-2): n above the per-call max_n is split, never refused; every
    # call binds the same ordered references and the seeds are consecutive.
    calls, payloads = build_calls(upload_of(COLORS[:2], n="9"))
    assert [(call.n, call.seed) for call in calls] == [(2, 7), (2, 9), (2, 11), (2, 13), (1, 15)]
    assert [call.request_id for call in calls] == [f"req-1-{index}" for index in range(5)]
    assert {call.references for call in calls} == {calls[0].references}
    assert len(calls[0].references) == len(payloads) == 2
    wide = text_settings(max_seed=2_000_000, max_n=8)
    calls, _ = build_calls(upload_of(COLORS[:1], n="999999"), policy_settings=wide)
    assert sum(call.n for call in calls) == 999_999
    assert calls[-1].seed + calls[-1].n - 1 == 7 + 999_998
    assert len(build_calls(upload_of(COLORS[:1], n="93"))[0]) == 47  # seeds 7..99 fit
    with pytest.raises(GenerationError) as caught:
        build_calls(upload_of(COLORS[:1], n="94"))  # seed 100 is past max_seed 99
    assert caught.value.code == "inference_setting_out_of_bounds"
    for text in ("1000000", "0", "09", "+9", "9.0"):
        with pytest.raises((GenerationError, ImagesEditInputError)):
            build_calls(upload_of(COLORS[:1], n=text))


def test_builder_refuses_an_oversized_reference_pixel_count() -> None:
    big = ImagesEditUpload(
        fields=upload_of(COLORS[:1]).fields,
        images=(("image/png", png(70, 70, color=(1, 2, 3))),),
        mask=None,
    )
    with pytest.raises(ImagesEditInputError):
        build(big)


def test_edit_builder_never_accepts_a_canvas_field() -> None:
    capabilities = _qwen_capabilities()
    upload = ImagesEditUpload(
        fields={"prompt": "x", "model": capabilities.model_id, "canvas": "none"},
        images=(("image/png", png(16, 16, color=(1, 2, 3))),),
        mask=None,
    )
    with pytest.raises(ImagesEditInputError, match="canvas_unsupported"):
        build_images_edit_request(
            upload,
            capabilities=capabilities,
            config=ImagesEditEndpointConfig(mask_encoding="none", extension_fields=frozenset()),
            max_image_pixels=4096,
        )


def test_reference_digest_binds_the_ordered_references() -> None:
    forward, _ = build(upload_of(COLORS[:3]))
    reverse, _ = build(upload_of(list(reversed(COLORS[:3]))))
    fewer, _ = build(upload_of(COLORS[:2]))
    text = forward.text_request()
    assert type(text) is GenerationRequest and text.digest != forward.digest
    assert len({forward.digest, reverse.digest, fewer.digest}) == 3
    assert forward.compatibility_key() != reverse.compatibility_key()


def test_reference_binding_models_are_strict() -> None:
    request, _ = build(upload_of(COLORS[:2]))
    values = request.model_dump()
    values["references"] = values["references"][::-1]
    with pytest.raises(ValidationError, match="consecutively"):
        ReferenceGenerationRequest.model_validate(values)
    values["references"] = []
    with pytest.raises(ValidationError):
        ReferenceGenerationRequest.model_validate(values)
    with pytest.raises(ValidationError):
        ReferenceBinding.model_validate({**request.references[0].model_dump(), "extra": 1})
    # A text request revalidated with the references field is refused (extra="forbid").
    with pytest.raises(ValidationError):
        GenerationRequest.model_validate(request.model_dump())


def test_text_work_item_and_text_payload_refuse_a_reference_request() -> None:
    request, _ = build(upload_of(COLORS[:1]))
    with pytest.raises(GenerationError, match="invalid_generation_work_item"):
        GenerationWorkItem(request, time.monotonic() + 5)
    with pytest.raises(GenerationError):
        generation_batch_payload((request,), 1)


# ---------------------------------------------------------------------------------------
# Hypothesis: multipart order and field parsing.
# ---------------------------------------------------------------------------------------


class _StubRequest:
    def __init__(self, content_type: str, body: bytes) -> None:
        self.headers = Headers({"content-type": content_type})
        self._body = body

    async def stream(self) -> Any:
        for start in range(0, len(self._body), 997):
            yield self._body[start : start + 997]


def _multipart(
    colors: list[tuple[int, int, int]],
    fields: dict[str, str],
    *,
    name: str = "image[]",
) -> _StubRequest:
    request = httpx.Request(
        "POST",
        "http://test/v1/images/edits",
        data=fields,
        files=[
            (name, (f"r{i}.png", png(16, 16, color=color), "image/png"))
            for i, color in enumerate(colors)
        ],
    )
    return _StubRequest(request.headers["content-type"], request.read())


LIMITS = ImagesEditLimits(max_image_bytes=100_000, max_request_body_bytes=400_000, max_images=6)
colors_strategy = st.lists(
    st.tuples(st.integers(0, 255), st.integers(0, 255), st.integers(0, 255)),
    min_size=1,
    max_size=6,
    unique=True,
)


@hypothesis_settings(
    max_examples=30, deadline=None, suppress_health_check=[HealthCheck.function_scoped_fixture]
)
@given(colors=colors_strategy, plural=st.booleans())
def test_property_multipart_order_reaches_the_bound_request(
    colors: list[tuple[int, int, int]], plural: bool
) -> None:
    fields = {"canvas": "none", "prompt": "p", "model": MODEL, "size": "32x32"}
    upload = asyncio.run(
        read_images_edit_upload(
            _multipart(colors, fields, name="image[]" if plural else "image"), LIMITS
        )
    )
    sent = [sha(png(16, 16, color=color)) for color in colors]
    assert [sha(data) for _, data in upload.images] == sent
    request, payloads = build(upload, limit=6)
    assert [p.descriptor.sha256 for p in payloads] == sent
    assert [b.sha256 for b in request.references] == sent
    assert [b.position for b in request.references] == list(range(1, len(colors) + 1))
    assert {p.descriptor.role for p in payloads} == {ImageRole.REFERENCE}
    if len(colors) > 1:
        reverse, _ = build(
            ImagesEditUpload(upload.fields, tuple(reversed(upload.images)), None), limit=6
        )
        assert reverse.digest != request.digest


@hypothesis_settings(max_examples=60, deadline=None)
@given(
    canvas=st.one_of(st.sampled_from(["none", "None", "none ", ""]), st.text(max_size=6)),
    n=st.one_of(st.sampled_from(["1", "2", "9", "01", "-1", "٣"]), st.text(max_size=3)),
    seed=st.one_of(st.sampled_from(["0", "7", "99", "100"]), st.text(max_size=5)),
)
def test_property_field_parsing_is_an_exact_allowlist(canvas: str, n: str, seed: str) -> None:
    upload = upload_of(COLORS[:1], canvas=canvas, n=n, seed=seed)
    try:
        request, payloads = build(upload)
    except (ImagesEditInputError, GenerationError) as error:
        if canvas != "none":
            assert getattr(error, "code", None) == "canvas_unsupported"
        return
    assert canvas == "none"
    assert n.isascii() and n.isdigit() and request.n == int(n) and 1 <= request.n <= 2
    assert seed.isascii() and seed.isdigit() and request.seed == int(seed) <= 99
    assert len(payloads) == 1 and request.size == "32x32"


# ---------------------------------------------------------------------------------------
# Managed listener over ASGI (FLUX.2 Klein double pipeline).
# ---------------------------------------------------------------------------------------


class FreshChildFlux(Flux2ImageBackend):
    """Labelled double: ``unload`` ends the transient child, so the next load is fresh."""

    __slots__ = ()

    def unload(self) -> None:
        super().unload()
        self._inference_consumed = False


def listener(
    root: Path,
    *,
    enabled: bool = True,
    limit: int = 4,
    total: int = TOTAL_PIXELS,
    block: bool = True,
    extension_fields: tuple[str, ...] = ("seed", "strength"),
    fresh_child_per_load: bool = False,
) -> tuple[Any, Any, RegularPipeline]:
    pipe = RegularPipeline()
    core = flux_core(root, pipe, limit if block and enabled else None, total)
    if fresh_child_per_load:
        # Labelled double of the production transient child: the in-process FLUX core is
        # single-use, so each unload stands for the child exit and the next load for a
        # fresh child (several consecutive calls of one split request).
        core.__class__ = FreshChildFlux
    managed = flux_service(core)
    settings = (
        ReferenceGenerationListenerSettings(
            enabled=enabled, max_reference_images=limit, max_total_pixels=total
        )
        if block
        else None
    )
    app = create_editor_app(
        managed,
        images_edit=SimpleNamespace(
            mask_encoding="openai_alpha", extension_fields=extension_fields
        ),
        images_generations=policy(),
        generation_root=root,
        generation_deployment={},
        flux_global_edit=global_policy(),
        global_configuration={},
        reference_generation=settings,
    )
    return app, managed, pipe


def parts(colors: list[tuple[int, int, int]], name: str = "image[]") -> list[Any]:
    return [
        (name, (f"ref{i}.png", png(16, 16, color=color), "image/png"))
        for i, color in enumerate(colors)
    ]


def form(managed: Any, **change: str | None) -> dict[str, str]:
    data: dict[str, str | None] = {
        "model": managed.capabilities.model_id,
        "prompt": "a mug in this style",
        "canvas": "none",
        "size": "48x32",
        "seed": "7",
    }
    data.update(change)
    return {key: value for key, value in data.items() if value is not None}


async def post(
    app: Any, data: dict[str, str], files: list[Any], path: str = "/v1/images/edits"
) -> httpx.Response:
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as client:
        return await client.post(path, data=data, files=files)


def run_listener(project_tmp: Path, scenario: Any, **kwargs: Any) -> RegularPipeline:
    app, managed, pipe = listener(project_tmp, **kwargs)

    async def main() -> None:
        await scenario(app, managed, pipe)

    try:
        asyncio.run(main())
    finally:
        managed.close(timeout_seconds=30)
    return pipe


def test_listener_reference_generation_order_geometry_seeds_and_receipt(
    project_tmp: Path,
) -> None:
    async def scenario(app: Any, managed: Any, pipe: RegularPipeline) -> None:
        response = await post(app, form(managed, n="2"), parts(COLORS[:3]))
        assert response.status_code == 200, response.text
        body = response.json()
        assert len(body["data"]) == 2
        call = pipe.calls[0]
        # Index-for-index order, no SOURCE: three references, output geometry from ``size``.
        assert [image.getpixel((0, 0)) for image in call["image"]] == COLORS[:3]
        assert (call["width"], call["height"]) == (48, 32)
        assert [item.size for item in call["image"]] == [(16, 16)] * 3
        assert call["prompt"] == ["a mug in this style"] * 2
        assert [generator.seed for generator in call["generator"]] == [7, 8]
        decoded = Image.open(io.BytesIO(base64.b64decode(body["data"][0]["b64_json"])))
        assert decoded.size == (48, 32)
        receipt = body["generation"]
        text = normalize_generation(
            {"prompt": "a mug in this style", "size": "48x32", "seed": 7, "n": 2},
            policy(),
            request_id=receipt["request_id"],
        )
        expected = ReferenceGenerationRequest(
            **text.model_dump(),
            references=reference_bindings(
                build_reference_generation_calls(
                    upload_of(COLORS[:3], size="48x32", n="2", model=managed.capabilities.model_id),
                    model_id=managed.capabilities.model_id,
                    settings=policy(),
                    config=ENDPOINT,
                    max_reference_images=4,
                    max_total_pixels=TOTAL_PIXELS,
                    max_image_pixels=4096,
                    request_id="x",
                )[1]
            ),
        )
        assert receipt["request_sha256"] == expected.digest != text.digest

    run_listener(project_tmp, scenario)


def test_listener_n_greater_than_one_runs_in_one_pipeline_call(project_tmp: Path) -> None:
    async def scenario(app: Any, managed: Any, pipe: RegularPipeline) -> None:
        response = await post(app, form(managed, n="2"), parts(COLORS[:1]))
        assert response.status_code == 200, response.text
        assert len(pipe.calls) == 1 and len(pipe.calls[0]["prompt"]) == 2

    run_listener(project_tmp, scenario)


# Decision 278 (review F-2): n above max_n is split into consecutive-seed calls.
def test_listener_canvas_none_serves_n_9_with_batch_2_in_five_calls(project_tmp: Path) -> None:
    async def scenario(app: Any, managed: Any, pipe: RegularPipeline) -> None:
        response = await post(app, form(managed, n="9"), parts(COLORS[:2]))
        assert response.status_code == 200, response.text
        body = response.json()
        assert len(body["data"]) == 9 and len(body["generation"]["calls"]) == 5
        seeds = [generator.seed for call in pipe.calls for generator in call["generator"]]
        assert seeds == list(range(7, 16))
        assert [len(call["prompt"]) for call in pipe.calls] == [2, 2, 2, 2, 1]
        assert all(len(call["image"]) == 2 for call in pipe.calls)

    run_listener(project_tmp, scenario, fresh_child_per_load=True)


def test_listener_canvas_none_seed_range_past_the_bound_is_refused_before_any_call(
    project_tmp: Path,
) -> None:
    async def scenario(app: Any, managed: Any, pipe: RegularPipeline) -> None:
        response = await post(app, form(managed, n="94"), parts(COLORS[:1]))
        assert response.status_code == 400, response.text
        assert response.json()["error"]["code"] == "inference_setting_out_of_bounds"
        assert not pipe.calls

    run_listener(project_tmp, scenario)


@pytest.mark.parametrize(
    ("change", "count", "status", "code"),
    [
        ({"size": None}, 2, 400, "size_required"),
        ({"canvas": "None"}, 1, 400, "canvas_unsupported"),
        ({"canvas": "source"}, 1, 400, "canvas_unsupported"),
        ({"canvas": ""}, 1, 400, "canvas_unsupported"),
        ({"strength": "0.5"}, 1, 400, "unsupported_field"),
        ({"model": "unknown-model"}, 1, 400, "model_mismatch"),
        ({"n": "0"}, 1, 400, "n_invalid"),
        ({"n": "94"}, 1, 400, "inference_setting_out_of_bounds"),
        ({"prompt": "x" * 100}, 1, 400, None),
        ({}, 5, 400, "reference_limit_exceeded"),
    ],
)
def test_listener_refuses_before_any_pipeline_work(
    project_tmp: Path, change: dict[str, str | None], count: int, status: int, code: str | None
) -> None:
    async def scenario(app: Any, managed: Any, pipe: RegularPipeline) -> None:
        response = await post(app, form(managed, **change), parts(COLORS[:count]))
        assert response.status_code == status, response.text
        if code is not None:
            assert response.json()["error"]["code"] == code
        assert response.json()["error"]["code"] != ""
        assert pipe.calls == []

    run_listener(project_tmp, scenario)


def test_listener_refuses_a_mask_zero_images_and_mixed_field_names(project_tmp: Path) -> None:
    async def scenario(app: Any, managed: Any, pipe: RegularPipeline) -> None:
        mask = ("mask", ("mask.png", png(16, 16, color=255), "image/png"))
        masked = await post(app, form(managed), [*parts(COLORS[:1]), mask])
        assert masked.status_code == 400
        assert masked.json()["error"]["code"] == "mask_unsupported"
        empty = await post(app, form(managed), [])
        assert empty.status_code == 400
        mixed = await post(
            app, form(managed), [*parts(COLORS[:1], "image"), *parts(COLORS[1:2], "image[]")]
        )
        assert mixed.status_code == 400
        assert mixed.json()["error"]["code"] == "invalid_image_part"
        assert pipe.calls == []

    run_listener(project_tmp, scenario)


def test_listener_refuses_unsafe_filenames_and_truncated_streams(project_tmp: Path) -> None:
    async def scenario(app: Any, managed: Any, pipe: RegularPipeline) -> None:
        # python-multipart reduces a Windows path to its basename before the allowlist.
        windows = [
            ("image[]", ("C:\\images\\photo.png", png(16, 16, color=(1, 2, 3)), "image/png"))
        ]
        accepted = await post(app, form(managed), windows)
        assert accepted.status_code == 200, accepted.text
        traversal = [("image[]", ("../evil.png", png(16, 16, color=(1, 2, 3)), "image/png"))]
        refused = await post(app, form(managed), traversal)
        assert refused.status_code == 400
        assert refused.json()["error"]["code"] == "invalid_image_part"
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://test"
        ) as client:
            request = httpx.Request(
                "POST", "http://test/v1/images/edits", data=form(managed), files=parts(COLORS[:2])
            )
            body = request.read()
            truncated = await client.post(
                "/v1/images/edits",
                content=body[: len(body) // 2],
                headers={"content-type": request.headers["content-type"]},
            )
            assert truncated.status_code == 400
            assert truncated.json()["error"]["code"] == "invalid_multipart"
        assert len(pipe.calls) == 1  # only the accepted Windows-path request ran

    run_listener(project_tmp, scenario)


def test_listener_pixel_budget_is_enforced_at_admission(project_tmp: Path) -> None:
    async def scenario(app: Any, managed: Any, pipe: RegularPipeline) -> None:
        big = [("image[]", ("big.png", png(70, 70, color=(1, 2, 3)), "image/png"))]
        response = await post(app, form(managed), big)
        assert response.status_code == 400
        assert pipe.calls == []

    run_listener(project_tmp, scenario)


@pytest.mark.parametrize("kind", ["disabled_flag", "no_block"])
def test_listener_disabled_capability_is_refused_and_edit_is_unchanged(
    project_tmp: Path, kind: str
) -> None:
    async def scenario(app: Any, managed: Any, pipe: RegularPipeline) -> None:
        refused = await post(app, form(managed), parts(COLORS[:1]))
        assert refused.status_code == 503
        assert refused.json()["error"]["code"] == "reference_generation_disabled"
        assert pipe.calls == []
        # The same listener still serves an ordinary edit: image 1 is the SOURCE, size 16x16.
        edit = await post(
            app,
            {"model": managed.capabilities.model_id, "prompt": "change lighting"},
            parts([(1, 2, 3)]),
        )
        assert edit.status_code == 200, edit.text
        assert pipe.calls[0]["image"][0].size == (16, 16)
        assert (pipe.calls[0]["width"], pipe.calls[0]["height"]) == (16, 16)
        info = (
            await httpx.AsyncClient(
                transport=httpx.ASGITransport(app=app), base_url="http://test"
            ).get("/v1/service-info")
        ).json()
        if kind == "no_block":
            assert "reference_generation" not in info
        else:
            assert info["reference_generation"]["enabled"] is False
            assert info["reference_generation"]["declared_extension"] == {"canvas": CANVAS_NONE}

    run_listener(project_tmp, scenario, enabled=kind != "disabled_flag", block=kind != "no_block")


def test_listener_advertises_the_configured_limit_only_when_enabled(project_tmp: Path) -> None:
    async def scenario(app: Any, managed: Any, pipe: RegularPipeline) -> None:
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://test"
        ) as client:
            info = (await client.get("/v1/service-info")).json()["reference_generation"]
        assert info["enabled"] is True and info["max_reference_images"] == 2
        assert info["path"] == "/v1/images/edits" and info["capability"] == "reference_generation"
        three = await post(app, form(managed), parts(COLORS[:3]))
        assert three.status_code == 400
        assert three.json()["error"]["code"] == "reference_limit_exceeded"
        assert pipe.calls == []

    run_listener(project_tmp, scenario, limit=2)


def test_listener_requires_the_seed_extension_and_a_generation_policy(project_tmp: Path) -> None:
    with pytest.raises(ValueError, match="bound managed generation listener"):
        listener(project_tmp, extension_fields=("strength",))


def test_weellm_listener_backend_sets_are_one_shared_definition() -> None:
    """The listener derives its managed backend ids from the configuration backend names."""

    from image_correction.config import WEELLM_EDITOR_BACKENDS
    from image_correction.editor_service import (
        _SETTINGS_BACKENDS,
        _WEELLM_SERVICE_BACKENDS,
        _WEELLM_SETTINGS_BACKENDS,
    )

    assert _WEELLM_SETTINGS_BACKENDS is WEELLM_EDITOR_BACKENDS
    assert {_SETTINGS_BACKENDS[name] for name in WEELLM_EDITOR_BACKENDS} == _WEELLM_SERVICE_BACKENDS


# ---------------------------------------------------------------------------------------
# Managed listener over ASGI (Qwen-Image-2.1 scheduling double): the second backend that
# configuration validation allows must start and serve ``canvas=none`` (a1 review P1).
# ---------------------------------------------------------------------------------------


def qwen_listener(
    root: Path, *, enabled: bool = True, limit: int = 10
) -> tuple[Any, Any, ReferenceBackendDouble]:
    service, doubles, _ = reference_service(workers=1)
    app = create_editor_app(
        service,
        images_edit=SimpleNamespace(mask_encoding="none", extension_fields=("seed",)),
        images_generations=text_settings(),
        generation_root=root,
        generation_deployment={},
        reference_generation=ReferenceGenerationListenerSettings(
            enabled=enabled, max_reference_images=limit, max_total_pixels=TOTAL_PIXELS
        ),
    )
    return app, service, doubles[0]


def test_qwen_listener_starts_and_serves_canvas_none(project_tmp: Path) -> None:
    app, managed, double = qwen_listener(project_tmp)

    async def main() -> None:
        assert managed.capabilities.backend_id == "qwen_image_2_1"
        response = await post(app, form(managed, n="2", size="32x32"), parts(COLORS[:5]))
        assert response.status_code == 200, response.text
        assert len(response.json()["data"]) == 2
        # Five ordered references fit the Qwen limit and run as one request.
        assert double.record["reference_batches"][0][0][1] == 5
        too_many = await post(app, form(managed, size="32x32"), parts(COLORS * 3))
        assert too_many.status_code == 400
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://test"
        ) as client:
            info = (await client.get("/v1/service-info")).json()["reference_generation"]
        assert info["enabled"] is True and info["max_reference_images"] == 10

    try:
        asyncio.run(main())
    finally:
        managed.close(timeout_seconds=30)


def test_qwen_listener_disabled_block_refuses_the_canvas(project_tmp: Path) -> None:
    app, managed, double = qwen_listener(project_tmp, enabled=False)

    async def main() -> None:
        response = await post(app, form(managed, size="32x32"), parts(COLORS[:1]))
        assert response.status_code == 503
        assert response.json()["error"]["code"] == "reference_generation_disabled"
        assert "reference_batches" not in double.record

    try:
        asyncio.run(main())
    finally:
        managed.close(timeout_seconds=30)


def served_info(app: Any) -> dict[str, Any]:
    async def read() -> dict[str, Any]:
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://test"
        ) as client:
            return dict((await client.get("/v1/service-info")).json())

    return asyncio.run(read())


def test_service_info_projection_types_both_listeners_keys(project_tmp: Path) -> None:
    """The closed qualifier projection accepts the committed shapes (a1 review F1).

    FLUX carries ``reference_generation`` and ``global_edit``; Qwen carries
    ``reference_generation``. Before the typed projection the closed key set refused both
    documents, so no qualification could read a listener that declared the capability.
    """

    from image_correction.images_edit_qualification import project_service_info

    app, managed, _ = listener(project_tmp)
    try:
        flux_info = served_info(app)
    finally:
        managed.close(timeout_seconds=30)
    assert {"reference_generation", "global_edit"} <= set(flux_info)
    flux = project_service_info(flux_info)
    assert flux["reference_generation"] == {
        **flux_info["reference_generation"],
        "declared_extension": {"canvas": "none"},
    }
    assert flux["reference_generation"]["max_reference_images"] == 4
    assert flux["reference_generation"]["max_total_pixels"] == TOTAL_PIXELS
    assert flux["global_edit"] == flux_info["global_edit"]
    qwen_app, qwen_managed, _ = qwen_listener(project_tmp / "q")
    try:
        qwen_info = served_info(qwen_app)
    finally:
        qwen_managed.close(timeout_seconds=30)
    qwen = project_service_info(qwen_info)
    assert qwen["reference_generation"]["max_reference_images"] == 10
    assert "global_edit" not in qwen


def test_service_info_projection_refuses_malformed_reference_generation_and_global_edit(
    project_tmp: Path,
) -> None:
    from image_correction.images_edit_qualification import (
        ServiceInfoRefusedError,
        project_service_info,
    )

    app, managed, _ = listener(project_tmp)
    try:
        info = served_info(app)
    finally:
        managed.close(timeout_seconds=30)
    good = info["reference_generation"]
    bad_blocks: list[Any] = [
        None,
        "enabled",
        {key: value for key, value in good.items() if key != "max_total_pixels"},
        {key: value for key, value in good.items() if key != "generation_mode"},
        {**good, "extra": 1},
        {**good, "capability": "global_edit"},
        {**good, "path": "/v1/images/generations"},
        {**good, "enabled": 1},
        {**good, "max_reference_images": 0},
        {**good, "max_reference_images": REFERENCE_WIRE_MAX_IMAGES + 1},
        {**good, "max_reference_images": True},
        {**good, "max_total_pixels": 0},
        {**good, "max_total_pixels": REFERENCE_TOTAL_PIXELS_LIMIT + 1},
        {**good, "max_total_pixels": 1.5},
        {**good, "declared_extension": {"canvas": "source"}},
        {**good, "declared_extension": {"canvas": "none", "extra": "x"}},
        {**good, "generation_mode": "anything"},
    ]
    for block in bad_blocks:
        with pytest.raises(ServiceInfoRefusedError):
            project_service_info({**info, "reference_generation": block})
    # A qualified listener serves its global capability document in this key.
    capability = info["capabilities"]
    served = project_service_info({**info, "global_edit": capability})
    assert served["global_edit"] == capability
    for global_edit in ("on", 7, {"backend_id": "x"}, {**capability, "extra": 1}):
        with pytest.raises(ServiceInfoRefusedError):
            project_service_info({**info, "global_edit": global_edit})
    # An absent block is still valid (a listener without the capability).
    plain = {key: value for key, value in info.items() if key != "reference_generation"}
    assert "reference_generation" not in project_service_info(plain)


@pytest.mark.parametrize("omitted", ["seed", "size", "prompt"])
def test_qualified_listener_refuses_a_field_its_evidence_does_not_cover(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch, omitted: str
) -> None:
    """The evidence ``supported_fields`` list gates a ``canvas=none`` form (a1 review F3).

    The evidence omits one field the form sends. The refusal is the fixed
    ``runtime_field_unsupported`` code naming that field, and no backend work starts. The
    positive control (a fully covering evidence) is served, so the test would fail if the
    gate were removed or if the omitted field were silently ignored.
    """

    import image_correction.images_edit_served_evidence as served

    runtime = {"cpu_metadata_double": "pinned"}
    monkeypatch.setattr(served, "served_runtime_identity", lambda: runtime.copy())

    def app_for(supported: frozenset[str], root: Path) -> tuple[Any, Any, ReferenceBackendDouble]:
        root.mkdir(parents=True, exist_ok=True)
        service, doubles, _ = reference_service(workers=1)
        policy = bind_report(
            root,
            text_settings(),
            service.generation_identity(),
            {"test": "double", "runtime": runtime},
            supported=supported,
        )
        app = create_editor_app(
            service,
            images_edit=SimpleNamespace(mask_encoding="none", extension_fields=("seed",)),
            images_generations=policy,
            generation_root=root,
            generation_deployment={"test": "double"},
            reference_generation=ReferenceGenerationListenerSettings(
                enabled=True, max_reference_images=4, max_total_pixels=TOTAL_PIXELS
            ),
        )
        return app, service, doubles[0]

    async def scenario(supported: frozenset[str], root: Path, expect: int) -> Any:
        app, service, double = app_for(supported, root)
        try:
            response = await post(app, form(service, size="32x32"), parts(COLORS[:2]))
            assert response.status_code == expect, response.text
            batches = double.record.get("reference_batches", [])
            return response, batches
        finally:
            service.close(timeout_seconds=30)

    covered, ok_batches = asyncio.run(scenario(WIRE_FIELDS, project_tmp / "ok", 200))
    assert covered.status_code == 200 and len(ok_batches) == 1
    refused, batches = asyncio.run(scenario(WIRE_FIELDS - {omitted}, project_tmp / "cut", 400))
    assert refused.json()["error"]["code"] == "runtime_field_unsupported"
    assert refused.json()["error"]["param"] == omitted
    assert batches == []


# ---------------------------------------------------------------------------------------
# Service scheduling: references never share a batch (ATK-WIRE-ID-02, CON-01).
# ---------------------------------------------------------------------------------------


class ReferenceBackendDouble(RecordingBackend):
    """Labelled scheduling double: records each reference batch, no model."""

    def __init__(self, service: Any, record: dict[str, Any]) -> None:
        super().__init__(service.capabilities.backend_id, record)
        self.identity = service.generation_identity()
        self.hold = threading.Event()
        self.hold.set()

    def validate_reference_generation(self, request: Any) -> None:
        return None

    def reference_generate_batch(self, items: Any) -> Any:
        self.hold.wait(5)
        with self.record["lock"]:
            self.record.setdefault("reference_batches", []).append(
                tuple((item.request.request_id, len(item.references)) for item in items)
            )
        return tuple(generated(item.request, self.identity) for item in items)


def reference_service(workers: int = 2) -> tuple[Any, list[ReferenceBackendDouble], dict[str, Any]]:
    record = _record()
    base = _service(record, _qwen_capabilities(), references=2)
    doubles = [ReferenceBackendDouble(base, record) for _ in range(workers)]
    base.close()

    def factory(slot: int) -> EditorBackendRegistry:
        registry = EditorBackendRegistry()
        registry.register(doubles[slot])
        return registry

    service = EditorManagedService(
        replace(base.config, worker_count=workers),
        base.capabilities,
        factory,
    )
    service.generation_settings = text_settings()
    service.reference_generation_settings = ReferenceGenerationListenerSettings(
        enabled=True, max_reference_images=4, max_total_pixels=TOTAL_PIXELS
    )
    return service, doubles, record


def test_concurrent_reference_requests_never_share_a_batch() -> None:
    service, doubles, record = reference_service()
    for double in doubles:
        double.hold.clear()
    results: list[Any] = []

    def run(index: int) -> None:
        request, payloads = build(upload_of(COLORS[:2]))
        request = request.model_copy(update={"request_id": f"req-{index}"})
        results.append(service.reference_generate(request, payloads))

    threads = [threading.Thread(target=run, args=(i,)) for i in range(2)]
    try:
        for thread in threads:
            thread.start()
        deadline = time.monotonic() + 5
        while service.snapshot().queue_depth + service.snapshot().active_batches < 2:
            assert time.monotonic() < deadline
            time.sleep(0.01)
        for double in doubles:
            double.hold.set()
        for thread in threads:
            thread.join(10)
        batches = record["reference_batches"]
        # Identical references and parameters still run as two single-request batches.
        assert sorted(len(batch) for batch in batches) == [1, 1]
        assert len(results) == 2
    finally:
        for double in doubles:
            double.hold.set()
        service.close()


def test_reference_capacity_is_bounded_by_the_worker_count_and_released() -> None:
    service, doubles, _ = reference_service(workers=1)
    doubles[0].hold.clear()
    request, payloads = build(upload_of(COLORS[:1]))
    first = threading.Thread(target=lambda: service.reference_generate(request, payloads))
    try:
        first.start()
        deadline = time.monotonic() + 5
        while service.snapshot().queue_depth + service.snapshot().active_batches < 1:
            assert time.monotonic() < deadline
            time.sleep(0.01)
        other = request.model_copy(update={"request_id": "req-2"})
        with pytest.raises(ServiceBusyError):
            service.reference_generate(other, payloads)
        doubles[0].hold.set()
        first.join(10)
        assert service.reference_generate(other, payloads).request_id == "req-2"
    finally:
        doubles[0].hold.set()
        service.close()


def test_service_refuses_mismatched_bytes_disabled_and_over_limit() -> None:
    service, _, _ = reference_service(workers=1)
    request, payloads = build(upload_of(COLORS[:2]))
    try:
        with pytest.raises(GenerationError, match="generation_binding_mismatch"):
            service.reference_generate(request, tuple(reversed(payloads)))
        with pytest.raises(GenerationError, match="generation_binding_mismatch"):
            service.reference_generate(request, payloads[:1])
        service.reference_generation_settings = ReferenceGenerationListenerSettings(
            enabled=True, max_reference_images=1, max_total_pixels=TOTAL_PIXELS
        )
        with pytest.raises(GenerationError, match="reference_limit_exceeded"):
            service.reference_generate(request, payloads)
        service.reference_generation_settings = ReferenceGenerationListenerSettings(
            enabled=True, max_reference_images=4, max_total_pixels=511
        )
        # Two 16x16 references are 512 px: one pixel over the configured total budget.
        with pytest.raises(GenerationError, match="reference_pixel_budget_exceeded"):
            service.reference_generate(request, payloads)
        service.reference_generation_settings = ReferenceGenerationListenerSettings(
            enabled=False, max_reference_images=4, max_total_pixels=TOTAL_PIXELS
        )
        with pytest.raises(GenerationError, match="reference_generation_disabled"):
            service.reference_generate(request, payloads)
        service.reference_generation_settings = None
        with pytest.raises(GenerationError, match="reference_generation_disabled"):
            service.reference_generate(request, payloads)
    finally:
        service.close()


# ---------------------------------------------------------------------------------------
# Backends: FLUX.2 Klein and Qwen-Image-2.1 (pipeline-call doubles).
# ---------------------------------------------------------------------------------------


def item_for(
    colors: list[tuple[int, int, int]], *, flux: bool = False, **fields: str
) -> ReferenceGenerationWorkItem:
    request, payloads = build(
        upload_of(colors, **fields), limit=10, policy_settings=policy() if flux else None
    )
    return ReferenceGenerationWorkItem(request, payloads, time.monotonic() + 30)


def test_flux_backend_passes_the_ordered_list_with_explicit_geometry_in_one_call(
    project_tmp: Path,
) -> None:
    pipe = RegularPipeline()
    core = flux_core(project_tmp, pipe, 4)
    item = item_for(COLORS[:3], flux=True, size="48x32", n="2")
    try:
        (result,) = core.reference_generate_batch((item,))
        (call,) = pipe.calls
        assert [image.getpixel((0, 0)) for image in call["image"]] == COLORS[:3]
        assert (call["width"], call["height"]) == (48, 32)
        assert call["prompt"] == [item.request.prompt] * 2
        assert [generator.seed for generator in call["generator"]] == [7, 8]
        assert len(result.images) == 2 and result.size == "48x32"
        result.validate_for(item.request, identity=core.generation_identity(), max_bytes=1_000_000)
        # Single-use child: the second request of one backend instance is refused.
        with pytest.raises(Exception, match="single-use"):
            core.reference_generate_batch((item,))
    finally:
        core.unload()
    assert not core.loaded and pipe.transformer.handle.removed


def test_flux_backend_refuses_mixed_batches_and_over_cap_without_loading(
    project_tmp: Path,
) -> None:
    pipe = RegularPipeline()
    core = flux_core(project_tmp, pipe, 2)
    first, second = item_for(COLORS[:2], flux=True), item_for(COLORS[2:4], flux=True)
    with pytest.raises(GenerationError, match="incompatible_batch"):
        core.reference_generate_batch((first, second))
    with pytest.raises(GenerationError, match="incompatible_batch"):
        core.reference_generate_batch(())
    with pytest.raises(GenerationError, match="incompatible_batch"):
        core.reference_generate_batch(
            (
                GenerationWorkItem(
                    normalize_generation({"prompt": "x"}, policy()), time.monotonic() + 5
                ),
            )  # type: ignore[arg-type]
        )
    with pytest.raises(GenerationError, match="reference_limit_exceeded"):
        core.reference_generate_batch((item_for(COLORS[:3], flux=True),))
    assert pipe.calls == [] and not core.loaded


def test_flux_backend_without_configured_limits_is_disabled(project_tmp: Path) -> None:
    pipe = RegularPipeline()
    core = flux_core(project_tmp, pipe, None)
    with pytest.raises(GenerationError, match="reference_generation_disabled"):
        core.reference_generate_batch((item_for(COLORS[:1], flux=True),))
    assert pipe.calls == [] and not core.loaded


def test_flux_backend_refuses_an_expired_deadline_and_a_pixel_overrun(project_tmp: Path) -> None:
    pipe = RegularPipeline()
    core = flux_core(project_tmp, pipe, 4)
    expired = replace(item_for(COLORS[:1], flux=True), deadline_monotonic=time.monotonic() - 1)
    with pytest.raises(GenerationError, match="deadline_exceeded"):
        core.reference_generate_batch((expired,))
    core.config = replace(core.config, source_max_pixels=1024)
    large_request, large_payloads = build(
        ImagesEditUpload(
            fields={**upload_of(COLORS[:1]).fields},
            images=(("image/png", png(64, 64, color=COLORS[0])),),
            mask=None,
        ),
        limit=4,
        policy_settings=policy(),
    )
    large = ReferenceGenerationWorkItem(large_request, large_payloads, time.monotonic() + 30)
    with pytest.raises(GenerationError, match="reference_pixel_budget_exceeded"):
        core.reference_generate_batch((large,))
    assert pipe.calls == []


class QwenPipelineDouble:
    """Labelled double of the pinned Qwen call: records the exact keyword arguments."""

    def __init__(self) -> None:
        self.calls: list[dict[str, Any]] = []

    def __call__(self, *, negative_prompt: Any, **kwargs: Any) -> Any:
        self.calls.append({"negative_prompt": negative_prompt, **kwargs})
        return SimpleNamespace(
            images=[
                Image.new("RGBA", (kwargs["width"], kwargs["height"]), (1, 2, 3, 0))
                for _ in kwargs["prompt"]
            ]
        )


def qwen_backend(
    root: Path, count: int | None = None, total: int = TOTAL_PIXELS, **changes: Any
) -> tuple[Qwen21ReferenceEditBackend, Any]:
    config = qwen_config(
        root, generation_settings_json=text_settings().model_dump_json(), **changes
    )
    backend = Qwen21ReferenceEditBackend(
        config,
        tokenizer_loader=_tokenizer_loader,
        reference_generation=None if count is None else limits(count, total),
    )
    pipe = QwenPipelineDouble()
    backend._pipeline = pipe
    backend._torch = fake_torch()
    return backend, pipe


def test_qwen_backend_passes_ten_ordered_references_with_explicit_geometry(
    project_tmp: Path,
) -> None:
    backend, pipe = qwen_backend(project_tmp, 10)
    colors = [(i * 20, i, 3) for i in range(10)]
    item = item_for(colors, size="64x32", n="2")
    try:
        (result,) = backend.reference_generate_batch((item,))
        (call,) = pipe.calls
        assert [image.getpixel((0, 0)) for image in call["image"]] == colors
        assert (call["width"], call["height"]) == (64, 32)
        assert call["prompt"] == [item.request.prompt] * 2
        assert [generator.seed for generator in call["generator"]] == [7, 8]
        assert call["output_resolution"] == backend.config.condition_resolution
        assert len(result.images) == 2
        # With no canvas all ten are references; the edit constant counts the SOURCE.
        assert QWEN21_MAX_CONDITION_IMAGES == QWEN21_MAX_REFERENCE_IMAGES + 1 == 10
        with pytest.raises(GenerationError, match="lifecycle_reuse"):
            backend.reference_generate_batch((item,))
    finally:
        backend.unload()


def test_qwen_backend_refuses_mixed_over_cap_disabled_and_size_policy(project_tmp: Path) -> None:
    backend, pipe = qwen_backend(project_tmp, 3)
    with pytest.raises(GenerationError, match="incompatible_batch"):
        backend.reference_generate_batch((item_for(COLORS[:1]), item_for(COLORS[1:2])))
    with pytest.raises(GenerationError, match="reference_limit_exceeded"):
        backend.reference_generate_batch((item_for(COLORS[:4]),))
    off, off_pipe = qwen_backend(project_tmp / "off")
    with pytest.raises(GenerationError, match="reference_generation_disabled"):
        off.reference_generate_batch((item_for(COLORS[:1]),))
    sized, sized_pipe = qwen_backend(project_tmp / "sized", 3, condition_size_policy="match_output")
    with pytest.raises(GenerationError, match="unsupported_runtime"):
        sized.reference_generate_batch((item_for(COLORS[:1]),))
    assert pipe.calls == off_pipe.calls == sized_pipe.calls == []


@pytest.mark.parametrize(
    ("count", "total"),
    [
        (0, 1),
        (REFERENCE_WIRE_MAX_IMAGES + 1, 1),
        (True, 1),
        (1.0, 1),
        (1, 0),
        (1, REFERENCE_TOTAL_PIXELS_LIMIT + 1),
        (1, True),
    ],
)
def test_limits_object_refuses_values_outside_the_protocol_bounds(count: Any, total: Any) -> None:
    with pytest.raises(ValueError, match="limits are invalid"):
        ReferenceGenerationLimits(max_images=count, max_total_pixels=total)
    # Both bounds themselves are valid, and the private launch wire round-trips exactly.
    top = ReferenceGenerationLimits(REFERENCE_WIRE_MAX_IMAGES, REFERENCE_TOTAL_PIXELS_LIMIT)
    assert ReferenceGenerationLimits.from_wire(top.to_wire()) == top


@pytest.mark.parametrize(
    "wire",
    [
        None,
        [],
        {"max_images": 4},
        {"max_images": 4, "max_total_pixels": 9, "extra": 1},
        {"max_images": "4", "max_total_pixels": 9},
    ],
)
def test_limits_launch_wire_is_an_exact_allowlist(wire: Any) -> None:
    with pytest.raises(ValueError, match="limits are invalid"):
        ReferenceGenerationLimits.from_wire(wire)


def test_flux_limit_is_configured_not_a_source_constant(project_tmp: Path) -> None:
    """Decision 229: the committed 4 is a profile value; a larger value is accepted.

    BFL documents four references for Klein; Diffusers ``pipeline_flux2_klein.py`` has no count
    cap (only the per-image 1024x1024 area cap), so six ordered references run in one call
    when the operator configures six.
    """

    pipe = RegularPipeline()
    core = flux_core(project_tmp, pipe, 6)
    item = item_for([*COLORS, (1, 2, 3)], flux=True)
    try:
        core.reference_generate_batch((item,))
        assert len(pipe.calls[0]["image"]) == 6
    finally:
        core.unload()
    tight = flux_core(project_tmp / "tight", RegularPipeline(), 4)
    with pytest.raises(GenerationError, match="reference_limit_exceeded"):
        tight.reference_generate_batch((item,))


def test_total_pixel_budget_is_enforced_by_both_backends_before_any_work(
    project_tmp: Path,
) -> None:
    pipe = RegularPipeline()
    flux = flux_core(project_tmp, pipe, 4, total=511)
    with pytest.raises(GenerationError, match="reference_pixel_budget_exceeded"):
        flux.reference_generate_batch((item_for(COLORS[:2], flux=True),))
    assert pipe.calls == [] and not flux.loaded
    exact = flux_core(project_tmp / "exact", RegularPipeline(), 4, total=512)
    exact.validate_reference_generation(item_for(COLORS[:2], flux=True).request)
    qwen, qwen_pipe = qwen_backend(project_tmp / "q", 4, total=511)
    with pytest.raises(GenerationError, match="reference_pixel_budget_exceeded"):
        qwen.reference_generate_batch((item_for(COLORS[:2]),))
    assert qwen_pipe.calls == []


def test_builder_enforces_the_total_pixel_budget_and_counts_every_reference() -> None:
    assert len(build(upload_of(COLORS[:2]), total=512)[0].references) == 2
    for total in (511, 256):
        with pytest.raises(ImagesEditInputError) as caught:
            build(upload_of(COLORS[:2]), total=total)
        assert caught.value.code == "reference_pixel_budget_exceeded"


def test_wire_bound_is_the_qwen_artifact_ceiling(project_tmp: Path) -> None:
    """The one cap above the configured count is the Qwen artifact ceiling (ten, no SOURCE)."""

    assert REFERENCE_WIRE_MAX_IMAGES == QWEN21_MAX_CONDITION_IMAGES == 10
    backend, pipe = qwen_backend(project_tmp, REFERENCE_WIRE_MAX_IMAGES)
    colors = [(i * 20, i, 3) for i in range(REFERENCE_WIRE_MAX_IMAGES)]
    backend.validate_reference_generation(item_for(colors).request)
    with pytest.raises(ValidationError):
        ReferenceGenerationRequest.model_validate(
            {
                **item_for(colors).request.model_dump(),
                "references": [
                    {**item_for(colors).request.references[0].model_dump(), "position": index}
                    for index in range(1, REFERENCE_WIRE_MAX_IMAGES + 2)
                ],
            }
        )
    assert pipe.calls == []


def test_reference_literals_are_classified_named_constants() -> None:
    """``32_768`` is the wire descriptor side bound, not a deployment choice (audit row)."""

    assert REFERENCE_MAX_SIDE == 32_768
    assert REFERENCE_IMAGE_PIXELS_LIMIT == 67_108_864 == 8192 * 8192
    assert REFERENCE_TOTAL_PIXELS_LIMIT == REFERENCE_WIRE_MAX_IMAGES * REFERENCE_IMAGE_PIXELS_LIMIT
    # A binding refuses a side above the bound and accepts exactly the bound.
    values = {
        "position": 1,
        "sha256": "0" * 64,
        "media_type": "image/png",
        "width": REFERENCE_MAX_SIDE,
        "height": 1,
        "byte_count": 1,
    }
    assert ReferenceBinding.model_validate(values).width == REFERENCE_MAX_SIDE
    with pytest.raises(ValidationError):
        ReferenceBinding.model_validate({**values, "width": REFERENCE_MAX_SIDE + 1})


def test_edit_base_digests_ignore_the_reference_generation_limits(project_tmp: Path) -> None:
    from image_correction.qwen21_qualification import _base_config_sha256

    config = qwen_config(project_tmp)
    process = process_config(config)
    digests = {
        _base_config_sha256(config, replace(process, reference_generation=value))
        for value in (None, limits(4), limits(10, 5), limits(1, 1))
    }
    assert len(digests) == 1


# ---------------------------------------------------------------------------------------
# Private worker wire and the transient compute child.
# ---------------------------------------------------------------------------------------


def test_worker_wire_round_trip_and_tampering() -> None:
    item = item_for(COLORS[:3])
    wire = reference_batch_payload((item,), 5)
    parsed = parse_reference_requests(
        wire, 5, max_image_bytes=100_000, max_request_body_bytes=400_000
    )
    assert parsed[0][0] == item.request
    assert [p.data for p in parsed[0][1]] == [p.data for p in item.references]
    with pytest.raises(RuntimeError):
        parse_reference_requests(wire, 6, max_image_bytes=100_000, max_request_body_bytes=400_000)

    def tampered(mutate: Any) -> None:
        copy = json.loads(json.dumps(wire))
        mutate(copy["requests"][0])
        with pytest.raises(GenerationError, match="invalid_generation_batch"):
            parse_reference_requests(
                copy, 5, max_image_bytes=100_000, max_request_body_bytes=400_000
            )

    tampered(lambda row: row["images"].reverse())
    tampered(lambda row: row["images"].pop())
    tampered(lambda row: row["images"].append(row["images"][0]))
    tampered(lambda row: row.__setitem__("extra", 1))
    tampered(lambda row: row["request"].__setitem__("references", []))
    tampered(lambda row: row["images"].__setitem__(0, "!!!"))
    with pytest.raises(GenerationError, match="invalid_generation_batch"):
        parse_reference_requests(wire, 5, max_image_bytes=10, max_request_body_bytes=400_000)
    with pytest.raises(GenerationError, match="invalid_generation_batch"):
        parse_reference_requests(wire, 5, max_image_bytes=100_000, max_request_body_bytes=10)
    duplicate = {**wire, "requests": wire["requests"] * 2}
    with pytest.raises(GenerationError, match="invalid_generation_batch"):
        parse_reference_requests(
            duplicate, 5, max_image_bytes=100_000, max_request_body_bytes=400_000
        )
    with pytest.raises(GenerationError, match="invalid_generation_batch"):
        reference_batch_payload((item, item), 5)


def test_worker_child_generates_from_references_and_the_adapter_binds_the_result(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import image_correction.flux2_image_backend as module
    from image_correction.editor_worker import _run_reference_generation
    from image_correction.editor_worker_protocol import read_frame

    pipe = RegularPipeline()
    core = flux_backend(project_tmp, pipe)
    config = replace(process_config(core.config), reference_generation=limits(4))
    torch = fake_torch_with_threads()
    monkeypatch.setitem(sys.modules, "torch", torch)
    monkeypatch.setattr(module, "_load_pinned_weellm_pipeline", lambda cfg, **kw: (pipe, torch))
    item = item_for(COLORS[:3], flux=True, size="32x32")
    wire = io.BytesIO()
    assert (
        _run_reference_generation(
            config, reference_batch_payload((item,), 1), 1, wire, config.max_frame_bytes
        )
        == 0
    )
    wire.seek(0)
    assert read_frame(wire, config.max_frame_bytes)["kind"] == "ready"
    frame = read_frame(wire, config.max_frame_bytes)
    while frame["kind"] == "progress":
        frame = read_frame(wire, config.max_frame_bytes)
    assert frame["kind"] == "result"
    assert [i.getpixel((0, 0)) for i in pipe.calls[0]["image"]] == COLORS[:3]
    adapter = EditorProcessAdapter(config)
    adapter._generation = 1
    try:
        decoded = adapter._decode_generation_result(frame, (item.request,))
        assert decoded[0].identity == core.generation_identity()
        assert decoded[0].request_sha256 == item.request.digest
        # A mixed batch is refused when the result is decoded.
        with pytest.raises(GenerationError):
            adapter._decode_generation_result(
                frame, (item.request, item_for(COLORS[3:5], flux=True).request)
            )
    finally:
        adapter.unload()
    assert pipe.transformer.handle.removed


@pytest.mark.parametrize(
    "wire",
    ["absent", limits(3).to_wire(), {"max_images": 3}, {**limits(3).to_wire(), "extra": 1}, None],
)
def test_launch_wire_carries_the_limits_to_the_worker_exactly(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch, wire: Any
) -> None:
    """Parent ``_command`` -> worker launch parse: the limits cross exactly or fail closed."""

    import image_correction.editor_process as process
    import image_correction.editor_worker as worker
    from image_correction.editor_worker_protocol import encode_frame

    backend = qwen_config(project_tmp, generation_settings_json=text_settings().model_dump_json())
    config = process_config(backend)
    if wire != "absent":
        config = replace(config, reference_generation=limits(3))
    monkeypatch.setattr(process, "project_editor_python", lambda *args: Path("interpreter-double"))
    adapter = EditorProcessAdapter(config)
    launch = json.loads(adapter._command(3)[-1])
    # Absent for a listener without the capability, never null.
    assert ("reference_generation" in launch) == (wire != "absent")
    if wire != "absent":
        # The parent sends exactly the validated limits; a tampered launch is replaced here.
        assert launch["reference_generation"] == limits(3).to_wire()
        launch["reference_generation"] = wire
    monkeypatch.setattr(worker.sys, "prefix", str(project_tmp / ".venv"))
    # As launched: the parent names its package root (``process_origin``).
    monkeypatch.setenv(PARENT_PACKAGE_ROOT, str(package_root()))
    seen: list[Any] = []

    def capture(received: Any, *args: Any) -> int:
        seen.append(received.reference_generation)
        return 0

    monkeypatch.setattr(worker, "_run_reference_generation", capture)
    item = item_for(COLORS[:1])
    frame = encode_frame(reference_batch_payload((item,), 3), config.max_frame_bytes)
    result = worker._run_generation(
        json.dumps(launch), 3, io.BytesIO(frame), io.BytesIO(), io.StringIO()
    )
    if wire == "absent":
        assert result == 0 and seen == [None]
    elif wire == limits(3).to_wire():
        assert result == 0 and seen == [limits(3)]
    else:
        assert result == 1 and seen == []


def test_process_config_refuses_foreign_limits_and_an_sdxl_listener(project_tmp: Path) -> None:
    from test_editor_process import backend_config as sdxl_backend_config

    from image_correction.editor_process import EditorProcessConfig

    backend = qwen_config(project_tmp, generation_settings_json=text_settings().model_dump_json())
    for bad in ({"max_images": 3, "max_total_pixels": 9}, 4, "limits", True):
        with pytest.raises(ValueError):
            replace(process_config(backend), reference_generation=bad)
    with pytest.raises(ValueError):
        EditorProcessConfig(
            project_root=project_tmp,
            backend=sdxl_backend_config(project_tmp, max_output_bytes=100_000),
            max_image_bytes=1_000_000,
            max_request_body_bytes=2_000_000,
            max_frame_bytes=1_048_576,
            max_output_bytes=100_000,
            max_batch_size=2,
            startup_timeout_seconds=5.0,
            request_timeout_seconds=5.0,
            shutdown_seconds=0.1,
            kill_seconds=0.5,
            cpu_threads=1,
            reference_generation=limits(2),
        )


def fake_torch_with_threads() -> Any:
    from test_flux2_generation import fake_torch as flux_fake_torch

    torch = flux_fake_torch()
    torch.set_num_threads = lambda _: None
    torch.set_num_interop_threads = lambda _: None
    return torch


def test_worker_child_refuses_two_requests_in_one_frame(project_tmp: Path) -> None:
    from image_correction.editor_worker import _run_reference_generation

    core = flux_backend(project_tmp, RegularPipeline())
    config = replace(process_config(core.config), reference_generation=limits(4))
    first, second = item_for(COLORS[:1], flux=True), item_for(COLORS[1:2], flux=True)
    second = replace(second, request=second.request.model_copy(update={"request_id": "other"}))
    with pytest.raises(GenerationError, match="incompatible_batch"):
        _run_reference_generation(
            config,
            reference_batch_payload((first, second), 1),
            1,
            io.BytesIO(),
            config.max_frame_bytes,
        )


# ---------------------------------------------------------------------------------------
# Client: real image bytes in order, identity binding, qualification (ATK-WIRE-ID-04).
# ---------------------------------------------------------------------------------------

CLIENT_BLOCK = {
    "enabled": True,
    "max_reference_images": 3,
    "max_reference_bytes": 100_000,
    "max_reference_pixels": 4096,
    "max_total_pixels": TOTAL_PIXELS,
}


def client_config(**updates: Any) -> GenerationClientSettings:
    updates.setdefault("reference_generation", CLIENT_BLOCK)
    return client_settings(**updates)


def bindings_of(images: list[tuple[str, bytes, str]]) -> tuple[ReferenceBinding, ...]:
    rows = []
    for position, (_, data, media) in enumerate(images, start=1):
        with Image.open(io.BytesIO(data)) as decoded:
            width, height = decoded.size
        rows.append(
            ReferenceBinding(
                position=position,
                sha256=sha(data),
                media_type=media,
                width=width,
                height=height,
                byte_count=len(data),
            )
        )
    return tuple(rows)


class TransportBoundaryDouble:
    """Labelled SDK-boundary double: records the multipart call and answers like a server."""

    def __init__(self, identity: dict[str, str], *, managed: bool, reorder: bool = False) -> None:
        self.identity = identity
        self.managed = managed
        self.reorder = reorder
        self.calls: list[dict[str, Any]] = []

    async def edit(self, **kwargs: Any) -> Any:
        self.calls.append(kwargs)
        images = list(kwargs["image"])
        if not self.managed:
            data = image_bytes((32, 32))
            return {
                "created": 1,
                "data": [{"b64_json": base64.b64encode(data).decode()}] * kwargs["n"],
            }
        if self.reorder:
            images.reverse()
        extra = kwargs["extra_body"]
        text = normalize_generation(
            {
                "prompt": kwargs["prompt"],
                "size": kwargs["size"],
                "n": kwargs["n"],
                "output_format": kwargs["output_format"],
                "seed": extra["seed"],
            },
            text_settings(),
            request_id="server-owned",
        )
        request = ReferenceGenerationRequest(**text.model_dump(), references=bindings_of(images))
        return generated(request, self.identity).response(
            request, identity=self.identity, max_bytes=10_000
        )

    async def close(self) -> None:
        return None


def noise_png(width: int, height: int) -> bytes:
    """A deterministic incompressible PNG so its size exceeds a small byte bound."""

    pixels = random.Random(1).randbytes(width * height * 3)
    image = Image.frombytes("RGB", (width, height), pixels)
    buffer = io.BytesIO()
    image.save(buffer, format="PNG")
    return buffer.getvalue()


def png_refs(count: int) -> list[bytes]:
    return [png(16, 16, color=COLORS[i]) for i in range(count)]


@pytest.mark.asyncio
async def test_client_uploads_real_bytes_in_order_and_binds_the_receipt(tmp_path: Path) -> None:
    config = client_config()
    transport = TransportBoundaryDouble(config.identity, managed=True)
    refs = png_refs(3)
    async with ReferenceGenerationClient(
        config, tmp_path, lambda: "dummy", transport=transport
    ) as client:
        assert client.capability == REFERENCE_GENERATION_CAPABILITY
        result = await client.generate("a mug in <image1> style", refs, size="32x32", seed=5)
    (call,) = transport.calls
    assert [(name, data, media) for name, data, media in call["image"]] == [
        (f"{i + 1:03d}-reference.png", data, "image/png") for i, data in enumerate(refs)
    ]
    assert call["model"] == config.identity["model"] and call["size"] == "32x32"
    assert call["extra_body"] == {"seed": 5, "canvas": "none"}
    assert call["response_format"] == "b64_json" and call["stream"] is False
    assert result["capability"] == "reference_generation"
    assert result["reference_sha256s"] == tuple(sha(data) for data in refs)
    assert result["receipt_verified"] is True and result["identity"] == config.identity
    assert result["capability_live_qualified"] is False
    assert result["quality_acceptance"] == "not_evaluated"
    assert len(result["images"]) == 1
    with pytest.raises(GenerationError, match="client_closed"):
        await client.generate("p", refs[:1], size="32x32")


@pytest.mark.asyncio
async def test_client_refuses_a_receipt_bound_to_different_reference_order(
    tmp_path: Path,
) -> None:
    config = client_config()
    transport = TransportBoundaryDouble(config.identity, managed=True, reorder=True)
    async with ReferenceGenerationClient(
        config, tmp_path, lambda: "dummy", transport=transport
    ) as client:
        with pytest.raises(GenerationError, match="generation_binding_mismatch"):
            await client.generate("p", png_refs(2), size="32x32")


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("refs", "fields", "code"),
    [
        ([], {"size": "32x32"}, "reference_limit_exceeded"),
        (png_refs(4), {"size": "32x32"}, "reference_limit_exceeded"),
        (png_refs(1), {}, "size_required"),
        (png_refs(1), {"size": "32x32", "strength": 0.5}, "unsupported_field"),
        (png_refs(1), {"size": "32x32", "mask": b"x"}, "unsupported_field"),
        ([b"not an image"], {"size": "32x32"}, "invalid_image"),
        ([png(70, 70, color=(1, 2, 3))], {"size": "32x32"}, "invalid_image"),
        ([b""], {"size": "32x32"}, "invalid_image"),
        ("abc", {"size": "32x32"}, "invalid_request"),
    ],
)
async def test_client_refuses_before_any_upload(
    tmp_path: Path, refs: Any, fields: dict[str, Any], code: str
) -> None:
    config = client_config()
    transport = TransportBoundaryDouble(config.identity, managed=True)
    async with ReferenceGenerationClient(
        config, tmp_path, lambda: "dummy", transport=transport
    ) as client:
        with pytest.raises(GenerationError, match=code):
            await client.generate("p", refs, **fields)
    assert transport.calls == []


@pytest.mark.asyncio
async def test_client_override_of_the_per_endpoint_limit_and_byte_bound(tmp_path: Path) -> None:
    config = client_config(
        reference_generation={**CLIENT_BLOCK, "max_reference_images": 4, "max_reference_bytes": 400}
    )
    transport = TransportBoundaryDouble(config.identity, managed=True)
    async with ReferenceGenerationClient(
        config, tmp_path, lambda: "dummy", transport=transport
    ) as client:
        assert client.max_reference_images == 4
        await client.generate("p", png_refs(4), size="32x32")
        assert len(transport.calls[0]["image"]) == 4
        noisy = noise_png(32, 32)
        assert len(noisy) > 400
        with pytest.raises(GenerationError, match="invalid_image"):
            await client.generate("p", [noisy], size="32x32")
        assert len(transport.calls) == 1


@pytest.mark.asyncio
async def test_client_total_pixel_budget_is_configured_and_enforced_before_upload(
    tmp_path: Path,
) -> None:
    # Three 16x16 references are 768 px: the budget is the only bound that differs.
    config = client_config(reference_generation={**CLIENT_BLOCK, "max_total_pixels": 767})
    transport = TransportBoundaryDouble(config.identity, managed=True)
    async with ReferenceGenerationClient(
        config, tmp_path, lambda: "dummy", transport=transport
    ) as client:
        with pytest.raises(GenerationError, match="reference_pixel_budget_exceeded"):
            await client.generate("p", png_refs(3), size="32x32")
        assert transport.calls == []
    exact = client_config(reference_generation={**CLIENT_BLOCK, "max_total_pixels": 768})
    async with ReferenceGenerationClient(
        exact, tmp_path, lambda: "dummy", transport=transport
    ) as client:
        result = await client.generate("p", png_refs(3), size="32x32")
    assert len(transport.calls) == 1
    assert result["configured_max_reference_images"] == 3
    assert result["configured_max_total_pixels"] == 768


@pytest.mark.asyncio
async def test_external_runtime_sends_no_private_field_and_is_not_receipt_verified(
    tmp_path: Path,
) -> None:
    config = client_config(
        runtime="vllm_omni", reference_generation={**CLIENT_BLOCK, "max_reference_images": 4}
    )
    transport = TransportBoundaryDouble(config.identity, managed=False)
    async with ReferenceGenerationClient(
        config, tmp_path, lambda: "dummy", transport=transport
    ) as client:
        result = await client.generate("p", png_refs(4), size="32x32", seed=5)
    call = transport.calls[0]
    assert "canvas" not in call["extra_body"] and call["extra_body"]["seed"] == 5
    assert len(call["image"]) == 4
    assert result["receipt_verified"] is False and result["capability_live_qualified"] is False


@pytest.mark.asyncio
@pytest.mark.parametrize("runtime", ["sglang_diffusion", "vllm_omni", "managed_weellm"])
@pytest.mark.parametrize("block", [None, {**CLIENT_BLOCK, "enabled": False}])
async def test_unqualified_endpoint_never_advertises_the_capability(
    tmp_path: Path, runtime: str, block: dict[str, Any] | None
) -> None:
    config = client_settings(runtime=runtime, reference_generation=block)
    with pytest.raises(GenerationError, match="reference_generation_unavailable"):
        ReferenceGenerationClient(
            config, tmp_path, lambda: "dummy", transport=TransportBoundaryDouble({}, managed=False)
        )


@pytest.mark.asyncio
async def test_external_runtime_without_a_field_mapping_is_refused(tmp_path: Path) -> None:
    config = client_config(runtime="sglang_diffusion", extension_map={})
    transport = TransportBoundaryDouble(config.identity, managed=False)
    async with ReferenceGenerationClient(
        config, tmp_path, lambda: "dummy", transport=transport
    ) as client:
        with pytest.raises(GenerationError, match="runtime_field_unsupported"):
            await client.generate("p", png_refs(1), size="32x32")
    assert transport.calls == []


@pytest.mark.asyncio
async def test_client_keeps_only_known_server_codes(tmp_path: Path) -> None:
    config = client_config()

    class StatusError(Exception):
        def __init__(self, code: str) -> None:
            super().__init__("secret detail")
            self.status_code = 400
            self.body = {"error": {"code": code, "message": "secret detail"}}

    class Failing(TransportBoundaryDouble):
        code = ""

        async def edit(self, **kwargs: Any) -> Any:
            raise StatusError(self.code)

    for code, expected in (
        ("size_required", "size_required"),
        ("reference_limit_exceeded", "reference_limit_exceeded"),
        ("something_else", "generation_transport_failed"),
    ):
        failing = Failing(config.identity, managed=True)
        failing.code = code
        async with ReferenceGenerationClient(
            config, tmp_path, lambda: "dummy", transport=failing
        ) as client:
            with pytest.raises(GenerationError) as caught:
                await client.generate("p", png_refs(1), size="32x32")
        assert caught.value.code == expected and "secret" not in str(caught.value)
    assert {"size_required", "reference_limit_exceeded", "mask_unsupported"} <= (
        REFERENCE_CLIENT_CODES
    )
    assert REFERENCE_ERROR_CODES <= REFERENCE_CLIENT_CODES


# ---------------------------------------------------------------------------------------
# Configuration: listener block, client block, profiles (override and refusal rows).
# ---------------------------------------------------------------------------------------


def test_listener_settings_validation() -> None:
    ok = ReferenceGenerationListenerSettings(
        enabled=True, max_reference_images=10, max_total_pixels=TOTAL_PIXELS
    )
    assert ok.enabled and ok.max_reference_images == 10 and ok.max_total_pixels == TOTAL_PIXELS
    base = {"enabled": True, "max_reference_images": 4, "max_total_pixels": TOTAL_PIXELS}
    assert ReferenceGenerationListenerSettings.model_validate(base).max_total_pixels == TOTAL_PIXELS
    for bad in (
        {"enabled": True},
        {"max_reference_images": 4},
        {"enabled": True, "max_reference_images": 4},
        {k: v for k, v in base.items() if k != "enabled"},
        {**base, "enabled": 1},
        {**base, "max_reference_images": 0},
        {**base, "max_reference_images": REFERENCE_WIRE_MAX_IMAGES + 1},
        {**base, "max_reference_images": True},
        {**base, "max_total_pixels": 0},
        {**base, "max_total_pixels": REFERENCE_TOTAL_PIXELS_LIMIT + 1},
        {**base, "max_total_pixels": 1.5},
        {**base, "extra": 1},
    ):
        with pytest.raises(ValidationError):
            ReferenceGenerationListenerSettings.model_validate(bad)


def test_client_settings_validation_and_evidence_stability() -> None:
    block = ReferenceGenerationClientSettings.model_validate(CLIENT_BLOCK)
    assert block.max_reference_images == 3
    for key in CLIENT_BLOCK:
        values = dict(CLIENT_BLOCK)
        values.pop(key)
        with pytest.raises(ValidationError):
            ReferenceGenerationClientSettings.model_validate(values)
    for change in (
        {"max_reference_images": 0},
        {"max_reference_images": 11},
        {"max_reference_bytes": 0},
        {"max_reference_pixels": 0},
        {"max_reference_pixels": REFERENCE_IMAGE_PIXELS_LIMIT + 1},
        {"max_total_pixels": 0},
        {"max_total_pixels": REFERENCE_TOTAL_PIXELS_LIMIT + 1},
        {"enabled": "yes"},
    ):
        with pytest.raises(ValidationError):
            ReferenceGenerationClientSettings.model_validate({**CLIENT_BLOCK, **change})
    # Enabling the capability never changes the text-generation deployment digest.
    assert client_settings().deployment() == client_config().deployment()
    assert "reference_generation" not in client_settings().model_dump()
    assert client_config().model_dump()["reference_generation"]["max_reference_images"] == 3
    with pytest.raises(ValueError, match="enabled generation policy"):
        client_config(request=text_settings(mode="disabled"))


def flux_profile() -> LocalEditorSettings:
    resolved = load_runtime_settings("configs/dev.yaml", ROOT)
    return resolved.settings.editor.local_services["flux2-klein"]


def qwen_profile() -> LocalEditorSettings:
    resolved = load_runtime_settings("configs/dev.yaml", ROOT)
    return resolved.settings.editor.local_services["qwen-image"]


def enabled_variant(local: LocalEditorSettings, **changes: Any) -> dict[str, Any]:
    """Enable generation and the listener block; align the policy and frame to the envelope."""

    values = local.model_dump()
    values["images_generations"] = {
        **values["images_generations"],
        "mode": "qualification",
        "min_side": max(values["images_generations"]["min_side"], local.source_min_side or 0),
    }
    values["worker_max_frame_bytes"] = minimum_reference_request_frame_bytes(
        max_request_body_bytes=local.max_request_body_bytes,
        max_batch_size=local.max_batch_size or 1,
    )
    assert local.reference_generation is not None
    values["reference_generation"] = {
        "enabled": True,
        "max_reference_images": changes.pop("limit", 4),
        "max_total_pixels": changes.pop("total", local.reference_generation.max_total_pixels),
    }
    values.update(changes)
    return values


def test_committed_profiles_declare_the_capability_off() -> None:
    for name in ("dev.yaml", "linux-h200.yaml"):
        resolved = load_runtime_settings("configs/" + name, ROOT)
        for service, local in resolved.settings.editor.local_services.items():
            if local.images_generations is not None:
                assert local.reference_generation is not None, (name, service)
                assert local.reference_generation.enabled is False
    # The committed FLUX value 4 is the BFL-documented count (N018, N072) as a profile value.
    assert flux_profile().reference_generation.max_reference_images == 4
    assert flux_profile().reference_generation.max_total_pixels == 4 * 4096 * 4096
    assert qwen_profile().reference_generation.max_reference_images == 10
    assert qwen_profile().reference_generation.max_total_pixels == 10 * 4096 * 4096


def test_flux_listener_override_and_refusals() -> None:
    local = flux_profile()
    enabled = LocalEditorSettings.model_validate(enabled_variant(local))
    assert enabled.reference_generation.enabled
    assert LocalEditorSettings.model_validate(enabled_variant(local, limit=2))
    # Decision 229: no source ceiling at the documented four; the wire bound is the only cap.
    above = LocalEditorSettings.model_validate(enabled_variant(local, limit=6, total=6 * 4096**2))
    assert above.reference_generation.max_reference_images == 6
    assert above.reference_generation.max_total_pixels == 6 * 4096**2
    for bad in (
        enabled_variant(local, limit=REFERENCE_WIRE_MAX_IMAGES + 1),
        enabled_variant(local, total=0),
        enabled_variant(local, total=REFERENCE_TOTAL_PIXELS_LIMIT + 1),
        {**enabled_variant(local), "images_generations": local.model_dump()["images_generations"]},
        enabled_variant(local, concurrency_mode="capacity_one"),
        enabled_variant(local, worker_max_frame_bytes=local.worker_max_frame_bytes),
    ):
        with pytest.raises(ValidationError):
            LocalEditorSettings.model_validate(bad)
    missing_seed = enabled_variant(local)
    missing_seed["images_edit"] = {
        **missing_seed["images_edit"],
        "extension_fields": [
            field for field in missing_seed["images_edit"]["extension_fields"] if field != "seed"
        ],
    }
    with pytest.raises(ValidationError):
        LocalEditorSettings.model_validate(missing_seed)


def test_qwen_listener_override_and_refusals() -> None:
    local = qwen_profile()
    enabled = LocalEditorSettings.model_validate(enabled_variant(local, limit=10))
    assert enabled.reference_generation.max_reference_images == 10
    qwen = local.model_dump()["qwen_image"]
    sized = enabled_variant(local, limit=10)
    sized["qwen_image"] = {**qwen, "condition_size_policy": "match_output"}
    with pytest.raises(ValidationError):
        LocalEditorSettings.model_validate(sized)
    with pytest.raises(ValidationError):
        LocalEditorSettings.model_validate(enabled_variant(local, limit=11))


def test_profile_without_the_block_still_loads_and_the_block_is_optional_key() -> None:
    values = flux_profile().model_dump()
    values.pop("reference_generation")
    assert LocalEditorSettings.model_validate(values).reference_generation is None


def test_unknown_profile_failure_is_unchanged() -> None:
    # The SGLang example profile became loadable when R3-GEN-PIPELINE edited it (34 lines), so
    # an absent profile now stands for the unknown-profile refusal.
    with pytest.raises(ConfigurationError):
        load_runtime_settings("configs/no-such-profile.yaml", ROOT)


def test_example_profiles_declare_the_client_block() -> None:
    for name in (
        "dev.yaml",
        "linux-h200.yaml",
        "qwen-image-2-1.example.yaml",
    ):
        resolved = load_runtime_settings("configs/" + name, ROOT)
        pipeline = resolved.settings.generation_pipeline
        assert pipeline is not None
        for generator in pipeline.generators.values():
            if generator.client is None:
                continue  # A reserved slot defines no endpoint.
            block = generator.client.reference_generation
            assert block is not None and block.enabled is False
            assert 1 <= block.max_reference_images <= QWEN21_MAX_CONDITION_IMAGES
    text = (ROOT / "configs/external-sglang-qwen-image-2-1.example.yaml").read_text("utf-8")
    assert "reference_generation:" in text and "enabled: false" in text
