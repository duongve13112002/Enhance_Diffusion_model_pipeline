"""Bounded ASGI contract tests for the Sprint 6 knowledge curator API."""

from __future__ import annotations

import asyncio
import json
import sqlite3
import threading
from collections.abc import Awaitable, Callable
from contextlib import closing
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient
from starlette.types import Message, Receive, Scope, Send

import image_correction.knowledge_api as knowledge_api_module
from image_correction.concept_catalog import CatalogueCoverage
from image_correction.config import KnowledgeApiSettings, KnowledgeCurationLimits
from image_correction.curator_retrieval import CuratorRetrievalResult
from image_correction.knowledge_api import (
    GatewayAuthContext,
    GatewayPrincipal,
    IndexStatus,
    KnowledgeProductionService,
    KnowledgePublicRuntimeConfig,
    RuntimeFeatures,
    _KnowledgeBoundaryMiddleware,
    _record_title,
    _run_owned_thread,
    create_knowledge_app,
)
from image_correction.knowledge_contracts import (
    ApplicabilityPayload,
    AssertionPayload,
    AssetPayload,
    AssetRegionPayload,
    ConceptPayload,
    EdgePayload,
    KnowledgeDomain,
    KnowledgeLifecycleState,
    KnowledgePayload,
    KnowledgeRecord,
    ProvenanceActivityPayload,
    PublisherPayload,
    ReviewDecision,
    ReviewState,
    RightsPolicyPayload,
    SourceDocumentPayload,
    TransferPolicyPayload,
    knowledge_payload_sha256,
    payload_identity,
)
from image_correction.knowledge_import import KnowledgeImportLimits
from image_correction.knowledge_store import KnowledgeStore, KnowledgeStoreLimits
from image_correction.openai_embeddings import OpenAIEmbeddingError
from image_correction.reference_bundles import BundleStatus, FrozenReferenceBundle
from image_correction.references import (
    ReferenceAsset,
    RightsDecision,
    RightsPolicy,
)
from tests.sqlite_support import TEST_SQLITE_POLICY

NOW = datetime(2026, 9, 19, 10, 0, tzinfo=UTC)


class FixedAuthorizer:
    def __init__(self, principal: GatewayPrincipal | None) -> None:
        self.principal = principal
        self.contexts: list[GatewayAuthContext] = []

    async def authorize(self, context: GatewayAuthContext) -> GatewayPrincipal | None:
        self.contexts.append(context)
        return self.principal


def _api_settings(**overrides: object) -> KnowledgeApiSettings:
    values: dict[str, object] = {
        "bind_host": "127.0.0.1",
        "port": 18_092,
        "allow_remote_bind": False,
        "allowed_origins": ["http://127.0.0.1:5173"],
        "trusted_gateway_required": True,
        "development_actor_id": None,
        "max_request_bytes": 8_192,
        "max_response_bytes": 32_768,
        "max_concurrent_requests": 3,
        "request_timeout_seconds": 7.0,
        "cleanup_timeout_seconds": 1.0,
        "server_backlog": 64,
        "keep_alive_timeout_seconds": 3,
        "server_graceful_shutdown_seconds": 2,
        "access_log_enabled": False,
        "proxy_headers_enabled": False,
        "inbound_api_key_file": None,
        "tls": {
            "mode": "none",
            "certificate_file": None,
            "private_key_file": None,
            "trusted_proxy_addresses": [],
        },
        "gateway_actor_id": None,
        "server_header_enabled": False,
        "record_scan_limit": 100,
        "public_max_payload_bytes": 4_096,
        "public_request_timeout_ms": 5_000,
        "public_page_size": 25,
        "public_retrieval_default_limit": 10,
        "public_retrieval_max_limit": 20,
        "enable_asset_regions": False,
        "enable_conflicts": False,
        "curation_limits": {
            "max_regions_per_asset": 128,
            "region_min_normalized_area": 0.0001,
            "max_region_links": 32,
            "max_conflict_members": 8,
            "max_conflict_summary_chars": 2048,
            "max_conflict_payload_bytes": 4096,
        },
        "enable_index": False,
        "enable_retrieval": False,
        "enable_bundles": False,
        "curator_context": None,
        "enable_audit_history": True,
    }
    values.update(overrides)
    return KnowledgeApiSettings.model_validate(values)


def _public_runtime(
    *,
    gateway_required: bool = True,
    production_enabled: bool = False,
    audit_history: bool = True,
    asset_regions: bool = False,
    conflicts: bool = False,
) -> KnowledgePublicRuntimeConfig:
    return KnowledgePublicRuntimeConfig(
        schema_version="curator-runtime-v1",
        api_base_path="/knowledge-v1",
        gateway_required=gateway_required,
        max_payload_bytes=4_096,
        request_timeout_ms=7_000,
        page_size=7,
        retrieval_default_limit=3,
        retrieval_max_limit=9,
        features=RuntimeFeatures(
            asset_regions=asset_regions,
            conflicts=conflicts,
            index=production_enabled,
            retrieval=production_enabled,
            bundles=production_enabled,
            audit_history=audit_history,
        ),
    )


def _import_limits() -> KnowledgeImportLimits:
    return KnowledgeImportLimits(
        max_jsonl_bytes=4_096,
        max_line_bytes=2_048,
        max_records=9,
        max_archive_bytes=4_096,
        max_archive_members=9,
        max_archive_uncompressed_bytes=8_192,
        max_asset_bytes=2_048,
        max_total_asset_bytes=4_096,
        max_compression_ratio=10.0,
        max_image_pixels=1_024,
        allowed_media_types=("application/json", "image/png"),
    )


def _store(project_root: Path, project_tmp: Path, *, max_read_records: int = 17) -> KnowledgeStore:
    return KnowledgeStore(
        project_root,
        project_tmp / "knowledge-api.sqlite3",
        project_tmp / "knowledge-api-blobs",
        KnowledgeStoreLimits(
            busy_timeout_ms=1_111,
            max_records_per_transaction=9,
            max_read_records=max_read_records,
            scan_page_rows=64,
            scan_page_bytes=1048576,
            scan_timeout_seconds=30.0,
            max_read_connections=3,
            max_write_connections=2,
            sqlite_policy=TEST_SQLITE_POLICY,
        ),
    )


def _record(
    record_id: str,
    *,
    name: str,
    version_id: str | None = None,
    lifecycle: KnowledgeLifecycleState = KnowledgeLifecycleState.DRAFT,
    review: ReviewDecision | None = None,
) -> KnowledgeRecord:
    payload = PublisherPayload(
        publisher_id=record_id,
        name=name,
        authority_tier="official",
        jurisdiction="VN",
    )
    active_review = review or ReviewDecision(state=ReviewState.DRAFT)
    return KnowledgeRecord(
        record_id=record_id,
        version_id=version_id or f"{record_id}-v1",
        domain=KnowledgeDomain.OTHER,
        revision_number=1,
        revision_of=None,
        created_at=NOW,
        created_by="seed-curator",
        lifecycle_state=lifecycle,
        review=active_review,
        payload_sha256=knowledge_payload_sha256(payload),
        payload=payload,
    )


def _rights_record(record_id: str, *, state: ReviewState = ReviewState.DRAFT) -> KnowledgeRecord:
    payload = RightsPolicyPayload(
        rights_policy=RightsPolicy(
            policy_id=record_id,
            version_id=f"{record_id}-policy-v1",
            permissions={"send_to_cloud": RightsDecision.DENIED},
            rights_holder="Original holder",
        )
    )
    return KnowledgeRecord(
        record_id=record_id,
        version_id=f"{record_id}-v1",
        domain=KnowledgeDomain.OTHER,
        revision_number=1,
        revision_of=None,
        created_at=NOW,
        created_by="seed-curator",
        lifecycle_state=KnowledgeLifecycleState.DRAFT,
        review=ReviewDecision(state=state),
        payload_sha256=knowledge_payload_sha256(payload),
        payload=payload,
    )


def _client(
    store: KnowledgeStore,
    *,
    authorizer: FixedAuthorizer | None = None,
    api_settings: KnowledgeApiSettings | None = None,
    production_service: KnowledgeProductionService | None = None,
    catalogue_health: Callable[[], Awaitable[CatalogueCoverage | None]] | None = None,
) -> TestClient:
    settings = api_settings or _api_settings()
    app = create_knowledge_app(
        store=store,
        import_limits=_import_limits(),
        api_settings=settings,
        public_runtime=_public_runtime(
            gateway_required=settings.trusted_gateway_required,
            production_enabled=production_service is not None,
            audit_history=settings.enable_audit_history,
            asset_regions=settings.enable_asset_regions,
            conflicts=settings.enable_conflicts,
        ),
        record_scan_limit=17,
        authorizer=authorizer or FixedAuthorizer(GatewayPrincipal("curator-7")),
        production_service=production_service,
        catalogue_health=catalogue_health,
    )
    return TestClient(app, raise_server_exceptions=False)


@pytest.mark.parametrize(
    "method,path",
    [
        ("post", "/knowledge-v1/imports/validate"),
        ("post", "/knowledge-v1/imports"),
        ("post", "/knowledge-v1/retrieval"),
        ("post", "/knowledge-v1/bundles"),
        ("put", "/knowledge-v1/records/record-1"),
    ],
)
def test_framework_body_depth_maps_422_before_parsing(
    project_root: Path,
    project_tmp: Path,
    monkeypatch: pytest.MonkeyPatch,
    method: str,
    path: str,
) -> None:
    from pydantic import BaseModel

    store = _store(project_root, project_tmp)
    payload = b'{"sentinel-r3-private":' + b"[" * 33 + b"0" + b"]" * 33 + b"}"

    def forbidden(*_args: object, **_kwargs: object) -> None:
        raise AssertionError("jiter parser reached")

    with _client(store) as client, monkeypatch.context() as patch:
        patch.setattr(BaseModel, "model_validate_json", forbidden)
        response = client.request(
            method,
            path,
            content=payload,
            headers={
                "content-type": "application/json",
                "If-Match": "a" * 64,
                "Idempotency-Key": "test-r3",
            },
        )
    assert response.status_code == 422
    assert response.json()["error"]["code"] == "invalid_request"
    assert "sentinel-r3-private" not in response.text


def test_jsonl_deep_last_record_has_no_partial_store_write(
    project_root: Path,
    project_tmp: Path,
) -> None:
    store = _store(project_root, project_tmp)
    record = _record("r3-first", name="R3 first")
    content = record.model_dump_json() + "\n" + "[" * 65 + "0" + "]" * 65 + "\n"
    with _client(store) as client:
        response = client.post(
            "/knowledge-v1/imports",
            json={"content": content},
            headers={"Idempotency-Key": "r3-last-deep"},
        )
    assert response.status_code == 422
    with closing(sqlite3.connect(store.database_path)) as connection, connection:
        assert connection.execute("SELECT COUNT(*) FROM knowledge_records").fetchone()[0] == 0


def test_stored_json_depth_integrity_is_422_not_store_500(
    project_root: Path,
    project_tmp: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from image_correction.knowledge_store import _verified_record

    store = _store(project_root, project_tmp)

    def refused(_limit: int, *, require_complete: bool) -> None:
        # Labelled fault injection uses the real bounded stored-row decoder.
        assert require_complete
        _verified_record(("[" * 65 + "0" + "]" * 65, "irrelevant-etag"))

    monkeypatch.setattr(store, "list_audit_events", refused)
    with _client(store) as client:
        response = client.get("/knowledge-v1/audit-events")
    assert response.status_code == 422
    assert response.json()["error"]["code"] == "invalid_request"


def _seed(store: KnowledgeStore, record: KnowledgeRecord, key: str) -> None:
    store.create_version(
        record,
        actor_id="seed-curator",
        idempotency_key=key,
        expected_version_id=None,
    )


@pytest.mark.parametrize(
    ("payload", "expected"),
    (
        (PublisherPayload.model_construct(name="Publisher"), "Publisher"),
        (SourceDocumentPayload.model_construct(title="Source title"), "Source title"),
        (
            ConceptPayload.model_construct(
                concept=SimpleNamespace(preferred_label="Concept label")
            ),
            "Concept label",
        ),
        (
            AssertionPayload.model_construct(assertion=SimpleNamespace(predicate="has_component")),
            "has_component",
        ),
        (
            RightsPolicyPayload.model_construct(
                rights_policy=SimpleNamespace(rights_holder=None, policy_id="rights-1")
            ),
            "rights-1",
        ),
        (AssetPayload.model_construct(asset=SimpleNamespace(asset_id="asset-1")), "asset-1"),
        (
            EdgePayload.model_construct(
                edge=SimpleNamespace(relationship=SimpleNamespace(value="located_in"))
            ),
            "located_in",
        ),
        (ApplicabilityPayload.model_construct(subject_id="subject-1"), "subject-1"),
        (ProvenanceActivityPayload.model_construct(method="manual review"), "manual review"),
        (TransferPolicyPayload.model_construct(subject_id="subject-2"), "subject-2"),
    ),
)
def test_record_title_maps_every_typed_payload(payload: object, expected: str) -> None:
    record = KnowledgeRecord.model_construct(record_id="fallback-id", payload=payload)

    assert _record_title(record) == expected


def test_record_title_falls_back_for_forward_compatible_payload() -> None:
    record = KnowledgeRecord.model_construct(record_id="fallback-id", payload=object())

    assert _record_title(record) == "fallback-id"


def test_runtime_config_is_public_exact_and_contains_no_secret(
    project_root: Path,
    project_tmp: Path,
) -> None:
    authorizer = FixedAuthorizer(None)
    client = _client(_store(project_root, project_tmp), authorizer=authorizer)

    response = client.get("/runtime-config.json", headers={"Authorization": "forged"})

    assert response.status_code == 200
    assert response.json() == {
        "schemaVersion": "curator-runtime-v1",
        "apiBasePath": "/knowledge-v1",
        "gatewayRequired": True,
        "maxPayloadBytes": 4_096,
        "requestTimeoutMs": 7_000,
        "pageSize": 7,
        "retrievalDefaultLimit": 3,
        "retrievalMaxLimit": 9,
        "features": {
            "assetRegions": False,
            "conflicts": False,
            "index": False,
            "retrieval": False,
            "bundles": False,
            "auditHistory": True,
        },
    }
    lowered = response.text.lower()
    assert "secret" not in lowered
    assert "token" not in lowered
    assert "credential" not in lowered
    assert authorizer.contexts == []

    preflight = client.options(
        "/knowledge-v1/dashboard",
        headers={
            "Origin": "http://127.0.0.1:5173",
            "Access-Control-Request-Method": "GET",
        },
    )
    assert preflight.status_code == 200
    assert preflight.headers["access-control-allow-origin"] == "http://127.0.0.1:5173"


def test_public_payload_limit_cannot_exceed_server_response_boundary(
    project_root: Path,
    project_tmp: Path,
) -> None:
    with pytest.raises(ValueError, match="public payload limit"):
        create_knowledge_app(
            store=_store(project_root, project_tmp),
            import_limits=_import_limits(),
            api_settings=_api_settings(max_response_bytes=1_024),
            public_runtime=_public_runtime(),
            record_scan_limit=17,
            authorizer=FixedAuthorizer(GatewayPrincipal("curator-7")),
        )


def test_keyed_runtime_document_is_available_through_authenticated_gateway(
    project_root: Path, project_tmp: Path
) -> None:
    from image_correction.service_boundary import InboundKeyMiddleware

    with _client(_store(project_root, project_tmp)) as inner:
        plain = inner.get("/runtime-config.json")
        assert plain.status_code == 200
        bearer = "Bearer fixture-v25-only"
        with TestClient(
            InboundKeyMiddleware(inner.app, expected_authorization=bearer.encode())
        ) as keyed:
            assert keyed.get("/runtime-config.json").status_code == 401
            assert keyed.get("/knowledge-v1/dashboard").status_code == 401
            gateway = keyed.get("/runtime-config.json", headers={"Authorization": bearer})
            assert gateway.status_code == 200
            assert gateway.json() == plain.json()
            preflight = {
                "Origin": "http://127.0.0.1:5173",
                "Access-Control-Request-Method": "GET",
                "Access-Control-Request-Headers": "Authorization",
            }
            assert keyed.options("/runtime-config.json", headers=preflight).status_code == 401
            assert inner.options("/runtime-config.json", headers=preflight).status_code == 400


def test_public_features_fail_closed_when_backend_capability_is_unavailable(
    project_root: Path,
    project_tmp: Path,
) -> None:
    unavailable = _public_runtime().model_copy(
        update={
            "features": RuntimeFeatures(
                asset_regions=True,
                conflicts=False,
                index=False,
                retrieval=False,
                bundles=False,
                audit_history=True,
            )
        }
    )
    with pytest.raises(ValueError, match="public curation features"):
        create_knowledge_app(
            store=_store(project_root, project_tmp),
            import_limits=_import_limits(),
            api_settings=_api_settings(),
            public_runtime=unavailable,
            record_scan_limit=17,
            authorizer=FixedAuthorizer(GatewayPrincipal("curator-7")),
        )

    mismatched_production = _public_runtime(production_enabled=True)
    with pytest.raises(ValueError, match="must match"):
        create_knowledge_app(
            store=_store(project_root, project_tmp),
            import_limits=_import_limits(),
            api_settings=_api_settings(),
            public_runtime=mismatched_production,
            record_scan_limit=17,
            authorizer=FixedAuthorizer(GatewayPrincipal("curator-7")),
        )


def test_disabled_audit_capability_is_not_exposed(
    project_root: Path,
    project_tmp: Path,
) -> None:
    with pytest.raises(ValueError, match="audit feature"):
        create_knowledge_app(
            store=_store(project_root, project_tmp),
            import_limits=_import_limits(),
            api_settings=_api_settings(enable_audit_history=False),
            public_runtime=_public_runtime(audit_history=True),
            record_scan_limit=17,
            authorizer=FixedAuthorizer(GatewayPrincipal("curator-7")),
        )

    client = _client(
        _store(project_root, project_tmp),
        api_settings=_api_settings(enable_audit_history=False),
    )
    response = client.get("/knowledge-v1/audit-events")
    assert response.status_code == 404
    assert response.json()["error"]["code"] == "not_found"


def test_trusted_authorizer_ignores_forged_identity_headers(
    project_root: Path,
    project_tmp: Path,
) -> None:
    authorizer = FixedAuthorizer(None)
    client = _client(_store(project_root, project_tmp), authorizer=authorizer)

    response = client.get(
        "/knowledge-v1/dashboard",
        headers={"X-User": "admin", "Authorization": "Bearer forged"},
    )

    assert response.status_code == 401
    assert response.json() == {
        "error": {
            "code": "unauthorized",
            "message": "Trusted gateway authorization failed.",
        }
    }
    assert len(authorizer.contexts) == 1
    assert not hasattr(authorizer.contexts[0], "headers")


def test_record_etag_conflict_and_successful_immutable_revision(
    project_root: Path,
    project_tmp: Path,
) -> None:
    store = _store(project_root, project_tmp)
    first = _record("publisher-1", name="Original")
    _seed(store, first, "seed-publisher")
    client = _client(store)
    update = {
        "mapping_version": "curator-mapping-v1",
        "payload": {
            "kind": "publisher",
            "publisher_id": "publisher-1",
            "name": "Revised",
            "authority_tier": "official",
            "jurisdiction": "VN",
        },
    }

    stale = client.put(
        "/knowledge-v1/records/publisher-1",
        json=update,
        headers={"If-Match": '"stale"'},
    )
    assert stale.status_code == 412
    assert stale.json()["error"]["code"] == "etag_mismatch"

    current = client.get("/knowledge-v1/records/publisher-1")
    etag = current.json()["etag"]
    revised = client.put(
        "/knowledge-v1/records/publisher-1",
        json=update,
        headers={"If-Match": etag},
    )

    assert revised.status_code == 200
    assert revised.headers["etag"] == revised.json()["etag"]
    assert revised.json()["record"]["revision_number"] == 2
    assert revised.json()["record"]["payload"]["name"] == "Revised"
    old = client.get(f"/knowledge-v1/records/publisher-1/versions/{first.version_id}")
    assert old.status_code == 200
    assert old.json()["record"]["payload"]["name"] == "Original"


def test_import_commit_is_idempotent_and_pages_match_curator_contract(
    project_root: Path,
    project_tmp: Path,
) -> None:
    store = _store(project_root, project_tmp)
    record = _record(
        "publisher-imported",
        name="Imported",
    )
    content = record.model_dump_json() + "\n"
    client = _client(store)

    validated = client.post("/knowledge-v1/imports/validate", json={"content": content})
    assert validated.status_code == 200
    assert validated.json() == {
        "valid": True,
        "recordCount": 1,
        "assetCount": 0,
        "errors": [],
    }

    first = client.post(
        "/knowledge-v1/imports",
        json={"content": content},
        headers={"Idempotency-Key": "stable-import"},
    )
    replay = client.post(
        "/knowledge-v1/imports",
        json={"content": content},
        headers={"Idempotency-Key": "stable-import"},
    )
    assert first.status_code == replay.status_code == 200
    assert replay.json() == first.json()

    page = client.get(
        "/knowledge-v1/records",
        params={"search": "Imported", "state": "draft", "limit": 1},
    )
    assert page.status_code == 200
    assert page.json()["total"] == 1
    assert page.json()["nextCursor"] is None
    assert page.json()["items"][0]["contract_version"] == "curator-record-resource-v1"

    audit = client.get("/knowledge-v1/audit-events")
    assert audit.status_code == 200
    assert audit.json()["total"] == 2
    assert [item["action"] for item in audit.json()["items"]] == ["create", "import"]


def test_public_import_cannot_claim_review_and_draft_can_reach_review(
    project_root: Path,
    project_tmp: Path,
) -> None:
    store = _store(project_root, project_tmp)
    client = _client(store)
    approved = ReviewDecision(
        state=ReviewState.APPROVED,
        reviewed_by="reviewer-1",
        reviewed_at=NOW,
    )
    active = _record(
        "publisher-active-import",
        name="Untrusted approval",
        lifecycle=KnowledgeLifecycleState.ACTIVE,
        review=approved,
    )
    rejected = client.post(
        "/knowledge-v1/imports/validate",
        json={"content": active.model_dump_json() + "\n"},
    )
    assert rejected.status_code == 200
    assert rejected.json()["valid"] is False

    draft = _record("publisher-reviewable", name="Reviewable")
    imported = client.post(
        "/knowledge-v1/imports",
        json={"content": draft.model_dump_json() + "\n"},
        headers={"Idempotency-Key": "import-reviewable"},
    )
    assert imported.status_code == 200
    resource = client.get("/knowledge-v1/records/publisher-reviewable")
    submitted = client.post(
        "/knowledge-v1/records/publisher-reviewable/submit-review",
        headers={
            "If-Match": resource.headers["etag"],
            "Idempotency-Key": "submit-reviewable",
        },
    )
    assert submitted.status_code == 200
    assert submitted.json()["record"]["lifecycle_state"] == "draft"
    assert submitted.json()["record"]["review"]["state"] == "pending_review"
    edit_while_pending = client.put(
        "/knowledge-v1/records/publisher-reviewable",
        json={
            "mapping_version": "curator-mapping-v1",
            "payload": {
                "kind": "publisher",
                "publisher_id": "publisher-reviewable",
                "name": "Implicit withdrawal attempt",
                "authority_tier": "official",
                "jurisdiction": "VN",
            },
        },
        headers={"If-Match": submitted.headers["etag"]},
    )
    assert edit_while_pending.status_code == 409
    assert edit_while_pending.json()["error"]["code"] == "record_not_editable"
    reviews = client.get("/knowledge-v1/reviews")
    assert reviews.json()["total"] == 1


def test_dashboard_graph_assets_rights_and_reviews_are_real_store_projections(
    project_root: Path,
    project_tmp: Path,
) -> None:
    store = _store(project_root, project_tmp)
    pending = _record(
        "publisher-pending",
        name="Pending publisher",
        review=ReviewDecision(state=ReviewState.PENDING_REVIEW),
    )
    _seed(store, pending, "seed-pending")
    client = _client(store)

    dashboard = client.get("/knowledge-v1/dashboard")
    graph = client.get("/knowledge-v1/graph")
    assets = client.get("/knowledge-v1/assets")
    rights = client.get("/knowledge-v1/rights")
    reviews = client.get("/knowledge-v1/reviews")

    assert dashboard.status_code == 200
    assert dashboard.json()["recordsByState"]["draft"] == 1
    assert dashboard.json()["pendingReviews"] == 1
    assert dashboard.json()["activeIndexRevision"] is None
    assert graph.json()["nodes"] == [
        {
            "recordId": "publisher-pending",
            "label": "Pending publisher",
            "reviewState": "pending_review",
        }
    ]
    assert graph.json()["edges"] == []
    assert assets.json() == {"items": [], "nextCursor": None, "total": 0}
    assert rights.json() == {"items": [], "nextCursor": None, "total": 0}
    assert reviews.json()["total"] == 1
    assert reviews.json()["items"][0]["record"]["version_id"] == pending.version_id

    decided = client.post(
        f"/knowledge-v1/reviews/{pending.version_id}/decisions",
        json={"state": "approved", "reason": None},
        headers={"If-Match": reviews.json()["items"][0]["etag"]},
    )
    assert decided.status_code == 200
    assert decided.json()["record"]["lifecycle_state"] == "active"
    assert decided.json()["record"]["review"]["state"] == "approved"


class IndexOnlyService:
    def __init__(self, delay_seconds: float = 0.0) -> None:
        self.delay_seconds = delay_seconds

    async def get_index_status(self) -> IndexStatus:
        if self.delay_seconds:
            await asyncio.sleep(self.delay_seconds)
        return IndexStatus(
            build_id="build-9",
            state="ready",
            active_revision="snapshot-9",
            candidate_revision=None,
            indexed_records=37,
            skipped_rights_class=2,
            started_at=NOW,
            finished_at=NOW,
            failure_code=None,
            etag='"index-9"',
        )

    async def start_index_build(self, *, actor_id: str, idempotency_key: str) -> IndexStatus:
        _ = (actor_id, idempotency_key)
        return await self.get_index_status()

    async def activate_index(
        self, *, build_id: str, actor_id: str, expected_etag: str
    ) -> IndexStatus:
        _ = (build_id, actor_id, expected_etag)
        return await self.get_index_status()

    async def retrieve_for_curator(
        self, request: object, *, actor_id: str
    ) -> CuratorRetrievalResult:
        raise NotImplementedError

    async def freeze_for_curator(
        self,
        request: object,
        *,
        actor_id: str,
        idempotency_key: str,
    ) -> FrozenReferenceBundle:
        raise NotImplementedError

    async def get_curator_bundle(
        self, bundle_id: str, *, actor_id: str
    ) -> FrozenReferenceBundle | None:
        _ = bundle_id
        return None

    async def close(self) -> None:
        return None


class CompleteProductionService(IndexOnlyService):
    def __init__(self) -> None:
        super().__init__()
        self.calls: list[tuple[str, object]] = []
        self.bundle = FrozenReferenceBundle.model_construct(
            contract_version="reference_bundle_v1",
            bundle_id="bundle-test",
            bundle_sha256="a" * 64,
            snapshot_id="snapshot-9",
            ledger_id="ledger-1",
            ledger_sha256="b" * 64,
            frozen_at=NOW,
            expires_at=NOW + timedelta(hours=1),
            cloud_retention_required=True,
            status=BundleStatus.READY,
            evaluated_bindings=(),
            selected_entries=(),
            editor_projection=(),
            cloud_editor_projection=(),
            verifier_projection=(),
            cloud_verifier_projection=(),
            unresolved_requirement_ids=(),
        )

    async def start_index_build(self, *, actor_id: str, idempotency_key: str) -> IndexStatus:
        self.calls.append(("build", (actor_id, idempotency_key)))
        return await self.get_index_status()

    async def activate_index(
        self, *, build_id: str, actor_id: str, expected_etag: str
    ) -> IndexStatus:
        self.calls.append(("activate", (build_id, actor_id, expected_etag)))
        return await self.get_index_status()

    async def retrieve_for_curator(
        self, request: object, *, actor_id: str
    ) -> CuratorRetrievalResult:
        self.calls.append(("retrieve", (request, actor_id)))
        return CuratorRetrievalResult(
            snapshot_id="snapshot-9",
            requirement_id="req-1",
            query_text="ceremonial tunic",
            candidates=(),
            retrieval_receipt="a" * 32,
        )

    async def freeze_for_curator(
        self,
        request: object,
        *,
        actor_id: str,
        idempotency_key: str,
    ) -> FrozenReferenceBundle:
        self.calls.append(("freeze", (request, actor_id, idempotency_key)))
        return self.bundle

    async def get_curator_bundle(
        self, bundle_id: str, *, actor_id: str
    ) -> FrozenReferenceBundle | None:
        self.calls.append(("bundle", (bundle_id, actor_id)))
        return self.bundle if bundle_id == "bundle-test" else None


def test_catalogue_details_are_authenticated_but_aggregate_health_is_public(
    project_root: Path, project_tmp: Path
) -> None:
    coverage = CatalogueCoverage(
        complete=3,
        partial=1,
        zero=2,
        indexed_links=4,
        excluded_links=2,
        pending_index=True,
        excluded_by_reason={"asset_not_indexed": 2},
    )

    class CoveredIndex(IndexOnlyService):
        async def get_index_status(self) -> IndexStatus:
            status = await super().get_index_status()
            return status.model_copy(update={"catalogue_coverage": coverage})

    async def health_coverage() -> CatalogueCoverage:
        return coverage

    store = _store(project_root, project_tmp)
    denied = _client(
        store,
        authorizer=FixedAuthorizer(None),
        production_service=CoveredIndex(),
        catalogue_health=health_coverage,
    )
    assert denied.get("/knowledge-v1/index/status").status_code in {401, 403}
    health = denied.get("/health")
    assert health.status_code == 200
    assert health.json()["catalogue_coverage"] == coverage.aggregate()
    authorized = _client(store, production_service=CoveredIndex())
    status = authorized.get("/knowledge-v1/index/status")
    assert status.status_code == 200
    detail = status.json()["catalogueCoverage"]
    assert detail["pending_index"] is True
    assert detail["excluded_by_reason"] == {"asset_not_indexed": 2}


def test_injected_index_service_is_used_and_deadline_is_enforced(
    project_root: Path,
    project_tmp: Path,
) -> None:
    store = _store(project_root, project_tmp)
    service = IndexOnlyService()
    ready = _client(store, production_service=service).get("/knowledge-v1/index/status")

    assert ready.status_code == 200
    assert ready.json()["activeRevision"] == "snapshot-9"
    assert ready.json()["indexedRecords"] == 37
    assert ready.json()["skippedRightsClass"] == 2

    slow_settings = _api_settings(
        request_timeout_seconds=0.11,
        cleanup_timeout_seconds=0.01,
        public_request_timeout_ms=100,
    )
    timed_out = _client(
        store,
        api_settings=slow_settings,
        production_service=IndexOnlyService(delay_seconds=0.25),
    ).get("/knowledge-v1/index/status")
    assert timed_out.status_code == 504
    assert timed_out.json()["error"]["code"] == "request_timeout"


@pytest.mark.asyncio
async def test_timed_out_thread_work_keeps_admission_capacity_until_completion() -> None:
    release = threading.Event()
    worker_finished = threading.Event()
    both_entered = asyncio.Event()
    entered = 0

    async def blocking_app(scope: Scope, receive: Receive, send: Send) -> None:
        nonlocal entered
        _ = (scope, receive)
        entered += 1
        if entered == 2:
            both_entered.set()
        try:
            await _run_owned_thread(release.wait)
        finally:
            worker_finished.set()
        await send({"type": "http.response.start", "status": 200, "headers": []})
        await send({"type": "http.response.body", "body": b"ok"})

    middleware = _KnowledgeBoundaryMiddleware(
        blocking_app,
        settings=_api_settings(
            max_concurrent_requests=2,
            request_timeout_seconds=0.11,
            cleanup_timeout_seconds=0.01,
            public_request_timeout_ms=100,
        ),
    )

    async def call() -> list[Message]:
        messages: list[Message] = []
        delivered = False

        async def receive() -> Message:
            nonlocal delivered
            if delivered:
                return {"type": "http.disconnect"}
            delivered = True
            return {"type": "http.request", "body": b"", "more_body": False}

        async def send(message: Message) -> None:
            messages.append(message)

        scope: Scope = {
            "type": "http",
            "asgi": {"version": "3.0"},
            "http_version": "1.1",
            "method": "GET",
            "scheme": "http",
            "path": "/blocked",
            "raw_path": b"/blocked",
            "query_string": b"",
            "root_path": "",
            "headers": [],
            "client": ("127.0.0.1", 1),
            "server": ("127.0.0.1", 80),
            "state": {},
        }
        await middleware(scope, receive, send)
        return messages

    first = asyncio.create_task(call())
    second = asyncio.create_task(call())
    await asyncio.wait_for(both_entered.wait(), timeout=1.0)
    first_messages, second_messages = await asyncio.gather(first, second)
    assert [messages[0]["status"] for messages in (first_messages, second_messages)] == [
        504,
        504,
    ]

    busy_messages = await call()
    assert busy_messages[0]["status"] == 503
    assert not worker_finished.is_set()

    release.set()
    for _ in range(20):
        if not middleware._draining:
            break
        await asyncio.sleep(0.01)
    recovered_messages = await call()
    assert recovered_messages[0]["status"] == 200
    assert worker_finished.is_set()


@pytest.mark.asyncio
async def test_shutdown_repeated_cancellation_drains_timed_out_owned_thread() -> None:
    release = threading.Event()
    worker_started = threading.Event()
    worker_finished = threading.Event()

    async def app(scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] == "lifespan":
            while True:
                message = await receive()
                if message["type"] == "lifespan.startup":
                    await send({"type": "lifespan.startup.complete"})
                elif message["type"] == "lifespan.shutdown":
                    await send({"type": "lifespan.shutdown.complete"})
                    return
        worker_started.set()
        try:
            await _run_owned_thread(release.wait)
        finally:
            worker_finished.set()

    middleware = _KnowledgeBoundaryMiddleware(
        app,
        settings=_api_settings(
            max_concurrent_requests=2,
            request_timeout_seconds=0.11,
            cleanup_timeout_seconds=0.01,
            public_request_timeout_ms=100,
        ),
    )
    http_messages: list[Message] = []

    async def http_receive() -> Message:
        return {"type": "http.request", "body": b"", "more_body": False}

    async def http_send(message: Message) -> None:
        http_messages.append(message)

    http_scope: Scope = {
        "type": "http",
        "asgi": {"version": "3.0"},
        "http_version": "1.1",
        "method": "GET",
        "scheme": "http",
        "path": "/blocked",
        "raw_path": b"/blocked",
        "query_string": b"",
        "root_path": "",
        "headers": [],
        "client": ("127.0.0.1", 1),
        "server": ("127.0.0.1", 80),
        "state": {},
    }
    await middleware(http_scope, http_receive, http_send)
    try:
        assert http_messages[0]["status"] == 504
        assert worker_started.is_set()
        for _ in range(100):
            if middleware._draining:
                break
            await asyncio.sleep(0.001)
        await asyncio.sleep(0.02)
        assert middleware._draining
        assert not worker_finished.is_set()

        lifespan_messages = iter(
            (
                {"type": "lifespan.startup"},
                {"type": "lifespan.shutdown"},
            )
        )
        sent_lifespan: list[Message] = []

        async def lifespan_receive() -> Message:
            return next(lifespan_messages)  # type: ignore[return-value]

        lifespan_scope: Scope = {
            "type": "lifespan",
            "asgi": {"version": "3.0", "spec_version": "2.0"},
            "state": {},
        }

        async def lifespan_send(message: Message) -> None:
            sent_lifespan.append(message)

        shutdown = asyncio.create_task(middleware(lifespan_scope, lifespan_receive, lifespan_send))
        await asyncio.sleep(0.01)
        shutdown.cancel()
        await asyncio.sleep(0)
        shutdown.cancel()
        await asyncio.sleep(0.01)
        assert not shutdown.done()
        assert not worker_finished.is_set()
    finally:
        release.set()
        await asyncio.gather(
            *tuple(middleware._requests),
            *tuple(middleware._draining),
            return_exceptions=True,
        )
    with pytest.raises(asyncio.CancelledError):
        await shutdown
    for _ in range(100):
        if not middleware._draining and not middleware._requests:
            break
        await asyncio.sleep(0.001)
    assert worker_finished.is_set()
    assert not middleware._draining
    assert not middleware._requests
    assert sent_lifespan == [{"type": "lifespan.startup.complete"}]


@pytest.mark.parametrize(
    ("payload", "expected_code"),
    [
        ({"content": "not-json\n"}, "invalid_import"),
        ({"content": ""}, "invalid_request"),
        ({"content": 7}, "invalid_request"),
        ({"content": "{}\n", "extra": "forbidden"}, "invalid_request"),
    ],
)
def test_import_validation_is_fail_closed_and_structured(
    project_root: Path,
    project_tmp: Path,
    payload: dict[str, object],
    expected_code: str,
) -> None:
    response = _client(_store(project_root, project_tmp)).post(
        "/knowledge-v1/imports/validate", json=payload
    )

    assert response.status_code in {200, 422}
    if response.status_code == 200:
        assert response.json()["valid"] is False
        assert response.json()["errors"][0]["code"] == expected_code
    else:
        assert response.json()["error"]["code"] == expected_code
    assert "input" not in response.text.lower()


def test_boundary_rejects_oversize_body_before_json_parsing(
    project_root: Path,
    project_tmp: Path,
) -> None:
    settings = _api_settings(max_request_bytes=4_096)
    client = _client(_store(project_root, project_tmp), api_settings=settings)

    response = client.post(
        "/knowledge-v1/imports/validate",
        content=json.dumps({"content": "x" * 6_000}),
        headers={"Content-Type": "application/json"},
    )

    assert response.status_code == 413
    assert response.json()["error"]["code"] == "request_too_large"
    assert response.headers["x-request-id"]


def test_unconfigured_production_routes_fail_explicitly(
    project_root: Path,
    project_tmp: Path,
) -> None:
    client = _client(_store(project_root, project_tmp))

    index = client.get("/knowledge-v1/index/status")
    retrieval = client.post(
        "/knowledge-v1/retrieval",
        json={
            "requirementId": "req-1",
            "query": "ceremonial tunic",
            "language": "en",
            "domain": "vietnamese_uniform",
            "limit": 3,
        },
    )
    conflict = client.get("/knowledge-v1/conflicts")
    over_limit = client.post(
        "/knowledge-v1/retrieval",
        json={
            "requirementId": "req-1",
            "query": "ceremonial tunic",
            "language": "en",
            "domain": "vietnamese_uniform",
            "limit": 10,
        },
    )

    assert index.status_code == retrieval.status_code == 503
    assert index.json()["error"]["code"] == "production_service_unavailable"
    assert retrieval.json()["error"]["code"] == "production_service_unavailable"
    assert conflict.status_code == 404
    assert conflict.json()["error"]["code"] == "not_found"
    assert over_limit.status_code == 422
    assert over_limit.json()["error"]["code"] == "retrieval_limit_exceeded"


def test_malformed_routes_return_redacted_error_envelopes(
    project_root: Path,
    project_tmp: Path,
) -> None:
    client = _client(_store(project_root, project_tmp))

    missing_header = client.put(
        "/knowledge-v1/records/missing",
        json={
            "mapping_version": "curator-mapping-v1",
            "payload": {
                "kind": "publisher",
                "publisher_id": "missing",
                "name": "Secret-looking but unreflected input",
                "authority_tier": "official",
                "jurisdiction": None,
            },
        },
    )
    missing_route = client.get("/knowledge-v1/does-not-exist")

    assert missing_header.status_code == 422
    assert missing_header.json() == {
        "error": {"code": "invalid_request", "message": "Request validation failed."}
    }
    assert missing_route.status_code == 404
    assert missing_route.json()["error"]["code"] == "not_found"
    assert "secret-looking" not in missing_header.text.lower()


def test_record_review_and_disabled_mutation_failure_paths_are_explicit(
    project_root: Path,
    project_tmp: Path,
) -> None:
    store = _store(project_root, project_tmp)
    active = _record(
        "publisher-active",
        name="Active",
        lifecycle=KnowledgeLifecycleState.ACTIVE,
        review=ReviewDecision(
            state=ReviewState.APPROVED,
            reviewed_by="reviewer-1",
            reviewed_at=NOW,
        ),
    )
    pending = _record(
        "publisher-review",
        name="Review",
        review=ReviewDecision(state=ReviewState.PENDING_REVIEW),
    )
    editable = _record("publisher-editable", name="Editable")
    _seed(store, active, "seed-active")
    _seed(store, pending, "seed-review")
    _seed(store, editable, "seed-editable")
    client = _client(store)

    assert client.get("/knowledge-v1/records/missing").status_code == 404
    assert client.get("/knowledge-v1/records/publisher-active/versions/missing").status_code == 404
    active_resource = client.get("/knowledge-v1/records/publisher-active").json()
    active_update = client.put(
        "/knowledge-v1/records/publisher-active",
        json={
            "mapping_version": "curator-mapping-v1",
            "payload": active.payload.model_dump(mode="json"),
        },
        headers={"If-Match": active_resource["etag"]},
    )
    assert active_update.status_code == 409
    assert active_update.json()["error"]["code"] == "record_not_editable"

    pending_resource = client.get("/knowledge-v1/records/publisher-review").json()
    pending_update = client.put(
        "/knowledge-v1/records/publisher-review",
        json={
            "mapping_version": "curator-mapping-v1",
            "payload": pending.payload.model_dump(mode="json"),
        },
        headers={"If-Match": pending_resource["etag"]},
    )
    assert pending_update.status_code == 409
    assert pending_update.json()["error"]["code"] == "record_not_editable"

    editable_resource = client.get("/knowledge-v1/records/publisher-editable").json()
    wrong_kind = client.put(
        "/knowledge-v1/records/publisher-editable",
        json={
            "mapping_version": "curator-mapping-v1",
            "payload": {
                "kind": "concept",
                "concept": {
                    "concept_id": "publisher-editable",
                    "version_id": "concept-v1",
                    "kind": "concept",
                    "preferred_label": "Different kind",
                    "labels": {},
                    "lifecycle_state": "active",
                },
            },
        },
        headers={"If-Match": editable_resource["etag"]},
    )
    assert wrong_kind.status_code == 422
    assert wrong_kind.json()["error"]["code"] == "record_kind_changed"

    missing_review = client.post(
        "/knowledge-v1/reviews/missing/decisions",
        json={"state": "approved", "reason": None},
        headers={"If-Match": pending_resource["etag"]},
    )
    rejection_without_reason = client.post(
        f"/knowledge-v1/reviews/{pending.version_id}/decisions",
        json={"state": "rejected", "reason": None},
        headers={"If-Match": pending_resource["etag"]},
    )
    assert missing_review.status_code == 404
    assert rejection_without_reason.status_code == 422

    region = client.post(
        "/knowledge-v1/assets/asset-1/regions",
        json={
            "mapping_version": "curator-mapping-v1",
            "label": "badge",
            "selector": "xywh=percent:1,2,3,4",
        },
        headers={"If-Match": '"asset-etag"'},
    )
    conflict = client.post(
        "/knowledge-v1/conflicts/conflict-1/supersession",
        json={"supersedingRecordId": "record-1"},
        headers={"If-Match": '"conflict-etag"'},
    )
    assert region.status_code == 404
    assert conflict.status_code == 404


def test_rights_revisions_are_immutable_and_identity_bound(
    project_root: Path,
    project_tmp: Path,
) -> None:
    store = _store(project_root, project_tmp)
    rights = _rights_record("rights-1")
    publisher = _record("publisher-1", name="Publisher")
    _seed(store, rights, "seed-rights")
    _seed(store, publisher, "seed-publisher-rights")
    client = _client(store)

    current = client.get("/knowledge-v1/records/rights-1").json()
    body = {
        "mapping_version": "curator-mapping-v1",
        "kind": "rights_policy",
        "rights_policy": {
            "policy_id": "rights-1",
            "version_id": "rights-1-policy-v2",
            "permissions": {"send_to_cloud": "granted"},
            "license_id": None,
            "rights_holder": "Reviewed holder",
            "attribution_duties": [],
            "territories": [],
            "commercial_use_allowed": None,
            "expires_at": None,
            "privacy_or_biometric_restrictions": [],
            "cloud_retention_allowed": False,
        },
    }
    old_nested_version = current["record"]["payload"]["rights_policy"]["version_id"]
    stale_nested = client.put(
        "/knowledge-v1/records/rights-1/rights/rights-1",
        json={**body, "rights_policy": {**body["rights_policy"], "version_id": old_nested_version}},
        headers={"If-Match": current["etag"]},
    )
    assert stale_nested.status_code == 409
    assert stale_nested.json()["error"]["code"] == "knowledge_conflict"
    revised = client.put(
        "/knowledge-v1/records/rights-1/rights/rights-1",
        json=body,
        headers={"If-Match": current["etag"]},
    )
    assert revised.status_code == 200
    assert revised.json()["record"]["revision_number"] == 2
    assert revised.json()["record"]["payload"]["rights_policy"]["rights_holder"] == (
        "Reviewed holder"
    )

    wrong_kind = client.put(
        "/knowledge-v1/records/publisher-1/rights/publisher-1",
        json={**body, "rights_policy": {**body["rights_policy"], "policy_id": "publisher-1"}},
        headers={"If-Match": client.get("/knowledge-v1/records/publisher-1").json()["etag"]},
    )
    wrong_identity = client.put(
        "/knowledge-v1/records/rights-1/rights/rights-other",
        json={**body, "rights_policy": {**body["rights_policy"], "policy_id": "rights-other"}},
        headers={"If-Match": revised.json()["etag"]},
    )
    assert wrong_kind.status_code == 422
    assert wrong_kind.json()["error"]["code"] == "wrong_record_kind"
    assert wrong_identity.status_code == 422
    assert wrong_identity.json()["error"]["code"] == "rights_identity_changed"


@pytest.mark.parametrize("resource", ["assets", "rights", "reviews"])
def test_curator_lists_honor_cursor_and_limit(
    project_root: Path, project_tmp: Path, resource: str
) -> None:
    store = _store(project_root, project_tmp)
    if resource == "assets":
        _seed_asset(store)
        _seed_asset(store, suffix="2")
    else:
        state = ReviewState.PENDING_REVIEW if resource == "reviews" else ReviewState.DRAFT
        for record_id in ("rights-one", "rights-two"):
            _seed(store, _rights_record(record_id, state=state), f"seed-{record_id}")
    with _client(store) as client:
        path = f"/knowledge-v1/{resource}"
        first = client.get(path, params={"limit": 1})
        assert first.status_code == 200, first.text
        first_page = first.json()
        assert first_page["nextCursor"] == "1", first_page
        second = client.get(path, params={"limit": 1, "cursor": first_page["nextCursor"]})
        assert second.status_code == 200, second.text
        second_page = second.json()
        assert second_page["nextCursor"] is None
        assert first_page["total"] == second_page["total"] == 2
        first_record = first_page["items"][0]["record"]["record_id"]
        assert first_record != second_page["items"][0]["record"]["record_id"]
        assert client.get(path, params={"cursor": "no"}).json()["error"]["code"] == "invalid_cursor"
        assert client.get(path, params={"limit": 18}).status_code == 422


def test_paginated_lists_refuse_an_incomplete_store_scan(
    project_root: Path, project_tmp: Path
) -> None:
    store = _store(project_root, project_tmp, max_read_records=20)
    for offset in range(18):
        record_id = f"rights-{offset}"
        _seed(store, _rights_record(record_id, state=ReviewState.PENDING_REVIEW), record_id)
    with _client(store) as client:
        for resource in ("records", "assets", "rights", "reviews", "audit-events"):
            result = client.get(f"/knowledge-v1/{resource}")
            assert result.status_code == 503, (resource, result.text)
            assert result.json()["error"]["code"] == "store_capacity_exhausted"


def test_pending_review_rights_cannot_be_implicitly_withdrawn(
    project_root: Path,
    project_tmp: Path,
) -> None:
    store = _store(project_root, project_tmp)
    pending = _rights_record("rights-pending", state=ReviewState.PENDING_REVIEW)
    _seed(store, pending, "seed-pending-rights")
    client = _client(store)
    current = client.get("/knowledge-v1/records/rights-pending")
    body = {
        "mapping_version": "curator-mapping-v1",
        "kind": "rights_policy",
        "rights_policy": {
            **pending.payload.rights_policy.model_dump(mode="json"),
            "version_id": "rights-pending-policy-v2",
            "rights_holder": "Implicit withdrawal attempt",
        },
    }

    response = client.put(
        "/knowledge-v1/records/rights-pending/rights/rights-pending",
        json=body,
        headers={"If-Match": current.headers["etag"]},
    )

    assert response.status_code == 409
    assert response.json()["error"]["code"] == "record_not_editable"


def test_production_adapter_routes_preserve_identity_and_concurrency_tokens(
    project_root: Path,
    project_tmp: Path,
) -> None:
    service = CompleteProductionService()
    client = _client(_store(project_root, project_tmp), production_service=service)

    built = client.post("/knowledge-v1/index/builds", headers={"Idempotency-Key": "build-once"})
    activated = client.post(
        "/knowledge-v1/index/builds/build-9/activate", headers={"If-Match": '"index-9"'}
    )
    retrieved = client.post(
        "/knowledge-v1/retrieval",
        json={
            "requirementId": "req-1",
            "query": "ceremonial tunic",
            "language": "en",
            "domain": "vietnamese_uniform",
            "limit": 3,
        },
    )
    frozen = client.post(
        "/knowledge-v1/bundles",
        json={
            "mapping_version": "curator-mapping-v2",
            "retrieval_receipt": retrieved.json()["retrieval_receipt"],
            "selected_record_ids": ["record-1"],
        },
        headers={"Idempotency-Key": "freeze-once"},
    )
    existing = client.get("/knowledge-v1/bundles/bundle-test")
    missing = client.get("/knowledge-v1/bundles/missing")

    assert built.status_code == activated.status_code == retrieved.status_code == 200
    assert frozen.status_code == existing.status_code == 200
    assert frozen.json()["bundle_id"] == "bundle-test"
    assert missing.status_code == 404
    assert service.calls[0] == ("build", ("curator-7", "build-once"))
    assert service.calls[1] == ("activate", ("build-9", "curator-7", '"index-9"'))
    assert [name for name, _ in service.calls[2:]] == [
        "retrieve",
        "freeze",
        "bundle",
        "bundle",
    ]
    assert service.calls[4] == ("bundle", ("bundle-test", "curator-7"))


class _SecretCarryingError(RuntimeError):
    pass


class _RaisingProductionService(CompleteProductionService):
    async def start_index_build(self, *, actor_id: str, idempotency_key: str) -> IndexStatus:
        raise _SecretCarryingError("prompt-text-and-path D:/private/payload")


def test_unexpected_handler_error_is_logged_once_with_the_class_only(
    project_root: Path,
    project_tmp: Path,
    caplog: pytest.LogCaptureFixture,
) -> None:
    client = _client(
        _store(project_root, project_tmp), production_service=_RaisingProductionService()
    )

    with caplog.at_level("WARNING"):
        response = client.post("/knowledge-v1/index/builds", headers={"Idempotency-Key": "k-1"})

    assert response.status_code == 500
    assert response.json()["error"]["code"] == "internal_error"
    records = [r for r in caplog.records if r.name == "image_correction.knowledge_api"]
    assert [r.getMessage() for r in records] == [
        "knowledge_internal_error exception=_SecretCarryingError upstream_status=None"
    ]
    assert "prompt-text" not in caplog.text
    assert "private" not in caplog.text


class _CodelessUpstreamProductionService(CompleteProductionService):
    async def start_index_build(self, *, actor_id: str, idempotency_key: str) -> IndexStatus:
        # A proxy 503 with an unusable body: no remote code, so no specific mapping exists.
        raise OpenAIEmbeddingError(
            "embedding_request_failed", "private upstream body text", status_code=503
        )


def test_a_code_less_upstream_failure_logs_its_status_and_no_text(
    project_root: Path,
    project_tmp: Path,
    caplog: pytest.LogCaptureFixture,
) -> None:
    client = _client(
        _store(project_root, project_tmp), production_service=_CodelessUpstreamProductionService()
    )

    with caplog.at_level("WARNING"):
        response = client.post("/knowledge-v1/index/builds", headers={"Idempotency-Key": "k-1"})

    assert response.status_code == 500
    records = [r for r in caplog.records if r.name == "image_correction.knowledge_api"]
    assert [r.getMessage() for r in records] == [
        "knowledge_internal_error exception=OpenAIEmbeddingError upstream_status=503"
    ]
    assert "private" not in caplog.text


def _curation_record(owner: KnowledgeRecord, payload: KnowledgePayload) -> KnowledgeRecord:
    return KnowledgeRecord.model_validate(
        {
            **owner.model_dump(mode="python"),
            "record_id": payload_identity(payload),
            "version_id": f"{payload_identity(payload)}-v1",
            "payload": payload,
            "payload_sha256": knowledge_payload_sha256(payload),
        }
    )


def _seed_asset(store: KnowledgeStore, *, suffix: str = "1") -> KnowledgeRecord:
    from image_correction.knowledge_contracts import FacetValue
    from image_correction.references import TransferPolicy

    asset_id = f"asset-{suffix}"
    owner = _record(asset_id, name="asset")
    payloads = (
        ApplicabilityPayload(
            applicability_id=f"app-{suffix}",
            subject_id=asset_id,
            facets={"context": FacetValue(state="unknown")},
        ),
        TransferPolicyPayload(
            transfer_policy_id=f"transfer-{suffix}",
            subject_id=asset_id,
            transfer_policy=TransferPolicy(),
        ),
        RightsPolicyPayload(
            rights_policy=RightsPolicy(
                policy_id=f"rights-{suffix}",
                version_id=f"rights-v{suffix}",
                permissions={"index_text": "denied"},
            )
        ),
        AssetPayload(
            asset=ReferenceAsset(
                asset_id=asset_id,
                version_id=f"asset-reference-v{suffix}",
                sha256="a" * 64,
                content_type="image/png",
                roles=("component_evidence",),
                assertion_ids=(),
                rights_policy_id=f"rights-{suffix}",
            ),
            bundle_path="assets/test.png",
            applicability_id=f"app-{suffix}",
            transfer_policy_id=f"transfer-{suffix}",
        ),
    )
    records = tuple(_curation_record(owner, p) for p in payloads)
    store.create_versions(
        records,
        actor_id="seed-curator",
        idempotency_key=f"seed-asset-{suffix}",
        expected_heads={r.record_id: None for r in records},
    )
    return records[-1]


def _region_body(**overrides: object) -> dict[str, object]:
    return {
        "mapping_version": "curator-mapping-v1",
        "label": "badge",
        "role": "component_evidence",
        "geometry": {"x0": 0.1, "y0": 0.1, "x1": 0.6, "y1": 0.6},
        **overrides,
    }


def _active_members(store: KnowledgeStore, count: int = 2) -> tuple[KnowledgeRecord, ...]:
    records = tuple(
        _record(
            f"member-{i}",
            name=f"Member {i}",
            lifecycle=KnowledgeLifecycleState.ACTIVE,
            review=ReviewDecision(
                state=ReviewState.APPROVED, reviewed_by="seed-curator", reviewed_at=NOW
            ),
        )
        for i in range(count)
    )
    for record in records:
        _seed(store, record, f"seed-{record.record_id}")
    return records


def _conflict_body(members: tuple[KnowledgeRecord, ...], **overrides: object) -> dict[str, object]:
    return {
        "mapping_version": "curator-mapping-v1",
        "conflict_type": "identity",
        "summary": "Disputed identity",
        "member_record_ids": [r.record_id for r in members],
        "member_version_ids": {r.record_id: r.version_id for r in members},
        **overrides,
    }


def _create_conflict(
    client: TestClient, members: tuple[KnowledgeRecord, ...], key: str = "conflict-once"
):
    return client.post(
        "/knowledge-v1/conflicts",
        json=_conflict_body(members),
        headers={"If-Match": f'"{members[0].etag}"', "Idempotency-Key": key},
    )


def test_d7a_import_origin(project_root: Path) -> None:
    assert (
        Path(knowledge_api_module.__file__).resolve()
        == project_root / "src/image_correction/knowledge_api.py"
    )


@pytest.mark.parametrize(
    "path",
    [
        "/assets/missing/regions",
        "/conflicts",
        "/conflicts/missing/supersession",
        "/conflicts/missing/dismissal",
    ],
)
def test_disabled_curation_gate_precedes_body_validation(
    project_root: Path, project_tmp: Path, path: str
) -> None:
    client = _client(_store(project_root, project_tmp))
    response = client.post(
        f"/knowledge-v1{path}",
        content=b"{invalid JSON",
        headers={"Content-Type": "application/json"},
    )
    assert response.status_code == 404
    assert response.json()["error"]["code"] == "not_found"


@pytest.mark.parametrize("path", ["/assets/missing/regions", "/conflicts"])
def test_curation_reads_require_actor_even_without_gateway_requirement(
    project_root: Path, project_tmp: Path, path: str
) -> None:
    client = _client(
        _store(project_root, project_tmp),
        api_settings=_api_settings(
            trusted_gateway_required=False, enable_asset_regions=True, enable_conflicts=True
        ),
        authorizer=FixedAuthorizer(None),
    )
    assert client.get(f"/knowledge-v1{path}").status_code == 401


def test_region_create_is_pinned_idempotent_and_read_staleness_is_computed(
    project_root: Path, project_tmp: Path
) -> None:
    store = _store(project_root, project_tmp)
    asset = _seed_asset(store)
    client = _client(store, api_settings=_api_settings(enable_asset_regions=True))
    path = "/knowledge-v1/assets/asset-1/regions"
    headers = {"If-Match": f'"{asset.etag}"', "Idempotency-Key": "region-once"}
    assert (
        client.post(
            path, json=_region_body(), headers={"If-Match": headers["If-Match"]}
        ).status_code
        == 422
    )
    assert (
        client.post(
            path, json=_region_body(), headers={"Idempotency-Key": "region-once"}
        ).status_code
        == 422
    )
    created = client.post(path, json=_region_body(), headers=headers)
    assert created.status_code == 200, created.text
    record = KnowledgeRecord.model_validate(created.json()["record"])
    assert isinstance(record.payload, AssetRegionPayload)
    assert record.payload.asset_version_id == asset.version_id
    assert record.payload.asset_sha256 == asset.payload.asset.sha256
    assert record.payload.selector == "box:0.1,0.1,0.6,0.6"
    assert created.json()["stale"] is False
    events = store.list_audit_events(17)
    assert client.post(path, json=_region_body(), headers=headers).json() == created.json()
    assert store.list_audit_events(17) == events
    assert client.post(path, json=_region_body(label="changed"), headers=headers).status_code == 409
    assert (
        client.post(
            path,
            json=_region_body(),
            headers={**headers, "Idempotency-Key": "new", "If-Match": '"old"'},
        ).status_code
        == 412
    )
    revised = knowledge_api_module._revised_record(
        asset, asset.payload, "seed-curator", ReviewDecision(state=ReviewState.DRAFT)
    )
    store.create_version(
        revised,
        actor_id="seed-curator",
        idempotency_key="move-asset",
        expected_version_id=asset.version_id,
    )
    listed = client.get(path).json()["items"][0]
    assert listed["stale"] is True
    assert listed["etag"] == created.json()["etag"]
    assert client.post(path, json=_region_body(), headers=headers).json()["stale"] is True
    assert store.get_version(record.version_id) == record


@pytest.mark.parametrize(
    ("setting", "value", "body", "code"),
    [
        ("region_min_normalized_area", 0.3, {}, "region_area_too_small"),
        (
            "max_region_links",
            1,
            {"concept_ids": ["concept-1", "concept-2"]},
            "region_links_exceeded",
        ),
    ],
)
def test_region_limits_nondefault_failure(
    project_root: Path, project_tmp: Path, setting: str, value: object, body: dict, code: str
) -> None:
    store = _store(project_root, project_tmp)
    asset = _seed_asset(store)
    limits = _api_settings().curation_limits.model_dump()
    limits[setting] = value
    client = _client(
        store, api_settings=_api_settings(enable_asset_regions=True, curation_limits=limits)
    )
    response = client.post(
        "/knowledge-v1/assets/asset-1/regions",
        json=_region_body(**body),
        headers={"If-Match": f'"{asset.etag}"', "Idempotency-Key": "limited"},
    )
    assert response.status_code == 422
    assert response.json()["error"]["code"] == code
    assert len(store.list_current(17)) == 4


def test_region_count_limit_nondefault_and_normal_review(
    project_root: Path, project_tmp: Path
) -> None:
    store = _store(project_root, project_tmp)
    asset = _seed_asset(store)
    limits = _api_settings().curation_limits.model_dump()
    limits["max_regions_per_asset"] = 1
    client = _client(
        store, api_settings=_api_settings(enable_asset_regions=True, curation_limits=limits)
    )
    path = "/knowledge-v1/assets/asset-1/regions"
    headers = {"If-Match": f'"{asset.etag}"', "Idempotency-Key": "first"}
    first = client.post(path, json=_region_body(), headers=headers)
    assert first.status_code == 200, first.text
    second = client.post(
        path, json=_region_body(), headers={**headers, "Idempotency-Key": "second"}
    )
    assert second.status_code == 422 and second.json()["error"]["code"] == "region_count_exceeded"
    record = first.json()["record"]
    submitted = client.post(
        f"/knowledge-v1/records/{record['record_id']}/submit-review",
        headers={"If-Match": first.json()["etag"], "Idempotency-Key": "review-region"},
    )
    assert submitted.status_code == 200
    approved = client.post(
        f"/knowledge-v1/reviews/{submitted.json()['record']['version_id']}/decisions",
        json={"state": "approved"},
        headers={"If-Match": submitted.json()["etag"]},
    )
    assert approved.status_code == 200
    assert approved.json()["record"]["lifecycle_state"] == "active"


@pytest.mark.parametrize(
    ("setting", "value", "count", "summary", "code"),
    [
        ("max_conflict_members", 2, 3, "Dispute", "conflict_members_exceeded"),
        ("max_conflict_summary_chars", 3, 2, "four", "conflict_summary_exceeded"),
        ("max_conflict_payload_bytes", 100, 2, "Dispute", "conflict_payload_exceeded"),
    ],
)
def test_conflict_limits_nondefault_failure(
    project_root: Path,
    project_tmp: Path,
    setting: str,
    value: int,
    count: int,
    summary: str,
    code: str,
) -> None:
    store = _store(project_root, project_tmp)
    members = _active_members(store, count)
    limits = _api_settings().curation_limits.model_dump()
    limits[setting] = value
    client = _client(
        store, api_settings=_api_settings(enable_conflicts=True, curation_limits=limits)
    )
    response = client.post(
        "/knowledge-v1/conflicts",
        json=_conflict_body(members, summary=summary),
        headers={"If-Match": f'"{members[0].etag}"', "Idempotency-Key": "limited"},
    )
    assert response.status_code == 422 and response.json()["error"]["code"] == code
    assert len(store.list_current(17)) == count


@pytest.mark.parametrize("field", list(KnowledgeCurationLimits.model_fields))
def test_every_curation_limit_is_required_and_invalid_values_fail(field: str) -> None:
    limits = _api_settings().curation_limits.model_dump()
    del limits[field]
    with pytest.raises(ValueError):
        _api_settings(curation_limits=limits)
    limits = _api_settings().curation_limits.model_dump()
    limits[field] = 0.0 if field == "region_min_normalized_area" else 0
    with pytest.raises(ValueError):
        _api_settings(curation_limits=limits)


def test_curation_limits_finite_and_payload_cross_boundary() -> None:
    limits = _api_settings().curation_limits.model_dump()
    limits["region_min_normalized_area"] = float("nan")
    with pytest.raises(ValueError):
        _api_settings(curation_limits=limits)
    limits = _api_settings().curation_limits.model_dump()
    limits["max_conflict_payload_bytes"] = 4097
    with pytest.raises(ValueError, match="public payload"):
        _api_settings(curation_limits=limits)


def test_conflict_create_resolve_is_atomic_and_preserves_loser_payload(
    project_root: Path, project_tmp: Path
) -> None:
    store = _store(project_root, project_tmp)
    members = _active_members(store, 3)
    client = _client(store, api_settings=_api_settings(enable_conflicts=True))
    created = _create_conflict(client, members)
    assert created.status_code == 200, created.text
    assert created.json()["status"] == "open"
    assert _create_conflict(client, members).json() == created.json()
    assert client.get("/knowledge-v1/dashboard").json()["unresolvedConflicts"] == 1
    conflict_id = created.json()["record"]["record_id"]
    assert (
        client.post(
            f"/knowledge-v1/records/{conflict_id}/submit-review",
            headers={"If-Match": created.json()["etag"], "Idempotency-Key": "bypass"},
        ).status_code
        == 422
    )
    assert (
        client.put(
            f"/knowledge-v1/records/{conflict_id}",
            json={
                "mapping_version": "curator-mapping-v1",
                "payload": created.json()["record"]["payload"],
            },
            headers={"If-Match": created.json()["etag"]},
        ).status_code
        == 422
    )
    imported = client.post(
        "/knowledge-v1/imports/validate",
        json={"content": json.dumps(created.json()["record"]) + "\n"},
    )
    assert imported.json()["valid"] is False
    path = f"/knowledge-v1/conflicts/{conflict_id}/supersession"
    body = {"supersedingRecordId": members[0].record_id, "reason": "Trusted source wins"}
    assert client.post(path, json=body).status_code == 422
    resolved = client.post(path, json=body, headers={"If-Match": created.json()["etag"]})
    assert resolved.status_code == 200, resolved.text
    assert resolved.json()["status"] == "resolved"
    assert store.get_current(members[0].record_id) == members[0]
    for loser in members[1:]:
        superseded = store.get_current(loser.record_id)
        assert superseded.lifecycle_state is KnowledgeLifecycleState.SUPERSEDED
        assert superseded.payload_sha256 == loser.payload_sha256
        assert superseded.payload == loser.payload
        assert superseded.review.reviewed_by == "curator-7"
    assert client.get("/knowledge-v1/dashboard").json()["unresolvedConflicts"] == 0
    assert (
        client.post(path, json=body, headers={"If-Match": resolved.json()["etag"]}).status_code
        == 409
    )


def test_conflict_mid_transaction_failure_rolls_back_every_head_and_audit(
    project_root: Path, project_tmp: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    store = _store(project_root, project_tmp)
    members = _active_members(store, 3)
    client = _client(store, api_settings=_api_settings(enable_conflicts=True))
    created = _create_conflict(client, members)
    assert created.status_code == 200
    before = store.list_current(17)
    audits = store.list_audit_events(17)
    original = store._insert_audit
    calls = 0

    def fail_second(connection, event):
        nonlocal calls
        calls += 1
        if calls == 2:
            raise RuntimeError("test-owned midway failure")
        original(connection, event)

    monkeypatch.setattr(store, "_insert_audit", fail_second)
    conflict_id = created.json()["record"]["record_id"]
    response = client.post(
        f"/knowledge-v1/conflicts/{conflict_id}/supersession",
        json={"supersedingRecordId": members[0].record_id, "reason": "Winner"},
        headers={"If-Match": created.json()["etag"]},
    )
    assert response.status_code == 500
    assert calls == 2
    assert store.list_current(17) == before
    assert store.list_audit_events(17) == audits
    with closing(sqlite3.connect(store.database_path)) as connection, connection:
        assert connection.execute("SELECT COUNT(*) FROM knowledge_records").fetchone()[0] == len(
            before
        )


@pytest.mark.parametrize("mode", ["stale", "inactive", "winner"])
def test_supersession_refuses_bad_members_without_partial_write(
    project_root: Path, project_tmp: Path, mode: str
) -> None:
    store = _store(project_root, project_tmp)
    members = _active_members(store)
    if mode == "inactive":
        draft = _record("draft-member", name="Draft")
        _seed(store, draft, "seed-draft")
        members = (members[0], draft)
    client = _client(store, api_settings=_api_settings(enable_conflicts=True))
    created = _create_conflict(client, members)
    assert created.status_code == 200
    if mode == "stale":
        updated = knowledge_api_module._revised_record(
            members[0],
            members[0].payload,
            "curator-7",
            members[0].review,
            lifecycle=KnowledgeLifecycleState.ACTIVE,
        )
        store.create_version(
            updated,
            actor_id="curator-7",
            idempotency_key="move-head",
            expected_version_id=members[0].version_id,
        )
    before = store.list_current(17)
    response = client.post(
        f"/knowledge-v1/conflicts/{created.json()['record']['record_id']}/supersession",
        json={
            "supersedingRecordId": "outsider" if mode == "winner" else members[0].record_id,
            "reason": "Winner",
        },
        headers={"If-Match": created.json()["etag"]},
    )
    assert response.status_code == (422 if mode == "winner" else 409)
    assert (
        response.json()["error"]["code"]
        == {
            "stale": "conflict_stale",
            "inactive": "conflict_member_not_active",
            "winner": "conflict_winner_invalid",
        }[mode]
    )
    assert store.list_current(17) == before


def test_conflict_dismissal_is_approved_and_does_not_change_members(
    project_root: Path, project_tmp: Path
) -> None:
    store = _store(project_root, project_tmp)
    members = _active_members(store)
    client = _client(store, api_settings=_api_settings(enable_conflicts=True))
    created = _create_conflict(client, members)
    path = f"/knowledge-v1/conflicts/{created.json()['record']['record_id']}/dismissal"
    assert client.post(path, json={"reason": "No contradiction"}).status_code == 422
    dismissed = client.post(
        path, json={"reason": "No contradiction"}, headers={"If-Match": created.json()["etag"]}
    )
    assert dismissed.status_code == 200, dismissed.text
    assert dismissed.json()["status"] == "dismissed"
    assert dismissed.json()["record"]["review"]["state"] == "approved"
    assert all(store.get_current(m.record_id) == m for m in members)
    assert client.get("/knowledge-v1/conflicts").json()["items"][0] == dismissed.json()


@pytest.mark.parametrize("flag", ["enable_asset_regions", "enable_conflicts"])
@pytest.mark.parametrize("enabled", [True, False])
def test_public_curation_flags_must_equal_backend(
    project_root: Path, project_tmp: Path, flag: str, enabled: bool
) -> None:
    settings = _api_settings(**{flag: enabled})
    feature = "asset_regions" if flag == "enable_asset_regions" else "conflicts"
    runtime = _public_runtime(**{feature: not enabled})
    with pytest.raises(ValueError, match="public curation features"):
        create_knowledge_app(
            store=_store(project_root, project_tmp),
            import_limits=_import_limits(),
            api_settings=settings,
            public_runtime=runtime,
            record_scan_limit=17,
            authorizer=FixedAuthorizer(GatewayPrincipal("curator-7")),
        )


@pytest.mark.parametrize(
    "path",
    [
        "/assets/asset-1/regions",
        "/conflicts",
        "/conflicts/missing/supersession",
        "/conflicts/missing/dismissal",
    ],
)
def test_curation_mutations_always_require_actor(
    project_root: Path, project_tmp: Path, path: str
) -> None:
    store = _store(project_root, project_tmp)
    asset = _seed_asset(store)
    members = _active_members(store)
    settings = _api_settings(
        enable_asset_regions=True, enable_conflicts=True, trusted_gateway_required=False
    )
    client = _client(store, api_settings=settings, authorizer=FixedAuthorizer(None))
    body = (
        _region_body()
        if "regions" in path
        else _conflict_body(members)
        if path == "/conflicts"
        else {"reason": "Dismissed"}
        if "dismissal" in path
        else {"supersedingRecordId": "member-0", "reason": "Winner"}
    )
    response = client.post(
        f"/knowledge-v1{path}",
        json=body,
        headers={"If-Match": f'"{asset.etag}"', "Idempotency-Key": "auth"},
    )
    assert response.status_code == 401 and response.json()["error"]["code"] == "identity_required"


def test_conflict_create_requires_headers_and_actor_scopes_idempotency(
    project_root: Path, project_tmp: Path
) -> None:
    store = _store(project_root, project_tmp)
    members = _active_members(store)
    settings = _api_settings(enable_conflicts=True)
    client = _client(store, api_settings=settings)
    assert (
        client.post(
            "/knowledge-v1/conflicts",
            json=_conflict_body(members),
            headers={"Idempotency-Key": "key"},
        ).status_code
        == 422
    )
    assert (
        client.post(
            "/knowledge-v1/conflicts",
            json=_conflict_body(members),
            headers={"If-Match": f'"{members[0].etag}"'},
        ).status_code
        == 422
    )
    first = _create_conflict(client, members)
    assert first.status_code == 200
    changed = client.post(
        "/knowledge-v1/conflicts",
        json=_conflict_body(members, summary="Changed"),
        headers={"If-Match": f'"{members[0].etag}"', "Idempotency-Key": "conflict-once"},
    )
    assert changed.status_code == 409
    other_actor = _client(
        store, api_settings=settings, authorizer=FixedAuthorizer(GatewayPrincipal("curator-8"))
    )
    other = _create_conflict(other_actor, members)
    assert (
        other.status_code == 200
        and first.json()["record"]["record_id"] != other.json()["record"]["record_id"]
    )
    assert len(client.get("/knowledge-v1/conflicts").json()["items"]) == 2


def test_region_link_validation_and_generic_edit_refusal(
    project_root: Path, project_tmp: Path
) -> None:
    from image_correction.references import ReferenceConcept

    store = _store(project_root, project_tmp)
    asset = _seed_asset(store)
    concept = _curation_record(
        _record("owner", name="owner"),
        ConceptPayload(
            concept=ReferenceConcept(
                concept_id="concept-1",
                version_id="concept-reference-v1",
                kind="insignia",
                preferred_label="Badge",
            )
        ),
    )
    _seed(store, concept, "seed-concept")
    client = _client(store, api_settings=_api_settings(enable_asset_regions=True))
    path = "/knowledge-v1/assets/asset-1/regions"
    headers = {"If-Match": f'"{asset.etag}"', "Idempotency-Key": "links"}
    for ids in (["missing"], ["rights-1"]):
        response = client.post(path, json=_region_body(concept_ids=ids), headers=headers)
        assert (
            response.status_code == 422
            and response.json()["error"]["code"] == "region_link_invalid"
        )
    created = client.post(path, json=_region_body(concept_ids=["concept-1"]), headers=headers)
    assert created.status_code == 200
    record = created.json()["record"]
    response = client.put(
        f"/knowledge-v1/records/{record['record_id']}",
        json={"mapping_version": "curator-mapping-v1", "payload": record["payload"]},
        headers={"If-Match": created.json()["etag"]},
    )
    assert (
        response.status_code == 422
        and response.json()["error"]["code"] == "dedicated_route_required"
    )
    assert client.get(f"/knowledge-v1/records/{record['record_id']}").json()["stale"] is False


def test_concurrent_region_creates_enforce_count_once(
    project_root: Path, project_tmp: Path
) -> None:
    from concurrent.futures import ThreadPoolExecutor

    store = _store(project_root, project_tmp)
    asset = _seed_asset(store)
    limits = _api_settings().curation_limits.model_dump()
    limits["max_regions_per_asset"] = 1
    with _client(
        store, api_settings=_api_settings(enable_asset_regions=True, curation_limits=limits)
    ) as client:

        def create(key: str):
            return client.post(
                "/knowledge-v1/assets/asset-1/regions",
                json=_region_body(),
                headers={"If-Match": f'"{asset.etag}"', "Idempotency-Key": key},
            )

        with ThreadPoolExecutor(max_workers=2) as pool:
            futures = [pool.submit(create, key) for key in ("one", "two")]
            responses = [future.result(timeout=10) for future in futures]
        assert sorted(r.status_code for r in responses) == [200, 422]
        assert client.get("/knowledge-v1/assets/asset-1/regions").json()["total"] == 1


def test_curation_complete_scan_enforces_nondefault_api_bound(
    project_root: Path, project_tmp: Path
) -> None:
    store = _store(project_root, project_tmp)
    asset = _seed_asset(store)
    settings = _api_settings(enable_asset_regions=True, record_scan_limit=7, public_page_size=7)
    app = create_knowledge_app(
        store=store,
        import_limits=_import_limits(),
        api_settings=settings,
        public_runtime=_public_runtime(asset_regions=True),
        record_scan_limit=settings.record_scan_limit,
        authorizer=FixedAuthorizer(GatewayPrincipal("curator-7")),
    )
    with TestClient(app, raise_server_exceptions=False) as client:
        for i in range(4):
            _seed(store, _record(f"extra-{i}", name="Extra"), f"extra-{i}")
        response = client.post(
            "/knowledge-v1/assets/asset-1/regions",
            json=_region_body(),
            headers={"If-Match": f'"{asset.etag}"', "Idempotency-Key": "bounded"},
        )
        assert response.status_code == 503
        assert response.json()["error"]["code"] == "store_capacity_exhausted"
        assert client.get("/knowledge-v1/conflicts").status_code == 404
        assert len(store.list_current(17)) == 8


def test_region_list_staleness_and_scan_overflow(project_root: Path, project_tmp: Path) -> None:
    store = _store(project_root, project_tmp)
    asset = _seed_asset(store)
    settings = _api_settings(enable_asset_regions=True, record_scan_limit=7, public_page_size=7)
    app = create_knowledge_app(
        store=store,
        import_limits=_import_limits(),
        api_settings=settings,
        public_runtime=_public_runtime(asset_regions=True),
        record_scan_limit=7,
        authorizer=FixedAuthorizer(GatewayPrincipal("curator-7")),
    )
    with TestClient(app, raise_server_exceptions=False) as client:
        created = client.post(
            "/knowledge-v1/assets/asset-1/regions",
            json=_region_body(),
            headers={"If-Match": f'"{asset.etag}"', "Idempotency-Key": "list-staleness"},
        )
        assert created.status_code == 200, created.text
        region_id = created.json()["record"]["record_id"]
        for i in range(2):
            _seed(store, _record(f"000-{i}", name="Earlier"), f"earlier-{i}")

        record_path = f"/knowledge-v1/records/{region_id}"
        filters = {"search": region_id}
        direct = client.get(record_path)
        listed = client.get("/knowledge-v1/records", params=filters)
        assert direct.status_code == listed.status_code == 200
        assert listed.json()["total"] == 1
        region = listed.json()["items"][0]
        assert region["record"]["record_id"] == region_id
        assert region["stale"] is direct.json()["stale"] is False

        revised = knowledge_api_module._revised_record(
            asset, asset.payload, "seed-curator", ReviewDecision(state=ReviewState.DRAFT)
        )
        store.create_version(
            revised,
            actor_id="seed-curator",
            idempotency_key="revise-staleness-asset",
            expected_version_id=asset.version_id,
        )
        direct = client.get(record_path)
        listed = client.get("/knowledge-v1/records", params=filters)
        assert direct.status_code == listed.status_code == 200
        assert listed.json()["items"][0]["stale"] is direct.json()["stale"] is True

        _seed(store, _record("000-2", name="Earlier"), "earlier-2")
        for overflow in (
            client.get("/knowledge-v1/records", params=filters),
            client.get("/knowledge-v1/dashboard"),
        ):
            assert overflow.status_code == 503
            assert overflow.json()["error"]["code"] == "store_capacity_exhausted"


def test_region_create_key_squat_returns_fixed_409_without_write(
    project_root: Path, project_tmp: Path
) -> None:
    store = _store(project_root, project_tmp)
    asset = _seed_asset(store)
    squatted = knowledge_api_module._derived_key("region", "curator-7", "victim-key")
    _seed(store, _record(squatted, name="Private squatter payload"), "squat")
    heads, audit = store.list_current(17), store.list_audit_events(17)
    with _client(store, api_settings=_api_settings(enable_asset_regions=True)) as client:
        response = client.post(
            "/knowledge-v1/assets/asset-1/regions",
            json=_region_body(),
            headers={"If-Match": f'"{asset.etag}"', "Idempotency-Key": "victim-key"},
        )
    assert response.status_code == 409
    assert response.json()["error"]["code"] == "idempotency_conflict"
    assert "Private squatter payload" not in response.text
    assert store.list_current(17) == heads and store.list_audit_events(17) == audit


def test_cross_domain_conflict_members_return_422_without_write(
    project_root: Path, project_tmp: Path
) -> None:
    store = _store(project_root, project_tmp)
    first = _record("member-a", name="Private first payload")
    second = KnowledgeRecord.model_validate(
        {
            **_record("member-b", name="Private second payload").model_dump(mode="python"),
            "domain": KnowledgeDomain.VIETNAMESE_UNIFORM,
        }
    )
    _seed(store, first, "first")
    _seed(store, second, "second")
    heads, audit = store.list_current(17), store.list_audit_events(17)
    with _client(store, api_settings=_api_settings(enable_conflicts=True)) as client:
        response = _create_conflict(client, (first, second))
    assert response.status_code == 422
    assert response.json()["error"]["code"] == "conflict_member_invalid"
    assert "Private" not in response.text
    assert store.list_current(17) == heads and store.list_audit_events(17) == audit


def test_cross_domain_region_links_return_422_without_write(
    project_root: Path, project_tmp: Path
) -> None:
    from image_correction.references import ReferenceConcept

    store = _store(project_root, project_tmp)
    asset = _seed_asset(store)
    owner = KnowledgeRecord.model_validate(
        {
            **_record("owner", name="owner").model_dump(mode="python"),
            "domain": KnowledgeDomain.VIETNAMESE_UNIFORM,
        }
    )
    concept = _curation_record(
        owner,
        ConceptPayload(
            concept=ReferenceConcept(
                concept_id="foreign-concept",
                version_id="foreign-reference-v1",
                kind="insignia",
                preferred_label="Private foreign payload",
            )
        ),
    )
    _seed(store, concept, "foreign")
    heads, audit = store.list_current(17), store.list_audit_events(17)
    with _client(store, api_settings=_api_settings(enable_asset_regions=True)) as client:
        response = client.post(
            "/knowledge-v1/assets/asset-1/regions",
            json=_region_body(concept_ids=[concept.record_id]),
            headers={"If-Match": f'"{asset.etag}"', "Idempotency-Key": "foreign-link"},
        )
    assert response.status_code == 422
    assert response.json()["error"]["code"] == "region_link_invalid"
    assert "Private foreign payload" not in response.text
    assert store.list_current(17) == heads and store.list_audit_events(17) == audit


@pytest.mark.parametrize("loser_id", ["assertion-2", "asset-1"])
def test_linked_loser_resolution_refuses_atomically_and_index_still_builds(
    project_root: Path, project_tmp: Path, loser_id: str
) -> None:
    from image_correction.knowledge_index import prepare_knowledge_index_build
    from tests.unit import test_knowledge_index as index_tests

    store = index_tests._store(project_root, project_tmp)
    index_tests._write(store, index_tests._corpus(extra_assertion_value="blue"))
    settings = index_tests._settings(project_tmp)
    before = prepare_knowledge_index_build(
        store, settings, max_records=32, evaluated_at=index_tests.NOW
    )
    assert before.documents
    winner = store.get_current("assertion-1")
    loser = store.get_current(loser_id)
    assert winner is not None and loser is not None
    with _client(store, api_settings=_api_settings(enable_conflicts=True)) as client:
        created = _create_conflict(client, (winner, loser))
        assert created.status_code == 200, created.text
        heads, audit = store.list_current(64), store.list_audit_events(64)
        response = client.post(
            f"/knowledge-v1/conflicts/{created.json()['record']['record_id']}/supersession",
            json={"supersedingRecordId": winner.record_id, "reason": "Newer source"},
            headers={"If-Match": created.json()["etag"]},
        )
    assert response.status_code == 409, response.text
    assert response.json()["error"]["code"] == "conflict_loser_referenced"
    assert (
        response.json()["error"]["message"] == "Conflict resolution would invalidate active links."
    )
    assert store.list_current(64) == heads and store.list_audit_events(64) == audit
    after = prepare_knowledge_index_build(
        store, settings, max_records=32, evaluated_at=index_tests.NOW
    )
    assert after.documents == before.documents


def _approve_asset_with_draft_dependencies(client: TestClient, store: KnowledgeStore) -> None:
    """Approve the seeded asset through the API while its policy records stay draft."""
    asset = store.get_current("asset-1")
    assert asset is not None
    submitted = client.post(
        "/knowledge-v1/records/asset-1/submit-review",
        headers={"If-Match": f'"{asset.etag}"', "Idempotency-Key": "submit-asset"},
    )
    assert submitted.status_code == 200, submitted.text
    decided = client.post(
        f"/knowledge-v1/reviews/{submitted.json()['record']['version_id']}/decisions",
        json={"state": "approved"},
        headers={"If-Match": submitted.json()["etag"]},
    )
    assert decided.status_code == 200, decided.text
    head, policy = store.get_current("asset-1"), store.get_current("app-1")
    assert head is not None and policy is not None
    assert head.lifecycle_state is KnowledgeLifecycleState.ACTIVE
    assert policy.lifecycle_state is KnowledgeLifecycleState.DRAFT


@pytest.mark.parametrize("graph_already_invalid", [False, True])
def test_unlinked_loser_resolution_depends_on_prewrite_active_graph(
    project_root: Path, project_tmp: Path, graph_already_invalid: bool
) -> None:
    store = _store(project_root, project_tmp)
    _seed_asset(store)
    members = _active_members(store, 2)
    with _client(store, api_settings=_api_settings(enable_conflicts=True)) as client:
        if graph_already_invalid:
            _approve_asset_with_draft_dependencies(client, store)
        created = _create_conflict(client, members)
        assert created.status_code == 200, created.text
        heads, audit = store.list_current(17), store.list_audit_events(17)
        response = client.post(
            f"/knowledge-v1/conflicts/{created.json()['record']['record_id']}/supersession",
            json={"supersedingRecordId": members[0].record_id, "reason": "Unrelated winner"},
            headers={"If-Match": created.json()["etag"]},
        )
    if graph_already_invalid:
        assert response.status_code == 409, response.text
        error = response.json()["error"]
        assert error["code"] == "active_graph_invalid"
        assert error["message"] == (
            "The active knowledge graph is invalid and this resolution would not repair it."
        )
        assert store.list_current(17) == heads and store.list_audit_events(17) == audit
        loser = store.get_current(members[1].record_id)
        assert loser is not None and loser.lifecycle_state is KnowledgeLifecycleState.ACTIVE
    else:
        assert response.status_code == 200, response.text
        assert response.json()["status"] == "resolved"
        loser = store.get_current(members[1].record_id)
        assert loser is not None and loser.lifecycle_state is KnowledgeLifecycleState.SUPERSEDED


def _decide_through_api(
    client: TestClient, store: KnowledgeStore, record_id: str, state: str, key: str
):
    head = store.get_current(record_id)
    assert head is not None
    submitted = client.post(
        f"/knowledge-v1/records/{record_id}/submit-review",
        headers={"If-Match": f'"{head.etag}"', "Idempotency-Key": key},
    )
    assert submitted.status_code == 200, submitted.text
    body = {"state": state} if state == "approved" else {"state": state, "reason": "wrong"}
    return client.post(
        f"/knowledge-v1/reviews/{submitted.json()['record']['version_id']}/decisions",
        json=body,
        headers={"If-Match": submitted.json()["etag"]},
    )


def _assert_active_graph(store: KnowledgeStore, *, valid: bool) -> None:
    """Apply the index's active-approved filter and link validators directly."""
    from image_correction.knowledge_contracts import (
        AssetRegionPayload,
        ConflictPayload,
        KnowledgeContractError,
        validate_knowledge_links,
    )

    active = tuple(
        record
        for record in store.list_current(17)
        if record.lifecycle_state is KnowledgeLifecycleState.ACTIVE
        and record.review.state is ReviewState.APPROVED
        and not isinstance(record.payload, (AssetRegionPayload, ConflictPayload))
    )
    if valid:
        validate_knowledge_links(active)
    else:
        with pytest.raises(KnowledgeContractError):
            validate_knowledge_links(active)


def test_resolution_that_repairs_an_invalid_active_graph_is_allowed(
    project_root: Path, project_tmp: Path
) -> None:
    """OPUS-D7A3-N1: a rejected dependency left no API path back; now a repair resolves."""
    from image_correction.knowledge_index import KnowledgeIndexError, prepare_knowledge_index_build
    from tests.unit import test_knowledge_index as index_tests

    store = _store(project_root, project_tmp)
    _seed_asset(store)
    members = _active_members(store, 1)
    settings = index_tests._settings(project_tmp)
    with _client(store, api_settings=_api_settings(enable_conflicts=True)) as client:
        _approve_asset_with_draft_dependencies(client, store)
        rejected = _decide_through_api(client, store, "app-1", "rejected", "submit-app")
        assert rejected.status_code == 200, rejected.text
        _assert_active_graph(store, valid=False)
        with pytest.raises(KnowledgeIndexError, match="active knowledge graph is invalid"):
            prepare_knowledge_index_build(
                store, settings, max_records=17, evaluated_at=index_tests.NOW
            )
        asset = store.get_current("asset-1")
        assert asset is not None
        created = _create_conflict(client, (members[0], asset))
        assert created.status_code == 200, created.text
        response = client.post(
            f"/knowledge-v1/conflicts/{created.json()['record']['record_id']}/supersession",
            json={"supersedingRecordId": members[0].record_id, "reason": "Retire broken asset"},
            headers={"If-Match": created.json()["etag"]},
        )
    assert response.status_code == 200, response.text
    assert response.json()["status"] == "resolved"
    head = store.get_current("asset-1")
    assert head is not None and head.lifecycle_state is KnowledgeLifecycleState.SUPERSEDED
    _assert_active_graph(store, valid=True)
    # The seeded rights policy denies text indexing, so the build now reaches its
    # indexable-asset stage instead of failing on the graph.
    with pytest.raises(KnowledgeIndexError, match="no indexable authoritative assets"):
        prepare_knowledge_index_build(store, settings, max_records=17, evaluated_at=index_tests.NOW)


def test_approval_refuses_a_link_to_a_rejected_record_without_writing(
    project_root: Path, project_tmp: Path
) -> None:
    store = _store(project_root, project_tmp)
    _seed_asset(store)
    with _client(store, api_settings=_api_settings()) as client:
        rejected = _decide_through_api(client, store, "app-1", "rejected", "submit-app")
        assert rejected.status_code == 200, rejected.text
        asset = store.get_current("asset-1")
        assert asset is not None
        submitted = client.post(
            "/knowledge-v1/records/asset-1/submit-review",
            headers={"If-Match": f'"{asset.etag}"', "Idempotency-Key": "submit-asset"},
        )
        assert submitted.status_code == 200, submitted.text
        heads, audit = store.list_current(17), store.list_audit_events(17)
        response = client.post(
            f"/knowledge-v1/reviews/{submitted.json()['record']['version_id']}/decisions",
            json={"state": "approved"},
            headers={"If-Match": submitted.json()["etag"]},
        )
    assert response.status_code == 409, response.text
    error = response.json()["error"]
    assert error["code"] == "review_links_unresolved"
    assert error["message"] == (
        "Approval refused: the record links to a missing, rejected, superseded, "
        "withdrawn or incompatible record."
    )
    assert store.list_current(17) == heads and store.list_audit_events(17) == audit
    head = store.get_current("asset-1")
    assert head is not None and head.lifecycle_state is KnowledgeLifecycleState.DRAFT
    assert head.review.state is ReviewState.PENDING_REVIEW


def test_approval_still_succeeds_when_links_are_active_or_awaiting_review(
    project_root: Path, project_tmp: Path
) -> None:
    store = _store(project_root, project_tmp)
    _seed_asset(store)
    with _client(store, api_settings=_api_settings()) as client:
        for record_id in ("app-1", "transfer-1", "rights-1", "asset-1"):
            decided = _decide_through_api(client, store, record_id, "approved", f"s-{record_id}")
            assert decided.status_code == 200, decided.text
            assert decided.json()["record"]["lifecycle_state"] == "active"
    _assert_active_graph(store, valid=True)


def test_approval_scan_enforces_nondefault_api_bound(project_root: Path, project_tmp: Path) -> None:
    store = _store(project_root, project_tmp)
    _seed_asset(store)
    settings = _api_settings(record_scan_limit=7, public_page_size=7)
    app = create_knowledge_app(
        store=store,
        import_limits=_import_limits(),
        api_settings=settings,
        public_runtime=_public_runtime(),
        record_scan_limit=settings.record_scan_limit,
        authorizer=FixedAuthorizer(GatewayPrincipal("curator-7")),
    )
    with TestClient(app, raise_server_exceptions=False) as client:
        rights = store.get_current("rights-1")
        assert rights is not None
        submitted = client.post(
            "/knowledge-v1/records/rights-1/submit-review",
            headers={"If-Match": f'"{rights.etag}"', "Idempotency-Key": "submit-rights"},
        )
        assert submitted.status_code == 200, submitted.text
        for i in range(4):
            _seed(store, _record(f"extra-{i}", name="Extra"), f"extra-{i}")
        heads, audit = store.list_current(17), store.list_audit_events(17)
        response = client.post(
            f"/knowledge-v1/reviews/{submitted.json()['record']['version_id']}/decisions",
            json={"state": "approved"},
            headers={"If-Match": submitted.json()["etag"]},
        )
    assert response.status_code == 503
    assert response.json()["error"]["code"] == "store_capacity_exhausted"
    assert store.list_current(17) == heads and store.list_audit_events(17) == audit


def _transport_gap_settings(**overrides: object) -> KnowledgeApiSettings:
    # Committed profiles accept a request far above the response cap (dev: 256 MiB against
    # 64 MiB); the small fixture keeps that shape: request 64 KiB, response 8 KiB, payload 4 KiB.
    return _api_settings(
        max_request_bytes=65_536,
        max_response_bytes=8_192,
        public_max_payload_bytes=4_096,
        enable_asset_regions=True,
        enable_conflicts=True,
        **overrides,
    )


def test_region_label_above_response_cap_is_refused_before_commit_and_lists_work(
    project_root: Path, project_tmp: Path
) -> None:
    store = _store(project_root, project_tmp)
    asset = _seed_asset(store)
    client = _client(store, api_settings=_transport_gap_settings())
    path = "/knowledge-v1/assets/asset-1/regions"
    heads, audit = store.list_current(17), store.list_audit_events(17)
    refused = client.post(
        path,
        json=_region_body(label="x" * 20_000),
        headers={"If-Match": f'"{asset.etag}"', "Idempotency-Key": "huge-label"},
    )
    assert refused.status_code == 422, refused.status_code
    assert refused.json()["error"]["code"] == "region_label_exceeded"
    assert store.list_current(17) == heads and store.list_audit_events(17) == audit
    created = client.post(
        path,
        json=_region_body(label="y" * 3_000),
        headers={"If-Match": f'"{asset.etag}"', "Idempotency-Key": "fits-label"},
    )
    assert created.status_code == 200, created.text
    assert client.get(path).status_code == 200
    assert client.get("/knowledge-v1/records").status_code == 200


def test_review_reason_above_response_cap_is_refused_before_commit_and_lists_work(
    project_root: Path, project_tmp: Path
) -> None:
    store = _store(project_root, project_tmp)
    _seed(store, _record("publisher-1", name="Original"), "seed-publisher")
    client = _client(store, api_settings=_transport_gap_settings())
    current = store.get_current("publisher-1")
    assert current is not None
    submitted = client.post(
        "/knowledge-v1/records/publisher-1/submit-review",
        headers={"If-Match": f'"{current.etag}"', "Idempotency-Key": "submit-publisher"},
    )
    assert submitted.status_code == 200, submitted.text
    heads, audit = store.list_current(17), store.list_audit_events(17)
    decisions = f"/knowledge-v1/reviews/{submitted.json()['record']['version_id']}/decisions"
    refused = client.post(
        decisions,
        json={"state": "rejected", "reason": "r" * 20_000},
        headers={"If-Match": submitted.json()["etag"]},
    )
    assert refused.status_code == 422, refused.status_code
    assert refused.json()["error"]["code"] == "review_reason_exceeded"
    assert store.list_current(17) == heads and store.list_audit_events(17) == audit
    rejected = client.post(
        decisions,
        json={"state": "rejected", "reason": "r" * 3_000},
        headers={"If-Match": submitted.json()["etag"]},
    )
    assert rejected.status_code == 200, rejected.text
    assert client.get("/knowledge-v1/records").status_code == 200


def test_record_payload_above_response_cap_is_refused_before_commit(
    project_root: Path, project_tmp: Path
) -> None:
    store = _store(project_root, project_tmp)
    _seed(store, _record("publisher-1", name="Original"), "seed-publisher")
    client = _client(store, api_settings=_transport_gap_settings())
    current = store.get_current("publisher-1")
    assert current is not None
    heads, audit = store.list_current(17), store.list_audit_events(17)

    def update(name: str):
        return client.put(
            "/knowledge-v1/records/publisher-1",
            json={
                "mapping_version": "curator-mapping-v1",
                "payload": {
                    "kind": "publisher",
                    "publisher_id": "publisher-1",
                    "name": name,
                    "authority_tier": "official",
                    "jurisdiction": "VN",
                },
            },
            headers={"If-Match": f'"{current.etag}"'},
        )

    refused = update("n" * 20_000)
    assert refused.status_code == 422, refused.status_code
    assert refused.json()["error"]["code"] == "record_payload_exceeded"
    assert store.list_current(17) == heads and store.list_audit_events(17) == audit
    assert update("n" * 3_000).status_code == 200
    assert client.get("/knowledge-v1/records").status_code == 200


@pytest.mark.parametrize("route", ["supersession", "dismissal"])
def test_conflict_reason_above_response_cap_is_refused_before_commit_and_lists_work(
    project_root: Path, project_tmp: Path, route: str
) -> None:
    store = _store(project_root, project_tmp)
    members = _active_members(store)
    client = _client(store, api_settings=_transport_gap_settings())
    created = _create_conflict(client, members)
    assert created.status_code == 200, created.text
    path = f"/knowledge-v1/conflicts/{created.json()['record']['record_id']}/{route}"
    heads, audit = store.list_current(17), store.list_audit_events(17)

    def body(reason: str) -> dict[str, str]:
        if route == "supersession":
            return {"supersedingRecordId": members[0].record_id, "reason": reason}
        return {"reason": reason}

    refused = client.post(
        path, json=body("c" * 20_000), headers={"If-Match": created.json()["etag"]}
    )
    assert refused.status_code == 422, refused.status_code
    assert refused.json()["error"]["code"] == "conflict_payload_exceeded"
    assert store.list_current(17) == heads and store.list_audit_events(17) == audit
    assert client.get("/knowledge-v1/conflicts").status_code == 200
