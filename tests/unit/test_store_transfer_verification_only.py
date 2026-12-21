"""Decision 925 receipts and lifecycle, using labelled synthetic data."""

from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace

import pytest
import yaml
from fastapi.testclient import TestClient
from hypothesis import given
from hypothesis import strategies as st

import image_correction.knowledge_server as knowledge_server
import image_correction.requirement_runtime as requirement_runtime
from image_correction.config import RuntimeSettings, resolve_runtime_settings
from image_correction.knowledge_auto_bundles import certified_transfer_entry
from image_correction.model_text_contract import StoreTransferSetupError
from image_correction.requirement_runtime import (
    configured_store_transfer_policy,
    configured_store_transfer_reader,
)
from tests.support.store_transfer import fixture_store_policy
from tests.unit.auto_reference_doubles import Ref, build_bundle, plan_double
from tests.unit.test_auto_references import (
    ATTRIBUTE,
    ENTITIES,
    _allocate,
    _covered,
    _evidence,
    _material,
    _outcomes,
)
from tests.unit.test_knowledge_index import _ProductionEmbedding
from tests.unit.test_store_transfer_reader_off import _generation

ROOT = Path(__file__).resolve().parents[2]


def verification_only_payload() -> dict:
    document = yaml.safe_load(
        (ROOT / "configs/services/knowledge.example.yaml").read_text(encoding="utf-8")
    )
    overlay = yaml.safe_load(
        (ROOT / "configs/overlays/vast-knowledge-service.yaml").read_text(encoding="utf-8")
    )
    document["policy"] = overlay["policy"]
    index = document["knowledge"]["index"]
    index["transfer_reader"] = overlay["knowledge"]["index"]["transfer_reader"]
    index["verification_reader_model_id"] = fixture_store_policy().reader_model_id
    document["knowledge"]["embedding"].update(overlay["knowledge"]["embedding"])
    # TestClient authenticates via the explicitly configured loopback development actor.
    document["knowledge"]["api"].update(overlay["knowledge"]["api"])
    return document


def test_reader_identity_omission_preserves_the_off_profile_serialization():
    document = verification_only_payload()
    index = document["knowledge"]["index"]
    index["transfer_reader"]["mode"] = "off"
    del index["verification_reader_model_id"]
    dumped = RuntimeSettings.model_validate(document).model_dump(mode="python")
    assert "verification_reader_model_id" not in dumped["knowledge"]["index"]
    assert RuntimeSettings.model_validate(dumped).knowledge.index.transfer_reader.mode == "off"


@pytest.mark.parametrize(
    ("path", "value", "match"),
    [
        (("knowledge", "index", "verification_reader_model_id"), None, "required"),
        (("knowledge", "index", "verification_reader_model_id"), "", "pattern"),
        (("knowledge", "index", "verification_reader_model_id"), " model", "pattern"),
        (("knowledge", "index", "verification_reader_model_id"), 123, "valid string"),
        (("knowledge", "index", "transfer_reader", "mode"), "off", "local judge"),
        (("knowledge", "index", "transfer_reader", "provider_id"), "claude", "local judge"),
        (("policy", "allow_cloud"), True, "allow_cloud=false"),
        (("knowledge", "enabled"), False, "enabled"),
        (("knowledge", "index", "transfer_reader", "role"), "arbitrary", "VLM stages"),
        (("knowledge", "index", "transfer_reader", "timeout_seconds"), 0.0, "greater than 0"),
        (("knowledge", "index", "transfer_reader", "max_calls"), 0, "greater than or equal"),
        (("knowledge", "index", "transfer_reader", "max_envelope_bytes"), 0, "greater than 0"),
        (("knowledge", "index", "transfer_reader", "require_different_model"), "true", "boolean"),
    ],
)
def test_invalid_verification_only_configuration_refuses(path, value, match):
    document = verification_only_payload()
    parent = document
    for name in path[:-1]:
        parent = parent[name]
    parent[path[-1]] = value
    with pytest.raises(ValueError, match=match):
        RuntimeSettings.model_validate(document)


def test_verification_identity_requires_explicit_policy_and_only_its_own_service():
    document = verification_only_payload()
    del document["policy"]
    with pytest.raises(ValueError, match="allow_cloud=false"):
        RuntimeSettings.model_validate(document)

    document = verification_only_payload()
    for feature in ("index", "retrieval", "bundles"):
        document["knowledge"]["api"][f"enable_{feature}"] = False
    with pytest.raises(ValueError, match="enabled standalone"):
        RuntimeSettings.model_validate(document)

    verified_index = verification_only_payload()["knowledge"]["index"]
    document = yaml.safe_load((ROOT / "configs/dev.yaml").read_text(encoding="utf-8"))
    document["knowledge"]["index"]["verification_reader_model_id"] = verified_index[
        "verification_reader_model_id"
    ]
    with pytest.raises(ValueError, match="standalone knowledge index"):
        RuntimeSettings.model_validate(document)


@given(
    change=st.sampled_from(
        (
            ("verification_reader_model_id", "another-reader"),
            ("role", "planner"),
            ("require_different_model", True),
            ("timeout_seconds", 31.0),
            ("max_calls", 2),
            ("max_envelope_bytes", 1_048_577),
        )
    )
)
def test_each_valid_reader_override_controls_the_exact_consumer_policy(change):
    document = verification_only_payload()
    index = document["knowledge"]["index"]
    field, value = change
    if field == "verification_reader_model_id":
        index[field] = value
        evidence_field = "reader_model_id"
    else:
        index["transfer_reader"][field] = value
        evidence_field = field
    resolved = resolve_runtime_settings(RuntimeSettings.model_validate(document), ROOT)
    expected = configured_store_transfer_policy(resolved, index=True)
    assert expected is not None
    assert getattr(expected, evidence_field) == value
    with pytest.raises(StoreTransferSetupError, match="re-stamp"):
        _generation(transfer_reader_policy=expected)


def test_matching_policy_certifies_real_fixture_receipts_through_both_consumers(project_tmp):
    resolved = resolve_runtime_settings(
        RuntimeSettings.model_validate(verification_only_payload()), project_tmp
    )
    policy = configured_store_transfer_policy(resolved, index=True)
    assert policy == fixture_store_policy()
    assert _generation(transfer_reader_policy=policy).references

    built = build_bundle([("req-hat", "hat", [Ref("hat")])])
    edits = [("edit-hat", ATTRIBUTE, ["req-hat"])]
    material = _material(_evidence(_covered(edits, ["req-hat"], built), built=built), built)
    result = _allocate(material, plan_double(ENTITIES, edits), transfer_reader_policy=policy)
    assert _outcomes(result) == {"hat": "sent"}
    assert result.bindings


@given(field=st.sampled_from(("record_id", "payload_sha256", "response_sha256", "missing")))
def test_verification_only_does_not_certify_changed_or_missing_receipts(field):
    resolved = resolve_runtime_settings(
        RuntimeSettings.model_validate(verification_only_payload()), ROOT
    )
    policy = configured_store_transfer_policy(resolved, index=True)
    bundle = build_bundle([("req-hat", "hat", [Ref("hat")])]).bundle
    entry = bundle.keywords[0].entries[0]
    proof = entry.transfer.proof
    assert proof is not None and certified_transfer_entry(
        entry, bundle.transfer_reader_policy, policy
    )
    if field == "missing":
        changed = None
    elif field == "response_sha256":
        batch = proof.batches[0].model_copy(update={field: "f" * 64})
        changed = proof.model_copy(update={"batches": (batch, *proof.batches[1:])})
    else:
        changed = proof.model_copy(
            update={field: "different-record" if field == "record_id" else "f" * 64}
        )
    tampered = entry.model_copy(
        update={
            "binding": entry.binding.model_copy(update={"store_transfer_proof": changed}),
            "transfer": entry.transfer.model_copy(update={"proof": changed}),
        }
    )
    assert certified_transfer_entry(tampered, bundle.transfer_reader_policy, policy) is None


def test_served_verification_only_profile_refuses_a_new_build_before_provider_setup(
    project_tmp, monkeypatch
):
    resolved = resolve_runtime_settings(
        RuntimeSettings.model_validate(verification_only_payload()), project_tmp
    )

    def unexpected_transport(*_args, **_kwargs):
        pytest.fail("verification-only admission opened a reader or provider credential")

    with monkeypatch.context() as scoped:
        scoped.setattr(requirement_runtime, "project_service_secret_loader", unexpected_transport)
        scoped.setattr(
            requirement_runtime, "managed_qwen_client_pool_from_settings", unexpected_transport
        )
        scoped.setattr(requirement_runtime, "qwen_client_from_settings", unexpected_transport)
        with pytest.raises(ValueError, match="store_transfer_reader_unavailable"):
            configured_store_transfer_reader(resolved)
        scoped.setattr(
            requirement_runtime, "configured_store_transfer_reader", unexpected_transport
        )
        embedding = _ProductionEmbedding()
        scoped.setattr(
            knowledge_server, "compose_production_embedding_runtime", lambda *a, **k: embedding
        )
        with TestClient(
            knowledge_server.compose_curator_service(resolved).app,
            client=("127.0.0.1", 12345),
        ) as client:
            before = client.get("/knowledge-v1/index/status")
            response = client.post(
                "/knowledge-v1/index/builds", headers={"Idempotency-Key": "reader-identity"}
            )
            after = client.get("/knowledge-v1/index/status")
        assert response.status_code == 409
        assert response.json()["error"]["code"] == "store_transfer_reader_unavailable"
        assert before.status_code == after.status_code == 200
        assert before.json() == after.json()
        assert embedding.inputs == [] and embedding.closed


def test_rebuild_cli_refuses_verification_only_before_looking_up_credentials(
    project_tmp, monkeypatch
):
    from scripts.r3_e2e import knowledge_index_rebuild as rebuild

    resolved = resolve_runtime_settings(
        RuntimeSettings.model_validate(verification_only_payload()), project_tmp
    )

    def unexpected_transport(*_args, **_kwargs):
        pytest.fail("verification-only rebuild continued to transport setup")

    args = SimpleNamespace(config="synthetic.yaml", project_root=project_tmp, dry_run=False)
    with monkeypatch.context() as scoped:
        scoped.setattr(rebuild, "load_service_settings", lambda *_args: resolved)
        scoped.setattr(rebuild, "_authorization", unexpected_transport)
        scoped.setattr(rebuild, "assemble_knowledge_runtime_settings", unexpected_transport)
        with pytest.raises(rebuild.RebuildError, match="store_transfer_reader_unavailable"):
            rebuild._profiles(args)

    # The same declaration may inspect status on the existing knowledge listener.
    args.dry_run = True
    status_resolved = replace(resolved, config_path=project_tmp / "configs" / "synthetic.yaml")
    monkeypatch.setattr(rebuild, "load_service_settings", lambda *_args: status_resolved)
    monkeypatch.setattr(rebuild, "_authorization", lambda *_args: "labelled dummy")
    listeners, _ = rebuild._profiles(args)
    assert [listener.name for listener in listeners] == ["knowledge-serve"]
