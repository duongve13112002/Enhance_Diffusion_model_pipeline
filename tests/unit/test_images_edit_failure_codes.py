"""CPU contracts for the served qualifier's error reporting boundary."""

import json
import os
import subprocess
import sys
from pathlib import Path

import httpx2
import pytest
from fastapi.testclient import TestClient
from hypothesis import given
from hypothesis import strategies as st
from test_flux2_editor import flux_capabilities
from test_images_edit_qualification import _managed_service, _probe, _reference_png
from test_images_edit_transport import flux_backend

from image_correction.config import ManagedImagesEditSettings
from image_correction.editor_failure import EDITOR_FAILURE_STATUS
from image_correction.editor_service import create_editor_app
from image_correction.images_edit_qualification import (
    CaseTimings,
    ExerciseResult,
    ImagesEditQualificationError,
    _boundary_transport,
    _call_edit,
    _openai_client,
    _refused_error_body,
    _service_batch_outcome,
    record_edit_case,
    wire_mask,
)
from tests.support.precision import configured_cudnn


@pytest.mark.parametrize(
    ("failure", "status", "code"),
    (
        pytest.param(None, 500, "flux_non_finite_mask_blend", id="mask-blend"),
        pytest.param(MemoryError(), 507, "out_of_memory", id="host-allocation"),
    ),
)
def test_full_edit_reports_the_native_failure(
    project_tmp: Path,
    monkeypatch: pytest.MonkeyPatch,
    failure: MemoryError | None,
    status: int,
    code: str,
) -> None:
    capability = flux_capabilities()
    backend, pipeline = flux_backend(project_tmp)
    assert backend.pipeline_loader is not None
    _, torch = backend.pipeline_loader(backend.config)
    monkeypatch.setattr(torch, "get_float32_matmul_precision", lambda: "highest", raising=False)
    pipeline.mask_blend_finite = failure is not None
    pipeline.raise_error = failure
    service = _managed_service({}, capability, window=0.01)
    registry = service._registries[0]
    monkeypatch.setitem(registry._backends, capability.backend_id, backend)
    probe = _probe(
        "http://127.0.0.1:8101",
        model=capability.model_id,
        source=_reference_png((1, 2, 3)),
        width=32,
        height=32,
    )
    mask = wire_mask(
        probe.mask_encoding, probe.width, probe.height, (0, 0, probe.width, probe.height)
    )
    extension: dict[str, int | float] = {"seed": probe.seed}
    wire_codes = []
    try:
        images_edit = ManagedImagesEditSettings(
            mask_encoding="openai_alpha", extension_fields=("seed",)
        )
        app = create_editor_app(service, images_edit=images_edit)
        with configured_cudnn(torch, backend.config.allow_tf32), TestClient(app) as listener:

            def serve(request: httpx2.Request) -> httpx2.Response:
                received = listener.request(
                    request.method,
                    request.url.path,
                    content=request.read(),
                    headers=request.headers,
                )
                wire_codes.append(received.json()["error"]["code"])
                return httpx2.Response(received.status_code, content=received.content)

            with _openai_client(probe, _inner_transport=httpx2.MockTransport(serve)) as client:
                outcome = _call_edit(
                    client, probe, model=probe.model, mask=mask, extension=extension
                )
        assert wire_codes == [code]
        with pytest.raises(
            ImagesEditQualificationError,
            match=rf"^full edit failed with {status} {code}$",
        ):
            record_edit_case(
                probe,
                project_tmp,
                ExerciseResult(),
                CaseTimings(),
                name="full",
                outcome=outcome,
                extension=extension,
                references=(),
                fetch=lambda: {},
            )
        assert not (project_tmp / "candidate-full.png").exists()
    finally:
        service.close()


@pytest.mark.parametrize(
    ("code", "status"),
    [
        *EDITOR_FAILURE_STATUS.items(),
        ("mask_encoding_mismatch", 500),
        ("invalid_multipart", 400),
        ("output_format_unsupported", 400),
        ("edit_deadline_infeasible", 504),
        ("global_edit_disabled", 503),
        ("global_edit_evidence_invalid", 503),
        ("reference_generation_disabled", 503),
        ("gpu_lease_conflict", 503),
        ("startup_timed_out", 504),
    ],
)
def test_qualifier_keeps_the_served_code_and_status(code: str, status: int) -> None:
    probe = _probe("http://127.0.0.1:8101")
    transport = httpx2.MockTransport(
        lambda _: httpx2.Response(status, json={"error": {"code": code, "message": "raw detail"}})
    )
    with _openai_client(probe, _inner_transport=transport) as client:
        observed = _call_edit(client, probe, model=probe.model, mask=None, extension={})
    assert observed[:3] == (status, code, None)


def test_failure_status_order_is_stable_across_hash_seeds() -> None:
    """Every xdist worker collects the parametrization above, so its ids must agree."""

    root = Path(__file__).resolve().parents[2]
    orders = []
    for seed in ("1", "2"):
        env = {
            **os.environ,
            "PYTHONHASHSEED": seed,
            "PYTHONNOUSERSITE": "1",
            "PYTHONDONTWRITEBYTECODE": "1",
            "PYTHONPATH": (root / "src").as_posix(),
        }
        done = subprocess.run(
            [
                sys.executable,
                "-c",
                "import json; from image_correction.editor_failure import EDITOR_FAILURE_STATUS; "
                "print(json.dumps(list(EDITOR_FAILURE_STATUS.items())))",
            ],
            cwd=root,
            env=env,
            capture_output=True,
            text=True,
            timeout=300,
            check=False,
        )
        assert done.returncode == 0, done.stderr[-2000:]
        orders.append(json.loads(done.stdout.strip().splitlines()[-1]))
    assert orders[0] == orders[1]
    backend = []
    for code, status in orders[0]:
        if status != 500:
            break
        backend.append(code)
    assert len(backend) > 1 and backend == sorted(backend)


def test_batch_telemetry_keeps_known_backend_failures() -> None:
    assert {_service_batch_outcome(code) for code in EDITOR_FAILURE_STATUS} == set(
        EDITOR_FAILURE_STATUS
    )
    assert _service_batch_outcome("external_error") == "unrecognized_batch_outcome"


@given(st.text(min_size=0, max_size=64))
def test_unknown_codes_are_redacted_even_if_they_look_like_wire_codes(suffix: str) -> None:
    raw = httpx2.Response(500, json={"error": {"code": f"external_{suffix}"}}).content
    assert _refused_error_body(raw) == _refused_error_body(b"not a JSON response")


def test_a_reflected_credential_is_withheld_even_if_it_is_a_registered_code() -> None:
    key = "condition_output_size_mismatch"
    raw = {"error": {"code": key, "message": key}}
    inner = httpx2.MockTransport(lambda _: httpx2.Response(500, json=raw))
    transport = _boundary_transport(httpx2, inner, (key,), error_bodies=True, max_body_bytes=4096)
    with httpx2.Client(transport=transport) as client:
        received = client.get("http://127.0.0.1:8101/v1/images/edits")
    assert key.encode() not in received.content
    assert received.json()["error"]["code"] == "unrecognized_error_code"
