> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R3-METHOD-METRICS attempt 2 delta re-review

Reviewer: Gemini 3.8 Flash (independent re-reviewer from another model family); scope `notes/delta.diff` (R3-METHOD-METRICS attempt 2 delta from attempt 1).

**Verdict: ACCEPT.**

All five check items from [notes/brief.md](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/method-metrics-rerev-g/notes/brief.md) are clean. The F1 population class defect is resolved with mathematical and fail-closed rigor; the edit-flow driver runs the real pipeline behind a clean in-process adapter with hash-bound evidence and deliverable gating; the A/B test exercises real attestation logic and is not circular; the `identity_verify` timing measures judge calls at the root with an independent clock; and backward compatibility for generation runs and existing prompt set hashes is strictly preserved with zero regressions.

---

## 1. Check item verification

### 1.1 The F1 class: Latency statistics and population correctness
- **Normal-path population (R-249)**: In [`method_comparison.py:714-740`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/method-metrics-rerev-g/src/image_correction/method_comparison.py#L714-L740), `_normal_path()` evaluates the population of `passed` jobs (including multi-round passes, which conservatively increase latency) alongside `timed_out` jobs. Timed-out jobs are treated as `math.inf` for the worst-case bound (`worst`). This ensures fast `failed` or `unverified` jobs never dilute the normal-path percentile.
- **Worst-case vs. Best-case bounding**:
  - `worst = nearest_rank([*passed, *(math.inf for _ in timed_out)], percentile)`: `verdict = "met"` is emitted if and only if `worst <= target`. If `worst <= target`, even if every timed-out job belonged to the normal path and ran indefinitely, the percentile meets the target.
  - `best = nearest_rank([*passed, *(wall for wall in timed_out if wall <= target)], percentile)`: `verdict = "not_met"` is emitted if and only if `best > target`. If `best > target`, then even if every timed-out job whose elapsed time was <= target passed at that exact duration, the percentile still exceeds the target.
  - When `best <= target < worst`, the verdict is `"undetermined"`.
- **All-jobs population**: In [`method_comparison.py:743-759`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/method-metrics-rerev-g/src/image_correction/method_comparison.py#L743-L759), `_all_jobs()` measures all finished jobs (`passed`, `unverified`, `failed`) and `timed_out` jobs at their lower-bound wall times (`lower`) vs. worst-case `math.inf` (`worst`). `met` requires `worst <= target`, `not_met` requires `lower > target`, and otherwise `"undetermined"`.
- **Combined target verdict**: In [`method_comparison.py:761-786`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/method-metrics-rerev-g/src/image_correction/method_comparison.py#L761-L786), `target_verdict()` evaluates both populations:
  - `"met"`: emitted only if `verdicts == {"met"}` (both normal path and all jobs meet target).
  - `"not_met"`: emitted if `"not_met" in verdicts` (either population conclusively misses target).
  - `"undetermined"`: emitted otherwise (e.g. timed-out job straddles boundary or no passed jobs exist).
  - `"not_comparable"`: emitted if any job was `"unmeasured"` (skipped or refused) or if `jobs` is empty.
- **Edge cases**:
  - *No passes*: If `not passed`, `_normal_path()` returns `PopulationCheck("undetermined", 0, len(timed_out), None, None)`. If all jobs failed fast, combined verdict is `"undetermined"`. If jobs failed slowly (> target), all-jobs yields `"not_met"`, so combined verdict is `"not_met"`.
  - *All timeouts*: `_normal_path()` returns `"undetermined"`. `_all_jobs()` checks whether timed-out lower bounds exceed target (`not_met`) or straddle (`undetermined`).
  - *Single job*: Correctly handles 1 passed job (returns exact wall time, evaluates against target) and raises `ValueError` if a measured job lacks `wall_seconds`.

### 1.2 The new edit-flow e2e driver
- **Runs the real pipeline**: In [`run_generation_e2e.py:902-939`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/method-metrics-rerev-g/scripts/r3_e2e/run_generation_e2e.py#L902-L939), `_run_edit_live()` instantiates [`CorrectionEditService.from_resolved(resolved)`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/method-metrics-rerev-g/src/image_correction/edit_e2e_service.py#L194-L208), which loads the real production correction composition (`correction_production_from_settings(resolved)`). It manages the real application lifespan (`app.router.lifespan_context(app)`), submits jobs to the host's durable `correction_dispatcher`, and polls the real job store.
- **Doubles appear only in tests**: [`edit_e2e_service.py`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/method-metrics-rerev-g/src/image_correction/edit_e2e_service.py) and [`run_generation_e2e.py`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/method-metrics-rerev-g/scripts/r3_e2e/run_generation_e2e.py) contain no stubs, mock implementations, or fake returns. Test doubles (`MethodEditService`, `FakeStore`, `FakeDispatcher`, `FakeRuntime`, `Lifespan`) are confined exclusively to `tests/unit/test_edit_e2e_service.py` and `tests/unit/test_r3_e2e_edit_driver.py`.
- **Evidence is hash-bound**:
  - Source image bytes are hashed and compared to `case.source_sha256` both when the plan is loaded and immediately before submission.
  - Candidate images read from the artifact store are re-hashed before writing to disk (`candidate_digest_mismatch` on deviation).
  - Delivered candidate image must match `outputs.delivered_sha256` from the store's automatic disposition.
  - `timing.json` binds the SHA-256 of the store's `FINAL_REPORT` artifact along with stage timings.
  - `job.json`, `terminal.json`, `calls.json`, and `plan.json` record digests (`request_sha256`, `plan_sha256`, `config_sha256`, `runtime_config_sha256`).
- **Deliverable written only for a pass**:
  - In [`run_generation_e2e.py:1106-1109`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/method-metrics-rerev-g/scripts/r3_e2e/run_generation_e2e.py#L1106-L1109), `deliverable.<ext>` is written only if `outputs.passed` AND `image.sha256 == outputs.delivered_sha256`.
  - In [`run_generation_e2e.py:1191-1194`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/method-metrics-rerev-g/scripts/r3_e2e/run_generation_e2e.py#L1191-L1194), if `status == "completed"` but either `not outputs.passed` or `deliverable_file is None`, `status` is overridden to `"evidence_incomplete"`.
- **Zero-digest example refused**: In `configs/evaluation/r3-e2e-edit-plan.example.json`, source digests are `"0000000000000000000000000000000000000000000000000000000000000000"`. [`read_plan()`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/method-metrics-rerev-g/scripts/r3_e2e/run_generation_e2e.py#L466-L475) reads the source image and recomputes the SHA-256 digest before running any model; if it fails to match, it immediately raises `E2EError("plan_source_digest_mismatch")`.
- **Paths stay in project root**: Source images must reside under approved directories `{"data", "runs"}` via `ProjectPaths.resolve(require_exists=True)`. Run output folders are created under `runs/` (`approved_directories={"runs"}`).
- **Platform-neutral**: Uses POSIX path representations for relative paths and IDs (`as_posix()`), `pathlib.Path` for filesystem operations, and standard non-OS-specific monotonic clocks and error types.

### 1.3 The A/B test is not circular
- In `tests/unit/test_r3_e2e_edit_driver.py` (`test_methods_a_and_b_on_one_edit_prompt_set_are_recorded_and_compared`), `MethodEditService` does not hardcode test outcomes or tautological returns.
- Instead, it instantiates real domain objects via [`observe_count`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/method-metrics-rerev-g/src/image_correction/count_observation.py) and [`CountBinding`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/method-metrics-rerev-g/src/image_correction/count_removal.py), and delegates directly to the production implementation of `relative_attested(self.method, ...)`.
- Method A (`unverified`) returns `False` under all conditions, resulting in `completed_unverified`.
- Method B (`sam_cross_check`) returns `True` only when candidate count matches expected (`3 + 2 == 5`), but returns `False` for `edit-b` (`observed == 4 != 5`).
- The test then executes both runs through the driver, writes on-disk evidence, calls `build_report()`, verifies that `varying_labels` detects the differing methods, checks prompt set equality (`prompt_set.flow == "edit"`), and confirms that Method B achieves `target.verdict == "met"` while Method A receives `"undetermined"`. The verification chain is non-circular and exercises the complete integration path.

### 1.4 The `identity_verify` timing
- **Root-level timing**: In [`auto_reference_execution.py:201-265`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/method-metrics-rerev-g/src/image_correction/auto_reference_execution.py#L201-L265), `finalize_auto_reference_result()` wraps judge calls with a dedicated `timing_clock: Callable[[], float] = time.monotonic` (kept strictly separate from the deadline clock `monotonic`).
- Durations are measured per call using `_stage_seconds(started, timing_clock())`, and outcomes (`completed`, `timed_out`, `failed`) are tracked in `finally:`.
- Summed durations are computed using `math.fsum(durations)` and appended to `result.stage_timings` as `StageTiming(stage="identity_verify", seconds=..., outcome=stage_outcome)`. If any reading is non-finite or no judge calls occurred, no partial or unmeasured timing is recorded.
- **Multipass final verification scoping**: In [`correction_pipeline.py:775-806`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/method-metrics-rerev-g/src/image_correction/correction_pipeline.py#L775-L806), `attempt_stage_timings()` reads `final-N` identity stages directly from `multipass_final_verifications` without double-counting whole-check stages.

### 1.5 No regressions
- **Generation plan flow**: `parse_plan()` branches on schema; generation plans (`r3-e2e-generation-plan/1`) retain identical validation and closed-key checks.
- **Prompt set canonical digests**: `_prompt_set_sha256()` appends `item.edit` only when `item.edit is not None`. For generation cases, the serialized tuple is unchanged, producing byte-identical hashes to attempt 1.
- **Refactoring of pass verification**: `verified_automatic_pass()` and `automatic_cap_reasons()` in [`generation_correction.py`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/method-metrics-rerev-g/src/image_correction/generation_correction.py#L1657-L1786) preserve identical logic and constants (`AUTOMATIC_DISPOSITION_SCHEMA`, `MAX_STORED_JSON_DEPTH`).
- **Status vocabulary allowlist**: `STATUS_CLASSES` strictly preserves all existing generation states while adding only the three valid durable review pauses (`awaiting_plan_review`, `awaiting_route_authorization`, `awaiting_candidate_review` -> `unverified`).

---

## 2. Coverage table (one pass)

| Dimension | Scope | Result | Details |
|---|---|---|---|
| F1 Population Statistics | `method_comparison.py` | Clean | `_normal_path` isolates passed jobs; timeouts treated as infinite; `_all_jobs` bounds lower vs upper; combined verdict logic handles all edge cases cleanly. |
| Edit Driver Implementation | `run_generation_e2e.py` | Clean | Implements `EDIT_PLAN_SCHEMA`, strict policy validation, pre-flight source digest checks, generic `_await_job`, and deliverable verification. |
| In-process Service Adapter | `edit_e2e_service.py` | Clean | Manages app lifespan, durable dispatcher submit, store polling, etag conflict retries, bounded JSON loading, and automatic pass verification. |
| Evidence Binding & Gating | `run_generation_e2e.py`, `edit_e2e_service.py` | Clean | Exclusive file writes (`xb`), re-hashed candidate images, deliverable written only for verified passes, incomplete evidence fails closed. |
| A/B Comparison Verification | `test_r3_e2e_edit_driver.py` | Clean | Uses real `relative_attested` logic; runs both flows; validates driver evidence and comparison report verdicts without circularity. |
| Stage Timing Tracking | `auto_reference_execution.py`, `correction_pipeline.py` | Clean | `identity_verify` timed with separate `timing_clock`; `attempt_stage_timings` scopes `final-N` identity stages; non-finite times rejected. |
| Path & Security Discipline | All changed files | Clean | All paths contained in project root (`approved_directories={"data", "runs"}`); no external caches or global temp paths; no unvetted literals. |
| Configuration & Literals | All changed files | Clean | All new operational settings configurable via plan/config; retained literals classified (protocol/safety-bound); zero-digest example safely rejected. |

---

## 3. Findings

No blocking P0, P1, or P2 findings were observed. No non-blocking P3 findings were identified in the attempt 2 delta.

---

## 4. Files not checked (outside workspace)

Per instructions ("using only files inside this workspace; if a file is missing, note it as not checked and continue. Work mainly from notes/delta.diff"):
- Direct on-disk file views were performed for all available workspace files:
  - `notes/brief.md`
  - `notes/delta.diff`
  - `tasks/R3_METHOD_METRICS_REVIEW_CLAUDE.md`
  - `tasks/R3_METHOD_METRICS_TASK.md`
  - `src/image_correction/method_comparison.py`
  - `src/image_correction/auto_reference_execution.py`
  - `src/image_correction/correction_pipeline.py`
  - `src/image_correction/edit_e2e_service.py`
  - `src/image_correction/generation_correction.py`
  - `scripts/r3_e2e/run_generation_e2e.py`
- The following files were absent from this workspace filesystem and were verified directly from `notes/delta.diff`:
  - `tests/unit/test_method_comparison.py` (not checked on disk; verified via diff)
  - `tests/unit/test_auto_reference_execution.py` (not checked on disk; verified via diff)
  - `tests/unit/test_stage_timings.py` (not checked on disk; verified via diff)
  - `tests/unit/test_edit_e2e_service.py` (not checked on disk; verified via diff)
  - `tests/unit/test_r3_e2e_edit_driver.py` (not checked on disk; verified via diff)
  - `tests/fixtures/r3_depth_inventory.json` (not checked on disk; verified via diff)
  - `configs/evaluation/r3-e2e-edit-plan.example.json` (not checked on disk; verified via diff)
  - `scripts/r3_e2e/README.md` (not checked on disk; verified via diff)
  - `src/image_correction/count_source.py` (not checked on disk; verified via diff / callers)

---

## 5. Conclusion

**Verdict: ACCEPT.** The delta in attempt 2 satisfies all acceptance criteria and resolves all findings from the previous round without introducing defects or regressions.
