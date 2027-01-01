> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R1 one-call planner extension after tag-gate repair

## Task brief

- **Task name:** R1-GEMINI-ONE-CALL-12-EXTENSION.
- **Responsible role:** Primary PM direct implementation after the GPT-6 Luna assignment remained `pending_init`; independent QA before paid use. No Luna implementation result is claimed.
- **Task difficulty and assigned model:** Medium bounded accounting/configuration task; PM direct execution to avoid the agent initialization delay.
- **Reasoning effort and reason:** Medium with deliberate paid-call review; small surface, but inactive history and shared image ledger must remain fail-closed.
- **Objective:** Raise only the explicit R1 evaluation planner ceiling from cumulative eleven to twelve, preserving all eleven real reservations and separate image-edit five-call maximum. This authorization adds at most one paid planner attempt and spends none during implementation.
- **Current status:** Sprint 5/6 `TESTING`; real planner 11/11 (eight failed full, three completed text/multimodal/full-prompt-only calls), image-edit 4/5. User approved one additional planner call only after the tag gate is fixed and QA passes.
- **What was already done:** Eleven-call extension and slot-ten probe passed QA; slot eleven full Qwen-first reached a structurally valid Gemini payload but local semantic coverage failed. The existing SQLite ledger must remain the sole accounting source.
- **Scope and affected files:** `src/image_correction/config.py`, `gemini_call_ledger.py`, only `configs/r1-gemini-planner-e2e.example.yaml`, focused config/ledger/runtime/probe tests, this task audit. Other checked-in profiles remain six; constructor default six; image-edit five. Update a one-time diagnostic probe test profile in memory if historical limit assumptions are tested. No provider or editor behavior changes.
- **Expected output:** R1 profile admits only planner sequence twelve once; thirteen fails before dispatch. Active lower-limit profiles still fail closed; inactive history up to twelve is read-only without transport. No real ledger write or provider call in implementation/tests.
- **Acceptance criteria:** Test-owned eleven-row history retained across reopen; sequence twelve one claim/idempotent, concurrent extra caller denied, sequence thirteen rejected; malformed limit/bool/float rejected, image role independent and 4/5 unchanged. Full configuration audit and independent QA before any live run.
- **Constraints and security cautions:** No secret access, real ledger mutation/reset/fork, model/GPU or cloud call. No automatic retry. Project `.venv` and local cache/temp only. The new cap is an approved safety maximum for this sprint, not a target or generic default.
- **What must not be repeated:** Do not copy user allowance into image role, broaden other profiles, bypass same ledger, or count code changes as full E2E.

### Configuration impact

- `RequirementPlannerSettings.gemini_planner_logical_call_limit` strict maximum becomes twelve; `GeminiCallLedger.GEMINI_PLANNER_CALL_SAFETY_MAXIMUM` becomes twelve while `GEMINI_PLANNER_CALL_LIMIT` constructor default stays six. Only the R1 evaluation YAML selects twelve. `gemini_call_ledger_from_runtime` continues forwarding the validated selected limit, with inactive-history safeguards. Tests must cover override eleven/twelve, invalid thirteen, real-history-shaped test-owned eleven rows, concurrency and image separation.
- No change to provider/model, credentials, endpoint, Qwen-first order, editor, retries/deadlines, device/GPU/RAM/VRAM, workers, image geometry, cache/temp/output or idle lifecycle. Prompt-only response-format mode remains selected only in R1. Existing shared ledger path remains project-local.

## Completion report

- **Work completed:** PM raised the hard planner safety maximum and strict configuration validator to twelve, selected twelve only in the R1 Gemini evaluation YAML, kept all other profiles and the constructor default at six, and updated test-owned historical slot-ten profile reconstruction. A new eleven-row-history test verifies exactly one twelfth reservation/transport claim with a concurrent loser, idempotent replay, thirteenth rejection and independent image role. Inactive-history/tamper tests now cover the twelve-row global maximum.
- **Result and evidence:** Focused Windows command over ledger/config/runtime and both diagnostic probes passed **188 tests/one expected symlink skip**; targeted Ruff, strict mypy and `git diff --check` passed. The first format check emitted a project-local Ruff cache access-denied advisory during concurrent work but exited zero; an explicit no-cache format recheck passed cleanly. No real ledger, credential, provider, model or GPU was touched by this implementation. Actual pre-change real ledger remained eleven used and image four used.
- **Important changes and reasons:** The one-call extension is explicit and bounded, preserving historical accounting and all image-edit capacity. It does not spend or guarantee success of planner slot twelve. PM took over this small task because the initially assigned GPT-6 Luna agent remained `pending_init`; no Luna implementation result is claimed.
- **Problems, risks and remaining work:** Independent QA, stable full-suite/coverage and exact read-only real-ledger preflight are required before the one new paid call. The tag gate must be fixed and reviewed first. Historical text-only/slot-ten diagnostic production commands remain one-time and are not reopened by the new limit.

### Configuration audit

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Non-default override or failure test | Retained-literal class |
|---|---|---|---|---|---|
| Cumulative planner limit | `requirement_planner.gemini_planner_logical_call_limit` in `config.py`, forwarded by `requirement_runtime.py` | Required `StrictInt` 1–12; bool/float/0/13 rejected | Only R1 Gemini E2E YAML selects 12; other checked-in profiles and constructor default stay 6 | `test_requirement_planner_profiles_reject_implicit_operational_defaults` checks default/non-default/invalid; new eleven-row ledger test admits only 12 and rejects 13 | Configurable selected value; twelve is approved safety maximum |
| Durable history and inactive profiles | `GEMINI_PLANNER_CALL_SAFETY_MAXIMUM` and `GeminiCallLedger.allow_inactive_planner_history` | One atomic role-specific reservation/claim; inactive lower profiles can read at most 12 used but cannot dispatch above selected cap | Same R1 project-local SQLite path; standard profiles lower | New eleven-row history/concurrent race/replay test; inactive twelve-row and tampered-thirteen tests | Safety-bound approved global maximum; path configurable and unchanged |
| Gemini image-edit role | Existing `GEMINI_IMAGE_EDIT_CALL_LIMIT` and `editor.gemini.max_calls_per_run` | Independent role ceiling five, unchanged | All profiles unchanged; real usage 4/5 | Existing fifth/sixth image test plus new twelfth planner test asserts image count remains four | Configurable lower limit/approved safety maximum; unchanged |
| Historical slot-ten probe test profile | Test-only in-memory `ResolvedRuntimeSettings` copy | Reconstructs prior 11-call profile without editing current R1 YAML or real ledger | `tests/unit/test_gemini_multimodal_protocol_probe.py` | Both old probe suites passed in focused 188-test run | Test-only historical fixture |

## Handoff

- **Current status:** PM implementation/focused checks complete; independent QA/full stable-tree gate pending. No twelfth call spent.
- **What was already done:** R1 profile/config/ledger permit cumulative twelve with strict safety bound; eleven prior rows are preserved in test-owned history; image role remains five maximum/four used.
- **What the next agent must do:** Independently review diff and audit, run stable full checks, then PM read-only preflight and only one full Qwen-first job after tag QA.
- **What must not be repeated:** No ledger reset, provider call before QA, image-role expansion, other-profile change or false E2E claim.
