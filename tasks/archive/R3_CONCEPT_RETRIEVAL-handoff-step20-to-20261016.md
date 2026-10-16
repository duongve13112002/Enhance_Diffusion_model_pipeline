# R3-CONCEPT-RETRIEVAL handoff, step 20 (archived verbatim 2026-10-16)

Source: `tasks/R3_CONCEPT_RETRIEVAL_TASK.md`; superseded by its `## Handoff`.

## Handoff (2026-10-15, 22:40; step 20)

- **Current status:**
  - The PM's step-20 order is complete through item 3 and the item-4 evidence. Item 5 is recorded and item 6 is due on 2026-10-16.
  - Section 5 is **not met** on the confirm side (best fused r@5 0.655), so `decide_concepts` is `not_run`.
  - Uncommitted on top of `e9f9fb95`: 12 modified files and 4 new (`acceptance.py`, its test, two example acceptance profiles). No git writes.
- **What was already done (step 20):**
  - Item 1: cue scope `phrase_v1`, with 23 measured-example tests and properties. Mutants round 5: 10/10.
  - Items 2-3:
    - acceptance profile `window_acceptance_v1` and `fit-floors`, with a fast weak-separation fit;
    - lexical input and weights ≥ 0, grid of 5 per embedder;
    - fitted `s20-{qwen3,gemma2}` profiles (all `not_useful`), committed as examples;
    - final `w20f-*` runs.
    Mutants round 6: 11/11.
  - Item 4: setting `self_retrieval_max_rank` (committed 1), with rank-3 evidence. Recommendation: keep rank 1.
  - Item 5: `Vinh_ha_long` is **blocked by the decision-349 reference long-side value** (queued in Phase A). No Haiku call this round: 0 calls, $0.
  - PM notices:
    - My stuck-looking mutant tree was slow, not hung (slow fit). I stopped it by PID tree, fixed the fit and reran.
    - No embedding ran on CPU after the notice. The step-20 window runs read cached vectors, and only the 13 card documents were embedded on CPU (100.5 s), before the notice.
    - One test run at a time.
    - PID 10820 was I/O-bound, not blocked (see the step 20 "Slow first run").
- **What the next agent must do:**
  - On 2026-10-16 (first turn), revert the ignored canonical profiles:
    - card day cap 40 (both card local profiles, including `r3-concept-cards-rank3.local.yaml`);
    - runtime 25/15;
    - `concept_card` off;
    - `allow_cloud` per PM.
  - PM decisions (the shortfall is proven above; no gate relaxed):
    1. Next lever for recall at a bounded false-accept rate. The raw window cosine does not separate (weak separation at both embedders), so candidates are the reranker stage on the GPU (`decide_concepts`, N059) or a different signal. The `en_descriptive` and `vi_paraphrase` slices carry most of the loss.
    2. The gate's skeleton-matching finding (step 20, item 1): a separate task.
    3. Packing the window vectors into one file per identity (I/O finding): a separate task.
    4. Review routing (high-risk: evidence binding of the acceptance profile).
  - The sealed set is for the PM only, after the thresholds are frozen.
  - Docs at acceptance: `docs/knowledge-platform.md`, `docs/retrieval.md`, the prompts README registry row. Add the new keys too (`--negation-scope`, `--lexical-input`, `--acceptance-profile`, `fit-floors`, `self_retrieval_max_rank`).
- **What must not be repeated:**
  - per-window production scoring (use `--production-check-every`);
  - the embeds (vectors cached by identity; `phrase_v1` window texts are cached for both embedders);
  - the grid and the fits (`w20-*`, `s20-*`);
  - the item-4 accept runs (`accepted/{r1,r3}-s20`);
  - paid calls.
  - Partial dirs `runs/retrieval-eval/index/{baseline-g1-gemma2,windows-g1-*}` are stopped-run evidence, not results.
- **Configuration audit (step 20):**

  | Setting | Where / committed value | Validated (missing / invalid refused) | Override test | Status |
  |---|---|---|---|---|
  | `negation_scope` (`clause` / `phrase_v1`) | `word_windows` argument; evaluator `--negation-scope` (required); proposal `phrase_v1` | missing: keyword-only, no default; argparse `required` with `choices` (code inspection) / invalid: `test_invalid_settings_are_refused` (`sentence`) | `clause` parity tests; `test_window_texts_follow_the_negation_scope_setting` | pass |
  | `lexical_input` (`windows` / `prompt_and_segments`) | evaluator `--lexical-input` (required); chosen `prompt_and_segments` | yes / yes | window_stage `lexical_texts` both values | pass |
  | `rrf_dense_weight`, `rrf_lexical_weight` (≥ 0, at least one > 0) | evaluator required; chosen 1.0 / 0.5; 0 allowed and reported (`lex-0`) | yes / yes (negative, NaN, both 0) | zero-weight fusion test | pass |
  | acceptance profile (`window_acceptance_v1`: per-stage floors bound to the query identity) | `--acceptance-profile` (required); `configs/evaluation/r3-window-acceptance-{qwen3,gemma2}.example.yaml` = fitted values | yes / yes (extra key, foreign identity, invalid floor) | per-stage floors test; example-profile test | pass |
  | `fit-floors` constants (gap 0.05, placement 0.6, FAR bound 0.05, confidence 0.95, min recall 0.5, 2,000 samples, seed 20261015, max SD 0.02) | all required CLI arguments, recorded in the profile's `fit` block (`fit.sh`) | yes / yes (fit-floors refusals) | property and boundary tests with non-default values | pass |
  | `concept_cards.self_retrieval_max_rank` (≥ 1) | card example profile 1; bound in the accepted-set manifest | yes / yes | rank 2/3/4 tests | pass |

- **Literal classification (step 20 changed path):**
  - Schema id `window_acceptance_v1`, procedure id `n059_step5_step7_v1`, `NEGATION_SCOPES` and the lexical-input values: `protocol-bound`.
  - Mirrored gate cue tables: `safety-bound` (decision 340; parity tests).
  - `-inf` fit score for a query nothing can accept: `protocol-bound` (a miss or a safe negative; NaN/+inf refused).
  - `lru_cache(maxsize=256)` on `_allowed_false_accepts`: `protocol-bound` (memo size only; results unchanged).
  - Fixture numbers in tests: `test-only`.
  - No `defect`.
- **`not_run`:**
  - `decide_concepts` (reranker; below reach);
  - GPU runs (none needed: cached vectors);
  - the sealed set (PM only);
  - `Vinh_ha_long` card (blocked, decision 349);
  - Windows/Ubuntu CI (no push);
  - the full suite (worktree rule).
- **Pre-existing failures (not this task):** 6 `test_claude_count_route.py` and 1 `test_sam_count_route.py` script tests; `test_vlm_diagnostic_config.py` on `r3-e2e-collector.example.yaml`.
- **Scratch kept:** `.tmp/r3-concept-retrieval/` small scripts, `*.out` logs and `probes/` (cited in 6a and step 11). Removed: mutant copies, `research/` and the canonical-root `.tmp/r3-concept-retrieval-embed`.
