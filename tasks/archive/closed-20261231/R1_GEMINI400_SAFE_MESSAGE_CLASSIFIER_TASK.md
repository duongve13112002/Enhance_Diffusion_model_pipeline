> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R1 Gemini HTTP 400 safe in-memory message classification

## Task brief

- **Task name:** R1-GEMINI400-SAFE-MESSAGE-CLASSIFIER.
- **Responsible role:** PM implementation; independent security QA before any later live call.
- **Task difficulty and assigned model:** Medium bounded provider-observability work; PM handles directly.
- **Reasoning effort and reason:** High privacy review because SDK error messages and `str(error)` can contain the entire provider response.
- **Objective:** When a Gemini HTTP 400 lacks structured `BadRequest.fieldViolations`, recognize a documented protobuf unknown-field rejection from the SDK's in-memory message and log **only** a fixed, allowlisted category/name plus validated structural path category, never raw error text.
- **Current status:** `PLANNING`; planner slot seven returned HTTP 400 with `schema_field=unavailable`. Two approved planner slots remain and are held. Historical 400 cause remains unknown.
- **What was already done:** The provider logs HTTP status and a strictly allowlisted structured schema field path when present; the slot-seven response did not yield that path. Installed `google-genai 2.23.0` `APIError.details` contains raw response JSON and `message` may contain arbitrary server text. Official Google error docs define `BadRequest.FieldViolation.field`; published malformed-schema examples show `Unknown name ... at ...` in the message, but this project has not observed that format in its own live error.
- **Scope and affected files:** `gemini_flash_lite_planner.py`, focused no-network tests, this task/plan/status/notes. Do not change provider request, schema, ledger, model, profile, retry, timeout or user-facing error classification.
- **Expected output:** A bounded parser that maps only fixed structural tokens to fixed output labels and rejects unrecognized/overlong/adversarial messages as `unavailable`; redacted log line carries no error body/description/prompt/credential. Missing match remains an honest unknown, not an inferred cause.
- **Acceptance criteria:** Synthetic official-shape messages produce only safe labels; malicious user/secret sentinels and arbitrary paths/names never appear in caplog; no parser exception escapes provider catch; existing 400/other status tests and full static/coverage gates pass. Independent QA reviews privacy and scope before any next paid probe.
- **Constraints and security cautions:** No real key, provider call, ledger mutation, model or GPU. Tests use test-owned fake error strings only. Never print, persist or hash the actual provider body; do not log `error.message`, `error.details`, `error.body` or `str(error)`.
- **What must not be repeated:** Do not spend slots eight/nine merely to exercise the logger, claim the previous 400's cause or broaden cloud permissions.

### Configuration impact

None: no model/provider/endpoint/credential/path/device/resources/concurrency/image geometry/inference/retry/deadline/cache/temp/output/lifecycle or call-limit value changes. The classifier's bounded length, fixed token set and refusal behavior are protocol/security invariants, not a user-controlled logging level. Existing Gemini planner profile and SDK pin remain unchanged. Tests cover representative recognized and rejected non-default error shapes.

## Completion report

- **Work completed:** Added a bounded in-memory classifier of the SDK error `message` for a protobuf `Unknown name "..." at '...'` shape. It emits only fixed labels for recognized schema-field names, a constant unlisted-name category, a constant untrusted-path category, or `unavailable`. No raw message, body, path or arbitrary name is logged. Added synthetic provider/caplog privacy tests and obtained independent GPT-6 Luna QA.
- **Result and evidence:** Focused planner tests passed 44/44; independent privacy review found no scoped P0–P2. The final stable Windows full suite passed 2,468/17 skips at 85.15% branch-aware coverage, and Ruff/Flake8/strict mypy/compile/pip/rule/diff gates passed. No eighth Gemini call or real key/ledger access occurred for this task.
- **Important changes and reasons:** Slot seven's structured field path was unavailable. A narrow fixed-label parser can improve the next diagnostic without exposing raw provider data, but does not guarantee Google's actual error uses this shape.
- **Problems, risks and remaining work:** Historical and slot-seven HTTP 400 causes remain unknown; classifier is only offline tested. Slots eight/nine are held for a justified next action, and Ubuntu CI is not run for this uncommitted diff.

### Configuration audit

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Non-default override or failure test | Retained-literal class |
|---|---|---|---|---|---|
| Safe error classification | Fixed parser/security contract | Message <=4,096 chars, bounded name/path captures, anchored structural path vocabulary and finite emitted labels; unknown/overlong returns `unavailable` | No profile setting | Test-owned official-shape, unknown-name/path, malicious sentinel and overlong tests; caplog excludes the fake key and raw body; independent privacy QA | Protocol/security-bound |

## Handoff

- **Current status:** Scoped offline classifier reviewed/tested; Sprint 5/6 remain `TESTING`, no eighth provider call.
- **What was already done:** Slot-seven negative evidence, bounded fixed-label parser, focused/full Windows tests and independent privacy QA.
- **What the next agent must do:** Decide whether a second supervised probe is justified and whether a diagnostic-only provider request needs explicit user preference; find a real prompt-matched generation miss for edit E2E.
- **What must not be repeated:** No raw error output, automatic cloud call, ledger reset or certainty claim.
