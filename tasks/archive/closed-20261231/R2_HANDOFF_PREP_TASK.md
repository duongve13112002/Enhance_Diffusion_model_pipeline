> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R2 handoff preparation (user decision 146)

## Assignment

- **Host and agent:** Claude Code, `sonnet-implementer-low` (`claude-sonnet-5-5`, effort low, skill `handoff-report`).
- **Scope:** docs-only drafting.
- **Branch:** `r2-handoff-20261005` in `.tmp/worktrees/r2-handoff-20261005`.
- **Merge:** this branch is R2 delivery work, so the PM may merge it before the R2 push.

## Goal

Prepare the R2 delivery documents now, while the GPU lane finishes requalification and `wp8-final-e`. Then the final step only has to insert verified results.

## Required output

1. **`tasks/R2_FINAL_REPORT_DRAFT.md`:** an English skeleton of the final R2 report. The PM writes the Vietnamese chat version from it.
   - For each Plan R2 work package (see `tasks/IMPLEMENTATION_PLAN.md` and `tasks/PROJECT_CONTEXT.md`), state what is merged and on which commit.
   - List the evidence roots under `runs/r2-final/`, the open residuals, and the user decisions 101-146 that shaped scope.
   - Every result that does not exist yet is marked `PENDING: <what produces it>`, for example "PENDING: wp8-final-e report". Never invent a number.
2. **`tasks/R2_P8_ASTRA_AUDIT_TASK.md`:** the brief for the P8 independent audit by Codex GPT-6 Astra, after the push and CI.
   - Scope: read-only audit of `main` against `AGENTS.md`, the configuration-audit gate, the evidence bindings, secrets hygiene and the delivery claims.
   - Use the assignment template in `tasks/AGENT_TASK_TEMPLATE.md`.
3. **Release-claim inventory:** find every README and `docs/` sentence that states an R2 result.
   - Check each one against committed evidence.
   - List the ones that must be updated after `wp8-final-e`: exact file, line and proposed wording, kept inside the draft. Do not edit README or `docs/` yet.
4. **Private artifact plan (decision 141).** List which files the private R2 artifact should contain: reports, evidence manifests and the WP8 report. State that it must contain no secrets, model weights or private source images unless the user approves. Then list the open questions about it.

## Rules

- Docs only, and only new files under `tasks/`. Do not edit `README.md`, `docs/`, `src/`, `tests/`, `configs/`, `tasks/STATUS.md` or `tasks/PROJECT_CONTEXT.md`.
- Read evidence in the main checkout read-only (`D:\Project_github\Enhance_Diffusion_model_pipeline`). Never write under `runs/`. Never open `.secrets/`.
- No tests, GPU, network, installs, commits or pushes. Never ask the user; record open questions.

## Handoff

Append "Attempt 1" here with:
- the files created;
- the open questions;
- not_run;
- the four labels.

## Attempt 1

- **Result:** drafted by `sonnet-implementer-low` (Sonnet 5.5); docs-only, uncommitted, no tests run.
- **Files created:** `tasks/R2_FINAL_REPORT_DRAFT.md` (report skeleton, release-claim inventory with 15 rows, private artifact plan, open questions) and `tasks/R2_P8_ASTRA_AUDIT_TASK.md` (P8 Astra audit brief).
- **Open questions:** listed at the end of section 8 of the draft (fixture image privacy, simulated ledger inclusion, quoted commit, Qwen rows in wp8-final-e, decision list length, decisions 102-104 unread, takeown for locked scratch).
- **not_run:** tests, GPU, network, installs, commits, pushes; decisions 102-104 and the full wording of several decisions were not read; WP1, WP6 and WP11 merge commits not located.
- **Current status:** REVIEWING (PM merge before the R2 push).
- **What was already done:** both documents drafted; every unknown result is marked PENDING.
- **What the next agent must do:** after wp8-final-e, the B3 rerun, the push and CI, replace each PENDING, apply the 15 claim rows, then run the P8 audit.
- **What must not be repeated:** the evidence survey; the drafts hold no invented numbers.
