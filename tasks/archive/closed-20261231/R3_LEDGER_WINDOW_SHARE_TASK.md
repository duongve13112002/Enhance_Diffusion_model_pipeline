> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# Decision 658 follow-up: one named window shared by profiles with different enabled roles (R-261)

Base: r3-batch-20261011 (658 merged in bb2d2100, fix round 698eb953). Branch to be created by the PM in this worktree.

Problem (measured by the PM): `_evaluation_budget_hash` binds `role_limits`; 698eb953 forces an off role to 0 in a named window; the demo verified-edit profile has `verification: 5` while every other profile of window `store-transfer-649` has `verification` off, so the hashes differ and the profiles cannot share the window (656 needs them to).

PM decision pending user review: every role ceiling finite in a named window; off roles may carry any finite value; all sharers declare identical `role_limits` (planner 0, audit 0, verification 5, reader 5000).

Step 0, results and audit go below.

## Step 0 (decision 336; measured by reading code and configs, no edit made)

Worktree: branch `r3-ldg-share` at 7398fdd9.

### Measured facts

1. **Hash inputs.** `_evaluation_budget_hash` (`claude_call_ledger.py:1346-1360`) hashes `ClaudeLedgerSettings.model_dump()` minus `path`, `escalation_window_seconds`, `busy_timeout_ms`, `sqlite_driver`, `sqlite_minimum_version`, `sqlite_accepted_risk`; so the inputs are: `max_successful_calls`, `max_api_errors`, `role_limits.{planner,audit,verification,reader}` and `reader_window` (omitted when `None`; `role_limits.reader` omitted when 0, never the case in a named window). Preflight `require_store_transfer_window` (line 1421) compares the same hash with the ledger meta.
2. **Comparison across profiles (measured by grep of the ledger blocks).**

| Profile | max_successful_calls | max_api_errors | reader_window | planner / audit / verification / reader |
|---|---|---|---|---|
| overlays `demo-8gb-store-reader`, `vast-edit`, `vast-generation`, `vast-knowledge-service` (today) | 5000 | 20 (the knowledge-service overlay states it; the other three inherit 20 from every base: dev, linux-h200, r3-gen-8gb, r3-gen-8gb-correction all 20) | `store-transfer-649` | 0 / 0 / 0 / 5000 |
| root `demo655-edit-verified.local.yaml:1689-1693` | 5000 | 20 | `store-transfer-649` | 60 / 60 / 5 / 5000 |
| root `demo655-edit.local.yaml`, `demo655-gen.local.yaml` (same lines) | 5000 | 20 | `store-transfer-649` | 60 / 60 / 60 / 5000 |

   Only `role_limits` differs, so it is the sole obstacle (the demo files also carry 60 for planner/audit/verification, which today's load rule would refuse: another reason to move them to the shared values; PM-owned files).
3. **Only guard of an off role is the client gate.** `claude_client.py:658` (`roles.allows`) precedes `self._ledger.reserve` (864); the only other Claude reserve path is `reserve_escalation` (852), refused in a named window. After the change the ledger no longer refuses an off role that has a finite non-zero ceiling.
4. **No digest pin covers an overlay file**: the sha256 of each of the four overlays appears in no tracked `.py/.json/.yaml/.md/.txt` file (grep). Config-digest pins of composed profiles are checked by the digest-pin tests in the run.
5. **Tests that pin the old rule**: `test_claude_ledger_window_roles.py:150` (`role_limits.{role} must be 0` for an off role) and its helper default (line 35); `test_call_limit_null.py` `ROLE_ROWS` skip for 0; `test_demo_overlay_655.py` only asserts the roles are disabled (line 103), not the values.

### Unknowns

- Whether the existing root ledger `runs/claude-provider/store-transfer-649.sqlite3` already holds calls. Its meta `budget_sha256` binds today's `role_limits`; any change of `role_limits` (here verification 0 -> 5) changes the hash, so the ledger refuses to open (the `ClaudeLedgerSettings` comment says "a non-zero window is a new hash and needs a fresh ledger path"). Not measured (I may not open root `runs/`).
- Whether the null-total bound statement in `configs/README.md` (F-02) is used by another document; found by grep in step 1.

### Questions (ranked)

1. **Ledger 649 hash.** After the change the shared hash differs from any ledger created with 0/0/0/5000 or 60/60/5/5000. Proposal: I change nothing outside the worktree and list the consequence for the PM (a ledger with recorded calls needs the PM's decision: a new window name and file, or a fresh ledger). Is that right?
2. **Defence in depth.** The ledger stops refusing an off role with a finite ceiling. Proposal: add a ratchet test that every `ClaudeCallLedger.reserve` call site in `src/` is the gated client (`claude_client.py`), and that the client refuses an off role in a named window before reserving (test through the client). Add it?
3. **Message when a sharer's `role_limits` differ.** The window hash refuses at ledger open and at the preflight, not at profile load (profiles load independently). Proposal: keep it that way and test both entry points; no cross-profile load check. Right?
4. **README F-02 bound.** With every ceiling finite the null-total bound is the sum of the four ceilings (0 + 0 + 5 + 5000 = 5005 in the overlays). Proposal: state it as "bounded by the sum of the finite ceilings" and remove the claim that disabled roles are 0. Right?
5. **Off role value in committed non-window profiles.** Unchanged: outside a named window any ceiling (finite or null) stays allowed for an off role. Confirm no change there.

### Plan (about 25 more tool calls)

1. `claude_settings.py` role loop (1068-1087): drop the "off role must be 0" branch; in a named window require a finite ceiling for every role (an enabled role: finite and non-zero; an off role: finite, 0 allowed); messages name the role. Update the `ClaudeRoleLimits` comment. `claude_call_ledger.py` is already fail-closed on `None` (1385); only its comment is reworded (spends/role-ceiling comments mention "off is 0"). No change to the hash.
2. Four overlays: `role_limits` planner 0, audit 0, verification 5, reader 5000 (before: 0/0/0/5000 in all four; after: 0/0/5/5000 in all four); fix the `demo-8gb-store-reader.yaml` comment (line 38).
3. Tests (`test_claude_ledger_window_roles.py`, plus one in `test_demo_overlay_655.py`): (a) two profiles with different enabled roles (reader only; reader + verification) and identical `role_limits` open the same ledger file (same hash) and through the client each admits only its own enabled roles (the other is refused by the gate before the ledger and writes no row); (b) a profile whose `role_limits` differ is refused by the window hash at `ClaudeCallLedger` open and by `require_store_transfer_window`; (c) an off role with `null` is refused at load; an enabled role with 0 is refused; an off role with 0 or 5 loads; (d) the four overlays declare identical `role_limits` (a test of the committed files); (e) if Q2 is yes, the reserve-call-site ratchet; (f) one Hypothesis property over ceilings in {null, 0, 1..5000} x enabled in {on, off} for a named window: the load result equals the stated rule. Replace the old "off role must be 0" test.
4. `configs/README.md`: new rule and the F-02 bound; `implementation-notes.md`: dated entry (PM decision pending user review).
5. Class sweep, measured: the hash-input table above (done) plus a one-time profile sweep over the 176 tracked entries (before/after validity).
6. Mutants (3-6, scratch copy): M1 restore the "off must be 0" rule (killed by the shared-window test); M2 allow `null` for an off role in a named window; M3 remove the ledger `None` refusal; M4 drop the enabled-zero refusal; M5 remove `role_limits` from the hash (killed by the window-hash test); M6 ledger admits a role beyond its ceiling.
7. Checks: one slot-limited command with the five suites named in the brief plus the digest-pin tests, `-n 2`, basetemp `.tmp/winshare/bt`; Ruff and mypy on the changed files; scratch removed.

### Finish line

Profiles with different enabled roles share one window (tested); `null` refused for any role in a named window (load and ledger); an enabled zero refused; the four overlays identical (before/after listed above); mutants quoted; Ruff/mypy clean on changed files; the change left in the worktree; scratch removed.

## Steps (PM rulings: Q1 no root change, ledger 649 absent; Q2 ratchet and client test yes; Q3 hash refusal at open and preflight; Q4 sum bound; Q5 non-window unchanged)

1. `claude_settings.py`: the "off role must be 0" branch is replaced by one rule: in a named window every role ceiling is finite (message names the role; 0 allowed for an off role); the enabled-zero refusal is kept for any window; `ClaudeRoleLimits` and loop comments reworded. The ledger code is unchanged (its `None` refusal at `_evaluation_admits` already holds).
2. Overlays, `role_limits` before -> after (identical in all four):

| Overlay | before (planner/audit/verification/reader) | after |
|---|---|---|
| `demo-8gb-store-reader.yaml` | 0 / 0 / 0 / 5000 | 0 / 0 / 5 / 5000 |
| `vast-edit.yaml` | 0 / 0 / 0 / 5000 | 0 / 0 / 5 / 5000 |
| `vast-generation.yaml` | 0 / 0 / 0 / 5000 | 0 / 0 / 5 / 5000 |
| `vast-knowledge-service.yaml` | 0 / 0 / 0 / 5000 | 0 / 0 / 5 / 5000 |

   Nothing else in the hash inputs differs (5000 total, 20 errors, window name `store-transfer-649`). No digest pin covers an overlay file (Step 0 fact 4).
3. Tests (`test_claude_ledger_window_roles.py`, now 50 nodes by parametrization; `test_demo_overlay_655.py` +1): off role with 0, 3 or 5000 loads; off role with `null` refused (3 roles); two sharers (reader only; reader + verification) open the same ledger file and both pass the store-transfer preflight; through the real `ClaudeStageClient` the reader-only sharer refuses a verification request before any reservation (no row, no SDK client) while the verified sharer's call lands in the shared count; each of the 4 ceilings changed by 1 is refused at ledger open (`ClaudeLedgerError`) and by `require_store_transfer_window` (`store_transfer_window_unreadable`); sum bound 5005 with an explicit null total; AST ratchet: the only `reserve`/`reserve_escalation` call sites on a ledger object in `src/` are in `claude_client.py` (measured set: `reserve`, `reserve_escalation`); Hypothesis property over role x ceiling {null,0,1,5,5000} x enabled x named (60 examples, derandomized) pins the load rule; the four overlays declare identical `role_limits` (`test_demo_overlay_655.py`). The old "off role must be 0" test was replaced.
4. `configs/README.md` (rule, sharing, client gate as the only guard, F-02 bound 5005, hash-value consequence) and `implementation-notes.md` (dated entry, PM decision pending user review) updated.

### Class sweep (measured)

- Hash inputs and the 4 overlays x 3 demo profiles: Step 0 table; only `role_limits` differed.
- Profile sweep (scratch, before = HEAD claude_settings + overlays, after = worktree): 18 tracked YAML files carry a `claude` block with `ledger` and `roles`; 10 valid after, 8 invalid both before and after (unchanged, partial blocks); changed: the four ignored `configs/evaluation/demo655-*.local.yaml` copies in this worktree went invalid -> valid (their off roles carry 60, which the old rule refused). The earlier 176-entry composed sweep was a scratch script that no longer exists: `not_run` as such; composed overlays are covered by `test_demo_overlay_655.py` and `test_vast_flow_profile.py` (passed).
- Still different from the overlays (PM, root files): the local demo files carry planner/audit 60 and verification 60 or 5, so they do not hash-match the overlays' 0/0/5/5000 until aligned.

### Checks (numbers)

- One slot-limited command, `-n 2`: `test_claude_ledger_window_roles`, `test_claude_call_ledger`, `test_demo_overlay_655`, `test_call_limit_null`, `test_cloud_reader_config`, `test_config_key_effect`, `test_evidence_hash_scopes`, `test_json_depth`, `test_store_transfer_config`, `test_vast_flow_profile`, `test_runtime_pins`, `test_requirement_pins`, `test_repin_638`: first run 1263 passed, 5 skipped, 3 failed (all three in my new tests: a plugin-less property case with no role enabled, a reader ceiling above the 5000 total, and a too-broad ratchet; fixed). After the fixes: window roles + demo overlay + call_limit_null 704 passed, 4 skipped (the 0 skip in `test_call_limit_null` is intentional). The other suites were not rerun after the test-only edits (they did not change).
- 7 mutants on a scratch copy, each killed by a distinct test: M1 restore off-must-be-0 (`..._may_carry_zero_or_a_finite_ceiling...[3-verification]`), M2 allow null for an off role (`..._null_ceiling_is_refused_in_a_named_window`), M3 ledger accepts a null ceiling (`test_the_ledger_refuses_a_role_with_a_null_ceiling...`), M4 drop the enabled-zero refusal, M5 `role_limits` out of the hash (`test_a_sharer_with_another_ceiling...[planner]`), M6 ledger ignores the role ceiling (`test_the_sixth_verification_call...`), M7 client role gate removed (`test_each_sharer_admits_only_its_own_enabled_roles_through_the_client`). 7 of 7 killed. A first mutant run was invalid (a test of mine had a typing edit that broke it, so all 7 "failed" on one baseline failure); fixed and rerun.
- `ruff format --check`: `3 files already formatted`; `ruff check`: `All checks passed!`. mypy: no error in `claude_settings.py` or `test_claude_ledger_window_roles.py`; remaining errors are in `claude_fixtures.py` and `test_demo_overlay_655.py:214-216` (untouched lines).
- `not_run`: the full suite (decision 651); CI.

### Handoff

- Current status: window-share rule, overlays 0/0/5/5000, tests, README and notes done, uncommitted in the worktree; scratch removed.
- What was already done: code, 4 overlays, tests (shared window, client gate, hash mismatch at open and preflight, null refused, enabled zero refused, ratchet, property), 7 of 7 mutants killed, class sweep, Ruff/mypy.
- What the next agent must do: PM commits; PM aligns the root `demo655-*.local.yaml` ledger blocks to planner 0, audit 0, verification 5, reader 5000 (and checks nothing else in their hash inputs differs); CI.
- What must not be repeated: the Step 0 hash-input comparison and the mutant run; no ceiling was clamped in source and no test skipped or relaxed.
