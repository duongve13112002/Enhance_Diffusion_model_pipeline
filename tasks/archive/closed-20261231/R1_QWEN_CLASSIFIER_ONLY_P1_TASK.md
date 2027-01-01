> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R1 Qwen private-capture P1 rollback to classifier-only diagnostics

## Task brief

- **Task name:** R1-QWEN-CLASSIFIER-ONLY-P1.
- **Responsible role:** AI Engineer, GPT-6 Sol/high; independent privacy QA and PM review.
- **Task difficulty and assigned model:** Hard privacy-sensitive rollback/refactor, GPT-6 Sol.
- **Reasoning effort and reason:** High because the incomplete raw writer must not remain reachable while useful safe in-memory diagnosis is preserved.
- **Objective:** Remove the opt-in raw Qwen planner capture/storage feature after QA confirmed Windows ACL and path-swap P1 risks, retaining only fixed-vocabulary in-memory classification of a failed Qwen response into JSON-structure versus Pydantic-validation categories and bounded allowlisted field locations in normal planning evidence.
- **Current status:** Sprint 5/6 `TESTING`; Gemini planner 9/9 exhausted. CPU raw-capture slice passed tests but failed independent privacy review; **no raw capture live run occurred**. Qwen C06 normal/repair `schema_failure` remains unexplained.
- **What was already done:** The unsafe slice added a private writer/replay, configuration and tests plus a safe classifier. QA reproduced architectural concerns: POSIX modes do not restrict Windows DACL, path-based checks have concurrent reparse windows, per-instance four-file cap races, and crash-left `.part` files can retain raw bytes.
- **Scope and affected files:** Remove `QwenPlannerPrivateCapture` storage/replay and its config/runtime profile wiring, delete or replace storage-only tests, retain/refactor `classify_failed_planner_text` and safe schema-error evidence in `requirement_planner.py`/`requirement_ledger.py`. Update R1/all profiles back to no capture field (or explicit safe diagnostics-only setting if truly operational and audited), task/N021/index/config docs. No model/client/cloud/editor changes.
- **Expected output:** No runtime code path can persist failed planner text; no raw capture config anywhere. Qwen schema failures are classified in memory without changing outcome/repair/fallback order. Evidence holds only fixed category and bounded field labels; malformed/secret-sentinel exception text never appears. Existing response hashes remain.
- **Acceptance criteria:** Tests prove JSON/prose/fenced/duplicate cases classify as `json_structure`, structurally valid but Pydantic-invalid cases classify as `payload_validation` with safe locations, and disabled/not-applicable providers have no category. No raw artifact creation under success/failure/cancellation/concurrency. Full Windows suite/85% branch gate and static checks; independent QA no P0-P2. No GPU/cloud/secret access during implementation. A later one-run local Qwen diagnosis may be authorized after QA, with no raw retention.
- **Constraints and security cautions:** Preserve source prompt/image bytes, Qwen-first ordering, budget ledger and strict parser/model validation. Do not log/copy raw response or exception text. No new hidden settings. Use project `.venv` and project-local cache/temp. Keep Sprint 5/6 `TESTING`.
- **What must not be repeated:** Do not run the unsafe writer live, claim POSIX mode as Windows ACL protection, silently weaken schema validation, infer raw content from identical hashes, or call Gemini again.

### Configuration impact

- Remove the unfinished `requirement_planner.qwen_private_capture` settings from `src/image_correction/config.py` and all example/prod profiles, and remove their consumption in `requirement_runtime.py`. The surviving classification is a safety/observability protocol invariant with no user-controlled model/path/resource/cost/timeout/lifecycle choice; no new config is needed. Existing validated Qwen model/endpoint/device/GPU/token/deadline settings and output paths remain unchanged.
- Test config rejection of removed capture field (`extra=forbid`) and no ignored settings, plus non-default existing response byte budget reaching the classifier. No cache/temp/output artifacts should be created by the classifier.

## Completion report

- **Work completed:** Removed the private raw writer/replay module, capture config/schema/runtime wiring and fields from all ten planner YAML profiles. Kept a separate in-memory fixed-label classifier and its bounded attempt-evidence fields. Replaced storage tests with privacy, config-rejection and no-artifact tests; revised N021, index and affected docs.
- **Result and evidence:** `.venv/Scripts/python.exe -m pytest -q tests/unit/test_planner_schema_diagnostics.py tests/unit/test_requirement_planner.py tests/unit/test_config.py tests/unit/test_requirement_runtime.py` passed 165/165. Touched Ruff, strict mypy on five source files and `git diff --check` passed. No model/cloud/secret/download or live raw-capture call occurred.
- **Important changes and reasons:** Independent QA's Windows ACL/path-swap P1 and accumulation/crash-part P2 findings make raw retention unacceptable. The remaining classifier reuses strict parser/Pydantic validation in memory and emits only fixed categories and allowlisted field names; Qwen-first ordering and bounded repair/fallback remain unchanged.
- **Problems, risks and remaining work:** C06 historical response contents remain unknown; categories can be observed only on a later fresh Qwen run. PM full Windows/Ubuntu gates and independent re-review remain pending. No local GPU run was executed in this task.

### Configuration audit

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Non-default override or failure test | Retained-literal class |
|---|---|---|---|---|---|
| Removed raw capture enable/path/TTL/size | None; `RequirementPlannerSettings` forbids extra fields | Unknown fields fail Pydantic `extra=forbid`; no runtime consumer or writer module | All ten planner profiles omit field | `test_qwen_raw_capture_setting_is_forbidden_in_all_planner_profiles`; source/profile search | Removed defect |
| In-memory schema category/locations | No deployment setting | Fixed `json_structure`/`payload_validation`; up to eight allowlisted, bounded labels; Qwen schema failures only | All planner profiles | `test_planner_schema_diagnostics.py`, redaction/parallel/fallback/no-artifact planner tests | Protocol/safety-bound |
| Response byte budget | Existing `requirement_planner.max_response_bytes` | Strict integer 1..1048576, passed to existing strict parser and classifier | Existing profiles | Existing non-default 257-byte runtime test and classifier one-byte failure test | Configurable |
| Model/transport/cleanup | Existing `vision` and `requirement_planner` settings | Existing schema and runtime validation unchanged | Existing profiles | Existing provider ordering, repair, cancellation and runtime tests in 165-case focused gate | Configurable / unchanged |

## Handoff

- **Current status:** P1 code rollback and focused CPU verification complete; PM full gates and independent re-review pending.
- **What was already done:** Independent QA identified raw-retention risks; this task removed writer/replay/config and retained fixed in-memory classification, with 165 passing focused tests and static checks.
- **What the next agent must do:** Run full Windows/Ubuntu suites and independent privacy QA, then consider one bounded local Qwen-only C06 diagnostic with `allow_cloud=false`, no raw retention and verified teardown. The historical C06 cause remains unknown.
- **What must not be repeated:** No raw capture live, Gemini call, model download, relaxed validation, or claim of full E2E.
