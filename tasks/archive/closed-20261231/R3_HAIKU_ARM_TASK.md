> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R3-HAIKU-ARM: labelled Haiku 5.5 primary VLM arm for the 8 GB requalification window

Requirements: R-258, R-261. Decisions: 236, 309, 315, 316, 321(2), 365, 382, 407, 412.
Worktree `.tmp/worktrees/r3-haiku-arm`, branch `r3-haiku-arm-20261017`, base = batch head `e53b80df`.

## Brief header (decision 336)

- **Goal:** the merged VLM call can run on Claude Haiku 5.5 as the *primary* route (no local call first), under a hard 40-call window ceiling that is held in the ledger, with every result labelled as its own arm.
- **Done check:** see "Finish line" below.
- **Scope:** see "Plan, scope" below. One owner per file.
- **Run limit:** doubles only. No paid call, key read, GPU, network, download, full suite (the Ubuntu CI of the push is the full suite).
- **Trivial:** no.

## Task brief

- **Task name:** R3-HAIKU-ARM
- **Responsible role:** implementer (Step 0 author = implementer)
- **Task difficulty and assigned model:** high risk (cloud spend ceiling, evidence binding); Sonnet 5.5 (`claude-sonnet-5-5`) via Claude Code. Effort: not stated by the brief.
- **Preloaded skills:** config-audit (Configuration impact below)
- **Current status:** Step 0 written; waiting for the PM read.
- **What was already done:** read M4 (`claude_merged_escalation.py`, `merged_vlm_service.py` `_run_stage`, `docs/note/R3-merged-vlm-escalation.md`), the count route (`claude_count_route.py`, CR6 in `claude_settings.py`), the ledger (`claude_call_ledger.py`), the controller (`claude_escalation.py`), `claude-vlm.example.yaml`, the M4 overlay, the e2e driver and unblinder entry points, and R-258/R-261, decision 412. Nothing else.
- **Constraints:** no `.secrets/`, no git writes, no PM-owned file edits (`STATUS.md`, `IMPLEMENTATION_PLAN.md`, `DECISIONS_INDEX.md`). M4 escalation semantics stay as they are; the arm is a separate role and label.
- **What must not be repeated:** a live Haiku call; Qwen 2B evidence relabelled; a silent local fallback.
- **Ignored evidence paths:** None (no review depends on a Git-ignored file).

### Research required before code

None new. Every external fact is already in the repo, and the arm adds no API call shape: it reuses the M4 request and the shared controller. Answers the code must follow, all read from source above:

- retries: `claude.sdk_max_retries` (profile, default 0) and decision 321(2): a ledger row weighs `1 + sdk_max_retries` attempts against the day and job caps; the user's "retry" is this SDK/transport retry.
- ledger additions are additive and idempotent without a schema-version change (precedent: `claude_escalation_resumed`, `claude_escalation_spend.attempts`), and the budget hash excludes fields that are not budget (`_budget_hash`).
- `escalation_label_admitted` (CR6) is the single label/role pairing function.

## Step 0 (decision 336)

### 1. Unknowns and failure modes

| # | Risk | Where it bites | Mitigation planned |
|---|---|---|---|
| U1 | 40 is a hard cap but the existing ledger weighs *attempts* (321(2)), so a retry would use ceiling | window count | the window counts logical calls (one reservation row = one call, any attempts); the day and job caps keep their weights |
| U2 | Window kept in memory or in the runner would reset on restart or a second process | count across runs and days | the count lives in the ledger, written in the same `BEGIN IMMEDIATE` transaction as the reservation, so two processes can never jointly exceed it |
| U3 | A new `arm_id` gives a fresh 40 | window identity | ceiling stored on first use and immutable per `arm_id` (a profile with another ceiling for the same id is refused); a new window is a PM + user log entry that code cannot judge (residual risk, named in the report) |
| U4 | Day caps (host share 15, key 25, decision 296a/312c) make 40 calls span at least 3 days on this host | schedule | caps stay (decision 412 says so); a refusal at the day cap has its own code, distinct from the window ceiling |
| U5 | The arm is mixed into Qwen 2B evidence (summary, blind page, unblind metrics) | evidence | the arm label comes from the accepted reply's route (not from config alone); the unblinder computes each arm in its own section and never pools; unlabelled legacy rows form their own `unlabelled_legacy` section |
| U6 | A failed Claude call silently falls back to the local VLM and the job is reported as Haiku | trust | no fallback in the primary route: the call ends in the existing mode-off failure outcome with a closed `claude_*` code |
| U7 | Resumed jobs (`claude_escalation_resumed`) are exempt from the per-job cap and might be exempt from the window | double spend | the window counts them; only the job cap exempts |
| U8 | `local_attempts` / `local_timeout_seconds` would be ignored settings under the primary route (a gate failure) | config audit | they become `null` exactly when `route: claude_primary` and are refused when set (same idiom as `merged_vlm.concepts`) |
| U9 | The failure-rate window records local outcomes; the primary route has none | M4 trigger (b) | `record_local` and `window_route` are never called on the primary route (test) |
| U10 | Stage deadline math (`stage_seconds`) assumes local attempts | deadlines | derived budget for the primary route = escalation share + cleanup (test) |
| U11 | The evidence-manifest and inventory tests list every module and config | CI | add the new module to the four manifests that list `claude_merged_escalation.py`, and to the inventories (as the batch-merge fix did) |
| U12 | CLAUDE.md section 10 lists the only cloud paths; a primary Haiku route is a third | rules | add a decision-412 clause to CLAUDE.md and AGENTS.md together (byte-identical), at acceptance, within `doc_budgets.json` |
| U13 | 40 calls cannot cover the 64+ cases of R-258 plus the GPU-round set | R-261 intent | the arm is a pre-registered *sample* of at most 40 jobs; the report prints the Clopper-Pearson bound the unblinder already computes and claims no T1 pass from a small sample |

### 2. Questions (at most 5, ranked; each has a default I will follow unless told otherwise)

1. **Does a strict repair call count toward the 40?** Default: **yes.** A repair is a second paid request with new content; only SDK transport retries (`sdk_max_retries`) are outside the 40. The arm block carries its own `repair_attempts` (0 or 1); the overlay uses 1.
2. **Which VLM calls does the arm replace?** Default: **the merged call and its repair only.** Verification, count, placement, the M3c rewrite check and the reference-image check keep their configured providers; the arm section prints a per-role provider table so the run can never read as pure Haiku or pure Qwen. Reason: every extra Haiku role halves the number of jobs the 40 buys, and `claude.roles.verification` / `count_verification.route: claude` already exist if you want them added later (a separate decision; they would spend from the same day caps).
3. **Do the day caps stay (host 15, key 25) so the 40 runs over at least 3 days?** Default: **yes**, as decision 412 says. I raise nothing. (If you want it faster, that is your instruction to the PM, not a code change: only the profile values move.)
4. **Which jobs are the 40?** Default: the PM pre-registers them before the window: the 13 generation + 14 edit prompts of `note.txt` (27 merged calls) and leaves 13 calls for repairs and a few extra cases. The runner refuses a case outside the registered list.
5. **After a Haiku failure, may the job fall back to local Qwen?** Default: **no.** A failed arm job is a failed arm job (counted in the arm's denominator). If you want a fallback, it would be a separate, differently labelled route.

### 3. Plan

**What exists.** The M4 fallback role `merged_vlm` (trigger `per_request` or `failure_rate_window`, label `MergedEscalation`); the count route's primary label `primary_count_route` with the CR6 role/label pairing; the escalation ledger with the job, rolling-day, API-error and USD guards; `MergedVlmService._run_stage` (local first, then Claude); `claude-vlm.example.yaml` where every Claude role is off; a primary `planner_primary` / `verification` path on the *evaluation* lifetime budget (not the escalation caps, so it cannot meet decision 412's "day caps still apply").

**What is missing.** A route that skips the local call, a label for it, a window ceiling held in the ledger, an arm section in the reports.

**Which calls the arm replaces (answer to the brief).** The merged call (it replaces planner, enhancer and negation judge, M4) and its repair. R-261 intent is user-judged on the rendered result of the whole pipeline, so the Haiku-arm runs need only: the Haiku plan, concepts and prompt, then the *unchanged* 8 GB generation/edit pipeline, the unchanged verifier, the arm label on each case in the blind manifest (`hidden_arm_identity` in the blinding key already exists for this) and the per-arm unblind section. They need no extra Haiku role.

**How the arm is selected (decision 315).** A labelled overlay `configs/overlays/claude-haiku-primary-arm.example.yaml`, applied beside `merged-concepts.example.yaml` like the M4 overlay. Required keys in every profile, off in every committed one:

| Key | Committed value | Arm overlay | Rule |
|---|---|---|---|
| `merged_vlm.route` | `local_first` | `claude_primary` | closed set; missing refused |
| `merged_vlm.local_attempts`, `local_timeout_seconds` | as today | `null` | null exactly when `claude_primary`; set under it is refused (it would be ignored) |
| `claude.escalation.roles.merged_vlm_primary.enabled` | `false` | `true` | on exactly when `route: claude_primary` (both directions refused) |
| `claude.escalation.primary_vlm_arm` | `{arm_id: null, max_window_calls: null, repair_attempts: null}` | `{arm_id: haiku-8gb-20261017, max_window_calls: 40, repair_attempts: 1}` | all null when the role is off, all set when on; `max_window_calls >= 1` with no source ceiling; `repair_attempts` 0 or 1 (capability-bound, as the M4 repair) |
| fallback role `merged_vlm` and the planner / prompt_enhancement roles | off | off | refused beside the primary role (no local fallback exists) |

Also validated: `merged_vlm.mode: on`, `policy.allow_cloud`, `claude.enabled`, `claude.escalation.enabled`, `max_calls_per_job >= (1 + repair_attempts) * attempts_per_call`, the Claude model approved and priced.

**New role and label (CR6 for the arm).** Role `merged_vlm_primary` and trigger `primary_vlm_route`. `escalation_label_admitted` becomes a closed table: `count` only with `primary_count_route`, `merged_vlm_primary` only with `primary_vlm_route`, every other role only with the two fallback triggers, and no label is admitted for any other pairing. A separate role (not a new trigger on `merged_vlm`) keeps the per-role caps, the counts and the ledger rows of the arm apart from M4's fallback.

**The window ceiling (answer to the brief).**
- Two additive ledger tables, no schema-version change: `claude_arm_windows(arm_id PK, ceiling, opened_at)` and `claude_arm_calls(call_id PK, arm_id)`.
- Inside `reserve_escalation`'s existing `BEGIN IMMEDIATE`, for a ticket carrying an arm: insert the window on first use (ceiling from the profile); refuse when a stored ceiling differs from the profile's; count the arm's calls with the *existing* spend states plus `api_error` and `no_response` (a dispatched call counts whatever its reply) and exclude only `cancelled`; refuse when `count >= ceiling`; else insert the arm row with the reservation. The count is rows, not weights, so SDK retries are outside the 40 while the day and job caps still weigh them.
- Order of checks: arm ceiling, then job/day/error/role caps, then USD. A refusal reserves nothing, sends nothing.
- A new failure code `arm_window_exhausted` (closed label, mapped to `claude_arm_window_exhausted`), distinct from `budget_exhausted` (day or job cap). A read-only `arm_window_status(arm_id)` gives the runner `(ceiling, used)`.
- The runner checks `used + planned <= ceiling` for the registered case list before the first call (the count route's `batch_capacity` idiom) and stops the arm at any refusal. It never retries a refusal or switches route.

**Primary route in the service.** A new `ClaudeMergedPrimary` module (next to, not inside, `claude_merged_escalation.py`; the M4 route is untouched). In `MergedVlmService._run_stage` one added branch before the existing logic: when the route is primary, send the Claude call (plus the one repair when allowed), never call `_local`, `window_route` or `record_local`, and never fall back. The reply goes through exactly the code that checks a local reply (`parse_merged_reply`, `bind_merged_plan`). The M4 label model gains the trigger `primary_vlm_route` with these invariants: it needs `route == "claude"`, no `local_failure`, at least one Claude call; a local reply under a primary service is refused; planner identity is the Claude route (as M4's `authoring_descriptor`).

**Evidence.**
- Each case's job document gets `vlm_arm = {arm: haiku_primary | qwen_local, arm_id, provider, model, window_used, window_ceiling}`, derived from the accepted route and label, or from the profile route when no reply was accepted (a failed Haiku job stays in the Haiku arm).
- `run-summary.json` carries the arm; one run is one arm (a mixed run is refused at write).
- `unblind_e2e_results.py` computes metrics per arm and never pools; rows without a label are `unlabelled_legacy`; the Haiku section has a fixed header: "Haiku 5.5 primary VLM arm (decision 412), not Qwen 2B evidence".

**No-improvement rule.** A Haiku-arm job passes only through the same checks as any job: the same parse and binding of the reply, the same concept survival and leak rules, the same verifier, the same caps. A Claude-authored ledger is never judged independent of a Claude verifier (M4 rule, unchanged). Nothing is relaxed for the arm.

**Scope (files this task may change).**
- `src/image_correction/`: `claude_settings.py`, `claude_call_ledger.py`, `claude_client.py` (ticket), `claude_escalation.py`, `config.py` (route, nullable local keys, cross-validation, `stage_seconds`), `merged_vlm_service.py` (the branch), `merged_concept_evidence.py` (label), `requirement_runtime.py` (wiring), `requirement_ledger.py` (failure code), new `claude_merged_primary.py`, plus the four evidence-manifest lists.
- `scripts/r3_e2e/run_generation_e2e.py`, `unblind_e2e_results.py`.
- `configs/`: `dev.yaml`, `linux-h200.yaml`, `claude-vlm.example.yaml`, `evaluation/r3-gen-8gb*.example.yaml` (2), the two overlays, new `overlays/claude-haiku-primary-arm.example.yaml`.
- `tests/`: new `test_claude_arm_*.py` and the existing config/inventory tests that must list the new key and module.
- Docs at acceptance only: `docs/note/R3-haiku-primary-arm.md` and the notes index, `CLAUDE.md` + `AGENTS.md` section 10 (identical), `prompts/` none, `implementation-notes.md` entry. PM-owned files: I give the PM the text; I do not edit them.

### Configuration impact

| Value | Schema and profile source | Today | Override test | Refusal test |
|---|---|---|---|---|
| VLM route | `merged_vlm.route` in every profile | `local_first` | overlay loads and runs the primary path with doubles | missing key, unknown value, `claude_primary` with the fallback role or a planner role on |
| Local attempts and timeout | `merged_vlm.local_*`, nullable | as today | `null` under the primary route | set under the primary route; null under `local_first` |
| Primary role switch | `claude.escalation.roles.merged_vlm_primary` | `false` | `true` under the arm | on without the route; route without the role |
| Window ceiling | `primary_vlm_arm.max_window_calls` | `null` | 40, and another number (3) in tests | 0, negative, bool, string, null when on, set when off |
| Window id | `primary_vlm_arm.arm_id` | `null` | the overlay's id | empty, bad characters, null when on; the same id with another stored ceiling |
| Arm repair | `primary_vlm_arm.repair_attempts` | `null` | 0 and 1 | 2, negative; 1 with `max_calls_per_job` too small |
| Retries | `claude.sdk_max_retries` (existing) | 0 | 2: day weight 3, window +1 | negative (existing) |
| Day, job, API-error, USD caps | `claude.escalation.budget` (existing) | 15 / 3 / 20 / 100 USD | unchanged; the arm meets them | existing tests plus one per cap under the arm |
| Deadlines | `merged_vlm.escalation_timeout_seconds` (existing) | profile | stage = escalation + cleanup | existing |
| Ledger path | `claude.ledger.path` (existing) | `runs/claude-provider/call-ledger.sqlite3` | tmp ledger in tests | outside `runs/` refused (existing) |
| Model and price | `claude.model_id`, `approved_model_ids`, `usd.prices_usd_per_mtok` (existing) | Haiku 5.5 | none new | unapproved or unpriced model refused (existing) |

Retained literals to classify: the role name, the trigger name, the arm vocabulary (`haiku_primary`, `qwen_local`, `unlabelled_legacy`) and the closed failure codes are protocol-bound; the two new table names are artifact-bound; `repair_attempts <= 1` is capability-bound. No number, model, path or deadline is added to source.

### Examples (input to result, all with doubles)

1. Overlay applied, window 0/40, an edit job: one Claude call labelled `merged_vlm_primary` / `primary_vlm_route`; the reply is parsed and bound as a local one; the plan identity is `claude-api` / `claude-haiku-5-5`; the case document says `haiku_primary`, window 1/40; no local call was made.
2. Window 40/40, next job: no network, no reservation; failure outcome with `claude_arm_window_exhausted`; the job is a Haiku-arm failure; the runner stops the arm and prints "ceiling reached after N jobs".
3. First reply unreadable, `repair_attempts: 1`: the repair is call 2 of the window; if it also fails the job fails with its closed `claude_*` code and no local fallback.
4. A 429 retried inside one call with `sdk_max_retries: 2`: window +1, day cap +3.
5. Day cap 15 reached with window at 12/40: refused as `budget_exhausted`, the window stays 12/40, the next day continues.
6. Two processes admit in parallel at 39/40: exactly one wins.
7. Blind page with 10 qwen_local and 10 haiku_primary cases: two report sections, no pooled rate, the legacy rows apart.
8. Profile `claude_primary` with `local_attempts: 1`, or without `primary_vlm_arm`: refused at load.

### Pre-mortem request (high-risk work, decision 130)

Before code, a fresh other-family agent (Gemini first, decision 377) catalogs attack classes against this plan. Classes I expect and will turn into attempt-1 tracked tests, plus the fail-closed invariant "no Claude reservation exists unless the ledger counted it below the ceiling in the same transaction":

- concurrency and crash: two processes at 39/40, a crash between reserve and dispatch, an interrupted call after resume, `no_response` and `api_error` rows;
- ceiling bypass: another `arm_id`, a changed ceiling, a copied or reset ledger file, a clock step (the window has no time axis, so none applies; test that);
- label forging: a local reply carrying the Haiku label, a Claude reply carrying a local label, a fallback label on a primary job, a fallback-role call under the primary role;
- evidence mixing: unlabelled rows, mixed-arm runs, a failed arm job dropped from the denominator;
- retry accounting: SDK retries versus repairs versus resumes;
- config: ignored `local_*`, nulls and bools as numbers, YAML `off`/`on` booleans, Unicode and path characters in `arm_id`;
- lifecycle: the transport closed and the ledger connection released after success, failure, timeout and cancellation.

Hypothesis property tests: the label/role table (closed truth table over all role and trigger strings) and the ledger admission invariant (any interleaving of admissions leaves `admitted <= ceiling`).

### Finish line (checkable without the user)

1. All new tests pass under the limiter, `-n 2` at most, doubles only, `no_network` guard active: `tests/unit/test_claude_arm_ledger.py`, `test_claude_arm_labels.py`, `test_claude_arm_service.py`, `test_claude_arm_config.py`, `test_claude_arm_report.py` (names may be merged; counts reported).
2. The existing config, inventory, M4 escalation and count-route tests that the change touches pass (focused run only; the full suite is the push CI).
3. Every committed profile loads with the new keys; the arm overlay composed with `merged-concepts.example.yaml` loads; each refusal in "Configuration impact" is a test.
4. A ledger test shows: 40 admissions then a refusal with zero extra rows; a retry-weighted call counts 1 in the window and its attempts in the day cap; a second ledger object on the same file sees the same count; a resumed call counts.
5. A service test shows: no `_local`, `window_route`, `record_local` call and no fallback on the primary route; the M4 route tests are unchanged and still pass.
6. A report test shows one section per arm and no pooled number.
7. 3 to 10 mutants on changed lines, run on a scratch copy; survivors fixed or named.
8. `ruff format --check`, `ruff check` and `mypy` once on the changed files, output quoted; the `## Report` has the Configuration audit table and the four labels; scratch removed; `CLAUDE.md` equals `AGENTS.md` byte for byte.

## Steps

PM GO received (Q1-Q5 = defaults, PM decisions pending user review). PM additions: window keyed on the authorizing decision id `"412"`; source registry `AUTHORIZED_ARM_CEILINGS = {"412": 40}` (`safety-bound`); hash-bound job manifest as a profile value; no committed profile can enable the arm; no pooling tested through the unblinder; Gemini pre-mortem `.tmp/agy-work/haiku-arm-pm/REVIEW.md` mapped below; one-line decision-412 clause in CLAUDE.md/AGENTS.md at acceptance.

**Fail-closed invariant (first):** no Claude reservation of role `merged_vlm_primary` exists unless, in the same `BEGIN IMMEDIATE` transaction, the ledger found the decision's window bound to this arm id and ceiling and counted fewer than `ceiling` non-cancelled arm calls; no local call, window routing or local fallback exists on the primary route.

Disagreements with the Gemini catalogue (PM answer kept): decision id is `"412"` not `"decision-412"` (PM); no `max_window_calls <= 1000` source cap (decision 315; the registry ceiling is the only bound); no `AssertionError` in `_local` (the primary branch returns before it, and `_local` raises `ValueError` when the local keys are null); the window row is keyed on the decision (PK), `arm_id` is UNIQUE and a second `arm_id` under a decision is refused instead of summed.

Step log (two lines each):
1. Settings (`claude_settings.py`): role `merged_vlm_primary`, label `primary_vlm_route`, closed `escalation_label_admitted` table, registry, `ClaudePrimaryVlmArm` (all-or-none, decision in registry, `1 <= max_window_calls <= registry`, `repair_attempts` 0/1, manifest path under `configs/`, digest), role on exactly when the block is declared, no fallback/planner roles beside it, per-job cap holds call + repair.
2. Ledger: additive `claude_arm_windows` (PK decision, UNIQUE arm_id) and `claude_arm_calls`; `_admit_arm` first in `reserve_escalation` (count = rows of every state except `cancelled`, no time clause); `ClaudeArmWindowExhaustedError`; `arm_window_status`; `_check_rows` demands primary reservations and arm rows exist together.
3. Client/controller: ticket carries `ClaudeArmAdmission` exactly for the arm label; failure code `arm_window_exhausted` (RATE_LIMITED outcome); controller `arm_admission()`, arm `repair_attempts`, no per-request/window route for the arm role.
4. Manifest `claude_arm_manifest.py` (digest-pinned, jobs = mode + original prompt sha256, no repeats, at most `max_window_calls` jobs) and route `claude_merged_primary.py` (subclass of the M4 route with `_ROLE`/`_PREFIX` class attributes; M4 behaviour unchanged).
5. Service: `MergedVlmService._primary` before any local/window logic; setup/manifest refusals end as closed Haiku-arm failures; `_escalate` repair allowed for the arm; `fallback_used` false for the arm; local keys null exactly for the primary route; `QwenMergedTransport` timeout optional (fails closed).
6. Config: `MergedVlmSettings.local_*` nullable (both or neither); `stage_seconds` without local share; cross rules (primary needs mode on, allow_cloud, no Claude/Gemini planner, `candidate_check: structured_only`; local keys null exactly under the primary role). Wiring `_merged_claude_route` in `requirement_runtime.py` loads the manifest at composition.
7. Profiles: 7 files got `merged_vlm_primary: enabled: false` and a null `primary_vlm_arm`; new overlay `configs/overlays/claude-haiku-primary-arm.example.yaml` and example manifest `configs/evaluation/haiku-arm-jobs.example.json`.
8. Existing tests adapted (route double `primary`/`admits`, label-pairing oracle, escalation leaf inventory). 1026 focused tests passed except one depth-inventory row (added next).

9. (done) Depth-inventory row for `claude_arm_manifest.py`; evidence: `src/image_correction/vlm_arm.py` (labels `haiku_primary` / `default_route` / `unlabelled_legacy`, banner, `arm_row_conflict`, `arm_of`); `run_generation_e2e.py` (`vlm_arm` param, `vlm-arm.json`, summary arm + `arm_conflicts`, mixed-arm refusal `run_mixed_arms`, counter reads the window); `unblind_e2e_results.py` (partition by `hidden_arm_identity.vlm_arm`, per-arm sections, no top-level `metrics` when labelled, Haiku banner + exploratory notice); `generate_label_page.py` validates the label; `scripts/r3_e2e/register_arm_jobs.py` writes the manifest. Focused regression runs (1026 + 1581 tests) pass.
10. Naming note: the non-Haiku label is `default_route` (not `qwen_local`): a profile may use Gemini or Claude planner routes, so "Qwen" would mislabel it; Qwen 2B evidence is `default_route` or `unlabelled_legacy` only.
11. `candidate_check` must be `structured_only` under the arm (no local VLM check call remains in the merged step); this is a PM-visible consequence of "arm replaces only the merged call": the M3c/enhancer VLM checks are off in the arm profile rather than silently local.

12. Tests written (all pass, doubles only, `no_network`): `tests/unit/test_claude_arm_{ledger,labels,service,config,manifest,route,report}.py`. Defect found by them and fixed: manifest modes were `generation`, the merged step says `generate` (no generation job would have been admitted); the example manifest and the overlay digest were regenerated. Also fixed: `bind_merged_plan` trigger type widened (mypy), config-effect allowlist (role row + `vlm_arm` reviewed-unreachable row), three driver test namespaces got the settings fields the arm label reads.
13. Checks run once on the changed files: ruff format/check, flake8, mypy (win32 and linux, 370 files) all clean. Focused regression: 2002 (claude/merged_vlm/json_depth/requirement_runtime) + 7368 (e2e, config, attribution) + 1127 (profiles, boundary) + 254 passes after fixes. Mutants: running on a scratch copy `.tmp/haiku-arm/mut` (results in `.tmp/haiku-arm/mutants.txt`).
14. Docs done: `docs/note/R3-haiku-primary-arm.md` + index row, `implementation-notes.md` entry, CLAUDE.md = AGENTS.md (one new bullet after the VLM bullet, 26,265 chars, budget 27,000; the "Documentation release" header is left for the PM).
15. Deviation from Step 0 to report: no `merged_vlm.route` key. The role switch `claude.escalation.roles.merged_vlm_primary` is the route key (every committed profile has it `false` + a null window; blast radius 7 files instead of 33). The PM text "route: local_first" maps to "role off".

NEXT (resume point if context is lost): (a) add the role-to-provider table to the unblinder arm section (`hidden_arm_identity.vlm_roles`, validated in `vlm_arm.py`, identical within an arm, printed as a table; label page validates it) with tests; (b) read `.tmp/haiku-arm/mutants.txt`, fix survivors; (c) re-run the new tests + `test_e2e_label_tooling.py` + ruff/mypy on the delta; (d) write `## Report` (audit table, Gemini map, `not_run`, labels); (e) remove `.tmp/e*.py`, `.tmp/mutate.py`, `.tmp/digest.py`, `.tmp/mk_manifest.py`, `.tmp/runtests.sh`, `.tmp/haiku-arm/`. Runner: `bash .tmp/runtests.sh -q -n 2 <tests>` (test-slot limiter).

## Report

Implementation complete with doubles only. No paid call, key read, GPU, network, download or full suite; Haiku plan quality, cost and latency are `not_run`. The PM commits (no git write by me). Model: Sonnet 5.5 (`claude-sonnet-5-5`); effort not stated by the brief.

### Work completed

- The merged VLM call can run on Haiku 5.5 as the primary route: role `merged_vlm_primary`, label `primary_vlm_route`. No local call, no window routing, no fallback; any failure ends the job with its closed `claude_*` code (new: `claude_arm_window_exhausted`, `claude_job_not_registered`).
- The 40 calls are a ledger window keyed on `authorizing_decision` `"412"` (registry `AUTHORIZED_ARM_CEILINGS = {"412": 40}`, `safety-bound`), checked in the same `BEGIN IMMEDIATE` as the reservation; a repair counts, SDK retries do not (they weigh the day and job caps, decision 321(2)); a new `arm_id` or a changed ceiling grants nothing.
- Jobs are pre-registered: digest-pinned manifest under `configs/` (`claude_arm_manifest.py`, writer `scripts/r3_e2e/register_arm_jobs.py`); a job outside it is refused before the ledger is touched.
- Evidence: `vlm_arm.py` labels (`haiku_primary`, `default_route`, `unlabelled_legacy`); `run_generation_e2e.py` writes `vlm-arm.json`, stamps rows, refuses mixed arms, fails the run on a planner-attribution conflict, reads the window in the Claude counter; `generate_label_page.py` validates label and role table; `unblind_e2e_results.py` reports each arm on its own (no pooled `metrics`), the Haiku banner, the exploratory notice and the role-to-provider table.
- Files: 51 changed or new paths in `git status` (this task file, 7 new test files, the new source modules, the overlay and example manifest, the note and index row). 272 new tests in `tests/unit/test_claude_arm_*.py`.
- Existing tests touched (arm fields only): `merged_vlm_escalation_doubles.py` (route double `primary`/`admits`), `test_claude_count_route.py` (label oracle), `test_claude_escalation.py` (leaf inventory), `test_r3_e2e_{generation,edit}_driver.py` (settings namespaces), `tests/support/config_effect_allowlist.py` (role row, `vlm_arm` reviewed-unreachable), `tests/fixtures/r3_depth_inventory.json` (manifest parser row).

### Research evidence

| Question | Source | Read | Finding | Class |
|---|---|---|---|---|
| What does "not counting retries" mean in code? | decision 412 text; `claude.sdk_max_retries`, decision 321(2); `claude_call_ledger.py` `_WEIGHT` | raw | SDK transport retries are invisible attempts that weigh the day and job caps; a strict repair is a distinct request and call id. PM reading: a repair counts toward 40 (pending user review). | source-verified + PM decision |
| Can two processes both take the last slot? | `claude_call_ledger.py` `_transaction` (`BEGIN IMMEDIATE`), `reserve_escalation`; SQLite locking | raw | The count and the insert share one write transaction; `test_concurrent_admission_at_the_last_slot_admits_exactly_one` (6 threads, 6 ledger objects) | source-verified + experiment (CPU) |
| Does a schema addition need a version change? | `claude_escalation_resumed`, `claude_escalation_spend.attempts` precedent; `_budget_hash` | raw | Additive `CREATE TABLE IF NOT EXISTS` (`claude_arm_windows`, `claude_arm_calls`); `_check_rows` ties primary rows to arm rows | source-verified |
| Label/role pairing | `escalation_label_admitted` (CR6) | raw | One closed table; Hypothesis oracle over all role/trigger strings | source-verified + experiment |
| `bool` as an int in profile values | pydantic `StrictInt` in the installed version | tests | `True`, `1.0`, `"40"` refused (config refusal rows) | experiment |
| M4 route reuse | `claude_merged_escalation.py`, `docs/note/R3-merged-vlm-escalation.md` | raw | Subclass with `_ROLE`/`_PREFIX`/`primary` class attributes; M4 behaviour unchanged (the M4 test files pass; only the shared route double and the label oracle gained the arm) | source-verified |

No external function, class or API shape is new; no web source was needed.

### Configuration audit

All rows have a validated path, an example/profile, an override test and a refusal test (`test_claude_arm_config.py` unless named).

| Operational value or behavior | Validated configuration path | Validation | Example / profile | Override + refusal test | Literal class |
|---|---|---|---|---|---|
| Arm switch (route key) | `claude.escalation.roles.merged_vlm_primary.enabled` | strict bool, required; on exactly when the window block is declared; needs escalation enabled, `merged_vlm.mode on`, `policy.allow_cloud`, no fallback/planner roles, no Claude/Gemini planner, `candidate_check: structured_only` | `false` in the 7 profiles with a claude block; `true` only in `overlays/claude-haiku-primary-arm.example.yaml` | `test_the_overlay_applies_to_each_committed_profile`; `test_every_tracked_profile_but_the_labelled_overlay_keeps_the_arm_off`, `test_no_tracked_non_example_profile_enables_the_arm`, `test_a_profile_without_the_arm_keys_is_refused`, role/cloud/mode/planner refusals | configurable |
| Authorizing decision | `primary_vlm_arm.authorizing_decision` | string in the registry, `[0-9]{1,6}` | `'412'` | `ARM_VALUE_ROWS` (411, 413, empty, `0412`, `decision-412`, Arabic digits, int, null) | configurable (value); registry `safety-bound` |
| Window ceiling | `primary_vlm_arm.max_window_calls` | `StrictInt`, `1 <= n <= registry ceiling` of the decision | 40 | 7 override; 0, -1, 41, 1000, `True`, 1.5, `"40"`, null refused; `test_the_window_may_be_smaller_than_the_decision_but_never_larger` | configurable; `{"412": 40}` safety-bound |
| Window id | `primary_vlm_arm.arm_id` | `[a-z0-9_-]{3,64}`; ledger: UNIQUE, one window per decision | `haiku-8gb-20261017` | override `haiku-other-arm`; refused: empty, short, upper case, space, `../`, NUL, 65 chars, int, null; `test_changing_the_arm_id_alone_grants_no_calls`, ledger identity tests | configurable |
| Arm repair | `primary_vlm_arm.repair_attempts` | `StrictInt` in {0, 1} (capability) ; job cap holds call + repair x attempts | 1 | override 0; 2, -1, 1.0, `True`, `"1"`, null refused; `test_the_job_cap_must_hold_the_call_its_repair_and_their_sdk_attempts` | configurable; 0/1 protocol-bound |
| Job manifest path | `primary_vlm_arm.job_manifest_path` | relative child of `configs/`, no `..`, no drive | `./configs/evaluation/haiku-arm-jobs.example.json` | override; refused: absolute, `..`, drive, `runs/`, bare name; missing file `ProjectPathError` | configurable |
| Job manifest digest | `primary_vlm_arm.job_manifest_sha256` | 64 lowercase hex; file bytes must match | digest of the example manifest | override `0`x64; refused bad hex/length; `test_a_tampered_manifest_refuses_composition`, `test_claude_arm_manifest.py` (45) | configurable; schema name `artifact-bound` |
| Local attempts / timeout | `merged_vlm.local_attempts`, `local_timeout_seconds` | both null exactly under the arm; both set otherwise | `null` in the overlay, unchanged elsewhere | `test_the_arm_refuses_local_attempt_settings`, `test_a_profile_without_the_arm_refuses_null_local_attempt_settings` | configurable |
| Candidate check | `merged_vlm.candidate_check` | `structured_only` under the arm | overlay | `test_the_arm_refuses_a_candidate_check_that_would_call_the_local_vlm` | configurable |
| Cloud permission | `policy.allow_cloud` | required true under the arm; request `allow_cloud` also checked per step | overlay | `test_the_arm_needs_the_cloud_policy`, service `claude_setup_refused` test | configurable |
| SDK retries | `claude.sdk_max_retries` (existing) | not counted in the window, weigh day/job caps | 0 | `test_sdk_attempts_are_not_calls_of_the_window_but_weigh_the_day_cap`; existing negative refusal | configurable |
| Day / key / job / API-error / USD caps | `claude.escalation.budget.*` (existing) | unchanged; arm meets them | 15 / 25 / 3 / 20 / USD guard | `test_a_refused_day_cap_leaves_the_window_unchanged`, `test_the_job_cap_still_binds_inside_the_window`; existing cap tests | configurable |
| Deadlines | `merged_vlm.escalation_timeout_seconds` (existing); stage = escalation + cleanup | unchanged | 8 GB overlay values | `test_the_stage_budget_has_no_local_share_under_the_arm`, `test_a_hanging_claude_call_ends_inside_the_stage...` | configurable |
| Ledger path, model, prices | `claude.ledger.path`, `model_id`, `approved_model_ids`, `usd.prices_usd_per_mtok` (existing) | unchanged | overlay | existing refusals; no new value | configurable |
| Role / trigger / failure-code names, mode names | `claude_settings.py`, `merged_vlm_service.py`, `claude_arm_manifest.py` | closed vocabularies | n/a | `test_the_names_of_the_new_role_and_label_are_the_documented_ones`, `test_the_modes_are_the_merged_step_modes` | protocol-bound |
| Ledger table names, manifest schema `r3-haiku-arm-manifest-v1`, manifest size bound (1 MiB), role-table cell shape | `claude_call_ledger.py`, `claude_arm_manifest.py`, `vlm_arm.py` | parser/artifact bounds | n/a | oversize and malformed tests | artifact-bound / protocol-bound |
| Arm labels `haiku_primary`, `default_route`, `unlabelled_legacy`; banner text | `vlm_arm.py` | closed vocabulary | n/a | `test_the_arm_vocabulary_is_closed...`, unknown label refusals in page and unblinder | protocol-bound |
| Test-only literals | `tests/unit/test_claude_arm_*.py` | n/a | n/a | n/a | test-only |

Defects: none retained. Retained-literal check on the changed path: no model, path, deadline, count or provider literal added to runtime logic besides the registry.

### Pre-mortem map (Gemini catalogue `.tmp/agy-work/haiku-arm-pm/REVIEW.md`)

Invariant stated first (see Steps). Every class is a tracked test:

| Item | Tests |
|---|---|
| 1.1 committed profile enables arm | `test_every_tracked_profile_but_the_labelled_overlay_keeps_the_arm_off`, `test_no_tracked_non_example_profile_enables_the_arm` |
| 1.2 no `allow_cloud` | `test_a_request_without_cloud_permission_is_refused_and_never_run_locally`, `test_the_arm_needs_the_cloud_policy` |
| 1.3 both roles | `test_the_arm_refuses_a_local_fallback_role_beside_it`, `test_a_claude_failure_ends_the_job_and_never_falls_back...` |
| 1.4 new `arm_id` / reset | `test_changing_the_arm_id_alone_grants_no_calls`, ledger identity tests, `test_a_renamed_window_is_refused_and_never_sent` (a deleted ledger file is a project-path/ownership matter, not testable in code) |
| 1.5 clock | `test_a_clock_that_jumps_changes_nothing_about_the_window` |
| 1.6 race | `test_concurrent_admission_at_the_last_slot_admits_exactly_one`, `test_concurrent_first_use_opens_one_window`, Hypothesis `test_admissions_never_exceed_the_ceiling...` |
| 1.7 SDK retry weight | `test_sdk_attempts_are_not_calls_of_the_window_but_weigh_the_day_cap` |
| 2.1 pooling | `test_two_arms_are_evaluated_apart_and_never_pooled`, `test_a_row_of_another_arm_never_joins_a_summary` |
| 2.2 unlabelled | `test_labelled_and_legacy_cases_stay_in_separate_sections`, `test_a_case_without_a_label_is_partitioned_as_legacy` |
| 2.3 label forging | Hypothesis `test_property_a_label_is_admitted_exactly_by_the_closed_pairing_table`, `test_a_haiku_job_authored_by_the_local_planner_is_a_conflict_and_fails_the_run`, `test_the_arm_label_settles_only_the_primary_role` |
| 3.1 ceiling | `test_forty_calls_are_admitted_and_the_forty_first_leaves_no_row`, `test_the_window_ends_the_arm_and_the_refused_call_is_never_sent`, service window test |
| 3.2 budget refusal | `test_a_refused_day_cap_leaves_the_window_unchanged`, service budget parameter |
| 3.3 timeout / api error | `test_a_failed_call_still_counts...`, `test_every_settled_state_but_cancelled_stays_charged_to_the_window`, hang and deadline service tests |
| 3.4 never local | parametrised failure modes + Hypothesis `test_no_number_of_failed_jobs_ever_reaches_the_local_vlm` |
| 4.1 required keys | `test_a_profile_without_the_arm_keys_is_refused` |
| 4.2 null local keys | the two `local_attempt` refusal tests |
| 4.3 primitives | `ARM_VALUE_ROWS` (bool, string, float, negative, NUL, traversal) |
| 5.1 sample honesty | Haiku exploratory notice + "no R-261 qualification is asserted" in the report test |
| 5.2 denominator | `test_a_failed_arm_job_stays_in_the_denominator` |
| PM: role-to-provider table | `test_the_haiku_section_prints_the_role_to_provider_table` and role-table refusal tests |

Disagreements with Gemini (PM answer kept): decision id `"412"`, not `"decision-412"`; no `max_window_calls <= 1000` source cap (decision 315); no `AssertionError` in `_local` (the branch returns before it; `_local` raises `ValueError` on null keys); one window per decision (second `arm_id` refused, not summed); no `merged_vlm.route` key (below); no `T1_PASS` token exists in the code, so the Haiku section states "no R-261 qualification is asserted" instead; the evidence tampering check is `arm_row_conflict` (planner attribution must be `claude_haiku` or `none`) rather than a new `EvidenceTamperingError`.

### Adjustments and consequences for the PM to read

1. **No `merged_vlm.route` key.** Step 0 listed one; the role switch is the route key (7 profile files changed instead of 33). "Every committed profile is `route: local_first`" means `merged_vlm_primary.enabled: false` plus a null window block.
2. **`candidate_check` must be `structured_only` under the arm**, so the M3c and enhancer VLM checks make no local call in the arm profile. This is a behaviour difference of the arm profile, not a silent default.
3. **Non-Haiku label is `default_route`**, not `qwen_local` (a profile may use Gemini or Claude planner routes). Qwen 2B evidence is `default_route` or `unlabelled_legacy` only. HTTP-mode runs do not hold the server profile and are `unlabelled_legacy`.
4. **A renamed window under the same decision** surfaces as `claude_ledger_refused` with `sent` true (conservative; nothing reaches the client). It is not a distinct code.
5. **The example manifest is a placeholder** (one job). The PM must run `register_arm_jobs.py` on the real plans, then put its path and digest in the local profile.
6. **Defect found and fixed by the new tests:** manifest mode `generation` vs the step's `generate`.

### Checks (each run once on the final bytes unless stated)

- Focused tests via `test_slot.py`, `-n 2`: new arm tests 272 passed; claude/merged_vlm/json_depth/requirement_runtime 2002 passed; e2e + label tooling + config + attribution 7368 passed (8 failures fixed, then 254 re-run passed); profiles/boundary/encoding 1127 passed (35 skipped); final delta run (arm tests + label tooling + config key effect + json depth) 538 passed.
- `ruff format --check`: `35 files already formatted`. `ruff check`: `All checks passed!`. `flake8`: clean. `mypy --platform win32` and `--platform linux`: `Success: no issues found in 370 source files` (both). `eol_check`: clean.
- Mutants on a scratch copy (9, all KILLED by the focused arm tests): M1 ceiling `>=`→`>`; M2 cancelled rows counted; M3 window identity unchecked; M4 `route.primary` branch off; M5 manifest check off; M6 primary role accepts a fallback label; M7 profile ceiling above the decision; M8 mixed arms joined; M9 differing role tables accepted.

### `not_run`

Full suite and Ubuntu CI (the push CI is canonical); Windows+Ubuntu dispatch; any live Claude call, key read, GPU, network; the real PM-registered manifest; a multi-process (not thread) race; Haiku plan quality, latency and USD cost; Hypothesis `explore` profile (default `ci` profile only).

### For the PM (PM-owned files, not edited by me)

- `tasks/DECISIONS_INDEX.md`: row 412 exists; add "PM reading pending user review: a strict repair counts toward the 40; SDK transport retries do not (code: `claude_arm_windows`, registry `AUTHORIZED_ARM_CEILINGS`)". A second window needs a new decision id and a registry edit.
- `tasks/STATUS.md`: R3-HAIKU-ARM implemented and self-checked with doubles; paid runs wait for the user's per-run go (decision 365); the 40 calls take at least three days under the day caps.
- `CLAUDE.md` = `AGENTS.md` carry the new decision-412 bullet (26,265 chars of 27,000); the "Documentation release" header was not bumped.

### Handoff

- **Current status:** implemented and self-checked with doubles; uncommitted in worktree `r3-haiku-arm` (branch `r3-haiku-arm-20261017`); the PM commits.
- **What was already done:** settings, ledger window, controller/client, manifest, primary route, service branch, config validation, runtime wiring, arm labels, driver/unblinder/label page/registration script, 7 profile edits + overlay + example manifest, 272 new tests, docs (note, index row, implementation-notes, CLAUDE.md = AGENTS.md), lint/type/mutant checks above.
- **What the next agent must do:** review the delta (Gemini first for high risk, decision 377); the PM registers the real jobs (`register_arm_jobs.py`), builds an untracked local profile from `dev.yaml` + `merged-concepts.example.yaml` + the arm overlay, and asks the user for the per-run go before any paid run; run the Ubuntu CI.
- **What must not be repeated:** a live Haiku call, key read, GPU or full-suite run from this worktree; relabelling Haiku results as Qwen 2B evidence; a second window under decision 412 without a new decision.

## Review (Sonnet)

Reviewer: Sonnet 5.5 (`claude-sonnet-5-5`), fresh, single pass (decision 112), diff `e53b80df..e6629bdf`, effort not stated by the brief. Read-only on code; probes and mutants ran on a scratch copy `.tmp/r3-review/` (removed afterwards). No full suite, GPU, network, key read, download or paid call.

**Verdict: RETURN.** Two P2 findings (one spend authorization, one evidence separation) block; four P3 are non-blocking. Everything else asked for in the brief is clean.

### Findings (most severe first)

| # | Sev | Where | Finding | Evidence |
|---|---|---|---|---|
| F1 | **P2** (spend, always blocks) | `claude_settings.py:218` (`_under(self.path, "runs")`), `claude_call_ledger.py:_admit_arm` | The 40-call window lives in one ledger file, not in the decision. `claude.ledger.path` is validated only as "somewhere under `runs/`", so the same overlay with another ledger path (or a deleted/new ledger file) opens a fresh window at 0 and admits 40 more calls. | `reproduced` |
| F2 | **P2** (evidence separation) | `scripts/r3_e2e/generate_label_page.py:1557-1573`, `unblind_e2e_results.py:~962` (`set(partitions) <= {ARM_UNLABELLED}` branch), `scripts/r3_e2e/README.md:62` | The run's arm label never reaches the blind manifest by code. `hidden_arm_identity.vlm_arm` / `vlm_roles` are hand-copied into the manifest (nothing reads `vlm-arm.json` or the rows' `vlm_arm`), and the field is documented as "optional metadata". A Haiku run whose manifest omits it is partitioned `unlabelled_legacy`; when every case is unlabelled the unblinder takes the old branch (one top-level `metrics`, no arm banner, no role table), i.e. a Haiku result is reported as ordinary Qwen-era evidence, the exact outcome decision 412 forbids. A hand-written label can equally be wrong. | `reproduced` |
| F3 | P3 | `planner_attribution.py:66-115` | Sibling-vocabulary miss (same class as the `generation`/`generate` bug): `LEDGER_CAUSE_TABLE` has `escalation_budget_exhausted` and `escalation_usd_budget_exhausted` but not `escalation_arm_window_exhausted`, so a window-exhausted arm job gets `untrusted_cause = unclassified` instead of `prompt_or_system`. No test enumerates `PlannerEscalationFailureCode` against the table. | `reproduced` |
| F4 | P3 | `CLAUDE.md:89-90` = `AGENTS.md` | The VLM bullet still says "The only cloud VLM paths are the ... escalation (236) and ... count route (316)"; the new bullet adds a third path, so the file contradicts itself. The bullet also states "a repair counts" as a rule although it is a PM reading pending user review. Files are byte-identical (`cmp` clean), 26,265 of 27,000 chars. | `reproduced` (read) |
| F5 | P3 | `vlm_arm.py:109-122`, `run_generation_e2e.py:_summary` | The row label comes from the profile, not from the accepted reply's route (Step 0 said route; the report's "Adjustments" does not list this). `arm_row_conflict` passes a row with no `planner_attribution`, and a conflict only turns the run's exit code to 1; the row stays in the Haiku section and the unblinder never reads `vlm_arm_conflict`. Structurally a local reply cannot exist under the arm (`_local` is unreachable, mutant C killed), so this is defence in depth, not a live hole. | `reasoned` |
| F6 | P3 | `claude_settings.py:~114` (`AUTHORIZED_ARM_CEILINGS`), `merged_vlm_service.py:_escalate` | (a) The registry is a plain `dict` typed `Final[Mapping]`: `Final` forbids rebinding, not item assignment; a `MappingProxyType` would make "single registry literal" true at runtime. (b) The arm's first call is recorded as `PlannerAttemptKind.FALLBACK`, so attribution sequences read `escalation:fallback:...` for a primary call (cosmetic; the trigger field is right). (c) The role-to-provider table lists three roles (`merged_vlm`, `verification`, `count`); other local VLM roles of the 8 GB pipeline are not enumerated or checked for completeness, so "only the merged call moved" rests on the profile, not on the table (not verified which are active). (d) `run_generation_e2e.py` is the only driver that stamps the arm; `r3_a0/*`, `wp10`, `wp13` run the same runtime unlabelled at artifact level (their attempts still carry `primary_vlm_route`). | `reasoned` |

### F1 detail (probe and fix)

- Probe (scratch `tests/unit/test_review_probe.py::test_probe_other_ledger_path_gives_a_fresh_window`, passed): ledger A at the default path, 40 admissions then `ClaudeArmWindowExhaustedError`; ledger B = same settings with `path="./runs/claude-provider/other-ledger.sqlite3"`, 40 more admissions succeed; `window_used` is 40 on each, 80 calls in total. Decision 412 grants 40.
- Observed vs expected: the brief and Step 0 U3 say a renamed `arm_id` and a reset ledger must not grant calls; `arm_id` and day changes are closed, the ledger file is not. The Report names it only inside the pre-mortem table ("a project-path/ownership matter, not testable in code"), not among the PM-visible consequences.
- Impact: any profile edit (or deleting `runs/claude-provider/call-ledger.sqlite3`) silently doubles the paid window; the day and USD caps live in the same file and reset with it.
- Minimal fix: (1) when the arm is declared, require `claude.ledger.path` to equal a path held beside the ceiling in the source registry (safety-bound, e.g. `AUTHORIZED_ARM_CEILINGS["412"] = (40, "runs/claude-provider/call-ledger.sqlite3")`), with a refusal test for another path; (2) the runner refuses to open a window when the ledger file did not exist at start but an earlier arm run directory (or `vlm-arm.json`) exists, or prints `arm_window_used` in the summary and the PM compares across runs (already read by the counter). A deleted file stays a process risk and should be named as such in the report and note. If the PM prefers to accept this as a named residual, it needs a user line in `STATUS.md`; I did not treat that as mine to decide.

### F2 detail (probe and fix)

- Probe (scratch `test_probe_unlabelled_manifest_is_one_legacy_partition`, passed): cases with `hidden_arm_identity: {}` or none partition to `{unlabelled_legacy}`; `unblind_and_evaluate` then takes the legacy branch and writes the original report without any arm text. `grep` over `src` and `scripts` finds no reader of `vlm-arm.json` outside the run driver.
- Impact: the pre-registered, user-judged Haiku run is reported as a plain R-261 report if one hand-written field is missing; this is the pooling/mislabel risk the brief calls out ("a label cannot be lost").
- Minimal fix: `generate_label_page.py` takes the run's `run-summary.json`/`vlm-arm.json` (`--run-summary`), fills `hidden_arm_identity.vlm_arm`/`vlm_roles` per case from it and refuses a manifest whose hand-written value differs or is absent when the run is labelled; plus a refusal test (labelled run, unlabelled manifest). Optionally the unblinder refuses a mixed `unlabelled_legacy` + labelled set unless explicitly asked.

### Coverage table

| Dimension (brief) | Result |
|---|---|
| No committed profile can enable the arm | Clean. Only `overlays/claude-haiku-primary-arm.example.yaml` (no `schema_version`, never loaded alone) has `merged_vlm_primary: enabled: true`; 7 profiles `false` + null window; tests `test_every_tracked_profile_but_the_labelled_overlay_keeps_the_arm_off`, `test_no_tracked_non_example_profile_enables_the_arm`. |
| Window keyed on `"412"`, registry literal | Clean in the ledger: `claude_arm_windows` PK = decision, `arm_id` UNIQUE, ceiling immutable, second `arm_id` or changed ceiling refused (`ClaudeLedgerError`), `ClaudeArmAdmission` re-checks the registry. Registry is mutable at runtime (F6a). |
| Checked inside the reservation transaction; two processes | Clean. `_admit_arm` runs in `reserve_escalation` under `BEGIN IMMEDIATE` (`claude_call_ledger.py:395`); the count and the insert share it. Threaded test uses 6 separate connections; a multi-process test is `not_run` (same SQLite file lock, not a gap I could name). |
| Repair counts, SDK retries do not, retries weigh day/job caps | Clean. One reservation row = one window call; `attempts` weigh `_WEIGHT` as before; repair has its own call id; resumed `.rN` ids are new rows and count. |
| Renamed `arm_id`, clock, day boundary | Clean (no time clause; `test_a_clock_that_jumps...`). |
| New or reset ledger file | **F1.** |
| `allow_cloud`, policy gates, job outside the manifest | Clean. Profile requires `allow_cloud`, `merged_vlm.mode on`, no Claude/Gemini planner; `_primary` refuses a step without cloud permission or outside the manifest before `_escalate` and the ledger; the refusal carries `primary_vlm_route` and a closed code. Manifest digest-pinned, bound to the decision, at most `max_window_calls` jobs. |
| M4 role and arm on one job | Clean. Profile validator refuses `merged_vlm`/`planner`/`prompt_enhancement` roles beside the arm; `per_request`/`window_route` are never true for the arm role; `record_local` is a no-op. |
| Label from the accepted route | Partly: run rows are stamped from the profile with a planner-attribution cross-check (F5); the service-level label is route-bound (`check_escalation_label`, `MergedEscalation`, CR6 table). Blind-manifest hand-off **F2**. |
| Unblinder never pools; legacy rows | Clean when labels are present (no top-level `metrics`, per-arm sections, banner, exploratory notice, role table); legacy-only branch is the F2 gap. |
| Resume, cache, re-plan | Clean in the run driver (run directories are create-only, `exist_ok=False`; merged state is never restored on resume, so no second VLM call; `.rN` ids counted). |
| Role-to-provider table | Present and validated (identical within an arm); completeness not enforced (F6c). |
| Fail closed (ceiling, budget, timeout, unusable reply) | Clean. `_outcome` returns `merged_review_ledger` (untrusted) when a plan is required and none was accepted; generation caps the job (`CAP_ENHANCEMENT_UNAVAILABLE`); no `_local`, `window_route` or `record_local` on the primary route; the budget/ledger/timeout codes are closed. A not-sent repair keeps the first reply's code. |
| Deviations from Step 0 | `merged_vlm.route` absent: sound (role switch + window block validated both ways, local keys null exactly when on). `candidate_check: structured_only`: sound and conservative (a rewrite the structured ledger cannot cover is refused, not passed); it makes the arm's pipeline not identical to the default 8 GB one, which the report states. `default_route` label: sound. Renamed window counted as sent: sound (conservative). |
| `generation` vs `generate` sweep | Mode names agree across manifest, register script and `MergedMode`; registration test ties the digest to the step's envelope. One sibling miss: **F3**. Trigger Literals that matter to the merged step (`EscalationTrigger`, `PlannerAttemptEvidence`, `bind_merged_plan`, ledger CR6 table) all gained the label; the other `Literal["per_request","failure_rate_window"]` sites belong to planner/verification/enhancer roles the arm cannot reach. |
| Tests | 272 new; mutants and Hypothesis below. |
| Configuration audit (decision 315) | Clean. Every user value is a validated profile key with an override and a refusal test; the only source constants are the registry (safety-bound), the vocabularies (protocol-bound), the manifest size (artifact-bound). F1 is about the registry not binding the ledger location, not an unclassified literal. |
| Docs, CLAUDE.md = AGENTS.md | `cmp` identical; budget respected; wording **F4**. Note and implementation-notes entries match the code. |

### Checks I ran (each once)

- Hypothesis `--hypothesis-profile=explore` (2000 examples) on `test_claude_arm_ledger.py`, `_labels.py`, `_manifest.py`, `_config.py` (`-k "property or admissions or hypothesis or label or manifest"`), `-n 2` through `test_slot`: 95 passed, no failure.
- Mutants on the scratch copy, all KILLED by the focused arm tests: E primary role accepted without a window (`reserve_escalation` guard), B `api_error`/`no_response` rows not counted in the window, D `ClaudeArmAdmission` ceiling above the registry, C `arm_row_conflict` accepts `local`/`mixed` planners. Runner `.tmp/r3-review/mutate.py` (removed with the scratch).
- Probes: F1 and F2 above (2 passed); `classify_ledger_failure_cause` for F3: `unclassified`, `prompt_or_system`, `prompt_or_system`.
- `not_run`: full suite, Ubuntu CI, multi-process race, ruff/mypy rerun (the author's single run stands, nothing in my probes touched tracked code).

### Fix list for the implementer (one attempt)

1. F1: bind the arm's ledger location in the registry and refuse another `claude.ledger.path` under the arm; add the refusal test and name the deleted-file residual in the report and note.
2. F2: derive `hidden_arm_identity.vlm_arm`/`vlm_roles` from the run's `vlm-arm.json`/summary in `generate_label_page.py`, refuse a labelled run with an unlabelled or different manifest, test it through the unblinder.
3. Optional P3: F3 table row and an enumeration test; F4 wording in CLAUDE.md = AGENTS.md; F6a `MappingProxyType`.

## Fix round 1 report

Fresh implementer, Sonnet 5.5 (effort not stated by the brief). Requirements R-258, R-261; decisions 112, 130, 315, 365, 412. No paid call, key read, GPU, network, download or full suite.

### Findings

| # | Bug class | Fix | Tests | Sweep | Result |
|---|---|---|---|---|---|
| F1 P2 | A second place to count one grant (another ledger path = another empty window) | `AUTHORIZED_ARM_WINDOWS` (immutable) carries the ceiling and the pinned `ledger_path`; `ClaudeSettings.coherent_profile` refuses any other `claude.ledger.path` under the arm; `ClaudeCallLedger._require_pinned_ledger` also requires the file really opened to be that path under the root (links, junctions, spelling); a witness file `<ledger>.arm-412.witness` (decision, arm_id, ledger instance id, admitted count; written inside the reservation transaction, size-bounded, checked at admission) refuses a deleted or older-copy ledger | `test_claude_arm_ledger.py` (pin, spelling, trailing dot/space, redirected directory incl. Windows junction, opened-file pin, witness: ahead, tampered, oversized, unreadable, deleted ledger, restored copy), `test_claude_arm_config.py` (override of the pinned path refused, both `ClaudeSettings` and `RuntimeSettings`) | Fresh-window routes swept: other path spelling, case, `./`, `..`, trailing dot/space, link/junction directory, new `arm_id`, renamed window, deleted ledger, restored older ledger, second profile | fixed |
| F2 P2 | Evidence label supplied by hand instead of derived from the run | `vlm_arm.run_arm_identity` reads the run's `vlm-arm.json` and `run-summary.json` (depth-bounded); `bound_identity` fills or verifies `vlm_arm` and `vlm_roles`; `generate_label_page.py` binds every case to its run via `hidden_arm_identity.run_directory`; `unblind_e2e_results.verify_arm_bindings` re-reads the run before integrity checks and refuses a missing, contradicting, run-less or label-less key (never the single-report branch for a run with an arm file); `run_generation_e2e._run_http` and the runners `planner_only`, `edit_capacity`, `wp10_vlm_live_requalification`, `wp13_qwen_live` stamp `vlm_arm` | `test_claude_arm_report.py`, `test_claude_arm_labels.py`, `test_r3_e2e_{generation,edit}_driver.py`, `test_wp13_qwen_live.py` (stamp asserted) | Every producer of a case identity and every runner that can run the arm; key with the label dropped; key naming another run | fixed |
| F3 P3 | A closed code missing from a table | `escalation_arm_window_exhausted` row in `LEDGER_CAUSE_TABLE` (system cause) | `test_haiku_escalation.py::test_every_possible_attempt_reason_is_in_the_table_or_explicitly_unclassified`: the outcome for each closed code now comes from `escalation_failure_code_matches_outcome`, so no hand-kept list can omit a new code | Every `PlannerEscalationFailureCode` against the table, the matcher and the merged-escalation map | fixed (the old test had hard-coded the two budget codes and failed on the new one) |
| F4 P3 | Rule text lists fewer paths than the code has | CLAUDE.md section 10 lists the labelled Haiku escalation, the `claude` count route and the Haiku primary arm; AGENTS.md is a byte-identical copy | `cmp CLAUDE.md AGENTS.md` identical, 26,350 characters (budget file unchanged) | Both files | fixed |
| F5 P3 | Label read from configuration instead of the accepted reply | `row_arm_label` derives the row label from the planner attribution (only the arm route writes the `escalation:normal:*` attempt); conflicts are `planner_not_claude`, `route_not_primary`, `route_is_primary`; a malformed attribution fails closed | `test_claude_arm_labels.py` | Failed job, local, mixed, fallback and malformed rows | fixed |
| F6 P3 | Mutable registry, first arm call recorded as FALLBACK, short role table | `MappingProxyType` registries; the first arm call and the setup refusal are `PlannerAttemptKind.NORMAL` and `PlannerAttemptEvidence` admits NORMAL/REPAIR only for `primary_vlm_route`; the role table lists six roles (`merged_vlm`, `verification`, `count`, `placement`, `candidate_check`, `diagnostic`) | `test_claude_arm_service.py`, `test_claude_arm_labels.py`, `test_claude_arm_config.py` | Every call site of `PlannerAttemptKind` | fixed |

Gemini P3s: F-01 documentation header version bump is left to the PM (PM-owned). F-02 placeholder manifest is the PM's `register_arm_jobs.py` step, not an implementer artifact. F-03 `sent=True` on a renamed-window ledger error is the documented conservative invariant (a call that may have left is counted). No code change for these three.

### Checks (once, on the final bytes unless noted)

- Focused set, 26 pattern groups (claude, merged_vlm, planner, requirement_ledger, r3, label tooling, wp10, wp13, json depth, config gates, haiku escalation, vlm selection): first run 10,932 passed, 11 skipped, 7 failed. The 7 were my own fallout and are fixed: the wp13 settings double lacked the attributes `vlm_arm_from_settings` reads (6 cases) and the haiku sweep test (1). Re-run of those and wp10, r3_a0: 231 passed; after the final format, 91 passed.
- `ruff format --check` (20 changed files, after `ruff format` on four): `20 files already formatted`; `test_haiku_escalation.py` and `test_wp13_qwen_live.py` after their last edit: `2 files already formatted`. `ruff check`: `All checks passed!`.
- flake8: two E402 in `scripts/r3_a0/edit_capacity.py:37` and `planner_only.py:30` (the `sys.path` insert before an import); both lines are outside my diff and predate it. Everything else clean.
- mypy (project config): win32 `Success: no issues found in 370 source files`; linux `Success: no issues found in 370 source files`.
- Mutants (scratch copy, focused tests, 2 workers), all killed: M1 pin check on the opened file, M2 witness behind-count comparison, M3 witness instance id, M4 `bound_identity` contradiction, M5 `bound_identity` omitted claim, M6 unblinder label without run, M7 row-label primary-route detection.

### not_run

Full suite and Ubuntu CI; multi-process admission race; live calls; Hypothesis `explore` profile; the 8 skipped real-child tests in `test_r3_precision_a2_fix1.py` (the checkout lacks the integrated source and venv in one root).

### Audit delta

| Item | Class | Evidence |
|---|---|---|
| `AUTHORIZED_ARM_WINDOWS[...].ledger_path` (`runs/claude-provider/call-ledger.sqlite3`) | safety-bound (a spend cap cannot depend on where it is counted) | pin and override-refusal tests; every committed profile uses it |
| `claude.ledger.path` under the arm | configurable, constrained to the pin | override and refusal tests |
| `_MAX_WITNESS_BYTES` = 4096 | artifact-bound | oversized-witness test; depth-inventory row |
| `hidden_arm_identity.run_directory` | new optional manifest field, validated for containment | report tests |
| `_MAX_ROLE_ROWS` = 12 | protocol-bound parser limit | labels tests |
| Role table (six rows) and runner stamps | derived by code from the settings | service, labels and wp13 tests |

### Residuals

- Ledger and witness deleted together cannot be detected; the caps then restart for that project root.
- Another project root has its own ledger and window.
- The day and USD caps reset with the ledger.
- A key hand-edited to carry neither a label nor a `run_directory` reads as legacy; the generator sets both by code, so only a hand-edited key has that gap.
- A witness one ahead after a failed commit refuses further calls (fail closed).

### Handoff

- **Current status:** fix round 1 complete, uncommitted in the worktree (the PM commits). Scratch removed; no process left running.
- **What was already done:** all findings above, tests, lint, types, mutants, docs (note, implementation-notes, scripts README, overlay comment, CLAUDE.md = AGENTS.md).
- **What the next agent must do:** review only the delta (each finding fixed, no regression on the changed lines); the PM keeps the document header bump and the manifest registration.
- **What must not be repeated:** the ruff, mypy and focused runs on these bytes; the seven mutants; re-deriving the residuals.

## Fix round 1 delta review (Sonnet)

Reviewer: Sonnet 5.5 (`claude-sonnet-5-5`), fresh, delta only (`147b1d2a..ef27b145`, decision 112 step 4; effort not stated by the brief). Step 0 (read-only role): unknowns none; plan = read the F1/F2 code, probe the pin, witness and label binding on a scratch copy, three mutants, no code edits. Read `## Review (Sonnet)`, `## Fix round 1 report` and the Gemini review. Probes and mutants ran on a scratch copy (removed afterwards, no link left); no full suite, GPU, network, key read or paid call.

**Verdict: READY.** No P0 to P2 defect in the delta. Three P3 notes, none blocking.

### Findings

| # | Sev | Where | Probe | Observed vs expected | Minimal fix |
|---|---|---|---|---|---|
| D1 | P3 (residual, evidence) | `unblind_e2e_results.py:verify_arm_bindings` (iterates only the key's `hidden_arm_identity` entries) | Labelled run, key edited after generation: `hidden_arm_identity` removed, or every case set to `{}`, then `unblind_and_evaluate` | Observed: no refusal, legacy single-report branch, no Haiku banner. Expected by decision 412: a labelled run is never the plain report. This is the Fix round 1 residual "key hand-edited to carry neither"; wholesale removal is the same class. A generator-written key always has both fields, so only a hand edit reaches it. `reproduced` | The generator writes a marker (for example `arm_binding: 1`) into the key; the unblinder then requires every `case_order` entry to have an identity with a label or `run_directory`. Old keys have no marker and stay legacy. |
| D2 | P3 (residual, evidence) | `generate_label_page.py:bind_run_identity` | Reasoned: images outside any run folder plus a hand-written `run_directory` of another run that has a row with the same `case_id` | The label is read from the named run, so a wrong pointer gives that run's label. The enclosing-run check refuses it only when the images sit inside a run that recorded an arm (mutant C shows that check is tested). `reasoned`, not probed end to end | None if label manifests are built from images inside the run folder (say so in the README); otherwise also compare a hash of the case images with the run's rows. |
| D3 | P3 (docs) | `claude_call_ledger.py:_check_arm_witness`, note line 24 | Witness one ahead after a failed commit (probe `test_failed_commit_leaves_witness_ahead...`, passed) | Fails closed as designed and as the report says, but neither the note nor this file says how the PM recovers (delete the witness file; the ledger stays the authority). | One sentence in the note. |

### What I checked, by finding

- **F1 (spend): fixed.**
  - The pin is in `AUTHORIZED_ARM_WINDOWS` (a `MappingProxyType` of a frozen dataclass; item assignment raises `TypeError`, tested). Two layers: `ClaudeSettings.coherent_profile` refuses any other `claude.ledger.path` once the arm is declared, and `_require_pinned_ledger` requires the opened file (`self._path`, resolved and containment-checked at open) to equal `root/<pinned>`.
  - Probes, all passed: `Runs/...`, `RUNS/CLAUDE-PROVIDER/...`, a `..` segment, trailing dot, trailing space, `::$DATA` and another file name are refused (config and ledger); `runs\claude-provider\...` and `./runs/...` are the same file and share the window; a directory swapped for a Windows junction after the ledger was built is refused with nothing written in the target; a ledger deleted after 5 admissions is refused under the same and under a new `arm_id`. One non-defect: a trailing `/` normalises onto the pinned path (same file, no second window).
  - Witness: written inside the reservation transaction, after the insert, atomic via `os.replace`. A write failure rolls the reservation back (witness replaced by a directory, and the `.tmp` name blocked by a directory: both refuse with arm rows unchanged, then recover once cleared). A commit failure leaves the witness one ahead and the next call refuses with no extra row (probe passed). The witness check and write share the `BEGIN IMMEDIATE` lock, so two ledger objects on the same file (the second-process case) share one window and one counter: 6 admissions across two objects, 40 in total, the 41st refused on both. A multi-process race is `not_run` (same SQLite lock, no gap named).
  - Residuals are truthful: ledger and witness deleted together, another project root, and the day and USD caps resetting with the ledger cannot be closed in code (any file in the root can be deleted; a second root has its own `runs/`). No cheap code closure exists; D3 only asks for a recovery sentence.
- **F2 (evidence): fixed except D1, D2.**
  - Label and role table come from `vlm-arm.json` plus `run-summary.json` by code. Refused (tracked tests, read, plus my probes): a contradicting hand label, a label with no run record, images inside a labelled run without naming it, another run named for them, a summary that names an arm without the arm file, an arm file without a matching summary and row, a key that dropped the label of a run that recorded one. `run_directory` with `..` resolves inside the root and is accepted only if it is a real run; an absolute path outside the root is refused.
  - Runners: `run_generation_e2e` (three call sites, including the HTTP path), `r3_a0/planner_only`, `r3_a0/edit_capacity`, `wp10` and `wp13` stamp the arm; a grep of `scripts` for `MergedVlm|merged_vlm|requirement_audit_runtime_from_settings` finds no other runner.
  - `PlannerAttemptEvidence`: NORMAL and REPAIR only with `primary_vlm_route`; FALLBACK and REPAIR for every other trigger; the opposite pairing is rejected both ways (tracked test, read). The `escalation:normal:` sequence entry is written only for that pairing, so `row_arm_label` cannot take an escalation call for an arm call; the service picks the kind from `trigger`, which the route fixes.
- **F3 to F6: fixed.** `escalation_arm_window_exhausted` is in `LEDGER_CAUSE_TABLE` and the enumeration test derives codes from the enum. `CLAUDE.md` and `AGENTS.md` are `cmp` identical, 26,350 of 27,000 characters; the VLM bullet lists three paths and "a repair counts" is marked pending user review. The row label comes from the planner attribution with conflict codes. Both registries are mapping proxies. The role table has six rows (`vlm_arm_from_settings`).
- **Gemini P3s left unchanged:** F-01 (header bump) and F-02 (placeholder manifest) are PM-owned steps; F-03 (`sent=True` on a ledger refusal) is the conservative count invariant. Reasons sound.
- **flake8 E402** in `scripts/r3_a0/edit_capacity.py:37` and `planner_only.py:30`: the `from common import ...` lines are byte-identical at `147b1d2a` (`git blame` shows `91981cfc8`, outside the delta). They predate it.

### Checks I ran (each once)

- Probe file (scratch, 20 cases) through `test_slot`: 19 passed; the one failure was my own over-strict assertion on a trailing `/` (not a defect, above). F2 prints: `PROBE_REPORT_HAS_BANNER False` and `PROBE_EMPTIED_HAS_BANNER False` (D1); `..` run directory accepted, outside-root refused.
- Mutants on the scratch copy, focused tests, `-n 2`, all KILLED: A witness write removed (`test_the_witness_records_every_admission_beside_the_ledger`, `test_a_missing_witness_is_rebuilt...`); B pin comparison made case-insensitive (`test_a_ledger_at_another_path_cannot_open_a_window...[Call-Ledger]`); C `enclosing_run_directory` never finds a run (`test_a_manifest_may_not_omit_the_run_of_images_that_sit_inside_it`).
- `not_run`: full suite, Ubuntu CI, multi-process race, Hypothesis `explore`, ruff and mypy (the author's single run stands; I changed no tracked file).

### Handoff

- **Current status:** READY; the worktree is unchanged by this review except this section; scratch removed, nothing left running.
- **What was already done:** delta review of F1 to F6, the Gemini P3s, E402 provenance.
- **What the next agent must do:** the PM commits, bumps the document header and registers the manifest; D1 to D3 are optional later work.
- **What must not be repeated:** the probes and mutants above.
