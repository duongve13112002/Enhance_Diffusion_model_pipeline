> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R3-SERVICE-RESOURCES B2 review (fresh reviewer, Sonnet 5.5; decisions 112, 130, 243, 366, 373, 386; R-254, R-261)

Scope: worktree `r3-service-resources`, `git diff b9ce5c14 01c8098f` (58 paths), the B2 sections of `tasks/R3_SERVICE_RESOURCES_TASK.md`. Windows 11, project `.venv`, CPU only. Gemini supplementary review follows (decision 243). Read-only except this file.

**Verdict: RETURN.** One reproduced P2 (a refused ledger replace after a prune locks the lease directory out until an operator removes the ledger). Everything else is P3 or clean. The fix is small and local.

## Findings

### F1 (P2, reproduced): a dead holder's file is deleted before the ledger that lists it is committed

- **Bug class:** non-atomic cleanup order (side effect before commit). Fail-closed lockout, not a double grant.
- **Where:**
  - `src/image_correction/gpu_ledger.py:369-379` (`_prune` unlinks `holder-<dead>.lock` immediately, via `token in dead`).
  - Callers that write afterwards and ignore or tolerate a failed write: `_admit_locked` lines 416-417 (capacity refusal), 431-432 (phase lock busy), 446-449 (`_write` returned `False`), and `snapshot_ledger` line 471.
- **Input and probe** (`.tmp/b2-review/probe_prune.py`, deleted after the run):
  1. Admit a `dino` hold (1 GiB of 4), then `release_hold` it. The OS lock is gone and the ledger still lists the entry, which is a killed holder's state, since release writes nothing.
  2. Make `os.replace` raise `PermissionError` once (the Windows sharing violation the code itself anticipates: scanner or indexer holding `ledger.json`).
  3. `try_admit(..., "ocr", ...)` returns `None` ("not now"), which is the designed behaviour. `_prune` has already deleted the dead holder file.
  4. The replace works again; the next `try_admit` raises `LedgerError: a GPU ledger entry has no holder file; stop every member of this lease directory and remove the ledger`.
- **Observed:** the ledger on disk still lists the dead entry; its holder file is gone; every later admission, from any service, raises `GpuLedgerError` until an operator stops all members and deletes `ledger.json`.
- **Expected:** the transient "not now" is retried on the next poll and the dead entry is pruned then.
- **Impact:** after any holder crash (the exact case the ledger exists for), one refused replace on Windows (Defender/indexer opening the freshly written `ledger.json`) turns into a permanent lockout of DINO and OCR budgeted starts on that host. A hard kill between the unlink and `os.replace` (the `fsync` sits in between) gives the same state on Linux. It never over-grants; it refuses forever.
- **Minimal fix:** in `_prune`, unlink dead holder files that the ledger still references only after a successful `_write` (collect them in a returned list; unlink after commit; on a failed or skipped write leave them). Unreferenced orphan files may still be unlinked at once. Add a tracked test: kill a holder, patch `os.replace` to raise `PermissionError` once with `_REPLACE_MAY_BE_REFUSED` true, assert `try_admit` returns `None`, then succeeds on the next call. The existing `test_a_refused_replace_is_not_now_only_where_windows_refuses_it` covers only a fresh admission with no dead entry, so it does not see this.
- **Sibling forms probed:**
  - Capacity-refusal path with `changed` (same defect, same fix).
  - Phase-lock-busy path with `changed` (same).
  - `snapshot_ledger` with a refused write (same).
  - Exception after commit (an interrupt between `os.replace` and `return hold`): `_admit_locked`'s `except BaseException` unlinks the holder file while the ledger already lists the entry. Tiny window, same class, reasoned; the same "ledger first" ordering would not cover it, so say so in the fix note or accept it.
  - Crash between holder-file creation and the ledger write: safe (orphan holder file, pruned by lock proof).
  - Admission racing prune: safe (both hold `ledger.lock`).

### F2 (P3, reproduced by mutant): a fail-closed arm of the liveness probe is untested

- `gpu_ledger.py:343-345` (`_holder_alive`: an unexpected `OSError` from the lock call counts the holder as **live**). Mutant A (return `False`, i.e. dead) survived `test_gpu_ledger.py` + `test_gpu_lease.py` (88 passed on the scratch copy). That mutant flips a fail-closed rule to fail-open and could double-grant the budget on a lock error.
- Fix: one test that makes `lock_file` raise `OSError(EBADF)` on a live-looking entry and asserts the entry is kept and the admission waits.

### F3 (P3, reasoned): `snapshot_ledger` has no production caller

- `rg snapshot_ledger src` finds only its definition (`gpu_ledger.py:457`). It is public, tested and documented as the reader that takes the mutex, but no service-info or status path uses it. Either wire it into the budgeted services' `service-info` (the lease `snapshot()` exposes no ledger state) or drop it; as it stands the ledger's contents are invisible to an operator who has to recover from F1.

### F4 (P3, reasoned): exclusive waiters get no priority over the budgeted group

- `_admit_locked` ignores `gpu-<i>.want-*` markers, so a steady stream of DINO/OCR budgeted admissions (shared phase lock) can keep a `host_lease` or `dedicated` waiter (embedding, time-shared OCR) from ever taking the exclusive lock until its `lease_timeout_seconds` expires (503). The design says "either one exclusive holder or the budgeted group" and bounds the wait, so it is not a wrong outcome, but fairness is neither claimed nor tested. Worth one sentence in `docs/gpu-execution.md`.

### F5 (P3, doc accuracy): the U11 list understates the changed bytes

- The "B2 stale hash scopes (U11)" section says `config.py`, `host_service_set.py`, `resource_admission.py` changed too. I confirmed that `gpu_lease.py`, `store_instance.py`, `resource_settings.py` and `ocr_settings.py` are also listed in all four manifests (`flux2_private_http`, `gemini_reference_smoke`, `images_edit_served_evidence`, `qwen21_qualification`) and changed in this diff. The conclusion (these scope hashes are stale, nothing claimed valid) is right; the list is incomplete. `dino_settings.py`, `dino_backend.py`, `dino_server.py`, `ocr_supervisor.py`, `ocr_server.py`, `ocr_worker_core.py` are in none of the four manifests: the DINO-free claim holds.

### F6 (P3, note): the committed H200 OCR profiles are in no host file

- `ocr-*-h200.example.yaml` carry `host_service_set: null` and `gpu-host.example.yaml` lists no `dino`/`ocr` member, so the 48 GiB need (`2 x (20 + 4) GiB`) is checked only by `test_h200_per_worker_budget_keeps_the_pre_b2_effective_use` arithmetic, never by `admit_static` on a real file. Not a defect (the member list is a deployment choice); the audit row should not read as static admission evidence for H200.

## Coverage table

| Dimension | Result |
|---|---|
| Ledger: acquire, release, crash paths | **F1** (cleanup order). Acquire is atomic under `ledger.lock`: capacity, total/capacity agreement, shared phase lock, exclusive holder lock, then write. Release correct: holder lock first, phase locks last, no write. A crashed holder is dead once the OS drops its lock |
| Stale holder reclaimed only when provably free | Clean in the probe: `_holder_alive` takes the lock to prove death, a missing file refuses, and an unexpected error counts live (arm untested: F2). No PID or clock anywhere (`test_no_lock_module_probes_process_ids`) |
| No double grant | Clean. Probe `probe_contend.py`: 6 spawned processes x 6 rounds contending for 2 units; the live-marker count never exceeded 2, exit codes all 0. Hypothesis `explore` on the brute-force oracle: 36 passed |
| Windows `msvcrt`/`LockFileEx` vs Linux `flock` parity | Read: exclusive `LK_NBLCK` / `LOCK_EX|LOCK_NB`; shared `LockFileEx` without the exclusive flag / `LOCK_SH|LOCK_NB`; conflict across opens, release on close or death, no conversion. Argument lists and `ERROR_LOCK_VIOLATION` mapping match the Win32 signatures. Linux rows `not_run` locally (Ubuntu CI) |
| Inherited descriptors (Linux guardian, OCR `pass_fds`) | Reasoned: `release_hold(shared_with_child=True)` only closes, so the entry stays live until the last inheritor exits; Windows shares nothing. Paired test skipped locally |
| Network filesystem refusal | Allowlist on both platforms; lease dir resolved through `ProjectPaths.resolve` (symlinks resolved, containment) and the store path through `resolve()`. Siblings: UNC and `\\?\UNC` (refused), mapped drive (`GetDriveTypeW` 4 refused), directory symlink to a share (resolves outside the root: refused by containment), junction (cannot target a remote volume), Linux `nfs`/`cifs`/`9p`/`fuse.*`/`virtiofs`/`vfat` (refused by allowlist), `/mnt` drvfs (refused). Unreadable mount table fails closed. Direct `GpuLeaseManager` constructions in `gpu_preflight._probe_lease` and `scripts/r3_ocr/ocr_live_round.py` skip the check but only probe an exclusive lease (not a budgeted ledger), so no exposure |
| Admission arithmetic | `need = workers_per_gpu x (budget + reserve)` in `GpuBudgetClaim.need_bytes`; ledger capacity `total - idle(non-budgeted)`; mutant B (reserve counted once) killed by `test_budget_and_reserve_count_once_per_worker_process`. The 8 GB host (DINO 7 GiB, OCR 6 GiB phases against 7.96 GiB) fits |
| Refusal messages | Name the GPU and member, no paths or secrets. `LedgerError` text tells the operator what to do |
| F-S1 / F-S2 / F-S4 (OCR) | Cap per worker (`worker_vram_cap_bytes`); `ocr.gpu_sharing` key refused by name; `gpu_lease` + `resources.share`; the front re-decides each CUDA worker with `allocator_fraction`/`admit_free`; property test pins `device_admits` to the shared functions (Hypothesis, passes). Failed start stops children and releases the lease (`start` -> `_stop_locked`) |
| Shared admission / host set | Budgeted beside a member without `resources` refused (mutant C killed); reranker refused; `0.1` refused by name; own resources compared with the member profile; DINO/OCR now validate the declared host set at start (new behaviour, documented) |
| Configuration (section 5) | Removed `le=3600` and six DINO ceilings: no new source clamp; non-finite refused (`dino_settings` finiteness loop, `GpuSharingSettings` validator); `max_batch_size` is still bounded by the activation estimate against the VRAM/RAM budget and `admission_ram_bytes`. Host-file caps removed (members, string lengths): the loader's 64 KiB bound remains, GPU id 0-99 is protocol-bound, a declared total above the real device is refused by DINO and OCR at run time, the lease directory is length-bounded by the service block it must equal. Nothing unbounded reaches a resource unvalidated. Literal classes in the audit are honest. Override and refusal tests exist for the rows I sampled |
| Evidence scopes | DINO claim rules sit on `config.DinoSettings`; none of the 4 manifests lists a DINO module (`test_qualified_scopes_do_not_import_any_dino_module` passes). U11 list incomplete: F5. Nothing claimed valid |
| Tests, docs, lifecycle, cleanup | 430 passed / 5 skipped (ledger, locality, host set, OCR admission, lease, resource admission, store instance); 834 passed (DINO, OCR, wp12, evidence scopes, key-effect, warm pools). Docs match the code except the F4/F5 gaps. No process left running; scratch deleted |

## Evidence run (once each, through the limiter, `-n 2`, worktree `src` on `PYTHONPATH` and `-o pythonpath`)

- Origin: `image_correction.__file__` printed under the worktree `src` in both probes; in the mutant harness a `test_zz_origin` test asserting the scratch `src` passed with every mutant, and mutant B/C failures prove the mutation was live.
- Hypothesis `--hypothesis-profile=explore` on the oracle, equality and mount/windows rows: 36 passed.
- Mutants (3, scratch copy, focused tests, `-x`): A (`_holder_alive` unexpected error returns dead) **survived** (F2); B (reserve counted once) killed; C (`any` -> `all` in the budgeted-beside-no-resources refusal) killed.
- `not_run`: Linux `flock` rows (Ubuntu CI), a real network share, ruff/mypy (no concrete suspicion), any GPU run.

## Handoff

- **What the implementer must do:** fix F1 with its tracked test; add the F2 test; take F3-F6 as docs or follow-up. Delta re-review: the `_prune`/`_admit_locked`/`snapshot_ledger` lines and the two new tests.
- **Must not be repeated:** the batch test runs and the 11 B2 mutants; the contention probe passed and is not a tracked test (promote it if wanted).

## Delta re-review (fix round 1)

Reviewer: Sonnet 5.5, fresh. Delta `git diff 6a46b630 a781fe0d` (`gpu_ledger.py`, `test_gpu_ledger.py`, `docs/gpu-execution.md`, task file). Read-only except this section.

**Verdict: ACCEPT.** F1, F2, F4, F5, F6 fixed. F3 is documented, but one sentence is inaccurate (N1, P3). No P0-P2 found.

### F1-F6

| # | Result | Evidence |
|---|---|---|
| F1 | **Fixed** | `_prune` (`gpu_ledger.py:368`) no longer unlinks a dropped entry's file. It returns the files in `_Pruned.dead_files`, and only `_commit` (`:410`) deletes them, after `_write` returned `True`. All four call sites use `_commit`: capacity refusal (`:467`), busy phase lock (`:481`), new admission (`:495`, `force=True`) and `snapshot_ledger` (`:520`). A refused write returns `False` before any unlink. The reviewer's scenario, plus capacity, busy-lock and snapshot variants, are tracked tests (96 passed, 2 skipped, Linux-only). |
| F1 sibling: interrupt between `os.replace` and `return hold` | **Fixed** | `_discard_unlisted_holder` (`:426`) reads the ledger on disk and unlinks the new holder file only if no entry lists it. After a committed write the entry keeps its file and the lock is released, so the next admission prunes it by lock proof. `test_an_interrupt_after_the_ledger_write_keeps_the_listed_holders_file` covers it. Before the write the file is removed (`..._before_the_ledger_write_removes_...`). An unreadable ledger leaves the file (an orphan the lock proof cleans). |
| F1 sibling: crash after the write, before the unlink | Safe | The pruned ledger is on disk and the dead file is a non-listed orphan. The orphan sweep (`_prune` second loop) unlinks it later, once `_holder_alive` proves the lock free. |
| F1 sibling: two admitters pruning one dead entry | Safe | Both run under `ledger.lock`. The second reads the already pruned ledger. A failed Windows unlink (scanner holding the file) leaves an unlisted orphan that the next prune removes. |
| F1: leak forever, or entry without file | Neither | An entry loses its file only inside `_commit` after its own removal is on disk. An unlisted file is either probed and removed (lock free) or live. Probe: 6 processes x 3 attempts, 4 rounds each, with `os._exit` while holding. All exit codes 0; the live-marker count never exceeded 2, so no double grant. Afterwards the ledger listed 2 dead entries with 2 files and 0 listed-without-file; `snapshot_ledger` pruned them to `{}` and 0 files. |
| F2 | **Fixed, real** | `test_an_unexpected_lock_error_keeps_the_entry_live_...` raises `EBADF` from `lock_file` only on the holder path. The test fails if the arm flips to "dead": that holder is genuinely live in-process, so only the injected error separates dead from live. My mutant A (below) killed it through the admission assertion. |
| F3 | **Partly fixed** | `snapshot_ledger` stays unwired and is documented, but the doc text is wrong: see N1. |
| F4 | Fixed | `docs/gpu-execution.md` states that exclusive waiters get no priority and can time out. Matches `_admit_locked`, which ignores the `want-*` markers. |
| F5 | Fixed | The U11 list now names `gpu_lease.py`, `store_instance.py`, `resource_settings.py`, `ocr_settings.py` and the six DINO/OCR files outside the manifests. It matches my first-review check. |
| F6 | Fixed | The H200 OCR audit row says arithmetic only, with the reason (`host_service_set: null`, no `dino`/`ocr` member in `gpu-host.example.yaml`). |

### New findings

**N1 (P3, reproduced, doc accuracy): `snapshot_ledger` is described as read-only and as the recovery view, and it is neither.**
- Where: `docs/gpu-execution.md` (liveness bullet): "`gpu_ledger.snapshot_ledger(lease_directory)` is the operator's read-only view of the pruned ledger" "for that recovery". The fix report repeats "read-only recovery view".
- Input 1: after the two crashed-holder runs (probe `probe_after.py`) each lease directory had 2 listed entries and 2 holder files. After `snapshot_ledger`: the result was `{}` and 0 files. It rewrote `ledger.json` and deleted the holder files, so it is not read-only.
- Input 2 (`probe_lockout.py`): admit, kill, delete the holder file by hand (the lockout state), then `snapshot_ledger`. Observed: `LedgerError: a GPU ledger entry has no holder file; stop every member of this lease directory and remove the ledger`. It raises in the one state the doc points it at, because `_prune` probes every entry. Expected: either a read that works there, or no claim that it helps recover.
- Minimal fix: reword to "prunes dead entries and returns the ledger; it raises in the lockout state, where the operator reads `ledger.json` directly", or drop "read-only" and "for that recovery". Doc only. F3 stays open as the PM's wiring item.

**N2 (P3, reasoned, test nit): the property's `max_examples=40` ignores the `explore` profile.**
- `@settings(max_examples=40, ...)` on `test_every_ledger_entry_keeps_its_holder_file_whatever_replace_is_refused` overrides the profile's example count. I ran it in a scratch copy with `max_examples=500, deadline=None` and `--hypothesis-profile=explore` (with the oracle test): 3 passed, 24 s. No failure, so the property holds at depth. Nothing to fix unless the PM wants the profile to scale it.

**N3 (P3, wording): module docstring.** "A released holder file is deleted only when the ledger on disk does not list it" reads as if `release_hold` deletes files. It describes the failed-admission cleanup (`_discard_unlisted_holder`). Say "the holder file of an admission that fails is deleted only when ...".

### Coverage

| Dimension | Result |
|---|---|
| Ordering and crash windows | Clean (F1 table). The only side effect before commit is the orphan sweep, which touches unlisted files only: a non-dead, non-referenced token cannot be listed in the on-disk ledger |
| Double grant / contention | Clean (probe above, 3 attempts, 6 contenders, deaths while holding) |
| Fail-closed arms | `_holder_alive` unexpected error covered by the F2 test; the unreadable-ledger arm of `_discard_unlisted_holder` has a test |
| Config audit | No new key, default or literal; unchanged |
| Docs | F4-F6 accurate; N1, N3 |
| Tests | New tests are real: mutants killed, property fails when the order is reverted |

### Evidence

- Origin asserted: the probe workers and `probe_after.py` assert `image_correction.__file__` under the worktree `src`. The scratch harness had `test_zz_origin` asserting the scratch `src` (passed; the mutant failures prove the mutation was live).
- `test_gpu_ledger.py` + `test_gpu_lease.py`, through the limiter, `-n 2`, `-o pythonpath=<worktree>/src`: 96 passed, 2 skipped (Linux flock rows, `not_run` locally).
- Hypothesis `explore`: 1 passed (profile overridden by the test, N2); the scratch run at 500 examples: passed.
- Mutants (2, scratch copy, `test_gpu_ledger.py`):
  - A: `_commit` unlinks the dead files even when the write was refused and returns the write result: **killed** (5 failed: the four ordering tests and the property).
  - B: `_discard_unlisted_holder` always unlinks: **killed** (`test_an_interrupt_after_the_ledger_write_keeps_the_listed_holders_file`).
- `not_run`: ruff/mypy (per brief), Linux `flock` rows (Ubuntu CI), GPU.
- Scratch `.tmp/b2-review2/` deleted; no process left running.
