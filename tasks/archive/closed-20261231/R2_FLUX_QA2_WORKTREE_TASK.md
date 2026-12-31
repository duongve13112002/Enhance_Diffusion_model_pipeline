> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R2 FLUX Attempt 2 independent QA in an isolated checkout

## Task brief

- **Task name:** FLUX prompt-budget QA2 after Attempt 2.
- **Responsible role:** Independent QA; PM owns baseline and integration.
- **Task difficulty and assigned model:** Hard, Codex GPT-6 Sol (`gpt-6-sol`), fresh agent.
- **Reasoning effort and reason:** High; compiler equivalence, review authority, references and evidence identity interact.
- **Preloaded skills:** None. Read AGENTS.md, LESSONS_LEARNED.md, the FLUX task and N046.
- **Objective:** Independently determine READY/NOT READY for the exact uncommitted FLUX Attempt 2, without implementing a repair or starting models.
- **Current status:** User started the continuation plan. Main is `efc7026` plus the preserved Attempt 2 and PM documentation. QA1's five findings are the minimum recheck scope. The author's 5,039 tests are reported evidence, not this review's result.
- **What was already done:** PM read the accepted plan, prior QA and configuration audit; the user approved separate worktrees and Qwen early-token work after this baseline.
- **Scope and affected files:** Review the manifest-copied candidate in `.tmp/worktrees/flux-budget-qa2-20260928` only. All production source is read-only. Write QA probes/results only under that checkout's ignored `.tmp/`. Do not edit the main checkout or task/runtime files.
- **Expected output:** READY/NOT READY with severity, exact file:line, reproductions and tests; row-by-row audit review; exact unrun checks and evidence invalidation; report `.tmp/review/flux-budget-qa2.md` inside the worktree.
- **Acceptance criteria:** Reproduce closure of all QA1 findings; independently probe compact/reference A-to-B parity, mixed routes, registration/import refusal before authorization, edit target binding, preserved mandatory semantics, explicit tokenizer/config/capability identity, lower-budget overrides, non-FLUX/registry regressions and import-closed evidence inventory. Examine tests and copied-source mutation causality. A failed setup is not a source defect.
- **Constraints and security cautions:** Worktree-local venv/temp/cache only; PM provisions dependencies offline. Do not invoke Python until that venv is ready. No network, installs, GPU, cloud, secret access, main writes, commit, push or stash. No reading protected held-out fixture content. Do not read full private run payloads; the task's test-owned reconstruction and supplied diagnosis suffice.
- **What must not be repeated:** Do not claim CPU token counts prove image quality, use a parent checkout's editable environment, silently drop references, or treat stale evidence as current qualification.

### Configuration impact

None: read-only QA. Review every changed operational value from `R2_FLUX_PROMPT_BUDGET_TASK.md` against source validators, explicit profiles and override/failure tests. The tokenizer and template identities, route/listener ceilings, projection selections and pre-authorization/predispatch gates require particular attention. No new operational value is introduced by this task.

## Completion report

Independent GPT-6 Sol/high QA2 returned **NOT READY**. Report: `.tmp/worktrees/flux-budget-qa2-20260928/.tmp/review/flux-budget-qa2.md`.

- **P1:** The reference projection omits each edit's linked requirement text. A test-owned, context-validated two-edit association swap gives identical final reference text. The analogous compact-route repair in Attempt 2 does not cover the reference projection. Different membership in the same global preservation set is an observation, not a separate finding.
- **P2:** The early fit guards do not carry `max_prompt_characters`, although the final adapter enforces it. A valid override of 1 rejects the 970-character probe at the FLUX reference adapter despite a passing fake token count (165/512). Production registration/import were traced in source but not executed independently because `google.genai` is absent from the isolated environment.
- **Actual verification:** Eight focused unit/contract tests and the independent binding/cap probe passed. The report records exact commands. This reproduces defects; it is not a READY or live-quality verdict. Real-tokenizer tests, mutation tests, full suite and GPU/cloud/visual/Linux checks were not run by QA2.
- **PM disposition:** Both findings are accepted for Sol Attempt 3 under [the bounded task brief](R2_FLUX_ATTEMPT3_TASK.md). No change to product permissions, token ceiling or projection selection is approved. No model/service was started; owned QA test processes exited.

### Configuration audit

| Behavior | Source/configuration | Required evidence | Classification |
|---|---|---|---|
| QA only | No runtime/config changes | Source review plus independent focused tests/probes | test-only |

## Handoff

- **Current status:** QA2 complete, NOT READY; Sol Attempt 3 dispatched in a different worktree.
- **What was already done:** Attempt 2 and prior five findings were preserved and copied with file hashes; QA2 produced source review, two reproducible findings and eight focused passing tests.
- **What the next agent must do:** Repair both accepted findings, complete the configuration audit and independent re-review; PM runs canonical integration checks only after candidate acceptance.
- **What must not be repeated:** No self-approval, hidden setup fallback, live inference or main-checkout writes.
