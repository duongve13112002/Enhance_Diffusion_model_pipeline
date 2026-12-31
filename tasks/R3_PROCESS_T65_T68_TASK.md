# T65 to T68 and the stale markers (decisions 1230, 1231)

Branch `cloud/process-t65-t68`, cut from `r3-batch-20261011` at the audit head. Order: T65, T66, T67, T68, markers. Configuration impact: `None`, because no file under `src/`, `configs/` or a service changes behaviour; only tests, test support, process tools and documents change. Research required before code: `None`, because every tool and format touched is project-owned.

## T65: inventories keyed by symbol name

Finish line: a new unregistered table or literal is still refused (tracked tests), and moving a registered symbol by some lines or editing an unrelated line of its file fails no test.

| Inventory | Key now | What went |
|---|---|---|
| `tests/fixtures/language_table_registry.json` | file + symbol; `occurrences` for a name assigned more than once | frozen statement and owner digests (`R3_T93_RATCHET_SLICES.json`, now in the archive folder) |
| `tests/support/literal_table_inventory.json` | file + scope and symbol + kind + every entry (95 rows migrated; an entry that is not a string is listed by its source, a call by its name) | `source_sha256` |
| `tests/fixtures/bound_scope_review.json` | unchanged (scope and field) | `call_sha256` (352 rows) |
| `tests/support/le_cap_inventory.json` | unchanged (file, scope, field, value) | the witness of the owner of the call |

- `tests/support/ratchet_witnesses.py` is removed. `tests/support/ast_bindings.py` stays, because `tests/unit/test_client_failure_codes.py` uses it; its own cases moved to `tests/unit/test_ast_bindings.py`.
- Accepted limit: a changed VALUE under the same symbol and the same entries no longer asks for a new review, nor does a language table whose words change while its entry count stays the same. An added, removed or renamed gate entry, symbol or table does, and so does any other entry count of a language table. That is the meaning of "keyed by symbol name".
- Refusal tests: `test_a_new_table_in_a_registered_file_is_refused`, `test_a_removed_or_resized_table_is_refused` (`test_language_table_ratchet.py`); `test_a_renamed_or_extended_table_needs_a_new_review`, `test_a_planted_window_table_in_the_real_claude_settings_is_unreviewed` (`test_literal_table_scan.py`).

## T66: short brief form

Finish line: a brief of `Kind: short`, `Goal`, `Finish line`, `Scope` and the footer passes `brief_lint.py`; the same brief with a runtime path is refused; every other kind keeps its full field list.

- The scope is a fail-closed allowlist (`SHORT_SCOPE_AREAS`: `docs`, `tasks`, `tests`, `tools/agent-workflow`, or a Markdown file at the root). `src`, `configs`, `prompts`, `contracts`, `scripts` and dependency files need the full form.
- `Git` and `Environment` may be left out of the short form: footer rule 2 and the launcher enforce both. When present they are checked.
- The three new lines are fields only in a short brief, so `Goal:` or `Scope:` in another message stays prose.

## T67: dependency scan of `wp8_*`

Finish line: the scan below exists; the nine modules go only if no gate evidence, stored report, hash scope or committed profile depends on them. **Result: not removed.** Committed profiles, a runtime importer, a run gate and two whole-package hash scopes depend on them.

| Kind | What depends on `src/image_correction/wp8_*.py` (9 modules, 14,923 lines) |
|---|---|
| Committed profiles | `configs/evaluation/wp8.example.yaml` and `configs/evaluation/wp8-rubric.yaml` (strict models `WP8Settings`, `WP8Rubric`; the rubric is bound by `scoring.rubric_sha256`); `configs/preflight/wp8_editor_comparison.example.yaml` |
| Hash scope of its own | `wp8_evaluation.implementation_closure` hashes every `image_correction` module, `scripts/wp8_editor_comparison.py` and the prompts into each run's freeze record; later phases, `seal_run` and the report validate it |
| Stored reports | `runs/r2-editor-comparison/wp8-final-{d,e,q}` ([N031](../docs/note/N031-r2-editor-runtime-pins.md)). They are historical: `load_frozen_run` refuses a freeze whose closure differs from the current code, and the package changed after them (`wp8_residency.py`, decision 636), so only a checkout of their own commit can validate them. The served reports under `runs/r2-final/20261006-031449/*-images-edit/` are read by `images_edit_served_evidence.py`, not by WP8. `runs/` is not in Git, so no content was read here |
| Shared evidence hash scopes | `reviewed_placement.placement_implementation_sha256` hashes every module of the package, so a removal, like any source edit, makes stored placement proposals stale. The named lists in `flux2_private_http.py`, `qwen21_qualification.py`, `images_edit_served_evidence.py` and `tests/unit/test_evidence_hash_scopes.py` hold no `wp8_*` module |
| Runtime importer | `src/image_correction/knowledge_curator_import.py:104` (`WP8ContractError`, `load_strict_yaml`) |
| Run gate | `src/image_correction/gpu_preflight.py:130` (`wp8_editor_comparison` run kind) and `scripts/wp8_editor_comparison.py` |
| Requirement and procedures | R-254 names the WP8 generation deadline and slowdown factor as required profile fields; `docs/architecture.md`, `docs/gpu-execution.md`, `docs/editors.md`, `tests/CPU_GPU_TEST_PLAN.md`, `configs/README.md` and `scripts/README.md` describe the run |
| Tests | 13 WP8 test files, 18 other test files that import a WP8 module or test helper, `tests/support/residency.py`, and files that only name WP8 (for example `test_gpu_preflight.py`, `test_float_ceilings.py`, `tests/unit/ceiling_free_int_fields.py`, `scripts/ci_shard_weights.json`) |
| Registries | `config_effect_allowlist.py`, `le_cap_forwarding.json`, `le_cap_inventory.json`, `bound_scope_*.json`, `ceiling_compare_*.json`, `language_table_registry.json`, `literal_table_inventory.json`, `r3_depth_inventory.json`, `stale_evidence_638.json` |

Apart from the strict YAML loader, everything above serves only the WP8 comparison itself. Question for the owner: may the WP8 editor-comparison capability go (its three profiles, the run kind, the script, the R-254 wording and its tests)? The old sealed runs are no reason to keep it. If yes, first move `load_strict_yaml` and `load_strict_json` to a neutral module.

## T68: closed records to the archive

Finish line: every closed record that nothing reads as a live document is in `tasks/archive/closed-20261231/` with the banner line; no live link that worked before is broken; every reader by path opens the new path.

- **Moved: 497 of 501** (382 at the top of `tasks/`, 115 under `reports/`), by `git mv`; each `.md` got the banner line and an empty line, its body is unchanged.
- **Kept in `tasks/` (4), because they are not closed:** `R3_CONFIG_CLEANUP_BOUND_SCOPE.md` and `R3_CONFIG_CLEANUP_LE_INVENTORY.md` (generated; two ratchet tests require byte equality with the inventories), `R3_GPU_BATCH_RUNBOOK.md` (README names it as the gate procedure in use; a test loads its profile flips) and `R3_L40S_READINESS.md` (the open preparation list of the L40S run).
- **References rewritten** in 215 live files: links by relative path, `tasks/NAME` and bare names by the archive path. A cited line of a moved `.md` is raised by the two banner lines.
- **Evidence names in two registries** (2,685 reasons in `language_table_registry.json` and `le_cap_inventory.json` that name `R3_T93_RATCHET_EVIDENCE_*.md`) carry no path. The location is stated once (the registry description and the docstring of `le_cap_inventory.py`), so the open queue branch does not conflict on every row.
- **Left with the old path (3), because other files pin their bytes:** `evaluation-data/r3-a0/kb-keyword-map-v1.json`, `evaluation-data/r3-a0/rubric-v1.json`, `tests/fixtures/merged_concepts_overlay_pre_eba0ce82.yaml`.
- **Readers updated:** `test_wp13_runbook.py`, `test_wp13_phase_c_runbook.py`; `test_planner_contract_v3.py` and `test_planner_binding_invariants.py` now search the archive folder too, so the check that no worked example is a registered probe keeps its reach.
- `src/` changes are comments and docstrings only (three files). Like any source edit they change the whole-package digest of `reviewed_placement`.
- `MANIFEST.json`: moved rows follow their file; a row that matched its file before still matches; the 265 rows that were stale before stay as they were.

## Stale markers (STATUS.md problem R5)

Finish line: each of the 16 rows is `applied: <paths>` where a tracked file shows it, else unchanged; the index stays in budget; the marker lint reads every row.

- 10 rows updated; `decisions_archive.py close` then moved them verbatim to `archive/DECISIONS_INDEX-closed-20261231b.md`, because the longer markers would exceed the 65,000-character budget.
- Six stay `pending`, because no tracked file shows them: 1209 (downscaled import pictures), 1213 (chat-deletion script), 1219, 1220, 1226 and 1228 (credit, cloud consent and paid calls of the store import; the profile and the results are on the laptop).
- 1206 cites `tasks/STATUS.md` (the import row).
- Three rows of the older shard `DECISIONS_INDEX-closed-20261221a.md` cite records that T68 moved; their paths and the shard manifest were updated. Four older unresolved rows (654, 721, 754, 971) existed before this branch and are unchanged.
