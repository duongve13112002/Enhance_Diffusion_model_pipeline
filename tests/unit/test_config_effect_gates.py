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
from pathlib import Path
from typing import Any

import pytest
from pydantic import BaseModel, ValidationError

from image_correction.config import (
    ConfigurationError,
    CorrectionReferenceKnowledgeSettings,
    CorrectionServiceSettings,
    CountVerificationSettings,
    CountVerifierQualificationSettings,
    DinoApiSettings,
    GenerationDinoClientSettings,
    KnowledgeApiSettings,
    LocalEditorSettings,
    ManagedEmbeddingApiSettings,
    ManagedServiceApiSettings,
    OpenAIImagesEditorSettings,
    PreservationMetricCalibrationSettings,
    RuntimeSettings,
    VisionServiceSettings,
    load_runtime_settings,
    resolve_runtime_settings,
)
from image_correction.count_qualification import UNREGISTERED_SHA256
from image_correction.gpu_preflight_profile import PreflightProfile
from image_correction.preservation_calibration import PreservationCalibrationManifest
from tests.config_factories import generation_dino_client_payload
from tests.support.preservation_calibration_fixtures import bad_rows
from tests.support.preservation_calibration_fixtures import manifest as calibration_manifest
from tests.unit import test_preservation_config as preservation
from tests.unit.test_auto_reference_config import _client as knowledge_client_block
from tests.unit.test_count_qualification import _block, bind, passing_report
from tests.unit.test_gpu_preflight import profile_document

GATE_ROUTE = preservation.REPORT_ROUTE

DINO = "configs/services/dino.example.yaml"
KNOWLEDGE = "configs/services/knowledge.example.yaml"
EMBEDDING = "configs/services/embedding.example.yaml"
OPENAI_IMAGES = "configs/external-openai-images.example.yaml"
CORRECTION = "configs/services/correction.example.yaml"
VLM = "configs/services/vlm.example.yaml"
EDITOR = "configs/services/editor-sdxl.example.yaml"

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
        _section(project_root, EMBEDDING, "knowledge.embedding_service"),
    )


def test_the_vision_listener_gates_remote_bind_and_proxy_headers(project_root: Path) -> None:
    _listener_gate(VisionServiceSettings, _section(project_root, VLM, "vision.service"))


REMOTE_URL = "https://knowledge.example:8443"


def _client_gate(owner: Any, payload: dict[str, Any]) -> None:
    """A remote ``base_url`` is refused until ``allow_remote_endpoint`` is set on ``owner``."""

    assert "allow_remote_endpoint" in owner.model_fields
    owner.model_validate(payload)
    remote = payload | {"base_url": REMOTE_URL}
    with pytest.raises(ValidationError, match=r"remote|explicit") as refusal:
        owner.model_validate(remote)
    assert owner.__name__ in str(refusal.value)
    assert owner.model_validate(remote | {"allow_remote_endpoint": True}).base_url == REMOTE_URL


def test_the_knowledge_client_gates_remote_endpoints(project_root: Path) -> None:
    _client_gate(CorrectionReferenceKnowledgeSettings, knowledge_client_block())


def test_the_dino_client_gates_remote_endpoints(project_root: Path) -> None:
    _client_gate(GenerationDinoClientSettings, generation_dino_client_payload())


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
