> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R3-SERVICE-RESOURCES S5 integration with S3: review (decisions 112, 130; R-254, R-255)

Reviewer: fresh Sonnet 5.5, read-only. Worktree `r3-svcres-s5`, merge `b9643020` (parents S5 `8dfa2b74`, S3 `1577dfd3`). Scope: `git show --remerge-diff b9643020` plus `### S5 integration with S3` in `tasks/R3_SERVICE_RESOURCES_TASK.md`.

**Step 0 (read-only role):** unknowns: none that block (pending user decisions 1-3 of the implementer are recorded below, not re-asked). Plan: read the remerge diff and the dispatch code paths, run the changed test files once, sample 3 mutants, write this file. Finish line: every brief item has a verdict in the coverage table.

## Verdict

**READY.** No P0-P2 finding. Three P3 observations (nonblocking) and one unprobed note.

## Evidence

| Check | Command or probe | Result |
|---|---|---|
| Changed test files, once | `test_slot` + `.venv` python, worktree `src` on `PYTHONPATH` and `-o pythonpath`, import origin asserted under the worktree, `ANTHROPIC_*` cleared, `-n 2`: `test_vlm_backend_dispatch`, `_config`, `_protocol`, `_gateway`, `test_client_dispatch`, `test_sdk_dispatch`, `test_auto_reference_off_golden` | `851 passed, 2 warnings in 13.18s` |
| Mutants (scratch copy of `src tests prompts configs contracts scripts tasks`, origin asserted, six focused files, `-x -n 2`) | M1 `AsyncSdkDispatcher.call`: `exclude_for_call=False` (the line the implementer did not mutation-run) | killed: `test_the_async_dispatcher_excludes_the_endpoint_the_same_way` |
| | M2 `config.py:1541` attached gateway no longer capped at one endpoint (`else None`) | killed: `test_the_attached_mode_matrix_refuses_what_the_gateway_cannot_own[... accepts 1 endpoint]` |
| | M3 `vlm_backend.py:597` the chat code ignores the protocol fault (`in {REASON_IDENTITY, REASON_VERSION}`) | killed: `test_a_not_ready_reading_refuses_the_lease_with_a_fixed_code[... backend_identity_mismatch]` |
| Ruff / mypy | not rerun (no concrete suspicion; the implementer's results stand) | `not_run`, superseded |
| Scratch | `.tmp/s5-int-review` removed; nothing left running; no Git write | done |

## Findings

All P3 (never block, decision 112). Evidence is `reasoned` from the full path unless stated.

### F1 (P3) A transient non-HTTP surprise in one poll cycle now reads as a no-wait fault

- **Where:** `vlm_backend.py:365-368` (catch-all gives `REASON_PROTOCOL`), `:78` `_FAULT_REASONS`, `:597` chat code.
- **Path:** a poll cycle raises something that is not `httpx.HTTPError`, `OSError`, `BackendProtocolError` or `_ProbeTooLargeError` (for example `MemoryError`, `RecursionError`, or a library error that is not an `HTTPError`). The reading is `backend_protocol_error`, now a fault. Until the next poll, chat answers 503 `backend_identity_mismatch` without `Retry-After`, one WARNING is logged, and the S3 client excludes the endpoint for the call.
- **Observed versus expected:** before the merge it was 503 `upstream_unavailable` with `Retry-After`, and a lone client waited and retried. Now a lone client fails at once. The reading is replaced on the next poll, so the blip lasts one cycle.
- **Impact:** low. The class is rare and self-healing, and the implementer lists it as pending user decision (3). The code name `backend_identity_mismatch` also names a cause that did not occur; `backend.reason` carries the true one.
- **Minimal fix (optional):** leave the catch-all transient and make only the named parser and size paths faults. This is a product decision, not a defect.

### F2 (P3) Per-call exclusion has no memory across calls when `readings: none`

- **Where:** `client_dispatch.py:468-479` (`finish`): the cooldown is set only `if pool.polling or advice is not None`; `:254` `_excluded_urls` is per run.
- **Path:** a multi-endpoint pool with `readings: none` and one mismatched replica. The 503 mismatch carries no advice, so there is no cooldown, and the mismatched replica has `in_flight == 0`. A new call can choose it first under `least_loaded` and pay one wasted round trip before moving on (a pure-compute `refused_before_start` goes to `resend_any_endpoint`).
- **Decision on the brief question (per-call versus per-pool):** per-call is sound. A per-pool flag would need its own recovery path after the operator fixes the backend. The pool already has one for `readings: service_signals` (the `/ready` poll and cooldown). The only cost is the extra attempt per call on `readings: none`, which is also true of any other failing replica in S3. A call never reaches an excluded endpoint again, and no paid or job call goes elsewhere (see item 1 below).
- **Impact:** one wasted request per call. No wrong result, nothing stranded.

### F3 (P3) The paid and job "never elsewhere after a refusal" rule has no deterministic test

- **Where:** `tests/unit/test_client_dispatch.py:847-954` (the property) and `test_vlm_backend_dispatch.py` (VLM is `pure_compute` only).
- **Observed:** the property asserts "no send to an excluded endpoint" for all three classes and "no re-send after ambiguous" for paid and job. It does not assert the S3 rule that a `refused_before_start` paid or job call stays on the same endpoint. The rule holds by construction (`next_attempt` returns `resend_same_endpoint`, `_allowed` then filters out the excluded last URL, so the run stops with `no_endpoint` and the gateway's own error). That is S3 behaviour, not an integration defect, and nothing in this diff breaks it.
- **Fix (optional, test only):** one parametrized example: paid and job runs, two endpoints, `finish(A, "refused_before_start", exclude_for_call=True)`, then `step().kind == "stop"`.

### Note N1 (not probed)

A huge but finite probe timeout (the test uses 1e300) loads. `_HttpTransport.get` would probably raise `OverflowError` from the socket timeout; that is not an `HTTPError`, so it reaches the catch-all. Before this merge that was a silent `backend_protocol_error`. Now it is a visible fault with a WARNING, which is arguably better. I did not run it (needs a transport call), so this is labelled an assumption.

## Coverage table (brief items)

| # | Item | Verdict | Basis |
|---|---|---|---|
| 1 | `backend_identity_mismatch` excludes the endpoint for the call; never retried there; other endpoint only where the retry class allows; paid and job never re-sent elsewhere; per-call versus per-pool | clean (F2 is the cost, F3 a test gap) | `sdk_dispatch.is_backend_mismatch` reads only 502/503 `APIStatusError` with parsed `body["code"]`; both dispatchers compute it after `classify_sdk_failure` and pass it to `finish`; `_allowed` filters `_excluded_urls`, so `resend_same_endpoint` (paid, job, and a lone endpoint) and a pin end in `no_endpoint` or `unknown_outcome`, and `_stop_error` returns the gateway's own error; pure-compute 503 moves on (`resend_any_endpoint`), 502 only when idempotent (`resend_other_endpoint`), else `stop_unknown_outcome`. Tests: lone 503 (idempotent both ways, one send, no sleep), pooled move, 502 by class, async, control with `upstream_unavailable` still retried 3 times; M1 killed |
| 2 | `service_starting` honours `Retry-After`, never past the deadline | clean | `cooldown_end` keeps the advice; `_wait_until` clamps to the deadline and stops when the advice outruns it; tests: wait exactly 7 s then success, 3 s deadline gives one send and `clock == start + 3.0`, gateway never reached |
| 3 | Exit 5 (`stopped_resident`) never read as a release | clean | grep of `src scripts tools` (`.py`): consumers are only `service_drain.py` itself (state, `sys.exit(5)`); `closed` is read only as a refusal (`service_signal_front.py:306`, `service_closed`); `counters_released` still requires `not loaded`; tests show `closed` + `loaded: true` + not accepting, never sent to, lone gateway answers 503 `service_draining` with `Retry-After`; contract, deployment doc and note state "only exit status 0 is a release" |
| 4 | P3-1 non-finite window refused; `TIMEOUT_MAX` caps; no silent clamp (decision 315) | clean | `config.py:1818-1828` refuses a non-finite derived window (shared function `attached_freshness_seconds`, same one the spec reads); `vlm_backend.py:475,484` cap only the `Event.wait` and `Thread.join` arguments, `freshness_seconds` and the profile value are unchanged; `protocol-bound` (platform wait limit) is the right class; the stored window and `fresh()` still use the unclamped value |
| 5 | P3-2 classification | clean, residual accepted | `_probe`: non-200 on health, models or version gives `backend_unhealthy` (transient); a refused 200 body (identity, version, protocol, oversize) gives a fault (`:421-430`); `REASON_PROTOCOL` constant keeps its value, the wire code for all faults is `backend_identity_mismatch` and `backend.reason` names the cause. Residual (permanent non-200 on the version route shows only in `backend.reason`, no WARNING) is acceptable: a threshold would be a new profile value. F1 is the one downside of folding `backend_protocol_error` into the faults |
| 6 | Conflict resolutions | clean | `config.py`: diff against both parents shows S3's `endpoints`, `dispatch`, alias validator, `base_url` property, CA and URL loops, and S5's `attached`, `backend`, parallelism, timeout rules all present; S5's `base_url` field default is gone (S3 requires an explicit endpoint); attached cap is one endpoint (M2 killed). Golden: the test computes the pins by its own procedure and the run is green (not independently recomputed by me). Attached examples load (`test_the_attached_examples_load_with_the_declared_identity`, green). Task file: no marker left |
| 7 | Disclosed process deviation | clean (partly unverifiable) | the script is deleted, so only the result can be checked: the final `_FAULT_REASONS` block, the version-route branch and the `poll_once` catch-all match the task file description line for line; the three Step 0 and tool-rule deviations are disclosed and harmless |
| 8 | Tests fail without the behaviour | clean | 7 implementer mutants plus M1-M3 here, all killed; property test now draws per-call exclusions; F3 is the only gap and predates this merge |

## Decisions pending user review (confirmed as stated by the implementer, not changed here)

1. Per-call, not per-pool, exclusion: sound (F2).
2. An attached gateway takes exactly one endpoint: enforced (M2) and tested.
3. `backend_protocol_error` is operator-visible: works as described; see F1 for the trade-off.

READY
