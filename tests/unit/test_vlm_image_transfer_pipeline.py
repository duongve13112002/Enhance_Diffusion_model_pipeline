"""Run 439 ``req-gen-02``: a 4096x2430 reference through the real Claude verifier path.

The original reference is a 2.5 MB JPEG whose lossless PNG derivative is 22.9 MB, over the
Claude per-image limit. The Claude Messages client is the labelled in-process ``FakeClient``
(replying from the request's own schema), the ledger is the real SQLite ledger under the test
directory, and ``no_network`` fails any test that opens a socket. Nothing here is live evidence.
"""

from __future__ import annotations

import ast
import base64
import hashlib
import io
import json
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import numpy as np
import pytest
from PIL import Image

from image_correction.claude_capabilities import ClaudeImageTransferError
from image_correction.claude_client import CLAUDE_RUNTIME_REVISION, ClaudeImage
from image_correction.claude_visual_transport import (
    ClaudeVisualVerifierTransport,
    local_verification_failed,
)
from image_correction.editor_contracts import (
    ImageDescriptor,
    ImageMediaType,
    ImagePayload,
    ImageRole,
    ImageSize,
)
from image_correction.generation_acceptance import (
    GenerationReferenceItem,
    build_generation_verification_request,
)
from image_correction.generation_verifier_route import (
    VERIFIER_ROUTE_PRIMARY_CLOUD,
    VerifierJobRecord,
    _CountingVerifier,
)
from image_correction.image_transfer import (
    IMAGE_TRANSFER_UNDECODABLE,
    IMAGE_TRANSFER_UNFITTABLE,
)
from image_correction.ocr_contracts import OcrError
from image_correction.ocr_image import OcrImageLimits, prepare_images
from image_correction.ocr_service import OcrService
from image_correction.qwen_client import QwenClientError
from image_correction.visual_verifier import VisualVerifier, VisualVerifierError
from tests.support.network_guard import no_network  # noqa: F401
from tests.unit.claude_fixtures import ROOT, FakeClient, client, message
from tests.unit.claude_fixtures import request as claude_request
from tests.unit.generation_acceptance_doubles import (
    JOB_ID,
    generation_candidate,
    observation_reply,
    tags_ledger,
    verifier_settings,
)
from tests.unit.test_ocr_provenance_cloud import (
    active_settings,
    authorize,
    claude_double,
    cloud_backend,
    ledger_rows,
)

pytestmark = pytest.mark.usefixtures("no_network")


def photo_jpeg(width: int = 4096, height: int = 2430) -> bytes:
    """A deterministic photograph-like JPEG: a gradient with sensor noise (no file read)."""

    rng = np.random.default_rng(7)
    base = np.linspace(0, 255, width, dtype=np.float32)[None, :, None] * np.ones(
        (height, 1, 3), np.float32
    )
    noise = rng.normal(0, 12, (height, width, 3)).astype(np.float32)
    pixels = np.clip(base + noise, 0, 255).astype(np.uint8)
    with io.BytesIO() as output:
        Image.fromarray(pixels, "RGB").save(output, format="JPEG", quality=85)
        return output.getvalue()


def jpeg_payload(image_id: str, data: bytes) -> ImagePayload:
    with Image.open(io.BytesIO(data)) as opened:
        width, height = opened.size
    return ImagePayload(
        descriptor=ImageDescriptor(
            image_id=image_id,
            role=ImageRole.REFERENCE,
            sha256=hashlib.sha256(data).hexdigest(),
            media_type=ImageMediaType.JPEG,
            size=ImageSize(width=width, height=height),
            byte_count=len(data),
        ),
        data=data,
    )


class SchemaReplyClient(FakeClient):
    """Replies to each call with a satisfied observation built from the request's schema."""

    async def create(self, **kwargs: Any) -> Any:
        schema = kwargs["output_config"]["format"]["schema"]
        text = observation_reply(SimpleNamespace(response_schema=schema))  # type: ignore[arg-type]
        self.reply = message(text)
        return await super().create(**kwargs)


def sent_images(fake: FakeClient) -> list[bytes]:
    found: list[bytes] = []
    for call in fake.calls:
        for block in call["messages"][0]["content"]:
            if block["type"] == "image":
                found.append(base64.b64decode(block["source"]["data"]))
    return found


@pytest.mark.asyncio
async def test_a_4096x2430_reference_is_fitted_and_the_report_binds_the_original(
    tmp_path: Path,
) -> None:
    original = photo_jpeg()
    reference = jpeg_payload("ref-G3", original)
    fake = SchemaReplyClient()
    stage, _, _ = client(tmp_path, fake=fake)
    cloud = ClaudeVisualVerifierTransport(stage, allow_cloud=True)
    verifier = VisualVerifier(
        ROOT,
        verifier_settings(
            verifier_provider_id="claude",
            verifier_model_id="claude-haiku-5-5",
            verifier_runtime_revision=CLAUDE_RUNTIME_REVISION,
        ),
        cloud,
    )
    prompt, ledger = tags_ledger()
    ids = tuple(item.id for item in ledger.requirements)
    request = build_generation_verification_request(
        job_id=JOB_ID,
        candidate=generation_candidate(0, "red"),
        ledger=ledger,
        original_prompt=prompt,
        references=(
            GenerationReferenceItem(
                keyword_id="G3", description="a horse", image=reference, requirement_ids=(ids[0],)
            ),
        ),
        planner_provider_id="claude",
        planner_model_id="claude-haiku-5-5",
        allow_cloud=True,
    )

    report = await verifier.verify_generation_live(request)

    assert report.provenance.verifier_provider_id == "claude"
    transfers = sent_images(fake)
    assert transfers, "the verification call must reach the Claude client"
    largest = max(transfers, key=len)
    assert 4 * ((len(largest) + 2) // 3) <= 10_000_000
    with Image.open(io.BytesIO(largest)) as sent:
        sent_width, sent_height = sent.size
    assert max(sent_width, sent_height) < 4096
    assert abs((sent_width / sent_height) / (4096 / 2430) - 1) <= 0.01
    record = json.loads(
        next((tmp_path / "runs").rglob("claude-*.json")).read_text(encoding="utf-8")
    )
    manifest = [
        item
        for item in record["receipt"]["images"]
        if item["original_sha256"] == reference.descriptor.sha256
    ]
    assert manifest and manifest[0]["transfer_sha256"] == hashlib.sha256(largest).hexdigest()
    assert manifest[0]["original_bytes"] == len(original)


MARKER = "SECRET-MESSAGE-MARKER"


def dispatching(error: BaseException) -> VisualVerifier:
    async def transport(call: object) -> object:
        raise error

    return VisualVerifier(ROOT, verifier_settings(), transport)  # type: ignore[arg-type]


async def refused(error: BaseException) -> VisualVerifierError:
    with pytest.raises(VisualVerifierError) as caught:
        await dispatching(error)._dispatch(SimpleNamespace(), None)  # type: ignore[arg-type]
    return caught.value


@pytest.mark.asyncio
@pytest.mark.parametrize("code", [IMAGE_TRANSFER_UNFITTABLE, IMAGE_TRANSFER_UNDECODABLE])
async def test_a_refused_claude_transfer_keeps_a_closed_reason_and_no_text_or_bytes(
    code: str,
) -> None:
    image_b64 = base64.b64encode(b"\x89PNG-IMAGE-BYTES").decode("ascii")
    error = await refused(ClaudeImageTransferError(f"{MARKER} {image_b64}", code=code))
    assert (error.code, error.reason) == ("claude_request_refused", code)
    assert error.__cause__ is None
    record = VerifierJobRecord("claude", "claude-haiku-5-5", VERIFIER_ROUTE_PRIMARY_CLOUD)
    record.failures.append({"request_id": "r-1", "code": error.code, "reason": error.reason or ""})
    dump = json.dumps(record.as_record()) + str(error) + repr(error.args)
    assert MARKER not in dump and image_b64 not in dump
    assert record.as_record()["failures"] == [
        {"request_id": "r-1", "code": "claude_request_refused", "reason": code}
    ]
    # A refusal is not a local-VLM outage: it never reads as a local verification failure.
    assert local_verification_failed(None, error) is None


@pytest.mark.asyncio
async def test_a_generic_transport_failure_keeps_a_generic_reason_and_no_message() -> None:
    error = await refused(RuntimeError(f"{MARKER} provider text"))
    assert (error.code, error.reason) == ("visual_verifier_unavailable", "transport_error")
    assert MARKER not in str(error) + repr(error.args)


@pytest.mark.asyncio
async def test_a_local_client_code_is_kept_and_an_unsafe_code_is_not() -> None:
    kept = await refused(QwenClientError("image_transfer_unfittable", MARKER))
    # An image refusal is an input property: its own code, outside the escalation allowlist.
    assert (kept.code, kept.reason) == (
        "visual_image_transfer_refused",
        "image_transfer_unfittable",
    )
    assert local_verification_failed(None, kept) is None
    other = await refused(QwenClientError("service_unavailable", MARKER))
    assert (other.code, other.reason) == ("visual_verifier_unavailable", "service_unavailable")
    assert local_verification_failed(None, other) is True
    unsafe = await refused(ClaudeImageTransferError("m", code=f"Bad Code {MARKER}"))
    assert (unsafe.code, unsafe.reason) == ("claude_request_refused", "transport_error")
    assert MARKER not in str(unsafe) + str(unsafe.reason)


@pytest.mark.asyncio
async def test_the_job_record_lists_each_failed_call_with_its_closed_reason() -> None:
    error = VisualVerifierError(
        "claude_request_refused", "refused", reason="image_transfer_unfittable"
    )

    class Failing:
        async def verify_generation_live(self, request: Any, **_: Any) -> Any:
            raise error

    record = VerifierJobRecord("claude", "claude-haiku-5-5", VERIFIER_ROUTE_PRIMARY_CLOUD)
    counting = _CountingVerifier(Failing(), record)  # type: ignore[arg-type]
    with pytest.raises(VisualVerifierError):
        request = SimpleNamespace(request_id="req-1")
        await counting.verify_generation_live(request)  # type: ignore[arg-type]
    assert (record.calls_dispatched, record.calls_ok) == (1, 0)
    assert record.as_record()["failures"] == [
        {
            "request_id": "req-1",
            "code": "claude_request_refused",
            "reason": "image_transfer_unfittable",
        }
    ]
    assert "failures" not in VerifierJobRecord("p", "m", "local").as_record()


@pytest.mark.asyncio
@pytest.mark.parametrize("role", ["planner", "audit", "verification"])
async def test_every_admitted_claude_role_fits_a_large_image_before_the_ledger(
    tmp_path: Path, role: str
) -> None:
    stage, ledger, factory = client(tmp_path)
    large = jpeg_payload("ref-G3", photo_jpeg(2600, 1500))
    sent = ClaudeImage(
        "REFERENCE:G3", "ref-G3", "image/jpeg", 2600, 1500, large.descriptor.sha256, large.data
    )
    kwargs, receipt = stage.prepare(claude_request(role=role, images=(sent,)))
    block = next(item for item in kwargs["messages"][0]["content"] if item["type"] == "image")
    assert 4 * ((len(base64.b64decode(block["source"]["data"])) + 2) // 3) <= 10_000_000
    assert receipt["images"][0]["original_sha256"] == large.descriptor.sha256
    assert not factory.calls and ledger.counts()["consumed_or_held"] == 0


def _functions(path: Path) -> list[ast.FunctionDef | ast.AsyncFunctionDef]:
    tree = ast.parse(path.read_text(encoding="utf-8"))
    return [
        node for node in ast.walk(tree) if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef)
    ]


def _called_names(function: ast.FunctionDef | ast.AsyncFunctionDef) -> set[str]:
    names: set[str] = set()
    for child in ast.walk(function):
        if isinstance(child, ast.Call):
            target = child.func
            names.add(
                target.attr if isinstance(target, ast.Attribute) else getattr(target, "id", "")
            )
    return names


def _assert_ocr_wire_image_is_bound(builder: ast.FunctionDef | ast.AsyncFunctionDef) -> None:
    data = [
        ast.unparse(value)
        for node in ast.walk(builder)
        if isinstance(node, ast.Dict)
        for key, value in zip(node.keys, node.values, strict=True)
        if isinstance(key, ast.Constant) and key.value == "data"
    ]
    assert data == ["base64.b64encode(image.png).decode('ascii')"], "OCR wire raster"

    cap = "if len(encoded) > model.max_request_bytes:\n    raise OcrError('image_too_large')"
    body = [ast.unparse(statement) for statement in builder.body]
    reserve = next(
        index for index, statement in enumerate(body) if "ledger.reserve_ocr" in statement
    )
    assert cap in body and body.index("encoded = _canonical(kwargs)") < body.index(cap) < reserve, (
        "OCR request cap must bound the serialized request before reservation"
    )


def test_every_claude_and_local_wire_image_goes_through_the_transfer_fit() -> None:
    src = ROOT / "src/image_correction"
    # Ordinary Anthropic images are fit. Manifest-bound edit images preserve approved bytes.
    claude = _functions(src / "claude_client.py")
    builders = [
        function.name
        for function in claude
        if any(
            isinstance(child, ast.Constant) and child.value == "image"
            for child in ast.walk(function)
        )
    ]
    assert builders == ["claude_ocr_message", "_normalise_image", "_exact_edit_image"]
    _assert_ocr_wire_image_is_bound(next(f for f in claude if f.name == "claude_ocr_message"))
    callers = [
        function.name for function in claude if "_normalise_image" in _called_names(function)
    ]
    # ``refit`` is the joint-fit closure nested in ``prepare``.
    assert callers == ["prepare", "refit"]
    assert "fit_decoded" in _called_names(next(f for f in claude if f.name == "_normalise_image"))
    exact = next(f for f in claude if f.name == "_exact_edit_image")
    assert {"require_single_frame_image", "load", "b64encode"} <= _called_names(exact)
    assert "fit_decoded" not in _called_names(exact)
    assert [f.name for f in claude if "_exact_edit_image" in _called_names(f)] == ["prepare"]
    prepare = next(f for f in claude if f.name == "prepare")
    guards = [
        ast.unparse(node.test)
        for node in prepare.body
        if isinstance(node, ast.If)
        and any(
            isinstance(child, ast.Call)
            and isinstance(child.func, ast.Name)
            and child.func.id == "_exact_edit_image"
            for statement in node.body
            for child in ast.walk(statement)
        )
    ]
    assert guards == ["exact_images"]
    # Every local function that base64-encodes an image first fits the set.
    for function in _functions(src / "qwen_client.py"):
        names = _called_names(function)
        if "b64encode" in names:
            assert "_fit_wire_set" in names, function.name


@pytest.mark.parametrize(
    ("original", "mutation", "reason"),
    [
        (
            "base64.b64encode(image.png)",
            "base64.b64encode(b'unprepared raster')",
            "OCR wire raster",
        ),
        (
            "len(encoded) > model.max_request_bytes",
            "len(image.png) > model.max_request_bytes",
            "OCR request cap",
        ),
    ],
    ids=["unprepared-bytes", "raw-byte-cap-allows-oversized-request"],
)
def test_ocr_wire_inventory_rejects_unbound_or_unbounded_builder(
    original: str, mutation: str, reason: str
) -> None:
    builder = next(
        f
        for f in _functions(ROOT / "src/image_correction/claude_client.py")
        if f.name == "claude_ocr_message"
    )
    source = ast.unparse(builder)
    assert source.count(original) == 1
    (mutant,) = ast.parse(source.replace(original, mutation)).body
    assert isinstance(mutant, ast.AsyncFunctionDef)
    with pytest.raises(AssertionError, match=reason):
        _assert_ocr_wire_image_is_bound(mutant)


@pytest.mark.asyncio
@pytest.mark.parametrize("spare_bytes", [0, -1], ids=["at-request-cap", "one-byte-over-cap"])
async def test_claude_ocr_sends_only_the_prepared_raster_within_the_request_cap(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, spare_bytes: int
) -> None:
    resolved = authorize("claude", tmp_path)
    owner = resolved.ocr_claude_owner
    assert owner is not None
    settings = active_settings("claude").model_copy(update={"max_long_side": 6})
    grant = settings.cloud
    assert grant is not None
    with io.BytesIO() as buffer:
        Image.new("RGB", (12, 8), "red").save(buffer, format="JPEG")
        jpeg = buffer.getvalue()
    uri = "data:image/jpeg;base64," + base64.b64encode(jpeg).decode("ascii")
    (prepared,) = prepare_images([uri], OcrImageLimits.from_settings(settings))
    assert prepared.reader_input == (6, 4) and prepared.png != jpeg
    with Image.open(io.BytesIO(prepared.png)) as raster:
        assert raster.format == "PNG" and raster.size == (6, 4)

    source = {
        "type": "base64",
        "media_type": "image/png",
        "data": base64.b64encode(prepared.png).decode("ascii"),
    }
    expected = {
        "model": owner.capabilities.model_id,
        "max_tokens": grant.max_output_tokens,
        "messages": [
            {
                "role": "user",
                "content": [
                    {"type": "image", "source": source},
                    {"type": "text", "text": grant.prompt},
                ],
            }
        ],
    }
    if owner.settings.inference_geo is not None:
        expected["inference_geo"] = owner.settings.inference_geo
    request_size = len(json.dumps(expected, ensure_ascii=False, separators=(",", ":")).encode())
    capabilities = owner.capabilities.model_copy(
        update={"max_request_bytes": request_size + spare_bytes}
    )
    resolved = replace(resolved, ocr_claude_owner=replace(owner, capabilities=capabilities))
    calls = claude_double(monkeypatch)
    service = OcrService(settings, cloud_backend(resolved, settings))
    try:
        if spare_bytes == 0:
            await service.read([uri])
            assert calls == [expected]
        else:
            with pytest.raises(OcrError) as refused:
                await service.read([uri])
            assert refused.value.code == "image_too_large"
            assert calls == []
            assert ledger_rows(resolved, "SELECT call_id FROM claude_call_reservations") == []
            assert (
                ledger_rows(resolved, "SELECT name FROM sqlite_schema WHERE name='ocr_windows'")
                == []
            )
    finally:
        await service.close()
