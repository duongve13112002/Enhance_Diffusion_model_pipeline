"""Curator review support: bulk-by-image decisions through the real knowledge-v1 routes.

The curator SPA shows one card per record, which is seven or more cards per reference image.
This module lists pending images and drives ``POST /reviews/{version_id}/decisions`` of the
same ASGI app in process, so ETag checks, link resolution, audit events and the review
state machine are exactly the API's. The identity gate here is a technical guard that
refuses agent-looking and unlisted identities; it cannot prove that a human typed the id. The
human-only factor is the curator PIN checked by the CLI before any call into this module.
"""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from typing import Any

import httpx

from image_correction.config import KnowledgeApiSettings
from image_correction.knowledge_api import (
    GatewayAuthContext,
    GatewayPrincipal,
    KnowledgePublicRuntimeConfig,
    RuntimeFeatures,
    create_knowledge_app,
)
from image_correction.knowledge_contracts import (
    AssertionPayload,
    AssetPayload,
    ConceptPayload,
    KnowledgeLifecycleState,
    KnowledgeRecord,
    ReviewState,
    SourceDocumentPayload,
)
from image_correction.knowledge_curator_import import (
    CuratorImportError,
    CuratorImportProfile,
    record_components,
)
from image_correction.knowledge_import import KnowledgeImportLimits
from image_correction.knowledge_store import KnowledgeStore

_API_PREFIX = "/knowledge-v1"
# Protocol-bound: the in-process transport needs a syntactically valid base URL only.
_IN_PROCESS_BASE_URL = "http://curator.invalid"
# Safety-bound: id tokens (split on non-alphanumerics) that mark a non-human operator.
_AGENT_TOKENS = frozenset(
    {
        "agent",
        "ai",
        "assistant",
        "automation",
        "bot",
        "chatgpt",
        "claude",
        "codex",
        "collector",
        "copilot",
        "gemini",
        "gpt",
        "haiku",
        "importer",
        "llm",
        "opus",
        "pipeline",
        "qwen",
        "reviewer",
        "service",
        "sonnet",
        "system",
    }
)
# Safety-bound: distinctive model or vendor names refused even inside a longer token.
_AGENT_SUBSTRINGS = (
    "anthropic",
    "chatgpt",
    "claude",
    "codex",
    "copilot",
    "gemini",
    "haiku",
    "openai",
    "opus",
    "qwen",
    "sonnet",
)
_TOKEN_SPLIT = re.compile(r"[^a-z0-9]+")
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
    """Refuse agent-looking, unlisted and self-reviewing identities (fail closed)."""

    folded = unicodedata.normalize("NFKC", curator_id).casefold()
    if curator_id not in profile.curator_ids:
        raise CuratorIdentityError("the curator id is not in the profile curator_ids allowlist")
    if curator_id == profile.importer_id or curator_id in set(record_authors):
        raise CuratorIdentityError("a curator may not review records their own identity created")
    tokens = {token for token in _TOKEN_SPLIT.split(folded) if token}
    if tokens & _AGENT_TOKENS or any(fragment in folded for fragment in _AGENT_SUBSTRINGS):
        raise CuratorIdentityError("agent identities may not review or approve knowledge records")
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


def pending_groups(store: KnowledgeStore, max_read_records: int) -> list[PendingGroup]:
    """Pending-review records grouped by image; reads the store, so no page cap applies."""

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
