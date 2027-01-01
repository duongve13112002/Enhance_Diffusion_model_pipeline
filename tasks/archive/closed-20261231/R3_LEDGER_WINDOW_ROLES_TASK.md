> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R3 ledger window roles task (decision 658, B1)

## Task brief

- **Task name:** a named Claude ledger window may host several roles, each under its own `role_limits` ceiling.
- **Responsible role:** implementer (code); Step 0 written, waiting for PM approval.
- **Task difficulty and assigned model:** Claude Code, Sonnet 5.5 (`claude-sonnet-5-5`).
- **Reasoning effort and reason:** not explicitly set by the brief; none claimed.
- **Preloaded skills:** none.
- **Current status:** Step 0 only. No file other than this one is changed.
- **What was already done:** read `claude_settings.py` (300-402, 990-1066), `claude_call_ledger.py` (60-100, 398-434, 481-530, 1346-1428), `config.py` (12415-12540), `gemini_vlm_settings.py` (372-446), the ledger and overlay tests listed below.
- **Expected output:** R-261. Done check: see the finish line below.
- **Constraints:** no network, GPU, provider call; no Git writes; never touch `.tmp/pm-state/`, `.tmp/cli-jobs/`, other worktrees, root `configs/`, `.secrets/`.
- **What must not be repeated:** nothing yet.
- **Ignored evidence paths:** None (the verdict depends on tracked source and tests only).

### Research required before code

None external: project-owned config validators and SQLite accounting, no new library API. The facts below are source-verified in this worktree (file:line).

### Configuration impact

- `claude.ledger.reader_window` (+ `claude.roles.*`, `claude.ledger.role_limits.{planner,audit,verification,reader}`, `claude.ledger.max_successful_calls`): schema `ClaudeLedgerSettings` / `ClaudeRoleLimits`, profile source `configs/overlays/demo-8gb-store-reader.yaml` and the vast overlays. No new key and no new default: the existing keys change meaning only in the validator. Budget hash (`_evaluation_budget_hash`) input is unchanged, so no ledger needs a new path.
- Models, paths, devices, timeouts, lifecycle: not affected.

## Step 0 (decision 336)

### Facts found (source-verified)

| # | Fact | Source |
|---|---|---|
| F1 | The dedicated rule is one `if`: a named `reader_window` with `escalation.enabled` or any non-reader role allowed is refused with "claude.ledger.reader_window is dedicated to the reader role". | `claude_settings.py:1056-1060` |
| F2 | `ClaudeRoleLimits` already has all four evaluation roles and the ledger already counts per role AND total: `admits(spent + weight, max_successful_calls) and admits(role_spent + weight, role_limit)`. The rule is therefore a validator gate only, not an accounting gap. | `claude_call_ledger.py:1363-1377`, `claude_settings.py:347-356` |
| F3 | Every profile must declare every `role_limits` key (an absent key is refused); `null` means unlimited (`CallLimit` = int >= 1 or None). | `claude_settings.py:300-304`, `call_limits.py:26` |
| F4 | In a named window `api_error` rows count as spend for the whole window (`states` gets `api_error`), for every role. Today only reader calls exist there. | `claude_call_ledger.py:1367-1371` |
| F5 | An evaluation row whose role is not in `CLAUDE_ROLES` makes the whole ledger refuse (`_check_rows`); `reserve` rejects a role outside `CLAUDE_ROLES`. Each reservation also stores `total`/`role` limit labels (`_record_limits`). So "row without its role refused" and the per-role audit trail exist; they get explicit tests. | `claude_call_ledger.py:402-421, 481-529` |
| F6 | The store-transfer reader still needs a named window: `store_uses_claude != named_reader_window` is refused. That check is separate from F1 and stays. | `config.py:12504-12508` |
| F7 | Escalation calls (`purpose='escalation'`) are outside `_EVALUATION_COUNTERS` (`WHERE r.purpose='evaluation'`) and have their own budget (day/job/USD caps). | `claude_call_ledger.py:85-89` |
| F8 | Gemini has no single-role rule: `stage_limits` must name exactly the listed stages, each admitted against stage limit AND `window.max_window_calls`. It is the model of the target behaviour. | `gemini_vlm_settings.py:415-421`, `gemini_vlm_ledger.py:203-209, 514` |
| F9 | Tests that pin the dedicated rule or the single-reader window: `test_demo_overlay_655.py:88-103, 125-134`; `test_claude_call_ledger.py:201-219` (`counts_only_reader_calls`); `test_store_transfer_config.py:81-115`; `test_cloud_reader_config.py:119-131`; `test_reader_judges.py:344`; `test_vast_flow_profile.py:541`. None asserts the refusal message of F1 (grep of `dedicated to the reader` in `tests/unit` found only a comment at `test_demo_overlay_655.py:92`). | Grep, this session |

### Unknowns and failure modes

1. A weak check of "enabled role has its own ceiling": `null` (unlimited) would satisfy "has an entry" but give the role no ceiling inside a capped window.
2. `api_error` counting (F4) would silently apply to `verification` rows in a shared window and make verification count differently from every unnamed ledger.
3. Escalation in a named window: it has its own budget (F7), so allowing it would add a second budget regime to the window; not asked for.
4. A tracked profile that now loads but should not (the sweep must show every committed profile result is byte-identical before/after).
5. Hash drift: any change in `model_dump` shape would orphan existing ledgers (guarded by `HASH_BEFORE_THE_READER_ROLE`).

### Questions (ranked, each with a proposed answer)

1. **`null` role limit for an enabled role in a named window.** Proposal: refuse (every enabled role in a named window needs a finite ceiling, as the reader already does at `claude_settings.py:400`). A `null` for a role that is off stays legal.
2. **`api_error` counting in a shared window (F4).** Proposal: keep it a property of the `reader` role rows only (existing behaviour, byte-identical for reader-only windows); `verification`/`planner`/`audit` rows count with `_SPEND_STATES` as in unnamed ledgers. The total cap sums per-row-rule spend. Alternative (window-wide `api_error`) is more conservative but changes verification accounting inside the window.
3. **Escalation in a named window.** Proposal: stay refused (its budget is separate, F7). Only the four `role_limits` roles may share a window.
4. **Who must hold a ceiling.** Proposal: the roles enabled in `claude.roles.*` (reader plus planner_primary/planner_fallback -> `planner`, audit, verification); the validator names the role in its message.
5. **Window cap vs sum of role ceilings.** Proposal: unchanged rule `each role limit <= max_successful_calls` (reader 5000 + verification 5 under a 5000 window loads, as the brief's override case); the sum may exceed the window cap, the window cap then wins at spend time.

### Fail-closed invariant

A named `reader_window` admits a call only if all hold, evaluated in one `BEGIN IMMEDIATE` transaction: (a) the call's role is an enabled evaluation role with a finite own ceiling; (b) `role_spent + weight <= role_limit`; (c) `total_spent + weight <= max_successful_calls`; (d) `errors_held < max_api_errors`. At load: a role enabled without a finite own ceiling, any escalation, or a missing window name for the store reader is refused. No role gets a source default or ceiling. A row without a valid role refuses the whole ledger.

### Plan

1. `claude_settings.py:1056-1060`: replace the dedicated rule by (i) refuse `escalation.enabled`, (ii) for each enabled evaluation role require `role_limits.<role>` finite (messages name the role). The reader's existing checks (`401`, `1049`) stay. Update the comment on the `reader_window` field and the `role_limits` docs.
2. `claude_call_ledger.py:1363-1377`: apply the `api_error` rule per row role (Q2) instead of per window; keep the `role_spent` and total logic. `require_store_transfer_window` unchanged in behaviour.
3. Tests (new file `tests/unit/test_claude_ledger_window_roles.py`, plus edits of the pinning tests that assert "only the reader is on", F9):
   - override: reader 5000 + verification 5 in one window loads (profile-level, composed on the demo overlay);
   - spend: real SQLite ledger, 5 verification calls succeed, the 6th is `ClaudeBudgetExhaustedError` while reader calls continue;
   - refusals: enabled role with `null` ceiling; enabled role over the window cap; window cap reached first (reader spends the window, verification refused); escalation in a named window; store reader without a named window; a ledger row with an empty/unknown role refuses reopen;
   - audit trail: each reservation row keeps its role and its `role`/`total` limit labels;
   - Hypothesis property (derandomized `ci` profile): any sequence of (role, outcome) reservations never exceeds the window cap in total and never any role's ceiling;
   - existing-profile sweep: every tracked profile of `configs/**` that mentions `claude` loads with the same result as on the base commit (I record the base result first, count and source printed).
4. Docs once: `configs/README.md` (reader window paragraph), `docs/note` index entry if a note exists for the reader window, `implementation-notes.md` entry. Root `configs/` copies stay untouched (PM).
5. Mutants (3-5, scratch copies, focused tests): drop the per-role check; drop the total check; flip `api_error` rule; allow `null` ceiling; allow escalation.
6. Class sweep table (below) completed with a disposition per row; Ruff format/check and mypy on the changed modules, once.

### Class sweep (single-role assumptions around the ledgers), planned dispositions

| Site | Assumption | Planned disposition |
|---|---|---|
| `claude_settings.py:1056-1060` | window dedicated to reader | change (this task) |
| `claude_settings.py:394-401` | named window needs finite reader ceiling | keep (the store reader is the window's reason; Q1 extends the finite rule to other enabled roles) |
| `claude_settings.py:1049` | reader on exactly when ceiling != 0 | keep (reader-specific, independent of sharing) |
| `claude_call_ledger.py:1367` | `api_error` counts window-wide | change to per-row-role (Q2) |
| `claude_call_ledger.py:1380-1428` | store window check reads only `reader` | keep, add test that other roles' spend reduces the total it sees |
| `claude_call_ledger.py:1358` | hash drops `reader` when 0 | keep (hash stability) |
| `config.py:12504-12508` | store reader needs named window | keep (brief) |
| `config.py:12430-12434, 12532` | audit/reader ceilings hold one request | keep; verify nothing assumes the window holds only the reader |
| `config.py:14702-14709` | profile drops reader limit when 0 | keep |
| `call_limits.py:44,60` | `role_limits` key tables | keep (no new key) |
| `claude_audit.py:7` | audit counted against `role_limits.audit` | keep |
| `gemini_vlm_settings.py:379,415-421`, `gemini_vlm_ledger.py:514` | Gemini stage limit + window | no single-role rule found; no change |
| `tools/` | `grep reader_window|role_limits` over `tools/*.py` | 0 files (measured); no change |
| Tests F9 | pin single-reader window | edit only the assertions the new behaviour changes, list each |

### Finish line (checkable)

- Step 0 approved by the PM.
- New override, spend, refusal, audit-trail and Hypothesis tests green in one foreground `test_slot.py` pytest command (`-n 2`, `-p no:cacheprovider`, basetemp `.tmp/winroles/bt`), counts quoted.
- 3-5 mutants killed, count quoted, each on a scratch copy.
- Tracked-profile sweep: same load result before/after for every profile (numbers quoted).
- Class-sweep table filled with the actual disposition.
- Ruff format/check and mypy clean on the changed modules (exact output quoted).
- Scratch under `.tmp/winroles/` removed.

## Steps (Step 0 approved, Q1-Q5 all "yes")

1. `claude_settings.py`: the dedicated rule replaced by escalation refusal + a finite ceiling for every enabled role (message names the role). `claude_call_ledger.py` `_evaluation_admits`: `api_error` counts only for `reader` rows in a named window.
2. Tests: new `tests/unit/test_claude_ledger_window_roles.py` (22 tests incl. Hypothesis property vs a model); `test_demo_overlay_655.py:92` comment only.
3. Docs: `configs/README.md` (after the store-transfer paragraph), `implementation-notes.md` (new section at the end).

## Findings made while testing (measured)

- A `null` ceiling under a FINITE window total was already refused by `limits_fit` ("role limits must fit the global ceiling"); the new role-named check only fires when the window total is `null` (both covered by tests).
- Escalation test needs `escalation.roles.planner` and `triggers.per_request` on to reach the new check (earlier validators refuse an empty escalation).

## Configuration audit

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Override test and refusal test | Retained-literal class |
|---|---|---|---|---|---|
| Per-role ceiling in a named window | `claude.ledger.role_limits.{planner,audit,verification,reader}` | finite for every enabled role in a named window; `<=` window total | `configs/overlays/demo-8gb-store-reader.yaml` (reader 5000), `configs/claude-vlm.example.yaml` | override: `test_a_non_default_ceiling_per_role_is_a_profile_value`, `test_a_named_window_loads_with_the_reader_and_a_verification_ceiling`; refusals: `test_an_enabled_role_needs_a_finite_ceiling_in_a_named_window` (3), `test_a_role_ceiling_above_the_window_cap_is_refused`, `test_an_absent_role_limit_key_is_refused` (2) | configurable |
| Window total | `claude.ledger.max_successful_calls` | unchanged | same | `test_the_window_cap_is_reached_before_the_reader_ceiling` | configurable |
| Escalation in a named window | `claude.escalation.enabled` | refused with `reader_window` | n/a | `test_the_escalation_budget_is_refused_in_a_named_window` | safety-bound (separate budget regime) |
| `api_error` spend of the `reader` role | `claude.ledger.reader_window` (presence) | per row role | demo overlay | `test_api_error_spends_the_window_for_the_reader_only` | protocol-bound (decision 589) |
| Source literals added | `"reader"`, `"api_error"` role/state names in `_evaluation_admits` | existing vocab | n/a | covered above | protocol-bound |

## Class sweep (actual dispositions)

| Site | Assumption | Disposition |
|---|---|---|
| `claude_settings.py` (was 1056-1060) | window dedicated to reader | changed |
| `claude_settings.py:394-401` | named window needs finite reader ceiling | kept |
| `claude_settings.py:1049` | reader on exactly when ceiling != 0 | kept |
| `claude_call_ledger.py` `_evaluation_admits` | `api_error` counts window-wide | changed to per row role |
| `claude_call_ledger.py` `require_store_transfer_window` | reads only `reader` | kept; `test_the_store_transfer_check_sees_the_spend_of_the_other_roles` pins that other roles' spend closes it |
| `claude_call_ledger.py:1358` hash drops `reader` when 0 | hash stability | kept; `test_claude_call_ledger.py` hash tests pass |
| `config.py:12504-12508` | store reader needs named window | kept (brief) |
| `config.py:12430-12434, 12532` | audit/reader ceilings hold one request | kept, no sole-reader assumption found |
| `config.py:14702-14709` | profile drops reader limit when 0 | kept |
| `call_limits.py:44,60` | key tables | kept, no new key |
| `claude_audit.py:7` | docstring | kept |
| `gemini_vlm_settings.py:415-421`, `gemini_vlm_ledger.py:514` | stage limit + window | no single-role rule; unchanged |
| `tools/*.py` | `reader_window`/`role_limits` | 0 files (measured), unchanged |
| pinning tests (F9) | only reader window | none asserted the old message; only `test_demo_overlay_655.py:92` comment changed |

## Checks (measured)

- New file: 22 passed (`pytest -n 2`, 8.39 s) before the final format; re-run below.
- Combined suite 1 (new + ledger + overlay + store/cloud reader + claude_config + sweep + key_effect + evidence_hash_scopes + json_depth, 14 files): 784 passed, 2 skipped, 3 failed in 333 s. Failures: (a) `test_claude_config.py::test_cloud_role_security_and_exclusive_fallbacks` fails identically on a scratch root with the HEAD versions of both changed modules ("a local sam concept provider converts its English concept...", 1 failed in 13.9 s): pre-existing; (b) `test_tracked_config_sweep.py::test_no_test_reads_the_configs_directory_unregistered`: offenders are `test_count_noun_quote_637.py:206` and `test_vllm_local_schema_guard.py:749`, files I did not change (`git status`: 3 modified, 2 new, none of them): pre-existing, not re-run on base (needs git); (c) the escalation test of mine, fixed afterwards.
- Combined suite 2 (ratchets, pins, importers, 26 files): 1905 passed, 1 skipped, 9 failed, 2 errors. On the scratch base root the same files give: `test_int_ceilings` 2 errors, `test_float_ceilings` 1, `test_ceiling_compare_ratchet` 2, `test_language_table_ratchet` 2, `test_claude_arm_config` 1 failures: pre-existing (6 failed + 2 int_ceilings errors). `test_claude_merged_escalation::test_a_reply_beyond_a_dropped_bound...` passed on re-run alone (56 passed with usd_all_calls). `test_claude_usd_all_calls` 2 smoke tests fail with `claude_smoke_endpoint_required` (the run environment has `ANTHROPIC_BASE_URL` unset); the scratch root could not import that file, so base-verified: `not_run`; attribution to the environment is by the error name only.
- Profile sweep (`load_runtime_settings` over every tracked `configs/**/*.yaml` plus `ClaudeSettings` of every tracked `claude:` block): 176 entries before and after, 0 changed (60 ok, 82 refused, 33 skipped; refusals are the same before/after).
- Mutants (scratch copy, focused files `test_claude_ledger_window_roles.py` + `test_claude_call_ledger.py`, `-x`): M1 api_error for every role, M2 api_error never, M3 role ceiling dropped, M4 window total dropped, M5 null ceiling allowed, M6 escalation allowed, M7 role count ignores role: 7 of 7 KILLED.
- Ruff: `ruff format --check` on the 4 changed py files: "4 files already formatted"; `ruff check`: "All checks passed!". mypy on the three files: 7 errors, 6 in the untouched `tests/unit/claude_fixtures.py` (pre-existing) and 1 in my test (fixed afterwards).

## Fix round 1 (QA feedback on commit 4e92c0b5; PM rulings applied)

Bug class: "the ledger trusts a load-time-only gate" (the ledger admits by ceiling only and trusts `ClaudeSettings` plus the client's `roles.allows`).

- **F-01 (ledger, null ceiling):** `_evaluation_admits` refuses any role whose `role_limits.<role>` is `None` in a named window (`claude_call_ledger.py`, before the `admits` calls).
- **F-03 (role that is off is 0):** `ClaudeRoleLimits.planner/audit/verification` are `CallLimitOrZero` (like `reader`; `0` admits nothing at the ledger: `admits(weight, 0)` is False). `ClaudeSettings` now refuses (a) an enabled role with ceiling 0 in any window, (b) in a named window an enabled role with `null`, (c) in a named window a role that is off with a `null` or non-zero ceiling; each message names the role. Outside a named window a role that is off keeps any ceiling (pinned).
- **F-02 (rejected):** explicit `null` window total stays allowed (decision 457). `configs/README.md` reworded: ceilings `<=` the total "when that total is finite", the bound by the sum of finite enabled ceilings.
- **Sonnet 1-3:** tests `test_the_error_stop_is_shared_by_every_role_of_the_window` (errors=3), `test_a_planner_fallback_with_a_null_ceiling_is_refused_in_a_named_window`, `test_a_retrying_call_weighs_its_attempts_against_the_role_ceiling` (2-attempt calls, ceiling 3). **Sonnet 4:** the overlay comment reworded.
- **Profiles changed (all tracked, before -> after `role_limits`):** `configs/overlays/demo-8gb-store-reader.yaml` (planner/audit/verification absent -> 0/0/0, reader 5000 unchanged, comment reworded), `vast-edit.yaml` and `vast-generation.yaml` (same absent -> 0/0/0), `vast-knowledge-service.yaml` (60/60/60 -> 0/0/0). The four overlays share one ledger (`store-transfer-649`), so their role_limits stay identical (pinned by `test_the_window_matches_the_vast_overlays...`). The budget hash input now includes planner/audit/verification 0 for these profiles: a ledger file opened with the old values at `runs/claude-provider/store-transfer-649.sqlite3` would refuse; none exists in this worktree (`runs/claude-provider` absent), the PM must check the root.
- **Not edited (ignored per-machine files, PM-owned):** `configs/evaluation/demo655-{edit,gen,r3-gen-8gb,r3-gen-8gb-correction}.local.yaml` carry `planner/audit/verification: 60` (lines 1688-1692 / 2488-2492); under the new rule they are refused at load until they carry `0` there (or the demo overlay is re-composed).
- **Class sweep ("ledger trusts a load-time gate"):** callers of `reserve` in `src/`: only `claude_client.py:864` (`ledger.reserve`, after `prepare()` which gates on `roles.allows`, line 658) and `claude_call_ledger.py:1422` (store-transfer check, role `reader`, now also null-safe through `_evaluation_admits`); `reserve_escalation` (line 852) is the separate escalation regime, refused in a named window. The unnamed window: a role that is off keeps its finite ceiling and the client gate stays its only guard (pre-existing, unchanged, per the ruling). The ledger-level refusal is pinned by `test_the_ledger_refuses_a_role_with_a_null_ceiling_in_a_named_window` and `..._every_call_of_a_role_that_is_off`.
- **Tests:** new file 40 passed (`-n 2`, 10.84 s). `test_call_limit_null.py` updated: `0` is skipped as an invalid limit for all four role rows (`ROLE_ROWS`).
- **Mutants (scratch copy, new file + `test_claude_call_ledger.py`):** M1 error stop reader-only, M2 planner gate reads `planner_primary` only, M3 role weight 1, M4 ledger null gate removed, M5 off-role check removed, M6 enabled-zero check removed, M7 off-role non-zero allowed, M8 total cap dropped: 8 of 8 KILLED (failing counts 1,1,1,1,6,6,3,5).
- **Profile sweep (176 entries: `load_runtime_settings` of every tracked non-overlay profile + `ClaudeSettings` of every tracked `claude:` block), base = HEAD files in a scratch copy:** before 60 ok / 82 refused / 33 skipped, after 60 / 82 / 33, 0 entries changed. The overlays are partial and composed on a base in the tests, which passed.
- **Wider suite (one command, 28 files, `-n 2`):** 2034 passed, 4 skipped, 7 failed: 3 in `test_call_limit_null` (the 0 ceiling, fixed afterwards), `test_claude_config::test_cloud_role_security_and_exclusive_fallbacks` and `test_claude_arm_config::test_every_tracked_profile...` (both failed on the scratch HEAD copy in round 1), `test_store_transfer_consumers::test_unsafe_transfer_drop_reaches_the_s25_preflight_gate` x2 (fails identically on the HEAD scratch copy: 2 failed, 15 passed).

## Handoff

- **Current status:** Step 0 written; no source edit.
- **What was already done:** source reading and fact table F1-F9.
- **What the next agent must do:** wait for PM answers to Q1-Q5, then implement the plan.
- **What must not be repeated:** the reading of the files listed above.
