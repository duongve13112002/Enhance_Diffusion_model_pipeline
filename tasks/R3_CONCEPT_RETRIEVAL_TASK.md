# R3-CONCEPT-RETRIEVAL (decisions 359-362; R-258, R-261), high-risk

- **Role:** implementer, Claude Opus 5.5 (`claude-opus-5-5`, Claude Code). Effort: not stated by the brief.
- **Current status:** Step 0 written; STOP for PM approval and the decision-130 Gemini pre-mortem. No code, config, GPU, download, Haiku or network call yet.
- **Sources read:** `docs/note/R3-automatic-concept-retrieval.md` (all), N059 (all), `docs/retrieval.md`, `tasks/EDITOR_VLM_RULES.md`, LESSONS digest, decisions 340-362, on branch `r3-kb-import-20261015` (`aba8074b`): `reference_retrieval.py` 60-780, `knowledge_text_projection.py` (all), `knowledge_auto_bundles.py` 639-748, `knowledge_production.py` 1490-1587, `configs/dev.yaml` 1535-1723, `gpu_lease.py` symbols; Phase A0 task file steps 12-25 (`.tmp/worktrees/r3-phase-a0`, item e done, its script `scripts/r3_a0/kb_embedding_compare.py` not yet merged). Not read: `docs/knowledge-platform.md` beyond its size, N060 and N029 beyond what note R3 cites (read in batch 1 before code).

## Step 0

### 1. Unknowns and failure modes

| # | Risk | How it fails | Mitigation in the plan |
|---|---|---|---|
| U1 | The only local Qwen on this host is Qwen3.5-2B (N029: cannot split or translate multilingual text; A0 item c: 3/67 trusted plans). | Local cards for most concepts are empty or wrong; escalation to Haiku would need about 500 calls (40/day). | Acceptance filter drops bad names; Haiku only for a fixed, stratified subset (section 4); report per card route. |
| U2 | A0 item e: neither embedder separates "no match" by cosine (Gemma none-max 0.726 vs gold top-1 mean 0.738); Gemma ranks better (R@1 0.762 vs 0.650) but needs `.venv-embedding-gemma2` (transformers 5.19). | A cosine floor alone either drops gold or admits negatives. | Floor is only one of three conditions; reranker probability plus margin decide; both embedders measured in batch 1, choice is a profile value. |
| U3 | Fused scores cannot carry a threshold (N059 3.4); RRF is rank-only. | A threshold on `fusion_score` silently admits anything. | No gate on any fused score; gates use raw cosine and reranker probability only (tested property). |
| U4 | Model-free word windows have no negation sense ("không có áo dài"). | A negated concept reaches the editor (false concept used). | Windows inside a negated scope from the existing language tables (`configs/languages/keyword_gate.json`, R-255; language tables, not concept aliases) are excluded and logged; negation slice in the tune set. |
| U5 | Synthetic queries share Gemini wording with Gemini-written mock descriptions. | Recall is inflated. | Paraphrase/translation/typo slices; the script reports per-query word overlap with the gold description and flags paraphrase queries above a stated overlap. |
| U6 | Evaluation records need `ReferenceBindingCandidate` and `RightsPolicy` to enter a real snapshot. | Either a fake "approved" record (violates 267) or a parallel code path (evaluates something else). | Evaluation records carry a deny-all rights policy and `synthetic_test_data`; they are built into an evaluation-only snapshot by the production `build_retrieval_snapshot`; no store, no curator, no approval (Q2). |
| U7 | FTS5 `trigram` facts unverified at the bundled SQLite (minimum 3 characters is documented; spaces, `remove_diacritics` availability, OR-of-trigrams ranking are not). | Typo channel matches nothing or everything. | Research row R2 before batch 2; fold ourselves, index a space-free folded column; short tokens use the folded word column. |
| U8 | CPU cost: about 40 windows per prompt x about 1,300 tune prompts, plus reranking. | Evaluation runs take hours per configuration. | Vector cache keyed by score identity plus text hash; reranker only on the top-n union; GPU runs under the lease only when free. |
| U9 | Sealed set and the user's 70 prompts. | Tuning on held-out data. | The script takes a query-file path; I never open `runs/retrieval-eval/sealed/`; the 70 prompts are not used for tuning (Q5). |
| U10 | Existing source caps (`le=10_000` etc. in `HybridRetrievalSettings`) predate 315. | A reviewer flags them in my diff. | I add no caps; the existing ones stay to R3-CONFIG-EFFECT-FOLLOWUP unless the PM moves them here. |

**Fail-closed invariant (for the pre-mortem):** a concept reaches the planner or editor only if it is in the active snapshot, its best window passes the raw-cosine floor, the reranker yes-probability floor and the margin over the best competing concept for the same mention, and the existing provenance, rights and applicability gates. Any missing score, stage error, deadline, unavailable reranker, exceeded window limit or exhausted budget yields `no_concept` with a reason, never a lower-evidence fallback. Generated card text is a recall aid only; it never reaches the planner, editor or verifier as authority.

### 2. Questions (ranked; my default applies if unanswered)

1. **Card route and Haiku budget.** "Local Qwen first" means Qwen3.5-2B on this host (27B not available). Default: local cards for all ~516 concepts; Haiku escalation only for the 16 real concepts plus 24 mock concepts (8 per category, seeded stratified order) = **40 calls, one day, set counter 40/200**; the 16 real also get a local card so routes can be compared. More Haiku (for example the other 76 near-neighbours over two days, set total 116) only after the PM sees the per-route acceptance numbers.
2. **Evaluation store.** Default: the U6 design (deny-all rights, synthetic label, evaluation-only snapshot under `runs/retrieval-eval/`, real 16 read read-only from `data/requirement_experiment/database/*/infor.txt` and images through the kb-import parser). No write to `data/knowledge/`, curator or `infor.txt`.
3. **Reranker deployment.** Default: a managed on-demand reranker service (own profile, scheduler, host lease, unload on drain) exposing a vLLM-compatible rerank route (shape verified from vLLM docs, R1) so an external vLLM server can replace it on L40S/H200; the knowledge service calls it like the embedding service. Alternative (smaller): in-process in the knowledge service; conflicts with "each service its own host".
4. **Integration scope.** Default: this task delivers the pipeline, the auto-bundle request mode `query_source: prompt_concepts` beside today's `ledger_keywords`, cards, evaluation; committed production profiles keep `ledger_keywords`, R3 experiment profiles switch only after batch 4 meets or reports against the thresholds; wiring into the merged-VLM flow (358) is the next task.
5. **Held-out data and query authors.** Default: the 70 user prompts and the A0 keyword map are held out (PM runs them once with the sealed set); tune and negative queries are written by a separate Gemini job (PM via agy) from my spec file `runs/retrieval-eval/spec/tune-query-spec.md`, given descriptions only. Card models are Qwen/Claude, so the query author is another family.

### 3. Plan (batches; each reports metrics before and after; two task-file lines per step)

**Evaluation store layout (all under ignored `runs/retrieval-eval/`, containment-checked):**

| Path | Content | Writer |
|---|---|---|
| `base/<base_id>/concepts.jsonl`, `manifest.json` | mock concepts `{concept_id, keyword, language, description, category: near_neighbour/vn_cultural/generic, neighbour_of, synthetic_test_data: true, author}`; manifest: sha256, counts, author job | PM (Gemini) |
| `base/<base_id>/images/<concept_id>/`, `images.manifest.json` | one FLUX image per near-neighbour: model, revision, prompt, seed, sha256, `synthetic_test_data` | me (batch 3 GPU job) |
| `queries/<set_id>/queries.jsonl`, `manifest.json` | `{query_id, text, language, slice, gold[], optional[], forbid[], none, author}` | PM (Gemini) |
| `cards/<card_set_id>/` | cards plus manifest (route, model, revision, prompt sha, input sha per concept, acceptance log) | me |
| `index/`, `vectors/` | evaluation snapshots; vector cache keyed by score identity plus text sha256 | me |
| `reports/<run_id>/` | `report.json`, `per_query.jsonl`, profile sha, input hashes | me / PM for sealed |

Loader refuses a manifest hash mismatch, duplicate ids, unknown gold ids, gold/forbid overlap, and any path outside the root; it never lists `sealed/`.

**Tune set (proposal to the PM's Gemini job):** positives on the real 16: about 12 each (exact, no diacritics, typo/glued, two Vietnamese paraphrases, two English descriptive, one each zh/ja/ko/fr/th); mock: near-neighbour x3, cultural x2, generic x1 (about 850); multi-concept: 80 prompts with 2-3 concepts; negation: 40; negatives: 60 near-neighbour-not-in-base, 60 absent cultural, 60 generic (180 >= 59 for a 5% FAR bound, N059 4.2). Split by concept cluster 75/25 into tune-fit and tune-confirm (N059 step 4).

**Evaluation script** `scripts/retrieval_eval/evaluate_concept_retrieval.py --profile --base --cards --queries --out`: runs the production path; recall@1/3/5/10 and MRR per slice and language; abstention: false-concept-reaching-candidates and false-concept-accepted rates, `no_concept` on positives; one-sided 95% Clopper-Pearson bounds (stdlib), counted per query and per concept cluster; per-stage latency p50/p95/max; `--leak-check <file>` lets the PM assert no sealed string appears in generated card fields beyond the description.

| Batch | Work | Finish check |
|---|---|---|
| 1 | Research rows R1-R9; loader, store layout, spec file, eval script, baseline: today's `weighted_sum_v1` + `semantic_text_v3` + `exact_folded_vi_v1`, whole prompt as query, `min_dense_cosine` 0.75, both embedders | tests pass; `reports/baseline-*` for both embedders on tune-fit; numbers in task file |
| 2 | `normalize_query` (NFC + folded copy); word windows (1..N words, character windows for unspaced scripts, negated-scope exclusion); trigram lexical form `exact_folded_trigram_vi_v1` with short-token fallback; `rrf_v1` fusion; per-window best score per channel | Hypothesis properties (below); before/after report, typo/glued and multi-concept slices called out |
| 3 | Concept cards: one call per concept (names per configured language, one caption per image), computed near-neighbour list, acceptance (self-retrieval rank 1, no folded-name collision), sidecar, `semantic_text_v4`; local route then Haiku per Q1; FLUX images for near-neighbours (section 5) | acceptance rate per route and category; before/after on translation slices; Haiku ledger delta = calls made |
| 4 | Reranker client/service (Q3), abstention (cosine floor, probability floor, margin), `no_concept` with reasons, per-mention merge; thresholds fitted on tune-fit by the N059 procedure (bootstrap SD <= 0.02 or "weak separation"), checked on tune-confirm, frozen | report vs note section 5 thresholds with bounds; frozen threshold manifest; PM then runs sealed once |
| 5 | Device measurement: embedder and reranker on CPU fp32 vs GPU fp16 under the lease; load, per-prompt latency, peak RAM/VRAM, VRAM back to baseline after unload | measured table; device values chosen per profile with the evidence path |
| 6 | Image channel: **not planned**; only if after batch 4 the English-descriptive or paraphrase slices miss recall@5 by >= 10 points and captions did not close the gap; then a new Step 0 with a download request | `not_run` with that reason, or the new Step 0 |

**Attempt-1 tests (besides the pre-mortem catalogue):** Hypothesis: RRF is invariant to channel input order, deterministic on ties (record id), monotone (a better rank in one channel never lowers the fused rank), ignores records absent from all channels; normalisation is idempotent and the folded copy never changes the original; windows cover every token, respect max words, never cross a negated scope; abstention never accepts when any required score is missing or any floor fails, whatever the fused score. Refusal tests for every key in section 3a; override tests with non-default values.

### 3a. Configuration impact (new or changed keys; committed in `dev.yaml`, `linux-h200.yaml`, examples; missing refused, invalid refused, non-default override tested; no source clamps)

| Key (under `knowledge.`) | Committed value (proposal) | Class |
|---|---|---|
| `index.text_projection` adds `semantic_text_v4` | dev keeps current; R3 experiment profiles `semantic_text_v4` after batch 3 | configurable (ids protocol-bound) |
| `index.lexical_form` adds `exact_folded_trigram_vi_v1`; `lexical_column_weights` gains `trigram` | experiment: trigram form, weights from batch 2 | configurable; 3-character trigram minimum protocol-bound (FTS5) |
| `index.fusion_algorithm`: `weighted_sum_v1` or `rrf_v1`; `rrf_k`; `channel_weights` | dev `weighted_sum_v1`; experiment `rrf_v1`, k 60 (Cormack et al. 2009, R3) | configurable |
| `concept_retrieval.query_source`: `ledger_keywords` / `prompt_concepts` | production `ledger_keywords`; experiment `prompt_concepts` (Q4) | configurable |
| `concept_retrieval.mention_route`: `word_windows_v1` / `vlm_mentions_v1`; `window_max_words`, `unspaced_window_max_chars`, `max_windows_per_prompt`, `include_whole_prompt` | 8 GB `word_windows_v1`, 4, 6, 64, true (tuned in batch 2); L40S/H200 `vlm_mentions_v1` (`not_run`) | configurable; exceeding the window limit = `no_concept` reason, not truncation |
| `concept_retrieval.vlm_mentions`: endpoint reference, deadline, max mentions | L40S/H200 profile only | configurable |
| `concept_retrieval.channels`, `per_channel_limit`, `candidates_per_mention` | dense, lexical, trigram; 20; 10 | configurable |
| `embedding.concept_query_instruction` (new query input kind `concept-query-v1`) | one English sentence, e.g. "Given an image prompt, retrieve the knowledge concept it names." (R4) | configurable; part of the score identity |
| `concept_retrieval.abstention`: `min_dense_cosine`, `min_rerank_probability`, `min_rerank_margin`, `max_concepts_per_prompt`, threshold-set id bound to embedder, reranker, instruction, projection | fitted in batch 4; provisional values labelled provisional | configurable |
| `reranker.*`: provider (`managed_local`/`external`), family `qwen3_reranker`, model, revision, snapshot path, `allow_download`, instruction, device_ids, dtype, `max_length_tokens`, `max_batch_pairs`, `max_concurrent_requests`, `max_queue_requests`, timeouts, `unload_when_idle`, `max_ram_bytes`, `max_vram_bytes_per_worker`, `gpu_sharing`, service bind/port/key/TLS | `Qwen/Qwen3-Reranker-0.6B` pinned revision (R1), 8 GB device from batch 5; 4B on L40S/H200 (`not_run`) | configurable; model files artifact-bound |
| `concept_cards.*`: `language_list`, `max_names_per_language`, `max_captions_per_concept`, `neighbour_count`, `acceptance_rules`, `prompt_revision`, `local_attempts`, `cloud_route` (`haiku_escalation`/`none`), `max_cloud_calls_per_run`, `deadline_seconds`, `card_store_path`, rights use per class | vi, vi-folded, en, zh, ja, ko, fr, th; 3; 4; 5; self-retrieval-rank-1 + no-collision; 1 local attempt; Haiku within 351 counters; 40 | configurable |
| `concept_retrieval.device_policy`: `fixed` / `gpu_if_lease_free_else_cpu`, `lease_wait_seconds` | from batch 5 | configurable |
| deadlines: `mention_deadline_seconds`, `retrieval_deadline_seconds`, `rerank_deadline_seconds` | from batch 5 measurements | configurable |
| evaluation script paths, seeds, overlap flag level | CLI arguments, containment-checked; no defaults that hide a path | configurable (test-only script) |

### 4. Paid-call budget (no Haiku call before PM approval)

- One Haiku call per escalated concept (names plus captions in one JSON answer; acceptance is model-free). Default plan (Q1): 16 real + 24 mock = **40 calls, day 1; set counter 40 of 200**; `max_cloud_calls_per_run: 40` stops further escalation with reason `cloud_budget_exhausted` (the concept stays retrievable by its description).
- Comparability: same prompt revision, language list and acceptance rules for mock and real; the escalation order is fixed and seeded (real first, then 8 per mock category); only near-neighbours and real concepts have images, so real concepts are also scored with a text-only card variant; the report slices by card route and by image presence.
- Gemini jobs (mock base, tune queries, sealed queries) are PM-run and not counted against the Haiku budget.

### 5. GPU plan

- One heavy model at a time; every GPU stage takes the host lease (`gpu_lease.py`) and runs only when no other job (Phase A0 included) holds it; never preempt. Follow the `gpu-live-run` skill: preflight, recorded PIDs, `nvidia-smi` before and after, VRAM back to baseline.
- **FLUX images (batch 3):** FLUX.2 Klein 4B through the merged generation route and its 8 GB profile, one image per near-neighbour (<= 100), chunks of 10 per process (load, 10 images, unload), cool-down until <= 65 C or 10 min between chunks, abort a chunk at a 83 C peak; prompt from a stored template over the description, fixed seed per concept; manifest per image. Time per image is unknown (assumption): measured on chunk 1; stop and report if the projected total exceeds 2 GPU-hours.
- **Card building:** Qwen3.5-2B llama-server loaded once per run, unloaded at the end (A0: about 2.5 GB, server ready about 2 s); WebP inputs sent as lossless PNG (A0 finding).
- **Embedding and reranker:** CPU by default; GPU runs (batch 5 and large evaluation runs) under the lease, never while FLUX or the VLM is loaded.

### 6. Research required before code

| # | Question | Primary source |
|---|---|---|
| R1 | Qwen3-Reranker-0.6B/4B: prompt template, yes/no token ids, score formula, max length, revision, files and hashes; transformers 5.17 compatibility; vLLM rerank/score request and response shape | model cards (raw), installed transformers source, vLLM docs |
| R2 | FTS5 `trigram` at the bundled SQLite version: spaces, case, diacritics option, short queries, OR-of-trigram MATCH, bm25 | sqlite.org/fts5, `sqlite3.sqlite_version`, CPU probe |
| R3 | RRF formula and k | Cormack, Clarke, Buettcher, SIGIR 2009 |
| R4 | Query/document prompt conventions for Qwen3-Embedding and EmbeddingGemma 2 | N059 3.1, N060, model cards |
| R5 | Doc2Query-- filtering rule | arXiv 2301.03266 (raw) |
| R6 | Exact Clopper-Pearson computation with the standard library | N059 4.2 (computed), textbook formula |
| R7 | Qwen3.5-2B JSON-schema and multi-image use through the existing client | `qwen_client.py`, N029, A0 notes |
| R8 | Haiku escalation route and decision-351 counters | `claude_settings.py`, `claude_call_ledger.py` |
| R9 | Unspaced-script detection with `unicodedata` only | Python 3.12 docs, Unicode data |

## Steps

(empty until approval)
