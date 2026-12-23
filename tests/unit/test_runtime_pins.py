"""CPU contracts for the exact Diffusers/WeeLLM runtime identity (R2 WP1)."""

from __future__ import annotations

import importlib.metadata
import json
import sys
from pathlib import Path
from types import ModuleType, SimpleNamespace
from typing import Any, get_args

import pytest
from test_flux2_editor import backend_config as flux_backend_config
from test_local_editor import backend_config

import image_correction.editor_smoke as editor_smoke_module
import image_correction.flux2_smoke as flux2_smoke_module
import image_correction.local_editor as local_editor_module
from image_correction import editor_artifacts
from image_correction.config import WEELLM_REVISION
from image_correction.editor_concurrency_smoke import SdxlServiceConcurrencyReport
from image_correction.editor_model_packages import flux2_klein_gguf_descriptor
from image_correction.editor_smoke import (
    EditorLiveSmokeError,
    SdxlQualificationReport,
    SdxlRuntimeIdentity,
)
from image_correction.flux2_editor import FLUX2_RUNTIME_REVISION
from image_correction.flux2_smoke import Flux2QualificationError, Flux2RuntimeIdentity
from image_correction.local_editor import (
    SDXL_RUNTIME_REVISION,
    LocalEditorError,
    SdxlDiffusersBackend,
)
from image_correction.runtime_pins import (
    DIFFUSERS_COMMIT,
    DIFFUSERS_RUNTIME_LABEL,
    DIFFUSERS_SOURCE_URL,
    DIFFUSERS_VERSION,
    RuntimePinError,
    verify_pinned_diffusers,
    verify_vcs_distribution,
)
from tests.support.precision import precision_backends

_V040_TAG_COMMIT = "d035dcd7cc7c88e0a154609b62887d50bba9fdc2"
_LATER_MAIN_COMMIT = "4295ee3ec58efa6577bc459e9b84ca3f63aa9a96"


class FakeDistribution:
    """Minimal ``importlib.metadata.Distribution`` stand-in with PEP 610 metadata."""

    def __init__(
        self,
        root: Path,
        *,
        version: str = DIFFUSERS_VERSION,
        direct_url: object = None,
        raw_direct_url: str | None = None,
    ) -> None:
        self.root = root
        self.version = version
        if raw_direct_url is not None:
            self._direct_url: str | None = raw_direct_url
        elif direct_url is None:
            self._direct_url = json.dumps(_vcs_payload())
        else:
            self._direct_url = json.dumps(direct_url)

    def read_text(self, name: str) -> str | None:
        assert name == "direct_url.json"
        return self._direct_url

    def locate_file(self, path: str) -> Path:
        return self.root / path


def _vcs_payload(**vcs_updates: object) -> dict[str, Any]:
    vcs: dict[str, object] = {
        "vcs": "git",
        "commit_id": DIFFUSERS_COMMIT,
        "requested_revision": DIFFUSERS_COMMIT,
    }
    vcs.update(vcs_updates)
    return {"url": "https://github.com/huggingface/diffusers.git", "vcs_info": vcs}


def _verify(distribution: FakeDistribution) -> None:
    verify_vcs_distribution(
        distribution,  # type: ignore[arg-type]
        version=DIFFUSERS_VERSION,
        source_url=DIFFUSERS_SOURCE_URL,
        commit=DIFFUSERS_COMMIT,
    )


def _module(root: Path, *, version: str = DIFFUSERS_VERSION, relative: str) -> ModuleType:
    module = ModuleType("diffusers")
    module.__version__ = version  # type: ignore[attr-defined]
    module.__file__ = str(root / relative)
    return module


def test_pinned_identity_constants_are_mutually_consistent() -> None:
    assert DIFFUSERS_VERSION == "0.41.0.dev0"
    assert DIFFUSERS_COMMIT == "e0118ade2f60234c41bacf40330a7e2f61108849"
    assert f"diffusers-{DIFFUSERS_VERSION}-{DIFFUSERS_COMMIT[:12]}" == DIFFUSERS_RUNTIME_LABEL
    assert SDXL_RUNTIME_REVISION == DIFFUSERS_RUNTIME_LABEL
    assert WEELLM_REVISION == "f9330d1edf9c93424ba156b278245f153abd6cf7"


def test_report_schemas_bind_exactly_the_pinned_labels() -> None:
    def literal(model: Any, field: str) -> tuple[object, ...]:
        return get_args(model.model_fields[field].annotation)

    assert literal(SdxlRuntimeIdentity, "diffusers_version") == (DIFFUSERS_VERSION,)
    assert literal(SdxlQualificationReport, "runtime_revision") == (SDXL_RUNTIME_REVISION,)
    assert literal(SdxlServiceConcurrencyReport, "runtime_revision") == (SDXL_RUNTIME_REVISION,)
    assert literal(Flux2RuntimeIdentity, "diffusers_version") == (DIFFUSERS_VERSION,)
    # R2 P4a (D3): the FLUX runtime revision is bound to its provider by a validator.
    pinned = {
        "provider_id": flux2_smoke_module.FLUX2_PROVIDER_ID,
        "runtime_revision": FLUX2_RUNTIME_REVISION,
        "weellm_version": "0.1.0",
        "diffusers_version": DIFFUSERS_VERSION,
        "torch_version": "2.0.0",
        "torch_cuda_version": "12.0",
        "gpu_id": 0,
        "gpu_name": "test-gpu",
        "gpu_memory_total_mib": 1,
        "driver_version": "1.0",
    }
    assert Flux2RuntimeIdentity.model_validate(pinned).runtime_revision == FLUX2_RUNTIME_REVISION
    with pytest.raises(ValueError, match="FLUX child runtime identity is inconsistent"):
        Flux2RuntimeIdentity.model_validate({**pinned, "runtime_revision": SDXL_RUNTIME_REVISION})
    descriptor = flux2_klein_gguf_descriptor(
        component_path="./c", transformer_path="./t.gguf", text_encoder_path="./e.gguf"
    )
    assert descriptor.adapter.runtime_revision == FLUX2_RUNTIME_REVISION


def test_exact_git_distribution_is_accepted_with_equivalent_url_spellings(
    project_tmp: Path,
) -> None:
    _verify(FakeDistribution(project_tmp))
    for url in (
        "git+https://github.com/huggingface/diffusers",
        "https://github.com/HuggingFace/diffusers/",
    ):
        payload = _vcs_payload()
        payload["url"] = url
        _verify(FakeDistribution(project_tmp, direct_url=payload))
    _verify(FakeDistribution(project_tmp, direct_url=_vcs_payload(requested_revision=None)))


@pytest.mark.parametrize(
    ("distribution_kwargs", "message"),
    [
        ({"version": "0.40.0"}, "version is not approved"),
        ({"raw_direct_url": ""}, "provenance is unavailable"),
        ({"raw_direct_url": "{not json"}, "provenance is unavailable"),
        (
            {"direct_url": {"url": "https://files.example/diffusers.whl", "archive_info": {}}},
            "provenance is unavailable",
        ),
        ({"direct_url": [1, 2]}, "provenance is unavailable"),
        (
            {"direct_url": {"url": "https://github.com/huggingface/diffusers", "vcs_info": 1}},
            "commit is not approved",
        ),
        ({"direct_url": _vcs_payload(commit_id=_V040_TAG_COMMIT)}, "commit is not approved"),
        (
            {
                "direct_url": _vcs_payload(
                    commit_id=_LATER_MAIN_COMMIT, requested_revision=_LATER_MAIN_COMMIT
                )
            },
            "commit is not approved",
        ),
        ({"direct_url": _vcs_payload(requested_revision="main")}, "commit is not approved"),
        ({"direct_url": _vcs_payload(vcs="hg")}, "commit is not approved"),
        (
            {
                "direct_url": {
                    **_vcs_payload(),
                    "url": "https://github.com/example-fork/diffusers.git",
                }
            },
            "commit is not approved",
        ),
    ],
)
def test_distribution_that_is_not_the_exact_pinned_build_is_rejected(
    project_tmp: Path, distribution_kwargs: dict[str, Any], message: str
) -> None:
    with pytest.raises(RuntimePinError, match=message):
        _verify(FakeDistribution(project_tmp, **distribution_kwargs))


def test_imported_module_must_be_the_verified_distribution(project_tmp: Path) -> None:
    distribution = FakeDistribution(project_tmp)
    verify_pinned_diffusers(
        _module(project_tmp, relative="diffusers/__init__.py"),
        distribution=distribution,  # type: ignore[arg-type]
    )
    with pytest.raises(RuntimePinError, match="version is not approved"):
        verify_pinned_diffusers(
            _module(project_tmp, version="0.40.0", relative="diffusers/__init__.py"),
            distribution=distribution,  # type: ignore[arg-type]
        )
    with pytest.raises(RuntimePinError, match="not the verified distribution"):
        verify_pinned_diffusers(
            _module(project_tmp, relative="shadow/diffusers/__init__.py"),
            distribution=distribution,  # type: ignore[arg-type]
        )
    missing_file = _module(project_tmp, relative="diffusers/__init__.py")
    del missing_file.__file__
    with pytest.raises(RuntimePinError, match="not the verified distribution"):
        verify_pinned_diffusers(
            missing_file,
            distribution=distribution,  # type: ignore[arg-type]
        )


def test_missing_diffusers_distribution_fails_closed(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def missing(name: str) -> importlib.metadata.Distribution:
        raise importlib.metadata.PackageNotFoundError(name)

    monkeypatch.setattr(importlib.metadata, "distribution", missing)
    with pytest.raises(RuntimePinError, match="not installed"):
        verify_pinned_diffusers(_module(project_tmp, relative="diffusers/__init__.py"))


def test_installed_diffusers_distribution_is_the_pinned_git_build() -> None:
    try:
        distribution = importlib.metadata.distribution("diffusers")
    except importlib.metadata.PackageNotFoundError:
        pytest.skip("optional Diffusers editor runtime is not installed")
    verify_vcs_distribution(
        distribution,
        version=DIFFUSERS_VERSION,
        source_url=DIFFUSERS_SOURCE_URL,
        commit=DIFFUSERS_COMMIT,
    )
    # Diffusers imports lazily, so this checks the module location cheaply.
    verify_pinned_diffusers(importlib.import_module("diffusers"), distribution=distribution)


class _SdxlLoadFixture:
    def __init__(self) -> None:
        self.loader_calls: list[tuple[tuple[object, ...], dict[str, object]]] = []
        self.checked: list[ModuleType] = []
        pipeline = SimpleNamespace(
            enable_model_cpu_offload=lambda **_kwargs: None,
            vae=SimpleNamespace(enable_tiling=lambda: None, enable_slicing=lambda: None),
        )

        def from_pretrained(*args: object, **kwargs: object) -> object:
            self.loader_calls.append((args, kwargs))
            return pipeline

        self.diffusers = ModuleType("diffusers")
        self.diffusers.AutoPipelineForInpainting = SimpleNamespace(  # type: ignore[attr-defined]
            from_pretrained=from_pretrained
        )

    def backend(self, root: Path, monkeypatch: pytest.MonkeyPatch, *, pinned: bool) -> Any:
        def verify(module: ModuleType) -> None:
            self.checked.append(module)
            if not pinned:
                raise RuntimePinError("Installed runtime source commit is not approved.")

        monkeypatch.setattr(
            local_editor_module,
            "importlib",
            SimpleNamespace(import_module=lambda name: {"diffusers": self.diffusers}[name]),
        )
        monkeypatch.setattr(local_editor_module, "verify_pinned_diffusers", verify)
        # Labelled double: snapshot manifest binding is covered in test_r3_precision.
        monkeypatch.setattr(
            editor_artifacts,
            "verify_sdxl_inpaint_snapshot",
            lambda _paths, *, snapshot_path, **_kwargs: snapshot_path,
        )
        # Labelled Torch global-state double: the loader requires an owned precision surface.
        # The B3 allocator cap runs before the pin check: an empty 8 GiB device double.
        cuda = SimpleNamespace(
            memory_allocated=lambda _index: 0,
            get_device_properties=lambda _index: SimpleNamespace(total_memory=8 << 30),
            set_per_process_memory_fraction=lambda _fraction, _index: None,
        )
        torch = SimpleNamespace(backends=precision_backends(), float16="float16-dtype", cuda=cuda)
        return SdxlDiffusersBackend(
            backend_config(root),
            torch_loader=lambda: torch,  # type: ignore[arg-type,return-value]
        )


def test_sdxl_loader_refuses_an_unpinned_diffusers_before_model_load(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    fixture = _SdxlLoadFixture()
    backend = fixture.backend(project_tmp, monkeypatch, pinned=False)

    with pytest.raises(LocalEditorError) as caught:
        backend._load()

    assert caught.value.code == "setup_required"
    assert fixture.checked == [fixture.diffusers]
    assert fixture.loader_calls == []
    assert not backend.loaded


def test_sdxl_loader_uses_the_verified_diffusers_offline(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    fixture = _SdxlLoadFixture()
    backend = fixture.backend(project_tmp, monkeypatch, pinned=True)

    backend._load()

    assert fixture.checked == [fixture.diffusers]
    assert len(fixture.loader_calls) == 1
    _, kwargs = fixture.loader_calls[0]
    assert kwargs["local_files_only"] is True
    assert kwargs["use_safetensors"] is True
    assert backend.loaded


def _install_unpinned_runtime(monkeypatch: pytest.MonkeyPatch, target: ModuleType) -> list[str]:
    """Make Diffusers importable as a fake and the pin gate reject it."""

    imported: list[str] = []
    fake_diffusers = ModuleType("diffusers")
    fake_diffusers.__version__ = DIFFUSERS_VERSION  # type: ignore[attr-defined]
    fake_weellm = ModuleType("weellm")
    fake_weellm.__version__ = "0.1.0"  # type: ignore[attr-defined]
    monkeypatch.setitem(sys.modules, "diffusers", fake_diffusers)
    monkeypatch.setitem(sys.modules, "weellm", fake_weellm)

    def reject(module: ModuleType) -> None:
        imported.append(module.__name__)
        raise RuntimePinError("Installed runtime source commit is not approved.")

    monkeypatch.setattr(target, "verify_pinned_diffusers", reject)
    return imported


def test_sdxl_smoke_identity_refuses_an_unpinned_diffusers(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    checked = _install_unpinned_runtime(monkeypatch, editor_smoke_module)

    with pytest.raises(EditorLiveSmokeError, match="not the pinned identity"):
        editor_smoke_module._runtime_identity(backend_config(project_tmp), 0)

    assert checked == ["diffusers"]


def test_flux_smoke_identity_refuses_an_unpinned_diffusers(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    checked = _install_unpinned_runtime(monkeypatch, flux2_smoke_module)

    with pytest.raises(Flux2QualificationError, match="not the pinned identity"):
        flux2_smoke_module._runtime_identity(flux_backend_config(project_tmp), 0)

    assert checked == ["diffusers"]
