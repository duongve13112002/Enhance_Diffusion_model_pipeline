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

## PM rulings after the pre-mortem (2026-10-06)

The attack catalogue is `tasks/R3_DEPTH_POLICY_PREMORTEM.md`. Turn every row into a tracked test-table entry in attempt 1, or name the existing test that covers it, and design to its allowlist invariant. These rulings override the sections above where they differ.

1. **Inventory (issue 1, C1, C8).** Regenerate the inventory at the base commit. Select by parser capability, meaning anything that turns bytes or text into containers: `json.loads`, `json.load`, `JSONDecoder.decode` and `raw_decode`, `model_validate_json`, `TypeAdapter.validate_json`, `pydantic_core.from_json`, HTTP `.json()`, FastAPI body models, and `yaml` loaders. Selecting by function name is not enough. Make the inventory a tracked AST allowlist test with closed classes (`GENERATED-from-bounded-source` with an `upstream` field, `STRING-TOKEN`, `LIBRARY-INTERNAL` with its byte cap, `YAML-separate`, `DEFERRED-B3`). An unknown call fails the test.
2. **B3 (issue 2).** Defer all four `b3_cluster_smoke.py` sites as `DEFERRED-B3`.
3. **One scanner, named per-family limits (issue 3, P1, P2).** Do not silently change any existing limit:
   - Keep Linux frame 2, knowledge import 128, prompt nesting 32/256 and WP8 64.
   - Stored artifacts keep `MAX_STORED_JSON_DEPTH = 64`.
   - Network request admission gets a separate `MAX_REQUEST_JSON_DEPTH`, no greater than 64 minus the deepest wrapping that any stored read-back path adds. Measure that wrapping and record it. Use 32 unless the measurement requires a lower value.
   - The VLM gateway body limit is derived from the existing validated `max_json_schema_depth` plus its fixed envelope offset, so that schema depths up to 64 stay reachable with their current error code. Do not add a new setting or edit `config.py`.
4. **Fail-closed mapping (issue 4, E1, E2, E3).** A depth refusal never maps to `None`, `False`, a default value or "not JSON".
   - At `correction_jobs._composite_link` it raises the store's conflict or store error, and no row is inserted.
   - Knowledge import refuses depth above 128 rather than classifying the content as text.
   - Admission routes return their existing 422 code; stored-integrity paths use their existing integrity code. Never a 500, never a retryable 409.
5. **Tests patch the real parser (issue 5, C2).** Each family's forbidden-parser test patches the parser that site actually uses: jiter/pydantic, `raw_decode`, the httpx `.json()` path or `json.loads`.
6. **Configuration impact (issue 6).** The gateway body limit is derived, not configured. Record it in the audit as derived from `max_json_schema_depth`, with a test at the value 64.
7. **Guard module (issue 7, S1-S4, P5).** Add a new stdlib-only leaf module with these properties:
   - It accepts `str`, `bytes`, `bytearray` and `memoryview`.
   - It reads the parser's own characters (`json.detect_encoding` for `json.loads` bytes; UTF-8 only for jiter).
   - It floors depth at 0.
   - It has a fast path (count of `[` and `{` not above the limit) and a C-speed slow path, property-tested equal to a reference scanner.
   - The guard and the parse take the same object (C9).
   - `prompts.require_stored_json_depth` delegates to it and keeps its API.
   - Fix the Linux PRE2 frame bypass (S3) by refusing non-ASCII frames.
   - Add the new module to every evidence hash scope that includes a caller (R1).
8. **YAML (issue 8, C8).** Out of scope for the JSON scanner. Classify YAML loaders as `YAML-separate` in the allowlist. A YAML composer depth guard is a recorded R3 residual, because those files are operator-owned configuration.
9. **FastAPI body models (C1, E7).** Where a byte cap already exists, convert them to a bounded `request.stream()` read plus `validate_json_bounded`, keeping the hand-parsed siblings' 422 code. Otherwise allowlist them as `LIBRARY-INTERNAL` with the cap named, and list them as residuals.
10. **Ordering and secrecy (E4, E5, E6).** The order is size cap, then hash or identity check, then depth, then parse. Refusal messages are constants. Guard every unit before the first write.