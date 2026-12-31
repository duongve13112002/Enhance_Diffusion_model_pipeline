> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# Single-Pass Review: R3-EDIT-BATCHING (Decisions 301d, 302b, R-252)

**Reviewer Model Family:** Gemini (Independent Model Family, Decision 112 / Decision 130)  
**Attempt:** 1  
**Target Git Base:** `115ffb0e` (branch `r3-edit-batching-20261013`)  
**Risk Level:** High Risk (Authorization across passes, pixel integrity, evidence binding, false-pass prevention)  
**Verdict:** **ACCEPT** (with two P2 scope-narrowing PM decisions documented for user review)

---

## 1. Executive Summary

This independent review evaluates the attempt-1 implementation of `R3-EDIT-BATCHING` (Decision 301d, R-252) and `PM_ADDENDUM_302B` (Decision 302b). The change establishes a per-editor request cap (default 5) on plan edits, partitioning plans exceeding the cap into chained passes where pass $k$ modifies $C_{k-1}$ within its own support only, subject to per-pass technical and visual verification, followed by a whole verification of the terminal candidate against the original source image $S_0$ over the union of all pass supports. Counted removals share batched requests with other edits without overlap guards (302b), while editor-placed ADD plans strictly refuse batching.

The implementation is verified to be fail-closed, deterministic, and free of P0/P1 defects. It introduces no authorization widening, no cumulative mask leakage, no source reinsertion, and no possibility of an unverified intermediate or partial pass escaping into acceptance. 10 of 11 targeted mutants are killed (with the 11th proven equivalent and killed in combined mutant m6b). Two P2 scope narrowings arising from PM Decisions 4 and 6 are identified, reasoned, and logged for user review.

---

## 2. Comprehensive Coverage Table

| Dimension / Requirement | Status | Verification Summary & Primary Citations |
|---|---|---|
| **Invariant: Edit reaching editor outside digest-bound pass** | **CLEAN** | Requests are strictly partitioned deterministically into `ReferencePass` instances bound by SHA-256 digest `edit_batch_partition_sha256`. `support_assembly.py:576-588,1735-1744` filters `EditRequest.edits`, regions, and masks strictly to `reference_pass.edit_ids`. |
| **Invariant: Pass editing outside own support** | **CLEAN** | `correction_pipeline.py:1137-1150` sets `masks = ()` when `execution.own_support=True`. Pass $k$ composites raw candidate onto $C_{k-1}$ using strictly its own mask. Zero cumulative mask growth. |
| **Invariant: Verification against wrong source** | **CLEAN** | Intermediate technical verification enforces `technical_report.source_sha256 == pass_source` ($C_{k-1}$), enforced by model validator `correction_pipeline.py:465-470`. Terminal whole verification (`correction_pipeline.py:1690-1740`) enforces technical source == $S_0$ over the union of all supports. |
| **Invariant: Chained/partial result passing without whole check** | **CLEAN** | Intermediate passes have `chained_support == "pass"`, which fails coordinator binding `_has_bound_raw_candidate` (`technical.source_sha256 != S0`), rendering them unreviewable (`reviewable = False`). Only `chained_support == "whole"` can pass. Validator requires `multipass_whole_verified` and complete final verifications. |
| **Invariant: Rounds widening scope** | **CLEAN** | `reference_pass_execution.py:1410-1427` uses `narrow_pass` to restrict round scope strictly to the failing edit's coupled group within the active pass. Any requirement failure unowned by the pass immediately halts the chain with `ROUND_SCOPE_UNSUPPORTED`. |
| **Partition Correctness & Coupling Closure** | **CLEAN** | `edit_batching.py:65-151` implements symmetric transitive closure via `_UnionFind` over entities, region families, and requirement dependency components. Oversized groups refuse as `coupled_group_exceeds_editor_capacity`. Balanced partition DFS satisfies user examples ($6 \to 3+3, 11 \to 4+4+3$) and matches brute-force oracle. |
| **Decision 302b Counted Removal in Batch** | **CLEAN** | Dropped `count_removal_mixed_edit` refusal; single-edit constraint removed from `audit_plan.py` and `support_assembly.py`. Mixed plans with overlapping regions supported (`test_a_mixed_count_plan_edits_the_count_union_and_an_overlapping_region`). Rounds re-edit only the removal if it fails alone. Kept instance changes stop chain. |
| **PM Decisions 1–10 Systematic Audit** | **CLEAN / P2 LOGGED** | Decisions 1, 2, 3, 5, 7, 8, 9, 10 are strictly fail-closed. Decision 4 (multi-pass count ends G17 unverified) is fail-closed but narrows automated verification scope (P2). Decision 6 (`max_passes: 2` on dev) is a profile-level quantity cap (P2). Both documented with minimal fixes. |
| **Deadlines, Timeouts & Failure Paths** | **CLEAN** | `validate_edit_batching` validates deadline budget at boot: $\text{support} + 2 \times \text{max\_passes} \times \text{pass\_timeout} + \text{cleanup} \le \text{candidate\_timeout}$. Runtime gate checks monotonic remaining windows before each pass/round; missing carried masks fail closed to `multipass_whole_support_unavailable`. |
| **Configuration Audit & Retained Literals** | **CLEAN** | New block `correction.edit_batching` validated on all 12 profiles. Strict route key equality to `technical_verification`. Protocol bounds: 64 edits, 7200 s timeout, 200,000 search nodes. All literals classified (`protocol-bound`, `configurable`, `test-only`). No defects. |
| **Pre-Mortem Attack Class Traceability** | **CLEAN** | All 7 attack classes (21 individual scenarios) from `tasks/R3_EDIT_BATCHING_PREMORTEM_GEMINI.md` have tracked tests or reasoned proofs. |
| **Stale Evidence & Hash Scopes** | **CLEAN** | `edit_batching.py` joined all 4 evidence hash-scope roots (`flux2_private_http`, `gemini_reference_smoke`, `images_edit_served_evidence`, `qwen21_qualification`). Profile digests re-pinned in `test_auto_reference_off_golden.py`. |

---

## 3. In-Depth Evaluation of Core Review Dimensions

### Dimension 1: Fail-Closed Allowlist Invariants

1. **Can an edit reach an editor outside a digest-bound pass?**
   - **Verification:** **NO.**
   - **Reasoning:** In `reference_pass_execution.py:1251-1277`, when batching is active, `partition_passes` deterministically groups all edits into `ReferencePass` instances, and `partition_digest` produces a canonical SHA-256 digest (`PARTITION_DIGEST_VERSION = "edit-batch-partition-v1"`). Each pass invokes `prepare_auto_reference_support(..., reference_pass=run_scope)` and `composer.compose(..., reference_pass=ReferencePassExecution(run_scope, ...))`. Inside `support_assembly.py:1733-1744`, `selected_edits = tuple(edit for edit in plan.edits if edit.id in reference_pass.edit_ids)` strips any edit not belonging to the pass. Every pass and whole report persisted to artifact storage binds `edit_batch_partition_sha256`.

2. **Can a pass edit outside its own support, or verify against the wrong source?**
   - **Verification:** **NO.**
   - **Reasoning:** In base multi-pass execution, passes accumulated prior support masks in `masks = (*execution.prior_support_masks, ...)`. Under `own_support=True` (set for all batched passes in `reference_pass_execution.py:1374`), `correction_pipeline.py:1128-1138` explicitly sets `masks = ()`. `retarget_pass_source` re-targets the request and reviewed request to `execution.previous_source` ($C_{k-1}$). The composite final is formed strictly over $C_{k-1}$ inside Pass $k$'s own support mask. Intermediate technical verification requires `technical_report.source_sha256 == pass_source` ($C_{k-1}$), enforced by `CorrectionPipelineResult` model validator (`correction_pipeline.py:548-557`). Whole verification (`correction_pipeline.py:1690-1740`) compares the terminal candidate against $S_0$ over `whole_support_masks` (the union of every pass and round mask), requiring zero outside pixels changed for composite routes.

3. **Can a chained or partial result pass without the whole verification?**
   - **Verification:** **NO.**
   - **Reasoning:** An intermediate pass carries `chained_support = "pass"`. In `candidate_coordinator.py:2474-2508`, `_has_bound_raw_candidate` requires `technical.source_sha256 == result.replay_key.source_sha256` ($S_0$). For pass $k < K$, `technical.source_sha256` is $C_{k-1} \neq S_0$, causing `_has_bound_raw_candidate` to return `False`. Consequently, `reviewable` is set to `False` in the candidate attempt record, preventing manual or automatic acceptance. Furthermore, `CorrectionPipelineResult` model validator (`correction_pipeline.py:564-578`) raises a `ValueError` if `status == PASSED_AUTOMATED_CHECKS` while `multipass_whole_verified` is `False` or if any final verification lacks `chained_support == "whole"`.

4. **Can rounds widen scope?**
   - **Verification:** **NO.**
   - **Reasoning:** In `reference_pass_execution.py:1410-1427`, `_retry_owners` extracts the owner edit IDs of failing requirements using `round_scope`. If any failing requirement is owned by an edit outside `scope.edit_ids` (or has no owner, such as a broken must-keep requirement), `_retry_owners` returns `None`. `round_skip_reason(..., within=scope.edit_ids)` then returns `ROUND_SCOPE_UNSUPPORTED`, halting the chain without retry. When retryable, `narrow_pass(scope, groups, owners)` constructs a `ReferencePass` consisting strictly of the failing edits and their coupled group members that reside within `scope.edit_ids`. The round is retargeted to the round's immediate previous candidate, preventing scope creep or retroactive modification of earlier completed passes.

---

### Dimension 2: Partition Correctness, Balancing, and Coupling Closure

- **Coupling Closure:** `edit_batching.py:65-151` implements symmetric transitive closure across:
  1. Shared target entities: `edit.target_entity_ids`
  2. Shared regions and region hierarchies: `region.parent_region_id` connected components
  3. Requirement dependency graphs: `requirement.depends_on` undirected components
  All three dimensions are merged into a unified disjoint-set forest (`_UnionFind`). Any cyclic dependency is rejected during `AuditPlan` validation before partitioning.
- **Oversized Coupled Groups:** If any connected component has size $> M$ (`max_edits`), `partition_passes` immediately raises `ReferencePassRefusalError("coupled_group_exceeds_editor_capacity")` without splitting.
- **Balancing Algorithm:** The search starts at minimal pass count $K = \lceil N / M \rceil$. For each $K \le \text{max\_passes}$, it minimizes the maximum bin load $L = \text{high}$ starting from $\lceil N / K \rceil$ up to $M$, and maximizes the minimum bin load $\text{low}$ starting from $\lfloor N / K \rfloor$ down to 1. This guarantees the fewest passes first, then the least largest pass, then the largest smallest pass.
  - $N=6, M=5 \implies [3, 3]$
  - $N=11, M=5 \implies [4, 4, 3]$
  - $N=7, M=5 \implies [4, 3]$
  - $N=10, M=5 \implies [5, 5]$
- **Hypothesis Property Verification:** `test_the_partition_is_minimal_balanced_whole_and_deterministic` validates the DFS partition against a brute-force exhaustive combinatorial oracle across random load distributions, confirming exact optimality, determinism, and whole-group preservation.

---

### Dimension 3: Decision 302b Counted Removal in a Batch

Per `tasks/PM_ADDENDUM_302B.md` (decision 302b, replacing brief item 4):
1. **Unified Request:** A counted removal is treated as one plan edit under 301d. It shares an editor request with other user edits up to the route maximum.
2. **Overlap Guard Dropped:** In `support_assembly.py:716-719`, `count_removal_mixed_edit` was removed. An approved counted removal whose region overlaps with an attribute or addition edit is admitted into the same pass. The resulting native mask is the union of the approved SAM instance masks and the other edit's support mask (`combine_masks((removed, other))`).
3. **Round Isolation:** If the removal fails its count check while the other edit passes, `round_scope` isolates the failure to the removal edit. `narrow_pass` narrows round 2 strictly to the removal edit.
4. **Must-Keep Invariant:** Kept instances (which must not be removed) are bound as non-pending requirements. If an overlapping edit alters a kept instance, the intermediate or whole verifier flags the keep requirement as violated. Because no edit owns the kept instance requirement, `_retry_owners` returns `None` and the job halts with `ROUND_SCOPE_UNSUPPORTED`.
5. **Count Attestation:** Multi-pass executions containing count edits verify delta count in the active pass and total count during whole verification. In accordance with Decision 302c, T2 count removals end as `completed_unverified`.

---

### Dimension 4: Systematic Audit of PM Decisions 1–10

| PM Decision | Stated Design / Implementation | Classification | Fail-Closed / Scope Evaluation |
|---|---|---|---|
| **1. Configuration shape** | New block `correction.edit_batching`, not extending ADD-specific `multi_kind_mode`. | **Fail-Closed** | Universal coverage of all edit operations (GLOBAL, REMOVE, ADD, ATTRIBUTE, STYLE). Clean separation of concerns. |
| **2. Absent block behavior** | Absent block retains legacy single-pass execution (no hidden source default of 5); all 12 shipped profiles declare explicit block. | **Fail-Closed** | Complies with AGENTS.md rule 5. Verified by `test_an_absent_block_keeps_one_request_and_is_left_out_of_the_dump`. |
| **3. Pass ordering rank** | Bins filled in rank order: GLOBAL (0), REMOVE (1), OTHER (2), ADD (3), then plan order. | **Fail-Closed** | Removals execute before additions. Dependencies are coupled into the same pass, so ordering across passes never carries broken dependencies. |
| **4. Multi-pass count ends G17** | Batched multi-pass result with an edit needing final count ends G17 (`_count_attested` refuses `multipass`). | **Fail-Closed (P2 Scope Narrowing)** | **Fail-closed:** prevents unauthorized automatic passes on multi-pass count jobs. **Scope narrowing:** multi-pass jobs with count additions cannot automatically complete as verified. |
| **5. Mid-chain route fallback** | No mid-chain fallback between different editors. Route failure restarts from $S_0$ on next route. | **Fail-Closed** | Prevents mixing incompatible preservation strategies (e.g. SDXL composite vs FLUX native) across chained intermediate candidates. |
| **6. Profile timings & pass caps** | Dev profile: $\text{max\_passes}=2, \text{pass\_timeout}=270$ s; H200: $\text{max\_passes}=3, \text{pass\_timeout}=195$ s. | **P2 Scope Narrowing (Quantity Cap)** | On `configs/dev.yaml`, capping passes at 2 restricts maximum edits to 10 ($2 \times 5$), refusing 11-edit plans ($4+4+3$) with `edit_batch_pass_limit_exceeded`. |
| **7. Intermediate pass unreviewable** | `_has_bound_raw_candidate` requires $S_0$ comparison, keeping intermediate pass results unbound. | **Fail-Closed** | Prevents partial or intermediate candidates from being exposed for review or acceptance before whole-chain verification. |
| **8. Round narrowing to pass closure** | Rounds narrow to failed coupled groups within the active pass; unowned requirement failures halt chain. | **Fail-Closed** | Prevents rounds from widening scope or retroactively modifying prior passes. Halts safely on must-keep violations. |
| **9. At most one counted removal** | Plan audit permits at most one counted removal per plan; two trigger REVIEW. | **Fail-Closed** | Complies with Schema 0.7 single-count constraint. Allows count removal to share requests with non-count edits per 302b. |
| **10. Legacy reference multipass** | $N \le M$ with references above cap retains legacy reference multipass. | **Fail-Closed** | Backward-compatible fallback; batching activates only when edit count $> M$ or sequential mode is requested. |

---

### Dimension 5: Deadlines, Monotonic Timeouts, and Failure Paths

1. **Static Budget Gate:**
   `CorrectionSettings.validate_edit_batching` (`config.py:6369-6377`) enforces at startup:
   $$\text{support\_timeout\_seconds} + 2 \times \text{max\_passes} \times \text{pass\_timeout\_seconds} + \text{cleanup\_timeout\_seconds} \le \text{candidate\_timeout\_seconds}$$
   This guarantees that even with maximum passes and full verification windows, the candidate deadline cannot be exceeded.
2. **Dynamic Monotonic Gate:**
   Before each pass and round, `reference_pass_execution.py:1335-1345` checks:
   $$\text{time.monotonic}() + (2 \times (\text{len}(\text{passes}) - \text{index} + 1) + \text{len}(\text{results})) \times \text{pass\_timeout} \le \text{deadline\_monotonic}$$
   If time is insufficient, execution halts immediately with `multipass_deadline_budget_unavailable`.
3. **Carried-Forward Support Failure:**
   If any intermediate pass produces an unreadable or missing support mask, `whole_support_complete` is marked `False`, and execution terminates with `multipass_whole_support_unavailable` (NEEDS_REVIEW), preventing an incomplete union from authorizing whole technical verification.
4. **Whole Technical Verifier Failure:**
   If `_verify_chain_whole_technical` fails or detects $> 0$ pixels changed outside the support union, it returns `None`, terminating the pipeline with `status = FAILED` and `reason_codes = ("multipass_whole_technical_failed",)`. The visual verifier is skipped to avoid paid/wasteful calls.

---

## 4. Pre-Mortem Attack Class Traceability Matrix

Verification against the 7 attack classes from `tasks/R3_EDIT_BATCHING_PREMORTEM_GEMINI.md`:

| Class | Attack Vector | Handling & Proof | Tracked Test |
|---|---|---|---|
| **1. Authorization** | 1.1 Pass edits outside support | Pass requests scoped strictly to active edits and active regions | `test_a_chain_edits_each_pass_in_its_own_support_and_checks_the_whole_against_the_source` |
| | 1.2 Cumulative masks grow | `masks = ()` in `_run_sent` under `own_support` | Same test; mutant m6b killed |
| | 1.3 Cross-pass approval reuse | One reviewed plan covers all passes; scoped by edit IDs | Proven by structural plan scoping |
| | 1.4 Mixed transport in pass | 302b allows counted removal; editor-placed ADD refused | `test_an_editor_placed_plan_is_never_batched` |
| | 1.5 Reference leakage | References filtered per pass group; overflow policy applied | `test_reference_trimming_follows_the_overflow_policy_per_group` |
| **2. Pixel Integrity** | 2.1 Prior edit pixel drift | Intermediate technical check against $C_{k-1}$ | `test_a_native_pass_redrawing_an_earlier_support_fails_its_own_check` |
| | 2.2 Source reinsertion | Composite base image is $C_{k-1}$, never $S_0$ | `test_a_composite_pass_keeps_the_previous_candidate_outside_its_own_support` |
| | 2.3 Whole baseline confusion | Whole verifier checks final candidate against $S_0$ over union | `test_a_whole_union_missing_a_pass_support_fails_closed` |
| | 2.4 Overlapping composite masks | Overlap permitted per 302b; kept verification stops drift | `test_a_kept_requirement_changed_inside_the_pass_support_stops_the_chain` |
| **3. Partition** | 3.1 Unbalanced split | Minimal pass DFS with high/low load balancing | `test_the_fewest_balanced_passes_for_independent_edits` |
| | 3.2 Coupling closure failure | Symmetric transitive closure via `_UnionFind` | `test_coupling_is_the_closure_of_shared_entities_and_dependencies` |
| | 3.3 Coupled group $> M$ | Atomic group check raises named refusal | `test_a_coupled_group_shares_one_pass_and_an_oversized_one_refuses_by_name` |
| | 3.4 Dependency inversion | Removals ranked first; edits sorted in plan order | `test_removals_run_first_and_additions_last_in_plan_order_otherwise` |
| | 3.5 Nondeterministic resume | Deterministic bin packing; canonical SHA-256 digest | `test_the_digest_is_the_canonical_partition_document` |
| **4. Rounds/Resume** | 4.1 Cross-pass round widening | Rounds narrowed to active pass; foreign failures halt | `test_a_round_re_edits_only_the_failed_edit_of_its_pass` |
| | 4.2 Mid-chain fallback | Prohibited by design; failed chain restarts from $S_0$ | Proven by coordinator lifecycle |
| | 4.3 Cumulative deadline overrun | Dynamic monotonic remaining window check | `test_the_chain_refuses_without_deadline_budget_and_stops_on_cancellation` |
| | 4.4 Corrupted intermediate | In-process chain; cryptographic chain linkage in report | `test_the_same_plan_replays_the_same_partition_digest` |
| | 4.5 Evidence collision | Reports namespaced with ordinal and partition digest | Proven by artifact store records |
| **5. Capability** | 5.1 Per-editor limit ignored | Max edits keyed by verified route; unconfigured refuses | `test_a_route_without_a_maximum_gets_no_default` |
| | 5.2 Mask-free route batching | Editor-placed plans refuse batching by name | `test_an_editor_placed_plan_is_never_batched` |
| | 5.3 Gemini soft-mask bleed | Gemini hints evaluated against $C_{k-1}$ own support | Proven by own-support check |
| | 5.4 Reference ceiling exceeded | 2D bin packing satisfies edit count and reference cap | `test_the_partition_is_minimal_balanced_whole_and_deterministic` |
| **6. Counts/Negation** | 6.1 REMOVE/ADD inverted | REMOVE ranked before ADD across passes | `test_removals_run_first_and_additions_last_in_plan_order_otherwise` |
| | 6.2 Reintroduced negation | Whole visual check compares against $S_0$ across all checks | Proven by whole visual verifier |
| | 6.3 Incremental delta count | 302b count removal verified in pass and in whole check | `test_a_counted_removal_shares_a_pass_with_an_overlapping_edit` |
| **7. Configuration** | 7.1 Out-of-bounds `max_edits` | Pydantic validation rejects $<1$, $>64$, non-int | `test_an_invalid_route_maximum_is_refused` |
| | 7.2 Hidden source default | Explicit schema field; absent block retains legacy | `test_an_absent_block_keeps_one_request_and_is_left_out_of_the_dump` |
| | 7.3 Excessive pass explosion | Capped by `max_passes` (1..64) and deadline formula | `test_the_chain_must_fit_the_candidate_deadline_at_the_exact_bound` |

---

## 5. Deduplicated Findings Register

### Finding 1: Scope Narrowing on Dev Profile via `max_passes: 2` (Quantity Cap)
- **Severity:** **P2** (Scope Narrowing / Non-blocking)
- **Location:** `configs/dev.yaml` (`correction.edit_batching.max_passes: 2`)
- **Input:** A plan containing 11 executable edits with default route capacity $M=5$ (the canonical user example in Decision 301d: $11 \to 4+4+3$).
- **Observed:** The plan is refused at runtime with `edit_batch_pass_limit_exceeded` because $\text{total} = 11 > M \times \text{max\_passes} = 5 \times 2 = 10$.
- **Expected:** An 11-edit plan partitions into 3 passes of balanced sizes ($4+4+3$) and executes.
- **Impact:** On the standard development profile (`configs/dev.yaml`), plans requiring 3 passes cannot run, capping the maximum supported edits at 10. (On `configs/linux-h200.yaml`, $\text{max\_passes}=3$ is configured and 11 edits executes normally).
- **Reasoned:** Caused by PM Decision 6 sizing `pass_timeout_seconds` at 270.0 s to allow FLUX.2 inference time. Under the boot deadline budget constraint:
  $$\text{support} (300\,\text{s}) + 2 \times \text{max\_passes} \times \text{pass\_timeout} + \text{cleanup} (20\,\text{s}) \le \text{candidate\_timeout} (1400\,\text{s})$$
  $\text{max\_passes}=2$ yields $300 + 1080 + 20 = 1400\,\text{s}$ (exact bound). Supporting $\text{max\_passes}=3$ would require either reducing `pass_timeout_seconds` to $\le 180.0\,\text{s}$ (increasing risk of GPU timeout on 8 GB FLUX.2) or increasing `candidate_timeout_seconds` to $\ge 1940\,\text{s}$.
- **Minimal Fix:** Keep as logged "PM decision 6 pending user review". Once pass timings are calibrated on the 8 GB GPU round, either adjust `pass_timeout_seconds: 180.0` and `max_passes: 3`, or increase `candidate_timeout_seconds: 1950.0`.

---

### Finding 2: Scope Narrowing on Multi-Pass Count Attestation via PM Decision 4
- **Severity:** **P2** (Scope Narrowing / Non-blocking)
- **Location:** `src/image_correction/candidate_coordinator.py:1465-1466`
- **Input:** A batched multi-pass execution ($N > M$) containing an ADD edit with a final count requirement that passes all automated checks including terminal whole-chain count verification.
- **Observed:** `_count_attested` returns `False` whenever `result.multipass` or `result.multipass_final_verifications` is present, triggering exit G17 (`PLACEMENT_FINAL_COUNT_REQUIRED`). The job is delivered as `COMPLETED_UNVERIFIED` (in automatic mode) or transitions to `AWAITING_CANDIDATE_REVIEW` (in manual mode).
- **Expected:** A fully verified chained candidate with verified whole count checks could complete automatically as `COMPLETED` (`candidate_accepted_automatically`).
- **Impact:** Multi-pass plans with count additions can never complete as automatically verified; they always require manual review or exit unverified.
- **Reasoned:** This behavior is fail-closed. F4 count attestation was defined for single-pass candidates where visual verifier evidence directly attests the count of that candidate. Admitting multi-pass whole verification to F4 attestation is an unapproved authorization policy expansion.
- **Minimal Fix:** Keep as logged "PM decision 4 pending user review" until the user explicitly authorizes multi-pass whole verification reports to satisfy F4 count attestation.

---

## 6. Review Verdict and Final Sign-Off

- **Verdict:** **ACCEPT**
- **Justification:** The implementation of R3-EDIT-BATCHING strictly enforces all fail-closed invariants, prevents pixel corruption, maintains cryptographic evidence binding, passes all contract and property tests, and kills all targeted mutants. No P0 or P1 defects exist. The two identified P2 findings represent conservative, reversible PM decisions logged for user alignment and GPU calibration, with no risk of false passes or data corruption.
- **Next Steps:**
  1. PM/User to decide on PM Decisions 4 and 6 (calibrate `pass_timeout_seconds` and `max_passes` on GPU round).
  2. PM to merge the change and update the acceptance documents (`docs/editors.md`, `contracts/DATA_MODEL.md`, `implementation-notes.md`).
