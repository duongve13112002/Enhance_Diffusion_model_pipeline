> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R3-METHOD-METRICS attempt 2 delta re-review (Claude, `opus-method-metrics-rerev`)

Reviewer: Claude Opus 5.5, effort xhigh (`opus-qa-high`), fresh reviewer. Scope: `git diff d66ee723 HEAD`
(commit `a2a7b60d`; R-249, R-253, R-218; decisions 112, 305).

**Verdict: ACCEPT.** F1 (P2) is fixed as a class, F2 and F3 are fixed, and the F4 edit-flow driver is real.
No P0-P2 finding. Three P3 findings (test gaps found by surviving mutants) and two residuals do not block.

## Findings (nonblocking)

| # | Sev | Where | Finding | Evidence |
|---|---|---|---|---|
| 1 | P3 | `tests/unit/test_auto_reference_execution.py:728-757` | No test makes more than one identity-judge call per finalization, so neither the sum (`math.fsum`) nor the "first non-completed outcome" rule is exercised. The code is correct by reading (`auto_reference_execution.py:249-261`). | Mutant M-R1 (`seconds=durations[-1]`) survived: 45 passed. The test asserts `len(judge.calls) == 1`. Minimal fix: one case with `max_identity_reference_images=1` and two references, giving two calls and an asserted sum. |
| 2 | P3 | `tests/unit/test_r3_e2e_edit_driver.py` (double `MethodEditService`, one image) | No test has a raw image plus a composite final where the delivered digest is not the first image. Dropping the digest match in `_write_edit_images` would write the raw image as `deliverable.png`. The code is correct (`run_generation_e2e.py`, `image.sha256 == outputs.delivered_sha256`). | Mutant M-R3 (condition reduced to `deliverable is None and outputs.passed`) survived: 60 passed. Fix: add an `outputs_change` that prepends a second image. |
| 3 | P3 | `scripts/r3_e2e/run_generation_e2e.py` `_EDIT_POLICY_KEYS` | No test ties the closed key set to `CorrectionPolicy.model_fields` minus the three `Literal[False]` invariants. A future policy field would be refused in a plan, yet silently take its source default in edit runs. The sets match today: 13 fields minus 3 invariants leaves 10. | reasoned: `contracts.py:80-100` |
| R1 | residual | `_run_edit_live` / lifespan `dispatcher.recover()` (`correction_jobs_api.py:462`) | Recovery resumes integrity-checked queued jobs left by an earlier crashed run, and they can share the GPU with the measured cases. This only inflates latency, so it is never a false `met`. A reused-key `edit_job_exists` row is `unmeasured`, which makes the group `not_comparable`. The README warns only about a concurrent `correction-serve`. | reasoned |
| R2 | residual | A/B proof | CPU proof only: the double's method is set by hand to match the profile labels, and the pass decision is the real `relative_attested`. The production link from profile to gate is the attempt-1 reviewed `candidate_coordinator.py:1493`. The live edit run is `not_run` until the GPU round. | code inspection |

## Coverage (one pass)

| Brief item | Result |
|---|---|
| 1. F1 as a class | Clean. `_normal_path` covers the passed jobs plus timed-out jobs: `met` holds only when timed-out jobs count as infinite, and `not_met` holds only when the passed jobs plus the timed-out walls at or below the target still miss (sound: adding a value above the target never brings the percentile down to the target). `_all_jobs` uses the lower bound and the infinite worst case. The combined verdict is a conjunction. An independent brute-force oracle (memberships × {wall, infinite, excluded}, random p ∈ {1, 50, 95, 100}, walls straddling 40 s) gave **20,000 cases, 0 mismatches** on per-population and combined verdicts. The original F1 input now gives `not_met` (normal path p95 = 45). Edge probes: all failed fast → `undetermined` (normal path has no pass); all failed slow → `not_met`; all timed out → `undetermined` or `not_met` by lower bound; a single pass at 5, 50 or exactly 40 s → `met`, `not_met`, `met`; a single timeout → `not_met`; empty or unmeasured → `not_comparable`; ties at the target → `met`. Report and markdown show both populations; `small_n` is per population. |
| 2. Edit driver | Real pipeline: `CorrectionEditService` enters the real app lifespan (`app.router.lifespan_context`, verified in installed FastAPI 0.141.1/Starlette 1.6.0) and calls the real `DurableCorrectionDispatcher.submit/cancel` (signatures checked, `correction_jobs_api.py:301,430`). It reads the pass with the moved `verified_automatic_pass`/`automatic_cap_reasons`, whose bodies are byte-identical apart from `self._store` → `store`. Doubles appear only in tests and are labelled. Evidence uses the same `environment.json`/`plan.json`/`run-summary.json`/`terminal.json`; `timing.json` carries each FINAL_REPORT digest with its top-level `stage_timings` (`candidate_coordinator.py:3028`). A `deliverable` is written only when `outputs.passed` and the image digest matches; otherwise the status is `evidence_incomplete` (→ `failed`). The example plan is refused (probe: no sources → `plan_source_path_refused`; sources present → `plan_source_digest_mismatch`). Source under `data/`/`runs/` via `ProjectPaths.resolve`, re-hashed before submit; `output_dir` via `as_posix()`; no OS-specific code. Lifecycle: start failure closes the runtime; `aclose` exits the lifespan, then calls the idempotent `runtime.close()` (`correction_runtime.py:1894`). Configuration audit rows match; `MAX_SOURCE_BYTES` = envelope `le=134_217_728` (`correction_jobs_api.py:77`) and the path bound = contract `max_length=4_096` (`contracts.py:206`), so both literals are protocol-bound. `allow_cloud` refusal is safety-bound. Profile checks: `review.mode`, `service.enabled`, `generation_pipeline` (fields verified in `config.py`). |
| 3. A/B test | Not circular for the report. Labels come from the real `method_labels` on the real profile; pass or fail comes from the real `relative_attested`/`observe_count`. The report groups and gives verdicts from the evidence files: B `met`, A `undetermined`, `flow: edit`. See R2. |
| 4. `identity_verify` | Clean. Every judge path goes through `finalize_auto_reference_result`: multipass passes and finals (`reference_pass_execution.py:375,523`) and the Gemini/OpenAI first round. Edit rounds exclude automatic references (`edit_rounds.py:155`). `attempt_stage_timings` reads only `identity_verify` from each final, and the chain's copy is excluded by `_WHOLE_STAGES`, so each call is counted once. At about 6 stages per result, `max_length=32` cannot overflow. `CorrectionPipelineResult` has no private attributes, so the rebuild is safe. Test gap: finding 1. |
| 5. Regression | None found. Generation `parse_plan` is unchanged for non-edit schemas. `_claude_counter` uses `resolved.project_paths`, the same object as `paths` (`run_generation_e2e.py:1784`). Generation prompt-set digests are unchanged (`edit` is appended only for edit cases). Generation and edit sets never compare equal (6 vs 7 fields). |

## Checks

- Import origin asserted: worktree `src` for probes, scratch `src` for mutants.
- Probes (`.tmp/rev/`, deleted): `probe_verdict.py` (edge table + 20,000-case oracle, 0 mismatches); `probe_example.py` (example plan refused twice). The symlink-escape probe was `not_run`: symlink creation is not permitted on this Windows account.
- Mutants: scratch copy of `src tests prompts configs contracts scripts tasks`, `-c <worktree>/pyproject.toml --rootdir <scratch>`, basetemp inside the copy, `-n 2 -x`, through `test_slot.py`. The unmutated baseline (5 focused files) gave `278 passed in 49.30s`.

| Mutant | Result |
|---|---|
| M-R1 `auto_reference_execution.py`: identity stage = last call only | survived (45 passed): finding 1 |
| M-R2 `method_comparison.py`: `finished` without `failed` | killed by `test_fast_failures_never_lower_the_normal_path_percentile` |
| M-R3 `run_generation_e2e.py`: deliverable without the digest match | survived (60 passed): finding 2 |

## not_run

- Full suite, Ruff and mypy reruns: rule 111 (no concrete suspicion; worktrees never run the full suite).
- The attempt-2 focused run and mutants A2-M1..M8: not repeated (handoff "must not be repeated").
- Live edit, SAM, VLM and GPU runs: no GPU and no paid calls in this review.
