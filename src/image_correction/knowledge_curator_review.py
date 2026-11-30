"""Curator review support: bulk-by-image decisions through the real knowledge-v1 routes.

The curator SPA shows one card per record, which is seven or more cards per reference image.
This module lists pending images and drives ``POST /reviews/{version_id}/decisions`` of the
same ASGI app in process, so ETag checks, link resolution, audit events and the review
state machine are exactly the API's. The identity gate enforces configured principal
authorization and self-review exclusions; spelling cannot prove that a human typed the id. The
human-only factor is the curator PIN checked by the CLI before any call into this module.
"""

from __future__ import annotations

import json
import re
import unicodedata
from collections.abc import Callable, Iterable, Mapping, Sequence
from contextlib import nullcontext
from dataclasses import dataclass
from typing import Any

import httpx

from image_correction.config import KnowledgeApiSettings
from image_correction.knowledge_api import (
    GatewayAuthContext,
    GatewayPrincipal,
    KnowledgeApiError,
    KnowledgePublicRuntimeConfig,
    ReviewDecisionBody,
    RuntimeFeatures,
    _check_public_text,
    _derived_key,
    create_knowledge_app,
    require_pending_review,
    reviewed_revision,
)
from image_correction.knowledge_contracts import (
    AssertionPayload,
    AssetPayload,
    ConceptPayload,
    KnowledgeLifecycleState,
    KnowledgeRecord,
    ReviewState,
    SourceDocumentPayload,
    index_knowledge_links,
    validate_indexed_knowledge_links,
)
from image_correction.knowledge_curator_import import (
    CuratorImportError,
    CuratorImportProfile,
    approval_refusal,
    record_components,
)
from image_correction.knowledge_import import KnowledgeImportLimits
from image_correction.knowledge_store import (
    KnowledgeAuthorizationChangedError,
    KnowledgeConflictError,
    KnowledgeStore,
    _CuratorAuthorization,
)

_API_PREFIX = "/knowledge-v1"
# Protocol-bound: the in-process transport needs a syntactically valid base URL only.
_IN_PROCESS_BASE_URL = "http://curator.invalid"
# Audit text stored as the review reason of every decision made through the terminal command.
CLI_DECISION_MARKER = (
    "decided via knowledge_curator_cli (development profile, PIN-checked terminal)"
)
_REASON_MAX_CHARS = 4_096


class CuratorIdentityError(CuratorImportError):
    """The review identity is not an allowed human curator."""


def check_curator_identity(
    curator_id: str,
    profile: CuratorImportProfile,
    *,
    record_authors: Iterable[str] = (),
) -> None:
    """Enforce configured principal authorization and self-review exclusions.

    An opaque principal's spelling does not establish whether its owner is human.
    """

    folded = unicodedata.normalize("NFKC", curator_id).casefold()
    if curator_id not in profile.curator_ids:
        raise CuratorIdentityError("the curator id is not in the profile curator_ids allowlist")
    if curator_id == profile.importer_id or curator_id in set(record_authors):
        raise CuratorIdentityError("a curator may not review records their own identity created")
    for pattern in profile.refused_identity_patterns:
        if re.search(pattern, folded) or re.search(pattern, curator_id):
            raise CuratorIdentityError("the curator id matches a refused identity pattern")


def cli_decision_reason(reject: bool, user_reason: str | None) -> str:
    """The review reason with the audit marker; a rejection still needs the user's own reason."""

    note = (user_reason or "").strip()
    if reject and not note:
        raise CuratorImportError("a rejection needs a reason")
    text = f"{CLI_DECISION_MARKER}: {note}" if note else CLI_DECISION_MARKER
    if len(text) > _REASON_MAX_CHARS:
        raise CuratorImportError("the decision reason is too long")
    return text


@dataclass(frozen=True, slots=True)
class PendingGroup:
    """One reference image with every record that must be reviewed with it."""

    group_id: str
    records: tuple[KnowledgeRecord, ...]
    shared: tuple[KnowledgeRecord, ...]
    labels: tuple[str, ...]
    source_locators: tuple[str, ...]
    license_ids: tuple[str, ...]
    sha256: tuple[str, ...]
    created_by: tuple[str, ...]
    # (label, verbatim description) of each depicted concept that has one.
    descriptions: tuple[tuple[str, str], ...] = ()

    def as_json(self) -> dict[str, Any]:
        return {
            "group_id": self.group_id,
            "labels": list(self.labels),
            "descriptions": [
                {"label": label, "description": text} for label, text in self.descriptions
            ],
            "source_locators": list(self.source_locators),
            "license_ids": list(self.license_ids),
            "sha256": list(self.sha256),
            "created_by": list(self.created_by),
            "records": [record.record_id for record in self.records],
            "shared_records": [record.record_id for record in self.shared],
        }


def _is_pending(record: KnowledgeRecord) -> bool:
    return (
        record.review.state is ReviewState.PENDING_REVIEW
        and record.lifecycle_state is KnowledgeLifecycleState.DRAFT
    )


def pending_groups(
    store: KnowledgeStore, max_read_records: int, *, heads: Iterable[KnowledgeRecord] | None = None
) -> list[PendingGroup]:
    """Pending-review records grouped by image; reads the store, so no page cap applies."""

    if heads is None:
        heads = store.list_current(max_read_records, require_complete=True)
    pending = [record for record in heads if _is_pending(record)]
    concepts = {
        record.record_id: record.payload.concept
        for record in heads
        if isinstance(record.payload, ConceptPayload)
    }
    groups: list[PendingGroup] = []
    for members, shared in record_components(pending):
        asset_ids = [r.record_id for r in members if isinstance(r.payload, AssetPayload)]
        group_id = asset_ids[0] if asset_ids else members[0].record_id
        depicted = {
            record.payload.assertion.subject_id: concepts[record.payload.assertion.subject_id]
            for record in members
            if isinstance(record.payload, AssertionPayload)
            and record.payload.assertion.subject_id in concepts
        }
        labels = {concept.preferred_label for concept in depicted.values()}
        descriptions = {
            (concept.preferred_label, concept.description)
            for concept in depicted.values()
            if concept.description is not None
        }
        groups.append(
            PendingGroup(
                group_id=group_id,
                records=members,
                shared=shared,
                labels=tuple(sorted(labels)),
                source_locators=tuple(
                    sorted(
                        r.payload.source_locator
                        for r in members
                        if isinstance(r.payload, SourceDocumentPayload)
                    )
                ),
                license_ids=tuple(
                    sorted(
                        {
                            r.payload.rights_policy.license_id or ""
                            for r in members
                            if hasattr(r.payload, "rights_policy")
                        }
                        - {""}
                    )
                ),
                sha256=tuple(
                    sorted(
                        r.payload.asset.sha256
                        for r in members
                        if isinstance(r.payload, AssetPayload)
                    )
                ),
                created_by=tuple(sorted({r.created_by for r in (*members, *shared)})),
                descriptions=tuple(sorted(descriptions)),
            )
        )
    return groups


class _FixedPrincipal:
    def __init__(self, actor_id: str) -> None:
        self._principal = GatewayPrincipal(actor_id)

    async def authorize(self, context: GatewayAuthContext) -> GatewayPrincipal | None:
        return self._principal


def build_review_app(
    store: KnowledgeStore,
    *,
    curator_id: str,
    import_limits: KnowledgeImportLimits,
    api_settings: KnowledgeApiSettings,
) -> Any:
    """The real knowledge-v1 app with index, retrieval and bundle routes off and a fixed curator."""

    settings = api_settings.model_copy(
        update={
            "enable_index": False,
            "enable_retrieval": False,
            "enable_bundles": False,
            "trusted_gateway_required": False,
        }
    )
    public_runtime = KnowledgePublicRuntimeConfig(
        schemaVersion="curator-runtime-v1",
        apiBasePath="/knowledge-v1",
        gatewayRequired=False,
        maxPayloadBytes=settings.public_max_payload_bytes,
        requestTimeoutMs=settings.public_request_timeout_ms,
        pageSize=settings.public_page_size,
        retrievalDefaultLimit=settings.public_retrieval_default_limit,
        retrievalMaxLimit=settings.public_retrieval_max_limit,
        features=RuntimeFeatures(
            assetRegions=settings.enable_asset_regions,
            conflicts=settings.enable_conflicts,
            index=False,
            retrieval=False,
            bundles=False,
            auditHistory=settings.enable_audit_history,
        ),
    )
    return create_knowledge_app(
        store=store,
        import_limits=import_limits,
        api_settings=settings,
        public_runtime=public_runtime,
        record_scan_limit=settings.record_scan_limit,
        authorizer=_FixedPrincipal(curator_id),
    )


async def decide_records(
    app: Any,
    records: Sequence[KnowledgeRecord],
    *,
    state: str,
    reason: str | None,
    stop_on_failure: bool = True,
) -> list[dict[str, Any]]:
    """Decide records one by one through the API; the first failure stops the group."""

    if state not in {"approved", "rejected"}:
        raise CuratorImportError("the decision must be approved or rejected")
    if state == "rejected" and not reason:
        raise CuratorImportError("a rejection needs a reason")
    results: list[dict[str, Any]] = []
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url=_IN_PROCESS_BASE_URL) as client:
        for record in records:
            outcome = await _decide_one(client, record, state, reason)
            results.append(outcome)
            if stop_on_failure and outcome["status"] != "ok":
                break
    return results


async def _decide_one(
    client: httpx.AsyncClient, record: KnowledgeRecord, state: str, reason: str | None
) -> dict[str, Any]:
    # The version id comes from the store head the caller read; the API re-checks it against
    # the current head through the If-Match ETag, so a record that changed since is refused.
    current = await client.get(f"{_API_PREFIX}/records/{record.record_id}")
    if current.status_code != 200:
        return _failure(record.record_id, current)
    etag = current.headers.get("ETag")
    if etag is None:
        return {"record_id": record.record_id, "status": "error", "code": "missing_etag"}
    payload: dict[str, str] = {"state": state}
    if reason:
        payload["reason"] = reason
    decided = await client.post(
        f"{_API_PREFIX}/reviews/{record.version_id}/decisions",
        headers={"If-Match": etag},
        json=payload,
    )
    if decided.status_code != 200:
        return _failure(record.record_id, decided)
    return {
        "record_id": record.record_id,
        "status": "ok",
        "state": state,
        "version_id": record.version_id,
    }


def _failure(record_id: str, response: httpx.Response) -> dict[str, Any]:
    # The API error body is {"error": {"code", "message"}}; it is reported as received.
    return {
        "record_id": record_id,
        "status": "error",
        "http_status": response.status_code,
        "body": response.text,
    }


def decide_records_batched(
    store: KnowledgeStore,
    records: Sequence[KnowledgeRecord],
    *,
    curator_id: str,
    approve: bool,
    reason: str,
    batch_size: int,
    api_settings: KnowledgeApiSettings,
    _authorization: _CuratorAuthorization | None = None,
    _verify_input: Callable[[], None] | None = None,
) -> list[dict[str, Any]]:
    """Decide an ordered target snapshot in bounded transactions after the CLI PIN gate."""
    if not records:
        return []
    body = ReviewDecisionBody(state="approved" if approve else "rejected", reason=reason)
    try:
        _check_public_text(
            body.reason,
            api_settings,
            code="review_reason_exceeded",
            message="Review reason exceeds the configured public payload limit.",
        )
    except KnowledgeApiError as error:
        return [
            {
                **_batch_failure(
                    records[0].record_id, error.status_code, error.code, error.message
                ),
                "chunk_index": 0,
            }
        ]
    results: list[dict[str, Any]] = []
    last_heads: Mapping[str, KnowledgeRecord] | None = None
    link_index: tuple[dict[str, KnowledgeRecord], dict[str, KnowledgeRecord]] = ({}, {})

    def add_committed(committed: Sequence[KnowledgeRecord]) -> None:
        results.extend(
            [
                {
                    "record_id": record.record_id,
                    "status": "ok",
                    "state": body.state,
                    "version_id": record.version_id,
                }
                for record in committed
            ]
        )

    def decide_chunk(targets: Sequence[KnowledgeRecord]) -> bool:
        nonlocal last_heads, link_index
        planned: list[KnowledgeRecord] = []
        failure: dict[str, Any] | None = None
        limit = api_settings.record_scan_limit if approve else store._limits.max_read_records
        heads, generation, digest = authorization.read_heads(
            limit, allow_refresh=_authorization is None
        )
        if approve and heads is not last_heads:
            link_index = index_knowledge_links(
                record
                for record in heads.values()
                if record.lifecycle_state
                in {KnowledgeLifecycleState.ACTIVE, KnowledgeLifecycleState.DRAFT}
            )
            last_heads = heads
        for target in targets:
            try:
                current = heads.get(target.record_id)
                if current is None:
                    raise KnowledgeApiError(
                        404, "record_not_found", "Knowledge record was not found."
                    )
                require_pending_review(current, target.version_id)
                if current.etag != target.etag:
                    raise KnowledgeApiError(
                        412, "etag_mismatch", "The record changed before this mutation."
                    )
                if approve:
                    try:
                        validate_indexed_knowledge_links(*link_index, (current,))
                    except ValueError:
                        raise KnowledgeApiError(
                            409,
                            "review_links_unresolved",
                            "Approval refused: the record links to a missing, rejected, "
                            "superseded, withdrawn or incompatible record.",
                        ) from None
                revised = reviewed_revision(current, curator_id, body)
                planned.append(revised)
                if approve:
                    link_index[0][revised.record_id] = revised
                    link_index[1].pop(current.version_id, None)
                    link_index[1][revised.version_id] = revised
            except KnowledgeApiError as error:
                failure = _batch_failure(
                    target.record_id, error.status_code, error.code, error.message
                )
                break

        if planned:
            expected_heads = {record.record_id: record.revision_of for record in planned}
            key = _derived_key(
                "review-batch", curator_id, body.state, *(record.version_id for record in planned)
            )
            prior_count = len(results)
            try:
                written = store.create_versions(
                    planned,
                    actor_id=curator_id,
                    idempotency_key=key,
                    expected_heads=expected_heads,
                    review_generation=generation,
                    _authorization=authorization,
                    _expected_digest=digest,
                    _verify_input=_verify_input,
                )
                add_committed(written.records)
            except (Exception, KeyboardInterrupt) as error:
                if _authorization is not None and len(results) == prior_count:
                    receipt = store._curator_write_receipt(
                        authorization, key, planned, actor_id=curator_id
                    )
                    if receipt is not None:
                        add_committed(receipt.records)
                        raise
                if not isinstance(error, KnowledgeConflictError) or (
                    _authorization is not None
                    and isinstance(error, KnowledgeAuthorizationChangedError)
                ):
                    raise
                # A rolled-back multi-record operation gives no per-record result. Split
                # in input order, so a failed left half never permits a write in its suffix.
                last_heads = None
                if len(targets) > 1:
                    mid = len(targets) // 2
                    return decide_chunk(targets[:mid]) and decide_chunk(targets[mid:])
                results.append(
                    _batch_failure(targets[0].record_id, 409, "write_conflict", str(error))
                )
                return False
        if failure is not None:
            results.append(failure)
        return failure is None

    scope = store._authorization_scope() if _authorization is None else nullcontext(_authorization)
    with scope as authorization:
        for start in range(0, len(records), batch_size):
            try:
                if decide_chunk(records[start : start + batch_size]):
                    continue
                results[-1]["chunk_index"] = start // batch_size
            except (Exception, KeyboardInterrupt) as error:
                if _authorization is None and not results:
                    raise
                completed = len(results)
                if completed < len(records):
                    results.append(
                        {
                            "status": "error",
                            "record_id": records[completed].record_id,
                            **approval_refusal(error, completed // batch_size),
                        }
                    )
            if results and results[-1]["status"] == "error":
                break
    return results


def _batch_failure(record_id: str, status: int, code: str, message: str) -> dict[str, Any]:
    return {
        "record_id": record_id,
        "status": "error",
        "type": "KnowledgeApiError",
        "code": code,
        "message": message,
        "http_status": status,
        "body": json.dumps({"error": {"code": code, "message": message}}, separators=(",", ":")),
    }
