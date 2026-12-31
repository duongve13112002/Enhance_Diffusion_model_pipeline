"""Rig of the generation-leg dispatch tests (decision 1052): handoff to editor double.

Real: the in-process corrector, the correction dispatcher, the planning factory, the gate, the
``observation_first_v1`` audit service with its plan assembler, the runtime, the coordinator, the
Images Edit route, the pipeline and the store. Labelled doubles: the VLM transport (scripted
replies) and the HTTP adapter of the editor. No network, model or provider call is made.
"""

from __future__ import annotations

import asyncio
import hashlib
import io
from collections.abc import Callable
from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest
from path_b_rig import HEIGHT, SOURCE, WIDTH, Rig, png
from PIL import Image

from image_correction.audit_service import AuditInvocation
from image_correction.contracts import CorrectionRequest
from image_correction.correction_jobs import CorrectionArtifactKind
from image_correction.correction_jobs_api import DurableCorrectionDispatcher
from image_correction.correction_production import _planning_invocation
from image_correction.generation_correction import (
    InProcessGenerationCorrector,
    correction_job_id,
)
from image_correction.generation_pipeline import CorrectionHandoff, CorrectionOutcome
from image_correction.reference_dispatch import EditReferencePlan, PlannedEditReference
from image_correction.requirement_ledger import RequirementLedger
from image_correction.user_supplied_references import UserSuppliedReference
from tests.config_factories import queue_settings
from tests.unit.test_generation_correction_adapter import GEN_JOB, handoff, settings
from tests.unit.test_observation_audit import ScriptedTransport, _service
from tests.unit.test_user_reference_audit import _comparison_invocation

FROM_GENERATION = "unplanned_from_generation"
IMPLIED = "implied_whole_image_scope"
AFTER_VIOLATION = "after_unplanned_violation"
JOB = correction_job_id(GEN_JOB)

# The scripted VLM replies of one audit, computed from the invocation the real gate will send.
Replies = Callable[[AuditInvocation], list[str]]


def reference(index: int, size: tuple[int, int] = (WIDTH, HEIGHT)) -> UserSuppliedReference:
    data = png(Image.new("RGB", size, (index * 50, 180, 90)))
    return UserSuppliedReference(
        hashlib.sha256(data).hexdigest(), "image/png", f"sample {index}", data
    )


REFERENCES = (reference(1), reference(2))


def edit_ledger(root: Path) -> tuple[str, RequirementLedger]:
    """An edit instruction that names two user samples, and its trusted ``edit-v1`` ledger."""

    invoked = _comparison_invocation(root, two_roles=True)
    assert invoked.trusted_requirement_ledger is not None
    return invoked.request.original_prompt, invoked.trusted_requirement_ledger


def reference_plan(
    ledger: RequirementLedger, references: tuple[UserSuppliedReference, ...]
) -> EditReferencePlan:
    """The plan the generation pipeline binds before the handoff (references sent as uploaded)."""

    rows = []
    for item in references:
        with Image.open(io.BytesIO(item.data)) as image:
            width, height = image.size
        rows.append(
            PlannedEditReference(
                reference_id=item.reference_id,
                automatic=False,
                original_sha256=item.sha256,
                requirement_ids=(),
                sent_sha256=item.sha256,
                sent_width=width,
                sent_height=height,
                sent_byte_count=len(item.data),
            )
        )
    return EditReferencePlan(
        source_sha256=hashlib.sha256(SOURCE).hexdigest(),
        ledger_sha256=ledger.sha256,
        bundle_sha256=None,
        canvas_sha256=None,
        route_id="profile-1",
        references=tuple(rows),
    )


class LegRig(Rig):
    """One generation-API edit handed to the correction side, whole-image ceiling allowed."""

    def __init__(
        self,
        project_tmp: Path,
        monkeypatch: pytest.MonkeyPatch,
        *,
        keys: tuple[str, ...] = (FROM_GENERATION, IMPLIED),
        replies: Replies | None = None,
        ledger: RequirementLedger | None = None,
        **options: Any,
    ) -> None:
        self.transport = ScriptedTransport([])
        options.setdefault("global_edit", True)
        options.setdefault("reference_free", False)
        leg = settings(max_reference_images=2)
        super().__init__(
            project_tmp,
            monkeypatch,
            generation_keys=keys,
            auditor=_service(project_tmp, self.transport, "observation_first_v1"),
            more_kinds=leg.permissions.change_kind_ceiling,
            **options,
        )
        self.prompt, trusted = edit_ledger(project_tmp)
        self.ledger = trusted if ledger is None else ledger
        self.replies = replies

        def planning(submission: Any, source: bytes, **prior: Any) -> Any:
            invocation = _planning_invocation(self.runtime, submission, source, **prior)
            if self.replies is not None:
                # The gate binds the ledger to the audit later; the reply script needs it now.
                bound = replace(invocation.audit, trusted_requirement_ledger=self.ledger)
                self.transport.contents.extend(self.replies(bound))
            return invocation

        self.dispatcher = DurableCorrectionDispatcher(
            runtime=self.runtime,
            planning_factory=planning,
            max_concurrent_jobs=2,
            queue=queue_settings(),
            shutdown_timeout_seconds=5.0,
        )
        self.corrector = InProcessGenerationCorrector(
            dispatcher=self.dispatcher,
            store=self.store,
            settings=leg,
            output_root="runs/generation",
            poll_seconds=0.01,
        )

    def handoff(self, **changes: Any) -> CorrectionHandoff:
        values: dict[str, Any] = {
            "ledger": self.ledger,
            "original_prompt": self.prompt,
            "candidate_bytes": SOURCE,
            "candidate_sha256": hashlib.sha256(SOURCE).hexdigest(),
            "width": WIDTH,
            "height": HEIGHT,
            "edit_instruction": True,
            "user_references": REFERENCES,
            **changes,
        }
        references = values["user_references"]
        if references:
            values.setdefault("edit_reference_plan", reference_plan(values["ledger"], references))
        return handoff(**values)

    async def correct(self, **changes: Any) -> CorrectionOutcome:
        return await asyncio.wait_for(self.corrector.correct(self.handoff(**changes)), 60)

    def request(self) -> CorrectionRequest:
        (item,) = self.artifacts(JOB, CorrectionArtifactKind.REQUEST)
        return CorrectionRequest.model_validate_json(self.store.read_artifact(item.artifact_id))

    async def close(self) -> None:
        await self.corrector.aclose()
        await self.dispatcher.close()
