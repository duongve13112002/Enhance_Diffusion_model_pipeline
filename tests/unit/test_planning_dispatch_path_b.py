"""Decision 1050 path B end to end: one editor request inside the user's own scope, never a pass.

Runs on ``path_b_rig``: the real runtime, coordinator, Images Edit executor, pipeline and store with
a labelled double of the HTTP adapter.
"""

from __future__ import annotations

import io
import json
from pathlib import Path

import pytest
from path_b_rig import MASK, PROMPT, SOURCE, STOP, Rig, mask_png
from PIL import Image, ImageChops
from test_automatic_mode import disposition

from image_correction.correction_jobs import CorrectionArtifactKind, CorrectionJobState
from image_correction.planning_dispatch import (
    MAX_EDITOR_DISPATCHES,
    REFUSED_GENERATION_LEG,
    REFUSED_SECOND_DISPATCH,
    UnplannedDispatchRecord,
)

State = CorrectionJobState
Kind = CorrectionArtifactKind


def _delivered(rig: Rig, job_id: str) -> tuple[bytes, dict[str, object]]:
    (item,) = rig.artifacts(job_id, Kind.DELIVERABLE)
    record = json.loads(rig.store.read_artifact(item.artifact_id))
    return rig.store.read_artifact(record["artifact_id"]), record


def _outside_changed(final: bytes, mask: bytes) -> int:
    """Pixels that differ from the source where the user's mask is 0."""

    with (
        Image.open(io.BytesIO(final)) as after,
        Image.open(io.BytesIO(SOURCE)) as before,
        Image.open(io.BytesIO(mask)) as allowed,
    ):
        difference = ImageChops.difference(after.convert("RGB"), before.convert("RGB"))
        red, green, blue = difference.split()
        changed = ImageChops.lighter(ImageChops.lighter(red, green), blue)
        outside = ImageChops.darker(
            changed.point(lambda value: 255 if value else 0),
            ImageChops.invert(allowed.convert("L")),
        )
        return outside.histogram()[255]


@pytest.mark.asyncio
@pytest.mark.parametrize("composite", [False, True], ids=["native", "composite"])
async def test_a_masked_job_sends_once_and_ends_unverified(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch, composite: bool
) -> None:
    rig = Rig(project_tmp, monkeypatch, composite=composite)
    # The double also paints past the mask: only a composite may hide that from the user.
    rig.editor.box = (4, 4, 40 if composite else 28, 40)
    job = rig.planning("mask-job")
    queued = rig.settle("mask-job")
    assert queued.state is State.CANDIDATE_QUEUED
    assert queued.reason_code == "planning_dispatch_unplanned_queued"
    assert rig.editor.calls == []
    (artifact,) = rig.artifacts("mask-job", Kind.UNPLANNED_DISPATCH)
    record = UnplannedDispatchRecord.model_validate_json(
        rig.store.read_artifact(artifact.artifact_id)
    )
    assert record.descriptor.instruction == PROMPT
    assert record.descriptor.scope == "user_mask"
    assert record.evidence.change_kind_checked is False
    assert record.evidence.request_sha256 == job.request_sha256

    final = await rig.run(queued)

    assert final.state is State.COMPLETED_UNVERIFIED
    assert final.reason_code == "planning_dispatch_unplanned_mask"
    ((sent, _instruction),) = rig.editor.calls
    assert sent.native_mask is not None and sent.native_mask.image.data == MASK
    assert [item.change_instruction for item in sent.edits] == [PROMPT]
    assert sent.references == ()
    settled = disposition(rig.store, "mask-job")
    assert settled["gate_id"] == "G40" and settled["passed_automated_checks"] is False
    assert STOP in settled["reason_codes"]
    (candidate,) = rig.store.candidates_for_job("mask-job")
    assert "planning_dispatch_unplanned_mask" in candidate.reason_codes
    image, deliverable = _delivered(rig, "mask-job")
    assert deliverable["label"] == "unverified"
    assert "planning_dispatch_unplanned_mask" in deliverable["reason_codes"]
    assert _outside_changed(image, MASK) == 0
    await rig.runtime.close()


@pytest.mark.asyncio
@pytest.mark.parametrize("mask_encoding", ["none", "openai_alpha"])
async def test_a_whole_image_grant_sends_once_and_ends_unverified(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch, mask_encoding: str
) -> None:
    rig = Rig(project_tmp, monkeypatch, global_edit=True, mask_encoding=mask_encoding)
    rig.planning("grant-job", mask=None, policy={"allow_global_edit": True})
    final = await rig.run(rig.settle("grant-job"))
    assert final.state is State.COMPLETED_UNVERIFIED
    assert final.reason_code == "planning_dispatch_unplanned_global"
    ((sent, _instruction),) = rig.editor.calls
    assert sent.edits[0].change_instruction == PROMPT
    assert (sent.native_mask is None) == (mask_encoding == "none")
    if sent.native_mask is not None:
        with Image.open(io.BytesIO(sent.native_mask.image.data)) as full:
            assert full.convert("L").getextrema() == (255, 255)
    _image, deliverable = _delivered(rig, "grant-job")
    assert deliverable["label"] == "unverified"
    await rig.runtime.close()


@pytest.mark.asyncio
async def test_the_key_off_keeps_the_stop_and_the_stored_bytes(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    rig = Rig(project_tmp, monkeypatch, key=False)
    rig.planning("off-job")
    loads: list[str] = []
    monkeypatch.setattr(
        rig.runtime, "_load_unplanned_inputs", lambda job_id: loads.append(job_id) or None
    )
    settled = rig.settle("off-job")
    assert settled.state is State.FAILED
    assert settled.reason_code == "planning_requires_review"
    assert disposition(rig.store, "off-job")["reason_codes"] == ["planning_requires_review"]
    assert loads == [] and rig.editor.calls == []
    assert rig.artifacts("off-job", Kind.UNPLANNED_DISPATCH) == []
    await rig.runtime.close()


@pytest.mark.asyncio
@pytest.mark.parametrize("by", ["prior", "metadata"])
async def test_a_generation_leg_grant_is_not_the_users(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch, by: str
) -> None:
    rig = Rig(project_tmp, monkeypatch, global_edit=True)
    metadata = {"fixture": "runtime", "generation_job_id": "gen-1"} if by == "metadata" else None
    rig.planning(
        "leg-job",
        mask=None,
        policy={"allow_global_edit": True},
        **({} if metadata is None else {"upstream_metadata": metadata}),
    )
    settled = rig.settle("leg-job", generation_leg=by == "prior")
    assert settled.state is State.FAILED
    assert REFUSED_GENERATION_LEG in disposition(rig.store, "leg-job")["reason_codes"]
    assert rig.editor.calls == []
    await rig.runtime.close()


@pytest.mark.asyncio
@pytest.mark.parametrize("fault", ["unsupported", "failed", "timed_out"])
async def test_an_editor_fault_ends_failed_with_no_image_and_no_retry(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch, fault: str
) -> None:
    rig = Rig(project_tmp, monkeypatch)
    rig.editor.status = type(rig.editor.status)(fault)
    rig.planning("fault-job")
    final = await rig.run(rig.settle("fault-job"))
    assert final.state is State.FAILED
    assert len(rig.editor.calls) == 1
    assert rig.artifacts("fault-job", Kind.DELIVERABLE) == []
    reasons = disposition(rig.store, "fault-job")["reason_codes"]
    assert "editor_double_fault" in reasons and "planning_dispatch_unplanned_mask" in reasons
    await rig.runtime.close()


@pytest.mark.asyncio
async def test_a_second_call_of_the_attempt_is_refused_before_transport(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    rig = Rig(project_tmp, monkeypatch)
    seconds = []
    real = type(rig.executor)._send

    def twice(self, attempt, request, instruction):
        first = real(self, attempt, request, instruction)
        seconds.append(real(self, attempt, request, instruction))
        return first

    monkeypatch.setattr(type(rig.executor), "_send", twice)
    rig.planning("twice-job")
    final = await rig.run(rig.settle("twice-job"))
    assert final.state is State.COMPLETED_UNVERIFIED
    assert len(rig.editor.calls) == MAX_EDITOR_DISPATCHES == 1
    assert [item.reason_codes for item in seconds] == [(REFUSED_SECOND_DISPATCH,)]
    await rig.runtime.close()


@pytest.mark.asyncio
async def test_an_oversized_source_is_downscaled_and_still_changes_nothing_outside(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    rig = Rig(project_tmp, monkeypatch, preservation={"max_resolution": 32, "mask_dilation_px": 3})
    mask = mask_png((8, 8, 40, 40))
    rig.editor.box = (0, 0, 32, 24)
    rig.planning("small-job", mask=mask)
    final = await rig.run(rig.settle("small-job"))
    assert final.state is State.COMPLETED_UNVERIFIED, final.reason_code
    ((sent, _instruction),) = rig.editor.calls
    assert sent.source.descriptor.size.width == 32
    image, _deliverable = _delivered(rig, "small-job")
    # An ``all`` dilation scope is clipped back to the user's own mask.
    assert _outside_changed(image, mask) == 0
    await rig.runtime.close()
