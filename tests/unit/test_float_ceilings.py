"""R3-CEILING-SWEEP commit A (decision 315): float settings keep a floor and a finite guard only.

A user or deployment choice is a validated profile value, never capped by a source constant. The
generic tests walk the pydantic field metadata of every float field whose ceiling was removed; the
sink tests prove that the wait cap (``wait_limits``) is the only platform limit left and that every
platform-limited sink receives its duration through it.
"""

from __future__ import annotations

import ast
import importlib
import math
import queue
import re
import socket
import sqlite3
import subprocess
import sys
import threading
import time
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Annotated, Any

import annotated_types
import pytest
from hypothesis import given
from hypothesis import strategies as st
from pydantic import TypeAdapter, ValidationError

from image_correction.wait_limits import (
    DATETIME_OFFSET_MAX_SECONDS,
    WAIT_PLATFORM_MAX_SECONDS,
    bounded_offset,
    bounded_wait,
    utc_deadline,
)

# (module, class, field): float fields whose upper bound was a deployment choice or an echo of one.
# Each keeps its floor and gains ``allow_inf_nan=False``; domain bounds (probabilities, fractions,
# cosines, documented provider ranges) are not in this table.
CEILING_FREE_FLOAT_FIELDS: tuple[tuple[str, str, str], ...] = (
    ("b3_cluster_smoke", "LauncherSettings", "gpu_probe_seconds"),
    ("b3_cluster_smoke", "LauncherSettings", "gpu_return_seconds"),
    ("b3_cluster_smoke", "LauncherSettings", "graceful_seconds"),
    ("b3_cluster_smoke", "LauncherSettings", "health_poll_seconds"),
    ("b3_cluster_smoke", "LauncherSettings", "jobs_seconds"),
    ("b3_cluster_smoke", "LauncherSettings", "kill_seconds"),
    ("b3_cluster_smoke", "LauncherSettings", "lease_timeout_seconds"),
    ("b3_cluster_smoke", "LauncherSettings", "observation_interval_seconds"),
    ("b3_cluster_smoke", "LauncherSettings", "observation_window_seconds"),
    ("b3_cluster_smoke", "LauncherSettings", "port_release_seconds"),
    ("b3_cluster_smoke", "LauncherSettings", "readiness_seconds"),
    ("b3_cluster_smoke", "LauncherSettings", "request_seconds"),
    ("b3_cluster_smoke", "LauncherSettings", "startup_seconds"),
    ("b3_cluster_smoke", "ProbeSettings", "deadline_seconds"),
    ("claude_settings", "ClaudeSettings", "request_timeout_seconds"),
    ("config", "AutomaticAddSettings", "max_aspect"),
    ("config", "AutomaticCountRemovalSettings", "request_timeout_seconds"),
    ("config", "CorrectionEditBatchingSettings", "pass_timeout_seconds"),
    ("config", "CorrectionReferenceKnowledgeSettings", "cancel_poll_interval_seconds"),
    ("config", "CorrectionReferenceKnowledgeSettings", "connect_timeout_seconds"),
    ("config", "CorrectionReferenceKnowledgeSettings", "read_timeout_seconds"),
    ("config", "CorrectionReferenceKnowledgeSettings", "retry_backoff_seconds"),
    ("config", "CorrectionReferenceKnowledgeSettings", "total_deadline_seconds"),
    ("config", "CorrectionReferenceMultipassSettings", "pass_timeout_seconds"),
    ("config", "CorrectionReferenceSettings", "retention_sweep_interval_seconds"),
    ("config", "CorrectionReferenceSettings", "use_lease_ttl_seconds"),
    ("config", "CorrectionServiceSettings", "auto_reference_retention_interval_seconds"),
    ("config", "CorrectionServiceSettings", "candidate_timeout_seconds"),
    ("config", "CorrectionServiceSettings", "cleanup_timeout_seconds"),
    ("config", "CorrectionServiceSettings", "job_timeout_seconds"),
    ("config", "CorrectionServiceSettings", "planning_timeout_seconds"),
    ("config", "CorrectionServiceSettings", "reference_timeout_seconds"),
    ("config", "CorrectionServiceSettings", "request_timeout_seconds"),
    ("config", "CorrectionServiceSettings", "support_timeout_seconds"),
    ("config", "CorrectionStoreSettings", "handoff_retry_backoff_seconds"),
    ("config", "DinoApiSettings", "cleanup_timeout_seconds"),
    ("config", "DinoSettings", "norm_epsilon"),
    ("config", "EditorPlacedSettings", "timeout_seconds"),
    ("config", "GeminiEditorSettings", "request_timeout_seconds"),
    ("config", "GenerationAdmissionSettings", "generator_busy_backoff_seconds"),
    ("config", "GenerationDinoClientSettings", "connect_timeout_seconds"),
    ("config", "GenerationDinoClientSettings", "read_timeout_seconds"),
    ("config", "GenerationDinoClientSettings", "retry_backoff_seconds"),
    ("config", "GenerationDinoClientSettings", "total_deadline_seconds"),
    ("config", "HttpQualificationSettings", "startup_timeout_seconds"),
    ("config", "HttpQualificationSettings", "teardown_timeout_seconds"),
    ("config", "KnowledgeApiSettings", "cleanup_timeout_seconds"),
    ("config", "KnowledgeApiSettings", "request_timeout_seconds"),
    ("config", "KnowledgeEmbeddingSettings", "backend_close_timeout_seconds"),
    ("config", "KnowledgeEmbeddingSettings", "batch_window_seconds"),
    ("config", "KnowledgeEmbeddingSettings", "request_timeout_seconds"),
    ("config", "KnowledgeImportSettings", "max_compression_ratio"),
    ("config", "KnowledgeIndexSettings", "build_timeout_seconds"),
    ("config", "KnowledgeIndexSettings", "sqlite_timeout_seconds"),
    ("config", "LocalEditorSettings", "guidance_scale"),
    ("config", "LocalEditorSettings", "request_deadline_seconds"),
    ("config", "LocalEditorSettings", "worker_kill_seconds"),
    ("config", "LocalEditorSettings", "worker_shutdown_seconds"),
    ("config", "LocalEditorSettings", "worker_startup_timeout_seconds"),
    ("config", "ManagedEmbeddingApiSettings", "cleanup_timeout_seconds"),
    ("config", "ManagedEmbeddingApiSettings", "request_timeout_seconds"),
    ("config", "ModelSetupSettings", "bootstrap_lock_timeout_seconds"),
    ("config", "ModelSetupSettings", "bootstrap_stale_lock_seconds"),
    ("config", "OpenAIImagesEditorSettings", "request_timeout_seconds"),
    ("config", "PlacementPlanningSettings", "max_instance_scale_ratio"),
    ("config", "PlacementPlanningSettings", "request_timeout_seconds"),
    ("config", "RequirementPlannerSettings", "cleanup_timeout_seconds"),
    ("config", "RequirementPlannerSettings", "request_timeout_seconds"),
    ("config", "SamCountRouteSettings", "concept_timeout_seconds"),
    ("config", "SamCountRouteSettings", "timeout_seconds"),
    ("config", "SegmentationSettings", "request_deadline_seconds"),
    ("config", "SegmentationSettings", "worker_kill_seconds"),
    ("config", "SegmentationSettings", "worker_shutdown_seconds"),
    ("config", "SegmentationSettings", "worker_startup_timeout_seconds"),
    ("config", "VerificationSettings", "timeout_seconds"),
    ("config", "VisionServiceSettings", "request_timeout_seconds"),
    ("config", "VisionSettings", "sampling_repetition_penalty"),
    ("config", "VisionSettings", "server_failure_cooldown_seconds"),
    ("config", "VisionStageOverrides", "sampling_repetition_penalty"),
    ("config", "VlmDiagnosticSettings", "request_timeout_seconds"),
    ("correction_api", "ReviewedCorrectionExecutionEnvelope", "timeout_seconds"),
    ("correction_jobs", "CorrectionStoreLimits", "handoff_retry_backoff_seconds"),
    ("editor_smoke", "QualificationCaseEvidence", "elapsed_seconds"),
    ("editor_smoke", "SdxlQualificationReport", "compatible_batch_shared_call_seconds"),
    ("flux2_smoke", "Flux2CaseEvidence", "elapsed_seconds"),
    ("gemini_editor", "GeminiEditorSettings", "timeout_seconds"),
    ("gemini_flash_lite_planner", "GeminiFlashLitePlannerSettings", "timeout_seconds"),
    ("gemini_smoke", "GeminiLiveQualificationReport", "provider_overlap_seconds"),
    ("generation_http_client", "GenerationHttpClientSettings", "connect_timeout_seconds"),
    ("generation_http_client", "GenerationHttpClientSettings", "read_timeout_seconds"),
    ("generation_http_client", "GenerationHttpClientSettings", "request_deadline_seconds"),
    ("generation_http_client", "GenerationHttpClientSettings", "retry_backoff_seconds"),
    ("generation_registry", "GeminiGeneratorSettings", "request_timeout_seconds"),
    ("generation_registry", "GeneratorBatchSettings", "seconds_per_call"),
    ("image_generation", "GenerationSettings", "max_cfg"),
    ("image_generation", "GenerationSettings", "min_cfg"),
    ("image_generation_client", "GenerationClientSettings", "request_timeout_seconds"),
    ("managed_embeddings", "ManagedEmbeddingSettings", "backend_close_timeout_seconds"),
    ("managed_embeddings", "ManagedEmbeddingSettings", "batch_window_seconds"),
    ("managed_embeddings", "ManagedEmbeddingSettings", "close_timeout_seconds"),
    ("managed_embeddings", "ManagedEmbeddingSettings", "request_timeout_seconds"),
    ("method_comparison", "ComparisonSpec", "latency_target_seconds"),
    ("preservation_metric", "PreservationMetricParameters", "max_registration_shift_px"),
    ("preservation_metric", "PreservationMetricParameters", "tile_delta_e_threshold"),
    ("preservation_metric", "PreservationMetricParameters", "tile_structure_threshold"),
    ("qwen21_qualification", "Qwen21CaseEvidence", "inference_seconds"),
    ("qwen21_qualification", "Qwen21CaseEvidence", "startup_seconds"),
    ("qwen21_qualification", "Qwen21CaseEvidence", "wall_seconds"),
    ("reference_retrieval", "HybridRetrievalSettings", "sqlite_timeout_seconds"),
    ("sam3_contracts", "SamRequest", "timeout_seconds"),
    ("visual_verifier", "VisualVerifierSettings", "timeout_seconds"),
    ("vlm_selection", "PromptEnhancementSettings", "call_timeout_seconds"),
    ("vlm_selection", "PromptEnhancementSettings", "deadline_margin_seconds"),
    ("vlm_selection", "PromptEnhancementSettings", "timeout_seconds"),
    ("wp8_contracts", "CancelProbeSettings", "cancel_after_running_seconds"),
    ("wp8_contracts", "ResourceSettings", "cancel_release_timeout_seconds"),
    ("wp8_contracts", "ResourceSettings", "cooldown_seconds"),
    ("wp8_contracts", "ResourceSettings", "local_http_timeout_seconds"),
    ("wp8_contracts", "ResourceSettings", "operator_command_timeout_seconds"),
    ("wp8_contracts", "ResourceSettings", "progress_poll_interval_seconds"),
    ("wp8_contracts", "ResourceSettings", "release_poll_interval_seconds"),
    ("wp8_contracts", "ResourceSettings", "resource_poll_interval_seconds"),
    ("wp8_contracts", "ResourceSettings", "resource_probe_timeout_seconds"),
    ("wp8_contracts", "ResourceSettings", "resource_wait_timeout_seconds"),
    ("wp8_contracts", "ResourceSettings", "service_readiness_timeout_seconds"),
    ("wp8_contracts", "ResourceSettings", "service_stop_timeout_seconds"),
)

_IDS = [f"{cls}.{field}" for _, cls, field in CEILING_FREE_FLOAT_FIELDS]


def _field(module: str, cls: str, field: str) -> tuple[TypeAdapter[Any], list[Any]]:
    model = getattr(importlib.import_module(f"image_correction.{module}"), cls)
    info = model.model_fields[field]
    return TypeAdapter(Annotated[info.annotation, *info.metadata]), list(info.metadata)


def _floor(metadata: list[Any]) -> tuple[float, bool]:
    """The exclusive (``gt``) or inclusive (``ge``) lower bound; every field here has one."""

    for item in metadata:
        if isinstance(item, annotated_types.Gt):
            return float(item.gt), True  # type: ignore[arg-type]
        if isinstance(item, annotated_types.Ge):
            return float(item.ge), False  # type: ignore[arg-type]
    raise AssertionError("a ceiling-free float field keeps a floor")


@pytest.mark.parametrize(("module", "cls", "field"), CEILING_FREE_FLOAT_FIELDS, ids=_IDS)
def test_float_field_has_a_floor_a_finite_guard_and_no_ceiling(
    module: str, cls: str, field: str
) -> None:
    adapter, metadata = _field(module, cls, field)
    assert not [m for m in metadata if isinstance(m, (annotated_types.Le, annotated_types.Lt))]
    floor, strict = _floor(metadata)
    # A value far above every former ceiling and the platform wait limit are both accepted.
    for value in (1e18, WAIT_PLATFORM_MAX_SECONDS, 1e300):
        assert adapter.validate_python(value) == value
    # NaN and both infinities are refused (they passed once ``le`` stopped comparing them).
    for bad in (math.nan, math.inf, -math.inf):
        with pytest.raises(ValidationError):
            adapter.validate_python(bad)
    # The floor is refused when exclusive and accepted when inclusive; below it is always refused.
    below = floor - 1.0 if floor >= 1.0 else floor - 1e-9
    with pytest.raises(ValidationError):
        adapter.validate_python(below)
    if strict:
        with pytest.raises(ValidationError):
            adapter.validate_python(floor)
    else:
        assert adapter.validate_python(floor) == floor


@pytest.mark.parametrize(("module", "cls", "field"), CEILING_FREE_FLOAT_FIELDS, ids=_IDS)
@given(value=st.floats(allow_nan=False, allow_infinity=False))
def test_float_field_accepts_exactly_the_values_above_its_floor(
    module: str, cls: str, field: str, value: float
) -> None:
    adapter, metadata = _field(module, cls, field)
    floor, strict = _floor(metadata)
    accepted = value > floor if strict else value >= floor
    if accepted:
        assert adapter.validate_python(value) == value
    else:
        with pytest.raises(ValidationError):
            adapter.validate_python(value)


# --- the wait cap -------------------------------------------------------------------------


def test_cap_is_inside_every_platform_sink_limit() -> None:
    assert WAIT_PLATFORM_MAX_SECONDS <= threading.TIMEOUT_MAX
    assert WAIT_PLATFORM_MAX_SECONDS <= 2_147_483.0


def test_bounded_wait_passes_small_values_none_and_nan_and_caps_the_rest() -> None:
    assert bounded_wait(None) is None
    assert bounded_wait(0.25) == 0.25
    assert bounded_wait(WAIT_PLATFORM_MAX_SECONDS) == WAIT_PLATFORM_MAX_SECONDS
    assert bounded_wait(1e300) == WAIT_PLATFORM_MAX_SECONDS
    assert bounded_wait(10**30) == WAIT_PLATFORM_MAX_SECONDS
    assert math.isnan(bounded_wait(math.nan))


@given(value=st.floats(min_value=0.0, allow_nan=False, allow_infinity=False))
def test_bounded_wait_is_the_minimum_with_the_platform_limit(value: float) -> None:
    assert bounded_wait(value) == min(value, WAIT_PLATFORM_MAX_SECONDS)


def test_every_sink_accepts_the_cap_without_waiting_for_it() -> None:
    cap = WAIT_PLATFORM_MAX_SECONDS
    event = threading.Event()
    event.set()
    assert event.wait(cap) is True
    lock = threading.Lock()
    assert lock.acquire(timeout=cap) is True
    lock.release()
    items: queue.Queue[int] = queue.Queue()
    items.put(1)
    assert items.get(timeout=cap) == 1
    finished = threading.Thread(target=lambda: None)
    finished.start()
    finished.join(timeout=cap)
    assert not finished.is_alive()
    with socket.socket() as sock:
        sock.settimeout(cap)
        assert sock.gettimeout() == pytest.approx(cap)
    child = subprocess.Popen([sys.executable, "-B", "-c", "pass"])
    assert child.wait(timeout=cap) == 0


def test_platform_sinks_reject_what_the_cap_prevents() -> None:
    # The failures that motivated the cap, kept as documentation of the mechanism.
    with pytest.raises(OverflowError):
        threading.Lock().acquire(timeout=1e300)
    with pytest.raises(OverflowError):
        timedelta(seconds=1e300)


def test_sqlite_honours_the_capped_busy_timeout(tmp_path: Path) -> None:
    path = tmp_path / "busy.db"
    holder = sqlite3.connect(path, isolation_level=None, check_same_thread=False)
    holder.execute("create table t(a)")
    holder.execute("begin exclusive")
    releaser = threading.Timer(0.3, lambda: holder.execute("rollback"))
    releaser.start()
    waiter = sqlite3.connect(path, timeout=bounded_wait(1e18), isolation_level=None)
    try:
        started = time.monotonic()
        waiter.execute("select * from t")
        assert time.monotonic() - started >= 0.1
    finally:
        releaser.join()
        waiter.close()
        holder.close()


@pytest.mark.parametrize(
    "module_name", ["image_correction.vlm_diagnostic", "image_correction.gemini_flash_lite_planner"]
)
def test_sdk_millisecond_timeout_is_an_integer_the_platform_can_honour(module_name: str) -> None:
    http_options = importlib.import_module(module_name)._http_options
    assert http_options(2.5, trust_env=False).timeout == 2_500
    capped = http_options(1e300, trust_env=False).timeout
    assert capped == int(WAIT_PLATFORM_MAX_SECONDS * 1000)
    assert capped < 2**63


def test_bounded_offset_keeps_a_present_day_datetime_in_range() -> None:
    assert bounded_offset(60.0) == 60.0
    assert bounded_offset(1e300) == DATETIME_OFFSET_MAX_SECONDS
    now = datetime.now(UTC)
    assert now + timedelta(seconds=bounded_offset(1e300)) > now
    # A retention cutoff is ``now - offset``: it must stay in range too (C-A capped at year 9999).
    assert now - timedelta(seconds=bounded_offset(1e300)) < now
    assert datetime(8997, 1, 1, tzinfo=UTC) + timedelta(seconds=DATETIME_OFFSET_MAX_SECONDS) < (
        datetime.max.replace(tzinfo=UTC)
    )
    assert datetime(1003, 12, 31, tzinfo=UTC) - timedelta(seconds=DATETIME_OFFSET_MAX_SECONDS) > (
        datetime.min.replace(tzinfo=UTC)
    )


@pytest.mark.parametrize("duration", [2.0, 10**20])
def test_utc_deadline_retains_an_exact_boundary_and_distinguishes_overflow_policies(
    duration: float,
) -> None:
    last = datetime.max.replace(tzinfo=UTC)
    now = last - timedelta(seconds=1)
    assert utc_deadline(now, 1) == last
    with pytest.raises(OverflowError):
        utc_deadline(now, duration)
    assert utc_deadline(now, duration, saturate=True) == last


# --- the sink ledger -----------------------------------------------------------------------

_SRC = Path(importlib.import_module("image_correction").__file__ or "").resolve().parent
# Rental-host tooling with its own validators and constants; it has no inventory row (not a
# profile ceiling) and is listed so an addition elsewhere is never exempted silently.
_LEDGER_EXEMPT_MODULES = frozenset({"vast_host.py", "vast_remote.py", "vast_remote_session.py"})
_TIME_NAME = re.compile(
    r"timeout|second|deadline|remaining|delay|interval|backoff|window|poll|wait|ttl|budget|"
    r"elapsed|grace|kill|cooldown|horizon|settle|time_left",
    re.IGNORECASE,
)
_CONSTANT_NAME = re.compile(r"^_?[A-Z][A-Z0-9_]*$")


def _constant_expression(node: ast.AST) -> bool:
    if isinstance(node, ast.Constant):
        return True
    if isinstance(node, ast.Name):
        return bool(_CONSTANT_NAME.match(node.id))
    if isinstance(node, ast.Attribute):
        return bool(_CONSTANT_NAME.match(node.attr)) and not isinstance(node.value, ast.Call)
    if isinstance(node, ast.BinOp):
        return _constant_expression(node.left) and _constant_expression(node.right)
    if isinstance(node, ast.UnaryOp):
        return _constant_expression(node.operand)
    return False


def _guarded(node: ast.AST, timeout_objects: frozenset[str] = frozenset()) -> bool:
    """A duration is guarded when it is capped, constant, or an ``httpx.Timeout`` built here.

    An ``httpx.Timeout(...)`` call is itself a sink the ledger checks, so passing the object
    (inline or through a local name) on to a client is not a second, unbounded hop.
    """

    if isinstance(node, ast.Call):
        name = getattr(node.func, "id", "")
        if name in {"bounded_wait", "bounded_offset"}:
            return True
        if name == "min" and any(_constant_expression(arg) for arg in node.args):
            return True
        if getattr(node.func, "attr", "") == "Timeout":
            return True
    if isinstance(node, ast.Name) and node.id in timeout_objects:
        return True
    if isinstance(node, ast.IfExp):
        return _guarded(node.body, timeout_objects) and _guarded(node.orelse, timeout_objects)
    return _constant_expression(node) or isinstance(node, ast.Lambda)


def _timeout_objects(tree: ast.AST) -> frozenset[str]:
    names: set[str] = set()
    for node in ast.walk(tree):
        value = node.value if isinstance(node, (ast.Assign, ast.AnnAssign)) else None
        if isinstance(value, ast.Call) and getattr(value.func, "attr", "") == "Timeout":
            targets = node.targets if isinstance(node, ast.Assign) else [node.target]
            names.update(t.id for t in targets if isinstance(t, ast.Name))
    return frozenset(names)


def _preceding_assignment(
    call: ast.Call, name: str, parents: dict[ast.AST, ast.AST]
) -> ast.expr | None:
    """Find a direct assignment immediately before the statement that evaluates the call."""
    statement: ast.AST = call
    while not isinstance(statement, ast.stmt):
        if isinstance(
            statement, (ast.Lambda, ast.ListComp, ast.SetComp, ast.DictComp, ast.GeneratorExp)
        ):
            return None
        statement = parents[statement]
    if not isinstance(
        statement, (ast.Expr, ast.Assign, ast.AnnAssign, ast.Return, ast.With, ast.AsyncWith)
    ):
        return None
    if any(
        isinstance(node, ast.Name)
        and node.id == name
        and isinstance(node.ctx, (ast.Store, ast.Del))
        for node in ast.walk(statement)
    ):
        return None
    for _, block in ast.iter_fields(parents[statement]):
        if isinstance(block, list) and statement in block:
            position = block.index(statement)
            if position:
                previous = block[position - 1]
                if isinstance(previous, ast.Assign) and len(previous.targets) == 1:
                    target = previous.targets[0]
                    if isinstance(target, ast.Name) and target.id == name:
                        return previous.value
            break
    return None


# name -> receiver pattern that makes the ``timeout=`` keyword of that call a platform sink.
_TIMEOUT_KEYWORD_SINKS: dict[str, str] = {
    **dict.fromkeys(("wait", "join", "acquire", "get", "put", "result", "communicate"), ""),
    **dict.fromkeys(("wait_for", "create_connection", "urlopen", "HTTPConnection"), ""),
    **dict.fromkeys(("HTTPSConnection", "Popen", "Client", "AsyncClient"), ""),
    **dict.fromkeys(("DefaultAsyncHttpxClient", "OpenAI", "AsyncOpenAI"), ""),
    **dict.fromkeys(("AsyncAnthropic", "Anthropic"), ""),
    "run": "subprocess",
    "open": "opener",
    "connect": "sqlite|driver",
    **dict.fromkeys(("stream", "request", "post", "send"), "client|http"),
    "create": "completions|interactions|embeddings|images|responses",
}
_FIRST_ARGUMENT_SINKS = frozenset({"sleep", "settimeout", "setdefaulttimeout", "Timer"})


def _sink_durations(call: ast.Call) -> list[ast.AST]:
    """The duration arguments a platform-limited sink receives (same patterns as the rewrite)."""

    func = call.func
    name = func.attr if isinstance(func, ast.Attribute) else getattr(func, "id", None)
    receiver = ast.unparse(func.value) if isinstance(func, ast.Attribute) else ""
    if name is None or receiver.startswith("asyncio") or "anyio" in receiver:
        return []
    if receiver.endswith("loop"):
        return []
    kw = {k.arg: k.value for k in call.keywords if k.arg}
    first = call.args[0] if call.args else None
    timed_first = first is not None and bool(_TIME_NAME.search(ast.unparse(first)))
    found: list[ast.AST] = []
    if name in _FIRST_ARGUMENT_SINKS and first is not None:
        found.append(first)
    elif name == "select" and len(call.args) == 4:
        found.append(call.args[3])
    elif name == "wait" and "timeout" not in kw and timed_first:
        found.append(first)  # type: ignore[arg-type]
    elif name == "join" and "timeout" not in kw and timed_first:
        if isinstance(first, (ast.Name, ast.Attribute, ast.BinOp, ast.Call)) and (
            "path" not in receiver.lower()
        ):
            found.append(first)
    elif name == "wait_for" and len(call.args) > 1 and isinstance(call.args[1], ast.Name):
        found.append(call.args[1])
    elif name in _TIMEOUT_KEYWORD_SINKS or name == "get":
        pattern = _TIMEOUT_KEYWORD_SINKS.get(name, "")
        searched = ast.unparse(call) if name == "connect" else receiver
        if "timeout" in kw and re.search(pattern, searched, re.IGNORECASE):
            found.append(kw["timeout"])
    elif name == "Timeout" and "httpx" in receiver:
        found.extend(call.args)
        phases = {"connect", "read", "write", "pool"}
        found.extend(k.value for k in call.keywords if k.arg in phases)
    elif name == "timedelta" and "seconds" in kw:
        found.append(kw["seconds"])
    return found


_EXACT_JOB_DEADLINE = ast.parse(
    "try:\n"
    "    deadline_at = now + timedelta(seconds=budget)\n"
    "except OverflowError:\n"
    '    raise GenerationPipelineError("job_deadline_unrepresentable") from None\n'
).body[0]


def _has_exact_deadline_refusal(call: ast.Call, parents: dict[ast.AST, ast.AST]) -> bool:
    expression = parents.get(call)
    assignment = parents.get(expression) if expression is not None else None
    block = parents.get(assignment) if assignment is not None else None
    return isinstance(block, ast.Try) and ast.dump(block) == ast.dump(_EXACT_JOB_DEADLINE)


def _unbounded_durations(tree: ast.Module) -> list[tuple[int, str]]:
    timeout_objects = _timeout_objects(tree)
    parents = {child: node for node in ast.walk(tree) for child in ast.iter_child_nodes(node)}
    unbounded = []
    for call in (node for node in ast.walk(tree) if isinstance(node, ast.Call)):
        for duration in _sink_durations(call):
            if _guarded(duration, timeout_objects) or _has_exact_deadline_refusal(call, parents):
                continue
            if isinstance(duration, ast.Name):
                value = _preceding_assignment(call, duration.id, parents)
                if value is not None and _guarded(value):
                    continue
            unbounded.append((call.lineno, ast.unparse(duration)))
    return unbounded


def test_every_platform_limited_sink_receives_a_bounded_duration() -> None:
    unbounded: list[str] = []
    for path in sorted(_SRC.rglob("*.py")):
        if path.name in _LEDGER_EXEMPT_MODULES or path.name == "wait_limits.py":
            continue
        tree = ast.parse(path.read_text(encoding="utf-8"))
        unbounded.extend(
            f"{path.name}:{lineno}: {duration}" for lineno, duration in _unbounded_durations(tree)
        )
    assert unbounded == []


def test_the_ledger_detects_an_unwrapped_sink() -> None:
    tree = ast.parse("import threading\nthreading.Event().wait(settings.request_timeout_seconds)\n")
    assert _unbounded_durations(tree) == [(2, "settings.request_timeout_seconds")]


def test_the_ledger_requires_the_typed_exact_deadline_refusal() -> None:
    source = ast.unparse(_EXACT_JOB_DEADLINE)
    assert _unbounded_durations(ast.parse(source)) == []
    for text in (
        source.replace("OverflowError", "ValueError"),
        source.replace("job_deadline_unrepresentable", "other_error"),
        "deadline_at = now + timedelta(seconds=budget)",
    ):
        assert [duration for _, duration in _unbounded_durations(ast.parse(text))] == ["budget"]


@pytest.mark.parametrize(
    ("setup", "context", "flagged"),
    [
        ("timeout = 0 if no_wait else bounded_wait(seconds)", "timeout", False),
        ("timeout = seconds if no_wait else bounded_wait(seconds)", "timeout", True),
        ("timeout = 0 if no_wait else seconds", "timeout", True),
        ("timeout = bounded_wait(seconds)\n  timeout = seconds", "timeout", True),
        ("if no_wait:\n   timeout = 0", "timeout", True),
        ("timeout = 0", "(timeout := seconds)", True),
    ],
)
def test_the_ledger_checks_both_paths_to_a_local_timeout(
    setup: str, context: str, flagged: bool
) -> None:
    tree = ast.parse(
        f"def transaction():\n try:\n  {setup}\n"
        f"  with closing(driver.connect(path, timeout={context})):\n   pass\n"
        " except OSError:\n  pass\n"
    )
    expected = [context] if flagged else []
    assert [duration for _, duration in _unbounded_durations(tree)] == expected
