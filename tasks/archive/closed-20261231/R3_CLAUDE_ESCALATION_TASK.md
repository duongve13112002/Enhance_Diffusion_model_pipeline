> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R3-CLAUDE-ESCALATION attempt 1: Claude Haiku 5.5 escalation VLM (decision 236)

## Task brief

- **Task name:** R3-CLAUDE-ESCALATION a1.
- **Responsible role:** Developer (AI Engineer).
- **Task difficulty and assigned model:** hard, high-risk (cloud boundary, budget, evidence binding, concurrency); Claude Code CLI worker, Opus 5.5 (`claude-opus-5-5`), no agent definition file.
- **Reasoning effort and reason:** high; durable budget and cross-process concurrency.
- **Preloaded skills:** none loaded (`config-audit` and `handoff-report` formats followed from the template).
- **Objective:** one escalation controller that sends a request to Claude Haiku 5.5 when the local VLM fails, for the planner, prompt enhancement and verification roles (audit refused, see question Q1), with per-request and failure-rate-window triggers, per-job and rolling 24 h caps, and labelled evidence that keeps the local failure.
- **Current status:** see `Handoff`.
- **What was already done:** branch `r3-claude-escalation-20261010` at `2fa8308`.
- **Scope and affected files:** see `Completion report`.
- **User's own words (acceptance):** "Về vấn đề call api ý tui muốn làm nó như là một VLM nếu như qwen 3,5 2B hay qweb 3,8 27B bị fail nhiều á"; "1, Cả 4 nha 2. cả 2 nha 3. haiku 5.5 thui nha 4. 3 tối đa 20 nha (ko tính haiku fall fail ko trả respone theo tui nhớ fail thì ko tính tiên ) 5. Đúng rùi nha"; "1. Mỗi ngày nha nếu cần thiết thì nếu lý do tui sẽ tăng them". Requirements R-236, R-237; decision 236.
- **Constraints:** one ledger (`runs/claude-provider/call-ledger.sqlite3`), extended only by a versioned migration, existing rows never rewritten; only `claude-haiku-5-5`; committed profiles keep escalation off; credentials only through `SecretLoader`; no real API call in tests; no commit.
- **What must not be repeated:** see `Handoff`.

### Research required before code

- Claude client, ledger schema, requirement provider, planner, prompt enhancement, visual verifier and audit paths (file:line).
- Installed Anthropic SDK: exception classes for no response, API error and timeout.
- Whether R-093 and the audit receipt rules allow Claude audit.

### Configuration impact

- New block `claude.escalation` (class `ClaudeEscalationSettings`, `src/image_correction/claude_settings.py`): `enabled`, `model_id`, `roles.{planner,prompt_enhancement,verification,audit}.enabled`, `triggers.per_request.enabled`, `triggers.failure_rate_window.{enabled,window_jobs,failure_threshold,cooldown_jobs}`, `budget.{max_calls_per_job,max_calls_per_day,max_api_errors}`.
- Ledger busy timeout: the existing `claude.ledger.busy_timeout_ms` (one ledger, one connection policy); no second value.
- Cross-section validation in `RuntimeSettings.validate_claude_boundary` (`config.py`).
- Profiles and examples: `configs/dev.yaml`, `configs/linux-h200.yaml`, `configs/claude-vlm.example.yaml` (all `enabled: false`), new overlay fragment `configs/overlays/claude-escalation.example.yaml` (local example applied over a profile; enables `claude`, `policy.allow_cloud`, escalation, the three admitted roles and both triggers at the approved values; audit stays `false`).
- Evidence: dev and h200 `runtime_config_sha256` pins change; all five implementation hash scopes change (listed in `Hash scopes and pins changed`).

## Design decisions

- **Day boundary (PM decision pending user review, correction 3):** "per day" is a rolling 24 h window keyed on each reservation's wall-clock time (`time.time()`, UTC epoch, timezone-free). Reservations count from reservation, so concurrent jobs cannot overshoot. A backward clock step keeps "future" rows counted (stricter); a forward step can age rows out early (residual R2).
- **Counting (correction 4):** success (any HTTP 200) counts toward the per-job and per-day caps; a non-200 response counts toward `max_api_errors` only; a call with no response (timeout or connection failure before any status line) counts toward nothing (new state `no_response`). Unknown dispatched outcomes and cancellation after dispatch stay `ambiguous` and count (conservative). In-flight reservations count toward every cap.
- **API-error stop window (PM decision pending user review):** `max_api_errors` is counted over the same rolling 24 h window; the evaluation ledger keeps its lifetime stop.
- **Separate budgets in one ledger:** column `purpose` (`evaluation` for every existing row, `escalation` for new ones). The evaluation lifetime caps (decision 189) ignore escalation rows; escalation caps ignore evaluation rows.
- **Failure-rate window (correction 5):** a job is identified by one mandatory `escalation_job_id` shared by every role (a2, F4; the a1 per-role request ids are superseded). A job failed if any enabled role's bounded local attempt failed. When at least `failure_threshold` of the last `window_jobs` completed local jobs failed, the next `cooldown_jobs` new jobs route to Claude; then routing returns to local and the window restarts from outcomes recorded after the trip (no instant re-trip on stale history). Window-routed jobs record no local outcome. Order uses an SQLite sequence, not the clock.
- **Window-routed job when Claude cannot run** (budget, no response, invalid reply): the role runs its normal local path; the Claude attempt evidence is kept. Local is the baseline, not a cloud fallback.
- **Q1 audit (correction 2):** a real conflict. R-093 records the audit role "partial: audit role refused"; R-170/decision 202j approved "Claude audit role unsupported"; `config.py` refuses `claude.roles.audit.enabled` and `claude_audit.py`/`claude_client.py` refuse until a provider-neutral audit receipt exists. The `audit` escalation switch exists, `true` is refused at load with `claude-audit-escalation-unsupported`, and the controller never admits it. Question for the user below.

## Completion report

### Result

Implemented (attempt 1, uncommitted in the worktree, base `2fa8308`):

- **Controller** `src/image_correction/claude_escalation.py` (new): `ClaudeEscalationController` admits a role only when `policy.allow_cloud`, `claude.enabled`, `claude.escalation.enabled` and the role switch are all true; audit and unknown roles are never admitted. It exposes `window_route(job_id)`, `record_local(job_id, failed=)` and `complete(...)` (reserve before dispatch, settle after, through the existing `ClaudeStageClient`). Escalation labels (`provider`, `model`, `trigger`, `local_failure`) and content-free call ids (`escalation_call_id`).
- **Ledger** `claude_call_ledger.py`: schema v2 additive migration of the same `runs/claude-provider/call-ledger.sqlite3` (column `purpose`, state `no_response` for escalation rows only, window tables `claude_escalation_outcomes`, `_cooldowns`, `_routes`); v1 rows are kept byte-identical and labelled `evaluation`; an unknown version refuses. Per-job and rolling-24 h caps and the API-error stop are checked inside `BEGIN IMMEDIATE`.
- **Client** `claude_client.py`: escalation reservations; `no_response` for send failures (`APITimeoutError`, `APIConnectionError`, `TimeoutError`) unless a status line was observed (`response_received` / `http_200_received` promote to `api_error` / `succeeded`); evaluation classification unchanged (escalation records use `claude-call-evidence-v2`, evaluation records stay v1).
- **Settings** `claude_settings.py`, `config.py`: `ClaudeEscalationSettings` (Haiku-only, audit refused with `claude-audit-escalation-unsupported`, at least one role and one trigger when enabled, per-job cap not above the day cap, verification role needs `max_images >= 2`); `validate_claude_boundary` refuses escalation alongside the Gemini fallback or the Claude evaluation planner roles and refuses a Claude verifier profile with escalation.
- **Hooks:** planner (`requirement_planner.py`, `requirement_ledger.py`, `claude_requirement_provider.py`, `requirement_runtime.py`): after the bounded Qwen NORMAL plus one REPAIR/REEVALUATION, Claude takes the single FALLBACK slot with a trigger label; local attempts and the untrusted local ledger are kept. Prompt enhancement (`prompt_enhancement.py`): rewrite plus candidate ledger via Claude, through the same additive and trust checks, labelled lineage, text only (references refused). Verification (`visual_composition.py`, `claude_visual_transport.py`, `verification_contracts.py`, both correction routes): Claude after an allowlisted local failure or an UNVERIFIABLE verdict, labelled `VerificationEscalation`, local report and error kept apart; `complete_inline` refused. Audit: refused (Q1).
- **Configs:** `escalation` block in `configs/dev.yaml`, `configs/linux-h200.yaml`, `configs/claude-vlm.example.yaml` (all off); overlay `configs/overlays/claude-escalation.example.yaml`.
- **Tests:** `tests/unit/test_claude_escalation.py` (new; one row per pre-mortem attack below); `test_claude_config.py` covers the escalation leaves; `test_missing_object_placement.py` and `test_vlm_diagnostic_config.py` skip `configs/overlays/` (fragments, not profiles); golden pins updated.

### Hash scopes and pins changed

| Item | Old | New | Reason |
|---|---|---|---|
| `configs/dev.yaml` `runtime_config_sha256` | `9e99585cb8badd85b1ec3f3dd532c316e2768990132834f0958b06dc36591152` | `fe25204d80eef82360ba7f8748234b33227ddc95822294edbc0c1bf03ce14a9e` | new required `claude.escalation` block |
| `configs/linux-h200.yaml` `runtime_config_sha256` | `fb65c2453a0b8fb110add16e3d344fa0242967dd4087725549e8949c26b27b68` | `99a7bd6d2b40a14dbe9253a009b8ffbe4d66d9da621cebcdcdd2640dee215c78` | same |
| Other seven pinned profiles | unchanged | unchanged | no `claude` block |
| Gate fixture BASE digests | unchanged | unchanged | |
| Implementation hash scopes `capacity-one`, `flux-http`, `gemini-reference`, `qwen-http`, `served` (`flux2_private_http.py`, `gemini_reference_smoke.py`, `images_edit_served_evidence.py`, `qwen21_qualification.py`) | | `claude_escalation.py` added to each list; scoped files changed | **Stale:** every served, qualification or smoke evidence bound to these five scopes before this change no longer matches the current source; requalify before reuse. No recorded run was rewritten. |

### Checks

All commands ran in the worktree with the project `.venv` (`D:/Project_github/Enhance_Diffusion_model_pipeline/.venv/Scripts/python.exe`), `PYTHONNOUSERSITE=1`, `PYTHONDONTWRITEBYTECODE=1`, `PYTHONPATH` and `-o pythonpath` set to the worktree `src`, the import origin asserted under the worktree, `-n 2` at most, basetemp/`TEMP`/`TMP` under `.tmp/r3-claude-escalation/`, and every pytest run through `test_slot.py` (GPU job active, limit 2).

| Check | Result |
|---|---|
| `ruff format --check` (worktree) | `634 files already formatted` (after one `ruff format` of `tests/unit/test_claude_escalation.py`: `1 file reformatted`) |
| `ruff check` (worktree) | `All checks passed!` |
| `mypy src` | `Success: no issues found in 234 source files` |
| Delta suites: the eight `test_claude_*` files, planner, both enhancer files, visual composition and verify, verifier selection, both correction routes, requirement runtime, generation planner, editor route profiles | 1013 passed; only the pins and hash scopes failed, both fixed below |
| Pins and hash scopes (`test_auto_reference_off_golden.py`, scope tests) after the fix | 93 passed |
| Config-scan files (every file that loads all `configs/*.yaml`) after the overlay skip | 3657 passed, 1 failed (pre-existing, below) |
| Final, on formatted bytes: `test_claude_escalation.py`, `test_claude_config.py` | `175 passed in 17.39s` |
| Mutants (copied allowlisted tree, focused tests, baseline exit 0) | 10/10 killed (table below) |

Pre-existing failures, reproduced on a `git archive` extract of `2fa8308`: `test_vlm_diagnostic_config.py::test_enabled_block_requires_the_vision_profile` (`policy.preservation_mode is required explicitly`); six `test_weellm_runtime_pin` tests (`TorchPrecisionError unsupported_precision_baseline`, environment-dependent). Not caused or changed by this task.

### Mutants

Runner `.tmp/r3-claude-escalation/run_mutants.py` (deleted at cleanup); report `.tmp/r3-claude-escalation/mutants-report.json` (kept).

| Mutant | Change | Killed by | Result |
|---|---|---|---|
| M1 | job cap `>=` -> `>` | `test_per_job_cap_and_rolling_day_cap`, `test_threads_never_exceed_the_job_or_day_cap` | killed |
| M2 | day window doubled | `test_per_job_cap_and_rolling_day_cap`, `test_window_binds_to_reservation_time_not_settlement` | killed |
| M3 | `api_error` not held toward the error stop | `test_api_error_stop`, `test_counting_rules_in_the_ledger` | killed |
| M4 | status line never promotes `no_response` | `test_a_status_line_promotes_a_send_failure` | killed |
| M5 | `no_response` leaks into evaluation | `test_claude_client.py::test_unknown_dispatch_outcome_is_ambiguous` | killed |
| M6 | threshold `<` -> `<=` | `test_window_enters_routes_a_cooldown_and_returns_to_local` | killed |
| M7 | cooldown one extra job | same, `test_window_state_survives_a_restart` | killed |
| M8 | routed jobs record local outcomes | `test_window_enters_routes_a_cooldown_and_returns_to_local` | killed |
| M9 | usable verdict escalates | `test_usable_local_verdict_never_escalates` | killed |
| M10 | untrusted complete local plan accepted | `test_untrusted_complete_local_plan_escalates_and_keeps_the_local_ledger` | killed |

### Pre-mortem attack table

Invariant adopted: section 3.1 points 1-4 verbatim. Point 5 ("any failed escalation halts the stage") is replaced by: a failed escalation never produces a pass; the role keeps its local result or local error (fully validated, labelled with the failed Claude attempt), which is itself non-success when local failed. All test names are in `tests/unit/test_claude_escalation.py` unless stated.

| Attack | Tracked test(s) | Note (Gemini claim checked) |
|---|---|---|
| 1.1 cross-process day race | `test_two_processes_never_exceed_the_job_or_day_cap` | two `Popen` workers, shared job == 3, total == 20 |
| 1.2 in-job concurrent race | `test_threads_never_exceed_the_job_or_day_cap` | enforced by the SQLite transaction, not an in-memory `asyncio.Lock` (would not cover processes) |
| 1.3 ledger lock held | `test_ledger_busy_timeout_refuses_without_dispatch` | busy timeout refuses before dispatch; the key loads before the reservation (a2 F7: wording corrected, code order kept) |
| 2.1 clock stepped back | `test_backward_clock_step_never_frees_spend` | future rows stay counted (stricter); no `ClockSkewDetectedError` |
| 2.2 timezone or DST change | `test_invalid_clock_refuses` | reasoned N/A: UTC epoch seconds, no date key or timezone |
| 2.3 midnight split | `test_window_binds_to_reservation_time_not_settlement` | rolling window, bound to `reserved_at` |
| 3.1 drop before headers | `test_counting_per_outcome` (`APIConnectionError`, `APITimeoutError`, `TimeoutError`), `test_counting_rules_in_the_ledger`, `test_deadline_without_a_response_is_free` | `no_response` counts toward nothing |
| 3.2 HTTP 500/529 | `test_counting_per_outcome` (500, 529), `test_api_error_stop` | error stop only |
| 3.3 HTTP 200 truncated | `test_counting_per_outcome` (`ClaudeHttp200Error`), `test_a_status_line_promotes_a_send_failure` | counted as a success |
| 4.1 40 % gaming | `test_window_below_threshold_or_partial_stays_local`, `test_planner_escalates_after_the_bounded_local_attempt` | per-request trigger still covers each failure |
| 4.2 flapping | `test_window_enters_routes_a_cooldown_and_returns_to_local` | after cooldown the window restarts from new outcomes |
| 4.3 preflight poisoning | `test_preflight_errors_never_escalate_or_enter_the_window`, `test_local_failure_classification_is_an_allowlist` | allowlisted failure codes only |
| 5.1 Claude labelled as Qwen | `test_planner_escalates_after_the_bounded_local_attempt`, `test_planner_escalation_owns_the_single_fallback_slot`, `test_escalation_label_contract` | real provider id is `claude-api`, not Gemini's `claude-provider` |
| 5.2 switch off, cloud allowed | `test_disabled_profile_or_cloud_policy_sends_nothing`, `test_runtime_composition_needs_every_switch` | transport spy sees zero bytes |
| 5.3 local evidence dropped | `test_planner_escalates_after_the_bounded_local_attempt`, `test_untrusted_complete_local_plan_escalates_and_keeps_the_local_ledger`, `test_verification_escalation_is_labelled_and_keeps_evidence_apart` | |
| 6.1 committed profile enabled | `test_committed_profiles_keep_escalation_off` | tracked test, not a load-time refusal: the loader cannot tell a committed profile from a local copy, and the overlay must load |
| 6.2 `allow_cloud: false` | `test_disabled_profile_or_cloud_policy_sends_nothing`, `test_planner_without_cloud_permission_never_escalates` | |
| 6.3 verification role off | `test_disabled_role_sends_nothing`, `test_verification_factory_composes_only_with_the_role` | |
| 7.1 dropped negation | `test_schema_valid_claude_plan_that_drops_a_negation_stays_untrusted` | status COMPLETE but untrusted (`uncovered_word_segment_count == 1`); never accepted |
| 7.2 count inversion | `test_wrong_claude_rewrites_fail_the_same_checks` | |
| 7.3 added identity | `test_wrong_claude_rewrites_fail_the_same_checks` | refusal is `candidate_ledger_untrusted`, not Gemini's `identity_added` |
| 8.1 cross-bound verifier evidence | `test_verification_escalation_is_labelled_and_keeps_evidence_apart`, `test_call_ids_are_content_free_and_distinct` | distinct request id and evidence key per provider |
| 8.2 audit reconciliation | `test_audit_escalation_refuses_before_any_spend` | N/A while audit is refused (Q1) |
| 8.3 spliced ledger | `test_planner_escalates_after_the_bounded_local_attempt` | Claude ledger holds only Claude requirements; reasoned: the ledger is built from one payload |
| 9.1 cancel in flight | `test_cancellation_after_dispatch_stays_charged` | settles `ambiguous` (counted), not Gemini's `cancelled` (would undercount a possibly billed call) |
| 9.2 expired deadline | `test_expired_deadline_aborts_before_reserve_and_secret` | |
| 9.3 cancel during reserve | `test_cancellation_during_reserve_releases_the_slot` | |
| 10.1 audit enabled | `test_escalation_safety_bound_values_are_refused[roles.audit.enabled]`, `test_runtime_boundary_refusals`, `test_audit_escalation_refuses_before_any_spend` | |
| 10.2 other model | `test_escalation_safety_bound_values_are_refused[model_id]`, `test_haiku_only_and_cross_field_refusals` | |
| 10.3 day cap above 20 | `test_escalation_value_override_and_refusal[budget.max_calls_per_day]` | 21 refused |

### not_run

| Item | Reason |
|---|---|
| Full suite | Worktrees never run it (decision 120); PM runs it at code freeze |
| Live Claude Haiku call, GPU, live local VLM | Not authorized by the brief; tests use dummies and a fake transport (contract evidence only, not live) |
| Windows plus Ubuntu CI | PM-owned, at the R3 batch merge |
| Hypothesis `explore` profile | No new grammar or parser; window and caps covered by deterministic and concurrency tests |
| `generation_acceptance.py` hook | File not in `2fa8308`; GEN-PIPELINE must pass `escalation_job_id` when it lands |
| Docs (`configs/README.md` overlay entry, `docs/note/` N069/N070 and index, `implementation-notes.md`, `README`) | Deferred to acceptance (decision 113) |

### Research evidence

| Question | Source | Read raw or summary | Finding | Class |
|---|---|---|---|---|
| Ledger schema and caps | `src/image_correction/claude_call_ledger.py:60-88` (tables, `instance_id`, `budget_sha256`), `:144-182` (reserve), `:199-254` (settle) at `2fa8308` | raw | Lifetime caps over all rows; `budget_sha256` binds `ClaudeLedgerSettings` minus connection fields, so new escalation fields must stay outside it; unknown states or roles refuse the ledger | source-verified |
| Client classification | `src/image_correction/claude_client.py:619-752` | raw | Every HTTP 200 counts; non-200 `APIStatusError` -> `api_error`; timeout and other errors after dispatch stay `ambiguous` (counted); audit refused at `:626-629` | source-verified |
| SDK error surfacing | `.venv/Lib/site-packages/anthropic/_base_client.py:2018-2062` (anthropic 1.12.1), `_exceptions.py:57-105` | raw | Send failures raise `APITimeoutError` (from `httpx2.TimeoutException`) or `APIConnectionError` before any response; status errors are raised after a response; `APITimeoutError` subclasses `APIConnectionError` | source-verified |
| Safe transport response flag | `claude_client.py:184-262` | raw | `SafeTransport` maps a delegate failure with no response to `httpx2.RequestError`/`ReadTimeout`; a timeout while reading a non-200 body also becomes `ReadTimeout`, so a separate "response received" flag is needed to keep that an API error | source-verified |
| Planner sequence and fallback slot | `requirement_planner.py:541-650`, `requirement_ledger.py:131-171, 278-382` | raw | Qwen NORMAL plus one REPAIR/REEVALUATION, then one FALLBACK; `planner_attempts` max 3, unique per (provider, kind); ledger `sha256` excludes attempts | source-verified |
| Claude planner adapter | `claude_requirement_provider.py:41-96`, `requirement_runtime.py:292-323` | raw | Claude planner exists as primary or fallback (evaluation roles); `claude-api` provider id | source-verified |
| Prompt enhancement | `prompt_enhancement.py:679-1109` | raw | Two local calls (rewrite, candidate ledger) through `request_inline_completion`; candidate ledger labelled Qwen at `:1083-1101`; no Claude path | source-verified |
| Visual verifier | `visual_verifier.py:418-510`, `visual_composition.py:238-256, 419-545, 731-798`, `claude_visual_transport.py:20-104` | raw | One bounded call per request, no retry; evidence store keyed by request id; qwen route builds requests with `allow_cloud=False` | source-verified |
| Audit refusal | `REQUIREMENTS.md` R-093, R-170 (PM copy `.tmp/agy-work/claude-escalation-premortem/tasks/REQUIREMENTS.md:100,158`), `config.py` `validate_claude_boundary`, `claude_audit.py:73-90` | raw | Claude audit is refused until a provider-neutral audit receipt exists (decision 202j) | source-verified |
| Job identity | `correction_gate.py:653` (`planning.request_id == request.request_id`), `gemini_correction_route.py:280-298`, `openai_images_correction_route.py:418-432` (`context.job_id`), `image_generation_client.py:345-354` (enhancer `uuid4` request id) | raw | Planner and correction routes carry the job id; the enhancer does not, so it takes an optional job id | source-verified |
| Billing of failed calls | `docs/note/N069-claude-api-provider.md:71-72, 167-168` | summary | Anthropic does not state billing of timeouts; the user's rule (not counted) is applied to escalation only | documented (user decision 236) |
| Pre-mortem | `.tmp/pm-state/claude-escalation-premortem-gemini-20261010.md` | raw | Analysis, not fact; line numbers checked; separate DB, UTC-day keys, lifetime audit refusal reasoning replaced by PM corrections | assumption (checked) |

### Configuration audit

Paths are under `claude.escalation`. Profiles: dev, linux-h200 and claude-vlm.example declare every leaf at the committed value (all switches `false`); the overlay declares every leaf at the approved value. Validation is in `claude_settings.py` (`ClaudeEscalationSettings` and nested models, `extra="forbid"`, strict types) plus `config.py` `validate_claude_boundary`. Tests are in `test_claude_escalation.py`; `test_every_escalation_leaf_has_a_tracked_row` fails if a leaf has no row.

| Path | Committed / overlay | Validation | Override test | Refusal test | Literal class |
|---|---|---|---|---|---|
| `enabled` | false / true | StrictBool; true needs `claude.enabled`, a role and a trigger | `test_escalation_switch_override_and_refusal[enabled]` | same (`"true"`), `test_haiku_only_and_cross_field_refusals` | configurable |
| `model_id` | `claude-haiku-5-5` both | must equal `CLAUDE_ESCALATION_MODEL_ID`; `claude.model_id` must match when enabled | `test_committed_profiles_keep_escalation_off` (value) | `test_escalation_safety_bound_values_are_refused[model_id]`, `test_haiku_only_and_cross_field_refusals` | safety-bound (decision 236: Haiku only) |
| `roles.planner.enabled` | false / true | StrictBool | `test_escalation_switch_override_and_refusal[roles.planner.enabled]` | same | configurable |
| `roles.prompt_enhancement.enabled` | false / true | StrictBool | `...[roles.prompt_enhancement.enabled]` | same | configurable |
| `roles.verification.enabled` | false / true | StrictBool; needs `claude.max_images >= 2`; refused with a Claude primary verifier | `...[roles.verification.enabled]` | same, `test_haiku_only_and_cross_field_refusals`, `test_runtime_boundary_refusals` | configurable |
| `roles.audit.enabled` | false / false | `true` refused `claude-audit-escalation-unsupported` | none: no admitted alternative (Q1) | `test_escalation_safety_bound_values_are_refused[roles.audit.enabled]`, `test_runtime_boundary_refusals` | safety-bound (R-093, decision 202j) |
| `triggers.per_request.enabled` | false / true | StrictBool | `...[triggers.per_request.enabled]` | same | configurable |
| `triggers.failure_rate_window.enabled` | false / true | StrictBool | `...[triggers.failure_rate_window.enabled]` | same | configurable |
| `triggers.failure_rate_window.window_jobs` | 10 / 10 | StrictInt 2..100 | `test_escalation_value_override_and_refusal` (20), `test_window_values_are_honoured` | same (1, 101, 10.0) | configurable default; bounds parser-bound |
| `triggers.failure_rate_window.failure_threshold` | 0.5 / 0.5 | StrictFloat (0, 1] | same (0.3), `test_window_values_are_honoured` | same (0.0, 1.5, "0.5", True) | configurable default; bounds parser-bound |
| `triggers.failure_rate_window.cooldown_jobs` | 10 / 10 | StrictInt 1..100 | same (5), `test_window_values_are_honoured` | same (0, 101) | configurable default; bounds parser-bound |
| `budget.max_calls_per_job` | 3 / 3 | StrictInt 1..3, not above the day cap | same (2), `test_per_job_cap_and_rolling_day_cap` | same (0, 4, True), `test_haiku_only_and_cross_field_refusals` | configurable; ceiling 3 safety-bound (user cap) |
| `budget.max_calls_per_day` | 10 / 10 (a2, decision 241 host share) | StrictInt 1..20, at least the job cap | same (10), `test_host_day_shares_fit_the_per_key_cap` | same (2, 21) | configurable; ceiling 20 safety-bound (user cap per API key) |
| `budget.max_api_errors` | 20 / 20 | StrictInt 1..20 (`CLAUDE_ERROR_CEILING`) | same (5), `test_api_error_stop` | same (0, 21) | configurable; ceiling reused from the evaluation ledger |

Retained literals in the changed path:

| Literal | Where | Class |
|---|---|---|
| `"claude-haiku-5-5"`, ceilings `3` and `20` | `claude_settings.py:36-38` | safety-bound (user decision 236) |
| `86_400` day seconds | `claude_settings.py:40` | safety-bound (user: "Mỗi ngày"; rolling 24 h is the PM decision pending review) |
| window bounds `2..100`, `(0, 1]`, `1..100` | `claude_settings.py:151-153` | protocol-bound (bounded parser limits) |
| ledger `_SCHEMA_VERSION = "2"`, state and purpose names, window table names | `claude_call_ledger.py:49-58` | protocol-bound |
| `"claude-call-evidence-v2"`, `"escalation"` purpose | `claude_client.py:856-858` | protocol-bound |
| role and trigger names (`planner`, `prompt_enhancement`, `verification`, `audit`; `per_request`, `failure_rate_window`) | `claude_settings.py:42-60` | protocol-bound |
| call-id prefixes `claude-escalation-planner`, `-enhance`, `-verify`; verifier request id `claude-escalation.` + 40 hex | `claude_requirement_provider.py:134`, `claude_escalation.py:223`, `claude_visual_transport.py:103, 318` | protocol-bound |
| `_LOCAL_FAILURE_CODES` allowlist | `claude_visual_transport.py` | safety-bound (only genuine local VLM failures escalate) |
| ledger busy timeout | reuses `claude.ledger.busy_timeout_ms` | configurable (existing key) |
| test values (`Clock`, dummy keys, thresholds 0.34, gate timeouts 60 s) | `test_claude_escalation.py` | test-only |

No `defect` literal found in the self-review.

## Handoff

Attempt 1 handoff, kept as history; the current one is in `Attempt 2` below.

- **Current status:** IMPLEMENTING complete for attempt 1; ready for review (fresh Opus CLI plus Gemini). Uncommitted in worktree `r3-claude-escalation` on branch `r3-claude-escalation-20261010` at `2fa8308`; 25 modified tracked files plus `src/image_correction/claude_escalation.py`, `tests/unit/test_claude_escalation.py`, `configs/overlays/`, this task file.
- **What was already done:** controller, ledger v2 migration, client counting rules, settings, planner, enhancer and verification hooks, audit refusal, profiles and overlay, golden pins, hash-scope lists; ruff, mypy, delta tests and 10 targeted mutants (all killed); scratch cleaned except `.tmp/r3-claude-escalation/mutants-report.json`.
- **What the next agent must do:**
  1. Reviewers: verify the manifest against `git status` and review against this file; focus on `claude_call_ledger.py` (caps, window and migration under `BEGIN IMMEDIATE`), `claude_client.py` (counting and promotion), `visual_composition.py` `_verify`, `requirement_planner.py` FALLBACK slot.
  2. PM: answer the questions below; at acceptance update `configs/README.md` (overlay directory), `docs/note/` N069/N070 and index, `implementation-notes.md`, R-236/R-237 status; tell GEN-PIPELINE to pass `escalation_job_id` from `generation_acceptance.py`; requalify evidence bound to the five changed hash scopes.
- **What must not be repeated:** the base-extract check of the pre-existing failures; the mutant baseline (exit 0); re-deriving SDK exception behaviour (Research evidence above); a whole-tree copy for mutants.

### Questions for the user (PM decision pending user review)

- **Q1 audit:** R-093 and decision 202j refuse the Claude audit role until a provider-neutral audit receipt exists, while decision 236 asks for "cả 4" roles. Audit escalation is refused (`claude-audit-escalation-unsupported`). Should the receipt work be scheduled, or is audit out of escalation scope?
- **Q2 day:** "per day" is a rolling 24 h window on reservation time, not a calendar day in a timezone. Is that acceptable?
- **Q3 API-error stop:** `max_api_errors` counts over the same rolling 24 h window (escalation only; evaluation keeps its lifetime stop).
- **Q4 window failure:** a window-routed job whose Claude attempt cannot run (cap, no response, invalid output) runs the normal local path instead of halting (deviates from pre-mortem invariant point 5; never a pass by itself).
- **Q5 per-job budget sharing:** the enhancer uses up to 2 calls (rewrite plus candidate ledger), so with a cap of 3 a later verification escalation in the same job may be refused by the job cap (no dispatch; the local verification result is kept). Keep, or give each role its own job cap?

### Residuals

- R1: a cancellation after dispatch settles `ambiguous` and counts (conservative; may overcount a call that was not billed).
- R2: a forward wall-clock step can age reservations out of the rolling window early.
- R3: the Claude candidate-ledger attempt evidence in prompt enhancement records a NORMAL attempt without a trigger label; the enhancement lineage label carries provider, model and trigger.
- R4: `complete_inline` (A3 inline identity judgments) is not escalated; it is refused explicitly when an escalation binding is present.
- R5: the requirements file is at `.tmp/agy-work/claude-escalation-premortem/tasks/REQUIREMENTS.md:312-313`, not at the brief's path.

## Attempt 2

Developer, Opus 5.5 (`claude-opus-5-5`), effort high, worktree `r3-claude-escalation`, base `89265eb` (a1). Inputs: the Opus review `tasks/R3_CLAUDE_ESCALATION_A1_REVIEW_CLAUDE.md` (pass, F2-F7) and the Gemini review `.tmp/agy-work/esc-review-g/out/review.md` (pass; F-01..F-05 stay documented residuals, nothing to fix). No live Claude call.

User decisions:
- **241** (user "Ok"): the 20 calls per rolling 24 h cap is per API key, not per host; each profile carries its share; 8 GB and H200 get 10 each; shares on one key must sum to at most 20; no cross-host counting.
- **242 / R-240** (user: "nếu bất đồng thì bạn mở ra thử và review á"; chose "Không pass + PM tự xem"): per-check merge; Claude fills only checks the local verifier left UNVERIFIABLE; otherwise the stricter verdict wins; a disagreement never passes and gets a durable record for PM review.

### Fix table

| Item | Fix | Files | Tests |
|---|---|---|---|
| D241 | `budget.max_calls_per_day: 10` in dev, linux-h200, claude-vlm.example (replaces dev on the 8 GB host, same ledger) and the overlay; share comments in each; overlay says shares on one key sum to at most 20 | `configs/dev.yaml`, `configs/linux-h200.yaml`, `configs/claude-vlm.example.yaml`, `configs/overlays/claude-escalation.example.yaml` | `test_host_day_shares_fit_the_per_key_cap`, `test_committed_profiles_keep_escalation_off`, overlay fragment test (day 10, "at most 20") |
| D242 merge | New `verification_merge.py`: per-check merge, ranks pass 0 < unverifiable 1 < fail 2; local unverifiable takes Claude only if Claude judged it; else higher rank wins (tie keeps local); `{0, 2}` is a disagreement; NOT_APPLICABLE is registry-forced; the structural comparison is one check `global_structure` judged by `evaluate_global_structure`; issues union; the canonical "could not be verified" sentence of a filled check is resolved, all other uncertainties kept; stricter recommendation; result re-validated against `request.validation_context()` | `verification_merge.py`, `verification_contracts.py` (`VerificationCheckRef`, `GLOBAL_STRUCTURE_CHECK_ID`, `unverified_check_uncertainty`), `observation_verify.py` (same sentence, bytes unchanged) | `test_merge_never_passes_a_failed_or_unjudged_check` (Hypothesis, through `apply_result_gate`), `test_merge_can_pass_only_when_claude_confirms_every_local_gap`, `test_merge_refuses_reports_of_another_registry` |
| D242 binding | `VerificationEscalation` gains `claude_evidence_request_id` (required, distinct from the local id), `local_provenance` (exactly when the local verdict was unverifiable), `claude_filled`, `disagreements`; provenance validator requires both verifiers to bind the same source and candidate digests, planner ids and independence scope; `is_trusted_verifier` and `is_independent_from_planner` are the AND of both verifiers; `_labelled` checks the candidate digest against `request.candidate.descriptor.sha256` before merging | `verification_contracts.py`, `claude_visual_transport.py` | `test_merge_label_contract_and_trust_needs_both_verifiers` (incl. JSON round trip), `test_escalation_label_contract`, `test_unrecorded_or_misbound_merge_keeps_the_local_result` |
| D242 records | One JSON record per disagreement (schema `claude-verification-disagreement-v1`: job, trigger, source and candidate digests, check, merged status, both verifier ids, verdicts, reasons and evidence request ids; no image bytes, no credentials) under `claude.escalation.disagreement_directory` (must resolve inside `runs/`); content-addressed name, exclusive create, identical replay accepted, different bytes refused; written only after label, provenance and report validate; any write or validation error becomes `visual_escalation_merge_refused` and the caller keeps the local result | `verification_merge.py`, `claude_visual_transport.py`, `claude_settings.py`, `claude_capabilities.py`, `visual_composition.py` | `test_disagreement_never_passes_and_writes_a_review_record[local_pass_claude_fail, local_fail_claude_pass]`, `test_review_records_replay_and_refuse_a_conflict` |
| F2 | Existing test asserts a no-cloud request takes no cooldown slot and its attempts carry no trigger | test only | `test_planner_without_cloud_permission_never_escalates` |
| F3 | `_verify`: a window-routed job runs Claude only; `record_local` and the per-request call run only when not window routed | `visual_composition.py` | `test_window_routed_job_never_adds_a_per_request_call[before_reservation, after_dispatch]` |
| F4 | `escalation_job_id` mandatory when escalation is composed: `RequirementPlanningInvocation.escalation_job_id` refused before admission in `plan()`; `enhance()` refuses a missing id; one id passed by `correction_production` (`request.request_id` = the `create_job` id), `plan_generation_prompt`, `plan_caller_enhanced_keywords` (was a suffixed request id), `ImageGenerationClient.generate` | `requirement_planner.py`, `prompt_enhancement.py`, `correction_production.py`, `generation_planning.py`, `generation_retrieval.py`, `image_generation_client.py` | `test_planner_with_escalation_refuses_a_missing_job_id`, `test_enhancer_with_escalation_refuses_a_missing_job_id`, `test_one_job_id_spans_every_role`, `test_generation_planning_passes_the_job_id` |
| F4 sibling | `ClaudeEscalationPlannerProvider` reserved under `invocation.request_id`; now reserves under the job id (refuses when absent) with call id `escalation_call_id(prefix, job_id, request_id, trigger)` | `claude_requirement_provider.py` | `test_one_job_id_spans_every_role` (M8) |
| F5 | Planner records a window outcome only for `_ESCALATION_TRIGGER_OUTCOMES` or an untrusted complete ledger; enhancer only for `_LOCAL_MODEL_FAILURE_REASONS` (or a success); refusals record nothing and never escalate | `requirement_planner.py`, `prompt_enhancement.py` | `test_planner_refusals_never_enter_the_window_or_escalate[RATE_LIMITED, SAFETY_BLOCKED]`, `test_enhancer_refusals_never_enter_the_window_or_escalate[overloaded, setup_required, model_mismatch, evidence_write_failed]` |
| F6 | Three profile comments point to `configs/overlays/claude-escalation.example.yaml` | three profiles | grep: no `configs/claude-escalation` left outside the review file |
| F7 | Code order kept (the key loads before the reservation, so a key-load failure costs no reservation and needs no release); pre-mortem row 1.3 wording corrected | this file | `test_ledger_busy_timeout_refuses_without_dispatch` (unchanged) |

### Invariants

- **Merge (decision 242):** the merged report never passes a check that either verifier failed, and never passes a check that neither verifier judged. A check passes only if both passed, or the local verifier left it unverifiable and Claude passed it.
- **Binding:** a merged report is valid only if both verifiers bind the same source and candidate digests, planner ids and independence scope, under distinct evidence request ids; merged trust requires both verifiers to be trusted.
- **Disagreement:** counted as not passed (merged status fail); recorded before the merged report is returned, or the merge refuses. a2 claimed `apply_result_gate` could not accept it; that held only for checks the gate evaluates (review F1). From a3 the gate refuses a pass for any non-empty `provenance.escalation.disagreements` (see Attempt 3).
- **Job:** with escalation composed, every role of a job uses one caller-supplied `escalation_job_id`; nothing mints one. The per-job cap and the window see the job once.
- **Window:** only allowlisted local model failures enter the window or trigger escalation, in every role; a window-routed job makes exactly one Claude call per role and records no local outcome.

### Sibling sweeps

| Class | Forms probed | Result |
|---|---|---|
| Looser verdict wins | requirements, preservation goals, structural comparison, recommendation, new issues, uncertainties, NOT_APPLICABLE, trust and independence properties | all strictest-wins or union; trust and independence ANDed; NOT_APPLICABLE validated equal on both sides |
| Unjudged check passes | local unverifiable + Claude unverifiable; structural None on one side; canonical vs free-text uncertainty | kept unverifiable; None judged UNVERIFIED; only the canonical sentence of a filled check is resolved, free text stays (routes to review) |
| Evidence cross-binding | source digest, candidate digest, planner ids, scope, request ids, registry | all validated; another registry refused (`VerificationMergeError`) |
| Per-call job id | planner `plan()`, Claude planner provider reservation (found and fixed), enhancer, verifier, correction production, generation planning, caller-enhanced keywords (found: suffixed id), generation client | one id everywhere; scripts and `vlm_diagnostic` pass none and refuse if escalation is composed (fail closed) |
| Second call in a window-routed job | planner, enhancer, verification (found, fixed) | no per-request call after a window route in any role |
| Non-model failure counted | planner outcomes, enhancer reasons, verification `_LOCAL_FAILURE_CODES` (a1), audit (refused) | allowlists in all three roles |
| Stale overlay path | `configs/`, `docs/`, `src/`, `tests/`, `tasks/` | none left |

### Configuration audit delta

| Path | Committed / overlay | Validation | Override test | Refusal test | Literal class |
|---|---|---|---|---|---|
| `claude.escalation.budget.max_calls_per_day` | 10 / 10 (was 20 / 20) | unchanged (StrictInt 1..20, at least the job cap) | `test_escalation_value_override_and_refusal[budget.max_calls_per_day]`, `test_host_day_shares_fit_the_per_key_cap` | same (2, 21) | configurable host share; ceiling 20 safety-bound (per API key) |
| `claude.escalation.disagreement_directory` (new) | `./runs/claude-provider/escalation-disagreements` both | `str` 1..512, must be under `runs/` (`_under`), resolved by `ProjectPaths` with `approved_directories={"runs"}` at setup and write | `test_escalation_value_override_and_refusal[disagreement_directory]` (`./runs/escalation-review`) | same (`""`, `"runs"`, `"data/review"`, `"../runs/review"`, `"/runs/review"`, `"C:/runs/review"`, `5`); `test_review_records_replay_and_refuse_a_conflict` (`../outside`, `data/review` -> `ProjectPathError`) | configurable |

Retained literals in the changed path:

| Literal | Where | Class |
|---|---|---|
| `DISAGREEMENT_SCHEMA_VERSION = "claude-verification-disagreement-v1"` | `verification_merge.py:37` | protocol-bound |
| rank maps (pass 0, unverifiable 1, fail 2; accept/review/reject) | `verification_merge.py:39-58` | safety-bound (decision 242 order) |
| `"schema_version": "0.5"`, `"stage": "verify"` in the merged payload | `verification_merge.py:210-211` | protocol-bound (verification payload schema) |
| `GLOBAL_STRUCTURE_CHECK_ID = "global_structure"`, check kinds | `verification_contracts.py:338` | protocol-bound |
| `_LOCAL_MODEL_FAILURE_REASONS` | `prompt_enhancement.py:212` | safety-bound (only genuine local model failures escalate) |
| `"runs"` approved root for records | `claude_settings.py:186`, `claude_capabilities.py`, `verification_merge.py:259` | safety-bound (evidence stays under `runs/`) |
| `"visual_escalation_merge_refused"` | `claude_visual_transport.py` | protocol-bound (error code) |
| test values (`job-plan`, `job-v`, review dirs) | `test_claude_escalation.py` | test-only |

No `defect` literal found in the self-review.

### Hash scopes and pins (a2)

| Item | Old (a1) | New | Reason |
|---|---|---|---|
| `configs/dev.yaml` `runtime_config_sha256` | `fe25204d80eef82360ba7f8748234b33227ddc95822294edbc0c1bf03ce14a9e` | `d10ef3a047c1a2e9d74a80a988fc6d1df2389549f0054f11c39ee0231d23e4c7` | day share 10, `disagreement_directory` |
| `configs/linux-h200.yaml` `runtime_config_sha256` | `99a7bd6d2b40a14dbe9253a009b8ffbe4d66d9da621cebcdcdd2640dee215c78` | `9e93f4c4878f7e4b2237c8527bc852b20520bb6b419f90763238fa963ea0527b` | same |
| Other seven pins, gate BASE digests | unchanged | unchanged | no `claude` block |
| Five implementation hash scopes | | `verification_merge.py` added after `verification_contracts.py` in each list; scoped files changed | **Stale** again: requalify bound evidence before reuse; no recorded run rewritten |

### Checks (a2)

Same environment as a1, scratch under `.tmp/r3ce-a2/`, every pytest through `test_slot.py`, `-n 2`.

| Check | Result |
|---|---|
| `ruff format --check src tests scripts` | `651 files already formatted` (after one `ruff format`: 3 files reformatted) |
| `ruff check src tests scripts` | `All checks passed!` |
| `mypy src` | `Success: no issues found in 235 source files` |
| Delta suites (42 files: every file touching a changed module) | `2 failed, 2378 passed, 2 warnings in 470.92s`; the 2 failures were the dev and h200 pins, recomputed above |
| Final, on current bytes: `test_claude_escalation.py`, `test_claude_config.py`, `test_auto_reference_off_golden.py`, `test_evidence_hash_scopes.py`, `test_verification_contracts.py` | `296 passed in 122.94s` |

### Mutants (a2)

Copied allowlisted tree (`src`, `tests`, `prompts`, `configs`, `contracts`, `scripts`, `tasks`, plus `pyproject.toml` for the pytest configuration) under `.tmp/r3ce-a2/mut-tree`; focused `-k` selections of `test_claude_escalation.py`; every baseline exit 0. Report `.tmp/r3ce-a2/mutants-report.json` (kept).

| Mutant | Change | Result |
|---|---|---|
| M1 | `_choose`: Claude fills a local gap even when unverifiable itself | killed (1 failed) |
| M2 | disagreement set `{0, 2}` -> `{1, 2}` | killed (2 failed) |
| M3 | the looser verdict wins | killed (2 failed) |
| M4 | merged trust ignores the local verifier | killed (1 failed) |
| M5 | `_verify` drops the `not window_routed` guard (F3) | killed (2 failed) |
| M6 | planner treats every outcome as a model failure (F5) | killed (1 failed) |
| M7 | enhancer drops the reason allowlist (F5) | killed (2 failed) |
| M8 | Claude planner provider reserves under the request id (F4 sibling) | killed (1 failed) |

### not_run (a2)

| Item | Reason |
|---|---|
| Full suite, Windows plus Ubuntu CI | Worktrees never run it (decision 120); PM at code freeze and the R3 batch merge |
| Live Claude call, GPU, live local VLM | Not authorized; tests use dummy keys and fake transports (contract evidence, not live) |
| Hypothesis `explore` profile | Reviewer's hunt (decision 130); the `ci` profile ran |
| `ImageGenerationClient.generate` job-id pass-through test | Covered by code reading only (one keyword pass-through to `enhance`); the enhancer refusal and `test_one_job_id_spans_every_role` cover the receiving side |
| `generation_acceptance.py` wiring | File not in this branch; GEN-PIPELINE must pass one `escalation_job_id` to `plan_generation_prompt`, `plan_caller_enhanced_keywords`, `generate` and the verifier |
| `configs/README.md` overlay entry, `implementation-notes.md`, README | Deferred to acceptance (decision 113); N070 and the note index were updated in a2 because the brief asked for the per-key share in docs |
| Pre-existing failures from a1 (`test_vlm_diagnostic_config`, `test_weellm_runtime_pin`) | Not re-checked; outside the delta |

### Residuals (a2)

- R6: free-text local uncertainties survive a fill, so a merged report with them routes to review even if every check passed (conservative).
- R7: a window-routed verification is Claude-only (local not run, a1 correction 5); it is not a merge, so no disagreement can arise there.
- R8: disagreement records are written only after full validation; a crash between the write and the caller's use leaves a record for a result that was not returned (harmless; the record is still a true disagreement).

### Handoff (a2)

- **Current status:** IMPLEMENTING complete for attempt 2; ready for the delta re-review. Committed as `ac7f222` on `r3-claude-escalation-20261010` (base `89265eb`); delta re-review FAIL (F1), fixed in Attempt 3.
- **What was already done:** decisions 241 and 242, F2-F7 plus the F4 planner-provider sibling, N070 and index, pins, hash-scope lists; ruff, mypy, delta tests, 8 mutants (all killed); scratch cleaned except `.tmp/r3ce-a2/mutants-report.json`.
- **What the next agent must do:** re-reviewers check only the delta (`git diff 89265eb ac7f222`) against the fix table and invariants, focusing on `verification_merge.py`, `VerificationEscalation` validators and `_labelled` in `claude_visual_transport.py`. PM: tell GEN-PIPELINE to pass one `escalation_job_id` through every role; at acceptance update `configs/README.md`, `implementation-notes.md`, R-240/R-236 status; requalify evidence bound to the five scopes.
- **What must not be repeated:** the a1 base-extract check of pre-existing failures; mutant baselines (exit 0); re-deriving the merge truth table (the Hypothesis property covers all 3 x 3 combinations per check); a whole-tree mutant copy.

## Attempt 3

Developer, Sonnet 5.5 (`claude-sonnet-5-5`), effort high, worktree `r3-claude-escalation`, base `ac7f222` (a2). Input: `tasks/R3_CLAUDE_ESCALATION_A2_REVIEW_CLAUDE.md` (FAIL: F1 P2, F2/F3 wording) and the PM decision to fix the older whole-path gap in the same class. No live Claude call. Decision 242 / R-240 unchanged.

### Fix table

| Item | Class and root cause | Fix | Files | Tests |
|---|---|---|---|---|
| F1 | **A recorded disagreement passes because the consumer does not evaluate that check.** The merge judges `global_structure`; `verify_multipass_whole` built `ResultGateInput` without `require_global_structure`, so the gate skipped structure | **Invariant: no result with a non-empty `provenance.escalation.disagreements` is ever `passed_automated_checks`, on any gate path.** `_apply_result_gate` adds review reason `verifier_disagreement` before the pass return; all callers go through it (`apply_result_gate` wraps it; the three `ResultGateInput` builders are `correction_pipeline` x2 and `candidate_coordinator`) | `result_gate.py` | `test_gate_never_passes_a_report_that_records_a_disagreement[False,True]`, `test_merged_structure_disagreement_never_passes_when_structure_is_not_required`, property `test_merge_never_passes_a_failed_or_unjudged_check` now draws `require_structure` and `(preservation_mode, exact_pixel_evidence)` independently |
| Older gap (PM) | **A consumer ignores a check the verifier judged.** `verify_multipass_whole` ignored a local-only `changed` structure even without escalation | (a) the gate never ignores a structural comparison that reports a change: with structure not required it evaluates a present comparison and a `changed` verdict downgrades pass/review exactly as when required (unverified or unchanged and not required keeps the base decision and attaches no record); (b) the whole path now sets `require_global_structure` from the same regions the verification request carried (`whole_regions`, else the request regions), as the main path does | `result_gate.py`, `correction_pipeline.py` (`_requires_global_structure`) | `test_reported_change_is_never_ignored_when_structure_is_not_required[1-1,2-1,1-2]`, `test_unrequired_unverified_structure_does_not_block_a_pass`, `test_multipass_whole_never_ignores_a_reported_structure_change[False,True]`, `test_multipass_whole_gate_requires_structure_when_the_verifier_was_asked[False,True]` |
| Existing test | `test_a2_each_base_review_reason_survives_structure` took the unrequired gate with a present `changed` comparison as its "plain" base; it now strips the comparison for the base decision (the changed comparison is the new rule) | | | `test_semantic_default_a2.py` (111 passed) |
| F2 | Handoff text said staged at `89265eb` | Reworded: committed as `ac7f222` | this file | |
| F3 | Invariant text claimed `apply_result_gate` cannot accept a disagreement | Reworded with the a3 enforcement; N070 gains one sentence | this file, `docs/note/N070-claude-provider-implementation.md` | |

### Sibling sweep (gate inputs)

| Form | Result |
|---|---|
| `correction_pipeline.run` gate input | `require_global_structure=_is_global_edit(request)` equals the verifier scope; unchanged |
| `verify_multipass_whole` gate input | **gap, fixed** (derived from `whole_regions` or the request regions, same rule as `VisualVerificationRequest.requires_global_structure`) |
| `candidate_coordinator.py:1736` | always `True`; unchanged |
| Other callers of `ResultGateInput` or `apply_result_gate` in `src`, `scripts` | none (`git grep`); an injected `result_gate` replaces `apply_result_gate` only by explicit composition |
| Other unevaluated checks | optional checks give `optional_unresolved`; NOT_APPLICABLE is registry-forced equal; the recommendation is advisory; the disagreement reason covers any future unevaluated check |
| Gate switches in the property | `require_global_structure`, `preservation_mode`, `exact_pixel_evidence` drawn independently; `execution_status` stays READY (non-ready cannot carry a visual report) |

### Behaviour and evidence made stale

- A reported structural change on a non-global edit (comparison present, structure not required) now yields `not_completed` instead of ignoring it. Verifiers produce a comparison only when asked for one, so this reaches only multipass whole verification and any future caller.
- The multipass whole path with a **global** region now needs affirmative structure: a missing or unverified comparison gives `needs_review` instead of a pass. No recorded qualified run is rewritten. Any multipass whole-request run that included a global region and passed without structure evidence must be requalified.
- `result_gate.py` and `correction_pipeline.py` are in the same four hash scopes as a2 (`flux2_private_http`, `gemini_reference_smoke`, `images_edit_served_evidence`, `qwen21_qualification`): evidence bound to them stays stale (already stale from a2).
- Pins in `configs/` are unchanged (no config or `claude` block change).

### Configuration audit delta

No new setting, default or literal. `verifier_disagreement` is a registry reason code (protocol-bound); the reason ordering is unchanged. Test-only values in the new tests. Nothing to override.

### Checks (a3)

Same environment as a2, scratch under `.tmp/r3ce-a3/`, every pytest through `test_slot.py`, `-n 2` at most.

| Check | Result |
|---|---|
| `ruff format --check src tests scripts` | `651 files already formatted` |
| `ruff check src tests scripts` | `All checks passed!` |
| `mypy src` | `Success: no issues found in 235 source files` |
| Delta suites on current bytes: 42 files that mention `result_gate`, `correction_pipeline`, `verify_multipass` or `global_structure` (minus the two groups below), plus `test_claude_config`, `test_auto_reference_off_golden`, `test_verification_contracts`, `test_evidence_hash_scopes` | `1 failed, 5793 passed in 618.61s`; the failure is `test_support_preview_attempt2.py::test_all_query_and_response_identity_fields_remain_bound`, which fails identically on `ac7f222` sources (copied tree), so it is pre-existing and outside the delta |
| New and changed tests (`test_global_structure`, `test_result_gate`, `test_correction_pipeline`, `test_claude_escalation`, `test_semantic_default_a2`) | `217 passed` (first run) and `111 passed` for `test_semantic_default_a2` after its edit; all inside the 5793 above |
| Hypothesis `explore` on the gate property and the two new gate tests | `4 passed` |

### Mutants (a3)

Copied allowlisted tree (`src`, `tests`, `prompts`, `configs`, `contracts`, `scripts`, `tasks`, `pyproject.toml`) under `.tmp/r3ce-a3/mut-tree`; focused selections; one mutant at a time.

| Mutant | Change | Result |
|---|---|---|
| G1 | gate drops the `verifier_disagreement` review reason | killed (2 failed) |
| G2 | unrequired gate returns before evaluating a present comparison (old behaviour) | killed (1 failed) |
| G3 | unrequired gate also blocks on `unverified` | killed (1 failed) |
| G4 | whole path passes `require_global_structure=False` | killed (1 failed) |
| G5 | `_requires_global_structure` ignores `whole_regions` | survived first (no test with whole regions differing from request regions), then killed (1 failed) after `test_whole_request_structure_requirement_follows_the_verification_scope` |

### not_run (a3)

| Item | Reason |
|---|---|
| `test_images_edit_served_evidence.py` (30 failures) | Fails identically on `ac7f222` and on `2fa8308` sources in copied trees ("recorded with other listener settings"); not caused by this delta; PM to check in a real tree |
| `test_auto_reference_authority.py` revocation tests, `test_auto_reference_use_guard.py::test_revoked_references_never_reach_visual_verification` | Do not finish within 200-500 s, with and without this delta (copied `ac7f222` tree behaved the same); one xdist worker also died ("node down") on the use-guard test. Killed by me; not diagnosed; PM to run in the full suite. Other `test_auto_reference_*` files not in the 5793 (a8*, a9*, artifacts, atk_table, audit, client, config, consumer_lifetime, keywords, linearization, negation, reader_inventory, release_gate, safety, stage, synthesis, auto_references) do not mention the changed modules |
| Full suite, CI | PM-owned (decision 120) |
| Live Claude, GPU, network | Not authorized; fake transports and dummy keys only |

### Residuals (a3)

- R9: for a non-global edit, a verifier that returns a comparison anyway and reports `unverified` is ignored (structure not required); only `changed` blocks. A requirement for affirmative structure follows the verification request scope.
- R10: the gate trusts `provenance.escalation.disagreements` as recorded; a report whose label was built without the merge (a hand-made label) is trusted as written. Labels are only produced by `_labelled` after the merge and revalidated (`VerificationEscalation` validator).

### Handoff (a3)

- **Current status:** IMPLEMENTING complete for attempt 3; ready for the delta re-review. Staged with `git add` (including the a2 review file), not committed, on `r3-claude-escalation-20261010` over `ac7f222`.
- **What was already done:** F1 enforced at the gate for every gate path; older whole-path structure gap fixed (gate never ignores a reported change; whole path requires structure when the verifier was asked); F2/F3 wording; N070 sentence; property now draws every gate switch; ruff, mypy, delta tests, 5 mutants (all killed); scratch removed.
- **What the next agent must do:** re-reviewers check `git diff ac7f222` against the fix table: `result_gate.py` (`apply_result_gate`, `_apply_result_gate`), `correction_pipeline.py` (`verify_multipass_whole`, `_requires_global_structure`). PM: requalify evidence bound to the four hash scopes and any multipass whole-request run with a global region; at acceptance update `configs/README.md`, `implementation-notes.md`, R-240/R-236 status; check the not_run items above in a real tree.
- **What must not be repeated:** the pre-existing failures above; the a2 merge truth table; mutant baselines; a whole-tree copy.

