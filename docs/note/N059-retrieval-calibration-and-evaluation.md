# N059: Retrieval threshold calibration, synthetic evaluation set and VLM identity judging for R3 automatic retrieval

- **ID:** N059. **Owner:** delegated researcher (Claude Sonnet 5.5), R3 auto-retrieval branch `r3-auto-retrieval-20261006`. **Created:** 2026-10-06 (every source accessed that day).
- **Status:** research complete, documentation only. No model was loaded or called, nothing was downloaded into the project, no paid API, no `.secrets/` access, no code change. Every claim about our own services' score behaviour is `not_run` (a prediction to be tested in A4). The calibration numbers in section 8 are proposals, not results.
- **Feeds:** work package A4 of [R3_AUTO_RETRIEVAL_DESIGN.md](../../tasks/archive/closed-20261231/R3_AUTO_RETRIEVAL_DESIGN.md) (sections 3.2, 3.4, 3.7, 5, 8), and the A2 knowledge-side threshold. Companion: [N058](N058-editor-reference-prompting.md) (editor prompting).
- **Evidence classes:**
  - `documented`: official card, docs or paper read raw (a `.md` or HTML source fetched to a file and searched, or a local pinned artifact file read);
  - `source-verified`: this repository's code or a pinned artifact file, read at the stated path;
  - `computed`: calculated here with the Python standard library (`.venv` interpreter, `-S -I`, no installs);
  - `summary`: a WebFetch or search result produced by a summarising model. Paraphrase risk; not authoritative. Where a raw read of the same fact exists, the raw read wins;
  - `community`: third-party report;
  - `assumption`: my inference, to be tested. Nothing here is a user requirement; user decisions 155-157 are quoted from the design file only.

## 1. Questions and short answers

| # | Question | Short answer | Class |
|---|---|---|---|
| 1 | How is Qwen3-Embedding-0.6B meant to be used, and does our repo match? | Query side gets a one-sentence English instruction in the documented `Instruct:`/`Query:` format; document side gets none; vectors are L2-normalised and compared by cosine. Our code matches the documented format. The card gives one worked example (relevant about 0.60-0.76, irrelevant about 0.14) and no threshold guidance. Our records are embedded as sorted-key canonical JSON, which is outside the model's documented document style, so the example ranges cannot be transferred. | documented, source-verified, assumption |
| 2 | How to set a threshold from a small labelled set? | Threshold the raw cosine of the top-1 candidate per query, never the fused score. Choose the operating point from the no-match score distribution with an exact binomial bound on the false-accept rate, then place it inside the gap between negatives and positives. About 60 independent no-match queries and 40 independent positive objects is the practical floor. A global threshold with per-category diagnostics. | documented (partly summary), computed, assumption |
| 3 | What do public benchmarks do, and what can we build? | They use a fixed subject set with prompt variants and score with DINO, CLIP-I and, since 2024, a GPT-class VLM judge. DINO and CLIP-I correlate weakly with humans. Section 9 specifies a 48-record, 296-query calibration set plus a 70-case comparison set and a 120-pair identity set, all generated with local models and labelled synthetic. | documented (raw for DreamBench++, summary for the rest), assumption |
| 4 | Can a small VLM judge same instance versus different instance? | Not documented for Qwen3.5-2B. Public evidence says GPT-class judges align with humans only on carefully prompted scoring, smaller judges lose a lot (GPT-4o-mini 67% of human-human consistency against 79-84% for GPT-4o), and open models show position bias. So a VLM-first metric is defensible only after we measure our own judge on labelled same/different pairs (section 11 gives the go/no-go rule and the trigger for adding DINOv2). | documented (raw), summary, assumption |

## 2. Sources and versions

Raw reads were saved to `<worktree>/.tmp/n059/` and searched with PowerShell, then deleted.

- **Qwen3-Embedding-0.6B model card:** `https://huggingface.co/Qwen/Qwen3-Embedding-0.6B/raw/main/README.md` (raw, 17237 bytes, same size as the README in our local snapshot).
- **Pinned local artifact (read, not loaded):** `models/embeddings/qwen3-embedding-0.6b-97b0c614be4d77ee51c0cef4e5f07c00f9eb65b3/` in the main tree: `config_sentence_transformers.json`, `modules.json`, `1_Pooling/config.json`, `tokenizer.json` (post-processor), `tokenizer_config.json`. Revision `97b0c614be4d77ee51c0cef4e5f07c00f9eb65b3`, as in `configs/dev.yaml:1243`.
- **Qwen3 Embedding paper:** arXiv 2506.05176 (summary only; v-final 11 June 2025). Qwen3-Embedding GitHub README (summary).
- **Qwen3.5-2B model card:** `https://huggingface.co/Qwen/Qwen3.5-2B/raw/main/README.md` (raw, 62814 bytes).
- **DreamBench++:** arXiv 2406.16855v2 (9 Mar 2025), HTML fetched raw and searched. **DreamBooth:** arXiv 2208.12242 (HTML, summary of the evaluation section; the raw file was downloaded but not mined for the exact correlation figures, so those stay `summary`). **MLLM-as-a-Judge:** arXiv 2402.04788 (summary).
- **Summary only:** ImagenHub 2310.01596 (abstract-level), Step1X-Edit / GEdit-Bench 2504.17761, OmniGen2 / OmniContext 2506.18871, DreamEdit 2306.12624, I2I-Bench 2512.04660 (abstract-level), BLINK 2404.12390, UniSim-Bench 2412.10594, VQAScore 2404.01291, Vision language models are blind 2407.06581, Relevance Filtering for Embedding-based Retrieval 2408.04887, Bruch et al. 2210.11934, the DINOv2 GitHub README, the llama.cpp server README (`master`, accessed 2026-10-06), SQLite FTS5 page, scikit-learn 1.9.1 and statsmodels 0.15.0 docs.
- **Licences read:** Hugging Face metadata tool for `black-forest-labs/FLUX.2-klein-4B` (`apache-2.0`), `FLUX.2-klein-9B` (`other`, gated), `facebook/dinov2-base` (`apache-2.0`); `Qwen/Qwen-Image-2.1` README frontmatter (raw: `license: other`, `qwen-research`) and its LICENSE (summary).
- **Repository files read:** `src/image_correction/knowledge_production.py` (lines 195-209, 585-610), `knowledge_index.py` (575-610, plus the `input_kind="document"` call at 290), `qwen_embedding_backend.py` (150-155, 270-333, 575-600), `reference_retrieval.py` (319-364, 560-590), `knowledge_contracts.py` (468-478), `configs/dev.yaml` (1231-1249), and design, code map and N058.

## 3. Question 1: Qwen3-Embedding-0.6B

### 3.1 Documented behaviour (raw model card, accessed 2026-10-06)

| Topic | What the card says | Class |
|---|---|---|
| Query instruction | Queries use `Instruct: {task_description}\nQuery:{query}` (a `get_detailed_instruct` helper, no space after `Query:`). Each query "must come with a one-sentence instruction that describes the task". The sentence-transformers config in the pinned snapshot stores the same string as the `query` prompt. | documented |
| Document side | Comment in the card's examples: no need to add an instruction for retrieval documents. The pinned `config_sentence_transformers.json` has `"document": ""`. | documented, source-verified |
| Value of the instruction | Instructions typically give 1% to 5% improvement; not using one on the query side can drop retrieval performance by about the same amount. | documented |
| Instruction language | In multilingual contexts write the instruction in English, because most training instructions were English. | documented |
| Pooling, normalisation, similarity | Last-token pooling (`pooling_mode_lasttoken: true` in the pinned `1_Pooling/config.json`), a `2_Normalize` module in `modules.json`, `similarity_fn_name: cosine`. The Transformers example uses `padding_side='left'` and `F.normalize(embeddings, p=2, dim=1)`, then a dot product. | documented, source-verified |
| EOS token | The pinned `tokenizer.json` post-processor appends `<|endoftext|>` after the text, which is the token last-token pooling reads. | source-verified |
| Dimensions | Embedding dimension up to 1024, user-defined output dimensions 32 to 1024; "MRL Support: Yes" for the 0.6B row. The card gives no quality-versus-dimension numbers and no truncation recipe; the GitHub README (summary) says the truncation method is not detailed. The paper summary did not surface MRL details (unconfirmed). | documented, unconfirmed (recipe) |
| Context | 32K sequence length in the table; the card lists 28 layers for 0.6B. | documented |
| Languages | "100+ languages" including programming languages, with cross-lingual retrieval claimed. No Vietnamese-specific figure and no cross-lingual cosine statistics appear in the card. MTEB multilingual mean for 0.6B is listed as 64.33 (card table, copied from a 2025-05-24 leaderboard snapshot). | documented |
| Typical cosine values | One worked example, short English pairs with the instruction: relevant pairs 0.7646 and 0.6000, irrelevant pairs 0.1414 and 0.1355 (sentence-transformers output; the Transformers and vLLM variants differ in the third digit). The card and the GitHub README state no threshold and no distribution. | documented |

**Reading of the example.** It shows that for short, topical English query/passage pairs the model separates relevant from irrelevant by a wide margin (about 0.6-0.76 against about 0.14). It says nothing about long structured documents, cross-lingual pairs or near-identical siblings, which are our cases. Do not copy any number from it into a profile.

### 3.2 How this repository embeds queries and records (source-verified)

- **Query side.** `knowledge_production.py:201` builds `format_qwen_embedding_query(self._instruction, item)` only when `input_kind == "query"`; the retrieval path at `:596` embeds `request.query` with `input_kind="query"`. The format function (`qwen_embedding_backend.py:583-586`) returns `Instruct: {instruction.strip()}\nQuery:{query}`, which equals the card's format.
- **Document side.** `knowledge_index.py:290` and `knowledge_production.py:1124` embed with `input_kind="document"`, so the text goes in unchanged, as documented.
- **Instruction value.** `configs/dev.yaml:1235`: "Given an image-correction requirement, retrieve applicable authoritative reference evidence." It is one English sentence, configured per profile. It describes requirement-to-evidence retrieval, not keyword-to-reference-record retrieval. It is part of the score identity: changing it changes every cosine.
- **Pooling and normalisation.** `qwen_embedding_backend.py:154` sets `padding_side="left"`; `:589-596` implements last-token pooling for both padding sides; `:304-311` takes the first `dimensions` components and L2-normalises, so vectors are unit length and cosine is a dot product. With `dimensions: 1024` (`dev.yaml:1234`, the native size) the truncation is a no-op. A smaller value would be a prefix truncation plus renormalisation, which changes all cosines and invalidates any threshold.
- **Length.** `max_length_tokens: 8192` in every shipped profile (`dev.yaml:1249`) with `truncation=True`.
- **Score mapping.** The dense score used for ranking is `(cosine + 1) / 2` (code map section 1), so an orthogonal record sits at 0.5. The design already puts the threshold on raw cosine.
- **No logging of scores.** I found no stored cosine distribution for our corpus in `docs/note` (grep for "cosine" returns only N004 and N014, which say cosine is not calibrated confidence).

### 3.3 What canonical JSON as searchable text does to cosine (assumption, not run)

Fact (source-verified): the searchable text is `canonical_json_bytes` of `{domain, asset, applicability, transfer, rights, evidence}` (`knowledge_index.py:594-604`) with `sort_keys=True` (`knowledge_contracts.py:476`). The order in the text is therefore `applicability`, `asset`, `domain`, `evidence`, `rights`, `transfer`.

Predicted effects, all `assumption`:

1. **Compressed range.** Every record shares the same keys and much of the same rights and transfer wording. Record vectors will cluster, and a short query will land in a narrow cosine band against all of them. The card's wide 0.14 to 0.76 spread should not be expected; the usable gap between a true record and an unrelated record may be small.
2. **Tail dominance.** Last-token pooling reads the hidden state at the final token. The final fields are the transfer policy, which is boilerplate, so the document vector may carry more policy than object identity. The display name and aliases sit earlier, inside `asset`.
3. **Truncation.** A record with a long `evidence` join could exceed 8192 tokens and lose its tail, changing which fields are seen. Unlikely for tiny records but unmeasured.
4. **Non-prose tokens.** Ids, hashes and enum names add tokens unrelated to the query.
5. **Cross-lingual penalty.** A Vietnamese query against English JSON is likely to score below an English query for the same object. The card claims cross-lingual ability but gives no number.

**Test (A4, CPU-feasible, 48 records):** embed each record in two forms, A = current canonical JSON, B = a short prose `retrieval_text` (display name, English and Vietnamese aliases, category, facet values, one descriptive sentence, no rights or ids), then compare the separation statistics of section 8 on identical labelled queries. If B separates materially better (the gap `P10 - N95` defined in section 8 widens by at least 0.05 cosine), recommend to A2 that the index embeds a prose retrieval field in addition to, or instead of, the JSON. That is a recommendation about indexing, not something this note decides.

### 3.4 The hybrid fused score cannot carry a threshold (source-verified, computed)

- Lexical score: `{record_id: 1.0 / rank}` over at most `candidate_limit` FTS5 hits (`reference_retrieval.py:586`), query expression `"tok1" OR "tok2" ...` (`:529`), tokenizer `unicode61` (`:228`). It depends on rank only, not on match strength.
- Fused score: `(wL * lex + wD * (cos + 1) / 2) / (wL + wD)` (`:356-358`). With the dev weights 0.45 and 0.55:
  - any record that is the top FTS hit has lexical 1.0, so its fused score is at least `0.45 + 0.55 * 0.5 = 0.725` even at cosine 0 (computed);
  - a query with no FTS hit at all (for example a Vietnamese query against English JSON) has lexical 0 for every record, so the fused score is at most 0.55 (computed, at cosine 1).
- Consequence: a `min_fused_score` below 0.725 does nothing whenever there is a lexical hit, and one above 0.55 rejects every candidate whenever there is none. The same fused number means different things for different queries. This agrees with the literature: the fusion paper (Bruch et al., summary) states that BM25 is unbounded while cosine is bounded, that rank-only fusion (RRF) "disregards the distribution of scores", and that normalisation is needed for consistent fusion.
- Recommendation: keep ranking by the fused score, gate on raw dense cosine only, and treat `min_fused_score` as unusable unless the lexical component is redefined as a bounded, normalised score (A2 decision). Measure a "lexical rescue" diagnostic in A4: positives whose true record has cosine below the threshold but is the top FTS hit.

### 3.5 Vietnamese queries against English records

- **Dense side:** the card claims 100+ languages and cross-lingual retrieval but gives no Vietnamese number (documented gap). Measure it (section 8, step 6).
- **Lexical side (SQLite FTS5 page, summary):** `unicode61` removes diacritics by default (`remove_diacritics=1`), except where one code point carries several diacritics, such as U+1ED9, which only value 2 handles. Vietnamese uses such code points heavily (for example in "chả cá", "phở", "bún", "ộ", "ệ" forms). Our table is created with plain `tokenize='unicode61'` (`reference_retrieval.py:228`), so diacritic folding for Vietnamese is partial. The letter "đ" is not mentioned by the page (unconfirmed). Probe in A4: query `bún đậu`, `bun dau`, `phở`, `pho` against fixtures and record which match.
- **Either way** an English-only record gives a Vietnamese keyword zero lexical hits unless the record carries Vietnamese aliases. Adding Vietnamese aliases to the prose retrieval text (form B above) helps both channels. This is an assumption to test.

### 3.6 Matryoshka and dimension options

Documented: 32 to 1024 are supported. Source-verified: our backend takes a prefix and renormalises. Not documented: how much each prefix loses. For a 400-record corpus the index cost of 1024 dimensions is trivial, so keep `dimensions: 1024` and bind every threshold to the dimension value. Evaluating smaller sizes is out of scope.

## 4. Question 2: threshold calibration with a small labelled set

### 4.1 Methods from the literature and docs

| Method | What it gives | Source and class |
|---|---|---|
| Score-distribution view: histogram top-1 scores for queries that have a true record and queries that have none; the threshold sits between them. | A calibration target that matches the decision "does any acceptable reference exist". | standard IR practice; no single citation; `assumption` for our use |
| Precision-recall operating point: sweep thresholds over observed scores (`precision_recall_curve` returns one threshold per unique score, with ties grouped, and a non-interpolated curve). | A traceable choice of operating point for a stated precision target. | scikit-learn 1.9.1 docs (summary) |
| Exact binomial interval on the false-accept rate: Clopper-Pearson has coverage of at least 1-alpha but is conservative; Wilson is a balanced alternative. | An honest bound with tiny samples. | statsmodels 0.15.0 `proportion_confint` docs (summary) |
| Rule of three: zero errors in n trials bounds the true rate at about 3/n (95%). | Fast sizing. | textbook; recomputed exactly below |
| Raw cosine is not comparable across queries; calibrated, query-dependent scores allow a global threshold. | A warning that a single raw threshold may fail on hard queries, and a reason to calibrate per query type. | Relevance Filtering for Embedding-based Retrieval, arXiv 2408.04887 (summary; trained a "Cosine Adapter" on 700k Walmart queries, far larger than ours) |
| Hybrid fusion: a convex combination of a normalised lexical score and a dense score, with the single weight tuned on a small set (summary: converges with under 5% of the training data). RRF discards score magnitude. | Support for tuning one parameter on few queries; support for not thresholding rank-only scores. | Bruch, Gai, Ingber, arXiv 2210.11934 (summary) |
| Optimal thresholds vary by language and task. | Reason to report Vietnamese and English separately. | arXiv 2601.04395 (summary; it concerns relevance-label thresholds in training, so only weakly related) |

Honest limit: I found no source that gives a sample-size rule for dense-retrieval cutoffs with a few hundred labelled queries. The sizing in 4.2 is statistics applied to our decision, not a published retrieval recipe.

### 4.2 How many labelled items (computed, stdlib, one-sided 95% Clopper-Pearson)

The decision unit is a query (its top-1 candidate), not a (query, record) pair. A pair count such as 14,000 overstates information: pairs of one query are correlated and nearly all are easy negatives.

Upper bound on the true false-accept rate (FAR) after observing x false accepts among n independent no-match queries:

| n | x=0 | x=1 | x=2 | x=3 |
|---|---|---|---|---|
| 29 | 9.8% | 15.3% | 20.2% | 24.6% |
| 40 | 7.2% | 11.3% | 14.9% | 18.3% |
| 59 | 5.0% | 7.8% | 10.3% | 12.6% |
| 80 | 3.7% | 5.8% | 7.7% | 9.4% |
| 100 | 3.0% | 4.7% | 6.2% | 7.6% |
| 120 | 2.5% | 3.9% | 5.2% | 6.3% |

Lower bound on recall after m misses among n independent positive objects (95%, one-sided):

| n | m=0 | m=1 | m=3 | m=5 |
|---|---|---|---|---|
| 30 | 0.905 | 0.851 | 0.761 | 0.681 |
| 48 | 0.939 | 0.905 | 0.846 | 0.793 |
| 60 | 0.951 | 0.923 | 0.876 | 0.833 |
| 96 | 0.969 | 0.952 | 0.921 | 0.894 |

Reading: to claim FAR at most 5% with zero observed false accepts you need at least 59 independent no-match queries; for at most 10%, 29. Positives are limited by objects, not phrasings: four phrasings of one object are one cluster. About 40-48 positive objects bound recall near 0.85-0.9 with one to three misses. This sizing is why section 9 asks for 80 no-match queries and 48 positive objects.

### 4.3 Hybrid fused score

Use raw dense cosine as the gate (3.4). Keep the fused score only to rank accepted candidates. If A2 later wants a fused gate, first replace the lexical term by a bounded, normalised score and calibrate it as its own parameter (Bruch et al. argue one tuned weight is enough). Calibrate the lexical-versus-dense weight separately from the threshold: weights on ranking quality (recall at k), threshold on false accepts.

### 4.4 Global versus per-category thresholds

Evidence is thin. Query-dependent calibration helps at web scale (arXiv 2408.04887, summary), but our sample is tiny. Recommendation, all `assumption`:

- Fit **one global threshold**. A per-category parameter on 5 categories with 6 to 20 no-match queries each has a wide bound; per-category fitting would mostly fit noise.
- Report FAR and recall **per category and per language** at the global threshold. Allow a category offset only when both hold: at least 20 no-match queries and at least 8 objects in that category, and its FAR at the global threshold is above 0.15 as a point estimate. The offset is then fitted with the same procedure inside that category, bounded to the interval spanned by the global threshold and the category's own operating point (shrinkage toward the global value).
- Prefer a data fix over a threshold per language (Vietnamese aliases, 3.5).

## 5. Question 3: what public benchmarks do

### 5.1 Benchmarks and metrics

| Benchmark | Case types and scale | Metrics | Known pitfalls | Class |
|---|---|---|---|---|
| DreamBooth / DreamBench (2208.12242) | 30 subjects (21 objects, 9 live subjects), 25 prompts (recontextualisation, property modification, accessorisation), 4 images per pair (3,000 images). | DINO and CLIP-I (average pairwise cosine between subject-image and generated-image embeddings), CLIP-T for the prompt. DINO is preferred because self-supervised features separate same-class subjects; human study of 72 users gave DINO a 0.32 and CLIP-I a 0.27 Pearson correlation with preference. | Small and mostly easy subjects; weak metric-human correlation. | summary |
| DreamBench++ (2406.16855v2, ICLR 2025) | 150 images, 1,350 prompts (9 per image: 4 photorealistic, 3 non-photorealistic, 2 imaginative), objects, living subjects and styles. | GPT-4o scoring on integer 0 to 4 for concept preservation and for prompt following, with an internal-thinking step, a plan, scoring criteria and score anchors. Reported agreement ratio with humans relative to human-human consistency: 83.31% concept preservation, 98.17% prompt following in the main table, against 50.72% for DINO and 60.98% for CLIP-I. (The page text also states 98.71% and 79.64/93.18 in other places; the paper is internally inconsistent, so treat the ratios as indicative.) | DINO "tends to yield high scores" for images that keep overall shape but not colour, texture or facial features (summary of the paper's discussion; the full sentence was not matched verbatim). Human preservation is the hardest category: per-category scores listed as animal 0.751, style 0.718, object 0.543, human 0.311 (summary). The authors state results depend on MLLM progress and carefully designed system prompts (raw, appendix D). | documented (raw for the numbers above), summary for the quotes |
| ImagenHub (2310.01596) | Seven conditional generation tasks including subject-driven generation and text-guided editing; human ratings for Semantic Consistency and Perceptual Quality (Krippendorff alpha above 0.4 on 76% of models). | Human first; automatic metrics compared. | Existing automatic metrics have Spearman correlation at most 0.2 with humans except for subject-driven generation. Inconsistent datasets and protocols across papers. | summary (abstract level) |
| GEdit-Bench (Step1X-Edit, 2504.17761) | 606 test cases, 11 editing categories, English and Chinese instructions, collected from more than 1K real user requests; an intersection subset (434) is used because proprietary models sometimes refuse. | Two VLM judges (summary names GPT-4o and Qwen2.5-VL-72B; unconfirmed against the paper), 0 to 10 for Semantic Consistency and Perceptual Quality, plus an overall score. | Not a reference-guided benchmark; no multi-image subject tasks. | summary |
| OmniContext (OmniGen2, 2506.18871) | Single, multiple and scene context categories over character and object; 50 examples per subtask. | GPT-4.1 judge giving Prompt Following and Subject Consistency, 0 to 10, overall as geometric mean. | Samples from personal, open-source, anime and AI-generated images; prompts written by GPT-4o. | summary |
| DreamEditBench (DreamEdit, 2306.12624) | 22 subject types, 440 source images at several difficulty levels, subject replacement and subject addition. | DINO and CLIP plus human evaluation. | Failure rate rises sharply when source and target subjects differ a lot; added subjects show blending artefacts. | summary |
| I2I-Bench (2512.04660) | 10 task categories, single-image and multi-image editing, 30 evaluation dimensions. | Hybrid: specialised tools plus large multimodal models; alignment with human preference claimed. | Only the abstract was read. | summary (abstract level) |

Cross-benchmark pattern: embedding-similarity metrics (CLIP-I, DINO) are the old default and correlate weakly with humans; VLM judges with explicit criteria are the current default and beat them on subject fidelity; human study remains the reference. None of these benchmarks targets "the VLM must decide whether the edited object matches the curated reference", and none contains Vietnamese-context objects.

### 5.2 Pitfalls to design against

1. **Metric blindness.** DINO and CLIP-I score overall shape and colour; they reward a plausible same-class object (DreamBench++, ImagenHub). Uniform variants differ in insignia, colour and trim, which they under-weight. Do not use either as the only identity gate.
2. **Judge blindness on small models.** See section 6.
3. **Generator refusals and instruction failure** make results incomparable across systems (GEdit-Bench uses an intersection subset). Count refusals and failures as their own outcome, not as silent drops.
4. **Prompt-written benchmarks.** OmniContext prompts are model-generated; our prompts should be human-written Vietnamese and English fixtures.
5. **Rater noise.** DreamBench++ used 7 raters per instance and still reports human-human concept-preservation consistency of about 0.59-0.75. Do not expect a label noise floor below that for fine identity judgements. Use two independent labellers on the synthetic set and a stricter construction-based label where possible (section 9).
6. **Leakage.** The same object must not appear in calibration and confirmation splits.

## 6. Question 4: VLM-as-judge for object identity versus a reference

### 6.1 What is documented

- **Qwen3.5-2B (raw model card).** Licence `apache-2.0`; 2B parameters; 262,144 native context; non-thinking by default; the VL benchmark groups listed are STEM and puzzle, general VQA, text recognition and documents, spatial intelligence, video, visual agent and medical VQA. **No multi-image, instance-level, same-or-different or identity benchmark appears for the 2B model.** The card also says the 2B model is more prone to thinking loops in thinking mode. So the claim "Qwen3.5-2B can judge same instance" has no documented support; it needs our own measurement. (documented)
- **Judge strength matters a lot (DreamBench++, raw Table 7).** Human-MLLM consistency ratio on concept preservation across seven generators: GPT-4o 2024-05-13 79.47%, GPT-4o 2024-08-06 84.23%, Claude-3.5-Sonnet 74.00%, GPT-4o-mini 67.22%, Gemini-1.5-Pro 63.04%. A mini-class judge is about 12-17 points lower in ratio than the best, and is much worse on individual systems (for example column values 0.238 and 0.289 against 0.427 and 0.502 for the larger model on the two IP-Adapter systems). A 2B open model was not tested. (documented, raw; extrapolation to 2B is an assumption)
- **Explicit criteria are the largest prompt lever (DreamBench++, raw Table 3).** Removing the scoring criteria lowered concept-preservation alpha by 0.093 to 0.227 across seven systems; removing internal thinking cost at most 0.045; removing the scoring range cost under 0.04. (documented, raw)
- **Multi-step reasoning does not reliably help judging, pairwise beats absolute scoring, open judges show position bias (MLLM-as-a-Judge, 2402.04788, summary).** GPT-4V reached about 79.3% human agreement in pair comparison versus about 70% in scoring; open models (LLaVA, CogVLM, Qwen-VL) were notably lower; LLaVA and CogVLM showed position bias; both closed models showed verbosity bias; extended reasoning chains did not raise agreement. These tasks rated response quality, not object identity, so they transfer only as general judge behaviour. (summary)
- **Fine-grained perception is a known weakness.** Vision language models are blind (2407.06581, summary): GPT-4o and Gemini 1.5 Pro averaged 58% on seven elementary perception tasks, including overlap and counting. BLINK (2404.12390, summary): 14 perception tasks, human 95.7% versus GPT-4V 51.3%, GPT-4o 59.0% and LLaVA-v1.6-34B 45.1%, random 38.1%; worst on pixel-level and crop-level tasks such as semantic correspondence; visual similarity is a task where GPT-4V did much better than Gemini Pro. UniSim-Bench (2412.10594, summary): general VLMs trail specialised perceptual metrics on individual similarity tasks. (summary)
- **Yes-probability as a score (VQAScore, 2404.01291, summary).** The probability of "Yes" to a simple question is a better alignment score than CLIPScore for compositional prompts. Our endpoint is an OpenAI-compatible llama.cpp server; the llama.cpp README (summary) documents token probabilities (`n_probs`) for `/completion` but does not clearly document `logprobs` on `/v1/chat/completions` or multi-image messages. `logprobs` appears nowhere in `src/image_correction` (grep). Whether we can read the probability of the verdict token through our managed endpoint is **unconfirmed**.

### 6.2 Prompting practices supported by the evidence

1. **Give explicit criteria** (shape, colour, texture, insignia or distinguishing marks, count of key parts) and a small anchored scale. Strongest documented effect (DreamBench++).
2. **Ask for an attribute checklist, then a verdict**, not a bare same-or-different. The checklist is also our audit trail. Criteria beat free-form reasoning in the ablation. (documented for criteria; the checklist-then-verdict ordering is an assumption)
3. **Keep the 2B model in non-thinking mode** with a short structured JSON answer, as the card's own default (documented). Mini-class judges gain little from long chains and the card warns about loops.
4. **Judge pairwise against the reference with both orders.** Present reference then candidate and candidate then reference, and accept only consistent verdicts; report inconsistency as `uncertain`. (position bias documented for open judges, summary; the double-order rule is an assumption)
5. **Show cropped, same-scale views.** Crop the edited object (mask bounding box plus margin) next to the reference crop; whole-scene inputs dilute small details (BLINK crop-level weakness, "bias against small visual details" in search results, `community`). Our N058 already prefers plain-background object crops in the knowledge base.
6. **Use a three-way output**: `same`, `different`, `uncertain`, and treat `uncertain` as NEEDS_REVIEW, never PASSED, matching design 3.7.
7. **If probabilities are available** (6.1), calibrate a threshold on the verdict-token probability with the same procedure as section 8; otherwise use the discrete three-way verdict and report its confusion matrix.

### 6.3 Known failure modes to test on our judge

- **Same-category bias:** says "same" for any uniform of the right branch (the DINO failure mode appears in VLMs too; `assumption`).
- **Acquiescence (yes bias)**, particularly with leading wording such as "does this match".
- **Position bias** between the two images.
- **Background and context leakage:** scores scene similarity, not object identity (reference bleeding is community-reported in N058).
- **Resolution loss** with two or more images on the 8 GB profile (visual token budget); not measured.
- **Instability** across repeated calls at nonzero temperature (MLLM-as-a-Judge, summary): fix temperature low and report repeat consistency.
- **Language drift:** Vietnamese prompt text inside the judge prompt; keep the judge instruction in English and pass any Vietnamese label only as data (repository language rule).

### 6.4 Why VLM-first (decision 157) is defensible, and when to add DINOv2

Defensible because: the existing audit already uses the VLM; a VLM can weigh named distinguishing marks that DINO and CLIP-I under-weight; and no extra model or download is needed. It is only defensible **conditionally**: no document measures a 2B judge on same-instance tasks. The measured gate is in section 11.

DINOv2 facts (for the later decision): `facebook/dinov2-base` is `apache-2.0` on the Hub (hub tool); the GitHub README (summary) gives Apache 2.0 for code and weights, backbones ViT-S/B/L/g at 21M, 86M, 300M and 1,100M parameters, lists no instance-retrieval benchmark (so instance fidelity is a claim from DreamBooth's self-supervision argument and from `community` use, not from that README), and says models load through PyTorch Hub (the Hub model page nevertheless shows a `transformers` library tag; both exist). Adding it needs a separate model download approval and profile; this note does not recommend downloading it now.

## 7. Cross-cutting design implications (for A2 and A4)

1. Bind the threshold to a **score identity**: embedding model id and revision, dimensions, instruction string, searchable-text format version (A or B), tokenizer settings and snapshot id. Any change invalidates the calibration.
2. Gate on raw cosine of the candidate; rank by fused score; do not threshold fused (3.4).
3. Record per candidate: raw cosine, lexical rank, fused score, gate results, and the decision. Needed to re-run calibration without re-embedding.
4. Calibrate on both text forms A and B before committing to an indexing change.
5. Treat `uncertain` identity verdicts as review, not pass (design 3.7).

## 8. Concrete calibration procedure (proposal, not run)

All numeric defaults in this section are proposals (`assumption`) except the binomial bounds (`computed`). Constants such as the 0.05 gap and the 0.6 placement are starting values to be revised by the bootstrap in step 7, and each ends up in a calibration manifest, not in source.

**Inputs.** The synthetic KB of section 9.1 (48 records, text forms A and B), the 296 labelled queries of section 9.2, the real embedding service at the pinned revision and `dimensions: 1024`, the instruction currently in the profile plus one candidate instruction (a keyword-to-reference-record sentence). The A/B grid is 2 text forms x 2 instructions = 4 runs. Embedding 48 documents and 296 queries is a small CPU or GPU job; no run is requested by this note.

**Step 1: embed and store.** Embed documents without an instruction and queries with it, through the production code path (not a re-implementation), and store the full raw cosine matrix, the FTS5 rank list per query, and the fused score. Hash the matrix and bind it to the score identity.

**Step 2: labels.**
- Query-level: `has_match` (with the set of acceptable record ids) or `no_match`.
- Pair-level: `match`, `near_miss` (sibling that differs in a stated facet or variant) or `unrelated`.
- A `near_miss` is handled by the identity and facet gates in the product, so it is **excluded from the threshold fit** and reported separately. The threshold answers "does any acceptable record exist".

**Step 3: statistics per query.** `s1` = top-1 raw cosine over all records; `s_true` = highest cosine among acceptable records; `s_near` = highest cosine among near-miss records.

**Step 4: split.** Split by **object** (cluster), stratified by category, 75/25: a calibration set C (36 objects, 56 no-match queries) and a confirmation set H (12 objects, 24 no-match queries). All phrasings of one object stay on one side. H is touched once, after the rule is frozen.

**Step 5: operating point on C.**
- `N95` = 95th percentile of `s1` over no-match queries in C. `P10` = 10th percentile of `s_true` over positives in C. `gap = P10 - N95`.
- **Margin rule.**
  - If `gap >= 0.05`: `t = N95 + 0.6 * gap` (closer to the positives, because a wrong reference costs more than a missed one: a missed keyword degrades to the text-only path, design 1.4).
  - If `0 <= gap < 0.05` or negative: no clean gap. Take the lowest observed score `t` whose Clopper-Pearson one-sided 95% upper bound on FAR over C's no-match queries is at most 0.10. Declare **weak separation**, state the recall at that `t`, and make the VLM audit the decisive gate. If recall at that `t` is below 0.5, report that threshold retrieval is not useful with this score identity and stop (choose text form B, another instruction, or an index change).
- Bound check: with 56 no-match queries in C, zero false accepts bound FAR at about 5.3% (interpolated between 7.2% at n=40 and 5.0% at n=59 in the table of 4.2); the full 80 bound 3.7% (computed).

**Step 6: language and category diagnostics (reporting, not fitting).** For the same objects, mean and spread of `s_true` for English phrasings versus Vietnamese phrasings with and without diacritics; per-category recall and FAR at `t` with exact intervals; lexical-rescue count (3.4). If Vietnamese `s_true` is lower than English by at least 0.05 on average, apply the data fix first (aliases) and recompute; do not add a language offset unless the fix fails and A2 approves a per-language parameter.

**Step 7: stability.** Cluster bootstrap over objects and no-match queries (B = 2000), recompute `t` each time, and report the median, the 5th to 95th percentile and the standard deviation. Require standard deviation at most 0.02 cosine; otherwise the set is too small or the separation too weak, so collect more queries before trusting `t`. Add a leave-one-category-out check: refit without a category, apply to it, and require FAR at most 0.15 on that category (point estimate).

**Step 8: confirmation on H (once).** With `t` frozen, report FAR (no-match, n = 24) and recall (12 objects), with exact intervals. n = 24 is a sanity check, not a bound (0 of 24 only bounds FAR at 11.7%, computed by the same formula). Accept if FAR is at most 0.10 as a point estimate and recall at least 0.75; otherwise return to step 5 with a changed score identity.

**Step 9: record.** Write `min_dense_cosine` and its score identity, the confusion tables, the bootstrap output, the matrix hash and the date into a calibration note and the profile's comment. When the real 400 records arrive, rerun steps 1 to 8 on a real labelled sample; the synthetic threshold is provisional.

**Pair counts.** 296 queries x 48 records = 14,208 labelled pairs per run, derived from only 80 independent no-match decisions and 48 independent positive objects. Minimum independent items for a usable bound are given in 4.2: at least 59 no-match queries and about 40 positive objects.

**What is not in the procedure.** No pairwise-pair F1 optimisation across all pairs (dominated by easy negatives), no ROC AUC as the selection criterion (it ignores the operating point), no per-pair threshold on the fused score.

### 8.1 Decision 566: the VL-2B dense gate (measured on the v2 frozen run, 2026-11-05; user-chosen value; shortfall recorded)

Evidence class: `computed` (frozen run `runs/retrieval-eval/vl-embed/20261105-vl-embed-2`, production hybrid scorer, saved vectors, CPU recompute; details in [R3-vl-embedding-image-channel.md](R3-vl-embedding-image-channel.md)). The rule of step 5 (smallest 4-decimal value above every fit-negative top-1 raw cosine, judged on the confirm negatives with a one-sided Clopper-Pearson bound, target 0.10) gives, per arm:

| Arm (1024) | Rule gate | Confirm false accepts (n = 64) | One-sided 95% upper bound | Target 0.10 |
|---|---|---|---|---|
| A0 Qwen3-Embedding-0.6B | 0.4228 | 4 | 0.137 | not met |
| A1 Qwen3-VL-Embedding-2B | 0.4242 | 11 | 0.268 | not met |

The user (decision 566, option A) chose `auto_bundle.min_dense_cosine` = **0.42** for the VL-2B text channel at 1024 dimensions, in the 13 committed profiles that carry that engine (the image channel stays off). At 0.42 on the same run: fit false accepts 1/32, confirm false accepts 11/64 (upper bound 0.268, unchanged), no-match 4/49, near-miss 7/15, correct positives kept 497/712 = 0.698 (0.695 at 0.4242). The value lives only in the profiles (a required key; no source default or constant); the gate is bound to the embedding identity by the threshold digest.

**Recorded shortfall:** the false-accept upper bound 0.268 is above the 0.10 target at the gate, so this gate is **not** a passing result and must never be presented as one. It is a user-chosen working value; the GPU round remeasures it on the pre-registered set (R-261). A different number is a profile edit plus the digest re-pin listed in `tasks/archive/closed-20261231/R3_VL_EMBED_TASK.md`.

## 9. Synthetic evaluation set specification (proposal)

All images below are **synthetic test data**. Every image, record and case carries `synthetic_test_data: true` in its manifest, the generator and revision, the prompt, the seed and the sha256. None may be presented as an authentic photograph, an authentic insignia or an official reference. No real person or real brand is a target; keep generated faces incidental, avoid readable text and real unit emblems, and keep the set out of the repository (project-local ignored path, as for other evidence).

### 9.1 Generators and rights

- **FLUX.2 Klein 4B** (`black-forest-labs/FLUX.2-klein-4B`, Hub licence metadata `apache-2.0`; the 9B variant is `other` and gated, so it is not used here). Our dev profile already uses the 4B (`configs/dev.yaml:239, 249`).
- **Qwen-Image-2.1** (`license: other`, `qwen-research`; the LICENSE summary says non-commercial, research or evaluation purposes only, does not address output ownership, and requires "Built with Qwen" attribution if outputs train a distributed model). Using its outputs as private evaluation fixtures is within the stated non-commercial scope; do not redistribute the images or use them to train a distributed model. Read the full LICENSE before any wider use (unconfirmed beyond the summary).
- Rights status for the knowledge-store records: curate them under a test curator identity with synthetic-only provenance, as design section 5 already says. Real data replaces them later.
- Note: our "rights are clean" statement covers the generators' licences as read above; it is not legal advice.

### 9.2 Reference library and calibration queries

**Categories and records (48 records).** Each record has an English display name, a Vietnamese alias, category, facet values (for example organisation, role, season, branch) and 1 canonical reference image (24 records get a second view). Canonical images are object-only, centred, plain background, no text. Uniform records show the garment on a faceless mannequin or flat-lay, so identity is garment identity, not a person.

| Category | Records | Contents (each item defined by a written specification; synthetic variants, not authentic uniforms or landmarks) | Sibling structure |
|---|---|---|---|
| Uniforms | 12 | 4 police-style, 4 army-style, 4 navy-style, specified by colour, trim, cap and season | 2 sibling pairs per branch: same branch, different season or trim |
| Hanoi landmarks | 10 | Hồ Gươm and Turtle Tower view, Temple of Literature gate, One Pillar Pagoda, Long Biên Bridge, Hanoi Flag Tower, St Joseph's Cathedral, Opera House, Thăng Long gate, and two further | 2 pairs at different angles or lighting are *not* siblings (same instance); siblings are two different landmarks of similar style |
| Foods | 12 | phở bò, phở gà, bún chả, bún bò Huế, bánh mì, chả cá, cà phê trứng, bún đậu mắm tôm, cơm tấm, bánh cuốn, gỏi cuốn, xôi | siblings: phở bò vs phở gà, bún chả vs bún bò Huế |
| Cultural items | 6 | nón lá, áo dài (two colours), cyclo, đèn lồng, mâm ngũ quả | colour variants |
| Generic control | 8 | English-context objects (helmet, bicycle, handbag, mug, lamp, chair, umbrella, watch) | colour or model variants |

Vietnamese names are written with full diacritics as verbatim multilingual fixtures. English is the project language for everything else (repository language rule).

**Queries (296).**

| Type | Count | Definition |
|---|---|---|
| Positive | 192 | 48 objects x 4 phrasings: (a) English keyword only, (b) English keyword plus attributes ("Vietnamese traffic police summer uniform"), (c) Vietnamese with diacritics, (d) Vietnamese without diacritics. Each has one acceptable record |
| Near-miss | 24 | the query states a facet that contradicts the only available record (for example a winter uniform when only summer exists); label `no_acceptable` for the gate path, reported separately from threshold fit |
| No-match | 80 | 64 in-domain concepts absent from the KB (12 to 14 per category, for example a different landmark, a dish not in the KB, a branch not present) and 16 out-of-domain concepts (animals, vehicles). Written half in English, half in Vietnamese |
| Total | 296 | |

Phrasings (c) and (d) of an object are a cluster with (a) and (b). Split by object as in section 8.

### 9.3 Identity-judge set (the VLM same-versus-different test)

120 labelled image pairs, built from the library and new renders, balanced by category (24 per category):

- **60 same-instance pairs:** two different renders of the same specified object (different view, lighting or background), made by conditioning the second render on the first with FLUX.2 Klein multi-reference editing, and checked by two labellers.
- **30 hard different pairs:** siblings from 9.2 (different season, trim, dish, landmark of similar style).
- **30 easy different pairs:** different category or clearly different object.
- Each pair stored in both orders (240 judged items), with a crop variant (object crop) and a scene variant (object inside a scene).

This set exists to qualify the judge before it gates edits (section 11). With 60 same and 60 different it bounds true-positive and true-negative rates to roughly the intervals in 4.2 (about 5-8% half-width at moderate error rates).

### 9.4 Comparison-flow case set (70 cases)

Case types follow design section 5. The prompts are fixtures in English and Vietnamese (half each), written by a person, not generated.

| Case | Name | Count | Construction (ground truth by construction) | Expected behaviour |
|---|---|---|---|---|
| 1 | Object already matches | 12 | Render the scene by editing with the record's reference as the condition, so the same instance appears; two labellers confirm | `on_vlm_mismatch`: no reference edit; `always`: reference edit runs |
| 2 | Object wrong | 16 | Render the scene with a hard sibling (10) or an easy wrong instance (6) of the same category | both modes edit toward the reference; the judge should call mismatch |
| 3 | Object absent | 12 | Render the scene without the object, then author the original prompt that includes it | audit says absent; reference add through placement logic |
| 4 | Keyword with no match | 10 | The prompt names a concept absent from the KB (from the no-match query list) | no reference edit and no mention as reference; other violations are still corrected text-only |
| 5 | Over-cap | 8 | A prompt with 3 to 4 keywords that each have a record; run with `total_reference_limit` 2 and again with a larger limit on the server profile | deterministic allocation, `dropped_by_cap` recorded, at least 1 per kept keyword |
| 6 | Mixed text-only plus reference | 12 | One reference keyword wrong plus one non-reference violation (count, colour or an absent small object) | reference edit for the keyword, text-only edit for the other |
| | Total | 70 | | |

Stratify cases 1 to 3 across the 5 categories (at least 2 per category per type). Each case has a manifest: id, type, category, prompt (verbatim language), keywords with expected record id or none, expected audit verdict per keyword, expected action per trigger mode, source and reference hashes, generator, revision, seed, labeller ids, and the label method (`construction` plus `two_labellers`).

**Tiering.** Dev (8 GB, one worker): 30-case subset (5 per type); server: all 70. Stronger-model verification, if any, is labelled replay evidence naming the simulating model (repository rule).

**Rendering budget and risks.** About 48 + 24 reference renders, 120 identity renders and 70 scene renders, each possibly retried; this note does not measure time and makes no claim about it. Generators will not reproduce real insignia or landmarks exactly, so "identity" means identity to the synthetic reference, never real-world authenticity. That is enough for testing retrieval, routing and the judge.

## 10. Comparison-flow metrics (proposal)

The harness runs the same cases and the same seeds in `on_vlm_mismatch` and `always`, a paired design.

**Retrieval (per keyword, from the calibration set and per-case logs):**
- recall at the threshold (acceptable record accepted), FAR on no-match keywords, near-miss acceptance before and after the identity and facet gates, with exact intervals;
- candidates dropped by threshold, by gate, by cap (counts, never silent);
- Vietnamese versus English gap in `s_true`.

**Audit (VLM, Qwen3.5-2B first):** a 3 x 3 confusion matrix of the judge's `matches/mismatch/absent` against construction truth, per case type, plus the `uncertain` rate and order-swap consistency.

**Edit outcome per case and mode:**
- target requirement pass (VLM visual verifier; the repository's existing result gate);
- **reference identity** (VLM verdict of edited object versus its reference; the DINOv2 score is `not_run` until decision);
- **no-op correctness** on case 1: fraction of case-1 runs with zero reference edits (expected near 1.0 for `on_vlm_mismatch`, 0 for `always`), and **false-edit damage**: in `always`, fraction of case-1 runs whose identity or preservation worsens after the edit;
- **wrong-reference rate**: edits that applied a reference whose record was a near-miss or false accept;
- preservation class and the R3-P bounded-drift outcome per run;
- editor calls, VLM calls (against `max_extra_vlm_calls`), wall time and refusals or failures counted as outcomes.

**Statistics:** report per-case-type counts and exact (Clopper-Pearson) intervals for proportions; compare modes on paired binary outcomes with an exact McNemar test (discordant pairs) and a paired bootstrap over cases for rate differences; report effect sizes, not a single p-value; no claim from a type with fewer than 8 cases beyond "observed". Cost (calls, time) reported as paired medians with ranges.

**Decision rule the harness should support (proposal):** prefer `on_vlm_mismatch` as default unless it misses at least as many true mismatches as it saves unnecessary edits, judged on cases 2, 3 and 6 for missed corrections and on case 1 for needless or damaging edits. Both counts are reported as confusion tables so the user can choose.

## 11. Judge qualification and the DINOv2 trigger (proposal)

Run the 240 judged items of 9.3 through the Qwen3.5-2B verifier prompt (section 6.2) in both orders.

| Measure | Proposed gate | Meaning |
|---|---|---|
| Same-instance TPR (consistent in both orders) | at least 0.80, lower bound reported | the judge accepts true matches |
| Hard-sibling true-negative rate | at least 0.70 | the judge rejects near-identical wrong instances |
| Easy-different true-negative rate | at least 0.90 | basic sanity |
| Order-swap inconsistency | at most 10% of items | position bias under control |
| `uncertain` rate | reported; above 30% means the prompt or inputs need work | |

- If all gates pass, VLM-first identity stands for the comparison flow, with the reported intervals as the stated uncertainty.
- If the hard-sibling TNR is below 0.70 while the other gates pass, the judge cannot separate close variants; recommend adding an image-embedding identity metric (DINOv2) as a separate, decided service, and run it offline on the same 240 items first to measure its added value.
- If TPR or easy TNR fails, change the inputs (crops, resolution, criteria) before concluding the model is unfit; if still failing, the VLM identity check cannot gate PASSED, and the verifier returns NEEDS_REVIEW for every reference edit.

All thresholds in this table are starting values (`assumption`), selected only to make the decision explicit.

## 12. Open risks

1. **Synthetic-to-real shift.** Generated uniforms and landmarks may be easier or harder than curated real photographs; the calibrated threshold is provisional until the real 400 records arrive.
2. **Canonical JSON text.** The predicted compressed cosine range may leave no usable gap with form A; this is the main structural risk and drives the A/B in 3.3.
3. **Vietnamese handling.** Cross-lingual cosine and FTS5 diacritic folding for Vietnamese are both unmeasured, and the SQLite note flags that multi-diacritic code points (common in Vietnamese) survive the default setting.
4. **Judge capability at 2B.** No documented same-instance evidence; hard siblings may defeat it. A failed gate delays VLM-first identity (decision 157), it does not break the design (NEEDS_REVIEW path).
5. **Probability access.** Reading the verdict-token probability through the managed llama.cpp endpoint is unconfirmed; without it the judge has only discrete outputs.
6. **Label noise and construction error.** Rendered "same instance" pairs may differ in details; two labellers, a construction log and spot audits are needed. Human-human consistency in DreamBench++ concept preservation is only about 0.59-0.75 (raw Table 3).
7. **Over-fitting one parameter to a small set.** Mitigated by the cluster bootstrap and the confirmation set, not removed.
8. **Licence scope.** Qwen-Image-2.1 outputs fall under a non-commercial research licence; the full LICENSE was only read through a summary. Keep outputs private and unredistributed.
9. **Sensitive imagery.** Synthetic uniform and landmark renders could resemble official materials; keep them private, labelled, without readable emblems, and never use them outside testing.
10. **Benchmark claim drift.** Several benchmark facts here are summary-fetch only; DreamBench++ numbers are raw but internally inconsistent in the paper text (98.17% against 98.71%). Re-read raw before quoting externally.
11. **Cost of A/B.** The 4-run embedding grid is small, but the 70-case comparison and 240 judged items need GPU time under separate approval (design section 5, A5).

## 13. Not run (explicit)

- No embedding, VLM, editor or judge model was loaded or called; no cosine distribution of our corpus exists yet.
- No FTS5 probe with Vietnamese tokens; no `logprobs` probe against llama.cpp.
- No raw read of the arXiv papers other than DreamBench++ (HTML) and the DreamBooth, MLLM-as-a-Judge HTML files, which were downloaded but only the DreamBench++ file was searched for numbers.
- No raw read of the Qwen3 Embedding paper or the Qwen-Image-2.1 LICENSE (summary only).
- No independent review of this note.

## 14. Sources (accessed 2026-10-06)

- Qwen3-Embedding-0.6B model card, raw: https://huggingface.co/Qwen/Qwen3-Embedding-0.6B/raw/main/README.md
- Qwen3 Embedding paper (summary): https://arxiv.org/abs/2506.05176 ; repository README (summary): https://github.com/QwenLM/Qwen3-Embedding
- Qwen3.5-2B model card, raw: https://huggingface.co/Qwen/Qwen3.5-2B/raw/main/README.md
- Qwen-Image-2.1 README, raw: https://huggingface.co/Qwen/Qwen-Image-2.1/raw/main/README.md ; LICENSE (summary): https://huggingface.co/Qwen/Qwen-Image-2.1/raw/main/LICENSE
- FLUX.2 klein 4B and 9B, DINOv2 base: Hugging Face model metadata (hub tool). DINOv2 README (summary): https://github.com/facebookresearch/dinov2
- DreamBench++: https://arxiv.org/abs/2406.16855 (HTML read raw: https://arxiv.org/html/2406.16855)
- DreamBooth: https://arxiv.org/abs/2208.12242 (summary of the HTML)
- ImagenHub: https://arxiv.org/abs/2310.01596 ; GEdit-Bench / Step1X-Edit: https://arxiv.org/abs/2504.17761 ; OmniGen2 / OmniContext: https://arxiv.org/abs/2506.18871 ; DreamEdit: https://arxiv.org/abs/2306.12624 ; I2I-Bench: https://arxiv.org/abs/2512.04660 (all summary)
- MLLM-as-a-Judge: https://arxiv.org/abs/2402.04788 (summary) ; BLINK: https://arxiv.org/abs/2404.12390 ; Vision language models are blind: https://arxiv.org/abs/2407.06581 ; UniSim-Bench: https://arxiv.org/abs/2412.10594 ; VQAScore: https://arxiv.org/abs/2404.01291 (all summary)
- Relevance Filtering for Embedding-based Retrieval: https://arxiv.org/abs/2408.04887 ; Bruch, Gai, Ingber, An Analysis of Fusion Functions for Hybrid Retrieval: https://arxiv.org/abs/2210.11934 ; graded relevance thresholds: https://arxiv.org/abs/2601.04395 (all summary)
- SQLite FTS5 (summary): https://www.sqlite.org/fts5.html ; scikit-learn `precision_recall_curve` 1.9.1 (summary): https://scikit-learn.org/stable/modules/generated/sklearn.metrics.precision_recall_curve.html ; statsmodels 0.15.0 `proportion_confint` (summary): https://www.statsmodels.org/stable/generated/statsmodels.stats.proportion.proportion_confint.html
- llama.cpp server README, `master` (summary): https://raw.githubusercontent.com/ggml-org/llama.cpp/master/tools/server/README.md
- Repository: paths listed in section 2, at base `4d572c9` of branch `r3-auto-retrieval-20261006`.
