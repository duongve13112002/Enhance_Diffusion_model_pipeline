"""GEN-RETRIEVAL principal isolation: production service, API identity and composition.

A bundle is owned by the principal that froze it. A correction credential can never read
a generation bundle and the reverse (R-225, R-227), at the service, at the HTTP layer
behind the real identity middleware, and in the composed listener. Production services,
stores and keys here are test-owned doubles or files under the per-test project-local
temporary directory; no real ``.secrets`` file, model or network is used.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from image_correction.config import KNOWLEDGE_SERVICE_PRINCIPAL_IDS, RuntimeSettings
from image_correction.knowledge_auto_bundles import (
    GENERATION_PRINCIPAL_ID,
    SERVICE_PRINCIPAL_ID,
    AutoReferenceBundle,
)
from image_correction.knowledge_runtime import KnowledgeRuntimeConfigurationError
from image_correction.knowledge_service_identity import (
    AUTO_BUNDLE_ROUTE_PREFIX,
    KnowledgeServiceIdentityMiddleware,
)
from tests.unit.test_knowledge_auto_bundle_service import (
    ALL_SCOPES,
    CURATOR_HEADERS,
    CURATOR_KEY,
    SERVICE_HEADERS,
    SERVICE_KEY,
    UNUSED_BUNDLE_ID,
    _async_client,
    _auto_app,
    _compose,
    _composition_payload,
    _expect_error,
    _marked,
    _owned_root,
    _ProductionDouble,
    _RecordingAutoService,
    _request,
    _request_body,
    _service,
    _write_key,
    test_owned_windows_acl,  # noqa: F401  (autouse fixture shared with the service tests)
)

GENERATION_KEY = "test-owned-dummy-generation-key-" + "e" * 16
GENERATION_HEADERS = {"Authorization": f"Bearer {GENERATION_KEY}"}
GENERATION_KEY_FILE = ".secrets/knowledge-generation.key"
BLOB_PATH = f"{AUTO_BUNDLE_ROUTE_PREFIX}/{UNUSED_BUNDLE_ID}/blobs/{'2' * 64}"


def test_the_service_ids_are_the_config_allowlist() -> None:
    assert (SERVICE_PRINCIPAL_ID, GENERATION_PRINCIPAL_ID) == KNOWLEDGE_SERVICE_PRINCIPAL_IDS
    assert SERVICE_PRINCIPAL_ID != GENERATION_PRINCIPAL_ID


# Production service: ownership is the frozen principal (ATK-RET-ID-01..03).


async def test_one_request_frozen_by_two_principals_yields_two_owned_bundles(
    project_root: Path, project_tmp: Path
) -> None:
    async with _service(project_root, project_tmp) as env:
        service = env.service
        correction = await service.freeze_auto_bundle(_request(), principal_id=SERVICE_PRINCIPAL_ID)
        generation = await service.freeze_auto_bundle(
            _request(), principal_id=GENERATION_PRINCIPAL_ID
        )
        assert correction.owner_principal == SERVICE_PRINCIPAL_ID
        assert generation.owner_principal == GENERATION_PRINCIPAL_ID
        # The principal is bound into the request hash, so the bundles never collide.
        assert correction.request_sha256 != generation.request_sha256
        assert correction.bundle_id != generation.bundle_id
        # Each principal replays its own bundle; the replay is byte-identical.
        assert (
            await service.freeze_auto_bundle(_request(), principal_id=GENERATION_PRINCIPAL_ID)
            == generation
        )
        assert (
            await service.get_auto_bundle(
                generation.bundle_id, principal_id=GENERATION_PRINCIPAL_ID
            )
            == generation
        )


async def test_a_bundle_is_invisible_to_the_other_principal_in_both_directions(
    project_root: Path, project_tmp: Path
) -> None:
    async with _service(project_root, project_tmp) as env:
        service = env.service
        correction = await service.freeze_auto_bundle(_request(), principal_id=SERVICE_PRINCIPAL_ID)
        generation = await service.freeze_auto_bundle(
            _request(), principal_id=GENERATION_PRINCIPAL_ID
        )
        assert (
            await service.get_auto_bundle(generation.bundle_id, principal_id=SERVICE_PRINCIPAL_ID)
            is None
        )
        assert (
            await service.get_auto_bundle(
                correction.bundle_id, principal_id=GENERATION_PRINCIPAL_ID
            )
            is None
        )
        for bundle, reader in (
            (generation, SERVICE_PRINCIPAL_ID),
            (correction, GENERATION_PRINCIPAL_ID),
        ):
            await _expect_error(
                service.read_auto_bundle_blob(bundle.bundle_id, env.digest, principal_id=reader),
                404,
                "bundle_not_found",
            )
        # The owner still reads its own member blob.
        data, blob = await service.read_auto_bundle_blob(
            generation.bundle_id, env.digest, principal_id=GENERATION_PRINCIPAL_ID
        )
        assert blob.blob_id == env.digest and data


@pytest.mark.parametrize(
    "spelling",
    [
        "Generation_Retrieval",
        "generation_retrieval ",
        " generation_retrieval",
        "generation-retrieval",
        "generation_retrieval​",
        "generation_retrieval/",
        "correction_retrieval.generation_retrieval",
    ],
)
async def test_a_lookalike_principal_spelling_owns_nothing(
    project_root: Path, project_tmp: Path, spelling: str
) -> None:
    # Ownership is exact string equality, never a normalized or prefix comparison.
    async with _service(project_root, project_tmp) as env:
        generation = await env.service.freeze_auto_bundle(
            _request(), principal_id=GENERATION_PRINCIPAL_ID
        )
        assert (
            await env.service.get_auto_bundle(generation.bundle_id, principal_id=spelling) is None
        )
        await _expect_error(
            env.service.read_auto_bundle_blob(
                generation.bundle_id, env.digest, principal_id=spelling
            ),
            404,
            "bundle_not_found",
        )


# API identity: the allowlist names exactly the two protocol principals.


@pytest.mark.parametrize("principal", [SERVICE_PRINCIPAL_ID, GENERATION_PRINCIPAL_ID])
def test_each_protocol_principal_reaches_the_auto_routes_as_itself(
    project_tmp: Path, principal: str
) -> None:
    from tests.unit import test_knowledge_api as api_fixture

    auto = _RecordingAutoService()
    plain, _ = _auto_app(auto, store=api_fixture._store(project_tmp, project_tmp))
    with TestClient(_marked(plain, principal=principal), raise_server_exceptions=False) as client:
        assert client.post(AUTO_BUNDLE_ROUTE_PREFIX, json=_request_body()).status_code == 200
        assert client.get(f"{AUTO_BUNDLE_ROUTE_PREFIX}/{UNUSED_BUNDLE_ID}").status_code == 200
        assert client.get(BLOB_PATH).status_code == 200
    assert auto.calls == [("freeze", principal), ("get", principal), ("blob", principal)]


@pytest.mark.parametrize(
    "principal",
    ["Generation_Retrieval", "generation_retrieval ", "generation", "curator", "", "retrieval"],
)
def test_an_unlisted_principal_is_refused_on_every_auto_route(
    project_tmp: Path, principal: str
) -> None:
    from tests.unit import test_knowledge_api as api_fixture

    auto = _RecordingAutoService()
    plain, _ = _auto_app(auto, store=api_fixture._store(project_tmp, project_tmp))
    with TestClient(_marked(plain, principal=principal), raise_server_exceptions=False) as client:
        for response in (
            client.post(AUTO_BUNDLE_ROUTE_PREFIX, json=_request_body()),
            client.get(f"{AUTO_BUNDLE_ROUTE_PREFIX}/{UNUSED_BUNDLE_ID}"),
            client.get(BLOB_PATH),
        ):
            assert response.status_code == 403
            assert response.json()["error"]["code"] == "service_identity_required"
    assert auto.calls == []


# Both credentials behind the real identity middleware, one layer per principal.


def _two_principal_app(
    plain: Any, *, generation_scopes: tuple[str, ...] = ALL_SCOPES
) -> KnowledgeServiceIdentityMiddleware:
    generation = KnowledgeServiceIdentityMiddleware(
        service_app=plain,
        curator_app=plain,
        expected_authorization=f"Bearer {GENERATION_KEY}".encode("ascii"),
        principal_id=GENERATION_PRINCIPAL_ID,
        scopes=generation_scopes,
    )
    return KnowledgeServiceIdentityMiddleware(
        service_app=plain,
        curator_app=generation,
        expected_authorization=f"Bearer {SERVICE_KEY}".encode("ascii"),
        principal_id=SERVICE_PRINCIPAL_ID,
        scopes=ALL_SCOPES,
    )


async def test_a_correction_credential_never_reads_a_generation_bundle_and_back(
    project_root: Path, project_tmp: Path
) -> None:
    async with _service(project_root, project_tmp) as env:
        plain, _ = _auto_app(env.service, store=env.store)
        async with _async_client(_two_principal_app(plain)) as client:
            made = {}
            for name, headers in (
                ("generation", GENERATION_HEADERS),
                ("correction", SERVICE_HEADERS),
            ):
                created = await client.post(
                    AUTO_BUNDLE_ROUTE_PREFIX, json=_request_body(), headers=headers
                )
                assert created.status_code == 200, created.text
                made[name] = AutoReferenceBundle.model_validate(created.json())
            assert made["generation"].owner_principal == GENERATION_PRINCIPAL_ID
            assert made["correction"].owner_principal == SERVICE_PRINCIPAL_ID
            assert made["generation"].bundle_id != made["correction"].bundle_id
            for owner, reader_headers, foreign in (
                ("generation", SERVICE_HEADERS, "correction"),
                ("correction", GENERATION_HEADERS, "generation"),
            ):
                own = made[owner].bundle_id
                other = made[foreign].bundle_id
                # The reader sees its own bundle and nothing of the other principal's.
                assert (
                    await client.get(f"{AUTO_BUNDLE_ROUTE_PREFIX}/{other}", headers=reader_headers)
                ).status_code == 200
                for path in (
                    f"{AUTO_BUNDLE_ROUTE_PREFIX}/{own}",
                    f"{AUTO_BUNDLE_ROUTE_PREFIX}/{own}/blobs/{env.digest}",
                ):
                    refused = await client.get(path, headers=reader_headers)
                    assert refused.status_code == 404, (owner, path, refused.text)
                    assert refused.json()["error"]["code"] == "bundle_not_found"
                    assert refused.content != env.digest.encode()


async def test_an_unknown_or_missing_key_reaches_no_auto_route(
    project_root: Path, project_tmp: Path
) -> None:
    async with _service(project_root, project_tmp) as env:
        plain, _ = _auto_app(env.service, store=env.store)
        async with _async_client(_two_principal_app(plain)) as client:
            for headers in (
                {},
                {"Authorization": "Bearer " + "x" * 45},
                {"Authorization": GENERATION_KEY},
                {"Authorization": f"Bearer {GENERATION_KEY.upper()}"},
                {"Authorization": f"Bearer {GENERATION_KEY} "},
            ):
                refused = await client.post(
                    AUTO_BUNDLE_ROUTE_PREFIX, json=_request_body(), headers=headers
                )
                assert refused.status_code == 403, (headers, refused.text)
                assert refused.json()["error"]["code"] == "service_identity_required"


async def test_the_generation_key_cannot_use_a_curator_route(
    project_root: Path, project_tmp: Path
) -> None:
    async with _service(project_root, project_tmp) as env:
        plain, _ = _auto_app(env.service, store=env.store)
        async with _async_client(_two_principal_app(plain)) as client:
            for headers in (GENERATION_HEADERS, SERVICE_HEADERS):
                refused = await client.get("/knowledge-v1/records", headers=headers)
                assert refused.status_code == 403
                assert refused.json()["error"]["code"] == "service_identity_forbidden"


async def test_the_generation_scopes_are_configured_independently_of_correction(
    project_root: Path, project_tmp: Path
) -> None:
    async with _service(project_root, project_tmp) as env:
        plain, _ = _auto_app(env.service, store=env.store)
        app = _two_principal_app(plain, generation_scopes=("auto_bundles:read",))
        async with _async_client(app) as client:
            refused = await client.post(
                AUTO_BUNDLE_ROUTE_PREFIX, json=_request_body(), headers=GENERATION_HEADERS
            )
            assert refused.status_code == 403
            assert refused.json()["error"]["code"] == "service_identity_forbidden"
            # The correction principal keeps its own, wider scope set.
            created = await client.post(
                AUTO_BUNDLE_ROUTE_PREFIX, json=_request_body(), headers=SERVICE_HEADERS
            )
            assert created.status_code == 200


# Composition: one listener, one key per principal.


def _two_key_payload(
    project_root: Path,
    root: Path,
    *,
    generation_key: str | None = GENERATION_KEY,
    generation_principal: bool = True,
) -> dict[str, Any]:
    payload = _composition_payload(project_root, root)
    principals = payload["knowledge"]["auto_bundle"]["principals"]
    if generation_principal:
        principals["generation_retrieval"] = {
            "api_key_file": GENERATION_KEY_FILE,
            "scopes": list(ALL_SCOPES),
        }
        if generation_key is not None:
            _write_key(root, "knowledge-generation.key", generation_key)
    return payload


def test_the_composed_listener_routes_each_key_to_its_own_principal(
    project_root: Path, project_tmp: Path
) -> None:
    root = _owned_root(project_tmp)
    auto = _RecordingAutoService()
    composition = _compose(
        _two_key_payload(project_root, root),
        root,
        production_service=_ProductionDouble(),
        auto_bundle_service=auto,
    )
    with TestClient(composition.app, raise_server_exceptions=False) as client:
        for headers in (GENERATION_HEADERS, SERVICE_HEADERS):
            assert (
                client.post(
                    AUTO_BUNDLE_ROUTE_PREFIX, json=_request_body(), headers=headers
                ).status_code
                == 200
            )
            assert client.get(BLOB_PATH, headers=headers).status_code == 200
        # Neither service key reaches a curator route; the curator key reaches no auto route.
        for headers in (GENERATION_HEADERS, SERVICE_HEADERS):
            refused = client.get("/knowledge-v1/records", headers=headers)
            assert refused.status_code == 403
            assert refused.json()["error"]["code"] == "service_identity_forbidden"
        assert client.get("/knowledge-v1/records", headers=CURATOR_HEADERS).status_code == 200
        curator = client.post(
            AUTO_BUNDLE_ROUTE_PREFIX, json=_request_body(), headers=CURATOR_HEADERS
        )
        assert curator.status_code == 403
        assert curator.json()["error"]["code"] == "service_identity_required"
    assert auto.calls == [
        ("freeze", GENERATION_PRINCIPAL_ID),
        ("blob", GENERATION_PRINCIPAL_ID),
        ("freeze", SERVICE_PRINCIPAL_ID),
        ("blob", SERVICE_PRINCIPAL_ID),
    ]


def test_a_generation_key_is_unrouted_when_the_profile_declares_no_generation_principal(
    project_root: Path, project_tmp: Path
) -> None:
    root = _owned_root(project_tmp)
    _write_key(root, "knowledge-generation.key", GENERATION_KEY)
    auto = _RecordingAutoService()
    composition = _compose(
        _two_key_payload(project_root, root, generation_principal=False),
        root,
        production_service=_ProductionDouble(),
        auto_bundle_service=auto,
    )
    with TestClient(composition.app, raise_server_exceptions=False) as client:
        refused = client.post(
            AUTO_BUNDLE_ROUTE_PREFIX, json=_request_body(), headers=GENERATION_HEADERS
        )
        assert refused.status_code == 401
        assert (
            client.post(
                AUTO_BUNDLE_ROUTE_PREFIX, json=_request_body(), headers=SERVICE_HEADERS
            ).status_code
            == 200
        )
    assert auto.calls == [("freeze", SERVICE_PRINCIPAL_ID)]


@pytest.mark.parametrize(
    ("generation_key", "curator_key", "message"),
    [
        (SERVICE_KEY, CURATOR_KEY, "must not share one key"),
        (CURATOR_KEY, CURATOR_KEY, "must differ from the curator key"),
    ],
)
def test_composition_refuses_a_generation_key_equal_to_another_principal(
    project_root: Path,
    project_tmp: Path,
    generation_key: str,
    curator_key: str,
    message: str,
) -> None:
    # Equal by value in a different file: refused by value, not only by file name.
    root = _owned_root(project_tmp)
    payload = _two_key_payload(project_root, root, generation_key=generation_key)
    assert curator_key == CURATOR_KEY
    with pytest.raises(KnowledgeRuntimeConfigurationError, match=message):
        _compose(payload, root, production_service=_ProductionDouble())


def test_composition_refuses_a_missing_generation_key_file(
    project_root: Path, project_tmp: Path
) -> None:
    root = _owned_root(project_tmp)
    payload = _two_key_payload(project_root, root, generation_key=None)
    with pytest.raises(KnowledgeRuntimeConfigurationError, match="key is unavailable"):
        _compose(payload, root, production_service=_ProductionDouble())


def test_the_profile_refuses_one_key_file_for_both_principals(
    project_root: Path, project_tmp: Path
) -> None:
    root = _owned_root(project_tmp)
    payload = _two_key_payload(project_root, root)
    payload["knowledge"]["auto_bundle"]["principals"]["generation_retrieval"]["api_key_file"] = (
        payload["knowledge"]["auto_bundle"]["principals"]["correction_retrieval"]["api_key_file"]
    )
    with pytest.raises(ValueError, match="cannot share one key file"):
        RuntimeSettings.model_validate(payload)
