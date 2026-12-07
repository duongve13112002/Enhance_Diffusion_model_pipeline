"""Operator-published review grants and bounded, process-owned Curator receipts."""

from __future__ import annotations

import time
from collections import Counter, OrderedDict
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any, Literal
from uuid import uuid4

from pydantic import BaseModel, ConfigDict, Field, StrictInt

from image_correction.config import KnowledgeCuratorContextSettings
from image_correction.contracts import RegistryId, Sha256Digest
from image_correction.json_depth import MAX_STORED_JSON_DEPTH, loads_bounded, validate_json_bounded
from image_correction.knowledge_contracts import canonical_json_bytes
from image_correction.knowledge_index import RequirementApplicabilityContext
from image_correction.reference_retrieval import RequirementRetrievalResult
from image_correction.requirement_ledger import CoverageVerdict, LedgerStatus, RequirementLedger
from image_correction.reviewed_plan_lineage import decode_lineage
from image_correction.safe_artifact_io import read_bounded_project_file

RECEIPT_PATTERN = r"^[0-9a-f]{32}$"


def unique_json_object(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    result: dict[str, Any] = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("duplicate JSON member")
        result[key] = value
    return result


class CuratorRetrievalRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, hide_input_in_errors=True)

    requirement_id: str = Field(alias="requirementId", min_length=1, max_length=128)
    query: str = Field(min_length=1, max_length=4_096)
    language: str = Field(min_length=1)
    domain: Literal["vietnamese_uniform", "hanoi_landmark", "other"]
    limit: StrictInt = Field(ge=1)


class CuratorFreezeRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, hide_input_in_errors=True)

    mapping_version: Literal["curator-mapping-v2"]
    retrieval_receipt: str = Field(pattern=RECEIPT_PATTERN)
    selected_record_ids: tuple[str, ...] = Field(min_length=1)


class CuratorRetrievalResult(RequirementRetrievalResult):
    retrieval_receipt: str = Field(pattern=RECEIPT_PATTERN)


class CuratorContextError(ValueError):
    """An invalid or unavailable operator-published context."""


class _GrantDocument(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, hide_input_in_errors=True)

    actor_id: RegistryId
    requirement_id: RegistryId
    ledger: RequirementLedger
    reviewed_lineage: dict[str, Any]
    applicability: RequirementApplicabilityContext


class LegacyBundleGrant(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, hide_input_in_errors=True)

    actor_id: RegistryId
    bundle_id: str = Field(pattern=r"^bundle-[0-9a-f]{24}$")
    bundle_sha256: Sha256Digest
    operation_key: RegistryId


class _Manifest(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, hide_input_in_errors=True)

    schema_version: Literal["curator-context-v1"]
    grants: tuple[_GrantDocument, ...]
    legacy_bundles: tuple[LegacyBundleGrant, ...]


@dataclass(frozen=True, slots=True)
class CuratorGrant:
    ledger: RequirementLedger
    applicability: RequirementApplicabilityContext
    reviewed_at: datetime
    expires_at: datetime | None


@dataclass(frozen=True, slots=True)
class RetrievalReceipt:
    request: CuratorRetrievalRequest
    snapshot_id: str
    result: bytes

    def retrieval_result(self) -> RequirementRetrievalResult:
        return validate_json_bounded(
            RequirementRetrievalResult, self.result, max_depth=MAX_STORED_JSON_DEPTH
        )


class CuratorContext:
    """One validated manifest and its receipts, owned by the listener event loop."""

    def __init__(
        self,
        settings: KnowledgeCuratorContextSettings,
        *,
        project_root: Path,
        single_actor: str | None,
        monotonic: Callable[[], float] = time.monotonic,
    ) -> None:
        self.settings = settings
        self._monotonic = monotonic
        self._grants: dict[tuple[str, str], CuratorGrant] = {}
        self._legacy_bundles: dict[tuple[str, str], LegacyBundleGrant] = {}
        self._receipts: OrderedDict[tuple[str, str], tuple[float, int, RetrievalReceipt]] = (
            OrderedDict()
        )
        self._actor_counts: Counter[str] = Counter()
        self._receipt_bytes = 0
        try:
            self._load(project_root, single_actor)
        except CuratorContextError:
            raise
        except (OSError, ValueError) as error:
            raise CuratorContextError("curator context manifest could not be verified") from error

    def _load(self, project_root: Path, single_actor: str | None) -> None:
        settings = self.settings
        encoded = read_bounded_project_file(
            project_root / settings.manifest_path,
            project_root=project_root,
            max_bytes=settings.manifest_max_bytes,
            expected_sha256=settings.manifest_sha256,
            require_single_link=True,
        )
        raw = loads_bounded(
            encoded, max_depth=MAX_STORED_JSON_DEPTH, object_pairs_hook=unique_json_object
        )
        manifest = _Manifest.model_validate(raw)
        if len(manifest.grants) + len(manifest.legacy_bundles) > settings.manifest_max_entries:
            raise CuratorContextError("curator context manifest exceeds the configured entry limit")
        for entry in manifest.grants:
            key = (entry.actor_id, entry.requirement_id)
            lineage = decode_lineage(canonical_json_bytes(entry.reviewed_lineage))
            ledger = entry.ledger
            if (
                key in self._grants
                or (single_actor is not None and entry.actor_id != single_actor)
                or lineage.child.actor_id != entry.actor_id
                or lineage.admitted_ledger_id != ledger.ledger_id
                or lineage.admitted_ledger_sha256 != ledger.sha256
                or ledger.status is not LedgerStatus.COMPLETE
                or ledger.coverage_verdict is not CoverageVerdict.TRUSTED
                or not any(item.id == entry.requirement_id for item in ledger.requirements)
                or set(RequirementApplicabilityContext.model_fields)
                != entry.applicability.model_fields_set
            ):
                raise CuratorContextError("curator grant does not bind one reviewed requirement")
            self._grants[key] = CuratorGrant(
                ledger, entry.applicability, lineage.reviewed_at, lineage.child.expires_at
            )
        for legacy in manifest.legacy_bundles:
            key = (legacy.actor_id, legacy.bundle_id)
            if key in self._legacy_bundles or (
                single_actor is not None and legacy.actor_id != single_actor
            ):
                raise CuratorContextError("legacy claim does not name one curator and bundle")
            self._legacy_bundles[key] = legacy

    def grant(self, actor_id: str, requirement_id: str, now: datetime) -> CuratorGrant | None:
        found = self._grants.get((actor_id, requirement_id))
        if found is None or now < found.reviewed_at:
            return None
        if found.expires_at is not None and now >= found.expires_at:
            return None
        return found

    def legacy_bundle(self, actor_id: str, bundle_id: str) -> LegacyBundleGrant | None:
        return self._legacy_bundles.get((actor_id, bundle_id))

    def issue(
        self, actor_id: str, request: CuratorRetrievalRequest, result: RequirementRetrievalResult
    ) -> str | None:
        now = self._monotonic()
        self._purge(now)
        limits = self.settings
        encoded = canonical_json_bytes(result.model_dump(mode="python"))
        size = len(encoded) + len(request.model_dump_json().encode("utf-8"))
        if (
            len(self._receipts) >= limits.receipt_max_entries
            or self._actor_counts[actor_id] >= limits.receipt_max_entries_per_actor
            or self._receipt_bytes + size > limits.receipt_max_bytes
        ):
            return None
        token = uuid4().hex
        key = (actor_id, token)
        if key in self._receipts:
            return None
        self._receipts[key] = (now, size, RetrievalReceipt(request, result.snapshot_id, encoded))
        self._actor_counts[actor_id] += 1
        self._receipt_bytes += size
        return token

    def receipt(self, actor_id: str, token: str) -> RetrievalReceipt | None:
        self._purge(self._monotonic())
        found = self._receipts.get((actor_id, token))
        return None if found is None else found[2]

    def _purge(self, now: float) -> None:
        while self._receipts:
            key, (issued, size, _) = next(iter(self._receipts.items()))
            if now - issued < self.settings.receipt_ttl_seconds:
                break
            del self._receipts[key]
            actor_id, _ = key
            self._actor_counts[actor_id] -= 1
            if not self._actor_counts[actor_id]:
                del self._actor_counts[actor_id]
            self._receipt_bytes -= size
