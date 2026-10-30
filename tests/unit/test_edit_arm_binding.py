"""The edit verifier and the planner key the arm manifest with the same digest (review open point).

The arm manifest admits a job by ``(mode, sha256 of the original prompt)``. The planner asks with
``step.original.sha256`` (the prompt envelope the production path builds from
``request.original_prompt``); the edit verifier asks with ``context.original_prompt_sha256``
(validated against ``sha256(original_prompt)`` and the reviewed plan's ``prompt_sha256``, which the
review operator takes from the same request). This test drives the real e2e edit driver path
(plan parse -> ``EditSubmission`` -> the service's request envelope) and joins both digests with
one manifest row, so a drift on either side (a normalised prompt, another encoding) fails here
instead of ending a paid smoke as ``arm_job_not_registered``.
"""

from __future__ import annotations

import hashlib
import unicodedata
from pathlib import Path
from types import SimpleNamespace

import pytest
from test_r3_e2e_edit_driver import SOURCE, _edit_case, _edit_plan
from test_r3_e2e_generation_driver import drv

import image_correction.edit_arm_verifier as edit_module
from image_correction.edit_arm_verifier import ARM_EDIT_MODE, UnregisteredEditTransport
from image_correction.edit_e2e_service import CorrectionEditService, EditSubmission
from image_correction.production_prompt_formats import build_verified_prompt_envelope
from image_correction.prompts import PromptRole
from image_correction.visual_composition import VisualEvidenceStore
from tests.support.network_guard import no_network  # noqa: F401
from tests.unit.test_edit_arm_verifier import patch_composition, resolved_for, window_controller

pytestmark = pytest.mark.usefixtures("no_network")

PROMPTS = [
    "Replace the bowl of noodles with a bowl of beef pho.",
    unicodedata.normalize("NFC", "Thêm một bát phở bò vào bàn"),
    unicodedata.normalize("NFD", "Thêm một bát phở bò vào bàn"),
    "line one\r\nline two\r\n",
    "  padded prompt with spaces  ",
    "entity:cat; entity:dog",
]


def _request_prompt(prompt: str) -> str:
    """The prompt the correction request carries after the real driver and service path."""

    plan = drv.parse_plan(_edit_plan(cases=[_edit_case("edit-a", prompt)]))
    case = plan.cases[0]
    assert plan.edit is not None
    submission = EditSubmission(
        request_id="e2e-edit-a",
        prompt=case.prompt,
        source_image_id="e2e-edit-a",
        source_bytes=SOURCE,
        source_sha256=case.source_sha256,
        output_dir="runs/e2e-edit/e2e-edit-a",
        upstream_metadata={"registered_set": plan.registered_set, "case_id": case.case_id},
        settings=plan.edit,
    )
    service = SimpleNamespace(_max_source_bytes=10_000_000, _max_source_pixels=10_000_000)
    envelope = CorrectionEditService._envelope(service, submission)  # type: ignore[arg-type]
    return envelope.request.original_prompt


@pytest.mark.parametrize("prompt", PROMPTS)
def test_planner_and_verifier_digests_are_one_manifest_key(
    prompt: str, project_tmp: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    carried = _request_prompt(prompt)
    assert carried == prompt

    planner_key = build_verified_prompt_envelope(
        request_id="e2e-edit-a", role=PromptRole.ORIGINAL, raw_content=carried, evidence=None
    ).sha256
    # The verifier side: the reviewed context requires sha256(original_prompt) and the plan's
    # prompt_sha256 (review operator: sha256(request.original_prompt)) to be this digest.
    verifier_key = hashlib.sha256(carried.encode("utf-8")).hexdigest()
    assert planner_key == verifier_key == hashlib.sha256(prompt.encode("utf-8")).hexdigest()

    controller, _, _, configured = window_controller(project_tmp)
    # ONE manifest row, the one the planner is admitted by (merged_vlm_edit: mode "edit").
    patch_composition(monkeypatch, controller, {(ARM_EDIT_MODE, planner_key)}, "525")
    transport = edit_module.edit_arm_transport(
        resolved_for(configured, project_tmp),
        job_id="e2e-edit-a",
        original_prompt_sha256=verifier_key,
        evidence_store=VisualEvidenceStore(),
    )
    assert not isinstance(transport, UnregisteredEditTransport)


def test_a_normalised_prompt_would_not_be_admitted(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # The converse guard: NFC and NFD spellings are different keys, so the test above is sharp.
    nfc, nfd = PROMPTS[1], PROMPTS[2]
    assert nfc != nfd
    controller, _, _, configured = window_controller(project_tmp)
    patch_composition(
        monkeypatch,
        controller,
        {(ARM_EDIT_MODE, hashlib.sha256(nfc.encode("utf-8")).hexdigest())},
        "525",
    )
    transport = edit_module.edit_arm_transport(
        resolved_for(configured, project_tmp),
        job_id="e2e-edit-a",
        original_prompt_sha256=hashlib.sha256(nfd.encode("utf-8")).hexdigest(),
        evidence_store=None,
    )
    assert isinstance(transport, UnregisteredEditTransport)
