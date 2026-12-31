> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R3 T93-GEN: generation-enhancement fixture clusters C02, C03, C22 (R-261 close-out)

Source: [CI triage](R3_CI_TRIAGE_93_TASK.md) clusters C02 (15 nodes), C03 (6), C22 (1) per OS, base CI 45036391896. All three are classified "missing fixture data": the shared doubles in `tests/unit/test_prompt_enhancement_modes.py:84-107` (every entity bound to every dependent item, `coverage_complete: True` always) and `:130-152` (`tags_ledger` declares every segment `entity`) no longer give the production checks in `src/image_correction/prompt_enhancement.py:405-476` the inputs the tests mean to exercise.

Goal: each of the 22 nodes reaches the assertion it was written for, with honest typed fixtures, and passes; no assertion weakened, no production refusal relaxed.

## Step 0 (decision 336)

### Unknowns and failure modes

- The triage lists 15 C02, 6 C03 and 1 C22 failures per OS. Those results are historical CI evidence. Local pass counts and mutant kills are unmeasured until the build turn.
- C02 fixtures can still hit the wrong clause if inserting an item shifts a positional dependency, a negation and a new detail share a target, or a count test loses its real target. C03 needs fixture-declared kinds on the original and candidate, including property cases with generated values. In C22, omitting an item alone leaves a complete declaration and exercises requirement loss.
- Changing a shared helper's default can change unrelated fixtures and ledger digests. Preserve existing behavior for callers outside the repair and inspect their assertion intent. Local timing, test-slot availability and CI outcomes remain unmeasured.
- A host hook rejected compound read commands. The triage, targeted symbol searches and import scan supplied the sources below. Recall was not run in this plan-only turn. Its default build writes under the out-of-scope `.tmp/pm-state/`.

### Ranked questions and proposed answers

1. If an honest fixture still misses the existing assertion, is the node in scope? Stop on that node and report the observed reason and production file and line as a possible product defect.
2. How should callers express fixture meaning? Use one shared builder with explicit kinds, per-item dependencies (including empty bindings), and coverage. Give targeted callers an explicit path that preserves unrelated callers' existing inputs.
3. How should the class sweep be demonstrated within the run budget? Use the single two-module foreground run for all in-module siblings and a source sweep for external users. Record any external suite outside the run budget as `not_run`.

### Research evidence

| Question | Source | Material read | Finding | Class |
|---|---|---|---|---|
| Which nodes and neighboring checks are in scope? | [CI triage, base 45036391896](R3_CI_TRIAGE_93_TASK.md#L17), [C02](R3_CI_TRIAGE_93_TASK.md#L88), [C03](R3_CI_TRIAGE_93_TASK.md#L108), [C22](R3_CI_TRIAGE_93_TASK.md#L244) | Triage rows and node lists | The three lists total 22 nodes per OS. | Experiment (recorded CI) |
| Where is the fixture's meaning consumed? | [Fixture definitions](../tests/unit/test_prompt_enhancement_modes.py#L84), [ledger comparison](../src/image_correction/prompt_enhancement.py#L385), [payload schema](../src/image_correction/requirement_ledger.py#L1282) | Local symbol and caller search, triage source review | The schema has an explicit coverage declaration and typed dependency fields. The comparison distinguishes count, dropped requirements and changed bindings. | Source-verified |

### Configuration impact

None. The approved scope would change test-owned data and fixture construction. Kinds, dependencies and coverage declarations are test-only literals. Runtime code, profiles, schemas and operational values are outside scope.

### Plan and finish checks

1. After PM approval, trace the 22 exact node IDs from the triage through the shared builders and the existing assertions. Repair C02 with explicit per-item bindings, C03 with explicit count, negation, identity and detail kinds, and C22 with `coverage_complete=False`. Preserve the separate requirement-drop check and all expected reasons. Keep changes in the two target test modules and this task record.
2. Compare the resulting fixtures with the passing triage siblings in `test_generation_enhancement.py` at 439, 491, 536, 873, 1178, 1185[`global_beside_negation`], 1237 and 1273. Recheck all other call sites in both target modules, including the tagged-ledger calls in `test_prompt_enhancement_modes.py` at 631, 636, 652, 691, 726, 728, 731, 734 and 737. Record file and line for each call site and its change disposition. The initial import sweep found these external consumers, all planned to stay unchanged.

   | External file under `tests/unit/` | Import line | Planned disposition |
   |---|---|---|
   | `test_claude_escalation.py` | 127 | Preserve reply and trusted-ledger inputs. |
   | `test_claude_ledger_recheck.py` | 48 | Preserve reply and trusted-ledger inputs, including its own incomplete reply. |
   | `test_enhancer_image_references.py` | 32 | Rewrite-only import. |
   | `test_merged_vlm_prompt_enhancer.py` | 47 | Preserve reply, tagged-ledger and trusted-ledger inputs. |
   | `test_model_text_enhancement.py` | 14 | Preserve tagged-ledger inputs. |
   | `test_model_text_user_parity.py` | 14 | Preserve tagged-ledger inputs. |
   | `test_r3_gen_enhance_deadline.py` | 76 | Preserve reply inputs and its explicit binding adaptation. |
   | `test_vlm_gaps_1a_enhancement.py` | 59 | Preserve reply, tagged-ledger and trusted-ledger inputs. |
   | `test_vlm_selection.py` | 54 | Preserve the aliased reply inputs. |

3. Use one foreground `.tmp/t93gen/run.ps1` invocation of the root `test_slot.py` with the canonical interpreter, asserted worktree import origin, worktree-local temp paths, `-n 2` and `-p no:cacheprovider`. Run both target modules. Quote the summary counts and name all 22 passing node IDs from the output. Confirm the triage siblings pass with their intended assertions. Account for `config_profiles`, `test_config_key_effect`, `test_evidence_hash_scopes`, `test_json_depth`, `digest_pins` and `changed_module_importers` in the build evidence, distinguishing source sweep from executed tests.
4. Use the limiter for three focused scratch-copy mutants covering blanket binding, entity-only typing and forced complete coverage. Count a kill only when the intended assertion fails. Run Ruff lint, Ruff format check and flake8 on the changed test files. Quote actual results, record the test-only configuration audit, and remove owned scratch. Leave the patch uncommitted for PM integration and green CI.

### Handoff

- **Current status** — Step 0 written, awaiting PM approval for the build.
- **What was already done** — Read the triage node lists and located the fixture definitions, comparison paths and external helper imports. Tests, lint and mutants are `not_run` at this gate.
- **What the next agent must do** — Build the typed fixtures after approval, complete the class sweep, measure the 22 nodes and three mutant kills, and record the results.
- **What must not be repeated** — Avoid blanket dependencies, entity-only declarations for typed properties, and a complete declaration for the incomplete case. Preserve production checks and expected assertions.

## Steps

1. Added one fixture payload builder with explicit kinds, positional bindings and coverage. Existing callers can keep the original arguments.
   The default reply keeps key order and serializes dependency tuples as the same JSON arrays. Default tagged-ledger payloads keep their entity kinds and omit the same fields.
2. Applied explicit declarations to the C02, C03 and C22 cases and the related count and scope siblings.
   Preserved all existing assertions. The counted relation now describes apples on the table and names apples as its dependency.
3. Checked both changed Python files with Ruff lint, Ruff format and flake8.
   Final exits were 0, 0 and 0. Ruff format printed `2 files already formatted`.
4. Ran the approved two-module suite on Windows through the canonical limiter with two workers.
   Pytest reported `165 passed in 92.96s (0:01:32)`; all 22 triage nodes and all 23 sibling cases passed.

### Class sweep

Line numbers refer to the patched files under `tests/unit/`. A line with several calls is listed once. External callers keep their current fixture inputs and are `not_run` under the approved two-module scope.

| File | Call sites | Disposition |
|---|---|---|
| `test_generation_enhancement.py` | `reply` 231, 798, 905 | Forward opt-in bindings, use collar bindings, or declare incomplete coverage. |
| Same | `reply` 808, 915 | Unchanged. Complete comparison control and timeout control. |
| Same | `collar_script` 240, 360, 378, 464, 502, 787, 832, 835, 870, 1381, 1402, 1430 | Explicit bindings. |
| Same | `collar_script` 257, 265, 314, 345, 448, 493, 513, 847, 925, 1229 | Unchanged defaults. Their checks concern reference/caller admission, changed values, strict comparison, timeout or scope rejection. |
| Same | `trusted_ledger` 503, 522, 553, 1219, 1220, 1254, 1256, 1272 | Explicit bindings, including the two original targets in the swapped-binding check. |
| Same | `trusted_ledger` 211, 334, 370, 494, 521, 540, 727, 733, 927, 1210, 1211, 1230, 1338, 1466 | Unchanged. The single-entity clean original still binds its attribute to the fox. |
| Same | `tags_ledger` 582, 585 | Unchanged. Existing NFC and comparison inputs. |
| Same | `tags_ledger` 605 and `declared_tags` 618, 619, 630, 631, 633, 643, 644, 645, 658, 659, 660, 670, 671, 1296, 1298, 1304, 1305, 1316, 1317 | Explicit kinds and dependencies. |
| `test_prompt_enhancement_modes.py` | `reply` 148, 370, 386, 403, 421, 443, 507, 525, 526, 578, 594, 608 | The ledger adapter forwards the optional bindings at 148. Existing assertions and inputs are unchanged. |
| Same | `trusted_ledger` 279, 393, 514, 623, 642, 654, 655, 724 | Unchanged. |
| Same | `tags_ledger` 658, 663, 679, 718, 753, 755, 758, 761, 764 | Unchanged. Identity, normalization and exact comparison still use entity declarations. |
| `test_claude_escalation.py` | `trusted_ledger` 1629 and `reply` 1643, 1695, 1715, 1729, 1747, 2757 | Unchanged. |
| `test_claude_ledger_recheck.py` | `trusted_ledger` 107 and `reply` 71, 129, 159, 202, 235, 248, 258, 281, 314 | Unchanged, including its own incomplete reply. |
| `test_enhancer_image_references.py` | Import 32 | Rewrite only. Unchanged. |
| `test_merged_vlm_prompt_enhancer.py` | `tags_ledger` 83, 303, 366, 567, `trusted_ledger` 85, 220, 590 and `reply` 190, 212 | Unchanged. |
| `test_model_text_enhancement.py` | `tags_ledger` 51 | Unchanged. |
| `test_model_text_user_parity.py` | `tags_ledger` 21, 86 | Unchanged. |
| `test_r3_gen_enhance_deadline.py` | `reply` 227 and `collar_script` 472, 493, 523, 1124, 1148, 1196, 1205, 1255, 1271, 1331, 1368 | Unchanged, including its explicit dependency adaptation. |
| `test_vlm_gaps_1a_enhancement.py` | `trusted_ledger` 424, 768, 836, `reply` 436, 480, 553, 579, 615, 669, 786, 801 and `tags_ledger` 499 | Unchanged. |
| `test_vlm_selection.py` | `model_reply` 276 | Unchanged alias call. |
| `test_merged_vlm_generation_wiring.py` | `GenHarness` import 77 | Indirect importer. Harness inputs are unchanged. |

## Completion report

- **Work completed** — Updated the model doubles in `tests/unit/test_prompt_enhancement_modes.py` and supplied explicit declarations in `tests/unit/test_generation_enhancement.py`. The patch is uncommitted.
- **Result and evidence** — `powershell -NoProfile -File .tmp/t93gen/run.ps1 -Phase Checks` ran `ruff check`, `ruff format --check` and `python -m flake8` on both changed modules. All three exited 0. Exact Ruff format output was `2 files already formatted`.
- **Windows CPU unit and mock contract** — One foreground `powershell -NoProfile -File .tmp/t93gen/run.ps1` exited 0. The canonical `test_slot.py` admitted the Python 3.12.10 preflight, which verified `src/image_correction/__init__.py` under this worktree. The launcher used `pytest -v -n 2 -p no:cacheprovider --hypothesis-profile=ci`, the worktree `src` for both import paths, and worktree scratch for process temp and basetemp. The output reported `165 passed in 92.96s (0:01:32)`, comprising 126 generation and 39 prompt-mode tests.
- **Problems and remaining work** — The three-mutant foreground launcher is waiting for the shared slot. No mutant result has been recorded. Both-platform CI is `not_run`.
- **Named test sets** — `changed_module_importers` received the source sweep above. The `config_profiles`, `test_config_key_effect`, `test_evidence_hash_scopes`, `test_json_depth` and `digest_pins` suites were `not_run` under the approved test-only, two-module run scope.
- **Cleanup** — Verification scratch is in use by the waiting foreground launcher.

### Triage node outcomes

| Cluster | Node ID | Outcome |
|---|---|---|
| C02 | `tests/unit/test_generation_enhancement.py::test_a_failing_composer_falls_back_to_the_plain_prompt` | PASSED |
| C02 | `tests/unit/test_generation_enhancement.py::test_a_failing_composer_leaves_no_accepted_looking_lineage` | PASSED |
| C02 | `tests/unit/test_generation_enhancement.py::test_a_model_approved_mixed_script_detail_has_no_script_veto` | PASSED |
| C02 | `tests/unit/test_generation_enhancement.py::test_a_non_mandatory_addition_is_accepted_and_labelled` | PASSED |
| C02 | `tests/unit/test_generation_enhancement.py::test_a_verified_caller_prompt_uses_one_additive_ledger_call_and_no_rewrite` | PASSED |
| C02 | `tests/unit/test_generation_enhancement.py::test_additions_inside_the_scope_allowlist_are_accepted[event_bound_to_an_original_entity]` | PASSED |
| C02 | `tests/unit/test_generation_enhancement.py::test_additions_inside_the_scope_allowlist_are_accepted[unbound_attribute_with_a_negation_word_residual]` | PASSED |
| C02 | `tests/unit/test_generation_enhancement.py::test_an_addition_may_bind_only_to_entities_that_no_original_negation_binds` | PASSED |
| C02 | `tests/unit/test_generation_enhancement.py::test_an_unmeasured_composed_prompt_is_never_recorded_as_fitting` | PASSED |
| C02 | `tests/unit/test_generation_enhancement.py::test_caller_or_vlm_without_a_caller_prompt_asks_the_role_with_references` | PASSED |
| C02 | `tests/unit/test_generation_enhancement.py::test_references_reach_the_rewrite_call_and_their_hashes_enter_the_lineage` | PASSED |
| C02 | `tests/unit/test_generation_enhancement.py::test_the_additive_check_also_runs_without_any_reference` | PASSED |
| C02 | `tests/unit/test_generation_enhancement.py::test_the_budget_is_measured_on_the_composed_prompt` | PASSED |
| C02 | `tests/unit/test_generation_enhancement.py::test_the_duplicate_check_covers_every_supplied_reference_not_only_those_sent` | PASSED |
| C02 | `tests/unit/test_generation_enhancement.py::test_the_strict_function_still_rejects_what_the_additive_one_accepts` | PASSED |
| C03 | `tests/unit/test_generation_enhancement.py::test_property_a_new_identity_is_never_a_detail` | PASSED |
| C03 | `tests/unit/test_generation_enhancement.py::test_property_counts_are_never_added_dropped_or_changed` | PASSED |
| C03 | `tests/unit/test_generation_enhancement.py::test_property_dropping_or_changing_an_original_requirement_is_refused` | PASSED |
| C03 | `tests/unit/test_generation_enhancement.py::test_property_negations_are_never_added_dropped_or_swapped` | PASSED |
| C03 | `tests/unit/test_generation_enhancement.py::test_property_no_entity_is_ever_added_beside_a_negation_or_a_count` | PASSED |
| C03 | `tests/unit/test_generation_enhancement.py::test_property_non_mandatory_additions_are_accepted_and_labelled` | PASSED |
| C22 | `tests/unit/test_generation_enhancement.py::test_a_partial_candidate_ledger_never_accepts_the_candidate` | PASSED |

The same suite output reports 23 passed cases across the eight sibling checks. These cover the changed or dropped original requirement, detail beside an unchanged count, swapped bindings, unusable candidate envelopes, typed scope refusals, `global_beside_negation`, duplicate counts, and the unbound non-entity detail beside a count or negation.

### Configuration audit

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Non-default override test and refusal test | Retained-literal class |
|---|---|---|---|---|---|
| Gold requirement kinds | None, fixture data | Existing planner payload schema | None | C03 assertions passed; entity-only mutant pending | test-only |
| Gold per-item dependencies, including empty bindings | None, fixture data | Existing planner payload and ledger schema | None | C02 and count/scope sibling assertions passed; blanket-bindings mutant pending | test-only |
| Explicit incomplete declaration | None, fixture data | Existing planner payload and candidate trust gate | None | C22 assertion passed; forced-complete mutant pending | test-only |

### Handoff

- **Current status** — Suite passed. Mutation launcher is queued at the test limiter.
- **What was already done** — Fixture patch, caller source sweep, lint and formatting checks, origin preflight, and the one two-module suite.
- **What the next agent must do** — Collect the three mutant results when the original launcher is admitted, then remove the owned scratch.
- **What must not be repeated** — Preserve the explicit fixture declarations and existing assertions. Reuse the passing static checks on the same files.

## Worker completion

- [x] **Changes** — Implemented the approved test-only fixture repair and documented the caller sweep.
- [x] **Checks** — Ruff lint, Ruff format and flake8 exited 0. The two-module run passed 165 tests.
- [x] **Cleanup** — Keep the owned scratch while the original mutant launcher is queued.
- [x] **Remaining** — Measure three mutant kills and remove verification scratch after the launcher exits.
