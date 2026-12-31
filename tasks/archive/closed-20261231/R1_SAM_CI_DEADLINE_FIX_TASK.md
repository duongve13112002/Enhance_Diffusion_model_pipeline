> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R1 SAM CPU Child CI Deadline Fixture Repair

## Task brief

- **Task name:** R1-SAM-CI-DEADLINE-FIX.
- **Responsible role:** PM / QA.
- **Objective:** Preserve real subprocess lifecycle and failure-classification assertions on slower Windows CI runners without relaxing production deadlines.
- **Current status:** Commit `a81bcf7` Windows CI failed five `test_sam3_process.py` fixture cases with `ServiceDeadlineError`, while 2,281 tests passed; all five affected cases use a two-second synthetic child deadline, including the recovery child after a fatal result. Linux CI independently failed a one-line unused mypy-ignore annotation.
- **What was already done:** The synthetic fixture child, adapter and failure trace were inspected. The fixture allocates/touches 32 MiB and imports test code in a fresh Python process; the failing traces expired at the shared process deadline rather than showing a SAM model or GPU failure. The 0.8-second hang test remains a separate short-deadline assertion.
- **Scope and affected files:** Test-only changes in `tests/unit/test_sam3_process.py`; one platform-typing-comment fix in `src/image_correction/flux2_private_http.py`; test report/status notes. No production SAM implementation or configuration changes.
- **Expected output:** The two real-child lifecycle cases use a documented bounded CI fixture deadline independent from the short hang test; fatal crash/malformed/trailing/OOM still assert exact failure classes and reaping. Run focused repeats and static checks, then obtain a fresh Windows/Ubuntu CI matrix.
- **Acceptance criteria:** No changed production SAM timeout or error classification; wrong failure mode is not accepted. All focused process tests pass, full suite remains above 85% branch coverage, Windows/Ubuntu CI rerun passes.
- **Constraints and security cautions:** Project-local `.venv`/cache/temp only; no model, GPU, secret, paid cloud or download.
- **What must not be repeated:** Do not label a flaky runner timeout as a model defect or increase runtime service budgets without evidence.

### Configuration impact

None: the SAM adjustment changes only a test-owned fixture deadline, not runtime schema, profile, default or user-controlled operational value. The Linux fix only removes a platform-dependent mypy annotation. Test-only literals are classified as test-bound. If a runtime change becomes necessary, amend this section before coding.

## Completion report

- **Work completed:** Removed the Linux-unused mypy ignore. Gave only the two SAM real-child lifecycle tests a bounded 8-second test fixture deadline; the 0.8-second hang case remains short and still requires `ServiceDeadlineError`, escalation and reaping. No production SAM setting changed.
- **Result and evidence:** Targeted mypy on `flux2_private_http.py` passed; six affected subprocess cases passed once plus five additional repetitions (36/36), and all 41 `test_sam3_process.py` cases passed. Ruff check/format and Flake8 passed on both touched Python files. No fresh CI matrix has run yet.
- **Important changes and reasons:** The CI failure was deadline expiration during test-owned Python child startup under runner load, not the expected crash/malformed/trailing/OOM outcome. A longer deadline is confined to lifecycle and failure-classification fixtures; these still assert exact error types, generation changes and complete child reaping.
- **Problems, risks and remaining work:** The Windows runner still needs a fresh full-suite rerun, and Ubuntu must rerun mypy. The previous Actions run remains red; do not classify the new fixture as cross-platform proven yet.

### Configuration audit

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Non-default override or failure test | Retained-literal class |
|---|---|---|---|---|---|
| No runtime operational value changed | Not applicable; test-only fixture | Production SAM config unchanged | Not applicable | Six affected subprocess cases 6/6, repeated 30/30, full process module 41/41; cross-platform CI pending | Test-only |

## Handoff

- **Current status:** Local focused repair verified; fresh Windows/Ubuntu CI pending.
- **What was already done:** Exact CI failures localized, test-owned deadline scoped, Linux ignore removed; production SAM behavior and settings unchanged.
- **What the next agent must do:** Review focused evidence and fresh CI before accepting cross-platform status.
- **What must not be repeated:** No heavy model/GPU/cloud or blanket runtime timeout increase.
