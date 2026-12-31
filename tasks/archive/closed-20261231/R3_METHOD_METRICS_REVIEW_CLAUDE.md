> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R3-METHOD-METRICS attempt 1 review (Claude, `opus-method-metrics-rev`)

Reviewer: Claude Opus 5.5, effort xhigh (`opus-qa-high`), fresh reviewer; scope `git diff 8b52790d HEAD`
(R-253, R-249, R-218; decisions 304, 305).

**Verdict: RETURN.** There is one blocking P2, reproduced. Method B, method A, the configuration,
the timings and the evidence binding are clean.

## Findings

| # | Sev | Where | Finding | Evidence |
|---|---|---|---|---|
| 1 | P2 | `src/image_correction/method_comparison.py:614-638` (`target_verdict`), called at `:697`; README `scripts/r3_e2e/README.md:187-189` | The target verdict is computed over every job that ran, including fast `failed` and `unverified` jobs. R-249 instead binds p95 on the normal path, "where the first edit or generation passes". Fast failures therefore dilute the percentile, and the report says `met` when the normal-path p95 misses the target. The user relies on this report on vast.ai or the server to know "có kịp target ko với từng method". | reproduced: probe `target_verdict(jobs, target_seconds=40.0, percentile=95)` with 2 `failed` at 3 s, 17 `passed` at 30 s and 1 `passed` at 45 s. Observed: `('met', 30.0, 30.0)`. Expected: `not_met`, because the p95 over passed jobs is `45.0`. |
| 2 | P3 | `scripts/r3_e2e/README.md:189` | The verdict list omits `undetermined`, which the code emits when a timed-out job straddles the target. | reasoned: `method_comparison.py:636-637` |
| 3 | P3 | `reference_pass_execution.py` per-pass identity finalizations | The identity-judge VLM calls after the whole check are untimed, so the sum of `stage_timings` can be below the job time. The driver's whole-job wall time still bounds it. | reasoned |
| 4 | residual | `scripts/r3_e2e/` | The only driver is the generation one (`r3-e2e-generation-plan/1`), and no editing-flow e2e driver exists. Relative COUNT forms ("add two more") are edit forms, so A and B differ only if a correction plan writes one. R-249 also binds the editing flow. There is no wrong result here; this is a measurement-scope gap for a later task. | reasoned |

**Fix for finding 1.** Compute the verdict on the R-249 population as well: the percentile over
`passed` jobs. Passed jobs that needed extra rounds are slower, so this percentile is conservative
for the normal path. Report `met` only when both this percentile and the current all-jobs worst
case meet the target; otherwise report `not_met` or `undetermined`. Show both percentiles in
`report.json` and `report.md`, and fix README lines 187-189 to match (finding 2 goes with this
change). Add a regression test with the input above.

## Coverage (one pass)

| Brief item | Result |
|---|---|
| 1. Method B cannot false-pass | Clean; no defect found. `_bound_record` binds the job, the source sha (from the reviewed plan, which must equal the visual provenance), the requirement id, one entity (NFKC casefold), `source`, no removal or region, `counted` and SAM provenance. F1 (`cross_check_attests`) requires reference >= 1, reference == the VLM SOURCE count and candidate == `expected_total`. The change comes from the text grammar. F4 repeats the check from the stored grant plus `stored_count_source` (automatic reviewer, same source). The merged-change, removal and region bindings are excluded. A SAM result of 0, over the limit, late, a duplicate id or a provenance mismatch never counts. Reuse uses the full key, is limited to the same job and to answered counts only. A multi-pass chain must close through the whole check against the plan source. Negation and NEGATIVE kinds never bind. |
| 2. Method A never passes | Clean: `relative_attested` returns False unless the method is SAM_CROSS_CHECK, and the routes pass no references for A, so F1 demotes the form to UNVERIFIABLE. |
| 3. Config | Clean. `relative_count_method` is a required `Literal`. A non-default override test exists. The key is in all 12 tracked YAML profiles plus the README row, and the golden repins only add that key. The note that B is inactive without `count_verified` is truthful: `configs/README.md:74`, `correction.example.yaml:436-443` ("No route is qualified yet") and `docs/note/R3-method-metrics.md:21`. |
| 4. Timings and report | Monotonic `StageTiming` records go into hashed evidence and are omitted when empty, so existing digests are unchanged. The whole check is counted once and nested results are excluded. Timed-out jobs are a lower bound, and the worst case treats them as infinite. R-218 uses `switch_report` and is measured only when every pass has a label. No number is fabricated. Paths use `as_posix()`/`Path` with create-only output under `runs/`. **Exception: finding 1.** |
| 5. Deviations | Mixed GPUs split into groups with a warning: acceptable, since this is reporting rather than scheduling (section 8 governs execution) and each group lists its GPU inventory. Load time and queue wait not separated: acceptable residual, because whole-job wall time includes both and is therefore conservative. Whole-job time against a per-image target with `n > 1`: conservative, acceptable. |
| 6. Selectable-method frame | Real as a measurement and label frame: `METHOD_SETTINGS` covers 12 existing keys, groups and the `varying_labels`. The only newly selectable method is the relative count method; whole-only batching is listed in `GATE_RELAXING_CANDIDATES` and not implemented. Truthful. |
| 7. Audit, literals, docs | The audit rows match the code. The retained literals (cap +1 within the protocol max of 128, timeout min with 600, `max_length=32`, the percentile set {50, 95}) are classified and plausible. Docs: findings 1 and 2. |

## Checks

- Import origin: worktree `src` (asserted). The mutants used a scratch copy and asserted its origin there.
- Hypothesis `--hypothesis-profile=explore`: `tests/unit/test_relative_count_method.py` and `tests/unit/test_method_comparison.py`, `-k property` → `4 passed in 14.31s`.
- Mutants (scratch copy; focused files `test_relative_count_method.py`, `test_count_relative.py`, `test_count_attestation.py`; `-n 2 -x`). The scratch baseline passed (`415 passed in 29.42s`), so each failure belongs to its mutant. All three were killed:

| Mutant | Result |
|---|---|
| a. `count_source.py:486`: drop the entity fold match in `_bound_record` | killed (1 failed) |
| b. `count_source.py:212`: drop the SAM provenance part of the reuse key | killed (1 failed) |
| c. `observation_verify.py:620`: reference = `observation.source` (self-attestation) | killed (1 failed) |

## not_run

- Full suite: Ubuntu CI is canonical, and worktrees never run it.
- Ruff and mypy reruns: no concrete suspicion (rule 111).
- GPU, live SAM and VLM, and a real e2e run: no GPU and no paid calls in this review.
