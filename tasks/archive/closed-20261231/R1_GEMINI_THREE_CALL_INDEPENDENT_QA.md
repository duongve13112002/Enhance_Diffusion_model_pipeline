> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R1 Gemini three-planner-call extension independent QA

## Current status

Scoped independent review complete. No P0–P2 findings in the reviewed planner-ledger, configuration, schema projection, or structured diagnostic changes. Review was read-only apart from this report; no provider call, secret access, ledger mutation, model/GPU execution, or runtime edit occurred.

## What was already done

- Confirmed `GeminiCallLedger` keeps a six-call default, allows the approved nine-call maximum only through an explicit planner limit, preserves reservations by role and sequence, and rejects durable usage above a lower configured limit.
- Confirmed only `configs/r1-gemini-planner-e2e.example.yaml` sets the planner limit to nine; other checked profiles stay at six. The runtime passes the validated setting into the ledger. The image-edit ledger remains capped at five.
- Reviewed regression coverage for legacy migration, preserved 6+4 history, slots 7–9, rejection at 10, restart/idempotency, concurrent reservations, malformed limits, structured field allowlisting, raw provider-body redaction, and strict local payload validation.
- Checked the safe diagnostic extraction: it reads only typed `google.rpc.BadRequest` field violations, bounds list/string sizes, matches an anchored fixed vocabulary, and logs neither descriptions nor provider messages/bodies.

## Test command and result

Command: `.venv\Scripts\python.exe -m pytest -q tests/unit/test_gemini_call_ledger.py tests/unit/test_config.py tests/unit/test_gemini_flash_lite_planner.py tests/unit/test_requirement_planner.py`

Result: **207 passed, 1 skipped** in 7.97 seconds. The skip was the existing directory-symlink test because directory symlinks are unavailable on this Windows host. No live Gemini request was made.

## Configuration audit assessment

The reviewed implementation has the expected configuration path `requirement_planner.gemini_planner_logical_call_limit`, strict integer validation in the schema with range 1–9, an explicit nine-call Sprint 5 profile, six-call values in other checked profiles, and tests for non-default 4/9 plus invalid 0/10/bool/float. The ledger’s direct default is six and its safety maximum nine; these are documented as configurable default and approved safety maximum. The independent QA is not a substitute for the implementation handoff’s required completed audit table: the task brief currently has `Pending` audit fields, so PM should fill those rows and their evidence before closing the implementation task.

| Value or behavior | Configuration path | Validation | Example/profile | Override or failure evidence | Literal classification |
|---|---|---|---|---|---|
| Planner logical-call limit | `requirement_planner.gemini_planner_logical_call_limit` | `StrictInt`, 1–9; ledger enforces selected limit against durable history | Sprint 5 E2E profile 9; other checked profiles 6 | Config accepts 4 and 9; rejects 0, 10, bool, float; ledger tests preserve six history, admit 7–9 once, reject 10, and fail closed under concurrent reservations | Configurable; six-call source default and nine-call approved safety maximum |
| Image-edit logical-call limit | Separate `GeminiCallRole.IMAGE_EDIT` ledger limit | Independent hard ceiling 5 | Existing profiles unchanged | Ledger tests verify fifth reservation allowed and sixth rejected, independent of planner extension | Approved safety maximum; unchanged |
| Provider schema field diagnostic | Fixed typed payload parser and anchored allowlist; no setting | Bounds details/violations and string length; strict path regex; otherwise `unavailable` | No profile setting | Tests accept a known path and reject unlisted/injected paths; caplog verifies provider key/message are absent | Protocol/security invariant |
| Provider request schema projection | Strict Pydantic payload projected to Developer API `Schema` | Removes only boolean-false `additionalProperties`; fails on any other value; local strict validator remains authoritative | No profile setting | Schema equality and pinned SDK mock transport tests; extra response fields remain rejected | Protocol-bound |

## Severity-ranked findings

### P1 — Six-call profiles cannot start after planner slot 7 is recorded

`requirement_audit_runtime_from_settings` unconditionally calls `gemini_call_ledger_from_runtime`, including when `gemini_fallback.enabled` is false. The ledger initializer rejects any role whose durable usage exceeds that process's configured limit. The test-owned reproduction seeded seven planner rows using limit nine, loaded the ordinary dev profile (fallback disabled, planner limit six), and called the runtime factory. It failed before returning a runtime with `GeminiCallLedgerError: Gemini planner durable usage exceeds configured limit`. The real ledger was not opened or changed.

This affects ordinary profile startup after the authorized seventh planner reservation. The shared ledger helper is also used by the Gemini correction route, so ledger-backed image editing can be prevented from starting even though its separate image-edit count remains below five. This is an availability regression, not a budget overrun: no additional planner reservation can be made under a six-call limit.

Smallest fail-closed remedy: allow a validated ledger with historical usage above the current configured ceiling to open, while retaining the atomic reservation check that rejects every new reservation once `used >= configured_limit`. Existing history remains readable, planner calls under six stay blocked, and unrelated image-edit role calls can continue subject to their own ceiling. Add regressions for runtime construction with fallback disabled and enabled against a seven-row ledger under limit six; verify planner reserve still rejects, image role remains independently governed, and the nine-call evaluation profile can reserve only slots eight and nine. If the product instead intends to ban all service startup after any temporary allowance is exceeded, explicitly identify and gate affected services; the current profile split implies normal six-call profiles are expected to remain usable.

## Handoff

## P1 repair re-review: inactive history mode

The new implementation resolves the earlier startup finding within the reviewed scope. `gemini_call_ledger_from_runtime` forwards validated `gemini_fallback.enabled` as a strict, default-false constructor mode. Inactive profiles can open planner usage through the global safety maximum of nine; ordinary `reserve` still checks the configured local limit atomically. Transport claim now also requires the stored sequence to be at or below that local limit, so an idempotently returned historical reservation above the local ceiling cannot be dispatched. Active profiles do not receive the exception and fail startup if their local limit is below durable usage. Image-edit count validation and reservation remain independent.

The focused tests cover inactive runtime startup at seven rows with fallback disabled and local limit six, denial of planner slot eight, rejection of a transport claim for historical sequence seven, active fallback startup failure at six, reservation capacity for image call five, and rejection of tampered ten-row history above the global maximum. Direct construction remains strict by default and the mode rejects non-booleans. No additional P0–P2 finding was found.

Re-review command: `.venv\\Scripts\\python.exe -m pytest -q tests/unit/test_gemini_call_ledger.py tests/unit/test_requirement_runtime.py tests/unit/test_config.py`

Result: **163 passed, 1 skipped** in 7.14 seconds. The skip is the directory-symlink test on a Windows host without directory symlink support. No provider or real-ledger access occurred.

Configuration-audit fit: the new behavior is derived from the already validated `requirement_planner.gemini_fallback.enabled` boolean, with strict default-false direct construction; the local reservation ceiling remains `requirement_planner.gemini_planner_logical_call_limit`; and the global nine-call maximum plus image five-call ceiling are safety bounds. The supplied brief’s audit table is appropriate, and the tests provide non-default/failure evidence for each row. Its `Pending` cells still need to be replaced by the PM with these paths and evidence before task closure.

### Updated handoff

- **Current status:** Re-review passed; the previously reported P1 is resolved by the inspected patch. No remaining scoped P0–P2 finding.
- **What was already done:** Inspected the exact ledger/runtime/test diff and new task brief; ran the three focused modules with 163 passing and one environment skip; verified inactive startup, active fail-closed behavior, claim/reservation guard, image-role isolation and over-maximum rejection.
- **What the next agent must do:** PM should complete the pending audit cells and implementation report, then integrate this re-review. Any later live planner probe remains separate and subject to the durable ledger and explicit authorization.
- **What must not be repeated:** Do not reset/mutate the real ledger, inspect secrets, repeat exhausted historical calls, infer provider acceptance from mocks, or use image-edit budget for planner calls.

## Separate privacy review: HTTP 400 safe message classifier

### Verdict

No scoped P0–P2 finding. The classifier emits only fixed labels and does not return/log the raw message, extracted unknown name, or path. It bounds message length at 4,096 characters before regex evaluation, bounds captured name/path, and verifies the path against the same anchored fixed-vocabulary schema path regex used by the structured extractor. Known names map only to fixed literal categories; all other names map to `unknown_schema_field_unlisted`. Invalid paths produce `unknown_field_untrusted_path`; malformed, absent, and overlong messages produce `unavailable`.

### Privacy and regex review

- The HTTP 400 handler logs `http_status`, the structured-path result, and the classification result only. The parser reads `error.message`, but does not log it or place it in `PlannerProviderError`; provider failures continue to raise from `None` without an attached cause.
- A malicious unknown name, path, prefix, suffix, or sentinel can at most affect which fixed category is returned. Captured input is never interpolated into output. A non-schema or unknown path cannot receive a known field category.
- Both regular expressions operate only after the message has passed the 4,096-character limit; the capture widths are bounded and the path is at most 192 characters. Inspection found no nested ambiguous repetition or unbounded wildcard pattern suggesting catastrophic backtracking.
- No operational setting was added. Message cap, grammar, vocabulary, and fallback labels are protocol/security invariants. The `None` configuration impact is consistent with the implementation.
- Inspected pinned SDK source in `.venv/Lib/site-packages/google/genai/errors.py` and `_gaos/lib/compat_errors.py`: both API error classes store `message` as a normal string field, while raw body/details are separate fields. The classifier does not inspect `body`, `details`, `str(error)`, or exception repr.

### Focused test evidence

Command: `.venv\\Scripts\\python.exe -m pytest -q tests/unit/test_gemini_flash_lite_planner.py`

Result: **44 passed** in 1.98 seconds. Coverage includes the documented-shape synthetic unknown-field message, known versus unlisted names, an untrusted path, arbitrary secret sentinel, overlong sentinel text, log redaction, existing HTTP status handling, and structured field-path redaction. This is offline test evidence only; no provider call or real error body was read.

### Configuration audit assessment

The new behavior has no user-controlled configuration impact. The fixed 4,096-character maximum, allowed token vocabulary, and labels are classified as protocol/security-bound. Tests exercise both recognized and rejected shapes, including the overlong failure path. No hidden operational setting was found.

### Classifier handoff

- **Current status:** Privacy re-review passed; no scoped P0–P2 finding. No new provider call is indicated by this review.
- **What was already done:** Read the classifier task brief and exact planner/test diff; inspected pinned SDK error-object source; reviewed logging and exception propagation; ran the focused planner tests (44 passed).
- **What the next agent must do:** PM should replace the pending completion and configuration-audit fields in the classifier brief with these findings and keep the historical HTTP 400 cause explicitly unknown unless future authorized evidence establishes it.
- **What must not be repeated:** Do not log or emit raw `message`, `body`, `details`, description, prompt, credential, unknown name or path; do not spend a held planner slot solely to test diagnostics or claim this classification identifies the prior 400 cause.
