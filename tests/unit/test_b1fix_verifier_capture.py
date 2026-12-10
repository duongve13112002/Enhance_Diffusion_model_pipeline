"""b1fix B: the closed reason of a refused verifier reply and its opt-in raw-reply capture.

A malformed reply leaves a closed ``output_reason`` (plus a wire path built only from
application keys or declared field names) on the error and in the job record's failure entry;
with ``verification.output_failure_capture`` on, the reply is written once per digest under
``runs/`` and the entry carries the capture label and the reply digest, never the reply text.
"""

from __future__ import annotations

import hashlib
import json
import shutil
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
import yaml
from pydantic import ValidationError

from image_correction.config import RuntimeSettings, load_runtime_settings
from image_correction.generation_verifier_route import VerifierJobRecord, _CountingVerifier
from image_correction.observation_verify import VERIFY_FAILURE_CODES, ObservationVerifyError
from image_correction.qwen_client import JsonStructureError
from image_correction.visual_composition import visual_verifier_settings_from_runtime
from image_correction.visual_verifier import (
    OUTPUT_FAILURE_REASONS,
    VisualVerifier,
    VisualVerifierError,
    VisualVerifierSettings,
    output_failure,
)
from tests.support.tracked_configs import tracked_configs
from tests.unit.test_visual_verifier import RecordingTransport, valid_output, verification_request

ROOT = Path(__file__).resolve().parents[2]
CAPTURE_DIR = "runs/verifier-output-failures"


def project(tmp_path: Path) -> Path:
    """A tmp project holding only the two prompt files the V06 verifier loads."""

    for name in ("base.md", "verify.md"):
        target = tmp_path / "prompts" / "vlm" / name
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(ROOT / "prompts" / "vlm" / name, target)
    return tmp_path


def settings(*, directory: str | None = CAPTURE_DIR, bound: int | None = 262144) -> Any:
    return VisualVerifierSettings(
        verifier_provider_id="local",
        timeout_seconds=90.0,
        independence_scope="model",
        protocol="full_payload_v06",
        verifier_model_id="qwen-model",
        max_response_bytes=1048576,
        max_prompt_bytes=294912,
        max_images=66,
        failure_capture_directory=directory,
        failure_capture_max_bytes=bound,
    )


async def refused(root: Path, raw: object, chosen: Any) -> VisualVerifierError:
    instance = VisualVerifier(root, chosen, RecordingTransport(raw))
    with pytest.raises(VisualVerifierError) as caught:
        await instance.verify_live(verification_request())
    assert caught.value.code == "visual_verifier_output_invalid"
    return caught.value


# --- the reason and the capture on a malformed reply -------------------------------------------


@pytest.mark.asyncio
async def test_a_malformed_reply_yields_a_reason_code_and_the_capture_sha(tmp_path: Path) -> None:
    root = project(tmp_path)
    reply = "not json {"
    error = await refused(root, reply, settings())
    digest = hashlib.sha256(reply.encode("utf-8")).hexdigest()
    assert (error.output_reason, error.output_field) == ("not_json", None)
    assert (error.capture_label, error.capture_sha256) == ("written", digest)
    stored = json.loads((root / CAPTURE_DIR / f"{digest}.json").read_text(encoding="ascii"))
    assert stored["response_sha256"] == digest
    assert stored["response_text"] == reply
    assert stored["output_reason"] == "not_json"
    assert stored["schema_version"] == "verifier-output-failure-v1"
    assert reply not in str(error) and reply not in repr(error)
    # The same reply again is never rewritten.
    again = await refused(root, reply, settings())
    assert (again.capture_label, again.capture_sha256) == ("exists", digest)


@pytest.mark.asyncio
async def test_a_payload_refusal_names_a_declared_path_and_masks_reply_keys(
    tmp_path: Path,
) -> None:
    root = project(tmp_path)
    payload = valid_output()
    payload["secret user text"] = 1
    error = await refused(root, payload, settings())
    assert error.output_reason == "payload_invalid"
    assert error.output_field == "unknown"
    assert error.capture_label == "written"
    missing = valid_output()
    del missing["checks"]
    error = await refused(root, missing, settings())
    assert (error.output_reason, error.output_field) == ("payload_invalid", "checks")


@pytest.mark.asyncio
async def test_a_record_over_the_bound_is_not_written(tmp_path: Path) -> None:
    root = project(tmp_path)
    error = await refused(root, "x" * 600, settings(bound=512))
    assert error.output_reason == "not_json"
    assert error.capture_label == "too_large"
    assert error.capture_sha256 == hashlib.sha256(b"x" * 600).hexdigest()
    assert not (root / CAPTURE_DIR).exists()


@pytest.mark.asyncio
async def test_capture_off_still_classifies_and_writes_nothing(tmp_path: Path) -> None:
    root = project(tmp_path)
    error = await refused(root, [], settings(directory=None, bound=None))
    assert error.output_reason == "not_text"
    assert (error.capture_label, error.capture_sha256) == (None, None)
    assert not (root / "runs").exists()


@pytest.mark.parametrize(
    ("directory", "bound"), [(CAPTURE_DIR, None), (None, 4096), (CAPTURE_DIR, 0)]
)
def test_the_verifier_capture_fields_come_whole(directory: str | None, bound: int | None) -> None:
    with pytest.raises(ValidationError):
        settings(directory=directory, bound=bound)


@pytest.mark.parametrize("directory", ["models/captures", "../outside/runs/x"])
def test_a_capture_outside_runs_is_refused_at_composition(tmp_path: Path, directory: str) -> None:
    with pytest.raises(Exception):  # noqa: B017 - ProjectPathError or ValueError, both refusals
        VisualVerifier(project(tmp_path), settings(directory=directory), RecordingTransport({}))


# --- the classifier ----------------------------------------------------------------------------


def test_the_classifier_is_closed_and_fail_closed() -> None:
    for code in VERIFY_FAILURE_CODES:
        reason, field = output_failure(ObservationVerifyError("bad", code, "key.answer"))
        assert reason == code and reason in OUTPUT_FAILURE_REASONS
        assert field == "key.answer"
    # A path that is not a plain wire path is dropped, never recorded.
    assert output_failure(ObservationVerifyError("bad", "item_malformed", "a b\n")) == (
        "item_malformed",
        None,
    )
    assert output_failure(JsonStructureError()) == ("not_json", None)
    assert output_failure(TypeError("x")) == ("not_text", None)
    assert output_failure(RuntimeError("anything")) == ("unclassified", None)
    with pytest.raises(ValueError):
        ObservationVerifyError("bad", "not_a_code")


# --- the job record failure entry ---------------------------------------------------------------


class _RaisingVerifier:
    """Test double: the inner verifier refuses with a prepared error."""

    def __init__(self, error: VisualVerifierError) -> None:
        self._error = error

    async def verify_generation_live(self, request: Any, **_: Any) -> Any:
        raise self._error


@pytest.mark.asyncio
async def test_the_failure_entry_carries_reason_field_and_capture() -> None:
    error = VisualVerifierError(
        "visual_verifier_output_invalid",
        "Visual verification output failed strict validation.",
        output_reason="payload_invalid",
        output_field="checks[0].status",
    )
    error.capture_label = "written"
    error.capture_sha256 = "a" * 64
    record = VerifierJobRecord(provider_id="local", model_id="qwen-model", route="local")
    counting = _CountingVerifier(_RaisingVerifier(error), record)
    request: Any = SimpleNamespace(request_id="r-1")
    with pytest.raises(VisualVerifierError):
        await counting.verify_generation_live(request)
    assert record.as_record()["failures"] == [
        {
            "request_id": "r-1",
            "code": "visual_verifier_output_invalid",
            "output_reason": "payload_invalid",
            "output_field": "checks[0].status",
            "capture": "written",
            "capture_sha256": "a" * 64,
        }
    ]
    plain = VerifierJobRecord(provider_id="local", model_id="qwen-model", route="local")
    other = VisualVerifierError("visual_verifier_timeout", "timeout")
    counting = _CountingVerifier(_RaisingVerifier(other), plain)
    request = SimpleNamespace(request_id="r-2")
    with pytest.raises(VisualVerifierError):
        await counting.verify_generation_live(request)
    assert plain.as_record()["failures"] == [
        {"request_id": "r-2", "code": "visual_verifier_timeout"}
    ]


# --- configuration ------------------------------------------------------------------------------


def dev_payload() -> dict[str, Any]:
    return load_runtime_settings("configs/dev.yaml", ROOT).settings.model_dump(mode="python")


def test_every_committed_verification_block_declares_the_capture_off() -> None:
    seen = 0
    for path in tracked_configs(ROOT, "*.yaml"):
        raw = yaml.safe_load(path.read_text(encoding="utf-8"))
        if not isinstance(raw, dict):
            continue
        # An overlay's top-level block deep-merges onto its base profile and inherits the key; a
        # named Claude verifier block has no base, so it declares the key wherever it appears.
        overlay = path.parent.name == "overlays"
        blocks = [] if overlay else [raw.get("verification")]
        pipeline = raw.get("generation_pipeline")
        if isinstance(pipeline, dict):
            blocks.append(pipeline.get("named_claude_verification"))
        for block in blocks:
            if isinstance(block, dict) and "max_images" in block:
                seen += 1
                assert block.get("output_failure_capture") == {
                    "enabled": False,
                    "directory": "./runs/verifier-output-failures",
                    "max_bytes": 262144,
                }, path.name
    assert seen


def test_a_non_default_capture_reaches_the_verifier_settings() -> None:
    payload = dev_payload()
    payload["verification"]["output_failure_capture"] = {
        "enabled": True,
        "directory": "runs/elsewhere/verifier",
        "max_bytes": 4096,
    }
    parsed = RuntimeSettings.model_validate(payload)
    built = visual_verifier_settings_from_runtime(parsed)
    assert built.failure_capture_directory == "runs/elsewhere/verifier"
    assert built.failure_capture_max_bytes == 4096
    off = visual_verifier_settings_from_runtime(RuntimeSettings.model_validate(dev_payload()))
    assert (off.failure_capture_directory, off.failure_capture_max_bytes) == (None, None)


@pytest.mark.parametrize(
    "mutate",
    [
        pytest.param(lambda block: block.pop("output_failure_capture"), id="missing-block"),
        pytest.param(lambda block: block["output_failure_capture"].pop("max_bytes"), id="partial"),
        pytest.param(
            lambda block: block["output_failure_capture"].update({"max_bytes": 0}), id="zero-bound"
        ),
        pytest.param(
            lambda block: block["output_failure_capture"].update(directory="models/x"),
            id="outside-runs",
        ),
        pytest.param(
            lambda block: block["output_failure_capture"].update(directory="runs"),
            id="runs-itself",
        ),
        pytest.param(
            lambda block: block["output_failure_capture"].update(enabled="yes"), id="not-bool"
        ),
    ],
)
def test_an_invalid_capture_block_is_refused(mutate: Any) -> None:
    payload = dev_payload()
    mutate(payload["verification"])
    with pytest.raises(ValidationError):
        RuntimeSettings.model_validate(payload)


def test_the_capture_may_not_overlap_a_planner_capture() -> None:
    payload = dev_payload()
    planner_dir = payload["requirement_planner"]["schema_failure_capture"]["directory"]
    payload["verification"]["output_failure_capture"]["directory"] = planner_dir
    with pytest.raises(ValidationError, match="equal or nested"):
        RuntimeSettings.model_validate(payload)
