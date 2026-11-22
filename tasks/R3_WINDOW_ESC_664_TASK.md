# R3 named window hosts escalation roles (decision 664)

Brief: `.tmp/pm-state/briefs/w664.full.md` (PM copy). Branch `r3-window-esc-664` from `aefa3ba3`.
Pre-mortem (Gemini 3.8 Flash, 16 items + invariant): `.tmp/pm-state/archive/w664-premortem-1-gemini.md` (PM copy pasted below by the worker in Step 0 as the tracked-test catalogue).

## Step 0

R-ID: R-261. Status: PLANNING, awaiting PM approval. Scope at Step 0: this task file only.

### Unknowns and failure modes

- Decision 664 records demo ceilings of 6 for `merged_vlm`, 4 for `sam_concept`, and 3 for `reader` ([decision index](DECISIONS_INDEX.md#decision-index), line 190). It does not record a demo total, a path, or a revised job authorization mechanism. The four 649 overlays inspected declare the 5,000 total and use the same profile path. The brief reports one existing reader reservation and a demo refusal. Direct ledger counts and the cited demo report are unmeasured here. The plan uses synthetic SQLite fixtures to verify compatibility and refusal.
- `sam_concept` is arm-only today. The settings gate, controller, reference-verifier transport, count profile validator and ledger row validator all enforce that contract. Removing only the blanket settings refusal would support neither the demo route nor its evidence requirements. The merged fallback already carries the distinct `merged_vlm` label.
- Purpose-filtered counters let escalation skip today's evaluation ceilings. Dropping that filter everywhere would change unnamed-ledger behavior. Settlement, crash exemptions, retry weights and preflight can give different answers if they use separate state rules. A reused name on another path or an uncoordinated hash transition can split the budget.
- The current settings allow some null caps by design, even within a legacy reader-only window. Expanding a window needs a separately validated configuration contract. The pytest class selectors and stale pins must be resolved against actual test/configuration files after approval. Tool inspection found no `rg` executable in PATH. PowerShell file search supplied the source evidence.

### Ranked PM questions and proposed answers

1. **P1 — Which ledger carries the demo grant?** Approve a distinct named demo window with total 13 attempts (the sum of the approved 6/4/3), a single profile-selected path and matching profile declarations for all demo participants. Keep the existing 649 store-transfer identity, 5,000-call budget hash and its reported reader history. If the demo must reuse the existing database, approve **664 named-window v2 budget-binding migration** separately with an explicit old-to-new hash/limit authorization, preserved rows and identity, an offline writer cutover, and shared-profile updates. Treat an unrecognized hash or any implicit reset as a refusal.
2. **P1 — What authorizes SAM concept in the demo?** Keep the current text-only, non-attesting transport and the existing pre-registered edit-job/digest binding. Approve a distinct named-window SAM grant for the same `sam_concept` wire role, using the existing manifest loader and checking the manifest against the new grant/window identity and limits. Keep the decision-412 branch and its trigger, manifest and arm-row requirements for legacy primary-arm SAM. Confirm the manifest owner and digest before using a composed demo profile. A manifest-free named SAM route would remove an existing dispatch condition.
3. **P1 — Which states release lifetime window capacity?** Preserve current decision-246 job-only crash exemptions. Count a crashed, unresolved dispatch in the window, day, error and USD accounting as today’s applicable states require. Release capacity on proven `no_response` or pre-dispatch cancellation using existing state semantics; retain the reader-specific API-error spend rule. Add a tracked test for the conservative crash rule instead of treating an exemption as proof of non-dispatch.
4. **P2 — What is the policy for a reader with role room after other roles spend the total?** Keep the decision-658 shared total as a hard ceiling. Preflight passes when both weighted counters admit the reader and reports `store_transfer_window_spent` when either is exhausted. The proposed 13/6/4/3 demo profile leaves three reader attempts after the other two roles spend their full ceilings. Confirm the existing finite escalation job/day/error/USD figures from the approved profile before composing the demo. No new spending authority is assumed.

### Design and checkable plan

1. **Settings and roles.** Propose `claude.ledger.named_escalation_role_limits` as a strict, closed block keyed by the existing disjoint `merged_vlm` and `sam_concept` labels. Presence selects the expanded named-window contract. Require both keys in that block, strict finite integers, zero only for a role the profile cannot invoke, and at least a positive complete weighted operation for each enabled role. Disabled participants may declare the same positive limits to share the hash. An omitted block preserves legacy loading and cannot authorize escalation. Require finite shared total and applicable finite existing escalation job/day/USD limits for expanded escalation profiles. Reuse the existing key-day, error, USD reservation and rolling-window validation. Reject foreign roles, null, blank YAML, bool, floats, overflow, misconfigured role switches or undersized caps. Keep reader/verification/planner/audit evaluation fields in `role_limits`; keep the reader/provider equivalence in `RuntimeSettings`. Confirm full planner work with `(1 + configured repairs) * attempts_per_call`. Count each SAM reservation by its actual attempt weight and validate its declared per-job requirement, including applicable repairs. Recheck on each reservation if parallel work consumes headroom between planner calls.
2. **Authorization and callers.** Preserve the purpose `escalation` in storage and use `(purpose, role)` for selection and accounting. Connect the SAM named grant through `RuntimeSettings._validate_sam_concept_provider`, `cloud_concept_client_factory`, the shared Claude transport/controller and the existing client reservation seam. Bind the named grant to the job/digest/window before dispatch. A direct ledger call cannot admit an escalation role unless its ceiling is configured and the role is one of decision 664's two wire roles. Exercise both real caller paths with labelled doubles and ensure adjacent legacy routes cannot acquire this grant.
3. **Admission invariant.** Every named-window dispatch requires one atomic SQLite `BEGIN IMMEDIATE` admission. It verifies window identity and role authorization, then `role_spent + attempts <= role_limit`, `total_spent + attempts <= max_successful_calls`, the applicable error stop, and every escalation cap for escalation calls (job, optional stricter per-job role cap when supplied, day/key allocation, errors and USD credit/pacing). A missing required limit, unknown role or scope, insufficient capacity, or binding mismatch refuses the reservation and dispatch. Keep ledger transaction rollback on failure and use the stored attempt weight on replay and settlement.
4. **Shared query and transitions.** Replace the expanded-window evaluation-only snapshot with one parameterized attempt-weighted query over both purposes under the admission lock. Reuse the same state classification and capacity calculation in read-only preflight. For legacy windows use the existing evaluation query and legacy null-total semantics. Reuse existing escalation cap/receipt logic. The combined total includes held and ambiguous attempts. Audit `dispatch` and `settle` for token ownership and purpose-specific states and keep crash exemptions scoped to the job cap. Refuse cross-purpose counter credit after failed day or USD checks. Explicitly keep the batch-capacity route for count qualification from reporting eligibility in a window where count dispatch is disallowed.
5. **Identity and v2 compatibility.** Keep the current schema revision and legacy hash bytes for profiles without the new block. Bind the expanded-mode marker and both ceilings into the full budget hash. Bind participating profiles to one normalized project-local path and window name. Verify both bindings at writable open/admission and read-only preflight. The existing path pin rejects a relocated copy, but does not prevent a fresh file under another path with the same stem (ledger lines 337–356). Inspect reuse of the existing window-witness pattern for a project-local name-to-path/instance check, including first-open concurrency and no creation on preflight. If that adds a profile path or a new artifact, add its impact/audit row before editing. Plan a synthetic pre-664 v2 fixture with one reader reservation and an exact legacy SHA witness, a separate expanded v2 fixture with reader and both escalation rows, and refusal on changed expanded ceilings or path. An implicit in-place migration is outside this proposal.
6. **Verification and review.** Run one foreground pytest command through the existing root `test_slot.py` using the project venv, worktree `PYTHONPATH` and pytest `pythonpath`, `-n 2 -p no:cacheprovider --hypothesis-profile=ci` and absolute `.tmp/w664/bt`. Include every touched ledger/settings test file and the requested class test sets `config_profiles`, `test_config_key_effect`, `test_evidence_hash_scopes`, `test_json_depth`, `digest_pins`, `changed_module_importers`. Resolve each selector to actual files or collection units before the run and document any missing selector. Report a model-based reserve/dispatch/settle property test across all three roles with an independent weighted-state oracle and checks on rejected writes. Run 8 proposed focused scratch mutants (omit role, total, or purpose check, drop attempts weight, release crash debt, skip job/day or USD gate, or accept a changed hash); record killed/survived and the exact evidence. Run Ruff, `ruff format --check` with exact output, flake8 and mypy on `src/image_correction` as directed. Rebind or list literal-table inventory and pin witnesses. Self-review once, give audit rows/tests, remove task scratch except the cited report if needed, and leave changes uncommitted for PM review.

### Files, callers and class sweep

| Proposed owner path | Existing entry points and checks |
|---|---|
| `src/image_correction/claude_settings.py` | `ClaudeRoleLimits` 347–360; `ClaudeLedgerSettings` 363–406 (required fields, limits and path/name); `ClaudeEscalationSettings.allows` 757–772 (arm role gate), `escalation_label_admitted` 269–282 (closed triggers), parent role/repair/window checks 1009–1083. Keep finite off-role declarations usable by sharing profiles. |
| `src/image_correction/claude_call_ledger.py` | Open/pin/migrate/check 246–434, transaction 448–478, evaluation reserve 481–530, escalation reserve 532–657, purpose-specific job/day 765–789, USD 852–950, count batch precheck 962–1007, dispatch/settle 1009–1103, exemptions/resume 1146–1197, async wrappers 1261–1326, hash/admission/preflight and read helpers 1346–1494. Client reserve calls at `claude_client.py:852,864`; dispatch/settle at 875/1039. Preflight callers at `generation_pipeline_runtime.py:1885`, `gpu_preflight.py:619`, `requirement_runtime.py:393,944`. |
| `src/image_correction/config.py` and `call_limits.py` | Read `config.py:12525–12528` (audit sizing), 12599–12603 and 12625–12631 (reader equivalence, weighted sizing), 13213–13231 (SAM config), 14807–14814 (legacy evidence-hash shape). Plan the SAM gate and only necessary hash/blank-value changes. `call_limits.py:60` defines YAML null-mapping inventory. |
| `src/image_correction/claude_escalation.py`, `claude_reference_verifier.py`, `concept_provider_clients.py` | SAM factory at `concept_provider_clients.py:331–391`, current arm-only checks/membership/dispatch and manifest load at `claude_reference_verifier.py:124–170,256,344`, label and ticket creation at `claude_escalation.py:197–212`. Review `claude_client.py` and `count_qualification.py:1851–1853` for trigger and evidence changes if needed. Keep existing primary-arm paths and other verifier authorization intact. |
| Gemini sibling audit only | `gemini_vlm_settings.py:283–327,379–444` has a window key/ledger and an exact stage-to-limit mapping with explicit nullable limits. `gemini_vlm_ledger.py:346,385–570` checks the job manifest, obtains the stage limit and uses a single transaction for stage/window/day/job/error/USD admission. Decision 664 changes Claude's purpose split. Gemini uses its own window semantics. Add a paired negative check only if the shared null-limit validator changes. |
| Profile and evidence files | Add a dedicated labelled demo overlay under `configs/overlays/` and test the reader/index and edit profiles sharing it. Existing 649 participants are `demo-8gb-store-reader.yaml:35`, `vast-edit.yaml:45`, `vast-generation.yaml:77`, and `vast-knowledge-service.yaml:68`. Amend their shared declarations only if PM chooses migration. Check config-key coverage, pins and `tests/support/literal_table_inventory.json` for every changed source file. Resolve the affected key-effect inventory files from `tests/unit/test_config_key_effect.py`. |
| Test owners | Extend `tests/unit/test_claude_ledger_window_roles.py` (replaces the blanket-refusal case at 210; extend property test at 380); use `test_claude_call_ledger.py` / `test_claude_retry_reservation.py` / `test_claude_usd_budget.py` for reused state and accounting fixtures; `test_cloud_reader_config.py` and `test_demo_overlay_655.py` for profile and preflight; `test_claude_merged_escalation.py` and the SAM concept transport/count tests for real caller composition. |
| PM documentation at acceptance | `docs/note/N070-claude-provider-implementation.md`, `docs/note/R3-haiku-primary-arm.md`, `docs/note/README.md`, `docs/verification.md`, and the relevant profile/operations docs. Update `AGENTS.md` and `CLAUDE.md` together only if the rule text needs this change. PM owns decision, status and implementation-plan files. |

### Research required before code

Verify transaction and rollback behavior through the project SQLite driver, v2 row compatibility and hash behavior, Pydantic strict/missing/serialization semantics at the installed version, and existing SAM job-binding inputs. Before any provider client change, verify the current attempt/retry interface against the pinned SDK research and installed source if needed. Verify the Hypothesis `ci` profile and strategies before the tracked property check. No network required.

### Research evidence

| Question | Source and version | Read | Finding | Class |
|---|---|---|---|---|
| Which behavior is authorized? | `tasks/DECISIONS_INDEX.md:175,184,190`, 2026-11-22 | Raw | 649's reader window and 658's shared evaluation roles precede 664's two escalation grants. Recorded demo ceilings are 6, 4 and 3. | documented |
| Which operation serializes writes and validates ledger format? | `claude_call_ledger.py:246–434,448–478,1346–1432`, v2 source | Raw | Constructor binds budget and path; writers use `BEGIN IMMEDIATE`. Legacy v2 accepts role vocabulary by purpose and insists on arm rows for arm roles. Read-only preflight checks metadata and evaluation counters. Installed SQLite-version and transaction experiment pending. | source-verified |
| How do hard limits, repair and retries bind? | `claude_settings.py:347–406,554–566,945,1009–1083`, `call_limits.py:60,97–105`, `requirements.txt:20` (Pydantic 2.13.5), `docs/note/N069-claude-api-provider.md` / N070 (Anthropic 1.12.1) | Raw source and existing primary-source notes | Evaluation limits are purpose-scoped; editable caps are profile fields; the reservations store retry weights. Strict-type/dump behavior will be checked against the installed Pydantic version and tested. | source-verified |
| What authorizes the SAM concept route? | `config.py:13213–13231`, `claude_settings.py:757–772`, `claude_reference_verifier.py:124–170,256,344`, decision-412 manifest path | Raw | SAM uses a pre-registered edit-job context and arm grant. Named-window adaptation needs equivalent job binding and route evidence. | source-verified |
| How is the property run bounded? | `requirements-dev.txt:12–13` (Hypothesis 6.168.3), `test_claude_ledger_window_roles.py:380`, `tools/agent-workflow/test_slot.py` | Raw pinned requirement and test declaration | Extend generated role/state sequences and check against an independent model; installed version and limiter run pending. | source-verified |

### Configuration impact

| Setting or surface | Schema and profiles | Proposed impact and verification |
|---|---|---|
| Named planner and SAM ceilings | `ClaudeLedgerSettings.named_escalation_role_limits` (proposed), strict submodel for `merged_vlm` and `sam_concept`; dedicated demo overlay with 6 and 4 | Per-key override test changes the real reservation boundary. Missing, blank/null, zero while enabled, bad type, foreign role, and insufficient weighted headroom refuse. Legacy profiles omit the expanded-mode block. |
| Window total, reader ceiling and evaluation error stop | `ClaudeLedgerSettings.max_successful_calls/max_api_errors`, `ClaudeRoleLimits.reader` and existing evaluation ceilings; dedicated demo overlay proposes total 13, reader 3 | Combined weighted total and existing reader-error behavior. Test alternate total, reader ceiling and error figures, a preflight refusal under each limit, and legacy v2 hash/role behavior. |
| Window path, name, job proof and SQLite policy | `ClaudeLedgerSettings.reader_window/path/sqlite_driver/sqlite_minimum_version/sqlite_accepted_risk/busy_timeout_ms`; existing manifest loader and an approved expanded grant if required | Path, window, role and authorized job/digest must bind. Shared open agrees across reader-only and mixed profiles. Relocated, alternate-path, opened-with-another-budget and unregistered-job tests refuse. Driver, busy timeout and storage containment continue through `SqliteDriver` and `ProjectPaths`. |
| Escalation roles, attempts, triggers and costs | `ClaudeEscalationSettings`, `ClaudeEscalationBudget`, `ClaudeSettings.sdk_max_retries`, `ClaudeLedgerSettings.escalation_window_seconds`, `CountVerificationSettings.sam`; current Claude overlays composed with approved demo settings | Existing job/day/per-key/error/USD, repair, SDK retry, and SAM per-job controls are exercised under the shared window. Existing finite values for the demo cap profile are unmeasured here. Profile overrides and explicit refusal test each affected control. |
| Route transport and evidence | `RuntimeSettings` verifier/cloud/count rules, `ClaudeRoleInference`, existing Claude model authorization, text-only SAM contract | Carry the same authorized Haiku model, provider identity, terms of cloud routing, timeouts, prompt, inference bounds, request digest and job context. No new device/dtype, topology, RAM/VRAM, worker/batch, geometry/inference, service timeout, cache/temp/output or process-lifecycle choices are needed for atomic ledger accounting. SQLite lock contention and open/close lifecycle get CPU coverage. |

### Attempt-1 tracked test map

The names below are planned tracked tests, linked to the raw catalogue that follows. Each is pending.

| # | Test or disposition |
|---|---|
| 1 | `test_escalation_in_named_window_enforces_both_window_role_limit_and_escalation_caps`: independently saturate role, total, job, day and error; assert purpose and zero writes on refusal. |
| 2 | `test_named_window_escalation_role_limit_reserves_repair_headroom`: reject profile below a complete planner operation and exercise the real repair path at the exact ceiling with a labelled double. Verify that a concurrent consumer can cause a later repair refusal without a provider call. |
| 3 | `test_named_window_role_limits_weight_sdk_max_retries`: weight admitted SDK attempts in the role, total and applicable job/day counts, including weighted reader preflight. |
| 4 | `test_no_response_settlement_reconciles_window_role_and_escalation_caps`: release on proven no-response; compare reader API error, escalation API error and ambiguity under their existing states and error budgets. |
| 5 | `test_shared_named_window_budget_hash_compatibility_across_profiles`: reader-only and mixed profiles with the same declared ceilings share one DB; mismatched planner/SAM ceiling or total fails without touching state. |
| 6 | `test_named_window_requires_identical_pinned_ledger_path`: verify normalized same path and reject a relocated copy or a fresh alternate path for the same expanded name; check preflight is read-only. |
| 7 | `test_escalation_role_names_distinct_from_evaluation_roles_in_named_window`: verify both purpose-qualified allowed roles, reject evaluation `planner` through the named escalation path and reject attempts to use other arm grants. |
| 8 | `test_concurrent_escalation_reservations_cannot_exceed_window_role_limit`: independent connections contend for the last role slot; repeat across roles for the last total slot. |
| 9 | `test_interrupted_escalation_call_exemption_preserves_window_hold`: the suggested automatic clearing in the pre-mortem is incompatible with decision-246 job-only exemptions and unresolved provider dispatch. Assert idempotent exemption, job-cap release and retention of applicable lifetime/day/error/USD holds across reopen. |
| 10 | `test_named_window_refuses_null_ceiling_for_all_admitted_roles`: null/blank for each new role, reader, required total and applicable expanded escalation limits. Preserve legacy unexpanded null-total cases. |
| 11 | `test_profile_refuses_zero_ceiling_for_enabled_escalation_role`: each enabled role refuses zero; disabled counterpart permits zero. |
| 12 | `test_disabled_escalation_role_allows_finite_ceiling_for_window_sharing`: separate active-role switches from the shared positive ceilings; disabled caller makes no reservation. |
| 13 | `test_named_window_refuses_escalation_enabled_without_exhaustive_role_limits`: omit block and single key in turn, add a foreign key, and test invalid strict numeric forms. |
| 14 | `test_legacy_v2_window_preserves_reader_reservations_and_budget_hash` and `test_expanded_v2_window_reopens_with_reader_and_escalation_rows`: older v2 history opens unchanged, expanded v2 rows are valid by purpose and grant, old-to-new hash changes do not reset state. |
| 15 | `test_escalation_usd_exhaustion_rolls_back_window_role_reservation`: compare state before/after USD refusal and a day refusal, including reservation metadata and the next valid slot. |
| 16 | `test_reader_preflight_survives_escalation_calls_within_reader_ceiling`: under the proposed demo totals readers retain three attempt slots after planner and SAM reach 6/4. Independently test a lower total that legitimately exhausts preflight before the reader ceiling. |

Additional tracked tests: named SAM manifest job/mode/digest mismatches, text-only dispatch and edit-route composition with labelled doubles; legacy primary-arm and unnamed escalation replays; `test_property_named_window_reserve_and_settle_respects_all_caps` under `ci`.

### Pre-mortem catalogue (verbatim)

# Pre-Mortem Review: Decision 664 (Multi-Role Named Ledger Window)

This pre-mortem catalogues failure modes for Decision 664 (amending Decision 658), enabling a named Claude ledger window to host escalation roles (`merged_vlm` planner, `sam_concept`) alongside the store transfer `reader`, each under finite role ceilings while retaining escalation caps.

---

### 1. Budget Accounting

1. **Disjoint Purpose Counters and Cap Bypass**
   - **Citation:** `notes/claude_call_ledger.py:85-89, 598-624, 1363-1393`
   - **Concrete Wrong Result:** `_evaluation_admits` filters strictly on `r.purpose = 'evaluation'`, while `reserve_escalation` records `purpose = 'escalation'`. Escalation calls in a named window bypass `_evaluation_admits`, allowing infinite escalation calls past the window's finite role ceiling; or conversely, recording them as evaluation bypasses per-job and per-day escalation caps.
   - **Tracked Test:** `test_escalation_in_named_window_enforces_both_window_role_limit_and_escalation_caps`

2. **Unbudgeted Repair Attempts Exhausting Finite Ceilings**
   - **Citation:** `notes/claude_settings.py:1017-1030` and `notes/claude_call_ledger.py:613-622`
   - **Concrete Wrong Result:** Escalation allows repair attempts (`(1 + repairs) * attempts_per_call`), but `role_limits` ceilings are simple integers. Reserving a repair dispatch when the role ceiling has only 1 slot remaining aborts the pipeline mid-edit, or an unbudgeted repair executes past the role ceiling.
   - **Tracked Test:** `test_named_window_escalation_role_limit_reserves_repair_headroom`

3. **SDK Retries and Weighted Attempt Accounting Mismatch**
   - **Citation:** `notes/config_excerpt.txt:57-62` and `notes/claude_call_ledger.py:81, 1378-1393`
   - **Concrete Wrong Result:** `_WEIGHT` weights reservations by `s.attempts` (`1 + sdk_max_retries`). If profile validation checks unweighted calls against `role_limits`, a call with retries consumes multiple slots and causes unexpected mid-run exhaustion; conversely, ignoring attempt weights allows HTTP retries to breach the ceiling.
   - **Tracked Test:** `test_named_window_role_limits_weight_sdk_max_retries`

4. **`no_response` State Inconsistency**
   - **Citation:** `notes/claude_call_ledger.py:69-74, 551-552, 1078-1087, 1368-1375`
   - **Concrete Wrong Result:** Line 551 specifies `no_response` rows count toward none of the call caps. In `_evaluation_admits`, `no_response` is outside `_SPEND_STATES`. An escalation call settling as `no_response` either leaks infinite attempts under the window ceiling or permanently holds a window slot if conflated with reader `api_error`.
   - **Tracked Test:** `test_no_response_settlement_reconciles_window_role_and_escalation_caps`

---

### 2. Identity and Binding

5. **Ledger Budget Hash Invalidation Across Sharing Profiles**
   - **Citation:** `notes/claude_settings.py:347-361, 1061-1065` and `notes/claude_call_ledger.py:298-302, 1346-1360`
   - **Concrete Wrong Result:** `_evaluation_budget_hash` binds `role_limits`. If escalation roles are added to `ClaudeRoleLimits`, two profiles sharing `reader_window = "store-transfer-649"` (e.g., demo edit vs index build) with differing ceilings compute different hashes, raising `ClaudeLedgerError` on ledger open.
   - **Tracked Test:** `test_shared_named_window_budget_hash_compatibility_across_profiles`

6. **Window ID and Pinned Path Divergence**
   - **Citation:** `notes/claude_settings.py:399-404` and `notes/claude_call_ledger.py:347-356`
   - **Concrete Wrong Result:** An escalation profile defines `reader_window` matching its file stem but points to an unpinned ledger path, creating an isolated database that bypasses the shared reader limits.
   - **Tracked Test:** `test_named_window_requires_identical_pinned_ledger_path`

7. **Role Namespace Collision**
   - **Citation:** `notes/claude_settings.py:49-50, 85-117` and `notes/claude_call_ledger.py:408-418`
   - **Concrete Wrong Result:** Using generic role name `planner` for the escalation merged planner collides with evaluation `planner` in `_check_rows`, causing escalation planner calls to consume evaluation budgets or fail row validation.
   - **Tracked Test:** `test_escalation_role_names_distinct_from_evaluation_roles_in_named_window`

---

### 3. Concurrency and Lifecycle

8. **Dual-Budget Reservation Race Condition**
   - **Citation:** `notes/claude_call_ledger.py:465, 502-530, 583-657`
   - **Concrete Wrong Result:** If checking window role ceilings and checking escalation caps are separated into non-atomic transactions, concurrent workers race to grab the last remaining role slot, jointly exceeding the window ceiling.
   - **Tracked Test:** `test_concurrent_escalation_reservations_cannot_exceed_window_role_limit`

9. **In-Flight Reservation Leak on Crash**
   - **Citation:** `notes/claude_call_ledger.py:69-70, 1146-1171, 1368-1383`
   - **Concrete Wrong Result:** A worker crashes between reserve and settle. `exempt_interrupted_escalation_calls` exempts the call from `job_spent`, but `_evaluation_admits` does not inspect the exemption table, permanently locking the crashed slot in `_SPEND_STATES` and blocking resumed runs.
   - **Tracked Test:** `test_interrupted_escalation_call_exemption_clears_window_role_hold`

---

### 4. Configuration

10. **Null Ceiling Permitted in Named Window**
    - **Citation:** `notes/claude_settings.py:1079-1083`
    - **Concrete Wrong Result:** If validation loops only over `CLAUDE_ROLES`, an escalation role ceiling set to `None` (unlimited) escapes rejection, allowing unbounded cloud spend under a named window.
    - **Tracked Test:** `test_named_window_refuses_null_ceiling_for_all_admitted_roles`

11. **Enabled Role with Zero Ceiling Bypass**
    - **Citation:** `notes/claude_settings.py:1074-1078`
    - **Concrete Wrong Result:** An enabled escalation role with ceiling 0 bypasses validation and crashes at runtime upon the first reservation attempt with `ClaudeBudgetExhaustedError`.
    - **Tracked Test:** `test_profile_refuses_zero_ceiling_for_enabled_escalation_role`

12. **Off-Role Rule Precludes Profile Window Sharing**
    - **Citation:** `notes/claude_settings.py:1054-1059, 1061-1065`
    - **Concrete Wrong Result:** Enforcing `role.enabled == (role_limits != 0)` on escalation roles prevents sharing profiles from declaring identical finite role limits when one role is inactive, defeating Decision 658/664.
    - **Tracked Test:** `test_disabled_escalation_role_allows_finite_ceiling_for_window_sharing`

13. **Escalation Enabled Without Exhaustive Role Ceilings**
    - **Citation:** `notes/claude_settings.py:1060-1071`
    - **Concrete Wrong Result:** Removing the refusal at lines 1067-1071 without requiring finite ceilings for all enabled escalation roles allows unbudgeted escalation calls to run inside a named window.
    - **Tracked Test:** `test_named_window_refuses_escalation_enabled_without_exhaustive_role_limits`

---

### 5. Schema Migration of Existing Ledgers

14. **Legacy Ledger Row Validation and Version Lockout**
    - **Citation:** `notes/claude_call_ledger.py:91, 359-372, 408-434`
    - **Concrete Wrong Result:** Existing v2 ledgers (e.g., from store transfer index builds) fail `_check_rows` when encountering escalation roles in a named window, or fail schema migration with `ClaudeLedgerError`.
    - **Tracked Test:** `test_v2_store_transfer_ledger_admits_decision_664_escalation_rows`

---

### 6. Failure Paths

15. **Unsettled Rollback Leak on Subsequent Check Failure**
    - **Citation:** `notes/claude_call_ledger.py:475-477, 615-634`
    - **Concrete Wrong Result:** If window role checks pass but USD budget (`_admit_usd`) or daily cap checks fail, any non-atomic window reservation state leaks, permanently burning a window slot.
    - **Tracked Test:** `test_escalation_usd_exhaustion_rolls_back_window_role_reservation`

16. **Global Window Exhaustion Starving Store Transfer Preflight**
    - **Citation:** `notes/claude_call_ledger.py:1377-1393, 1426-1432` and `notes/config_excerpt.txt:31-35`
    - **Concrete Wrong Result:** Escalation calls consume `max_successful_calls`, causing preflight check `require_store_transfer_window` to fail with `store_transfer_window_spent` despite available reader quota.
    - **Tracked Test:** `test_reader_preflight_survives_escalation_calls_within_reader_ceiling`

---

### The Fail-Closed Invariant

> **The Fail-Closed Invariant:**
> Every Claude call dispatched within a named window must be admitted inside a single atomic SQLite `BEGIN IMMEDIATE` transaction verifying that `role_spent + attempts <= role_limit`, `total_spent + attempts <= max_successful_calls`, and all active escalation caps (job, day, error, USD credit) are simultaneously satisfied; any limit absence, role unreadiness, cap exhaustion, or hash mismatch must abort the transaction, recording zero state change and refusing dispatch.

### Step 0 evidence and handoff

- **Current status:** PLANNING. PM approval is the next gate.
- **What was already done:** Source and profile discovery, Configuration impact, the fail-closed invariant and all 16 test mappings. Recall indexed 258 files and 6,498 chunks in a worktree-local scratch database; the search returned decision 664 at line 190.
- **What the next agent must do:** Resolve the four PM questions, bind the approved named-window profile and manifest, then implement, verify and record the row-by-row Configuration audit.
- **What must not be repeated:** The blanket refusal by itself, unnamed escalation relabelled as evaluation, role-only admission, or automatic migration/reset of the 649 database.
- **Checks:** `not_run` for pytest, mutants, Ruff, formatting, flake8, mypy and live calls. Step 0 ends at plan review.

## PM go answers

1. **PM decision pending user review** — Use a distinct named demo window with one shared profile-selected path and a total of 13 attempts (6 `merged_vlm`, 4 `sam_concept`, 3 `reader`). Decision 664 approves the roles and ceilings. The distinct identity is the PM's implementation choice. Preserve the 649 name, path, 5,000-call hash and all rows. Verify consumer compatibility with the 649-stamped store before runtime edits.
2. Keep the text-only, non-attesting SAM path and pre-registered job/digest binding. The named grant checks window identity and limits. Preserve the decision-412 legacy route.
3. An unresolved dispatch keeps applicable window, day, error and USD holds. Only proven no-response or pre-dispatch cancellation releases capacity as applicable. Keep the existing per-job exemption and add a tracked regression.
4. The shared total is a hard cap. Reader preflight returns `store_transfer_window_spent` on either ceiling. The PM supplied stage-A job/day/key values of 10/30/30 from `configs/evaluation/demo655-gen.local.yaml`; a scoped worktree read returned file absent. Those figures are PM-relayed here. Profile contents and USD/error figures remain unmeasured. No committed profile gains escalation in a named window.

## Steps

- **Store compatibility source check.** Claude reader identity consists of provider and model (`reader_judges.py:65–84`), and policy derivation passes that identity and reader settings without consulting a ledger (`requirement_runtime.py:847–869`, `model_text_reader.py:199–216`).
  The ledger check runs separately at reader composition (`requirement_runtime.py:944`). Continue with a labelled synthetic compatibility test that exercises a 649-stamped store against the distinct window.
- **Configuration impact addition.** `claude.escalation.named_sam_concept` is the explicit activation grant and holds `authorizing_decision`, `job_manifest_path`, and `job_manifest_sha256`. The manifest binds the expanded window's budget/path and the weighted SAM job policy. This grant appears only in test profiles in this change.
  Expanded ledgers use a project-local name-to-path/instance witness in `runs/`. The witness location is protocol-bound; the ledger remains profile-selected. Legacy windows do not acquire a witness.
- **Shared accounting.** Added strict named-only role limits and kept `evaluation` and `escalation` purposes. The ledger uses one weighted snapshot for admission and reader preflight, keeps the existing escalation guards, and retains interrupted attempts outside the job-exemption scope.
  A synthetic 649 fixture checks the old digest and stored reservation. The expanded window adds its own hash inputs and name-to-path witness. No tracked runtime profile gains the grant.
- **SAM authorization.** Added a text-only named SAM route, pinned edit-job manifest, and request-time job and digest checks. The manifest binds the window identity and weighted call limits. The primary-arm transport and manifest remain available through the legacy route.
  The tracked tests exercise the ordinary merged repair route, named SAM composition, and a 649-stamped synthetic index through consumer policy verification and reader preflight.
- **Environment.** The project interpreter resolved imports to this worktree's `src/image_correction/__init__.py`. Installed Pydantic is `2.13.5`, stdlib SQLite is `3.49.1`, and Hypothesis is `6.168.3`; `tests/conftest.py:47` makes `ci` deterministic with no example database.
  The first broad run exposed a legacy schema regression from the inherited all-fields validator. The override makes the new grant optional for legacy input and rejects explicit null; the newer bytes require a rerun. CIM process discovery was denied, so the original slot process was left to finish normally.
- **Literal inventory.** Rebound 28 existing `config.py` rows from source SHA `aaf75bd544688acab617a1aca896e752ee4429b00cbdebf748ba5391298e032f` to `f373c520afc5b9e8d836e75a06b4a416b23cb90de831997f0436cc001e5ca5e6`. The changed-file scan found no new blocking literal-table keys. The limiter-wrapped verification of the updated rows exited 0 with no deltas.
  The inherited validator issue affected legacy profiles at model load. Preserve omitted-field hashing and exercise a legacy load as part of any future check that adds an optional field to `ClaudeConfigModel` subclasses.
- **CPU verification.** The first broad run of the earlier schema snapshot reported 913 failed, 1,142 passed, 4 skipped and 2 collection errors in 22:06. The corrected run reported 773 passed and 6 failed in 7:45. The 649 store compatibility, named SAM composition and Hypothesis admission property passed in the corrected run.
  The six remaining failures were four fixture assertions (the ledger counter's actual key and the base missing-field diagnostic) plus two configuration-effect inventory rows. Corrected the assertions, registered the ledger ceiling selector as a live derivation, and removed the SAM per-job mapping that the scanner now follows directly. The combined verification and 8 scratch mutants are queued.

### Configuration audit

Each test in this table is tracked. Execution status belongs in the completion checks.

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Non-default override and refusal | Retained-literal class |
|---|---|---|---|---|---|
| Weighted planner ceiling | `claude.ledger.named_escalation_role_limits.merged_vlm` | Strict nonnegative stored integer, finite shared total, positive repair/retry capacity for enabled role | Labelled `expanded_raw()` 6 | `test_named_window_role_limits_weight_sdk_max_retries`, `test_named_window_escalation_role_limit_reserves_repair_headroom`, zero/missing/invalid mapping tests | configurable |
| Weighted SAM ceiling | `claude.ledger.named_escalation_role_limits.sam_concept` | Strict nonnegative stored integer, finite shared total, positive enabled-role capacity | Labelled `expanded_raw()` 4 | `test_named_window_role_limits_weight_sdk_max_retries`, `test_profile_refuses_zero_ceiling_for_enabled_escalation_role`, `test_named_window_refuses_escalation_enabled_without_exhaustive_role_limits` | configurable |
| Window total and reader/other evaluation ceilings | `claude.ledger.max_successful_calls`, `claude.ledger.role_limits`, `claude.ledger.max_api_errors` | Both counters admit actual attempt weight; keep legacy named-reader error state and evaluation error stop | Labelled 13/3; existing 649 tracked overlays | `test_reader_preflight_survives_escalation_calls_within_reader_ceiling`, legacy tests for off roles, error stop and changed hash | configurable |
| Window name and SQLite path | `claude.ledger.reader_window`, `claude.ledger.path` | Normalized contained path, filename/name equality, shared witness and instance/hash pin | Distinct test window, existing 649 profiles | `test_named_window_requires_identical_pinned_ledger_path`, `test_shared_named_window_budget_hash_compatibility_across_profiles`, `test_legacy_v2_window_preserves_reader_reservations_and_budget_hash` | configurable |
| Escalation job, day, per-key share and error limits | `claude.escalation.budget.max_calls_per_job`, `max_calls_per_day`, `max_calls_per_key_per_day`, `max_api_errors` | Require finite call limits in expanded profiles, count weighted existing state caps under the same transaction | Labelled 10/30/30; stage-A values PM-relayed | `test_escalation_in_named_window_enforces_both_window_role_limit_and_escalation_caps`, `test_named_window_requires_finite_escalation_caps`, `test_property_named_window_reserve_and_settle_respects_all_caps` | configurable |
| Credit and pacing | `claude.escalation.budget.usd` | Existing monthly pricing and pacing; expanded escalation refuses absent/unlimited active credit | Labelled finite USD fixture | `test_escalation_usd_exhaustion_rolls_back_window_role_reservation`, `test_interrupted_escalation_call_exemption_preserves_window_hold` | configurable |
| Weighted operations, SAM per-job allowance | `claude.sdk_max_retries`, `claude.escalation.triggers.per_request.repair_attempts`, `count_verification.sam.concept_max_calls_per_job` | Charge actual attempt weight from stored reservation; require complete weighted operations; named SAM binds finite per-job attempts into manifest | Labelled retry/repair variants and SAM cap 2 | `test_named_window_planner_repair_is_reserved_through_the_real_route`, `test_named_window_escalation_role_limit_reserves_repair_headroom`, `test_named_sam_refuses_manifest_bound_to_other_budget_or_identity` | configurable |
| SAM grant decision, manifest path and SHA | `claude.escalation.named_sam_concept.authorizing_decision`, `job_manifest_path`, `job_manifest_sha256` | Require strict grant fields, contained path, bounded bytes and exact digest, edit-mode original prompt and limits | `_named_sam_manifest()` labelled documents | `test_named_sam_grant_fields_are_explicit`, `test_named_sam_refuses_wrong_mode_and_manifest_bytes`, `test_named_sam_transport_refuses_unbound_jobs_and_sends_only_text` | configurable |
| Shared identity and receipt vocabulary | Existing v2 tables, purpose enum, named SAM trigger/manifest format, witness path, budget hash | Bind committed scope, explicit disjoint wire roles and bounded parser/storage input | Expanded and legacy v2 fixtures | `test_expanded_v2_window_reopens_with_reader_and_escalation_rows`, `test_escalation_role_names_distinct_from_evaluation_roles_in_named_window`, literal-table inventory | protocol-bound |
| Dispatch lifecycle and crash release | Existing reservation state machine, `BEGIN IMMEDIATE`, decision-246 job exemption | Require owned reservation; count unresolved attempts, release only allowed settled states | Labelled SQLite fixture | `test_concurrent_escalation_reservations_cannot_exceed_window_role_limit`, `test_interrupted_escalation_call_exemption_preserves_window_hold`, `test_no_response_settlement_reconciles_window_role_and_escalation_caps` | safety-bound |

Fixture ceilings, mock response text, fixture job IDs and finite fake credit appear only in test sources (`test-only`). No provider, model, device, endpoint, deployment, retry or cleanup default was added to runtime.

### Verification commands and mutation evidence

The final foreground command used the root limiter, Python 3.12.10 from the canonical venv, two workers, the worktree import roots, and task-local temporary directories.

```powershell
$workerPython = 'D:/Project_github/Enhance_Diffusion_model_pipeline/.venv/Scripts/python.exe'
$workerLimiter = 'D:/Project_github/Enhance_Diffusion_model_pipeline/tools/agent-workflow/test_slot.py'
$workerTree = 'D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/worktrees/r3-agy-apply'
& $workerPython -B $workerLimiter -- $workerPython -B -X faulthandler -m pytest -q -n 2 `
  -p no:cacheprovider --hypothesis-profile=ci --tb=short -r fEsx `
  --basetemp="$workerTree/.tmp/w664/bt" -o pythonpath="$workerTree/src" `
  tests/unit/test_claude_window_escalation.py `
  tests/unit/test_claude_ledger_window_roles.py `
  tests/unit/test_claude_call_ledger.py `
  tests/unit/test_claude_config.py `
  tests/unit/test_claude_reference_verifier.py `
  tests/unit/test_claude_merged_escalation.py `
  tests/unit/test_store_transfer_index.py `
  tests/unit/test_cloud_reader_config.py `
  tests/unit/test_demo_overlay_655.py `
  tests/unit/test_config_key_effect.py `
  tests/unit/test_evidence_hash_scopes.py `
  tests/unit/test_json_depth.py `
  tests/unit/test_r3_gen_8gb_profile.py `
  tests/unit/test_wp12_service_profiles.py `
  tests/unit/test_no_hidden_profile_defaults.py `
  tests/unit/test_cpu_profile_import_graph.py `
  tests/unit/test_vlm_gaps_1a_imports.py `
  tests/unit/test_src_no_literal_tables.py `
  tests/unit/test_vlm_gaps_1b_concept_composition.py
```

`config_profiles` is covered by the R3 8 GB, WP12 service, demo overlay and hidden-default profile tests. `digest_pins` is covered by the byte pins in the demo and 8 GB profile tests plus the literal inventory. `changed_module_importers` is covered by the CPU import graph, VLM stage imports and reader, planner and SAM composition tests. The config-effect, evidence-hash and JSON-depth suites are included directly. Environment set `PYTHONNOUSERSITE=1`, `PYTHONDONTWRITEBYTECODE=1`, worktree `PYTHONPATH`, task-local `TEMP`, `TMP` and Hypothesis storage, and cleared `ANTHROPIC_BASE_URL`.

Static checks: `ruff check --no-cache` and `flake8` passed on the 11 changed Python files and on the two-file test/inventory delta. Exact `ruff format --check --no-cache` outputs were `11 files already formatted` and `2 files already formatted`. `mypy --cache-dir .tmp/w664/mypy src/image_correction` returned `Success: no issues found in 482 source files`; runtime source stayed fixed after that check.

Each mutant invoked the same root limiter with `<venv Python> -B -X faulthandler .tmp/w664/mutate.py <id>`. The launcher made one scratch copy of the changed ledger, asserted that pytest loaded the copy, and ran the named tracked test with `--maxfail=1 --hypothesis-profile=ci`. Every copy produced exit 1 through the indicated missing refusal. Runtime files were not edited by the mutation harness.

| Mutant | Altered behavior | Killing evidence in `test_claude_window_escalation.py` |
|---|---|---|
| role | Skip the active purpose/role accumulator | 151, second planner dispatch wrongly admitted |
| total | Use configured total without subtracting spend | 151, escalation after reader spent total wrongly admitted |
| purpose | Filter the expanded query to evaluation | 386, reader preflight passed with insufficient total |
| weight | Replace recorded attempt weight with one | 171, second weighted planner dispatch wrongly admitted |
| crash | Release `dispatch_started` from window spend | 273, preflight passed after interrupted dispatch |
| job | Omit the weighted escalation job cap | 151, SAM in an exhausted planner job wrongly admitted |
| usd | Ignore the USD refusal | 371, dispatch with zero credit wrongly admitted |
| hash | Exclude the expanded role-limit block from the hash | 195, a conflicting sharing profile wrongly reopened the ledger |

All 8 were killed. Live model, GPU, provider and actual 649 storage checks are `not_run` per scope. Fixtures cover v2 compatibility and the store handoff.

## Completion report

- **Work completed:** Decision 664 is implemented in the Claude settings, ledger, manifest, stage client, escalation controller and SAM concept composition, plus the runtime profile/null validators. Tracked tests and configuration-effect/literal inventory evidence cover the change. No committed runtime profile gained named escalation.
- **Result and evidence:** The final combined command returned `779 passed, 1 warning in 387.30s (0:06:27)`, including the `ci` admission property and all 16 mapped hazards. The warning is the existing AnyIO alias deprecation in Starlette's JSON-depth test. All 8 focused scratch mutants were killed. Ruff, format, flake8 and mypy passed as recorded above.
- **Behavior:** A labelled CPU test stamped a real synthetic index with a reader reservation in a synthetic 649 window. The consumer verified that stamped policy, initialized the distinct window via `configured_store_transfer_reader`, passed preflight and reserved its reader call in the new window. A separate v2 fixture retained its original budget SHA and prior reader reservation. The actual 649 database and its rows were outside the run scope.
- **Remaining:** The distinct demo window is a PM decision pending user review. The stage-A local profile was absent in this worktree. The job/day/key values 10/30/30 are PM-relayed and its error/USD figures remain unmeasured. Before deployment, the operator must select the approved path, pin the demo SAM manifest and initialize the fresh ledger through the existing setup path, since consumer preflight is read-only.

## Handoff

- **Current status:** REVIEWING. Implementation and the requested CPU verification are complete. Changes are uncommitted.
- **What was already done:** Granted the two disjoint escalation roles under finite named-window limits, atomic admission and existing escalation caps, added manifest-bound text-only SAM composition, and verified synthetic 649 store/v2 compatibility.
- **What the next agent must do:** Review the distinct window decision, inspect the scoped diff and check results, and update the listed PM-owned documentation at acceptance.
- **What must not be repeated:** Preserve the existing 649 identity and budget. Keep unresolved dispatches charged under the applicable caps after job-only exemptions.

## Worker completion

- [x] Changes: Implemented Decision 664, added tracked CPU regressions, and recorded PM go answers and the configuration audit in this task file.
- [x] Checks: 779 pytest passes under `ci`, 8 mutants killed, Ruff and format clean, flake8 clean, mypy clean across 482 source files. Rebound 28 literal rows and verified zero changed-file inventory deltas.
- [x] Cleanup: All task-launched test and lint sessions exited. Removed `.tmp/w664/` after the checks, with 238,572,865 bytes (0.239 GB) of scratch files measured at removal.
- [x] Remaining: PM review and integration documentation, user review of the distinct demo window, and operator-provided stage-A profile/manifest inputs. Work remains uncommitted.
