> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R1 Gemini minimal GenerateContent paid diagnostic

## Task brief

- **Task name:** R1-GEMINI-MINIMAL-GENERATE-PROBE.
- **Responsible role:** PM implementation/operator with independent QA before live execution.
- **Task difficulty and assigned model:** Hard paid-call accounting/transport task; PM owns the authorization boundary and uses high reasoning effort.
- **Reasoning effort and reason:** High because the test must isolate key/model generation from the full request while consuming exactly one durable planner slot and never leaking provider data.
- **Objective:** Build and run one opt-in, account-bound, minimal `gemini-3.1-flash-lite:generateContent` probe with test-owned text only, no source image, system instruction or response schema, to determine whether the configured key/model can generate at all. The user explicitly assigned planner slot eight to this diagnostic and reserved slot nine for the Qwen-first pipeline.
- **Current status:** Sprint 5/6 `TESTING`; real planner ledger seven failed/nine authorized, image ledger four completed/five authorized. Full pipeline slot seven returned HTTP 400; exact cause unknown. No minimal probe has run.
- **What was already done:** Offline schema/request fixes and safe error classifiers are tested. A `models.get` metadata read succeeded historically but does not validate `generateContent`. User chose the minimal probe over another full-pipeline call for slot eight.
- **Scope and affected files:** New opt-in project Python module/CLI for a single text-only request, an atomic expected-sequence guard in `GeminiCallLedger.reserve`, focused no-network tests, this task, plan/status/notes and test report. Reuse `GeminiCallLedger`, `SecretLoader`, validated R1 profile/model/deadline and pinned `google-genai` single-attempt HttpOptions. Do not change correction runtime, editor, default profile, prompt contract or Qwen ordering.
- **Expected output:** Sanitized report containing probe ID, ledger sequence, one claimed physical attempt, accepted/failed/timeout category and HTTP status plus fixed diagnostic labels; no prompt, response content, key or raw provider error. Test-owned ledger proves one request/settlement and idempotent replay rejects transport.
- **Acceptance criteria:** Offline pinned-SDK mock transport shows exactly one `generateContent` request with text only and no image/systemInstruction/responseSchema/candidateCount; retryable 429 and HTTP 400 still use one physical attempt; prior seven-row ledger remains intact, slot eight is charged once, image role unchanged, slot nine reserved. Local secret loader reads only at runtime and never logs. Success proves only minimal generation access, not planner schema/pipeline compatibility or image editing. Failure returns redacted status. Every client closes and no service/GPU remains.
- **Constraints and security cautions:** No real key contents in agent/shell output, no raw response text or provider body persisted, no direct SDK call bypassing ledger. All cache/temp under project root, `.venv` only. The actual live call occurs only after focused/full gates and independent QA. No second call or automatic retry in this task.
- **What must not be repeated:** Do not use the remaining Gemini image-edit call, consume slot nine, change original prompt/source evidence, or call a minimal response an E2E pass.

### Configuration impact

- Existing validated `requirement_planner.gemini_fallback.model`, `gemini_planner_logical_call_limit`, `gemini_call_ledger_path`, `request_timeout_seconds`, `gemini_fallback.transport_retries`, deployment `policy.allow_cloud` and `editor.gemini.api_key_file` in `src/image_correction/config.py` and `configs/r1-gemini-planner-e2e.example.yaml` are consumed unchanged. The probe refuses a disabled fallback, missing cloud permission, nonzero configured transport retries or non-nine evaluation ceiling. The fixed atomic `expected_sequence=8` is an explicit authorization/safety invariant for this one user-approved diagnostic; it is not a reusable deployment setting or a new general Gemini default.
- No device/GPU, RAM/VRAM, worker/batch/concurrency, image geometry, sampling, reference, editor, model path, download, cache/temp/output or lifecycle setting changes. Client close is mandatory. Fixed minimal prompt and one-attempt behavior are test/protocol-bound, not user deployment choices. CLI `probe_id` is a validated idempotency key, not an operational default.
- Tests must cover non-default probe ID, model/deadline/ledger propagation, invalid profile/ID, one transport attempt on success and 400/429, idempotent repeat, cancellation/cleanup and redaction.

## Completion report

- **Work completed:** Implemented opt-in text-only probe and atomic slot-eight reservation; added no-network pinned-SDK and cancellation tests; ran exactly one user-approved live diagnostic.
- **Result and evidence:** Focused probe/ledger tests passed 44 with one Windows symlink skip. The full stable-tree Windows suite passed 2,476/17 skips at 85.12% branch-aware coverage; Ruff/Flake8/strict mypy (114 source modules), compileall, pip check and synchronized rules passed. Independent GPT-6 Luna QA found a slot-nine leakage risk in the first draft; after the atomic guard and stronger cancellation test, re-review found no scoped P0–P2. The real minimal text-only `generateContent` returned `generated` on sequence eight in one physical attempt; post-call ledger integrity is `ok`, planner 7 failed + 1 completed of 9, image 4 completed of 5. No service or GPU process remains.
- **Important changes and reasons:** `gemini_planner_protocol_probe.py` sends only fixed test-owned text and emits a redacted result. `GeminiCallLedger.reserve(expected_sequence=8)` validates the slot under its write transaction; a competing eighth reservation cannot cause this probe to dispatch ninth. The existing validated profile, secret loader and one-attempt HttpOptions remain the source of truth.
- **Problems, risks and remaining work:** The SDK emitted a non-secret advisory about direct automatic function calling; this diagnostic did not request tools. The probe establishes key/model text-only generation access, but the full planner request still returned HTTP 400 in slot seven, so its exact rejected field remains unknown. Slot nine stays reserved for Qwen-first pipeline only after offline request-shape diagnosis; no edit E2E or quality pass exists.

### Configuration audit

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Non-default override or failure test | Retained-literal class |
|---|---|---|---|---|---|
| Model/provider/credential | `requirement_planner.gemini_fallback.model`, `editor.gemini.api_key_file`, `policy.allow_cloud` | Profile/model/enable/cloud checks; opaque `SecretLoader` | R1 evaluation YAML | Invalid profile/ID stops before credential/transport; mock factory checks exact model/key handoff | Configurable model/credential; approved model ID artifact-bound |
| Ledger/call ceiling/idempotency | `gemini_planner_logical_call_limit`, `gemini_call_ledger_path`, CLI `probe_id` | Validated nine-call ceiling, bounded ID; atomic `expected_sequence=8` | R1 evaluation YAML | Seven-row history yields eighth; competing eighth blocks without ninth; replay no transport | Configurable ceiling/path/ID; slot eight authorization safety-bound |
| Request deadline/retries | `requirement_planner.request_timeout_seconds`, `gemini_fallback.transport_retries`, `correction.cloud_budget.max_safe_transport_attempts` | Positive bounded timeout, configured zero retries and one attempt required | R1 evaluation YAML | Non-default 42-second timeout reaches SDK; HTTP 400/429 each one request | Configurable timeout/retry policy; one physical call authorization safety-bound |
| Fixed minimal diagnostic payload | No setting | Literal fixed test-owned text; no image/schema/system instruction | Task-owned probe | Pinned-SDK mock verifies exact text-only wire and absent extra fields | Test/protocol-bound diagnostic literal |
| Client lifecycle and redacted result | Existing runtime lifecycle rules | Async/sync close, settled terminal state, fixed result fields | Task-owned probe | Cancellation asserts `cancelled`, one attempt and both closes; error sentinel absent | Safety-bound cleanup/redaction |

## Handoff

- **Current status:** This diagnostic `DONE`; Sprint 5/6 remain `TESTING`.
- **What was already done:** User-selected slot eight returned a minimal text-only generation through the real key/model in one physical attempt. Planner ledger is eight/nine, image four/five; no full edit reached an editor.
- **What the next agent must do:** Compare pinned-SDK full planner wire with documented Google request semantics offline, then use slot nine only for an explicitly scoped Qwen-first pipeline test when justified. Keep full E2E and human quality gates separate.
- **What must not be repeated:** Do not rerun this probe with another ID, bypass the ledger, use image-edit budget or call text-only success a planner/full-flow pass.
