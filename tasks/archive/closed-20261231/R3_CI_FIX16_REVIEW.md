> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R3-CI-FIX16 review (Sonnet, fresh, single pass; decisions 112, 130, 259)

Scope: `git diff 22a17c45 6aa2bb41` (8 paths), CI logs `.tmp/ci/39000861347/`. Read-only except this file. Win32 only; Linux `not_run`.

## Verdict: READY

No P0-P2 defect. Four P3 notes (none blocks). All four root causes hold, and no fix hides a product defect.

## Evidence

- The 6 changed test files, once through `test_slot`, `-n 2`, `src` on the pythonpath, `ANTHROPIC_*` unset: **304 passed, 9 skipped, 0 failed**. The skips are 8 "real owned child requires integrated source and canonical venv" and 1 "embedding does not use the editor wire schema" (`test_r3_precision_a2_fix1.py:102,348`). The four CI-named embedding tests (`[embedding_server-False/True]`, `[False/True-embedding_server]`) are not among the skips: 4 passed in a separate `-k embedding_server` run.
- First attempt wasted: I passed the worktree directory as a positional pytest argument, which collects the whole repo. I stopped it with `TaskStop` and re-ran with only the file paths. No process left running; the stop was verified by process listing (only the harness's own worker remained).
- Hypothesis: `--hypothesis-profile=explore` on `a3_a10` ran **40** examples, not 2000, because the test's explicit `@settings(max_examples=40)` overrides the profile (see P3-1). A scratch copy with `max_examples=2000`: **2000 passed, 0 failing, 150 invalid** (317 s). I could not refute the test-side cause.
- Mutants (scratch copy, import origin printed from the scratch `src`), 2 of 2:
  - **A** (probe: remove `drain=DrainController(...)`): **survived**, 4 passed (P3-2).
  - **C** (`generation_listener_digest`: drop the `server_workers` constant): **killed**, 5 failed (4 pins plus the new constants test, `KeyError: 'server_workers'` at `test_image_generation_fix_round.py:541`).

## Findings

**P3-1: the author's "explore, 2000 examples" claim is wrong (report accuracy).** Bug class: evidence overstated. `tasks/R3_CI_FIX16_TASK.md:88`. Command: `--hypothesis-profile=explore ... -k a3_a10` gave "3 passed" in 7.5 s. Observed: 40 examples; expected 2000. `tests/conftest.py:42` sets 2000, but `test_concept_pool_owned_load.py` pins `max_examples=40` in `@settings`. Impact: none on the fix (my 2000-example run on a scratch copy passed); a reviewer cannot hunt with `explore` on this test. Minimal fix: drop the explicit `max_examples` so the profile decides, or note it. `reproduced`.

**P3-2: mutant A survives, so the real `DrainController` is not load-bearing.** Bug class: test strength. `tests/fixtures/precision_entrypoint_probe.py:128`. Input: delete the `drain=` line. Observed: 4 embedding probe tests still pass, because `drain` defaults to `None` and the listener double never calls `draining_runner`. Expected per the comment ("a real controller"): nothing depends on it. Impact: none. The fix works because it builds the real dataclass, so a renamed or required field fails at construction. The wording overstates the drain's role. Minimal fix: reword the comment, or leave it. `reproduced`.

**P3-3: stale product comment and a bytes-changing merge, for the PM.** `src/image_correction/managed_service_server.py:624-625` says the digest keeps "recorded listener evidence" bytes, but B3 changed the bytes of all 4 listener digests (the author flagged this). No old digest string appears in tracked files. `runs/` evidence, if any, is outside this worktree and unchecked (`not_run`). The new test `test_listener_digest_still_binds_the_removed_constants_under_their_old_names` holds the Q2 invariant (the `OFFLINE_ARTIFACT_LOADING` constants are in the material under their old names). It does not prove the bytes are unchanged, and the `server_workers` check compares against the same source constant, so it detects removal, not a changed value. Removal is killed by mutant C. A changed value is caught only by the pins. Impact: only if previously recorded evidence is re-verified against a new digest. Minimal fix: the PM decides; if recorded evidence must survive, that is a B3 product change. `reasoned`.

**P3-4: small accuracy items.**
- `tasks/LESSONS_LEARNED.md:68-70`: "None live;" is still the heading text, followed by a live entry. Reword the sentence. Budget is 19919 of 20000 characters (`doc_budgets.json:9`). The entry's facts match the code: `cuda_allocator_double` exists in `tests/support/precision.py:25`, and B3 moved 17 keys.
- Task report line "Failure 1 and 2 (both OSes)": in the CI logs the probe failures (log `...296619`) and the SDXL failures (log `...296238`) are in Ubuntu shards only. The Windows logs (`...296234`, `...296276`) show only the pool flake and the digest/runbook errors. The causes are platform-neutral, so the fix is unaffected. `reproduced` from the logs.

## Per-question answers

1. **Root causes**
   - (a) Right. `embedding_server.py:743` reads `composition.drain`; the field is a dataclass default (`None`), so the stale `SimpleNamespace` raised `AttributeError`. The probe now builds `ManagedEmbeddingComposition`, which fails at construction on a renamed field. The product is unchanged and still fail-closed.
   - (b) Right. `local_editor.py:532-533` calls `_cap_allocator` only when `device == "cuda"`. `test_r3_precision.py` now doubles the three `torch.cuda` calls and asserts the recorded fraction `(7/8, 0)`. The new `test_sdxl_cpu_config_never_reaches_the_allocator_cap` makes every allocator call raise for a CPU config and asserts only `to:cpu`. The double is labelled and no test claims GPU behaviour. The original error stays chained (`raise ... from error`, now asserted).
   - (c) Right. The material is `model_dump` leaves; B3 replaced 17 of them with `resources` and `gpu_lease`, which `fields` binds (`managed_service_server.py:587-589`). The re-pin is a legitimate consequence. The pin-independent test holds the Q2 removed-constants invariant for the constants themselves (see P3-3 for its limit). Runbook: the `flipsB` anchor now has only keys present in `dev.yaml`, `test_r3_gpu_runbook_profiles` passes, and no stale B3-removed key name remains in `tasks/R3_GPU_BATCH_RUNBOOK.md` (grep found none). The prose `gpu_lease` and `resources.lifecycle.unload: on_drain` match `configs/dev.yaml:120-124`.
   - (d) Test-side, consistent with the product path. A waiter increments `load.waiters` and decrements it in `finally`. `_load` exits its wait when waiters reach zero and releases its lease through `to_thread` (`resources.py:854`, under the manager lock). `_load_done` frees the reservation only when the task ends. `acquire_running` has no `await` after `leases += 1`. `_admit` returns with no `await` between the reservation and `create_task`. So a cancelled waiter cannot strand a lease or a reservation, and there is no P1. The only nondeterminism in the scenario is the thread hop and the 50 ms timer. 2000 examples passed. `settle_loads` waits on the pool's own tasks and still asserts `_reserved == {}`, so a real leak is still caught (the author's M3).
2. **Siblings**
   - Stand-in compositions: the probe has one other `SimpleNamespace` (`security`, `uvicorn_kwargs` only, fine); the remaining `drain` reads in `src/*server*.py` use real dataclasses with tests.
   - CUDA calls from CPU tests: CI showed only these 6 SDXL cases failing. I did not re-run the author's GPU-hidden sweep.
   - Key pins: CI showed no other pins to B3-moved keys.
   - `sleep` settles in `test_concept_pool_owned_load.py` still at lines 175, 204, 252, 353, 371, 423, 618, 642, 665. Lines 204 and 252 sleep and then assert `states()` equal to `("running", 0)` or `("stopped", 0)`, a theoretical same-class flake. I found no CI failure or reproduction, so I list it as an unreproduced residual, not a finding. The author already declared these untouched.
3. **LESSONS**: accurate, within budget, see P3-4.

## Coverage

| Dimension | Result |
|---|---|
| Correctness of the four fixes | clean |
| Product defects hidden | none found (pool release path reasoned, 2000-example run) |
| Edge and failure paths | clean (CPU config never reaches the cap; chained cause asserted) |
| Security and secrets | clean (no secrets touched) |
| Evidence binding | P3-1, P3-3, P3-4 |
| Configuration audit | clean (no operational value changed) |
| Lifecycle and cleanup | clean (no process left running; scratch removed) |
| Tests | P3-2 (mutant A survives) |
| Docs | P3-3 (stale comment), P3-4 |
| Not run | Linux execution; the 8 real-owned-child cases; `runs/` evidence check; full suite |
