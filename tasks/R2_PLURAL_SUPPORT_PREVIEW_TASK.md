# R2 plural-target support: pre-debit SAM preview, approved candidate sets and interaction envelope (user decision 142, option A + C)

## Assignment

- **Host and model:** Codex, GPT-6.1 Sol (`gpt-6.1-sol`), effort high. Tier 2, attempt 1.
- **Difficulty and risk:** moderately hard and **high-risk** (authorization, pixel integrity, GPU lifecycle, architecture).
- **Pre-mortem:** Gemini 3.8 Flash high (`.tmp/agy-work/_results/premortem-plural-*.json`). The PM copies it into this file before implementation. Turn every class into a tracked test table in attempt 1.
- **Review:** a fresh Sol 6.1 plus Opus 5.5.
- **Worktree:** `.tmp/worktrees/plural-20261005`, branch `plural-20261005`.
- **Parallel task:** `tasks/R2_LEDGER_SIMULATION_TASK.md` runs at the same time. The expected overlap is in `correction_review_operator.py`, `wp8_evaluation.py`, `wp8_live.py` and `cli.py`. Keep those edits additive and versioned so the PM can merge both.

## Problem (evidence: WP8 run `wp8-final-c`, C04)

- C04 prompt: "children playing together". The source shows three children standing in a row. The reviewed plan targets SAM `child` with `selection: all`.
- `support_assembly.py:578-581` returns `NEEDS_REVIEW` / `all_instances_not_authorized` whenever an `all` region yields more than one candidate, because "the audit wire does not carry a source-bound plural authorization". The plural target is therefore unreachable.
- SAM runs only inside execution, **after the generation debit**. So a zero-candidate or many-candidate stop loses the reservation, and the reviewer never sees the masks before approving support (the decision packets carry `accepted_candidates: {}`).
- A silhouette-only union mask also cannot express an interaction: hands reaching or joining across the gaps fall outside the mask.

## Required behaviour

1. **A: pre-debit support preview.**
   - Add a support-preview step for a reviewed child whose plan is approved for review but not yet authorized for generation. It runs the configured SAM 3 service (Transformers `Sam3Model`/`Sam3Processor`, through the existing segmentation client) for every `existing` region, with no generation debit and no editor call.
   - It persists durable artifacts: each SAM response with its sha256, the candidate masks, a deterministic preview image per region (overlay), and a preview manifest bound to the job, plan, source, config and policy hashes.
   - Reruns are idempotent. Lifecycle follows CLAUDE.md section 8: load on demand and unload when drained.
2. **A: approved candidate set.**
   - A new decision schema version lets the reviewer approve, for each `all` region, an **exact set** of candidate ids bound to that preview's `sam_response_sha256`.
   - At execution, support assembly must use the **frozen preview SAM response** bound by hash, not a fresh nondeterministic SAM call. It may run an `all` region with more than one candidate only when the approved set equals the frozen candidates. Any absence, extra, mismatch or changed hash refuses **before** the debit.
   - Zero candidates, or more candidates than the configured cap, become a pre-debit review outcome.
   - The existing `one` and `roi` approval paths keep their meaning.
3. **C: interaction envelope.**
   - For edits whose operation requires inter-instance space (`interaction`, plus any other operation the contract defines as layout-changing), the reviewer may approve an **envelope** region, but only when the request policy permits layout change.
   - The envelope is computed deterministically from the approved candidate union: a closed hull plus a configured dilation, clipped to the image. It is never a caller-supplied polygon.
   - Its pixels are editable support. Preservation and the `deterministic_composite` boundary use the envelope as the support mask. Outside the envelope, the zero-mismatch rule is unchanged. The envelope area is bounded by a configured maximum image fraction, and anything larger refuses.
   - The envelope geometry and its digest go into the support evidence, the verification and the report.
4. **Wiring.** Add the CLI and API operator commands, plus the WP8 harness phase between `fork` and `execute`:
   - a `support-preview` phase that writes the preview paths into the decision requests;
   - decision requests that carry the candidates and preview paths.

   Document them in `tests/CPU_GPU_TEST_PLAN.md`, `docs/gpu-execution.md` and `docs/architecture.md`.
5. **Semantics.** Never split a coupled scene edit into independent per-instance edits (CLAUDE.md section 8). Never expand edit permissions. A plural approval authorizes exactly the frozen instances.

## Constraints

- Bug-class discipline (decision 130): design to the stated fail-closed invariant. Write Hypothesis property tests for candidate-set binding and envelope geometry: containment, determinism, area bound and clipping. Do a sibling sweep of every consumer of the support evidence and SAM responses.
- Use the canonical `.venv` read-only, with `PYTHONPATH` set to the worktree `src`, `PYTHONNOUSERSITE=1` and `PYTHONDONTWRITEBYTECODE=1`. Assert the import origin. Scratch goes under the worktree `.tmp/` and is deleted at handoff.
- CPU tests only, with labelled SAM doubles. Provide a documented GPU smoke command for the preview phase; the PM runs it in the WP8 rerun.
- At most 2 pytest workers, delta tests only, and 3-10 targeted mutants. Run ruff, format, flake8 and mypy on changed files.
- No GPU, models, network, installs, commits or pushes. Never open `.secrets/`. No broad `git status` in the main checkout.
- **Hash scopes:** list every `configs/dev.yaml` evidence scope the changed files fall in. Do not edit evidence lines.

## Configuration impact (expected)

- New settings:
  - the envelope dilation in pixels;
  - the maximum envelope fraction of the image;
  - the maximum candidates per plural set;
  - the preview image size;
  - the preview overlay format, only if it is not protocol-bound.
- Each goes in the validated schema, `configs/*.example.yaml`, the dev, WP8 and Linux profiles where relevant, and the docs, with an override test.
- Classify every retained literal in the Configuration audit.

## Required handoff

Append "Attempt 1" here with:
- the design and invariant;
- the pre-mortem test table;
- the sibling sweep;
- the diff summary, tests, mutants and checks;
- the hash-scope impact;
- the Configuration audit table;
- the GPU smoke command;
- the not_run items;
- the four labels: **Current status**, **What was already done**, **What the next agent must do**, **What must not be repeated**.

Write a one-page copy to `.tmp/plural-final.md` in the worktree.
