> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R1 first newly authorized Gemini planner live compatibility probe

## Task brief

- **Task name:** R1-GEMINI9-FIRST-MATCHED-PROBE.
- **Responsible role:** PM operator; independent evidence review afterward.
- **Task difficulty and assigned model:** Medium controlled live execution; primary PM performs it directly to retain paid-call ownership.
- **Reasoning effort and reason:** High operational caution because one call is paid/irreversible and historical HTTP 400 root cause remains unproved.
- **Objective:** Use at most one of the three newly authorized Sprint 5 Flash-Lite planner logical slots to test whether the reviewed provider-schema repair changes the exact previously failing matched prompt/source flow.
- **Current status:** `TESTING`, completed one bounded compatibility probe and stopped safely. Planner ledger is seven failed of nine authorized; image history remains four completed of five.
- **What was already done:** The exact source and generation prompt are frozen in ignored `runs/e2e-blue-handle-simple-20260923/`; source hash is `82beb6b0cd8868723bd70d9100d5bb91c6f35fdf039c589525398ef693a792cf`. The image visibly satisfies its original prompt. Offline SDK wire projection, strict local-response tests, budget extension and redacted structured diagnostics passed focused/independent QA. A previous distinct job on this same pair returned Gemini HTTP 400.
- **Scope and affected files:** One new ignored request metadata/job/output ID, the real durable correction HTTP service with `configs/r1-gemini-planner-e2e.example.yaml`, the shared Gemini ledger, sanitized run evidence and this report. No runtime/config edit during the probe, no image-editor route other than local SDXL, and no second paid call in this task.
- **Expected output:** Pre/post ledger role counts and integrity, immutable source hash/bytes, HTTP receipt and terminal state, Qwen normal/repair attempt outcomes, zero or one Gemini fallback with one physical attempt, safe HTTP status/field category if rejected, reviewed plan/candidate stage only if actually reached, process/port/GPU teardown.
- **Acceptance criteria:** Exact matching prompt/source and fresh request/idempotency/output IDs; deployment **and request** cloud consent; correct profile/model/ledger identity and no retries; full Windows coverage/static gates and independent QA passed. Do not equate HTTP 202/no-op/plan review with an image-edit E2E pass. Stop after any 400/needs_review with no automatic retry. No raw provider error, credential, prompt or private image content in logs/task note.
- **Constraints and security cautions:** `.secrets` contents are opaque and may be loaded only by project Python runtime. No manual SDK probe, ledger reset/replacement, modified source/prompt, fabricated Qwen/plan provenance, or cloud editor call. All assets/cache/temp/outputs stay within project root. Stop every owned service/child and verify board VRAM baseline.
- **What must not be repeated:** This is an A/B request compatibility regression on the **same source**, not a new independent generation-failure or image-quality case. Do not spend slots 8–9 without a separate evidence-based decision.

### Configuration impact

None: this executes the already validated explicit nine-planner R1 evaluation profile and a fresh request with cloud consent. Model/provider/endpoint/path/device/RAM/VRAM/worker/concurrency/inference/timeout/retry/cache/temp/output/lifecycle values are unchanged from `configs/r1-gemini-planner-e2e.example.yaml`. The shared ledger/configuration extension has its own pre-edit brief and row-by-row audit in `R1_GEMINI_THREE_CALL_EXTENSION_TASK.md`. Fresh IDs and the case run folder are test-owned protocol inputs, not hidden application settings.

## Completion report

- **Work completed:** Verified the same source at 1,566,327 bytes and SHA-256 `82beb6b0cd8868723bd70d9100d5bb91c6f35fdf039c589525398ef693a792cf`, validated fresh metadata and nine-call profile, passed `doctor`, inspected the real ledger read-only (schema v3, integrity ok, planner 6 failed/image 4 completed), then launched the real loopback durable correction service. Submitted exactly one fresh multipart job on the frozen matching source/prompt, polled to terminal review and shut down the owned server.
- **Result and evidence:** HTTP 202 was admission only. The job stopped `needs_review/planning_requires_review`; immutable planning evidence records Qwen `schema_failure` twice followed by Gemini `provider_failure`. The service logged only `http_status=400 schema_field=unavailable`. The real ledger passed integrity and changed planner failed 6→7, exactly one additional physical attempt; image remained four completed. The job artifact directory holds request, source and planning evidence only—no review bundle, SAM, editor candidate or raw edited image. Owned server PID 21356 and Qwen PID 34672 exited, relevant ports were free, and board VRAM returned from observed 2,338 MiB during Qwen to 0 MiB after cleanup.
- **Important changes and reasons:** No runtime/config change during the live probe. It reused the prior actual prompt/source as an A/B request compatibility regression so the changed provider-schema projection was the intended variable; it is not a new generated-image defect or image-quality test.
- **Problems, risks and remaining work:** The provider still rejected the request with HTTP 400, so the schema projection is not sufficient to establish compatibility. The structured `BadRequest.fieldViolations` path was absent or outside the narrow allowlist; no raw error body was retained. Two newly approved planner slots remain, but must not be spent without a new offline diagnostic improvement or other concrete cause. The full image-edit E2E and human naturalness gates remain open.

### Configuration audit

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Non-default override or failure test | Retained-literal class |
|---|---|---|---|---|---|
| No runtime setting changed | Existing R1 evaluation profile | Existing config and ledger tests | `configs/r1-gemini-planner-e2e.example.yaml` | Pre-call `doctor`, exact source/metadata validation, real ledger integrity/count checks | Test-only IDs/paths |

## Handoff

- **Current status:** `TESTING`; one newly authorized call used and failed with HTTP 400, no image candidate.
- **What was already done:** Offline repair and full Windows 2,458-pass/17-skip/85.14% coverage gates, independent QA, source/profile/ledger preflight, one Qwen-first/Gemini-fallback job and full teardown.
- **What the next agent must do:** Improve safe in-memory provider rejection classification without logging raw error material; perform independent QA and only then decide whether a second supervised probe is justified. Find a genuinely matched source with an observable generation miss for edit-quality E2E.
- **What must not be repeated:** No constructed prompt mismatch, ledger reset, automatic second call, cloud image edit or E2E success claim from HTTP acceptance.
