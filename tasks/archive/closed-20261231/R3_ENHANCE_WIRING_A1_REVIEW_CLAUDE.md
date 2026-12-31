> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R3-ENHANCE-WIRING a1 review (Claude, Opus 5.5, effort high)

- **Reviewed:** `bdbddc3` against `432b11b`, worktree `r3-enhance-wiring`. Single pass, read-only on source.
- **Verdict: FAIL.** One P2 (F1) blocks. Everything else is P3 or a note.
- **Evidence class:** unit and mock_contract only. The probes use the author's labelled doubles (`GenHarness`, `trusted_ledger`). No live VLM, GPU or network.

## Findings

| ID | Sev | file:line | Bug class | Probe | Observed vs expected | Minimal fix | Status |
|---|---|---|---|---|---|---|---|
| F1 | P2 | `src/image_correction/prompt_enhancement.py:285-289` (`_ADDABLE_KINDS` :74-82) | Negation and quantity: additions are never checked against the original NEGATIVE or COUNT scope | Original `a red fox, no hat, twilight` (FOX_ITEMS). VLM candidate `... , a straw hat on its head` with a correctly classified ledger `+entity "a straw hat", +relation "on its head"`. Second probe: original `three apples, a bowl` (COUNT_ITEMS), candidate `three apples, a bowl, another apple` with `+entity "another apple"`. | **Observed:** both are accepted. Lineage shows `reason: ledger_additive_verified`, `verified: True`, and the generator receives text that makes the excluded hat appear, or more than three apples. **Expected** (brief: reject if the rewrite "negates an original requirement, or adds a count"; pre-mortem ATK-ENH-NEG-03 and NEG-02): `ledger_additive_mismatch`, falling back to the plain prompt. The handoff's residual covers only kind *misclassification*. Here the kinds are correct and the rule itself admits the contradiction. Final verification still judges the original ledger, so this is not a false pass. The wrong results are a sabotaged generation input and a false `verified: True` in the evidence. | Ledger-anchored and language-neutral, not a word denylist. If the original ledger has any NEGATIVE or COUNT requirement, refuse every added ENTITY (new reason, e.g. `entity_added_beside_negation_or_count`). Require every added ATTRIBUTE, RELATION or EVENT to `depends_on` only original ENTITY requirements that no original NEGATIVE or COUNT binds. Turn both probes into tracked tests and a Hypothesis property. | reproduced (`test_probe_additive_accepts_contradicting_additions[negated_entity_readded, counted_entity_extra_instance]`) |
| F2 | P3 | `prompt_enhancement.py:632` | Failure paths: the same callable is handled differently on different paths | `GenHarness(mode="caller_supplied").run(supplied=..., compose=<raises ValueError>)` | **Observed:** `ValueError` escapes `enhance()`, so the job fails. On the VLM path the same failure becomes an `invalid_output` fallback (`test_a_failing_composer_falls_back_to_the_plain_prompt`). **Expected:** a recorded plain-prompt fallback on both paths (ATK-ENH-FAIL-01 invariant). | Wrap `_record_composition` on the trusted-caller path and return `result("invalid_output")`. Add a test. | reproduced |
| F3 | P3 | `prompt_enhancement.py:628`, `:723-724` | Protocol: the composed budget is optional, and the lineage is tri-state (PM decision 4) | (a) Generation mode with references, `compose=None`. (b) `caller_or_vlm` trusted caller with `budget=None` and a roster-producing `compose`. | **Observed:** both are accepted with `composed_prompt_fits: None`, so the composed prompt is never measured. An orchestrator that drops the roster only on `is False` would send an oversized prompt. **Expected:** in generation mode the budget applies to the composed prompt (brief). | In generation mode, record `composed_prompt_fits: False` with `composed_prompt_refusal: composed_prompt_unmeasured` when `compose` or `budget` is missing (or require both). Document `fits is not True => drop roster` for GEN-PIPELINE. | reproduced |
| F4 | P3 | `prompt_enhancement.py:831-833` | Evidence binding: the lineage is set before its last fallible step | VLM path, ledger passes, `compose` raises | **Observed:** a fallback lineage with `enhancement_status: fallback`, `reason: invalid_output`, but `verified: True` and non-empty `added_details`. **Expected:** `verified: False` on every fallback. | Call `_record_composition` before setting `verified` and `added_details`, or reset them in `result()` when `prompt is None`. | reproduced |
| F5 | P3 | `reference_prompt_compiler.py:118-121` (used at `prompt_enhancement.py:792`) | Unicode, spelling and protocol: the index grammar covers only digit forms in English | `prompt_image_indexes` of `the first image`, `image two`, `the 2nd picture`, `ảnh 1`, `hình 2`, `图1`, `photo 1`, `pic 2`, `image-1`, `image_1` returns `()`. End to end, the VLM candidate `..., a collar as in the second picture` is accepted as `ledger_additive_verified`. | **Observed:** accepted, and the roster then adds `Picture 2 shows ...` beside it. **Expected** (PM decision 2, user prompts in Vietnamese): the candidate is refused. The implementation meets the pre-mortem invariant ("recognised conventions"), and the templates forbid mentioning the images, so this is P3. | Add an enhancer-only refusal: an index noun (the grammar's nouns plus `photo`, `pic`, `ảnh`, `hình`, `图`) next to an ordinal or number word. Alternatively widen the shared grammar to `[-_]` separators. Then add tracked tests. | reproduced (`test_probe_index_forms_not_recognised`, `test_probe_vlm_candidate_with_word_index_is_accepted`) |
| F6 | P3 (claim) | `tasks/R3_ENHANCE_WIRING_TASK.md:40` | Evidence scope list incomplete | Scope membership computed from the code (`scopes.py`). | **Observed:** the handoff omits three changed digests. (1) `image_generation.implementation_digest()`: its import closure includes all five touched modules. It gates `require_generation_evidence` for qualified generation and `flux2_operations`. (2) `qwen21_qualification.BASE_IMPLEMENTATION_FILES` and (3) `SERVICE_IMPLEMENTATION_FILES`: both contain `image_generation_client.py`. Listed and confirmed: qwen21 HTTP, flux2_private_http, gemini_reference_smoke, served micro-batch and capacity-one (images_edit_qualification reuses micro-batch), embedding_live (config), gemini_smoke (config), editor_concurrency and flux2_service_concurrency service lists. | The PM adds the three scopes to the requalification list. | reproduced |
| F7 | P3 (tests) | `tests/unit/test_generation_enhancement.py:301`, `:341`, `:589` | Test gaps (reviewer mutants survived) | M1, M2 and M3 below | No test distinguishes: a duplicate outside the sent window (M1); composition on the `preservation_proven` path (M2); a duplicated COUNT value (multiset versus set, M3). | Add one assertion each. | reproduced |
| F8 | P3 | `image_generation_client.py:253` versus `:319`; test `:766` | Protocol: admission is wider than execution | `make_client(GenHarness(mode="caller_or_vlm").enhancer)` then `client.generate("a red fox", enhanced_prompt=...)` | **Observed:** admission passes, then `enhance()` raises `ValueError("generator_family ...")` because the legacy client passes no family. ATK-ENH-PROT-01's wrong result (a raised `ValueError`) moves one step later. It is unreachable in production today, because `AsyncImageGenerationClient.from_resolved` never passes `generation=`. | Either keep the legacy client to the role modes (revert the admission line) or document that only GEN-PIPELINE uses `caller_or_vlm`. Extend the test through `generate()`. | reproduced |

### F1 sibling sweep (additive check, unit level)

| Attempt | Probe (candidate additions) | Result |
|---|---|---|
| drop | `dropped_global` (existing) | rejected `requirement_dropped` |
| change | `changed_entity` (existing) | rejected `requirement_changed` |
| negate (drop NEGATIVE, add affirmative) | `negation_inverted` (existing) | rejected `requirement_dropped` |
| negate (keep NEGATIVE, add affirmative entity) | `+entity "a straw hat"` | **accepted** (F1) |
| add count (COUNT kind) | `count_added` (existing) | rejected `count_changed` |
| add count (extra instance, ENTITY) | `+entity "another apple"` | **accepted** (F1) |
| count inside ENTITY | `+entity "three crows"` | accepted (misclassification residual, disclosed) |
| add negation (NEGATIVE kind) | `negation_added`, property test | rejected `negation_added` |
| negation inside ATTRIBUTE | `+attribute "without a tail"` | accepted (disclosed residual) |
| double negation | `+attribute "not hatless"` | accepted (same residual) |
| change binding | swapped raincoat and umbrella (existing) | rejected `binding_changed` |
| add identity | property test | rejected `identity_added` |
| script set | Cyrillic `і` (existing) | rejected `script_changed` |
| digits versus words in COUNT | `three apples` versus `3 apples` | rejected `count_changed` (conservative) |
| fullwidth digit in COUNT | `３ apples` versus `3 apples` | equal after NFKC (correct) |
| NFC versus NFD Vietnamese | existing | equal (correct) |

Correction keeps the strict check. `ledger_mismatch` only extracted its helpers, with identical semantics (compared with `432b11b`). `tests/unit/test_prompt_enhancement_modes.py` is unchanged (`git diff --quiet` passes) and green. The strict path in `_calls` is reached when `generation is None` or `ledger_check == "strict"`.

## Coverage

| Dimension | Result |
|---|---|
| Additive ledger check | F1 (P2). The rest of the sweep holds. |
| Correction strict check unchanged | clean |
| Modes and priority (`off`, `caller_supplied`, `vlm`, `caller_or_vlm`; caller wins; `caller_or_vlm` with and without a caller prompt) | clean. A caller prompt in `off` or `vlm` raises (`ValueError`), and the client refuses it with 400 first. |
| VLM failure, then plain prompt with the cause recorded | clean (`enhancer_failed`, `refused_*`, `timeout`, `invalid_output`). F2 is the exception on the trusted path. |
| References: real bytes, in order, bounded, hashes in the lineage | clean (`images == refs[:max]`; `reference_images[].sha256` and `order`; `references_omitted`). `InlineImageAttachment` checks sha256 against the bytes. |
| Index-token refusal (PM decision 2) | holds for every recognised form, on the candidate, the trusted caller prompt, the original prompt and labels. F5 covers forms the grammar does not recognise. |
| Composed budget (PM decision 4) | F3 and F4. Overflow with `compose` present behaves as the handoff states. |
| Configuration: validation, override, refusal; `max_reference_images` 4 in both profiles (PM decision 5) | clean. The fit rule copies the existing reference-audit rule (`config.py:6854-6871`): it is skipped when the context is unknown and uses the same `>=`. |
| Omit-when-off digest stability | clean (test asserts no `generation_pipeline` key in the dump; the block is still validated). |
| Hash scopes | F6 |
| Merge note (GEN-RETRIEVAL) | sound. `r3-gen-retrieval` defines `GenerationPipelineSettings(retrieval)` and `_omit_off_generation_pipeline` (retrieval off). The merged class has both sections and omits when both are off. Note: the new tests read profiles with `yaml.safe_load`, which silently keeps the last of two duplicate `generation_pipeline:` keys. The runtime loader (`config.py:375`) is strict, so a bad YAML merge fails at load, not in these tests. |
| Lifecycle and cleanup | clean (`entered == closed` asserted on success, timeout and error paths). |
| Security and secrets | clean. There is no secret handling in the delta. |
| Tests are real and the pre-mortem maps | Assertions are real and the meta-test pins the table. NEG-03 maps to the drop-only variant (see F1). PROT-01 covers only admission (F8). |
| Docs | Deferred by design (docs once, at acceptance). The task file matches the code except for F6. |

## Mutants (reviewer, copied tree, focused tests `test_generation_enhancement.py` and `test_prompt_enhancement_modes.py`, `-n 2`)

| ID | Mutation | Result |
|---|---|---|
| M1 | `_reference_refusal` checks duplicates over `sent` instead of `supplied` | survived (129 passed) |
| M2 | removes `_record_composition` on the `preservation_proven` path | survived (129 passed) |
| M3 | COUNT comparison uses `set(...)` instead of the Counter multiset | survived (129 passed) |

The author's 15 mutants were not replayed (`not_run`: sampled by reading; their targets are covered by the tests read above).

## Commands (all through `test_slot.py`; `ANTHROPIC_*` unset; `PYTHONNOUSERSITE=1`, `PYTHONDONTWRITEBYTECODE=1`, `-p no:cacheprovider`, basetemp under `.tmp/r3-enhance-review-opus/`)

- Import origin asserted: worktree `src` for the delta run; the copied tree for the probes and mutants.
- Delta: `pytest tests/unit/test_generation_enhancement.py tests/unit/test_prompt_enhancement_modes.py tests/unit/test_evidence_hash_scopes.py tests/unit/test_vlm_prompts.py -n 2`: **219 passed**.
- Probes (copied tree): `pytest tests/unit/test_review_probes_opus.py -n 2`: **23 passed** (each asserts the observed behaviour). The file is kept as `.tmp/r3-enhance-review-opus/test_review_probes_opus.py`.
- Scope membership: `.tmp/r3-enhance-review-opus/scopes.py` (imports the scope lists and `image_generation.implementation_files()`).
- Mutants: M1-M3 as above.

## not_run

- ruff and mypy: the PM already ran them (brief).
- The full suite: worktrees never run it.
- Other delta suites the author listed (image generation, wp12 profiles, b3 setup, auto-reference config and others): no delta beyond the two client lines, which F8 covers.
- The author's mutant replay (see above).
- Live VLM, GPU, network and provider calls (not allowed).
- Hypothesis `explore` profile: the probes target fixed contradictions.
- Raw-profile-byte digests: only `wp8` profiles hash file bytes, and they are not the edited profiles. This was not exhaustively traced.

## Notes

- `src/image_correction/__pycache__/__init__.cpython-312.pyc` (07:06) is in the worktree. This review ran with `-B` and `PYTHONDONTWRITEBYTECODE`, so the file was left untouched.
- PM confirmations still open, as the author asked: index-token strictness, IDENTITY not addable. Both are conservative and reversible; I agree with both.
