# R3-PIPELINE-SURVEY: open pipelines, models and techniques for hard, culture-specific generation and editing

Role `sonnet-pipeline-survey` (researcher, Claude Sonnet 5.5, effort high), decision 343. Requirements: R-258, R-259, R-260, R-110. Date 2026-10-14. Read-only: no weights or datasets downloaded, no paid API, no `.secrets/` access, no code change. One stdlib-only SQLite probe was run (section 7.3). Nothing here is approved; every recommendation is a proposal for the PM and the user.

## Step 0

**Unknowns (ranked, at most 5; none blocks this report, each changes a recommendation):**

1. Licence scope. Is the deployment non-commercial R&D only? It decides whether Qwen-Image-2.1 (`qwen-research`), FLUX.2 Klein 9B (FLUX Non-Commercial), jina-clip-v2 (CC BY-NC 4.0), Surya weights (modified OpenRAIL-M, startup/revenue cap) and InsightFace weights (non-commercial) are usable.
2. May the pipeline ever draw legible Vietnamese text programmatically (a text layer composed onto the image) for sign and patch cases? No model card documents correct Vietnamese diacritics (section 2), but this conflicts with the pixel-integrity rule unless the user approves it as a labelled route.
3. Rights policy for removing a third-party watermark (the "Bernie" logo case). Technically in scope (R-260); legally open.
4. May the knowledge-base text encoder change (Qwen3-Embedding-0.6B to a multimodal or hybrid encoder)? It forces a re-index (N076, N060).
5. Are Vietnamese-reading human raters available for the judge-agreement protocol (section 8)?

**Failure modes of this research:**

- Most web pages were read through a fetch tool that returns a model-written summary, so every number below is "summary" evidence; re-check before a release decision.
- Several cards are gated (HTTP 401: FLUX.2 klein 9B, FLUX.1 Kontext dev), so those rely on Hugging Face metadata, the project's own notes (N072, N081) and search snippets.
- No candidate was run, so nothing here is "tested".
- Vietnamese support is unverified for almost every model.
- No commit pins were captured (no GitHub API use). GitHub pages were read at the default branch on 2026-10-14; Hugging Face revisions were not retrieved.

**Plan and finish line:** per topic (1 to 8) a candidate table with source, licence, size or VRAM or speed, 8 GB vs H200 fit, evidence type and a ranked recommendation. Finish line = this file with Step 0 on top, all 8 topics, and the final adopt/trial/reject table. Done.

**Evidence labels:** `documented` = a primary page (paper, model card, repository README, official docs) was fetched. `documented (summary)` = the fetch tool summarised it. `documented (search)` = only a search snippet or third-party page; weakest. `code-inspected` = this repository, or the probe in 7.3. `assumption` = my inference, untested.

## 0. Summary of what to do

The existing pipeline already has most of the right shape (plan, retrieve, verify references (N085), generate, verify, correct). The survey finds these gaps, ranked by expected effect on the user's test set:

1. **Lexical retrieval misses diacritic-less Vietnamese.** The knowledge index uses `fts5 tokenize='unicode61'` (`reference_retrieval.py:267`). Measured: "hau", "pho" and "dong" return 0 hits for "hầu đồng phở" (7.3). This is the cheapest, most certain fix for the typo and missing-diacritic cases.
2. **No reference cleaning and no leak check exist** (no watermark/OCR code or note beyond the N003 prohibited-groups list). References with watermarks or text are the user's stated case. Add ingest-time cleaning and a post-generation leak check (section 5).
3. **Verification of multi-person attribute binding** should be done per person on SAM 3 crops, not on the whole image with a 2B VLM (sections 3, 4).
4. **No published automatic judge is validated for Vietnamese culture.** CUBE, CulturalFrames and CuRe do not cover Vietnam, and the best VLM metric reaches only about 0.30 Spearman against humans (section 8). A reference-grounded judge plus a pre-registered Vietnam human set is the only defensible route.
5. **Models:** keep FLUX.2 Klein 4B for 8 GB and Qwen-Image-2.1 for H200 as planned. Do not adopt FLUX.1-based identity adapters or BAGEL/OmniGen2/HunyuanImage as primary editors.

## 1. Retrieval-augmented generation (R-258, R-110)

| Candidate | Primary source | How it picks references | How it injects them | Copy / text / watermark / face handling | Licence, cost, fit | Evidence |
|---|---|---|---|---|---|---|
| ImageRAG (ICLR 2026) | arXiv 2502.09411 (v2 html) | Generate first; a VLM (GPT-4o) answers a yes/no "does the image match" question; if no, lists missing concepts and writes one standalone caption per concept; CLIP ViT-B/32 cosine over a 350K LAION subset; no threshold (all hits > 0.26); GPT re-rank of top 3 only "slightly better" | Prompt template "According to these examples of c1:img1,…, generate p"; OmniGen up to 3 images; SDXL IP-Adapter Plus scale 0.5 and FLUX schnell + OminiControl use 1 image | Paper does not discuss copying. Unrelated refs: model "relies almost exclusively on the text". CLIP retrieval cannot help counting. VLM can accept a wrong word sense. Models "struggle to reproduce text even when provided with text references". Iteration to confirm alignment is optional | CoT 10 to 30 s, 3 GPT calls about $0.01 to 0.05; retrieval sub-second. GPTScore iNaturalist OmniGen 0.07 to 0.56, FLUX 0.07 to 0.31; reference objects present in 92%, 90%, 84% of outputs (user study, 67 participants). Training-free, so fits any editor | documented (summary) |
| RealRAG (ICML 2025) | arXiv 2502.00848 | Retriever trained with self-reflective contrastive loss: the negative is the database image nearest to the generator's own output, so it retrieves what the generator lacks | Autoregressive models take the image directly; diffusion models via ControlNet branch (training unclear) | Copying and memorisation not discussed; no failure cases shown; table inconsistencies noted by the fetcher | Needs a trained CLIP-head MLP; compute not reported; human study of 26 | documented (summary) |
| Re-Imagen (2022) | arXiv 2209.14491 (PDF too large to fetch; abstract-level only) | Retrieves (image, text) pairs from an external multimodal store | Trained with interleaved classifier-free guidance | Authors note low-quality retrieved images hurt, multi-entity prompts still fail; whether neighbours are corrupted to prevent copying was not verified | Imagen-specific, trained; not reusable | documented (search) |
| FLUX Redux / IP-Adapter style | Runware docs and community guides | Caller supplies one image | Redux has no weight parameter and the text prompt has no effect; output "keeps the look, palette and composition" | No source documents text or watermark leakage; closeness to the reference is the likely copy risk | FLUX.1-family adapter; not FLUX.2 | documented (search); leakage = assumption |
| Native multi-reference editors (Klein, Qwen-Image-2.1) | Klein card; Qwen-Image-2.1 card; N072, N073 | Our own retrieval picks the references | References passed as ordered image inputs; Klein "up to 4" per BFL guide (N072); Qwen-Image-2.1 "up to 10" | Not documented; N058 gives BFL prompt wording that asks to keep features unchanged | Apache-2.0 (Klein 4B); fits our existing adapters | documented; leakage = assumption |

Cross-checks from agent papers: T2I-Copilot found that adding RAG-Diffusion lowered VQAScore by 3.43% and IP-Adapter by 0.39% (arXiv 2507.20536, documented (summary)). So references do not reliably help, which supports our N085 reference verification stage.

**Findings that matter for us:**

- No surveyed paper solves copying of reference text, watermarks or faces. ImageRAG and RealRAG never mention it. The only defence is our own: clean references (section 5) and check outputs (section 5). N003 already lists `watermark`, `signature`, `unbound_text`, `unbound_logo`, `person_identity` as prohibited transfer groups (code-inspected), so the policy exists; the detector does not.
- ImageRAG's key idea we lack: **retrieve after seeing the failure, for the missing concept only.** Our flow retrieves before the first generation from the planner's keywords.

**Ranking:** (1) trial ImageRAG-style retrieve-on-failure as a repair step that reuses the verifier's missing-concept output and our KB (no new model); (2) keep pre-generation retrieval as is; (3) reject RealRAG and Re-Imagen (trained, generator-specific); (4) reject Redux/IP-Adapter conditioning (no prompt control, FLUX.1 family).

## 2. Instruction and reference editing models (R-110, R-259)

Benchmarks: GEditBench v2 (arXiv 2603.28547; 1,200 real-user examples, 23 tasks; **multi-image tasks excluded** because open VLM judges handle many images poorly): overall Elo Nano Banana Pro 1,096, Seedream 4.5 1,089, GPT Image 1.5 1,071, **FLUX.2 klein 9B 1,039 (top open)**, **Qwen-Image-Edit-2511 1,038**, BAGEL 851 (lowest; high consistency but low instruction following, i.e. under-editing). documented (summary). An Artificial Analysis open-weights board reportedly ranks Qwen-Image-2.1 first, then HunyuanImage 3.0 Instruct, Qwen-Image-Edit-2511, FLUX.2 klein 9B (search snippet only; unverified).

| Model | Source | Licence | Size, VRAM, speed | References | Notes | Fit | Evidence |
|---|---|---|---|---|---|---|---|
| FLUX.2 klein 4B | HF card | Apache-2.0 | 4B; "fits ~13GB"; 4 steps, guidance 1.0; "under a second" | multi-reference, max not stated (BFL guide: 4, N072) | "text rendered may be inaccurate"; "not able to provide factual information" | 8 GB only with the project's GGUF/offload path, unqualified (N074) | documented |
| FLUX.2 klein 9B (and 9B KV) | HF metadata; N072, N081 | FLUX Non-Commercial (card gated) | 9.08B; 37.1 GiB peak in a vLLM-Omni recipe (N072) | up to 4 | KV variant caches reference attention | H200 yes; 8 GB no | documented (via N072) |
| Qwen-Image-2.1 | HF card | `qwen-research` ("other"); terms not shown on the card | 7B visual generation component; 40 steps; no VRAM stated; CPU offload shown | "up to 10"; masks and circle annotations; identity preservation | No language list, Vietnamese not mentioned; RGBA output | H200 (current plan); 8 GB unqualified | documented (summary) |
| Qwen-Image-Edit-2511 | HF card | Apache-2.0 | 20.43B params (about 41 GB bf16, computed); 40 steps, true_cfg 4.0 | 2 shown; "multi-person" consistency improved | Less drift, integrated LoRAs | H200 secondary; community GGUF exists (8 GB unqualified) | documented (summary); size = computed |
| FLUX.1 Kontext dev | arXiv 2506.15742; HF metadata | "other" (gated) | 11.9B; 3 to 5 s per 1 MP (paper) | **one context image** | Multi-turn artefacts accumulate; sometimes ignores instructions | Not for multi-reference | documented (summary) |
| Step1X-Edit v1p2 | HF card | Apache-2.0 | 12.4B; needs forked diffusers | single image in example | Thinking + reflection modes: GEdit G_O 7.58, KRIS 60.93 vs Qwen-Edit-2509 7.56, 56.15 | H200; the pattern is the interest | documented (summary) |
| OmniGen2 | HF card | Apache-2.0 | 3.97B; about 17 GB native, about half with CPU offload, under 3 GB with sequential offload (slow) | in-context, inputs referred by number | "best with English prompts"; small or blurry inputs degrade | Only candidate that runs on 8 GB by documentation, but weak | documented (summary) |
| BAGEL-7B-MoT | HF metadata; GEditBench v2 | Apache-2.0 | 14.7B total | n/a | Lowest Elo (851); under-edits | Reject | documented (summary) |
| LongCat-Image-Edit | HF card | Apache-2.0 | about 18 GB with CPU offload; 50 steps, guidance 4.5 | not stated | Chinese-English text editing needs quoted text; Elo 1,111 (search) | H200 only | documented (summary) |
| HunyuanImage-3.0-Instruct | HF card | "other" | 80B total, 13B active; **at least 8 x 80 GB** | up to 3 | CoT prompt rewriting | Not on one H200 | documented (summary) |
| JoyAI-Image-Edit-Plus | HF card | Apache-2.0 | 16B transformer + Qwen3-VL-8B encoder; 30 steps | multiple, max not stated | No benchmarks on the card | Watch only | documented (summary) |
| Boogu-Image-0.1-Edit-Turbo | HF metadata only (arXiv 2607.13125 not read) | Apache-2.0 | 10.3B | not read | Not evaluated here | Not assessed | documented (search) |

**Gaps in the documentation:** none of the model cards documents Vietnamese text rendering (diacritics such as "Phở Bò Gia Truyền"), multi-person attribute binding, or identity preservation figures for Vietnamese faces. GEditBench v2 excludes multi-image tasks and reports no cultural or non-English split. These must be measured on our own set.

**Ranking and effect on the pipeline:**

1. Keep **Klein 4B (8 GB)** and **Qwen-Image-2.1 (H200)** as planned: Klein 4B is the only Apache-2.0 multi-reference model near the 8 GB envelope; Qwen-Image-2.1 is the only open model with documented 10 references and a mask/annotation interface. Neither fit is qualified (N074). No replacement is justified by the evidence.
2. Trial **Qwen-Image-Edit-2511** (Apache-2.0) as a second H200 editor, and **Klein 9B KV** for multi-reference speed, behind the existing adapter interface. Both add a licence-clean fallback if the `qwen-research` terms are a problem (unknown 1).
3. Take the **Step1X-Edit v1p2 thinking and reflection pattern** as a design reference: it reports gains on KRIS-Bench (60.93 vs 56.33 base) from reasoning before and reviewing after the edit. Our VLM planner and verifier already do this outside the editor, so no model change is needed.
4. Reject BAGEL, OmniGen2 (as primary), Kontext dev (one reference), HunyuanImage-3.0 (hardware).

## 3. Multi-subject attribute binding and identity (R-258 "multi-person", R-259 identity)

| Method | Source | What it needs | Multi-subject | Licence | VRAM | Fit for FLUX-class on 8 GB | Evidence |
|---|---|---|---|---|---|---|---|
| Training-free regional prompting | arXiv 2411.02395 | Region masks plus per-region prompts; attention mask over image and text tokens; base-prompt blend factor | Yes (speed tested to 16 masks) | n/a (method) | Tested on A800 80 GB; no absolute figure | FLUX.1-dev only. Authors tune the blend factor, injection steps and blocks **by hand per sample**; "more masks, harder balance"; seams; **no quantitative binding evaluation** | documented (summary) |
| MS-Diffusion | arXiv 2406.07209 (ICLR 2025) | Layout boxes plus subject images; grounding tokens and a resampler; layout-restricted cross-attention | Yes | not checked | not checked | Personalises given subjects; does not bind textual attributes; base model not verified | documented (search) |
| PuLID-FLUX v0.9.1 | GitHub ToTheBeginning/PuLID | One face image; InsightFace features | **No native multi-ID** (a third party pairs it with regional prompting) | Code Apache-2.0; weights licence not stated | 16 GB with optimisation; 12 GB demo; FP8 path | FLUX.1-dev; not FLUX.2; InsightFace weights are non-commercial (search) | documented (summary) |
| InfiniteYou-FLUX | GitHub bytedance/InfiniteYou; arXiv 2503.16418 | One ID image; InfuseNet residual injection | No multi-ID described | Code Apache-2.0; **model CC BY-NC 4.0** | about 43 GB bf16; 30 GB offload; 24 GB 8-bit; **16 GB both** | Not on 8 GB; FLUX.1-dev; "face copy-pasting" is the problem its training targets | documented (summary) |
| UNO | GitHub bytedance/UNO | Reference images, up to the examples' two | Yes (2 shown) | Code Apache-2.0; base follows FLUX.1-dev | 16 GB with fp8 + offload | FLUX.1-dev; weaker generalisation (authors) | documented (summary) |
| Native editors | cards in section 2 | Reference images in the prompt | Qwen-Edit-2511: improved multi-person consistency; Qwen-Image-2.1: up to 10 references; Klein: multi-reference | see section 2 | see section 2 | Already our route | documented |

Repository evidence: with the pinned Gemini Flash Lite, four ordered references were not mapped to their slots (N051/N018), and multi-reference spatial assignment is a recorded weakness (N086), both `code-inspected`/observed. So reference-to-person assignment must be verified, not assumed, for any editor.

**Reading for our cases** (e.g. extra case 21, "two girls, one in a red áo tứ thân and one in a purple áo ngũ thân", and note case c.2):

- None of the adapters targets FLUX.2 or fits 8 GB next to the planner; all are single-ID or two-reference; three are non-commercial. **Reject all FLUX.1-based identity adapters.**
- The most reliable lever is not a generator change but **per-person decomposition and verification** (assumption, supported by GenArtist's use of detector boxes plus SAM localisation for verification): generate with all people described, run SAM 3 to get one mask per person, crop each, and ask the VLM one attribute question per crop with the matching KB reference attached. A 2B VLM can answer a crop-level yes/no far more reliably than a whole-scene binding question (assumption; Idea2Img reports a 13B open VLM judging poorly, section 4). On failure, repair the one person with a mask-bound edit (existing path).
- Regional prompting is a trial for H200 only, and only if a Klein attention hook exists (assumption; Klein's text encoder differs from FLUX.1's).

**Ranking:** (1) adopt crop-level binding verification plus mask-bound per-person repair; (2) trial regional attention masks on Klein or Qwen (H200); (3) reject PuLID, InfiniteYou, UNO, MS-Diffusion for production.

## 4. Agentic plan, generate, verify, repair loops (R-110, R-260)

| System | Source | What it verifies and with which judge | Retry bound | Result | Cost / limits | Evidence |
|---|---|---|---|---|---|---|
| GenArtist | arXiv 2407.05600 (NeurIPS 2024) | GPT-4V checks objects, attributes, positions, relations, background, style, aesthetics; an object detector's boxes are added to its prompt; Grounding DINO and SAM for localisation | **No fixed maximum**; a tree with backtracking to sibling tools; branching limit for early stop (binary tree in experiments) | T2I-CompBench Color 0.8482 vs DALL-E 3 0.7785; Complex 0.4499 vs 0.3773 | Cost not reported; depends on the MLLM; tiny objects and localisation errors | documented (summary) |
| T2I-Copilot | arXiv 2507.20536 (ICCV 2025) | gpt-4o-mini scores 6 aesthetic + 4 alignment sub-fields 0 to 10; stop at average above 8.0 | **MAX_regen_count = 3**; returns the last image | GenAI-Bench VQAScore 0.813 (human-in-loop 0.839) vs FLUX.1-dev 0.745; Imagen 3 0.839 | 1.41x GenArtist's cost; logical negation hardest; editing models struggle with rearrangement, style transfer, lighting | documented (summary) |
| Idea2Img | arXiv 2310.08541 (ECCV 2024) | GPT-4V scores N drafts 1 to 10 against the idea (counts, attributes, entities), picks one, writes feedback; memory of past prompts, images and feedback | **T = 3** | User preference SDXL 13.5% manual to 29.8% (round 1) to 56.7% (iterated); stronger generators gain more | **LLaVA-1.5-13B performed poorly as judge**; selecting among similar drafts is hard | documented (summary) |
| Step1X-Edit v1p2 | HF card | Model-internal thinking and reflection | internal | KRIS 60.93 with both | Needs forked diffusers | documented (summary) |

**Verifiers (which are reliable for cultural details?):**

| Metric | Evidence of reliability | Weakness for our case | Evidence |
|---|---|---|---|
| VQAScore | GenAI-Bench (1,600 prompts, over 15K human ratings): pairwise accuracy 64.1 (image) vs CLIPScore 50.8; Pearson 49.9 vs 16.4; best-of-n ranking by VQAScore improves human ratings more than PickScore, HPSv2, ImageReward (paper claim) | Authors: weak on fine-grained detail. Depends on the VLM knowing the entity | arXiv 2406.13743; documented (search) |
| TIFA / DSG | TIFA: 4K prompts, 25K questions, 12 categories; DSG: atomic question graph with dependencies to cut question hallucination and inconsistent answers | Reliability limited by the question generator and VQA model; TIFA models still fail counting, spatial, composition; a Dec 2025 critique says VQA methods struggle with unusual perspectives | arXiv 2303.11897, 2310.18235; documented (search) |
| GenEval | Detector-based check of co-occurrence, position, count, colour; "strong human agreement" claimed without numbers in the abstract | Object-detector based, so a closed object vocabulary (assumption; the abstract does not name the detector). Useless for "áo tứ thân" | arXiv 2310.11513; documented (summary) |
| VIEScore, UnifiedReward | CulturalFrames: alignment Spearman 0.30 and 0.31 vs human-human 0.38; overall 0.31 vs 0.42; CLIPScore worst; TIFA lower; VQAScore evaluated, numbers not read | Weak even on 10 countries that exclude Vietnam | arXiv 2506.08835; documented (summary) |
| CuRe scorers | No quantitative scorer "surpasses rho = 0.51" for perceptual similarity; alignment 0.38 to 0.42 | Same | arXiv 2506.08071; documented (summary) |

**Conclusion for cultural details:** none of these is validated for Vietnamese entities, and CUBE authors state DSG and FID are "insufficient" for cultural representation. A small VLM that does not know "áo ngũ thân" cannot judge it from text alone (assumption; N029 records the project's VLM multilingual weakness, code-inspected). The workable design is **reference-grounded verification**: judge a crop against the KB reference of the same entity (visual similarity from an image embedding plus a VLM yes/no with the reference attached), not open-world VQAScore.

**Ranking:**

1. Adopt a bounded loop: verify, then at most R repairs where R is a profile value (T2I-Copilot and Idea2Img use 3; GenArtist uses none). Our existing Haiku escalation and the "never pass unverified" rule already exceed these papers' discipline.
2. Adopt best-of-n ranked by a VQAScore-style yes-probability as a cheap pre-filter only; keep reference-grounded checks as the gate.
3. Trial a learned pairwise consistency judge: GEditBench v2's PVC-Judge (8B, Qwen3-VL-8B LoRA) reports 81.82 accuracy vs GPT-5.1 76.89 on 3,506 expert pairs. Weight availability and licence were not checked.
4. Reject full GenArtist-style tool zoos; our adapters already cover the tools.

## 5. Reference cleaning and leak checks (R-258 "references with watermarks or text")

**Detect text:**

| Candidate | Source | Licence | Notes | Evidence |
|---|---|---|---|---|
| Surya | GitHub datalab-to/surya | Code Apache-2.0; weights modified OpenRAIL-M, free for research, personal use and startups under $5M | "90+ languages", **Vietnamese included, 73.2% in its own 91-language benchmark** (average 87.2%); returns bbox, 4-point polygon, confidence; about 5 pages/s on RTX 5090 with vLLM | documented (summary) |
| PaddleOCR 3.7.0 | GitHub PaddlePaddle/PaddleOCR | Apache-2.0 | PP-OCRv5 multilingual about 2M params, "109 languages", **Vietnamese not named**; PP-OCRv6 covers 46 Latin-script languages, Vietnamese not individually listed; PaddleOCR-VL 0.9B | documented (summary); Vietnamese = assumption until tested |
| Florence-2-large | HF microsoft/Florence-2-large | MIT | 777M; OCR with regions is a documented task of this family (not re-read here) | documented (search); task use = assumption |
| The VLM planner itself | existing | n/a | Qwen 3.x VLMs read text, but diacritic accuracy on a 2B model is unmeasured | assumption |

**Detect watermarks and logos:** open detectors exist but none was evaluated here: `corzent/yolo11x_watermark_detection` (MIT), `prithivMLmods/Watermark-Detection-SigLIP2` (Apache-2.0, **classification only, no localisation**), several YOLO models under AGPL-3.0 (copyleft; check fit), `qwertyforce/watermark_detection` (CC BY-SA 4.0, classifier). Training data in the cards: `bastienp/visible-watermark-pita`, `qwertyforce/scenery_watermarks`. documented (search). **SAM 3 with a concept prompt ("watermark", "logo", "text")** is the in-stack alternative (we already host it; weights licence "other", gated); whether it segments faint watermarks is an assumption to test.

**Subject-only references:** use SAM 3 to mask the needed subject and crop to its bounding box, so a watermark or caption outside the box never reaches the editor. If the overlay lies inside the subject mask, mask it for inpainting (section 6) or drop that reference. This replaces cleaning by default and avoids inpainting artefacts (assumption).

**Check an output for leaked text, logos, faces or copied regions:**

| Check | Tool | Evidence |
|---|---|---|
| Strings: OCR the output and the references; any string present in a reference but absent from the request is a leak | Surya/PaddleOCR | assumption (design) |
| Logo or watermark on the output | Same detector as ingest; must return no hit | assumption |
| Copy of a reference | SSCD (MIT code, archived 2023-10-31; 512-d, 1024-d for the large model; for `sscd_disc_mixup` cosine above 0.75 means copy with about 90% precision) | documented (summary); the threshold is for whole-image copies, so run it on tiles (assumption) |
| Our own DINO service (N065) | Tile-level DINOv2/v3 similarity against each reference | code-inspected (service exists; this use not tested) |
| Face copying | A face-embedding similarity against reference faces; InsightFace weights are non-commercial research only (code MIT) (search); the Kontext paper used AuraFace similarity | documented (search) |

**Ranking:** (1) adopt ingest-time flagging (OCR boxes, watermark boxes, SAM 3 prompt masks) stored with the asset, once per asset so it scales to tens of thousands; (2) adopt subject-crop references; (3) adopt a post-generation leak check using the same detectors, plus tile-level DINO similarity; (4) trial SSCD only if DINO tiles prove noisy. Replaces nothing; adds an "asset hygiene" stage before indexing and a "leak" verdict after generation. None of the leak checks can be read as proof: they reduce, not remove, false passes.

## 6. Watermark and logo removal in one pass (R-260)

| Family | Examples | Evidence | Failure modes |
|---|---|---|---|
| Dedicated networks | SLBR, SplitNet, WDNet, WMFormer++ (CLWD mask F1 0.8769 vs SLBR 0.8234, WDNet 0.7240), PatchWiper (ACM MM 2025, real-world PRWD set), MorphoMod (arXiv 2502.02676, CVPRW 2026; "up to 50.8% improvement", CLWD, LOGO series, Alpha1) | documented (search) | Trained on synthetic overlays; PatchWiper reports SLBR trained on CLWD **fails on a real-world image**; code and licences not checked; mostly small-resolution training |
| Mask + inpainting | LaMa, SDXL inpainting, FLUX.2 Klein native mask (ours) | documented (search) for LaMa; code-inspected for ours (N073, N035) | LaMa invents structure ("superfluous windows"); competing methods leave remnants when transparency varies (arXiv 2312.14383) |
| Instruction editors | Qwen-Image-Edit-2511, Klein ("remove the watermark") | Vendor pages only; **no independent benchmark found** | Whole-frame drift (N086 records a weak single-run Qwen-Image 2.1 signal); no outside-mask guarantee, so preservation must be checked |

I found no 2026 diffusion method that clearly beats the dedicated networks on the standard benchmarks, and none that reports failure cases for large, semi-transparent, tiled watermarks. Documented hard cases from vendor and community guidance: tiled semi-transparent marks, marks across faces or fine texture, logos on busy backgrounds, halos and repeated texture after removal (all documented (search); treat as anecdotal).

**Recommended single-attempt design (assumption; nothing tested):**

1. Detect: watermark detector or SAM 3 concept mask, union with OCR boxes inside it; dilate by a profile value.
2. Edit: one mask-bound call through the existing native-mask editor (Klein) with a prompt that names no new content. If the region is large, use the instruction editor instead and rely on the checks below.
3. Verify (not an edit, so "one attempt" is kept): detector and OCR must find nothing inside the region; outside-mask preservation by the N066 metrics, or the `deterministic_composite` exception (N035); a crop-level VLM question "any logo or text remains?".
4. If verification fails, return the best image labelled not passed (R-260), not a second removal.

**Ranking:** (1) adopt the mask-bound design above; (2) trial LaMa as a CPU/low-VRAM baseline and one dedicated network (WMFormer++ or PatchWiper if code and licence allow) against Klein mask edit on the Bernie case plus 10 synthetic watermarks; (3) reject instruction-only removal as the default because outside-mask preservation is unproven. Note a rights question (unknown 3).

## 7. Knowledge base at tens of thousands of entities (R-260)

### 7.1 Embedding candidates

| Model | Source | Licence | Size, dims | Languages | Notes | Evidence |
|---|---|---|---|---|---|---|
| Qwen3-Embedding-0.6B (current) | N015, N059 | Apache-2.0 (project note) | text only | multilingual | Index text is whole canonical JSON, about 3.7% semantic (N076) | code-inspected |
| Qwen3-VL-Embedding-2B | HF card | Apache-2.0 | 2B; 2048-d, MRL 64 to 2048; 32K context | "30+ languages", **Vietnamese not mentioned** | One space for text, image, text+image; MMEB-V2 overall 73.2 (8B: 77.8, first) ; English instructions help 1 to 5% | documented (summary) |
| jina-clip-v2 | HF card, arXiv 2412.08802 | **CC BY-NC 4.0** | 865M; 1024-d, MRL to 64; 512 px | 89 languages, **Vietnamese `vi` listed** | Needs `trust_remote_code`; no XM3600 scores on the card | documented (summary) |
| SigLIP 2 so400m | HF metadata, arXiv 2502.14786 | Apache-2.0 | 1.14B (HF metadata); sizes B to g | multilingual by design; **per-language Vietnamese results not read** | Image-text and image-image in one family | documented (search) |
| bge-m3 | HF card | MIT | max length 8192 | "100+ languages"; Vietnamese not named | Dense + sparse + ColBERT multi-vector in one model; example hybrid weights 0.4/0.2/0.4 | documented (summary) |
| EmbeddingGemma 2 | N060 | see N060 | already pinned | | Second text backend in the repo | code-inspected |
| DINOv2/v3 | N065 | n/a | image-image only | n/a | Already a service | code-inspected |

### 7.2 Design proposals (all assumption unless marked)

- **Entity records, not JSON blobs.** One short document per entity per alias (Vietnamese with and without diacritics, English, Chinese, Japanese, Korean, Thai, French) plus a visual description. N076 already shows the semantic share is 3.7%; this follows from it.
- **Two channels:** text to entity (dense multilingual plus lexical), image to entity (SigLIP 2 or Qwen3-VL-Embedding for retrieving and de-duplicating references; DINO for verification similarity).
- **Scale arithmetic (computed):** 50,000 vectors x 1,024 dims x 4 bytes = about 205 MB; exact (flat) cosine search over that is cheap on CPU, so **no approximate index is justified until the base is in the millions** (assumption on latency; no benchmark run). Keep ANN (HNSW, FAISS) as a configurable option only. I did not fetch the HNSW or FAISS papers.
- **Retrieval calibration:** keep the N059 approach (threshold on raw top-1 cosine from a labelled no-match set).

### 7.3 Query normalisation: a measured defect in the current lexical channel

Documented: SQLite FTS5 `unicode61` defaults to `remove_diacritics=1`, which does **not** remove diacritics from a codepoint that carries more than one (the manual's example is U+1ED9 "o with circumflex and dot below"); value 2 fixes that; the `trigram` tokenizer supports `remove_diacritics 1` but matches no query shorter than 3 characters (sqlite.org/fts5.html).

Code-inspected: the repo creates the index with `tokenize='unicode61'` (`reference_retrieval.py:266-267`), i.e. the default.

Probe (stdlib `sqlite3` 3.49.1, in-memory, project `.venv`, indexed text "hầu đồng áo ngũ thân khăn đóng phở bò"), matches per query:

| Query | `unicode61` (repo) | `unicode61 remove_diacritics 2` | `trigram remove_diacritics 1` |
|---|---|---|---|
| hau | **0** | 1 | 1 |
| dong | **0** | **0** | **0** |
| ngu / than / khan | 1 | 1 | 1 |
| pho | **0** | 1 | 1 |
| bo | 1 | 1 | 0 (shorter than 3) |

Reading: Vietnamese letters such as ầ, ồ, ở carry two marks and are not folded by the default; "đ" is not a combining mark and is not folded by any option. So "hau dong", "pho" and "dong" miss "hầu đồng", "phở", "đồng" in the lexical channel. The dense channel may still recover some, but the fusion then depends on one channel only. A Python fold (map đ/Đ to d/D, NFD, drop category Mn) applied to **both index text and query** gave "hau dong ao ngu than khan dong pho bo Hon Trong Mai" on the same text. This is `code-inspected` (probe) and does not measure retrieval quality.

**Typos and Telex slips:**

- Use the planner's keyword step first (it is already multilingual).
- Add an edit-distance fallback over the alias list, and a trigram lexical index for substring tolerance. The Vietnamese diacritic-restoration literature (a ViT5 fine-tune `nrl-ai/vn-diacritic-vit5-base`; MT-based restoration at 97.32% accuracy phrase-based vs 96.15% neural, arXiv 1709.07104) is available if folding proves insufficient. documented (search); quality on our queries untested.

**Ranking:** (1) adopt fold-on-both-sides plus `remove_diacritics 2` (or trigram) now, with a regression set built from the 16 keywords and typo variants; (2) adopt alias-level entity records (N076 direction); (3) trial Qwen3-VL-Embedding-2B or SigLIP 2 for image-text retrieval against the current text encoder plus DINO, and bge-m3 as a dense+sparse hybrid, on one labelled set; (4) reject jina-clip-v2 unless unknown 1 confirms non-commercial scope; (5) reject ANN at this scale.

## 8. Evaluation of cultural accuracy and judge agreement (R-110, R-258)

| Benchmark | Source | Scope | Judging | Vietnam | Evidence |
|---|---|---|---|---|---|
| CUBE | arXiv 2407.06863 | 8 countries x cuisine, landmarks, art; CUBE-1K 1,000 prompts; CSpace about 300K artefacts | **Humans only** (3 raters per country pool); authors call DSG and FID "insufficient"; high agreement for relevance (95 to 100% majority), **low for faithfulness and realism in some countries** (France faithfulness alpha 0.09) | **No** | documented (summary) |
| CulturalFrames | arXiv 2506.08835 | 983 prompts, 10 countries, 5 domains; 3,637 images; over 10K annotations; expectations missed about 44% | Metric comparison: best VLM metrics about 0.30 Spearman vs human-human 0.38 | **No** | documented (summary) |
| CuRe | arXiv 2506.08071 (ICCV 2025) | 300 artefacts, 32 categories, 6 axes, 64 countries | Embedding and VLM scorers; none above rho 0.51 | Not confirmed (appendix unread) | documented (summary) |
| Rice-VL, SEA-VL, VMMU, Cultural Moment | various | Understanding (VQA, grounding, video), not generation; Rice-VL covers ASEAN incl. Vietnam; VMMU uses o3 with human verification | LLM judges | Yes (understanding only) | documented (search) |
| GEditBench v2 | arXiv 2603.28547 | Editing, 1,200 examples, 23 tasks | PVC-Judge accuracy 81.82 vs GPT-5.1 76.89; Elo vs Arena Spearman 0.929 | n/a | documented (summary) |
| GenAI-Bench | arXiv 2406.13743 | 1,600 compositional prompts | VQAScore vs human, section 4 | n/a | documented (search) |

I found **no text-to-image benchmark with Vietnamese entities and judge-human agreement numbers.**

**Human-agreement method (proposal, assumption):**

- Pre-register rubric and pass rule per case (the 16 keywords, 13+14 prompts, 37 extra cases). Two Vietnamese-reading raters per item, a third for ties.
- Report inter-rater agreement (Krippendorff alpha or Cohen kappa) and treat **human-human correlation as the ceiling** (0.38 to 0.42 in CulturalFrames); report judge-human Spearman and, more importantly, **false-pass rate with an exact binomial bound** (R-075, 5%), using the N059 sample-size logic.
- Report per-dimension (entity correctness, attribute binding, count, text legibility, preservation, leak).
- CUBE, CulturalFrames and CuRe are sanity checks for non-Vietnam culture only, not acceptance evidence.

**Ranking:** (1) adopt the pre-registered Vietnam set with a judge-agreement table (R-260 already asks for automatic, PM/agent and user verdicts; add agreement statistics); (2) trial CuRe-style prompt ladders (name only, then name + category, then name + region) on our 16 keywords to measure how much retrieved references add; (3) reject any single off-the-shelf score (CLIPScore, GenEval, VQAScore alone) as the cultural gate.

## 9. Adopt / trial / reject (one page)

| # | Item | Verdict | Replaces or adds | Basis |
|---|---|---|---|---|
| 1 | Fold diacritics (đ, NFD) on index and query; FTS5 `remove_diacritics 2` or trigram | **Adopt** | Fixes `tokenize='unicode61'` in `reference_retrieval.py:267` | documented + probe |
| 2 | Alias-level multilingual entity records | **Adopt** | Replaces whole-JSON embedding text (N076) | code-inspected |
| 3 | Ingest-time reference hygiene (OCR boxes, watermark boxes, SAM 3 masks) and subject-crop references | **Adopt** | Adds a stage before indexing; no equivalent today | assumption (design), tools documented |
| 4 | Post-generation leak check (OCR strings, watermark detector, tile-level DINO) | **Adopt** | Adds a verifier dimension | assumption (design) |
| 5 | Crop-level per-person attribute verification on SAM 3 masks, with the matching KB reference attached | **Adopt** | Replaces whole-scene binding questions for multi-person cases | assumption, supported by GenArtist's detector-assisted verification |
| 6 | Bounded verify-repair loop with profile-valued retry count (papers use 3) | **Adopt** | Aligns existing loop with literature | documented (summary) |
| 7 | Mask-bound watermark removal with detector/OCR/preservation verification | **Adopt** | Uses existing Klein mask edit and N035 composite | assumption |
| 8 | Pre-registered Vietnam eval set plus judge-agreement report | **Adopt** | Extends R3-E2E / R-260 report | documented (summary) |
| 9 | ImageRAG-style retrieve-on-failure (missing-concept query) | Trial | Adds a repair step; keeps pre-retrieval | documented (summary) |
| 10 | Qwen3-VL-Embedding-2B or SigLIP 2 for image-text retrieval; bge-m3 hybrid | Trial | Could replace Qwen3-Embedding-0.6B + DINO retrieval role; forces re-index | documented (summary) |
| 11 | Qwen-Image-Edit-2511 (H200, Apache-2.0); Klein 9B KV | Trial | Licence-clean second editor / faster multi-reference | documented (summary) |
| 12 | LaMa and one dedicated watermark network as baselines vs Klein mask edit | Trial | Baseline comparison only | documented (search) |
| 13 | Regional attention masks for multi-subject (H200 only) | Trial | Optional generator-side binding | documented (summary); Klein support = assumption |
| 14 | Learned pairwise consistency judge (PVC-Judge class) | Trial | Candidate preservation/consistency judge | documented (summary) |
| 15 | Best-of-n ranked by VQAScore-style probability | Trial | Pre-filter only, never the gate | documented (search) |
| 16 | RealRAG, Re-Imagen | Reject | Trained, generator-specific | documented (summary/search) |
| 17 | PuLID-FLUX, InfiniteYou, UNO, MS-Diffusion | Reject | FLUX.1 only, 12 to 43 GB, single or two IDs, several non-commercial | documented (summary) |
| 18 | FLUX Redux / IP-Adapter conditioning | Reject | No prompt control, copies the reference look | documented (search) |
| 19 | BAGEL, OmniGen2 (primary), Kontext dev, HunyuanImage-3.0-Instruct | Reject | Quality, one reference, or 8 x 80 GB | documented (summary) |
| 20 | CLIPScore, GenEval, or any single score as the cultural gate | Reject | Not valid for Vietnamese entities | documented (summary) |
| 21 | ANN index at tens of thousands of vectors; jina-clip-v2 (CC BY-NC) | Reject (until unknown 1 or scale changes) | Exact search is enough | computed + documented |

## 10. Not checked, not run

- Nothing was executed except the SQLite probe in 7.3. All model, library and benchmark behaviour above is `documented` or `assumption`, never tested.
- Not read in full: Re-Imagen PDF (too large), arXiv appendices for CuRe and CulturalFrames, the Boogu paper, SigLIP 2 per-language tables, HNSW and FAISS papers, VQAScore's own paper (only the GenAI-Bench paper's summary).
- Gated cards not read: FLUX.2 klein 9B, FLUX.1 Kontext dev, Qwen-Image-2.1 licence text, SAM 3 card.
- The Artificial Analysis ranking and the Magic Hour Elo came from search snippets only.
- No licence was legally reviewed; "non-commercial" statements come from card metadata or snippets.
- No pins (commit or revision) recorded.
