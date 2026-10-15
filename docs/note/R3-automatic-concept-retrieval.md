# R3-AUTOMATIC-CONCEPT-RETRIEVAL: finding the right knowledge concepts from a free-form prompt, without brute-force aliases

Role: researcher (Claude Sonnet 5.5), brief R3-RAG-RETRIEVAL-RESEARCH, decision 360. Requirements: R-258, R-261. Date: 2026-10-15. Research only: no code, config, weights, GPU, paid call or `.secrets/`. Nothing is approved; section 4 is a proposal for the user.

## Step 0

**Unknowns (ranked; none blocks the research):**

1. Does decision 340 (user prose is the only source; no aliases written from test prompts) allow names and translations that a local VLM generates once from the user's own keyword, description and images? I read it as yes; it is the largest design choice (Q3).
2. `import-infor` writes `send_to_cloud: denied`, so only `local_vlm` is granted: Haiku 5.5 cannot see descriptions for enrichment. Is that intended?
3. Does retrieval run on CPU for the 8 GB profile (as Phase A0 item e assumes)?
4. Is a user-written held-out query set available (even 30 to 50 queries)?
5. Will the base grow to thousands of concepts soon? It decides whether the "catalogue in the prompt" alternative stays viable.

**Finish line:** findings for 7 questions with evidence class, proposal, alternatives, code impact, risks, evaluation plan, under 20,000 characters, one index row.

**Evidence labels:** `documented` = primary page fetched. `documented (summary)` = fetched but the tool returned a model-written summary (true of every web number here; re-check before release). `documented (search)` = snippet or abstract only. `code-inspected`; `inferred` (derived from documented facts); `assumption` (untested); `computed` (params x bytes, weights only). Sources accessed 2026-10-15.

## 1. What exists (code-inspected)

- Hybrid retrieval: exact cosine plus FTS5, fused by `weighted_sum_v1`, a single-value `Literal` (`reference_retrieval.py:118`). N059: a fused score cannot carry a threshold; use raw top-1 cosine.
- `exact_folded_vi_v1` (branch `r3-kb-import-20261015`, `knowledge_text_projection.py:77-99`): exact plus folded columns; tokens are letters or digits. "banh bot loc" matches "bánh bột lọc"; "landmak81" or "beef noodle soup" match nothing lexically.
- `semantic_text_v3` indexes descriptions (550 to 931 characters today). Embedders: Qwen3-Embedding-0.6B, EmbeddingGemma 2, both runnable on `cpu`; Phase A0 item e compares them. Vietnamese quality: `not_run`.
- Missing: query understanding, reranker, abstention stage, image channel, n-gram channel, multilingual index names.

## 2. Findings

### Q1. Multilingual dense models for short Vietnamese entity queries

| Model | Weights (computed) | Evidence | Fit |
|---|---|---|---|
| Qwen3-Embedding 0.6B / 4B / 8B | 1.2 / 8 / 16 GB bf16 | MMTEB mean 64.33 / 69.45 / 70.58 vs bge-m3 59.56, multilingual-e5-large-instruct 63.22; "100+ languages"; 32K; MRL 32 to 1024; Apache-2.0 ([paper](https://arxiv.org/html/2506.05176v1), [card](https://huggingface.co/Qwen/Qwen3-Embedding-0.6B)); summary | 0.6B on CPU or next to FLUX.2; 4B/8B on L40S/H200 |
| EmbeddingGemma 300M | 0.6 GB | MTEB multilingual v2 mean 61.15; 100+ languages; 2048 tokens; Gemma licence ([card](https://huggingface.co/google/embeddinggemma-300m)); Vietnamese not named; summary | smallest; integrated (N060) |
| bge-m3 | MIT, 8192 tokens | dense + sparse + multi-vector; hybrid weights 0.4/0.2/0.4 are only an example ([card](https://huggingface.co/BAAI/bge-m3)); summary | trial |
| Qwen3-VL-Embedding-2B | about 4 GB | "30+ languages", Vietnamese not named; MMTEB mean 63.87 (text 0.6B: 64.33) ([card](https://huggingface.co/Qwen/Qwen3-VL-Embedding-2B)); summary | image channel (Q4) |

Vietnamese evidence is thin. MIRACL has no Vietnamese among its 16 released languages ([page](https://huggingface.co/datasets/miracl/miracl)); VN-MTEB (machine-translated, EACL 2026 Findings, [arXiv 2507.21500](https://arxiv.org/html/2507.21500v1)) reports retrieval averages gte-Qwen2-7B 46.05, multilingual-e5-large-instruct 40.88, bge-m3 39.84 but includes neither Qwen3-Embedding nor EmbeddingGemma, and tests passages, not entity lookup (summary). Self-reported legal-domain cards show multilingual models below BM25 (search). Multilingual retrievers also favour English and the query's own language ([arXiv 2604.20199](https://arxiv.org/pdf/2604.20199), search): inferred risk that Chinese or Japanese queries against Vietnamese-only text are weakest, so the index needs names in more than one language (Q3).

**Conclusion (inferred):** nothing measures short Vietnamese entity queries; Qwen3-Embedding has the best documented mean at an 8 GB-friendly size, but only Phase A0 item e is valid evidence. Use the documented asymmetric prompts: Qwen3 `Instruct: {task}\nQuery:{query}` on queries only (English instruction advised, 1 to 5% gain claimed); EmbeddingGemma `task: search result | query: ...` and `title: none | text: ...`. The instruction is a profile value.

### Q2. Query understanding before retrieval

- HyDE (hypothetical document, [ACL 2023](https://aclanthology.org/2023.acl-long.99)) and Query2doc ([arXiv 2303.07678](https://arxiv.org/abs/2303.07678v2); 3 to 15% on BM25, less on dense) are documented (search). Across 11 methods and 24 retrievers, expansion helps weak retrievers and "generally harms stronger models" through noise and false positives ([Weller et al., arXiv 2309.08541](https://arxiv.org/abs/2309.08541v1), abstract).
- Inferred: false matches are the failure to avoid, so expansion never replaces the original query; extra rewrites are fused with it as a recall aid. Entity-linking work matches a mention against names in many languages ([mGENRE, TACL 2022](https://transacl.org/index.php/tacl/article/view/3279), search).
- Capability (code-inspected, N029): the 2B VLM cannot even split a Chinese sentence into excerpts. Mention extraction and translation need the 27B (L40S/H200) or Haiku. On 8 GB use no LLM here.
- Model-free substitute (inferred, untested): embed the whole prompt plus every contiguous window of 1 to N words (characters for CJK), score each concept by its best window, suppress overlaps. It needs no dictionary, handles "áo tứ thân bán bánh bột lọc" as two mentions, and costs roughly 30 to 60 short strings per prompt. CPU latency: assumption, measure.

### Q3. Index-side enrichment, automatic and auditable

- Doc2Query-- shows LLM expansions contain hallucinated queries; dropping them with a relevance model gave up to 16% better retrieval, 23% faster queries, 33% smaller index ([arXiv 2301.03266](https://arxiv.org/abs/2301.03266), abstract; filter details unread). Promptagator generates synthetic queries from a few examples ([arXiv 2209.11755](https://arxiv.org/pdf/2209.11755), search).
- Proposal (inferred): a one-time **concept card** per concept, generated by the local large VLM from the keyword, description and images only (rights use `local_vlm`), stored as a separate sidecar, never written into `infor.txt`: (1) names in a configured language list (Vietnamese with and without diacritics, English, Chinese, Japanese, Korean, French, Thai) and common spellings; (2) a one-line caption per image; (3) a "not to be confused with" list of existing neighbours (hard negatives). Each field is flagged `generated`, with model, revision, prompt hash and input hash.
- Automatic acceptance, Doc2Query--style: keep a generated name only if it retrieves its own concept at rank 1 among all concepts, collides with no other concept's name, and passes a VLM check against the description. Rejected items are logged; a curator view lists both.
- Risk: LLMs mistranslate culture-specific terms. Generated names are a recall aid for retrieval only; the final VLM sees the user's description, not the generated names. A new projection `semantic_text_v4` forces a rebuild, as v3 did.

### Q4. Multimodal retrieval (prompt text against concept images)

- SigLIP 2 (Apache-2.0, about 1B, multilingual Gemma tokenizer, text length 64, 10% non-English training data): XM3600 text-to-image R@1 46.5 vs 30.9 for SigLIP (L/16) ([arXiv 2502.14786](https://arxiv.org/html/2502.14786), [card](https://huggingface.co/google/siglip2-so400m-patch14-384)); no per-language Vietnamese number in the text; summary.
- jina-clip-v2 lists Vietnamese but is CC BY-NC 4.0 and needs `trust_remote_code` (R3-PIPELINE-SURVEY 7.1); acceptable for the R&D rights class. Qwen3-VL-Embedding shares one text and image space, instruction-aware, with a reranker twin ([paper](https://arxiv.org/pdf/2601.04720)); summary.
- CLIP-family models are weaker on long-tail cultural concepts ([CVPR 2024](https://arxiv.org/pdf/2401.01482), [arXiv 2405.13777](https://arxiv.org/pdf/2405.13777), search); food retrieval was not covered.
- Inferred: an image channel can rescue paraphrases the text lacks ("army sleeve patch"), but it ranks by look-alike, exactly how "áo dài" could match "áo ngũ thân" images. Use it as an extra candidate source (max over a concept's images), never as the decider. Trial `not_run`.

### Q5. Reranking and abstention

- Qwen3-Reranker (Apache-2.0, instruction-aware, score = yes/no probability) on Qwen3-Embedding-0.6B's top 100: MMTEB-R 66.36 (0.6B), 72.74 (4B), 72.94 (8B) vs 58.36 BGE-reranker-v2-m3 and 63.73 jina-multilingual-reranker-v2 ([card](https://huggingface.co/Qwen/Qwen3-Reranker-0.6B), [paper](https://arxiv.org/html/2506.05176v1)); no calibration guidance; summary. The 4B is the efficient size.
- Entity-linking work: bi-encoders and cross-encoders both lose accuracy once "NIL" (no entity) is allowed, bi-encoders more; the baseline is a similarity threshold ([ACL 2023](https://arxiv.org/pdf/2305.15725), [arXiv 2301.13318](https://arxiv.org/pdf/2301.13318), search). A query-dependent mapping of cosine plus a global threshold raised precision at small recall cost ([Rossi et al., arXiv 2408.04887](https://arxiv.org/html/2408.04887v1), search). Listwise LLM reranking matches supervised rerankers with GPT-4-class models ([RankGPT, arXiv 2304.09542](https://arxiv.org/pdf/2304.09542), search); 27B-class results unread.
- **Conclusion (inferred):** never rely on one score. Combine (a) the raw-cosine floor (N059), (b) the reranker yes-probability with a margin over the runner-up, and (c) on L40S/H200 a closed-set VLM choice with an explicit "none applies". The reranker instruction should ask "does the query name this exact concept, not merely a related one?"; the card's near-neighbour list supplies hard negatives. The 8 GB profile has only (a) and (b) (2B VLM fails, N029), so it needs the most testing. Multi-concept prompts: retrieve and rerank per mention, then merge (docs/retrieval.md already requires per-requirement queries).

### Q6. Spelling robustness and the folded FTS

- LLM-based embedders are more typo-robust than encoder-only ones but stay weak on synonym substitution ([arXiv 2604.16576](https://arxiv.org/abs/2604.16576), abstract; no model list or numbers read).
- FTS5 `trigram` supports `remove_diacritics` but matches no query under 3 characters ([sqlite.org/fts5](https://sqlite.org/fts5.html); documented).
- Proposal (inferred): keep `exact_folded_vi_v1` (precise, auditable exact-name hits); add a character-trigram channel over folded text for typos and glued tokens ("landmak81"), with a short-token fallback. At 16 concepts an edit-distance check against names is a cheap alternative. Both are recall channels, not accept rules.

### Q7. Evaluation

Section 5.

## 3. Cost and latency (assumption until measured; weights only)

| Stage | 8 GB profile | L40S / H200 |
|---|---|---|
| Normalise, folded FTS, trigram | CPU, ms | same |
| Query embedding (windows) | 0.6B on CPU (1.2 GB) | 0.6B or 4B (8 GB), under 1 s |
| Query understanding | none (windows) | 27B VLM, one short call |
| Rerank top 5 to 10 per mention | Qwen3-Reranker-0.6B on CPU, seconds | 4B (8 GB), under 1 s |
| Closed-set decision | unavailable | part of the planning call (358/359) |
| Image channel (optional) | skipped | 2 to 4 GB |

Services load on demand and unload when the queue drains; GPU sharing uses the host lease. Target: retrieval under about 10 s of the 1-minute H200 flow (R-261).

## 4. Proposal

**Recommended "recognise, then decide":**

1. **Offline, per concept (large local VLM):** build the concept card (Q3) with the acceptance check and a curator view.
2. **Normalise:** NFC plus a folded copy; keep the original.
3. **Mentions:** L40S/H200: the VLM lists mentions with Vietnamese and English renderings (original kept). 8 GB: model-free windows.
4. **Recall:** dense (Qwen3-Embedding, query instruction), folded FTS, trigram, optional image channel; reciprocal-rank fusion; 5 to 10 candidates per mention.
5. **Precision:** reranker probability and margin, cosine floor, then the existing provenance/rights gates.
6. **Decide (L40S/H200):** the one planning VLM sees candidate cards, descriptions and reference images and may answer "none applies"; drops are logged. 8 GB: step 5 decides, with more `unverified` outcomes instead of guesses.
7. **Nothing found means no reference**, never the best of a bad list. Same path for generation and editing (358/359).

**Alternative B, catalogue in the prompt:** at 16 to about 100 concepts, give the large VLM a compact list (about 1k tokens for 16) and let it name concepts. No embeddings, natural "none". Not on 8 GB, not at scale; best used as an **oracle** for the pipeline's recall ceiling and as an L40S/H200 stop-gap.

**Alternative C, multimodal first:** Qwen3-VL-Embedding-2B (or SigLIP 2) with Qwen3-VL-Reranker as the main path. Fewer parts, but text quality is not better (63.87 vs 64.33), Vietnamese is undocumented, and look-alike risk enters the main path. A trial, not the baseline.

**Rejected:** expansion that replaces the query; fine-tuning (out of scope); ANN (flat scan of 50,000 x 1,024 floats is about 205 MB, R3-PIPELINE-SURVEY 7.2); aliases curated from the 70 prompts (340).

**Code impact (proposal; every value a validated profile entry with an override and a refusal test):**

| Area | Change | Profile values |
|---|---|---|
| `reference_retrieval.py` | widen `fusion_algorithm`; channel list; per-mention queries; `no_concept` result with reasons | fusion id, weights, channels, limits, cosine floor, margin |
| Lexical index | trigram column or table; short-token fallback | form id, minimum length, column weights |
| New query-plan module | windows or VLM mentions; `ConceptQuery{text, language_hint, variants}` | window sizes, max queries, VLM route, deadline |
| Reranker client and scheduler | managed service like embeddings; protocol (HF vs vLLM logprobs) unverified | model, revision, instruction, threshold, margin, top-n |
| `knowledge_enrichment`, `semantic_text_v4` | sidecar with provenance, acceptance check, rebuild-required refusal | language list, max names, acceptance rule, VLM route, rights use |
| Planner contract | candidates carry retrieval evidence; mandatory "none applies" | prompt revision |
| Image channel (trial) | encoder service; max over images | model, revision, weight |

## 5. Evaluation plan (tied to R-261)

**Sets and leakage rules:**

- **Tune set:** scripted queries generated from each description (never from a test prompt) by a different model family than the enrichment model; slices: exact name, paraphrase, translation, no diacritics, typos and glued tokens, multi-concept, English descriptive. Seeds and prompts are stored profile values.
- **Negative set:** things not in the base, near neighbours (áo dài vs áo ngũ thân, from the near-neighbour lists), generic prompts.
- **Sealed test set:** the user's 70 prompts plus any user-written queries, read once after thresholds are frozen; never used to pick models, windows, weights or thresholds. Enrichment records input hashes; the evaluation script asserts no sealed string appears in generated fields beyond what the description already contains.
- **Scale set (later):** same queries against the base plus thousands of distractor concepts (source and licence to be approved).

**Metrics:** recall@1/3/5/10 per language and slice; abstention precision and recall; false concept reaching the VLM and false concept used (separately); per-stage latency; exact binomial bounds as in N059 (about 60 independent negatives to bound a false-accept rate near 5%). Synthetic queries share the description's wording and inflate recall; the paraphrase, translation and typo slices counter it.

**Proposed thresholds (mine, not user-decided):**

| Item | 8 GB | L40S/H200 | Link |
|---|---|---|---|
| Recall@5, clean queries | at least 90% | at least 95% | end-to-end intent >= 70% / >= 90% cannot exceed retrieval recall |
| Recall@5, messy slices | at most 10 points below clean | same | messy-input drop <= 10 points |
| False concept used in a job (negative and near-neighbour sets) | at most 1 | at most 1 | at most one false pass |
| Retrieval latency | reported | at most 10 s | H200 flow <= 1 min |

A shortfall is reported with evidence, never absorbed by lowering a gate.

**Order:** (1) Phase A0 item e on CPU; (2) tune and negative sets; (3) trigram and rank fusion; (4) concept cards; (5) CPU reranker trial; (6) closed-set VLM on L40S/H200; (7) image-channel trial; (8) sealed test, once.

## 6. Risks and not run

- No Vietnamese evidence for any candidate on short entity queries; Phase A0 item e may reorder the choice.
- World-knowledge gap: "Golden Bridge Da Nang" to `cầu vàng` works only if the description or generated names carry it or the embedder knows it. Tell the user rather than add an alias.
- Generated names can be wrong; acceptance filters reduce, not remove, that risk. Sixteen concepts overstate precision. Reranker scales differ per model; thresholds are not portable.
- Not run: no model loaded; all latency and quality figures are assumptions. Per-language Vietnamese results for SigLIP 2, bge-m3, jina-clip-v2, Qwen3-VL-Embedding and Qwen3-Reranker were not found. HyDE, Query2doc, Doc2Query--, Promptagator, RankGPT, NIL and robustness papers were read at abstract or snippet level. vLLM score-endpoint serving of Qwen3-Reranker is unverified. Not researched: late-interaction retrieval beyond bge-m3, learned sparse retrieval, Vietnamese-tuned embedders. No independent review.
