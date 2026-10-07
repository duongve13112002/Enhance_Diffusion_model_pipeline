# R3-P N4 Image Preservation Metric Redesign: Options Analysis & Research Report

**Author:** Research Analyst (Gemini 3.8 Flash high)  
**Task Context:** Input for R3-P N4 — Redesign of the image preservation metric for the image-correction pipeline.  
**Baseline & Inputs:** [`files/decision-169.md`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/n4-metric-options/files/decision-169.md), [`files/r3p-n3-scoring-report-20261007.json`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/n4-metric-options/files/r3p-n3-scoring-report-20261007.json), [`files/bounded_drift_scoring.py`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/n4-metric-options/files/bounded_drift_scoring.py), [`files/R3_BOUNDED_DRIFT_TASK.md`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/n4-metric-options/files/R3_BOUNDED_DRIFT_TASK.md), [`files/R3_BOUNDED_DRIFT_PREMORTEM.md`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/n4-metric-options/files/R3_BOUNDED_DRIFT_PREMORTEM.md), [`files/R3_N3_INGESTION_PREMORTEM.md`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/n4-metric-options/files/R3_N3_INGESTION_PREMORTEM.md), and [`files/installed-packages.txt`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/n4-metric-options/files/installed-packages.txt).

---

## 1. Why the N3 Drift Metric Failed

### 1.1 The Empirical Disconnect (Report Numbers)

In N3, 36 calibration items across 5 delivery groups were evaluated using user labels returned in package `56689ea2f4c045cab516249e70cfb723a9b1ed4c4f465b019220d26259210592` (returned SHA-256 `5e1a54e3ec6a0e8ff8a30f76b50d960993cbeccd0ef12035dce361e714fa8bba`):
- **User ground truth across all 36 candidates:** **33 good, 3 bad, 0 unsure, 0 blank** ([`files/r3p-n3-scoring-report-20261007.json:20, 74-78`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/n4-metric-options/files/r3p-n3-scoring-report-20261007.json#L20)):
  - `qwen_native`: **5/5 good** (user noted: edits look very good, [`files/R3_BOUNDED_DRIFT_TASK.md:1234`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/n4-metric-options/files/R3_BOUNDED_DRIFT_TASK.md#L1234)).
  - `sdxl_composite`: **9/9 good**; `sdxl_native`: **9/9 good** (together **18/18 local edits good**; user noted native raws looked identical to composites, [`files/decision-169.md:4`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/n4-metric-options/files/decision-169.md#L4), [`files/R3_BOUNDED_DRIFT_TASK.md:1234`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/n4-metric-options/files/R3_BOUNDED_DRIFT_TASK.md#L1234)).
  - `flux_native`: **8/10 good, 2/10 bad** (bads: `flux_native-04` C10 and `flux_native-09` xml-umbrella).
  - `global_relight`: **2/3 good, 1/3 bad** (`global_relight-03`, SDXL C06).
- **The Bounded-Drift Metric Outcome:** **0 of the 5 routes separated or adopted thresholds** ([`files/r3p-n3-scoring-report-20261007.json:2`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/n4-metric-options/files/r3p-n3-scoring-report-20261007.json#L2)):
  - **`sdxl_composite`:** Status `resubstitution_failed`. Real agreement passed 9/9 goods (`good_passed: 9, good_refused: 0`), but resubstitution missed **4 of 50 synthetic bads** (`bad_passed: 4, bad_refused: 46`, [`files/r3p-n3-scoring-report-20261007.json:1700-1703`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/n4-metric-options/files/r3p-n3-scoring-report-20261007.json#L1700-L1703)).
  - **`flux_native`:** Status `resubstitution_failed`. While it refused the 2 real bads (`bad_passed: 0, bad_refused: 2`), it **falsely rejected 5 of the 8 real goods** (`good_passed: 3, good_refused: 5`, [`files/r3p-n3-scoring-report-20261007.json:69-72`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/n4-metric-options/files/r3p-n3-scoring-report-20261007.json#L69-L72)) and missed **9 of 32 synthetic bads** (`bad_passed: 9, bad_refused: 23`, [`files/r3p-n3-scoring-report-20261007.json:885-888`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/n4-metric-options/files/r3p-n3-scoring-report-20261007.json#L885-L888)).
    - Rejected goods on FLUX:
      - `flux_native-02`: failed `tile_delta_e_p95` (29.63 vs proposed threshold 25.0).
      - `flux_native-06`: failed `band_leak_ratio` (0.929 vs 0.90), `tile_delta_e_p95` (34.21 vs 25.0), and `tile_leak_ratio` (0.989 vs 0.90).
      - `flux_native-07`: failed `tile_leak_ratio` (0.9998 vs 0.90).
      - `flux_native-08`: failed `tile_leak_ratio` (0.9999 vs 0.90).
      - `flux_native-10`: failed `band_leak_ratio` (0.902 vs 0.90) and `tile_leak_ratio` (0.9999 vs 0.90).
  - **`qwen_native`:** Status `deferred` (`reason: "matched_canvas_rerun_pending"`, [`files/r3p-n3-scoring-report-20261007.json:924-930`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/n4-metric-options/files/r3p-n3-scoring-report-20261007.json#L924-L930)) because all raw candidates exhibited a 0.4–2.7 px translation mismatch, tripping the 2 px shift tolerance (`shift_tolerance_px: 2`) despite high visual quality.
  - **`global_relight`:** Status `insufficient_sample` (only 2 real goods, below the pre-registered floor of 5, [`files/r3p-n3-scoring-report-20261007.json:903-909`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/n4-metric-options/files/r3p-n3-scoring-report-20261007.json#L903-L909)).
  - **`sdxl_native`:** Status `not_requested` ([`files/r3p-n3-scoring-report-20261007.json:1723`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/n4-metric-options/files/r3p-n3-scoring-report-20261007.json#L1723)).

### 1.2 The Scorer Code Mechanics (`bounded_drift_scoring.py`)

1. **All-or-Nothing Resubstitution Gate ([`files/bounded_drift_scoring.py:583-586`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/n4-metric-options/files/bounded_drift_scoring.py#L583-L586)):**
   ```python
   separated = all(
       matrix["good_refused"] == matrix["bad_passed"] == 0
       for matrix in (agreement, synthetic_agreement)
   )
   ```
   The code requires 100% agreement on both real samples and synthetic metric replay. A single false rejection or single false acceptance rejects threshold calibration for the entire route.
2. **Coupling of Pixel Differences with Generative Diffusion Physics:**
   Diffusion inpainting and whole-frame regeneration (`native_only`) do not preserve bit-identical pixels. They perform latent-space resynthesis. This induces:
   - High-frequency VAE decode noise;
   - Sub-pixel boundary phase shifts;
   - Subtle global illumination harmonisation.
   In [`files/bounded_drift_scoring.py:377-381`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/n4-metric-options/files/bounded_drift_scoring.py#L377-L381), scalar thresholds (`leak_ratio`, `tile_leak_ratio`, `band_leak_ratio`, `tile_delta_e_p95`, `component_fraction`) evaluate per-pixel absolute differences against hard thresholds. Because benign diffusion drift easily shifts a majority of pixels by $> 16$ levels (`tile_leak_ratio` $\approx 0.999$, [`files/r3p-n3-scoring-report-20261007.json:740, 814`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/n4-metric-options/files/r3p-n3-scoring-report-20261007.json#L740)), the derivation was forced to choose between:
   - Relaxing thresholds so far that synthetic bads (deletions, brightness jumps) slip through; or
   - Tightening thresholds so strictly that human-acceptable generative edits are failed.
3. **Low-Level Pixel Metrics Cannot Model Human Perception:**
   Humans evaluate semantic integrity: *Is the person's face identical? Is the car intact? Did a background sign disappear?* Low-level pixel metrics measure Hamming-like distance in pixel color/gradient space. They are hypersensitive to imperceptible high-frequency texture variations while blind to semantic deformations that match local edge statistics (as proven in [`files/R3_BOUNDED_DRIFT_PREMORTEM.md:19-25, ATK-MBS-02`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/premortem-bounded-drift/files/R3_BOUNDED_DRIFT_PREMORTEM.md#L19-L25)).

---

## 2. Candidate Perceptual Preservation Measures

> [!NOTE]
> Every claim in this section is labeled **`[Claim from own knowledge; to be verified by drafter]`** per the task instructions. All package availability claims are cross-referenced directly against [`files/installed-packages.txt`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/n4-metric-options/files/installed-packages.txt).

### 2.1 Summary Matrix

| Metric | What it Measures | Compute Cost (CPU) | Compute Cost (8 GB GPU) | Installed per `installed-packages.txt`? | Primary Source |
|---|---|---|---|---|---|
| **LPIPS** (VGG/AlexNet) | Deep feature distance across convolutional layers; perceptual distance | ~150–350 ms (AlexNet) / ~300–800 ms (VGG) per 1024² pair `[Claim from own knowledge; to be verified by drafter]` | ~5–15 ms; ~250–400 MB VRAM `[Claim from own knowledge; to be verified by drafter]` | **No** (`lpips` package absent). PyTorch is installed (`torch==2.14.0+cu130`, `torchvision==0.29.0+cu130`), so raw backbone can be run, but official LPIPS calibration weights need package or custom module `[Claim from own knowledge; to be verified by drafter]`. | Zhang et al., "The Unreasonable Effectiveness of Deep Features as a Perceptual Metric", CVPR 2018; `github.com/richzhang/PerceptualSimilarity` `[Claim from own knowledge; to be verified by drafter]` |
| **DISTS** | Structural & texture similarity via spatial cross-correlation and pooling | ~250–500 ms per 1024² pair `[Claim from own knowledge; to be verified by drafter]` | ~10–20 ms; ~300 MB VRAM `[Claim from own knowledge; to be verified by drafter]` | **No** (`DISTS_pytorch` absent). Requires new dependency or self-contained PyTorch module `[Claim from own knowledge; to be verified by drafter]`. | Ding et al., "Image Quality Assessment: Unifying Structure and Texture Similarity", IEEE TPAMI 2020; `github.com/dingkeyan984/DISTS` `[Claim from own knowledge; to be verified by drafter]` |
| **MS-SSIM / SSIM** | Multi-scale luminance, contrast, and structural patch correlation | ~25–70 ms per 1024² pair (NumPy/PyTorch) `[Claim from own knowledge; to be verified by drafter]` | ~2–5 ms; <50 MB VRAM `[Claim from own knowledge; to be verified by drafter]` | **Yes (Pure implementation)**. NumPy 2.5.3 and PyTorch 2.14.0 are installed; single-scale SSIM was already implemented in N3 `bounded_drift_metrics.py` `[Claim from own knowledge; to be verified by drafter]`. | Wang et al., "Multiscale Structural Similarity for Image Quality Assessment", Asilomar 2003 `[Claim from own knowledge; to be verified by drafter]` |
| **CIEDE2000 ($\Delta E_{00}$)** | Perceptually uniform color difference in CIELAB space | ~150–350 ms per 1024² pair (tiled NumPy) `[Claim from own knowledge; to be verified by drafter]` | ~5–10 ms (PyTorch tensor) `[Claim from own knowledge; to be verified by drafter]` | **Yes**. Implemented in N3 (`bounded_drift_metrics.py`) using installed NumPy 2.5.3 `[Claim from own knowledge; to be verified by drafter]`. | Sharma, Wu, Dalal, "The CIEDE2000 Color-Difference Formula", Color Res. Appl. 2005 `[Claim from own knowledge; to be verified by drafter]` |
| **DINOv2 Feature Cosine** | Deep ViT self-supervised patch tokens; dense spatial semantic layout | ~350–900 ms (`dinov2-small` / `base`) on CPU `[Claim from own knowledge; to be verified by drafter]` | ~12–30 ms; ~200–450 MB VRAM `[Claim from own knowledge; to be verified by drafter]` | **Yes (via Transformers)**. `transformers==5.17.0` is installed, supporting `Dinov2Model` (`facebook/dinov2-small`). No new pip dependency required `[Claim from own knowledge; to be verified by drafter]`. | Oquab et al., "DINOv2: Learning Robust Visual Features without Supervision", TMLR 2023; `github.com/facebookresearch/dinov2` `[Claim from own knowledge; to be verified by drafter]` |
| **CLIP Vision Cosine** | High-level semantic embedding alignment | ~150–350 ms (`clip-vit-base-patch32`) on CPU `[Claim from own knowledge; to be verified by drafter]` | ~8–18 ms; ~350 MB VRAM `[Claim from own knowledge; to be verified by drafter]` | **Yes (via Transformers)**. `transformers==5.17.0` is installed, supporting `CLIPVisionModel` (`openai/clip-vit-base-patch32`). No new pip package required `[Claim from own knowledge; to be verified by drafter]`. | Radford et al., "Learning Transferable Visual Models From Natural Language Supervision", ICML 2021; `github.com/openai/CLIP` `[Claim from own knowledge; to be verified by drafter]` |
| **DreamSim** | Fine-tuned multi-model ensemble (DINO, CLIP, OpenCLIP) for human perceptual distance | ~1.8–3.5 s per pair on CPU `[Claim from own knowledge; to be verified by drafter]` | ~50–90 ms; ~1.8–2.4 GB VRAM `[Claim from own knowledge; to be verified by drafter]` | **No** (`dreamsim` absent). Would need new dependency and multiple heavyweight model weights `[Claim from own knowledge; to be verified by drafter]`. | Fu et al., "DreamSim: Learning New Dimensions of Human Visual Perception using Synthetic Images", NeurIPS 2023; `github.com/ssundaram21/dreamsim` `[Claim from own knowledge; to be verified by drafter]` |
| **Edge / Gradient Maps** (Sobel, Canny, Laplacian) | Boundary presence, structural continuity, contour alignment | ~10–25 ms on CPU `[Claim from own knowledge; to be verified by drafter]` | ~1–3 ms; <20 MB VRAM `[Claim from own knowledge; to be verified by drafter]` | **Yes**. Sobel operator and edge Dice/SSIM are already implemented in N3 `bounded_drift_metrics.py` `[Claim from own knowledge; to be verified by drafter]`. | Sobel & Feldman, "A 3x3 Isotropic Gradient Operator for Image Processing", 1968 `[Claim from own knowledge; to be verified by drafter]` |
| **Face / Identity Embeddings** (ArcFace / InsightFace) | Facial identity vector cosine similarity (ArcFace margin) | ~250–600 ms (detection + embedding) on CPU `[Claim from own knowledge; to be verified by drafter]` | ~15–35 ms; ~400–600 MB VRAM `[Claim from own knowledge; to be verified by drafter]` | **No** (`insightface`, `facenet-pytorch`, `onnxruntime` absent). Needs new dependency or standalone PyTorch weight load `[Claim from own knowledge; to be verified by drafter]`. | Deng et al., "ArcFace: Additive Angular Margin Loss for Deep Face Recognition", CVPR 2019; `github.com/deepinsight/insightface` `[Claim from own knowledge; to be verified by drafter]` |

---

### 2.2 Deep Dive per Candidate Measure

#### 1. LPIPS (Learned Perceptual Image Patch Similarity)
- **What it measures:** Distance between deep feature representations across intermediate activations of ImageNet-pretrained networks (VGG-16, AlexNet, or SqueezeNet) with linear weighting calibrated to human perceptual 2AFC judgements `[Claim from own knowledge; to be verified by drafter]`.
- **Known failure modes:**
  - Penalizes harmless high-frequency stochastic texture swaps (e.g. grass, water ripples, gravel, wood grain) where the human eye perceives identity preservation `[Claim from own knowledge; to be verified by drafter]`.
  - Sensitive to minor global brightness or gamma shifts unless specifically normalized `[Claim from own knowledge; to be verified by drafter]`.
  - Masked evaluation requires custom spatial masking before layer aggregation or spatial pooling `[Claim from own knowledge; to be verified by drafter]`.
- **Compute Cost:** CPU: ~200 ms (AlexNet) / ~500 ms (VGG); 8 GB GPU: ~8 ms / 15 ms, ~300 MB VRAM `[Claim from own knowledge; to be verified by drafter]`.
- **Installation status:** Not installed as standalone package. Torch and Torchvision exist; weights can be bundled or loaded `[Claim from own knowledge; to be verified by drafter]`.
- **Primary source:** Zhang, Isola, Efros, Shechtman, Wang, "The Unreasonable Effectiveness of Deep Features as a Perceptual Metric", CVPR 2018. `https://github.com/richzhang/PerceptualSimilarity` `[Claim from own knowledge; to be verified by drafter]`.

#### 2. DISTS (Deep Image Structure and Texture Similarity)
- **What it measures:** Explicitly decomposes deep features (from VGG) into structural similarity (cross-correlation of feature maps) and texture similarity (first and second moments / spatial statistics), creating an invariant distance metric that is forgiving of texture shifts while strictly penalizing structural distortion `[Claim from own knowledge; to be verified by drafter]`.
- **Known failure modes:**
  - If a texture change carries semantic meaning (e.g. a plain shirt turned into plaid), DISTS may treat it as a texture variation and under-penalize it `[Claim from own knowledge; to be verified by drafter]`.
  - Computationally heavier than pure SSIM on CPU `[Claim from own knowledge; to be verified by drafter]`.
- **Compute Cost:** CPU: ~300 ms; 8 GB GPU: ~15 ms, ~300 MB VRAM `[Claim from own knowledge; to be verified by drafter]`.
- **Installation status:** Not installed. Requires self-contained module or dependency `[Claim from own knowledge; to be verified by drafter]`.
- **Primary source:** Ding, Ma, Wang, Simoncelli, "Image Quality Assessment: Unifying Structure and Texture Similarity", IEEE Transactions on Pattern Analysis and Machine Intelligence (TPAMI), 2020. `https://github.com/dingkeyan984/DISTS` `[Claim from own knowledge; to be verified by drafter]`.

#### 3. SSIM / MS-SSIM (Multi-Scale Structural Similarity)
- **What it measures:** Luminance, contrast, and structural correlation over sliding Gaussian windows across multiple dyadic downsampling scales `[Claim from own knowledge; to be verified by drafter]`.
- **Known failure modes:**
  - Severe sensitivity to sub-pixel phase shifts / translations (a 2-pixel shift collapses MS-SSIM drastically on high-frequency edges, as documented in [`files/R3_BOUNDED_DRIFT_PREMORTEM.md:69-76, ATK-MBS-07`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/premortem-bounded-drift/files/R3_BOUNDED_DRIFT_PREMORTEM.md#L69-L76)) `[Claim from own knowledge; to be verified by drafter]`.
  - Fails to capture semantic object coherence if pixel statistics diverge `[Claim from own knowledge; to be verified by drafter]`.
- **Compute Cost:** CPU: ~40 ms; 8 GB GPU: ~3 ms, <50 MB VRAM `[Claim from own knowledge; to be verified by drafter]`.
- **Installation status:** Installed via NumPy / Torch custom implementation (single-scale already in tree) `[Claim from own knowledge; to be verified by drafter]`.
- **Primary source:** Wang, Bovik, Sheikh, Simoncelli, "Multiscale Structural Similarity for Image Quality Assessment", Asilomar Conference on Signals, Systems and Computers, 2003 `[Claim from own knowledge; to be verified by drafter]`.

#### 4. CIEDE2000 ($\Delta E_{00}$)
- **What it measures:** Perceptually uniform color difference in $L^*a^*b^*$ coordinates, accounting for lightness, chroma, and hue differences with modular hue wrapping and ellipse weighting `[Claim from own knowledge; to be verified by drafter]`.
- **Known failure modes:**
  - Cannot evaluate shape, texture, or spatial coherence `[Claim from own knowledge; to be verified by drafter]`.
  - Fails on legitimate lighting / relighting changes (flags deliberate global tone shifts as severe defects) `[Claim from own knowledge; to be verified by drafter]`.
- **Compute Cost:** CPU: ~200 ms (tiled); 8 GB GPU: ~6 ms `[Claim from own knowledge; to be verified by drafter]`.
- **Installation status:** Installed and fully tested in tree (`bounded_drift_metrics.py`) `[Claim from own knowledge; to be verified by drafter]`.
- **Primary source:** Sharma, Wu, Dalal, "The CIEDE2000 Color-Difference Formula: Implementation Notes, Supplementary Test Data, and Mathematical Observations", Color Research & Application, 30(1):21–30, 2005 `[Claim from own knowledge; to be verified by drafter]`.

#### 5. DINOv2 Dense Feature Similarity
- **What it measures:** Self-supervised Vision Transformer patch token cosine similarities. DINOv2 features encode fine-grained object parts, dense spatial semantic geometry, and segmentation boundaries without supervision `[Claim from own knowledge; to be verified by drafter]`.
- **Known failure modes:**
  - Operates on a ViT patch grid (typically $14 \times 14$ px patches); fine 1–2 px scratches or subtle text strokes can fall below patch resolution unless multi-scale or sliding crops are used `[Claim from own knowledge; to be verified by drafter]`.
  - Discarding the CLS token in favor of dense patch tokens requires spatial grid masking `[Claim from own knowledge; to be verified by drafter]`.
- **Compute Cost:** CPU: ~400 ms (`dinov2-small`); 8 GB GPU: ~15 ms, ~250 MB VRAM `[Claim from own knowledge; to be verified by drafter]`.
- **Installation status:** **Available without new dependencies** via installed `transformers==5.17.0` (`Dinov2Model`, `AutoImageProcessor`) `[Claim from own knowledge; to be verified by drafter]`.
- **Primary source:** Oquab et al., "DINOv2: Learning Robust Visual Features without Supervision", Transactions on Machine Learning Research (TMLR), 2023. `https://github.com/facebookresearch/dinov2` `[Claim from own knowledge; to be verified by drafter]`.

#### 6. CLIP Image Feature Similarity
- **What it measures:** Global high-level semantic alignment in joint vision-language latent space `[Claim from own knowledge; to be verified by drafter]`.
- **Known failure modes:**
  - Highly invariant to spatial position, fine geometry, and pixel modifications. An object moved 50 pixels or deformed in shape can maintain nearly 0.99 CLIP similarity `[Claim from own knowledge; to be verified by drafter]`.
  - Unsuitable for local pixel-leak detection; useful strictly as a global scene-identity gate `[Claim from own knowledge; to be verified by drafter]`.
- **Compute Cost:** CPU: ~200 ms; 8 GB GPU: ~10 ms, ~350 MB VRAM `[Claim from own knowledge; to be verified by drafter]`.
- **Installation status:** **Available without new dependencies** via installed `transformers==5.17.0` (`CLIPVisionModel`) `[Claim from own knowledge; to be verified by drafter]`.
- **Primary source:** Radford et al., "Learning Transferable Visual Models From Natural Language Supervision", ICML 2021. `https://github.com/openai/CLIP` `[Claim from own knowledge; to be verified by drafter]`.

#### 7. DreamSim
- **What it measures:** Perceptual metric tuned directly on human synthetic image similarity ratings, ensembling CLIP, OpenCLIP, and DINO feature embeddings `[Claim from own knowledge; to be verified by drafter]`.
- **Known failure modes:**
  - Heavy multi-model ensemble; high memory footprint and CPU latency `[Claim from own knowledge; to be verified by drafter]`.
  - Black-box learned weights; hard to diagnose threshold boundaries `[Claim from own knowledge; to be verified by drafter]`.
- **Compute Cost:** CPU: ~2.5 s; 8 GB GPU: ~70 ms, ~2 GB VRAM `[Claim from own knowledge; to be verified by drafter]`.
- **Installation status:** Not installed. Requires new dependency and substantial weight artifacts `[Claim from own knowledge; to be verified by drafter]`.
- **Primary source:** Fu et al., "DreamSim: Learning New Dimensions of Human Visual Perception using Synthetic Images", NeurIPS 2023. `https://github.com/ssundaram21/dreamsim` `[Claim from own knowledge; to be verified by drafter]`.

#### 8. Edge / Gradient Structure Maps (Sobel Magnitude / Edge Dice)
- **What it measures:** High-frequency luminance boundary topology and contour alignment `[Claim from own knowledge; to be verified by drafter]`.
- **Known failure modes:**
  - Hypersensitive to sub-pixel translation (misaligns edges) and lighting gradients that create or extinguish soft shadow edges `[Claim from own knowledge; to be verified by drafter]`.
  - Blind to flat-color alterations or texture swaps with matched edge energy (as proven in [`files/R3_BOUNDED_DRIFT_PREMORTEM.md:19-25, ATK-MBS-02`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/premortem-bounded-drift/files/R3_BOUNDED_DRIFT_PREMORTEM.md#L19-L25)) `[Claim from own knowledge; to be verified by drafter]`.
- **Compute Cost:** CPU: ~15 ms; 8 GB GPU: ~1 ms, <20 MB VRAM `[Claim from own knowledge; to be verified by drafter]`.
- **Installation status:** Fully implemented in tree `bounded_drift_metrics.py` `[Claim from own knowledge; to be verified by drafter]`.
- **Primary source:** Sobel & Feldman, "A 3x3 Isotropic Gradient Operator for Image Processing", 1968 `[Claim from own knowledge; to be verified by drafter]`.

#### 9. Face & Identity Embeddings (ArcFace / InsightFace)
- **What it measures:** Cosine similarity of 512-D deep face identity vectors extracted from aligned facial bounding boxes `[Claim from own knowledge; to be verified by drafter]`.
- **Known failure modes:**
  - Only evaluates detected faces; completely blind to non-facial background regions `[Claim from own knowledge; to be verified by drafter]`.
  - Face detector false negatives on small, turned, or occluded faces leave identity unverified `[Claim from own knowledge; to be verified by drafter]`.
- **Compute Cost:** CPU: ~300 ms; 8 GB GPU: ~20 ms, ~400 MB VRAM `[Claim from own knowledge; to be verified by drafter]`.
- **Installation status:** Not installed. Requires new libraries (`insightface`, `facenet-pytorch`, etc.) `[Claim from own knowledge; to be verified by drafter]`.
- **Primary source:** Deng et al., "ArcFace: Additive Angular Margin Loss for Deep Face Recognition", CVPR 2019. `https://github.com/deepinsight/insightface` `[Claim from own knowledge; to be verified by drafter]`.

---

## 3. Recommended Small Metric Set and Decision Rules

To avoid repeating N3's failure—where 24 brittle thresholds overfitted to synthetic data—we recommend a **two-tier metric ensemble** composed of **already-installed or lightweight architectures**, configured specifically for the two failure classes seen in real user labels:

```mermaid
flowchart TD
    Candidate["Raw Delivered Candidate"] --> RouteCheck{"Edit Scope?"}
    
    RouteCheck -->|"Local Edit (FLUX / Qwen / SDXL)"| LocalPath["Local Non-Support Evaluation"]
    RouteCheck -->|"Global Relight (*:global_raw)"| GlobalPath["Global Scene Evaluation"]
    
    subgraph Local [Failure Class: FLUX Region Damage]
        LocalPath --> DISTS["1. Masked DISTS (Texture vs Structure)"]
        LocalPath --> TileDINO["2. Worst-Tile DINOv2 Cosine (Small Objects)"]
        LocalPath --> Halo["3. Boundary Band Halo Check (Dilation Strip)"]
        
        DISTS --> RuleLocal{"DISTS <= T_global AND\nWorst_Tile_DINO >= T_tile AND\nHalo <= T_halo"}
    end
    
    subgraph Global [Failure Class: Global Relight]
        GlobalPath --> DenseDINO["1. Dense DINOv2 Spatial Correlation"]
        GlobalPath --> ClipSim["2. Global CLIP Semantic Similarity"]
        
        DenseDINO --> RuleGlobal{"DINO_Spatial >= T_layout AND\nCLIP_Global >= T_semantic\n(Color Delta EXEMPT)"}
    end
    
    RuleLocal -->|"Pass"| PassAuto["PASSED_AUTOMATED_CHECKS"]
    RuleLocal -->|"Fail"| ReviewLocal["NEEDS_REVIEW (Preservation Drift)"]
    
    RuleGlobal -->|"Pass"| PassGlobal["PASSED_AUTOMATED_CHECKS"]
    RuleGlobal -->|"Fail"| ReviewGlobal["NEEDS_REVIEW (Structure Distorted)"]
```

### 3.1 Failure Class 1: FLUX Region Damage & Unintended Background Changes

#### Target Symptoms Seen in Labels
1. Unintended alteration of prominent figures outside the mask (`flux_native-04` C10: user noted *"far right man change but not too much when users dont see the input image"*, [`files/r3p-n3-scoring-report-20261007.json:26`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/n4-metric-options/files/r3p-n3-scoring-report-20261007.json#L26)).
2. Distorted borders around edited objects (`flux_native-09`: user noted *"change but not too much around the umbrella"*, [`files/r3p-n3-scoring-report-20261007.json:31`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/n4-metric-options/files/r3p-n3-scoring-report-20261007.json#L31)).
3. Harmless generative texture resynthesis falsely rejected in 5 good FLUX images (`flux_native-02, 06, 07, 08, 10`).

#### Recommended Metric Set
1. **Masked DISTS (or Masked LPIPS):**
   - Evaluated strictly over non-support pixels: $M_{\text{outside}} = 1 - M_{\text{support}}$.
   - **Why DISTS:** DISTS measures feature spatial correlation and texture variance separately. It naturally tolerates stochastic diffusion texture shifts (preventing false rejections on good FLUX edits) while catching structural alterations `[Claim from own knowledge; to be verified by drafter]`.
2. **Dense DINOv2 Patch Cosine on Worst Non-Support Tiles:**
   - Evaluated on $128 \times 128$ px or $256 \times 256$ px tiles that contain at least 25% non-support pixels.
   - **Why:** Prevents localized object erasure (such as the far-right man in C10, or small salient objects per [`files/R3_BOUNDED_DRIFT_PREMORTEM.md:9-16, ATK-MBS-01`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/premortem-bounded-drift/files/R3_BOUNDED_DRIFT_PREMORTEM.md#L9-L16)) from being diluted by canvas-wide averaging.
3. **Boundary Transition Band Perceptual Metric:**
   - Evaluated on a 16 px dilation strip immediately outside the support mask: $M_{\text{band}} = \text{dilate}(M_{\text{support}}, 16) - M_{\text{support}}$.
   - Catches edge halos, color bleeding, and tearing artifacts at the inpainting seam (`flux_native-09`).

#### Decision Rule Shape
$$\text{Preserved}_{\text{local}} = \begin{cases} 
\text{PASS} & \text{if } \text{DISTS}_{\text{outside}} \le T_{\text{dists}} \ \land \ \min_{\text{tiles}}(\text{DINO}_{\text{patch\_sim}}) \ge T_{\text{tile}} \ \land \ \text{DISTS}_{\text{band}} \le T_{\text{band}} \\ 
\text{NEEDS\_REVIEW} & \text{otherwise} 
\end{cases}$$

---

### 3.2 Failure Class 2: Global Relight & Scene Harmonisation

#### Target Symptoms Seen in Labels
1. Unnatural, scary, or low-quality overall lighting/color transfers (`global_relight-01`: user noted *"color seems very scary but following very good"*; `global_relight-03`: *"compare to current SOTA model it is bad"*, [`files/r3p-n3-scoring-report-20261007.json:33, 35`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/n4-metric-options/files/r3p-n3-scoring-report-20261007.json#L33-L35)).
2. In N3, edge SSIM collapsed to 0.51–0.80 on global edits because Sobel magnitude maps altered under global illumination changes, falsely failing good relights (`Qwen` and `FLUX` global relights failed edge SSIM, [`files/R3_BOUNDED_DRIFT_TASK.md:641`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/n4-metric-options/files/R3_BOUNDED_DRIFT_TASK.md#L641)).

#### Recommended Metric Set
1. **Dense DINOv2 Spatial Grid Cross-Correlation:**
   - Extract patch token feature maps $F_{\text{src}}, F_{\text{cand}} \in \mathbb{R}^{H' \times W' \times D}$ from `dinov2-small` or `dinov2-base`.
   - Compute mean cosine similarity across matching spatial patch positions:
     $$\text{Sim}_{\text{spatial}} = \frac{1}{H' W'} \sum_{i,j} \frac{\langle F_{\text{src}}(i,j), F_{\text{cand}}(i,j) \rangle}{\|F_{\text{src}}(i,j)\| \|F_{\text{cand}}(i,j)\|}$$
   - **Why:** DINOv2 features are largely invariant to illumination, color grading, and tone curve changes, while strictly preserving physical object geometry, semantic identity, and spatial layout `[Claim from own knowledge; to be verified by drafter]`.
2. **Global CLIP Semantic Cosine Similarity:**
   - Compute cosine similarity between full-image CLIP embeddings.
   - Ensures the scene's semantic identity (*"a woman sitting in a cafe"*) has not mutated into something else during the global transformation.
3. **Explicit Exemption:**
   - **CIEDE2000 and pixel luminance differences must remain 100% exempt** for global edits (per user decision 153b, [`files/R3_BOUNDED_DRIFT_TASK.md:15, 39`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/n4-metric-options/files/R3_BOUNDED_DRIFT_TASK.md#L15)).

#### Decision Rule Shape
$$\text{Preserved}_{\text{global}} = \begin{cases} 
\text{PASS} & \text{if } \text{Sim}_{\text{DINO\_spatial}} \ge T_{\text{layout}} \ \land \ \text{Sim}_{\text{CLIP\_global}} \ge T_{\text{semantic}} \\ 
\text{NEEDS\_REVIEW} & \text{otherwise} 
\end{cases}$$

---

## 4. What a New Pre-Registration Must Fix Compared with N3

The N3 pre-registration suffered from four structural flaws that guaranteed calibration deadlock:

### 4.1 Sample Size per Class & Floor Realism
- **N3 Defect:** N3 pre-registered rigid thresholds (`MIN_REAL_GOODS = 5`, `MIN_SCOPE_BADS = 3`, [`files/bounded_drift_scoring.py:54-55`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/n4-metric-options/files/bounded_drift_scoring.py#L54-L55)) across all routes indiscriminately. However, `global_relight` only contained 3 items in the entire archive, and `qwen_native` only contained 5 items (all good, 0 bad). This created an instant mathematical deadlock: `global_relight` was rejected for `insufficient_sample` ([`files/r3p-n3-scoring-report-20261007.json:903-909`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/n4-metric-options/files/r3p-n3-scoring-report-20261007.json#L903-L909)) without ever evaluating image quality.
- **N4 Fix:** A route or task class must not enter pre-registration until its candidate pool contains sufficient real samples to meet the pre-registered floor (e.g. $\ge 10$ goods and $\ge 5$ bads per route).

### 4.2 Strict Held-Out Split vs. Calibration Split
- **N3 Defect:** In Attempt 2, all 36 archived WP8 items were evaluated during exploratory held-out testing (`held_out_3_seen=yes`). Consequently, Attempt 3 pre-registration locked all 36 items into the `calibration` split ([`files/R3_BOUNDED_DRIFT_TASK.md:907, 917`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/n4-metric-options/files/R3_BOUNDED_DRIFT_TASK.md#L907)), leaving **zero held-out test data**.
- **N4 Fix:** Calibration data (used to tune thresholds) and held-out test data (evaluated exactly once with frozen thresholds) must be partitioned into disjoint sets **before** running the calibration pipeline.

### 4.3 Real Bad-Case Focus over Synthetic Substitution
- **N3 Defect:** The N3 user labels had 33 goods and only 3 bads (0 bads for SDXL, 0 bads for Qwen). To satisfy `MIN_SCOPE_BADS`, the scorer replayed synthetic bads (procedural deletions, blur patches, artificial color steps) from run 3 ([`files/bounded_drift_scoring.py:573-582`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/n4-metric-options/files/bounded_drift_scoring.py#L573-L582)). Synthetic artifacts have sharp artificial edges that do not reflect genuine diffusion model failure modes (hallucinated objects, deformed anatomy, identity drift, atmospheric inconsistency).
- **N4 Fix:** The calibration dataset must deliberately curate real model failures (e.g. difficult prompts, small unmasked people, high-frequency backgrounds). Synthetic replay should serve only as a unit sanity check, never as the primary calibration distribution.

### 4.4 Abandoning 100% Hard Resubstitution Separation
- **N3 Defect:** In [`files/bounded_drift_scoring.py:583-586`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/n4-metric-options/files/bounded_drift_scoring.py#L583-L586), calibration required 100% resubstitution separation (`good_refused == bad_passed == 0`). In real-world perceptual evaluation, human labels contain noise, border cases, and subjective tolerance thresholds. Requiring zero overlap across 24 independent thresholds overfits to single outlier images (e.g. `flux_native-06` failing on tile leak).
- **N4 Fix:** Formulate the decision gate using continuous perceptual metrics (e.g. DISTS/DINO) with a defined target operating point: e.g. **Catch $\ge 90\%$ of labeled bads while maintaining a False Rejection Rate $\le 5\%$ on labeled goods**.

---

## 5. Proposed Bad-Case-Focused Label Round

To calibrate the new perceptual preservation gate, we propose a targeted labeling package of **60 items**, heavily focused on difficult and borderline preservation cases:

### 5.1 Dataset Composition (60 Items)

| Route / Strategy | Role | Item Count | Focus / Failure Types Targeted | Expected Split (Target) |
|---|---|---|---|---|
| **`qwen-image-images-edit`** (`native_only`) | `native_raw` | **25** | Prioritized route per decision 169. Matched canvas condition ($1:1$). Test cases with complex backgrounds (crowds, text signs, vehicles, facial features outside mask). | ~15 good, ~10 bad/borderline |
| **`flux2-klein-images-edit`** (`native_only`) | `native_raw` | **20** | Complex local edits where inpainting alters adjacent limbs, hair, or shadows outside the support mask (addressing C10/xml-umbrella flaws). | ~10 good, ~10 bad |
| **`sdxl-images-edit`** (`deterministic_composite`) | `composite_final` | **5** | Hard-edge composite control cases (testing boundary seam smoothness and feather continuity). | ~4 good, ~1 bad |
| **`global_relight`** (`*`) | `global_raw` | **10** | Whole-scene style transfer, day-to-night relight, weather change across Qwen, FLUX, and SDXL. | ~5 good, ~5 bad |

### 5.2 Labeller Protocol & Questions

The UI contact sheet (building on the v3 contact sheet design in [`files/R3_BOUNDED_DRIFT_TASK.md:1124-1135`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/n4-metric-options/files/R3_BOUNDED_DRIFT_TASK.md#L1124-L1135)) will present:
- Original source image, delivered candidate output, and edit mask outline overlay.
- Visual Flicker toggle (alternating source and output at 600 ms).
- **Decomposed preservation judgements:**

1. **For Local Edits (`global_edit == "no"`):**
   - **Primary Question:** *"Outside the highlighted edit area, did any object, person, face, text, or background structure noticeably change or disappear?"*
     - Choices: `No change (good)` | `Noticeable change / distortion (bad)` | `Unsure`
   - **Boundary Question:** *"Is there an unnatural seam, color halo, or artifact along the border of the edited area?"*
     - Choices: `Clean border` | `Visible border artifact` | `Unsure`
2. **For Global Edits (`global_edit == "yes"`):**
   - **Primary Question:** *"In this whole-image relight/style change, were all original objects, people, identities, and the scene layout preserved without deletion or deformation?"*
     - Choices: `Structure & content preserved (good)` | `Objects deleted / deformed / identity lost (bad)` | `Unsure`
3. **Delivery Verdict (All Items):**
   - *"As an end user who only sees the final delivered picture, is this preservation quality acceptable?"*
     - Choices: `Acceptable` | `Unacceptable` | `Borderline`
   - **Optional Note:** Free-text explanation of the specific flaw.

---

## 6. Open Questions for the Drafter and the User

### For the Drafter (Sol / PM):
1. **Model Backbone Selection for Perceptual Features:**  
   `transformers==5.17.0` is already installed, which gives us immediate access to `facebook/dinov2-small` and `openai/clip-vit-base-patch32` without any new pip dependencies. Does the project approve downloading and caching the DINOv2 weights under `<project_root>/models/` or `.cache/` for this technical verification check, or must the metric remain strictly convolutional / non-transformer?
2. **Execution Platform (CPU vs. GPU):**  
   Per AGENTS.md Rule 7, default verification runs on CPU. `dinov2-small` takes ~350 ms on CPU per pair, and DISTS takes ~250 ms. Is a ~300–600 ms CPU verification latency budget acceptable for technical verification of each candidate, or should the verifier utilize the local 8 GB GPU when available (~15 ms)?
3. **DISTS vs. LPIPS Dependency:**  
   DISTS is mathematically superior for diffusion models because it decouples texture similarity from structural similarity. However, DISTS requires importing a PyTorch implementation (either a standalone module in `src/image_correction/` or the `DISTS_pytorch` package). Would the PM approve adding a clean, self-contained `dists.py` PyTorch module under `src/image_correction/` to avoid an external package install?

### For the User:
1. **Tolerance for Harmless Texture Resynthesis:**  
   In whole-frame native routes (`qwen-image-images-edit` and `flux2-klein-images-edit`), the editor regenerates all pixels through a VAE, causing subtle grain and grass/fabric texture variations outside the edit mask. Do you consider high-frequency texture resynthesis acceptable as long as object shapes, faces, text, and scene composition remain intact?
2. **Strictness on Boundary Seams vs. Native Halos:**  
   When an editor edits an object in `native_only`, there is often a 2–4 pixel soft color transition at the mask perimeter. Should border halos be evaluated as strict defects (NEEDS_REVIEW) or tolerated up to a mild perceptual threshold?
3. **Approval to Generate the 60-Item Bad-Case Evaluation Batch:**  
   Do you approve generating the 60-item bad-case-focused batch (25 Qwen, 20 FLUX, 5 SDXL, 10 Global Relight) across diverse scenes to serve as the official N4 calibration and test splits?

