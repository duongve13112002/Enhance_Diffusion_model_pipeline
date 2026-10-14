# R3 SAM 3 counting analysis (decision 328(2))

Question (user): benchmarks show SAM 3 counting better than a VLM; why did the `sam` route err on
count-verifier-r3? Researcher: `sonnet-sam-count-research` (Claude Sonnet 5.5), 2026-10-14. Read-only
analysis of existing reports; no GPU, model load, paid call or code change.

Evidence classes: **D** documented, **C** code inspection, **A** data analysis of the stored
reports, **S** assumption (unverified).

## Inputs

- Set `runs/count-verifier/count-verifier-r3/set-v2.json` (60 images, 190 trials, user counts and
  accepted alternatives). Report `report-sam-v2.json` (rescoring of live run `report-sam-2.json`;
  4 false attestations, gate <= 1). Comparison `report-claude-v2.json` (2 false attestations).
- Runtime (A, from the report): `facebook/sam3` rev `3c879f39`, Transformers 5.17.0, bf16, sdpa,
  `instance_threshold` 0.5, `mask_threshold` 0.5, `max_count` 127, one request per image, one
  `selection: all` query, `max_candidates` = 128. Concept for non-English claims: Qwen3.5-2B
  `UD-Q2_K_XL` (2-bit) via `SAM_CONCEPT_EN_V01`; English-only claims go verbatim.
- Unit of analysis: 95 distinct (image, phrase) readings (a reading is one SAM count; claims repeat it).

## 1. Error anatomy (A)

Reading = SAM count vs user count (or accepted alternative). 33 of 95 readings are wrong.

| Group | Readings | Exact | Over | Under |
|---|---|---|---|---|
| Correct English concept | 71 | 60 | 11 | **0** |
| Bad concept (untranslated or wrong word) | 24 | 2 (true-0 images, by luck) | 0 | **22** |

- **Under-counts are 100% concept failures, not SAM failures.** Phrase types: untranslated source
  word passed the ASCII check (`bougies`, `velas`, `tazas`, `xe`, `chim`, `coche`, `chaise`,
  `huevos`, `personas`, `ly`: 16 readings, mostly clean 0) and wrong translation (`Kerzen` ->
  `light bulb` 4 readings, `tasses` -> `tassels` 2). By claim language: es 9 under, fr 6, de 4,
  vi 3; en and ja 0.
- **A bad concept returns a clean `not_detected` = 0**, which the route accepts as a reading
  (C, `sam_count_route.py:405-408`). It is safe only because 0 never matched a claim here; it is a
  fail-open path (a "remove all"/"0 cars" claim would be attested). The 20 unverifiable rows come
  from it.
- **All 4 false attestations are over-counts by +1 with a correct English phrase** (apples-03 ja,
  books-02 vi, chairs-02 de, eggs-03 en); the claim asked for exactly the inflated number.
- **Over-counts** (11 readings, 9 images): +1 each except books-03 (+2). By user count: 0: 0/5;
  1-3: 3/26; 4-5: 3/27; 6-8: **5/14**. By entity: apples 3, books 2, cars 2, eggs 2, chairs 1,
  people 1. Verbatim English path 4/13 over vs 7/58 on translated phrases.
- **Plural vs singular on the same image** (A): eggs-02 `egg` 3 (true) vs `eggs` 4; eggs-03 `egg`
  6 vs `eggs` 7; people-02 `human` 4 vs `people` 5; all other same-image pairs
  (`book`/`books`, `apple`/`apples`, `person`/`people`) agree. Three images, so a hypothesis, not a
  finding. Apples-03, cars-01/04, chairs-02, books-02/03 over-count with every phrase seen.
- **Images** (viewed): apples-03 has 6 visible apples, two partly hidden behind the bowl rim;
  books-03 is a stack of 5 spines each with a page block; eggs-03 shows 6 eggs in a carton with
  a pulp divider; people-02 is 4 overlapping people. Whole/part and occluded-instance duplicates are
  plausible causes (S): the report stores counts and hashes only, not scores, boxes or masks, so the
  spurious instance cannot be identified from existing evidence.
- **Would a threshold change fix it?** Lowering: no (0 under-counts with a correct concept; it
  adds over-counts). Raising: unknown, only if the extra instance scores below the true ones;
  needs the scores (section 4). Concept failures: no threshold helps.
- **Claude comparison** (A): `claude` v2 false attestations are books-05 and cars-02, none on the 9
  SAM over-count images; Claude exact on the 32 rows of those cases is 29/32. The error sets barely
  overlap, so agreement is the strongest cheap gain (PM preview, not measured here).

## 2. What SAM 3 reports for counting

| Item | Finding | Class |
|---|---|---|
| Source | Carion et al., arXiv 2511.16719 (v1 2025-11-20, v2 2026-03-28), section 6 "Object Counting", Table 3 | D |
| Benchmarks, metric | CountBench and PixMo-Count; accuracy (exact count) and MAE; baselines "from previous technical reports and our own evaluations" | D |
| CountBench | SAM 3 MAE 0.12 / acc 93.8 vs Gemini 2.5 Pro 0.24 / 92.4, Molmo-72B 0.27 / 92.4, Qwen2-VL-72B 0.28 / 86.7, DINO-X 0.62 / 82.9 | D |
| PixMo-Count | SAM 3 0.21 / 86.2; **Molmo-72B 0.17 / 88.8 is better**; Gemini 2.5 Pro 0.38 / 78.2; Qwen2-VL-72B 0.61 / 63.7 | D |
| Other source | Ultralytics lists 95.6 / 0.11 and 87.3 / 0.22; differs from the paper table (version or setting unknown) | D, S for the cause |
| SAM 3 alone | Counting numbers are SAM 3 alone; the SAM 3 Agent (MLLM) appears only in ReasonSeg/OmniLabel | D |
| Prompt, threshold, presence | Appendix F.4 was not readable (arXiv HTML fetch truncates before it; the PDF exceeds the 10 MB fetch limit). A search snippet of F.4 says: internal checkpoint, simple noun phrase, 487/529 usable test images, presence token not used for counting; **unverified secondary**. Main text: PCS metrics evaluate "confidence above 0.5"; section C.2: presence "can be fixed to 1" in counting | D (partial), S (F.4) |
| Compared models | MLLMs of 72B or Gemini 2.5 Pro, never a 2B 2-bit VLM or Claude Haiku | D |

Comparison with our run:

- Our correct-concept reading accuracy is 60/71 = **84.5%**, comparable to PixMo-Count 86.2 and below
  CountBench 93.8 (not like-for-like: our unit is a pooled reading, images are AI-generated and
  labelled by the user, objects are occluded or stacked on purpose; A, S).
- The benchmark edge over the best MLLM is small (1.4 points on CountBench, negative on PixMo-Count);
  the paper never claims SAM 3 is near-exact.
- **The gate is a different metric.** Our gate is <= 1 false attestation in 190 trials with claims
  built from true count +-1; 85-94% count accuracy cannot meet it alone, because an over-count
  coincides with the claim. The benchmark does not measure this. Our system (2-bit translator plus
  SAM) is also not the benchmarked SAM 3 with a clean English noun.
- Settings: threshold 0.5 equals the paper's evaluation rule, the official `Sam3Processor`
  default and the Transformers example. bf16 and the concept phrasing are not documented by the
  paper (S); one query per image matches "single NP at a time" (D).

## 3. Transformers `Sam3Model` / `Sam3Processor` (5.17.0, installed source, C)

- `post_process_instance_segmentation(outputs, threshold=0.3, mask_threshold=0.5, target_sizes)`
  (`image_processing_sam3.py:854`): the default is 0.3; the docs example and our profile use 0.5.
- Instance acceptance is **only** `scores > threshold`, with `scores = sigmoid(pred_logits) *
  sigmoid(presence_logits)` (strict `>`; 200 queries, `Sam3DETRDecoderConfig.num_queries`). No NMS
  or overlap dedupe in the instance path (`batched_nms` serves only mask generation); no empty-mask
  filter. `mask_threshold` only binarises masks and cannot change the count.
- Presence is multiplied into every score; with the concept present it is near 1, with an absent
  concept it suppresses all scores (this is how `not_detected` arises).
- Official repo `facebookresearch/sam3` `Sam3Processor`: `confidence_threshold=0.5`, same score
  product, no NMS, 1008 px square resize (D, raw GitHub file). Image size 1008 and mask size 288 in
  Transformers. Our images are 1024 px, so resolution is near-neutral (A).
- Our adapter counts the candidates that survive (`sam3_adapter.py:327-345`, `sam_count_route.py:399`),
  caps at `max_count + 1`, and keeps no score in the report.
- Known issues: none found in a web search (no Transformers issue on duplicates or counting);
  absence is not proof.

## 4. Ranked proposals (not implemented; implementation needs an explicit user command)

Measurement base: one **dump run** (SAM only, GPU on the laptop) over the 95 distinct (image,
concept) pairs plus variants, persisting per candidate score, box, area, mask hash and the mask PNG
for dedupe; every later row is an offline recount with no GPU and no paid call. `reuse_vision_features`
is on and `max_queries_per_request` is 16, so extra phrases per image add little time (S: minutes,
not 25 per configuration). Score each variant with the production functions (`sam_count`,
`count_check_status`) on `set-v2.json`; report false attestations (gate <= 1), exact readings,
attested true claims, unverifiable.

| # | Proposal | Expected gain | How to measure | Needs GPU |
|---|---|---|---|---|
| 1 | **Concept guard (fail closed):** for non-English claims refuse a phrase within edit distance 1 of a claim word (untranslated copy), and treat `not_detected` from an unguarded concept as unverifiable | Removes the fail-open 0; on the stored rows fires on 36/42 bad (claim, phrase) pairs, 0/95 good (A). Misses `light bulb`/`Kerzen` (6) | Recompute from `report-sam-v2.json` | No |
| 2 | **Better translator:** a text-only sweep of translator variants (quantisation above 2-bit, a language-aware prompt, a stronger configured VLM) against hand-labelled English nouns for the 60 entity texts; also a two-sample agreement check | Recovers the 22 under-count readings and most of the 20 unverifiable rows (yield, not false attestations) | Accuracy of English noun per (entity, language); then rerun SAM only for changed phrases | VLM only, text only |
| 3 | **Threshold sweep with stability rule:** counts at 0.3, 0.4, 0.5, 0.6, 0.7, 0.8, 0.9; attest only when counts at the neighbouring thresholds agree (e.g. 0.3/0.5/0.7), else unverifiable | Targets the only source of false attestations (over-count +1); a plain raise may fix part of 11 over-counts, the stability rule converts the rest to unverifiable at a yield cost | Dump floor 0.1 (fall back to 0.2 if raw detections exceed 128 or the response budget hits `resource_limited`) | Once |
| 4 | **Overlap dedupe** of the dumped candidates (mask IoU or containment > 0.7-0.9, keep the higher score) | Whole/part and duplicate instances (books, people, apples); unknown until scores and masks are seen | Offline on the dump | Same dump |
| 5 | **Phrase template:** singular and plural (and oracle English noun) per image; attest only if both agree, else unverifiable; or use singular | Hypothesis from 3 images (eggs-02/03, people-02); does not fix apples/cars/chairs/books | Extra queries in the dump, oracle nouns remove concept noise | Same dump |
| 6 | **fp32 vs bf16**, and presence-free score (`sigmoid(pred_logits)`) | Low; bf16 score jitter near 0.5, presence about 1 when the concept is present (S) | Second dump at fp32 (3.6 GB, fits 8 GB, S); presence-free needs raw outputs | Once |
| 7 | Resolution or tiling | None expected: 1024 px input vs 1008 px model size, <= 8 objects (A, C) | Skip | No |

Agreement with Claude (both must attest) comes on top (PM preview); report it separately.

Method caveats: 9 over-count images make any threshold fit in-sample. Pre-register the selection
rule (a stability rule, not a tuned number) and validate leave-one-entity-out (9 entities); a
final claim needs unseen user-labelled images. The report pins counts only, so proposal 3-6 need
the dump harness (a small script over `sam3_client`; not written).

## 5. Sweep result (decisions 330, 331; experiment, dev GPU, 2026-10-14)

Tool: branch `r3-sam-count-sweep-20261014` (`e3d61587`, not merged). Dump `runs/count-verifier/count-verifier-r3/sweep/sam-count-dump-bf16-r2.jsonl` (sha `b2cd180f`, 60/60 images, bf16, floor 0.1); recount `sam-count-sweep-bf16-r2.{md,json}` (420 configurations). First dump `sam-count-dump-bf16.jsonl` is failure evidence (60/60 `unsupported_precision_baseline`, tool defect fixed in `e3d61587`).

| Configuration | False attestations | Attested positives | Claim exact | Unverifiable | Gate (<= 1) |
|---|---|---|---|---|---|
| Baseline `route/t0.5/no dedupe` | 5 | 37 | 106 | 20 | no |
| In-sample best `singular_plural/t0.6/containment0.7` | 0 | 42 | 123 | 29 | yes (in sample) |
| Leave-one-entity-out (held out) | 3 | 41 | 120 | 25 | no |

- Overlap dedupe by containment and singular/plural agreement remove most +1 over-counts in sample; held out, the `books` and `cars` folds pick other configurations and give 1 and 2 false attestations, so the gain does not generalize yet (9 over-count images).
- Baseline differs from the stored report on 6 claims (cause not established; batched queries per forward vs the route's one query is a candidate; see JSON `baseline_parity_differences`): the run-to-run noise is the same order as the gain.
- 12 under-count cases remain with English phrases; translation variant `not_run` (needs the VLM).
- Tool and re-run: [scripts/README.md](../../scripts/README.md) (SAM 3 count sweep), profile [r3-sam-count-sweep.example.yaml](../../configs/evaluation/r3-sam-count-sweep.example.yaml). After review the hand-labelled `oracle` policy no longer competes (it cannot be deployed; upper-bound row instead), so the offline re-run `sam-count-sweep-bf16-r3` on the same dump gives held out 1 false attestation, 41 attested positives, 120 claim exact, 26 unverifiable (gate met, at the limit); the held-out 3 above was the r2 run with the oracle in the selection. The baseline and in-sample rows are unchanged.
- Status: hint only. The route default stays `vlm` (328); any SAM setting change needs a fresh qualification on a larger set (Vast).

## Uncertainties

- Appendix F.4 of the paper (prompt, presence use, threshold, NMS) was read only through a search
  snippet; verify against the PDF before relying on it.
- Which instance is spurious in each over-count is unknown without scores and masks.
- Label noise: two images carry user alternatives; the others rely on single user counts.
- The 2-bit translator is the pinned 8 GB default; changing it needs a user decision (model
  identity is not substituted silently).

## Sources (accessed 2026-10-14)

- [SAM 3 paper, arXiv 2511.16719 v2](https://arxiv.org/abs/2511.16719) (HTML `arxiv.org/html/2511.16719`, section 6, C.2, 5)
- [facebook/sam3 model card](https://huggingface.co/facebook/sam3): 0.9B, threshold 0.5 examples
- [Transformers SAM3 docs](https://huggingface.co/docs/transformers/model_doc/sam3); installed source
  `transformers/models/sam3/` 5.17.0 (`image_processing_sam3.py`, `modeling_sam3.py`, `configuration_sam3.py`)
- [facebookresearch/sam3 `sam3_image_processor.py`](https://raw.githubusercontent.com/facebookresearch/sam3/main/sam3/model/sam3_image_processor.py) (main branch, commit not recorded)
- [Ultralytics SAM 3 docs](https://docs.ultralytics.com/models/sam-3) (secondary numbers)
- Project: worktree `r3-count-routes-2a` 8313c7f6 (`sam3_adapter.py`, `sam_count_route.py`, `prompts/README.md`).

## Addendum: stroke and ligature letters in the copy guard (R3-P3-FIXES, 2026-10-14)

- Finding: `unicodedata` NFKD does not decompose letters with a stroke, bar or ligature
  (`đ`, `ø`, `ł`, `ħ`, `ŧ`, `ı`, `æ`, `œ`, `þ`, `ŋ` ...), so `đồ` never met `do` under `entity_copy_v1`.
- Method (experiment, project interpreter Python 3.12.10): scan the Latin blocks U+0000-02AF,
  U+1D00-1DBF, U+1E00-1EFF and U+2C60-2C7F for letters whose Unicode name is `... WITH ... STROKE`
  or `... WITH BAR`, plus the named ligature and special letters (`AE`, `OE`, `ETH`, `THORN`, `ENG`,
  `DOTLESS I/J`, `KRA`, `SHARP S`, `LONG S WITH STROKE`). The result is the explicit table in
  `sam_count_route._STROKE_AND_LIGATURE_FOLD` (30 letters); `ß` and `ſ` are also folded by
  `casefold`. A test repeats the scan, so a letter of these blocks that the table misses fails it.
- Not covered: Latin Extended-D (U+A720 and up, for example `ꝁ`) and non-Latin scripts; the
  guard is a spelling comparison, not a transliteration. The rule name moved to `entity_copy_v2`.
- Status: verified by the tests in `tests/unit/test_sam_concept_guard.py` (CPU, no model).
