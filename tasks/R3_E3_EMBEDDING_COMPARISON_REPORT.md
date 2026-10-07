# R3-E3 Embedding comparison report

Date: 2026-10-08. Branch: `r3-a2-digest-v2-20261007`, source base `5087f5a`. **NOT READY for a backend/default decision: live measurements are blocked.** Implemented evaluation tooling and CPU contracts are available for review. No production default, service profile, threshold or index was changed.

## Measured results and the live blocker

One authorized invocation ran from `D:/Project_github/Enhance_Diffusion_model_pipeline`, using canonical `.venv`, this worktree's `src`, disabled user site/bytecode, and offline flags. The first evidence-directory write failed:

```text
PermissionError: [WinError 5] Access is denied:
D:\Project_github\Enhance_Diffusion_model_pipeline\runs\r3-e3
```

This session's writable root is the worktree. Canonical evidence creation is a prerequisite to starting services. No server, model worker, GPU inference, model bootstrap, generated credential, sampler or cooldown was started. No retry was made. No canonical live evidence directory was created; the tool result is preserved in the task record. Existing runs, models, venvs and real credentials were not modified or inspected. No networking was performed.

| Backend / evaluation arm | Recall@1/5/10, MRR, nDCG, separation | Latency p50/p95, startup | Peak VRAM / RSS, release |
|---|---|---|---|
| Qwen current and candidate instruction, canonical JSON and prose | not_run: canonical write denied | not_run | not_run |
| Gemma baseline and titled, canonical JSON and prose | not_run: canonical write denied | not_run | not_run |
| Gemma offline 512/256-dimensional analyses and CPU float32 reference | not_run: no native vectors produced | not_run | not_run |
| Separate four-case sanity pilot, both backends | not_run: canonical write denied | not_run | not_run |
| Gemma text-to-image | **not_run: A4 has not supplied rendered labelled reference images** | not_run | not_run |

There is no measured winner, threshold band, speedup, VRAM reduction or quality claim.

## Frozen data and method

`evaluation-data/r3-e3-v1/synthetic-v1.jsonl` contains 48 records, 192 positive queries, 24 contradictory-facet near-misses and 80 no-match queries (64 in-domain, 16 out-of-domain). Dataset SHA-256: `90b5f196af31d7b3936fee33d939c245420c115b6eb50b16a9c0e4456f679695`. The manifest and README record synthetic origin, author model as user-assigned, generator version, labels and interpretations. The existing four-query/eight-document smoke texts are copied verbatim into a separate pilot file. A4 can reuse these tracked text files after independent label review.

The harness compares identical text forms through production service composition: Qwen 1024 dimensions and its current/candidate instruction; Gemma 768 dimensions, bf16, verified SearchQuery/Document prefixes, plus an explicitly hashed evaluation-only titled prompt. Every document/query embedding batch, raw per-query cosine matrix, FTS5/fused diagnostic, repeat drift and latency trial is persisted. Each service is owned separately, authenticated with generated disposable TLS/bearer material, stopped with an owned sentinel and bounded process-tree reaping, and checked for closed workers, free port and board-memory return. N060's cooldown between GPU runs is applied between each of the four GPU arm instances: three configured 300-second intervals. This includes the Qwen-to-Gemma interval. Child allocator peaks and sampled board peaks are distinct. Micro-batching is checked from the production scheduler snapshot, separately from retrieval quality.

Threshold derivation follows N059 section 8 on calibration data only: C has 36 objects and 56 negatives; H has 12 objects and 24 negatives. Let N95 be the calibration negative top-1 cosine p95 and P10 the positive best-relevant cosine p10. If `P10-N95 >= 0.05`, the proposed point is `N95 + 0.60*(P10-N95)`. Otherwise use the lowest observed inclusive threshold with a one-sided exact 95% FAR upper bound at most 0.10; report weak separation and reject useful-threshold claims if recall is below 0.50. Object clusters and independent negatives are bootstrapped 2000 times; stability needs threshold SD at most 0.02, with leave-category-out FAR at most 0.15. Freeze the point before H: its FAR must be at most 0.10 and conservative object recall at least 0.75. **No numerical threshold can be derived until real vectors exist.** These values are explicit evaluation proposals in the example, not deployed settings. For scale, zero false accepts bound FAR at about 5.21% for 56 negatives and 11.73% for 24; these are mathematical bounds, not measured embedding results.

## Validation and limitations

Windows CPU: 114 tests passed before final refinements; affected deltas passed 7 lifecycle/config cases, 17 strict-config cases, 8 real path-resolution/cache cases, a worker-origin case and a simulated-clock cooldown case. Ten copied-source mutants were killed with source origins verified. Ruff check and format check pass on all four Python files. The requested configured-scope mypy ran once: two missing list annotations in the new module, 180 source files checked. Both annotations were corrected; final focused module typing passes. The full configured scope was not rerun, honoring the bounded request. Exact commands and evidence paths are in the task file.

The same agent authored the dataset and runs the comparison; labels are synthetic and have not received independent review. Keywords repeat record names, bilingual aliases deliberately aid retrieval, held-out objects come from later list positions, and the 24 material contradictions are concentrated in the first categories. Results, when available, concern only this synthetic corpus. The canonical JSON is a simplified evaluation schema, not a production knowledge import. Confirmation negatives use N059's explicit 56/24 counts (70/30), while objects use integer-stratified 75/25; object recall conservatively requires all four phrasings. Queries from an object are correlated. The bootstrap uses full positive-object clusters, and exact query intervals must not be read as independent-object evidence.

The shipped profiles unload at queue drain. The operator reports end-to-end HTTP timings with load/queue effects and separately records first-request startup; unload may finish after reply. **Steady-state warm latency is not_run without an explicitly approved warm pool.** Sampled board peaks can miss brief transients; allocator peaks are separately recorded. GPU/CPU live, visual acceptance, real-corpus transfer, Linux, H200 and multi-GPU performance remain unmeasured. There are no image metrics and no fabricated Qwen image baseline.

Recommendation: retain the currently selected Qwen default while the comparison is unmeasured. Have an operator with canonical-root write access review and run the frozen harness once, then review labels and the resulting quality/resource tables before proposing a switch. Any default switch remains the user's decision. Do not retry this denied action in the current restricted session or move its live evidence into the worktree.

Git delivery: staging failed on the canonical worktree `index.lock` with permission denied. HEAD remains `5087f5a`; no commit or push, all changes unstaged. Cleanup: automatic command review blocked deletion; 0 bytes reclaimed and 241,577,279 bytes of owned scratch retained (61,266 bytes are small reports). No deletion bypass was attempted. An authorized later operator must remove only this task's owned temporary trees, preserving cited reports.
