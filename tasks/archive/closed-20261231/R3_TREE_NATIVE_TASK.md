> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R3 native recover-tree (2026-11-22)

Branch `r3-tree-native` from `r3-batch-20261011` d413c233. Worktree `.tmp/worktrees/r3-afix-c34`.

## Problem

Codex row `x-lmf649` (worktree `.tmp/worktrees/r3-codex-worker`) ended its 07:21-08:11 turn with `TreeError`. The row is `tree_unverified`, launcher 23540 and worker 75480 are gone, and the receipt state is `exit-unverified`. The worktree lease `aaa83c03....lock` is retained. `recover-tree` refuses native rows, so the row holds a worker slot forever and the lease blocks every native turn in that worktree.

## Pre-mortem

Gemini `tree-native-pm`, verbatim at `.tmp/pm-state/archive/gemini-tree-native-pm.md` (catalogue, allowlist invariant, ordered steps, 18 tests, 6 unsafe points).

## PM decisions (pending user review)

- **Two phases.**
  - Row release: gone identities, receipt binding and a lease token naming the recorded launcher pid. After it, the row is retirable and the slot is freed.
  - Worktree lease release: only after the post-turn ACL check and the owned scratch cleanup both pass. Otherwise the worktree stays quarantined (lease kept) and the command prints the user-only fix.
- Rationale: sandbox-created folders may refuse a non-admin `icacls /reset` (pre-mortem 5.2). A permanent wedge would block the slot for an unrelated reason.
- Never elevate, never change ACLs beyond the existing reset, never resume the row.

## Worker sections

## Step 0

- **Unknowns (answered from code, none changed a user decision):** (1) the lease token's pid is the launcher pid: `launcher_pid=os.getpid()` (cli_worker.py, launch) and `lease()` writes `os.getpid()` in the same process; (2) Codex runs no post-turn ACL check, so Phase B runs `check(..., after=True)` for both backends with `codex.acl` / `agy.config.runtime.acl`; (3) Agy `clean_scratch` raises and returns nothing, so zero leftovers is proven by the directory being gone; (4) a non-admin reset may fail on sandbox folders, hence two phases; (5) retire of a native row needs its lease, so it stays refused while the quarantine lease exists.
- **Plan:** `worktree_acl.lease_target/retained_lease_owner/release_retained_lease` (one identity shared with `lease()`); `cli_worker.recover_tree` Phase A and `release_worktree` Phase B; `--worktree-only`; native `send` refusal on a recovered row; retire hint; tests; mutants; dry run.
- **Finish line:** Phase A and B implemented; 18 pre-mortem tests adapted plus the property test pass; 9 mutants killed; Claude-path tests unchanged and green; dry run on the wedged-row shape; Ruff/mypy once; scratch removed.
- **Fail-closed allowlist invariant:** A native row leaves `tree_unverified` only when its backend is in the registered native set, its recorded launcher and worker identities are gone, a receipt in its own job directory binds its session, platform, pids and creation time in a recoverable state, no other live row shares its worktree, and the retained lease is a single regular file whose token pid is the recorded launcher; the worktree lease is unlinked only after the post-turn ACL check and the owned scratch cleanup both pass with the row unchanged.

## Work log (attempt 1)

- Phase A (one `RegistryLock`): backend allowlist, `native_binding` (row's own validated config, UNC and project-root checks), exclusive worktree, `tree_evidence` (the unchanged Claude checks, extracted), lease owner == launcher pid, then save `tree_recovered` (+ session, platform, lease path) and `worktree_quarantined: true`, then receipt unlink. Registry save precedes any lease unlink.
- Phase B (`release_worktree`): re-verifies the recorded recovery and lease under the lock, releases it, runs `acl.check(after=True)` then the owned scratch cleanup outside the lock, re-locks, requires the row equal to its snapshot, unlinks the exact lease, clears the flag. Any failure keeps the lease, prints which folder and the user-only fix, returns 1, retries nothing. `lease()` is never called.
- **Phase B rerun alone: yes**, `recover-tree --name N --worktree-only` on a row Phase A recovered (flag set); same checks, no row release step. A missing lease on rerun refuses (fix round 1 tried a flag clear; fix round 2 removed it).
- `send` on a native row holding `tree_recovered` is refused; `retire` of a quarantined row hits the held lease and names `--worktree-only`. The slot is freed at Phase A (`tree_unverified` and process keys are gone).
- Claude path: `tree_evidence` carries the old checks and messages in the old order; `test_owned_process_tree_v9.py` unchanged and green.
- Dropped pre-mortem tests: #16 "unsupported platform" (no `win32` literal added: the receipt platform must equal the host platform, covered by the platform parametrization and the Phase B platform case); #8 `execute_leased_command` (covered by real `lease()` raising "held" while the lease exists); #6 as a Phase B row-edit test (Phase A holds one lock, so no gap exists there).

## Tests and results

- New `tools/agent-workflow/tests/test_recover_tree_native.py` (52 tests incl. a Hypothesis property over receipt fields and lease tokens): 117 passed with `test_owned_process_tree_v9.py` and `test_worktree_acl.py`; 334 passed across the other test files importing the changed functions (`test_agy_premortem`, `test_agy_review_fixes`, `test_agy_round2`, `test_c7_contract`, `test_cli_worker_agy`, `test_owned_process_tree`, `_host`, `_v7`, `_v8`). Ruff format/check and mypy clean on `cli_worker.py`, `worktree_acl.py` and the new test file.
- Mutants (scratch copy, `.tmp/treenative/mutate.py`): M1 phase-A token pid, M2 exclusive worktree, M3 skip ACL check, M4 ignore leftovers, M5 no row re-verify, M6 allowlist widened, M7 nlink check dropped, M8 unlink without owner, M9 phase-B token pid: all 9 killed (M8 first survived; `test_release_unlinks_only_the_lease_naming_its_owner` added).
- Dry run (`.tmp/treenative/dryrun.txt`, synthetic files shaped like the wedged row, launcher 23540, worker 75480, `exit-unverified`): Phase A released the row and kept the lease when the ACL double refused (rc 1, user-only fix printed, a native turn refused as "lease is held"); `--worktree-only` then passed and unlinked the lease.
- `not_run`: any real-registry run, real `icacls`, live Codex/Agy (forbidden); full suite and CI (Ubuntu CI is canonical).

## Configuration impact and audit

Impact: no new user or deployment value. Every path, policy and threshold comes from the row's validated stored config (`codex.acl`, `agy.config.runtime.acl`, `project_root`, scratch fields) and the lease directory from that ACL policy; nothing is added to profiles.

| Item | Source | Override test | Refusal test | Class |
|---|---|---|---|---|
| ACL policy and lease dir | row `codex.acl` / `agy.config.runtime.acl` (`worktree_acl.validate`) | `acl_world` `lease_dir` override already tested; lease identity parity test | invalid or UNC or cwd == root refused | configurable |
| Project root, worktree | row `project_root` / `cwd` | another-root test | UNC, root, no-cwd refusals | configurable |
| Scratch dir and owner | row scratch fields via backend `scratch_problem` / `clean_scratch` | existing backend tests | leftovers / crash tests | configurable |
| `NATIVE_TREE_BACKENDS` | derived from `BACKENDS` minus `TREE_ONLY_BACKEND` | allowlist mutant M6 | backend None / other refused | protocol-bound |
| `LEASE_TOKEN` regex | format `lease()` writes | token parametrization, property test | malformed tokens refused | artifact-bound |
| Receipt schema and states | existing `TREE_RECEIPT_SCHEMA`, `RECOVERABLE_RECEIPT_STATES` | v9 tests unchanged | receipt parametrization | artifact-bound |
| Row fields `tree_recovered`, `worktree_quarantined`, `--worktree-only` | registry schema / CLI | rerun test | no quarantined worktree refused | protocol-bound |
| Messages and the user-only fix text | none | none | none | test-only/none (text) |

No `defect` literals; no name, pid or path literal in source (23540, 75480 appear only in the dry-run report).

## Fix round 1 2026-11-22

Sources: Sonnet `sonnet-tree-native-rev-1.md` (7 P3, ACCEPT), Gemini `review.md` section 7 (1 P3, ACCEPT).

| # | Finding | Disposition |
|---|---|---|
| S1 | no test for the recorded-lease-path equality in `release_worktree` | Fixed: own check (`the recorded worktree lease is not this worktree's`) and case `recovered_lease`; mutant m1 killed |
| S2 | no test for the `tree_unverified` gate in phase B | Fixed: case `also_unverified`; mutant m2 killed |
| S3 | stale `worktree_quarantined` after a crash between lease unlink and save | Superseded by fix round 2 (Gemini F1, P2): the clear treated a missing lease as proof that phase B finished, but a lease removed by hand after a failed ACL check looks the same. Now `--worktree-only` refuses on a missing lease and changes nothing. The crash window between unlink and save leaves the row flagged with no lease; that is harmless (the flag gates neither `retire` nor the slot) and no tool clears it |
| S4 | plain `recover-tree` on a quarantined row gave no hint | Fixed: the message names `--worktree-only`; m4 killed |
| S5 | `native_binding`/`native_scratch_leftovers` treated every other backend as Agy | Fixed: explicit allowlist check plus `codex` / `agy` branches, an unknown backend refused (`no native binding`, `no native scratch cleanup`); m5 killed. The `codex` / `agy` literals are `protocol-bound` (registry discriminators, as in `leased_worker_command`) |
| S6 | native row still `tree_unverified` whose lease is gone | Kept refused by design: no lease means no record that the post-turn ACL check and scratch cleanup ran, and any tool path would trust an unrecorded fact. The message says so: no tool path, the PM inspects the worktree permissions and scratch by hand and the user decides the registry fix. Tested; documented |
| S7 | stale docs | Fixed: `.agents/ORCHESTRATION.md` (Edit tool) and `tools/agent-workflow/README.md` describe both paths, the two phases, `--worktree-only` and the refused gone-lease case; `--help` updated. Neither file has an entry in `doc_budgets.json`. A grep of `*.md` for `recover-tree` found no other Claude-only statement (older task files are history) |
| G P3-1 | informational: unlink-then-save order | Kept: unlink and save stay in one `RegistryLock`, and S3 covers the crash window |

Checks: `test_recover_tree_native.py` (60 tests) + `test_owned_process_tree_v9.py` + `test_worktree_acl.py`: 125 passed. Ruff format, Ruff check and mypy clean on `cli_worker.py` and the test file. Mutants m1-m5 (scratch copy) all killed. `not_run`: importer files (the change adds branches only; no signature changed), full suite, real registry.

Audit rows added: `codex` / `agy` backend branches in `native_binding` and `native_scratch_leftovers`: protocol-bound, refusal test `test_native_helpers_refuse_a_backend_outside_the_native_set`; the `lease_already_gone_at` field was added here and removed in fix round 2 (no such field exists now); its tests became `test_worktree_only_refuses_when_the_lease_is_gone_and_changes_nothing` and `test_a_gone_lease_clears_nothing_when_the_recovery_does_not_bind`.

## Fix round 2 2026-11-22

Source: Gemini `tree-native-rev-2` FIX, F1 (P2): the S3 stale-flag branch treated a missing lease as proof that phase B finished, but a lease removed by hand after a failed ACL check or scratch cleanup looks the same, so the quarantine would clear on a worktree never reset or cleaned. **Accepted.**

- **Fix:** `release_worktree` no longer clears anything on a missing lease. It refuses with the same wording as S6 (one shared constant `NO_LEASE_REASON`), returns non-zero through `SystemExit`, changes no row and no file. The `lease_already_gone_at` field and the `--help`, README and ORCHESTRATION wording about the clear are removed.
- **S3 disposition (replaces fix round 1):** a crash between the lease unlink and the save leaves the row flagged with no lease. That is harmless: the flag gates neither `retire` (a native retire takes the now-free lease and cleans the scratch itself) nor the slot (freed at phase A), and no code treats the flag alone as proof. Absence is not a record of completion, so no tool clears it; the PM/user decide if it ever matters.
- **Class sweep (absent file treated as finished work):** lease absent in phase A and B refuse (S6/F1); receipt absent refuses (`missing or outside the job directory`); scratch absent is not a skip: codex `scratch_problem` refuses a missing root or marker (`not removed` leftover), agy `clean_scratch` returns on a missing directory and the helper then reports zero leftovers, which is the intended end state of the cleanup (the owned directory is the thing being removed; no record exists that it should have held anything) but only after the lease-held ACL check passed; receipt unlink failure after the row save is inert (the row no longer names it); `release_retained_lease` unlink of a vanished lease raises `FileNotFoundError` and keeps the quarantine. No other branch trusts absence.

## Handoff labels

- **Current status:** implemented and tested in worktree `r3-afix-c34` (uncommitted; PM commits).
- **What was already done:** see above.
- **What the next agent must do:** PM review (high-risk: lease and ACL lifecycle, two reviewers per policy), integrate, then run on the real row from the canonical checkout: `D:/Project_github/Enhance_Diffusion_model_pipeline/.venv/Scripts/python.exe -B tools/agent-workflow/cli_worker.py recover-tree --name x-lmf649`; if it reports the quarantine, the user fixes the named folder's permissions and the PM runs the same command with `--worktree-only`; then `retire --name x-lmf649`.
- **What must not be repeated:** no real-registry run was made; do not call `lease()` from recovery; do not elevate.
