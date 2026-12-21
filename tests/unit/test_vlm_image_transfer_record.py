"""Run 439: the local VLM path records the size actually sent in the generation job record.

The completion transport is a labelled in-process double that answers from the request's own
response schema; the Qwen client, the visual verifier, the reference verifier and the verifier
job record are the real code. Nothing here is live evidence.
"""

from __future__ import annotations

import base64
import hashlib
import io
import json
from collections.abc import AsyncIterator, Iterator
from contextlib import asynccontextmanager, contextmanager
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from PIL import Image

from image_correction.generation_acceptance import GenerationReferenceItem
from image_correction.generation_pipeline import PlanOutcome, StageContext
from image_correction.generation_planning import plan_generation_prompt
from image_correction.generation_reference_verification import qwen_reference_verifier
from image_correction.generation_verifier_route import LocalGenerationVerifierSource
from image_correction.image_transfer import ImageTransferSettings
from image_correction.qwen_client import AsyncQwenClient, OwnedRawResponse, QwenClient
from image_correction.qwen_requirement_provider import QwenRequirementPlannerProvider
from image_correction.requirement_ledger import LedgerStatus
from image_correction.requirement_planner import PlannerProviderKind
from image_correction.visual_composition import QwenVisualVerifierTransport
from tests.config_factories import TestQwenClientConfig as QwenClientConfig
from tests.unit.generation_acceptance_doubles import (
    PROMPT_TAGS,
    generation_candidate,
    observation_reply,
    real_verifier,
    tags_ledger,
)
from tests.unit.generation_pipeline_doubles import GENERATOR, resolved_submission
from tests.unit.test_generation_input_edit_intent import planning_source
from tests.unit.test_generation_pipeline_runtime import JOB, stages
from tests.unit.test_generation_planner import entity_reply, make_service
from tests.unit.test_generation_reference_verification import retrieved, verify
from tests.unit.test_qwen_client import AsyncFakeTransport, _response
from tests.unit.test_requirement_planner import descriptor
from tests.unit.test_vlm_image_transfer_pipeline import jpeg_payload, photo_jpeg

MODEL = "qwen-local"


class SchemaCompletion:
    """Completion transport double: answers every call from its own response schema."""

    def __init__(self, answer: Any) -> None:
        self.answer = answer
        self.calls: list[dict[str, Any]] = []

    def create_completion(self, **kwargs: Any) -> Any:
        self.calls.append(kwargs)
        return _response(self.answer(kwargs["response_schema"]), model=MODEL)

    def close(self) -> None:
        pass


def local_client(root: Path, transport: SchemaCompletion, *, bound: int, floor: int) -> QwenClient:
    root.mkdir(parents=True, exist_ok=True)
    return QwenClient(
        project_root=root,
        config=QwenClientConfig(
            base_url="http://127.0.0.1:8080/v1",
            expected_model=MODEL,
            image_transfer=ImageTransferSettings(
                max_transfer_bytes=bound,
                max_edge_px=16_384,
                min_edge_px=floor,
                max_aspect_error=0.01,
            ),
        ),
        transport=transport,
    )


def keep_all(schema: Any) -> str:
    items = schema["properties"]["verdicts"]["items"]["properties"]
    return json.dumps(
        {
            "verdicts": [
                {"reference_id": ref, "verdict": "keep", "reason": "shows it"}
                for ref in items["reference_id"]["enum"]
            ]
        }
    )


def leased(client: QwenClient) -> Any:
    @contextmanager
    def lease() -> Iterator[QwenClient]:
        yield client

    return lease


def test_reference_verification_records_the_size_sent_per_image(project_tmp: Path) -> None:
    bundle, images, ledger = retrieved()
    transport = SchemaCompletion(keep_all)
    client = local_client(project_tmp / "refs", transport, bound=16_777_216, floor=1)

    result = verify(qwen_reference_verifier(leased(client)), bundle, images, ledger, owner="job-7")

    assert result.status == "verified"
    entries = result.evidence["image_transfers"]
    assert len(entries) == len(images)
    assert {item["original_sha256"] for item in entries} == {
        hashlib.sha256(data).hexdigest() for data in images.values()
    }
    for item in entries:
        assert item["stage"] == "reference_verification"
        assert item["call_id"].startswith("job-7#")
        assert item["transfer_sha256"] == item["original_sha256"]
        assert item["transfer_scaled"] is False
        sent = next(
            d for d in images.values() if hashlib.sha256(d).hexdigest() == item["original_sha256"]
        )
        assert item["original_bytes"] == item["transfer_bytes"] == len(sent)
        with Image.open(io.BytesIO(sent)) as decoded:
            assert (item["original_width"], item["original_height"]) == decoded.size


@pytest.mark.asyncio
async def test_a_local_job_record_carries_the_transfers_of_an_oversized_reference(
    project_tmp: Path,
) -> None:
    original = photo_jpeg()
    reference = jpeg_payload("ref-G3", original)
    bound = 300_000
    transport = SchemaCompletion(
        lambda schema: observation_reply(
            SimpleNamespace(response_schema=schema)  # type: ignore[arg-type]
        )
    )
    client = local_client(project_tmp / "visual", transport, bound=bound, floor=64)
    visual = QwenVisualVerifierTransport(
        client_context=leased(client), expected_model_id="qwen-model"
    )
    built, _, _ = stages(
        transport=visual,
        verifier_source=LocalGenerationVerifierSource(
            real_verifier(visual),  # type: ignore[arg-type]
            provider_id="local",
            model_id="qwen-model",
            attesting_providers=("local",),
            transfers=visual.image_transfers,
        ),
    )
    _, ledger = tags_ledger()
    item = GenerationReferenceItem(
        keyword_id="G3",
        description="a horse",
        image=reference,
        requirement_ids=(ledger.requirements[0].id,),
    )
    context = StageContext(
        job_id=JOB,
        submission=resolved_submission(PROMPT_TAGS, None, 1, GENERATOR, None, False),
        deadline_monotonic=1e12,
        cancelled=lambda: False,
    )

    await built.accept(
        context,
        PlanOutcome(ledger, None, "qwen", "qwen-planner"),
        candidates=(generation_candidate(0, "red"),),
        references=(item,),
        cap_reasons=(),
    )

    record = built.verifier_record(JOB)
    assert record is not None
    entries = record["image_transfers"]
    mine = [e for e in entries if e["original_sha256"] == reference.descriptor.sha256]
    assert mine and all(e["stage"] == "visual_verification" for e in mine)
    first = mine[0]
    assert first["transfer_scaled"] is True and first["transfer_bytes"] <= bound
    assert (first["original_width"], first["original_height"]) == (4096, 2430)
    assert first["original_bytes"] == len(original)
    assert max(first["transfer_width"], first["transfer_height"]) < 4096
    assert abs((first["transfer_width"] / first["transfer_height"]) / (4096 / 2430) - 1) <= 0.01
    assert all(len(e["transfer_sha256"]) == 64 for e in entries)
    # The record owns digests and sizes only: no pixels, no message text.
    assert original.hex()[:64] not in json.dumps(record)
    call_id = first["call_id"]
    await built.release(JOB)
    assert built.verifier_record(JOB) is None
    assert visual.image_transfers.entries(call_id) == []


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "edit,include_source",
    [(False, False), (True, False), (True, True)],
    ids=["plain-generation", "edit-text-only", "edit-source-attached"],
)
async def test_planning_image_transfers_follow_typed_source_and_planner_settings(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch, edit: bool, include_source: bool
) -> None:
    raw = "A red fox."
    source = planning_source() if edit else None
    backend = descriptor(PlannerProviderKind.LOCAL)
    transport = AsyncFakeTransport([_response(entity_reply(((0, raw),)), model=backend.model_id)])
    client = AsyncQwenClient(
        project_root=project_tmp,
        config=QwenClientConfig(
            base_url="http://127.0.0.1:8080/v1", expected_model=backend.model_id
        ),
        transport=transport,
    )
    raw_replies: list[OwnedRawResponse] = []
    complete = client.request_inline_completion

    async def record_reply(**kwargs: Any) -> OwnedRawResponse:
        reply = await complete(**kwargs)
        raw_replies.append(reply)
        return reply

    monkeypatch.setattr(client, "request_inline_completion", record_reply)

    @asynccontextmanager
    async def client_context(
        _deadline: float, _work_deadline: float
    ) -> AsyncIterator[AsyncQwenClient]:
        async with client:
            yield client

    provider = QwenRequirementPlannerProvider(
        descriptor=backend, client_context=client_context, request_timeout_seconds=30.0
    )
    service = make_service(provider, include_source_image=include_source)
    # Omit source_image for plain generation to exercise the public default as well.
    source_argument = {} if source is None else {"source_image": source}
    ledger = await plan_generation_prompt(
        service,
        request_id="transfer-plan",
        original_prompt=raw,
        allow_cloud=False,
        **source_argument,
    )
    assert ledger.status is LedgerStatus.COMPLETE
    assert ledger.edit_job == ("edit-v1" if edit else None)
    assert transport.closed
    (call,) = transport.calls
    (reply,) = raw_replies
    parts = call["messages"][1]["content"]
    urls = [part["image_url"]["url"] for part in parts if part["type"] == "image_url"]
    if include_source:
        assert source is not None
        (url,) = urls
        (entry,) = reply.image_transfers
        assert any(part.get("text") == "IMAGE_LABEL: SOURCE" for part in parts)
        assert entry["image_id"] == source.image_id
        assert entry["original_sha256"] == source.sha256
        sent = base64.b64decode(url.split(",", 1)[1], validate=True)
        assert entry["transfer_sha256"] == hashlib.sha256(sent).hexdigest()
    else:
        assert urls == [] and reply.image_transfers == ()
