> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R3-EDIT-CLOUD-ARM task (decisions 429, 412, 423, 427, 236; R-261, R-225)

Template: [AGENT_TASK_TEMPLATE.md](AGENT_TASK_TEMPLATE.md). Role: implementer. Branch `r3-edit-cloud-arm-20261018`
from batch `2d9d0059`. High-risk (authorization of cloud calls): two reviewers follow. Trivial: no.
User words (429): "Mình nghĩ C nha 60 ngân sách ok nha" (option C: Haiku planning plus verification
for generation, and the edit-driver fix so the Haiku arm can run the edit jobs).

## Research evidence (targeted reads, code inspection only; nothing run)

| Question | Finding | Source |
|---|---|---|
| Why the guard exists | Added in the edit-flow e2e driver commit `a2a7b60d` (R3-METHOD-METRICS attempt 2) as "Safety-bound: the edit flow has no hosted-edit budget guard, so a plan never permits a paid cloud edit (the Claude escalation stays counted by its own ledger)". It runs in `parse_plan`, which has no profile, so it cannot tell a Claude-only profile from one with a Gemini editor. | `scripts/r3_e2e/run_generation_e2e.py:430-433, 475-476`; `git log -S` |
| Where `allow_cloud` goes | Plan policy -> `CorrectionPolicy` -> request. (1) `correction_production.py:1541` planning invocation (Claude roles need it); (2) `correction_runtime.py:2064` request permission must not exceed the deployment `policy.allow_cloud`; (3) `candidate_coordinator.py:2718` -> `best_effort_edit.choose_route`: a route with `cloud_boundary` runs only with it (and a call budget); (4) `correction_runtime.py:999` cloud editor reference binding; (5) `claude_count_route`, `claude_audit`, `claude_visual_transport`, `correction_review_operator:2045`. | files at those lines |
| Profile side of the arm | `config.py:9619-9639` already forces, for `merged_vlm_primary`: `merged_vlm.mode on`, `policy.allow_cloud` true, a planner with no Claude planner role and no Gemini fallback, `candidate_check structured_only`. `claude_settings.py:483-505`: role on exactly when `primary_vlm_arm` declared; escalation enabled; roles `merged_vlm`, `planner`, `prompt_enhancement` off. | those lines |
| Other cloud surfaces that `policy.allow_cloud` unlocks | enabled editor routes over a cloud boundary (`gemini_interactions`, third-party `openai_images_edit`; `EditorSettings.route_uses_cloud_boundary`, `config.py:4461`), `editor.gemini`, `vlm_diagnostic` (`config.py:11123`), cloud planner chain members `gemini`/`claude`/`claude_escalation` (`CLOUD_PLANNER_MEMBERS`, `config.py:4749`) and Gemini planner fallback, `verification.provider_id claude-api` (count route, `config.py:9718`), Gemini generator (`generation_pipeline`, already refused for edit plans). | lines cited |
| Hash scopes | `rg '"run_generation_e2e.py"' src` finds nothing; `edit_e2e_service.py` and `scripts/r3_e2e/*` are in no `IMPLEMENTATION_FILES` tuple. Hashed (do NOT touch): `config.py`, `claude_settings.py`, `correction_production.py`, `method_comparison.py` (tuples in `flux2_private_http.py`, `gemini_reference_smoke.py`, `images_edit_served_evidence.py`, `qwen21_qualification.py`, `embedding_live_smoke.py`, `gemini_smoke.py`). **A change confined to `scripts/r3_e2e/run_generation_e2e.py` plus tests/docs touches no hashed file.** | grep |

## Step 0

**1. Unknowns and failure modes**

- The guard is profile-less (`parse_plan`), also used by `register_arm_jobs.register` and `_preflight_refusal`;
  those have no profile. Relaxing it there alone would let any profile run `allow_cloud: true`.
- `allow_cloud` is a single bit that unlocks every cloud surface above; the arm must unlock Claude only.
- Not verified yet: `route_data_boundary` result for a `gemini_interactions` route (read in step 1, never assumed);
  that every `Claude` role other than the arm is legitimately "enabled by the profile" (brief: allowed).
- Plan edits must stay byte-stable for existing evidence: no new plan key (`_EDIT_PLAN_KEYS` unchanged).

**2. Questions (proposed answer in brackets; I proceed with it unless told otherwise)**

1. Where does the gate live? [Split. `parse_plan` stops refusing `allow_cloud: true` (it validates form only, so
   `register_arm_jobs` and the preflight can read the registered plan). The authority moves to one new
   profile-aware function `require_edit_cloud_permission(settings, policy)` called from `_require_edit_profile`
   before `CorrectionEditService.from_resolved`. Fail closed: any `allow_cloud: true` that does not pass it
   raises `E2EError`. `gemini_success_budget` stays 0.]
2. Is a Claude role other than the arm (e.g. count route, verification escalation) acceptable beside the arm?
   [Yes, only if the profile enables it: the brief says cloud permission reaches "only the Claude roles that profile
   enables". The gate does not enable or widen any role; it only refuses non-Claude cloud surfaces.]
3. Must the plan flag equal the profile `policy.allow_cloud`? [No new rule: runtime `_validate_request_policy`
   already refuses plan true over profile false; the arm validator already forces profile true. Plan false with
   the arm on stays accepted and unchanged (the merged step then refuses `claude_setup_refused`, as today).]

**3. Fail-closed allowlist invariant (also the top of the test file)**

`allow_cloud: true` in an edit plan is accepted only when ALL hold; otherwise `E2EError("plan_cloud_edit_unsupported")`
(one stable code, a distinct detail-free reason per failed rung is NOT exposed to keep the refusal text path-free):
(a) `settings.claude` exists, `enabled`, `escalation.enabled`, `escalation.roles.merged_vlm_primary.enabled`,
`escalation.primary_vlm_arm.declared`, and `escalation.triggers` contains `primary_vlm_route` where the model
exposes it; (b) `settings.policy.allow_cloud is True`; (c) `editor.gemini` absent/disabled and NO enabled route
with `route_uses_cloud_boundary` true or protocol `gemini_interactions` / backend `gemini`; (d) `vlm_diagnostic`
absent/disabled; (e) planner absent from `CLOUD_PLANNER_MEMBERS`, no Gemini fallback; (f)
`verification.provider_id == "qwen"`; (g) `generation_pipeline` disabled (already required). Anything unknown or
a missing attribute is a refusal (allowlist, no blocklist-by-name). `allow_cloud: false` path is byte-for-byte
unchanged.

**4. Attack catalogue (decision 428(1) style) -> tracked tests (attempt 1)**

| # | Class | Attack | Expected |
|---|---|---|---|
| A1 | Authorization | arm off (no `merged_vlm_primary`) + plan true | refused |
| A2 | Authorization | `claude` block absent / `enabled` false / `escalation.enabled` false + true | refused |
| A3 | Binding | `merged_vlm_primary` on but trigger label other than `primary_vlm_route` or `primary_vlm_arm` undeclared | refused |
| A4 | Cloud editor | arm on + enabled Gemini route / `editor.gemini` enabled | refused |
| A5 | Cloud editor | arm on + third-party OpenAI Images route; (same with `data_boundary` self-hosted -> accepted) | refused / accepted |
| A6 | Other provider | arm on + `vlm_diagnostic` enabled; Gemini planner fallback; cloud planner member; `verification claude-api` | each refused |
| A7 | Fallback | arm on + a disabled cloud route must NOT refuse (only enabled ones count) | accepted |
| A8 | Spelling/type | `allow_cloud` as `"true"`, `1`, `None` in the plan | still `plan_policy_invalid` (StrictBool), never accepted |
| A9 | Order | gate runs before the service is built: refused plan never calls `CorrectionEditService.from_resolved` | no composition |
| A10 | Scope | accepted plan keeps `gemini_success_budget == 0`; plan keys unchanged | holds |
| A11 | Profile-less readers | `read_plan`/`register_arm_jobs` accept a true plan; `run_live` is the refusing authority | both pinned |
| A12 | Unknown attribute | a settings object missing an expected attribute (e.g. future field) | refused (not an AttributeError leak) |
| A13 | Property | Hypothesis: for any generated combination of the six rungs, accepted iff all rungs hold | invariant |
| A14 | False plan | arm on + `allow_cloud: false` | unchanged (accepted at gate; no cloud permission) |

**5. Plan and finish line**

1. Read `route_data_boundary` (`config.py:4440-4460`), `ClaudeEscalationTriggers`, `vlm_diagnostic` /
   planner chain attribute names from installed source; no config edit.
2. Edit `scripts/r3_e2e/run_generation_e2e.py` only: drop the parse refusal and its comment at 475; add
   `require_edit_cloud_permission`; call it in `_require_edit_profile`.
3. Tests in `tests/unit/test_r3_e2e_edit_driver.py`: invariant docstring at the top; change the pinned row at
   line 354 (parse now accepts; move the refusal assertion to the gate table, same code string, not weakened);
   A1-A14.
4. `test_slot -n 2` on the changed test files; 3-6 mutants on a scratch copy (remove rung (c), drop the
   arm-on rung (a), invert (b), skip the gate call, loosen `is True`, accept missing attribute); ruff + mypy once.
5. Docs once at acceptance: `scripts/r3_e2e/README.md`, `docs/note/R3-haiku-primary-arm.md` (one line), and
   the task file audit. PM-owned files untouched.

Finish line: allow/refuse table green; the pinned test still refuses every case it refused before except the
arm-on case; ruff/mypy clean; `git diff --stat` shows no file in any `IMPLEMENTATION_FILES` tuple.

## Configuration impact

None for deployment values: no new profile field, plan key, default, budget or literal. The 60-call budget and
the arm window stay the existing `claude.escalation.primary_vlm_arm` profile values (decision 423/427). The gate
reads the loaded profile only. Literals retained: `plan_cloud_edit_unsupported` (protocol-bound code string),
`gemini_success_budget=0` (safety-bound: an edit plan never calls a hosted image model). Audit rows follow at
acceptance (override test: arm profile + true accepted; refusal tests: every refused rung).

## PM approval of Step 0 (go) and the changes it made

- Q2 widened: other Claude roles (verification escalation, count route) are allowed beside the arm. The
  allowlist became "every hosted surface the profile enables is a ledgered Claude one", so the rung
  "verifier is qwen" is now "verifier is `qwen` or `claude-api`". Evidence that Claude is budgeted:
  `claude_client.py:746-769` reserves price and count in the Claude ledger before any network I/O for every
  role, and `ClaudeSettings.ledger` is a required field. `claude-api` therefore spends inside a ledger: allowed.
  Non-Claude surfaces, from code: `VlmDiagnosticSettings.provider` is `Literal["gemini_developer_api"]`
  (`config.py:4964`); `gemini_interactions` routes are `third_party` by invariant (`route_data_boundary`,
  `config.py:4452`); planner chain member kinds `local_vlm|gemini|claude|claude_escalation`
  (`config.py:4731`); count routes are `vlm|claude|sam|agreement|none` (`config.py:6867`), all local or Claude.
- Q3: the runtime check that refuses a request wider than the deployment is `correction_runtime.py:2063-2074`
  (`_validate_request_policy`, "request cloud permission exceeds deployment policy"). The arm validator forces
  profile `policy.allow_cloud` true (`config.py:9628`). Test:
  `test_the_runtime_refuses_a_request_that_asks_for_more_cloud_than_the_deployment`.

## Steps

1. Driver (`scripts/r3_e2e/run_generation_e2e.py` only): `parse_plan` no longer refuses `allow_cloud: true`
   (form only). New `edit_cloud_permitted` (fail-closed allowlist, any unreadable field -> False),
   `require_edit_cloud_permission`; `_require_edit_profile` takes the plan and calls the gate before any service.
2. Tests (`tests/unit/test_r3_e2e_edit_driver.py`): invariant at the top; the pinned `allow_cloud: True` row
   replaced by strict-type rows (`"true"`, `1`, `None` -> `plan_policy_invalid`) and moved to the gate table
   (same code `plan_cloud_edit_unsupported`, every rung of `BREAKS`); Hypothesis property; real-settings cases;
   run-level cases (accepted on the arm double, refused before `from_resolved`, false plan unchanged).
3. Docs once: `scripts/r3_e2e/README.md` (edit flow paragraph), `docs/note/R3-haiku-primary-arm.md` (section).

## Result and checks

- Hashed files touched: none. `git diff --stat`: the driver, its test, the driver README and the arm note.
  The driver and `scripts/` are in no `IMPLEMENTATION_FILES` tuple; `configs/vast/l40s-remote.json:94` only
  names the script path. Window evidence is not invalidated.
- Attack catalogue -> tests: A1-A7, A12 -> `test_every_broken_rung_refuses_the_cloud_permission` (25 rows) and
  `..._ignored` (disabled surfaces accepted); A8 -> strict-type rows; A9 -> `test_run_live_refuses_a_cloud_plan_
  before_any_service_is_built`; A10-A11 -> `test_a_cloud_plan_parses_with_no_profile_...`; A13 -> Hypothesis
  property; A14 -> `test_run_live_keeps_the_false_plan_unchanged_on_the_arm_profile`.
- `test_slot -n 2` (no `step.ps1` running): edit driver + generation driver + arm report + method comparison
  files: `404 passed in 23.84s`.
- Mutants (scratch copy, `test_r3_e2e_edit_driver.py` only, `-x`): M1 arm role rung dropped, M2 deployment policy
  rung dropped, M3 editor boundary rung dropped, M4 gate call skipped, M5 planner member allowlist dropped, M6
  unreadable field accepted, M7 Gemini fallback ignored: **7 of 7 killed**.
- `ruff check`: `All checks passed!`; `ruff format --check`: `2 files already formatted`; mypy strict on
  `scripts/r3_e2e/run_generation_e2e.py`: `Success: no issues found in 1 source file` (CI mypy scope is
  `src/image_correction`, unchanged here).
- `not_run`: full suite (worktree rule), live runs, any provider call, the preflight path (unchanged code).

## Configuration audit

| Value | Config home | Example/profile | Override test | Refusal test | Literal class |
|---|---|---|---|---|---|
| Plan `policy.allow_cloud` | edit plan (`policy`, no default) | `r3-e2e-edit-plan.example.json` (false) | `test_run_live_runs_a_cloud_edit_plan_only_on_the_arm_profile` | `test_every_broken_rung_refuses_the_cloud_permission`, run-level refusals | configurable |
| Arm on / window / 60 calls | profile `claude.escalation.*` (decisions 423, 427) | `claude-haiku-primary-arm.example.yaml` | `test_the_real_haiku_arm_profile_is_permitted_without_a_gemini_adapter` | `arm role off`, `arm window undeclared`, real profile without the arm | configurable (unchanged) |
| Editor routes / `editor.gemini` | profile `editor.*` | dev profile | `disabled hosted surface is ignored` | `gemini route`, `gemini backend`, `third-party route`, `gemini editor on` | configurable |
| `gemini_success_budget=0` for edit plans | source | n/a | n/a | `test_a_cloud_plan_parses_with_no_profile_and_keeps_its_zero_hosted_image_budget` | safety-bound |
| `_EDIT_CLOUD_PLANNER_MEMBERS`, `_EDIT_CLOUD_ROUTE_BOUNDARIES` | source allowlists | n/a | `claude_escalation` member accepted | `gemini planner member`, `unknown planner member`, `unknown boundary` | safety-bound (fail-closed: unknown kinds refused) |
| `plan_cloud_edit_unsupported` | source | n/a | n/a | all refusals | protocol-bound |

## Open points for the PM

- The committed `dev` profile (and any profile that keeps the shared `editor.gemini` adapter enabled) is refused
  as committed; the window's edit profile must set `editor.gemini.enabled: false`. The brief and the PM answer
  both list `editor.gemini` as a refused surface, so I did not soften it; say if an enabled adapter with no
  enabled Gemini route should be allowed.
- `knowledge.embedding.provider: openai_embeddings` is a hosted surface that does not read `policy.allow_cloud`,
  so the flag does not open it; the gate does not look at it.
- The preflight and `register_arm_jobs` read the plan without a profile, so a refusal for a bad profile shows at
  `run_live`, before any service starts, not at the preflight.

## Sonnet review (fresh reviewer, read-only, single pass, decision 112; diff `2d9d0059..7f579e0c`)

**Step 0 (read-only role).** Unknown: whether any surface outside the gate's list reaches a non-Claude hosted
call under `allow_cloud`; whether the window edit profile passes. Questions: none open. Plan: enumerate surfaces
from code, check check/use binding, read the window profile keys, reason about tests and mutants.
**Execution limit:** a `step.ps1` run was active (PID 18436, `40-haiku-verify-gen`), so by the brief **no pytest,
mutant, ruff or settings-load probe was run**. Everything below is `reasoned` from code and profile keys.

**Verdict: no P0-P2. READY** (P3 notes below; the window profiles need one profile edit before use).

### Findings

| # | Sev | Where | Observed vs expected | Fix | Evidence |
|---|---|---|---|---|---|
| 1 | P3 (operational, not a code defect) | `configs/evaluation/r3-gen-8gb-w4-edit-haiku.local.yaml:534-535` (same in `...-haiku-global.local.yaml`) | `editor.gemini.enabled: true` (model, key file, 5 calls) with no Gemini route: the gate refuses the profile as committed, so the first edit run fails `plan_cloud_edit_unsupported`. Every other rung holds (keys: `verification qwen`, `vlm_diagnostic null`, `generation_pipeline.enabled false`, planner chain `local_vlm` with fallback off, no `gemini_interactions` route, six `openai_images_edit` routes `data_boundary: self_hosted`, `policy.allow_cloud true`, `merged_vlm.mode on`, role `merged_vlm_primary` on, arm declared with manifest). | Set `editor.gemini.enabled: false` in both local profiles. Safe by code: with no enabled Gemini route and fallback off, the adapter only supplies `transport_retries` (`candidate_coordinator.py:3601`), `max_calls_per_run` for the ledger (`requirement_runtime.py:194`) and the key for a Gemini planner (`:324`); `config.py:10611` demands it only for an enabled Gemini route. The edit changes the profile and runtime-config hashes: check that no preflight binding or evidence pins them. Keeping the gate fail closed (PM choice) blocks nothing else legitimate. | reasoned (settings load not run) |
| 2 | P3 | `run_generation_e2e.py:1840-1842` vs task audit row | Code comment classes `_EDIT_CLOUD_PLANNER_MEMBERS`/`_EDIT_CLOUD_ROUTE_BOUNDARIES` as protocol-bound; the audit table says safety-bound. The inline `{"qwen","claude-api"}` (`:1881`) equals `VerificationSettings.provider_id`'s `Literal` (`config.py:8586`), so it never refuses, and it has no class. | One class per literal (section 5): pick `safety-bound` for both allowlists, class the verifier set or drop it. | reasoned |
| 3 | P3 | `_enabled`, `:1845-1848` | The documented "a missing `enabled` field counts as on" is pinned by no row (every `BREAKS` block sets `enabled`). Mutant `getattr(block, "enabled", False)` would survive. Real models all carry `enabled`, so no reachable wrong result. | Add one row with `SimpleNamespace()` as `editor.gemini` (must refuse). | reasoned |
| 4 | P3 (doc) | `scripts/r3_e2e/README.md` edit-flow paragraph | "enables no hosted surface but ledgered Claude ones" is wider than the gate: operator-declared project services (VLM, SAM, `self_hosted` Images routes, the `openai_embeddings` knowledge service) are not inspected; none of them reads `allow_cloud`, and the route boundary is the operator's declaration (`route_data_boundary`, no address inference). | Say "no hosted surface that `allow_cloud` can open". | reasoned |

### Coverage

| Dimension | Result |
|---|---|
| 1 Surfaces (`rg allow_cloud src`, client modules, `config.py` provider literals) | Clean. Gemini editor route / `editor.gemini` / planner member and fallback / `vlm_diagnostic` / Gemini generator (`generation_pipeline`): refused. Third-party Images route (`data_boundary third_party`) and unknown boundary: refused; `route_data_boundary` error: refused (ConfigurationError is a ValueError). Claude roles (planner, count, verification `claude-api`, audit, merged): each call reserves price and count in the Claude ledger before network I/O (`claude_client.py:746-769`); `ClaudeSettings.ledger` is required; `base_url` must be HTTPS (`claude_settings.py:616-633`). Not reached by `allow_cloud` and not inspected: VLM, SAM, DINO, OCR, `openai_embeddings` (Qwen3 embedding served by the project, service key), project editor routes. Correction composition has no OCR, knowledge, embedding or reference-generation client; those sit in generation or in their own services. No profile found that passes the gate and reaches a non-Claude hosted call. |
| 2 Check vs use | Clean. `_require_edit_profile(resolved, ...)` and `CorrectionEditService.from_resolved(resolved)` take one frozen `resolved`; no reload between (`:2011`, `:1964`). The `service_client` refusal runs first. Plan policy is capped by the runtime check `correction_runtime.py:2063-2074`. |
| 3 False plan, readers | Clean. The gate returns before reading the profile when `allow_cloud` is false; `read_plan` in `register_arm_jobs` and `_preflight_refusal` admit a true plan but only `run_live` composes a service, and it calls the gate first. `gemini_success_budget=0` kept. |
| 4 Window profile | Passes every rung except `editor.gemini.enabled` (finding 1). Arm validators already force fallback off, `allow_cloud` true and the manifest (all-or-none, `claude_settings.py:429-466`). |
| 5 Tests fail without the change | Reasoned: without the gate hunk `edit_cloud_permitted`/`require_edit_cloud_permission` do not exist and the parse test for a true plan fails; removing only the call fails `..._refuses_a_cloud_plan_before_any_service_is_built`. Not run. |
| 5 My mutants (all `not_run`, expected outcome from the rows) | M-a add `third_party` to the boundary set: killed by `third-party route`. M-b planner `<=` to `&`: killed by `gemini planner member`. M-c drop the pipeline rung: killed by `generation pipeline on`. M-d `_enabled` missing field off: survives (finding 3). |
| 5 Literals, docs | Findings 2 and 4; other docs (README, arm note, task audit) match the code. |
| Lifecycle, secrets | Clean: the gate runs before any service, key read or process; no new file, key or field. |

Cleaned: no scratch created; no process started.
