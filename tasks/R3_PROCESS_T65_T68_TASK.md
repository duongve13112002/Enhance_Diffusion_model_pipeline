# T65 to T68 and the stale markers (decisions 1230, 1231)

Branch `cloud/process-t65-t68`, cut from `r3-batch-20261011` at the audit head. Order: T65, T66, T67, T68, markers. Configuration impact: `None`, because no file under `src/`, `configs/` or a service changes behaviour; only tests, test support, process tools and documents change. Research required before code: `None`, because every tool and format touched is project-owned.

## T65: inventories keyed by symbol name

Finish line: a new unregistered table or literal is still refused (tracked tests), and moving a registered symbol by some lines or editing an unrelated line of its file fails no test.

| Inventory | Key now | What went |
|---|---|---|
| `tests/fixtures/language_table_registry.json` | file + symbol; `occurrences` for a name assigned more than once | frozen statement and owner digests (`R3_T93_RATCHET_SLICES.json`, now in the archive folder) |
| `tests/support/literal_table_inventory.json` | file + scope and symbol + kind + every id (95 rows migrated) | `source_sha256` |
| `tests/fixtures/bound_scope_review.json` | unchanged (scope and field) | `call_sha256` (352 rows) |
| `tests/support/le_cap_inventory.json` | unchanged (file, scope, field, value) | the witness of the owner of the call |

- `tests/support/ratchet_witnesses.py` is removed. `tests/support/ast_bindings.py` stays, because `tests/unit/test_client_failure_codes.py` uses it; its own cases moved to `tests/unit/test_ast_bindings.py`.
- Accepted limit: a changed VALUE under the same symbol and the same ids no longer asks for a new review. An added, removed or renamed id, symbol or table does. That is the meaning of "keyed by symbol name".
- Refusal tests: `test_a_new_table_in_a_registered_file_is_refused`, `test_a_removed_or_grown_table_is_refused` (`test_language_table_ratchet.py`); `test_a_renamed_or_extended_table_needs_a_new_review`, `test_a_planted_window_table_in_the_real_claude_settings_is_unreviewed` (`test_literal_table_scan.py`).

## T66: short brief form

Finish line: a brief of `Kind: short`, `Goal`, `Finish line`, `Scope` and the footer passes `brief_lint.py`; the same brief with a runtime path is refused; every other kind keeps its full field list.

- The scope is a fail-closed allowlist (`SHORT_SCOPE_AREAS`: `docs`, `tasks`, `tests`, `tools/agent-workflow`, or a Markdown file at the root). `src`, `configs`, `prompts`, `contracts`, `scripts` and dependency files need the full form.
- `Git` and `Environment` may be left out of the short form: footer rule 2 and the launcher enforce both. When present they are checked.
- The three new lines are fields only in a short brief, so `Goal:` or `Scope:` in another message stays prose.

## T67: dependency scan of `wp8_*`

Finish line: the scan below exists; the nine modules go only if no gate evidence, stored report, hash scope or committed profile depends on them. **Result: not removed.** Something of every kind except the shared evidence hash scopes depends on them.

| Kind | What depends on `src/image_correction/wp8_*.py` (9 modules, 14,923 lines) |
|---|---|
| Committed profiles | `configs/evaluation/wp8.example.yaml` and `configs/evaluation/wp8-rubric.yaml` (strict models `WP8Settings`, `WP8Rubric`; the rubric is bound by `scoring.rubric_sha256`); `configs/preflight/wp8_editor_comparison.example.yaml` |
| Hash scope of its own | `wp8_evaluation.implementation_closure` hashes every `image_correction` module, `scripts/wp8_editor_comparison.py` and the prompts into each run's freeze record; later phases, `seal_run` and the report validate it |
| Stored reports | `runs/r2-editor-comparison/wp8-final-{d,e,q}/freeze.json` and the served reports under `runs/r2-final/20261006-031449/*-images-edit/` ([N031](../docs/note/N031-r2-editor-runtime-pins.md)); `runs/` is not in Git, so their content was not read here. Only these modules can validate or render them |
| Shared evidence hash scopes | none: `flux2_private_http.py`, `qwen21_qualification.py`, `images_edit_served_evidence.py` and `tests/unit/test_evidence_hash_scopes.py` name no `wp8_*` module |
| Runtime importer | `src/image_correction/knowledge_curator_import.py:104` (`WP8ContractError`, `load_strict_yaml`) |
| Run gate | `src/image_correction/gpu_preflight.py:130` (`wp8_editor_comparison` run kind) and `scripts/wp8_editor_comparison.py` |
| Requirement and procedures | R-254 names the WP8 generation deadline and slowdown factor as required profile fields; `docs/architecture.md`, `docs/gpu-execution.md`, `docs/editors.md`, `tests/CPU_GPU_TEST_PLAN.md`, `configs/README.md` and `scripts/README.md` describe the run |
| Tests | 13 WP8 test files, plus 18 other test files that import a `wp8_*` module, and `tests/support/residency.py` |
| Registries | `config_effect_allowlist.py`, `le_cap_forwarding.json`, `le_cap_inventory.json`, `bound_scope_*.json`, `ceiling_compare_*.json`, `language_table_registry.json`, `literal_table_inventory.json`, `r3_depth_inventory.json`, `stale_evidence_638.json` |

Question for the owner: retiring the package needs a decision that the sealed WP8 run records may lose their only reader and that the WP8 comparison profile and run kind go. If yes, first move `load_strict_yaml` and `load_strict_json` to a neutral module.
