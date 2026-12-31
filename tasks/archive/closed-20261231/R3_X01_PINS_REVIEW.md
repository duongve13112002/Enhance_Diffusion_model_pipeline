> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# X01 + pins review (decisions 637, 638; R-261)

Change: `git diff 89e55435 ecf9738a` on branch `r3-x01-pins`. Plan, PM review, PM fold and build parts 1-6 plus Finish: [R3_X01_PINS_TASK.md](R3_X01_PINS_TASK.md). Reviewers: Gemini `x01-rev-1` (workspace `.tmp/agy-work/x01-rev/review.md`) and a fresh Sonnet (section below).

## Review (Sonnet)

**Step 0 (read-only role, 3 lines):** (1) read the source diff and grep every `Trial`/`ClaimLabel`/`TrialRow`/`CountReading` constructor; (2) sample re-pin rows against `git show`, run the 3 named suites plus one more, probe the reader guard and mutate the noun transport; (3) write findings and the 7-check table, delete scratch.

### Findings (P0-P3)

**P2-1 (reproduced, test gap in the X01 class): the noun transport to the verifier request is never tested with noun ≠ entity.**
- Where: `src/image_correction/count_qualification.py:1749` (`trial_request`, `noun_quote=reading.noun`); also `_row` at :2579 (`noun_quote=trial.noun`).
- Probe (scratch copy, redirected import, focused tests `test_count_noun_quote_637`, `test_count_qualification`, `test_a2_integration_seams`, `test_count_set_labelled`, `test_agreement_count_route`, `test_sam_count_route`): mutant D `noun_quote=entity` at :1749 → 931 passed, mutant SURVIVES. Mutant C `noun_quote=trial.entity` at :2579 → 798 passed, SURVIVES.
- Why: every fixture that runs a trial through `trial_request` or `_row` uses noun == entity (`cups`). The only noun ≠ entity tests (`test_the_noun_may_differ_from_the_entity_and_reaches_the_reading`, `test_a_change_reading_carries_the_declared_noun_not_the_entity`) stop at `Trial.reading`. Step 0 (e)(3) promised "the transported `VerificationCountReading.noun_quote` equals it", and the PM fold requires "no path fills the noun from entity"; the transport and the row are the two hops that still can.
- Impact: nothing wrong today (production `validate_evidence` binds `row.noun_quote` to the set, so mutant C fails closed at load; the request hop would not). A later edit that re-fills the noun from the entity at the request, the exact fabrication X01 forbids, passes the whole suite when entity equals noun.
- Minimal fix (test only): one test with entity `cups`, claim `3 red cups`, noun `red cups`: assert `trial_request(..., reading=trial.reading).requirements[0].count_reading.noun_quote == "red cups"` and that `_row(...)`/a scored report carries `noun_quote == "red cups"`; rerun mutants C and D (both must die).

**P3-1 (reasoned):** `tests/support/store_transfer.py` `judge_reader_resolved_test_only(resolved=None)` keeps a `resolved` parameter whose docstring says harnesses pass their own profile; the build notes say no caller uses it (fork nodes use `judge_reader_fork_variant_test_only`). Dead surface with its own weaker guard (policy equality only). Remove it or add one refusal test.

**P3-2 (reasoned):** all 60 `noun_quote` values in `count-verifier-generation-plan.example.json` equal their `entity` value (checked by script: 60 pairs, 0 differ), as does the `/3` example set. They are hand-authored data and nothing derives them, so S27 and Q4 hold, but the labelled example data never shows a declared noun that differs from the entity. Optional: one multi-word example case.

**P3-3 (disclosed observation, PM awareness, no defect):** decision 638's row says "evidence stamps marked stale". The 62 reader nodes were fixed as test setup (PM option A) and the stale registry holds one entry (qualification V09). The positive ground-phase coverage in `test_wp8_live` (`test_accepted_ground_phase…`) was replaced by a refusal assertion, with re-qualification `not_run` (live GPU). Both follow PM approvals; they are listed so the final decision-638 report states them.

**P3-4:** 96 of 125 changed-module importer files are `not_run` (Ubuntu CI is the canonical run, per the build note). The six named sets are therefore partly covered.

### Coverage table (7 checks)

| # | Check | Result | Evidence |
|---|---|---|---|
| 1 | X01 as a class | Clean except P2-1 | Required `ClaimLabel.noun_quote` (:440, validator :442), `registered_label` exact-NFC single-occurrence check (:565), `case_trials` fills only from `item.noun_quote` (:672), `Trial.noun` required (:491, TypeError test), `reading` total and change carry it (:517-522), request (:1749), row (:2579), `validate_evidence` tuple (:1351/:1363), `report_bytes_bound` (:802), set digest over the dumped document (:813). Constructor sweep: `Trial(` only in `case_trials` and tests (all pass `noun`), `ClaimLabel(` only in the generator (`noun_quote=case.spec.noun_quote`, plan-authored) and tests, `TrialRow(` only in `_row`, `CountReading(` outside this module are the planner/acceptance paths (not qualification). `rescore_report`, `agreement_reading` carry `row.count` only. No word list or per-language rule: the shape rules use `unicodedata` categories and `combining()` only. Mutants run: A (noun dropped from row binding) killed by `test_a_report_row_with_a_tampered_noun_quote_is_refused`; B (combining-boundary check removed) killed by `test_a_match_ending_inside_a_combining_sequence_is_refused`; C, D survive (P2-1). Worker M1-M6 not rerun. |
| 2 | Re-pin rows, witnesses, stale | Clean | `repin_638.json`: 3 commits, 15 strip patterns each with commit and reason, 12 restore witnesses, 26 rows with `old`, `new`, `keep`, `strip_count`. Sampled 3 witnesses against Git: `concept_copy_max_distance` 1, untrusted-ledger windows `max_words` 4 / `max_unspaced_characters` 6 / `include_whole_prompt` false are the `cbebd5be:configs/dev.yaml` values (lines 2234-2237, 2335), and `keyword_scripts` matches the `cbebd5be` list; all three keys are absent at `eba0ce82:configs/dev.yaml`, the commit named as the mover. Relation witness (`support_request.sam_max_candidates` 32, `reference_manifest_required` false, `cd343b60`) is typed-checked by `pre_638_authorization`. The stale registry has exactly one entry (qualification V09 → V10, `cbebd5be`). Still failing, re-run by me: `linux-h200+arm412` in `test_hardcode_profile_migration` and `test_vlm_provider_neutral`, and `test_qualification_profile_migration` (3 failed, 2 passed). The v2/schema/source nodes' test files are not in the diff (unchanged, still fail per the worker's run). 77 passed in `test_count_noun_quote_637`, `test_repin_638`, `test_stale_evidence_638`, `test_a2_integration_seams`. |
| 3 | Test-only overrides | Clean (P3-1 minor) | `judge_reader_resolved_test_only`, `judge_reader_fork_variant_test_only` and the fixture store policy are test-support helpers (no `src/` import of `tests.*`), built from deep copies of `dev.yaml` or the harness profile, and refuse unless the real resolution yields `fixture_store_policy()`. Probe: replaced `model_text_contract.require_store_reader_policy` with a no-op (import-time patch, one command) → the five real-profile refusal tests (`test_auto_references`, `test_generation_pipeline_gemini`, `test_reviewed_authorization_bindings`, `test_reviewed_fork`, `test_reviewed_ledger_simulation`) all FAIL (`DID NOT RAISE`), 5 failed. Each family keeps its refusal. |
| 4 | 60 plan nouns and `/3` set are data | Clean | `CaseSpec.noun_quote` required (generator :224); `check_claims_readable` and `build_set` read it from the spec only; plan example diff is 60 added lines, 0 removed; no loader default. Values equal the entity (P3-2). |
| 5 | No guard weakened, no gate relaxed, no profile bytes | Clean | `git diff --name-only 89e55435 ecf9738a -- configs src contracts prompts`: two `configs/evaluation/*.example.json` files and `count_qualification.py` only (no profile, no overlay). Source change tightens (required field, exact-NFC bind). The wp8 positive test became a refusal; that is a coverage move, not a gate relaxation (P3-3). |
| 6 | Mutants and docs credible | Mostly clean | M2 honestly recorded as survived then killed by a new test; M8 and M9 are guard-level and consistent with my probe. My C and D mutants show the M-list misses the request and row hops (P2-1). Docs: `docs/verification.md`, `scripts/README.md`, `scripts/r3_e2e/README.md`, `implementation-notes.md` updated once; the task file discloses the order deviation, the probe-only constants, and the `not_run` items. |
| 7 | Mapping of the six named sets | Reasonable | The repo defines no membership (`brief_lint.py` and the workflow README list the IDs only). The mapping (`test_config.py`; the three named files, which exist; 17 pin/stale/re-pin files; the 125 files importing a changed module) is defensible; coverage of the last set is partial (P3-4). |

### Class sweep (producers and stamped-fixture harnesses)

No count-reading producer was missed in `src/`, `scripts/` or `tests/`: `trial_request` (:1743) is the single request builder and is fed `trial.reading` at every call site (:1094, :1096, :1450, :2641, :3450). The other callers of `field_readings` (`CountReading("total", …)` helpers, noun-less by design) belong to planner/acceptance tests, not qualification sets, except `count_qualification_doubles` and `test_agreement_count_route`, which now feed the registered reading. Reader-stamp harnesses: the five families with refusals above; none missed that I could find.

### Disclosures
- Read-only `git diff/show/log` only. One recursive `grep -rIl` from the worktree root (to sweep `/3` artifacts) also walked `.tmp/`; it listed only permission errors for some `*-temp` directories under `.tmp/c34-round2/` and printed no file content. I did not open anything there or `.secrets/`.
- Scratch (`.tmp/review-sonnet/`) removed. No process left running. No source edited.

### Verdict: **FIX** (one P2 test-gap fix, test only; P3s optional)

## PM integration (2026-11-22)

- Gemini `x01-rev-1`: ACCEPT, 0 P0-P2 (P3: exclusion merge fix, template inline witness, `ish` input changed to a combining accent because exact-NFC substring binding has no word edge, consistent with decision 631).
- Sonnet: FIX on P2-1 (mutants C and D survive: noun refilled from entity at `trial_request` or `_row`). PM accepts P2-1 as blocking (X01 class, cheap). Fix round 1 (test only): P2-1 test with noun differing from entity through `trial_request` and `_row`/scored report, mutants C and D killed; P3-1 remove the unused `resolved` parameter of `judge_reader_resolved_test_only` (or add its refusal test). P3-2 (example data with noun differing from entity) WAITS for the user's noun/entity answer; P3-3, P3-4 recorded for the 638 report (Ubuntu CI runs the importers).
- Disclosure noted: a recursive grep from the worktree root walked `.tmp/`, printing permission errors that named `*-temp` directories under `.tmp/c34-round2/` (no content). Future review briefs say: recursive searches exclude `.tmp/`.

## Fix round 1 (test only)

Step 0: trivial. No `src/` change. Files: `tests/unit/test_count_noun_quote_637.py`, `tests/support/store_transfer.py`.

- **P2-1 fixed.** New `test_a_noun_unlike_the_entity_survives_the_request_and_row_hops` (entity `cups`, claim `3 red cups`, noun `red cups`): `trial_request(..., reading=trial.reading).requirements[0].count_reading.noun_quote == "red cups"` (and `count_entities == ("cups",)`) and `_row(trial, "call_failed", ...).noun_quote == "red cups"`. Class sweep: these are the two hops after `Trial.reading`; the report-row binding is already covered by `test_a_report_row_with_a_tampered_noun_quote_is_refused`.
- **Mutants (scratch copy of `count_qualification.py` only, loaded by a redirecting runner, `-n 0`, focused test):** D `noun_quote=entity` at :1749 → 1 failed (`assert 'cups' == 'red cups'`), KILLED. C `noun_quote=trial.entity` at :2579 → 1 failed (same assertion), KILLED. Unmutated: 29 passed in the file.
- **P3-1 fixed.** `judge_reader_resolved_test_only()` has no `resolved` parameter and the docstring sentence is gone; the two callers (`test_openai_images_correction_route.py:756`, `test_reviewed_authorization_bindings.py:427`) call it without arguments and pass.
- **Suite (one command, `-n 2`):** `test_count_noun_quote_637`, `test_count_qualification`, `test_store_transfer_config`, `test_store_transfer_stamp`, `test_hardcode_profile_migration` and the 23 `test_*` files importing `support.store_transfer` (found by a search of `tests/`, not `.tmp/`): 1784 passed, 4 skipped (FLUX tokenizer absent; directory symlinks unavailable), **2 failed**:
  - `test_hardcode_profile_migration.py::…[linux-h200+arm412]`: the failure the Sonnet review already recorded as still failing (row 2).
  - `test_flux_correction_prompt_budget.py::test_non_default_budget_and_route_listener_identity_mismatch` ("prompt identity differs" raised before the expected "currently qualified project ceiling"): the test does not call `judge_reader_resolved_test_only` and the diff touches no code it uses, so it is not caused by this round (reasoned; not re-run at the base commit). PM to confirm it is part of the known 638 pin failures.
  - A first, wider run (118 files incl. doubles importers) hit the 10 min background limit at ~88% with no failure printed; it was stopped and replaced by the run above.
- **Ruff:** `ruff check` "All checks passed!"; `ruff format --check` "2 files already formatted". **mypy:** `not_run`: the project scope is `src/image_correction` (`pyproject.toml`), no `src/` change; a direct run on the two test files only reports the existing untyped-test errors.
- **Not rerun (`not_run`, test-only change):** config_profiles, test_config_key_effect, test_evidence_hash_scopes, test_json_depth, digest_pins, changed_module_importers.
- Scratch `.tmp/x01-fix1/` removed; no process left running; no network, GPU, model, `.secrets/` or `.tmp/c34-round2/` access; no Git command that writes.

## Fix round 2 (decision 644)

Step 0 (root cause of the 6 `test_merged_count_noun` nodes, 3 lines):
1. The 6 nodes (`..._fails_the_mint_check_binds_nothing` x5, `..._never_binds_unless_it_is_whole_words_of_the_item`) assert the retired whole-word rule (a noun inside a longer word, or a noun that contains the number, binds nothing). `language_fields._noun_problem` (A2, decisions 628-633) binds the exact unique NFC span of the item excerpt, with no word edge and no entity comparison, so `cup` in `3 cupcakes` or `3 cats` in `3 cats` binds. Only an absent, non-exact (case, NFKC) or ambiguous noun is refused.
2. No source change is needed: the source already accepts a noun more specific than any entity and has no noun/entity equality; the tests are stale. Fix = test only: a bound noun is an exact unique NFC span; an absent, non-exact or ambiguous noun still binds nothing.
3. Open point for the PM (not built): a noun containing the count number (`3 cats`) binds under the exact-span rule; refusing it would be a spelling rule (decision 576).

Changes (no `src/` change, no profile bytes):
- `tests/unit/test_merged_count_noun.py`: the 5-row refusal test keeps only the refusals that still hold (absent `dogs`, case `Cats`, NFKC-only fullwidth, ambiguous `cats` twice); new `test_a_merged_noun_that_is_one_exact_span_binds_as_quoted` (4 rows: `red cats`, Vietnamese `con mèo đen`, `cup` in `3 cupcakes`, `3 cats` in `3 cats`); the Hypothesis node now asserts every bound noun equals the reply and is exactly one `nfc_occurrences` span of the item. Before: 6 failed; after: 44 passed.
- P3-2: `configs/evaluation/count-verifier-generation-plan.example.json` case `cups-07` (hand-authored, in place so the 60-image layout and the 62 jobs stay): `entity` `red cups`, `noun_quote` `cups`, prompt "five red cups", claims `4/5/6 red cups`. New test `test_the_example_has_a_hand_authored_noun_unlike_its_entity` (in `test_count_set_generation.py`): exactly that one case differs, noun is one exact span of each claim, `check_claims_readable` passes.
- **Direction caveat (PM):** the generator renders every claim's `{noun}` slot from `entity` (`claim_ladder`), so plan data can only show a noun that is a span of the entity-based claim. The example shows the noun LESS specific than the entity; the MORE specific direction (entity `cups`, claim `3 red cups`, noun `red cups`) is covered by `test_count_noun_quote_637` (round 1) and the merged nodes, not by plan data. Expressing it in plan data needs a generator change (a separate claim slot); not built.
- Class sweep (`noun_quote` and `entity` in `count_qualification.py`, `language_fields.py`, the generator): no comparison requires equality. The claim-quotes-entity check (`registered_label`) and the noun-is-a-span check (`noun_binding_problem`, `_noun_problem`) are independent; nothing relates the two.
- **Flux node classified: not X01.** `test_non_default_budget_and_route_listener_identity_mismatch` fails identically with the base-commit (`89e55435`) `count_qualification.py` loaded in place of the X01 one (`git show` copy, redirecting runner, one run): "FLUX route prompt identity differs from its managed listener" raised before "currently qualified project ceiling". The test file, `config.py` and `dev.yaml` are unchanged between base and HEAD. It is a base failure (the above-limit listener 513 vs routes 384 hits the identity check first); no fix here, it belongs to the user's pre-existing list.

Checks: `test_merged_count_noun.py`, `test_count_noun_quote_637.py`, `test_count_set_generation.py`, `test_c56_operational_siblings.py` in one `-n 2` command: 267 passed. `test_count_qualification.py` not rerun (no changed source; 9 added passes in round 1). Ruff: `ruff check` "All checks passed!", `ruff format --check` "2 files already formatted".
`not_run`: mutants (no `src/` change, so no equality/NFC-span mutant target); mypy (no `src/` change); the six named sets (test and example-data change only; Ubuntu CI is canonical). Scratch removed.

## Delta re-review (Sonnet)

**Step 0 (read-only, 3 lines):** (1) read `git diff ecf9738a c64a6275` (6 files, no `src/` change) and the two fix-round notes; (2) replay mutants C and D on a scratch copy, run the three named suites once, read `language_fields._noun_problem`; (3) grep the example and fixture data for noun = entity, write the table, delete scratch.

### Earlier findings

| Finding | Status | Evidence |
|---|---|---|
| P2-1 (noun refilled from entity at `trial_request` or `_row` survives) | **Fixed** | New `test_a_noun_unlike_the_entity_survives_the_request_and_row_hops` (entity `cups`, claim `3 red cups`, noun `red cups`) asserts the request's `count_reading.noun_quote` and `_row(...).noun_quote` equal `red cups`. Replayed once on a scratch copy of `count_qualification.py` (focused test, `-n 0`): mutant D (`noun_quote=entity`, :1749) FAILED `assert 'cups' == 'red cups'` (killed); mutant C (`noun_quote=trial.entity`, :2579) FAILED the same assertion at the `_row` line (killed). Reproduced. |
| P3-1 (unused `resolved` parameter) | **Fixed** | `judge_reader_resolved_test_only()` takes no parameter and always loads `configs/dev.yaml`; both callers (`test_openai_images_correction_route.py:756`, `test_reviewed_authorization_bindings.py:427`) call it with no argument; the equality guard against `fixture_store_policy()` is unchanged. |
| P3-2 (example data never shows noun ≠ entity) | **Fixed in one direction** | `cups-07`: entity `red cups`, noun `cups` (check 4). |
| P3-3, P3-4 | Recorded by the PM for the 638 report | unchanged |

### Coverage table (6 checks)

| # | Check | Result | Evidence |
|---|---|---|---|
| 1 | P2-1 closed | Clean | Both mutants killed (table above). |
| 2 | P3-1 closed | Clean | The diff of `tests/support/store_transfer.py` is the parameter and docstring removal plus the one inlined load; no behaviour change for existing callers. |
| 3 | Round 2: 6 merged-noun nodes | Clean (one PM-open point) | `src/` is unchanged in the delta. `language_fields._noun_problem` (:228-240) refuses a missing noun, a bad shape, `count_noun_not_in_item` and `count_noun_ambiguous` through `_unique_span` (`nfc_occurrences`, exact NFC, no word edge) and never reads the entity. The old tests asserted a retired whole-word rule, so they were stale; no guard was weakened. The refusal test keeps four refusals: absent (`dogs`), case-changed (`Cats`), NFKC-only (fullwidth), ambiguous (`cats` twice). The bind-as-quoted test adds `red cats` (more specific noun), Vietnamese `con mèo đen`, `cup` in `3 cupcakes`, `3 cats`. The Hypothesis node now asserts `bound == noun` and exactly one `nfc_occurrences` hit. Suites: 253 passed (`test_count_noun_quote_637`, `test_merged_count_noun`, `test_count_set_generation`). Open point (the implementer's, not a defect): a noun containing the count number binds; refusing it would be a spelling rule (decision 576). |
| 4 | `cups-07` edit | Clean | 5 changed lines in one case (prompt "five red cups", entity `red cups`, noun `cups`, claims `4/5/6 red cups`), in place, so the 60-image layout and 62 jobs stay. Hand-authored: the generator reads `spec.noun_quote` only; nothing derives it. No digest pin of the plan example found (repo search excluding `.tmp`, `.venv`, `.git`, `tasks`; `plan_sha256` in `configs/vast/flow-profiles.json` is `null`); `test_count_set_generation` (layout, 62 jobs, `check_claims_readable`) passes, and the new test asserts exactly one differing case, `cups` is one exact span of each claim, and `check_claims_readable` passes. Consistent with decision 644: the plan now covers the less-specific direction; the more specific one (entity `cups`, claim `3 red cups`) is covered by the 637 and hop tests. No equality rule remains. The generator renders `{noun}` from `entity`, so plan data cannot show the more specific direction (the implementer says so; correct). |
| 5 | Flux budget failure classification | Credible (reasoned) | `test_flux_correction_prompt_budget.py` does not import `count_qualification`; `git diff 89e55435 c64a6275` shows no change to that test, `config.py`, `configs/dev.yaml` or `flux_prompt_contract.py`; the only `src/` file changed since the base is `count_qualification.py`. The failure cannot come from this change; the round-2 run under the base-commit module agrees. |
| 6 | No regression in the changed lines | Clean | The delta is tests, one example-data case and a test-support helper. Ruff is the implementer's run (not rerun by me). The 253-test run covers the touched files. |

### Class sweep: other fixtures that still assume noun = entity
- `configs/evaluation/count-verifier-set.example.json` (4 cases, noun = entity).
- `count-verifier-generation-plan.example.json`: 59 of 60 cases (the generator can only express a noun that is a span of the entity-based claim; a more specific noun needs a separate claim slot, not built).
- `tests/unit/count_qualification_doubles.py` `cups_case` and most `test_count_qualification` / `test_agreement_count_route` rows (labelled doubles; the noun ≠ entity path is covered by the 637 hop test and `test_the_noun_may_differ_from_the_entity_and_reaches_the_reading`).
- No test or source requires equality; this is data and fixture convention only (no finding).

### New findings
None (P0-P3) in the changed lines.

### Disclosures
- Read-only `git diff`/`show` only; searches excluded `.tmp/`. Scratch `.tmp/review2/` removed; no process left running; nothing opened under `.secrets/` or `.tmp/c34-round2/`.
- Not rerun by me: ruff/mypy, the six named sets, the flux node (relied on the implementer's notes and the import/diff check above).

### Verdict: **ACCEPT**
