> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R3-CI-FIX-1128: CI run 46116003305 reds (R-226, R-261, R-267)

Diagnosis: `.tmp/cidiag/TASK.md` (ROOT). Tests and test support only, except G (launcher input validation). No re-pin, no `src` change, no git write. Plan pre-approved by the PM (no Step 0 stop).

Configuration impact: None. No runtime, profile or `src` value changes; G adds one launcher refusal path (a `~` that cannot expand is refused with the existing `command_path_refused`, `launch_profile_invalid`, `log_root_refused` codes).

## Progress (live)

| Cause | Files changed | Result |
|---|---|---|
| A (report_path required) | test_claude_count_route, test_sam_count_route, test_vlm_gaps_1a_count_identity, test_count_qualification (LENIENT), test_vlm_gaps_1b_config, test_count_routes (QUALIFICATION) | 15 files of the A list: 1552 passed, 1 skipped |
| B (historical pins) | tests/support/profile_identity_history.py: one list `POST_PIN_ADDED_KEY_PATHS` + `drop_post_pin_keys` called by `restore_pre_672_candidate_check` (also feeds the composition twin); byte witnesses `pre_731_base_profile_bytes`, `pre_744_base_profile_bytes` used by test_demo_overlay_655 | 16 files of the B list: 1424 passed, 4 skipped; test_demo_overlay_655 27 passed |
| C (removed 512 caps) | test_vlm_gaps_1a_capture_overlap (case dropped), test_generation_prompt_budget (case dropped), test_edit_second_reader_712 (513 now accepted, test renamed) | 234 passed |
| E (.mutex) | test_r3_memory_hooks_tools `inbox_files` (suffix from `shared_file.MUTEX_SUFFIX`) | passes (d1 run) |
| F (analyse stub) | test_t93_required_inputs stub takes `threshold` | passes (d1 run) |
| G (`~` without home) | scripts/r3_e2e/test_ui_launch.py `_resolve_in_project` (RuntimeError -> ProjectPathError) used by load_settings, resolve_command, Launcher._log_root; tests in test_test_ui_launch.py (home-less property test + parametrized refusal) | 75 passed, 1 skipped |
| D | see below | in progress |

## D rows (state at the context nudge)

Done: test_deliverable_label (`PASSED_TOKEN_DISPLAY_READERS` = test_ui/outcome.py), test_profile_reader_strictness (launcher in NON_PROFILE_SAFE_LOADS), test_vlm_diagnostic_config (skip list: r3-test-ui-launch.example.yaml), test_no_lazy_given_test_imports (import moved to module level in test_max_stated_items), test_config_hidden_defaults (3 rows in tests/fixtures/config_default_registry.json: Binding.basis/host_os, Run.turn_stem), test_ceiling_compare_ratchet (row CONTAINMENT_MAX_SAMPLES=2000 in tests/fixtures/ceiling_compare_review.json; all stale line anchors re-anchored by `.tmp/ci1128/reanchor.py --apply`, incl. agy_probe_run.py, test_agy_review_fixes, and my own shifted files; 7 passed).
Open: (1) test_language_table_ratchet witness part: 5 refused source witnesses in tools/agent-workflow/tests/test_agy_probe_run.py (A4_FIXTURE, A4_RECEIPTS, MEASURED, ...: "namespace write (exec without a fresh dict)"); the `exec` at test_agy_probe_run.py:114 uses `namespace: dict = {}` (AnnAssign), likely the scanner needs a plain `namespace = {}` or a literal `{}` argument; scanner location not yet found (grep tests/support/ratchet_witnesses.py and tests/support for the phrase fails; try grep over tests/ and scripts/). Registry/table-grew rows of test_language_table_ratchet and test_le_cap_ratchet are the decision-745 set (not confirmed row by row yet).
(2) Not yet done: the full re-run of all 43 failing files, the named test sets (config_profiles, test_config_key_effect, test_evidence_hash_scopes, test_json_depth, digest_pins, changed_module_importers), because line shifts in edited tests can move other line-anchored ratchets (le_cap, language_table, config_effect); ruff check/format --check + mypy on changed files; 2 mutants (drop one POST_PIN_ADDED_KEY_PATHS entry; drop the RuntimeError catch in `_resolve_in_project`); the extra `OS` leak case in tools/agent-workflow/tests/test_agy_probe_run.py::test_a1_launcher_side_leaks_fail_although_the_agent_list_is_clean; delete `.tmp/ci1128` scratch (keep this file); final 8-line report.

## Final result (all runs foreground, test slot, -n 2, worktree src)

- D rows fixed: test_deliverable_label, test_profile_reader_strictness, test_vlm_diagnostic_config, test_no_lazy_given_test_imports, test_config_hidden_defaults (3 registry rows), test_ceiling_compare_ratchet (1 row + all stale anchors re-anchored, 7 passed), the 5 refused source witnesses of test_language_table_ratchet (test_agy_probe_run.py fake_tests now `exec(code, {...literal dict...})`). Extra: `OS` case added to `test_a1_launcher_side_leaks_fail_although_the_agent_list_is_clean` (43 passed in the -k a1_launcher_side/a7 selection).
- Run f1 (37 failing files except the B/ratchet group, plus test_config_key_effect, test_evidence_hash_scopes, test_json_depth, test_agy_probe_run): 2779 passed, 4 skipped, 0 failed.
- Run f2 (B group + known-red files): 764 passed, 4 skipped, 6 failed = still red, all in the known set: test_le_cap_ratchet 3 (counts_match, every_cap_is_classified, every_cap_has_a_matching_full_call_witness; decision 745) and test_language_table_ratchet 3 (registry/unregistered tables, table-grew, witness part).
- Not confirmed: the witness part of test_language_table_ratchet now reports `missing source witness(es) (95)` (CI showed `refused (5)` first, which hid it); the five shown are scripts/r3_e2e/list_zero_reference_jobs.py and resolution_check.py tables. Consistent with "witness re-render pending" of b14ca03d, but I did not prove each of the 95 is the decision-745 set. PM: confirm or re-render.
- Mutants (scratch pytest plugins, nothing edited in place): M1 drop second POST_PIN_ADDED_KEY_PATHS entry -> test_hardcode_profile_migration fails (killed); M2 drop the RuntimeError catch -> 5 failures in test_test_ui_launch incl. the home-less property test (killed).
- ruff check: All checks passed. ruff format --check: 20 files already formatted. mypy (MYPYPATH=src) on profile_identity_history.py and test_ui_launch.py: Success, no issues in 2 source files. CI mypy scope is src/image_correction; no src file changed.
- Not run: the `digest_pins`/`config_profiles` set names do not exist as files; the B group files are the digest-pin tests. `changed_module_importers` not run separately beyond the files above.
- Line endings: 4 edited files briefly became CRLF through my script and were restored to LF (verified against HEAD).

Configuration audit: no new/changed configurable value; the launcher refusal reuses the existing codes. Literals touched: `POST_PIN_ADDED_KEY_PATHS` (test-only), `CONTAINMENT_MAX_SAMPLES=2000` registered safety-bound (agy file unchanged), `Binding.basis`/`Run.turn_stem` protocol-bound, `Binding.host_os` artifact-bound.

Labels: user requirement none; PM proposal = the plan in the brief; agent finding = the rows above; live evidence = the test runs listed (no live model/GPU/provider).
