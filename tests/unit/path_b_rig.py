"""Shared rig of the path B tests (decision 1050): everything real except the editor adapter.

The runtime, store, coordinator, Images Edit executor, pipeline, composite and technical verifier
are the production classes. ``EditorDouble`` is a labelled double of the HTTP adapter: it records
each request and paints a box. The registry double holds no authorization, as in production for a
job that never had a plan. No network, model or provider call is made.
"""

from __future__ import annotations

import hashlib
import io
from collections.abc import Callable
from dataclasses import replace
from datetime import UTC, datetime
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from PIL import Image
from prompt_token_fakes import counter_for
from test_automatic_mode import disposition
from test_correction_runtime import candidate_settings, composed_runtime, request
from test_openai_images_correction_route import (
    DUMMY_KEY,
    ROUTE,
    executor_with_listener_envelope,
    resolved_for,
)

from image_correction.candidate_coordinator import (
    CandidateCoordinator,
    CandidateReviewMode,
    CandidateRoute,
)
from image_correction.change_kinds import ChangeKind, ChangeKindGrant, ChangeScope
from image_correction.contracts import ImageSize
from image_correction.correction_gate import _blocked
from image_correction.correction_jobs import (
    CorrectionArtifactKind,
    CorrectionJobState,
    DurableCorrectionJob,
)
from image_correction.correction_production import (
    _load_route_capabilities,
    _openai_images_route_config,
    technical_profiles_from_runtime,
)
from image_correction.editor_contracts import (
    EditorResult,
    EditorResultStatus,
    EditRequest,
    ImageDescriptor,
    ImageMediaType,
    ImagePayload,
    ImageRole,
    MaskTransport,
    RawCandidateProvenance,
)
from image_correction.planning_dispatch import enabled_extension_keys, enabled_generation_keys

WIDTH, HEIGHT = 64, 48
PROMPT = "Đổi màu áo sang đỏ — keep the text “Sale” as it is."
STOP = "planner_execution_failed"
WHOLE_IMAGE = ChangeKindGrant(kind=ChangeKind.STYLE, scope=ChangeScope.WHOLE_IMAGE)
PAINT = (250, 10, 10)


def png(image: Image.Image) -> bytes:
    output = io.BytesIO()
    image.save(output, format="PNG")
    return output.getvalue()


def source_png() -> bytes:
    image = Image.new("RGB", (WIDTH, HEIGHT))
    for x in range(WIDTH):
        for y in range(HEIGHT):
            image.putpixel((x, y), (20 + 2 * x, 40 + 2 * y, 60))
    return png(image)


def mask_png(box: tuple[int, int, int, int] = (0, 0, 32, HEIGHT)) -> bytes:
    image = Image.new("L", (WIDTH, HEIGHT), 0)
    image.paste(255, box)
    return png(image)


SOURCE = source_png()
MASK = mask_png()


class EditorDouble:
    """Labelled double of the Images Edit adapter: one entry in ``calls`` is one request sent."""

    def __init__(self, box: tuple[int, int, int, int] = (4, 4, 28, 40)) -> None:
        self.box = box
        self.background_drift = 0
        self.calls: list[tuple[EditRequest, Any]] = []
        self.status = EditorResultStatus.COMPLETED
        self.during: Callable[[], None] | None = None

    def factory(self, *_args: Any, **_kwargs: Any) -> EditorDouble:
        return self

    async def edit(self, sent: EditRequest, instruction: Any) -> EditorResult:
        self.calls.append((sent, instruction))
        if self.during is not None:
            self.during()
        if self.status is not EditorResultStatus.COMPLETED:
            return EditorResult(
                request_id=sent.request_id,
                capability_id=sent.capabilities.capability_id,
                status=self.status,
                reason_codes=("editor_double_fault",),
            )
        with Image.open(io.BytesIO(sent.source.data)) as opened:
            image = opened.convert("RGB")
        if self.background_drift:
            image = image.point(lambda value: min(255, value + self.background_drift))
        image.paste(PAINT, self.box)
        data = png(image)
        digest = hashlib.sha256(data).hexdigest()
        candidate = ImagePayload(
            descriptor=ImageDescriptor(
                image_id="candidate-1",
                role=ImageRole.CANDIDATE,
                sha256=digest,
                media_type=ImageMediaType.PNG,
                size=ImageSize(width=image.width, height=image.height),
                byte_count=len(data),
            ),
            data=data,
        )
        return EditorResult(
            request_id=sent.request_id,
            capability_id=sent.capabilities.capability_id,
            status=EditorResultStatus.COMPLETED,
            candidate=candidate,
            provenance=RawCandidateProvenance(
                provenance_id="provenance-1",
                request_id=sent.request_id,
                capability_id=sent.capabilities.capability_id,
                raw_candidate_image_id="candidate-1",
                raw_candidate_sha256=digest,
                raw_candidate_byte_count=len(data),
                raw_candidate_retained=True,
            ),
        )

    async def close(self) -> None:
        return None


class Rig:
    """One runtime whose only route is the real Images Edit executor."""

    def __init__(
        self,
        project_tmp: Path,
        monkeypatch: pytest.MonkeyPatch,
        *,
        key: bool = True,
        global_edit: bool = False,
        route: dict[str, Any] | None = None,
        settings: dict[str, Any] | None = None,
        mask_encoding: str = "openai_alpha",
        reference_free: bool = True,
        generation_keys: tuple[str, ...] = (),
        auditor: Any = None,
        more_kinds: tuple[ChangeKindGrant, ...] = (),
        **resolved_options: Any,
    ) -> None:
        """``generation_keys`` are the generation-leg and extension keys to turn on, by field name.

        ``more_kinds`` widens the runtime's change-kind ceiling (a generation leg asks for some).
        """

        self.editor = EditorDouble()
        resolved = resolved_for(
            project_tmp,
            "http://127.0.0.1:9/v1",
            reference_free=reference_free,
            mask_encoding=mask_encoding,
            **resolved_options,
        )
        correction = resolved.settings.correction
        assert correction is not None
        dispatch = correction.planning_dispatch.model_copy(
            update={"unplanned_with_user_scope": key, **dict.fromkeys(generation_keys, True)}
        )
        resolved = replace(
            resolved,
            settings=resolved.settings.model_copy(
                update={
                    "correction": correction.model_copy(update={"planning_dispatch": dispatch}),
                    "policy": resolved.settings.policy.model_copy(
                        update={"allow_global_edit": global_edit}
                    ),
                }
            ),
        )
        self.capabilities = _load_route_capabilities(resolved, ROUTE)
        self.runtime: Any = composed_runtime(
            # A real auditor reads the stored images, which it accepts only below ``runs``.
            project_tmp if auditor is None else project_tmp / "runs",
            auditor=auditor,
            change_kind_ceiling=((WHOLE_IMAGE,) if global_edit else ()) + more_kinds,
        )
        self.runtime._settings = replace(
            self.runtime._settings,
            allow_global_edit=global_edit,
            job_timeout_seconds=120.0,
            max_source_image_pixels=WIDTH * HEIGHT,
        )
        self.store = self.runtime.store
        config = _openai_images_route_config(resolved, ROUTE)
        self.executor = executor_with_listener_envelope(
            monkeypatch,
            resolved=resolved,
            service_id=ROUTE,
            capabilities=self.capabilities,
            config=config,
            registry=SimpleNamespace(store=self.store, for_job_route=lambda *_args: None),
            runtime_loader=lambda: self.runtime,
            technical_profile=technical_profiles_from_runtime(resolved)[ROUTE],
            sam_client_factory=lambda: pytest.fail("a plan-less dispatch must not call SAM"),
            credential_provider=lambda: DUMMY_KEY,
            adapter_factory=self.editor.factory,
            prompt_token_counter=counter_for(config),
        )
        self.route = CandidateRoute(
            **{
                "service_id": ROUTE,
                "capability_id": self.capabilities.capability_id,
                "production_eligible": True,
                "evaluation_only": False,
                "resource_domain": "path-b-editor",
                "preservation_strategy": self.executor._technical_profile.preservation.name,
                "supports": self.executor.supports,
                "execute": self.executor.execute,
                "cancel_and_cleanup": self.executor.cancel_and_cleanup,
                "mask_free": self.capabilities.mask_transport is MaskTransport.NONE,
                "single_dispatch": True,
                "unplanned_prompt_fits": self.executor.unplanned_prompt_fits,
                "unplanned_references_fit": self.executor.unplanned_references_fit,
                **(route or {}),
            }
        )
        self.settings = replace(
            candidate_settings(),
            **{
                "ordered_service_ids": (ROUTE,),
                "review_mode": CandidateReviewMode.AUTOMATIC,
                "support_timeout_seconds": 30.0,
                "candidate_timeout_seconds": 60.0,
                "allow_global_edit": global_edit,
                "planning_dispatch_unplanned_with_user_scope": key,
                "planning_dispatch_generation_keys": enabled_generation_keys(dispatch),
                "planning_dispatch_extension_keys": enabled_extension_keys(dispatch),
                "gpu_ids": resolved.settings.execution.gpu_ids,
                "max_gpu_workers": resolved.settings.execution.max_gpu_workers,
                **(settings or {}),
            },
        )
        self.install((self.route,))
        self.runtime._automatic_authorizer = None

    def install(self, routes: tuple[CandidateRoute, ...]) -> None:
        """Replace the coordinator, as a restart with these routes would."""

        self.runtime._candidates = CandidateCoordinator(
            store=self.store,
            routes=routes,
            settings=replace(
                self.settings, ordered_service_ids=tuple(item.service_id for item in routes)
            ),
        )

    def planning(
        self,
        job_id: str,
        *,
        mask: bytes | None = MASK,
        source: bytes = SOURCE,
        policy: dict[str, Any] | None = None,
        **changes: Any,
    ) -> DurableCorrectionJob:
        """Submit one typed edit request and move it to PLANNING (``edit_job=None``: untyped)."""

        base = request(source)
        with Image.open(io.BytesIO(source)) as opened:
            width, height = opened.size
        submission = self.runtime.submit(
            base.model_copy(
                update={
                    "request_id": job_id,
                    "output_dir": f"runs/{job_id}",
                    "original_prompt": PROMPT,
                    "edit_job": "edit-v1",
                    "source_size": ImageSize(width=width, height=height),
                    "policy": base.policy.model_copy(update=policy or {}),
                    **changes,
                }
            ),
            actor_id="actor-1",
            source_bytes=source,
            source_media_type="image/png",
            reference_bundle=None,
            idempotency_key=f"submit-{job_id}",
            evaluated_at=datetime.now(UTC),
            user_mask=mask,
        )
        return self.store.transition(
            job_id, CorrectionJobState.PLANNING, expected_etag=submission.job.etag
        )

    def settle(
        self, job_id: str, *codes: str, generation_leg: bool = False
    ) -> DurableCorrectionJob:
        """Settle the planning stop the way ``execute_planning`` does."""

        return self.runtime._persist_planning_outcome(
            job_id, _blocked(job_id, *(codes or (STOP,))), generation_leg=generation_leg
        )

    async def run(self, job: DurableCorrectionJob) -> DurableCorrectionJob:
        if job.state is not CorrectionJobState.CANDIDATE_QUEUED:
            raise AssertionError(disposition(self.store, job.job_id)["reason_codes"])
        return await self.runtime.run_candidates(job.job_id, expected_etag=job.etag)

    def artifacts(self, job_id: str, kind: CorrectionArtifactKind) -> list[Any]:
        return [item for item in self.store.artifacts_for_job(job_id) if item.kind is kind]

    def replace_bytes(self, job_id: str, kind: CorrectionArtifactKind, data: bytes) -> None:
        """Serve other bytes for one stored artifact: a labelled tamper double.

        The store's own hash check would refuse a changed file first; this reaches the binding
        check behind it.
        """

        (item,) = self.artifacts(job_id, kind)
        real = self.store.read_artifact

        def tampered(artifact_id: str, *args: Any, **kwargs: Any) -> bytes:
            return data if artifact_id == item.artifact_id else real(artifact_id, *args, **kwargs)

        self.store.read_artifact = tampered
