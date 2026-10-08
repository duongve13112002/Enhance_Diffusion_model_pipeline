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


@pytest.mark.parametrize("policy,workers", [(False, 2), (True, 1), (True, 2)])
def test_internal_embedding_settings_and_constructor(project_tmp, policy, workers):
    devices = tuple(f"cpu:{index}" for index in range(workers))
    if policy and workers > 1:
        with pytest.raises(ValueError, match="unsupported_precision_topology"):
            settings(project_tmp, allow_tf32=policy, worker_count=workers, device_ids=devices)
        invalid = settings(project_tmp).model_copy(
            update={"allow_tf32": True, "worker_count": 2, "device_ids": devices}
        )
        with pytest.raises(ValueError, match="unsupported_precision_topology"):
            ManagedEmbeddingService(invalid, lambda *args: pytest.fail("backend built"))
    else:
        config = settings(project_tmp, allow_tf32=policy, worker_count=workers, device_ids=devices)
        ManagedEmbeddingService(config, lambda *args: pytest.fail("backend built"))


@pytest.mark.parametrize("policy,workers", [(False, 2), (True, 1), (True, 2)])
@pytest.mark.parametrize("profile", ["dev.yaml", "services/embedding-gemma2.example.yaml"])
def test_profile_embedding_precision_topology(profile, policy, workers):
    config = load_runtime_settings(ROOT / "configs" / profile, ROOT)
    raw = config.settings.knowledge.embedding.model_dump(mode="python")
    raw.update(
        allow_tf32=policy,
        worker_count=workers,
        device_ids=tuple(f"CUDA{index}" for index in range(workers)),
    )
    if policy and workers > 1:
        with pytest.raises(ValueError, match="unsupported_precision_topology"):
            KnowledgeEmbeddingSettings.model_validate(raw)
    else:
        assert KnowledgeEmbeddingSettings.model_validate(raw).allow_tf32 is policy


@pytest.mark.parametrize("host", ["embedding_server", "knowledge_server"])
def test_owned_startup_refuses_bypassed_embedding_topology(monkeypatch, host):
    import importlib

    module = importlib.import_module("image_correction." + host)
    resolved = load_runtime_settings(ROOT / "configs/dev.yaml", ROOT)
    runtime = SimpleNamespace(
        managed_embedding=SimpleNamespace(allow_tf32=True, worker_count=2),
        api=SimpleNamespace(enable_index=True, enable_retrieval=True, enable_bundles=True),
    )
    monkeypatch.setattr(module, "assemble_knowledge_runtime_settings", lambda _: runtime)
    monkeypatch.setattr(
        r, "initialize_owned_torch_precision", lambda *args, **kw: pytest.fail("baseline written")
    )
    compose = (
        "compose_managed_embedding_service"
        if host == "embedding_server"
        else "compose_curator_service"
    )
    monkeypatch.setattr(module, compose, lambda *args, **kw: pytest.fail("models composed"))
    serve = (
        module.serve_managed_embedding_service
        if host == "embedding_server"
        else module.serve_curator_service
    )
    with pytest.raises(r.UnsupportedPrecisionTopologyError) as error:
        serve(resolved)
    assert error.value.code == "unsupported_precision_topology"
