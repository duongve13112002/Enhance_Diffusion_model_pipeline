> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R3-EXPLICIT-CONFIG attempt 2: delta re-review (Claude)

- Reviewer: `opus-explicit-config-rerev` (Claude Opus 5.5, effort high), fresh; decision 112 step 4.
- Scope: `git diff dffdf7a0 1c0906b7` plus the merge resolution `15ffe1c0` (HEAD), worktree `.tmp/worktrees/r3-explicit-config`.
- **Verdict: RETURN.** One blocking P2 (N1): the F2 fix misses three package-wide evidence identities (same bug class). Every other finding is fixed. The merge resolution is sound.

## Per-finding status

| List | # | Status | Evidence |
| --- | --- | --- | --- |
| Opus | F1 (disable weakens) | **Fixed** | The gate has no switch: a `keyword_gate.json` with `enabled_languages` is refused (`unknown ['enabled_languages']`), and the vetoes come from every table row (`_vocabulary`). Numerals: own probe `.tmp/rev/p_inv.py`, 81 hand-picked phrases in 13+ scripts (articles "un/une/ein/uno", shared words "onze/seis/nove", NFD Vietnamese, fullwidth digits, CJK/Thai/Korean, compounds), 4000 random subset×text pairs plus every single-language disable × every phrase. **0 violations** of: equal values, `sub.complete ⇒ full.complete`, `application_count`/`text_numerals` either `None` or equal to the full reading. 1973 pairs became stricter (complete → incomplete). Hypothesis `explore` profile on the 3 property tests: passed. |
| Opus | F2 (evidence binding) | **Partly fixed → N1** | All explicit-list sites bind the digests: FLUX private HTTP, the served lists MICRO_BATCH / CAPACITY_ONE / GLOBAL_EDIT (so also `images_edit_qualification`, `images_edit_capacity_one_qualification`, `flux2_global_edit_qualification`), Gemini reference smoke, Qwen 2.1 HTTP, WP9 manifest. Each of these lists names a consumer and `language_tables.py`. The package-wide identities do not (N1). |
| Opus | F3 (packaging path) | Fixed | Root-relative through `resolve_project_path`. Importing every module in a fresh process reads no table (`p_import.py`: all imports clean, root still unconfigured). |
| Opus | F4 (MR1/MR3 untested) | Fixed | The tests exist; the implementer's replay killed both. Not re-run (unchanged bytes). |
| Opus | F5 (wp8 comment) | Fixed | `wp8_grounding.py:231-232` |
| Opus | F6 (llama-build defaults) | Fixed | Flags are required for a source build; `bootstrap.sh` passes the host key; both Vast host JSONs carry 1800. P3 residual N4. |
| Gemini | F1 (P1, gate false pass) | **Fixed** | Same as Opus F1 |
| Gemini | F2 (P2, containment) | Fixed | `..`, absolute outside path and a link escape are refused by tests. Own Windows **junction** probe (`p_junc.py`, `mklink /J configs\languages → outside`): refused with "missing or outside the project root"; `_if_present` returns False. The tracked symlink test skips on Windows. |
| Gemini | F3 (NFC) | Fixed | `parse_word` normalizes; MU3 killed (implementer) |
| Gemini | F4 (`en` KeyError) | Fixed | Loader requires `en` rows; `_index_vocabulary` is guarded |

## New findings

| # | Sev | Where | Input / probe | Observed vs expected | Impact | Minimal fix | Evidence |
| --- | --- | --- | --- | --- | --- | --- | --- |
| N1 | **P2** | `image_generation.py:792` `implementation_digest` (checked at `:843` by `require_generation_evidence`; also `flux2_operations.py:114`, `flux2_global_edit_qualification.py:432`); `wp8_evaluation.py:1207` `implementation_closure` (freeze check at `:2041`); `reviewed_placement.py:476` `placement_implementation_sha256` | `.tmp/rev/p_pkg.py`: configure the repo root, compute the identities, then configure a scratch root with resealed tables (`reference_safety.window` 2→1, numerals `enabled_languages` `["de"]`) and recompute | Behaviour changes: reference window 2 → 1, and `read_word_numerals("deux chats").complete` True → False. **`image_generation.implementation_digest()` and `wp8_evaluation.implementation_closure()` are unchanged.** The generation closure contains `auto_reference_safety.py`, `count_claims.py`, `count_numerals.py`, `count_observation.py` and `language_tables.py`; the WP8 closure hashes every module. Neither contains a `configs/languages` entry. Expected (brief check 2; the attempt-2 rule "every implementation hash whose list names a consumer module"): these identities change too. | Same bug class as F2, sibling forms not swept. A qualified generation-service report, a frozen WP8 run, or a reviewed placement proposal still validates after a table edit that changes reference-safety or count reading. The WP8 freeze says "a changed byte stops later phases"; a resealed table edit does not stop them. | Append `language_data_binding_bytes` / `language_data_bindings` over the closure's file names in `image_generation.implementation_digest`. Hash `configs/languages/*.json` under the root in `implementation_closure`, as it already does for prompts. Bind both digests in `placement_implementation_sha256`; it is `functools.cache`d, so the root must be configured before the first call. Extend `_identities()` in `test_language_tables.py:559` to cover all three. | reproduced (identities); impact reasoned from the `:843` and `:2041` comparisons |
| N2 | P3 | tests (`config.py:9653`, `cli.py:2284-2285`) | Mutants MA (drop `configure_language_data_root_if_present` from `load_runtime_settings`) and MB (drop it from `cli.main`); focused tests `test_language_tables`, `test_cli`, `test_config`, `test_explicit_config_r255`, `test_generation_index_heads` | Both **survive**. The only failure is `test_b3_acl_all_tracked_runtime_profiles_still_load`, which also fails unmutated in the scratch copy (`git ls-files` layout). The autouse conftest fixture configures the root, which hides an entry point that fails to. | If an entry point loses the call, it fails closed (`LanguageTablesError: language data root is not configured`), not silently. Coverage gap only. | A subprocess test: `python -m image_correction <cmd> --project-root <tmp root with tables>` (or `load_runtime_settings` in a clean interpreter) configures that root. | reproduced (mutants) |
| N3 | P3 | `language_tables.py:367-381` `configure_language_data_root_if_present` | A process already configured to root A calls `load_runtime_settings(cfg, B)`, where B has no `configs/languages/` | The process keeps reading A's tables with no error or log. A root without the files is otherwise refused only at first use, with a message that does not name B. | Reachable only when one process loads two roots (tests, in-process tools); production entry points use one root. No wrong result found on a deployed path. | Raise, or at least log, when a configured root differs from the requested root that lacks files. Name the requested root in the "not configured" error. | reasoned (code path) |
| N4 | P3 | `vast_host.py:918-920` vs `llama_build.py:68` | Host profile `llama_build_timeout_seconds: 3600 < x <= 86400` | The host parser accepts it, then `LlamaBuildConfig` refuses anything > 7200 at build time | Late refusal (fail-closed) | Use one bound, or reference `LlamaBuildConfig`'s range in the host parser | reasoned |
| N5 | P3 | `test_language_tables.py:556` | n/a | `assert both == ... or both` is always true | Dead assertion | Assert the label-ordered concatenation | reasoned |

### Review miss (first round; unchanged code, decision 112: record, not blocking)

- **R1 (P2, test-only):** `tests/unit/test_auto_reference_release_gate.py:548` builds `gemini.GeminiEditorSettings(max_safe_transport_attempts=2)` without the fields attempt 1 made required. `test_gemini_retry_passes_the_gate_again_or_is_refused[False|True]` fails deterministically: 11 `Field required` errors. Present on `1c0906b7` (the explicit-config parent) and `15ffe1c0`; passes on `ec8efed5`. Ubuntu CI will be red. Fix: build the settings with the test factory, then `model_copy(update=...)`. The handoff's "every failure was a stale fixture and fixed" missed this file.

### Out of scope (batch side, R3-DAY-CEILING `fa11ddce`)

- `test_generation_count_reseed.py::test_new_seed_without_room_or_range_is_refused` is **flaky**. `first("new_seed", (0, 3), [(0, 2)], 2, 8) == 2` draws from `secrets.randbelow(3)`, and only start 2 is free, so it fails with probability (2/3)^8 ≈ 3.9%. It failed once in my `-n 2` run, and passed alone and in a serial file run (57 passed). Fix: monkeypatch `randbelow`. Not caused by the merge.

## Check 3: unconfigured root

Each identity was called in a fresh process with no root configured: FLUX private HTTP, Gemini reference smoke, served micro-batch, Qwen 2.1 HTTP, and `count_observation.application_count`. Each raised `LanguageTablesError: language data root is not configured: call configure_language_data_root(project_root)`: fail-closed, no silent default, no import-time read. Every `__main__` module that hashes evidence (`flux2_private_http`, `gemini_reference_smoke`, `images_edit_qualification`, `images_edit_capacity_one_qualification`, `flux2_global_edit_qualification`, `flux2_reference_smoke`) calls `load_runtime_settings` first, which configures the root. The console script and `python -m image_correction` go through `generation_entry` → `cli.main` (configures the root). `scripts/wp9_gemini_diagnostic.py` configures the root; `scripts/r3_e2e/generate_count_sets.py` uses `load_runtime_settings` for live runs. Its `--dry-run`/`--review` paths would fail closed (`error_class: LanguageTablesError`) if they read a table. The `-m image_correction.<worker>` children (`editor_worker`, `sam3_worker`, `vast_host`) do not read tables. No multiprocessing pool exists. No silent fallback found (N3 is the in-process two-root edge).

## Check 2: stale approved evidence

- Stale because attempt 2 now binds the table digests and `language_tables.py`: FLUX private HTTP qualification; Images Edit served evidence for MICRO_BATCH, CAPACITY_ONE and GLOBAL_EDIT (micro-batch, capacity-one and FLUX global-edit qualifications); Gemini reference smoke; Qwen 2.1 HTTP qualification; WP9 diagnostic manifests.
- Stale because any source byte changed (package-wide): generation-service qualified evidence (`image_generation.implementation_digest`), frozen WP8 runs (`implementation_closure`), reviewed placement proposals (`placement_implementation_sha256`). After N1 these also change when a table changes.
- Unchanged: Qwen 2.1 BASE/SERVICE lists (no consumer module). Per the handoff, `runtime_config_sha256` and the nine golden pins are unchanged in attempt 2; the merge repinned the goldens for the batch side.

## Check 5: merge `15ffe1c0`

- `requirement_runtime.py`: the batch side was taken (`image_edit_limit = ... else None`, plus `require_supported_cloud_logical_calls`). The explicit-config addition `host_match_min_iou=settings.host_match_min_iou` is kept. Only the explicit-config comment on the removed fallback was dropped (correct). Imports are consistent (`GEMINI_IMAGE_EDIT_CALL_LIMIT` removed with its use).
- `test_config.py` and `test_vlm_diagnostic_config.py` import unions are correct. The R-254 and R-255 rows are both present.
- `mypy src` (strict config, merged HEAD): `Success: no issues found in 283 source files`.
- Focused tests on HEAD, `-n 2`, `--hypothesis-profile=explore`: `test_language_tables`, `test_config`, `test_vlm_diagnostic_config`, `test_requirement_runtime`, `test_explicit_config_r255`, `test_cli`, `test_generation_index_heads` gave **832 passed, 1 skipped** (symlink test, Windows).
- Batch-side files the merge touched (19 files, `-n 2`): 1635 passed, 3 failed: R1 (×2, pre-existing on the explicit-config parent) and the out-of-scope flake. No behaviour was lost from either side.

## Mutants (scratch copy `.tmp/rev/mut`, focused tests)

| # | Mutant | Result |
| --- | --- | --- |
| MA | `load_runtime_settings` no longer configures the root | **Survived** (N2) |
| MB | `cli.main` no longer configures the root | **Survived** (N2) |
| MC | `_vocabulary()` cache ignores a new tables object | Killed (6 tests) |

## Not run

- Full suite: the worktree rule; Ubuntu CI is canonical.
- Ruff, flake8, Linux mypy: no concrete suspicion; the author ran them.
- Symlink containment on Linux: no Linux host here. The tracked test covers it in CI.
- GPU, network, container.
- The implementer's mutants MU1–MU8: unchanged bytes.

## Handoff

- **Current status:** re-review done, verdict RETURN (N1).
- **What was already done:** all checks above. Scratch `.tmp/rev` removed; no process left running.
- **What the next agent must do:**
  - Bind the language digests into the three package-wide identities, with tests (N1).
  - Fix R1 so CI is green.
  - Optionally fix N2–N5 and the batch flake.
- **What must not be repeated:** the numeral invariant probe, the junction probe, the unconfigured-root probe, MC (all on these bytes).
