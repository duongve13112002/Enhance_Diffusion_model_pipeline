"""Explicit LMF completion budgets and multilingual structural admission; CPU doubles only."""

from pathlib import Path

import pytest
from hypothesis import given
from hypothesis import strategies as st
from pydantic import ValidationError

from image_correction.config import ModelSetupSettings, VerificationSettings, load_runtime_settings
from image_correction.model_artifacts import (
    ArtifactBootstrapError,
    ArtifactBootstrapper,
    DownloadPolicy,
)
from image_correction.paths import ProjectPaths
from image_correction.qualification_settings import QualificationCriteria
from image_correction.reviewed_placement import recognition_supported
from image_correction.visual_composition import visual_verifier_settings_from_runtime
from image_correction.visual_verifier import VisualVerifierSettings
from tests.config_factories import verification_settings
from tests.support.qualification import TEST_QUALIFICATION
from tests.unit.test_model_artifacts import RecordingDownloader, _manifest, _test_root

ROOT = Path(__file__).resolve().parents[2]
SETUP = {
    "download_missing": False,
    "allow_network": False,
    "hf_token_file": None,
    "bootstrap_stale_lock_seconds": 60.0,
    "bootstrap_lock_timeout_seconds": 7.5,
    "bootstrap_lock_poll_seconds": 0.017,
    "bootstrap_max_extracted_bytes": 77,
    "release_download_timeout_seconds": 8.5,
}
NEW_SETUP = (
    "bootstrap_lock_poll_seconds",
    "bootstrap_max_extracted_bytes",
    "release_download_timeout_seconds",
)


@pytest.mark.parametrize("key", NEW_SETUP)
def test_setup_budgets_are_required_and_preserve_operator_values(key: str) -> None:
    settings = ModelSetupSettings.model_validate(SETUP)
    assert getattr(settings, key) == SETUP[key]
    incomplete = {name: value for name, value in SETUP.items() if name != key}
    with pytest.raises(ValidationError, match=key):
        ModelSetupSettings.model_validate(incomplete)


@pytest.mark.parametrize("key", NEW_SETUP)
@pytest.mark.parametrize("invalid", [0, -1, True, None, float("inf"), float("nan")])
def test_invalid_setup_budgets_are_refused(key: str, invalid: object) -> None:
    with pytest.raises(ValidationError, match=key):
        ModelSetupSettings.model_validate({**SETUP, key: invalid})


@pytest.mark.parametrize("missing", ["lock_poll_seconds", "max_extracted_bytes"])
def test_acquisition_without_explicit_budgets_refuses_before_download(
    project_tmp: Path, missing: str
) -> None:
    root = _test_root(project_tmp)
    downloader = RecordingDownloader({"model.gguf": b"model", "projector.gguf": b"projector"})
    budgets: dict[str, object] = {"lock_poll_seconds": 0.017, "max_extracted_bytes": 77}
    budgets[missing] = None
    bootstrapper = ArtifactBootstrapper(
        ProjectPaths(root),
        downloader,
        policy=DownloadPolicy(enabled=True),
        stale_lock_seconds=60.0,
        lock_timeout_seconds=7.5,
        **budgets,
    )
    with pytest.raises(ArtifactBootstrapError, match="configured poll and extraction budgets"):
        bootstrapper.ensure(_manifest(downloader.payloads))
    assert downloader.requests == []


def test_non_default_verifier_budgets_reach_the_selected_runtime() -> None:
    settings = load_runtime_settings("configs/dev.yaml", ROOT).settings
    selected = settings.verification.model_copy(
        update={
            "max_response_bytes": 3333,
            "max_prompt_bytes": 5555,
            "max_images": 3,
        }
    )
    live = visual_verifier_settings_from_runtime(
        settings.model_copy(update={"verification": selected})
    )
    assert (live.max_response_bytes, live.max_prompt_bytes, live.max_images) == (3333, 5555, 3)


def test_resource_return_uses_the_configured_qualification_tolerance() -> None:
    from image_correction.flux2_smoke import GpuSample, _resources_returned

    before = GpuSample(
        index=0, name="test", driver_version="test", memory_total_mib=8192, memory_used_mib=10
    )
    after = before.model_copy(update={"memory_used_mib": 15})
    strict = TEST_QUALIFICATION.model_copy(update={"vram_return_tolerance_mib": 0})
    loose = TEST_QUALIFICATION.model_copy(update={"vram_return_tolerance_mib": 10})
    assert not _resources_returned(before, after, qualification=strict)
    assert _resources_returned(before, after, qualification=loose)


def test_cold_start_clock_slack_changes_measurement_admission() -> None:
    from image_correction.cold_start_harness import HarnessError
    from tests.unit.test_cold_start_harness import FakeRuntime, cycle, make_settings

    with pytest.raises(HarnessError) as caught:
        cycle(FakeRuntime(service_seconds=2.7), settings=make_settings(clock_slack_seconds=0.05))
    assert caught.value.reason == "measurement_inconsistent"
    assert (
        cycle(FakeRuntime(service_seconds=2.7), settings=make_settings(clock_slack_seconds=0.5))[
            "status"
        ]
        == "measured"
    )


@pytest.mark.parametrize("value", [-1.0, True, None, float("nan"), float("inf")])
def test_cold_start_clock_slack_refuses_invalid_values(value: object) -> None:
    from image_correction.cold_start_harness import HarnessError
    from tests.unit.test_cold_start_harness import make_settings

    with pytest.raises(HarnessError) as caught:
        make_settings(clock_slack_seconds=value)
    assert caught.value.reason == "setup_refused"


@pytest.mark.parametrize(
    "key",
    [
        "pause_seconds",
        "clock_slack_seconds",
        "startup_timeout_seconds",
        "request_timeout_seconds",
        "drain_timeout_seconds",
        "kill_timeout_seconds",
    ],
)
def test_cold_start_time_settings_refuse_non_numeric_values_before_comparison(key: str) -> None:
    from image_correction.cold_start_harness import HarnessError
    from tests.unit.test_cold_start_harness import make_settings

    with pytest.raises(HarnessError) as caught:
        make_settings(**{key: None})
    assert caught.value.reason == "setup_refused"


@pytest.mark.parametrize("key", ["max_response_bytes", "max_prompt_bytes", "max_images"])
def test_verifier_budgets_have_no_profile_or_live_model_default(key: str) -> None:
    payload = verification_settings()
    del payload[key]
    with pytest.raises(ValidationError, match=key):
        VerificationSettings.model_validate(payload)
    complete = verification_settings()
    live = {
        "independence_scope": "model",
        "verifier_provider_id": "local",
        "verifier_model_id": "test-model",
        "protocol": "observation_first_v1",
        "timeout_seconds": 2.0,
        **{
            name: complete[name]
            for name in ("max_response_bytes", "max_prompt_bytes", "max_images")
            if name != key
        },
    }
    with pytest.raises(ValidationError, match=key):
        VisualVerifierSettings.model_validate(live)
    with pytest.raises(ValidationError, match=key):
        VerificationSettings.model_validate({**complete, key: 0})


@pytest.mark.parametrize(
    "key", [name for name in QualificationCriteria.model_fields if name != "fixture_plan"]
)
def test_qualification_criteria_are_required_without_a_source_ceiling(key: str) -> None:
    values = TEST_QUALIFICATION.model_dump()
    del values[key]
    with pytest.raises(ValidationError, match=key):
        QualificationCriteria.model_validate(values)
    values = TEST_QUALIFICATION.model_dump()
    values[key] = 10000 if key == "vram_return_tolerance_mib" else 10000.0
    assert getattr(QualificationCriteria.model_validate(values), key) == values[key]
    for invalid in (-1, True, None, float("nan"), float("inf")):
        with pytest.raises(ValidationError, match=key):
            QualificationCriteria.model_validate({**values, key: invalid})


@pytest.mark.parametrize("text", ["Một con chó", "犬", "قطة", "кот", "แมว", "犬と猫", "café"])
def test_reviewed_prompt_readability_accepts_every_readable_script(text: str) -> None:
    assert recognition_supported(text)
    assert recognition_supported("".join(f"&#{ord(character)};" for character in text))


@pytest.mark.parametrize("text", ["dog\x07", "dog\u200b", "dog\ud800"])
def test_reviewed_prompt_readability_refuses_unreadable_raw_and_encoded_views(text: str) -> None:
    assert not recognition_supported(text)
    assert recognition_supported("".join(f"&#{ord(character)};" for character in text))


@given(st.integers(0, 31).filter(lambda value: value not in (9, 10, 13)))
def test_property_controls_are_refused_in_raw_numeric_escape_and_percent_views(code: int) -> None:
    assert not recognition_supported("text" + chr(code))
    for text in (f"&#{code};", f"\\u{code:04x}", f"%{code:02x}"):
        assert recognition_supported("text" + text)


@pytest.mark.parametrize("encoded", ["&#0;", "&#55296;", "&#1114112;", "\\ud800", "%ff", "\ufffd"])
def test_lossy_or_invalid_scalar_decoding_never_earns_readability(encoded: str) -> None:
    assert recognition_supported("text" + encoded)


@given(st.characters(min_codepoint=0x10000, categories=("Ll", "Lu", "Lo", "So", "Nd")))
def test_supplementary_json_escapes_preserve_the_exact_readable_scalar(character: str) -> None:
    import json

    from image_correction.reviewed_placement import recognition_views

    encoded = json.dumps(character, ensure_ascii=True)[1:-1]
    assert recognition_views(encoded) == (encoded,)
    assert recognition_supported(encoded)
