> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R3-CEILING-SWEEP second review (Sonnet, read-only; decisions 112, 130, 315)

Delta `13673972..f96a317b`. Interpreter: project `.venv` (CPython 3.12.10) through `test_slot`, worktree `src` first on the path, `ANTHROPIC_*` cleared. No Git writes. No mutants (`not_run`: the two findings are proven by direct probes and the verified sites need no mutation to show the cap).

## Step 0 (read-only role)

- Unknowns: none blocking. Scope = the five bug classes of the brief, excluding Gemini's coverage.
- Plan: (1) grep each sink family for call sites that bypass the cap; (2) grep silent clamps; (3) probe float fields for inf/NaN; (4) load every committed profile and set each distinct numeric leaf to inf / NaN / 10**400; (5) classify.
- Finish line: findings with file:line and a coverage table, then READY or RETURN.

## Verdict: RETURN (one P2 defect class with two instances; P3 notes)

## Findings

### F1 - P2 - `islice(..., limit + 1)` on a ceiling-free batch bound (class 1 and 2; delta-introduced)

- Sites: `src/image_correction/managed_embeddings.py:434` (texts) and `:474` (images), `src/image_correction/openai_embeddings.py:1187`.
- Delta removed `le=2_048` from `managed_embeddings.py` `max_batch_inputs` (`:100`, `Field(ge=1)` now) and the `(…, 1, 2_048)` bound tuple from `openai_embeddings.py` `max_batch_size` (`:140`). `config.py:5082` carries the same field. The `islice` stop argument was safe only because of that ceiling.
- Input: a profile with `max_batch_inputs` or `max_batch_size` >= 2**63 - 1 (`StrictInt` accepts it; the profile fuzz loaded `knowledge.embedding.max_batch_inputs = 10**400` as `ok`).
- Observed (reproduced, `.tmp/ceiling-rev2/probe_islice.py`): `islice(iter([]), 2**63)` and `10**400` raise `ValueError: Stop argument for islice() must be None or an integer: 0 <= x <= sys.maxsize`. `2**63 - 1` is fine.
  - Both call sites sit in `try/except Exception`, so the `ValueError` becomes `managed_embedding_invalid_input` / `embedding_input_invalid` ("could not be read safely") for every request, including a valid one-item batch.
- Expected: a large batch bound admits any batch up to the real input size, or the profile is refused at load.
- Impact: a valid request is refused with a misleading code. The bound is a deployment choice that decision 315 says must work at the profile's value. The trigger is an absurdly large value, but the sink-cap family exists for this class and this instance was missed.
- Minimal fix: wrap the stop in `bounded_offset`-style helper, e.g. `min(limit, sys.maxsize - 1) + 1` via a shared `bounded_int63` in `wait_limits.py`, or iterate with an explicit counter and `break` at `limit + 1`. Add a test with `max_batch_inputs = 2**63`.
- Sibling sweep: `knowledge_infor_import.py:232` (`rule.max_folders + 1`) and `:280` (`rule.max_images_per_folder + 2`) have the same shape. Their fields (`knowledge_curator_import.py:251-252`, `gt=0`) are unchanged by the delta, so they are pre-existing; fix them in the same change as a P3.
- Evidence: reproduced (the CPython behaviour) plus reasoned (the call path and `except` mapping read from source).

### F2 - P3 - `zipfile` member read with `max_asset_bytes + 1` (class 2; pre-existing)

- Site: `src/image_correction/knowledge_import.py:261` (`member.read(self._limits.max_asset_bytes + 1)`); the handler at `:286` catches `(OSError, zipfile.BadZipFile, RuntimeError)`.
- Input: `max_asset_bytes >= 2**63` (`Field(gt=0)`), a deflated member.
- Observed (reproduced, `probe_zip.py`): `ZipExtFile.read(2**63)` raises `OverflowError: Python int too large to convert to C ssize_t`. `2**63 - 2` is fine. `OverflowError` is not in the handler tuple, so the import fails with an unmapped exception instead of an issue record.
- Unchanged by the delta (not a regression), so P3. Minimal fix: `min(limit, sys.maxsize - 1) + 1`, or read through `read_at_most`.

### F3 - P3 - raw `OverflowError` when a huge int meets a float field

- Input: any `float` profile field set to an int >= 1e309 (profile fuzz, 10**400 on float leaves).
- Observed: `OverflowError: int too large to convert to float` instead of `ConfigurationError`. Loud refusal, no wrong result, pre-existing pydantic behaviour. Optional: catch `OverflowError` beside `ValueError` in the profile loader.

### F4 - P3 - inf accepted on timeout-style floats and on DINO normalisation floats

- Fuzz rows that loaded `ok` with `inf`: `dino.batch_window_seconds`, `dino.close_timeout_seconds`, `dino.resource_probe_timeout_seconds`, `ocr.paddle.max_time_seconds`, `ocr.batch_window_seconds`, `ocr.worker_start_timeout_seconds`, `ocr.worker_close_timeout_seconds`, `ocr.gpu_lease.lease_timeout_seconds`. Those sinks go through `bounded_wait`, which caps `inf`, so inf means "wait as long as the platform allows". Acceptable under decision 315 (a wait is a deployment choice), but undocumented; classify as `configurable`.
- `dino.rgb_mean.*` / `dino.rgb_std.*` accept inf and NaN (a profile of `rgb_std: [nan, ...]` loads and feeds normalisation). Pre-existing, no sink-cap relation; a refusal test is cheap (`allow_inf_nan=False`).

### F5 - P3 - `cpu_threads` is unbounded into `torch.set_num_threads`

- Site: `src/image_correction/dino_backend.py:302`, `editor_process.py:425-426` (env strings, harmless). `torch.set_num_threads(10**400)` raises `OverflowError` at worker start: a loud failure, no wrong result. Treat as `configurable`; optional cap with `bounded_int32`.

## Coverage table

| Dimension | Result |
|---|---|
| 1. Removed ceiling that was an integrity limit (allocation, C/ctypes/SQLite/socket/uvicorn/torch, timer, datetime, unbounded collections) | `socket.settimeout`, `sqlite3.connect(timeout=)`, `PRAGMA busy_timeout`, `listen(backlog)`, uvicorn `backlog` / `timeout_keep_alive` / `timeout_graceful_shutdown` / `limit_concurrency`, `httpx.Timeout`, `subprocess.run(timeout=)`, `time.sleep`, worker frame prefix (`UINT32_MAX`, chunked `_read_exact`), SQLite `LIMIT ?` counts: all capped (`bounded_wait`, `bounded_int32`, `SQLITE_COUNT_LIMIT_MAX`). Missed: `islice` stops (F1) and `ZipExtFile.read` (F2). Request-driven collections are bounded by service-level limits (e.g. `MAX_REFERENCES` at `editor_service.py:2621`). |
| 2. Sink caps with bypassing call sites | `bounded_wait`, `bounded_offset` (all 10 `datetime ± timedelta` sites), `bounded_int32`, `read_at_most`, `SQLITE_COUNT_LIMIT_MAX`: no bypass found. Sink families not covered by any helper: `islice`, `ZipExtFile.read`, `torch.set_num_threads` (F1, F2, F5). |
| 3. Silent clamp (`min(`/`max(` of a profile value against a constant) | None added by the delta, none pre-existing in the changed paths. The only `max(...)` hit, `dino_backend.py:96`, compares a profile value with an artifact-bound patch size and is a floor, not a clamp of the profile. |
| 4. NaN / inf still accepted | Model sweep (792 models) plus load-level fuzz of 50 loadable profiles: NaN refused everywhere except the DINO normalisation floats; inf accepted only on wait-style floats that reach `bounded_wait` (F4). |
| 5. Committed profiles | No `configs/` YAML changed in the delta. The 50 runtime profiles load. The `evaluation/*.yaml` files and `sprint4-cases.yaml` are not runtime policy profiles and fail with the pre-existing "policy.preservation_mode is required explicitly" message (the base-commit load was not re-run; no config file changed). No lost required field. |
| Fuzz result, 10**400 on int leaves | About 480 fields now accept it (ceilings removed by design). Each was traced to a capped sink or a pure budget comparison, except the sites in F1, F2 and F5. |
| Mutants | `not_run` (0 of 3). |
| Temp files and processes | Scratch under `.tmp/ceiling-rev2/` trimmed to the cited probes; no process left running. |

## Required before READY

Fix F1 (both managed and OpenAI embeddings sites, plus the two sibling sites in `knowledge_infor_import.py`) with a shared helper and tests at `2**63`; F2 to F5 are optional P3 and can ride along.

RETURN
