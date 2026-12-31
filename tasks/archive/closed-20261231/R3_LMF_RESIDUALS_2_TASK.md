> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# LMF residuals round 2 (R-261)

Base: r3-batch e7b6fadf (branch r3-int-lmf fast-forwarded). Source: s-intlmf result of the LMF-line failures task (all fail on HEAD without its edits).

| Test | Failures | Reported cause |
|---|---|---|
| `tests/unit/test_float_ceilings.py::test_every_platform_limited_sink_receives_a_bounded_duration` | 1 | 9e16a22d replaced constant caps with config values at `editor_process.py:875` and `model_artifacts.py:1152`; the test accepts only constant caps |
| `tests/unit/test_fold_order_check_merged.py` | 4 | the order checker is never called (not analysed) |
| `tests/unit/test_auto_reference_atk_table.py` | 4 | rows name a test that no longer exists |

Step 0, results and audit go below.

## Step 0 (agent, 2026-11-22) - STOP for PM approval

Nothing changed in tracked files yet. Probes, scratch copies and outputs are in `.tmp/lmfres2/` (scripts `test_probe_fold.py`, `atk_missing.py`, `atk_deleted.py`, `overflow2.py`, `mk_fold_copy3.py`).

### Measured root cause per node
| Node(s) | Measured cause (command / source) | Not the cause |
|---|---|---|
| fold_order, 4 nodes | The service never calls the checker: probe `test_probe_fold.py` shows `_order_check_run` is not reached, `outcome.failure == 'plan_invalid'` (`MergedReplyError` from `merged_vlm_contract._validate_plan`, line 876, key set must be `requirements, non_visual, coverage_complete`). The test double plan (`test_fold_order_check_merged.py:48-57`) has no `coverage_complete` (wire v13, added by eba0ce82). With only that key added in a scratch copy the checker is reached but 3 of 4 still fail: `fold_edit_fragments` (`requirement_ledger.py:2188-2212`) folds an event only if it names explicit model carriers (`explicit_carriers`, never inferred) and the items are `atomic`. The sibling fixture `test_fold_order_check.py:70-100` supplies `atomic`, `coverage_complete` and `declare_all_visual_carriers` (`tests/support/model_ledger_fixtures.py:21`). A scratch copy of the merged test with those three: 7 of 7 pass (`.tmp/lmfres2/test_fold_probe_copy2.py`) | the order check itself, `fold_order_check.py`, the service |
| ATK table, 4 rows | `atk_missing.py`: 6 of 185 entries in 4 of 104 rows do not resolve (A1-F1 x2, ATK-NEG-01 x2, ATK-NEG-03 x1, L4-english-image-nouns x1). `atk_deleted.py` (read-only `git log -S`): none was deleted outright, all were renamed or replaced by the retirement commits 8302df56, bf4872d4, cbebd5be (table not updated) | the table loader |
| float_ceilings, 1 node | `fc_items.py`: exactly 2 sinks are flagged in all of `src` (`editor_process.py:875` `event.wait(min(self.config.memory_poll_seconds, remaining_seconds))`, `model_artifacts.py:1152` `join(timeout=self._stale_after)`), both from 9e16a22d replacing `min(0.2, ...)` / `min(1.0, ...)`. `_guarded` (`test_float_ceilings.py:355`) accepts `bounded_wait`/`bounded_offset`, a constant, or `min` with a constant. The values are validated finite but with no upper bound (`config.py:2933` `worker_memory_poll_seconds gt=0`, `config.py:1124` `bootstrap_stale_lock_seconds ge=1`), and `overflow2.py` measured on Python 3.12.10: `Thread.join(timeout=1e300)` and `Event().wait(1e300)` raise `OverflowError` (`timestamp out of range for platform time_t`; `Event.wait(4294968.0)`: `timeout value is too large`); `bounded_wait(1e300)` returns 2147483.0. So this is a real platform-overflow regression at `model_artifacts.py:1152` (`__exit__`, before the lock cleanup), not only a test strictness. `min(poll, remaining_seconds)` at 875 is limited by the remaining deadline, whose own bound is unmeasured | the test's `_guarded` rule |

ATK rows, entry by entry (what the successor pins, from the removing diffs):
| Row | Missing entry | Successor in current tests | Same attack? |
|---|---|---|---|
| A1-F1 | `safety::test_a_form_with_a_digit_or_an_index_is_refused_in_every_position` | `test_image_like_text_is_data_until_reader_two_decides_its_meaning` (bf4872d4) | no: assertions inverted (`free_text_is_safe(form)` now True by design, numbers are data) |
| A1-F1 | `safety::test_a_numeric_character_refuses_wherever_it_sits_and_whatever_the_language` | `test_numbers_never_become_a_language_dependent_semantic_checker` | no: inverted (`assert free_text_is_safe(text)`) |
| L4-english-image-nouns | `safety::test_a_words_only_pointer_is_the_named_limit_l4_not_refused_here` | `test_word_pointers_also_require_a_model_reading` | partly: the named limit stays "not refused here", the new name says a model reading is required (body not read) |
| ATK-NEG-01 | `keywords::test_negative_requirement_taints_its_target_and_segment_neg_01` | `test_negative_dependency_never_changes_affirmative_model_entity` (cbebd5be) | no: inverted (`excluded == ()`, candidates `Hat`, `dog`); denial now comes from a model-declared negative entity |
| ATK-NEG-01 | `keywords::test_negation_never_yields_a_keyword_property` | probable successor `test_declared_negative_entity_is_excluded_in_any_language` | unverified (body of the successor not read) |
| ATK-NEG-03 | `keywords::test_a_zero_or_unclausable_count_yields_no_keyword_and_says_why` | `test_a_zero_count_yields_no_keyword_and_an_unreadable_count_does_not` (8302df56) | yes: same count_zero / unreadable pair, wording changed |

### Unknowns
- U1: whether the row semantics of A1-F1, L4 and ATK-NEG-01 still hold after the language-model-first retirement (the successors assert the opposite of the old tests), or the rows describe attacks that no longer exist in that form; this is not measurable from code.
- U2: the bound of `remaining_seconds` at `editor_process.py:875` (unmeasured; the planned fix does not depend on it).
- U3: other tests that accept only constant caps for values 9e16a22d moved to config (class sweep not yet run: plan is `grep` for `min(<constant>`-style guards in `tests/unit/test_float_ceilings.py` siblings and `tests/support/*scan*.py`; the sink ledger itself is measured: 2 flagged).

### Questions (ranked)
1. Float ceilings: do you approve the source fix `bounded_wait(...)` at the 2 sites (`bounded_wait(min(self.config.memory_poll_seconds, remaining_seconds))`, `self._heartbeat.join(timeout=bounded_wait(self._stale_after))`), no test change? Reason: the test already accepts `bounded_wait`; it is the platform-integrity cap (2147483 s), not a deployment choice; teaching the test to accept any config-valued sink would not prevent the measured `OverflowError` (the config has no finite upper bound). Alternative B (test accepts a value validated with an upper bound) needs a new profile maximum, which decision 315 forbids as a source clamp.
2. ATK table: for entries whose successor pins the same attack (ATK-NEG-03; ATK-NEG-01 second entry after I read the successor body), do you approve re-pointing to the successor name?
3. ATK table: for A1-F1 x2, L4 and ATK-NEG-01 first entry the successor asserts the opposite, so re-pointing would claim protection the test does not give. Do you approve: re-point each row to its successors and name what protects the row now (A1-F1: `synthesis::test_plan_text_naming_an_image_refuses_every_reference_edit_i3`, which exists, plus the reader-two successor), or is a row ruling (drop an attack the design retired) a user decision? I will not delete a row without naming its protection.

### Plan (after approval)
1. Fold: update the `plan()` fixture of `test_fold_order_check_merged.py` to wire v13 (`atomic`, `coverage_complete`, `declare_all_visual_carriers`), same as the sibling fixture; no assertion changed; 4 nodes pass (measured 7 of 7 on the scratch copy).
2. Float: the two `bounded_wait` wraps (+ import in `editor_process.py` if missing); add a unit test per site with `1e300` (the `join` site: a `stale_lock_seconds` of `1e300` must not raise `OverflowError`); `test_float_ceilings` passes unchanged.
3. ATK: re-point entries per Q2/Q3, verifying every successor resolves and reading its body first.
4. Class sweep (U3 plus `atk_missing.py` count after the fix: 0 missing of 185).
5. Mutants 3-6 on the changed lines (drop one `bounded_wait`, restore the fixture without `coverage_complete`, mis-name one ATK entry), on scratch copies; Ruff, mypy on changed files; ONE slot run (`-n 2`, basetemp `.tmp/lmfres2/bt`) of the 3 files plus importers of `editor_process.py` and `model_artifacts.py`; scratch removed.

### Finish line
9 nodes pass with the causes above; no assertion loosened, no skip, xfail or allowlist; Ruff and mypy clean on changed files; changes left in the worktree.

## Result (agent, 2026-11-22, after PM rulings 1-4)

### Changes
- Fold: `plan()` of `test_fold_order_check_merged.py` is wire v13 (`atomic`, `declare_all_visual_carriers`, `coverage_complete`); no assertion changed.
- Float: `bounded_wait(...)` at `editor_process.py:875` (`bounded_wait(min(memory_poll_seconds, remaining))`) and `model_artifacts.py:1152` (`join(timeout=bounded_wait(self._stale_after))`), the platform-integrity cap (safety-bound, 2147483 s), not a deployment choice; `test_float_ceilings` unchanged. New tests: `test_model_artifacts.py::test_a_huge_finite_stale_age_does_not_overflow_the_heartbeat_join` (measured: without the wrap, `OverflowError: timestamp out of range for platform time_t`, mutant M1) and `test_editor_process.py::test_huge_finite_poll_and_deadlines_reach_the_platform_wait_capped` (`not_run` here: skipped, a git worktree has no project `.venv`; runs in CI like its siblings; the sink itself is proven by `overflow2.py` and the static scan, mutant M5).
- ATK table (`test_auto_reference_atk_table.py`): 182 entries, 0 missing (was 185, 6 missing). Re-pointed: ATK-NEG-03 `test_a_zero_or_unclausable...` -> `keywords::test_a_nonzero_or_missing_carried_count_never_excludes` (its two outcomes are now `test_a_zero_count_yields_no_keyword` (already in the row) and this one; the named successor of 8302df56 no longer exists either); L4 -> `safety::test_word_pointers_also_require_a_model_reading` (old and new body compared in `git show bf4872d4^`: identical assertion `free_text_is_safe(form)`, rename only, so not inverted; PM listed it as inverted, deviation reported). Added `keywords::test_declared_negative_entity_is_excluded_in_any_language` to ATK-NEG-01 (body read: model-declared negative entity excluded in 5 languages).
- Retired (format: new `RETIRED_ENTRIES` plus `test_a_retired_entry_is_named_gone_and_its_protection_is_real`: row, retiring commit, decisions 629/630, protectors that must exist and sit in the row, note; the old name must stay unresolvable): A1-F1 x2 (bf4872d4; remaining protector `synthesis::test_plan_text_naming_an_image_refuses_every_reference_edit_i3`, body read: a model-labelled unsafe path refuses reference edits; digit/index forms themselves have **no refusing test**, by design), ATK-NEG-01 x2 (cbebd5be; the old property generated cue words and asserted cue words in the text, a word list; protectors `..._never_yields_a_keyword_neg_01` and `test_declared_negative_entity_is_excluded_in_any_language`; no property test remains).

### Mutants (scratch, `.tmp/lmfres2/mutrun2.py`)
M1 heartbeat join without cap: killed by the lock test (OverflowError). M3 fold plan without `coverage_complete`: killed (fold tests fail). M4 a retired entry back in its row: killed (2 nodes). M5 editor wait without cap: the sink scan flags `min(self.config.memory_poll_seconds, remaining_seconds)` (killed by `test_float_ceilings`).

### Checks
`ruff check`, `ruff format --check`, `flake8` on the 6 changed files: clean (flake8 exit 0); `mypy --platform win32`: no issues in 482 files. First run of the 9 nodes plus the 2 new tests: 381 passed, 1 skipped (the editor test).

### Class sweep (measured)
- Constant-cap-only acceptance: the sink ledger of `test_float_ceilings` flags 0 sinks after the change (it flagged exactly 2 before, in all of `src`); a grep of `tests/` for constant-cap guards finds no other test with that rule (5 other files matched only the words "guarded"/"constant caps" in unrelated tests).
- Table rows naming a missing test: 6 of 185 entries in 4 of 104 rows before, 0 of 182 after (`atk_missing.py`); no other table in `tests/` was swept beyond this one (unmeasured).

### Suite (ONE slot run, `-n 2`, 3 files + 53 importers of `editor_process.py` / `model_artifacts.py` + 2 other named files)
16 failed, 5000 passed, 53 skipped in 580.59 s (`.tmp/lmfres2/suite.txt`). The 9 target nodes and both new tests that can run here pass. The 16 failures are in importers, not in the 9; attribution measured by rerunning the 16 nodes with the HEAD versions of both changed source modules (`mutrun3.py`, read-only `git show`):
- 2 `test_r3_precision.py::test_child_process_applies_and_reports_verified_tf32[False|True]`: environmental. The shell has `PYTHONPATH` empty, so the child interpreter cannot import the worktree package; with the worktree on `PYTHONPATH` (`run_env.py`) both pass with my changes (2 passed).
- 14 fail identically on the HEAD modules, so they are not caused by this change (LMF-line, not analysed; first error lines: `FakeBootstrapper.__init__() got an unexpected keyword argument 'lock_poll_seconds'`, `Artifact acquisition requires configured poll and extraction budgets`, a settings digest mismatch, `invalid bound reached socketpair`): `test_claude_config::test_cloud_role_security_and_exclusive_fallbacks`; `test_editor_artifacts` x3; `test_embedding_gemma2_artifacts::test_bootstrap_downloads_only_under_an_enabled_policy`; `test_qwen_embedding_artifacts::test_bootstrap_requires_explicit_policy_then_acquires_exact_fixture`; `test_r3a1_prompt_settings::test_unset_optional_keys_leave_the_settings_dump_unchanged`; `test_vlm_provider_neutral::...digest of each pinned composition...[linux-h200+arm412]`; `test_flux2_artifacts::test_bootstrap_propagates_explicit_authentication_and_preflights[False|True]`; `test_flux2_private_http::test_injected_two_caller_transport_retains_raw_files_without_live_report`; `test_hardcode_profile_migration::...[linux-h200+arm412]`; `test_linux_process_ownership` x2 (`[3601.0]`, `[3601]`).

### Configuration audit
Configuration impact: None. `bounded_wait` is the platform-integrity cap (safety-bound): it never lowers a profile value below the platform limit 2147483 s and adds no profile field. Retained literals in the changed path: `1e300` in two tests (test-only), the `RETIRED_ENTRIES` strings (test-only).

### not_run
`test_huge_finite_poll_and_deadlines_reach_the_platform_wait_capped` (skipped here: no project `.venv` in a worktree; CI runs it); full suite; Ubuntu CI; mypy `--platform linux` (win32 run clean); `flake8`/ruff over the whole tree (6 changed files checked).

### Scratch
`.tmp/lmfres2/bt`, `mypy`, `mut` removed; small scripts and `suite.txt` kept.
