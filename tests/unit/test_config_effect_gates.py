"""Refusal proofs for the allowlisted validation gates (decision 337(1), R-255).

``tests/support/config_effect_allowlist.py`` lists each ``count_verification.qualification`` key
as a ``validation-gate``: runtime never reads the key, but ``resolve_runtime_settings`` refuses a
profile that attests a route unless the bound report matches it. One test per key drifts exactly
that key on a bound, passing report and asserts the refusal comes out of
``_verify_count_qualification`` (checked on the traceback, not on the message alone).
"""

from __future__ import annotations

import traceback
from collections.abc import Callable
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from pydantic import BaseModel, ValidationError

from image_correction import qwen_client
from image_correction.config import (
    ConceptRetrievalClientSettings,
    ConfigurationError,
    CorrectionCloudBudgetSettings,
    CorrectionReferenceKnowledgeSettings,
    CorrectionServiceSettings,
    CorrectionStoreSettings,
    CountVerificationSettings,
    CountVerifierQualificationSettings,
    DinoApiSettings,
    GenerationDinoClientSettings,
    KnowledgeApiSettings,
    KnowledgeEmbeddingSettings,
    KnowledgeStoreSettings,
    LocalEditorSettings,
    ManagedEmbeddingApiSettings,
    ManagedServiceApiSettings,
    OcrApiSettings,
    OcrVlmSettings,
    OpenAIImagesEditorSettings,
    PolicySettings,
    PreservationMetricCalibrationSettings,
    RuntimeSettings,
    SegmentationSettings,
    VisionServiceSettings,
    load_runtime_settings,
    resolve_runtime_settings,
)
from image_correction.contracts import CorrectionPolicy
from image_correction.count_qualification import UNREGISTERED_SHA256
from image_correction.gpu_preflight_profile import PreflightProfile
from image_correction.ocr_settings import OcrSettings
from image_correction.preservation_calibration import PreservationCalibrationManifest
from image_correction.resource_settings import ResourceLifecycle
from image_correction.sam3_adapter import SAM3_BACKEND, sam3_adapter_config_from_settings
from tests.config_factories import generation_dino_client_payload
from tests.support.fake_ocr_backend import settings_for
from tests.support.preservation_calibration_fixtures import bad_rows
from tests.support.preservation_calibration_fixtures import manifest as calibration_manifest
from tests.unit import test_preservation_config as preservation
from tests.unit.merged_vlm_service_doubles import CONCEPTS_CLIENT
from tests.unit.test_auto_reference_config import _client as knowledge_client_block
from tests.unit.test_count_qualification import _block, bind, passing_report
from tests.unit.test_gpu_preflight import profile_document

GATE_ROUTE = preservation.REPORT_ROUTE

DINO = "configs/services/dino.example.yaml"
OCR = "configs/services/ocr.example.yaml"
OCR_VLM = "configs/services/ocr-vlm-8gb.example.yaml"
KNOWLEDGE = "configs/services/knowledge.example.yaml"
EMBEDDING = "configs/services/embedding.example.yaml"
OPENAI_IMAGES = "configs/external-openai-images.example.yaml"
KLEIN_9B = "configs/external-vllm-omni-flux2-klein-9b.example.yaml"
CORRECTION = "configs/services/correction.example.yaml"
VLM = "configs/services/vlm.example.yaml"
EDITOR = "configs/services/editor-sdxl.example.yaml"
SAM3 = "configs/services/sam3.example.yaml"

GATE = "_verify_count_qualification"


def _refused(
    project_tmp: Path,
    owner: type[BaseModel],
    field: str,
    change: Callable[[RuntimeSettings], RuntimeSettings],
    message: str,
) -> None:
    """Drift ``owner.field`` on a bound passing report; the load-time gate must refuse it."""

    assert field in owner.model_fields
    settings, report = passing_report(project_tmp)
    bound = bind(settings, project_tmp, report)
    resolve_runtime_settings(bound, project_tmp)  # the undrifted profile loads
    with pytest.raises(ConfigurationError, match=message) as refusal:
        resolve_runtime_settings(change(bound), project_tmp)
    assert any(entry.name == GATE for entry in refusal.traceback), (
        f"the refusal for {owner.__name__}.{field} did not come out of {GATE}"
    )


def _qualification(project_tmp: Path, field: str, value: Any, message: str) -> None:
    _refused(
        project_tmp,
        CountVerifierQualificationSettings,
        field,
        lambda settings: _block(settings, **{field: value}),
        message,
    )


def test_a_drifted_report_path_is_refused_by_the_count_gate(project_tmp: Path) -> None:
    _qualification(project_tmp, "report_path", "runs/count/absent.json", "report path is refused")


def test_a_drifted_report_sha256_is_refused_by_the_count_gate(project_tmp: Path) -> None:
    _qualification(project_tmp, "report_sha256", "c" * 64, "digest differs")


def test_a_drifted_set_sha256_is_refused_by_the_count_gate(project_tmp: Path) -> None:
    _qualification(project_tmp, "set_sha256", "c" * 64, "another set")
    _qualification(project_tmp, "set_sha256", UNREGISTERED_SHA256, "not registered")


def test_a_drifted_min_cases_is_refused_by_the_count_gate(project_tmp: Path) -> None:
    _qualification(project_tmp, "min_cases", 2, "thresholds differ")


def test_a_drifted_max_false_attestations_is_refused_by_the_count_gate(project_tmp: Path) -> None:
    _qualification(project_tmp, "max_false_attestations", 1, "thresholds differ")


def test_a_drifted_min_attested_positive_rate_is_refused_by_the_count_gate(
    project_tmp: Path,
) -> None:
    _qualification(project_tmp, "min_attested_positive_rate", 0.9, "thresholds differ")


def test_a_drifted_confidence_is_refused_by_the_count_gate(project_tmp: Path) -> None:
    _qualification(project_tmp, "confidence", 0.99, "thresholds differ")


def test_a_missing_qualification_block_is_refused_by_the_count_gate(project_tmp: Path) -> None:
    def forged(settings: RuntimeSettings) -> RuntimeSettings:
        # Test-only: model_copy bypasses the validators, so the load-time gate itself is hit.
        block = settings.count_verification
        assert block is not None
        return settings.model_copy(
            update={"count_verification": block.model_copy(update={"qualification": None})}
        )

    _refused(
        project_tmp,
        CountVerificationSettings,
        "qualification",
        forged,
        "requires a bound qualification report",
    )


# Listener and client gates: each test drives the owner class itself. The profile as committed
# loads; the one key under test is changed, and the owner's validator must refuse the result
# (a validation error naming the rule), so the key governs a refusal even though runtime never
# reads it.

REMOTE_BIND = {"bind_host": "10.0.0.5", "allow_remote_bind": False}
PROXY_HEADERS = {"proxy_headers_enabled": True}


def _section(project_root: Path, example: str, path: str) -> Any:
    section: Any = load_runtime_settings(example, project_root).settings
    for part in path.split("."):
        section = getattr(section, part)
    return section


def _listener_gate(owner: type[BaseModel], section: Any) -> None:
    """``allow_remote_bind`` and ``proxy_headers_enabled`` of ``owner`` are refused on their own."""

    assert {"allow_remote_bind", "proxy_headers_enabled"} <= set(owner.model_fields)
    base = section.model_dump(mode="python")
    owner.model_validate(base)
    with pytest.raises(ValidationError, match="requires explicit approval") as bind_refusal:
        owner.model_validate(base | REMOTE_BIND)
    assert owner.__name__ in str(bind_refusal.value)
    with pytest.raises(ValidationError, match="proxy headers must be enabled exactly") as proxy:
        owner.model_validate(base | PROXY_HEADERS)
    assert owner.__name__ in str(proxy.value)


def test_the_dino_listener_gates_remote_bind_and_proxy_headers(project_root: Path) -> None:
    _listener_gate(DinoApiSettings, _section(project_root, DINO, "dino.api"))


def test_the_correction_listener_gates_remote_bind_and_proxy_headers(project_root: Path) -> None:
    _listener_gate(
        CorrectionServiceSettings, _section(project_root, CORRECTION, "correction.service")
    )


def test_the_knowledge_listener_gates_remote_bind_and_proxy_headers(project_root: Path) -> None:
    _listener_gate(KnowledgeApiSettings, _section(project_root, KNOWLEDGE, "knowledge.api"))


def test_the_embedding_listener_gates_remote_bind_and_proxy_headers(project_root: Path) -> None:
    _listener_gate(
        ManagedEmbeddingApiSettings,
        _section(project_root, EMBEDDING, "embedding.api"),
    )


def test_the_vision_listener_gates_remote_bind_and_proxy_headers(project_root: Path) -> None:
    _listener_gate(VisionServiceSettings, _section(project_root, VLM, "vision.service"))


REMOTE_URL = "https://knowledge.example:8443"


def _client_gate(owner: Any, payload: dict[str, Any]) -> None:
    """A remote ``base_url`` is refused until ``allow_remote_endpoint`` is set on ``owner``."""

    assert "allow_remote_endpoint" in owner.model_fields
    owner.model_validate(payload)
    # The DINO client names its URL as ``endpoints`` (R3 S3); the other clients keep ``base_url``.
    remote = payload | (
        {"endpoints": [{"url": REMOTE_URL}]} if "endpoints" in payload else {"base_url": REMOTE_URL}
    )
    with pytest.raises(ValidationError, match=r"remote|explicit") as refusal:
        owner.model_validate(remote)
    assert owner.__name__ in str(refusal.value)
    assert owner.model_validate(remote | {"allow_remote_endpoint": True}).base_url == REMOTE_URL


def test_the_knowledge_client_gates_remote_endpoints(project_root: Path) -> None:
    _client_gate(CorrectionReferenceKnowledgeSettings, knowledge_client_block())


def test_the_concept_client_gates_remote_endpoints() -> None:
    _client_gate(ConceptRetrievalClientSettings, dict(CONCEPTS_CLIENT))


def test_the_dino_client_gates_remote_endpoints(project_root: Path) -> None:
    _client_gate(GenerationDinoClientSettings, generation_dino_client_payload())


def test_the_ocr_listener_gates_remote_bind_and_proxy_headers(project_root: Path) -> None:
    _listener_gate(OcrApiSettings, _section(project_root, OCR, "ocr.api"))


def test_the_ocr_ram_budget_gates_the_admission_bounds() -> None:
    """``ram_budget_bytes`` of ``ResourceSettings`` must cover what ``OcrSettings`` admits."""

    base = settings_for("ocr")
    OcrSettings.model_validate(base.model_dump(mode="python"))
    with pytest.raises(ValidationError, match="RAM budget cannot cover") as refusal:
        settings_for("ocr", resources__ram_budget_bytes=base.weights_bytes())
    assert "OcrSettings" in str(refusal.value)


def test_the_resource_lifecycle_gates_the_idle_timeout_on_the_unload_mode() -> None:
    """``idle_timeout_seconds`` is required exactly when ``ResourceLifecycle`` unloads warm."""

    drained = {"unload": "on_drain", "idle_timeout_seconds": None, "release_proof": "process_exit"}
    ResourceLifecycle.model_validate(drained)
    with pytest.raises(ValidationError, match="idle_timeout_seconds is required") as stray:
        ResourceLifecycle.model_validate(drained | {"idle_timeout_seconds": 30.0})
    assert "ResourceLifecycle" in str(stray.value)
    with pytest.raises(ValidationError, match="idle_timeout_seconds is required"):
        ResourceLifecycle.model_validate(drained | {"unload": "warm"})
    with pytest.raises(ValidationError, match="must be a positive finite"):
        ResourceLifecycle.model_validate(drained | {"unload": "warm", "idle_timeout_seconds": 0.0})
    # The OCR service only honours on_drain, so a warm profile never reaches it.
    with pytest.raises(ValidationError, match="does not support unload=warm"):
        settings_for(
            "ocr", resources__lifecycle={**drained, "unload": "warm", "idle_timeout_seconds": 30.0}
        )


def test_the_ocr_vlm_client_gates_remote_endpoints(project_root: Path) -> None:
    section = _section(project_root, OCR_VLM, "ocr.vlm")
    base = section.model_dump(mode="python")
    assert OcrVlmSettings.model_validate(base | {"api_key_file": None}).api_key_file is None
    remote = base | {"base_url": REMOTE_URL, "api_key_file": ".secrets/ocr-vlm.key"}
    with pytest.raises(ValidationError, match=r"remote|explicit") as refusal:
        OcrVlmSettings.model_validate(remote | {"allow_remote_endpoint": False})
    assert "OCR VLM" in str(refusal.value)
    allowed = OcrVlmSettings.model_validate(remote | {"allow_remote_endpoint": True})
    assert allowed.base_url == REMOTE_URL
    with pytest.raises(ValidationError, match="requires its service key file"):
        OcrVlmSettings.model_validate(
            remote | {"allow_remote_endpoint": True, "api_key_file": None}
        )


@pytest.mark.parametrize("api_key_file", [None, ".secrets/ocr-vlm.key"])
def test_the_ocr_vlm_refuses_a_mapped_ip_even_with_remote_approval(
    project_root: Path, api_key_file: str | None
) -> None:
    base = _section(project_root, OCR_VLM, "ocr.vlm").model_dump(mode="python")
    mapped = base | {
        "base_url": "https://[::ffff:7f00:1]:8000",
        "allow_remote_endpoint": True,
        "api_key_file": api_key_file,
        "tls_ca_bundle_file": None,
    }
    with pytest.raises(ValidationError, match="OCR VLM endpoint uses an unsupported IP literal"):
        OcrVlmSettings.model_validate(mapped)


def test_the_local_editor_gates_remote_endpoints(project_root: Path) -> None:
    section = _section(project_root, EDITOR, "editor.local")
    base = section.model_dump(mode="python")
    LocalEditorSettings.model_validate(base)
    with pytest.raises(ValidationError, match="cannot use remote credentials") as refusal:
        LocalEditorSettings.model_validate(base | {"allow_remote_endpoint": True})
    assert "LocalEditorSettings" in str(refusal.value)


def test_the_managed_editor_listener_gates_remote_bind_and_proxy_headers(
    project_root: Path,
) -> None:
    _listener_gate(
        ManagedServiceApiSettings, _section(project_root, EDITOR, "editor.local.service")
    )


def test_the_openai_images_binding_gates_remote_endpoints(project_root: Path) -> None:
    section = _section(project_root, OPENAI_IMAGES, "editor.openai_images")
    base = section.model_dump(mode="python")
    OpenAIImagesEditorSettings.model_validate(base)
    assert base["allow_remote_endpoint"] is True
    with pytest.raises(ValidationError, match="requires explicit authorization") as refusal:
        OpenAIImagesEditorSettings.model_validate(base | {"allow_remote_endpoint": False})
    assert "OpenAIImagesEditorSettings" in str(refusal.value)


def test_the_openai_images_binding_gates_the_model_license(project_root: Path) -> None:
    # validate_endpoint_and_bounds: model_license_acknowledgement must equal the variant's
    # restricted license (null for an unrestricted variant), so neither side can be dropped.
    base = _section(project_root, KLEIN_9B, "editor.openai_images").model_dump(mode="python")
    license_name = "flux-non-commercial-license"
    assert base["model_license_acknowledgement"] == license_name
    OpenAIImagesEditorSettings.model_validate(base)
    for drifted in (
        base | {"model_license_acknowledgement": None},
        base | {"model_license_acknowledgement": "apache-2.0"},
        base | {"model_variant": "flux2-klein-4b"},
    ):
        with pytest.raises(ValidationError, match="license acknowledgement") as refusal:
            OpenAIImagesEditorSettings.model_validate(drifted)
        assert "OpenAIImagesEditorSettings" in str(refusal.value)
    unrestricted = base | {"model_variant": "flux2-klein-4b", "model_license_acknowledgement": None}
    assert (
        OpenAIImagesEditorSettings.model_validate(unrestricted).model_license_acknowledgement
        is None
    )


@pytest.mark.parametrize(
    "spelling",
    [
        "flux-non-commercial-license ",
        " flux-non-commercial-license",
        "flux-non-commercial-license\n",
        # Non-ASCII spellings are built with chr() so the source stays ASCII (Ruff RUF001).
        "flux-non-commercial-license" + chr(0x00A0),
        chr(0x200B) + "flux-non-commercial-license",
        "flux-non-commercial-license" + chr(0xFEFF),
        "flux" + chr(0x2013) + "non-commercial-license",
        chr(0xFF46) + "lux-non-commercial-license",
        "flux-non-" + chr(0x0441) + "ommercial-license",
        "FLUX-non-commercial-license",
    ],
    ids=[
        "trailing-space",
        "leading-space",
        "trailing-newline",
        "nbsp",
        "zero-width-space",
        "bom",
        "en-dash",
        "fullwidth-f",
        "cyrillic-es",
        "upper-case",
    ],
)
def test_the_license_gate_refuses_near_spellings(project_root: Path, spelling: str) -> None:
    # validate_endpoint_and_bounds compares model_license_acknowledgement unstripped and
    # unnormalized, so whitespace, invisible and look-alike spellings never acknowledge it.
    base = _section(project_root, KLEIN_9B, "editor.openai_images").model_dump(mode="python")
    drifted = base | {"model_license_acknowledgement": spelling}
    with pytest.raises(ValidationError, match="license acknowledgement") as refusal:
        OpenAIImagesEditorSettings.model_validate(drifted)
    assert "OpenAIImagesEditorSettings" in str(refusal.value)


@pytest.mark.parametrize("owner", [PolicySettings, CorrectionPolicy])
def test_the_policy_refuses_pixel_integrity_bypass(owner: type[BaseModel]) -> None:
    # Section 10: refuse_pixel_integrity_bypass refuses reference_asset_paste and
    # generated_region_reinsert set true, each on its own; false (the default) loads.
    base: dict[str, Any] = {"reference_asset_paste": False, "generated_region_reinsert": False}
    if owner is PolicySettings:
        base |= {
            "allow_cloud": False,
            "allow_pose_change": False,
            "allow_layout_change": False,
            "placement_approval": "review_required",
            "require_same_size": True,
            "reference_asset_paste": False,
            "generated_region_reinsert": False,
            "preservation_mode": "semantic",
            "allow_global_edit": False,
            "allow_partial_result": False,
            "change_kind_ceiling": [],
        }
    owner.model_validate(base)
    for name in ("reference_asset_paste", "generated_region_reinsert"):
        with pytest.raises(ValidationError, match="never allowed") as refusal:
            owner.model_validate(base | {name: True})
        assert owner.__name__ in str(refusal.value)


# Safety-bound invariants that used to be single-value profile pins (decision 315): the source now
# holds each value, so a profile that still declares the old key is refused by name.
REMOVED_PIN_VALUES: dict[str, Any] = {
    "server_workers": 1,
    "recovery_policy": "pause_incomplete",
    "retry_ambiguous_outcomes": False,
    "local_files_only": True,
    "offline_only_startup": True,
    "failed_import_blob_policy": "retain_content_addressed",
    "allow_download": False,
}


@pytest.mark.parametrize(
    ("owner", "example", "path", "removed"),
    [
        (ManagedServiceApiSettings, EDITOR, "editor.local.service", "server_workers"),
        (VisionServiceSettings, VLM, "vision.service", "server_workers"),
        (DinoApiSettings, DINO, "dino.api", "server_workers"),
        (CorrectionServiceSettings, CORRECTION, "correction.service", "server_workers"),
        (KnowledgeApiSettings, KNOWLEDGE, "knowledge.api", "server_workers"),
        (ManagedEmbeddingApiSettings, EMBEDDING, "embedding.api", "server_workers"),
        (ManagedEmbeddingApiSettings, KNOWLEDGE, "knowledge.embedding_service", "server_workers"),
        (KnowledgeStoreSettings, KNOWLEDGE, "knowledge.store", "failed_import_blob_policy"),
        (KnowledgeEmbeddingSettings, EMBEDDING, "embedding.engine", "allow_download"),
        (KnowledgeEmbeddingSettings, KNOWLEDGE, "knowledge.embedding", "allow_download"),
        (CorrectionStoreSettings, CORRECTION, "correction.store", "recovery_policy"),
        (
            CorrectionCloudBudgetSettings,
            CORRECTION,
            "correction.cloud_budget",
            "retry_ambiguous_outcomes",
        ),
        (SegmentationSettings, SAM3, "segmentation", "local_files_only"),
        (SegmentationSettings, SAM3, "segmentation", "offline_only_startup"),
        (LocalEditorSettings, EDITOR, "editor.local", "local_files_only"),
        (LocalEditorSettings, EDITOR, "editor.local", "offline_only_startup"),
    ],
)
def test_a_removed_safety_pin_is_refused_by_name(
    project_root: Path, owner: type[BaseModel], example: str, path: str, removed: str
) -> None:
    base = _section(project_root, example, path).model_dump(mode="python")
    assert removed not in owner.model_fields
    owner.model_validate(base)
    with pytest.raises(ValidationError, match="Extra inputs") as refusal:
        owner.model_validate(base | {removed: REMOVED_PIN_VALUES[removed]})
    assert removed in str(refusal.value)


def test_the_vision_transport_refuses_another_wire(
    project_root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Test double: role_settings revalidates the profile, which already refuses another
    # single-value marker; bypassing it proves the transport's own fail-closed guard.
    monkeypatch.setattr(qwen_client, "role_settings", lambda resolved, stage, **_: resolved)
    resolved = load_runtime_settings("configs/dev.yaml", project_root)
    vision = resolved.settings.require_vision()
    assert (vision.provider, vision.protocol) == qwen_client.VISION_WIRE
    qwen_client.qwen_client_config_from_settings(resolved, stage="audit")
    for drift in ({"provider": "anthropic"}, {"protocol": "openai_responses"}):
        settings = resolved.settings.model_copy(update={"vision": vision.model_copy(update=drift)})
        with pytest.raises(ValueError, match="wire protocol this transport does not speak"):
            qwen_client.qwen_client_config_from_settings(
                replace(resolved, settings=settings), stage="audit"
            )


def test_the_sam3_adapter_refuses_another_backend(project_root: Path) -> None:
    segmentation = _section(project_root, SAM3, "segmentation")
    assert segmentation.backend == SAM3_BACKEND

    def resolved_for(settings: SegmentationSettings) -> Any:
        return SimpleNamespace(
            settings=SimpleNamespace(segmentation=settings),
            component_paths={"segmentation_snapshot": project_root / "models/sam3"},
        )

    assert sam3_adapter_config_from_settings(resolved_for(segmentation), worker_index=0)
    drifted = segmentation.model_copy(update={"backend": "original_sam3"})
    with pytest.raises(ValueError, match="backend this adapter does not implement"):
        sam3_adapter_config_from_settings(resolved_for(drifted), worker_index=0)


# Preservation calibration gates: a route in ``gate`` mode loads only while its calibration block
# matches the bound manifest and pre-registration; ``_verify_preservation_metrics`` refuses the
# profile at load when exactly one calibration key drifts (runtime never reads these keys).

PRESERVATION_GATE = "_verify_preservation_metrics"


def _calibration_gate(
    tmp_path: Path,
    field: str,
    accepted: Any,
    drifted: Any,
    message: str,
    recorded: PreservationCalibrationManifest | None = None,
) -> None:
    assert field in PreservationMetricCalibrationSettings.model_fields
    sha256 = preservation._install(tmp_path, recorded or calibration_manifest(route=GATE_ROUTE))
    preservation._load(tmp_path, preservation._gate_data(sha256, **{field: accepted}))
    with pytest.raises(ConfigurationError) as refusal:
        preservation._load(tmp_path, preservation._gate_data(sha256, **{field: drifted}))
    chain: list[BaseException] = []
    error: BaseException | None = refusal.value
    while error is not None:
        chain.append(error)
        error = error.__cause__
    assert any(message in str(entry) for entry in chain), [str(entry) for entry in chain]
    frames = [frame.name for entry in chain for frame in traceback.extract_tb(entry.__traceback__)]
    assert PRESERVATION_GATE in frames, (
        f"the refusal for PreservationMetricCalibrationSettings.{field} did not come out of "
        f"{PRESERVATION_GATE}"
    )


def test_a_drifted_manifest_path_is_refused_by_the_preservation_gate(tmp_path: Path) -> None:
    _calibration_gate(
        tmp_path,
        "manifest_path",
        preservation.MANIFEST_PATH,
        "runs/preservation/absent.manifest.json",
        "gate requires calibration",
    )


def test_a_drifted_pre_registration_path_is_refused_by_the_preservation_gate(
    tmp_path: Path,
) -> None:
    _calibration_gate(
        tmp_path,
        "pre_registration_path",
        preservation.PRE_REGISTRATION_PATH,
        "docs/note/absent-pre-registration.md",
        "gate requires calibration",
    )


def test_a_drifted_max_miss_rate_upper_bound_is_refused_by_the_preservation_gate(
    tmp_path: Path,
) -> None:
    # Thirty zero-miss rows bound the miss rate near 9.5%: 0.10 loads, 0.05 is refused.
    _calibration_gate(
        tmp_path,
        "max_miss_rate_upper_bound",
        0.10,
        0.05,
        "upper bound exceeds",
        calibration_manifest(bad_rows(30), route=GATE_ROUTE),
    )


def test_a_drifted_confidence_is_refused_by_the_preservation_gate(tmp_path: Path) -> None:
    _calibration_gate(
        tmp_path,
        "confidence",
        0.9,
        0.95,
        "confidence",
        calibration_manifest(bad_rows(59), route=GATE_ROUTE, confidence=0.9),
    )


def test_the_preflight_profile_gates_its_schema_marker() -> None:
    assert PreflightProfile.model_fields["schema_id"].alias == "schema"
    document = profile_document()
    PreflightProfile.model_validate(document)
    with pytest.raises(ValidationError, match="schema must be") as refusal:
        PreflightProfile.model_validate(document | {"schema": "gpu-preflight-profile/2"})
    assert "PreflightProfile" in str(refusal.value)
