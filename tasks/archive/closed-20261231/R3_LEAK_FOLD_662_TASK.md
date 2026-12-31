> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R3 leak fold (decision 662)

Brief: `.tmp/pm-state/briefs/fold662.full.md` (PM copy). Branch `r3-leak-fold-662` from `6ea8095b`.

## Brief header

- **Goal:** R-261 T7, decision 662. Make the reference-text leak n-gram measure compare accents, case and normal forms using Unicode properties.
- **Done check:** stage measurement and root cause, original regression unchanged and passing, cross-script coverage, 3–5 focused mutants, and clean Ruff, Ruff format and flake8 on changed Python files.
- **Scope:** `scripts/retrieval_eval/metrics.py`, additive tests in `tests/unit/test_retrieval_eval_metrics.py`, this handoff, and task-owned scratch. Document the accepted metric and its evidence once at integration.
- **Run limit:** about 15 Step 0 and 30 implementation tool calls, stop past 50. Windows CPU only, offline, with zero model/provider calls and no Git commands.
- **Trivial:** no.

## Step 0

### Unknowns and failure modes

- Where normalization, folding, tokenizing or intersection loses a match. The fixture's `NFD` call might provide no actual decomposed marks. Measured below with the two fixture inputs and a genuinely decomposed control.
- Borrowing an evaluation or production helper may change quote binding, ranking, description-overlap scores or generated-prompt acceptance. Follow the measured call chain and keep the decision 662 change on the evaluation leak path.
- The VL evaluation hashes `metrics.py` as scoring code (`vl_embed_eval.py:71`). An older frozen report may fail validation after the change. Verify the stale-code refusal and leave old evidence intact. There was no inventory of existing frozen reports in Step 0.

### Questions

1. **PM plan approval:** approve an evaluation leak-only `word_ngrams` change? Proposed answer: yes. The description Jaccard and production span detector also preserve accents, with distinct callers and evidence semantics. Review their scope separately.

### Stage measurement

Windows probe exited 0 through the root `test_slot.py`, using project Python 3.12.10, pip 25.0.1 and Unicode data 15.0.0. The asserted `image_correction` origin was this worktree's `src/image_correction/__init__.py`. Command from the worktree, with `PYTHONPATH` set to its `src`, `PYTHONNOUSERSITE=1`, `PYTHONDONTWRITEBYTECODE=1`, worktree-local `TEMP`/`TMP`, and `ANTHROPIC_BASE_URL` unset:

```powershell
$root = 'D:/Project_github/Enhance_Diffusion_model_pipeline'
$python = "$root/.venv/Scripts/python.exe"
& $python -B "$root/tools/agent-workflow/test_slot.py" -- $python -B "$PWD/.tmp/fold662/measure.py"
```

Probe logic: feed each input to `normalize_query(text).text`, `trigram_fold`, `folded_words`, `word_ngrams(text, 3)`, and print `ascii`/`ord` values at each text stage. Probe the candidate separately with `unicodedata.normalize('NFKD', text)`, a `not unicodedata.combining` filter, `str.casefold()` and NFC. The table preserves the scratch probe's output. Hexadecimal code points use `0020` for a space.

| Label | Text | Code points |
| --- | --- | --- |
| A, NFC reference | `Một bát Phở Bò nóng hổi` | `004D 1ED9 0074 0020 0062 00E1 0074 0020 0050 0068 1EDF 0020 0042 00F2 0020 006E 00F3 006E 0067 0020 0068 1ED5 0069` |
| B, NFD-generated fixture | `mot bat PHO BO dac biet` | `006D 006F 0074 0020 0062 0061 0074 0020 0050 0048 004F 0020 0042 004F 0020 0064 0061 0063 0020 0062 0069 0065 0074` |
| C, truly NFD reference control | `Một bát Phở Bò nóng hổi` | `004D 006F 0323 0302 0074 0020 0062 0061 0301 0074 0020 0050 0068 006F 031B 0309 0020 0042 006F 0300 0020 006E 006F 0301 006E 0067 0020 0068 006F 0302 0309 0069` |
| D, stripped reference | `Mot bat Pho Bo nong hoi` | `004D 006F 0074 0020 0062 0061 0074 0020 0050 0068 006F 0020 0042 006F 0020 006E 006F 006E 0067 0020 0068 006F 0069` |
| E, proposed folded reference | `mot bat pho bo nong hoi` | `006D 006F 0074 0020 0062 0061 0074 0020 0070 0068 006F 0020 0062 006F 0020 006E 006F 006E 0067 0020 0068 006F 0069` |
| F, proposed folded generated text | `mot bat pho bo dac biet` | `006D 006F 0074 0020 0062 0061 0074 0020 0070 0068 006F 0020 0062 006F 0020 0064 0061 0063 0020 0062 0069 0065 0074` |

| Stage | Reference | Generated fixture | Decomposed reference control |
| --- | --- | --- | --- |
| Input (NFC, NFD flags) | A (true, false) | B (true, true) | C (false, true) |
| `normalize_query(...).text` | A | B | A |
| `trigram_fold` | A | B | A |
| Current `_WORD.findall` | `[Một, bát, Phở, Bò, nóng, hổi]` | `[mot, bat, PHO, BO, dac, biet]` | Same as A. Each token's code points are the corresponding run between `0020` in A or B. |
| Current 3-grams in input order | `Một bát Phở`, `bát Phở Bò`, `Phở Bò nóng`, `Bò nóng hổi` | `mot bat PHO`, `bat PHO BO`, `PHO BO dac`, `BO dac biet` | Same as A |
| Candidate NFKD | C | B | C |
| Candidate remove nonzero combining classes | D | B | D |
| Candidate casefold + NFC | E | F | E |

**Root cause:** `scripts/retrieval_eval/metrics.py:144` delegates the evaluation fold to two NFC-only helpers (`src/image_correction/concept_mentions.py:42–52`). NFC already works: C becomes A in the first stage, and `trigram_fold` preserves it. The requested case and accent equivalence are absent at the metric call site. The tokenizer preserves both differences. There are four n-grams per side and zero overlap. `leak_matches(..., 3)` actually returned `[]` against the full fixture, while `tests/unit/test_retrieval_eval_metrics.py:110–113` expects two hits. E and F yield those two shared spans by inspection. Fixture B contains zero combining marks, so it cannot establish NFC/NFD equivalence by itself.

### Caller inventory and class sweep

The only proposed changed function is `word_ngrams` (`metrics.py:153–157`). Its existing executable callers are `leak_matches` on the reference side (`metrics.py:169`), the generated side (`:174`), and the invalid-size test (`test_retrieval_eval_metrics.py:116`). The callers of `leak_matches` are the two evaluation entry points below and the existing metric test (`:110,:114`) and plan-policy test (`test_lmf_plan_field_evidence_retrieval.py:163–175` wraps the call). `folded_words` currently feeds both `word_ngrams` and the two Jaccard operands (`evaluate_concept_retrieval.py:992–994`).

| Measure or adjacent text guard | Evidence and disposition |
| --- | --- |
| Offline reference n-grams, `evaluate_concept_retrieval.py:1457,1480`, registered at `:1620` | Same gap via `leak_matches`. The proposed change covers both operands. CLI contract at `test_retrieval_eval_cli.py:1085`. |
| VL evaluation query admission, `vl_embed_eval.py:260,297–303`, called at `:225` | Same gap via `leak_matches`. The proposed change covers both operands. Plan tests at `test_lmf_plan_field_evidence_retrieval.py:155,321`. |
| Description overlap Jaccard, `evaluate_concept_retrieval.py:992–994,1077–1079` (evaluate and evaluate-windows at `:1114,1307`) | Same accent/case gap, measured Jaccard `0.0` for A/B, while A/C token lists agree. Preserve this separate diagnostic in the proposed scope. |
| VL query duplicates and label-copy checks, `vl_embed_queries.py:18–21,64–77` | A/C fold to E and B folds to F. The fixture's accent/case gap is absent here. The separate forbidden key-fragment check uses only casefold on both sides (`:42,:71`), so canonical forms and accents are not equated by that key check. It checks declared IDs, hashes and filenames. |
| Evaluation keyword collision and query duplicates, `store.py:439–440,475–478,561–565` | NFC and whitespace identity. Same accent/case distinction by inspection, with canonical forms equated. Store identity is outside the leak metric. |
| Production reference-span leak guard, `src/image_correction/merged_reference_leak.py:38–57,104–120` | Measured A/C give the same `letters_only` result and case is folded. A retains `1ED9`, `1EDF` and `00F2` while B uses `006F`, so the folded spans still differ on accents. Uses a configured UTF-8 byte span and strips punctuation/spaces. Edit and generation call at `merged_vlm_edit.py:382` and `merged_vlm_generation.py:106`. Any production change needs separate scope. |
| Adjacent `src/` comparisons | Concept-card key collisions use NFC + whitespace (`concept_cards.py:284–291,439–454`), a distinct identity contract. Lexical retrieval (`knowledge_text_projection.py:94–99`) already strips nonspacing marks and casefolds, with a named-base transform outside the evaluation algorithm. OCR expectation comparisons (`text_check.py:100–121,276–291`) apply their strict/lenient contract. Exact quote binding (`concept_mentions.py:42–47,81–82`, `word_boundaries.py:6–8`) preserves accents and case by decision 631. |

### Plan and verification

1. After PM approval, apply NFKD, remove characters with nonzero Unicode canonical combining class, casefold, and recompose to NFC inside `word_ngrams` before the existing `_WORD` tokenizer. Keep the exact-NFC helper APIs, Jaccard tokenization, n-gram size validation and output/report shape. Reuse stdlib Unicode properties with no script-specific table. The local path keeps the ranking and quote semantics outside this change. NFC at the end preserves composed nonaccented text such as Hangul in emitted grams.
2. Add a true NFC/NFD Greek fixture with accents and mixed case, using a non-default gram length and an unrelated negative. Include a compatibility-width or Hangul example to pin decomposition/recomposition and an explicit negative where distinct base letters remain distinct. Preserve the existing decision-662 test verbatim.
3. One foreground pytest command through root `test_slot.py`, with `-n 2 -p no:cacheprovider --basetemp <worktree>/.tmp/fold662/bt -o pythonpath=<worktree>/src`. Select `tests/unit/test_retrieval_eval_metrics.py`, `test_retrieval_eval_cli.py::test_leak_check_writes_matches`, `test_lmf_plan_field_evidence_retrieval.py`, and `test_vl_embed_eval.py`. Include requested checks `test_tracked_config_sweep.py` (config profiles), `test_config_key_effect.py`, `test_evidence_hash_scopes.py`, `test_json_depth.py`, and `test_requirement_pins.py` plus the frozen scoring-code digest test in `test_vl_embed_eval.py` (digest pins). Check changed-module importers in that selection via the CLI and VL/LMF caller modules. Use the worktree `src` for both Python path settings and verify import origin.
4. In scratch copies, run focused mutants separately through the limiter: skip NFKD/replace with NFC, keep combining marks, skip casefold, skip final NFC. Verify the scratch metric is imported and record kills or explanations. Run Ruff check, Ruff format check and flake8 on changed Python files. At acceptance update the evaluation note/index, record row-by-row audit and exact outputs, and clean scratch. Leave the work uncommitted.

### Research required before code

Confirm what the installed Unicode operations do on NFC, NFD and ASCII, whether the shared helpers serve decision 631, and whether the metric is artifact-bound. The probe and source evidence are below.

### Configuration impact

None. The change is an offline text-equivalence calculation for decision 662, with no new profile choice. The caller-supplied n-gram length (`--leak-ngram-words` and `EvaluationPlan.query_leak_ngram`) keeps existing validation and refusal. No model/provider/endpoint, resource/topology/concurrency, inference, retry/deadline, path/cache/output, or lifecycle setting is affected.

## Steps

1. PM approved the leak-only approach. Applied NFKD, combining-class filtering, casefold and NFC in `word_ngrams`.
   The Jaccard diagnostic and exact-NFC helpers remain on their existing paths.
2. Added two non-default size cases covering genuinely decomposed Greek, Hangul recomposition, compatibility width and distinct bases.
   The width fixture uses a Unicode name escape after Ruff flagged the literal as visually ambiguous.
3. Ran the foreground CPU suite; 352 passed and the CLI display assertion failed. The original decision-662 regression and both new cases passed.
   The CLI exited zero, saved two hits and emitted a folded label where the existing assertion expects the original spelling.
4. Killed all four scratch mutants, reproduced the metrics-specific stale-code refusal, and passed the three lint checks.
   Removed 470 owned files and 61 directories (858,171 bytes) and verified `.tmp/fold662` was absent.
5. The PM confirmed that CLI reports display folded comparison tokens. Updated only the two expected rows in `test_retrieval_eval_cli.py:1116–1119`.
   Exact list equality verifies two hits and the metric's sort order. The original metric specification remains intact.
6. Passed the focused CLI and metrics rerun and all three lint checks on the changed CLI test file.
   Verified the metric digest was unchanged and removed 149 scratch files and 6 directories (112,361 bytes).

### CLI expectation follow-up

The old rows were:

```json
[
  {"source": "pho_bo:visual", "ngram": "Một bát phở"},
  {"source": "pho_bo:visual", "ngram": "bát phở bò"}
]
```

The approved rows are:

```json
[
  {"source": "pho_bo:visual", "ngram": "bat pho bo"},
  {"source": "pho_bo:visual", "ngram": "mot bat pho"}
]
```

Configuration impact is none, because the QA follow-up changes the two test expectations only. The new row literals are test-only. The previous configuration audit and mutant results apply to the same metric bytes.

After asserting the worktree package origin, the focused Windows CPU command was run once with the same environment and paths as the foreground suite below:

```powershell
& $python -B "$root/tools/agent-workflow/test_slot.py" -- $python -B -X faulthandler -m pytest `
  -q -n 2 -p no:cacheprovider --tb=short --basetemp "$worktree/.tmp/fold662/bt" `
  -o "pythonpath=$worktree/src" tests/unit/test_retrieval_eval_cli.py::test_leak_check_writes_matches `
  tests/unit/test_retrieval_eval_metrics.py
```

Exit 0, `25 passed in 7.93s`. Lint commands were `$python -B -m ruff check --no-cache`, `$python -B -m ruff format --check --no-cache`, and `$python -B -m flake8`, each on `tests/unit/test_retrieval_eval_cli.py`. All exited 0. Ruff printed `All checks passed!`, Ruff format printed `1 file already formatted`, and flake8 had empty output. The host hook refused a combined invocation. The import check and pytest then ran as separate limiter commands, with one pytest run. The broader suite and mutants were `not_run` on the two changed CLI test expectations under the focused retest brief.

### Foreground verification command

From the worktree, with the same Python environment as Step 0 and `HYPOTHESIS_STORAGE_DIRECTORY` set to `$worktree/.tmp/fold662/hypothesis`:

```powershell
$root = 'D:/Project_github/Enhance_Diffusion_model_pipeline'
$worktree = "$root/.tmp/worktrees/r3-lmf-queue"
$python = "$root/.venv/Scripts/python.exe"
& $python -B "$root/tools/agent-workflow/test_slot.py" -- $python -B -X faulthandler -m pytest `
  -q -n 2 -p no:cacheprovider --tb=short --basetemp "$worktree/.tmp/fold662/bt" `
  -o "pythonpath=$worktree/src" --junitxml "$worktree/.tmp/fold662/suite.xml" `
  tests/unit/test_retrieval_eval_metrics.py `
  tests/unit/test_retrieval_eval_cli.py::test_leak_check_writes_matches `
  tests/unit/test_lmf_plan_field_evidence_retrieval.py tests/unit/test_vl_embed_eval.py `
  tests/unit/test_config.py::test_qwen_inference_profiles_explicitly_select_effective_settings `
  tests/unit/test_tracked_config_sweep.py::test_every_registered_exception_still_reads_configs `
  tests/unit/test_tracked_config_sweep.py::test_the_scan_sees_a_direct_glob `
  tests/unit/test_tracked_config_sweep.py::test_the_scan_sees_each_direct_read_form `
  tests/unit/test_config_key_effect.py tests/unit/test_evidence_hash_scopes.py `
  tests/unit/test_json_depth.py tests/unit/test_requirement_pins.py
```

The configuration-profile set uses the explicit-profile test and the Git-free scan tests. The tracked inventory and scratch-index test nodes call Git and were excluded under the brief. The CLI, VL and LMF tests import the changed module through its callers.

## Completion report

- **Work completed:** `scripts/retrieval_eval/metrics.py:154–160` implements the approved fold in `word_ngrams`. `tests/unit/test_retrieval_eval_metrics.py:119–131` adds Greek and Hangul/width cases. `tests/unit/test_retrieval_eval_cli.py:1116–1119` now expects the folded and sorted report rows. The original regression body, CLI code, `folded_words`, description Jaccard, exact-NFC helpers and production span guard were preserved. The change is uncommitted.
- **Result and evidence:** The initial foreground Windows CPU suite exited 1 after 360.52 s (353 cases, 352 passed, 1 CLI assertion failed, 0 skipped, 1 Starlette deprecation warning). The original regression, both cross-script cases, `test_query_policy_reaches_its_consumer[C049]`/`[C050]` and the stale-code refusal test passed. Four mutants killed. The focused follow-up passed all 25 tests after the expected rows were updated. Ruff check, Ruff format and flake8 passed on the respective changed files. Live runs are `not_run` under the brief.
- **Important changes and reasons:** Local leak normalization applies the decision at both comparison operands. The metric's reported `ngram` remains a string derived from the comparison tokens. Frozen VL evaluation reports that bind the previous `metrics.py` digest become stale by design. The implementation SHA-256 is `b86c4fe18e66cbc8233c50c99aac59dfbc4e56629011e08d73584b27644c4a9b`.
- **Problems, risks and remaining work:** The initial CLI assertion expected accented text. The PM confirmed the folded display contract, and the approved expectation change passed the focused retest. The production accent gap remains a separate PM product item. No Git commands were run. The configured limiter handled its own slot bookkeeping.

### Frozen evidence and production follow-up

- `vl_embed_eval.py:71` includes `metrics.py` in `_CODE_FILES`, `:94–96` hashes its bytes, and `:334–336` refuses a mismatch. The suite passed `tests/unit/test_vl_embed_eval.py::test_a_changed_scoring_code_or_an_old_freeze_kind_is_refused`, which checks `with pytest.raises(ev.EvaluationError, match=r"code file vl_embed_scoring\.py changed"):` around `ev.verify_freeze(run)`. A scratch probe verified a current frozen manifest and then substituted only the `metrics.py` digest. It exited 0 after observing `code file metrics.py changed after the freeze; freeze a new run`. No recorded evaluation artifact was changed or inventoried.
- **PM product item, separate task:** The production reference-span guard (`merged_reference_leak.py:38–57,104–120`) preserves accents. The Step 0 probe measured `letters_only(A) = mộtbátphởbònónghổi` and `letters_only(B) = motbatphobodacbiet`. A retains `1ED9`, `1EDF` and `00F2` where B carries `006F`. C folded to the same value as A. This measures the production fold directly. A production acceptance-path test is `not_run` under this brief.

### Focused checks and self-review

The scratch variants and stale-metrics probe ran via `& $python -B "$root/tools/agent-workflow/test_slot.py" -- $python -B -X faulthandler "$worktree/.tmp/fold662/check.py" <variant>`. Each mutant copied just `metrics.py`, asserted its scratch import, and ran one selected `tests/unit/test_retrieval_eval_metrics.py` node via `pytest.main` with `-q -n 0 -p no:cacheprovider --tb=short --basetemp <worktree>/.tmp/fold662/bt-<variant> -o pythonpath=<worktree>/src`. The worktree package origin was asserted before each run. A plugin import-rewrite warning appeared in each mutant run.

| Variant | Mutated behavior | Killing evidence |
| --- | --- | --- |
| `nfc-first` | NFKD replaced with NFC | Original leak regression returned `[]` vs 2 expected, exit 1 |
| `retain-marks` | Keep decomposed combining marks | Original leak regression returned `[]` vs 2 expected, exit 1 |
| `no-casefold` | Preserve case | Original leak regression returned `[]` vs 2 expected, exit 1 |
| `no-final-nfc` | Omit recomposition | Hangul case emitted `한글 a` vs `한글 a`, exit 1 |

Lint commands on `scripts/retrieval_eval/metrics.py tests/unit/test_retrieval_eval_metrics.py` were `$python -B -m ruff check --no-cache`, `$python -B -m ruff format --check --no-cache`, and `$python -B -m flake8`. Ruff printed `All checks passed!`, Ruff format printed `2 files already formatted`, and flake8 had empty output. Self-review checked both comparison operands, the existing positive-size guard, canonical and compatibility normalization, different base letters, stable return structure, profile impact, the callers and evidence binding. The CLI display assertion is the open review issue. Documentation integration remains with acceptance.

### Research evidence

| Question | Source and version | Read raw or summary | Finding | Class |
| --- | --- | --- | --- | --- |
| What does installed normalization do? | Project CPython 3.12.10 `unicodedata`, UCD 15.0.0, stage probe above | Raw output | NFC recomposes C to A. NFKD produces C. Dropping nonzero combining classes gives D, and casefold + NFC yields E/F. | experiment |
| Which Unicode operations define the fold and tokenizer? | Installed `unicodedata.normalize`, `unicodedata.combining`, `str.casefold`, `re.Pattern.findall` on CPython 3.12.10 and `metrics.py:23,141–157` | Raw output and source | Unicode decomposition, canonical combining class and default casefold produce the candidate output without language rules. The existing word regex returns the unchanged accented and uppercase tokens of the current fold. | experiment / source-verified |
| What protects the NFC behavior? | Worktree `concept_mentions.py:42–52,81–82`; `DECISIONS_INDEX.md:158,188` | Raw source and decisions | The helpers implement exact NFC. Decision 662 is for the reference-text leak measure, decision 631 keeps exact NFC text for quote binding. | source-verified / documented |
| What frozen evidence binds the metric? | Worktree `vl_embed_eval.py:71` and `test_vl_embed_eval.py:245` | Raw source | The VL evaluation scoring code scope includes `metrics.py`. The caller's stale-code refusal is already tested. | source-verified |

### Configuration audit

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Non-default override test and refusal test | Retained-literal class |
| --- | --- | --- | --- | --- | --- |
| Unicode equivalence for leak n-grams (`NFKD`, `NFC`, empty string as the character join separator) | N/A, decision 662 defines the metric | Unicode decomposition and combining properties, casefold, final NFC, existing word tokenizer | N/A | Vietnamese regression, Greek, Hangul/width and the aligned CLI assertion all passed. No configurable override. | protocol-bound |
| Existing n-gram size | CLI `--leak-ngram-words`; `EvaluationPlan.query_leak_ngram` (`vl_embed_plan.py:106`) | Positive integer CLI/schema and function check, rejects bool/zero at function | Explicit CLI arg or evaluation plan | C049 passed with plan size 11, both new tests passed at size 2, and the original metric test's size-zero refusal passed. | configurable |
| Greek, Hangul, width, label and gram-size fixtures, and two CLI expected rows | N/A | Fixed synthetic test data | N/A | The two new metric tests and the CLI follow-up passed | test-only |

## Handoff

- **Current status:** REVIEWING. The decision-662 implementation and the approved CLI alignment are verified and uncommitted.
- **What was already done:** Measured the root cause, implemented the fold, verified the stale digest refusal, killed four mutants, and passed the CLI and metric tests in the focused retest. The scratch tree is absent.
- **What the next agent must do:** Integrate the accepted change and route the measured production accent gap as its own product item.
- **What must not be repeated:** Preserve the original decision-662 regression and exact-NFC helpers. Keep the production item separate and avoid re-running unchanged checks without a new reason.

## Worker completion

- [x] Changes: Implemented the leak-only Unicode fold, added Greek and Hangul/width regression cases, and aligned the two CLI expectation rows. The change remains uncommitted.
- [x] Checks: The initial suite had 352 passes and 1 CLI display failure. The approved follow-up passed all 25 focused tests. Four mutants were killed, the stale metrics digest was refused, and all linters exited 0.
- [x] Cleanup: Removed 112,361 bytes of CLI follow-up scratch and verified `.tmp/fold662` was absent. Implementation and Step 0 previously removed 858,171 and 12,527,811 bytes, respectively.
- [x] Remaining: PM integration and the separate production guard task.
