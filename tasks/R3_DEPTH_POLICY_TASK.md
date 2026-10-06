# R3-D: package-wide JSON depth policy (decision 151, R3 batch)

## Assignment

- **Implementer:** Codex GPT-6.1 Sol, effort high, tier 2. This is security parsing hardening, which counts as high-risk. Review: a fresh Sol 6.1 plus Opus 5.5.
- **Branch and worktree:** `r3-depth-20261006` at `.tmp/worktrees/r3-depth`, based on `main`. It merges in the R3 batch after the R2 push (decision 146), never before.
- **Objective:** every JSON parse of untrusted, stored or network bytes in `src/image_correction` refuses over-deep input **before** any recursive parser runs, with one shared, documented policy. Today the CI fix added this only for the stored lineage, placement, operator and authorization decoders (`prompts.require_stored_json_depth`, `MAX_STORED_JSON_DEPTH = 64`).

## Inputs

- The CI-fix sibling-sweep inventory: `tasks/R2_CI_FIX_TASK.md`, section "Attempt 2 complete package parser sibling sweep". It lists 129 call sites in 60 modules; 91 are `NONE` (no pre-parse depth bound).
- CI-fix residuals recorded in `tasks/STATUS.md`:
  - request admission has no depth bound matching the stored-JSON bound;
  - unguarded stored-artifact parsers in `correction_runtime`, `correction_jobs`, `correction_production` and `candidate_coordinator`.
- The existing helper `require_stored_json_depth` in `prompts.py` and its tests (`tests/unit/test_ci_failure_invariants.py` and the decoder depth tests).

## Required behaviour

1. **Stated invariant (an allowlist, not a denylist).** Every call site that parses bytes or text not generated in-process in the same call must pass through one shared pre-parse depth guard. This covers files, store artifacts, database text, HTTP bodies, subprocess output and environment-provided JSON. The guard must be iterative, string- and escape-aware, and must count the root container as one level. Generated in-process round trips may stay unguarded only when they are classified as `GENERATED` with a reason.
2. **Policy and limits.**
   - Keep `MAX_STORED_JSON_DEPTH = 64` for stored artifacts (protocol-bound).
   - Decide whether network request admission (`correction_api._parse_envelope`, `correction_jobs_api._parse_json` and similar) uses the same constant or a separate named protocol constant. Record the reason; stored data peaks at depth 9.
   - Do not add user settings unless a value is a real deployment choice; classify every literal.
   - Over-deep input refuses with each module's existing typed error class and its existing HTTP status mapping. Never return a 500 or a partially parsed result.
3. **Coverage.** Convert every `NONE` site in the inventory, re-run the AST inventory at the end, and include the final table, which must show zero unexplained `NONE` rows. Exclude `b3_cluster_smoke.py`: the R2 B3 task is editing it. List its two sites as `deferred (R2 B3 branch)`.
4. **Tests.** Write a Hypothesis property per parser family: deep input never reaches the recursive parser, by patching the parser to fail if called, as in the existing forbidden-parser tests. Add exact boundary tests (depth 64 accepted, 65 refused, quoted and escaped brackets ignored), and an HTTP-mapping test per API family. Targeted mutants: 3-6, on the changed lines only.
5. **Hash scopes.** This branch will touch hash-scoped files. That is acceptable for R3, because the R3 batch requalifies once after merge. List every hash-scoped file you change in the handoff, so the PM can plan that requalification.

## Rules

- Canonical `.venv`, read-only: `PYTHONNOUSERSITE=1`, `PYTHONDONTWRITEBYTECODE=1`, `PYTHONPATH` set to this worktree's `src`. Assert the `image_correction` import origin.
- TEMP, TMP and caches go under the worktree's `.tmp/r3depth/`.
- No installs, network, GPU, live services, credentials or `.secrets/` access, full suite, commits or pushes.
- Do not edit `tasks/STATUS.md`, `tasks/PROJECT_CONTEXT.md`, `tasks/IMPLEMENTATION_PLAN.md`, or `b3_cluster_smoke.py` and its tests.
- **Tests to run:** only the test files that import a changed module, with `-n 2 -p no:cacheprovider --no-cov` and the basetemp under `.tmp/r3depth/`. Do not run the full suite.
- **Static checks:** ruff check and ruff format on `src tests scripts`, flake8 on `src tests`, and mypy.
- Clean up your scratch at the end; keep only the small reports you cite.

## Configuration impact

None expected: the depth limits are protocol-bound constants. If a limit turns out to be a deployment choice, add it as validated configuration with an example and an override test, and record it in the audit.

## Handoff

Append "Attempt 1" here with:
- the result;
- the invariant;
- the final inventory table;
- the bug-class sibling sweep;
- the checks table and mutants;
- the hash-scoped files changed;
- the Configuration audit (literal classes);
- the not_run items;
- the four labels.
