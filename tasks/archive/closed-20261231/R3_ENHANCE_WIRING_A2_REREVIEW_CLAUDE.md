> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R3-ENHANCE-WIRING a2 delta re-review (Claude, Opus 5.5, effort high), round 2 of 2

- **Reviewed:** `39f3112` against `aa3cd8a` (`git diff aa3cd8a 39f3112`), worktree `r3-enhance-wiring`. Read-only on source. Single-pass rule 5: each a1 finding fixed as a class, and no regression in the changed lines.
- **Verdict: PASS.** No P0-P2 remains. F1 is fixed as decision 234 states it. F2, F3, F4, F6, F7, F8 and FIND-ENH-01/02 are fixed. There are three new P3 findings, all in the a2 changes to F5 (two are about how complete the index grammar is, one is a test gap). There is also one P3 about how the residual is disclosed (R4). None of them blocks.
- **Evidence class:** unit and mock_contract only. Labelled doubles (`GenHarness`, `trusted_ledger`, `rebound`); no live VLM, GPU or network.

## Findings

| ID | Sev | file:line | Bug class | Probe | Observed vs expected | Minimal fix | Status |
|---|---|---|---|---|---|---|---|
| R1 | P3 | `src/image_correction/prompt_enhancement.py:122`, `:142-163` | Unicode and spelling (F5 class not closed): the index grammar misses common forms | `enhancer_image_indexes` of: `ảnh thứ nhất`, `hình thứ tư` (the Vietnamese ordinals for 1 and 4 are `nhất` and `tư`, not the cardinals `một` and `bốn` in `_VI_CARDINALS`); `ảnh số 2` ("image number 2"); `ảnh đầu tiên` ("first image"); `图一` and `照片二` (CJK numerals after the noun, while the pattern at `:157` takes digits only); `image number 2`; `image (2)`; `the image numbered 3` | **Observed:** `()` for all nine (`test_f5_index_phrasing_still_missed`), so such a candidate passes on to the ledger check. **Expected:** refused like `ảnh thứ hai`, `图1` and `image two`. Fail-open, but the templates forbid any mention of an image, and the roster names the images itself, so this is the same severity as a1 F5. | Add `nhất`→1 and `tư`→4 to the Vietnamese ordinal vocabulary, and `đầu tiên`→1. Allow an optional `số`, `number`, `numbered` or `(` between noun and number. Let the CJK noun-then-number pattern take `[一二…十两兩]`. Add these forms to `COMPILER_BLIND_PHRASES`. | reproduced |
| R2 | P3 | `prompt_enhancement.py:142-163`, used on the original prompt at `:817-822` | Fail-closed false refusal: ordinary prose is read as an index | `image_index_refusal(text, 0, subject="original_prompt")` on `Picture two dogs playing in the snow` (the verb "picture"), `ảnh 2 con mèo trên ghế` (Vietnamese "photo of 2 cats"), `hình 3 quả táo đỏ`, `写真3枚、桜`, `a child's first photo at the beach` | **Observed:** `original_prompt_image_index_unbound` for each one. Enhancement is skipped and the plain prompt is generated. A Vietnamese prompt that states a count as "ảnh/hình + number + classifier" always loses enhancement. **Expected:** enhancement for ordinary prompts. The requested words are *not* refused: `photorealistic`, `picture-perfect`, `imagery of 3 suns`, `a picnic for one`, `ảnh 4K`, `photo 1980s style` (`test_f5_ordinary_words_not_index`). | Either accept and record it, by extending pending decision 2 to name the Vietnamese count phrasing and the verb "picture", or do not count as an index any noun-number match followed by a Vietnamese or CJK classifier (`con`, `quả`, `cái`, `chiếc`, `枚`, `只`, `个`). | reproduced |
| R3 | P3 | `prompt_enhancement.py:176`; `tests/unit/test_generation_enhancement.py:1379-1411` | Test gap (a reviewer mutant survived) | Mutant M2 removes `.casefold()` from `enhancer_image_indexes` | **Observed:** M2 **survived**: 195 passed in `test_generation_enhancement.py` and `test_prompt_enhancement_modes.py`. The only capitalised phrase in the tracked table, `Reference #3`, is caught by the compiler grammar anyway. So `Image two`, `The First Picture` and `ẢNH 1` regress silently. My probes `ẢNH 1` and `Picture two ...` kill it. | Add `Image two`, `The First Picture` and `ẢNH 1` to `COMPILER_BLIND_PHRASES`. | reproduced |
| R4 | P3 (claim and residual) | `tasks/R3_ENHANCE_WIRING_TASK.md:141`; rule at `prompt_enhancement.py:404-445` | Negation and quantity, kind misclassification: the disclosed residual is narrower than what is observed | With an original that has a NEGATIVE or COUNT, additions that the extractor files as a non-ENTITY kind: unbound ATTRIBUTE `wearing a straw hat` beside `no hat`; GLOBAL `a hat on the grass` beside `no hat`; GLOBAL `a fourth apple nearby` beside `three apples`; unbound ATTRIBUTE `not hatless`; an original ledger that files `a pair of boots` as ATTRIBUTE, so `+entity "a third boot"` is allowed | **Observed:** `ledger_additive_mismatch` returns `None` for all five (`test_f1_residual_kind_dependent_accepts`). The handoff discloses only "a negation word inside an unbound ATTRIBUTE" and "a count filed as ENTITY". Each case needs the extractor to break the planner contract ("Separate objects, properties and counts", `prompts/vlm/requirement-planner.md:5`), and no ledger-anchored rule can see that. The stricter variant in pending decision 1 would close only the unbound form. End to end this is not a false pass: verification judges the original ledger (NEGATIVE `no hat`, COUNT `three apples`). | Record these five forms as the residual of decision 234 (PM). Optionally ask the user whether GLOBAL and unbound additions should also be refused in a negation or count scope. | reproduced |

Notes (not findings):
- When the original contains a double negation, binding to the doubly negated entity is refused even though that entity is present (`not without a rug` plus attribute `woven`→`rug` gives `addition_bound_to_negated_entity`). This is conservative and fail-closed.
- `the image on the left` and other positional phrases are not index tokens. The templates forbid them; this is out of the F5 scope.

## F1 probes (decision 234)

| Probe | Result |
|---|---|
| a1 probe 1: `a red fox, no hat, twilight` plus `+entity "a straw hat"`, `+relation "on its head"` (end to end) | `entity_added_in_negation_scope`, plain prompt, `verified: False`, `added_details: []` |
| a1 probe 2: `three apples, a bowl` plus `+entity "another apple"` (end to end) | `entity_added_beside_count`, same lineage |
| double negation in the original (`not without a rug`) plus an entity | `entity_added_in_negation_scope` |
| double negation in the original, attribute bound to `rug` | `addition_bound_to_negated_entity` (conservative) |
| double negation as an added NEGATIVE (author) / inside an unbound ATTRIBUTE | `negation_added` / accepted (R4) |
| negation word inside an ATTRIBUTE (`without a tail`, unbound) | accepted (disclosed residual, R4) |
| count as a word: `two cats, a sofa` plus `a kitten`; `2 cats` instead of `two cats` | `entity_added_beside_count`; `count_changed` (conservative) |
| `a pair of boots` (COUNT) plus `a third boot`; attribute `muddy` bound to `boots` | `entity_added_beside_count`; accepted (count unchanged, allowed by the rule) |
| `several birds` plus `one more bird`; plus COUNT `two crows` | `entity_added_beside_count`; `count_changed` |
| Vietnamese `không có mũ` plus `+entity "mũ rơm"`; attribute `rơm` bound to `mũ` | `entity_added_in_negation_scope`; `addition_bound_to_negated_entity` (unbound: accepted) |
| plural or synonym of the negated entity (`clutters`, `a mess`) | `entity_added_in_negation_scope` (language-neutral: any entity) |
| a pair that the original ledger does not file as COUNT | accepted (R4, original misclassification) |

The rule matches decision 234 as written: no ENTITY when the original has any NEGATIVE or COUNT, bound additions never on a negated entity (compared by normalized value), and an equal COUNT multiset. `added` is a Counter difference, so a duplicated copy of an original entity counts as added and is refused in scope. A changed binding of an existing value is still `binding_changed`.

## Coverage

| Dimension | Result |
|---|---|
| F1 scope rule (decision 234) | fixed; siblings above; R4 residual wording |
| F2 trusted-path composer failure | fixed: `ValueError` gives `invalid_output`, `RuntimeError` gives `enhancer_failed`; `verified: False`, `composed_prompt_fits: None` |
| F3 unmeasured composed prompt | fixed on the VLM path (`compose=None`) and the trusted path (`budget=None`): `fits: False`, `composed_prompt_unmeasured`. Legacy lineage is unchanged (`_generation is None` returns early) |
| F4 lineage before the last fallible step | fixed: the composer runs before `verified` and `added_details`, and `result()` resets `verified`, `added_details` and `composed_*` and pops `composed_prompt_refusal` and `roster_over_budget`. `candidate_ledger_sha256` is kept, which is correct. An accepted overflow keeps `roster_over_budget: True` (no over-reset) |
| F5 index grammar | the round-1 probe (`the second picture`) is now `candidate_contains_image_index`, with tokens `[2]`. NFKC, Cf removal and NFD work. R1 (misses), R2 (false refusals), R3 (test gap) |
| F6 hash scopes | recomputed from code (`scopes.py`): BASE, SERVICE and the `image_generation` closure are now listed; every row matches |
| F7 surviving a1 mutants | the tests named for M1-M3 exist; the author killed A6-A8; not replayed |
| F8 admission versus execution | fixed: `generation_pipeline` is refused at admission with 503 before any send, whether or not a caller prompt is given (`sent == []`). The `caller_or_vlm` admission is reverted. `from_resolved` passes no `generation`, so production enhancers are unaffected |
| FIND-ENH-01/02 | fixed (enum comparison; `_value(binding_evidence)` is equivalent for the two-value Literal) |
| Regression in changed lines | none found; delta suites green |
| Security and secrets | no secret handling in the delta |
| Lifecycle | unchanged; the existing lease `entered == closed` tests pass |
| Configuration audit | no setting changed; new literals are classified (safety-bound and protocol-bound), which I agree with |

## Mutants (reviewer; copied tree of src, tests, prompts, configs, contracts and pyproject; focused tests `test_generation_enhancement.py` and `test_prompt_enhancement_modes.py`, `-n 2 -x`)

| ID | Mutation | Result |
|---|---|---|
| M1 | `addition_bound_to_negated_entity` branch replaced by `pass` (not mutated by the author) | killed |
| M2 | `.casefold()` removed from `enhancer_image_indexes` | **survived** (R3) |
| M3 | `_record_composition` treats only `compose is None` as unmeasured | killed |

## Commands (all through `test_slot.py`; `ANTHROPIC_*` unset; `PYTHONNOUSERSITE=1`, `PYTHONDONTWRITEBYTECODE=1`, `-B`, `-p no:cacheprovider`, basetemp under `.tmp/enh-rereview/`)

- Delta (`PYTHONPATH=<worktree>/src`): `pytest tests/unit/test_generation_enhancement.py test_prompt_enhancement_modes.py test_evidence_hash_scopes.py test_image_generation.py test_image_generation_fix_round.py test_image_generation_followup.py test_vlm_selection.py test_flux2_generation.py -n 2`: **846 passed**.
- Probes (`PYTHONPATH=<worktree>/src;<worktree>;<worktree>/tests/unit`): `.tmp/enh-rereview/probes/test_rereview_probes_opus.py -n 2`: **55 passed**. Each probe asserts the observed behaviour. The file is kept for the PM.
- Scope membership: `.tmp/r3-enhance-review-opus/scopes.py`, with the import origin in the worktree `src`.
- Mutants: M1-M3 as above. The source was restored and checked with `cmp` after each mutant, and the copied tree was deleted afterwards.

## not_run

- ruff and mypy (brief: not rerun).
- The full suite (worktrees never run it); other suites the author listed (config, profiles, compiler and others): their changed lines are unchanged since a1, or they import only unchanged code.
- Replay of the author's mutants A1-A8 (sampled by reading; the tests exist).
- Hypothesis `explore` profile (the probes are fixed forms).
- Live VLM, GPU, network and provider calls (not allowed); Linux.
