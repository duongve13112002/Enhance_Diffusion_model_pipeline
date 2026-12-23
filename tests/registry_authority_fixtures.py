"""Test-owned durable registries for visual authority boundary tests."""

import atexit
import hashlib
import io
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any, Self
from uuid import uuid4

from PIL import Image

from image_correction.audit_plan import AuditPlanValidationContext
from image_correction.contracts import (
    CorrectionPolicy,
    CorrectionRequest,
    CorrectionRequestV06,
    ImageSize,
)
from image_correction.correction_gate import CorrectionReviewBundle
from image_correction.correction_jobs import (
    CorrectionArtifactKind,
    CorrectionJobStore,
    CorrectionStoreLimits,
)
from image_correction.evaluation_replay import ReviewedPlanReplay
from image_correction.image_headers import read_encoded_image_header
from image_correction.reference_bundles import (
    BundleStatus,
    FrozenReferenceBundle,
    FrozenReferenceEntry,
    _digest,
)
from image_correction.requirement_ledger import LEDGER_CONTRACT_VERSION, RequirementLedger
from image_correction.requirement_reconciliation import reconcile_audit_plan
from image_correction.reviewed_authorizations import ReviewedExecutionRegistry
from image_correction.support_assembly import SupportAssemblyRequest, policy_sha256
from tests.conftest import register_test_cleanup
from tests.fixture_cleanup import OwnedFixtureDirectory


def review_context():
    return AuditPlanValidationContext(
        original_prompt="Fix item",
        policy=CorrectionPolicy(preservation_mode="semantic", max_extra_vlm_calls=1),
    )


def request_artifacts(
    plan: ReviewedPlanReplay,
    context: AuditPlanValidationContext,
    source_bytes: bytes | None = None,
    *,
    request_id: str = "job-1",
    source_image_id: str = "source-1",
) -> tuple[CorrectionRequest, bytes]:
    if source_bytes is None:
        stream = io.BytesIO()
        Image.new("RGB", (8, 8), (10, 20, 30)).save(stream, format="PNG")
        source_bytes = stream.getvalue()
    assert hashlib.sha256(source_bytes).hexdigest() == plan.provenance.source_sha256
    header = read_encoded_image_header(source_bytes, max_image_pixels=16_777_216)
    request = CorrectionRequest(
        request_id=request_id,
        original_prompt=context.original_prompt,
        source_image_id=source_image_id,
        source_sha256=plan.provenance.source_sha256,
        source_size=ImageSize(width=header.width, height=header.height),
        user_selections={},
        explicit_reference_ids=(),
        policy=context.policy,
        provider_profile_id="test-profile",
        output_dir=f"runs/{request_id}",
        upstream_metadata={"fixture": "authorization"},
    )
    return request, source_bytes


def request_for_reviewed_support(
    support: SupportAssemblyRequest, original_prompt: str
) -> CorrectionRequest:
    """Build the correction-route request for the test's authorized support."""
    request, _ = request_artifacts(
        support.reviewed_plan,
        AuditPlanValidationContext(original_prompt=original_prompt, policy=support.policy),
        support.source_bytes,
        request_id=support.job_id,
        source_image_id=support.source_image_id,
    )
    return request


def request_digest(request_bytes, source_bytes, reference_bytes=b""):
    return hashlib.sha256(
        b"correction-request-v1\0"
        + request_bytes
        + b"\0"
        + hashlib.sha256(source_bytes).digest()
        + b"\0"
        + hashlib.sha256(reference_bytes).digest()
    ).hexdigest()


def review_bundle(plan: ReviewedPlanReplay, context=None):
    """Complete synthetic model declarations; never a production approval."""
    context = context or review_context()
    provenance = plan.provenance
    ledger = RequirementLedger.model_validate(
        {
            "contract_version": LEDGER_CONTRACT_VERSION,
            "ledger_id": "test-ledger",
            "original_prompt_id": "original_prompt",
            "original_prompt_sha256": provenance.prompt_sha256,
            "status": "complete",
            "coverage_verdict": "trusted",
            "model_coverage_complete": True,
            # As in production, the ledger and the plan of an edit job carry the same marker.
            **({} if plan.plan.edit_job is None else {"edit_job": plan.plan.edit_job}),
            "requirements": [
                {
                    "id": item.id,
                    "kind": item.kind,
                    "text": item.text,
                    "depends_on": item.depends_on,
                    "model_atomic": True,
                    "source": {
                        "prompt_id": "original_prompt",
                        "prompt_sha256": provenance.prompt_sha256,
                        "locator": "test-fixture",
                        "excerpt": item.source.span,
                        "excerpt_sha256": hashlib.sha256(item.source.span.encode()).hexdigest(),
                        "extraction_method": "local",
                        "provider_id": "local",
                    },
                }
                for item in plan.plan.requirements
            ],
        }
    )
    return CorrectionReviewBundle(
        request_id="job-1",
        original_prompt_id=ledger.original_prompt_id,
        original_prompt_sha256=provenance.prompt_sha256,
        source_image_id="source-1",
        source_sha256=provenance.source_sha256,
        policy_sha256=policy_sha256(context.policy),
        ledger_sha256=ledger.sha256,
        ledger=ledger,
        audit_plan_sha256=provenance.plan_sha256,
        audit_plan=plan.plan,
        reconciliation=reconcile_audit_plan(ledger, plan.plan),
    )


class RegistryAuthorityResult(tuple):
    """Tuple (registry, authority) that manages directory cleanup at teardown."""

    def __new__(
        cls,
        registry: ReviewedExecutionRegistry,
        authority: Any,
        *,
        directory: Path | None = None,
        cleanup_fn: Callable[[], None] | None = None,
    ) -> Self:
        return super().__new__(cls, (registry, authority))

    def __init__(
        self,
        registry: ReviewedExecutionRegistry,
        authority: Any,
        *,
        directory: Path | None = None,
        cleanup_fn: Callable[[], None] | None = None,
    ) -> None:
        self._directory = directory
        self._cleanup_fn = cleanup_fn
        self._closed = False

    @property
    def directory(self) -> Path | None:
        return self._directory

    def close(self) -> None:
        if not self._closed:
            self._closed = True
            if self._cleanup_fn is not None:
                self._cleanup_fn()

    def __enter__(self) -> Self:
        return self

    def __exit__(self, exc_type: object, exc_val: object, exc_tb: object) -> None:
        self.close()


def review_registry(
    root: Path,
    plan: ReviewedPlanReplay,
    *,
    policy=None,
    reference_requirement_allowlist=None,
    source_bytes=None,
    reference_bindings=(),
    resolved=None,
):
    context = review_context()
    context_payload = context.model_dump(mode="python")
    if policy is not None:
        context_payload["policy"] = policy
    if reference_requirement_allowlist is not None:
        context_payload["reference_ids"] = frozenset(reference_requirement_allowlist)
        context_payload["reference_requirement_allowlist"] = reference_requirement_allowlist
    context = AuditPlanValidationContext.model_validate(context_payload)
    request, source_bytes = request_artifacts(plan, context, source_bytes)
    review = review_bundle(plan, context)
    reference_bytes = b""
    if reference_bindings:
        request, frozen = request_with_references(request, review.ledger, reference_bindings)
        reference_bytes = frozen.model_dump_json().encode()
    request_bytes = request.model_dump_json().encode()
    from tests.fixture_cleanup import fixture_root_for

    owned = OwnedFixtureDirectory.create(
        root, f"visual-registry-{uuid4().hex}", fixture_root=fixture_root_for(root)
    )
    directory = owned.directory
    try:
        if not register_test_cleanup(owned.cleanup):
            atexit.register(owned.cleanup)
        store = CorrectionJobStore(
            root,
            directory / "store.sqlite3",
            directory / "artifacts",
            CorrectionStoreLimits(
                busy_timeout_ms=500,
                handoff_max_attempts=3,
                handoff_retry_backoff_seconds=0.05,
                max_transaction_records=3,
                max_recovery_jobs=10,
                retention_seconds=60,
            ),
        )
        store.create_job(
            "job-1",
            actor_id="reviewer",
            idempotency_key="submit",
            request_sha256=request_digest(request_bytes, source_bytes, reference_bytes),
            deadline_at=datetime.now(UTC) + timedelta(minutes=5),
        )
        store.add_artifact(
            "job-1", CorrectionArtifactKind.REQUEST, "application/json", request_bytes
        )
        store.add_artifact("job-1", CorrectionArtifactKind.SOURCE_IMAGE, "image/png", source_bytes)
        if reference_bytes:
            store.add_artifact(
                "job-1",
                CorrectionArtifactKind.REFERENCE_BUNDLE,
                "application/json",
                reference_bytes,
            )
        provenance = plan.provenance
        record, _ = store.add_artifact(
            "job-1",
            CorrectionArtifactKind.PLAN_REVIEW_BUNDLE,
            "application/json",
            review.model_dump_json().encode(),
        )
        registry = ReviewedExecutionRegistry(
            store, config_sha256=provenance.config_sha256, resolved=resolved
        )
        authority = registry.resolve_review_bundle(
            "job-1",
            actor_id="reviewer",
            expected_bundle_sha256=record.sha256,
            audit_context=context,
        )
        return RegistryAuthorityResult(
            registry, authority, directory=directory, cleanup_fn=owned.cleanup
        )
    except BaseException:
        owned.cleanup()
        raise


def request_with_references(request, ledger, bindings):
    """Complete synthetic reference rights for the test-owned pre-registration store."""
    entries = tuple(
        FrozenReferenceEntry(
            **{
                name: getattr(binding, name)
                for name in (
                    "requirement_id",
                    "binding_id",
                    "reference_asset_id",
                    "reference_version_id",
                    "reference_sha256",
                    "reference_role",
                    "binding_strength",
                    "allowed_transfers",
                )
            },
            source_assertion_id=None,
            selector=None,
            rights_policy_id="test-rights",
            rights_policy_version_id="test-rights-v1",
            rights_expires_at=None,
            granted_rights_actions=frozenset(),
            cloud_retention_allowed=None,
        )
        for binding in bindings
    )
    now = datetime.now(UTC)
    draft = FrozenReferenceBundle.model_construct(
        contract_version="reference_bundle_v1",
        bundle_id="test-draft",
        bundle_sha256="0" * 64,
        snapshot_id="test-snapshot",
        ledger_id=ledger.ledger_id,
        ledger_sha256=_digest(ledger.model_dump(mode="python")),
        frozen_at=now,
        expires_at=now + timedelta(hours=1),
        cloud_retention_required=True,
        status=BundleStatus.READY,
        evaluated_bindings=bindings,
        selected_entries=entries,
        editor_projection=entries,
        cloud_editor_projection=(),
        verifier_projection=entries,
        cloud_verifier_projection=(),
        unresolved_requirement_ids=(),
    )
    frozen = FrozenReferenceBundle.model_validate(
        {
            **draft.model_dump(),
            "bundle_id": draft.canonical_bundle_id,
            "bundle_sha256": draft.canonical_sha256,
        }
    )
    request = CorrectionRequestV06.model_validate(
        {
            **request.model_dump(),
            "schema_version": "0.6",
            "explicit_reference_ids": tuple(
                dict.fromkeys(item.reference_asset_id for item in entries)
            ),
            "prompt_evidence": {
                "original": {
                    "prompt_id": ledger.original_prompt_id,
                    "role": "original",
                    "sha256": ledger.original_prompt_sha256,
                    "content_type": "text/plain",
                    "declared_format": "natural_language",
                    "detected_format": "natural_language",
                    "parse_status": "parsed",
                    "parser_name": "image_correction.safe_prompt_parser",
                    "parser_revision": "prompt-envelope-v1",
                    "source_locator_count": 1,
                }
            },
            "reference_bundle": {
                "bundle_id": frozen.bundle_id,
                "snapshot_id": frozen.snapshot_id,
                "sha256": frozen.bundle_sha256,
                "knowledge_contract": "knowledge-v1",
                "frozen": True,
            },
        }
    )
    return request, frozen
