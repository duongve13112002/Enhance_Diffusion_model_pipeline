"""R3-OCR-READERS O4: live GPU measurement of the OCR readers (R-261 T7, R-262, R-254, R-255).

Tooling for the one GPU round of the OCR readers (decisions 363(2), 364, 366, 371). Commands:

``front``
    Starts the real ``ocr-v1`` front (``python -m image_correction.ocr_server``) on one OCR
    service profile (Surya, PaddleOCR-VL, or the VLM reader whose Qwen llama-server this script
    starts through ``QwenServerSupervisor``), sends every ground-truth image over HTTP, writes
    A0-format reader rows, samples board VRAM and process-tree RSS, stops everything it started,
    checks the board is back at its baseline and scores the rows with the A0 scorer unchanged.
``probe``
    Runs ``ocr_reader_probe.py`` in the reader venv under the host GPU lease: the Windows
    memory-fraction cap, batched Paddle ``generate``, ``use_cache`` on/off text equality and the
    processor grid the Spotting coordinates are relative to.
``compare-boxes``
    Offline (no model): box accuracy against the v3 positions and cross-reader box agreement.
    Only the 11 ``repeated_pattern`` lines of one image carry v3 positions, so the rest is
    cross-reader agreement and is labelled as such.

Every GPU command waits for the host GPU lease (never stops the holder; ``--lease-wait-seconds``),
then runs the shared preflight (``gpu_preflight.enforce_preflight``) before any model load or
server start. Exit codes: 0 done; 1 finished with failed items; 2 refused (a JSON line on stderr
names the reason); 3 unexpected error. Nothing here reads ``.secrets/``, calls a paid API or
downloads anything; all paths stay under the project root.
"""

from __future__ import annotations

import argparse
import base64
import contextlib
import hashlib
import importlib
import importlib.util
import json
import math
import os
import signal
import socket
import statistics
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Final

import image_correction
from image_correction.config import ConfigurationError, load_runtime_settings
from image_correction.gpu_lease import GpuLeaseError, GpuLeaseManager, GpuLeasePolicy
from image_correction.gpu_preflight import (
    EXIT_REFUSED,
    RunBinding,
    add_preflight_argument,
    enforce_preflight,
    runtime_gpu_ids,
)
from image_correction.gpu_preflight_profile import (
    ArtifactGroup,
    PreflightProfileError,
    load_preflight_profile,
)
from image_correction.ocr_artifacts import verify_reader_weights
from image_correction.ocr_environment import child_environment, venv_python
from image_correction.ocr_identity import reader_identity
from image_correction.ocr_settings import load_ocr_service_settings, require_ocr_service_settings
from image_correction.ocr_supervisor import worker_specs
from image_correction.paths import ProjectPathError, ProjectPaths
from image_correction.process_origin import child_origin_environment

EXIT_FAILED_ITEMS: Final = 1
EXIT_UNEXPECTED: Final = 3

# Protocol-bound: the shared preflight's run kind of this entry point.
RUN_KIND: Final = "r3_ocr_readers_live"
# Protocol-bound: lease label of this script's own lease waits (a service label, not a choice).
LEASE_LABEL: Final = "r3-ocr-live"
# Protocol-bound: media types Pillow reports for the formats the front admits.
MEDIA_TYPES: Final = {"JPEG": "image/jpeg", "PNG": "image/png", "WEBP": "image/webp"}
# Protocol-bound: the front's HTTP routes and wire schema.
HEALTH_PATH: Final = "/health"
READY_PATH: Final = "/ready"
INFO_PATH: Final = "/v1/service-info"
OCR_PATH: Final = "/v1/ocr"
OCR_SCHEMA: Final = "ocr-v1"
# Protocol-bound: nvidia-smi query grammar. Timing is an explicit run setting.
SMI_QUERY: Final = ("nvidia-smi", "--query-gpu=index,memory.used", "--format=csv,noheader,nounits")
# Safety-bound: the generated PNGs of a probe are bounded by the front's own image limits; this
# only bounds how many bytes of a front/probe log are echoed into a refusal line.
LOG_TAIL_BYTES: Final = 2000


class RoundRefused(Exception):  # noqa: N818 - a refusal with a stable reason code, not an error
    def __init__(self, reason: str, detail: str) -> None:
        super().__init__(f"{reason}: {detail}")
        self.reason = reason
        self.detail = detail


def refusal_line(reason: str, detail: str) -> str:
    return json.dumps({"status": "refused", "reason": reason, "detail": detail}, ensure_ascii=False)


# --- pure helpers (unit-tested) ---------------------------------------------------------------


def box_iou(a: Sequence[float], b: Sequence[float]) -> float:
    """Intersection over union of two ``(x1, y1, x2, y2)`` boxes; 0.0 for a degenerate union."""

    width = min(a[2], b[2]) - max(a[0], b[0])
    height = min(a[3], b[3]) - max(a[1], b[1])
    if width <= 0 or height <= 0:
        return 0.0
    inter = width * height
    union = (a[2] - a[0]) * (a[3] - a[1]) + (b[2] - b[0]) * (b[3] - b[1]) - inter
    return inter / union if union > 0 else 0.0


def centre_distance(a: Sequence[float], b: Sequence[float]) -> float:
    """Distance of the box centres in a fraction frame, relative to the frame diagonal."""

    ax, ay = (a[0] + a[2]) / 2, (a[1] + a[3]) / 2
    bx, by = (b[0] + b[2]) / 2, (b[1] + b[3]) / 2
    return math.hypot(ax - bx, ay - by) / math.hypot(1.0, 1.0)


def to_fraction(box: Sequence[float], size: tuple[int, int]) -> tuple[float, float, float, float]:
    width, height = size
    return (box[0] / width, box[1] / height, box[2] / width, box[3] / height)


def distribution(values: Sequence[float]) -> dict[str, float | int | None]:
    if not values:
        return {"count": 0, "min": None, "median": None, "mean": None, "max": None}
    return {
        "count": len(values),
        "min": round(min(values), 4),
        "median": round(statistics.median(values), 4),
        "mean": round(statistics.fmean(values), 4),
        "max": round(max(values), 4),
    }


def image_row(
    image_id: str, response: Mapping[str, Any] | None, seconds: float, error: str | None
) -> dict[str, Any]:
    """One A0-format reader row (``text`` is what ``score_ocr.py`` reads) plus the front's lines."""

    result = None if response is None else response["results"][0]
    return {
        "kind": "image",
        "image_id": image_id,
        "text": "" if result is None else result["plain_text"],
        "lines": [] if result is None else result["lines"],
        "image_size": None if result is None else result["image_size"],
        "reader_input_size": None if result is None else result["reader_input_size"],
        "coordinate_frame": None if result is None else result["coordinate_frame"],
        "complete": None if result is None else result["complete"],
        "truncated": None if result is None else result["truncated"],
        "malformed_rows": None if result is None else result["malformed_rows"],
        "seconds": round(seconds, 3),
        "error": error,
    }


def read_rows(path: Path) -> tuple[dict[str, Any], dict[str, dict[str, Any]]]:
    header: dict[str, Any] = {}
    rows: dict[str, dict[str, Any]] = {}
    for raw in path.read_text(encoding="utf-8").splitlines():
        row = json.loads(raw)
        if row.get("kind") == "header":
            header = row
        elif row.get("kind") == "image":
            rows[row["image_id"]] = row
    return header, rows


def line_fraction_box(line: Mapping[str, Any], size: Mapping[str, int]) -> tuple[float, ...] | None:
    box = line.get("box")
    if box is None:
        return None
    return to_fraction(box, (size["width"], size["height"]))


@dataclass(frozen=True, slots=True)
class TextTools:
    """The A0 scorer's text rules, loaded from its ``common.py`` so boxes use the same matching."""

    normalize: Callable[[str], str]
    similarity: Callable[[str, str], float]


def load_text_tools(common_path: Path) -> TextTools:
    spec = importlib.util.spec_from_file_location("r3_a0_common", common_path)
    if spec is None or spec.loader is None:
        raise RoundRefused("scorer_unreadable", str(common_path))
    module = importlib.util.module_from_spec(spec)
    sys.modules["r3_a0_common"] = module
    spec.loader.exec_module(module)
    return TextTools(module.normalize_lenient, module.similarity)


def position_accuracy(
    lines: Sequence[Mapping[str, Any]],
    size: Mapping[str, int],
    positions: Sequence[Mapping[str, Any]],
    tools: TextTools,
    *,
    text_floor: float,
) -> dict[str, Any]:
    """Per v3 position: the best IoU of any reader box, and of a reader box of similar text."""

    boxes = [(line, line_fraction_box(line, size)) for line in lines]
    rows: list[dict[str, Any]] = []
    for position in positions:
        target = tuple(position["position"])
        wanted = tools.normalize(position["text"])
        best_any = 0.0
        best_text = 0.0
        for line, fraction in boxes:
            if fraction is None:
                continue
            overlap = box_iou(fraction, target)
            best_any = max(best_any, overlap)
            if tools.similarity(tools.normalize(line["plain_text"]), wanted) >= text_floor:
                best_text = max(best_text, overlap)
        rows.append(
            {
                "text": position["text"],
                "position": list(target),
                "best_iou_any_line": round(best_any, 4),
                "best_iou_similar_text": round(best_text, 4),
            }
        )
    return {
        "positions": len(rows),
        "boxed_lines": sum(1 for _line, fraction in boxes if fraction is not None),
        "rows": rows,
    }


def cross_reader_agreement(
    first: Sequence[Mapping[str, Any]],
    first_size: Mapping[str, int],
    second: Sequence[Mapping[str, Any]],
    second_size: Mapping[str, int],
    tools: TextTools,
    *,
    text_floor: float,
) -> list[dict[str, Any]]:
    """For each boxed line of ``first`` the best-similar boxed line of ``second`` and their IoU."""

    pairs: list[dict[str, Any]] = []
    others = [
        (tools.normalize(line["plain_text"]), line_fraction_box(line, second_size))
        for line in second
    ]
    for line in first:
        mine = line_fraction_box(line, first_size)
        wanted = tools.normalize(line["plain_text"])
        if mine is None or not wanted:
            continue
        scored = [
            (tools.similarity(wanted, text), box)
            for text, box in others
            if box is not None and text
        ]
        if not scored:
            continue
        similarity, theirs = max(scored, key=lambda item: item[0])
        if similarity < text_floor or theirs is None:
            continue
        pairs.append(
            {
                "text": line["plain_text"],
                "similarity": round(similarity, 4),
                "iou": round(box_iou(mine, theirs), 4),
                "centre_distance": round(centre_distance(mine, theirs), 4),
            }
        )
    return pairs


def summarize_agreement(pairs: Sequence[Mapping[str, Any]], *, iou_floor: float) -> dict[str, Any]:
    ious = [float(pair["iou"]) for pair in pairs]
    return {
        "pairs": len(pairs),
        "iou": distribution(ious),
        "iou_at_least_floor": sum(1 for value in ious if value >= iou_floor),
        "iou_floor": iou_floor,
        "centre_distance": distribution([float(pair["centre_distance"]) for pair in pairs]),
    }


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def data_uri(path: Path) -> str:
    from PIL import Image

    with Image.open(path) as opened:
        media = MEDIA_TYPES.get(str(opened.format))
    if media is None:
        raise RoundRefused("image_type_unsupported", path.name)
    return f"data:{media};base64,{base64.b64encode(path.read_bytes()).decode('ascii')}"


# --- measurement plumbing ---------------------------------------------------------------------


def smi_memory(timeout: float) -> dict[int, int] | None:
    """Used board memory per GPU in MiB, or ``None`` when ``nvidia-smi`` fails."""

    if not math.isfinite(timeout) or timeout <= 0:
        raise ValueError("smi timeout must be finite and positive")
    try:
        done = subprocess.run(
            SMI_QUERY,
            capture_output=True,
            text=True,
            timeout=timeout,
            check=True,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),  # decision 756; 0 off Windows
        )
    except (OSError, subprocess.SubprocessError):
        return None
    used: dict[int, int] = {}
    for line in done.stdout.splitlines():
        parts = [part.strip() for part in line.split(",")]
        if len(parts) == 2 and parts[0].isdigit() and parts[1].isdigit():
            used[int(parts[0])] = int(parts[1])
    return used


class Sampler:
    """Peak board VRAM and peak process-tree RSS of one watched process, sampled on a thread."""

    def __init__(
        self, interval: float, watched: Callable[[], int | None], *, smi_timeout: float
    ) -> None:
        if not math.isfinite(interval) or interval <= 0:
            raise ValueError("sample interval must be finite and positive")
        if not math.isfinite(smi_timeout) or smi_timeout <= 0:
            raise ValueError("smi timeout must be finite and positive")
        self._interval = interval
        self._smi_timeout = smi_timeout
        self._watched = watched
        self._stop = threading.Event()
        self._thread = threading.Thread(target=self._loop, name="ocr-sampler", daemon=True)
        self.peak_vram_mib: dict[int, int] = {}
        self.peak_rss_mib = 0.0
        self.samples = 0

    def __enter__(self) -> Sampler:
        self._thread.start()
        return self

    def __exit__(self, *_: object) -> None:
        self._stop.set()
        self._thread.join()

    def _loop(self) -> None:
        psutil = load_psutil()

        while not self._stop.is_set():
            used = smi_memory(self._smi_timeout)
            for index, value in (used or {}).items():
                self.peak_vram_mib[index] = max(self.peak_vram_mib.get(index, 0), value)
            pid = self._watched()
            if pid is not None:
                try:
                    root = psutil.Process(pid)
                    total = sum(
                        member.memory_info().rss
                        for member in (root, *root.children(recursive=True))
                    )
                    self.peak_rss_mib = max(self.peak_rss_mib, total / (1024 * 1024))
                except psutil.Error:
                    pass
            self.samples += 1
            self._stop.wait(self._interval)

    def summary(self) -> dict[str, Any]:
        return {
            "samples": self.samples,
            "peak_vram_mib": dict(self.peak_vram_mib),
            "peak_rss_mib": round(self.peak_rss_mib, 1),
        }


def port_open(host: str, port: int, timeout: float) -> bool:
    if not math.isfinite(timeout) or timeout <= 0:
        raise ValueError("port timeout must be finite and positive")
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as probe:
        probe.settimeout(timeout)
        return probe.connect_ex((host, port)) == 0


def http_json(
    method: str, url: str, body: Mapping[str, Any] | None, timeout: float
) -> tuple[int, Any]:
    data = None if body is None else json.dumps(body).encode("utf-8")
    headers = {"Content-Type": "application/json"} if data is not None else {}
    request = urllib.request.Request(url, data=data, method=method, headers=headers)
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            return response.status, json.loads(response.read())
    except urllib.error.HTTPError as error:
        payload = error.read()
        try:
            return error.code, json.loads(payload)
        except ValueError:
            return error.code, {"raw": payload[:200].decode("utf-8", "replace")}


def wait_for_lease(directory: Path, gpu_ids: Sequence[int], wait_seconds: float) -> dict[str, Any]:
    """Wait (never stop the holder) until the GPUs are leasable, then release at once."""

    directory.mkdir(parents=True, exist_ok=True)
    manager = GpuLeaseManager(
        GpuLeasePolicy("host_lease", directory, wait_seconds, label=LEASE_LABEL)
    )
    started = time.monotonic()
    with manager.acquire(tuple(gpu_ids)):
        pass
    return {"waited_seconds": round(time.monotonic() - started, 3), "gpu_ids": list(gpu_ids)}


def ctrl_break_flags() -> int:
    """Creation flags of every child that `stop_process` signals.

    No CREATE_NO_WINDOW (decision 756 exception): `stop_process` sends CTRL_BREAK_EVENT, which only
    reaches a process group on the caller's console. A hidden console of its own, or a child that is
    not a group leader, turns every stop into taskkill and records `graceful: False`.
    """

    return subprocess.CREATE_NEW_PROCESS_GROUP if sys.platform == "win32" else 0


def start_front(
    plan: FrontPlan, log: Any, environment: Mapping[str, str]
) -> subprocess.Popen[bytes]:
    return subprocess.Popen(
        [
            sys.executable,
            "-B",
            "-m",
            "image_correction.ocr_server",
            "--config",
            plan.config_rel,
            "--project-root",
            str(plan.root),
        ],
        cwd=plan.scratch,
        env=dict(environment),
        stdin=subprocess.DEVNULL,
        stdout=log,
        stderr=subprocess.STDOUT,
        creationflags=ctrl_break_flags(),
    )


def stop_process(process: subprocess.Popen[bytes], timeout: float) -> dict[str, Any]:
    """Graceful stop of a process this script started; force only that process tree."""

    evidence: dict[str, Any] = {"pid": process.pid, "graceful": None, "returncode": None}
    if process.poll() is None:
        try:
            if sys.platform == "win32":
                process.send_signal(signal.CTRL_BREAK_EVENT)
            else:
                process.terminate()
            process.wait(timeout=timeout)
            evidence["graceful"] = True
        except subprocess.TimeoutExpired:
            evidence["graceful"] = False
            if os.name == "nt":
                subprocess.run(
                    ["taskkill", "/PID", str(process.pid), "/T", "/F"],
                    capture_output=True,
                    check=False,
                    creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),  # decision 756
                )
            else:
                process.kill()
            with contextlib.suppress(subprocess.TimeoutExpired):
                process.wait(timeout=timeout)
    else:
        evidence["graceful"] = True
    evidence["returncode"] = process.returncode
    return evidence


def run_environment(root: Path) -> dict[str, str]:
    """Environment of every process this script starts: scratch, caches and sources in-project."""

    environment = dict(os.environ)
    temp = str(root / ".tmp")
    environment.update(
        {
            "TEMP": temp,
            "TMP": temp,
            "PIP_CACHE_DIR": str(root / ".cache" / "pip"),
            "HF_HUB_OFFLINE": "1",
            "PYTHONNOUSERSITE": "1",
            "PYTHONDONTWRITEBYTECODE": "1",
        }
    )
    # Pins PYTHONPATH and the parent package root so the front refuses another checkout.
    environment.update(child_origin_environment())
    return environment


# --- planning and the gate --------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class FrontPlan:
    root: Path
    config_rel: str
    qwen_rel: str | None
    reader: str
    model: str
    host: str
    port: int
    output_rel: str
    output: Path
    scratch: Path
    profiles: tuple[str, ...]
    groups: tuple[ArtifactGroup, ...]
    image_ids: tuple[str, ...]
    # Port of the VLM endpoint the vlm reader calls (None for a local reader).
    dependency_port: int | None


def _inside(paths: ProjectPaths, value: str | Path, directories: set[str]) -> Path:
    try:
        return paths.resolve(value, approved_directories=directories)
    except ProjectPathError as error:
        raise RoundRefused("path_outside_project", f"{value}: {error}") from None


def _relative(root: Path, path: Path) -> str:
    return path.relative_to(root).as_posix()


def plan_front(args: argparse.Namespace) -> FrontPlan:
    root = Path(args.project_root).resolve(strict=True)
    paths = ProjectPaths(root)
    config = _inside(paths, args.config, {"configs"})
    output = _inside(paths, args.output_dir, {"runs"})
    try:
        ocr = require_ocr_service_settings(load_ocr_service_settings(_relative(root, config), root))
    except ConfigurationError as error:
        raise RoundRefused("not_an_ocr_profile", f"{args.config}: {error}") from None
    if (ocr.reader == "vlm") != (args.qwen_config is not None):
        raise RoundRefused(
            "qwen_config_mismatch",
            "--qwen-config is required for the vlm reader and refused for a local reader",
        )
    profiles = [_relative(root, config)]
    groups: list[ArtifactGroup] = ["ocr_reader"]
    qwen_rel = None
    if args.qwen_config is not None:
        qwen_rel = _relative(root, _inside(paths, args.qwen_config, {"configs"}))
        profiles.append(qwen_rel)
        groups.append("vlm_qwen_gguf")
    return FrontPlan(
        root=root,
        config_rel=_relative(root, config),
        qwen_rel=qwen_rel,
        reader=ocr.reader,
        model=ocr.model,
        host=ocr.api.bind_host,
        port=ocr.api.port,
        output_rel=_relative(root, output),
        output=output,
        scratch=root / ".tmp" / "r3-ocr-live",
        profiles=tuple(profiles),
        groups=tuple(groups),
        image_ids=tuple(args.image_id or ()),
        dependency_port=None if ocr.vlm is None else urllib.parse.urlsplit(ocr.vlm.base_url).port,
    )


def _require_preflight(
    root: Path,
    preflight_profile: str | None,
    profiles: tuple[str, ...],
    groups: tuple[ArtifactGroup, ...],
    output_rel: str,
    lease_wait_seconds: float,
    evidence: dict[str, Any],
) -> int | None:
    """Wait for the host lease (never stop its holder), then run the shared preflight.

    Returns ``None`` to proceed, else the exit code (the table or refusal is already printed).
    """

    gpu_ids = runtime_gpu_ids(root, profiles, groups)
    if gpu_ids and preflight_profile:
        try:
            lease_dir = load_preflight_profile(ProjectPaths(root), preflight_profile).profile.gpu
            directory = ProjectPaths(root).resolve(
                lease_dir.lease_directory, approved_directories={".tmp"}
            )
            evidence["lease_wait"] = wait_for_lease(directory, gpu_ids, lease_wait_seconds)
        except PreflightProfileError:
            pass  # the shared preflight below refuses the unreadable profile by name
        except GpuLeaseError as error:
            print(refusal_line("gpu_lease_wait_timeout", type(error).__name__), file=sys.stderr)
            return EXIT_REFUSED
    return enforce_preflight(
        root,
        preflight_profile,
        RunBinding("r3_ocr_readers_live", profiles, (output_rel,), groups=groups, gpu_ids=gpu_ids),
    )


# --- the front round --------------------------------------------------------------------------


def run_front_round(plan: FrontPlan, args: argparse.Namespace, evidence: dict[str, Any]) -> int:
    root, out = plan.root, plan.output
    out.mkdir(parents=True, exist_ok=True)
    plan.scratch.mkdir(parents=True, exist_ok=True)
    ground_truth = Path(args.ground_truth).resolve(strict=True)
    gt = json.loads(ground_truth.read_text(encoding="utf-8"))
    image_root = Path(args.image_root).resolve(strict=True)
    wanted = set(plan.image_ids)
    images = [item for item in gt["images"] if not wanted or item["image_id"] in wanted]
    summary: dict[str, Any] = {
        "label": args.label,
        "reader": plan.reader,
        "model": plan.model,
        "config": plan.config_rel,
        "config_sha256": sha256_file(root / plan.config_rel),
        "qwen_config": plan.qwen_rel,
        "ground_truth_sha256": sha256_file(ground_truth),
        "image_correction": str(Path(image_correction.__file__).resolve()),
        "python": sys.version.split()[0],
        "baseline": {
            "gpu_used_mib": smi_memory(args.smi_timeout_seconds),
            "front_port_open": port_open(plan.host, plan.port, args.port_timeout_seconds),
        },
        **evidence,
    }
    holder: dict[str, subprocess.Popen[bytes] | None] = {"front": None}

    def watched() -> int | None:
        front = holder["front"]
        return None if front is None else front.pid

    rows: list[dict[str, Any]] = []
    tracked: list[int] = []
    with (
        (out / "front.log").open("wb") as log,
        Sampler(args.sample_seconds, watched, smi_timeout=args.smi_timeout_seconds) as sampler,
    ):
        try:
            with contextlib.ExitStack() as stack:
                begin = time.perf_counter()
                if plan.qwen_rel is not None:
                    summary["qwen_server"] = enter_qwen(stack, plan, root)
                summary["dependencies_ready_seconds"] = round(time.perf_counter() - begin, 3)
                front = start_front(plan, log, run_environment(root))
                holder["front"] = front

                def stop_front() -> None:
                    summary["front_stop"] = stop_process(front, args.stop_timeout_seconds)

                stack.callback(stop_front)
                started = time.perf_counter()
                base = f"http://{plan.host}:{plan.port}"
                wait_ready(
                    base,
                    front,
                    args.ready_timeout_seconds,
                    poll_seconds=args.ready_poll_seconds,
                    request_timeout=args.request_timeout_seconds,
                )
                summary["front_ready_seconds"] = round(time.perf_counter() - started, 3)
                summary["children_after_ready"] = child_pids(front.pid)
                timeout = args.request_timeout_seconds
                status, info = http_json("GET", base + INFO_PATH, None, timeout)
                summary["service_info"] = {"status": status, "body": info}
                rows = send_images(base, plan, args, images, image_root)
                summary["ready_after_run"] = http_json("GET", base + READY_PATH, None, timeout)[1]
                tracked = child_pids(front.pid)
                summary["children_before_stop"] = tracked
        except (RoundRefused, OSError, ValueError) as failure:
            summary["aborted"] = f"{type(failure).__name__}: {failure}"
        finally:
            running = holder["front"]
            if running is not None and running.poll() is None:
                summary["front_stop_fallback"] = stop_process(running, args.stop_timeout_seconds)
        summary["children_alive_after_stop"] = [pid for pid in tracked if pid_alive(pid)]
        time.sleep(args.settle_seconds)
    summary["sampler"] = sampler.summary()
    summary["after_stop"] = {
        "gpu_used_mib": smi_memory(args.smi_timeout_seconds),
        "front_port_open": port_open(plan.host, plan.port, args.port_timeout_seconds),
        "qwen_port_open": port_open(plan.host, plan.dependency_port, args.port_timeout_seconds)
        if plan.dependency_port
        else None,
    }
    reader_path = out / "reader.jsonl"
    header = {
        "kind": "header",
        **{k: summary[k] for k in ("label", "reader", "model", "config_sha256")},
        "ground_truth_sha256": summary["ground_truth_sha256"],
    }
    with reader_path.open("w", encoding="utf-8", newline="\n") as handle:
        for row in (header, *rows):
            handle.write(json.dumps(row, ensure_ascii=False) + "\n")
    failures = sum(1 for row in rows if row["error"])
    summary["reader_jsonl_sha256"] = sha256_file(reader_path)
    summary["latency_seconds"] = latency(rows)
    summary["image_errors"] = failures
    summary["score"] = score_rows(args, root, ground_truth, reader_path, out)
    (out / "summary.json").write_text(
        json.dumps(summary, indent=2, ensure_ascii=False), encoding="utf-8", newline="\n"
    )
    shown = ("label", "latency_seconds", "sampler", "after_stop", "score", "aborted")
    print(json.dumps({k: summary.get(k) for k in shown}, indent=2, ensure_ascii=False))
    return EXIT_FAILED_ITEMS if failures or "aborted" in summary else 0


def enter_qwen(stack: contextlib.ExitStack, plan: FrontPlan, root: Path) -> dict[str, Any]:
    from image_correction.qwen_service import QwenServerSupervisor, managed_qwen_server_config

    assert plan.qwen_rel is not None
    resolved = load_runtime_settings(plan.qwen_rel, root)
    vision = resolved.settings.vision
    if vision is None:
        raise RoundRefused("qwen_profile", "the VLM dependency needs a validated vision profile")
    supervisor = stack.enter_context(
        QwenServerSupervisor(resolved.project_paths, managed_qwen_server_config(resolved))
    )
    return {
        "pid": supervisor.owned_pid,
        "base_url": supervisor.base_url,
        "model_alias": vision.model_alias,
        "gguf_sha256": vision.gguf_sha256,
        # Server profile provenance; OCR request sampling comes from the OCR profile's vlm block.
        "profile_thinking": vision.thinking,
        "profile_sampling_temperature": vision.sampling_temperature,
    }


def load_psutil() -> Any:
    # Same lazy, untyped import as the embedding live smoke (psutil ships no stubs).
    return importlib.import_module("psutil")


def child_pids(pid: int) -> list[int]:
    psutil = load_psutil()

    try:
        return [child.pid for child in psutil.Process(pid).children(recursive=True)]
    except psutil.Error:
        return []


def pid_alive(pid: int) -> bool:
    psutil = load_psutil()

    return bool(psutil.pid_exists(pid))


def wait_ready(
    base: str,
    front: subprocess.Popen[bytes],
    timeout: float,
    *,
    poll_seconds: float,
    request_timeout: float,
) -> None:
    if any(
        not math.isfinite(value) or value <= 0 for value in (timeout, poll_seconds, request_timeout)
    ):
        raise ValueError("readiness timings must be finite and positive")
    deadline = time.monotonic() + timeout
    while (remaining := deadline - time.monotonic()) > 0:
        if front.poll() is not None:
            raise RoundRefused("front_exited", f"returncode {front.returncode} before ready")
        try:
            status, _body = http_json(
                "GET", base + READY_PATH, None, min(request_timeout, remaining)
            )
        except OSError:
            status = 0
        if status == 200:
            return
        remaining = deadline - time.monotonic()
        if remaining > 0:
            time.sleep(min(poll_seconds, remaining))
    raise RoundRefused("front_not_ready", f"not ready after {timeout} s")


def send_images(
    base: str,
    plan: FrontPlan,
    args: argparse.Namespace,
    images: Sequence[Mapping[str, Any]],
    image_root: Path,
) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    repeats = [images[0]] * args.warm_repeats if images else []
    for position, item in enumerate([*images, *repeats]):
        path = (image_root / item["path"]).resolve(strict=True)
        if sha256_file(path) != item["sha256"]:
            raise RoundRefused("image_hash_mismatch", item["image_id"])
        body = {"model": plan.model, "images": [data_uri(path)]}
        started = time.perf_counter()
        error: str | None = None
        response: Mapping[str, Any] | None = None
        try:
            status, payload = http_json("POST", base + OCR_PATH, body, args.request_timeout_seconds)
            if status == 200 and payload.get("schema") == OCR_SCHEMA:
                response = payload
            else:
                error = f"http {status}: {json.dumps(payload)[:200]}"
        except OSError as failure:
            error = f"{type(failure).__name__}: {failure}"
        seconds = time.perf_counter() - started
        row = image_row(item["image_id"], response, seconds, error)
        row["repeat"] = position >= len(images)
        row["cold"] = position == 0
        rows.append(row)
        print(item["image_id"], row["seconds"], len(row["lines"]), "lines", error or "", flush=True)
    return rows


def latency(rows: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
    primary = [row for row in rows if not row["repeat"] and not row["error"]]
    warm = [float(row["seconds"]) for row in primary if not row["cold"]]
    return {
        "cold_first_image": next((row["seconds"] for row in primary if row["cold"]), None),
        "warm_images": distribution(warm),
        "warm_repeats_of_first": [row["seconds"] for row in rows if row["repeat"]],
        "repeat_text_equal": [
            row["text"] == primary[0]["text"] for row in rows if row["repeat"] and primary
        ],
    }


def score_rows(
    args: argparse.Namespace, root: Path, ground_truth: Path, reader: Path, out: Path
) -> dict[str, Any]:
    scorer = Path(args.scorer).resolve(strict=True)
    scores = out / "scores.json"
    done = subprocess.run(
        [
            sys.executable,
            "-B",
            str(scorer),
            "--project-root",
            str(root),
            "--ground-truth",
            str(ground_truth),
            "--reader",
            args.label,
            str(reader),
            "--output",
            str(scores),
        ],
        capture_output=True,
        text=True,
        check=False,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),  # decision 756; 0 off Windows
    )
    return {
        "returncode": done.returncode,
        "scores_json": _relative(root, scores) if scores.exists() else None,
        "scores_sha256": sha256_file(scores) if scores.exists() else None,
        "stderr_tail": done.stderr[-LOG_TAIL_BYTES:],
    }


def front_command(args: argparse.Namespace) -> int:
    try:
        plan = plan_front(args)
    except RoundRefused as refusal:
        print(refusal_line(refusal.reason, refusal.detail), file=sys.stderr)
        return EXIT_REFUSED
    evidence: dict[str, Any] = {}
    refused = _require_preflight(
        plan.root,
        args.preflight_profile,
        plan.profiles,
        plan.groups,
        plan.output_rel,
        args.lease_wait_seconds,
        evidence,
    )
    if refused is not None:
        return refused
    try:
        return run_front_round(plan, args, evidence)
    except RoundRefused as refusal:
        print(refusal_line(refusal.reason, refusal.detail), file=sys.stderr)
        return EXIT_REFUSED


# --- the reader-venv probe --------------------------------------------------------------------


def probe_command(args: argparse.Namespace) -> int:
    root = Path(args.project_root).resolve(strict=True)
    paths = ProjectPaths(root)
    try:
        config = _inside(paths, args.config, {"configs"})
        output = _inside(paths, args.output_dir, {"runs"})
    except RoundRefused as refusal:
        print(refusal_line(refusal.reason, refusal.detail), file=sys.stderr)
        return EXIT_REFUSED
    profiles = (_relative(root, config),)
    groups: tuple[ArtifactGroup, ...] = ("ocr_reader",)
    evidence: dict[str, Any] = {}
    refused = _require_preflight(
        root,
        args.preflight_profile,
        profiles,
        groups,
        _relative(root, output),
        args.lease_wait_seconds,
        evidence,
    )
    if refused is not None:
        return refused
    try:
        return run_probe(root, config, output, args, evidence)
    except RoundRefused as refusal:
        print(refusal_line(refusal.reason, refusal.detail), file=sys.stderr)
        return EXIT_REFUSED


def run_probe(
    root: Path, config: Path, output: Path, args: argparse.Namespace, evidence: dict[str, Any]
) -> int:
    try:
        resolved = load_ocr_service_settings(_relative(root, config), root)
        ocr = require_ocr_service_settings(resolved)
    except ConfigurationError as error:
        raise RoundRefused("not_an_ocr_profile", f"{config.name}: {error}") from None
    if ocr.reader == "vlm" or ocr.resources.device != "cuda":
        raise RoundRefused("probe_profile", "a probe needs a local reader profile on cuda")
    local = ocr.local()
    paths = resolved.project_paths
    weights = paths.resolve(local.weights_path, approved_directories={"models"})
    verified = verify_reader_weights(weights, reader_identity(ocr.reader))
    specs = worker_specs(ocr, verified.components)
    if len(specs) != 1:
        raise RoundRefused("probe_profile", "a probe runs one worker slot")
    venv = paths.resolve(local.venv_path, approved_directories=None)
    cache = paths.resolve(local.cache_path, approved_directories={".cache"})
    temp = paths.resolve(local.temp_path, approved_directories={".tmp"})
    cache.mkdir(parents=True, exist_ok=True)
    temp.mkdir(parents=True, exist_ok=True)
    environment = child_environment(
        venv=venv,
        cache=cache,
        temp=temp,
        cuda=True,
        cpu_threads=ocr.worker_cpu_threads(),
        base=os.environ,
    )
    output.mkdir(parents=True, exist_ok=True)
    gt = json.loads(Path(args.ground_truth).read_text(encoding="utf-8"))
    image_root = Path(args.image_root).resolve(strict=True)
    wanted = set(args.image_id or ())
    inputs = output / "inputs"
    inputs.mkdir(exist_ok=True)
    selected = []
    for item in gt["images"]:
        if wanted and item["image_id"] not in wanted:
            continue
        selected.append(
            {
                "id": item["image_id"],
                "path": str(
                    shrunk_copy(
                        image_root / item["path"],
                        ocr.max_long_side,
                        inputs / f"{item['image_id']}.png",
                    )
                ),
            }
        )
    plan = {
        "source": str(Path(image_correction.__file__).resolve().parent),
        "init": specs[0].config,
        "images": selected,
        "batch_sizes": list(args.batch_size or ()),
        "check_cache_off": bool(args.check_cache_off),
        "block_bytes": args.block_mib * 1024 * 1024,
    }
    plan_path, result_path = output / "plan.json", output / "result.json"
    plan_path.write_text(json.dumps(plan, indent=2), encoding="utf-8", newline="\n")
    script = Path(__file__).with_name("ocr_reader_probe.py")
    directory = paths.resolve(
        ocr.gpu_sharing.lease_directory if ocr.gpu_sharing else ".tmp/gpu-leases",
        approved_directories={".tmp"},
    )
    manager = GpuLeaseManager(
        GpuLeasePolicy("host_lease", directory, args.lease_wait_seconds, label=LEASE_LABEL)
    )
    holder: dict[str, int | None] = {"pid": None}
    baseline = smi_memory(args.smi_timeout_seconds)
    started = time.perf_counter()
    try:
        with (
            manager.acquire(tuple(ocr.resources.gpu_ids)),
            Sampler(
                args.sample_seconds, lambda: holder["pid"], smi_timeout=args.smi_timeout_seconds
            ) as sampler,
        ):
            child = subprocess.Popen(
                [
                    str(venv_python(venv)),
                    "-B",
                    "-s",
                    "-P",
                    str(script),
                    args.probe,
                    str(plan_path),
                    str(result_path),
                ],
                cwd=temp,
                env=environment,
                stdin=subprocess.DEVNULL,
                stdout=(output / "probe.log").open("wb"),
                stderr=subprocess.STDOUT,
                creationflags=ctrl_break_flags(),
            )
            holder["pid"] = child.pid
            try:
                code = child.wait(timeout=args.probe_timeout_seconds)
            except subprocess.TimeoutExpired:
                stop_process(child, args.stop_timeout_seconds)
                code = -1
    except GpuLeaseError as error:
        raise RoundRefused("gpu_lease_wait_timeout", type(error).__name__) from None
    time.sleep(args.settle_seconds)
    summary = {
        "probe": args.probe,
        "config": _relative(root, config),
        "returncode": code,
        "seconds": round(time.perf_counter() - started, 3),
        "baseline_gpu_used_mib": baseline,
        "after_gpu_used_mib": smi_memory(args.smi_timeout_seconds),
        "sampler": sampler.summary(),
        "result_sha256": sha256_file(result_path) if result_path.exists() else None,
        **evidence,
    }
    (output / "summary.json").write_text(
        json.dumps(summary, indent=2), encoding="utf-8", newline="\n"
    )
    print(json.dumps(summary, indent=2))
    return 0 if code == 0 else EXIT_FAILED_ITEMS


def shrunk_copy(source: Path, max_long_side: int, target: Path) -> Path:
    """The reader input the front would build: flattened RGB, shrunk only above the cap."""

    from PIL import Image

    with Image.open(source) as opened:
        image = opened.convert("RGB")
    longest = max(image.size)
    if longest > max_long_side:
        scale = max_long_side / longest
        image = image.resize(
            (max(1, round(image.width * scale)), max(1, round(image.height * scale))),
            Image.Resampling.LANCZOS,
        )
    image.save(target, format="PNG")
    return target


# --- offline box comparison -------------------------------------------------------------------


def compare_boxes_command(args: argparse.Namespace) -> int:
    ground_truth = json.loads(Path(args.ground_truth).read_text(encoding="utf-8"))
    tools = load_text_tools(Path(args.a0_common).resolve(strict=True))
    positions = {
        item["image_id"]: [line for line in item["lines"] if "position" in line]
        for item in ground_truth["images"]
    }
    readers: dict[str, dict[str, dict[str, Any]]] = {}
    for name, raw in args.reader:
        readers[name] = read_rows(Path(raw).resolve(strict=True))[1]
    report: dict[str, Any] = {
        "ground_truth_sha256": sha256_file(Path(args.ground_truth)),
        "text_floor": args.text_floor,
        "iou_floor": args.iou_floor,
        "v3_position_images": sorted(image for image, found in positions.items() if found),
        "labels": {
            "v3_accuracy": "against the v3 positions (11 faint watermark copies of one image)",
            "cross_reader": "agreement between two readers, not accuracy",
        },
        "v3_accuracy": {},
        "cross_reader": {},
    }
    for name, rows in readers.items():
        per_image: dict[str, Any] = {}
        for image_id, found in positions.items():
            row = rows.get(image_id)
            if not found or row is None or row["error"]:
                continue
            per_image[image_id] = position_accuracy(
                row["lines"], row["image_size"], found, tools, text_floor=args.text_floor
            )
        flat = [r for item in per_image.values() for r in item["rows"]]
        report["v3_accuracy"][name] = {
            "images": per_image,
            "any_line_iou": summarize_agreement(
                [{"iou": r["best_iou_any_line"], "centre_distance": 0.0} for r in flat],
                iou_floor=args.iou_floor,
            )["iou"],
            "any_line_at_floor": sum(1 for r in flat if r["best_iou_any_line"] >= args.iou_floor),
            "similar_text_at_floor": sum(
                1 for r in flat if r["best_iou_similar_text"] >= args.iou_floor
            ),
            "positions": len(flat),
        }
    names = list(readers)
    for index, first in enumerate(names):
        for second in names[index + 1 :]:
            pairs: list[dict[str, Any]] = []
            for image_id, row in readers[first].items():
                other = readers[second].get(image_id)
                if other is None or row["error"] or other["error"]:
                    continue
                pairs.extend(
                    cross_reader_agreement(
                        row["lines"],
                        row["image_size"],
                        other["lines"],
                        other["image_size"],
                        tools,
                        text_floor=args.text_floor,
                    )
                )
            report["cross_reader"][f"{first}->{second}"] = summarize_agreement(
                pairs, iou_floor=args.iou_floor
            )
    target = Path(args.output).resolve()
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(
        json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8", newline="\n"
    )
    print(json.dumps({"output": str(target), "sha256": sha256_file(target)}))
    return 0


# --- command line -----------------------------------------------------------------------------


def _positive(value: str) -> float:
    number = float(value)
    if not math.isfinite(number) or number <= 0:
        raise argparse.ArgumentTypeError("must be a positive finite number")
    return number


def _count(value: str) -> int:
    number = int(value)
    if number < 0:
        raise argparse.ArgumentTypeError("must not be negative")
    return number


def _common_gpu_arguments(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--project-root", type=Path, required=True)
    parser.add_argument("--config", required=True, help="OCR service profile under configs/")
    parser.add_argument("--ground-truth", required=True, help="ocr-ground-truth-v3.json")
    parser.add_argument("--image-root", required=True)
    parser.add_argument("--image-id", action="append", help="restrict to this image (repeatable)")
    parser.add_argument("--output-dir", required=True, help="new directory under runs/")
    add_preflight_argument(parser)
    parser.add_argument("--lease-wait-seconds", type=_positive, required=True)
    parser.add_argument("--sample-seconds", type=_positive, required=True)
    parser.add_argument("--smi-timeout-seconds", type=_positive, required=True)
    parser.add_argument("--stop-timeout-seconds", type=_positive, required=True)
    parser.add_argument("--settle-seconds", type=_positive, required=True)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    front = commands.add_parser("front", help="measure one reader through the ocr-v1 front")
    _common_gpu_arguments(front)
    front.add_argument("--qwen-config", help="runtime profile of the managed Qwen server (vlm)")
    front.add_argument("--label", required=True)
    front.add_argument("--scorer", required=True, help="A0 score_ocr.py")
    front.add_argument("--ready-timeout-seconds", type=_positive, required=True)
    front.add_argument("--ready-poll-seconds", type=_positive, required=True)
    front.add_argument("--port-timeout-seconds", type=_positive, required=True)
    front.add_argument("--request-timeout-seconds", type=_positive, required=True)
    front.add_argument("--warm-repeats", type=_count, required=True)
    front.set_defaults(handler=front_command)
    probe = commands.add_parser("probe", help="run a reader-venv probe under the host lease")
    _common_gpu_arguments(probe)
    probe.add_argument("--probe", choices=("memory_cap", "paddle"), required=True)
    probe.add_argument("--probe-timeout-seconds", type=_positive, required=True)
    probe.add_argument("--batch-size", type=int, action="append")
    probe.add_argument("--check-cache-off", action="store_true")
    probe.add_argument("--block-mib", type=int, required=True)
    probe.set_defaults(handler=probe_command)
    boxes = commands.add_parser("compare-boxes", help="offline box accuracy and agreement")
    boxes.add_argument("--ground-truth", required=True)
    boxes.add_argument("--a0-common", required=True, help="A0 common.py (text rules)")
    boxes.add_argument(
        "--reader", nargs=2, action="append", metavar=("NAME", "JSONL"), required=True
    )
    boxes.add_argument("--text-floor", type=_positive, required=True)
    boxes.add_argument("--iou-floor", type=_positive, required=True)
    boxes.add_argument("--output", required=True)
    boxes.set_defaults(handler=compare_boxes_command)
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        return int(args.handler(args))
    except KeyboardInterrupt:
        raise
    except Exception as error:  # last line of defence: name the failure, never hide it
        print(refusal_line("unexpected_error", f"{type(error).__name__}: {error}"), file=sys.stderr)
        return EXIT_UNEXPECTED


if __name__ == "__main__":
    sys.exit(main())
