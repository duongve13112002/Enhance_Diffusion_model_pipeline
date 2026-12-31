> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# Literal-table gate back to its stated scope (decision 660, R-261)

Branch `r3-literal-scope` from 367e01ba.

## User decision

660 (2026-11-22, board `q-20261122-literal-table-scope`, option A): `test_every_literal_table_has_a_reviewed_row` covers the scope its docstring states (decision-id and provider/model tables in runtime code: 98 tables, each with a reviewed row); the wide 58,746-candidate scan stays as a non-blocking report.

## Evidence (measured earlier, `tasks/R3_LMF_LINE_FAILURES_TASK.md:26`, worker s-lmffail)

| Item | Value |
|---|---|
| Scanner | `tests/support/literal_table_scan.py` (docstring lines 1-6: "syntactic candidates across runtime, operator, test, tool and configuration areas"), from 9e16a22d and 737670bd (decision-623 WIP) |
| Wide scan | 58,746 candidates in 2,115 files (tests 47,780; image_correction 5,867; tools 4,065; scripts 820; configs 214) |
| Gate scope | 98 tables in `src/image_correction` of kinds `decision-*` and `name-*`; 15 with an existing row key; 83 need a reviewed row |
| Row model | one row per table, a distinct reason of at least 60 characters (`test_rows_are_complete_and_their_reasons_are_real` forbids copied reasons), `source_sha256` bound to the current file bytes |

## Step 0

### Re-measured on this base (367e01ba, clean tree; `.tmp/litscope/measure.py`, output `.tmp/litscope/measure.out`)

| Item | Value |
|---|---|
| Wide scan | 58,800 candidates in 2,117 files (the earlier 58,746 / 2,115 is 54 / 2 lower on this base) |
| Wide, kinds | string-set 40,991; string-table 14,878; name-set 1,275; regex 1,037; data-table 272; decision-set 228; name-table 46; format-review 39; decision-table 19; decision-pairs 13; data-set 2 |
| decision/name kinds, all areas | image_correction 98 (decision-set 3, name-set 82, name-table 13); scripts 10; tests 1,424; tools 49 |
| Gate scope (kind `decision-*`/`name-*`, file under `image_correction/`) | 98; row key present 15 (hash current: 15), missing 83 |
| Inventory rows | 16: 15 in scope plus `scripts/gguf_token_counter.py::<module>::name-table::qwen35,qwen2` (outside `image_correction/`) |
| Today's gate | `compare(wide, rows)`: 58,784 unclassified, 0 stale |

Sampled six of the 83 tables by reading their lines: `config.py` planner-chain combinations (a closed ordering allowlist), `generation_registry.py:110` (`Literal["512","1K",...]`, a decision-key false positive on the wire value `512`), `planner_attribution.py:160` (a `Literal[...]` type annotation), `edit_source_approval.py:28` (`ORIGINS` record vocabulary), `vast_host.py:1031` (`VARIANT_RUNTIMES`), `correction_production.py:1296` (`("flux2", limit)` pairs). Most are type or vocabulary literals; I have not yet read the other 77, so no defect count is claimed.

### Unknowns and questions (ranked)

1. **Defect tables.** If a table hard-wires a provider/model/route in logic (decisions 315/457/589), I would write its row as `defect-pending`, `action: remove`, `owner` = a named task, quote it by file:line in the report, and NOT fix `src/` here (a runtime edit needs its own Configuration impact and plan). `test_defect_pending_rows_only_fall` stays red until the table is fixed. Is a red gate on a found defect acceptable until the owner task lands, or do you want the fix inside this task?
2. **Row outside the scope.** The scripts row stays valid if the stale check compares rows with the wide scan (it still finds that table); the unclassified check uses the narrowed scope. Alternative: delete the row. Plan takes the first; say if you prefer the second.
3. **Report location.** Plan: `literal_table_scan.report(found)` returns counts per kind and area; CLI `python -m tests.support.literal_table_scan` prints them to stdout and with `--out <path>` writes JSON, the path validated inside the project root; default writes nothing. Is stdout plus an optional `--out` enough, or do you want a tracked report file?
4. **Row binding.** Each row is bound to the whole-file sha256, so the 83 new rows (35 files, measured; `config.py` alone 27 of them) go stale when a later task edits one of those files. Plan: write them against the current bytes and state this in the report; no change to the binding design (out of scope).
5. **Scripts and tools.** `scripts/` has 10 and `tools/` 49 decision/name tables; they move to the non-blocking report with the tests. Confirm that is the intent of "runtime code" (decision 660 says `src/image_correction`).

### Plan

1. Scanner (`tests/support/literal_table_scan.py`): add `GATE_KINDS` (the five decision/name kinds), `GATE_AREA = "image_correction/"`, `gate_scope(found)` and `report(found)`; the CLI above; `scan`, `scan_modules`, `scan_data`, `compare` unchanged, so `test_literal_table_scan.py` and `test_c56_scan_coverage.py` (synthetic wide-scope tests) keep passing.
2. Gate test (`tests/unit/test_src_no_literal_tables.py`): `test_every_literal_table_has_a_reviewed_row` uses `gate_scope(found)`; `test_no_row_outlives_its_table` compares against the wide `found`; add `test_wide_scan_is_a_report_that_never_fails` (asserts only that the report sums to the scan count, quotes the number via `record_property`); `test_the_patterns_find_what_they_are_for` and the other tests unchanged (`test_c56_literal_gate.py` imports the ceiling test, signature kept).
3. Inventory: 83 rows, each written after reading that table's lines, own reason of at least 60 characters naming the table's role, class from `ACTIONS`, `source_sha256` of the file now. Re-read the 15 existing rows against their lines before keeping them. Update the inventory `purpose` text to the narrowed scope.
4. Class sweep: grep showed consumers only in `test_literal_table_scan.py`, `test_c56_scan_coverage.py`, `test_c56_literal_gate.py`, `test_hardcode_gate_blind_spots.py` (uses `source_files` only) and task/decision documents; run all four with the gate test.
5. Check: ONE `test_slot.py` pytest command (`-n 2`, basetemp `.tmp/litscope/bt`), Ruff, `ruff format --check`, mypy on the changed files, 3-6 mutants on scratch copies (gate_scope area filter, kind set, stale comparison, report sum), scratch removed.

Self-note: the task text says "root `test_slot.py`"; the file is `tools/agent-workflow/test_slot.py`, used as the footer says.

## Result (Step 0 approved; PM answers 1-5 applied)

- Gate scope: before, the gate compared all 58,784 unclassified candidates; after, 98 tables (decision-set 3, name-set 82, name-table 13, all under `image_correction/`), each with one reviewed row: 15 existing (re-read against their lines, reasons still match, hashes current) plus 83 new, each written from that table's lines. Inventory 16 -> 99 rows (the 99th is the kept `scripts/` row, valid through the wide stale check). Defect tables: 0 (no table hard-wires a provider/model/route in logic from the lines read; no `defect-pending` row).
- Wide scan: `python -m tests.support.literal_table_scan [--out PATH]` prints the report (58,801 candidates in 2,117 files, gate scope 98, outside 58,703; by area: tests 47,836, image_correction 5,866, tools 4,065, scripts 820, configs 214); `--out` refused outside the project root; never fails.
- False positive kept as a row: `generation_registry.py:110` (`512` is a Gemini image-size wire value), class protocol-bound with that reason.
- `safety-bound` added to `ACTIONS` for the two decision-217 credential refusal guards (`vast_host.py:4077`, `vast_remote.py:255`); CLAUDE.md section 5 lists it as a class.
- Observation, unproven: `planner_attribution.attempt_scope` returns `claude` or `local` only (`planner_attribution.py:187-190`), so any non-Claude provider id would be labelled `local`; whether a Gemini planner attempt reaches it is not traced. It is an attribution label, not a deployment choice, so the row is protocol-bound.
- Checks: 146 passed (`test_src_no_literal_tables`, `test_literal_table_scan`, `test_c56_scan_coverage`, `test_c56_literal_gate`, `test_hardcode_gate_blind_spots`, one command, `-n 2`); Ruff clean; `ruff format --check`: "3 files already formatted"; mypy: 2 errors in unchanged lines (`literal_table_scan.py:351` `def visit` untyped, `test_src_no_literal_tables.py:52` `scan.source_files`), none in changed lines.
- Mutants: 8 of 8 killed (area filter, kind filter, outside-gate count, containment check, safety-bound class, name-set kind, stale check on gate scope, gate on wide scan), each on a scratch copy.
- Staleness: rows bind the whole-file sha256; a later edit of any of the 35 files (27 rows in `config.py`) fails its rows until re-reviewed.
- Scratch `.tmp/litscope/` removed. Git: nothing run.
