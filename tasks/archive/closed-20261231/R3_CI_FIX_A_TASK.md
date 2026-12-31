> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R3 CI fix A: shared fixture root (C01) and small test bugs (Fix-4)

Branch `r3-ci-fix-a` from `r3-batch-20261011` eaaece0d. Source of facts: `.tmp/ci-triage/R3_CI_TRIAGE_45002694302.md` in the root checkout (CI run 45002694302 on 39b9f2f8, 945 failing nodes). R-IDs: R-261 (the CI gate before main advances, decision 652).

## Scope
- C01 (293 nodes): `ValueError: Fixture root must remain inside the project root` from `tests/fixture_cleanup.py:74` via autouse `configured_fixture_root` (`tests/conftest.py:511-514`, from 23082cf2) when a test overrides `project_root` with a copy under `tmp_path` (`tests/unit/test_gemini_reference_smoke.py:85`, from 8ac3c0ed; imported by cancellation, run_plan, lmf_plan_field_evidence_gemini).
- Fix-4 (about 65 nodes): C02 `label()` missing `noun` (25, `tests/unit/test_concept_qualification.py:95` vs `tests/unit/count_qualification_doubles.py:250`, ecf9738a); C03 subprocess probe `ModuleNotFoundError: tests` (34, `tests/fixtures/precision_entrypoint_probe.py:20` run by `tests/unit/test_r3_precision_a2_fix1.py:70`); `test_claude_usd_all_calls` 2 (`claude_smoke_endpoint_required`, 4e92c0b5); `test_concept_selection_prompts` 1 (`PICK_RELATION_SETS`, 737670bd); `test_audit_a1_intent` 1 (`KeyError: 'PYTHONPATH'`); C12 `c56_operational_siblings` Windows `UnicodeDecodeError` (file read without encoding).

## Step 0
Run harness: `.tmp/cifixa/run.sh <tag> <pytest args>` (test_slot, `-n 2`, `-p no:cacheprovider`, `--basetemp .tmp/cifixa/bt-<tag>`, `PYTHONPATH`=worktree `src`); `run_nopp.sh` is the same without `PYTHONPATH` (CI exports none).

### Reproduction (one node per item, before any edit, 2026-11-22, Windows, worktree eaaece0d)
| Item | Node | Observed | Root cause (one line) | CI nodes before |
|---|---|---|---|---|
| C01 | `test_gemini_reference_smoke.py::test_invalid_operational_choices_fail[overrides7]` and `test_gemini_reference_cancellation.py::test_cancellation_during_paid_dispatch_records_failure_and_stays_cancelled[False]` | `ValueError: Fixture root must remain inside the project root` at setup, `fixture_cleanup.py:74`; `project_root=<basetemp>/popen-gw0/test_x0/project`, `fixture_root=<basetemp>/popen-gw0` | autouse `configured_fixture_root` (`conftest.py:511`) validates basetemp against the overridable `project_root` fixture; the override is a copy inside basetemp, so basetemp is not inside it | 293 |
| C02 | `test_concept_qualification.py::test_a_ceiling_below_the_conversions_is_refused_before_the_first_call[claude]` (+`[gemini]`) | `TypeError: label() missing ... 'noun'` | `second_foreign_case` (`test_concept_qualification.py:95`) calls `label(text, kind, n)`; the double (`count_qualification_doubles.py:250`) now requires `noun` | 25 |
| C03 | `test_r3_precision_a2_fix1.py::test_real_entrypoint_owned_startup_without_test_baseline[cli-False]` | child `ModuleNotFoundError: No module named 'tests'`, `assert 1 == 0` | `tests/fixtures/precision_entrypoint_probe.py:20` imports `tests.support.qualification` before its own `sys.path.insert(0, ROOT)` at line 28; script dir, not cwd, is `sys.path[0]` | 34 |
| usd | `test_claude_usd_all_calls.py::test_a_smoke_models_request_is_refused_without_credit_before_any_request` (+ the `gated_then_recorded` node) | `ValueError: claude_smoke_endpoint_required` | `smoke_environment` (`test_claude_usd_all_calls.py:~509`) builds settings with `base_url=None`; `claude_vlm_smoke.py:105` refuses that. Provenance correction: the check came with `737670bd` (2026-11-09, `git log -S`), not 4e92c0b5 (that commit does not touch `scripts/`) | 2 |
| pick | `test_concept_selection_prompts.py::test_the_guard_prompt_the_brief_names_keeps_its_pinned_digest` | `AttributeError: concept_route_prompts has no attribute 'PICK_RELATION_SETS'` (test line 68) | `737670bd` removed the constant from the harness on purpose (pick relations are now a validated profile value, checked against `RELATIONS`); the test still compares it. The shipped `src/image_correction/concept_selection_prompts.py:34,378` still has it (src/harness drift, see flag) | 1 |
| a1 | `test_audit_a1_intent.py::test_a00_source_origin`, run without `PYTHONPATH` (`run_nopp.sh`) | `KeyError: 'PYTHONPATH'` (passes with it set, so the agent harness hides it) | test indexes `os.environ["PYTHONPATH"]`; CI exports none; `tests/support/source_root.py::source_root()` exists for exactly this | 1 |
| c56 | `test_c56_operational_siblings.py::test_count_tool_does_not_pin_configured_prompt_geometry_or_count_choices` | not reproducible natively: this machine's locale encoding is `cp65001` (read ok). Emulated: `Path(...count-verifier-generation-plan.example.json).read_text(encoding="cp1252")` gives `'charmap' codec can't decode byte 0x8f in position 772`, the exact CI message | `profile.read_text()` at line 63 has no `encoding`; the file has non-ASCII bytes (first at offset 722) and the CI Windows locale is cp1252 | 1 |

Remainder triage lines 41/48/50 = usd/pick/a1 above (2+1+1).

### Unknowns
1. c56 and a1 are reproduced only by emulation (cp1252 read; no `PYTHONPATH`); the real CI Windows run is the final proof (unmeasured here).
2. After the C01 fix the 293 nodes may expose a second failure behind the setup error (never reached before); measured by running one smoke + one cancellation + one run_plan + one lmf_plan node after the fix, then the whole smoke file is NOT run (CI runs it; the brief forbids the full suite) except nodes of the four named files that I sample.
3. Why C03 passed in earlier CI runs is `unmeasured` (triage says the same).

### Questions (at most 5)
1. `PICK_RELATION_SETS`: the shipped module still pins the two sets (`src/.../concept_selection_prompts.py:34,378`) while the harness validates any non-empty unique subset of `RELATIONS`. I will make the test current-API (no source change, constant not re-added) and flag the drift as a possible product item (rule 315 clamp) for the PM. OK, or stop on this item?

### Plan (test-side only; `src/` untouched)
- C01: `tests/conftest.py`: the autouse fixture binds the containment check to the repository root (`Path(__file__).resolve().parents[1]`, the same root `pytest_sessionstart` already uses) instead of the overridable `project_root` fixture. `fixture_cleanup.py` untouched: `_prepare_fixture_root` still refuses a basetemp outside its root. `fixture_root_for(overridden_root)` already returns the override when it lies inside basetemp (`fixture_cleanup.py:115-116`), so `project_tmp` in the smoke family allocates inside the project copy. New tests: (a) a refusal test that `fixture_root_scope(<root>, fixture_root=<outside>)` still raises (an existing one, `test_f1_allocation_refuses_ambiguous_root`, is run and quoted; add one for the scope entry point if none covers it); (b) a test that a `project_root` override inside basetemp gets a contained `project_tmp`.
- C02: `test_concept_qualification.py:95` passes the noun `"verres"` (the claim entity, as every other caller states its noun). Sweep: all `label(` callers in `tests/unit` (4-arg except line 95; one regex sweep, quoted below).
- C03: `precision_entrypoint_probe.py`: move the `sys.path.insert` lines above the first `tests.` import. Sweep: `precision_followup_probe.py` already inserts the path at line 22 before its `tests.` imports (no change).
- usd: `smoke_environment` gives the settings a labelled test-only HTTPS endpoint via `model_copy(update={"base_url": ...})`; the Models double never connects.
- pick: line 68 replaced by a check that every shipped `PICK_RELATION_SETS` member is accepted by the harness `check_pick_relations` for a relation prompt (current API).
- a1: `test_audit_a1_intent.py:33` uses `source_root()`. Sweep: other `os.environ["PYTHONPATH"]` index sites in tests (listed in the log; only the ones in the touched files and the C03 probe family are changed, the rest reported).
- c56: `encoding="utf-8"` on the 9 `read_text()` sites of the `test_c56_*` family (`bootstrap_inputs` 3, `decision635` 1, `operational_siblings` 1, `round4` 3, `scan_coverage` 1).

### Finish line (checkable)
Failing nodes of each item pass (counts before from the triage, after from my run); `tests/unit/test_fixture_cleanup.py` and `test_c56_round4.py` (imports `fixture_cleanup`) pass; `fixture_cleanup.py` diff empty; Ruff, `ruff format --check`, mypy clean on changed files; 3-6 mutants killed; scratch removed.

## Log
### Result (implementation, 2026-11-22; PM approved Step 0 incl. provenance correction and Q1)
Final round `r3` (ONE foreground command through the root test_slot, `-n 2`): the 4 C01 files, `test_concept_qualification`, `test_r3_precision_a2_fix1`, `test_claude_usd_all_calls`, `test_concept_selection_prompts`, `test_audit_a1_intent`, `test_fixture_cleanup`, 5 `test_c56_*` files: **798 passed, 44 skipped, 1 failed** (5 min 9 s). Skips are host-bound (Bash executable, symlink privilege, real owned child venv), all pre-existing.
| Item | Before (CI) | After (my run) |
|---|---|---|
| C01 (293: smoke 275, run_plan 14, cancellation 2, lmf_plan 2) | 293 fail | all four files pass; 2 smoke nodes needed a second, test-side fix (below) |
| C02 | 25 fail | 0 (`test_concept_qualification.py` passes) |
| C03 | 34 fail | 0 (3 skipped by the existing venv-root guard, not new) |
| usd | 2 fail | 0 |
| pick | 1 fail | 0 |
| a1 | 1 fail | 0 (also run without `PYTHONPATH`: `run_nopp.sh`, 1 passed) |
| c56 | 1 fail (Windows cp1252) | not reproducible natively (locale cp65001); emulated `read_text(encoding="cp1252")` gave the exact CI message; the 9 reads of the family now pass `encoding="utf-8"`; the node passes. Real proof = the Windows CI run |
Remaining failure: `test_fixture_cleanup.py::test_real_pytest_pass_failure_and_setup_errors_are_finalized` = `subprocess.TimeoutExpired` (hard-coded 60 s for a nested pytest `-n 2` child on this loaded Windows host). Not caused by this change: with the OLD autouse fixture restored (temporary in-place revert, byte-identical restore checked by diff hash) it fails the same way after 65.55 s. Not in the CI triage list. Left as is (environment/timing), reported.

C01 second failure (Unknown 2, listed per the PM rule): after the fixture fix, `test_gemini_reference_smoke.py::test_ledger_refuses_seventh_call_and_preserves_other_role_caps` and `::test_transport_failure_stops_without_retry_and_does_not_qualify` failed with `GeminiCallLedgerError: Gemini call ledger path is outside project storage` (`ProjectPathError: Path is not in an approved project directory`, `gemini_call_ledger.py:132`). Same root cause family (the copied `project_root` override: `fixture_root_for` returns the override, so `project_tmp` is `<copy>/<digest>`, not under `.tmp`/`runs`, and the ledger only accepts those). Fixed test-side with `ledger_directory()` in the smoke module (`<copy>/runs/test-d2/<project_tmp.name>`, the directory the module's own autouse cleanup already removes). Sampled all other smoke families by running the whole 4 files: no other second failure.

Changed files (13, tests only; `src/` and `tests/fixture_cleanup.py` diff empty): `tests/conftest.py` (`REPOSITORY_ROOT`, autouse no longer takes the overridable `project_root`), `tests/fixtures/precision_entrypoint_probe.py`, `test_audit_a1_intent.py`, five `test_c56_*` files, `test_claude_usd_all_calls.py`, `test_concept_qualification.py`, `test_concept_selection_prompts.py`, `test_fixture_cleanup.py` (+2 tests: `test_f1_scope_refuses_a_fixture_root_outside_the_project_root`, `test_f1_a_project_root_override_inside_basetemp_gets_a_contained_scratch`), `test_gemini_reference_smoke.py`. The existing containment refusal tests still pass; `_prepare_fixture_root` unchanged and also still enforced by `pytest_sessionstart`.

Class sweep:
- C01 (`def project_root` / `project_root =` under `tests/`): the only fixture override that matters is `test_gemini_reference_smoke.py:85` (re-exported by `test_gemini_reference_run_plan.py:18`, `test_lmf_plan_field_evidence_gemini.py:16`; cancellation imports the smoke module). `test_fixture_cleanup.py:483` is inside a generated child module that previously worked (its basetemp is under its own root) and still passes the same way. Other matches are local variables, not fixtures.
- C03: `tests/fixtures/` files importing `tests.`: `precision_entrypoint_probe.py` (fixed) and `precision_followup_probe.py` (inserts the root at line 22 first, no change).
- c56: no-argument `read_text()` in `test_c56_*`: 9 sites fixed. No `open(` without encoding in the family. Other test families have more `read_text()` without encoding (not swept, outside the stated family; the Windows CI failed only on c56).
- C02: every `label(` caller in `tests/unit` passes four arguments after the fix (grep for a 3-argument form returned nothing).
- a1: `os.environ["PYTHONPATH"]` index sites left unchanged (all inside child-process scripts or probes whose parent sets the variable; PM rule: touched files and C03 probe family only): `precision_entrypoint_probe.py:25`, `precision_fix1_probe.py:20`, `precision_selector_probe.py:21`, `unit/auto_reference_a8_peer.py:24`, `unit/test_auto_reference_authority.py:195`, `unit/test_claude_call_ledger.py:371`, `unit/test_claude_escalation.py:901`, `unit/test_evidence_hash_scopes.py:666`, `unit/test_fixture_cleanup.py:507,589,590`, `unit/test_process_origin.py:45`, `unit/test_pytest_safety.py:38` (the last two are string assertions about source text).

FLAGGED PRODUCT ITEM (not changed here; PM queues separately): `src/image_correction/concept_selection_prompts.py:34` (`PICK_RELATION_SETS = (("same",), ("same", "narrower"))`) and `:378` (`elif chosen not in PICK_RELATION_SETS`) still pin the allowed pick sets in source, while the harness (`scripts/retrieval_eval/concept_route_prompts.py`, `check_pick_relations`) since 737670bd accepts any non-empty unique subset of `RELATIONS` as a profile value. CLAUDE.md section 5 (decision 315): a user choice must not be clamped in source. The comment at `:28-31` still says the sets are protocol-bound. The test now only checks that every shipped set is accepted by the harness API.

Checks: `ruff check` "All checks passed!"; `ruff format --check` "13 files already formatted"; mypy: the project gate is `files = ["src/image_correction"]` (pyproject.toml:61) and `src/` has no change, so the gate is unaffected and was not run; an ad-hoc mypy on the 13 test files reports 1335 pre-existing errors (tests are untyped, not gated), none introduced by typed code of mine.
Mutants (5, all killed; run in place with Edit and a byte-identical restore verified by diff sha256 `1a1149a4...`, a deviation from the scratch-copy rule because the tests need the whole tree and `copy_tracked_tree` needs git): M1 autouse back to the overridable `project_root` (12 errors in smoke+cancellation); M2 probe without `sys.path.insert(0, ROOT)` (C03 node failed); M3 `ledger_directory` returns `project_tmp` (ledger node failed); M4 noun `"cups"` instead of `"verres"` (2 failed); M5 `base_url` None in `smoke_environment` (usd node failed). c56 `encoding` has no native mutant (locale is UTF-8): `not_run`, needs a cp1252 host.

## Log
- Step 0 reproduction: 5 pytest invocations (c01, c03, c02+pick+a1 file, usd+c56 files, a1 without PYTHONPATH) plus 2 encoding probes, no edits to tracked files.
