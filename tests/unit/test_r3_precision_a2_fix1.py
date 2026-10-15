"""Merged review classes; fresh entrypoints never receive test cuDNN selectors."""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest
from hypothesis import given
from hypothesis import strategies as st

from image_correction import resources as r
from image_correction.process_origin import child_origin_environment
from tests.support.module_view import ModuleView
from tests.support.precision import precision_backends

ROOT = Path(__file__).resolve().parents[2]


@pytest.fixture
def registry(monkeypatch):
    for name, value in {
        "_TF32_OWNER": None,
        "_TF32_STARTED": False,
        "_TF32_POISONED": False,
        "_TF32_BASELINE": None,
        "_TF32_ACTIVE": None,
        "_TF32_LEASES": set(),
        "_TF32_USERS": 0,
        "_TF32_POLICY": None,
        "_TF32_TORCH": None,
    }.items():
        monkeypatch.setattr(r, name, value)


def owned_double(policy):
    torch = SimpleNamespace(
        backends=precision_backends(policy), get_float32_matmul_precision=lambda: "highest"
    )
    r.initialize_owned_torch_precision((policy,), "cli", torch=torch)
    return torch


def fresh(script, *arguments):
    env = os.environ.copy()
    env["PYTHONPATH"] = (ROOT / "src").as_posix()
    # Dedicated child entry points (editor_worker) refuse a parent that names no package root.
    env.update(child_origin_environment())
    for name in ("TORCH_ALLOW_TF32_CUBLAS_OVERRIDE", "NVIDIA_TF32_OVERRIDE", "ANTHROPIC_BASE_URL"):
        env.pop(name, None)
    result = subprocess.run(
        [
            sys.executable,
            "-B",
            "-s",
            "-X",
            "faulthandler",
            str(ROOT / "tests/fixtures" / script),
            *arguments,
        ],
        cwd=ROOT,
        env=env,
        capture_output=True,
        timeout=60,
    )
    assert result.returncode == 0, result.stderr.decode(errors="replace")
    return json.loads(result.stdout.decode(errors="replace").splitlines()[-1])


@pytest.mark.parametrize("policy", [False, True])
@pytest.mark.parametrize("case", ["normal", "unowned", "second", "legacy", "unobservable_overlap"])
def test_fresh_owned_state_and_refusals(policy, case):
    assert fresh("precision_fix1_probe.py", case, str(policy).lower())["ok"]


@pytest.mark.parametrize("policy", [False, True])
@pytest.mark.parametrize(
    "entrypoint",
    [
        "embedding_server",
        "knowledge_server",
        "cli",
        "sam3_worker",
        "editor_worker",
        "embedding_live_smoke",
        "editor_smoke",
        "flux2_smoke",
        "editor_server",
        "editor_qualification",
        "flux2_qualification",
        "qwen21_qualification",
    ],
)
def test_real_entrypoint_owned_startup_without_test_baseline(policy, entrypoint):
    if (
        entrypoint in {"sam3_worker", "editor_worker", "editor_smoke", "flux2_smoke"}
        and Path(sys.prefix).resolve() != (ROOT / ".venv").resolve()
    ):
        pytest.skip(
            "Real owned child requires integrated source and canonical venv in the same root; "
            "no source/venv workaround"
        )
    assert fresh("precision_entrypoint_probe.py", entrypoint, str(policy).lower())["ok"]


@pytest.mark.parametrize("policy", [False, True])
@pytest.mark.parametrize(
    "function,needle,occurrence",
    [
        ("scope", "_TF32_BASELINE = baseline", "0"),
        ("scope", "_TF32_TORCH = torch", "0"),
        ("scope", "_TF32_LEASES.add(token)", "0"),
        ("scope", "unpublished = None", "1"),
        ("scope", "admitted = True", "0"),
        ("finish", "_restore_precision(torch, baseline)", "0"),
        ("finish", "_TF32_LEASES.discard(token)", "-1"),
        ("finish", "_TF32_USERS = len(_TF32_LEASES)", "-1"),
    ],
)
def test_single_interrupt_restores_and_unregisters(policy, function, needle, occurrence):
    assert fresh(
        "precision_fix1_probe.py", "interrupt", str(policy).lower(), function, needle, occurrence
    )["ok"]


@pytest.mark.parametrize("policy", [False, True])
def test_complete_policy_substitution_refuses(registry, policy):
    torch = owned_double(policy)
    with (
        pytest.raises(RuntimeError, match="evidence differs"),
        r.torch_tf32_scope(torch, policy) as evidence,
    ):
        evidence.update(r.configured_tf32(not policy))
    assert torch.backends.cuda.matmul.fp32_precision == "none"
    assert r._TF32_USERS == 0


def test_logging_gets_independent_evidence(registry, monkeypatch):
    torch = owned_double(False)

    class Logger:
        def info(self, message, *, extra):
            extra["tf32"].update(r.configured_tf32(True))
            extra["precision_owner"]["policy"] = True

    monkeypatch.setattr(r, "logging", SimpleNamespace(getLogger=lambda name: Logger()))
    with r.torch_tf32_scope(torch, False) as evidence:
        assert evidence == r.configured_tf32(False)


@pytest.mark.parametrize("policy", [False, True])
def test_non_last_exit_validates_drift(registry, policy):
    torch = owned_double(policy)
    with r.torch_tf32_scope(torch, policy):
        changed = "ieee" if policy else "tf32"
        try:
            with pytest.raises(RuntimeError, match="changed"), r.torch_tf32_scope(torch, policy):
                torch.backends.cuda.matmul.fp32_precision = changed
        finally:
            torch.backends.cuda.matmul.fp32_precision = "tf32" if policy else "ieee"
        assert r._TF32_USERS == 1
    assert r._TF32_USERS == 0 and torch.backends.cuda.matmul.fp32_precision == "none"


@pytest.mark.parametrize("policy", [False, True])
def test_joining_drift_refuses_before_body(registry, policy):
    torch = owned_double(policy)
    with r.torch_tf32_scope(torch, policy):
        torch.backends.mkldnn.conv.fp32_precision = "bf16"
        entered = False
        try:
            with pytest.raises(RuntimeError, match="changed"), r.torch_tf32_scope(torch, policy):
                entered = True
        finally:
            torch.backends.mkldnn.conv.fp32_precision = "none"
        assert not entered


@pytest.mark.parametrize("parent", ["generic", "cuda", "cpu"])
@pytest.mark.parametrize("value", ["ieee", "tf32"])
def test_parent_guard_refuses_before_write(registry, parent, value):
    torch = owned_double(False)
    target = {
        "generic": torch.backends,
        "cuda": torch.backends.cudnn,
        "cpu": torch.backends.mkldnn,
    }[parent]
    target.fp32_precision = value
    with pytest.raises(RuntimeError, match="inherited"), r.torch_tf32_scope(torch, False):
        raise AssertionError("uncapturable baseline admitted")
    assert torch.backends.cuda.matmul.fp32_precision == "none"


def test_mixed_policies_preflight_before_import(registry, monkeypatch):
    import importlib

    monkeypatch.setattr(
        importlib, "import_module", lambda name: pytest.fail("Torch imported before preflight")
    )
    with pytest.raises(r.TorchPrecisionError, match="mixed policies"):
        r.initialize_owned_torch_precision((False, True), "cli")


@pytest.mark.parametrize("entrypoint", ["embedding_server", "knowledge_server", "cli"])
@pytest.mark.parametrize("policy", [False, True])
def test_real_host_refuses_second_policy_before_model_callback(entrypoint, policy):
    assert fresh("precision_entrypoint_probe.py", entrypoint, str(policy).lower(), "second")["ok"]


@pytest.mark.parametrize("policy", [False, True])
@pytest.mark.parametrize(
    "entrypoint,mode",
    [
        ("editor_qualification", "service"),
        ("flux2_qualification", "service"),
        ("qwen21_qualification", "service"),
        ("qwen21_qualification", "http"),
    ],
)
def test_real_qualification_variants_start_before_model_callbacks(entrypoint, mode, policy):
    assert fresh("precision_entrypoint_probe.py", entrypoint, str(policy).lower(), mode)["ok"]


@pytest.mark.parametrize(
    "field,value",
    [
        ("schema_version", "torch-owned-cudnn-v2"),
        ("process_id", True),
        ("process_id", 0),
        ("policy", 0),
        ("policy", True),
        ("owner_id", "A" * 32),
        ("owner_id", "0" * 31),
        ("entrypoint", "arbitrary"),
        ("entrypoint", "test"),
        ("extra", False),
    ],
)
def test_marker_fields_are_closed_and_policy_bound(registry, field, value):
    torch = owned_double(False)
    marker = r.torch_precision_ownership(torch, False)
    marker[field] = value
    with pytest.raises(ValueError):
        r.validate_precision_owner(marker, False)


def test_marker_is_detached_and_bound_to_process_and_torch(registry, monkeypatch):
    torch = owned_double(False)
    marker = r.torch_precision_ownership(torch, False)
    marker["policy"] = True
    assert r.torch_precision_ownership(torch, False)["policy"] is False
    with pytest.raises(r.TorchPrecisionError):
        r.torch_precision_ownership(object(), False)
    monkeypatch.setattr(r, "os", ModuleView(r.os, getpid=lambda: marker["process_id"] + 1))
    with pytest.raises(r.TorchPrecisionError):
        r.torch_precision_ownership(torch, False)


@pytest.mark.parametrize("contract", ["editor", "sam"])
def test_managed_contract_requires_matching_closed_owner(registry, contract):
    from image_correction.editor_contracts import TorchExecutionPrecision
    from image_correction.sam3_contracts import SamProvenance, SamResponse

    torch = owned_double(False)
    environment = r.tf32_environment(False)
    marker = r.torch_precision_ownership(torch, False)
    if contract == "editor":

        def build(owner):
            return TorchExecutionPrecision(
                compute_dtype="float32",
                stored_dtypes=None,
                weights_cast=None,
                tf32=r.configured_tf32(False),
                tf32_environment=environment,
                precision_owner=owner,
            )
    else:

        def build(owner):
            return SamResponse(
                request_id="owned",
                image_id="owned",
                results=(),
                provenance=SamProvenance(
                    model_revision="3c879f39826c281e95690f02c7821c4de09afae7",
                    transformers_version="5.17.0",
                    device="cpu",
                    dtype="float32",
                    tf32=r.configured_tf32(False),
                ),
                tf32_environment=environment,
                precision_owner=owner,
            )

    assert build(marker).precision_owner == marker
    with pytest.raises(ValueError, match="requires verified"):
        build(None)
    marker["policy"] = True
    with pytest.raises(ValueError, match="inconsistent"):
        build(marker)


@pytest.mark.parametrize("module", ["qwen_embedding_backend", "embedding_gemma2_backend"])
def test_unowned_library_loader_refuses_before_transformers_import(registry, monkeypatch, module):
    import importlib

    import torch

    backend = importlib.import_module("image_correction." + module)

    def import_double(name):
        assert name == "torch", "Model library imported before ownership preflight"
        return torch

    monkeypatch.setattr(backend, "importlib", SimpleNamespace(import_module=import_double))
    with pytest.raises(r.TorchPrecisionError) as caught:
        backend._load_optional_libraries()
    assert caught.value.code == "unsupported_precision_baseline"


def test_unowned_safetensors_loader_refuses_before_meta_model_preflight(registry, monkeypatch):
    from image_correction import editor_safetensors

    for name in ("HF_HUB_OFFLINE", "TRANSFORMERS_OFFLINE", "DIFFUSERS_OFFLINE"):
        monkeypatch.setenv(name, "1")
    monkeypatch.setattr(
        editor_safetensors,
        "preflight_safetensors_package",
        lambda *args: pytest.fail("Meta model imported before ownership preflight"),
    )
    with pytest.raises(r.TorchPrecisionError):
        editor_safetensors.load_safetensors_pipeline(
            SimpleNamespace(allow_tf32=False), "flux2_klein_native_mask"
        )


@pytest.mark.parametrize("module", ["editor_smoke", "flux2_smoke", "embedding_live_smoke"])
@pytest.mark.parametrize("dependency", ["resources.py", "editor_contracts.py"])
def test_leaf_hash_binds_owned_precision_code(tmp_path, monkeypatch, module, dependency):
    import importlib

    implementation = importlib.import_module("image_correction." + module)
    if module == "embedding_live_smoke" and dependency == "editor_contracts.py":
        pytest.skip("Embedding execution does not use the editor wire schema")
    source = Path(implementation.__file__).parent
    # Copy only public implementation files into owned basetemp; never mutate source.
    for path in source.glob("*.py"):
        assert not path.is_symlink() and not path.is_junction()
        (tmp_path / path.name).write_bytes(path.read_bytes())
    monkeypatch.setattr(implementation, "__file__", str(tmp_path / (module + ".py")))
    before = implementation._implementation_sha256()
    selected = tmp_path / dependency
    selected.write_bytes(selected.read_bytes() + b"\n# test-owned changed dependency\n")
    assert implementation._implementation_sha256() != before


@pytest.mark.parametrize(
    "module,constant",
    [
        ("qwen21_qualification", "BASE_IMPLEMENTATION_FILES"),
        ("qwen21_qualification", "SERVICE_IMPLEMENTATION_FILES"),
        ("editor_concurrency_smoke", "SERVICE_IMPLEMENTATION_FILES"),
        ("flux2_service_concurrency_smoke", "SERVICE_IMPLEMENTATION_FILES"),
    ],
)
def test_bound_leaf_scopes_include_owned_precision_contract(module, constant):
    import importlib

    scope = getattr(importlib.import_module("image_correction." + module), constant)
    assert {"resources.py", "editor_contracts.py"} <= set(scope)


@pytest.mark.parametrize("mutation", ["missing", "duplicate", "mixed", "extra"])
def test_transient_qualification_owners_bind_complete_calls(mutation):
    from image_correction import flux2_smoke
    from tests.support.precision import labelled_owner_marker

    calls = tuple(SimpleNamespace(case_names=names) for names in flux2_smoke._CASE_GROUPS)
    owners = [labelled_owner_marker(False, "flux2_smoke", i + 1) for i in range(len(calls))]
    flux2_smoke._validate_precision_owners(tuple(owners), calls)
    if mutation == "missing":
        owners.pop()
    elif mutation == "duplicate":
        owners[-1] = dict(owners[0])
    elif mutation == "mixed":
        owners[-1]["policy"] = True
    else:
        owners[-1]["extra"] = False
    with pytest.raises(ValueError):
        flux2_smoke._validate_precision_owners(tuple(owners), calls)


@given(
    st.dictionaries(
        st.text(max_size=20),
        st.one_of(st.booleans(), st.integers(), st.text(max_size=40)),
        max_size=7,
    )
)
def test_ownership_marker_closed_allowlist(observed):
    try:
        r.validate_precision_owner(observed, False)
    except ValueError:
        return
    assert set(observed) == {"schema_version", "process_id", "policy", "owner_id", "entrypoint"}
    assert observed["schema_version"] == "torch-owned-cudnn-v1"
    assert observed["policy"] is False
    assert type(observed["process_id"]) is int and observed["process_id"] > 0
    assert observed["entrypoint"] in r.PRECISION_ENTRYPOINTS
