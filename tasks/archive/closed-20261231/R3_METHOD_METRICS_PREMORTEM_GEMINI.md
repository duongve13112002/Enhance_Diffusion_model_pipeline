> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# Pre-Mortem Attack Catalogue: R3-METHOD-METRICS (Decisions 304, 305; R-253)

- **Document:** Pre-mortem attack catalogue and fail-closed invariants
- **Standard:** Decision 130 (Bug-class discipline; catalogue attack classes BEFORE code)
- **Scope:** R3-METHOD-METRICS (decisions 304, 305; R-253, R-218, R-248, R-249, R-252)
- **Role:** Independent model family pre-mortem analyst

---

## 1. Scope & Architecture Context

R3-METHOD-METRICS introduces selectable speed-versus-certainty evaluation frames for relative count edits (*"add two more cups"*), stage-level timing instrumentation, and e2e comparison reporting against the H200 latency target ($p95 \le 40\,\text{s}$, R-249).

The two planned methods for relative count verification:
1. **Method B (Default, Decision 304):** Dual-source cross-check. Independent SAM count of source entity ($M_{\text{sam}}$) cross-checks verifier's observed source count ($M_{\text{vlm}}$). Passes automatically *only* if $M_{\text{sam}} == M_{\text{vlm}}$ and candidate count equals $M + k$. Stored SAM counts for the identical entity on the identical source image may be reused.
2. **Method A (Benchmark Baseline):** Speed-optimized, single-pass. No extra SAM source count call; relative count forms remain strictly unverified (`completed_unverified`).

Frame generalization (Decision 305): Extends the selectable method + measured report frame to other speed-vs-certainty trade-offs (e.g., per-pass + whole verification vs whole-only in edit batching, and edit round limits). Non-default methods exist strictly for comparative measurement.

---

## 2. Attack Class Catalogue & Tracked Tests

### Class 1: Evidence and Binding Vulnerabilities

#### 1.1 Unbound or Mutable Stage Timings in Evidence Ledger
- **Failure Scenario:** Stage durations (`sam_seconds`, `vlm_verify_seconds`, `editor_seconds`, `batch_pass_seconds`) are stored as unhashed telemetry rather than sealed inside the cryptographic execution receipt. An in-flight modification, worker retry, or logging fault could report falsified timings (e.g. claiming 28 s instead of 65 s) without invalidating the job hash.
- **Root Cause:** Treating performance metrics as unsealed metadata rather than immutable receipt payloads.
- **Tracked Test (`test_stage_timings_cryptographically_bound`):**
  Construct a job receipt; mutate any float in `stage_measurements` by $+0.001\,\text{s}$; assert receipt verification (`verify_job_receipt`) raises `EvidenceDigestMismatchError` and invalidates the row.

#### 1.2 Method Label Drift and Execution Ambiguity
- **Failure Scenario:** A job configured as Method A executes with Method A semantics, but due to a reporting join or parameter fallback, the result row is labeled as Method B in `report.json`.
- **Root Cause:** Method identification passed as an independent parameter rather than derived deterministically from the sealed execution plan and call ledger.
- **Tracked Test (`test_method_label_bound_to_execution_ledger`):**
  Run evaluation under Method A; assert `RowRecord.method_id == "method_a"`; mutating `row.method_id` to `"method_b"` prior to report generation causes `render_e2e_comparison_report` to fail with `MethodProvenanceConflictError`.

#### 1.3 Cached SAM Count Collision Across Images, Revisions, or Entities
- **Failure Scenario:** A stored SAM count is retrieved using an insufficiently specific cache key (e.g., only `entity_text="cup"`). Image 1 has 2 cups; Image 2 has 5 cups. Job 2 reuses Job 1's cached count $M=2$, leading to an incorrect baseline and false candidate acceptance.
- **Root Cause:** Cache key truncation omitting content digests, entity normalization, or model checkpoint identities.
- **Tracked Test (`test_sam_cache_key_full_cryptographic_binding`):**
  Hypothesis property test generating pairs of $(I_1, I_2)$, entities $(E_1, E_2)$, and SAM models $(S_1, S_2)$. Assert that cache hit occurs if and only if:
  $$\text{Key} == \text{sha256}(I_{\text{sha256}} \mathbin{\Vert} \text{NFKC\_casefold}(E) \mathbin{\Vert} S_{\text{revision}} \mathbin{\Vert} P_{\text{revision}})$$
  Any divergence in image pixels, entity wording, or model weights must yield a verified cache miss.

#### 1.4 Stale or Unpinned SAM Model/Weights in Reused Count
- **Failure Scenario:** A SAM source count produced by an older, unpinned SAM model revision (or with different dilation/confidence thresholds) is reused by a newer pipeline run, introducing systemic count drift.
- **Root Cause:** Storing counts without model execution metadata (weights hash, revision, prompt version).
- **Tracked Test (`test_sam_cache_rejects_mismatched_model_parameters`):**
  Seed a cache entry with `sam_revision="sam3-v1"`; execute runtime configured for `"sam3-v2"`; assert cache lookup is invalidated and a fresh invocation is triggered.

#### 1.5 Heterogeneous Profile Aggregation in Comparison Reports
- **Failure Scenario:** An e2e report aggregates Method A runs executed on an 8 GB dev GPU (slow, thermal throttling) with Method B runs executed on an H200, claiming Method B is faster when the difference was hardware heterogeneity.
- **Root Cause:** Aggregating metrics across disparate profile IDs or hardware manifests without partition checks.
- **Tracked Test (`test_report_rejects_mixed_hardware_aggregation`):**
  Attempt to build an e2e comparison matrix combining rows with `device="cuda:0 (RTX 4060)"` and `device="cuda:0 (H200)"`; assert report generator raises `HeterogeneousProfileAggregationError`.

---

### Class 2: False Passes and Verification Bypass

#### 2.1 Method B Passing on Cross-Check Disagreement
- **Failure Scenario:** Verifier observes source count $M_{\text{vlm}} = 3$; independent SAM count observes $M_{\text{sam}} = 2$ (due to partial occlusion). Candidate image has 4 cups. If coordinator implements soft agreement, majority voting, or falls back to $M_{\text{vlm}}$, the job passes automatically despite ground-truth uncertainty.
- **Root Cause:** Relaxed equality check or permissive fallback logic under verifier disagreement.
- **Tracked Test (`test_method_b_refuses_on_any_source_disagreement`):**
  Parameterized test over all $(M_{\text{sam}}, M_{\text{vlm}})$ where $M_{\text{sam}} \neq M_{\text{vlm}}$; assert outcome is strictly `COMPLETED_UNVERIFIED` with reason code `count_source_crosscheck_disagreement`. Never `COMPLETED`.

#### 2.2 Method B Passing on Untyped, Ambiguous, or Vague Counts
- **Failure Scenario:** Request contains a vague quantifier (*"add a couple of cups"* or *"add some more cups"*). Application extracts an assumed $k=2$, SAM finds $M=2$, verifier finds candidate $C=4$. Because count was not typed and exact in prompt, auto-passing violates R-050 and R-073.
- **Root Cause:** Heuristic guessing of quantities from non-exact natural language.
- **Tracked Test (`test_method_b_rejects_untyped_relative_quantifiers`):**
  Input prompts with "a couple", "a few", "several", "more"; verify application count derivation returns `typed=False` and outcome ends `COMPLETED_UNVERIFIED` (`reason_code="count_relative_untyped"`).

#### 2.3 Method B Passing on SAM Detection Failure (Zero Counts)
- **Failure Scenario:** SAM fails to segment an unfamiliar object (translucent glass), returning $M_{\text{sam}} = 0$. VLM also hallucinates $M_{\text{vlm}} = 0$. Candidate has 2 objects. System computes $0 + 2 = 2$ and auto-passes, ignoring that $M=0$ represented detection failure on an existing object.
- **Root Cause:** Treating 0 detections as positive evidence of absence without a verified negative assertion.
- **Tracked Test (`test_method_b_distinguishes_zero_presence_from_detection_failure`):**
  Assert that when $M_{\text{sam}} = 0$ on a source image where entity is referred to relatively (*"add two more X"* implies X already exists), system flags `count_source_sam_miss` and refuses auto-pass.

#### 2.4 Cached Count Applied to Semantic Non-Equivalents
- **Failure Scenario:** User requests *"add two more red cups"*. Cache contains count for *"cups"* on that image ($M=5$, 3 blue and 2 red). If entity matching uses substring or token overlap, cache hit injects $M=5$ instead of $M=2$, causing verification error.
- **Root Cause:** Over-permissive fuzzy matching on entity descriptions in cache layer.
- **Tracked Test (`test_sam_cache_exact_attribute_binding`):**
  Seed cache with `target="cups"`; query with `target="red cups"`; assert cache miss.

#### 2.5 Method A Ever Returning `COMPLETED`
- **Failure Scenario:** A code refactor unifies relative count verification with absolute count verification, allowing Method A to pass if the candidate VLM count matches an assumed total.
- **Root Cause:** Lack of a hard architectural assertion preventing Method A from entering completion state.
- **Tracked Test (`test_method_a_never_passes_relative_count`):**
  Execute Method A across 50 relative count prompts with ideal candidates; assert 100% of rows settle in `COMPLETED_UNVERIFIED` with `reason_code="relative_count_unverified_method_a"`. Absolute pass rate must be strictly 0.00%.

#### 2.6 Formula Inversion / Arithmetic Error in $M + k$ Check
- **Failure Scenario:** Logic checks candidate count $C \ge M + k$ rather than $C == M + k$ (turning exact addition into open-ended surplus), or verifies only $\Delta = C - M$ without validating absolute numbers.
- **Root Cause:** Loose relational operators ($\ge$ instead of $==$) or incomplete state validation.
- **Tracked Test (`test_candidate_count_strict_equality`):**
  Verify that for $M=3, k=2$: candidates with $C=4$ and $C=6$ are rejected (`candidate_count_mismatch`); only $C=5$ passes.

---

### Class 3: Statistical and Reporting Distortions

#### 3.1 Small-Sample Distortion of $p95$
- **Failure Scenario:** Evaluation runs on $N=10$ prompts. The 95th percentile is calculated via standard nearest-rank or linear interpolation. A single outlier distorts the metric, or conversely, small $N$ hides heavy tail risk.
- **Root Cause:** Reporting point-estimate percentiles without sample size guards or confidence intervals.
- **Tracked Test (`test_p95_requires_minimum_sample_size`):**
  Pass $N=15$ rows to e2e report generator; assert report explicitly tags $p95$ as `unreliable_sample_size` (requiring $N \ge 50$ per R-112/R-161 for statistical validity) or outputs binomial/bootstrap confidence bounds.

#### 3.2 Survivorship Bias in Tail Latency Calculations
- **Failure Scenario:** A Method B job exceeds the 40 s SLA and times out at the 900 s generation deadline. The evaluator drops `TIMED_OUT` and `FAILED` rows from latency calculations, reporting $p95 = 32\,\text{s}$ among surviving jobs and declaring victory on R-249.
- **Root Cause:** Filtering out non-completed jobs prior to calculating latency distribution.
- **Tracked Test (`test_latency_accounting_includes_timed_out_and_failed_jobs`):**
  Create test run where 9 jobs take 20 s and 1 job times out at 600 s; assert reported $p95$ reflects timeout penalty (censored distribution) or dual-reports `p95_all_jobs` alongside `p95_completed_only` with completion rate failure.

#### 3.3 Confounding of Cold-Start and Warm-Cache Runs
- **Failure Scenario:** Method A is benchmarked on a cold process (loading PyTorch, SAM, VLM: 45 s). Method B runs immediately after in the same process with warm GPU caches (inference only: 25 s). Method B falsely appears faster despite making an extra model call.
- **Root Cause:** Failure to isolate model load time from inference execution.
- **Tracked Test (`test_stage_timings_separate_cold_load_from_inference`):**
  Assert `stage_measurements` records `cold_load_seconds` distinctly from `compute_seconds`; report benchmarks strictly on warm compute times or enforces randomized interleaved execution.

#### 3.4 Unpaired Prompt Sets Across Method Comparisons
- **Failure Scenario:** Method A is evaluated on prompts 1–30 (simple objects); Method B is evaluated on prompts 31–60 (dense, occluded scenes). The comparison report presents them side-by-side.
- **Root Cause:** Permitting independent prompt sets rather than enforcing paired evaluation on the exact same dataset.
- **Tracked Test (`test_e2e_comparison_enforces_paired_prompt_identity`):**
  Supply mismatched prompt sets to `generate_comparison_report`; assert raising `UnpairedEvaluationSetError` with diff of missing prompt hashes.

#### 3.5 False-Pass Rate Denominator Miscalculation (R-218)
- **Failure Scenario:** Per R-218 (decision 223d), false-pass rate is strictly computed as false passes per automatic pass ($\frac{N_{\text{false\_pass}}}{N_{\text{auto\_pass}}}$), with per-prompt rate ($\frac{N_{\text{false\_pass}}}{N_{\text{total}}}$) reported alongside. An implementer uses $N_{\text{total}}$ as primary denominator or includes `cannot_judge` rows, diluting perceived false-pass rate below the 5% threshold (R-075).
- **Root Cause:** Ambiguous denominator definitions in accounting routines.
- **Tracked Test (`test_r218_false_pass_rate_strict_denominators`):**
  Given 100 prompts, 20 auto-passed, 2 false passes (user judged unusable), 10 unverified, 70 failed:
  Assert `false_pass_rate_per_auto_pass == 0.10` (10.0%, failing R-075);
  Assert `false_pass_rate_per_prompt == 0.02` (2.0%);
  Assert `cannot_judge` rows are strictly excluded from false-pass denominator per R-179.

---

### Class 4: Configuration and Profile Faults

#### 4.1 Hidden Defaults Overriding Configuration
- **Failure Scenario:** Python code implements `method = getattr(config, "relative_count_method", "method_b")`. A configuration file omits the key entirely; code silently defaults to Method B, masking a missing profile entry.
- **Root Cause:** Disguising deployment choices as implicit Python source defaults.
- **Tracked Test (`test_config_requires_explicit_relative_count_method`):**
  Validate a config dict missing `relative_count.method`; assert Pydantic `ValidationError` is raised; verify every committed profile (`dev.yaml`, `h200.yaml`, `vast.yaml`) explicitly specifies the field.

#### 4.2 Benchmark-Only Methods Leaking into Production Profiles
- **Failure Scenario:** Method A (which exists solely to measure baseline speed) is accidentally configured in `h200.yaml` or selected in production, resulting in 100% of relative count requests failing verification.
- **Root Cause:** Failure to partition benchmark-only methods from production-certified methods.
- **Tracked Test (`test_production_profile_rejects_unverified_methods`):**
  Assert production deployment validation rejects any profile where `relative_count.method == "method_a"`, permitting Method A only under explicit `evaluation_mode: benchmark`.

#### 4.3 Incoherent Method Parameter Tuples
- **Failure Scenario:** Configuration specifies `relative_count.method: "method_a"` but sets `relative_count.reuse_sam_cache: true` and `relative_count.sam_timeout_seconds: 30.0`. These unused settings create operator confusion.
- **Root Cause:** Absence of cross-field model validation.
- **Tracked Test (`test_config_rejects_incoherent_method_combinations`):**
  Validate config with Method A and SAM cache parameters enabled; assert validator raises `ValidationError` enforcing clean parameter scoping.

---

### Class 5: Timing, Clocks, and Concurrency Hazards

#### 5.1 Non-Monotonic Wall Clocks Skewing Latency
- **Failure Scenario:** Timings are computed using `time.time()`. An NTP sync adjustment occurs during execution, resulting in negative stage durations or inflated $p95$ spikes.
- **Root Cause:** Using wall-clock time instead of monotonic high-resolution hardware clocks.
- **Tracked Test (`test_timing_uses_monotonic_clock`):**
  AST test verifying all stage duration timers invoke `time.perf_counter()` or `time.monotonic()`, never `time.time()`.

#### 5.2 Concurrency Crosstalk and Queue Contention
- **Failure Scenario:** Two jobs execute concurrently on the same worker (per s8 concurrency requirement). Job 1 waits in a CUDA stream lock while Job 2 runs. Job 1's stage timer records elapsed queue wait as "SAM inference time", corrupting benchmarks.
- **Root Cause:** Conflating queue latency / resource wait time with pure compute execution time.
- **Tracked Test (`test_stage_measurements_isolate_queue_wait_from_compute`):**
  Execute two simultaneous requests; assert timing records separate `queue_wait_seconds` from `inference_compute_seconds`.

#### 5.3 Truncated Timeout Attribution
- **Failure Scenario:** A stage times out after 40 s. Exception handler records `seconds: 0.0` or records timeout parameter rather than actual measured elapsed time before interruption.
- **Root Cause:** Unhandled timing capture in exception unwinding.
- **Tracked Test (`test_timed_out_stage_records_actual_elapsed_duration`):**
  Mock a stage timing out at $T=10.5\,\text{s}$; assert resulting `StageMeasurement` records `seconds=10.5`, `failed=True`, and `timeout=True`.

#### 5.4 Timing Conservation and Unmeasured Overhead Gaps
- **Failure Scenario:** Sum of recorded stage timings is 22 s, but end-to-end turnaround is 48 s. The missing 26 s was unmeasured IPC, image serialization, and disk I/O, falsely suggesting the pipeline met the 40 s SLA.
- **Root Cause:** Measuring only model SDK calls while ignoring pipeline transfer overheads.
- **Tracked Test (`test_timing_conservation_law`):**
  Assert that for every job:
  $$|T_{\text{total}} - (\sum T_{\text{stages}} + T_{\text{framework\_overhead}})| < \epsilon$$
  where $T_{\text{framework\_overhead}}$ is explicitly measured and capped ($< 5\%$ of total).

---

### Class 6: Scope Creep and Gate Weakening in the Frame

#### 6.1 Silent Gate Relaxation to Meet Latency Targets
- **Failure Scenario:** To meet the 40 s $p95$ SLA under Method B, an optimization reduces SAM mask resolution, skips edge-agreement preservation checks, or lowers VLM confidence threshold.
- **Root Cause:** Optimizing latency by compromising the verification gate.
- **Tracked Test (`test_method_variants_preserve_strict_verification_invariants`):**
  Verify all downstream verification checks (preservation, pixel integrity, edge agreement) run identical code and thresholds under Method A, Method B, and baseline single-edit modes.

#### 6.2 Generalizing Frame to Edit Batching Without Audit Trails
- **Failure Scenario:** Extending the frame to edit batching (decision 305 / R-252) introduces "whole-only verification" (skipping per-pass verification). The system auto-passes multi-edit jobs without recording that intermediate pass verification was bypassed.
- **Root Cause:** Reusing method-metrics frame to alter multi-pass safety contracts (R-031, R-033) without explicit provenance typing.
- **Tracked Test (`test_batching_whole_only_method_explicitly_typed_unverified_passes`):**
  If a batching method skips per-pass verification, assert evidence explicitly records `pass_verification: "whole_only"` and requires dedicated opt-in configuration, preventing silent substitution for standard multi-pass verification.

---

## 3. Fail-Closed Invariant Proposal

```python
# ---------------------------------------------------------------------------
# Fail-Closed Invariants for R3-METHOD-METRICS (Decision 130 Allowlist)
# ---------------------------------------------------------------------------

from enum import StrEnum
import hashlib

class RelativeCountMethod(StrEnum):
    METHOD_B_CROSSCHECK = "method_b"  # Default: dual SAM + VLM verification
    METHOD_A_UNVERIFIED = "method_a"  # Benchmark only: ends unverified

class MethodMetricsInvariants:
    """Non-negotiable fail-closed invariants for relative count and timing metrics."""

    @staticmethod
    def can_auto_pass(
        method: RelativeCountMethod,
        is_relative_count: bool,
        sam_source_count: int | None,
        vlm_source_count: int | None,
        vlm_candidate_count: int | None,
        requested_k: int,
        is_typed_exact: bool,
    ) -> bool:
        """Invariant 1: Relative count auto-pass gate.
        Method A NEVER passes.
        Method B passes IF AND ONLY IF:
          1. Typed exact quantity (1 <= k <= 999).
          2. Both SAM and VLM observe source and agree (M_sam == M_vlm >= 1).
          3. VLM candidate count equals exactly M + k.
        """
        if not is_relative_count:
            return True

        if method is not RelativeCountMethod.METHOD_B_CROSSCHECK:
            return False

        if not is_typed_exact or not (1 <= requested_k <= 999):
            return False

        if sam_source_count is None or vlm_source_count is None or vlm_candidate_count is None:
            return False

        if sam_source_count != vlm_source_count:
            return False  # Disagreement refuses auto-pass

        if sam_source_count < 1:
            return False  # Zero source objects invalidates relative addition

        return vlm_candidate_count == (sam_source_count + requested_k)

    @staticmethod
    def build_sam_cache_key(
        source_image_sha256: str,
        entity_token_normalized: str,
        sam_model_id: str,
        sam_weights_sha256: str,
    ) -> str:
        """Invariant 2: SAM Count Cache Key Binding.
        Requires strict cryptographic and canonical semantic matching.
        """
        payload = (
            f"{source_image_sha256}:"
            f"{entity_token_normalized}:"
            f"{sam_model_id}:"
            f"{sam_weights_sha256}"
        ).encode("utf-8")
        return hashlib.sha256(payload).hexdigest()

    @staticmethod
    def calculate_r218_statistics(
        total_prompts: int,
        passed_count: int,
        false_pass_count: int,
        cannot_judge_count: int,
    ) -> dict[str, float]:
        """Invariant 3: R-218 Statistical Reporting Compliance.
        False-pass rate is strictly computed per automatic pass.
        Per-prompt rate is reported separately.
        cannot_judge is strictly excluded from denominators per R-179.
        """
        rate_per_pass = (false_pass_count / passed_count) if passed_count > 0 else 0.0
        valid_prompts = total_prompts - cannot_judge_count
        rate_per_prompt = (false_pass_count / valid_prompts) if valid_prompts > 0 else 0.0

        return {
            "false_pass_rate_per_auto_pass": rate_per_pass,
            "false_pass_rate_per_prompt": rate_per_prompt,
        }
```

---

## 4. Implementation Readiness & Handoff Summary

1. **Prerequisite Gates:** Adopt the invariant definitions above and instantiate Attempt-1 regression tests matching the tracked tests in Section 2 before feature code is written.
2. **Configuration Rules:** No implicit source defaults. Profiles must explicitly declare `relative_count.method: "method_b"`.
3. **Receipt Binding:** Stage durations and method descriptors must be incorporated into canonical JSON and sealed with `report_sha256`.
4. **Performance Target Check:** Reports must calculate $p95$ strictly across paired runs including censored timeouts to prevent survivorship bias against the 40 s H200 latency target.
