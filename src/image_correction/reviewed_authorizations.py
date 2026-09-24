"""Durable trusted reviewed-execution authorizations for correction candidates."""

from __future__ import annotations

import base64
import hashlib
import json
import threading
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

from pydantic import TypeAdapter

from image_correction.audit_plan import (
    AuditPlanValidationContext,
    KnowledgeApplicability,
    RequirementStatus,
)
from image_correction.correction_gate import CorrectionReviewBundle
from image_correction.correction_jobs import (
    CorrectionArtifactKind,
    CorrectionAuthorizationRecord,
    CorrectionJobConflictError,
    CorrectionJobStore,
)
from image_correction.evaluation_replay import (
    ReplayExpectations,
    ReviewedPlanProvenance,
    import_reviewed_plan_replay,
)
from image_correction.immutables import deep_thaw
from image_correction.reference_pipeline import BoundReferenceContext
from image_correction.support_assembly import (
    CandidateApproval,
    SupportAssemblyRequest,
    policy_sha256,
)
from image_correction.visual_composition import ReviewedVisualContext

_BYTES_MARKER = "$correction_bytes_v1"
_SUPPORT_ADAPTER = TypeAdapter(SupportAssemblyRequest)


class ReviewedAuthorizationError(RuntimeError):
    """A trusted authorization is stale, mismatched, or cannot be reconstructed."""


@dataclass(frozen=True, slots=True)
class ReviewedExecutionAuthorization:
    """One versioned immutable authorization for one exact job and editor route."""

    authorization_id: str
    actor_id: str
    job_id: str
    request_sha256: str
    review_bundle_sha256: str
    config_sha256: str
    service_id: str
    capability_id: str
    expires_at: datetime | None
    support_request: SupportAssemblyRequest
    visual_context: ReviewedVisualContext
    audit_context: AuditPlanValidationContext
    created_at: datetime


class ReviewedExecutionRegistry:
    """Persist and reload typed authorizations without trusting SkipValidation JSON."""

    def __init__(
        self,
        store: CorrectionJobStore,
        *,
        config_sha256: str,
        now: Callable[[], datetime] | None = None,
    ) -> None:
        if not isinstance(store, CorrectionJobStore):
            raise TypeError("authorization registry store is invalid")
        _validate_sha256(config_sha256, "registry config_sha256")
        self._store = store
        self._config_sha256 = config_sha256
        self._now = now or (lambda: datetime.now(UTC))
        self._register_lock = threading.Lock()

    def register(
        self,
        authorization: ReviewedExecutionAuthorization,
        *,
        idempotency_key: str,
        destination_references: BoundReferenceContext,
    ) -> tuple[CorrectionAuthorizationRecord, bool]:
        with self._register_lock:
            self._validate(
                authorization,
                destination_references=destination_references,
            )
            prior_key = self._store.authorization_for_idempotency_key(idempotency_key)
            if prior_key is not None:
                if self._load(prior_key) != authorization:
                    raise CorrectionJobConflictError(
                        "authorization idempotency key is bound to different evidence"
                    )
                return prior_key, False
            if (
                self._store.authorization_for_job_route(
                    authorization.job_id,
                    authorization.service_id,
                )
                is not None
            ):
                raise CorrectionJobConflictError(
                    "correction route already has an immutable authorization"
                )
            payload = _encode_authorization(authorization)
            artifact, _ = self._store.add_artifact(
                authorization.job_id,
                CorrectionArtifactKind.REVIEWED_AUTHORIZATION,
                "application/vnd.image-correction.reviewed-authorization+json;version=1",
                payload,
            )
            etag = hashlib.sha256(
                b"reviewed-authorization-v1\0" + hashlib.sha256(payload).digest()
            ).hexdigest()
            return self._store.register_authorization(
                CorrectionAuthorizationRecord(
                    authorization_id=authorization.authorization_id,
                    job_id=authorization.job_id,
                    actor_id=authorization.actor_id,
                    service_id=authorization.service_id,
                    capability_id=authorization.capability_id,
                    request_sha256=authorization.request_sha256,
                    review_bundle_sha256=authorization.review_bundle_sha256,
                    config_sha256=authorization.config_sha256,
                    payload_artifact_id=artifact.artifact_id,
                    etag=etag,
                    expires_at=authorization.expires_at,
                    created_at=authorization.created_at,
                ),
                idempotency_key=idempotency_key,
            )

    def import_manifest(
        self,
        payload: bytes,
        *,
        idempotency_key: str,
        destination_references: BoundReferenceContext,
    ) -> tuple[CorrectionAuthorizationRecord, bool]:
        """Import one trusted authenticated manifest through the strict typed codec."""

        if type(payload) is not bytes or not payload:
            raise ReviewedAuthorizationError("authorization manifest is empty")
        return self.register(
            _decode_authorization(payload),
            idempotency_key=idempotency_key,
            destination_references=destination_references,
        )

    def resolve(
        self,
        authorization_id: str,
        *,
        actor_id: str,
    ) -> ReviewedExecutionAuthorization | None:
        record = self._store.get_authorization(authorization_id)
        if record is None:
            return None
        if record.actor_id != actor_id:
            raise ReviewedAuthorizationError("authorization belongs to another actor")
        return self._load(record)

    def for_job_route(
        self,
        job_id: str,
        service_id: str,
    ) -> ReviewedExecutionAuthorization | None:
        record = self._store.authorization_for_job_route(job_id, service_id)
        return None if record is None else self._load(record)

    def validate_destination_now(
        self,
        authorization: ReviewedExecutionAuthorization,
        *,
        destination_references: BoundReferenceContext,
    ) -> None:
        """Recheck persisted review and current destination rights before transport."""

        record = self._store.authorization_for_job_route(
            authorization.job_id, authorization.service_id
        )
        if record is None or self._load(record) != authorization:
            raise ReviewedAuthorizationError("reviewed route authorization changed")
        self._validate(authorization, destination_references=destination_references)

    def _load(self, record: CorrectionAuthorizationRecord) -> ReviewedExecutionAuthorization:
        if record.config_sha256 != self._config_sha256:
            raise ReviewedAuthorizationError("authorization is stale for current configuration")
        payload = self._store.read_artifact(record.payload_artifact_id)
        authorization = _decode_authorization(payload)
        expected = (
            record.authorization_id,
            record.actor_id,
            record.job_id,
            record.request_sha256,
            record.review_bundle_sha256,
            record.config_sha256,
            record.service_id,
            record.capability_id,
            record.expires_at,
        )
        actual = (
            authorization.authorization_id,
            authorization.actor_id,
            authorization.job_id,
            authorization.request_sha256,
            authorization.review_bundle_sha256,
            authorization.config_sha256,
            authorization.service_id,
            authorization.capability_id,
            authorization.expires_at,
        )
        if actual != expected:
            raise ReviewedAuthorizationError("authorization index and payload do not match")
        job = self._store.get_job(record.job_id)
        if (
            job is None
            or job.actor_id != record.actor_id
            or job.request_sha256 != record.request_sha256
        ):
            raise ReviewedAuthorizationError("authorization job binding is stale")
        if record.expires_at is not None and self._now() >= record.expires_at:
            raise ReviewedAuthorizationError("authorization destination rights have expired")
        return authorization

    def _validate(
        self,
        authorization: ReviewedExecutionAuthorization,
        *,
        destination_references: BoundReferenceContext,
    ) -> None:
        if not isinstance(authorization, ReviewedExecutionAuthorization):
            raise TypeError("reviewed authorization is invalid")
        if not isinstance(destination_references, BoundReferenceContext):
            raise TypeError("destination references are invalid")
        _validate_sha256(authorization.config_sha256, "authorization config_sha256")
        if authorization.config_sha256 != self._config_sha256:
            raise ReviewedAuthorizationError("authorization config hash is stale")
        if authorization.expires_at != destination_references.expires_at:
            raise ReviewedAuthorizationError("authorization destination expiry changed")
        if authorization.expires_at is not None:
            if authorization.expires_at.tzinfo is None:
                raise ReviewedAuthorizationError("authorization expiry lacks a timezone")
            if self._now() >= authorization.expires_at:
                raise ReviewedAuthorizationError("authorization destination rights have expired")
        job = self._store.get_job(authorization.job_id)
        if job is None:
            raise ReviewedAuthorizationError("authorization job does not exist")
        if (
            job.actor_id != authorization.actor_id
            or job.request_sha256 != authorization.request_sha256
            or destination_references.correction_request.request_id != authorization.job_id
        ):
            raise ReviewedAuthorizationError("authorization job/request/actor binding changed")
        review_binding = self._stored_review_binding(authorization.job_id)
        if review_binding["sha256"] != authorization.review_bundle_sha256:
            raise ReviewedAuthorizationError("authorization review bundle hash changed")
        support = authorization.support_request
        replay = support.reviewed_plan
        provenance = replay.provenance
        capabilities = support.capabilities
        if capabilities is None:
            raise ReviewedAuthorizationError("authorization requires an editor capability")
        if (
            support.job_id != authorization.job_id
            or capabilities.capability_id != authorization.capability_id
            or provenance.plan_sha256 != review_binding["audit_plan_sha256"]
            or provenance.source_sha256 != review_binding["source_sha256"]
            or provenance.prompt_sha256 != review_binding["original_prompt_sha256"]
            or provenance.config_sha256 != authorization.config_sha256
            or policy_sha256(support.policy) != review_binding["policy_sha256"]
        ):
            raise ReviewedAuthorizationError("authorization support binding changed")
        visual = authorization.visual_context
        plan = replay.plan
        expected_inapplicable = tuple(
            item.id for item in plan.requirements if item.status is RequirementStatus.NOT_APPLICABLE
        )
        expected_knowledge = {
            item.record_id: {
                "applicability": item.applicability.value,
                "reason": item.reason,
            }
            for item in plan.knowledge_decisions
            if item.applicability is KnowledgeApplicability.APPLIED
        }
        if (
            visual.plan_id != provenance.plan_id
            or visual.plan_sha256 != provenance.plan_sha256
            or visual.source_sha256 != provenance.source_sha256
            or visual.config_sha256 != provenance.config_sha256
            or visual.original_prompt_sha256 != provenance.prompt_sha256
            or visual.prompt_revision != provenance.prompt_revision
            or visual.planner_provider_id != provenance.planner_provider_id
            or visual.planner_model_id != provenance.planner_model_id
            or visual.inapplicable_requirement_ids != expected_inapplicable
            or deep_thaw(visual.applicable_knowledge) != expected_knowledge
        ):
            raise ReviewedAuthorizationError("authorization visual binding changed")
        audit_context = authorization.audit_context
        expected_reference_requirements = _validate_reference_requirement_scope(
            plan,
            destination_references,
            audit_context,
        )
        reference_ids = frozenset(expected_reference_requirements)
        if (
            audit_context.original_prompt != visual.original_prompt
            or audit_context.policy != support.policy
            or audit_context.reference_ids != reference_ids
            or set(audit_context.reference_requirement_allowlist) != reference_ids
        ):
            raise ReviewedAuthorizationError("authorization audit context binding changed")
        _validate_destination_references(support, destination_references)

    def _stored_review_binding(self, job_id: str) -> dict[str, str]:
        records = [
            item
            for item in self._store.artifacts_for_job(job_id)
            if item.kind is CorrectionArtifactKind.PLAN_REVIEW_BUNDLE
        ]
        if len(records) != 1:
            raise ReviewedAuthorizationError("planning review evidence is unavailable")
        record = records[0]

        def unique_object(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
            value: dict[str, Any] = {}
            for key, item in pairs:
                if key in value:
                    raise ValueError("duplicate review bundle key")
                value[key] = item
            return value

        try:
            payload = json.loads(
                self._store.read_artifact(record.artifact_id),
                parse_constant=lambda _: (_ for _ in ()).throw(
                    ValueError("non-finite review bundle value")
                ),
                object_pairs_hook=unique_object,
            )
            if not isinstance(payload, dict):
                raise ValueError("review bundle is not an object")
            result = {
                "sha256": record.sha256,
                "request_id": str(payload["request_id"]),
                "original_prompt_sha256": str(payload["original_prompt_sha256"]),
                "source_sha256": str(payload["source_sha256"]),
                "policy_sha256": str(payload["policy_sha256"]),
                "audit_plan_sha256": str(payload["audit_plan_sha256"]),
            }
            if result["request_id"] != job_id:
                raise ValueError("review bundle job changed")
            for key, value in result.items():
                if key != "request_id":
                    _validate_sha256(value, key)
            return result
        except (KeyError, TypeError, ValueError) as error:
            raise ReviewedAuthorizationError("planning review evidence is invalid") from error


def _validate_reference_requirement_scope(
    plan: Any,
    destination_references: BoundReferenceContext,
    audit_context: AuditPlanValidationContext,
) -> dict[str, set[str]]:
    expected: dict[str, set[str]] = {}
    for edit in plan.edits:
        for reference_id in edit.reference_ids:
            expected.setdefault(reference_id, set()).update(edit.requirement_ids)
    destination: dict[str, set[str]] = {}
    for binding in destination_references.destination_bindings:
        destination.setdefault(binding.reference_asset_id, set()).add(binding.requirement_id)
    audited = {
        reference_id: set(requirement_ids)
        for reference_id, requirement_ids in audit_context.reference_requirement_allowlist.items()
    }
    if destination != expected or audited != expected:
        raise ReviewedAuthorizationError("authorization reference requirement scope changed")
    return expected


def _validate_destination_references(
    support: SupportAssemblyRequest,
    destination_references: BoundReferenceContext,
) -> None:
    evidence = support.evidence
    actual_bindings = () if evidence is None else evidence.reference_bindings
    expected_entries = {
        (item.binding_id, item.requirement_id): item
        for item in destination_references.editor_references
    }
    expected_full = {
        (item.binding_id, item.requirement_id): item
        for item in destination_references.destination_bindings
    }
    actual_by_key = {(item.binding_id, item.requirement_id): item for item in actual_bindings}
    if set(actual_by_key) != set(expected_entries) or set(actual_by_key) != set(expected_full):
        raise ReviewedAuthorizationError(
            "authorization references do not match destination transfer rights"
        )
    for key, actual in actual_by_key.items():
        entry = expected_entries[key]
        full = expected_full[key]
        entry_identity = (
            entry.reference_asset_id,
            entry.reference_version_id,
            entry.reference_sha256,
            entry.reference_role,
            entry.binding_strength,
            entry.allowed_transfers,
        )
        actual_entry_identity = (
            actual.reference_asset_id,
            actual.reference_version_id,
            actual.reference_sha256,
            actual.reference_role,
            actual.binding_strength,
            actual.allowed_transfers,
        )
        if actual_entry_identity != entry_identity or (
            actual.decision != full.decision
            or actual.prohibited_transfers != full.prohibited_transfers
            or actual.reason_codes != full.reason_codes
            or actual.matched_facts != full.matched_facts
            or actual.conflicting_facts != full.conflicting_facts
            or actual.unknown_facts != full.unknown_facts
            or dict(actual.retrieval_scores) != dict(full.retrieval_scores)
        ):
            raise ReviewedAuthorizationError(
                "authorization reference binding changed destination rights"
            )
        if evidence is None:
            raise ReviewedAuthorizationError("authorization reference evidence is missing")
        image = evidence.reference_images.get(actual.reference_asset_id)
        if image is None or hashlib.sha256(image.data).hexdigest() != entry.reference_sha256:
            raise ReviewedAuthorizationError(
                "authorization reference image does not match its frozen hash"
            )


def reviewed_authorization_bundle_sha256(bundle: CorrectionReviewBundle) -> str:
    return hashlib.sha256(bundle.model_dump_json().encode()).hexdigest()


def runtime_config_sha256(resolved: object) -> str:
    settings = getattr(resolved, "settings", None)
    if settings is None or not hasattr(settings, "model_dump"):
        raise TypeError("resolved runtime settings are invalid")
    return hashlib.sha256(_canonical_json(settings.model_dump(mode="json"))).hexdigest()


def _encode_authorization(authorization: ReviewedExecutionAuthorization) -> bytes:
    support = _SUPPORT_ADAPTER.dump_python(
        authorization.support_request,
        mode="python",
        warnings=False,
    )
    payload = {
        "schema_version": "reviewed-execution-authorization-v1",
        "authorization_id": authorization.authorization_id,
        "actor_id": authorization.actor_id,
        "job_id": authorization.job_id,
        "request_sha256": authorization.request_sha256,
        "review_bundle_sha256": authorization.review_bundle_sha256,
        "config_sha256": authorization.config_sha256,
        "service_id": authorization.service_id,
        "capability_id": authorization.capability_id,
        "expires_at": (
            None
            if authorization.expires_at is None
            else authorization.expires_at.astimezone(UTC).isoformat()
        ),
        "support_request": _encode_bytes(support),
        "visual_context": authorization.visual_context.model_dump(mode="json"),
        "audit_context": authorization.audit_context.model_dump(mode="json"),
        "created_at": authorization.created_at.astimezone(UTC).isoformat(),
    }
    return _canonical_json(payload)


def _decode_authorization(payload: bytes) -> ReviewedExecutionAuthorization:
    def reject_constant(_: str) -> None:
        raise ValueError("non-finite authorization value")

    def unique_object(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
        value: dict[str, Any] = {}
        for key, item in pairs:
            if key in value:
                raise ValueError("duplicate authorization key")
            value[key] = item
        return value

    try:
        raw = json.loads(
            payload,
            parse_constant=reject_constant,
            object_pairs_hook=unique_object,
        )
        if not isinstance(raw, dict) or raw.get("schema_version") != (
            "reviewed-execution-authorization-v1"
        ):
            raise ValueError("authorization schema is invalid")
        if set(raw) != {
            "schema_version",
            "authorization_id",
            "actor_id",
            "job_id",
            "request_sha256",
            "review_bundle_sha256",
            "config_sha256",
            "service_id",
            "capability_id",
            "expires_at",
            "support_request",
            "visual_context",
            "audit_context",
            "created_at",
        }:
            raise ValueError("authorization fields are invalid")
        audit_context = AuditPlanValidationContext.model_validate(raw["audit_context"])
        support_raw = _decode_bytes(raw["support_request"])
        if not isinstance(support_raw, dict):
            raise ValueError("support request is invalid")
        replay_raw = support_raw.get("reviewed_plan")
        if not isinstance(replay_raw, dict):
            raise ValueError("reviewed plan is invalid")
        provenance = ReviewedPlanProvenance.model_validate(replay_raw.get("provenance"))
        expected = ReplayExpectations(
            evidence_source=provenance.evidence_source,
            planner_provider_id=provenance.planner_provider_id,
            planner_model_id=provenance.planner_model_id,
            reviewed_by=provenance.reviewed_by,
            prompt_revision=provenance.prompt_revision,
            prompt_sha256=provenance.prompt_sha256,
            source_sha256=provenance.source_sha256,
            config_sha256=provenance.config_sha256,
        )
        replay = import_reviewed_plan_replay(
            replay_raw,
            context=audit_context,
            expected=expected,
        )
        support_raw["reviewed_plan"] = replay
        support = _SUPPORT_ADAPTER.validate_python(support_raw)
        return ReviewedExecutionAuthorization(
            authorization_id=str(raw["authorization_id"]),
            actor_id=str(raw["actor_id"]),
            job_id=str(raw["job_id"]),
            request_sha256=str(raw["request_sha256"]),
            review_bundle_sha256=str(raw["review_bundle_sha256"]),
            config_sha256=str(raw["config_sha256"]),
            service_id=str(raw["service_id"]),
            capability_id=str(raw["capability_id"]),
            expires_at=(
                None
                if raw["expires_at"] is None
                else datetime.fromisoformat(str(raw["expires_at"])).astimezone(UTC)
            ),
            support_request=support,
            visual_context=ReviewedVisualContext.model_validate(raw["visual_context"]),
            audit_context=audit_context,
            created_at=datetime.fromisoformat(str(raw["created_at"])).astimezone(UTC),
        )
    except (KeyError, TypeError, ValueError) as error:
        raise ReviewedAuthorizationError("authorization payload is invalid") from error


def _encode_bytes(value: Any) -> Any:
    if isinstance(value, bytes):
        return {_BYTES_MARKER: base64.b64encode(value).decode("ascii")}
    if isinstance(value, CandidateApproval):
        return {
            "candidate_id": value.candidate_id,
            "sam_response_sha256": value.sam_response_sha256,
        }
    if isinstance(value, Mapping):
        if _BYTES_MARKER in value:
            raise ReviewedAuthorizationError("authorization contains a reserved key")
        return {str(key): _encode_bytes(item) for key, item in value.items()}
    if isinstance(value, (list, tuple, set, frozenset)):
        return [_encode_bytes(item) for item in value]
    return value


def _decode_bytes(value: Any) -> Any:
    if isinstance(value, dict):
        if set(value) == {_BYTES_MARKER} and isinstance(value[_BYTES_MARKER], str):
            return base64.b64decode(value[_BYTES_MARKER], validate=True)
        return {key: _decode_bytes(item) for key, item in value.items()}
    if isinstance(value, list):
        return [_decode_bytes(item) for item in value]
    return value


def _canonical_json(value: Any) -> bytes:
    return json.dumps(
        value,
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
        allow_nan=False,
    ).encode()


def _validate_sha256(value: str, label: str) -> None:
    if (
        not isinstance(value, str)
        or len(value) != 64
        or any(character not in "0123456789abcdef" for character in value)
    ):
        raise ValueError(f"{label} is invalid")


def decode_reviewed_execution_authorization(
    payload: bytes,
) -> ReviewedExecutionAuthorization:
    """Decode the strict versioned manifest before route qualification checks."""

    if type(payload) is not bytes or not payload:
        raise ReviewedAuthorizationError("authorization manifest is empty")
    return _decode_authorization(payload)


def encode_reviewed_execution_authorization(
    authorization: ReviewedExecutionAuthorization,
) -> bytes:
    """Encode one typed trusted review decision for the HTTP import boundary."""

    if not isinstance(authorization, ReviewedExecutionAuthorization):
        raise TypeError("reviewed authorization is invalid")
    return _encode_authorization(authorization)


__all__ = [
    "ReviewedAuthorizationError",
    "ReviewedExecutionAuthorization",
    "ReviewedExecutionRegistry",
    "decode_reviewed_execution_authorization",
    "encode_reviewed_execution_authorization",
    "reviewed_authorization_bundle_sha256",
    "runtime_config_sha256",
]
