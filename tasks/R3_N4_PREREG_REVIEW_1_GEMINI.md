# Cross-Family Review Report: R3-P N4 Preservation Metric Pre-Registration Draft

**Reviewer:** Cross-Family Reviewer (Gemini 3.8 Flash High)  
**Document Under Review:** [`files/tasks__R3_N4_PREREGISTRATION_DRAFT.md`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-n4-g/files/tasks__R3_N4_PREREGISTRATION_DRAFT.md) (R3-P N4 pre-registration draft, authored by GPT-6.1 Sol, 2026-10-08)  
**Baseline & Workspace Context:**
- [`TASK_AND_REPORT.md`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-n4-g/TASK_AND_REPORT.md) (R3-P task log: N1, N2, N3 pre-registration, calibration, and results)
- [`files/tasks__R3_N4_METRIC_OPTIONS_GEMINI.md`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-n4-g/files/tasks__R3_N4_METRIC_OPTIONS_GEMINI.md) (prior exploratory metric options report; unverified model knowledge)
- [`files/src__image_correction__bounded_drift_scoring.py`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-n4-g/files/src__image_correction__bounded_drift_scoring.py) (N3 ingestion and scoring implementation)
- [`diff.patch`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-n4-g/diff.patch) (patch introducing the draft)

---

## 1. Executive Summary & Review Scope

The R3-P N4 draft proposes replacing the rigid 24-threshold, low-level pixel/edge metric suite from N3 with a perceptual preservation verification suite based on **DINOv2-S/14 patch-token cosine distances** (evaluating far-field and boundary regions) and **multiscale structural similarity (MS-SSIM)** (evaluating wholly protected crops), accompanied by a fixed grid-search calibration algorithm, operating rate targets ($\ge 90\%$ bad detection, $\le 20\%$ good non-clear rate), and a proposed 60-item evaluation package.

The draft exhibits commendable rigor in several critical dimensions:
- It adheres strictly to the pre-registration boundary: no weights were downloaded, no dependencies installed, and all runtime tests are properly marked `not_run`.
- External library licensing, weight origins, and exact Git/commit hashes for DINOv2 and `pytorch-msssim` are surfaced with full provenance and flagged for user/PM approval.
- It abandons N3's brittle 100% resubstitution requirement, rejects synthetic bads as calibration denominators, and formalizes transitive source-block leak prevention.

However, the draft contains **fatal structural, geometric, and feasibility defects** that prevent it from functioning as an executable pre-registration:
1. **P0 Data Feasibility Deadlock:** The draft mandates an independent held-out split of 12 items per primary route across $\ge 5$ unexposed source blocks, restricted exclusively to existing `runs/` archives without new generation. Yet, workspace evidence confirms that **all 10 source blocks in the WP8 archive were already exposed in N3** (`held_out_3_seen=yes`) and are legally restricted to calibration only. There are literally zero unexposed source blocks in `runs/r2-editor-comparison`. Furthermore, existing Qwen runs have zero bads and are disqualified by canvas displacement. Approving this pre-registration guarantees an immediate abort at the PM inventory stage.
2. **P1 Boundary Token Contamination:** In defining $D_{\text{band}}$, tokens are assigned to the boundary band $B$ if *any* pixel of their $14 \times 14$ patch intersects $B$. Because $B$ directly borders the edit mask $M$, boundary-straddling patches contain pixels that were legitimately edited inside $M$. Taking the `max` over tokens causes $D_{\text{band}}$ to measure the intentional edit itself, generating massive false rejections on valid edits.
3. **P1 Geometric Inapplicability Deadlock with MS-SSIM:** Requiring that an unpadded $224 \times 224$ crop lie 100% inside $O$ on a rigid 112-stride grid makes $M_{\text{out}}$ `unavailable` for any image whose edit mask intersects all 112-stride grid squares, failing valid edits closed as `unverifiable`.
4. **P1 Anti-Margin Calibration Optimization:** The tie-breaker minimizes $T_{\text{far}} + T_{\text{band}} + T_{\text{ms}}$, which actively selects the strictest, lowest threshold right against the calibration goods, destroying the safety margin and guaranteeing high false-rejection rates on unseen test goods.

Because of these blocking issues, the draft cannot be recommended for user approval in its current form.

---

## 2. Evaluation Against Mandated Review Dimensions

### 2.1 Scientific Validity
- **Perceptual Preservation Inside vs. Outside Mask:** The core premise—using self-supervised ViT patch features (DINOv2) to distinguish semantic degradation from benign diffusion resynthesis—is scientifically sound and directly addresses N3's failure mode (where benign high-frequency latent drift tripped pixel-difference thresholds). However, ViT patch token representation is context-aware via self-attention: inside edits alter the features of unedited outside tokens within the same $224 \times 224$ window. Using a hard `max` token distance magnifies this sensitivity.
- **Boundary Band vs. Inside Edits:** In Section 5 (line 77), assigning patches that intersect $B$ without excluding pixels from $M$ breaks the fundamental contract of preservation: changes inside the approved mask $M$ are legitimate, but their inclusion in boundary patches contaminates $D_{\text{band}}$.
- **Legitimate Global Changes (Relight):** The draft correctly recognizes that global relighting legitimately alters luminance and color, and properly exempts color metrics ($\Delta E_{00}$) and MS-SSIM. However, defining `D_global_tile` as the maximum token distance across the native grid is scientifically flawed: any realistic relight creates localized specular highlights or deep shadow gradients that will trigger high patch distances, causing `D_global_tile` to fail good relights.
- **Seam Detection:** Automated boundary seam evaluation for composite routes is effectively abandoned in N4 (relegated to "manual seam review" and diagnostic controls). While native whole-frame routes do not have composite seams, composite routes remain part of the delivery architecture. The omission of an automated seam check leaves SDXL composite without automated preservation gating.

### 2.2 Exact Computability
- **Ambiguities in Geometry:** Line 75 specifies appending `dimension-224` to stride coordinates, but does not explicitly specify the execution order between edge-replication padding and coordinate generation for axes shorter than 224.
- **Nearest-Rank Quantile:** Line 79 specifies `ceil(0.95*n)` in ascending order without clarifying 0-based vs. 1-based indexing, creating a potential off-by-one difference between independent implementations.
- **Unverifiable vs. Diagnostic Precedence:** Line 90 defines `unverifiable` as any missing prerequisite, while Line 96 states that images lacking an eligible MS-SSIM crop have "other geometries [that] are diagnostic." It is ambiguous whether an image lacking a $224 \times 224$ protected crop becomes `unverifiable` (failing closed to review) or is routed out of the stratum as `diagnostic`.

### 2.3 Leakage Control
- **Split Separation:** The transitive closure grouping rule (line 120)—grouping source identity, crop derivatives, edit request families, job lineages, and raw/final siblings—is exemplary.
- **Exposure Rules:** Declaring all 36 items from N3 as permanently calibration-only (`held_out_3_seen=yes`) is strictly enforced and mathematically necessary.
- **Resubstitution Claims:** The draft explicitly forbids using calibration confusion matrices as performance claims, labeling them "resubstitution diagnostics only" (line 148).
- **Per-Class Floors:** Demanding $\ge 5$ decisive goods and $\ge 5$ decisive bads per split per route, with at least 5 independent source blocks, sets a clear statistical floor.

### 2.4 Feasibility on Existing Runs Evidence & 8 GB GPU
- **Archive Shortfall:** Feasibility on existing runs is **completely broken**. The draft demands 12 held-out items across $\ge 5$ independent source blocks from existing runs only. However, the archive in `runs/r2-editor-comparison` contains only 10 source blocks total, all of which are already tainted by N3 exposure.
- **Qwen Feasibility:** Existing Qwen candidates all exhibit a 0.4–2.7 px condition-resolution displacement. Line 73 explicitly states: *"Existing displaced N3 Qwen records may be shown as calibration diagnostics but cannot qualify that route."* Because no new generation is permitted, qualifying Qwen native under this protocol is mathematically impossible.
- **8 GB GPU Co-Residency & Latency:** The draft honestly acknowledges that 8 GB GPU latency and peak VRAM measurements are `not_run`. With 81 crops of $224 \times 224$ per 1024-square canvas, DINOv2 requires 0.98 trillion MACs per candidate. On an 8 GB GPU, DINOv2-S cannot co-reside with FLUX without model eviction. Sol properly specifies an on-demand, non-co-resident lifecycle (line 209).

### 2.5 Honest Statement of the Bad-Case Shortfall
- The draft truthfully reports the historical N3 numbers: 33 good / 3 bad / 0 unsure (line 26).
- It clearly acknowledges that preliminary folders (`wp8-final`, `wp8-final-b`) share the same source blocks as N3 and cannot provide independent test material (line 116).
- It explicitly documents in Risks (line 217) that the confirmed archive cohort cannot produce an independent test split. (However, proposing a binding protocol requiring that impossible split remains a fatal defect).

### 2.6 Dependency and Weight Acquisition
- **Package Hygiene:** Pinned dependencies and licenses are documented with primary source URLs: `transformers==5.17.0` (installed, Apache-2.0), `pytorch-msssim==1.0.0` (absent, MIT, wheel hash verified).
- **Weight Hygiene:** DINOv2 weights (`facebook/dinov2-small`, revision `ed25f3a31f01632728cabb09d1542f84ab7b0056`, safetensors SHA-256 `ae1e99fc...`) are pinned and verified against remote metadata.
- **Approval Gate:** The draft explicitly halts execution and requires PM and user approval before any wheel install or weight download (line 67).
- **Rejection of DISTS/VGG:** The draft soundly explains why DISTS was not selected (unresolved VGG weight licenses, external dependencies).

### 2.7 Configuration Impact
- The prospective configuration audit (lines 153–214) provides an exhaustive 30-row inventory covering model paths, package versions, crop geometry, thresholds, resource budgets, and literal classifications (`configurable`, `artifact-bound`, `protocol-bound`, `safety-bound`).
- No hidden source defaults or unvalidated dicts are introduced.

### 2.8 Open Questions for the User
- Lines 223–230 present five focused questions for the user covering texture resynthesis tolerance, exterior halo strictness, pilot dataset approval, dependency/weight acquisition, and labeling ownership.

### 2.9 Consistency with N3 Lessons
- Replaces 100% resubstitution with operating rate targets ($\ge 90\%$ bad detection, $\le 20\%$ good non-clear).
- Discards synthetic bads from test evaluation denominators.
- Preserves the fail-closed binding principles of N3 ingestion while isolating N4 under a new schema namespace.

---

## 3. Findings Table & Detailed Finding Cards

### Summary Table

| Finding ID | Severity | Section | Summary of Defect | Basis |
|---|---|---|---|---|
| **F-01** | **P0** | Bad-case label round and splits (lines 107–123) | Impossible data feasibility contract: demands unexposed held-out blocks from existing runs where zero unexposed blocks exist. | Reasoned from text & workspace archive inspection |
| **F-02** | **P1** | Fixed metric computations (line 77) | $D_{\text{band}}$ token assignment includes mixed $M/B$ patches, causing intentional edits inside $M$ to trigger boundary violations. | Reasoned from mathematical & geometric analysis |
| **F-03** | **P1** | Fixed metric computations (line 78) & Decision rule (lines 90, 96) | Mandatory unpadded $224 \times 224$ protected crop requirement fails valid edits closed when edit geometry intersects all grid tiles. | Reasoned from text & geometry |
| **F-04** | **P1** | Decision rule and calibration algorithm (line 101) | Anti-margin calibration tie-breaker minimizes $T$, squeezing thresholds against calibration goods and destroying test generalization. | Reasoned from statistical decision theory |
| **F-05** | **P2** | Fixed metric computations (line 79) | `D_global_tile` uses maximum token distance across the entire native canvas, making relight invariance hypersensitive to highlights/shadows. | Reasoned from domain physics & text |
| **F-06** | **P2** | Authority & scope (lines 15, 20) / Decision rule (line 95) | Automated boundary seam verification for composite routes is abandoned without formal decoupling or replacement. | Reasoned from text comparison with N3 brief |
| **F-07** | **P2** | Decision rule and calibration algorithm (lines 90, 96) | Specification ambiguity between `unverifiable` (fail closed) and `diagnostic` (stratum exclusion) when geometric prerequisites are absent. | Reasoned from text inconsistency |
| **F-08** | **P3** | Fixed metric computations (line 79) | Nearest-rank 95th percentile index formula (`ceil(0.95*n)`) lacks 0-based vs. 1-based indexing clarity. | Reasoned from text |
| **F-09** | **P3** | Fixed metric computations (line 75) | Negative coordinate handling in `dimension - 224` during grid construction on sub-224 axes requires explicit execution ordering. | Reasoned from text |

---

### Detailed Finding Cards

#### [F-01] P0: Self-Contradictory and Infeasible Data Contract
- **Severity:** P0 (Blocking Pre-Registration Defect)
- **Section:** Section "Bad-case label round and splits" (lines 107–123) and "Risks and questions" (lines 217, 226).
- **What is wrong:** The draft mandates a 60-item evaluation package containing exactly 24 Qwen and 24 FLUX candidates partitioned into 12 calibration and 12 held-out items per route (line 111–112). It enforces that each split requires $\ge 5$ decisive goods, $\ge 5$ decisive bads, and $\ge 5$ independent source blocks (line 122), drawn strictly from *"already existing `runs/` evidence only. No generation, new model/provider calls... are part of the label round"* (line 107). However:
  1. All candidates in `runs/r2-editor-comparison` originate from the 10 WP8 test cases.
  2. All 10 WP8 cases were already evaluated in N3 and are legally designated `held_out_3_seen=yes`, which line 120 restricts to *calibration-only*.
  3. Consequently, there are **exactly zero unexposed source blocks** in existing runs to populate the mandatory 5 held-out blocks.
  4. In existing runs, Qwen has zero labeled bads (all 5 were labeled good by the user).
  5. All existing Qwen candidates suffer from condition-canvas displacement, which line 73 explicitly rules out from route qualification.
- **Why it matters:** A pre-registration cannot pre-register an experiment known to be impossible. If the user approves this draft, the implementation agent will execute the PM inventory and immediately abort with `insufficient_sample` / `ineligible`. The pre-registration would fail before evaluating a single image.
- **Minimal fix:** Decouple the pre-registration into two executable stages:
  1. **Phase 1 (Offline Calibration Pilot on Existing Archive):** Pre-register threshold fitting and diagnostic separation strictly as an exploratory calibration exercise on the 36 known WP8 rows, measuring whether DINOv2 and MS-SSIM separate the FLUX goods from the 2 real FLUX bads without claiming held-out generalization.
  2. **Phase 2 (Independent Held-Out Confirmation):** Explicitly require the PM and user to authorize a fresh GPU generation batch (with matched Qwen canvases and failure-enriched prompts) to create the independent held-out split before any test scoring is executed.
- **Basis:** Reasoned from text analysis and verified against workspace evidence (`TASK_AND_REPORT.md:831-843, 897-903`, `bounded_drift_scoring.py:56-62`).

---

#### [F-02] P1: Boundary Band Token Contamination from Inside Edits
- **Severity:** P1 (High / Scientific Validity & Exact Computability)
- **Section:** Section "Fixed metric computations", subsection 5 "Localized DINO scores" (line 77).
- **What is wrong:** Line 77 defines localized token assignment: *"A token contributes to a region if any real pixel of that patch intersects the region. Define `D_far` as the maximum distance over all crop tokens intersecting `F`; `D_band` similarly for `B`... Mixed inside/outside patches are included conservatively."*
  Because the exterior band $B$ is a 16 px dilation strip immediately adjacent to the support mask $M$, $14 \times 14$ patches along the boundary will contain pixels in $M$ and pixels in $B$. Under the draft's rule, these mixed patches contribute to $B$. But pixels inside $M$ were legitimately modified by the user's edit instruction. Because $D_{\text{band}}$ is defined as the *maximum* distance over all tokens intersecting $B$, it will select these mixed patches whose high feature distance is driven by the intentional edit inside $M$, rather than an unintended boundary artifact in $B$.
- **Why it matters:** Legitimate local edits that touch or cross a patch boundary will register large feature distances ($d \approx 0.5 - 0.9$). Because the decision rule requires $D_{\text{band}} \le T_{\text{band}}$, valid edits will be falsely rejected as boundary violations. To prevent false rejections, calibration would be forced to inflate $T_{\text{band}}$ near 1.0, destroying the metric's ability to catch real boundary halos.
- **Minimal fix:** Change the region assignment rule for preservation evaluation: A token contributes to $B$ if and only if its $14 \times 14$ patch has **zero intersection with $M$** ($\text{patch} \cap M = \emptyset$) and intersects $B$. Alternatively, define an inner exclusion buffer or require that $\ge 80\%$ of the patch pixels lie within $O$.
- **Basis:** Reasoned from mathematical and geometric properties of patch tokenization (`tasks__R3_N4_PREREGISTRATION_DRAFT.md:74, 77`).

---

#### [F-03] P1: Geometric Inapplicability Deadlock with MS-SSIM Crops
- **Severity:** P1 (High / Scientific Validity & Computability)
- **Section:** Section "Fixed metric computations", subsection 6 "MS-SSIM protected-crop score" (line 78) and Section "Decision rule" (lines 90, 96, 101).
- **What is wrong:** Line 78 mandates: *"Only native grid crops whose entire real rectangle lies in `O` and whose two dimensions are at least 224 qualify; no padded/partially protected crop... No eligible crop means unavailable."*
  Line 90 establishes that any unavailable score yields `unverifiable`. Line 96 states that a local stratum requires an eligible protected MS-SSIM crop. Line 101 specifies that unverifiable goods count as non-clear (failures).
  On images where edit masks are centrally located, distributed across multiple regions, or where aspect ratios leave no aligned $224 \times 224$ box completely unedited (even if 75% of the total canvas is unedited), $M_{\text{out}}$ cannot be computed.
- **Why it matters:** Coupling the gating decision to the existence of an unpadded $224 \times 224$ crop on a rigid 112-stride grid introduces an artificial geometric failure mode. Perfectly preserved edits with non-convenient mask geometries are automatically marked `unverifiable` and rejected.
- **Minimal fix:** Formulate MS-SSIM as an auxiliary conditional check: If an eligible protected crop exists, enforce $M_{\text{out}} \le T_{\text{ms}}$; if no crop qualifies, report $M_{\text{out}} = \text{not\_applicable}$ and evaluate the decision rule using $D_{\text{far}} \le T_{\text{far}} \land D_{\text{band}} \le T_{\text{band}}$ without failing closed. Alternatively, search for any arbitrary unedited $224 \times 224$ rectangle rather than restricting to the 112-stride grid, or revert to single-scale SSIM ($11 \times 11$ window) which fits much smaller unedited regions.
- **Basis:** Reasoned from text and geometry (`tasks__R3_N4_PREREGISTRATION_DRAFT.md:78, 90, 96, 101`).

---

#### [F-04] P1: Anti-Margin Calibration Tie-Breaker
- **Severity:** P1 (High / Statistical Validity)
- **Section:** Section "Decision rule and calibration algorithm" (line 101).
- **What is wrong:** Line 101 specifies the calibration optimization objective: *"Among candidates with calibration good non-clear rate at most 0.20, maximize bad metric-flagged rate; ties minimize good non-clear rate, then minimize `T_far+T_band+T_ms`, then lexicographically `(T_far,T_band,T_ms)`."*
  Because the acceptance rule is $D \le T$, a smaller threshold is stricter. When multiple threshold triplets separate the calibration data (e.g. all bads are flagged and all goods pass), minimizing $T$ selects the smallest possible threshold—pinning $T$ directly adjacent to the highest calibration good.
- **Why it matters:** Squeezing the threshold against the calibration goods leaves zero headroom for benign latent diffusion noise on unseen images. On held-out data, slight stochastic texture drift will push valid goods above $T$, inducing widespread false rejections. This actively repeats the exact failure mechanism of N3 (where FLUX goods failed because thresholds were pinned to training goods).
- **Minimal fix:** Replace threshold minimization with margin maximization: In the case of ties, select the threshold triplet that maximizes the distance to the nearest calibration samples (the midpoint of the empirical gap between the highest good and lowest bad for each metric), ensuring symmetric headroom.
- **Basis:** Reasoned from statistical decision theory and N3 empirical evidence (`TASK_AND_REPORT.md:208, 925`, `tasks__R3_N4_PREREGISTRATION_DRAFT.md:101`).

---

#### [F-05] P2: Hypersensitivity of `D_global_tile` to Relighting Extremes
- **Severity:** P2 (Medium / Scientific Validity)
- **Section:** Section "Fixed metric computations", subsection 7 "Global relight diagnostics" (line 79).
- **What is wrong:** `D_global_tile` is defined as the *maximum* corresponding-token distance across all native grid crops. In any legitimate global relight (e.g. noon-to-dusk, warm relight, dramatic backlighting), localized specular reflections, shadow boundaries, or bright highlights will cause individual patch tokens to diverge significantly in DINO feature space. Taking the maximum token distance across the entire canvas ensures that `D_global_tile` reflects the most extreme localized illumination shift rather than whole-scene structural preservation.
- **Why it matters:** The user's explicit mandate in Decision 153 is that global edits should pass when visual verifiers confirm the target and structural metrics show no lost or added objects. A hard maximum over thousands of tokens will fail legitimate global relights.
- **Minimal fix:** Replace the global maximum with a robust upper quantile (e.g. 95th or 98th percentile, consistent with `D_global_scene`), or average the distances of the top 5% worst patches.
- **Basis:** Reasoned from domain physics and text analysis (`TASK_AND_REPORT.md:15, 39`, `tasks__R3_N4_PREREGISTRATION_DRAFT.md:79`).

---

#### [F-06] P2: Unresolved Automated Seam Verification for Composite Routes
- **Severity:** P2 (Medium / Architecture Consistency)
- **Section:** Section "Authority, objective and scope" (lines 15, 20) and Section "Decision rule" (line 95).
- **What is wrong:** The draft removes automated boundary seam evaluation for `sdxl-images-edit` composite finals, relegating seams to "manual seam review" and diagnostic controls (line 95), while providing no perceptual seam metric formula or configuration thresholds.
- **Why it matters:** Automated seam checking was a foundational goal of the R3-P task (TASK_AND_REPORT.md lines 40, 128) to eliminate manual inspection of composite boundaries. Abandoning seam automation leaves composite routes permanently dependent on human review.
- **Minimal fix:** Explicitly clarify in Section 1 and Section 4 that N4 focuses exclusively on whole-frame native preservation (`native_only`), and that composite boundary seam verification is formally decoupled and assigned to a separate, dedicated task.
- **Basis:** Reasoned from comparison with N3 task brief (`TASK_AND_REPORT.md:40, 128` vs `tasks__R3_N4_PREREGISTRATION_DRAFT.md:15, 95`).

---

#### [F-07] P2: Ambiguity Between `unverifiable` and `diagnostic` Dispositions
- **Severity:** P2 (Medium / Computability & Reproducibility)
- **Section:** Section "Decision rule and calibration algorithm" (lines 90, 96).
- **What is wrong:** Line 90 defines `unverifiable = any required score/input/model/resource prerequisite is unavailable`. Line 96 states: *"A local stratum requires nonempty far and band regions and an eligible protected MS-SSIM crop; other geometries are diagnostic."*
  The text does not specify whether an image lacking an eligible protected crop emits `outcome = unverifiable` (which triggers a fail-closed review disposition in production) or `status = diagnostic` (which excludes the item from the local stratum denominator during calibration/testing).
- **Why it matters:** Two independent engineers implementing this specification could produce different evaluation tables: one counting missing-crop items as unverifiable failures, the other filtering them out as non-stratum diagnostics.
- **Minimal fix:** Specify an explicit two-stage gate: Stage 1 filters candidate eligibility based on geometry (emitting `ineligible_geometry: diagnostic`), and Stage 2 evaluates eligible stratum items (where missing model weights, corrupted files, or numerical failures emit `unverifiable`).
- **Basis:** Reasoned from text inconsistency (`tasks__R3_N4_PREREGISTRATION_DRAFT.md:90, 96`).

---

#### [F-08] P3: Quantile Nearest-Rank Indexing Precision
- **Severity:** P3 (Low / Precision)
- **Section:** Section "Fixed metric computations", subsection 7 (line 79).
- **What is wrong:** The rank formula for nearest-rank 95th percentile is specified as `ceil(0.95*n) in ascending order`. In 0-indexed languages like Python, accessing `tokens[ceil(0.95*n)]` selects the element at rank $\text{ceil}(0.95n) + 1$, introducing a 1-element positive bias.
- **Why it matters:** Minor off-by-one discrepancy in diagnostic percentile calculations across implementations.
- **Minimal fix:** Explicitly state 0-indexed syntax: `sorted_tokens[max(0, math.ceil(0.95 * n) - 1)]`.
- **Basis:** Reasoned from text (`tasks__R3_N4_PREREGISTRATION_DRAFT.md:79`).

---

#### [F-09] P3: Sub-224 Axis Extension Ordering
- **Severity:** P3 (Low / Implementation Cleanliness)
- **Section:** Section "Fixed metric computations", subsection 3 (line 75).
- **What is wrong:** Line 75 defines grid positions as full-crop stride positions plus `dimension - 224`, then states: *"If an axis is shorter than 224, extend only bottom/right by edge replication"*. If an axis is shorter than 224, calculating `dimension - 224` prior to extension produces a negative coordinate.
- **Why it matters:** Ambiguity in the order of operations between dimension padding and coordinate generation.
- **Minimal fix:** State explicitly that edge-replication padding to at least $224 \times 224$ precedes all coordinate calculations.
- **Basis:** Reasoned from text (`tasks__R3_N4_PREREGISTRATION_DRAFT.md:75`).

---

## 4. Non-Blocking Notes & Suspicions

1. **ViT Receptive Field / Self-Attention Bleed on Far Field:** Even when a patch lies entirely in the far field $F$, if that patch is processed within a $224 \times 224$ crop that also overlaps $M$, the transformer's 12 attention layers will mix representations from $M$ into the tokens of $F$. Taking the maximum token distance across the entire canvas will naturally select the tokens in $F$ that were closest to the edit. Replacing `D_far = max(...)` with a 95th or 98th percentile over far tokens would offer far greater empirical stability against contextual attention leakage.
2. **Computational Budget on CPU:** Sol's analytical derivation of ~0.98 trillion MACs for 81 crops of DINOv2-S is correct and refutes the earlier optimistic single-crop estimates from Gemini. On CPU, executing 81 ViT forward passes sequentially with batch size 1 will take roughly 4–8 seconds per candidate image. While completely feasible for an offline batch of 60 images (~5 minutes), it is too slow for real-time interactive user flows without GPU execution or batch optimization.
3. **Qwen Matched Canvas Dependency:** Decision 169(a) prioritized Qwen native verification. However, unless the adapter's condition-canvas resolution is updated to match the target canvas, Qwen native outputs will always exhibit a 0.4–2.7 px displacement that fails tight preservation checks. Qualifying Qwen native remains blocked on adapter fixes and GPU requalification.

---

## 5. Coverage Table

| Evaluation Dimension | Mandated Criterion | Status in Draft | Review Finding / Assessment |
|---|---|---|---|
| **Scientific Validity** | Perceptual metric choice (inside vs. outside mask) | **Defective** | DINOv2 choice is sound, but $D_{\text{band}}$ token assignment includes mixed $M/B$ patches, measuring inside edits (**F-02**). |
| **Scientific Validity** | Global relight evaluation | **Partially Sound** | Correctly exempts color/SSIM, but `D_global_tile` maximum is hypersensitive to relighting highlights (**F-05**). |
| **Scientific Validity** | Boundary seam detection | **Incomplete** | Automated composite seam detection is dropped/deferred without clean architectural decoupling (**F-06**). |
| **Exact Computability** | Implementation without unspecified choices | **Mostly Complete** | Token extraction, preprocessing, and metrics are mostly exact, but suffer from edge ambiguities (**F-07**, **F-08**, **F-09**). |
| **Leakage Control** | Calibration vs. held-out split separation | **Exemplary** | Transitive source-block grouping, frozen threshold artifacts, and exposure rules are rigorously specified. |
| **Leakage Control** | No resubstitution claims | **Complete** | Explicitly treats calibration matrices as fit diagnostics only; forbids accuracy claims. |
| **Feasibility** | Existing `runs/` evidence availability | **Failed** | Mandates 12 held-out items across $\ge 5$ unexposed source blocks from `runs/` where 0 unexposed blocks exist (**F-01**). |
| **Feasibility** | Execution on 8 GB GPU / CPU limits | **Sound** | Correctly marks benchmarks `not_run`, specifies on-demand lifecycle, and bounds resource budgets. |
| **Honest Reporting** | Shortfall against targets & past data | **Complete** | Truthfully states N3 ground truth (33/3/0), Qwen displacement gap, and archive recruitment limits. |
| **Dependencies & Licensing** | Legal facts, pinned sources, approval gates | **Exemplary** | Pinned Git commits, wheel hashes, license review (Apache-2.0, MIT), and explicit approval boundaries prior to download. |
| **Configuration Impact** | Comprehensive audit & literal classification | **Exemplary** | Exhaustive 30-row prospective audit table; strict classification into configurable, artifact-bound, protocol-bound, safety-bound. |
| **Open Questions** | Explicit questions for user review | **Complete** | Five actionable questions covering texture tolerance, halo strictness, pilot scope, dependencies, and ownership. |
| **Consistency** | Alignment with N3 lessons learned | **Partially Sound** | Adopts rate targets and drops synthetic bads, but repeats N3's over-tight threshold pinning via minimization tie-breaker (**F-04**). |

---

## 6. Handoff

- **Current status:** REVIEW COMPLETE. The R3-P N4 pre-registration draft authored by GPT-6.1 Sol has been evaluated in detail against project working rules, mathematical contracts, and physical workspace evidence.
- **What was already done:**
  1. Complete source and document review of `TASK_AND_REPORT.md`, `files/tasks__R3_N4_PREREGISTRATION_DRAFT.md`, `files/tasks__R3_N4_METRIC_OPTIONS_GEMINI.md`, `files/src__image_correction__bounded_drift_scoring.py`, and `diff.patch`.
  2. Verified workspace archive constraints: confirmed all 10 WP8 cases are already exposed (`held_out_3_seen=yes`), confirming the infeasibility of the proposed held-out split.
  3. Identified 9 concrete findings (1 P0, 3 P1, 3 P2, 2 P3) covering data feasibility, boundary band token contamination, geometric inapplicability, anti-margin optimization, global relighting extremes, and computability edge cases.
  4. Formulated minimal mathematical and procedural fixes for every finding.
- **What the next agent must do:**
  1. The author (GPT-6.1 Sol) or PM must revise [`tasks/R3_N4_PREREGISTRATION_DRAFT.md`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-n4-g/files/tasks__R3_N4_PREREGISTRATION_DRAFT.md) to address the blocking findings:
     - Reformulate the pilot scope to a feasible two-phase plan (Phase 1 calibration-only pilot on existing WP8 rows; Phase 2 held-out confirmation dependent on an authorized fresh GPU generation batch).
     - Fix boundary token assignment in $D_{\text{band}}$ by requiring $\text{patch} \cap M = \emptyset$.
     - Make $M_{\text{out}}$ conditional/auxiliary so that images lacking $224 \times 224$ protected crops do not fail closed.
     - Replace the threshold minimization tie-breaker with margin maximization / interval midpoint selection.
  2. Resubmit the revised pre-registration for fresh cross-family review before seeking user approval or creating labeling packages.
- **What must not be repeated:**
  - Do not solicit user labels, create label packages, or run metric code against the draft in its current broken state.
  - Do not claim that an independent held-out split can be extracted from the existing WP8 `runs/r2-editor-comparison` directory without new generation.
  - Do not reuse N3 synthetic bads as calibration denominators.
  - Do not download DINOv2 weights or install `pytorch-msssim` before user approval.

VERDICT: FAIL
