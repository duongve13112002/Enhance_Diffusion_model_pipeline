> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R3-PERF-REVALIDATE, attempt 1

Developer (Sonnet 5.5, effort high). Branch `r3-perf-revalidate-20261010` from INT `8415bf6`. High risk: authority and revocation for reference use.

## Research evidence

| Source | Raw/summary | Finding | Class |
| --- | --- | --- | --- |
| cProfile + counting wrapper on `test_every_reference_consumer_runs_inside_one_dispatch[add-ordinary]` (this worktree, CPython 3.12.10) | raw (`.tmp/perf`, deleted) | 13,373 store opens per case; 537 `resolve_placement`, 179 `_stored_review_binding`, 119 `_load` calls; ~1.8 ms of path validation per open | experiment |
| `reviewed_authorizations.py` call tree | code inspection | One `_check_auto_reference_grant` runs `_load` twice, `_stored_review_binding` three times and `resolve_placement` about nine times, all for the same job in one call | code inspection |
| `contextvars` (stdlib 3.12) | documented behaviour | `ContextVar.set/reset` is per thread and per task; a new thread starts with the default | documented |

## Profile evidence

- Not a quadratic loop and not repeated hashing. The cost is the number of store opens: each open runs `_validated_database_path` (project-root and parent resolves, symlink and junction checks) and identity checks, about 1.8 ms. Time is dominated by `nt._getfinalpathname` (14 s of 102 s under cProfile) and sqlite execute (7.5 s).
- Opens by store method (counter run, 13,373 total, ADD placement child): `read_artifact` 4,958, `artifacts_for_job` 3,317, `get_job` 2,268, placement reads about 2,700. (cProfile reports twice as many `_connection` calls because it also counts the generator frames.)
- Cause: per check, `_fresh_auto_reference_authorization` is called twice (the check, then `auto_reference_material`); each `_load` re-derives the review binding and placement authority three times (`_load`, `_validate_support_evidence`, `_stored_review_binding`); `auto_reference_material` derives the binding again.
- Unshared work for one check, measured: ADD 223 opens (9 placement, 3 binding, 2 load); REPLACE 60 opens.

## Invariant

Every check that ran before still runs, against store state read during the same call. Derivations (`_stored_review_binding`, `resolve_placement`, `_load`) repeated inside one top-level call (`_check_auto_reference_grant`, `auto_reference_material`) are computed once. Nothing is kept between calls: the scope is a `ContextVar` set for the call and reset in `finally`, so a later check, mint or dispatch re-reads everything. The following stay live and are never memoised:

- `auto_reference_purge_state` (both reads in a check: `require_auto_reference_current` and the one in material), artifact byte reads, `verify_stored_replies`;
- the registry lookup `get_authorization` (a replaced or deleted record is a different key or no hit);
- every expiry/clock comparison, including the closing `bundle.expires_at` and safety-margin checks. A shared placement authority carries its own absolute monotonic expiry (`placement_authorizes_plan`), so sharing does not extend it.

Failures and `None` placement results are not stored. Memo keys: authorization record equality; `(job_id, audit_context)` equality; `(child_job_id, actor_id)`. A scope belongs to one registry and one context (thread or task). The scope is never held across a consumer dispatch (`_dispatch_auto_reference_grant` opens it only around the check). The mint (`auto_reference_use`) is not wrapped, so its closing `_check_auto_reference_grant` stays an independent evaluation.

Residual effect: inside one check, placement state (child cancel, deadline) is read once at the first derivation instead of up to nine times; the closing purge-state and expiry reads are live and the next check re-reads everything. This is the same point-in-time semantics a check always had, over a shorter window.

## Change

- `src/image_correction/reviewed_authorizations.py`: `_EvaluationScope`, `_EVALUATION_SCOPE`, `ReviewedExecutionRegistry._evaluation_scope/_active_scope`; `resolve_placement`, `_load`, `_stored_review_binding` wrap their previous bodies (`_resolve_placement`, `_load_uncached`, `_stored_review_binding_uncached`, unchanged); `auto_reference_material` and `_check_auto_reference_grant` open the scope. The binding is returned as a shallow copy.
- `tests/unit/test_auto_reference_dispatch_cost.py` (new, 26 tests).

## Timings

| Measure | Before | After |
| --- | --- | --- |
| Store opens, one case `add-ordinary` (counter) | 13,373 | 3,769 |
| Store opens, one check ADD / REPLACE | 223 / 60 | 60 / 30 |
| `use_guard::..._runs_inside_one_dispatch[add-ordinary]` | 58.7 s | about 15 s |
| `[add-composite]` | 72.5 s | 21.2 s (under `-n 2`) |
| `[replace-ordinary]` / `[replace-composite]` | 10.3 s / 13.4 s | not re-timed alone (file run below) |
| Both files, 119 cases, `-n 2` | not run (estimate from the task evidence: about 1 h serial) | 638 s (10 min 38 s), 119 passed |

Longest remaining case: `test_revocation_interleavings_never_dispatch_revoked_bytes` 190 s (a Hypothesis test with many examples; not re-baselined, so its before time is `not_run`). Each ADD case is now 15-22 s.

## Tests

- Work bound (opens and derivation counts, no wall clock): `test_one_check_derives_each_chain_once_and_opens_boundedly` (ADD <= 80, REPLACE <= 40; load 1, binding 1).
- Equivalence: `test_shared_and_unshared_checks_decide_alike` (ADD/REPLACE x valid, owner revoked, blob revoked, clock expired, authorization gone; same exception type and message as the unshared path). The existing 119 cases of both files pass unchanged.
- Revocation between reads: `test_revocation_between_reads_of_one_check_is_seen` (revoke right after the first purge-state read; owner and blob selectors), `test_revocation_between_two_checks_is_seen`, `test_expiry_is_read_live_inside_one_check` (clock jumps after the derivations).
- No carry-over and keying: `test_nothing_is_carried_from_one_check_to_the_next`, `test_shared_derivations_are_keyed_by_every_input`, `test_the_scope_is_per_call_context_and_thread`.

## Checks

| Check | Result |
| --- | --- |
| `ruff format --check src tests/unit/test_auto_reference_dispatch_cost.py` | `242 files already formatted` |
| `ruff check` (changed files) | clean after one `SIM117` autofix in the new test |
| `mypy src/image_correction/reviewed_authorizations.py` | `Success: no issues found in 1 source file`. Running mypy with the tests shows 467 existing errors in 30 other test files, none in the new test or the changed module |
| Both target files, `-n 2` | 119 passed, 638 s |
| New file + `test_reviewed_authorizations`, `_authorization_bindings`, `_reviewed_placement_authority`, `test_auto_reference_execution/_revocation/_consumer_lifetime/_one_door`, `-n 2` | 398 passed, 235 s |

## Mutants (copied tree, new test file only)

| Mutant | Result |
| --- | --- |
| M1 `_check_auto_reference_grant` without scope | killed (bound test) |
| M2 scope never reset | killed |
| M3 scope owner ignored | survived, then killed by the foreign-registry assertion added to `test_the_scope_is_per_call_context_and_thread` |
| M4 `_load` memo ignores record | killed |
| M5 binding memo ignores audit context | killed |
| M6 binding returned as shared dict | killed |
| M7 placement memo ignores actor | killed |
| M8 nested call does not join the scope | killed |

## Configuration audit

Configuration impact: None. No setting, schema, profile or default changed; the memo is an internal per-call optimisation with no user-controlled value. Literals added: the test-only open bounds (`test-only`) and the `ContextVar` name (`protocol-bound`, internal identifier). No row to override-test.

## not_run

- Whole-suite and Ubuntu CI run (PM at integration).
- Before-timing of both files with `-n 2` and of the 190 s Hypothesis test on the old code (only per-case before numbers were measured).
- Windows-versus-Linux comparison; GPU and live runs (none apply).
- Mutants beyond the 8 listed; no replay of mutants against the two large files.

## Handoff

- Current status: change and tests complete; ruff and mypy clean; staged with `git add` (three paths).
- Done: profile, scoped memo, 26 tests, 8 mutants, timings.
- Next agent/PM: review the invariant (no memo across calls, live purge/expiry reads), then integrate.
- Do not repeat: profiling; the unshared baseline counts above.
