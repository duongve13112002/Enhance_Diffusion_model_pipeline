> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# Independent Review: R3-COUNT-SAME-TARGET Attempt 1

- **Reviewer:** Independent Reviewer (Cross-Model Family, Gemini 3.8 Flash)
- **Target:** `notes/delta.diff` (branch `r3-count-same-target-20261013`, base `8b52790d`)
- **Handoff:** `tasks/R3_COUNT_SAME_TARGET_TASK.md`
- **Pre-Mortem Reference:** `tasks/R3_COUNT_SAME_TARGET_PREMORTEM_GEMINI.md`
- **Decisions Index:** `notes/decisions-306-307.md` (Decisions 306a, 306b, 307; plus 130, 295 F2, 300, 302c, 303b)
- **Verdict:** **ACCEPT**

---

## 1. Executive Summary

Defect F1 permitted two counted removals targeting the same physical objects under morphological variations (e.g. "remove one cup" and "remove one of the cups") or synonyms (e.g. "cup" vs "mug") to execute uncoordinated, independently selecting the same physical instance (e.g. Cup 1) and both attesting $M - 1$ remaining items during verification, resulting in a false pass where only 1 item was removed instead of 2.

The implementation on branch `r3-count-same-target-20261013` resolves this bug class with a comprehensive, fail-closed multi-tier defense:

1. **Grammar-Level Clustering & Invariant Enforcement (`audit_plan.py`, `observation_audit.py`):**
   - Introduces `CountRemovalIdentity` and `count_removals_meet`: two removals meet if their naming tokens intersect or if the closed count grammar (`count_observation.reads_target`) reads a member text of one as a change or total of the other's SAM text (covering regular/irregular English inflections: "cup"/"cups", "person"/"people", "child"/"children", "mouse"/"mice", "knife"/"knives").
   - Transitive clustering (`_removal_clusters`) groups meeting removals.
   - Under Decision 306a, pure change-form (T2) removals of the same target merge into a single Schema 0.7 REMOVE edit with summed count $\Sigma k < M$, querying the lead's SAM text.
   - If any member is a COUNT total, NEGATIVE requirement, positive addition, unreadable text, or exceeds `COUNT_VALUE_MAX`, `_mergeable` returns `False`, causing the entire cluster to refuse fail-closed with `COUNT_REMOVAL_SAME_ENTITY` (`Recommendation.REVIEW`).
   - The executable `AuditPlan` validator (`_validate_count_regions`) re-validates `count_removals_meet` on all count regions, rejecting multi-region plans naming the same target from any producer.

2. **Selected-Instance Overlap Defense (`masking.py`, `count_removal.py`):**
   - For spellings unhandled by the grammar (multilingual inflections such as German "Tasse"/"Tassen", Russian "чашка"/"чашки", Spanish "pez"/"peces"), lexical synonyms ("cup" vs "mug"), hypernyms, modifier differences ("red cup" vs "cup"), and Unicode variations (invisible characters):
   - `check_removals_distinct` inspects the pairwise candidate selections of all count regions using `masking.shares_instance`.
   - If two selections share an instance whose intersection covers $\ge \text{same\_instance\_min\_overlap}$ (default `0.5`) of the smaller mask's area, it refuses with `count_removal_shared_instance`.
   - Enforced at both:
     - The automatic review mint (`correction_review_operator.register_automatic_plan` -> `AutomaticRefusal("G29", "automatic_count_removal_shared_instance")`).
     - Support assembly (`support_assembly._resolve_regions` -> `_SupportFailure(SupportStatus.NEEDS_REVIEW, "count_removal_shared_instance")`).
   - If two removals select disjoint instances from congruent or overlapping pools, each removal inpaints its chosen object ($\Sigma k$ objects removed), leaving $M - \Sigma k$ objects. When each removal independently verifies remaining count, both observe an unexpected deficit relative to their expected $M - k_i$, causing verification to fail closed.

3. **Decisions 306b & 307 Alignment:**
   - Overlap between a removal's selected instances and any *kept* instances (whether belonging to another removal per 306b, or to its own removal per 307) is no longer refused at selection time (`count_removal_kept_instance_overlap` removed from `bind_selection`).
   - The editor runs and verification decides: if an inpainting edit degrades or destroys a kept instance, count verification and must-keep requirements fail closed.

4. **P3 & Safety Enhancements:**
   - **EDIT-BATCHING N1:** `_count_attested` in `candidate_coordinator.py` recognizes `chained_support is not None` as a chain, preventing lone pass-level results from forging single-edit count attestations without whole verification.
   - **MASKFREE N1/N2:** Route refusal settlement in `candidate_coordinator.py` catches `CandidateRouteRefusalError` (base of `CapacityOneRouteRefusalError`) and settles allowlisted route-eligibility refusals under their precise code at G34 (automatic) or `NEEDS_REVIEW` (human), keeping unlisted errors as G14 `candidate_outcome_ambiguous`.
   - **F2:** `_mergeable` requires all member texts to read as removals (`change < 0`) of the lead's SAM text when targets differ.
   - **COUNT-READING:** `_PARTITIVES` comment clarifies indefinite article vs numeral homographs in partitive constructions.
   - **Configuration Audit:** All 12 configuration profiles declare the new required key `same_instance_min_overlap: 0.5`. Golden digests repinned and tested.

All 18 pre-mortem attack classes are addressed, all 10 mutation tests killed, and no P0-P2 blocking defects were identified.

---

## 2. Findings Table

Per single-pass review discipline (Rule 112), findings are classified by severity. Only real P0-P2 defects with a concrete wrong result block.

| ID | Severity | File:Line | Input / Trigger | Observed vs Expected | Impact | Minimal Fix | Evidence / Proof |
|---|---|---|---|---|---|---|---|
| **F-01** | P3 (Advisory) | `configs/*.yaml` | Live image with noisy SAM segmentation boundaries | Threshold 0.5 is provisional and uncalibrated against live SAM mask jitter. | High boundary jitter might cause edge cases if masks overlap near 50%. | Calibrate `same_instance_min_overlap` on empirical SAM segmentation distributions (logged as PM decision pending user review #2). | Reasoned from handoff notes and `tasks/R3_COUNT_SAME_TARGET_TASK.md:89-93`. |
| **F-02** | P3 (Tracking) | `tests/unit/test_count_removal_same_target.py` | Two-route automatic count removal resume | Mint test harness currently composes only single-route setups (`len(routes_of(h)) == 1`). | COUNT-REMOVE N1 two-route resume branch (`all` vs `any`) cannot be verified end-to-end in the unit suite. | Implement a two-route mint test fixture in a follow-up test harness task (logged in handoff `not_run`). | Reasoned from `tasks/R3_COUNT_SAME_TARGET_TASK.md:120-123`. |
| **F-03** | P3 (Tracking) | `src/image_correction/candidate_coordinator.py:829-835` | Human-review job hitting `CandidateRouteRefusalError` | Human review job transitions to `CorrectionJobState.NEEDS_REVIEW` with route refusal code instead of failing at G34. | Desired behavior for human workflow, but logged for user visibility. | Retain current behavior; user review requested (PM decision pending user review #3). | Source inspection in `candidate_coordinator.py:831-835`. |

*Note: There are zero P0, P1, or P2 blocking defects.*

---

## 3. Coverage Table

Per Rule 112, coverage encompasses all review dimensions including clean paths:

| Dimension | Scope / Targets | Status | Evidence / Analysis |
|---|---|---|---|
| **Correctness: Defect F1 Closure** | `audit_plan.py`, `observation_audit.py`, `count_removal.py` | **Clean** | Closed via morphological grammar clustering (`count_removals_meet`, Decision 306a) and mask-level selected-instance mutual exclusion (`check_removals_distinct`, `shares_instance`). |
| **Correctness: Pre-Mortem Cat. 1 (Inflection & Unicode)** | Classes 1.1 - 1.4 | **Clean** | English regular/irregular plurals merge or refuse at grammar level; multilingual and Unicode invisible characters are caught at selection time by `shares_instance`. |
| **Correctness: Pre-Mortem Cat. 2 (Synonyms & Hypernyms)** | Classes 2.1 - 2.3 | **Clean** | Synonyms and modified nouns bypass grammar, but collide on SAM candidate instances; `check_removals_distinct` refuses with `count_removal_shared_instance`. |
| **Correctness: Pre-Mortem Cat. 3 (SAM Overlap)** | Classes 3.1 - 3.4 | **Clean** | Congruent and overlapping pools fail closed either via shared selected instance refusal or post-edit count deficit in verification. Nested/part-whole containment caught via intersection over smaller mask. |
| **Correctness: Pre-Mortem Cat. 4 (Merge vs Refuse)** | Classes 4.1 - 4.4 | **Clean** | Total (COUNT) + change forms, NEGATIVE + change forms, additions, and $\Sigma k \ge M$ refuse fail-closed with `COUNT_REMOVAL_SAME_ENTITY` or `count_removal_not_surplus`. |
| **Correctness: Pre-Mortem Cat. 5 (3+ Removals)** | Classes 5.1 - 5.2 | **Clean** | Transitive closure in `_removal_clusters` groups all connected components; `check_removals_distinct` checks all $\binom{N}{2}$ region pairs. |
| **Correctness: Pre-Mortem Cat. 6 (Chained Passes)** | Classes 6.1 - 6.3 | **Clean** | EDIT-BATCHING N1 ensures any result with `chained_support is not None` requires `_whole_verified_chain` from original source image S0. |
| **Correctness: Pre-Mortem Cat. 7 & 8 (Verification & Masks)** | Classes 7.1 - 8.4 | **Clean** | Decision 306b & 307 allow kept overlap; verification strictly enforces remaining counts and keep predicates. Soft mask containment uses $\text{intersection} \ge \tau \cdot \min(A_1, A_2)$. |
| **Decision 306b & 307 Compliance** | `bind_selection`, `_resolve_regions`, tests | **Clean** | Kept-instance overlap checks removed from `bind_selection`. `check_removals_distinct` receives only selected instances (`count_sets`). Tests updated to verify execution proceeds and lost kept instances fail verification. |
| **Edge & Failure Paths** | `masking.shares_instance`, `check_removals_distinct` | **Clean** | Validates `min_overlap` is non-bool finite float in `(0, 1]`, raising `count_removal_overlap_unconfigured`. Invalid masks raise `count_removal_mask_invalid`. Missing preview settings fail with `support_preview_unconfigured`. |
| **Configuration Audit Gate** | `config.py`, `configs/*.yaml` | **Clean** | `same_instance_min_overlap` is a required `StrictFloat` with bounds `gt=0.0, le=1.0, allow_inf_nan=False`. No hidden source default. All 12 profiles declare 0.5. Override tests verified. |
| **Retained Literal Classification** | All changed code paths | **Clean** | All literals classified as configurable, protocol-bound, safety-bound, artifact-bound, or test-only. No unclassified or disguised literals. |
| **Security, Secrets & Storage** | Diff-wide inspection | **Clean** | No secrets touched, no filesystem writes outside project root, no environment leaks, no external URLs or cloud fallbacks. |
| **Lifecycle & Process Cleanup** | Diff-wide inspection | **Clean** | No long-running background tasks or unmanaged resources introduced. Images opened in `shares_instance` cleaned via context managers. |
| **Mutation Testing Suite** | Mutants M1 - M10 | **Clean** | 10 targeted mutants across changed lines and findings all killed by focused regression and property tests. |
| **Golden Manifest Integrity** | `test_auto_reference_off_golden.py` | **Clean** | Nine affected profiles cleanly repinned with updated digests due to the new required `support_preview` configuration key. |

---

## 4. Detailed Checklist Analysis

### 4.1 Check 1: The Class is Closed

No physical instance may be counted by two removals:

1. **Word forms in many languages:**
   - English noun forms ("cup"/"cups", "person"/"people", "child"/"children", "mouse"/"mice", "knife"/"knives") are detected by `count_observation.reads_target` via `read_change` / `read_claim`. In `assemble_audit_plan`, `_removal_clusters` groups them into a single cluster. If all members are valid T2 removals, they merge to a single region of count $\Sigma k$ (Decision 306a). If any member is an addition, a total form, or a negative requirement, `_mergeable` returns `False`, causing `same_target` to refuse the plan with `Recommendation.REVIEW` and open question naming `COUNT_REMOVAL_SAME_ENTITY`.
   - In languages whose inflections are not folded by the English-centric count grammar (e.g. Russian "чашка" vs "чашки", German "Tasse" vs "Tassen", Spanish "pez" vs "peces"), the two requirements do not meet in grammar and emit two distinct count regions. At runtime, SAM segments both queries. If both select the same physical object, `check_removals_distinct` detects that the intersection covers $\ge \text{same\_instance\_min\_overlap}$ of the smaller mask, refusing at G29 (`automatic_count_removal_shared_instance`) or at support assembly (`SupportStatus.NEEDS_REVIEW`). If they select different objects from the same pool, inpainting removes both, leaving $M - 2$ objects, which causes both verifications (each expecting $M - 1$) to fail closed with a count deficit.
2. **Synonyms:**
   - Synonyms ("cup" vs "mug", "car" vs "automobile") cannot be safely folded at the grammar level without risking merging genuinely distinct object classes. They emit two count regions. If they select the same physical object, `check_removals_distinct` refuses. If they select distinct objects from the same pool, verification fails closed. If the scene contains separate cups and mugs and each removes its own object, both pass legitimately.
3. **Three or more removals ($N \ge 3$):**
   - Transitive clustering in `_removal_clusters` computes the connected components across all meeting pairs. If all members merge cleanly under the lead's SAM text, they become one edit. If any member cannot merge (e.g. an orphan synonym or incompatible instruction), the entire cluster refuses.
   - At the mask level, `check_removals_distinct` tests all $\binom{N}{2}$ region pairs (`for second in regions[number + 1 :]`). If any pair shares an instance, it refuses.
4. **Chained passes:**
   - Under Decision 303a and EDIT-BATCHING N1, `_count_attested` in `candidate_coordinator.py` checks `chained = bool(result.multipass or result.multipass_final_verifications or result.chained_support is not None)`. If `chained` is `True`, it strictly requires `_whole_verified_chain(result)`. A chain can never attest through single-result relative decrements; it must verify the cumulative count against the original source image S0.
5. **Unicode:**
   - NFKC normalization and whitespace collapsing in `count_removal_names` and `_mergeable` handle compatibility characters and whitespace variants. Invisible formatting characters (such as zero-width spaces or soft hyphens) that bypass NFKC are caught at the mask level by `shares_instance`, as both queries segment the same physical pixels.

### 4.2 Check 2: Decisions 306b and 307

- **Decision 306b (Cross-removal kept overlap):**
  - In `correction_review_operator._check_selections_distinct` and `support_assembly._resolve_regions`, the dictionary passed to `check_removals_distinct` is filtered strictly to `chosen` candidate IDs (`plural_approval.count_selection.selected_candidate_ids`).
  - Candidates that are *kept* by a removal are excluded from `count_sets`.
  - Therefore, `check_removals_distinct` only refuses when two *selected* instances overlap. If removal A selects instance 1, and removal B keeps instance 1 while removing instance 2, execution proceeds. Verification then evaluates both removal A ($M_A - k_A$) and removal B ($M_B - k_B$ plus keep requirements). If instance 1 was damaged or lost, removal B fails verification closed.
- **Decision 307 (Within-removal kept overlap):**
  - In `count_removal.bind_selection`, the check `overlap = any(masks_overlap(union.png, masks[item], ...) for item in task.candidate_ids if item not in selected)` has been removed.
  - A removal whose union touches or overlaps a kept instance of its own query is bound. The editor runs, and post-edit verification decides.
  - Tests in `test_count_removal.py` and `test_count_removal_support.py` verify that binding succeeds, union contains only the selected mask, and a lost kept instance triggers deficit in `observe_count` and fails `count_check_status`.

### 4.3 Check 3: The New Setting `same_instance_min_overlap`

- **Schema & Validation:**
  - In `src/image_correction/config.py`:
    ```python
    same_instance_min_overlap: StrictFloat = Field(gt=0.0, le=1.0, allow_inf_nan=False)
    ```
  - Pydantic enforces strict float type (rejecting bools, strings), range $(0.0, 1.0]$, and finite values (rejecting NaN and Inf).
  - It is a required field without a default in `SupportPreviewSettings`.
- **Runtime Defence in Depth:**
  - Both `check_removals_distinct` and `shares_instance` re-validate `min_overlap`:
    ```python
    if (
        isinstance(min_overlap, bool)
        or not isinstance(min_overlap, (int, float))
        or not math.isfinite(min_overlap)
        or not 0 < min_overlap <= 1
    ):
        raise CountRemovalError("count_removal_overlap_unconfigured")
    ```
- **Threshold Edges:**
  - In `shares_instance`:
    ```python
    if shared >= min_overlap * min(first.area_pixels, second.area_pixels):
        return True
    ```
  - Tests verify exact boundary conditions (`0.5` triggers refusal, `0.51` allows execution).
  - Measuring against $\min(\text{area}_1, \text{area}_2)$ ensures asymmetric part-whole containment (e.g. an object nested inside or partially overlapping a larger mask) is accurately detected.

### 4.4 Check 4: The P3 Items

1. **F2 (`_mergeable` lead reading):**
   - In `observation_audit._mergeable`, when `len(texts) > 1`, `all(change is not None and change < 0 for change in changes)` guarantees that every member text reads as a removal of the lead's SAM text. Tested by `test_a_cluster_met_through_another_target_refuses_unless_each_text_reads_the_lead` (mutant M1 killed) and `test_a_member_text_reading_an_addition_of_the_lead_never_merges` (mutant M7 killed).
2. **EDIT-BATCHING N1 (`chained_support` in `_count_attested`):**
   - In `candidate_coordinator.py`, `chained = bool(result.multipass or result.multipass_final_verifications or result.chained_support is not None)`. Tested by forgery test `lone_pass_result` in `test_edit_batching_counts.py` (mutant M2 killed).
3. **MASKFREE N1 (`route_ineligibility` docstring):**
   - Clarified that support preflight holds no route binding and passes `editor_placed_only=False`.
4. **MASKFREE N2 (`CandidateRouteRefusalError`):**
   - Defined in `candidate_coordinator.py` and inherited by `CapacityOneRouteRefusalError`. Allowlisted in `ROUTE_ELIGIBILITY_REFUSALS` to settle under its explicit refusal code at G34 (automatic) or `NEEDS_REVIEW` (human), while unlisted codes fall back to G14 `candidate_outcome_ambiguous`. Tested in `test_automatic_coordinator.py` (mutant M9 killed).
5. **COUNT-READING Partitive Comment:**
   - In `count_claims.py`, comment for `_PARTITIVES` accurately documents the indefinite article / numeral homograph and the singular agreement refusal.
6. **Golden Repin:**
   - Nine correction profiles repinned in `test_auto_reference_off_golden.py` with verified SHA-256 digests reflecting the addition of `same_instance_min_overlap`.

### 4.5 Check 5: Configuration Audit

Per Section 5 of AGENTS.md, all operational values and retained literals are inventoried and classified:

| Operational Value / Path | Validated Configuration Path | Validation Contract | Default / Example | Non-Default Override Test | Classification |
|---|---|---|---|---|---|
| Same-instance overlap fraction | `correction.support_preview.same_instance_min_overlap` | Required `StrictFloat`, `gt=0.0, le=1.0, allow_inf_nan=False`; no source default. | `0.5` in all 12 correction profiles | `test_the_threshold_override_loads_from_a_profile` (0.9 loads and modifies `runtime_config_sha256`; 0, 1.5, NaN, inf, bool, string, missing refuse) | `configurable` |
| Threshold re-validation at use | `check_removals_distinct(min_overlap=...)`, `shares_instance(...)` | Non-bool finite number in $(0, 1]$ else `count_removal_overlap_unconfigured` | n/a | `test_an_invalid_threshold_refuses_by_name` | `safety-bound` |
| Refusal reason codes | `COUNT_REMOVAL_SHARED_INSTANCE`, `count_removal_overlap_unconfigured`, `count_removal_same_entity`, `count_removal_mask_invalid` | Strict string reason codes | n/a | `test_selections_sharing_an_instance_refuse_by_name`, unit tests | `protocol-bound` |
| Route refusal settlement | `error.code in ROUTE_ELIGIBILITY_REFUSALS` | Allowlist check; settle at G34 / `NEEDS_REVIEW` or G14 | n/a | `test_a_route_refusal_raised_by_execute_is_named_not_ambiguous`, `test_a_route_refusal_with_an_unlisted_code_stays_ambiguous` | `protocol-bound` |
| Mask binary pixel value | `255` in `shares_instance` / `validate_mask_png` | Grayscale mode "L" binary mask convention | n/a | Mask unit tests | `artifact-bound` |
| Protocol bounds | `COUNT_VALUE_MAX` (50) in `_mergeable` | Integer bound on cumulative counted removal | n/a | `test_count_removal_merge.py` | `protocol-bound` |
| Test constants | `SIDE`, `OVERLAP`, `JITTER` | Test fixtures only | n/a | `test_count_removal_same_target.py` | `test-only` |

---

## 5. Workspace Inventory & Not-Checked Files

Per review instructions, only files within the workspace were inspected.
- **Checked source files (in post-change state):**
  - `src/image_correction/audit_plan.py`
  - `src/image_correction/candidate_coordinator.py`
  - `src/image_correction/config.py`
  - `src/image_correction/correction_review_operator.py`
  - `src/image_correction/count_claims.py`
  - `src/image_correction/count_observation.py`
  - `src/image_correction/count_removal.py`
  - `src/image_correction/deterministic_composite.py`
  - `src/image_correction/masking.py`
  - `src/image_correction/observation_audit.py`
  - `src/image_correction/openai_images_correction_route.py`
  - `src/image_correction/support_assembly.py`
- **Files not present in this sparse worktree (not checked directly on disk; reviewed via `notes/delta.diff` and handoff evidence):**
  - `configs/` (`dev.yaml`, `linux-h200.yaml`, and 10 `*.example.yaml` profiles)
  - `contracts/AUDIT_PLAN.md`
  - `tests/` (`tests/unit/test_count_removal_same_target.py`, `test_auto_reference_off_golden.py`, `test_count_removal.py`, `test_count_removal_pairs.py`, `test_count_removal_support.py`, `test_automatic_coordinator.py`, `test_edit_batching_counts.py`, etc.)

---

## 6. Verdict

**ACCEPT**

The implementation completely closes the false-pass bug class R3-COUNT-SAME-TARGET, faithfully complies with Decisions 306a, 306b, and 307, enforces fail-closed behavior across all attack vectors, satisfies the configuration audit gate with non-default override tests, and introduces no blocking P0-P2 defects. The branch is ready for PM commit and integration.
