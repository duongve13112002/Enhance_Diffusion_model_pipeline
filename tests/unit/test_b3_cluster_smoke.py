"""Labelled CPU process doubles and owned loopback TLS; no models or real credentials."""

from __future__ import annotations

import _thread
import asyncio
import base64
import concurrent.futures
import hashlib
import importlib
import io
import json
import os
import re
import shutil
import subprocess
import sys
import threading
import time
from dataclasses import replace
from email import policy
from email.parser import BytesParser
from itertools import pairwise
from pathlib import Path
from types import SimpleNamespace
from typing import Any, Literal, cast

import httpx
import pytest
import yaml
from hypothesis import example, given
from hypothesis import settings as hypothesis_settings
from hypothesis import strategies as st
from PIL import Image
from pydantic import ValidationError
from starlette.requests import Request
from wp12_tls_material import loopback_server

import image_correction.b3_cluster_smoke as driver
from image_correction.images_edit_endpoint import (
    ImagesEditInputError,
    ImagesEditLimits,
    read_images_edit_upload,
)
from image_correction.linux_process_ownership import LinuxLaunchError, LinuxOwnedProcess
from image_correction.openai_embeddings import (
    EMBEDDING_INPUT_KIND_HEADER,
    EmbeddingProbeEvidence,
    EmbeddingRoleProbeEvidence,
)
from image_correction.sam3_process_ownership import WindowsJob, WindowsOwnedProcess
from image_correction.secrets import SecretLoader
from image_correction.service_boundary import load_inbound_security, wrap_inbound_app
from tests.support.embedding_service_profile import LEGACY_QWEN3_ENGINE, QWEN3_VL_TEXT_ENGINE


@pytest.fixture(autouse=True)
def labelled_windows_acl_double(
    monkeypatch: pytest.MonkeyPatch, request: pytest.FixtureRequest
) -> None:
    """Keep process doubles bounded; real Windows ACL coverage lives in test_b3_acl."""
    if os.name == "nt" and request.node.name != (
        "test_real_owned_loopback_tls_keys_plaintext_and_port_release"
    ):
        monkeypatch.setattr(driver, "_restrict_windows_file_permissions", lambda _path: None)
        monkeypatch.setattr(
            SecretLoader,
            "_read_windows_security",
            staticmethod(
                lambda _path: ("O:SYG:SYD:(A;;FA;;;SY)", "S-1-5-21-1000", "S-1-5-21-1000")
            ),
        )


CLIENT_INSTRUCTION = (
    "Given an image-correction requirement, retrieve applicable authoritative reference evidence."
)


def make_client_owned(root: Path) -> None:
    """Switch the copied knowledge example to the client-owned plain-probe (``forbid``) shape."""
    knowledge = root / "configs/services/knowledge.example.yaml"
    text = knowledge.read_text(encoding="utf-8")
    for old, new in (
        ("    instruction: null\n", f"    instruction: {CLIENT_INSTRUCTION}\n"),
        ("backend_extension_policy: input_kind_header_v1", "backend_extension_policy: forbid"),
        ("prompt_owner: server", "prompt_owner: client"),
    ):
        assert text.count(old) == 1
        text = text.replace(old, new)
    # Client-owned prompts exist for the qwen3_embedding family only (the VL family is always
    # server-owned), so this shape runs on the 0.6B pair: knowledge client and service profiles.
    for key in ("family", "model"):
        old = f"    {key}: {QWEN3_VL_TEXT_ENGINE[key]}\n"
        assert text.count(old) == 1
        text = text.replace(old, f"    {key}: {LEGACY_QWEN3_ENGINE[key]}\n")
    knowledge.write_text(text, encoding="utf-8")
    for name in ("embedding", "embedding-b3", "embedding-b3-single-gpu"):
        service = root / f"configs/services/{name}.example.yaml"
        body = service.read_text(encoding="utf-8")
        for key, value in QWEN3_VL_TEXT_ENGINE.items():
            old = f"    {key}: {value}\n"
            assert body.count(old) == 1, (name, key)
            body = body.replace(old, f"    {key}: {LEGACY_QWEN3_ENGINE[key]}\n")
        service.write_text(body, encoding="utf-8")


@pytest.fixture
def root(tmp_path: Path, project_root: Path) -> Path:
    for directory in ("configs/services", "scripts"):
        (tmp_path / directory).mkdir(parents=True)
    for name in (
        "vlm",
        "sam3",
        "editor-sdxl",
        "embedding",
        "knowledge",
        "correction",
        "vlm-b3",
        "sam3-b3",
        "editor-sdxl-b3",
        "embedding-b3",
        "vlm-b3-single-gpu",
        "sam3-b3-single-gpu",
        "editor-sdxl-b3-single-gpu",
        "embedding-b3-single-gpu",
    ):
        shutil.copyfile(
            project_root / "configs/services" / f"{name}.example.yaml",
            tmp_path / "configs/services" / f"{name}.example.yaml",
        )
    shutil.copyfile(
        project_root / "scripts/b3-launcher.example.json",
        tmp_path / "scripts/b3-launcher.example.json",
    )
    return tmp_path


# Test-only hang guard: a wait whose only job is to turn a stuck labelled double into a
# failure instead of a hang. It is never the deadline under test, so it must be far above
# any scheduling delay of a loaded two-core runner (decision 118 and the 2026-10-06 lesson
# in tasks/LESSONS_LEARNED.md).
HANG_GUARD_SECONDS = 60.0
# Probe waves sit below the job and window bounds, as in the shipped profile.
PROBE_GUARD_SECONDS = 30.0
# How long a deliberately blocked double request holds on its own. It is a latency under
# test, not a hang guard: a launcher that waits behind the request needs at least this
# long to start teardown, a prompt one needs milliseconds.
BLOCKED_REQUEST_SECONDS = 2.0
# Teardown must start well inside the blocked request, not merely before it ends: the
# request starts before the failure, so a launcher that waits behind it still shows a gap
# just under BLOCKED_REQUEST_SECONDS. Half the hold keeps about 100x the real latency.
TEARDOWN_LATENCY_BOUND_SECONDS = BLOCKED_REQUEST_SECONDS / 2


@pytest.fixture
def settings(root: Path) -> driver.LauncherSettings:
    """Shared launcher settings whose wall-clock bounds can never expire in a healthy run.

    The labelled doubles run real threads on the wall clock, so a millisecond bound here
    expired on a loaded runner and reported `failed` or `incomplete` (CI runs 37446467035
    and 37489438993). A test that checks a bound expiring must lower exactly that bound
    with `expiring` and keep every other bound at its guard value.
    """
    raw = json.loads((root / "scripts/b3-launcher.example.json").read_text(encoding="utf-8"))
    raw.update(
        readiness_seconds=HANG_GUARD_SECONDS,
        health_poll_seconds=0.005,
        graceful_seconds=HANG_GUARD_SECONDS,
        kill_seconds=HANG_GUARD_SECONDS,
        port_release_seconds=HANG_GUARD_SECONDS,
        jobs_seconds=2 * HANG_GUARD_SECONDS,
        gpu_return_seconds=HANG_GUARD_SECONDS,
        observation_window_seconds=2 * HANG_GUARD_SECONDS,
        observation_interval_seconds=0.005,
        request_seconds=HANG_GUARD_SECONDS,
        # Configuration data only: the doubles never wait on a lease.
        lease_timeout_seconds=0.01,
        service_lease_timeout_seconds=None,
        sam_probe={
            "fill": (128, 128, 128),
            "request_count": 1,
            "width": 64,
            "height": 64,
            "deadline_seconds": PROBE_GUARD_SECONDS,
            "prompt": "object",
        },
        editor_probe={
            "fill": (128, 128, 128),
            "request_count": 1,
            "width": 64,
            "height": 64,
            "deadline_seconds": PROBE_GUARD_SECONDS,
            "prompt": "A red cube",
            "seed": 9,
            "strength": 0.7,
        },
        report_path=".tmp/report.json",
    )
    return driver.LauncherSettings.model_validate(raw)


def expiring(current: driver.LauncherSettings, **bounds: Any) -> driver.LauncherSettings:
    """Lower only the named bounds, for a test whose subject is that bound expiring."""
    return driver.LauncherSettings.model_validate(current.model_dump() | bounds)


class ProcessDouble:
    """Explicit test-only owned handle; no OS signals are sent."""

    def __init__(
        self, pid: int, stop: Path, *, ignore: bool = False, crashed: bool = False
    ) -> None:
        self.pid = pid
        self.stop = stop
        self.ignore = ignore
        self.crashed = crashed
        self.kills = 0
        self.closed = False
        self.returncode: int | None = 7 if crashed else None
        self.cleanup_verified = crashed

    def poll(self) -> int | None:
        return self.returncode

    def wait(self, timeout: float | None = None) -> int:
        if self.returncode is None:
            if self.stop.exists() and not self.ignore:
                self.returncode = 0
                self.cleanup_verified = True
            else:
                raise subprocess.TimeoutExpired(["labelled-double"], timeout or 0.0)
        return self.returncode

    def kill(self) -> None:
        self.kills += 1
        self.returncode = -1
        self.cleanup_verified = True

    def close(self) -> None:
        self.closed = True


def images_edit_parts(body: Any, content_type: Any) -> dict[str, bytes]:
    """Parse with the real served Images Edit parser, never a lenient MIME parser."""

    async def receive() -> dict[str, Any]:
        return {"type": "http.request", "body": body, "more_body": False}

    request = Request(
        {
            "type": "http",
            "method": "POST",
            "headers": [(b"content-type", str(content_type).encode())],
        },
        receive,
    )
    limits = ImagesEditLimits(
        max_image_bytes=16_777_216, max_request_body_bytes=67_108_864, max_images=1
    )
    upload = asyncio.run(read_images_edit_upload(request, limits))
    assert upload.mask is not None
    return {
        **{name: value.encode() for name, value in upload.fields.items()},
        "image[]": upload.images[0][1],
        "mask": upload.mask[1],
    }


class RuntimeDouble:
    """Labelled process/network/GPU double, not model or hardware evidence."""

    evidence_type: Literal["cpu_process_double"] = "cpu_process_double"

    def __init__(self, settings: driver.LauncherSettings, owned: driver.OwnedScratch) -> None:
        self.settings = settings
        self.owned = owned
        self.children: list[Any] = []
        self.overlays: dict[str, driver.Overlay] = {}
        self.qualifications = 0
        self.active = False
        self.active_requests = dict.fromkeys(driver.GPU_SERVICES, 0)
        self.probe_requests: list[tuple[str, dict[str, bytes], float]] = []
        self.miss = False
        self.wrong_device = False
        self.timeout = False
        self.crash = False
        self.ignore = False
        self.inject: BaseException | None = None
        self.busy_port = False
        self.gpu_leak = False
        self.withhold_role_echo = False
        self.readbacks = 0
        self.posts = 0
        self.overlap = threading.Barrier(settings.concurrency)
        # Hang guard only: both correction POSTs reach the barrier within scheduling delay.
        self.overlap_timeout = HANG_GUARD_SECONDS

    def hold(self, service: str) -> None:
        """Keep a request active long enough for the launcher to sample it."""
        time.sleep(0.03)

    def qualify(self, overlays: Any, owned: Any, settings: Any) -> Any:
        self.qualifications += 1
        self.overlays = overlays

    def spawn(self, overlay: Any, owned: Any, settings: Any) -> Any:
        stop = owned.run / (overlay.service + driver.STOP_SUFFIX)
        child = driver.Child(
            overlay.service,
            ProcessDouble(5000 + len(self.children), stop, ignore=self.ignore, crashed=self.crash),
            stop,
        )
        self.children.append(child)
        return child

    def request(
        self,
        service: Any,
        method: Any,
        path: Any,
        *,
        timeout: Any,
        wrong_key: Any = False,
        data: Any = None,
        content_type: Any = None,
        extra_headers: Any = None,
        read_response_headers: Any = None,
        response_headers: Any = None,
    ) -> Any:
        if self.inject:
            raise self.inject
        if self.timeout:
            raise driver.LauncherError("boundary_refused")
        if wrong_key:
            return 401, {}
        if path == "/v1/correction/jobs/b3-readiness":
            return 404, {}
        if path == "/v1/service-info":
            ids = self.overlays[service].gpu_ids
            held = (
                [99]
                if self.wrong_device and self.active_requests[service]
                else list(ids)
                if self.active_requests[service] and not self.miss
                else []
            )
            return 200, {
                "gpu_lease": {"mode": "host_lease", "held_gpu_ids": held, "timeouts_total": 0}
            }
        if method == "POST" and service == "correction":
            self.posts += 1
            count = self.posts
            self.active = True
            self.active_requests["vlm"] += 1
            self.overlap.wait(timeout=self.overlap_timeout)
            self.hold("vlm")
            self.active_requests["vlm"] -= 1
            return 202, self.receipt(f"job-{count}", "queued", 1)
        if method == "POST" and service == "embedding":
            self.active = True
            self.active_requests["embedding"] += 1
            self.hold("embedding")
            self.active_requests["embedding"] -= 1
            embedding = self.overlays[service].raw["embedding"]["engine"]
            vector = [0.5] * embedding["dimensions"]
            if extra_headers is not None:
                # Role policy: echo the requested role like the real service, and make the two
                # roles yield different vectors (the probe refuses an endpoint that ignores it).
                role = extra_headers[EMBEDDING_INPUT_KIND_HEADER]
                vector[0] = 0.25 if role == "query-v1" else 0.75
                # Like the real boundary, deliver only a header the caller declared.
                declared = EMBEDDING_INPUT_KIND_HEADER.lower() in (read_response_headers or {})
                if declared and not self.withhold_role_echo:
                    response_headers[EMBEDDING_INPUT_KIND_HEADER.lower()] = role
            return 200, {
                "object": "list",
                "model": embedding["model"],
                "data": [{"index": 0, "object": "embedding", "embedding": vector}],
                "usage": {"prompt_tokens": 3, "total_tokens": 3},
            }
        if method == "POST" and service in {"sam3", "editor"}:
            assert path == ("/v1/segment" if service == "sam3" else "/v1/images/edits")
            if service == "editor":
                try:
                    parts = images_edit_parts(data, content_type)
                except ImagesEditInputError:
                    return 400, {}
            else:
                message = BytesParser(policy=policy.default).parsebytes(
                    f"Content-Type: {content_type}\r\nMIME-Version: 1.0\r\n\r\n".encode() + data
                )
                parts = {}
                for part in message.iter_parts():
                    name = part.get_param("name", header="content-disposition")
                    value = part.get_payload(decode=True)
                    assert isinstance(name, str) and isinstance(value, bytes)
                    parts[name] = value
            self.probe_requests.append((service, parts, timeout))
            self.active_requests[service] += 1
            try:
                self.hold(service)
                if service == "sam3":
                    metadata = json.loads(parts["metadata"])
                    return 200, {
                        "schema_version": "0.1",
                        "request_id": metadata["request_id"],
                        "image_id": metadata["image_id"],
                        "results": [
                            {"query_id": "probe", "status": "not_detected", "candidates": []}
                        ],
                        "provenance": {
                            "tf32": {
                                "requested_allow_tf32": False,
                                "cuda_matmul_allow_tf32": False,
                                "cudnn_allow_tf32": False,
                                "cuda_matmul_fp32_tf32": False,
                                "cpu_mkldnn_untouched": True,
                            },
                            "model_repository": "facebook/sam3",
                            "model_revision": "3c879f39826c281e95690f02c7821c4de09afae7",
                            "transformers_version": "5.17.0",
                            "device": "cuda",
                            "dtype": "float16",
                        },
                    }
                return 200, {"data": [{"b64_json": base64.b64encode(parts["image[]"]).decode()}]}
            finally:
                self.active_requests[service] -= 1
        if path.startswith("/v1/correction/jobs/"):
            self.readbacks += 1
            return 200, self.receipt(path.rsplit("/", 1)[1], "awaiting_plan_review", 2)
        return 200, {}

    @staticmethod
    def receipt(job_id: Any, state: Any, version: Any) -> Any:
        return {
            "job_id": job_id,
            "state": state,
            "version": version,
            "reason_code": None,
            "candidate_index": 0,
            "cancel_requested": False,
            "etag": "f" * 64,
        }

    def plaintext_refused(self, service: Any, timeout: Any) -> Any:
        return True

    def port_free(self, port: Any, host: Any) -> Any:
        return not (self.busy_port and self.children)

    def gpu_snapshot(self, ids: Any, timeout: Any) -> Any:
        return dict.fromkeys(ids, 100 if self.gpu_leak and self.children else 0)


class SampleGatedRuntimeDouble(RuntimeDouble):
    """Load-independent variant: a request ends only after its service was sampled active.

    Wall-clock sleeps let a loaded runner skip the whole 30 ms active window, so the
    launcher recorded no device observation. Here the request stays active until a
    ``/v1/service-info`` read by the launcher's own observation loop has returned its held
    devices, so observation cannot be missed and no fixture deadline can expire while the
    gate is open. Reads made by the probe worker threads (their before and after
    snapshots) do not open the gate: they are not recorded as device observations. The
    wait bound only turns a launcher that never samples into a failure instead of a hang.

    A run that makes the double hide its devices (``miss``) is never sampled, so it keeps
    the plain timed hold.
    """

    gate_timeout_seconds = HANG_GUARD_SECONDS

    def __init__(self, settings: driver.LauncherSettings, owned: driver.OwnedScratch) -> None:
        super().__init__(settings, owned)
        self.overlap_timeout = self.gate_timeout_seconds
        self.sampled = {name: threading.Event() for name in driver.GPU_SERVICES}
        # The runtime is built on the launcher thread, which also runs the observation loops.
        self.observer = threading.current_thread()

    def hold(self, service: str) -> None:
        if self.miss:
            super().hold(service)
            return
        assert self.sampled[service].wait(self.gate_timeout_seconds), service

    def request(self, service: Any, method: Any, path: Any, **kwargs: Any) -> Any:
        status, document = super().request(service, method, path, **kwargs)
        if (
            path == "/v1/service-info"
            and threading.current_thread() is self.observer
            and document.get("gpu_lease", {}).get("held_gpu_ids")
        ):
            self.sampled[service].set()
        return status, document


def job_inputs(root: Path, settings: driver.LauncherSettings) -> driver.LauncherSettings:
    from image_correction.images_edit_qualification import uniform_png

    source = uniform_png(64, 64, fill=(128, 128, 128))
    (root / ".tmp").mkdir(exist_ok=True)
    (root / ".tmp/source.png").write_bytes(source)
    envelope = {
        "schema_version": "correction-job-v1",
        "idempotency_key": "cpu-submit",
        "source_media_type": "image/png",
        "source_byte_count": len(source),
        "reference_bundle": None,
        "request": {
            "schema_version": "0.5",
            "request_id": "cpu-job",
            "original_prompt": "A red cube",
            "source_image_id": "cpu-image",
            "source_sha256": hashlib.sha256(source).hexdigest(),
            "source_size": {"width": 64, "height": 64},
            "user_selections": {},
            "explicit_reference_ids": [],
            "policy": {"allow_cloud": False},
            "provider_profile_id": "cpu-profile",
            "output_dir": "runs/cpu-job",
            "upstream_metadata": {"fixture": "cpu-synthetic"},
        },
    }
    (root / ".tmp/envelope.json").write_text(json.dumps(envelope), encoding="utf-8")
    return driver.LauncherSettings.model_validate(
        settings.model_dump()
        | {
            "jobs": [{"source_path": ".tmp/source.png", "envelope_path": ".tmp/envelope.json"}]
            * settings.job_count
        }
    )


def run_double(
    root: Any, settings: Any, double_class: Any = SampleGatedRuntimeDouble, **flags: Any
) -> Any:
    """Run the launcher against a labelled double whose observation cannot be missed.

    Pass ``double_class=RuntimeDouble`` only when the test needs the plain timed hold.
    """
    instances = []

    def factory(current: Any, owned: Any) -> Any:
        instance = double_class(current, owned)
        for name, value in flags.items():
            setattr(instance, name, value)
        instances.append(instance)
        return instance

    result = driver.run_cluster(
        settings,
        root,
        dry_run=False,
        confirm_live=True,
        qualify_editor=True,
        runtime_factory=factory,
    )
    return result, instances[0]


def test_dry_run_validates_six_overlays_and_removes_credentials(root: Any, settings: Any) -> None:
    created = []

    def factory(current: Any, owned: Any) -> Any:
        instance = RuntimeDouble(current, owned)
        created.append(instance)
        return instance

    report = driver.run_cluster(
        settings,
        root,
        dry_run=True,
        confirm_live=False,
        qualify_editor=False,
        runtime_factory=factory,
    )
    assert report.outcome == "dry_run_validated"
    assert report.scratch_removed and report.reclaimed_bytes > 0
    assert not created[0].children and not created[0].qualifications
    assert not list((root / ".tmp").glob("b3-*"))
    assert not (root / ".secrets").exists()


def test_overlay_identity_devices_and_shared_lease(root: Any, settings: Any) -> None:
    owned = driver.OwnedScratch.create(root)
    try:
        driver.generate_material(owned, settings.bind_host)
        overlays = driver.build_overlays(settings, owned)
        assert [overlays[name].gpu_ids for name in driver.GPU_SERVICES] == [(2,), (0,), (1,), (3,)]
        for name, overlay in overlays.items():
            assert overlay.resolved.settings.service_profile == name
            assert overlay.resolved.service_credential_root == owned.run
            assert (
                overlay.raw["loopback_test_security"]["credential_project_root"]
                == owned.run.relative_to(root).as_posix()
            )
        assert len(set(owned.tokens.values())) == 6
        embedding = overlays["embedding"].raw["embedding"]["engine"]
        assert embedding["resources"]["share"] == "time_shared"
        assert embedding["gpu_lease"]["lease_timeout_seconds"] == settings.lease_timeout_seconds
        assert embedding["gpu_lease"]["lease_directory"].startswith(".tmp/b3-")
        assert embedding["gpu_lease"]["host_service_set"] is None
        assert (
            overlays["correction"].raw["correction"]["service"]["max_concurrent_jobs"]
            == settings.concurrency
        )
    finally:
        owned.remove()


@pytest.mark.parametrize(
    "field,value",
    [
        ("bind_host", "localhost"),
        ("bind_host", "0.0.0.0"),
        ("concurrency", 1),
        ("job_count", 1),
        ("observation_interval_seconds", 0),
        ("observation_window_seconds", 0),
        ("readiness_seconds", float("nan")),
        ("jobs_seconds", float("inf")),
    ],
)
def test_settings_refuse_unsafe_values(settings: Any, field: Any, value: Any) -> None:
    with pytest.raises(ValidationError):
        driver.LauncherSettings.model_validate(settings.model_dump() | {field: value})


def test_shared_settings_keep_every_wall_clock_bound_at_its_guard_value(settings: Any) -> None:
    """The class behind CI runs 37446467035 and 37489438993 must not be reintroduced.

    A test that checks a bound expiring lowers it explicitly with `expiring`; the shared
    fixture itself may not carry a bound a loaded runner can overtake.
    """
    bounds = {
        name: getattr(settings, name)
        for name in (
            "readiness_seconds",
            "request_seconds",
            "graceful_seconds",
            "kill_seconds",
            "port_release_seconds",
            "gpu_return_seconds",
            "jobs_seconds",
            "observation_window_seconds",
        )
    } | {
        "sam_probe": settings.sam_probe.deadline_seconds,
        "editor_probe": settings.editor_probe.deadline_seconds,
    }
    assert {name: value for name, value in bounds.items() if value < 30.0} == {}


@pytest.mark.parametrize("service", ["sam_probe", "editor_probe"])
def test_b3_disjoint_devices_do_not_require_global_wait_to_cover_probes(
    root: Path, settings: Any, service: str
) -> None:
    raw = settings.model_dump()
    raw[service]["deadline_seconds"] = 300.0
    raw["lease_timeout_seconds"] = 0.01
    selected = driver.LauncherSettings.model_validate(raw)
    driver.load_launcher_profiles(selected, root)


def _move_embedding_to_gpu(raw: dict[str, Any], gpu: int) -> None:
    """Re-pin the embedding engine to ``gpu`` keeping its per-GPU budget (keys follow the ids)."""
    resources = raw["embedding"]["engine"]["resources"]
    (budget,) = resources["gpu_vram_budget_bytes"].values()
    resources["gpu_ids"] = [gpu]
    resources["gpu_vram_budget_bytes"] = {gpu: budget}


def _share_gpu_zero(
    root: Path, selected: driver.LauncherSettings, services: tuple[str, ...]
) -> None:
    for service in services:
        path = root / selected.profile_paths[service]
        raw = yaml.safe_load(path.read_text(encoding="utf-8"))
        if service == "vlm":
            _move_resources_to_gpu(raw["vision"], 0)
        elif service == "embedding":
            _move_embedding_to_gpu(raw, 0)
        elif service == "sam3":
            _move_resources_to_gpu(raw["segmentation"], 0)
        else:
            _move_resources_to_gpu(raw["editor"]["local"], 0)
            _move_resources_to_gpu(raw["editor"]["local_services"]["sdxl"], 0)
        path.write_text(yaml.safe_dump(raw), encoding="utf-8")


def _move_resources_to_gpu(section: dict[str, Any], gpu: int) -> None:
    """Select one GPU in a B3 ``resources`` block, keeping its (uniform) per-GPU budget."""
    resources = section["resources"]
    budget = next(iter(resources["gpu_vram_budget_bytes"].values()))
    resources.update(gpu_ids=[gpu], gpu_vram_budget_bytes={gpu: budget})


def test_b3_cli_refuses_unsatisfiable_shared_gpu_before_runtime_start(
    root: Path, settings: Any, monkeypatch: Any, capsys: Any
) -> None:
    _share_gpu_zero(root, settings, ("vlm", "embedding"))
    path = root / "scripts/shared-lease.json"
    path.write_text(settings.model_dump_json(), encoding="utf-8")

    def forbidden(*args: Any, **kwargs: Any) -> None:
        pytest.fail("a refused lease must never create scratch or start runtime")

    monkeypatch.setattr(driver, "run_cluster", forbidden)
    monkeypatch.setattr(driver.OwnedScratch, "create", forbidden)
    assert driver.main(["--project-root", str(root), "--settings", str(path), "--dry-run"]) == 2
    summary = json.loads(capsys.readouterr().out)
    assert summary["outcome"] == "failed"
    assert summary["reason"] == "shared_gpu_lease_budget_unsatisfiable"
    assert summary["services"] == ["vlm", "sam3"]
    assert summary["lease_budget"] == "not_evaluated"
    assert summary["uncovered_pair_count"] == 6


@given(
    ids=st.lists(st.sets(st.integers(0, 3), min_size=1, max_size=3), min_size=4, max_size=4),
    holds=st.lists(st.integers(1, 1000), min_size=4, max_size=4),
    waits=st.lists(st.integers(1, 1000), min_size=4, max_size=4),
    deadlines=st.lists(st.integers(1, 1000), min_size=4, max_size=4),
)
def test_b3_pairwise_lease_invariant_property(
    ids: list[set[int]], holds: list[int], waits: list[int], deadlines: list[int]
) -> None:
    budgets = {
        name: driver.ServiceLeaseBudget(
            tuple(sorted(gpus)), float(hold), float(deadline), float(wait)
        )
        for name, gpus, hold, wait, deadline in zip(
            driver.GPU_SERVICES, ids, holds, waits, deadlines, strict=True
        )
    }
    totals = {
        waiter: sum(
            other.hold_seconds
            for holder, other in budgets.items()
            if holder != waiter and set(budget.gpu_ids) & set(other.gpu_ids)
        )
        for waiter, budget in budgets.items()
    }
    feasible = all(totals[waiter] < budget.deadline_seconds for waiter, budget in budgets.items())
    valid = feasible and all(
        budget.wait_seconds < budget.deadline_seconds and budget.wait_seconds >= totals[waiter]
        for waiter, budget in budgets.items()
    )
    if valid:
        driver.validate_shared_gpu_budgets(budgets)
    else:
        with pytest.raises(driver.LauncherError) as caught:
            driver.validate_shared_gpu_budgets(budgets)
        assert caught.value.services
        assert caught.value.code == (
            "shared_gpu_lease_budget_unsatisfiable"
            if not feasible or any(b.wait_seconds >= b.deadline_seconds for b in budgets.values())
            else "lease_timeout_below_probe_hold"
        )


def test_b3_report_retains_per_probe_service_reasons_memory_and_redaction(
    root: Any,
    settings: Any,
    monkeypatch: Any,
) -> None:
    original = RuntimeDouble.request
    hostile = "UNTRUSTED-PUBLIC-DUMMY-KEY /outside-project/path"

    def refuse(self, service, method, path, **kwargs):
        if service == "editor" and method == "POST":
            log = driver.owned_child_log(self.owned.root, self.owned.run.name, "vlm")
            log.parent.mkdir(parents=True, exist_ok=True)
            log.write_bytes(
                (
                    "descendant_startup_model_load_refused\n"
                    "descendant_reason_gpu_lease_timeout\n" + hostile + "\n"
                ).encode("ascii"),
            )
            return 503, {"error": {"reason": hostile}}
        return original(self, service, method, path, **kwargs)

    monkeypatch.setattr(RuntimeDouble, "request", refuse)
    report, runtime = run_double(root, job_inputs(root, settings))
    assert report.reason == "probe_refused"
    probe = next(item for item in report.probes if item.service == "editor")
    assert probe.outcome == "refused" and probe.reason == "service_http_refused"
    assert set(probe.services) == set(driver.GPU_SERVICES)
    for name, observation in probe.services.items():
        assert observation.before.status == observation.after.status == "observed"
        assert (
            observation.before.used_mib
            == observation.after.used_mib
            == dict.fromkeys(runtime.overlays[name].gpu_ids, 0)
        )
    assert "descendant_reason_gpu_lease_timeout" in probe.services["vlm"].events_after
    assert hostile not in report.model_dump_json()
    assert report.scratch_removed and all(child.tree_reaped for child in report.children)


@pytest.mark.parametrize("failure", ["transport", "invalid", "deadline", "settings", "budget"])
def test_b3_each_probe_failure_has_fixed_subreason_and_unknown_memory(
    root: Any,
    settings: Any,
    monkeypatch: Any,
    failure: str,
) -> None:
    owned = driver.OwnedScratch.create(root)
    try:
        driver.generate_material(owned, settings.bind_host)
        overlays = driver.build_overlays(settings, owned)
        runtime = RuntimeDouble(settings, owned)
        runtime.overlays = overlays

        def no_memory(*args, **kwargs):
            raise OSError("UNTRUSTED-public-dummy-output")

        monkeypatch.setattr(runtime, "gpu_snapshot", no_memory)
        probe = settings.editor_probe
        if failure == "transport":

            def transport(*args, **kwargs):
                raise driver.LauncherError("boundary_refused")

            monkeypatch.setattr(runtime, "request", transport)
        elif failure == "invalid":
            monkeypatch.setattr(runtime, "request", lambda *args, **kwargs: (200, {"data": []}))
        elif failure == "settings":
            overlays["editor"].raw["editor"]["local"]["source_min_side"] = 128
        elif failure == "budget":
            overlays["editor"].raw["editor"]["local"]["max_request_body_bytes"] = 1
        diagnosis = driver.ProbeDiagnostics(runtime, settings, owned, overlays)
        with pytest.raises(driver.LauncherError):
            diagnosis.run(
                "editor",
                "probe-1",
                driver.run_service_probe,
                runtime,
                "editor",
                probe,
                overlays["editor"],
                "probe-1",
                threading.Event(),
                time.monotonic() + (-1 if failure == "deadline" else 10),
            )
        (record,) = diagnosis.snapshot()
        expected = {
            "transport": "request_transport_refused",
            "invalid": "response_invalid",
            "deadline": "deadline_exceeded",
            "settings": "settings_refused",
            "budget": "request_budget_refused",
        }
        assert record.reason == expected[failure] and record.outcome == "refused"
        assert all(
            observation.before.status == observation.after.status == "not_observed"
            for observation in record.services.values()
        )
        assert "UNTRUSTED" not in record.model_dump_json()
    finally:
        owned.remove()


@given(event=st.text(max_size=200))
def test_b3_diagnostic_property_allows_only_fixed_events(event: str) -> None:
    memory = driver.DeviceMemoryObservation(status="not_observed")
    value = {"before": memory, "after": memory, "events_after": (event,)}
    if event in driver.EVENTS:
        assert driver.ProbeServiceObservation.model_validate(value).events_after == (event,)
    else:
        with pytest.raises(ValidationError, match="allowlisted"):
            driver.ProbeServiceObservation.model_validate(value)


def test_b3_diagnostic_reader_ignores_partial_and_hostile_child_lines(tmp_path: Path) -> None:
    from image_correction.owned_service_diagnostics import failure_events

    path = tmp_path / "public-dummy.log"
    path.write_bytes(
        b"descendant_reason_gpu_lease_timeout\n"
        b"arbitrary-public-dummy-key /outside/path\n"
        b"prefix descendant_reason_gpu_lease_conflict\n"
        b"descendant_reason_child_spawn_failed"
    )
    assert failure_events(path) == ("descendant_reason_gpu_lease_timeout",)


@pytest.mark.parametrize("cause", ["timeout", "conflict", "unknown"])
def test_qwen_startup_diagnoses_typed_lease_failure_without_child_output(
    tmp_path: Path,
    monkeypatch: Any,
    cause: str,
) -> None:
    from image_correction.gpu_lease import GpuLeaseConflictError, GpuLeaseTimeoutError
    from image_correction.owned_service_events import event_sink
    from image_correction.paths import ProjectPaths
    from image_correction.qwen_service import QwenServerSupervisor

    config = SimpleNamespace(
        validate=lambda _paths: config,
        startup_timeout_seconds=1.0,
        shutdown_timeout_seconds=1.0,
        command=lambda: ["labelled-no-spawn"],
        measurement_artifacts=None,
    )
    supervisor = QwenServerSupervisor(ProjectPaths(tmp_path), config)
    monkeypatch.setattr(supervisor, "_require_available_port", lambda: None)
    monkeypatch.setattr(supervisor, "_runtime_environment", lambda: {})
    errors = {
        "timeout": GpuLeaseTimeoutError("UNTRUSTED-public-dummy-key /outside/path"),
        "conflict": GpuLeaseConflictError("UNTRUSTED-public-dummy-key /outside/path"),
        "unknown": OSError("UNTRUSTED-public-dummy-key /outside/path"),
    }

    def refuse(_deadline, environment):
        assert environment == {}
        raise errors[cause]

    monkeypatch.setattr(supervisor, "_acquire_gpu_lease", refuse)
    stops = []
    monkeypatch.setattr(supervisor, "_stop_locked", lambda **kwargs: stops.append(True))
    events = []
    with event_sink(events.append), pytest.raises(type(errors[cause])):
        supervisor.start()
    expected = {
        "timeout": "gpu_lease_timeout",
        "conflict": "gpu_lease_conflict",
        "unknown": "gpu_lease_failed",
    }
    assert events == [
        "startup_phase_model_load",
        "descendant_startup_model_load_refused",
        "descendant_reason_" + expected[cause],
    ]
    assert stops == [True] and supervisor.owned_pid is None
    assert "UNTRUSTED" not in json.dumps(events)


def test_qwen_unknown_readiness_failure_never_claims_a_deadline_expired(
    tmp_path: Path,
    monkeypatch: Any,
) -> None:
    from image_correction.owned_service_events import event_sink
    from image_correction.paths import ProjectPaths
    from image_correction.qwen_service import QwenServerSupervisor

    config = SimpleNamespace(
        validate=lambda _paths: config,
        startup_timeout_seconds=1.0,
        shutdown_timeout_seconds=1.0,
        probe_timeout_seconds=0.1,
        base_url="http://127.0.0.1:18080/v1",
        model_alias="labelled-double",
        command=lambda: ["labelled-no-spawn"],
        measurement_artifacts=None,
    )

    def refuse(*args):
        raise OSError("UNTRUSTED-public-dummy-child-text")

    supervisor = QwenServerSupervisor(
        ProjectPaths(tmp_path),
        config,
        clock=lambda: 0.0,
        process_factory=lambda *args, **kwargs: SimpleNamespace(pid=123, poll=lambda: None),
        readiness_probe=refuse,
    )
    monkeypatch.setattr(supervisor, "_require_available_port", lambda: None)
    monkeypatch.setattr(supervisor, "_runtime_environment", lambda: {})
    stops = []

    def stop(**kwargs):
        stops.append(True)
        supervisor._process = None

    monkeypatch.setattr(supervisor, "_stop_locked", stop)
    events = []
    with event_sink(events.append), pytest.raises(OSError):
        supervisor.start()
    assert events[-1] == "descendant_reason_model_load_failed"
    assert "descendant_reason_readiness_deadline_exceeded" not in events
    assert stops == [True] and supervisor.owned_pid is None


def test_b3_success_reports_every_probe_separately(root: Any, settings: Any) -> None:
    report, _runtime = run_double(root, job_inputs(root, settings))
    assert report.outcome == "boundary_observed"
    assert len(report.probes) == settings.job_count + 2 + (
        settings.sam_probe.request_count + settings.editor_probe.request_count
    )
    assert len({probe.probe_id for probe in report.probes}) == len(report.probes)
    assert all(probe.outcome == "passed" and probe.reason is None for probe in report.probes)


def test_b3_probe_memory_observation_uses_configured_probe_timeout(
    root: Any,
    settings: Any,
    monkeypatch: Any,
) -> None:
    settings = driver.LauncherSettings.model_validate(
        settings.model_dump() | {"gpu_probe_seconds": 2.5}
    )
    owned = driver.OwnedScratch.create(root)
    try:
        driver.generate_material(owned, settings.bind_host)
        overlays = driver.build_overlays(settings, owned)
        runtime = RuntimeDouble(settings, owned)
        calls = []

        def sample(ids, timeout):
            calls.append((ids, timeout))
            return dict.fromkeys(ids, 7)

        monkeypatch.setattr(runtime, "gpu_snapshot", sample)
        diagnosis = driver.ProbeDiagnostics(runtime, settings, owned, overlays)
        # Labelled CPU callback; this checks observation plumbing, not inference.
        diagnosis.run("editor", "probe-budget-double", lambda: None)
        assert calls == [((0, 1, 2, 3), 2.5)] * 2
        assert all(
            observation.before.used_mib == observation.after.used_mib
            for observation in diagnosis.snapshot()[0].services.values()
        )
    finally:
        owned.remove()


@pytest.mark.parametrize(
    "field",
    [
        "startup_seconds",
        "readiness_seconds",
        "request_seconds",
        "health_poll_seconds",
        "graceful_seconds",
        "kill_seconds",
        "port_release_seconds",
        "jobs_seconds",
        "gpu_return_seconds",
        "gpu_probe_seconds",
        "lease_timeout_seconds",
        "observation_window_seconds",
        "observation_interval_seconds",
    ],
)
def test_every_deadline_interval_override_and_failure(settings: Any, field: Any) -> None:
    current = settings.model_dump()
    current[field] = current[field] * 0.8
    changed = driver.LauncherSettings.model_validate(current)
    assert getattr(changed, field) == current[field]
    with pytest.raises(ValidationError):
        driver.LauncherSettings.model_validate(current | {field: 0})


def test_ports_counts_and_tolerance_overrides(settings: Any) -> None:
    raw = settings.model_dump()
    raw.update(
        ports={name: 19000 + index for index, name in enumerate(driver.SERVICES)},
        vlm_private_port_base=19020,
        concurrency=3,
        job_count=4,
        gpu_memory_tolerance_mib=7,
    )
    changed = driver.LauncherSettings.model_validate(raw)
    assert changed.concurrency == 3 and changed.job_count == 4
    assert changed.gpu_memory_tolerance_mib == 7 and changed.vlm_private_port_base == 19020
    assert changed.ports["vlm"] == 19000
    with pytest.raises(ValidationError):
        driver.LauncherSettings.model_validate(
            raw | {"ports": dict.fromkeys(driver.SERVICES, 19000)}
        )


def test_full_profile_refused_and_scratch_removed(root: Any, settings: Any) -> None:
    profile = root / settings.profile_paths["vlm"]
    raw = yaml.safe_load(profile.read_text(encoding="utf-8"))
    raw["service_profile"] = None
    profile.write_text(yaml.safe_dump(raw), encoding="utf-8")
    result = driver.run_cluster(
        settings, root, dry_run=True, confirm_live=False, qualify_editor=False
    )
    assert result.outcome == "failed" and result.reason == "setup_refused"
    assert result.scratch_removed


def test_success_is_boundary_only_and_all_children_reaped(root: Any, settings: Any) -> None:
    report, runtime = run_double(root, job_inputs(root, settings), ignore=True)
    assert report.outcome == "boundary_observed"
    assert report.evidence_type == "cpu_process_double"
    assert report.concurrent_submission and len(report.jobs) == 2 and runtime.readbacks == 2
    assert all(child.process.kills == 1 and child.process.closed for child in runtime.children)
    assert all(
        check.device_observation == "observed"
        for name, check in report.services.items()
        if name in driver.GPU_SERVICES
    )
    assert report.scratch_removed and report.ports_free


@pytest.mark.parametrize(
    "flags,reason,bounds",
    [
        # The bound that expires is the behaviour under test; every other bound stays at
        # its guard value, so only this one can end the run.
        ({"timeout": True}, "startup_timeout", {"readiness_seconds": 0.06}),
        ({"crash": True}, "child_crashed", {}),
        (
            {"inject": RuntimeError("private-looking message must not persist")},
            "unexpected_exception",
            {},
        ),
        ({"inject": KeyboardInterrupt()}, "interrupted", {}),
        ({"busy_port": True}, "cleanup_failed", {"port_release_seconds": 0.03}),
        ({"gpu_leak": True}, "gpu_not_returned", {"gpu_return_seconds": 0.03}),
        ({"wrong_device": True}, "device_mismatch", {}),
    ],
)
def test_failure_exit_paths_teardown(
    root: Any, settings: Any, flags: Any, reason: Any, bounds: Any
) -> None:
    report, runtime = run_double(root, job_inputs(root, expiring(settings, **bounds)), **flags)
    assert report.outcome == "failed" and report.reason == reason
    assert all(
        child.process.closed and child.process.poll() is not None for child in runtime.children
    )
    assert report.scratch_removed
    assert b"private-looking" not in (root / settings.report_path).read_bytes()


def test_missed_device_observation_is_fixed_incomplete(root: Any, settings: Any) -> None:
    report, _ = run_double(root, job_inputs(root, settings), miss=True)
    assert report.outcome == "incomplete"
    assert all(
        report.services[name].device_observation == "not_observed" for name in driver.GPU_SERVICES
    )


def test_window_and_interval_drive_bounded_sampling(root: Any, settings: Any) -> None:
    owned = driver.OwnedScratch.create(root)
    try:
        original = driver.ServiceCheck(configured_gpu_ids=(3,))
        empty = {"gpu_lease": {"mode": "host_lease", "held_gpu_ids": []}}
        observed = driver.observe_devices(empty, (3,), original)
        assert observed.device_observation == "not_observed"
        active = {"gpu_lease": {"mode": "host_lease", "held_gpu_ids": [3]}}
        observed = driver.observe_devices(active, (3,), observed)
        assert observed.device_observation == "observed" and observed.samples == 2
        assert driver.observe_devices(empty, (3,), observed).device_observation == "observed"
        with pytest.raises(driver.LauncherError, match="device_mismatch"):
            driver.observe_devices(active, (0,), observed)
    finally:
        owned.remove()


def test_owned_run_root_and_pid_identity_refused(root: Any, settings: Any) -> None:
    owned = driver.OwnedScratch.create(root)
    actual = owned.run
    foreign = ProcessDouble(9000, actual / "foreign.stop")
    try:
        child = driver.Child("vlm", foreign, root / "unowned.stop")
        with pytest.raises(driver.LauncherError):
            driver.stop_child(child, owned, settings)
        assert foreign.kills == 0 and not foreign.closed
        owned.run = root / "other"
        with pytest.raises(driver.LauncherError):
            owned.assert_run()
        owned.run = root / ".tmp/b3-other"
        with pytest.raises(driver.LauncherError):
            owned.assert_run()
    finally:
        owned.run = actual
        owned.remove()


@pytest.mark.skipif(sys.platform != "win32", reason="Windows junction probe")
def test_junction_run_and_nested_junction_refusal(root: Any) -> None:
    owned = driver.OwnedScratch.create(root)
    outside = root / "outside"
    outside.mkdir()
    marker = outside / "keep.txt"
    marker.write_text("must survive", encoding="utf-8")
    link = owned.run / "linked"
    subprocess.run(
        ["cmd", "/c", "mklink", "/J", str(link), str(outside)], capture_output=True, check=True
    )
    try:
        with pytest.raises(driver.LauncherError):
            owned.remove()
        assert marker.read_text(encoding="utf-8") == "must survive"
    finally:
        os.rmdir(link)
        owned.remove()


@pytest.mark.skipif(sys.platform == "win32", reason="POSIX symlink probe; Windows junction covered")
def test_symlink_run_refused(root: Any) -> None:
    (root / ".tmp").symlink_to(root / "configs", target_is_directory=True)
    with pytest.raises(driver.LauncherError):
        driver.OwnedScratch.create(root)


def test_report_schema_and_secret_scanning(root: Any, settings: Any) -> None:
    report = driver.run_cluster(
        settings, root, dry_run=True, confirm_live=False, qualify_editor=False
    )
    raw = report.model_dump()
    with pytest.raises(ValidationError):
        driver.ClusterReport.model_validate(raw | {"schema_version": "future"})
    with pytest.raises(ValidationError):
        driver.ClusterReport.model_validate(raw | {"outcome": "boundary_observed"})
    owned = driver.OwnedScratch.create(root)
    try:
        owned.tokens["vlm"] = "dummy-credential-should-never-leave-owned-memory"
        polluted = report.model_copy(
            update={
                "jobs": (
                    driver.JobCheck(
                        job_id=owned.tokens["vlm"], state="failed", durable_readback=True
                    ),
                )
            }
        )
        with pytest.raises(Exception, match="credential"):
            driver.write_report(root / ".tmp/secret-report.json", polluted, owned)
        assert not (root / ".tmp/secret-report.json").exists()
    finally:
        owned.remove()


def test_unconfirmed_live_and_missing_qualification_start_nothing(root: Any, settings: Any) -> None:
    for confirm, qualify, reason in (
        (False, False, "live_confirmation_required"),
        (True, False, "editor_evidence_required"),
    ):
        current = driver.LauncherSettings.model_validate(
            settings.model_dump() | {"report_path": f".tmp/{reason}.json"}
        )
        result = driver.run_cluster(
            current, root, dry_run=False, confirm_live=confirm, qualify_editor=qualify
        )
        assert result.reason == reason and not result.children and result.scratch_removed


@pytest.mark.serial_lifecycle
def test_real_owned_loopback_tls_keys_plaintext_and_port_release(root: Any, settings: Any) -> None:
    from fastapi import FastAPI

    owned = driver.OwnedScratch.create(root)
    try:
        driver.generate_material(owned, settings.bind_host)
        overlay = driver.build_overlays(settings, owned)["embedding"]
        service = overlay.resolved.settings.embedding
        assert service is not None
        api = service.api
        security = load_inbound_security(
            overlay.resolved.project_paths,
            inbound_api_key_file=api.inbound_api_key_file,
            tls=api.tls,
            credential_context=overlay.resolved,
        )
        app = FastAPI()

        @app.get("/v1/service-info")
        def info() -> Any:
            return {"gpu_lease": {"mode": "host_lease", "held_gpu_ids": []}}

        with loopback_server(
            wrap_inbound_app(app, security, bearer=True), **security.uvicorn_kwargs()
        ) as address:
            port = int(address.rsplit(":", 1)[1])
            current = driver.LauncherSettings.model_validate(
                settings.model_dump() | {"ports": settings.ports | {"embedding": port}}
            )
            runtime = driver.SystemRuntime(current, owned)
            assert not runtime.port_free(port, "127.0.0.1")
            assert runtime.request("embedding", "GET", "/v1/service-info", timeout=2)[0] == 200
            assert (
                runtime.request("embedding", "GET", "/v1/service-info", timeout=2, wrong_key=True)[
                    0
                ]
                == 401
            )
            assert runtime.plaintext_refused("embedding", 2)
        assert driver.wait_ports(runtime, {("127.0.0.1", port)}, settings)
    finally:
        owned.remove()


def test_sampling_window_and_interval_change_sample_count(
    root: Any, settings: Any, monkeypatch: Any
) -> None:
    """Deterministic clock/futures doubles establish both settings actually bound the sampler."""
    owned = driver.OwnedScratch.create(root)
    try:

        class Clock:
            now = 0.0
            window = 0.0

            def monotonic(self) -> Any:
                return self.now

            def sleep(self, seconds: Any) -> Any:
                self.now += seconds

        clocks: list[Any] = []

        class Future:
            def __init__(self, result: Any) -> None:
                self.value = result

            def done(self) -> Any:
                # Outstanding for the whole sampling window, then complete.
                return clocks[-1].now >= clocks[-1].window

            def result(self, timeout: Any = None) -> Any:
                return self.value

        class Pool:
            def __init__(self, **kwargs: Any) -> None:
                self.count = 0
                assert kwargs["max_workers"] == settings.concurrency

            def shutdown(self, **kwargs: Any) -> None:
                assert kwargs == {"wait": False, "cancel_futures": True}
                pass

            def submit(self, function: Any, *args: Any, **kwargs: Any) -> Any:
                self.count += 1
                return Future(
                    driver.JobCheck(
                        job_id=f"job-{self.count}",
                        state="awaiting_plan_review",
                        durable_readback=True,
                    )
                    if args[0] is driver.run_job
                    else (200, {})
                )

        monkeypatch.setattr(concurrent.futures, "ThreadPoolExecutor", Pool)
        monkeypatch.setattr(driver, "load_jobs", lambda *_: [(None, b""), (None, b"")])
        counts = []
        for window, interval in ((0.06, 0.02), (0.06, 0.01), (0.09, 0.01)):
            clock = Clock()
            clock.window = window
            clocks.append(clock)
            monkeypatch.setattr(driver, "time", clock)
            current = driver.LauncherSettings.model_validate(
                settings.model_dump()
                | {"observation_window_seconds": window, "observation_interval_seconds": interval}
            )
            runtime = RuntimeDouble(current, owned)
            overlays: dict[str, Any] = {
                name: SimpleNamespace(
                    gpu_ids=(3,),
                    raw={"knowledge": {"embedding": {"model": "dummy", "dimensions": 4}}},
                )
                for name in driver.GPU_SERVICES
            }
            runtime.overlays = overlays
            checks = {name: driver.ServiceCheck() for name in driver.GPU_SERVICES}
            driver.exercise(runtime, current, owned, overlays, checks, [])
            counts.append(checks["vlm"].samples)
            assert window <= clock.now < window + interval
            assert all(check.device_observation == "not_observed" for check in checks.values())
        assert counts[0] < counts[1] < counts[2]
    finally:
        owned.remove()


def test_foreign_child_with_plausible_stop_path_is_never_killed(root: Any, settings: Any) -> None:
    owned = driver.OwnedScratch.create(root)
    try:
        foreign = ProcessDouble(123456, owned.run / "vlm.stop", ignore=True)
        child = driver.Child("vlm", foreign, owned.run / "vlm.stop")
        with pytest.raises(driver.LauncherError, match="cleanup_failed"):
            driver.stop_child(child, owned, settings)
        assert not foreign.closed and foreign.kills == 0
        legitimate = ProcessDouble(34567, owned.run / "vlm.stop", ignore=True)
        registered = driver.Child("vlm", legitimate, owned.run / "vlm.stop")
        owned.child_owners[id(registered)] = (legitimate, legitimate.pid)
        registered.process = foreign
        with pytest.raises(driver.LauncherError, match="cleanup_failed"):
            driver.stop_child(registered, owned, settings)
        assert not foreign.closed and foreign.kills == 0
    finally:
        owned.remove()


def test_credential_write_outside_owned_run_is_refused(root: Any) -> None:
    owned = driver.OwnedScratch.create(root)
    outside = root / "unowned/test.api-key"
    try:
        with pytest.raises(driver.LauncherError, match="setup_refused"):
            owned.write(outside, b"dummy-test-owned-token")
        assert not outside.exists()
    finally:
        owned.remove()


def test_cli_dry_run_validates_and_cleans_fake_root(root: Any, settings: Any, capsys: Any) -> None:
    path = root / "scripts/dry-run.json"
    path.write_text(settings.model_dump_json(), encoding="utf-8")
    assert driver.main(["--project-root", str(root), "--settings", str(path), "--dry-run"]) == 0
    assert json.loads(capsys.readouterr().out)["outcome"] == "dry_run_validated"
    assert not list((root / ".tmp").glob("b3-*"))


def test_cleanup_failure_preserves_run_for_still_running_child(
    root: Any, settings: Any, monkeypatch: Any
) -> None:
    monkeypatch.setattr(driver, "stop_child", lambda *_: (_ for _ in ()).throw(RuntimeError()))
    result, runtime = run_double(root, job_inputs(root, settings), crash=True)
    assert result.reason == "child_crashed" and not result.scratch_removed
    try:
        assert runtime.owned.run.is_dir()
    finally:
        for child in runtime.children:
            child.process.kill()
            child.process.close()
        runtime.owned.retained.clear()
        runtime.owned.remove()


@pytest.mark.parametrize("mutate", ["cloud", "hash", "count", "outside", "envelope"])
def test_job_input_failures_precede_startup(root: Any, settings: Any, mutate: Any) -> None:
    current = job_inputs(root, settings)
    path = root / ".tmp/envelope.json"
    raw = json.loads(path.read_text(encoding="utf-8"))
    if mutate == "cloud":
        raw["request"]["policy"]["allow_cloud"] = True
    elif mutate == "hash":
        raw["request"]["source_sha256"] = "1" * 64
    elif mutate == "count":
        raw["source_byte_count"] += 1
    elif mutate == "outside":
        current = driver.LauncherSettings.model_validate(
            current.model_dump()
            | {
                "jobs": [{"source_path": "../outside.png", "envelope_path": ".tmp/envelope.json"}]
                * 2
            }
        )
    else:
        raw["unexpected"] = "refused"
    path.write_text(json.dumps(raw), encoding="utf-8")
    report, runtime = run_double(root, current)
    assert report.outcome == "failed" and not runtime.children and not runtime.qualifications
    assert report.scratch_removed


def test_qualification_settings_overrides_and_invalid_strength() -> None:
    raw = {
        "source_path": "runs/cpu/source.png",
        "source_sha256": "1" * 64,
        "output_directory": "runs/cpu/qualification",
        "service_output_directory": "runs/cpu/service-concurrency",
        "prompt": "Paint the cube blue",
        "seed": 7,
        "strength": 0.8,
        "rounds": 2,
        "poll_milliseconds": 100,
    }
    settings = driver.QualificationSettings.model_validate(raw)
    assert settings.seed == 7 and settings.rounds == 2 and settings.poll_milliseconds == 100
    with pytest.raises(ValidationError):
        driver.QualificationSettings.model_validate(raw | {"strength": 1.0})
    # 81730098 (G9c) replaced the 50..5000 ms clamp with a positive-only rule (decision 315).
    for poll in (1, 49, 50, 5000, 5001, 10**9):
        assert driver.QualificationSettings.model_validate(raw | {"poll_milliseconds": poll})
    for poll in (0, -1):
        with pytest.raises(ValidationError, match="poll_milliseconds"):
            driver.QualificationSettings.model_validate(raw | {"poll_milliseconds": poll})


def test_credential_permission_failure_precedes_children_and_tears_down(
    root: Any, settings: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    def fail(_path: Path) -> None:
        raise driver.LauncherError("credential_permissions_refused")

    monkeypatch.setattr(driver, "restrict_file_permissions", fail)
    report, runtime = run_double(root, settings)
    assert report.outcome == "failed" and report.reason == "credential_permissions_refused"
    assert report.scratch_removed and report.reclaimed_bytes > 0 and report.ports_free
    assert not runtime.children and runtime.qualifications == 0
    assert not list((root / ".tmp").glob("b3-*"))


def test_private_material_never_written_to_report(root: Any, settings: Any) -> None:
    report = driver.run_cluster(
        settings, root, dry_run=True, confirm_live=False, qualify_editor=False
    )
    owned = driver.OwnedScratch.create(root)
    try:
        owned.private_material.append("test-private-material")
        polluted = report.model_copy(update={"jobs": [{"note": "test-private-material"}]})
        with pytest.raises(Exception, match="credential"):
            driver.write_report(root / ".tmp/private.json", polluted, owned)
        polluted = report.model_copy(update={"jobs": [{"note": "BEGIN PRIVATE KEY"}]})
        with pytest.raises(driver.LauncherError, match="secret_scan_refused"):
            driver.write_report(root / ".tmp/private.json", polluted, owned)
        assert not (root / ".tmp/private.json").exists()
    finally:
        owned.remove()


def test_gpu_tolerance_override_changes_return_verdict(
    root: Any, settings: Any, monkeypatch: Any
) -> None:
    owned = driver.OwnedScratch.create(root)
    try:
        runtime = RuntimeDouble(settings, owned)
        monkeypatch.setattr(runtime, "gpu_snapshot", lambda ids, timeout: dict.fromkeys(ids, 7))
        generous = driver.LauncherSettings.model_validate(
            settings.model_dump() | {"gpu_memory_tolerance_mib": 7}
        )
        # The strict verdict is the return bound expiring; the generous one never waits.
        strict = driver.LauncherSettings.model_validate(
            settings.model_dump() | {"gpu_memory_tolerance_mib": 6, "gpu_return_seconds": 0.03}
        )
        assert driver.gpu_return(runtime, {0: 0}, generous)
        assert not driver.gpu_return(runtime, {0: 0}, strict)
    finally:
        owned.remove()


@pytest.mark.parametrize("platform", ["win32", "linux"])
def test_system_spawn_platform_adapters_propagate_bounds_and_isolation(
    root: Any, settings: Any, monkeypatch: Any, platform: Any
) -> None:
    owned = driver.OwnedScratch.create(root)
    try:
        executable = root / ".venv" / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
        executable.parent.mkdir(parents=True)
        executable.touch()
        monkeypatch.setattr(
            driver, "sys", SimpleNamespace(platform=platform, prefix=str(root / ".venv"))
        )
        captured = []
        process = ProcessDouble(6789, owned.run / "vlm.stop")

        class Job:
            def spawn_project_python(self, **kwargs: Any) -> Any:
                captured.append(kwargs)
                return process

            def close(self) -> Any:
                pass

        class Linux:
            @classmethod
            def spawn(cls, **kwargs: Any) -> Any:
                captured.append(kwargs)
                return process

        monkeypatch.setattr(driver, "WindowsJob", Job)
        monkeypatch.setattr(driver, "LinuxOwnedProcess", Linux)
        overlay: Any = SimpleNamespace(service="vlm", path=root / "configs/vlm.yaml")
        child = driver.SystemRuntime(settings, owned).spawn(overlay, owned, settings)
        assert child.process is process
        call = captured[0]
        assert call["stdout"] == subprocess.DEVNULL and call["stderr"] == subprocess.DEVNULL
        assert call["env"]["PYTHONNOUSERSITE"] == "1"
        assert call["env"]["PYTHONDONTWRITEBYTECODE"] == "1"
        assert (
            Path(call["env"]["PYTHONPATH"]).resolve() == Path(driver.__file__).resolve().parents[1]
        )
        assert call["env"]["TMP"] == str(owned.run)
        if platform == "linux":
            assert call["lease_custody"]
            assert call["startup_timeout_seconds"] == settings.startup_seconds
            assert call["shutdown_seconds"] == settings.graceful_seconds
            assert call["kill_seconds"] == settings.kill_seconds
        else:
            assert call["creationflags"] == 0x08000000
            assert (
                call["cleanup_timeout_seconds"] == settings.graceful_seconds + settings.kill_seconds
            )
    finally:
        owned.remove()


@pytest.mark.parametrize("service_id", ["sdxl-editor", "custom-listener"])
def test_serve_child_uses_existing_cli_and_graceful_mailbox(
    root: Any, settings: Any, monkeypatch: Any, service_id: str
) -> None:
    import image_correction.cli as cli

    source = str(Path(driver.__file__).resolve().parents[1])
    monkeypatch.setenv("PYTHONPATH", source)
    stop = root / ".tmp/owned.stop"
    stop.parent.mkdir(exist_ok=True)
    observed = threading.Event()
    calls = []
    monkeypatch.setattr(_thread, "interrupt_main", lambda sig: observed.set())

    def serve(arguments: Any) -> Any:
        calls.append(arguments)
        stop.write_text("stop", encoding="utf-8")
        assert observed.wait(HANG_GUARD_SECONDS)
        return 0

    monkeypatch.setattr(cli, "main", serve)
    # This mailbox test owns no profile/credentials; credential preflight is tested below.
    monkeypatch.setattr(
        driver, "run_with_diagnostics", lambda _r, _c, _k, _s, _l, invoke, **_kw: invoke()
    )
    owned = driver.OwnedScratch.create(root)
    try:
        driver.generate_material(owned, settings.bind_host)
        overlay = driver.build_overlays(settings, owned)["editor"]
        overlay.raw["editor"]["local"]["service"]["service_id"] = service_id
        overlay.raw["editor"]["local_services"]["sdxl"]["service"]["service_id"] = service_id
        overlay.path.write_text(yaml.safe_dump(overlay.raw), encoding="utf-8")
        logs = []

        def capture(_r, _c, _k, _s, log, invoke, **_kw):
            logs.append(log)
            return invoke()

        monkeypatch.setattr(driver, "run_with_diagnostics", capture)
        assert driver.serve_child("editor", root, overlay.path, stop, 0.005) == 0
        assert logs == [driver.owned_child_log(root, stop.parent.name, "editor")]
        assert calls[0][0] == "editor-serve"
        assert calls[0][-2:] == ["--service-id", service_id]
    finally:
        owned.remove()


@pytest.mark.serial_lifecycle
@pytest.mark.parametrize("platform", ["win32", "linux"])
def test_native_owned_process_reaped_without_foreign_signals(
    root: Any, settings: Any, platform: Any
) -> None:
    if sys.platform != platform:
        pytest.skip(f"native {platform} ownership is unavailable on {sys.platform}")
    owned = driver.OwnedScratch.create(root)
    process: driver.Process | None = None
    job = None
    try:
        canonical_root = Path(sys.prefix).resolve().parent
        origin_file = owned.run / "child-origin.txt"
        expected_origin = Path(driver.__file__).resolve().with_name("__init__.py")
        code = (
            "import time; from pathlib import Path; import image_correction; "
            "origin=Path(image_correction.__file__).resolve(); "
            f"assert origin == Path({str(expected_origin)!r}); "
            f"Path({str(origin_file)!r}).write_text(str(origin)); time.sleep(30)"
        )
        argv = [sys.executable, "-c", code]
        # This real child runs outside the checkout cwd. A relative PYTHONPATH
        # would select the canonical editable install instead of worktree src.
        environment = dict(os.environ)
        environment.update(
            PYTHONPATH=str(expected_origin.parent.parent),
            PYTHONNOUSERSITE="1",
            PYTHONDONTWRITEBYTECODE="1",
            TEMP=str(owned.run),
            TMP=str(owned.run),
        )
        if platform == "win32":
            job = WindowsJob()
            process = job.spawn_project_python(
                project_root=canonical_root,
                argv=argv,
                cwd=root,
                env=environment,
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                creationflags=0x08000000,
                cleanup_timeout_seconds=3.0,
            )
        else:
            process = LinuxOwnedProcess.spawn(
                argv=argv,
                cwd=root,
                env=environment,
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                startup_timeout_seconds=3.0,
                shutdown_seconds=0.2,
                kill_seconds=2.0,
            )
        # The child's write_text creates the file before it writes the text, so
        # existence alone can expose an empty file (CI run 37551919831); wait for text.
        deadline = time.monotonic() + HANG_GUARD_SECONDS
        reported = ""
        while not reported and time.monotonic() < deadline:
            assert process.poll() is None
            reported = origin_file.read_text(encoding="utf-8") if origin_file.exists() else ""
            if not reported:
                time.sleep(0.01)
        assert reported == str(expected_origin)
        child = driver.Child("vlm", process, owned.run / "vlm.stop", job)
        owned.child_owners[id(child)] = (process, process.pid)
        current = driver.LauncherSettings.model_validate(
            settings.model_dump() | {"graceful_seconds": 0.2, "kill_seconds": 3.0}
        )
        result = driver.stop_child(child, owned, current)
        assert result.reaped and result.tree_reaped
    finally:
        if process:
            process.close()
        if job:
            job.close()
        owned.remove()


@pytest.mark.parametrize("refusal", [False, True])
def test_explicit_qualification_calls_service_then_keyed_qualifier(
    root: Any, settings: Any, monkeypatch: Any, refusal: bool
) -> None:
    """Qualification API doubles test wiring only; no GPU report is minted as live evidence."""
    owned = driver.OwnedScratch.create(root)
    try:
        driver.generate_material(owned, settings.bind_host)
        overlays = driver.build_overlays(settings, owned)
        base = (
            root / overlays["editor"].raw["editor"]["local"]["service"]["capability_evidence_path"]
        )
        base.parent.mkdir(parents=True)
        base.write_text("{}", encoding="utf-8")
        qualification = driver.QualificationSettings(
            source_path="runs/cpu/source.png",
            source_sha256="1" * 64,
            output_directory="runs/cpu/http",
            service_output_directory="runs/cpu/service",
            prompt="Paint the cube blue",
            seed=7,
            strength=0.8,
            rounds=2,
            poll_milliseconds=100,
        )
        current = driver.LauncherSettings.model_validate(
            settings.model_dump() | {"qualification": qualification.model_dump()}
        )
        calls = []
        service_report = (
            root / qualification.service_output_directory / "sdxl-editor-service-concurrency.json"
        )

        def service_qualifier(resolved: Any, base_report: Any, output: Any) -> Any:
            calls.append("service")
            assert base_report == base
            service_report.parent.mkdir(parents=True)
            service_report.write_text("{}", encoding="utf-8")
            return SimpleNamespace(passed=True, service_stopped=True)

        def plan(resolved: Any, **kwargs: Any) -> Any:
            assert calls == ["service"]
            local = resolved.settings.editor.local
            assert local.service.concurrency_evidence_sha256 == hashlib.sha256(b"{}").hexdigest()
            assert kwargs["seed"] == 7 and kwargs["strength"] == 0.8
            assert kwargs["concurrent_rounds"] == 2 and kwargs["poll_milliseconds"] == 100
            return SimpleNamespace(output_directory=root / qualification.output_directory)

        def http_qualifier(resolved: Any, plan: Any, **kwargs: Any) -> Any:
            calls.append("keyed")
            if refusal:
                raise driver.ImagesEditQualificationError("owned_child_credentials_refused")
            plan.output_directory.mkdir(parents=True)
            evidence = plan.output_directory / "evidence.json"
            evidence.write_text("{}", encoding="utf-8")
            return {"evidence": evidence.relative_to(root).as_posix()}

        monkeypatch.setattr(driver, "run_sdxl_editor_service_concurrency_smoke", service_qualifier)
        monkeypatch.setattr(driver, "plan_images_edit_qualification", plan)
        monkeypatch.setattr(driver, "run_images_edit_qualification", http_qualifier)
        if refusal:
            with pytest.raises(driver.LauncherError, match=r"^owned_child_credentials_refused$"):
                driver.SystemRuntime(current, owned).qualify(overlays, owned, current)
            assert calls == ["service", "keyed"]
            return
        driver.SystemRuntime(current, owned).qualify(overlays, owned, current)
        assert calls == ["service", "keyed"]
        bound = overlays["correction"].resolved.settings.editor.openai_images_routes[
            "editor-images-edit"
        ]
        assert bound.capability_evidence_sha256 == hashlib.sha256(b"{}").hexdigest()
        assert bound.capability_evidence_path == "runs/cpu/http/evidence.json"
    finally:
        owned.remove()


@pytest.mark.parametrize("service", driver.SERVICES)
def test_owned_child_preflight_uses_run_context_and_refuses_missing_context(
    root: Any, settings: Any, monkeypatch: Any, service: Any
) -> None:
    from image_correction.config import ConfigurationError
    from image_correction.owned_service_diagnostics import preflight_credentials
    from image_correction.service_boundary import ServiceBoundaryError

    owned = driver.OwnedScratch.create(root)
    try:
        driver.generate_material(owned, settings.bind_host)
        overlays = driver.build_overlays(settings, owned)
        overlay = overlays[service]
        service_id = (
            overlay.resolved.settings.editor.local.service.service_id
            if service == "editor"
            else None
        )
        preflight_credentials(root, overlay.path, service, service_id, require_test_security=True)
        import image_correction.owned_service_diagnostics as diagnostics
        from image_correction.secrets import SecretLoadError

        if service in {"editor", "knowledge", "correction"}:
            original_load = SecretLoader.load

            def refuse_outbound(loader: Any, configured: Any) -> Any:
                if str(configured).endswith("-outbound.api-key"):
                    raise SecretLoadError()
                return original_load(loader, configured)

            with monkeypatch.context() as control:
                control.setattr(SecretLoader, "load", refuse_outbound)
                with pytest.raises(SecretLoadError):
                    preflight_credentials(
                        root, overlay.path, service, service_id, require_test_security=True
                    )
            from image_correction.outbound_tls import OutboundTlsError

            ca_path = owned.run / "ca.pem"  # Public, generated test-owned trust material.
            original_ca = ca_path.read_bytes()
            try:
                ca_path.write_bytes(b"invalid-test-owned-ca")
                with pytest.raises(OutboundTlsError):
                    preflight_credentials(
                        root, overlay.path, service, service_id, require_test_security=True
                    )
            finally:
                ca_path.write_bytes(original_ca)
        # A missing context cannot authorize canonical credentials, even when no keys exist there.
        import dataclasses

        monkeypatch.setattr(
            diagnostics,
            "load_service_settings",
            lambda *_a: dataclasses.replace(overlay.resolved, service_credential_root=None),
        )
        with pytest.raises((ConfigurationError, ServiceBoundaryError)):
            preflight_credentials(
                root, overlay.path, service, service_id, require_test_security=True
            )
        without_mode = dataclasses.replace(
            overlay.resolved,
            settings=overlay.resolved.settings.model_copy(update={"loopback_test_security": None}),
            service_credential_root=None,
        )
        monkeypatch.setattr(diagnostics, "load_service_settings", lambda *_a: without_mode)
        with pytest.raises(ServiceBoundaryError, match="requires credential context"):
            preflight_credentials(
                root, overlay.path, service, service_id, require_test_security=True
            )
    finally:
        owned.remove()


@pytest.mark.parametrize("reason", ["owned_child_credentials_refused", "owned_child_setup_refused"])
@pytest.mark.parametrize("during_qualification", [False, True])
def test_child_credential_refusal_reaches_cluster_report(
    root: Any, settings: Any, monkeypatch: Any, during_qualification: bool, reason: str
) -> None:
    original_spawn = RuntimeDouble.spawn

    def spawn(instance: Any, overlay: Any, owned: Any, current: Any) -> Any:
        child = original_spawn(instance, overlay, owned, current)
        child.log_path = root / "runs" / owned.run.name / f"{overlay.service}.log"
        child.log_path.write_bytes((reason + "\n").encode("ascii"))
        child.process.crashed = True
        child.process.returncode = 2
        child.process.cleanup_verified = True
        return child

    def qualify(*_args: Any) -> None:
        raise driver.LauncherError(reason)

    if during_qualification:
        monkeypatch.setattr(RuntimeDouble, "qualify", qualify)
    else:
        monkeypatch.setattr(RuntimeDouble, "spawn", spawn)
    report, runtime = run_double(root, job_inputs(root, settings))
    assert report.reason == reason and report.outcome == "failed"
    assert report.scratch_removed
    assert all(child.process.closed for child in runtime.children)


@pytest.mark.parametrize("refusal", [False, True])
def test_native_child_log_redacts_both_streams_and_encoded_keys(
    tmp_path: Path, project_root: Path, refusal: bool
) -> None:
    log_path = tmp_path / "runs/child.log"
    program = """
import base64, os, pathlib, sys, urllib.parse, image_correction
import image_correction.owned_service_diagnostics as diagnostics
assert pathlib.Path(image_correction.__file__).resolve().parent == pathlib.Path(sys.argv[3])
def preflight(*args, **kwargs):
    if sys.argv[2] == 'refuse':
        raise ValueError('dummy-private-refusal')
diagnostics.load_service_settings = lambda *a: object()
diagnostics.select_listener = lambda *a: object()
diagnostics.preflight_credentials = preflight
def invoke():
    token = 'dummy-owned-key/secret+'
    print(token, flush=True)
    os.write(2, base64.b64encode(token.encode()) + b'\\n')
    os.write(1, urllib.parse.quote(token).encode() + b'\\n')
    return 2
raise SystemExit(diagnostics.run_with_diagnostics(
    pathlib.Path(sys.argv[1]), pathlib.Path('configs/dummy.yaml'), 'editor', 'dummy',
    pathlib.Path(sys.argv[1])/'runs/child.log', invoke, require_test_security=True))
"""
    result = subprocess.run(
        [
            sys.executable,
            "-c",
            program,
            str(tmp_path),
            "refuse" if refusal else "run",
            str(Path(driver.__file__).resolve().parent),
        ],
        env=dict(os.environ),
        capture_output=True,
        timeout=HANG_GUARD_SECONDS,
    )
    assert result.returncode == 2 and result.stdout == result.stderr == b""
    lines = log_path.read_text(encoding="ascii").splitlines()
    assert set(lines) == (
        {"owned_child_credentials_refused", "startup_phase_credentials"}
        if refusal
        else {"child_started", "child_output_redacted", "owned_child_setup_refused"}
    )


@hypothesis_settings(max_examples=40, derandomize=True)
@given(payload=st.binary(max_size=100))
@example(payload=b"xowned_child_credentials_refused\n")
@example(payload=b"owned_child_credentials_refused")
@example(payload=b"child_started\nowned_child_credentials_refused\n")
def test_owned_credential_log_requires_an_exact_complete_event(payload: bytes) -> None:
    from image_correction.owned_service_diagnostics import credential_failure

    class Log:
        def open(self, _mode: str) -> io.BytesIO:
            return io.BytesIO(payload)

    expected = b"owned_child_credentials_refused" in payload.split(b"\n")[:-1]
    assert credential_failure(cast(Any, Log())) is expected


@pytest.mark.parametrize("name", [".tmp/child.log", "../child.log", "runs/existing.log"])
def test_owned_log_refuses_escape_and_overwrite_before_invocation(
    tmp_path: Path, name: str
) -> None:
    from image_correction.owned_service_diagnostics import run_with_diagnostics

    existing = tmp_path / "runs/existing.log"
    existing.parent.mkdir()
    existing.write_bytes(b"original-evidence")

    def invoke() -> int:
        raise AssertionError("invalid log path invoked a service")

    with pytest.raises((ValueError, FileExistsError)):
        run_with_diagnostics(
            tmp_path,
            tmp_path / "configs/dummy.yaml",
            "editor",
            "dummy",
            Path(name),
            invoke,
            require_test_security=True,
        )
    assert existing.read_bytes() == b"original-evidence"


def test_startup_deadline_override_is_applied_after_owned_spawn(
    root: Any, settings: Any, monkeypatch: Any
) -> None:
    class Clock:
        now = 0.0

        def monotonic(self) -> float:
            return self.now

        def sleep(self, seconds: float) -> None:
            self.now += seconds

    clock = Clock()
    monkeypatch.setattr(driver, "time", clock)
    original_spawn = RuntimeDouble.spawn

    def slow_spawn(instance: Any, *args: Any) -> Any:
        child = original_spawn(instance, *args)
        clock.now += 2.0
        return child

    monkeypatch.setattr(RuntimeDouble, "spawn", slow_spawn)
    current = driver.LauncherSettings.model_validate(
        settings.model_dump() | {"startup_seconds": 1.0}
    )
    report, runtime = run_double(root, job_inputs(root, current))
    assert report.reason == "startup_timeout" and len(runtime.children) == 1
    assert runtime.children[0].process.closed and report.scratch_removed


@pytest.mark.parametrize(
    "mode,held,reason",
    [
        ("dedicated", [], "idle_lease_refused"),
        ("host_lease", [0], "idle_lease_refused"),
    ],
)
def test_idle_checks_mode_and_empty_holders_only(
    root: Any, settings: Any, monkeypatch: Any, mode: Any, held: Any, reason: Any
) -> None:
    original = RuntimeDouble.request

    def request(instance: Any, service: Any, method: Any, path: Any, **kwargs: Any) -> Any:
        if service == "sam3" and path == "/v1/service-info" and not kwargs.get("wrong_key"):
            return 200, {"gpu_lease": {"mode": mode, "held_gpu_ids": held, "timeouts_total": 0}}
        return original(instance, service, method, path, **kwargs)

    monkeypatch.setattr(RuntimeDouble, "request", request)
    report, runtime = run_double(root, job_inputs(root, settings))
    assert report.reason == reason and len(runtime.children) == 2
    assert report.scratch_removed


def test_failed_linux_spawn_owner_is_retained_for_teardown(
    root: Any, settings: Any, monkeypatch: Any
) -> None:
    owned = driver.OwnedScratch.create(root)
    try:
        executable = root / ".venv" / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
        executable.parent.mkdir(parents=True)
        executable.touch()
        process: Any = ProcessDouble(54321, owned.run / "vlm.stop", ignore=True)

        class Linux:
            @classmethod
            def spawn(cls, **kwargs: Any) -> Any:
                raise LinuxLaunchError("test-owned failed handshake", process)

        monkeypatch.setattr(
            driver, "sys", SimpleNamespace(platform="linux", prefix=str(root / ".venv"))
        )
        monkeypatch.setattr(driver, "LinuxOwnedProcess", Linux)
        overlay: Any = SimpleNamespace(service="vlm", path=root / "configs/vlm.yaml")
        with pytest.raises(driver.LauncherError, match="setup_refused"):
            driver.SystemRuntime(settings, owned).spawn(overlay, owned, settings)
        assert len(owned.failed_children) == 1
        stopped = driver.stop_child(owned.failed_children[0], owned, settings)
        assert stopped.reaped and stopped.tree_reaped and process.kills == 1
    finally:
        owned.remove()


def test_configured_gpu_override_comes_from_overlay_profile(root: Any, settings: Any) -> None:
    profile = root / settings.profile_paths["embedding"]
    raw = yaml.safe_load(profile.read_text(encoding="utf-8"))
    _move_embedding_to_gpu(raw, 7)
    profile.write_text(yaml.safe_dump(raw), encoding="utf-8")
    owned = driver.OwnedScratch.create(root)
    try:
        driver.generate_material(owned, settings.bind_host)
        overlays = driver.build_overlays(settings, owned)
        assert overlays["embedding"].gpu_ids == (7,)
    finally:
        owned.remove()


class LinuxCloseDouble(ProcessDouble):
    """Use the actual Linux owner close method, with test-owned handle resources."""

    def close(self) -> None:
        cast(Any, LinuxOwnedProcess.close)(self)

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        self._process = self
        self.stdin = self.stdout = None
        self._control = SimpleNamespace(close=lambda: setattr(self, "closed", True))


@pytest.mark.parametrize("failure", [PermissionError("mailbox"), KeyboardInterrupt()])
@pytest.mark.parametrize("phase", ["write", "wait"])
def test_mailbox_failure_forces_reap_before_linux_close(
    root: Any, settings: Any, monkeypatch: Any, failure: Any, phase: Any
) -> None:
    owned = driver.OwnedScratch.create(root)
    process = LinuxCloseDouble(54321, owned.run / "vlm.stop", ignore=True)
    child = driver.Child("vlm", process, process.stop)
    owned.child_owners[id(child)] = (process, process.pid)

    def fail(*_: Any) -> None:
        raise failure

    if phase == "write":
        monkeypatch.setattr(owned, "write", fail)
    else:
        original_wait = process.wait
        calls = []

        def interrupted_wait(timeout: Any = None) -> Any:
            calls.append(timeout)
            if len(calls) == 1:
                raise failure
            assert 0 <= timeout <= settings.kill_seconds
            return original_wait(timeout)

        monkeypatch.setattr(process, "wait", interrupted_wait)
    try:
        with pytest.raises(type(failure)) as caught:
            driver.stop_child(child, owned, settings)
        assert caught.value is failure
        assert process.kills == 1 and process.closed and process.cleanup_verified
        assert child.cleanup_check is not None and child.cleanup_check.tree_reaped
    finally:
        ProcessDouble.kill(process)
        process.close()
        owned.remove()


def test_mailbox_failure_keeps_first_error_and_unproven_scratch(
    root: Any, settings: Any, monkeypatch: Any
) -> None:
    instances = []
    first = PermissionError("test-owned mailbox failure")
    original_write = driver.OwnedScratch.write

    def write(owned: Any, path: Any, value: Any) -> None:
        if path.suffix == ".stop":
            raise first
        original_write(owned, path, value)

    class UnreapableDouble(RuntimeDouble):
        def spawn(self, overlay: Any, owned: Any, current: Any) -> Any:
            child = super().spawn(overlay, owned, current)
            process = LinuxCloseDouble(child.process.pid, child.stop_file, ignore=True)
            monkeypatch.setattr(process, "kill", lambda: None)
            child.process = process
            return child

    def factory(current: Any, owned: Any) -> Any:
        instance = UnreapableDouble(current, owned)
        instances.append(instance)
        return instance

    monkeypatch.setattr(driver.OwnedScratch, "write", write)
    try:
        report = driver.run_cluster(
            # The kill bound expiring on a child that never reaps is the behaviour under test.
            job_inputs(root, expiring(settings, kill_seconds=0.03)),
            root,
            dry_run=False,
            confirm_live=True,
            qualify_editor=True,
            runtime_factory=factory,
        )
        assert report.reason == "cleanup_failed" and not report.scratch_removed
        assert instances[0].owned.run.exists()
        assert all(not child.tree_reaped for child in report.children)
    finally:
        for child in instances[0].children:
            ProcessDouble.kill(child.process)
            child.process.close()
        instances[0].owned.retained.clear()
        instances[0].owned.remove()


@pytest.mark.parametrize("platform", ["windows", "linux"])
def test_exited_leader_live_descendant_is_escalated_and_deleted(
    root: Any, settings: Any, platform: Any
) -> None:
    instances = []

    class JobDouble:
        def __init__(self) -> None:
            self.terminated = False
            self.closed = False
            self.polls = 0

        def terminate(self) -> None:
            self.terminated = True

        def process_ids(self) -> Any:
            assert not self.closed
            if self.terminated:
                self.polls += 1
            return () if self.polls >= 3 else (55555,)

        def close(self) -> None:
            assert self.polls >= 3
            self.closed = True

    class LeaderDouble(LinuxCloseDouble):
        _job: Any

        def __init__(self, *args: Any, **kwargs: Any) -> None:
            super().__init__(*args, crashed=True, **kwargs)
            self.cleanup_verified = False

        def wait(self, timeout: Any = None) -> Any:
            assert timeout is not None and 0 <= timeout <= settings.kill_seconds
            if platform == "linux" and self.kills:
                self.cleanup_verified = True
            return 7

        def kill(self) -> None:
            if platform == "windows":
                cast(Any, WindowsOwnedProcess.kill)(self)  # Preserve the leader-only condition.
            else:
                self.kills += 1  # Guardian kill controls descendants even after worker exit.

        def terminate(self) -> None:
            cast(Any, WindowsOwnedProcess.terminate)(self)

        def close(self) -> None:
            if platform == "windows":
                assert not self._job.process_ids() and not self._job.closed
                self.closed = True
            else:
                super().close()

    class DescendantDouble(RuntimeDouble):
        def spawn(self, overlay: Any, owned: Any, current: Any) -> Any:
            child = super().spawn(overlay, owned, current)
            child.process = LeaderDouble(child.process.pid, child.stop_file)
            if platform == "windows":
                job = JobDouble()
                child.job = job
                child.process._job = job
            return child

    def factory(current: Any, owned: Any) -> Any:
        instance = DescendantDouble(current, owned)
        instances.append(instance)
        return instance

    report = driver.run_cluster(
        job_inputs(root, settings),
        root,
        dry_run=False,
        confirm_live=True,
        qualify_editor=True,
        runtime_factory=factory,
    )
    assert report.reason == "child_crashed"
    assert report.scratch_removed and all(
        child.reaped and child.tree_reaped for child in report.children
    )
    assert not instances[0].owned.run.exists()
    assert not (root / "configs" / instances[0].owned.run.name).exists()
    assert all(child.process.closed for child in instances[0].children)


@pytest.mark.parametrize(
    "samples,expected_state",
    [([[0, 1], [0], []], "observed"), ([[0], []], "not_observed"), ([[0], [0, 1]], "observed")],
)
def test_device_exact_subset_history(samples: Any, expected_state: Any) -> None:
    check = driver.ServiceCheck(configured_gpu_ids=(0, 1))
    for sample in samples:
        check = driver.observe_devices(
            {"gpu_lease": {"mode": "host_lease", "held_gpu_ids": sample}}, (0, 1), check
        )
    assert check.device_observation == expected_state and check.samples == len(samples)


def test_device_foreign_id_refused_after_exact() -> None:
    check = driver.observe_devices(
        {"gpu_lease": {"mode": "host_lease", "held_gpu_ids": [0, 1]}}, (0, 1), driver.ServiceCheck()
    )
    with pytest.raises(driver.LauncherError, match="device_mismatch"):
        driver.observe_devices(
            {"gpu_lease": {"mode": "host_lease", "held_gpu_ids": [0, 9]}}, (0, 1), check
        )


@pytest.mark.parametrize("failure", ["device_mismatch", "interrupted"])
def test_abort_stops_children_promptly_and_no_queued_submission(
    root: Any, settings: Any, monkeypatch: Any, failure: Any
) -> None:
    # Only the blocked request's own duration is a latency under test; the settings bounds
    # stay at guard values (30 s keeps a regression from hanging for the 120 s fixture).
    current = expiring(
        settings,
        job_count=4,
        jobs_seconds=PROBE_GUARD_SECONDS,
        observation_window_seconds=PROBE_GUARD_SECONDS,
    )
    instances = []
    failure_time = []
    stop_times = []
    original = driver.stop_child
    release = threading.Event()
    completed = threading.Event()

    def stop(*args: Any) -> Any:
        stop_times.append(time.monotonic())
        release.set()
        return original(*args)

    class NeverTerminalDouble(RuntimeDouble):
        def request(self, service: Any, method: Any, path: Any, **kwargs: Any) -> Any:
            if path == "/v1/service-info" and service == "vlm" and self.readbacks:
                failure_time.append(time.monotonic())
                if failure == "interrupted":
                    raise KeyboardInterrupt
                return 200, {"gpu_lease": {"mode": "host_lease", "held_gpu_ids": [99]}}
            if (
                path.startswith("/v1/correction/jobs/")
                and path != "/v1/correction/jobs/b3-readiness"
            ):
                self.readbacks += 1
                try:
                    release.wait(BLOCKED_REQUEST_SECONDS)
                finally:
                    completed.set()
                return 200, self.receipt(path.rsplit("/", 1)[1], "queued", 2)
            return super().request(service, method, path, **kwargs)

    def factory(current: Any, owned: Any) -> Any:
        instance = NeverTerminalDouble(current, owned)
        instances.append(instance)
        return instance

    monkeypatch.setattr(driver, "stop_child", stop)
    report = driver.run_cluster(
        job_inputs(root, current),
        root,
        dry_run=False,
        confirm_live=True,
        qualify_editor=True,
        runtime_factory=factory,
    )
    assert report.reason == failure and report.scratch_removed
    # Teardown began before the blocked request could have ended by itself.
    assert 0 <= stop_times[0] - failure_time[0] < TEARDOWN_LATENCY_BOUND_SECONDS
    assert completed.wait(HANG_GUARD_SECONDS)
    time.sleep(0.05)  # Let the test-owned current request finish; queued jobs remain cancelled.
    assert instances[0].posts == current.concurrency
    reads = instances[0].readbacks
    time.sleep(0.01)
    assert instances[0].readbacks == reads


@pytest.mark.parametrize("failure", ["boundary_refused", "interrupted"])
def test_embedding_abort_does_not_wait_for_probe(
    root: Any, settings: Any, monkeypatch: Any, failure: Any
) -> None:
    release = threading.Event()
    finished = threading.Event()
    failure_time = []
    stop_times = []
    original = driver.stop_child

    def stop(*args: Any) -> Any:
        stop_times.append(time.monotonic())
        return original(*args)

    class BlockedEmbeddingDouble(RuntimeDouble):
        def request(self, service: Any, method: Any, path: Any, **kwargs: Any) -> Any:
            if service == "embedding" and method == "POST":
                self.active_requests[service] += 1
                try:
                    assert release.wait(BLOCKED_REQUEST_SECONDS)
                    return super().request(service, method, path, **kwargs)
                finally:
                    self.active_requests[service] -= 1
                    finished.set()
            if (
                service == "embedding"
                and path == "/v1/service-info"
                and self.active_requests[service]
            ):
                failure_time.append(time.monotonic())
                if failure == "interrupted":
                    raise KeyboardInterrupt
                raise driver.LauncherError(failure)
            return super().request(service, method, path, **kwargs)

    monkeypatch.setattr(driver, "stop_child", stop)
    try:
        report = driver.run_cluster(
            job_inputs(root, settings),
            root,
            dry_run=False,
            confirm_live=True,
            qualify_editor=True,
            runtime_factory=BlockedEmbeddingDouble,
        )
        assert report.reason == failure
        # Teardown began before the blocked probe request could have ended by itself.
        assert 0 <= stop_times[0] - failure_time[0] < TEARDOWN_LATENCY_BOUND_SECONDS
    finally:
        release.set()
        assert finished.wait(HANG_GUARD_SECONDS)


@pytest.mark.parametrize("service", ["sam_probe", "editor_probe"])
@pytest.mark.parametrize(
    "field,value",
    [
        ("request_count", 2),
        ("width", 80),
        ("height", 96),
        ("deadline_seconds", 25.0),
        ("prompt", "A blue sphere"),
        ("fill", (7, 19, 31)),
    ],
)
def test_probe_setting_override_applied(
    root: Any, settings: Any, service: Any, field: Any, value: Any
) -> None:
    raw = settings.model_dump()
    # The shared fixture holds every bound at its guard value and every request ends only
    # after the launcher sampled it (SampleGatedRuntimeDouble), so the observation outcome
    # cannot depend on wall-clock timing.
    raw[service][field] = value
    current = driver.LauncherSettings.model_validate(raw)
    report, runtime = run_double(root, job_inputs(root, current))
    observed = {
        name: (
            check.device_observation,
            check.idle_lease,
            check.lease_timeouts_before,
            check.lease_timeouts_after,
        )
        for name, check in report.services.items()
    }
    assert report.outcome == "boundary_observed", (
        report.reason,
        report.lease_budget_policy,
        observed,
    )
    requests = [
        entry
        for entry in runtime.probe_requests
        if entry[0] == ("sam3" if service == "sam_probe" else "editor")
    ]
    probe = getattr(current, service)
    assert len(requests) == probe.request_count
    for name, parts, timeout in requests:
        assert 0 < timeout <= probe.deadline_seconds
        source = parts["image"] if name == "sam3" else parts["image[]"]
        with Image.open(io.BytesIO(source)) as image:
            assert image.size == (probe.width, probe.height)
            assert image.getextrema() == tuple((channel, channel) for channel in probe.fill)
        if name == "sam3":
            metadata = json.loads(parts["metadata"])
            assert metadata["timeout_seconds"] == probe.deadline_seconds
            assert metadata["image_sha256"] == hashlib.sha256(source).hexdigest()
            assert metadata["queries"][0]["text"] == probe.prompt
        else:
            assert parts["prompt"].decode() == probe.prompt
            assert parts["size"].decode() == f"{probe.width}x{probe.height}"
            with Image.open(io.BytesIO(parts["mask"])) as mask:
                assert mask.size == (probe.width, probe.height)


def test_gated_probe_observation_is_independent_of_the_sampling_interval(
    root: Any, settings: Any
) -> None:
    """Models a loaded runner: the sampling interval is far longer than a 30 ms window.

    A timed double would usually record no observation here (the CI symptom), so this
    asserts the default gated double of `run_double`, whose outcome cannot depend on timing.
    """
    report, _ = run_double(
        root, job_inputs(root, expiring(settings, observation_interval_seconds=0.4))
    )
    assert report.outcome == "boundary_observed", report.reason


@pytest.mark.parametrize("field,value", [("seed", 123), ("strength", 0.6)])
def test_editor_probe_quality_override_applied(
    root: Any, settings: Any, field: Any, value: Any
) -> None:
    raw = settings.model_dump()
    raw["editor_probe"][field] = value
    report, runtime = run_double(
        root, job_inputs(root, driver.LauncherSettings.model_validate(raw))
    )
    assert report.outcome == "boundary_observed"
    parts = next(parts for name, parts, _ in runtime.probe_requests if name == "editor")
    assert parts[field].decode() == str(value)


@pytest.mark.parametrize("service", ["sam_probe", "editor_probe"])
@pytest.mark.parametrize(
    "field,value",
    [
        ("request_count", 0),
        ("width", 65),
        ("height", 0),
        ("deadline_seconds", 0.0),
        ("deadline_seconds", float("inf")),
        ("prompt", ""),
        ("fill", (-1, 0, 0)),
        ("fill", (256, 0, 0)),
        ("fill", (True, 0, 0)),
        ("fill", ("1", 0, 0)),
        ("fill", (1.0, 0, 0)),
        ("fill", (0, 0)),
        ("fill", (0, 0, 0, 0)),
        ("fill", None),
    ],
)
def test_probe_setting_invalid_refused(settings: Any, service: Any, field: Any, value: Any) -> None:
    raw = settings.model_dump()
    raw[service][field] = value
    with pytest.raises(ValidationError):
        driver.LauncherSettings.model_validate(raw)


@pytest.mark.parametrize("service", ["sam_probe", "editor_probe"])
def test_probe_fill_is_required(settings: Any, service: str) -> None:
    raw = settings.model_dump()
    del raw[service]["fill"]
    with pytest.raises(ValidationError, match="fill"):
        driver.LauncherSettings.model_validate(raw)


@given(
    fill=st.tuples(*(st.integers(min_value=0, max_value=255) for _ in range(3))),
    component=st.integers(min_value=0, max_value=2),
    invalid=st.one_of(st.integers(max_value=-1), st.integers(min_value=256)),
    editor=st.booleans(),
)
def test_probe_fill_accepts_rgb8_and_refuses_any_outside_channel(
    fill: tuple[int, int, int], component: int, invalid: int, editor: bool
) -> None:
    raw = {
        "request_count": 1,
        "width": 64,
        "height": 64,
        "deadline_seconds": 1.0,
        "prompt": "test fixture",
        "fill": fill,
    }
    model = driver.ProbeSettings
    if editor:
        raw.update(seed=7, strength=0.7)
        model = driver.EditorProbeSettings
    assert model.model_validate(raw).fill == fill
    changed = list(fill)
    changed[component] = invalid
    with pytest.raises(ValidationError, match="RGB8"):
        model.model_validate(raw | {"fill": changed})


def test_planning_pause_observes_only_actual_service_requests(root: Any, settings: Any) -> None:
    report, runtime = run_double(root, job_inputs(root, settings))
    assert all(job.state == "awaiting_plan_review" for job in report.jobs)
    assert report.outcome == "boundary_observed"
    assert {name for name, _, _ in runtime.probe_requests} == {"sam3", "editor"}
    assert not any(runtime.active_requests.values())
    for service in driver.GPU_SERVICES:
        _, info = runtime.request(service, "GET", "/v1/service-info", timeout=0.05)
        assert info["gpu_lease"]["held_gpu_ids"] == []


def test_wrong_key_accepted_is_boundary_refused(root: Any, settings: Any) -> None:
    class WrongKeyDouble(RuntimeDouble):
        def request(self, *args: Any, **kwargs: Any) -> Any:
            if kwargs.get("wrong_key"):
                return 200, {}
            return super().request(*args, **kwargs)

    report = driver.run_cluster(
        job_inputs(root, settings),
        root,
        dry_run=False,
        confirm_live=True,
        qualify_editor=True,
        runtime_factory=WrongKeyDouble,
    )
    assert report.reason == "boundary_refused" and report.scratch_removed


def test_live_data_and_runs_retained(root: Any, settings: Any) -> None:
    report, runtime = run_double(root, job_inputs(root, settings))
    assert report.outcome == "boundary_observed"
    assert not runtime.owned.run.exists()
    for directory in ("runs", "data"):
        assert (root / directory / runtime.owned.run.name).is_dir()


def test_unverified_launch_preserves_scratch(root: Any, settings: Any) -> None:
    instances = []

    class UnverifiedDouble(RuntimeDouble):
        def spawn(self, overlay: Any, owned: Any, current: Any) -> Any:
            owned.unverified_launch = True
            raise driver.LauncherError("setup_refused")

    def factory(current: Any, owned: Any) -> Any:
        instance = UnverifiedDouble(current, owned)
        instances.append(instance)
        return instance

    try:
        report = driver.run_cluster(
            job_inputs(root, settings),
            root,
            dry_run=False,
            confirm_live=True,
            qualify_editor=True,
            runtime_factory=factory,
        )
        assert report.reason == "setup_refused" and not report.scratch_removed
        assert instances[0].owned.run.is_dir()
    finally:
        instances[0].owned.retained.clear()
        instances[0].owned.remove()


def test_generated_data_and_configs_are_ignored(project_root: Any) -> None:
    paths = [
        "data/b3-20261003t120000-0123456789abcdef/correction.sqlite3",
        "configs/b3-20261003t120000-0123456789abcdef/vlm.yaml",
    ]
    completed = subprocess.run(
        ["git", "check-ignore", "--", *paths],
        cwd=project_root,
        capture_output=True,
        text=True,
        check=False,
    )
    assert completed.returncode == 0 and completed.stdout.splitlines() == paths


@pytest.mark.parametrize("service", ["sam3", "editor"])
def test_probe_remaining_timeout_clamped(
    root: Any, settings: Any, monkeypatch: Any, service: Any
) -> None:
    owned = driver.OwnedScratch.create(root)
    try:
        driver.generate_material(owned, settings.bind_host)
        overlays = driver.build_overlays(settings, owned)
        runtime = RuntimeDouble(settings, owned)
        runtime.overlays = overlays
        probe = settings.sam_probe if service == "sam3" else settings.editor_probe
        monkeypatch.setattr(driver, "time", SimpleNamespace(monotonic=lambda: 1000.0))
        driver.run_service_probe(
            runtime, service, probe, overlays[service], "clamped-probe", threading.Event(), 1000.2
        )
        assert 0 < runtime.probe_requests[0][2] <= probe.deadline_seconds
    finally:
        owned.remove()


@pytest.mark.parametrize(
    ("service", "path", "bearer"),
    [
        ("editor", "/v1/images/edits", True),
        ("editor", "/v1/service-info", False),
        ("editor", "/v1/edit", False),
        ("sam3", "/v1/segment", False),
        ("sam3", "/v1/service-info", False),
        ("vlm", "/v1/service-info", True),
        ("embedding", "/v1/embeddings", True),
        ("knowledge", "/v1/service-info", True),
        ("correction", "/v1/correction/jobs", True),
    ],
)
def test_authorization_scheme_follows_the_producer_route(
    service: Any, path: Any, bearer: Any
) -> None:
    value = driver.authorization_value(service, path, "dummy-token")
    assert value == ("Bearer dummy-token" if bearer else "dummy-token")


def test_probe_multipart_text_parts_carry_no_content_type() -> None:
    body, content_type = driver.probe_multipart(
        [("prompt", None, None, b"red"), ("image[]", "source.png", "image/png", b"png-bytes")]
    )
    boundary = content_type.rsplit("boundary=", 1)[1]
    text_part, file_part = body.decode().split(f"--{boundary}\r\n")[1:]
    assert "Content-Type" not in text_part.split("\r\n\r\n", 1)[0]
    assert "Content-Type: image/png" in file_part.split("\r\n\r\n", 1)[0]
    # The real served parser accepts a text part only without a Content-Type header.
    full, full_type = driver.probe_multipart(
        [
            ("prompt", None, None, b"red"),
            ("image[]", "source.png", "image/png", b"i"),
            ("mask", "mask.png", "image/png", b"m"),
        ]
    )
    assert images_edit_parts(full, full_type) == {"prompt": b"red", "image[]": b"i", "mask": b"m"}
    typed, typed_type = driver.probe_multipart(
        [
            ("prompt", None, "text/plain", b"red"),
            ("image[]", "source.png", "image/png", b"i"),
            ("mask", "mask.png", "image/png", b"m"),
        ]
    )
    with pytest.raises(ImagesEditInputError, match="invalid_text_part"):
        images_edit_parts(typed, typed_type)


class AppTransport(httpx.BaseTransport):
    """Test-only wire transport that forwards a request into an in-process ASGI app."""

    def __init__(self, client: Any) -> None:
        self.client = client

    def handle_request(self, request: httpx.Request) -> httpx.Response:
        forwarded = {name: value for name, value in request.headers.items() if name != "host"}
        answer = self.client.request(
            request.method, request.url.path, headers=forwarded, content=request.read()
        )
        return httpx.Response(
            answer.status_code, headers=dict(answer.headers), content=answer.content
        )


@pytest.fixture
def served(root: Path, settings: driver.LauncherSettings) -> Any:
    owned = driver.OwnedScratch.create(root)
    try:
        driver.generate_material(owned, settings.bind_host)
        yield owned, driver.build_overlays(settings, owned)
    finally:
        owned.remove()


def probe_through_real_app(
    monkeypatch: Any, owned: Any, settings: Any, overlays: Any, service: Any, client: Any
) -> None:
    """Run the real SystemRuntime.request path and the real probe against a real service app."""
    monkeypatch.setattr(driver, "_owned_https_transport", lambda *_, **__: AppTransport(client))
    runtime = driver.SystemRuntime(settings, owned)
    probe = settings.sam_probe if service == "sam3" else settings.editor_probe
    driver.run_service_probe(
        runtime,
        service,
        probe,
        overlays[service],
        f"{owned.run.name}-{service}-real",
        threading.Event(),
        time.monotonic() + 5,
    )


def test_editor_probe_is_accepted_by_the_real_images_edit_route(
    served: Any, settings: Any, monkeypatch: Any
) -> None:
    from starlette.testclient import TestClient

    from image_correction.editor_service import create_editor_app

    # The sibling editor tests own the labelled fake service; they are untyped, so they are
    # imported dynamically rather than pulled into this file's strict type check.
    endpoint_tests = importlib.import_module("test_images_edit_endpoint")
    local_editor_tests = importlib.import_module("test_local_editor")
    owned, overlays = served
    served_edit = overlays["editor"].raw["editor"]["local"]["images_edit"]
    record = endpoint_tests._record()
    app = create_editor_app(
        endpoint_tests._service(record, local_editor_tests.capabilities()),
        authorization_value=owned.tokens["editor"],
        images_edit=endpoint_tests.Settings(
            served_edit["mask_encoding"], tuple(served_edit["extension_fields"])
        ),
    )
    with TestClient(app, raise_server_exceptions=False) as client:
        # Pin the producer contract: the raw key is refused on this route, Bearer is accepted.
        raw = client.post("/v1/images/edits", headers={"Authorization": owned.tokens["editor"]})
        assert raw.status_code == 401
        probe_through_real_app(monkeypatch, owned, settings, overlays, "editor", client)
    ((received,),) = record["batches"]
    probe = settings.editor_probe
    assert received.transport_prompt == probe.prompt
    assert received.seed == probe.seed and received.strength == probe.strength
    assert received.native_mask is not None


def test_sam_probe_is_accepted_by_the_real_segment_route(
    served: Any, settings: Any, monkeypatch: Any
) -> None:
    from starlette.testclient import TestClient

    from image_correction.sam3_contracts import SamProvenance, SamQueryResult, SamResponse
    from image_correction.sam3_service import (
        Sam3ManagedService,
        Sam3ServiceConfig,
        create_sam3_app,
    )

    provenance = SamProvenance(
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
    )
    batches: list[tuple[str, ...]] = []

    class LabelledAdapter:
        def process_batch(self, items: Any) -> Any:
            batches.append(tuple(item.request.request_id for item in items))
            return tuple(
                SamResponse(
                    request_id=item.request.request_id,
                    image_id=item.request.image_id,
                    results=tuple(
                        SamQueryResult(query_id=query.query_id, status="not_detected")
                        for query in item.request.queries
                    ),
                    provenance=provenance,
                )
                for item in items
            )

        def unload(self) -> None:
            pass

    owned, overlays = served
    service = Sam3ManagedService(
        Sam3ServiceConfig(
            max_image_bytes=1_000_000,
            max_request_body_bytes=1_100_000,
            max_queries_per_request=4,
            max_query_bytes=128,
            max_queue_size=4,
            max_batch_size=2,
            max_concurrent_requests=2,
            batch_window_seconds=0.05,
            request_deadline_seconds=2.0,
            worker_startup_timeout_seconds=2.0,
            max_image_pixels=16_777_216,
            shutdown_timeout_seconds=5.0,
        ),
        lambda _: LabelledAdapter(),
        provenance=provenance,
    )
    app = create_sam3_app(service, authorization_value=owned.tokens["sam3"])
    with TestClient(app, raise_server_exceptions=False) as client:
        probe_through_real_app(monkeypatch, owned, settings, overlays, "sam3", client)
    assert len(batches) == 1


def test_stuck_probe_is_refused_at_its_wave_deadline(
    root: Any, settings: Any, monkeypatch: Any
) -> None:
    wave = 1.0
    raw = settings.model_dump()
    raw["sam_probe"]["deadline_seconds"] = wave
    raw["editor_probe"]["deadline_seconds"] = wave
    # A short window ends the sampling loop, so the probe wave deadline is what refuses.
    raw["observation_window_seconds"] = 0.06
    current = job_inputs(root, driver.LauncherSettings.model_validate(raw))
    release = threading.Event()
    entered: list[float] = []
    started: list[float] = []
    stopped: list[float] = []
    original = driver.stop_child
    original_exercise = driver.exercise

    def exercise(*args: Any, **kwargs: Any) -> Any:
        entered.append(time.monotonic())
        return original_exercise(*args, **kwargs)

    def stop(*args: Any) -> Any:
        stopped.append(time.monotonic())
        release.set()
        return original(*args)

    class Stuck(RuntimeDouble):
        def request(self, service: Any, method: Any, path: Any, **kwargs: Any) -> Any:
            if service == "sam3" and method == "POST":
                started.append(time.monotonic())
                release.wait(BLOCKED_REQUEST_SECONDS)
            return super().request(service, method, path, **kwargs)

    monkeypatch.setattr(driver, "stop_child", stop)
    monkeypatch.setattr(driver, "exercise", exercise)
    try:
        report = driver.run_cluster(
            current,
            root,
            dry_run=False,
            confirm_live=True,
            qualify_editor=True,
            runtime_factory=Stuck,
        )
    finally:
        release.set()
    assert report.reason == "probe_refused" and report.scratch_removed
    assert started, "the probe request never reached the double"
    # The wave deadline runs from a submission after exercise started, so the refusal cannot
    # come earlier than one wave after entry. It must come before the stuck request could
    # have ended by itself, because the wave began no later than that request.
    assert stopped[0] - entered[0] >= wave
    assert stopped[0] - started[0] < BLOCKED_REQUEST_SECONDS


@pytest.mark.parametrize(
    ("failing", "reason"), [("editor_probe", "probe_refused"), ("job", "jobs_refused")]
)
def test_late_worker_failure_starts_teardown_promptly(
    root: Any, settings: Any, monkeypatch: Any, failing: Any, reason: Any
) -> None:
    """A failure after the sampling window must not wait behind an earlier running request."""
    # The short window ends sampling before the failure; every other bound stays at its
    # guard value so only the injected failure can end the run.
    current = job_inputs(root, expiring(settings, observation_window_seconds=0.06))
    release = threading.Event()
    lock = threading.Lock()
    reads: list[int] = []
    failure_at: list[float] = []
    stop_at: list[float] = []
    original = driver.stop_child

    def stop(*args: Any) -> Any:
        stop_at.append(time.monotonic())
        release.set()
        return original(*args)

    class LateFailure(RuntimeDouble):
        def request(self, service: Any, method: Any, path: Any, **kwargs: Any) -> Any:
            if failing == "editor_probe" and method == "POST":
                if service == "sam3":
                    release.wait(BLOCKED_REQUEST_SECONDS)
                if service == "editor":
                    time.sleep(0.1)
                    failure_at.append(time.monotonic())
                    return 503, {}
            if (
                failing == "job"
                and path.startswith("/v1/correction/jobs/")
                and path != "/v1/correction/jobs/b3-readiness"
            ):
                with lock:
                    reads.append(len(reads))
                    first = len(reads) == 1
                if first:
                    release.wait(BLOCKED_REQUEST_SECONDS)
                else:
                    time.sleep(0.1)
                    failure_at.append(time.monotonic())
                    return 500, {}
            return super().request(service, method, path, **kwargs)

    monkeypatch.setattr(driver, "stop_child", stop)
    try:
        report = driver.run_cluster(
            current,
            root,
            dry_run=False,
            confirm_live=True,
            qualify_editor=True,
            runtime_factory=LateFailure,
        )
    finally:
        release.set()
    assert report.reason == reason and report.scratch_removed
    # Teardown began before the earlier blocked request could have ended by itself.
    assert 0 <= stop_at[0] - failure_at[0] < TEARDOWN_LATENCY_BOUND_SECONDS


@pytest.mark.parametrize(
    "phase", ["configuration", "identity", "credentials", "bind", "model_load"]
)
def test_owned_startup_phase_is_truthful(
    root: Any, settings: Any, monkeypatch: Any, phase: str
) -> None:
    import contextlib
    import errno

    import image_correction.owned_service_diagnostics as diagnostics
    from image_correction.owned_service_events import emit_failure, run_listener

    owned = driver.OwnedScratch.create(root)
    try:
        driver.generate_material(owned, settings.bind_host)
        overlay = driver.build_overlays(settings, owned)["editor"]
        config = overlay.path
        service_id = overlay.resolved.settings.editor.local.service.service_id
        if phase == "configuration":
            config.write_text("malformed: [", encoding="utf-8")
        if phase == "identity":
            service_id = "wrong-listener"
        if phase == "credentials":

            def refuse(*args, **kwargs):
                raise ValueError("private-dummy")

            monkeypatch.setattr(diagnostics, "preflight_credentials", refuse)

        @contextlib.contextmanager
        def capture(log):
            yield lambda code: (log.write((code + "\n").encode("ascii")), log.flush())

        monkeypatch.setattr(diagnostics, "_capture", capture)
        invoked = []

        def invoke():
            invoked.append(True)
            if phase == "bind":

                def bind():
                    raise OSError(errno.EADDRINUSE, "private-bind-detail")

                run_listener(bind)
            emit_failure("model_load")
            raise RuntimeError("private-model-detail")

        log = root / "runs" / owned.run.name / (phase + ".log")
        assert (
            diagnostics.run_with_diagnostics(
                root, config, "editor", service_id, log, invoke, require_test_security=True
            )
            == 2
        )
        lines = set(log.read_text(encoding="ascii").splitlines())
        reason = (
            "owned_child_credentials_refused"
            if phase == "credentials"
            else "owned_child_setup_refused"
        )
        assert "startup_phase_" + phase in lines
        assert reason in lines and diagnostics.startup_failure(log) == reason
        assert diagnostics.credential_failure(log) is (phase == "credentials")
        assert invoked == ([] if phase in {"configuration", "identity", "credentials"} else [True])
        assert all("private" not in line for line in lines)
    finally:
        owned.remove()


@pytest.mark.parametrize("service", driver.SERVICES)
@pytest.mark.parametrize("platform", ["win32", "linux"])
def test_owned_log_producer_matches_launcher_consumer(
    root: Any, settings: Any, monkeypatch: Any, service: str, platform: str
) -> None:
    owned = driver.OwnedScratch.create(root)
    try:
        driver.generate_material(owned, settings.bind_host)
        overlay = driver.build_overlays(settings, owned)[service]
        python = root / ".venv" / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
        python.parent.mkdir(parents=True)
        python.write_bytes(b"spawn-double-only")
        monkeypatch.setattr(
            driver, "sys", SimpleNamespace(prefix=str(root / ".venv"), platform=platform)
        )

        class Job:
            def spawn_project_python(self, **kwargs):
                stop = Path(kwargs["argv"][-2])
                return ProcessDouble(9876, stop, crashed=True)

        class Linux:
            @classmethod
            def spawn(cls, **kwargs):
                return Job().spawn_project_python(**kwargs)

        monkeypatch.setattr(driver, "WindowsJob", Job)
        monkeypatch.setattr(driver, "LinuxOwnedProcess", Linux)
        child = driver.SystemRuntime(settings, owned).spawn(overlay, owned, settings)
        emitted = []

        def diagnose(_r, _c, _k, _s, log, _invoke, **kwargs):
            emitted.append(log)
            log.write_bytes(b"owned_child_credentials_refused\n")
            return 2

        monkeypatch.setattr(driver, "run_with_diagnostics", diagnose)
        monkeypatch.setenv("PYTHONPATH", str(Path(driver.__file__).resolve().parents[1]))
        assert driver.serve_child(service, root, overlay.path, child.stop_file, 0.1) == 2
        assert emitted == [child.log_path]
        assert child.log_path.name == service + ".log"
        with pytest.raises(driver.LauncherError, match=r"^owned_child_credentials_refused$"):
            driver.wait_ready(RuntimeDouble(settings, owned), child, settings, ())
    finally:
        owned.remove()


def test_descendant_failure_survives_gateway_catch_and_thread(
    tmp_path: Path, monkeypatch: Any
) -> None:
    import contextlib

    import image_correction.owned_service_diagnostics as diagnostics
    from image_correction.paths import ProjectPaths
    from image_correction.qwen_service import QwenServerSupervisor, QwenServiceError

    config = SimpleNamespace(
        validate=lambda _p: config,
        startup_timeout_seconds=1.0,
        shutdown_timeout_seconds=1.0,
        command=lambda: ["labelled-child"],
        measurement_artifacts=None,
    )
    children = []

    def factory(_argv, **kwargs):
        assert kwargs["stdout"] == kwargs["stderr"] == subprocess.DEVNULL
        code = (
            "import image_correction,pathlib,sys; "
            "origin = pathlib.Path(image_correction.__file__).resolve().parent; "
            "assert origin == pathlib.Path(sys.argv[1]); "
            "print('public-dummy-descendant', file=sys.stderr); sys.exit(2)"
        )
        process = subprocess.Popen(
            [sys.executable, "-c", code, str(Path(driver.__file__).resolve().parent)], **kwargs
        )
        process.wait(timeout=HANG_GUARD_SECONDS)
        children.append(process)
        return process

    supervisor = QwenServerSupervisor(ProjectPaths(tmp_path), config, process_factory=factory)
    monkeypatch.setattr(supervisor, "_require_available_port", lambda: None)
    monkeypatch.setattr(supervisor, "_runtime_environment", lambda: dict(os.environ))
    monkeypatch.setattr(diagnostics, "load_service_settings", lambda *a: object())
    monkeypatch.setattr(diagnostics, "select_listener", lambda *a: object())
    monkeypatch.setattr(diagnostics, "preflight_credentials", lambda *a, **kw: None)

    @contextlib.contextmanager
    def capture(log):
        yield lambda code: (log.write((code + "\n").encode("ascii")), log.flush())

    monkeypatch.setattr(diagnostics, "_capture", capture)
    caught = []

    def gateway():
        try:
            supervisor.start()
        except QwenServiceError:
            caught.append("503-upstream_unavailable-double")

    def invoke():
        thread = threading.Thread(target=gateway)
        thread.start()
        thread.join(15)
        assert not thread.is_alive()
        return 0

    log = tmp_path / "runs/vlm.log"
    assert (
        diagnostics.run_with_diagnostics(
            tmp_path,
            Path("configs/double.yaml"),
            "vlm",
            None,
            log,
            invoke,
            require_test_security=True,
        )
        == 0
    )
    assert caught == ["503-upstream_unavailable-double"]
    assert set(log.read_text(encoding="ascii").splitlines()) == {
        "child_started",
        "startup_phase_model_load",
        "descendant_startup_model_load_refused",
        "descendant_reason_child_exited_before_ready",
    }
    assert diagnostics.startup_failure(log) is None
    assert children[0].poll() == 2 and supervisor.owned_pid is None
    from image_correction.owned_service_events import emit_failure

    before = log.read_bytes()
    emit_failure("model_load", descendant=True)
    assert log.read_bytes() == before  # No sink remains after wrapper teardown.


@pytest.mark.parametrize("stage", ["cancelled", "prior_cleanup", "bind", "environment", "disk"])
def test_descendant_startup_refusal_keeps_phase_and_cleanup(
    tmp_path: Path, monkeypatch: Any, stage: str
) -> None:
    from image_correction.owned_service_events import event_sink
    from image_correction.paths import ProjectPaths
    from image_correction.qwen_service import QwenServerSupervisor, QwenServiceError

    config = SimpleNamespace(
        validate=lambda _p: config,
        startup_timeout_seconds=1.0,
        shutdown_timeout_seconds=1.0,
        command=lambda: ["labelled-no-spawn"],
        measurement_artifacts=None,
    )

    def refuse(*args, **kwargs):
        raise OSError("public-dummy-refusal")

    supervisor = QwenServerSupervisor(ProjectPaths(tmp_path), config, process_factory=refuse)
    monkeypatch.setattr(
        supervisor, "_require_available_port", refuse if stage == "bind" else lambda: None
    )
    monkeypatch.setattr(
        supervisor, "_runtime_environment", refuse if stage == "environment" else lambda: {}
    )
    events = []
    stops = []
    if stage == "prior_cleanup":
        supervisor._process = SimpleNamespace(poll=lambda: 2)

    def stop(**kwargs):
        stops.append(True)
        if stage == "prior_cleanup":
            refuse()

    monkeypatch.setattr(supervisor, "_stop_locked", stop)
    cancel = threading.Event()
    if stage == "cancelled":
        cancel.set()

    def sink(code):
        if stage == "disk":
            raise OSError("public-disk-failure")
        events.append(code)

    with event_sink(sink), pytest.raises((OSError, QwenServiceError)):
        supervisor.start(cancel_event=cancel)
    if stage == "disk":
        assert stops == [True]
    else:
        phase = (
            "bind"
            if stage == "bind"
            else ("configuration" if stage == "environment" else "model_load")
        )
        expected = ["startup_phase_" + phase, "descendant_startup_" + phase + "_refused"]
        if stage in {"cancelled", "prior_cleanup"}:
            expected.append(
                "descendant_reason_"
                + ("startup_cancelled" if stage == "cancelled" else "owned_cleanup_failed")
            )
        assert events == expected
        assert stops == ([True] if stage == "prior_cleanup" else [])


@pytest.mark.parametrize("error", ["typed_bind", "typed_bind_after_reset", "text", "lifespan"])
def test_listener_collapsed_exit_has_only_proven_phase(error: str) -> None:
    import errno
    import logging

    from image_correction.owned_service_events import event_sink, run_listener

    logger = logging.getLogger("uvicorn.error")
    before = tuple(logger.handlers)
    factory_before = logging.getLogRecordFactory()
    events = []

    def runner():
        if error.startswith("typed_bind"):
            try:
                if error == "typed_bind_after_reset":
                    logger.handlers.clear()  # Uvicorn logging setup removes prior handlers.
                logger.error(OSError(errno.EADDRINUSE, "public-dummy"))
            finally:
                logger.handlers[:] = before
        elif error == "text":
            logger.error("startup_phase_bind owned_child_credentials_refused dummy-key")
        raise SystemExit(3)  # The installed uvicorn collapses bind and lifespan alike.

    with event_sink(events.append), pytest.raises(SystemExit):
        run_listener(runner)
    assert events == (
        ["startup_phase_bind", "owned_child_setup_refused"]
        if error.startswith("typed_bind")
        else []
    )
    assert tuple(logger.handlers) == before
    assert logging.getLogRecordFactory() is factory_before


@pytest.mark.parametrize("case", ["wrong_kind", "missing_profile", "missing_listener"])
def test_owned_setup_inputs_never_become_credential_refusal(
    root: Any, settings: Any, monkeypatch: Any, case: str
) -> None:
    import contextlib

    import image_correction.owned_service_diagnostics as diagnostics

    owned = driver.OwnedScratch.create(root)
    try:
        driver.generate_material(owned, settings.bind_host)
        overlay = driver.build_overlays(settings, owned)["editor"]
        config = overlay.path
        if case == "wrong_kind":
            overlay.raw["service_profile"] = "vlm"
            config.write_text(yaml.safe_dump(overlay.raw), encoding="utf-8")
        elif case == "missing_profile":
            config = root / "configs/missing.yaml"
        else:
            resolved = SimpleNamespace(
                settings=SimpleNamespace(editor=SimpleNamespace(local_services={}, local=None))
            )
            monkeypatch.setattr(diagnostics, "load_service_settings", lambda *a: resolved)

        @contextlib.contextmanager
        def capture(log):
            yield lambda code: (log.write((code + "\n").encode("ascii")), log.flush())

        monkeypatch.setattr(diagnostics, "_capture", capture)

        def unexpected():
            pytest.fail("invalid setup invoked service")

        log = root / "runs" / owned.run.name / "setup.log"
        assert (
            diagnostics.run_with_diagnostics(
                root, config, "editor", None, log, unexpected, require_test_security=True
            )
            == 2
        )
        phase = "identity" if case == "missing_listener" else "configuration"
        assert set(log.read_text(encoding="ascii").splitlines()) == {
            "startup_phase_" + phase,
            "owned_child_setup_refused",
        }
        assert not diagnostics.credential_failure(log)
    finally:
        owned.remove()


def test_unchanged_shipped_example_dry_run_with_labelled_doubles(root: Path) -> None:
    selected = driver.LauncherSettings.model_validate_json(
        (root / "scripts/b3-launcher.example.json").read_bytes()
    )
    report = driver.run_cluster(
        selected,
        root,
        dry_run=True,
        confirm_live=False,
        qualify_editor=False,
        runtime_factory=RuntimeDouble,
    )
    assert report.outcome == "dry_run_validated" and report.reason is None
    assert report.scratch_removed and not report.children and not report.jobs


@pytest.mark.parametrize("field", ["request_deadline_seconds", "worker_startup_timeout_seconds"])
def test_b3_omitted_correction_sam_budget_is_refused(root: Path, settings: Any, field: str) -> None:
    """Decision 315 (R-255): an omitted SAM budget is refused, never a schema default."""

    from image_correction.config import ConfigurationError

    path = root / settings.profile_paths["correction"]
    raw = yaml.safe_load(path.read_text(encoding="utf-8"))
    del raw["segmentation"][field]
    path.write_text(yaml.safe_dump(raw), encoding="utf-8")
    with pytest.raises(ConfigurationError) as refused:
        driver.load_launcher_profiles(settings, root)
    assert field in f"{refused.value} {refused.value.__cause__}"


@pytest.mark.parametrize("spelling", ["", " ~"])
def test_b3_an_empty_call_limit_in_a_service_profile_is_refused(
    root: Path, settings: Any, spelling: str
) -> None:
    """Fix round 2 (decisions 457, 461): the launcher's profile read is the strict loader too."""

    path = root / settings.profile_paths["correction"]
    text = path.read_text(encoding="utf-8")
    key = "gemini_planner_logical_call_limit: 6"
    assert text.count(key) == 1
    path.write_text(text.replace(key, f"gemini_planner_logical_call_limit:{spelling}"), "utf-8")
    with pytest.raises(yaml.YAMLError, match="call limit"):
        driver.load_launcher_profiles(settings, root)


def test_b3_declared_null_correction_sam_startup_budget_composes(root: Path, settings: Any) -> None:
    """A declared null startup budget (the former omitted default) still composes."""

    field = "worker_startup_timeout_seconds"
    path = root / settings.profile_paths["correction"]
    raw = yaml.safe_load(path.read_text(encoding="utf-8"))
    raw["segmentation"][field] = None
    path.write_text(yaml.safe_dump(raw), encoding="utf-8")
    profiles = driver.load_launcher_profiles(settings, root)
    sam = profiles["correction"].settings.require_segmentation()
    assert getattr(sam, field) is None
    assert driver.server_lease_budgets(settings, profiles)["sam3"].hold_seconds == (
        sam.end_to_end_deadline_seconds + 4.0
    )
    owned = driver.OwnedScratch.create(root)
    try:
        driver.generate_material(owned, settings.bind_host)
        overlays = driver.build_overlays(settings, owned)
        assert getattr(
            overlays["correction"].resolved.settings.require_segmentation(), field
        ) == getattr(sam, field)
    finally:
        owned.remove()


@pytest.mark.parametrize("service", driver.SERVICES)
def test_b3_a_profile_without_its_paths_block_is_refused(
    root: Path, settings: Any, service: str
) -> None:
    # The premise of the former "omitted paths use common defaults" test, inverted by cd343b60
    # (decisions 628-633): the block is required, so an omission is refused, never defaulted.
    path = root / settings.profile_paths[service]
    assert driver.load_launcher_profiles(settings, root)[service]  # the control composes
    raw = yaml.safe_load(path.read_text(encoding="utf-8"))
    del raw["paths"]
    path.write_text(yaml.safe_dump(raw), encoding="utf-8")
    # The loader redacts the validation detail, so the control above pins the cause.
    with pytest.raises(ValueError, match="did not pass validation"):
        driver.load_launcher_profiles(settings, root)


@pytest.mark.parametrize("service", driver.SERVICES)
def test_b3_explicit_paths_use_the_owned_scratch_root(
    root: Path, settings: Any, service: str
) -> None:
    # cd343b60 (decisions 628-633) requires the launcher fixtures' explicit paths block.
    owned = driver.OwnedScratch.create(root)
    try:
        driver.generate_material(owned, settings.bind_host)
        overlays = driver.build_overlays(settings, owned)
        assert overlays[service].raw["paths"]["temp_root"] == owned.run.relative_to(root).as_posix()
        assert overlays[service].resolved.project_paths.root == root
    finally:
        owned.remove()


def test_b3_holds_use_server_deadlines_and_cleanup_not_client_budgets(root: Path) -> None:
    selected = driver.LauncherSettings.model_validate_json(
        (root / "scripts/b3-launcher.example.json").read_bytes()
    )
    profiles = driver.load_launcher_profiles(selected, root)
    budgets = driver.server_lease_budgets(selected, profiles)
    assert {name: b.hold_seconds for name, b in budgets.items()} == {
        "vlm": None,
        "sam3": 424.0,
        "editor": 490.0,
        "embedding": None,
    }
    # Tiny caller/job/probe values cannot shorten these three server-owned holds.
    changed = selected.model_copy(update={"jobs_seconds": 0.1, "request_seconds": 0.1})
    correction = profiles["correction"].settings
    correction = correction.model_copy(
        update={
            "vision": correction.require_vision().model_copy(
                update={"request_timeout_seconds": 1.0}
            ),
            "editor": correction.editor.model_copy(update={"openai_images_routes": {}}),
        }
    )
    knowledge = profiles["knowledge"].settings
    knowledge = knowledge.model_copy(
        update={
            "knowledge": knowledge.knowledge.model_copy(
                update={
                    "embedding": knowledge.knowledge.embedding.model_copy(
                        update={"request_timeout_seconds": 1.0}
                    )
                }
            )
        }
    )
    profiles["correction"] = replace(profiles["correction"], settings=correction)
    profiles["knowledge"] = replace(profiles["knowledge"], settings=knowledge)
    again = driver.server_lease_budgets(changed, profiles)
    assert all(
        again[name].hold_seconds == budgets[name].hold_seconds
        for name in ("vlm", "editor", "embedding")
    )


@pytest.mark.parametrize("provider,expected", [("local", 17.0), ("claude", 60.0)])
def test_b3_vlm_deadline_follows_verification_timeout_only_for_the_qwen_verifier(
    root: Path, provider: str, expected: float
) -> None:
    selected = driver.LauncherSettings.model_validate_json(
        (root / "scripts/b3-launcher.example.json").read_bytes()
    )
    profiles = driver.load_launcher_profiles(selected, root)
    assert driver.server_lease_budgets(selected, profiles)["vlm"].deadline_seconds == 60.0
    correction = profiles["correction"].settings
    # model_copy skips validation: only the two fields under test change.
    correction = correction.model_copy(
        update={
            "verification": correction.verification.model_copy(
                update={"provider_id": provider, "timeout_seconds": 17.0}
            )
        }
    )
    profiles["correction"] = replace(profiles["correction"], settings=correction)
    assert driver.server_lease_budgets(selected, profiles)["vlm"].deadline_seconds == expected


@pytest.mark.parametrize(
    "holder,expected", [("vlm", None), ("sam3", 440.0), ("editor", 500.0), ("embedding", None)]
)
def test_b3_server_cleanup_nondefault_override(root: Path, holder: str, expected: float) -> None:
    selected = driver.LauncherSettings.model_validate_json(
        (root / "scripts/b3-launcher.example.json").read_bytes()
    )
    path = root / selected.profile_paths[holder]
    raw = yaml.safe_load(path.read_text(encoding="utf-8"))
    if holder == "vlm":
        raw["vision"]["shutdown_timeout_seconds"] = 20.0
        raw["vision"]["service"]["graceful_shutdown_seconds"] = 40
    elif holder == "sam3":
        raw["segmentation"]["worker_shutdown_seconds"] = 18.0
    elif holder == "editor":
        for section in [raw["editor"]["local"], *raw["editor"]["local_services"].values()]:
            section["worker_shutdown_seconds"] = 15.0
    else:
        raw["embedding"]["engine"]["backend_close_timeout_seconds"] = 20.0
    path.write_text(yaml.safe_dump(raw), encoding="utf-8")
    profiles = driver.load_launcher_profiles(selected, root)
    assert driver.server_lease_budgets(selected, profiles)[holder].hold_seconds == expected


@pytest.mark.parametrize(
    "service,field,value,hold,deadline",
    [
        ("vlm", "vision.service.request_timeout_seconds", 740.0, None, 60.0),
        ("sam3", "segmentation.request_deadline_seconds", 380.0, 424.0, 300.0),
        ("sam3", "segmentation.worker_startup_timeout_seconds", 160.0, 424.0, 300.0),
        ("sam3", "segmentation.worker_kill_seconds", 10.0, 432.0, 300.0),
        ("editor", "editor.local.worker_kill_seconds", 10.0, 495.0, 300.0),
        ("editor", "editor.local.worker_startup_timeout_seconds", 160.0, 470.0, 300.0),
        ("embedding", "embedding.api.request_timeout_seconds", 620.0, None, 60.0),
        ("embedding", "embedding.api.cleanup_timeout_seconds", 15.0, None, 60.0),
    ],
)
def test_b3_effective_server_budget_field_overrides(
    root: Path, service: str, field: str, value: float, hold: float, deadline: float
) -> None:
    selected = driver.LauncherSettings.model_validate_json(
        (root / "scripts/b3-launcher.example.json").read_bytes()
    )
    path = root / selected.profile_paths[service]
    raw = yaml.safe_load(path.read_text(encoding="utf-8"))
    section = raw
    parts = field.split(".")
    for part in parts[:-1]:
        section = section[part]
    section[parts[-1]] = value
    # A longer served deadline needs a drain at least as long (S2).
    scaling = raw["scaling"]
    scaling["drain_deadline_seconds"] = max(scaling["drain_deadline_seconds"], int(value))
    if service == "editor":
        raw["editor"]["local_services"]["sdxl"][parts[-1]] = value
    if field == "embedding.api.cleanup_timeout_seconds":
        raw["embedding"]["api"]["server_graceful_shutdown_seconds"] = 20
    path.write_text(yaml.safe_dump(raw), encoding="utf-8")
    budgets = driver.server_lease_budgets(selected, driver.load_launcher_profiles(selected, root))
    assert budgets[service].hold_seconds == hold
    assert budgets[service].deadline_seconds == deadline


@pytest.mark.parametrize("shorter_vlm", [False, True])
def test_b3_single_gpu_is_unsatisfiable_and_dry_run_names_conflict(
    root: Path, shorter_vlm: bool
) -> None:
    selected = driver.LauncherSettings.model_validate_json(
        (root / "scripts/b3-launcher.example.json").read_bytes()
    )
    _share_gpu_zero(root, selected, driver.GPU_SERVICES)
    if shorter_vlm:
        path = root / selected.profile_paths["vlm"]
        raw = yaml.safe_load(path.read_text(encoding="utf-8"))
        raw["vision"].update(startup_timeout_seconds=30.0, request_timeout_seconds=10.0)
        # The verifier deadline may not exceed the shortened vision deadline.
        raw["verification"]["timeout_seconds"] = 10.0
        raw["vision"]["service"]["request_timeout_seconds"] = 40.0
        path.write_text(yaml.safe_dump(raw), encoding="utf-8")
    with pytest.raises(
        driver.LauncherError, match="shared_gpu_lease_budget_unsatisfiable"
    ) as caught:
        driver.load_launcher_profiles(selected, root)
    assert caught.value.services == (("vlm",) if shorter_vlm else ("vlm", "sam3"))
    report = driver.run_cluster(
        selected,
        root,
        dry_run=True,
        confirm_live=False,
        qualify_editor=False,
        runtime_factory=RuntimeDouble,
    )
    assert report.outcome == "failed"
    assert report.reason == "shared_gpu_lease_budget_unsatisfiable"
    assert report.lease_budget_services == caught.value.services
    assert report.scratch_removed and not report.children and not report.jobs


@pytest.mark.parametrize(
    "wait,deadline,expected",
    [
        (40.0, 100.0, None),
        (39.0, 100.0, "lease_timeout_below_probe_hold"),
        (100.0, 100.0, "shared_gpu_lease_budget_unsatisfiable"),
        (40.0, 40.0, "shared_gpu_lease_budget_unsatisfiable"),
        (39.0, 40.0, "shared_gpu_lease_budget_unsatisfiable"),
    ],
)
def test_b3_shared_gpu_pairwise_boundaries(wait: float, deadline: float, expected: Any) -> None:
    budgets = {
        "vlm": driver.ServiceLeaseBudget((0, 2), 30.0, deadline, wait),
        "sam3": driver.ServiceLeaseBudget((1, 2), 40.0, 100.0, 30.0),
        # Disjoint high holds must not constrain either of the above services.
        "embedding": driver.ServiceLeaseBudget((3,), 900.0, 1000.0, 20.0),
    }
    if expected is None:
        driver.validate_shared_gpu_budgets(budgets)
    else:
        with pytest.raises(driver.LauncherError) as caught:
            driver.validate_shared_gpu_budgets(budgets)
        assert caught.value.code == expected


def test_b3_shared_vlm_sam_fails_closed_for_chains_and_queue(root: Path) -> None:
    selected = driver.LauncherSettings.model_validate_json(
        (root / "scripts/b3-launcher.example.json").read_bytes()
    )
    _share_gpu_zero(root, selected, ("vlm", "sam3"))
    with pytest.raises(driver.LauncherError) as caught:
        driver.load_launcher_profiles(selected, root)
    assert caught.value.code == "shared_gpu_lease_budget_unsatisfiable"
    assert {gap.kind for gap in caught.value.uncovered_pairs} == {"hold_unbounded", "pair_hold"}


def test_shipped_distinct_gpu_waits_fit_own_deadlines(root: Path) -> None:
    selected = driver.LauncherSettings.model_validate_json(
        (root / "scripts/b3-launcher.example.json").read_bytes()
    )
    owned = driver.OwnedScratch.create(root)
    try:
        driver.generate_material(owned, selected.bind_host)
        overlays = driver.build_overlays(selected, owned)
        assert {name: overlays[name].gpu_ids for name in driver.GPU_SERVICES} == {
            "vlm": (2,),
            "sam3": (0,),
            "editor": (1,),
            "embedding": (3,),
        }
        sam = overlays["sam3"].resolved.settings.segmentation
        assert sam is not None and sam.gpu_sharing is not None
        lease = sam.gpu_sharing.lease_timeout_seconds
        assert lease is not None
        assert lease == 240.0
        assert lease < min(selected.sam_probe.deadline_seconds, 300.0)
        assert selected.sam_probe.deadline_seconds > selected.editor_probe.deadline_seconds
        editor = overlays["editor"].resolved.settings.editor.local
        assert editor is not None and editor.gpu_sharing is not None
        assert editor.gpu_sharing.lease_timeout_seconds == 240.0
        assert editor.gpu_sharing.lease_timeout_seconds < editor.end_to_end_deadline_seconds
    finally:
        owned.remove()


def test_b3_budget_diagnostic_services_are_allowlisted() -> None:
    with pytest.raises(ValueError, match="unknown GPU service"):
        driver.LauncherError("shared_gpu_lease_budget_unsatisfiable", ("untrusted-service",))
    with pytest.raises(ValidationError, match="unknown GPU budget service"):
        driver.ClusterReport(
            evidence_type="cpu_dry_run",
            outcome="failed",
            reason="shared_gpu_lease_budget_unsatisfiable",
            lease_budget_services=("untrusted-service",),
            services=dict.fromkeys(driver.SERVICES, driver.ServiceCheck()),
            children=(),
            jobs=(),
            concurrent_submission=False,
            gpu_returned="not_run",
            ports_free=True,
            scratch_removed=True,
            reclaimed_bytes=0,
        )


@pytest.mark.parametrize(
    "kind,code,expected",
    [
        ("launcher", "setup_refused", "settings_refused"),
        ("launcher", "editor_evidence_required", "settings_refused"),
        ("launcher", "lease_timeout_below_probe_hold", "request_budget_refused"),
        ("launcher", "jobs_timeout", "deadline_exceeded"),
        ("launcher", "request_timeout", "deadline_exceeded"),
        ("launcher", "jobs_refused", "service_http_refused"),
        ("launcher", "boundary_refused", "request_transport_refused"),
        ("launcher", "response_invalid", "response_invalid"),
        ("launcher", "device_mismatch", "response_invalid"),
        ("launcher", "idle_lease_refused", "response_invalid"),
        ("launcher", "interrupted", "interrupted"),
        ("launcher", "unexpected_exception", "unexpected_failure"),
        ("embedding", "embedding_timeout", "deadline_exceeded"),
        ("embedding", "embedding_http_refused", "service_http_refused"),
        ("embedding", "embedding_request_failed", "request_transport_refused"),
        ("embedding", "embedding_response_invalid", "response_invalid"),
        ("embedding", "embedding_model_mismatch", "response_invalid"),
        ("embedding", "embedding_count_mismatch", "response_invalid"),
        ("embedding", "embedding_index_mismatch", "response_invalid"),
        ("embedding", "embedding_vector_invalid", "response_invalid"),
        ("embedding", "embedding_dimension_mismatch", "response_invalid"),
        ("embedding", "embedding_vector_non_finite", "response_invalid"),
        ("embedding", "embedding_response_too_large", "response_invalid"),
        ("embedding", "embedding_overloaded", "request_budget_refused"),
        ("embedding", "embedding_batch_size_invalid", "request_budget_refused"),
        ("embedding", "embedding_input_too_large", "request_budget_refused"),
        ("embedding", "embedding_input_invalid", "settings_refused"),
        ("embedding", "embedding_client_closed", "settings_refused"),
        ("embedding", "embedding_close_failed", "unexpected_failure"),
        ("embedding", "unknown", "unexpected_failure"),
    ],
)
def test_probe_reason_mapping_every_fixed_code(
    root: Path,
    settings: Any,
    kind: str,
    code: str,
    expected: str,
) -> None:
    from image_correction.openai_embeddings import OpenAIEmbeddingError

    owned = driver.OwnedScratch.create(root)
    try:
        driver.generate_material(owned, settings.bind_host)
        overlays = driver.build_overlays(settings, owned)
        diagnostics = driver.ProbeDiagnostics(
            RuntimeDouble(settings, owned), settings, owned, overlays
        )
        error = (
            driver.LauncherError(cast(driver.Reason, code))
            if kind == "launcher"
            else OpenAIEmbeddingError(code, "UNTRUSTED-public-dummy-text")
        )

        def refuse():
            raise error

        with pytest.raises(type(error)):
            diagnostics.run("correction", "mapping", refuse)
        record = diagnostics.snapshot()[0]
        assert record.reason == expected and record.outcome == "refused"
        assert "UNTRUSTED" not in record.model_dump_json()
    finally:
        owned.remove()


@pytest.mark.parametrize(
    "failure,code",
    [
        (httpx.ReadTimeout("UNTRUSTED"), "request_timeout"),
        (httpx.ConnectError("UNTRUSTED"), "boundary_refused"),
        (ValueError("UNTRUSTED"), "response_invalid"),
    ],
)
def test_system_request_retains_typed_failure_without_text(
    root: Path,
    settings: Any,
    monkeypatch: Any,
    failure: Exception,
    code: str,
) -> None:
    owned = driver.OwnedScratch.create(root)
    try:
        owned.tokens = dict.fromkeys(driver.SERVICES, "labelled-dummy-token")

        def refuse(_request):
            if isinstance(failure, ValueError):
                return httpx.Response(200, json=[])
            raise failure

        monkeypatch.setattr(driver, "client_verify", lambda _: None)
        monkeypatch.setattr(
            driver, "_owned_https_transport", lambda *a, **kw: httpx.MockTransport(refuse)
        )
        runtime = driver.SystemRuntime(settings, owned)
        with pytest.raises(driver.LauncherError) as caught:
            runtime.request("correction", "GET", "/health", timeout=1.0)
        assert caught.value.code == code
        assert str(caught.value) == code and caught.value.__cause__ is None
    finally:
        owned.remove()


def test_snapshot_aborts_running_probe_and_blocks_late_update(
    root: Path,
    settings: Any,
) -> None:
    owned = driver.OwnedScratch.create(root)
    release, running = threading.Event(), threading.Event()
    worker = None
    try:
        driver.generate_material(owned, settings.bind_host)
        overlays = driver.build_overlays(settings, owned)
        diagnostics = driver.ProbeDiagnostics(
            RuntimeDouble(settings, owned), settings, owned, overlays
        )

        def probe():
            running.set()
            assert release.wait(HANG_GUARD_SECONDS)

        worker = threading.Thread(target=diagnostics.run, args=("sam3", "running", probe))
        worker.start()
        assert running.wait(HANG_GUARD_SECONDS)
        frozen = diagnostics.snapshot()
        assert frozen[0].outcome == "aborted" and frozen[0].reason == "interrupted"
        release.set()
        worker.join(HANG_GUARD_SECONDS)
        assert not worker.is_alive()
        assert diagnostics.snapshot() == frozen
    finally:
        release.set()
        if worker is not None:
            worker.join(HANG_GUARD_SECONDS)
        owned.remove()


@pytest.mark.parametrize("refused", [False, True])
def test_after_sample_oserror_preserves_original_probe_result(
    root: Path,
    settings: Any,
    monkeypatch: Any,
    refused: bool,
) -> None:
    owned = driver.OwnedScratch.create(root)
    try:
        driver.generate_material(owned, settings.bind_host)
        overlays = driver.build_overlays(settings, owned)
        diagnostics = driver.ProbeDiagnostics(
            RuntimeDouble(settings, owned), settings, owned, overlays
        )
        observe = diagnostics._observe
        before = observe()
        calls = []

        def sample_after():
            calls.append(True)
            if len(calls) == 1:
                return before
            raise OSError("UNTRUSTED-observation-text")

        monkeypatch.setattr(diagnostics, "_observe", sample_after)
        original = driver.ProbeRefusedError("service_http_refused")

        def probe():
            if refused:
                raise original
            return 42

        if refused:
            with pytest.raises(driver.ProbeRefusedError) as caught:
                diagnostics.run("editor", "after", probe)
            assert caught.value is original
        else:
            assert diagnostics.run("editor", "after", probe) == 42
        record = diagnostics.snapshot()[0]
        assert record.outcome == ("refused" if refused else "passed")
        assert record.reason == ("service_http_refused" if refused else None)
        assert all(item.after.status == "not_observed" for item in record.services.values())
    finally:
        owned.remove()


@pytest.mark.parametrize(
    "failure,expected",
    [
        ("http", "service_http_refused"),
        ("timeout", "deadline_exceeded"),
        ("invalid", "response_invalid"),
        ("transport", "request_transport_refused"),
        ("missing_config", "settings_refused"),
    ],
)
def test_embedding_qualification_keeps_failure_provenance(
    root: Path,
    settings: Any,
    monkeypatch: Any,
    failure: str,
    expected: str,
) -> None:
    owned = driver.OwnedScratch.create(root)
    try:
        driver.generate_material(owned, settings.bind_host)
        overlays = driver.build_overlays(settings, owned)
        runtime = RuntimeDouble(settings, owned)
        runtime.overlays = overlays
        request = runtime.request

        def fail_embedding(service, method, path, **kwargs):
            if method == "POST" and service == "embedding":
                if failure == "http":
                    return 503, {}
                if failure == "timeout":
                    raise driver.LauncherError("request_timeout")
                if failure == "transport":
                    raise driver.LauncherError("boundary_refused")
                return 200, {"data": []}
            return request(service, method, path, **kwargs)

        monkeypatch.setattr(runtime, "request", fail_embedding)
        if failure == "missing_config":
            monkeypatch.setattr(
                driver,
                "assemble_knowledge_runtime_settings",
                lambda _: SimpleNamespace(external_embedding=None),
            )
        checks = {name: driver.ServiceCheck() for name in driver.SERVICES}
        diagnostics = driver.ProbeDiagnostics(runtime, settings, owned, overlays)
        with pytest.raises((driver.LauncherError, driver.OpenAIEmbeddingError)):
            diagnostics.run(
                "embedding",
                "qualification",
                driver.qualify_embedding,
                runtime,
                settings,
                owned,
                overlays,
                checks,
            )
        assert diagnostics.snapshot()[0].reason == expected
    finally:
        owned.remove()


def qualify_embedding_with(
    root: Path, settings: Any, *, client_owned: bool, withhold_role_echo: bool = False
) -> tuple[bool, Any, Any]:
    """Run the real ``qualify_embedding`` against the double: (written, evidence JSON, error)."""
    if client_owned:
        make_client_owned(root)
    owned = driver.OwnedScratch.create(root)
    try:
        driver.generate_material(owned, settings.bind_host)
        overlays = driver.build_overlays(settings, owned)
        runtime = RuntimeDouble(settings, owned)
        runtime.overlays = overlays
        runtime.withhold_role_echo = withhold_role_echo
        checks = {name: driver.ServiceCheck() for name in driver.SERVICES}
        error = None
        try:
            driver.qualify_embedding(runtime, settings, owned, overlays, checks)
        except driver.OpenAIEmbeddingError as caught:
            error = caught
        evidence = owned.root / "configs" / owned.run.name / "embedding-probe.json"
        written = evidence.exists()
        return written, json.loads(evidence.read_bytes()) if written else {}, error
    finally:
        owned.remove()


def test_embedding_qualification_runs_the_role_probe_for_the_shipped_example(
    root: Path, settings: Any
) -> None:
    """The shipped knowledge example is server-owned (``input_kind_header_v1``): role probe."""
    _, document, error = qualify_embedding_with(root, settings, client_owned=False)
    assert error is None
    evidence = EmbeddingRoleProbeEvidence.model_validate(document)
    assert [role.header_value for role in evidence.roles] == ["query-v1", "document-v1"]
    assert evidence.backend_extension_policy == "input_kind_header_v1"


def test_embedding_qualification_runs_the_plain_probe_for_the_forbid_policy(
    root: Path, settings: Any
) -> None:
    _, document, error = qualify_embedding_with(root, settings, client_owned=True)
    assert error is None
    evidence = EmbeddingProbeEvidence.model_validate(document)
    assert evidence.probe_revision == "openai_embeddings_probe_v2"


def test_embedding_qualification_refuses_a_role_the_service_did_not_echo(
    root: Path, settings: Any
) -> None:
    written, _, error = qualify_embedding_with(
        root, settings, client_owned=False, withhold_role_echo=True
    )
    assert isinstance(error, driver.OpenAIEmbeddingError)
    assert error.code == "embedding_role_not_acknowledged"
    assert driver.probe_failure_reason(error) == "response_invalid"
    assert not written


ROLE_HEADER = EMBEDDING_INPUT_KIND_HEADER


def real_runtime_qualification(
    root: Path, settings: Any, monkeypatch: Any, echo: Any
) -> tuple[Any, Any, list[Any]]:
    """Run ``qualify_embedding`` through the REAL ``SystemRuntime.request`` and boundary.

    Only the wire transport is a ``httpx.MockTransport``; ``echo(sent_role)`` returns the
    role header value the labelled endpoint answers with (None = no header).
    """
    requests: list[Any] = []
    owned = driver.OwnedScratch.create(root)
    try:
        owned.tokens = dict.fromkeys(driver.SERVICES, "labelled-dummy-token")
        driver.generate_material(owned, settings.bind_host)
        overlays = driver.build_overlays(settings, owned)
        engine = overlays["embedding"].raw["embedding"]["engine"]

        def handler(request: httpx.Request) -> httpx.Response:
            requests.append(request)
            # The credential must arrive intact next to the role header.
            assert request.headers["authorization"] == f"Bearer {owned.tokens['embedding']}"
            if request.url.path == "/v1/service-info":
                held = list(overlays["embedding"].gpu_ids)
                return httpx.Response(
                    200,
                    json={
                        "gpu_lease": {
                            "mode": "host_lease",
                            "held_gpu_ids": held,
                            "timeouts_total": 0,
                        }
                    },
                )
            sent = request.headers.get(ROLE_HEADER)
            vector = [0.5] * engine["dimensions"]
            vector[0] = 0.25 if sent == "query-v1" else 0.75
            answer = echo(sent)
            return httpx.Response(
                200,
                json={
                    "object": "list",
                    "model": engine["model"],
                    "data": [{"index": 0, "object": "embedding", "embedding": vector}],
                    "usage": {"prompt_tokens": 3, "total_tokens": 3},
                },
                headers={} if answer is None else {ROLE_HEADER: answer},
            )

        monkeypatch.setattr(driver, "client_verify", lambda _: None)
        monkeypatch.setattr(
            driver, "_owned_https_transport", lambda *_, **__: httpx.MockTransport(handler)
        )
        runtime = driver.SystemRuntime(settings, owned)
        checks = {name: driver.ServiceCheck() for name in driver.SERVICES}
        error = None
        try:
            driver.qualify_embedding(runtime, settings, owned, overlays, checks)
        except driver.OpenAIEmbeddingError as caught:
            error = caught
        evidence = owned.root / "configs" / owned.run.name / "embedding-probe.json"
        document = json.loads(evidence.read_bytes()) if evidence.exists() else {}
        return document, error, requests
    finally:
        owned.remove()


def test_the_real_runtime_delivers_the_echoed_role_to_the_role_probe(
    root: Path, settings: Any, monkeypatch: Any
) -> None:
    """P1-1: the boundary forwarded only a fixed header set, so the echo never arrived."""
    document, error, requests = real_runtime_qualification(
        root, settings, monkeypatch, echo=lambda sent: sent
    )
    assert error is None
    evidence = EmbeddingRoleProbeEvidence.model_validate(document)
    assert [role.header_value for role in evidence.roles] == ["query-v1", "document-v1"]
    posts = [request for request in requests if request.method == "POST"]
    assert [request.headers[ROLE_HEADER] for request in posts] == ["query-v1", "document-v1"]


@pytest.mark.parametrize(
    "echo",
    [
        pytest.param(lambda sent: None, id="missing"),
        pytest.param(lambda sent: "query-v1", id="same-role-for-both"),
        pytest.param(lambda sent: "document-v1", id="wrong-role"),
        pytest.param(lambda sent: "QUERY-V1", id="malformed-case"),
    ],
)
def test_the_real_runtime_refuses_a_missing_or_wrong_role_echo(
    root: Path, settings: Any, monkeypatch: Any, echo: Any
) -> None:
    document, error, _ = real_runtime_qualification(root, settings, monkeypatch, echo=echo)
    assert not document
    assert isinstance(error, driver.OpenAIEmbeddingError)
    assert error.code in {"embedding_role_not_acknowledged", "embedding_request_failed"}


def real_runtime_request(
    root: Path, settings: Any, monkeypatch: Any, handler: Any, **kwargs: Any
) -> tuple[int, dict[str, str]]:
    owned = driver.OwnedScratch.create(root)
    try:
        owned.tokens = dict.fromkeys(driver.SERVICES, "labelled-dummy-token")
        monkeypatch.setattr(driver, "client_verify", lambda _: None)
        monkeypatch.setattr(
            driver, "_owned_https_transport", lambda *_, **__: httpx.MockTransport(handler)
        )
        received: dict[str, str] = {}
        status, _ = driver.SystemRuntime(settings, owned).request(
            "embedding", "POST", "/v1/embeddings", timeout=1.0, response_headers=received, **kwargs
        )
        return status, received
    finally:
        owned.remove()


def test_a_response_header_is_read_only_when_the_caller_declares_it(
    root: Path, settings: Any, monkeypatch: Any
) -> None:
    def handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={}, headers={ROLE_HEADER: "query-v1"})

    _, undeclared = real_runtime_request(root, settings, monkeypatch, handler)
    assert ROLE_HEADER.lower() not in undeclared
    _, declared = real_runtime_request(
        root, settings, monkeypatch, handler, read_response_headers=driver.ROLE_RESPONSE_HEADERS
    )
    assert declared[ROLE_HEADER.lower()] == "query-v1"


@pytest.mark.parametrize("value", ["query v1", "query-v1, query-v1", "Query-V1", "x" * 40, ""])
def test_a_declared_response_header_must_match_its_pattern(
    root: Path, settings: Any, monkeypatch: Any, value: str
) -> None:
    def handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={}, headers={ROLE_HEADER: value})

    with pytest.raises(driver.LauncherError) as caught:
        real_runtime_request(
            root,
            settings,
            monkeypatch,
            handler,
            read_response_headers=driver.ROLE_RESPONSE_HEADERS,
        )
    assert caught.value.code == "boundary_refused"


@pytest.mark.parametrize(
    "name",
    [
        "Authorization",
        "authorization",
        "AUTHORIZATION",
        "Content-Type",
        "content-type",
        "Accept-Encoding",
        "Host",
        "Connection",
        "Transfer-Encoding",
        "Proxy-Authorization",
        "X-Other",
    ],
)
def test_extra_request_headers_cannot_replace_auth_or_runtime_headers(
    root: Path, settings: Any, monkeypatch: Any, name: str
) -> None:
    seen: list[Any] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(200, json={})

    with pytest.raises(driver.LauncherError) as caught:
        real_runtime_request(
            root,
            settings,
            monkeypatch,
            handler,
            content_type="application/json",
            extra_headers={name: "query-v1"},
        )
    assert caught.value.code == "setup_refused"
    assert not seen


@pytest.mark.parametrize("value", ["query-v1\r\nX-Injected: 1", "bearer-secret", ""])
def test_the_role_request_header_value_is_validated(
    root: Path, settings: Any, monkeypatch: Any, value: str
) -> None:
    with pytest.raises(driver.LauncherError) as caught:
        real_runtime_request(
            root,
            settings,
            monkeypatch,
            lambda _request: httpx.Response(200, json={}),
            extra_headers={ROLE_HEADER: value},
        )
    assert caught.value.code == "setup_refused"


def test_only_the_role_response_header_may_be_declared(
    root: Path, settings: Any, monkeypatch: Any
) -> None:
    with pytest.raises(driver.LauncherError) as caught:
        real_runtime_request(
            root,
            settings,
            monkeypatch,
            lambda _request: httpx.Response(200, json={}),
            read_response_headers={"set-cookie": re.compile(r".*")},
        )
    assert caught.value.code == "setup_refused"


def test_the_boundary_refuses_a_declared_header_of_the_fixed_set_and_a_credential() -> None:
    from image_correction.images_edit_qualification import _boundary_transport

    inner = httpx.MockTransport(
        lambda _request: httpx.Response(200, json={}, headers={"x-probe": "labelled-dummy-token"})
    )
    for name in ("Content-Type", "content-length", "X-Request-Id", "content-encoding"):
        with pytest.raises(ValueError):
            _boundary_transport(
                httpx,
                inner,
                ("labelled-dummy-token",),
                error_bodies=True,
                max_body_bytes=1024,
                declared_headers={name: re.compile(r".*")},
            )
    transport = _boundary_transport(
        httpx,
        inner,
        ("labelled-dummy-token",),
        error_bodies=True,
        max_body_bytes=1024,
        declared_headers={"X-Probe": re.compile(r".*")},
    )
    with (
        httpx.Client(transport=transport, trust_env=False) as client,
        pytest.raises(httpx.TransportError),
    ):
        client.get("https://127.0.0.1/")


@pytest.mark.parametrize(
    "failure,expected",
    [
        ("http", "service_http_refused"),
        ("identity", "response_invalid"),
        ("version", "response_invalid"),
        ("deadline", "deadline_exceeded"),
    ],
)
def test_correction_job_producer_keeps_http_identity_and_deadline_reason(
    root: Path,
    settings: Any,
    monkeypatch: Any,
    failure: str,
    expected: str,
) -> None:
    selected = job_inputs(root, settings)
    owned = driver.OwnedScratch.create(root)
    try:
        driver.generate_material(owned, selected.bind_host)
        overlays = driver.build_overlays(selected, owned)
        envelope, source = driver.load_jobs(selected, owned)[0]
        runtime = RuntimeDouble(selected, owned)

        def request(service, method, path, **kwargs):
            if failure == "http":
                return 503, {}
            if method == "POST":
                return 202, runtime.receipt("original", "queued", 2)
            return 200, runtime.receipt(
                "changed" if failure == "identity" else "original",
                "awaiting_plan_review",
                1 if failure == "version" else 2,
            )

        monkeypatch.setattr(runtime, "request", request)
        diagnostics = driver.ProbeDiagnostics(runtime, selected, owned, overlays)
        with pytest.raises(driver.LauncherError):
            diagnostics.run(
                "correction",
                "job",
                driver.run_job,
                runtime,
                envelope,
                source,
                selected,
                threading.Barrier(1),
                time.monotonic() + (-1 if failure == "deadline" else HANG_GUARD_SECONDS),
                threading.Event(),
            )
        assert diagnostics.snapshot()[0].reason == expected
    finally:
        owned.remove()


@pytest.mark.parametrize("service", driver.GPU_SERVICES)
def test_b3_service_lease_must_be_strictly_below_own_deadline(
    root: Path,
    service: str,
) -> None:
    from image_correction.config import RuntimeSettings

    selected = driver.LauncherSettings.model_validate_json(
        (root / "scripts/b3-launcher.example.json").read_bytes()
    )
    owned = driver.OwnedScratch.create(root)
    try:
        driver.generate_material(owned, selected.bind_host)
        overlays = driver.build_overlays(selected, owned)
        raw = overlays[service].raw
        if service == "vlm":
            raw["vision"]["startup_timeout_seconds"] = 500.0
            raw["vision"]["gpu_lease"]["lease_timeout_seconds"] = 500.0
        elif service == "sam3":
            raw["segmentation"]["request_deadline_seconds"] = 320.0
            raw["segmentation"]["gpu_lease"]["lease_timeout_seconds"] = 500.0
        elif service == "editor":
            raw["editor"]["local"]["request_deadline_seconds"] = 240.0
            raw["editor"]["local_services"]["sdxl"]["request_deadline_seconds"] = 240.0
            raw["editor"]["local"]["gpu_lease"]["lease_timeout_seconds"] = 420.0
            raw["editor"]["local_services"]["sdxl"]["gpu_lease"]["lease_timeout_seconds"] = 420.0
        else:
            raw["embedding"]["engine"]["request_timeout_seconds"] = 500.0
            raw["embedding"]["engine"]["gpu_lease"]["lease_timeout_seconds"] = 500.0
        with pytest.raises(ValidationError, match="lease timeout must be shorter"):
            RuntimeSettings.model_validate(raw)
    finally:
        owned.remove()


@pytest.mark.parametrize(
    "changed",
    [
        {"vlm": 20.0},
        {"vlm": 20.0, "sam3": 20.0, "editor": 20.0, "embedding": 20.0, "unknown": 20.0},
        {"vlm": 0.0, "sam3": 20.0, "editor": 20.0, "embedding": 20.0},
        {"vlm": float("nan"), "sam3": 20.0, "editor": 20.0, "embedding": 20.0},
        {"vlm": True, "sam3": 20.0, "editor": 20.0, "embedding": 20.0},
        {"vlm": 31.0, "sam3": 20.0, "editor": 20.0, "embedding": 20.0},
    ],
)
def test_service_wait_map_requires_exact_bounded_values(settings: Any, changed: Any) -> None:
    with pytest.raises(ValidationError):
        driver.LauncherSettings.model_validate(
            settings.model_dump() | {"service_lease_timeout_seconds": changed}
        )


def test_every_service_wait_map_value_reaches_overlay(root: Path, settings: Any) -> None:
    selected = driver.LauncherSettings.model_validate(
        settings.model_dump()
        | {
            "lease_timeout_seconds": 0.03,
            "service_lease_timeout_seconds": dict.fromkeys(driver.GPU_SERVICES, 0.02),
        }
    )
    owned = driver.OwnedScratch.create(root)
    try:
        driver.generate_material(owned, selected.bind_host)
        overlays = driver.build_overlays(selected, owned)
        sections = {
            "vlm": overlays["vlm"].raw["vision"],
            "sam3": overlays["sam3"].raw["segmentation"],
            "editor": overlays["editor"].raw["editor"]["local"],
        }
        # Every GPU service declares ``resources`` + ``gpu_lease`` (R-255; SAM 3, VLM, editor: B3).
        assert all(
            section["gpu_lease"]["lease_timeout_seconds"] == 0.02 for section in sections.values()
        )
        embedding = overlays["embedding"].raw["embedding"]["engine"]
        assert embedding["gpu_lease"]["lease_timeout_seconds"] == 0.02
    finally:
        owned.remove()


def test_b3_service_deadline_overrides_preserve_coupled_budgets(root: Path) -> None:
    from image_correction.config import RuntimeSettings

    selected = driver.LauncherSettings.model_validate_json(
        (root / "scripts/b3-launcher.example.json").read_bytes()
    )
    owned = driver.OwnedScratch.create(root)
    try:
        driver.generate_material(owned, selected.bind_host)
        overlays = driver.build_overlays(selected, owned)
        vlm = overlays["vlm"].raw
        vlm["vision"]["startup_timeout_seconds"] = 540.0
        vlm["vision"]["service"]["request_timeout_seconds"] = 660.0
        vision = RuntimeSettings.model_validate(vlm).require_vision()
        assert vision.startup_timeout_seconds == 540.0
        assert vision.service is not None and vision.service.request_timeout_seconds == 660.0
        vlm["vision"]["service"]["request_timeout_seconds"] = 659.0
        with pytest.raises(ValidationError, match="gateway deadline must cover"):
            RuntimeSettings.model_validate(vlm)
        sam = overlays["sam3"].raw
        sam["segmentation"]["request_deadline_seconds"] = 380.0
        segmentation = RuntimeSettings.model_validate(sam).segmentation
        assert segmentation is not None and segmentation.end_to_end_deadline_seconds == 560.0
        embedding = overlays["embedding"].raw
        embedding["embedding"]["engine"]["request_timeout_seconds"] = 620.0
        embedding["embedding"]["api"]["request_timeout_seconds"] = 625.0
        embedding["scaling"]["drain_deadline_seconds"] = 625
        service = RuntimeSettings.model_validate(embedding).embedding
        assert service is not None
        assert service.engine.request_timeout_seconds == 620.0
        assert service.api.request_timeout_seconds == 625.0
        embedding["embedding"]["api"]["request_timeout_seconds"] = 619.0
        with pytest.raises(ValidationError, match="HTTP deadline cannot undercut"):
            RuntimeSettings.model_validate(embedding)
    finally:
        owned.remove()


# --- DIAG-1226: the concept stage warning survives the owned log, and nothing else does ----

_WARNING = (
    b"concept_stage_failed stage=embedder failure=embedder_failed "
    b"exception=KnowledgeApiError code=embedding_timeout"
)


@pytest.mark.parametrize(
    ("line", "kept"),
    [
        (_WARNING, "exception=KnowledgeApiError code=embedding_timeout"),
        (_WARNING + b"\r", "exception=KnowledgeApiError code=embedding_timeout"),
        (_WARNING.replace(b"embedding_timeout", b"None"), "exception=KnowledgeApiError code=none"),
        # A well-framed value outside the closed sets is named only as ``unlisted``.
        (
            _WARNING.replace(b"KnowledgeApiError", b"SecretToken").replace(
                b"embedding_timeout", b"sk_live_abc123"
            ),
            "exception=unlisted code=unlisted",
        ),
        # A digit after the first character is part of a class name like any other.
        (
            _WARNING.replace(b"KnowledgeApiError", b"Http2Error"),
            "exception=unlisted code=embedding_timeout",
        ),
    ],
)
def test_the_concept_stage_warning_is_rewritten_from_allowlisted_tokens(
    line: bytes, kept: str
) -> None:
    from image_correction.owned_service_diagnostics import stage_warning_record

    assert stage_warning_record(line) == f"stage=embedder failure=embedder_failed {kept}"


@pytest.mark.parametrize(
    "line",
    [
        _WARNING + b" query=private words",
        _WARNING + b" ",
        _WARNING + b"\r\r",
        b" " + _WARNING,
        b"WARNING:root:" + _WARNING,
        _WARNING.replace(b" code=", b"  code="),
        _WARNING.replace(b"embedding_timeout", b"C:/private/key"),
        _WARNING.replace(b"KnowledgeApiError", b"Knowledge Api Error"),
        _WARNING.replace(b"KnowledgeApiError", "KnowlédgeApiError".encode()),
        _WARNING.replace(b"KnowledgeApiError", b"A" * 300),
        _WARNING.replace(b"KnowledgeApiError", b"2HttpError"),
        _WARNING.replace(b"stage=embedder", b"stage=reranker"),
        _WARNING.replace(b"failure=embedder_failed", b"failure=reranker_failed"),
        _WARNING.replace(b"stage=embedder", b"stage=catalogue"),
        _WARNING[:-1] + b"\x00",
        b"concept_stage_failed",
    ],
)
def test_a_near_miss_or_a_line_with_text_is_discarded(line: bytes) -> None:
    from image_correction.owned_service_diagnostics import stage_warning_record

    assert stage_warning_record(line) is None


@hypothesis_settings(max_examples=300, derandomize=True)
@given(
    line=st.one_of(
        st.binary(max_size=400),
        st.builds(
            lambda prefix, stage, failure, exception, code, suffix: (
                prefix
                + f"concept_stage_failed stage={stage} failure={failure} "
                f"exception={exception} code={code}".encode()
                + suffix
            ),
            st.sampled_from([b"", b"x", b" "]),
            st.one_of(st.sampled_from(["embedder", "catalogue"]), st.text(max_size=12)),
            st.one_of(
                st.sampled_from(["embedder_failed", "embedder_batch_failed"]), st.text(max_size=12)
            ),
            st.one_of(st.sampled_from(["ValueError", "KnowledgeApiError"]), st.text(max_size=40)),
            st.one_of(
                st.sampled_from(["None", "embedding_timeout"]),
                st.from_regex(r"[a-z_0-9]{1,70}", fullmatch=True),
                st.text(max_size=40),
            ),
            st.sampled_from([b"", b"\r", b"x", b" extra"]),
        ),
    )
)
def test_nothing_outside_the_allowlist_leaves_the_warning_parser(line: bytes) -> None:
    from image_correction import owned_service_diagnostics as diagnostics

    record = diagnostics.stage_warning_record(line)
    if record is None:
        return
    assert diagnostics._WARNING_FRAME.fullmatch(line) and len(line) <= 256
    fields = dict(item.split("=") for item in record.split(" "))
    assert list(fields) == ["stage", "failure", "exception", "code"]
    assert (fields["stage"], fields["failure"]) in diagnostics._WARNING_PAIRS
    assert fields["exception"] in diagnostics._WARNING_EXCEPTIONS | {"unlisted"}
    assert fields["code"] in diagnostics._WARNING_CODES | {"none", "unlisted"}


@hypothesis_settings(max_examples=200, derandomize=True)
@given(name=st.from_regex(r"[A-Za-z_][A-Za-z0-9_]{0,40}", fullmatch=True))
def test_every_class_name_keeps_the_warning_as_listed_or_unlisted(name: str) -> None:
    from image_correction import owned_service_diagnostics as diagnostics

    record = diagnostics.stage_warning_record(
        _WARNING.replace(b"KnowledgeApiError", name.encode("ascii"))
    )

    kept = name if name in diagnostics._WARNING_EXCEPTIONS else "unlisted"
    assert record == (
        f"stage=embedder failure=embedder_failed exception={kept} code=embedding_timeout"
    )


@hypothesis_settings(max_examples=100, derandomize=True)
@given(
    lines=st.lists(
        st.sampled_from([_WARNING, _WARNING + b"\r", b"noise", b"", b"y" * 600, _WARNING + b"z"]),
        max_size=6,
    ),
    cuts=st.lists(st.integers(min_value=0, max_value=4000), max_size=8),
)
def test_pipe_chunk_boundaries_do_not_change_what_is_kept(
    lines: list[bytes], cuts: list[int]
) -> None:
    from image_correction import owned_service_diagnostics as diagnostics

    data = b"".join(line + b"\n" for line in lines)
    edges = [0, *sorted(min(cut, len(data)) for cut in cuts), len(data)]
    scanner = diagnostics._StageWarningScanner()
    found = [record for start, end in pairwise(edges) for record in scanner.feed(data[start:end])]

    assert found == [
        record for line in lines if (record := diagnostics.stage_warning_record(line)) is not None
    ]
    assert len(scanner._line) <= 256


def test_every_fixed_embedding_code_of_the_raising_modules_is_allowlisted() -> None:
    from image_correction import knowledge_production as production
    from image_correction import owned_service_diagnostics as diagnostics
    from image_correction.service_signal_front import TRANSIENT_503_CODES

    source = Path(diagnostics.__file__).parent
    written = {
        code
        for name in ("openai_embeddings.py", "managed_embeddings.py", "knowledge_production.py")
        for code in re.findall(
            r'"((?:managed_)?embedding_[a-z_]+)"', (source / name).read_text(encoding="utf-8")
        )
    }
    written |= TRANSIENT_503_CODES | production._EMBEDDING_TIMEOUT_CODES

    assert written - diagnostics._WARNING_CODES == set()


def _owned_log_of(tmp_path: Path, body: str) -> list[str]:
    """Run ``body`` in a real child under the owned capture and return its log lines."""

    source = Path(driver.__file__).resolve().parents[1]
    program = (
        "import logging, logging.config, pathlib, sys\n"
        "import uvicorn.config\n"
        "import image_correction.knowledge_server\n"
        "import image_correction.owned_service_diagnostics as diagnostics\n"
        "assert pathlib.Path(diagnostics.__file__).resolve().parents[1] == "
        "pathlib.Path(sys.argv[2]).resolve()\n"
        "logging.config.dictConfig(uvicorn.config.LOGGING_CONFIG)\n"
        "with pathlib.Path(sys.argv[1]).open('xb') as log, diagnostics._capture(log) as event:\n"
        + "".join(f"    {line}\n" for line in body.splitlines())
    )
    log_path = tmp_path / "owned.events"
    result = subprocess.run(
        [sys.executable, "-B", "-c", program, str(log_path), str(source)],
        env={**os.environ, "PYTHONPATH": str(source)},
        capture_output=True,
        timeout=HANG_GUARD_SECONDS,
    )
    assert (result.returncode, result.stdout, result.stderr) == (0, b"", b"")
    return log_path.read_text(encoding="ascii").splitlines()


def test_the_real_warning_reaches_the_owned_log_and_the_other_output_does_not(
    tmp_path: Path,
) -> None:
    lines = _owned_log_of(
        tmp_path,
        "from image_correction.concept_pool_stack import log_stage_failure\n"
        "from image_correction.knowledge_api import KnowledgeApiError\n"
        "print('private prompt words', flush=True)\n"
        "error = KnowledgeApiError(504, 'embedding_timeout', 'private message')\n"
        "log_stage_failure('embedder', 'embedder_failed', error)\n"
        "logging.getLogger('image_correction.other').warning('private query words')",
    )

    (warning,) = [line for line in lines if line.startswith("concept_stage_warning ")]
    assert re.fullmatch(
        r"concept_stage_warning at=\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d\.\d{6}Z stage=embedder "
        r"failure=embedder_failed exception=KnowledgeApiError code=embedding_timeout",
        warning,
    )
    assert [line for line in lines if line != warning] == ["child_output_redacted"]


def test_record_floods_are_bounded_and_keep_the_startup_events_readable(tmp_path: Path) -> None:
    from image_correction import owned_service_diagnostics as diagnostics

    path = tmp_path / "owned.events"
    lines = _owned_log_of(
        tmp_path,
        "from image_correction.concept_pool_stack import log_stage_failure\n"
        "from image_correction.owned_service_events import emit_timeline\n"
        "event('startup_phase_bind')\n"
        "for index in range(300):\n"
        "    emit_timeline('exited', generation=index, exit_code=2**32 - 1)\n"
        "for index in range(50):\n"
        "    log_stage_failure('embedder', 'embedder_failed', ValueError())\n"
        "event('owned_child_setup_refused')",
    )

    timeline = [line for line in lines if line.startswith("editor_timeline ")]
    warnings = [line for line in lines if line.startswith("concept_stage_warning ")]
    assert (len(timeline), len(warnings)) == (257, 33)
    assert timeline[-1].endswith(" limit_reached") and warnings[-1].endswith(" limit_reached")
    assert path.stat().st_size <= diagnostics._LOG_BYTES
    assert diagnostics.failure_events(path) == ("owned_child_setup_refused", "startup_phase_bind")


def test_a_record_between_a_phase_and_its_refusal_keeps_the_pair(tmp_path: Path) -> None:
    from image_correction.owned_service_diagnostics import startup_refusal

    path = tmp_path / "owned.events"
    path.write_bytes(
        b"startup_phase_bind\neditor_timeline at=x event=ready\n"
        b"concept_stage_warning at=x limit_reached\nowned_child_setup_refused\n"
    )

    assert startup_refusal(path) == ("owned_child_setup_refused", "bind")


def test_the_timeline_takes_only_known_events_and_integer_fields() -> None:
    from image_correction.owned_service_events import emit_timeline, record_sink

    records: list[tuple[str, str]] = []
    emit_timeline("ready")  # outside an owned log nothing happens
    with record_sink(lambda kind, body: records.append((kind, body))):
        emit_timeline("exited", generation=2, exit_code=None, slot=True, cold=2**40)
        with pytest.raises(ValueError, match="unknown timeline record"):
            emit_timeline("private words")
        with pytest.raises(ValueError, match="unknown timeline record"):
            emit_timeline("ready", path=1)

    ((kind, body),) = records
    assert kind == "editor_timeline"
    assert re.fullmatch(r"event=exited monotonic_ms=\d+ generation=2", body)
