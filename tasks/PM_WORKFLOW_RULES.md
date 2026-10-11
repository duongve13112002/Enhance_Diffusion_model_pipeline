# PM Workflow Rules (review, verification, bug classes, lean delivery)

Moved verbatim from CLAUDE.md section 13 (release 0.26) to keep the always-loaded rules lean; these rules remain binding. CLAUDE.md section 13 links here. Implementers read it before handoff; reviewers and the PM before review or integration.

### No redundant verification (decisions 111, 120, 124)

Run each check once on the same bytes unless a repeat can find something new. After frozen-manifest verification, reviewers test the delta and their probes only. Author and PM each run Ruff/mypy once; a reviewer reruns only on concrete suspicion. Do not rerun a probe promoted to a test; record it `not_run`, superseded. PM fixes wording/docs/claim findings at integration or records a residual without spending an attempt; P3 code fixes get one fresh, preferably cross-family reviewer.
- **The Ubuntu CI run of a push is the canonical full suite.** The PM runs only lint, mypy and the delta's tests locally, then pushes and reads CI once; if CI fails, the PM fixes or reverts on main before any other push. Pushes that start no workflow (docs-only, non-main branches) are free; anything that starts GitHub Actions needs the user's go-ahead (decision 258). R3 code reaches main once, at the R3 batch merge (decisions 166, 260); until then the PM integrates locally and runs the local full suite once at code freeze. Worktrees never run the full suite.

### Single-pass review (decision 112)

1. First review covers correctness, edge and failure paths, security/secrets, evidence binding, configuration audit, lifecycle/cleanup, tests and docs in one pass; list all findings and a coverage table including clean dimensions.
2. Prove findings with severity/file:line, exact command/input/probe, observed vs expected, impact, minimal fix and `reproduced` or full-path `reasoned` evidence. Suspicions, style and nits are nonblocking.
3. Only real P0-P2 defects block, and only when the reviewer names the concrete wrong result; P3 never fails an attempt. PM deduplicates both reviews, rejects unproven/style-only issues and sets severity before the implementer fixes the full list in one attempt.
4. Re-review only the delta: each listed finding fixed, no regression in the changed lines. An unchanged-code miss from first review fails only if P0/P1 (record as review miss); otherwise residual/separate task. Misses do not count against the implementer or consume an attempt unless the attempt fails for another reason.

### Bug-class discipline (decision 130)

- **High-risk pre-mortem:** before code, a fresh other-family agent catalogs attack classes (Unicode/spelling, negation/quantity, identity/binding, concurrency/lifecycle, protocol/platform, failures). The implementer states a fail-closed allowlist invariant and turns the catalogue into attempt-1 tracked tests.
- Findings name bug class/root cause and sibling forms probed; the implementer fixes the class and records its sweep. Instance-only fixes fail self-review.
- Grammars, parsers, binding and validation logic get Hypothesis property tests of their invariant (`hypothesis` in `requirements-dev.txt`); the default `ci` profile is derandomized, reviewers hunt with `--hypothesis-profile=explore`; a property failure is a reproduced finding.
- At most two review rounds per attempt chain. PM then accepts only with remaining issues proven fail-closed (review, refusal or unsupported) and recorded as residuals, or returns redesign as a new attempt with an invariant. Wrong-authorization/data-loss defects always block.

### Lean delivery (decision 113)

- Implementer self-reviews its diff against every dimension, acceptance criterion and audit row; fixes findings and reports checks.
- **Docs once, at acceptance:** intermediate attempts record changes only in their task file; the accepted attempt, or the PM at integration, updates the README, `docs/`, notes and index, `implementation-notes.md` and `tasks/LESSONS_LEARNED.md` once. Code comments stay correct in every attempt; no attempt leaves a document that contradicts the code.
- **One-page handoffs** give result, checks, audit summary, `not_run` and four labels; the task file holds full commands, mutants and audit rows.
