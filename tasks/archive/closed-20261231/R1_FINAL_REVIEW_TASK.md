> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R1 Independent Production-Path Review

## Task brief

- **Task name:** R1-07 independent high-risk runtime and configuration review
- **Responsible role:** Independent QA/security reviewer
- **Task difficulty and assigned model:** Hard; GPT-6 Sol (`gpt-6-sol`)
- **Reasoning effort and reason:** `high`, because this is a bounded but security- and lifecycle-critical cross-service review of a large dirty runtime diff.
- **Objective:** Find actionable P0-P2 defects in the new R1 production path before commit without duplicating broad unit coverage work or making implementation changes.
- **Current status:** R1 `TESTING`; Python aggregate branch gate and configuration audit are still closing.
- **What was already done:** R1 adds durable correction jobs, reviewed authorizations, candidate coordination, concrete knowledge/embedding composition and managed service runners. Earlier QA repaired several races; GPT-6 Sol implementation owner now corrected an automatic candidate transition, and another agent stabilized knowledge tests. See the current diff, R1 briefs and `tasks/R1_CONFIGURATION_AUDIT.md`.
- **Scope and affected files:** Read-only review of `src/image_correction/correction_production.py`, `correction_jobs.py`, `correction_jobs_api.py`, `correction_runtime.py`, `candidate_coordinator.py`, `reviewed_authorizations.py`, `knowledge_production.py`, `knowledge_store.py`, `config.py` and focused tests/configuration rows as needed. Do not edit files or run GPU/cloud/model work.
- **Expected output:** A short prioritized findings list with exact file/line and reproducing scenario; separate confirmed defects, plausible risks needing test and accepted limitations. If no P0-P2 is found, report concrete surfaces reviewed and what remains unreviewed.
- **Acceptance criteria:** Evaluate actor/authorization/ETag/idempotency/restart boundaries, artifact TOCTOU and path containment, capability/route selection, rights projection, deadlines/cancellation/worker ownership, concurrent index/bundle state and ignored configuration. Claims require source/test evidence, not inference from comments. No unreviewed source modification.
- **Constraints and security cautions:** Never inspect `.secrets/`, private image contents or paid-provider payloads. Do not run real services, download or install. Keep review independent from the implementation owner and avoid editing the shared worktree.
- **What must not be repeated:** Do not rerun the full suite while the owner is running it; do not re-report previously fixed issues without a current reproducer; do not treat mock/frontend/live evidence interchangeably.

### Configuration impact

`None`: read-only review changes no operational value. If the review finds a configuration defect, report the exact setting and evidence; PM/owner must create or amend a runtime task with schema/profile, override/failure test and audit row before applying a fix.

## Completion report

- **Work completed:** Read-only review of R1 correction authorization, actor/ETag/idempotency, candidate routing, rights rebinding, stable artifact reads and knowledge build lifecycle. No files or provider state changed.
- **Result and evidence:** A pre-fix P1 dispatcher race was reproduced deterministically and reported. The implementation owner subsequently added pending-successor logic; its regression/aggregate evidence is pending. A separate source-confirmed P2 found synchronous knowledge index preparation/finalization running on the API event loop. No other confirmed P0-P2 appeared in the reviewed surfaces.
- **Important changes and reasons:** None in this review; source lines and a reproducible interleaving were delivered to the owner.
- **Problems, risks and remaining work:** Complete dispatcher regression, knowledge off-loop fix, aggregate/CI gates and existing three-route/capability/filesystem limitations.

### Configuration audit

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Non-default override or failure test | Retained-literal class |
|---|---|---|---|---|---|
| No runtime value changed by read-only review | N/A | N/A | N/A | Reviewer must flag missing owner evidence, not invent it | Test-only review scope |

## Handoff

- **Current status:** R1 `TESTING`; independent read-only review is complete.
- **What was already done:** P1 pre-fix race reproduced and sent to owner; P2 knowledge event-loop blocking path scoped; no other confirmed P0-P2 in the reviewed surfaces.
- **What the next agent must do:** Owner validates dispatcher repair; separately assigned knowledge owner implements and tests the off-loop repair; PM reviews both.
- **What must not be repeated:** Do not treat the pre-fix dispatcher reproducer as proof the current worktree still fails, or treat this scoped review as full live certification.
