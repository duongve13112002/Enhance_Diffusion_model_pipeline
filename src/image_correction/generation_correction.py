"""In-process generate-then-correct adapter (GEN-CORRECT, R-008, R-165).

Turns a :class:`generation_pipeline.CorrectionHandoff` into one correction job on this host's
durable dispatcher and waits for it. The correction job is planned from the generation job's
own trusted ledger and uses its frozen reference bundle: ``DurableCorrectionDispatcher
.submit_in_process`` hands both to the gate, which never calls the planner or the knowledge
client for them. This module sits outside every qualified evidence scope (the correction
modules never import generation code; this adapter imports both and is wired from
``generation_entry``).

Fail-closed rules: the correction source is the selected candidate's exact bytes (digest
checked against the handoff before submission); a frozen bundle is used only after its stored
service reply re-parses to the bundle ids the generation record names; a correction that
pauses for a person is reported as such and never waited on (the pipeline's heavy slot is not
held for a review); cancellation, timeout and release cancel a correction job that is still
running, and a job already terminal or paused for review is left alone.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import logging
from collections.abc import Mapping, Sequence
from contextlib import suppress
from typing import Any, Final, Literal, cast

from image_correction.add_counts import EDIT_COUNT_VERDICT_REQUIRED
from image_correction.audit_receipt import GeneratedSourceProof
from image_correction.auto_reference_client import (
    AutoReferenceClientError,
    RetrievedBundle,
    parse_stored_bundle,
)
from image_correction.auto_reference_evidence import AutoReferenceEvidence
from image_correction.auto_reference_stage import FrozenBundleInput
from image_correction.automatic_review import (
    AUTOMATIC_DISPOSITION_SCHEMA,
    read_partial_result,
)
from image_correction.best_effort_edit import PLANNING_TRIGGERS
from image_correction.candidate_text import TEXT_SCOPE_PLAN_SHA256, ReviewedTextScope
from image_correction.config import GenerationCorrectionSettings
from image_correction.contracts import CorrectionPolicy, CorrectionRequest, ImageSize
from image_correction.correction_gate import REVIEW_BUNDLE_INVALID, PriorGenerationMaterial
from image_correction.correction_jobs import (
    DELIVERABLE_KIND_COMPOSITE,
    DELIVERABLE_KIND_RAW,
    DELIVERABLE_KIND_RESTORED,
    CorrectionArtifactKind,
    CorrectionJobDriverError,
    CorrectionJobState,
    CorrectionJobStore,
    CorrectionJobStoreError,
    DurableCorrectionJob,
)
from image_correction.correction_jobs_api import (
    CorrectionJobSubmissionEnvelope,
    CorrectionUserMaskPart,
    DurableCorrectionDispatcher,
    applied_restoration,
)
from image_correction.correction_licence import delivered_licence
from image_correction.deliverable_label import REASON_VERIFIER_VIOLATION_UNPLANNED
from image_correction.generation_media_authority import CorrectionMediaInputs
from image_correction.generation_pipeline import (
    CorrectionHandoff,
    CorrectionOutcome,
    StageFailureError,
)
from image_correction.generation_planning import is_trusted_generation_ledger
from image_correction.generation_references import (
    frozen_bundle_withheld,
    frozen_kept_bindings,
    frozen_member_bindings,
)
from image_correction.json_depth import MAX_STORED_JSON_DEPTH, loads_bounded
from image_correction.knowledge_auto_bundles import GENERATION_PRINCIPAL_ID
from image_correction.licence_provenance import LicenceProvenanceError
from image_correction.observation_audit import (
    ATTESTED_VIOLATIONS_JSON,
    ATTESTED_VIOLATIONS_SHA256,
    attested_violations_json,
    attested_violations_sha256,
)
from image_correction.openai_images_editor import recordable_reason_codes
from image_correction.planning_dispatch import (
    EDIT_SCOPE_WHOLE_IMAGE,
    GENERATION_EDIT_SCOPE_KEY,
    GENERATION_JOB_METADATA_KEY,
    GENERATION_PLANNER_STOP_KEY,
    GENERATION_SOURCE_ORIGIN_KEY,
    IN_PROCESS_JOB_SUFFIX,
    PLANNER_STOP_UNUSABLE_REPLY,
    SCOPE_USER_MASK,
    SOURCE_ORIGIN_GENERATED,
    STAGE_PLANNER,
    TRIGGER_PLACEMENT_REFUSED,
    TRIGGER_TARGET_UNOBSERVED,
)
from image_correction.reference_dispatch import (
    EDIT_REFERENCE_PLAN_MISMATCH,
    EDIT_REFERENCE_PLAN_SHA256,
    EditDispatch,
    read_edit_dispatches,
    unique_edit_dispatches,
)
from image_correction.reference_pass_execution import (
    DISPATCHING_PASS_PHASES,
    EDIT_BATCH_DEADLINE_EXCEEDED,
    EDIT_BATCH_DEADLINE_SCHEMA,
    MULTIPASS_PASS_SCHEMA,
    VERIFICATION_PASS_PHASES,
)
from image_correction.requirement_reconciliation import (
    EDIT_WITHOUT_VIOLATION_REASON,
    OBSERVATION_DEPENDENCY_CONFLICT,
    PLAN_OPEN_QUESTIONS_REASON,
    PLAN_RETRIEVAL_PENDING_REASON,
    RECOMMENDATION_CONFLICT_REASON,
    VIOLATION_WITHOUT_EDIT_REASON,
)
from image_correction.user_mask import USER_MASK_MEDIA_TYPE, USER_MASK_ROLE
from image_correction.user_supplied_references import (
    USER_REFERENCE_CLOUD_DIGESTS_KEY,
    UserReferenceError,
    declare_user_references,
    stored_unsent_reason,
)

logger = logging.getLogger(__name__)

# Protocol-bound: the correction output sits inside the generation job's own artifact
# directory (the generation purge unlinks recorded files only, so it never reaches it).
_OUTPUT_LEAF: Final = "correction"
# Protocol-bound: polling cadence of the local job-row read, bounded by the stage timeout.
_POLL_SECONDS: Final = 0.25
# Safety-bound: an unreadable cap record counts as a cap (never as "no cap").
_CAP_RECORD_UNREADABLE: Final = "cap_record_unreadable"
# Protocol-bound: the correction job id and idempotency key derived from the generation job
# (the reserved in-process namespace of ``planning_dispatch.IN_PROCESS_JOB_ID``).
_KEY_SUFFIX: Final = "-correction-key"
# Protocol-bound upstream metadata key: digest of a count repair's verified counts (decision 930).
COUNT_REPAIR_FACTS_SHA256: Final = "count_repair_facts_sha256"
_MediaType = Literal["image/png", "image/jpeg", "image/webp"]
# Protocol-bound: the artifact kinds that hold a correction job's corrected image.
_RESULT_KINDS: Final = frozenset(
    {
        CorrectionArtifactKind.COMPOSITE_CANDIDATE,
        CorrectionArtifactKind.RAW_CANDIDATE,
        CorrectionArtifactKind.RESTORED_CANDIDATE,
    }
)
# Protocol-bound: correction store deliverable kinds for corrected images.
_RESULT_DELIVERABLE_KINDS: Final = frozenset(
    {
        DELIVERABLE_KIND_RAW,
        DELIVERABLE_KIND_COMPOSITE,
        DELIVERABLE_KIND_RESTORED,
    }
)
# Protocol-bound: the only artifact kinds a job holds when it ended before its reference stage
# (the submitted inputs and what planning itself records). Any other kind is a later step.
_BEFORE_REFERENCE_STAGE_KINDS: Final = frozenset(
    {
        CorrectionArtifactKind.REQUEST,
        CorrectionArtifactKind.SOURCE_IMAGE,
        CorrectionArtifactKind.USER_MASK,
        CorrectionArtifactKind.USER_REFERENCE_IMAGE,
        CorrectionArtifactKind.PLANNING_EVIDENCE,
        CorrectionArtifactKind.CLARIFICATION,
        CorrectionArtifactKind.AUTOMATIC_DISPOSITION,
    }
)
# Protocol-bound: the lead reason codes the correction gate gives only before it runs the
# reference stage: a failed planner or audit, or an audited plan its reconciliation stopped. A
# code missing here keeps the safe label (a binding mismatch).
_STOPS_BEFORE_REFERENCE_STAGE: Final = PLANNING_TRIGGERS | frozenset(
    {
        "audit_comparison_binding_mismatch",
        REASON_VERIFIER_VIOLATION_UNPLANNED,
        EDIT_COUNT_VERDICT_REQUIRED,
        "trusted_ledger_incomplete",
        "audit_replacement_binding_changed",
        "audit_attribute_binding_changed",
        "audit_requirement_semantics_changed",
        "observation_schema_invalid",
        "observation_ledger_mismatch",
        "observation_requirement_duplicate",
        "observation_requirement_missing",
        "observation_requirement_invented",
        "edit_requirement_invented",
        "observation_semantic_conflict",
        TRIGGER_TARGET_UNOBSERVED,
        "predicate_participant_missing",
        OBSERVATION_DEPENDENCY_CONFLICT,
        "observation_edit_coverage_incomplete",
        PLAN_OPEN_QUESTIONS_REASON,
        PLAN_RETRIEVAL_PENDING_REASON,
        VIOLATION_WITHOUT_EDIT_REASON,
        EDIT_WITHOUT_VIOLATION_REASON,
        RECOMMENDATION_CONFLICT_REASON,
    }
)
# Protocol-bound: codes of a gate stop that can come after the reference stage without its
# evidence (a failed stage, a refused review bundle, a refused reference roster), and the
# placement code the gate gives on both sides of the stage. Any of them voids the proof.
_REFERENCE_STAGE_POSSIBLE: Final = frozenset(
    {
        "auto_reference_stage_failed",
        REVIEW_BUNDLE_INVALID,
        EDIT_REFERENCE_PLAN_MISMATCH,
        TRIGGER_PLACEMENT_REFUSED,
    }
)


class GenerationCorrectionError(RuntimeError):
    """A correction could not be started or read back; ``code`` is a fixed reason."""

    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


def correction_job_id(generation_job_id: str) -> str:
    return generation_job_id + IN_PROCESS_JOB_SUFFIX


class InProcessGenerationCorrector:
    """The :class:`generation_pipeline.GenerationCorrector` over this host's dispatcher."""

    def __init__(
        self,
        *,
        dispatcher: DurableCorrectionDispatcher,
        store: CorrectionJobStore,
        settings: GenerationCorrectionSettings,
        output_root: str,
        poll_seconds: float = _POLL_SECONDS,
    ) -> None:
        if settings.mode != "after_generation" or settings.provider_profile_id is None:
            raise StageFailureError("correction_not_wired")
        self._dispatcher = dispatcher
        self._store = store
        self._settings = settings
        self._output_root = output_root.strip("/")
        self._poll_seconds = poll_seconds
        self._actors: dict[str, str] = {}

    # --- GenerationCorrector ---------------------------------------------------------

    async def correct(self, handoff: CorrectionHandoff) -> CorrectionOutcome:
        job_id = correction_job_id(handoff.job_id)
        self._actors[handoff.job_id] = handoff.actor_id
        envelope, prior = self._build(handoff, job_id)
        try:
            await self._dispatcher.submit_in_process(
                envelope,
                handoff.candidate_bytes,
                handoff.actor_id,
                prior=prior,
                user_references=handoff.user_references,
                **({} if handoff.user_mask is None else {"user_mask": handoff.user_mask[1]}),
            )
            job = await self._wait(job_id)
            # The terminal row is visible before its owner finishes writing the disposition.
            if (
                job.state.is_terminal
                and getattr(job, "candidate_review_mode", None) == "automatic"
                and not await self._dispatcher.wait_job_idle(job_id)
            ):
                raise GenerationCorrectionError("correction_result_missing")
        except asyncio.CancelledError:
            await asyncio.shield(self._cancel(job_id, handoff.actor_id))
            raise
        return await asyncio.to_thread(self._outcome, handoff, job_id, job, prior)

    async def release(self, job_id: str) -> None:
        """Cancel a correction job that is still running and wait until it is idle;
        idempotent and never raises."""

        actor = self._actors.pop(job_id, None)
        if actor is not None:
            with suppress(Exception):
                await self._stop(correction_job_id(job_id), actor)

    def job_id_for(self, job_id: str) -> str:
        return correction_job_id(job_id)

    async def abandon(self, job_id: str) -> None:
        """Stop the correction job of a generation job that a restart already ended.

        The actor is read from the correction job's own row (nothing is kept in memory across
        a restart); a missing or finished job is left alone."""

        correction = correction_job_id(job_id)
        job = await asyncio.to_thread(self._store.get_job, correction)
        if job is None or job.state.is_terminal:
            return
        await self._stop(correction, job.actor_id)

    async def result_bytes(self, correction_job: str, sha256: str) -> tuple[bytes, str]:
        """The stored corrected image the job record names by digest, with its media type.

        Only a composite or raw candidate artifact of that correction job whose recorded
        digest equals ``sha256`` is served; the store re-hashes the bytes on read."""

        def read() -> tuple[bytes, str]:
            for item in reversed(self._store.artifacts_for_job(correction_job)):
                if item.sha256 == sha256 and item.kind in _RESULT_KINDS:
                    if item.kind is CorrectionArtifactKind.RESTORED_CANDIDATE:
                        bound = self._store.read_deliverable(correction_job)
                        if bound is None or bound[0].artifact_id != item.artifact_id:
                            raise GenerationCorrectionError("correction_result_missing")
                        return bound[1], item.media_type
                    return self._store.read_artifact(item.artifact_id), item.media_type
            raise GenerationCorrectionError("correction_result_missing")

        return await asyncio.to_thread(read)

    async def aclose(self) -> None:
        """Cancel every correction job started here that is still tracked and wait for each
        to be idle, so none keeps running after the generation service has closed."""

        for job_id, actor in list(self._actors.items()):
            self._actors.pop(job_id, None)
            with suppress(Exception):
                await self._stop(correction_job_id(job_id), actor)

    async def _stop(self, job_id: str, actor_id: str) -> None:
        await self._cancel(job_id, actor_id)
        if not await self._dispatcher.wait_job_idle(job_id):
            logger.error("correction job %s still running after its cancel", job_id)

    # --- request building ------------------------------------------------------------

    def _build(
        self, handoff: CorrectionHandoff, job_id: str
    ) -> tuple[CorrectionJobSubmissionEnvelope, PriorGenerationMaterial]:
        if hashlib.sha256(handoff.candidate_bytes).hexdigest() != handoff.candidate_sha256:
            raise GenerationCorrectionError("source_byte_hash_mismatch")
        generated = handoff.generated_source
        if generated is not None and generated.sha256 != handoff.candidate_sha256:
            # Only the generation store states which bytes it proved; nothing here restates it.
            raise GenerationCorrectionError("generated_source_binding_mismatch")
        # Decision 1066: a planner that gave no usable plan leaves an empty ledger that names no
        # edit job. Only the handoff's own label admits one, and never one that holds a plan.
        planner_stop = handoff.planner_stop
        if planner_stop is not None:
            bound = (
                planner_stop == PLANNER_STOP_UNUSABLE_REPLY
                and handoff.edit_instruction is True
                and handoff.ledger.edit_job is None
                and not handoff.ledger.requirements
                and not is_trusted_generation_ledger(handoff.ledger)
            )
        else:
            bound = (
                type(handoff.edit_instruction) is bool
                and (handoff.ledger.edit_job is not None) == handoff.edit_instruction
            )
        if not bound:
            raise GenerationCorrectionError("edit_instruction_binding_mismatch")
        settings = self._settings
        bundle = handoff.bundle
        bundle_id, bundle_sha256 = handoff.frozen_service_ids
        metadata: dict[str, Any] = {
            GENERATION_JOB_METADATA_KEY: handoff.job_id,
            "candidate_index": handoff.candidate_index,
            "candidate_sha256": handoff.candidate_sha256,
            "ledger_sha256": handoff.ledger.sha256,
            "generation_bundle_sha256": None if bundle is None else bundle.sha256,
            "bundle_id": bundle_id,
            "bundle_sha256": bundle_sha256,
        }
        if handoff.source_generated:
            # The request digest binds it. An edit instruction always edits a supplied picture.
            if handoff.edit_instruction:
                raise GenerationCorrectionError("source_origin_binding_mismatch")
            metadata[GENERATION_SOURCE_ORIGIN_KEY] = SOURCE_ORIGIN_GENERATED
        if handoff.text_plan_sha256 is not None:
            metadata[TEXT_SCOPE_PLAN_SHA256] = handoff.text_plan_sha256
        if handoff.edit_scope is not None:
            # Decision 1052: the user's own scope, bound by the request digest. It never sets the
            # policy's ``allow_global_edit``, which stays the profile's permission.
            if handoff.edit_scope != EDIT_SCOPE_WHOLE_IMAGE or not handoff.edit_instruction:
                raise GenerationCorrectionError("edit_scope_binding_mismatch")
            metadata[GENERATION_EDIT_SCOPE_KEY] = handoff.edit_scope
        mask_part = None
        if handoff.user_mask is not None:
            declaration, mask = handoff.user_mask
            if (
                not handoff.edit_instruction
                or handoff.edit_scope is not None
                or declaration.media_type != USER_MASK_MEDIA_TYPE
                or hashlib.sha256(mask).hexdigest() != declaration.sha256
            ):
                raise GenerationCorrectionError("user_mask_integrity")
            metadata[GENERATION_EDIT_SCOPE_KEY] = SCOPE_USER_MASK
            mask_part = CorrectionUserMaskPart(
                role=USER_MASK_ROLE,
                media_type=declaration.media_type,
                sha256=declaration.sha256,
                byte_count=len(mask),
            )
        if planner_stop is not None:
            # Bound by the request digest: path B then needs ``after_unusable_planner_reply``.
            metadata[GENERATION_PLANNER_STOP_KEY] = planner_stop
        plan = handoff.edit_reference_plan
        if plan is not None:
            if (
                plan.source_sha256 != handoff.candidate_sha256
                or plan.bundle_sha256 != bundle_sha256
            ):
                raise GenerationCorrectionError("edit_reference_plan_mismatch")
            metadata[EDIT_REFERENCE_PLAN_SHA256] = plan.sha256
        if handoff.frozen_bundle_withheld is not None:
            metadata["frozen_bundle_withheld"] = handoff.frozen_bundle_withheld
        repair = handoff.count_repair
        if repair:
            # Decision 930: the request digest binds the verified counts the repair acts on.
            metadata[COUNT_REPAIR_FACTS_SHA256] = hashlib.sha256(
                json.dumps(
                    [item.document() for item in repair], sort_keys=True, separators=(",", ":")
                ).encode("utf-8")
            ).hexdigest()
        attested = handoff.attested_violations
        if attested:
            metadata[ATTESTED_VIOLATIONS_SHA256] = attested_violations_sha256(attested)
            if settings.attested_removal.route == "prompt_only":
                # Decision 943: the re-validation sites derive the attested ids from this text
                # (hash-checked against the digest above), never from the request flag alone.
                metadata[ATTESTED_VIOLATIONS_JSON] = attested_violations_json(attested)
        try:
            # E1c: the request digest binds the user references' order, digests and subjects.
            metadata.update(declare_user_references(handoff.user_references))
        except UserReferenceError as error:
            raise GenerationCorrectionError(error.code) from None
        comparison = handoff.user_reference_cloud_sha256s
        if type(comparison) is not tuple or (
            comparison
            and (
                not handoff.edit_instruction
                or handoff.allow_cloud is not True
                or not all(item.required is True for item in handoff.user_references)
                or not all(type(digest) is str for digest in comparison)
                or comparison != tuple(item.sha256 for item in handoff.user_references)
            )
        ):
            raise GenerationCorrectionError("user_reference_cloud_comparison_binding_mismatch")
        if comparison:
            metadata[USER_REFERENCE_CLOUD_DIGESTS_KEY] = ",".join(comparison)
        # The frozen contract mapping cannot be re-validated with a nested mapping inside.
        for key, value in sorted(handoff.generator_identity.items()):
            metadata[f"generator_{key}"] = value
        # The policy refuses an explicit null: a request that chose nothing leaves the field out.
        restore_choice: dict[str, Any] = (
            {} if handoff.keep_unchanged is None else {"keep_unchanged": handoff.keep_unchanged}
        )
        request = CorrectionRequest(
            request_id=job_id,
            original_prompt=handoff.original_prompt,
            enhanced_prompt=None,
            source_image_id=f"{handoff.job_id}-candidate-{handoff.candidate_index}",
            source_sha256=handoff.candidate_sha256,
            source_size=ImageSize(width=handoff.width, height=handoff.height),
            edit_job="edit-v1" if handoff.edit_instruction else None,
            user_selections={},
            explicit_reference_ids=(),
            policy=CorrectionPolicy(
                allow_cloud=handoff.allow_cloud,
                allow_pose_change=settings.permissions.pose_change,
                allow_layout_change=settings.permissions.layout_change,
                allow_global_edit=settings.permissions.global_edit,
                allow_partial_result=settings.permissions.partial_result,
                change_kinds=settings.permissions.change_kind_ceiling,
                # Decision 943: route prompt_only removes an attested negative whole-image; the
                # policy validator needs global_edit and an object_remove grant (config checks
                # both at load).
                attested_global_removal=settings.attested_removal.route == "prompt_only",
                preservation_mode=settings.preservation_mode,
                # Decision 930: a count repair runs its own (smaller or equal) round cap.
                max_edit_rounds=(
                    settings.count_repair.max_rounds if repair else settings.max_edit_rounds
                ),
                max_reference_images=settings.max_reference_images,
                # An explicit null asks for unlimited; the unset policy value would instead
                # follow the deployment cap.
                max_extra_vlm_calls=settings.max_extra_vlm_calls,
                extra_vlm_calls_unlimited=settings.max_extra_vlm_calls is None,
                **restore_choice,
            ),
            provider_profile_id=cast(str, settings.provider_profile_id),
            output_dir=f"{self._output_root}/{handoff.job_id}/{_OUTPUT_LEAF}",
            upstream_metadata=metadata,
        )
        envelope = CorrectionJobSubmissionEnvelope(
            idempotency_key=handoff.job_id + _KEY_SUFFIX,
            request=request,
            source_media_type=cast(_MediaType, handoff.media_type),
            source_byte_count=len(handoff.candidate_bytes),
            user_mask=mask_part,
        )
        prior = PriorGenerationMaterial(
            ledger=handoff.ledger,
            ledger_sha256=handoff.ledger.sha256,
            frozen_bundle=self._frozen(handoff),
            edit_reference_plan=plan,
            count_receipt=handoff.count_receipt,
            count_repair=repair,
            attested_violations=attested,
            attested_removal=settings.attested_removal.route,
            generated_source=(
                None
                if generated is None
                else GeneratedSourceProof(
                    correction_job_id=job_id,
                    source_sha256=generated.sha256,
                    generation_job_id=generated.job_id,
                    generation_prompt_sha256=generated.prompt_sha256,
                )
            ),
        )
        return envelope, prior

    @staticmethod
    def _frozen(handoff: CorrectionHandoff) -> FrozenBundleInput:
        """The generation job's service bundle, re-parsed and re-bound; None when it froze
        none or the pipeline withheld it (the stage then records text-only and never
        retrieves). A verified bundle whose service reply holds a reference the verification
        did not keep is refused here as well, so no unkept reference reaches the editor."""

        bundle = handoff.bundle
        if (
            bundle is None
            or bundle.service_bundle_sha256 is None
            or handoff.frozen_bundle_withheld is not None
        ):
            return FrozenBundleInput(
                retrieved=None,
                owner_principal=GENERATION_PRINCIPAL_ID,
                job_id=handoff.job_id,
                request_sha256="0" * 64,
            )
        if handoff.service_bundle_bytes is None or bundle.request_sha256 is None:
            raise GenerationCorrectionError("frozen_bundle_material_missing")
        try:
            service = parse_stored_bundle(handoff.service_bundle_bytes)
        except AutoReferenceClientError:
            raise GenerationCorrectionError("frozen_bundle_unreadable") from None
        if (
            service.bundle_id != bundle.service_bundle_id
            or service.bundle_sha256 != bundle.service_bundle_sha256
            or service.request_sha256 != bundle.request_sha256
            or service.job_id != handoff.job_id
            or service.ledger_sha256 != handoff.ledger.sha256
        ):
            raise GenerationCorrectionError("frozen_bundle_binding_mismatch")
        members = frozen_member_bindings(service)
        if (
            frozen_bundle_withheld(bundle, members, verification_on=bundle.catalogue_binding)
            is not None
        ):
            raise GenerationCorrectionError("frozen_bundle_unverified")
        kept = frozen_kept_bindings(bundle, members)
        member_ids = {item[3] for item in (members if kept is None else kept)}
        blobs = {
            blob_id: data
            for blob_id, data in handoff.reference_blobs.items()
            if blob_id in member_ids
        }
        route_bindings = {row.requirement_id: row for row in bundle.route_a}
        kept_requirements = {item[0] for item in kept or ()}

        def _catalogue_bound() -> bool:
            if not service.keywords or not all(
                row.concept_id is not None and row.concept_pool_sha256 is not None
                for row in service.keywords
            ):
                return False
            # Empty-pool catalogue freezes emit zero entries and skip reference
            # verification while still preserving concept authority on every row.
            if not any(row.entries for row in service.keywords):
                return (
                    not bundle.references
                    and getattr(bundle, "retrieval_failure", None) is None
                    and (
                        bundle.reference_verification is None
                        or bundle.reference_verification.status == "verified"
                    )
                )
            if (
                bundle.reference_verification is None
                or bundle.reference_verification.status != "verified"
            ):
                return False
            for row in service.keywords:
                if not row.entries:
                    continue
                binding = route_bindings.get(row.requirement_id)
                if (
                    binding is None
                    and kept is not None
                    and row.requirement_id not in kept_requirements
                    and any(not entry.reserve for entry in row.entries)
                ):
                    # Generation sent no picture of this item, so it has no Route A row. The
                    # stage refuses its entries by name; the other items keep their own proof.
                    continue
                if (
                    binding is None
                    or row.concept_id != binding.concept_id
                    or row.concept_pool_sha256 != binding.pool_sha256
                ):
                    return False
                if not any(not entry.reserve for entry in row.entries):
                    return False
                for entry in row.entries:
                    if entry.binding.reference_asset_id not in binding.asset_ids:
                        return False
                    # Allocation only records non-reserve sent entries in Route A `bound`;
                    # unused reserve slots stay constrained by `binding.asset_ids` above.
                    # An item generation refused is held back by ``kept_bindings`` instead.
                    identity = (
                        row.requirement_id,
                        entry.record_id,
                        entry.binding.reference_asset_id,
                        entry.blob.blob_id,
                    )
                    if (
                        not entry.reserve
                        and entry.record_id not in binding.bound
                        and (kept is None or identity in kept)
                    ):
                        return False
            return True

        catalogue_bound = _catalogue_bound()
        return FrozenBundleInput(
            retrieved=RetrievedBundle(
                bundle=service, bundle_bytes=handoff.service_bundle_bytes, blobs=blobs
            ),
            owner_principal=GENERATION_PRINCIPAL_ID,
            job_id=handoff.job_id,
            request_sha256=bundle.request_sha256,
            catalogue_bound=catalogue_bound,
            kept_bindings=kept,
        )

    # --- waiting and reading back ----------------------------------------------------

    async def _wait(self, job_id: str) -> DurableCorrectionJob:
        """Poll the durable row until the job is terminal or paused for a non-automatic review."""

        while True:
            job = await asyncio.to_thread(self._store.get_job, job_id)
            if job is None:
                raise GenerationCorrectionError("correction_job_missing")
            if job.state.is_terminal or (
                job.state.is_review_pause
                and getattr(job, "candidate_review_mode", None) != "automatic"
            ):
                return job
            await asyncio.sleep(self._poll_seconds)

    async def _cancel(self, job_id: str, actor_id: str) -> None:
        """Request a cancel of a job that is neither terminal nor paused (best effort)."""

        job = await asyncio.to_thread(self._store.get_job, job_id)
        if (
            job is None
            or job.state.is_terminal
            or (
                job.state.is_review_pause
                and getattr(job, "candidate_review_mode", None) != "automatic"
            )
        ):
            return
        try:
            await self._dispatcher.cancel(job_id, expected_etag=job.etag, actor_id=actor_id)
        except Exception as error:
            logger.error("correction job %s cancel failed: %s", job_id, type(error).__name__)

    def _outcome(
        self,
        handoff: CorrectionHandoff,
        job_id: str,
        job: DurableCorrectionJob,
        prior: PriorGenerationMaterial,
    ) -> CorrectionOutcome:
        """Read the durable record back: the source digest from the stored source artifact,
        the bundle ids from the stored automatic bundle, the result digest from the last
        composite or raw candidate. Anything unreadable is an empty value, which the
        orchestrator's binding check then refuses."""

        artifacts = self._store.artifacts_for_job(job_id)
        source = [item for item in artifacts if item.kind is CorrectionArtifactKind.SOURCE_IMAGE]
        bundles = [
            item for item in artifacts if item.kind is CorrectionArtifactKind.AUTO_REFERENCE_BUNDLE
        ]
        finals = [item for item in artifacts if item.kind in _RESULT_KINDS]
        bundle_id: str | None = None
        bundle_sha: str | None = None
        ledger_sha = prior.ledger.sha256
        if bundles:
            stored = parse_stored_bundle(self._store.read_artifact(bundles[-1].artifact_id))
            bundle_id, bundle_sha, ledger_sha = (
                stored.bundle_id,
                stored.bundle_sha256,
                stored.ledger_sha256,
            )
        caps, frozen_reuse = _automatic_reference_status(
            self._store, artifacts, (bundle_id, bundle_sha, prior.ledger_sha256)
        )
        delivered, cause = verified_automatic_pass(self._store, job, job_id, artifacts, finals)
        if delivered is not None and caps:
            cause = "capped"
        offered_sha256, offered_label = self._offered_image(job_id, job, finals)
        result_sha256 = delivered or (finals[-1].sha256 if finals else None)
        licence: tuple[dict[str, Any], ...] = ()
        licence_unreadable = False
        # A bound pass can be accepted with nothing offered (no stored deliverable record), so a
        # claimed pass reads the licence too and a record it cannot read is said, never omitted.
        if offered_sha256 is not None or delivered is not None:
            try:
                licence = tuple(
                    delivered_licence(self._store, job_id, must_deliver=delivered is not None)
                )
            except LicenceProvenanceError:
                licence_unreadable = True
        return CorrectionOutcome(
            correction_job_id=job_id,
            state=job.state.value,
            reason_code=job.reason_code,
            candidate_reason_codes=_last_candidate_reasons(self._store, job_id),
            source_sha256=source[-1].sha256 if source else "",
            ledger_sha256=ledger_sha,
            bundle_id=bundle_id,
            bundle_sha256=bundle_sha,
            result_sha256=result_sha256,
            cap_reasons=caps,
            frozen_reused_under_unproven_negation=frozen_reuse,
            reference_payload=_stored_reference_payload(self._store, job_id, artifacts),
            bundle_not_reached=_ended_before_reference_stage(self._store, job, artifacts),
            media_inputs=_stored_correction_media(
                self._store,
                job_id,
                artifacts,
                handoff.candidate_sha256,
                frozenset(item for item in (result_sha256, offered_sha256) if item is not None),
            ),
            # A pass is only what the correction job itself recorded as an automatic pass
            # (never a bare ``completed`` state, which a human review could also reach).
            passed=delivered is not None and not caps,
            unverified_reason=cause,
            partial_result=None if delivered is not None else read_partial_result(self._store, job),
            delivered_sha256=offered_sha256,
            delivered_label=offered_label,
            keep_unchanged=applied_restoration(self._store, job_id),
            user_references_not_sent=stored_unsent_reason(self._store, job_id),
            licence=licence,
            licence_unreadable=licence_unreadable,
            text_scope=(
                _delivered_text_scope(self._store, job_id, artifacts, delivered, handoff)
                if delivered is not None and handoff.text_plan_sha256 is not None
                else None
            ),
        )

    def _offered_image(
        self, job_id: str, job: DurableCorrectionJob, finals: Sequence[Any]
    ) -> tuple[str | None, dict[str, object] | None]:
        """The digest and label record the correction store itself bound to the image it
        delivers (decision 384(3)), only for an image :meth:`result_bytes` can serve.

        A job without a deliverable, one whose deliverable is the unedited source (the same
        bytes as the generation candidate) and a record that cannot be read offer nothing."""

        if job.state not in {CorrectionJobState.COMPLETED, CorrectionJobState.COMPLETED_UNVERIFIED}:
            return None, None
        try:
            deliverable = self._store.current_deliverable(job_id)
        except CorrectionJobStoreError:
            return None, None
        if (
            deliverable is None
            or deliverable.kind not in _RESULT_DELIVERABLE_KINDS
            or deliverable.sha256 not in {item.sha256 for item in finals}
        ):
            return None, None
        return deliverable.sha256, deliverable.label.record()


def verified_automatic_pass(
    store: CorrectionJobStore,
    job: DurableCorrectionJob,
    job_id: str,
    artifacts: Sequence[Any],
    finals: Sequence[Any],
) -> tuple[str | None, str | None]:
    """``(delivered image digest, None)`` for a correction job whose stored disposition
    says it passed its automatic checks, else ``(None, cause)`` (fail closed on anything
    else; the cause is a fixed code, ``None`` when the job is not ``completed`` at all).

    The record must name this job, the automatic review mode, the ``completed`` terminal,
    a pass without a mandatory violation, unverifiable check or failed preservation, and
    its delivered image digest (``candidate_sha256``, the composite final when one exists)
    must be one of the job's own stored final images. Shared by this adapter and the R3-E2E
    edit driver (``edit_e2e_service``), so both read a pass the same way.
    """

    if job.state is not CorrectionJobState.COMPLETED:
        return None, None
    records = [
        item for item in artifacts if item.kind is CorrectionArtifactKind.AUTOMATIC_DISPOSITION
    ]
    if not records:
        return None, "disposition_missing"
    try:
        document = loads_bounded(
            store.read_artifact(records[-1].artifact_id),
            max_depth=MAX_STORED_JSON_DEPTH,
        )
    except (ValueError, OSError):
        return None, "disposition_unreadable"
    if not isinstance(document, Mapping):
        return None, "disposition_unreadable"
    delivered = document.get("delivered_candidate")
    if (
        document.get("schema") != AUTOMATIC_DISPOSITION_SCHEMA
        or document.get("job_id") != job_id
        or document.get("review_mode") != "automatic"
        or document.get("gate_id") != "automatic_pass"
        or document.get("outcome") != "passed_automated_checks"
        or document.get("terminal_state") != "completed"
        or document.get("passed_automated_checks") is not True
        or document.get("defect_reasons") != []
        or not isinstance(delivered, Mapping)
        or delivered.get("mandatory_violated") != 0
        or delivered.get("mandatory_unverifiable") != 0
        or delivered.get("mandatory_preservation_failed") != 0
    ):
        return None, "not_an_automatic_pass"
    # ``result_sha256`` of the ranking record is the final report's digest, not an image.
    digest = delivered.get("candidate_sha256")
    if not isinstance(digest, str):
        return None, "delivered_digest_missing"
    if digest not in {item.sha256 for item in finals}:
        return None, "delivered_digest_not_stored"
    if any(
        item.sha256 == digest and item.kind is CorrectionArtifactKind.RESTORED_CANDIDATE
        for item in finals
    ):
        try:
            restored = store.read_deliverable(job_id)
        except (CorrectionJobStoreError, ValueError, OSError):
            return None, "disposition_unreadable"
        if restored is None or restored[0].sha256 != digest or not restored[0].label.is_pass:
            return None, "not_an_automatic_pass"
    return digest, None


def _delivered_text_scope(
    store: CorrectionJobStore,
    job_id: str,
    artifacts: Sequence[Any],
    digest: str,
    handoff: CorrectionHandoff,
) -> ReviewedTextScope | None:
    """Read only the exact final report selected by the automatic disposition."""
    dispositions = [
        row for row in artifacts if row.kind is CorrectionArtifactKind.AUTOMATIC_DISPOSITION
    ]
    if not dispositions:
        return None
    try:
        saved = loads_bounded(
            store.read_artifact(dispositions[-1].artifact_id), max_depth=MAX_STORED_JSON_DEPTH
        )
        delivered = saved.get("delivered_candidate")
        if saved.get("job_id") != job_id or delivered.get("candidate_sha256") != digest:
            return None
        report = next(
            (
                row
                for row in artifacts
                if row.kind is CorrectionArtifactKind.FINAL_REPORT
                and row.artifact_id == delivered.get("result_artifact_id")
                and row.sha256 == delivered.get("result_sha256")
            ),
            None,
        )
        if report is None:
            return None
        payload = store.read_artifact(report.artifact_id)
        if hashlib.sha256(payload).hexdigest() != report.sha256:
            return None
        document = loads_bounded(payload, max_depth=MAX_STORED_JSON_DEPTH)
        if document.get("job_id") != job_id:
            return None
        scope = ReviewedTextScope.model_validate_json(json.dumps(document.get("text_scope")))
        if (
            scope.plan_sha256 == handoff.text_plan_sha256
            and scope.source_sha256 == handoff.candidate_sha256
            and scope.candidate_sha256 == digest
            and (scope.size.width, scope.size.height) == (handoff.width, handoff.height)
        ):
            return scope
    except (AttributeError, ValueError, OSError, CorrectionJobStoreError):
        pass
    return None


def automatic_cap_reasons(store: CorrectionJobStore, artifacts: Any) -> tuple[str, ...]:
    """The automatic-reference cap reasons of the stored planning evidence; a record that
    exists but cannot be read counts as capped."""

    return _automatic_reference_status(store, artifacts)[0]


def _last_candidate_reasons(store: CorrectionJobStore, job_id: str) -> tuple[str, ...]:
    """The fixed reason codes of the last stored candidate; diagnostic only, so a record that
    cannot be read yields none and never changes the outcome."""

    try:
        candidates = store.candidates_for_job(job_id)
    except (CorrectionJobStoreError, ValueError, CorrectionJobDriverError) as error:
        logger.warning("correction job %s candidates unreadable: %s", job_id, type(error).__name__)
        return ()
    return recordable_reason_codes(candidates[-1].reason_codes) if candidates else ()


def _automatic_reference_status(
    store: CorrectionJobStore,
    artifacts: Any,
    expected_bundle: tuple[str | None, str | None, str] | None = None,
) -> tuple[tuple[str, ...], bool]:
    """Read caps and verify any reuse label against the stored bundle and prior ledger."""

    for item in reversed(list(artifacts)):
        if item.kind not in {
            CorrectionArtifactKind.PLANNING_EVIDENCE,
            CorrectionArtifactKind.PLAN_REVIEW_BUNDLE,
        }:
            continue
        try:
            document = loads_bounded(
                store.read_artifact(item.artifact_id), max_depth=MAX_STORED_JSON_DEPTH
            )
            found = _find_automatic_reference_evidence(document)
            if found is None:
                continue
            check_reuse = (
                expected_bundle is not None and "frozen_reused_under_unproven_negation" in found
            )
            if "catalogue_selection" not in found and not check_reuse:
                return tuple(found["cap_reasons"]), False
            evidence = AutoReferenceEvidence.model_validate(found)
            if not check_reuse:
                return evidence.cap_reasons, False
            if (
                evidence.bundle_id,
                evidence.bundle_sha256,
                evidence.ledger_sha256,
            ) != expected_bundle:
                return (_CAP_RECORD_UNREADABLE,), False
            return evidence.cap_reasons, evidence.frozen_reused_under_unproven_negation
        except Exception:
            return (_CAP_RECORD_UNREADABLE,), False
    return (), False


def _ended_before_reference_stage(
    store: CorrectionJobStore, job: DurableCorrectionJob, artifacts: Sequence[Any]
) -> bool:
    """Whether the stored record proves that the job ended before its reference stage, so a
    missing bundle means "not stored yet" and not "another bundle".

    An allowlist: the job is terminal without completing, holds only artifacts written before
    that stage, and holds planning evidence. All of that evidence is readable, has no reference
    record and names a stop the gate makes only before the stage: one before the audit call
    (``first_stop``), or a lead reason in ``_STOPS_BEFORE_REFERENCE_STAGE``, in both cases with
    no code of ``_REFERENCE_STAGE_POSSIBLE``. A job without planning evidence (a planning
    timeout, a cancellation, an escaped error, a restart) cannot say whether the stage ran."""

    if not job.state.is_terminal or job.state in {
        CorrectionJobState.COMPLETED,
        CorrectionJobState.COMPLETED_UNVERIFIED,
    }:
        return False
    if any(item.kind not in _BEFORE_REFERENCE_STAGE_KINDS for item in artifacts):
        return False
    proven = False
    for item in artifacts:
        if item.kind is not CorrectionArtifactKind.PLANNING_EVIDENCE:
            continue
        try:
            document = loads_bounded(
                store.read_artifact(item.artifact_id), max_depth=MAX_STORED_JSON_DEPTH
            )
        except (ValueError, OSError, CorrectionJobStoreError):
            return False
        if not isinstance(document, Mapping) or document.get("auto_references") is not None:
            return False
        reasons = document.get("reason_codes")
        if (
            not isinstance(reasons, list)
            or not reasons
            or not all(isinstance(code, str) for code in reasons)
            or not _REFERENCE_STAGE_POSSIBLE.isdisjoint(reasons)
        ):
            return False
        first_stop = document.get("first_stop")
        stage = first_stop.get("stage") if isinstance(first_stop, Mapping) else None
        if stage != STAGE_PLANNER and reasons[0] not in _STOPS_BEFORE_REFERENCE_STAGE:
            return False
        proven = True
    return proven


def _stored_reference_payload(
    store: CorrectionJobStore,
    job_id: str,
    artifacts: Any,
) -> Mapping[str, object] | None:
    for item in reversed(list(artifacts)):
        if item.kind is not CorrectionArtifactKind.FINAL_REPORT:
            continue
        try:
            document = loads_bounded(
                store.read_artifact(item.artifact_id),
                max_depth=MAX_STORED_JSON_DEPTH,
            )
            payload = document.get("reference_payload")
        except (ValueError, AttributeError, CorrectionJobStoreError):
            return None
        if not isinstance(payload, dict):
            return None
        saved = document.get("reference_dispatch_receipts")
        if saved is not None:
            try:
                receipts = read_edit_dispatches(job_id, saved)
            except ValueError:
                return None
            available = payload.get("dispatch_evidence") != "legacy_unavailable"
            if available and payload.get("dispatches") != len(receipts):
                return None
        elif payload.get("dispatches"):
            return {
                **payload,
                "legacy_dispatches": payload["dispatches"],
                "dispatches": None,
                "dispatch_evidence": "legacy_unavailable",
            }
        return payload
    return None


def _stored_correction_media(
    store: CorrectionJobStore,
    job_id: str,
    artifacts: Sequence[Any],
    source_sha256: str,
    result_sha256s: frozenset[str],
) -> CorrectionMediaInputs | None:
    """Read every bound attempt, including the nested passes of each report."""
    outputs: set[str] = set()

    def collect(document: Any, *, verification_only: bool = False) -> tuple[EditDispatch, ...]:
        if not isinstance(document, dict) or document.get("job_id") != job_id:
            raise ValueError("correction media report identity")
        candidate = document.get("candidate")
        if isinstance(candidate, dict) and isinstance(candidate.get("sha256"), str):
            outputs.add(candidate["sha256"])
        composite = document.get("composite")
        if isinstance(composite, dict):
            digest = composite["provenance"]["final_sha256"]
            if isinstance(digest, str):
                outputs.add(digest)
        payload = document.get("reference_payload")
        if payload is not None and not isinstance(payload, dict):
            raise ValueError("correction media payload")
        rows = document.get("reference_dispatch_receipts")
        receipts = () if rows is None else read_edit_dispatches(job_id, rows)
        if payload is not None and (
            payload.get("dispatch_evidence") == "legacy_unavailable"
            or payload.get("dispatches") != len(receipts)
        ):
            raise ValueError("correction media dispatch count")
        if receipts and payload is None:
            raise ValueError("correction media dispatch payload missing")
        children = tuple(document.get("multipass", ())) + tuple(document.get("edit_rounds", ()))
        nested = unique_edit_dispatches(
            job_id, (receipt for child in children for receipt in collect(child))
        )
        if not set(nested) <= set(receipts):
            raise ValueError("correction media nested dispatch missing")
        if not receipts and not (
            verification_only
            or document.get("terminal_stage") in {"plan", "support", "preflight", "compile"}
            or (
                document.get("terminal_stage") == "edit"
                and candidate is None
                # The execution-control check at EDIT runs before opening the editor scope.
                and document.get("reason_codes")
                in (["execution_control_failed"], ["cancellation_requested"], ["deadline_exceeded"])
            )
            or (
                document.get("status") == "unsupported"
                and document.get("candidate") is None
                and document.get("editor_logical_calls") == 0
                and document.get("editor_transport_attempts") == 0
            )
        ):
            raise ValueError("correction media missing dispatch proof")
        return receipts

    try:
        reports = {
            item.artifact_id: item
            for item in artifacts
            if item.kind is CorrectionArtifactKind.FINAL_REPORT and item.job_id == job_id
        }
        sources = {
            item.sha256
            for item in artifacts
            if item.kind is CorrectionArtifactKind.SOURCE_IMAGE and item.job_id == job_id
        }
        finals = {
            item.sha256
            for item in artifacts
            if item.kind in _RESULT_KINDS and item.job_id == job_id
        }
        if sources != {source_sha256} or not result_sha256s or not result_sha256s <= finals:
            return None
        attempts = store.candidates_for_job(job_id)
        attempt_ids = {item.result_artifact_id for item in attempts}
        if not attempts or not attempt_ids <= set(reports):
            return None
        dispatches: list[EditDispatch] = []
        for attempt in attempts:
            report = reports[attempt.result_artifact_id]
            data = store.read_artifact(report.artifact_id)
            if (
                attempt.job_id != job_id
                or hashlib.sha256(data).hexdigest() != attempt.result_sha256
                or report.sha256 != attempt.result_sha256
            ):
                return None
            dispatches.extend(collect(loads_bounded(data, max_depth=MAX_STORED_JSON_DEPTH)))
        # Multipass execution persists pass and verification reports before continuing. They
        # are independently owned FINAL_REPORT artifacts, not candidate-attempt index rows.
        for artifact_id, artifact in reports.items():
            if artifact_id in attempt_ids:
                continue
            data = store.read_artifact(artifact_id)
            if hashlib.sha256(data).hexdigest() != artifact.sha256:
                return None
            document = loads_bounded(data, max_depth=MAX_STORED_JSON_DEPTH)
            if not isinstance(document, dict):
                return None
            if document.get("schema_version") == MULTIPASS_PASS_SCHEMA:
                # The producer owns the phase split; an unknown phase gives no proof.
                phase = document.get("phase")
                if phase in DISPATCHING_PASS_PHASES:
                    dispatches.extend(collect(document.get("result")))
                elif phase in VERIFICATION_PASS_PHASES:
                    dispatches.extend(collect(document.get("result"), verification_only=True))
                else:
                    return None
            elif not (
                document.get("schema_version") == EDIT_BATCH_DEADLINE_SCHEMA
                and document.get("reason_code") == EDIT_BATCH_DEADLINE_EXCEEDED
            ):
                return None
        if not result_sha256s <= outputs:
            return None
        inputs: list[tuple[str, str]] = []
        reference_inputs: list[tuple[str, str]] = []
        user_digests: set[str] = set()
        for dispatch in unique_edit_dispatches(job_id, dispatches):
            if (
                dispatch.source_sha256 is None
                or dispatch.source_original_sha256 is None
                or dispatch.source_original_sha256 not in outputs | sources
            ):
                return None
            inputs.append((dispatch.source_original_sha256, dispatch.source_sha256))
            for automatic, bindings in ((True, dispatch.automatic), (False, dispatch.user)):
                for binding in bindings:
                    if binding.original_sha256 is None or binding.sent_sha256 is None:
                        return None
                    if binding.blob_sha256 not in {
                        binding.original_sha256,
                        binding.prepared_sha256,
                        binding.sent_sha256,
                    }:
                        return None
                    reference_inputs.append((binding.original_sha256, binding.sent_sha256))
                    if binding.prepared_sha256 is not None:
                        reference_inputs.append((binding.original_sha256, binding.prepared_sha256))
                    if not automatic:
                        user_digests.add(binding.original_sha256)
        if not inputs:
            return None
        return CorrectionMediaInputs(
            job_id,
            source_sha256,
            result_sha256s,
            tuple(reference_inputs),
            tuple(inputs),
            frozenset(user_digests),
        )
    except (ValueError, TypeError, KeyError, AttributeError, CorrectionJobStoreError, OSError):
        return None


def _find_automatic_reference_evidence(document: object) -> Mapping[str, Any] | None:
    if not isinstance(document, Mapping):
        return None
    auto = document.get("auto_references")
    if isinstance(auto, Mapping):
        caps = auto.get("cap_reasons")
        if "catalogue_selection" in auto or (
            isinstance(caps, list) and all(isinstance(item, str) for item in caps)
        ):
            return auto
    for value in document.values():
        found = _find_automatic_reference_evidence(value)
        if found is not None:
            return found
    return None


__all__ = [
    "GenerationCorrectionError",
    "InProcessGenerationCorrector",
    "automatic_cap_reasons",
    "correction_job_id",
    "verified_automatic_pass",
]
