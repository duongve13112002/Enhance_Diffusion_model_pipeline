# R3-E3 EmbeddingGemma 2 versus Qwen embedding comparison (2026-10-08)

## Task brief

- **Task name:** R3-E3, live GPU comparison of the two embedding backends (user decision 160d; GPU while away allowed by decision 161c).
- **Responsible role:** AI Engineer (live measurement).
- **Task difficulty and assigned model:** medium, not high-risk (measurement, no change to production behaviour or defaults). Codex GPT-6.1 Sol (`gpt-6.1-sol`), tier 2 attempt 1.
- **Reasoning effort and reason:** high: live GPU lifecycle on the user's 8 GB laptop GPU, two venvs, and a report the user decides a default from.
- **Preloaded skills:** none (Codex); read `.claude/skills/gpu-live-run` and `config-audit` if present as plain files.
- **Objective:** measure, on the same labelled data, (1) text→text retrieval for `Qwen/Qwen3-Embedding-0.6B` (default) and `google/embeddinggemma-2` (pin `914f7f89142e33e77833254d9c9b90c3cef7303b`): recall@k, MRR and score separation between relevant and irrelevant pairs for the auto-retrieval threshold; (2) text→image retrieval for Gemma only; (3) latency (single request and micro-batched concurrent requests) and peak VRAM for each backend on the 8 GB GPU. Gemma runs the baseline record text `title: none | text:` plus one labelled titled arm (E1/E2 PM decision 4).
- **Current status:** not started. E1 (note N060) and E2 (backend, venv `.venv-embedding-gemma2`, pinned hash-verified snapshot under `models/embeddings/`) are accepted; E2 is merged into this branch (`04cc57b`, merge review accepted at `4ce6bf8`).
- **What was already done:** E2 CPU load checks of the real snapshot; role-header capability and digest v2 identity binding; Qwen embedding service and its served evidence exist from R2.
- **Scope and affected files:** a comparison script under `scripts/` (or an extension of an existing evaluation script if research finds one), its validated configuration (example under `configs/evaluation/`), focused CPU tests of the script's config validation, metric computation and lifecycle with tiny synthetic fixtures and labelled doubles, the run evidence under `runs/r3-e3/<UTC timestamp>/`, and the report `tasks/R3_E3_EMBEDDING_COMPARISON_REPORT.md`. No change to the embedding services, their profiles' defaults, the auto-bundle path or the knowledge index.
- **Expected output:** script, config, tests, live run evidence, report with tables (per backend and arm: recall@1/5/10, MRR, relevant/irrelevant score distributions and a suggested threshold band with its derivation, text→image results, latency p50/p95 single and batched, peak VRAM, startup time), environment metadata and a plain recommendation for the user, who decides any default switch (160d).
- **Acceptance criteria:** both backends measured on identical inputs from one frozen source commit; every number traceable to a raw per-query record in `runs/`; metric code covered by CPU tests with hand-computed expected values; servers and workers stopped and VRAM returned to baseline after each backend (recorded); no default, profile or index change; the report separates measured results, derived suggestions and limitations.
- **Constraints and security cautions:**
  - GPU: one heavy model at a time, about 5 min cool-down between backends; record `nvidia-smi` (board VRAM, processes) before, during (sampled peak) and after; stop every server, worker and subprocess you start, including on failure. The laptop has CPU and fan limits: keep batch sizes and query counts modest.
  - Environments: canonical `.venv` for the Qwen service and `.venv-embedding-gemma2` for Gemma, both read-only; no installs; `PYTHONNOUSERSITE=1`, `PYTHONDONTWRITEBYTECODE=1`; offline (`HF_HUB_OFFLINE=1`, `TRANSFORMERS_OFFLINE=1`): no downloads, no network beyond loopback; all caches and temp under the project root.
  - Run from the canonical checkout (models live there) with `PYTHONPATH` at this worktree's `src`, assert the import origin in every process; write evidence only under canonical `runs/r3-e3/`.
  - Loopback services use generated dummy service credentials only; never open, list or read `.secrets/`.
  - Never modify `models/`, either venv, existing `runs/` evidence or ledgers.
- **What must not be repeated:** E1 research (reuse N060), E2 implementation and its reviews, model download or hash verification beyond the bootstrapper's own check at load.

### Research required before code

1. Which labelled synthetic knowledge set exists (path, size, labels, how relevance is defined) and which existing script or test computes retrieval metrics on it; is there a labelled image set for text→image (if not, say so and propose the smallest honest substitute, never fabricate labels).
2. How each embedding service is started and stopped today (managed-local launcher, profile, port, readiness, credentials), and the exact request grammar for each (Qwen OpenAI `/v1/embeddings`; Gemma `messages` with `text` and `image_url` parts, role headers, `encoding_format`), from project source with file:line.
3. How the current auto-retrieval threshold is defined and used (A2), so the score-separation analysis answers the question that threshold needs.
4. How VRAM and latency were measured in earlier project GPU runs (scripts, sampling method) so the numbers are comparable.

### Configuration impact

New comparison configuration (validated, with example and a non-default override test): dataset paths, the two service profiles or endpoints, k values, query and batch sizes, concurrency, the Gemma arms, warm-up count, cool-down seconds, timeouts, VRAM sampling interval, output directory (inside the project root). No change to any service profile, default backend, threshold or index setting.

## Implementation record (tier 2 attempt 1)

### Research evidence (recorded before code)

| Question | Source and version | Read raw or summary | Finding | Evidence class |
|---|---|---|---|---|
| Existing labels and metric code | `src/image_correction/embedding_live_smoke.py:46-72`, `:84-89`, HEAD `5087f5a`; N060 section 10 | Raw | Four queries, eight documents, one positive and one hard negative per query; previous smoke checks positive > paired negative, not recall/MRR. No delivered A4 dataset in this checkout or canonical evaluation/fixture paths. The 48-record/296-query set in N060 is a plan. Ask the user about a pilot; never call this the A4 set. | source-verified |
| Images | N060 section 10; current tracked fixtures/evaluation inventory | Raw | No labelled retrieval image set supplied. An optional explicit image manifest was considered before PM steering; the PM constrained image work to not_run, so no image-input field was implemented. Text-to-image remains not_run without it. | source-verified |
| Start/stop and credentials | `cli.py:461-468`, `embedding_server.py:506-617`, `config.py:4702-4754`, `b3_cluster_smoke.py:759-893` at `5087f5a` | Raw | Actual command is embedding-serve. Production composition creates lazy managed scheduler, family backend and GPU lease. Temporary test security requires generated TLS and bearer credentials under an owned .tmp child; never use canonical real credentials. Evaluation child uses the same composition and uvicorn with an owned stop sentinel and finally-close. | source-verified |
| Request grammar | `embedding_server.py:110-133`, `:339-505`, `embedding_inputs.py:104-164` at `5087f5a` | Raw | Qwen input list; Gemma messages as list of one-message conversations, text or data-URI image parts. float encoding, model and dimensions must match. Text role header query-v1/document-v1; image has no text role header. Echo must match. | source-verified |
| Prompt arms | N060 sections 7 and 10; `embedding_gemma2_backend.py:373-393`, `embedding_families.py:62`, `embedding_gemma2_artifacts.py:91-98` | Raw | Baseline Document prefix is title: none followed by text. Titled evaluation arm derives title prefix from the verified Document string and passes explicit per-record titles; composition binds its changed document prompt hash to the same worker. It is an evaluation-only prompt-loader injection, never production qualification. | source-verified / documented (reused N060) |
| A2 threshold | `knowledge_auto_bundles.py:595-612`, `:220-269` at `5087f5a` | Raw | min_dense_cosine is inclusive raw cosine admission before candidate window, rights and semantic gates. Separation must use raw scores, not weighted hybrid fusion. Prompt/model/dtype/record-form-specific thresholds never transfer automatically. | source-verified |
| Earlier VRAM method | `scripts/wp10_vlm_live_requalification.py:136-170`; `embedding_live_smoke.py:92-99`, `:445` | Raw | Earlier runs sample board MiB by bounded nvidia-smi polls; embedding smoke also records CUDA allocator values. E3 reports sampled board peak explicitly, baseline/after and process inventory; no claim it is exact allocator peak. | source-verified |
| HTTP and parsing | installed canonical httpx 0.28.1 `_client.py:639-710`; PyYAML 6.0.3 `__init__.py:117-124`; pydantic 2.13.5 `main.py:694-740`, `functional_validators.py:409`, `:668` | Raw | httpx Client supports TLS context, explicit timeout, trust_env=False and follow_redirects=False; safe_load uses SafeLoader; model_validate and validators reject invalid configuration. No model calls from these libraries. | source-verified |
| Child lifecycle | installed uvicorn 0.52.4 `server.py:58-108`, `config.py:192-249`; psutil 7.2.2 `__init__.py:951`, `:1321-1340`, `:1570-1624` | Raw | Server.serve is async, should_exit triggers graceful lifecycle; psutil enumerates owned descendants and waits with bounded force-kill fallback. Worktree origin asserted before importing service code in every Python child. | source-verified |
| Metrics | Evaluation contract defined here; Python 3.12 statistics implementation inspected before use | Raw | Recall@k = fraction of acceptable documents found, macro over queries with nonempty labels; MRR = reciprocal first relevant rank, same population. No-match queries excluded from ranking mean but included in threshold analysis. Linear quantiles use sorted (n-1)*p interpolation; suggested band (irrelevant top-1 p95, positive best-relevant p10] exists only when strictly separated. Pilot empirical suggestion, no calibrated statistical guarantee. | defined protocol / assumption for suggestion |

### Configuration impact (expanded from the task template)

- Schema: new `ComparisonConfig`, `BackendConfig`, `Record` and `Query` text dataset models in `src/image_correction/embedding_comparison.py`; standalone evaluation tooling only, deliberately no edit to production config.py.
- Example: `configs/evaluation/r3-e3.example.yaml`; labelled pilot copied verbatim from the frozen smoke source to an explicit evaluation JSON file. User clarification requested before relying on pilot results.
- Explicit fields: dataset/image manifest/source root; Qwen/Gemma profile, interpreter, port; k values/query limit/batch size/concurrency; Gemma arms; warmups/latency repetitions; startup/request/shutdown/poll/probe deadlines; sampling interval; cooldown; allowed baseline VRAM, return tolerance and unit-norm tolerance; output parent and temp parent. All operational fields required, finite and bounded, with cross-field checks. Model, dtype, topology and resource budgets remain supplied by validated existing profiles and are recorded per run.
- Lifecycle: one backend/arm child at a time, stop sentinel then bounded process-tree reap, before/peak/after board samples; stop the run at any live failure. No retries are enabled (within the at-most-one retry constraint). Cooldown between Qwen and Gemma, no warm-pool change.
- Paths: source and all inputs inside canonical project root; profiles may be read from this worktree. Evidence restricted to canonical runs/r3-e3/new UTC directory, scratch inside .tmp. Neither venv nor models is written. No deployment/provider/index/default/threshold change.
- Not applicable: generation geometry, steps, guidance, seeds, editor settings and image generation; E3 retrieves existing inputs only.

### Task-local plan

1. Implement strict config/dataset/path validation and traceable ranking/separation metrics, with labelled pilot and optional image manifest.
2. Implement production-composition child, loopback TLS client, raw records and hashes, modest latency trials, resource sampling and fail-stop teardown.
3. Test only new/affected CPU cases and 3-10 targeted copied-source metric/config mutants; lint changed files, configured mypy once.
4. Attempt canonical evidence creation before any service; if permission denies it, preserve the exact blocker locally and mark dependent GPU measurements not_run. Never move live evidence into the worktree as a workaround.
5. Complete report/audit/handoff, remove owned scratch, inspect intended diff and attempt authorized local commit, never push.

### PM steering and research addendum (before code)

Before adding child allocator counters: installed torch CUDA source in both read-only venvs, `cuda/__init__.py:549` and `cuda/memory.py:381-398`, `:542-590`, read raw, verifies init/reset_peak_memory_stats/max_memory_allocated/max_memory_reserved and their optional device argument. The child resets once before requests and records peak allocated/reserved bytes after service exit, separately from sampled board MiB. These are source-verified APIs, not new live evidence. No backend resets allocator peaks in the current project source.

Additional inspected evaluation dependencies: `reference_retrieval.py:46`, `:617-620`, `:659-680` at `5087f5a` verifies Unicode token extraction, quoted OR query, unicode61 FTS5, bm25 then record-id ordering, reciprocal-rank lexical score; `:529-565` verifies weighted fusion and raw-cosine gating. E3 reproduces this tiny in-memory lexical diagnostic on synthetic text, with weights/candidate limit taken from the validated profile; it does not create or qualify a production snapshot. Standard-library sqlite3 is used with an explicitly closed in-memory connection. `cli.py:531-555` proves doctor requires canonical .venv even for Gemma; run that preflight from canonical .venv, then bootstrap/service in the family's own venv. No workaround to a failed doctor.

PM decision pending user review: the user is away; do not ask further questions. Follow N060 section 10 and build the text-only N059 section 9.2 set: 48 records, 296 queries. Keep the existing four-case smoke separate. No images or image baseline. This supersedes the pilot-only dataset plan above.

| Question | Source and version | Read raw or summary | Finding | Evidence class |
|---|---|---|---|---|
| Exact dataset and calibration specification | `git show r3-auto-retrieval-20261006:docs/note/N059-retrieval-calibration-and-evaluation.md`, branch commit `2bd53bf155fd5f6c2a58fcc109804f33848432f9`, sections 8-9 | Raw | 12/10/12/6/8 records; four phrasings per object; 24 contradictory-facet near-misses excluded from fitting; 64 absent in-domain and 16 out-of-domain negatives, half English/Vietnamese. C/H = 36/12 objects and 56/24 negatives, clustered by object. Margin rule N95 + 0.6*(P10-N95) if gap >= .05; otherwise lowest observed threshold with one-sided 95% FAR bound <= .10, stop useful-threshold claim if recall < .5. Bootstrap 2000, stability SD <= .02; leave-category-out FAR <= .15; H FAR <= .10 and recall >= .75. | source-verified (procedure itself is a proposal adopted for this comparison) |
| Statistical implementation without installs | Python 3.12 math/statistics/random standard library; installed numpy quantile source `numpy/lib/_function_base_impl.py:4268-4335` | Raw | Linear quantile convention verified; implement directly for tiny score vectors. Exact one-sided binomial limits invert the finite binomial CDF by bounded bisection, tested against n=24/56/80 zero-error closed forms and an n=2 hand example. Cluster bootstrap resamples complete object clusters and independent negative queries; seeded repeats are explicit configuration. No scipy in canonical venv, so no dependency added. | source-verified / mathematical definition |

Interpretations to record in the data README and report: category counts cannot all be split into integer quarters; use largest-remainder stratification totalling 36/12. The specified 56/24 negative split is 70/30 rather than 75/25; preserve the explicit counts. Near-miss query count and sibling list are not enumerated, so author deterministic facet contradictions and explicit sibling pairs. Object-level threshold recall requires all four phrasings accepted (conservative), with query-level recall separately. Synthetic canonical JSON is a stated simplified record schema, not a production knowledge-store import. No images. Same agent authors and measures the data: bias risk. N059's ignored-image rule does not override the PM's explicit tracked text-data instruction.

## Completion report

### Current status

`BLOCKED` for the live comparison and default recommendation. Evaluation implementation is complete for CPU review; GPU evidence is `not_run`. The PM's dataset steering is **PM decision pending user review**, recorded here because this assignment prohibits editing central status/snapshot files.

### Work completed

- Added `src/image_correction/embedding_comparison.py`: required validated evaluation configuration, frozen labels, cosine/ranking/separation, exact one-sided binomial limits, calibration/confirmation separation, clustered bootstrap, language/category diagnostics and synthetic FTS5/fusion diagnostics.
- Added `scripts/r3_e3_compare_embeddings.py`: canonical-root run freeze, same production service composition, verified role echo/unit vectors, per-batch embeddings and per-query scores, repeats/MRL/CPU-reference comparisons, latency trials, disposable TLS/bearer security, one owned child at a time, resource sampling, worker/port/VRAM teardown and fail-stop results. Titled prompt injection is evaluation-only and identity-bound to the worker; no service implementation/profile/default was edited.
- Added `scripts/r3_e3_build_dataset.py`, `evaluation-data/r3-e3-v1/{README.md,synthetic-v1.jsonl,sanity-v1.jsonl,manifest.json}`: deterministic written synthetic text, 48/296 exact counts, 36/12 object and 56/24 negative split. SHA-256 `90b5f196af31d7b3936fee33d939c245420c115b6eb50b16a9c0e4456f679695`. Dataset fixture constants are test-only; seed 0 denotes no randomized generation, not a model seed. Independent label review is pending.
- Added `configs/evaluation/r3-e3.example.yaml`, `tests/unit/test_embedding_comparison.py` and `tasks/R3_E3_EMBEDDING_COMPARISON_REPORT.md`.

### Result and evidence

All checks use canonical `.venv` read-only, disabled user site and dependency bytecode, worktree import origin, TEMP/TMP under this worktree's `.tmp/e3`, at most 2 pytest workers. No install, provider call or model load was performed. Pydantic strict aliases were additionally source-verified in installed 2.13.5 `types.py:144`, `:361`, `:623`; the CPU-reference flag refuses numeric coercion.

| Class | Check | Actual result / small retained evidence |
|---|---|---|
| unit / mock_contract | New suite before final refinements | 114 passed, `.tmp/e3/reports/pytest-allocator.txt` |
| unit / mock_contract | Final affected lifecycle/config delta | 7 passed (origin, 3 profile overlays, request/child-exit failure, allocator double), `.tmp/e3/reports/pytest-handoff.txt` |
| unit | Strict config guard delta | 17 passed, `.tmp/e3/reports/pytest-strict-bool.txt` |
| static | Ruff check on four changed Python files | Clean, `.tmp/e3/reports/ruff-check.txt` |
| static | Ruff format --check on those files | Clean, `.tmp/e3/reports/ruff-format.txt` |
| static | Configured mypy scope, once | 180 source files checked; 2 missing list annotations in new module; corrected, `.tmp/e3/reports/mypy.txt` |
| static | Focused new-module mypy after corrections and strict-bool refinement | Clean, `.tmp/e3/reports/mypy-final-module.txt`; configured scope was not rerun |
| mutation / CPU | 10 copied-source metric/config/lifecycle mutants | 10 killed, origins asserted; `.tmp/e3/reports/mutants.json`, `M1.txt` through `M10.txt` |
| operator admission | One canonical live invocation | Failed first mkdir: PermissionError `[WinError 5] Access is denied: D:\Project_github\Enhance_Diffusion_model_pipeline\runs\r3-e3`; tool exit code 1 |
| GPU live / CPU live / performance / quality review | All model-derived measurements, smoke pilot, threshold fit | not_run: canonical evidence write denied before any service or model started; no retry |
| image retrieval | Gemma text-to-image | not_run: no A4 rendered, labelled reference images; no images generated |

The final tests cover 119 distinct cases collectively (114-case baseline plus bounded deltas); no final 119-case full-file rerun is claimed. The configured-scope type result is the original failure plus a clean corrected-module check, not a fabricated clean global rerun.

### Commands actually used

Common PowerShell environment before Python: `PYTHONNOUSERSITE=1`, `PYTHONDONTWRITEBYTECODE=1`, `PYTHONPATH=D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/worktrees/r3-a2-digest-v2/src`, TEMP/TMP redirected into `<worktree>/.tmp/e3/temp`; ruff cache and mypy cache also under `.tmp/e3`. Final deltas set `HYPOTHESIS_STORAGE_DIRECTORY=<worktree>/.tmp/e3/hypothesis`. All Python below means the absolute canonical `.venv/Scripts/python.exe`.

```text
python scripts/r3_e3_build_dataset.py
python -m pytest tests/unit/test_embedding_comparison.py -o pythonpath=D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/worktrees/r3-a2-digest-v2/src -n 2 --basetemp=.tmp/e3/pytest-allocator
python -m pytest tests/unit/test_embedding_comparison.py::test_source_origin tests/unit/test_embedding_comparison.py::test_overlay_overrides_reach_validated_service_schema tests/unit/test_embedding_comparison.py::test_live_variant_request_failure_reaps_and_preserves_evidence tests/unit/test_embedding_comparison.py::test_allocator_stats_are_device_bound_and_cpu_refuses_cuda -o pythonpath=D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/worktrees/r3-a2-digest-v2/src -n 2 --basetemp=.tmp/e3/pytest-handoff
python -m pytest tests/unit/test_embedding_comparison.py::test_invalid_config_fails -o pythonpath=D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/worktrees/r3-a2-digest-v2/src -n 2 --basetemp=.tmp/e3/pytest-strict-bool
python -m ruff check src/image_correction/embedding_comparison.py scripts/r3_e3_compare_embeddings.py scripts/r3_e3_build_dataset.py tests/unit/test_embedding_comparison.py
python -m ruff format --check src/image_correction/embedding_comparison.py scripts/r3_e3_compare_embeddings.py scripts/r3_e3_build_dataset.py tests/unit/test_embedding_comparison.py
python -m mypy --cache-dir .tmp/e3/mypy
python -m mypy --cache-dir .tmp/e3/mypy --follow-imports=silent src/image_correction/embedding_comparison.py
```

There were earlier incremental CPU runs (110/113 cases), formatting repairs, a focused annotation correction check, and a 3-case overlay test that first exposed two invalid absolute lease directories and then passed after the relative-path fix. Retesting followed changed code or concrete failures; unchanged model tests and prior E2 mutants were not replayed.

One live attempt, cwd canonical checkout, canonical interpreter, this worktree's src, offline flags `HF_HUB_OFFLINE=1`, `TRANSFORMERS_OFFLINE=1`, `HF_DATASETS_OFFLINE=1`, user site/bytecode disabled:

```text
D:/Project_github/Enhance_Diffusion_model_pipeline/.venv/Scripts/python.exe D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/worktrees/r3-a2-digest-v2/scripts/r3_e3_compare_embeddings.py --root D:/Project_github/Enhance_Diffusion_model_pipeline --config .tmp/worktrees/r3-a2-digest-v2/configs/evaluation/r3-e3.example.yaml
```

Observed stdout (controlled failure): `{"status":"failed","reason_type":"PermissionError","reason":"[WinError 5] Access is denied: D:\\Project_github\\Enhance_Diffusion_model_pipeline\\runs\\r3-e3"}`. No canonical run directory, baseline/peak/after GPU sample or child process exists from this attempt. Changes made later affect only CPU review; the failed write boundary was not retried.

### Configuration audit

Schema is `ComparisonConfig` / `BackendConfig` / `CalibrationConfig` in the new module unless a production schema is named. Every evaluation value is required, documented in `configs/evaluation/r3-e3.example.yaml` (E below), and has no source default. `test_nondefault_settings_roundtrip` (O), `test_calibration_setting_override` (C), `test_invalid_config_fails` (F) and `test_every_operational_value_is_required` (R) are parametrized by the listed field. A single-value measurement invariant uses failure tests rather than a nonexistent legal alternative. Remaining inherited deployment settings come from validated unchanged service profiles and are copied into each run.

| Operational value / behavior | Validated configuration path | Validation | Example/profile | Override/failure or effect test | Literal class |
|---|---|---|---|---|---|
| Evaluation schema | schema_version | r3-e3-v1 only, required | E | R | protocol-bound |
| Source tree | source_root | exists inside root; selected package origin | E | O; test_paths_reject_escapes_and_wrong_output; test_source_origin | configurable |
| Synthetic dataset | dataset | contained path, manifest SHA and 48/296 labels | E | O; test_frozen_dataset_and_verbatim_smoke; test_manifest_corruption_is_refused | configurable |
| Dataset manifest | dataset_manifest | contained existing input; exact dataset byte hash | E | O; test_manifest_corruption_is_refused | configurable |
| Separate pilot data | sanity_dataset | contained existing input; labels/targets validated | E | O; test_frozen_dataset_and_verbatim_smoke | configurable |
| Backend families/order | backends[].family | exactly Qwen then Gemma; no substitution | E | test_backend_and_calibration_failures | configurable |
| Service profiles | backends[].profile | inside root, family match; RuntimeSettings load before spawn | E | test_paths_reject_escapes_and_wrong_output; test_overlay_overrides_reach_validated_service_schema | configurable |
| Interpreters | backends[].interpreter | contained existing input; family venv check in child | E | test_paths_reject_escapes_and_wrong_output; test_environment_is_offline_and_project_local | configurable |
| Listener ports | backends[].port | unique unprivileged range; ownership probe before spawn | E | test_backend_and_calibration_failures; test_overlay_overrides_reach_validated_service_schema (18093/18094) | configurable |
| Ranking cutoffs | k_values | positive, sorted, unique | E [1,3,5,10,20] | O; F; test_metrics_against_hand_computed_values | configurable |
| Query budget | query_limit | positive; full frozen set must fit before evaluation | E 296 | O; R; dataset count test | configurable |
| Embedding request size | batch_size | positive; <= selected profile capacity | E 8 | O; F; test_embedding_batches_consume_config_and_persist_raw (2) | configurable |
| Concurrent callers | concurrency | 2..4; <= service capacity | E 2 | O; F; test_latency_consumes_config_with_labelled_request_double (3) | configurable |
| Gemma arms | gemma_arms | baseline then titled required | E | F (reversed arms) | protocol-bound |
| Text-form grid | text_forms | canonical JSON then prose required | E | F; test_frozen_dataset_and_verbatim_smoke | protocol-bound |
| Qwen candidate instruction | qwen_candidate_instruction | nonempty; selected only in candidate overlay | E | O; test_overlay_overrides_reach_validated_service_schema | configurable |
| Repeat uncertainty | embedding_passes | exactly 2 under N060 | E | F (1 refused) | protocol-bound |
| CPU float32 reference | gemma_cpu_float32_reference | StrictBool true required; 1/false refused | E | F; test_allocator_stats_are_device_bound_and_cpu_refuses_cuda | protocol-bound |
| Offline MRL widths | gemma_mrl_dimensions | 512/256 native-prefix analyses, no model rerun | E | F (128 refused); cosine hand-computation test | artifact-bound |
| Discarded warmups | warmup_count | nonnegative; no warm pool implied | E 1 | O; test_latency_consumes_config_with_labelled_request_double (2) | configurable |
| Latency repeat count | latency_repetitions | positive | E 6 | O; test_latency_consumes_config_with_labelled_request_double (2) | configurable |
| Latency request batch sizes | latency_batch_sizes | positive unique; service capacity checked | E [1,8,32] | O; F; test_latency_consumes_config_with_labelled_request_double [1,2] | configurable |
| Readiness deadline | startup_seconds | finite positive; poll fits | E 180 | O; F; R | configurable |
| HTTP and barrier deadline | request_seconds | finite positive; lease/sample fit | E 600 | O; F; request grammar/latency doubles | configurable |
| Stop/reap/resource-return deadline | shutdown_seconds | finite positive; poll fits | E 45 | O; test_reaper_forces_only_owned_tree (7) | configurable |
| Readiness/stop polling | poll_seconds | finite positive, within startup/shutdown | E .25 | O; F | configurable |
| nvidia-smi subprocess timeout | resource_probe_seconds | finite positive; both probes bounded | E 5 | O; R | configurable |
| Board/RSS sampling interval | sample_seconds | finite positive, <= request deadline | E .5 | O; F (NaN); R | configurable |
| Inter-backend cooldown | cooldown_seconds | finite >=300 s; no overlap | E 300 | O 301; F 299; M7 | configurable |
| GPU lease wait | lease_seconds | finite positive < request deadline; production lease schema | E 30 | O; F; profile-overlay effect test 5 s; M9 | configurable |
| Baseline board admission | baseline_max_mib | nonnegative; reject existing compute processes | E 512 | O; R; resource baseline labelled double | configurable |
| VRAM return tolerance | return_tolerance_mib | nonnegative; compare same boards to baseline | E 64 | O; R; live-variant labelled resource double | configurable |
| Vector unit tolerance | unit_norm_tolerance | finite 0..1 exclusive | E 1e-5 | O; test_request_grammar_role_echo_and_vector_checks | configurable |
| Evidence parent | output_parent | inside canonical runs/r3-e3, new UTC directory only | E | O; test_paths_reject_escapes_and_wrong_output; actual denied live mkdir | configurable |
| Temp parent | temp_parent | contained .tmp path, owned named trees | E | O; test_paths_reject_escapes_and_wrong_output; environment test | configurable |
| Negative quantile | calibration.negative_quantile | finite fraction | E .95 | C; threshold margin test | configurable |
| Positive quantile | calibration.positive_quantile | finite fraction | E .10 | C; threshold margin test | configurable |
| Clean separation gap | calibration.clean_gap | finite >=0 | E .05 | C; clean/weak threshold branches | configurable |
| Placement within gap | calibration.gap_fraction | finite fraction | E .60 | C; threshold effect .80 => .68 | configurable |
| One-sided confidence alpha | calibration.alpha | finite fraction | E .05 | C; test_backend_and_calibration_failures; exact-bound hand tests; M3 | configurable |
| Weak-fit FAR upper ceiling | calibration.max_far_upper | finite fraction | E .10 | C; inclusive ties test; M5 | configurable |
| Minimum useful recall | calibration.minimum_useful_recall | finite fraction | E .50 | C; all-tied not-useful test | configurable |
| Cluster bootstrap count | calibration.bootstrap_repetitions | positive | E 2000 | C; confirmation/bootstrap effect 8 repetitions | configurable |
| Bootstrap seed | calibration.bootstrap_seed | strict nonnegative integer | E 160 | C; cluster/paired bootstrap test | configurable |
| Bootstrap lower quantile | calibration.bootstrap_low | finite fraction below high | E .05 | C; interval cross-field failure | configurable |
| Bootstrap upper quantile | calibration.bootstrap_high | finite fraction above low | E .95 | C; interval cross-field failure | configurable |
| Bootstrap stability cap | calibration.maximum_threshold_sd | finite positive | E .02 | C; deterministic stability test; M6 | configurable |
| Leave-category-out FAR ceiling | calibration.category_max_far | finite fraction | E .15 | C; confirmation/category diagnostics test | configurable |
| Confirmation FAR ceiling | calibration.confirmation_max_far | finite fraction | E .10 | C; hostile held-out counts rejected | configurable |
| Confirmation object recall floor | calibration.confirmation_min_recall | finite fraction | E .75 | C; hostile H test; clustered object-count test | configurable |
| Language-gap warning | calibration.language_gap_warning | finite positive; diagnostic only | E .05 | C; source consumption in calibrate, no automatic offset | configurable |
| Loopback/TLS test mode | RuntimeSettings.loopback_test_security; listener fields | typed owned .tmp credential root; loopback IP/service TLS/key, no proxy/remote bind | ephemeral overlay only | test_overlay_overrides_reach_validated_service_schema; mock HTTP role test | safety-bound |
| No acquisition/cloud calls | RuntimeSettings.model_setup; process offline flags | allow_network/download false, token path null; no redirect/proxy client | ephemeral overlay only | overlay schema test; environment test | safety-bound |
| Artifact/model/dtype/budgets/attention | existing knowledge.embedding profile fields | unchanged production family/artifact/resource contract; recorded raw profile and identity | unchanged selected service profiles | overlay schema test; E2 evidence reused, no model reload test repeated | configurable |
| Lease directory | knowledge.embedding.gpu_sharing.lease_directory | relative .tmp path; owned run, no host-service-set substitution | ephemeral overlay only | real RuntimeSettings overlay tests; M9 | configurable |
| Cache/temp roots | knowledge.embedding.cache_path/temp_path; paths.temp_root/cache_root/output_root | resolved canonical containment; cache/temp under owned scratch | ephemeral overlay only | overlay schema test; environment path test | configurable |
| Prompt ownership / titled grammar | evaluation arm; verified prompt-loader record | prefix derived from verified Document template; worker/info share same record; no double prefix | E arms + runtime identity | request grammar double; source-verified E2 composition; live not_run | protocol-bound |
| CPU precision/topology reference | reference flag -> existing device_ids/dtype/gpu_sharing | cpu/float32/no lease; CUDA hidden with -1 and availability asserted | explicit E protocol + CPU overlay | overlay CPU test; allocator CPU-refusal double | protocol-bound |
| Worker/load/unload policy | existing worker_count/device_ids/idle_timeout_seconds/unload_when_idle | single CUDA0 worker; reject unsupported topology/warm residency; preserve queue-drain unload | unchanged selected profiles | overlay tests; owned-process success/failure doubles; final lifecycle failure test | safety-bound |
| Retry/lifecycle evidence | fixed fail-stop evaluation protocol | no retry; nonzero/forced exit, sampler error, leftover port/VRAM/worker prevent measured outcome | documented CLI/report | owned-process/reaper/live-variant doubles; M10 | safety-bound |

Profile-field source validation is CPU contract evidence, not GPU readiness. Hardware-specific sampler/deadline/resource rows cannot be advertised as live-tested. Resource admission and path constraints are fully implemented; live observations remain blocked. No new backend/service is introduced; geometry/steps/guidance/image generation/model downloads/index construction are not applicable to this text-only evaluation task.

Retained literals classified exhaustively by category: report schemas/filenames, closed label/role/family names, HTTP route/header/status, canonical JSON serialization, FTS grammar/reciprocal rank, raw cosine and nDCG@10/quantile definitions, 1%/5% FAR diagnostic points and two-pass/grid rules are **protocol-bound**. Approved model/revision and native/MRL widths are **artifact-bound** (existing profiles/family contract). Venv isolation, offline/token/proxy exclusion, single selected GPU worker, required unload, no overwrite, bounded process reap, CP bisection's 80 iterations, confidence-cache cap 1024, cosine [-1,1] clamp and 30-second CLI cooldown-progress slices are **safety-bound** (numeric convergence/resource/liveness bounds, not deployment defaults). Every operational scalar is **configurable** and explicit in E or a validated unchanged service profile. Authored data, synthetic fixture descriptions/labels/splits/seed and all test-double constants are **test-only**. No unclassified retained literal or known ignored field remains. **defect:** none found in the final CPU self-review; live execution is unverified, and missing live acceptance is not hidden by this classification.

### Targeted mutants

Each copied-source child used absolute canonical Python, disabled user site/bytecode, its own PYTHONPATH, forward-slash `-o pythonpath=<copy>/src`, `test_source_origin`, `-n 0 -x -q`, and basetemp under `.tmp/e3/mutants/<id>`. M9/M10 also select a copied script via the test-only E3_RUNNER_PATH fixture; no tracked source is mutated.

| Mutant | Changed behavior | Killing test | Result |
|---|---|---|---|
| M1 | Remove relevant-set denominator from recall | hand-computed metric test | killed |
| M2 | Offset reciprocal rank denominator | hand-computed metric test | killed |
| M3 | Reverse binomial CDF inversion | exact-bound test | killed |
| M4 | Use P10 directly instead of margin point | threshold margin test | killed |
| M5 | Use strict > instead of inclusive >= at weak-fit threshold | inclusive ties test | killed |
| M6 | Admit near-misses to threshold fitting | excluded-near/confirmation stability test | killed |
| M7 | Remove 300-second cooldown floor | invalid config test | killed |
| M8 | Ignore extra fields | invalid config test | killed |
| M9 | Return absolute lease directory (fixed CPU finding) | actual profile-schema overlay test | killed |
| M10 | Ignore failed child exit despite healthy final snapshot | live-variant labelled exit double; DID NOT RAISE proves false-success mutant | killed |

Old E2 mutants and M1-M8 replays after annotation-only/strict-boolean changes are not_run: their targeted lines/behaviors were unchanged. No broad mutation sweep or old-model requalification ran.

### Self-review, risks and lessons

Reviewed metric formulas/ties/denominators, object split and held-out leakage, dataset hash/counts/labels, strict types and every configured consumer, protocol/prompt ownership, import/environment containment, dummy-only credential path, offline client policy, failure/teardown/exit semantics and traceable evidence. No review by another agent or human is claimed. Separate operator/reviewer acceptance is still required.

Lessons for the PM (central LESSONS_LEARNED.md intentionally not edited): profile-overlay string syntax is part of the contract; a contained absolute lease path is still rejected by GPUSharingSettings, so validate the real profile schema before live launch. Type-empty lists explicitly before the single configured-scope check. A closed healthy-looking lifecycle snapshot does not override a nonzero process exit; the test and M10 prove the failure class.

Remaining limits: canonical output permissions; unmeasured GPU/CPU live and performance; absent rendered images; no approved warm pool (steady-state warm latency not_run); synthetic/agent-authored labels and ordered split bias; simplified JSON record schema; no real-corpus/visual/Linux/H200/multi-GPU qualification. Threshold values in E are adopted proposals, not a measured band or a default switch.

## Handoff

- **Current status:** BLOCKED for live comparison; CPU tooling ready for review, NOT READY for a backend/default decision.
- **What was already done:** research tables recorded before code (N059/N060 reused); deterministic 48/296 text dataset plus separate pilot; comparison/config/tests/report; clean lint and focused corrected-module types; bounded CPU checks and 10 killed mutants; one denied canonical first-write attempt, no live services started.
- **What the next agent must do:** review labels and tooling, then run from an execution context authorized to write canonical runs/r3-e3 and owned canonical scratch. Use the frozen branch/source, read-only family venvs, offline loopback/dummy TLS, one model at a time, cooldown and teardown gates. Replace not_run report cells only with actual evidence; the user decides a default switch.
- **What must not be repeated:** E1 archaeology, E2 implementation/reviews/downloads/parity, old mutants, full worktree suite, or the denied canonical write in this restricted session. Do not create substitute live evidence in the worktree, render A4 images, inspect real credentials, install packages, alter service defaults/indexes or push.
- **Git and cleanup:** final actual outcomes appended below after the authorized Git attempt and owned scratch removal.

### Configuration impact addendum before final path-resolution fix

The final source sweep (`config.py:5713-5735`, `knowledge_runtime.py:209`, B3 overlay at `b3_cluster_smoke.py:1333-1341`) verifies that managed embedding caches must resolve under .cache, while temps must resolve under .tmp. Add required validated `cache_parent` to ComparisonConfig and E; give each owned run a unique cache tree there and remove it with the owned scratch reaper. Test the real resolve_runtime_settings path boundary, not only RuntimeSettings's string schema. This supersedes the earlier proposal to put a managed cache inside the credential scratch root. No canonical live retry is authorized or attempted.

### Final CPU path and cooldown audit amendment

This amendment supersedes earlier cache-placement wording and the 119-case count. Collective coverage is **122 distinct cases**, from the 114-case baseline plus bounded changed/new-case deltas; no final 122-case rerun is claimed. Final added checks: 8 passed in `.tmp/e3/reports/pytest-cache-resolution.txt` (real `resolve_runtime_settings`, cache override/required field, path escape and lifecycle doubles); 1 passed in `pytest-worker-origin.txt` (every worker now also asserts source during module collection); 1 passed in `pytest-cooldown.txt` (simulated clock, non-default 301 seconds). Final focused module mypy is clean in `mypy-final-module.txt`. Final ruff check/format checks are clean. No GPU admission retry occurred.

| Operational value / behavior | Validated configuration path | Validation | Example/profile | Override/failure or effect test | Literal class |
|---|---|---|---|---|---|
| Managed cache parent | ComparisonConfig.cache_parent | required, resolved under canonical .cache, unique owned run tree; production resolver verifies the managed cache area | E `.cache/e3` | O/R cache_parent; test_paths_reject_escapes_and_wrong_output; test_overlay_overrides_reach_validated_service_schema `.cache/custom-evaluation` reaches resolved component path | configurable |
| Owned cache/temp children | existing knowledge.embedding.cache_path/temp_path | cache under cache_parent/.cache; temp under owned .tmp credential root; both owned and removed after workers stop | ephemeral overlay only | test_overlay_overrides_reach_validated_service_schema now uses the real path resolver, not only schema parsing | configurable |
| Cooldown per GPU arm | cooldown_seconds | N060 section 10.7 interpreted conservatively as between each GPU-run instance: three intervals for four GPU arms, 300 seconds each in E | E and run start/end markers | test_cooldown_consumes_override_without_real_sleep observes 301 seconds and capped progress slices; prior M7 retains the floor test | configurable |

The actual cache is never put under .tmp; Python/HF/Torch offline environment scratch caches and managed model cache are distinct, owned locations. Extra mutation of the final cache-directory consumer and cooldown helper is not_run: the 10-mutant ceiling is exhausted; real path-resolution and simulated-clock regressions directly cover these changes. Replaying old metrics/config mutants is not_run because their targets are unchanged.

Additional lesson for the PM: validate both the profile string schema and `resolve_runtime_settings` before live work; lexical containment alone does not establish the correct approved directory class for a managed component. No central lesson/status/plan document was edited.

### Final Git and cleanup outcomes

- Actual branch `r3-a2-digest-v2-20261007`, HEAD remains `5087f5a`. `git var GIT_AUTHOR_IDENT` and `git var GIT_COMMITTER_IDENT` both matched configured user `duongve13112002 <71595470+duongve13112002@users.noreply.github.com>`; no agent identity or attribution trailer was used.
- Authorized `git add --` of the 11 intended files failed: `fatal: Unable to create D:/Project_github/Enhance_Diffusion_model_pipeline/.git/worktrees/r3-a2-digest-v2/index.lock: Permission denied`. No commit was attempted after the failed index write; all changes remain unstaged. No push was attempted. Proposed English commit message for the next authorized operator: `Add synthetic embedding comparison and lifecycle evidence harness`.
- Automatic command review rejected the owned scratch-removal command as `blocked by policy`; no detailed reason was returned. No alternative deletion method or escalation was attempted. **0 bytes reclaimed; 241,577,279 bytes retained** in `.tmp/e3` (2,042 files, including 61,266 bytes of small reports). All listed trees are this task's own copied-source mutants, type/lint caches and pytest/temp roots. They remain because deletion is disallowed in this session. No operator model/server/subprocess was launched by the live attempt; pytest invocations completed. No models, venvs, real credentials or existing run evidence were touched by cleanup.
- Retained scratch names for an authorized cleanup later: `mutants`, `mypy`, `ruff`, `temp`, all this task's named `pytest*` roots, `run_mutants.py` and `run_delta_mutants.py`; keep the small cited `reports/`. Check containment and reject links/junctions before any recursive deletion. Do not delete other tasks' trees or any canonical evidence.
- **Current status:** BLOCKED / NOT READY for model/default selection; local implementation and task records ready for scoped review.
- **What was already done:** complete safe local work, source-backed research, tracked synthetic text data, explicit configuration/audit, bounded CPU/static checks and 10 killed mutants; live and Git failures preserved truthfully.
- **What the next agent must do:** use a context with canonical evidence/index write permission, review the code/data, commit the intended delta, run the comparison with the documented gates, and update the measured report. Coordinate cleanup of this owned scratch in a context that permits deletion.
- **What must not be repeated:** no live retry, Git retry or cleanup bypass in this restricted session; no E1/E2 repetition, package install, image rendering, real-credential access, default/index change or push.

## E3 fix: canonical configuration admission (2026-10-08)

### Brief and plan

PM observed `ConfigurationError` caused by `ProjectPathError` before model loading in canonical `runs/r3-e3/20261007T204758.079736Z`; the PM reports clean teardown and returned VRAM. This is PM evidence, not a live observation by this fix agent. Fix all harness service-profile consumers, preserve byte-identical evidence and SHA-256, remove the ignored configuration copy after the owned child stops, and expose only the controlled configuration message and cause class. Add real-loader regression coverage, run focused CPU checks and three targeted mutants. No live/model/network/GPU calls or commit/push are authorized in this fix.

### Research evidence (before code)

| Question | Source and version | Read | Finding | Evidence class |
|---|---|---|---|---|
| Which file paths may the production loader consume? | `config.py:6005-6028` at `682278a` | Raw | `load_runtime_settings` requires an existing file under root/configs; it reads YAML but neither credential. Path errors become controlled `ConfigurationError("configuration could not be loaded")` with a chained cause. Validation errors also have a controlled message; never print the cause payload. | source-verified |
| Which harness consumers need one admitted profile? | `scripts/r3_e3_compare_embeddings.py:477-479,685-710`; `embedding_comparison.py:135-150` at `682278a` | Raw | Parent loader, doctor, child loader and embedding-bootstrap all need the same canonical configs file. Existing base-profile resolution lacked the approved-directory check. Comparison configuration itself is parsed separately and may remain a worktree input. | source-verified |
| Is the proposed live file ignored? | canonical `.gitignore:17`; read-only `git -c safe.directory=D:/Project_github/Enhance_Diffusion_model_pipeline -C D:/Project_github/Enhance_Diffusion_model_pipeline check-ignore --no-index configs/evaluation/r3-e3-test.local.yaml` | Raw / command | The command returns that ignored path (exit 0). A command-local safe.directory override avoids changing Git configuration. | source-verified / experiment |
| How to serialize exact bytes and guarantee scoped cleanup? | installed PyYAML 6.0.3 `yaml/__init__.py:263-269`; Python 3.12.10 `pathlib.py:1033-1051,1336`, `contextlib.py:125,272`; project `b3_cluster_smoke.py:729-753` | Raw | safe_dump returns text; explicitly encode UTF-8 and write both files in exclusive binary mode, avoiding Windows newline conversion. Context-manager exit runs after child context exit on success and failure. Existing no_links and file identity checks support containment and owned-file deletion. | source-verified |
| Why did prior coverage miss it? | `tests/unit/test_embedding_comparison.py:594,728-785` at `682278a` | Raw | Lifecycle test replaced the production loader; schema test called model validation/resolution directly. Neither exercised configuration-file admission. Metrics and N060/E2 research are reused unchanged. | source-verified |

### Configuration impact (completed before runtime edits)

Schema: existing `BackendConfig.profile` / `ComparisonConfig.resolve_paths` in `embedding_comparison.py`, production `RuntimeSettings` / `load_runtime_settings` in `config.py` (unchanged). Example `configs/evaluation/r3-e3.example.yaml` must name canonical `configs/services` profiles. Temporary derived profiles use `configs/evaluation/r3-e3-<run-id>-<variant>.local.yaml`, an ignored protocol filename; evidence remains `<run>/<variant>/profile.yaml` plus `profile-sha256.json`. Canonical containment, approved directory, no links and exclusive creation are safety invariants; exact filenames and digest schema are protocol-bound. Profile removal occurs after child teardown on every exit. Controlled error diagnostics are protocol-bound. No new configurable scalar/default or model/provider/device/dtype/resource/concurrency/inference/timeout/retry/cache setting; those existing profiles and evaluation fields remain unchanged. Images/geometry/rendering remain not applicable. Test roots, doubles and synthetic values are test-only. Central task/docs files stay untouched by explicit assignment.

Implementation sequence: strengthen base-profile path admission and example paths; create a scoped ignored overlay shared by all consumers with immutable evidence bytes/hash; replace generic configuration refusal with safe diagnostics; cover real admission, consumer routing, teardown, early failure and diagnostics; run focused verification and three mutants; append audit, command and handoff below.

Pre-final implementation sweep found that the canonical Qwen example exists but the canonical Gemma example does not (`Test-Path` on those two explicitly named configs files only). Therefore use the PM's expressly allowed **copy base profiles the same way** option: select the worktree profiles explicitly in E; permit base inputs only within canonical configs or the selected source's configs; stage their exact bytes in ignored canonical configs/evaluation files before overlay reads. Preserve base evidence under `<variant>/base/` and remove both staged files after child teardown. This supersedes the earlier plan to depend on both canonical example files. There is no missing-file fallback and no copy into tracked canonical services/configs. Model/default/provider settings remain unchanged.

### Completion report and consumer sweep

Changed `embedding_comparison.py`, `r3_e3_compare_embeddings.py`, E and the focused test module. Base profile inputs are validated inside canonical or selected-source configs and copied explicitly to ignored canonical configs/evaluation files. The overlay is written there too. Both files are exclusively created, retain exact binary evidence and SHA-256, and are removed by the outer ExitStack after the child reaper and resource/scratch cleanup, including early failures. A changed file identity is retained with a failure rather than deleting another owner's file. No production config loader or service implementation was changed.

Final sweep of `scripts/r3_e3_compare_embeddings.py`: `run_variant` stages base bytes at lines 748-756, passes that canonical file to `overlay`, stages the overlay at line 758, and passes that one path to `load_runtime_settings` (759), doctor (761), and the child's `--profile`. Child `load_runtime_settings` (536) and embedding-bootstrap (539) consume that same argument. No other harness runtime-loader/doctor/bootstrap call exists. The run-level evaluation YAML parser remains a separate worktree input and never goes to `load_runtime_settings`. Both base and overlay evidence copies under runs are evidence only. The tracked real-loader test asserts canonical parent directory, identical doctor/child arguments and both files surviving until teardown.

`failure_reason` now supplies the controlled ConfigurationError message and cause **class** in variant `failure.json`, run `result.json` and CLI output. Real path, YAML and Pydantic validation failures are covered; cause messages, tracebacks and raw payloads are excluded from this diagnostic. Existing non-configuration refusal behavior is retained.

Expanded changed-file mypy exposed 15 pre-existing script/test typing errors outside the earlier configured src scope. Added explicit collection annotations and schema-supported listener casts; composition requires the enabled embedding API (`embedding_server.py:520-525`, `ManagedEmbeddingApiSettings` in `config.py:3754-3838`). No listener setting/default changed. One explicit `import-untyped` exception covers the installed untyped psutil module; no stub package was installed and no other mypy error is ignored. A device tuple assertion and a TLS test narrowing check reflect already validated service contracts. The identity-change test's initial mock patched the module after the helper had imported its function; corrected it to patch before entry with mutable labelled identity state. This was a test defect, not live evidence.

### Configuration audit

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Override/failure or effect test | Literal class |
|---|---|---|---|---|---|
| Base backend profile inputs | `BackendConfig.profile`, `ComparisonConfig.resolve_paths` | required existing, resolved containment; canonical configs or selected source/configs only | E explicitly selects both worktree service profiles | `test_paths_reject_escapes_and_wrong_output`: custom canonical and selected-source paths accepted; other contained paths and escapes rejected | configurable |
| Base/overlay staging directory policy | canonical `configs/evaluation` | canonical approved configs; no links/junctions; exclusive creation; canonical ignore rule checked read-only | ignored copies of the selected profiles; no tracked canonical profile edit | `test_live_variant_request_failure_reaps_and_preserves_evidence`: canonical-shaped root and actual loader; `test_variant_profile_collision_preserves_existing_file` | safety-bound |
| Base/overlay staging filenames | derived `r3-e3-<run>-<variant>[-base].local.yaml` | run/variant identity produces unique ignored filenames; canonical path recorded in each manifest | ignored canonical configs/evaluation copies | lifecycle and exact-byte tests verify generated paths/manifests and both file lifetimes | protocol-bound |
| Exact byte evidence and SHA-256 | `<variant>/base/profile.yaml`, `<variant>/profile.yaml`, sibling `profile-sha256.json` | exclusive binary writes; base bytes unchanged, overlay serialized once; manifest records canonical config path and digest | run evidence schema only | `test_variant_profile_exact_bytes_and_cleanup`; lifecycle test compares base bytes/digest and overlay digest; no CRLF conversion | protocol-bound |
| Teardown/removal ownership | staged profiles scoped by outer ExitStack | delete after owned child reap and scratch cleanup, also on doctor/config/request/child-exit failure; identity/link check before unlink | existing shutdown/sampling bounds retained | lifecycle test has success plus four failure modes; `test_variant_profile_evidence_failure_removes_config`; `test_variant_profile_changed_identity_is_retained`; M2 | safety-bound |
| All runtime-loader, doctor and child profile arguments | canonical staged overlay path | one common path; production loader is exercised without mocking; byte evidence is never passed as a config | existing CLI protocol and profile schema | lifecycle test validates doctor and child command paths with the actual loader; historical regression and M1 | safety-bound |
| Controlled configuration failure diagnostics | `reason_type`, `reason`, `cause_type` in CLI/variant/run reports | actual ConfigurationError message; class-only cause, None when absent; no raw cause payload | failure report schema only | `test_configuration_error_cli_reports_controlled_reason_and_cause` path/YAML/schema cases; lifecycle configuration failure; M3 | protocol-bound |
| Existing listener/device and evaluation values | existing `ManagedEmbeddingApiSettings`, embedding device tuple and `ComparisonConfig` | annotation/narrowing only; existing required fields/bounds/defaults untouched | unchanged service/evaluation values | `test_overlay_overrides_reach_validated_service_schema`, `test_latency_consumes_config_with_labelled_request_double`, allocator double | configurable (reused; no new value) |

Every runtime literal added here is covered by the rows: config containment, exclusive binary modes, no-links/identity checks and teardown are safety-bound; YAML encoding, SHA-256, base/evidence filenames and diagnostic keys/messages are protocol-bound; paths remain configurable through explicit profile/source/output inputs with no fallback. No artifact-bound identity was changed. All fixture names, dummy process/HTTP/VRAM values and replacement identities are test-only. No known unclassified literal, ignored field, hidden deployment default or remaining CPU defect; live acceptance remains not_run.

### Verification evidence

All commands below use read-only `D:/Project_github/Enhance_Diffusion_model_pipeline/.venv/Scripts/python.exe`, `PYTHONNOUSERSITE=1`, `PYTHONDONTWRITEBYTECODE=1`, and forward-slash `PYTHONPATH=D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/worktrees/r3-a2-digest-v2/src`. TEMP/TMP are `<worktree>/.tmp/e3fix/temp`; ruff/mypy caches are under `.tmp/e3fix`. Every pytest worker checks package and comparison-module origins during collection, with `test_source_origin` included. Results are **unit / mock_contract**, never model inference.

```powershell
# Run from this worktree; environment as described above.
& D:/Project_github/Enhance_Diffusion_model_pipeline/.venv/Scripts/python.exe -m pytest tests/unit/test_embedding_comparison.py -k 'source_origin or paths_reject or live_variant or variant_profile or configuration_error_cli or overlay_overrides or allocator_stats or latency or confirmation_is_never' -o pythonpath=D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/worktrees/r3-a2-digest-v2/src -n 2 --basetemp=.tmp/e3fix/p4 -q
& D:/Project_github/Enhance_Diffusion_model_pipeline/.venv/Scripts/python.exe -m ruff check scripts/r3_e3_compare_embeddings.py src/image_correction/embedding_comparison.py tests/unit/test_embedding_comparison.py
& D:/Project_github/Enhance_Diffusion_model_pipeline/.venv/Scripts/python.exe -m ruff format --check scripts/r3_e3_compare_embeddings.py src/image_correction/embedding_comparison.py tests/unit/test_embedding_comparison.py
& D:/Project_github/Enhance_Diffusion_model_pipeline/.venv/Scripts/python.exe -m mypy --cache-dir .tmp/e3fix/mypy scripts/r3_e3_compare_embeddings.py src/image_correction/embedding_comparison.py tests/unit/test_embedding_comparison.py
```

Final results: **25 passed** in 4.30 s; ruff **All checks passed**; format **3 files already formatted**; mypy **Success: no issues found in 3 source files**. Logs: `.tmp/e3fix/reports/pytest-final.txt`, `ruff.txt`, `format.txt`, `mypy-final.txt`. Earlier lint/type/test failures were corrected; only the final results establish readiness. The configured full-src mypy scope and unrelated tests are not_run for this fix because the request specifies changed files and focused tests.

| Targeted mutant / regression | Changed behavior | Killing test and final result |
|---|---|---|
| Historical `6caec10` regression (separate from mutant count) | exact old comparison script selected through E3_RUNNER_PATH; current tracked test retained | real-loader lifecycle `[request]` fails with `ConfigurationError: configuration could not be loaded`, source-origin case passes |
| M1-routing | hand run evidence path to loader instead of canonical overlay | real-loader lifecycle `[request]`: killed |
| M2-cleanup | omit unlink of owned profile | exact byte/cleanup `[False]`: killed |
| M3-diagnostic | mask controlled config message as evaluation refused | CLI controlled reason/cause `[path]`: killed |

Exactly three distinct targeted mutants; final reports `.tmp/e3fix/reports/M1-routing-final.txt`, `M2-cleanup-final.txt`, `M3-diagnostic-final.txt`, `regression-6caec10-final.txt`, and `mutants.json`. Each ran only its named case plus `test_source_origin`, `-n 0`, the same forward-slash `-o pythonpath`, and an isolated basetemp under `.tmp/e3fix/<id>-final/p`; each returns 1 with **1 failed, 1 passed**. The initial three instances were repeated only because base staging and regression assertions changed after discovering the absent canonical Gemma profile. No extra distinct mutant or prior metric mutant was run. GPU/CPU model live, doctor/bootstrap live, providers, network, Linux/H200 and performance/quality are **not_run**. No server or model child was started in this fix.

### Exact next live command for the PM (not executed by this fix)

Run only in the PM's canonical-write context after reviewing this delta. The same invocation consumes the worktree E; base files are now staged explicitly under canonical configs. The harness asserts worktree import origins, creates fresh UTC evidence, uses each backend's read-only venv, generated loopback credentials, fail-stop ownership and the configured 300-second cooldown. Preserve the previous failed run; do not reuse its directory. This command does not authorize a default switch.

```powershell
Set-Location D:/Project_github/Enhance_Diffusion_model_pipeline
$env:PYTHONNOUSERSITE = '1'
$env:PYTHONDONTWRITEBYTECODE = '1'
$env:PYTHONPATH = 'D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/worktrees/r3-a2-digest-v2/src'
$env:HF_HUB_OFFLINE = '1'
$env:TRANSFORMERS_OFFLINE = '1'
$env:HF_DATASETS_OFFLINE = '1'
$env:TEMP = 'D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/e3-operator/temp'
$env:TMP = $env:TEMP
$env:PIP_CACHE_DIR = 'D:/Project_github/Enhance_Diffusion_model_pipeline/.cache/pip'
New-Item -ItemType Directory -Path $env:TEMP -Force | Out-Null
& D:/Project_github/Enhance_Diffusion_model_pipeline/.venv/Scripts/python.exe D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/worktrees/r3-a2-digest-v2/scripts/r3_e3_compare_embeddings.py --root D:/Project_github/Enhance_Diffusion_model_pipeline --config .tmp/worktrees/r3-a2-digest-v2/configs/evaluation/r3-e3.example.yaml
```

### Handoff

- **Current status:** REVIEWING; CPU fix checks pass, live comparison and backend/default recommendation remain unmeasured.
- **What was already done:** root/configs admission corrected for base and overlay profiles; exact evidence/hash and post-child cleanup; safe diagnostics; real-loader regression against 6caec10; 25 focused CPU cases and three killed mutants; lint/format/changed-file typing clean. Branch remains `r3-a2-digest-v2-20261007`, HEAD `682278a`; five intended files modified, unstaged. No commit or push attempted.
- **What the next agent must do:** review this delta (the earlier Gemini READY review predates it), run the exact command above from a canonical-write context, inspect both base/overlay profile evidence and hashes, config-file deletion plus child/port/VRAM closure, and update measured results only with actual evidence. Stop at a failure and retain it; the user decides any switch.
- **What must not be repeated:** no live/model/GPU/network call in this restricted fix session; no E1/E2 research or metric-mutant replays, model/venv change, image render, credential inspection, modification of the PM's failed run or central docs, commit or push.
- **Lessons learned:** validate the actual loader's file admission as well as the profile schema. A mock replacing that boundary conceals deployment refusal. Canonical artifact roots and selected worktree profile sources are distinct; explicitly stage the selected config instead of assuming canonical copies exist. PM may add this lesson centrally; this agent did not edit central documents.

### Final fix cleanup and Git outcome

Automatic approval review rejected the native PowerShell removal of this fix's own `.tmp/e3fix` scratch as **blocked by policy**, with no detailed reason. No alternate deletion method or escalation was attempted. Read-only enumeration verified containment, refused links/junctions and would refuse a credential tree without opening it. **0 bytes reclaimed; 181,952,973 bytes left in 391 files**, including **85,728 bytes of small reports**. The retained trees are mypy/ruff caches, pytest fixture roots, copied historical/mutant scripts and test-only generated profiles; no live credentials or service processes were created. The previous task's `.tmp/e3` scratch was not touched. An authorized operator can keep `reports/` and remove only this fix's remaining owned trees after checking links/containment; never remove canonical runs evidence.

Final `git diff --check` passed. Exactly the five scoped files above are modified and unstaged; branch/HEAD unchanged, no commit or push. No canonical configs/runs write was attempted, and no model/venv, real credential, existing run or central document was modified. All pytest/type/lint subprocesses completed. **Current status:** REVIEWING, CPU fix ready; **What was already done:** final source/consumer sweep and checks recorded; **What the next agent must do:** PM delta review and canonical live command above; **What must not be repeated:** cleanup retry/bypass or live execution in this restricted session.

## E3 fix 2: real child construction and safe failure evidence (2026-10-08)

### Brief, research evidence and plan (before code)

Starting branch `r3-a2-digest-v2-20261007`, HEAD `84b921b`, clean worktree. Read the PM's immutable run `runs/r3-e3/20261007T211806.540521Z` (server.log, command.json, failure.json, cleanup.json and result.json only). Bootstrap reports ok/model_loaded false; child reports TypeError/evaluation refused; child environment is absent. Parent cleanup shows exit 2, no descendants, port free, returned VRAM. The original error and the final resource/lifecycle gate are distinct failures. No live retry or canonical write is authorized here.

| Question | Source and version | Read | Finding | Evidence class |
|---|---|---|---|---|
| Root cause of TypeError before environment evidence? | `r3_e3_compare_embeddings.py:558-576`, `service_boundary.py:83-91`, `embedding_server.py:599-616` at `84b921b` | Raw | Harness supplies proxy_headers explicitly and through real InboundSecurity.uvicorn_kwargs. Python rejects duplicate keywords before entering Config. Production runner has one transport owner. All three families/precision arms share the harness call. | source-verified; historical regression to follow |
| Config constructor in both family venvs? | installed uvicorn 0.52.4 `config.py:192-263` in canonical .venv and .venv-embedding-gemma2 | Raw | Both constructors accept these keywords; the duplicate call-site argument is the defect. Constructing Config/Server alone does not bind; tests replace Server.serve and CUDA/credentials/artifact verification with labelled doubles, never Config. | source-verified |
| What must remain real in regression? | `config.py:6005-6106`, `cli.py:579-599,871-903`, `embedding_server.py:506-578`, `host_service_set.py:160-175`, `embedding_gemma2_artifacts.py:92-99,188-214` | Raw | Real loader, family interpreter gate, host-service gate, runtime settings assembly, real compose function and real security kwargs/Config. Bootstrap-equivalent checks can validate explicit offline/no-download settings and selected family with a labelled artifact result. Inject a backend factory that must never load. Gemma baseline/titled prompts can use a labelled prompt record; titled callback itself stays real. CPU uses float32/no lease and a CUDA double reporting unavailable. | source-verified |
| How to record frames without source/locals/payloads? | Python 3.12.10 `traceback.py:340-348` | Raw | walk_tb yields frame and line without looking up source. Record only f_code.co_filename and line; avoid extract_tb/format_exception (which can read source or stringify payloads). Emit allowlisted controlled messages, a safe duplicate-keyword diagnostic, and explicit redaction for unknown text. | source-verified / conservative reporting policy |
| Which failure gaps exist? | harness `child`, `run_variant`, `run`, `main` at `84b921b`; PM Gemini fix review | Raw | Child composition is not closed on Config-construction failure. Variant admission/finally/lifecycle errors can bypass its current failure writer. Parent cleanup may replace the primary exception. Add outer failure scopes and separate per-process failure.json locations; preserve earlier failures and attach safe primary-error diagnostics when teardown also fails. | source-verified |

### Configuration impact (before runtime edits)

Existing `ManagedEmbeddingApiSettings.proxy_headers_enabled` and `InboundSecurity.uvicorn_kwargs` remain the sole validated transport contract; remove the duplicate harness argument without changing its effective false value or profile. Keep all existing model/family/provider/device/dtype/worker/concurrency/timeouts/cache/ports and E unchanged. Teardown now encompasses server construction and cancellation; no new warm pool or retry. Failure report filenames/stages/exception/frame fields are protocol-bound; controlled-message allowlisting and omission of payloads/locals/source are safety-bound. Paths remain under the already admitted unique run; child evidence gets its own child/failure.json so the parent never overwrites it. Invalid preflight failures use a fresh protocol run directory only when canonical-root identity/write authority allows; persistence errors remain explicit diagnostics, never an alternate external output. Test settings/doubles are test-only. No geometry/rendering/image/provider/default change.

Plan: first add the real-child regression against the old code; fix keyword ownership and composition/task teardown; add comprehensive safe failure scopes and regression tests for parent/child, cleanup masking, unknown payload redaction and file/line-only frames; sweep baseline/titled/CPU and interpreter gates; three targeted mutants, changed-file lint/format/mypy and focused CPU tests; record exact next PM command and handoff. Reuse N060/E2/config-audit/handoff-report; no repeat model research or GPU run.

### Completion report

**Root cause confirmed:** the tracked real-child regression on the unchanged child code failed in **all four arms** with `TypeError: uvicorn.config.Config() got multiple values for keyword argument 'proxy_headers'` (four failures plus one passing origin case). Selecting the exact `289dd52` script also reproduces it. This is Python call binding, not a rejected uvicorn keyword or a CUDA device format issue. `InboundSecurity.uvicorn_kwargs()` now owns transport arguments once; effective proxy_headers remains false.

Changed files: comparison script; existing comparison tests (diagnostic schema and failure-gate expectations); new `tests/unit/test_embedding_comparison_child.py`; this task append. No production backend/service/config/default or evaluation data changed. The new tests keep actual config-file admission, interpreter-family gate, host-service gate, runtime assembly, managed service composition, prompt identity and uvicorn.Config construction. Only artifact verification/prompts, credential loading, CUDA and serving are labelled doubles; backend factory must never be invoked and no socket binds. Qwen and Gemma prefix directories are **simulated test roots**, not claims that both real interpreters ran. Both installed uvicorn sources were checked; family-specific model/runtime integration remains live not_run.

Gemma baseline receives the labelled original Document prompt, titled receives the real harness callback's `title: ` replacement through actual served identity, and CPU uses the actual float32/no-lease overlay and refuses visible CUDA. Composition closes after Config/environment/task errors; cancellation stops and awaits the owned serve task before closing the real service. Known inference errors and new service performance remain unmeasured.

Failure evidence now lives at `<variant>/child/failure.json` for the child, `<variant>/failure.json` for the parent variant, and `<run>/failure.json` for the parent run. A parent variant points to child/failure.json when present. Final evidence-hash failures get `<run>/finalization/failure.json`; root failure.json is captured **before** the final hash manifest and included in it. Admission, constructor, inference, cancellation, teardown, lifecycle and metadata errors are caught at the applicable outer scope. A teardown error's sanitized `prior_failure` chain preserves the original error's class/frame locations. Existing records are never overwritten.

Each failure and CLI output includes `reason_type`, sanitized `reason`, `cause_type` and `frames` containing **only file and line**. Fixed project-owned messages are allowlisted; the duplicate proxy_headers error gets a safe technical description. Unknown text is explicitly redacted, never emitted as evaluation refused. No exception args, source lines, function arguments, locals, provider payloads or credential values are serialized. Frames use raw traceback metadata; no linecache/source lookup. Cause/context chains have a named safety bound of 16 plus cycle detection; omission is explicit. Installed Python/typeshed `itertools.pyi:347-350` confirms pairwise's tuple-pair iterator used to link already sanitized chain records.

Preflight before an admitted run gets a fresh UTC failure directory under the protocol runs/r3-e3 root only when root equals cwd, with exclusive directory creation. An unadmitted root is not written to. Denied/conflicting writes cannot guarantee a persisted JSON file; the original exception is retained and safe CLI diagnostics expose `failure_record_error` when persistence was attempted and failed. No fallback outside the authorized project, overwrite, retry or silent success. This fix did not exercise canonical persistence live.

### Configuration audit

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Override/failure or effect test | Literal class |
|---|---|---|---|---|---|
| Transport keyword ownership | existing `ManagedEmbeddingApiSettings.proxy_headers_enabled`, `InboundSecurity.uvicorn_kwargs` | one owner; real Config binding; effective false unchanged | existing loopback overlays/E unchanged | `test_real_child_constructs_config_and_closes_without_loading`: Qwen, Gemma baseline/titled, CPU; historical regression; M1 | safety-bound |
| Child evidence containment | existing parent-generated output under `ComparisonConfig.output_parent` | resolved existing runs directory, specifically runs/r3-e3 | unchanged E output_parent | real-child cases use admitted canonical-shaped fixture runs; existing parent path-admission coverage reused | safety-bound |
| Family interpreter selection | existing family environment binding and `BackendConfig.interpreter` | actual `_require_embedding_environment`; Qwen .venv, Gemma .venv-embedding-gemma2 | unchanged E | positive simulated-prefix matrix; `test_child_rejects_wrong_family_environment_before_composition` | configurable (unchanged) |
| Gemma titled prompt / CPU reference identity | existing evaluation-arm protocol, float32 overlay, prompt record | real titled callback/identity; actual dtype/device/no-lease schema; CUDA double unavailable for CPU | unchanged E/service profiles; labelled prompt record only in tests | real-child matrix verifies prefixes and CUDA-init/reset calls; earlier real overlay schema tests reused, not rerun | protocol-bound |
| Constructor and cancellation teardown | existing managed-service close/API deadlines and owned serve task | wider finally closes composition; cancel and await unfinished owned task | unchanged API/profile deadlines | `test_child_config_failure_closes_real_composition_and_records_safe_frames`; `test_child_cancellation_stops_serve_task_and_closes_composition`; M2 | safety-bound |
| Failure filenames, stage and schema | child/variant/run/finalization failure.json; reason_type/reason/cause_type/frames/prior_failure/child_failure_file | separate process records; exclusive writes; frame keys file/line only; primary failure retained | report protocol; no new deployment field | real constructor failure; parent lifecycle cases; metadata/finalization and preflight tests; diagnostics tests | protocol-bound |
| Safe message and traceback policy | `SAFE_FAILURE_MESSAGES`, `MAX_FAILURE_CHAIN=16` | allowlist or explicit redaction, no source/locals/args; cycle/depth omission; cause class only | fixed safety policy in harness | payload/credential markers absent; exact frame-key checks; duplicate-keyword test; chain/cycle test; M3 | safety-bound |
| Failure persistence boundary | admitted fresh run or canonical-root preflight report | no outside fallback; exclusive UTC directory; persistence error class only; original exception retained | runs/r3-e3 protocol root; configured output unchanged for admitted runs | preflight success/denied-writer tests; existing-evidence preservation test; metadata/finalization test hashes root failure | safety-bound |

New/retained literals are classified by these rows: schema/stage/filename strings and UTF-8 JSON/report conventions are protocol-bound; message allowlisting/redaction, frame-only extraction, 16-chain bound, root containment, exclusive creation and task/service closure are safety-bound. Existing model/artifact identities, precision/budget/concurrency/ports/cache/temp/threshold/seed settings are untouched, not new literals/defaults. Simulated prefixes, dummy certificate paths, CUDA/prompt/backend/server objects, source-path doubles, marker strings and the cancellation hang guard are test-only. No new geometry/inference/provider/image setting, ignored changed field or unclassified runtime literal.

### Verification evidence

All checks use read-only canonical `.venv/Scripts/python.exe`, `PYTHONNOUSERSITE=1`, `PYTHONDONTWRITEBYTECODE=1`, forward-slash `PYTHONPATH` and `-o pythonpath` at this worktree/src; TEMP/TMP, basetemp and tool caches are under `.tmp/e3fix2`. Both test modules assert package/module origins during collection in every worker and run their origin case. Mypy also sets **MYPYPATH** to that src: the first invocation without it treated the editable install as untyped (25 import/derived errors); this was corrected by source-path selection, without installs or ignore suppression. A test assertion initially assumed exactly one identity call; real app construction validates identity again, so the test now checks the prompt values across calls rather than an implementation-dependent call count.

```powershell
# cwd: this worktree; the environment variables described above are set.
$env:MYPYPATH = 'D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/worktrees/r3-a2-digest-v2/src'
& D:/Project_github/Enhance_Diffusion_model_pipeline/.venv/Scripts/python.exe -m pytest tests/unit/test_embedding_comparison_child.py tests/unit/test_embedding_comparison.py -k 'real_child or child_rejects or child_config_failure or child_cancellation or failure_scope or failure_diagnostics or parent_preflight or parent_metadata or duplicate_keyword or source_origin or live_variant or configuration_error_cli' -o pythonpath=D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/worktrees/r3-a2-digest-v2/src -n 2 --basetemp=.tmp/e3fix2/final -q
& D:/Project_github/Enhance_Diffusion_model_pipeline/.venv/Scripts/python.exe -m ruff check scripts/r3_e3_compare_embeddings.py tests/unit/test_embedding_comparison.py tests/unit/test_embedding_comparison_child.py
& D:/Project_github/Enhance_Diffusion_model_pipeline/.venv/Scripts/python.exe -m ruff format --check scripts/r3_e3_compare_embeddings.py tests/unit/test_embedding_comparison.py tests/unit/test_embedding_comparison_child.py
& D:/Project_github/Enhance_Diffusion_model_pipeline/.venv/Scripts/python.exe -m mypy --cache-dir .tmp/e3fix2/mypy scripts/r3_e3_compare_embeddings.py tests/unit/test_embedding_comparison.py tests/unit/test_embedding_comparison_child.py
```

Final **unit/mock_contract** results: **25 passed in 5.16 s** (16 new child/diagnostic cases, nine affected existing cases); **ruff passed**, **3 files already formatted**, **mypy no issues in 3 source files**. Reports: `.tmp/e3fix2/reports/pytest-final.txt`, `ruff.txt`, `format.txt`, `mypy-final.txt`. No broad suite, full configured src mypy, old metric/config mutants, actual artifact bootstrap, TLS credential loading, real Gemma interpreter/model, GPU/CPU model live, network/provider, performance, quality or default-switch evidence: **not_run**, outside this bounded fix. No server process or real serve task was started; labelled async serve tasks are stopped and awaited.

| Mutant / historical regression | Target | Killing test | Result |
|---|---|---|---|
| Exact 289dd52 script (separate from mutant count) | old real child call through real composition | real-child Qwen baseline case | TypeError duplicate proxy_headers; 1 failed / 1 origin passed |
| M1-keyword | restore explicit duplicate proxy_headers | real-child Qwen baseline case | killed |
| M2-close | omit composition close | real-construction error/closed snapshot test | killed |
| M3-redaction | emit arbitrary exception message | real-construction error/safe diagnostic test | killed |

Exactly **three targeted mutants**, no old mutant replay. Each runs only the named case plus origin, `-n 0`, forward-slash worktree source in PYTHONPATH and -o pythonpath, isolated basetemp `.tmp/e3fix2/<id>/p`, and the copied script via test-only E3_RUNNER_PATH. Each returns 1 with **1 failed, 1 passed**; `.tmp/e3fix2/reports/mutants.json` contains exact commands, and `<id>.txt` the outputs. `regression-before.txt` additionally proves all four child arms failed before the fix. Formatter-only wrapping after copied-script checks does not alter their targeted lines or behavior; no unnecessary replay.

### Exact next live command for the PM (not executed here)

```powershell
Set-Location D:/Project_github/Enhance_Diffusion_model_pipeline
$env:PYTHONNOUSERSITE = '1'
$env:PYTHONDONTWRITEBYTECODE = '1'
$env:PYTHONPATH = 'D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/worktrees/r3-a2-digest-v2/src'
$env:HF_HUB_OFFLINE = '1'
$env:TRANSFORMERS_OFFLINE = '1'
$env:HF_DATASETS_OFFLINE = '1'
$env:TEMP = 'D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/e3-operator/temp'
$env:TMP = $env:TEMP
$env:PIP_CACHE_DIR = 'D:/Project_github/Enhance_Diffusion_model_pipeline/.cache/pip'
New-Item -ItemType Directory -Path $env:TEMP -Force | Out-Null
& D:/Project_github/Enhance_Diffusion_model_pipeline/.venv/Scripts/python.exe D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/worktrees/r3-a2-digest-v2/scripts/r3_e3_compare_embeddings.py --root D:/Project_github/Enhance_Diffusion_model_pipeline --config .tmp/worktrees/r3-a2-digest-v2/configs/evaluation/r3-e3.example.yaml
```

PM must review this delta first, use canonical write authority and preserve both earlier failed runs. Source freeze/import origin, ignored configs staging, read-only family venvs, offline loopback/dummy credentials, one backend at a time, configured 300 s cooldown and full teardown remain unchanged. Inspect child/failure.json as well as parent failure/result/cleanup reports at any failure, keep the evidence, and stop; do not use a new failure's diagnostic text as model-quality evidence. Actual measurement and any default switch remain the user's decision.

### Handoff

- **Current status:** REVIEWING; scoped fix CPU checks pass, real embedding comparison remains unmeasured.
- **What was already done:** immutable PM evidence read; duplicate keyword reproduced on exact 289dd52 and all four arms; real composition/Config regression, constructor/cancellation cleanup and safe per-process failure records; 25 focused passing cases, three killed mutants and clean changed-file static checks. Branch unchanged; four scoped files changed, unstaged; no commit/push.
- **What the next agent must do:** review this delta (prior Gemini READY predates it), execute the exact canonical command above with write authority, inspect any child and parent failure files, verify profile deletion/child shutdown/ports/VRAM, and replace report not_run entries only with actual measurements.
- **What must not be repeated:** no GPU/model/provider/network/live run in this sandbox, no E1/E2 research/requalification, broad tests/old mutants, real credential access, model/venv changes, image renders, edits to prior runs or central docs, commit or push.
- **Lessons learned:** schema/preflight validation cannot detect Python call binding failures against real composition. Test the actual child through Config construction, and keep transport kwargs under one owner. Teardown must include constructor failures; parent cleanup must preserve safe primary-error evidence. Static READY reviews do not replace this CPU boundary test. PM may record these lessons centrally; this task did not edit central docs.

### Final fix 2 cleanup and Git outcome

Automatic approval review rejected removal of this fix's own `.tmp/e3fix2` scratch as **blocked by policy**, without a further reason. No deletion retry, alternative method or escalation was attempted. Read-only size enumeration checked the exact resolved workspace path and refused links/junctions and any credential tree without opening it. **0 bytes reclaimed; 182,792,985 bytes left in 446 files**, including **68,436 bytes of small reports**. Retained contents are owned type/lint caches, pytest fixture roots, copied historical/mutant scripts and helper scripts; test profile/venv names are empty or synthetic fixtures, not canonical environments or live evidence. Earlier `.tmp/e3` and `.tmp/e3fix` trees were not touched. An authorized cleanup may retain reports and remove only this task's other trees after containment/link checks; never delete canonical evidence/models/venvs or credential trees.

Final `git diff --check` passed; actual branch `r3-a2-digest-v2-20261007`, HEAD `84b921b`. Three tracked files modified and one new test file untracked, all unstaged; no commit or push attempted. Canonical failed-run evidence was read only and never modified; no canonical configs/runs write, install, GPU/model/network/provider call, real credential inspection or central-document edit. All owned pytest/mypy/ruff processes completed and labelled async serving tasks were stopped/awaited. **Current status:** REVIEWING; **What was already done:** final scoped implementation/checks and honest cleanup blocker recorded; **What the next agent must do:** PM delta review and canonical run; **What must not be repeated:** cleanup bypass/retry or live calls in this restricted session.

## E3 fix 3 / E2 deployment import isolation (2026-10-08)

### Research evidence and plan (before code)

Starting HEAD `10bdd98`, clean branch `r3-a2-digest-v2-20261007`. Read-only PM evidence `runs/r3-e3/20261007T220850.338011Z/embeddinggemma2-baseline-current-gpu/child/failure.json` confirms the eager CLI -> correction -> requirement runtime -> Google SDK import chain. Both Qwen completions and clean teardown are PM observations; this fix does not rerun or alter that evidence. Reuse N060/160a; preserve separate environments, CLI names/arguments/exit codes/JSON, and module-level config/error/settings types.

| Question | Source/version | Read | Finding | Class |
|---|---|---|---|---|
| Why does the isolated Gemma entry fail? | `cli.py:30-142`, `requirement_runtime.py:30-34`, `gemini_flash_lite_planner.py:17-20` at 10bdd98; PM failure frames | Raw | CLI imports every runtime before selecting a subcommand. Gemma's declared profile excludes google-genai, but CLI imports correction's planner transport. embedding_server itself is import-safe in the PM probe. | source-verified / PM experiment |
| Which dependencies are declared per service? | requirements-embedding-gemma2.txt; requirements.txt; deploy/docker/{knowledge,correction,vlm,sam3,embedding,editor}.Dockerfile requirement install lines | Raw | Gemma includes foundation plus its pins; knowledge/correction/VLM images use foundation; SAM and Qwen embedding add their explicit overlays/Torch; editor adds editor/WeeLLM overlays. No requirements-knowledge.txt exists; foundation is its declared profile. | source-verified |
| How to preserve CLI behavior while separating imports? | `cli.py:168-529,561-599,871-940,1070-1092,1358-1368,1611-1690,1980+` | Raw | Parser/config types are light; handlers select providers. Move runtime imports into the handlers/helpers that use them; type-only annotation imports use TYPE_CHECKING. Config/errors remain global. Tests patch the owning module instead of CLI's former eager aliases. | source-verified / implementation decision |
| How to derive blockers without a package blacklist? | Python 3.12.10 importlib.metadata/__init__.py:559,865,935; installed packaging requirements.py:35 and markers.py:504 | Raw | Requirements names/extras/markers can be parsed, -r includes expanded, Requires-Dist traversed offline, installed distribution files mapped to import roots. MetaPathFinder can reject unavailable profile distributions in a fresh canonical-Python subprocess. This models import closure, not binary/version qualification. | source-verified |
| Sibling risk? | correction Dockerfile:42-43; requirement_runtime conditional fallback; correction_production Gemini capability/route branches; managed_service_server and vlm_gateway imports | Raw | Eager CLI aliases affect all entries. Optional hosted planner/editor transport imports must be delayed to their selected branches so foundation/external service entries do not require editor SDKs. Actual selected hosted execution still requires its declared provider overlay; no SDK or dependency change is authorized here. | source-verified |

### Configuration impact (before runtime edits)

No new model/provider/path/device/dtype/budget/worker/geometry/threshold/seed/retry/cache/deadline/lifecycle setting. Existing RuntimeSettings/ResolvedRuntimeSettings, service profile selection and examples remain unchanged. Import ownership is a safety boundary, not a configurable fallback: selected commands import their actual implementations and errors, without substitutes. Existing optional provider branches keep their semantics; their imports move with selection. Requirements files and both venvs remain untouched; no install. Test profile lists come from tracked deployment/requirements sources; allowed distributions derive from recursive requirement includes and installed metadata, never a hand-written forbidden-package list. Origin, subprocess temp/cache bounds and offline/no-model/no-bind doubles are test-only/safety-bound. The config-audit/handoff-report skills are reused; central docs/status/plans remain untouched.

Plan: separate CLI imports without changing parser/outputs; derive and run fresh subprocess profile blockers (Gemma real serve/bootstrap composition and E3 child, plus declared sibling entries); repair any sibling eager import leak within provider selection; update affected CLI patch targets; requested embedding/CLI suites; ruff/format/flake8/mypy once on changed files; three focused mutants and one optional real-Gemma import-only probe; final audit/sweep/command/commit paths/handoff. No live retry.

### Implementation and per-entry sweep

The chosen fix is handler-local imports throughout the shared CLI, preserving its parser, handlers, names, arguments, return codes and JSON result shapes. ConfigurationError, ModelSetupSettings and ResolvedRuntimeSettings stay module-level. Annotation-only artifact/provider types use TYPE_CHECKING. The correction composition now imports Gemini transports only for an enabled fallback or selected Gemini route. No requirements/profile/install/environment change; no silent substitute. E3 still uses the same corrected public CLI entry for bootstrap and the same environment guard; its command is unchanged. Its source comment documents this dependency boundary.

`tests/helpers/cli_profile_probe.py` expands tracked `-r` includes, parses requirements/extras/active markers with packaging 26.3, traverses installed Requires-Dist, and maps distribution files/top_level metadata to import roots and namespace subpackages. It installs a MetaPathFinder before project CLI/runtime imports. The Gemma closure prefers read-only metadata from its separate environment. Docker runtime install requirements plus pyproject.toml's foundation dependency declaration define sibling profiles; build bootstrap dependencies are excluded. No forbidden-package list or resolver/network/install is used. Missing required metadata fails. Stdlib/project imports remain available; named test-only override modules must stay under this fix's scratch. Python 3.12.10 sysconfig.py:624-643 supplies platform-neutral purelib path resolution using base/platbase; no OS executable suffix is added to runtime code.

| Entry / profile source | Starting behavior / sibling finding | New blocker evidence | Scope and limit |
|---|---|---|---|
| embedding-bootstrap + embedding-serve / requirements-embedding-gemma2.txt | Fails at eager correction -> planner SDK on 10bdd98 (exact historical reproduction) | Gemma embedding case; 54 allowed distributions; pass | Real load_runtime_settings, family guard, knowledge assembler, bootstrap handler, real composition and Uvicorn Config. Artifact verification, credentials, backend and listener are labelled doubles; real service closes. |
| E3 child / Gemma profile | Same CLI import defect exposed by PM | Gemma baseline + titled CPU-reference cases; 54 allowed; pass | Real child imports/bootstrap, composition, titled prompt handling and Config; no bind/compute. Lifecycle closed evidence asserted. |
| Qwen bootstrap/serve + E3 child / embedding.Dockerfile + requirements-knowledge-embedding.txt + platform Torch | PM completed both live variants; eager CLI still shared the defect class | Qwen embedding + child cases; 54 allowed; pass | Same real CPU construction boundary, not Qwen inference or performance evidence. |
| knowledge-serve / knowledge.Dockerfile + foundation | Own handler modules already respect foundation; old CLI imported unrelated runtimes | Knowledge case; 36 allowed; pass | Real CLI dispatch/dependency imports through labelled stop at settings admission. |
| correction-serve / correction.Dockerfile + foundation | Own neutral composition also eagerly imported planner/editor SDKs outside foundation | Correction case; 36 allowed; pass | Handler dependency chain repaired; stop at settings admission. Example disables Gemini fallback/editor. Selected hosted Gemini execution still requires the declared editor/provider overlay; it is not qualified by this startup test. |
| sam3-serve / sam3.Dockerfile + SAM/platform profiles + foundation | Own handler imports already respect declared closure | SAM case; 52 allowed; pass | Settings-admission boundary only; model startup not_run. |
| vlm-serve / vlm.Dockerfile + foundation | Own handler/gateway imports already respect foundation | VLM case; 36 allowed; pass | Managed-local gateway import/dispatch only; native binary/process/model execution not_run. |
| editor-serve / editor.Dockerfile + editor/private-FLUX/platform profiles + foundation | Own handler imports already respect the declared closure | Editor case; 74 allowed; pass | Shared serving entry for SDXL, FLUX/WeeLLM and Qwen-Image; no separate WeeLLM/Qwen-Image serve CLI exists. Route/model composition and binary/runtime compatibility not_run. |

Interpretations recorded: a closure is distribution-name/import ownership admission, not a claim that canonical Torch/Transformers qualify Gemma's pinned runtime. Sibling tests stop after actual handler dependency imports before settings access; they do not claim full service startup. Gemma/Qwen tests run the deeper real bootstrap/compose/Config boundary with labelled doubles. Package-only namespace admission is insufficient, so nested namespace ownership is derived too. Foundation comes from the package's tracked dynamic dependencies even when a Dockerfile installs the local package instead of explicitly using `-r requirements.txt`. Existing tests now patch definition modules rather than the removed eager CLI aliases; dynamic patch loops were updated as well, without dropping their assertions. The doctor fixture models a root-local prefix under basetemp, never a worktree or canonical venv modification. The helper's synthetic run files are test fixtures under .tmp, not canonical run evidence.

### Configuration audit

| Operational value or behavior | Validated configuration path / schema | Validation | Example/profile | Override/failure evidence | Literal class |
|---|---|---|---|---|---|
| Command/provider import ownership | Existing command parser; RuntimeSettings and ResolvedRuntimeSettings unchanged | Imports selected in actual handlers; no fallback | All existing service profiles | test_declared_profile_entry; exact historical CLI + neutral modules rejected | safety-bound |
| Embedding family/environment | Existing knowledge.embedding.family / environment guard | Real family guard and assembled managed settings | embedding-gemma2.example.yaml; embedding-b3-single-gpu.example.yaml | test_embedding_environment_follows_the_configured_family; Gemma/Qwen subprocess cases | configurable (existing); environment restriction safety-bound |
| Optional Gemini planner | requirement_planner.gemini_fallback.enabled / existing validated planner settings | SDK import only inside enabled branch | correction.example.yaml (false); existing provider profiles unchanged | test_requirement_runtime.py; correction blocker; M2 killed | configurable (existing); TYPE_CHECKING safety-bound |
| Gemini editor route/capability | editor.services route protocol / existing EditorSettings | SDK import follows admitted Gemini route branch | Existing editor/provider profiles unchanged | test_correction_production.py; correction blocker; M3 killed | configurable (existing) |
| E3 bootstrap entry / diagnostics / lifecycle | Existing ComparisonConfig and child profile | Same corrected CLI and guard; existing child close/failure machinery unchanged | configs/evaluation/r3-e3.example.yaml | Real-child profile blocker cases; existing four-arm test_embedding_comparison_child.py | safety-bound; no new runtime literal |
| CLI wire outputs and exit codes | Existing parser/result models | Existing tracked CLI tests preserve their output/argument assertions | All examples unchanged | test_cli.py; affected Sprint4/Qwen/review/support CLI cases | protocol-bound (retained, unchanged) |
| Backend identities, topology, dtype, RAM/VRAM, concurrency/batches, geometry, thresholds/seeds, retries/deadlines, cache/output paths | Existing RuntimeSettings/ComparisonConfig schemas | No operational value/schema/default changed | Existing service and evaluation examples unchanged | Requested embedding schema/backend/lifecycle suites; no new override required | configurable (existing); no newly retained deployment literal |
| Import probe closure, override paths and admission boundary | Tests only; recursive tracked profile/metadata sources | Fresh canonical subprocess; namespace ownership; scratch containment; source origin assertion | tests/helpers/cli_profile_probe.py | test_declared_profile_entry; three mutants | test-only; no configurable service value |
| Dummy manifests/prompts/security/backend/listener, scratch names, 60s hang bound and test JSON assertions | Tests only | No real artifacts, credentials, backend invocation or socket bind; composition closes | Synthetic pytest root under .tmp/e3fix3 | Gemma serve/bootstrap/child cases | test-only |

No changed runtime literal is unclassified: runtime changes are import relocation/typing and a comment. Existing protocol/configuration constants remain unchanged. No model/provider endpoint/device/budget/geometry/lifecycle setting was introduced or ignored. Test-side strings, hashes, marker syntax and limits are all test-only; actual profile paths/pins are read from tracked files rather than invented.

### Checks and evidence

Result classes: **unit / mock_contract** only, plus one **CPU import-only probe** (not model inference). Canonical .venv read-only: Python 3.12.10; pytest 9.1.1, xdist 3.8.0, Ruff 0.16.7, flake8 7.3.0, mypy 2.3.1, packaging 26.3, Uvicorn 0.52.4; canonical Transformers 5.17.0. No pytest in the Gemma environment.

Final bounded test command (18 requested/core files plus the 22 affected selectors recorded in reports):

```powershell
$env:PYTHONNOUSERSITE = '1'
$env:PYTHONDONTWRITEBYTECODE = '1'
$env:PYTHONPATH = 'D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/worktrees/r3-a2-digest-v2/src'
$env:TEMP = "$PWD/.tmp/e3fix3/temp"
$env:TMP = $env:TEMP
$env:HYPOTHESIS_STORAGE_DIRECTORY = "$PWD/.tmp/e3fix3/hypothesis"
$files = @(rg --files tests/unit -g 'test_embedding*.py' -g 'test_cli*.py' -g 'test_requirement_runtime.py' -g 'test_correction_production.py')
$files += @(Get-Content .tmp/e3fix3/reports/affected-selectors.txt)
& D:/Project_github/Enhance_Diffusion_model_pipeline/.venv/Scripts/python.exe -m pytest @files -n 2 -o pythonpath=$env:PYTHONPATH --basetemp=.tmp/e3fix3/verified -q
```

**728 passed, 2 skipped, 2 deprecation warnings in 52.78s**. Skips: canonical Transformers lacks Gemma's 5.19.0 (required separate-venv runtime test); unavailable Windows symlink privilege. The tracked profile test asserts worktree import origin inside pytest and inside each fresh subprocess. No GPU/model/provider/network calls. Some existing tests use labelled test-owned security fixtures; no agent tool inspected credential directories or canonical credentials.

Progress evidence is preserved honestly: initial sweep 4 failed/7 passed (test no-bind signature/profile derivation corrected, plus correction SDK leak); corrected sweep 11 passed; initial requested run 1 failed/684 passed/2 skipped (doctor fixture); expanded affected-file run 3 failed/1010 passed/5 skipped (dynamic Qwen test patch loop). Final selectors avoid repeating unrelated sibling tests after the bounded fixes. No production semantics or failure evidence is hidden by these test repairs.

Static check scope was the 15 changed Python files. Ruff check passed; Ruff format --check reported 15 already formatted. flake8 ran once and returned 1 with F401/F811 from a type-only class shadowed by a branch-local import. Fixed by importing the provider module inside the branch; the global annotation type is no longer shadowed. Mypy ran once with MYPYPATH set to worktree src, full configured src plus harness/helper and three typed CLI/embedding tests: 185 source files checked, six diagnostics in test files/helper, **no src or harness diagnostics**. Five were existing loose double/policy/manifest annotations in the added test scope, one was this helper reusing a string variable for a tuple. All six were corrected with explicit test contracts/casts, a named bootstrap double and a distinct package_parts variable. **Final flake8/mypy reruns are not_run under the requested once limit.** Ruff/format checks preceded those final small corrections; final runtime tests passed afterward. These single-check reports are not an all-green final static acceptance claim. PM must verify the final corrected static scope before commit/live execution.

Exact static invocations used canonical Python and project-local TEMP/TMP; Ruff cache was .tmp/e3fix3/ruff. `$files` was `git diff --name-only -- '*.py'` plus the two new test/helper files:

```powershell
$env:MYPYPATH = $env:PYTHONPATH
& D:/Project_github/Enhance_Diffusion_model_pipeline/.venv/Scripts/python.exe -m ruff check @files
& D:/Project_github/Enhance_Diffusion_model_pipeline/.venv/Scripts/python.exe -m ruff format --check @files
& D:/Project_github/Enhance_Diffusion_model_pipeline/.venv/Scripts/python.exe -m flake8 @files
& D:/Project_github/Enhance_Diffusion_model_pipeline/.venv/Scripts/python.exe -m mypy --cache-dir .tmp/e3fix3/mypy src/image_correction scripts/r3_e3_compare_embeddings.py tests/helpers/cli_profile_probe.py tests/unit/test_cli.py tests/unit/test_cli_dependency_profiles.py tests/unit/test_embedding_gemma2_config.py
```

The sole authorized Gemma interpreter command used the same source/TEMP/offline flags:

```powershell
& D:/Project_github/Enhance_Diffusion_model_pipeline/.venv-embedding-gemma2/Scripts/python.exe -c "import os; from pathlib import Path; import image_correction; import image_correction.cli as cli; import image_correction.embedding_server as server; assert Path(image_correction.__file__).resolve().parent.parent == Path(os.environ['PYTHONPATH']).resolve(); assert Path(cli.__file__).resolve().parent.parent == Path(os.environ['PYTHONPATH']).resolve(); assert Path(server.__file__).resolve().parent.parent == Path(os.environ['PYTHONPATH']).resolve(); print('Gemma isolated entry imports: ok; no model loaded; no listener started')"
```

Result: entry imports **ok**. No model, listener or dependency import qualification beyond this boundary is claimed.

| Historical regression / mutant | Target and focused killing case | Result |
|---|---|---|
| Exact 10bdd98 CLI + requirement_runtime + correction_production (separate from mutant count) | Gemma embedding profile entry | 1 failed / 1 origin passed; profile forbids google |
| M1-cli-provider | Reintroduce eager provider transport at CLI module import; Gemma entry | killed: 1 failed / 1 origin passed |
| M2-planner-provider | Make type-only Gemini planner import eager in neutral runtime; correction entry | killed: 1 failed / 1 origin passed |
| M3-editor-provider | Make type-only Gemini route import eager in neutral production composition; correction entry | killed: 1 failed / 1 origin passed |

Exactly three mutants, no old metric/config mutant replay. Each uses fresh canonical subprocesses and pytest -n 0, PYTHONNOUSERSITE/PYTHONDONTWRITEBYTECODE, forward-slash PYTHONPATH and -o pythonpath, worktree import assertion, and owned basetemp. Exact commands/copied-module paths in `.tmp/e3fix3/reports/mutants.json`; outputs in historical.txt/M1-cli-provider.txt/M2-planner-provider.txt/M3-editor-provider.txt. Other small reports: verified.txt, final-test-scope.txt, affected-selectors.txt, closure-summary.json, tool-versions.json, ruff.txt, format.txt, flake8.txt, mypy.txt, gemma-import.txt.

**not_run:** live rerun, GPU/model inference, downloads/installs, provider/network calls, real service bind or credential loading, Gemini-selected hosted execution, sibling full startup/route/model qualification, containers/Linux, final static reruns, old mutants/E1/E2 requalification, rendered/text-to-image evidence, quality/performance measurements, default switch, commit/push. Existing PM evidence and models/venvs/requirements/configuration profiles/central documents remain unchanged.

### Exact next live command for the PM (unchanged; not executed here)

Review this delta and verify the final static scope first. Then run with canonical write authority, preserve all failed evidence, and honor the existing offline/loopback/dummy credential/one-backend/300s-cooldown/teardown protocol:

```powershell
Set-Location D:/Project_github/Enhance_Diffusion_model_pipeline
$env:PYTHONNOUSERSITE = '1'
$env:PYTHONDONTWRITEBYTECODE = '1'
$env:PYTHONPATH = 'D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/worktrees/r3-a2-digest-v2/src'
$env:HF_HUB_OFFLINE = '1'
$env:TRANSFORMERS_OFFLINE = '1'
$env:HF_DATASETS_OFFLINE = '1'
$env:TEMP = 'D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/e3-operator/temp'
$env:TMP = $env:TEMP
$env:PIP_CACHE_DIR = 'D:/Project_github/Enhance_Diffusion_model_pipeline/.cache/pip'
New-Item -ItemType Directory -Path $env:TEMP -Force | Out-Null
& D:/Project_github/Enhance_Diffusion_model_pipeline/.venv/Scripts/python.exe D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/worktrees/r3-a2-digest-v2/scripts/r3_e3_compare_embeddings.py --root D:/Project_github/Enhance_Diffusion_model_pipeline --config .tmp/worktrees/r3-a2-digest-v2/configs/evaluation/r3-e3.example.yaml
```

### Exact paths for one PM commit

All are this worktree's unstaged changes. No commit or push attempted; HEAD remains 10bdd98.

```text
scripts/r3_e3_compare_embeddings.py
src/image_correction/cli.py
src/image_correction/correction_production.py
src/image_correction/requirement_runtime.py
tasks/R3_E3_EMBEDDING_COMPARISON_TASK.md
tests/helpers/cli_profile_probe.py
tests/unit/test_cli_dependency_profiles.py
tests/unit/test_cli.py
tests/unit/test_correction_review_operator.py
tests/unit/test_embedding_gemma2_config.py
tests/unit/test_loopback_composition_security.py
tests/unit/test_qwen21_routes.py
tests/unit/test_reviewed_fork.py
tests/unit/test_sprint4_cli.py
tests/unit/test_support_preview_attempt2_operator.py
tests/unit/test_support_preview_operator.py
```

### Handoff

- **Current status:** REVIEWING. Deployment import defect fixed; final bounded CPU tests pass; final static acceptance awaits PM verification of the corrections made after the single permitted check round. Live Gemma comparison remains not_run here.
- **What was already done:** read-only PM failure evidence; handler-local CLI/provider imports; configuration/error types preserved; real composition/bootstrap/child blocker tests for Gemma and Qwen; declared-profile sibling sweep; exact historical failure and three killed mutants; 728 passing final cases; one successful isolated Gemma import probe; audit and unchanged canonical command recorded. No requirement/venv/model/evidence/central-document change or commit/push.
- **What the next agent must do:** review the 16 listed paths, rerun final static checks with worktree source/TEMP boundaries, obtain delta review, make one PM commit, then execute the unchanged canonical live command with write authority. Check child/parent failures and cleanup/profile deletion/ports/VRAM; report measurements only from actual evidence. Decide any default switch only with the user.
- **What must not be repeated:** no imports/install widening in Gemma, eager optional SDK imports in shared entry/neutral composition, no test patches to removed eager aliases, no model/GPU/provider/network/live work in this sandbox, no canonical evidence edits or credential inspection, no old metric mutants/E1 rework or image renders, no cleanup bypass, no commit/push by this implementer.
- **Lessons learned:** monolithic CLI import tests in the richest environment conceal deployment-profile defects. Fresh subprocess blockers must derive the actual profile closure and exercise real handlers/composition. Type-only imports must not be shadowed by local runtime names. Keep strict mypy test-double signatures explicit. The PM may transfer these lessons centrally; this task did not edit central notes/status/plans.

### Final cleanup and repository state

Automatic approval review rejected removal of this fix's own .tmp/e3fix3/mypy and Ruff caches as **blocked by policy**. No deletion retry, alternate method or escalation was attempted. **0 bytes reclaimed; 185,675,760 visible bytes left in 873 files**, including 137,174 report bytes. The read-only size walker refused links/junctions and credential-tree traversal before inspecting entries; 260 test-owned credential directory entries were excluded (their byte size is not measured), 0 links excluded. The visible-byte total is therefore a lower bound, not an invented total for excluded trees. Previous e3/e3fix/e3fix2 scratch and all canonical runs/models/venvs were untouched. No owned server or pytest/check subprocess remains running. All labelled compositions closed.

Final Git branch r3-a2-digest-v2-20261007, HEAD 10bdd98; intended 16-path delta unstaged, index unchanged. No commit/push. git diff --check and parser/argument AST equality were inspected at handoff. Static rerun remains not_run as documented above. **Current status:** REVIEWING; **What was already done:** scoped implementation, CPU/probe/mutant evidence and honest cleanup/static limits; **What the next agent must do:** final static verification, delta review and canonical run; **What must not be repeated:** cleanup bypass or eager cross-profile imports.

## E3 fix 4

### Task brief (AGENT_TASK_TEMPLATE.md)

- **Task name / responsible role:** R3-E3 fix 4 / assigned implementer.
- **Task difficulty and assigned model:** GPT-6.1 Sol, high effort, user assignment; evidence-binding and cleanup require careful source review.
- **Preloaded skills:** None; project-owned Python and filesystem contracts only.
- **Objective / acceptance:** Bind every tracked E3 input to the selected branch before compute; fail with a safe class and relative path; stage disposable manifests without touching main tracked inputs; preserve CLI stdout keys/status/exit; CPU regressions, three mutants, requested suites and static checks.
- **Current status:** IMPLEMENTING.
- **What was already done:** PM accepted fix 3 at 6a79df8; canonical run failed because main lacks the branch Gemma manifest. PM evidence is read-only.
- **Scope and affected files:** harness, embedding manifest configuration/runtime assembly/verifiers, CLI diagnostics and CPU tests; exact final paths below.
- **Expected output:** Reviewable local delta and this handoff. No commit/push.
- **Constraints and security cautions:** No live/GPU/model/provider/network calls or installs; never inspect .secrets; owned scratch only under .tmp/e3fix4; canonical environment read-only.
- **What must not be repeated:** Live failure retry, main tracked-file edits, permissive artifact verification, source-root fallback, old mutants.

### Research required before code

Trace all project-owned reads in the parent/child closure: which inputs belong to the branch, which belong to the verified snapshot, where hash verification occurs, and how failures/interrupts close profiles and children. No new external API, model convention or algorithm is introduced.

### Research evidence

| Question | Source and version | Raw/summary | Finding | Evidence class |
|---|---|---|---|---|
| Missing manifest and sibling reads | cli.py, embedding_gemma2_artifacts.py, qwen_embedding_artifacts.py at 6a79df8 | raw | Both families load fixed configs/artifacts paths under canonical project_root; Gemma also reads prompts/pooling/modules from its verified snapshot. | source-verified |
| Root and lifecycle | paths.py, model_artifacts.py, r3_e3_compare_embeddings.py at 6a79df8 | raw | Manifests admit configs only; artifact verification remains semantic and immutable. ExitStack keeps staged files alive until owned process teardown. | source-verified |
| Tracked closure | embedding_server.py, knowledge_runtime.py, host_service_set.py, embedding backend modules at 6a79df8 | raw | Embedding service profile has no filesystem contracts/prompts; host_service_set is nulled by E3 overlay. Runtime protocol prompts are source-owned or snapshot-owned. | source-verified |

### Configuration impact

Add optional `knowledge.embedding.manifest_binding` (strict project-relative configs path plus raw SHA-256), passed through KnowledgeEmbeddingSettings and ManagedEmbeddingSettings; absent means the existing immutable family manifest path for ordinary profiles. This compatibility default is artifact-bound, not a deployment choice. E3 always supplies the binding from its frozen branch closure and stages manifests beside local evaluation profiles. No model/provider/device/resource/concurrency/inference/timeout/cache/output choice changes. External embedding configurations reject this managed-only binding.

### Implementation plan

1. Introduce reusable strict tracked-file binding and safe typed setup diagnostics; consume it in both family manifest readers while retaining approved semantic hashes and file coverage.
2. Freeze branch config/profiles/datasets/manifests against Git HEAD, stage manifests into exclusively owned configs/evaluation paths, bind original/staged hashes in tracked-inputs.json, verify closure in parent and child before bootstrap, and clean on every exit.
3. Add missing/mismatch/no-fallback and lifecycle leak regressions with model-entry sentinels; run requested CPU suites, historical 6a79df8 regression and three focused mutants.
4. Run final Ruff/format/flake8/configured-src mypy once, self-review and append audit/sweep/results/live command/handoff. PM owns independent review and integration.

### Completion report

- **Work completed / result:** Branch-input class fixed in CPU/source scope. The parent freezes the selected comparison config, both service profiles, all three datasets/manifests and both approved artifact manifests against the single commit in source.json. Dirty, missing, untracked or canonical-root substitutes refuse before any variant/model entry. Each child rechecks the source closure and staged manifests, then requires its profile binding to equal the frozen family entry before bootstrap/CUDA/composition.
- **Important changes and reasons:** Stage only the two small manifests into exclusively owned configs/evaluation/*.local.json paths. This keeps canonical models/, .cache/ and runs/ project-local without copying weights, modifying main tracked files or introducing a shared artifact root. Ordinary services retain their approved family manifest; E3 always overrides it explicitly. Both raw file hashes (including the exact bytes parsed) and the original approved canonical manifest identities/file coverage remain mandatory. Parent ExitStack owns staged manifests through child teardown; profiles keep their existing ownership guard. CLI stdout remains exactly {status: failed, reason: embedding_artifact_setup}, exit 2; stderr adds a typed, payload-free exception_class/path diagnostic for input failures. Arbitrary exception messages remain hidden.
- **Problems / risks / remaining work:** Independent PM delta review and live verification are pending. New configuration serialization includes manifest_binding, so fresh E3 configuration/evidence is required; do not rebind historical qualifications. Live operators must commit the selected input bytes before execution. The existing configs admission and owned-file identity guards remain fail-closed if another actor replaces a staged file; unowned replacements are retained, never blindly deleted. Controlled success/failure/timeout/interrupt/cancellation cleanup is tested; no forced parent-kill guarantee is claimed.

### Sibling sweep: every tracked hash-bound E3 input

Inventory derived from parent run/run_variant, child _child, CLI bootstrap/doctor, runtime assembly, host-service validation, service composition and both real backend artifact readers. All rows are source-verified at base 6a79df8 plus this delta, not live qualification.

| Input / reader | How provided and bound now |
|---|---|
| configs/evaluation/r3-e3.example.yaml / parent | Selected branch file; parsed setup errors name its safe relative path; raw bytes must match the frozen Git commit before any variant. configuration.json retains the validated settings. |
| configs/services/embedding-b3-single-gpu.example.yaml / parent, doctor, Qwen child | Branch bytes checked against that commit; existing exclusive base/effective *.local.yaml staging, profile.yaml and profile-sha256.json retain exact bytes. Both Qwen arms share the same frozen base, with recorded intentional overlays. |
| configs/services/embedding-gemma2.example.yaml / parent, doctor, Gemma child | Same branch/base/effective binding, including baseline, titled and CPU float32 arms; explicit manifest_binding reaches managed settings. |
| configs/artifacts/qwen3-embedding-0.6b-97b0c614be4d77ee51c0cef4e5f07c00f9eb65b3.json / Qwen bootstrap and backend verifier | Branch bytes -> configs/evaluation/r3-e3-<run>-qwen3_embedding-manifest.local.json; original path/raw SHA/staged path in tracked-inputs.json, copied into the effective profile binding. Approved canonical SHA, identity, roles and snapshot size remain checked. |
| configs/artifacts/embeddinggemma-2-914f7f89142e33e77833254d9c9b90c3cef7303b.json / Gemma bootstrap, prompts, pooling and backend verifier | Branch bytes -> configs/evaluation/r3-e3-<run>-embeddinggemma2-manifest.local.json; same raw/semantic binding, including exact approved file closure. No canonical-path fallback when a binding exists. |
| evaluation-data/r3-e3-v1/synthetic-v1.jsonl / parent ranking/evaluation | Branch commit/raw hash in tracked-inputs.json; existing dataset manifest semantic/count verification retained; byte copy in the run evidence. Parent checks before variants; children recheck frozen closure. |
| evaluation-data/r3-e3-v1/manifest.json / parent | Branch commit/raw hash plus existing synthetic dataset SHA/count contract; evidence copy retained. |
| evaluation-data/r3-e3-v1/sanity-v1.jsonl / baseline pilot | Branch commit/raw hash plus evidence copy; no canonical-root substitute. |
| src/image_correction/*.py and scripts/r3_e3_compare_embeddings.py / both processes | Existing source.json module/script raw hashes and import-origin checks retained; both children verify before bootstrap. source.json records the same immutable commit used for tracked inputs. No source staging or weight copy. |
| contracts/**, prompts/** / sibling sweep | No tracked filesystem reads in the E3 embedding closure. Qwen instruction is profile-owned; Gemma role prompts/pooling/modules come from snapshot files. Generic tracked bindings also support contracts/prompts; changed-contract and synthetic prompt rows exercise closure checks/cleanup for future tracked readers. Any added reader must join the explicit closure. |
| Other configs/artifacts manifests and service-set/member profiles | Not read: embedding-only profiles; other service sections absent; E3 host_service_set is explicitly null. No eager global manifest scan, other-service bootstrap, or inherited canonical input. |
| models/embeddings/** including .artifact-manifest.json, tokenizer/processor/configs/weights | Untracked canonical runtime assets, not branch inputs. Existing approved manifest verification binds installed marker and every required file before model loading. Gemma prompt/pooling/module reads use the same staged approved manifest and snapshot hashes. Nothing copied or inspected by this task. |
| Generated TLS/key material, caches/temp, lease/stop files and process logs | Run-owned protocol/lifecycle artifacts, not tracked inputs. Existing dummy-only ownership and cleanup remains; credentials are neither staged from Git nor exposed. |

The frozen closure and both staged copies are checked before variants and again in children. A missing/changed contract fixture proves this is a closure mechanism rather than a Gemma filename workaround. Actual service manifests remain an explicit two-family inventory; no capability is inferred for an unimplemented service.

### Configuration audit

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Override or failure test | Literal class |
|---|---|---|---|---|---|
| Branch model/provider/family/variant/artifact identity | existing knowledge.embedding family/model/revision/snapshot_path; manifest_binding adds no identity | original family contract and canonical approved manifest SHA/roles/size unchanged | both embedding service examples | bootstrap semantic-mismatch case for both families; existing embedding/Gemma/artifact suites | artifact-bound (unchanged identities) |
| Staged manifest selection | knowledge.embedding.manifest_binding.path -> ManagedEmbeddingSettings -> every family reader | safe relative configs path; managed only; containment and no links; no fallback | examples explicitly null; generated E3 profiles have run-specific paths | test_profile_binding_schema_and_runtime_assembly; custom-manifest ok/missing; ordinary_missing; external/wrong_parent/outside cases | configurable |
| Exact raw manifest bytes | knowledge.embedding.manifest_binding.sha256; loader expected_sha256 | lowercase 64-hex SHA; recheck selected bytes and exact parser bytes before semantic approval | generated profiles and tracked-inputs.json | mismatch and read_race cases for both families; M1 | artifact-bound; hash grammar protocol-bound |
| Compatibility absence/null | manifest_binding default None for pre-existing profiles/injected settings | selects only existing approved family path; no hidden deployment choice; E3 child refuses absent binding | explicit null in both selected profiles | ordinary_missing; normal artifact suites; child profile_binding refusal | artifact-bound |
| Tracked config/profile/dataset/manifest paths | existing ComparisonConfig config/source_root/dataset/dataset_manifest/sanity_dataset/backends[].profile | source-relative tracked bytes must match one recorded commit; canonical profile substitution refuses; config setup reports safe path | r3-e3.example.yaml comment documents precommit gate | parent_setup missing/changed/profile/dataset/canonical_profile; initial config missing/YAML/schema; changed-contract test; M2 | configurable paths; binding invariant safety-bound |
| Branch revision and run provenance | source.json.commit; tracked-inputs.json original paths/SHA/staged paths | Git show uses that immutable commit in production; each source/staged read matches frozen SHA | generated run evidence | parent_setup asserts immutable commit argument; closure tests and child refusal | artifact-bound revision; JSON/HEAD/filename keys protocol-bound |
| Staged input directory and file lifetime | existing canonical configs/evaluation admission; run identifier/family naming | exclusive creation; no links; owned file identity; partial-write close; ExitStack release after consumer teardown | r3-e3-<run>-<family>-manifest.local.json plus existing *.local.yaml | five exit-path leak checks; seven live_variant labelled-double outcomes verify profiles and manifest removal; M3 | protocol-bound names; ownership/cleanup safety-bound |
| Diagnostic status/exit/stdout keys | existing embedding-bootstrap failed/embedding_artifact_setup/2 | unchanged stdout object; typed exception_class/path only on stderr; safe relative ASCII path grammar; class grammar bound 128 and chain bound 16 | existing CLI contract | both-family missing/changed/semantic/race cases, arbitrary-payload test, initial-config redaction, historical base failures | protocol-bound status/keys; safety-bound disclosure/parser limits |
| Device topology, dtype, RAM/VRAM, workers, concurrency, batching | existing embedding schema and ComparisonConfig | unchanged validators/overlays | same Qwen/Gemma GPU and CPU arms | requested embedding/Gemma/harness suites | configurable (unchanged) |
| Geometry, steps/guidance/strength, seeds, retries/deadlines | embedding token/image limits and existing comparison/calibration fields | unchanged; editing geometry/steps/guidance/strength not applicable to this embedding-input fix | same service/E3 examples | existing suites; no new inference knob | configurable (unchanged); non-applicable editor values |
| Models/cache/temp/output directories and service lifecycle | existing snapshot_path/cache_path/temp_path, paths.*, E3 parents and drain/close settings | canonical project-root containment and existing owned-process teardown unchanged; no weights moved | same profiles and generated overlays | harness lifecycle/cleanup, embedding/Gemma suites; no model load in doubles | configurable (unchanged); containment safety-bound |

Every retained changed-path literal belongs to these rows: safe directory/path/hash/class grammars, 128-class-name/16-chain diagnostic bounds, no links/no fallback/exclusive ownership are safety-bound or protocol-bound; approved family constants and frozen digests are artifact-bound; explicit input paths are configurable; all fixture bytes, synthetic branch commits/interpreters/CUDA/model-entry sentinels, Git/HTTP/artifact/server doubles and mutant selectors are test-only. No retained defect, ignored changed setting or hidden material resource default. Model verification is not relaxed.

### Checks, exact commands and evidence

Canonical read-only interpreter: D:/Project_github/Enhance_Diffusion_model_pipeline/.venv/Scripts/python.exe; pip 25.0.1 from that environment. Installed check versions: Pydantic 2.13.5, pytest 9.1.1, xdist 3.8.0, Ruff 0.16.7, Flake8 7.3.0, mypy 2.3.1; Git 2.55.0.windows.3. No install or dependency change.

All pytest invocations set PYTHONNOUSERSITE=1, PYTHONDONTWRITEBYTECODE=1, forward-slash PYTHONPATH and -o pythonpath to the selected worktree/copied source. E3 test modules assert package origins during collection and run an origin case; fresh profile subprocesses assert their own origin. TEMP/TMP, basetemps, Hypothesis and tool caches are task-local; CUDA_VISIBLE_DEVICES=-1 and HF_HUB_OFFLINE/TRANSFORMERS_OFFLINE are set. The full requested selection also sets HF_DATASETS_OFFLINE. No model/GPU/provider/network call was made. Early pytest used the repository's default pytest metadata cache; final E3 calls explicitly set cache_dir under e3fix4; no shared pre-existing cache was deleted.

```powershell
# cwd: this worktree
$python = 'D:/Project_github/Enhance_Diffusion_model_pipeline/.venv/Scripts/python.exe'
$env:PYTHONNOUSERSITE = '1'
$env:PYTHONDONTWRITEBYTECODE = '1'
$env:PYTHONPATH = 'D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/worktrees/r3-a2-digest-v2/src'
$env:MYPYPATH = $env:PYTHONPATH
$env:TEMP = "$PWD/.tmp/e3fix4/temp"
$env:TMP = $env:TEMP
$env:HYPOTHESIS_STORAGE_DIRECTORY = "$PWD/.tmp/e3fix4/hypothesis"
$env:RUFF_CACHE_DIR = "$PWD/.tmp/e3fix4/ruff"
$env:CUDA_VISIBLE_DEVICES = '-1'
$env:HF_HUB_OFFLINE = '1'
$env:TRANSFORMERS_OFFLINE = '1'
$env:HF_DATASETS_OFFLINE = '1'
# Full requested bounded selection: exact paths retained in reports/test-scope.txt.
$tests = @(rg --files tests/unit | Where-Object { $_ -match 'embedding|gemma|test_cli\.py|test_cli_dependency_profiles|test_model_artifacts' }) + @('tests/unit/test_e3_tracked_inputs.py')
& $python -m pytest @tests -o pythonpath=$env:PYTHONPATH -n 2 --basetemp=.tmp/e3fix4/final -q
# Only the failing/changed artifact, profile-entry and binding selection was rerun.
& $python -m pytest tests/unit/test_e3_tracked_inputs.py tests/unit/test_cli_dependency_profiles.py tests/unit/test_embedding_gemma2_artifacts.py tests/unit/test_qwen_embedding_artifacts.py -o pythonpath=$env:PYTHONPATH -n 2 --basetemp=.tmp/e3fix4/delta -q
# Final parent/child/config-preflight bytes:
& $python -m pytest tests/unit/test_e3_tracked_inputs.py tests/unit/test_embedding_comparison.py tests/unit/test_embedding_comparison_child.py -o pythonpath=$env:PYTHONPATH -o cache_dir=.tmp/e3fix4/pytest-cache -n 2 --basetemp=.tmp/e3fix4/preflight-final -q
# Initial static round: changed Python paths plus both new Python files.
$files = @(git diff --name-only -- '*.py') + @('src/image_correction/tracked_inputs.py','tests/unit/test_e3_tracked_inputs.py')
& $python -m ruff format @files
& $python -m ruff check --fix @files
& $python -m flake8 @files
& $python -m mypy --cache-dir .tmp/e3fix4/mypy src/image_correction scripts/r3_e3_compare_embeddings.py tests/unit/test_embedding_comparison.py tests/unit/test_embedding_comparison_child.py tests/unit/test_e3_tracked_inputs.py
```

| Check | Actual result / report under .tmp/e3fix4/reports |
|---|---|
| First E3 integration | 168 passed, five old Popen fixtures intercepted Git; fixed with a labelled Git double. initial.txt. Subsequent second/third rounds passed 173/179 as tracked tests were added. |
| Requested full embedding/Gemma/CLI/model-artifact/E3 selection | 814 passed, eight failures, three skips, two Starlette deprecation warnings; pytest-final.txt and test-scope.txt. Five failures were precheck interference with artifact-loader doubles; ordinary reads now remain at the actual loader boundary. Three child fixtures needed the new tracked-input manifest. |
| Corrected artifact/profile-entry/binding selection | 86 passed, two Windows symlink-privilege skips; pytest-delta.txt. All eight earlier failures resolved. The separate Gemma runtime parity case remains skipped in canonical .venv because Transformers 5.19.0 is isolated in the Gemma environment. |
| Final E3 parent/child/config preflight selection | 193 passed in 5.93 s; pytest-preflight-final.txt. Prior 190-pass report pytest-final-e3.txt precedes the last three safe initial-config diagnostic cases. |
| Ruff/format/Flake8/mypy | One full changed-file round and only concrete changed-byte deltas; no unchanged full-scope repetition. Ruff initially fixed four import issues and reported one RUF005; corrected and the affected-file check passed. format.txt/ruff.txt/ruff-delta.txt/flake8.txt/mypy.txt: configured src + tests/script **185 source files, no mypy issues**. |
| Final static deltas | Six files after ordinary-loader/fixture/immutable-commit changes: Ruff/format/Flake8 pass, mypy six source files clean (format-delta.txt, ruff-final-delta.txt, flake8-delta.txt, mypy-delta.txt). Two final preflight/sentinel-removal files: same checks pass, mypy two clean (format-preflight-delta.txt, ruff-preflight-delta.txt, flake8-preflight-delta.txt, mypy-preflight-delta.txt). MYPYPATH always selects this src. Each round checks new bytes due to a concrete fix, not a broad replay. |
| Git/self-review | git diff --check passes; branch/HEAD unchanged; index empty. Reviewed runtime/callers, both families, all tracked input consumers, hash/identity binding, configuration/secret disclosure, lifecycle, tests and docs. No secrets/model files or prior run evidence in the delta. Independent acceptance review remains PM-owned. |

### Historical regression and exactly three targeted mutants

Each uses copied src, matching PYTHONPATH and -o pythonpath with forward slashes, the collection/origin test, -n 0 and owned basetemp. Commands, targets and outputs are in mutants-verified.json and <name>-verified.txt. Original runs failed at fixture setup because pytest requires the basetemp parent to exist; those outputs are retained as invalid setup evidence, never counted as kills. After creating that owned parent, all actual behavioural probes ran. Targets did not change during subsequent preflight/immutable-revision refinements; no old metric/import mutant replay.

| Case | Change / focused selector | Behavioural result |
|---|---|---|
| Historical 6a79df8 (not a mutant) | All tracked base src bytes restored in a copied tree. New tracked_inputs module is test-only observation support, never imported by the base runtime. Current runner supplies only the closed family constant inventory. -k 'ordinary_missing or source_origin' | Both family missing-manifest cases reach the real base CLI/verifier, stop before artifact/model entry, then fail because stderr has no precise path diagnostic: **2 failed, 1 origin passed**. Profiles omit the new binding field to preserve the base schema. |
| M1-parser-raw-hash | Disable the expected raw SHA comparison in model_artifacts.load_artifact_manifest. -k 'read_race or source_origin' | Same-semantic whitespace mutation after selection is admitted by the mutant; both regression assertions kill it: **2 failed, 1 origin passed**. |
| M2-closure-revalidation | Skip the frozen-entry source/staged revalidation loop in the harness. -k 'closure_setup_failure and changed_contract or source_origin' | Changed contract reaches the forbidden consumer rather than raising: **1 failed, 1 origin passed**. |
| M3-stage-cleanup | Remove only the owned staged-input unlink. -k 'tracked_closure_cleanup_on_every_exit or source_origin' | Leak checks kill all five supported exits: **5 failed, 1 origin passed**. |

**not_run:** canonical live command, actual CPU/GPU model load/inference, Gemma interpreter probe (optional allowance unused), GPU/VRAM/port qualification, provider/network calls, downloads/installs, real credentials or service listeners, Linux live, CI/full-repository suite, quality/performance/default switch, independent review, old unrelated mutants, commit/push. No inference or live result is inferred from labelled doubles. Central acceptance docs/status/snapshot remain PM-owned under decision 113; the detailed plan and current continuation state are in this task.

### Exact next live command for the PM (not executed)

Before running: review this delta; commit the exact paths below on r3-a2-digest-v2-20261007; verify all selected tracked config/profile/data/manifest bytes are clean against that commit. Keep the same source_root/PYTHONPATH pairing. Do not copy any manifests into main configs/artifacts, modify main tracked files, relax hashes, or edit runs/r3-e3/20261007T232913.889558Z. Canonical write authority is needed for fresh run evidence and exclusive *.local.yaml/*.local.json files. No new environment install, snapshot copy, credential action or manual staging is required. Preserve the existing offline/loopback/dummy-credential/one-backend/cooldown/graceful-teardown protocol. On failure, stop and preserve new evidence; no retry here.

```powershell
Set-Location D:/Project_github/Enhance_Diffusion_model_pipeline
$env:PYTHONNOUSERSITE = '1'
$env:PYTHONDONTWRITEBYTECODE = '1'
$env:PYTHONPATH = 'D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/worktrees/r3-a2-digest-v2/src'
$env:HF_HUB_OFFLINE = '1'
$env:TRANSFORMERS_OFFLINE = '1'
$env:HF_DATASETS_OFFLINE = '1'
$env:TEMP = 'D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/e3-operator/temp'
$env:TMP = $env:TEMP
$env:PIP_CACHE_DIR = 'D:/Project_github/Enhance_Diffusion_model_pipeline/.cache/pip'
New-Item -ItemType Directory -Path $env:TEMP -Force | Out-Null
& D:/Project_github/Enhance_Diffusion_model_pipeline/.venv/Scripts/python.exe D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/worktrees/r3-a2-digest-v2/scripts/r3_e3_compare_embeddings.py --root D:/Project_github/Enhance_Diffusion_model_pipeline --config .tmp/worktrees/r3-a2-digest-v2/configs/evaluation/r3-e3.example.yaml
```

The PM must verify child logs, tracked-inputs.json source/staged hashes, stdout/stderr failure detail, cleanup reports, profile/manifest removal, descendants/ports/VRAM and fresh measurements from that actual run. This task claims only CPU/source verification.

### Exact paths for one PM commit

18 intended paths, all relative to this worktree; no central acceptance-document or approved artifact-manifest content change:

```text
configs/evaluation/r3-e3.example.yaml
configs/services/embedding-b3-single-gpu.example.yaml
configs/services/embedding-gemma2.example.yaml
scripts/r3_e3_compare_embeddings.py
src/image_correction/cli.py
src/image_correction/config.py
src/image_correction/embedding_comparison.py
src/image_correction/embedding_gemma2_artifacts.py
src/image_correction/knowledge_runtime.py
src/image_correction/managed_embeddings.py
src/image_correction/model_artifacts.py
src/image_correction/qwen_embedding_artifacts.py
src/image_correction/tracked_inputs.py
tasks/R3_E3_EMBEDDING_COMPARISON_TASK.md
tests/helpers/cli_profile_probe.py
tests/unit/test_e3_tracked_inputs.py
tests/unit/test_embedding_comparison.py
tests/unit/test_embedding_comparison_child.py
```

### Cleanup and handoff

Automatic approval review rejected the single native PowerShell cleanup of this task's own .tmp/e3fix4 trees as **blocked by policy**. No deletion ran; no retry, alternate deletion method or escalation was used. **0 bytes reclaimed**; a read-only scan measured **216,177,698 visible bytes in 3,116 files**, excluding credentials/links before traversal (zero such entries found), before writing cleanup.json. Scratch remains at .tmp/e3fix4; small cited reports remain in .tmp/e3fix4/reports. Prior scratch, canonical models/venvs/runs, ledgers and .secrets were untouched. No owned server, worker or test subprocess remains running.

- **Current status:** REVIEWING. CPU/source fix is ready for PM delta review; live/release acceptance remains pending. Branch r3-a2-digest-v2-20261007, HEAD 6a79df8bb3fe821440c2a303688d2504486926f8, 18 unstaged paths including two new Python files, index unchanged; no commit/push.
- **What was already done:** Single-commit branch closure, exclusive manifest staging, both-family raw and semantic verification, precise payload-free diagnostics with unchanged CLI stdout/exit, sibling sweep/configuration audit, final 193 E3 passes, requested broader suites with all observed failures resolved, passing static/delta checks and exactly three killed mutants. Protected PM evidence and canonical tracked files were not modified.
- **What the next agent must do:** Review these 18 paths and cited reports; integrate/commit the selected inputs; update central accepted docs/snapshot once; run the exact canonical command with existing authorization and write authority; inspect staged-input leaks and actual model/lifecycle/quality/performance results. PM may remove the retained owned scratch only through an allowed cleanup path.
- **What must not be repeated:** No live/GPU/provider/network/credential work in this sandbox, main tracked-file patching, root fallback, relaxed manifest verification, historical evidence rebinding, unsupported fixture-setup failures counted as mutant kills, unchanged broad static/mutant replay, cleanup-policy bypass, or implementer commit/push.

## E3 fix 5

### Task brief

- **Task name:** R3-E3 fix 5, accepted P2 classes F1/F2 from R3_E3_REVIEW_FIX4_SOL.md.
- **Responsible role:** implementer; GPT-6.1 Sol, high effort (PM assignment).
- **Task difficulty and assigned model:** high-risk evidence/lifecycle repair; GPT-6.1 Sol assigned by the PM, in this worktree.
- **Reasoning effort and reason:** high; preserve exact consumed-byte authority and ownership through interrupted context entry.
- **Preloaded skills:** none; repository template, review evidence and existing research reused.
- **Objective:** exact frozen-buffer consumption and all-or-nothing staging, including failed entry.
- **Current status:** IMPLEMENTING; branch r3-a2-digest-v2-20261007, base a8a0005; clean initial index/worktree.
- **What was already done:** fix 4 at 3c70601; fresh review reproduced both classes. Read relevant consumers, tests, task template, lessons and parent rules.
- **Scope and affected files:** E3 harness, byte parser/CLI adapters if needed, E3 tests and this task handoff.
- **Expected output / acceptance criteria:** tracked reviewer regressions and sibling sweep; parametrized staging failures; 3-5 killed mutants; bounded CPU and one changed-file static round; no publication.
- **Constraints and security cautions:** canonical read-only .venv; worktree origin and forward-slash paths; all task scratch under .tmp/e3fix5; no live/GPU/model/provider/network/secret access or commit/push.
- **What must not be repeated:** unchanged broad checks, historic inference, fix 4 cleanup attempts, live calls or private evidence rebinding.

### Research required before code

Pure project-owned evidence/lifecycle repair. Inspect raw review probes, all parser consumers, installed Python staging primitives and existing parser validation; no new provider/library/model integration and no network research.

### Research evidence

| Question | Source and version | Form | Finding | Class |
|---|---|---|---|---|
| Which buffers are consumed? | E3 harness, embedding_comparison.py and raw reviewer probes at a8a0005/3c70601 | raw | Initial config and profile/dataset parsers reopen paths independently of bindings. Preserve initial config bytes and freeze all subsequent parser buffers. | source-verified |
| Failed context entry ownership? | staged_input/variant_profile and contextlib ExitStack in Python 3.12.10; review F2 | raw | Cleanup must surround acquisition, write, flush, close and publication before yield. Close failure cannot prevent removal or replace first failure. | source-verified |
| Existing parser and CLI policy? | config.py load_runtime_settings; cli.py doctor/bootstrap at a8a0005 | raw | Reuse validation and offline setup; pass verified bytes directly through the existing parsers. No model/default change. | source-verified |

### Configuration impact

No new deployment choice, profile default or dependency. Affected existing configured paths: ComparisonConfig source_root/dataset/dataset_manifest/sanity_dataset/backends[].profile (embedding_comparison.py; configs/evaluation/r3-e3.example.yaml), generated profile config_path and knowledge.embedding.manifest_binding.path/sha256 (config.py, tracked_inputs.py; both embedding service examples). Their bytes and lifecycle become strictly frozen. Model/provider/device/dtype/RAM/VRAM/workers/batch/inference/seed/retries/deadlines/cache/temp/output remain as validated in fix 4. New input snapshot filenames/hash metadata and atomic staging rules are protocol-bound and safety-bound, never hidden operational defaults.

### Implementation plan

1. Bind the initial comparison buffer to frozen Git bytes before writing effective configuration or entering a variant. Freeze each other tracked input once; evidence copies and parent/child parser consumers use verified run-owned buffers.
2. Reuse one transactional staging helper for manifests and generated profiles. Own the temporary handle before writing, publish without overwrite, clean partial/published owned files on every BaseException and preserve first-error precedence.
3. Track every review probe plus sibling/step faults, source origin and parent/both-family child parser binding. Run selected E3 and embedding/CLI suites; historical regressions at 3c70601 and 3-5 focused mutants.
4. One changed-file Ruff format/check, Flake8 and mypy round (MYPYPATH points here); self-review and complete audit/checks/live-command/commit-path/four-label handoff. Cleanup only owned scratch if allowed.

### Completion report

Pending implementation and checks. Central accepted docs/status/snapshot are PM-owned under decision 113; this section holds current continuation state.

### Work completed and result

F1/F2 repaired as classes. The initial comparison YAML buffer must match the frozen commit even if the branch file is restored later. The eight-file closure is copied once into `run/inputs/<tracked-relative-path>` with the Git-bound hashes. Parent evidence/configuration/dataset/profile consumers use verified buffers; the parent shares one acquired buffer map across all variants. Each child independently verifies its frozen closure and reads/verifies/parses its effective profile once; doctor/bootstrap receive those same profile bytes through the existing production validators. No parser reopens a verified profile/dataset buffer.

One shared staged_input transaction now owns an exclusive private partial through its raw descriptor before buffered acquisition/write, closes it completely, and publishes it with os.link (same directory, atomic no-clobber; no rename/replace operation). The cleanup guard covers entry and body BaseException paths; flush/close failures cannot prevent attempting removal of both owned names. A broken buffered close releases its raw owner. Acquisition identity recovery uses os.stat(descriptor), never ownership inferred from a mutable path. Cleanup compares identities, preserves pre-existing/replaced files, and records cleanup error classes in deterministic owner order without replacing the first failure. Filesystems without hard links refuse and clean the owned partial; no fallback.

Self-review covered all tracked input consumers, both child families, ordinary CLI/config compatibility, raw/semantic artifact approval, path containment and links, staging acquisition/body/close/publication and first-error precedence, deterministic diagnostics, settings/literals, regressions and diff scope. This is Windows CPU/source evidence; independent acceptance and live qualification remain PM-owned.

### Research evidence supplement

| Question | Source and version | Form | Finding | Class |
|---|---|---|---|---|
| Descriptor/stream ownership and publication API | Python 3.12.10 installed Lib/os.py fdopen implementation, Lib/contextlib.py generator entry, os.open/fstat/fdopen/link/close signatures and docstrings; reports/environment.txt | raw | os.open returns an exclusive fd; fdopen wraps that fd via io.open. Ownership precedes buffered writes. ExitStack cannot unwind a generator that failed before yield. Same-directory hard-link publication refuses an occupied destination. No GPU/device/dtype semantics involved. | source-verified; fault tests experiment |
| Identity recovery after acquisition interruption | os.stat(fd) and os.fstat on Python 3.12.10/Windows; test_staging_step_faults_leave_no_owned_files[handle_identity-*] | raw/experiment | Descriptor-based recovery survives injected fstat failure; path identity checks and native fallback remove only the owned object. | experiment |
| Review probes and risk boundaries | tasks/R3_E3_REVIEW_FIX4_SOL.md plus raw .tmp/review-e3fix4/test_review_probes.py; reports/historical-3c70601.txt | raw | All finding probes are tracked and fail on fix 4. Positive real-Git, collision, path and Windows-junction probes remain acceptance controls, not expected historic failures. | source-verified / experiment |

### Sibling sweep and tracked reviewer replay

| Class / consumer or step | Repair / tracked regression | Evidence |
|---|---|---|
| F1 initial config parsed as 297, restored to committed 296 at rev-parse | test_parent_setup_stops_before_any_variant[parsed_config_restored]: bind initial buffer, refuse sha256_mismatch before variant | Fails at 3c70601; passes fix 5 |
| F1 parent closure/evidence and every variant | test_parent_setup_stops_before_any_variant[branch_changes_after_freeze]: mutate all eight branch files after last acquisition; assert no source reread and exact frozen map at real variant boundary | Passes fix 5; no compute |
| F1 both base profiles and synthetic/manifest/sanity dataset | test_frozen_snapshot_consumers_never_reopen_branch_paths: mutate branch files and snapshot path immediately after read; parse retained same-byte buffers; dataset semantic/count checks preserved | Fails at 3c70601; passes fix 5 |
| F1 dataset inference-time consumers | live_variant_request_failure[..., success] requires load_dataset bytes for synthetic and sanity calls | Passes fix 5; M2 killed |
| F1 both effective child profiles | test_child_parses_verified_buffer_after_profile_path_changes, both families; mutate profile path at parser entry and prove frozen bytes survive through bootstrap/composition | Both pass; M4 killed |
| F1 doctor/bootstrap and ordinary settings loader | test_verified_runtime_buffer_is_the_only_parser_input (both profiles), test_cli_passes_frozen_bytes_to_parser (both commands), parser failure gates, unsupported-buffer refusal; ordinary CLI suites | Pass; no file reopen; size/YAML/schema/path gates retained |
| F1 artifacts/contracts/prompts | Approved manifest raw/semantic verification remains unchanged; manifest snapshots are included. Generic closure covers admitted contract/prompt bytes, although no current E3 parser uses them | Both artifact suites and existing tracked-input properties pass; no model read/load |
| F2 buffered close after successful write | test_staging_step_faults_leave_no_owned_files[buffered_close-*], manifests and profile sibling | All six fail on fix 4, pass fix 5 |
| F2 write followed by close failure | [write_and_close-*], both staged kinds; assert exception object identity and removal | All six fail on fix 4, pass fix 5 |
| F2 interrupt during ownership acquisition | [identity_interrupt-*], including persistent injected identity failure with independent native identity fallback | All six fail on fix 4, pass fix 5 |
| F2 all fallible staging stages | 13 stages x OSError/KeyboardInterrupt/CancelledError x manifest/profile = 78 cases: open, handle identity, path identity, buffer acquisition, write, short write, flush, buffered close, close before release, write+close, publish before link, publish after link, body | 78 pass; publication replaces rename and is injected before/after its actual filesystem effect |
| F2 existing-file collision/replacement | Both staged kinds preserve pre-existing bytes; replacement tests preserve foreign inode, clean own private partial, and retain first interrupt with cleanup diagnostics | Pass; old reviewer collision control tracked |
| Path/platform controls from reviewer | Real Git eight-input binding, nine unsafe paths, Windows junction refusal; original property tests | All pass on Windows; Linux live not_run |

### Configuration audit

No material default, model identity, provider, dependency or approved artifact content changed.

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Non-default override or failure test | Retained-literal class |
|---|---|---|---|---|---|
| Selected comparison YAML/source_root | ComparisonConfig.source_root and --config; initial buffer binding | Project containment, safe relative path, equality with frozen Git SHA before effective settings are emitted | configs/evaluation/r3-e3.example.yaml | parsed_config_restored; branch_changes_after_freeze; initial safe-diagnostic cases | configurable; equality safety-bound |
| dataset path/bytes | ComparisonConfig.dataset | Frozen snapshot SHA; existing Record/Query validation, ids/targets/splits/counts | Same E3 profile | frozen_snapshot_consumers; live variant byte-loader assertion; M2 | configurable; N059 closure/count literals artifact-bound |
| dataset_manifest | ComparisonConfig.dataset_manifest | Same-buffer JSON parse and dataset SHA; existing semantic/count checks | Same E3 profile | frozen_snapshot_consumers; snapshot_tampering | configurable; hash artifact-bound |
| sanity_dataset | ComparisonConfig.sanity_dataset | Same-buffer JSONL/label parsing from frozen bytes | Same E3 profile | frozen_snapshot_consumers; live variant byte-loader assertion | configurable |
| Both base profile paths | ComparisonConfig.backends[].profile | Selected-branch containment and frozen SHA; overlay parses returned bytes | Both embedding service examples | parent canonical_profile/missing; eight-input freeze test; overlay override tests | configurable |
| Both effective child profiles | Generated config_path / profile-sha256.json | Exact config_path and SHA, same-buffer load_runtime_settings; every existing schema/path/resource validation retained | Generated configs/evaluation/*.local.yaml | both-family child mutation test; existing child/config/environment tests; M4 | configurable path; binding safety-bound; metadata keys protocol-bound |
| In-memory parser/variant transport | config_bytes and frozen_inputs (Python-only internal parameters) | Ordinary None preserves ordinary loader; bytes keep size/YAML/schema/path validation; unsupported CLI consumers refuse | Doctor/bootstrap adapters; no YAML option or new operational default | both-profile parser tests, both-command CLI tests, size/YAML/schema and unsupported-buffer tests | safety-bound; None protocol-bound |
| Approved manifest path/SHA/family identity | knowledge.embedding.manifest_binding.path/sha256 | Existing grammar, managed-only schema, raw SHA and full approved semantic artifact closure | Both service examples, E3 overlay | both-family bootstrap/artifact tests and existing profile assembly tests | configurable path; SHA/approved identity artifact-bound |
| Snapshot path/hash metadata | run/inputs/<safe tracked path>, tracked-inputs.json | Safe path, project containment, no links, read-verify-return one buffer; no source/canonical fallback | Configured output_parent owns run | frozen_snapshot_consumers; snapshot_tampering; real Git eight-input control; M1 | protocol-bound filenames/keys; hashes artifact-bound; checks safety-bound |
| Staged manifest/profile acquisition/publication | Existing configs/evaluation staged names; generated private *.partial | Exclusive O_CREAT/O_EXCL; mode 0o600; fd ownership; closed same-directory os.link publication; no overwrite/fallback | Same existing generated profiles/manifests | 78 step faults, both collision controls, profile evidence failure, M3 | protocol-bound names/.partial suffix; exclusivity/permission/UUID/ownership safety-bound |
| Lifecycle/cleanup diagnostics | Existing run/child/parent evidence | Attempt fd/stream close and both names; retain foreign/pre-existing identities; first failure and deterministic class-only diagnostics | Existing failure.json contract | step faults, replacement/first-interrupt test, all existing teardown paths | safety-bound invariants; cleanup_error_classes key protocol-bound |
| Model family/variant/task/format, provider/paths/endpoints | Existing knowledge.embedding/model_setup/backends schema | Unchanged validated settings and approved artifacts | Both embedding profiles | Selected Gemma/Qwen artifact/config/runtime/managed/CLI tests | configurable; approved artifacts artifact-bound |
| Device topology/dtype/RAM/VRAM, workers/concurrency/batching | Existing ComparisonConfig + knowledge.embedding schema | Unchanged capacities, overrides and environment gates | Same profiles | Existing overlay/child/embedding config and concurrency tests | configurable; no new default |
| Geometry/steps/guidance/strength, token budgets, seed/retries/deadlines | Existing comparison/calibration/embedding settings | Editing geometry not applicable; other validators/values unchanged | Same E3/service profiles | Existing comparison/config tests; no new setting | configurable; no changed literals |
| Cache/temp/output/interpreters | Existing ComparisonConfig path fields and overlay settings | Existing containment/environment/cleanup rules unchanged | Same profiles | Existing overlay/environment/variant tests | configurable; directory admission safety-bound |
| Fault/Git/stream/backend/serving fixtures and data literals | Tests only | Explicit CPU doubles and import origin; no runtime inference values | Synthetic tracked fixtures | Entire selected CPU suite, tracked historical probes and four mutants | test-only |

Retained literals in the changed path are classified above: wire/evidence keys and filenames are protocol-bound; hashes and approved N059 semantics artifact-bound; containment, exclusivity, permissions, identity and cleanup policy safety-bound; selected profile settings configurable; labelled fixture values test-only. No defect or unclassified material default remains in the changed path.

### Commands, checks and actual outcomes

Every pytest invocation used the canonical read-only interpreter, PYTHONNOUSERSITE=1, PYTHONDONTWRITEBYTECODE=1, forward-slash PYTHONPATH and matching -o pythonpath; TEMP/TMP, Hypothesis, pytest caches and basetemps under this worktree/.tmp/e3fix5; CUDA_VISIBLE_DEVICES=-1; -n 2 maximum. Source origin was asserted in collection, standalone environment evidence, dependency-profile children and every copied tree. Pip 25.0.1 / Python 3.12.10 are recorded in reports/environment.txt. No install or inference command ran.

```powershell
$python = 'D:/Project_github/Enhance_Diffusion_model_pipeline/.venv/Scripts/python.exe'
$env:PYTHONNOUSERSITE = '1'
$env:PYTHONDONTWRITEBYTECODE = '1'
$env:PYTHONPATH = ($PWD.Path + '/src') -replace '\\','/'
$env:MYPYPATH = $env:PYTHONPATH
$env:TEMP = $PWD.Path + '/.tmp/e3fix5/temp'
$env:TMP = $env:TEMP
$env:HYPOTHESIS_STORAGE_DIRECTORY = $PWD.Path + '/.tmp/e3fix5/hypothesis'
$env:CUDA_VISIBLE_DEVICES = '-1'
$e3 = @('tests/unit/test_e3_fix5.py','tests/unit/test_e3_tracked_inputs.py','tests/unit/test_embedding_comparison.py','tests/unit/test_embedding_comparison_child.py','tests/unit/test_cli_dependency_profiles.py')
$extra = @('tests/unit/test_cli.py','tests/unit/test_embedding_gemma2_artifacts.py','tests/unit/test_qwen_embedding_artifacts.py','tests/unit/test_embedding_gemma2_config.py','tests/unit/test_embedding_gemma2_backend.py','tests/unit/test_embedding_gemma2_runtime.py','tests/unit/test_managed_embeddings.py','tests/unit/test_knowledge_runtime.py','tests/unit/test_model_artifacts.py')
# Broad selection (selection.txt); final changed E3/script/helper selection (read-once-final.txt).
& $python -m pytest @e3 @extra -o pythonpath=$env:PYTHONPATH -o cache_dir=.tmp/e3fix5/pytest-cache -n 2 --basetemp=.tmp/e3fix5/selection -q
& $python -m pytest @e3 -o pythonpath=$env:PYTHONPATH -o cache_dir=.tmp/e3fix5/pytest-cache -n 2 --basetemp=.tmp/e3fix5/read-once-final -q
# Historical/mutant commands and origins are exact in reports/mutants.json.
& $python .tmp/e3fix5/run_mutants.py
# One full changed-file static round; only new-byte corrections checked thereafter.
$files = @(git diff --name-only -- '*.py') + @('tests/unit/test_e3_fix5.py')
& $python -m ruff format @files
& $python -m ruff check --fix @files --cache-dir .tmp/e3fix5/ruff
& $python -m flake8 @files
& $python -m mypy --cache-dir .tmp/e3fix5/mypy @files
```

| Check | Actual outcome / report under .tmp/e3fix5/reports |
|---|---|
| First E3 integration | 177 passed, 16 expected fixture/schema-transition failures; initial.txt. Updated old fixtures to create snapshots/profile hashes and pass verified CLI bytes. No failure counted as acceptance. |
| Broad requested selection | 632 passed, 3 child dependency-profile failures, 4 skips; selection.txt. The 3 failures identified an unwanted cryptography import in lightweight child preflight and missing snapshot fixture metadata; both corrected. |
| Corrected E3/dependency-profile selection | 301 passed; delta.txt. Resolves all 3 broad-selection failures. |
| Added child/parser/first-error tests | 310 passed; final-e3.txt. Concrete fd-identity cleanup strengthening and fixture type correction then passed 124 focused cases; post-static-delta.txt. |
| Final read-once parent/variant bytes | 311 passed in 20.45 s; read-once-final.txt. Added CLI unsupported-buffer guard subsequently passed 1 focused test (103 deselected); cli-buffer-guard.txt. No unchanged broad replay. |
| Ruff format/check and Flake8 | One 9-file round: 3 formatted, Ruff pass, Flake8 clean; format.txt/ruff.txt/flake8.txt. Final script/parent-test bytes only: 2 formatted, Ruff pass, Flake8 clean; *-read-once-delta.txt. |
| mypy with worktree MYPYPATH | One 9-file round found one missing None assertion in the new child fixture; mypy.txt. Corrected child fixture + script: 2 files clean; mypy-delta.txt. Final script + parent test: 2 clean; mypy-read-once-delta.txt. Repeats were only concrete changed-byte deltas. |
| Last CLI guard test static delta | Only the subsequently added test bytes: format check, Ruff, Flake8 and mypy pass (1 source file); *-guard-delta.txt. No full-scope repetition. |
| Self-review/Git | git diff --check passes; no secrets/model manifests/dependencies or prior run evidence in intended diff. 10 uncommitted intended paths, index empty; branch/HEAD unchanged. No commit/push. |

The four broad skips are explicitly: isolated Transformers 5.19.0 Gemma parity case; Qwen and Gemma filesystem-symlink privilege cases; knowledge-runtime symlink privilege case. The newly tracked Windows junction control passes. These skips are not inferred passes.

### Historical regressions and four targeted mutants

Every copied tree sets forward-slash PYTHONPATH and matching -o pythonpath to its own src, E3_RUNNER_PATH to its own harness, -n 0, and its own basetemp below .tmp/e3fix5. Each standalone/pytest origin assertion passed. Reports/mutants.json retains exact commands, selectors, exit codes and origins; all exit codes are 1 from behavioural regression failures, never collection/setup failures. The historic tree is extracted from git archive 3c70601 (src and harness only; no secrets). Mutants copy only current src and change one targeted harness behavior.

| Case | Target / selector | Actual result |
|---|---|---|
| Historical 3c70601 | Initial parsed-config/restored-file probe; snapshot no-reopen probe; close/write-close/acquisition probes for both kinds and all three BaseException classes | 20 failed, 2 origin checks passed, 121 deselected; historical-3c70601.txt. These are the expected fix 4 wrong-result failures. |
| M1-buffer-hash | Remove verified_buffer SHA comparison; snapshot_tampering + origin | Killed: 1 failed, 1 passed; M1-buffer-hash.txt |
| M2-dataset-path | Reopen paths[dataset] instead of consuming dataset_bytes at inference-time parser; successful labelled run_variant + origins | Killed: 1 failed, 2 passed; M2-dataset-path.txt |
| M3-entry-unlink | Omit shared owned-name cleanup; close/write-close/acquisition faults + origin | Killed: 18 failed, 1 passed; M3-entry-unlink.txt |
| M4-child-buffer | Discard verified profile_bytes before child settings parse; both-family path-change probe + origin | Killed: 2 failed, 1 passed; M4-child-buffer.txt |

The last parent buffer-sharing refinement did not change any mutant target or its killing assertion; unchanged mutants were not replayed. Positive reviewer controls (Git/path/junction/collision) pass rather than fail at the old commit by design. Old untracked reviewer probes are superseded by the tracked tests; no broad old metric/identity mutant replay.

**not_run:** live command, GPU/model/provider/network calls, actual CPU inference, artifact loads/downloads/installs, real credential access, actual listeners, Linux live/CI/full repository suite, GPU resource/lifecycle/quality/performance acceptance, independent review, default switch, commit/push, old unrelated mutants. No doubles are reported as live qualification.

### Unchanged next live command (PM only; not executed)

Use the fix 4 operator setup unchanged, after independent review and one PM commit of these paths. Verify selected tracked inputs are clean against that commit. Existing failed runs remain immutable; no main manifest copy or manual staging is required. Hard-link staging requires a filesystem supporting same-directory links; unsupported publication refuses precisely and cleans its owned partial.

```powershell
Set-Location D:/Project_github/Enhance_Diffusion_model_pipeline
$env:PYTHONNOUSERSITE = '1'
$env:PYTHONDONTWRITEBYTECODE = '1'
$env:PYTHONPATH = 'D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/worktrees/r3-a2-digest-v2/src'
$env:HF_HUB_OFFLINE = '1'
$env:TRANSFORMERS_OFFLINE = '1'
$env:HF_DATASETS_OFFLINE = '1'
$env:TEMP = 'D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/e3-operator/temp'
$env:TMP = $env:TEMP
$env:PIP_CACHE_DIR = 'D:/Project_github/Enhance_Diffusion_model_pipeline/.cache/pip'
New-Item -ItemType Directory -Path $env:TEMP -Force | Out-Null
& D:/Project_github/Enhance_Diffusion_model_pipeline/.venv/Scripts/python.exe D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/worktrees/r3-a2-digest-v2/scripts/r3_e3_compare_embeddings.py --root D:/Project_github/Enhance_Diffusion_model_pipeline --config .tmp/worktrees/r3-a2-digest-v2/configs/evaluation/r3-e3.example.yaml
```

Inspect the fresh run's frozen inputs, profile hashes, parent/child evidence and cleanup, descendants/ports/VRAM and real measurements. Source/CPU checks here do not establish those live results.

### Exact paths for one PM commit

```text
scripts/r3_e3_compare_embeddings.py
src/image_correction/cli.py
src/image_correction/config.py
src/image_correction/embedding_comparison.py
tasks/R3_E3_EMBEDDING_COMPARISON_TASK.md
tests/helpers/cli_profile_probe.py
tests/unit/test_e3_fix5.py
tests/unit/test_e3_tracked_inputs.py
tests/unit/test_embedding_comparison.py
tests/unit/test_embedding_comparison_child.py
```

### Cleanup and handoff

A native PowerShell metadata inventory checked the agent-owned .tmp/e3fix5 targets for containment and links, skipping any protected directory before traversal: 22 targets, 226,597,381 visible bytes, 0 links, 0 protected directories. Small reports are under .tmp/e3fix5/reports; cleanup-inventory.json records exact owned targets. Automatic approval review rejected the single native PowerShell Remove-Item -LiteralPath cleanup as "blocked by policy" before process creation. No deletion ran, no alternate method/escalation/retry was attempted: **0 bytes reclaimed**, scratch retained. Shared .tmp/tests fixture paths were not deleted because this agent did not register their ownership; no time-based deletion of shared trees. Prior .tmp/e3fix4 and reviewer scratch, models, environments, secrets and runs were untouched by cleanup. All test/mutant processes started here completed; no owned server was started.

- **Current status:** REVIEWING. Fix 5 is ready for PM CPU/source delta review; no independent/live/release acceptance claimed. Branch r3-a2-digest-v2-20261007, HEAD a8a000542fba4df2b209113bd26e74b9362312ec; 10 intended uncommitted paths, empty index; no commit/push. Cleanup policy rejection is a retained-scratch limitation.
- **What was already done:** F1 same-buffer binding for parent/variants/both children and dataset/profile consumers; F2 shared transactional staging, first-error cleanup and collision/replacement controls; all reviewer probes tracked, 78 step faults, row-by-row audit/sweep, broad tests with failures fixed by focused deltas, static checks, 20 expected historical failures and four killed mutants.
- **What the next agent must do:** Review only this delta and small reports; obtain independent acceptance; make one PM commit of the exact paths; update central acceptance docs/status/snapshot once under decision 113; run the unchanged live command with existing authorization and canonical write authority; verify actual lifecycle/quality/performance. Remove retained task scratch only through an allowed policy path.
- **What must not be repeated:** No live/GPU/provider/network/real-secret work in this sandbox, relaxed artifact hashes, canonical input fallback, main manifest copying, prior-evidence rebinding, unchanged broad static/mutant replay, policy bypass, shared-temp deletion by date, or implementer commit/push.

## E3 fix 6

### Task brief

- **Task name:** R3-E3 fix 6, G1 P1 data-loss class and G2 P3 ordered diagnostics; PM triage accepts both. G1 final-name race is a round-1 review miss, not an implementer-only failure.
- **Responsible role:** PM/implementer; no delegated implementation or independent acceptance in this attempt.
- **Task difficulty and assigned model:** high-risk filesystem ownership repair; GPT-6.1 Sol as assigned by the user.
- **Reasoning effort and reason:** high, as assigned; preserve ownership across identity/deletion races and BaseException unwinding.
- **Preloaded skills:** none; repository task template, review evidence and primary API docs used.
- **Objective:** delete staged files only through an operation bound to the created object; otherwise retain/report. Preserve first failure and attempt every owner.
- **Current status:** IMPLEMENTING; branch r3-a2-digest-v2-20261007, base HEAD 20d8288, fix 5 8d2fd7f, clean initial worktree.
- **What was already done:** read fix 5 handoff and failed Sol review; reproduce via tracked boundary regressions, reuse prior buffer-binding work.
- **Scope and affected files:** E3 harness, new explicit cleanup platform adapter, tracked cleanup regressions and this task.
- **Expected output / acceptance criteria:** both consumers/names/exits/boundaries, nested diagnostics, cleanup fault table, identity mismatch retention, sibling sweep, 3-5 adapter mutants, scoped E3/static checks.
- **Constraints and security cautions:** read-only canonical Python 3.12 .venv; worktree import origin; .tmp/e3fix6 owns caches/temp/basetemps; <=2 workers. No live inference/GPU/model/provider/credential access, installs, commit or push. Documentation lookup required by assignment is read-only research.
- **What must not be repeated:** pathname unlink after identity check, hidden fallback, secondary overwrite, unowned scratch deletion, unchanged broad mutant/check replay.

### Research required before code

Verify Win32 CreateFileW sharing/access/flags, FILE_ID_INFO/GetFileInformationByHandleEx, SetFileInformationByHandle FileDispositionInfo, CloseHandle and Python 3.12 ctypes/msvcrt signatures. Verify POSIX shared-directory residual and all E3-called staging/scratch helpers. Keep the created object alive to exclude file-ID reuse while aliases can be replaced.

### Research evidence

| Question | Primary source/version | Form | Finding | Class |
|---|---|---|---|---|
| Open/sharing | [CreateFileW](https://learn.microsoft.com/en-us/windows/win32/api/fileapi/nf-fileapi-createfilew), Microsoft Win32 current docs, read 2026-10-08 | raw | HANDLE result, INVALID_HANDLE_VALUE failure; DELETE access 0x10000; OPEN_EXISTING 3; OPEN_REPARSE_POINT 0x200000; excluding FILE_SHARE_DELETE prevents delete/rename while handle lives. | documented |
| Stable full identity | [GetFileInformationByHandleEx](https://learn.microsoft.com/en-us/windows/win32/api/winbase/nf-winbase-getfileinformationbyhandleex), [FILE_ID_INFO](https://learn.microsoft.com/en-us/windows/win32/api/winbase/ns-winbase-file_id_info), Win32 | raw | FileIdInfo 18 returns ULONGLONG volume serial and 16-byte ID; compare both. 64-bit BY_HANDLE identity is not guaranteed unique on ReFS. Retain a metadata handle until all cleanup completes to exclude ID reuse. | documented / design reasoning |
| Handle deletion | [SetFileInformationByHandle](https://learn.microsoft.com/en-us/windows/win32/api/fileapi/nf-fileapi-setfileinformationbyhandle), [FILE_DISPOSITION_INFO](https://learn.microsoft.com/en-us/windows/win32/api/winbase/ns-winbase-file_disposition_info), [enum](https://learn.microsoft.com/en-us/windows/win32/api/minwinbase/ne-minwinbase-file_info_by_handle_class), Win32 | raw | BOOL(HANDLE, enum, LPVOID, DWORD); FileDispositionInfo 4 uses one-byte BOOLEAN DeleteFile. No DELETE_ON_CLOSE at acquisition, no POSIX replacement-disposition flags. Delete only after identity check on same delete handle. | documented |
| ABI/lifecycle | [ctypes Python 3.12](https://docs.python.org/3.12/library/ctypes.html), [msvcrt](https://docs.python.org/3.12/library/msvcrt.html), [CloseHandle](https://learn.microsoft.com/en-us/windows/win32/api/handleapi/nf-handleapi-closehandle) | raw | WinDLL/use_last_error, explicit argtypes/restype, pointer-width HANDLE, get_osfhandle(fd); CloseHandle BOOL with last-error on failure. No device/dtype/inference. | documented |
| POSIX / unsafe shared namespace | [os Python 3.12](https://docs.python.org/3.12/library/os.html#os.unlink); staged_input and b3_cluster_smoke at 20d8288 | raw | dir_fd does not bind a shared final name to an inode. No enforced private namespace exists here; retain/report without deletion on adapters lacking binding. | documented / source-verified |
| Review probes / nesting | tasks/R3_E3_REVIEW_FIX5_SOL.md at 20d8288 | raw | Eight after-observation substitutions delete replacements; outer metadata assignment loses inner PermissionError. | source-verified review evidence |

### Configuration impact

No new model/provider/device/resource/concurrency/inference/deadline/dependency choices. Existing generated profile/manifest paths under configs/evaluation (ComparisonConfig/backend profiles and manifest_binding schema) retain their admission/publication behavior. Cleanup lifecycle gains an explicit platform adapter and retained_files fixed-reason report; native flags/ABI constants are protocol-bound, object identity/liveness/delete-sharing rules safety-bound. Platforms without an ownership-bound removal API retain and report shared staged names, never pathname-delete. Existing cache/temp/output configuration and live model profiles remain unchanged. B3 recursive scratch cleanup is inspected as a sibling: E3 must not call it unless it meets the same binding invariant.

### Implementation plan

1. Keep template/impact/research here before runtime edits; use this task-specific plan under parent decision 113 (central acceptance docs/status/snapshot remain PM-owned).
2. Implement explicit native Windows adapter with live identity keeper and same-handle deletion; unsupported/shared POSIX namespace adapter retains. Integrate ordered, payload-free retention diagnostics and all-owner teardown.
3. Track review boundary/control probes and nested faults; sweep publication/removal helpers including B3 remove; refuse unsafe sibling cleanup from E3.
4. Run scoped CPU E3/tests touched, historical fix-5 replay, 3-5 adapter mutants and one changed-file static round. Self-review, finish audit/sweep/commands/handoff, clean only owned scratch if allowed.

### Completion report

Implementation and scoped checks completed; see the result, audit and handoff below. No independent acceptance or live qualification claimed.

### Work completed and result

G1/G2 fixed within the E3 delta; **REVIEWING / ready for fresh independent delta review**, not live acceptance. Windows records the volume serial plus full 128-bit file ID from the original descriptor, verifies a metadata keeper against it, and holds the keeper through teardown (prevents file-ID reuse). Each alias is opened with DELETE access and no FILE_SHARE_DELETE, verified on that handle and disposed through that same handle. No pathname deletion fallback remains in E3. Acquisition failures retain when binding is unavailable. Cleanup attempts descriptor, buffered/raw owner, published name, partial name and keeper despite BaseException, preserving the first exception and appending ordered nested classes/retained records.

Fail-closed residuals are explicit: the POSIX/other adapter does not establish an exclusive directory-fd namespace for these shared names, so it retains/reports both and raises a cleanup refusal rather than claiming successful cleanup. No POSIX unlink implementation or Linux acceptance is claimed. B3's shared recursive remover is unchanged for other callers; E3 no longer calls it, reporting scratch_removed_bytes=0 and each scratch_retained tree/reason. This retains disposable TLS material and configured cache/temp trees on a live E3 run; operators must inspect the report and use separately authorized safe cleanup. No deployment default or automatic alternative was introduced.

Self-review: same-handle identity/deletion, full volume+ID comparison and keeper liveness, reparse-point open, missing-name handling, failed capture, first-error identity, all-owner/nested error order, safe diagnostic values, publication/collision controls, shared B3 boundary, configuration/literal inventory, source-origin binding, tests/mutants and diff scope. Central acceptance docs/status/snapshot/research-note index/lessons remain PM-owned under parent decision 113; this task owns the attempt plan and continuation state. The recurring lesson for acceptance: an identity observation is not authority for a later pathname deletion; bind the operation or retain.

### Research evidence supplement

| Question | Source/version | Form | Finding | Class |
|---|---|---|---|---|
| Native ABI and two aliases | Python 3.12.10 / Windows x64 canonical .venv; NativeWindowsApi smoke and test_native_abi_signatures | experiment | 24-byte FILE_ID_INFO, one-byte disposition, pointer-width HANDLE and DWORD/BOOL signatures; both real hard-link names disappear after keeper close. | experiment (Windows CPU filesystem only) |
| Replacement boundary / ID reuse | test_cleanup_replacement_survives, both consumers/names/exits/boundaries; held keeper | raw tests | Before-cleanup real replacements retain bytes/identity and report identity_mismatch; after-handle-observation replacement is denied. Keeper keeps original object alive even after both names are replaced. | experiment / documented design reasoning |
| Historical G1/G2 | copied harness from 8d2fd7f; git diff 8d2fd7f HEAD -- src scripts is empty | raw tests | All 8 after-observation G1 cases and G2 interrupt fail historically; 8 before controls, G2 no-primary and source origin pass. New adapter is test-only observation support in that tree; historic runtime never imports it. | experiment |
| Unbound platforms / scratch | RetainingFileOwner; run_variant; B3 OwnedScratch.remove at 20d8288 | raw source and labelled contracts | No private POSIX fd namespace established: retain/report. E3 never invokes B3 rmtree; scratch reports name its retained trees. | source-verified / CPU contract |

### Sibling sweep

| Operation / owner | Inspected paths | Resolution / evidence |
|---|---|---|
| Published and partial file deletion, manifest | staged_input / tracked_inputs in scripts/r3_e3_compare_embeddings.py | Both aliases use WindowsFileOwner.remove; native after-observation and before-replacement tests, normal/interrupt exits. |
| Published and partial profile deletion | variant_profile -> staged_input, base and effective profile consumers | Same adapter; both names/consumers covered by G1 and cleanup-step faults. Existing profile-identity double replaced by a real substitution. |
| Publication | staged_input os.link(partial, path) | No-clobber publication retained; descriptor/keeper bind created identity. Never unlink a collision or substituted alias. Existing link-before/link-after faults/collision/buffer-binding gates pass. Unsupported hard links refuse. |
| replace / rename / rmdir / unlink in changed E3 runtime closure | E3 harness and new adapter | No filesystem replace/rename/rmdir/unlink call remains. dataclasses.replace and string.replace are value operations. Delete disposition is only destructive file API. |
| B3 recursive removal reached by E3 | src/image_correction/b3_cluster_smoke.py:806-825, OwnedScratch.remove -> shutil.rmtree | Preflight/rmtree has no object binding; E3 call removed, trees retained/reported. Other B3 callers unchanged and outside this attempt. Seven variant outcomes verify report and retained directory. |
| B3 creation helpers reached by E3 | OwnedScratch.create/add_tree/write, generate_material, no_links/directory_identity | Exclusive create-only writes/tree creation; no rename/replace/unlink/rmdir. E3 does not infer removal authority from these path observations. |
| Dataset authoring sibling | scripts/r3_e3_build_dataset.py | No unlink/rmdir/rename/filesystem replace; string transliteration only. Unchanged, not executed. |
| Test cleanup / scratch | tests/unit/test_e3_fix6.py and embedding comparison fixtures; own .tmp/e3fix6 inventory | Replacement operations act on labelled test-owned files. Windows junction control tears down its test-owned junction in the existing tracked test. Shell scratch cleanup refused by policy; no bypass. |

### Cleanup fault-injection table

| Step | Tracked test / outcomes | Expected invariant |
|---|---|---|
| Open/fstat/path identity/fdopen/write/short write/flush/buffer close/publication/body | test_e3_fix5.test_staging_step_faults_leave_no_owned_files, 13 steps x 3 errors x 2 consumers = 78 cases | Original BaseException retained; all recoverable owned files cleared on Windows. |
| Keeper capture open/identity | test_capture_failure_closes_keeper_when_acquired, 2 cases | No disposition without bound identity; acquired keeper closes. |
| Native removal open/identity/disposition/close | test_adapter_cleanup_step_faults, 4 x 3 = 12 cases | First exception identity; delete handle closes on identity/disposition failure; keeper still attempted. |
| Transaction removal open/identity/disposition/close/keeper close | test_transaction_attempts_each_cleanup_owner, 5 x 3 x 2 names x 2 consumers = 60 cases | Both alias removals attempted in order; first body interrupt survives; classes and retained paths reported. Fault doubles close real handles before raising close faults. |
| Identity recovery / raw descriptor close / fallback raw stream close | test_failed_entry_cleanup_descriptor_and_raw_faults, 3 x 3 = 9 cases | First failed-entry interrupt survives; each secondary class appended; no owned file remains. |
| Disposition plus close failure | test_disposition_and_close_faults_keep_first_error | Original interrupt wins, close PermissionError appended. |
| Nested owners, with / without primary | test_nested_cleanup_appends_ordered_secondary_classes; selected-error metadata test | Inner then outer classes appended; pre-existing nested metadata preserved. |
| Identity mismatch / volume mismatch / full identity property | test_identity_mismatch_retains_and_never_disposes, test_volume_serial_is_part_of_identity, Hypothesis full-identity invariant | Delete only full matching identity; mismatches retain. |
| Unavailable binding / retained reporting | test_unbound_platform_retains_without_path_deletion and four unbound transaction cases | Retain both paths/reasons, normal refusal or unchanged original interrupt. |

### Configuration audit

No new service/backend/profile/resource default. Unchanged operational rows reuse the fix 5 audit; each affected cleanup value is inventoried below. Every retained literal in the changed runtime path is assigned one category.

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Override/failure test | Retained-literal class |
|---|---|---|---|---|---|
| Generated manifest/profile path | ComparisonConfig/backends[].profile; knowledge.embedding.manifest_binding.path; generated config_path | Existing root/configs containment, no links, byte/hash binding | E3 and both embedding service examples, unchanged | Both consumers with custom test paths; existing collision/profile admission/buffer tests | configurable |
| Partial suffix, generated evidence keys, error/report keys | staged_input, failure_reason and Removal schema | Exclusive creation; fixed schema/fixed reason codes; no arbitrary error payload | Generated .partial/profile.yaml/profile-sha256.json/failure.json/cleanup.json | G1/G2/unbound/report controls | protocol-bound |
| O_CREAT/O_EXCL/O_WRONLY, mode 0o600, UUID private name and created=False gate | Existing internal staging ownership | Never claim ownership after unsuccessful open; no-clobber link | Same profiles; no setting | 78 existing step faults and collision tests | safety-bound |
| DELETE=0x10000, SHARE_READ_WRITE=3, SHARE_ALL=7, OPEN_EXISTING=3, OPEN_REPARSE_POINT=0x200000 | NativeWindowsApi / WindowsFileOwner ABI constants | Microsoft API signatures; no delete disposition at acquisition | Explicit Windows adapter | Native boundary/ABI tests and M3; before-replacement controls | protocol-bound |
| FileIdInfo=18, FileDispositionInfo=4, missing Win32 errors 2/3 | NativeWindowsApi API enum and error allowlist | Exact documented information class; only missing names treated absent | Windows adapter | Native two-alias smoke, ABI and fault tests | protocol-bound |
| UInt64 volume, 16-byte ID, pointer HANDLE, UInt32 DWORD, Int32 BOOL, UInt8 BOOLEAN, disposition 1 | ctypes structures/signatures | Same ABI size/identity comparison, documented flags | Windows adapter | ABI/full identity/volume tests, M1/M2 | protocol-bound |
| Keeper access 0, keeper lifetime and full-identity equality, absence of delete sharing | FileOwner acquisition/removal lifecycle | Original fd still live at capture; keeper verified and held until both aliases attempted; same-handle disposition only | Automatic platform adapter, never a deployment option | Capture/native boundary/full identity/fault tests; four mutants | safety-bound |
| None ownership/handle/first-error sentinels | FileOwner and transaction internal state | Missing binding refuses; first error preserved | Shared transaction | Capture failure and all-owner fault tests | safety-bound |
| Unbound POSIX/other shared namespace retention | file_owner platform adapter | No fstatat/pathname-unlink fallback; both names retained and reported | Explicit unsupported cleanup path | Unbound file/transaction tests | safety-bound |
| Ordered e3_cleanup_errors / e3_retained_files aggregation | append_cleanup_errors + failure_reason | Append existing and new nested metadata in owner order | failure.json | G2 with/without primary and selected-error metadata | protocol-bound |
| Scratch removal 0 and retained tree reason | run_variant cleanup.json; configured cache_parent/temp_parent trees | Never call unsafe B3 remover from E3; retain/report exact registered paths | Existing E3 profile unchanged | Seven variant outcomes plus forbidden-remover check | safety-bound (zero); protocol-bound (report reason) |
| Model family/variant/task/format/provider/paths/endpoints | Existing embedding/comparison schemas | Unchanged, no load or external call | Both service profiles and E3 example | Existing E3 profile/overlay/child tests in 406-pass selection | configurable; immutable approved hashes artifact-bound |
| Device topology/dtype/RAM/VRAM/workers/concurrency/batch | Existing embedding/comparison schemas | Unchanged validators, no ignored option added | Same profiles | Existing override/child/E3 contracts | configurable |
| Geometry/steps/guidance/strength/seed/token budgets | Existing schemas; editor geometry not applicable to this repair | No new literal/default | Same profiles | Existing profile/comparison tests | configurable |
| Retries/deadlines/cache/temp/output/interpreters | Existing ComparisonConfig and path validation | Unchanged; only cleanup safety differs | E3 example and test-local overrides | Existing comparison/child/config tests; scratch-retention report | configurable |
| Existing fixed diagnostic allowlist/MAX_FAILURE_CHAIN | failure_reason | Payload-free projection and bounded chain unchanged | failure.json | Existing exception diagnostic tests; G2 report tests | safety-bound |
| All fixture vectors, paths, fault messages, synthetic identities and ABI double handles | Labelled tests only | Test-owned files, explicit CPU doubles and origin assertions | No deployment profile | 415 distinct scoped cases; historical/mutant runs | test-only |

### Commands, checks and mutants

Canonical interpreter: D:/Project_github/Enhance_Diffusion_model_pipeline/.venv/Scripts/python.exe, Python 3.12.10 x64; pip 25.0.1. Smoke verified interpreter/import origin. No dependency install or environment mutation. Each pytest/copy child asserted its selected image_correction origin; maximum -n 2, mutant/historical -n 0. TEMP/TMP, Hypothesis, pytest/Ruff/mypy caches and basetemps all under this worktree/.tmp/e3fix6. Full copied commands/origins/exit codes are in reports/mutants.json.

```powershell
$python = 'D:/Project_github/Enhance_Diffusion_model_pipeline/.venv/Scripts/python.exe'
$env:PYTHONNOUSERSITE = '1'
$env:PYTHONDONTWRITEBYTECODE = '1'
$env:PYTHONPATH = ($PWD.Path + '/src') -replace '\\','/'
$env:MYPYPATH = $env:PYTHONPATH
$env:TEMP = $PWD.Path + '/.tmp/e3fix6/temp'
$env:TMP = $env:TEMP
$env:HYPOTHESIS_STORAGE_DIRECTORY = $PWD.Path + '/.tmp/e3fix6/hypothesis'
$env:RUFF_CACHE_DIR = $PWD.Path + '/.tmp/e3fix6/ruff-cache'
$env:CUDA_VISIBLE_DEVICES = '-1'
$env:HF_HUB_OFFLINE = '1'
$env:TRANSFORMERS_OFFLINE = '1'
$env:HF_DATASETS_OFFLINE = '1'
$e3 = @('tests/unit/test_e3_fix6.py','tests/unit/test_e3_fix5.py','tests/unit/test_e3_tracked_inputs.py','tests/unit/test_embedding_comparison.py','tests/unit/test_embedding_comparison_child.py')
& $python -m pytest @e3 -o pythonpath=$env:PYTHONPATH -o cache_dir=.tmp/e3fix6/pytest-cache -n 2 --basetemp=.tmp/e3fix6/final -q
& $python -m pytest tests/unit/test_embedding_comparison.py -k live_variant_request_failure -o pythonpath=$env:PYTHONPATH -o cache_dir=.tmp/e3fix6/pytest-cache -n 2 --basetemp=.tmp/e3fix6/retention-report -q
& $python -m pytest tests/unit/test_e3_fix6.py -k failed_entry_cleanup_descriptor_and_raw_faults -o pythonpath=$env:PYTHONPATH -o cache_dir=.tmp/e3fix6/pytest-cache -n 2 --basetemp=.tmp/e3fix6/raw-faults -q
$changed = @('scripts/r3_e3_compare_embeddings.py','src/image_correction/e3_file_cleanup.py','tests/unit/test_e3_fix6.py','tests/unit/test_embedding_comparison.py')
& $python -m ruff check --fix @changed
& $python -m ruff format @changed
& $python -m flake8 @changed
& $python -m mypy --cache-dir .tmp/e3fix6/mypy-cache @changed
# Focused corrections only, after the reported lint/type failures:
& $python -m ruff check scripts/r3_e3_compare_embeddings.py src/image_correction/e3_file_cleanup.py tests/unit/test_e3_fix6.py
& $python -m mypy --cache-dir .tmp/e3fix6/mypy-cache scripts/r3_e3_compare_embeddings.py src/image_correction/e3_file_cleanup.py tests/unit/test_e3_fix6.py
& $python .tmp/e3fix6/run_mutants.py
# The final nine-test raw-cleanup delta received its own test-file-only static check.
git diff --check
```

| Check | Actual result / small evidence under .tmp/e3fix6/reports |
|---|---|
| First new/fix-5 selection | 8 failed, 193 passed; first.txt. Test scheduling hook incorrectly treated missing active handle + selected=None as a cleanup boundary; fixed before further checks. |
| First five-module E3 selection | 8 failed, 390 passed; selection.txt. Seven ScratchDouble cases lacked trees and old path-identity double missed the native boundary; fixtures fixed to real replacement/retained report semantics. |
| Final five-module E3 selection | **406 passed**, no skips, 9.61 s; final.txt. |
| Additional retained scratch report assertions | **7 passed**, 3.54 s; retention-report.txt (same seven tests, assertion delta only). |
| Final raw descriptor/stream cleanup fault delta | **9 passed**, 3.01 s; raw-faults.txt. Total **415 distinct scoped tests passed** across the final selection and this additive delta. |
| Static round | Format reformatted three of four files; Flake8 clean. Ruff initially found 15 issues (6 auto-fixed, 9 line lengths resolved by format); mypy initially found nine dynamic-attribute/optional-path/exception-binding errors. Failed three-file subset corrected: Ruff and mypy pass. Original and corrected reports retained. |
| Additive raw-fault test-only static delta | Ruff/Flake8/mypy pass; format --check identified one with-block layout, manually corrected exactly as reported. No unchanged static replay. Reports *-raw-delta.txt. |
| Historical 8d2fd7f | **9 expected behavioral failures, 10 controls passed**, 4.74 s; historical-8d2fd7f.txt, mutants.json. All eight G1 cases and G2 interrupt fail; no setup/collection failures. |
| M1 identity guard removed | Killed: 1 failed, 1 source-origin passed; M1-identity-guard.txt. |
| M2 volume ignored | Killed: 1 failed, 1 origin passed; M2-volume-ignored.txt. |
| M3 delete sharing enabled | Killed: 17 failed, 12 passed; M3-delete-sharing.txt. Sharing-contract and native scheduling-boundary assertions detect the mutation. |
| M4 pathname unlink fallback | Killed: 6 failed, 11 passed; M4-pathname-fallback.txt. Native handle lock/fault and replacement assertions detect unsafe fallback. |
| Diff hygiene | git diff --check passed; only the five intended paths below changed; HEAD/index unchanged. |

Mutant targets/killing assertions did not change after their runs. Later edits only corrected retained-error formatting and added independent raw-close/scratch-report assertions. No unchanged mutant replay. Raw logs preserve legitimate unexpected failures separately from final acceptance evidence; no successful historical controls are represented as failures.

**not_run:** live command, GPU/model/provider/service network calls, actual CPU model inference, artifact loads/downloads/installs, real credentials or .secrets inspection, actual listeners, Linux live/CI/full repository suite, quality/performance/default switch, independent review, commit/push, unchanged old mutants. Microsoft/Python documentation reads were required research, not a service/provider run. No CPU double is represented as live inference. No POSIX private-directory unlink implementation is claimed.

### Unchanged next live command (PM only; not executed)

The exact Windows command in the E3 fix 5 subsection above is unchanged (canonical root/interpreter, this worktree src and script, --config .tmp/worktrees/r3-a2-digest-v2/configs/evaluation/r3-e3.example.yaml). Run only after review/integration with clean branch inputs. New expectation: staged-file cleanup is bound to Win32 handles; cleanup.json explicitly lists retained B3 scratch trees. Inspect retained paths separately; the E3 command grants no unsafe recursive deletion. POSIX staged cleanup is refused/retained until a private-directory binding is implemented. Prior runs remain immutable.

### Exact paths for one PM commit

```text
scripts/r3_e3_compare_embeddings.py
src/image_correction/e3_file_cleanup.py
tasks/R3_E3_EMBEDDING_COMPARISON_TASK.md
tests/unit/test_e3_fix6.py
tests/unit/test_embedding_comparison.py
```

### Cleanup and handoff

Owned scratch inventory: 15 top-level targets excluding reports, 218,649,229 visible bytes, zero links. Three pytest trees contain 74 protected-name directories and were excluded without traversal (test fixtures only, not inspected); eligible targets total 212,844,411 bytes. Inventory is reports/cleanup-inventory.json. A single native PowerShell Remove-Item -LiteralPath attempt verified absolute root/target containment and link-free metadata; automatic approval review rejected it as **blocked by policy before process creation**. **0 bytes reclaimed**, no cleanup alternative/escalation/retry. All task scratch remains under .tmp/e3fix6, including later raw-fault basetemp/cache additions; the quoted inventory is the pre-addition snapshot, not a claim of the final total. Earlier scratch, shared .tmp/tests, real models/environments/credentials/runs and canonical checkout were untouched. All started test/mutant subprocesses completed; no server was started.

- **Current status:** REVIEWING, G1/G2 fixed in the scoped Windows CPU/filesystem and labelled-contract evidence; independent acceptance and live qualification pending. Branch r3-a2-digest-v2-20261007, HEAD 20d8288 unchanged; five uncommitted intended paths, no commit/push.
- **What was already done:** ownership-bound Windows cleanup plus fail-closed unbound retention; ordered nested diagnostics/retained paths; B3 unsafe remover detached from E3; all G1/G2 probes tracked and historically proven; 415 distinct passing scoped tests; four killed adapter mutants; configuration audit, sibling/fault sweep, static checks and owned-scratch inventory.
- **What the next agent must do:** fresh delta review of these five paths and reports; evaluate explicit POSIX and B3 retention residuals; PM acceptance docs/status/context/note/lessons update once, then one authorized PM commit. Live command and operator cleanup require their existing live authority; inspect actual lifecycle/resource/quality evidence. Remove scratch only when policy allows.
- **What must not be repeated:** pathname check/unlink, weak/truncated ID or deletion-sharing fallback, secondary diagnostic overwrite, deletion of retained/shared/protected trees, global caches or installs, real-secret/provider/GPU/live work in this sandbox, historic evidence rebinding, unchanged broad checks/mutants, cleanup-policy bypass, implementer commit/push.
## E3 fix 7

Brief and completion report adapted from the copied tasks/AGENT_TASK_TEMPLATE.md before runtime edits; irrelevant blank template rows removed. Decision 113 keeps central acceptance documentation PM-owned until acceptance.

### Task brief

- **Task name:** R3-E3 fix 7, round-1 repairs of the fix-6 chain.
- **Responsible role:** implementer / PM triage, requested GPT-6.1 Sol, high effort.
- **Preloaded skills:** none; no external integration or live operation.
- **Objective:** repair all seven merged classes, preserving shared-name identity authority and first-error precedence.
- **Current status:** REVIEWING after scoped checks (began IMPLEMENTING). Actual clean starting HEAD a1a2222 (later review-only commit than supplied b9011bc), branch r3-a2-digest-v2-20261007.
- **What was already done:** read both fix-6 reviews, fix-6 handoff, task template, lessons, parent/worktree rules, entry indexes and relevant consumers/tests.
- **Scope / expected output / acceptance:** native-handle ownership, POSIX preflight and shared contracts, portable typing, exact import scopes, run-private scratch removal, two mutation gaps and precise generated-name ignores; fault tables, historical failures, 3-5 mutants, scoped tests and static checks.
- **Constraints:** canonical read-only Python, worktree source/origin and local scratch; CPU only; no network, model, GPU, provider, secrets, commit or push.
- **What must not be repeated:** unsafe shared-name pathname deletion, uncertain-handle retries, historic evidence rebinding, redundant broad mutants/checks.

### Research required before code

Reuse fix-6 Win32/Python primary-source evidence; inspect CloseHandle success versus exceptional uncertainty, OwnedScratch identity preflight, real import closure and stage consumers. No new external API or dependency is introduced; no upstream network verification is authorized.

### Research evidence

| Question | Source / version | Read form | Finding | Evidence class |
|---|---|---|---|---|
| Win32 open/identity/disposition/close ABI | E3 fix-6 primary-source table above; raw adapter at b882137; Python 3.12.10 | Reused documented summary and raw source | CloseHandle success establishes release; an exception surrounding close cannot safely authorize retry of a reusable numeric handle. Preserve uncertain state and owner. Full identity/reparse/share invariants remain. | documented reuse / source-verified / design reasoning |
| Scratch threat model | PM fix-7 ruling, decision 170b; b3_cluster_smoke.OwnedScratch.remove at a1a2222 | raw | Identity/link checks precede removal of this run's private trees; concurrent same-user renames inside .tmp are out of scope. Shared configs/evaluation names keep handle-bound authority. | user decision / source-verified |
| Platform and scope contracts | Both fix-6 reviews; raw E3 callers, scope declarations and test_evidence_hash_scopes at a1a2222 | raw | POSIX lacks ownership-bound deletion; refuse live entry before staging/compute, retain defensively. Import closure includes tracked_inputs and e3_file_cleanup where reachable. | source-verified |

### Configuration impact

No new deployment setting, schema, model identity, provider, device, dtype, budget, worker, concurrency, geometry, inference or timeout default. Existing ComparisonConfig source_root/output_parent/cache_parent/temp_parent/backends[].profile and manifest_binding.path/sha256 remain authority in embedding_comparison.py, embedding schema and configs/evaluation/r3-e3.example.yaml / embedding service examples. Changed lifecycle: automatic adapter capability preflight (safety invariant, not optional), explicit uncertain keeper/delete ownership and evidence, restoration of OwnedScratch.remove for registered run-private TLS/cache/temp trees. Existing shared staged path admission unchanged. Ignore patterns apply only generated r3-e3 local manifests and their UUID partials. Audit rows and tests are completed below before handoff.

### Implementation plan

1. Add owned/uncertain/released handle state, persistent retained owner records, all-owner closure and ordered diagnostics; never retry uncertain handles.
2. Add parent/variant capability preflight and truthful teardown headline; adapt every shared contract to Windows release or POSIX retention including bytes, paths and first error.
3. Make Win32-only ctypes/msvcrt access type-check on both platforms; restore private scratch removal and preserve first failure across all finalizer owners.
4. Derive exact evidence closure, fix every affected declaration, track scope/ABI/capture/ignore regressions, run historical bases and 3-5 focused mutants.
5. Run scoped CPU/static checks and retaining simulation; self-review, finish audit/sibling sweep/commands/live command/one-commit paths, clean owned scratch if allowed. Central acceptance docs remain PM-owned under decision 113.

### Completion report

**Result:** all seven PM finding classes repaired in the scoped CPU/source/Windows filesystem evidence. Independent acceptance remains pending. No live/GPU/model/provider/network run, real credential access, dependency change, commit or push.

**Work completed and important changes:**

- Explicit OwnedHandle states retain keeper and delete handles until release is established. A close exception leaves uncertainty, a strong reference in RETAINED_OWNERS and path/role/state/reason evidence. Uncertain numeric handles are never retried; all other owners are attempted. Both before-release and after-release exceptions conservatively retain ownership. An uncertain keeper also refuses later deletion authority. First body/cleanup error objects and nested owner order survive.
- Parent and standalone variant preflight refuse unsupported cleanup before input staging, scratch acquisition, resource/model loading or inference. Parent CLI persists its existing preflight failure evidence; standalone variants persist their own failure. Lower-level staging still retains both candidate aliases as defence in depth, with the truthful headline `E3 staged cleanup refused: shared_namespace_binding_unavailable`. Shared tests exercise Windows release or POSIX retained bytes/paths/reasons/first-error identity; only native Win32 contracts skip on POSIX.
- Windows-only ctypes/msvcrt access uses typed Any boundaries with an explicit integer return. Both mypy target platforms pass. The native-only junction test required the same typeshed boundary.
- All five top evidence scopes now include tracked_inputs.py (capacity-one extends served). The actual AST closure does **not** reach e3_file_cleanup.py from those roots, so adding it would be an unreachable-extra defect. The E3 script reaches it directly and source_hashes already binds every package .py file. The stale CLI severity test now acknowledges its lazy production import; no exemption weakens import closure.
- Restored identity-checked OwnedScratch.remove for this run's registered TLS/dummy-token/cache/temp trees under decision 170b. Same-user concurrent renames inside .tmp during a run are out of scope; shared published configs/evaluation names still use the handle adapter. Cleanup attempts scratch and evidence writing even after resource-finalizer failure; secondary failures cannot replace the first request/interrupt. Removal failures conservatively report candidate tree paths, which are not an existence census after an interrupted successful removal.
- Tracked keeper-versus-descriptor mismatch and exact OPEN_REPARSE_POINT ABI argument controls kill both surviving review mutants. Ignore rules cover only r3-e3 generated local JSON names and 32-hex-UUID YAML/JSON partial names; unrelated partials and normal inputs remain visible.

**Problems, risks and remaining work:** POSIX live E3 remains fail-closed unsupported (PM decision pending user review, per this assignment). Uncertain native handles deliberately remain in a process-owned registry; no unsafe recovery retry or release claim is made. OS process termination reclaims them, but that is not normal context release evidence. ReFS/FAT/SMB, actual Ubuntu/CI and live service/VRAM/quality/performance evidence remain unmeasured. Changed scope declarations invalidate prior evidence that hashes them; no historical report was rewritten or rebound.

**Proposal only, not implemented:** consumers can read a root-contained private subtree such as `configs/evaluation/<unique-run-directory>/...`, while keeping the staged_path, bytes and SHA-256 evidence fields. TrackedInputBinding requires paths to **start** with `configs/` (manifest_input_path enforces it again), so moving these inputs directly into `.tmp/...` would require admission changes. A private directory under configs/evaluation appears feasible without an evidence schema change; link checks and enforced directory ownership still need design/review. This source inspection does not establish a safe POSIX delete adapter. No input path or evidence contract was moved in fix 7.

### Additional research/API verification

| Question | Source/version and read form | Finding | Evidence class |
|---|---|---|---|
| First active exception without replacing it | Installed Python 3.12.10 sys.exception built-in docstring and exception/finally control, reports/python-api.txt | Zero arguments; returns the handled BaseException or None; used only on CPU during finalization. Signature/existence/lifecycle control verified locally, not an upstream refresh. | source-verified / experiment |
| Dynamic Windows API import | Installed Python 3.12.10 importlib/msvcrt/ctypes; native tests and dual-platform mypy | import_module("msvcrt") returns the Windows module; get_osfhandle borrows the descriptor handle, cast to int; no close or device/dtype inference introduced. Native function signatures remain those verified in fix 6. | reused documented / native CPU experiment |
| Complete evidence closure | AST import and subprocess traversal in test_evidence_hash_scopes.py; five top roots | Missing tracked_inputs in each; cleanup adapter is unreachable from these roots and is bound by the E3 all-source inventory. Exact equality and mutation controls pass. | source-verified / experiment |

### Sibling sweeps and fault coverage

| Class | Siblings inspected/exercised | Disposition |
|---|---|---|
| Uncertain native ownership | capture failure/mismatch, keeper, both delete aliases; identity/disposition failure, before/after release, both consumers, body/no body, nested metadata; direct owner reuse | 72 release-aware-double schedules, 24 real Win32 boundary schedules, all-three-owner failure ordering, two uncertain-keeper reuse controls. Strong owner retained, other owners attempted, no numeric retry. |
| Platform refusal / truthful evidence | run/main fallback, standalone run_variant, staged_input, profile/base-profile and frozen manifest consumers, parent metadata/finalization callers | Shared tests retain entry-fault coverage, collisions, replacements, frozen consumers, success/failure/timeout/interrupt/cancel. All live parent/variant entry paths refuse before staging/compute; lower-level transactions report retention. Child composition contracts remain platform-neutral because the child consumes admitted inputs and does not own shared staging cleanup. |
| Portable typing | WinDLL, WinError/get_last_error, get_osfhandle, Windows junction fixture | Typed Any only at Windows-specific external boundary; Linux and win32 checks pass; shared contracts have no platform skip. |
| Evidence closure | Gemini reference, FLUX HTTP, Qwen HTTP, served micro-batch, capacity-one; bound base/service scopes and subprocess child entries | tracked_inputs added to four declarations supplying five top scopes; adapter not added where unreachable; all 63 scope tests pass. Stale lazy-CLI import assertion corrected. |
| Private scratch / first error | registered B3 run, cache and temp trees; profile lifetime through child teardown; request/timeout/interrupt/child-exit/doctor/configuration/success; before/after removal failure and request+cleanup failure | Real identity-checked scratch remover exercised by the labelled variant harness; private trees disappear on normal teardown, foreign identity survives; scratch failure preserves request primary and ordered secondary class. No shared-name pathname fallback. |
| Mutation gaps | capture descriptor/keeper comparison and native open flag | CPU mismatch/control and exact numeric ABI-call assertion; both review survivors killed. Actual symlink privilege-dependent probe remains not_run. |
| Generated names | local JSON, YAML/JSON UUID partials; ordinary input and unrelated/malformed partial controls | Exact git check-ignore controls; generated local YAML keeps its existing rule. No blanket *.partial rule. |
| Security / configuration / lifecycle | changed literals, root containment, no-links, immutable bytes/hash gates, raw fd/stream cleanup, no-clobber link, failure persistence, scope digest reachability | Existing admission/publication/model identity unchanged. Native retained records normalize paths once, including already-relative nested records. No real-secret or model/provider path inspected. |

### Configuration audit

No new or changed service/backend setting or deployment default. Rows for unchanged setting families make the absence of hidden changes explicit. Test-only flags/environment and internal safety states are not new user settings.

| Operational value or behavior | Validated configuration/source path | Validation | Example/profile | Override or failure test | Retained-literal class |
|---|---|---|---|---|---|
| Model family/variant/task/format and approved artifact identity | Existing ComparisonConfig.backends and embedding manifests; unchanged | Existing closed family and manifest/hash checks | E3 and both embedding service examples | Existing binding/profile/bootstrap contracts | configurable; approved hashes artifact-bound |
| Provider/model paths/endpoints/ports | Existing backend profile and manifest_binding.path/sha256 | Existing root containment, link refusal, profile admission and byte/hash verification | Same profiles | overlay overrides and frozen-buffer/dirty-input tests | configurable |
| Device topology/dtype/RAM/VRAM | Existing embedding service schema and ComparisonConfig budgets; unchanged | Existing admission/effective topology validation | Same profiles | Existing overlay/schema/CPU-reference controls | configurable |
| Workers/concurrency/batch sizes | Existing worker_count, microbatch and comparison concurrency fields; unchanged | Existing service-capacity and schema validation | Same profiles | Non-default overlay/latency controls | configurable |
| Geometry/steps/guidance/strength/seed/token budget | No editor inference value changed; existing embedding limits/calibration seed | Existing schemas; editor geometry N/A for cleanup | Same profiles | Existing comparison/calibration/config tests | configurable |
| Retry/deadline/poll/sample/resource bounds | Existing ComparisonConfig; unchanged | Existing bounded profile validation | Same profiles | Existing timeout and comparison overrides | configurable |
| Source/output/cache/temp/interpreter paths | Existing source_root/output_parent/cache_parent/temp_parent/backend interpreters | Root containment and existing environment checks | E3 example; test-owned custom roots | Existing path/environment/custom-overlay tests | configurable |
| Owned keeper/delete release states | e3_file_cleanup.OwnedHandle / WindowsFileOwner | Only successful close return establishes released; exceptional state retained, uncertain handles not retried | Automatic Windows adapter | 72 double and 24 native schedules; all-owner ordering | safety-bound |
| Keeper liveness after uncertain close | WindowsFileOwner.remove | No later delete authority without an owned keeper | Same adapter | two before/after uncertain-keeper reuse tests | safety-bound |
| Retained owner registry | RETAINED_OWNERS, _retain | Strong references survive context unwind, identity-based registry membership | Same adapter | owner record and no-retry assertions | safety-bound |
| Retained handle/file keys, roles and reason codes | append_cleanup_errors / failure_reason / staged_input | Ordered fixed metadata, root-relative path normalization; no arbitrary SDK payload | failure.json | both consumers/body modes/nesting and retention controls | protocol-bound |
| Platform capability preflight | FileOwner.supports_removal / require_removal_support | Automatic selected adapter; unsupported fails before staging/compute, cannot configure weakening | Parent/variant entry | two direct preflight tests and shared parent/variant contracts | safety-bound |
| Unsupported headline reason | CleanupUnsupportedError; fixed project-authored reason codes | Exact fail-closed reason in failure evidence | parent/variant/staging evidence | defensive retained bytes and first-error tests | protocol-bound |
| Native flags, widths, missing errors, identity and sharing | Existing NativeWindowsApi constants/ABI; unchanged | Same-handle full-volume/128-bit-ID disposition; OPEN_REPARSE_POINT0x200000 retained | Windows adapter | native ABI/shared-boundary controls and exact flag test | protocol-bound constants; identity/no-delete-sharing safety-bound |
| ctypes/msvcrt Any boundary | NativeWindowsApi.win and descriptor_handle | External Windows-only names accessed explicitly, descriptor result converted to int | Windows-only adapter | native tests and Linux/win32 mypy | protocol-bound API boundary |
| Private TLS/dummy-token/cache/temp tree removal | OwnedScratch.trees / remove, existing cache/temp configuration | Identity/link checks; decision 170b excludes concurrent same-user .tmp rename attacks; no removal weakening for shared published names | Existing loopback E3 profile | real scratch removal/foreign identity; ten variant outcomes | safety-bound lifecycle; paths configurable |
| scratch_removed_bytes / scratch_retained and failure reason | run_variant cleanup.json | Actual remover byte result; conservative candidate paths on failure; first primary preserved | Same profile | before/after removal and request+cleanup failure | protocol-bound |
| All finalizer owner attempts and first exception | run_variant finalizer, sys.exception | Resource check, scratch removal and evidence write attempted with deterministic secondary aggregation | Existing lifecycle | request/timeout/interrupt and combined cleanup failure | safety-bound |
| Evidence scope filenames | Four IMPLEMENTATION_FILES declarations supplying five scopes | Exact AST import/subprocess closure equality; no unreachable additions | Existing evidence schemas | all 63 scope tests and historical 15 failures | protocol-bound |
| Generated JSON / 32-hex UUID partial ignore patterns | .gitignore | r3-e3 local names only; malformed/unrelated/input controls stay visible | Generated configs/evaluation names | four git-ignore regression cases | protocol-bound |
| Fixture handles/bytes/paths/error messages, release timing and simulation plugin | Labelled tests and owned scratch only | CPU doubles explicitly distinct from native/live evidence | No deployment profile | Tracked fault tables, historical controls and five mutants | test-only |

All changed-path literals are classified: internal empty/None state, boolean capability, owner roles and release-authority guards safety-bound; report keys, status/reason strings, ignored generated name grammar, import scope filenames and unchanged Win32 ABI constants protocol-bound; operational values remain configurable; immutable manifest hashes artifact-bound; fixture inputs and test guard/environment choices test-only. No unexplained deployment default, ignored setting, defect literal or platform fallback is accepted.

### Commands and checks

All commands run from this worktree with the canonical read-only interpreter. `.tmp/e3fix7/env.ps1` set PYTHONNOUSERSITE=1, PYTHONDONTWRITEBYTECODE=1, PYTHONPATH and MYPYPATH to this worktree src **with forward slashes**, TEMP/TMP to .tmp/e3fix7/temp, HYPOTHESIS_STORAGE_DIRECTORY and Ruff caches under .tmp/e3fix7. Interpreter/import-origin and pip version were checked: Python 3.12.10, pip 25.0.1; no install. Child and copied-source/mutant environments had their own source and an explicit origin assertion before pytest.

```powershell
. ./.tmp/e3fix7/env.ps1
& $python -m pytest tests/unit/test_e3_fix5.py tests/unit/test_e3_fix6.py tests/unit/test_e3_fix7.py tests/unit/test_e3_tracked_inputs.py tests/unit/test_embedding_comparison.py tests/unit/test_embedding_comparison_child.py tests/unit/test_evidence_hash_scopes.py -o pythonpath=$env:PYTHONPATH -o cache_dir=.tmp/e3fix7/pytest-cache -n 2 --basetemp=.tmp/e3fix7/acceptance -q
& $python -m pytest tests/unit/test_e3_fix6.py tests/unit/test_e3_fix7.py -o pythonpath=$env:PYTHONPATH -o cache_dir=.tmp/e3fix7/pytest-cache -n 2 --basetemp=.tmp/e3fix7/keeper-delta -q
& $python .tmp/e3fix7/retaining.py tests/unit/test_e3_fix5.py tests/unit/test_e3_fix6.py tests/unit/test_e3_tracked_inputs.py tests/unit/test_embedding_comparison.py tests/unit/test_e3_fix7.py tests/unit/test_embedding_comparison_child.py -o pythonpath=$env:PYTHONPATH -o cache_dir=.tmp/e3fix7/pytest-cache -p no:xdist --basetemp=.tmp/e3fix7/retaining-acceptance -q
$changed = @('scripts/r3_e3_compare_embeddings.py','src/image_correction/e3_file_cleanup.py','src/image_correction/flux2_private_http.py','src/image_correction/gemini_reference_smoke.py','src/image_correction/images_edit_served_evidence.py','src/image_correction/qwen21_qualification.py','tests/unit/e3_platform_contracts.py','tests/unit/test_e3_fix5.py','tests/unit/test_e3_fix6.py','tests/unit/test_e3_fix7.py','tests/unit/test_e3_tracked_inputs.py','tests/unit/test_embedding_comparison.py','tests/unit/test_evidence_hash_scopes.py')
& $python -m ruff format @changed
& $python -m ruff check @changed
& $python -m flake8 @changed
& $python -m mypy --platform linux --cache-dir .tmp/e3fix7/mypy-linux @changed
& $python -m mypy --platform win32 --cache-dir .tmp/e3fix7/mypy-win32 @changed
```

The added child sibling and subsequent corrections received **only changed-file delta checks** with the same flags. The initial broad static round found three unsorted imports, one nested-with style issue, exception-variable reuse, a typed exception attribute and the POSIX junction typeshed boundary. Each was corrected and its file checked; broad unchanged checks were not replayed. The last keeper guard received only its two changed files' format/Ruff/Flake8/both-mypy checks and the adapter test files.

| Check / evidence class | Outcome and report under .tmp/e3fix7/reports |
|---|---|
| Original scope reproduction | 16 failed, 47 passed; scope-before.txt (15 missing-closure tests plus stale lazy-CLI assertion). |
| Initial broad candidate | 6 failed, 472 passed; first.txt. Scratch fixture rmdir ignored its stop file and an obsolete fix-6 source assertion prohibited the now-required remover. Fixed with real OwnedScratch and updated policy assertion. |
| Intermediate broad run | 1 obsolete assertion failed, 588 passed; final.txt. Remaining tree-retention string assertion corrected. |
| Final broad Windows CPU/filesystem set | **589 passed**, 49.36 s; acceptance.txt. All 63 evidence-scope tests included. |
| Focused adapter/handle delta | **224 passed**, keeper-delta.txt, including two additional uncertain-keeper controls. Together with broad evidence: **591 distinct current tests**, not a count of repeated runs. |
| Final forced retaining adapter | **414 passed, 112 skipped**, retaining-acceptance.txt. Skips are only 88 fix-6 native Win32 cases and 24 fix-7 native boundaries; shared contracts run. It is Windows simulation, not Ubuntu acceptance. |
| Format/Ruff/Flake8 | Initial changed-file round plus justified correction/child/keeper deltas all clean at final file revisions; format/ruff/flake8 and *-delta / sibling-* / keeper-* reports. |
| mypy both platforms | Initial 13-source-file Linux/win32 rounds, then only changed-file corrections and child/helper/keeper deltas; all final revisions pass. MYPYPATH was this worktree src. Reports mypy-*-final-delta.txt, child-mypy-*.txt, helper-mypy-*-final.txt, keeper-mypy-*.txt. |
| Historical fix-6 regressions | **89 failed, 1 passed**, no setup errors; historic-b882137-final.txt / historical-final.json. 72 abandoned-owner schedules, two early-refusal failures, two truthful-headline/first-order failures, three missing ignores, ten private-scratch/first-error failures. Existing local-YAML ignore is the expected passing control. |
| Historical Linux static | **11 errors**, historic-mypy-linux.txt, copied b882137 module. |
| Historical item-4 scope | **15 failed, 48 passed**, historic-b9011bc-scope.txt; current tracked scope tests against the copied b9011bc package. The corrected lazy-CLI assertion passes at this base. |
| API and source-origin | python-api.txt and per-process origin assertions; no dependency write/install. |

Historical replay used `git archive` of only src/image_correction, the E3 script and .gitignore into separate task-owned source roots; pytest basetemp was a different sibling (`pytest-<label>`). The first harness accidentally reused its source copy as basetemp, so pytest removed that copy before collection: two import/setup errors and a mypy missing-file error are **not regression evidence**. Corrected source/temp separation produced the outcomes above. A second replay had ten fixture errors because the current shared helper expected the new supports_removal property; using explicit RetainingFileOwner type selection made that fixture compatible with fix 6. Those fixture errors are not counted. No current worktree source was removed or changed by either replay. Scripts and exact generated child commands were recorded in historical-final.json and historical-and-mutants.json; copied-src PYTHONPATH/-o/origin assertions were enforced.

### Targeted mutants

All five use the copied current package and E3 script under .tmp/e3fix7/mutant, one mutation at a time, canonical Python, copied-source origin assertion, explicit PYTHONPATH and -o pythonpath, two workers and separate pytest basetemps. Only focused tracked tests ran; none failed in fixture setup.

| Mutant | Changed line / focused test selection | Outcome/report |
|---|---|---|
| M1-retry-uncertain | Allow _close_handle to retry uncertain numeric handles; transaction_retains_uncertain | Killed: 72 behavioural failures; M1-retry-uncertain.txt |
| M2-drop-owner | Omit RETAINED_OWNERS.append(self); transaction_retains_uncertain | Killed: 72 behavioural failures; M2-drop-owner.txt |
| M3-capture-mismatch | Omit keeper-versus-descriptor comparison; capture_mismatch | Killed: one behavioural failure; M3-capture-mismatch.txt |
| M4-reparse | Set OPEN_REPARSE_POINT to zero; native_open_passes_exact | Killed: one exact ABI argument failure; M4-reparse.txt |
| M5-preflight | Omit capability refusal; retaining_preflight | Killed: two behavioural failures; M5-preflight.txt |

M3/M4 intentionally test correct existing guards, so unmutated fix 6 passes those new tests; their historical missing coverage is established by killing the exact review survivors, not by inventing a failure in correct baseline code. A broader/unchanged mutant replay is not_run under decision 110. The later keeper-reuse safety guard received tracked before/after tests; no sixth mutant was added beyond the requested five-mutant budget.

### Self-review and not_run

Self-review covered every PM item, all owned native handles and uncertainty transfer, capture/identity/reparse/sharing/disposition failure, first-error identity/order, nested records and relative paths, platform entry and defensive retention, private scratch threat model/removal/error precedence, actual scope reachability, byte/hash and no-clobber gates, static portability, tests/mutant controls, changed literals/configuration, ignore precision and final Git diff. AGENTS.md and CLAUDE.md are unchanged; central acceptance notes/status/context/index/lessons remain PM-owned under decision 113. The recurring lessons for PM acceptance are source/temp separation in replay, stateful release evidence rather than close attempts, and platform-contract checks before acceptance.

**not_run:** actual Ubuntu/POSIX execution and CI; live E3, model/GPU/cloud/provider/network/real credentials, driver or dependency work, quality/performance/VRAM qualification, symlink privilege-dependent native probe, ReFS/FAT/SMB, full repository suite, unrelated old mutants/checks, any run-private-directory redesign, historical evidence requalification/rebinding, commit and push. POSIX platform simulation and Linux mypy do not substitute for Ubuntu CI.

### Updated next live command (PM only; not executed)

After fresh independent acceptance and one PM commit, verify the selected branch inputs are clean against that commit. This command is Windows-only while POSIX cleanup is unsupported. Shared generated names use Win32 handle deletion; registered run-private B3 TLS/cache/temp trees are automatically removed through identity-checked OwnedScratch.remove. Preserve failed historical runs. An uncertain handle or scratch failure must appear in the actual failure/cleanup evidence; do not assume resource release from CPU doubles.

```powershell
Set-Location D:/Project_github/Enhance_Diffusion_model_pipeline
$env:PYTHONNOUSERSITE = '1'
$env:PYTHONDONTWRITEBYTECODE = '1'
$env:PYTHONPATH = 'D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/worktrees/r3-a2-digest-v2/src'
$env:HF_HUB_OFFLINE = '1'
$env:TRANSFORMERS_OFFLINE = '1'
$env:HF_DATASETS_OFFLINE = '1'
$env:TEMP = 'D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/e3-operator/temp'
$env:TMP = $env:TEMP
$env:PIP_CACHE_DIR = 'D:/Project_github/Enhance_Diffusion_model_pipeline/.cache/pip'
New-Item -ItemType Directory -Path $env:TEMP -Force | Out-Null
& D:/Project_github/Enhance_Diffusion_model_pipeline/.venv/Scripts/python.exe D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/worktrees/r3-a2-digest-v2/scripts/r3_e3_compare_embeddings.py --root D:/Project_github/Enhance_Diffusion_model_pipeline --config .tmp/worktrees/r3-a2-digest-v2/configs/evaluation/r3-e3.example.yaml
```

Inspect fresh frozen inputs/profile and source hashes, cleanup/failure and child lifecycle records, real descendant/port/VRAM closure and quality/performance results. No live authorization is added by this handoff.

### Exact paths for one PM commit

```text
.gitignore
scripts/r3_e3_compare_embeddings.py
src/image_correction/e3_file_cleanup.py
src/image_correction/flux2_private_http.py
src/image_correction/gemini_reference_smoke.py
src/image_correction/images_edit_served_evidence.py
src/image_correction/qwen21_qualification.py
tests/unit/e3_platform_contracts.py
tests/unit/test_e3_fix5.py
tests/unit/test_e3_fix6.py
tests/unit/test_e3_fix7.py
tests/unit/test_e3_tracked_inputs.py
tests/unit/test_embedding_comparison.py
tests/unit/test_embedding_comparison_child.py
tests/unit/test_evidence_hash_scopes.py
tasks/R3_E3_EMBEDDING_COMPARISON_TASK.md
```

### Scratch disposition and final Git check

Only agent-owned .tmp/e3fix7 was inventoried. Metadata traversal refused links and skipped protected directory names before inspecting their contents. Inventory: **47 top-level targets**, **394,449,639 visible bytes**, **zero links**, **3,183 protected-name directories** in test-fixture trees; those trees were excluded. Reports were excluded. The **31 eligible targets total 384,775,000 bytes**; exact paths and eligibility are in reports/cleanup-inventory.json. These are visible-byte metadata totals, not inspection or hashing of credentials.

One native PowerShell Remove-Item -LiteralPath attempt validated absolute task-root containment and target reparse flags before deletion. **Automatic approval review rejected the action as "blocked by policy" before process creation. Zero bytes reclaimed; all scratch retained.** No alternative deletion, escalation, retry or policy workaround. Canonical model/environment/credential/run trees, older scratch and shared .tmp/tests were not cleanup targets. All test/mutant/static subprocesses started by this task completed; no server/provider/model process was started. Keep the small cited reports; PM may remove eligible scratch only when policy permits. Test basetemps containing protected directories were deliberately not eligible.

Final Git diff check passes; worktree remains on r3-a2-digest-v2-20261007 at a1a2222 with the sixteen paths listed above uncommitted. AGENTS.md and CLAUDE.md remain byte-identical and unchanged. No index mutation, commit or push.

### Four-label handoff

- **Current status:** REVIEWING; all seven merged classes repaired in scoped CPU/source evidence; independent acceptance, Ubuntu CI and live qualification pending. Branch r3-a2-digest-v2-20261007; starting and final HEAD a1a2222, sixteen intended uncommitted paths; no commit/push.
- **What was already done:** explicit retained native ownership, early POSIX refusal and truthful defensive retention, platform-aware shared contracts, dual-platform typing, exact evidence scopes, restored identity-checked private scratch removal, mutation-gap tests and precise ignores; fault/sibling tables, historical regressions, five killed mutants and row-by-row audit.
- **What the next agent must do:** review these exact paths and cited reports; PM records acceptance once in central docs/status/context/lessons, runs Ubuntu CI after authorized integration, makes the one authorized commit and separately runs the Windows live command with actual lifecycle/quality/performance checks. POSIX unsupported decision remains pending user review; private staging is a proposal only. Uncertain owners require process-owned retention, never an unsafe close retry.
- **What must not be repeated:** blind uncertain-handle retry, shared-name pathname delete, weak identity or dropped reparse/share guard, secondary error replacement, hidden platform fallback, source/basetemp overlap, setup-error mutant kills, blanket ignores, historic evidence rebinding, redundant broad tests/mutants, real secrets/live/model/provider/network/GPU work here, cleanup-policy bypass, implementer commit or push.

## E3 fix 8

Task template copied before runtime edits and adapted into this completed brief, audit and handoff.

- **Task name / role / model:** R3-E3 fix 8; PM triage and implementer; user-assigned GPT-6.1 Sol, high effort (process lifecycle and destructive cleanup).
- **Current status:** REVIEWING after scoped implementer checks; starting HEAD b2e0ae5, clean branch r3-a2-digest-v2-20261007; runtime base f608ad7.
- **What was already done:** read fix-7 handoff and failed fresh Sol review, project/parent rules, entry indexes, lessons, task template, E3 callers/tests/configuration and B3 remover.
- **Objective / invariant:** a started child or descendant may use registered scratch until successful reap_tree return records zero remaining descendants. Otherwise retain/report every registered tree; resource return cannot establish process closure. Pre-start scratch remains removable. Preserve the reaching primary error and ordered secondary errors.
- **Scope / expected output / acceptance:** E3 parent cleanup and tracked fault schedules; four reviewer regressions, successful/no-child controls, truthful cleanup.json, sibling sweep, historical f608ad7 failures, 3-5 targeted mutants and authorized scoped checks.
- **Constraints / security:** canonical read-only .venv, worktree source with asserted origin, local .tmp/e3fix8, CPU labelled doubles, at most two pytest workers; no live/model/GPU/provider/network/.secrets access, install, commit/push or PM-owned live-document edits.
- **Preloaded skills:** none; this is project-owned lifecycle repair.
- **What must not be repeated:** unconditional removal after uncertain reaping; port/VRAM as process proof; old broad mutant replays; historic evidence rebinding; deletion of another task's scratch.

### Research required before code

Inspect the project-owned reap_tree success contract, start/reap/context unwind order, B3 tree identity/removal preflight and every E3 removal/finalizer/cleanup field. Reuse fix-6/7 primary-source Python/Win32 evidence; no new external API, algorithm or dependency and no network research is authorized.

### Research evidence

| Question | Source/version | Read form | Finding | Evidence class |
|---|---|---|---|---|
| What proves process closure? | scripts/r3_e3_compare_embeddings.py, f608ad7, reap_tree/owned_process | raw | Successful reap waits for parent and descendants, then returns descendants_remaining=0; remaining descendants or interrupted/failed wait raises. Port/VRAM checks are separate. | source-verified |
| What authorizes tree removal? | src/image_correction/b3_cluster_smoke.py, f608ad7, OwnedScratch | raw | Registration plus identity/link preflight establishes private-tree authority, not process-user closure. Decision 170b excludes concurrent same-user renames only. | source-verified / user decision |
| How must errors and shared aliases unwind? | E3 fix-6/7 primary-source tables above; raw staged_input/failure_scope/append_cleanup_errors at f608ad7; Python 3.12.10 | reused documented summary and raw | Keep reaching exception identity; independent finalizers attach ordered secondaries; file aliases use existing ownership-bound adapter. | documented reuse / source-verified |

### Configuration impact

No deployment setting or schema/profile/dependency/default changes: the closure gate is a mandatory safety invariant. Existing ComparisonConfig source_root, output_parent, cache_parent, temp_parent, backends and shutdown_seconds/resource_probe_seconds/poll_seconds/return_tolerance_mib remain validated in src/image_correction/embedding_comparison.py and configs/evaluation/r3-e3.example.yaml. Model/provider/endpoints/devices/dtype/resources/workers/batch/geometry/inference/seeds remain unchanged. Add explicit process-start/closure and retention diagnostics to cleanup.json; classify these protocol fields and safety state in the final audit. Tests retain non-default shutdown/configuration coverage.

### Implementation plan

1. Track successful start separately from affirmative reaper completion; validate zero remaining descendants before recording closure.
2. Gate registered tree removal on no start or recorded closure; retain reasons/zero confirmed removal on uncertainty, preserving unrelated finalizers and error order.
3. Extend tracked E3 harness with four reviewer schedules, successful/pre-start controls, malformed closure evidence and secondary-finalizer failures; replay f608ad7.
4. Run authorized E3/hash suites, retaining simulation once, 3-5 focused mutants and once-per-bytes static checks; audit sibling paths/fields, self-review and complete this handoff. Keep PM live records untouched.

### Completion report

G5 repaired. Registered B3/TLS, cache and temporary trees are removed only before a launch attempt or after successful reap_tree return with explicit descendants_remaining=0. Failed/interrupted reaping retains every tree and its byte-identical payload with owned_process_closure_unconfirmed. Failed Popen also retains conservatively: constructor failure does not prove that no child started. Successful shutdown permits removal even if inference or resource validation failed; resource observations remain separate from process closure. No model, provider, endpoint, artifact, inference or deployment choice changed.

cleanup.json records process_start_attempted, process_started, processes_closed, known pid and the applicable start/closure error class. Missing/nonzero descendant evidence refuses closure. Failed reaping leaves exit_code/forced/descendants_remaining absent. Zero scratch_removed_bytes means removal was not attempted; successful removal reports its measured result; an exceptional remover leaves the counter absent because partial progress is unknown. Existing scratch_cleanup_failed records remain a conservative candidate-path inventory, not proof that every candidate still exists after a partial removal.

The reaching exception object survives finalization. The reaper RuntimeError/PermissionError/KeyboardInterrupt controls assert identity; the combined resource/evidence-write fault asserts ordered OSError then ValueError secondaries in failure.json. The pre-existing owned_process selection of a reaper error over an inference error is unchanged; this task preserves the error reaching the variant finalizer, as requested.

### Sibling sweep and cleanup-field audit

| Path / owner / fields | Inspection and disposition |
|---|---|
| compare_embeddings.run_variant / OwnedScratch.remove | Only E3 recursive tree-removal call. Gate covers all three registered trees together, all started-child paths and uncertain launch; identity/link B3 preflight is unchanged. Successful request/reap, failed request with successful reap, child exit, setup/doctor failure, remover before/after failure, failed/interrupted/remaining-descendant reap and malformed closure evidence are covered. |
| staged_input, variant_profile, tracked_inputs / owner.remove, fd/stream/raw/keeper closes | Shared aliases use the existing handle-bound identity adapter and ordered all-owner finalization. These remove files, never input/run/profile evidence trees or B3/cache/temp trees. Immutable profile/manifest buffers and run snapshots remain evidence. No shared-name removal-authority expansion. After failed process closure, a late child may refuse a removed staged input; it cannot authorize scratch deletion or a successful parent result. This unchanged file-alias lifetime is outside the stated private-tree invariant. |
| owned_process stop/reap and reap_tree | Stop still attempts reap in finally; native reaper rejects remaining descendants. Closure becomes recorded only after returned evidence validates zero. No assumed closure from wait error, interruption, exit status, port or GPU observations. |
| Parent sampler / resource finalizer | Sampler writes only retained output evidence and is stopped/joined independently; it does not use registered scratch. Resource-finalizer failure cannot establish closure or skip retention/evidence finalizers. Existing sampler/RSS/GPU sampling contracts unchanged. |
| Child serving-task cancellation / composition.service.close / lifecycle and allocator writers | These never remove a scratch tree. Parent reaper evidence authorizes removal; child-lifecycle.json remains a separate post-run service/concurrency gate, not an alternative process-closure proof. Existing worker/native lifecycle unchanged. |
| Parent finalization / evidence-hashes writer / dataset builder | No cleanup deletion. Parent hashes retained run evidence; builder writes deterministic synthetic fixture files and starts no children. No sibling tree-removal gate needed. |
| cleanup pid/exit_code/forced/descendants_remaining | pid only after returned child handle; other fields only after validated reaper success. No new default exit/descendant success is persisted on failure. |
| cleanup port_free/vram_returned | Actual resource observations, allowed to be true while processes_closed=false. Absent if resource probing raised before observation. They never authorize tree removal. |
| cleanup sampled_peak_mib/sampler_errors | Existing observations retained without changing sampling/deadline/resource interpretation. They do not establish process closure. |
| cleanup process_start_attempted/process_started/processes_closed and error-class fields | Separate launch uncertainty, known child start and affirmative closure; real error class only when the relevant operation fails. Pre-start control distinguishes false closure from no attempted launch. |
| cleanup scratch_removed_bytes/scratch_retained and cleanup/failure writers | Confirmed counter only on successful remover return or no attempted removal; retained bytes/paths/reason after uncertain closure. Exceptional remover inventory is conservative as above. Evidence-write failure remains secondary to the reaching primary. |

Sweep commands: `rg --files scripts` (two E3 scripts), then `rg -n 'finally|remove|unlink|rmtree|close|Popen' scripts/r3_e3_compare_embeddings.py scripts/r3_e3_build_dataset.py`; raw inspection of the contexts, consumers and B3 remover. No other E3 recursive removal exists. No broader process-containment redesign or independent live closure qualification is claimed.

### Row-by-row Configuration audit

| Operational value / behavior | Validated configuration path | Validation | Example/profile | Override or failure test | Retained-literal class |
|---|---|---|---|---|---|
| Family/variant/task/format | Existing ComparisonConfig.backends and embedding schemas; unchanged | Existing family/order/profile admission | r3-e3.example.yaml and both service examples | overlay, tracked-input and child contracts in scoped suite | configurable |
| Provider/endpoints/model/artifact paths | Existing backend.profile/interpreter/port and manifest_binding | Existing root/hash/identity admission | Same examples | nondefault roundtrip, overlay and tracked-input refusal controls | configurable |
| Approved model/artifact identity | Existing manifests and frozen hashes; unchanged | Binding/digest verification | Existing manifest profiles | tracked-input/hash-scope suites | artifact-bound |
| Device topology/dtype/RAM/VRAM | Existing service settings and ComparisonConfig.baseline_max_mib/return_tolerance_mib | Existing validated resource bounds | Same examples | nondefault roundtrip, CPU-reference/overlay controls | configurable |
| Workers/concurrency/batch | Existing embedding and ComparisonConfig limits; unchanged | Existing limits and served-capacity gate | Same examples | nondefault roundtrip, embedding/latency/child tests | configurable |
| Geometry/steps/guidance/strength/seed | Editor geometry N/A; existing embedding/calibration choices unchanged | Existing calibration/profile admission | Same E3 example | calibration overrides, threshold/ranking tests | configurable |
| Retries/deadlines/shutdown | Existing startup/request/shutdown/resource_probe/poll/sample/lease seconds | Positive values and cross-field bounds unchanged | Same E3 example | nondefault roundtrip and test_reaper_forces_only_owned_tree with 7.0-second override | configurable |
| Source/cache/temp/output directories | Existing source_root/cache_parent/temp_parent/output_parent | Root containment and .cache/.tmp/runs admission unchanged | Same E3 example | path rejection, overlay and retained three-tree schedules | configurable |
| Lifecycle removal authorization | run_variant start/reap/removal state; no optional config | No attempt or affirmative validated reap before remove | All existing E3 profiles | four reviewer faults, missing/nonzero evidence, start uncertainty, success/doctor/configuration controls | safety-bound |
| process_start_attempted false/true state | run_variant.start_process | Set before constructor; failure remains uncertain | cleanup.json under configured output | start failure and pre-start controls | safety-bound |
| process_started false/true state and pid evidence | run_variant.start_process | Set only after returned Popen; pid absent on failed start | cleanup.json | start/reaper/success controls | safety-bound |
| processes_closed false/true state and zero-descendant requirement | run_variant.reap | Set only after successful reap and explicit descendants_remaining=0 | cleanup.json | all failed reapers, missing/nonzero evidence and success control | safety-bound |
| process_start_error_class / process_closure_error_class | run_variant wrappers | Actual exception type; absent without applicable failure | cleanup.json | permission/interrupt/runtime/start schedules | protocol-bound |
| owned_process_closure_unconfirmed reason / diagnostic field names / closure-refusal message | Project-authored cleanup protocol | Exact structured reason, no deployment default | cleanup/failure.json | retained-record/class/message assertions | protocol-bound |
| scratch_removed_bytes, zero or omitted counter | run_variant finalizer | Result of successful remove; zero only if not invoked; omit on unknown partial progress | cleanup.json | success, failed reap and scratch_before/after/request_scratch controls | protocol-bound |
| scratch_retained candidate paths/reasons | Registered OwnedScratch.trees | No deletion on unconfirmed closure; existing conservative failure inventory | cleanup.json | all three byte-identical payloads, exact paths/reasons | safety-bound |
| Port/VRAM/exit observations separate from closure | Existing finalizer/reap fields; no setting changed | No resource shortcut into removal gate | cleanup.json | free-port/baseline-VRAM failed-reap schedules and secondary resource failure | safety-bound |
| Fault payloads/error strings/PIDs/descendant doubles and historical/mutant scripts | Labelled tests and task-owned scratch only | No real services/models/GPU/provider calls | Tests only | tracked schedules, historical replay and mutant oracles | test-only |

All newly retained runtime literals fall in the rows above: state booleans and zero-descendant requirement are safety-bound; field/reason/message names and the no-removal byte counter are protocol-bound. No new configurable deployment default or defect literal remains. Unchanged model/provider/device/concurrency/inference/resource values were not redefined. No source module under src changed.

### Commands and checks

Canonical Python: `D:/Project_github/Enhance_Diffusion_model_pipeline/.venv/Scripts/python.exe`, Python 3.12.10 x64, pip 25.0.1. Package origin asserted as this worktree/src; user site disabled; no environment install/mutation. Let `WT=D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/worktrees/r3-a2-digest-v2`, `PY` be that canonical executable, and `R=WT/.tmp/e3fix8`. Every child command and exit code is saved in `R/reports/{checks,final,historical,retaining}-commands.json` and mutants.json; orchestration source is preserved in validation-sources.txt. Historical/mutant copies contain only the changed script, selected through E3_RUNNER_PATH; unchanged package imports remain explicitly WT/src and are asserted at test collection. No copied src package is implied.

```powershell
$env:PYTHONNOUSERSITE = '1'
$env:PYTHONDONTWRITEBYTECODE = '1'
$env:PYTHONPATH = 'D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/worktrees/r3-a2-digest-v2/src'
$env:MYPYPATH = $env:PYTHONPATH
$env:TEMP = "$R/temp"
$env:TMP = $env:TEMP
$env:TMPDIR = $env:TEMP
$env:CUDA_VISIBLE_DEVICES = '-1'
$env:HYPOTHESIS_STORAGE_DIRECTORY = "$R/hypothesis"
$env:RUFF_CACHE_DIR = "$R/ruff-cache"
$env:PIP_CACHE_DIR = "$R/pip-cache"
$changed = @('scripts/r3_e3_compare_embeddings.py','tests/unit/test_embedding_comparison.py')
$tests = @('tests/unit/test_embedding_comparison.py','tests/unit/test_embedding_comparison_child.py','tests/unit/test_e3_tracked_inputs.py','tests/unit/test_e3_fix5.py','tests/unit/test_e3_fix6.py','tests/unit/test_e3_fix7.py','tests/unit/test_evidence_hash_scopes.py','tests/unit/test_b3_best_effort.py::test_source_origin')
& $PY -m pytest @tests -o pythonpath=$env:PYTHONPATH -o cache_dir=.tmp/e3fix8/pytest-cache -n 2 --basetemp=.tmp/e3fix8/pytest-acceptance -q
& $PY -m ruff format @changed
& $PY -m ruff check @changed
& $PY -m flake8 --max-line-length=100 @changed
& $PY -m mypy --config-file pyproject.toml --cache-dir .tmp/e3fix8/mypy-cache @changed
& $PY -m mypy --config-file pyproject.toml --platform linux --cache-dir .tmp/e3fix8/mypy-linux @changed
```

| Check | Result / report under R/reports |
|---|---|
| Initial focused variant schedules | 18 passed; before final counter/type/oracle refinements. Initial inline PowerShell origin command had native quote loss and failed; later environment.txt plus collection assertions establish correct origin. This setup failure is not acceptance evidence. |
| Authorized E3/hash suite plus origin control | **600 passed**, 55.74 s; acceptance.txt. |
| Final changed-file delta after counter/type/oracle corrections | **146 passed**, 5.05 s; delta-final.txt. Other E3 files/paths were unchanged; no redundant broad replay. |
| Final Ruff format/check, Flake8 | **Pass**; format-final.txt, ruff-final.txt, flake8-final.txt. Initial format changed one file. A new-byte correction justified the final scoped checks. |
| Mypy project config / --platform linux | **Pass, two files**; mypy-final.txt, mypy-linux-final.txt. Initial test-only Any-return and optional ExceptionInfo errors were corrected with a typed return variable and explicit non-None assertion. No src module changed; no unrelated src-wide rerun. |
| Four regressions on f608ad7 | **4 expected failures on deleted child-bytes**, 2.56 s; historical.txt. Traverses the real reap_tree remaining-descendant branch using labelled psutil/process doubles. Initial replay failed first on additive missing metadata; historical-initial.txt is not used as deletion evidence. The oracle was reordered before replay. |
| Retaining adapter, once | **424 passed, 112 native-only skips**, 13.36 s; retaining.txt. Shared tests execute; live preflight remains a refusal. Final changes do not alter this preflight path, so no repeated simulation. Windows simulation is not Ubuntu acceptance. |
| Targeted mutation testing | **5/5 killed**; mutants.json and M*.txt below. One initial orchestration import dispatched the wrong mode before any mutant test; corrected task-owned runner, not evidence. |
| Diff/self-review | Runtime/test diff inspected; lifecycle, closure evidence, start uncertainty, failure order, configuration, literals, identity/link scope, platform and source-origin dimensions checked. Final git diff --check passes after handoff normalization. |

### Targeted mutants

| Mutant / target | Focused schedules | Result |
|---|---|---|
| M1-unconditional: remove without gate | four reviewer reaper faults | Killed: 4 failures, actual removed counter 90 instead of 0. |
| M2-resources: replace closure with free port/returned VRAM | reap_runtime | Killed: 1 failure, actual removed counter 90 instead of 0. |
| M3-premature-closure: mark closed before reap returns | reap_runtime | Killed: 1 failure, processes_closed incorrectly true. |
| M4-drop-evidence: accept missing/nonzero remaining count | both malformed-evidence schedules | Killed: 2 failures, closure refusal missing and reaching inference error substituted. |
| M5-never-remove: disable removal after success | success | Killed: 1 failure, registered tree still exists. |

Each mutant ran its focused tests with -n 0, local basetemp and selected-script provenance; no setup/import failure counted as a kill. Targets and killing assertions were not weakened by later counter/type/oracle refinements. No broad/old-mutant replay. Copies are task-owned only, not tracked changes.

### not_run and next live command

**not_run:** live E3, GPU/model/provider/service/network calls, actual CPU model inference, hardware discovery/VRAM/quality/performance qualification, artifact loads/downloads, real credentials/.secrets inspection, dependency/driver work, Ubuntu/POSIX execution/CI, full repository suite, new independent review, historic evidence requalification/rebinding, unrelated old mutants, commit and push. Reused existing primary-source evidence; no upstream refresh. CPU doubles/native filesystem contracts are not live inference evidence.

PM-only command after independent acceptance/integration, **not executed**; exact fix-7 operator environment remains required (offline flags, canonical-root local TEMP/cache, selected worktree PYTHONPATH). Windows only while POSIX live cleanup is unsupported:

```powershell
Set-Location D:/Project_github/Enhance_Diffusion_model_pipeline
& D:/Project_github/Enhance_Diffusion_model_pipeline/.venv/Scripts/python.exe D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/worktrees/r3-a2-digest-v2/scripts/r3_e3_compare_embeddings.py --root D:/Project_github/Enhance_Diffusion_model_pipeline --config .tmp/worktrees/r3-a2-digest-v2/configs/evaluation/r3-e3.example.yaml
```

Inspect fresh source/input/profile hashes, actual child/service/descendant closure, separate port/VRAM observations, scratch-retention reasons and real quality/performance results. On unconfirmed process closure retain all registered scratch, even with free port and returned VRAM. Never rebind earlier runs or remove retained trees while an owned process may use them. This handoff grants no live authorization.

### Exact paths for one PM commit

- scripts/r3_e3_compare_embeddings.py
- tests/unit/test_embedding_comparison.py
- tasks/R3_E3_EMBEDDING_COMPARISON_TASK.md

Only these three tracked files changed. Branch r3-a2-digest-v2-20261007; HEAD remains b2e0ae5. No commit, index write or push. PM-owned STATUS/PROJECT_CONTEXT/IMPLEMENTATION_PLAN/LESSONS_LEARNED/implementation-notes remain untouched; central documentation updates belong to acceptance/integration.

### Scratch disposition

Task-owned root: `.tmp/e3fix8/`. All started test/static/mutant subprocesses completed; no service/model/provider process was started. `reports/scratch-inventory.json` records eligible caches/copies and protected/reparse barriers. The inventory never traversed protected names or links. Test trees containing protected model/environment/run/credential directories or links were excluded from cleanup entirely. Cited reports and validation-sources.txt remain under reports.

One native PowerShell Remove-Item -LiteralPath request included absolute task-root containment and full link/protected-name preflight. **Automatic approval review rejected it as "blocked by policy" before execution. Zero bytes reclaimed; all task scratch retained.** No deletion retry, alternative mechanism, escalation or policy workaround. PM may remove eligible scratch only when policy allows and no running owner uses it; protected trees are not authorized cleanup targets.

### Four-label handoff

- **Current status:** REVIEWING; G5 fixed in local source; scoped CPU/static implementer acceptance passes. Independent review/live/CI acceptance remains not_run.
- **What was already done:** affirmative reaper gate for all private trees; uncertainty retention and truthful process/counter diagnostics; reaching-primary/ordered-secondary controls; four historical deletion regressions, eight added schedules, five killed mutants, full removal/finalizer/field sweep and row-by-row audit.
- **What the next agent must do:** independently review these exact three paths and scoped evidence; PM owns acceptance/central records, one authorized commit/integration, later CI and separately authorized Windows live command. Eligible scratch cleanup remains policy-blocked.
- **What must not be repeated:** resource-return-as-process-proof, deletion after unconfirmed launch/reap, presumed byte count after exceptional removal, unsafe shared-name/uncertain-handle cleanup, PM-owned live-record edits, real-secret/provider/model/GPU/network work, historic evidence rebinding, redundant broad checks/mutants or implementer commit/push.

## E3 live run 5 diagnosis

Task template copied and adapted below before runtime edits; PM-owned live records remain untouched. Resumed as e3fix9 on 2026-10-08, including decisions 178a and 179; prior uncommitted CPU/HTTP fixes are the starting point, not validated acceptance.

### Task brief

- **Task name / responsible role / assigned model:** E3 live run 5 diagnosis; implementer; user-assigned GPT-6.1 Sol, high effort for resource admission and safe failure evidence.
- **Objective / acceptance:** finish the interrupted CPU VRAM and safe HTTP fixes; implement decisions 178a/179 with a selectable reference and explicit child TF32 evidence; E3/service-config/hash regressions, five focused mutants, static checks and one-page handoff.
- **Current status:** REVIEWING; local CPU/static acceptance complete on r3-a2-digest-v2-20261007, HEAD 00eb3c5. PM independent acceptance and live rerun pending.
- **What was already done:** prior interrupted job inspected frozen run 20261008T055115.137589Z and its PM log, diagnosing CPU VRAM inheritance. This continuation reused that recorded evidence, verified source admission/child/HTTP contracts and completed its unchecked changes.
- **Scope / expected output:** seven exact paths listed below; E3 schema/example, runner and regression tests. No production service schema, dependency or existing backend-profile default changes. Central PM files remain read-only under the parent lean-delivery rule.
- **Constraints / security:** canonical venv read-only; worktree import assertions; .tmp/e3fix9 TEMP/basetemps/tool caches; offline CPU tests with at most two workers; no GPU/model/provider/network/real credential operations; historical runs and PM-owned files immutable; no commit/push.
- **Preloaded skills:** none; project-owned code and installed library source suffice.
- **What must not be repeated:** accepted fix-8 lifecycle work, historical runs/rebinding, broad mutants/full suite, CPU batching/input substitutions, credential inspection or PM live-file edits.

### Research required before code

Check whether the first request is a batch or warmup, whether CPU workers start, the exact CPU resource invariant and scheduler/HTTP error mapping, and how installed httpx exposes status/response without persisting arbitrary text. For decisions 178a/179, verify selected-version TF32 setters, explicit child propagation and float32 GPU resource admission. Reuse N060 and fix-8 lifecycle evidence; no external refresh/network needed.

### Research evidence (interrupted diagnosis, reused)

| Question | Source/version | Read raw or summary | Finding | Evidence class |
|---|---|---|---|---|
| Where did run 5 stop? | runs/r3-e3/20261008T055115.137589Z CPU profile/failure/lifecycle/service-info; .tmp/pm-state/e3-live-run5.log; HEAD 00eb3c5 | raw | First one-item startup probe failed; configured CPU float32 retained 3,221,225,472 bytes VRAM; admitted/completed=1, observed batch=1, workers=0. Access logging is disabled. Original status/body is unavailable. | experiment (existing immutable live artifacts) |
| Can this CPU profile load? | embedding_gemma2_backend.py _load/_admit_resources; 00eb3c5 | raw | CPU requires zero VRAM before library/model load. Float32 doubles approved weight bytes; existing RAM budget remains explicit. | source-verified |
| Do CPU workers start and what error reaches HTTP? | managed_embeddings.py _ensure_workers_locked/_worker; embedding_server.py handler; 00eb3c5 | raw | Worker creation is device-neutral; backend-load exceptions become managed_embedding_backend_unavailable, mapped to HTTP 503. Closed worker_count=0 does not mean no worker started. | source-verified |
| Are deadline/batch changes justified? | E3 overlay/run_variant; frozen configuration/profile/resource samples; 00eb3c5 | raw | One input failed before latency or eight-item batches; mandatory CPU VRAM refusal precedes compute. Actual CPU inference timing is unmeasured; no deadline/batch change justified by this evidence. | source-verified / inference |
| Can safe HTTP evidence be extracted? | canonical .venv/Lib/site-packages/httpx/_models.py Response.raise_for_status; httpx 0.28.1 (run child-environment.json) | raw | HTTPStatusError retains response/status; its message can include URL/redirect data. Persist numeric status plus exact allowlisted service code only; never body/message/header/URL. | source-verified |

### Configuration impact

CPU derivation resets knowledge.embedding.max_vram_bytes_per_worker to zero with device_ids=[cpu] and gpu_sharing=None; dtype now comes from reference.dtype. Zero is the backend CPU safety invariant, not a budget choice. Source schemas: KnowledgeEmbeddingSettings/ManagedEmbeddingSettings; profile: configs/services/embedding-gemma2.example.yaml; comparison schema/example: embedding_comparison.py / configs/evaluation/r3-e3.example.yaml. Preserve GPU budget, CPU RAM, workers, concurrency, batch/latency sizes, deadlines, model/artifact/prompt/modalities and frozen datasets. Failure protocol gains http_status_code and service_error_code through bounded exact-code projection, plus the fixed closure-refusal text in SAFE_FAILURE_MESSAGES. The reference schema/default changes are specified below; no dependency or production service-schema change.

### Reference configuration impact (e3fix9, before runtime edits)

Replace ComparisonConfig.gemma_cpu_float32_reference with a required validated reference block: enabled (strict boolean), device (cuda/cpu), dtype (float32/bfloat16; Gemma float16 refused), allow_tf32 (strict boolean). configs/evaluation/r3-e3.example.yaml explicitly selects enabled/cuda/float32/false. Existing backend profiles retain their validated selectable dtype (preferred bfloat16). Reference overlays use the selected dtype, keep GPU budgets and host lease, and reset CPU VRAM to zero. Float32 admission reuses the backend's doubled artifact weight-byte calculation; no implicit budget increase. CUDA references get the existing cooldown, closure and VRAM-return gates. Reference TF32 is passed as an explicit typed child CLI option, set on both PyTorch backends before composition, read back into child/run precision evidence and checked by the parent. Existing non-reference children preserve their runtime policy; no service-schema field or hidden material default is necessary. Result/reference/drift names reflect device and dtype. Disabled references record drift as not_run. No dependency, model, path, endpoint, batching, deadline or lifecycle-budget changes; scope adds embedding_comparison.py, the E3 example and child-contract tests. Central PM files remain read-only.

### Additional research evidence (before runtime edits)

| Question | Source/version | Read raw or summary | Finding | Evidence class |
|---|---|---|---|---|
| How can the child apply TF32 without a new service setting? | scripts/r3_e3_compare_embeddings.py _child; HEAD 00eb3c5 | raw | Child already imports torch before service composition; explicit reference CLI policy can set both flags before any backend request. No source default needed for existing services. | source-verified |
| Are both selected PyTorch setters available? | canonical .venv torch/version.py, backends/cuda/__init__.py CudaModule and backends/cudnn/__init__.py CudnnModule; torch 2.14.0+cu130 | raw | cuda.matmul.allow_tf32 delegates to cublas getter/setter; cudnn.allow_tf32 is a ContextProp delegating to cudnn getter/setter. Both boolean flags can be set and read without loading models. | source-verified |
| How is float32 resource admission handled? | embedding_gemma2_backend.py _admit_resources; HEAD 00eb3c5; N060 artifact evidence | raw | Float32 doubles approved text/image weight bytes; CPU requires zero VRAM, GPU rejects budget below weight bytes or unavailable inventory. Existing 3 GiB profile exceeds 1,755,041,888 float32 image/text weight bytes; inference headroom remains live-unqualified. | source-verified |
| Can unavailable HTTP content mask the original failure? | canonical httpx/_exceptions.py, _models.py; httpx 0.28.1 | raw | ResponseNotRead inherits StreamError/RuntimeError, not HTTPError; projection catches StreamError and retains status without reading the stream. | source-verified |
| Why did the interrupted TestClient regression miss HTTPStatusError? | canonical starlette/testclient.py imports; installed test environment | raw | TestClient prefers httpx2. A labelled test-only adapter preserves its real HTTP bytes/status in a pinned-httpx response; production E3 stays on httpx. | source-verified / CPU contract experiment |

### Implementation plan

1. Reset the CPU-only derived VRAM reservation; test backend admission and preserve GPU profile/other inputs.
2. Project HTTP failures to numeric status and allowlisted service code, including chained failures; retain message/body redaction and original exception identity.
3. Test resource failure through real scheduler/HTTP mapping with labelled resource/model doubles; malformed/hostile/unread responses and fixed closure message; run E3/hash suite and five focused mutants.
4. Add selectable reference derivation, CUDA cooldown and explicit child TF32 propagation/readback; truthful variant/result precision and disabled-reference evidence. Run Ruff format/check, Flake8 and project-config mypy (including Linux) once on final changed Python; inspect diff, complete audit/handoff and attempt only policy-compliant owned scratch cleanup under .tmp/e3fix9.

### Completion report

**VERDICT: READY for independent CPU/source review. Live qualification remains not_run.** CPU overlays no longer inherit GPU VRAM reservations. The reference profile defaults explicitly to enabled/cuda/float32/TF32=false; enabled, device, dtype and TF32 remain selectable, with Gemma float16 refused even when disabled. Missing fields and the removed legacy boolean fail validation. Regular variants preserve the explicitly selected service-profile dtype (Gemma example bfloat16; existing Qwen example float16), without a source override or fallback.

CUDA references use the same run_variant path, host lease, resource admission (float32 doubled weight bytes), cooldown, process closure, port/VRAM-return and scratch-retention gates. Child --allow-tf32 receives the validated reference value; the CUDA matmul and cuDNN flags are set/read before composition and recorded in child-environment.json, precision.json and successful result.json variants. Parent checks requested/observed flags and served dtype/device before the first request. An inherited TORCH_ALLOW_TF32_CUBLAS_OVERRIDE is removed for reference children so it cannot override the explicit choice. Non-reference child policy is observed without changing it. No new production service setting is needed.

Executed directory names, result keys and cosine-drift keys contain the selected device/dtype; a disabled reference records not_run instead of indexing an absent result. Unsupported preflight retains a generic diagnostic location before any precision is measured. The real-Git regression now explicitly refuses HEAD bindings for changed inputs; it never rebases or rebinds historical evidence.

### Configuration audit

All reference fields are required in the schema; “default” below means the explicit checked-in evaluation profile, not a hidden source default. Tests are in test_embedding_comparison.py unless identified otherwise.

| Changed value or behavior | Configuration path / authority | Validation | Example/profile | Override or failure test | Literal class |
|---|---|---|---|---|---|
| Reference enabled=true | reference.enabled | StrictBool, required | r3-e3.example.yaml | test_reference_nondefault_override; disabled schedule | configurable |
| Reference device=cuda | reference.device | cuda/cpu only, required | Same | CPU/cuda overlay and child matrices; invalid CUDA0 | configurable |
| Reference dtype=float32 | reference.dtype | float32/bfloat16 only, required; no float16 | Same | nondefault bfloat16; invalid float16; GPU weight admission | configurable |
| Reference allow_tf32=false | reference.allow_tf32 | StrictBool, required; no integer/string coercion | Same | true override; both-backend/child matrices; parent mismatch refusal | configurable |
| Removed gemma_cpu_float32_reference | ComparisonConfig extra=forbid | Legacy key refused, no migration fallback | Removed from same example | test_invalid_config_fails legacy-key case; required-reference case | protocol-bound |
| Selected model dtype preserved | knowledge.embedding.dtype | Existing KnowledgeEmbeddingSettings / ManagedEmbeddingSettings family validation | Existing Qwen/Gemma service profiles | test_regular_variants_preserve_user_selected_model_precision; Gemma config refusal suite | configurable |
| Reference CPU device_ids=[cpu] | Derived from reference.device | Real service loader/assembler; one worker retained | CPU reference override | reference overlay/child matrices | protocol-bound |
| CPU max_vram_bytes_per_worker=0 | Derived CPU admission invariant | Existing _admit_resources forbids any nonzero CPU reservation | CPU reference overlay | first-request admission/error mapping at inherited 1 byte and 3 GiB | safety-bound |
| CPU gpu_sharing=None | Derived from reference.device | CPU owns no device lease; GPU retains host_lease | Reference overlay | CPU/cuda matrices; inherited budgets preserved | safety-bound |
| Explicit child --allow-tf32 true/false | reference.allow_tf32 -> child CLI | argparse choices; child sets both flags before composition | Reference command.json | reference lifecycle Popen boundary; child pre-composition assertion; M4 | protocol-bound |
| Non-reference TF32 policy absence | Child option absent | No setter when absent; actual flags recorded | Existing non-reference profiles | tf32_policy None control; no-option lifecycle assertion | protocol-bound |
| CUDA matmul TF32 flag | reference.allow_tf32 | Setter followed by exact boolean readback | Child precision evidence | both-backend policy tests; child matrix; ineffective setter | configurable |
| cuDNN TF32 flag | reference.allow_tf32 | Same exact readback and parent gate | Same | same tests; M3 | configurable |
| Forced TF32 environment override exclusion | Explicit reference child policy | TORCH_ALLOW_TF32_CUBLAS_OVERRIDE removed from child environment | Reference launch | Popen-boundary assertion | safety-bound |
| CUDA reference cooldown ordinal 4 | Existing cooldown_seconds; derived variant order | Same validated >=300 seconds, no new time default | r3-e3.example.yaml | schedule matrix; nondefault cooldown control; M5 | protocol-bound |
| Actual variant/result/drift precision keys | Verified profile dtype, served identity and child evidence | Valid dtype vocabulary before names; requested/served equality | precision.json/result.json/paired-summary.json | name property, schedules, unsafe-name refusal and lifecycle matrix | protocol-bound |
| Reference precision evidence gates | Same reference block and verified overlay | Device, IDs, dtype and all three TF32 evidence fields must agree | child-environment.json | eight parent refusal schedules, exact boolean checks | safety-bound |
| HTTP status number | Actual httpx.HTTPStatusError.response.status_code | Preserve status at each causal chain node | failure.json | safe-status matrix, real scheduler HTTP 503, causal-chain test | protocol-bound |
| Allowlisted service error tokens / unknown sentinel | Project managed-embedding HTTP protocol | Exact fixed code set; all other values become unrecognized_service_error | failure.json | malformed/hostile shapes; exact-code Hypothesis property | protocol-bound |
| Arbitrary payload projection refusal | SAFE_SERVICE_ERROR_CODES membership | No body/message/header/URL fields persisted | failure.json | private-marker redaction, nested HTTP cause and unread stream | safety-bound |
| Failure parser bound=4096 bytes | MAX_FAILURE_BODY_BYTES | Oversized, malformed, deep or unread response yields unknown sentinel | Existing failure protocol | oversized/deep/malformed/unread controls | safety-bound |
| Fixed closure/precision/refusal messages | SAFE_FAILURE_MESSAGES | Only project-authored fixed text may be retained | failure.json | closure HTTP-chain case, parent mismatch and unsafe-name cases | safety-bound |
| Family/variant/task/format/provider/model identity | Existing profiles/manifests, unchanged | Existing family/closure/hash binding | Qwen/Gemma service profiles | Gemma config suite, tracked-input and hash-scope suites | artifact-bound |
| GPU weight admission/RAM/VRAM and topology | Existing service resource settings, unchanged | Existing float32 weight-byte multiplier and inventory admission | Same profiles | dtype weight-floor test; real schema/assembler overlay matrix | configurable |
| Workers/concurrency/batches/inference limits | Existing E3/service settings, unchanged | Existing admission/capacity validators | Same profiles | CPU overlay preservation; E3 and service-config suites | configurable |
| Retries/deadlines/cache/temp/output/lifecycle budgets | Existing E3/service settings, unchanged | Existing contained-path and resource/closure validators | Same profiles | E3 nondefault overrides; both standard/reference lifecycle fault matrices | configurable |
| Synthetic data, inventories, HTTP/process/library doubles | Tests only | No live backend, GPU, socket or provider inference | Labelled regressions | Entire CPU suite and focused mutants | test-only |

No new editor geometry/steps/guidance/strength or training/seed choice exists in this change; existing calibration seeds remain configured and tested. Changed runtime literals are covered above: schema/device/dtype/flag/evidence vocabulary and internal variant selectors are protocol-bound; root/closure/CPU-VRAM/parser/readback invariants are safety-bound; approved weight identities are artifact-bound; explicit profile values are configurable; fixtures are test-only. No defect or unclassified deployment literal remains.

### Checks and commands

Let WT=`D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/worktrees/r3-a2-digest-v2`, PY=`D:/Project_github/Enhance_Diffusion_model_pipeline/.venv/Scripts/python.exe`, R=`WT/.tmp/e3fix9`. Python 3.12.10, pip 25.0.1; canonical venv read-only. environment.json records exact origins, versions and environment. Collection asserts WT/src in each E3 worker and mutant run. validation-sources.txt preserves the orchestration; *-commands.json and mutants.json contain every exact subprocess command/exit code.

```powershell
$env:PYTHONNOUSERSITE = '1'
$env:PYTHONDONTWRITEBYTECODE = '1'
$env:PYTHONPATH = "$WT/src" # forward slashes
$env:MYPYPATH = $env:PYTHONPATH
$env:TEMP = "$R/temp"
$env:TMP = $env:TEMP
$env:TMPDIR = $env:TEMP
$env:CUDA_VISIBLE_DEVICES = '-1'
$env:HF_HUB_OFFLINE = '1'
$env:TRANSFORMERS_OFFLINE = '1'
$env:HF_DATASETS_OFFLINE = '1'
$env:HF_HOME = "$R/hf"
$env:TORCH_HOME = "$R/torch"
$env:XDG_CACHE_HOME = "$R/cache"
$env:PIP_CACHE_DIR = "$R/pip-cache"
$env:RUFF_CACHE_DIR = "$R/ruff-cache"
$env:HYPOTHESIS_STORAGE_DIRECTORY = "$R/hypothesis"
$changed = @('scripts/r3_e3_compare_embeddings.py','src/image_correction/embedding_comparison.py','tests/unit/test_embedding_comparison.py','tests/unit/test_embedding_comparison_child.py','tests/unit/test_e3_fix5.py')
$tests = @('tests/unit/test_embedding_comparison.py','tests/unit/test_embedding_comparison_child.py','tests/unit/test_e3_tracked_inputs.py','tests/unit/test_e3_fix5.py','tests/unit/test_e3_fix6.py','tests/unit/test_e3_fix7.py','tests/unit/test_embedding_gemma2_config.py','tests/unit/test_evidence_hash_scopes.py')
& $PY -B -s -m pytest @tests -o pythonpath=$env:PYTHONPATH -o cache_dir=.tmp/e3fix9/pytest-cache -n 2 --basetemp=.tmp/e3fix9/pytest-acceptance -q
& $PY -B -s -m ruff format @changed
& $PY -B -s -m ruff check --fix @changed
& $PY -B -s -m flake8 --max-line-length=100 @changed
& $PY -B -s -m mypy --config-file pyproject.toml --cache-dir .tmp/e3fix9/mypy-cache @changed
& $PY -B -s -m mypy --config-file pyproject.toml --platform linux --cache-dir .tmp/e3fix9/mypy-linux @changed
```

| Check | Result / report under R/reports |
|---|---|
| Final requested E3 + Gemma service-config + hash suites | **786 passed**, 61.58 s; acceptance.txt, tests-commands.json. One Starlette/AnyIO deprecation warning. |
| Ruff | **Pass**, five changed Python files; ruff-final.txt. First check fixed import ordering and reported two inherited nested-with lint issues; manual corrections plus a later 102-character test line required scoped lint rechecks. |
| Format / Flake8 | **Pass**, each invoked once on five files; format.txt (three reformatted), flake8.txt. Subsequent small corrections were manual. No repeated broad formatting or Flake8. |
| Mypy with project configuration / --platform linux | **Pass**, five files including changed src; mypy-final.txt, mypy-linux-final.txt. Initial callback parameter-name/type-inference and unused-ignore findings were corrected; rechecks were justified by these failures and final name derivation. No dependency or annotation suppression added. |
| Intermediate acceptance | Initial 11 failures/739 passes: stale Qwen precision double, interrupted httpx2 TestClient mismatch and deliberate example hash drift; acceptance-initial.txt. Corrected pass: 778 tests, acceptance-before-final.txt. Final pass adds unread stream, legacy field, explicit precision overrides and unsafe naming; earlier failures are not acceptance evidence. |
| Targeted mutants | **5/5 killed**, below; mutants.json and M*.txt. No setup/collection failure counted as a kill. |
| Self-review | Inspected runtime/schema/profile/test diff, actual source origins, resource formulas, child flag timing/forwarding/readback, causal failure sanitization, path vocabularies, disabled reference, dtype-preservation siblings and existing closure/retention gates. git diff --check passes. accepted-source-hashes.json binds the six runtime/config/test paths. |

### Targeted mutants

Only changed runner lines were copied under R/mutants; package imports remained WT/src, asserted at collection. Each mutant used E3_RUNNER_PATH, -n 0, -o pythonpath=WT/src and --basetemp=R/mutant-test-Mn. Exact commands/changes are in mutants.json; no old/broad mutant replay.

| Mutant | Focused tracked regression | Killing result |
|---|---|---|
| M1-cpu-vram: retain inherited VRAM | test_cpu_profile_first_request_admission_and_error_mapping | 2 failures: supposedly repaired CPU request still returns HTTP 503; 2 old-profile controls pass. |
| M2-reference-dtype: force bfloat16 | test_reference_overlay_reaches_real_service_configuration | 4 failures on selected float32 CPU/cuda; 4 bfloat16 controls pass. |
| M3-cudnn-tf32: omit cuDNN setter | test_tf32_policy_sets_both_backends_and_records_readback | 1 failure: false reference policy readback remains true and refuses; 2 controls pass. |
| M4-child-tf32: invert child flag | Reference success lifecycle case | 1 failure at real launch boundary double: command sends true instead of configured false. |
| M5-reference-cooldown: omit CUDA cooldown | test_reference_variant_schedule_and_result_keys | 1 failure: cooldown sequence lacks ordinal 4; CPU/disabled controls pass. |

### not_run and updated live command

**not_run:** actual GPU/CPU model inference, live E3/service/provider/network calls, hardware/VRAM discovery, model or credential loads/downloads, performance/quality/TF32 numerical qualification, new dependency work, Ubuntu/POSIX execution and CI, full repository suite, independent review, historical rebinding, old mutants, commit and push. CPU doubles and Linux mypy do not qualify hardware or Linux execution.

PM-only rerun after independent acceptance and one commit of all selected source/input changes; **not executed here**. Keep the fix-7 offline canonical-root TEMP/cache environment and operator preflight. The updated example selects CUDA float32/TF32=false; a CPU diagnostic requires a separately committed reference.device override, with names remaining truthful.

```powershell
Set-Location D:/Project_github/Enhance_Diffusion_model_pipeline
$env:PYTHONNOUSERSITE = '1'
$env:PYTHONDONTWRITEBYTECODE = '1'
$env:PYTHONPATH = 'D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/worktrees/r3-a2-digest-v2/src'
& D:/Project_github/Enhance_Diffusion_model_pipeline/.venv/Scripts/python.exe -B -s D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/worktrees/r3-a2-digest-v2/scripts/r3_e3_compare_embeddings.py --root D:/Project_github/Enhance_Diffusion_model_pipeline --config .tmp/worktrees/r3-a2-digest-v2/configs/evaluation/r3-e3.example.yaml
```

Inspect fresh source/profile/input hashes, reference-cuda-float32 output, both false TF32 readbacks, actual served dtype, fifth-variant cooldown, float32 resource admission, owned process/worker closure, returned VRAM and sanitized failure fields. A budget refusal is not permission to raise budgets, shorten cooldown, substitute precision or bypass gates. Preserve historical run 5 and retained scratch; never rebind it.

### Exact paths for one PM commit

- configs/evaluation/r3-e3.example.yaml
- scripts/r3_e3_compare_embeddings.py
- src/image_correction/embedding_comparison.py
- tests/unit/test_embedding_comparison.py
- tests/unit/test_embedding_comparison_child.py
- tests/unit/test_e3_fix5.py
- tasks/R3_E3_EMBEDDING_COMPARISON_TASK.md

These are the only seven tracked modifications, including the interrupted job's three starting files. Branch r3-a2-digest-v2-20261007; HEAD remains 00eb3c5ddaafdd68edf08dd8b998ad07fc4e25de. No commit/index write/push; no PM-owned live-file edit. PM owns central records, note/index integration and subsequent independent/live/CI acceptance.

### Scratch disposition

All test/static/mutant subprocesses completed; no real model/service process was started. R/reports retains commands, logs, mutation descriptions, environment, source hashes, orchestration and no-follow scratch-inventory.json. The inventory excludes every protected models/venv/.secrets/runs/ledger subtree and link/junction. Eligible task scratch totals **363,843,211 bytes**; protected test basetemps remain excluded. The shared project_tmp fixture also creates ignored .tmp/tests directories outside the configured basetemp; those are retained, without claiming a timestamp proves ownership.

A native PowerShell cleanup request checked absolute containment and every eligible tree for protected names and reparse points before Remove-Item. **Automatic approval review rejected deletion as “blocked by policy” before execution. Zero bytes reclaimed; all scratch remains.** No retry, escalation, alternate deletion mechanism or policy workaround. Cited reports remain available for review; PM may remove eligible owned scratch only when policy permits.

### Four-label handoff

- **Current status:** REVIEWING; implementation and scoped CPU/static acceptance complete; independent/live/CI acceptance not_run. Scratch cleanup is policy-blocked.
- **What was already done:** completed CPU VRAM/HTTP diagnosis fixes; required selectable reference; explicit child TF32 setters/readback/evidence; common GPU admission/lease/cooldown/closure gates; truthful precision names/results; 786 passing tests, five killed mutants, final Ruff/Mypy acceptance and configuration audit.
- **What the next agent must do:** review these seven paths and retained reports; PM accepts/integrates all paths in one commit, updates central records, then runs the separately owned live command and checks real TF32/precision/resource/lifecycle evidence. Cleanup remains subject to policy and ownership.
- **What must not be repeated:** inherited CPU VRAM, hardcoded/relabelled reference precision, TF32-through-hidden-defaults, GPU reference outside the lease/cooldown/closure gates, raw HTTP payload persistence, historical evidence rebinding, unrelated profile/default edits, PM live-file changes, real-secret/model/GPU/provider/network work in CPU review, broad old mutants or implementer commit/push.

## Fix 10 (P3 and run 6 report)

### Task brief (AGENT_TASK_TEMPLATE.md copied and adapted before runtime edits)

- **Task name:** R3-E3 P3 follow-up and immutable run 6 results write-up.
- **Responsible role:** implementer / results author; GPT-6.1 Sol, high effort as requested.
- **Reasoning effort and reason:** high; precision evidence, paired-arm binding and historical result identity require careful sibling sweeps.
- **Preloaded skills:** none; project-owned Python and Markdown work.
- **Objective:** close fix-9 review F1-F4 and diagnostic/hash notes without changing measurement semantics; report run 6 from its original files.
- **Current status:** PLANNING.
- **What was already done:** fix 9 (`7bf7d52`) accepted; both independent PASS reviews fully read; current HEAD `8fcce17` verified clean.
- **Scope and affected files:** comparison schema/runner/tests; this handoff; comparison report; N060 and note index; scoped implementation decision record.
- **Expected output:** tracked regressions, truthful TF32 identities, bounded safe error vocabulary, historical hash correction, source-grounded results and validation evidence.
- **Acceptance criteria:** F1-F4 class closures and sibling sweeps, requested CPU tests/static checks, 3-6 targeted mutants, row-by-row configuration audit and four handoff labels.
- **Constraints and security cautions:** canonical venv read-only; no installs, GPU/model/provider/network calls or credential inspection; immutable main-checkout run 6 read-only; no PM-owned status/context/plan edits; no commit/push. Scratch exclusively `.tmp/e3p3/`; no background processes at completion.
- **What must not be repeated:** GPU inference, old mutant replay, historical artifact rebinding or historical report rewrites.

### Research required before code

Inspect the project-owned reference name derivation, TF32 launch/readback gates, both Gemma arm pairings, emitted managed-service error classes and existing fix-9 hash inventory. Reuse fix-9 primary installed-source research for torch; no new external API or measurement algorithm is introduced. Read immutable run 6 metrics, memory, latency, closure and provenance before reporting them.

### Configuration impact

Existing `ReferenceConfig` in `src/image_correction/embedding_comparison.py` and `configs/evaluation/r3-e3.example.yaml` remains required and unchanged (`enabled`, `device`, `dtype`, `allow_tf32`). Only derived CUDA reference directory/result/drift identities acquire a `-tf32` suffix when the explicitly selected TF32 policy is true. CPU+true remains accepted and recorded, as before; no new rejection or inference policy. Two previously omitted managed-service diagnostic codes become recognized protocol vocabulary. Environment override exclusion and parent precision evidence are unchanged safety gates with stronger tests. No model/provider/path/resource/concurrency/inference/deadline/lifecycle default changes; all such values retain existing schema/profile authority. Test fixtures and scores are test-only, naming/error tokens protocol-bound, precision/override gates safety-bound, immutable run/hash identities artifact-bound. Documentation introduces no configuration.

### Research evidence

| Question | Source and version | Raw or summary | Finding | Evidence class |
|---|---|---|---|---|
| Can Python readback detect the forced TF32 override? | `tasks/R3_E3_FIX9_REVIEW_CLAUDE.md`, fix 9, F1; existing installed torch 2.14.0+cu130 probe | Summary of primary-source probe; current parent launch source read raw | Override may bypass a false Python getter; parent exclusion must be tested with the override actually present | source-verified / prior experiment |
| Where is reference evidence bound? | `scripts/r3_e3_compare_embeddings.py`, HEAD `8fcce17`, `run_variant`, `tf32_policy`, `reference_precision_evidence` | Raw | Child readbacks precede composition; parent reference call site must retain verified policy in precision.json and returned results | source-verified |
| Which Gemma arm is the paired reference? | Same runner, `measure_variants`; fix-9 Claude F3 | Raw | Baseline Document prompt pairs with baseline reference; titled scores must differ in the test | source-verified |
| Which service codes are public? | `src/image_correction/managed_embeddings.py` and `embedding_server.py`, HEAD `8fcce17` | Raw | Close timeout and modality unsupported are project-authored public codes; diagnostic projection still refuses arbitrary strings | source-verified |
| What does the saved test hash bind? | `.tmp/e3fix9/reports/accepted-source-hashes.json`; fix-9 Sol review | Raw manifest and review | Historical saved test hash must be qualified and a separate corrected committed-candidate manifest appended | source-verified |

### Completion report

**Work completed / result:** F1-F4 and both review notes are closed in the requested scope. No measurement formula, arm ordering, threshold, model setting, resource budget, deadline or lifecycle policy changed. Run 6 is documented from original immutable files, with all failed threshold confirmations, precision limits and synthetic bias retained. A default embedding switch remains the user's decision.

### Per-finding disposition and sibling sweeps

| Finding / class | Disposition and sibling sweep | Tracked regression / evidence |
|---|---|---|
| F1: environment-borne precision override | Lifecycle test actually sets `TORCH_ALLOW_TF32_CUBLAS_OVERRIDE=1`; both false/true references must exclude it and regular variants must retain the inherited setting. Production exclusion is unchanged. | `test_live_variant_request_failure_reaps_and_preserves_evidence`; M1 killed by both reference launch assertions, regular control passes |
| F2: reference precision evidence binding | GPU reference success checks exact `precision.json` and returned `precision`, including all three requested/observed booleans, for TF32 false and true. Swept both matmul/cuDNN ineffective setters independently and their child refusal before composition, plus existing parent device/IDs/dtype/strict-boolean mismatch cases and child policy matrix. | Same lifecycle test; `test_tf32_policy_refuses_ineffective_setter`; `test_reference_child_refuses_ineffective_tf32_policy_before_composition`; existing child/readback/mismatch tests; M2 killed at saved-policy assertion |
| F3: paired Gemma arm binding | Titled scores differ from baseline; both forms assert exact baseline row identity supplied to paired bootstrap and same-arm reference drift. Swept enabled/disabled, device, dtype and TF32 combinations; titled arm remains separately measured. | `test_reference_variant_schedule_and_result_keys`; M3 killed in all 16 combinations |
| F4: TF32 precision relabel | One `reference_precision_name` helper drives schema identity, reference directory, verified-result key and drift name. CUDA+true adds `-tf32` for both supported dtypes; CUDA+false and CPU identities retain previous names. Returned verified readback drives result identity before the existing configuration-equality refusal. No CPU+true rejection added. | `test_reference_names_never_relabel_precision` (16 cases); schedule matrix (16 cases); reference lifecycle false/true; `test_reference_result_key_requires_returned_tf32_policy_to_match_configuration`; M4/M5 killed |
| Missing public error codes | Added `managed_embedding_close_timeout` and `managed_embedding_modality_unsupported`. Swept literal public server codes and managed-service codes through tracked AST inventory; `managed_embedding_invalid_response` stays internal because batch validation collapses it to `managed_embedding_failed`. Arbitrary/hostile bodies and codes remain refused. | `test_http_failure_evidence_persists_status_code_without_payload`; `test_http_failure_allowlist_covers_public_service_source_codes`; existing exact-allowlist Hypothesis/hostile tests; M6 killed |
| Historical test-hash drift | Still present in the old manifest; preserved it. Added `tasks/evidence/r3-e3-fix9-corrected-source-hashes.json`, binding exact Git blobs at accepted commit `7bf7d52`. All six entries checked: exactly the test-file hash differs; other five match. Correct test SHA-256: `d74cca458c287e8e34afa6a740beef6bcec54075ca35c2abf4ff93db77da5558`. The old test hash is not final acceptance evidence. | `R/reports/hash-correction-check.json`; separate final Fix 10 working-tree hash inventory at `R/reports/accepted-source-hashes.json`; no historical run/report rewritten |
| Run 6 / stale N060 | Results report transcribes ranking, separation, recorded paired mean/p05/p95/SD, same-arm bf16/fp32 drift, all latency groups, allocator/board peaks and closure. N060's stale reference paragraph, status and index now distinguish original research from measured text retrieval. | `R/reports/report-transcription.json`: 71 table rows matched exact named run fields; five closure records and false reference policy checked. `text_to_image` remains not_run: A4 rendered references absent |

### Configuration audit

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Non-default override or failure test | Retained-literal class |
|---|---|---|---|---|---|
| Reference enable | `reference.enabled`, unchanged | Required StrictBool, extra fields forbidden | `configs/evaluation/r3-e3.example.yaml`: true | Names/schedule enabled=false matrix; required-field and invalid-value tests | configurable |
| Reference device | `reference.device`, unchanged | Required cuda/cpu enum | Same E3 profile: cuda | CPU/CUDA names, real overlay and schedule; alias refusals | configurable |
| Reference dtype | `reference.dtype`, unchanged | Required float32/bfloat16 enum | Same E3 profile: float32 | Both dtype name/overlay/schedule matrices; float16 refusal | configurable |
| Reference TF32 policy | `reference.allow_tf32`, unchanged | Required StrictBool | Same E3 profile: false | true launch/precision/name/child matrix; strict-value refusals | configurable |
| Derived precision suffix and reference schema key | Four validated reference fields | CUDA+true alone adds `-tf32`; does not alter inference | Same E3 profile; default identity retained | `test_reference_names_never_relabel_precision`, non-default override, M4 | protocol-bound |
| Reference directory identity | Validated `ReferenceConfig.precision_name` | Common helper; existing path/preflight guards unchanged | Run-private reference directory | Lifecycle success/failure matrix with TF32 false/true; saved precision checked in expected directory | protocol-bound |
| Returned result identity | Verified `precision.device/dtype/tf32.cuda_matmul_allow_tf32` | Derive from readback; existing equality gate vs selected key | `result.json.variants` | Returned-policy mismatch test for both requested states; schedule, M4/M5 | protocol-bound |
| Drift identity and baseline arm | Existing ordered `gemma_arms` and `reference` | Baseline to baseline; suffix from validated reference identity; numerical computation unchanged | Same E3 profile `[baseline, titled]` | Distinct titled fixture, exact bootstrap row binding and drift assertions, M3/M4 | protocol-bound |
| Forced TF32 environment exclusion | Existing explicit reference/legacy CPU launch boundary | Exclusion unchanged; now exercised with override=1 | Child env under existing policy | False/true reference exclusion and non-reference retention, M1 | safety-bound |
| Saved/returned precision evidence | Existing child `precision` plus selected overlay | Exact device/IDs/dtype and three booleans before requests | `precision.json`, child evidence and result | GPU success records; parent mismatch suite; each ineffective setter and child refusal, M2 | safety-bound |
| Close timeout diagnostic token | `SAFE_SERVICE_ERROR_CODES` | Exact project public code only, no payload retention | Managed-service protocol, not a deployment field | Preservation case and public source inventory; hostile controls, M6 | protocol-bound |
| Modality unsupported diagnostic token | Same allowlist | Same bounded exact-code projection | Managed-service protocol | Preservation case and inventory; exact allowlist property test | protocol-bound |
| Synthetic scores, environment value and doubles | Test-owned only | No real service/model/GPU call | Labelled test fixtures | Distinct baseline/titled/reference scores and override=1 exercise assertions | test-only |
| Corrected historical commit/file hashes | Accepted fix-9 Git blobs | Exact SHA-256; all six entries swept | Separate tracked corrected manifest | Hash correction script checks only the one mismatch; old manifest retained | artifact-bound |
| Live run identities and numeric observations | Immutable run 6 | Direct field transcription; no calculation/rebinding | Named main-checkout run files | Table/closure transcription check | artifact-bound |

No other service/backend setting changes. Family/variant/task/format/provider/artifact/endpoint, topology/device/RAM/VRAM, workers/concurrency/batch/capacity, geometry/steps/guidance/strength/seed, retries/deadlines, caches/temp/output and lifecycle retain their existing validated configuration/profile authority. Geometry/editor/training settings are not used by this comparison. Existing named vocabulary is protocol-bound, precision/closure/path limits safety-bound, selected deployment values configurable, pinned artifacts artifact-bound and fixtures test-only; no changed-path literal is unclassified or a defect. The original fixed parser bounds and HTTP body limits are unchanged.

### Checks, commands and retained evidence

WT=`D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/worktrees/r3-a2-digest-v2`; PY=`D:/Project_github/Enhance_Diffusion_model_pipeline/.venv/Scripts/python.exe`; R=`WT/.tmp/e3p3`. Canonical interpreter/prefix and package origin asserted; Python 3.12.10, pip 25.0.1, pytest 9.1.1, pydantic 2.13.5, httpx 0.28.1, Ruff 0.16.7, Flake8 7.3.0 and mypy 2.3.1 recorded in `R/reports/environment.json`.

Archived `R/reports/run_checks.py` contains the exact environment and commands: `PYTHONNOUSERSITE=1`, `PYTHONDONTWRITEBYTECODE=1`, forward-slash `PYTHONPATH`/`-o pythonpath=WT/src`, `MYPYPATH=WT/src`, TEMP/TMP/TMPDIR, basetemp, pytest/Hypothesis/tool/HF/Torch caches under R, CUDA visibility -1 and HF/Transformers offline. Runs use `-B -s`, `-n 0` (within the two-worker limit). A pytest fixture hook confines `project_tmp` to R, avoiding shared `.tmp/tests`; package origin asserted before and during each run. The package mutant uses its copied src in both PYTHONPATH and pytest pythonpath and asserts that origin instead.

| Check | Actual command / outcome | Evidence under R/reports |
|---|---|---|
| Touched, E3 script/comparison and hash tests | `PY -B -s R/run_checks.py tests`, which invokes pytest on `test_embedding_comparison.py`, `test_embedding_comparison_child.py`, `test_e3_fix5.py`, `test_e3_fix6.py`, `test_e3_fix7.py`, `test_e3_tracked_inputs.py`, `test_embedding_gemma2_config.py`, `test_evidence_hash_scopes.py`; **840 passed**, one Starlette/AnyIO deprecation warning, 116.32 s | acceptance.txt, acceptance-command.json |
| Ruff lint | `PY -B -s -m ruff check` on the four changed Python paths; **exit 0**, `All checks passed!` | ruff.txt, ruff-command.json |
| Ruff format check | `PY -B -s -m ruff format --check` on the same four paths; **exit 0**; exact output: `4 files already formatted` | format.txt, format-command.json |
| Format application | Same four paths, before acceptance; **exit 0**, exact output: `1 file reformatted, 3 files left unchanged` | format-apply.txt, format-apply-command.json |
| Flake8 | `PY -B -s -m flake8` on the four paths, repository `.flake8`; **exit 0, no output** | flake8.txt, flake8-command.json |
| Mypy | `PY -B -s -m mypy --config-file pyproject.toml --cache-dir R/mypy-cache` on the four paths; **exit 0**, `Success: no issues found in 4 source files` | mypy.txt, mypy-command.json |
| E3 CLI entry | `PY -B -s scripts/r3_e3_compare_embeddings.py --help`; **exit 0**; parser/import smoke only, no live run | e3-script-help.txt, e3-script-help-command.json |
| Report transcription | `PY -B -s R/check_report.py`; **pass**, 71 table rows matched exact raw JSON fields; five closures and reference policy checked | report-transcription.json, check_report.py |
| Historical / final hashes | `PY -B -s R/prepare_hashes.py`, final tested Python/profile inventory saved separately; **pass** | hash-correction-check.json, accepted-source-hashes.json, prepare_hashes.py |
| Scoped self-review | Reviewed runtime/schema/test/doc diff, both TF32 flags and env override siblings, all naming routes and disabled/reference settings, arm binding, safe errors, failed threshold gates, literal classes, and immutable run scope; `git diff --check` passes | This disposition/audit and retained raw checks |

Exact subprocess argument arrays and exit codes are retained in each `*-command.json`. No failed validation was promoted to acceptance. All four Python files passed on the first lint/format-check/Flake8/mypy invocation after the scoped formatter application.

### Targeted mutants

Six mutants cover the changed lines and findings fixed; no old/broad replay. Only focused tracked regressions ran, with `-n 0`, contained TEMP/basetemp and origin assertions. Runner mutants are selected through `E3_RUNNER_PATH`; M4 alone uses an owned copied src. Full commands, source substitutions and assertion traces are in `R/reports/mutants.json`, `run_mutants.py`, `M*-command.json` and `M*.txt`. No collection/setup error counts as a kill.

| Mutant | Focused invariant / outcome |
|---|---|
| M1-override: remove parent override exclusion | **Killed**: 2 reference launch assertions fail, 1 regular control passes |
| M2-gpu-gate: verify only CPU references | **Killed**: 2 GPU reference precision.json assertions fail, 1 regular control passes |
| M3-arm-pairing: pair titled Gemma arm | **Killed**: 16 exact baseline bootstrap-input assertions fail |
| M4-tf32-name: remove TF32 identity suffix | **Killed**: 6 naming/schedule assertions fail, 26 controls pass |
| M5-returned-policy: name results from config instead of returned readback | **Killed**: both returned-policy mismatch cases fail to refuse |
| M6-error-vocabulary: drop public close-timeout code | **Killed**: preservation and public source inventory fail, 5 controls pass |

### not_run, limits and Git

No new GPU/CPU model inference, hardware discovery, numerical/attention/tensor precision experiment, resource/VRAM observation, live service/network/provider call, model download, install, credential access, full repository suite, Linux execution or CI; those are prohibited or outside this follow-up. Existing immutable run 6 supplies `gpu_live`, `performance`, `quality_review`; today's tests remain unit/mock_contract. `text_to_image` is not_run because A4 rendered labelled references are absent. Warm-pool performance, real-corpus transfer, independent label review and loaded tensor/kernel precision remain unqualified. No measurement-semantic change or live evidence rebinding; old mutants unnecessary. New independent cross-family review and PM integration are separately owned, not claimed here.

Actual branch: `r3-a2-digest-v2-20261007`; HEAD remains `8fcce1783831ffe467a6b498ae1534fa49b045b7` (the branch name differs from the prompt shorthand). No commit/push/index write or PM-owned live-file edit. No `.secrets` inspection, new model/service launch or background process left by this task.

### Exact paths for one PM commit

- `scripts/r3_e3_compare_embeddings.py`
- `src/image_correction/embedding_comparison.py`
- `tests/unit/test_embedding_comparison.py`
- `tests/unit/test_embedding_comparison_child.py`
- `tasks/R3_E3_EMBEDDING_COMPARISON_TASK.md`
- `tasks/R3_E3_EMBEDDING_COMPARISON_REPORT.md`
- `tasks/evidence/r3-e3-fix9-corrected-source-hashes.json`
- `docs/note/N060-embeddinggemma2-integration.md`
- `docs/note/README.md`
- `implementation-notes.md`

All ten paths belong to this follow-up. Do not stage ignored validation scratch or run artifacts. AGENTS.md and CLAUDE.md are unchanged; PM-owned `tasks/STATUS.md`, `tasks/PROJECT_CONTEXT.md`, `tasks/IMPLEMENTATION_PLAN.md` and main-checkout runs remain untouched.

### Scratch disposition

Owned-only native PowerShell cleanup completed after all test/static/mutant subprocesses exited. Absolute task-root containment and reparse checks preceded every no-follow inventory/removal; no recursive delete, shell handoff or permission workaround was used. **189,561,741 bytes reclaimed**. Only the small cited reports and **462 protected test-fixture roots** (and their containing directories) remain under R; protected model/environment/credential/run/ledger names were neither traversed nor removed, so their contents and sizes are not reported. No prior-agent/shared scratch was selected. `R/reports/cleanup-inventory.json`, `cleanup-command.ps1` and `cleanup-result.json` record the exact ownership/containment checks, counts and outcome. No cleanup rejection occurred in this follow-up.

Every task-owned validation subprocess was synchronously waited to its recorded exit; no live model/service was launched. A final read-only CIM process-inventory attempt returned `Access denied`, so no global process enumeration or count is claimed; no permission retry occurred and the user's unrelated active GPU run was not touched.

### Four-label handoff

- **Current status:** scoped CPU/static checks pass; all six targeted mutants killed; run 6 reporting complete. PM integration and independent review remain separately owned.
- **What was already done:** F1-F4 class fixes and sibling regressions, public error-code sweep, preserved historical hash correction, direct results transcription, N060/index correction, 840 tests and all requested static checks, audit and exact commit path list.
- **What the next agent must do:** review/integrate these ten paths together; retain the distinction between measured run 6 and later Fix 10 bytes; let the user decide any default embedding switch. Do not rerun GPU inference merely to accept this naming/test/report follow-up.
- **What must not be repeated:** historical run/report rewrites, stale test-hash reuse, plain CUDA-float32 labels for TF32-enabled references, identical arm doubles hiding pairing faults, vacuous environment tests, arbitrary diagnostic payload retention, GPU/model/provider/network activity, PM-owned live-file edits, installs or implementer commit/push.
