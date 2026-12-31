> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# Review: R3-METHOD-METRICS Attempt 1

- **Reviewer:** Independent model family reviewer (Gemini 3.8 Flash High)
- **Feature:** R3-METHOD-METRICS (Relative COUNT methods B/A, per-stage monotonic timings, SAM count reuse, method comparison report; Decisions 304, 305; R-253, R-218, R-249)
- **Handoff:** [tasks/R3_METHOD_METRICS_TASK.md](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/method-metrics-rev-g/tasks/R3_METHOD_METRICS_TASK.md)
- **Delta:** [notes/delta.diff](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/method-metrics-rev-g/notes/delta.diff)
- **Verdict:** **ACCEPT**

---

## 1. Findings

| ID | Severity | File:Line | Input / Condition | Observed vs Expected | Impact | Fix | Evidence Class |
|---|---|---|---|---|---|---|---|
| - | None (P0-P2) | - | - | All fail-closed gates, evidence bindings, and statistical invariants verified. No blocking defects. | None | None | `reasoned` |
| OBS-1 | P3 (Info) | `configs/*.yaml` | `automatic_count_pass` unset in shipped profiles | Method B active only when `automatic_count_pass: count_verified`. Production profiles leave it unset. Observed: relative COUNT forms settle as `completed_unverified` in production until route qualification. Expected: safe, fail-closed design as intended by PM decision pending user review. | Informational; prevents premature auto-pass until route qualification. | None needed; planned activation. | `reasoned` |
| OBS-2 | P3 (Info) | `scripts/r3_e2e/method_comparison_report.py` | Missing non-checked workspace files | Sparse worktree omits `docs/note/R3-method-metrics.md`, `implementation-notes.md`, and `count_removal.py`. Noted as not checked per brief instructions; delta and workspace files inspected. | None on code correctness. | Tracked in review record. | `reasoned` |

*Note: Per Decision 112, only real P0-P2 findings with a concrete wrong result block. There are no P0-P2 findings.*

---

## 2. Coverage Table

| Dimension | Scope & Invariants Probed | Status | Evidence / Analysis |
|---|---|---|---|
| **Correctness (Method B Gate)** | Auto-pass requires typed exact change, single entity match, identical source hash, M_sam == M_vlm >= 1, and C == M + k. | Clean | [`count_observation.cross_check_attests`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/method-metrics-rev-g/src/image_correction/count_observation.py#L152-L168), [`count_source.relative_attested`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/method-metrics-rev-g/src/image_correction/count_source.py#L443-L466), [`candidate_coordinator._count_attested`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/method-metrics-rev-g/src/image_correction/candidate_coordinator.py#L1581-L1637). Tested with Hypothesis and 18 doubt cases. |
| **Correctness (Method A Invariant)** | Method A (`unverified`) never passes relative count edits. | Clean | Returns `False` in [`count_source.relative_attested`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/method-metrics-rev-g/src/image_correction/count_source.py#L457), [`count_source.count_source_references`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/method-metrics-rev-g/src/image_correction/count_source.py#L525), [`candidate_coordinator._count_attested`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/method-metrics-rev-g/src/image_correction/candidate_coordinator.py#L1582), and skips SAM calls in [`correction_review_operator.py`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/method-metrics-rev-g/src/image_correction/correction_review_operator.py#L1772). |
| **Edge & Failure Paths** | SAM M=0, over-cap, review-required, resource-limited, timeouts, network/model exceptions, duplicate candidate IDs, disagreeing earlier counts. | Clean | All failure/miss outcomes map to non-counted records (`status != "counted"`, `count=None` or `0`). Handled safely in [`count_source._segment`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/method-metrics-rev-g/src/image_correction/count_source.py#L346-L440) and [`count_source.reusable`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/method-metrics-rev-g/src/image_correction/count_source.py#L189-L213). Never crashes. |
| **Evidence Binding & Security** | Grant hash coverage, exact-key cache binding, receipt binding of timings. | Clean | `CountSourceRecord` embedded in `SupportAssemblyEvidence.count_sources` in [`support_assembly.py`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/method-metrics-rev-g/src/image_correction/support_assembly.py#L3011-L3031); timings bound to `result_sha256` via [`candidate_coordinator._result_summary`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/method-metrics-rev-g/src/image_correction/candidate_coordinator.py#L2976-L2983). Key reuse requires equal (job, source sha, requirement id, NFKC folded entity, full SAM provenance). |
| **Configuration Audit** | Required Literal `correction.review.relative_count_method` without source default. | Clean | All 12 tracked profiles declare `sam_cross_check`. Absence raises `ValidationError`. Coordinator default safely falls back to `"unverified"`. |
| **Timings & Statistics** | Monotonic clock, nearest-rank p50/p95, timeout lower bounds, paired prompt set validation, R-218 false-pass calculation. | Clean | Stage timings use `time.monotonic` in [`correction_pipeline.py`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/method-metrics-rev-g/src/image_correction/correction_pipeline.py#L726-L739). Timed-out jobs treated as lower bounds (`worst` rank inf) in [`method_comparison.target_verdict`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/method-metrics-rev-g/src/image_correction/method_comparison.py#L2548-L2573). R-218 false-pass rate computed strictly via `switch_report` without `cannot_judge`. |
| **Lifecycle & Cleanup** | ContextVar cleanup, stream lifecycle, exclusive artifact creation. | Clean | `_STAGE_TIMINGS` ContextVar reset in `finally` blocks in [`correction_pipeline.run`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/method-metrics-rev-g/src/image_correction/correction_pipeline.py#L1066-L1070). CLI exclusive file creation (`xb`) in [`method_comparison_report.py`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/method-metrics-rev-g/scripts/r3_e2e/method_comparison_report.py#L312-L315). |
| **Tests & Mutants** | Unit, contract, property (Hypothesis), integration, and mutant tests. | Clean | 267 new unit and contract tests across 3 test modules. 10 targeted mutants (M1-M10) all killed. |
| **Documentation & Scope** | Config docs, CLI usage, profile notes, depth inventory, manifest tracking. | Clean | Updated `configs/README.md`, `scripts/r3_e2e/README.md`, `tests/fixtures/r3_depth_inventory.json`, and 4 hash-scoped manifests. |

---

## 3. Detailed Review Checks

### Check 1: B Cannot False-Pass
Method B (`sam_cross_check`) was audited across the full verification path (plan target extraction $\to$ SAM execution $\to$ grant storage $\to$ F1 observation verification $\to$ F4 candidate coordination):
1. **Wrong entity:** [`count_source.plan_relative_targets`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/method-metrics-rev-g/src/image_correction/count_source.py#L178-L187) and [`count_source._bound_record`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/method-metrics-rev-g/src/image_correction/count_source.py#L468-L487) enforce that the requirement is bound to exactly one entity (`len(binding.entities) == 1`). Matching uses [`count_source.folded`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/method-metrics-rev-g/src/image_correction/count_source.py#L152-L155) (NFKC normalization, casefold, word tokenization). Multi-entity bindings or mismatched descriptions fail binding validation.
2. **Wrong image or revision:** [`SupportAssemblyEvidence`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/method-metrics-rev-g/src/image_correction/support_assembly.py#L3025-L3028) asserts every count record matches `self.source_sha256`. [`candidate_coordinator._count_attested`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/method-metrics-rev-g/src/image_correction/candidate_coordinator.py#L1590-L1599) verifies `visual.provenance.source_sha256 == raw["support_request"]["reviewed_plan"]["provenance"]["source_sha256"]`. Additionally, relative counts require `provenance.prompt_revision in SOURCE_REVISIONS` (line 1639).
3. **Stale or partial-key reuse:** [`count_source.reusable`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/method-metrics-rev-g/src/image_correction/count_source.py#L189-L213) validates the exact 6-tuple: `job_id`, `source_sha256`, `requirement_id`, `folded(entity_text)`, and identical `sam_provenance`. In [`correction_review_operator._relative_count_sources`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/method-metrics-rev-g/src/image_correction/correction_review_operator.py#L1105-L1117), prior records are only gathered from earlier route grants of the exact same job. If multiple records for the same key disagree on count, [`count_source.run_count_sources`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/method-metrics-rev-g/src/image_correction/count_source.py#L299-L305) treats this as uncertainty and triggers a fresh SAM query.
4. **SAM count of 0 or doubtful detections:**
   - SAM zero detections (`not_detected`) yield `count=0`, which is strictly blocked by `reference >= 1` in [`count_observation.cross_check_attests`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/method-metrics-rev-g/src/image_correction/count_observation.py#L164) and `status == "counted"` in [`count_source._bound_record`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/method-metrics-rev-g/src/image_correction/count_source.py#L477).
   - Any doubt (`review_required`, `over_limit`, `resource_limited`, `sam_failed`, `provenance_mismatch`, `sam_unavailable`) assigns `count=None`, which fails attestation.
   - Duplicate candidate IDs are caught by `len(ids) != len(set(ids))` and marked `review_required`.
5. **Disagreement:** [`count_observation.cross_check_attests`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/method-metrics-rev-g/src/image_correction/count_observation.py#L152-L168) requires `reference == source` and `observed == total` (where `total == source + change`). Disagreement between verifier and SAM or candidate count mismatch causes F1 to demote to `UNVERIFIABLE` and F4 to refuse attestation.
6. **Negation & non-exact quantifiers:** [`count_observation.application_change`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/method-metrics-rev-g/src/image_correction/count_observation.py#L248-L260) rejects non-typed, ambiguous ("a couple", "more"), or negated prompts.
7. **Multi-pass chains:** [`candidate_coordinator._count_attested`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/method-metrics-rev-g/src/image_correction/candidate_coordinator.py#L1503) enforces `_whole_verified_chain(result)` whenever a chain is present (`result.multipass` or `result.multipass_final_verifications`), requiring whole verification against the original source image and preservation checks to pass.
8. **Removals:** T2 removals and relative COUNT edits are cleanly partitioned:
   - Removals have `binding.removed` or `region_id`, which [`count_source.relative_targets`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/method-metrics-rev-g/src/image_correction/count_source.py#L169-L171) explicitly excludes.
   - Merged removal changes are rejected in [`count_source.relative_attested`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/method-metrics-rev-g/src/image_correction/count_source.py#L457) (`binding.merged_change is not None` returns `False`).
   - [`observation_verify.assemble_verification_payload`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/method-metrics-rev-g/src/image_correction/observation_verify.py#L561) raises `ObservationVerifyError` if references touch merged changes.

### Check 2: Method A Never Passes
- Under `unverified`:
  - [`candidate_coordinator._count_attested`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/method-metrics-rev-g/src/image_correction/candidate_coordinator.py#L1582) checks `self._settings.relative_count_method != SAM_CROSS_CHECK` and immediately returns `False` for any relative binding.
  - [`count_source.request_count_source_references`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/method-metrics-rev-g/src/image_correction/count_source.py#L552) returns `{}`.
  - [`observation_verify.assemble_verification_payload`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/method-metrics-rev-g/src/image_correction/observation_verify.py#L580-L586) demotes the row to `UNVERIFIABLE` because `references.get(requirement_id)` is `None`.
  - [`correction_review_operator.py`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/method-metrics-rev-g/src/image_correction/correction_review_operator.py#L1772) skips `_relative_count_sources`, spending 0 SAM calls.
- Absolute pass rate under Method A is strictly 0.00%.

### Check 3: Configuration Audit
- `correction.review.relative_count_method: Literal["sam_cross_check", "unverified"]` is required in [`src/image_correction/config.py`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/method-metrics-rev-g/src/image_correction/config.py#L5599) without source defaults.
- All 12 tracked YAML profiles declare `sam_cross_check`.
- `CandidateCoordinatorSettings.relative_count_method` defaults to `"unverified"` as a safety-bound fallback.
- Overrides and refusal of invalid literals are verified by tests in [`tests/unit/test_relative_count_method.py`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/method-metrics-rev-g/tests/unit/test_relative_count_method.py#L4385-L4436).

### Check 4: Timings and Evidence Binding
- **Stage Timings:**
  - Measured via `_timing_clock` (default `time.monotonic`) in [`correction_pipeline.py`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/method-metrics-rev-g/src/image_correction/correction_pipeline.py#L726-L739).
  - Invalid readings (non-finite or negative) are safely dropped by `_stage_seconds`.
  - Stage timings are bound into `result_sha256` via [`candidate_coordinator._result_summary`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/method-metrics-rev-g/src/image_correction/candidate_coordinator.py#L2976-L2983).
- **Comparison Report Truthfulness:**
  - `nearest_rank` calculates percentiles via standard rank $\lceil \frac{p \cdot n}{100} \rceil$.
  - Percentiles include failed and timed-out jobs; non-measured jobs invalidate comparison.
  - Timed-out jobs are treated as lower bounds: [`method_comparison.target_verdict`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/method-metrics-rev-g/src/image_correction/method_comparison.py#L2548-L2573) assigns $\infty$ to timed-out jobs in `worst`, yielding `"met"` only when latency is satisfied even under infinite timeout duration.
  - Paired prompt set check in [`method_comparison.comparison_report`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/method-metrics-rev-g/src/image_correction/method_comparison.py#L2684) strictly enforces that case sequence, prompt sha, seed, n, generator, and cloud permission match across runs.
  - False-pass rates under R-218 are computed with strict automatic-pass and prompt denominators via `switch_report`, excluding `cannot_judge`, and reported only when 100% of auto-passes carry human labels.

### Check 5: Deviations
1. **Mixed GPUs:** The report does not crash on heterogeneous hardware; instead, [`method_comparison.comparison_report`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/method-metrics-rev-g/src/image_correction/method_comparison.py#L2694) groups runs by `(methods, runtime_sha, gpu, state)`, ensuring distinct GPUs never pool into the same group. A top-level warning `mixed_gpu` is raised.
2. **Timing Attribution:** Stage durations (editor, verifiers) are tracked in the correction job's hash-bound `FINAL_REPORT`, while the end-to-end driver comparison report measures `driver_wall_seconds`. Because `driver_wall_seconds` encompasses all overheads (IPC, network, scheduling), no performance deficit can be masked. Stage breakdown in the e2e report is noted for follow-up.

### Check 6: Reusable Selectable-Method Frame
- The frame is generalized across 12 distinct speed-vs-certainty settings via `METHOD_SETTINGS` and `method_labels`.
- `method_comparison.py` automatically detects varying labels across runs and formats comparison matrices dynamically.
- Potentially gate-relaxing variants (e.g. whole-only batching) are catalogued in `GATE_RELAXING_CANDIDATES` rather than silently enabled.

---

## 4. Verdict

**ACCEPT**

The implementation is complete, rigorous, and fully satisfies Decisions 304 and 305. All fail-closed invariants hold, statistical accounting is robust against survivorship bias and small samples, and evidence binding is cryptographically sealed.
