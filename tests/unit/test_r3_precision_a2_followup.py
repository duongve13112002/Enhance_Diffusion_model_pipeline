"""Bounded R1/R3/R4 regressions; no fixture supplies fresh-process cuDNN state."""

from __future__ import annotations

import sys
from types import SimpleNamespace

import pytest
from hypothesis import given
from hypothesis import strategies as st

from image_correction import resources as r
from image_correction.config import KnowledgeEmbeddingSettings, load_runtime_settings
from image_correction.managed_embeddings import ManagedEmbeddingService
from tests.support.embedding_service_profile import managed_knowledge_dev_payload
from tests.support.resource_profiles import embedding_resource_block
from tests.unit.test_managed_embeddings import settings
from tests.unit.test_r3_precision_a2_fix1 import ROOT, fresh


@pytest.mark.parametrize("policy", [False, True])
@pytest.mark.parametrize("entrypoint", ["sam3_parity", "flux2_reference_smoke"])
def test_missing_entrypoint_startup_from_pristine_torch(entrypoint, policy):
    if entrypoint == "flux2_reference_smoke" and sys.platform != "win32":
        pytest.skip("Reference qualification child is an existing Windows-only probe")
    assert fresh("precision_followup_probe.py", entrypoint, str(policy).lower())["ok"]


def test_restoration_failure_refuses_next_scope_and_startup():
    assert fresh("precision_followup_probe.py", "poisoned", "true")["ok"]


@given(policy=st.booleans(), workers=st.integers(min_value=1, max_value=64))
def test_embedding_precision_topology_closed_policy(policy, workers):
    if policy and workers > 1:
        with pytest.raises(ValueError, match="unsupported_precision_topology"):
            r.validate_inprocess_embedding_precision(policy, workers)
    else:
        r.validate_inprocess_embedding_precision(policy, workers)


def _gpus(workers):
    # The worker count is derived from ``resources`` (svcres B1, 73063dc0): one worker per GPU
    # slot, and the CPU form is one worker, so a multi-worker topology is a multi-GPU block.
    return tuple(range(workers)) if workers > 1 else ()


@pytest.mark.parametrize("policy,workers", [(False, 2), (True, 1), (True, 2)])
def test_internal_embedding_settings_and_constructor(project_tmp, policy, workers):
    gpus = _gpus(workers)
    if policy and workers > 1:
        with pytest.raises(ValueError, match="unsupported_precision_topology"):
            settings(project_tmp, allow_tf32=policy, gpus=gpus)
        invalid = settings(project_tmp).model_copy(
            update={"allow_tf32": True, "resources": settings(project_tmp, gpus=gpus).resources}
        )
        assert invalid.worker_count == workers
        with pytest.raises(ValueError, match="unsupported_precision_topology"):
            ManagedEmbeddingService(invalid, lambda *args: pytest.fail("backend built"))
    else:
        config = settings(project_tmp, allow_tf32=policy, gpus=gpus)
        assert config.worker_count == max(len(gpus), 1)
        ManagedEmbeddingService(config, lambda *args: pytest.fail("backend built"))


@pytest.mark.parametrize("policy,workers", [(False, 2), (True, 1), (True, 2)])
@pytest.mark.parametrize("profile", ["dev.yaml", "services/embedding-gemma2.example.yaml"])
def test_profile_embedding_precision_topology(profile, policy, workers):
    if profile == "dev.yaml":
        # Decision 426: dev binds the external loopback service; the managed engine under test
        # is the one dev carried before.
        raw = managed_knowledge_dev_payload(ROOT)["knowledge"]["embedding"]
    else:
        config = load_runtime_settings(ROOT / "configs" / profile, ROOT).settings
        assert config.embedding is not None
        raw = config.embedding.engine.model_dump(mode="python")
    raw.update(
        allow_tf32=policy,
        # The profiles' own lease is a host lease (no host service set), which admits time_shared.
        resources=embedding_resource_block(_gpus(workers) or (0,), share="time_shared"),
    )
    if policy and workers > 1:
        with pytest.raises(ValueError, match="unsupported_precision_topology"):
            KnowledgeEmbeddingSettings.model_validate(raw)
    else:
        assert KnowledgeEmbeddingSettings.model_validate(raw).allow_tf32 is policy


def test_owned_startup_refuses_bypassed_embedding_topology(monkeypatch):
    from image_correction import embedding_server as module

    resolved = load_runtime_settings(ROOT / "configs/services/embedding.example.yaml", ROOT)
    managed, api = module.assemble_embedding_service_settings(resolved)
    bypassed = SimpleNamespace(family=managed.family, allow_tf32=True, worker_count=2)
    monkeypatch.setattr(module, "assemble_embedding_service_settings", lambda _: (bypassed, api))
    monkeypatch.setattr(
        r, "initialize_owned_torch_precision", lambda *args, **kw: pytest.fail("baseline written")
    )
    monkeypatch.setattr(
        module,
        "_compose_managed_embedding_service",
        lambda *a, **kw: pytest.fail("models composed"),
    )
    with pytest.raises(r.UnsupportedPrecisionTopologyError) as error:
        module.serve_managed_embedding_service(resolved)
    assert error.value.code == "unsupported_precision_topology"


def test_knowledge_listener_owns_no_precision_policy_and_refuses_a_hosted_engine(monkeypatch):
    # Decision 364(3), svcres B1 (73063dc0): the curator never hosts an embedding model, so a
    # bypassed topology is refused before any torch baseline or composition.
    from image_correction import knowledge_server as module
    from image_correction.knowledge_runtime import KnowledgeRuntimeConfigurationError

    resolved = load_runtime_settings(ROOT / "configs/dev.yaml", ROOT)
    runtime = SimpleNamespace(
        managed_embedding=SimpleNamespace(allow_tf32=True, worker_count=2),
        api=SimpleNamespace(enable_index=True, enable_retrieval=True, enable_bundles=True),
    )
    monkeypatch.setattr(module, "assemble_knowledge_runtime_settings", lambda _: runtime)
    monkeypatch.setattr(
        r, "initialize_owned_torch_precision", lambda *args, **kw: pytest.fail("baseline written")
    )
    monkeypatch.setattr(
        module, "compose_curator_service", lambda *a, **kw: pytest.fail("models composed")
    )
    with pytest.raises(KnowledgeRuntimeConfigurationError, match="does not host a managed"):
        module.serve_curator_service(resolved)
