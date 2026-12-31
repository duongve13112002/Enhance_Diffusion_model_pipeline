> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# Review of P-F1 / P-G4 (fd8f631c on base 8b63d33b), Sonnet 5.5, single pass

Role: independent reviewer, read-only. Requirements: R-261. Source and test edits: none. Git: read-only (`show`, `diff`, `log`).

## Step 0 (template, read-only role)

- **Unknowns:** (1) does the new typed `text_unbound` emitter fire only for items that really lost their carrier? (2) does any repair route (planner standalone, merged per-request/arm, raw fallback) still let a dropped first-reply text end trusted with count 0? (3) can G4's ledger re-derivation refuse a legitimate group (sibling construction paths)? (4) which of the 41 broad failures can the patch cause?
- **Ranked questions for the PM:** none blocking; one product question in finding F-1 (accept or fix the over-count).
- **Plan and finish line:** read task file, diff of 5 runtime and 4 test modules, sibling consumers; at most 3 probe runs (used 3: `probe_f1` 1 run, broad failure mapping 1 run, 2 residual files 1 run); verdict ACCEPT/REJECT with a coverage table. Finish line: this file written, scratch `.tmp/pfixrev/` removed.

## Verdict: REJECT (one P2 over-refusal regression, small fix; both invariants otherwise hold)

The six C09 nodes and the pre-mortem attack classes are met. The REJECT is for one concrete wrong result created by the new emitter (F-1). Everything else is P3 or clean.

## Findings

### F-1 (P2, reproduced): `text_unbound` is also emitted for text items that DID bind, so a repair that only adds `depends_on` reads "text unverified"

- **Where:** `src/image_correction/requirement_ledger.py:1707-1720` (the new `refused_items` loop) fed by `:1613-1627`.
- **Cause:** the loop marks every item index named by any `binding_*` issue. The two issues at `:1613-1618` (missing `depends_on` on a `_DEPENDENT_KINDS` item) and `:1619-1627` (flagged event without `covered_by`) are raised for an item that still falls through to the binder (`:1650-1691`) and ends in `bound`, i.e. with a real carrier. Only `:1590` (not located), `:1596` (ambiguous), `:1655`/`:1660` (dependency or carrier target unbound, `continue`) and the duplicate conflict (`:1696`) lose the carrier. A text-tagged item (`change_kind == text`, kind `identity`/`attribute`/flagged `negative`, all in `_DEPENDENT_KINDS`) with a missing `depends_on` is therefore counted unresolved although its carrier is in `TextBaseline.carriers`.
- **Probe:** `.tmp/pfixrev/test_probe_f1.py` (scratch, removed), through `test_slot.py`, `-n 0`. First reply (qwen double): `HEAD + OPEN NOW (identity, text, depends_on omitted) + DOOR`, `coverage_complete=false`; repair: the same items with `depends_on` stated (the existing `OPEN_NOW` fixture). Observed: `PROBE_B trusted True unbound 1 plan problems ('text_planner_unbound',)`; assertion `ledger.unbound_text_items == 0` failed (`1 == 0`). Expected per the P-F1 invariant ("accounted for as an identically bound carrier"): trusted, count 0, text plan `expectations`. Base 8b63d33b has no emitter, so base reads 0 here: this is a regression of the fix, not of A2.
- **Impact:** the plausible case "model forgot `depends_on` on the sign text, repair adds it" (a 2B local model is the 8 GB default) loses text verification for an exactly bound, unchanged carrier. The same applies to the merged repair (`merged_vlm_service.py:1443-1448` uses the same `text_baseline`). It fails closed (no wrong pass), but it contradicts the done check "no legitimate complete result refused" and the PM-go wording that only typo repairs without an identity link stay unverified. No tracked test covers it (the OPN/OPEN control was dropped by the PM go; the NFC and unchanged-carrier controls bind first time).
- **Minimal fix:** emit `_text_unbound` only for items that did not reach `bound`: track the bound item indices in the `:1650` loop (`first[key]` plus the `duplicate` indices) and exclude them, keeping the conflict case. Add one tracked test with the probe above (repair adds `depends_on` to a bound text item: trusted, count 0) and one that the same item with an unbound dependency target still counts 1.
- **Bug class:** emitter keyed to a refusal code instead of to the actual loss of the binding (the item is classified by the issue, not by its resolved state). **Siblings probed:** `:1590`, `:1596`, `:1616`, `:1624`, `:1655`, `:1660`, `:1696` (only `:1616`/`:1624` are wrongly counted); `text_baseline` `:2019-2030`; planner `:1520-1521`; merged `:1443-1448`.

### F-2 (P3, reasoned): conflicting duplicate marks the carrier-holding first item too

`:1712-1716` adds `duplicate[issue.item]` (the first declaration, which is the one in `bound`). A repair that drops only the conflicting second declaration keeps the first carrier identical and still reads count 2. Conservative (the first reply's own declarations disagreed) and consistent with the stated design; no fix required, record it.

### F-3 (P3, reasoned): `validate_placement` still trusts `visible_keep_indices` of a caller-built group

`observation_audit.py:2594` reads `group.visible_keep_indices` unverified; `:2575-2580` re-derive only `forbidden_indices` and `keep_indices`. A direct caller passing `replace(group, visible_keep_indices=())` with intact `keep_indices` reaches `code None` without keep evidence. The three direct callers (`reviewed_placement.py:371,1036`, `auto_reference_synthesis.py:1049`) rebuild the group from stored verdicts through `placement_proposal_groups`, and `PlacementSession` binds the issued call (`:2923`, `_check_current` `:2925`), so no production path is open (read: `reviewed_placement.py:340-371`, `auto_reference_synthesis.py:965-1049`, `audit_service.py:1008-1048`, `automatic_placement.py:478-505`). The test `test_placement_rejects_dropped_typed_keep_context` forges `keep_indices` and `visible_keep_indices` together, so it does not pin this gap; the session test does. Matches the PM go ("immutable and session-bound"). Optional: a one-line docstring on `validate_placement` stating the group must come from `placement_proposal_groups`.

### F-4 (P3, reasoned): placement refusal behaviour changed but `PLACEMENT_REVISION` is unchanged

`wp8_grounding.py:121-133` reads `observation_audit.PLACEMENT_REVISION` as the artifact identity of the C2 placement. `_validate_placement` now refuses forged context (`:2573-2580`) and `PlacementSession.parse` raises `ValueError` on a non-current call (`:2923`). Both only refuse inputs the production constructor never emits, so frozen evidence replays unchanged (all six C09 and the 214 focused tests pass). Question for the PM, not a defect: whether a revision bump is wanted for the tightened admission.

### F-5 (P3, reasoned, pre-existing and accepted): plain negative text (`requested_edit` false) is outside the invariant

`_declares_text` (`:1915-1918`) keeps the existing exclusion. A first-reply `"no text saying CLOSED"` that does not bind and that the repair drops stays trusted with count 0. This is the pre-A2 behaviour the brief retains (task file, constraints); noted so the PM sees the residual against the catalogue's "negation" class.

## Invariant checks per path (reasoned from the source, lines named)

| Path | P-F1 invariant | Result |
|---|---|---|
| Planner standalone repair `requirement_planner.py:1512-1547`, `:1747` | first-reply unresolved set carried, union with the repair's own unresolved before the hold | holds; `carry_unbound_text` is a max, never a decrease |
| Planner fallback for a schema-invalid first reply `:1860-1878` | raw bounded object counts text-tagged rows only, strict parse unchanged, carriers `None` so `repair_changes_text` holds nothing (`requirement_ledger.py:2067`) | holds; counts only, never trusts (cannot raise trust) |
| Merged per-request and arm `merged_vlm_service.py:1349-1353,1440-1474,1523`, `merged_vlm_repair.py:183-213` | baseline seeded before parse; union after the repair's own binding; carried onto both the trusted and the fallback ledger | holds for both routes; `first` valid uses `text_baseline`, `first` None uses the bounded raw object |
| Chunked/second repair | durable ledger allows one repair kind per provider (task file Step 5); lineage covered by `TextBaseline.include` at the shared hold | holds; test `test_fix1_repair_lineage_second_repair_preserves_baseline` |
| Raw object cannot bypass strict decoders | `parse_single_json_object` (byte, depth, finite, unique-key) runs first; the fallback only returns a count (`:1974-1988`); `json.dumps` of fingerprint is ASCII-safe for any decoded value | clean |

| Path | P-G4 invariant | Result |
|---|---|---|
| First / merged / chunk admission `observation_audit.py:2978,3021` → `_validate_placement` | one gate at `:2575-2580`: ordered tuple equality plus `type(...) is int` (catches `3.0`, `True`) | holds, covers all three modes |
| Group construction `:1876-1877,1899-1912` | same projection functions as validation (`:1802-1817`) | no drift possible |
| Session parse `:2920-2924` | `_check_current` before decode; callers are sequential (`automatic_placement.py:500-505`, `audit_service.py:1044-1048`) | no legitimate caller refused |
| Zero negatives | `forbidden_indices == ()` equals derived `()` | control passes (tracked test) |
| `visible_keep_indices` | session-bound only (F-3) | accepted per PM go |

## The 41 broad failures (reach of the five changed modules)

Method: probe run 2 executed 21 candidate test files (1,202 tests, `-n 2`, `--tb=short`) on the worktree: **39 failed, 1,163 passed in 184.77 s**; probe run 3 executed `test_editor_placed_plan.py` and `test_reviewed_authorizations.py`: **2 failed, 158 passed in 13.91 s**. Total 41, matching the task file's groups. No base replay was made (the PM has run 45036391896). "Reaches" means the traceback or the failing value is produced by code changed in fd8f631c; reasoned unless stated.

| Group (node file::test) | Count | Reaches a changed module? | Evidence (file:line) |
|---|---|---|---|
| `test_generation_enhancement.py` (22 nodes: references/lineage, non-mandatory addition, mixed script, strict vs additive, 5 properties, caller/VLM paths, budget, composer, partial ledger, scope allowlist x3, negation/count property, unmeasured prompt, composer lineage, duplicate check) | 22 | No (changed lines not effective) | assertions fail in `prompt_enhancement.py:385-433` (`ledger_additive_mismatch`, unchanged) on non-text kinds (`binding_changed`, `addition_bound_to_negated_entity`, `requirement_dropped`, entity vs attribute); ledgers come from `build_structured_requirement_ledger` (`prompt_enhancement.py:614`) with `unbound_text_items=0` in every printed repr; the new loop `requirement_ledger.py:1707-1720` only adds issues for `change_kind == text` items and these fixtures (fox/collar) have none |
| `test_wp8_evaluation.py::test_fork_expectation_advertises_only_proven_ledger_failure` [single/repair/reevaluation terminal] | 3 | No | `test_wp8_evaluation.py:1916`: `allowed_ledger_sources == []`, produced at `wp8_evaluation.py:2530-2531`; module only imports `CoverageVerdict, LedgerStatus` (`wp8_evaluation.py:92`) |
| `test_wp8_evaluation.py::test_fork_and_decision_files_bind_to_the_frozen_row` | 1 | No | `:1988`: `allowed_plan_sources == []`, same producer |
| `test_wp8_evaluation.py::test_main_accepted_c2_example_freezes_without_a_double` | 1 | Module yes, changed lines no | `wp8_evaluation.py:1612` refuses because `wp8_grounding.py:129-133` reads the constant `observation_audit.PLACEMENT_REVISION`, which fd8f631c does not touch |
| `test_generation_correction_adapter.py` (spy01-03, exp01) | 2 | No | `:936,970`: auto-reference stage ends `needs_review`, reason `auto_reference_negation_scope_unproven`, retrieval failure `negation_scope_unproven`; auto-reference modules unchanged, text count zero |
| `test_audit_a1_round3.py::test_merged_projection_carries_full_source_and_model_declarations` [off, required] | 2 | No | `:223` compares `merged._template_fingerprint(...)` (merged_vlm_contract) to a pinned digest; not in the changed modules |
| `test_correction_gate_prior.py::test_planner_retrieval_and_downloads_are_all_skipped_end_to_end` | 1 | Module yes, changed lines no | `:182` compares `build_structured_requirement_ledger(...).sha256` to the harness digest; text-free prompt, `unbound_text_items` omitted when 0 (`requirement_ledger.py:988`) |
| `test_planner_v7_interactions.py::test_the_one_v17_prompt_carries_both_instructions_in_the_agreed_order` | 1 | No | `:270` substring missing from the prompt text (prompt wording pin) |
| `test_planner_flag_replay.py::test_the_planner_text_puts_the_flag_on_the_negative_and_the_command_event` | 1 | No | `:83` fragment missing from `_PLANNER_SYSTEM_TEXT` (wording pin) |
| `test_requirement_reconciliation.py::test_upgraded_ledger_stays_at_review_even_with_new_hash_observations` | 1 | Module yes, changed lines no | `:75` ValueError from `RequirementLedger.upgrade_legacy_for_review` v1 branch `requirement_ledger.py:1054-1068`, an unchanged block (`git diff` hunk count 7, none in it) |
| `test_vlm_provider_neutral.py::...digest_of_each_pinned_composition...[linux-h200+arm412]` | 1 | No | `:959` profile digest pin |
| `test_hardcode_profile_migration.py::test_only_the_explicit_worker_cadence_changes_the_profile_pin[linux-h200+arm412]` | 1 | No | `:51` same digest pair as the row above (`3af14c14...` vs `1e96838d...`) |
| `test_auto_reference_off_golden.py::test_off_mode_gate_bytes_equal_the_base_bytes` | 1 | No | `:1094` golden bundle bytes |
| `test_fold_order_check.py::test_structural_case[cross-segment-taken-entity]` | 1 | No | `:405` fold decision (`edit_verb_event` fragment kept); fold code is not a changed module |
| `test_editor_placed_plan.py::test_model_facing_schema_is_byte_identical_to_the_base` | 1 | Module yes, changed lines no | `:401` placement schema hash; `observation_audit.py` diff adds no schema field (`_placement_schema` untouched); A2 task lines 756-757 already records this failure at the same line |
| `test_reviewed_authorizations.py::test_v2_authorization_exact_bytes_with_empty_a3_route_attempt_fields` | 1 | No | `:234` legacy authorization bytes (index 947 differs); A2 task line 756 records it at the same line |
| **Total** | **41** | **0 reach through a changed line** | the "module yes" rows execute only unchanged code of a changed module |

Check first on the PM's base list: the 22 generation-enhancement nodes (largest group, uses the ledger builder), then `test_correction_gate_prior` and `test_requirement_reconciliation` (ledger module). If any of these passes on base, name it back to the author; by the reading above none should.

Also checked, no failure: the literal manifest rebind (`tests/support/literal_table_inventory.json`, two `source_sha256` values) equals `sha256` of the committed `merged_vlm_service.py` blob at fd8f631c (`f670009befd6...`, measured with `git show | sha256sum`).

## Coverage table

| Dimension | Status |
|---|---|
| Correctness, P-F1 all repair routes | F-1 found; other paths clean |
| Correctness, P-G4 first/merged/chunk, retry | clean (F-3, F-4 P3) |
| Pre-mortem catalogue F1 (Unicode, negation, identity, lineage, wire, state) | each met by a tracked test or the code; NFD/NFC control binds; zero-width and case stay unbound; `OPN`→`OPEN` kept unverified by PM go |
| Catalogue inputs still ending trusted/complete/code None | only the pre-existing plain-negative exclusion (F-5) |
| Over-refusal controls | F-1 is an uncovered over-refusal; the G4 zero-negative control and the unchanged-carrier control are present |
| Raw-object counting vs strict decoders | clean (count only, strict parse first, depth/byte bound) |
| Security/secrets | clean (no network, no credential touched) |
| Evidence binding | `TextBaseline` fingerprints are internal, never authorise a quote; only the count is durable; manifest hash verified |
| Configuration audit | no operational value added; retained literals (`plan`, `requirements`, field names, ASCII JSON encoding) are `protocol-bound`; unresolved accounting `safety-bound`; clean |
| Lifecycle/cleanup | no process or GPU use; scratch removed |
| Tests and mutants | 6 mutants claimed killed (not re-run, probe budget used; reviewer sampling `not_run`, reason: 3 probe runs spent on the F-1 reproduction and the 41-failure mapping); gap: no test for F-1 |
| Docs | `contracts/REQUIREMENT_PLANNER.md:179` still describes the baseline-less case; docs are due at acceptance per decision 113 |

## Handoff

- **Current status:** REJECT on one P2 (F-1), small fix. 41 broad failures mapped: none reaches a changed line.
- **What was already done:** full diff read; all repair routes and the G4 gate traced; F-1 reproduced; 41 failures located to 16 table rows.
- **What the next agent must do:** fix F-1 at `requirement_ledger.py:1707-1720` (count only items that did not bind), add the two tests named in F-1, re-run the four changed test files and the 6 C09 nodes only; the PM compares the 41 with the base failure list.
- **What must not be repeated:** the 227-file run, the 6 C09 nodes, the G4 review (clean).
