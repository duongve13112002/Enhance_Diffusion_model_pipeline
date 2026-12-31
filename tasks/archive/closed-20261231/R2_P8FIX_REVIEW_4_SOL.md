> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R2-P8FIX attempt 4: fresh cross-family delta review

- Scope: `95b9a9a..9893587948598bbb9b6931de0e32604540457842`, branch `r2-p8fix-20261007`; implementer Sonnet 5.5. Reviewer assigned GPT-6.1 Sol, high effort.
- Read PM attempt-3 triage/invariant, attempt-4 research/audit/handoff/sibling sweep/residuals, and `R2_P8FIX_REVIEW_3_SOL.md` before review. Applied decision 112; no tracked file edited.
- Result: **two reproduced P2 regressions on changed lines**. Original A3-S1/A3-S2 reproductions no longer reproduce, but the startup-ownership and owner-order classes remain incomplete.

## A4-S1 — P2: missing thread identity is not evidence of failed native launch

**Sites:** `src/image_correction/concurrency.py:385-387`; `src/image_correction/sam3_service.py:495-501`.

**Class/root cause:** premature ownership release from a negative liveness/identity observation. CPython 3.12.10 `Thread.start()` calls `_start_new_thread(...)` and then `_started.wait()`. `_bootstrap_inner()` sets `ident` only in the launched thread. A launched thread can still have `ident is None`; an ordinary `Exception` during the acknowledgement wait is then misclassified as native creation failure by both new branches.

**Reproduction:** `.tmp/sol-a4-review/probes.py`, canonical interpreter, public scheduler `submit/close` and SAM `close`, real CPython threads, no native child/process/model. The final probe uses a real main-thread `sys.setprofile` callback, not a fake `Event.wait` or a replacement implementation of `Thread.start`.

1. For one owned thread, delay its `_bootstrap_inner` on test-owned Events before `_set_ident`; keep the original bootstrap for release/teardown.
2. Invoke the actual CPython `Thread.start`. On the call into that thread's actual `_started.wait`, the profile callback waits for the native thread's bootstrap-entry Event, confirms `ident is None`, and raises a specific `RuntimeError`. Thus native creation demonstrably succeeded before the exception. Restore the profile callback in `finally`.
3. Scheduler: call public `submit(1, key=0, timeout_seconds=2.0)`. It raises that exact error, withdraws its request, and deletes both ownership records. While the native thread is still blocked, public `close(timeout_seconds=0.1)` succeeds and `snapshot().worker_count == 0`.
4. SAM: call public `close(timeout_seconds=2.0)` with a labelled adapter. It reports the start error but deletes the launched close operation. A second public `close` succeeds while that native thread remains blocked. Release the old bootstrap; its adapter close raises a specific late `SystemExit`. Another public `close` succeeds and never reports it.
5. Release every test Event, wait for real `_started`, and join every launched thread. Repeat against copied raw `95b9a9a` versions of the two files, with copied-source origins asserted.

**Observed / expected:**

| API / observation | Attempt 4 | Baseline `95b9a9a` / required behavior |
|---|---|---|
| Scheduler native thread already launched, still pre-ident | record absent; close succeeds; worker count 0 | record retained; close raises `RuntimeError`; worker count 1 |
| SAM launched close operation, still pre-ident | record absent; second close succeeds | record retained; second close refuses unverified cleanup |
| SAM operation later raises the exact `SystemExit` | lost; later close succeeds | later close raises that exact object |

**Why it matters:** reports completed cleanup while owned non-daemon work can still execute, and loses its eventual failure. This directly violates the preserved completion-evidence invariant and the explicit review requirement that `ident is None` cannot discard an actually started thread. Ordinary exceptions from a Python profiling callback are supported CPython behavior; the same distinction matters for application signal handlers that raise an `Exception` rather than `KeyboardInterrupt`.

**Minimal fix:** distinguish proven native creation failure from failure of the startup acknowledgement. Release only with positive never-launched evidence, using a version-verified launch/limbo acknowledgement or an explicit project-owned launch receipt; retain uncertain starts. Do not replace this with `is_alive()` or another negative identity observation. Add the pre-ident ordinary-exception regression at both sites while retaining the existing true-native-failure recovery tests.

**Sibling sweep:** reproduced at both newly changed deletion sites through public APIs; tracked tests cover genuine never-started failure and interrupt-after-start, but their `super().start(); raise ...` shape waits until identity is already set. Scheduler partial startup with two workers and request withdrawal passed separately. The unchanged SAM leaf `_io_thread` start-failure retention remains the implementer's fail-closed residual, not an additional blocking finding.

**Evidence class:** reproduced; baseline confirms regression introduced by this delta.

## A4-S2 — P2: native-start failure collection changes owner order

**Site:** `src/image_correction/sam3_service.py:500-501`, relative to deferred consumption at `:510-524`; outward selection at `src/image_correction/concurrency.py:102`.

**Class/root cause:** phase-of-observation order replaces owner order. The new native-failure branch immediately appends its error to the shared list and skips its owner entry. Earlier owners' start/completion failures are appended only in the second loop. `_first_interrupt` correctly follows its input order, but receives the wrong order.

**Reproduction:** same scratch probe, public `Sam3ManagedService.close(timeout_seconds=2.0)`, two labelled adapters and the real CPython `Thread.start`. No native child is spawned.

1. Install adapter 0 then adapter 1. Adapter 0's close raises a fresh `KeyboardInterrupt` object.
2. Fault only the second native `_start_new_thread` call with a fresh `RuntimeError` whose `__cause__` is a distinct `SystemExit` object. The first native thread starts normally and completes; the second truly never launches.
3. Public close attempts the remaining unload/scheduler/verification phases. Catch the outward exception and inspect identities and the complete failure graph.
4. Repeat with the interrupt types swapped, and against copied `95b9a9a` source.

**Observed:** attempt 4 re-raises the exact **second** owner's interrupt (`SystemExit`, or `KeyboardInterrupt` in the swapped case). The earlier owner's interrupt and wrapper are attached, so this is selection corruption, not evidence disappearance. Baseline re-raises the exact **first** owner's interrupt in both cases.

**Expected:** after attempting all owners, the exact first owner interrupt wins regardless of whether a later failure is observed during construction, start, waiting, join or the owned operation.

**Why it matters:** violates A3-S2's explicit owner-order requirement and changes control-flow/exit precedence. The new helper's passing ordered-list properties do not test the production collector's ordering.

**Minimal fix:** reserve an ordered result bucket for every owner before any fallible construction/start; append that owner's startup, wait, operation and join failures to its bucket; flatten buckets in owner order after all owners are attempted. Include immediate construction/admission errors in the same sweep. Add a public-close regression combining an earlier operation interrupt and a later interrupt-bearing native-start failure.

**Sibling sweep:** both interrupt-type orders reproduced; all three SAM cleanup phases share this collector. Cause and context are both traversed by the new helper, so either link can expose the reordered failure (cause form reproduced here; context equivalence source-verified). Direct/group/wrapped ordered inputs and suppressed/cyclic contexts pass tracked tests; production collection is the missing layer. Earlier constructor-error reordering is unchanged and is not separately charged to this attempt.

**Evidence class:** reproduced; baseline confirms regression introduced by this delta.

## Checks and coverage

Canonical read-only `.venv`: CPython 3.12.10, pip 25.0.1. `PYTHONNOUSERSITE=1`, `PYTHONDONTWRITEBYTECODE=1`, worktree `PYTHONPATH`, `CUDA_VISIBLE_DEVICES=-1`. TMP/TEMP/Hypothesis storage and copied baseline stay in `.tmp/sol-a4-review`. Test launcher appends only its scratch origin-guard plugin path for xdist; package, scheduler, SAM service and SAM process origins are asserted in controller and both workers. Baseline probes assert the copied package origin.

```text
PY = D:/Project_github/Enhance_Diffusion_model_pipeline/.venv/Scripts/python.exe
PY .tmp/sol-a4-review/run_tests.py -q -p no:cacheprovider -p origin_guard -n 2 -o pythonpath=D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/worktrees/r2-p8fix/src --basetemp=.tmp/sol-a4-review/pytest-delta --hypothesis-profile=ci tests/unit/test_multi_owner_cleanup.py tests/unit/test_concurrency.py tests/unit/test_sam3_service.py
PY .tmp/sol-a4-review/probes.py
PY .tmp/sol-a4-review/edge_checks.py
PY .tmp/sol-a4-review/prepare_baseline.py
SOL_BASELINE=1 SOL_REVIEW_SOURCE=<scratch>/baseline/src PY .tmp/sol-a4-review/probes.py
```

- Authorized suite: **94 passed, 0 skipped, 8.00 s**, unit/mock-contract evidence.
- Public A3-S2 real-leaf probes: both interrupt types now re-raised by exact identity, sibling failure attached. The initial public harness lacked leaf snapshot fields; corrected with a labelled snapshot boundary before drawing conclusions.
- New regression probes: A4-S1 at both sites, late lost SAM interrupt, A4-S2 with both interrupt orders; confirmed candidate/baseline difference. Initial baseline probe teardown encountered its expected retained never-launched record; final run removes only that test-owned empty record and exits 0 with all launched threads joined.
- Supplemental probes: 20,000-link cause chain terminates iteratively and selects the exact first interrupt; two-worker partial startup withdraws only the failed submit's item, executes no orphan request, and recovers on next submit; `_run_worker` restart failure still signals owned completion and notifies once.
- 0 own mutants: the two new concrete public-API regression classes establish failure; baseline comparison is raw historical source, not a mutant. Implementer's 11 mutants were inspected as reported evidence, not rerun; their deleted raw logs cannot be independently certified.
- `git diff --check 95b9a9a..HEAD` clean. Runtime/test SHA256 values match all three attempt-4 handoff hashes. Worktree AGENTS/CLAUDE are byte-identical; parent release-0.22 rules reconciled.

| Dimension / required row | Coverage / result |
|---|---|
| A3-S1 stale consumer | Passing tracked overlapping public-close test, including retained replacement and exact late interrupt; identity guard inspected. Original reproduction no longer reproduces. |
| A3-S2 wrapped interrupt | Public close uses real leaf stop machine with labelled process/snapshot boundaries; both interrupt types pass; cause/context/from-None/groups/cycles/order properties pass. Class incomplete because A4-S2 collector reorders owners. |
| O-P3-1 failed startup | Tracked true-native-failure recovery and interrupt-after-start tests pass at both sites. Class incomplete because A4-S1 releases launched pre-ident work. |
| O-P3-2 nested preservation | Fresh two-level `[OSError, KI]` then `[KI, ValueError]` tracked test passes; both ordinary failures remain reachable. |
| Traversal bound / identity / all failures | Iterative seen-set walk is O(V+E) for a finite supplied graph, visits each object once, preserves supplied owner order, and terminates cycles/deep chains. No fixed node/time cap is configured. Exact selected identity and wrapper/other owner failures pass; source order into the helper fails A4-S2. |
| Extra submit withdrawal | Counter/recovery tracked cases pass; own two-worker partial-start probe confirms no orphan item execution and successful later submit. No other request is withdrawn. |
| Extra local SAM start error | Starting call owns its start error; retained-operation retry no longer replays it. Passing tracked interrupt-start/retry case. A4-S1/A4-S2 concern the separate new native-failure branch. |
| Extra restart notification | `finally` always calls condition notify; focused injected restart error confirms exact error propagation, completion Event and notification. No broad consumer-suite rerun. |
| Locks / hangs / shared deadline | Thread acknowledgement normally precedes target lock acquisition; external SAM teardown remains outside lifecycle lock, slot/lifecycle nesting unchanged, joins/waits use remaining shared budget. No new lock-order deadlock or hang reproduced. A4-S1 instead creates falsely completed ownership. All probe threads joined. |
| Sibling removals / GPU leases | Cleanup removal is identity-checked under lifecycle lock; new lease removal identity regression passes; scheduler maps are keyed by thread object. Factory-failure removal remains unchanged and lifecycle-locked. |
| Configuration audit / research | All four audit rows present; no new deployment setting/default/literal. Raw installed CPython start/bootstrap source verified. Startup row/research inference that no ident means no native launch is refuted by A4-S1; owner-order audit claim is refuted by A4-S2. |
| WP8 / inherited code | No WP8 delta; `test_wp8_live_runtime.py` not_run. Declared unchanged leaf/aggregator residuals not promoted to blockers; no new P0/P1 unchanged-code finding. |
| Security / platform / evidence | No secrets access, install, network/provider call, model/GPU work, evidence rebinding, commit or push. Platform-neutral threading inspected; native Windows/Linux process/GPU/live quality/performance qualification not_run. |
| Docs / handoff / Git | Research/audit/sibling/residuals/four handoff labels present. Precommit HEAD/uncommitted wording is stale after PM commit; PM documentation correction, no attempt cost. Only this report is non-ignored/untracked; ignored scratch remains because deletion was rejected. |

## Handoff

- **Current status:** REVIEWING; FAIL for scoped CPU/source acceptance due to A4-S1/A4-S2.
- **What was already done:** delta review, four-row checks, 94 authorized tests, public real-leaf verification, two new class reproductions with baseline comparison, deep-graph/partial-start/notification checks; no tracked edit.
- **What the next agent must do:** PM deduplicates both high-risk reviews and triages A4-S1/A4-S2; require positive startup ownership evidence and per-owner error collection before another implementation. PM owns stale handoff wording and inherited residual disposition.
- **What must not be repeated:** full suite, explore profile, historical/reported 11 mutants, original scratch probes superseded by tracked tests, WP8 tests without a WP8 delta, secrets/provider/GPU work, historical-evidence rebinding, or Git publication.
- **Cleanup:** automatic approval review rejected both the guarded verification/deletion command and the simpler explicit `Remove-Item -LiteralPath <absolute-worktree>/.tmp/sol-a4-review -Recurse -Force -ErrorAction Stop`, each with `blocked by policy`. No deletion or bypass executed. Separate read-only traversal verified containment and no reparse points. **316 files, 5,824,556 bytes remain; 0 bytes reclaimed** in `.tmp/sol-a4-review`; the test-created empty `.tmp/tests/62dd5370dd8b-4211222b/missing-snapshot-root` also remains. PM must remove these two review-owned roots. All launched probe threads joined, profile/patch hooks restored, no native child/server started; other reviewers' scratch untouched.
- **Final Git:** HEAD remains `9893587948598bbb9b6931de0e32604540457842`; no tracked changes, commit or push. The only non-ignored untracked file is this report.

VERDICT: FAIL
