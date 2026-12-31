> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R3 CI triage of the 93 base failures (R-261 close-out)

CI run 45036391896 on base f77dbde1 failed with 93 nodes on Ubuntu and 93 on Windows (the run before, 45002694302, had 945). The node list is `.tmp/citri/nodes.txt` and the failed-test log is `.tmp/citri/failed.log` in this worktree (both copied from the PM triage folder, scratch only).

Main advances only after a green CI (decision 652), so every one of these nodes needs an owner before close-out on 2026-11-26.

## Triage

### Step 0

1. **Unknowns and failure modes.** The node export may have concatenated lines or gaps. Repeated CI summaries and worker output may duplicate nodes. The batch checkout can differ from the failing base, and a common exception can hide distinct causes.
2. **Ranked questions.** (1) Which entries reconcile to 93 unique nodes per OS? Use the CI summaries to resolve any damaged export. (2) Which assertions fail for the same reason? Compare the failure blocks and their shared fixture or source. (3) Which paths changed after the base? Check the local commit range and require review evidence before calling an expectation stale.
3. **Plan.** Reconcile the two node sets, extract targeted failure signatures, trace tests and source, and check later commits and related tests. Verify exact cluster membership and totals, record owners and risk, then remove the named scratch directory.

Both OSes reported the same **93 unique entries each** (92 failed tests and one collection error per OS), across 32 modules. The entries partition into **34 clusters**. The cluster ID keys the exact node and log-line index below. Estimated changed lines are planning estimates from the named edit sites. Audit and witness sizes remain unmeasured where they depend on evidence or per-site classification.

| ID | Ubuntu / Windows | Cause and source | CI excerpt | Class sweep (additional tests absent from the failure list) | Later batch touch | Proposed owner | Risk and scope to preserve | Fix size (lines) |
|---|---:|---|---|---|---|---|---|---|
| C01 | 24 / 24 | Missing fixture. The importer’s index helper and direct rights cases omit the reader and cloud policy required by `src/image_correction/knowledge_index.py:269–301` (`tests/unit/test_knowledge_infor_import.py:609,702,758,825`). | `store_transfer_reader_missing: configure before indexing` | `tests/unit/test_knowledge_infor_import.py:769,776` exit earlier for empty/unapproved records; `tests/unit/test_store_transfer_index.py:28` supplies a reader. | Related control only. `75da5752` added migration coverage in `test_store_transfer_index.py`; import and index paths unchanged. | LMF knowledge import fixtures | High. Projection, accent search, provenance and positive rights controls stop before stamping. | 20–45 (three fixture call families) |
| C02 | 15 / 15 | Missing fixture data. `tests/unit/test_prompt_enhancement_modes.py:84–107` assigns every entity to every dependent item. Adding a collar changes old dependencies and makes newly added items share the negation’s target. The production checks are `src/image_correction/prompt_enhancement.py:428–432,453–476`. | `'binding_changed' == 'invalid_output'` | `tests/unit/test_generation_enhancement.py:491,536,1185[global_beside_negation],1237` exercise adjacent binding/count cases. | No. | Generation enhancement labelled bindings | High. Valid rewrites, reference lineage, tokenizer and composer checks do not reach their intended paths. Supply per-item dependencies, including explicit empty bindings. | 35–75 (shared helper and affected gold data) |
| C03 | 6 / 6 | Missing fixture data. The `tags_ledger` double at `tests/unit/test_prompt_enhancement_modes.py:130–152` declares every segment as `entity`; six generated properties rely on typed count, negation, identity or detail declarations (tests at `:589–649,1255`). The comparison at `src/image_correction/prompt_enhancement.py:405–427,453–469` sees those declarations. | `assert None == 'count_changed'` | `tests/unit/test_generation_enhancement.py:1273` uses the same structural family for an allowed-detail property and is absent from the failures. `:1178` covers explicitly typed negative controls. | No. | Generation enhancement labelled properties | High. The apparent count/negation/identity acceptance is from a different input kind. The properties cannot detect true acceptance until they supply explicit gold kinds. | 25–55 (typed fixture plus properties) |
| C04 | 5 / 5 | Missing fixture argument. Five CLI invocations omit the required GPU probe timeout at `scripts/r3_e2e/run_generation_e2e.py:2195`. Parsing exits 2 before the approval or zero-digest refusal paths. | `the following arguments are required: --gpu-probe-timeout-seconds` | `tests/unit/test_r3_e2e_generation_driver.py:1265,1314` supply the flag; `test_r3_vast_job_sets.py:309,318` check the plan reader directly. | No. | Vast runner CLI refusal fixtures | High. Approval admission is unexercised across the five nodes. Supply the timeout and retain each exact refusal and no-service assertion. | 5–12 (five invocations or their shared builder) |
| C05 | 3 / 3 | Configuration audit drift. `tests/support/config_default_scan.py:292–301` and `tests/unit/test_config_hidden_defaults.py:52–79` compare a broader scan against `tests/fixtures/config_default_registry.json`. CI saw 47 unregistered defaults, 15 dead rows and 1 changed expression (`src/image_correction/config.py:11185` policy). Classify each hit individually. | `47 hidden default(s) without a row` | `tests/unit/test_config_hidden_defaults.py:82,103` check class validity and defect count independently. | Yes, scan inputs. `6eecd877` changed config and added tests; `b88a2b6f` changed the allowlist. Registry/scanner unchanged. | C12 hidden-default audit | High. A stale registry and new runtime defaults can coexist. Remove proven operational defaults and classify test-only and protocol values with evidence. | 63 findings. Final changed lines unmeasured until classification. |
| C06 | 3 / 3 | Missing fixture declarations. The terminal-success model reply at `tests/unit/test_wp8_evaluation.py:1868–1882` omits `coverage_complete` and item `atomic`. `src/image_correction/requirement_ledger.py:1601–1611` cannot derive complete coverage from that item. `src/image_correction/reviewed_ledger.py:149–167` requires COMPLETE plus NEEDS_REVIEW to use a terminal SUCCEEDED attempt. | `assert [] == ['stronger_mo...er_corrected']` | `tests/unit/test_wp8_evaluation.py:1809[complete],:1809[missing_attempt],:1809[timeout]` are absent from the failure list. | No. | WP8 terminal fork proof fixtures | High. The authorised recovery path and evidence source selection are unexercised. Build an honestly complete ledger with independently untrusted coverage. | 12–25 (shared proof fixture) |
| C07 | 2 / 2 | Stale pin candidate. The two frozen A1 projection hashes disagree after schema and payload assertions pass (`tests/unit/test_audit_a1_round3.py:219–227`). `src/image_correction/merged_vlm_contract.py:238–252` hashes shared planner text, illustrations and schema token/path. A1 identifies these exact stale v09/v10 fixture pins after the v11/v12 adapter change at `tasks/R3_AUDIT_FIX_A1_TASK.md:520,531`. That record leaves pin migration for PM review; the exact current digest witness is pending. | `'ca43fd817659...13a6a42d2f816' == 'd0198be87292...5d2365bb5dffd'` | `tests/unit/test_audit_a1_round3.py:231,238` check model coverage and projection declarations. | No. | C11 merged projection witness | High. An unexplained prompt or schema change could be pinned as intended. Reproduce the complete hash input diff in both modes. | 2 pin lines if witnessed, witness/test size unmeasured. |
| C08 | 2 / 2 | Stale expectation after reviewed change. Reader-off returns a structured drop in `src/image_correction/knowledge_auto_bundles.py:1192–1201` (`b729572c`, integrated by `bb2d2100`, decision 658). `tests/unit/test_auto_references.py:398–413` and `test_generation_pipeline_gemini.py:566–588` still expect a stale-policy exception with `expected is None`. | `DID NOT RAISE StoreTransferSetupError` | `tests/unit/test_store_transfer_reader_off.py:65,74,88` cover the deliberate split. `test_reviewed_authorization_bindings.py:433` is a different stored binding refusal. | Related only. `6eecd877` changed Claude reader settings/cutover, not the reader-off allocation path or dev profile. | LMF reader-off consumers | High. Check zero sent and the exact drop reason on both callers; preserve the configured-but-stale refusal. | 12–25 (two caller assertions and zero-send checks) |
| C09 | 2 / 2 | Missing valid fixture. `_as_external_listener` at `tests/unit/test_b3_tls_qualifier.py:1304–1325` claims to create a valid external listener for both routes. `src/image_correction/images_edit_served_evidence.py:1093–1104` rejects the settings before the managed-only provenance assertion. Decision-649 handoff `584d3031` records the two existing TLS rows. The fixture keeps the managed `worker_memory_poll_seconds` behind the projection. Both route profiles declare 0.2 s in `configs/dev.yaml:928,1086,1279`, the projection preserves the field (`config.py:3793–3805`), and the external branch refuses it through `local_execution` (`config.py:3524–3543,3758–3775`). The wrapped log does not identify the first validator error. | `its recorded listener settings are invalid` | `tests/unit/test_b3_tls_qualifier.py:1333[*-external_flag_only],:1333[*-listener_budget]` cover the adjacent refusal boundaries. | Related schema module only. The `6eecd877` config hunks concern RuntimeSettings SAM grants; LocalEditorSettings and the evidence validator are unchanged. | B3 TLS evidence fixture validation | High. Managed-only evidence admission is untested on this structurally valid-external branch. Prove the fixture passes the same projection validator, then keep the exact refusal. | 2–10 (clear retained managed cadence and validate fixture shape). |
| C10 | 2 / 2 | Configuration audit drift. `tests/support/ceiling_compare_scan.py:200–215` and `tests/unit/test_ceiling_compare_ratchet.py:61–77` disagree with `tests/fixtures/ceiling_compare_registry.json` on 778 unregistered comparisons and 51 dead sites against the scanned inputs. For example, `MAX_RESPONSE_BYTES` now has two values in the B3 scan. | `778 comparison(s) with a literal limit have no row` | `tests/unit/test_ceiling_compare_ratchet.py:80,107` check permitted classes and defect count. | Yes, scan inputs via `6eecd877`; registry/scanner unchanged. | C12 numeric comparison audit | High. Review deployment caps and actual wire limits per site; the inventory mismatch alone cannot classify 829 hits. | 829 scanner discrepancies. Final changed lines unmeasured until classification. |
| C11 | 2 / 2 | Missing fixture authority or product admission defect, cannot tell. Both adapter tests build a generation ledger and frozen bundle in `tests/unit/test_generation_correction_adapter.py:872–890` but the stage yields `negation_scope_unproven` before reuse/expiry. `src/image_correction/auto_reference_stage.py:332,414` and `auto_reference_keywords.py:115,139–144` gate keyword authority. C09 documents both results at `tasks/R3_CI_FIX_C09_TASK.md:253–255`. | `'negation_scope_unproven' == 'frozen_bundle_expired'` | `tests/unit/test_auto_reference_stage.py:319` covers unproven scope; `test_generation_correction_adapter.py:917,945` are both assigned here. | No direct path changes. The later config hunks concern named SAM grants. | A1 generation-to-edit reference handoff | High. A valid frozen bundle could be dropped, or bad scope could enter if the gate is weakened. Bind explicit polarity evidence and distinguish real reuse failures from a missing test judgment. | 15–40 (test evidence); source delta unmeasured if still red. |
| C12 | 2 / 2 | Stale historical composition pin candidate. Both paths compare decision-638 identity for `linux-h200+arm412` against the same digest. `tasks/R3_AUDIT_FIX_A1_TASK.md:383` reproduces `3af14c14…` with the old 8 GB overlay (150 s retrieval, historical validator requires 184 s). Resolver at `src/image_correction/reviewed_authorizations.py:2902`; assertions in `test_hardcode_profile_migration.py:41` and `test_vlm_provider_neutral.py:950`. Cannot tell which historical input set was approved for the failing pin. | `'3af14c14ba25...c5119ee1ed6f7' == '1e96838d76a4...12efacff6d3de'` | Other composition params such as `dev+arm412` in `tests/unit/test_vlm_provider_neutral.py:943` are absent from the failure list. | Related only. `6eecd877` changed shared Claude settings/runtime config; the arm412 overlays and two historical pins are unchanged. | C11/C34 arm412 historical composition witness | High. Preserve the historical refusal and reconstruct original composition inputs before re-pinning. | 2 pin consumers; witness size unmeasured. |
| C13 | 2 / 2 | Configuration audit drift. `tests/support/le_cap_scan.py:139–160` and `tests/unit/test_le_cap_ratchet.py:49,70` find 1,346 caps and the inventory has 310. The scanner now catches forms such as `max_length` which appear in the missing rows. | `assert 310 == 1346` | `tests/unit/test_le_cap_ratchet.py:77,99,130` check row content, budget and ceiling-free fields. | Yes, scan inputs via `6eecd877`; cap registry/scanner unchanged. | C12 bound inventory classification | High. Review all 1,036 uncategorised caps. Keep the registered scope and classify at source before adding any inventory row. | 1,036 unclassified sites. Final changed lines unmeasured until classification. |
| C14 | 2 / 2 | Stale exact wording after reviewed A2 V27 change (`cbebd5be`; `8b63d33b` covers the migrated A2 test suite and identifies these two residual pins). `src/image_correction/requirement_planner.py:1987–1997` states flag eligibility, explicit carriers and clarification in new wording; old literal strings are absent. | `ValueError: substring not found` | `tests/unit/test_planner_v7_interactions.py:99,112` keep repair flag behavior under test. | No. | A2 planner prompt contract witness | High. Assert the required V27 flag/clarification instructions, their order and schema declarations. Check whether the old swap example represented an obligation still required. | 10–20 (two wording witnesses) |
| C15 | 2 / 2 | Missing fixture setting after reviewed reader-off gate (`bab99b55`, merged in `bb2d2100`). The fixture in `tests/unit/test_store_transfer_consumers.py:149–164` enables automatic references with the reader off. `scripts/r3_e2e/preflight_check.py:2187` stops before S25’s unsafe-drop reason evaluation. | `('references', 'references_transfer_reader_off')` | `tests/unit/test_store_transfer_reader_off.py:97,119`; `test_r3_e2e_preflight.py:719` checks the adjacent gate. | Related only. `6eecd877` touched shared config/Vast overlays; preflight and the fixture are unchanged. | LMF S25 unsafe-transfer drop fixture | High. Both zero-reason policies must still reject the unsafe drop. Configure the test reader and retain the separate reader-off negative control. | 6–18 (one shared fixture) |
| C16 | 1 / 1 | Stale digest candidate, cannot tell. `tests/unit/test_auto_reference_off_golden.py:1091–1097` sees the edit review-bundle digest change before the edit outcome/no-op checks. The bundle carries gate/evidence state minted in `src/image_correction/correction_gate.py:1252`; CI contains unequal hashes without a field diff. | `'4fa370fcb445...7071aebf42d7f' == '49c757a31598...b19653a221224'` | `tests/unit/test_auto_reference_off_golden.py:853` covers profile identity; no other failed bundle-byte assertion here. | No direct path changes. | C11 auto-reference-off bundle witness | High. Decode and compare exact bundle fields; keep the no-op and no-reference checks. | 3 pins at most after witness; witness size unmeasured. |
| C17 | 1 / 1 | Configuration audit drift. `tests/support/bound_scan.py:152` feeds the comparison in `tests/unit/test_bound_scope_ratchet.py:48–64` with `tests/support/bound_scope_inventory.json`. 298 bounds/defaults lack a row including a derived `selected.max_image_bytes` at `scripts/qwen21_condition_size_compare.py` (compare call needs classification). | `298 unclassified bound(s) or numeric default(s)` | `tests/unit/test_bound_scope_ratchet.py:64,94` cover dead rows and defect classification. | Yes, shared scan inputs via `6eecd877`; inventory unchanged. | C12 bound-scope audit | High. Scanner hits include likely derived profile limits and possible actual hidden caps. | 298 unclassified sites. Final changed lines unmeasured until classification. |
| C18 | 1 / 1 | Missing fixture identity. `tests/unit/test_correction_gate_prior.py:177–187` reconstructs a structural ledger; the bundle helper uses the model-authored ledger from `tests/unit/test_auto_reference_stage.py:143,408`. The hashes differ before the gate runs. `src/image_correction/requirement_ledger.py:1457–1511` distinguishes the structural builder. | `'ebd55622d341...defaa05022f83' == 'a1b0edaaf907...4b92bc4257df3'` | `tests/unit/test_correction_gate_prior.py:104,128,140` exercise prior admission and the wrong/untrusted ledger controls. | No. | Generation-to-correction prior evidence fixture | High. The prior-ledger reuse path and no-planner/retrieval/download counters are unexercised. Bind the same explicit ledger through both artifact builders. | 5–15 (one shared identity input) |
| C19 | 1 / 1 | Stale pin after reviewed decision 658. `tests/unit/test_edit_arm_verifier.py:573,606` demands pre-change file bytes; `4e92c0b5`/`698eb953` deliberately changed `src/image_correction/claude_call_ledger.py` to support shared named-window roles (`bb2d2100`, Gemini and Sonnet). | `'d63c43c804b2...c30a34d4b503f' == 'fdcbe75ac5ef...a7ab5900d34b0'` | `tests/unit/test_edit_arm_verifier.py:223,343,606` (other stack-file params). | Yes. `6eecd877` changed the same ledger again for decisions 664/669. Remeasure on the actual candidate. | C11 / Claude budget ledger witness | High. Prove historical ledger behavior and migration invariants against the actual new code. A file hash refresh alone would discard the isolation guarantee. | 1 pin line if warranted; behavioral witness size unmeasured. |
| C20 | 1 / 1 | Stale schema digest candidate, cannot tell. `tests/unit/test_editor_placed_plan.py:398–402` hashes `src/image_correction/audit_plan.py:1009` as model-facing and stops before checking that `editor_placed` is absent from `RegionKind`. The same hash delta is documented at `tasks/R3_LABELS_637_TASK.md:168`. | `'5a3f1e3bbd1a...56eac48664196' == '34fbb4471f77...1db0b2cc58dad'` | `tests/unit/test_editor_placed_plan.py:321,327,393,405` keep placement rules separate. | No. | C11 editor-placed schema witness | High. Compare sorted schema fields and enums against the reviewed base before refreshing bytes. | 1 pin line if warranted; proof size unmeasured. |
| C21 | 1 / 1 | Possible product bug, cannot tell whether the changed contract authorises this exact result. `src/image_correction/requirement_ledger.py:2188–2212` verifies checker `taken` against all declared entities, independent of `covered_by`. The case at `tests/unit/test_fold_order_check.py:361–364` takes the cat for a hat-removal command; CI folds the event. A2 approves cross-segment carriers (`tasks/R3_AUDIT_FIX_A2_TASK.md:525`); that alone does not prove unrelated-entity agreement. | `Left contains one more item: FoldedFragment(reason='edit_verb_event'` | `tests/unit/test_fold_order_check.py:396[cross-segment-own-entity]` is the positive sibling. | No. | A2 command carrier / order-check binding | High. One unrelated entity can coincide with a valid planner carrier. Verify model evidence agreement and retain the negative obligation for conflicts. | 10–30 if an additional structured binding check is needed. |
| C22 | 1 / 1 | Missing fixture declaration. `tests/unit/test_generation_enhancement.py:882–888` sends one fox item through a helper that always sets `coverage_complete: True` (`test_prompt_enhancement_modes.py:84–107`). It reaches missing-requirement comparison at `src/image_correction/prompt_enhancement.py:414–421` instead of testing refusal for declared incomplete coverage. | `'requirement_dropped'.startswith` | `tests/unit/test_generation_enhancement.py:873` checks malformed candidate envelopes; `:439` covers changed requirements. | No. | Generation enhancement incomplete coverage fixture | High. Preserve a specific incompleteness assertion and add/retain an independent dropped-requirement check. | 4–10 (explicit incomplete reply). |
| C23 | 1 / 1 | Stale collection fixture after C34 removed `_MAX_PAGE_SIZE` in `cd343b60` (decision 315; reviewed C10 `f68ac355` establishes removal pattern). `tests/unit/test_int_ceilings.py:105–110` references it at import; `src/image_correction/knowledge_api.py:1050` bounds requests with configured `record_scan_limit`. | `has no attribute '_MAX_PAGE_SIZE'` | `tests/unit/test_r3_audit_c34.py:577,591` exercise the configured page limits. | Related schema module only. Later config hunks concern named SAM grants; knowledge API and fixture unchanged. | C12 knowledge pagination ceiling migration | High. A collection error removes the whole integer ceiling module from coverage. Restore collection and preserve native-width and configured boundary checks. | 8–20 (width inventory and explicit profile-limit checks). |
| C24 | 1 / 1 | Stale identity expectation after A1 removed spelling-based inference (`eba0ce82`, decision 628, `tasks/R3_AUDIT_FIX_A1_TASK.md:267,281`). Both test profiles allow the ID, so `src/image_correction/knowledge_curator_review.py:60–78` admits it to the PIN gate; `knowledge_curator_cli.py:428–458` and `knowledge_curator_pin.py:288` refuse the mismatched PIN fixture. | `the PIN file belongs to a different curator id` | `tests/unit/test_knowledge_curator_review.py:114,121,606` exercise explicit identity and the related decide entry point. | No. | A1 curator label authorization fixture | High. Require a real configured identity refusal and assert no PIN prompt/no write; keep the separate PIN identity mismatch test. | 5–15 (two distinct test inputs). |
| C25 | 1 / 1 | Inventory audit drift. The scanner at `tests/support/language_table_scan.py:46–92` registers collection expressions from tracked code/test fixtures. `tests/unit/test_language_table_ratchet.py:48` reports unregistered keys including `tests/unit/test_stale_evidence_638.py:26` and the other collections in the traceback. | `unregistered language table: add a row or delete it` | `tests/unit/test_language_table_ratchet.py:66,78,87` check class and language-data ratchets. | Yes, shared inputs via `6eecd877`; `75da5752`/`b88a2b6f` changed the separate literal-table inventory, not this registry. | C12 language/protocol table classification | High. Some rows are protocol/test data; classify each before deciding if a runtime language table violates decision 576. | Final changed lines unmeasured. Individual rows require classification. |
| C26 | 1 / 1 | Stale table inventory count. `src/image_correction/config.py:9635–9651` holds standalone profile schema sections, distinct from natural-language data. `tests/fixtures/language_table_registry.json:1924` binds 7; scanner counts 10 (node at `tests/unit/test_language_table_ratchet.py:55`). | `STANDALONE_OPTIONAL_SECTIONS 10 > 7` | `tests/unit/test_language_table_ratchet.py:66` validates classification. | Related only. The later config changes leave this collection unchanged. | C12 standalone schema inventory | High. Verify newly optional sections and their deployment implications before updating count. | 1 row plus a structural witness; witness size unmeasured. |
| C27 | 1 / 1 | Test integrity defect. `tests/unit/test_no_lazy_given_test_imports.py:62–84` finds function-local imports of modules defining Hypothesis tests, including `test_audit_a1_model_consumers.py:210–211`. These bypass the module-level import convention and can trigger nested-given failures. | `move to module level (nested_given)` | `tests/unit/test_no_lazy_given_test_imports.py:87,95,107` cover scanner behavior. | Yes, scan inputs. Later tests include the new window tests; reported original sites are unchanged. | C12 lazy Hypothesis helper imports | Medium. Hoist safe imports or move reusable support out of test modules when hoisting would create cycles. | 30 CI-reported import sites; ~30–70 lines if cycle-free. |
| C28 | 1 / 1 | Missing genuine v1 fixture. `tests/unit/test_requirement_reconciliation.py:70–75` relabels a current dump as v1 and removes only two fields. `src/image_correction/requirement_ledger.py:1053–1074` correctly rejects later top-level and per-item fields. | `v1 ledger contains fields outside the v1 schema` | `tests/unit/test_reviewed_authorizations.py:304` covers legacy rejection at stored authorization. | No. | A2 legacy ledger reconciliation fixture | High. Current failure masks upgraded-ledger refusal of forged observations/coverage. Use a strict authentic v1 fixture. | 10–25 (legacy fixture and refusal controls). |
| C29 | 1 / 1 | Stale pin candidate, cannot tell. `tests/unit/test_reviewed_authorizations.py:217–236` reaches exact byte comparison through `src/image_correction/reviewed_authorizations.py:3233`. Diff starts at 947 in `review_bundle_sha256` and includes nested support fields; prove fixture/bundle lineage before attributing it to serialization alone. | `At index 947 diff: b'8' != b'7'` | `tests/unit/test_reviewed_authorizations.py:241,304,1007` cover binding and v1 exact-byte control. | No direct path changes. | C11 reviewed-authorization v2 witness | High. Historical auth bytes and evidence digests must still bind exactly; compare nested payloads and preserve the compatibility boundary. | 1 fixture plus witness; final line count unmeasured. |
| C30 | 1 / 1 | Possible native sink defect. `src/image_correction/ocr_worker_core.py:124–126` uses a manual signed-C-int refusal then sends the raw profile number; `tests/unit/test_sink_caps_round2.py:162` requires the shared `wait_limits.py:77` wrapper. Source inspection shows a large configured value currently loses the worker instead of following sibling conversion behavior. | `cap the thread count with wait_limits.bounded_int32: ['ocr_worker_core.py:126']` | `tests/unit/test_sink_caps_round2.py:167,183` check the AST sink guard and known-peer coverage. | No. | C12 OCR native thread sink | High. Decide contract for overflow at the sink, retain the lower bound, and exercise the real worker bootstrap adapter with a labelled torch double. | 5–15 (sink and targeted boundary test), if wrapper semantics approved. |
| C31 | 1 / 1 | Test-source portability defect. `tests/unit/test_text_encoding_guard.py:47` catches two bare text reads at `tests/unit/test_hardcode_profile_migration.py:24` and `test_wp8_residency.py:244`. Both omit UTF-8 on fixture reads. | `name encoding='utf-8' for:` | `tests/unit/test_text_encoding_guard.py:35` exercises the detector. | No. | C12 explicit fixture encoding | Low. Two test-only paths depend on locale. | 2 lines. |
| C32 | 1 / 1 | Missing fixture parameter. The fake `terminate_process_group` at `tests/unit/test_vast_host_runtime.py:300–304` lacks `poll_seconds`, passed by `src/image_correction/vast_host.py:2230,2245`. The background TypeError leaves the grace list empty. | `got an unexpected keyword argument 'poll_seconds'` | `tests/unit/test_vast_host_runtime.py:337` covers grace arithmetic. | No. | Vast host lifecycle fixture | High. Original cleanup/grace behavior is unexercised. Accept and assert both override values in the stop double. | 3–10 (one double and exact observations). |
| C33 | 1 / 1 | Missing trusted fixture. `tests/unit/test_wp8_evaluation.py:443–462` intends a trusted-ledger audit failure but authors it through the structural builder. `src/image_correction/requirement_ledger.py:1010–1035` withholds trust without model coverage and atomicity on the round trip. With no trusted current ledger `src/image_correction/wp8_evaluation.py:2479–2501` takes the reviewed-ledger proof path and clears the advertised sources. This differs from the terminal-response fixture. | `assert [] == ['stronger_model_simulation']` | `tests/unit/test_wp8_evaluation.py:1809[nonplanner]` is a negative control for another reason; no other positive audit-failure sibling found. | No. | WP8 failed-audit fork fixture | High. Bind a complete, trusted model-authored ledger for the audit-failure branch and preserve all row/digest/simulator identity assertions. | 8–20 (shared plan-unit fixture). |
| C34 | 1 / 1 | Product/config compatibility gap. A2 changed the running placement revision to V10 (`cbebd5be`, `src/image_correction/observation_audit.py:1344`); `configs/evaluation/wp8.example.yaml:39` and `src/image_correction/wp8_contracts.py:292` still bind V09. `src/image_correction/wp8_evaluation.py:1606–1612` refuses the mismatch as designed. | `the accepted C2 revision is not the running code's revision` | `tests/unit/test_wp8_evaluation.py:757` doubles V09 and verifies the freeze branch; `test_wp8_grounding.py:526` guards code vocabulary. | No. | WP8 C2 revision qualification | High. The published accepted example cannot freeze. Establish V10 qualification and update the profile contract only with accepted evidence. Preserve V09 historical binding. | 3 identifiers plus qualification evidence; final changed lines unmeasured. |
| **Total** | **93 / 93** | | | | | | | |

### Exact node and evidence index

Prepend `tests/unit/` to each file name. Test line numbers refer to batch `0b1138de`. The final numeric pair is the Ubuntu and Windows summary line in the supplied `failed.log`. The collection entry names the module because collection did not yield a node ID. Each exact ID below belongs to both OS sets.

<details><summary>C01 · 24 per OS</summary>

- `test_knowledge_infor_import.py::test_a_class_without_text_index_is_skipped_and_counted[None-1-indexed1]` (test line 678, CI 118499 / 90004)
- `test_knowledge_infor_import.py::test_a_class_without_text_index_is_skipped_and_counted[lab_uses0-0-indexed0]` (test line 678, CI 118498 / 90003)
- `test_knowledge_infor_import.py::test_a_class_without_text_index_is_skipped_and_counted[lab_uses2-1-indexed2]` (test line 678, CI 118500 / 90005)
- `test_knowledge_infor_import.py::test_a_class_without_text_index_is_skipped_and_counted[lab_uses3-1-indexed3]` (test line 678, CI 118501 / 90006)
- `test_knowledge_infor_import.py::test_canonical_projection_still_indexes_the_import_provenance` (test line 896, CI 118519 / 90024)
- `test_knowledge_infor_import.py::test_exact_only_index_does_not_match_an_unaccented_query` (test line 655, CI 118497 / 90002)
- `test_knowledge_infor_import.py::test_folded_index_finds_each_keyword_with_and_without_diacritics` (test line 640, CI 118496 / 90001)
- `test_knowledge_infor_import.py::test_only_semantic_text_v3_indexes_the_description[canonical_json_v1]` (test line 800, CI 118503 / 90008)
- `test_knowledge_infor_import.py::test_only_semantic_text_v3_indexes_the_description[semantic_text_v2]` (test line 800, CI 118504 / 90009)
- `test_knowledge_infor_import.py::test_source_evidence_whose_class_denies_text_index_is_refused` (test line 715, CI 118502 / 90007)
- `test_knowledge_infor_import.py::test_v1_and_v2_bytes_do_not_depend_on_the_description[canonical_json_v1]` (test line 825, CI 118505 / 90010)
- `test_knowledge_infor_import.py::test_v1_and_v2_bytes_do_not_depend_on_the_description[semantic_text_v2]` (test line 825, CI 118506 / 90011)
- `test_knowledge_infor_import.py::test_v3_folds_the_words_of_a_description_second_line[CHU\u1ed0I]` (test line 871, CI 118509 / 90014)
- `test_knowledge_infor_import.py::test_v3_folds_the_words_of_a_description_second_line[chu\u1ed1i]` (test line 871, CI 118508 / 90013)
- `test_knowledge_infor_import.py::test_v3_folds_the_words_of_a_description_second_line[chuoi]` (test line 871, CI 118507 / 90012)
- `test_knowledge_infor_import.py::test_v3_folds_the_words_of_a_description_second_line[goi]` (test line 871, CI 118512 / 90017)
- `test_knowledge_infor_import.py::test_v3_folds_the_words_of_a_description_second_line[tr\u1ea7n]` (test line 871, CI 118511 / 90016)
- `test_knowledge_infor_import.py::test_v3_folds_the_words_of_a_description_second_line[tran]` (test line 871, CI 118510 / 90015)
- `test_knowledge_infor_import.py::test_v3_keeps_folder_and_locator_names_out_of_search_tokens[folder]` (test line 885, CI 118515 / 90020)
- `test_knowledge_infor_import.py::test_v3_keeps_folder_and_locator_names_out_of_search_tokens[infor]` (test line 885, CI 118513 / 90018)
- `test_knowledge_infor_import.py::test_v3_keeps_folder_and_locator_names_out_of_search_tokens[pending]` (test line 885, CI 118517 / 90022)
- `test_knowledge_infor_import.py::test_v3_keeps_folder_and_locator_names_out_of_search_tokens[sha256]` (test line 885, CI 118516 / 90021)
- `test_knowledge_infor_import.py::test_v3_keeps_folder_and_locator_names_out_of_search_tokens[unreviewed]` (test line 885, CI 118518 / 90023)
- `test_knowledge_infor_import.py::test_v3_keeps_folder_and_locator_names_out_of_search_tokens[urn]` (test line 885, CI 118514 / 90019)

</details>

<details><summary>C02 · 15 per OS</summary>

- `test_generation_enhancement.py::test_a_failing_composer_falls_back_to_the_plain_prompt` (test line 844, CI 47670 / 15828)
- `test_generation_enhancement.py::test_a_failing_composer_leaves_no_accepted_looking_lineage` (test line 1363, CI 47698 / 15856)
- `test_generation_enhancement.py::test_a_model_approved_mixed_script_detail_has_no_script_veto` (test line 454, CI 47711 / 15878)
- `test_generation_enhancement.py::test_a_non_mandatory_addition_is_accepted_and_labelled` (test line 352, CI 47707 / 15874)
- `test_generation_enhancement.py::test_a_verified_caller_prompt_uses_one_additive_ledger_call_and_no_rewrite` (test line 774, CI 47667 / 15825)
- `test_generation_enhancement.py::test_additions_inside_the_scope_allowlist_are_accepted[event_bound_to_an_original_entity]` (test line 1185, CI 47679 / 15837)
- `test_generation_enhancement.py::test_additions_inside_the_scope_allowlist_are_accepted[unbound_attribute_with_a_negation_word_residual]` (test line 1185, CI 47681 / 15839)
- `test_generation_enhancement.py::test_an_addition_may_bind_only_to_entities_that_no_original_negation_binds` (test line 1221, CI 47683 / 15841)
- `test_generation_enhancement.py::test_an_unmeasured_composed_prompt_is_never_recorded_as_fitting` (test line 1341, CI 47696 / 15854)
- `test_generation_enhancement.py::test_caller_or_vlm_without_a_caller_prompt_asks_the_role_with_references` (test line 764, CI 47665 / 15823)
- `test_generation_enhancement.py::test_references_reach_the_rewrite_call_and_their_hashes_enter_the_lineage` (test line 231, CI 47705 / 15872)
- `test_generation_enhancement.py::test_the_additive_check_also_runs_without_any_reference` (test line 370, CI 47709 / 15876)
- `test_generation_enhancement.py::test_the_budget_is_measured_on_the_composed_prompt` (test line 804, CI 47669 / 15827)
- `test_generation_enhancement.py::test_the_duplicate_check_covers_every_supplied_reference_not_only_those_sent` (test line 1391, CI 47703 / 15861)
- `test_generation_enhancement.py::test_the_strict_function_still_rejects_what_the_additive_one_accepts` (test line 511, CI 47713 / 15879)

</details>

<details><summary>C03 · 6 per OS</summary>

- `test_generation_enhancement.py::test_property_a_new_identity_is_never_a_detail` (test line 645, CI 47771 / 15937)
- `test_generation_enhancement.py::test_property_counts_are_never_added_dropped_or_changed` (test line 630, CI 47761 / 15927)
- `test_generation_enhancement.py::test_property_dropping_or_changing_an_original_requirement_is_refused` (test line 603, CI 47740 / 15906)
- `test_generation_enhancement.py::test_property_negations_are_never_added_dropped_or_swapped` (test line 615, CI 47751 / 15917)
- `test_generation_enhancement.py::test_property_no_entity_is_ever_added_beside_a_negation_or_a_count` (test line 1255, CI 47685 / 15843)
- `test_generation_enhancement.py::test_property_non_mandatory_additions_are_accepted_and_labelled` (test line 589, CI 47715 / 15881)

</details>

<details><summary>C04 · 5 per OS</summary>

- `test_r3_vast_job_sets.py::test_a_generation_run_with_an_approval_is_refused` (test line 893, CI 118523 / 90028)
- `test_r3_vast_job_sets.py::test_a_generation_run_with_the_subset_flag_and_no_approval_is_refused` (test line 830, CI 118521 / 90026)
- `test_r3_vast_job_sets.py::test_an_edit_run_without_an_approval_is_refused_before_any_service` (test line 884, CI 118522 / 90027)
- `test_r3_vast_job_sets.py::test_main_refuses_an_edit_template_with_the_closed_code` (test line 903, CI 118524 / 90029)
- `test_r3_vast_job_sets.py::test_the_subset_flag_needs_an_approval_and_does_not_skip_the_approval_check` (test line 788, CI 118520 / 90025)

</details>

<details><summary>C05 · 3 per OS</summary>

- `test_config_hidden_defaults.py::test_a_row_records_the_default_it_reviewed` (test line 70, CI 144987 / 88756)
- `test_config_hidden_defaults.py::test_every_hidden_default_is_registered` (test line 52, CI 144983 / 88752)
- `test_config_hidden_defaults.py::test_no_row_outlives_its_default` (test line 64, CI 144985 / 88754)

</details>

<details><summary>C06 · 3 per OS</summary>

- `test_wp8_evaluation.py::test_fork_expectation_advertises_only_proven_ledger_failure[reevaluation_terminal]` (test line 1809, CI 118549 / 90054)
- `test_wp8_evaluation.py::test_fork_expectation_advertises_only_proven_ledger_failure[repair_terminal]` (test line 1809, CI 118539 / 90044)
- `test_wp8_evaluation.py::test_fork_expectation_advertises_only_proven_ledger_failure[single_terminal]` (test line 1809, CI 118529 / 90034)

</details>

<details><summary>C07 · 2 per OS</summary>

- `test_audit_a1_round3.py::test_merged_projection_carries_full_source_and_model_declarations[off]` (test line 186, CI 144975 / 88744)
- `test_audit_a1_round3.py::test_merged_projection_carries_full_source_and_model_declarations[required]` (test line 186, CI 144979 / 88748)

</details>

<details><summary>C08 · 2 per OS</summary>

- `test_auto_references.py::test_the_committed_profile_refuses_the_labelled_reader_stamp` (test line 398, CI 47651 / 15818)
- `test_generation_pipeline_gemini.py::test_the_committed_profile_refuses_the_labelled_reader_stamp` (test line 566, CI 80885 / 7759)

</details>

<details><summary>C09 · 2 per OS</summary>

- `test_b3_tls_qualifier.py::test_rehashed_listener_tampering_is_refused_through_composition[flux2-klein-images-edit-external_listener]` (test line 1333, CI 144993 / 88762)
- `test_b3_tls_qualifier.py::test_rehashed_listener_tampering_is_refused_through_composition[qwen-image-2048-images-edit-external_listener]` (test line 1333, CI 144999 / 88768)

</details>

<details><summary>C10 · 2 per OS</summary>

- `test_ceiling_compare_ratchet.py::test_every_limit_is_registered` (test line 61, CI 144971 / 88740)
- `test_ceiling_compare_ratchet.py::test_no_row_outlives_its_limit` (test line 73, CI 144973 / 88742)

</details>

<details><summary>C11 · 2 per OS</summary>

- `test_generation_correction_adapter.py::test_exp01_an_expired_bundle_is_text_only_capped_and_not_retrieved` (test line 945, CI 118488 / 89993)
- `test_generation_correction_adapter.py::test_spy01_spy02_spy03_correction_never_plans_retrieves_or_downloads` (test line 917, CI 118483 / 89988)

</details>

<details><summary>C12 · 2 per OS</summary>

- `test_hardcode_profile_migration.py::test_only_the_explicit_worker_cadence_changes_the_profile_pin[linux-h200+arm412]` (test line 31, CI 118492 / 89997)
- `test_vlm_provider_neutral.py::test_the_resolved_settings_digest_of_each_pinned_composition_is_unchanged_but_for_the_rename[linux-h200+arm412]` (test line 944, CI 47788 / 15954)

</details>

<details><summary>C13 · 2 per OS</summary>

- `test_le_cap_ratchet.py::test_counts_match` (test line 70, CI 47783 / 15949)
- `test_le_cap_ratchet.py::test_every_cap_is_classified` (test line 49, CI 47781 / 15947)

</details>

<details><summary>C14 · 2 per OS</summary>

- `test_planner_flag_replay.py::test_the_planner_text_puts_the_flag_on_the_negative_and_the_command_event` (test line 76, CI 87511 / 7791)
- `test_planner_v7_interactions.py::test_the_one_v17_prompt_carries_both_instructions_in_the_agreed_order` (test line 262, CI 87512 / 7792)

</details>

<details><summary>C15 · 2 per OS</summary>

- `test_store_transfer_consumers.py::test_unsafe_transfer_drop_reaches_the_s25_preflight_gate[allowed0]` (test line 149, CI 145012 / 88778)
- `test_store_transfer_consumers.py::test_unsafe_transfer_drop_reaches_the_s25_preflight_gate[allowed1]` (test line 149, CI 145014 / 88780)

</details>

<details><summary>C16 · 1 per OS</summary>

- `test_auto_reference_off_golden.py::test_off_mode_gate_bytes_equal_the_base_bytes` (test line 1091, CI 144989 / 88758)

</details>

<details><summary>C17 · 1 per OS</summary>

- `test_bound_scope_ratchet.py::test_every_bound_is_classified` (test line 53, CI 144969 / 88738)

</details>

<details><summary>C18 · 1 per OS</summary>

- `test_correction_gate_prior.py::test_planner_retrieval_and_downloads_are_all_skipped_end_to_end` (test line 177, CI 118479 / 89984)

</details>

<details><summary>C19 · 1 per OS</summary>

- `test_edit_arm_verifier.py::test_the_ledger_code_is_the_base_code_byte_for_byte[src/image_correction/claude_call_ledger.py]` (test line 606, CI 80881 / 7755)

</details>

<details><summary>C20 · 1 per OS</summary>

- `test_editor_placed_plan.py::test_model_facing_schema_is_byte_identical_to_the_base` (test line 398, CI 47652 / 15819)

</details>

<details><summary>C21 · 1 per OS</summary>

- `test_fold_order_check.py::test_structural_case[cross-segment-taken-entity]` (test line 396, CI 47656 / 15863)

</details>

<details><summary>C22 · 1 per OS</summary>

- `test_generation_enhancement.py::test_a_partial_candidate_ledger_never_accepts_the_candidate` (test line 882, CI 47675 / 15833)

</details>

<details><summary>C23 · 1 per OS</summary>

- `test_int_ceilings.py` (test line 107, CI 145016 / 88785)

</details>

<details><summary>C24 · 1 per OS</summary>

- `test_knowledge_concept_labels_cli.py::test_an_agent_written_curator_id_in_both_profiles_is_still_refused` (test line 306, CI 145005 / 88774)

</details>

<details><summary>C25 · 1 per OS</summary>

- `test_language_table_ratchet.py::test_every_table_in_source_is_registered_and_every_row_is_real` (test line 48, CI 80917 / 7793)

</details>

<details><summary>C26 · 1 per OS</summary>

- `test_language_table_ratchet.py::test_no_table_grew_beyond_its_registered_entry_count` (test line 55, CI 87513 / 14387)

</details>

<details><summary>C27 · 1 per OS</summary>

- `test_no_lazy_given_test_imports.py::test_no_function_level_import_of_a_module_that_defines_given` (test line 76, CI 80886 / 7760)

</details>

<details><summary>C28 · 1 per OS</summary>

- `test_requirement_reconciliation.py::test_upgraded_ledger_stays_at_review_even_with_new_hash_observations` (test line 70, CI 118525 / 90030)

</details>

<details><summary>C29 · 1 per OS</summary>

- `test_reviewed_authorizations.py::test_v2_authorization_exact_bytes_with_empty_a3_route_attempt_fields` (test line 217, CI 87515 / 14391)

</details>

<details><summary>C30 · 1 per OS</summary>

- `test_sink_caps_round2.py::test_every_torch_thread_count_goes_through_the_c_int_cap` (test line 162, CI 87676 / 14389)

</details>

<details><summary>C31 · 1 per OS</summary>

- `test_text_encoding_guard.py::test_no_bare_text_read_or_write_in_the_project` (test line 47, CI 47786 / 15952)

</details>

<details><summary>C32 · 1 per OS</summary>

- `test_vast_host_runtime.py::test_terminate_grace_override_reaches_the_overrun_stop` (test line 296, CI 145009 / 88782)

</details>

<details><summary>C33 · 1 per OS</summary>

- `test_wp8_evaluation.py::test_fork_and_decision_files_bind_to_the_frozen_row` (test line 1927, CI 118559 / 90064)

</details>

<details><summary>C34 · 1 per OS</summary>

- `test_wp8_evaluation.py::test_main_accepted_c2_example_freezes_without_a_double` (test line 770, CI 118528 / 90033)

</details>

### Steps

- Step 1 reconciled all eight shard summaries with both exports. Each OS has 93 unique entries, and each printed the shard-4 collection error twice.
- The apparent concatenation in the initial display did not occur in the raw node export. Both raw sets matched their CI summaries with zero missing or extra IDs.
- Step 2 traced failing assertions to fixtures, production gates, scanner inputs and history. The investigation used base `f77dbde1` and worktree `0b1138de`.
- Later touch is a source diff finding. An unchanged direct path is not a replay result; shared-schema or scanner changes are called out separately.
- Step 3 checked that each CI entry appears in one cluster and that cluster counts descend. The index retains both OS log positions and the test definition for every entry.
- The risk column flags affected product coverage per node through its cluster. The 91 high-risk entries per OS include missing coverage and unresolved evidence, and are not 91 reproduced product defects.

## Completion report

- **Work completed** — Added the R-261 ownership table and complete evidence index to this task file. The table distinguishes observed failures from reasoned causes and unmeasured fixes.
- **Result and evidence** — `python -B -I .tmp/citri/extract.py --extract` reconciled 93 export and 93 summary entries on each OS; `python -B -I .tmp/citri/validate.py` checked equality, disjoint membership and count order across 34 clusters and 32 modules. Both used the project interpreter. Original CI evidence is unit/contract and source audit, with one collection error per OS. `git diff --name-only f77dbde1 HEAD -- src tests configs scripts prompts tools` listed 19 later files; `git merge-base --is-ancestor fd8f631c HEAD` returned 1, so the separately tracked P-F1/P-G4 branch was not counted as a batch change.
- **Important changes and reasons** — Cluster sizes use one collection entry per OS. Named ownership is proposed. The review-bundle, authorisation, historical profile and schema pins require a witness before any refresh. The closest existing controls are named where no additional affected assertion appeared in the failure list.
- **Problems, risks and remaining work** — 0 pytest probes, mutations, Ruff checks, live CPU/GPU/cloud runs or candidate reruns. These are `not_run` for the read-only scout. The original CI remains red. Fix estimates are scoped to the named sites; no repair was attempted.
- **Scratch cleanup** — The host PreToolUse hook refused the scoped PowerShell deletion as "tool input refused by host policy." Cleanup is blocked. The seven files in `.tmp/citri/` total 41,384,000 bytes, including 13,012,472 bytes of scout-created scratch. The persisted report was verified before the deletion attempt.

### Research evidence

| Question | Source | Read | Finding | Class |
|---|---|---|---|---|
| Which entries failed and where? | CI 45036391896, base `f77dbde1`, eight shard summaries in the supplied log | Targeted summary and traceback excerpts | 92 unique failed test IDs and one unique collection entry per OS. The duplicate collection messages are Ubuntu 145016–145017 and Windows 88785–88786. | experiment (recorded CI) |
| Which fixtures, validators or pins produced the assertions? | Exact source and test definitions in the cluster table/index, worktree `0b1138de` | Source | The risk column identifies failures that stop before the intended assertion and flags unresolved product behavior. No new external API is used. | source-verified |
| Which changes are in the batch? | Local commit range `f77dbde1..0b1138de`; tracked A1, A2, C09 and LMF records | Commit diffs and task records | Direct and shared dependencies are noted per cluster. The separately tracked P-F1/P-G4 commit is not an ancestor. | source-verified |

Local recall used the scratch database with the queries `C09 C11 C12 planner CI`, `enhancement negation binding reviewed`, and `store transfer reader off`.

### Configuration impact and audit

None. This scout changes only the report. The C12 rows identify observed audit failures and do not classify their runtime values on behalf of implementers.

## Handoff

- **Current status** — Triage verified. Scratch cleanup is blocked by the host hook. CI 45036391896 is red on both OSes.
- **What was already done** — Reconciled all 93 entries per OS into 34 clusters with exact node IDs, source anchors, risk, later batch touches and proposed owners.
- **What the next agent must do** — Route the named owners. Validate the intended behaviors after the fixture repairs, resolve the product and authorization findings, and establish byte-exact witnesses for C11 before refresh. Run merged CI at the release gate. The PM owns cleanup of the seven remaining scratch files through an authorized cleanup path.
- **What must not be repeated** — Count xdist collection duplicates as separate nodes, re-pin unexplained bytes, weaken refusal/coverage checks, or treat this base run as candidate evidence.

## Worker completion

- [x] Changes: Added the R-261 triage table, exact node index, and handoff to this task file.
- [x] Checks: Verified 93 unique entries per OS across 34 disjoint clusters. Zero pytest probes ran.
- [x] Cleanup: Recorded the host policy refusal. Seven files totaling 41,384,000 bytes remain in `.tmp/citri/`.
- [x] Remaining: The PM owns authorized scratch cleanup and assignment of the proposed fixes. Merged CI must pass before main advances.
