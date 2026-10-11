# PM Integration Procedure (PM-only detail of CLAUDE.md section 13, workflow rules)

Moved verbatim from CLAUDE.md (release 0.26). Worker-facing review, verification, bug-class and delivery rules stay in CLAUDE.md section 13.

- PM fixes wording/docs/claim findings at integration or records a residual without spending an attempt; P3 code fixes get one fresh, preferably cross-family reviewer.
- **Ubuntu CI of a push is the canonical full suite:** the PM runs only lint, mypy and the delta's tests locally, pushes and reads CI once; on failure fixes or reverts on main before any other push. Pushes that start no workflow (docs-only, non-main branches) are free; anything starting GitHub Actions needs the user's go-ahead (decision 258). R3 code reaches main once, at the R3 batch merge (decisions 166, 260); until then the PM integrates locally and runs the local full suite once at code freeze. Worktrees never run the full suite.

- **Single-pass review (112):** the PM deduplicates both reviews, rejects unproven/style-only issues and sets severity before the implementer fixes the full list in one attempt.
- **Bug-class discipline (130):** after at most two review rounds the PM accepts only with remaining issues proven fail-closed (review, refusal or unsupported) and recorded as residuals, or returns redesign as a new attempt with an invariant.
