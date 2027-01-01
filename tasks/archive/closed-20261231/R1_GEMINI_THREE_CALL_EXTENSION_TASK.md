> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R1 Gemini planner three-call extension and safe live diagnostic

## Task brief

- **Task name:** R1-GEMINI-THREE-CALL-EXTENSION.
- **Responsible role:** PM implementation; independent QA after focused tests.
- **Task difficulty and assigned model:** Medium safety-sensitive integration; primary PM performs the bounded change directly.
- **Reasoning effort and reason:** High review depth because the setting controls paid calls and the next HTTP 400 must not waste another allowance without safe diagnostics.
- **Objective:** Add exactly three user-approved Sprint 5 Flash-Lite planner logical calls to the existing six-call durable history, while keeping the separate five-call image-edit ceiling and fail-closed accounting unchanged. Retain a safe structured field-path category if a future provider request is rejected.
- **Current status:** Sprint 5/6 `TESTING`; after one supervised evaluation, the real ledger has seven failed planner calls of nine authorized and four completed image calls of five authorized. Two planner slots remain held.
- **What was already done:** User confirmed the new allowance is planner-only, cumulative nine, and the last Gemini image call is unchanged. The pinned-SDK offline mock no longer emits `additional_properties`; this is not live proof. Existing error handling logs HTTP status only and never logs raw provider detail.
- **Scope and affected files:** `gemini_call_ledger.py`, `config.py`, the one explicit Sprint 5 planner evaluation YAML, focused ledger/config/provider tests, the implementation plan, task/status/context, and relevant configuration documentation. Other profiles stay at six. No editor code, secret handling, Qwen order, retry policy or service topology change.
- **Expected output:** A validated explicit nine-call evaluation profile using the same ledger path, existing six reservations preserved, 7–9 admitted once each and 10 rejected; default profiles remain capped at six. Safe rejection metadata is emitted only from structured, allowlisted fields, otherwise only HTTP status/category.
- **Acceptance criteria:** Non-default/failure/concurrency tests cover durable history, lower-profile fail-closed behavior, separate image cap, profile limit nine and invalid ten; mock errors prove no raw message/body, credential or arbitrary field is logged. Full Windows/static gates and independent QA precede a single bounded live probe. A live call, if later run, is one physical attempt and cannot be automatic retry.
- **Constraints and security cautions:** No ledger reset/fork, no reading `.secrets/`, no logging provider bodies/prompts/images, no cloud call while implementing or testing. Use the project `.venv` with project-local cache/temp. The extension expires with Sprint 5 evaluation; future profiles require explicit new authorization rather than inheriting nine.
- **What must not be repeated:** Do not count image-edit allowance as planner budget, spend all three calls merely because they exist, or claim the offline schema patch solved historical HTTP 400.

### Configuration impact

- Changed operational value: `requirement_planner.gemini_planner_logical_call_limit` in `config.py`, backed by the `GeminiCallLedger` maximum. Raise its user-approved safety maximum from six to nine while retaining the six-call default and all non-evaluation YAML values. Set only `configs/r1-gemini-planner-e2e.example.yaml` to nine. The same project-local SQLite path, identity/generation checks and historical reservations remain authoritative.
- Unchanged: model identity, provider, endpoint, credential path, cloud consent, device/GPU, RAM/VRAM, worker/concurrency limits, image geometry, inference temperature, Qwen-first trigger, retries, deadlines, cache/temp/output paths and idle lifecycle. The image-edit role stays capped at five. The safe structured rejection-field allowlist is a security/protocol invariant, not a user-controlled logging option.
- Tests must exercise explicit nine versus default six, invalid ten, retained six-row history and separate image role, plus a malicious unstructured provider message and field path that cannot appear in logs.

## Completion report

- **Work completed:** Raised only the explicit Sprint 5 R1 planner profile from six to nine and the validated ledger/config safety maximum to nine; retained the constructor default and all other profiles at six. Added fixed-vocabulary structured `BadRequest.fieldViolations` diagnostics, test-owned six-to-nine history and four-caller contention tests, invalid-limit tests and image-role separation. Independent GPT-6 Luna QA found no scoped P0–P2. One supervised Qwen-first/Gemini-fallback job used slot seven and stopped at HTTP 400 without an editor candidate.
- **Result and evidence:** Focused budget/config/provider tests passed 181/one Windows symlink skip at the initial checkpoint; independent QA's four-module run passed 207/one skip. The final stable integrated Windows suite after the related inactive-history and classifier follow-ups passed **2,468 tests/17 skips** at **85.15% branch-aware coverage**. Ruff check/format, Flake8, strict mypy over 113 source modules, compileall, pip check, synchronized rules and diff check passed. Real ledger integrity remained `ok`, planner failed 6→7 (one physical attempt), image stayed four completed. No ledger reset or secret contents were accessed.
- **Important changes and reasons:** Nine is an explicit user-approved Sprint 5 cost ceiling, not the default or a target. The historical six rows remain in one SQLite ledger; only slots seven through nine are newly available to the evaluation profile. Raw provider errors remain unlogged.
- **Problems, risks and remaining work:** Gemini slot seven still returned HTTP 400 and no structured field path; exact cause and full E2E remain open. Slots eight/nine are held. A separate P1 inactive-history availability fix was required after seven calls; see `R1_GEMINI_INACTIVE_HISTORY_TASK.md`. Ubuntu CI and the wider uncommitted worktree are not yet delivered.

### Configuration audit

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Non-default override or failure test | Retained-literal class |
|---|---|---|---|---|---|
| Planner cumulative ceiling | `requirement_planner.gemini_planner_logical_call_limit` | `StrictInt` 1–9 and ledger-selected atomic cap; default remains six | R1 planner E2E profile nine; all other profiles six | Config accepts non-default 4/9 and rejects 0/10/bool/float; test-owned six-history restart admits 7–9 once, rejects 10 and concurrent fourth caller | Configurable; nine is approved safety maximum |
| Structured provider rejection diagnostic | Fixed `google.rpc.BadRequest` field-path allowlist | Bounded typed details/violations, anchored finite path vocabulary; otherwise `unavailable` | No setting; protocol/security invariant | Synthetic accepted, unknown, malicious and overlong field tests; caplog excludes fake key/body | Safety-bound |
| Image-edit ceiling | Existing separate `GeminiCallRole.IMAGE_EDIT` ledger limit | Independent maximum five | All profiles unchanged | Test-owned fifth image allowed/sixth rejected while planner limit nine; real role remains four completed | Configurable / approved safety maximum; unchanged |

## Handoff

- **Current status:** Allowance/configuration slice reviewed and tested; Sprint 5/6 remain `TESTING`, planner seven failed/nine authorized.
- **What was already done:** User-approved +3 planner-only ceiling, same-ledger migration/atomic tests, independent QA, full Windows gates and one supervised slot-seven failure.
- **What the next agent must do:** Diagnose HTTP 400 without unbounded provider calls, obtain a true generation-miss pair for edit-quality E2E, and retain remaining two calls until an evidence-led probe is justified.
- **What must not be repeated:** No ledger reset, raw provider logging, implicit profile promotion, fabricated edit pass or spending the remaining image-edit call as planner capacity.
