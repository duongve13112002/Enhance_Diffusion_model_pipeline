> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# Review of decisions 664 + 669 (Sonnet 5.5, read-only, single pass)

R-261. Reviewed `git diff aefa3ba3 75da5752 -- src configs tests` in the worktree (HEAD `75da5752`). Reviewer: Sonnet 5.5; no source or test edits.

## Step 0 (read-only role)

- **Unknowns:** (1) live 649 ledger digest `75ba40e1…` is unmeasured (out of scope; mismatch refuses, fail-closed); (2) no re-run of the 802-test suite (the author's frozen result is trusted for the delta); (3) pysqlite3/WAL behaviour of the zero-wait hint read.
- **Plan:** read the task file and diff; trace migration, fresh create, stale-object and preflight paths; read the tests for exact reasons; run at most 3 reviewer mutants on a scratch loader.
- **Finish line:** findings with severity, coverage table, verdict.

## Verdict: ACCEPT

No P0-P2 defect found. Five P3 items (test gaps and fail-closed availability edges); none is a wrong-authorization or data-loss result. Details below. The delta needs no re-review unless the PM wants the P3 test gaps closed.

## Findings (all P3, nonblocking)

### F1 - P3 - test gap: pre-cutover row validation is unpinned (reproduced by mutant)

- **File:** `src/image_correction/claude_call_ledger.py:407` (`self._check_rows(connection, _legacy_budget_settings(self._settings))` inside the cutover branch).
- **Probe (mutant M3, scratch loader):** replace that statement with `pass`; run `test_claude_window_escalation.py` + `test_store_transfer_index.py -k "649 or window or store"`.
- **Observed:** `85 passed` (mutant survives). **Expected:** at least one tracked test fails, because the PM go predicate says an eligible source needs "valid legacy rows".
- **Impact:** if a legacy 649 ledger ever held an out-of-vocabulary row (unknown role/state, an escalation or arm row), the cutover would commit (budget hash rewritten, predecessor and pin written) and the ledger would then refuse every later operation via `_check_rows(..., target)`. An irreversible cutover of an unusable ledger, then fail-closed. The code is right; the test is missing.
- **Minimal fix:** one parametrized test: insert a bad reservation row into the synthetic legacy ledger, open with the migration profile, expect `ClaudeLedgerError` with the database and pin unchanged.
- **Class:** untested guard in a state-transition predicate. **Siblings probed:** `:398` (target branch `_check_rows`, covered by reopen tests), `:482-510` (`_check_rows` bodies).

### F2 - P3 - test gap: witness-pin recheck on reopen and per transaction is unpinned (reproduced by mutants)

- **Files:** `claude_call_ledger.py:398` (reopen of an already migrated ledger) and `:587` (every named-window transaction).
- **Probe (mutants M1, M2):** replace each `_check_named_pin(...)` call with `pass`; same test selection.
- **Observed:** both `85 passed` (survive). **Expected:** a test that fails when a foreign, replaced or deleted pin is accepted on a live or reopened ledger.
- **Impact:** the existing pin tests cover only cutover and fresh creation (`test_claude_window_escalation.py:548`, `:514`). A pin replaced after open would be accepted by the object that is already open; the hash and instance checks still hold, so the budget cannot be split, only the name-to-path witness is weaker than designed.
- **Minimal fix:** after a successful migration, overwrite the pin with foreign bytes and with a deleted pin; assert both `ClaudeCallLedger(...)` and an already open ledger's next `reserve` refuse.
- **Class:** defence-in-depth check without a killing test. **Siblings:** `:414` (create path, killed by the author's mutant 6), `require_store_transfer_window` pin call at `:1701` (read-only; covered through preflight tests only by the migrated path).

### F3 - P3 - wrong-reason pass in a changed test

- **File:** `tests/unit/test_demo_overlay_655.py:160-168`.
- **Probe:** read-only reasoning. The overlay now carries `named_escalation_role_limits` and the source digest; the case deletes only `reader_window`. `ClaudeLedgerSettings.limits_fit` (`claude_settings.py:451-461`) fails first with "named_escalation_role_limits need a finite named window total", which the loosened regex `reader_window|named_escalation_role_limits` accepts. Nested-model validation failure stops pydantic before the `RuntimeSettings` after-validators run.
- **Observed vs expected:** the test passes for the new-block reason and no longer exercises the original guard (a store-transfer profile without a named window is refused by `RuntimeSettings`). **Evidence class:** `reasoned` (path above, not executed; probe budget was used on mutants).
- **Impact:** the decision-655/658 guard loses its regression test.
- **Minimal fix:** delete the new block and the source key from the overlay before deleting `reader_window` in this case, and keep the old regex for the `reader_window` branch.
- **Class:** assertion weakened to follow a new error message. **Sibling:** line 166 branch (reader = 0) still raises "reader_window requires a finite reader ceiling", still matched.

### F4 - P3 - zero-wait on fresh creation and on the read-only hint can leave or cause a refusal that needs manual repair (reasoned)

- **Files:** `claude_call_ledger.py:288` (`no_wait=source is not None` applies to fresh creation, not only cutover), `:384` (hint read with `timeout=0`), `:373`.
- **Scenario A:** `xb` creates the file, then the first transaction or pin write fails (zero wait busy, disk full, crash). The empty file stays; every later open treats it as an existing ledger and refuses (`test_649_existing_empty_database_is_not_new_target` makes this intended), so recovery is manual deletion of the empty file and any pin.
- **Scenario B:** two openers on a missing file: the loser takes the `FileExistsError` branch and its hint reads an empty database (refuses, fine); in rollback-journal mode the loser's shared lock can make the winner's zero-wait commit fail, leaving scenario A.
- **Scenario C:** an already migrated open also does the zero-wait hint, so a writer holding an exclusive commit lock in rollback-journal mode (the stdlib fixture driver) can make a routine open refuse. WAL (the pysqlite3 production profile) readers do not block.
- **Impact:** availability only, fail-closed; no budget reset. Not a defect against decision 669 (the empty-file refusal is tested on purpose).
- **Minimal fix (optional):** apply `no_wait` only to the cutover branch, and let the hint use the configured busy timeout; document the manual repair of a half-created target in the PM runbook.
- **Class:** lifecycle/atomicity of create-exclusive. **Siblings:** `_check_named_pin(create=True)` at `:352` and `:414` (pin left by an interrupted commit is reused, tested at `test_claude_window_escalation.py:548`).

### F5 - P3 - residual, by design: operator quiescence is the only protection for old-code processes

- **Observed (reasoned from the diff):** pre-669 code checks the budget hash only at open (the old `__init__` comparison), so a pre-669 process that opened before the cutover keeps writing with no per-transaction recheck. The new code rechecks per transaction (`:581-587`), so any 669-code object that opened before the cutover refuses afterwards (tested at `test_claude_window_escalation.py:411`). The cutover is also triggered implicitly by the first writable open of any of the four overlays.
- **Impact:** if an old-code service is running during the cutover, its spend is not blocked. The task file already names drain-and-stop as a precondition.
- **Minimal fix:** none in source; the PM runbook must stop all four services (edit, generation, knowledge, reader/index) before the first writable open, and open the ledger once under a controlled command.

## Verified clean (examples of what was probed)

- Migration acceptance: stored == declared source == derived legacy is enforced at `:358` (declared == derived) and `:402-406` (stored == declared); a forged digest, changed total or evaluation ceiling, changed role block after migration, wrong path/schema/instance all refuse (`test_claude_window_escalation.py:454-486`, property test at `:569`, author's mutants 1, 2, 7 killed).
- Row preservation and double run: `ledger_contents` compares every non-meta dump line before and after, and a second open is idempotent (`:381-415`).
- Stale object after cutover: legacy reader object refused at the next transaction (hash recheck `:581-586`); read-only preflight refuses while the cutover is pending and passes after (`:391`, `:408-410`).
- Fresh create: `xb` plus pin-exists refusal blocks overwrite; link/containment through `paths.resolve` and identity pin in `_transaction` (`:549-556`); deleted ledger with pin refuses (`:531-534`).
- Budget admission: one `BEGIN IMMEDIATE` covers window total, role ceiling, job/day/key/error caps and USD (`:621-770` region); retries and repairs weigh by stored attempts; crash states stay spent (664 mutants killed).
- Concurrency test exists for the last role and total slot (`:235-256`); the author's mutation set was not rerun.

## Coverage table

| Dimension | Result |
|---|---|
| Correctness of cutover predicates and transaction | clean (no code defect) |
| Budget admission: retries, repairs, crash, concurrency | clean (664 evidence and mutants accepted; not rerun) |
| Migration: unknown/forged digest, changed ceilings, row loss, double run | clean in code; F1 is a test gap for invalid legacy rows |
| Stale profile / already open ledger after cutover | clean in code; F5 residual for pre-669 processes |
| Fresh-create path (overwrite, link, containment) | clean; F4 availability edges |
| Witness pin | clean in code; F2 test gap |
| Configuration audit (every limit a validated profile value, missing/invalid refused) | clean: block, source and grant fields are strict, closed, refused when missing; literals classified protocol-bound/safety-bound; `le=CALL_LIMIT_STORAGE_BOUND` is the existing storage bound |
| Test quality: exact reasons, controls | F1, F2, F3; `pytest.raises(ClaudeLedgerError)` carries no reason text (the exception has no message), so refusals are told apart only by their setup |
| Secrets / provider calls | clean: no provider, network or `.secrets/` access in the delta; SAM transport text-only |
| Docs | not reviewed beyond the task file (PM documents at acceptance) |

## Probes run (3 of 3; scratch loader, no source edit)

| Mutant | Change | Result |
|---|---|---|
| M1 | drop pin recheck in the migrated-reopen branch (`:398`) | survived, `85 passed` |
| M2 | drop per-transaction pin recheck (`:587`) | survived, `85 passed` |
| M3 | drop legacy row validation before cutover (`:407`) | survived, `85 passed` |

Command: `.tmp/w669rev/run_mut.ps1` through the root `test_slot.py`, one worker, `PYTHONPATH` = worktree `src`, loader asserted `MUTANT LOADED` from the scratch copy. Full suite, Ruff, mypy: `not_run` (frozen manifest; reviewer reruns only on suspicion). Live ledgers, provider and GPU: `not_run` by scope.

## Handoff

- **Current status:** review complete; verdict ACCEPT with five P3 items.
- **What was already done:** read task file and delta, traced cutover, fresh create, stale-object, preflight, admission and settings paths; 3 mutants run (all survived, F1/F2).
- **What the next agent must do:** optionally add the three tests (F1, F2, F3) and the runbook line (F5); decide whether F4 needs `no_wait` limited to cutover.
- **What must not be repeated:** the migration/admission mutants the author already killed; any access to the real 649 ledger.
