> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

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

## Configuration impact

**None.** This bundle only removes a duplicate import, hardens test cleanup, adds report-decoding regression coverage, preserves an existing refusal reason, adds an exact-boundary regression, and documents telemetry design if no existing hook covers SDXL. It does not change runtime settings, schemas, profiles, resource limits, routes, or lifecycle behavior. Retained literals belong to existing protocol/safety behavior or test-only fixtures; classify any changed runtime literal in the completion audit.

## Implementation plan

1. Inspect the six target call paths, prior RESID3/SAM/WP8 task evidence, and sibling operator tests before editing.
2. Remove the function-local duplicate import only after checking module imports and confirm a fresh interpreter can import `image_correction.correction_review_operator` from this worktree.
3. Make operator test scratch cleanup deterministic and preserve an active test exception if cleanup itself fails; sweep sibling tests for the same failure pattern.
4. Add labelled-double `_build_model` tests for deeply nested, invalid JSON, invalid UTF-8, digest mismatch before decode, and valid summary objects.
5. Repair the identified budget-refusal masking defect without changing any numeric limit; add a regression preserving the earlier non-budget refusal.
6. Add the missing SAM exact-budget boundary test and change production code only if the test demonstrates a defect.
7. Inspect WP8 execute-stage telemetry wiring for existing SDXL-compatible VRAM/RSS hooks. Reuse an existing hook if present; otherwise stop at a design record in this brief.
8. Run only targeted CPU checks under the specified canonical interpreter, then lint/format/flake8/mypy on changed files and targeted mutants. Do not run GPU, network, full-suite, or live/provider work.
9. Append the row-by-row attempt table, checks, configuration audit, not_run list, handoff, labels, and scratch-cleanup evidence here.

## Handoff

Append "Attempt 1" here with:
- one row per item: fixed, obsolete or stopped, with its evidence;
- the checks table (ruff, ruff format, flake8, mypy on the changed files, delta tests, mutants);
- the configuration audit (expected: no setting changes);
- not_run;
- the four labels.

### Item 6 design boundary

The WP8 execute path has a step-progress telemetry hook but no per-row peak VRAM or process-tree RSS sampler. `wp8_live_process` uses `nvidia-smi` for selected-device discovery/ownership checks, not interval peak accounting; existing smoke samplers are owned by other backends and do not observe WP8 rows. A future implementation needs a row-scoped sampler started at dispatch and stopped after success, failure, timeout, cancellation and owned-process cleanup. It must identify the actual editor worker/process tree and selected GPU IDs, report peak RSS and per-device board use separately, distinguish unavailable telemetry from zero, and include sampling cadence/resource overhead in a validated example profile with override/failure tests. A new sampler, ownership seam, or setting is a design change and remains stopped pending PM approval.

## Attempt 1

### Completion report

**Current status: REVIEWING.** This is an uncommitted CPU/source candidate on `r3-resid-20261005`, based on `3ca4dd9`; no independent review, integration, commit or push is claimed.

| Item | Result | Evidence |
|---|---|---|
| 1. `canonical_json` import | fixed | The source did not contain the brief's claimed module-level duplicate: two function-local imports existed. Consolidated them into the existing module-level `.support_preview` import. A fresh canonical-interpreter import of `image_correction.correction_review_operator` succeeded and resolved to this worktree, showing no import cycle. |
| 2. Operator test scratch | fixed | The shared `project_tmp` fixture now removes its owned `.tmp/tests/<node>-<nonce>` tree and tolerates an owner fixture removing the parent first. New deterministic/idempotent cleanup regression plus existing `_remove_test_run` exception-identity/note tests pass. Sibling sweep: `test_support_preview_operator.py` and `test_support_preview_attempt2_operator.py` both use the shared fixture; no direct unguarded `rmtree` teardown remained. |
| 3. WP8 summary decode | fixed | Added real `_build_model` branch tests with a labeled final-report artifact double: 10,000-level nesting, malformed JSON, invalid UTF-8, digest mismatch with a decoder spy that remains uncalled, and a valid object. All five pass. |
| 4. Budget refusal masking | fixed | When no route fits, the first fixed-code input refusal now survives another route's over-budget result; route traversal and fitting-route success priority remain unchanged. Both route orders are tested; no budget value or limit changed. |
| 5. SAM exact boundary | fixed (test only) | New ASGI regression injects a rounded remaining time above the service endpoint budget and asserts the exact budget reaches `segment`. Existing min-clamp already behaves correctly; no runtime SAM change was needed. The focused mutant that removes the clamp is killed. |
| 6. WP8 SDXL peak telemetry | stopped at design | No WP8 per-row VRAM/RSS sampler exists. The existing step telemetry is progress-only, and `wp8_live_process` device discovery is not peak sampling. The design boundary above records ownership, lifecycle, resource and configuration needs; sampler implementation awaits PM approval. |

### Checks

| Check | Result |
|---|---|
| Fresh module import and origin | pass; module imported from this worktree `src` |
| Delta pytest | 43 passed; two xdist workers; operator suites, refusal cases, five WP8 summary cases and SAM boundary case; `--no-cov -p no:cacheprovider` |
| Ruff check | pass on changed Python files |
| Ruff format | pass; 8 changed Python files already formatted |
| Flake8 | pass on changed Python files |
| Mypy | pass: configured win32 run, 172 source modules |
| Targeted copied-source mutants | 3/3 killed: restored budget masking, bypassed WP8 digest guard, removed SAM exact clamp |

### Configuration audit

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Non-default override or failure test | Retained-literal class |
|---|---|---|---|---|---|
| No settings changed; no service/backend added | None; reason: source/test-only corrections preserve existing profiles, route limits, budgets, endpoints and lifecycle | Existing schemas and validators unchanged | None required | Not applicable; no configurable value changed. Failure regressions exercise refusal precedence, digest validation and exact existing budget boundary. | Existing refusal code is `protocol-bound`; digest-before-decode is `safety-bound`; test payloads, scratch paths and timeout values are `test-only`. |

### Not run and limitations

- Full suite, Linux mypy/CI, GPU/live/provider/network work, performance and visual acceptance: `not_run` by task boundary.
- Independent fresh Sonnet 5.5 review: `not_run`; that model is not exposed by the available review-agent choices. PM review remains required.
- WP8 telemetry sampler: stopped before implementation pending PM approval, as required for a new sampler/design.
- No configuration audit row has a missing override test because no setting changed.

### Handoff

- **Current status:** REVIEWING; code/source acceptance evidence above is CPU-only.
- **What was already done:** six assignment items dispositioned; five fixed, with item 6 stopped at design; exact commands/environment were run under the canonical read-only interpreter with user-site and bytecode disabled and worktree-local TMP/TEMP.
- **What the next agent must do:** obtain fresh cross-family review; review item 6 design and decide whether to authorize a configured sampler; resolve findings, integrate in the R3 batch, and run PM-owned integration/full-suite/CI gates.
- **What must not be repeated:** no GPU/provider call or full-suite run occurred; do not repeat the 43-test delta or three mutants on unchanged bytes. Do not add telemetry sampler/configuration without approval. No secrets, `runs/`, Git commit or push were touched.
- **Scratch:** cleanup of `.tmp/r3-resid-20261005/` was rejected by automatic approval review (`blocked by policy`) for both a checked recursive deletion and a checked file-by-file deletion. The resolved target was inside this worktree and contained no links/junctions. **0 bytes reclaimed; 557 files / 16,791,855 bytes remain** in that task-owned scratch tree. `.tmp/tests/` was empty after the focused run. No other scratch or evidence trees were touched.


## Sonnet review (attempt 1)

Reviewer: fresh Sonnet 5.5 (cross-family for Luna), single pass, 2026-10-05. Env: canonical `.venv` read-only, `PYTHONPATH=<wt>/src`, user-site and bytecode off, import origin asserted to be this worktree `src`.

### Coverage table

| Dimension | How checked | Result |
|---|---|---|
| Item 1 duplicate import | read diff; module-level `.support_preview` import already existed; fresh import from worktree OK, operator suites pass | OK |
| Item 2 cleanup | read fixture; ran 8 test files (196 passed, 1 skipped) including every `project_tmp` user that chmods or uses ACLs (`test_secrets`, `test_wp12_service_boundary`, both support_preview operator suites); `.tmp/tests` empty afterwards | OK, see F1 |
| Item 2 shared-fixture blast radius | fixture path stays under `<root>/.tmp/tests/<digest>-<nonce>` (unique per test, safe under xdist); no path outside `.tmp` is touched | OK, see N1 |
| Item 3 WP8 summary decode | read the 5 new cases; ran them; mutant bypassing the digest guard (author) plus the real `_build_model` path | OK |
| Item 4 budget masking | read full closure: traversal order, fitting-route `return True` priority, `continue` paths unchanged; only the `budget_refused` gate removed; no numeric limit or code changed | OK |
| Item 5 SAM exact boundary | read test; ASGI path with injected `_remaining_seconds`; asserts exact `end_to_end_deadline_seconds` reaches `segment` | OK |
| Item 6 design stop | design text covers ownership, lifecycle, overhead, unavailable-vs-zero, config and tests; no code added | OK |
| Authorization and budgets | diff holds no budget amount, route-policy or authorization change; only the refusal code selected when nothing fits | OK |
| Configuration audit | `None` is justified (no schema, profile or literal in runtime paths changed) | OK |
| Docs | task file only; docs-once policy applies; no document describes the old budget-wins behaviour (grep) | OK |
| Secrets, network, GPU | none used | OK |

### Findings

None at P0-P2.

- **F1 (P3, reproduced, non-blocking): the new cleanup test does not exercise the fixture.** `tests/unit/test_correction_review_operator.py` (new `test_project_tmp_cleanup_is_deterministic_and_idempotent`) calls `_remove_project_tmp` on a `tmp_path` directory, so deleting `finally: _remove_project_tmp(path)` from `project_tmp` (`tests/conftest.py:204-206`) survives. Repro: copy the tree, replace the `finally` body with `pass`, run the new test. Result: 1 passed and 3 dirs left in `.tmp/tests` after the operator file. Expected: a test fails. Minimal fix: a test that requests `project_tmp` through a nested pytester or a direct generator drive (`gen = project_tmp.__wrapped__(...)`), advances it, closes it, and asserts the directory is gone.

### Non-blocking notes

- N1: a teardown `rmtree` failure (for example a locked or read-only file under a `project_tmp` dir on Windows) now surfaces as a teardown ERROR on a test that previously passed. It cannot mask the original test failure because pytest reports body and teardown outcomes separately. All current users pass.
- N2: item 4 reverses the earlier explicit test (`..._reports_budget_when_another_route_reached_its_budget_check`) by design of the brief. The author renamed and inverted it in both route orders. The PM should confirm that this is the intended RESID3 outcome.
- N3: the author's report says the scratch tree `.tmp/r3-resid-20261005` is still locked (16.8 MB); the reviewer left it alone as instructed.

### Tests and mutants

- Delta command: `pytest test_secrets test_wp12_service_boundary test_correction_production test_correction_review_operator test_sam3_service test_wp8_report test_support_preview_operator test_support_preview_attempt2_operator -n 2 --no-cov -p no:cacheprovider` gave 196 passed, 1 skipped (POSIX-only), 0 failed. `.tmp/tests` was empty afterwards.
- Mutant M1: remove fixture cleanup, SURVIVED (F1).
- Mutant M2: last input refusal wins instead of first, KILLED (4 failures in `test_pre_review_*`).
- Mutant M3: not run; the author's three mutants (budget masking, digest guard, SAM clamp) are sampled as reported and not replayed.

### not_run

Full suite, ruff, mypy and flake8 (author ran them; no concrete suspicion), GPU, network, CI, Linux.

### Verdict

**READY** (P3 F1 may be fixed by the PM at integration or recorded as a residual). Reviewer scratch `<wt>\.tmp\review-resid\` deleted.

## PM acceptance (2026-10-05)

The fresh Sonnet 5.5 review is READY, with no P0-P2 finding.

- **F1 (P3) fixed by the PM.** The cleanup test did not exercise the `project_tmp` fixture, so the reviewer's mutant M1 survived. The fixture now delegates to the context manager `_project_tmp_scope`. The new test `test_project_tmp_scope_removes_its_directory_on_success_and_failure` drives that scope through both a passing body and a raising body.
  - The PM mutant that removed `finally: _remove_project_tmp(path)` was killed.
  - Delta tests: operator, WP8 report, SAM service and correction production, 117 passed. ruff, ruff format and flake8 are clean on the changed tests.
- **Item 4 inversion confirmed** as the intended RESID3 outcome: the original non-budget refusal must survive.
- **Item 6 (SDXL peak sampler)** stays a design stop. It is an R3 decision for after R2.
- **Locked scratch:** `.tmp/r3-resid-20261005/pytest-final` inside this worktree is locked by the Codex sandbox ACL and needs the user's elevated takeown (decision 117).
- **Merge timing:** in the R3 batch after the R2 push (decision 146).
