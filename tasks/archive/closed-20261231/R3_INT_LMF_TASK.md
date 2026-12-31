> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R3 integrate the LMF line into r3-batch (decision 658)

Branch `r3-int-lmf` (worktree r3-lang-model) from f1740eb4 (r3-batch HEAD). Merge source `r3-lmf-validate` at c9b6bf56. R-IDs: R-261. Decisions 658, 657, 648, 457, 651.

## Evidence (PM, 2026-11-22)

| Item | Fact |
|---|---|
| Gap | `git rev-list --count r3-batch-20261011..r3-lmf-validate` = 127; reverse = 21 (PM, 12:5x) |
| Trial merge | 09:0x: 1040 unclassified `max_length` caps + 11 stale rows, aborted (`.tmp/pm-state/archive/pm-continuation-20261122-1145.md:21`) |
| Why now | the demo must run on LMF code at the root (`scripts/check_evidence_composition.py:140-145` refuses an `image_correction` outside the root `src`) |

## Step 0 (agent, 2026-11-22) - STOP for PM approval

Configuration impact: None. Integration only: no runtime setting, default or literal is added; the cap rows are test-inventory data. A cap that turns out to need a profile value (decision 457) is reported, not changed here.

### Measured (all read-only; scripts and key lists under `.tmp/intlmf/`)

| # | Fact | Value | Source |
|---|---|---|---|
| 1 | merge base | 131b52b9 | `git merge-base f1740eb4 c9b6bf56` |
| 2 | commits ahead | LMF 128, batch 21 (PM said 127; measured 128) | `git rev-list --count` both ways |
| 3 | files changed since base | batch 67, LMF 1150, on both sides 9 | `git diff --name-only 131b52b9 <tip>`, `comm -12` |
| 4 | the 9 shared files | `docs/note/README.md`, `config.py`, `generation_pipeline.py`, `qwen_client.py`, `vast_host.py`, `tasks/R3_CONFIG_CLEANUP_LE_INVENTORY.md`, `tests/support/le_cap_inventory.json`, `tests/unit/test_reference_pass_execution.py`, `tests/unit/test_vlm_gaps_1a_enhancement.py` | `.tmp/intlmf/both.txt` |
| 5 | textual conflicts | **2 files, 5 hunks**: `tasks/R3_CONFIG_CLEANUP_LE_INVENTORY.md` (3), `tests/support/le_cap_inventory.json` (2). 825 files merge cleanly, 288 added by LMF, 28 removed by LMF | `git merge-tree --trivial-merge 131b52b9 f1740eb4 c9b6bf56` parsed by `parse_mt.py` |
| 6 | the 4 shared `src` files | `git merge-file` conflicts = 0 each (config.py, generation_pipeline.py, qwen_client.py, vast_host.py) | `measure.py` |
| 7 | the `max_length` caps | LMF commits 9e16a22d and 737670bd ("WIP snapshot (not accepted, unreviewed)", decision-623 audit pause) widened `tests/support/le_cap_scan.py` (`BOUND_KEYWORDS` = max_length, max_bytes, max_items, high, low) and the scan scope (`runtime_scan_scope.py`: src, scripts, tests, tools, configs). Batch never touches the scanner | `git show c9b6bf56:tests/support/le_cap_scan.py:28`, `runtime_scan_scope.py`, `git log 131b52b9..c9b6bf56` |
| 8 | **unclassified, le scan, with LMF's scanner** | merged 1040; **LMF tip alone 1040**; batch tree 1029. Merged minus LMF-only keys = **0** (the merge adds no key) | `measure.py` |
| 9 | split of the 1040 | max_length 858, max_bytes 174, high 2, low 2, plus 4 others (`sam_max_candidates` 128 in config.py, 3x `record_scan_limit` in knowledge_api.py); 230 distinct keyword=value expressions in 129 files (top: `max_length=128` x137, `=512` x100, `=64` x93, `=256` x75, `=4096` x41) | same |
| 10 | stale rows, le inventory | own-inventory stale: LMF tip 11, merged 13 (**2 produced by the merge**: batch's `src` edits removed 2 caps that LMF's inventory still lists); against the union of both inventories 16 (3 are rows only in batch's inventory, 306 vs 303 rows) | same |
| 11 | stale rows, bound-scope inventory | LMF tip 9, merged 9 (merge adds 0); union 15. Unclassified: 36 on LMF tip and merged (batch tree 48) | same |
| 12 | scope caveat | my scratch trees held `src/image_correction` and `scripts` only; the real scanner also reads tests, tools, configs. My 1040 equals the PM trial's 1040, so no extra rows are expected there; the post-merge test gives the exact figure | `measure_out.txt`, PM trial |

### Classification of the failures (source)

| Failure | Count | From | Evidence |
|---|---|---|---|
| unclassified `max_length`/`max_bytes`/`high`/`low` | 1036 | **LMF line** (unreviewed audit-scanner WIP; its own tip fails the same way) | row 8: LMF tip 1040, merge adds 0 |
| unclassified `sam_max_candidates`=128, 3x `record_scan_limit` | 4 | LMF line | scanned the same on the LMF tip (old and new scanner) |
| bound-scope unclassified 36 | 36 | LMF line | LMF tip 36, merged 36 |
| stale le rows | 13 own (11 LMF + **2 merge**), +3 batch-inventory-only | LMF 11, merge 2, batch 3 | row 10 |
| stale bound-scope rows | 9 | LMF line | row 11 |
| textual conflicts | 5 hunks, 2 files | merge (both sides edited the le inventory) | row 5 |

Not yet measured: the real test run on the LMF tip (no checkout allowed; the numbers above are my scan with the LMF scanner, not the pytest result), and the behaviour tests of the 4 shared `src` files after the merge (run after approval).

### Unknowns and questions (ranked)

1. **Scope of the 1040.** Per-row work for 1036 rows with 230 distinct expressions in 129 files is the LMF line's unfinished audit (decision 623 pause), not a merge product, and exceeds this task's ~60-call budget if each row is read in its declaration. Recommendation: this task classifies the 4 other unclassified rows, the 36 bound-scope rows if budget allows, and the stale rows; the 1036 stay a **named red residual with the measured count** (no allowlist, no suppression), and a separate task classifies them per distinct expression (230 groups; every row still gets its own JSON row with class and reason, never a blanket rule). Alternative: do all 1040 here (about 230 declarations to read). Which?
2. **Stale rows.** The ratchet's own protocol is "cap dropped from source => remove its row". For each stale row I will check the source diff: dropped on purpose (e.g. `KNOWLEDGE_PUBLIC_PAGE_WIRE_LIMIT`, `_MAX_PAGE_SIZE`) => row removed with the commit as evidence; renamed/moved => re-keyed. Confirm that removing a row whose cap no longer exists is "update to the merged truth", not "delete a check".
3. Confirm the integration keeps the audit WIP commits (9e16a22d, 737670bd) as they are, including the unreviewed scanner (the brief says r3-audit-int is included).

### Plan (order of conflict resolution) after approval

1. PM runs `git merge --no-commit --no-ff r3-lmf-validate`; I confirm the conflict list equals row 5 (2 files, 5 hunks); any other file is a new finding.
2. `tests/support/le_cap_inventory.json`: keep every reviewed row of both sides, re-key to the merged scan, add rows for the 4 unclassified caps with class and reason, resolve stale rows per question 2 with evidence; `total`/`by_class` recomputed.
3. `tasks/R3_CONFIG_CLEANUP_LE_INVENTORY.md`: not hand-merged; regenerated from the JSON by `le_cap_inventory.render_markdown` (the test compares byte for byte).
4. Bound-scope inventory (changed by LMF only): update stale/unclassified rows by the same rule, regenerate `tasks/R3_CONFIG_CLEANUP_BOUND_SCOPE.md`.
5. Check both sides' behaviour in the 4 shared `src` files (LIFE01 hang fix, Windows prefix guard, native recover-tree, CI fix 1122b on batch; 649 store-transfer reader and demo overlays on LMF) by reading the merged hunks and running the shared files' tests (`test_reference_pass_execution.py`, `test_vlm_gaps_1a_enhancement.py`) and the named test sets.
6. One foreground pytest through `test_slot.py`, `-n 2`, `-p no:cacheprovider`, `--basetemp` `.tmp/intlmf/bt`: conflicted-file tests, `test_le_cap_ratchet.py`, `test_bound_scope_ratchet.py`, `test_le_cap_scan.py`, profile sweeps. Ruff and mypy on the changed modules. Class-sweep table appended here. Scratch removed.

### Finish line

- merge in the worktree, uncommitted, every conflict resolved with its reason;
- the 4 + 36 + stale rows classified or updated with evidence, table below complete;
- the 1036 `max_length`-class rows either classified (alternative 1) or named red with count 1036 and source;
- targeted suites green or each failure named a base residual with source; Ruff and mypy clean on changed modules;
- scratch removed (`.tmp/intlmf` keeps no tree).

## Result (agent, after approval; merge left uncommitted)

### Conflicts (PM ran `git merge --no-commit --no-ff r3-lmf-validate`)

`git status` showed exactly 2 unmerged files, as in row 5. Both are unmerged in the index until the PM runs `git add`.

| File | Resolution and reason |
|---|---|
| `tests/support/le_cap_inventory.json` (2 hunks) | Kept the LMF side of both hunks (script `.tmp/intlmf/resolve_json.py`: hunk sizes ours 1/theirs 1 and ours 2/theirs 18): LMF's hunk 2 holds the same `schema_repairs` row and the same `min_cosine` row with the reviewed reason plus 16 rows only LMF has. Total, by_class, stale and duplicate rows were then recomputed from the scan (below). |
| `tasks/R3_CONFIG_CLEANUP_LE_INVENTORY.md` (3 hunks) | Not hand-merged: regenerated by `le_cap_inventory.render_markdown` from the resolved JSON (`fix_le.py`); `test_markdown_table_is_the_rendered_inventory` passes. |

The 4 shared `src` files merged with 0 conflicts; the other 7 shared files merged cleanly. No other conflicted file appeared.

### Class sweep (rows touched; counts from `state.py`, `fix_le.py`, `fix_bound.py` output)

| Group | Rows | Disposition | Class and reason | Source |
|---|---|---|---|---|
| le: duplicated keys (`KnowledgeImageChannelSettings.min_cosine`, `AutoCandidateScores.image_cosine`) | 2 | older copy dropped, the LMF row with the reviewed reason kept | protocol-bound, cosine range [-1, 1] | state.py: dup keys 2 before, 0 after |
| le: stale, cap dropped by LMF commit cd343b60 (`KnowledgeApiSettings.public_page_size/public_retrieval_default_limit/public_retrieval_max_limit`, `KnowledgePublicRuntimeConfig.page_size/retrieval_default_limit/retrieval_max_limit`, `RetrievalRequest.limit`, 3x `list_*.limit`, `CuratorImportProfile.pin_max_attempts`) | 11 | removed | n/a (cap gone) | `stale_src_out.txt`: present in base and batch, absent in LMF; `git log -S` = cd343b60 |
| le: stale, **merge-produced**, cap dropped by batch commit 8ddc7247 (`KnowledgeImageChannelSettings.max_image_bytes`, `max_image_pixels`: ceilings removed, decision 457) | 2 | removed | n/a (cap gone; LMF inventory still listed them) | `stale_src_out.txt`: present in LMF, absent in batch; config.py diff of batch |
| le: new, `CorrectionServiceSettings.sam_max_candidates` le=128 | 1 | row added | protocol-bound: mirrors `SamQuery.max_candidates le=128` (`sam3_contracts.py:82`) | config.py:7404 |
| le: new, 3x `create_knowledge_app.list_*` `record_scan_limit` | 3 | rows added | protocol-bound: the bound is the validated profile value `KnowledgeApiSettings.record_scan_limit` (a variable, not a literal; scanner matches the keyword). **Judgement call for PM review**: no class fits a profile-value bound exactly; `configurable` would break the ceiling test | knowledge_api.py:1050, config.py:6528 |
| le inventory | 310 rows (protocol-bound 247, artifact-bound 57, safety-bound 6) | `state.py` after: dup 0, stale 0, unclassified 1036 | | |
| bound-scope: stale (bound gone) | 9 | removed | n/a | `generate_count_sets.py` x7 `le=`: removed in 737670bd (`le=MAX_SEED`, `le=100`, `le=COUNT_VALUE_MAX`) and 81730098 (`le=COUNT_VALUE_MAX`); `SamQuery.max_candidates default=32`: cd343b60; `RequirementPlannerSettings.max_uncovered_unit_fraction lt=1`: setting retired in cbebd5be (config.py:5411-5420 refuses it). Four legend reasons used only by these rows (`celsius-scale`, `count-wire`, `count-wire-domain`, `wire-default`) removed with them |
| bound-scope: `tests/` `maximum=`/`le=` | 46 | rows added | test-only: keyword argument of a test helper, test-local model or Hypothesis strategy (checked: `batching(maximum=...)`, `st.integers(0, 12)`, `Field(le=2)` in a test-local model) | `fix_bound.py` |
| bound-scope: `licence_model.py` `temperature/top_p/presence_penalty/frequency_penalty` le | 4 | rows added | protocol-bound: OpenAI chat wire domain per the source comment (`licence_model.py:65`); provider docs not re-fetched (no network) | licence_model.py:63-70 |
| bound-scope: `--max-calls default=0` in `planner_effort_ab.py`, `fold_risks_live.py`, `fold_risks_profiles.py` | 3 | rows added | safety-bound: zero paid-call budget unless the operator passes a number (fail closed; help text says required for the live arm) | argparse help text |
| bound-scope inventory | 112 rows (protocol-bound 59, safety-bound 7, test-only 46) | | | |

### Not classified here (named, no allowlist, no suppression)

| Residual | Count | Source | Failing node ids |
|---|---|---|---|
| le scan: `max_length` 858, `max_bytes` 174, `high` 2, `low` 2 | **1036** (scan 1346, rows 310; list in `.tmp/intlmf/le_unclassified_real.txt`) | LMF WIP scanner 9e16a22d, 737670bd (`BOUND_KEYWORDS`, scope src/scripts/tests/tools/configs); the LMF tip fails the same way, the merge adds 0 keys | `tests/unit/test_le_cap_ratchet.py::test_every_cap_is_classified`, `::test_counts_match` (assert 310 == 1346) |
| bound-scope scan, same keyword family: `max_bytes` 266, `max_length` 5, `low` 11, `high` 3 | 285 | same | `tests/unit/test_bound_scope_ratchet.py::test_every_bound_is_classified` |
| bound-scope: argparse numeric defaults of operator tools | 13 | same scanner; **PM ruling needed** (class, or make the option required): `vast_host.py` `--cut`, `--listen-port`, `--upstream-port` (default 0); `generation_batch_measure.py` `--parallel` 1; `tools/agent-workflow/` `audit_extract.py` 3/1500/40000, `cache_check.py` 24.0, `context_audit.py` 300, `eol_check.py` 60, `hooks/ctx_nudge.py` 0, `workflow_metrics.py` 0.1/2.0 | same node as above (298 unclassified in total = 285 + 13); my proposal if the PM agrees: class `defect` (a pinned choice not shown to be an integrity limit), which then fails `test_no_configurable_or_defect_row` until fixed |

The step-0 estimate of 36 bound-scope rows was low: the real scanner also reads `tests/` and `tools/` (351 unclassified before my edits, not 36; 53 classified here, 298 left).

### Other failing tests, all from the LMF line (measured on the merged tree; inputs are LMF-only, so the LMF tip fails the same way; not run on the LMF tip, which cannot be checked out here)

| Node ids | Cause |
|---|---|
| `tests/unit/test_bound_scope_ties.py::test_verifier_prompt_bytes_default_is_the_prompt_budget`, `::test_verifier_image_default_covers_the_request_references[VisualVerificationRequest]`, `[GenerationVerificationRequest]` | cd343b60 made `VisualVerifierSettings.max_prompt_bytes/max_images` required (default now PydanticUndefined); neither side touched the test |
| `tests/unit/test_vast_remote.py::test_the_rendered_profile_points_both_services_at_the_tunnel_ports`, `::test_the_rendered_profile_follows_non_default_ports_and_timeouts`, `::test_u5_a_reference_cap_is_rendered_only_in_the_qualified_mode_with_evidence` | `vast_remote.py:1604` looks for `\n  openai_images:\n    protocol: openai_images_edit\n`; cd343b60 moved `reference_manifest_required` above `protocol` in `configs/external-sglang-qwen-image-2-1.example.yaml:291`; `vast_remote.py` is unchanged by both sides |
| `tests/unit/test_tracked_config_sweep.py::test_no_test_reads_the_configs_directory_unregistered` | `tests/unit/test_count_noun_quote_637.py:206` and `tests/unit/test_vllm_local_schema_guard.py:749` read `configs/` unregistered; both LMF-line tests |
| `tests/unit/test_src_no_literal_tables.py::test_every_literal_table_has_a_reviewed_row` (58746 tables unclassified: tests 47780, image_correction 5867, tools 4065, scripts 820, configs 214), `::test_no_row_outlives_its_table` (16 rows), `::test_rows_are_complete_and_their_reasons_are_real` | LMF scanner 737670bd widened scope and added a per-row `source_sha256`; the 16 existing rows lack that field, so all 16 count as stale although their tables still exist (`lit_state.py`). Not edited: re-reviewing them against the current bytes is a separate task |

### Suites and checks (numbers from output)

- Suite 1, one foreground command via `test_slot.py`, `-n 2`: 24 files (ratchets, scan, ties, key-effect, hash scopes, json depth, tracked-config sweep, literal tables, hidden defaults, import graph, the two shared-file tests, `test_vast_remote`, the embedding and image-channel config tests, audit-failure capture, reader inventory, task-wait, `test_recover_tree_native`, `test_owned_process_tree_v9`): **14 failed, 1212 passed, 1 skipped** in 423.89 s (`final_run.txt`). All 14 are in the tables above.
- Suite 2, the four inventory files after the last JSON fix: 6 failed, 27 passed in 40.89 s (`final_run2.txt`): the 2 le nodes, 1 bound node and 3 ties nodes above. After suite 1, `test_classes_and_reasons_are_valid` (4 orphaned reasons, my own removal) was fixed and now passes.
- `test_reference_pass_execution.py` and `test_vlm_gaps_1a_enhancement.py` (the shared-file tests of both sides), `test_recover_tree_native.py`, `test_owned_process_tree_v9.py`: no failure in suite 1.
- Not run: `config_profiles`, `digest_pins`, `changed_module_importers` have no tracked test file of that name (same finding as R3_CLI_HOMES_647_TASK.md:143, 277); the root-import check `scripts/check_evidence_composition.py` was not run; the rest of the batch-side `tools/agent-workflow/tests`; the full suite (651).
- `ruff check` on the 4 shared `src` files and 2 shared tests: `All checks passed!`; `ruff format --check`: `6 files already formatted`; `mypy` on the 4 shared `src` files: `Success: no issues found in 4 source files`.
- Changed tracked content by me: `tests/support/le_cap_inventory.json`, `tests/support/bound_scope_inventory.json`, the two generated tables in `tasks/`. No source module edited. Scratch: `.tmp/intlmf` keeps scripts and cited reports only (about 290 KB); `bt`, temp and mypy cache removed; every child ran in the foreground and exited.

## AUTO PROGRESS 2026-11-22T13:59:23+07:00 (PreCompact, trigger=auto)
Written by the worker's PreCompact hook (mechanical); the sections above stay authoritative.
- git status (D:\Project_github\Enhance_Diffusion_model_pipeline\.tmp\worktrees\r3-lang-model):
  - `## r3-int-lmf`
  - `M src/image_correction/vast_remote.py`
  - `M tests/support/literal_table_inventory.json`
  - `M tests/unit/test_bound_scope_ties.py`
  - `M tests/unit/test_count_noun_quote_637.py`
  - `M tests/unit/test_vllm_local_schema_guard.py`
  - `?? tasks/R3_LMF_LINE_FAILURES_TASK.md`
- last changed files: `D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/worktrees/r3-lang-model/.tmp/lmffail/mutload.py`; `D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/worktrees/r3-lang-model/.tmp/lmffail/bind_sha.py`; `D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/worktrees/r3-lang-model/.tmp/lmffail/rows_review.py`; `D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/worktrees/r3-lang-model/tests/unit/test_vllm_local_schema_guard.py`; `D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/worktrees/r3-lang-model/tests/unit/test_count_noun_quote_637.py`; `D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/worktrees/r3-lang-model/tests/unit/test_bound_scope_ties.py`; `D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/worktrees/r3-lang-model/.tmp/lmffail/ver_blocks.py`; `D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/worktrees/r3-lang-model/src/image_correction/vast_remote.py`; `D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/worktrees/r3-lang-model/tasks/R3_LMF_LINE_FAILURES_TASK.md`; `D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/worktrees/r3-lang-model/.tmp/lmffail/markers.py`
- last assistant text: Generating the review sheet for the 16 tables (reason beside the current source lines).
