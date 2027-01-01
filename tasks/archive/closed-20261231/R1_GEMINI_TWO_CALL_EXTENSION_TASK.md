> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R1 Gemini planner two-call diagnostic extension

## Task brief

- **Task name:** R1-GEMINI-TWO-CALL-EXTENSION.
- **Responsible role:** Developer, with independent QA before any paid call.
- **Task difficulty and assigned model:** Medium bounded accounting change; GPT-6 Luna.
- **Reasoning effort and reason:** Medium; the change is small but must preserve durable paid-call and inactive-profile safety.
- **Objective:** Raise only the explicitly approved R1 planner evaluation ceiling from nine to eleven cumulative logical calls. Preserve all nine existing planner reservations and the separate image-edit ceiling of five. This change spends no call.
- **Current status:** Sprint 5/6 `TESTING`; real shared ledger planner 9/9 (eight failed full requests, one successful text-only diagnostic), image-edit 4/5. User approved at most two additional planner calls for this sprint.
- **What was already done:** Qwen-first C06 V03 full-service rerun stopped in planning. Gemini minimal text-only slot eight succeeded; slot nine full multimodal/schema pipeline still returned HTTP 400. The provider rejection cause is unknown.
- **Scope and affected files:** `src/image_correction/gemini_call_ledger.py`, `src/image_correction/config.py`, only `configs/r1-gemini-planner-e2e.example.yaml`, focused ledger/config/runtime tests, task handoff. Update documentation references as needed. Do not modify probe or provider request shape in this slice.
- **Expected output:** Same SQLite ledger admits planner sequences ten and eleven once each under the R1 profile; twelve fails before dispatch. Other profiles retain six; image-edit remains five. No real API call, credential access or heavy model.
- **Acceptance criteria:** Test-owned nine-row history remains unchanged through reopen; one-attempt/reservation/idempotency/concurrency tests admit ten/eleven only once and reject twelve; lower-profile inactive history remains safely read-only while active under-limit profile fails closed; image role remains independent; invalid limit/bool/float rejected. Focused and static gates pass. Row-by-row configuration audit and independent QA required before live use.
- **Constraints and security cautions:** Do not read `.secrets/`, reset/fork the real ledger, log payloads, change default six, alter cloud consent/retry policy/provider/model, or spend any planner/image call. The new eleven maximum is user-approved for this sprint only, not a target.
- **What must not be repeated:** Do not call Gemini during this task, use image-edit 4/5 capacity for planning, claim HTTP 400 fixed, or promote other profiles to eleven.

### Configuration impact

- `RequirementPlannerSettings.gemini_planner_logical_call_limit` in `src/image_correction/config.py` remains required and explicitly profiled; raise its upper validator to eleven. `GeminiCallLedger`'s planner safety maximum becomes eleven while the constructor default remains six. Only the R1 Gemini planner example profile selects eleven; all other profiles remain six. `requirement_runtime.gemini_call_ledger_from_runtime` must continue consuming the selected validated limit.
- Unchanged: model/provider/credential, network endpoint, cloud consent, Qwen-first order, image-edit ceiling, per-job fallback ceiling, transport retries, deadlines, device/GPU/RAM/VRAM, workers/concurrency, image geometry, cache/temp/output paths and lifecycle. The existing shared project-local ledger path is unchanged.
- Tests must cover a non-default eleven profile, invalid twelve, lower-than-used active failure and inactive read-only history, independent fifth/sixth image behavior, and real-ledger read-only preflight with no writes before any paid call.

## Completion report

- **Work completed:** Raised the planner ledger's cumulative safety ceiling and strict configuration maximum to eleven; selected eleven only in the user-approved R1 Gemini planner profile. Preserved the ledger constructor default of six, all other profile values, image-edit maximum five, provider behavior, fallback policy, cloud consent and Qwen-first routing.
- **Result and evidence:** Focused Windows test command `.venv/Scripts/python.exe -m pytest tests/unit/test_gemini_call_ledger.py tests/unit/test_config.py tests/unit/test_requirement_runtime.py -q` passed: 165 passed, 1 expected symlink-capability skip. Tests retain nine preexisting planner rows unchanged through extension and reopen, admit idempotent slots 10/11 with one transport claim each, reject slot 12, verify concurrent admission admits exactly two, preserve the separate fifth/sixth image-edit boundary, and validate inactive history and profile limits. No real ledger, credential, model, or provider was accessed.
- **Important changes and reasons:** `GEMINI_PLANNER_CALL_SAFETY_MAXIMUM` and `RequirementPlannerSettings.gemini_planner_logical_call_limit` now permit eleven to represent the explicit sprint-only approval. The R1 profile selects eleven; the normal `GeminiCallLedger` default remains six, and other profiles remain at six.
- **Problems, risks and remaining work:** The Gemini planner HTTP 400 cause is still unknown. This change authorizes two more logical planner reservations; it does not itself make a provider request succeed. Independent QA, static gates and a read-only preflight by the PM remain required before any paid call. The real shared ledger was intentionally not opened or changed.

### Configuration audit

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Non-default override or failure test | Retained-literal class |
|---|---|---|---|---|---|
| Planner reservation limit | `requirement_planner.gemini_planner_logical_call_limit` in `src/image_correction/config.py`; passed to `GeminiCallLedger.planner_limit` by `src/image_correction/requirement_runtime.py` | Required `StrictInt`, range 1–11; booleans and floats rejected | Only `configs/r1-gemini-planner-e2e.example.yaml` is raised to 11; standard and other evaluation profiles remain at 6 | Config test validates R1=11, standard profile=6, custom lower value=4, and rejects 0, 12, `true`, and `4.0`; runtime test opens a test-owned history of nine, admits 10/11, rejects 12 | Configurable profile value |
| Ledger hard safety ceiling for cumulative planner history | `GEMINI_PLANNER_CALL_SAFETY_MAXIMUM` in `src/image_correction/gemini_call_ledger.py` | Constructor limit validation and inactive-history validation use the same maximum; normal constructor default remains `GEMINI_PLANNER_CALL_LIMIT` (6) | R1 explicitly selects 11; inactive profiles only permit viewing prior history through 11 and cannot dispatch over their configured six | Ledger tests verify nine-row preservation, one claim each for 10/11, concurrent two-slot admission, rejection of 12, tampered history above 11, and read-only inactive history | Safety-bound literal; cumulative approval ceiling |
| Gemini image-edit call cap | `GEMINI_IMAGE_EDIT_CALL_LIMIT` and configured `editor.gemini.max_calls_per_run` | Existing role-specific limit validation remains unchanged | R1 image-edit ceiling remains 5; shared profile currently records 4/5 usage | Ledger/runtime tests admit image call 5 and reject 6 independently of planner slots | Safety-bound literal / configurable lower profile value |

## Handoff

- **Current status:** Implementation and focused tests complete; awaiting independent QA and PM static/release review. Sprint 5/6 remain `TESTING`.
- **What was already done:** The R1-only configured ceiling is eleven; nine prior rows are preserved in test-owned history; separate image-edit maximum remains five. Focused tests passed. No provider call or real-ledger access occurred.
- **What the next agent must do:** Independently review this diff and configuration audit, run or confirm the required static gates, then have the PM perform a read-only preflight against the real ledger before deciding whether to spend one of the two newly authorized planner calls.
- **What must not be repeated:** Do not reset, fork, or mutate the real ledger; do not call Gemini before independent QA and PM preflight; do not consume image-edit capacity; do not raise other profiles or change the constructor default; do not claim HTTP 400 or E2E is fixed.
