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

**RETURN**
