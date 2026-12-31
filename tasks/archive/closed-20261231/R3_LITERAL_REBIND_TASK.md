> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R3 literal-table rows rebind after the decision 659 merge

Branch `r3-litrebind` from `r3-batch-20261011` bbfbbdcb. Gate: `tests/unit/test_src_no_literal_tables.py` (decision 660). On bbfbbdcb: 2 failed (35 inventory rows without a table, 35 unrowed tables in the edited files). R-IDs: R-261. Change kind: fix; Configuration impact: None (a test inventory JSON only; no runtime code, profile or default changes).

## Step 0
Measured with `.tmp/litrebind/measure.py` (read-only scan of the gate and wide scan against the inventory):
- Stale rows: 35 (config.py 28, count_qualification.py 4, vast_host.py 2, vast_remote.py 1). Unrowed gate tables: the same 35 keys. All 35 stale keys exist in the current scan: 35 of 35 are `source_sha256` mismatches, none is a missing key.
- Old row to new table mapping: identity. `.tmp/litrebind/mapcheck.py` scanned the four files at the pre-split parent (`bbfbbdcb^1`, `git show`) and now: config.py 495 candidates, count_qualification.py 40, vast_host.py 100, vast_remote.py 73; the occurrence-key sequence is identical in all four (`same key sequence: True`), and the parent inventory already carried the same 28/4/2/1 rows. The split diff adds no line to any of these tables (its only added line with a provider name is `source_counter() == "vlm"`, a comparison). So the `#2..#4` occurrence keys did not shift; the table bytes did not change; the file hash did.
- Plan: for each of the 35 keys read the table lines on this commit (`dump.txt`), check the old reason against them, write a new reason from the lines (no template, all 35 distinct, each at least 60 chars), set the file's current sha. Class changes only where reading disagrees; defect rows listed with file:line. Never touch `defect_pending_ceiling`.
- Finish line: gate test passes (unrowed 0, stale 0), class-sweep registries run once and listed, JSON diff is exactly 35 rows x (reason, sha).

## Log
- Read all 35 tables beside their old reasons. Result: 34 old reasons matched the lines; reasons were rewritten from the lines anyway. One old reason was wrong: `config.py::<module>::name-set::claude,gemini#4` (`COUNT_COUNTER_KINDS`, config.py:7758) was described as "used to iterate the counter kinds of a count route", but `grep -rn COUNT_COUNTER_KINDS src scripts tests tools` finds only its definition: an unused mirror of the `CountCounterKind` Literal. Kept as `protocol-bound / keep` with the true reason; deleting the constant plus its row is a P3 cleanup for the PM (not done: no source edit in this task).
- Two reasons gained their consumer after checking it: `OPENAI_IMAGES_RESTRICTED_LICENSES` (read at config.py:4274 for the license acknowledgement) and `CLOUD_PLANNER_MEMBERS` (config.py:14623: a chain holding a cloud member is refused when `policy.allow_cloud` is off).
- Defects: none. No table hard-wires a provider or model choice in logic (decisions 315/457/589). Checked the candidates: the `("claude", "sam", "gemini")` loop at config.py:8056 enforces block presence only; `PlannerChainMember.provider_id` (config.py:5048) maps a member kind to its provider id, the kind being the profile value; `key_file_bindings` (config.py:14033-14041) binds a profile path to a credential role. `defect_pending_ceiling` stays 0.
- `tests/support/literal_table_inventory.json`: `git diff --numstat` is `70 70` = 35 rows x 2 lines (reason, `source_sha256`); no key, class, action or owner changed.

## Result
- Gate before: `test_every_literal_table_has_a_reviewed_row` and `test_no_row_outlives_its_table` failed (35 and 35). After: both pass, `measure.py` prints `unrowed 0`, `stale 0`.
- Run: `tests/unit/test_src_no_literal_tables.py`, `test_literal_table_scan`, `test_c56_literal_gate`, `test_bound_scope_ties`, `test_ceiling_compare_scan`, `test_float_ceilings`, `test_prompt_value_registry`, `test_config_key_effect`, `test_evidence_hash_scopes`, `test_json_depth`: 665 passed, 2 errors (below).

## Class sweep (registries keyed by occurrence and bound to the source)
Run once: `test_language_table_ratchet`, `test_le_cap_ratchet`, `test_ceiling_compare_ratchet`, `test_bound_scope_ratchet`, `test_int_ceilings`. Seven failed and one file errored; none was moved by the split:
- The split added no `le=`, no literal comparison and no table (checked on the added lines of `git diff -U0 bbfbbdcb^1 bbfbbdcb -- src`), and it changed none of these registries (`git diff --stat` of `tests/fixtures` and `tests/support`: only `repin_638.json`, `cloud_verifier_stack.py`, `config_effect_allowlist.py`).
- `test_le_cap_ratchet` (2): 1036 unclassified caps in files such as `audit_plan.py`; `test_ceiling_compare_ratchet` (2): 778 limits without a row and 51 registry sites gone; `test_bound_scope_ratchet` (1): 298 unclassified bounds (scripts and runtime); `test_language_table_ratchet` (2): unregistered tables in tests and `STANDALONE_OPTIONAL_SECTIONS 10 > 7` (the table's keys are identical before and after the split). Wholesale registry drift predating the split; not touched. `test_int_ceilings`: collection error `knowledge_api` has no `_MAX_PAGE_SIZE` (module untouched by the split).
- Not proven by running the parent tree: the shell guard refuses `git archive`, so I could not run these tests at `bbfbbdcb^1`; the attribution rests on the diff evidence above.

## not_run
`config_profiles`, `digest_pins`, `changed_module_importers`: no runtime, profile or digest-pinned file changed (JSON test inventory only). Ruff: no Python file changed.
