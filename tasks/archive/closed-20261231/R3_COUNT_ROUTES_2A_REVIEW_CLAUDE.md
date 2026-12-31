> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R3-COUNT-ROUTES slice 2a review (opus-count-routes-2a-rev, Claude Opus 5.5, effort high)

Scope: `git diff a2881068 d076c8c0` only (decision 323 gate before the decision-321 Haiku 190-trial run). Single pass (decision 112). CPU only; no network, GPU, paid call or `.secrets/` access. Probes and mutants ran on a scratch copy under `.tmp/rev/` (deleted afterwards).

**Verdict: RETURN** (one P2). **Safe to run the 190-trial paid run: yes**, if the conditions in "Run conditions" hold. F1 cannot overspend a cap. It can waste paid calls and produce a misleading failed report, but only on a rerun of the same set.

## Findings

### F1 (P2, reproduced): a rerun of the same set pays for calls whose report is certain to fail, and records ledger refusals as provider failures

- **Where:**
  - `scripts/count_verifier_qualification.py:74` sets the job id `count-qual.<set12>.<request_id>`. It is deterministic per trial.
  - `claude_visual_transport.py` `claude_stage_request` derives the call id `escalation_call_id("claude-count", job_id, call.request_id)`. It is deterministic too.
  - `claude_call_ledger.py:398-404`: `reserve_escalation` raises a plain `ClaudeLedgerError` on an existing call id. This is not a budget error.
  - `visual_verifier.py:933` wraps that error as `visual_verifier_unavailable`.
  - `claude_count_route.py:161-165`: `ClaudeCountReader.verify_live` stops the run only on the two budget codes.
  - `count_qualification.py:1490` turns every other error into a `call_failed` row.
  - `count_qualification.py:782`: any failed call makes `passed` false.
- **Bug class:** run identity and ledger identity are bound too tightly. Sibling forms probed:
  - The per-job cap counts with no rolling window (`job_spent`, `claude_call_ledger.py:415`), so job ids that repeat across runs pile up against the per-job cap.
  - Any other `ClaudeLedgerError`, such as a `settle` failure or a locked or corrupt ledger, also becomes a failed row while the run keeps paying.
- **Reproduction:** a scratch probe through the real `ClaudeCountReader`, `ClaudeStageClient` and `ClaudeCallLedger`, with only the SDK client as a schema-valid `FakeClient` double. It is a scaled copy of decision 321:
  - day cap 20 with 5 spent, 10 trials;
  - a first run "crashes" after 3 paid trials;
  - the same run is started again the same day.
- **Observed:**
  - preflight `{'day_calls_left': 12, 'refusal': None}` admits the batch;
  - `PAID ON RERUN 7 passed False failed_calls 3`;
  - rows `('call_failed', 'visual_verifier_unavailable')` for the 3 colliding trials;
  - a report is written and the script exits 1.
- **At full scale:** a crash after k ≤ 5 of the 190 trials (75 + k ≤ 80 spent, so 195 − k ≥ 190 left) means the rerun pays 190 − k Haiku calls for a report that is certain to fail.
- **Other day:** a second run of the same set on another day collides on every trial. It makes 0 paid calls but writes a failed report that blames the provider for 190 "unavailable" calls. That report would mislead the decision-316(4) Haiku vs SAM comparison.
- **Expected:** a ledger refusal is a refused call, so the run stops with exit 2 and no report (brief check 1, INV-7). A legitimate rerun either gets fresh ledger identities or is refused before its first paid call.
- **Minimal fix:**
  1. In `ClaudeCountReader.verify_live`, treat any `ClaudeLedgerError` in the cause chain as a `CountRouteStopError`, not only the two budget codes.
  2. Make the runner's job id unique per run, for example `count-qual.<set12>.<run12>.<request_id>` with a per-run nonce or output digest. The per-job cap then holds per run and per trial, and reruns do not collide.
  3. Add a test: two runs on one ledger. The second run either completes with fresh ids or exits 2 before any SDK call. It never writes a report with `visual_verifier_unavailable` ledger rows.

### Nonblocking (P3 or residual)

- **N1 (P3, reasoned):** `escalation_batch_capacity` passes the summed batch `total` as `_usd_spends(..., unknown=total)` (`claude_call_ledger.py:600`). Every pre-guard escalation row with no admission record is then priced at the whole batch's worst case, not one call's. This is fail-closed: if such rows exist in the current USD month, it can refuse a batch that the reservations would admit, with a USD refusal label. Fix: pass the largest single worst case.
- **N2 (P3):** an error in the preflight or setup path that is not a `ValueError`, `ClaudeSetupError` or `CountQualificationError` reaches the top as a traceback with exit 1. One example is `ClaudeLedgerError` from `_check_rows`. Nothing has been written, but the exit-code contract says exit 1 means written. Add `ClaudeLedgerError` to the refused set in `command_run`.
- **N3 (residual, outside the diff):** `sdk_max_retries: Literal[0]` and `max_attempts_per_call: Literal[1]` are still source pins in `claude_settings.py:391-392`; decision 321(2) is not implemented at `a2881068`.
  - Today this keeps the preflight exact: one HTTP attempt per reservation, so retries cannot overspend.
  - When 321(2) lands, `escalation_batch_capacity` and its day count must reserve (1 + retries) per call.
  - It is also a decision-315 pin for the PM to schedule.
- **N4 (run risk, by design):** a run passes only with `failed == 0` (`count_qualification.py:782`), and SDK retries are 0. One HTTP 429/529, timeout or invalid reply among the 190 paid calls therefore fails the qualification. The run still writes a full report that the comparison can use. The PM should accept this or decide on it before the run.
- **N5 (residual, cross-host):** the preflight and reservations check this host's `max_calls_per_day`. `max_calls_per_key_per_day` is only validated (`max_calls_per_day <= per-key`). The ledger cannot see another host's spend on the same key; this is existing design.
- **N6 (audit note):** `count_verification.claude.max_calls_per_job` is validated but not consumed in 2a. Its rank-order consumption is part of slice a2 per the handoff. The runner relies on the escalation per-job cap and one call per trial.

## Run conditions (for "safe to run: yes")

1. **No earlier rows in the ledger:** the configured ledger has no `claude-count:` rows (for example, `SELECT COUNT(*) FROM claude_call_reservations WHERE call_id LIKE 'claude-count:%'` returns 0). This means no earlier smoke, partial or aborted run of this runner on this set.
2. **If interrupted, do not rerun:** if the run is interrupted, do not run it again from this code. Apply the F1 fix first, or register a new set digest.
3. **No other host spends on the key during the run (N5).**
4. **The run-only profile:**
   - `use: qualify_only`, route `claude` with its `claude` sub-block, `roles.count: true`;
   - both day caps 270; escalation per-job cap ≥ 1;
   - the October 2026 USD credit set;
   - the loader refuses anything missing.
5. **Use the default one-call concurrency.** No `--concurrency` is needed.
6. **The PM accepts N4.**

## Verified clean (evidence)

| Dimension | Result | Evidence |
|---|---|---|
| Day-cap arithmetic, off-by-one 190/195/196/270 | clean | `reserve_escalation` refuses at `day_spent >= max` and the capacity refuses `left < calls`, so the cap is admitted exactly. Covered by `test_a_190_call_batch_fits_...`. Mutant `<`→`<=` was killed. |
| Preflight = reservation rules | clean | Same SQL states and window as `reserve_escalation:415-433`. USD is `evaluate_usd` at the summed worst case. `ClaudeUsdCall` fields are identical to `ClaudeStageClient.complete:731-736`, and `prepare(..., escalation=True)` is the same call. |
| Per-key vs host share | clean (N5) | The capacity uses `max_calls_per_day`, as reservations do. Mutant swapping in the per-key field was killed. |
| Preflight wired in script | clean | Mutant `preflight=None` was killed (3 tests). |
| Refusal stops run (budget codes) | clean | `ClaudeCountBudgetRefusedError` becomes `CountQualificationError`, then exit 2 with no report. Covered by `test_a_refused_call_stops_the_run_with_no_report`. The non-budget ledger refusal is F1. |
| One call per trial | clean | `VisualVerifier.verify_live:787-791` makes one `_dispatch`. Retries are 0 and attempts 1 (N3). There is no repair loop for role `count` (`per_request` excludes count). |
| Concurrency | clean | Default 1 for `claude`. Any configured parallelism is serialized by `BEGIN IMMEDIATE` reservations. `TaskGroup` cancellation uses the client's owned settle and close cleanup. |
| Crash consistency | clean for caps | In-flight and ambiguous rows count toward day and USD. `no_response` is priced at the worst case in USD. A restart cannot exceed caps, but see F1 for waste. |
| USD guard | clean (N1 fail-closed) | no_response and ambiguous are priced at the worst case; api_error and cancelled are free (`_usd_spends:509-547`). |
| Labelling CR6 | clean | `escalation_label_admitted` is checked in the client before reservation, in the controller and in `settle`. `per_request` and `window_route` exclude count. The Hypothesis pairing test covers it. |
| Never attests (309) | clean | `COUNT_ATTEST_READER_ROUTES={vlm}` at load. |
| Approved models (316(3)) | clean | The client and escalation model must each be in `approved_model_ids`. The count model must equal `claude.model_id`. The reader checks identity against `controller.model_id`. |
| Report identity | clean | The route binds provider, model, SDK revision, protocol, label, 12 client fields and Claude-rendered prompt fingerprints. The report binds `set_sha256` and `route_sha256`. Each row checks provider, model, live source, prompt revision and image hashes. |
| Report correctness (real reader) | clean | Probe through the real reader with a schema-valid double: 10 rows `answered`, summary with per-kind attested positives, false attestations, exact, unverifiable, languages and latency p50/p95/max. An invalid reply gives `call_failed visual_verifier_output_invalid`, never a reading. |
| Decision 315/322 | clean in diff | No new clamp. The escalation `model_id` Literal was replaced by the approved list. Logical-call counts are untouched. The pins in N3 predate the diff. |
| Tests | gap (F1) | Missing tests: a rerun on the same ledger, a non-budget ledger refusal, and a real-reader success path. The probe filled the last gap; adding it as a test is recommended. |
| Docs / runbook 5a | clean | The runbook names the run-only profile, `--route claude`, the default concurrency 1, and the exit 2 capacity record. It needs one line on "do not rerun after an interruption" until F1 is fixed. |
| Config audit (changed lines) | clean | The rows match the code. The literal classes are correct. N6 is noted. |
| Secrets / logging | clean | The capacity record has no content. The credential is loaded only at call time (unchanged). |

## Checks run

All checks ran through `test_slot.py` on the scratch copy, with the `.venv` interpreter. The import origin was asserted: `.tmp/rev/copy/src/image_correction/__init__.py`.
- `pytest -q tests/unit/test_claude_count_route.py -n 2` baseline: `21 passed`.
- Mutants, focused file:
  - M1 `day_calls_left <= calls`: `1 failed, 20 passed` (killed);
  - M2 script `preflight=None`: `3 failed, 18 passed` (killed);
  - M3 per-key cap in the capacity: `2 failed, 19 passed` (killed).
- Probes (scratch-only test files):
  - real reader, invalid reply: 5 `call_failed`, 5 SDK calls, ledger 5 successful;
  - real reader, valid reply: 10 `answered`, report written, `passed` true;
  - same set rerun: all `call_failed visual_verifier_unavailable` with 0 new SDK calls;
  - crash-then-rerun: F1 numbers above.
- **not_run:**
  - Ruff and mypy: the author ran them and there was no concrete suspicion (decision 111).
  - Full suite: the CI is canonical.
  - Live Claude: no network or paid calls were allowed.
  - Hypothesis explore profile: the changed grammar is a two-value pairing, already covered exhaustively by `sampled_from`.
