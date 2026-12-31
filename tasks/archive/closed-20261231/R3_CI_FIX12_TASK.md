> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R3-CI-FIX12: CI run 38912780734 failures

Requirements: R-261 (CI green before the GPU round; decisions 159, 259, 261). Trivial: no.
Worktree `.tmp/worktrees/r3-ci-fix12`, branch `r3-ci-fix12-20261016`, base `56f22ea6`.

## Step 0 (decision 336; no edit made yet)

Findings so far are read-only: code reading plus one local reproduction.

### Diagnosis

| # | Test | Root cause | Product or test | Bug class |
|---|------|-----------|-----------------|-----------|
| 1 | `test_auto_reference_stage.py::test_off_mode_outcome_and_bundle_bytes_omit_the_field` (line 577) | Reproduced locally (`Extra items in the left set: 'region_replan'`). B4b added `CorrectionReviewBundle.region_replan` with `exclude_if=value is None` (`correction_gate.py:177`), so the field is omitted from the dump when no re-plan ran. The test's allowlist of "model fields absent from the dump" still names only `auto_references` and `qwen_live_receipt`. | **Test is stale; product is right.** The product omits the field in off mode by design (comment at `correction_gate.py:174-176`: "omitted, so the bytes are unchanged"). The byte-equality line before it passes. | Allowlist of optional fields not updated when a new optional field is added. |
| 2 | `test_retrieval_eval_window_scoring.py::test_cosines_are_clamped_like_the_production_cosine` (line 48) | Not reproduced locally (passes, numpy 2.5.3 pinned in `requirements.txt`, same as CI). The precondition `float((unit @ unit.T)[0, 0]) > 1.0` depends on the float summation order of `np.linalg.norm` and an 8-element matmul. That order depends on the CPU kernel (SIMD or BLAS dispatch), which differs between the dev machine and the CI runners. `OVER_ONE` was found by search on one machine. On CI the product is exactly 1.0, so the clamp has nothing to clamp. | **Test is wrong; product is right.** `clamped_cosines` already clips to [-1, 1] and matches production's `max(-1.0, min(1.0, cosine))` (`reference_retrieval.py:958`). The product has no defect, and `>=` would not help because the precondition is about unclamped input. | Test precondition that relies on hardware-dependent float rounding. |

### Unknowns and failure modes

1. Failure 2 cannot be reproduced on this machine, so the claim "CPU-kernel dependent" is code reasoning, not an experiment. Check I can run: confirm that the `OVER_ONE` product depends on summation order by recomputing it with different explicit orders (`math.fsum`, pairwise, reversed). Label the cause `source-verified` plus `experiment` for the order sensitivity, not for the CI CPU.
2. The Hypothesis profile does not apply: neither test uses Hypothesis. I will say so in the report instead of running a profile.
3. Failure 1 may hide a second leak: `PreEditorOutcome.region_replan` is also optional with `exclude_if`. The test's second half (`no_op` outcome) only checks `auto_references` and `auto_reference_payload`. Sweep both models for every optional field that has `exclude_if` and check that the off-mode dump omits it.
4. Ubuntu shard 2 pip hash mismatch and Windows shard 2 timeout are out of scope (PM: transient; no hash or workflow edits). I will not look for a code cause unless the failing-test sweep turns one up.

### Questions (ranked, each with a proposed answer)

1. For failure 2, may I replace the search-found `OVER_ONE` vector with arrays whose product is exact on every kernel? Proposed: `windows=[[1 + 2**-52]]`, `records=[[1.0]]`, plus the negated case and one in-range pair that must stay unchanged. The product is a single multiplication, so it needs no BLAS summation. The test then guards the clamp itself and no longer depends on the hardware. Default if no answer: do this.
2. Should the off-mode test also assert the dump omits every field that has `exclude_if` (derived from `model_fields`)? Proposed: yes, for both models, so the next optional field cannot go stale unnoticed. Default if no answer: do this.

### Plan

1. Failure 1: change the allowlist at `test_auto_reference_stage.py:577` so it derives from the fields the product declares omit-when-None, instead of a hand-kept set. Also add the `region_replan` bytes check (`model_dump_json() == model_dump_json(exclude={...})`). Extend the no-op half to `PreEditorOutcome.region_replan`.
2. Failure 2: rewrite the test inputs as in question 1, keep the `unit_rows` + `clamped_cosines` path under a second small case with an in-range value so the clamp does not alter ordinary cosines.
3. Sweep siblings: tests that assert an exact float from numpy matmul/norm (`test_dino_artifacts_backend.py` and any other hit of `np.linalg.norm` or `.T)` in `tests/unit`), and tests that list "omitted" optional fields by hand (grep `exclude_if` and `qwen_live_receipt` in tests).
4. Checks, once each: `test_slot` on the two changed test files plus the sibling files; ruff check, ruff format --check, flake8, mypy (win32 and linux, project config).
5. Mutants (3 to 5, on a scratch copy): (a) drop `exclude_if` on `CorrectionReviewBundle.region_replan`, expect the off-mode test to fail; (b) drop `exclude_if` on `PreEditorOutcome.region_replan`; (c) remove the clip in `clamped_cosines`, expect the clamp test to fail; (d) clip only the upper bound, expect the negated case to fail; (e) clip to a wrong bound such as `[-1, 1 + 2**-52]`.
6. Finish line: both tests pass locally; each mutant is killed by the new assertions; the sweep finds no other stale allowlist or hardware-dependent exact float; this file holds root causes, fixes, checks, audit and labels.

### Configuration impact

None. The changes are test-only. No model, provider, path, device, resource, concurrency, inference, timeout or lifecycle setting is added or changed, and no runtime source file is edited unless the sweep finds a product leak (then this section is reopened before the edit).

### Research required before code

None required from external sources: pure test fix of project-owned code. The numpy version is the pinned `numpy==2.5.3` and is confirmed installed in the project `.venv`.

## Steps

PM approved Step 0 with both defaults (exact arrays with a strict pre-clamp assertion; omitted-field check derived from `model_fields`).

1. Sweep. Dump-versus-field lists: the only stale ones were `test_auto_reference_stage.py:577` and `:584`. The other `set(...) == set(X.model_fields)` hits compare config examples, constructor inputs or wire keys, not dumps. `GenerationJobReceipt` has no `exclude_if`. Float order: `np.linalg.norm` in `test_dino_artifacts_backend.py:371` uses `np.isclose`, and the `sam_mask_rle` sums are integer. So the failing `OVER_ONE` test was the only one that relied on rounding.
2. Fixes: `_declared_omittable()` helper plus set-equality checks for `CorrectionReviewBundle` and `PreEditorOutcome` (and byte equality against the dump that excludes those fields); the clamp test now uses exact arrays and asserts the raw product is above 1.0 and below -1.0 before the clamp; `OVER_ONE` removed; added `test_an_in_range_cosine_passes_the_clamp_unchanged`.

## Completion report

- **Work completed:** both failing tests fixed. Test-only; no product source changed.
- **Result and evidence:**
  - Failure 1 was reproduced before the fix (`Extra items in the left set: 'region_replan'`); passes after.
  - Failure 2 was **not** reproducible locally. The root cause is code reading (`source-verified`): the precondition depended on kernel-specific summation order. I did not run an order-sensitivity experiment, and I did not test on a CI CPU. The new test does not depend on summation order, but whether CI is green is for the next run to show.
  - No Hypothesis profile applies (neither test uses it).
- **Important changes and reasons:**
  - `tests/unit/test_auto_reference_stage.py`: off-mode allowlist is derived from the model's own `exclude` / `exclude_if` declarations, with set equality (the old `<=` allowed any number of fields to be missing from the dump, and `qwen_live_receipt` was never omitted). Added `no_op.region_replan is None`.
  - `tests/unit/test_retrieval_eval_window_scoring.py`: clamp test inputs `[[1 + 2**-52]]` against `[[1.0]]`, so the product is one exact multiplication; plus an in-range pass-through test (each product has one nonzero term).
- **Problems, risks and remaining work:**
  - The Ubuntu shard 2 hash mismatch and the Windows shard 2 timeout were not investigated (out of scope as briefed; no code cause surfaced in the sweep).
  - Unlike other model fields, the derived omitted set also includes any future `exclude=True` field, so a new always-excluded field needs no test edit; a new `exclude_if` field that is non-empty in off mode will fail the test, which is intended.

### Checks (each run once)

| Check | Result |
|-------|--------|
| Reproduction before the fix (slot, one test) | failure 1 reproduced; failure 2 passed locally |
| `test_slot` pytest on `test_auto_reference_stage.py`, `test_retrieval_eval_window_scoring.py`, `test_retrieval_eval_cli.py` | 202 passed in 96.35 s |
| `ruff check` (changed files) | `All checks passed!` |
| `ruff format --check` (changed files) | `2 files already formatted` (run after one `ruff format` that reformatted the window-scoring file) |
| `flake8` (changed files) | exit 0, no output |
| `mypy` project config (`files = src/image_correction`), `--platform win32` and `--platform linux` | both `Success: no issues found in 353 source files` |
| `mypy` directly on the two test files | not run as a gate: the project config does not include `tests/`, and a direct run reports import-untyped errors for installed `image_correction` modules unrelated to these lines |

### Mutants (scratch copy, focused tests, one slot each)

| Mutant | Result |
|--------|--------|
| M1 `CorrectionReviewBundle.region_replan` loses `exclude_if` | killed (1 failed) |
| M2 `PreEditorOutcome.region_replan` loses `exclude_if` | killed (1 failed) |
| M3 `clamped_cosines` without the clip | killed |
| M4 clip upper bound only | killed |
| M5 upper bound `1.0 + 2**-52` | killed |

Mutants 3 to 5 ran with `-x` over both test files, so the kill is shown by a failure in the run, not by test name.

### Configuration audit

Configuration impact is `None`: only tests changed, so no operational value exists to audit. No row is required. Retained literals in the changed path: `2.0**-52`, `1.0`, `3.0, 4.0` in the clamp tests are `test-only`.

### Labels

- **User requirements:** R-261 (CI green before the GPU round).
- **PM proposals:** both Step 0 defaults, approved by the PM.
- **Agent findings:** failure 1 is a stale test, not a product leak; failure 2 is a hardware-dependent test precondition (code reasoning, not reproduced).
- **Live evidence:** the local results above only. No CI rerun, GPU, network or paid call.

### Handoff

- **Current status:** two test files edited, task file written, scratch removed.
- **What was already done:** diagnosis, sweep, fixes, checks, mutants.
- **What the next agent must do:** the PM commits; the next CI run on the batch head confirms both tests pass on Ubuntu and Windows.
- **What must not be repeated:** the sweep and mutants; no workflow or lockfile edit.
