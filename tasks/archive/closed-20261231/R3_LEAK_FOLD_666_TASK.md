> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R3 production leak guard fold (decision 666)

Brief: `.tmp/pm-state/briefs/fold666.full.md` (PM copy). Branch `r3-leak-fold-662` after `23e0daa4` (decision 662).

## Brief header

- **Goal:** R-261 T7, decision 666. Extend the production reference-text guard to catch Unicode accent and normal-form variants while retaining every existing refusal.
- **Done check:** legacy refusals retained and measured, new variants refused, unrelated text still admitted, configured span boundary verified, 3–5 killed or explained mutants, literal and digest evidence checked, and clean targeted static checks.
- **Scope:** `src/image_correction/merged_reference_leak.py`, guard and two caller contract tests, this handoff and owned scratch. Record documentation updates at acceptance. Change inventory rows only if the measured scan identifies a row to bind.
- **Run limit:** about 15 Step 0 calls, about 40 implementation calls, stop past 60. Windows CPU only, no Git, network, GPU, model or provider calls.
- **Trivial:** no.

## Step 0

### Unknowns and failure modes

- A replacement fold can lose an existing refusal by shrinking the byte span, changing token spelling, or merging a previously distinct user/name exemption. The probe below reproduces the byte and exemption cases.
- Computing byte widths on raw text can make punctuation and decomposed marks inflate the configured minimum. Preserve a width calculated on each comparison stream. Test non-ASCII byte widths, not only code-point counts.
- The guard takes an `Iterable`, so separate passes over `shown` can discard the second check for a one-shot iterable. One loop must cover both comparisons. Keep each description paired with its own name and related user exemption.
- The existing opaque ASCII ID match and normalization rules for quote binding have separate contracts. Leave them on their current paths. Existing live evidence may bind the guard and must be identified by digest.

### Question for PM

1. **Plan approval:** use the same configured byte threshold after normalization in each comparison, and combine the current and added refusal predicates with OR? Proposed answer: yes. Keep the existing byte count and exemptions for the current predicate. The added predicate applies its own accent-folded exemptions. This preserves the measured old refusals and catches the newly folded copies.

### Root cause and measured behavior

`merged_reference_leak.py:38–57` applies NFKC and casefold, keeps `L*`, `N*`, and `M*`, then repeats normalization after dropping other categories. The comparison at `:104–120` can equate NFC/NFD and case, but it retains accent identity. The decision-662 probe recorded `mộtbátphởbònónghổi` vs `motbatphobodacbiet`. This Step 0 additionally called the current production guard using a Vietnamese copy long enough to test the existing 24-byte setting.

The Windows CPU probe ran via project `.venv` through the root `test_slot.py`. It asserted worktree `image_correction` origin and reported Python 3.12.10, Unicode data 15.0.0 and exit 0. Command, with `PYTHONPATH=<worktree>/src`, `PYTHONNOUSERSITE=1`, `PYTHONDONTWRITEBYTECODE=1`, worktree-local `TEMP`/`TMP`, and `ANTHROPIC_BASE_URL` unset:

```powershell
$root = 'D:/Project_github/Enhance_Diffusion_model_pipeline'
$worktree = "$root/.tmp/worktrees/r3-lmf-queue"
$python = "$root/.venv/Scripts/python.exe"
& $python -B "$root/tools/agent-workflow/test_slot.py" -- $python -B "$worktree/.tmp/fold666/measure.py"
```

The scratch probe ran `carries_reference_text` as the baseline and computed a separate trial predicate with NFKD, a nonzero combining-class filter, full casefold, NFC, and the existing category filter and `minimal_spans`. It applied the same trial fold to prompt, original, name, and description. `T` is refusal. These are prototype measurements. The worktree implementation has no runtime edits for 666 yet.

| Fixture | Minimum bytes | Description bytes, current / trial | Current / trial / union |
| --- | ---: | ---: | --- |
| Vietnamese exact | 24 | 57 / 38 | T / T / T |
| Vietnamese accent-dropped | 24 | 57 / 38 | F / T / T |
| Unrelated bicycle text | 24 | 57 / 38 | F / F / F |
| Greek NFC description and NFD exact copy | 16 | 16 / 16 | T / T / T |
| Greek NFC description and NFD accent variant | 16 | 16 / 16 | F / T / T |
| `café` description, `cafe` candidate | 4 | 5 / 4 | F / T / T |
| `café` description, `cafe` candidate | 5 | 5 / 4 | F / F / F |
| `café` description and candidate | 5 | 5 / 4 | T / F / T |
| `café` description and candidate, `cafe` original | 4 | 5 / 4 | T / F / T |
| `café` description and candidate, `cafe` name | 4 | 5 / 4 | T / F / T |
| `café` description, `cafe` candidate, `cafè` original | 4 | 5 / 4 | F / F / F |
| `café` description, `cafe` candidate, `cafè` name | 4 | 5 / 4 | F / F / F |

The Vietnamese description was `Phở bò là món súp bún thịt bò nổi tiếng của Hà Nội` and the folded candidate was `Pho bo la mon sup bun thit bo noi tieng cua Ha Noi`. Greek used `Ώρα Μαΐου` and NFD of `ωρα Μαίου`. Both Greek generated strings measured NFC false. The union retained 5/5 prior refusals and added 3 across the 12 examples. A trial-only replacement would lose 3 of the 5 prior refusals. The unrelated case and both trial exemption cases remained admitted.

### Span decision and plan

1. Keep the existing refusal predicate including the NFKC stream, its exemptions and opaque ID check. In the same per-concept loop, add a second description comparison using NFKD → remove nonzero canonical combining classes → `casefold` → NFC → existing letters/digits/marks filter. Reuse `minimal_spans` and the substring/exemption predicate, compute each candidate and original form once per call, and combine the two description comparisons with OR. `letters_only`, `minimal_spans`, `_normalized`, `_spaced` and `_id_carried` retain their existing contracts. No table, script choice or new configuration is needed.
2. **Measure spans after folding**, on the category-filtered comparison text in each predicate. The current path keeps measuring the same UTF-8 bytes. The added path measures bytes that can actually match across the two inputs. Raw combining marks, spacing and punctuation contribute zero to the added path's width after removal. Thus `café` and `cafe` match at 4 bytes in the new path, while an exact 5-byte `café` copy still refuses through the existing path at 5.
3. Track the Vietnamese accent-dropped copy (24 bytes), Greek canonical control and accent variant (16 UTF-8 bytes, 8 code points), unrelated pass case, and the 4/5-byte edge. Track both exemption collisions that formerly refused and both new-path exemption passes. Exercise multiple concepts with a one-shot `shown` iterator. Add a Hypothesis invariant checking the current description predicate implies refusal, using the unchanged legacy helpers as an oracle. Compare original and revised guards over the scratch fixture matrix and record old/new counts after approval. Exercise both caller entry points with labelled doubles and the new accent case, keeping the existing caller tests.
4. In one foreground root-limiter pytest command, run `tests/unit/test_merged_reference_leak.py`, `test_edit_rewrite_gate.py`, `test_merged_vlm_prompt_enhancer.py`, `test_merged_vlm_generation_wiring.py`, `test_src_no_literal_tables.py`, `test_config_key_effect.py`, `test_evidence_hash_scopes.py`, `test_json_depth.py`, and `test_requirement_pins.py`. For `config_profiles`, select the Git-free explicit profile case `test_config.py::test_qwen_inference_profiles_explicitly_select_effective_settings` plus the leak-span overrides already covered in both caller modules. The merged config test module calls Git at collection (`test_merged_vlm_config.py:56–66`), so use the guard/caller refusals and a `MergedVlmSettings` validation test with owned settings data to exercise invalid and missing values if needed. Changed-module importer coverage is the edit and generation caller suite. Use `-q -n 2 -p no:cacheprovider --basetemp <worktree>/.tmp/fold666/bt -o pythonpath=<worktree>/src` with that same `PYTHONPATH` and package origin assertion.
5. Mutate scratch copies only, targeting dropped legacy arm, retained combining marks, wrong byte stream or unit, bypassed original/name exemption, and one-sided folding (choose 3–5 based on the actual delta). Require a targeted assertion failure for each kill. Run Ruff, Ruff format, flake8 on changed files and mypy on `src/image_correction`. Inspect the final table keys and digest results, document acceptance once, and remove owned scratch. Leave the changes uncommitted.

### Caller inventory and production class sweep

| Guard or comparison | Callers and disposition |
| --- | --- |
| Production concept descriptions and IDs, `merged_reference_leak.py:89–121` | `MergedEditPlanner.rewrite` calls at `merged_vlm_edit.py:382–388`. `MergedGenerationPlan.leaks_reference_text` calls at `merged_vlm_generation.py:96–110`, through `candidate_prompt` at `:76–80`. Symbol search found only these two production calls to `carries_reference_text`. The two caller entry points use the same guard. Direct test caller `test_merged_reference_leak.py:44,181,264,287,310`. Caller paths exercised at `test_edit_rewrite_gate.py:408–488`, `test_merged_vlm_prompt_enhancer.py:430–517`, and `test_merged_vlm_generation_wiring.py:436–443,547–554`. |
| Knowledge/user quote binding, `concept_mentions.py:42–52,81–82`, `word_boundaries.py:6–28`, `prompt_segments.py:387–397,441–455,480–490`, `variant_selection.py:81–82` | NFC equivalence preserves accents and case by the quote-authority contract. This compares quoted model output with user text to prove a copy at a source span. The accent distinction is required by decision 631. The sweep found no independent production reference-description copy detector here. |
| Model-derived OCR expectation quote, `text_check.py:517–535`, `generation_pipeline.py:754`, `text_expectations.py:165,189` | `strict_key` at `text_check.py:100–103` uses NFC, preserving accents and case to bind user spelling. OCR comparison's separate lenient mode at `:110–126,365–377` folds composed letters. These checks concern exact lettering or image text, with their own semantics. |
| Model reply credential echoes, `route_a_credential_shape.py:74–105`, `route_a_reply_capture.py:95`, `gemini_vlm_provider.py:864`, `vlm_providers.py:407,445` | Already performs compatibility decomposition and drops Unicode mark categories when checking configured-key copies or supported token shapes. No equivalent accent gap in the folded credential detector. Checked source only. |
| Reference-label ambiguity, `prompt_enhancement.py:554–563` | Checks duplicates and protocol image-index tokens before a model call. It has no natural-language copy comparison. |
| Technical image leakage and visual R-261 T7, `technical_verifier.py:449–451,558–570`, `judging_report.py:732–742` | Measures pixels/support or aggregates visual judgment. Text normalization is outside their inputs. |

### Literal table rows and evidence digests

- Baseline `merged_reference_leak.py` SHA-256 `18fbc9f6a1352e09681f87b3685fc44761d21c4e019dd3542a24092d46d6c959`. The installed repository `literal_table_scan.scan_modules` returned **0 gate keys**, **0 reviewed rows**, and **4 informational keys** for the file. Those are the `L,N,M` set, two opaque ID regex entries and `__all__`. The candidate plans no key changes. Capture keys after editing and compare against those four. `test_src_no_literal_tables.py:55,88` checks both the live gate and stale rows. There is currently no reviewed row to rebind.
- Measured five top evidence scopes with this filename and zero base/service entries in `test_evidence_hash_scopes.BOUND_SCOPES`. The five are Gemini reference (`gemini_reference_smoke.py:236,1412`), FLUX HTTP (`flux2_private_http.py:329,840`), Qwen HTTP (`qwen21_qualification.py:447,2434,2524`), served Images Edit (`images_edit_served_evidence.py:356,987–994,1299`), and capacity-one Images Edit (`images_edit_served_evidence.py:583–586`, includes served's scope). Tests list all five at `test_evidence_hash_scopes.py:249–255`. Any previously qualified report bound to these old implementation bytes will become stale by design. Before the edit, record their old computed digests and check worktree-local report JSON for old bindings. Count actual affected artifact instances only from that search. Test the runtime drift/closure offline and leave historical live evidence intact. Live requalification is `not_run` under the brief.

### Research required before code

Confirm Unicode decomposition/combining behavior and byte widths, existing exemptions and caller settings, the literal inventory's actual keys, and the exact digest closures. The Step 0 source reads and measurements answer these below. Use decision 666 as supplied in the assignment and decision 662 from the local recall index.

### Configuration impact

The existing `MergedVlmSettings.reference_leak_min_span_bytes` is the sole operational value on this path (`config.py:11018,11053`, `StrictInt` and `ge=1`). Generation and edit pass it from the validated profile at `generation_pipeline_runtime.py:1726` and `requirement_runtime.py:487`. No schema, profile value or default changes. The root `configs/*.yaml` scan found 22 occurrences set to 24, including `configs/dev.yaml` and `configs/linux-h200.yaml`. The approved equivalence adds no user or deployment choice. Models, providers, endpoint, topology, dtype, resources, workers, geometry, inference, retries/deadlines, data paths, and lifecycle are outside this guard change.

## Steps

1. Snapshotted the original source, scanner keys, and five implementation digests before editing.
   The worktree `runs/` scan found zero JSON files and zero instances of those digests.
2. Implemented the accent-folded description check after the original predicate in the same `shown` loop.
   The original ID, description and exemption logic keeps its original normalization and byte measurement.
3. Added the tracked 12-case matrix, one-shot iterator, legacy implication property and schema refusals.
   Added Vietnamese accent-copy regressions at both production caller entry points using labelled doubles.
4. Ran the saved original and implemented guard side by side on the 12 tracked cases.
   The matrix kept all 5 legacy refusals, added 3, lost 0 and kept 4 admissions.
5. Passed Ruff, Ruff format and flake8 on the four changed Python files, and mypy on `src/image_correction`.
   Mypy reported `Success: no issues found in 482 source files`.
6. Submitted the foreground suite and five-mutant run through the shared limiter.
   Both were still waiting for the single slot at the tool-call limit. Stopped the two owned sessions and removed scratch.

### Implemented fixture and integrity evidence

The root-limiter probe ran `audit.py before` and `audit.py after` under the project `.venv`, with the worktree import assertion and local scratch. It copied the original guard bytes before implementation and loaded that snapshot as an independent module for the comparison. Both runs exited 0. All 12 result pairs matched the Step 0 current/union columns and the tracked expected results. The refused-set count moved **5 → 8**. The four informational scanner keys were identical, with zero reviewed rows and zero gate keys.

| Scope | Before SHA-256 | After SHA-256 |
| --- | --- | --- |
| Guard source | `18fbc9f6a1352e09681f87b3685fc44761d21c4e019dd3542a24092d46d6c959` | `ec5b8313e02319291f5cf286365eb5599fb35b71659be5ce4a250a9e6fdb9582` |
| Gemini reference | `72726e55a0061d6ef23ae4ad5dd0e6bc1f48695284828e0fcef96a873fbc15d2` | `2bc29791b29cf3ebb81c54a06ac0e142cad20dd7f829ba89c25b27a9418190ba` |
| FLUX HTTP | `f5d5f9b3bfbfbd56f6e7b7fe218cf1d71d70bc68fa3d610eb3b08d983f75a85f` | `1d7315d6b9c5977f3c51f8a17e206aff76ceab57fa67265c3ab98bee95e392fe` |
| Qwen HTTP | `2e64ac6ae3cefe854a1948e8a1d1fa102e32b2954e9feac4e399420bf95a9c0b` | `5f509d6f79f845fa091fc6691ed82fe87613ce05644fbc45d7748e75619f2faa` |
| Served | `e329f6250a2ec0587411e03989b18ede0541b840ff59af66b1c21e458be15186` | `211296e2ac09fb1f571f2660e328564f9f0fe8a6f4062082f7d859c3bf3e106f` |
| Capacity-one | `3be74590c69f3977c153681881fc792431151418adf7a72923c4f727ccf9f376` | `0b5161a5de3ad65eaddb60beed68a10433c1473c40075970e818e0cb49e0ec2c` |

The probe called the implementation hash functions for each scope. Reports elsewhere that bind the recorded old digests are stale by design. Worktree-local artifact matches were 0, as the scoped `runs/` JSON search found 0 files. Historical artifacts and expected profile scopes were preserved. Live requalification is outside the approved run scope.

### Queued foreground test command

```powershell
$root = 'D:/Project_github/Enhance_Diffusion_model_pipeline'
$worktree = "$root/.tmp/worktrees/r3-lmf-queue"
$python = "$root/.venv/Scripts/python.exe"
& $python -B "$root/tools/agent-workflow/test_slot.py" -- $python -B -X faulthandler -m pytest `
  -q -n 2 -p no:cacheprovider --tb=short --basetemp "$worktree/.tmp/fold666/bt" `
  -o "pythonpath=$worktree/src" --junitxml "$worktree/.tmp/fold666/suite.xml" `
  tests/unit/test_merged_reference_leak.py tests/unit/test_edit_rewrite_gate.py `
  tests/unit/test_merged_vlm_prompt_enhancer.py tests/unit/test_merged_vlm_generation_wiring.py `
  tests/unit/test_src_no_literal_tables.py `
  tests/unit/test_config.py::test_qwen_inference_profiles_explicitly_select_effective_settings `
  tests/unit/test_config_key_effect.py tests/unit/test_evidence_hash_scopes.py `
  tests/unit/test_json_depth.py tests/unit/test_requirement_pins.py
```

`PYTHONPATH` and pytest's `pythonpath` were both the worktree's `src`. `TEMP`, `TMP`, `HYPOTHESIS_STORAGE_DIRECTORY`, and basetemp were within `.tmp/fold666`. The selection avoided Git-backed collection. The limiter displayed `test_slot: waiting for one of 1 test slots`. It never launched pytest during this turn. The session exited after cancellation, with neither basetemp nor JUnit output created. All selected pytest cases are `not_run`.

### Mutants and static checks

The mutation runner also waited for the single slot. No mutant source file was created, and all five are `not_run`. The planned variants are remove the legacy description clause (`old-width-retained`), retain combining marks (`vietnamese-accent-dropped`), lower the folded span minimum by one (`below-folded-byte-edge`), remove the added original exemption (`new-original-exemption`), and remove the added name exemption (`new-name-exemption`). Each runs only its named case through the limiter on a scratch copy.

Static commands were `$python -B -m ruff check --no-cache`, `$python -B -m ruff format --check --no-cache`, and `$python -B -m flake8` on the guard and three changed test files. Mypy ran as `$python -B -m mypy --cache-dir "$worktree/.tmp/fold666/mypy" src/image_correction`. All four commands exited 0. Self-review checked old predicate preservation, byte boundaries, original/name exemptions, input and configuration validation, one-shot iteration, scope closure, and cleanup. Pytest evidence for the added caller and property tests is pending.

### Retest evidence

7. The project interpreter passed the worktree import-origin assertion after the limiter released a slot.
   The exact foreground command above ran once on Windows CPU with two workers. No runtime or test bytes changed in the retest.
8. Ran the five planned mutants sequentially through the root limiter, one named case each.
   Copied the XML counts below before scratch cleanup. The fifth mutant also waited for the shared slot and completed.

Foreground `suite.xml` reported `tests=482`, `failures=6`, `errors=0`, `skipped=0`, `time=318.794`, giving **476 passed, 6 failed**. Pytest exited 1 and reported one Starlette deprecation warning. All 12 guard matrix nodes, the one-shot iterator, the old-predicate implication property, the generation accent-copy regression, and both profile span override tests passed. The guard digest remained `ec5b8313e02319291f5cf286365eb5599fb35b71659be5ce4a250a9e6fdb9582`.

The mutation runner was invoked once per variant as `& $python -B "$root/tools/agent-workflow/test_slot.py" -- $python -B -X faulthandler "$worktree/.tmp/fold666/mutate.py" <variant>`. It asserted the scratch module origin and called pytest on the single node with `-n 0`, `-p no:cacheprovider`, an owned basetemp and per-mutant XML. Every mutant XML had `tests=1`, `failures=1`, `errors=0` and a failing guard assertion. The same node passed in foreground `suite.xml` in all five cases.

| Mutant | Result | Killing node |
| --- | --- | --- |
| Remove the legacy description comparison | Killed, exit 1 | `tests/unit/test_merged_reference_leak.py::test_accent_fold_preserves_refusals_and_adds_matches[old-width-retained]` |
| Keep combining marks | Killed, exit 1 | `tests/unit/test_merged_reference_leak.py::test_accent_fold_preserves_refusals_and_adds_matches[vietnamese-accent-dropped]` |
| Lower the folded minimum by one byte | Killed, exit 1 | `tests/unit/test_merged_reference_leak.py::test_accent_fold_preserves_refusals_and_adds_matches[below-folded-byte-edge]` |
| Remove the folded original exemption | Killed, exit 1 | `tests/unit/test_merged_reference_leak.py::test_accent_fold_preserves_refusals_and_adds_matches[new-original-exemption]` |
| Remove the folded name exemption | Killed, exit 1 | `tests/unit/test_merged_reference_leak.py::test_accent_fold_preserves_refusals_and_adds_matches[new-name-exemption]` |

### Retest failure classes and sibling cases

The following six assertions failed. The diagnostic probe ran under the root limiter on the worktree guard with owned synthetic inputs and caller doubles. Its first attempt missed pytest's `tests/unit` import path. Adding that path to the scratch probe allowed it to exit 0. The retest changed only this task file and scratch.

| Bug class | Failing tests and evidence | Siblings checked |
| --- | --- | --- |
| Required-key diagnostic level | `test_merged_reference_leak.py:241`, `test_profile_refuses_missing_or_invalid_leak_span[None]`. The schema refused the missing field. The model-level `before` validator at `config.py:11065–11073` emits `merged_vlm must declare every setting explicitly`, and the test expects the field name. | The zero, float, string and bool cases passed and reached field-level validation. |
| Fixture changes a distinct base letter | `test_edit_rewrite_gate.py:427`, `test_edit_rewrite_refuses_an_accent_dropped_reference_copy`. The probe measured U+0111 (`đ`) with an empty Unicode decomposition. Changing it to `d` leaves a longest contiguous match of **18 bytes**, below the configured **24**, so the guard admitted the text to the ledger check and the test observed `candidate_ledger_structured_incomplete`. | Keeping `đ` in the same probe yielded **31 matching bytes** and the guard refused it. The Vietnamese and Greek matrix cases, generation accent-copy case, exact description edit leak and unspaced script edit leak passed. |
| Unsafe envelope stops before rewrite evidence | `test_edit_rewrite_gate.py:279`, `test_a_refused_rewrite_leaves_the_bundle_bytes_as_they_were`, and `:353`, `test_a_tag_block_reply_never_becomes_a_prompt_at_all`. The U+E0041 candidate produced `needs_review`, bundle absent, rewrite evidence absent. The assertions expect an existing bundle or explicit `not_produced` rewrite evidence. | The other two inputs from the bundle loop, `entity:dog` and `a bold red cat on a throne`, both produced `awaiting_review`, bundle present and a `not_admitted` rewrite. The zero-width, bidi, tag and image-index refusal test passed its six cases. |
| Tag-format structured ledger and raw identity | `test_edit_rewrite_gate.py:367`, `test_a_rewrite_that_is_not_equivalent_to_the_ledger_is_refused_with_its_closed_reason`, and `:704`, `test_property_a_reply_is_bound_only_when_it_is_safe_unindexed_and_equivalent`. `entity:dog` and `  entity:cat\t` both built `needs_review` candidate ledgers. Both differ from the raw original, and `prompt_enhancement.py:600–616` checks raw equality before requiring `COMPLETE`; both returned `candidate_ledger_structured_incomplete`. The tests expect a requirement mismatch and `bound`, respectively. | The exact-original binding test passed. The manually probed whitespace case reproduced the property failure, and the prose rewrite also returned structured incomplete. |

### Post-merge fix and verification

9. Changed the missing-key test to assert the model-level diagnostic and verify the reported input lacks the span key.
   Preserved field-level matching for the four invalid values. The edit fixture now keeps U+0111, with one strict xfail for replacing it with `d`.
10. Ran the recorded foreground selection once against the merged checkout after asserting import origin.
    JUnit and pytest agreed on 483 passes, zero failures and one expected failure. All four C09 nodes passed.

The PM reported the C09 merge as `fd3da621` in this worktree. The fix round changed two test files and this report. The production guard digest remained `ec5b8313e02319291f5cf286365eb5599fb35b71659be5ce4a250a9e6fdb9582`.

- `test_merged_reference_leak.py:234–246` validates the missing key via `merged_vlm must declare every setting explicitly` and checks absence in Pydantic's recorded input. The `[None]`, `[0]`, `[24.0]`, `[24]` (string) and `[True]` cases all passed.
- `test_edit_rewrite_gate.py:431–456` verifies refusal for the accent-dropped copy that keeps `đ`. The probe measured 31 contiguous folded bytes and refusal. The `stroke-letter-replaced` case measured 18 bytes, below 24, and is the sole strict xfail. Its reason records no Unicode decomposition for U+0111, S27's restriction on per-language maps, and a model-based check as an open option.

**Class sweep.** The `sweep.py` probe parsed string literals in all three 666 test files and ran each non-ASCII Latin character through the worktree fold. Only U+0111 remained in the reported fixtures. `test_merged_reference_leak.py:261` includes it in the property alphabet and exercises copying or case/normal-form variants of the same base letter. That case stays valid. `test_edit_rewrite_gate.py:434,450` are the corrected edit fixture and its description. The ASCII replacement is recorded at `:436` as the strict xfail. `test_merged_vlm_prompt_enhancer.py:440–449` uses decomposable accents and the scan found zero unmapped Latin characters. No additional fixture assumes a fold the algorithm cannot provide.

**Results.** The one invocation reused the exact recorded foreground selection and flags with `.tmp/fold666b/bt` and `.tmp/fold666b/suite.xml`. `TEMP`, `TMP` and `HYPOTHESIS_STORAGE_DIRECTORY` were under `.tmp/fold666b`; both Python source paths stayed at the worktree `src`. The exit code was 0. `suite.xml` recorded `tests=484`, `failures=0`, `errors=0`, `skipped=1` and `time=312.915`. The skipped item is typed `pytest.xfail`. Pytest printed `483 passed, 1 xfailed, 1 warning in 312.92s`; the warning was the Starlette deprecation recorded in the first retest.

| C09 node in `test_edit_rewrite_gate.py` | Result |
| --- | --- |
| `test_a_refused_rewrite_leaves_the_bundle_bytes_as_they_were` | Passed |
| `test_a_tag_block_reply_never_becomes_a_prompt_at_all` | Passed |
| `test_a_rewrite_that_is_not_equivalent_to_the_ledger_is_refused_with_its_closed_reason` | Passed |
| `test_property_a_reply_is_bound_only_when_it_is_safe_unindexed_and_equivalent` | Passed |

Static checks on the two changed test files were `$python -B -m ruff check --no-cache`, `$python -B -m ruff format --check --no-cache` and `$python -B -m flake8`. All exited 0. Ruff printed `All checks passed!`, Ruff format printed `2 files already formatted`, and flake8 had empty output. The host hook refused a compound PowerShell XML read, so a project-Python scratch reader checked the existing XML without re-running tests. Mutants and mypy were `not_run` for this test-only round. The earlier five mutation kills and mypy remain recorded above.

## Completion report

- **Work completed:** Added the Unicode comparison in `merged_reference_leak.py:60,99–136`. Added guard, profile and property tests in `test_merged_reference_leak.py`, plus caller regressions in `test_edit_rewrite_gate.py:419` and `test_merged_vlm_prompt_enhancer.py:440`.
- **Result and evidence:** Actual CPU differential kept 5/5 old refusals, added 3 and lost 0 in 12 cases. All five mutants were killed. The initial retest had 476 passes and 6 failures. The post-merge suite had 483 passes, zero failures, and one strict xfail. Implementation static evidence and the two-file fix-round checks are recorded above.
- **Important changes and reasons:** The local additive refusal preserves both the old byte threshold and old exemption checks. Both comparison paths use the same configured minimum, each on its own folded stream.
- **Problems, risks and remaining work:** The six failures have no unexpected counterparts in the post-merge run. The distinct-base copy remains tracked as an xfail. The two test changes are uncommitted. Git-backed collection and live requalification are outside the brief.

### Research evidence

| Question | Source and version | Read raw or summary | Finding | Class |
| --- | --- | --- | --- | --- |
| What do Unicode folding and UTF-8 length do at this boundary? | CPython 3.12.10, UCD 15.0.0, scratch probe above | Raw | NFKD, `combining`, `casefold`, NFC and the existing category filter make the `café` fixture 4 comparison bytes vs 5 in the current path. Greek measures 16 bytes in both forms. | experiment |
| Why is additive refusal needed? | Baseline `merged_reference_leak.py:38–121` and measured fixture matrix | Raw | A replacement loses one legacy-width refusal and two legacy exemption-collision refusals. Boolean union retains the full existing predicate. | source-verified / experiment |
| What governs Unicode and quote behavior? | Assignment decision 666, `DECISIONS_INDEX.md:158,188`, CPython probe | Raw | Decision 666 adds accent and normal-form handling to production. Decision 662 uses that Unicode operation sequence in offline measurement. Decision 631 keeps exact NFC quote binding. | documented |
| What evidence pins the file? | Baseline SHA above, repository `literal_table_scan.py:234–275,467–468` and imported evidence scope lists | Raw | Zero reviewed rows, four informational keys, five top hash scopes, zero base list entries. | source-verified / experiment |

### Configuration audit

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Non-default override test and refusal test | Retained-literal class |
| --- | --- | --- | --- | --- | --- |
| Minimum UTF-8 byte span | `merged_vlm.reference_leak_min_span_bytes` | `MergedVlmSettings`, required `StrictInt`, `ge=1`; guard validates exact `int` and positivity | `configs/dev.yaml`, `configs/linux-h200.yaml` | Both caller profile overrides, guard invalid-size test and 4/5-byte edge passed. All five missing/invalid schema tests passed with their respective diagnostics. | configurable |
| Added Unicode comparison | N/A, decision 666 | Unicode normalization names `NFKD` and `NFC`, combining-class truth test and empty join separator implement the equivalence. | N/A | Both Vietnamese and Greek variants, unrelated case, exemptions, and both supported caller regressions passed. The distinct-base copy is the measured strict xfail. | protocol-bound |
| Existing refusal reason and letter/digit/mark filter, retained in the additive check | N/A, R-261 | Reuse the established reason and category set, with legacy refusal preserved by OR. | N/A | Measured five prior refusals retained. Formal monotonicity, iterator and both caller tests passed. | safety-bound |
| Matrix thresholds, Unicode fixtures, exception collisions and caller prompts | N/A | Fixed inputs in tracked tests | N/A | 12 passing matrix cases and the positive edit fixture. The stroke-letter replacement is the one strict xfail. | test-only |

## Handoff

- **Current status:** REVIEWING. The post-merge fix is verified and uncommitted. 483 tests passed and one strict xfail tracks the distinct-base limitation.
- **What was already done:** Corrected the two test fixtures, reran the recorded suite once and confirmed all four C09 nodes passed. The guard digest is unchanged.
- **What the next agent must do:** Integrate the verified test changes. Track any model-based leak check under its own decision.
- **What must not be repeated:** Avoid an accent-only replacement, a raw-byte threshold, a second pass over `shown`, and changes to quote binding or the independent guards.

## Worker completion

- [x] Changes: Corrected the two test fixtures and added one strict xfail. The guard bytes are unchanged. The test changes remain uncommitted.
- [x] Checks: Foreground JUnit had 483 passed, 0 failed, 0 errors and 1 xfailed. All four C09 nodes and lint checks passed.
- [x] Cleanup: Copied the post-merge JUnit counts before removing 535 files and 142 directories totaling 764,820 bytes. Verified `.tmp/fold666b` absent and all fix-round sessions exited.
- [x] Remaining: PM integration and any separate model-based leak-check decision.
