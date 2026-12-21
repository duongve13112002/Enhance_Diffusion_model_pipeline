"""Offline tests for L40S rental evidence selection and qualification transport."""

from __future__ import annotations

import hashlib
import json
import os
import select
import signal
import subprocess
import sys
import time
from argparse import Namespace
from collections.abc import Callable, Iterator
from contextlib import contextmanager, nullcontext
from dataclasses import dataclass, field, replace
from pathlib import Path
from tempfile import NamedTemporaryFile
from types import FrameType
from typing import Any

import pytest
from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st
from PIL import Image

from image_correction import (
    flux2_smoke,
    images_edit_served_evidence,
    managed_service_server,
    private_flux_evaluation,
    qwen21_qualification,
    vast_host,
)
from image_correction import (
    images_edit_qualification as driver,
)
from image_correction.config import (
    ResolvedRuntimeSettings,
    load_profile_yaml,
    load_service_settings,
)
from image_correction.openai_images_editor import OpenAIImagesEditCapabilityEvidence
from image_correction.owned_service_diagnostics import select_listener
from image_correction.vast_flow_profile import (
    DEFAULT_SPEC,
    bind_evidence,
    load_spec,
    lookup,
    sha_key,
)
from scripts.vast import qualify_images_edit as adapter

ROOT = Path(__file__).resolve().parents[2]
FLUX = "flux2-klein"
QWEN = "qwen-image"
ROUTES = {"flux": FLUX, "qwen": QWEN}
REPORTS = {
    "flux": ("flux-base/flux2-qualification.json", "flux-service/flux2-service-concurrency.json"),
    "qwen": ("qwen-base/qwen21-qualification.json", "qwen-service/qwen21-service-concurrency.json"),
}
QWEN_HTTP = "qwen-http/qwen21-http-qualification.json"


def _digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _synthetic_success(
    root: Path, output: Path, before_evidence: Callable[[], None] = lambda: None
) -> dict[str, str]:
    output.mkdir()
    report = output / images_edit_served_evidence.REPORT_NAME
    evidence = output / driver.EVIDENCE_NAME
    report_sha = driver._write_new(
        report, b'{"synthetic_report":true,"passed":true,"evidence_type":"http_gpu_live"}'
    )
    before_evidence()
    evidence_sha = driver._write_new(
        evidence, json.dumps({"synthetic_evidence": True, "report_sha256": report_sha}).encode()
    )
    return {
        "status": "passed",
        "report": report.relative_to(root).as_posix(),
        "report_sha256": report_sha,
        "evidence": evidence.relative_to(root).as_posix(),
        "evidence_sha256": evidence_sha,
    }


@dataclass(frozen=True)
class Rental:
    root: Path
    directory: Path
    config: Path
    spec: Path
    host: vast_host.HostProfile = field(repr=False)

    def args(self, family: str) -> list[str]:
        context = vast_host._plan_context(
            self.host,
            self.root,
            self.directory,
            Namespace(
                python=None,
                config=self.config.relative_to(self.root).as_posix(),
                embedding_config="configs/services/vast-embedding.local.yaml",
                host_profile="configs/vast/l40s-host.json",
            ),
        )
        source = self.root / context["source_image"]
        steps = {step.step_id: step for step in self.host.steps}
        command = vast_host.format_command(steps[f"requal-{family}-images-edit"].command, context)
        assert command[:3] == [
            "bash",
            "scripts/vast/with_source_digest.sh",
            context["source_image"],
        ]
        assert command[4:6] == ["-B", "scripts/vast/qualify_images_edit.py"]
        return [*command[6:], "--source-sha256", _digest(source)]

    def report(self, relative: str, content: bytes | None = None) -> Path:
        path = self.directory / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        raw = content if content is not None else json.dumps({"synthetic": relative}).encode()
        path.write_bytes(raw)
        return path

    def set_report(self, row_id: str, report: str | None) -> None:
        spec = json.loads(self.spec.read_bytes())
        for group in spec["evidence"].values():
            for row in group:
                if row["id"] == row_id:
                    row["report"] = report
        self.spec.write_text(json.dumps(spec), encoding="utf-8")

    def allow_http_fixture(self) -> None:
        self.set_report("qwen-http", QWEN_HTTP)

    def staged(self) -> list[Path]:
        return list(self.config.parent.glob(".vast-images-edit-*.local.yaml"))


@pytest.fixture
def rental(tmp_path: Path) -> Rental:
    root = tmp_path.resolve()
    directory = root / "runs" / "vast" / "rental"
    directory.mkdir(parents=True)
    host = vast_host.load_host_profile(ROOT / "configs/vast/l40s-host.json")
    config = root / "configs" / "evaluation" / "vast-l40s.local.yaml"
    config.parent.mkdir(parents=True)
    text = (ROOT / "configs/dev.yaml").read_text(encoding="utf-8")
    config.write_text(vast_host.render_vast_profile(text, host), encoding="utf-8")
    spec = root / DEFAULT_SPEC
    spec.parent.mkdir(parents=True)
    spec.write_bytes((ROOT / DEFAULT_SPEC).read_bytes())
    for index, name in enumerate(("source_image", "reference_image_0", "reference_image_1")):
        path = root / host.inputs[name]
        path.parent.mkdir(parents=True, exist_ok=True)
        Image.new("RGB", (1536, 1024), (12 * index, 80, 120)).save(path)
    return Rental(root, directory, config, spec, host)


def _assert_selected_paths(rental: Rental, resolved: ResolvedRuntimeSettings, family: str) -> None:
    route = ROUTES[family]
    local = resolved.settings.editor.local_services[route]
    service = local.service
    assert service is not None
    child_api = select_listener(resolved, "editor", service.service_id)
    assert child_api == service
    for prefix, relative in zip(
        ("capability_evidence", "concurrency_evidence"), REPORTS[family], strict=True
    ):
        path, raw = managed_service_server._verified_evidence(
            resolved, child_api, prefix, component_key=f"editor_route:{route}:{prefix}"
        )
        assert path == rental.directory / relative
        assert raw == path.read_bytes()


@pytest.mark.parametrize("family", ["flux", "qwen"])
def test_host_command_binds_only_selected_listener_for_real_cli_and_child(
    rental: Rental, family: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    for name in REPORTS[family]:
        rental.report(name)
    route = ROUTES[family]
    steps = {step.step_id: step for step in rental.host.steps}
    prereq = "plan-qwen-http" if family == "qwen" else "plan-flux-service"
    assert steps[f"requal-{family}-images-edit"].depends_on == (prereq,)
    assert steps[f"plan-{family}-service"].depends_on == (f"plan-{family}-live",)
    if family == "qwen":
        rental.allow_http_fixture()
        rental.report(QWEN_HTTP)
    original = rental.config.read_bytes()
    seen: list[Path] = []

    def owner(
        parent: ResolvedRuntimeSettings,
        plan: driver.ImagesEditQualificationPlan,
        *,
        config_path: Path,
        mode: driver.ServedQualificationMode,
    ) -> dict[str, str]:
        # The owned process is doubled. Parent planning, child loading and byte validators are real.
        baseline = driver.MICRO_BATCH_MODE
        assert (
            replace(mode, exercise=baseline.exercise, build_evidence=baseline.build_evidence)
            == baseline
        )
        seen.append(config_path)
        assert config_path != rental.config and rental.staged() == [config_path]
        child = load_service_settings(config_path, rental.root, "editor")
        assert parent.settings == child.settings
        assert plan.route_id == f"{route}-images-edit"
        local = child.settings.editor.local_services[route]
        assert plan.local == local and local.service is not None
        assert select_listener(child, "editor", plan.service_id) == local.service
        _assert_selected_paths(rental, child, family)

        before = load_profile_yaml(original.decode())
        after = load_profile_yaml(config_path.read_text(encoding="utf-8"))
        for proof in ("capability", "concurrency"):
            api = after["editor"]["local_services"][route]["service"]
            prior = before["editor"]["local_services"][route]["service"]
            for suffix in ("path", "sha256"):
                key = f"{proof}_evidence_{suffix}"
                assert api[key] != prior[key]
                api[key] = prior[key]
        if family == "qwen":
            for index, reference in enumerate(plan.references):
                expected = rental.root / rental.host.inputs[f"reference_image_{index}"]
                assert reference.path == expected and reference.sha256 == _digest(expected)
            assert len(plan.references) == 2
            managed = child.settings.editor.services[route]
            path, raw = managed_service_server._verified_evidence(
                child, managed, "http_evidence", component_key=f"editor_route:{route}:http_evidence"
            )
            assert path == rental.directory / QWEN_HTTP and raw == path.read_bytes()
            assert child.component_paths[f"editor_route:{route}:http_output"] == path.parent
            for key in ("http_evidence_path", "http_evidence_sha256"):
                after["editor"]["services"][route][key] = before["editor"]["services"][route][key]
            after["editor"]["services"][route]["http_qualification"]["output_directory"] = before[
                "editor"
            ]["services"][route]["http_qualification"]["output_directory"]
        else:
            assert plan.references == ()
        assert after == before
        assert plan.output_directory.parent == rental.directory
        return _synthetic_success(rental.root, plan.output_directory)

    monkeypatch.setattr(driver, "run_images_edit_qualification", owner)
    assert adapter.main(rental.args(family)) == 0
    assert len(seen) == 1
    assert rental.staged() == [] and rental.config.read_bytes() == original


@pytest.mark.parametrize("family", ["flux", "qwen"])
def test_real_parent_and_managed_child_refuse_unrelated_report_content(
    rental: Rental, family: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    expected = [rental.report(path) for path in REPORTS[family]]
    route = ROUTES[family]
    route_validator: Callable[[ResolvedRuntimeSettings, str], object]
    route_error: type[RuntimeError]
    if family == "qwen":
        rental.allow_http_fixture()
        rental.report(QWEN_HTTP)
        route_validator = qwen21_qualification.load_qwen21_route_binding
        route_error = qwen21_qualification.Qwen21QualificationError
        route_message = "Qwen report is invalid"
        base_module: Any = qwen21_qualification
        parser_name, parser_error = "_read_model", "Qwen"
        monkeypatch.setattr(qwen21_qualification, "configured_package_identity", lambda *_: None)
    else:
        route_validator = private_flux_evaluation.load_flux_route_binding
        route_error = private_flux_evaluation.FluxRouteError
        route_message = "FLUX qualification evidence is invalid"
        base_module = flux2_smoke
        parser_name, parser_error = "_read_json", "FLUX"
        monkeypatch.setattr(private_flux_evaluation, "configured_package_identity", lambda *_: None)
        monkeypatch.setattr(flux2_smoke, "_verified_package", lambda *_: None)
    read_report = getattr(base_module, parser_name)
    seen: list[Path] = []

    def parse(path: Path, model: type[Any]) -> Any:
        seen.append(path)
        return read_report(path, model)

    opened: list[Path] = []
    verify = managed_service_server._verified_evidence

    def check(*args: Any, **kwargs: Any) -> tuple[Path, bytes]:
        result = verify(*args, **kwargs)
        opened.append(result[0])
        return result

    phase: list[str] = []

    def validate(
        parent: ResolvedRuntimeSettings,
        plan: driver.ImagesEditQualificationPlan,
        *,
        config_path: Path,
        mode: driver.ServedQualificationMode,
    ) -> dict[str, str]:
        with pytest.raises(RuntimeError, match=parser_error):
            driver.listener_process_config(parent, plan.local)
        child = load_service_settings(config_path, rental.root, "editor")
        assert select_listener(child, "editor", plan.service_id) == plan.local.service
        with pytest.raises(route_error, match=route_message):
            route_validator(child, route)
        phase.append("refused")
        raise driver.ImagesEditQualificationError("synthetic qualification refused by both readers")

    monkeypatch.setattr(base_module, parser_name, parse)
    monkeypatch.setattr(managed_service_server, "_verified_evidence", check)
    monkeypatch.setattr(driver, "run_images_edit_qualification", validate)
    assert adapter.main(rental.args(family)) == 2
    assert phase == ["refused"]
    assert opened == expected
    assert seen == [expected[0], expected[0]]
    assert rental.staged() == []


@pytest.mark.parametrize("declared", [True, False])
def test_qwen_missing_http_refuses_before_staging_even_with_historical_proof(
    rental: Rental,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
    declared: bool,
) -> None:
    for name in REPORTS["qwen"]:
        rental.report(name)
    if not declared:
        rental.report(QWEN_HTTP)
        rental.set_report("qwen-http", None)
    original = load_profile_yaml(rental.config.read_text(encoding="utf-8"))
    old_http = rental.root / lookup(original, f"editor.services.{QWEN}.http_evidence_path")
    old_http.parent.mkdir(parents=True, exist_ok=True)
    old_http.write_bytes(b"historical synthetic HTTP proof")
    monkeypatch.setattr(
        driver,
        "run_images_edit_qualification",
        lambda *_args, **_kwargs: pytest.fail("missing declaration reached driver"),
    )
    assert adapter.main(rental.args("qwen")) == 2
    assert f"editor.services.{QWEN}.http_evidence_path" in capsys.readouterr().err
    assert rental.staged() == []


@pytest.mark.parametrize(
    "problem",
    [
        "missing",
        "hardlink",
        "output",
        "foreign-output",
        "rental",
        "wrong-route",
        "aliased-report",
        "traversal",
    ],
)
def test_refuses_mixed_or_unsafe_rental_inputs_before_staging(
    rental: Rental,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
    problem: str,
) -> None:
    args = rental.args("flux")
    base_name, server_name = REPORTS["flux"]
    base = rental.report(base_name)
    server = rental.report(server_name)
    if problem in {"hardlink", "missing"}:
        sibling = rental.directory.parent / "other-rental" / server_name
        sibling.parent.mkdir(parents=True)
        server.rename(sibling)
        if problem == "hardlink":
            os.link(sibling, server)
        expected = "same-rental report is unavailable"
    elif problem == "output":
        (rental.root / args[args.index("--output-dir") + 1]).mkdir()
        expected = "output must be new"
    elif problem == "foreign-output":
        args[args.index("--output-dir") + 1] = "runs/vast/other-rental/edit"
        expected = "output must be new"
    elif problem == "rental":
        args[args.index("--run-dir") + 1] = str(base.parent)
        expected = "direct directory under runs/vast"
    elif problem == "aliased-report":
        rental.set_report("flux-service-concurrency", base_name)
        expected = "distinct evidence slots"
    elif problem == "traversal":
        rental.set_report("flux-service-concurrency", f"../other-rental/{server_name}")
        expected = "plain project-relative path"
    else:
        args[args.index("--route-id") + 1] = FLUX
        expected = "enabled openai_images_edit route"
    monkeypatch.setattr(
        driver,
        "run_images_edit_qualification",
        lambda *_args, **_kwargs: pytest.fail("invalid input reached driver"),
    )
    assert adapter.main(args) == 2
    assert expected in capsys.readouterr().err
    assert rental.staged() == []


def test_reference_enabled_route_refuses_incomplete_pair_before_staging(
    rental: Rental, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    rental.allow_http_fixture()
    for name in (*REPORTS["qwen"], QWEN_HTTP):
        rental.report(name)
    args = rental.args("qwen")
    index = args.index("--reference")
    del args[index : index + 2]
    monkeypatch.setattr(
        driver,
        "run_images_edit_qualification",
        lambda *_args, **_kwargs: pytest.fail("incomplete references reached driver"),
    )
    assert adapter.main(args) == 2
    assert "ordered references must match" in capsys.readouterr().err
    assert rental.staged() == []


@pytest.mark.parametrize(
    "argument", ["--config", "--route-id", "--output-dir", "--conf", "--reference-sha256"]
)
def test_refuses_ambiguous_or_shadowed_cli_argument(
    rental: Rental, capsys: pytest.CaptureFixture[str], argument: str
) -> None:
    with pytest.raises(SystemExit) as error:
        adapter.main([*rental.args("flux"), argument, "shadow"])
    assert error.value.code == 2
    assert argument in capsys.readouterr().err
    assert rental.staged() == []


def test_child_refuses_report_changed_after_staging_and_profile_is_cleaned(
    rental: Rental, monkeypatch: pytest.MonkeyPatch
) -> None:
    for name in REPORTS["flux"]:
        rental.report(name)

    def changed(*_args: Any, config_path: Path, **_kwargs: Any) -> dict[str, str]:
        child = load_service_settings(config_path, rental.root, "editor")
        rental.report(REPORTS["flux"][0], b"changed synthetic bytes")
        with pytest.raises(managed_service_server.ManagedServiceServerError, match="evidence"):
            _assert_selected_paths(rental, child, "flux")
        raise driver.ImagesEditQualificationError("synthetic child refused changed bytes")

    monkeypatch.setattr(driver, "run_images_edit_qualification", changed)
    assert adapter.main(rental.args("flux")) == 2
    assert rental.staged() == []


def test_staged_profile_is_cleaned_on_interrupt(
    rental: Rental, monkeypatch: pytest.MonkeyPatch
) -> None:
    for name in REPORTS["flux"]:
        rental.report(name)

    def interrupted(*_args: Any, **_kwargs: Any) -> dict[str, str]:
        assert len(rental.staged()) == 1
        raise KeyboardInterrupt

    monkeypatch.setattr(driver, "run_images_edit_qualification", interrupted)
    with pytest.raises(KeyboardInterrupt):
        adapter.main(rental.args("flux"))
    assert rental.staged() == []


@pytest.mark.parametrize("during", ["staging", "driver", "teardown"])
def test_sigterm_cancels_qualification_and_releases_stage(rental: Rental, during: str) -> None:
    for name in REPORTS["flux"]:
        rental.report(name)
    marker = rental.directory / "signal-probe"
    with subprocess.Popen(
        [
            sys.executable,
            "-B",
            "-X",
            "faulthandler",
            str(Path(__file__).resolve()),
            str(marker),
            during,
            *rental.args("flux"),
        ],
        cwd=ROOT,
        env={**os.environ, "PYTHONPATH": os.pathsep.join((str(ROOT / "src"), str(ROOT)))},
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        start_new_session=sys.platform == "linux",
    ) as process:
        try:
            if during != "staging" and sys.platform == "linux":
                deadline = time.monotonic() + 30
                while not marker.is_file() and process.poll() is None:
                    assert time.monotonic() < deadline, "synthetic driver did not start"
                    time.sleep(0.02)
                if process.poll() is None:
                    assert len(rental.staged()) == 1
                    os.killpg(process.pid, signal.SIGTERM)
            stdout, stderr = process.communicate(timeout=30)
        finally:
            if process.poll() is None:
                process.kill()
                process.wait(timeout=5)
    assert process.returncode == 128 + signal.SIGTERM, (stdout, stderr)
    assert marker.is_file()
    assert marker.with_suffix(".released").is_file() is (during != "staging")
    assert rental.staged() == []
    output = rental.directory / "flux-images-edit"
    assert not output.exists()
    if during != "staging":
        (attempt,) = rental.directory.glob(".images-edit-attempt-*")
        failure = json.loads((attempt / driver.FAILURE_NAME).read_bytes())
        assert failure["process_reaped"] and failure["process_tree_reaped"]
        assert failure["endpoint_gone"] and failure["resource_returned"]
        if during == "driver":
            assert failure["error_reason"] == "Vast Images Edit qualification cancelled"
        else:
            assert failure["error_reason"] == "synthetic exercise failure"


def _signal_probe(marker: Path, during: str, args: list[str]) -> int:
    """Run the actual owned driver with only its external boundaries doubled."""

    def prior_handler(_signum: int, _frame: FrameType | None) -> None:
        raise AssertionError("SIGTERM reached the prior handler")

    signal.signal(signal.SIGTERM, prior_handler)
    monkeypatch = pytest.MonkeyPatch()
    if during == "staging":

        @contextmanager
        def open_then_signal(**kwargs: Any) -> Iterator[Any]:
            with NamedTemporaryFile(**kwargs) as handle:
                marker.touch()
                # Cancellation here must wait until the new path can be tracked and cleaned.
                signal.raise_signal(signal.SIGTERM)
                yield handle

        monkeypatch.setattr(adapter, "NamedTemporaryFile", open_then_signal)

        monkeypatch.setattr(
            driver,
            "run_images_edit_qualification",
            lambda *_args, **_kwargs: pytest.fail("cancelled staging started the driver"),
        )
        code = adapter.main(args)
    elif sys.platform == "linux":
        read_pipe, write_pipe = os.pipe()
        os.set_blocking(write_pipe, False)
        previous_wakeup = signal.set_wakeup_fd(write_pipe)
        try:

            def deliver() -> None:
                marker.touch()
                ready, _, _ = select.select([read_pipe], [], [], 20)
                assert ready and os.read(read_pipe, 1) == bytes([signal.SIGTERM])

            _replace_external_dependencies(monkeypatch, marker, during, deliver)
            code = adapter.main(args)
        finally:
            signal.set_wakeup_fd(previous_wakeup)
            os.close(read_pipe)
            os.close(write_pipe)
    else:

        def deliver() -> None:
            marker.touch()
            signal.raise_signal(signal.SIGTERM)

        _replace_external_dependencies(monkeypatch, marker, during, deliver)
        code = adapter.main(args)
    assert signal.getsignal(signal.SIGTERM) is prior_handler
    return code


def _replace_external_dependencies(
    monkeypatch: pytest.MonkeyPatch, marker: Path, during: str, deliver: Callable[[], None]
) -> None:
    processes: list[OwnedProcess] = []

    class OwnedProcess:
        def __init__(self, argv: list[str]) -> None:
            self.profile = Path(argv[argv.index("--config") + 1])
            self.cleanup_verified = False
            processes.append(self)

        def poll(self) -> int | None:
            return 0 if self.cleanup_verified else None

        def process_ids(self) -> tuple[int, ...]:
            return () if self.cleanup_verified else (os.getpid(),)

        def wait(self, timeout: float) -> int:
            assert self.cleanup_verified
            return 0

        def close(self) -> None:
            assert self.cleanup_verified and self.profile.is_file()
            marker.with_suffix(".closed").touch()

    class LinuxProcess(OwnedProcess):
        @classmethod
        def spawn(cls, *, argv: list[str], **_kwargs: Any) -> LinuxProcess:
            return cls(argv)

        def stop(self, *, timeout: float) -> None:
            self.cleanup_verified = True

    class WindowsJob:
        def spawn_project_python(self, *, argv: list[str], **_kwargs: Any) -> OwnedProcess:
            self.process = OwnedProcess(argv)
            return self.process

        def process_ids(self) -> tuple[int, ...]:
            return self.process.process_ids()

        def terminate(self) -> None:
            self.process.cleanup_verified = True

        def close(self) -> None:
            assert self.process.cleanup_verified

    class Sampler:
        def __init__(self, *_args: Any, **_kwargs: Any) -> None:
            self.gpu_peak_mib: dict[int, int] = {}

        def start(self) -> None:
            pass

        def stop(self) -> None:
            # The real owned driver's first cleanup statement. A signal here must never throw.
            if during == "teardown":
                deliver()
            else:
                signal.raise_signal(signal.SIGTERM)
            assert processes[0].profile.is_file()

        def case(self, _case: str) -> Any:
            return nullcontext()

        def case_peaks(self) -> dict[str, Any]:
            return {}

        def cpu_summary(self) -> dict[str, Any]:
            return {}

    def release(*_args: Any, **_kwargs: Any) -> tuple[bool, int, str]:
        assert marker.with_suffix(".closed").is_file()
        assert processes[0].profile.is_file()
        marker.with_suffix(".released").touch()
        return True, 1, "refused"

    def exercise(*_args: Any, check_alive: Callable[[], None], **_kwargs: Any) -> Any:
        if during == "teardown":
            raise driver.ImagesEditQualificationError("synthetic exercise failure")
        deliver()
        check_alive()
        raise AssertionError("SIGTERM did not stop the driver at its checkpoint")

    monkeypatch.setattr(
        driver, "MICRO_BATCH_MODE", replace(driver.MICRO_BATCH_MODE, exercise=exercise)
    )
    monkeypatch.setattr(driver, "WindowsJob", WindowsJob)
    monkeypatch.setattr(driver, "LinuxOwnedProcess", LinuxProcess)
    monkeypatch.setattr(driver, "_Sampler", Sampler)
    monkeypatch.setattr(driver, "port_is_free", lambda *_args, **_kwargs: True)
    monkeypatch.setattr(driver, "wait_for_port_release", release)
    monkeypatch.setattr(driver, "listener_process_config", lambda *_args: None)
    monkeypatch.setattr(driver, "project_editor_environment", lambda _config: {})
    monkeypatch.setattr(driver, "project_editor_python", lambda _root: Path(sys.executable))
    monkeypatch.setattr(driver, "fetch_service_info", lambda *_args: {"server_pid": os.getpid()})
    monkeypatch.setattr(driver, "_gpu_boards", lambda _ids: [])


@pytest.mark.parametrize("when", ["before", "during"])
def test_cancellation_refuses_capability_publication(
    monkeypatch: pytest.MonkeyPatch, when: str
) -> None:
    cancelled = when == "before"
    built = False

    def check() -> None:
        if cancelled:
            raise driver.ImagesEditQualificationError("synthetic cancelled publication")

    def build(*_args: Any, **_kwargs: Any) -> Any:
        nonlocal built, cancelled
        built = cancelled = True
        return object()

    mode = replace(driver.MICRO_BATCH_MODE, build_evidence=build)
    monkeypatch.setattr(driver, "MICRO_BATCH_MODE", mode)
    with pytest.raises(
        driver.ImagesEditQualificationError, match="synthetic cancelled publication"
    ):
        adapter._cancellable_mode(check).build_evidence()
    assert built is (when == "during")


@pytest.mark.parametrize(
    "outcome",
    [
        "before-driver-write",
        "before-commit",
        "before-linux-pending",
        "after-commit",
        "ordinary",
        "collision",
        "bad-digest",
        "cleanup-failure",
        "driver-write-failure",
    ],
)
def test_canonical_publication_requires_a_committed_attempt(
    rental: Rental,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
    outcome: str,
) -> None:
    if outcome == "before-linux-pending" and sys.platform != "linux":
        pytest.skip("observing a masked POSIX signal requires Linux")
    for name in REPORTS["flux"]:
        rental.report(name)
    args = rental.args("flux")
    canonical = rental.directory / "flux-images-edit"
    snapshots: dict[str, bytes] = {}

    def before_evidence() -> None:
        assert not canonical.exists()
        if outcome == "before-driver-write":
            signal.raise_signal(signal.SIGTERM)
        if outcome == "driver-write-failure":
            raise OSError("synthetic writer failure")

    def successful_driver(
        _resolved: Any, plan: driver.ImagesEditQualificationPlan, **_kwargs: Any
    ) -> dict[str, str]:
        assert plan.output_directory.parent == canonical.parent
        assert plan.output_directory != canonical and not plan.output_directory.exists()
        summary = _synthetic_success(rental.root, plan.output_directory, before_evidence)
        for name in (images_edit_served_evidence.REPORT_NAME, driver.EVIDENCE_NAME):
            snapshots[name] = (plan.output_directory / name).read_bytes()
        if outcome == "bad-digest":
            (plan.output_directory / driver.EVIDENCE_NAME).write_bytes(b"altered synthetic bytes")
        return summary

    original_rename = adapter._rename_without_replace

    def commit(attempt: Path, output: Path, check_cancelled: Callable[[], None]) -> None:
        assert not rental.staged(), "profile cleanup must finish before publication"
        if outcome == "before-commit":
            signal.raise_signal(signal.SIGTERM)
        if outcome == "collision":
            output.mkdir()
        if sys.platform == "linux" and outcome == "before-linux-pending":
            previous_mask = signal.pthread_sigmask(signal.SIG_BLOCK, {signal.SIGTERM})
            try:
                signal.raise_signal(signal.SIGTERM)
                original_rename(attempt, output, check_cancelled)
            finally:
                signal.pthread_sigmask(signal.SIG_SETMASK, previous_mask)
        else:
            original_rename(attempt, output, check_cancelled)
        if outcome == "after-commit":
            signal.raise_signal(signal.SIGTERM)

    original_unlink = Path.unlink

    def unlink(path: Path, missing_ok: bool = False) -> None:
        if path.name.startswith(".vast-images-edit-"):
            raise OSError("synthetic profile cleanup failure")
        original_unlink(path, missing_ok=missing_ok)

    monkeypatch.setattr(driver, "run_images_edit_qualification", successful_driver)
    monkeypatch.setattr(adapter, "_rename_without_replace", commit)
    if outcome == "cleanup-failure":
        monkeypatch.setattr(Path, "unlink", unlink)
    previous = signal.getsignal(signal.SIGTERM)
    status = adapter.main(args)
    assert signal.getsignal(signal.SIGTERM) is previous
    document = load_profile_yaml(rental.config.read_text(encoding="utf-8"))
    rows = [
        row
        for group in load_spec(rental.root).evidence.values()
        for row in group
        if row.row_id == "flux-images-edit-route"
    ]
    assert len(rows) == 1
    relative_rental = rental.directory.relative_to(rental.root).as_posix()
    missing, unbound = bind_evidence(document, rows, rental.root, relative_rental)
    staged_attempts = list(rental.directory.glob(".images-edit-attempt-*"))
    if outcome in {"after-commit", "ordinary"}:
        assert status == 0 and missing == unbound == [] and staged_attempts == []
        summary = json.loads(capsys.readouterr().out)
        for key, filename in (
            ("report", images_edit_served_evidence.REPORT_NAME),
            ("evidence", driver.EVIDENCE_NAME),
        ):
            path = rental.root / summary[key]
            assert path == canonical / filename
            assert (
                path.read_bytes() == snapshots[filename]
                and _digest(path) == summary[f"{key}_sha256"]
            )
        assert lookup(document, sha_key(rows[0].path_key)) == summary["evidence_sha256"]
        capability = json.loads((canonical / driver.EVIDENCE_NAME).read_bytes())
        # Only the report binding is synthetic; read the actual sibling and check its SHA.
        witness = OpenAIImagesEditCapabilityEvidence.model_construct(
            report_sha256=capability["report_sha256"]
        )
        report = images_edit_served_evidence._load_report(
            rental.root, canonical / images_edit_served_evidence.REPORT_NAME, witness
        )
        assert report["synthetic_report"] is True
    else:
        assert status == (128 + signal.SIGTERM if outcome.startswith("before-") else 2)
        assert missing == ["flux-images-edit-route"] and unbound == []
        assert len(staged_attempts) == 1
        assert (staged_attempts[0] / images_edit_served_evidence.REPORT_NAME).is_file()
        if outcome == "before-driver-write":
            assert (staged_attempts[0] / driver.EVIDENCE_NAME).read_bytes() == snapshots[
                driver.EVIDENCE_NAME
            ]
        if outcome == "collision":
            assert canonical.is_dir() and list(canonical.iterdir()) == []
        else:
            assert not canonical.exists()


@settings(max_examples=16, suppress_health_check=[HealthCheck.function_scoped_fixture])
@given(family=st.sampled_from(tuple(ROUTES)), raw=st.binary(min_size=1, max_size=32))
def test_binding_changes_only_exact_evidence_even_with_shared_document_nodes(
    rental: Rental, family: str, raw: bytes
) -> None:
    document = load_profile_yaml(rental.config.read_text(encoding="utf-8"))
    listener = ROUTES[family]
    slots = document["editor"]["local_services"]
    alias = slots["test-other-editor"] = slots[listener]
    http = family == "qwen"
    if http:
        rental.allow_http_fixture()
        rental.report(QWEN_HTTP)
    files = [
        rental.report(path, raw + bytes([index])) for index, path in enumerate(REPORTS[family])
    ]
    old = alias["service"]["capability_evidence_path"]
    adapter._bind_reports(rental.root, rental.directory, document, listener, needs_http=http)
    assert document["editor"]["local_services"]["test-other-editor"] is alias
    assert alias["service"]["capability_evidence_path"] == old
    for prefix, report in zip(("capability_evidence", "concurrency_evidence"), files, strict=True):
        key = f"editor.local_services.{listener}.service.{prefix}_path"
        assert lookup(document, key) == f"./{report.relative_to(rental.root).as_posix()}"
        assert lookup(document, sha_key(key)) == _digest(report)


if __name__ == "__main__":
    raise SystemExit(_signal_probe(Path(sys.argv[1]), sys.argv[2], sys.argv[3:]))
