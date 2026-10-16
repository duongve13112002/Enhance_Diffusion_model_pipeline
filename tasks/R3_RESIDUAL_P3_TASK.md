# R3-RESIDUAL-P3: concept pool R1-R6 and the gate F-01

Brief: `.tmp/pm-state/briefs/residual-p3.full.md`. Requirements: R-258, R-261 (T8 latency); decisions 112, 130, 388, 399, 380. The implementer fills this file from `tasks/AGENT_TASK_TEMPLATE.md`, starting with Step 0.

- **Role:** Sonnet implementer. **Trivial:** no. **Status:** implemented and checked, not committed (PM commits). See "Report" at the end.

## Step 0

### Findings from reading (code inspection of the worktree, no code run)

- R1 is real, and the blocker is only the pool's `_admission` lock: `AsyncResourceManager.acquire` (`resources.py:714`) already takes its own `_lock` only for state changes and runs `start` outside it, so a RUNNING member is leased in O(1). `ConceptModelPool.use` (`concept_model_pool.py:487`) holds `_admission` across `_make_room` AND `manager.acquire`, so a cold load blocks every other request. In `unload_when_idle` mode `_make_room` is not even called, yet the lock still serializes unrelated loads.
- R2-R6 and F-01 are reproduced by reading: `freeable = {*idle, *settling}` has no test; `_touch` on release has no overlapping-use test; the constructor calls `_check_host` only (`:365-368`) and `peer_lease_labels` uses `project_paths.root` while `_check_host` uses `code_root or project_paths.root`; the guard scans `rglob("*.yaml")` and accepts any id in `{388, 399, 400}` with any budgets; `if not idle and settling` waits for an in-flight stop only when nothing is idle; `_CLAUSE_CLOSERS` (`generation_keyword_gate.py:559`, the review cites `:552`) holds `,.;!?)]}"”»` and no CJK or fullwidth closer.

### Unknowns and failure modes

1. Reservation accounting: a counter, not a set, so two requests for one member and a cancelled first load cannot drop the second's reservation. The reservation must cover the gap between the end of phase 1 and the manager setting `STARTING`.
2. The fast path must never fall into an unreserved load: it may lease a member only when it is RUNNING (new manager method, atomic under the manager lock). A member that an eviction already moved to STOPPING goes through admission.
3. A fast-path lease racing an eviction: `stop_idle` re-checks `leases` under the manager lock and returns False, and `_make_room` re-reads the snapshot, so the loser re-evaluates. A test must show it.
4. `_make_room` currently waits for a STARTING member through `stop_idle` while holding admission, which would re-serialize loads. STARTING and reserved members must become "not evictable, loading" blockers.
5. F-01: the opening `「` on the left side of the name may also block the waiver (unknown until the red test runs). `U+2019` is Pf and an apostrophe (`Landmark 81’s`), so a category rule that includes Pf would waive a possessive.
6. R4: the member-cap check needs a code root; the existing CPU tests construct with `project_paths=None` and no `code_root`.
7. Windows event-loop timing: concurrency tests use `asyncio.Event` gates, not sleeps, for ordering; only "not done yet" checks use a short sleep.

### Questions (ranked, with a proposed answer; I proceed on the proposal unless told otherwise)

1. **A cold request whose budget is blocked by another member's in-flight load**: refuse by name, or wait for that load? Proposal: refuse by name as "(loading)", the same as "(in use)" today (the loading member is leased to its requester the moment it settles). Waiting would hold a caller on an unrelated slow load, the very latency R1 removes. Cost: a spurious refusal if that load then fails; a retry succeeds.
2. **New public method `AsyncResourceManager.acquire_running(name)`** (lease only if RUNNING, never starts, stops or waits; None otherwise) in the shared `resources.py`, with tests in `test_warm_resources.py`. Alternative: the pool reads manager private state, which I reject. Proposal: add the method.
3. **R4 with no root** (a CPU pool built with `project_paths=None` and no `code_root`): the member check cannot run. Proposal: resolve `root = code_root or project_paths.root` once and use it for `_check_host`, `_check_members` and `peer_lease_labels`; with no root the member check is skipped and the docstring says so (a CPU double pool has no profile files to read). A GPU pool already requires paths. Tests that build a GPU pool on `_paths(tmp_path)` need the member profiles in that root (they use `_code_root`/`_paths`; I will fix the fixture, not weaken the check).
4. **F-01 class**: all Unicode `Pe` (close punctuation: `」』】）］｝〕〉》`, fullwidth and halfwidth forms) join the existing set; `Pf` stays out (`’` is an apostrophe). CJK or fullwidth sentence punctuation (`。，！？；`) is not a bracket and is not added; I will list it as an open item. A negation or count near the bracketed name stays refused by the existing negative-scope and COUNT checks (tested).
5. **R5 binding table** (test-only, in `test_warm_pool_config.py`): 388 binds 16 GiB RAM, 12 GiB VRAM, 4 threads; 399 and 400 bind 24 GiB, 12 GiB, 6 threads (values from `tasks/DECISIONS_INDEX.md` rows 388, 399, 400). A budget that differs from its approval id fails the guard; a new budget needs a new decision row and a table edit. The guard scans `*.yaml`, `*.yml` and `*.json`.

### Plan (steps; each starts red)

| # | Item | Change | Red test first |
|---|---|---|---|
| 1 | R2, R3 (tests only, on current code) | no source change | mutants `freeable={*idle}` and deleting `_touch` on release must be killed |
| 2 | R1 | `resources.py`: `acquire_running`. Pool: `_reserved` counter, `_admit` (admission only for warm decisions and evictions, load outside it), non-warm skips admission, resident fast path, STARTING and reserved members as non-evictable "loading", reservation released in `finally` | resident `use` completes while a gated load runs (warm and on-demand); two loads over the budget never both start (second refused, its loader never called); cancelled load frees the reservation so the next request loads; two requests for one member load once |
| 3 | R6 | wait for STOPPING members first when removing them alone fits | in-flight stop of A, idle B, request C that fits after A alone: B is not evicted |
| 4 | R4 | one root, `_check_members` in the constructor, `peer_lease_labels` on the same root | direct construction with a below-cap footprint is refused; root unification test |
| 5 | R5 | guard scans three suffixes, approval-to-budget table | `.yml` and `.json` fixtures with a warm pool fail; 399 with 388's budget fails |
| 6 | F-01 | `_CLAUSE_CLOSERS` becomes ASCII set plus `Pe` check in `_closes_clause`; Hypothesis property over all `Pe` characters | `「Landmark 81」`, `「Henry VIII」` waived; `「two Landmark 81」`, `「no Landmark 81」`, `Landmark 81’s` refused |

### Finish line (checkable)

- Every new test fails on the unchanged code, passes after; `test_slot` runs of `test_concept_model_pool`, `test_warm_resources`, `test_warm_pool_config`, `test_negation_checks` and the gate test files (`test_generation_name_identity`, `test_generation_name_boundaries`, plus `test_planner_contract_v3` if the gate changes touch it) are green; Hypothesis `ci` and `explore` on the F-01 property; 3-8 mutants killed or listed; ruff, ruff format --check, flake8, mypy (win32, linux) once; audit rows and the four labels; no Git write; `.tmp/residual-p3/` removed.

### Research required before code

None external: project-owned asyncio code. Facts to verify in code before the edit are listed under Unknowns. `Pe` membership comes from the installed `unicodedata` (checked by a test, not assumed).

### PM answers (Step 0 approved with one change)

- Q1 changed: a cold request blocked by another member's in-flight load WAITS for that load to settle, then re-evaluates (evict if idle, refuse by name if in use); on timeout refuse by name as "(loading)". Q2-Q5 as proposed.
- **PM decision pending user review (mine): the wait bound is a NEW required pool-profile key `load_wait_seconds` (StrictFloat, finite, > 0; 300.0 in both committed profiles = the 300 s `load_timeout_seconds` of the restorer and reranker profiles).** Why: the pool profile has no load or request timeout; `teardown_seconds` (10 s, unload bound) would refuse nearly every wait, `gpu_sharing.lease_timeout_seconds` (60 s) is a GPU-lease bound and is None on a CPU pool, and the embedder profile has no load timeout. Reversible alternative: reuse `gpu_sharing.lease_timeout_seconds`. Cost: ignored local pool profiles need the new key.

## Steps

- Env: venv python, import origin = worktree `src` (checked); runner `.tmp/residual-p3/pt.sh <worktree>` (test_slot, basetemp under `.tmp/residual-p3/tmp`). Baseline 164 tests (pool, warm resources, warm pool config) green.
- Tests written in `tests/unit/test_concept_model_pool.py` (R1 x9, R2, R3, R6, `load_wait_seconds` refusals and override); not yet run red. Next: run red, implement `acquire_running`, pool `_reserved`/`_admit`/`_plan`, `load_wait_seconds`, R4, R5, F-01, docs (profile comments; `test_retrieval_eval_cli.py:1301` block literal needs the key), then checks, mutants, audit.

- **Progress (implementation done, checks partly done):** all source and tests written. Pool 99, warm resources 34, warm pool config 64, F-01 and name files green; 1113 + 2502 tests in the target files green (test_slot, -n 2). Hypothesis `ci` and `explore` on the F-01 property green. 9 mutants run on a scratch copy and all killed (R2 `freeable`, R3 `_touch`, reservation leak, `acquire_running` state check, closer category Pf and Pe+Pf, R6 branch, R5 H200 budget drift, R4 member check, R4 peer root). Remaining: `ruff format` of `concept_model_pool.py` (one condition), flake8, mypy win32 + linux, delete `.tmp/residual-p3/`, final report. No Git write.

### Configuration impact

None for deployment values: no new model, path, budget, timeout or limit is introduced. Literals touched: `_CLAUSE_CLOSERS` (safety-bound, R-239 veto), the R5 approval table (test-only). The reservation counter has no tunable.

## Report

### Result

- **R1:** `ConceptModelPool.use` is two-phase: `acquire_running` serves a resident member at once; a cold one goes through `_admit` (budget decision, evictions and a per-request reservation under `_admission`), then loads OUTSIDE the lock; the reservation ends in `finally` (success, failure, cancellation). Reserved and STARTING members are "loading": never evicted, charged to the budget. A request blocked only by loads in flight evicts nothing, waits outside the lock for a reservation to end, re-evaluates (evicts if idle, refuses "(in use)" if leased), and on `load_wait_seconds` refuses by name as "(loading)". Lease, failed-close, in-use-never-evicted and no-partial-eviction invariants kept (existing tests green).
- **R2, R3:** tests added (mutants kill them). **R4:** one `root` for host check, member check and `peer_lease_labels`; with no root (CPU pool, no paths, no code root) the member check is skipped and documented. **R5:** guard scans `.yaml`, `.yml`, `.json`; approval id bound to budgets (388: 16 GiB/12 GiB/4; 399, 400: 24 GiB/12 GiB/6; test-only table). **R6:** an in-flight stop that alone makes room is awaited before any running idle member is evicted.
- **F-01:** `_closes_clause` also accepts Unicode category `Pe`; `Pf` (apostrophe) and CJK sentence marks stay out.
- Deviation to review: the new required pool key `load_wait_seconds` (see PM answers). Practical limit of the PM wait semantics: right after a successful load the loaded member is usually still leased by its requester, so a waiter then refuses "(in use)"; the wait mainly helps when a load fails or is cancelled, or the member is released quickly.
- Open items: CJK sentence punctuation (`。`, `、`) is not a closer in the veto function; in a full prompt the segmenter already ends the clause there (prose test "Landmark 81。" was not added for that reason). Ignored local pool profiles need `load_wait_seconds`. Docs (implementation-notes, PM-owned files) not touched: left to PM at integration.

### Checks (once, on the final bytes unless noted)

- `test_slot`, `-n 2`: pool + warm resources + warm pool config + name identity + index heads + retrieval eval CLI: 965 passed. Earlier, same code: gate and negation files (`test_negation_checks`, `test_generation_negation_ledger`, `test_generation_name_numerals`, `test_generation_keyword_gate*`, `test_generation_name_boundaries`): 2502 + 1113 passed. `test_planner_contract_v3` not touched, `not_run`.
- Hypothesis: F-01 property under `ci` (default) and `--hypothesis-profile=explore`: pass.
- Red first: the R1 tests failed or hung on the old code (deadlock, killed by PID); the F-01 admitted rows failed (9 red) before the gate edit; R4, R5, `acquire_running` tests are new constructs. R2 and R3 are coverage-gap tests on already-correct code: proven by mutants only.
- Mutants (scratch copy, focused tests, all killed): `freeable` without stopping (R2); `_touch` on release removed (R3); `_unreserve` removed (hangs other tests, killed by the release test); `acquire_running` state check weakened; closer category `Pf`; closer category `Pe`+`Pf`; R6 branch reverted; H200 RAM budget drifted from 399; member check skipped; `peer_lease_labels` on the project root.
- `ruff check`: All checks passed. `ruff format --check` (9 changed files): `9 files already formatted`. `flake8` (changed files): no output. `mypy` (project scope `src/image_correction`) win32 and linux: `Success: no issues found in 341 source files`. Tests are outside the mypy scope.

### Configuration audit

| Value | Config | Example/profile | Non-default override test | Refusal test | Literal class |
|---|---|---|---|---|---|
| `load_wait_seconds` (wait bound) | `ConceptModelPoolSettings`, required, StrictFloat, finite, > 0 | 300.0 in H200 and DEV-8GB pool profiles | `test_the_load_wait_is_a_profile_value_with_an_override` (7.5) and the wait-timeout test (small value) | 0.0, -1.0, inf, nan, "30", missing key refused | configurable |
| member footprints, budgets, idle grace, teardown | unchanged | unchanged | unchanged | unchanged | configurable |
| `_CLAUSE_CLOSER_CATEGORY = "Pe"` | source | n/a | n/a | `Pf`, `Po` rows refused | safety-bound (R-239 veto) |
| `_APPROVED_BUDGETS` (388, 399, 400) | test | n/a | n/a | wrong budget per approval refused | test-only |
| `_PROFILE_SUFFIXES` | test | n/a | n/a | `.txt` ignored | test-only |

No hidden default, no model/path/device/concurrency literal added; no unclassified literal in the changed path.

### Four labels

- **Current status:** implementation and checks done in the worktree `r3-residual-p3`, uncommitted; scratch `.tmp/residual-p3/` removed.
- **What was already done:** everything under "Result"; files changed: `concept_model_pool.py`, `resources.py` (`acquire_running`), `generation_keyword_gate.py`, the two pool profiles, six test files, this task file.
- **What the next agent must do:** PM reviews the `load_wait_seconds` decision (alternative: reuse `gpu_sharing.lease_timeout_seconds`), commits, runs the Ubuntu CI, updates implementation-notes and docs at integration.
- **What must not be repeated:** the red run of the R1 tests on the old code (it deadlocks); the mutant and lint runs above; no probe was promoted without a test.

## AUTO PROGRESS 2026-10-16T13:58:48+07:00 (PreCompact, trigger=auto)
Written by the worker's PreCompact hook (mechanical); the sections above stay authoritative.
- git status (D:\Project_github\Enhance_Diffusion_model_pipeline\.tmp\worktrees\r3-residual-p3):
  - `## r3-residual-p3-20261016`
  - `M configs/services/concept-models.dev-8gb.example.yaml`
  - `M configs/services/concept-models.h200.example.yaml`
  - `M src/image_correction/concept_model_pool.py`
  - `M src/image_correction/generation_keyword_gate.py`
  - `M src/image_correction/resources.py`
  - `M tests/unit/test_concept_model_pool.py`
  - `M tests/unit/test_generation_index_heads.py`
  - `M tests/unit/test_generation_name_identity.py`
  - `M tests/unit/test_retrieval_eval_cli.py`
  - `M tests/unit/test_warm_pool_config.py`
  - `M tests/unit/test_warm_resources.py`
  - `?? tasks/R3_RESIDUAL_P3_TASK.md`
- last changed files: `D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/worktrees/r3-residual-p3/tasks/R3_RESIDUAL_P3_TASK.md`; `D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/worktrees/r3-residual-p3/src/image_correction/concept_model_pool.py`; `D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/worktrees/r3-residual-p3/tests/unit/test_concept_model_pool.py`; `D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/worktrees/r3-residual-p3/tests/unit/test_warm_pool_config.py`; `D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/worktrees/r3-residual-p3/tests/unit/test_generation_index_heads.py`; `D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/worktrees/r3-residual-p3/src/image_correction/generation_keyword_gate.py`; `D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/worktrees/r3-residual-p3/.tmp/residual-p3/mut/src/image_correction/concept_model_pool.py`; `D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/worktrees/r3-residual-p3/.tmp/residual-p3/mut/configs/services/concept-models.h200.example.yaml`; `D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/worktrees/r3-residual-p3/.tmp/residual-p3/mut/src/image_correction/generation_keyword_gate.py`; `D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/worktrees/r3-residual-p3/.tmp/residual-p3/mut/src/image_correction/resources.py`
- last assistant text: Everything is green. Now the task-file report, with the audit rows and the four labels.
