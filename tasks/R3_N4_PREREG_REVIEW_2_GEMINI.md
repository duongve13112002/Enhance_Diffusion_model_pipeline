# Delta Re-Review Report: R3-P N4 Metric Pre-Registration Revision 2

**Reviewer:** Gemini 3.8 Flash (High)  
**Document Under Review:** [`TASK_AND_REPORT.md`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-n4-r2-g/TASK_AND_REPORT.md) (R3-P N4 revised pre-registration draft, delta `f893626..ea4275c`, authored by GPT-6.1 Sol, 2026-10-08)  
**Baseline & Prior Review:** [`files/tasks__R3_N4_PREREG_REVIEW_1_GEMINI.md`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-n4-r2-g/files/tasks__R3_N4_PREREG_REVIEW_1_GEMINI.md)  
**Delta Artifact:** [`diff.patch`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-n4-r2-g/diff.patch)  

---

## 1. Executive Summary & Review Scope

This delta re-review evaluates Revision 2 of the R3-P N4 metric pre-registration draft (delta `f893626..ea4275c`), prepared by GPT-6.1 Sol in response to the initial cross-family review ([`files/tasks__R3_N4_PREREG_REVIEW_1_GEMINI.md`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-n4-r2-g/files/tasks__R3_N4_PREREG_REVIEW_1_GEMINI.md)).

In Revision 1, the draft suffered from a fatal data-feasibility deadlock (F-01 P0), severe mathematical and geometric flaws in boundary token attribution (F-02 P1), geometric fail-closed deadlocks with MS-SSIM crops (F-03 P1), an anti-margin threshold minimization objective that repeated N3's overfitting failure (F-04 P1), and several structural ambiguities regarding global relighting (F-05 P2), seam automation (F-06 P2), and missing-prerequisite dispositions (F-07 P2).

In Revision 2, **all seven findings (F-01 through F-07) have been rigorously, completely, and systematically resolved as class-level fixes**. The author did not apply superficial cosmetic edits; rather, the underlying mathematical, geometric, and protocol definitions were redesigned from first principles:
- The data contract (F-01) replaces the impossible 60-item archive quota with an exhaustive, read-only audit of the physical archive, exposing the true shortfalls (zero unexposed source blocks; class shortages) and presenting three costed, time-bounded user options ((a), (b), (c)) with a clear, non-binding recommendation.
- The spatial token assignment rule (F-02) enforces a strict mask exclusion constraint ($P \cap M = \emptyset$), preventing legitimate edits inside the support mask from leaking into the preservation band.
- MS-SSIM (F-03) is cleanly decoupled from the primary acceptance gate, functioning exclusively as an auxiliary diagnostic on qualifying crops without the ability to veto valid edits.
- The calibration algorithm (F-04) replaces threshold minimization with a strict margin policy ($\delta = 0.02$) and a maximum-slack tie-breaker that actively pushes thresholds away from training goods.
- Global relight evaluation (F-05) replaces the brittle canvas maximum with a robust 95th percentile quantile ($Q_{0.95}$).
- Composite seam verification (F-06) is formally decoupled into a separate proposed task, bounding N4 strictly to native whole-frame preservation.
- Disposition handling (F-07) is unified under a single authoritative, staged decision table with explicit denominator rules.

No regressions were introduced in the changed lines, and no new P0 or P1 defects were identified. The revised pre-registration draft is now fully sound, mathematically consistent, and ready to be submitted for user review and approval.

---

## 2. Re-Review of Prior Findings (F-01 through F-07)

### [F-01] P0: Data Feasibility Contract & Archive Shortfall
- **Prior Finding:** The draft mandated an independent held-out split of 12 items per primary route across $\ge 5$ unexposed source blocks drawn strictly from existing `runs/` archives. However, workspace evidence proved all 10 WP8 cases were already exposed in N3 (`held_out_3_seen=yes`), leaving zero unexposed blocks and rendering the protocol impossible to execute.
- **Delta Evaluation:** **FIXED**.
- **Exact Draft Lines:** [`TASK_AND_REPORT.md` lines 149–188](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-n4-r2-g/TASK_AND_REPORT.md#L149-L188); also [lines 53–55](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-n4-r2-g/TASK_AND_REPORT.md#L53-L55), [lines 60](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-n4-r2-g/TASK_AND_REPORT.md#L60), [lines 117](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-n4-r2-g/TASK_AND_REPORT.md#L117).
- **Class-Level Verification:**
  1. *Honest Presentation of Shortfall:* In lines 151–176, the author presents a rigorous read-only inventory of `runs/r2-editor-comparison/{wp8-final..wp8-final-q}`: 45 candidate PNGs across 6 folders contain only **5 distinct source-image digests** (`2e7b26579d24`, `61188190fad1`, `a8c4b4274261`, `c41a72756486`, `cd22d5573010`), all of which were evaluated in N3 with `held_out_3_seen=yes` and `split=calibration`. The draft explicitly confirms that there are **zero verified unexposed candidate-source blocks** in the nominated archive. It also confirms that existing FLUX data has only 2 real bads (falling short of the calibration floor of 5) and Qwen has 0 bads (plus condition-displacement disqualification).
  2. *Three Concrete User Options:* Lines 178–187 present three explicit options:
     - **Option (a) Fresh calibration and independent held-out generation:** 48 fresh candidates (24 Qwen + 24 FLUX) across 24 fresh source blocks. Cost: 48 local editor calls, up to 24 source generations, 48 labels. Laptop 8 GB GPU-time planning: candidate-stage 143–159 min, full receipt-stage 193–211 min. Can claim: small source-disjoint native-route pilot. Cannot claim: production guarantees, transfer, composite seams.
     - **Option (b) Existing-archive calibration-only pilot:** Reuses the 36 known role rows (27 raw identities) as exposed calibration diagnostics. Cost: 0 generation calls, CPU-only scoring. Laptop GPU-time: 0 minutes. Can claim: descriptive feature distributions, diagnostic separation on 2 FLUX bads. Cannot claim: held-out generalization, threshold adoption, route qualification.
     - **Option (c) Independent FLUX-only confirmation pilot (defer Qwen):** 24 fresh FLUX candidates on 24 fresh source blocks. Cost: 24 editor calls, 24 labels. Laptop 8 GB GPU-time: candidate-stage 30–38 min, full receipt-stage 50–61 min. Can claim: FLUX native confirmation. Cannot claim: Qwen completion or composite seams.
  3. *Non-Binding Recommendation Without Choosing for User:* Line 188 explicitly provides a recommendation: *(b) first* if the user desires a zero-cost feasibility check before investing operator/GPU resources, or *(a)* if the user authorizes fresh generation now. Crucially, the draft emphasizes: *"No option is enabled by elapsed time or silence; the user must choose, and the PM records exact scope/budgets before implementation or labels."*
  4. *No Tainted Data Reuse:* Held-out data is either marked `not_run` (Option b) or requires strictly unexposed, freshly generated source blocks under transitive closure (Options a and c).

---

### [F-02] P1: Boundary Band Token Contamination from Inside Edits
- **Prior Finding:** In defining $D_{\text{band}}$, tokens were assigned to boundary band $B$ if any pixel of their $14 \times 14$ patch intersected $B$. Because $B$ directly borders the edit mask $M$, boundary-straddling patches contained legitimate edit pixels inside $M$. Taking the `max` over tokens caused $D_{\text{band}}$ to flag intentional edits as boundary preservation failures.
- **Delta Evaluation:** **FIXED AS A CLASS**.
- **Exact Draft Lines:** [`TASK_AND_REPORT.md` line 95](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-n4-r2-g/TASK_AND_REPORT.md#L95); also [line 56](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-n4-r2-g/TASK_AND_REPORT.md#L56), [line 101](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-n4-r2-g/TASK_AND_REPORT.md#L101), [line 126](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-n4-r2-g/TASK_AND_REPORT.md#L126), [line 139](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-n4-r2-g/TASK_AND_REPORT.md#L139).
- **Class-Level Verification:**
  - The revised token assignment rule establishes a strict geometric invariant:
    $$\text{Primary preservation token } P \implies P \cap M = \emptyset \land \text{unpadded}(P)$$
  - For the far region: $P \subseteq F$.
  - For the exterior band: $P \cap B \ne \emptyset \land P \cap M = \emptyset$.
  - Straddling patches across $B$ and $F$ contribute exclusively to $B$, ensuring far-field $F$ remains completely free of boundary-adjacent tokens.
  - Mixed $M/O$ patches (patches intersecting both $M$ and $O$) are completely excluded from both $D_{\text{far}}$ and $D_{\text{band}}$ and categorized as diagnostic only.
  - The text explicitly notes that while direct pixel contamination is eliminated, ViT self-attention can still allow context to cross the mask edge within a $224 \times 224$ crop, and correctly frames this as an experimental hypothesis to be tested on good calibration samples rather than ignored.

---

### [F-03] P1: Geometric Inapplicability Deadlock with MS-SSIM Crops
- **Prior Finding:** Mandating that an unpadded $224 \times 224$ crop lie 100% inside unedited region $O$ on a rigid 112-stride grid made $M_{\text{out}}$ unavailable for images where masks intersected all grid squares, automatically failing valid edits closed as `unverifiable`.
- **Delta Evaluation:** **FIXED AS A CLASS**.
- **Exact Draft Lines:** [`TASK_AND_REPORT.md` line 96](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-n4-r2-g/TASK_AND_REPORT.md#L96), [line 115](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-n4-r2-g/TASK_AND_REPORT.md#L115), [lines 126–133](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-n4-r2-g/TASK_AND_REPORT.md#L126-L133); also [lines 42, 57, 63](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-n4-r2-g/TASK_AND_REPORT.md#L42-L63), [line 50](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-n4-r2-g/TASK_AND_REPORT.md#L50).
- **Class-Level Verification:**
  - MS-SSIM is formally redefined as a **conditional auxiliary diagnostic**:
    $$\text{No eligible } 224 \times 224 \text{ crop} \implies M_{\text{out}} = \text{null}, \; \text{ms\_status} = \text{not\_applicable}, \; \text{reason} = \text{no\_protected\_crop}$$
  - The item remains fully scorable in its eligible primary stratum and decisive denominators: it is evaluated solely under the registered two-score DINO rule ($D_{\text{far}} \le T_{\text{far}} \land D_{\text{band}} \le T_{\text{band}}$).
  - The primary decision rule (lines 126–131) and configuration audit (line 50) completely remove `T_ms` and `max_ms_ssim_distance` from the acceptance gate: MS-SSIM has no fitted cutoff and zero veto authority.
  - A runtime/numerical failure on an eligible crop emits $\text{ms\_status} = \text{unavailable}$ without altering primary DINO outcomes. Thus, mask geometry alone can never fail a valid edit.

---

### [F-04] P1: Anti-Margin Calibration Tie-Breaker
- **Prior Finding:** In calibration, ties minimized $T_{\text{far}} + T_{\text{band}} + T_{\text{ms}}$, which squeezed thresholds tightly against calibration goods, leaving zero headroom for benign latent diffusion variance on unseen test images and repeating N3's overfitting failure.
- **Delta Evaluation:** **FIXED AS A CLASS**.
- **Exact Draft Lines:** [`TASK_AND_REPORT.md` lines 137–143](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-n4-r2-g/TASK_AND_REPORT.md#L137-L143); also [line 58](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-n4-r2-g/TASK_AND_REPORT.md#L58), [line 77](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-n4-r2-g/TASK_AND_REPORT.md#L77), [line 118](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-n4-r2-g/TASK_AND_REPORT.md#L118), [line 141](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-n4-r2-g/TASK_AND_REPORT.md#L141).
- **Class-Level Verification:**
  - *Stated Safety Margin:* The draft introduces an explicit, frozen minimum margin parameter:
    $$\delta = \text{fit.min\_absolute\_margin} = 0.02$$
  - *Goods Lower Bound Envelope:* For each primary score $j \in \{\text{far}, \text{band}\}$, let $g_j = \max_{\text{goods}}(d_{ij})$ across scorable calibration goods. The search space is bounded below by $L_j = g_j + \delta$. If $L_j > 1$, calibration halts with `calibration_failed`: the algorithm explicitly forbids clipping the margin or sacrificing goods to force a fit.
  - *Headroom Feasibility Constraint:* For every candidate threshold pair $T = (T_{\text{far}}, T_{\text{band}}) \in G_{\text{far}} \times G_{\text{band}}$, the slack on goods is $\rho_{\text{good}} = \min_{i,j}(T_j - d_{ij})$ and the rejection slack on flagged bads is $r_i = \max_j(d_{ij} - T_j)$, with $\rho_{\text{bad}} = \min_{i \in \text{flagged bads}}(r_i)$. Feasibility strictly requires:
    $$\rho = \min(\rho_{\text{good}}, \rho_{\text{bad}}) \ge \delta$$
  - *Margin-Maximizing Objective:* Ties among feasible candidates maximize bad detection rate, minimize good non-clear rate, **maximize $\rho$**, maximize $\rho_{\text{good}}$, and resolve exact residual ties by choosing the lexicographically **largest** $(T_{\text{far}}, T_{\text{band}})$. Squeezing thresholds against goods is mathematically prohibited.

---

### [F-05] P2: Hypersensitivity of `D_global_tile` to Relighting Extremes
- **Prior Finding:** `D_global_tile` was defined as the maximum token distance across all native grid crops, ensuring that localized specular reflections or deep shadow gradients in legitimate relighting would trigger false rejections.
- **Delta Evaluation:** **FIXED AS A CLASS**.
- **Exact Draft Lines:** [`TASK_AND_REPORT.md` line 97](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-n4-r2-g/TASK_AND_REPORT.md#L97); also [line 59](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-n4-r2-g/TASK_AND_REPORT.md#L59), [line 65](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-n4-r2-g/TASK_AND_REPORT.md#L65), [line 142](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-n4-r2-g/TASK_AND_REPORT.md#L142).
- **Class-Level Verification:**
  - The canvas maximum is replaced by a frozen upper quantile for both tile-level and scene-level summaries:
    $$D_{\text{global\_tile}} = Q_{0.95}(d), \quad D_{\text{global\_scene}} = Q_{0.95}(d)$$
  - Quantile computation is rigorously formalized using zero-based nearest-rank indexing:
    $$Q_q(x) = \text{sorted}(x)[\max(0, \lceil q \cdot n \rceil - 1)]$$
  - Localized specular highlights or shadow boundaries affecting less than 5% of tokens no longer dominate the summary.
  - The canvas maximum is retained purely as a diagnostic location without veto authority. The draft truthfully reports that while extreme outliers no longer dominate, sparse real damage in the upper tail could be missed, and keeps global scores diagnostic.

---

### [F-06] P2: Unresolved Automated Seam Verification for Composite Routes
- **Prior Finding:** Automated boundary seam evaluation for composite routes was abandoned without formal decoupling or replacement, leaving composite routes permanently dependent on manual review.
- **Delta Evaluation:** **FIXED AS A CLASS**.
- **Exact Draft Lines:** [`TASK_AND_REPORT.md` line 22](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-n4-r2-g/TASK_AND_REPORT.md#L22); also [lines 15, 24](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-n4-r2-g/TASK_AND_REPORT.md#L15-L24), [line 112](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-n4-r2-g/TASK_AND_REPORT.md#L112), [line 133](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-n4-r2-g/TASK_AND_REPORT.md#L133), [line 122](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-n4-r2-g/TASK_AND_REPORT.md#L122).
- **Class-Level Verification:**
  - Subsection "Composite-route decision (F-06)" explicitly defines the architectural boundary:
    1. N4 scope is formally restricted to whole-frame `native_only` preservation for Qwen and FLUX.
    2. Automated composite boundary seam verification remains a mandatory project requirement, but is formally decoupled into a separate **Composite seam verification** task for the PM to commission.
    3. The draft explicitly prohibits using N4 results to qualify SDXL composite seams or enable automated delivery.
    4. This scope division is formulated as an explicit decision point submitted for user approval (Question 7, line 122).

---

### [F-07] P2: Ambiguity Between `unverifiable` and `diagnostic` Dispositions
- **Prior Finding:** Specification ambiguity existed between `unverifiable` (fail closed) and `diagnostic` (stratum exclusion) when geometric prerequisites (such as MS-SSIM crops) were absent.
- **Delta Evaluation:** **FIXED AS A CLASS**.
- **Exact Draft Lines:** [`TASK_AND_REPORT.md` lines 105–126](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-n4-r2-g/TASK_AND_REPORT.md#L105-L126); also [line 101](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-n4-r2-g/TASK_AND_REPORT.md#L101), [line 144](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-n4-r2-g/TASK_AND_REPORT.md#L144).
- **Class-Level Verification:**
  - Subsection "Authoritative disposition table" provides an unambiguous, 10-row matrix separating lifecycle stages, prerequisite categories, and explicit field states (`eligibility`, `primary_outcome`, `ms_status`, `experiment_status`):
    - *Pre-labeling Route/Scope Exclusions:* $\text{eligibility} = \text{ineligible\_route}$, $\text{primary\_outcome} = \text{not\_applicable}$ (excluded from calibration/test denominators).
    - *Pre-labeling Geometry/Resource Exclusions:* $\text{eligibility} = \text{ineligible\_geometry}$ or $\text{ineligible\_resource\_scope}$ (excluded from population before labeling).
    - *Missing MS-SSIM Crop:* $\text{ms\_status} = \text{not\_applicable}$, $\text{primary\_outcome}$ evaluated normally (retained in decisive denominators).
    - *Post-sealing Technical/Runtime Failures:* $\text{primary\_outcome} = \text{unverifiable}$ (strictly retained in decisive denominators: goods count as non-clear, bads count as not detected).
    - *MS-SSIM Numerical/Runtime Failures:* $\text{ms\_status} = \text{unavailable}$ (primary outcome and denominators unchanged).
    - *Missing Floors or Infeasible Fit:* $\text{experiment\_status} = \text{insufficient\_sample}$ or $\text{calibration\_failed}$ (halts before test evaluation).
  - This eliminates all conflation between diagnostic scope filtering and fail-closed technical refusals.

---

### Status Summary of Prior Findings

| Finding ID | Prior Severity | Status in Revision 2 | Exact Draft Lines | Class-Level Fix Verification |
|---|---|---|---|---|
| **F-01** | **P0** | **Fixed** | Lines 149–188 | Honest inventory of zero unexposed blocks; options (a)/(b)/(c) costed with GPU times; non-binding recommendation; no tainted reuse. |
| **F-02** | **P1** | **Fixed** | Line 95 | Primary preservation tokens require $P \cap M = \emptyset$; mixed $M/O$ patches excluded from both band and far metrics. |
| **F-03** | **P1** | **Fixed** | Lines 96, 115, 126–133 | MS-SSIM relegated to auxiliary diagnostic; absent crop emits `not_applicable`; zero veto authority; primary gate uses DINO only. |
| **F-04** | **P1** | **Fixed** | Lines 137–143 | Frozen margin $\delta = 0.02$; thresholds lower-bounded by $g_j + \delta$; tie-breaker maximizes slack $\rho$ and picks largest $(T_{\text{far}}, T_{\text{band}})$. |
| **F-05** | **P2** | **Fixed** | Line 97 | Replaced global maximum with 95th percentile quantile ($Q_{0.95}$) using exact zero-based rank; maximum retained as diagnostic location. |
| **F-06** | **P2** | **Fixed** | Line 22, 122 | Formal decoupling of composite seam automation into dedicated PM task; N4 restricted strictly to native preservation. |
| **F-07** | **P2** | **Fixed** | Lines 105–126 | Authoritative disposition table separates pre-label eligibility from post-seal outcomes and primary from auxiliary states. |
| **F-08** | **P3** | **Fixed** | Line 97 | Zero-based rank formula $Q_q(x) = \text{sorted}(x)[\max(0, \lceil qn \rceil - 1)]$ eliminates 1-element positive bias. |
| **F-09** | **P3** | **Fixed** | Line 93 | Explicit order of operations: bottom/right edge replication precedes full-crop stride coordinate generation. |

---

## 3. Regression & New Issue Analysis

A comprehensive line-by-line inspection of the diff delta (`diff.patch`) and the revised draft ([`TASK_AND_REPORT.md`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-n4-r2-g/TASK_AND_REPORT.md)) confirms:
- **No regressions in changed lines:** Every modified section adheres strictly to the project rules, preserves immutable hash contracts, and maintains fail-closed verification.
- **No new P0 or P1 defects in changed or unchanged text:** The revised protocol is logically airtight, mathematically sound, and computationally exact.
- **Reconciled Geometry Bounds:** Line 93 updates the native canvas eligibility limits from longest side 1024 / 128 crops to **2048 / 324 crops**. This resolves an internal inconsistency where WP8's $1536 \times 1024$ canvases (requiring 117 crop pairs) were excluded by the draft's own eligibility cap. The derivation of 117 crops at $1536 \times 1024$ and 324 crops at $2048 \times 2048$ is mathematically exact ($13 \times 9 = 117$; $18 \times 18 = 324$). The prospective audit table correctly marks these updated limits as "approval pending" (lines 60–61).

### Non-Blocking Observations & Technical Notes (Style / Informational)

1. **Contextual Attention Leakage Across Boundaries:**
   - *Section & Line:* Section 5, Line 95.
   - *Observation:* The draft explicitly notes: *"Self-attention still includes crop context, so a legitimate inside edit can affect outside tokens; eliminating direct patch contamination does not eliminate that experimental limitation."* This is a scientifically honest acknowledgement. Because DINOv2 uses full self-attention across the 256 tokens in each $224 \times 224$ crop, high-magnitude semantic changes inside $M$ will subtly perturb the feature embeddings of adjacent outside tokens even when their patches are physically disjoint from $M$. If calibration on valid goods reveals elevated $D_{\text{band}}$ values, the implementer will know this stems from contextual attention rather than direct pixel contamination.
2. **Boundary Coverage Tracking:**
   - *Section & Line:* Section 5, Line 95.
   - *Observation:* Requiring $P \cap M = \emptyset$ means that narrow exterior slivers (e.g. less than 14 pixels wide between mask protrusions) will contain no eligible primary tokens. The draft correctly requires tracking `union coverage/omitted-pixel counts for B and F` to ensure that spatial blind spots are transparently audited.
3. **Planning Arithmetic vs. GPU Preflight:**
   - *Section & Line:* Section "Explicit data options", Lines 182–186.
   - *Observation:* The estimated GPU times for Option (a) (143–159 min candidate-stage, 193–211 min full receipt-stage) and Option (c) (30–38 min / 50–61 min) are derived from historical Windows single-card receipts. The draft properly emphasizes that these are planning anchors rather than qualified benchmarks, requiring an approved preflight before execution.

---

## 4. Coverage Table

| Evaluation Dimension | Mandated Criterion | Status in Revision 2 | Review Assessment & Evidence |
|---|---|---|---|
| **Scientific Validity** | Patch token region assignment | **Sound (Fixed)** | Primary tokens require $P \cap M = \emptyset$; intentional edit pixels cannot contaminate boundary scores (**F-02** fixed). |
| **Scientific Validity** | Protected region structural scoring | **Sound (Fixed)** | MS-SSIM is auxiliary only; missing crops emit `not_applicable` and cannot veto or fail edits closed (**F-03** fixed). |
| **Scientific Validity** | Relight robustness | **Sound (Fixed)** | Replaced canvas maximum with 95th percentile quantile ($Q_{0.95}$); localized highlights cannot veto (**F-05** fixed). |
| **Scientific Validity** | Composite seam verification | **Sound (Fixed)** | Decoupled into a dedicated proposed task; N4 strictly restricted to native whole-frame routes (**F-06** fixed). |
| **Exact Computability** | Missing prerequisite disposition | **Sound (Fixed)** | Authoritative 10-row matrix establishes exact stage precedence, denominator rules, and status codes (**F-07** fixed). |
| **Exact Computability** | Quantile & padding coordinate math | **Sound (Fixed)** | Zero-based rank formula specified; edge extension strictly precedes stride coordinate generation (**F-08, F-09** fixed). |
| **Statistical Validity** | Calibration headroom & generalization | **Sound (Fixed)** | Enforces stated margin $\delta = 0.02$; lower bound $g_j + \delta$; tie-breaker maximizes slack $\rho$ (**F-04** fixed). |
| **Leakage Control** | Split separation & transitive blocking | **Exemplary** | Transitive closure groups sources, requests, derivatives, siblings; exposed rows restricted to calibration. |
| **Leakage Control** | No resubstitution claims | **Complete** | Explicitly prohibits using calibration confusion matrices as performance claims; reports fit diagnostics only. |
| **Feasibility** | Data availability & shortfall reporting | **Sound (Fixed)** | Verifies zero unexposed blocks; provides costed user options (a)/(b)/(c) with 8 GB GPU times and claim bounds (**F-01** fixed). |
| **Feasibility** | 8 GB GPU & CPU resource bounds | **Sound** | On-demand lifecycle; no model co-residency; benchmarks properly marked `not_run`. |
| **Honest Reporting** | True state of historical archives | **Exemplary** | Exhaustive read-only audit reports 45 raw PNGs / 5 exposed source digests / 33 goods / 3 bads / 0 Qwen bads. |
| **Dependencies & Licensing** | Package hygiene & approval gates | **Exemplary** | Pinned Git commits, wheel hashes, license checks (Apache-2.0, MIT), explicit approval gate prior to download. |
| **Configuration Impact** | Prospective audit & classification | **Exemplary** | Complete 33-row prospective audit table; strict classification into `configurable`, `artifact-bound`, `protocol-bound`, `safety-bound`. |
| **User Decisions** | Actionable questions for user review | **Exemplary** | Seven clear, structured questions covering data options, tolerances, margins, auxiliary MS role, seams, dependencies, and budgets. |
| **Consistency** | Alignment with N3 lessons learned | **Exemplary** | Replaces resubstitution with rate targets; enforces margin without over-tight pinning; rejects synthetic test denominators. |

---

## 5. Handoff

### Current status
**RE-REVIEW COMPLETE: VERDICT READY.**  
The R3-P N4 metric pre-registration revision 2 ([`TASK_AND_REPORT.md`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-n4-r2-g/TASK_AND_REPORT.md)), drafted by GPT-6.1 Sol, has been re-evaluated across all modified sections. All prior findings (F-01 P0, F-02 to F-04 P1, F-05 to F-07 P2) are confirmed fixed as classes. The protocol contains no regressions, preserves all safety and evidence invariants, and is fully ready to be presented to the user for formal approval.

### What was already done
1. Conducted an exhaustive delta inspection of [`diff.patch`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-n4-r2-g/diff.patch) and [`TASK_AND_REPORT.md`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-n4-r2-g/TASK_AND_REPORT.md) against the baseline findings in [`files/tasks__R3_N4_PREREG_REVIEW_1_GEMINI.md`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-n4-r2-g/files/tasks__R3_N4_PREREG_REVIEW_1_GEMINI.md).
2. Verified the mathematical and geometric proofs for boundary band mask exclusion ($P \cap M = \emptyset$), conditional auxiliary MS-SSIM applicability, margin-constrained calibration optimization ($\delta = 0.02, \max \rho$), robust 95th percentile relight aggregation, and canvas coordinate generation.
3. Verified the data feasibility contract: confirmed that the physical archive shortfall is accurately documented, and that Options (a), (b), and (c) provide transparent work counts, costs, 8 GB laptop GPU timing estimates, and claim boundaries without presuming user choice.
4. Confirmed that no implementation code, dependencies, weights, or labeling packages were modified or executed.

### What the next agent must do
1. Present [`TASK_AND_REPORT.md`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-n4-r2-g/TASK_AND_REPORT.md) to the user for formal review and decision on the seven open questions (lines 116–122):
   - **Question 2 (Data Mode):** User must choose between Option (a) (fresh generation for both routes), Option (b) (existing archive calibration-only feasibility pilot; recommended first), or Option (c) (fresh FLUX-only generation).
   - **Question 3 (Targets & Margin):** User must approve operating rate targets ($\ge 90\%$ bad detection, $\le 20\%$ good non-clear) and the 0.02 minimum absolute margin.
   - **Question 4 (Dependencies):** User must approve acquisition of `pytorch-msssim==1.0.0` and pinned DINOv2-small safetensors weights.
   - **Question 6 (Decision Rule):** User must approve the two-score primary DINO rule with auxiliary-only MS-SSIM and the authoritative disposition table.
   - **Question 7 (Seam Decoupling):** User must approve decoupling composite seam verification into a dedicated future task.
2. Once the user selects a data option and approves the protocol, the PM must record the decisions, freeze the experiment profile in configuration, and seal the dataset inventory before any code implementation, weight download, or labeling begins.

### What must not be repeated
- Do not download model weights, install packages, generate images, or collect user labels before explicit user approval of the pre-registration questions.
- Do not treat the 36 exposed WP8 rows as an independent held-out evaluation set under any circumstances.
- Do not clip or relax the 0.02 calibration margin to force an artificial fit if bad separation fails during calibration.
- Do not reintroduce MS-SSIM as a veto or fail-closed gate on images lacking $224 \times 224$ protected crops.
- Do not claim automated seam qualification for composite routes based on N4 native evaluation.

---

VERDICT: READY
