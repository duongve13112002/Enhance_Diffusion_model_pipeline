"""Offline E3 comparison using production embedding composition and disposable TLS.

Run from the canonical checkout with the selected worktree src on PYTHONPATH.
Evidence directories are create-only. Any failure stops the entire comparison.
"""

from __future__ import annotations

import argparse
import asyncio
import csv
import hashlib
import importlib.metadata
import json
import os
import socket
import ssl
import subprocess
import sys
import threading
import time
import traceback
import uuid
from collections.abc import Callable, Iterator, Mapping, Sequence
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack, contextmanager, suppress
from dataclasses import asdict, replace
from datetime import UTC, datetime
from itertools import pairwise
from pathlib import Path
from typing import Any, cast

import httpx
import psutil  # type: ignore[import-untyped]  # Read-only environment has no psutil stubs.
import yaml

import image_correction
from image_correction.e3_file_cleanup import (
    CleanupUnsupportedError,
    append_cleanup_errors,
    file_owner,
    require_removal_support,
)
from image_correction.embedding_comparison import (
    ComparisonConfig,
    Record,
    bootstrap_ranking,
    calibrate,
    canonical_bytes,
    distribution,
    fixed_far_diagnostics,
    lexical_diagnostics,
    load_dataset,
    ranking_metrics,
    reference_precision_name,
    score_rows,
    separation,
    verify_dataset_manifest,
)
from image_correction.embedding_families import EmbeddingRunIdentity
from image_correction.paths import resolve_project_path
from image_correction.tracked_inputs import TrackedInputBinding, TrackedInputError

# Safety-bound: only project-owned, fixed diagnostic text may be echoed verbatim.
SAFE_FAILURE_MESSAGES = frozenset(
    {
        "configuration could not be loaded",
        "configuration did not pass validation",
        "configuration exceeds the size limit",
        "configuration root must be a mapping",
        "configuration must declare service_profile explicitly",
        "embedding family has no approved environment",
        "command must run from the embedding family environment",
        "command must run from the project virtual environment",
        "worktree import origin mismatch",
        "owned evaluation profile identity changed; retained",
        "GPU resource probe returned no boards",
        "CPU reference still sees CUDA",
        "owned descendants remain",
        "owned process closure evidence missing",
        "reference TF32 policy was not applied",
        "served precision mismatch",
        "temporary directory escaped project root",
        "embedding role not acknowledged",
        "embedding response identity or count mismatch",
        "embedding response order or dimension mismatch",
        "embedding response is not finite",
        "embedding response is not unit norm",
        "source changed after run freeze",
        "offline embedding bootstrap failed",
        "titled arm template is not the reviewed Document prompt",
        "profile family mismatch",
        "profile precision invalid",
        "profile requests unapproved warm residency",
        "this laptop comparison requires one worker on CUDA0",
        "evaluation batch exceeds service capacity",
        "evaluation concurrency exceeds service capacity",
        "GPU baseline exceeds configured admission bound",
        "existing compute process: do not start another heavy model",
        "embedding port already owned",
        "doctor failed",
        "child exited before ready",
        "service readiness timeout",
        "served family mismatch",
        "full N059 evaluation needs all 296 queries",
        "resource sampler did not stop",
        "resource-return or graceful-lifecycle gate failed",
        "child lifecycle closure not proven",
        "micro-batched concurrent execution not observed",
        "run from the canonical project root",
        "comparison parent requires canonical .venv",
        "child evidence must stay under runs/r3-e3",
    }
)
MAX_FAILURE_CHAIN = 16  # Safety-bound cycle/depth limit for diagnostic serialization.
# Safety-bound: error bodies are untrusted; persist only these project protocol codes.
SAFE_SERVICE_ERROR_CODES = frozenset(
    {
        "managed_embedding_backend_unavailable",
        "managed_embedding_cleanup_failed",
        "managed_embedding_closed",
        "managed_embedding_close_timeout",
        "managed_embedding_failed",
        "managed_embedding_overloaded",
        "managed_embedding_timeout",
        "managed_embedding_cancelled",
        "managed_embedding_invalid_input",
        "managed_embedding_modality_unsupported",
        "gpu_lease_conflict",
        "invalid_request",
        "model_not_supported",
        "dimensions_not_supported",
        "input_kind_not_supported",
        "embedding_identity_unsupported",
        "embedding_identity_unavailable",
        "modality_not_supported",
        "mixed_input_unsupported",
        "image_invalid",
        "image_too_large",
        "request_timeout",
        "request_too_large",
        "response_too_large",
        "service_busy",
        "usage_unavailable",
        "internal_error",
        "not_found",
        "request_failed",
    }
)
MAX_FAILURE_BODY_BYTES = 4096  # Safety-bound diagnostic parser limit, not request capacity.


def http_failure_evidence(error: httpx.HTTPStatusError) -> dict[str, Any]:
    """Project untrusted HTTP failures without retaining bodies, headers or URLs."""
    code = "unrecognized_service_error"
    try:
        if len(error.response.content) <= MAX_FAILURE_BODY_BYTES:
            body = error.response.json()
            detail = body.get("error") if isinstance(body, dict) else None
            candidate = detail.get("code") if isinstance(detail, dict) else None
            if isinstance(candidate, str) and candidate in SAFE_SERVICE_ERROR_CODES:
                code = candidate
    except (ValueError, RecursionError, httpx.HTTPError, httpx.StreamError):
        pass
    return {"http_status_code": error.response.status_code, "service_error_code": code}


def assert_origin(source: Path) -> None:
    if Path(image_correction.__file__).resolve().parent.parent != source.resolve():
        raise RuntimeError("worktree import origin mismatch")


def write_json(path: Path, value: Any) -> None:
    with path.open("xb") as stream:
        stream.write(canonical_bytes(value) + b"\n")


def failure_reason(error: BaseException) -> dict[str, Any]:
    """Record class and file/line metadata, with no source, locals or arbitrary text."""
    details: list[dict[str, Any]] = []
    seen: set[int] = set()
    current: BaseException | None = error
    while current is not None and id(current) not in seen and len(details) < MAX_FAILURE_CHAIN:
        seen.add(id(current))
        try:
            message = str(current)
        except Exception:
            message = ""
        if isinstance(current, (TrackedInputError, CleanupUnsupportedError)):
            reason = str(current)
        elif message in SAFE_FAILURE_MESSAGES:
            reason = message
        elif isinstance(current, TypeError) and (
            "got multiple values for keyword argument 'proxy_headers'" in message
        ):
            reason = "duplicate keyword argument: proxy_headers"
        else:
            reason = "exception message redacted; inspect traceback frame locations"
        details.append(
            {
                "reason_type": type(current).__name__,
                "reason": reason,
                "cause_type": type(current.__cause__).__name__ if current.__cause__ else None,
                "frames": [
                    {"file": Path(frame.f_code.co_filename).as_posix(), "line": line}
                    for frame, line in traceback.walk_tb(current.__traceback__)
                ],
            }
        )
        if isinstance(current, httpx.HTTPStatusError):
            details[-1].update(http_failure_evidence(current))
        current = current.__cause__ or current.__context__
    if current is not None:
        details[-1]["prior_failure_omitted"] = "cycle or diagnostic depth bound"
    for outer, previous in pairwise(details):
        outer["prior_failure"] = previous
    persistence_type = getattr(error, "e3_failure_write_error", None)
    if isinstance(persistence_type, type) and issubclass(persistence_type, BaseException):
        details[0]["failure_record_error"] = persistence_type.__name__
    cleanup_errors = getattr(error, "e3_cleanup_errors", None)
    if cleanup_errors:
        details[0]["cleanup_error_classes"] = list(cleanup_errors)
    retained_files = getattr(error, "e3_retained_files", None)
    if retained_files:
        details[0]["retained_files"] = list(retained_files)
    retained_handles = getattr(error, "e3_retained_handles", None)
    if retained_handles:
        details[0]["retained_handles"] = list(retained_handles)
    return details[0]


@contextmanager
def failure_scope(directory: Path, stage: str) -> Iterator[None]:
    """Persist each process's failure without replacing the original exception."""
    try:
        yield
    except BaseException as error:
        try:
            directory.mkdir(parents=True, exist_ok=True)
            detail = {"status": "failed", "stage": stage, **failure_reason(error)}
            if stage == "parent_variant" and (directory / "child/failure.json").is_file():
                detail["child_failure_file"] = "child/failure.json"
            write_json(
                directory / "failure.json",
                detail,
            )
        except Exception as persistence_error:
            cast(Any, error).e3_failure_write_error = type(persistence_error)
        raise


@contextmanager
def variant_profile(
    root: Path, run: Path, output: Path, name: str, raw: dict[str, Any] | bytes
) -> Iterator[Path]:
    """Keep the admitted file until child teardown; retain byte-identical evidence."""
    # Protocol filename; configs admission and exclusive creation are safety invariants.
    relative = Path("configs/evaluation") / f"r3-e3-{run.name}-{name}.local.yaml"
    encoded = (
        raw if isinstance(raw, bytes) else yaml.safe_dump(raw, sort_keys=False).encode("utf-8")
    )
    digest = hashlib.sha256(encoded).hexdigest()
    with staged_input(root, relative.as_posix(), encoded) as profile:
        with (output / "profile.yaml").open("xb") as evidence:
            evidence.write(encoded)
        write_json(
            output / "profile-sha256.json",
            {"config_path": relative.as_posix(), "sha256": digest},
        )
        yield profile


def source_hashes(source: Path) -> dict[str, str]:
    return {
        p.relative_to(source).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest()
        for p in sorted((source / "src/image_correction").glob("*.py"))
    }


def embedding_manifest_inputs() -> dict[str, str]:
    """Closed family manifest inventory; snapshot content stays under models/."""
    from image_correction.embedding_gemma2_artifacts import EMBEDDINGGEMMA2_MANIFEST_PATH
    from image_correction.qwen_embedding_artifacts import QWEN3_EMBEDDING_MANIFEST_PATH

    return {
        "qwen3_embedding": QWEN3_EMBEDDING_MANIFEST_PATH,
        "embeddinggemma2": EMBEDDINGGEMMA2_MANIFEST_PATH,
    }


@contextmanager
def staged_input(root: Path, relative: str, data: bytes) -> Iterator[Path]:
    """Publish a fully closed buffer without clobbering; cover failed entry too."""
    from image_correction.b3_cluster_smoke import directory_identity, no_links

    no_links(root / relative, root)
    path = resolve_project_path(root, relative, approved_directories={"configs"})
    path.parent.mkdir(parents=True, exist_ok=True)
    # Safety-bound: a private exclusive partial, then a no-clobber hard-link publish.
    partial = path.with_name(path.name + "." + uuid.uuid4().hex + ".partial")
    descriptor: int | None = None
    stream: Any = None
    identity: tuple[int, int] | None = None
    primary: BaseException | None = None
    cleanup_errors: list[BaseException] = []
    owner = file_owner()
    created = False
    try:
        descriptor = os.open(partial, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
        created = True
        owner.capture(descriptor, partial)
        stat = os.fstat(descriptor)
        identity = (stat.st_dev, stat.st_ino)
        # Ownership exists before stream construction or any buffered write.
        if directory_identity(partial) != identity:
            raise RuntimeError("owned evaluation profile identity changed; retained")
        stream = os.fdopen(descriptor, "wb")
        descriptor = None  # The stream owns the handle from here, even if close fails.
        if stream.write(data) != len(data):
            raise OSError("incomplete staged input write")
        stream.flush()
        stream.close()
        no_links(path, root)
        os.link(partial, path)  # Atomic and refuses an occupied destination on both OSes.
        yield path
    except BaseException as error:
        primary = error
        raise
    finally:
        # Always attempt every owner; a close failure must not skip either name.
        if descriptor is not None:
            try:
                if identity is None:
                    stat = os.stat(descriptor)
                    identity = (stat.st_dev, stat.st_ino)
            except BaseException as error:
                cleanup_errors.append(error)
            try:
                os.close(descriptor)
            except BaseException as error:
                cleanup_errors.append(error)
        if stream is not None:
            try:
                stream.close()
            except BaseException as error:
                cleanup_errors.append(error)
                if not stream.closed:
                    try:
                        # Close the raw owner without retrying a broken buffered flush.
                        stream.raw.close()
                    except BaseException as close_error:
                        cleanup_errors.append(close_error)
        for owned in (path, partial):
            if not created:
                continue  # No successful creation means no cleanup authority.
            try:
                result = owner.remove(owned)
                if result.status == "retained":
                    retention_error = (
                        RuntimeError("owned evaluation profile identity changed; retained")
                        if result.reason == "identity_mismatch"
                        else CleanupUnsupportedError(f"E3 staged cleanup refused: {result.reason}")
                    )
                    cast(Any, retention_error).e3_retained_files = (
                        {"path": owned.relative_to(root).as_posix(), "reason": result.reason},
                    )
                    raise retention_error
            except BaseException as error:
                if not getattr(error, "e3_retained_files", None):
                    cast(Any, error).e3_retained_files = (
                        {
                            "path": owned.relative_to(root).as_posix(),
                            "reason": "ownership_bound_cleanup_failed",
                        },
                    )
                cleanup_errors.append(error)
        try:
            owner.close()
        except BaseException as error:
            cleanup_errors.append(error)
        for cleanup_error in cleanup_errors:
            for record in getattr(cleanup_error, "e3_retained_handles", ()):
                handle_path = Path(record["path"])
                if handle_path.is_absolute():
                    record["path"] = handle_path.relative_to(root).as_posix()
        if cleanup_errors:
            if primary is None:
                append_cleanup_errors(cleanup_errors[0], cleanup_errors[1:])
                raise cleanup_errors[0]
            append_cleanup_errors(primary, cleanup_errors)


@contextmanager
def tracked_inputs(
    root: Path,
    source: Path,
    run: Path,
    inputs: Sequence[Path],
    seconds: float,
    commit: str = "HEAD",
    initial: dict[str, bytes] | None = None,
) -> Iterator[dict[str, TrackedInputBinding]]:
    """Freeze the complete branch closure before staging or launching a child."""
    manifests = embedding_manifest_inputs()
    required = sorted(set(inputs) | {source / p for p in manifests.values()})
    frozen: dict[str, dict[str, Any]] = {}
    data_by_path: dict[str, bytes] = {}
    for path in required:
        # No canonical-root fallback: callers must select branch inputs explicitly.
        try:
            relative = path.relative_to(source).as_posix()
        except ValueError as error:
            raise TrackedInputError(
                path.relative_to(root).as_posix(), "outside_selected_branch"
            ) from error
        TrackedInputBinding.validate_path(relative)
        result = subprocess.run(
            ["git", "show", f"{commit}:{relative}"],
            cwd=source,
            check=False,
            capture_output=True,
            timeout=seconds,
        )
        if result.returncode:
            raise TrackedInputError(relative, "not_tracked_at_HEAD")
        digest = hashlib.sha256(result.stdout).hexdigest()
        binding = TrackedInputBinding(path=relative, sha256=digest)
        if initial is not None and relative in initial:
            data = initial[relative]
            if hashlib.sha256(data).hexdigest() != digest:
                raise TrackedInputError(relative, "sha256_mismatch")
        else:
            data = binding.read(source)
        data_by_path[relative] = data
        frozen[relative] = {"sha256": digest, "staged_path": None}
        snapshot = run / "inputs" / relative
        snapshot.parent.mkdir(parents=True, exist_ok=True)
        with snapshot.open("xb") as stream:
            stream.write(data)
    with ExitStack() as stack:
        bindings: dict[str, TrackedInputBinding] = {}
        for family, relative in manifests.items():
            staged = f"configs/evaluation/r3-e3-{run.name}-{family}-manifest.local.json"
            stack.enter_context(staged_input(root, staged, data_by_path[relative]))
            frozen[relative]["staged_path"] = staged
            bindings[family] = TrackedInputBinding(path=staged, sha256=frozen[relative]["sha256"])
        write_json(run / "tracked-inputs.json", frozen)
        yield bindings


def verify_tracked_inputs(root: Path, source: Path, run: Path) -> dict[str, bytes]:
    """Return verified snapshot buffers; never reopen the mutable branch inputs."""
    frozen = json.loads((run / "tracked-inputs.json").read_bytes())
    for relative in embedding_manifest_inputs().values():
        if relative not in frozen or frozen[relative].get("staged_path") is None:
            raise TrackedInputError(relative, "missing_run_binding")
    buffers = {}
    for relative, entry in frozen.items():
        TrackedInputBinding.validate_path(relative)
        buffers[relative] = verified_buffer(
            root, run / "inputs" / relative, entry["sha256"], relative
        )
        if entry["staged_path"] is not None:
            TrackedInputBinding(path=entry["staged_path"], sha256=entry["sha256"]).read(root)
    return buffers


def verified_buffer(root: Path, path: Path, digest: str, relative: str) -> bytes:
    """Read, verify and return the same buffer for a run-owned input."""
    try:
        # Keep child preflight dependency-light, including the isolated Gemma profile.
        current = root
        for part in ("", *path.absolute().relative_to(root.absolute()).parts):
            current = current / part
            if current.is_symlink() or current.is_junction():
                raise ValueError("tracked input links are forbidden")
        resolve_project_path(root, path, require_exists=True)
        data = path.read_bytes()
    except (OSError, ValueError, RuntimeError) as error:
        raise TrackedInputError(relative, type(error).__name__) from error
    if hashlib.sha256(data).hexdigest() != digest:
        raise TrackedInputError(relative, "sha256_mismatch")
    return data


def gpu_sample(seconds: float) -> dict[str, Any]:
    def command(query: str) -> str:
        return subprocess.run(
            ["nvidia-smi", query, "--format=csv,noheader,nounits"],
            check=True,
            capture_output=True,
            text=True,
            timeout=seconds,
        ).stdout

    board = command(
        "--query-gpu=index,name,uuid,memory.used,memory.total,temperature.gpu,driver_version"
    )
    processes = command("--query-compute-apps=pid,process_name,used_memory")
    rows = list(csv.reader(board.splitlines(), skipinitialspace=True))
    if not rows:
        raise RuntimeError("GPU resource probe returned no boards")
    return {
        "utc": datetime.now(UTC).isoformat(),
        "boards": [
            {
                "index": int(r[0]),
                "name": r[1],
                "uuid": r[2],
                "used_mib": int(r[3]),
                "total_mib": int(r[4]),
                "temperature_c": int(r[5]),
                "driver": r[6],
            }
            for r in rows
        ],
        "compute_processes_csv": processes,
    }


def port_free(port: int) -> bool:
    with socket.socket() as listener:
        try:
            listener.bind(("127.0.0.1", port))
        except OSError:
            return False
    return True


def prepare_allocator_stats(torch: Any, device: str) -> int | None:
    if device == "cpu":
        if torch.cuda.is_available():
            raise RuntimeError("CPU reference still sees CUDA")
        return None
    index = int(device.removeprefix("CUDA"))
    torch.cuda.init()
    torch.cuda.reset_peak_memory_stats(index)
    return index


def tf32_policy(torch: Any, allow_tf32: bool | None) -> dict[str, Any]:
    """Apply an explicit child policy, or observe an unchanged non-reference runtime."""
    if allow_tf32 is not None:
        torch.backends.cuda.matmul.allow_tf32 = allow_tf32
        torch.backends.cudnn.allow_tf32 = allow_tf32
    observed = {
        "cuda_matmul_allow_tf32": torch.backends.cuda.matmul.allow_tf32,
        "cudnn_allow_tf32": torch.backends.cudnn.allow_tf32,
    }
    if allow_tf32 is not None and any(value is not allow_tf32 for value in observed.values()):
        raise RuntimeError("reference TF32 policy was not applied")
    return {"requested_allow_tf32": allow_tf32, **observed}


def reference_precision_evidence(
    output: Path, selected: dict[str, Any], allow_tf32: bool
) -> dict[str, Any]:
    actual = json.loads((output / "child-environment.json").read_bytes())["precision"]
    if any(actual[key] != value for key, value in selected.items()):
        raise RuntimeError("served precision mismatch")
    policy = actual["tf32"]
    if any(
        policy.get(key) is not allow_tf32
        for key in ("requested_allow_tf32", "cuda_matmul_allow_tf32", "cudnn_allow_tf32")
    ):
        raise RuntimeError("reference TF32 policy was not applied")
    return {**selected, "tf32": policy}


def reap_tree(process: subprocess.Popen[Any], seconds: float) -> dict[str, Any]:
    descendants = []
    with suppress(psutil.NoSuchProcess):
        descendants = psutil.Process(process.pid).children(recursive=True)
    forced = False
    try:
        process.wait(timeout=seconds)
    except subprocess.TimeoutExpired:
        forced = True
        for child in reversed(descendants):
            with suppress(psutil.NoSuchProcess):
                child.terminate()
        process.terminate()
        try:
            process.wait(timeout=seconds)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait(timeout=seconds)
    _, alive = psutil.wait_procs(descendants, timeout=seconds)
    for child in alive:
        with suppress(psutil.NoSuchProcess):
            child.kill()
    _, remaining = psutil.wait_procs(alive, timeout=seconds)
    if remaining:
        raise RuntimeError("owned descendants remain")
    return {
        "pid": process.pid,
        "exit_code": process.returncode,
        "forced": forced,
        "descendants_remaining": 0,
    }


@contextmanager
def owned_process(
    start: Callable[[], Any], stop: Callable[[], None], reap: Callable[[Any], Any]
) -> Iterator[Any]:
    """Always stop and reap even when readiness, inference or cancellation fails."""
    process = start()
    try:
        yield process
    finally:
        try:
            stop()
        finally:
            reap(process)


def environment(root: Path, source: Path, scratch: Path) -> dict[str, str]:
    env = os.environ.copy()
    for name in ("TEMP", "TMP", "TMPDIR"):
        env[name] = str(scratch)
    env.update(
        PYTHONPATH=str(source / "src"),
        PYTHONNOUSERSITE="1",
        PYTHONDONTWRITEBYTECODE="1",
        HF_HUB_OFFLINE="1",
        TRANSFORMERS_OFFLINE="1",
        HF_DATASETS_OFFLINE="1",
        HF_HOME=str(scratch / "hf"),
        XDG_CACHE_HOME=str(scratch / "cache"),
        PIP_CACHE_DIR=str(scratch / "pip"),
        TORCH_HOME=str(scratch / "torch"),
        HUGGINGFACE_HUB_CACHE=str(scratch / "hf/hub"),
        HF_HUB_DISABLE_TELEMETRY="1",
        DO_NOT_TRACK="1",
    )
    # Provider tokens/proxies are never used by this offline loopback operator.
    for name in (
        "HF_TOKEN",
        "HUGGING_FACE_HUB_TOKEN",
        "HTTP_PROXY",
        "HTTPS_PROXY",
        "ALL_PROXY",
        "CUDA_VISIBLE_DEVICES",
    ):
        env.pop(name, None)
    if not scratch.resolve().is_relative_to(root.resolve() / ".tmp"):
        raise RuntimeError("temporary directory escaped project root")
    return env


def request_embeddings(
    client: httpx.Client,
    family: str,
    identity: dict[str, Any],
    texts: Sequence[str],
    role: str,
    norm_tolerance: float,
) -> tuple[list[list[float]], float]:
    start = time.perf_counter()
    body: dict[str, Any] = {
        "model": identity["model"],
        "dimensions": identity["dimensions"],
        "encoding_format": "float",
    }
    if family == "qwen3_embedding":
        body["input"] = list(texts)
    else:
        body["messages"] = [
            [{"role": "user", "content": [{"type": "text", "text": text}]}] for text in texts
        ]
    response = client.post(
        "/v1/embeddings", json=body, headers={"X-Image-Correction-Input-Kind": f"{role}-v1"}
    )
    response.raise_for_status()
    if response.headers.get("X-Image-Correction-Input-Kind") != f"{role}-v1":
        raise RuntimeError("embedding role not acknowledged")
    raw = response.json()
    if raw.get("model") != identity["model"] or len(raw.get("data", [])) != len(texts):
        raise RuntimeError("embedding response identity or count mismatch")
    vectors = []
    for i, row in enumerate(raw["data"]):
        vector = row["embedding"]
        if (
            row["index"] != i
            or not isinstance(vector, list)
            or len(vector) != identity["dimensions"]
        ):
            raise RuntimeError("embedding response order or dimension mismatch")
        import math

        if any(type(v) not in (int, float) or not math.isfinite(v) for v in vector):
            raise RuntimeError("embedding response is not finite")
        if abs(sum(v * v for v in vector) - 1) > norm_tolerance:
            raise RuntimeError("embedding response is not unit norm")
        vectors.append(vector)
    return vectors, time.perf_counter() - start


def embed_all(
    client: httpx.Client,
    cfg: ComparisonConfig,
    identity: dict[str, Any],
    texts: Sequence[str],
    role: str,
    path: Path,
) -> list[list[float]]:
    vectors = []
    with path.open("x", encoding="utf-8") as stream:
        for offset in range(0, len(texts), cfg.batch_size):
            batch = texts[offset : offset + cfg.batch_size]
            result, seconds = request_embeddings(
                client, identity["family"], identity, batch, role, cfg.unit_norm_tolerance
            )
            for i, (text, vector) in enumerate(zip(batch, result, strict=True)):
                stream.write(
                    canonical_bytes(
                        {
                            "index": offset + i,
                            "role": role,
                            "text": text,
                            "vector": vector,
                            "request_seconds": seconds,
                        }
                    ).decode()
                    + "\n"
                )
            stream.flush()
            vectors.extend(result)
    return vectors


def evaluate(
    client: httpx.Client,
    cfg: ComparisonConfig,
    identity: dict[str, Any],
    records: list[Record],
    queries: list[Any],
    form: str,
    arm: str,
    output: Path,
    index: dict[str, Any],
) -> list[dict[str, Any]]:
    texts = [r.text(form) for r in records]
    if arm == "titled":
        texts = [f"{r.title} | text: {text}" for r, text in zip(records, texts, strict=True)]
    prior = None
    first_rows = []
    drift = 0.0
    for pass_index in range(cfg.embedding_passes):
        docs = embed_all(
            client, cfg, identity, texts, "document", output / f"documents-{pass_index}.jsonl"
        )
        vectors = embed_all(
            client,
            cfg,
            identity,
            [q.text for q in queries],
            "query",
            output / f"queries-{pass_index}.jsonl",
        )
        rows = score_rows(records, queries, docs, vectors, cfg.k_values)
        write_json(output / f"matrix-{pass_index}.json", rows)
        if prior is None:
            first_rows = rows
            prior = rows
        else:
            drift = max(
                abs(row["scores"][key] - old["scores"][key])
                for row, old in zip(rows, prior, strict=True)
                for key in row["scores"]
            )
        if identity["family"] == "embeddinggemma2" and pass_index == 0:
            for dimension in cfg.gemma_mrl_dimensions:
                # cosine renormalises the stored prefix; no extra model inference.
                mrl_rows = score_rows(
                    records,
                    queries,
                    [v[:dimension] for v in docs],
                    [v[:dimension] for v in vectors],
                    cfg.k_values,
                )
                write_json(
                    output / f"mrl-{dimension}.json",
                    {
                        "rows": mrl_rows,
                        "ranking": ranking_metrics(mrl_rows, cfg.k_values),
                        "source": "stored native vectors, prefix then cosine renormalisation",
                    },
                )
    calibration = calibrate(first_rows, cfg.calibration)
    diagnostics = lexical_diagnostics(
        records,
        texts,
        first_rows,
        candidate_limit=index["candidate_limit"],
        lexical_weight=index["lexical_weight"],
        dense_weight=index["dense_weight"],
        threshold=calibration["fit"]["threshold"],
    )
    write_json(output / "lexical.json", diagnostics)
    positives = {r["query"]["id"] for r in first_rows if r["query"]["label"] == "positive"}
    fused_rr = [d["fused_rr"] for d in diagnostics if d["query_id"] in positives]
    fused_positive = [d for d in diagnostics if d["query_id"] in positives]
    write_json(
        output / "summary.json",
        {
            "identity": identity,
            "form": form,
            "arm": arm,
            "ranking": ranking_metrics(first_rows, cfg.k_values),
            "separation": separation(first_rows),
            "calibration": calibration,
            "fixed_far_diagnostics": fixed_far_diagnostics(first_rows, cfg.calibration),
            "ranking_bootstrap": bootstrap_ranking(first_rows, cfg.k_values, cfg.calibration),
            "max_repeat_cosine_drift": drift,
            "fused_mrr": sum(fused_rr) / len(fused_rr),
            "fused_recall": {
                str(k): sum(d["fused_recall"][str(k)] for d in fused_positive) / len(fused_positive)
                for k in cfg.k_values
            },
            "fused_ndcg10": sum(d["fused_ndcg10"] for d in fused_positive) / len(fused_positive),
            "lexical_rescue_count": sum(d["lexical_rescue"] for d in diagnostics),
            "slices": {
                name: {
                    value: ranking_metrics(
                        [r for r in first_rows if r["query"][name] == value], cfg.k_values
                    )
                    for value in sorted({r["query"][name] for r in first_rows})
                }
                for name in ("category", "phrasing")
            },
        },
    )
    return first_rows


def latency(
    client: httpx.Client,
    cfg: ComparisonConfig,
    identity: dict[str, Any],
    texts: list[str],
    output: Path,
) -> None:
    for _ in range(cfg.warmup_count):
        request_embeddings(
            client, identity["family"], identity, texts[:1], "query", cfg.unit_norm_tolerance
        )
    trials: list[dict[str, Any]] = []
    with ThreadPoolExecutor(max_workers=cfg.concurrency) as pool:
        for batch_size in cfg.latency_batch_sizes:
            for mode in ("single", "concurrent"):
                for repeat in range(cfg.latency_repetitions):
                    callers = 1 if mode == "single" else cfg.concurrency
                    barrier = threading.Barrier(callers)

                    def call(gate: threading.Barrier = barrier, size: int = batch_size) -> float:
                        gate.wait(timeout=cfg.request_seconds)
                        batch = [texts[i % len(texts)] for i in range(size)]
                        return request_embeddings(
                            client,
                            identity["family"],
                            identity,
                            batch,
                            "query",
                            cfg.unit_norm_tolerance,
                        )[1]

                    started = time.perf_counter()
                    futures = [pool.submit(call) for _ in range(callers)]
                    durations = [f.result() for f in futures]
                    trials.append(
                        {
                            "mode": mode,
                            "batch_inputs": batch_size,
                            "repeat": repeat,
                            "caller_seconds": durations,
                            "group_seconds": time.perf_counter() - started,
                        }
                    )
    write_json(
        output / "latency.json",
        {
            "raw_trials": trials,
            "scope": "HTTP latency with load/queue waits; unload can finish after reply",
            "warm_latency": "not_run: queue-drain unload required; no warm pool approved",
            "groups": {
                f"{mode}/{batch}": distribution(
                    [
                        v
                        for t in trials
                        if t["mode"] == mode and t["batch_inputs"] == batch
                        for v in t["caller_seconds"]
                    ]
                )
                for mode in ("single", "concurrent")
                for batch in cfg.latency_batch_sizes
            },
        },
    )


async def child(args: argparse.Namespace) -> None:
    output = resolve_project_path(
        args.root, args.output, approved_directories={"runs"}, require_exists=True
    )
    if not output.is_relative_to(args.root.resolve() / "runs/r3-e3"):
        raise RuntimeError("child evidence must stay under runs/r3-e3")
    args.failure_dir = output / "child"
    with failure_scope(args.failure_dir, "child"):
        await _child(args)


async def _child(args: argparse.Namespace) -> None:
    import uvicorn

    # This shared CLI entry keeps provider imports inside their selected handlers.
    from image_correction.cli import _require_embedding_environment
    from image_correction.cli import main as project_main
    from image_correction.config import load_runtime_settings
    from image_correction.embedding_gemma2_artifacts import load_embeddinggemma2_prompts
    from image_correction.embedding_server import compose_managed_embedding_service
    from image_correction.host_service_set import validate_host_service_set

    source, output = args.source.resolve(), args.output.resolve()
    assert_origin(source / "src")
    frozen = json.loads((args.run / "source.json").read_text(encoding="utf-8"))
    if (
        source_hashes(source) != frozen["files"]
        or hashlib.sha256(Path(__file__).read_bytes()).hexdigest() != frozen["script_sha256"]
    ):
        raise RuntimeError("source changed after run freeze")
    verify_tracked_inputs(args.root, source, args.run)
    profile_binding = json.loads((output / "profile-sha256.json").read_bytes())
    profile_relative = args.profile.relative_to(args.root).as_posix()
    if profile_binding["config_path"] != profile_relative:
        raise TrackedInputError(profile_relative, "profile_binding_mismatch")
    profile_bytes = verified_buffer(
        args.root, args.profile, profile_binding["sha256"], profile_relative
    )
    resolved = load_runtime_settings(args.profile, args.root, config_bytes=profile_bytes)
    _require_embedding_environment(resolved)
    assert resolved.settings.knowledge is not None
    binding = resolved.settings.knowledge.embedding.manifest_binding
    relative = embedding_manifest_inputs()[resolved.settings.knowledge.embedding.family]
    frozen_input = json.loads((args.run / "tracked-inputs.json").read_bytes())[relative]
    expected = TrackedInputBinding(path=frozen_input["staged_path"], sha256=frozen_input["sha256"])
    if binding != expected:
        raise TrackedInputError(relative, "profile_binding_mismatch")
    if project_main(
        ["embedding-bootstrap", "--project-root", str(args.root), "--config", str(args.profile)],
        config_bytes=profile_bytes,
    ):
        raise RuntimeError("offline embedding bootstrap failed")
    validate_host_service_set(resolved, "embedding")
    import torch

    assert resolved.settings.knowledge is not None
    assert resolved.settings.knowledge.embedding.device_ids is not None
    device = resolved.settings.knowledge.embedding.device_ids[0]
    policy = getattr(args, "allow_tf32", None)
    precision = {
        "device": "cpu" if device == "cpu" else "cuda",
        "device_ids": list(resolved.settings.knowledge.embedding.device_ids),
        "dtype": resolved.settings.knowledge.embedding.dtype,
        "tf32": tf32_policy(torch, None if policy is None else policy == "true"),
    }
    gpu_index = prepare_allocator_stats(torch, device)
    prompt_loader = None
    if args.arm == "titled":

        def titled(settings: Any) -> Any:
            prompts = load_embeddinggemma2_prompts(settings)
            # Artifact-bound grammar; refuse any different verified Document template.
            if prompts.document != "title: none | text: ":
                raise RuntimeError("titled arm template is not the reviewed Document prompt")
            return replace(prompts, document="title: ")

        prompt_loader = titled
    composition = compose_managed_embedding_service(resolved, prompt_loader=prompt_loader)
    try:
        api = composition.api_settings
        runtime = uvicorn.Server(
            uvicorn.Config(
                composition.app,
                host=cast(str, api.bind_host),
                port=cast(int, api.port),
                workers=api.server_workers,
                backlog=cast(int, api.server_backlog),
                limit_concurrency=cast(int, api.max_concurrent_requests) + 1,
                timeout_keep_alive=cast(int, api.keep_alive_timeout_seconds),
                timeout_graceful_shutdown=api.server_graceful_shutdown_seconds,
                access_log=False,
                server_header=False,
                ws="none",
                **composition.security.uvicorn_kwargs(),
            )
        )
        write_json(
            output / "child-environment.json",
            {
                "pid": os.getpid(),
                "python": sys.version,
                "executable": sys.executable,
                "prefix": sys.prefix,
                "import_origin": image_correction.__file__,
                "precision": precision,
                "versions": {
                    name: importlib.metadata.version(name)
                    for name in ("torch", "transformers", "httpx", "pydantic", "uvicorn")
                },
            },
        )
        serving = asyncio.create_task(runtime.serve())
        try:
            while not serving.done():
                if args.stop.exists():
                    runtime.should_exit = True
                await asyncio.sleep(args.poll)
            await serving
        finally:
            runtime.should_exit = True
            if not serving.done():
                serving.cancel()
                with suppress(asyncio.CancelledError):
                    await serving
    finally:
        await composition.service.close()
        write_json(output / "child-lifecycle.json", asdict(composition.service.snapshot()))
        write_json(
            output / "allocator-peaks.json",
            {
                "device": device,
                "peak_allocated_bytes": torch.cuda.max_memory_allocated(gpu_index)
                if gpu_index is not None
                else None,
                "peak_reserved_bytes": torch.cuda.max_memory_reserved(gpu_index)
                if gpu_index is not None
                else None,
                "scope": "child allocator, reset before requests; separate from board samples",
            },
        )


def overlay(
    profile: Path | bytes,
    root: Path,
    owned: Any,
    cfg: ComparisonConfig,
    backend: Any,
    candidate: bool,
    cpu: bool,
    *,
    reference: bool = False,
) -> dict[str, Any]:
    raw: dict[str, Any] = yaml.safe_load(
        profile if isinstance(profile, bytes) else profile.read_bytes()
    )
    if raw["knowledge"]["embedding"]["family"] != backend.family:
        raise RuntimeError("profile family mismatch")
    raw["loopback_test_security"] = {
        "mode": "temporary_credentials_v1",
        "credential_project_root": owned.run.relative_to(root).as_posix(),
    }
    raw["model_setup"].update(
        download_missing=False, allow_network=False, inference_local_only=True, hf_token_file=None
    )
    embedding = raw["knowledge"]["embedding"]
    if embedding["unload_when_idle"] is not True or embedding["idle_timeout_seconds"] != 0.0:
        raise RuntimeError("profile requests unapproved warm residency")
    if embedding["device_ids"] != ["CUDA0"] or embedding["worker_count"] != 1:
        raise RuntimeError("this laptop comparison requires one worker on CUDA0")
    if (
        cfg.batch_size > embedding["max_batch_inputs"]
        or max(cfg.latency_batch_sizes) > embedding["max_batch_inputs"]
    ):
        raise RuntimeError("evaluation batch exceeds service capacity")
    if cfg.concurrency > embedding["max_concurrent_requests"]:
        raise RuntimeError("evaluation concurrency exceeds service capacity")
    if candidate:
        embedding["instruction"] = cfg.qwen_candidate_instruction
    if cpu or reference:
        embedding["dtype"] = cfg.reference.dtype
    if cpu:
        # CPU admission forbids device VRAM; never inherit a GPU profile reservation.
        embedding.update(device_ids=["cpu"], gpu_sharing=None, max_vram_bytes_per_worker=0)
    else:
        embedding["gpu_sharing"] = {
            "mode": "host_lease",
            "lease_directory": (owned.run / "leases").relative_to(root).as_posix(),
            "lease_timeout_seconds": cfg.lease_seconds,
            "host_service_set": None,
        }
    cache = resolve_project_path(root, cfg.cache_parent, approved_directories={".cache"})
    embedding.update(cache_path=str(cache / owned.run.name), temp_path=str(owned.run / "temp"))
    raw["paths"].update(
        temp_root=str(owned.run),
        output_root=str(root / "runs"),
    )
    api = raw["knowledge"]["embedding_service"]
    api.update(
        bind_host="127.0.0.1",
        port=backend.port,
        allow_remote_bind=False,
        proxy_headers_enabled=False,
        access_log_enabled=False,
        inbound_api_key_file=".secrets/embedding.api-key",
        tls={
            "mode": "service",
            "certificate_file": ".secrets/embedding.crt",
            "private_key_file": ".secrets/embedding.key",
            "trusted_proxy_addresses": [],
        },
    )
    return raw


def run_variant(
    root: Path,
    source: Path,
    run: Path,
    cfg: ComparisonConfig,
    paths: dict[str, Path],
    backend: Any,
    arm: str,
    candidate: bool,
    cpu: bool,
    *,
    frozen_inputs: Mapping[str, bytes] | None = None,
    reference: bool = False,
) -> dict[str, Any]:
    from image_correction.b3_cluster_smoke import OwnedScratch, generate_material
    from image_correction.cli import main as project_main
    from image_correction.config import load_runtime_settings

    name = (
        backend.family
        + "-"
        + arm
        + ("-candidate" if candidate else "-current")
        + (
            f"-reference-{cfg.reference.precision_name}"
            if reference
            else f"-cpu-{cfg.reference.dtype}"
            if cpu
            else "-gpu"
        )
    )
    # Establish support and frozen input authority before deriving a precision name.
    # A refused preflight has no measured precision and retains its generic location.
    with failure_scope(run / name, "parent_variant"):
        require_removal_support(file_owner())
        inputs = (
            frozen_inputs if frozen_inputs is not None else verify_tracked_inputs(root, source, run)
        )
        base_bytes = inputs[paths[backend.family + "_profile"].relative_to(source).as_posix()]
        if not (reference or cpu):
            dtype = yaml.safe_load(base_bytes)["knowledge"]["embedding"]["dtype"]
            if dtype not in ("float32", "float16", "bfloat16"):
                raise RuntimeError("profile precision invalid")
            name = name.removesuffix("-gpu") + f"-cuda-{dtype}"
    output = run / name
    output.mkdir(exist_ok=False)
    with failure_scope(output, "parent_variant"):
        dataset_bytes = inputs[paths["dataset"].relative_to(source).as_posix()]
        sanity_bytes = inputs[paths["sanity_dataset"].relative_to(source).as_posix()]
        baseline = gpu_sample(cfg.resource_probe_seconds)
        write_json(output / "baseline.json", baseline)
        if any(b["used_mib"] > cfg.baseline_max_mib for b in baseline["boards"]):
            raise RuntimeError("GPU baseline exceeds configured admission bound")
        if baseline["compute_processes_csv"].strip():
            raise RuntimeError("existing compute process: do not start another heavy model")
        if not port_free(backend.port):
            raise RuntimeError("embedding port already owned")
        owned = OwnedScratch.create(root)
        results: dict[str, Any] = {}
        samples = []
        sampling_errors = []
        stop_sampling = threading.Event()
        cleanup: dict[str, Any] = {
            "process_start_attempted": False,
            "process_started": False,
            "processes_closed": False,
        }
        pid: int | None = None

        def sample() -> None:
            try:
                with (output / "resource-samples.jsonl").open("x", encoding="utf-8") as stream:
                    while not stop_sampling.is_set():
                        value = gpu_sample(cfg.resource_probe_seconds)
                        if pid is not None:
                            with suppress(psutil.NoSuchProcess):
                                value["child_rss_bytes"] = psutil.Process(pid).memory_info().rss
                        samples.append(value)
                        stream.write(canonical_bytes(value).decode() + "\n")
                        stream.flush()
                        stop_sampling.wait(cfg.sample_seconds)
            except Exception as error:
                sampling_errors.append(type(error).__name__)

        sampler = threading.Thread(target=sample, name="e3-board-sampler")
        sampler_started = False
        with ExitStack() as profile_stack:
            try:
                owned.add_tree(paths["cache_parent"] / owned.run.name)
                generate_material(owned, "127.0.0.1")
                base_output = output / "base"
                base_output.mkdir(exist_ok=False)
                profile_stack.enter_context(
                    variant_profile(
                        root,
                        run,
                        base_output,
                        name + "-base",
                        base_bytes,
                    )
                )
                raw = overlay(
                    base_bytes, root, owned, cfg, backend, candidate, cpu, reference=reference
                )
                frozen = json.loads((run / "tracked-inputs.json").read_bytes())[
                    embedding_manifest_inputs()[backend.family]
                ]
                raw["knowledge"]["embedding"]["manifest_binding"] = {
                    "path": frozen["staged_path"],
                    "sha256": frozen["sha256"],
                }
                profile_bytes = yaml.safe_dump(raw, sort_keys=False).encode("utf-8")
                profile = profile_stack.enter_context(
                    variant_profile(root, run, output, name, profile_bytes)
                )
                load_runtime_settings(profile, root, config_bytes=profile_bytes)
                # doctor is intentionally canonical-.venv-only; parent owns that preflight.
                if project_main(
                    ["doctor", "--project-root", str(root), "--config", str(profile)],
                    config_bytes=profile_bytes,
                ):
                    raise RuntimeError("doctor failed")
                owned.add_tree(paths["temp_parent"] / name.replace("_", "-"))
                temp = paths["temp_parent"] / name.replace("_", "-")
                env = environment(root, source, temp)
                if cpu:
                    env["CUDA_VISIBLE_DEVICES"] = "-1"
                sentinel = owned.run / "stop"
                command = [
                    str(paths[backend.family + "_interpreter"]),
                    str(Path(__file__).resolve()),
                    "--child",
                    "--root",
                    str(root),
                    "--source",
                    str(source),
                    "--run",
                    str(run),
                    "--output",
                    str(output),
                    "--profile",
                    str(profile),
                    "--arm",
                    arm,
                    "--stop",
                    str(sentinel),
                    "--poll",
                    str(cfg.poll_seconds),
                ]
                if reference or cpu:
                    # The E3 profile owns this choice; services outside E3 are unaffected.
                    command.extend(["--allow-tf32", str(cfg.reference.allow_tf32).lower()])
                    env.pop("TORCH_ALLOW_TF32_CUBLAS_OVERRIDE", None)
                write_json(output / "command.json", command)
                sampler.start()
                sampler_started = True

                def reap(process: Any) -> None:
                    try:
                        evidence = reap_tree(process, cfg.shutdown_seconds)
                        if evidence.get("descendants_remaining") != 0:
                            raise RuntimeError("owned process closure evidence missing")
                        cleanup.update(evidence)
                        cleanup["processes_closed"] = True
                    except BaseException as error:
                        cleanup["process_closure_error_class"] = type(error).__name__
                        raise

                def start_process() -> Any:
                    # A constructor exception can leave launch ownership uncertain.
                    cleanup["process_start_attempted"] = True
                    try:
                        process = subprocess.Popen(
                            command, cwd=root, env=env, stdout=log, stderr=log
                        )
                    except BaseException as error:
                        cleanup["process_start_error_class"] = type(error).__name__
                        raise
                    cleanup["process_started"] = True
                    cleanup["pid"] = process.pid
                    return process

                start = time.perf_counter()
                with (
                    (output / "server.log").open("xb") as log,
                    owned_process(
                        start_process,
                        lambda: sentinel.touch(exist_ok=False),
                        reap,
                    ) as process,
                ):
                    pid = process.pid
                    tls = ssl.create_default_context(cafile=str(owned.run / "ca.pem"))
                    with httpx.Client(
                        base_url=f"https://127.0.0.1:{backend.port}",
                        verify=tls,
                        trust_env=False,
                        follow_redirects=False,
                        timeout=cfg.request_seconds,
                        headers={"Authorization": "Bearer " + owned.tokens["embedding"]},
                    ) as client:
                        deadline = time.monotonic() + cfg.startup_seconds
                        while True:
                            if process.poll() is not None:
                                raise RuntimeError("child exited before ready")
                            try:
                                info = client.get("/v1/service-info", timeout=cfg.poll_seconds)
                                info.raise_for_status()
                                break
                            except httpx.TransportError:
                                if time.monotonic() >= deadline:
                                    raise RuntimeError("service readiness timeout") from None
                                time.sleep(cfg.poll_seconds)
                        identity = EmbeddingRunIdentity.from_service_info(info.json()).model_dump(
                            mode="json"
                        )
                        if identity["family"] != backend.family:
                            raise RuntimeError("served family mismatch")
                        selected = raw["knowledge"]["embedding"]
                        if identity["dtype"] != selected["dtype"]:
                            raise RuntimeError("served precision mismatch")
                        precision: dict[str, Any] = {
                            "device": "cpu" if cpu else "cuda",
                            "device_ids": selected["device_ids"],
                            "dtype": identity["dtype"],
                        }
                        if reference or cpu:
                            precision = reference_precision_evidence(
                                output, precision, cfg.reference.allow_tf32
                            )
                        results["precision"] = precision
                        write_json(output / "precision.json", precision)
                        write_json(output / "service-info.json", info.json())
                        startup = time.perf_counter() - start
                        _, first_request = request_embeddings(
                            client,
                            backend.family,
                            identity,
                            ["startup probe"],
                            "query",
                            cfg.unit_norm_tolerance,
                        )
                        write_json(
                            output / "startup.json",
                            {
                                "http_ready_seconds": startup,
                                "first_embedding_request_seconds": first_request,
                                "total_first_embedding_seconds": time.perf_counter() - start,
                                "model_loading": (
                                    "lazy; first embedding includes model startup and request"
                                ),
                            },
                        )
                        records, queries = load_dataset(dataset_bytes)
                        if cfg.query_limit < len(queries):
                            raise RuntimeError("full N059 evaluation needs all 296 queries")
                        for form in cfg.text_forms:
                            directory = output / form
                            directory.mkdir(exist_ok=False)
                            results[form] = evaluate(
                                client,
                                cfg,
                                identity,
                                records,
                                queries,
                                form,
                                arm,
                                directory,
                                raw["knowledge"]["index"],
                            )
                        if arm == "baseline":
                            smoke_records, smoke_queries = load_dataset(sanity_bytes)
                            smoke_docs = embed_all(
                                client,
                                cfg,
                                identity,
                                [r.description for r in smoke_records],
                                "document",
                                output / "smoke-documents.jsonl",
                            )
                            smoke_vectors = embed_all(
                                client,
                                cfg,
                                identity,
                                [q.text for q in smoke_queries],
                                "query",
                                output / "smoke-queries.jsonl",
                            )
                            smoke = score_rows(
                                smoke_records,
                                smoke_queries,
                                smoke_docs,
                                smoke_vectors,
                                cfg.k_values,
                            )
                            write_json(
                                output / "sanity.json",
                                {
                                    "scope": "verbatim four-case pilot, baseline Document prefix",
                                    "rows": smoke,
                                    "ranking": ranking_metrics(smoke, cfg.k_values),
                                    "paired_positive_above_negative": [
                                        r["s_true"] > r["s_near"] for r in smoke
                                    ],
                                },
                            )
                        else:
                            write_json(
                                output / "sanity.json",
                                {
                                    "status": "not_run: smoke has no titles; see baseline pilot",
                                },
                            )
                        latency(client, cfg, identity, [q.text for q in queries], output)
            finally:
                first = sys.exception()
                finalizer_errors: list[BaseException] = []
                try:
                    stop_sampling.set()
                    if sampler_started:
                        sampler.join(timeout=2 * cfg.resource_probe_seconds + cfg.sample_seconds)
                        if sampler.is_alive():
                            raise RuntimeError("resource sampler did not stop")
                    deadline = time.monotonic() + cfg.shutdown_seconds
                    while True:
                        after = gpu_sample(cfg.resource_probe_seconds)
                        returned = all(
                            b["used_mib"] <= old["used_mib"] + cfg.return_tolerance_mib
                            for b, old in zip(after["boards"], baseline["boards"], strict=True)
                        )
                        free = port_free(backend.port)
                        if (returned and free) or time.monotonic() >= deadline:
                            break
                        time.sleep(cfg.poll_seconds)
                    write_json(output / "after.json", after)
                    cleanup.update(
                        port_free=free,
                        vram_returned=returned,
                        sampled_peak_mib={
                            str(b["index"]): max(
                                [b["used_mib"], *[s["boards"][i]["used_mib"] for s in samples]]
                            )
                            for i, b in enumerate(baseline["boards"])
                        },
                        sampler_errors=sampling_errors,
                    )
                    if (
                        not returned
                        or not free
                        or sampling_errors
                        or cleanup.get("forced")
                        or cleanup.get("exit_code", 0) != 0
                        or (sampler_started and not samples)
                    ):
                        raise RuntimeError("resource-return or graceful-lifecycle gate failed")
                except BaseException as error:
                    finalizer_errors.append(error)
                try:
                    # Decision 170b: these are run-private, identity-checked B3
                    # trees. Concurrent same-user renames inside .tmp during a
                    # run are out of scope; shared published names still require
                    # the ownership-bound file adapter above.
                    if not cleanup["process_start_attempted"] or cleanup["processes_closed"]:
                        cleanup["scratch_removed_bytes"] = owned.remove()
                    else:
                        cleanup["scratch_removed_bytes"] = 0  # No removal was attempted.
                        cleanup["scratch_retained"] = [
                            {
                                "path": tree.relative_to(root).as_posix(),
                                "reason": "owned_process_closure_unconfirmed",
                            }
                            for tree in owned.trees
                        ]
                except BaseException as error:
                    finalizer_errors.append(error)
                    cleanup["scratch_retained"] = [
                        {
                            "path": tree.relative_to(root).as_posix(),
                            "reason": "scratch_cleanup_failed",
                        }
                        for tree in owned.trees
                    ]
                try:
                    write_json(output / "cleanup.json", cleanup)
                except BaseException as error:
                    finalizer_errors.append(error)
                if finalizer_errors:
                    if first is not None:
                        append_cleanup_errors(first, finalizer_errors)
                    else:
                        append_cleanup_errors(finalizer_errors[0], finalizer_errors[1:])
                        raise finalizer_errors[0]
        lifecycle = json.loads((output / "child-lifecycle.json").read_text(encoding="utf-8"))
        if not lifecycle["closed"] or lifecycle["worker_count"] or lifecycle["cleanup_error_code"]:
            raise RuntimeError("child lifecycle closure not proven")
        if lifecycle["max_observed_batch_requests"] < 2:
            raise RuntimeError("micro-batched concurrent execution not observed")
        return results


def cooldown(cfg: ComparisonConfig, run_dir: Path, number: int) -> None:
    write_json(
        run_dir / f"cooldown-{number}-start.json",
        {
            "utc": datetime.now(UTC).isoformat(),
            "seconds": cfg.cooldown_seconds,
        },
    )
    deadline = time.monotonic() + cfg.cooldown_seconds
    while time.monotonic() < deadline:
        print("E3 cooldown in progress", flush=True)
        time.sleep(min(30.0, max(0.0, deadline - time.monotonic())))
    write_json(run_dir / f"cooldown-{number}-end.json", {"utc": datetime.now(UTC).isoformat()})


def measure_variants(
    root: Path,
    source: Path,
    run_dir: Path,
    cfg: ComparisonConfig,
    paths: dict[str, Path],
    inputs: Mapping[str, bytes],
) -> tuple[dict[str, Any], dict[str, Any]]:
    """Run all selected variants through the same admission and closure boundary."""
    results: dict[str, Any] = {}

    def measure(label: str, backend: Any, arm: str, candidate: bool, reference: bool) -> str:
        value = run_variant(
            root,
            source,
            run_dir,
            cfg,
            paths,
            backend,
            arm,
            candidate,
            reference and cfg.reference.device == "cpu",
            frozen_inputs=inputs,
            reference=reference,
        )
        precision = value["precision"]
        precision_name = (
            reference_precision_name(
                precision["device"], precision["dtype"], precision["tf32"]["cuda_matmul_allow_tf32"]
            )
            if reference
            else f"{precision['device']}-{precision['dtype']}"
        )
        key = f"{label}-{precision_name}"
        results[key] = value
        return key

    qwen, gemma = cfg.backends
    qwen_key = measure("qwen-current", qwen, "baseline", False, False)
    cooldown(cfg, run_dir, 1)
    measure("qwen-candidate", qwen, "baseline", True, False)
    gemma_keys = []
    for index, arm in enumerate(cfg.gemma_arms):
        cooldown(cfg, run_dir, index + 2)
        gemma_keys.append(measure(f"gemma-{arm}", gemma, arm, False, False))
    if cfg.reference.enabled:
        if cfg.reference.device == "cuda":
            cooldown(cfg, run_dir, len(cfg.gemma_arms) + 2)
        reference_key = measure("gemma-reference", gemma, "baseline", False, True)
        if reference_key != cfg.reference.result_key:
            raise RuntimeError("served precision mismatch")
    paired: dict[str, Any] = {}
    baseline = results[gemma_keys[0]]
    for form in cfg.text_forms:
        a, b = results[qwen_key][form], baseline[form]
        paired[form] = {
            "qwen_minus_gemma": bootstrap_ranking(a, cfg.k_values, cfg.calibration, b),
        }
        if cfg.reference.enabled:
            paired[form][
                f"gemma-{baseline['precision']['dtype']}-vs-"
                f"{cfg.reference.precision_name}-max-cosine-drift"
            ] = max(
                abs(r["scores"][key] - other["scores"][key])
                for r, other in zip(b, results[reference_key][form], strict=True)
                for key in r["scores"]
            )
        else:
            paired[form]["reference_drift"] = "not_run: reference disabled by configuration"
    return results, paired


def run(args: argparse.Namespace) -> Path:
    require_removal_support(file_owner())
    root = args.root.resolve(strict=True)
    if root != Path.cwd().resolve():
        raise RuntimeError("run from the canonical project root")
    cfg_path = resolve_project_path(root, args.config)
    parts = cfg_path.relative_to(root).parts
    config_relative = Path(*parts[parts.index("configs") :]).as_posix()
    TrackedInputBinding.validate_path(config_relative)
    try:
        resolve_project_path(root, cfg_path, require_exists=True)
        config_bytes = cfg_path.read_bytes()
        cfg = ComparisonConfig.model_validate(yaml.safe_load(config_bytes))
    except (OSError, ValueError, yaml.YAMLError) as error:
        raise TrackedInputError(config_relative, type(error).__name__) from error
    paths = cfg.resolve_paths(root)
    source = paths["source_root"]
    assert_origin(source / "src")
    if Path(sys.prefix).resolve() != root / ".venv":
        raise RuntimeError("comparison parent requires canonical .venv")
    identifier = datetime.now(UTC).strftime("%Y%m%dT%H%M%S.%fZ")
    run_dir = paths["output_parent"] / identifier
    # First write is canonical evidence. Never launch anything if this is denied.
    run_dir.mkdir(parents=True, exist_ok=False)
    args.failure_dir = run_dir
    try:
        with failure_scope(run_dir, "parent_run"), ExitStack() as input_stack:
            source_commit = subprocess.run(
                ["git", "rev-parse", "HEAD"],
                cwd=source,
                check=True,
                capture_output=True,
                text=True,
                timeout=cfg.resource_probe_seconds,
            ).stdout.strip()
            write_json(
                run_dir / "source.json",
                {
                    "commit": source_commit,
                    "files": source_hashes(source),
                    "script_sha256": hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
                },
            )
            input_stack.enter_context(
                tracked_inputs(
                    root,
                    source,
                    run_dir,
                    [
                        cfg_path,
                        *[paths[n] for n in ("dataset", "dataset_manifest", "sanity_dataset")],
                        *[paths[b.family + "_profile"] for b in cfg.backends],
                    ],
                    cfg.resource_probe_seconds,
                    source_commit,
                    {config_relative: config_bytes},
                )
            )
            inputs = verify_tracked_inputs(root, source, run_dir)
            cfg = ComparisonConfig.model_validate(yaml.safe_load(inputs[config_relative]))
            write_json(run_dir / "configuration.json", cfg.model_dump())
            verify_dataset_manifest(
                inputs[paths["dataset_manifest"].relative_to(source).as_posix()],
                inputs[paths["dataset"].relative_to(source).as_posix()],
            )
            for name in ("dataset", "dataset_manifest", "sanity_dataset"):
                (run_dir / paths[name].name).write_bytes(
                    inputs[paths[name].relative_to(source).as_posix()]
                )
            results: dict[str, Any] = {}
            try:
                results, paired = measure_variants(root, source, run_dir, cfg, paths, inputs)
                write_json(run_dir / "paired-summary.json", paired)
                write_json(
                    run_dir / "result.json",
                    {
                        "status": "measured",
                        "variants": {key: value["precision"] for key, value in results.items()},
                        "classes": ["gpu_live", "performance", "quality_review"],
                        "text_to_image": "not_run: A4 rendered references absent",
                        "default_switch": "user decision only",
                    },
                )
            except BaseException as error:
                write_json(
                    run_dir / "result.json",
                    {
                        "status": "failed",
                        **failure_reason(error),
                        "remaining": "not_run",
                        "retry": "not_run",
                    },
                )
                raise
            return run_dir
    finally:
        with failure_scope(run_dir / "finalization", "parent_finalization"):
            write_json(
                run_dir / "evidence-hashes.json",
                {
                    p.relative_to(run_dir).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest()
                    for p in sorted(run_dir.rglob("*"))
                    if p.is_file()
                },
            )


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, required=True)
    parser.add_argument("--config", type=Path)
    parser.add_argument("--child", action="store_true")
    parser.add_argument("--source", type=Path)
    parser.add_argument("--run", type=Path)
    parser.add_argument("--output", type=Path)
    parser.add_argument("--profile", type=Path)
    parser.add_argument("--arm", choices=["baseline", "titled"])
    parser.add_argument("--stop", type=Path)
    parser.add_argument("--poll", type=float)
    parser.add_argument("--allow-tf32", choices=["true", "false"])
    args = parser.parse_args()
    try:
        if args.child:
            asyncio.run(child(args))
        else:
            print(run(args))
        return 0
    except BaseException as error:
        # A failed preflight may precede configured run creation. Persist only at cwd root.
        if not getattr(args, "failure_dir", None) and args.root.resolve() == Path.cwd().resolve():
            try:
                directory = resolve_project_path(
                    args.root,
                    Path("runs/r3-e3") / datetime.now(UTC).strftime("%Y%m%dT%H%M%S.%fZ"),
                    approved_directories={"runs"},
                )
                directory.mkdir(parents=True, exist_ok=False)
                with failure_scope(
                    directory, "child_preflight" if args.child else "parent_preflight"
                ):
                    raise error
            except BaseException as persistence_error:
                if persistence_error is not error:
                    cast(Any, error).e3_failure_write_error = type(persistence_error)
        # Preserve type and controlled reason only; never provider payloads/credentials.
        print(
            json.dumps(
                {
                    "status": "failed",
                    **failure_reason(error),
                }
            )
        )
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
