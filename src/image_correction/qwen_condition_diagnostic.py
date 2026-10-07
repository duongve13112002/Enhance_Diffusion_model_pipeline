"""Operator-only native-size diagnostic results in owned EditorProcess children."""

from __future__ import annotations

import base64
import hashlib
import io
import json
from collections.abc import Sequence
from typing import Any, Self

from PIL import Image
from pydantic import BaseModel, ConfigDict, Field, StrictBool, model_validator

from image_correction.json_depth import MAX_STORED_JSON_DEPTH, loads_bounded, validate_json_bounded

from .editor_contracts import EditorResult, EditRequest
from .editor_process import EditorProcessAdapter
from .editor_worker_protocol import EditorWorkerProtocolError, check_envelope
from .local_editor import EditorWorkItem, LocalEditorError, _request_seed, request_prompt_text
from .qwen21_editor import Qwen21RawInferenceItem, Qwen21ReferenceEditBackend
from .qwen_condition_size import QwenGeometryObservation


class QwenDiagnosticResult(BaseModel):
    """Never accepted as an EditorResult or production preservation candidate."""

    model_config = ConfigDict(extra="forbid", strict=True, frozen=True)
    diagnostic_only: StrictBool
    request_id: str
    source_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    raw_candidate_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    raw_png_base64: str
    geometry: QwenGeometryObservation

    @model_validator(mode="after")
    def native_candidate(self) -> Self:
        if self.diagnostic_only is not True:
            raise ValueError("diagnostic result must remain diagnostic_only")
        data = base64.b64decode(self.raw_png_base64, validate=True)
        if hashlib.sha256(data).hexdigest() != self.raw_candidate_sha256:
            raise ValueError("diagnostic raw candidate hash differs")
        with Image.open(io.BytesIO(data)) as image:
            if image.format != "PNG" or image.size != self.geometry.actual_output_size:
                raise ValueError("diagnostic raw candidate geometry differs")
        return self


def diagnostic_preflight(backend: Qwen21ReferenceEditBackend, request: EditRequest) -> None:
    if backend.config.condition_size_policy == "runtime_default":
        raise LocalEditorError("unsupported", "Diagnostic requires an explicit A or B policy.")
    if request.references or request.native_mask is not None or request.region_guide is not None:
        raise LocalEditorError("unsupported", "Diagnostic comparison takes only one source.")
    if type(request.seed) is not int:
        raise LocalEditorError("invalid_request", "Diagnostic requires an explicit seed.")
    backend._validate_request(request, diagnostic=True)


def diagnostic_inference(
    backend: Qwen21ReferenceEditBackend, request: EditRequest
) -> QwenDiagnosticResult:
    diagnostic_preflight(backend, request)
    source, _ = backend._decode_inputs(request)
    images, record = backend.infer_raw_observed(
        (Qwen21RawInferenceItem(request_prompt_text(request), source, _request_seed(request)),),
        diagnostic=True,
    )
    if record is None:
        raise LocalEditorError("missing_geometry_observations", "Diagnostic needs observations.")
    buffer = io.BytesIO()
    images[0].save(buffer, format="PNG", optimize=False)
    data = buffer.getvalue()
    if len(data) > backend.config.max_output_bytes:
        raise LocalEditorError("output_too_large", "Diagnostic output exceeds byte bound.")
    return QwenDiagnosticResult(
        diagnostic_only=True,
        request_id=request.request_id,
        source_sha256=request.source.descriptor.sha256,
        raw_candidate_sha256=hashlib.sha256(data).hexdigest(),
        raw_png_base64=base64.b64encode(data).decode("ascii"),
        geometry=record,
    )


class QwenDiagnosticProcess(EditorProcessAdapter):
    """Reuse owned IPC/deadlines/teardown with a separate diagnostic result parser."""

    def edit_batch(self, work_items: Sequence[EditorWorkItem]) -> tuple[EditorResult, ...]:
        raise LocalEditorError("unsupported", "Diagnostic results require the operator run method.")

    def _validate_batch(self, items: tuple[EditorWorkItem, ...]) -> None:
        if len(items) != 1 or not isinstance(self._admission, Qwen21ReferenceEditBackend):
            raise LocalEditorError("unsupported", "Diagnostic process requires one Qwen request.")
        request = items[0].request
        if (
            len(request.source.data) > self.config.max_image_bytes
            or len(request.source.data) > self.config.max_request_body_bytes
        ):
            raise LocalEditorError("request_too_large", "Diagnostic source exceeds input bound.")
        diagnostic_preflight(self._admission, request)

    def _command(self, generation: int) -> list[str]:
        command = super()._command(generation)
        launch = loads_bounded(command[-1], max_depth=MAX_STORED_JSON_DEPTH)
        launch["qwen_diagnostic"] = True
        command[-1] = json.dumps(launch, separators=(",", ":"))
        return command

    def _decode_generation_result(
        self, payload: dict[str, Any], requests: Sequence[EditRequest]
    ) -> tuple[QwenDiagnosticResult, ...]:
        check_envelope(payload, self._generation, "result", {"diagnostic_result"})
        raw = payload["diagnostic_result"]
        if not isinstance(raw, dict) or len(str(raw.get("raw_png_base64", ""))) > (
            4 * ((self.config.max_output_bytes + 2) // 3)
        ):
            raise EditorWorkerProtocolError("diagnostic output exceeds byte bound")
        result = validate_json_bounded(
            QwenDiagnosticResult, json.dumps(raw), max_depth=MAX_STORED_JSON_DEPTH
        )
        assert isinstance(self._admission, Qwen21ReferenceEditBackend)
        if (
            result.request_id != requests[0].request_id
            or result.source_sha256 != requests[0].source.descriptor.sha256
            or result.geometry.plan != self._admission.sizing_plan(requests[0], diagnostic=True)
        ):
            raise EditorWorkerProtocolError("diagnostic result binding differs")
        return (result,)

    def run(self, request: EditRequest) -> QwenDiagnosticResult:
        result = self._execute_batch((EditorWorkItem(request),))[0]
        if not isinstance(result, QwenDiagnosticResult):
            raise EditorWorkerProtocolError("diagnostic result type differs")
        return result
