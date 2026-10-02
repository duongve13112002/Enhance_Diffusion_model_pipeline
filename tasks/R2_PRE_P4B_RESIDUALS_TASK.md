# R2 pre-P4b residual fixes (user decision 116, 2026-10-02)

## Task brief

- **Task name:** R2 pre-P4b residuals: review route binding and narrow exception handling.
- **Responsible role:** Developer.
- **Host, model and tier:** Codex CLI, GPT-6.1 Sol (`gpt-6.1-sol`), tier 2 attempt 1. Difficulty medium, with evidence-binding risk. Effort high. Reviews: a fresh GPT-6.1 Sol and a fresh Opus 5.5. Skills: `config-audit`, `handoff-report`.
- **Why now:** both files are in served-evidence hash scopes. The user chose to fix them before P4b, so the GPU requalification runs once on final code.
- **Objective and required behaviour:**
  1. **Review route binding** (Opus D6 Attempt 2 note 1, `candidate_coordinator.py` `review_candidate`, about lines 675-683). Today ACCEPT looks up the route in the live configuration by `job.candidate_index`.
     - If an operator lowers `max_edit_rounds` while a job is paused, ACCEPT raises `IndexError`.
     - If the operator switches the route from `deterministic_composite` to `native_only`, the durable integrity guard is skipped.
     - Required: decide whether the candidate is a composite from its persisted record (its stored composite provenance or recorded preservation strategy), never from the live configuration. A stored composite candidate always needs `_has_durable_composite_integrity` before ACCEPT.
     - If the live route for that ordinal is missing or no longer matches the persisted candidate's service and strategy, ACCEPT refuses with a fixed `CandidateCoordinatorError` code and moves nothing; REJECT stays possible.
     - Add tracked regressions for both config-change cases.
  2. **Narrow exception handling.**
     - `candidate_coordinator.py:566` catches `AttributeError` in the composite persistence-failure branch.
     - `correction_production.py:565` catches `AttributeError` beside `TypeError`, `ValueError` and `QwenPromptError`.
     - Remove `AttributeError` where it only hides programming errors. Keep it only where a documented, tested input shape genuinely raises it, and say why in a comment.
     - Add a test that a programming error now propagates instead of settling as a review outcome.
- **Unchanged:** native routes, the D6 automatic gate, the empty-mask pause, the persistence-failure settlement to `needs_review`, every refusal code that exists today, and `configs/`.
- **Out of scope:** new modules, configuration keys, profiles, live runs.
- **Acceptance criteria:** the regressions fail on the base code and pass after the fix; the focused D6, coordinator, runtime, production and hash-scope tests pass; 3-6 targeted mutants are killed.

## Configuration impact (before runtime edits)

None. No setting, default or profile changes. The new refusal is a fixed protocol code (protocol-bound). `max_edit_rounds` and `correction.preservation.*` are only read, as today; this task adds failure tests for changing them while a job is paused.
