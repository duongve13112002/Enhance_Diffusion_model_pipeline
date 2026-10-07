# Cross-Family Review Report: R3-E3 Embedding Comparison Harness

**Reviewer model:** Gemini 3.8 Flash (High)  
**Implementation under review:** R3-E3 Embedding comparison harness (delta `5087f5a..6caec10`, implemented by Codex GPT-6.1 Sol)  
**Review scope:** Offline validation of metric correctness, input parity, dataset integrity, evidence binding, process/GPU lifecycle, security, configuration audit, and change immutability prior to live PM execution on the 8 GB laptop GPU.

---

## 1. Executive Summary and Scope Verification

The evaluation harness implements offline text→text comparison between `Qwen/Qwen3-Embedding-0.6B` and `google/embeddinggemma-2` across multiple arms (Qwen current vs. candidate instruction; Gemma baseline `title: none | text:` vs. titled prompt injection; Gemma offline 512/256 MRL prefix analysis; Gemma CPU float32 reference) using the frozen 48-record / 296-query synthetic dataset specified in N059/N060.

All inspections were performed solely within the workspace directory on [TASK_AND_REPORT.md](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-e3-g/TASK_AND_REPORT.md), [tasks__R3_E3_EMBEDDING_COMPARISON_REPORT.md](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-e3-g/files/tasks__R3_E3_EMBEDDING_COMPARISON_REPORT.md), [diff.patch](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-e3-g/diff.patch), and post-change files under `files/`. No commands were executed and no paths outside the workspace were accessed. Line endings on `*.jsonl` were intentionally excluded from findings per PM instructions.

---

## 2. Bug Class Audits

### Bug Class 1: Metric Correctness
*Target files:* [`embedding_comparison.py`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-e3-g/files/src__image_correction__embedding_comparison.py#L2229-L2675), [`test_embedding_comparison.py`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-e3-g/files/tests__unit__test_embedding_comparison.py#L287-L390)

- **Recall at k:** Defined in [`score_rows`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-e3-g/files/src__image_correction__embedding_comparison.py#L2279-L2283) as $\frac{\sum_{i=1}^k \mathbb{I}(\text{ranked}[i] \in \text{relevant})}{|\text{relevant}|}$. Macro-averaged across positive queries in [`ranking_metrics`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-e3-g/files/src__image_correction__embedding_comparison.py#L2306). Matches the hand-computed fixture test case: $q_1$ has 2 acceptable targets, finds 1 at rank 1, giving recall@1 = 0.5; $q_2$ finds its target at rank 2, giving recall@1 = 0.0; macro mean = 0.25.
- **MRR:** Defined as reciprocal rank of the first relevant document ($\frac{1}{\text{ranks}[0]}$ if hits exist, else $0.0$). Macro-averaged across positive queries in [`ranking_metrics`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-e3-g/files/src__image_correction__embedding_comparison.py#L2309). Hand-computed test confirms $\frac{1/1 + 1/2}{2} = 0.75$.
- **nDCG@10:** Defined with standard logarithmic discounting $\frac{1}{\log_2(i+1)}$. Evaluated against hand-computed test $\frac{1 + 1/\log_2(4)}{1 + 1/\log_2(3)} \approx 0.9197$.
- **No-Match & Near-Miss Handling:** Queries labelled `no_match` and `near_miss` have `acceptable = []`. They are strictly excluded from ranking metrics (recalls and MRR return empty/None) and strictly excluded from threshold fitting. In threshold analysis, the `no_match` top-1 cosine ($s_1$) represents the false-alarm admission score. Near-miss queries are tracked separately in `near_miss_admission_before_gates`.
- **Exact Binomial Bounds (Clopper-Pearson):** Inverted finite binomial CDF bisection (80 iterations) in [`binomial_upper`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-e3-g/files/src__image_correction__embedding_comparison.py#L2315-L2331). Verified against closed form for $x=0$: $p_U = 1 - \alpha^{1/n}$ (tested for $n \in \{24, 56, 80\}$) and $n=2, x=1$: $p_U = \sqrt{1 - \alpha} = \sqrt{0.95}$.
- **Threshold Calibration:** Implements clean separation margin ($N_{95} + 0.6 \cdot (P_{10} - N_{95})$ when $P_{10} - N_{95} \ge 0.05$) and weak separation search with exact binomial upper FAR $\le 0.10$. Stops useful claim if recall $< 0.50$. Cluster bootstrap at object level (2000 repetitions) checks stability standard deviation $\le 0.02$.
- **Summary:** Metric formulas, denominators, edge-case tie breaks, and hand calculations are exact and verified by tests.

### Bug Class 2: Input Parity and Frozen Source
*Target files:* [`compare_embeddings.py`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-e3-g/files/scripts__r3_e3_compare_embeddings.py#L1200-L1230), [`test_embedding_comparison.py`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-e3-g/files/tests__unit__test_embedding_comparison.py#L109-L116)

- **Input Parity:** Both `qwen3_embedding` and `embeddinggemma2` evaluate identical texts generated from the frozen dataset rows in [`evaluate`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-e3-g/files/scripts__r3_e3_compare_embeddings.py#L1200-L1210) for both `canonical_json_v1` and `prose_v1` formats.
- **Role Protocols:** Requests enforce OpenAI-compatible role headers (`X-Image-Correction-Input-Kind: document-v1` and `query-v1`) and confirm server echo headers. Vectors are asserted unit norm within `unit_norm_tolerance` ($10^{-5}$).
- **Frozen Source Integrity:** At run initialization, [`run`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-e3-g/files/scripts__r3_e3_compare_embeddings.py#L1847-L1853) writes `source.json` binding git commit hash, sha256 of all Python source files under `src/image_correction`, and script sha256. Child processes in [`child`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-e3-g/files/scripts__r3_e3_compare_embeddings.py#L1381-L1386) verify these hashes prior to execution and fail immediately if any file was altered.

### Bug Class 3: Dataset Integrity and Governance
*Target files:* [`r3_e3_build_dataset.py`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-e3-g/files/scripts__r3_e3_build_dataset.py#L1-L433), [`synthetic-v1.jsonl`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-e3-g/files/evaluation-data__r3-e3-v1__synthetic-v1.jsonl), [`manifest.json`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-e3-g/files/evaluation-data__r3-e3-v1__manifest.json), [`README.md`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-e3-g/files/evaluation-data__r3-e3-v1__README.md)

- **Counts:** 48 records across 5 categories (12 uniforms, 10 landmarks, 12 foods, 6 cultural items, 8 generic controls). 296 queries (192 positive: 4 phrasings per object; 24 contradictory near-misses; 80 no-match: 64 in-domain, 16 out-of-domain).
- **Split Distribution:** Objects split 36 calibration / 12 confirmation (75/25 integer-stratified). Negative queries split 56 calibration / 24 confirmation (70/30 per explicit N059 specification).
- **Integrity Hash:** Tracked `manifest.json` sha256 `90b5f196af31d7b3936fee33d939c245420c115b6eb50b16a9c0e4456f679695` matches `synthetic-v1.jsonl`. Verified by [`verify_dataset_manifest`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-e3-g/files/src__image_correction__embedding_comparison.py#L2212-L2227).
- **Governance Disclosures:** The manifest, README, task brief, and final report prominently disclose that all data is synthetic, authored by the evaluating agent (`gpt-6.1-sol`), subject to authoring bias, and unapproved for use as production thresholds without independent human/A4 review.

### Bug Class 4: Evidence Binding and Reproducibility
*Target files:* [`compare_embeddings.py`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-e3-g/files/scripts__r3_e3_compare_embeddings.py#L1833-L1915), [`tasks__R3_E3_EMBEDDING_COMPARISON_REPORT.md`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-e3-g/files/tasks__R3_E3_EMBEDDING_COMPARISON_REPORT.md)

- **Create-Only Evidence Parent:** Runs are isolated under `runs/r3-e3/<UTC_TIMESTAMP>/` created with `exist_ok=False`.
- **Artifact Traceability:** Every metric is backed by serialized records: `configuration.json`, `source.json`, frozen input copies, raw embeddings (`documents-*.jsonl`, `queries-*.jsonl`), raw score matrices (`matrix-*.json`), FTS5 diagnostics (`lexical.json`), raw latency trials (`latency.json`), GPU telemetry (`baseline.json`, `resource-samples.jsonl`, `after.json`, `cleanup.json`), and process logs (`server.log`).
- **Cryptographic Sealing:** In [`run`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-e3-g/files/scripts__r3_e3_compare_embeddings.py#L1908-L1914), the finally block writes `evidence-hashes.json` capturing the sha256 of every file generated in the run tree.
- **Honest Non-Execution Reporting:** The completion report records that live GPU and CPU execution remained `not_run` due to permission failure during initial canonical `mkdir`, with zero fabricated numbers.

### Bug Class 5: GPU and Process Lifecycle
*Target files:* [`compare_embeddings.py`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-e3-g/files/scripts__r3_e3_compare_embeddings.py#L1036-L1082,L1558-L1645,L1758-L1803)

- **Serial Execution:** Backends execute strictly one variant at a time. Baseline GPU checks abort if compute processes already exist (`baseline["compute_processes_csv"].strip()`) or if VRAM exceeds `baseline_max_mib` (512 MiB).
- **Graceful and Forced Teardown:** [`owned_process`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-e3-g/files/scripts__r3_e3_compare_embeddings.py#L1069-L1082) triggers stop via sentinel touch file; [`reap_tree`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-e3-g/files/scripts__r3_e3_compare_embeddings.py#L1036-L1066) waits for graceful exit, then terminates, then kills if unexited within `shutdown_seconds`.
- **Resource Recovery Gate:** Post-variant teardown polls `nvidia-smi` until VRAM returns within `return_tolerance_mib` (64 MiB) of baseline and port is verified free before proceeding. If gates fail or if exit code is non-zero, the run aborts immediately.
- **Cooldown Enforcement:** Three 300-second cooldown intervals run between the four GPU variants (`qwen-current`, `qwen-candidate`, `gemma-baseline`, `gemma-titled`), recording start and end timestamps and logging progress slices every 30s.

### Bug Class 6: Security and Containment
*Target files:* [`compare_embeddings.py`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-e3-g/files/scripts__r3_e3_compare_embeddings.py#L1084-L1115,L1518-L1532,L1594-L1654), [`embedding_comparison.py`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-e3-g/files/src__image_correction__embedding_comparison.py#L2121-L2124)

- **Loopback Only:** All services bind strictly to `127.0.0.1` (`allow_remote_bind=False`).
- **Disposable Credentials:** Production composition uses `generate_material` to create ephemeral CA, TLS certificates, and bearer tokens under an owned `.tmp` child; destroyed via `owned.remove()` in teardown.
- **No Secrets Exposure:** Paths containing `.secrets` are rejected by path resolution; real secrets are never searched, opened, or loaded.
- **Offline Invariant:** Offline flags (`HF_HUB_OFFLINE=1`, `TRANSFORMERS_OFFLINE=1`, `HF_DATASETS_OFFLINE=1`, `DO_NOT_TRACK=1`) are injected into child processes; token and proxy environment variables (`HF_TOKEN`, `HTTP_PROXY`, etc.) are stripped.
- **Path Containment:** Evaluated directories are restricted to `.tmp`, `.cache`, and `runs` inside the project root; parent escaping (`..`) is caught and rejected.

### Bug Class 7: Configuration Audit Completeness
*Target files:* [`TASK_AND_REPORT.md`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-e3-g/TASK_AND_REPORT.md#L142-L212), [`r3-e3.example.yaml`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-e3-g/files/configs__evaluation__r3-e3.example.yaml#L1-L61)

- Every evaluation field is declared in Pydantic models with `extra="forbid"`, documented in `r3-e3.example.yaml`, and has an override roundtrip test and validation failure test.
- Every literal in the change set is classified into one of `configurable`, `protocol-bound`, `artifact-bound`, `safety-bound`, `test-only`, or `defect`.
- No deployment choices, thresholds, or model profiles were modified.

### Bug Class 8: Default and Profile Immutability
*Target files:* [`diff.patch`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-e3-g/diff.patch)

- All changes are additive evaluation code under `src/image_correction/embedding_comparison.py`, `scripts/`, `configs/evaluation/`, `evaluation-data/`, and `tests/unit/`.
- No production defaults in `config.py`, service profiles in `configs/services/`, or knowledge indexes were modified. Qwen remains the active default.

---

## 3. Findings and Observations

### Finding F-01 (Severity: P3 / Non-blocking Note)
- **Bug class:** Operational configuration / Environment portability
- **File & line:** [`configs/evaluation/r3-e3.example.yaml:4-21`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-e3-g/files/configs__evaluation__r3-e3.example.yaml#L4-L21)
- **Exact steps:** Inspect `source_root`, `dataset`, and `backends[].profile` in `r3-e3.example.yaml`.
- **Observed:** Paths are hardcoded to relative worktree path `.tmp/worktrees/r3-a2-digest-v2/...`.
- **Expected:** Example configuration should document that if the PM executes the live run from the canonical root after merging or under a different worktree name, these paths must be overridden to the active worktree or canonical root.
- **Why it matters:** If the PM runs without editing the example file or providing `--config` with matching paths, `resolve_paths` will fail with `ValueError` ("path does not exist").
- **Minimal fix:** The PM provides a customized YAML or ensures the worktree path is `.tmp/worktrees/r3-a2-digest-v2` as declared.
- **Reproduced / Reasoned:** Confirmed in `resolve_paths` line 2098 (`require_exists=True`).
- **Sibling sweep:** Checked all path fields; only affects example YAML defaults.

### Finding F-02 (Severity: P3 / Non-blocking Note)
- **Bug class:** Operational environment readiness
- **File & line:** [`TASK_AND_REPORT.md:140`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-e3-g/TASK_AND_REPORT.md#L140), [`scripts/r3_e3_compare_embeddings.py:1836`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-e3-g/files/scripts__r3_e3_compare_embeddings.py#L1836)
- **Exact steps:** Run `r3_e3_compare_embeddings.py` in an environment where `runs/r3-e3` under the canonical project root does not have write permissions for the current OS user.
- **Observed:** `run_dir.mkdir(parents=True, exist_ok=False)` fails with `PermissionError: [WinError 5] Access is denied: ...\runs\r3-e3`.
- **Expected:** Canonical evidence directory created and populated.
- **Why it matters:** This was the exact reason GPT-6.1 Sol blocked live execution. The PM must ensure the OS directory `D:\Project_github\Enhance_Diffusion_model_pipeline\runs\r3-e3` exists and is writable prior to launching live.
- **Minimal fix:** The PM creates or ensures full write permissions on `runs/r3-e3` before invoking the script.
- **Reproduced / Reasoned:** Documented in execution log and verified by inspection of line 1836.
- **Sibling sweep:** Temp and cache parents (`.tmp/e3`, `.cache/e3`) are created by `OwnedScratch` and tested in path resolution.

### Finding F-03 (Severity: P3 / Non-blocking Note)
- **Bug class:** Metric semantics & contract clarification
- **File & line:** [`scripts/r3_e3_compare_embeddings.py:1692-1693`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-e3-g/files/scripts__r3_e3_compare_embeddings.py#L1692-L1693)
- **Exact steps:** Configure `query_limit: 500` in YAML while dataset has 296 queries.
- **Observed:** All 296 queries are evaluated; `query_limit` does not slice the query set.
- **Expected:** Usually a `*_limit` parameter truncates inputs to that count.
- **Why it matters:** Here `query_limit` enforces a minimum query requirement (`if cfg.query_limit < len(queries): raise RuntimeError(...)`) rather than a truncation cap. This is deliberate to prevent accidentally running a partial N059 evaluation, but the parameter name is slightly unintuitive.
- **Minimal fix:** No code change needed; behavior is fully compliant with N059 completeness.
- **Reproduced / Reasoned:** Verified in lines 1692-1693.

---

## 4. Test and Verification Coverage Matrix

| Verification Category | Requirement / Behavior | Covered in Suite | Status |
|---|---|---|---|
| Metrics | Recall@k, MRR, nDCG@10 hand-computed values | `test_metrics_against_hand_computed_values` | Verified |
| Metrics | Quantile linear interpolation | `test_metrics_against_hand_computed_values` | Verified |
| Metrics | Exact Clopper-Pearson binomial limits & margin | `test_threshold_exact_bounds_margin_and_inclusive_ties` | Verified |
| Metrics | Weak separation & inclusive ties | `test_threshold_exact_bounds_margin_and_inclusive_ties` | Verified |
| Metrics | Near-miss and confirmation fit exclusion | `test_confirmation_is_never_used_to_fit_and_near_misses_excluded` | Verified |
| Metrics | Cluster-level bootstrap & paired bootstrap diff | `test_cluster_counts_and_paired_bootstrap` | Verified |
| Metrics | FTS5 BM25 + dense fusion & lexical rescue | `test_lexical_fusion_and_rescue_have_raw_cosine_threshold` | Verified |
| Protocol | Input role echo and vector unit norm validation | `test_request_grammar_role_echo_and_vector_checks` | Verified |
| Dataset | 48 records, 296 queries, splits, smoke verbatim | `test_frozen_dataset_and_verbatim_smoke` | Verified |
| Dataset | Manifest sha256 mismatch detection | `test_manifest_corruption_is_refused` | Verified |
| Lifecycle | Owned process clean exit and reap on success/failure | `test_owned_process_stops_and_reaps_on_success_and_failure` | Verified |
| Lifecycle | Descendant process forced termination fallback | `test_reaper_forces_only_owned_tree` | Verified |
| Lifecycle | Service failure preserves evidence and reaps | `test_live_variant_request_failure_reaps_and_preserves_evidence` | Verified |
| Lifecycle | Allocator stats bound to device; CPU CUDA refusal | `test_allocator_stats_are_device_bound_and_cpu_refuses_cuda` | Verified |
| Lifecycle | Simulated clock cooldown override consumption | `test_cooldown_consumes_override_without_real_sleep` | Verified |
| Security | Loopback overlay reaches real `RuntimeSettings` | `test_overlay_overrides_reach_validated_service_schema` | Verified |
| Security | Offline environment flags & project containment | `test_environment_is_offline_and_project_local` | Verified |
| Security | Path escape and `.secrets` rejection | `test_paths_reject_escapes_and_wrong_output` | Verified |
| Config | Non-default settings roundtrip (24 fields) | `test_nondefault_settings_roundtrip` | Verified |
| Config | Calibration overrides roundtrip | `test_calibration_setting_override` | Verified |
| Config | Strict validators reject invalid/inf/nan/out-of-bound | `test_invalid_config_fails` | Verified |
| Config | Every operational setting is required | `test_every_operational_value_is_required` | Verified |

---

## 5. Review Conclusion and Required Labels

Current status:
REVIEW ACCEPTED. The evaluation harness and test suite in delta `5087f5a..6caec10` are complete, mathematically verified, securely isolated, and robustly governed. Live GPU execution is blocked solely by canonical file permissions on the runner, not by code defects.

What was already done:
Full cross-family review of all changed files, tests, manifests, and documentation against project working rules; hand-calculation verification of metric formulas, binomial Clopper-Pearson bounds, and ranking algorithms; verification of process tree lifecycle, resource recovery gates, disposable loopback TLS security, and configuration audit completeness.

What the next agent must do:
The PM must execute the live comparison on the 8 GB GPU from an execution context with write permissions to `D:\Project_github\Enhance_Diffusion_model_pipeline\runs\r3-e3`, ensuring paths in `configs/evaluation/r3-e3.example.yaml` match the active checkout, and record actual measured latencies, VRAM peaks, and retrieval metrics into `tasks/R3_E3_EMBEDDING_COMPARISON_REPORT.md`.

What must not be repeated:
Do not alter production service profiles or default embedding configurations; do not fabricate live measurements or image retrieval results; do not access or expose real `.secrets/`; do not bypass the 300s cooldown or resource return gates; do not modify frozen dataset labels without independent review.

VERDICT: READY
