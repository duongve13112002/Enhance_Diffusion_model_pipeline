> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# Pre-Mortem Review (Decision 130): R3-CONCEPT-RETRIEVAL

**Reviewer:** Independent Cross-Family Reviewer (Gemini 3.8)  
**Role:** Decision 130 Adversarial Safety & Invariant Auditor  
**Artifacts Reviewed:**
- [notes/R3_CONCEPT_RETRIEVAL_TASK.md](notes/R3_CONCEPT_RETRIEVAL_TASK.md) (Approved Step 0 Plan: Risks U1–U10, Batches 1–6, Section 3a Config Impact, Budget, GPU Plan)
- [docs/note/R3-automatic-concept-retrieval.md](docs/note/R3-automatic-concept-retrieval.md) (Research Note: Q1–Q7, Sections 1–6)
- [docs/retrieval.md](docs/retrieval.md)
- [src/image_correction/reference_retrieval.py](src/image_correction/reference_retrieval.py)
- [src/image_correction/knowledge_text_projection.py](src/image_correction/knowledge_text_projection.py)
- [src/image_correction/knowledge_auto_bundles.py](src/image_correction/knowledge_auto_bundles.py)
- [src/image_correction/gpu_lease.py](src/image_correction/gpu_lease.py)
- [configs/languages/keyword_gate.json](configs/languages/keyword_gate.json)
- [configs/dev.yaml](configs/dev.yaml)

---

## Part 1: Concrete Attack Classes and Failure Cases

### Class 1: Unicode and Spelling Robustness

#### Case 1.1: NFD Decomposed Diacritics and Combining Marks
- **Exact Input:** `"Một cô gái mặc áo dài truyền thống"` (UTF-8 NFD string where `"áo dài"` is encoded with decomposed base letters and combining marks: `a + \u0301 + o`, `d + a + \u0300 + i`, `o + \u0302 + \u0301`, etc.).
- **Expected Outcome:** Query normalization immediately converts the entire prompt to NFC before window generation or tokenization; the window `"áo dài"` matches concept `ao_dai` with bit-identical scores to an NFC input prompt.
- **Invariant Tested:** Unicode normalization equivalence: $\forall x, \text{Score}(\text{NFD}(x)) = \text{Score}(\text{NFC}(x))$.
- **Plan Section Threatened:** Batch 2 (`normalize_query`), Section 3a (`concept_retrieval.mention_route`).

#### Case 1.2: Zero-Width Characters and Bidirectional Format Injection
- **Exact Input:** `"Chụp ảnh người phụ nữ mặc áo\u200B\u200Cdài\u200E lụa trắng"` (Contains Zero-Width Space `U+200B`, Zero-Width Non-Joiner `U+200C`, and Left-to-Right Mark `U+200E` inside the token boundaries).
- **Expected Outcome:** Normalization strips all Unicode Category `Cf` (Format) and `Cc` (Control) codepoints before windowing. The term `"áo dài"` is retrieved cleanly rather than being fragmented into `["áo", "dài"]` or generating `[UNK]` dense tokens.
- **Invariant Tested:** Invisibility robustness; invisible formatting/bidi codepoints must never degrade dense tokenization or defeat lexical/trigram matching.
- **Plan Section Threatened:** Batch 2 (`normalize_query`), Risk U7.

#### Case 1.3: Vietnamese Orthographic Dialects and Tone Placement
- **Exact Input:** `"Bát chè bưởi và đĩa bánh bột lọc kiểu mới"` vs `"Bát chè bưởi và đĩa bánh bột lọt"` (Orthographic variations in vowel tone placement: new-style `uỷ`/`oạ` vs old-style `ủy`/`ạô`, plus near-typo consonants `c` vs `t`).
- **Expected Outcome:** `"bánh bột lọc"` matches `banh_bot_loc` regardless of tone mark placement style. `"bánh bột lọt"` (semantic non-entity) is admitted to candidate pool via folded trigram channel but is definitively rejected by the reranker probability floor and raw cosine floor, returning `no_concept`.
- **Invariant Tested:** Orthographic tolerance with strict semantic abstention; phonetic spelling variants resolve correctly, but pseudo-homophones fail closed.
- **Plan Section Threatened:** Batch 2 (`exact_folded_trigram_vi_v1`), Batch 4 (Abstention).

#### Case 1.4: Mixed Spaced and Unspaced Scripts (CJK/Thai Boundary Fragmentation)
- **Exact Input:** `"Một cô gái mặc 旗袍 và áo dài đi dạo cạnh Hồ Gươm"` (Mixed Vietnamese Latin spaced text and Chinese Hanzi unspaced text `旗袍` [qipao]).
- **Expected Outcome:** The segmentation engine detects script boundaries; spaced segments produce word windows (1–4 words), while unspaced CJK runs produce character n-gram windows (1–4 chars). It retrieves both `ao_dai` and `qipao` without blowing up the window budget.
- **Invariant Tested:** Multi-script tokenization isolation; unspaced script handling must be locally scoped to unspaced script runs, never globally applied to the prompt.
- **Plan Section Threatened:** Batch 2 (`word_windows_v1`, `unspaced_window_max_chars`), Research Row R9.

#### Case 1.5: Natural Long Descriptive Prompts Exceeding Rigid Window Limit
- **Exact Input:** `"A highly detailed, cinematic 8k photograph of an elegant young Vietnamese woman wearing a traditional royal blue silk áo dài, walking gracefully through a blooming lotus garden in Hanoi during morning mist"` (32 words).
- **Expected Outcome:** The system extracts windows and retrieves `ao_dai`. It must **not** fail closed with `no_concept(reason="window_limit_exceeded")` simply because the raw combinatorial window count $32 + 31 + 30 + 29 = 122$ exceeds `max_windows_per_prompt: 64`.
- **Invariant Tested:** Prompt length scalability; valid concept mentions in natural-length prompts (20–60 words) must be retrievable without arbitrary prompt-level denial.
- **Plan Section Threatened:** Section 3a (`concept_retrieval.mention_route.max_windows_per_prompt: 64`), Line 72 ("exceeding the window limit = no_concept reason, not truncation").

---

### Class 2: Negation and Quantity

#### Case 2.1: Direct Vietnamese Negation
- **Exact Input:** `"Người phụ nữ mặc váy dạ hội hiện đại, tuyệt đối không có áo dài, không đội nón lá"`
- **Expected Outcome:** Returns `no_concept` (or retrieves only unrelated background entities if any exist in the base); `ao_dai` and `non_la` must be completely excluded from the candidate pool and logged as `negated_scope_excluded`.
- **Invariant Tested:** Fail-closed on explicit negation; negated entities must never enter the candidate set for generation or editing.
- **Plan Section Threatened:** Risk U4, Batch 2, Section 3a.

#### Case 2.2: Contrastive Negation ("X not Y") and Comma Scope
- **Exact Input:** `"Cô gái đang mặc áo tứ thân truyền thống, không phải áo dài, tay cầm hoa sen"`
- **Expected Outcome:** `ao_tu_than` is retrieved and accepted. `ao_dai` is detected within the negative contrastive scope `["không phải", "not"]` and suppressed.
- **Invariant Tested:** Clause-aware selective negation; negation must bind strictly to the negated clause and not suppress adjacent affirmative entities.
- **Plan Section Threatened:** Risk U4, Batch 2.

#### Case 2.3: Multilingual Scope Across Prepositions and Particles
- **Exact Input:** `"Portrait of a young lady in casual jeans and t-shirt, completely without ao dai, sitting at a café"`
- **Expected Outcome:** `"without ao dai"` isolates `ao_dai` under English prepositional negation. Returns `no_concept`.
- **Invariant Tested:** Cross-lingual negation parity; negation cues in all supported query languages (en, vi, fr, etc.) must trigger window exclusion.
- **Plan Section Threatened:** Risk U4, Section 3a (`configs/languages/keyword_gate.json` dependency).

#### Case 2.4: Double Negation and Affirmative Idiomatic Constructions
- **Exact Input:** `"Đám cưới miền Bắc xưa thì không thể thiếu áo dài và trầu cau"` (In traditional northern weddings, one *cannot lack* [không thể thiếu] ao dai and betel nuts -> Strong affirmative intent).
- **Expected Outcome:** `ao_dai` is recognized as an affirmative requirement and retrieved. The system must not naively match the token `"không"` and suppress `"áo dài"`.
- **Invariant Tested:** Double-negation / polarity inversion safety; idiomatic affirmative markers containing negative particles must not trigger false negation exclusion.
- **Plan Section Threatened:** Risk U4, Batch 2.

#### Case 2.5: Zero Quantity vs Cardinal Multiplicity
- **Exact Input:** `"Bàn tiệc có 0 bát phở bò và 3 đĩa bánh cuốn"`
- **Expected Outcome:** Zero quantity (`0 bát`, `không có`) is treated as negation/absence for `pho_bo`. `banh_cuon` is retrieved with multiplicity context preserved.
- **Invariant Tested:** Quantity-grounded existence; zero-quantity nouns are non-existent entities and must not retrieve reference bundles.
- **Plan Section Threatened:** Batch 2, Section 3a.

---

### Class 3: Identity and Binding

#### Case 3.1: Fine-Grained Near-Neighbour Entity Confusion
- **Exact Input:** `"Một phụ nữ quý tộc Huế mặc áo ngũ thân năm thân cài khuy nghi thức"`
- **Expected Outcome:** The pipeline retrieves `ao_ngu_than`. `ao_dai` (which shares visual/textual features and dense embedding proximity) is either ranked lower or, if evaluated, rejected by the reranker margin floor (`rerank_prob(ao_ngu_than) - rerank_prob(ao_dai) >= min_rerank_margin`). If margin is below floor, both are rejected (`no_concept`). `ao_dai` **never** reaches the editor.
- **Invariant Tested:** Nearest-neighbour separation; visual and historical near-neighbours must not cross-contaminate reference delivery.
- **Plan Section Threatened:** Section 1 (Fail-closed invariant), Batch 4 (Margin floor), Risk U2.

#### Case 3.2: One Concept Mentioned Across Multiple Distinct Windows
- **Exact Input:** `"Một tô phở bò nghi ngút khói đặt trên bàn gỗ, phía sau có áp phích quảng cáo phở bò gia truyền"`
- **Expected Outcome:** `pho_bo` is matched across two separate windows. The per-mention merger deduplicates by `concept_id`, retaining the maximum confidence scores, yielding exactly **one** resolution entry for `pho_bo` rather than duplicate requirements or multiplicity clamping.
- **Invariant Tested:** Identity deduplication idempotence; multiple mentions of the same concept across different windows merge cleanly without triggering spurious multiplicity faults.
- **Plan Section Threatened:** Batch 4 ("per-mention merge"), Section 3a (`max_concepts_per_prompt`).

#### Case 3.3: Overlapping Mentions Matching Hierarchical or Compound Concepts
- **Exact Input:** `"Người phục vụ đang bưng đĩa bánh mì chả lụa nóng giòn"` (Matches composite `banh_mi`, individual component `cha_lua`, or composite concept `banh_mi_cha_lua` if present).
- **Expected Outcome:** If `banh_mi_cha_lua` exists, the longest matching span wins or both specific non-conflicting components are retrieved. The system must not enter an undefined state or drop both due to span collision.
- **Invariant Tested:** Deterministic span subsumption and compound concept arbitration.
- **Plan Section Threatened:** Batch 2 (Windowing), Batch 4 (Per-mention merge).

#### Case 3.4: Generated Concept Card Alias Collision
- **Exact Input:** Local VLM generates offline card aliases for `ao_tu_than` and includes the descriptive synonym `"áo dài tứ thân"` or `"áo dài bốn tà"`.
- **Expected Outcome:** Offline card acceptance filter in Batch 3 detects that `"áo dài tứ thân"` collides with the folded lexical space of existing concept `ao_dai` (self-retrieval rank > 1 or collision detected). The generated name is **rejected** and logged; it is **never** committed to `cards/<card_set_id>/`.
- **Invariant Tested:** Card namespace non-collision; generated aliases must never infringe upon existing concept names or create lexical ambiguity.
- **Plan Section Threatened:** Batch 3, Section 3a (`concept_cards.acceptance_rules`).

#### Case 3.5: Score Identity Cache Poisoning Across Embedding Configurations
- **Exact Input:** Prompt `"cầu vàng Đà Nẵng"` evaluated under `Qwen3-Embedding-0.6B` with instruction $I_1$, then re-evaluated under `EmbeddingGemma-2` or instruction $I_2$.
- **Expected Outcome:** The vector cache in `runs/retrieval-eval/vectors/` uses a cache key strictly incorporating the complete score identity: $\text{SHA256}(\text{model} \parallel \text{rev} \parallel \text{dims} \parallel \text{instruction} \parallel \text{text})$. Mismatched identity forces fresh embedding; stale vectors are never reused.
- **Invariant Tested:** Cryptographic score identity binding; cached embeddings are strictly single-configuration.
- **Plan Section Threatened:** Risk U8, Section 3 (`index/`, `vectors/`).

---

### Class 4: Fusion and Abstention

#### Case 4.1: Fused Score Masquerading as an Admission Gate
- **Exact Input:** Candidate record $C_{\text{neg}}$ has raw cosine $0.68$ (below `min_dense_cosine: 0.75`), but lexical BM25 rank 1 (score $1.0$). Reciprocal rank fusion (RRF) gives $C_{\text{neg}}$ a high rank and high fused score.
- **Expected Outcome:** $C_{\text{neg}}$ enters the top-10 candidate pool for reranking, but is **rejected** at the abstention stage because its raw cosine fails `min_dense_cosine` (or reranker probability fails). It is strictly prevented from passing directly to the planner.
- **Invariant Tested:** Rank-only fusion invariant; fused scores (RRF or weighted sum) serve exclusively for ranking candidates into the reranker, never as an absolute threshold.
- **Plan Section Threatened:** Risk U3, Section 1 (Fail-closed invariant), Batch 4.

#### Case 4.2: Missing Recall Channel Degradation vs Missing Decider Failure
- **Exact Input 1 (Lexical Empty):** `"slender girl in traditional Vietnamese tunic"` (Zero lexical/trigram match against Vietnamese names).  
  **Expected Outcome 1:** Lexical channel returns empty set; dense channel provides top candidates to reranker; reranker evaluates and accepts `ao_dai` if probability and margin pass.
- **Exact Input 2 (Reranker Missing/Fails):** Reranker service times out or throws 503.  
  **Expected Outcome 2:** System returns `no_concept(reason="reranker_unavailable")`. It must **never** fall back to dense top-1 or fused top-1.
- **Invariant Tested:** Asymmetric fail-closed behavior; recall channels degrade gracefully, but precision gates (reranker, cosine floor) fail closed.
- **Plan Section Threatened:** Section 1 (Fail-closed invariant), Batch 4.

#### Case 4.3: Reranker Probability Tie and Margin Floor Edge Case
- **Exact Input:** Prompt `"chiếc áo truyền thống Việt Nam"` retrieves both `ao_dai` and `ao_ba_ba`. Reranker evaluates both with high probability: $P(\text{ao\_dai}) = 0.88$, $P(\text{ao\_ba\_ba}) = 0.87$.
- **Expected Outcome:** Margin is $0.88 - 0.87 = 0.01$. Assuming `min_rerank_margin: 0.05`, both candidates fail the margin floor. The system returns `no_concept(reason="competing_concept_margin_too_low")` rather than guessing.
- **Invariant Tested:** Abstention under ambiguity; ambiguous mentions with close competitor probabilities must abstain.
- **Plan Section Threatened:** Section 1 (Fail-closed invariant), Batch 4, Section 3a (`min_rerank_margin`).

#### Case 4.4: Single Candidate Margin Calculation
- **Exact Input:** Prompt retrieves exactly **one** candidate above the cosine floor ($P(\text{candidate}) = 0.92$). No second candidate exists in the pool.
- **Expected Outcome:** The margin calculation must have a defined baseline (runner-up probability defined as $0.0$, giving margin $0.92 - 0.0 = 0.92 \ge \text{margin\_floor}$). The single candidate is accepted. It must **not** crash with `IndexError` or fail closed due to missing runner-up.
- **Invariant Tested:** Solitary candidate boundary condition; solitary valid candidates pass margin evaluation cleanly.
- **Plan Section Threatened:** Batch 4 (Abstention implementation).

---

### Class 5: Concurrency and Lifecycle

#### Case 5.1: GPU Lease Conflict during On-Demand Reranker Load
- **Exact Input:** Batch 5 device policy set to `gpu_if_lease_free_else_cpu`. A concurrent FLUX.2 edit job holds `gpu-0.lock`. Retrieval request arrives for prompt `"phở bò Hà Nội"`.
- **Expected Outcome:** Lease acquisition probe detects conflict within `lease_wait_seconds` without blocking. Reranker transparently executes on CPU using `fp32`. No `.want` marker is leaked; no deadlock occurs.
- **Invariant Tested:** Non-blocking lease coexistence; lease contention triggers orderly CPU fallback without service interruption or orphaned lock files.
- **Plan Section Threatened:** Batch 5, Section 5 (GPU Plan), Section 3a (`concept_retrieval.device_policy`).

#### Case 5.2: Reranker Process Unload and VRAM Baseline Recovery
- **Exact Input:** Evaluation batch executes on GPU under host lease, completing 100 queries.
- **Expected Outcome:** The reranker scheduler drains its queue, unloads weights, clears CUDA cache, releases the GPU lease, and restores free VRAM to within `idle_ram_tolerance_bytes` of the baseline recorded during preflight.
- **Invariant Tested:** Lifecycle cleanliness; GPU memory must fully return to baseline upon queue drain or process exit.
- **Plan Section Threatened:** Batch 5, Section 5, Section 3a (`reranker.unload_when_idle`).

#### Case 5.3: Stage Deadlines and Cooperative SQLite / Reranker Cancellation
- **Exact Input:** Client cancels request (or monotonic deadline expires) while a complex multi-window SQLite FTS5 query or reranker forward pass is executing.
- **Expected Outcome:** The thread worker checks cancellation via `progress_handler` / cooperative polling. Temporary materialized query databases are unlinked; network connections are closed; task raises `HybridRetrievalTimeoutError` without stranding daemon threads.
- **Invariant Tested:** Strict deadline termination; cancellation cleans up all ephemeral file handles and frees worker threads.
- **Plan Section Threatened:** Section 3a (`retrieval_deadline_seconds`, `rerank_deadline_seconds`), [reference_retrieval.py:663-690](src/image_correction/reference_retrieval.py#L663-L690).

---

### Class 6: Evaluation Leakage and Statistical Rigor

#### Case 6.1: Verbatim Leakage of Held-Out Sealed Prompt Strings
- **Exact Input:** The PM runs `--leak-check runs/retrieval-eval/sealed/queries.jsonl` against generated concept cards in `runs/retrieval-eval/cards/`.
- **Expected Outcome:** The check verifies that no n-gram ($n \ge 3$) from sealed prompts appears in generated card names, translations, or synthetic captions (excluding the immutable base description). Any match fails the pipeline run.
- **Invariant Tested:** Zero evaluation contamination; held-out evaluation text must not leak into generated knowledge representations.
- **Plan Section Threatened:** Risk U9, Section 3 (`Evaluation script`), Batch 3.

#### Case 6.2: Description Lexical Overlap Inflation in Synthetic Queries
- **Exact Input:** Synthetic query generated by Gemini: `"Áo dài là trang phục truyền thống của người Việt Nam gồm áo lụa mặc với quần dài"` (Copied almost verbatim from `infor.txt`).
- **Expected Outcome:** Evaluation loader calculates lexical overlap against gold description. Queries with token Jaccard similarity $> 0.40$ are flagged as `high_overlap_synthetic` and segregated into a dedicated slice, ensuring clean/messy slice metrics are not artificially inflated.
- **Invariant Tested:** Synthetic query validity; evaluation metrics must distinguish memorize-and-match queries from genuine semantic paraphrases.
- **Plan Section Threatened:** Risk U5, Section 3 (`Evaluation store layout`).

#### Case 6.3: Concept-Disjoint Cluster Splits
- **Exact Input:** 516 concepts partitioned into `tune-fit` (75%) and `tune-confirm` (25%).
- **Expected Outcome:** The partition is grouped strictly by concept cluster (near-neighbour groups remain together). No concept ID present in `tune-fit` appears in `tune-confirm`. Thresholds fitted on `tune-fit` are validated on `tune-confirm` without cluster leakage.
- **Invariant Tested:** Generalization across unseen entities; threshold fitting must be validated on unseen concept clusters.
- **Plan Section Threatened:** Section 3 (Tune set proposal), Batch 4.

#### Case 6.4: Negative Set Sample Size and Clopper-Pearson Exact Bounds
- **Exact Input:** An evaluation run on 20 negative queries yielding 0 false accepts.
- **Expected Outcome:** The evaluation script reports the exact one-sided 95% Clopper-Pearson upper bound: $1 - 0.05^{1/20} \approx 13.91\%$. It flags the run as **under-powered** to prove the $\le 5\%$ False Accept Rate target (which requires $N \ge 59$ independent trials with 0 failures: $1 - 0.05^{1/59} \approx 4.95\%$).
- **Invariant Tested:** Statistical sufficiency of negative claims; safety claims must be backed by mathematically proven sample sizes.
- **Plan Section Threatened:** Risk U10, Section 3 (Tune set negative counts: 180 total, 60 per slice), Research Row R6.

---

### Class 7: Configuration and Profile Governance

#### Case 7.1: Missing Configuration Keys in Production Profiles
- **Exact Input:** Booting the service with `configs/linux-h200.yaml` where `concept_retrieval.abstention.min_rerank_margin` or `reranker.model` is omitted.
- **Expected Outcome:** Service boot fails immediately with a descriptive Pydantic validation error naming the missing field. It must **never** silently fall back to an unvalidated hardcoded default in Python source.
- **Invariant Tested:** Decision 315 / Rule 5 (No hidden defaults; explicit configuration required).
- **Plan Section Threatened:** Section 3a (Configuration Impact Table).

#### Case 7.2: Source Clamping and Single-Value Literal Regression
- **Exact Input:** Inspecting the code diff for `concept_retrieval` settings: checking for `Literal["word_windows_v1"]` or `Field(le=64)`.
- **Expected Outcome:** All extensible options are validated strings/enums; ceilings are profile-governed or documented protocol limits. No single-value `Literal` or arbitrary clamping constants are introduced.
- **Invariant Tested:** Decision 315 / Rule 5 (Configurable, never clamped in source).
- **Plan Section Threatened:** Risk U10, Section 3a.

#### Case 7.3: Incompatible Model and Threshold Manifest Binding
- **Exact Input:** Profile specifies `embedding.family: embedding_gemma2`, but specifies a threshold manifest ID fitted on `qwen3_embedding`.
- **Expected Outcome:** Retrieval service startup refuses the configuration with `ConfigurationRefusalError("threshold manifest digest mismatch: fitted for qwen3_embedding, active model is embedding_gemma2")`.
- **Invariant Tested:** Parameter-model provenance coupling; thresholds cannot be decoupled from their calibrated model family and revision.
- **Plan Section Threatened:** Section 3a (`concept_retrieval.abstention.threshold-set id`).

---

### Class 8: Rights, Data Quarantine, and Spend Governance

#### Case 8.1: Synthetic Evaluation Records Leaking into Production Stores
- **Exact Input:** Running `evaluate_concept_retrieval.py` against `runs/retrieval-eval/base/base_01/concepts.jsonl`.
- **Expected Outcome:** Evaluation records carry `RightsPolicy(policy_id="deny_all", uses=[])` and `synthetic_test_data: true`. Production store loader and curator service refuse any write to `data/knowledge/` and refuse to serve records marked `synthetic_test_data: true`.
- **Invariant Tested:** Quarantine invariant (Decision 267, 362); synthetic evaluation data must never touch production stores or curator bundles.
- **Plan Section Threatened:** Risk U6, Question Q2, Section 3.

#### Case 8.2: Hard Spend Ceiling Enforcement on Cloud Escalation
- **Exact Input:** Batch 3 card generation encounters 50 consecutive local Qwen card generation failures and attempts 50 Claude Haiku calls.
- **Expected Outcome:** `claude_call_ledger.py` records each call. On call 41, the attempt is blocked with `CloudBudgetExhaustedError("daily limit 40 reached")`. The pipeline marks remaining cards as text-only and continues without crashing. Exactly 40 calls are made.
- **Invariant Tested:** Hard spend ceiling (Decisions 340, 341, 351); logical call counters strictly prevent budget overruns.
- **Plan Section Threatened:** Question Q1, Section 4 (`Paid-call budget`).

---

## Part 2: Plan Gaps and Minimal Changes

### Gap 1: Non-Existent Negation Tables in `configs/languages/keyword_gate.json`
- **Defect in Plan:** Risk U4 and Batch 2 claim: *"Windows inside a negated scope from the existing language tables (`configs/languages/keyword_gate.json`, R-255)... are excluded"*. Inspection of [configs/languages/keyword_gate.json](configs/languages/keyword_gate.json) reveals that it contains **only** `index_concepts` and `subject_prepositions`. There are **no negation tables** in that file. Code relying on this file for negation will fail or silently omit negation exclusion.
- **Minimal Change:** Add a validated `"negation_cues"` mapping (or a dedicated `configs/languages/negation_cues.json` file under schema `negation-cues-v1`) defining explicit negative particles and phrases per supported language (`vi`: không, chẳng, chả, cấm, tuyệt đối không, không có; `en`: no, not, without, never, neither; `fr`, `zh`, etc.). Load and validate its SHA-256 digest in [language_tables.py](src/image_correction/language_tables.py).

### Gap 2: Prompt-Killing Window Limit on Natural Queries
- **Defect in Plan:** Section 3a sets `max_windows_per_prompt: 64` and specifies: *"exceeding the window limit = no_concept reason, not truncation"*. Any prompt of $\ge 20$ words generates $\ge 74$ windows under `window_max_words: 4`, causing all realistic 20-word prompts to return `no_concept`.
- **Minimal Change:** 
  1. Increase `max_windows_per_prompt` default to $256$ in the profile.
  2. Implement content-word anchor filtering: generate windows only starting at non-stopword tokens (filtering out common grammatical particles before combinatorics).
  3. If the window budget is still exceeded, rank candidate spans or slide across the prompt rather than failing closed on the entire user prompt.

### Gap 3: Script-Level Mixed Prompt Fragmentation
- **Defect in Plan:** Research row R9 and Batch 2 plan global unspaced-script detection. A query containing mixed Latin and CJK/Thai (e.g. `"Cô gái mặc 旗袍"`) will be misclassified globally, either applying word splitting to CJK or character windowing across the entire Vietnamese text.
- **Minimal Change:** Apply unspaced script detection at the character-run level: segment the normalized string into spaced script runs and unspaced script runs. Apply word windows to spaced runs and character n-gram windows to unspaced runs, merging the resulting window list.

### Gap 4: Local Windows Environment Reranker Service Feasibility
- **Defect in Plan:** Question Q3 default plans a managed external vLLM-compatible HTTP reranker service. vLLM does not run natively on Windows (the dev environment is Windows RTX 5070 Laptop). Running a second Python HTTP microservice for reranking on Windows dev adds unnecessary port management, socket overhead, and process lifecycle risk.
- **Minimal Change:** Implement the reranker with the exact same architecture as `Qwen3-Embedding`: a local Hugging Face Transformers adapter (`qwen3_reranker_backend.py`) managed via the in-process resource manager and GPU lease for the local 8 GB Windows profile, while preserving an HTTP client interface option for remote L40S/H200 deployments.

### Gap 5: Incomplete Normalization in `fold_lexical_text`
- **Defect in Plan:** [knowledge_text_projection.py:98](src/image_correction/knowledge_text_projection.py#L98) strips only category `Mn` (Nonspacing Marks). Zero-width spaces (`\u200B`), joiners (`\u200C`, `\u200D`), and format marks (`\u200E`, `\uFEFF`) belong to category `Cf` and are retained, poisoning trigrams and dense tokenizer sequences.
- **Minimal Change:** In `normalize_query`, explicitly filter out codepoints where `unicodedata.category(c) in ("Cf", "Cc")` and apply Unicode canonical decomposition/recomposition before FTS5 or dense embedding encoding.

### Gap 6: Undefined Reranker Margin Baseline for Single Candidates
- **Defect in Plan:** Section 1 and Batch 4 require `min_rerank_margin` over competing concepts for the same mention. If only a single candidate passes the initial floors, the competitor score is undefined, risking either division by zero, `IndexError`, or false rejection.
- **Minimal Change:** Explicitly define the competing score when $|\text{candidates}| = 1$: the competitor probability defaults to $0.0$ (giving $\text{margin} = P(\text{top}) - 0.0 = P(\text{top})$), ensuring valid unambiguous single mentions cleanly pass.

### Gap 7: Score Identity Digest Not Explicitly Bound to Cache Key
- **Defect in Plan:** Risk U8 states: *"Vector cache keyed by score identity plus text hash"*, but Section 3a does not define the canonical serialization of the score identity for the cache.
- **Minimal Change:** Define `score_identity_digest`:
  $$\text{SHA256}(\text{json\_canonical}([ \text{model}, \text{revision}, \text{dimensions}, \text{concept\_query\_instruction}, \text{text\_projection}, \text{rights\_uses\_sha256} ]))$$
  The cache directory structure must be strictly partitioned as `runs/retrieval-eval/vectors/<score_identity_digest>/<text_sha256>.bin`.

### Gap 8: Statistical Insufficiency of Negative Set Slices
- **Defect in Plan:** Line 49 proposes 60 negatives per category (near-neighbour, absent cultural, generic). If metrics are reported per slice, a single false positive in a 60-query slice yields an upper 95% Clopper-Pearson bound of $\approx 7.9\%$, failing the $\le 5\%$ target.
- **Minimal Change:** Increase the negative query count to at least 100 queries per slice (300 total negatives across the 3 categories), providing statistical tolerance to prove an upper bound $\le 5\%$ even in the presence of edge anomalies.

---

CATALOGUE COMPLETE.
