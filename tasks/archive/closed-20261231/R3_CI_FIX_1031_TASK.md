> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R3_CI_FIX_1031: CI 41120515984 failures after the T-COUNT-REFS and T-PLANNER-EFFORT merges

R-IDs: R-261, R-259. Decisions 538, 540, 543.

## Failures (CI run 41120515984 on `1f797995`, Windows + Ubuntu, every shard)

1. `tests/unit/test_auto_reference_atk_table.py::test_every_attack_row_names_existing_tests[ATK-NEG-03]`: the table names `keywords::test_an_unproven_count_yields_no_keyword`, which T-COUNT-REFS (decision 538) removed or renamed.
2. `tests/unit/test_merged_vlm_escalation_config.py::test_every_committed_profile_with_a_claude_block_declares_the_role_off`: `KeyError: 'roles'`.
3. `tests/unit/test_object_fit_config.py::test_the_disabled_block_leaves_each_pinned_config_digest_unchanged[configs/dev.yaml]` and `[configs/linux-h200.yaml]`: pinned digests moved.
4. `tests/unit/test_profile_reader_strictness.py::test_no_profile_reader_uses_a_plain_safe_load`: a new plain `safe_load` reader (likely `scripts/planner_effort_ab.py`).
5. `tests/unit/test_sqlite_driver.py::test_driver_import_chokepoint`: `scripts/planner_effort_ab.py` line 216 imports the sqlite driver outside the chokepoint.

## Fix log

Step 0: none, PM-specified.

| # | Fix | Where |
|---|---|---|
| 1 | ATK-NEG-03 now names `test_a_zero_or_unclausable_count_yields_no_keyword_and_says_why` (decision 538: an unreadable count no longer excludes by itself; zero is `count_zero`, an unclausable count a recorded `negation_scope_unproven`) beside the kept zero-count test | `tests/unit/test_auto_reference_atk_table.py:28` |
| 2 | The failing file is the new fragment `configs/overlays/planner-effort-ab.example.yaml` (`claude.escalation` is `{enabled: false}`, no `roles`), not a profile reading a removed structure; the guard keeps its invariant for every profile and asserts the fragment is exactly `{"enabled": False}` | `tests/unit/test_merged_vlm_escalation_config.py:44,99` |
| 3 | `PRE_BLOCK_DIGESTS` dev `4122aece...` -> `017c9759...`, linux-h200 `58370e75...` -> `e3e0e0b6...` (equal to the golden pins in `test_auto_reference_off_golden`). Proof: a scratch dump of each resolved identity payload with the decision-540 keys reverted (`claude.max_output_tokens` 8192, the four global thinking keys restored, `role_inference` and `thinking_evidence` deleted) reproduces both old digests exactly | `tests/unit/test_object_fit_config.py:85-93` |
| 4 | `arm_profile` reads base and overlay through `image_correction.config.load_profile_yaml`; no allowlist entry (the guard allows only non-profile files with their own schema; this script merges and re-dumps profiles) | `scripts/planner_effort_ab.py:113-116` |
| 5 | `_ledger_counts(path, policy)` opens the ledger through `SqliteDriver(policy).connect`, the policy from the arm profile's `claude.ledger.sqlite_policy()`; no direct `sqlite3` import | `scripts/planner_effort_ab.py:215-230,319` |

Sweep: grep over `scripts/` and `src/` finds no other plain-`safe_load` profile reader (the 6 left in scripts are the guard's allowlisted non-profile files) and no other direct sqlite import (only `sqlite_driver.py` and the allowlisted `correction_jobs.py`); both guards scan `src` and `scripts`.

## Commands and results

- Test sets (one run, `test_slot.py`, `-n 2`, private basetemp): atk_table, merged_vlm_escalation_config, object_fit_config, profile_reader_strictness, sqlite_driver, config_key_effect, evidence_hash_scopes, json_depth, call_limit_null, vlm_provider_neutral, count_refs_538, auto_reference_keywords, planner_effort_ab, claude_arm_report, auto_reference_off_golden: 1520 passed, 1 warning. No profile changed, so no wider configs sweep.
- After a mypy fix (None-check on `settings.claude`): profile_reader_strictness, sqlite_driver, planner_effort_ab: 172 passed.
- Ruff check and `ruff format --check` on the 4 changed files: "All checks passed!" and "4 files already formatted". mypy (`MYPYPATH=src`) on `scripts/planner_effort_ab.py`: "Success: no issues found in 1 source file". Without MYPYPATH it reports import-untyped for `image_correction` (environment, not the change).
- Mutants (scratch copies, focused tests, all 5 killed): M1 role assertion flipped to on; M2 `load_profile_yaml` back to `yaml.safe_load`; M3 `import sqlite3` re-added; M4 dev pin one nibble changed; M5 ATK row back to the removed test name.

## Configuration audit

None expected beyond pins: no new service, backend or user value. The two pin changes are derived digests (`artifact-bound` test data) from the decision-540 keys audited in T-PLANNER-EFFORT. `_ledger_counts` takes its SQLite driver policy from the profile (no hidden default). The 5 s read timeout there is the existing literal, `protocol-bound` (read-only diagnostic count).
