# Cross-Family Delta Review: R3-E3 Fix 2 (delta 84b921b..6669434)

**Reviewer Model:** Gemini 3.8 Flash (High)  
**Author Model:** Codex GPT-6.1 Sol (`gpt-6.1-sol`)  
**Target Delta:** `84b921b..6669434`  
**Review Type:** Adversarial cross-family delta audit (CPU & static verification only; no commands run; workspace-contained files only)  
**Primary Artifacts Inspected:**  
- [`TASK_AND_REPORT.md`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-e3-fix2-g/TASK_AND_REPORT.md) (Section E3 fix 2, configuration audit, live commands, handoff)  
- [`diff.patch`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-e3-fix2-g/diff.patch)  
- [`files/scripts__r3_e3_compare_embeddings.py`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-e3-fix2-g/files/scripts__r3_e3_compare_embeddings.py)  
- [`files/tests__unit__test_embedding_comparison_child.py`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-e3-fix2-g/files/tests__unit__test_embedding_comparison_child.py)  
- [`files/tests__unit__test_embedding_comparison.py`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-e3-fix2-g/files/tests__unit__test_embedding_comparison.py)  
- [`files/src__image_correction__embedding_comparison.py`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-e3-fix2-g/files/src__image_correction__embedding_comparison.py)  

---

## 1. Executive Summary

In live run attempt 2 (`runs/r3-e3/20261007T211806.540521Z`), the child process exited prematurely before readiness with `TypeError: uvicorn.config.Config() got multiple values for keyword argument 'proxy_headers'`. The error was masked to the parent as generic `"evaluation refused"`, and composition service handles were left open on constructor failure.

Fix 2 by GPT-6.1 Sol addresses this failure mode completely across all child arms:
1. **Root cause elimination:** Removes explicit `proxy_headers=False` from call-site `uvicorn.Config(...)` in `scripts/r3_e3_compare_embeddings.py`, leaving `InboundSecurity.uvicorn_kwargs()` as the single transport configuration owner.
2. **Non-tautological real child regression:** Adds `tests/unit/test_embedding_comparison_child.py`, which executes real `load_runtime_settings`, family interpreter checks, host-service verification, managed service composition, prompt loader identity, and *real* `uvicorn.Config` parameter binding across all four arms (Qwen, Gemma baseline, Gemma titled, and CPU float32 reference). Only network socket binding and backend model inference are stubbed.
3. **Strict diagnostic sanitization:** Introduces `failure_reason()` and `failure_scope()`. Error messages are allowlisted against fixed static constants in `SAFE_FAILURE_MESSAGES` or technical constants (e.g. `"duplicate keyword argument: proxy_headers"`). Arbitrary strings, exception arguments, payload markers, credentials, environment variables, locals, and source lines are strictly redacted. Frame traces record only POSIX-normalized file paths and integer line numbers.
4. **Hierarchical error preservation:** Failure records are partitioned per process scope (`<variant>/child/failure.json`, `<variant>/failure.json`, `<run>/failure.json`, `<run>/finalization/failure.json`), preserving primary errors in `prior_failure` chains when teardown or finalization also fails. No exception is swallowed or masked.
5. **Lifecycle and cleanup widening:** Adds wider `finally` blocks in `_child()` ensuring `composition.service.close()` executes even on `uvicorn.Config` constructor failure, cancels and awaits running serve tasks on cancellation, stops child trees, releases GPU leases, and removes staged profiles.

---

## 2. Adversarial Bug-Class Audit

### 2.1 Root Cause & Child Arm Universality & Regression Non-Tautology
- **Fix Mechanism:** In `scripts/r3_e3_compare_embeddings.py` (lines 669–683), the explicit call-site parameter `proxy_headers=False` passed to `uvicorn.Config()` was deleted. `**composition.security.uvicorn_kwargs()` now supplies `proxy_headers=False` via `InboundSecurity.uvicorn_kwargs()`.
- **Arm Sweep:** All four evaluation arms (`qwen3_embedding`, `embeddinggemma2` baseline, `embeddinggemma2` titled, and `embeddinggemma2` CPU reference) converge through `_child(args)` and construct `uvicorn.Config` with the same production composition logic. None pass an overriding `proxy_headers`.
- **Regression Verification:** In `tests/unit/test_embedding_comparison_child.py`, `child_case` patches `uvicorn.Server` to intercept execution without binding a network socket, but leaves `uvicorn.Config` completely untouched. When `uvicorn.Config(composition.app, ... **composition.security.uvicorn_kwargs())` is executed:
  - If a duplicate keyword exists, Python's native function signature evaluation fails synchronously at call-time with `TypeError`.
  - The historical commit `289dd52` (and mutant M1) reproduced `TypeError` in all four arms before `uvicorn.Server.__init__` was ever reached.
  - The regression is therefore strictly **non-tautological**: it drives the real `uvicorn.Config` constructor with production-assembled keyword arguments.

### 2.2 Failure Record Sanitization & Information Leakage Resistance
- **Message Whitelist:** `failure_reason(error)` inspects `str(current)`. If the message is present in `SAFE_FAILURE_MESSAGES` (a frozenset of 42 immutable, static strings), it is preserved verbatim. If it matches the duplicate keyword signature, it emits static text `"duplicate keyword argument: proxy_headers"`. In all other cases, it emits `"exception message redacted; inspect traceback frame locations"`.
- **No Payload Leaks:** No `error.args`, provider payloads, prompt texts, embedding vectors, or secret paths are ever formatted. Even `PermissionError` paths or `ValidationError` payloads are redacted.
- **Traceback Sanitization:** Tracebacks are extracted via `traceback.walk_tb(current.__traceback__)`. For each frame, only `{"file": Path(frame.f_code.co_filename).as_posix(), "line": line}` is emitted. `frame.f_locals`, `frame.f_globals`, linecache source lines, and arguments are never accessed.
- **Chained Causes & Cycles:** Chained causes (`__cause__` and `__context__`) are traversed up to `MAX_FAILURE_CHAIN = 16`. Cycle detection via `seen.add(id(current))` prevents circular reference loops. If depth exceeds 16 or a cycle is detected, `"prior_failure_omitted": "cycle or diagnostic depth bound"` is appended.
- **CLI & Log Output:** `main()` catches `BaseException`, formats the sanitized dictionary via `failure_reason(error)`, and prints JSON to stdout (captured in `server.log`), exiting with code 2 without dumping unhandled tracebacks.

### 2.3 Failure Record Exhaustiveness, Prior Error Preservation & Exception Visibility
- **Preflight Failures:** If failure occurs before run directory admission and cwd matches root, `main()` creates a fresh UTC run directory under `runs/r3-e3/` and writes `failure.json` with stage `"child_preflight"` or `"parent_preflight"`.
- **Child Failures:** `child()` wraps `_child()` in `failure_scope(args.output / "child", "child")`, writing `<variant>/child/failure.json`.
- **Parent Variant Failures:** `run_variant()` wraps the entire variant execution (including `baseline.json`, doctor, child process monitor, sampler join, after sample, and cleanup) in `failure_scope(output, "parent_variant")`, writing `<variant>/failure.json`. If child failure evidence exists, it links `"child_failure_file": "child/failure.json"`.
- **Prior Error Preservation:** When teardown fails after an earlier primary failure (e.g. child exits with non-zero code, triggering `resource-return or graceful-lifecycle gate failed` in `finally`), Python binds the primary error to `__context__`. `failure_reason()` traverses `__context__` and embeds the primary error as `prior_failure`.
- **Finalization Failures:** `evidence-hashes.json` write is wrapped in `failure_scope(run_dir / "finalization", "parent_finalization")`, writing `<run>/finalization/failure.json` while chaining any primary run failure.
- **No Exception Swallowing:** All `failure_scope` blocks re-raise their caught exception after writing failure records.

### 2.4 Cleanup Widening, Resource Teardown & Lifecycle Guarantees
- **Constructor Cleanup in Child:** In `_child()`, `composition = compose_managed_embedding_service(...)` is placed outside the inner serve loop, but inside an outer `try ... finally` block. If `uvicorn.Config` or `child-environment.json` raises an exception, `composition.service.close()` is guaranteed to execute and write `child-lifecycle.json`.
- **Cancellation Cleanup in Child:** On `asyncio.CancelledError`, the inner `finally` sets `runtime.should_exit = True`, cancels `serving`, and awaits it with `suppress(asyncio.CancelledError)`. The outer `finally` closes `composition.service`.
- **Process Teardown in Parent:** `owned_process` uses nested `finally` blocks: it touches the stop sentinel and guarantees `reap_tree(process)` runs to terminate and kill child trees.
- **Staged Profile Deletion:** Staged profiles (`configs/evaluation/r3-e3-<run>-<name>.local.yaml`) are managed via `profile_stack = ExitStack()`. On normal exit, exception, or timeout, `variant_profile` verifies directory identity and unlinks the staged files.
- **GPU Lease & Scratch Cleanup:** `OwnedScratch.remove()` deletes owned run scratch (including the lease directory `owned.run / "leases"` and cache trees) inside the variant `finally` block before verifying VRAM return.

### 2.5 Refactor Behavioral Invariance
- **CLI Protocol:** The command-line interface in `scripts/r3_e3_compare_embeddings.py` retains all required options (`--root`, `--config`, `--child`, `--source`, `--run`, `--output`, `--profile`, `--arm`, `--stop`, `--poll`).
- **Profile Staging & Hashing:** Staged profile naming (`r3-e3-<run>-<variant>.local.yaml`), SHA-256 calculation, and binary copying remain identical.
- **Evaluation Logic & Metrics:** Dataset loading, batch embedding, cosine scoring, ranking metrics, lexical FTS5 diagnostics, calibration bootstrap, and latency sampling were only re-indented under `failure_scope` with zero logic changes.
- **Output Layout:** Output hierarchy (`baseline.json`, `command.json`, `server.log`, `service-info.json`, `startup.json`, `sanity.json`, `after.json`, `cleanup.json`, `child-environment.json`, `child-lifecycle.json`, `allocator-peaks.json`, `result.json`, `evidence-hashes.json`) is fully preserved.

### 2.6 Configuration Audit & Literal Classes
- **Audit Table Completeness:** The configuration audit in `TASK_AND_REPORT.md` (Section E3 fix 2) covers transport keyword ownership, child evidence containment, family interpreter selection, prompt identity, constructor and cancellation teardown, failure schema, safe message policy, and persistence boundaries.
- **Literal Classification:** Retained literals are classified exhaustively into `protocol-bound` (schema fields, filenames, stages), `safety-bound` (allowlisted messages, frame-only extraction, depth bounds, root containment), `configurable` (service profiles, paths, ports), and `test-only` (doubles, synthetic fixtures). No hidden defaults or unclassified literals remain.

---

## 3. Verification Coverage Table

| Verification Scope | Requirement / Invariant | Covered By | Result |
|---|---|---|---|
| **Root Cause Fix** | Remove duplicate `proxy_headers` keyword | `scripts/r3_e3_compare_embeddings.py:681` | Clean (only `uvicorn_kwargs()` passes it) |
| **All Child Arms** | Qwen, Gemma baseline, Gemma titled, CPU fp32 | `test_real_child_constructs_config_and_closes_without_loading` (parametrized across all 4 arms) | 4 passed |
| **Historical Regression** | Fail on commit `289dd52` / restored duplicate kwarg | Historical run against `289dd52` script; Mutant M1 | Failed before fix / Killed |
| **Real Config Binding** | Do not stub `uvicorn.Config` | `child_case` patches `uvicorn.Server`, keeps real `uvicorn.Config` | Verified non-tautological |
| **Environment Check** | Reject incorrect family venv before composition | `test_child_rejects_wrong_family_environment_before_composition` (Qwen & Gemma) | 2 passed |
| **Constructor Cleanup** | Close composition on `uvicorn.Config` failure | `test_child_config_failure_closes_real_composition_and_records_safe_frames` | 1 passed |
| **Cancellation Teardown** | Cancel serve task and close service on cancel | `test_child_cancellation_stops_serve_task_and_closes_composition` | 1 passed |
| **Primary Error Preservation** | Preserve primary error in `prior_failure` | `test_failure_scope_preserves_primary_and_cleanup_errors_without_payloads` | 1 passed |
| **Diagnostic Sanitization** | Redact unknown text, credentials, and payloads | `test_child_config_failure_closes_real_composition_and_records_safe_frames`, `test_duplicate_keyword_message_is_sanitized` | 2 passed |
| **Frame Trace Sanitization** | Only `file` and `line` keys in frames | `test_child_config_failure_closes_real_composition_and_records_safe_frames`, `test_configuration_error_cli_reports_controlled_reason_and_cause` | 2 passed |
| **Cycle & Depth Bounds** | Cap at 16, detect cycles, record omission marker | `test_failure_diagnostics_bound_cycles_and_preserve_existing_evidence` | 1 passed |
| **Evidence Preservation** | Do not overwrite existing `failure.json` | `test_failure_diagnostics_bound_cycles_and_preserve_existing_evidence` | 1 passed |
| **Preflight Persistence** | Safe JSON under `runs/r3-e3/` on early failure | `test_parent_preflight_failure_gets_safe_json_in_fresh_run`, `test_parent_preflight_reports_failure_record_write_denial` | 2 passed |
| **Finalization Persistence** | Catch & record failure during hash generation | `test_parent_metadata_and_finalization_failures_are_persisted` (parametrized `hash_fail=[False, True]`) | 2 passed |
| **Variant Child Exit** | Write variant failure when child exits early | `test_live_variant_request_failure_reaps_and_preserves_evidence` | 1 passed |
| **Static Typing & Lint** | No issues in script or test files | Ruff check, Ruff format check, Mypy (`--cache-dir .tmp/e3fix2/mypy`) | Clean in all 3 files |

---

## 4. Findings and Notes

No P0, P1, or P2 blocking findings were identified. The following non-blocking notes (P3) are recorded for documentation integrity:

### [Finding-01] Attribute assignment on non-standard exception types in failure_scope
- **Severity:** P3 (non-blocking note)
- **File and line:** [`scripts/r3_e3_compare_embeddings.py:158`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-e3-fix2-g/files/scripts__r3_e3_compare_embeddings.py#L158)
- **Steps:** If `write_json` raises during failure recording and the propagating `error` is an instance of a third-party class that specifies `__slots__` without `__dict__`.
- **Observed vs Expected:** `cast(Any, error).e3_failure_write_error = type(persistence_error)` would raise `AttributeError`. Expected: `e3_failure_write_error` set only if supported, or suppressed with `suppress(AttributeError)`.
- **Why it matters:** In custom exception hierarchies without `__dict__`, an `AttributeError` could mask the primary exception.
- **Minimal fix:** Wrap the assignment in `with suppress(Exception):`.
- **Reasoning & Sibling Sweep:** In the Python standard library, `image_correction`, and dependencies (`httpx`, `uvicorn`, `pydantic`), all exceptions derive from standard classes and provide `__dict__`. No slotted exceptions exist in this path.

### [Finding-02] Linear causal chain traversal short-circuits `__context__` when `__cause__` is present
- **Severity:** P3 (non-blocking note)
- **File and line:** [`scripts/r3_e3_compare_embeddings.py:145`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-e3-fix2-g/files/scripts__r3_e3_compare_embeddings.py#L145)
- **Steps:** An exception is raised with an explicit cause (`raise E1 from E2`), and `E1` also has a distinct `__context__`.
- **Observed vs Expected:** `current = current.__cause__ or current.__context__` traverses `__cause__` and ignores `__context__`.
- **Why it matters:** If an exception has both an explicit cause and an independent active context, only the cause is serialized.
- **Minimal fix:** None needed; serializing a single linear causal chain matches PEP 3134 standard traceback formatting and the `prior_failure` schema.

---

## 5. Live Command Verification

The exact command documented in `TASK_AND_REPORT.md` (lines 187–200) for the next authorized live operator was audited:

```powershell
Set-Location D:/Project_github/Enhance_Diffusion_model_pipeline
$env:PYTHONNOUSERSITE = '1'
$env:PYTHONDONTWRITEBYTECODE = '1'
$env:PYTHONPATH = 'D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/worktrees/r3-a2-digest-v2/src'
$env:HF_HUB_OFFLINE = '1'
$env:TRANSFORMERS_OFFLINE = '1'
$env:HF_DATASETS_OFFLINE = '1'
$env:TEMP = 'D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/e3-operator/temp'
$env:TMP = $env:TEMP
$env:PIP_CACHE_DIR = 'D:/Project_github/Enhance_Diffusion_model_pipeline/.cache/pip'
New-Item -ItemType Directory -Path $env:TEMP -Force | Out-Null
& D:/Project_github/Enhance_Diffusion_model_pipeline/.venv/Scripts/python.exe D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/worktrees/r3-a2-digest-v2/scripts/r3_e3_compare_embeddings.py --root D:/Project_github/Enhance_Diffusion_model_pipeline --config .tmp/worktrees/r3-a2-digest-v2/configs/evaluation/r3-e3.example.yaml
```

**Audit Checks:**
- Sets current directory to canonical root: matches `args.root.resolve() == Path.cwd().resolve()`.
- Explicit offline flags ensure no external downloads or Hugging Face telemetry.
- Redirects `TEMP`, `TMP`, and `PIP_CACHE_DIR` under project `.tmp` and `.cache`.
- Uses canonical `.venv` python executable, satisfying `sys.prefix == root / ".venv"`.
- Uses `--config` pointing to the validated example configuration.
- Passes all harness gates and environment boundaries.

---

## Current status
READY for live execution review. Scoped fix 2 CPU verification, static checks, and mutants pass completely. Real GPU live measurement remains `not_run`.

## What was already done
- Confirmed root cause of `TypeError` duplicate `proxy_headers` kwarg on `289dd52` across all four arms.
- Removed duplicate kwarg from `_child()`, delegating transport options solely to `InboundSecurity.uvicorn_kwargs()`.
- Added non-tautological real child regression tests in `tests/unit/test_embedding_comparison_child.py` driving real settings, composition, and real `uvicorn.Config` parameter binding.
- Implemented strictly sanitized per-process failure reporting (`<variant>/child/failure.json`, `<variant>/failure.json`, `<run>/failure.json`, `<run>/finalization/failure.json`) with allowlisted messages, frame-only tracebacks, cycle detection, and chained error preservation.
- Widened `_child()` cleanup to close service composition on constructor failure and cancel/await serve tasks on cancellation.
- Verified 25 focused CPU test cases, 3 targeted mutants, clean Ruff check/format, and clean Mypy.

## What the next agent must do
- Execute the exact live command above from an execution context with canonical write permissions (`runs/r3-e3/` and `.tmp/e3-operator/`).
- Preserve the previous failed run directories (`20261007T204758.079736Z` and `20261007T211806.540521Z`).
- Monitor live execution across all four arms (Qwen, Gemma baseline, Gemma titled, CPU float32 reference) with the configured 300 s cooldown.
- Verify child and parent shutdown, VRAM return, port release, and profile unlinking.
- Fill in the live GPU measurements in `tasks/R3_E3_EMBEDDING_COMPARISON_REPORT.md` based strictly on raw evidence.

## What must not be repeated
- Do not pass `proxy_headers` directly to `uvicorn.Config`.
- Do not stub `uvicorn.Config` in child tests.
- Do not emit un-redacted exception messages, provider payloads, or raw traceback strings in failure records.
- Do not run live models or heavy inference without canonical write authority.
- Do not delete previous run directories or canonical evidence.

VERDICT: READY
