# R3-CONCEPT-RETRIEVAL (decisions 359-362; R-258, R-261), high-risk

- **Role:** implementer, Claude Opus 5.5 (`claude-opus-5-5`, Claude Code). Effort: not stated by the brief.
- **Current status:** the PM's step-15 request is done (import, embed, split, whole-prompt and window baselines for both embedders, `uncovered_script` apart, Haiku run 7 calls). The changes since `3975493e` are uncommitted, with no git writes. Thresholds are not met; see step 19's verdict and the handoff at the end.
- **Sources read:** `docs/note/R3-automatic-concept-retrieval.md` (all), N059 (all), `docs/retrieval.md`, `tasks/EDITOR_VLM_RULES.md`, LESSONS digest, decisions 340-362, on branch `r3-kb-import-20261015` (`aba8074b`): `reference_retrieval.py` 60-780, `knowledge_text_projection.py` (all), `knowledge_auto_bundles.py` 639-748, `knowledge_production.py` 1490-1587, `configs/dev.yaml` 1535-1723, `gpu_lease.py` symbols; Phase A0 task file steps 12-25 (`.tmp/worktrees/r3-phase-a0`, item e done, its script `scripts/r3_a0/kb_embedding_compare.py` not yet merged). Not read: `docs/knowledge-platform.md` beyond its size, N060 and N029 beyond what note R3 cites (read in batch 1 before code).

## Step 0

### 1. Unknowns and failure modes

| # | Risk | How it fails | Mitigation in the plan |
|---|---|---|---|
| U1 | The only local Qwen on this host is Qwen3.5-2B (N029: cannot split or translate multilingual text; A0 item c: 3/67 trusted plans). | Local cards for most concepts are empty or wrong; escalation to Haiku would need about 500 calls (40/day). | Acceptance filter drops bad names; Haiku only for a fixed, stratified subset (section 4); report per card route. |
| U2 | A0 item e: neither embedder separates "no match" by cosine (Gemma none-max 0.726 vs gold top-1 mean 0.738); Gemma ranks better (R@1 0.762 vs 0.650) but needs `.venv-embedding-gemma2` (transformers 5.19). | A cosine floor alone either drops gold or admits negatives. | Floor is only one of three conditions; reranker probability plus margin decide; both embedders measured in batch 1, choice is a profile value. |
| U3 | Fused scores cannot carry a threshold (N059 3.4); RRF is rank-only. | A threshold on `fusion_score` silently admits anything. | No gate on any fused score; gates use raw cosine and reranker probability only (tested property). |
| U4 | Model-free word windows have no negation sense ("không có áo dài"). | A negated concept reaches the editor (false concept used). | Windows inside a negated scope found by the existing cue tables (`generation_keyword_gate.denial_cue_spans`: en, vi, zh and de/es/fr/id/it/nl/pt cues plus zero quantities; `keyword_gate.json` holds no cues, pre-mortem gap 1; language tables, not concept aliases) are excluded and logged; negation slice in the tune set. |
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

**Tune set (proposal to the PM's Gemini job):** positives on the real 16: about 12 each (exact, no diacritics, typo/glued, two Vietnamese paraphrases, two English descriptive, one each zh/ja/ko/fr/th); mock: near-neighbour x3, cultural x2, generic x1 (about 850); multi-concept: 80 prompts with 2-3 concepts; negation: 40; negatives: 128 near-neighbour-not-in-base, 128 absent cultural, 128 generic (384; per-slice sizing in 6b case 6.4). Split by concept cluster 75/25 into tune-fit and tune-confirm (N059 step 4).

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
| `concept_cards.*`: `language_list`, `max_names_per_language`, `max_captions_per_concept`, `neighbour_count`, `acceptance_rules`, `prompt_revision`, `local_attempts`, `cloud_route` (`haiku_escalation`/`none`), `max_cloud_calls_per_run`, `max_cloud_calls_per_calendar_day`, `deadline_seconds`, `card_store_path`, rights use per class; VLM stage role `concept_cards` and Claude call role `concept_card` (F2, F3) | vi, vi-folded, en, zh, ja, ko, fr, th; 3; 4; 5; self-retrieval-rank-1 + no-collision; 1 local attempt; Haiku within 351 counters; 25; 40 | configurable; role ids protocol-bound |
| `concept_retrieval.device_policy`: `fixed` / `gpu_if_lease_free_else_cpu`, `lease_wait_seconds` | from batch 5 | configurable |
| deadlines: `mention_deadline_seconds`, `retrieval_deadline_seconds`, `rerank_deadline_seconds` | from batch 5 measurements | configurable |
| evaluation script paths, seeds, overlap flag level | CLI arguments, containment-checked; no defaults that hide a path | configurable (test-only script) |

### 4. Paid-call budget (no Haiku call before PM approval)

- One Haiku call per escalated concept (names plus captions in one JSON answer; acceptance is model-free). Approved (PM, Q1): Haiku only after a failed local card, **at most 25 calls for this task**, never above 40 per calendar day across tasks; `max_cloud_calls_per_run: 25` stops further escalation with reason `cloud_budget_exhausted` (the concept stays retrievable by its description).
- Comparability: same prompt revision, language list and acceptance rules for mock and real; the escalation order is fixed and seeded (real first, then 8 per mock category); only near-neighbours and real concepts have images, so real concepts are also scored with a text-only card variant; the report slices by card route and by image presence.
- Gemini jobs (mock base, tune queries, sealed queries) are PM-run and not counted against the Haiku budget.
- User decision 365 (via PM): no paid call of any kind runs until the user explicitly allows that run; 25 is a ceiling only. At the escalation step, prepare the concept list, call count and purpose, then STOP and report to the PM.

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

### 6a. Research evidence (2026-10-15; scratch copies under `.tmp/r3-concept-retrieval/research/`, deleted at handoff)

| # | Source | Read | Finding | Class |
|---|---|---|---|---|
| R1a | HF `Qwen/Qwen3-Reranker-0.6B` @`e61197ed45024b0ed8a2d74b80b4d909f1255473`, 4B @`22e683669bc0f0bd69640a1354a6d0aebcfeede5` (API metadata, README, `chat_template.jinja`, `1_LogitScore/config.json`, `config.json`) | raw | apache-2.0, `Qwen3ForCausalLM`. 0.6B `model.safetensors` 1,191,588,280 B sha256 `27cd75a4…e65b`; `tokenizer.json` 11,422,654 B `aeb13307…dae4`; 4B shards 4,058,781,760 B `cf2e87cb…d488`, 3,984,833,200 B `78946d22…048a`. Score = softmax over the last-token logits [no=2152, yes=9693] = sigmoid(l_yes − l_no). Template: system "Judge whether the Document meets the requirements…", user `<Instruct>: …\n<Query>: …\n<Document>: …`, assistant `<think>\n\n</think>\n\n`; default instruction "Given a web search query, retrieve relevant passages that answer the query"; Transformers example: left padding, `max_length` 8192; needs transformers >= 4.51 (installed 5.17.0). The card's vLLM snippet joins fields with "\n\n" while the template and Transformers example use "\n": we pin the template from the revision and test the rendered bytes | documented |
| R1b | vLLM @`ff5a91a4565dda904d0633698925e0d7de1da136`: `docs/models/pooling_models/scoring.md`, `vllm/entrypoints/pooling/scoring/protocol.py`, `.../base/protocol.py`, `examples/pooling/score/qwen3_reranker_online.py`, `template/qwen3_reranker.jinja` | raw | The original checkpoint needs `--runner pooling --hf_overrides '{"architectures":["Qwen3ForSequenceClassification"],"classifier_from_token":["no","yes"],"is_original_qwen3_reranker":true}' --chat-template qwen3_reranker.jinja`. `POST /rerank` (`/v1`, `/v2`): `{model, query, documents, top_n>=0 (0=all), instruction?, chat_template_kwargs?, max_tokens_per_query, max_tokens_per_doc, truncate_prompt_tokens, use_activation?}` -> `{id, model, usage{prompt_tokens,total_tokens}, results[{index, document{text}, relevance_score}]}` sorted by score. `POST /score`: `{model, queries, documents}` (1:1, 1:N, N:N zip) -> `{data[{index, object:"score", score}]}`. `instruction` is merged into `chat_template_kwargs` | documented |
| R2 | sqlite.org/fts5 section 4.3.4; probe `probes/fts5_trigram_probe.py` | raw + experiment | Bundled SQLite 3.49.1, FTS5 on. `trigram` options `case_sensitive` (default 0), `remove_diacritics` (needs case_sensitive 0; **disables indexed LIKE/GLOB**). Substrings < 3 characters match nothing (probe: `"bo"` -> []) and are not an error; LIKE with < 3 literal characters is a linear scan. Trigrams span spaces, so glued `phobo` does not match `pho bo` as a phrase; an OR of quoted trigrams gives graded bm25 (probe: `cau_vang` -5.03; common trigrams score ~0 on a small corpus). `remove_diacritics` does not fold `đ`. Decision: index the Python-folded copy with plain `trigram`; short tokens fall back to the exact-folded channel | documented + experiment |
| R3 | Cormack, Clarke, Büttcher, SIGIR 2009 (plg.uwaterloo.ca PDF, text extracted) | raw | `RRFscore(d) = Σ_r 1/(k + r(d))`, k = 60 "fixed during a pilot investigation", "near-optimal, but the choice was not critical" | documented |
| R4 | N059 3.1, N060 rows 6 and 190-195 | summary (notes source-verified) | Qwen3-Embedding: query `Instruct: {task}\nQuery:{query}`, documents bare. EmbeddingGemma 2: query `task: search result \| query: `, documents `title: none \| text: `. The new `concept-query-v1` input kind renders the instruction per family | documented |
| R5 | arXiv 2301.03266 abstract; `terrierteam/pyterrier_doc2query` README | raw (abstract, README; PDF text not extractable here) | Score each generated expansion against its source document with a relevance model and drop those below a corpus-percentile threshold (README: `QueryFilter(t=3.21484375)`, "the 70th percentile for generated queries on MS MARCO"); the paper reports up to +16% effectiveness and -33% index size. Card fields are filtered the same way: reranker score of field vs description, percentile from a profile value | documented |
| R6 | Binomial tail definition; probe `probes/clopper_pearson_probe.py` | experiment | Bisection on the exact tail with `math.comb` matches the closed forms (n=59, k=0: upper 0.0495076; k=n: lower 0.9504924) and the n=10, k=3 two-sided interval 0.06674-0.65245; tail at the bound = 0.05. No scipy needed | experiment |
| R7 | `qwen_client.py:327-343, 632-741, 744-767`; `vlm_runtime.py:20-32` | code inspection | `QwenClient.request_validated(prompt, images=(), owner_run_id, validator, expected_schema, extra_call_budget)` sends `response_format {type: json_schema, strict: true}` when `structured_output: json_schema`; text-only calls are allowed (card building and mentions need no image). Stage roles are a source Literal (`base, planner, audit, verification, prompt_enhancer`): cards and mentions need a new role or a reused one (see finding F2) | code inspection |
| R8 | `claude_settings.py:28-66`, `claude_call_ledger.py:343-509` | code inspection | Escalation call roles are a source Literal (`planner, prompt_enhancement, verification, count`); none fits concept cards. `reserve_escalation` enforces `max_calls_per_job`, `max_calls_per_day`, `max_api_errors`, optional `role_cap` and USD, in one `BEGIN IMMEDIATE` transaction; the "day" is a **rolling window** (`escalation_window_seconds`) over all escalation roles, not a calendar day (finding F3) | code inspection |
| R9 | Python `unicodedata` (UCD 15.0.0); probe `probes/script_probe.py` | experiment | No Script property; character names are stable (Unicode name stability policy), so detection uses name prefixes `CJK UNIFIED IDEOGRAPH`, `HIRAGANA`, `KATAKANA`, `HALFWIDTH KATAKANA`, `BOPOMOFO`, `THAI`, `LAO`, `KHMER`, `MYANMAR`; Hangul is spaced. Thai, Lao, Khmer and Myanmar vowel and tone signs are `Mn`, so the current fold (drop every `Mn`) corrupts them (finding F1). Full-width Latin (`Ａ`) is not folded by casefold | experiment |

**Plan-changing findings:**

- **F1:** the trigram folded copy drops combining marks only after a Latin base letter (plus `đ`→`d` and casefold). Thai, Lao, Khmer and Myanmar keep their marks. The existing `exact_folded_vi_v1` keeps its behaviour, since it is Vietnamese-scoped and owned by kb-import; the damage is recorded for the PM. Width folding (NFKC on the folded copy only) is a proposal measured in batch 2.
- **F2:** add the VLM stage role `concept_cards`, and on L40S/H200 `concept_mentions`, to `VlmStageRole`. These are protocol ids. Each needs its own profile connection block, and a missing block is refused.
- **F3:** add the Claude escalation call role `concept_card` (ledger, settings and profile caps: `max_calls_per_job` = 25 per card run, so job id = card run id). The ledger day is a rolling window. To enforce the PM's 40-per-calendar-day limit, the card runner also reads the ledger (read-only) for today's calendar-day escalation count in the profile's zone, refuses when count + planned > the profile value `concept_cards.max_cloud_calls_per_calendar_day` (40), and reports the count.
- **F4:** the reranker serves both runtimes with one wire shape. The managed local service implements vLLM's `/v1/rerank` request and response subset (`query`, `documents`, `instruction`, `top_n`; `results[index, relevance_score]`) over a Transformers backend that uses the pinned template. External L40S/H200 vLLM uses the same client. The local service returns the sigmoid probability. That vLLM's default activation for the converted head gives the same value is an assumption, `not_run` until the external smoke compares both on fixed pairs.

### 6b. Pre-mortem decisions ([catalogue](R3_CONCEPT_RETRIEVAL_PREMORTEM.md), Gemini, decision 130)

**Fail-closed allowlist invariant:** a concept reaches the output only when all of these hold: (1) a non-negated window from an allowed mention route names it; (2) its raw dense cosine is at or above `min_dense_cosine`; (3) the reranker scored it at or above `min_rerank_probability`; (4) its margin over the runner-up for the same window is at or above `min_rerank_margin`; (5) no longer window that contains it prefers another concept or is ambiguous (the containing-window veto); (6) the threshold manifest matches the active score identity. Anything else, including a missing score, a failed stage or an exceeded limit, gives `no_concept` with a reason. A fused score only ranks; it never admits.

| Case | Decision | Test row (attempt 1 unless a batch is named) / plan change |
|---|---|---|
| 1.1 NFD | test | Hypothesis: `normalize_query(nfd(x)) == normalize_query(nfc(x))`, and every window and fused rank is equal |
| 1.2 Cf/Cc | test + plan (gap 5) | Strip `Cf`/`Cc` in `normalize_query` (keeping `\t\n\r` as separators); the stripped count goes in the trace. Hypothesis: inserting format characters never changes the windows. `fold_lexical_text` (kb-import owned) is unchanged |
| 1.3 tone placement, `lọt` | test | Unit: the folded forms of `hoà`/`hòa` and `thuỷ`/`thủy` are equal. Abstention unit (labelled double): a low reranker probability for `bánh bột lọt` gives `no_concept`. Batch 2 measures the `typo_glued` slice |
| 1.4 mixed scripts | test + plan (gap 3 accepted) | Segment into script runs: spaced runs get word windows, unspaced runs (Han, kana, Thai, Lao, Khmer, Myanmar per R9) get character windows, and no window crosses a run boundary. Hypothesis: every window lies inside one run |
| 1.5 long prompt | test + plan (gap 2, part) | Committed `max_windows_per_prompt` 256 (profile value, no source clamp). Identical folded windows are embedded once. Over the limit, the reason is `window_limit_exceeded`, not truncation (truncation would silently drop late mentions). Unit: the 32-word prompt (122 windows) is in budget. Rejected: content-word anchoring, because it needs new per-language stopword tables (decision 340 spirit; measure first). Rejected: ranking or sliding beyond the cap, because it silently drops windows. Batch 2 reports the window-count distribution and latency |
| 2.1 vi negation | test | Unit: neither `ao_dai` nor `non_la` is a candidate; trace `negated_scope_excluded` |
| 2.2 contrastive | test | Unit: the comma clause `không phải áo dài` is excluded, `áo tứ thân` stays |
| 2.3 en `without` | test | Unit (English cue list) |
| 2.4 `không thể thiếu` | rejected (expected outcome) | The cue tables cannot see double negation, and a new idiom table is out of scope (PM: existing tables only). The clause is excluded: no reference is delivered (recall loss, never a wrong reference). A unit pins this and the negation slice reports it as over-exclusion |
| 2.5 `0 bát` | test | The zero numeral is a cue (`_zero_numerals`). Unit: `pho_bo` is excluded. Clause scope also excludes `bánh cuốn` in the same clause, a documented over-exclusion pinned by the unit |
| 3.1 near neighbour | test | Abstention unit (doubles): margin below the floor gives `no_concept(competing_concept_margin_too_low)`. Batch 4 measures `neg_near` and `ao_ngu_than` |
| 3.2 repeated mention | test | Unit: one result per `concept_id`, keeping the best evidence; Hypothesis: merge is idempotent and independent of order |
| 3.3 compound span | test + plan | Containing-window veto (invariant item 5): `áo dài tứ thân` never yields `ao_dai`. The overlap rule is deterministic (longer span, then probability, then id). Batch 4 measures its cost on `multi_concept` |
| 3.4 card alias collision | test (batch 3) | A card name whose folded form equals another concept's keyword or accepted name, or that fails self-retrieval rank 1, is rejected and logged, never written |
| 3.5 cache identity | test + plan (gap 7 accepted) | `score_identity_digest` = sha256 of canonical JSON (family, model, revision, dimensions, input kind, instruction sha256, projection or lexical form id); path `vectors/<digest>/<text_sha256>.bin`. Hypothesis: changing any field changes the digest. Rights uses are left out (query vectors do not depend on them; record vectors are bound by the snapshot id) |
| 4.1 fused score as gate | test | Hypothesis: whatever the fused score, a cosine below the floor is never accepted |
| 4.2 empty channel, reranker down | test | Unit: an empty lexical channel still accepts by dense + reranker; a reranker error or timeout gives `no_concept(reranker_unavailable)` with no dense or fused fallback |
| 4.3 margin tie | test | Hypothesis: \|p1 − p2\| < margin never accepts |
| 4.4 single candidate | test + plan (gap 6 accepted, refined) | The runner-up is the second-best reranked candidate of that window, including candidates below the cosine floor; 0.0 only when the reranker scored a single candidate |
| 5.1 lease conflict | test (batch 5) | `gpu_if_lease_free_else_cpu` calls `GpuLeaseManager.acquire(ids, deadline=now + lease_wait_seconds)` and falls back to CPU on `GpuLeaseTimeoutError`. Unit with a real lease directory under `.tmp`: no `.want` marker remains |
| 5.2 VRAM baseline | test + live (batch 5) | CPU unit: unload on drain (doubles). Live `nvidia-smi` baseline check is `not_run` until batch 5 |
| 5.3 deadline, cancel | test (batch 4) | Reranker client deadline: connection closed, `no_concept(reranker_unavailable)`; the retrieval stage keeps the existing timeout path. Unit: no live worker threads after cancel |
| 6.1 leak check | test (batch 1) | `--leak-check <file> --leak-ngram-words <n>` (explicit, no default) lists every word n-gram of the file found in generated card fields (descriptions are left out); any match fails. Unit on fixtures |
| 6.2 overlap | test (batch 1) | `--overlap-jaccard <t>` (PM proposal 0.40) moves queries to `high_overlap_synthetic`; unit on fixtures |
| 6.3 cluster split | test (batch 1) | Union-find over `neighbour_of` and every concept named by one query (gold, optional, forbid, about), seeded 75/25. Hypothesis: no concept and no cluster on both sides |
| 6.4 under-powered | test (batch 1) + spec change (gap 8 accepted) | The report flags any slice whose observed upper bound is above the target. Spec negatives are now 128 per slice (384 total): after the 75/25 split, at least 93 per slice are in tune-fit, and 93 is the smallest n with a one-sided 95% Clopper-Pearson bound ≤ 5% at one false accept (probe: n=60 gives 7.66%, n=100 gives 4.66%, k=2 needs 124). Each negative names a different absent item |
| 7.1 missing keys | test | Refusal test for each new key |
| 7.2 Literal/clamp | test | Source scan test on the new settings models: no single-value `Literal`, no `le=` on user values |
| 7.3 threshold manifest | test (batch 4) | Refused at load when the manifest identity differs from the active score identity |
| 8.1 synthetic quarantine | test (batch 1) | Store paths must resolve inside `runs/retrieval-eval/`. `data/knowledge/`, `data/requirement_experiment/` and the curator are refused; records keep deny-all rights and `synthetic_test_data`. Rejected here: a production-loader flag check, because that surface is kb-import's (PM hold) |
| 8.2 spend ceiling | test (batch 3) | Temp ledger: the 26th reservation of a run is refused (`max_calls_per_job` 25), and the calendar-day count + planned > 40 is refused before any call. The remaining concepts keep description-only cards. No crash |
| Gap 1 negation tables | accepted in part | No new file. The existing cue lists are `generation_keyword_gate.denial_cue_spans` (en, vi, zh, de/es/fr/id/it/nl/pt, zero quantity); U4 corrected. Scope = the clause that holds a cue (delimiters `, ; . ! ? :`, newline and CJK punctuation). Kana, Hangul and Thai have no cue list: those clauses are excluded under the committed fail-closed policy, so `xling_ja/ko/th` recall is reported both with and without exclusion (profile value `uncovered_script_negation`: `exclude`/`keep_flagged`, user-approved (decision 370)) |
| Gap 4 reranker placement | accepted in part | A local Transformers backend is used on the 8 GB profile: the same backend inside a managed on-demand service process (Q3, own profile, lease, unload on drain), not inside the knowledge service. The vLLM `/v1/rerank` client serves L40S/H200. vLLM on Windows is not required |

## PM approval (2026-10-15)

- Approved with conditions: Q1 local card first for every concept; Haiku only for concepts whose local card fails acceptance, seeded stratified order (real, then 8 per mock category), **at most 25 Haiku calls for this task** until user review; never exceed 40/calendar day across all tasks (A0 used 15 today: read the ledger before each run); `max_cloud_calls_per_run: 25` (PM decision pending user review). Q2-Q5 defaults approved; reranker = managed on-demand service, wire shape only from verified sources.
- Worktree `.tmp/worktrees/r3-concept-retrieval`, branch `r3-concept-retrieval-20261015`, base `0ecdac8b`. Do not edit `src/` evidence scope lists or kb-import-owned sections of `docs/knowledge-platform.md`/`docs/retrieval.md` until the PM merges kb-import's final commit. U10 caps stay with R3-CONFIG-EFFECT-FOLLOWUP. Negated-scope exclusion: existing language tables only (340), own negation slice.
- Mock base from Gemini: `out/near.jsonl`, `out/cultural.jsonl`, `out/generic.jsonl`, fields `slug, keyword, description, group (near_neighbour|cultural|generic), near_of, why_distinct`; converter maps to `concepts.jsonl` (`cultural` -> `vn_cultural`).
- Order: research R1-R9 (no code) + spec `runs/retrieval-eval/spec/tune-query-spec.md` -> report to PM -> Gemini pre-mortem arrives -> catalogue into attempt-1 tests -> batch 1. No git writes.

## Steps

1. Approval recorded (above). Next: R1-R9 research, then the spec file.
2. R1-R9 done (section 6a, findings F1-F4). Wrote the spec `runs/retrieval-eval/spec/tune-query-spec.md` (Gemini `in/` and `out/` paths, slices and counts, label rules, line schema). The negation slice includes 8 zh/ja/ko/th prompts, which the existing language tables do not cover, reported as their own sub-slice. Next: wait for the pre-mortem, turn its catalogue into attempt-1 tests, then batch 1.
3. The PM accepted F1-F4 (F1 is a kb-import residual; the 40-per-day limit is a profile value). The pre-mortem is saved verbatim (`cmp` identical) and decided in 6b. Spec negatives raised to 128 per slice (384). Budget rows corrected to 25/40. A0 caveat for the report: A0 item e compared the embedders on the 70 prompts, so the embedder choice is not blind to them; the sealed set is. Next: attempt-1 tests (normalisation, windows, scope, RRF, abstention, digest, split, bounds), then batch 1 (loader, converter, eval script, baseline once the PM gives the base id).
4. The PM merged kb-import (`4cc5b1c9`): the knowledge docs are mine to update at acceptance, and a module added to an evidence import closure means updating the hashed lists (`test_evidence_hash_scopes.py`). Wrote `src/image_correction/concept_mentions.py` (normalize, trigram fold, clause scope through `denial_cue_spans`, script runs, windows, limit refusal; the gate is not edited because it is in 4 evidence lists, so its ranges are mirrored and a parity test pins them). Design choices: invisible characters are removed rather than turned into spaces (`kh<ZWSP>ông` stays a cue); the whole-prompt window is added only when no clause is excluded, and in the decision module it is a fallback used only when no word window is accepted or ambiguous. Next: `concept_decision.py` (RRF, window status, containing-window veto, merge, score-identity digest), then the tests and a test_slot run.
5. Wrote `src/image_correction/concept_decision.py` and the attempt-1 tests `tests/unit/test_concept_mentions.py` and `tests/unit/test_concept_decision.py` (Hypothesis: normalisation idempotence, NFD/NFC and invisible-character invariance, fold idempotence, window span/clause/run/limit invariants, RRF formula oracle, mapping-order and promotion properties, abstention invariant against an independent oracle, window-order independence, merge under duplication, margin and cosine gates, digest sensitivity; units for pre-mortem cases 1.2-1.5, 2.1-2.5, 3.1-3.3, 3.5, 4.1-4.4 and refusals). Design change found while writing the oracle: the containing-window veto and the whole-prompt fallback now use the reranker *claim* (top at or above the probability floor plus every candidate within the margin), not acceptance, so a longer span the reranker reads as another concept vetoes the sub-window even when its own cosine fails (`áo dài tứ thân` with `ao_tu_than` p 0.9, cosine 0.70 no longer yields `ao_dai`). Merge ties are total (probability, cosine, margin, span) and vetoes are sorted, so the decision is independent of window order. Checks (once, final bytes): `ruff format --check` "4 files already formatted"; `ruff check` "All checks passed!"; mypy "Success: no issues found in 2 source files"; pytest via test_slot, `ci` profile 91 passed; `explore` profile 91 passed (before the last lint-only edits). Settings models and the 7.1/7.2 refusal tests come with the batch 2 wiring; the pure functions take keyword-only arguments without defaults. PM note (decision 365) recorded in section 4. Next: batch 1.
6. Batch 1 design (code inspection; no base data yet: `runs/retrieval-eval/` holds only `spec/`, so the baseline waits for the PM's base id). Baseline = today's keyword path with the whole prompt as the keyword: records projected by the production `knowledge_text_projection.semantic_text_v3` from one fact `AssertionTextFacts(preferred_label=keyword, label_values=(), predicate="depicts", object_or_value=keyword, description=description)` and no known facets (kb-import `knowledge_infor_import._build_records` + `knowledge_curator_import.linked_asset_payloads`: depicts value = keyword, facet UNKNOWN) → text `keyword\nDescription: description`; one record per concept (kb-import makes one per image with identical text; collapsing changes only bm25 document counts, noted as a deviation); snapshot by `reference_retrieval.build_retrieval_snapshot` (lexical `exact_folded_vi_v1`, `weighted_sum_v1`) under `runs/retrieval-eval/index/`; scoring by `HybridReferenceRetriever.score_records_async`; acceptance as `knowledge_auto_bundles.resolve_keyword`: pool = raw cosine >= `min_dense_cosine` (0.75) in (fusion, cosine, id) order, top-1 accepted (rights gates are out of scope for the evaluation store, deny-all). Embeddings in-process through `managed_embeddings.ManagedEmbeddingService` (`embed(texts, input_kind="query"|"document")`) with the existing family backends (`qwen_embedding_backend`, `embedding_gemma2_backend`); local artifacts `models/embeddings/qwen3-embedding-0.6b-97b0c614…`, `models/embeddings/embeddinggemma-2-914f7f89…`; vectors cached by `vector_cache_path`. Correction after reading the factories: `knowledge_runtime.compose_production_embedding_runtime` runs Qwen in-process, but EmbeddingGemma 2 only as `embed-serve` from `.venv-embedding-gemma2` (transformers 5.19) behind the `openai_embeddings` provider (decision 160a), so the Gemma baseline starts that server (recorded PID) and stops it after the run. Next: read the backend factories,
7. Batch 1 design, final (code inspection). (a) Two phases, precedent A0 item e: `embed` runs under the family's own interpreter (`.venv` Qwen, `.venv-embedding-gemma2` Gemma) through the family backend factory the embedding service wraps (`TransformersQwenEmbeddingBackendFactory`, `TransformersEmbeddingGemma2BackendFactory`; `encode(instruction=)` / `encode_role(role=)`), in chunks of `max_batch_inputs`, and writes the vector cache; `evaluate` runs in `.venv`, reads vectors only from the cache (a missing vector refuses) and uses the production snapshot and scorer. This replaces the `embed-serve` plan: there is no HTTP hop, so no service key or `.secrets/` is needed; the vectors come from the same backend code (deviation recorded). (b) `ScoreIdentity` gains `dtype`, `allow_tf32`, `max_length_tokens`, `device_kind` (cpu/cuda). Without them, fp32 CPU and fp16 GPU vectors would share cache entries (self-found gap in pre-mortem case 3.5); the tests are updated. Prompt hashes come from `qwen3_prompt_identity` / `embeddinggemma2_prompt_identity` (Gemma prompts via `load_embeddinggemma2_prompts(settings)`). (c) Profiles: `configs/evaluation/r3-gen-8gb.example.yaml` is the only committed profile with `semantic_text_v3` + `exact_folded_vi_v1` (dev.yaml keeps `canonical_json_v1` + `unicode61_v1`; min_dense_cosine 0.75 in `knowledge.auto_bundle`). The runs use ignored `configs/evaluation/r3-concept-eval-{qwen3,gemma2}-cpu.local.yaml` copies with CPU, fp32, `gpu_sharing: null`, and for Gemma the `embedding-gemma2.example.yaml` embedding block. (d) The store lives in the canonical root `runs/retrieval-eval/` (the worktree has no `runs/` or `models/`), so `--project-root` is the canonical root. Real ids are the 16 ASCII folder names; texts come via `knowledge_infor_import.parse_infor`. (e) Baseline acceptance = `resolve_keyword` minus the rights gates: `rank_scored_records` order, pool raw cosine >= `auto_bundle.min_dense_cosine`, window `retrieval.candidate_limit`, top-1. (f) Layout: `scripts/retrieval_eval/{__init__,store,metrics,evaluate_concept_retrieval}.py`; subcommands `import-base`, `import-queries`, `split`, `embed`, `evaluate`, `leak-check`; Clopper-Pearson in log space (`math.lgamma`, because `math.comb` overflows a float for n ~ 1300). Next: write these modules and tests, then run them through test_slot.
8. Batch 1 code written (not yet tested): `scripts/retrieval_eval/{__init__,store,metrics,vectors,evaluate_concept_retrieval}.py`. `store.py` splits validation (`validate_base`, `validate_queries`) from loading, so `import-base`/`import-queries` validate against the real concepts before writing (write-once directories). `vectors.py`: `concept_text` (the production projection of one keyword concept), `score_identities` (query/document `ScoreIdentity` from `ManagedEmbeddingSettings` + prompt identity; one device only, else refused: the embed phase runs one worker, reported as capacity), cache files = little-endian float64, atomic write, `identity.json` per digest directory. CLI: `evaluate` builds deny-all records (empty permissions, gates UNKNOWN, `VERIFY_ONLY`), a snapshot under `runs/retrieval-eval/index/<run_id>/`, scores with `score_records_async`, accepts the top-1 of the raw-cosine pool, and writes `reports/<run_id>/{report.json,per_query.jsonl}` (outcomes correct/wrong/optional/forbid_hit/no_concept/abstained/false_accept; recall@k, MRR, CP bounds, under-powered flags via `--rate-target`, groups by side/slice/language/mode/cluster, duplicate texts, description-overlap flags). `--split` or `--no-split` is required (the sealed run uses `--no-split`). Python 3.12.10 confirmed (`os.path.isjunction`). ruff check passes, mypy fixes applied (rerun pending). Tests: `tests/unit/test_retrieval_eval_metrics.py` written; next `test_retrieval_eval_store.py` and `test_retrieval_eval_cli.py` (fake Qwen factory + no-op precision init monkeypatched, `_knowledge_settings` patched with a real `HybridRetrievalSettings`), then one test_slot run, then check `test_evidence_hash_scopes.py` relevance. PM decision 367: the Haiku card step is prepared and reported as "paid run pending user permission"; other steps continue.
9. Batch 1 tooling tested. The tests are `tests/unit/test_retrieval_eval_{store,metrics,cli}.py` (the CLI test uses labelled doubles: a scripted Qwen factory, a recorded precision init, and a patched `_knowledge_settings` with a real `HybridRetrievalSettings`). The Windows link refusal now uses a junction when symlinks are denied (the `test_vlm_runtime` pattern). Self-review fixes: `_load_split` hashes the bytes it parsed; the unused `vectors.has_vector` was removed. Checks, on the final bytes:
   - `ruff format --check`: "7 files already formatted" (plus "8 files" earlier for the full set).
   - `ruff check`: "All checks passed!".
   - mypy (`MYPYPATH=src --explicit-package-bases`, because `pyproject` mypy covers only `src`): "Success: no issues found in 8 source files".
   - test_slot pytest `-n 2`: retrieval_eval store/metrics/cli plus `test_concept_decision`/`test_concept_mentions` gave 166 passed, 1 skipped (the symlink case, since replaced by the junction case: 1 passed). The CLI file after the mutant fixes gave 14 passed.
   - `test_evidence_hash_scopes.py`: 88 passed. The new modules are in no evidence closure: `scripts/` is not hashed and `concept_*` is imported by no entry root.

   Mutants (scratch copy `.tmp/r3-concept-retrieval/mut`, focused tests, `-x`), first run: M1 outcome FALSE_ACCEPT→ABSTAINED killed; M5 skip-when-cached→never killed; M6 folded-collision check off killed; M8 device `!=1`→`>2` killed; M10 CP tail /2 killed; M2 negatives' FORBID_HIT dropped survived; M3 split base-sha check off survived; M4 index-only run-id reuse survived; M7 zero-vector read accepted survived; M9 `min(named)`→`max(named)` survived. Fixes: a negative forbid-hit query `q6`, a split forged per field (parametrised), an index-only run-id reuse, and a vector-cache refusal test (zero, NaN, truncated). Replay: M2, M3, M4 and M7 killed. M9 is equivalent: every named concept of a query shares one cluster, hence one side.

   Profiles: the ignored `configs/evaluation/r3-concept-eval-{qwen3,gemma2}-cpu.local.yaml`.
   - Shape: the `configs/services/embedding*.example.yaml` service shape, not a full `r3-gen-8gb` copy (`load_runtime_settings` accepts only `configs/`, and shell writes there are blocked).
   - Embedding block: Qwen copies the `r3-gen-8gb` embedding block; Gemma copies the `embedding-gemma2` block, text-only.
   - Changes: cpu, float32, `gpu_sharing: null` (the validator refuses sharing without a GPU), `max_vram_bytes_per_worker: 0`, and a loopback embedding_service without secrets.
   - Index and threshold: index `semantic_text_v3` + `exact_folded_vi_v1` {exact 2, folded 1}, weights 0.45/0.55, `min_dense_cosine` 0.75.
   - Both load through `_knowledge_settings` with root = canonical root.

   Blocked: the baseline waits for the PM's mock base id and tune queries (`runs/retrieval-eval/` holds only `spec/`).
10. The PM accepted batch 1 (commit `aececdd0`) and its deviations: direct backend embedding without `embed-serve`, single device reported as capacity, the vector key, and the phrase veto.
    - **User-approved (decision 370) (`uncovered_script_negation`):** the zh/ja/ko/th negation prompts become a separate reported slice `uncovered_script`. Expected outcome: abstain, or no negated concept. It is reported apart from the gated aggregate until kb-import fixes the F1 folding residual (Thai, Lao, Khmer and Myanmar combining marks). Thresholds are never tuned on it.
    - Independent work while Gemini writes the base and queries:
      - (1) local Qwen concept cards for the 16 real concepts (`semantic_text_v4`) up to the Haiku point, with the Haiku run prepared as "paid run pending user permission";
      - (2) the reranker managed-service profile and `/v1/rerank` client contract tests with a labelled double.
    - `models/` holds no reranker, so there is no weight download and no live reranker run.
    - Plan, in order:
      - (a) the `semantic_text_v4` projection plus a card model (names per language, captions) with model-free acceptance (folded-name collision; self-retrieval rank 1 when vectors exist);
      - (b) the `concept_cards` VLM stage role (F2) and the `concept_card` Claude role (F3), plus a card runner (local route, Haiku plan only);
      - (c) reranker settings, wire models, the HTTP client, and tests;
      - (d) a live local card run under the GPU lease (`gpu-live-run` skill).
11. Card and reranker design (code inspection, 2026-10-15). Probe `probes/closure_probe.py`: `config`, `vlm_runtime`, `vlm_selection`, `qwen_client`, `claude_settings`, `claude_call_ledger` and `knowledge_text_projection` are in all 5 evidence closures. Editing their content changes no closure list, but a new import would.
    - **F2 wiring, minimal:**
      - `concept_cards` is added to `VlmStageRole`/`VLM_STAGE_ROLES`, `VlmRole` and `STAGE_TO_ROLE`.
      - `VlmRoleSelection.concept_cards` is optional (None, excluded from dumps, the existing optional-field pattern, so other profile digests stay unchanged). `descriptor("concept_cards")` refuses when it is absent.
      - `request_parameters` uses the planner overrides, as `prompt_enhancer` does.
      - `dev.yaml` declares `concept_cards: qwen-requirement-planner`.
      - The `config_effect_allowlist` row gains the field.
    - **`r3-gen-8gb` has no `vlm:` block,** so the card run uses `configs/dev.yaml` (managed-local Qwen3.5-2B, host lease).
    - **Runner path:** `managed_qwen_supervisor_pool(resolved)` plus `ManagedQwenClientPool(resolved, pool=pool)`.
      - An outer `pool.lease()` keeps one server for the run. Each card uses `clients.session(stage="concept_cards")` and `client.request_inline_completion(system_text, user_text, images=InlineImageAttachment…, response_schema)`.
      - Images are converted from WebP to lossless PNG in memory, because `_read_image` needs `runs/`.
      - `pool.stop()` runs at the end.
    - **Card settings:** a standalone validated card profile (`configs/evaluation/r3-concept-cards.example.yaml`), not `knowledge.concept_cards` in `config.py`. Production wiring into the index builder and `KnowledgeSettings` is the later integration step (deviation to report).
    - **`semantic_text_v4`** lives in the new `src/image_correction/concept_cards.py`, which imports `knowledge_text_projection` and is not imported by any entry root. The text is v3 plus `Names (<lang>): …` and `Image: …` lines. Neighbours are kept out of the text (they are hard negatives only). Overflow raises an error, never truncates.
    - **Acceptance:**
      - Folded-name collision is symmetric and independent of order: a name is rejected when another concept's keyword or generated name has the same fold.
      - Self-retrieval rank 1 is a pure function over scores. It runs when the base vectors exist, so the Haiku count prepared now is provisional.
      - A card fails when the call or parse fails after `local_attempts`, or when a configured language has no accepted name.
    - **Haiku plan, no call:**
      - The ledger is opened read-only (`mode=ro`). The calendar-day count in the profile zone mirrors `_day_spent` over `_SPEND_STATES`, weighted by attempts.
      - The cost uses `claude_usd_budget.price_for` and `worst_case_cost` from the profile's price table.
      - The `concept_card` Claude role (`claude_settings`) is wired only when the user allows the run.
    - **Reranker:** a new module `src/image_correction/reranker.py` holds the settings, the `/v1/rerank` wire models and an HTTP client with a deadline. A standalone profile `configs/services/reranker.example.yaml` is validated by the module loader. The service process and the Transformers backend come in batch 4: there are no weights, so they are `not_run`.
    - **Next:** the edits above, then the tests, ruff, mypy and test_slot once, mutants, then the live card run.
12. Card and reranker code written (untested; 2026-10-15).
    - Done: F2 wiring (step 11); `src/image_correction/concept_cards.py` (settings, code-owned prompt `CONCEPT_CARD_V01`, response schema, strict parse, symmetric folded collision, self-retrieval over scores, `card_failure`, folded copies, `semantic_text_v4`, `concept_card_v1` record build/load); `configs/evaluation/r3-concept-cards.example.yaml`; `scripts/retrieval_eval/build_concept_cards.py` (`generate` local Qwen via `configs/dev.yaml` managed pool with one outer lease, WebP sent as PNG; `embed` card names + base texts through the refactored `evaluate_concept_retrieval.embed_texts`; `accept` collision + self-retrieval + neighbours by document cosine; `plan-escalation` read-only ledger calendar-day count (all purposes, every state except `cancelled`), seeded real-first order, worst-case USD from `claude_client`'s token bound, monthly credit shown, status "paid run pending user permission"); `src/image_correction/reranker.py` (identity digest, service/client/profile settings, `rerank-v1` client after the DINO client pattern, strict response parser). ruff/format clean on the card files; mypy fix applied (rerun pending).
    - Real data: `data/requirement_experiment/database/` (16 folders, 1-4 images each, jpg/webp); rights class `rnd_noncommercial` (local_vlm, cloud_vlm as in `r3-gen-8gb`). dev.yaml Claude credit for `2026-10` is 0.0, so the USD guard would refuse a Haiku run until the user sets a credit (to report).
    - PM message: mock base ready at `.tmp/agy-work/mockconcepts-g/out/` → import into `runs/retrieval-eval/base/mock-g1/`, list refused records, embed once for both embedders; after current steps.
    - Next: fix the reranker client loopback check (from the URL host, not `allow_remote_endpoint`); `configs/services/reranker.example.yaml`; tests (cards, runner plan/ledger, reranker contract with a labelled double); ruff/mypy/test_slot once; mutants; live `generate`; base import + embed; card `embed`/`accept`/`plan-escalation`.
13. Card and reranker tests (2026-10-15).
    - Done: loopback from the URL host; managed_local port compared with `urlsplit(...).port`; `_cosine` refuses a zero or non-finite norm (`CardRunError`); `zip` replaced with `itertools.pairwise`. New tests: `tests/unit/test_concept_cards.py` (settings missing/invalid/override, strict parse, collision symmetry plus a Hypothesis order and no-shared-fold invariant, self-retrieval ties/NaN, v4 text, record roundtrip, optional `concept_cards` role), `tests/unit/test_build_concept_cards.py` (labelled fake Qwen session: parse, retry, fail-closed, WebP→PNG; image-file refusals; profile refusals; ledger day count by zone with cancelled/undated/yesterday rows; seeded real-first order; accept with literal vectors; plan run cap, day room, spent day, refusals), `tests/unit/test_reranker.py` (profile missing/invalid/override, file refusals, `httpx.MockTransport` contract with streamed bodies, retry/backoff/deadline, error codes, oversize, request refusals, real loopback `http.server` double with two concurrent calls, Hypothesis parse invariant plus well-formed acceptance).
    - Checks: `ruff format --check` "11 files already formatted"; `ruff check` "All checks passed!"; mypy 9 errors in the test file only (`**dict[str, object]`), fixed, file rerun "Success: no issues found in 1 source file"; test_slot `-n 2` on the 3 new files plus config-effect gates/scan, evidence hash scopes, retrieval-eval cli/metrics/store, vlm_selection and a2: 551 passed.
    - Decision 370: the `uncovered_script_negation` lines now read user-approved.
    - Live run blocker: canonical `configs/dev.yaml` lacks the `concept_cards` role (worktree-only edit); the run needs a runtime profile under the canonical `configs/` with the role.
    - Mutants (scratch copy, focused tests, deleted after): 10/10 killed. They covered the collision own-claim, self-retrieval tie `>=`, the `;` refusal, the ledger NULL `reserved_at`, the plan day room, the real-first order, rerank sort order, the non-retryable status, the identity header and the external-loopback rule.
    - Mock base import (`import-base --base-id mock-g1`, infor limits 16384/4096 from `configs/knowledge-curator-import.example.yaml`): **refused**, nothing written. The read-only audit (`.tmp/r3-concept-retrieval/base-audit.json`) lists 15 records, none edited:
      - `cultural.jsonl` line 2, slug `ao_tu_than`: same id and keyword as the real concept `ao_tu_than`;
      - `near.jsonl` lines 44-57: `near_of: vinh_ha_long`, but the real folder id is `Vinh_ha_long` (ids are case-sensitive), so the import reports an unknown neighbour.
    - Blocked, waiting on the PM: (1) corrected Gemini files, or a PM rule for these records, before the import and the two embeddings; (2) a runtime profile under the canonical `configs/` that carries the `concept_cards` role, for the live `generate`. Then: card embed/accept/plan.
14. PM answers (batch 2 accepted and committed by the PM as `b9bb8782`; 2026-10-15).
    - PM import rules, in `store.screen_mock_base` / `store.screen_queries`, wired into `import-base` / `import-queries`; manifests carry `excluded` and `id_resolution`.
      - A slug equal to a real id, ignoring case, is excluded as `collides_with_real_id`. The PM said "equals"; the case-insensitive form is stricter, because a case-variant slug would make the next rule ambiguous.
      - `near_of` resolves to the one real id equal to it ignoring case. No match is `near_of_unresolved` and several matches are `near_of_ambiguous`; either excludes the record.
      - Query labels (`gold`/`optional`/`forbid`/`about`) resolve against all base ids the same way. No match is `unresolved_concept_id` and several are `ambiguous_concept_id`; either excludes the query. Only kept queries add to the map.
    - `embed --queries` is now optional, so a base embeds before its queries; the cache fills only the gaps.
    - Tests:
      - store: collision, near_of resolution, ambiguous, query screen, and a Hypothesis invariant (unique case-insensitive match kept, else excluded);
      - CLI: rules end to end, with manifests;
      - CLI: embed without queries, then only queries.
      - 57 passed (store and CLI files); ruff format "4 files already formatted", ruff check clean, mypy "Success: no issues found in 4 source files".
    - Import `mock-g1` done: 499 mock plus 16 real gives 515 concepts. Excluded: `ao_tu_than` (collides_with_real_id). `id_resolution` is `{vinh_ha_long: Vinh_ha_long}`. Concepts sha256 `d0da6ca7…911261`.
    - Runtime profile: `load_runtime_settings` reads one YAML file (`config.py:10611-10620`, `approved_directories={"configs"}`, no include). Instead of a dev.yaml copy, the ignored `configs/evaluation/r3-concept-cards-runtime-8gb.local.yaml` (Write tool) composes three sources:
      - the `vlm-llamacpp.example.yaml` shape;
      - the 8 GB `vision`/`vlm.providers` blocks plus `roles.concept_cards`, with offline model_setup;
      - the `claude-vlm.example.yaml` claude block: everything off, 2026-10 credit USD 100.
    - Card profile: the ignored `configs/evaluation/r3-concept-cards.local.yaml` is the same block as the branch example.
    - Both profiles load through the real loaders; `doctor` and `qwen-bootstrap` (no download) report ok.
    - Embeddings of mock-g1 (CPU live, documents only, 515 each):
      - Qwen in 400.9 s: document identity `a1aa9ced…db673`, query identity `4153d130…7f85a`.
      - Gemma (`.venv-embedding-gemma2`) in 112.9 s: document identity `5c8d4130…548ad`, query identity `2bfecf55…ecd60`.
    - Round-2 mutants (scratch copy, focused tests): 7/7 killed. Targets: casefold match, ambiguous near_of, collision, the query resolution record, the label rewrite, the resolved update, and `embed --queries` being optional.
    - Live `generate`, `--card-set-id local-q1` (GPU live, RTX 5070 Laptop 8 GB, baseline 0 MiB):
      - 16 concepts: 15 parsed, 1 failed. `banh_bot_loc` was refused by the strict parser (`parse:invalid_response`, no valid response); its WebP was sent as PNG.
      - 51.6 s; peak board VRAM 2500 MiB. Teardown: VRAM 0 MiB, port 8080 free.
      - Model: Qwen3.5-2B UD-Q2_K_XL, revision `f6d5376b…`; llama.cpp runtime revision `91f6a6cf…`.
      - `responses.jsonl` sha256 `9378a54c…e201`.
    - Card quality (finding, not a gate): several non-Vietnamese names are wrong or copied.
      - Wrong: ja `下見` for Ha Long; zh `中国人民解放军` for the Vietnamese army badge; `日本最高建筑` / `한국 최고 건물` for Landmark 81.
      - Copied: most cards repeat the Vietnamese name in every language.
      - Empty: `luc_quan_xuan_he_nu` has no names at all.
      - `accept` (collision and self-retrieval) plus the Haiku escalation exist for exactly this.
    - Card `embed` (Qwen CPU): base vectors were reused from the cache; 54 card names embedded in 3.9 s.
    - `accept --accepted-id a1`: 8 of 16 cards accepted. 34 names rejected: 26 `self_retrieval_not_rank_1` and 8 `folded_collision`. Accepted sha256 `c4034c78…bdab`.
      - 7 cards failed with `language_without_name` (ja ×3, en, zh, vi ×2); `banh_bot_loc` failed with `no_valid_response`.
    - **Haiku plan `p1`: paid run pending user permission** (decisions 365/367).
      - Plan file: `runs/retrieval-eval/cards/local-q1/accepted/a1/plans/p1/haiku-plan.json`. No API call was made.
      - Inputs: the 8 failed real concepts, ordered real-first by seed; each call sends the concept's database images, prompt `CONCEPT_CARD_V01`, 1 attempt per call and max_output_tokens 8192.
      - The ledger already held 39 calls on 2026-10-15 (Asia/Ho_Chi_Minh, all purposes), so only 1 call fits today. Planned 1 (`luc_quan_da_chien_nu`, worst case USD 0.004909); the other 7 are deferred as `cloud_budget_exhausted`.
      - On a day with room, all 8 calls fit the cap of 25 per run: about USD 0.039 worst case against the 2026-10 credit of USD 100.
      - The plan is day-bound: re-run `plan-escalation` on the day of the run.
    - Tune queries: `.tmp/agy-work/tuneq-g/out/` holds only `positives_real.jsonl`, so the set is incomplete and not imported. Waiting for Gemini to deliver; then `import-queries`, query embed and the mock-g1 baseline.
15. PM: the tune queries are ready, and the PM committed step 14 as `3975493e` (2026-10-15).
    - Files: author `tuneq-g1`, 1546 lines (192 real, 850 mock, 80 multi, 40 negation, 384 negatives); Gemini's `counts.json` lists shortfalls (9 six-word overlaps in `exact`/`no_diacritics` from long keywords; `vinh_ha_long` labels bound to `Vinh_ha_long`).
    - Asked:
      - import with the screen, reporting every refused or resolved record and every spec rule broken (counts, 6-word overlap, `neg_*` absence, label disjointness), editing nothing;
      - embed once with both embedders;
      - the 75/25 cluster split;
      - the mock-g1 baseline: today's whole-prompt path (`evaluate`) plus my dense and fused window stages, both embedders, with per-slice recall@k, false accept on negatives with Clopper-Pearson bounds, and `uncovered_script` reported apart (decision 370).
    - Window-stage design (no reranker yet):
      - per query, `normalize_query` then `word_windows`;
      - each window goes through the production `score_records_async`, which gives the raw cosine and the lexical rank score per record;
      - dense stage = concepts ranked by their best window cosine; lexical channel = concepts ranked by their best window lexical score; fused = `rrf_fuse` (k 60, weights 1/1);
      - the trigram channel is `not_run`: the trigram lexical form is not built in `reference_retrieval`;
      - acceptance = top-1 among concepts whose best window cosine is at least 0.75. This is labelled provisional, because `decide_concepts` needs the reranker (`reranker_unavailable`);
      - xling_ja/ko/th are reported under both `exclude` and `keep_flagged`.
    - **PM, user go (decision 372):** the Haiku card run is allowed, and today (2026-10-15) only the daily ceiling is 80 (40 again from 2026-10-16).
      - Steps: set it in the ignored profile with a comment; regenerate plan p1; run the 8 calls (task cap 25, USD guard and ledger on); record calls, cost and results; re-run `accept` on the merged cards.
      - Not yet done: the `concept_card` Claude role and the paid call path are not wired (step 11). They need code and tests first.
    - Next: an audit script over the spec rules (read-only) → `import-queries --set-id tune-g1` → embed in the background → wire the Haiku route and run it → split → baseline.
16. Progress (2026-10-15, about 15:00):
    - **Import:** `tune-g1` holds 1546 queries (sha `4e0de0f6…`), 0 refused, 0 id-resolved (Gemini had already bound `vinh_ha_long` → `Vinh_ha_long`).
      - Audit (`.tmp/.../query-audit.json`): the counts match the spec per slice and language; multi-concept has 32 with a real concept (≥30) and 18 near pairs (≥15).
      - Rules broken:
        - 56 `exact` queries carry the keyword only with a different letter case;
        - 3 `vi_paraphrase` queries (pr-0124/0125/0136) contain 2 words of the keyword;
        - 9 six-word description overlaps (pm-0100/0190/0250/0343/0345/0347/0375/0377/0557; Gemini declared them);
        - pm-0303/0304 were written from the excluded mock `ao_tu_than` and resolve to the real one.
      - Clean: no `neg_*` query names a base keyword, labels are disjoint, none/gold agree, scripts, lengths and duplicates are fine. Model-only checks are `not_run`.
    - **Embed:** done for both embedders on CPU (Qwen3 1546 queries in 207.9 s; Gemma 57.3 s).
    - **Split:** `split s1` with seed 20261015 and fit 0.75 gives 355 clusters, 1142 fit / 404 confirm queries, 405/110 concepts, largest cluster 39.
    - **Baseline `evaluate`:** running as `baseline-g1-{qwen3,gemma2}`. `--split` takes the `split.json` file.
    - **Haiku wiring (code, untested so far):**
      - `concept_card` added to the Claude escalation and call roles, plus `claude.escalation.roles.concept_card` (off) in all 6 committed profiles and the config-effect allowlist. The golden digests in `test_auto_reference_off_golden.py` need re-pinning.
      - `ConceptCardSettings.digest` now leaves out `max_cloud_calls_per_run`, `max_cloud_calls_per_calendar_day` and `calendar_day_zone`, so a cap change no longer orphans cards. The old `local-q1` manifest digest therefore no longer matches: the local cards must be regenerated (GPU about 1 min), then embed, accept, and plan again.
      - `build_concept_cards.py run-escalation` checks the plan against the settings, accepted set, prompt and model, re-checks the run and day caps, and reserves each call through `ClaudeStageClient.complete` (escalation ticket per card, trigger `per_request`, USD guard). It writes a merged card set; `accept` reads each row's route.
    - Next: tests (fake client factory) → ruff/mypy → profiles (card day cap 80, runtime claude on, `concept_card` on, decision-372 comment) → regenerate local cards (new id) → embed → accept → plan → run → accept the merged set → window-stage evaluator.
17. Progress (2026-10-15, later):
    - **Baseline (whole prompt, mock-g1 + tune-g1, split s1; today's keyword path plus dense and fused):**
      - Qwen3 `baseline-g1-qwen3`: recall@1/3/5/10 0.453/0.552/0.623/0.803, MRR 0.569. False accept on negatives 1/393 (CP95 0.0001-0.0120). Wrong accept on positives 0/1153. `no_concept` on positives 1053/1153.
      - Gemma `baseline-g1b-gemma2`: recall 0.473/0.550/0.580/0.755, MRR 0.573. False accept 28/393 (CP95 0.051-0.096, above the 0.05 target). Wrong accept 12/1153.
      - Weakest slices: `en_descriptive` (recall@10 0.55 Qwen3 / 0.44 Gemma) and `no_diacritics` (0.75 / 0.68). xling ja/ko/th/zh reach 1.0 with Gemma.
      - The first Gemma run hit the 10-min background limit; its partial `runs/retrieval-eval/index/baseline-g1-gemma2` stays in place (not deleted) and the rerun used a new id.
      - The `uncovered_script` slice report is still missing.
    - **Tests added:**
      - `test_build_concept_cards.py`: `run-escalation` through the real `ClaudeStageClient` and ledger with a scripted Messages double. Covered: success and refusal rows, merge and manifest, the ledger day count, 7 plan-mismatch refusals, run cap, day cap with today's ledger, duplicate or unknown concept, role off, a later image change keeping the paid rows, an input change. Also the per-row route in `accept` and unknown-route refusal.
      - `test_concept_cards.py`: the digest ignores the 3 budget fields.
      - `test_claude_escalation.py`: the `concept_card` switch row, required field, explicit trigger, and off in the committed profiles.
      - `test_claude_count_route.py`: the label oracle includes `concept_card`.
      - Golden dev/H200 digests re-pinned.
      - Gaps found from batches 1-2 and fixed: the config-effect allowlist now reviews `concept_cards`, `concept_decision`, `concept_mentions` and `reranker` as unreachable plus `RerankerProfile` as a skipped root; the VLM-diagnostic sweep skips the card and reranker examples; the 8 GB profile test documents dev's `vlm.roles.concept_cards`.
    - **Pre-existing failures on HEAD, not this task:** 6 `test_claude_count_route.py` script tests and 1 `test_sam_count_route.py` script test (missing `--preflight-profile`; reproduced on a `git archive HEAD` copy). `test_vlm_diagnostic_config.py` fails on `r3-e2e-collector.example.yaml`.
    - Focused suites: 3 batches, about 3300 tests; the only failures are the pre-existing ones above.
18. Haiku card run (decision 372, user go; 2026-10-15):
    - **Profiles (ignored, canonical root):** card day cap 80 and runtime budget 80/80 for 2026-10-15 only, with comments citing decision 372. **Revert from 2026-10-16:** card day cap 40; runtime 25/15; `concept_card` off; consider `allow_cloud` off.
    - **Local cards `local-q2`:** `generate` exit 0, 15 parsed / 1 failed. GPU back to 0 MiB of 8151; no llama process left. `embed`, then `accept a1`: 8/16 accepted.
    - **Plan p1:** 8 calls; ledger 39 today; worst case $0.047723.
    - **Run 1 → `local-q2-h1`:** stopped after 4 of 8 calls (`ClaudeSetupError`).
      - Cause, reproduced offline with no network: `Vinh_ha_long/2-4096x2430.jpg` becomes a lossless PNG over the snapshot's 10 MB base64 limit ("Claude normalized image exceeds the snapshot limits").
      - Nothing was reserved for it. The ledger showed 4 `concept_card` successes in the window, so this was no budget refusal.
    - **Defect in my runner, fixed:**
      - `_run_escalation_calls` now builds and binds every planned card first and runs `ClaudeStageClient.prepare(..., escalation=True)` (offline) before the first call.
      - A changed input refuses the run with 0 calls.
      - A card the client refuses is written as a failed Haiku row, error `claude:request_refused_before_call` plus the closed message. It is not sent and not reserved, and is listed in `refused_before_call` (manifest and summary). `settled_calls` and `calls` count sent calls only.
      - `plan-escalation` defers a failed card that already has a Haiku row (`already_escalated`), so a merged set never pays twice.
      - Tests: preflight before the first call; refused card without a call (ledger count 1); abort after a settled call keeps the paid row; plan skips already-escalated cards. Results: 44 passed, plus the hash-scope tests (132 passed together). ruff check and format clean; mypy clean on changed files (claude_fixtures' 5 errors are pre-existing).
    - **Plan p2** (on `local-q2-h1/a1`): 4 calls, 3 deferred `already_escalated`; worst case $0.026413.
    - **Run 2 → `local-q2-h2`:** 3 calls parsed; `Vinh_ha_long` refused before the call.
    - **Totals:** 7 Haiku calls (cap 8 and task cap 25 respected). Settled $0.003291 + $0.003921 = **$0.007212**; month to date $0.271590 → $0.278803.
    - **`accept a1` on `local-q2-h2`:** 10/16 accepted (local 8). Haiku cards accepted: `luc_quan_xuan_he_nu`, `luc_quan_da_chien_nam`.
    - **Finding:** the other Haiku names are correct but lose every name of one language to the acceptance rules:
      - `cau_vang`: "Golden Bridge", "金桥", "골든 브리지" fail `self_retrieval_rank_1` against a base with many bridge neighbours (`cau_rong`, `cau_tinh_yeu_da_nang`, ...).
      - `banh_bot_loc`: all names fail the same rule (neighbour `banh_canh_bot_loc`).
      - `ao_ngu_than_nam`: "Áo ngũ thân" is a genuine folded collision with the `_nu` card.
      - The bottleneck is the self-retrieval rule on the document side, not the card model. Changing the rules is a PM/user choice; not changed.
    - **Next:** `uncovered_script` slice; window-stage evaluator for both embedders; mutants on a scratch copy; handoff.
19. Evaluation stages (2026-10-15, evening):
    - **`uncovered_script` (decision 370), done:**
      - `evaluate` takes the required `--uncovered-script-languages` (an explicit empty list is allowed) and `--uncovered-script-source-slice`.
      - A matching row gets slice `uncovered_script` (plus `source_slice` and `uncovered_script: true`) and stays out of every gated aggregate.
      - Report key `uncovered_script`: queries, by language, `met` (abstained or no negated concept accepted) with bounds, `no_concept`, `negated_concept_accepted` with bounds and ids.
      - Tests: rows apart, the language must match the source slice, an empty list, and refusal without the arguments.
      - Re-scored from cached vectors as `baseline-g1c-{qwen3,gemma2}`, args `zh ja ko th` / `negation`, same split and k (script `.tmp/r3-concept-retrieval/rescore.sh`). Compared with `baseline-g1`/`g1b`, no outcome, accepted id or recall changed for either embedder.
      - Uncovered slice: 8 queries (ng-0033…0040, 2 each of zh/ja/ko/th), all `no_concept` for both embedders. Met 8/8 (CP95 lower 0.688); negated concept accepted 0/8 (upper 0.312).
      - Gated (1538 queries):
        - Qwen3: recall@1/3/5/10 0.454/0.550/0.622/0.802, MRR 0.569. False accept on negatives 1/393 [0.0001, 0.0120]; wrong accept 0/1145 [0, 0.0026]; `no_concept` 1045/1145.
        - Gemma: recall@1/3/5/10 0.470/0.547/0.577/0.753, MRR 0.570. False accept 28/393 [0.0511, 0.0964] (fails the 0.05 target); wrong accept 12/1145 [0.0061, 0.0169]; `no_concept` 803/1145.
    - **Window stage, done (both embedders):**
      - New `scripts/retrieval_eval/window_stage.py`: `WindowSettings`, `plan_windows`, `window_texts` (union of both negation policies = the embed set), `WindowBest` (best cosine and best positive lexical score per concept over windows), `stage_rankings` (dense, lexical, `rrf_fuse` after a per-channel cut), and `accept` (provisional: first ranked concept with best window cosine >= `min_dense_cosine`).
      - CLI:
        - `embed` takes the optional window group (`--window-max-words`, `--window-max-unspaced-characters`, `--max-windows-per-prompt`, `--include-whole-prompt true|false`; all or none);
        - new `evaluate-windows` (same args as `evaluate`, plus the window group, `--uncovered-script-negation`, `--per-channel-limit`, `--rrf-k` and `--rrf-{dense,lexical}-weight`) reports `stages.{dense,lexical,fused}` sections plus window counts, mention refusals and excluded clauses;
        - a window vector missing from the cache refuses the run before any index or report is written.
      - Tests for the stage settings:
        - non-default override: `keep_flagged`, per-channel limit 1, rrf-k 7, lexical weight 0.5; the settings are recorded and the stage tops are cut;
        - refusals with nothing written: per-channel limit 0, rrf-k 0, dense weight 0, lexical weight inf, policy `drop`, whole prompt `yes`, max windows 0.
        - Result: `-k evaluate_windows` 10 passed. ruff check and format clean; mypy clean with `MYPYPATH=src` (without it, mypy resolves the installed canonical package and reports `import-untyped`, which is environmental).
      - Window embed `4/6/256/true`:
        - Qwen3 done: 63,278 new query vectors in 4170 s on CPU (64,838 query texts in total), identity `4153d130…07f85a`.
        - Gemma done: 63,292 new vectors in 1198 s (identity `2bfecf55…ecd60`). Qwen3 had 14 more texts cached beforehand (1560 rather than 1546), presumably from development probes; the total is the same 64,838.
        - Gemma `evaluate-windows` started at 17:05, alongside the Qwen3 one.
        - **Stopped:** the first `windows-g1-{qwen3,gemma2}-*` runs. After 2 h neither had finished its first policy: each window went through the production `score_records_async` at about 0.2 s per call (pure-Python cosine over 515 records, plus a snapshot hash and an SQLite open per call), so about 105k calls, roughly 6 h per run. I stopped my processes by PID (the loop shells and the orphaned Python children). The partial `runs/retrieval-eval/index/windows-g1-*` directories are kept; the new runs use `windows-g1b-*`.
        - **Fast path:** new `scripts/retrieval_eval/window_scoring.py`.
          - `WindowScorer`: NumPy unit rows times record matrix, clamped as in production. Lexical runs the production FTS5 statement (same `lexical_match_expression`, bm25 weights, order and `candidate_limit`) through the profile's `SqliteDriver` on one `ro&immutable` connection, after checking that the file bytes equal `snapshot.database_bytes`; one lexical lookup per unique text.
          - `ProductionCheck`: required `--production-check-every N` (every N-th sorted unique text, from the first, also goes through `score_records_async`). Every record is compared: raw cosine within `COSINE_PARITY_TOLERANCE` 1e-9 (safety-bound), lexical exactly equal, same record set; any difference refuses the run (exit 2, no report).
          - Report: `production_check` {every, texts, max difference, tolerance}; settings `window_scoring` and `latency_scope: evaluation_bulk_scoring` (the latency excludes the check time and is not a production latency).
          - `WindowBest.of(best_cosine, lexical maps)`, with a Hypothesis property test that it equals sequential `add`.
          - Tests: CLI parity with `--production-check-every 1` (every text, every record); drift refusals (cosine -1e-6, lexical +0.5) and acceptance of 1e-12; refusal of 0; guard tests (snapshot mismatch, sampling, compare, record set, clamp).
          - Mutants round 4 (`mutants4.out`): 9/10 killed. The clamp mutant survived, so the clamp moved to `clamped_cosines` with a test vector whose self-cosine rounds to 1 + 2**-52. Replay (`mutants4b.out`): no clamp and a -2 lower bound, both killed. Total 11/12 killed (the survivor was fixed).
          - The `windows-g1b-qwen3-*` run started at 18:49 on the bytes before that refactor, which moved code only and changed no behaviour. The Gemma runs used the final bytes.
        - Configuration audit, evaluation CLI (step 19; test-only script, all arguments required, no defaults):

          | Value | Path | Validation | Example | Override / refusal test | Class |
          |---|---|---|---|---|---|
          | uncovered-script languages and source slice | `evaluate`/`evaluate-windows --uncovered-script-languages`, `--uncovered-script-source-slice` | identifier; empty list allowed | `rescore.sh`, `windows.sh` | empty list and other slice / missing refused | configurable |
          | window limits | `--window-max-words`, `--window-max-unspaced-characters`, `--max-windows-per-prompt`, `--include-whole-prompt` | positive int; `true`/`false` only; all or none on `embed` | 4/6/256/true | 2/3/64 in tests / 0, `yes`, partial refused | configurable |
          | negation policy | `--uncovered-script-negation` | `NEGATION_POLICIES` | exclude, keep_flagged | keep_flagged / `drop` refused | configurable |
          | per-channel cut, RRF k, channel weights | `--per-channel-limit`, `--rrf-k`, `--rrf-{dense,lexical}-weight` | positive int; positive finite float | 20, 60, 1.0/1.0 | 1/7/0.5 / 0, 0, 0, inf refused | configurable |
          | production check sampling | `--production-check-every` | positive int | 50 | 5 (partial sample) / 0 refused | configurable |
          | parity tolerance 1e-9 | `window_scoring.COSINE_PARITY_TOLERANCE` | source constant | n/a | 1e-12 accepted / 1e-6 refused | safety-bound (integrity bound of the shortcut) |
          | labels `numpy_cosine_production_fts_v1`, `evaluation_bulk_scoring`, `provisional_best_window_cosine_floor_top1`, `word_windows_v1`, `rrf_v1`, `uncovered_script` | report constants | n/a | n/a | asserted in CLI tests | protocol-bound |
          | acceptance floor | profile `auto_bundle.min_dense_cosine` (0.75) | profile model | local eval profiles | 0.9 in test profile | configurable |
        - **Qwen3 window results** (`windows-g1b-qwen3-{exclude,flagged}`, 18:49-19:05, about 8 min each; windows 4/6/256/true, per-channel 20, RRF k 60, weights 1/1, floor 0.75, split s1, scratch `summarize_windows.py`):
          - Parity: 1188 / 1291 sampled texts, every record equal, max raw-cosine difference 4.4e-16. Bulk latency per query: mean 0.058 s, p95 0.13 s.
          - Windows: unique texts 59,393 / 64,544; per query p50 67, p95 99/103, max 238/256. Refusals: exclude `no_mentions` 341; flagged `no_mentions` 282 plus `window_limit_exceeded` 9.

          | gated (1538) | recall@1/3/5/10 | MRR | FA neg (CP95) | wrong accept | no_concept |
          |---|---|---|---|---|---|
          | whole prompt (`baseline-g1c`) | .454/.550/.622/.802 | .569 | 1/393 [.0001,.0120] | 0/1145 | 1045 |
          | dense, exclude | .306/.439/.505/.582 | .411 | 18/393 [.030,.067] | 12 | 938 |
          | dense, keep_flagged | .326/.464/.535/.612 | .435 | 18/393 [.030,.067] | 12 | 938 |
          | fused, exclude | .181/.348/.415/.534 | .307 | 18/393 | 15 | 938 |
          | fused, keep_flagged | .200/.373/.445/.565 | .331 | 18/393 | 15 | 938 |
          | lexical, exclude | .023/.061/.109/.204 | .077 | 13/393 [.020,.052] | 15 | 960 |

          - Fused versus whole prompt, per outcome: correct rises from 100 to 192 (121 `no_concept` turn correct, 24 correct turn `no_concept`, 5 correct turn wrong); negatives get 15 new false accepts and 2 forbid hits. Lexical (FTS `1/rank` over short windows) is weak and drags the fusion below dense at 1/1 weights.
          - FA by negative slice (dense): neg_cultural 8/128, neg_near 6/128, neg_generic 4/128. Uncovered slice: 8/8 met, 0/8 negated accepted, in all stages and both policies.
          - keep_flagged lifts xling ko/th recall@10 from 0 to .81 and ja to .31 with no FA change; under `exclude` those three slices score 0.
        - **Gemma window results** (`windows-g1b-gemma2-{exclude,flagged}`, 19:06-19:18, same settings as Qwen3; window texts and refusals are identical):
          - Parity: 1188 / 1291 sampled texts, every record equal, max raw-cosine difference 6.7e-16. Bulk latency per query: mean 0.039/0.040 s, p95 0.089/0.087 s.

          | gated (1538) | recall@1/3/5/10 | MRR | FA neg (CP95) | wrong accept | no_concept |
          |---|---|---|---|---|---|
          | whole prompt (`baseline-g1c`) | .470/.547/.577/.753 | .570 | 28/393 [.051,.096] | 12/1145 | 803 |
          | dense, exclude | .372/.512/.564/.628 | .474 | 232/393 [.548,.632] | 296 | 446 |
          | dense, keep_flagged | .388/.541/.595/.664 | .498 | 232/393 [.548,.632] | 306 | 419 |
          | fused, exclude | .204/.378/.485/.587 | .337 | 232/393 | 361 | 446 |
          | fused, keep_flagged | .221/.407/.517/.623 | .362 | 232/393 | 371 | 419 |
          | lexical, exclude | .023/.061/.109/.204 | .077 | 184/393 [.426,.511] | 328 | 622 |

          - Cause: Gemma's cosines sit higher than Qwen3's, and short windows clear the shared 0.75 floor far more often (FA by slice, dense: neg_cultural 95/128, neg_near 84/128, neg_generic 53/128). The floor is calibrated on whole prompts and not per embedder; with the window stage it is unusable for Gemma. Fused vs whole prompt: 182 `no_concept` turn correct, but 249 turn wrong and 196 abstentions turn false accepts.
          - Uncovered slice 8/8 met, 0/8 negated accepted, in all stages and both policies. Cue cost is the same as Qwen3 (265 / 212 positives refused; 78 / 66 of them were correct on the whole prompt).
        - **Window-stage verdict (mock-g1, both embedders):** no configuration meets note section 5. The best gated result is Qwen3 dense with keep_flagged (recall@10 .612, FA 18/393, upper bound .067 > .05), below the whole-prompt Qwen3 baseline on every metric. Prerequisites before tuning further (PM/user decisions): (1) a per-embedder, per-stage acceptance floor fitted on the 75 % tune split only; (2) lexical weight or channel redesign (FTS rank over 4-word windows adds noise); (3) the cue-scope fix below. Thresholds stay unchanged.
        - **Cue over-exclusion measured** (existing `generation_keyword_gate.denial_cues`, decision 340, not changed; scratch `probe_cues.py`): 212 positive queries (flagged; 265 under exclude) lose every mention. Most frequent cue matches:
          - diacritic skeletons: `bàn` 38, `nón` 14, `bán` 6, `bản` 6, `non` 5, `ban` 4, `chả`/`cha` 6, `chua` 15, `bo` 11, `dung` 10, `cho` 10, `mai` 7;
          - Vietnamese words that contain a negator: `khong` 31 (from "khổng lồ" without diacritics), `thiếu` 6 ("thiếu nữ");
          - English compounds: "free-reed", "less crowded", "rather than";
          - genuine attribute negation inside the concept's own clause: `không` 22, `without` 12, `sans` 3, zh 无 (e.g. "không chiết eo" removes the whole clause, and the concept with it).
          - By slice: generic_single 43, no_diacritics 63, vi_paraphrase 32, negation 23, exact 21. The whole prompt had answered 24 of them correctly.
          - Cause: clause-level exclusion on a cue table built for the keyword gate. Needed (PM/user decision): diacritic-exact Vietnamese cue matching, word-boundary compounds, and negation scope limited to the negated phrase rather than the clause.
      - `evaluate` was refactored onto the shared helpers (`_prepare`, `_activate`, `_query_row`, `_sections`, `_report_head`) with the same report shape.
      - Real-set size at 4 words / 6 characters / 256: 63,379 unique window texts; per query p50 66, p95 102, max 255.
    - **Defect found and fixed (own batch-2 code, `concept_mentions.word_windows`):** the whole-prompt window was skipped whenever one run spanned the prompt, even when the run was longer than `max_words` / `max_unspaced_characters`. In that case no window covers the prompt, so a single-clause prompt longer than the limit lost its whole-prompt reading.
      - Bug class: duplicate detection by span coverage instead of window existence.
      - Fixed for both run kinds; the test that had pinned the wrong behaviour is corrected (6-word and 8-character cases added).
    - **Finding (existing cue tables, decision 340: no change made):** `denial_cue_spans` matches the ASCII skeletons of foreign negators on accented Vietnamese words: `Nón` → `non`, `bàn` → `ban`. So "Nón lá trên bàn" is excluded as a negated clause (`no_mentions`). The gate lifts some of these by context, but the mention stage reads the raw spans. The real-set cost will be measured as excluded positives in the window run (measured above: 212-265 positives).
    - **Final checks (final bytes):**
      - `ruff check`: "All checks passed!"; `ruff format --check`: "8 files already formatted".
      - mypy `--explicit-package-bases` with `MYPYPATH=src`: "Success: no issues found in 8 source files".
      - pytest (window_scoring, window_stage, retrieval_eval_cli, concept_mentions): 79 passed.
      - `window_scoring`/`window_stage` are scripts in no evidence closure; `test_evidence_hash_scopes.py` is unchanged.

## Handoff (2026-10-15, 19:30)

- **Current status:** the PM's step-15 request is complete; the R-261 / note section 5 thresholds are not met (step 19 verdict). Uncommitted in the worktree: the changes from steps 16-19 (`git status`: 22 modified, 4 new).
- **What was already done:**
  - `tune-g1` import and audit (step 16);
  - both embeds, including 4/6/256 windows;
  - split `s1`;
  - whole-prompt baselines `baseline-g1c-*`;
  - window runs `windows-g1b-{qwen3,gemma2}-{exclude,flagged}` with a production parity check;
  - Haiku cards: 7 calls, $0.007212;
  - mutants (rounds 1-4, all survivors fixed);
  - the self-retrieval and cue over-exclusion findings.
- **What the next agent must do:**
  - From 2026-10-16, revert the ignored canonical profiles: card day cap 40, runtime 25/15, `concept_card` off; the PM decides on `allow_cloud`.
  - PM/user decisions needed:
    - a per-embedder acceptance floor fitted on the fit split;
    - the lexical channel design or its weight;
    - the cue scope: diacritic-exact Vietnamese matching, word boundaries, phrase-level negation (decision 340 tables);
    - the self-retrieval rule for cards;
    - the `Vinh_ha_long` image above the 10 MB base64 limit.
  - The reranker stage (`decide_concepts`) is `not_run`.
  - The sealed set is for the PM only, after the thresholds are frozen.
  - Docs at acceptance: `docs/knowledge-platform.md`, `docs/retrieval.md`, the prompts README registry row.
- **What must not be repeated:**
  - per-window production scoring (about 6 h per run; use `window_scoring` with `--production-check-every`);
  - the embeds (vectors are cached by identity);
  - the step-16 audit;
  - the paid calls.
  - Partial dirs `runs/retrieval-eval/index/{baseline-g1-gemma2,windows-g1-*}` are stopped-run evidence, not results.
- **Pre-existing failures (not this task):** 6 `test_claude_count_route.py` and 1 `test_sam_count_route.py` script tests; `test_vlm_diagnostic_config.py` on `r3-e2e-collector.example.yaml`.
- **Scratch kept:** `.tmp/r3-concept-retrieval/` small scripts, `*.out` logs and `probes/` (cited in 6a and step 11). Removed: mutant copies, `research/` and the canonical-root `.tmp/r3-concept-retrieval-embed`.
