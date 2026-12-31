> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R3-EXPLICIT-CONFIG attempt 3: delta re-review 2 (Claude)

- Reviewer: `opus-explicit-config-rerev2` (Claude Opus 5.5, effort high), fresh; decision 112 step 4, second and last round.
- Scope: `git diff 76cc9c03 019db1b9`, worktree `.tmp/worktrees/r3-explicit-config`.
- **Verdict: RETURN.** N1, R1, N2, N5 and the flaky test are fixed with no regression. The N3 fix is the case brief check 3 names as P2: the process logs a warning, then keeps reading the first root's tables (N3r, reproduced). No entry point reaches it (see N3r). The PM may downgrade it to P3 on that basis; if so, the verdict is ACCEPT.

## Per-finding status

| # | Status | Evidence |
| --- | --- | --- |
| N1 (P2) | **Fixed** | `image_generation.py:793-806` merges `language_data_bindings(closure file names)`. The closure contains `language_tables.py`, so both tables are bound. `wp8_evaluation.py:1228-1232` hashes both files under the root, records `null` when one is absent and refuses a link. `reviewed_placement.py:476-501` keeps the per-file hash cached and binds the digests on every call. The table caches make this cheap: `active_*` and `count_numerals.py:1373`. Test `test_a_table_edit_changes_every_implementation_identity[numerals\|gate]` requires all 7 identities to change and to be restored. Mutants M1-M3 below were killed. |
| N1 sweep claim | **Confirmed** by my own search | (a) Every non-import mention of a consumer module (`_MODULE_TABLES` keys) in `src` and `scripts` is one of the 4 bound lists: `flux2_private_http:260/285`, `gemini_reference_smoke:196/221`, `images_edit_served_evidence:265/290`, `qwen21_qualification:373/398`. The WP9 manifest goes through `language_data_bindings`. (b) The only whole-package or closure hashes are `glob`/`rglob("*.py")` at `image_generation.py:721`, `reviewed_placement.py:486` and `wp8_evaluation.py:1222`, all 3 now bound. (c) Single-file `__file__` hashes (`editor_smoke:1331`, `flux2_smoke:1304`, `flux2_reference_smoke:481`, `scripts/qwen21_condition_size_compare:175`) cover probe scripts that read no table. (d) Every module that reads a table (`active_keyword_gate_tables`, `active_numeral_languages`, `enabled_numeral_languages`) is a `_MODULE_TABLES` key or reaches the tables through one. |
| R1 | **Fixed** | `test_auto_reference_release_gate.py:549` uses `make_gemini_editor_settings(...)`. The implementer reported both tests passing; not re-run here (unchanged bytes). |
| N2 (P3) | **Fixed** | Two new tests check that the language root is configured after `load_runtime_settings` and after `cli.main`. The implementer's MN4 and MN5 (= MA and MB) were killed. |
| N3 (P3) | **Partly fixed, see N3r** | The cache now resets for a root that has the tables, which is tested. A second root without the tables gets a warning but no refusal. |
| N4 | Residual P3 (implementer's choice, fails closed) | Unchanged |
| N5 | **Fixed** | `test_language_tables.py:564`: `both == gate_bytes + numerals` |
| Reseed flake | **Fixed, test only** | `git diff --stat 76cc9c03 019db1b9 -- src` lists only the 4 identity/logging files. `_reseed_first_seed` itself is unchanged. With `randbelow → starts-1`, each case gives the same result it gives for every possible draw: (0,3)/3 → start 1, collides → None; (0,1)/1 → start 1, collides → None; (0,3)/2 → start 2, free → 2. The test is deterministic. |

## New finding

| # | Sev | Where | Input / probe | Observed vs expected | Impact | Minimal fix | Evidence |
| --- | --- | --- | --- | --- | --- | --- | --- |
| N3r | **P2 per brief check 3** (no production path, see Reachability) | `language_tables.py:375-382` `configure_language_data_root_if_present` | `.tmp/rev/p_n3.py`: `load_runtime_settings("configs/dev.yaml", A)` (A has the tables), then `load_runtime_settings("configs/dev.yaml", B)` (B has `configs/dev.yaml` and no `configs/languages/`) | Logs `language_data_root_unchanged requested_root=B configured_root=A`. Then `language_data_root() == A`, `read_word_numerals("deux chats").complete` is True (A's tables), and `implementation_digest()` is unchanged. **`wp8_evaluation.implementation_closure(B)` records `null` for both tables while A's tables drive the run.** Expected (brief check 3): a refusal or a fresh load. A fresh process for B refuses at first use. | The run for root B succeeds with another root's tables. A WP8 run frozen under B binds `null` tables, so a later re-sealed edit of A's tables does not stop B's later phases. | When the requested root lacks the files and differs from the configured root, unconfigure: reset `_ROOT`, `_KEYWORD_GATE` and `_NUMERALS` to `None`. The next consumer then fails with `LanguageTablesError`, ideally naming the requested root. Or raise immediately. Tests that load table-less temp roots and then read tables must create the files, or reconfigure the repo root explicitly. Also fix the docstring at `:366-369`: one sentence says the consumer "fails ... instead of reading another location", the next says it "keeps reading them". | reproduced |

**Reachability of N3r.** All 61 `load_runtime_settings` call sites in `src` and `scripts` pass the process's single root. That root is `args.project_root`, the script's `ROOT`, or `run.store.project_root` in `wp8_live:1187`, `wp8_live_process:389/569` and `wp8_evaluation:1110/1162`, where it equals the CLI root. No production process names two roots. It is reachable in-process: tests (the autouse conftest root) and library embedding. That is why the previous round rated it P3. I classify it P2 only because brief check 3 names exactly this case.

## Check 4: callers of `placement_implementation_sha256` (raises without a configured root)

- Direct calls: `reviewed_placement.py:647` (`validate_proposal_configuration`), `:722` (`validate_stored_proposal`) and `:913` (`publish_pending_placement`).
- Their callers:
  - `cli.py:2105/2112`, behind `cli.main:2285`.
  - `correction_runtime.py:587` and `:1209` (the publisher, from `correction_production.py:450/956`).
  - `correction_review_operator.py:3127/3197`.
  - `reviewed_authorizations.py:692/1089/1939`.
- Every one runs on a `ResolvedRuntimeSettings`. Outside tests, those are built only by `load_runtime_settings`, which configures the root, or by `resolve_runtime_settings` derived from an already loaded `resolved` (11 sites, all `resolved.project_paths.root`). `scripts/check_evidence_composition.py:119` loads first.
- `LanguageTablesError` is a `ValueError`. `correction_runtime.py:1202-1220` catches only `CorrectionJobConflictError`, so publication propagates the error: fail-closed.
- The generation identity (`require_generation_evidence` at `editor_service.py:1560`, `image_generation_client.py:164` and `reference_generation.py:569`) is reached through `managed_service_server` (started from `cli`) and `generation_pipeline_runtime.py:1061/1070` (from `resolved`).
- The `__main__` modules that never configure the root (`editor_worker`, `sam3_worker`, `dino_*`, `flux2_smoke`, `wp8_editor_comparison`, `verify_evidence_bindings`, `rebind_evidence`, ...) call none of the three identities and import no consumer module. `editor_worker` imports only `ReferenceGenerationLimits` and `REFERENCE_RUN_KIND`. The WP8 closure hashes files directly and needs no configured root.
- No multiprocessing pool exists.
- Result: every path configures the root first or fails closed.

## Mutants (scratch `.tmp/rev/mut`, `test_language_tables.py -k "identit or wp8 or second_root"`)

Baseline on the scratch copy: `test_language_tables` + `test_generation_count_reseed`: 129 passed, 2 skipped (symlink tests, Windows).

| # | Mutant | Result |
| --- | --- | --- |
| M1 | `@functools.cache` back on `placement_implementation_sha256` (first root's digest sticks) | Killed (3 failed) |
| M2 | `path.stem` instead of `path.name` in the generation binding (empty bindings) | Killed (3 failed) |
| M3 | WP8 closure hashes only `keyword_gate.json` | Killed (2 failed) |

## Not run

- Ruff, mypy and flake8: no concrete suspicion; the author ran them on the final bytes.
- The implementer's 23-file focused set and MN1-MN6: unchanged bytes.
- `test_auto_reference_release_gate` (R1): the diff alone shows the fix.
- Symlink tests: they skip on Windows; Ubuntu CI runs them.
- Full suite: worktree rule.
- GPU, network.

## Handoff

- **Current status:** re-review 2 done. Verdict RETURN on N3r alone (P2 per brief check 3; no production path).
- **What was already done:** all checks above. Scratch `.tmp/rev` removed; no process left running.
- **What the next agent must do:**
  - PM: decide whether N3r blocks, given no production entry point reaches it.
  - If it blocks: make a table-less second root unconfigure the language root (or refuse), fix the docstring, add a test (A configured → B without tables → table read raises), and adapt the tests that rely on the fallback.
- **What must not be repeated:** M1-M3, the N1 sweep, the check-4 caller sweep, the reseed-test analysis (all on these bytes).
