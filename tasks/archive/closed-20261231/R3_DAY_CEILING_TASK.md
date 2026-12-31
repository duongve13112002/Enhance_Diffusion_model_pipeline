> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R3-DAY-CEILING + G2 budget clamps

## Task brief

- **Task name:** R3-DAY-CEILING + G2 budget clamps (decision 312c, requirement R-254; attempt 2 = user decision 314(1) "1 ok", N088 group G2; related R-093, decisions 236/296a).
- **Responsible role:** implementer `sonnet-day-ceiling`.
- **Task difficulty and assigned model:** medium, budget guard (spend authorization) - Claude Code CLI worker, Claude Sonnet 5.5 (`sonnet-implementer-high` profile). Review: Opus + Gemini.
- **Reasoning effort and reason:** high; a spend guard must stay fail-closed.
- **Preloaded skills:** none.
- **Objective:**
  - Attempt 1 (committed as 73582941): the user's words (2026-10-14) "làm config giới hạn ngày luôn"; "tui nghĩ hằng số này dc config thì ok nha nhưng 25 thì ok". The per-key rolling-24 h limit (source constant `CLAUDE_ESCALATION_DAY_CEILING = 25`) became the required profile value `claude.escalation.budget.max_calls_per_key_per_day` (25 in six profiles). The PM confirmed that no sanity bound is wanted.
  - Attempt 2 (decision 314(1)): the same pattern for the N088 group G2 budget clamps. Source `le=` clamps and hidden numbers become required, validated profile values holding TODAY's numbers; no behaviour change. Real wire, parser and ledger-schema limits stay and are classified `protocol-bound`. Fixed by decision 314(3): Claude `sdk_max_retries: Literal[0]`, `max_attempts_per_call: Literal[1]`.
- **Current status:** attempt 4 (F7 fix, last review round; attempt 3 was the first fix round plus user decision 322) implemented and self-reviewed; PM verification pending. Branch `r3-day-ceiling-20261014`, worktree `.tmp/worktrees/r3-day-ceiling`. Nothing committed in attempt 3 (PM commits).
- **What was already done:** attempts 1-2 (committed); attempt 3 and the attempt 4 F7 class sweep as in the report below.
- **Acceptance per G2 item:** refusal tests (missing field, out of range), a non-default override test, profiles updated, `configs/README.md` and owning docs, audit rows here, R-254 row widened, targeted mutants (3-10), ruff/flake8/mypy clean on changed source.
- **Constraints:** no provider/network calls, no paid calls, no GPU; never read `.secrets/`; tests use temp ledgers; no git writes; ignored `*.local.yaml` are not edited.
- **What must not be repeated:** do not restore a source ceiling constant, do not change the USD guard or the Claude retry literals (314(3)), do not re-research decision 296a.

### Research required before code

None external: project-owned settings, ledger and pipeline code. Read each clamp site and its consumers; record file:line evidence (table below).

### Configuration impact

Required profile fields added or de-clamped (details in the audit): `claude.escalation.budget.max_calls_per_key_per_day`; `claude.ledger.escalation_window_seconds`; `editor.gemini.max_calls_per_run` (required, no default); `requirement_planner.gemini_reference_evidence_logical_call_limit`; `count_reseed.max_seed_draws`; attempt 3: `correction.cloud_budget.max_planner_logical_calls` and `max_editor_logical_calls` become required `StrictInt ge=1` (fields already present, value 1). Source `le=` clamps removed from Claude job/success/error ceilings, VLM diagnostic `max_paid_calls`, the planner limit, count reseed rounds/candidates and WP8 deadline/slowdown. Gemini ledger role limits are keyword-only with no default.

## Completion report

**Attempt 1 (commit 73582941) and attempt 2 (commit fa11ddce):** the per-key day ceiling and the N088 G2 clamps became required profile values (details in those commits). Attempt 3 is the review fix round below (review `R3_DAY_CEILING_REVIEW_CLAUDE.md`; Gemini review ACCEPT).

**Result (attempt 3), per finding:**

- **F1 (P2):** `GEMINI_CALL_LIMIT_SANITY_BOUND = 1000` is gone. `GEMINI_CALL_LIMIT_STORAGE_BOUND = 2**63 - 1` (the SQLite signed 64-bit range of the bound parameter) is the only upper limit of `max_calls_per_run`, the planner limit, the reference-evidence limit, `vlm_diagnostic.max_paid_calls`, the ledger constructor and the smoke/report schemas. Class sweep: `GEMINI_CALL_BUDGET_SANITY_BOUND` in `generation_registry.py` is now `GEMINI_CALL_BUDGET_STORAGE_BOUND`, so the generator `max_calls_per_job` and `max_calls_total` also lose the 1000 cap (reported to the PM). `PRODUCT_N_SANITY_BOUND` is the request-parser index space and was not touched. The old 1001-refusal tests became 5000 / bound override tests plus a refusal at bound + 1.
- **F2 / decision 322:** `max_planner_logical_calls` and `max_editor_logical_calls` are required `StrictInt ge=1` with no source cap; all 11 committed profiles keep 1. Inspection: the planner fallback has no consumer beyond the runtime-settings validation, and each editor route (Gemini, Images Edit) reserves and sends one logical call per candidate with no multi-call loop, so N > 1 cannot be honestly consumed in this attempt. BOTH routes and both settings objects therefore refuse N > 1 with the named `CloudLogicalCallCapabilityError` (`contracts.py::require_supported_cloud_logical_calls`, `CLOUD_LOGICAL_CALLS_SUPPORTED = 1`); nothing fakes consumption. R-254 is reworded (sources 296a, 312c, 314, 322) and marked "PM decision pending user review" for the refusal above 1.
- **F3:** docs updated once: N067 rows 1.16, 3.24, 9.2, 9.3, 9.5; N069 `ledger.max_successful_calls`; `configs/README.md` (storage bound, "per window" line, `window_jobs`/`cooldown_jobs`, cloud counts, `repair_attempts`); R-254.
- **F4:** local-profile key list below (the PM edits ignored files).
- **F5:** `test_diagnostic_report_refuses_usage_above_its_own_budget` (mutant C3 killed).
- **F6:** window and `max_seed_draws` classification comments corrected; "per window" README line added.
- **Residual clamps:** `window_jobs` and `cooldown_jobs` `le=100` replaced by the storage range (semantic lower bounds kept: a rate needs at least two jobs). `repair_attempts le=1` kept (capability-bound, comment). `max_safe_transport_attempts` untouched (R3-POLICY-CHOICES phase 2).

**Ledger/hash statement:** unchanged from attempt 2 (`escalation_window_seconds` is excluded from the Claude budget hash; Gemini role limits are not hash-bound). Attempt 3 adds no profile key beyond those below.

**Changes (attempt 3):** source `gemini_call_ledger.py`, `config.py`, `claude_settings.py`, `contracts.py`, `correction_runtime.py`, `candidate_coordinator.py`, `gemini_correction_route.py`, `openai_images_correction_route.py`, `generation_registry.py`, `gemini_smoke.py`, `gemini_reference_smoke.py`; 13 test files; docs as in F3.

**Checks (all through `tools/agent-workflow/test_slot.py`, `-n 2`):**

- Touched test files (13): 1453 passed, 1 skipped (directory symlinks unavailable on this host).
- Related set (generation_registry, claude_config, claude_call_ledger, requirement_runtime, generation_count_reseed, wp8_contracts, wp9_diagnostic_script, haiku_escalation, correction_composition): 562 passed.
- `ruff format`, `ruff check` (incl. isort) and flake8 clean; mypy win32 and linux "no issues" on the 11 changed source files.
- Attempt 2 note stands: about 13 of its focused runs bypassed the limiter. Attempt 3 used only the limiter.

**Mutants (scratch copy, cwd = scratch, focused tests, limiter):** 8 run, 8 killed. C1 storage bound lowered to 1000; C2 upper bound removed; C3 smoke `used_after > budget_max` check removed (F5); C4 `window_jobs le=100`; C5 capability threshold `> 2`; C6 planner count `ge=0`; C7 Gemini route refusal removed; C8 Images Edit route refusal swallowed.

**Not run:** full suite and CI (CI is canonical), live or paid calls, GPU, Linux pytest (mypy linux only), Hypothesis `explore` profile.

**Open points for the PM:**

1. Ignored `*.local.yaml` in the main checkout `configs/` (none in the worktree). Required new keys:
   - 12 files need BOTH `claude.ledger.escalation_window_seconds: 86400` and `claude.escalation.budget.max_calls_per_key_per_day: 25`: `claude-vlm.local.yaml`; `evaluation/r3-e2e-knowledge-profile.local.yaml`; `evaluation/r3-gen-8gb-e2e-correction.local.yaml`; `evaluation/r3-gen-8gb-e2e-gemini.g3.local.yaml`; `evaluation/r3-gen-8gb-e2e-gemini.local.yaml`; `evaluation/r3-gen-8gb-e2e-reference.local.yaml`; `evaluation/r3-gen-8gb-e2e.local.yaml`; `evaluation/r3-gen-8gb.local.yaml`; `evaluation/zz-2bdec-v1-think`, `v2-cap768`, `v3-reppen`, `v4-temp` `.local.yaml`.
   - The 134 files with a `requirement_planner` block need `requirement_planner.gemini_reference_evidence_logical_call_limit: 6` (regenerate the list with a YAML scan).
   - Decision 322 adds no new key (the two count fields already exist with value 1).
2. Generator `max_calls_per_job` / `max_calls_total` lost their 1000 cap with the shared constant (class sweep).
3. Cloud logical-call counts above 1 are refused by name (capability-bound) until a route really reserves and sends N calls: a future task.

### Attempt 4: F7 (P2) fix, class sweep

**Root cause:** the decision-322 refusal lived only in the correction service's settings builders. The one-shot `generation-run` and the live scripts build the Gemini planner fallback through `requirement_audit_runtime_from_settings`, which never checked the count, so `max_planner_logical_calls: 2` loaded and was ignored. **Class fix:** every function that constructs a cloud planner or editor from settings calls `require_supported_cloud_logical_calls`.

| Entry point (builder) | Callers | Guard | Refusal test |
|---|---|---|---|
| `CorrectionRuntimeSettings` | correction service via `correction_settings_from_runtime` | existing (attempt 3) | `test_correction_runtime.py` |
| `CandidateCoordinatorSettings` | `candidate_settings_from_runtime` | existing | `test_candidate_coordinator.py` |
| Gemini and Images Edit route `execute()` | both cloud routes | existing | route tests |
| `requirement_audit_runtime_from_settings` | `generation_run.run_generation`, `correction_production`, `scripts/r3_e2e/run_generation_e2e.py`, `scripts/wp10_vlm_live_requalification.py`, `scripts/wp13_qwen_live.py` | new, before the ledger or any client is built | `test_unsupported_planner_logical_calls_are_refused_before_any_effect` (fallback on and off, no ledger file created); `test_generation_run_refuses_unsupported_planner_logical_calls_before_service` (real builder, service never composed) |
| `gemini_adapter_settings_from_runtime` | `gemini_correction_route`, `gemini_editor`, `gemini_reference_smoke` | new | `test_unsupported_editor_logical_calls_are_refused_by_settings_builder` |
| `gemini_planner_protocol_probe._validate_profile` | `run_probe` | new, before the secret loader | `test_minimal_probe_refuses_unsupported_logical_calls_before_loader` |
| `gemini_multimodal_protocol_probe._validate_profile` | `run_probe` | new (planner and editor counts), before the secret loader | `test_multimodal_probe_refuses_unsupported_logical_calls_before_loader` (both fields) |

The guard applies when `settings.correction` is not `None`: without a correction section no logical-call count exists to consume. The scripts share the covered builder, so no separate script test was added.

**P3 wording fixes:** the `claude_settings.py` comment now says the protocol-bound upper bound keeps the float finite, not that it is a policy ceiling; both routes catch `ValueError` (the base class, so a non-int or below-1 count also becomes the route error) instead of only `CloudLogicalCallCapabilityError`.

**Checks (limiter, `-n 2`):** 15 test files (the 5 touched test files plus the route, config, correction_runtime, candidate_coordinator, correction_production, wp13_qwen_live, wp10_requalification_script, r3_e2e_generation_driver and gemini_reference_smoke files): 1134 passed. `ruff format`, `ruff check` (incl. isort) and flake8 clean; mypy win32 and linux no issues on the 7 changed source files. **Mutants (scratch copy, cwd = scratch):** F1 `requirement_runtime` guard disabled, F2 `gemini_adapter_settings_from_runtime` guard disabled, F3 planner probe check removed, F4 multimodal probe editor check removed: 4/4 killed. **Not run:** full suite and CI (canonical), live or paid calls, Linux pytest, the scripts directly.

### Research evidence

| Question | Source | Read raw or summary | Finding | Class |
|---|---|---|---|---|
| Real upper bound of a Gemini limit | `gemini_call_ledger.py` (limit bound as SQL parameter, `COUNT(*)` compared in Python) | raw | only the SQLite signed 64-bit range limits the value | code inspection + bound test |
| Window cutoff type | `claude_call_ledger.py` | raw | float `now - window` against a REAL column; `2**62` keeps it exact | code inspection |
| Can a cloud logical-call count exceed 1? | `correction_runtime.py` planner settings, `candidate_coordinator.py:732`, both route `execute()` | raw | no multi-call loop or per-call reservation for N > 1; one reserved call per candidate | code inspection |
| Are existing ledgers affected? | `ClaudeCallLedger._budget_hash` | raw | window field excluded; Gemini limits not hashed | code inspection + legacy-hash test |

### Configuration audit

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Non-default override or failure test | Retained-literal class |
|---|---|---|---|---|---|
| Per-key rolling call ceiling | `claude.escalation.budget.max_calls_per_key_per_day` | `StrictInt ge=1`, required, at least the share | 6 profiles = 25 | `test_escalation_value_override_and_refusal[budget.max_calls_per_key_per_day]`; `test_per_key_day_ceiling_is_required_and_bounds_the_share` | configurable |
| Host share, per-job / success / error ceilings | `max_calls_per_day`, `max_calls_per_job`, `max_successful_calls`, `max_api_errors` | `ge=1` plus cross-field | existing | `test_claude_escalation.py` value rows | configurable |
| Claude rolling window | `claude.ledger.escalation_window_seconds` | `StrictInt ge=1 le=2**62`, required, excluded from `_budget_hash` | 5 profiles = 86400 | `test_claude_config.py` value row; window-length and legacy-hash tests | configurable; `2**62` protocol-bound (REAL float cutoff stays exact) |
| `window_jobs`, `cooldown_jobs` | `claude.escalation.{window_jobs,cooldown_jobs}` | `ge=2` / `ge=1`, `le=2**63-1` | existing | `VALUE_ROWS` (500 / 250 accepted, bound + 1 refused) | configurable; lower bounds protocol-bound (a rate needs two jobs); upper bound storage-bound |
| Gemini per-role limits | `editor.gemini.max_calls_per_run`, planner limit, reference-evidence limit, `vlm_diagnostic.max_paid_calls`, `GeminiCallLedger(...)` | required, `ge=1`, `le=GEMINI_CALL_LIMIT_STORAGE_BOUND` | 5 / 6 / 6 / 25 | `test_limits_up_to_the_storage_bound_are_accepted`; 5000 override rows in `test_config.py`, `test_gemini_editor.py`, `test_vlm_diagnostic_config.py`; bound + 1 refused | configurable; `2**63-1` storage-bound |
| Generator call budgets | `max_calls_per_job`, `max_calls_total` | `le=GEMINI_CALL_BUDGET_STORAGE_BOUND` | existing | `test_gemini_generator.py` override row 5_000 | configurable; storage-bound |
| Gemini smoke / report schema limits | `gemini_smoke.py`, `gemini_reference_smoke.py` | storage bound, `used_after <= budget_max` | n/a | `test_diagnostic_report_refuses_usage_above_its_own_budget` | storage-bound |
| Cloud planner / editor logical calls | `correction.cloud_budget.max_planner_logical_calls`, `max_editor_logical_calls` | required `StrictInt ge=1`, no cap; every builder of a cloud planner or editor (see the F7 sweep table) refuses > 1 with `CloudLogicalCallCapabilityError` | 11 profiles = 1 | `test_cloud_logical_call_counts_are_required_editable_profile_values` (missing, 0, -1, bool, float, str refused; 5000 loads); refusal rows in `test_correction_runtime.py`, `test_candidate_coordinator.py`; route tests (2 and 5000 refused); one refusal test per F7 entry point | configurable value; `CLOUD_LOGICAL_CALLS_SUPPORTED = 1` capability-bound |
| `max_safe_transport_attempts le=3` | correction cloud budget | `le=3` | existing | unchanged | safety-bound (R3-POLICY-CHOICES phase 2) |
| `retry_ambiguous_outcomes` | correction cloud budget | `Literal[False]` | existing | unchanged | safety-bound |
| Claude `sdk_max_retries` 0, `max_attempts_per_call` 1 | claude settings | `Literal[0]`, `Literal[1]` | existing | unchanged | safety-bound (decision 314(3)) |
| Claude `repair_attempts` | escalation / planner repair | `le=1` | existing | unchanged | capability-bound |
| Count reseed rounds / candidates / draws | `count_reseed.max_rounds`, `candidates_per_round`, `max_seed_draws` | `ge=1, le=MAX_CANDIDATES_PER_JOB` | commented example | `test_generation_count_reseed.py` | configurable; cap protocol-bound for rounds and candidates, safety-bound for draws (keeps the synchronous CPU loop finite) |
| WP8 deadline and slowdown | WP8 profile | `gt 0, <= MAX_RUNTIME_SECONDS`; slowdown finite and `> 1.0` | `wp8.example.yaml` | `test_wp8_contracts.py` | configurable; bounds protocol-bound |
| `PRODUCT_N_SANITY_BOUND`, `MAX_CANDIDATES_PER_JOB`, smoke matrix minimum of 2 | `generation_registry.py`, `config.py`, `gemini_smoke.py` | request-parser index space / matrix shape | n/a | existing | protocol-bound |
| Literal numbers in tests | tests | n/a | n/a | n/a | test-only |

## Handoff

- **Current status:** attempt 4 (F7) implemented and self-reviewed; focused tests green (attempt 3: 1453 + 562; F7: 1134), static checks clean, mutants 8/8 and 4/4 killed; PM verification pending. Nothing committed (PM commits). `.tmp/` holds only `haiku` (not mine) and `pm-state` (limiter state); scratch, mypy cache, pytest and hypothesis directories removed; nothing running.
- **What was already done:** attempts 1-2 (commits 73582941, fa11ddce); attempt 3 F1, F3, F5, F6, residual clamps, decision 322, docs, R-254, audit, mutants; attempt 4 F7 sweep (five guarded builders, seven refusal tests), P3 wording, docs.
- **What the next agent must do:** review the delta only (F1 storage bound, decision 322 refusal path, docs); the PM updates ignored `*.local.yaml` (open point 1), runs CI for the full suite and Linux, commits and records the decision (including the generator budget class sweep).
- **What must not be repeated:** do not restore a source sanity bound, do not make a cloud count above 1 silently accepted without a route that consumes it, do not add the new fields to `_budget_hash`, do not rerun the mutants unless the validators change.
