> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R3-SERVICE-RESOURCES S6 review (fresh Sonnet 5.5; decisions 112, 130, 315, 418; R-254, R-255; GPU and process lifecycle, high risk)

Delta `e48ed4c9..bef377e2` in worktree `r3-svcres-s6` (branch `r3-svcres-s6-20261017`). Read-only except this file; no Git write; no service, GPU or network started.

## Step 0 (read-only role, decision 336)

- **Unknowns:** none that block. Judged from the brief: the label design of the gauge (target service) is a PM decision pending user review, so I assess soundness, not approval.
- **Plan:** (1) read the S6 task sections, decision 418 and the delta; (2) run the changed test files once through `test_slot`; (3) probe the riskiest paths with the repo's own doubles; (4) at most 3 mutants on a scratch copy; (5) write findings and a coverage table.
- **Finish line:** every brief item 1-7 has a row below; each finding has file:line, probe, observed versus expected, fix; the file ends READY or RETURN.

## Verdict: RETURN (two P2 findings, both small; P3 items are non-blocking)

## Findings (most severe first)

### F1 (P2, test coverage; reproduced by two surviving mutants): no test binds a production client to its gauge name, and three of five cancelled-pause paths are untested

- **Where:** `src/image_correction/sam3_client.py:301,316` (`service="sam3"`), `dino_identity_client.py:153`, `generation_http_client.py:532`, `openai_embeddings.py:542`, `qwen_client.py:646` (the `service=` arguments) and the `run.close()` calls at `sam3_client.py:396`, `dino_identity_client.py:222`, `generation_http_client.py:771`.
- **Probe:** scratch copy `.tmp/s6-rev/mut` (import origin asserted under the copy; unmutated control `122 passed`).
  - **M1:** replace the three `run.close()` calls (SAM 3, DINO, generation) by `pass`. Ran `test_service_demand`, `test_sam3_client`, `test_sam3_client_dispatch`, `test_dino_identity_client`, `test_generation_http_client`, `test_r3_e2e_generation_http`: `321 passed`. **Survived.**
  - **M2:** delete every `service=` argument of the five production pools (SAM 3 twice, DINO, generation, embedding, VLM). Same files plus `test_openai_embeddings`, `test_qwen_client`: `447 passed`. **Survived.**
- **Observed vs expected:** the only tests of the feeding side are `test_service_demand.py` lines 252 and 272, which drive the two SDK dispatchers (sync, async) with a hand-built `service="vlm"` pool. With M2 the correction process exports no `service_demand_waiting` for any service and the whole suite stays green; a swapped name (for example DINO reporting as `sam3`) would also pass. With M1 a cancelled SAM 3, DINO or generation call stays counted as waiting until its deadline, and nothing fails. This is brief item 6 ("every new behaviour has a test that fails without it"), and these are the behaviours the gauge exists for.
- **Fix:** one parametrized test that builds each of the five production clients with a config of its own and asserts the pool's service name (`pool._service`) and that its gauge is `PROCESS_DEMAND`; and one cancel-during-pause test each for the SAM 3 (sync), DINO (async) and generation (async) clients asserting the gauge returns to 0. Re-run M1 and M2: both must be killed.

### F2 (P2, wrong result against the documented behaviour; reproduced with the harness's own double): an attached gateway never reaches the exit-5 branch

- **Where:** `src/image_correction/cold_start_harness.py:454-455` (`measurement_missing` raised before the drain) versus `:464-468` (exit 5 mapped to `stopped_resident`). Docs that promise the other result: `docs/gpu-execution.md` (harness paragraph: "An attached gateway exits 5 ... and is reported as cycle status `stopped_resident`"), task file "Harness" bullet, `implementation-notes.md` ("Harness exit 5").
- **Probe:** `.tmp/s6-rev/probe_attached.py` runs `run_harness` with the test's `FakeRuntime(total_after=0, exit_code=5)`. An attached gateway passes `load=None` (`vlm_backend.py:679-691` sets only `release_proof_none=True`), so `ColdStartRecorder.open` returns `None` and the total stays 0.
  - Observed: `cycles: [{'cycle': 1, 'status': 'failed', 'reason': 'measurement_missing'}]`, `child killed: [True]`, `drain posted: []`.
  - Expected by the docs and the brief: the gateway is drained, exits 5, and the cycle reads `stopped_resident`.
- **Why the tests miss it:** `test_an_attached_gateways_stopped_resident_exit_...` (line 393) and `test_the_report_names_stopped_resident_...` (line 403) use the default `total_after=1`, a measured cold start, which an attached gateway can never publish. The branch is therefore dead for its only real producer, and the harness kills the gateway instead of draining it.
- **Impact:** no false evidence (the cycle fails, no timing). A PM running the harness on `vlm-attached-*` gets `measurement_missing` plus a kill and the documented `stopped_resident` never appears; the S5 "exit 5 is no release" rule is not exercised on the real path.
- **Fix (either):** (a) when the post-request block reads `cold_starts_total == 0` and `seconds_last is None`, still drain without killing, and map exit 5 to `stopped_resident` and any other code to `measurement_missing`; or (b) refuse an attached profile at setup (`setup_refused`, the Step 0 `not_applicable` ruling) and delete the exit-5 branch and wording. In both cases change the two tests to `total_after=0` and correct the three documents.

### F3 (P3, nonblocking; reasoned): an interrupt or an unexpected exception discards the completed cycles, and `_end` is unguarded

- `run_harness` catches only `HarnessError` (`:582`); `main` catches `ConfigurationError, SecretLoadError, OSError, ValueError` (`:887`). `ProcessOwnershipError` (a `RuntimeError`, `sam3_process_ownership.py:20`), `KeyboardInterrupt`, and a `ValueError` from the `nvidia-smi` parse (`:720`, only `OSError`/`SubprocessError` are caught there, so a field such as `[N/A]` is a `ValueError` and surfaces as "refused: setup_refused" after the cycle) all end the run with no report, so measured cycles 1-2 are lost on a failure in cycle 3.
- `_end` (`:544-553`) calls `child.poll()` and `child.kill()` without a guard inside a `finally`; a latched Linux owner (`linux_process_ownership.py` `_require_unlatched`) raises there, which replaces the original reason.
- The child itself is still stopped on an interrupt (the `finally` kills it; on Windows `kill` is `TerminateJobObject`, the whole tree; the job handle closes with `KILL_ON_JOB_CLOSE` at exit). Fix: catch `Exception` per cycle into `_failed(...)` with a fixed reason, and write the partial report in a `finally` in `main`.

### F4 (P3, nonblocking; reasoned): the depth-inventory reason overstates the read bound

- `tests/fixtures/r3_depth_inventory.json` (new `cold_start_harness.py` row) says the answer "is read only up to `_MAX_INFO_BYTES`". `SystemRuntime.get` (`cold_start_harness.py:686-697`) uses non-streaming `client.get`, so httpx buffers the whole body before `len(response.content) > _MAX_INFO_BYTES` is checked; `loads_bounded` bounds depth, not size. The peer is the harness's own child on loopback, so the risk is small. Fix: reword to "refused above `_MAX_INFO_BYTES` after buffering", or stream with a cap as `sdk_dispatch._probe` does.

### F5 (P3, nonblocking; design observation): the gauge label vocabulary does not equal the publishers' `service` labels

- Cardinality and injection are sound: five fixed values (`service_demand.py:21-23`), unknown names refused at pool build and in `begin`, no free text in the exposition (`service_signal_front.py` demand lines). Naming the target is the right key for a scale-from-zero signal.
- But one scrape now carries `service` with two meanings (`service_ready{service="correction"}` against `service_demand_waiting{service="sam3"}`), and the target names (`sam3`, `vlm`, `embedding`, `dino`, `generation`) differ from the fronts' own labels (`sam3-segmentation`, `qwen-vlm-gateway`, `managed-embedding`, `dino`, `local-editor`, `ocr`). An orchestrator needs a mapping that `contracts/README.md` does not state. Editor routes have no pool, so an editor scaled to zero gets no demand signal (already listed as pending decision 2 in the build report). Fix: list the five-name mapping to the fronts' labels in `contracts/README.md`.

## Coverage table (brief items)

| # | Dimension | Result | Evidence |
|---|---|---|---|
| 1 | Configuration (315, 418) | **Clean** | `ScalingSettings` (`config.py:9040` validator): `workload_class` is a two-value `Literal` (not a single-value), `min_replicas`/`idle_period_seconds` are `StrictInt`, `ge=0`, no `le=` and no source ceiling; `latency_gated` with 0 refused naming the three keys; `min_replicas <= max_replicas`; `min_replicas == 0` needs idle `>= 1`; the loader gate refuses a missing or `null` key (`config.py:12264`). Probe `probe_loaders.py`: for the five loaders (generic `sam3`/`vlm`/`embedding`, DINO, OCR) each of the three keys missing or `null` is refused (30 of 30). Overrides (`batch` + 0 + 60, `latency_gated` + 2) are in `test_scaling_scale_to_zero_choice.py` and pass. All 50 committed profiles carry `latency_gated`/1/300 (`git ls-files configs` count 50; the 51st `scaling:` file is the overlay fragment, which is correct). Both attached profiles state that `min_replicas` counts the gateway only (`vlm-attached-vllm.example.yaml:30`, `-sglang`:30). The detector row mirrors `max_replicas`. No effect beyond load-time validation exists and the docs say so ("no launcher reads it yet"). |
| 2 | `service_demand_waiting` | **Clean on exit paths and concurrency; test gap F1; label note F5** | Exits: `send`/`stop` end it in `step`; a raising step ends it (`client_dispatch.py:289-293`); `close()`; `abandon_probe`; the deadline prune. The count is computed from live registrations under a lock, so it cannot be negative (Hypothesis test passes). Lock order is pool lock then gauge lock only; `snapshot` takes just the gauge lock, so no inversion. A `probe_done` failure outside a try (SAM 3 `_probe`) leaves a registration until the call deadline: bounded, not a leak. Only `correction_jobs_api.py:1079` passes the gauge (grep of `demand=`/`PROCESS_DEMAND`). |
| 3 | Harness lifecycle | **One P2 (F2), one P3 (F3); otherwise clean** | Child stopped on failure, timeout (`drain_timeout` then kill), `KeyboardInterrupt` (the `finally` at `:461`); Windows `kill` terminates the job tree, Linux uses the guardian. Timeouts come from the profile (`drain_deadline_seconds` + graceful) or required flags; `_POLL_SECONDS` and `_CLOCK_SLACK_SECONDS` are protocol-bound and bound no deadline; a source-scan test pins this. Probe: contained through `ProjectPaths.resolve`, reserved routes refused, synthetic generators only, `file_sha256` of the bytes actually read and `body_sha256` in the report. No credential: the key is held in memory, child stdio is `DEVNULL`, the report holds hashes and counts, `main` prints reason codes only. `--pause-seconds` is a required flag. Only exit 0 is a release; other codes fail; exit 5 handling is the F2 issue. |
| 4 | Merge resolution | **Clean** | `SignalCounters` keeps `load` (S6) and `release_proof_none` (S5) (`service_signal_front.py:177-185`); `service_drain.py:104,118` still reads `release_proof_none`; `test_service_drain.py` passes; no conflict markers in `src tests configs tasks contracts docs`. |
| 5 | Manifests and depth inventory | **Clean (F4 wording)** | `service_cold_start.py` and `service_demand.py` added to the four manifests next to the modules that import them (`test_evidence_hash_scopes` 93 passed in the run below). The two JSON reads use `loads_bounded`; both inventory rows exist and `test_json_depth` passes. The harness and probe modules are not in a served closure, which is correct. |
| 6 | Tests | **P2 gap F1** | Harness (85), probe, recorder, gauge and scaling tests exist; M3 (a cold opener whose body never finished records) was killed by `test_a_response_that_never_finishes_records_nothing`. M1 and M2 survived. |
| 7 | Docs | **One wrong claim (F2)** | `configs/README.md`, `contracts/README.md`, the design note and `tests/CPU_GPU_TEST_PLAN.md` match the code, except the exit-5 sentence in `docs/gpu-execution.md` and the matching task and notes lines. |

## Evidence

- **Tests (once, through `test_slot`, `-n 2`, worktree `src` on the path, `ANTHROPIC_*` cleared):** `test_json_depth`, `test_evidence_hash_scopes`, `test_auto_reference_off_golden`, `test_cold_start_harness`, `test_cold_start_probe`, `test_correction_signals`, `test_editor_process`, `test_sam3_process`, `test_scaling_scale_to_zero_choice`, `test_service_cold_start`, `test_service_cold_start_wiring`, `test_service_demand`, `test_service_drain`, `test_store_instance`: `821 passed, 21 skipped, 2 warnings in 173.38s`. Skips: 17 in `test_editor_process.py` (need the project-root `.venv` interpreter, absent in a worktree), the symlink-privilege test, the Windows-never-SIGTERM test, two Windows file-replace tests. All `not_run` here, none S6-specific except the editor `startups_total` assertions.
- **Mutants (3, scratch copy, focused tests):** M1 survived (F1); M2 survived (F1); M3 killed.
- **Probes:** `probe_attached.py` (F2, reproduced); `probe_loaders.py` (30 of 30 refusals).
- **Not run:** the full suite and Ubuntu CI (rule 111); ruff, format and mypy (the author ran them once; no suspicion); the real `SystemRuntime` (process, HTTP, `nvidia-smi`) and every Linux path (CPU-only agent); any live cold start.
- **Cleanup:** `.tmp/s6-rev/` deleted; no process started by me remains.

## Fix list for one attempt (decision 112)

1. F1: the parametrized service-name test and three cancel tests; M1 and M2 killed.
2. F2: option (a) or (b), the two tests with `total_after=0`, and the three documents.
3. F3-F5 may be taken in the same pass or left as residual (P3, never fail an attempt).

Re-review scope: the changed lines of the new tests, `run_cycle` (if F2a) or `main` (if F2b), and the three document lines.

**RETURN** (first review; superseded by the delta review below)

## Delta review (fix round 1)

Delta `e8d5bbe7..73907f42`, fresh Sonnet 5.5 reviewer, round 2 of 2 (decisions 112, 130). Read-only except this file; no Git write; no service, GPU or network started.

**Step 0 (read-only role, decision 336):** no blocking unknown. Plan: read both first reviews, the fix-round section and the delta; run the changed test files once through `test_slot`; probe the harness paths with the repo's own double; at most 3 mutants on a scratch copy. Finish line: one row per brief item 1-7, every first-review finding judged, READY or RETURN.

### Verdict: READY (no P0-P2; three P3 items, nonblocking)

Every first-review finding is fixed at its root: Sonnet F1 (production wiring and release-on-cancel now tested), F2 (a zero-count service is drained and its exit read), F3-F5, and Gemini 1-4.

### Findings (decision 112 format; P3 never fails an attempt)

**D1 (P3, reproduced): the service-info byte bound limits wire bytes, not decoded bytes.**
- **Where:** `src/image_correction/cold_start_harness.py:778-786` (`SystemRuntime.get`, `response.iter_bytes()`).
- **Probe:** `.tmp/s6-drev/probe_gzip.py` (a `MockTransport` answering `Content-Encoding: gzip`, 65,251 wire bytes that decode to 64 MiB).
- **Observed:** the read returns `(200, None)` as designed, but the one chunk is decoded whole first: peak traced memory 141.4 MiB, and the request carried `Accept-Encoding: gzip, deflate` (httpx default). **Expected:** what is held stays near `_MAX_INFO_BYTES`.
- **Impact:** small. The peer is the harness's own child on loopback, which does not compress; the new test uses uncompressed chunks. The docs sentence "stops at the first chunk that passes `_MAX_INFO_BYTES`" is true for decoded chunks only.
- **Minimal fix:** read `response.iter_raw()` (no decoding; the service sends identity), or send `Accept-Encoding: identity`.

**D2 (P3, reproduced / reasoned): the interrupt path is exercised for `run_harness` only.**
- (a) `main`'s `if report["interrupted"]: return 130` (`:1007-1009`) and the write of the partial report before it are untested: a grep of both harness test files finds no `130` and no `main` test with an interrupted run (the only `main` calls are the two refusal tests at lines 559 and 564). Removing that block would return 1 and no test would fail (reasoned from grep; not run as a fourth mutant, to stay within the cap of three). Fix: one test that interrupts a run through `main` and asserts exit 130 plus a report file with `interrupted: true`.
- (b) `runtime.hardware()` is evaluated in the report dict (`:692`) after the guarded loop. Probe `.tmp/s6-drev/probe_cycle.py` interrupts at each of the 442 side-effect calls of a clean two-cycle run: the report is lost only at the last call (`hardware`). At every other point each started child is killed or drained and closed once, except where the interrupt hits `child.close` itself (the handle is then released by `KILL_ON_JOB_CLOSE`, the Linux guardian, or exit). Impact: a Ctrl-C during the short `nvidia-smi` query after all cycles drops a complete report. Fix: compute `hardware` before the loop, or inside the guarded block.

**D3 (P3, judgement on the brief's question): swallowing a close error in `_release` is acceptable; a trace would be better.**
- It must not replace the cycle's verdict, and `except Exception` does not swallow `KeyboardInterrupt`. After a swallowed error nothing outlives the harness: Windows `_JobChild.close` attempts `job.close()` in a `finally` even when `process.close()` raises (`KILL_ON_JOB_CLOSE`; `sam3_process_ownership.py:339,465`). Linux `LinuxOwnedProcess.close` refuses only before verified reaping (`linux_process_ownership.py:739`); the guardian then ends the tree when the harness exits, and a failure ends the run at once.
- Cost: the report says nothing when a close failed on a measured cycle. Optional: a `handles_closed: false` field on the cycle. Left to the PM (the author's Open 1).

### Coverage table (brief items)

| # | Dimension | Result | Evidence |
|---|---|---|---|
| 1 | Zero-count service drained, not killed | **Clean** | `_measure` `:515-539`. Probe cases (`probe_cycle.py`): zero-count with a service that ignores the drain -> `drain_timeout` and killed; drain POST timeout -> `drain_timeout` and killed; exit 5 -> `stopped_resident`, not killed; exit 0 -> `measurement_missing`; exit 0 with a tree left -> `child_not_reaped`; child gone before the drain -> `child_exited_before_ready`; every case `closed == 1`. (The drain-500 case shows `killed False` only because the double marks the child drained before it answers; a real child still running is killed by `_end`: reasoned.) Bounds: `drain_timeout_seconds` and `request_timeout_seconds` are required flags (`:937-938`), no source value; `_POLL_SECONDS` bounds no deadline. More than one counted is still refused before the drain. The inconsistency check skips only when `seconds_last` is `None`, which `_block` ties to a zero total (`:410`). Windows: `kill` is `TerminateJobObject` and `close` ends a running tree then closes the job; Linux: guardian `kill`, `close` after verified reaping. |
| 2 | Interrupt, exit 130 | **Clean in `run_harness`; D2 for `main` and `hardware`** | `run_harness` `:639-675`; mutant C killed; probe over all 442 interrupt points. The window between `run_cycle` returning and `running = 0` could relabel a finished cycle `interrupted` (conservative, no false pass). |
| 3 | Timeout classes | **Clean** | `is_request_timeout` `:296`. Installed `httpx` 0.28.1 and `httpx2` 2.12.0 (`probe_meta.py`): both `TimeoutException` MROs run `TimeoutException > TransportError > ...` with no builtin `TimeoutError`; `ConnectError` is not a timeout in either (not misread; a `ConnectTimeout` is a timeout and reads `request_timeout`). `httpx2` is a guaranteed import: `requirements.txt:18` `openai==3.13.0` requires `httpx2<3,>=2.7.0`, and `client_dispatch.py` already imports it. Mutant B killed by the timeout cases. |
| 4 | Streamed service-info read | **Real for wire bytes; D1 for decoded bytes** | `:775-793`; the 1,000-chunk test passes; gzip probe in D1. |
| 5 | Gauge label rename | **Clean** | The five values equal the fronts' own labels: `sam3_service.py:1088`, `vlm_gateway.py:324`, `embedding_server.py:395` (`endpoint_identity.EMBEDDING_SERVICE`), `dino_server.py:275`, `editor_service.py:2055`. All six `service=` sites carry the new names. A grep of `src tests docs contracts configs scripts tools` finds no consumer of `sam3`/`vlm`/`embedding`/`generation` as a demand label (the `service="sam3"`/`"vlm"` hits in `test_b3_*` are unrelated). Docs and contract name the new values. |
| 6 | Ownership handles | **Clean (D3)** | `run_cycle` closes in a `finally` after `_measure` for every post-spawn exit; a failed spawn has no handle (`_spawn_windows` closes the job on `BaseException`, `:746-748`). `tree_reaped()` is read before `_release`. |
| 7 | `gpu_unreadable` | **Clean** | Raised as `HarnessError` in `gpu_used_mib` (`:822-825`). Its only callers are `run_cycle` before spawn (no child exists; `run_harness` records the reason) and `_measure` after the drain (child already exited; closed in `finally`); `hardware()` has its own `ValueError` guard; no caller in the probe module or elsewhere (grep). A missing or stuck `nvidia-smi` stays `None`. |
| - | Regression in the changed lines | **None found** | Tests below. The reason list, the `interrupted` field and the docs agree with the code (`docs/gpu-execution.md`, `contracts/README.md`, `implementation-notes.md`, `tests/CPU_GPU_TEST_PLAN.md`); schema `service-cold-start-report/1` has no other consumer (grep), so the added field breaks nothing. |

### Evidence

- **Tests (once, through `test_slot`, `-n 2`, worktree `src` on the path, `ANTHROPIC_*` cleared):** `test_cold_start_harness`, `test_service_demand`, `test_service_demand_clients`, `test_json_depth`: `333 passed, 2 warnings in 36.13s`.
- **Mutants (3, scratch copy, `test_cold_start_harness.py` only; control `155 passed`):** A (the inconsistency comparison runs on a `None` figure) killed; B (drain timeout read as refusal) killed by the timeout-class cases; C (finished cycle not cleared from `running`) killed by the pause-interrupt test. 3 of 3 killed.
- **Probes:** `probe_cycle.py` (harness paths, 442 interrupt points), `probe_gzip.py` (D1), `probe_meta.py` (library classes).
- **Not run:** the full suite and Ubuntu CI (rule 111); ruff, format and mypy (the author ran them once; no suspicion); the real `SystemRuntime` spawn, `nvidia-smi` and HTTP, and every Linux path (CPU-only agent); any live cold start.
- **Cleanup:** `.tmp/s6-drev/` deleted; no process started by me remains.

**READY**
