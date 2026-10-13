# R3 method metrics (decisions 304, 305; R-253)

Purpose: the facts behind relative COUNT method B/A, per-stage timings, SAM count reuse and the
method comparison report. Task file: [R3_METHOD_METRICS_TASK.md](../../tasks/R3_METHOD_METRICS_TASK.md).

## Findings

| Topic | Finding | Basis |
|---|---|---|
| Stage clock | `time.monotonic` is not adjustable and only differences are meaningful. On Windows CPython 3.12 it is `GetTickCount64()` with 15.625 ms resolution; `perf_counter` is `QueryPerformanceCounter()` (100 ns). Stage durations are seconds, so 16 ms is negligible against the 40 s target; the clock is an injectable `timing_clock`, separate from the deadline clock | Python `time` docs; experiment `time.get_clock_info` (3.12.10, win32) |
| Percentile | Nearest rank: rank = ceil(p * n / 100), at least 1, on sorted walls; no interpolation, so every reported value is a measured job | Code (`method_comparison.nearest_rank`), tests |
| Timed-out jobs | A timed-out wall is a lower bound. Two populations: `normal_path` (R-249: passed jobs plus timed-out ones, so a fast failure never lowers it; no pass = `undetermined`) and `all_jobs`. Each is `met` only with every timed-out job taken as infinite, `not_met` only if no timed-out latency could meet it; the verdict is their conjunction (`met`, `not_met`, else `undetermined`); a job that never ran makes it `not_comparable` | Design (pre-mortem 3.2, review F1), tests |
| Edit flow | `r3-e2e-edit-plan/1` runs an edit prompt on a source image (bound by its SHA-256, not its path) through the in-process durable correction composition (`edit_e2e_service.py`); a pass is read by the same `generation_correction.verified_automatic_pass` and cap reader as generate-then-correct. The driver owns the store for the run | Code inspection (`correction_production.py`, `correction_jobs_api.py`), CPU tests with labelled doubles |
| Identity judge | Each finalization's identity-judge calls are one summed `identity_verify` stage (scope `final-N`) | Code, tests (`test_stage_timings.py`) |
| False pass | R-218 rates reuse `verifier_switch.switch_report`: `cannot_judge` is excluded from both denominators; the rate is measured only when every automatic pass has a user label | Code inspection, tests |
| SAM cap | The SAM adapter marks a query `review_required` when detections exceed `max_candidates` (`sam3_adapter.py:518`); the count asks for cap + 1 (protocol max 128), so a truncated count never reads as `counted` | Code inspection, tests |
| SAM provenance | `SamProvenance.model_revision` is a single pinned literal; device, dtype and tf32 vary and are part of the reuse key | Code inspection, tests |
| Pydantic strict | Pydantic 2.13 strict mode refuses a list for a `tuple` field (the spec's `runs` needs `strict=False` on that field only), and a strict float accepts an `int` | Experiment (tests), Pydantic 2.13.5 |
| Verifier independence | Verifier rows are dumped into the VLM prompt, so the SAM count M travels out of band (`count_source_references`); prompt bytes are identical with and without it | Code inspection (`visual_verifier.py`), test |

## Usage

- Method B is active only with `automatic_count_pass: count_verified`, which no committed profile
  sets (PM decision pending user review); until then a relative COUNT ends unverified under both
  methods. Rechecked in attempt 2: the gate is `candidate_coordinator.py:1493`, and the only
  committed occurrence is commented out (`configs/services/correction.example.yaml:436`).
- Edit-flow comparison: run the same edit plan under an A and a B variant profile (generation
  pipeline off, automatic review); the example plan's prompts are illustrative and its digests are
  zero until the user pre-registers the set.
- Variant profiles for a comparison are ignored `configs/evaluation/*.local.yaml` copies; the
  report takes the method from each run's `environment.json`.

Verification status: CPU unit/property tests, mutants (attempt 1: 10, attempt 2: see the task
file), Windows ruff/flake8/mypy (win32 and linux). Live SAM, VLM, GPU and H200 timing and the live
edit run: not run.
