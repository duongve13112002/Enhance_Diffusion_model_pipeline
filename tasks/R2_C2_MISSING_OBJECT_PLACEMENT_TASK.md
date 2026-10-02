# R2 C2: missing-object placement and host-region planning

- **Assigned:** 2026-10-02 by the PM, under user decision 122: code first, GPU once at the end, independent work in parallel. It runs in parallel with R-F1.
- **Responsible role:** AI Engineer and Developer.
- **Host and model:** Claude Code, Opus 5.5 (`claude-opus-5-5`), agent definition `opus-implementer-high`, tier 3, attempt 1 of 4.
- **Difficulty:** hard. It is new runtime behavior across the planner, support assembly and the correction flow, it is architecture-relevant, and it sits on evidence-hashed paths.
- **Effort:** high.
- **Worktree:** `.tmp/worktrees/c2-20261002`, branch `c2-20261002`, base `2601c54`.

## Objective

When a mandatory requirement asks for an object that is absent from the generated image, the pipeline must plan where to add it, then pass that placement to the editors as a bounded edit region. Today such requirements stop at review. SAM cannot segment an object that is not there (AGENTS.md section 10: "Missing objects require host-region or placement logic").

## Context (read these, not the whole history)

- AGENTS.md section 10.
- `tasks/R2_CAPABILITY_AUDIT_REPORT.md`, row C2: missing objects stop at review, and `PLACEMENT_REFINE_V06` is a prompt with no runtime code (`observation_audit.py:559-577`). Downstream placement support already exists (`support_assembly.py:549-580`).
- STATUS decision 77, which deferred this task. Plan R2 now places it before the final GPU batch (decision 122).
- `docs/architecture.md`; `prompts/README.md` and the `PLACEMENT_REFINE_V06` prompt; `contracts/README.md`.
- `tasks/IMPLEMENTATION_PLAN.md` line 767: the "missing-object placement distinction" in selection and support.
- `tasks/LESSONS_LEARNED.md`, the last 5 entries.

## Scope

1. **Discovery first.** Map the current path for an absent target:
   - planner and ledger;
   - observation audit;
   - SAM support;
   - `support_assembly` placement support;
   - editor capabilities (mask transport, canvas);
   - review outcome.

   Write a short design under "Design" in this file. Cover:
   - how a placement is proposed: Qwen3.5-2B, the first VLM, through `PLACEMENT_REFINE_V06` or its successor, constrained by a host region from SAM or the VLM where a host exists;
   - how it is validated: bounds, overlap with protected regions, plausibility, and the relations or counts the requirement implies;
   - how it becomes an edit region with a mask, or a soft hint for Gemini;
   - its failure, no-op and review paths;
   - how a placement relates to edit permissions; it must never widen them silently.
2. **Implement** the design end to end on CPU-testable seams. Use the existing provider-neutral editor interfaces and do not couple anything to one editor. Respect the backend capability boundaries: Qwen has no mask transport, and Gemini masks are soft hints.
3. **Ambiguity rule.** If a product-semantics question is not resolved by the docs, put it under "Questions for the PM" with your recommendation, then continue with the most conservative option (route to review). Do not guess an edit-permission expansion. Examples: may the pipeline invent a host region when none exists; how many placement candidates are allowed.

## Out of scope

- GPU or live model runs. Qwen and Gemini are exercised only through labeled test doubles; the PM runs the live check in the final GPU batch.
- Evidence rebinding; commit and push.

## Acceptance criteria

- Absent-object requirements no longer stop at review when a valid placement exists. They still route to review when placement fails validation or is ambiguous, and the reason code says which.
- Tests:
  - CPU tests cover:
    - valid placement;
    - no host region;
    - placement overlapping a protected region;
    - count and relation constraints, for example "add a second cup on the table";
    - negation (never add a forbidden object);
    - a VLM schema failure with one bounded repair;
    - each editor capability path (native mask, soft hint, mask-less editor).
  - Doubles are labeled as test doubles.
  - 3-10 targeted mutants.
- Contracts and prompts: any changed record or wire shape is versioned. Old records decode deterministically, or are refused with a clear code.
- ruff, ruff format, flake8 and mypy (CI scope) clean. Run only the focused test files, serially.
- A hash-scope impact table: which bound reports' closures include the files you changed. The PM requalifies them in the final GPU batch.

## Constraints

- AGENTS.md sections 4-7.
- Interpreter: `D:\Project_github\Enhance_Diffusion_model_pipeline\.venv\Scripts\python.exe`, read-only.
- Set `PYTHONNOUSERSITE=1` and `PYTHONDONTWRITEBYTECODE=1`. Assert that `image_correction` is imported from this worktree's `src`.
- Put TMP, TEMP and TMPDIR under `<worktree>/.tmp/c2/`.
- Run pytest with `-p no:cacheprovider` and a unique `--basetemp`.
- Never use `-n`; run one pytest process at a time. Another agent works in parallel, and the laptop overheats.
- Copied-tree mutants use `PYTHONPATH=<copy>/src` and `-o pythonpath=<copy>/src`.
- No full suite.
- Decision 122: keep paperwork short. Record your work only in this task file. Update the docs once, at the end, briefly: `docs/architecture.md` or the relevant design doc, `prompts/` and `contracts/` if changed, and a short `implementation-notes.md` entry.
- Delete your own scratch before handoff.

## Security cautions

- Never open, list, search, copy or hash anything under `.secrets/`.
- No installs, network, GPU, providers or Gemini.
- No broad `git status` from the main checkout. In the worktree, `git status` is fine.
- No commit and no push. Do not edit `runs/` or `configs/` evidence bindings.

## Configuration impact

Expected new settings, to be confirmed in Design:
- the placement candidate count;
- the minimum and maximum placement-box size relative to the image;
- the protected-overlap tolerance;
- the VLM placement call and repair budget;
- the placement timeout.

Each must be validated configuration, added to `configs/dev.yaml` and the relevant example profiles, and override-tested with a non-default value. Classify every new literal as configurable, protocol-bound, safety-bound or test-only. Never hide a material default in a source model field.

## Required handoff

Keep the handoff to about one page. It must contain:
- the result;
- a table of checks;
- the Configuration audit table, one row per new or changed value;
- the hash-scope impact table;
- "Questions for the PM";
- not_run items;
- **Current status**, **What was already done**, **What the next agent must do**, **What must not be repeated**.
