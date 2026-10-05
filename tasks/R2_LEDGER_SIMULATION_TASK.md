# R2 ledger-level stronger-model simulation (user decision 142)

## Assignment

- **Host and model:** Codex, GPT-6.1 Sol (`gpt-6.1-sol`), effort high. Tier 2, attempt 1.
- **Difficulty and risk:** moderately hard and **high-risk** (evidence binding, authorization, contract change).
- **Pre-mortem:** a Gemini 3.8 Flash high attack catalogue, `.tmp/agy-work/_results/premortem-ledger-*.json`. The PM copies it into this file before implementation. Turn every catalogue class into a tracked test table in attempt 1 (decision 130).
- **Review:** a fresh Sol 6.1 plus Opus 5.5, single pass, with findings by class and a sibling sweep.
- **Worktree:** `.tmp/worktrees/ledgersim-20261005`, branch `ledgersim-20261005`, base `main` at the PM-named commit.
- **Parallel task:** `tasks/R2_PLURAL_SUPPORT_PREVIEW_TASK.md` runs at the same time on another worktree. Expected overlap: `correction_review_operator.py`, `wp8_evaluation.py`, `wp8_live.py`, `cli.py`. Keep your edits there small and additive (new functions or models, versioned schemas) so the PM can merge both. Never reformat unrelated code.

## Problem (evidence: WP8 run `wp8-final-c`, 2026-10-05)

- Eight of 12 WP8 parents end `needs_review` / `planning_requires_review` with an **untrusted or missing requirement ledger** from Qwen3.5-2B. These are C01, C03, C07, C12 and zh-mug (planner coverage incomplete or non-atomic, normal plus repair attempts), C10 (planner schema `binding_target_kind` failed twice, 0 requirements) and json-lake (coverage `needs_review`).
- `_parent_failure_outcome` (`src/image_correction/correction_review_operator.py:1040-1062`) refuses any parent whose ledger is not `COMPLETE` and `TRUSTED`. A reviewed fork can replace only the audit plan, never the ledger, so these cases can produce no candidate at all.
- In addition, `fork_expectation` (`src/image_correction/wp8_evaluation.py:2294-2296`) offers simulation to such parents anyway. That is fail-closed, but it is misleading.
- PM evidence: `.tmp/wp8-operator/fork-drafts/REVIEW_SHEET.md` holds a per-unit Qwen failure analysis for C01, C03, C07, C10, C12, zh-mug and json-lake.

## Required behaviour

1. **Reviewed ledger replacement.** A versioned reviewed-fork packet (a new schema version; v1 keeps its exact meaning) may carry a `reviewed_ledger` alongside `reviewed_plan` when the parent's planning evidence shows a Qwen planner failure:
   - an untrusted or incomplete coverage verdict;
   - a planner schema or response failure after its bounded normal-plus-repair attempts;
   - no ledger at all.
2. **Fail-closed invariant (allowlist).** The child ledger is admitted only if all of these hold:
   - **(a)** It binds the parent's exact original prompt (id and sha256) and enhanced prompt identity.
   - **(b)** It passes the project's own ledger construction and validation. The `TRUSTED` / `COMPLETE` verdict must be **computed** by the existing deterministic coverage and atomicity checks against the prompt (`requirement_ledger.py` and its callers), never asserted by the packet.
   - **(c)** Every requirement span is located in the prompt by the same rules as the planner path. That covers Unicode, normalization, Vietnamese, CJK, XML/JSON/tag prompt forms and negation.
   - **(d)** It adds no permission and no requirement kind the request policy forbids.
   - **(e)** The reviewed plan reconciles against **that** ledger (`reconcile_audit_plan`, `CorrectionReviewBundle`).
   - **(f)** The lineage records:
     - the ledger source (`stronger_model_simulation` or `reviewer_corrected`);
     - the planner and reviewer identities;
     - the parent ledger digest (or its absence);
     - the parent failure codes and the new ledger digest.
   - **(g)** Qwen-first is proven from the parent evidence: the planner attempts used, all from the configured Qwen model.

   Anything else refuses with a fixed reason code and makes zero dispatches.
3. **Downstream verification.** The registration, decision and execution checks (`_verify_lineage`, around `:880-940`, and every consumer of `parent.ledger` or `bundle.ledger`) must verify the child's admitted ledger against its lineage. None may silently fall back to the parent ledger.
4. **WP8 harness.**
   - `fork_expectation` advertises `allowed_plan_sources`, plus a new allowed-ledger-source field, only when the operator would admit that path.
   - Requests for an untrusted-ledger parent offer ledger simulation.
   - Requests for a parent that has a trusted ledger but no plan keep plan-only simulation.
   - Parents where Qwen produced a plan keep `qwen_live_parent` / `reviewer_corrected`.
   - Update the operator docs and the WP8 procedure.
5. **Labelling.** Simulation output is replay evidence that names the simulating model, never a runtime endpoint (CLAUDE.md section 10). Existing historical artifacts and v1 packets are unchanged.

## Constraints

- Bug-class discipline (decision 130):
  - Design to the stated allowlist invariant.
  - Write Hypothesis property tests for the ledger admission invariant, using the `ci` profile, derandomized.
  - Do a class-level sibling sweep: every path that reads a ledger after a fork.
- Use the canonical `.venv` read-only, with `PYTHONPATH` set to the worktree `src`, `PYTHONNOUSERSITE=1` and `PYTHONDONTWRITEBYTECODE=1`. Assert the import origin.
- Scratch goes under the worktree `.tmp/` and is deleted at handoff. Use at most 2 pytest workers, delta tests only, and 3-10 targeted mutants.
- No GPU, models, network, installs, commits or pushes. Never open `.secrets/`. Run no broad `git status` in the main checkout.
- Run ruff, ruff format, flake8 and mypy on changed files.
- **Hash scopes.** List every `configs/dev.yaml` evidence scope your changed files fall in, using `scripts/verify_evidence_bindings.py` on the worktree. The PM schedules the affected phase A requalification. Do not edit `configs/dev.yaml` evidence lines.

## Configuration impact

- Expect new bounded limits, such as the maximum reviewed-ledger requirements and bytes. They are protocol-bound if they reuse existing ledger limits, otherwise configurable.
- If you add a setting, put it in the schema, `configs/*.example.yaml` and the profiles, with an override test.
- Name each new setting and its literal class in the Configuration audit.

## Required handoff

Append "Attempt 1" here with:
- the design and the stated invariant;
- the pre-mortem test table, with each class and its status;
- the sibling sweep;
- the diff summary, tests, mutants and checks;
- the hash-scope impact list;
- the Configuration audit table;
- the not_run items;
- the four labels: **Current status**, **What was already done**, **What the next agent must do**, **What must not be repeated**.

Write a one-page copy to `.tmp/ledgersim-final.md` in the worktree.
