> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R3-SAM3-COLDSTART (decision 423(4); R-254, R-255, R-261; decisions 336, 418)

## Brief header

- **Goal:** SAM 3 publishes a measured cold start (`cold_starts_total` 1, `seconds_last` set) for its first request, so the S6 harness reports it `complete` instead of `measurement_missing`.
- **Done check:** see "Finish line" below.
- **Scope:** `src/image_correction/sam3_service.py`, `tests/unit/test_sam3_service.py` (or the file holding its signal tests), one real-producer test; docs at acceptance only. No harness, recorder or front change.
- **Run limit:** CPU tests only; the live re-measure runs on the 8 GB GPU by the PM after the window (decision 423(4)).
- **Trivial:** no.

## Step 0

### Root cause (read-only analysis; code inspection, not yet reproduced by a test)

SAM 3 has the front, the recorder and a load hook. The hook returns `None` at the first admission, so the recorder never opens a period.

1. `sam3_service.py:1088` builds the front; `:1098` installs `with_signal_front`, which adds `ColdStartGate` (`service_signal_front.py:735`). `_Sam3Signals.counters()` passes `load=service.load_reading()` (`sam3_service.py:1027`). Front, recorder and hook are all wired.
2. `Sam3ManagedService.load_reading()` (`sam3_service.py:414-433`) builds its parts only from `self._adapters`. That dict is empty at construction (`:276`). An adapter is created lazily, inside the first request, by `self._adapter_factory(slot)` (`:589-599`).
3. `combine_loads([])` returns `None` (`service_cold_start.py:105-107`). `ColdStartRecorder.open` returns no ticket when `load is None` (`service_cold_start.py:179-186`), and `ColdStartGate._open` then passes the request through unrecorded (`service_signal_front.py:619-622`).
4. The first request creates the adapter and its worker spawn raises `startups_total` to 1 (`sam3_process.py:535-539`). Nobody holds a ticket, so `close()` records nothing. `cold_starts_total` stays 0 and the harness reports `measurement_missing`.

The window log matches: probe HTTP 200 in 29.3 s, GPU peak 1,896 MiB, `cold_starts_total 0`, `seconds_last null` (`tasks/R3_GPU_ROUND4_TASK.md:230`, D6).

The note there says "the service does not count its loads". That is imprecise. `Sam3ProcessAdapter.startups_total` counts them, and the `load_reading` code comment ("in-process adapter does not count its loads") describes the no-adapter-yet case differently from what actually happens. The adapter does count; the service just cannot see it before the adapter exists. Adapters stay in `_adapters` after release (no `del`; `_release_adapter` only unloads, `:879-896`), so cold periods after the first would record. Only the first one, which the harness requires, is lost.

Not the cause, checked:

- The harness field read: `cold_start_harness.py:396-406` reads `signals.cold_start.cold_starts_total` / `seconds_last` exactly as the other services publish them.
- The load count: it is correct once an adapter exists (`tests/unit/test_sam3_process.py:270-275` and `:343-347`).
- The commit order: the recorder landed in `3acd93c3` (12:19) before the 20:xx window, so this is not a stale-code run.

### How a working service wires it

- Editor (`editor_service.py:722-740`): `load_reading()` reads `self._registries` backends, which exist from construction, so the count is visible at the first admission. The window measured SDXL and FLUX.2 through it.
- Qwen (`qwen_service.py:873-879`): `self._supervisors`, built eagerly.
- DINO, OCR and embedding return a `LoadReading` unconditionally (`dino_service.py:82`, `ocr_service.py:96`, `managed_embeddings.py:285`), with `0` loads before the first one.

### Sibling sweep

- A service whose reading is built from lazily created members and can be `None` before the first request is the same class of gap. In the files grepped (`sam3_service`, `editor_service`, `qwen_service`, `dino_service`, `ocr_service`, `managed_embeddings`), only SAM 3 creates its counting members lazily.
- The correction/jobs API and the knowledge service were not in the S6 set (`correction_jobs_api.py` mentions the front only). They are `not_run` here, not claimed clean.
- Editor `load_reading` can still return `None` when a backend is not a process adapter. That is intended, and the window measured it.
- Step 1 adds a guard test so no service built through its `*_from_settings` factory reads `None` before its first request (SAM 3 here; other services get a one-line assertion where the test fixture already exists).

### Minimal fix plan

One production change, in `Sam3ManagedService`:

1. Add a keyword-only constructor argument `counts_worker_loads: bool = False`. `sam3_service_from_settings` (`:964`) passes `True` because its factory always returns `Sam3ProcessAdapter` (`:972`). Injected test factories keep today's behaviour: unmeasured, `None`.
2. `load_reading()`: when `counts_worker_loads` is true, build one part per configured slot (`range(config.worker_count)`). A slot with an adapter yields `(adapter.startups_total, adapter.snapshot().last_startup_seconds)`. A slot without one yields `(0, None)`. Scope stays `worker_spawn_to_ready`, with `_slowest` once `worker_count` > 1, so the label does not change between the zero reading and the later one.
3. When the flag is false, keep today's behaviour exactly.

Nothing else changes. Not changed: the recorder, the front, the harness, the process adapter, and the wire shape (`cold_start` block keys are unchanged).

The cold period now opens at the first admission (`loaded` false, `loading` false, `load.loads_total` 0). It closes on the 2xx answer with `loads_total` 1, so `cold_starts_total` is 1 and `seconds_last` is the first-request duration. This includes a `not_detected` 200, like the window's probe.

Why not create the adapter eagerly: that moves a lease, a log file and a process-ownership object into service start-up and changes the lifecycle rule "load on demand" (CLAUDE.md section 8). The flag keeps lazy creation.

### Tests

CPU, labelled doubles, no GPU:

1. **Unit, double:** a `Sam3ManagedService` with `counts_worker_loads=True` and a fake `Sam3ProcessAdapter` subclass (`startups_total`, `snapshot().last_startup_seconds`). Before any request `load_reading()` is `LoadReading(0, None, "worker_spawn_to_ready")`. After one batch it is `(1, t, ...)`. Also checks `worker_count=2` gives the `_slowest` scope both before and after.
2. **Refusal/default:** `counts_worker_loads=False` (the default) with a non-process factory returns `None`, so an in-process adapter stays unmeasured (existing behaviour pinned).
3. **Front test with a double (tests the ColdStartGate path):** a fake-clock `SignalContext` app over the service double. The first POST gives `cold_starts_total` 1 and `seconds_last` set. A second warm request does not add one. A failed first request (non-2xx) records nothing.
4. **One real-producer test:** a real `Sam3ProcessAdapter` with the project's existing CPU-only worker stub used by `tests/unit/test_sam3_process.py:270-275`, run through `Sam3ManagedService` and the real `create_sam3_app`. It proves `startups_total` flows into `signals.cold_start`. If that stub cannot run the full app without a model, `not_run` with the reason, and the double test 3 stands (labelled, not live evidence).
5. **Mutants (3-10, changed lines only):** flag default flipped; zero part dropped; `(0, None)` replaced by skipping the slot; scope without `_slowest`.
6. Property test: not needed (no parser or grammar).

### Live re-measure (PM, after the window)

- Preconditions: GPU free, no other model service resident (`gpu-live-run` skill preflight), the S6 SAM 3 keyless loopback profile `configs/evaluation/r3-w4-s6-sam3.local.yaml` (derived by `evidence/make_s6_loopback_profiles.py`) still present. The task file notes it is deleted "after S6 completes", so the PM regenerates it from the generator if gone.
- Command: the S6 harness for `sam3` only (the same invocation the window used for `s6/sam3-measurement-missing.json`; the exact line is in `runs/r3-gpu4/20261017-w4/logs/s6-sam3.log`).
- Expected: `cold_starts_total` 1 per cycle, 3 cycles, load scope `worker_spawn_to_ready`, first request about 29 s (window probe 29.3 s), GPU peak about 1.9 GiB, `complete true`. Teardown: GPU back to 0, no child left (the harness's own `child_not_reaped` check).
- A result that differs (e.g. still 0) means the root cause is wrong; stop and report rather than patching further.

### Configuration impact

- **Code gets no new deployment choice.** `counts_worker_loads` is not a user value: it states a fact about the factory the service was built with (artifact-bound/protocol-bound), set only in `sam3_service_from_settings`. It is not in any profile and has no override path by design.
- Cold-start timeouts, worker counts, the startup timeout and the persistent/warm policy keep their existing profile fields (`segmentation.*`). Not touched.
- Audit rows: model/variant, provider/path, device/dtype, workers, geometry, retries and deadlines, cache/temp/output paths, lifecycle: all unchanged, `n/a` with this reason. Every literal in the changed path is classified at completion: `"worker_spawn_to_ready"` is `protocol-bound` (an existing label), `0`/`None` are `protocol-bound` (the "no load yet" reading).
- The refusal test is the default-`False` test above, and the non-default override test is the `True` test.

### Risks

- A zero reading on a service that never creates a process adapter would claim "countable" when it is not. The flag, set only by the settings factory, prevents it.
- A first request that is a 2xx with no load (impossible here: every SAM 3 batch spawns a worker unless one is warm) would record nothing, which is the intended recorder rule.
- `persistent` (warm pool) profiles: a warm resident child makes `loaded` true, so no cold period opens. Unchanged and correct.
- Concurrency: two simultaneous first requests: one opener, one joiner, per recorder rules. Unchanged.
- The S6 `not_run` for SAM 3 stays until the re-measure; do not edit the closed S6 evidence.

### Questions (ranked, with proposed answers)

1. **Fix at the service rather than make the recorder accept `load is None`?** Proposed: service. The recorder rule "an uncountable service records nothing" is a deliberate fail-closed rule (`service_cold_start.py:11-16`).
2. **Eager vs lazy adapter creation?** Proposed: keep lazy; use the flag (see above).
3. **May the re-measure be a single 3-cycle SAM 3 run, or does the whole S6 set repeat?** Proposed: SAM 3 only; the other six are already `complete`.
4. **Does the guard test across other services belong in this task?** Proposed: only where a fixture already exists; the correction API and knowledge service are a separate sweep.
5. **Doc update (R-254/R-255 wording, the "does not count its loads" statement in the ROUND4 task note)?** Proposed: at acceptance only, by the PM (PM-owned `STATUS.md`/`ROUND4` file; correct the imprecise D6 wording there).

### Finish line (checkable)

- `load_reading()` on a fresh `counts_worker_loads=True` service returns `LoadReading(0, None, "worker_spawn_to_ready")` (test 1).
- A first 2xx request through the front sets `signals.cold_start.cold_starts_total` to 1 and `seconds_last` to a finite number; a warm second one leaves it at 1; a failed first one leaves it at 0 (test 3).
- With the flag false, behaviour is unchanged (test 2).
- Focused tests pass (`tests/unit/test_sam3_service.py`, `test_sam3_process.py`, `test_service_cold_start.py`, `test_cold_start_harness.py`) via the test-slot limiter, at most 2 workers; `ruff format --check`, `ruff check`, mypy once each.
- The live re-measure reports `complete true`, 3/3 cycles, or is `not_run` with a reason; no process left running; scratch under `.tmp/r3-sam3-coldstart/` removed.

## Steps

Step 0 approved by the PM (answers Q1-Q5 as proposed).

### Attempt 1 (Sonnet implementer; no Git writes)

- **Production change** (`src/image_correction/sam3_service.py`): keyword-only `counts_worker_loads: bool = False` on `Sam3ManagedService`; `load_reading()` with the flag builds one part per configured slot, `(0, None)` for a slot without an adapter, else `(startups_total, last_startup_seconds)`; flag false keeps the old list (only existing process adapters, else `None`). `sam3_service_from_settings` passes `True`. Docstring and comment updated.
- **Tests added**, all CPU, labelled doubles except the last:
  - `test_sam3_service.py`: zero reading then `(1, 0.25)` (test 1); pool scope `_slowest` before and after; default `False` stays `None` and a non-process adapter never counts; the settings factory builds a counting service with no adapter (pins the wiring); front: first 2xx gives `cold_starts_total` 1 with finite `seconds_last`, a cold request after unload gives 2, a warm resident one stays 1, a failed first (500 after a counted start) stays 0 (test 3).
  - `test_sam3_process.py::test_a_real_worker_start_reaches_the_cold_start_block_of_the_real_app` (test 4): real `Sam3ProcessAdapter` subclass `FixtureAdapter` (real CPU child, fixture worker, no model) behind the real `create_sam3_app`. It proves wiring, not a SAM 3 load time.
- **Checks run once:** `ruff format --check` on the three changed files: "3 files already formatted"; `ruff check`: "All checks passed!"; mypy (`files = src/image_correction`) win32 and linux: "Success: no issues found in 382 source files" each.
- **pytest** (after the PM corrected the gate to "no `step.ps1`, no RAM threshold"; two waiting runners had never started it), via `test_slot`, `-n 2`, focused files: first run `6 failed, 310 passed in 33.01s` over the four files. Root cause of the 6 failures: my double `CountingProcessAdapter` inherited the real `close()`, which needs `_state_lock` (not set because the double skips `__init__`); fixed by overriding `close()` in the double (test code only). Rerun of `tests/unit/test_sam3_service.py` only (the other three files passed unchanged): `20 passed in 4.50s`; `ruff format --check`: "1 file already formatted", `ruff check`: "All checks passed!". The real-producer test in `test_sam3_process.py` passed in the first run. Logs: `.tmp/r3-sam3-coldstart/pytest-focused.log`, `pytest-service.log`.
- **Mutants** (scratch copy, `test_sam3_service.py` only): `flag_default_true` killed (1 failed); `zero_part_dropped` killed (6 failed); `slot_range_one` (scope loses `_slowest`) killed (1 failed); `factory_flag_dropped` killed (1 failed). 4 of 4 killed, none survived.

### Configuration audit (attempt 1)

| Item | Result |
| --- | --- |
| `counts_worker_loads` | not a user value; states the factory's fact; `artifact-bound`; set only in `sam3_service_from_settings`; no profile field, no override path by design |
| Non-default override test | the `True` tests (test 1, pool, front) |
| Refusal/default test | default `False` returns `None` for a non-counting factory |
| `"worker_spawn_to_ready"`, `0`, `None` | `protocol-bound` (existing label, "no load yet" reading) |
| `0.25` in tests | `test-only` |
| Model, provider, device/dtype, workers, geometry, retries, deadlines, paths, lifecycle | `n/a`, unchanged |

### Research evidence

| Question | Source | Finding |
| --- | --- | --- |
| Why was the first cold start lost? | code inspection: `sam3_service.py` (`_adapters` empty at construction, lazy factory), `service_cold_start.py` `combine_loads`/`ColdStartRecorder.open`, `service_signal_front.py` `ColdStartGate._open` | an empty adapter dict gives `load None`, so no ticket opens |
| Does the process adapter count starts? | `sam3_process.py` `startups_total`, `snapshot().last_startup_seconds` | yes, once the adapter exists |
| Live behaviour | none | `not_run`; PM re-measure after the window |

### Follow-up line (Q4)

- Sweep the correction/jobs API and the knowledge service for a `load_reading` that is `None` before the first request; `not_run` here.

### Handoff

- **Current status:** done and green: focused tests, 4/4 mutants killed, ruff and mypy clean. The live SAM 3 re-measure is the PM's (`not_run` here); the `test_sam3_process.py` test uses a CPU fixture worker, not a model.
- **Already done:** see above. Scratch removed; only the two small pytest logs remain under `.tmp/r3-sam3-coldstart/`.
- **Next agent must do:** PM integration (commit, docs at acceptance, live 3-cycle SAM 3 re-measure); the Q4 sweep line above.
- **Must not be repeated:** the focused pytest set, mutants, ruff and mypy on these bytes.
