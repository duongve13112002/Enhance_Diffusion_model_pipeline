> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R1 request-level cloud planner consent gate

## Task brief

- **Task name:** R1-PLANNER-REQUEST-CLOUD-CONSENT.
- **Responsible role:** Developer (GPT-6 Sol); independent PM review.
- **Task difficulty and assigned model:** Hard security-sensitive runtime gate; GPT-6 Sol.
- **Reasoning effort and reason:** High; consent must bind the exact correction request without weakening Qwen-first behavior or durable audit evidence.
- **Objective:** A profile-level `policy.allow_cloud: true` must not permit Gemini planner fallback for a correction request whose own `policy.allow_cloud` is false.
- **Current status:** `REVIEWING`; the request-level consent gate and focused CPU checks are complete. No live Gemini call occurred.
- **What was already done:** Independent QA traced `CorrectionRuntime.execute_planning` to `RequirementPlannerService`: profile enables fallback but the planner does not inspect request-level cloud consent. A distinct one-attempt evaluation profile now exists and is config-valid; the shared ledger still has planner 3/image 4 prior calls.
- **Scope and affected files:** `correction_runtime.py`, planning invocation/coordinator/planner boundary as needed, focused security tests, this task handoff. Preserve public wire semantics and all existing user-controlled limits.
- **Expected output:** Fail-closed request-bound planner fallback eligibility with Qwen always first and up to one repair; false-consent requests never reserve or call Gemini, true-consent requests may fall back only at existing triggers. Provenance/ledger evidence remains truthful.
- **Acceptance criteria:** Tests covering profile true + request false (no Gemini reservation/provider call), profile true + request true (eligible fallback), profile false + request true (existing rejection), schema 0.5 and 0.6 if both flow through this boundary, plus concurrency/cancellation where relevant. Ruff/Flake8/mypy/focused tests pass; no new implicit defaults.
- **Constraints and security cautions:** Do not read `.secrets/` contents or call paid provider. No hidden fallback, prompt rewriting, silent cloud transfer or relaxation of security gate. Use test doubles only in tests. Stop any services started.
- **What must not be repeated:** Do not change the cumulative paid limit, editor route, Qwen-first order, or mark HTTP acceptance as E2E success.

### Configuration impact

No new setting. Existing `policy.allow_cloud` in `config.py` and every request policy in contract schemas are the validated sources of truth; the production boundary must consume both. The evaluation profile declares true, the baseline profile false, and tests must override/fail on false per-request consent. All model/provider/paths/device/resource/concurrency/inference/timeout/lifecycle values remain unchanged. Any retained runtime literal must be classified protocol- or safety-bound.

## Completion report

- **Work completed:** Added a required strict `allow_cloud` field to the internal planning invocation, copied it from the validated correction request in production, checked its identity at the correction gate, and required it before planner fallback dispatch. Qwen's normal attempt and one bounded retry remain unchanged.
- **Result and evidence:** CPU tests cover denied and approved consent, durable Gemini planner reservation count, concurrent requests with different consent, strict invocation validation, profile denial, and schema 0.5/0.6 production projection. Focused and adjacent service/API suite: 168 passed. Ruff check and format, Flake8, and strict mypy on the changed source files passed. No paid provider, GPU, or live model test was run.
- **Important changes and reasons:** Request consent is carried on the frozen, validated internal invocation and compared against the request before planning, so an enabled deployment profile cannot authorize cloud transfer for a request that denied it. The fallback check precedes `GeminiLedgerPlannerProvider.complete`, where a durable reservation and provider dispatch occur.
- **Problems, risks and remaining work:** PM should review and integrate the shared worktree, run any broader release gates, then decide whether to resume the paid E2E evaluation. This task made no configuration, budget, endpoint, or lifecycle changes.

### Configuration audit

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Non-default override or failure test | Retained-literal class |
|---|---|---|---|---|---|
| Planner cloud consent | Deployment `policy.allow_cloud` (`config.py`) and request `policy.allow_cloud` (`contracts.py`), projected as required `RequirementPlanningInvocation.allow_cloud` | Strict booleans; production gate requires invocation/request equality; deployment rejects request permission escalation; planner checks request consent before fallback | `configs/r1-gemini-planner-e2e.example.yaml` true; `configs/dev.yaml` false | `test_request_consent_controls_durable_gemini_reservation` tests false -> zero and true -> one reservation; `test_profile_without_cloud_permission_rejects_cloud_request`; production projection tests cover both values on schema 0.5/0.6; `test_planning_invocation_requires_explicit_strict_cloud_consent` | Configurable value; required-field and conjunction checks are safety-bound |

Retained runtime literals: the planner provider kind, fallback attempt kind, and existing wire/schema identifiers are protocol-bound; this change introduces no numeric operational literal or hidden default. All other model, path, device, concurrency, inference, timeout, and lifecycle settings remain unchanged.

## Handoff

- **Current status:** Request-level consent fix is implemented and focused CPU checks pass; PM review and broader release gates remain.
- **What was already done:** Independent QA reproduced the defect; this task bound request consent through production invocation, gate validation, and planner fallback dispatch, then verified zero/one durable reservations under false/true request consent. No paid call or secret inspection occurred.
- **What the next agent must do:** Review the scoped changes and audit, run broader release checks if appropriate, and perform paid E2E preflight only under the separate authorization and evaluation task.
- **What must not be repeated:** Do not repeat the consent implementation or focused CPU tests without a code change; do not change the cumulative paid limit, editor route, Qwen-first order, or inspect secrets.
