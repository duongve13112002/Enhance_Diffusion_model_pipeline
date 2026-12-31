> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R3-COUNT-SAME-TARGET: one physical target is never counted by two removals

Implementer: `opus-count-same-target` (Claude Opus 5.5, effort high). Branch `r3-count-same-target-20261013`, base `8b52790d`. R-252, R-050, R-073 (decisions 303b, 306). Source finding: `R3_MERGE_EDITBATCH_REVIEW_CLAUDE.md` F1 (P2, false pass) plus the queued P3 items.

## Task brief (summary; full brief from the PM)

- **Objective:** close the bug class "two counted removals whose targets denote the same physical objects" (singular/plural, inflections, synonyms, different SAM texts covering one instance), plus F2, EDIT-BATCHING N1/N2, COUNT-REMOVE N1, MASKFREE N1/N2, COUNT-READING partitive comment.
- **Invariant (fail-closed, allowlist):** no physical instance is counted by two counted removals. Two counted removals of one plan either merge (306a: all change-form, Σk < M) or refuse by name.

### Research required before code

1. Which singular/plural and inflected pairs does the closed change grammar already read against each other (`count_claims.read_change`, `_change_noun`)?
2. Where are count selections minted and re-derived, and which configuration reaches both places?
3. Which mask primitives exist (`masking.py`) to measure instance identity?

### Configuration impact

- New `correction.support_preview.same_instance_min_overlap` (float, 0 < v <= 1, documented default 0.5, provisional): the fraction of the smaller SAM mask two candidates of different count regions must share to be one physical instance. Read at the mint (`register_automatic_plan`) and support assembly (`_resolve_regions`) from the same `SupportPreviewSettings`, which the stored authorization carries and replay compares to the selected configuration (`reviewed_authorizations.py:1873`). Shipped profiles with `support_preview` declare it. Changes `runtime_config_sha256` (golden repin).

## Plan

1. Grammar relation (`count_observation.reads_target`, `audit_plan.CountRemovalIdentity` / `count_removals_meet`): two removals meet when names meet (303b) or a member text reads as a change or total of the other's SAM text. Used by assembly clustering and the plan validator.
2. `_mergeable`: merge when every member is T2 and either one folded SAM text (old rule) or every member text reads as a removal of the lead's SAM text; the merged region uses the lead's text.
3. `count_removal.check_removals_distinct`: pairwise candidate identity across count regions by intersection over the smaller mask, refused `count_removal_shared_instance` at the mint (before any selection call) and at assembly. No mint-time merge (the plan is the bound artifact): **PM decision pending user review**.
4. Queued P3 items; Hypothesis properties of the invariant; tracked tests from the bug-class catalogue.

## PM addendum (decision 307)

Remove the within-removal kept-instance refusal (`bind_selection` `count_removal_kept_instance_overlap`, also reached at assembly through `_count_selection_problem`); the editor runs and the pass/whole verification decide; update the tests that asserted it (run proceeds; lost kept instance fails verification); update N087, the note index and `contracts/AUDIT_PLAN.md` if they mention it. The F1 shared-counted-instance check stays.

## Research evidence

| Question | Source | Read | Finding | Class |
|---|---|---|---|---|
| Q1 number forms the grammar folds | `count_claims.read_change`/`read_claim` (base `8b52790d`); probe `.tmp/same-target/probe2.py` (deleted) | raw | cup/cups, person/people, child/children, mouse/mice, knife/knives, "two cups"/cup read each other; "red cup"/cup, mug/cup, `cu​p`, Tasse/Tassen do not | source-verified + experiment |
| Q2 where selections are minted and re-derived | `correction_review_operator.register_automatic_plan` / `_count_selection_approval`; `support_assembly._resolve_regions`; `reviewed_authorizations.py:1873` (stored `SupportPreviewSettings` compared to config on replay) | raw | one `SupportPreviewSettings` reaches both and is bound in the authorization | source-verified |
| Q3 mask primitives | `masking.py` (`ValidatedMask.area_pixels`, decoded masks), `count_removal._decoded_masks` digest check | raw | no intersection-over-smaller primitive existed; added `shares_instance` | source-verified |
| Strict float field with range and no NaN | Pydantic 2.13.5 `StrictFloat`, `Field(gt, le, allow_inf_nan)` | raw (installed) | `true`, `'0.5'`, `.nan`, 0, 1.5 and a missing key refuse (`test_the_threshold_override_loads_from_a_profile`) | experiment |
| Property tests | Hypothesis 6.168.3 `given`, `strategies.permutations` | raw (installed) | used through the project `examples(n)` profile helper | source-verified |
| Pre-mortem | `tasks/R3_COUNT_SAME_TARGET_PREMORTEM_GEMINI.md` | raw | class mapping below | n/a |

## Configuration audit

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Non-default override or failure test | Retained-literal class |
|---|---|---|---|---|---|
| Same-instance overlap threshold | `correction.support_preview.same_instance_min_overlap` | required `StrictFloat`, 0 < v <= 1, finite; no source default; carried in the stored authorization, replay compares it | 0.5 in all 12 correction profiles (provisional, uncalibrated) | `test_the_threshold_override_loads_from_a_profile` (0.9 loads, changes `runtime_config_sha256`; 0, 1.5, .nan, true, '0.5', missing refuse); `test_assembly_reads_the_configured_threshold` (0.5/0.75 refuse, 0.9 READY); `test_every_correction_profile_declares_the_default` | configurable |
| Threshold re-validation at use | `check_removals_distinct(min_overlap=...)` | non-bool finite number in (0, 1] else `count_removal_overlap_unconfigured` | n/a | `test_an_invalid_threshold_refuses_by_name` | safety-bound (defence in depth) |
| Refusal names | `COUNT_REMOVAL_SHARED_INSTANCE`, `count_removal_overlap_unconfigured`, reused `count_removal_same_entity`, `count_removal_mask_invalid` | wire reason codes | n/a | same-target tests | protocol-bound |
| Route refusal settlement (MASKFREE N2) | none (gate mapping) | code must be in `ROUTE_ELIGIBILITY_REFUSALS`, else G14 | n/a | `test_a_route_refusal_raised_by_execute_is_named_not_ambiguous`, `test_a_route_refusal_with_an_unlisted_code_stays_ambiguous` | protocol-bound (G34) |
| Test boxes, `SIDE`, `JITTER`, `OVERLAP` | tests only | n/a | n/a | n/a | test-only |

Golden repin (`.tmp/pm-scripts/repin_golden.py <profile>...`, new digest prefixes): dev `0a66a66fb191`, linux-h200 `b941b85ead2c`, external flux2-klein-9b `41621404e100`, flux2-klein `05c5d61682c0`, r1-c06 `67d06f2bb9cf`, r1-gemini-planner `6f35ee9763c1`, r1-private-flux `6f071bf9cc46`, r1-white-mug `fd6c85f71e2a`, services/correction `f6aa1c9777de`. Justification: the only profile change is the new required key (`git diff configs`: 12 x the key plus a 2-line comment), which enters `runtime_config_sha256`.

## Pre-mortem class mapping (Gemini catalogue)

| Class | Disposition | Tracked test(s) (`test_count_removal_same_target.py` unless named) |
|---|---|---|
| 1.1, 1.2 number forms | merge to Σk | `test_number_forms_of_one_target_merge_to_the_summed_k` (cup/cups both orders, person/people, children/child, mouse/mice, knife/knives) |
| 1.3, 1.4 other languages, invisible characters | not folded by the grammar; closed by the selected-instance check | `test_selections_sharing_an_instance_refuse_by_name[identical]` |
| 2.1, 2.2, 2.3 synonym, hypernym, modifier | refuse `count_removal_shared_instance` when selections share an instance | same parametrization; synonym stays apart in `test_three_removals_merge_transitively_and_a_synonym_stays_apart` |
| 3.1 congruent pools, disjoint selections | not refused (306b); each removal reads M - k - 1, fail closed | `test_assembly_allows_a_selection_of_another_removals_kept_instance`; `test_count_removal_pairs.py` |
| 3.2 partial pool intersection | selections mutually exclusive | `test_any_pair_of_any_selection_refuses`; property `test_no_instance_is_selected_by_two_removals_property` |
| 3.3 jitter, 3.4 part-whole, 8.2 nesting | intersection over smaller mask >= threshold refuses | parametrized cases; `test_the_threshold_is_the_configured_fraction_of_the_smaller_mask` |
| 4.1 total + change | refuse `count_removal_same_entity` | `test_a_total_and_a_change_of_two_number_forms_refuse_by_name`; validator `test_the_plan_validator_refuses_two_count_regions_whose_texts_read_each_other` |
| 4.2 NEGATIVE + change | not applicable: an ALL removal is no count identity; verification M - k fails closed | none (recorded) |
| 4.3 Σk >= M | `count_removal_not_surplus` | existing `test_count_removal_merge.py` |
| 4.4 conflicting member instructions | each member requirement is verified separately; no new refusal | none (recorded) |
| 5.1, 5.2 three removals | transitive cluster; orphan synonym stays a separate removal (selected check applies) | `test_three_removals_merge_transitively_and_a_synonym_stays_apart`; F2 `test_a_cluster_met_through_another_target_refuses_unless_each_text_reads_the_lead` |
| 6.1 stale selection across passes | eliminated by selection exclusivity | covered by 3.2 tests |
| 6.2, 6.3 chain kept/stepwise | whole verification from S0 decides; EDIT-BATCHING N1 closes the lone pass-result path | `test_edit_batching_counts.py` forgery `lone_pass_result` |
| 7.1 isolated row success | prevented upstream (merge or refuse) | mint `test_the_mint_refuses_two_selections_of_one_instance` |
| 7.2, 7.3, 8.3, 8.4 | residual (verifier/SAM limits) | none (recorded) |
| 8.1 touching | not one instance below threshold | parametrized `False` cases |
| 9.x | named refusals, no fallback | mint G29 `automatic_count_removal_shared_instance`; assembly NEEDS_REVIEW |
| Conflict: pre-mortem 3(b) "no selected overlap with another removal's KEPT instance" | decision 306b/307 win: runs, verification decides | recorded here |

## Handoff (attempt 1)

### Result

- **F1 class closed:** number forms merge (306a) or refuse `count_removal_same_entity` (grammar `reads_target`, assembly clustering, plan validator); every other spelling, synonym, modifier, language or invisible-character pair is closed by `count_removal.check_removals_distinct` on the selected SAM instances at the mint (G29 `automatic_count_removal_shared_instance`, after the selection loop, before minting) and at support assembly (NEEDS_REVIEW).
- **F2:** `_mergeable` merges a cluster met through another target only when each member text reads as a removal (change < 0) of the lead's SAM text.
- **Decision 307:** `bind_selection` no longer refuses a union touching its own kept instance; the tests now assert the run proceeds and a lost kept instance fails verification.
- **EDIT-BATCHING N1:** `_count_attested` treats `chained_support` as a chain (forgery `lone_pass_result`).
- **MASKFREE N1:** `route_ineligibility` docstring qualified (support preflight passes `editor_placed_only=False`). **N2:** `CandidateRouteRefusalError` (coordinator) is the base of `CapacityOneRouteRefusalError`; an allowlisted code settles automatic G34 / human `needs_review` under its name, any other code stays G14 `candidate_outcome_ambiguous`.
- **COUNT-READING:** `_PARTITIVES` comment states the article/numeral homograph and the singular refusal.
- Docs: N087 (Plan, Selection), note index, N067 row 4.13, `contracts/AUDIT_PLAN.md`, `implementation-notes.md`. `configs/README.md` and `docs/verification.md` do not list `support_preview` keys or the kept-overlap refusal (unchanged).

### PM decisions pending user review

1. Selected-set enforcement instead of whole SAM pools (pre-mortem 3.2 versus 306b; see the Status deviation).
2. Threshold 0.5 provisional, uncalibrated on live SAM masks.
3. MASKFREE N2 human path ends `needs_review` with the route's code (automatic: G34).
4. Not committed: the brief says "commit on the branch", but the footer says never run Git commands that write `.git` (the PM commits). The conservative choice was taken. To commit: every modified file plus the untracked `tasks/R3_COUNT_SAME_TARGET_TASK.md`, `tasks/R3_COUNT_SAME_TARGET_PREMORTEM_GEMINI.md` and `tests/unit/test_count_removal_same_target.py`. Kept reports: `.tmp/same-target/{pytest-focused.log,mutants-report.txt,mutants-report-rerun.txt}`.

### Checks (each run once on the final bytes unless noted)

- `ruff check src tests scripts`: first run 6 findings (RUF022, I001, N818, C420, E501 x2), fixed; rerun: `All checks passed!`
- `ruff format --check src tests scripts`: first run `2 files would be reformatted, 845 files already formatted`, formatted; rerun: `847 files already formatted`.
- `flake8 src tests`: rc 0. `mypy --platform win32 src` and `--platform linux src`: `Success: no issues found in 278 source files`.
- pytest `-n 2` (count_removal*, count_observation*, count_claims*, observation_audit, edit_batching*, audit_plan*, candidate_coordinator, automatic_coordinator/dispatch/mode, *config*, r1_local_routes, golden, json_depth, relation_envelope, support_preview*, missing_object_placement, capacity_one_per_job): `7 failed, 6411 passed` — the 7 were golden pins of profiles not repinned in the first pass; repinned, `test_auto_reference_off_golden.py` rerun: `11 passed`.
- Golden repin: all nine pinned profiles (see Configuration audit), reason recorded in the module docstring.
- After the suite: added `test_a_member_text_reading_an_addition_of_the_lead_never_merges` (kills M7); run alone: 1 passed; ruff, format, flake8 clean on the file.

### Mutants (scratch copy `.tmp/same-target/mut`, focused tests, `-x`, deleted after)

| # | Mutant | Result | Killing test |
|---|---|---|---|
| M1 | F2 `_mergeable` `len(texts) == 1` → `>= 1` | killed | `test_a_cluster_met_through_another_target_refuses_unless_each_text_reads_the_lead` |
| M2 | N1 `chained_support` dropped from `_count_attested` | killed (first run selected no test, `-k forg`, rc 5; rerun) | `test_a_chain_its_whole_check_does_not_attest_keeps_g17[lone_pass_result]` |
| M3 | `shares_instance` `>=` → `>` | killed | `test_the_threshold_is_the_configured_fraction_of_the_smaller_mask` |
| M4 | mint check removed | killed | `test_the_mint_refuses_two_selections_of_one_instance` |
| M5 | assembly check removed | killed | `test_assembly_reads_the_configured_threshold[0.5-False]` |
| M6 | `count_removals_meet` reverse direction dropped | killed | `test_the_plan_validator_refuses_two_count_regions_whose_texts_read_each_other` |
| M7 | `_mergeable` `change < 0` dropped | survived first run; killed after the new test | `test_a_member_text_reading_an_addition_of_the_lead_never_merges` |
| M8 | threshold range check dropped | killed | `test_an_invalid_threshold_refuses_by_name[0]` |
| M9 | route-refusal allowlist dropped | killed | `test_a_route_refusal_with_an_unlisted_code_stays_ambiguous` |
| M10 | `reads_target` total reading dropped | killed | `test_the_plan_validator_refuses_two_count_regions_whose_texts_read_each_other` |

### not_run

- COUNT-REMOVE N1 two-route resume test and mutant `all`→`any`: the mint harness composes one eligible route (`len(routes_of(h)) == 1`), so `all` equals `any`; a two-route mint harness is a separate task.
- EDIT-BATCHING N2 end-to-end mint success of two removals: a native two-removal bundle cannot pass the review-authority binding (the bundle swap stops at `register_human_reviewed_plan`), so the pair mint tests stop at registration; covered up to registration plus assembly READY.
- Full suite (worktree rule; Ubuntu CI on push is canonical). Live SAM/VLM/editor runs (brief).

### Labels

- **Current status:** implementation, docs, checks and mutants done; uncommitted until the PM commits (branch `r3-count-same-target-20261013`).
- **What was already done:** everything under Result; pre-mortem catalogue mapped; golden repinned.
- **What the next agent must do:** high-risk review (evidence binding, authorization) of the delta; PM decisions 1-3 above; calibrate `same_instance_min_overlap` on live SAM masks; a two-route mint harness for COUNT-REMOVE N1 / EDIT-BATCHING N2.
- **What must not be repeated:** whole-pool shared-instance refusal (breaks 306b); the within-removal kept-overlap refusal (removed by 307); rerunning the focused suite on unchanged bytes.

## Status

- Deviation (pre-mortem class 3.2 vs 306b): the brief's "no instance counted by two removals" is enforced on the *selected* sets, because a whole-pool check refuses the 306b cases the brief keeps (another removal's kept instance). Congruent pools with disjoint selections fail closed in verification (each reads M - k - 1). **PM decision pending user review.**
- Probe: grammar folds cup/cups, person/people, child/children, mouse/mice, knife/knives, "two cups"/cup; not "red cup"/cup, mug/cup, `cu​p`, Tasse/Tassen (SAM check closes these).
