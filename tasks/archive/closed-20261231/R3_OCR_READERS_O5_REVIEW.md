> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R3-OCR-READERS O5 review (Claude, fresh reviewer 1 of 2; decision 112 single pass)

Scope: whole task (O1-O4), `git diff r3-batch-20261011...bea53812`, read-only. R-254, R-255; decisions 315, 364, 366, 368, 370, 110.

**Verdict: RETURN.** There are four P2 findings: D1, D2, D3 and D10. Every other dimension is clean or P3 (see the coverage table).

## Step 0 (read-only role; I continued without waiting)

- **Unknowns:**
  - whether the O4 F2 fix covers the sibling "killed while busy" stop path;
  - whether uvicorn `limit_concurrency = cap + 1` really keeps the signal routes outside the cap;
  - how Windows orphans behave without a Job object;
  - how `venv_path` handles case and links.
- **Questions:** none blocking (read-only role).
- **Plan:**
  1. Read the task file, the service-signals note, all `ocr_*` sources and the config, preflight and test diffs.
  2. Probe the riskiest paths with the labelled fake worker in a scratch file under `.tmp/r3-review/ocr/`.
  3. Run the changed tests once through the limiter.
- **Finish line:** this file, with findings, a coverage table, the verdict and the recall queries; scratch deleted.

## Evidence run

- **Interpreter:** canonical `.venv` with `PYTHONNOUSERSITE=1`, `PYTHONDONTWRITEBYTECODE=1`, `PYTHONPATH` and `-o pythonpath` set to the worktree `src`. The import origin was asserted as the worktree `src`. Every run went through `tools/agent-workflow/test_slot.py`, with basetemp, TEMP and TMP under `.tmp/r3-review/ocr/tmp`.
- **Changed tests, run once with `-n 2`:**
  - `tests/unit/test_ocr_*.py` (17 files);
  - `test_config_effect_gates.py`, `test_gpu_preflight.py`, `test_gpu_preflight_entry_points.py`, `test_requirement_pins.py`, `test_wp12_service_profiles.py`.
  - Result: **898 passed, 2 skipped** in 23.9 s. The two skips are `test_ocr_artifacts.py:134,159`: symlink privilege on this account, as expected.
- **Reviewer probe** (scratch, labelled fake worker, CPU only; deleted): 6 passed in 1.7 s.
  - `PROBE_D1 cleanup_failed ['acquire','release'] gone idle`
  - `PROBE_D4 .VENV / .Venv/ocr / MODELS/ocr-venv / Runs/x / .Secrets/x` were all `ACCEPTED`.
- **Not run:**
  - Ruff and mypy: the author's run stands (decision 111).
  - Full suite: worktree rule.
  - Reviewer mutants: 0 sampled. The D1 probe already shows the riskiest untested branch, and each finding below asks for a test that kills it.
  - GPU and live tests: excluded by the brief. The O4 live runs were read as evidence only.

## Findings

### D1 P2: a CUDA worker killed inside a batch at stop turns a clean stop into `cleanup_failed` (reproduced)

- **Where:** `src/image_correction/ocr_supervisor.py:600-605` together with `:288-290` and `:576`.
- **Input:** a CUDA profile (the probe used the tracked `gpu_supervisor` helper with the `cuda_free` fixture). The fake worker is in `hang` mode, one batch is in flight, and then `supervisor.stop()` is called. In production this happens on the `OcrService._close` timeout path (`ocr_service.py:380-383`, which calls `_unload` and then `stop`) whenever a batch outlives `cleanup_timeout_seconds`.
- **Observed:**
  - `kill_release` returns `Release(-1, -1, exited=True)`.
  - The child is reaped, and the lease is released (events `['acquire','release']`).
  - Even so, the allocator filter (`device == "cuda" and child.worker_pid is not None`) matches the killed child. The `reserved_bytes < 0` check then raises `cleanup_failed`.
  - `_unload` sets `_fault = "cleanup_failed"` (`ocr_service.py:366`). `close` raises, `/health` turns 503 `unavailable`, and `/ready` stays 503 for good.
- **Expected:** the profile's `release_proof: process_exit` says a proven exit is the release. A killed busy worker cannot send an allocator report, so the stop should succeed.
- **Impact:** every slow-batch shutdown or drain on GPU reports a release failure that did not happen. This poisons the evidence: a real leak and a clean kill look the same. It also makes an orchestrator treat a normal SIGTERM as a crash.
- **Bug class:** an evidence check applied to a unit that never produced the evidence. This is the same class as O4 F2 (the refused-start child, fixed only for `worker_pid is None`).
- **Siblings probed:**
  - refused start: fixed by F2;
  - CPU busy kill: excluded by the device filter;
  - idle close: real report;
  - `_replace` kill: does not check the allocator.
  - The busy GPU kill was the only sibling left open. No tracked test covers a CUDA busy stop (`test_stop_kills_a_worker_inside_a_batch` is CPU only).
- **Minimal fix:**
  - Check the allocator only for children that sent a `closed` report, for example by filtering on `child.spec.slot not in busy` or by giving `Release` an explicit `reported` flag.
  - Add a CUDA busy-stop test that asserts no error, the lease released and the exit proven.

### D2 P2: uvicorn `limit_concurrency = cap + 1` does not keep the signal routes outside the cap (reasoned, from the installed source)

- **Where:** `src/image_correction/ocr_server.py:339`, together with uvicorn 0.52.4 `protocols/http/h11_impl.py:224-229` (the same rule is at `httptools_impl.py:267-269`).
- **How uvicorn counts:** it answers its own plain-text `503 Service Unavailable` when `len(self.connections) >= limit or len(self.tasks) >= limit`. `connections` gains an entry in `connection_made` (line 95) and loses it only in `connection_lost` (lines 108, 290). Idle keep-alive connections therefore count. Every OCR profile keeps connections alive for 5 s.
- **Input:** an 8 GB profile with `max_concurrent_requests: 2`, so the uvicorn limit is 3. Two OCR requests are in flight. Then two probes arrive at once (a load balancer `/health` and an autoscaler `/ready`), or a single probe arrives while one idle keep-alive connection from a finished client is still open.
- **Observed (from the code path):** the third open connection makes uvicorn answer `/health` and `/ready` with a plain-text 503 "Service Unavailable" before the app runs. That body is not the contract's `{"status": ...}` JSON. Liveness then depends on load, which service-signals/1 forbids, and `saturated` never reaches the caller. A client with a connection pool also loses OCR admission to its own idle connections.
- **Expected:** `/health` is load-independent and the signal routes stay outside the request cap (task decision O3(4); `docs/note/R3-service-scaling-design.md` section 2).
- **Why tests miss it:** `test_saturation_is_visible_on_the_ready_route_and_a_full_service_answers_busy` uses `httpx.ASGITransport` with no uvicorn. `test_serve_hands_every_listener_value…` only checks `captured["limit_concurrency"] == 4`.
- **Bug class:** a server-level limit counting a different unit (connections) than the app-level cap (requests).
- **Siblings checked:** `OcrBoundary` counts requests correctly. `timeout_keep_alive` makes the problem worse. The DINO and other fronts with the same `+1` pattern are outside this scope; flag them to the PM.
- **Minimal fix:** drop `limit_concurrency` (`OcrBoundary` already enforces the request cap, and backlog bounds the sockets), or make it a separate validated listener value. Add a test with a real loopback uvicorn that holds N slow requests and idle keep-alive connections, then probes `/health` and `/ready`.

### D3 P2: no Windows Job object or Linux parent-death signal for the reader workers; the lease can drop while VRAM is still held (reasoned)

- **Where:** `src/image_correction/ocr_supervisor.py:146-160`, the `Popen` call (`CREATE_NEW_PROCESS_GROUP | CREATE_NO_WINDOW` or `start_new_session`). Read together with `gpu_lease.py:208-217`, whose docstring says "Windows byte-range locks are not inheritable (the Job kills the tree with the service)".
- **Input:** the 8 GB Windows host. The front process crashes or is killed (Task Manager, OOM, `taskkill /PID <front>`) while a worker is loading weights or inside `adapter.run`.
- **Observed (reasoned):**
  - The front's msvcrt lock dies with its handle, so the host lease is free at once.
  - The worker is in a new process group with no Job, so it survives. It sees stdin EOF only between frames (`ocr_worker_core.py:246-251`), so it holds up to its 5 GiB cap until the current load or batch ends. There is no worker-side deadline.
  - Another GPU service on the same host takes the free lease and loads onto an 8 GB card that is still occupied, which can cause an OOM or the `resource_unavailable` admission check.
  - On Linux, the inherited flock descriptors keep the lease until the child exits, so the exclusion holds there. There is still no parent-death signal, so the orphan runs to the end of its batch.
- **Expected:** the platform contract the lease relies on. Sibling services already provide it: `sam3_process_ownership.WindowsJob` (KILL_ON_JOB_CLOSE) and `establish_linux_parent_death`.
- **Bug class:** a process-ownership guarantee that the lease design assumes but the new spawner does not establish.
- **Siblings checked:**
  - `kill_tree` uses `taskkill /T` (falling back to `killpg`), which covers only a living front.
  - `reap` falls back to the pid check of the real worker (it fails closed and strands).
  - Bare `taskkill` is resolved through PATH, the same as `llama_build.py:530` (noted, not a finding).
- **Minimal fix:** assign each child, including the venv launcher's grandchild, to a `WindowsJob` with KILL_ON_JOB_CLOSE that the supervisor owns. Call `establish_linux_parent_death` in the worker, or pass it via `preexec`. Add a CPU test that kills a fake front and asserts the worker is gone within a bound.

### D10 P2: `resources.share` is accepted with two values that behave the same (ignored setting; reasoned by a full-path grep)

- **Where:**
  - `src/image_correction/ocr_settings.py:29`: `shares=frozenset({"exclusive","time_shared"})`.
  - `resource_settings.py:141`: the only reader of `share` outside the CPU rule.
  - `ocr_supervisor.py:378-379,449-455`: the lease is always taken on CUDA.
- **Input:** an H200 profile with `share: exclusive` (passes validation).
- **Observed:**
  - The behaviour is identical to `time_shared`. The supervisor takes the host lease and releases it on every drain (`unload: on_drain`), so another service can claim the GPU between OCR loads.
  - No code reads `share` beyond the capability membership check.
  - The audit row (`R3_OCR_READERS_TASK.md:249`) still says `planned`, with no override test.
- **Expected:** `exclusive` means the service "claims the GPU alone" (`R3-service-resources-audit.md:75,81,97`). Either it has that effect, or it is refused until B2 provides the ledger.
- **Impact:** a deployment choice that is silently ignored, which is a failure under the CLAUDE.md non-negotiable gate. No committed CUDA profile uses `exclusive` today: the CPU and VLM profiles must say `exclusive` by the CPU rule, so they are unaffected.
- **Bug class:** an enum value admitted by capability but without behaviour.
- **Siblings checked:**
  - `cap` (`allocator_fraction` and `none`) has an effect, through `prepare_device` and the VLM path.
  - `lifecycle.unload` accepts only `on_drain`, with an effect.
  - `release_proof` has an effect, through `process_exit`.
- **Minimal fix:** refuse `share: exclusive` for `device: cuda` in OCR until B2 (keeping it for CPU), or implement it (hold the lease across drains). Then add the override and refusal test and complete row 249.

### D4 P3: the `venv_path` forbidden-area check is case-sensitive and only looks at the raw string (reproduced)

- **Where:** `src/image_correction/ocr_settings.py:39,145-151`. `resolve_runtime_settings` resolves `venv_path` with `approved_directories=None`.
- **Input:** `venv_path` set to `.VENV`, `.Venv/ocr`, `MODELS/ocr-venv`, `Runs/x` or `.Secrets/x`.
- **Observed:** all are accepted. On Windows (case-insensitive) they name forbidden areas. A link or junction inside the root that points into `.venv`, `models` or `runs` also passes, because the check never sees the resolved path.
- **Expected:** refused after normcase and after resolution (CLAUDE.md section 6, covering links, junctions and case).
- **Impact:** this is P3 because containment inside the root still holds and the venv is only executed, never written. The worst case is running a reader from the canonical `.venv` or from `runs/` evidence.
- **Bug class:** a containment rule applied to the spelling instead of the resolved path.
- **Siblings checked:** the `..` and absolute forms are refused. `ocr_artifacts._real_directory` normcases correctly.
- **Minimal fix:** compare `os.path.normcase` of the first component of the resolved path, relative to the root, at resolve time and again in the supervisor. Add tests for case variants and for a junction (junction tests may be skip-marked where links are unavailable).

### D5 P3: the `/health` body is thinner than service-signals/1, and `/health` stays 200 while a reader is stranded until unload sets the fault (reasoned)

- **Where:** `ocr_server.py:225-229`.
- **Observed:** the body is `{"status":"ok"}` or `{"status":"unavailable"}`. It has no `service`, no `protocol_version` and no `reason`.
- **Expected:** the design note's section 2 shape.
- **Impact:** with a stranded reader, `/ready` is correctly 503 but `/health` stays 200 until `_unload` sets `cleanup_failed`. This is eventually consistent and acceptable for liveness; recorded so the documentation states it.
- **Fix:** add the fields, or document the subset in `contracts/README`.

### D6 P3: `close` during an on-demand load waits for the whole worker start (reasoned)

- **Where:** `ocr_service.py:279-288` and `:359-361`.
- **Observed:** `started` is false while loading, so `_unload` does nothing, and `close` waits for the dispatcher up to `worker_start_timeout`. That can be longer than `cleanup_timeout_seconds`.
- **Impact:** the validators already bound it, because worker start must be shorter than the request deadline. Shutdown is late but not stuck.
- **Fix:** cancel the start task on close, since the supervisor's start path already kills a half-started child.

### D7 P3: `_require_room` admits work while a reader is stranded (reasoned)

- **Where:** `ocr_service.py:147-157`.
- **Observed:** `/ready` is 503, but a client that skips readiness is still admitted, and its jobs then fail on a slot-less supervisor.
- **Fix:** refuse with `service_busy` when `stranded_processes > 0`, or document the behaviour.

### D8 P3: the frame-limit ceiling is classified with the wrong reason (reasoned)

- **Where:** `ocr_worker_wire.py:17-19`, together with `config.OcrSettings.worker_frame_max_bytes le=WORKER_MAX_FRAME_BYTES`.
- **Observed:** the comment justifies the cap by the 4 GiB prefix, but the value is 512 MiB. That is a chosen ceiling, not the wire bound.
- **Impact:** under decision 315 it needs a real reason (for example a parser or memory bound) or it has to become `2**32 - 1`.
- **Fix:** restate the reason, or raise the ceiling to the wire limit.

### D9 P3 (docs): stale budget row

- **Where:** `tasks/R3_OCR_READERS_TASK.md:173`.
- **Observed:** it says "tracked examples still 6 GiB (F4)". The PM change to 5 GiB is in `configs/services/ocr-{surya,paddle}-dev-8gb.example.yaml`.
- **Fix:** update the row at acceptance.

## Coverage table

| Dimension | Result | Evidence |
|---|---|---|
| Lifecycle: children, lease, ports, temp | **D1, D3 (P2)**, D6 | probe D1. The lease is released only after reaping; a strand keeps the lease and refuses restart (`ocr_supervisor.py:419-422,586-596`). Temp and cache paths are contained. |
| Supervisor state transitions | clean apart from D1 | start → serving → drain → unload; a transient start code does not set a fault (all three codes parametrized); `_replace` retires to stranded on a failed reap |
| O4 F1-F3 class fixes | F1 clean; **F2 class not closed (D1)**; F3 clean | F1 `SMI_ENVIRONMENT_NAMES` forwards only named variables; F3 clears the cuBLAS workspace via `getattr` (tolerates absence); the real-leak test still fails |
| Wire `ocr-worker-1` | clean (D8 wording) | 4-byte big-endian length, exact field sets, duplicate-key hook, non-finite values refused, depth 16, EOF only at a frame boundary; an oversized result becomes an error frame (stays in step); both Hypothesis properties are meaningful |
| Service front `ocr-v1` vs service-signals/1 | **D2 (P2)**, D5, D7 | `/health` public (GET/HEAD); `/ready` keyed, 503 on draining/closed/failed/stranded; `saturated` only in the body; `OcrBoundary` excludes `SIGNAL_PATHS`; admission ≤ caps at the app level (ASGI tests) |
| Security: key, leaks, containment | clean apart from D4 | every non-`/health` route needs the bearer; a remote bind needs a key (`validate_service_listener`); `/health` has no capacity or model identity; error codes carry no payload; the VLM client uses `trust_env` off, no redirects, bounded reads |
| Platform: termination, `ProgramFiles` | D3 | `taskkill /T /F` and `killpg(SIGKILL)`; `process_alive` uses OpenProcess and WaitForSingleObject; the `ProgramFiles`/`ProgramW6432` fix matches the O4 measurement |
| VLM reader boxes | clean | `ocr_identity.line_boxes_status`: vlm and paddle spotting are `unverified`, surya `supported`, others `none` |
| Configuration (decision 315) | **D10 (P2)**, D8 | no `Literal[1]`; `server_workers` refused by name (safety-bound, `LISTENER_SERVER_WORKERS`); missing keys refused (`test_every_*_is_required`); no `le=` on deployment values except D8; allowlist rows map worker-read keys to the reading functions (honest); the 5 GiB budget plus 1 GiB reserve passes validation (no board check by design; the worker refuses above free minus reserve) |
| Tests | gaps tied to D1, D2, D3, D10 | refusals are asserted; doubles are labelled (`fake_ocr_worker.py`, `fake_ocr_backend.py`); text, grounding and spotting properties are invariant-based, not tautological; O2-O4 mutants (17) all killed |
| Docs the code contradicts | D9; acceptance list below | see below |

**Docs to update at acceptance (none are updated yet, as the workflow requires):**
- README and the docs index; `contracts/README` (the `ocr-v1` wire, `/health` subset); `configs/README`;
- `docs/dependencies-and-environments.md` (the two OCR venvs); `docs/model-storage.md` (`models/ocr`); `docs/gpu-execution.md`; `tests/CPU_GPU_TEST_PLAN.md`;
- a new OCR note in `docs/note/` and its index;
- the Surya correction in `R3-service-resources-audit.md` section 3;
- the `R3-service-scaling-design.md` claims (uvicorn `cap + 1`, `/health` body) after D2 and D5;
- task-file row 173.

## Recall queries run

- `recall.py search "service-signals ready saturated"`
- `recall.py search "ocr worker supervisor lifecycle"`
