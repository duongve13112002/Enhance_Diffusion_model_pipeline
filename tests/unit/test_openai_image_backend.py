"""Offline OpenAI Images adapter tests. The HTTP transport and the key loader are labelled doubles.

The pinned SDK builds and parses every exchange, so the asserted bodies are its real wire bytes.
No test here is live evidence.
"""

from __future__ import annotations

import asyncio
import base64
import gzip
import io
import json
import logging
import os
import threading
import time
import zlib
from collections.abc import AsyncIterator
from concurrent.futures import ThreadPoolExecutor
from contextvars import copy_context
from dataclasses import asdict, replace
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import httpx2
import pytest
import yaml
from hypothesis import given
from hypothesis import strategies as st
from PIL import Image
from PIL.PngImagePlugin import PngInfo

from image_correction import openai_image_backend as module
from image_correction.config import RuntimeSettings
from image_correction.openai_image_backend import (
    CheckedImageLedger,
    ImageCandidate,
    ImageCode,
    ImageRequest,
    OpenAIImageBackend,
    OpenAIImageError,
    classify_rejection,
    main,
    read_error,
)
from image_correction.openai_image_settings import OpenAIImageSettings, data_url_characters
from image_correction.openai_vlm_provider import openai_client
from image_correction.paths import ProjectPaths
from image_correction.secrets import SecretLoader
from tests.support.network_guard import no_network  # noqa: F401
from tests.unit.test_openai_image_settings import approve, block, grant, sha
from tests.unit.test_openai_vlm import DUMMY
from tests.unit.test_openai_vlm import profile as vlm_profile

pytestmark = pytest.mark.usefixtures("no_network")

BASE = "https://api.openai.com/v1"
PROMPT = "Two red cups, no saucer"


def picture(
    width: int = 1024,
    height: int = 1024,
    kind: str = "PNG",
    colour: int = 90,
    mode: str = "RGB",
    **save: Any,
) -> bytes:
    encoded = io.BytesIO()
    image = Image.new("RGB", (width, height), (colour, 80, 60)).convert(mode)
    image.save(encoded, format=kind, **save)
    return encoded.getvalue()


ANIMATED = picture(save_all=True, append_images=[Image.new("RGB", (1024, 1024))])
SOURCE, REFERENCE, OUTPUT = picture(colour=10), picture(colour=20), picture(colour=30)
EDIT_IMAGES = (SOURCE, REFERENCE)


def reply(data: bytes = OUTPUT, **fields: Any) -> dict[str, Any]:
    item = {"b64_json": base64.b64encode(data).decode()} | fields.pop("item", {})
    return {
        "created": 1,
        "data": [item],
        "usage": {
            "input_tokens": 9,
            "output_tokens": 800,
            "total_tokens": 809,
            "input_tokens_details": {"image_tokens": 0, "text_tokens": 9},
        },
    } | fields


def refusal(status: int, **error: Any) -> tuple[int, dict[str, Any]]:
    return status, {"error": {"message": f"free text {DUMMY}"} | error}


class Chunks(httpx2.AsyncByteStream):
    """Labelled double of an unread network body, so the bounded readers really stream."""

    def __init__(self, data: bytes) -> None:
        self.data = data

    async def __aiter__(self) -> AsyncIterator[bytes]:
        for start in range(0, len(self.data), 1000):
            yield self.data[start : start + 1000]


class Provider:
    """Labelled double of the HTTP transport. It records each request it receives."""

    def __init__(self, monkeypatch: pytest.MonkeyPatch, *replies: Any) -> None:
        self.replies = list(replies)
        self.requests: list[httpx2.Request] = []
        self.closed = 0
        provider = self

        async def handle(_: Any, request: httpx2.Request) -> httpx2.Response:
            provider.requests.append(request)
            sample = provider.replies.pop(0)
            if callable(sample):
                sample = await sample(request)
            if isinstance(sample, Exception):
                raise sample
            if isinstance(sample, httpx2.Response):
                return sample
            status, body, *headers = sample if isinstance(sample, tuple) else (200, sample)
            return httpx2.Response(
                status,
                stream=Chunks(json.dumps(body).encode()),
                headers={"x-request-id": "req-1"} | (headers[0] if headers else {}),
                request=request,
            )

        leave = httpx2.AsyncClient.__aexit__

        async def leaving(client: Any, *args: Any) -> None:
            provider.closed += 1
            await leave(client, *args)

        monkeypatch.setattr(httpx2.AsyncHTTPTransport, "handle_async_request", handle)
        monkeypatch.setattr(httpx2.AsyncClient, "__aexit__", leaving)

    @property
    def bodies(self) -> list[dict[str, Any]]:
        return [json.loads(request.content) for request in self.requests]


@pytest.fixture(autouse=True)
def key_double(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    loaded: list[str] = []

    def load(_: Any, path: str) -> Any:
        loaded.append(str(path))
        return SimpleNamespace(value=DUMMY)

    monkeypatch.setattr(SecretLoader, "load", load)
    return loaded


def make(root: Path, jobs: list[dict[str, Any]], **changes: Any) -> OpenAIImageBackend:
    settings = approve(root, block(**changes), jobs)
    paths = ProjectPaths(root)
    return OpenAIImageBackend(
        settings,
        CheckedImageLedger(paths, settings),
        SecretLoader(paths),
        key_file=".secrets/openai.api-key",
        verify=True,
    )


GENERATE = grant(PROMPT)
EDIT = grant(PROMPT, operation="reference_edit", images=EDIT_IMAGES)
GLOBAL = grant(PROMPT, operation="global_edit", images=(SOURCE,))
ASK = ImageRequest("job-a", "generation", PROMPT)
ASK_EDIT = ImageRequest(
    "job-a",
    "reference_edit",
    PROMPT,
    source=SOURCE,
    references=(REFERENCE,),
    transfer_opt_in=lambda: True,
)
ASK_GLOBAL = replace(ASK_EDIT, operation="global_edit", references=())


def run(
    backend: OpenAIImageBackend, request: ImageRequest = ASK, timeout: float | None = None
) -> ImageCandidate:
    return asyncio.run(backend.run(request, timeout=timeout))


def refused(
    backend: OpenAIImageBackend, request: ImageRequest = ASK, timeout: float | None = None
) -> OpenAIImageError:
    with pytest.raises(OpenAIImageError) as caught:
        run(backend, request, timeout)
    assert DUMMY not in f"{caught.value!r} {caught.value.diagnostic}"
    return caught.value


def spent(backend: OpenAIImageBackend) -> int:
    return backend.settings.window.max_calls - backend.ledger.remaining()


def outcomes(backend: OpenAIImageBackend) -> list[str]:
    with backend.ledger._transaction() as db:
        rows = db.execute("SELECT outcome FROM openai_image_attempts ORDER BY rowid").fetchall()
    return [row[0] for row in rows]


# Wire contract


def test_generation_wire_and_evidence(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    provider = Provider(monkeypatch, reply())
    backend = make(tmp_path, [GENERATE])
    result = run(backend)
    (request,) = provider.requests
    assert (request.method, str(request.url)) == ("POST", BASE + "/images/generations")
    assert request.headers.get_list("authorization") == ["Bearer " + DUMMY]
    assert provider.bodies == [
        {
            "model": "gpt-image-2.6-flare",
            "prompt": PROMPT,
            "n": 1,
            "size": "1024x1024",
            "quality": "low",
            "background": "opaque",
            "moderation": "auto",
            "output_format": "png",
            "complexity": "low",
        }
    ]
    evidence = result.evidence
    assert result.data == OUTPUT and evidence.candidate_sha256 == sha(OUTPUT)
    assert evidence.request_sha256 == sha(request.content)
    assert evidence.requested_model == "gpt-image-2.6-flare" and evidence.reported_model is None
    assert (evidence.debits, spent(backend), outcomes(backend)) == (1, 1, ["completed"])
    assert evidence.usage["output_tokens"] == 800 and evidence.usage["input_text_tokens"] == 9
    assert provider.closed == 1


@pytest.mark.parametrize(
    ("request_", "job", "sent"),
    [(ASK_EDIT, EDIT, EDIT_IMAGES), (ASK_GLOBAL, GLOBAL, (SOURCE,))],
    ids=["reference", "global"],
)
def test_openai_image_disables_stored_edits(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    request_: ImageRequest,
    job: dict[str, Any],
    sent: tuple[bytes, ...],
) -> None:
    provider = Provider(monkeypatch, reply(model="gpt-image-2.6-flare"))
    result = run(make(tmp_path, [job]), request_)
    (request,) = provider.requests
    (body,) = provider.bodies
    assert str(request.url) == BASE + "/images/edits"
    assert request.headers["content-type"] == "application/json"
    assert request.headers.get_list("authorization") == ["Bearer " + DUMMY]
    assert body["store"] is False
    assert not {"mask", "seed", "input_fidelity", "previous_response_id"} & set(body)
    # Source first, then the references in their reviewed order, byte for byte.
    urls = [item["image_url"].removeprefix("data:image/png;base64,") for item in body["images"]]
    assert [base64.b64decode(url) for url in urls] == list(sent)
    assert [image.sha256 for image in result.evidence.sent_images] == [sha(i) for i in sent]
    assert result.evidence.sent_images[0].role == "source"
    assert result.evidence.reported_model == "gpt-image-2.6-flare"


def test_openai_image_reports_unseeded_candidate(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    provider = Provider(monkeypatch, reply())
    evidence = asdict(run(make(tmp_path, [GENERATE])).evidence)
    assert "seed" not in evidence and evidence["seeded"] is False
    assert not {"seed", "strength", "steps", "guidance_scale", "store"} & set(provider.bodies[0])


TEXTS = [
    "Không có đĩa, 2 cái ly đỏ",
    "ba\u0301nh mi\u0300 khong co ot",
    "b\u00e1nh m\u00ec",
    "\u0643\u0648\u0628\u0627\u0646 \u202eabc\u202c",
    '  2 \u676f\n\tno 3rd cup \U0001f9d1\u200d\U0001f373 \\u0041 "q"  ',
]


@pytest.mark.parametrize("prompt", TEXTS)
def test_openai_image_preserves_prompt_bytes(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, prompt: str
) -> None:
    provider = Provider(monkeypatch, reply())
    result = run(make(tmp_path, [grant(prompt)]), replace(ASK, prompt=prompt))
    assert provider.bodies[0]["prompt"].encode() == prompt.encode()
    assert result.evidence.prompt_sha256 == sha(prompt)


@pytest.mark.parametrize("prompt", ["lone \ud800", " \n", PROMPT + " ", PROMPT.replace("no ", "")])
def test_unregistered_or_invalid_prompt_is_refused(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, prompt: str
) -> None:
    provider = Provider(monkeypatch)
    backend = make(tmp_path, [GENERATE])
    error = refused(backend, replace(ASK, prompt=prompt))
    assert error.code in {ImageCode.INPUT_INVALID, ImageCode.FORBIDDEN}
    assert (provider.requests, spent(backend)) == ([], 0)


# Destination, credential and transfer consent


@pytest.mark.parametrize("name", ["OPENAI_BASE_URL", "OPENAI_API_KEY", "OPENAI_ORG_ID"])
def test_openai_image_rejects_untrusted_transport(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture, name: str
) -> None:
    provider = Provider(monkeypatch)
    backend = make(tmp_path, [GENERATE])
    monkeypatch.setenv(name, "https://evil.test/v1")
    assert refused(backend).code is ImageCode.SETUP_REFUSED
    monkeypatch.delenv(name)
    # At debug level the SDK would log the whole request body.
    caplog.set_level(logging.DEBUG, logger="openai._base_client")
    assert refused(backend).code is ImageCode.SETUP_REFUSED
    assert (provider.requests, spent(backend)) == ([], 0)


@pytest.mark.parametrize("target", ["https://evil.test/v1", "https://api.openai.com/v2"])
def test_openai_image_rejects_destination_changes(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, target: str
) -> None:
    """Even a client built for another base cannot pass the send check."""
    provider = Provider(monkeypatch, reply())
    backend = make(tmp_path, [GENERATE])
    monkeypatch.setattr(
        module, "openai_client", lambda **options: openai_client(**(options | {"base_url": target}))
    )
    assert refused(backend).code is ImageCode.SETUP_REFUSED
    assert (provider.requests, spent(backend)) == ([], 0)


def test_redirect_is_not_followed(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    provider = Provider(monkeypatch, (307, {}, {"location": "https://evil.test/v1"}))
    backend = make(tmp_path, [GENERATE])
    assert refused(backend).code is ImageCode.PROVIDER_FAILED
    assert (len(provider.requests), spent(backend)) == (1, 1)


@pytest.mark.parametrize("key", ["", "two words", "k\u00e9y", "line\nbreak"])
def test_unusable_credential_is_refused_before_the_debit(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, key: str
) -> None:
    provider = Provider(monkeypatch)
    backend = make(tmp_path, [GENERATE])
    monkeypatch.setattr(SecretLoader, "load", lambda *_: SimpleNamespace(value=key))
    assert refused(backend).code is ImageCode.SETUP_REFUSED
    assert (provider.requests, spent(backend)) == ([], 0)


def test_prompt_holding_the_credential_is_refused(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    prompt = f"draw {DUMMY}"
    provider = Provider(monkeypatch)
    backend = make(tmp_path, [grant(prompt)])
    assert refused(backend, replace(ASK, prompt=prompt)).code is ImageCode.INPUT_INVALID
    assert provider.requests == []


@pytest.mark.parametrize(
    "change",
    [
        {"transfer_opt_in": None},
        {"transfer_opt_in": lambda: False},
        {"transfer_opt_in": lambda: 1},
        {"source": REFERENCE, "references": (SOURCE,)},
        {"references": ()},
        {"references": (REFERENCE, REFERENCE)},
        {"references": (picture(colour=21),)},
        {"source": None},
        {"operation": "global_edit"},
        {"job_id": "job-b"},
    ],
    ids=[
        "no-opt-in",
        "declined",
        "truthy-is-not-consent",
        "swapped",
        "missing-reference",
        "extra-reference",
        "altered-reference",
        "missing-source",
        "other-operation",
        "other-job",
    ],
)
def test_openai_image_checks_every_transfer(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, change: dict[str, Any]
) -> None:
    provider = Provider(monkeypatch)
    backend = make(tmp_path, [EDIT])
    assert refused(backend, replace(ASK_EDIT, **change)).code is ImageCode.FORBIDDEN
    assert (provider.requests, spent(backend)) == ([], 0)


@pytest.mark.parametrize("answers", [[True, False], [True, True, False]])
def test_consent_revoked_before_the_send_stops_it(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, answers: list[bool]
) -> None:
    provider = Provider(monkeypatch, reply())
    backend = make(tmp_path, [EDIT])
    asked = iter(answers)
    error = refused(backend, replace(ASK_EDIT, transfer_opt_in=lambda: next(asked)))
    assert (error.code, error.debits, error.dispatched) == (ImageCode.FORBIDDEN, 0, False)
    assert (list(asked), provider.requests, spent(backend)) == ([], [], 0)
    # The refused debit left neither a row nor a witness, so the job can still be sent once.
    assert run(backend, ASK_EDIT).evidence.debits == spent(backend) == 1


def test_consent_revoked_while_the_ledger_is_locked_is_free(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    provider = Provider(monkeypatch)
    backend = make(tmp_path, [EDIT])
    debit = backend.ledger.debit
    consent = [True]

    def contended(*args: Any, **kwargs: Any) -> None:
        # Another writer holds the ledger when the debit starts. Consent ends while it waits.
        other = CheckedImageLedger(ProjectPaths(tmp_path), backend.settings)
        with ThreadPoolExecutor(1) as pool, other._transaction():
            waiting = pool.submit(copy_context().run, debit, *args, **kwargs)
            time.sleep(0.2)
            consent[0] = False
            assert not waiting.done()
        waiting.result()

    monkeypatch.setattr(backend.ledger, "debit", contended)
    error = refused(backend, replace(ASK_EDIT, transfer_opt_in=lambda: consent[0]))
    assert (error.code, error.debits, error.dispatched) == (ImageCode.FORBIDDEN, 0, False)
    assert (provider.requests, spent(backend)) == ([], 0)


def test_mask_and_unknown_operation_are_unsupported(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    provider = Provider(monkeypatch)
    backend = make(tmp_path, [EDIT])
    for change in ({"mask": SOURCE}, {"operation": "masked_edit"}):
        assert refused(backend, replace(ASK_EDIT, **change)).code is ImageCode.UNSUPPORTED
    assert (provider.requests, spent(backend)) == ([], 0)


# Soft masks, linked sources and counted steps


def support(width: int = 1024, height: int = 1024, box: Any = (0, 0, 512, 1024)) -> bytes:
    """A project mask: white where the edit may happen."""
    image = Image.new("L", (width, height), 0)
    image.paste(255, box)
    encoded = io.BytesIO()
    image.save(encoded, format="PNG")
    return encoded.getvalue()


MASKED = grant(PROMPT, operation="mask_edit", images=EDIT_IMAGES)
ASK_MASK = replace(ASK_EDIT, operation="mask_edit", mask=support())


def test_soft_mask_is_sent_transparent_where_editable(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    provider = Provider(monkeypatch, reply())
    evidence = run(make(tmp_path, [MASKED]), ASK_MASK).evidence
    (body,) = provider.bodies
    assert len(body["images"]) == 2 and set(body["mask"]) == {"image_url"}
    wire = base64.b64decode(body["mask"]["image_url"].removeprefix("data:image/png;base64,"))
    with Image.open(io.BytesIO(wire)) as mask:
        assert (mask.mode, mask.size) == ("RGBA", (1024, 1024))
        alpha = mask.getchannel("A")
        assert (alpha.getpixel((0, 0)), alpha.getpixel((1023, 0))) == (0, 255)
    assert [image.role for image in evidence.sent_images] == ["source", "reference", "mask"]
    assert evidence.sent_images[2].sha256 == sha(wire)
    assert evidence.support_mask_sha256 == sha(ASK_MASK.mask or b"")


@pytest.mark.parametrize(
    ("change", "code"),
    [
        ({"mask": None}, ImageCode.UNSUPPORTED),
        ({"mask": support(512, 512)}, ImageCode.INPUT_INVALID),
        ({"mask": support(box=(0, 0, 0, 0))}, ImageCode.INPUT_INVALID),
        ({"mask": b"not a picture"}, ImageCode.INPUT_INVALID),
        ({"mask": picture()}, ImageCode.INPUT_INVALID),
        ({"mask": support() + b"0" * 4_194_304}, ImageCode.INPUT_INVALID),
        ({"references": ()}, ImageCode.FORBIDDEN),
        ({"size": (1024, 1024)}, ImageCode.UNSUPPORTED),
    ],
)
def test_an_invalid_masked_edit_is_refused_before_the_debit(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, change: dict[str, Any], code: ImageCode
) -> None:
    provider = Provider(monkeypatch)
    backend = make(tmp_path, [MASKED])
    assert refused(backend, replace(ASK_MASK, **change)).code is code
    assert (provider.requests, spent(backend)) == ([], 0)


def test_mask_byte_limit_comes_from_the_profile(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    provider = Provider(monkeypatch)
    backend = make(tmp_path, [MASKED], max_mask_bytes=len(ASK_MASK.mask or b"") - 1)
    assert refused(backend, ASK_MASK).code is ImageCode.INPUT_INVALID and not provider.requests


@pytest.mark.parametrize("policy", ["preserve_bytes", "upright"])
def test_masked_edit_uses_the_encoded_source_frame_before_debit(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, policy: str
) -> None:
    exif = Image.Exif()
    exif[274] = 6
    source = picture(768, 1024, exif=exif)
    provider = Provider(monkeypatch, reply(picture(1024, 768)))
    backend = make(
        tmp_path,
        [grant(PROMPT, operation="mask_edit", images=(source, REFERENCE))],
        edit_source_orientation=policy,
        edit_canvas="source",
    )
    request = replace(ASK_MASK, source=source, mask=support(1024, 768, (0, 0, 512, 768)))
    if policy == "preserve_bytes":
        assert refused(backend, request).code == ImageCode.INPUT_INVALID
        assert (provider.requests, spent(backend)) == ([], 0)
        return
    run(backend, request)
    (body,) = provider.bodies
    for url in (body["images"][0]["image_url"], body["mask"]["image_url"]):
        with Image.open(io.BytesIO(base64.b64decode(url.split(",", 1)[1]))) as sent:
            assert sent.size == (1024, 768) and not sent.getexif()
    assert body["size"] == "1024x768" and spent(backend) == 1


@pytest.mark.parametrize("canvas", ["configured", "source"])
@pytest.mark.parametrize("policy", ["preserve_bytes", "upright"])
def test_unmasked_edit_checks_the_source_canvas_before_debit(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, canvas: str, policy: str
) -> None:
    exif = Image.Exif()
    exif[274] = 6
    source = picture(768, 1024, exif=exif)
    provider = Provider(monkeypatch, reply(picture(1024, 768)))
    backend = make(
        tmp_path,
        [grant(PROMPT, operation="global_edit", images=(source,))],
        edit_source_orientation=policy,
        edit_canvas=canvas,
        size="1024x768",
    )
    request = replace(ASK_GLOBAL, source=source)

    if policy == "preserve_bytes":
        assert refused(backend, request).code is ImageCode.INPUT_INVALID
        assert (provider.requests, spent(backend)) == ([], 0)
        return

    candidate = run(backend, request)
    (body,) = provider.bodies
    assert body["size"] == "1024x768" and "mask" not in body
    assert spent(backend) == 1
    record = candidate.evidence.source_orientation
    assert record is not None
    assert record.original_sha256 == sha(source)
    assert record.original_size == (768, 1024)
    assert record.sent_size == record.displayed_size == (1024, 768)


def linked(parent_id: str = "job-b") -> dict[str, Any]:
    source = {"role": "source", "sha256": None, "rights": "generated"}
    job = grant("edit it", "job-b", operation="global_edit", images=(SOURCE,))
    return job | {"assets": [source], "parent_id": parent_id}


ASK_LINKED = replace(ASK_GLOBAL, job_id="job-b", prompt="edit it", generated_source=True)


def test_generated_source_must_be_the_candidate_of_its_registered_parent(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    provider = Provider(monkeypatch, reply(SOURCE), reply(OUTPUT))
    backend = make(tmp_path, [GENERATE, linked("job-a")])
    assert refused(backend, ASK_LINKED).code is ImageCode.FORBIDDEN
    assert run(backend).data == SOURCE
    assert refused(backend, replace(ASK_LINKED, source=REFERENCE)).code is ImageCode.FORBIDDEN
    unproven = replace(ASK_LINKED, generated_source=False)
    assert refused(backend, unproven).code is ImageCode.FORBIDDEN
    assert run(backend, ASK_LINKED).evidence.parent_id == "job-a"
    assert (len(provider.requests), spent(backend)) == (2, 2)


def test_a_source_of_another_generator_needs_the_callers_proof(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    provider = Provider(monkeypatch, reply())
    backend = make(tmp_path, [linked()])
    unproven = replace(ASK_LINKED, generated_source=False)
    assert refused(backend, unproven).code is ImageCode.FORBIDDEN
    assert run(backend, ASK_LINKED).evidence.sent_images[0].sha256 == sha(SOURCE)
    assert len(provider.requests) == 1


def test_a_later_step_edits_only_what_its_job_received(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    provider = Provider(monkeypatch, reply(OUTPUT), reply(OUTPUT))
    backend = make(tmp_path, [GLOBAL])
    run(backend, ASK_GLOBAL)
    again = replace(ASK_GLOBAL, source=OUTPUT)
    assert refused(backend, again).code is ImageCode.FORBIDDEN
    foreign = replace(again, source=REFERENCE, prior_debits=1)
    assert refused(backend, foreign).code is ImageCode.FORBIDDEN
    assert run(backend, replace(again, prior_debits=1)).evidence.debits == 2
    assert (len(provider.requests), spent(backend)) == (2, 2)


def test_the_sent_text_can_differ_from_the_registered_prompt(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    provider = Provider(monkeypatch, reply())
    backend = make(tmp_path, [GENERATE])
    assert refused(backend, replace(ASK, prompt="longer text")).code is ImageCode.FORBIDDEN
    result = run(backend, replace(ASK, prompt="longer text", original_prompt=PROMPT))
    assert provider.bodies[0]["prompt"] == "longer text"
    assert result.evidence.prompt_sha256 == sha(PROMPT)
    assert result.evidence.wire_prompt_sha256 == sha("longer text")


def test_a_requested_size_obeys_the_model_and_the_profile(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    wide = picture(1536, 1024)
    provider = Provider(monkeypatch, reply(wide))
    backend = make(tmp_path, [GENERATE], max_output_pixels=1536 * 1024)
    for size in ((1000, 1000), (2048, 1024), (16, 16)):
        assert refused(backend, replace(ASK, size=size)).code is ImageCode.SIZE_UNSUPPORTED
    assert run(backend, replace(ASK, size=(1536, 1024))).evidence.width == 1536
    assert provider.bodies[0]["size"] == "1536x1024" and spent(backend) == 1


def test_limits_hold_across_event_loops(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """The generator and the editor of a process run in different loops and share one backend."""
    backend = make(tmp_path, [GENERATE], max_in_flight=1, max_queue=1)
    entered, leave = threading.Event(), threading.Event()
    order: list[str] = []

    async def hold(name: str) -> None:
        await backend._slots.acquire()
        order.append(name)
        entered.set()
        await asyncio.to_thread(leave.wait, 30)
        backend._slots.release()

    with ThreadPoolExecutor(2) as pool:
        first = pool.submit(asyncio.run, hold("first"))
        assert entered.wait(30)
        second = pool.submit(asyncio.run, hold("second"))
        limit = time.monotonic() + 30
        while not backend._slots._waiting and time.monotonic() < limit:
            time.sleep(0.01)
        assert refused(backend).code is ImageCode.BUSY
        assert order == ["first"]
        leave.set()
        first.result(30)
        second.result(30)
    assert order == ["first", "second"] and backend._slots.idle


def test_one_profile_shares_one_backend(tmp_path: Path) -> None:
    raw = vlm_profile()
    raw["policy"]["allow_cloud"] = True
    approved = approve(tmp_path, block(), [GENERATE])
    raw["openai_image"] = approved.model_dump(mode="json")
    settings, paths = RuntimeSettings.model_validate(raw), ProjectPaths(tmp_path)
    first = OpenAIImageBackend.shared(settings, paths)
    assert OpenAIImageBackend.shared(RuntimeSettings.model_validate(raw), paths) is first
    raw["openai_image"]["mode"] = "disabled"
    with pytest.raises(OpenAIImageError) as caught:
        OpenAIImageBackend.shared(RuntimeSettings.model_validate(raw), paths)
    assert caught.value.code is ImageCode.DISABLED


# Profile values and their effects


@pytest.mark.parametrize(
    ("changes", "wire"),
    [
        ({"model_id": "gpt-image-2.6-sunburst"}, {"model": "gpt-image-2.6-sunburst"}),
        ({"size": "1536x1024", "max_output_pixels": 1572864}, {"size": "1536x1024"}),
        ({"quality": "high"}, {"quality": "high"}),
        ({"complexity": "medium"}, {"complexity": "medium"}),
        ({"background": "transparent"}, {"background": "transparent"}),
        ({"moderation": "low"}, {"moderation": "low"}),
        (
            {"output_format": "webp", "output_compression": 80},
            {"output_format": "webp", "output_compression": 80},
        ),
        (
            {"output_format": "jpeg", "output_compression": 0},
            {"output_format": "jpeg", "output_compression": 0},
        ),
    ],
    ids=["model", "size", "quality", "complexity", "background", "moderation", "webp", "jpeg"],
)
def test_openai_image_setting_override(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, changes: dict[str, Any], wire: dict[str, Any]
) -> None:
    width, height = (int(n) for n in changes.get("size", "1024x1024").split("x"))
    kind = changes.get("output_format", "png").upper()
    provider = Provider(monkeypatch, reply(picture(width, height, kind)))
    result = run(make(tmp_path, [GENERATE], **changes))
    assert wire.items() <= provider.bodies[0].items()
    assert (result.evidence.width, result.evidence.height) == (width, height)


def test_model_row_without_complexity_omits_it(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    provider = Provider(monkeypatch, reply())
    run(
        make(tmp_path, [GENERATE], complexity=None, admitted_models__0__complexity_levels=[]),
    )
    assert "complexity" not in provider.bodies[0]


@pytest.mark.parametrize(
    ("changes", "code"),
    [
        ({"image_transfer_policy": "forbidden"}, ImageCode.FORBIDDEN),
        ({"max_prompt_chars": len(PROMPT) - 1}, ImageCode.INPUT_INVALID),
        ({"max_input_image_bytes": len(SOURCE) - 1}, ImageCode.INPUT_INVALID),
        ({"max_input_pixels": 1048575}, ImageCode.INPUT_INVALID),
        ({"input_formats": ["image/jpeg"]}, ImageCode.INPUT_INVALID),
        # Room for one encoded image, not for the source and its reference.
        (
            {
                "max_input_image_bytes": len(SOURCE),
                "max_request_bytes": 2 * data_url_characters("image/png", len(SOURCE)) - 1,
                "reference_transfer__min_edge_px": 1024,
            },
            ImageCode.INPUT_INVALID,
        ),
        ({"admitted_models__0__operations": ["generation"]}, ImageCode.FORBIDDEN),
        ({"size": "1280x768"}, ImageCode.SIZE_UNSUPPORTED),
    ],
)
def test_openai_image_input_setting_override(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, changes: dict[str, Any], code: ImageCode
) -> None:
    provider = Provider(monkeypatch, reply())
    assert len(SOURCE) == len(REFERENCE)
    (tmp_path / "limited").mkdir()
    (tmp_path / "default").mkdir()
    backend = make(tmp_path / "limited", [EDIT], **changes)
    assert refused(backend, ASK_EDIT).code is code
    assert (provider.requests, spent(backend)) == ([], 0)
    assert run(make(tmp_path / "default", [EDIT]), ASK_EDIT).data == OUTPUT


def test_reference_cap_comes_from_the_profile(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    third = picture(colour=40)
    job = grant(PROMPT, operation="reference_edit", images=(*EDIT_IMAGES, third))
    with pytest.raises(ValueError, match="more references"):
        make(tmp_path, [job])
    provider = Provider(monkeypatch, reply())
    ask = replace(ASK_EDIT, references=(REFERENCE, third))
    run(make(tmp_path, [job], max_reference_images=2), ask)
    assert len(provider.bodies[0]["images"]) == 3


def test_hosted_edit_fits_the_ordered_original_grant_at_the_wire(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    wide = picture(1600, 800, colour=160)
    tall = picture(800, 1600, colour=180)
    job = grant(PROMPT, operation="reference_edit", images=(SOURCE, wide, tall))
    provider = Provider(monkeypatch, reply())
    backend = make(tmp_path, [job], max_reference_images=2, reference_transfer__max_edge_px=64)
    swapped = refused(backend, replace(ASK_EDIT, references=(tall, wide)))
    assert swapped.code is ImageCode.FORBIDDEN
    assert (provider.requests, spent(backend)) == ([], 0)

    result = run(backend, replace(ASK_EDIT, references=(wide, tall)))
    parts = provider.bodies[0]["images"]
    assert len(parts) == 3 and spent(backend) == 1
    sent = [base64.b64decode(part["image_url"].split(",", 1)[1]) for part in parts[1:]]
    records = result.evidence.reference_transfers
    assert [item.original_sha256 for item in records] == [sha(wide), sha(tall)]
    assert [item.transfer_sha256 for item in records] == list(map(sha, sent))
    assert [(item.transfer_width, item.transfer_height) for item in records] == [(64, 32), (32, 64)]


def test_source_canvas_follows_the_source_or_is_refused(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    provider = Provider(monkeypatch, reply(picture(1280, 768)))
    for name, (width, height), code in (
        ("valid", (1280, 768), None),
        ("uneven", (1000, 1000), ImageCode.SIZE_UNSUPPORTED),
        ("small", (512, 512), ImageCode.SIZE_UNSUPPORTED),
    ):
        source = picture(width, height)
        (tmp_path / name).mkdir()
        job = grant(PROMPT, operation="global_edit", images=(source,))
        backend = make(tmp_path / name, [job], edit_canvas="source")
        ask = replace(ASK_GLOBAL, source=source)
        if code is None:
            assert run(backend, ask).evidence.width == width
        else:
            assert (refused(backend, ask).code, spent(backend)) == (code, 0)
    assert [body["size"] for body in provider.bodies] == ["1280x768"]


@pytest.mark.parametrize(
    "source",
    [b"not an image", SOURCE[:200], ANIMATED, picture(kind="GIF"), picture(kind="JPEG")],
    ids=["garbage", "truncated", "animated", "gif", "format-not-listed"],
)
def test_invalid_source_bytes_are_refused(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, source: bytes
) -> None:
    provider = Provider(monkeypatch)
    job = grant(PROMPT, operation="global_edit", images=(source,))
    backend = make(tmp_path, [job])
    assert refused(backend, replace(ASK_GLOBAL, source=source)).code is ImageCode.INPUT_INVALID
    assert (provider.requests, spent(backend)) == ([], 0)


def broken_checksum() -> bytes:
    """A PNG whose pixel data still inflates but no longer matches its chunk checksum."""
    data = bytearray(picture(colour=50))
    start = data.index(b"IDAT")
    end = start + 4 + int.from_bytes(data[start - 4 : start], "big")
    data[end] ^= 1
    return bytes(data)


@pytest.mark.parametrize("position", ["source", "reference"])
@pytest.mark.parametrize(
    "damaged",
    [
        picture(kind="JPEG")[:1024],
        picture(kind="WEBP")[:-8],
        SOURCE[: len(SOURCE) // 2],
        broken_checksum(),
    ],
    ids=["jpeg-pixels", "webp-pixels", "png-pixels", "png-checksum"],
)
def test_input_that_does_not_fully_decode_is_refused_before_the_debit(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, damaged: bytes, position: str
) -> None:
    provider = Provider(monkeypatch)
    source, reference = (damaged, REFERENCE) if position == "source" else (SOURCE, damaged)
    job = grant(PROMPT, operation="reference_edit", images=(source, reference))
    formats = ["image/png", "image/jpeg", "image/webp"]
    backend = make(tmp_path, [job], input_formats=formats)
    error = refused(backend, replace(ASK_EDIT, source=source, references=(reference,)))
    assert (error.code, error.debits) == (ImageCode.INPUT_INVALID, 0)
    assert (provider.requests, spent(backend)) == ([], 0)


@pytest.mark.parametrize("modes", [("L", "RGB"), ("RGB", "L")])
@pytest.mark.parametrize("missing", [0, 1])
def test_budget_counts_every_decoded_input_before_any_decode(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, modes: tuple[str, str], missing: int
) -> None:
    images = tuple(picture(mode=mode) for mode in modes)
    provider = Provider(monkeypatch, reply())
    decoded: list[bytes] = []
    decode = module._decodes_upright

    def recorded(data: bytes) -> bool:
        decoded.append(data)
        return decode(data)

    monkeypatch.setattr(module, "_decodes_upright", recorded)
    peak = OpenAIImageSettings.model_validate(block()).peak_memory_bytes
    # Two requests may be in flight. Each may decode one byte per pixel of L and four of RGB.
    budget = peak + 2 * 1024 * 1024 * (1 + 4) - missing
    job = grant(PROMPT, operation="reference_edit", images=images)
    backend = make(tmp_path, [job], host_memory_budget_bytes=budget)
    ask = replace(ASK_EDIT, source=images[0], references=images[1:])
    if missing:
        error = refused(backend, ask)
        assert (error.code, error.debits) == (ImageCode.MEMORY_BUDGET_EXCEEDED, 0)
        assert (decoded, provider.requests, spent(backend)) == ([], [], 0)
    else:
        assert run(backend, ask).data == OUTPUT
        assert decoded == [*images, OUTPUT]


def test_large_reference_does_not_pass_a_small_validated_budget(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The reviewed case: a 28 kB PNG that decodes to 37.7 MB under a 5 MB budget."""
    provider = Provider(monkeypatch)
    source, reference = picture(1024, 640), picture(3072, 3072)
    job = grant(PROMPT, operation="reference_edit", images=(source, reference))
    backend = make(
        tmp_path,
        [job],
        size="1024x640",
        max_output_pixels=655360,
        max_input_pixels=3072 * 3072,
        max_input_image_bytes=48000,
        max_candidate_bytes=48000,
        max_request_bytes=128000,
        max_response_bytes=128000,
        max_in_flight=1,
        max_queue=0,
        host_memory_budget_bytes=5000000,
    )
    error = refused(backend, replace(ASK_EDIT, source=source, references=(reference,)))
    assert error.code is ImageCode.MEMORY_BUDGET_EXCEEDED
    assert (provider.requests, spent(backend)) == ([], 0)


def test_mask_is_refused_before_any_picture_is_opened(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    provider = Provider(monkeypatch)
    backend = make(tmp_path, [EDIT])

    def opened(*_: Any, **__: Any) -> None:
        raise AssertionError("a picture was opened")

    monkeypatch.setattr(Image, "open", opened)
    error = refused(backend, replace(ASK_EDIT, mask=picture(3072, 3072)))
    assert error.code is ImageCode.UNSUPPORTED and provider.requests == []


@pytest.mark.parametrize(
    ("kind", "mode", "save", "pixel"),
    [
        ("PNG", "1", {}, 1),
        ("PNG", "L", {}, 1),
        ("PNG", "P", {}, 1),
        ("PNG", "I;16", {}, 2),
        ("PNG", "LA", {}, 4),
        ("PNG", "RGB", {}, 4),
        ("PNG", "RGBA", {}, 4),
        ("JPEG", "L", {}, 1),
        ("JPEG", "RGB", {}, 4),
        ("JPEG", "RGB", {"progressive": True}, 10),
        ("JPEG", "CMYK", {"progressive": True}, 12),
        ("WEBP", "RGB", {}, 16),
        ("WEBP", "RGBA", {"lossless": True}, 16),
        ("WEBP", "RGBA", {}, 16),
        ("WEBP", "RGB", {"exif": b"Exif\0\0"}, 16),
    ],
)
def test_decoded_size_comes_from_the_header(
    monkeypatch: pytest.MonkeyPatch, kind: str, mode: str, save: dict[str, Any], pixel: int
) -> None:
    encoded = io.BytesIO()
    picture_ = Image.new(mode, (301, 173))
    if mode == "RGBA":
        picture_.putpixel((0, 0), (9, 9, 9, 9))
    picture_.save(encoded, format=kind, **save)
    data = encoded.getvalue()

    def decoded(*_: Any) -> None:
        raise AssertionError("pixels were decoded")

    monkeypatch.setattr(Image.Image, "load", decoded)
    if kind == "WEBP":
        # Merely opening a WebP allocates its canvases.
        monkeypatch.setattr(Image, "open", decoded)
    extra = len(data) if kind == "WEBP" else 0
    assert module._decoded_bytes(data) == 301 * 173 * pixel + extra


def test_every_multi_scan_jpeg_counts_its_coefficients() -> None:
    """A sequential file can have one scan per component. Pillow writes none, so one is made."""
    plain = picture(301, 173, "JPEG")
    start = plain.index(b"\xff\xda")
    length = int.from_bytes(plain[start + 2 : start + 4], "big")
    scan = b"\xff\xda\x00\x08\x01\x01\x00\x00\x3f\x00"
    separate = plain[:start] + scan + plain[start + 2 + length :]
    with Image.open(io.BytesIO(separate)) as opened:
        assert not opened.info.get("progressive")
    pixels = 301 * 173
    assert module._decoded_bytes(plain) == pixels * 4
    assert module._decoded_bytes(separate) == pixels * 10
    # A later scan or an unreadable start counts the same way.
    assert module._decoded_bytes(plain[:-2] + scan + plain[-2:]) == pixels * 10
    assert module._may_have_more_scans(b"\xff\xd8junk", 3)


@pytest.mark.parametrize("orientation_policy", ["preserve_bytes", "upright"])
def test_editor_orientation_keeps_the_registered_original(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, orientation_policy: str
) -> None:
    exif = Image.Exif()
    exif[274] = 6
    source = picture(kind="JPEG", exif=exif)
    provider = Provider(monkeypatch, reply())
    job = grant(PROMPT, operation="global_edit", images=(source,))
    backend = make(
        tmp_path,
        [job],
        input_formats=["image/jpeg", "image/png"],
        edit_source_orientation=orientation_policy,
    )
    candidate = run(backend, replace(ASK_GLOBAL, source=source))
    (sent,) = json.loads(provider.requests[0].content)["images"]
    actual = base64.b64decode(sent["image_url"].split(",", 1)[1])
    evidence = candidate.evidence.source_orientation
    assert evidence is not None
    assert (evidence.original_sha256, evidence.sent_sha256) == (sha(source), sha(actual))
    assert evidence.original_size == evidence.sent_size == (1024, 1024)
    if orientation_policy == "preserve_bytes":
        assert actual == source
        assert evidence.transform == "none"
    else:
        assert actual != source
        assert evidence.transform == "exif_transpose_png"
        with Image.open(io.BytesIO(actual)) as opened:
            assert not opened.getexif()


def test_timeouts_come_from_the_profile(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    provider = Provider(monkeypatch, reply())
    run(make(tmp_path, [GENERATE], connect_timeout_seconds=3.0, request_timeout_seconds=7.0))
    limits = provider.requests[0].extensions["timeout"]
    assert limits["connect"] == 3.0 and 6.0 < limits["read"] <= 7.0


@pytest.mark.parametrize("by_caller", [False, True])
def test_deadline_ends_an_ambiguous_send(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, by_caller: bool
) -> None:
    async def hang(_: httpx2.Request) -> Any:
        await asyncio.Event().wait()

    provider = Provider(monkeypatch, hang)
    names = ("deadline_seconds", "request_timeout_seconds", "connect_timeout_seconds")
    short: dict[str, Any] = dict.fromkeys(names, 1.0)
    backend = make(tmp_path, [GENERATE], max_retries=1, **({} if by_caller else short))
    error = refused(backend, timeout=1.0 if by_caller else None)
    assert (error.code, error.dispatched, error.debits) == (ImageCode.TIMED_OUT, True, 1)
    # An ambiguous send may have been billed, so it is never repeated.
    assert (len(provider.requests), spent(backend)) == (1, 1)
    assert outcomes(backend) == ["timed_out"] and provider.closed == 1


# Provider refusals


@pytest.mark.parametrize(
    ("sample", "code"),
    [
        (refusal(400, code="moderation_blocked"), ImageCode.MODERATION_BLOCKED),
        (refusal(400, param="size", type="invalid_request_error"), ImageCode.SIZE_REJECTED),
        (refusal(400, type="image_generation_user_error"), ImageCode.REQUEST_REJECTED),
        (refusal(401), ImageCode.CREDENTIAL_REJECTED),
        (refusal(403, code="needs_check"), ImageCode.VERIFICATION_REQUIRED),
        (refusal(403), ImageCode.PERMISSION_DENIED),
        (refusal(404, code="model_not_found"), ImageCode.MODEL_UNAVAILABLE),
        (refusal(429), ImageCode.RATE_LIMITED),
        (refusal(429, code="some_quota_code"), ImageCode.RATE_LIMITED),
        (refusal(429, code="insufficient_quota"), ImageCode.QUOTA_EXHAUSTED),
        (refusal(429, type="insufficient_quota"), ImageCode.QUOTA_EXHAUSTED),
        # Contradictory fields: the terminal reading wins, so nothing is paid twice.
        (
            refusal(429, code="rate_limit_exceeded", type="insufficient_quota"),
            ImageCode.QUOTA_EXHAUSTED,
        ),
        (refusal(500), ImageCode.PROVIDER_FAILED),
        (httpx2.ConnectError("refused"), ImageCode.PROVIDER_FAILED),
        (httpx2.ReadTimeout("late"), ImageCode.TIMED_OUT),
    ],
)
def test_provider_refusal_is_typed_debited_and_not_repeated(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, sample: Any, code: ImageCode
) -> None:
    provider = Provider(monkeypatch, sample)
    backend = make(tmp_path, [GENERATE], max_retries=1, verification_error_codes=["needs_check"])
    error = refused(backend)
    assert (error.code, error.debits, error.dispatched) == (code, 1, True)
    assert (len(provider.requests), spent(backend), provider.closed) == (1, 1, 1)
    assert outcomes(backend) == [code.value]


def test_verification_code_is_a_profile_value() -> None:
    error = read_error(json.dumps(refusal(403, code="needs_check")[1]).encode())
    assert classify_rejection(403, error, ["needs_check"]) is ImageCode.VERIFICATION_REQUIRED
    assert classify_rejection(403, error, []) is ImageCode.PERMISSION_DENIED


@given(
    st.binary(max_size=200)
    | st.recursive(st.none() | st.text(), st.lists).map(
        lambda value: json.dumps({"error": {"code": value, "type": value}}).encode()
    )
)
def test_error_body_never_yields_free_text(raw: bytes) -> None:
    for value in read_error(raw).values():
        assert value is None or (len(value) <= 64 and value.isascii() and " " not in value)


@pytest.mark.parametrize("name", ["type", "code", "param"])
@pytest.mark.parametrize(
    "echo",
    [
        DUMMY,
        DUMMY.upper(),
        DUMMY[:12],
        DUMMY[-12:],
        f"key.{DUMMY}",
        "sk-proj-abc",
        # Inside a longer word: at its start, in its middle and at its end.
        f"{DUMMY[1:]}zz",
        f"zz{DUMMY[1:]}zz",
        f"zz{DUMMY[1:]}",
        f"zz{DUMMY[9:17]}zz",
    ],
)
def test_error_field_that_echoes_a_credential_is_dropped(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, name: str, echo: str
) -> None:
    others = {"type", "code", "param"} - {name}
    Provider(monkeypatch, refusal(400, **{name: echo}, **dict.fromkeys(others, "safe_value")))
    error = refused(make(tmp_path, [GENERATE]))
    assert error.code is ImageCode.REQUEST_REJECTED and error.diagnostic is not None
    fields = asdict(error.diagnostic)
    assert echo not in fields.values() and fields[f"error_{name}"] is None
    assert [fields[f"error_{other}"] for other in others] == ["safe_value"] * 2


def test_fragment_length_comes_from_the_profile(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    echo = f"zz{DUMMY[:7]}zz"
    for length, kept in ((8, echo), (7, None)):
        Provider(monkeypatch, refusal(400, code=echo))
        (tmp_path / str(length)).mkdir()
        backend = make(tmp_path / str(length), [GENERATE], credential_fragment_min_chars=length)
        diagnostic = refused(backend).diagnostic
        assert diagnostic is not None and diagnostic.error_code == kept


KEY_CHARACTERS = st.characters(min_codepoint=33, max_codepoint=126)


@given(st.text(KEY_CHARACTERS, min_size=1, max_size=40), st.integers(1, 50), st.data())
def test_no_long_enough_part_of_a_key_passes_the_screen(
    key: str, minimum: int, data: st.DataObject
) -> None:
    """The invariant, for any key: a part of the minimum length is found wherever it stands."""
    size = data.draw(st.integers(min(minimum, len(key)), len(key)))
    start = data.draw(st.integers(0, len(key) - size))
    around = st.text(max_size=20)
    before, after = data.draw(around), data.draw(around)
    text = before + key[start : start + size] + after
    screen = module._Screen(key, minimum)
    assert screen.in_text(text) and screen.clean(text) is None
    assert screen.in_bytes(text.encode("utf-8", "replace"))
    assert screen.in_bytes(
        b"\xff" * (module._SCAN_STEP - size // 2) + text.encode(errors="replace")
    )
    assert screen.in_bytes(text.encode("utf-16", "replace"))


@given(st.text(st.sampled_from("0123456789 .,:"), max_size=60))
def test_text_without_a_part_of_the_key_passes_the_screen(text: str) -> None:
    screen = module._Screen(DUMMY, 8)
    assert screen.clean(text) == text and not screen.in_bytes(text.encode())
    assert DUMMY not in repr(screen)


def with_metadata(text: str, **options: Any) -> bytes:
    notes = PngInfo()
    notes.add_text("note", text, **options)
    return picture(pnginfo=notes)


def png_chunk(kind: bytes, body: bytes) -> bytes:
    """A small PNG with one extra chunk, its checksum included, before the pixel data."""
    data = picture(16, 16)
    at = data.index(b"IDAT") - 4
    chunk = len(body).to_bytes(4, "big") + kind + body
    return data[:at] + chunk + zlib.crc32(kind + body).to_bytes(4, "big") + data[at:]


def jpeg_segment(marker: int, body: bytes) -> bytes:
    data = picture(16, 16, "JPEG")
    return data[:2] + bytes([0xFF, marker]) + (len(body) + 2).to_bytes(2, "big") + body + data[2:]


def exif(text: bytes) -> bytes:
    block = Image.Exif()
    block[270] = text.decode("latin-1")
    return block.tobytes()


# Every place of an accepted output format that carries text, plain or packed.
CARRIERS: dict[str, Any] = {
    "png-tEXt": lambda t: png_chunk(b"tEXt", b"note\0" + t),
    "png-tEXt-keyword": lambda t: png_chunk(b"tEXt", t + b"\0note"),
    "png-zTXt": lambda t: png_chunk(b"zTXt", b"note\0\0" + zlib.compress(t)),
    "png-iTXt": lambda t: png_chunk(b"iTXt", b"note\0\0\0en\0\0" + t),
    "png-iTXt-packed": lambda t: png_chunk(b"iTXt", b"note\0\1\0en\0\0" + zlib.compress(t)),
    "png-iTXt-title": lambda t: png_chunk(
        b"iTXt", b"note\0\1\0en\0" + t + b"\0" + zlib.compress(b"")
    ),
    "png-iCCP": lambda t: png_chunk(b"iCCP", b"icc\0\0" + zlib.compress(t)),
    "png-eXIf": lambda t: png_chunk(b"eXIf", exif(t)[6:]),
    "png-hex-profile": lambda t: png_chunk(
        b"zTXt",
        b"Raw profile type iptc\0\0"
        + zlib.compress(
            b"\niptc\n %d\n" % len(t) + t.hex().encode()[:20] + b"\n" + t.hex().encode()[20:]
        ),
    ),
    "png-unknown-chunk": lambda t: png_chunk(b"prVt", t),
    "png-after-the-end": lambda t: picture(16, 16) + t,
    "jpeg-comment": lambda t: jpeg_segment(0xFE, t),
    "jpeg-exif": lambda t: jpeg_segment(0xE1, exif(t)),
    "jpeg-xmp": lambda t: jpeg_segment(0xE1, b"http://ns.adobe.com/xap/1.0/\0" + t),
    "jpeg-iptc": lambda t: jpeg_segment(0xED, b"Photoshop 3.0\0" + t),
    "jpeg-icc": lambda t: jpeg_segment(0xE2, b"ICC_PROFILE\0\1\1" + t),
    "webp-exif": lambda t: picture(16, 16, "WEBP", exif=exif(t)),
    "webp-xmp": lambda t: picture(16, 16, "WEBP", xmp=t),
    "webp-icc": lambda t: picture(16, 16, "WEBP", icc_profile=t),
}


@pytest.mark.parametrize("carrier", CARRIERS)
def test_every_text_carrier_of_a_picture_is_searched(carrier: str) -> None:
    screen = module._Screen(DUMMY, 8)
    part = DUMMY[5:17].encode()
    for text in (DUMMY.encode(), b"zz" + part, b"zz" + part + b"zz", part + b"zz", part.upper()):
        assert screen.in_picture(CARRIERS[carrier](text))
    clean = CARRIERS[carrier](b"painted by a harmless model")
    assert not screen.in_picture(clean)
    # The builder really makes a picture, so the case is one a provider could send.
    with Image.open(io.BytesIO(clean)) as opened:
        opened.load()


@pytest.mark.parametrize("carrier", ["png-iTXt-packed", "png-zTXt", "jpeg-xmp", "webp-xmp"])
def test_disguised_text_in_a_picture_is_found(carrier: str) -> None:
    split = "\u200b".join(DUMMY).encode()
    assert module._Screen(DUMMY, 8).in_picture(CARRIERS[carrier](split))
    assert module._Screen(DUMMY, 8).in_picture(CARRIERS[carrier](DUMMY.encode("utf-16-le")))


@pytest.mark.parametrize(
    "packed",
    [
        zlib.compress(b"x" * 90)[:-6],
        b"not zlib",
        zlib.compress(b"x") + zlib.compress(DUMMY.encode()),
        zlib.compress(b"x" * (module._MAX_METADATA_BYTES + 1)),
    ],
    ids=["cut", "damaged", "second-stream", "too-long"],
)
def test_metadata_that_cannot_be_read_is_never_clean(packed: bytes) -> None:
    data = png_chunk(b"zTXt", b"note\0\0" + packed)
    screen = module._Screen(DUMMY, 8)
    with pytest.raises(ValueError, match="picture metadata"):
        screen.in_picture(data)
    assert module._storable_reply(json.dumps(reply(data)).encode(), screen) is None


@pytest.mark.parametrize("wrap", ["{}", "data:image/png;base64,{}", " {}\n"])
def test_a_small_refused_picture_is_searched_before_the_reply_is_kept(wrap: str) -> None:
    screen = module._Screen(DUMMY, 8)
    for text, kept in ((DUMMY[3:15], False), ("harmless words", True)):
        data = CARRIERS["png-zTXt"](text.encode())
        for encode in (base64.b64encode, base64.urlsafe_b64encode):
            raw = json.dumps(reply(item={"b64_json": wrap.format(encode(data).decode())})).encode()
            assert (module._storable_reply(raw, screen) == raw) is kept


@pytest.mark.parametrize(
    ("kind", "save"),
    [
        ("png", {"pnginfo": "packed"}),
        ("jpeg", {"comment": f"zz{DUMMY[4:14]}zz"}),
        ("webp", {"xmp": f"zz{DUMMY[4:14]}zz".encode()}),
    ],
    ids=["png", "jpeg", "webp"],
)
def test_candidate_with_the_credential_is_refused_by_name(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, kind: str, save: dict[str, Any]
) -> None:
    data = (
        with_metadata(f"zz{DUMMY[4:14]}zz", zip=True)
        if kind == "png"
        else picture(kind=kind.upper(), **save)
    )
    provider = Provider(monkeypatch, reply(data))
    compression = None if kind == "png" else 80
    backend = make(tmp_path, [GENERATE], output_format=kind, output_compression=compression)
    error = refused(backend)
    # The image was made and paid for, so its debit stays.
    assert (error.code, error.debits, error.raw_reply) == (ImageCode.CREDENTIAL_IN_IMAGE, 1, None)
    assert len(provider.requests) == spent(backend) == 1
    assert outcomes(backend) == ["credential_in_image"]


def test_candidate_with_harmless_metadata_is_delivered(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    data = with_metadata("painted by a harmless model", zip=True)
    Provider(monkeypatch, reply(data))
    assert run(make(tmp_path, [GENERATE])).data == data


def test_token_count_that_spells_a_part_of_the_key_is_dropped(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(SecretLoader, "load", lambda *_: SimpleNamespace(value="k-90817263-z"))
    Provider(monkeypatch, reply(usage={"input_tokens": 90817263, "output_tokens": 800}))
    assert run(make(tmp_path, [GENERATE])).evidence.usage == {"output_tokens": 800}


def test_oversized_or_compressed_error_body_is_bounded(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    huge = {"error": {"code": "moderation_blocked", "message": "x" * module.MAX_ERROR_BYTES}}
    zipped = httpx2.Response(
        200, content=gzip.compress(b"{}"), headers={"content-encoding": "gzip"}
    )
    for name, sample, code in (
        ("huge", (400, huge), ImageCode.REQUEST_REJECTED),
        ("zipped", zipped, ImageCode.RESPONSE_INVALID),
    ):
        Provider(monkeypatch, sample)
        (tmp_path / name).mkdir()
        assert refused(make(tmp_path / name, [GENERATE])).code is code


# Reply validation


def corrupt() -> bytes:
    data = picture(colour=77)
    return data[: len(data) // 2]


@pytest.mark.parametrize(
    "sample",
    [
        reply(model="gpt-image-2.6-sunburst"),
        reply(model=7),
        reply(size="1536x1024"),
        reply(quality="high"),
        reply(output_format="webp"),
        reply(background="transparent"),
        reply() | {"data": []},
        reply() | {"data": reply()["data"] * 2},
        reply(item={"url": "https://evil.test/a.png"}),
        reply(item={"b64_json": "%%%"}),
        reply(item={"b64_json": None}),
        reply(item={"revised_prompt": 5}),
        reply(picture(1536, 1024)),
        reply(picture(kind="WEBP")),
        reply(corrupt()),
        reply(ANIMATED),
        [],
    ],
)
def test_openai_image_bounds_decoding(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, sample: Any
) -> None:
    Provider(monkeypatch, sample)
    backend = make(tmp_path, [GENERATE])
    error = refused(backend)
    assert (error.code, error.debits) == (ImageCode.RESPONSE_INVALID, 1)
    # The paid reply is kept for inspection and is never presented as a candidate.
    assert error.raw_reply is not None and json.loads(error.raw_reply) == sample
    assert outcomes(backend) == ["response_invalid"]


@pytest.mark.parametrize(
    "content", [b"{", b'{"data": [], "data": []}', b'{"a":' + b"[" * 5000, b"\xff"]
)
def test_malformed_reply_is_refused(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, content: bytes
) -> None:
    Provider(monkeypatch, httpx2.Response(200, content=content))
    assert refused(make(tmp_path, [GENERATE])).code is ImageCode.RESPONSE_INVALID


def test_reply_limits_come_from_the_profile(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    encoded = 4 * ((len(OUTPUT) + 2) // 3)
    for name, changes in (
        ("candidate", {"max_candidate_bytes": len(OUTPUT) - 1}),
        ("response", {"max_candidate_bytes": len(OUTPUT), "max_response_bytes": encoded}),
    ):
        Provider(monkeypatch, reply())
        (tmp_path / name).mkdir()
        assert refused(make(tmp_path / name, [GENERATE], **changes)).code is (
            ImageCode.RESPONSE_INVALID
        )
    Provider(monkeypatch, reply())
    (tmp_path / "exact").mkdir()
    exact = make(tmp_path / "exact", [GENERATE], max_candidate_bytes=len(OUTPUT))
    assert run(exact).data == OUTPUT


def test_registered_snapshot_is_accepted_and_an_unknown_one_is_named(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    snapshot = "gpt-image-2.6-flare-2026-12-01"
    Provider(monkeypatch, reply(model=snapshot), reply(model=snapshot))
    for name in ("unknown", "known"):
        (tmp_path / name).mkdir()
    error = refused(make(tmp_path / "unknown", [GENERATE]))
    assert error.diagnostic is not None and error.diagnostic.reported_model == snapshot
    known = make(tmp_path / "known", [GENERATE], admitted_models__0__reported_model_ids=[snapshot])
    assert run(known).evidence.reported_model == snapshot


def test_revised_prompt_is_kept_as_a_digest(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    Provider(monkeypatch, reply(item={"revised_prompt": "another text"}))
    evidence = run(make(tmp_path, [GENERATE])).evidence
    assert evidence.revised_prompt_sha256 == sha("another text")
    assert "another text" not in repr(evidence)


# Spend, retries, concurrency and lifecycle


LIMITED = refusal(429, code="rate_limit_exceeded")


def test_openai_image_debits_one_per_wire_image(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    backend = make(tmp_path, [GENERATE])
    seen: list[int] = []

    async def look(_: httpx2.Request) -> dict[str, Any]:
        seen.append(spent(backend))
        return reply()

    provider = Provider(monkeypatch, look)
    run(backend)
    # The debit is already committed when the bytes reach the transport.
    assert seen == [1] and provider.bodies[0]["n"] == 1
    assert refused(backend).code is ImageCode.ALREADY_ATTEMPTED
    assert (len(provider.requests), spent(backend)) == (1, 1)


def test_openai_image_counts_app_retries(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    provider = Provider(monkeypatch, LIMITED, reply())
    backend = make(tmp_path, [GENERATE], max_retries=1, retry_delay_seconds=0.01)
    result = run(backend)
    assert (result.evidence.debits, spent(backend), len(provider.requests)) == (2, 2, 2)
    assert outcomes(backend) == ["rate_limited", "completed"]
    assert provider.closed == 2


def test_retry_stops_at_the_configured_count(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    for retries in (0, 1):
        provider = Provider(monkeypatch, LIMITED, LIMITED, reply())
        (tmp_path / str(retries)).mkdir()
        backend = make(
            tmp_path / str(retries), [GENERATE], max_retries=retries, retry_delay_seconds=0.01
        )
        error = refused(backend)
        assert (error.code, error.debits) == (ImageCode.RATE_LIMITED, retries + 1)
        assert len(provider.requests) == spent(backend) == retries + 1


@pytest.mark.parametrize(
    ("changes", "advice", "sends"),
    [
        ({"retry_delay_seconds": 0.3}, {}, 2),
        ({"retry_delay_seconds": 0.01}, {"retry-after-ms": "300"}, 2),
        ({"retry_delay_seconds": 0.01, "max_retry_after_seconds": 0.2}, {"retry-after": "1"}, 1),
        ({"retry_delay_seconds": 0.01}, {"retry-after": "soon"}, 1),
    ],
    ids=["own-delay", "advice", "advice-above-limit", "unreadable-advice"],
)
def test_retry_wait_follows_profile_and_advice(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    changes: dict[str, float],
    advice: dict[str, str],
    sends: int,
) -> None:
    provider = Provider(monkeypatch, (*LIMITED, advice), reply())
    backend = make(tmp_path, [GENERATE], max_retries=1, **changes)
    started = time.monotonic()
    if sends == 1:
        assert refused(backend).code is ImageCode.RATE_LIMITED
    else:
        run(backend)
        assert time.monotonic() - started >= 0.29
    assert len(provider.requests) == spent(backend) == sends


def test_retry_that_cannot_meet_the_deadline_is_not_paid(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    provider = Provider(monkeypatch, LIMITED, reply())
    backend = make(tmp_path, [GENERATE], max_retries=1, retry_delay_seconds=29.0)
    assert refused(backend, timeout=20.0).code is ImageCode.RATE_LIMITED
    assert len(provider.requests) == spent(backend) == 1


def test_openai_image_concurrent_last_credit(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    jobs = [grant(f"{PROMPT} {n}", f"job-{n}") for n in range(2)]
    provider = Provider(monkeypatch, reply(), reply())
    backend = make(tmp_path, [GENERATE, *jobs], window__max_calls=3)

    async def both() -> list[Any]:
        backend.ledger.debit(
            "earlier",
            backend.ledger.jobs["generate", sha(PROMPT)],
            ordinal=0,
            request_sha256="1" * 64,
            deadline=float("inf"),
        )
        backend.ledger.debit(
            "earlier-2",
            backend.ledger.jobs["generate", sha(PROMPT)],
            ordinal=1,
            request_sha256="1" * 64,
            deadline=float("inf"),
        )
        asks = [replace(ASK, job_id=f"job-{n}", prompt=f"{PROMPT} {n}") for n in range(2)]
        return await asyncio.gather(*(backend.run(a) for a in asks), return_exceptions=True)

    results = asyncio.run(both())
    errors = [r for r in results if isinstance(r, OpenAIImageError)]
    assert [e.code for e in errors] == [ImageCode.WINDOW_EXHAUSTED]
    assert (len(provider.requests), backend.ledger.remaining()) == (1, 0)


def test_openai_image_parent_cap_covers_the_linked_edit(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    edit = grant(
        "make it blue", "job-b", operation="global_edit", parent_id="job-a", images=(SOURCE,)
    )
    provider = Provider(monkeypatch, LIMITED, reply(), reply())
    backend = make(tmp_path, [GENERATE, edit], max_retries=1, retry_delay_seconds=0.01)
    run(backend)
    ask = replace(ASK_GLOBAL, job_id="job-b", prompt="make it blue")
    error = refused(backend, ask)
    assert (error.code, error.debits, error.dispatched) == (ImageCode.JOB_CAP_EXHAUSTED, 0, False)
    assert len(provider.requests) == spent(backend) == 2


def test_openai_image_requests_overlap(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    jobs = [grant(f"{PROMPT} {n}", f"job-{n}") for n in range(5)]
    asks = [replace(ASK, job_id=f"job-{n}", prompt=f"{PROMPT} {n}") for n in range(5)]
    active = peak = 0

    async def drive() -> list[Any]:
        both = asyncio.Event()

        async def meet(_: httpx2.Request) -> dict[str, Any]:
            nonlocal active, peak
            active += 1
            peak = max(peak, active)
            if active == 2:
                both.set()
            await asyncio.wait_for(both.wait(), 30)
            active -= 1
            return reply()

        Provider(monkeypatch, *[meet] * 5)
        return await asyncio.gather(*(backend.run(ask) for ask in asks), return_exceptions=True)

    backend = make(tmp_path, jobs)
    results = asyncio.run(drive())
    # Two in flight and two queued are the profile's limits. The fifth is refused at once.
    assert peak == 2
    assert [r.code for r in results if isinstance(r, OpenAIImageError)] == [ImageCode.BUSY]
    assert spent(backend) == 4


def test_concurrency_limits_come_from_the_profile(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    jobs = [grant(f"{PROMPT} {n}", f"job-{n}") for n in range(2)]
    asks = [replace(ASK, job_id=f"job-{n}", prompt=f"{PROMPT} {n}") for n in range(2)]
    provider = Provider(monkeypatch, reply())
    backend = make(tmp_path, jobs, max_in_flight=1, max_queue=0)

    async def both() -> list[Any]:
        return await asyncio.gather(*(backend.run(ask) for ask in asks), return_exceptions=True)

    codes = [r.code for r in asyncio.run(both()) if isinstance(r, OpenAIImageError)]
    assert codes == [ImageCode.BUSY] and len(provider.requests) == 1


@pytest.mark.parametrize("stage", ["queued", "debit", "reply"])
def test_openai_image_closes_owned_transport(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, stage: str
) -> None:
    backend = make(tmp_path, [GENERATE], max_in_flight=1)

    async def drive() -> Provider:
        reached = asyncio.Event()
        loop = asyncio.get_running_loop()

        async def hang(_: httpx2.Request) -> Any:
            reached.set()
            await asyncio.Event().wait()

        provider = Provider(monkeypatch, hang)
        if stage == "queued":
            await backend._slots.acquire()
            loop.call_soon(reached.set)
        if stage == "debit":
            debit = backend.ledger.debit

            def slow(*args: Any, **kwargs: Any) -> None:
                loop.call_soon_threadsafe(reached.set)
                time.sleep(0.2)
                debit(*args, **kwargs)

            monkeypatch.setattr(backend.ledger, "debit", slow)
        task = asyncio.create_task(backend.run(ASK))
        await asyncio.wait_for(reached.wait(), 30)
        await asyncio.sleep(0)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
        if stage == "queued":
            backend._slots.release()
        assert backend._slots.idle
        return provider

    provider = asyncio.run(drive())
    # Cancelled before the debit is committed: free. Cancelled after the handoff: spent.
    calls, opened = {"queued": (0, 0), "debit": (0, 1), "reply": (1, 1)}[stage]
    assert spent(backend) == len(provider.requests) == calls
    assert outcomes(backend) == ["cancelled"] * calls
    assert provider.closed == opened


@pytest.mark.parametrize("committed", [False, True])
def test_deadline_that_ends_during_the_debit_sends_nothing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, committed: bool
) -> None:
    provider = Provider(monkeypatch)
    backend = make(tmp_path, [GENERATE])
    debit = backend.ledger.debit

    def slow(*args: Any, **kwargs: Any) -> None:
        if committed:
            debit(*args, **kwargs)
        time.sleep(1.2)
        if not committed:
            debit(*args, **kwargs)

    monkeypatch.setattr(backend.ledger, "debit", slow)
    error = refused(backend, timeout=1.0)
    # A debit is never returned, so only a deadline that ends inside the commit itself costs one.
    assert (error.code, error.debits, error.dispatched) == (ImageCode.TIMED_OUT, committed, False)
    assert (provider.requests, spent(backend)) == ([], committed)


def test_debit_is_refused_when_no_time_is_left_under_the_lock(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    provider = Provider(monkeypatch)
    backend = make(tmp_path, [GENERATE])
    debit = backend.ledger.debit

    def late(*args: Any, **kwargs: Any) -> None:
        # Only the adapter's clock moves, so neither the event loop nor the ledger can refuse.
        clock = SimpleNamespace(monotonic=lambda: kwargs["deadline"] + 1.0)
        monkeypatch.setattr(module, "time", clock)
        debit(*args, **kwargs)

    monkeypatch.setattr(backend.ledger, "debit", late)
    error = refused(backend)
    assert (error.code, error.debits, error.dispatched) == (ImageCode.TIMED_OUT, 0, False)
    assert (provider.requests, spent(backend)) == ([], 0)


@pytest.mark.parametrize("stage", ["validation", "settlement-wait", "settled"])
def test_candidate_later_than_the_deadline_is_a_timeout(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, stage: str
) -> None:
    provider = Provider(monkeypatch, reply())
    backend = make(tmp_path, [GENERATE])
    target, name = {
        "validation": (backend, "_read_candidate"),
        "settlement-wait": (backend.ledger, "close_attempt"),
        "settled": (backend.ledger, "close_attempt"),
    }[stage]
    original = getattr(target, name)

    def slow(*args: Any, **kwargs: Any) -> Any:
        if stage == "settled":
            result = original(*args, **kwargs)
            time.sleep(2.0)
            return result
        time.sleep(2.0)
        return original(*args, **kwargs)

    monkeypatch.setattr(target, name, slow)
    error = refused(backend, timeout=2.0)
    assert (error.code, error.debits, error.dispatched) == (ImageCode.TIMED_OUT, 1, True)
    assert len(provider.requests) == spent(backend) == 1
    # The paid reply stays available as evidence. It is not presented as a candidate.
    assert error.raw_reply is not None and json.loads(error.raw_reply) == reply()
    assert outcomes(backend) == ["completed" if stage == "settled" else "timed_out"]


# Composition


def runtime(root: Path, jobs: list[dict[str, Any]], **changes: Any) -> dict[str, Any]:
    raw = vlm_profile()
    raw["openai_image"] = approve(root, block(**changes), jobs).model_dump(mode="json")
    return raw


def test_openai_image_binds_credential_and_model(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, key_double: list[str]
) -> None:
    Provider(monkeypatch, reply())
    raw = runtime(tmp_path, [GENERATE], model_id="gpt-image-2.6-sunburst")
    raw["openai_vlm"]["api_key_file"] = ".secrets/another-openai.key"
    backend = OpenAIImageBackend.from_settings(
        RuntimeSettings.model_validate(raw), ProjectPaths(tmp_path)
    )
    assert run(backend).evidence.requested_model == "gpt-image-2.6-sunburst"
    assert key_double == [".secrets/another-openai.key"]


@pytest.mark.parametrize(
    ("case", "code"),
    [
        ("absent", ImageCode.DISABLED),
        ("disabled", ImageCode.DISABLED),
        ("no-key-block", ImageCode.SETUP_REFUSED),
        ("compatible-server-key", ImageCode.SETUP_REFUSED),
        ("shared-ledger", ImageCode.SETUP_REFUSED),
        ("unpinned", ImageCode.SETUP_REFUSED),
    ],
)
def test_composition_refuses_without_a_ledger(tmp_path: Path, case: str, code: ImageCode) -> None:
    raw = runtime(tmp_path, [GENERATE])
    settings = RuntimeSettings.model_validate(raw)
    image, vlm = settings.openai_image, settings.openai_vlm
    assert image is not None and vlm is not None
    cases: dict[str, dict[str, Any]] = {
        "absent": {"openai_image": None},
        "disabled": {"openai_image": image.model_copy(update={"mode": "disabled"})},
        "no-key-block": {"openai_vlm": None},
        "compatible-server-key": {
            "openai_vlm": vlm.model_copy(update={"base_url": "https://compatible.test/v1"})
        },
        "shared-ledger": {
            "openai_vlm": vlm.model_copy(
                update={"ledger": vlm.ledger.model_copy(update={"path": image.ledger.path})}
            )
        },
        "unpinned": {
            "openai_image": image.model_copy(
                update={"window": image.window.model_copy(update={"job_manifest_sha256": "0" * 64})}
            )
        },
    }
    changed = settings.model_copy(update=cases[case])
    with pytest.raises(OpenAIImageError) as caught:
        OpenAIImageBackend.from_settings(changed, ProjectPaths(tmp_path))
    assert caught.value.code is code
    assert not (tmp_path / image.ledger.path).exists()


def test_cloud_policy_is_required(tmp_path: Path) -> None:
    settings = RuntimeSettings.model_validate(runtime(tmp_path, [GENERATE]))
    policy = settings.policy.model_copy(update={"allow_cloud": False})
    with pytest.raises(OpenAIImageError) as caught:
        OpenAIImageBackend.from_settings(
            settings.model_copy(update={"policy": policy}), ProjectPaths(tmp_path)
        )
    assert caught.value.code is ImageCode.FORBIDDEN


# Smoke command


def smoke_project(root: Path, **changes: Any) -> list[str]:
    raw = vlm_profile()
    raw["openai_image"] = block(artifact_dir="runs/image-smoke", **changes)
    (root / "configs").mkdir()
    (root / "configs/smoke.yaml").write_text(yaml.safe_dump(raw), encoding="utf-8")
    return ["--project-root", str(root), "--config", "configs/smoke.yaml"]


def pin_draft(root: Path, printed: dict[str, str]) -> None:
    """What the lead does by hand: copy the reviewed draft and pin its digest."""
    path = root / "configs/smoke.yaml"
    raw = yaml.safe_load(path.read_text(encoding="utf-8"))
    window = raw["openai_image"]["window"]
    window["job_manifest_sha256"] = printed["job_manifest_sha256"]
    target = root / window["job_manifest_path"]
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(Path(printed["manifest"]).read_bytes())
    path.write_text(yaml.safe_dump(raw), encoding="utf-8")


def test_smoke_command_drafts_then_sends_registered_jobs(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    provider = Provider(monkeypatch, reply(), reply(model="unregistered"))
    where = smoke_project(tmp_path)
    prompts = ["--generation-prompt", "a cup", "--edit-prompt", "make it orange"]
    assert main(["draft", *where, *prompts]) == 0
    pin_draft(tmp_path, json.loads(capsys.readouterr().out))
    send = ["send", *where, "--decision", "1159", "--confirm-live", "--step"]
    assert main([*send, "generation", "--prompt", "a cup"]) == 0
    first = json.loads(capsys.readouterr().out)
    assert (first["code"], first["remaining_before"], first["remaining_after"]) == (
        "completed",
        30,
        29,
    )
    assert Path(first["output"]).read_bytes() == OUTPUT
    assert main([*send, "reference_edit", "--prompt", "make it orange"]) == 1
    second = json.loads(capsys.readouterr().out)
    assert second["code"] == "response_invalid" and second["remaining_after"] == 28
    assert second["diagnostic"]["reported_model"] == "unregistered"
    assert second["output"].endswith("unverified-reply.json")
    assert [len(body.get("images", ())) for body in provider.bodies] == [0, 2]


SPLIT = DUMMY.replace("-", "\u200b-\u00ad")


@pytest.mark.parametrize(
    "sample",
    [
        refusal(400, type=DUMMY, code=DUMMY, param=DUMMY),
        refusal(429, code=DUMMY),
        reply(model=DUMMY),
        reply(model=DUMMY[:16]),
        reply(model="unregistered", note=DUMMY),
        reply(model="unregistered", note=f"rejected {DUMMY[:16]}..., try again"),
        reply(model="unregistered", note=SPLIT),
        reply(model="unregistered") | {DUMMY: 1},
        reply(with_metadata(DUMMY)),
        reply(with_metadata(DUMMY), model="unregistered"),
        httpx2.Response(200, content=b"not json " + DUMMY.encode()),
        reply(model="unregistered", note=[["sk-proj-" + "a1" * 20]]),
        refusal(400, param=f"zz{DUMMY[1:]}zz"),
        reply(model=f"zz{DUMMY[1:]}zz"),
        reply(with_metadata(f"zz{DUMMY[1:]}zz")),
        reply(with_metadata(DUMMY, zip=True)),
        reply(with_metadata(DUMMY, zip=True), model="unregistered"),
    ],
    ids=[
        "error-fields",
        "rate-limit-code",
        "model-echo",
        "part-of-the-key",
        "other-field",
        "part-in-a-sentence",
        "invisible-characters",
        "field-name",
        "candidate-metadata",
        "refused-candidate-metadata",
        "unreadable-reply",
        "another-openai-key",
        "error-field-longer-word",
        "model-echo-longer-word",
        "candidate-metadata-longer-word",
        "candidate-packed-metadata",
        "refused-candidate-packed-metadata",
    ],
)
def test_smoke_never_writes_a_reflected_credential(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], sample: Any
) -> None:
    provider = Provider(monkeypatch, sample)
    where = smoke_project(tmp_path)
    assert main(["draft", *where, "--generation-prompt", "a cup", "--edit-prompt", "blue"]) == 0
    pin_draft(tmp_path, json.loads(capsys.readouterr().out))
    send = ["send", *where, "--decision", "1159", "--confirm-live", "--step", "generation"]
    assert main([*send, "--prompt", "a cup"]) == 1
    printed = capsys.readouterr()
    assert len(provider.requests) == 1
    # A refused reply that holds a credential is not stored at all.
    assert "output" not in json.loads(printed.out)
    written = [path.read_bytes() for path in (tmp_path / "runs").rglob("*") if path.is_file()]
    for text in (printed.out.encode(), printed.err.encode(), *written):
        assert b"sk-proj-" not in text
        assert not any(DUMMY[at : at + 8].encode() in text for at in range(len(DUMMY) - 7))
    assert not list((tmp_path / "runs").rglob("*candidate*"))


@pytest.mark.parametrize("command", ["draft", "send", "send_smoke", "draft_smoke"])
def test_smoke_refuses_a_profile_that_may_retry(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    command: str,
) -> None:
    provider = Provider(monkeypatch, LIMITED, reply())
    where = smoke_project(tmp_path, max_retries=1)
    profile = yaml.safe_load((tmp_path / "configs/smoke.yaml").read_text(encoding="utf-8"))
    settings = RuntimeSettings.model_validate(profile)
    paths = ProjectPaths(tmp_path)
    assert settings.openai_image is not None
    if command == "draft":
        arguments = ["draft", *where, "--generation-prompt", "a cup", "--edit-prompt", "blue"]
    else:
        arguments = ["send", *where, "--step", "generation", "--prompt", "a cup"]
        arguments += ["--decision", "1159", "--confirm-live"]
    if command in {"draft", "send"}:
        with pytest.raises(SystemExit) as stopped:
            main(arguments)
        assert stopped.value.code == 2 and "max_retries: 0" in capsys.readouterr().err
    else:
        with pytest.raises(OpenAIImageError) as caught:
            if command == "send_smoke":
                asyncio.run(module.send_smoke(paths, settings, "generation", "a cup"))
            else:
                module.draft_smoke(paths, settings.openai_image, "a cup", "blue")
        assert caught.value.code is ImageCode.SETUP_REFUSED
    # Refused before a folder, a ledger or a send exists.
    assert provider.requests == [] and not (tmp_path / "runs").exists()


def test_smoke_files_never_write_through_an_existing_link(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    Provider(monkeypatch, reply())
    outside, root = tmp_path / "outside", tmp_path / "project"
    outside.mkdir()
    root.mkdir()
    where = smoke_project(root)
    folder = root / "runs/image-smoke/smoke"
    folder.mkdir(parents=True)
    names = ("source.png", "reference.png", "openai-image-jobs.draft.json")
    for name in names:
        (outside / name).write_bytes(b"sentinel")
        (folder / name).hardlink_to(outside / name)
    assert main(["draft", *where, "--generation-prompt", "a cup", "--edit-prompt", "blue"]) == 0
    pin_draft(root, json.loads(capsys.readouterr().out))
    send = ["send", *where, "--decision", "1159", "--confirm-live", "--step", "generation"]
    assert main([*send, "--prompt", "a cup"]) == 0
    assert [(outside / name).read_bytes() for name in names] == [b"sentinel"] * 3
    written = [path for path in folder.iterdir() if path.is_file()]
    # The three draft files, one candidate and one report. No staging file is left.
    assert len(written) == 5 and {path.stat().st_nlink for path in written} == {1}
    assert not [path for path in written if path.suffix == ".tmp"]


def test_failed_publication_keeps_the_old_file_and_no_staging_file(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    target = tmp_path / "report.json"
    target.write_bytes(b"old")

    def fail(*_: Any) -> None:
        raise OSError("no move")

    monkeypatch.setattr(os, "replace", fail)
    with pytest.raises(OSError, match="no move"):
        module._publish(ProjectPaths(tmp_path), target, b"new")
    assert [path.name for path in tmp_path.iterdir()] == ["report.json"]
    assert target.read_bytes() == b"old"


def link_folder(link: Path, target: Path) -> None:
    """A junction on Windows, which needs no privilege, and a symbolic link elsewhere."""
    if os.name == "nt":
        import _winapi

        _winapi.CreateJunction(str(target), str(link))
    else:
        link.symlink_to(target, target_is_directory=True)


@pytest.mark.parametrize("inside", [False, True])
def test_smoke_folder_behind_a_link_is_refused(tmp_path: Path, inside: bool) -> None:
    root = tmp_path / "project"
    real = root / "runs/real" if inside else tmp_path / "outside"
    real.mkdir(parents=True)
    (root / "runs").mkdir(parents=True, exist_ok=True)
    link_folder(root / "runs/image-smoke", real)
    settings = OpenAIImageSettings.model_validate(block(artifact_dir="runs/image-smoke"))
    with pytest.raises(ValueError):
        module.draft_smoke(ProjectPaths(root), settings, "a cup", "blue")
    assert list(real.iterdir()) == []


def test_smoke_command_refuses_without_go_grant_or_decision(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    provider = Provider(monkeypatch)
    where = smoke_project(tmp_path)
    send = ["send", *where, "--step", "generation", "--prompt", "a cup"]
    for arguments, message in (
        ([*send, "--decision", "1159"], "--confirm-live"),
        ([*send, "--decision", "1", "--confirm-live"], "authorizing decision"),
    ):
        with pytest.raises(SystemExit) as stopped:
            main(arguments)
        assert stopped.value.code == 2 and message in capsys.readouterr().err
    # Drafted but never pinned by the lead: no grant.
    assert main([*send, "--decision", "1159", "--confirm-live"]) == 1
    assert json.loads(capsys.readouterr().out) == {"code": "setup_refused", "debits": 0}
    assert provider.requests == []


def test_example_block_is_not_sendable() -> None:
    raw = vlm_profile()
    raw["openai_image"] = block(mode="disabled", image_transfer_policy="forbidden")
    settings = RuntimeSettings.model_validate(raw)
    assert isinstance(settings.openai_image, OpenAIImageSettings)
    with pytest.raises(OpenAIImageError, match="disabled"):
        OpenAIImageBackend.from_settings(settings, ProjectPaths(Path(__file__).parents[2]))
