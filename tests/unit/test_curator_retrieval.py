"""Curator trust-boundary tests with a real store and a labeled embedding double."""

from __future__ import annotations

import asyncio
import hashlib
import json
from collections.abc import Callable
from datetime import timedelta
from pathlib import Path
from typing import Any

import pytest
from httpx import ASGITransport, AsyncClient
from hypothesis import example, given
from hypothesis import strategies as st
from pydantic import ValidationError

from image_correction import knowledge_server
from image_correction.config import (
    KnowledgeApiSettings,
    KnowledgeCuratorContextSettings,
    RuntimeSettings,
    load_runtime_settings,
    resolve_runtime_settings,
    runtime_settings_identity_payload,
)
from image_correction.curator_retrieval import (
    CuratorContext,
    CuratorContextError,
    CuratorRetrievalRequest,
    unique_json_object,
)
from image_correction.knowledge_api import (
    BundleFreezeRequest,
    GatewayPrincipal,
    KnowledgeApiError,
    RetrievalRequest,
)
from image_correction.knowledge_production import ConcreteKnowledgeProductionService
from image_correction.model_text_reader import ModelTextReader
from image_correction.reference_bundles import FrozenReferenceBundle
from image_correction.reference_bundles import _digest as bundle_digest
from image_correction.reference_retrieval import RequirementRetrievalResult
from image_correction.reviewed_plan_lineage import encode_lineage
from tests.support.embedding_service_profile import managed_knowledge_dev_payload
from tests.support.store_transfer import labelled_store_reader
from tests.unit.test_knowledge_api import FixedAuthorizer, _api_settings
from tests.unit.test_knowledge_index import (
    NOW,
    _context,
    _corpus,
    _ledger,
    _ProductionEmbedding,
    _wait_until_ready,
    _write,
)
from tests.unit.test_reviewed_plan_lineage import _child, _lineage, _parent


def _grant(actor: str) -> dict[str, Any]:
    ledger = _ledger()
    lineage = _lineage(
        parent=_parent(actor_id=actor, ledger_id=ledger.ledger_id, ledger_sha256=ledger.sha256),
        child=_child(actor_id=actor, expires_at=NOW + timedelta(hours=1)),
        reviewed_at=NOW - timedelta(minutes=1),
    )
    return {
        "actor_id": actor,
        "requirement_id": ledger.requirements[0].id,
        "ledger": ledger.model_dump(mode="json"),
        "reviewed_lineage": json.loads(encode_lineage(lineage)),
        "applicability": _context().model_dump(mode="json"),
    }


def _manifest(
    root: Path,
    grants: list[dict[str, Any]],
    *,
    legacy_bundles: list[dict[str, str]] | None = None,
    name: str = "curator-context.json",
    **settings: Any,
) -> dict[str, Any]:
    document = {
        "schema_version": "curator-context-v1",
        "grants": grants,
        "legacy_bundles": legacy_bundles or [],
    }
    encoded = json.dumps(document, ensure_ascii=False).encode("utf-8")
    (root / name).write_bytes(encoded)
    return {
        "manifest_path": name,
        "manifest_sha256": hashlib.sha256(encoded).hexdigest(),
        "manifest_max_bytes": len(encoded),
        "manifest_max_entries": len(grants) + len(document["legacy_bundles"]) + 1,
        "receipt_ttl_seconds": 20.0,
        "receipt_max_entries": 3,
        "receipt_max_entries_per_actor": 2,
        "receipt_max_bytes": 30_000,
        **settings,
    }


def _selectors() -> dict[str, str | int]:
    requirement = _ledger().requirements[0]
    return {
        "requirementId": requirement.id,
        "query": requirement.text,
        "language": "en",
        "domain": "vietnamese_uniform",
        "limit": 2,
    }


def test_manifest_pins_file_review_actor_digest_and_entry_bounds(project_tmp: Path) -> None:
    actor = "curator-1"
    grant = _grant(actor)
    values = _manifest(project_tmp, [grant, _grant("curator-2")], name="reviewed.json")

    def load(**changes: Any) -> CuratorContext:
        return CuratorContext(
            KnowledgeCuratorContextSettings.model_validate(values | changes),
            project_root=project_tmp,
            single_actor=None,
        )

    context = load(manifest_max_entries=2)
    found = context.grant(actor, grant["requirement_id"], NOW)
    assert found is not None and found.ledger == _ledger()
    assert context.grant("other-actor", grant["requirement_id"], NOW) is None
    assert context.grant(actor, grant["requirement_id"], NOW + timedelta(hours=1)) is None
    for invalid in (
        {"manifest_path": "missing.json"},
        {"manifest_sha256": "0" * 64},
        {"manifest_max_bytes": values["manifest_max_bytes"] - 1},
        {"manifest_max_entries": 1},
    ):
        with pytest.raises(CuratorContextError):
            load(**invalid)
    for invalid_grants in (
        [grant, grant],
        [grant | {"actor_id": "curator-2"}],
        [grant | {"requirement_id": "other-requirement"}],
        [grant | {"reviewed_lineage": _grant("curator-2")["reviewed_lineage"]}],
        [grant | {"applicability": {"target_entity_id": "concept-1"}}],
    ):
        settings = KnowledgeCuratorContextSettings.model_validate(
            _manifest(project_tmp, invalid_grants)
        )
        with pytest.raises(CuratorContextError):
            CuratorContext(settings, project_root=project_tmp, single_actor=None)
    wrong_digest = _grant(actor)
    wrong_digest["reviewed_lineage"]["parent"]["ledger_sha256"] = "0" * 64
    with pytest.raises(CuratorContextError):
        CuratorContext(
            KnowledgeCuratorContextSettings.model_validate(_manifest(project_tmp, [wrong_digest])),
            project_root=project_tmp,
            single_actor=actor,
        )
    with pytest.raises(CuratorContextError):
        CuratorContext(context.settings, project_root=project_tmp, single_actor=actor)
    (project_tmp / "hardlink.json").hardlink_to(project_tmp / values["manifest_path"])
    with pytest.raises(CuratorContextError):
        load(manifest_path="hardlink.json")


def test_curator_context_settings_are_required_and_validated(project_tmp: Path) -> None:
    payload = _api_settings().model_dump()
    del payload["curator_context"]
    with pytest.raises(ValidationError, match="curator_context"):
        KnowledgeApiSettings.model_validate(payload)
    values = _manifest(project_tmp, [_grant("curator-1")])
    for field in KnowledgeCuratorContextSettings.model_fields:
        missing = values.copy()
        del missing[field]
        with pytest.raises(ValidationError, match=field):
            KnowledgeCuratorContextSettings.model_validate(missing)
    for invalid in (
        {"manifest_path": "../outside.json"},
        {"manifest_path": ".secrets./artifact.json"},
        {"manifest_sha256": "invalid"},
        {"manifest_max_bytes": 0},
        {"manifest_max_entries": 0},
        {"receipt_ttl_seconds": float("inf")},
        {"receipt_max_entries": 1},
        {"receipt_max_entries_per_actor": 0},
        {"receipt_max_bytes": 0},
    ):
        with pytest.raises(ValidationError):
            KnowledgeCuratorContextSettings.model_validate(values | invalid)
    with pytest.raises(ValidationError, match="requires enabled retrieval"):
        _api_settings(curator_context=values)


def test_runtime_identity_binds_only_an_enabled_curator_context(
    project_root: Path, project_tmp: Path
) -> None:
    disabled = load_runtime_settings("configs/dev.yaml", project_root).settings
    profile = disabled.model_dump(mode="json")
    api = profile["knowledge"]["api"]
    assert api["curator_context"] is None
    disabled_identity = runtime_settings_identity_payload(disabled)
    assert "curator_context" not in disabled_identity["knowledge"]["api"]

    api["curator_context"] = _manifest(project_tmp, [_grant("curator-1")])
    enabled = RuntimeSettings.model_validate(profile)
    enabled_identity = runtime_settings_identity_payload(enabled)
    assert enabled_identity["knowledge"]["api"].pop("curator_context") == api["curator_context"]
    assert enabled_identity == disabled_identity


def test_receipt_profile_controls_expiry_actor_total_and_byte_bounds(project_tmp: Path) -> None:
    values = _manifest(project_tmp, [_grant("curator-1")])
    now = 0.0

    def clock() -> float:
        return now

    def context(**changes: Any) -> CuratorContext:
        return CuratorContext(
            KnowledgeCuratorContextSettings.model_validate(values | changes),
            project_root=project_tmp,
            single_actor=None,
            monotonic=clock,
        )

    request = CuratorRetrievalRequest.model_validate(_selectors())
    result = RequirementRetrievalResult(
        snapshot_id="snapshot-1",
        requirement_id=request.requirement_id,
        query_text=request.query,
        candidates=(),
    )
    registry = context(receipt_ttl_seconds=10.0, receipt_max_entries_per_actor=1)
    receipt = registry.issue("actor-1", request, result)
    assert receipt is not None
    assert registry.receipt("actor-2", receipt) is None
    assert registry.issue("actor-1", request, result) is None
    assert registry.issue("actor-2", request, result) is not None
    assert registry.issue("actor-3", request, result) is not None
    assert registry.issue("actor-4", request, result) is None
    smaller = context(receipt_max_entries=2)
    assert smaller.issue("actor-1", request, result) is not None
    assert smaller.issue("actor-2", request, result) is not None
    assert smaller.issue("actor-3", request, result) is None
    now = 9.99
    assert registry.receipt("actor-1", receipt) is not None
    now = 10.0
    assert registry.receipt("actor-1", receipt) is None
    assert registry.issue("actor-1", request, result) is not None
    size = len(result.model_dump_json().encode("utf-8")) + len(
        request.model_dump_json().encode("utf-8")
    )
    assert context(receipt_max_bytes=size - 1).issue("actor-1", request, result) is None
    assert context(receipt_max_bytes=size).issue("actor-1", request, result) is not None


@given(key=st.text(), first=st.integers(), second=st.integers())
@example(key="retrieval_receipt", first=1, second=2)
def test_canonical_duplicate_json_members_are_refused(key: str, first: int, second: int) -> None:
    encoded = json.dumps(key)
    assert json.loads(f"{{{encoded}:{first}}}", object_pairs_hook=unique_json_object) == {
        key: first
    }
    with pytest.raises(ValueError, match="duplicate JSON member"):
        json.loads(
            f"{{{encoded}:{first},{encoded}:{second}}}", object_pairs_hook=unique_json_object
        )


@pytest.mark.asyncio
@pytest.mark.parametrize("multi_user", [False, True])
async def test_composed_curator_retrieves_and_freezes_server_owned_grants(
    project_root: Path, project_tmp: Path, monkeypatch: pytest.MonkeyPatch, multi_user: bool
) -> None:
    actor = "curator-1"
    payload = managed_knowledge_dev_payload(project_root)
    payload["knowledge"]["embedding"]["dimensions"] = 3
    api = payload["knowledge"]["api"]
    api.update(
        curator_context=_manifest(
            project_tmp,
            [_grant(actor), _grant("curator-2")] if multi_user else [_grant(actor)],
            receipt_max_bytes=1_048_576,
        ),
        development_actor_id=None if multi_user else actor,
        trusted_gateway_required=multi_user,
    )
    authorizer = FixedAuthorizer(GatewayPrincipal(actor)) if multi_user else None
    clock = [NOW]
    embeddings = _ProductionEmbedding()
    owned: list[ConcreteKnowledgeProductionService] = []
    reader_factory: Callable[[], ModelTextReader] = labelled_store_reader

    def production(**kwargs: Any) -> ConcreteKnowledgeProductionService:
        kwargs.update(
            transfer_reader_policy=reader_factory().store_policy(allow_cloud=False),
            transfer_reader_factory=reader_factory,
        )
        service = ConcreteKnowledgeProductionService(**kwargs, now=lambda: clock[0])
        owned.append(service)
        return service

    monkeypatch.setattr(
        knowledge_server, "compose_production_embedding_runtime", lambda *a, **kw: embeddings
    )
    monkeypatch.setattr(knowledge_server, "ConcreteKnowledgeProductionService", production)

    def compose() -> knowledge_server.CuratorServiceComposition:
        return knowledge_server.compose_curator_service(
            resolve_runtime_settings(RuntimeSettings.model_validate(payload), project_tmp),
            authorizer=authorizer,
            managed_embedding_backend_factory=lambda *a, **kw: pytest.fail("unexpected model load"),
        )

    composition = compose()
    service = owned[-1]
    _write(composition.store, _corpus())
    headers = {"Idempotency-Key": "ui-freeze"}
    selectors = _selectors()
    legacy_claims = []
    try:
        await service.start_index_build(actor_id=actor, idempotency_key="seed-index")
        ready = await _wait_until_ready(service)
        assert ready.build_id is not None
        await service.activate_index(
            build_id=ready.build_id, actor_id=actor, expected_etag=ready.etag
        )
        async with AsyncClient(
            transport=ASGITransport(app=composition.app), base_url="http://fixture"
        ) as client:
            before = embeddings.input_kinds.count("query")
            for forged in (
                {"ledger": _ledger().model_dump(mode="json")},
                {"applicabilityContext": _context().model_dump(mode="json")},
                {"applicability_context": None},
                {"actor_id": actor},
                {"requirement_id": selectors["requirementId"]},
            ):
                refusal = await client.post("/knowledge-v1/retrieval", json=selectors | forged)
                assert refusal.status_code == 422, tuple(forged)
                assert refusal.json()["error"]["code"] == "invalid_request"
            duplicate = json.dumps(selectors)[:-1] + ', "query": "duplicate"}'
            assert (
                await client.post("/knowledge-v1/retrieval", content=duplicate)
            ).status_code == 422
            for refusal_body, code in (
                (selectors | {"query": "other"}, "requirement_binding_invalid"),
                (selectors | {"domain": "other"}, "requirement_domain_mismatch"),
                (selectors | {"requirementId": "absent"}, "trusted_retrieval_context_required"),
            ):
                refusal = await client.post("/knowledge-v1/retrieval", json=refusal_body)
                assert refusal.status_code == 422 and refusal.json()["error"]["code"] == code
            assert embeddings.input_kinds.count("query") == before

            response = await client.post("/knowledge-v1/retrieval", json=selectors)
            assert response.status_code == 200, response.text
            retrieved = response.json()
            assert set(retrieved) == {
                "snapshot_id",
                "requirement_id",
                "query_text",
                "candidates",
                "retrieval_receipt",
            }
            candidate = retrieved["candidates"][0]
            assert candidate["binding"]["decision"] == "accepted"
            freeze = {
                "mapping_version": "curator-mapping-v2",
                "retrieval_receipt": retrieved["retrieval_receipt"],
                "selected_record_ids": [candidate["record_id"]],
            }
            for field in (
                "retrieval_result",
                "retrieval_request",
                "applicabilityContext",
                "ledger",
                "actor_id",
            ):
                refusal = await client.post(
                    "/knowledge-v1/bundles", json=freeze | {field: None}, headers=headers
                )
                assert (
                    refusal.status_code == 422
                    and refusal.json()["error"]["code"] == "invalid_request"
                )
            guessed = freeze | {"retrieval_receipt": "0" * 32}
            refusal = await client.post("/knowledge-v1/bundles", json=guessed, headers=headers)
            assert (
                refusal.status_code == 409
                and refusal.json()["error"]["code"] == "retrieval_receipt_unavailable"
            )
            assert embeddings.input_kinds.count("query") == before + 1

            async def freeze_once() -> Any:
                return await client.post("/knowledge-v1/bundles", json=freeze, headers=headers)

            first, replay = await asyncio.gather(freeze_once(), freeze_once())
            assert first.status_code == replay.status_code == 200, first.text
            assert first.content == replay.content
            assert embeddings.input_kinds.count("query") == before + 2
            bundle = FrozenReferenceBundle.model_validate(first.json())
            assert bundle.bundle_sha256 == bundle.canonical_sha256
            ledger = _ledger()
            assert bundle.ledger_id == ledger.ledger_id
            assert bundle.ledger_sha256 == bundle_digest(ledger.model_dump(mode="python"))
            assert bundle.verifier_projection and not bundle.cloud_verifier_projection
            path = f"/knowledge-v1/bundles/{bundle.bundle_id}"
            read = await client.get(path)
            assert read.status_code == 200 and read.json() == first.json()
            assert len(list(service._paths.bundle_operations.glob("curator-*.json"))) == 1
            changed = freeze | {"selected_record_ids": ["other"]}
            replay_changed = await client.post(
                "/knowledge-v1/bundles", json=changed, headers=headers
            )
            assert replay_changed.status_code == 409
            if authorizer is not None:
                authorizer.principal = GatewayPrincipal("curator-2")
                assert (await client.get(path)).status_code == 404
                assert (await freeze_once()).status_code == 409
                other = await client.post("/knowledge-v1/retrieval", json=selectors)
                assert other.status_code == 200, other.text
                assert other.json()["retrieval_receipt"] != retrieved["retrieval_receipt"]
                authorizer.principal = GatewayPrincipal(actor)
            else:
                clock[0] += timedelta(minutes=1)
                interrupted: list[Path] = []
                write_json = service._write_json

                def fail_owner_write(path: Path, body: object) -> tuple[int, str]:
                    if path.name.endswith(".owner.json"):
                        interrupted.append(path)
                        raise KnowledgeApiError(503, "knowledge_store_failed", "Injected failure.")
                    return write_json(path, body)

                attempt = {"Idempotency-Key": "interrupted-owner-write"}
                with monkeypatch.context() as failure:
                    failure.setattr(service, "_write_json", fail_owner_write)
                    failed = await client.post(
                        "/knowledge-v1/bundles", json=freeze, headers=attempt
                    )
                assert failed.status_code == 503 and len(interrupted) == 1
                interrupted_id = interrupted[0].name.split(".")[0]
                interrupted_path = f"/knowledge-v1/bundles/{interrupted_id}"
                assert (await client.get(interrupted_path)).status_code == 404
                resumed = await client.post("/knowledge-v1/bundles", json=freeze, headers=attempt)
                assert resumed.status_code == 200
                assert resumed.json()["bundle_id"] == interrupted_id
                assert (await client.get(interrupted_path)).content == resumed.content

                clock[0] += timedelta(minutes=1)
                ledger = _ledger()
                trusted = RetrievalRequest.model_validate(
                    selectors | {"ledger": ledger, "applicabilityContext": _context()}
                )
                result = await service.retrieve(trusted)
                legacy = await service.freeze_bundle(
                    BundleFreezeRequest(
                        mapping_version="curator-mapping-v1",
                        retrieval_result=result,
                        selected_record_ids=(candidate["record_id"],),
                        retrieval_request=trusted,
                        ledger=ledger,
                    ),
                    actor_id=actor,
                    idempotency_key="verified-legacy-operation",
                )
                assert legacy.bundle_id != bundle.bundle_id
                assert (
                    await client.get(f"/knowledge-v1/bundles/{legacy.bundle_id}")
                ).status_code == 404
                legacy_claims.append(
                    {
                        "actor_id": actor,
                        "bundle_id": legacy.bundle_id,
                        "bundle_sha256": legacy.bundle_sha256,
                        "operation_key": "verified-legacy-operation",
                    }
                )
            clock[0] += timedelta(hours=1)
            assert (await freeze_once()).status_code == 409
            clock[0] = NOW
    finally:
        await service.close()

    if legacy_claims:
        api["curator_context"] = _manifest(
            project_tmp, [_grant(actor)], legacy_bundles=legacy_claims
        )
    restarted = compose()
    try:
        async with AsyncClient(
            transport=ASGITransport(app=restarted.app), base_url="http://fixture"
        ) as client:
            assert (await client.get(path)).json() == first.json()
            assert (
                await client.post("/knowledge-v1/bundles", json=freeze, headers=headers)
            ).status_code == 409
            if legacy_claims:
                claim = legacy_claims[0]
                response = await client.get(f"/knowledge-v1/bundles/{claim['bundle_id']}")
                assert response.status_code == 200
                assert response.json()["bundle_sha256"] == claim["bundle_sha256"]
    finally:
        await owned[-1].close()
