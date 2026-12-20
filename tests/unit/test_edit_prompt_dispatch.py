"""Exercise the FLUX request boundary with tiny synthetic data and a recording double."""

import base64
import hashlib
from dataclasses import replace
from typing import Any

import pytest
from prompt_token_fakes import counter_for

from image_correction.editor_contracts import EditorResultStatus
from image_correction.openai_images_editor import (
    AsyncOpenAIImagesEditorAdapter,
    openai_images_capabilities_from_config,
)
from image_correction.reference_dispatch import (
    EDIT_DISPATCH,
    EDIT_REFERENCE_PLAN,
    EditDispatch,
    PlannedEditReference,
)
from image_correction.reference_prompt_compiler import (
    compile_flux_reference_edit_instruction,
    editor_prompt_record,
)
from tests.unit.test_images_edit_mock_contracts import DUMMY_KEY, route_config
from tests.unit.test_support_assembly import _png, _request
from tests.unit.test_user_supplied_references import assemble, user_reference


class RecordingTransport:
    """Test-only transport. Save only the request facts and return a known synthetic candidate."""

    def __init__(self, fail: bool) -> None:
        self.fail = fail
        self.calls: list[tuple[str, list[bytes], bytes]] = []
        self.closed = False
        self.raw = _png((35, 52, 86))

    async def edit_image(self, **kwargs: Any) -> dict[str, object]:
        self.calls.append(
            (kwargs["prompt"], [part[1] for part in kwargs["images"]], kwargs["mask"][1])
        )
        if self.fail:
            raise TimeoutError("test-only transport timeout")
        return {"data": [{"b64_json": base64.b64encode(self.raw).decode("ascii")}]}

    async def close(self) -> None:
        self.closed = True


@pytest.mark.asyncio
@pytest.mark.parametrize("count,fail", [(1, False), (2, False), (2, True)])
async def test_authorized_native_mask_dispatch_is_distinct_from_a_returned_candidate(
    count: int, fail: bool
) -> None:
    config = route_config("vllm_omni", "http://127.0.0.1:8111/v1", mask_encoding="binary")
    capabilities = openai_images_capabilities_from_config(config)
    samples = (user_reference(1, "fabric"), user_reference(2, "clasp"))[:count]
    support = replace(_request(capabilities=capabilities, editor_seed=7), user_references=samples)
    work = assemble(support)
    request = work.edit_request
    assert request is not None, work.support_reason_code
    assert request.native_mask is not None
    compiled = compile_flux_reference_edit_instruction(request)
    prepared = editor_prompt_record(compiled)
    assert prepared is not None and prepared["text"].strip()
    assert all(item.change_instruction in prepared["text"] for item in request.edits)
    roster = tuple(
        PlannedEditReference(
            reference_id=sample.reference_id,
            automatic=False,
            original_sha256=sample.sha256,
            requirement_ids=(),
            sent_sha256=sample.sha256,
            sent_width=8,
            sent_height=8,
            sent_byte_count=len(sample.data),
        )
        for sample in samples
    )
    transport = RecordingTransport(fail)
    receipts: list[EditDispatch] = []
    sink = EDIT_DISPATCH.set((support.job_id, receipts.append))
    binding = EDIT_REFERENCE_PLAN.set(roster)
    try:
        async with AsyncOpenAIImagesEditorAdapter(
            config, lambda: DUMMY_KEY, transport=transport, prompt_token_counter=counter_for(config)
        ) as adapter:
            assert not receipts and not transport.calls
            result = await adapter.edit(request, compiled)
    finally:
        EDIT_REFERENCE_PLAN.reset(binding)
        EDIT_DISPATCH.reset(sink)
    assert transport.closed
    assert len(transport.calls) == len(receipts) == 1, result.reason_codes
    prompt, images, mask = transport.calls[0]
    assert prompt == prepared["text"]
    assert hashlib.sha256(prompt.encode()).hexdigest() == prepared["sha256"]
    assert images == [request.source.data, *(item.data for item in samples)]
    assert mask == request.native_mask.image.data
    assert [item.sent_sha256 for item in receipts[0].user] == [s.sha256 for s in samples]
    if fail:
        assert result.status is not EditorResultStatus.COMPLETED and result.candidate is None
    else:
        assert result.status is EditorResultStatus.COMPLETED, result.reason_codes
        assert result.candidate is not None and result.candidate.data == transport.raw
        assert result.candidate.data != request.source.data
