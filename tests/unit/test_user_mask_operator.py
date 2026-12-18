"""A masked job crosses the real operator mint and reaches the editor request (decision 384).

The operator rebuilt the request digest without the mask, so a masked job was refused at the
first authorization and never reached an editor. These tests run the real mint (automatic and
human-reviewed) on a real masked job in the real store, then hand the stored authorization
and the job's re-verified mask to the production support step, the last hop before the
editor. The SAM client is the shared labelled double; no editor or provider runs.
"""

from __future__ import annotations

import io
import re
from dataclasses import replace
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest
from PIL import Image

import image_correction.correction_review_operator as operator_module
from image_correction.correction_composition import adapt_external_sam_executor
from image_correction.correction_jobs import CorrectionArtifactKind, CorrectionJobState
from image_correction.correction_pipeline import SupportStatus
from image_correction.deterministic_composite import NATIVE_ONLY_PRESERVATION
from image_correction.masking import encode_binary_mask
from image_correction.reviewed_authorizations import (
    ReviewedExecutionRegistry,
    runtime_config_sha256,
)
from image_correction.reviewed_placement import validate_stored_proposal
from image_correction.support_assembly import assemble_correction_pipeline_input
from image_correction.user_mask import USER_MASK_EXCLUDES_PLAN
from tests.unit.reviewed_placement_fixtures import persist_placement_fixture
from tests.unit.test_automatic_mint import automatic_fixture, mint
from tests.unit.test_reviewed_fork import ROUTE, _decision, _planned_parent, _register
from tests.unit.test_support_preview_operator import SamDouble

SIZE = (8, 8)
SRC = Path(__file__).resolve().parents[2] / "src" / "image_correction"


def box_mask(box: tuple[int, int, int, int]) -> bytes:
    image = Image.new("L", SIZE, 0)
    image.paste(255, box)
    return encode_binary_mask(image)


def pixels(data: bytes) -> list[int]:
    with Image.open(io.BytesIO(data)) as image:
        return list(image.tobytes())


# The SAM double's candidate c-0 is the single pixel (0, 0): a mask that contains it keeps
# the plan, one that does not leaves nothing to edit.
CONTAINS_PLAN = box_mask((0, 0, 4, 4))
MISSES_PLAN = box_mask((4, 4, 8, 8))


async def masked_automatic(project_tmp, project_root, monkeypatch, mask: bytes) -> Any:
    automatic_fixture(monkeypatch)
    h = await _planned_parent(project_tmp, project_root, monkeypatch, user_mask=mask)
    h.composition = replace(
        h.composition,
        registry=ReviewedExecutionRegistry(
            h.runtime.store, config_sha256=runtime_config_sha256(h.resolved), resolved=h.resolved
        ),
    )
    return h


def editor_request(h: Any, authorization_id: str, plan_sam: Any) -> Any:
    """The support step with the stored authorization and the job's re-verified mask."""

    authorization = h.composition.registry.resolve(authorization_id, actor_id="actor-1")
    assets = h.runtime.load_request_assets(
        h.parent_id, cloud_editor=False, evaluated_at=datetime.now(UTC)
    )
    support = replace(authorization.support_request, user_mask=assets.user_mask)
    return assemble_correction_pipeline_input(
        support,
        sam_executor=adapt_external_sam_executor(plan_sam.segment),
        preservation_strategy=NATIVE_ONLY_PRESERVATION,
        host_contact_base_fraction=1.0,
    )


def test_operator_request_hash_equals_the_job_digest_for_a_masked_job_source_scan() -> None:
    """Sweep: no module rebuilds the request digest by hand; the one builder binds the mask."""

    offenders = [
        path.name
        for path in SRC.glob("*.py")
        if path.name != "correction_jobs.py"
        and re.search(r"correction-request-v1", path.read_text(encoding="utf-8"))
    ]
    assert offenders == []


@pytest.mark.asyncio
async def test_operator_hash_matches_the_job_digest_with_and_without_a_mask(
    project_tmp, project_root, monkeypatch
) -> None:
    h = await masked_automatic(project_tmp, project_root, monkeypatch, CONTAINS_PLAN)
    try:
        job = h.runtime.store.get_job(h.parent_id)
        assert job is not None
        assert operator_module._request_hash(h.composition, h.parent_id) == job.request_sha256
    finally:
        await h.runtime.close()


@pytest.mark.asyncio
async def test_automatic_mint_of_a_masked_job_reaches_the_editor_request(
    project_tmp, project_root, monkeypatch
) -> None:
    h = await masked_automatic(project_tmp, project_root, monkeypatch, CONTAINS_PLAN)
    sam = SamDouble(count=1)
    try:
        result = mint(h, sam)
        assert result.service_ids == (ROUTE,)
        job = h.runtime.store.get_job(h.parent_id)
        assert job is not None and job.state is CorrectionJobState.AWAITING_PLAN_REVIEW
        stored = h.runtime.store.authorization_for_job_route(h.parent_id, ROUTE)
        assert stored is not None and stored.request_sha256 == job.request_sha256
        work = editor_request(h, result.authorization_ids[0], SamDouble(count=1))
        assert work.support_status is SupportStatus.READY
        assert work.edit_request is not None and work.edit_request.native_mask is not None
        sent = pixels(work.edit_request.native_mask.image.data)
        assert sent[0] == 255 and sum(1 for value in sent if value) == 1
        user = pixels(CONTAINS_PLAN)
        assert all(user[i] == 255 for i, value in enumerate(sent) if value)
    finally:
        await h.runtime.close()


@pytest.mark.asyncio
async def test_the_mask_decides_the_editor_request_of_a_minted_masked_job(
    project_tmp, project_root, monkeypatch
) -> None:
    h = await masked_automatic(project_tmp, project_root, monkeypatch, MISSES_PLAN)
    try:
        result = mint(h, SamDouble(count=1))
        work = editor_request(h, result.authorization_ids[0], SamDouble(count=1))
        assert work.support_status is SupportStatus.NEEDS_REVIEW
        assert work.support_reason_code == USER_MASK_EXCLUDES_PLAN
        assert work.edit_request is None
    finally:
        await h.runtime.close()


@pytest.mark.asyncio
async def test_human_reviewed_registration_of_a_masked_job_binds_the_stored_digest(
    project_tmp, project_root, monkeypatch
) -> None:
    h = await _planned_parent(project_tmp, project_root, monkeypatch, user_mask=CONTAINS_PLAN)
    try:
        decision = _decision(h, h.parent_id, "masked-human")
        authorization_id, created = _register(h, decision)
        assert created is True
        job = h.runtime.store.get_job(h.parent_id)
        assert job is not None
        record = h.runtime.store.authorization_for_job_route(h.parent_id, ROUTE)
        assert record is not None and record.request_sha256 == job.request_sha256
        assert authorization_id == decision.authorization_id
        kinds = {item.kind for item in h.runtime.store.artifacts_for_job(h.parent_id)}
        assert CorrectionArtifactKind.USER_MASK in kinds
    finally:
        await h.runtime.close()


def test_a_masked_placement_parent_validates_with_its_mask_bound(tmp_path: Path) -> None:
    """The placement validator recomputes the parent digest with the stored mask."""

    store, value = persist_placement_fixture(tmp_path, user_mask=b"labelled-test-mask")
    frozen = validate_stored_proposal(
        store,
        value.proposal.proposal_id,
        config_sha256=value.proposal.config_sha256,
        evaluated_at=datetime.now(UTC),
    )
    job = store.get_job(value.proposal.parent_job_id)
    assert job is not None and job.request_sha256 == frozen.parent_request_sha256


def test_a_proposal_that_ignores_the_parents_stored_mask_is_refused(tmp_path: Path) -> None:
    store, value = persist_placement_fixture(tmp_path)
    store.add_artifact(
        value.proposal.parent_job_id,
        CorrectionArtifactKind.USER_MASK,
        "image/png",
        b"labelled-test-mask",
    )
    with pytest.raises(ValueError, match="digest changed"):
        validate_stored_proposal(
            store,
            value.proposal.proposal_id,
            config_sha256=value.proposal.config_sha256,
            evaluated_at=datetime.now(UTC),
        )
