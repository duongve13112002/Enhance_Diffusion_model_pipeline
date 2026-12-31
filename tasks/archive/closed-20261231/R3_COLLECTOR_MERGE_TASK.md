> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R3-COLLECTOR-MERGE task (decision 349; R-161, R-114, R-115, R-258)

- **Role:** `sonnet-collector-merge`, implementer, Claude Sonnet 5.5, effort high. Worktree `.tmp/worktrees/r3-e2e-collector`, branch `r3-e2e-collector-20261009`.
- **Trivial:** no.
- **Status:** done, ready for PM review. The PM approved the plan with one addition (digest check of the 4 archived entries). Merge `9c230cc9` applied, uncommitted; the PM commits.

## Step 0

### Sizing facts (read-only, merge applied, conflict markers only in 2 docs)

- Tests run (collector modules plus `test_evidence_hash_scopes`, `test_auto_reference_off_golden`, `test_json_depth`; list in `.tmp/r3-collector-merge/tests.txt`): **6786 passed, 1 skipped, 17 failed**, 276 s, `-n 2`, through the test slot. Log `.tmp/r3-collector-merge/run2.txt`.
- Import origin asserted: `image_correction` resolves to the worktree `src` with `PYTHONPATH` set to the worktree `src` (without it, it resolves to the main checkout).
- The 17 failures fall into three causes:

| # | Failures | Cause | Where the fix goes |
|---|---|---|---|
| A | 15 in `test_r3_e2e_generator.py` | `pipeline_for()` validates the example profile's `generation_pipeline` block with the registry model `generation_registry.GenerationPipelineSettings` after dropping only `retrieval` and `enhancement`; `config.GenerationPipelineSettings` now also owns `acceptance`, `deadlines`, `store`, `admission`, `roster_style` (and optional `correction`, `count_reseed`), which the registry model forbids. | test only: keep the keys in the registry model's `model_fields`. |
| B | 1 in `test_e2e_label_tooling.py::test_generator_cli_overrides_and_refusals` | Subprocess loads `EvaluationConfig` with `knowledge_export` and fails `language data root is not configured: call configure_language_data_root(project_root)`; the generator CLI path does not configure the language data root the way `load_runtime_settings` and the CLI do (`configure_language_data_root_if_present`, `language_tables.py:367`). | most likely a script (`tool_config.py` / `generate_images.py` entry); to be confirmed by reading the load path. |
| C | 1 in `test_r3_e2e_knowledge_export_a8.py` | `knowledge_index._project_snapshot()` gained required keyword `projection: TextProjection` (`knowledge_index.py:371`); the test calls the private function without it. | test only: pass `settings.text_projection` as the production caller does (`knowledge_index.py:296`). |

Not yet checked: whether the seven scripts still import and run their `--help`/dry-run paths; ruff, flake8, mypy; the Claude client and ledger paths beyond what the tests cover (the collector tests passed there).

### Unknowns and failure modes

- The doc budget for `tasks/LESSONS_LEARNED.md` is 20000 characters (`tools/agent-workflow/doc_budgets.json`); the batch head file is 19985, the collector side is 157 KB (old, uncondensed). A union cannot fit.
- `scripts/r3_e2e/README.md`: collector side 282 lines (118-400), batch side 119 lines (400-519); both may repeat headings.
- Other batch tests that mention `r3_e2e` (`test_claude_usd_budget`, `test_count_set_generation`, `test_gpu_preflight*`, `test_process_origin`, `test_method_comparison`, `test_r3_e2e_edit_driver`, `test_r3_e2e_generation_driver`, `test_r3_e2e_generation_http`, `test_r3_e2e_rebind_evidence`) and `tests/support/config_effect_allowlist.py` now see the collector's changed `scripts/r3_e2e/*`; they were not in the brief's list.
- The collector scripts could have drifted in ways their doubles do not exercise (configuration contract of `tool_config.py` vs `RuntimeSettings`).

### Questions (ranked, with proposed answers; I proceed on these unless told otherwise)

1. **LESSONS_LEARNED conflict.** The collector's only additions over the merge base are 4 dated entries (28 lines; 2026-10-09 refusal evidence field, SQLite fixture close, boundary double, copied-fixture closure). They do not fit under 20000. *Proposed:* take the batch-head file as is, move the 4 entries verbatim to a new `tasks/archive/LESSONS_LEARNED-entries-collector-2026-10-09.md` with a one-line header, and leave "Recent entries" at "None live". The PM can promote a digest line later. (Reversible; logged as "PM decision pending user review" in this file only.)
2. **README conflict.** *Proposed:* keep both sides, collector section first then batch section, merge duplicated headings by hand without dropping text; no archive needed unless a duplicate is byte-identical.
3. **Extra tests.** *Proposed:* also run the batch tests that mention `r3_e2e` (listed above) once, as a sibling sweep for the merged `scripts/r3_e2e/*`; failures there get the same class of fix inside collector files only.
4. **Failure B.** *Proposed:* fix in the collector's own script load path (call `configure_language_data_root_if_present(project_root)` where the script loads `EvaluationConfig`), no `src/` change. If reading shows `src/` must change, I stop and ask.
5. **Scope of "run against today's `src/`".** *Proposed:* per script, a CPU `--help` or dry-run in a scratch copy of the project layout with generated dummy config, no network, GPU or credentials; `generate_images.py` gets the config contract check (Configuration audit rows) against `RuntimeSettings`/`GenerationPipelineSettings`.

### Plan

1. Resolve the two doc conflicts (answers 1 and 2). Check: no markers left, LESSONS under 20000, `doc_budgets.json` check passes.
2. Fix A (test helper), C (test call), B (script load path); read each script's imports and config use against `config.py`, the generator registry, the Claude client and the ledger, and record the drift found, even where tests pass.
3. Run the collector tests, the three named tests, then the answer-3 sweep. Check: 0 failed.
4. Run ruff check, ruff format --check, flake8, mypy on the changed files; quote exact output.
5. `--help`/dry-run of the seven scripts (answer 5).
6. Targeted mutants (3-5) on changed lines on a scratch copy; clean `.tmp/r3-collector-merge`, keep small reports.
7. Fill Results, Configuration audit, checks table, `not_run` and the four handoff labels in this file. Reply in about 10 lines. The PM commits.

### Finish line (checkable)

`git status` shows no unmerged paths and no conflict markers; collector tests, the three named tests and the sweep: 0 failed; ruff, flake8, mypy clean on changed files (output quoted); LESSONS under 20000; every `src/` change justified here (expected: none); `.tmp/r3-collector-merge` removed; no process left running.

### Configuration impact (draft, runtime scripts only)

- Expected `None` for new settings: no config path is added. Drift fixes only change how an existing script loads existing settings (language data root, answer 4) and how tests build the registry model. Rows are confirmed in the Configuration audit after the fixes.

## PM approval and additions

- Approved as proposed (answers 1-5), plus: check the 4 archived entries against the batch digest and list missing prevention rules here, without adding them to `LESSONS_LEARNED.md`.

## Steps

1. Doc conflicts. README: both sides kept (collector section, then batch section), markers removed, runs of blank lines collapsed (4 blank lines differ from the collector side). LESSONS: batch-head file taken (19985 chars, budget 20000); the 4 collector entries archived verbatim in `tasks/archive/LESSONS_LEARNED-entries-collector-2026-10-09.md`. Git index: `git checkout 9c230cc9 -- tasks/LESSONS_LEARNED.md` staged that file; `scripts/r3_e2e/README.md` stays `UU` for the PM to `git add`.
2. Drift A (15 tests): `pipeline_for()` keeps only `GenerationPipelineSettings.model_fields` instead of dropping two named sections. Drift C: `_project_snapshot(..., projection="canonical_json_v1")`, the value every committed profile declares. Drift B (real script defect): `tool_config.load_config` now calls `configure_language_data_root_if_present(root)` before validation, as `load_runtime_settings` and the CLI do. Before, every collector script that validates a transfer phrase failed with "language data root is not configured" in a fresh process; tests hid it through the autouse fixture. Two tests that run the entry point against a synthetic root now copy `configs/languages` into it (the batch convention in `tests/conftest.py`).
3. Lint drift: five E501 lines (four trailing `# type: ignore[union-attr]` in `test_r3_e2e_collector_a7.py`, one runner string in `test_e2e_label_tooling.py`) made `flake8 tests` fail; fixed. `tests` are not under mypy (`files = ["src/image_correction"]`), so the ignores were inert.
4. Script checks, mutants and cleanup: below.

## Results

`src/`: no change (`git diff 9c230cc9 --stat -- src` is empty); no `src/` change was needed.

### Checks

| Check | Scope | Result |
|---|---|---|
| Collector modules + `test_evidence_hash_scopes`, `test_auto_reference_off_golden`, `test_json_depth` (list `.tmp/r3-collector-merge/tests.txt`) | pytest `-n 2`, through the slot, worktree `src` | before fixes 6786 passed, 1 skipped, 17 failed; **after: 6803 passed, 1 skipped, 0 failed** (272 s). The skip is a symlink test needing privileges (`test_r3_e2e_yield.py:1418`). |
| Sweep: 11 other test files that mention `r3_e2e` (`.tmp/r3-collector-merge/sweep.txt`) | same | 910 passed, 1 skipped (`test_vast_remote_session.py:1881`, symlink privilege), **1 failed**: `test_r3_e2e_generation_http.py::test_the_cli_flag_reaches_run_live` (`--preflight-profile` required). Pre-existing at the batch head, not collector drift: `scripts/r3_e2e/run_generation_e2e.py`, that test and all of `src/` are byte-identical to `9c230cc9` (reasoned from `git diff 9c230cc9 --stat`; not rerun at the head). Not fixed: outside the collector scope, PM to assign. |
| `ruff check` | 28 changed `.py` files; then `src tests scripts` | `All checks passed!` (both) |
| `ruff format --check` | 28 changed files; then `src tests scripts` | `28 files already formatted`; `951 files already formatted` |
| `flake8` | `src tests` (CI scope) and `scripts/r3_e2e` | no output (clean); before the fix 5 E501 |
| `mypy` (project config) | `files = src/image_correction` | `Success: no issues found in 298 source files` |
| `--help` | `collect_references`, `review_references`, `add_review`, `generate_images`, `generate_label_page`, `unblind_e2e_results` as fresh `-X faulthandler` processes, worktree `src` | all exit 0 |
| import | `knowledge_export`, `tool_config`, `display_binding`, import origin asserted under worktree `src` | ok |
| import names | AST sweep of every `from image_correction... import name` in `scripts/r3_e2e/*.py` | 118 names, 0 missing |
| Real-config CLI run | `test_generator_cli_overrides_and_refusals` runs `generate_images.py` in a subprocess with the committed example config and a synthetic prompt set | passes after drift B. A dry-run with the live prompt set is `not_run`: `.tmp/pm-input/E2E_PROMPTS.json` is not in the worktree and `data/private` stays untouched. |
| Mutants (scratch copy, baseline 2 passed) | M1 remove the `configure_language_data_root_if_present(root)` call; M2 point it at `root / "nowhere"` | M1 killed (`test_generator_cli_overrides_and_refusals`); M2 killed (2 tests). The scratch import origin came from `-o pythonpath` only (no separate assertion). Test-only edits hold no runtime logic and are not mutated. |

### Files changed by this task (on top of the merge)

`scripts/r3_e2e/tool_config.py`; `tests/unit/test_e2e_label_tooling.py`, `test_r3_e2e_collector_a7.py`, `test_r3_e2e_generator.py`, `test_r3_e2e_knowledge_export_a8.py`; `scripts/r3_e2e/README.md` (conflict resolved); `tasks/LESSONS_LEARNED.md` (batch-head content); new `tasks/archive/LESSONS_LEARNED-entries-collector-2026-10-09.md`; this file.

### Prevention rules of the 4 archived entries that the live digest lacks (for the PM to fold in within the budget)

Checked by keyword search of the 19985-character digest (`sqlite`, `closing`, `boundary double`, `untargeted`, `anchor`, `closure`, `package marker`, `refusal`, `field context`, `keyed record`) and by reading the mutant and copied-tree lines (28, 29).

| Entry | Prevention rule | Digest status |
|---|---|---|
| Refusal evidence must carry the deciding field | Every refusal site that scans a keyed record attaches the key and a bounded text window; scan before building the model; one test per scan site asserting field and context | **missing** |
| Close SQLite fixtures before Windows deletion | `contextlib.closing` around the connection (the `with sqlite3.connect` form commits, it does not close) before deleting a test-owned ledger | **missing** |
| Isolate the intended gate in a boundary double | Make every untargeted boundary field valid before corrupting one; inspect surviving-mutant paths and rerun only the corrected target | **partly**: line 28 covers "count a mutant only when the intended assertion fails", not the valid-untargeted-fields rule |
| Copied-fixture closure and mutant anchors | Copy the explicit conftest dependency closure and package marker, assert copied import origin, require a passing baseline; anchor mutants by full branch context | **partly**: line 29 covers import origin and a passing baseline, not the conftest closure or the branch-context anchor |

### Configuration audit

No configuration path is added, renamed or changed; `configs/` and `src/` are untouched.

| Changed value | Config path | Validation | Example/profile | Override or failure test | Literal class |
|---|---|---|---|---|---|
| Language data root named before validating the evaluation config | none: the root is the `--project-root` argument, already validated by `project_path` | `configure_language_data_root_if_present` resolves the root inside the project and drops it when the files are absent | `configs/languages/*.json` (existing) | `test_generator_cli_overrides_and_refusals` (fresh process, synthetic root with the files); mutants M1, M2 | no new literal |
| `projection="canonical_json_v1"` in a test call | `knowledge.text_projection` (existing, all committed profiles) | `TextProjection` literal, `knowledge_text_projection.py:34` | `configs/dev.yaml:1625` | `test_package_projects_into_the_index_and_binds_the_shown_concept` | `test-only` |
| Registry field filter in `pipeline_for` | `generation_pipeline.*` (existing) | `GenerationPipelineSettings.model_fields` | `configs/qwen-image-2-1.example.yaml` | 15 generator tests | `test-only` |

### not_run

- Full suite (the Ubuntu CI is canonical); GPU, network, provider calls, live prompts; a rerun of the pre-existing `test_the_cli_flag_reaches_run_live` failure at the untouched batch head.

### PM decision pending user review

- LESSONS archive instead of union (question 1), approved by the PM. Nothing else open.

### Handoff labels

- **Current status:** merge applied and drift fixed in the worktree, uncommitted; the README conflict is still `UU` in the index.
- **What was already done:** the items above; scratch `.tmp/r3-collector-merge` reduced to five small logs.
- **What the next agent must do:** the PM runs `git add` on the resolved files, commits the merge, edits R-161, folds the 4 digest rules into LESSONS, assigns the pre-existing `test_the_cli_flag_reaches_run_live` failure.
- **What must not be repeated:** the 6803-test run and the sweep on these bytes; the language-root fix belongs in `load_config`, not in each entry point.
