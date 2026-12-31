> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R3-D453: measurement day cap plus merge-round P3 items (decisions 451, 453, 449 iii; R-261)

## Brief header (decision 336)

- **Goal:** (1) window 451 may hold 40 calls in one rolling day (pc_r1 and pc_r2, 20 each, same day) with no other window's cap changed; (2) the source scope is frozen at service start; (3) the freeze has a hash-stage failure test.
- **Done check:** see the finish line in the plan below.
- **Scope:** `configs/overlays/route-a-measurement.example.yaml`; comments only in `configs/evaluation/r3-pcr2-measure.example.yaml` and `src/image_correction/claude_settings.py:155-160`; `src/image_correction/image_generation.py` and `editor_service.py` (item 2); `tests/unit/test_pcr2_measure.py`, `tests/unit/test_source_scope_freeze.py` (+ one editor-app test); docs `configs/README.md`, `scripts/r3_e2e/README.md`.
- **Run limit:** CPU, offline. No paid call, GPU, model or network. Window 451 ceiling stays 1000. Every paid run still needs the user's per-run go (decision 365).
- **Trivial:** no.

## Task brief

- **Task name:** R3-D453.
- **Responsible role:** implementer (Sonnet 5.5, as invoked; effort not set by the brief).
- **Current status:** Step 0 written; waiting for the PM's go. No code changed.
- **Ignored evidence paths:** None (no local-only file decides a verdict).

## Step 0

### Findings that shape the plan (source-verified)

- The day cap is already a validated profile value, not a window property: `ClaudeEscalationBudget.max_calls_per_day` and `max_calls_per_key_per_day` (`claude_settings.py:444-446`, both `Field(ge=1)`, validator `job_fits_day` at :450 refuses a share above the key ceiling and a job cap above the share). No source constant clamps it.
- It is **shared across everything in the ledger**: `_day_spent` (`claude_call_ledger.py:740`) and `escalation_counts` (:1061) count every `purpose='escalation'` row of the rolling `escalation_window_seconds` (24 h), for all windows (412/429/439/451), all roles, all jobs. Only the profile that is loaded decides which cap is applied to that shared count.
- Two checks use it: ledger admission `reserve_escalation` (:554) and the harness pre-check `plan_judge` (`pcr2_measure.py:694-695`, `consumed_or_held_24h + planned` against both caps).
- Today the measurement stack inherits 30/30 from `claude-haiku-primary-arm.example.yaml:86-87` (decision 423); `route-a-measurement.example.yaml` does not set a budget. 20 + 20 = 40 > 30, hence "one arm per day" (overlay lines 14-16, harness profile header, `claude_settings.py:160`).
- The cap is not tied to the window by the schema; it is tied by the **overlay stack**: the measurement overlay is applied last and also sets `primary_vlm_arm.authorizing_decision: '451'`. The run-439 stack never loads it (`RUN_439_BLOCK` test, `test_pcr2_measure.py:569`).

### 1. Unknowns and failure modes

- **Key cap vs day cap.** The validator forces `max_calls_per_key_per_day >= max_calls_per_day`, so a 40 day share needs a 40 per-key value. That value is the user's own API-key limit (decisions 296a, 423: "raising one needs the user's instruction"). Decision 453 names "the day cap"; I read it as covering both values for window 451 (PM reading, to confirm: Q1).
- **Run 439 resumed on a later day.** Run 439 keeps its 30/30 profile. Its admission counts the shared rolling 24 h, so for 24 h after the 40 measurement calls it sees 40 > 30 and is refused (`ClaudeBudgetExhaustedError`; `plan_judge` reports `the_ledger_has_no_clean_window`). That is the correct fail-closed result, not a change of 439 accounting. The reverse also holds: any 439 call in the 24 h before the measurement day uses room, so both arms fit only if the ledger holds no other escalation call in that rolling 24 h (counted held, ambiguous and in-flight rows too; `no_response` and `cancelled` count nothing).
- **Repair or retries during the measurement.** The overlay says `repair_attempts: 1`; the harness plans 40 calls "no repair". A repair or SDK retry counts one call each (`usd_call.attempts` weight). If arm one used any, arm two is refused by `plan_judge` (before any call) rather than mid-run, because the pre-check reads the real ledger. To confirm that route A spends no repair attempt: Q3.
- **USD pacing (`even_daily`, 2026-10 credit 100 USD).** Not a call cap, but 40 calls in one day must fit today's allowance. I will compute this offline with `ClaudeCallLedger.usd_status` on a temp ledger in a test; not yet verified.
- **Item 2 gap is narrow.** In `qualified` mode both consumers (`create_editor_app` via `require_generation_evidence`, and `ImageGenerationClient.__init__`) already hash at construction, which is startup. The lazy path is a service in a non-qualified mode, or a tool (`flux2_operations.py:114`), whose first digest call comes later. The freeze removes that dependence on call order.
- **Item 2 must keep fail-closed:** a failed walk or read caches nothing and raises (existing test); an unconditional freeze would add a new startup failure for editor-only apps with a broken scope: Q2.
- **Item 3 test shape:** the walk reads with `Path.read_text` (`image_generation.py:757`), the hash stage with `Path.read_bytes` (:810), so a one-shot failing `read_bytes` isolates the hash stage.
- Hooks/CI that read these files: `doc_budgets.json` (docs I touch), the config-effect allowlist `tests/support/config_effect_allowlist.py` (to check whether the overlay key needs an entry), Ruff/mypy on the changed Python.

### 2. Questions (ranked, with proposed answers)

1. **Does decision 453 also raise `max_calls_per_key_per_day` to 40 for window 451?** It must be at least the day share. Proposed: yes, both 40, logged as "PM decision pending user review" and stated in the overlay comment. Alternative: ask the user. Impact: it is the user's key limit.
2. **Where is the freeze called, and on which condition?** Proposed: a public `freeze_source_scope()` in `image_generation.py` (calls `_source_scope()`), called first in `create_editor_app` only when `images_generations` or `flux_global_edit` is given (the two paths that consume the digest), and in `mount_generation_pipeline` before the service is built. Editor-only apps keep starting with no scope walk. Alternative: unconditional in `create_editor_app`.
3. **Is route A's judge call repair-free?** Proposed: I read `concept_select` / `pcr2_measure` code and pin it in a test (planned calls = booked calls). If a repair is possible, the second arm's room is 40 minus the repairs of the first, and the pre-check already refuses it.
4. **Rename vs real edit for `test_digest_describes_the_startup_code_not_a_later_edit`?** Proposed: rename to `test_frozen_digest_serves_without_rereading_any_source_file` (the test shows no re-read), plus the new hash-stage test. A true edit test would need a copied closure under `tmp_path` and a patched `__file__` (as `test_walk_failure_on_a_really_missing_module...` already does), which I judge not worth it. Say if you want it.
5. **Doc surface.** Proposed: update the overlay header, harness profile header, `claude_settings.py:155-160` comment, `configs/README.md` row and `scripts/r3_e2e/README.md`; I leave `STATUS.md`, `DECISIONS_INDEX.md`, `IMPLEMENTATION_PLAN.md` and CLAUDE.md to the PM (they do not name the day cap).

### 3. Plan

**Item 1: config only, no source logic change (smallest change).** In `route-a-measurement.example.yaml` add

```yaml
claude:
  escalation:
    budget:
      max_calls_per_key_per_day: 40   # decision 453, window 451 only
      max_calls_per_day: 40
```

(`max_calls_per_job: 3` and the rest come from the arm overlay; 40 >= 3 holds.) Update the comments that say "run one arm per day". The harness `call_budget: 40` stays the stop. `AUTHORIZED_ARM_WINDOWS` is untouched (ceiling 1000). Run-439 and every other overlay keep their values.

Tests (`test_pcr2_measure.py` unless noted):
- Override: the pc_r1 and pc_r2 measurement stacks load with budget 40/40, window 451 (extends the stack-load test at :610).
- Isolation: the run-439 stack still has 30/30 (existing `RUN_439_BLOCK` plus an explicit budget assertion); a scan of all tracked overlays: only `route-a-measurement` sets a budget above the base 30, and it declares window 451.
- Planning: `plan_judge` accepts a pc_r2 plan with 20 already held in the 24 h and refuses at 21; with a 439-style 30/30 profile the same 20 held refuses (the 40 is the overlay's, not a default).
- Refusal: a stack with `max_calls_per_day: 41` and `max_calls_per_key_per_day: 40` is refused at load; a missing field is refused (reuse of `test_claude_arm_config.py:413-426` pattern, on the stacked measurement profile).
- Ledger interaction (temp ledger, test clock): 20 pc_r1 + 20 pc_r2 rows admitted under the 40 profile, the 41st refused; then a 30/30 run-439 profile is refused while the 40 rows are in the 24 h, and admitted after 24 h; run-439 window counts (`arm_window_status("439")`) are unchanged by the 451 rows.
- USD: the 40 worst-case calls fit the `even_daily` allowance of the example credit (computed, not assumed).

**Item 2.** Add `freeze_source_scope()` (public, idempotent, same lock, same fail-closed behaviour) and the two call sites from Q2. `reset_source_scope_for_tests` stays. Tests: `create_editor_app` with a generation block freezes before the evidence check (scope walked exactly once, at app creation); editor-only creation does not walk; a missing scope file fails closed at creation and caches nothing.

**Item 3.** In `test_source_scope_freeze.py`: rename the misnamed test; add the hash-stage failure test (`Path.read_bytes` raises `OSError` once: `implementation_digest()` raises `OSError`, `_frozen_scope is None`, the retry equals `_original_digest(walk)`).

**Finish line (checkable):**
1. `route-a-measurement.example.yaml` carries 40/40 and the stacked pc_r1 and pc_r2 profiles load with it; the run-439 stack and `RUN_439_BLOCK` tests pass unchanged.
2. The new override, isolation, planning, refusal and ledger tests pass; the `plan_judge` test shows 20 + 20 admitted and 41 refused.
3. `freeze_source_scope` tests pass; the hash-stage test passes and fails on a scratch mutant that caches before hashing.
4. Focused pytest only (`test_pcr2_measure.py`, `test_source_scope_freeze.py`, `test_claude_arm_config.py`, `test_claude_escalation.py`, the editor-app test), through the slot limiter, `-n` at most 2; Ruff format/check and mypy once on the changed files; 3-10 mutants on changed lines (scratch copy).
5. Docs of Q5 updated once; scratch under `.tmp/R3_D453/` removed; nothing left running.

### Research evidence

| Question | Source | Read raw or summary | Finding | Class |
|---|---|---|---|---|
| Where do the day caps live and what do they count? | `claude_settings.py:438-458`, `claude_call_ledger.py:552-558,740-752,1061-1084` | raw | Profile values, validated; count is ledger-wide over the rolling 24 h | source-verified |
| Where does the harness check the caps? | `scripts/r3_e2e/pcr2_measure.py:642-720` | raw | `plan_judge` compares `consumed_or_held_24h + planned` with both caps | source-verified |
| Which profile files set them? | `configs/overlays/claude-haiku-primary-arm.example.yaml:84-88`, `route-a-measurement.example.yaml` (no budget) | raw | 30/30 inherited; no 451-specific value | source-verified |
| Which windows may spend? | `claude_settings.py:155-187` | raw | 451 ceiling 1000, all three roles | source-verified |
| Existing cap tests | `tests/unit/test_claude_arm_config.py:413-426`, `test_pcr2_measure.py:797-805,1230` | raw | Override, refusal and plan tests exist for the generic case | source-verified |
| Source-scope freeze and read calls | `image_generation.py:734-856`, `test_source_scope_freeze.py` | raw | Lazy first call; walk uses `read_text`, hash uses `read_bytes` | source-verified |
| Decisions 422/423/444/453 wording | `tasks/DECISIONS_INDEX.md` rows 77, 90 (recall search); 453 is not in the index yet | summary (condensed rows) | 453 text is the brief's quotation only | assumption (PM reading) |
| USD pacing fits 40 calls | `usd_budget.evaluate_usd` | not yet read | to be computed in a test | assumption |
| Route A makes no repair call | `concept_select` code | not yet read | to be read before code | assumption |

### Configuration impact

- **Changed operational values:** `claude.escalation.budget.max_calls_per_day` and `max_calls_per_key_per_day` for the window-451 measurement stack only (schema `ClaudeEscalationBudget`, example `route-a-measurement.example.yaml`). Item 2 adds no operational value.
- **Unchanged:** `AUTHORIZED_ARM_WINDOWS` (451 ceiling 1000), `max_window_calls`, `max_calls_per_job`, `max_api_errors`, `call_budget: 40`, USD credit and pacing, every other overlay and committed profile.
- **Literals in the changed path:** none new in source. `call_budget: 40` is a harness profile value (configurable); the 1000 ceiling is `safety-bound` (user grant).
- **Audit rows planned:** day share 40 (configurable; override test = stack load at 40/40, refusal test = 41 > key 40 and missing field refused); key ceiling 40 (same tests); isolation (run-439 stack 30/30); freeze (no config; `safety-bound` identity of the served code).

## PM answers (go)

Q1 yes, both caps 40 in `route-a-measurement.example.yaml` only: **user decision 453**, not a pending PM reading; stop and report if 40 calls do not fit `even_daily` USD or another cap (it fits, below). Q2 freeze only with generation or global-edit settings. Q3 pin route A's repair behaviour in a test, change no call behaviour. Q4 rename. Q5 docs as proposed.

## Steps

1. Overlay: `budget.max_calls_per_key_per_day/max_calls_per_day: 40` plus the decision-453 header (shared 24 h, run 439 refused until the calls age out, no repair/retry); harness-profile and `claude_settings.py` comments updated (comments only).
2. Item 2: `freeze_source_scope()` in `image_generation.py`; called first in `create_editor_app` when `images_generations` or `flux_global_edit` is given, and in `mount_generation_pipeline` when the pipeline is enabled (a failed scope is `CorrectionProductionError("generation_scope_unreadable")`). Route A's stage builds its client per call, so this removes a real lazy first call.
3. Item 3: rename to `test_frozen_digest_serves_without_rereading_any_source_file`, new hash-stage test (one `read_bytes` `OSError`, `_frozen_scope is None`, clean retry equals the reference digest), freeze tests for the function, the editor app and the mount.
4. Cap tests: `tests/unit/test_measurement_day_caps.py` (configuration only, so it also runs in a scratch copy without `evaluation-data`), the two-arms-in-one-day end-to-end test with the tracked configs in `test_pcr2_measure.py` (replaces the one-arm-per-day test), `plan_judge` 40-cap test, no-repair pins. `test_claude_arm_config.py` now expects `budget` (the two day caps only) in the measurement fragment.
5. Docs: overlay/harness headers, `configs/README.md`, `scripts/r3_e2e/README.md`, `docs/generation-pipeline.md`, `docs/note/R3-route-a.md`. `implementation-notes.md:3783` (history) and the PM files are left alone.

## Completion report

- **Work completed:** items 1-3 as above. No call behaviour, `AUTHORIZED_ARM_WINDOWS` or USD value changed.
- **Result and evidence:**
  - Route A makes no repair call: `ConceptSelectionStage` refuses `repair_attempts != 0` (`generation_concept_selection.py:337`), the measurement stacks carry 0 and `sdk_max_retries: 0`, so a call weighs 1. The arm's `repair_attempts: 1` belongs to the merged VLM call only. Pinned in `test_route_a_has_no_repair_call...`, and an invalid first reply still books exactly one call (`calls_dispatched == window used == 20`).
  - Both tracked arms run in one day: `used == 40`, `consumed_or_held_24h == 40`, a third plan refused (`no_clean_window`), window 439 untouched (`arm_window_status("439") is None`), and 40 + 1 exceeds run 439's 30.
  - USD: the 40 calls at the largest stored worst-case bound of that run (`input_tokens_upper`, `max_output_tokens`, US multiplier) pass `evaluate_usd` (even_daily, 2026-10 credit 100, noon 2026-10-22, no prior spend) with no refusal. No USD or other cap is near its limit, so no new user question.
  - Focused tests (slot limiter, `-n 2`): 601 passed (pcr2, scope freeze, entry scope, flux2 a2, arm config, escalation, route-a config) before the test move; after moving the cap tests to their own file, the two changed files: 208 passed. `ruff format --check`: "9 files already formatted" (then 2 files unchanged); `ruff check`: All checks passed; `mypy` (project scope `src/image_correction`): "Success: no issues found in 403 source files".
  - Mutants (scratch copy, 9, all killed by the focused tests): day share 41, caps back to 30 (both and key only), `freeze_source_scope` no-op, editor freeze condition `and`, mount freezes a disabled pipeline, mount lets `OSError` escape, scope cached before the hash, mount drops the freeze. 0 survivors.
- **Important changes and reasons:** config-only for the cap (the cap is a profile value counted over the shared ledger window, so only the overlay that opens window 451 carries 40); the freeze fixes the lazy first digest call in non-qualified modes and in the per-call generation client.
- **Problems, risks and remaining work:**
  - The measurement needs a 24 h window with no other escalation call; any call inside it takes room from the 40, and after the 40 calls run 439 (30/30) is refused until they are 24 h old. `plan_judge` refuses before any call.
  - Both caps stay user-owned values: 40 per API key is decision 453's reading (user answer to the day-cap question). Not run: any live, paid, GPU or network step; the full suite and CI (Ubuntu CI of the push is canonical). `tasks/STATUS.md`, `DECISIONS_INDEX.md` (453 is not indexed yet) and `IMPLEMENTATION_PLAN.md` are PM-owned and untouched.
  - The cap tests that need `evaluation-data` (`test_pcr2_measure.py`) are not mutant-covered by design; the config tests in `test_measurement_day_caps.py` are.

### Research evidence (answers filled)

| Question | Source | Finding | Class |
|---|---|---|---|
| Route A repair call? | `generation_concept_selection.py:337-339`, `route_a_provider`, overlay `repair_attempts: 0` for the stage | none; the stage refuses a repair; arm `repair_attempts: 1` is the merged call's | source-verified |
| Does 40 fit USD pacing? | `claude_usd_budget.evaluate_usd` (read raw), `claude_call_ledger.py:851-889`, test run | fits at the stored worst case | source-verified + test |
| Path/`ClaudeSettings` messages | `claude_settings.py:450-458` | `per-day share`, `per-job cap` refusals; missing field: "must declare every setting explicitly" | source-verified |

### Configuration audit

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Non-default override test and refusal test | Retained-literal class |
|---|---|---|---|---|---|
| Per-day share 40 (window 451) | `claude.escalation.budget.max_calls_per_day` | `StrictInt ge=1`, share <= key ceiling, job cap <= share (`claude_settings.py:444-458`) | `configs/overlays/route-a-measurement.example.yaml` | override: 12/20 and 55/60 load, stacks at 40/40 (`test_measurement_day_caps.py`); refusal: 41>40, below job cap, 0, text, missing | Configurable |
| Per-key ceiling 40 (window 451) | `claude.escalation.budget.max_calls_per_key_per_day` | `StrictInt ge=1` | same overlay | same tests (0 and missing refused) | Configurable |
| Run 439 / other profiles keep 30/30 (or their own) | same keys, other overlays | scan: only `route-a-measurement` exceeds 30 | `claude-haiku-primary-arm.example.yaml` (30/30) | `test_the_day_caps_are_40...`, `test_only_the_measurement_overlay_raises...` | Configurable |
| Window 451 ceiling 1000 | `AUTHORIZED_ARM_WINDOWS` | user grant, profile may only lower | overlay `max_window_calls: 1000` | unchanged; asserted in the stack test | Safety-bound |
| Harness stop 40 | `call_budget` in `r3-pcr2-measure.example.yaml` | harness loader | same file | existing `plan_judge` tests, `test_the_measurement_day_caps_bound_the_plan_at_forty` | Configurable |
| Source-scope freeze | no configuration (identity of the served code) | fail closed, nothing cached | n/a | freeze, editor-app and mount tests, hash-stage test | Safety-bound |

## Handoff

- **Current status:** implemented and checked as above; uncommitted in the worktree (the PM commits). Scratch under `.tmp/R3_D453/` removed; nothing running.
- **What was already done:** items 1-3, tests, docs, Ruff, mypy, 9 mutants.
- **What the next agent must do:** review the delta, record decision 453 in `DECISIONS_INDEX.md`/`STATUS.md`, run the Ubuntu CI on the push; before the paid measurement, confirm no escalation call in the previous 24 h (`plan` shows `consumed_or_held_24h`) and get the user's per-run go.
- **What must not be repeated:** the cap, `_day_spent`/`escalation_counts`, route-A repair and USD-pacing reading; the mutant set.

## P3 round (review residuals; trivial, no Step 0 stop; R-261)

1. **Probe promoted:** `test_the_ledger_admits_forty_measurement_calls_refuses_the_41st_and_gates_run_439` (`test_pcr2_measure.py`): real ledger under the test's `.tmp` root, 40 settled window-451 calls admitted, the 41st a plain `ClaudeBudgetExhaustedError`; the 30/30 run-439 stack is refused at +24 h-1 s and admitted at +24 h+1 s (rows stamped at one clock value). Unsettled calls would hit `max_api_errors` (20) first, so each is dispatched and settled as a real call.
2. **Per-key wording: wording fixed, ledger unchanged.** `reserve_escalation` enforces only `max_calls_per_day` (`claude_call_ledger.py:554`); `plan_judge` checks both. Validation keeps the day share <= the per-key value (`claude_settings.py:453`), so one host's ledger cannot exceed the per-key value, and other hosts' calls on the key are not visible to it (already stated at `claude_settings.py:441-444`: an operator rule). Enforcing the key in the ledger would add nothing for one ledger. Four overlays and `docs/note/R3-haiku-primary-arm.md` now say "for this host, within a per-key ceiling"; `plan_judge` has a comment.
3. **Typing:** the `0` argument was the default of `unpriced_history_rows`; dropped with its ignore. The zone is now the resolved `tzinfo`, not `noon.tzinfo` (Optional).
4. **Scope freeze:** `run_generation` calls `freeze_source_scope()` after the enabled check and maps `ValueError`/`OSError`/`SyntaxError` to `GenerationRunError("generation_run_setup")` (nothing started, no output). Three tests in `test_generation_run.py`: freeze before compose, the three failure types, a disabled pipeline never freezes.
5. **Merge-queue item: already done by D453, skipped.** Freeze at the editor entry `editor_service.py:1940` and the generation mount `generation_entry.py:111` (error `generation_scope_unreadable`); a hash-stage failure leaves no cache: `test_source_scope_freeze.py:99`; entry tests in `test_generation_entry_scope.py`.

Checks: focused pytest (slot limiter, `-n 2`) 322 passed; `ruff format --check`: "4 files already formatted"; `ruff check`: "All checks passed!"; `mypy src/image_correction`: "Success: no issues found in 403 source files" (tests are outside the mypy scope, as before). Mutants (scratch copy, 6, all killed): no freeze call, SyntaxError unmapped, other setup code, ledger `>=` off by one, overlay 41/41, 24 h window shortened. Configuration audit: no new operational value (comments, a typed test argument, and a freeze with no setting; the freeze is `safety-bound`). Not run: full suite, CI, live or paid steps. Scratch `.tmp/R3_P3/` removed.
