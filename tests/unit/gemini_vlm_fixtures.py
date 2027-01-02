"""Shared builders of the Gemini VLM tests (R3-VLMN-R3 A1): labelled test doubles, no network.

The profile values are test numbers, not deployment choices. Prices are round so that every USD
amount below is exact: input 1.0, cached 0.5 and output 2.0 USD per million tokens.
"""

from __future__ import annotations

import copy
import hashlib
from collections.abc import Callable
from pathlib import Path
from typing import Any, Final

from image_correction.gemini_vlm_ledger import GeminiVlmCallLedger
from image_correction.gemini_vlm_manifest import (
    GeminiJobManifest,
    gemini_manifest_document,
    parse_gemini_job_manifest,
)
from image_correction.gemini_vlm_settings import GeminiVlmSettings
from image_correction.gemini_vlm_usd import GeminiUsdCall
from image_correction.paths import ProjectPaths

MODEL: Final = "gemini-3.1-flash-lite"
DECISION: Final = "475"
LEDGER_PATH: Final = "runs/gemini-vlm/call-ledger.sqlite3"
MODE: Final = "generate"
# One call: 1000 input tokens at 1.0 and 500 + 500 output tokens at 2.0 USD per Mtok = 0.003 USD.
CALL_COST_USD: Final = 0.003


def digest(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()


def job_digest(index: int) -> str:
    return digest(f"original-prompt-{index}")


class Clock:
    """Injected wall clock (2033-05-18 03:33:20 UTC by default)."""

    def __init__(self, now: float = 2_000_000_000.0) -> None:
        self.now = now

    def __call__(self) -> float:
        return self.now


def raw_settings() -> dict[str, Any]:
    return {
        "enabled": True,
        "model": MODEL,
        "api_key_file": ".secrets/gemini-vlm.api-key",
        "data_boundary": "third_party",
        "stages": ["concept_select"],
        "send_images": False,
        "images": None,
        "timeout_seconds": 30.0,
        "max_response_bytes": 4096,
        "max_output_tokens": 500,
        "thinking_level": "minimal",
        # One call: 1000 input at 1.0 + (500 + 500) output at 2.0 USD per Mtok = 0.003 USD.
        "thinking_tokens_upper": 500,
        "sampling_temperature": 0.0,
        "max_calls_per_job": 4,
        "max_calls_per_day": 20,
        "max_calls_per_key_per_day": 20,
        "stage_limits": {"concept_select": 20},
        # Calls still in flight count toward this stop, so the default leaves room for many.
        "max_api_errors": 100,
        "day_window_seconds": 86_400,
        "transport": {"trust_env": False, "max_retries": 0, "max_retry_after_seconds": 20.0},
        "window": {
            "authorizing_decision": DECISION,
            "arm_id": "gemini-vlm-475",
            "max_window_calls": 50,
            "job_manifest_path": "configs/evaluation/gemini-vlm-jobs.json",
            "job_manifest_sha256": "0" * 64,
        },
        "usd": {
            "time_zone": "UTC",
            "pacing": "off",
            # 2033-05 and the next month: the Clock's default instant is in 2033-05.
            "monthly_credit_usd": {"2033-05": 10.0, "2033-06": 10.0},
            "prices_usd_per_mtok": {
                MODEL: {
                    "standard": {"input": 1.0, "cached_input": 0.5, "output": 2.0},
                    "long_prompt": None,
                }
            },
        },
        "ledger": {
            "sqlite_driver": "pysqlite3",
            "sqlite_minimum_version": "3.51.3",
            "sqlite_accepted_risk": None,
            "path": LEDGER_PATH,
            "busy_timeout_ms": 5_000,
        },
    }


def with_changes(changes: dict[str, Any]) -> dict[str, Any]:
    """The test profile with dotted-path changes (``"usd.pacing": "off"``)."""

    raw = copy.deepcopy(raw_settings())
    for path, value in changes.items():
        node = raw
        *head, last = path.split(".")
        for part in head:
            node = node[part]
        node[last] = value
    return raw


def registered_jobs(count: int) -> list[tuple[str, str]]:
    return [(MODE, job_digest(index)) for index in range(count)]


def bound(raw: dict[str, Any], jobs: list[tuple[str, str]]) -> tuple[GeminiVlmSettings, bytes]:
    """Settings whose window pins the manifest bytes of ``jobs`` under the profile's own limits."""

    unpinned = GeminiVlmSettings.model_validate(raw)
    data = gemini_manifest_document(DECISION, jobs, unpinned.arm_limits())
    pinned = copy.deepcopy(raw)
    pinned["window"]["job_manifest_sha256"] = hashlib.sha256(data).hexdigest()
    return GeminiVlmSettings.model_validate(pinned), data


def job_count(changes: dict[str, Any], wanted: int) -> int:
    """``wanted`` registered jobs, or as many as the profile's window can hold (a manifest may not
    list more jobs than the window has room for, each with one call and its retries)."""

    raw = with_changes(changes)
    window, per_call = raw["window"]["max_window_calls"], 1 + raw["transport"]["max_retries"]
    return wanted if window is None else min(wanted, window // per_call)


def build(
    root: Path,
    clock: Callable[[], float] | None = None,
    *,
    jobs: int = 16,
    **changes: Any,
) -> GeminiVlmCallLedger:
    """A real ledger under ``root`` for a profile with ``changes`` and ``jobs`` registered jobs
    (capped by the window size)."""

    root.mkdir(parents=True, exist_ok=True)
    settings, data = bound(with_changes(changes), registered_jobs(job_count(changes, jobs)))
    manifest = parse_gemini_job_manifest(data, settings)
    return GeminiVlmCallLedger(ProjectPaths(root), settings, manifest, clock=clock or Clock())


def manifest_for(
    raw: dict[str, Any], jobs: int = 8, mode: str = MODE
) -> tuple[GeminiVlmSettings, GeminiJobManifest]:
    settings, data = bound(raw, [(mode, digest) for _, digest in registered_jobs(jobs)])
    return settings, parse_gemini_job_manifest(data, settings)


def usd_call(
    *,
    input_tokens: int = 1000,
    output_tokens: int = 500,
    thinking_tokens: int = 500,
    attempts: int = 1,
) -> GeminiUsdCall:
    return GeminiUsdCall(MODEL, input_tokens, output_tokens, thinking_tokens, attempts)


def reserve(
    ledger: GeminiVlmCallLedger,
    index: int,
    *,
    job: int | None = None,
    call: GeminiUsdCall | None = None,
    stage: str = "concept_select",
    role_cap: int | None = None,
) -> Any:
    """Reserve call ``index`` for registered job ``job`` (default: its own job)."""

    job_index = index if job is None else job
    call_id = f"gemini-vlm:{index}"
    return ledger.reserve(
        call_id,
        digest(call_id),
        stage,
        f"job-{job_index}",
        job_mode=MODE,
        original_sha256=job_digest(job_index),
        usd_call=call or usd_call(),
        role_cap=role_cap,
    )


def race_worker(
    root: str, worker: int, attempts: int, same_job: bool, changes: dict[str, Any]
) -> int:
    """One spawned process: reserve ``attempts`` calls on the shared ledger; returns how many the
    ledger admitted. Every refusal is the ledger's own budget refusal (anything else propagates)."""

    from image_correction.gemini_vlm_ledger import GeminiVlmBudgetExhaustedError

    wanted = 2 * attempts
    ledger = build(Path(root), Clock(), jobs=wanted, **changes)
    registered = job_count(changes, wanted)
    admitted = 0
    for attempt in range(attempts):
        index = worker * attempts + attempt
        try:
            reserve(ledger, index, job=0 if same_job else index % registered)
        except GeminiVlmBudgetExhaustedError:
            continue
        admitted += 1
    return admitted


def usage(prompt: int, candidates: int, *, thoughts: int = 0, cached: int = 0) -> dict[str, object]:
    """A receipt carrying the usage a response reported."""

    return {
        "prompt_tokens": prompt,
        "cached_tokens": cached,
        "candidate_tokens": candidates,
        "thought_tokens": thoughts,
        "total_tokens": prompt + candidates + thoughts,
    }
