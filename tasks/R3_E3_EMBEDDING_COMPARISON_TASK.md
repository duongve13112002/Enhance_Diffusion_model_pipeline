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
