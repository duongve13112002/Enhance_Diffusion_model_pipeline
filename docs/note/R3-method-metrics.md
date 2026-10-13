# R3 method metrics (decisions 304, 305; R-253)

Purpose: the facts behind relative COUNT method B/A, per-stage timings, SAM count reuse and the
method comparison report. Task file: [R3_METHOD_METRICS_TASK.md](../../tasks/R3_METHOD_METRICS_TASK.md).

## Findings

| Topic | Finding | Basis |
|---|---|---|
| Stage clock | `time.monotonic` is not adjustable and only differences are meaningful. On Windows CPython 3.12 it is `GetTickCount64()` with 15.625 ms resolution; `perf_counter` is `QueryPerformanceCounter()` (100 ns). Stage durations are seconds, so 16 ms is negligible against the 40 s target; the clock is an injectable `timing_clock`, separate from the deadline clock | Python `time` docs; experiment `time.get_clock_info` (3.12.10, win32) |
| Percentile | Nearest rank: rank = ceil(p * n / 100), at least 1, on sorted walls; no interpolation, so every reported value is a measured job | Code (`method_comparison.nearest_rank`), tests |
| Timed-out jobs | A timed-out wall is a lower bound. The verdict is `met` only if the percentile still meets the target with every timed-out job taken as infinite; a job that never ran makes the verdict `not_comparable` | Design (pre-mortem 3.2), tests |
| False pass | R-218 rates reuse `verifier_switch.switch_report`: `cannot_judge` is excluded from both denominators; the rate is measured only when every automatic pass has a user label | Code inspection, tests |
| SAM cap | The SAM adapter marks a query `review_required` when detections exceed `max_candidates` (`sam3_adapter.py:518`); the count asks for cap + 1 (protocol max 128), so a truncated count never reads as `counted` | Code inspection, tests |
| SAM provenance | `SamProvenance.model_revision` is a single pinned literal; device, dtype and tf32 vary and are part of the reuse key | Code inspection, tests |
| Pydantic strict | Pydantic 2.13 strict mode refuses a list for a `tuple` field (the spec's `runs` needs `strict=False` on that field only), and a strict float accepts an `int` | Experiment (tests), Pydantic 2.13.5 |
| Verifier independence | Verifier rows are dumped into the VLM prompt, so the SAM count M travels out of band (`count_source_references`); prompt bytes are identical with and without it | Code inspection (`visual_verifier.py`), test |

## Usage

- Method B is active only with `automatic_count_pass: count_verified`, which no committed profile
  sets (PM decision pending user review); until then a relative COUNT ends unverified under both
  methods.
- Variant profiles for a comparison are ignored `configs/evaluation/*.local.yaml` copies; the
  report takes the method from each run's `environment.json`.

Verification status: CPU unit/property tests, 10 killed mutants, Windows ruff/flake8/mypy
(win32 and linux). Live SAM, VLM, GPU and H200 timing: not run.
