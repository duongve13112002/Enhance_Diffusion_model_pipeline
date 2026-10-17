"""CPU guards for the WeeLLM runtime pin (R2 decision 39, R3 user decision 158; N031).

R2 decision 39 moved the pin from ``df785ea5`` to ``de0fa799``; R3 decision 158
moved it to ``f9330d1``. These tests keep one source of truth
(``config.WEELLM_REVISION``) for every WeeLLM label, refuse each superseded commit at
every gate that binds it, pin the triton builds that ``f9330d1`` declares, keep the
loaders' WeeLLM keyword sets free of the LoRA download path, and fail when a tracked
profile still names an old commit.
"""

from __future__ import annotations

import importlib.metadata
import importlib.util
import re
from pathlib import Path
from typing import Any, get_args

import pytest
import yaml
from packaging.requirements import Requirement
from packaging.version import Version
from pydantic import ValidationError
from test_flux2_editor import FakeDistribution, _PinnedLoaderFixture, backend_config
from test_openai_images_editor import config as images_config
from test_openai_images_editor import evidence as images_evidence
from test_qwen21_editor import _pinned_modules, qwen_config

import image_correction.flux2_editor as flux2_editor
import image_correction.qwen21_artifacts as qwen21_artifacts
import image_correction.qwen21_editor as qwen21_editor
from image_correction.config import (
    WEELLM_REVISION,
    OpenAIImagesEditorSettings,
    RuntimeSettings,
    load_runtime_settings,
    validate_weellm_runtime_label,
)
from image_correction.editor_model_packages import flux2_klein_gguf_descriptor
from image_correction.flux2_editor import (
    FLUX2_RUNTIME_REVISION,
    Flux2RuntimeRevision,
    _verify_weellm_provenance,
)
from image_correction.local_editor import LocalEditorError
from image_correction.runtime_pins import DIFFUSERS_COMMIT, DIFFUSERS_RUNTIME_LABEL

APPROVED_WEELLM_COMMIT = "f9330d1edf9c93424ba156b278245f153abd6cf7"
# The R2 pin (decision 39) that R3 decision 158 replaced.
R2_WEELLM_COMMIT = "de0fa799329d24448fbdad65fcea57eaa6d653ba"
# Superseded WeeLLM commits: the pre-R2 pin, the R2 WP1 pin that decision 39
# replaced, the N016 planning pin once held by the removed
# ``qwen21_artifacts.QWEN21_WEELLM_REVISION``, and the R2 pin.
SUPERSEDED_WEELLM_COMMITS = (
    "0a60b4d1335d4d79f11bc56d6c17d36be068dc5a",
    "df785ea5ed87b6bc3ef070e528ce1442157b9e35",
    "d833211e8f307282db2147dc2c9a92bf4363bf5b",
    R2_WEELLM_COMMIT,
)
# The superseded commits that were once installed and bound by live evidence.
FORMER_INSTALLED_WEELLM_PINS = (
    SUPERSEDED_WEELLM_COMMITS[0],
    SUPERSEDED_WEELLM_COMMITS[1],
    R2_WEELLM_COMMIT,
)
# Test-only mirror of the triton builds chosen in tasks/R3_WEELLM_PIN_BUMP_TASK.md
# (research row 4b): the 3.8.0 release that torch==2.14.0 requires on Linux.
APPROVED_TRITON_WINDOWS = "3.8.0.post29"
APPROVED_TRITON_LINUX = "3.8.0"
# The exact keywords each pinned loader passes to ``WeeImageToImagePipeline.from_pretrained``
# (research row 3). WeeLLM f9330d1 pops ``lora_weights`` from these keywords and may then
# call ``hf_hub_download``; any keyword outside these sets must fail review first.
FLUX_LOADER_KEYWORDS = frozenset(
    {
        "device",
        "torch_dtype",
        "prefetch",
        "cache_to_ram",
        "transformer_path",
        "text_encoder_path",
        "vram_budget_gb",
        "ram_budget_gb",
        "is_distilled",
    }
)
QWEN_LOADER_KEYWORDS = frozenset(
    {
        "device",
        "torch_dtype",
        "prefetch",
        "cache_to_ram",
        "transformer_path",
        "text_encoder_path",
        "vae_path",
        "vram_budget_gb",
        "ram_budget_gb",
    }
)
_PROJECT_ROOT = Path(__file__).resolve().parents[2]
# Route labels that use the ``weellm:`` prefix without naming exactly the pin. Each
# passes the generic runtime_revision format check, so only the WeeLLM rule refuses it.
REFUSED_WEELLM_ROUTE_LABELS = (
    pytest.param(f"weellm:{R2_WEELLM_COMMIT}", id="old-de0fa799"),
    pytest.param(f"weellm:{SUPERSEDED_WEELLM_COMMITS[1]}", id="old-df785ea5"),
    pytest.param(f"weellm:{SUPERSEDED_WEELLM_COMMITS[0]}", id="old-0a60b4d1"),
    pytest.param(f"weellm:{APPROVED_WEELLM_COMMIT[:12]}", id="short-commit"),
    pytest.param("weellm:", id="empty-commit"),
    pytest.param("weellm:main", id="branch-name"),
    pytest.param(f"weellm:{APPROVED_WEELLM_COMMIT.upper()}", id="uppercase-commit"),
    pytest.param(f"weellm:{APPROVED_WEELLM_COMMIT}:extra", id="trailing-segment"),
    pytest.param(f"WeeLLM:{APPROVED_WEELLM_COMMIT}", id="respelled-prefix"),
)
WEELLM_LABEL_REFUSAL = "names a WeeLLM build other than the approved weellm:" + (
    APPROVED_WEELLM_COMMIT
)


def test_weellm_pin_is_the_decision_158_commit_and_every_label_derives_from_it() -> None:
    assert WEELLM_REVISION == APPROVED_WEELLM_COMMIT
    assert R2_WEELLM_COMMIT[:12] not in FLUX2_RUNTIME_REVISION
    expected_label = f"weellm-0.1.0-{WEELLM_REVISION[:12]}-{DIFFUSERS_RUNTIME_LABEL}"
    assert expected_label == FLUX2_RUNTIME_REVISION
    assert get_args(Flux2RuntimeRevision) == (FLUX2_RUNTIME_REVISION,)
    assert qwen21_editor.QWEN21_RUNTIME_REVISION == FLUX2_RUNTIME_REVISION
    descriptor = flux2_klein_gguf_descriptor(
        component_path="./c", transformer_path="./t.gguf", text_encoder_path="./e.gguf"
    )
    assert descriptor.adapter.runtime_revision == FLUX2_RUNTIME_REVISION


def test_qwen_image_route_has_no_separate_weellm_revision() -> None:
    """The stale N016 constant was removed in WP4; Qwen reuses the one FLUX gate."""

    assert not hasattr(qwen21_artifacts, "QWEN21_WEELLM_REVISION")
    assert qwen21_editor._verify_weellm_provenance is _verify_weellm_provenance
    stale = re.compile("|".join(SUPERSEDED_WEELLM_COMMITS))
    offenders = [
        path.name
        for path in sorted((_PROJECT_ROOT / "src" / "image_correction").rglob("*.py"))
        if stale.search(path.read_text(encoding="utf-8"))
    ]
    assert offenders == []


def test_installed_weellm_distribution_is_the_pinned_git_build() -> None:
    """The local editor runtime must pass the same gate the loaders run.

    CPU CI installs no WeeLLM, so this skips there. The module spec is resolved
    without executing it, because importing WeeLLM imports Torch and Diffusers.
    """

    try:
        distribution = importlib.metadata.distribution("weellm")
    except importlib.metadata.PackageNotFoundError:
        pytest.skip("optional WeeLLM editor runtime is not installed")
    _verify_weellm_provenance(distribution)
    spec = importlib.util.find_spec("weellm")
    assert spec is not None and spec.origin is not None
    expected = Path(str(distribution.locate_file("weellm/__init__.py"))).resolve()
    assert Path(spec.origin).resolve() == expected


def test_private_editor_requirements_install_the_pinned_weellm_commit() -> None:
    """The install profile must build the same commit the provenance gate accepts."""

    text = (_PROJECT_ROOT / "requirements-flux-private-eval.txt").read_text(encoding="utf-8")
    requirement_lines = [
        line.strip()
        for line in text.splitlines()
        if line.strip() and not line.lstrip().startswith("#")
    ]
    weellm_lines = [line for line in requirement_lines if line.split(" ", 1)[0] == "weellm"]
    assert weellm_lines == [f"weellm @ git+https://github.com/Jit-Roy/WeeLLM.git@{WEELLM_REVISION}"]
    assert [old for old in SUPERSEDED_WEELLM_COMMITS if old in text] == []


def test_private_editor_requirements_pin_one_triton_build_per_weellm_platform() -> None:
    """WeeLLM f9330d1 declares ``triton-windows`` on win32 and ``triton`` on linux.

    The ``--no-deps`` install resolves neither, so the profile pins both builds of one
    triton release; ``pip check`` then stays clean on each platform, and no other
    platform (for example macOS) receives a triton build.
    """

    text = (_PROJECT_ROOT / "requirements-flux-private-eval.txt").read_text(encoding="utf-8")
    requirements = [
        Requirement(line.strip())
        for line in text.splitlines()
        if line.strip() and not line.lstrip().startswith(("#", "-"))
    ]
    triton = {item.name: item for item in requirements if item.name.startswith("triton")}
    assert sorted(triton) == ["triton", "triton-windows"]
    assert str(triton["triton-windows"].specifier) == f"=={APPROVED_TRITON_WINDOWS}"
    assert str(triton["triton"].specifier) == f"=={APPROVED_TRITON_LINUX}"
    assert Version(APPROVED_TRITON_WINDOWS).release == Version(APPROVED_TRITON_LINUX).release
    for platform, expected in (("win32", {"triton-windows"}), ("linux", {"triton"})):
        applies = {
            name
            for name, item in triton.items()
            if item.marker is not None and item.marker.evaluate({"sys_platform": platform})
        }
        assert applies == expected, platform
    assert all(
        item.marker is not None and not item.marker.evaluate({"sys_platform": "darwin"})
        for item in triton.values()
    )


def test_flux_loader_passes_weellm_only_the_audited_keywords(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """No ``lora_*`` keyword reaches WeeLLM, so its ``hf_hub_download`` path stays closed."""

    fixture = _PinnedLoaderFixture()
    captured: dict[str, Any] = {}

    class _CapturedCallError(Exception):
        """Raised by the test double after it records the call."""

    class Flux2KleinInpaintPipeline:
        pass

    class WeeImageToImagePipeline:
        @classmethod
        def from_pretrained(cls, path: Path, **kwargs: Any) -> Any:
            captured.update(path=path, kwargs=kwargs)
            raise _CapturedCallError

    diffusers_module: Any = fixture.diffusers
    weellm_module: Any = fixture.weellm
    torch_module: Any = fixture.torch
    diffusers_module.Flux2KleinInpaintPipeline = Flux2KleinInpaintPipeline
    weellm_module.WeeImageToImagePipeline = WeeImageToImagePipeline
    torch_module.bfloat16 = "bf16"
    fixture.install(monkeypatch, diffusers_ok=True)
    # The class-signature check has its own tests; this test stops at the WeeLLM call.
    monkeypatch.setattr(flux2_editor, "_validate_native_inpaint_call", lambda *_a, **_k: None)
    config = backend_config(project_tmp)

    with pytest.raises(_CapturedCallError):
        flux2_editor._load_pinned_weellm_pipeline(config)

    assert captured["path"] == config.component_snapshot_path
    assert set(captured["kwargs"]) == FLUX_LOADER_KEYWORDS
    assert not any(key.startswith("lora") for key in captured["kwargs"])


def test_qwen_image_loader_passes_weellm_only_the_audited_keywords(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """No ``lora_*`` keyword reaches WeeLLM, so its ``hf_hub_download`` path stays closed."""

    events = _pinned_modules(monkeypatch)
    config = qwen_config(
        project_tmp,
        vram_budget_bytes=5 << 30,
        vram_reserve_bytes=1 << 30,
        ram_budget_bytes=16 << 30,
    )

    qwen21_editor._load_pinned_qwen21_pipeline(config)

    _path, kwargs = events["kwargs"]
    assert set(kwargs) == QWEN_LOADER_KEYWORDS
    assert not any(key.startswith("lora") for key in kwargs)


@pytest.mark.parametrize("superseded", SUPERSEDED_WEELLM_COMMITS)
def test_every_superseded_weellm_commit_is_refused_by_the_provenance_gate(
    superseded: str,
) -> None:
    _verify_weellm_provenance(FakeDistribution())  # type: ignore[arg-type]
    with pytest.raises(LocalEditorError, match="not approved") as caught:
        _verify_weellm_provenance(FakeDistribution(commit=superseded))  # type: ignore[arg-type]
    assert caught.value.code == "unsupported_runtime"


@pytest.mark.parametrize(
    ("commit", "refused"),
    [(APPROVED_WEELLM_COMMIT, False), *((old, True) for old in FORMER_INSTALLED_WEELLM_PINS)],
)
def test_qwen_image_loader_checks_the_weellm_commit_before_model_construction(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch, commit: str, refused: bool
) -> None:
    events = _pinned_modules(monkeypatch)
    # Restore the real provenance gate that ``_pinned_modules`` replaces.
    monkeypatch.setattr(qwen21_editor, "_verify_weellm_provenance", _verify_weellm_provenance)
    metadata = qwen21_editor.importlib.metadata
    monkeypatch.setattr(metadata, "distribution", lambda _name: FakeDistribution(commit=commit))
    config = qwen_config(
        project_tmp,
        vram_budget_bytes=5 << 30,
        vram_reserve_bytes=1 << 30,
        ram_budget_bytes=16 << 30,
    )

    if refused:
        with pytest.raises(LocalEditorError, match="not approved") as caught:
            qwen21_editor._load_pinned_qwen21_pipeline(config)
        assert caught.value.code == "unsupported_runtime"
        assert events["kwargs"] is None
    else:
        qwen21_editor._load_pinned_qwen21_pipeline(config)
        assert events["kwargs"] is not None


def _tracked_profiles() -> list[Path]:
    configs = _PROJECT_ROOT / "configs"
    return sorted(path for path in configs.rglob("*.yaml") if not path.name.endswith(".local.yaml"))


def _runtime_sites(node: Any, trail: str = "") -> list[tuple[str, str, str]]:
    """Return (location, key, value) for every WeeLLM or Diffusers runtime identity."""

    sites: list[tuple[str, str, str]] = []
    if isinstance(node, dict):
        for key, value in node.items():
            location = f"{trail}.{key}" if trail else str(key)
            if key == "weellm_revision" and value is not None:
                sites.append((location, key, str(value)))
            elif key == "runtime_revision" and isinstance(value, str):
                if value.startswith(("weellm:", "diffusers:")):
                    sites.append((location, key, value))
            else:
                sites.extend(_runtime_sites(value, location))
    elif isinstance(node, list):
        for index, item in enumerate(node):
            sites.extend(_runtime_sites(item, f"{trail}[{index}]"))
    return sites


def test_tracked_profiles_name_only_the_current_runtime_pins() -> None:
    expected = {
        "weellm_revision": WEELLM_REVISION,
        "weellm:": f"weellm:{WEELLM_REVISION}",
        "diffusers:": f"diffusers:{DIFFUSERS_COMMIT}",
    }
    written_pins: dict[str, int] = {}
    mismatches: list[str] = []
    for path in _tracked_profiles():
        text = path.read_text(encoding="utf-8")
        relative = path.relative_to(_PROJECT_ROOT).as_posix()
        written_pins[relative] = text.count(WEELLM_REVISION)
        for superseded in SUPERSEDED_WEELLM_COMMITS:
            if superseded in text:
                mismatches.append(f"{relative}: names superseded WeeLLM {superseded[:12]}")
        # The parsed walk also covers blocks that a YAML alias repeats.
        for location, key, value in _runtime_sites(yaml.safe_load(text)):
            kind = key if key == "weellm_revision" else value.split(":", 1)[0] + ":"
            if value != expected[kind]:
                mismatches.append(f"{relative}:{location} = {value}")
    assert mismatches == []
    # The check is not vacuous: dev writes five WeeLLM route labels and three local
    # services (R2 WP12-B2b added the capacity-one Qwen 2048 listener and route; the
    # decision 142 requalification added the zero-reference qwen-image-base route; R3
    # MASKFREE-ROUTES added the FLUX global-edit route on the FLUX listener), and
    # each FLUX or Qwen example writes its local service once. The three-reference
    # example also labels its served route (R2 WP12-B2).
    assert written_pins["configs/dev.yaml"] == 8
    assert written_pins["configs/r1-private-flux-evaluation.example.yaml"] == 2
    for example in (
        "configs/flux2-klein-native-mask.example.yaml",
        "configs/qwen-image-2-1.example.yaml",
        "configs/r1-c06-three-route-evaluation.example.yaml",
    ):
        assert written_pins[example] == 1, example


def _profile_payload(relative: str) -> dict[str, Any]:
    return load_runtime_settings(relative, _PROJECT_ROOT).settings.model_dump(mode="python")


def test_weellm_runtime_label_rule_binds_only_the_weellm_prefix() -> None:
    validate_weellm_runtime_label(f"weellm:{WEELLM_REVISION}", label="route label")
    for other in (
        f"diffusers:{DIFFUSERS_COMMIT}",
        "v0.30.0rc1:59db6a4285e9086391efc85a6eff6030a6294878",
        "main:f9c2791460b3",
        "operator-qualified-revision",
        SUPERSEDED_WEELLM_COMMITS[1],
        R2_WEELLM_COMMIT,
        f"weellm-0.1.0-{R2_WEELLM_COMMIT[:12]}-{DIFFUSERS_RUNTIME_LABEL}",
    ):
        validate_weellm_runtime_label(other, label="route label")
    for superseded in FORMER_INSTALLED_WEELLM_PINS:
        with pytest.raises(ValueError, match=f"^route label {WEELLM_LABEL_REFUSAL}$"):
            validate_weellm_runtime_label(f"weellm:{superseded}", label="route label")


@pytest.mark.parametrize("route_id", ["flux2-klein-images-edit", "qwen-image-images-edit"])
@pytest.mark.parametrize("label", REFUSED_WEELLM_ROUTE_LABELS)
def test_images_edit_profile_refuses_a_weellm_label_other_than_the_pin(
    route_id: str, label: str
) -> None:
    payload = _profile_payload("configs/dev.yaml")
    route = payload["editor"]["openai_images_routes"][route_id]
    assert route["runtime_revision"] == f"weellm:{WEELLM_REVISION}"
    route["runtime_revision"] = label

    # P3: the Qwen prompt mapping binds the exact WeeLLM pin, so it refuses a Qwen route's
    # stale label before the generic label rule runs; both refuse the same profile.
    refusal = (
        "Qwen prompt algorithm mapping is unsupported"
        if route_id == "qwen-image-images-edit"
        else WEELLM_LABEL_REFUSAL
    )
    with pytest.raises(ValidationError, match=refusal):
        RuntimeSettings.model_validate(payload)


@pytest.mark.parametrize("label", REFUSED_WEELLM_ROUTE_LABELS)
def test_unqualified_images_edit_route_also_refuses_a_stale_weellm_label(label: str) -> None:
    """The rule does not depend on the live-endpoint 40-hex commit check."""

    route = _profile_payload("configs/dev.yaml")["editor"]["openai_images_routes"][
        "flux2-klein-images-edit"
    ]
    route["production_qualification"] = "none"
    OpenAIImagesEditorSettings.model_validate(route)
    route["runtime_revision"] = label

    with pytest.raises(ValidationError, match=WEELLM_LABEL_REFUSAL):
        OpenAIImagesEditorSettings.model_validate(route)


@pytest.mark.parametrize(
    "label",
    [
        f"diffusers:{DIFFUSERS_COMMIT}",
        "v0.30.0rc1:59db6a4285e9086391efc85a6eff6030a6294878",
        f"weellmx:{SUPERSEDED_WEELLM_COMMITS[1]}",
        f"main:{R2_WEELLM_COMMIT}",
    ],
)
def test_images_edit_profile_keeps_other_runtime_prefixes_and_the_pinned_label(
    label: str,
) -> None:
    payload = _profile_payload("configs/dev.yaml")
    RuntimeSettings.model_validate(payload)
    routes = payload["editor"]["openai_images_routes"]
    assert routes["sdxl-images-edit"]["runtime_revision"] == f"diffusers:{DIFFUSERS_COMMIT}"
    # One endpoint serves one identity: relabel every route on the FLUX listener
    # (the masked and the global-edit route), as an operator would.
    flux_url = routes["flux2-klein-images-edit"]["base_url"]
    flux_routes = [name for name, route in routes.items() if route["base_url"] == flux_url]
    assert len(flux_routes) == 2
    for name in flux_routes:
        routes[name]["runtime_revision"] = label

    loaded = RuntimeSettings.model_validate(payload).editor.openai_images_routes
    assert all(loaded[name].runtime_revision == label for name in flux_routes)
    assert loaded["qwen-image-images-edit"].runtime_revision == f"weellm:{WEELLM_REVISION}"


@pytest.mark.parametrize(
    ("label", "refused"),
    [
        ("operator-qualified-runtime-revision", False),
        (f"weellm:{WEELLM_REVISION}", False),
        (f"weellm:{SUPERSEDED_WEELLM_COMMITS[1]}", True),
        (f"weellm:{R2_WEELLM_COMMIT}", True),
        (f"weellm:{APPROVED_WEELLM_COMMIT[:12]}", True),
    ],
)
def test_external_project_editor_expected_weellm_label_is_bound_to_the_pin(
    label: str, refused: bool
) -> None:
    payload = _profile_payload("configs/external-editor.example.yaml")
    service = payload["editor"]["services"]["external-editor"]
    assert service["expected_runtime_revision"] == "operator-qualified-runtime-revision"
    service["expected_runtime_revision"] = label

    if refused:
        with pytest.raises(ValidationError, match=WEELLM_LABEL_REFUSAL):
            RuntimeSettings.model_validate(payload)
    else:
        loaded = RuntimeSettings.model_validate(payload)
        assert loaded.editor.services["external-editor"].expected_runtime_revision == label


@pytest.mark.parametrize("superseded", FORMER_INSTALLED_WEELLM_PINS)
def test_images_edit_route_with_a_superseded_weellm_label_is_refused_by_its_evidence(
    superseded: str,
) -> None:
    """A served WeeLLM route's label is bound to its capability evidence, not to config.

    Evidence produced on the current pin carries ``weellm:<WEELLM_REVISION>``; a
    profile that still names an old commit cannot compose with it.
    """

    # A WeeLLM label requires the listener budget in v3 evidence (R2 WP12-B2).
    current = images_evidence(
        runtime_revision=f"weellm:{WEELLM_REVISION}",
        backend_id="flux2_klein_native_mask",
        managed_listener_budget={
            "backend": "flux2_klein_native_mask",
            "vram_budget_bytes": 5 << 30,
            "vram_reserve_bytes": 1 << 30,
            "ram_budget_bytes": 16 << 30,
            "weellm_prefetch": False,
            "weellm_cache_to_ram": False,
        },
    )
    accepted = images_config(capability_evidence=current, runtime_revision=current.runtime_revision)
    assert accepted.runtime_revision == f"weellm:{APPROVED_WEELLM_COMMIT}"
    with pytest.raises(ValidationError, match="belongs to another endpoint"):
        images_config(capability_evidence=current, runtime_revision=f"weellm:{superseded}")
