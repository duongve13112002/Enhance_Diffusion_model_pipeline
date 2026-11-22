"""In-process child control-flow contracts with explicit runtime and stream doubles."""

from __future__ import annotations

import argparse
import base64
import hashlib
import io
import json
import sys
from contextlib import nullcontext
from dataclasses import asdict
from pathlib import Path
from types import ModuleType, SimpleNamespace

import pytest

import image_correction.sam3_adapter as adapter_module
import image_correction.sam3_worker as worker
from image_correction.sam3_adapter import Sam3AdapterConfig, Sam3AdapterError
from image_correction.sam3_contracts import (
    PixelBox,
    SamCandidate,
    SamProvenance,
    SamQuery,
    SamQueryResult,
    SamRequest,
    SamResponse,
    SamWorkItem,
)
from image_correction.sam3_process import worker_package_root
from image_correction.sam3_worker_protocol import (
    WorkerProtocolError,
    batch_payload,
    bounded_responses,
    check_diagnostic,
    encode_frame,
    failure_diagnostic,
    parse_report,
    parse_responses,
    read_frame,
)
from tests.support.precision import precision_backends
from tests.support.project_venv import build_project_venv_root


@pytest.fixture
def venv_root(project_tmp: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """A test-owned root whose ``.venv`` the in-process child sees as its interpreter prefix.

    The worker requires ``sys.prefix`` to be ``<root>/.venv``; a worktree has no such venv and
    reuses the canonical one by interpreter path, so the prefix is declared for the test root.
    """

    root = build_project_venv_root(project_tmp)
    patched = {**vars(sys), "prefix": str(root / ".venv"), "base_prefix": sys.base_prefix}
    monkeypatch.setattr(worker, "sys", SimpleNamespace(**patched))
    return root


def work_item() -> SamWorkItem:
    data = b"test-owned-image"
    return SamWorkItem(
        SamRequest(
            request_id="request",
            image_id="image",
            image_sha256=hashlib.sha256(data).hexdigest(),
            image_width=1,
            image_height=1,
            queries=(
                SamQuery(
                    query_id="query",
                    text="cup",
                    max_candidates=32,
                ),
            ),
            timeout_seconds=30.0,
        ),
        data,
    )


def launch_config(root: Path) -> dict[str, object]:
    adapter = asdict(
        Sam3AdapterConfig(
            allow_tf32=False,
            instance_threshold=0.5,
            mask_threshold=0.5,
            snapshot_path=root / "models/sam3",
            device="cpu",
            dtype="float32",
            attention_backend="sdpa",
            max_response_bytes=4096,
            ram_budget_bytes=4 << 30,
        )
    )
    adapter["snapshot_path"] = str(adapter["snapshot_path"])
    return {
        "project_root": str(root),
        "package_root": str(worker_package_root()),
        "adapter": adapter,
        "max_image_bytes": 1024,
        "max_frame_bytes": 4096,
        "max_response_bytes": 4096,
        "cpu_threads": 2,
        "startup_timeout_seconds": 30.0,
        "request_timeout_seconds": 45.0,
        "shutdown_seconds": 3.0,
        "kill_seconds": 4.0,
        "persistent": False,
    }


class FakeAdapter:
    def __init__(
        self,
        failure: Exception | None = None,
        responses: tuple[SamResponse, ...] | None = None,
        load_failure: Exception | None = None,
    ) -> None:
        self.failure = failure
        self.responses = responses
        self.load_failure = load_failure
        self.loads = 0
        self.closed = 0
        self.items: tuple[SamWorkItem, ...] = ()

    def process_batch(self, items: tuple[SamWorkItem, ...]) -> tuple[SamResponse, ...]:
        self.items = items
        if self.failure is not None:
            raise self.failure
        if self.responses is not None:
            return self.responses
        return tuple(
            SamResponse(
                request_id=item.request.request_id,
                image_id=item.request.image_id,
                results=tuple(
                    SamQueryResult(query_id=query.query_id, status="not_detected")
                    for query in item.request.queries
                ),
                provenance=SamProvenance(
                    tf32={
                        "requested_allow_tf32": False,
                        "cuda_matmul_allow_tf32": False,
                        "cudnn_allow_tf32": False,
                        "cuda_matmul_fp32_tf32": False,
                        "cpu_mkldnn_untouched": True,
                    },
                    model_revision="3c879f39826c281e95690f02c7821c4de09afae7",
                    transformers_version="5.17.0",
                    device="cpu",
                    dtype="float32",
                ),
            )
            for item in items
        )

    def load(self) -> None:
        self.loads += 1
        if self.load_failure is not None:
            raise self.load_failure

    def unload(self) -> None:
        self.closed += 1


def read_ready(output: io.BytesIO, generation: int) -> None:
    """Consume the readiness frame that precedes every post-load result or error."""

    assert read_frame(output, 4096) == {
        "version": "sam3-worker-1",
        "generation": generation,
        "kind": "ready",
    }


def install_doubles(monkeypatch: pytest.MonkeyPatch, adapter: FakeAdapter) -> list[tuple[str, int]]:
    calls: list[tuple[str, int]] = []
    torch = ModuleType("torch")
    # Labelled Torch global-state double: the child initializes precision ownership itself.
    torch.backends = precision_backends()
    torch.get_float32_matmul_precision = lambda: "highest"
    torch.set_num_threads = lambda value: calls.append(("intra", value))
    torch.set_num_interop_threads = lambda value: calls.append(("inter", value))
    monkeypatch.setitem(__import__("sys").modules, "torch", torch)
    monkeypatch.setattr(adapter_module, "Sam3Adapter", lambda _: adapter)
    return calls


def test_child_validates_frame_binds_runtime_returns_result_and_unloads(
    venv_root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    adapter = FakeAdapter()
    calls = install_doubles(monkeypatch, adapter)
    source = io.BytesIO(encode_frame(batch_payload((work_item(),), 4), 4096))
    output = io.BytesIO()
    assert worker._run_generation(json.dumps(launch_config(venv_root)), 4, source, output) == 0
    assert calls == [("intra", 2), ("inter", 2)]
    assert adapter.items == (work_item(),)
    assert adapter.closed == 1 and adapter.loads == 1
    output.seek(0)
    read_ready(output, 4)
    assert parse_responses(read_frame(output, 4096), 4, (work_item(),))[0].request_id == "request"


def _candidate_response(*, mask_bytes: int) -> SamResponse:
    png = b"x" * mask_bytes
    candidate = SamCandidate(
        candidate_id="query-0000-testmask",
        query_id="query",
        score=0.9,
        box=PixelBox(x0=0, y0=0, x1=1, y1=1),
        area_pixels=1,
        mask_png_base64=base64.b64encode(png).decode("ascii"),
        mask_sha256=hashlib.sha256(png).hexdigest(),
    )
    return SamResponse(
        request_id="request",
        image_id="image",
        results=(SamQueryResult(query_id="query", status="detected", candidates=(candidate,)),),
        provenance=SamProvenance(
            tf32={
                "requested_allow_tf32": False,
                "cuda_matmul_allow_tf32": False,
                "cudnn_allow_tf32": False,
                "cuda_matmul_fp32_tf32": False,
                "cpu_mkldnn_untouched": True,
            },
            model_revision="3c879f39826c281e95690f02c7821c4de09afae7",
            transformers_version="5.17.0",
            device="cpu",
            dtype="float32",
        ),
    )


# Test-only: mandatory TF32 provenance must fit, while the retained mask does not.
SMALL_RESPONSE_BUDGET = 768


def test_response_budget_returns_explicit_outcome_without_partial_candidates() -> None:
    original = _candidate_response(mask_bytes=1024)
    limited = bounded_responses((original,), generation=1, max_response_bytes=SMALL_RESPONSE_BUDGET)

    assert limited[0].results[0].status == "resource_limited"
    assert limited[0].results[0].candidates == ()
    payload = {
        "version": "sam3-worker-1",
        "generation": 1,
        "kind": "result",
        "responses": [response.model_dump(mode="json") for response in limited],
    }
    assert len(encode_frame(payload, SMALL_RESPONSE_BUDGET)) - 4 <= SMALL_RESPONSE_BUDGET


def test_child_applies_response_budget_before_writing_its_frame(
    venv_root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    adapter = FakeAdapter(responses=(_candidate_response(mask_bytes=1024),))
    install_doubles(monkeypatch, adapter)
    config = launch_config(venv_root)
    config["max_response_bytes"] = SMALL_RESPONSE_BUDGET
    adapter_config = config["adapter"]
    assert isinstance(adapter_config, dict)
    adapter_config["max_response_bytes"] = SMALL_RESPONSE_BUDGET
    source = io.BytesIO(encode_frame(batch_payload((work_item(),), 1), 4096))
    output = io.BytesIO()

    assert worker._run_generation(json.dumps(config), 1, source, output) == 0
    output.seek(0)
    read_ready(output, 1)
    payload = read_frame(output, 4096)
    assert len(encode_frame(payload, SMALL_RESPONSE_BUDGET)) - 4 <= SMALL_RESPONSE_BUDGET
    response = parse_responses(payload, 1, (work_item(),))[0]
    assert response.results[0].status == "resource_limited"
    assert response.results[0].candidates == ()


@pytest.mark.parametrize(
    "failure,code",
    [
        (MemoryError("private test detail"), "out_of_memory"),
        (Sam3AdapterError("out_of_memory", "private test detail"), "out_of_memory"),
        (Sam3AdapterError("setup_required", "private test detail"), "setup_required"),
        (RuntimeError("private test detail"), "runtime_failed"),
    ],
)
def test_child_failure_is_redacted_and_still_unloads(
    venv_root: Path, monkeypatch: pytest.MonkeyPatch, failure: Exception, code: str
) -> None:
    adapter = FakeAdapter(failure)
    install_doubles(monkeypatch, adapter)
    source = io.BytesIO(encode_frame(batch_payload((work_item(),), 1), 4096))
    output = io.BytesIO()
    assert worker._run_generation(json.dumps(launch_config(venv_root)), 1, source, output) == 1
    assert adapter.closed == 1
    output.seek(0)
    read_ready(output, 1)
    payload = read_frame(output, 4096)
    assert payload["code"] == code
    assert payload["diagnostic"] == failure_diagnostic(failure)
    assert "private test detail" not in repr(payload)


def test_child_load_failure_reports_error_without_readiness(
    venv_root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    adapter = FakeAdapter(load_failure=Sam3AdapterError("setup_required", "private test detail"))
    install_doubles(monkeypatch, adapter)
    source = io.BytesIO(encode_frame(batch_payload((work_item(),), 1), 4096))
    output = io.BytesIO()
    assert worker._run_generation(json.dumps(launch_config(venv_root)), 1, source, output) == 1
    assert adapter.closed == 1 and not adapter.items
    output.seek(0)
    payload = read_frame(output, 4096)
    assert payload["kind"] == "error" and payload["code"] == "setup_required"
    assert output.read() == b""


@pytest.mark.parametrize(
    "invalid", ["unknown_field", "wrong_venv", "invalid_frame", "invalid_json", "invalid_budget"]
)
def test_child_rejects_setup_or_protocol_before_runtime_load(
    venv_root: Path, monkeypatch: pytest.MonkeyPatch, invalid: str
) -> None:
    adapter = FakeAdapter()
    calls = install_doubles(monkeypatch, adapter)
    config = launch_config(venv_root)
    if invalid == "unknown_field":
        config["url"] = "https://untrusted.invalid"
    elif invalid == "wrong_venv":
        monkeypatch.setattr(
            worker,
            "sys",
            SimpleNamespace(
                prefix=str(venv_root), base_prefix=str(venv_root), stderr=io.StringIO()
            ),
        )
    elif invalid == "invalid_budget":
        config["max_frame_bytes"] = 0
    source = (
        io.BytesIO(b"BAD!")
        if invalid == "invalid_frame"
        else io.BytesIO(encode_frame(batch_payload((work_item(),), 1), 4096))
    )
    output = io.BytesIO()
    launch = "{" if invalid == "invalid_json" else json.dumps(config)
    assert worker._run_generation(launch, 1, source, output) == 1
    assert not calls and not adapter.items and adapter.closed == 0
    output.seek(0)
    assert read_frame(output, 4096)["code"] == "runtime_failed"


def test_broken_output_pipe_cannot_skip_adapter_cleanup(
    venv_root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    class BrokenPipe(io.BytesIO):
        def write(self, value: bytes) -> int:
            raise BrokenPipeError("test-owned pipe")

    adapter = FakeAdapter()
    install_doubles(monkeypatch, adapter)
    source = io.BytesIO(encode_frame(batch_payload((work_item(),), 1), 4096))
    assert (
        worker._run_generation(json.dumps(launch_config(venv_root)), 1, source, BrokenPipe()) == 1
    )
    assert adapter.closed == 1


@pytest.mark.parametrize("platform", ["win32", "linux", "unsupported"])
def test_entrypoint_establishes_ownership_and_isolates_stdout_before_runtime(
    venv_root: Path, monkeypatch: pytest.MonkeyPatch, platform: str
) -> None:
    calls: list[object] = []
    adapter = FakeAdapter()
    install_doubles(monkeypatch, adapter)
    source = io.BytesIO(encode_frame(batch_payload((work_item(),), 1), 4096))
    output = io.BytesIO()
    monkeypatch.setattr(
        argparse.ArgumentParser,
        "parse_args",
        lambda _: SimpleNamespace(
            parent_pid=42,
            generation=1,
            launch=json.dumps(launch_config(venv_root)),
        ),
    )
    monkeypatch.setattr(
        worker,
        "sys",
        SimpleNamespace(
            platform=platform,
            prefix=str(venv_root / ".venv"),
            base_prefix=str(venv_root / "base"),
            stdin=SimpleNamespace(buffer=source),
            stdout=SimpleNamespace(fileno=lambda: 1),
            stderr=SimpleNamespace(fileno=lambda: 2),
        ),
    )
    monkeypatch.setattr(
        worker, "establish_linux_parent_death", lambda pid: calls.append(("parent_death", pid))
    )
    monkeypatch.setattr(
        worker,
        "os",
        SimpleNamespace(
            dup=lambda fd: calls.append(("dup", fd)) or 3,
            dup2=lambda source, target: calls.append(("redirect", source, target)),
            fdopen=lambda fd, mode, **kwargs: nullcontext(output),
        ),
    )
    result = worker.main()
    if platform == "unsupported":
        assert result == 2 and not calls and not adapter.items
    else:
        assert result == 0 and adapter.closed == 1
        if platform == "linux":
            assert calls[0] == ("parent_death", 42)
        assert calls[-2:] == [("dup", 1), ("redirect", 2, 1)]


def _install_memory(monkeypatch: pytest.MonkeyPatch, rss: int | None) -> None:
    """Labelled double of the worker's own memory counters (CPU device: no CUDA facts)."""

    import image_correction.process_memory as memory

    def resident() -> int:
        if rss is None:
            raise memory.ProcessMemoryError("unmeasurable")
        return rss

    monkeypatch.setattr(memory, "process_resident_bytes", resident)


def _persistent_launch(root: Path) -> str:
    return json.dumps({**launch_config(root), "persistent": True})


def test_persistent_child_reports_after_ready_and_after_every_result_until_eof(
    venv_root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    adapter = FakeAdapter()
    install_doubles(monkeypatch, adapter)
    _install_memory(monkeypatch, 123)
    batch = encode_frame(batch_payload((work_item(),), 2), 4096)
    source = io.BytesIO(batch + batch)
    output = io.BytesIO()
    assert worker._run_generation(_persistent_launch(venv_root), 2, source, output) == 0
    assert adapter.loads == 1 and adapter.closed == 1
    output.seek(0)
    read_ready(output, 2)
    for index in range(3):
        report = parse_report(read_frame(output, 4096), 2)
        assert report is not None and report.rss_bytes == 123 and report.cuda_reserved_bytes is None
        if index < 2:
            assert parse_responses(read_frame(output, 4096), 2, (work_item(),))
    assert output.read() == b""


def test_persistent_child_that_cannot_measure_itself_reports_nothing(
    venv_root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    install_doubles(monkeypatch, FakeAdapter())
    _install_memory(monkeypatch, None)
    source = io.BytesIO(encode_frame(batch_payload((work_item(),), 1), 4096))
    output = io.BytesIO()
    assert worker._run_generation(_persistent_launch(venv_root), 1, source, output) == 0
    output.seek(0)
    read_ready(output, 1)
    assert parse_report(read_frame(output, 4096), 1) is None


def test_persistent_child_failure_on_a_later_batch_reports_error_and_unloads(
    venv_root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    adapter = FakeAdapter()
    install_doubles(monkeypatch, adapter)
    _install_memory(monkeypatch, 5)
    source = io.BytesIO(encode_frame(batch_payload((work_item(),), 1), 4096) + b"BAD!")
    output = io.BytesIO()
    assert worker._run_generation(_persistent_launch(venv_root), 1, source, output) == 1
    assert adapter.closed == 1
    output.seek(0)
    read_ready(output, 1)
    parse_report(read_frame(output, 4096), 1)
    parse_responses(read_frame(output, 4096), 1, (work_item(),))
    parse_report(read_frame(output, 4096), 1)
    assert read_frame(output, 4096)["kind"] == "error"


def test_non_boolean_persistent_launch_value_is_refused_before_load(
    venv_root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    adapter = FakeAdapter()
    install_doubles(monkeypatch, adapter)
    config = {**launch_config(venv_root), "persistent": "yes"}
    output = io.BytesIO()
    source = io.BytesIO(encode_frame(batch_payload((work_item(),), 1), 4096))
    assert worker._run_generation(json.dumps(config), 1, source, output) == 1
    assert adapter.loads == 0


def test_report_frame_validation_is_strict() -> None:
    from image_correction.sam3_worker_protocol import WorkerProtocolError, envelope

    good = {"rss_bytes": 1, "cuda_reserved_bytes": 1, "cuda_free_bytes": 2, "cuda_total_bytes": 3}
    assert parse_report(envelope(1, "report", report=good), 1) is not None
    for bad in (
        {**good, "rss_bytes": 0},
        {**good, "rss_bytes": True},
        {**good, "cuda_free_bytes": None},
        {**good, "extra": 1},
        {**good, "cuda_total_bytes": -1},
        "x",
    ):
        with pytest.raises(WorkerProtocolError):
            parse_report(envelope(1, "report", report=bad), 1)
    with pytest.raises(WorkerProtocolError):
        parse_report(envelope(2, "report", report=good), 1)


def test_child_refuses_another_package_origin_and_logs_only_names(
    venv_root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A child importing another ``image_correction`` than its parent is ``setup_required``
    before any frame is read; its owned log names the failure without any payload."""

    adapter = FakeAdapter()
    calls = install_doubles(monkeypatch, adapter)
    log = io.StringIO()
    monkeypatch.setattr(worker.sys, "stderr", log)
    config = launch_config(venv_root)
    config["package_root"] = str(venv_root)
    source = io.BytesIO(encode_frame(batch_payload((work_item(),), 1), 4096))
    output = io.BytesIO()
    assert worker._run_generation(json.dumps(config), 1, source, output) == 1
    assert not calls and not adapter.items
    output.seek(0)
    payload = read_frame(output, 4096)
    assert payload["code"] == "setup_required"
    assert payload["diagnostic"] == "WorkerSetupError:setup_required"
    assert log.getvalue() == (
        "sam3_worker_failed code=setup_required error=WorkerSetupError:setup_required\n"
    )
    assert source.tell() == 0


def test_child_names_a_refused_contract_request_in_its_log(
    venv_root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The live failure class: a batch the child's contract refuses is ``runtime_failed``
    with a named cause in the owned log and frame (no request text)."""

    adapter = FakeAdapter()
    install_doubles(monkeypatch, adapter)
    log = io.StringIO()
    monkeypatch.setattr(worker.sys, "stderr", log)
    batch = batch_payload((work_item(),), 1)
    batch["items"][0]["request"]["schema_version"] = "9.9"
    source = io.BytesIO(encode_frame(batch, 4096))
    output = io.BytesIO()
    assert worker._run_generation(json.dumps(launch_config(venv_root)), 1, source, output) == 1
    output.seek(0)
    payload = read_frame(output, 4096)
    assert payload["code"] == "runtime_failed"
    assert payload["diagnostic"] == "WorkerProtocolError<-ValidationError"
    assert "error=WorkerProtocolError<-ValidationError" in log.getvalue()
    assert "cup" not in log.getvalue() and "9.9" not in log.getvalue()


def test_failure_diagnostic_names_only_and_parent_refuses_other_text() -> None:
    class OddError(RuntimeError):
        code = "Not A Code"

    assert failure_diagnostic(OddError("secret")) == "OddError"
    assert failure_diagnostic(Sam3AdapterError("inference_failed", "secret")) == (
        "Sam3AdapterError:inference_failed"
    )
    unnamed = type("Ünnamed", (RuntimeError,), {})
    assert failure_diagnostic(unnamed("secret")) == "unnamed"
    assert check_diagnostic("unnamed") == "unnamed"
    for value in ("", "a b", "Error: secret", "X" * 65, None, 1, "A:b<-C<-D"):
        with pytest.raises(WorkerProtocolError):
            check_diagnostic(value)
