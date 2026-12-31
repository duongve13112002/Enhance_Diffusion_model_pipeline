> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# LMF-line test failures after merge 3cd1d8b9 (R-261)

Source: `tasks/R3_INT_LMF_TASK.md` (s-intlmf result) and merge commit 3cd1d8b9.

| Test file | Failures | Cause as reported |
|---|---|---|
| `tests/unit/test_bound_scope_ties.py` | 3 | cd343b60 made `max_prompt_bytes` and `max_images` required; tests not updated |
| `tests/unit/test_vast_remote.py` | 3 | `vast_remote.py:1604` expects the old `openai_images` block layout; cd343b60 reordered the template |
| `tests/unit/test_tracked_config_sweep.py` | 1 | two LMF-line tests read `configs/` without registering |
| `tests/unit/test_src_no_literal_tables.py` | 3 | 58746 tables unclassified, 16 rows without `source_sha256` |

Step 0, results and audit go below.

## Step 0 (agent, 2026-11-22) - STOP for PM approval

Configuration impact: None. No runtime setting, default or literal is added. One source edit (`vast_remote.py`, a template-render text anchor, protocol-bound); the rest are tests and an inventory. Scratch: `.tmp/lmffail/` (scripts and small outputs only; `.tmp/lmffail/bt` is created by the suite run).

### Measured root cause per node (nothing changed yet; commands in `.tmp/lmffail/`)

| Nodes | Measured root cause | Evidence |
|---|---|---|
| `test_bound_scope_ties.py::test_verifier_prompt_bytes_default_is_the_prompt_budget`, `::test_verifier_image_default_covers_the_request_references[VisualVerificationRequest]`, `[GenerationVerificationRequest]` | **Confirmed.** `VisualVerifierSettings.max_prompt_bytes` and `.max_images` are `Field(ge=1)` / `Field(ge=2)` with no default (`visual_verifier.py:744,747`), so the tests read `FieldInfo.default` = `PydanticUndefined` (`assert PydanticUndefined == 294912`; `TypeError: '>=' not supported ...` in the earlier run). The tests tie a *source default*; the value now lives only in profiles. Neither side touched the test file (batch 0 commits; no LMF commit). Bug class: invariant tied to a value whose owner moved from source to profile. | `grep` of `configs/`: `max_prompt_bytes: 294912` x63, `max_images: 66` x57; every tracked profile has a top-level `verification:` block (`configs/dev.yaml:39-48`). `PromptBudget().max_total_bytes` = 294912 (earlier run output) |
| `test_vast_remote.py::test_the_rendered_profile_points_both_services_at_the_tunnel_ports`, `::test_the_rendered_profile_follows_non_default_ports_and_timeouts`, `::test_u5_a_reference_cap_is_rendered_only_in_the_qualified_mode_with_evidence` | **Confirmed.** `vast_remote.py:1604` anchors the block on `"\n  openai_images:\n    protocol: openai_images_edit\n"`, i.e. on the *key order*; cd343b60 inserted `reference_manifest_required` and `reference_long_side` before `protocol` in `configs/external-sglang-qwen-image-2-1.example.yaml:291-293` (`VastHostError: profile block 'openai_images:\n    protocol: openai_images_edit' was not found`, raised through `_replace_block_values`). Bug class: render anchor coupled to template key order. | `markers.py` checked all 22 start/end markers of `render_local_profile` against the two templates `configs/vast/l40s-remote.json:86-87` names: **1 of 22 is missing** (this one); the other 21 appear exactly once. `vast_remote.py` is unchanged by both sides (0 diff lines) |
| `test_tracked_config_sweep.py::test_no_test_reads_the_configs_directory_unregistered` | **Confirmed.** Offenders (`{'tests/unit/test_count_noun_quote_637.py': [206], 'tests/unit/test_vllm_local_schema_guard.py': [749]}`): `sorted((ROOT / directory).rglob("*.json"))` with `directory` in `("configs", "data", "runs", "tests")` (ecf9738a) and `(ROOT / "configs").glob("vlm-*.example.yaml")` (530137f8), both LMF-line tests; neither file touched by batch. Bug class: a test reads the working-tree `configs/` (also untracked `*.local.*`), which the sweep forbids; the sweep is repository-wide, so these are all of them. | final_run.txt of s-intlmf (2 offenders); `tests/support/tracked_configs.py` `tracked_configs(root, pattern, subdir, recursive)` |
| `test_src_no_literal_tables.py::test_no_row_outlives_its_table`, `::test_rows_are_complete_and_their_reasons_are_real` | **Confirmed, inventory-format.** All 16 rows exist as scan keys (`lit_measure_out.txt`: `ROW True` x16) but none has `source_sha256`, which LMF's scanner (737670bd) added to `ROW_FIELDS` and to `compare()` (`row.get("source_sha256") == current.source_sha256`), so each counts as stale and incomplete. The tables still exist. | `lit_measure_out.txt`; `literal_table_scan.py:33,386-406` |
| `test_src_no_literal_tables.py::test_every_literal_table_has_a_reviewed_row` | **Neither a scanner bug nor a format bug: the scanner's designed scope.** Its docstring (`literal_table_scan.py:1-6`) says it inventories "syntactic candidates across runtime, operator, test, tool and configuration areas", added by 9e16a22d and 737670bd (decision-623 WIP, "not accepted, unreviewed"). Found **58746** candidates in 2115 files: tests 47780, image_correction 5867, tools 4065, scripts 820, configs 214; by kind string-set 40945, string-table 14870, name-set 1275, regex-pattern 1037, data-table 272, decision-set 228, name-table 46, decision-table 19. Top files: `tools/agent-workflow/tests/test_tool_guard.py` 544, `tests/unit/test_r3_a0_scripts.py` 499, `image_correction/config.py` 495, `tests/fixtures/lmf1/hand_rows.py` 452, `tests/unit/test_gemini_vlm_settings.py` 451 (full top 10 in the output file). Sample of 20 (every 2937th): ordinary strings such as `'generation'`, `'service'`, `'seed'`, `'planner_incomplete'`, argparse flags, Unicode test fixtures `'cup\n,cup​,cup\ud800'`; none is a deployment choice. The gate this test file documents (decision/window-id tables and provider/model-name tables in runtime source) is **98** tables in `image_correction` (`decision-*` and `name-*` kinds), **15** of them with an existing row key. The row model needs one row and one distinct reason of at least 60 characters per table (`test_rows_are_complete...` forbids a copied reason), so 58746 honest rows are not producible here. | `lit_measure_out.txt`, `lit_matrix.py` output |

### Questions (ranked)

1. **`test_every_literal_table_has_a_reviewed_row` (58746).** It cannot go green by a fix of its cause inside this task: either (A) the gate is narrowed back to the scope its docstring states (decision-id and provider/model-name tables in `src/image_correction`: 98 tables, 83 still need a reviewed row, each read individually) with the wider candidate list kept as a non-gating report, or (B) the node stays a **named red residual** with count 58746 and source 9e16a22d/737670bd (like the 1036), or (C) every candidate is reviewed. Narrowing is a gate-scope decision that loosens an assertion's reach, so I do not take it without a ruling. **Recommendation: B for this node, plus a separate task for A.** Then 9 of the 10 nodes pass here.
2. For the 16 rows: re-read each of the 16 tables against its reason, then bind the current per-file `source_sha256` into the row (the field's purpose is "review bound to these bytes"). If a reason no longer describes its table, I stop and report that row instead of binding it. OK?
3. For the ties: replace the `.default` reads by the same two invariants checked on the value where it now lives, i.e. the top-level `verification:` block of every tracked profile (`tracked_configs`, `yaml.safe_load`; `max_prompt_bytes == PromptBudget().max_total_bytes`; `max_images >= references (+1 for generation)` and `== SOURCE_AND_CANDIDATE + references` for the visual request). The equality is kept as it was; if a tracked profile deliberately differs I report it, not loosen it. OK?

### Plan (order)

1. `vast_remote.py:1604`: anchor on `"\n  openai_images:\n"` (the block key, unique in the template: to be counted before the edit), keep the end marker and the replaced keys; run the 3 nodes. Sibling probe: the other 21 markers (done, all present).
2. Ties: edit the 3 tests as in question 3; probe siblings: other tests in the file reading `.default` of a field made required by cd343b60 (grep `\.default` in `tests/unit/test_bound_scope_ties.py` and `ceiling_free_int_fields.py`-style helpers).
3. Tracked sweep: `test_vllm_local_schema_guard.py:749` -> `tracked_configs(ROOT, "vlm-*.example.yaml", recursive=False)`; `test_count_noun_quote_637.py:206` -> `tracked_configs(ROOT, "*.json")` for the `configs` entry; rerun the sweep (repository-wide, so it is also the sibling probe).
4. Literal tables (after the ruling): re-read the 16 tables, add `source_sha256` per row from the current scan (script under `.tmp/lmffail/`, JSON format round trip checked first), no reason copied, no row removed.
5. Mutants (3-6, on a scratch copy of only the changed file): M1 old anchor restored in `vast_remote.py` (3 nodes must fail); M2 anchor `"\n  openai_images:"` without the newline (still must pass; checks the anchor is not over-specific - expected survivor, recorded); M3 ties constant `PromptBudget().max_total_bytes + 1` (tie test must fail); M4 `tracked_configs` pattern wrong in the 749 test (profile-list test must fail); M5 one row's `source_sha256` altered (the literal-table node must fail).
6. One foreground pytest via `test_slot.py`, `-n 2`, `-p no:cacheprovider`, `--basetemp` `.tmp/lmffail/bt`: the 4 files plus importers of `vast_remote.py` (to be listed by grep before the run). Ruff and mypy on the changed files. Scratch removed.

### Finish line

9 nodes pass with the root cause above (10 if question 1 is answered A or C); no assertion loosened, no allowlist, skip or xfail; Ruff and mypy clean on changed files; changes left in the worktree; `.tmp/lmffail` keeps only small cited reports.

## Result (agent, 2026-11-22)

### PM decision pending user review
- `test_src_no_literal_tables.py::test_every_literal_table_has_a_reviewed_row` stays a named red residual (PM ruling B): 58731 of 58746 candidates have no row (15 got one by hash binding), source commits 9e16a22d / 737670bd (scanner scope widened to src, scripts, tests, tools, configs). The gate is not narrowed; narrowing (option A) is a gate-scope decision for the user.

### Per node: measured cause and fix
| Node(s) | Measured cause | Fix |
|---|---|---|
| 3 `test_vast_remote_session` nodes | `render_local_profile` anchored the block on `openai_images:\n    protocol: ...`; cd343b60 put two keys before `protocol`, so 1 of 22 render markers was missing (`VastHostError ... was not found`) | anchor on the block key alone (`vast_remote.py:1604`); keys inside are replaced by name |
| 3 ties nodes (`test_bound_scope_ties`) | cd343b60 removed the source defaults of `max_prompt_bytes` / `max_images`, so the tests compared the profile value with a default that no longer exists | compare the tracked profile value (57 profiles) with the budget / request references; new test proves the two fields have no source default; the 4 overlays under `configs/overlays` carry no key by design |
| 749 sweep node | two tests read `configs/` directly (`test_count_noun_quote_637`, `test_vllm_local_schema_guard`) | both read through `tests/support/tracked_configs.py` |
| `test_no_row_outlives_its_table`, `test_rows_are_complete_and_their_reasons_are_real` | the 16 reviewed rows had no `source_sha256` | all 16 re-read against their reasons (every reason still fits), hash added; no reason copied, no row removed |

Node-name mapping (renamed, none dropped): `test_verifier_prompt_bytes_default_*` -> `test_verifier_prompt_bytes_profile_value_is_the_prompt_budget`; `test_verifier_image_default_*[...]` -> `test_verifier_image_profile_value_covers_the_request_references[...]`; added `test_the_verifier_fields_have_no_source_default`.

### Class sweep
Reordered-template markers: 21 of 22 render markers present once before the fix, the 22nd fixed. `configs/` readers: only the 2 offenders (the sweep is repository-wide). Inventory rows without the required field: 16 of 16 fixed, none other. Ties: 4 overlays lack the keys by design.

### Mutants (scratch copies, worktree untouched)
| Mutant | Result |
|---|---|
| M1 old anchor restored | killed: 3 vast_remote_session nodes fail (`VastHostError`) |
| M2 anchor without trailing newline | survived (expected: the marker still matches; equivalent) |
| M3 ties constant `+ 1` | killed by `test_verifier_prompt_bytes_profile_value_is_the_prompt_budget` |
| M4 sweep reads `*.yml` | killed by `test_every_repository_set_declaring_schema_3_...` |
| M5 flipped `source_sha256` of row 1 | killed by `test_no_row_outlives_its_table` |

### Lint prepush (PM note), cause first
- flake8 had 29 findings before the fixes (counted from its output; the PM list showed the first 10): 24 E501 (9 of them the digest lines in `test_vllm_local_schema_guard.py`) and 5 F401 (3 named, plus `test_relative_count_method.py` and `test_stale_evidence_638.py`). The digest lines were hidden from ruff by a ruff-only `# ruff: noqa: E501`, which flake8 ignores. The unnamed ruff error was I001 in `reviewed_authorizations.py` (one import out of order, fixed by `ruff check --fix`).
- E501: type-ignore lines re-flowed so each ignore stays on the line mypy reports; digests wrapped in parentheses and the now-unused `# ruff: noqa: E501` removed (ruff RUF100); `cli.py:820` wrapped in parentheses (lazy evaluation kept); no E501 noqa.
- F401: fixture imports follow the repository convention (`# noqa: F401`, rule named); the noqa sits on the statement-start line, the only form that satisfies both flake8 (reports at the start line) and ruff isort (wants one merged statement). Trade-off: the noqa covers the whole statement, not one name.
- Whole tree, once: `flake8 src tests` exit 0 (0 lines); `ruff check src tests scripts` All checks passed; `ruff format --check src tests scripts` 1801 files already formatted; `mypy --platform win32` and `--platform linux`: no issues in 482 files; AGENTS.md == CLAUDE.md.

### Suites (one foreground slot run each, `-n 2`)
- LMF failing files + vast_remote importers + 3 named test files: 2 failed, 1456 passed, 2 skipped in 396.53 s.
- Files touched by the lint fixes (16 files): 8 failed, 987 passed in 70.18 s; the same 8 fail on the unedited HEAD versions of both files (measured on scratch copies of `git show HEAD:`), so this work did not cause them.

### Named red residuals (not fixed, not loosened)
| Node(s) | Measured cause | Source |
|---|---|---|
| `test_src_no_literal_tables.py::test_every_literal_table_has_a_reviewed_row` | 58731 literal tables without a row (PM ruling B) | 9e16a22d / 737670bd |
| `test_float_ceilings.py::test_every_platform_limited_sink_receives_a_bounded_duration` | `editor_process.py:875` `min(self.config.memory_poll_seconds, remaining)` and `model_artifacts.py:1152` `join(timeout=self._stale_after)` carry a config value where the constant cap `min(0.2, ...)` / `min(1.0, ...)` stood; `_guarded` accepts only a constant cap | 9e16a22d (WIP) |
| `test_fold_order_check_merged.py` 4 nodes | the order checker is never called (`checker.calls == 0`) | present on HEAD before this work; cause not analysed |
| `test_auto_reference_atk_table.py::test_every_attack_row_names_existing_tests[A1-F1, ATK-NEG-01, ATK-NEG-03, L4-english-image-nouns]` | rows name `safety::test_a_form_with_a_digit_or_an_index_is_refused_in_every_position`, a test that no longer exists | name last touched in bf4872d4 (LMF WIP) |

### Configuration audit
Configuration impact: None. The `vast_remote` anchor is protocol-bound text (a template key, not a deployment choice); the lint fixes change no value. Retained literals in the changed path: the anchor (protocol-bound), `MIN_VERIFICATION_PROFILES = 10` (test-only coverage guard), `bad` loop values (test-only).

### not_run
Full suite (worktree rule); Ubuntu CI; mutants on the lint edits (formatting only, covered by ruff, flake8 and mypy).
