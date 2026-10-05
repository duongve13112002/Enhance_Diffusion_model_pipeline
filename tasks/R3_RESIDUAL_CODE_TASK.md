# R3 residual code bundle (user decision 146)

## Assignment

- **Host and model:** Codex GPT-6 Luna (`gpt-6-luna`), tier 1, effort high.
- **Review:** one fresh Sonnet 5.5 (cross-family).
- **Branch:** `r3-resid-20261005` in `.tmp/worktrees/r3-resid-20261005`, from `main` at the commit named in the launch prompt.
- **Merge:** after the R2 push and green CI, as part of the R3 batch. Do not touch `main`.
- **Difficulty:** easy to medium. None of the items changes authorization semantics.

## Items

Fix each item, or prove it obsolete with evidence. For each one:
- record the bug class and a sibling sweep;
- add a tracked regression test.

1. **Duplicate import.** `correction_review_operator.parse_operator_review_decision` has a function-local `from .support_preview import canonical_json` that duplicates a module-level import. Remove the duplicate, but only if no import cycle results; prove that by importing the module in a fresh interpreter.
2. **Operator test leaves directories behind.** `tests/unit/test_correction_review_operator.py` leaves directories under `.tmp/tests` after a passing run.
   - Make cleanup deterministic.
   - An `rmtree` failure in teardown must not mask the original test failure (Opus RESID3 note).
   - Sweep the sibling operator tests for the same pattern.
3. **WP8 report summary decode test.** The summary decode in `wp8_report` (around the `final_report` artifact read) has no tracked test. Add tests for:
   - deep nesting;
   - invalid JSON;
   - invalid UTF-8;
   - digest-mismatch precedence: the mismatch error must win and the decoder must not be called;
   - a valid object.

   Use the real `_build_model` branch with labelled doubles.
4. **Budget refusal masking (Opus RESID3).** The budget refusal code can mask a non-budget refusal, with behaviour unchanged from base. Find it from the RESID3 notes in `tasks/R2_PRE_P4B_RESIDUALS_TASK.md`. Make the original refusal reason survive. Do not change any budget amount or limit.
5. **SAM exact-budget test (P3).** See the SAM residual notes in `tasks/PROJECT_CONTEXT.md` and the SAM task files. Add the missing exact-boundary test, and fix the code only if that test proves a defect.
6. **SDXL peak telemetry in the WP8 harness.** The WP8 execute stage records no peak VRAM or RSS for SDXL rows; the round-3 operator had to sample FLUX by hand.
   - If the harness already has a telemetry hook for other families, wire SDXL into it the same way.
   - If none exists, stop at a written design in this file. Adding a new sampler is a design change that needs PM approval.

## Out of scope

- D7b frontend residuals, UNC and CA F2.
- Anything that changes authorization, evidence binding, budgets or edit permissions.

If an item turns out to need one of these, stop on that item and record why.

## Rules

- Follow `AGENTS.md`. Read `tasks/LESSONS_LEARNED.md` first.
- **Python:** the canonical `.venv` read-only, with `PYTHONPATH=<worktree>\src`, `PYTHONNOUSERSITE=1` and `PYTHONDONTWRITEBYTECODE=1`. Assert the import origin.
- **Pytest:** at most 2 workers, `--no-cov -p no:cacheprovider`, basetemp under the worktree `.tmp/`. Delta tests only; no full suite.
- **Laptop heat:** another branch may be testing at the same time, so keep runs short.
- **Mutation testing:** targeted, 3-10 mutants on your changed lines only.
- **Never:** installs, network, GPU, `.secrets/`, writes under `runs/`, commits or pushes. The PM commits.
- **Cleanup:** delete your scratch at the end and report the space reclaimed.

## Handoff

Append "Attempt 1" here with:
- one row per item: fixed, obsolete or stopped, with its evidence;
- the checks table (ruff, ruff format, flake8, mypy on the changed files, delta tests, mutants);
- the configuration audit (expected: no setting changes);
- not_run;
- the four labels.
