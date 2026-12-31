> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# Pre-Mortem Analysis: R3-EDIT-BATCHING (Decision 301d, R-252)

**Status:** Completed  
**Role:** Pre-Mortem Analyst (Independent Model Family)  
**Target Feature:** Multi-pass balanced edit batching with per-editor capacity, dependency coupling, and verification chaining.  
**Provenance & Authority:** Decision 301d, R-252, Decision 130 (Bug-class pre-mortem discipline).

---

## 1. Executive Summary & Context

Under decision 301d (R-252), the user established:
- Edit requests are batched up to a configurable maximum per editor request (default 5).
- If a plan exceeds this maximum, it runs as chained passes: the output candidate of pass 1 becomes the input source of pass 2 ($C_0 = S_0, C_1 = \text{edit}(S_0), C_2 = \text{edit}(C_1), \dots$).
- The partition must produce the **fewest passes with balanced sizes** (e.g. 6 edits with maximum 5 split as $3+3$, not $5+1$; 11 edits split as $4+4+3$).
- This applies universally to **every kind of edit** (add, remove, change, replace, attribute, style), not only ADD or REMOVE.
- **Coupled edits** (targeting the same object, or linked by dependency such as "cup on added table") must stay in the same pass; any coupled group exceeding the maximum is refused by name.
- Each pass verifies its own edits incrementally, and a **whole verification against the original source** ends the job.
- Edit rounds (`max_edit_rounds = 2`) re-edit only failed edits **within their pass**.
- This batching mechanism becomes the **default** over `one_pass`; `sequential` remains selectable.

Nothing is implemented yet. This pre-mortem catalogues how the planned feature could fail across seven attack classes, citing exact `file:line` locations in the existing codebase (`src/image_correction/`), so the implementer can establish fail-closed allowlist invariants and turn this catalogue into attempt-1 tracked tests (decision 130).

---

## 2. Workspace File Inventory & Traceability

Per brief instructions ("using only files inside this workspace; if a file is missing, note it and continue"):
- **Inspected Workspace Files:**
  - `notes/brief.md`: Feature specification and requirements.
  - `contracts/AUDIT_PLAN.md`: AuditPlan wire contract (schema 0.5/0.6).
  - `tasks/DECISIONS_INDEX.md`: User decisions (specifically 282, 287-291, 295, 299c, 300, 301d).
  - `tasks/REQUIREMENTS.md`: Active requirements register (specifically R-024, R-031-R-035, R-054, R-189, R-241, R-252).
  - `tasks/EDITOR_VLM_RULES.md`: Editor loading, VLM protocols, and simulation rules.
  - `src/image_correction/reference_multipass.py`: Existing multi-pass reference planning and pass derivation.
  - `src/image_correction/reference_pass_execution.py`: Multi-pass execution loop, VLM budgeting, chaining, and whole verification.
  - `src/image_correction/edit_rounds.py`: Same-editor edit rounds, retryable criteria, and round scoping.
  - `src/image_correction/audit_plan.py`: Domain validation, `RegionKind.EDITOR_PLACED`, and acyclic dependency graphs.
  - `src/image_correction/support_assembly.py`: Support assembly, candidate approvals, relation envelopes, and diagnostic masks.
  - `src/image_correction/edit_compiler.py`: Deterministic prompt compilation and image manifests.
  - `src/image_correction/automatic_placement.py`: Bounded automatic placement selection and validation.
- **Missing Files Noted (Sparse Worktree):**
  - `docs/note/README.md`, `tasks/STATUS.md`, `docs/note/N084`, `tasks/archive/R3-auto-add.md`, `src/image_correction/config.py`, `contracts/README.md`.

---

## 3. Attack Classes & Failure Scenarios

### Class 1: Authorization and Permission Widening

#### 1.1 Later pass edits outside its own edits' support
- **Code Locations:**
  - `src/image_correction/reference_multipass.py:75-82` (`retarget_pass_source` re-targets all `request.regions` without filtering to the active pass).
  - `src/image_correction/support_assembly.py:570-587` (`combine_masks` computes support across effective regions).
  - `src/image_correction/reference_pass_execution.py:279-290` (dispatch of scoped support and pass execution).
- **Concrete Failing Scenario:**
  A 6-edit request is split into Pass 1 ($e_1, e_2, e_3$ on regions $r_1, r_2, r_3$) and Pass 2 ($e_4, e_5, e_6$ on regions $r_4, r_5, r_6$). In Pass 2, `retarget_pass_source` or `support_assembly` fails to strip $r_1, r_2, r_3$ from `EditRequest.regions`. The editor receives either a mask covering $r_1 \dots r_6$ or instructions referencing $r_1 \dots r_3$. In Pass 2, the diffusion backend repaints or modifies $r_1, r_2, r_3$ without authorization, corrupting Pass 1's approved modifications.
- **Invariant:**
  Pass $k$ must be strictly scoped to $\text{regions}(k) = \bigcup_{e \in \text{edits}(k)} e.\text{region\_ids}$. `EditRequest.regions`, `EditRequest.edits`, and any generated native mask or region guide for Pass $k$ must contain ONLY regions in $\text{regions}(k)$. All other regions must be omitted.
- **Tracked Tests to Write:**
  - `test_pass_regions_isolated_to_active_edits`: Assert that Pass 2 `EditRequest.regions` contains strictly $r_4, r_5, r_6$ and zero entries from Pass 1.
  - `test_pass_mask_zero_overlap_with_other_pass_regions`: Assert that the rasterized native mask for Pass 2 has zero non-zero pixels inside $r_1, r_2, r_3$.

#### 1.2 Cumulative masks grow across passes
- **Code Locations:**
  - `src/image_correction/reference_pass_execution.py:165,339-344` (`masks.append(mask)` accumulates prior masks).
  - `src/image_correction/edit_rounds.py:165,205,213` (`masks` tuple passed to `ReferencePassExecution.prior_support_masks`).
- **Concrete Failing Scenario:**
  In Pass 2, code constructs the editor's native mask by taking $\text{mask}_1 \cup \text{mask}_2$ (confusing prior support tracking with editor input). The inpainting backend in Pass 2 in-paints both Pass 1 and Pass 2 areas simultaneously over $C_1$, regenerating Pass 1's region and obliterating the edit made in Pass 1.
- **Invariant:**
  Prior support masks $\bigcup_{i=1}^{k-1} \text{mask}_i$ are strictly read-only audit evidence for composite tracking and protected regions. The active mask sent to the editor in Pass $k$ must equal $\text{mask}_k$ and NEVER the cumulative union.
- **Tracked Tests to Write:**
  - `test_active_editor_mask_is_not_cumulative_union`: In a 2-pass run, assert `EditRequest.native_mask.sha256 == mask_2.sha256` and `!= combine_masks([mask_1, mask_2]).sha256`.

#### 1.3 A pass reuses another pass's approval
- **Code Locations:**
  - `src/image_correction/support_assembly.py:181-207` (`SupportAssemblyEvidence.accepted_candidates`, `plural_candidates`, `relation_envelopes`).
  - `src/image_correction/support_assembly.py:740-788` (`placement_authorizes_plan` and `RegistryResolvedPlacement`).
  - `src/image_correction/reference_pass_execution.py:170-172` (`registry.resolve_placement`).
- **Concrete Failing Scenario:**
  Region $r_1$ in Pass 1 has an approved `PluralCandidateApproval` for 3 added apples. Region $r_4$ in Pass 2 is an unapproved plural edit for 3 oranges. If `support_assembly` validates approvals at the job level rather than matching each approval to its respective pass's edit and region IDs, Pass 2 executes using Pass 1's plural approval token, bypassing plural review.
- **Invariant:**
  Every approval token (candidate selection, placement, plural envelope, relation envelope) must be bound to its specific `(edit_id, region_id)`. Pass $k$ must validate that its support evidence contains valid approvals for all and only the regions in $\text{regions}(k)$. An approval for $r \notin \text{regions}(k)$ cannot authorize Pass $k$.
- **Tracked Tests to Write:**
  - `test_cross_pass_approval_reuse_refused`: Inject Pass 1 approval into Pass 2 with mismatched region ID; assert `support_evidence_missing` / `needs_review`.

#### 1.4 Masks of count removal or editor-placed ADD mixed with other edits
- **Code Locations:**
  - `src/image_correction/audit_plan.py:95-98,771-811` (`_validate_editor_placed` enforces that schema 0.6 carries ONLY `editor_placed` regions on ADD edits).
  - `src/image_correction/reference_pass_execution.py:121-124` (`if any(region.kind is RegionKind.EDITOR_PLACED ...): return refusal("editor_placed_multipass_unsupported")`).
  - `src/image_correction/support_assembly.py:593-599` (`diagnostic_support_mask_png = None` for `editor_placed`).
  - `tasks/DECISIONS_INDEX.md:67` (Decision 300: dev FLUX.2 mask-free route has capacity 1, editor-placed ADD only).
- **Concrete Failing Scenario:**
  A 6-edit request contains 1 editor-placed ADD (mask-free global route) and 5 attribute edits (requiring SAM bounding masks). If partitioned as $3+3$, Pass 1 combines the editor-placed ADD with 2 attribute edits. On a mask-free route, the attribute edits become unconstrained full-image edits. On a masked route, the editor-placed ADD is constrained to an arbitrary mask or refused with `editor_placed_route_mask_bound`.
- **Invariant:**
  Transport affinity separation invariant:
  1. `editor_placed` ADD edits require an isolated pass on a mask-free global route with capacity 1 (Decision 300).
  2. Mask-free edits and masked edits must NEVER share a pass.
  3. Automatic REMOVE-k (SAM instance deletion) and editor-placed ADD must be partitioned into separate passes.
- **Tracked Tests to Write:**
  - `test_editor_placed_add_isolated_from_masked_edits`: Plan with 1 editor-placed ADD and 5 attribute edits must partition the editor-placed ADD into its own pass of size 1, while partitioning the remaining 5 edits into $3+2$ or $2+3$.
  - `test_mixed_transport_in_single_pass_refused`: Attempting to assemble a pass with both `editor_placed` and `existing` regions fails closed with `transport_affinity_mismatch`.

#### 1.5 Reference images leak across passes
- **Code Locations:**
  - `src/image_correction/reference_multipass.py:142-168` (`plan_reference_passes` reference filtering).
  - `src/image_correction/support_assembly.py:516-526` (`_reference_bindings`).
  - `src/image_correction/edit_compiler.py:211-232,273-305` (`_render_references`, `_ordered_images`).
- **Concrete Failing Scenario:**
  Pass 1 edits a car using reference `ref_car`. Pass 2 edits a jacket using reference `ref_jacket`. Pass 2's compiled `EditRequest` includes both references. The editor in Pass 2 transfers car paint textures onto the jacket, and the request exceeds the dev FLUX route limit of 2 references if Pass 2 also had a second jacket reference.
- **Invariant:**
  $\text{references}(k) = \bigcup_{e \in \text{edits}(k)} e.\text{reference\_ids}$. Pass $k$'s compiled prompt, image manifest, and `EditRequest.references` must contain strictly $\text{references}(k)$. All other reference images must be excluded.
- **Tracked Tests to Write:**
  - `test_pass_references_strictly_filtered`: Assert Pass 2 manifest and prompt omit `ref_car` entirely.

---

### Class 2: Pixel Integrity

#### 2.1 Drift of earlier-pass pixels in later passes
- **Code Locations:**
  - `src/image_correction/reference_pass_execution.py:220,389,424` (`select_transport_source(previous.data)`).
  - `src/image_correction/reference_multipass.py:96-118` (`retarget_pass_source` preserves non-pending texts).
  - `src/image_correction/support_assembly.py:386-389` (`preservation_strategy`).
- **Concrete Failing Scenario:**
  Pass 1 successfully changes a car's color in $r_1$. In Pass 2 (changing a sign in $r_2$ using `native_only`), unmasked diffusion noise or VAE encoding drift alters the pixels inside $r_1$ or background pixels outside $r_2$. Pass 2 succeeds its own checks on $r_2$, but Pass 1's edits are degraded or corrupted.
- **Invariant:**
  Pass $k$ must preserve the candidate image $C_{k-1}$ outside $\text{mask}_k$. Under `deterministic_composite`, pixels outside $\text{mask}_k$ are taken directly from $C_{k-1}$ with 0 bitwise difference. Under `native_only`, drift outside $\text{mask}_k$ relative to $C_{k-1}$ must be verified against perception/edge thresholds, and prior edits in $r_{<k}$ must be explicitly verified as intact.
- **Tracked Tests to Write:**
  - `test_deterministic_composite_preserves_prior_pass_pixels`: Verify that in Pass 2 composite, pixels in $r_1$ are byte-identical to $C_1$.
  - `test_native_drift_on_prior_edit_fails_intermediate_verification`: Inject simulated drift into $r_1$ during Pass 2; assert Pass 2 intermediate verifier fails with `preservation_failure_prior_pass`.

#### 2.2 Source-pixel reinsertion
- **Code Locations:**
  - `src/image_correction/reference_pass_execution.py:312-316,510-524` (composite candidate generation).
  - `CLAUDE.md / AGENTS.md:Section 10` (Pixel integrity: "never paste reference assets, hide generated-region reinsertion or copy source pixels onto a candidate to conceal preservation failure").
- **Concrete Failing Scenario:**
  `deterministic_composite` in Pass 2 composites Pass 2's raw candidate with the **original root image $S_0$** instead of the previous pass output $C_1$. The composite replaces everything outside $r_2$ with $S_0$, wiping out Pass 1's edit in $r_1$ and restoring the unedited source pixels.
- **Invariant:**
  Chained base invariant:
  $$C_k = \text{composite}(\text{raw}=C_k^{\text{raw}}, \text{mask}=\text{mask}_k, \text{base}=C_{k-1})$$
  where $C_0 = S_0$. No intermediate pass composite may use $S_0$ as its base image for $k > 1$.
- **Tracked Tests to Write:**
  - `test_intermediate_composite_uses_previous_candidate_not_root_source`: Verify Pass 2 composite contains Pass 1's edited pixels, not $S_0$ pixels.

#### 2.3 Whole verification against original instead of previous pass
- **Code Locations:**
  - `src/image_correction/reference_pass_execution.py:405-414` (`whole = terminal_binding.whole_verifier(whole_work, final, whole_references)`).
  - `src/image_correction/edit_rounds.py:231-264` (`_verify_whole`).
- **Concrete Failing Scenario:**
  Case A: Intermediate Pass 1 verifier is evaluated against $S_0$, but mistakenly checks preservation of regions $r_4 \dots r_6$ (which belong to Pass 2), failing because Pass 2 edits are not yet present.
  Case B: Whole verification at the end of Pass 2 is evaluated against $C_1$ instead of $S_0$. Unchecked drift occurred in Pass 1 relative to $S_0$, but because Pass 2 did not drift further relative to $C_1$, the entire job falsely passes.
- **Invariant:**
  Dual verification baseline invariant:
  1. Intermediate Pass $k$ Verifier: Compares $C_k$ against $C_{k-1}$ for satisfaction of $\text{edits}(k)$ and preservation of $\text{non\_mask}(k)$.
  2. Final Whole Verifier: Compares $C_K$ against original root source $S_0$ for satisfaction of ALL plan requirements and preservation outside $\bigcup_{i=1}^K \text{mask}_i$.
- **Tracked Tests to Write:**
  - `test_intermediate_pass_ignores_pending_pass_requirements`: Assert Pass 1 passes automated checks without checking Pass 2 requirements.
  - `test_final_whole_verifier_compares_against_root_source`: Assert final verifier catches drift between $C_K$ and $S_0$ even if $C_K$ is identical to $C_{K-1}$ outside $r_K$.

#### 2.4 Deterministic composite across passes
- **Code Locations:**
  - `src/image_correction/support_assembly.py:715-724` (`route_ineligibility`).
  - `tasks/REQUIREMENTS.md:54` (R-034: composite rule outside mask union).
- **Concrete Failing Scenario:**
  Pass 1 edits $r_1$ with mask $M_1$. Pass 2 edits $r_2$ with mask $M_2$. Masks $M_1$ and $M_2$ partially overlap due to dilation. Pass 2's raw candidate (which has unconditioned pixels in $M_1 \cap M_2$) overwrites the edge of $M_1$, causing seam artifacts and corrupted pixels in Pass 1's edit.
- **Invariant:**
  If two edits have overlapping masks $M_A \cap M_B \neq \emptyset$, they are spatially coupled and MUST be grouped into the SAME pass. Cross-pass mask overlap is forbidden.
- **Tracked Tests to Write:**
  - `test_overlapping_masks_forced_into_same_pass`: Edits with intersecting bounding masks must be coupled by the partitioner into one pass.

---

### Class 3: Partition Correctness

#### 3.1 The balanced split formula
- **Code Locations:**
  - `notes/brief.md:7,12` ("6 -> 3+3, 11 -> 4+4+3; the fewest passes, with balanced sizes").
- **Concrete Failing Scenario:**
  A naive chunking implementation splits $N=6$ with max 5 into $[5, 1]$, or $N=11$ with max 5 into $[5, 5, 1]$. The single-edit tail pass degrades quality or violates the user's explicit rule: "user request 6 mà max là 5 chia ra thành 3 3 nha tại cần tối thiểu 2 request nên chia ra cho nó chính xác hơn ý".
- **Invariant:**
  Balanced partition formula:
  For $N$ items and maximum $M \ge 1$:
  - Number of passes: $K = \lceil N / M \rceil$.
  - Base pass size: $b = \lfloor N / K \rfloor$.
  - Remainder: $R = N \pmod K$.
  - Partition: $R$ passes of size $b + 1$, followed by $K - R$ passes of size $b$.
  - Properties: $\max(s_i) \le M$, $\max(s_i) - \min(s_i) \le 1$, $\sum s_i = N$.
- **Tracked Tests to Write:**
  - `test_balanced_split_hypothesis_property`: Hypothesis test for all $1 \le N \le 64$ and $1 \le M \le 10$: assert $\text{len} == \lceil N/M \rceil$, $\max - \min \le 1$, $\max \le M$, $\sum == N$.
  - Exact test cases: $N=6, M=5 \implies [3, 3]$; $N=11, M=5 \implies [4, 4, 3]$; $N=5, M=5 \implies [5]$; $N=7, M=5 \implies [4, 3]$.

#### 3.2 Coupling graph: transitive closure and cycles
- **Code Locations:**
  - `src/image_correction/audit_plan.py:471-488` (`_require_acyclic`).
  - `src/image_correction/reference_multipass.py:180-193` (`entities` recursive traversal).
- **Concrete Failing Scenario:**
  Edit $e_1$ targets table $t$. Edit $e_2$ targets cloth on table $t$. Edit $e_3$ targets cup on cloth. Direct entity matching couples $(e_1, e_2)$ and $(e_2, e_3)$, but without transitive closure, the partitioner separates $e_1$ and $e_3$ into different passes. Furthermore, if cyclic dependencies exist ($e_1 \to e_2 \to e_1$), naive recursion loops infinitely.
- **Invariant:**
  Coupling must be the symmetric transitive closure of:
  $$\text{coupled}(e_i, e_j) \iff (\text{targets}(e_i) \cap \text{targets}(e_j) \neq \emptyset) \lor (\text{regions}(e_i) \cap \text{regions}(e_j) \neq \emptyset) \lor (e_i \text{ depends\_on } e_j) \lor (e_j \text{ depends\_on } e_i)$$
  Cyclic dependencies must be detected and rejected during plan validation before coupling closure.
- **Tracked Tests to Write:**
  - `test_coupling_transitive_closure`: 4 edits chained $A-B-C-D$ must collapse into a single atomic coupled group $\{A, B, C, D\}$.
  - `test_cyclic_dependencies_refused`: Cyclic dependency graph must raise `multipass_coupling_cycle_detected`.

#### 3.3 Coupled group above the maximum
- **Code Locations:**
  - `notes/brief.md:13` ("a coupled group larger than the maximum is refused by name").
  - `src/image_correction/reference_multipass.py:150-154`.
- **Concrete Failing Scenario:**
  A request modifies 6 attributes of one person. The coupling closure produces a group of size 6. Editor maximum is 5. If the partitioner splits the group into $3+3$, the second pass repaints the person without knowledge of the first pass's attributes, destroying them. If it sends all 6, the editor capacity is violated.
- **Invariant:**
  If any coupled group $G$ has $|G| > M$, the partitioner MUST NOT split the group and MUST NOT exceed $M$. It must fail-closed immediately with a named refusal:
  `coupled_group_exceeds_editor_capacity: group=<id>, size=<|G|>, max=<M>`.
- **Tracked Tests to Write:**
  - `test_oversized_coupled_group_refused_by_name`: Create 6 edits on 1 entity with $M=5$; assert refusal `coupled_group_exceeds_editor_capacity`.

#### 3.4 Ordering dependencies across passes
- **Code Locations:**
  - `src/image_correction/audit_plan.py:179-180,563-575` (`Requirement.depends_on`).
  - `src/image_correction/audit_plan.py:268,590-612` (`RegionProposal.parent_region_id`).
- **Concrete Failing Scenario:**
  Edit $e_1$ adds a table. Edit $e_2$ places a cup on the host table. They are in separate passes. The partitioner assigns $e_2$ to Pass 1 and $e_1$ to Pass 2. Pass 1 attempts to place the cup on a table that does not exist yet in $S_0$, failing with `host_region_missing`.
- **Invariant:**
  The pass partition DAG must be topologically sorted. For any dependency $e_A \to e_B$ ($e_B$ depends on $e_A$):
  $$\text{pass}(e_A) \le \text{pass}(e_B)$$
  $\text{pass}(e_B) < \text{pass}(e_A)$ is strictly forbidden.
- **Tracked Tests to Write:**
  - `test_topological_pass_ordering_enforced`: Dependent edits must place prerequisites in earlier or same pass, never later pass.

#### 3.5 Stable, deterministic assignment on resume
- **Code Locations:**
  - `src/image_correction/reference_multipass.py:83-95` (`request_id` derivation).
  - `tasks/REQUIREMENTS.md:16` (R-241 resume policy).
- **Concrete Failing Scenario:**
  Partitioning iterates over Python dictionaries or sets with non-deterministic hash seeds. Pass 1 finishes. The process restarts. On resume, the partitioner produces a different grouping, assigning an already-executed edit to Pass 2 and omitting a pending edit.
- **Invariant:**
  Partitioning must be a pure, strictly deterministic function of `(plan_sha256, editor_id, max_edits)`. All collections must be sorted canonically by ID before bin packing. Resumption must re-verify `partition_sha256`.
- **Tracked Tests to Write:**
  - `test_partition_reproducibility`: Re-run partition 1,000 times under randomized PYTHONHASHSEED; assert identical pass assignments.

---

### Class 4: Rounds, Fallback and Resume

#### 4.1 Round re-edits failed edit of pass 1 after pass 2 has run
- **Code Locations:**
  - `notes/brief.md:15` ("edit rounds re-edit only the failed edits, within their pass").
  - `src/image_correction/reference_pass_execution.py:180-344,322-332` (`pass_round` loop).
  - `src/image_correction/edit_rounds.py:72-98` (`round_scope`).
- **Concrete Failing Scenario:**
  Pass 1 runs edits $1 \dots 3$. Pass 2 runs edits $4 \dots 6$. Whole verification at the end discovers that edit 2 (from Pass 1) failed. The engine invokes `run_edit_rounds` targeting edit 2 on the Pass 2 final image, modifying the image again and potentially destroying Pass 2 edits, or causing an unbounded backward retry loop.
- **Invariant:**
  Edit rounds are strictly scoped to the *active pass* ($r \le \text{max\_edit\_rounds}$). Once Pass $k+1$ begins, Pass $k$ is durably sealed. A defect in Pass $< k$ detected during whole verification terminates the job immediately with `edit_round_scope_unsupported`, never reopening an earlier pass.
- **Tracked Tests to Write:**
  - `test_edit_rounds_sealed_after_pass_advances`: Whole verification failure on a Pass 1 edit after Pass 2 ends must terminate with `edit_round_scope_unsupported` and zero editor calls.

#### 4.2 Editor fallback mid-chain
- **Code Locations:**
  - `tasks/DECISIONS_INDEX.md:49,54,55` (Decisions 282c, 287a, 288a: editor fallback list).
  - `src/image_correction/automatic_placement.py:231-236` (Route binding).
- **Concrete Failing Scenario:**
  Pass 1 runs on FLUX.2 (max 5). In Pass 2, FLUX fails (503/timeout). Fallback switches to SDXL mid-chain. However, SDXL has max 2 and uses `deterministic_composite`, whereas FLUX used `native_only`. Pass 2 fails due to incompatible preservation strategies, mismatched capacity, or composite mismatch.
- **Invariant:**
  The editor route is immutable across the entire multi-pass execution. Mid-chain fallback is forbidden. If an editor fails in Pass $k$, the entire job fails (`FAILED` with `fallback_not_applicable_mid_chain`), or the entire job must restart from Pass 1 under the fallback route with recomputed partition.
- **Tracked Tests to Write:**
  - `test_mid_chain_editor_fallback_rejected`: Mid-chain editor failure must not switch routes in Pass 2; must return `fallback_not_applicable_mid_chain`.

#### 4.3 Deadline and budget across passes
- **Code Locations:**
  - `src/image_correction/reference_pass_execution.py:141-162,198-216` (`remaining_windows * pass_timeout > deadline`).
  - `tasks/REQUIREMENTS.md:55` (R-035: shared job-level extra-VLM-call budget).
- **Concrete Failing Scenario:**
  Pass 1 spends 55 seconds of a 60-second deadline. Pass 2 launches with 5 seconds remaining, dispatches a diffusion job that times out, leaking background tasks or leaving orphan intermediate artifacts. Or Pass 1 consumes all 3 allowed Claude escalation calls, leaving Pass 2 unable to verify.
- **Invariant:**
  Before dispatching Pass $k$, the scheduler must verify that:
  $$\text{deadline} - \text{now}() \ge (K - k + 1) \times \text{pass\_timeout} + \text{whole\_verify\_timeout}$$
  If insufficient, the job must fail closed immediately with `multipass_deadline_budget_unavailable`. All passes share one decrementing atomic call budget (`claim_multipass_vlm_call`).
- **Tracked Tests to Write:**
  - `test_pass_refuses_when_cumulative_deadline_insufficient`: Assert Pass 2 is not launched if remaining time is below required budget.

#### 4.4 Resume after crash between passes
- **Code Locations:**
  - `tasks/REQUIREMENTS.md:16` (R-241).
  - `src/image_correction/reference_pass_execution.py:490-542` (`_persist_pass`).
- **Concrete Failing Scenario:**
  Worker crashes after Pass 1 persists its candidate. On resume, a concurrent job or disk corruption altered the stored candidate. Pass 2 resumes from the altered file without checking cryptographic integrity.
- **Invariant:**
  Resuming a job at Pass $k$ requires validating:
  1. `sha256(C_{k-1}.data) == stored_record.candidate_sha256`.
  2. `config_sha256`, `plan_sha256`, and `partition_sha256` are identical.
  3. If invalid or if `interruption_policy == "fail"`, the job must fail closed with `multipass_resume_verification_failed`.
- **Tracked Tests to Write:**
  - `test_resume_tampered_candidate_rejected`: Mutate 1 byte of Pass 1 artifact; resume must fail with `multipass_resume_verification_failed`.

#### 4.5 Idempotent evidence
- **Code Locations:**
  - `src/image_correction/reference_pass_execution.py:84-95,490-542` (`_persist_pass`).
- **Concrete Failing Scenario:**
  Pass 1 is re-executed or retried. Evidence store creates duplicate artifact entries or overwrites Pass 1 candidate with an incompatible summary, causing the final report to bind the wrong candidate.
- **Invariant:**
  All stored artifacts must use deterministic namespaced keys:
  `job_id/pass_{k}/round_{r}/{artifact_kind}`
  Persisting evidence must be idempotent, and queries for Pass $k$'s candidate must resolve to the unique passing candidate of Pass $k$.
- **Tracked Tests to Write:**
  - `test_evidence_persistence_idempotency`: Storing identical pass results twice must result in identical state and zero duplicate entries.

---

### Class 5: Capability

#### 5.1 Per-editor maximums
- **Code Locations:**
  - `notes/brief.md:11` ("every editor has its own configurable maximum, default 5").
  - `src/image_correction/reference_pass_execution.py:85-93` (`route_cap`).
- **Concrete Failing Scenario:**
  A single global setting `max_edits = 5` is used. SDXL (which supports max 2 edits before hallucinating) is sent 5 edits in one request, failing quality.
- **Invariant:**
  Each editor route has its own explicit setting `correction.editors[route_id].max_edits_per_request` (default 5, range $1 \dots 64$). The partitioner must use the specific editor route's limit.
- **Tracked Tests to Write:**
  - `test_per_editor_max_edits_respected`: Configure FLUX max 5, SDXL max 2; 4 edits must split into 1 pass on FLUX and 2 passes on SDXL.

#### 5.2 Mask-free global routes (capacity one; editor-placed ADD only)
- **Code Locations:**
  - `tasks/DECISIONS_INDEX.md:67` (Decision 300).
  - `src/image_correction/audit_plan.py:95-98,771-811`.
- **Concrete Failing Scenario:**
  User requests adding 3 objects via editor-placed ADD. Batching groups all 3 into 1 pass on the FLUX mask-free route. The route has `capacity: 1` (Decision 300), causing a 429 backstop failure or unbounded global alteration.
- **Invariant:**
  Mask-free global routes have capacity exactly 1. Any plan with $N$ editor-placed ADDs must be partitioned into $N$ passes of size 1 ($[1, 1, \dots, 1]$), never batched together.
- **Tracked Tests to Write:**
  - `test_mask_free_route_forces_unit_capacity_passes`: Plan with 3 editor-placed ADDs must produce 3 passes of size 1.

#### 5.3 Gemini soft masks
- **Code Locations:**
  - `src/image_correction/edit_compiler.py:57-65,130-132` (`GEMINI_GUIDE_APPENDIX_V06`).
  - `tasks/REQUIREMENTS.md:14`.
- **Concrete Failing Scenario:**
  Gemini uses a soft region guide (`MaskTransport.VISUAL_HINT`). In Pass 1, Gemini alters lighting outside the guide. In Pass 2, Gemini alters facial features outside the guide. The cumulative soft-guide bleed across passes causes severe identity and background degradation.
- **Invariant:**
  For `VISUAL_HINT` routes, intermediate pass verifiers must include an exterior semantic drift check. If exterior drift exceeds calibrated perceptual bounds after any pass, the chain must halt immediately with `soft_mask_exterior_drift_exceeded`.
- **Tracked Tests to Write:**
  - `test_gemini_soft_mask_exterior_drift_halts_chain`: Inject simulated exterior shift during Pass 1; verify chain halts before Pass 2.

#### 5.4 Editor with reference limit while passes need more references
- **Code Locations:**
  - `src/image_correction/reference_multipass.py:124-170` (`plan_reference_passes`).
  - `tasks/REQUIREMENTS.md:15,50` (R-029, R-030).
- **Concrete Failing Scenario:**
  A 4-edit plan is split into $2+2$ edits. Pass 1's two edits require 3 references total. The editor has `max_reference_images = 2`. Pass 1 exceeds editor reference capacity and fails, or silently drops a mandatory reference (violating R-054).
- **Invariant:**
  The partitioner must perform 2-dimensional bin packing:
  $$\text{count}(\text{edits}(k)) \le M_{\text{edits}} \quad \text{AND} \quad \text{count}(\text{distinct references}(k)) \le M_{\text{refs}}$$
  If an edit requires more references than $M_{\text{refs}}$, it must fail closed with `multipass_mandatory_reference_limit_exceeded`.
- **Tracked Tests to Write:**
  - `test_2d_partition_satisfies_both_edit_and_reference_caps`: Partition must respect reference ceilings alongside edit count ceilings.

---

### Class 6: Counts and Negation Across Passes

#### 6.1 REMOVE-k in one pass and ADD in another
- **Code Locations:**
  - `tasks/DECISIONS_INDEX.md:62,65` (Decisions 295, 298d: count surplus/deficit, F2 automatic REMOVE-k).
  - `src/image_correction/audit_plan.py:111-118`.
- **Concrete Failing Scenario:**
  Prompt requests replacing 3 apples with 2 pears. REMOVE-3 is in Pass 1; ADD-2 is in Pass 2. If Pass 1's intermediate verifier checks the net prompt requirement ("there are 2 pears"), it fails because pears are not yet added. Alternatively, if ADD runs before REMOVE, pears are placed on top of apples, creating overlapping occlusions.
- **Invariant:**
  1. REMOVE edits must precede ADD edits across passes.
  2. Intermediate verifiers must evaluate ONLY requirements assigned to their active pass; net count requirements are deferred to final whole verification.
- **Tracked Tests to Write:**
  - `test_remove_precedes_add_across_passes`: Verify partitioner orders REMOVE passes before ADD passes.
  - `test_intermediate_verifier_defers_final_count`: Verify Pass 1 REMOVE passes without checking final ADD count.

#### 6.2 A negation that a later pass violates
- **Code Locations:**
  - `src/image_correction/audit_plan.py:50,212-228` (`RequirementKind.NEGATIVE`).
  - `src/image_correction/reference_pass_execution.py:229-248` (`pending` requirements).
- **Concrete Failing Scenario:**
  Prompt specifies "remove eyeglasses, without hat". Pass 1 removes eyeglasses, satisfying the negation. Pass 2 adds earrings, but the diffusion model regenerates eyeglasses. Pass 2's verifier only checks earrings, letting the prohibited eyeglasses slip through.
- **Invariant:**
  All negative requirements satisfied in earlier passes must remain active as invariant guardrails in the verification check of EVERY subsequent pass. Any re-introduction of a negated entity fails that pass immediately.
- **Tracked Tests to Write:**
  - `test_reintroduced_negation_fails_subsequent_pass`: Pass 2 candidate regenerating a negated object fails Pass 2 with `negative_requirement_violated`.

#### 6.3 Final count verified only at the end
- **Code Locations:**
  - `src/image_correction/reference_pass_execution.py:229-248,405-414`.
  - `tasks/REQUIREMENTS.md:85` (R-073).
- **Concrete Failing Scenario:**
  Prompt requests "add 6 mugs", split as $3+3$. Pass 1 adds only 2 mugs. If Pass 1 does not verify its delta count, Pass 2 executes and adds 3 mugs. The final count is 5 mugs. The final verifier fails, wasting both passes and full inference time.
- **Invariant:**
  Two-tier count verification:
  1. Pass $k$ verifier verifies that exactly $\Delta n_k$ objects were added in Pass $k$.
  2. Final verifier verifies that the total observed count equals $n_{\text{initial}} + \sum \Delta n_k$.
- **Tracked Tests to Write:**
  - `test_incremental_delta_count_verified_per_pass`: Pass 1 adding 2 mugs instead of 3 fails Pass 1 delta count check and enters Pass 1 edit rounds immediately.

---

### Class 7: Configuration

#### 7.1 Per-editor maximum validation (range, protocol bound)
- **Code Locations:**
  - `src/image_correction/audit_plan.py:26` (`MAX_PLAN_ITEMS = 512`).
  - `src/image_correction/automatic_placement.py:54,85-89` (`MAX_PLAN_KINDS = 64`, `COUNT_VALUE_MAX = 999`).
- **Concrete Failing Scenario:**
  A profile configures `max_edits_per_request: 0` or `"five"` or `-1`. The partitioner throws an unhandled `ZeroDivisionError` or crash during runtime request handling.
- **Invariant:**
  `max_edits_per_request` must be a strictly validated integer in range $[1, 64]$. Any out-of-range or non-integer value must fail configuration loading at boot with clear diagnostics.
- **Tracked Tests to Write:**
  - `test_max_edits_configuration_validation`: Values $0, -1, 65, \text{"5"}, \text{None}$ fail Pydantic model validation.

#### 7.2 The default 5
- **Code Locations:**
  - `notes/brief.md:7,11`.
  - `tasks/REQUIREMENTS.md:32` (R-252).
  - `AGENTS.md:Section 5` (Configuration audit gate: material defaults live in config, not hidden source defaults).
- **Concrete Failing Scenario:**
  Code embeds a hardcoded default `max_edits = 5` inside source functions without exposing it in configuration models or profile YAMLs, failing the non-negotiable Configuration Audit Gate.
- **Invariant:**
  The default value of 5 must be an explicit, documented default field in configuration schemas (`CorrectionBatchSettings.max_edits_per_request: int = 5`) and present in profile manifests, tested with non-default override tests.
- **Tracked Tests to Write:**
  - `test_batch_config_default_is_five`: Verify default configuration resolves to 5.
  - `test_batch_config_override`: Verify overriding to 3 is strictly respected.

#### 7.3 Interaction with 64 plan-edit bound and max_placement_context_bytes
- **Code Locations:**
  - `src/image_correction/support_assembly.py:795-796` (64 SAM query limit).
  - `src/image_correction/automatic_placement.py:89,539` (`AUTOMATIC_PLACEMENT_MAX_BYTES = 2_097_152`, `max_placement_context_bytes`).
- **Concrete Failing Scenario:**
  A plan has 64 edits. With max 5, it generates $\lceil 64 / 5 \rceil = 13$ passes. Cumulative evidence storage exceeds `max_placement_context_bytes` or runs past the job deadline, crashing late at pass 10.
- **Invariant:**
  1. The total number of passes $K$ must be capped by a validated configuration ceiling `max_passes` (range $1 \dots 16$).
  2. Deadline checks must estimate total time for $K$ passes before starting Pass 1.
  3. Stored context per pass must be scoped strictly to that pass, keeping serialized records well within `max_placement_context_bytes`.
- **Tracked Tests to Write:**
  - `test_max_passes_ceiling_refuses_excessive_plan`: A plan requiring $> \text{max\_passes}$ is refused upfront with `multipass_pass_limit_exceeded`.

---

## 4. Proposed Fail-Closed Allowlist Invariant for R3-EDIT-BATCHING

An edit-batching execution is admitted if and only if:

1. **Partition Closure:** The reviewed plan contains $N \ge 1$ executable edits and is partitioned into exactly $K = \lceil N / M \rceil$ passes (where $M \in [1, 64]$ is the validated, configured maximum for the selected editor route). Pass sizes $s_i \in \{\lfloor N/K \rfloor, \lceil N/K \rceil\}$, $\sum s_i = N$, and $\max(s_i) - \min(s_i) \le 1$.
2. **Coupling Closure:** All edits in the same connected component of the coupling graph (shared entities, shared/parent regions, or requirement dependencies) reside in the EXACT same pass. Any coupled group with size $|G| > M$ is refused by name (`coupled_group_exceeds_editor_capacity`) without splitting.
3. **Topological Order:** For every dependency $e_A \to e_B$, $\text{pass}(e_A) \le \text{pass}(e_B)$. REMOVE edits precede ADD edits across passes. Cyclic dependencies are refused.
4. **Transport Affinity:** Mask-free global edits (editor-placed ADD, capacity 1) and masked edits NEVER share a pass. Editor-placed ADD is isolated into unit-capacity passes on qualified mask-free routes.
5. **Support & Authorization Scoping:** Pass $k$ receives an `EditRequest` containing ONLY `edits(k)`, `regions(k)`, and `references(k)`. Cumulative prior masks are never sent to the editor. Cross-pass approval tokens are rejected.
6. **Chained Composite & Pixel Integrity:** Pass $k$ takes source $C_{k-1}$ ($C_0 = S_0$). Under `deterministic_composite`, composite is formed strictly over $C_{k-1}$ inside $\text{mask}_k$. Outside $\bigcup_{i=1}^K \text{mask}_i$, zero pixel mismatch against $S_0$ is enforced. Under `native_only`, drift outside $\text{mask}_k$ relative to $C_{k-1}$ is verified within calibrated bounds.
7. **Two-Tier Verification & Sealed Rounds:** Pass $k$ verifier verifies satisfaction of $\text{edits}(k)$, delta count $\Delta n_k$, and preservation against $C_{k-1}$. Edit rounds ($r \le \text{max\_edit\_rounds}$) re-edit failed edits of Pass $k$ strictly within Pass $k$ before Pass $k+1$ begins. Final whole verification verifies ALL requirements and preservation against original root source $S_0$.
8. **Route & Resource Closure:** The editor route is immutable across all passes (no mid-chain fallback). Total passes $K$ and estimated execution time must not exceed job deadline and budget; any exhaustion refuses early with `multipass_deadline_budget_unavailable`.

---

## 5. Summary Table of Tracked Tests for Implementer (Attempt 1)

| Class | Attack Vector | Code Citation | Proposed Test Name | Expected Refusal / Assertion |
|---|---|---|---|---|
| **1. Authorization** | Later pass edits outside support | `reference_multipass.py:75` | `test_pass_regions_isolated_to_active_edits` | Pass 2 `EditRequest.regions` contains only $r_4..r_6$ |
| | Cumulative masks grow | `reference_pass_execution.py:165` | `test_active_editor_mask_is_not_cumulative_union` | Pass 2 mask equals $\text{mask}_2$, not $\text{mask}_1 \cup \text{mask}_2$ |
| | Cross-pass approval reuse | `support_assembly.py:181` | `test_cross_pass_approval_reuse_refused` | `support_evidence_missing` |
| | Mixed transport in pass | `audit_plan.py:771` | `test_editor_placed_add_isolated_from_masked_edits` | Editor-placed ADD split into isolated unit pass |
| | Reference leak | `reference_multipass.py:142` | `test_pass_references_strictly_filtered` | Pass 2 omits Pass 1 references |
| **2. Pixel Integrity** | Prior edit pixel drift | `reference_pass_execution.py:220` | `test_native_drift_on_prior_edit_fails_intermediate` | `preservation_failure_prior_pass` |
| | Source-pixel reinsertion | `reference_pass_execution.py:312` | `test_composite_uses_previous_candidate_not_root` | Pass 2 composite base is $C_1$, not $S_0$ |
| | Verification baseline confusion | `reference_pass_execution.py:405` | `test_final_whole_verifier_compares_against_root` | Final verifier compares $C_K$ to $S_0$ across mask union |
| | Overlapping composite masks | `support_assembly.py:715` | `test_overlapping_masks_forced_into_same_pass` | Intersecting masks coupled into same pass |
| **3. Partition** | Unbalanced split ($6 \to 5+1$) | `notes/brief.md:7` | `test_balanced_split_hypothesis_property` | $N=6, M=5 \implies [3, 3]$; $N=11, M=5 \implies [4, 4, 3]$ |
| | Coupling transitive closure | `audit_plan.py:471` | `test_coupling_transitive_closure` | $A-B-C-D$ chain yields single atomic group |
| | Coupled group $> M$ | `notes/brief.md:13` | `test_oversized_coupled_group_refused_by_name` | `coupled_group_exceeds_editor_capacity` |
| | Ordering dependency inversion | `audit_plan.py:179` | `test_topological_pass_ordering_enforced` | Table added in earlier or same pass as cup |
| | Nondeterministic partition | `reference_multipass.py:83` | `test_partition_reproducibility` | 1,000 runs produce identical pass assignments |
| **4. Rounds/Resume** | Round across pass boundary | `notes/brief.md:15` | `test_edit_rounds_sealed_after_pass_advances` | `edit_round_scope_unsupported` |
| | Mid-chain editor fallback | `DECISIONS_INDEX.md:49` | `test_mid_chain_editor_fallback_rejected` | `fallback_not_applicable_mid_chain` |
| | Cumulative deadline overrun | `reference_pass_execution.py:198`| `test_pass_refuses_when_cumulative_deadline_short` | `multipass_deadline_budget_unavailable` |
| | Resume corrupted intermediate | `REQUIREMENTS.md:16` | `test_resume_tampered_candidate_rejected` | `multipass_resume_verification_failed` |
| | Evidence collision | `reference_pass_execution.py:490`| `test_evidence_persistence_idempotency` | Identical hashes, zero duplicate artifacts |
| **5. Capability** | Per-editor limit ignored | `notes/brief.md:11` | `test_per_editor_max_edits_respected` | FLUX max 5, SDXL max 2 respected independently |
| | Mask-free $> 1$ edit | `DECISIONS_INDEX.md:67` | `test_mask_free_route_forces_unit_capacity_passes` | $N$ editor-placed ADDs $\implies N$ passes of size 1 |
| | Gemini soft-mask bleed | `edit_compiler.py:57` | `test_gemini_soft_mask_exterior_drift_halts_chain` | `soft_mask_exterior_drift_exceeded` |
| | Reference limit exceeded | `reference_multipass.py:124` | `test_2d_partition_satisfies_both_caps` | `multipass_mandatory_reference_limit_exceeded` |
| **6. Counts/Negation**| REMOVE/ADD inverted | `DECISIONS_INDEX.md:62` | `test_remove_precedes_add_across_passes` | REMOVE scheduled before ADD |
| | Reintroduced negation | `audit_plan.py:212` | `test_reintroduced_negation_fails_subsequent_pass`| `negative_requirement_violated` |
| | Blind intermediate ADD | `reference_pass_execution.py:229`| `test_incremental_delta_count_verified_per_pass` | Incremental delta count verified per pass |
| **7. Configuration**| Out-of-bounds `max_edits` | `automatic_placement.py:54` | `test_max_edits_configuration_validation` | $0, -1, 65$ fail configuration validation |
| | Hidden source default | `AGENTS.md:Section 5` | `test_batch_config_default_is_five` | Default 5 in config schema; override to 3 tested |
| | 64-edit plan explosion | `support_assembly.py:795` | `test_max_passes_ceiling_refuses_excessive_plan` | $> \text{max\_passes}$ yields `multipass_pass_limit_exceeded` |
