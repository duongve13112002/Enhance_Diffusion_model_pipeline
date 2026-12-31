> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# T-COUNT-REFS: references despite an unreadable count (decision 538)

R-261, R-234, R-263. Brief: `.tmp/pm-state/briefs/t-count-refs.msg.md` in the main checkout. Evidence: `.tmp/scout-gen3-refs0/report.md`. Probes (cited, scratch): `.tmp/count-refs/probe_patched.py` (generation path), `.tmp/count-refs/probe_edit.py` (edit path).

## Step 0

**Unknowns and failure modes (verified by reading and two CPU probes, nothing edited)**
- Both paths share one function: `generation_keywords.py:682` and `auto_reference_keywords.py:178` call `auto_reference_keywords._exclusion` (`:258-277`). One change fixes both.
- `trusted_count` reads only digits 1-999 and English numerals (`observation_audit.py:2686`, `_NUMBER_WORDS` `:1375`). So `count_zero` is dead code for a real zero: "0 cats." today is `count_unproven` (test `test_auto_reference_keywords.py:166`); only a monkeypatched counter reaches `count_zero`.
- Lifting `count_unproven` is enough on the generation path: patched probe on the gen-vn-02 ledger gives K1 `request` "một bát phở bò nóng" (no numeral refusal, because `_sense_scope` returns None for an entity with a COUNT, so no waiver and no `numeral` refusal arises for "một").
- Zero/negation are already caught AFTER `_exclusion`, without a numeral list: (a) planner typing (`generation_negative_scope`, `reviewed_negative_scope`, NEGATIVE kinds; model-based); (b) segment cue screening (`_clauses_screened` / `_clauses_proven` via `denial_cues`, which includes `_zero_numerals`, a script-neutral `unicodedata.numeric` reading, `generation_keyword_gate.py:1324`); (c) `keyword_refusal` `zero_quantity`; (d) on the edit path the optional VLM `negation_judge`. Edit probe with `count_unproven` lifted: "0 cats." and "Several cats." and French "Une chatte." become `negation_scope_unproven` (capped, recorded), "Zero cats." stays `negated`, "Two cats." is requested. So on the edit path without a judge a non-English count still yields no keyword, now with a visible cap instead of a silent exclusion; with a judge the VLM decides (model-based).
- The reason is recorded in the bundle artifact (`excluded`: source, requirement id, reason) but NOT in the job record: `generation_pipeline.py:4408-4416` writes only status, failure, bundle_sha256, references, cap_reasons, reference_trim. The refs-0 gate reads the job record. The edit path already carries `excluded` in its auto-reference evidence (`auto_reference_stage.py:443`).
- Residual (accepted by decision 538, stated in docs): an unreadable count that means zero in a script/language with no cue list and not typed NEGATIVE by the planner would fetch references for an absent object; the COUNT requirement is still checked by the verifier.

**Questions (ranked; proposed answer first)**
1. Zero rule. Proposed: `_exclusion` excludes only on `negated`, `removed`, or a COUNT proven zero: `trusted_count == 0` or the count text holds a numeral run whose every character has `unicodedata.numeric == 0` (script-neutral, no language list; a small local helper in `auto_reference_keywords.py` so `generation_keyword_gate.py` stays untouched; the duplicate of the 10-line `_zero_numerals` is the price). Every other unreadable count is NOT excluded. Zero in words is left to the existing cue screening and planner typing above (no new word list). OK?
2. Record. Proposed: add `retrieval.excluded` to the generation job record (payload-free list of `{source, ledger_requirement_id, reason}`), only when non-empty (unchanged jobs keep their keys, like `variants`/`untrusted`), plus the same for original keywords that end `keyword_limit_exceeded` or `query_unsupported` (status as reason) so no main entity vanishes silently. No new `zero_reason`, no gate change; `zero_reference_reason` and `previous_job_gate` stay as they are. Optional, diagnostic only: `list_zero_reference_jobs.row_of` surfaces `excluded_reasons` so the FAIL detail shows why (never allowlisted). Include the optional part?
3. `count_unproven` code. Proposed: stop producing it; keep it in `ExclusionReason` (`auto_reference_evidence.py:80`) so persisted old records still validate; remove from the producer's `Exclusion` literal. OK?
4. Edit path without a negation judge: accept the capped `negation_scope_unproven` for non-English counts (no change to `_clauses_proven`, which is English-grammar) as "fixed"; Option A fully holds only where the judge is configured. Confirm, or widen scope to `_clauses_proven`?
5. gen-vn-02 under `max_keywords: 4` (profile): K1 phở bò + 3 others are requested and "bàn gỗ" becomes `keyword_limit_exceeded` (recorded by Q2). Not a defect; stated so the PM expects it.

**Plan** (after go; invariant: fail-closed allowlist, exclude ONLY on proven negation/removal/zero)
1. `auto_reference_keywords.py`: `_exclusion` count branch per Q1; docstring (`:13`) and `Exclusion` literal per Q3.
2. `generation_pipeline.py` (+ `generation_retrieval.py` only if a helper is needed): record `retrieval.excluded` per Q2; `generation_keywords.py:13` docstring.
3. Tests (tracked): update `test_auto_reference_keywords.py:166-196` and `test_auto_reference_synthesis.py:885`; add Hypothesis property over counts in Latin/Arabic-Indic/Devanagari/fullwidth digits and vi/fr/ja/ar/hi words (invariant: never `count_unproven`; excluded iff zero numeral; unreadable non-zero is requested or capped, never silent); counter-tests "không có bát", "no cats", "0", "٠"; gen-vn-02 ledger reproduction (phở bò requested); record test: every remaining exclusion and non-request status appears in `retrieval.excluded` with its reason; gate test that `references_zero` with `excluded` present still FAILs (`reason_unrecorded`). No function-level imports of `@given` modules.
4. Docs once: N078 table row, `docs/generation-pipeline.md` record keys, `implementation-notes.md` decision 538 entry, `scripts/r3_e2e/README.md` only if Q2 optional part.
5. Checks: targeted tests through `test_slot.py`, `-n 2`, `-p no:randomly`; the brief's test sets; 3-10 mutants on changed lines on a scratch copy; ruff, ruff format --check, flake8 (100), mypy once.
- **Finish line:** gen-vn-02 reproduction requests K1; "0"/"٠"/negated/removed stay excluded with reason; `retrieval.excluded` present in the record test; gate still FAILs a refs-0 job; all brief test sets green; FLUX hash tests listed as expected-changed for the PM requalification.

## Configuration impact

None for deployment values. Reason: the change removes a source rule (exclude on an unreadable count) and adds a closed-code record field; no model, provider, path, device, budget, threshold, timeout or language list is introduced, and no profile key changes. Retained literals in the changed path: exclusion codes `negated`/`removed`/`count_zero` (protocol-bound, closed record codes); the zero test is Unicode numeric value 0 (safety-bound, script-neutral, not a language list). `max_keywords` stays the existing profile value.

## Sibling sweep

| Site | Silent today? | Plan |
|---|---|---|
| `_exclusion` `negated` / `removed` | in bundle only | proven; recorded in `retrieval.excluded` |
| `_exclusion` `count_zero` | in bundle only; unreachable for real zero | now reachable (Q1); recorded |
| `_exclusion` `count_unproven` | in bundle only, no cap (the defect) | no longer produced |
| `negation_scope_unproven` (both paths) | capped + bundle | recorded |
| `keyword_limit_exceeded` / `query_unsupported` | bundle keywords; `query_unsupported` capped | recorded (Q2) |
| `_admit_caller_keywords` (negated_in_original, duplicate, limit) | bundle only | recorded |
| `failure` `ledger_untrusted` | capped | unchanged |
| Edit path `extract_reference_keywords` | evidence carries `excluded` | fixed by shared `_exclusion` |

## PM go (answers)

Q1-Q3, Q5 as proposed; Q2 includes the optional `excluded_reasons` diagnostic. Q4: no `_clauses_proven` widening; reuse of the generation cue screening on the edit path judged NOT small (needs `generation_keyword_gate.py` (FLUX-bound), `generation_keywords._cue_account` (imports `auto_reference_keywords`: circular) and swaps the T4 allowlist for a cue denylist), so the recorded `negation_scope_unproven` cap stays (decision 532). Residual, edit path: only `configs/overlays/vast-arm-negation-vlm.yaml` sets `correction.references.negation_judgement.mode: vlm`; `dev.yaml`, `r3-gen-8gb*.example.yaml`, `vast-arm-negation-word-list.yaml` and every profile that omits the key use `word_list` (default `DEFAULT_NEGATION_JUDGEMENT`).

## Steps

1. `auto_reference_keywords.py`: `_exclusion` excludes only `negated`/`removed`/`count_zero` (`trusted_count < 1` or `_states_zero`: at least one `Nd` number, every `Nd` number zero, see Fix round 1); `count_unproven` removed from `Exclusion`, kept in `ExclusionReason` (old records). Docstring updated; `generation_keywords.py` docstring + `reason: ExclusionReason | None` annotation (mypy).
2. `generation_pipeline.py`: `_not_requested_of(bundle)` -> `record["retrieval"]["excluded"]` (only when non-empty): bundle exclusions plus non-`request` keyword statuses. `list_zero_reference_jobs.py`: `excluded_reasons()` + row key; `previous_job_gate.py`: `excluded_reasons` in the `references_zero` detail only (allowlist untouched).
3. Tests: new `tests/unit/test_count_refs_538.py` (46+ cases incl. Hypothesis over 6 digit scripts x unreadable phrases, gen-vn-02 reproduction, negation counter-tests vi/en, edit path with/without judge, record tests, pipeline record test); updated `test_auto_reference_keywords.py`, `test_auto_reference_synthesis.py` (`count-zero`), `test_r3_previous_job_gate.py`, `test_r3_list_zero_reference_jobs.py`.
4. Checks so far: ruff/format/flake8(100) clean on 10 changed files; mypy (`src/image_correction`) clean. Brief test-set run (194 files, `-n 2`) log `.tmp/count-refs/suite.log`. Docs: N078 row, `scripts/r3_e2e/README.md` done; `docs/generation-pipeline.md` and `implementation-notes.md` entry pending; mutants pending.

## Configuration audit

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Override and refusal test | Retained-literal class |
|---|---|---|---|---|---|
| Unreadable count excludes nothing (behaviour, not a value) | none (no deployment choice) | n/a | n/a | `test_an_unreadable_count_excludes_nothing`, property tests | n/a |
| Exclusion codes `negated`/`removed`/`count_zero` | closed record codes (`ExclusionReason`) | Literal | n/a | `test_a_proven_zero_in_any_script_is_count_zero` | protocol-bound |
| Zero test: at least one Unicode `Nd` number, every `Nd` number zero (round 2) | none | n/a | n/a | zero/non-zero parametrized tests, F1 regressions, mixed-number property over 5 scripts | safety-bound (script-neutral, no language list) |
| `EXCLUDED_REASONS` closed set in the lister (round 2) | none | membership; other value -> `unknown` | n/a | parametrized lister test, mirror test against `ExclusionReason` + `KeywordStatus` | protocol-bound |
| `retrieval.excluded` record field | none | closed reason strings from the bundle | n/a | `test_every_exclusion_and_non_request_keyword_carries_its_reason`, pipeline record tests | protocol-bound |
| `max_keywords` (limit) | `generation_pipeline.retrieval.max_keywords` (unchanged) | existing | existing profiles | `test_the_profile_keyword_limit_leaves_the_rest_visible` | configurable |
| `excluded_reasons` gate detail | none; never in `zero_reference_allowed_reasons` | n/a | n/a | gate test: refs-0 with `excluded` still FAILs; mutant M10 killed | protocol-bound |

No new key, default or literal of a deployment choice; rows above are all retained literals classified, none `defect`.

## Results

- **Result:** gen-vn-02 ledger now requests "một bát phở bò nóng" as K1 (`test_gen_vn_02_requests_the_entity_whose_count_is_vietnamese`); under `max_keywords: 4` "bàn gỗ"/"quán vỉa hè" are `keyword_limit_exceeded` and recorded. Zero digits (Latin, fullwidth, Arabic-Indic, Devanagari, Thai, CJK), `negated` (vi "không có bát sứ", en "no cats") and `removed` stay excluded; the record carries `retrieval.excluded`; the gate still FAILs refs-0 (`reason_unrecorded`) and shows `excluded_reasons`.
- **Edit path:** shares `_exclusion`. Judge `vlm` admits a Vietnamese count; without a judge the entity ends `negation_scope_unproven` (recorded, capped). Not widened (Q4). Committed profile with `negation_judgement.mode: vlm`: only `configs/overlays/vast-arm-negation-vlm.yaml`.
- **Tests (each `-p no:randomly`, `-n 2`, via `test_slot.py`):** group A (112 files: importers of auto_reference_keywords, observation_audit, generation_keywords, generation_retrieval, list_zero, previous_job_gate, verdict_gate, the FLUX `IMPLEMENTATION_FILES` tests, the named suites, the new file): 11793 passed, 13 skipped, 52 failed, all in `test_r3_precision_a2_fix1.py` (child process died at start, exit 0xC0000142, empty stderr, under load with another worktree); the file re-run alone: 96 passed, 9 skipped. Group B (82 files importing `generation_pipeline`): 6664 passed, 16 skipped. Skips are pre-existing (absent Qwen processor, Windows file lock, symlinks, canonical venv).
- **FLUX hash tests** (files listing `IMPLEMENTATION_FILES`): `test_evidence_hash_scopes`, `test_flux2_global_edit_qualification`, `test_gemini_reference_smoke`, `test_images_edit_capacity_one_qualification`, `test_images_edit_qualification`, `test_language_tables`, `test_qwen21_qualification`, `test_r3_precision_a2_fix1` all pass; the recorded FLUX implementation hash changes because `auto_reference_keywords.py` changed: expected, PM requalifies after merge.
- **Lint:** ruff check clean; `ruff format --check`: "10 files already formatted"; flake8 (100) clean; mypy `src/image_correction`: "Success: no issues found in 451 source files".
- **Mutants (scratch copy, focused tests, 10/10 killed):** M1 drop `_states_zero`; M2 reintroduce unproven exclusion; M3 `all`->`any`; M4 no decimal joiner; M5 `numeric`->`digit`; M6/M7/M8 record helper/wiring; M9 lister key; M10 gate allowlisting `excluded_reasons`. Log `.tmp/count-refs/mutants.log`.
- **not_run:** live effect (no model, network, GPU or service); Hypothesis `explore` profile; configs sweep (no config file changed).
- **Cleanup:** scratch copy, basetemps and temp removed; small logs and probes kept in `.tmp/count-refs/`; no process left running; no Git writes.

## Fix round 1 (QA FEEDBACK: F1, F2, F3, F4)

- **F1/F2 (P2), class fix:** `_states_zero` is now: at least one Unicode `Nd` digit (value from `unicodedata.decimal`, which only `Nd` has) and EVERY `Nd` digit zero, which is the same as "at least one `Nd` number and every `Nd` number zero"; non-`Nd` numeric characters (Han zero, 〇, Roman numerals, fractions, circled digits) never prove a zero; `0.5`, `0,5` and Arabic `0.5` hold a non-zero digit, so no decimal-separator handling is needed and `_DECIMAL_JOINERS` is removed (mutant R15 survived because the joiner was redundant: the simplification follows from it). `3 cats and 0 dogs`, `2 cans of 0% cola`, `1 0 cats` stay unproven. Sibling forms covered by the Hypothesis property: other words with Han zero, several numbers and mixed scripts in one count.
- **F3 (P3):** the lister's `excluded_reasons` echoes only `EXCLUDED_REASONS` (`ExclusionReason` values plus `query_unsupported`, `keyword_limit_exceeded`); any other value, a missing or non-string reason on a mapping row becomes `unknown`. `retrieval.excluded` is NOT bound to the verified bundle: not required, it is diagnostic only and never a zero-reference reason.
- **Tests:** F1 strings (three-parts, bag-of-snacks, `3 cats and 0 dogs`, `2 cans of 0% cola`, `1 0 cats`) plus Arabic `0.5`, `0.5`, `0,5` as regressions; Han zero/〇 moved from the zero list to the non-zero list; new Hypothesis `test_property_a_count_is_zero_only_when_every_number_is_zero`; lister closed-set and mirror tests.
- **Residual (accepted, decision 538, consistent with decision 532; no code change):**
  - F4: zero or negation in words with no cue list and no planner NEGATIVE typing is requested (Arabic, Russian, Thai examples in the review; Thai ends `query_unsupported`, recorded). English, Vietnamese, French, German, Spanish and Chinese words are caught by the cue screening. Never a numeral list (decisions 534, 538).
  - Edit path (Q4): a non-English prompt without `correction.references.negation_judgement.mode: vlm` ends `negation_scope_unproven` (recorded, capped); only `configs/overlays/vast-arm-negation-vlm.yaml` sets `vlm`.
- **Checks:** five targeted files (`test_count_refs_538`, `test_auto_reference_keywords`, `test_auto_reference_synthesis`, `test_r3_previous_job_gate`, `test_r3_list_zero_reference_jobs`) via `test_slot.py`, `-n 2`, `-p no:randomly`: 306 passed, 1 skipped (symlinks unavailable on this host). ruff, `ruff format --check` (10 files), flake8 (100) and mypy (`src/image_correction`, 451 files) clean. Mutants on the changed lines: R11 (`all`->`any`) and R14 (lister closed set) killed; R12 (`Nd` category -> numeric) and R15 (no joiners) SURVIVED as redundant code, so `_is_digit` and `_DECIMAL_JOINERS` were removed; on the simplified code S1 (`0 in digits`), S2 (no `bool(digits)`) and S3 (`numeric` for `decimal`) all killed. The Hypothesis `explore` profile and the wider suite are `not_run` this round (delta only); the FLUX hash change stays expected, the PM requalifies.

## AUTO PROGRESS 2026-10-30T21:47:46+07:00 (PreCompact, trigger=auto)
Written by the worker's PreCompact hook (mechanical); the sections above stay authoritative.
- git status (D:\Project_github\Enhance_Diffusion_model_pipeline\.tmp\worktrees\r3-count-refs):
  - `## r3-count-refs-20261030`
- last changed files: `D:\Project_github\Enhance_Diffusion_model_pipeline\.tmp\worktrees\r3-count-refs\tasks\R3_COUNT_REFS_TASK.md`; `D:\Project_github\Enhance_Diffusion_model_pipeline\.tmp\worktrees\r3-count-refs\.tmp\count-refs\mutants.sh`; `D:\Project_github\Enhance_Diffusion_model_pipeline\.tmp\worktrees\r3-count-refs\.tmp\count-refs\suite.sh`; `D:\Project_github\Enhance_Diffusion_model_pipeline\.tmp\worktrees\r3-count-refs\.tmp\count-refs\files.sh`; `D:\Project_github\Enhance_Diffusion_model_pipeline\.tmp\worktrees\r3-count-refs\.tmp\count-refs\mutate.py`; `D:\Project_github\Enhance_Diffusion_model_pipeline\.tmp\worktrees\r3-count-refs\implementation-notes.md`; `D:\Project_github\Enhance_Diffusion_model_pipeline\.tmp\worktrees\r3-count-refs\docs\generation-pipeline.md`; `D:\Project_github\Enhance_Diffusion_model_pipeline\.tmp\worktrees\r3-count-refs\scripts\r3_e2e\README.md`; `D:\Project_github\Enhance_Diffusion_model_pipeline\.tmp\worktrees\r3-count-refs\docs\note\N078-generation-pipeline-design.md`; `D:\Project_github\Enhance_Diffusion_model_pipeline\.tmp\worktrees\r3-count-refs\src\image_correction\generation_keywords.py`
- last assistant text: T-COUNT-REFS is implemented in the worktree and all test groups pass, apart from 52 spawned-process failures that passed on re-run. The live effect is not run (no model, network or GPU). - **Fix:** an entity with an unreadable count (any language) now gets its references. '_exclusion' (shared by the generation and edit paths) excludes only on 'negated', 'removed', or a proven zero ('trusted_count' below 1, or a number whose digits all have Unicode numeric value 0; no numeral list). 'count_unproven' is no longer produced but stays in 'ExclusionReason' for old records. - **gen-vn-02:** the ledge ...
