> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# Remediation R1 Independent QA Task

## Task brief

- **Task name:** R1-04 independent production-path audit
- **Responsible role:** Independent senior QA/security reviewer (GPT-5.6 Sol)
- **Objective:** Independently inspect and adversarially test the integrated R1 knowledge, configuration, Gemini accounting, managed-service, and correction-runtime work without relying on developer claims.
- **Current status:** R1 implementation is being integrated; Sprint 5 and Sprint 6 remain `TESTING`.
- **What was already done:** Developer-focused suites are green except for issues already reported to the responsible agent. No live quality, paid-provider, model-download, Linux/H200, or physical multi-GPU claim is authorized by this task.
- **Scope and affected files:** Read-only review of the R1 diff and new tests. Report defects with exact file/line evidence and severity. Do not edit runtime or test files unless the PM explicitly assigns a follow-up fix.
- **Expected output:** Findings-first report covering correctness, fail-closed behavior, configuration consumption, path/security boundaries, concurrency overlap/backpressure, cancellation/deadlines, lifecycle release, schema migration, truthful capability claims, and missing edge cases.
- **Acceptance criteria:** Inspect actual implementations and tests; run bounded project-local tests where useful; distinguish confirmed defects, risks, and not-run live evidence; provide the four-part handoff.
- **Constraints and security cautions:** Never inspect `.secrets`, call paid providers, download models, load large checkpoints, start long-lived servers, or mutate external state. Use `.venv` and project-local cache/temp only.
- **What must not be repeated:** Do not accept developer summaries as evidence, mark Sprint 5/6 complete, or treat HTTP/JSON success as model quality.

### Configuration impact

None. This assignment is a read-only independent review. If a fix is requested later, create or update a task brief and audit every changed operational value before editing runtime code.

## Completion report

- **Work completed:** Pending.
- **Result and evidence:** Pending.
- **Important findings:** Pending.
- **Problems, risks and remaining work:** Pending.

### Configuration audit

Not applicable to the read-only review. Any later implementation follow-up requires its own row-by-row audit.

## Handoff

- **Current status:** Independent review authorized while integration continues.
- **What was already done:** Developer-focused implementation and tests exist in the shared worktree.
- **What the next agent must do:** Review the real diff and produce actionable, evidence-backed findings.
- **What must not be repeated:** Do not modify files, expose credentials, spend provider budget, or infer unrun live quality.
