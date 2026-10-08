# N066 Automatic exterior-preservation checks for full-regeneration editors

Status: research complete for the questions below; several cells `unconfirmed`. Updated 2026-10-08. Owner: delegated researcher (Sonnet 5.5). Supersedes: none. Related: [N064](N064-precision-formats-and-vision-embedding-serving.md); `tasks/STATUS.md` lines on N3/N4.

## Question and purpose

- Q1: how do benchmarks and editor papers measure unedited-region preservation, and which measures agree with humans?
- Q2: which methods tolerate sub-pixel or global colour shifts but still catch content changes?
- Q3: what do VLM or learned judges achieve on "was anything outside the region changed", and how to combine them with a cheap gate?
- Q4: ranked candidate checks, calibration size, per-route options, and whether a reliable check is realistic.
- Used by: the redesigned N4 preservation metric, the per-route preservation policy (off, report-only, gate) and the `deterministic_composite` decision.
- Repo check: `docs/note/` contains no N059, N060 or `tasks/R3_BOUNDED_DRIFT_TASK.md` on main; prior failure facts below come only from the task brief and `tasks/STATUS.md`.

## Sources and evidence

All accessed 2026-10-08 through a fetch tool that returns a model-written summary of the page, not verbatim text. Every number below should be re-checked on the page before a release decision. Evidence type: documentation (paper or README) unless noted. `Partial` means the tool said part of the page was not read.

| ID | Source (version) | Read |
|---|---|---|
| S1 | PIE-Bench / Direct Inversion, https://arxiv.org/abs/2310.01506 (html) | Partial (last 7.5K chars unread) |
| S2 | MagicBrush, https://arxiv.org/abs/2306.10012 | Full as summarised |
| S3 | EditBench (Imagen Editor), https://arxiv.org/abs/2212.06909 | Full as summarised |
| S4 | Emu Edit, https://arxiv.org/abs/2311.10089 | Partial |
| S5 | FLUX.1 Kontext, https://arxiv.org/abs/2506.15742 (html v2) | Full as summarised |
| S6 | Qwen-Image technical report, https://arxiv.org/abs/2508.02324 | Abstract only; no metrics read |
| S7 | ImgEdit, https://arxiv.org/abs/2505.20275 (html v1) | Full as summarised |
| S8 | Step1X-Edit / GEdit-Bench, https://arxiv.org/abs/2504.17761 | Full as summarised |
| S9 | KRIS-Bench, https://arxiv.org/abs/2505.16707 | Full; Figure 5 numbers not visible |
| S10 | VIEScore, https://arxiv.org/abs/2312.14867 | Partial |
| S11 | BPM, https://arxiv.org/abs/2506.13827 | Full as summarised |
| S12 | Edit-Compass, https://arxiv.org/abs/2605.13062 | Partial (145K chars unread; Figure 3 numbers not visible) |
| S13 | GEditBench v2, https://arxiv.org/abs/2603.28547 (v1) | Partial |
| S14 | DreamSim paper https://arxiv.org/abs/2306.09344 and repo https://github.com/ssundaram21/dreamsim | Partial |
| S15 | DISTS, https://arxiv.org/abs/2004.07728 and https://github.com/dingkeyan93/DISTS | Abstract and README only |
| S16 | LPIPS repo, https://github.com/richzhang/PerceptualSimilarity (v0.1) | README |
| S17 | ST-LPIPS, https://arxiv.org/abs/2207.13686 | Abstract only |
| S18 | EditInspector, https://arxiv.org/abs/2506.09988 | Search snippet only; PDF too large; result tables not read |
| S19 | Segment Any Change, https://arxiv.org/abs/2402.01188 | Search snippet only |
| S20 | scikit-image registration API, https://scikit-image.org/docs/stable/api/skimage.registration.html (stable) | Signatures |
| S21 | OpenCV `findTransformECC`, docs.opencv.org 4.1.1-pre and 5.1.0-dev via search snippets; the 4.x page returned HTTP 403 | Snippets only |
| S22 | torchvision RAFT, https://docs.pytorch.org/vision/stable/models/generated/torchvision.models.optical_flow.raft_large.html | Specs |
| S23 | Blog (secondary, single run): https://lilting.ch/en/articles/qwen-image-2-1-edit-pixel-perfect-output-resolution, Ikesan, 2026-09-22, M1 Max, Diffusers 0.41.0.dev0 | Full as summarised |

## Findings

### Q1. What benchmarks measure (documented)

| Benchmark or paper | Preservation measure | Human agreement reported |
|---|---|---|
| PIE-Bench (S1) | Structure distance (DINO-ViT self-similarity), PSNR, LPIPS (SqueezeNet per the official code, via S12-era papers), MSE, SSIM, all outside the annotated edit mask; CLIP similarity on whole image and masked region | None found in the part read |
| MagicBrush (S2) | L1, L2, CLIP-I, DINO versus a ground-truth edit; L1/L2 masked only for mask-provided baselines | Authors state automatic metrics "may not align well" with humans; Text2LIVE scores high automatically but poorly with humans |
| EditBench (S3) | No dedicated exterior metric; human alignment and realism ratings | CLIPScore agrees with human pairwise choice in 68-76% of pairs; image-to-image similarity agrees less |
| Emu Edit (S4) | L1, CLIP-I, DINO between input and output; human "which preserves input better" | No coefficient; paper notes these measure preservation only and can be gamed by captions |
| FLUX.1 Kontext (S5) | AuraFace cosine similarity (faces), human evaluation on KontextBench; no LPIPS/DINO/CLIP-I | Direction agrees with humans, no coefficient; metric penalises legitimate occlusion |
| Qwen-Image (S6) | Not read beyond abstract; abstract attributes consistency to dual encoding (VL + VAE) | unconfirmed |
| ImgEdit (S7) | GPT-4o 1-5 "detail preservation" rubric (fidelity of regions that should stay unchanged), capped by instruction score | No coefficient for this score; ImgEdit-Judge about 70% within-one-point agreement on 60 images, not preservation specific |
| GEdit-Bench (S8) | VIEScore SC, PQ, O by GPT-4o or GPT-4.1 or Qwen2.5-VL-72B; no explicit preservation metric | None reported |
| KRIS-Bench (S9) | GPT-4o 1-5 "Visual Consistency" for regions unrelated to the instruction; Qwen2.5-VL-72B shows similar trends | Pearson r and MAE vs 12 experts; numbers only in a figure not read |
| BPM (S11) | Grounded SAM regions; preservation = 1 minus L2 on unedited pixels, plus semantic and region terms | Pairwise human alignment, local edits: BPM 0.799, GPT-4o 0.754, L2 0.702, LPIPS 0.683, DINO 0.674, CLIP-I 0.644 |
| Edit-Compass (S12) | MLLM judge "Unedited Region Consistency" | Reported only in a figure; judge model not named in the part read |
| GEditBench v2 (S13) | Non-edit region: SSIM, LPIPS and CLIP-based EMD ensemble feeding a trained pairwise judge | PVC-Judge 81.82% vs GPT-5.1 76.89% on VCReward-Bench (3,506 pairs); pairwise beats pointwise |
| MedEBench, TextEditBench (via search only) | Masked SSIM outside ROI; non-edited pixels only | unconfirmed beyond the search summary |

Reading across (inference): every benchmark compares the output to its own source only after assuming alignment, and none certifies "zero change". Pixel and embedding metrics (L2, LPIPS, DINO, CLIP-I) reach about 0.64-0.70 pairwise agreement in S11, below a region-aware combination; S11 also reports they "favor excessively preserved images". VLM judges are the benchmark default but carry weak documented agreement for subtle changes (Q3).

### Q2. Alignment-aware options

Documented drift behaviour (secondary evidence, one source image, one seed, S23): Qwen-Image 2.1 at default output size shifted about +1.1 px globally, with block shifts of +6 to +8 px (left) and -5 to -8 px (right), caused by the reference being resized to an area-matched, multiple-of-32 size. Setting `output_resolution` to the rounded square root of width times height (1006 for 832x1216) cut shifts to about 0.1 px. Changed pixels (mean abs RGB difference above 20/255) outside the face boxes fell from 12.8% to 2.6% in the expression edit. A VAE round trip alone changed 0.02% of pixels. Measured by edge-map phase correlation. Treat as a hypothesis for this project; it has not been reproduced here.

| Method | What it tolerates | What it catches | Library, licence (as read) | Cost | Evidence class |
|---|---|---|---|---|---|
| Global translation by phase correlation | Whole-image and per-block shift, sub-pixel via `upsample_factor` | Residual after alignment | scikit-image `skimage.registration.phase_cross_correlation(reference_image, moving_image, *, upsample_factor, reference_mask, moving_mask, ...)` (S20); licence unconfirmed | CPU, milliseconds | Signature documented; use for this task is inference |
| ECC affine or homography | Zoom, rotation, small stretch, with an `inputMask` for valid pixels | Residual after warp | OpenCV `findTransformECC` (S21); licence unconfirmed from sources read; a fixed 5x5 Gaussian pre-filter is reported in a 2026 issue | CPU, tens of ms | Signature from snippets; inference for use |
| Dense flow (RAFT) | Non-rigid sub-pixel warps | Flow residual and large-flow regions | torchvision `raft_large`: 5,257,536 params, 211.01 GFLOPS, 20.1 MB, min 128x128 (S22); weights licence not stated on the page | GPU or CPU, hundreds of ms at 1 MP (unmeasured) | Specs documented; fit unverified (flow can absorb real content moves) |
| Colour normalisation | Global or low-order colour shift | Local colour change after fit | Fit per-channel affine or low-order polynomial on exterior pixels (inference); skimage `match_histograms` exists but was not verified | CPU | Inference |
| Shift-tolerant learned metric | LPIPS "often sensitive to small alignment error imperceptible to humans" (S17); DISTS README claims robustness to "mild geometric transformations" and texture resampling (S15); ST-LPIPS is the tolerant LPIPS fix (S17) | Texture or structure change | LPIPS BSD-2-Clause (S16); DISTS MIT, `pip install dists-pytorch`, backbone not named on the page read (S15); ST-LPIPS repo github.com/abhijay9/ShiftTolerant-LPIPS, licence unconfirmed | LPIPS SqueezeNet 2.8 MB, AlexNet 9.1 MB, VGG 58.9 MB (S16) | Claims documented; tolerance magnitude unquantified |
| DreamSim | Layout and semantic similarity; ensemble DINO/CLIP/OpenCLIP ViT-B/16, LoRA rank 16, 224x224 input (S14) | Colour, shading, structure; weak on "stuff" such as sky and road | MIT (repo); `pip install dreamsim`; single DINO ViT-B/16 about 3x faster than ensemble | GPU or CPU, small; checkpoint size not stated | 96.16% NIGHTS 2AFC vs LPIPS 70.7% and DISTS 86.0% (S14); NIGHTS is not editing-exterior data |
| SAM-mask consistency | Pixel jitter | Objects added, removed, merged or deformed outside the mask | SAM 3 already in project (licence: see N064); BPM uses Grounding DINO + Grounded SAM (S11) | GPU model load per check | Component use documented in S11; exterior-consistency use is inference |
| Training-free change detection (AnyChange) | Class-agnostic | Changed object masks | Segment Any Change, NeurIPS 2024; code at Z-Zheng/pytorch-change-models (S19) | SAM-ViT cost | Validated on remote-sensing SECOND only; not validated for generated images |

### Q3. VLM or learned judges

| Finding | Source |
|---|---|
| VIEScore overall Spearman with humans, text-guided editing: GPT-4o 0.3821, human-human 0.4184, LPIPS 0.1142; mask-guided: GPT-4o 0.4769 vs human-human 0.4981, LPIPS -0.0694. Open VLMs (Qwen-VL, BLIP-2, etc.) gave constant or meaningless scores in that 2023 study | S10 |
| Stated failure modes: MLLMs "often fail to detect minor changes", overlook colour and texture differences, weak multi-image understanding | S10 |
| ImgEdit judge: about 70% within-one-point agreement, 60 images | S7 |
| EditInspector: current models "struggle to evaluate edits comprehensively and frequently hallucinate"; mild artifacts hard; binary questions worked better than multiple choice. No per-model numbers read | S18 (snippet) |
| Pairwise judges agree with humans more than pointwise; trained 8B pairwise judge 81.82% on 3,506 pairs | S13 |
| Judge cost: GPT-4o about 11.4 s per image vs 0.05-0.35 s for DINO, CLIP-I, LPIPS in the BPM timing | S11 |

Inference: a VLM is a poor sole gate for "nothing changed" because documented blind spots are exactly the drift types here (small colour and texture changes). It is useful for coarse content changes and for explaining a flagged tile. The project's Qwen3.5-2B has no editing-judge accuracy data in any source read (unconfirmed); N4 already showed larger DINO variants did not help.

Combination pattern (inference, consistent with S11 and S13): stage 1 alignment plus pixel and perceptual statistics on tiles; stage 2 only for flagged tiles, send a source/output crop pair to a pairwise VLM question with a binary schema ("is any object, text, face or texture different"); the VLM may downgrade a flag to review but never upgrade a fail to pass without human review.

### Q4. Ranked candidates

| Rank | Check | Components | Cost (8 GB GPU / server) | Fit |
|---|---|---|---|---|
| 1 | Alignment-normalised tiled residual | Phase correlation or ECC affine on exterior (masked), exterior colour fit, then per-tile ΔE and gradient residual; report estimated shift, zoom and colour parameters | CPU only, under a second per 1 MP (unmeasured) / same | Fixes the confound the N3 hand metric ignored (misalignment, S23); outputs interpretable numbers; no model download |
| 2 | Shift-tolerant perceptual tiles | DISTS (MIT) or DreamSim DINO single-branch (MIT) on aligned exterior tiles fully outside the mask plus a margin | Small models, CPU feasible, GPU optional (unmeasured) / same | Catches texture and structure change that pixel residual misses; DreamSim's 224 input forces tiling |
| 3 | Object consistency with SAM 3 | SAM masks of exterior instances before and after; IoU and count per instance after alignment | Needs SAM 3 loaded; GPU lease on 8 GB profile / batchable | Catches added, removed or deformed objects; unvalidated for this use |
| 4 | Pairwise VLM on flagged tiles | Binary-schema pairwise comparison | Hosted Gemini or local VLM; per-call cost | Explanation and review aid only |

Calibration (inference; arithmetic by the researcher): if a candidate threshold catches every one of k labelled bad rows, the one-sided 95% upper bound on the miss rate is 1 - 0.05^(1/k): k=3 gives 63%, k=5 45%, k=10 26%, k=15 18%, k=20 14%, k=30 9.5%, k=59 5%. The current 36 rows (33 good, 3 bad) therefore support no threshold claim. Plan: at least 30 labelled bad rows per route for a 10% miss bound (59 for 5%), and a similar count of good rows for the false-reject bound; routes differ in drift signature, so calibrate per route. Build bad cases on purpose: real editor failures plus synthetic exterior perturbations of known size on good images (local recolour, object paste, texture blur, object removal), labelled by construction; synthetic cases give a sensitivity curve but do not replace user labels for the threshold. Report precision and recall with Clopper-Pearson intervals; pre-register thresholds before the label round.

User-selectable policy per route (proposal, not a user requirement):

| Mode | Behaviour |
|---|---|
| `off` | No check (default). |
| `report` | Compute check 1 (and 2 if enabled); write metrics and flagged tile map into the artefact; no effect on outcome. |
| `gate` | Pass, review, or reject by calibrated thresholds; `review` zone between two thresholds; the gate may only be enabled for a route after its calibration report meets the stated label counts. |
| `composite` (existing) | Orthogonal; guarantees exterior pixels, so only a boundary seam check applies. Not proof of editor preservation. |

Is a reliable automatic check realistic? Judgement (inference, not measured): for full-regeneration editors a check that certifies "nothing outside the mask changed" is not realistic with current evidence. No benchmark read reports a human-validated exterior-preservation detector with high recall on subtle changes; the best documented region-aware metric reaches 0.80 pairwise agreement (S11), and VLM judges miss minor changes (S10). A fail-detector for gross and moderate changes after alignment is realistic and cheap, and should be offered as report-only first. The honest fallbacks are `deterministic_composite` when exterior pixels must be guaranteed, and human review otherwise.

## Decision impact and tradeoffs

- No runtime change is proposed here; a runtime task would need the project Configuration impact (thresholds, tile size, enabled checks and mode per route belong in validated configuration with override tests).
- Rejects as sole gate: raw LPIPS or DINO distance without alignment (documented misalignment sensitivity, S17; N4 outcome), VLM-only judging (S10).
- Open decisions for the user: whether to run a new label round with synthetic plus real bad cases; whether `gate` may ever be default for a route.

## Validation still required

- Reproduce the drift magnitudes of S23 on this project's Qwen-Image 2.1, FLUX.2 Klein, SDXL inpainting and Gemini outputs (GPU or cloud run, `not_run`).
- CPU test of check 1 on synthetic shifted, zoomed and recoloured fixtures, plus injected local edits (not run).
- Verify licences (OpenCV, scikit-image, RAFT weights, ST-LPIPS) and DISTS backbone from the repositories; `unconfirmed` here.
- Re-read S12, S9 Figure 5, S18 tables and S4/S10/S13 unread sections.
- Measure runtime of each candidate on the 8 GB laptop and a server; all cost cells are unmeasured.

## Index update

Row added to [README.md](README.md).
