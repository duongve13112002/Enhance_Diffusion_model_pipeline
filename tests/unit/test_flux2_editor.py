from __future__ import annotations

import ast
import email.message
import importlib
import importlib.metadata
import io
import json
import struct
import time
from collections.abc import Callable
from dataclasses import replace
from pathlib import Path
from types import ModuleType, SimpleNamespace
from typing import Any, get_args

import pytest
from PIL import Image
from prompt_token_fakes import fake_contract
from test_local_editor import capabilities as sdxl_capabilities
from test_local_editor import make_request, png

import image_correction.flux2_editor as flux2_editor_module
from image_correction.config import FLUX2_KLEIN_REVISION, WEELLM_REVISION
from image_correction.editor_contracts import (
    CapabilityEvidenceBinding,
    ConcurrencyEvidence,
    ConcurrencyMode,
    EditorCapabilities,
    MaskExecutionEvidence,
)
from image_correction.editor_model_packages import FLUX2_TRANSFORMER_TENSOR_COUNT
from image_correction.flux2_editor import (
    FLUX2_BACKEND_ID,
    FLUX2_MODEL_ID,
    FLUX2_PROVIDER_ID,
    FLUX2_RUNTIME_REVISION,
    Flux2BackendConfig,
    Flux2KleinNativeMaskBackend,
    Flux2RawInferenceItem,
    Flux2RuntimeRevision,
    _finite_denoise_callback,
    _flux2_gguf_mapped_shapes,
    _gguf_tensor_names,
    _install_finite_guards,
    _load_pinned_weellm_pipeline,
    _remove_finite_hooks,
    _require_finite,
    _shutdown_streamer,
    _validate_native_inpaint_call,
    _verify_flux2_klein_gguf_coverage,
    _verify_local_component_policy,
    _verify_weellm_provenance,
    require_prompts_within_encoder_limit,
)
from image_correction.local_editor import EditorWorkItem, LocalEditorError
from image_correction.runtime_pins import (
    DIFFUSERS_COMMIT,
    DIFFUSERS_RUNTIME_LABEL,
    DIFFUSERS_SOURCE_URL,
    DIFFUSERS_VERSION,
    RuntimePinError,
    verify_vcs_distribution,
)
from tests.config_factories import make_flux2_backend_config
from tests.support.precision import precision_backends

# Synthetic CPU fixture budget; production limits come from the validated profile.
FAKE_PROMPT_BUDGET = 512


def fake_precision_backends() -> SimpleNamespace:
    """Labelled Torch global-state double for CPU loader/inference tests."""
    return precision_backends()


def test_installed_diffusers_source_exposes_exact_native_inpaint_api() -> None:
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
    source_path = Path(
        distribution.locate_file("diffusers/pipelines/flux2/pipeline_flux2_klein_inpaint.py")
    )
    module = ast.parse(source_path.read_text(encoding="utf-8"))
    class_node = next(
        node
        for node in module.body
        if isinstance(node, ast.ClassDef) and node.name == "Flux2KleinInpaintPipeline"
    )
    call = next(
        node
        for node in class_node.body
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name == "__call__"
    )
    parameters = {argument.arg for argument in (*call.args.posonlyargs, *call.args.args)}
    documentation = ast.get_docstring(call) or ""

    assert {"image", "mask_image", "image_reference", "strength"} <= parameters
    assert "White pixels in the mask" in documentation
    assert "black pixels are preserved" in documentation


def test_non_default_flux_prompt_limit_rejects_before_model_load(project_tmp: Path) -> None:
    backend = Flux2KleinNativeMaskBackend(
        replace(backend_config(project_tmp), max_prompt_characters=1_024)
    )
    item = Flux2RawInferenceItem(
        prompt="x" * 1_025,
        source=Image.new("RGB", (16, 16)),
        mask=Image.new("L", (16, 16), 255),
        seed=1,
    )

    with pytest.raises(LocalEditorError, match="raw batch") as caught:
        backend.infer_raw_batch((item,))
    assert caught.value.code == "invalid_image"


# ``FakeDistribution(requested_revision=...)`` markers: repeat the commit (the default,
# as pip records a commit-pinned VCS install) or leave the key out of vcs_info.
REQUESTED_SAME_AS_COMMIT = object()
REQUESTED_ABSENT = object()


class FakeDistribution:
    def __init__(
        self,
        *,
        license_name: str | None = "MIT",
        classifiers: tuple[str, ...] = ("License :: OSI Approved :: MIT License",),
        commit: str = WEELLM_REVISION,
        requested_revision: object = REQUESTED_SAME_AS_COMMIT,
        url: str = "https://github.com/Jit-Roy/WeeLLM.git",
    ) -> None:
        self.files: list[str] = []
        self.metadata = email.message.Message()
        if license_name is not None:
            self.metadata["License"] = license_name
        for classifier in classifiers:
            self.metadata["Classifier"] = classifier
        self.commit = commit
        self.requested_revision = requested_revision
        self.url = url
        self.root = Path("fake-site-packages")

    def locate_file(self, relative: str) -> Path:
        return self.root / relative

    def read_text(self, name: str) -> str | None:
        assert name == "direct_url.json"
        vcs_info: dict[str, object] = {"vcs": "git", "commit_id": self.commit}
        if self.requested_revision is REQUESTED_SAME_AS_COMMIT:
            vcs_info["requested_revision"] = self.commit
        elif self.requested_revision is not REQUESTED_ABSENT:
            vcs_info["requested_revision"] = self.requested_revision
        return json.dumps({"url": self.url, "vcs_info": vcs_info})


def test_weellm_provenance_accepts_the_mit_metadata_without_a_license_file() -> None:
    """User decision 2 (2026-09-24): WeeLLM is accepted as MIT from package metadata."""

    _verify_weellm_provenance(FakeDistribution())  # type: ignore[arg-type]
    _verify_weellm_provenance(FakeDistribution(classifiers=()))  # type: ignore[arg-type]
    _verify_weellm_provenance(FakeDistribution(license_name=None))  # type: ignore[arg-type]


@pytest.mark.parametrize(
    ("license_name", "classifiers"),
    (
        (None, ()),
        ("GPL-3.0", ()),
        ("Proprietary", ("License :: Other/Proprietary License",)),
        # WP3 QA item 3: a conflicting License field is rejected even beside the
        # accepted MIT classifier, and so is a second, conflicting license classifier.
        ("GPL-3.0", ("License :: OSI Approved :: MIT License",)),
        (
            "MIT",
            (
                "License :: OSI Approved :: MIT License",
                "License :: OSI Approved :: Apache Software License",
            ),
        ),
    ),
)
def test_weellm_provenance_rejects_any_other_declared_license(
    license_name: str | None, classifiers: tuple[str, ...]
) -> None:
    with pytest.raises(LocalEditorError, match="accepted license") as caught:
        _verify_weellm_provenance(  # type: ignore[arg-type]
            FakeDistribution(license_name=license_name, classifiers=classifiers)
        )
    assert caught.value.code == "unsupported_runtime"


@pytest.mark.parametrize(
    "superseded",
    [
        # The pre-R2 pin, the R2 WP1 pin that R2 decision 39 replaced, and the R2 pin
        # that R3 decision 158 replaced.
        "0a60b4d1335d4d79f11bc56d6c17d36be068dc5a",
        "df785ea5ed87b6bc3ef070e528ce1442157b9e35",
        "de0fa799329d24448fbdad65fcea57eaa6d653ba",
    ],
)
def test_weellm_provenance_rejects_every_superseded_commit(superseded: str) -> None:
    assert WEELLM_REVISION == "f9330d1edf9c93424ba156b278245f153abd6cf7"
    _verify_weellm_provenance(FakeDistribution())  # type: ignore[arg-type]
    with pytest.raises(LocalEditorError, match="not approved") as caught:
        _verify_weellm_provenance(  # type: ignore[arg-type]
            FakeDistribution(commit=superseded)
        )
    assert caught.value.code == "unsupported_runtime"


_SUPERSEDED_WEELLM_COMMITS = (
    "0a60b4d1335d4d79f11bc56d6c17d36be068dc5a",
    "df785ea5ed87b6bc3ef070e528ce1442157b9e35",
    "de0fa799329d24448fbdad65fcea57eaa6d653ba",
)


@pytest.mark.parametrize("superseded", _SUPERSEDED_WEELLM_COMMITS)
@pytest.mark.parametrize(
    "requested",
    [
        pytest.param(REQUESTED_ABSENT, id="requested-absent"),
        pytest.param(None, id="requested-null"),
        pytest.param(WEELLM_REVISION, id="requested-current"),
    ],
)
def test_weellm_provenance_refuses_a_superseded_commit_id_on_its_own(
    superseded: str, requested: object
) -> None:
    """QA P3-3: the ``commit_id`` check alone refuses a superseded build.

    The same ``requested_revision`` beside the approved ``commit_id`` is accepted,
    so the refusal can only come from ``commit_id``.
    """

    _verify_weellm_provenance(  # type: ignore[arg-type]
        FakeDistribution(requested_revision=requested)
    )
    with pytest.raises(LocalEditorError, match="not approved") as caught:
        _verify_weellm_provenance(  # type: ignore[arg-type]
            FakeDistribution(commit=superseded, requested_revision=requested)
        )
    assert caught.value.code == "unsupported_runtime"


@pytest.mark.parametrize("requested", [*_SUPERSEDED_WEELLM_COMMITS, "main", "f9330d1edf9c"])
def test_weellm_provenance_refuses_another_requested_revision_on_its_own(requested: str) -> None:
    """The ``requested_revision`` check alone refuses a record that asked for another ref."""

    with pytest.raises(LocalEditorError, match="not approved") as caught:
        _verify_weellm_provenance(  # type: ignore[arg-type]
            FakeDistribution(requested_revision=requested)
        )
    assert caught.value.code == "unsupported_runtime"


def test_flux_runtime_labels_bind_the_pinned_weellm_and_diffusers_commits() -> None:
    expected = f"weellm-0.1.0-{WEELLM_REVISION[:12]}-{DIFFUSERS_RUNTIME_LABEL}"
    assert expected == FLUX2_RUNTIME_REVISION
    assert get_args(Flux2RuntimeRevision) == (FLUX2_RUNTIME_REVISION,)
    assert FLUX2_PROVIDER_ID == "weellm_diffusers"
    assert "private" not in FLUX2_RUNTIME_REVISION


class _PinnedLoaderFixture:
    """Offline fakes for the pinned-runtime gates in ``_load_pinned_weellm_pipeline``."""

    def __init__(self, *, weellm_version: str = "0.1.0", weellm_commit: str = WEELLM_REVISION):
        self.weellm = ModuleType("weellm")
        self.weellm.__version__ = weellm_version  # type: ignore[attr-defined]
        self.diffusers = ModuleType("diffusers")
        self.torch = ModuleType("torch")
        self.torch.__dict__.update(
            backends=precision_backends(), get_float32_matmul_precision=lambda: "highest"
        )  # Labelled owned-process selector double, independent of pin validation.
        self.distribution = FakeDistribution(commit=weellm_commit)
        self.weellm.__file__ = str(self.distribution.locate_file("weellm/__init__.py"))
        self.diffusers_checks: list[ModuleType] = []

    def install(self, monkeypatch: pytest.MonkeyPatch, *, diffusers_ok: bool) -> None:
        modules = {"weellm": self.weellm, "diffusers": self.diffusers, "torch": self.torch}

        def verify(module: ModuleType) -> None:
            self.diffusers_checks.append(module)
            if not diffusers_ok:
                raise RuntimePinError("Installed runtime source commit is not approved.")

        fake_importlib = SimpleNamespace(
            import_module=lambda name: modules[name],
            metadata=SimpleNamespace(
                distribution=lambda name: self.distribution,
                PackageNotFoundError=importlib.metadata.PackageNotFoundError,
            ),
        )
        for name in ("HF_HUB_OFFLINE", "TRANSFORMERS_OFFLINE", "DIFFUSERS_OFFLINE"):
            monkeypatch.setenv(name, "1")
        monkeypatch.setattr(flux2_editor_module, "importlib", fake_importlib)
        monkeypatch.setattr(flux2_editor_module, "verify_pinned_diffusers", verify)


def test_flux_loader_rejects_diffusers_that_is_not_the_pinned_commit(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    fixture = _PinnedLoaderFixture()
    fixture.install(monkeypatch, diffusers_ok=False)

    with pytest.raises(LocalEditorError, match="not pinned") as caught:
        _load_pinned_weellm_pipeline(backend_config(project_tmp))

    assert caught.value.code == "unsupported_runtime"
    assert fixture.diffusers_checks == [fixture.diffusers]


@pytest.mark.parametrize(
    ("weellm_version", "weellm_commit", "diffusers_checked", "message"),
    [
        ("0.2.0", WEELLM_REVISION, False, "not pinned"),
        ("0.1.0", "0a60b4d1335d4d79f11bc56d6c17d36be068dc5a", True, "not approved"),
        ("0.1.0", "df785ea5ed87b6bc3ef070e528ce1442157b9e35", True, "not approved"),
        ("0.1.0", "de0fa799329d24448fbdad65fcea57eaa6d653ba", True, "not approved"),
    ],
)
def test_flux_loader_rejects_unpinned_weellm_before_model_construction(
    project_tmp: Path,
    monkeypatch: pytest.MonkeyPatch,
    weellm_version: str,
    weellm_commit: str,
    diffusers_checked: bool,
    message: str,
) -> None:
    fixture = _PinnedLoaderFixture(weellm_version=weellm_version, weellm_commit=weellm_commit)
    fixture.install(monkeypatch, diffusers_ok=True)

    with pytest.raises(LocalEditorError, match=message) as caught:
        _load_pinned_weellm_pipeline(backend_config(project_tmp))

    assert caught.value.code == "unsupported_runtime"
    assert bool(fixture.diffusers_checks) is diffusers_checked


def test_flux_loader_reaches_class_checks_only_after_all_pins_pass(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    fixture = _PinnedLoaderFixture()
    fixture.install(monkeypatch, diffusers_ok=True)

    with pytest.raises(LocalEditorError, match="inpaint class is unavailable"):
        _load_pinned_weellm_pipeline(backend_config(project_tmp))

    assert fixture.diffusers_checks == [fixture.diffusers]


def test_persistent_gguf_loader_refuses_non_edit_pipeline_before_import(project_tmp: Path) -> None:
    with pytest.raises(LocalEditorError, match="requires CUDA native-mask edit") as caught:
        _load_pinned_weellm_pipeline(
            backend_config(project_tmp), pipeline_name="Flux2KleinPipeline", persistent_edits=True
        )
    assert caught.value.code == "lifecycle_reuse_unsupported"


def test_flux_loader_refuses_an_uncovered_or_linked_ram_cache_before_loading(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Decision 369: the loader measures what ``cache_to_ram`` would hold and refuses a
    # starved budget or a linked artifact before WeeLLM loads anything.
    fixture = _PinnedLoaderFixture()
    loads: list[dict[str, Any]] = []

    class FakeWeeImageToImagePipeline:
        @classmethod
        def from_pretrained(cls, *_args: Any, **kwargs: Any) -> Any:
            loads.append(kwargs)
            raise LocalEditorError("runtime_failed", "fake load reached")

    fixture.weellm.__dict__["WeeImageToImagePipeline"] = FakeWeeImageToImagePipeline
    fixture.diffusers.__dict__["Flux2KleinPipeline"] = object
    fixture.install(monkeypatch, diffusers_ok=True)
    config = replace(backend_config(project_tmp), cache_to_ram=True)

    with pytest.raises(LocalEditorError, match="RAM cache exceeds") as starved:
        _load_pinned_weellm_pipeline(
            replace(config, ram_budget_bytes=1), pipeline_name="Flux2KleinPipeline"
        )
    assert starved.value.code == "resource_limited"
    monkeypatch.setattr(flux2_editor_module.os.path, "islink", lambda _path: True)
    with pytest.raises(LocalEditorError, match="refuses a linked artifact path") as linked:
        _load_pinned_weellm_pipeline(config, pipeline_name="Flux2KleinPipeline")
    assert linked.value.code == "setup_required"
    assert loads == []


def test_flux_loader_rejects_weellm_imported_from_outside_its_distribution(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    fixture = _PinnedLoaderFixture()
    fixture.weellm.__file__ = str(Path("elsewhere") / "weellm" / "__init__.py")
    fixture.install(monkeypatch, diffusers_ok=True)

    with pytest.raises(LocalEditorError, match="verified distribution") as caught:
        _load_pinned_weellm_pipeline(backend_config(project_tmp))

    assert caught.value.code == "unsupported_runtime"


@pytest.mark.parametrize(
    "url",
    (
        "https://evil.example/github.com/jit-roy/weellm",
        "https://github.com/Jit-Roy/WeeLLM-x.git",
        "https://github.com/fork/WeeLLM.git",
        "ssh://git@github.com/Jit-Roy/WeeLLM.git",
    ),
)
def test_weellm_provenance_requires_the_exact_source_url(url: str) -> None:
    with pytest.raises(LocalEditorError, match="not approved") as caught:
        _verify_weellm_provenance(FakeDistribution(url=url))  # type: ignore[arg-type]
    assert caught.value.code == "unsupported_runtime"


class _CoverageFixture:
    """Metadata-only doubles for the pinned WeeLLM FLUX key-map coverage check."""

    def __init__(self, *, count: int = FLUX2_TRANSFORMER_TENSOR_COUNT) -> None:
        self.expected = {
            f"single_transformer_blocks.{index}.attn.to_out.weight": (8, 8)
            for index in range(count - 3)
        }
        self.expected.update(
            {
                "transformer_blocks.0.attn.to_q.weight": (8, 8),
                "transformer_blocks.0.attn.to_k.weight": (8, 8),
                "time_guidance_embed.timestep_embedder.linear_1.weight": (16, 4),
            }
        )
        self.meta: dict[str, tuple[object, ...]] = {
            name: ("q4_k", shape, 0, 1, None, f"raw.{name}")
            for name, shape in self.expected.items()
            if name.startswith("single_transformer_blocks.")
        }
        self.meta["time_guidance_embed.timestep_embedder.linear_1.weight"] = (
            "q4_k",
            (16, 4),
            0,
            1,
            None,
            "time_in.in_layer.weight",
        )
        for index, part in enumerate(("q", "k")):
            self.meta[f"transformer_blocks.0.attn.to_{part}.weight"] = (
                "q4_k",
                (16, 8),
                0,
                1,
                (index, 2),
                "double_blocks.0.img_attn.qkv.weight",
            )
        self.keymap: type = type("Flux2KeyMap", (), {})
        self.tensor_data_reads: list[str] = []

    def raw_names(self) -> frozenset[str]:
        return frozenset(str(meta[5]) for meta in self.meta.values())

    def pipeline(self) -> SimpleNamespace:
        seeker = SimpleNamespace(
            weight_map=dict.fromkeys(self.meta, "fixture.gguf"),
            _tensor_meta=self.meta,
            keymap_cls=self.keymap,
            get_tensors=lambda *_args, **_kwargs: self.tensor_data_reads.append("get"),
        )
        expected = self.expected
        transformer = SimpleNamespace(
            _weellm_streamer=SimpleNamespace(
                seeker=seeker,
                apply_state_dict=lambda _values: self.tensor_data_reads.append("apply"),
            ),
            state_dict=lambda: {
                name: SimpleNamespace(shape=shape) for name, shape in expected.items()
            },
        )
        return SimpleNamespace(transformer=transformer)

    def verify(self, monkeypatch: pytest.MonkeyPatch, raw: frozenset[str] | None = None) -> None:
        names = self.raw_names() if raw is None else raw
        monkeypatch.setattr(flux2_editor_module, "_gguf_tensor_names", lambda _path: names)
        _verify_flux2_klein_gguf_coverage(self.pipeline(), Path("fixture.gguf"))


def test_flux2_gguf_coverage_accepts_exact_pinned_keymap_cover(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    fixture = _CoverageFixture()
    fixture.verify(monkeypatch)
    assert fixture.tensor_data_reads == []


def _drop_one_mapped_key(fixture: _CoverageFixture) -> None:
    fixture.meta.pop("single_transformer_blocks.0.attn.to_out.weight")


def _shape_drift(fixture: _CoverageFixture) -> None:
    fixture.meta["single_transformer_blocks.0.attn.to_out.weight"] = (
        "q4_k",
        (8, 9),
        0,
        1,
        None,
        "raw.single_transformer_blocks.0.attn.to_out.weight",
    )


def _extra_mapped_key(fixture: _CoverageFixture) -> None:
    fixture.meta["time_text_embed.timestep_embedder.linear_1.weight"] = (
        "q4_k",
        (16, 4),
        0,
        1,
        None,
        "raw.extra",
    )


def _split_group_incomplete(fixture: _CoverageFixture) -> None:
    fixture.meta["transformer_blocks.0.attn.to_k.weight"] = (
        "q4_k",
        (16, 8),
        0,
        1,
        (0, 2),
        "double_blocks.0.img_attn.qkv.weight",
    )


def _unreviewed_keymap(fixture: _CoverageFixture) -> None:
    fixture.keymap = type("FluxKeyMap", (), {})


@pytest.mark.parametrize(
    ("mutate", "message"),
    (
        (_drop_one_mapped_key, "exactly cover"),
        (_shape_drift, "exactly cover"),
        (_extra_mapped_key, "exactly cover"),
        (_split_group_incomplete, "exactly cover"),
        (_unreviewed_keymap, "unreviewed FLUX key map"),
    ),
)
def test_flux2_gguf_coverage_fails_closed_before_reading_tensor_data(
    monkeypatch: pytest.MonkeyPatch,
    mutate: Callable[[_CoverageFixture], None],
    message: str,
) -> None:
    fixture = _CoverageFixture()
    mutate(fixture)
    with pytest.raises(LocalEditorError, match=message) as caught:
        fixture.verify(monkeypatch)
    assert caught.value.code == "unsupported_runtime"
    assert fixture.tensor_data_reads == []


def test_flux2_gguf_coverage_rejects_contract_count_and_unconsumed_raw_tensors(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    short = _CoverageFixture(count=FLUX2_TRANSFORMER_TENSOR_COUNT - 1)
    with pytest.raises(LocalEditorError, match="exactly cover"):
        short.verify(monkeypatch)

    fixture = _CoverageFixture()
    with pytest.raises(LocalEditorError, match="exactly cover"):
        fixture.verify(monkeypatch, fixture.raw_names() | {"overwritten.raw.tensor"})


def test_flux2_gguf_split_shapes_divide_the_fused_first_dimension() -> None:
    shapes, consumed = _flux2_gguf_mapped_shapes(
        {
            "a.q": ("t", (12, 4), 0, 1, (0, 3), "fused"),
            "a.k": ("t", (12, 4), 0, 1, (1, 3), "fused"),
            "a.v": ("t", (12, 4), 0, 1, (2, 3), "fused"),
            "b": ("t", (5,), 0, 1, None, "plain"),
        }
    )
    assert shapes == {"a.q": (4, 4), "a.k": (4, 4), "a.v": (4, 4), "b": (5,)}
    assert consumed == frozenset({"fused", "plain"})
    for shape, split in (((12, 4), (3, 3)), ((10, 4), (0, 3)), ((12, 4), (0, 1))):
        with pytest.raises(ValueError, match="invalid"):
            _flux2_gguf_mapped_shapes({"x": ("t", shape, 0, 1, split, "fused")})
    with pytest.raises(ValueError, match="incomplete"):
        _flux2_gguf_mapped_shapes(
            {
                "x": ("t", (4, 4), 0, 1, (0, 2), "fused"),
                "y": ("t", (4, 4), 0, 1, None, "fused"),
            }
        )


def test_flux2_gguf_key_map_consumes_each_raw_slice_pair_exactly_once() -> None:
    """WP3 QA item 2a: set-based grouping hid duplicated slices and double mappings."""

    with pytest.raises(ValueError, match="more than once"):
        _flux2_gguf_mapped_shapes(
            {
                "a.q": ("t", (12, 4), 0, 1, (0, 3), "fused"),
                "a.q_copy": ("t", (12, 4), 0, 1, (0, 3), "fused"),
                "a.k": ("t", (12, 4), 0, 1, (1, 3), "fused"),
                "a.v": ("t", (12, 4), 0, 1, (2, 3), "fused"),
            }
        )
    with pytest.raises(ValueError, match="more than once"):
        _flux2_gguf_mapped_shapes(
            {
                "b": ("t", (5,), 0, 1, None, "plain"),
                "b_alias": ("t", (5,), 0, 1, None, "plain"),
            }
        )


@pytest.mark.parametrize(
    "error",
    [IndexError("index"), KeyError("key"), struct.error("struct"), NotImplementedError("qtype")],
)
def test_gguf_header_parser_errors_are_unsupported_runtime(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch, error: BaseException
) -> None:
    """WP3 QA item 2b: a corrupt header never escapes as a raw parser exception."""

    class RaisingReader:
        def __init__(self, _path: str) -> None:
            raise error

    real_import = importlib.import_module
    monkeypatch.setattr(
        flux2_editor_module.importlib,
        "import_module",
        lambda name: (
            SimpleNamespace(GGUFReader=RaisingReader) if name == "gguf" else real_import(name)
        ),
    )
    with pytest.raises(LocalEditorError, match="header") as caught:
        _gguf_tensor_names(project_tmp / "corrupt.gguf")
    assert caught.value.code == "unsupported_runtime"


def test_gguf_tensor_names_reads_a_real_header(project_tmp: Path) -> None:
    gguf = pytest.importorskip("gguf")
    numpy = pytest.importorskip("numpy")
    path = project_tmp / "tiny.gguf"
    writer = gguf.GGUFWriter(str(path), "flux")
    writer.add_tensor("time_in.in_layer.weight", numpy.zeros((2, 2), dtype=numpy.float32))
    writer.add_tensor("final_layer.linear.weight", numpy.zeros((3,), dtype=numpy.float32))
    writer.write_header_to_file()
    writer.write_kv_data_to_file()
    writer.write_tensors_to_file()
    writer.close()

    assert _gguf_tensor_names(path) == frozenset(
        {"time_in.in_layer.weight", "final_layer.linear.weight"}
    )
    with pytest.raises(LocalEditorError, match="header") as caught:
        _gguf_tensor_names(project_tmp / "missing.gguf")
    assert caught.value.code == "unsupported_runtime"


class FakeGenerator:
    def __init__(self, *, device: str) -> None:
        self.device = device
        self.seed: int | None = None

    def manual_seed(self, seed: int) -> FakeGenerator:
        self.seed = seed
        return self


class FakeFluxTokenizer:
    """Qwen3 chat template stand-in: one token per whitespace-separated word."""

    def __init__(self) -> None:
        self.template_calls: list[dict[str, object]] = []

    def apply_chat_template(self, messages, **kwargs):
        self.template_calls.append({"messages": messages, **kwargs})
        content = messages[0]["content"]
        return (
            f"<|im_start|>user\n{content}<|im_end|>\n<|im_start|>assistant\n<think>\n\n</think>\n\n"
        )

    def __call__(self, text, *, truncation):
        assert truncation is False
        return {"input_ids": list(range(len(text.split())))}


# The fake template adds five whitespace-separated words around the prompt.
FAKE_TEMPLATE_WORDS = 5


class NativePipeline:
    def __init__(self) -> None:
        self.calls: list[dict[str, object]] = []
        self.tokenizer = FakeFluxTokenizer()
        self.transformer = FakeTransformer()
        self.scheduler = FakeScheduler()
        self.mask_blend_finite = True
        self.raise_error: BaseException | None = None
        self.result_images: object = "default"

    def __call__(
        self,
        *,
        prompt,
        image,
        mask_image,
        height,
        width,
        strength,
        num_inference_steps,
        guidance_scale,
        generator,
        num_images_per_prompt,
        output_type,
        return_dict,
        callback_on_step_end,
        callback_on_step_end_tensor_inputs,
        max_sequence_length,
    ):
        if self.raise_error is not None:
            raise self.raise_error
        encode_prompt = getattr(self, "encode_prompt", None)
        if callable(encode_prompt):
            encode_prompt()
        self.transformer.emit()
        self.scheduler.step(FakeTensor(finite=self.scheduler.step_finite))
        self.scheduler.scale_noise(FakeTensor(finite=self.scheduler.scale_noise_finite))
        callback_on_step_end(self, 0, 0, {"latents": FakeTensor(finite=self.mask_blend_finite)})
        self.calls.append(
            {
                "prompt": prompt,
                "image": image,
                "mask_image": mask_image,
                "height": height,
                "width": width,
                "strength": strength,
                "num_inference_steps": num_inference_steps,
                "guidance_scale": guidance_scale,
                "generator": generator,
                "num_images_per_prompt": num_images_per_prompt,
                "output_type": output_type,
                "return_dict": return_dict,
                "callback_on_step_end": callback_on_step_end,
                "callback_on_step_end_tensor_inputs": callback_on_step_end_tensor_inputs,
                "max_sequence_length": max_sequence_length,
            }
        )
        images = (
            [Image.new("RGB", (width, height), (7, 8, 9)) for _ in prompt]
            if self.result_images == "default"
            else self.result_images
        )
        return SimpleNamespace(images=images)


class MissingStrengthPipeline:
    def __init__(self) -> None:
        self.called = False

    def __call__(self, *, prompt, image, mask_image):
        self.called = True


class FakeTensor:
    def __init__(self, *, finite: bool) -> None:
        self.finite = finite


class FakeFiniteResult:
    def __init__(self, value: bool) -> None:
        self.value = value

    def all(self) -> FakeFiniteResult:
        return self

    def item(self) -> bool:
        return self.value


class FakeHookHandle:
    def __init__(self) -> None:
        self.removed = False

    def remove(self) -> None:
        self.removed = True


class FakeTransformer:
    def __init__(self) -> None:
        self.output_finite = True
        self.hook = None
        self.handle = FakeHookHandle()

    def register_forward_hook(self, hook) -> FakeHookHandle:
        self.hook = hook
        return self.handle

    def emit(self) -> None:
        assert self.hook is not None
        self.hook(self, (), (FakeTensor(finite=self.output_finite),))


class FakeScheduler:
    def __init__(self) -> None:
        self.step_finite = True
        self.scale_noise_finite = True

    def step(self, value):
        return (value,)

    def scale_noise(self, value):
        return value


class NonFinitePromptPipeline(NativePipeline):
    def encode_prompt(self) -> FakeTensor:
        return FakeTensor(finite=False)


def flux_capabilities() -> EditorCapabilities:
    base = sdxl_capabilities().model_dump(mode="python")
    binding = CapabilityEvidenceBinding(
        evidence_id="flux-evidence",
        report_sha256="f" * 64,
        backend_id=FLUX2_BACKEND_ID,
        model_revision=FLUX2_KLEIN_REVISION,
        runtime_revision=FLUX2_RUNTIME_REVISION,
    )
    base.update(
        capability_id="flux-capability",
        backend_id=FLUX2_BACKEND_ID,
        provider_id="weellm_diffusers",
        model_id=FLUX2_MODEL_ID,
        model_revision=FLUX2_KLEIN_REVISION,
        runtime_revision=FLUX2_RUNTIME_REVISION,
        mask_execution_evidence=MaskExecutionEvidence(
            binding=binding,
            convention="white pixels identify editable source pixels",
            empty_full_partial_tested=True,
            source_canvas_tested=True,
        ),
        concurrency_mode=ConcurrencyMode.MICRO_BATCH,
        max_concurrent_requests=2,
        concurrency_evidence=ConcurrencyEvidence(
            binding=binding,
            mode=ConcurrencyMode.MICRO_BATCH,
            observed_concurrent_requests=2,
        ),
        pixel_exact_evidence=None,
        flux_prompt_contract=fake_contract(),
        flux_prompt_projections=("flux_correction_compact_v1", "flux_reference_compact_v1"),
    )
    return EditorCapabilities.model_validate(base)


def backend_config(root: Path) -> Flux2BackendConfig:
    base = root / "models" / "editors" / "flux-fixture"
    components = base / "components"
    transformer = base / "transformer" / "flux.gguf"
    text_encoder = base / "text-encoder" / "qwen.gguf"
    components.mkdir(parents=True)
    transformer.parent.mkdir(parents=True)
    text_encoder.parent.mkdir(parents=True)
    transformer.write_bytes(b"fixture")
    text_encoder.write_bytes(b"fixture")
    return make_flux2_backend_config(
        allow_tf32=False,
        prompt_max_tokens=512,
        project_root=root,
        component_snapshot_path=components,
        transformer_gguf_path=transformer,
        text_encoder_gguf_path=text_encoder,
        device="cuda",
        dtype="bfloat16",
        gpu_id=0,
        source_min_side=16,
        source_max_side=64,
        source_max_pixels=4096,
        source_size_multiple=16,
        inference_steps=4,
        guidance_scale=8.0,
        strength=0.8,
        max_output_bytes=1_000_000,
        enable_vae_tiling=True,
        enable_vae_slicing=True,
        prefetch=True,
        cache_to_ram=False,
        # The budget excludes the reserve (B3): WeeLLM streams 1.25 GiB.
        vram_budget_bytes=5 << 28,
        vram_reserve_bytes=1 << 28,
        ram_budget_bytes=4 << 30,
    )


def test_native_pipeline_receives_exact_mask_strength_and_batch(project_tmp: Path) -> None:
    pipeline = NativePipeline()
    torch = SimpleNamespace(
        backends=fake_precision_backends(),
        Generator=FakeGenerator,
        Tensor=FakeTensor,
        isfinite=lambda tensor: FakeFiniteResult(tensor.finite),
        cuda=SimpleNamespace(empty_cache=lambda: None),
    )
    backend = Flux2KleinNativeMaskBackend(
        backend_config(project_tmp), pipeline_loader=lambda _config: (pipeline, torch)
    )
    requests = (
        make_request(
            "flux-1",
            active_capabilities=flux_capabilities(),
            source_bytes=png(16, 16, color=(1, 2, 3)),
            mask_bytes=png(16, 16, color=255),
        ),
        make_request(
            "flux-2",
            active_capabilities=flux_capabilities(),
            source_bytes=png(16, 16, color=(4, 5, 6)),
            mask_bytes=png(16, 16, color=0),
        ),
    )

    results = backend.edit_batch(tuple(EditorWorkItem(request) for request in requests))

    assert len(pipeline.calls) == 1
    call = pipeline.calls[0]
    assert call["strength"] == 0.8
    assert call["callback_on_step_end_tensor_inputs"] == ["latents"]
    assert [mask.getpixel((0, 0)) for mask in call["mask_image"]] == [255, 0]
    assert all(result.provenance.client_postprocessing == "none" for result in results)
    assert all(result.provenance.raw_candidate_retained for result in results)
    # 0.8 at 4 steps is inert: the whole schedule runs from pure noise.
    for result in results:
        schedule = result.provenance.denoise_schedule
        assert schedule is not None
        assert (schedule.requested_strength, schedule.inference_steps) == (0.8, 4)
        assert (schedule.start_step, schedule.executed_steps) == (0, 4)
        assert schedule.effective_strength == 1.0


def test_denoise_schedule_follows_a_non_default_strength_override(project_tmp: Path) -> None:
    pipeline = NativePipeline()
    backend = Flux2KleinNativeMaskBackend(
        backend_config(project_tmp), pipeline_loader=lambda _config: (pipeline, _flux_torch())
    )
    item = Flux2RawInferenceItem(
        prompt="change the masked region",
        source=Image.new("RGB", (16, 16), (1, 2, 3)),
        mask=Image.new("L", (16, 16), 255),
        seed=1,
        strength=0.5,
    )

    backend.infer_raw_batch((item,))

    assert pipeline.calls[0]["strength"] == 0.5
    schedule = backend._denoise_schedule
    assert schedule is not None
    assert (schedule.start_step, schedule.executed_steps) == (2, 2)
    assert schedule.effective_strength == 0.5


def test_object_fit_changes_only_the_mask_the_pipeline_receives(project_tmp: Path) -> None:
    """R3-OBJECT-FIT: off sends today's silhouette, on the fitted mask; prompt and source equal."""

    from image_correction.config import ObjectFitSettings
    from image_correction.masking import validate_mask_png
    from image_correction.object_fit import fit_object

    def mask_bytes(box: tuple[int, int, int, int]) -> bytes:
        image = Image.new("L", (16, 16), 0)
        image.paste(255, box)
        output = io.BytesIO()
        image.save(output, format="PNG")
        return output.getvalue()

    original = validate_mask_png(mask_bytes((6, 6, 10, 10)), width=16, height=16)
    fitted = fit_object(
        original,
        region_id="r-obj",
        settings=ObjectFitSettings(
            enabled=True, factor=1.5, per_side_cap_px=None, keep_aspect=False
        ),
        allowed_png=None,
        host_png=None,
        protected_png=None,
        others_png=None,
    ).mask
    assert fitted.png != original.png
    pipeline = NativePipeline()
    torch = SimpleNamespace(
        backends=fake_precision_backends(),
        Generator=FakeGenerator,
        Tensor=FakeTensor,
        isfinite=lambda tensor: FakeFiniteResult(tensor.finite),
        cuda=SimpleNamespace(empty_cache=lambda: None),
    )
    backend = Flux2KleinNativeMaskBackend(
        backend_config(project_tmp), pipeline_loader=lambda _config: (pipeline, torch)
    )
    requests = tuple(
        make_request(
            "flux-1",
            active_capabilities=flux_capabilities(),
            source_bytes=png(16, 16, color=(1, 2, 3)),
            mask_bytes=mask.png,
        )
        for mask in (original, fitted)
    )

    backend.edit_batch(tuple(EditorWorkItem(request) for request in requests))

    (call,) = pipeline.calls
    off_mask, on_mask = call["mask_image"]
    assert off_mask.tobytes() == Image.open(io.BytesIO(original.png)).convert("L").tobytes()
    assert on_mask.tobytes() == Image.open(io.BytesIO(fitted.png)).convert("L").tobytes()
    assert off_mask.tobytes() != on_mask.tobytes()
    assert call["prompt"][0] == call["prompt"][1]
    assert call["image"][0].tobytes() == call["image"][1].tobytes()
    assert (call["height"], call["width"]) == (16, 16)
    backend.unload()


def test_backend_rejects_second_call_before_reusing_weellm_pipeline(project_tmp: Path) -> None:
    pipeline = NativePipeline()
    torch = SimpleNamespace(
        backends=fake_precision_backends(),
        Generator=FakeGenerator,
        Tensor=FakeTensor,
        isfinite=lambda tensor: FakeFiniteResult(tensor.finite),
        cuda=SimpleNamespace(empty_cache=lambda: None),
    )
    backend = Flux2KleinNativeMaskBackend(
        backend_config(project_tmp), pipeline_loader=lambda _config: (pipeline, torch)
    )
    item = Flux2RawInferenceItem(
        prompt="change the masked region",
        source=Image.new("RGB", (16, 16), (1, 2, 3)),
        mask=Image.new("L", (16, 16), 255),
        seed=1,
    )

    backend.infer_raw_batch((item,))
    with pytest.raises(LocalEditorError) as caught:
        backend.infer_raw_batch((item,))

    assert caught.value.code == "lifecycle_reuse_unsupported"
    assert len(pipeline.calls) == 1
    handle = pipeline.transformer.handle
    backend.unload()
    assert handle.removed


def _flux_torch() -> SimpleNamespace:
    return SimpleNamespace(
        backends=fake_precision_backends(),
        Generator=FakeGenerator,
        Tensor=FakeTensor,
        isfinite=lambda tensor: FakeFiniteResult(tensor.finite),
        cuda=SimpleNamespace(empty_cache=lambda: None),
    )


def _flux_item(prompt: str) -> Flux2RawInferenceItem:
    return Flux2RawInferenceItem(
        prompt=prompt,
        source=Image.new("RGB", (16, 16), (1, 2, 3)),
        mask=Image.new("L", (16, 16), 255),
        seed=1,
    )


def test_prompt_over_the_encoder_limit_is_refused_instead_of_truncated(
    project_tmp: Path,
) -> None:
    """QA P2-2: the pinned pipeline would truncate at 512 tokens without a word."""

    words = FAKE_PROMPT_BUDGET - FAKE_TEMPLATE_WORDS
    over = NativePipeline()
    backend = Flux2KleinNativeMaskBackend(
        backend_config(project_tmp), pipeline_loader=lambda _config: (over, _flux_torch())
    )
    with pytest.raises(LocalEditorError) as caught:
        backend.infer_raw_batch((_flux_item("w " * words), _flux_item("w " * (words + 1))))
    assert caught.value.code == "prompt_too_long"
    # Refused before the call: the single-use core is not consumed.
    assert over.calls == [] and backend._inference_consumed is False
    assert over.tokenizer.template_calls[0] == {
        "messages": [{"role": "user", "content": "w " * words}],
        "tokenize": False,
        "add_generation_prompt": True,
        "enable_thinking": False,
    }
    exact = NativePipeline()
    accepted = Flux2KleinNativeMaskBackend(
        replace(backend_config(project_tmp / "exact"), max_prompt_characters=2_048),
        pipeline_loader=lambda _config: (exact, _flux_torch()),
    )
    accepted.infer_raw_batch((_flux_item("w " * words),))
    assert exact.calls[0]["max_sequence_length"] == FAKE_PROMPT_BUDGET


def test_prompt_limit_needs_a_usable_tokenizer(project_tmp: Path) -> None:
    missing = NativePipeline()
    missing.tokenizer = None  # type: ignore[assignment]
    backend = Flux2KleinNativeMaskBackend(
        backend_config(project_tmp), pipeline_loader=lambda _config: (missing, _flux_torch())
    )
    with pytest.raises(LocalEditorError) as caught:
        backend.infer_raw_batch((_flux_item("change"),))
    assert caught.value.code == "setup_required" and missing.calls == []

    class NoText(FakeFluxTokenizer):
        def apply_chat_template(self, messages, **kwargs):
            return [1, 2, 3]

    with pytest.raises(LocalEditorError) as caught:
        require_prompts_within_encoder_limit(
            SimpleNamespace(tokenizer=NoText()), ["x"], limit=FAKE_PROMPT_BUDGET
        )
    assert caught.value.code == "setup_required"


_PINNED_FLUX_TOKENIZER = (
    Path(__file__).resolve().parents[2]
    / "models"
    / "editors"
    / "flux2-klein-native-mask"
    / "components"
    / "tokenizer"
)


def test_prompt_limit_boundary_matches_the_pinned_flux_tokenizer() -> None:
    """The count equals what the pinned pipeline tokenizes before it would truncate."""

    if not (_PINNED_FLUX_TOKENIZER / "tokenizer.json").is_file():
        pytest.skip("pinned FLUX.2 Klein tokenizer files are not present locally")
    transformers = pytest.importorskip("transformers")
    tokenizer = transformers.AutoTokenizer.from_pretrained(
        str(_PINNED_FLUX_TOKENIZER), local_files_only=True, trust_remote_code=False
    )
    pipeline = SimpleNamespace(tokenizer=tokenizer)

    def templated_count(prompt: str) -> int:
        text = tokenizer.apply_chat_template(
            [{"role": "user", "content": prompt}],
            tokenize=False,
            add_generation_prompt=True,
            enable_thinking=False,
        )
        return len(tokenizer(text, truncation=False)["input_ids"])

    overhead = templated_count("")
    words = " word" * (FAKE_PROMPT_BUDGET - overhead)
    at_limit = "word" + words[: -len(" word")]
    assert templated_count(at_limit) == FAKE_PROMPT_BUDGET
    require_prompts_within_encoder_limit(pipeline, [at_limit], limit=FAKE_PROMPT_BUDGET)
    with pytest.raises(LocalEditorError) as caught:
        require_prompts_within_encoder_limit(
            pipeline, [at_limit + " word"], limit=FAKE_PROMPT_BUDGET
        )
    assert caught.value.code == "prompt_too_long"
    # The pinned pipeline's own truncating call would have kept exactly 512 tokens.
    truncated = tokenizer(
        tokenizer.apply_chat_template(
            [{"role": "user", "content": at_limit + " word"}],
            tokenize=False,
            add_generation_prompt=True,
            enable_thinking=False,
        ),
        truncation=True,
        max_length=FAKE_PROMPT_BUDGET,
    )["input_ids"]
    assert len(truncated) == FAKE_PROMPT_BUDGET


def test_non_finite_prompt_is_rejected_with_redacted_stage_code(project_tmp: Path) -> None:
    pipeline = NonFinitePromptPipeline()
    torch = SimpleNamespace(
        backends=fake_precision_backends(),
        Generator=FakeGenerator,
        Tensor=FakeTensor,
        isfinite=lambda tensor: FakeFiniteResult(tensor.finite),
        cuda=SimpleNamespace(empty_cache=lambda: None),
    )
    backend = Flux2KleinNativeMaskBackend(
        backend_config(project_tmp), pipeline_loader=lambda _config: (pipeline, torch)
    )
    item = Flux2RawInferenceItem(
        prompt="change the masked region",
        source=Image.new("RGB", (16, 16), (1, 2, 3)),
        mask=Image.new("L", (16, 16), 255),
        seed=1,
    )

    with pytest.raises(LocalEditorError) as caught:
        backend.infer_raw_batch((item,))

    assert caught.value.code == "flux_non_finite_prompt"
    assert "non-finite" in str(caught.value)


def test_non_finite_mask_blend_is_rejected_before_image_postprocessing(
    project_tmp: Path,
) -> None:
    pipeline = NativePipeline()
    pipeline.mask_blend_finite = False
    torch = SimpleNamespace(
        backends=fake_precision_backends(),
        Generator=FakeGenerator,
        Tensor=FakeTensor,
        isfinite=lambda tensor: FakeFiniteResult(tensor.finite),
        cuda=SimpleNamespace(empty_cache=lambda: None),
    )
    backend = Flux2KleinNativeMaskBackend(
        backend_config(project_tmp), pipeline_loader=lambda _config: (pipeline, torch)
    )
    item = Flux2RawInferenceItem(
        prompt="change the masked region",
        source=Image.new("RGB", (16, 16), (1, 2, 3)),
        mask=Image.new("L", (16, 16), 255),
        seed=1,
    )

    with pytest.raises(LocalEditorError) as caught:
        backend.infer_raw_batch((item,))

    assert caught.value.code == "flux_non_finite_mask_blend"
    assert not pipeline.calls


@pytest.mark.parametrize(
    ("component", "finite_attribute", "expected_code"),
    [
        (
            "transformer",
            "output_finite",
            "flux_non_finite_transformer",
        ),
        (
            "scheduler",
            "step_finite",
            "flux_non_finite_scheduler_step",
        ),
        (
            "scheduler",
            "scale_noise_finite",
            "flux_non_finite_scheduler_scale_noise",
        ),
    ],
)
def test_non_finite_compute_stage_is_reported_before_mask_blend(
    project_tmp: Path,
    component: str,
    finite_attribute: str,
    expected_code: str,
) -> None:
    pipeline = NativePipeline()
    setattr(getattr(pipeline, component), finite_attribute, False)
    torch = SimpleNamespace(
        backends=fake_precision_backends(),
        Generator=FakeGenerator,
        Tensor=FakeTensor,
        isfinite=lambda tensor: FakeFiniteResult(tensor.finite),
        cuda=SimpleNamespace(empty_cache=lambda: None),
    )
    backend = Flux2KleinNativeMaskBackend(
        backend_config(project_tmp), pipeline_loader=lambda _config: (pipeline, torch)
    )
    item = Flux2RawInferenceItem(
        prompt="change the masked region",
        source=Image.new("RGB", (16, 16), (1, 2, 3)),
        mask=Image.new("L", (16, 16), 255),
        seed=1,
    )

    with pytest.raises(LocalEditorError) as caught:
        backend.infer_raw_batch((item,))

    assert caught.value.code == expected_code
    assert not pipeline.calls


def test_missing_strength_is_rejected_before_compute(project_tmp: Path) -> None:
    pipeline = MissingStrengthPipeline()
    torch = SimpleNamespace(
        backends=fake_precision_backends(),
        Generator=FakeGenerator,
        cuda=SimpleNamespace(empty_cache=lambda: None),
    )
    backend = Flux2KleinNativeMaskBackend(
        backend_config(project_tmp), pipeline_loader=lambda _config: (pipeline, torch)
    )
    request = make_request(
        "flux-unsupported",
        active_capabilities=flux_capabilities(),
        source_bytes=png(16, 16, color=(1, 2, 3)),
        mask_bytes=png(16, 16, color=255),
    )

    with pytest.raises(LocalEditorError, match="lacks native mask or strength") as caught:
        backend.edit_batch((EditorWorkItem(request),))

    assert caught.value.code == "unsupported_runtime"
    assert not pipeline.called


def test_nonbinary_mask_and_implicit_resize_geometry_fail_closed(project_tmp: Path) -> None:
    pipeline = NativePipeline()
    torch = SimpleNamespace(
        backends=fake_precision_backends(),
        Generator=FakeGenerator,
        cuda=SimpleNamespace(empty_cache=lambda: None),
    )
    backend = Flux2KleinNativeMaskBackend(
        backend_config(project_tmp), pipeline_loader=lambda _config: (pipeline, torch)
    )
    nonbinary = make_request(
        "flux-nonbinary",
        active_capabilities=flux_capabilities(),
        source_bytes=png(16, 16, color=(1, 2, 3)),
        mask_bytes=png(16, 16, color=127),
    )
    bad_geometry = make_request(
        "flux-resize",
        active_capabilities=flux_capabilities(),
        source_bytes=png(24, 16, color=(1, 2, 3)),
        mask_bytes=png(24, 16, color=255),
    )

    with pytest.raises(LocalEditorError) as nonbinary_error:
        backend.edit_batch((EditorWorkItem(nonbinary),))
    with pytest.raises(LocalEditorError) as geometry_error:
        backend.edit_batch((EditorWorkItem(bad_geometry),))

    assert nonbinary_error.value.code == "invalid_mask"
    assert geometry_error.value.code == "invalid_image"
    assert not pipeline.calls


def test_pixel_exact_capability_is_rejected(project_tmp: Path) -> None:
    capabilities = flux_capabilities()
    fake_pixel_exact = sdxl_capabilities().pixel_exact_evidence
    assert fake_pixel_exact is None
    request = make_request(
        "flux-pixel-exact",
        active_capabilities=capabilities,
        source_bytes=png(16, 16, color=(1, 2, 3)),
        mask_bytes=png(16, 16, color=255),
    )
    backend = Flux2KleinNativeMaskBackend(
        backend_config(project_tmp), pipeline_loader=lambda _config: (NativePipeline(), object())
    )
    assert request.capabilities.supports_pixel_exact is False
    assert backend.compatibility_key(request).backend_id == FLUX2_BACKEND_ID


def test_backend_rejects_the_retired_private_evaluation_capability_identity(
    project_tmp: Path,
) -> None:
    backend = Flux2KleinNativeMaskBackend(
        backend_config(project_tmp), pipeline_loader=lambda _config: (NativePipeline(), object())
    )
    request = make_request(
        "flux-retired-private-identity",
        active_capabilities=flux_capabilities(),
        source_bytes=png(16, 16, color=(1, 2, 3)),
        mask_bytes=png(16, 16, color=255),
    )
    assert backend.compatibility_key(request).capability_id == request.capabilities.capability_id
    payload = flux_capabilities().model_dump(mode="python")
    payload["provider_id"] = "weellm_diffusers_private_evaluation"
    retired = request.model_copy(
        update={"capabilities": EditorCapabilities.model_validate(payload)}
    )
    with pytest.raises(LocalEditorError, match="exceeds backend capabilities"):
        backend.compatibility_key(retired)


def test_config_types_cache_to_ram_and_rejects_external_artifact_escape(
    project_tmp: Path,
) -> None:
    config = backend_config(project_tmp)
    # Decision 369 (Q4): true is a profile choice the loader bounds by the RAM budget.
    assert replace(config, cache_to_ram=True).cache_to_ram is True
    with pytest.raises(ValueError, match="cache policy"):
        replace(config, cache_to_ram=1)
    outside = project_tmp.parent / "outside.gguf"
    outside.write_bytes(b"outside")
    with pytest.raises(ValueError):
        replace(config, transformer_gguf_path=outside)


def test_unload_closes_weellm_prefetch_state_and_releases_cached_blocks(
    project_tmp: Path,
) -> None:
    events: list[str] = []
    future = SimpleNamespace(cancel=lambda: events.append("cancel"))
    executor = SimpleNamespace(shutdown=lambda **kwargs: events.append(f"shutdown:{kwargs}"))
    handle = SimpleNamespace(remove=lambda: events.append("remove"))
    streamer = SimpleNamespace(
        _prefetch_futures={0: future},
        _executor=executor,
        _hook_handles=[handle],
        release_cached_blocks=lambda: events.append("release"),
    )
    pipeline = NativePipeline()
    pipeline.transformer = SimpleNamespace(_weellm_streamer=streamer)
    torch = SimpleNamespace(cuda=SimpleNamespace(empty_cache=lambda: events.append("empty")))
    backend = Flux2KleinNativeMaskBackend(backend_config(project_tmp))
    backend._pipeline = pipeline
    backend._torch = torch

    backend.unload()

    assert events == [
        "cancel",
        "shutdown:{'wait': True, 'cancel_futures': True}",
        "remove",
        "release",
        "empty",
    ]
    assert not backend.loaded


@pytest.mark.parametrize(
    ("field_name", "value", "message"),
    [
        ("device", "cpu", "device or dtype"),
        ("dtype", "float16", "compute dtype"),
        ("gpu_id", -1, "GPU ID"),
        ("inference_steps", 0, "integer settings"),
        ("source_size_multiple", 8, "geometry"),
        ("guidance_scale", float("nan"), "finite"),
        ("strength", 1.0, "strength"),
        ("enable_vae_tiling", 1, "booleans"),
    ],
)
def test_flux_config_rejects_invalid_compute_and_geometry_values(
    project_tmp: Path,
    field_name: str,
    value: object,
    message: str,
) -> None:
    config = backend_config(project_tmp)

    with pytest.raises(ValueError, match=message):
        replace(config, **{field_name: value})


def test_flux_config_rejects_non_directory_components_and_non_gguf_weights(
    project_tmp: Path,
) -> None:
    config = backend_config(project_tmp)
    component_file = config.component_snapshot_path.parent / "component-file"
    component_file.write_bytes(b"fixture")
    wrong_extension = config.transformer_gguf_path.with_suffix(".bin")
    wrong_extension.write_bytes(b"fixture")

    with pytest.raises(ValueError, match="must be a directory"):
        replace(config, component_snapshot_path=component_file)
    with pytest.raises(ValueError, match="GGUF artifact"):
        replace(config, transformer_gguf_path=wrong_extension)


def test_flux_config_binds_reference_enablement_to_a_positive_hard_limit(
    project_tmp: Path,
) -> None:
    config = backend_config(project_tmp)
    enabled = replace(
        config,
        reference_evaluation_enabled=True,
        reference_size_policy="one_size",
        reference_hard_limit=3,
        reference_soft_limit=1,
        max_total_reference_pixels=4_096,
    )
    assert enabled.reference_hard_limit == 3
    for update in (
        {"reference_evaluation_enabled": True, "reference_hard_limit": 0},
        {"reference_evaluation_enabled": False, "reference_hard_limit": 1},
        # R3-ADD-OPTIONS: the worker bound is the documented Klein limit 4; the
        # operator's lower ceiling is enforced at profile load.
        {"reference_evaluation_enabled": True, "reference_hard_limit": 5},
    ):
        with pytest.raises(ValueError, match="reference evaluation policy"):
            replace(config, **update)


def test_empty_incompatible_and_expired_batches_fail_before_compute(project_tmp: Path) -> None:
    backend = Flux2KleinNativeMaskBackend(backend_config(project_tmp))
    with pytest.raises(LocalEditorError) as empty_edit:
        backend.edit_batch(())
    with pytest.raises(LocalEditorError) as empty_raw:
        backend.infer_raw_batch(())
    assert empty_edit.value.code == empty_raw.value.code == "invalid_request"

    first = make_request(
        "flux-first",
        active_capabilities=flux_capabilities(),
        source_bytes=png(16, 16),
        mask_bytes=png(16, 16, color=255),
    )
    second = make_request(
        "flux-second",
        active_capabilities=flux_capabilities(),
        source_bytes=png(32, 16),
        mask_bytes=png(32, 16, color=255),
    )
    with pytest.raises(LocalEditorError) as incompatible:
        backend.edit_batch((EditorWorkItem(first), EditorWorkItem(second)))
    with pytest.raises(LocalEditorError) as expired:
        backend.edit_batch((EditorWorkItem(first, time.monotonic() - 1),))
    assert incompatible.value.code == "incompatible_batch"
    assert expired.value.code == "deadline_exceeded"


@pytest.mark.parametrize(
    "item",
    [
        Flux2RawInferenceItem("", Image.new("RGB", (16, 16)), Image.new("L", (16, 16)), 1),
        Flux2RawInferenceItem("x", Image.new("L", (16, 16)), Image.new("L", (16, 16)), 1),
        Flux2RawInferenceItem("x", Image.new("RGB", (16, 16)), Image.new("RGB", (16, 16)), 1),
        Flux2RawInferenceItem("x", Image.new("RGB", (16, 16)), Image.new("L", (8, 8)), 1),
        Flux2RawInferenceItem("x", Image.new("RGB", (16, 16)), Image.new("L", (16, 16), 1), 1),
        Flux2RawInferenceItem("x", Image.new("RGB", (16, 16)), Image.new("L", (16, 16)), -1),
    ],
)
def test_raw_item_validation_rejects_invalid_prompt_image_mask_and_seed(
    project_tmp: Path,
    item: Flux2RawInferenceItem,
) -> None:
    backend = Flux2KleinNativeMaskBackend(backend_config(project_tmp))

    with pytest.raises(LocalEditorError) as caught:
        backend.infer_raw_batch((item,))

    assert caught.value.code == "invalid_image"


@pytest.mark.parametrize(
    ("failure", "expected_code"),
    [
        (RuntimeError("private"), "runtime_failed"),
        (MemoryError("out of memory"), "out_of_memory"),
    ],
)
def test_pipeline_runtime_failures_are_redacted(
    project_tmp: Path,
    failure: BaseException,
    expected_code: str,
) -> None:
    pipeline = NativePipeline()
    pipeline.raise_error = failure
    torch = SimpleNamespace(
        backends=fake_precision_backends(),
        Generator=FakeGenerator,
        Tensor=FakeTensor,
        isfinite=lambda tensor: FakeFiniteResult(tensor.finite),
        cuda=SimpleNamespace(empty_cache=lambda: None, OutOfMemoryError=MemoryError),
    )
    backend = Flux2KleinNativeMaskBackend(
        backend_config(project_tmp), pipeline_loader=lambda _config: (pipeline, torch)
    )
    item = Flux2RawInferenceItem(
        "change",
        Image.new("RGB", (16, 16)),
        Image.new("L", (16, 16), 255),
        1,
    )

    with pytest.raises(LocalEditorError) as caught:
        backend.infer_raw_batch((item,))

    assert caught.value.code == expected_code
    assert "private" not in str(caught.value)


@pytest.mark.parametrize(
    ("images", "expected_code"),
    [
        (None, "runtime_failed"),
        ([], "runtime_failed"),
        ([Image.new("RGB", (32, 16))], "invalid_output"),
        ([object()], "invalid_output"),
    ],
)
def test_pipeline_output_batch_and_geometry_are_validated(
    project_tmp: Path,
    images: object,
    expected_code: str,
) -> None:
    pipeline = NativePipeline()
    pipeline.result_images = images
    torch = SimpleNamespace(
        backends=fake_precision_backends(),
        Generator=FakeGenerator,
        Tensor=FakeTensor,
        isfinite=lambda tensor: FakeFiniteResult(tensor.finite),
        cuda=SimpleNamespace(empty_cache=lambda: None),
    )
    backend = Flux2KleinNativeMaskBackend(
        backend_config(project_tmp), pipeline_loader=lambda _config: (pipeline, torch)
    )
    item = Flux2RawInferenceItem(
        "change",
        Image.new("RGB", (16, 16)),
        Image.new("L", (16, 16), 255),
        1,
    )

    with pytest.raises(LocalEditorError) as caught:
        backend.infer_raw_batch((item,))

    assert caught.value.code == expected_code


def test_loader_exception_decode_failure_and_output_limit_fail_closed(project_tmp: Path) -> None:
    config = backend_config(project_tmp)

    def fail_loader(_config):
        raise RuntimeError("private")

    backend = Flux2KleinNativeMaskBackend(config, pipeline_loader=fail_loader)
    item = Flux2RawInferenceItem(
        "change",
        Image.new("RGB", (16, 16)),
        Image.new("L", (16, 16), 255),
        1,
    )
    with pytest.raises(LocalEditorError) as setup:
        backend.infer_raw_batch((item,))
    assert setup.value.code == "setup_required"
    assert "private" not in str(setup.value)

    request = make_request(
        "bad-source",
        active_capabilities=flux_capabilities(),
        source_bytes=png(16, 16),
        mask_bytes=png(16, 16, color=255),
    )
    corrupted_source = request.source.model_copy(update={"data": b"not-an-image"})
    request = request.model_copy(update={"source": corrupted_source})
    with pytest.raises(LocalEditorError) as decode:
        Flux2KleinNativeMaskBackend(config).edit_batch((EditorWorkItem(request),))
    assert decode.value.code == "invalid_image"

    tiny_output = Flux2KleinNativeMaskBackend(replace(config, max_output_bytes=1))
    with pytest.raises(LocalEditorError) as output:
        tiny_output._result(request, Image.new("RGB", (16, 16)))
    assert output.value.code == "output_too_large"


def test_native_signature_and_finite_instrumentation_missing_hooks_fail_closed() -> None:
    with pytest.raises(LocalEditorError) as not_callable:
        _validate_native_inpaint_call(object())
    assert not_callable.value.code == "unsupported_runtime"

    callback = _finite_denoise_callback(SimpleNamespace())
    with pytest.raises(LocalEditorError) as missing_latents:
        callback(None, 0, None, {})
    assert missing_latents.value.code == "flux_non_finite_mask_blend"

    with pytest.raises(LocalEditorError, match="transformer"):
        _install_finite_guards(SimpleNamespace(transformer=object()), SimpleNamespace())
    pipeline = NativePipeline()
    pipeline.scheduler = object()
    with pytest.raises(LocalEditorError, match="scheduler"):
        _install_finite_guards(pipeline, SimpleNamespace())
    pipeline = NativePipeline()
    pipeline.transformer.register_forward_hook = lambda _hook: object()
    with pytest.raises(LocalEditorError, match="hook is invalid"):
        _install_finite_guards(pipeline, SimpleNamespace())


def test_finite_validation_and_hook_cleanup_handle_invalid_optional_objects() -> None:
    torch = SimpleNamespace(
        backends=fake_precision_backends(),
        Tensor=FakeTensor,
        isfinite=lambda _tensor: (_ for _ in ()).throw(TypeError("private")),
    )
    with pytest.raises(LocalEditorError) as caught:
        _require_finite(FakeTensor(finite=True), torch, "prompt")
    assert caught.value.code == "flux_non_finite_prompt"
    with pytest.raises(RuntimeError, match="unknown"):
        _require_finite(None, torch, "unknown")
    with pytest.raises(LocalEditorError) as nested:
        _require_finite(
            SimpleNamespace(sample=FakeTensor(finite=False)),
            SimpleNamespace(
                Tensor=FakeTensor,
                isfinite=lambda tensor: FakeFiniteResult(tensor.finite),
            ),
            "decode",
        )
    assert nested.value.code == "flux_non_finite_decode"
    _remove_finite_hooks(SimpleNamespace())
    _remove_finite_hooks(SimpleNamespace(_image_correction_finite_hook_handles=[object()]))
    _shutdown_streamer(None)


def test_weellm_coverage_metadata_and_provenance_failures_are_redacted() -> None:
    with pytest.raises(LocalEditorError, match="metadata") as caught:
        _verify_flux2_klein_gguf_coverage(
            SimpleNamespace(transformer=object()), Path("fixture.gguf")
        )
    assert "fixture" not in str(caught.value)

    malformed = SimpleNamespace(read_text=lambda _name: "not-json", files=())
    with pytest.raises(LocalEditorError, match="provenance"):
        _verify_weellm_provenance(malformed)
    wrong_revision = FakeDistribution()
    wrong_revision.read_text = lambda _name: json.dumps(  # type: ignore[method-assign]
        {"url": "https://github.com/Jit-Roy/WeeLLM.git", "vcs_info": {"vcs": "git"}}
    )
    with pytest.raises(LocalEditorError, match="revision"):
        _verify_weellm_provenance(wrong_revision)  # type: ignore[arg-type]


def test_local_component_policy_rejects_code_invalid_json_and_remote_auto_map(
    project_tmp: Path,
) -> None:
    snapshot = project_tmp / "snapshot"
    snapshot.mkdir()
    (snapshot / "remote.py").write_text("pass", encoding="utf-8")
    with pytest.raises(LocalEditorError, match="Remote model code"):
        _verify_local_component_policy(snapshot)
    (snapshot / "remote.py").unlink()
    (snapshot / "config.json").write_text("{", encoding="utf-8")
    with pytest.raises(LocalEditorError) as invalid_json:
        _verify_local_component_policy(snapshot)
    assert invalid_json.value.code == "setup_required"
    (snapshot / "config.json").write_text('{"auto_map": {}}', encoding="utf-8")
    with pytest.raises(LocalEditorError, match="Remote model code"):
        _verify_local_component_policy(snapshot)
