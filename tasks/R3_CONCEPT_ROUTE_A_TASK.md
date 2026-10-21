# R3-CONCEPT-ROUTE-A: recall-only cosine pool + restoration + VLM concept selection (R-261, R-225; decisions 434, 435, 365, 386)

Worktree `.tmp/worktrees/r3-cosine-calib`, branch `r3-cosine-calib-20261021`. Implementer: Sonnet 5.5. Measurement spike (workflow 377 B). Nothing committed. Builds on `tasks/R3_COSINE_CALIB_TASK.md` (B1: no cosine threshold works).

## Current status

**Done: all phases ran. Verdict against the pre-registered bar: FAIL** (46 of 86 negatives got a pick, bar is 0; core recall 55/63 = 87.3% passes its 70% bar). Tuning-set result only; a held-out set is required. Nothing committed; no paid call; no process left running; GPU 0 MiB. Results are in "6. Results" below; the open decision for the PM is in "7. Reading and next step".

## Steps (after approval; two lines each)

1. Text-only call check: `QwenClient._build_inline_messages` builds `[system, user=[text]]` with zero images (`qwen_client.py:1256-1287`), so the client layer accepts a text-only turn; the llama-server side is verified only by the live `smoke` run. Window prompts: `plan.json` of each arm holds `plan.cases[].prompt` (`runs/r3-gpu4/20261017-w4/arms/*-gen/plan.json`); `job.json` holds only the request hash.
2. Added `scripts/retrieval_eval/concept_route.py` (pure logic: concept texts, max-sim ranking, pool rule, selection prompt/schema/strict parser, scoring, pool report, pre-registration binding) and `concept_route_cli.py` (commands `concept-texts`, `freeze-window-prompts`, `restore`, `embed`, `pool`, `smoke`, `preregister`, `select`, `report`; every number a required argument). Local VLM profile (ignored): `configs/evaluation/r3-concept-route-a-vlm.local.yaml` (copy of the s6 VLM profile + `vlm.roles.concept_cards`, loopback port 18081, `max_output_tokens: 512`, own lease dir); CPU probe: loads, descriptor `qwen-requirement-planner / qwen35-2b / UD-Q2_K_XL`.
3. Froze `evaluation-data/r3-concept-route-a/concept-texts-v1.csv` (27 concepts: 16 Vietnamese with a first-sentence short description cut at 300 characters at a word boundary, 11 English alias-only with the label as the only vector; derived, rule in the `derived_from` column). sha256 `49465364e3ba4750500f39f4d587300ca48694ccb4975fa3c967b495fd96558b`. 
4. Froze `context-queries-v1.csv` (18 queries: 10 `ctx_pos`, 5 `ctx_none`, 3 `ctx_open`; sha256 `dabecc7f476aa79517d3adf6af5a953db72b67f820cd49c2ef6bb6e6d9738bcd`) and `window-prompts-v1.csv` (13 prompts from the window `plan.json`; sha256 `b376caca36fcc76c9435f73e83b365b6da0e3077b6f33325ab3bf5c86be86f8a`) before any run.
5. Tests, ruff, mypy, 10 mutants (section 5). **Profile finding:** the standalone VLM service profile I first wrote cannot be used by the client path (`role_settings` re-validates the dumped settings as a `vlm` service profile and refuses the default `execution` section: `vlm service profile declares unrelated sections: ['execution']`), and no existing runtime profile maps `vlm.roles.concept_cards` (it is `None` in all of them). I added a required `--vlm-stage` argument (bound into the pre-registration inputs) and ran stage `planner` on the existing runtime profile `configs/evaluation/r3-gen-8gb-w4-qwen.local.yaml`. `config.py:1489` already treats `concept_cards` like `planner`, so the model and settings are the same: Qwen3.5-2B UD-Q2_K_XL, revision `f6d5376b…`, thinking off, temperature 0, context 28672, max output 8192, 2 server slots, port 8080. The file `configs/evaluation/r3-concept-route-a-vlm.local.yaml` from step 2 is therefore **unused** (ignored, canonical `configs/`; I may not delete outside `.tmp/`, the PM can).
6. GPU phases in the order restorer, embedder, VLM; each ended at 0 MiB with no listener. Pre-registration written before any E3 call (section 6). `smoke` showed llama-server accepts a text-only turn (open risk 3 closed: no adapter needed).

## Research evidence (answers from source)

| Question | Answer | Source | Label |
|---|---|---|---|
| Can step 2 reuse `GENERATION_REFERENCE_VERIFY_V01`? | **No.** It judges retrieved reference **images** against the request, after retrieval: the payload is `request_text`, `requirements` and an `images` list with the keywords each image was retrieved for; every call attaches the image bytes; a bundle without references returns `not_applicable`. Its verdicts (`keep`, `drop_conflict`, `drop_off_concept`, `unknown`) are per image. It cannot choose among text-only candidate concepts. | `generation_reference_verification.py:60-76, 81, 194-246, 397-433, 473-486`; mode/stage/limits `config.py:7756-7786` | code inspection |
| Reuse the merged VLM call? | **No, not as is.** It returns `wanted/excluded/unclear` per concept bound by the caller (`ConceptBinding`) to planner requirements or frozen-bundle records, so it judges concepts the pipeline already holds. A pool of text-only store candidates has no binding. Depth of the merged payload was read only at head level (assumption: no free "pick one of these candidates" slot). | `merged_vlm_contract.py:56-59`; `merged_vlm_references.py:1-14, 75-80` | code inspection, partial |
| Reusable pieces | Client call `QwenClient.request_inline_completion(system_text, user_text, images, owner_run_id, stage, response_schema, timeout_seconds)`; the client only caps images at 66, so zero images passes this layer (`qwen_client.py:900-923, 1199-1201`); whether `_build_inline_messages` and llama-server accept a text-only user turn is **unverified** (first CPU check below). Strict reply handling pattern: `response_schema(ids)` (enum ids, min/max items) + `parse_verdicts` (duplicate keys, non-finite, depth, size bounds). Both are copied as a pattern into a new harness prompt, not imported as production templates. | `generation_reference_verification.py:535-617` | code inspection |
| Was reference verification on in the 2026-10-17 window profiles? | **Yes.** `mode: 'on'` in all 9 `configs/evaluation/r3-gen-8gb-w4-*.local.yaml` (edit, edit-haiku, edit-haiku-global, edit-merged, gen, global-q, haiku, haiku-verify, qwen) and in 6 tracked profiles (`dev`, `linux-h200`, `qwen-image-2-1`, `external-sglang-qwen-image-2-1`, `r3-gen-8gb`, `r3-gen-8gb-correction`). It was a post-retrieval image check, so it does not touch the concept-selection question. | `grep reference_verification` in `configs/` | file check |
| When does the restorer restore? | **Only unaccented input.** Eligible = the NFC-normalised text has an ASCII letter and no Latin mark (so no `đ`) (`restoration_eligible`). Any accented text returns `not_eligible` without a model call; above `max_prompt_characters` (2000) or `max_input_tokens` (256) is `over_limit` (never truncated); output is kept only under per-character fold integrity, else `integrity_failed`; same text back is `unchanged`; `incomplete` if no end token. Note: plain ASCII English ("military uniform") is also eligible; integrity/`unchanged` decide the outcome. | `diacritics_restoration.py:139-158`; `diacritics_restorer_backend.py:115-127, 316-328`; profile `configs/services/diacritics-restorer.example.yaml:23-33` | code inspection |
| Cost per query | One batched `generate` per call, `num_beams: 1`, `max_new_tokens: 256`, batch up to 8 prompts. **Prior measurement (a different fit set, run `rs26-fit`)**: p50 0.448 s, p95 0.693 s, max 1.86 s per prompt, peak VRAM 950,009,856 B. Not measured on this query set yet; the spike reports it. The harness `restore_prompts.py` already loads the in-process backend once under the host GPU lease, runs chunks with cool-down, and unloads. | `runs/retrieval-eval/restorations/rs26-fit/report.json:12-38` | prior experiment |
| What the snapshot holds per concept | 70 asset records, 27 concepts. Per concept: `subject.preferred_label` and `subject.labels` (aliases) in the evidence; the embedded `searchable_text` is `label\nDescription: <long text>` (Vietnamese) or `label\nAlso known as: <aliases>` (English e2e concepts). **No separate short description exists.** | probe of `.w4-20261017...candidate.json` | file check |

## 1. Unknowns and failure modes

1. **No short description.** E1 needs "label + short description". The store has only a long description (or aliases). Any shortening rule is a choice that changes recall.
2. **The query set is keywords, not full prompts.** The 172 rows are short normalised queries. The VLM reads "the original prompt", but a full prompt with negation ("không phải bò") or context is not in this set, so the selection step's context handling is untested here.
3. **Text-only VLM call is unverified** (`_build_inline_messages` with zero images; llama-server text turn; Qwen3.5-2B Q2_K_XL with thinking behaviour). If refused, a tiny `src` adapter might be needed (see Plan).
4. **Qwen3.5-2B Q2_K_XL may simply not separate siblings** (nam/nữ, thu đông/xuân hè, "phở"/"Phở bò"). That is a valid measured outcome; pass bar is fixed beforehand.
5. **Tuning leakage.** The 172 queries were already used to calibrate B1; E1/E2 curves choose the pool, E3 is scored on the same rows. The result is a tuning-set result only.
6. **English e2e concepts** (alias-only text) have no Vietnamese description; their "short description" is the alias list.
7. **Restorer on non-Vietnamese ASCII text** (English negatives like "military uniform") may produce garbage that passes integrity; integrity and `unchanged` handling decide. Counted in the report.
8. Multi-pick scoring: the VLM may pick several concepts. Defined in the pre-registration below.
9. Windows/GPU lifecycle: three heavy models in sequence (embedding, restorer, llama-server VLM); each needs teardown and a 0 MiB check; a stuck llama-server process is the risk.
10. `name_key` gate, rights/applicability gates are not modeled (as in B1); this is not the end-to-end false-match rate.

## 2. Questions for the PM (ranked; proposed answer in each)

1. **Short description rule.** Proposed: the first sentence of the `Description:` text (cut at the first `. `, at most a configured number of characters); for alias-only concepts, the preferred label alone is vector 1 and the first `Also known as` entry is **not** used (aliases wait for the user, per the brief). The rule and the 27 resulting texts are frozen in a tracked, sha256-bound CSV before any run. OK?
2. **What text the VLM sees (E3).** Proposed: the original query verbatim, plus the restored text labelled "machine guess, may be wrong" only when the restorer changed it; candidates are shown as `id`, label and short description. The brief says "reads the original prompt"; adding the restored guess is my addition. OK, or original only?
3. **Pool rule (pre-registered, from E1/E2 only).** Proposed: grid k in {1, 2, 3, 5, 8}, pool threshold t in {none, 0.30, 0.40, 0.50} on max-sim. Fix **k** = lowest k whose pool holds >= 90% of the 63 core gold concepts in **E2**; then fix **t** = the highest grid value that keeps >= 90% at that k. Written to a sha256-bound file before the first E3 run. OK?
4. **Pass-bar membership.** Brief: core recall >= 70% over exact + alias + fold = 63 rows. B1 counted 66 (with 3 `amb_sibling`). Proposed: bar on the 63 as written; every other class (`amb_sibling`, `pos_xling`, `pos_typo`, `pos_span`, `pos_article`) reported with its own Clopper-Pearson bound, not gating. A pick on any of the 86 negatives (any non-empty pick) is a false match. OK?
5. **No `src` change.** Proposed: harness-only. If the text-only call is refused by `QwenClient` (CPU check with a fake transport comes first), I stop and report instead of adding an adapter; adding one then needs your go. OK?

## 3. Plan

**Arms (same frozen 172 queries, same snapshot `snapshot-b42c398ded1030b143dcab8e`, same embedder identity checked before embedding as in B1):**

| Arm | Query text | Index | Selection |
|---|---|---|---|
| E1 | original | per concept: vectors of label and short description (2 per concept, 54 total), score = max-sim | none (pool only) |
| E2 | restored when eligible and kept by integrity | same | none (pool only) |
| E3 | E2 pool (k, t) | same | local Qwen3.5-2B picks matching concept ids or none |
| E4 (plan only) | as E3 | same | Claude Haiku 5.5: **not run**; call count below |

**Steps (each gets two task-file lines):**

1. Read-only reuse check and CPU check: import `dense_calibration` loaders and `_raw_cosine`, `restore_prompts._restore`, `embed_texts`; fake-transport test that `QwenClient.request_inline_completion` builds a text-only message with `images=()`. Decide Q5.
2. New module `scripts/retrieval_eval/concept_route.py`: concept texts from snapshot (rule of Q1, frozen CSV), E1/E2 scoring, pool curves (recall by k and t, by class), selection prompt/schema/parser (strict), scoring, report with Clopper-Pearson, wrong top-1 sibling errors, latency lists, markdown, `write_bound` outputs (never overwritten).
3. Tests (CPU, fakes labelled), `ruff format`/`check`, mypy on the module, targeted mutants (about 8).
4. GPU phase A (embedding): embed 54 concept texts plus the 172 queries; teardown, 0 MiB check. Phase B (restorer): restore the eligible queries, per-query latency; teardown, 0 MiB. E1 and E2 curves are produced on CPU from the saved vectors.
5. **Pre-registration written to the task file and to `evaluation-data/r3-concept-route-a/preregistration-v1.json` (sha256-bound) before any E3 run**: k, t from the E1/E2 curves by the rule of Q3, the selection prompt sha256, the pass bar, the scoring definition, the held-out caveat. The E3 command refuses to start without that file or with a changed hash.
6. GPU phase C (VLM): start the profile's llama-server on demand, one call per query with a non-empty pool, record latency per call, stop the server, 0 MiB check. Then analysis and the verdict.
7. Haiku plan: number of calls (below), cost left to the PM; **not run**.

**Pre-registration items (to be fixed in step 5, not before):**

- Pool: rule of Q3 (k, t from E1/E2 only; never changed after the first E3 call).
- **Pass bar (decision 435 brief):** 0 false matches on the 86 scored negatives AND core recall >= 70% over exact + alias + fold (63 rows). Reported besides: one-sided 95% Clopper-Pearson bound per class, wrong top-1 sibling errors (a pick of a non-gold concept on a positive, listed by pair), per-step latency (restorer, selection) against the H200 40 s full-job budget (decision 386).
- Scoring of a positive: correct iff the picks are non-empty, contain only accepted concepts (`amb_sibling`: either gender), and contain the gold concept (or one accepted concept for `amb_sibling`). A pick outside the accepted set is a wrong-sibling/false pick, counted separately from "none".
- The set is now a **tuning set**; a held-out set is required before any claim counts. The verdict is labelled that way.

**Haiku plan (not run).** Calls = number of E3 queries whose pool is non-empty (known exactly after step 4, at most 172) plus at most one repair per failed reply (decision 412/423 reading: a repair counts, SDK retries do not). 172 exceeds the 60-call window cap of decision 423, so it needs either a user budget decision or a pre-registered 60-row subset; the PM asks the user (decision 365).

## 4. GPU time (measured; the estimate was 15-20 min)

| Phase | Measured | Note |
|---|---|---|
| Restorer (203 items, chunk 3, cool-down 4.5 s) | load 8.3 s, unload 0.26 s, run total 332 s (mostly cool-downs); 101 model calls; peak VRAM reserved 943,718,400 B | 8 GB values |
| Embedder (chunk 32, cool-down 5 s) | load 10.1 s; 50 query texts and 43 concept texts newly embedded (the rest reused from the identity-bound cache) in 6.5 s + 5.4 s | |
| VLM smoke | 3 synthetic calls 4.59 s (first), 0.56 s, 0.65 s; startup 4.3 s | |
| VLM selection (196 calls, chunk 8, cool-down 5 s) | startup 6.2 s; sum of call time 108.3 s over the 166 frozen calls (+30 other-set calls) | |
| Teardown | 0 MiB and no listener on 8080/8090/18081 after every phase | `gpu-0.lock` in `.tmp/gpu-leases` is the shared lease file, not a process |

## Configuration impact

Impact: new evaluation harness module and profiles only; no runtime service code. Every number is a required CLI argument or comes from a validated profile; a missing value is refused (no argparse defaults).

## Configuration audit (rows as planned; result under the table)

| Item | Class | Source | Override test | Refusal test |
|---|---|---|---|---|
| k grid, t grid, coverage target 0.90 (pool rule) | configurable | required CLI args | non-default grid changes the chosen k, t | missing arg refused; empty grid refused |
| Chosen k, t, selection prompt sha256, pass bar (0 false matches, 0.70 recall), confidence 0.95 | configurable | pre-registration file, required by the E3 command | other file value changes the verdict | missing file, changed sha256, unknown key refused |
| Short-description rule (first sentence) and its max characters | configurable | required CLI arg + frozen CSV | other limit changes the text | CSV sha256 mismatch refused |
| Snapshot path and id, query set path and sha256 | configurable | required CLI args (as in B1) | n/a | mismatch refused |
| Embedding model, revision, dtype, instruction, device | configurable | existing validated profile (`r3-cosine-calib-embed.local.yaml`); identity compared with the snapshot as in B1 | n/a | identity mismatch refused before embedding |
| Restorer model, dtype, beams, token and batch limits, device | configurable | validated restorer profile under `<root>/configs/` (`diacritics-restorer-wt.local.yaml` or a copy) | n/a | loader refusals reused; non-eligible rows are not sent |
| VLM model, quant, context, output tokens, timeout, temperature, device, server port | configurable | validated runtime profile under `<root>/configs/evaluation/` | n/a | missing stage/profile refused |
| Chunk size, cool-down per phase, per-call timeout | configurable | required CLI args | n/a | parser test: every value required |
| Output directory | configurable | required CLI arg inside `runs/retrieval-eval/reports`; `write_bound` never overwrites | n/a | outside-root and overwrite refused |
| Query/concept schema column names, snapshot contract, reply schema keys, pick vocabulary (concept ids plus `none`) | protocol-bound | frozen set, snapshot, strict reply schema | n/a | schema and parser tests |
| Selection prompt text | artifact-bound (sha256 recorded and pre-registered) | module constant | n/a | changed text changes the sha256 and fails the E3 binding |
| Class names and which classes gate | protocol-bound; the bar is the brief's | frozen set | n/a | unknown class refused |

**Audit result (every row passed except the two noted deviations; no `defect`, no hidden default):**

- Override and refusal tests exist for the k/t grids and coverage target (`choose_pool` property test; empty grids refused), the pre-registration (missing file, changed sha256, changed rankings, changed input bytes, changed `vlm_stage`, unknown/missing key), the concept-text and item CSVs (sha256 mismatch), the once-only writes (`write_bound`, pre-registration), the outside-root output refusal (`inside`), and "every CLI option required" (parser test; no argparse default).
- Deviation 1 (VLM profile row): the profile is the existing runtime profile `r3-gen-8gb-w4-qwen.local.yaml` plus a required `--vlm-stage planner`, not a new profile with `concept_cards`; reason in step 5. Its `max_output_tokens` is 8192, not 512; the reply is bounded by the schema, not by this cap. Not a hidden default: the stage and the profile sha256 are in the pre-registration.
- Deviation 2 (restorer row): the profile is `configs/services/diacritics-restorer.example.yaml` of the worktree, run with `--code-root` the worktree and `--project-root` the canonical root, not the `-wt.local` copy named in the plan.
- Retained literals in the changed path: 65,536-byte reply bound and the MAX JSON depth (`protocol-bound`); `GATE_CLASSES`, `REPORT_ONLY_KINDS`, `CONTEXT_KINDS` (`protocol-bound`, the brief's bar); candidate wire ids `C1..Ck` (`protocol-bound`); `SELECTION_PROMPT_SHA256` (`artifact-bound`); the 300-character short-description cut is a required CLI argument of `concept-texts` and frozen in the CSV (`configurable`); `SMOKE_CASES` (`test-only`). The 0.9 coverage target, the pass bar and the grids are required arguments (`configurable`).

## 5. Checks and tests (actual)

All run once on the final bytes (the `--vlm-stage` edit came after the first full run, so format, ruff, mypy and the tests were re-run after it).

- `ruff format --check` on `concept_route.py`, `concept_route_cli.py`, `tests/unit/test_retrieval_eval_concept_route.py`: **`3 files already formatted`**. `ruff check` same files: **`All checks passed!`**. `mypy --config-file pyproject.toml` (`MYPYPATH=src`) on the two modules: **`Success: no issues found in 2 source files`** (two real findings fixed on the way: `_raw_cosine` takes tuples; the report dict is annotated).
- Unit tests through `test_slot.py -- python -m pytest -n 2 tests/unit/test_retrieval_eval_concept_route.py`: **`56 passed`** (labelled doubles: the VLM call `_run_calls` replaced by `_first_pick`/`_no_call` over the real tracked CSVs with synthetic rankings; Hypothesis properties for `first_sentence` and `choose_pool`). This is the only run of these tests; the Ubuntu CI run is the PM's.
- Mutants on a scratch copy (`.tmp/concept-route-a/mut`, driver `run_mutants.py`, `-n 2`, `-x`), baseline `55 passed` (before the added stage test), each mutant: **10 of 10 killed**: threshold `>=` to `>`; pool `k` off by one; coverage rank bound `<=` to `<`; `choose_pool` min instead of max threshold; coverage `ceil` to `floor`; parser accepts duplicate picks; parser accepts extra keys; negative pick not a false match; wrong pick counted correct; failed calls no longer fail the gate. (A first driver run reported "killed" for all because the scratch copy lacked `tests/support`; it was discarded and the baseline is now asserted before any mutant.)
- Not unit-tested (covered only by the live run): `command_restore`, `command_embed`, `command_pool`, `command_smoke`, `_run_calls`/`_one_call` against a real server. An identity-mismatch refusal before embedding is reused from `dense_calibration.check_identity` (tested there), not re-tested here.
- Live results by label: restorer **GPU live**, embedder **GPU live**, VLM **GPU live (8 GB, Qwen3.5-2B UD-Q2_K_XL)**; Haiku arm **not run**.

## 6. Results

**Pre-registration** (`evaluation-data/r3-concept-route-a/preregistration-v1.json`, sha256 `bd7d7193c6a0a54e5f7cefacd9675d6ca97c63ad7fd171b48cbd0764707d25c4`, written before the first E3 call; the `select` command verified it, and `report` rechecked it):

- Pool from E2 by the rule of Q3: grids k in {1,2,3,4,5,6,8,10}, t in {none, 0.30, 0.35, 0.40, 0.45, 0.50, 0.55, 0.60, 0.65, 0.70}, coverage target 0.90 of 63 (need 57). **k = 1, t = 0.35**, 57 of 63 gold concepts held (E2 at k=1 holds 57 already, so the lowest k is 1; t=0.40 drops to 54).
- Pass bar: 0 false matches on the 86 negatives AND core recall >= 70% over the 63 rows (`pos_exact`, `pos_alias`, `pos_fold`). Confidence 0.95. `local_attempts` 2, `max_reason_characters` 300, candidate order by pool score. Prompt `concept_select_harness_v01`, sha256 `3b697673f589f55470ea6aa71751fe710b87a0361ef774884a8a65a42cf400ec`. VLM profile sha256 `e8469b2e86806d18933223c223799c3eb3a75c0f51e4f6842f33ca639c6dfdb1`, stage `planner`.
- Run hashes: restorations `77f7df39…`, rankings `9e8294dd…`, selections `0ae12c1e…`, final report `17753a43…`, pool report `3d5809e9…` (under `runs/retrieval-eval/reports/concept-route-a-v1/`).
- **Tuning-set notice:** the 172 frozen queries were already used for the B1 calibration and now also choose the pool. This is a tuning-set result; a held-out set is required before any claim counts.

**Per-arm table (the 63 core rows; same frozen 172 queries, aliases not used):**

| Arm | Core gold held / correct | Negatives that reach the VLM or leave a non-empty pool | False matches (of 86) | Verdict vs bar |
|---|---|---|---|---|
| E1 (multi-vector, k=1, t=0.35) | 51/63 in the pool (k=1, no t: 51) | 80/86 non-empty pool | not run (no selection) | n/a |
| E2 (E1 + restoration, k=1, t=0.35) | 57/63 in the pool (k=1, no t: 57; k=4 no t: 62; k=10 no t: 63) | 80/86 non-empty pool | not run | n/a |
| **E3 (E2 pool + Qwen3.5-2B selection)** | **55/63 = 87.3%** correct (95% CP 78.3-93.5%) | 80/86 | **46/86 = 53.5%** (95% CP 44.1-62.7%) | **FAIL** (`false_matches_above_bar`; recall bar met; 0 failed calls) |

E1 → E2: restoration lifts core pool coverage 51 → 57 and cuts top-1 errors 12 → 7 (the 8 queries whose top-1 changed: cc006, cc010, cc025, cc027, cc061, cc063, cc147, px002). It fixed `pos_fold` (top-1 9/15 → 15/15). It left `pos_alias` at 15/21 and cost `pos_xling` one (4/4 → 3/4).

**E3 per class (95% Clopper-Pearson):**

| Class | n | Result |
|---|---|---|
| neg_easy | 20 | false match 4 (20%, 7.1-40.1%) |
| neg_hard_sibling | 40 | false match 18 (45%, 31.5-59.1%) |
| neg_hard_hypernym | 24 | false match **22 (91.7%, 76.0-98.5%)** |
| neg_truncated | 2 | false match 2 (100%, 22.4-100%) |
| pos_exact | 27 | correct 26 (96.3%, 83.6-99.8%); 1 miss |
| pos_alias | 21 | correct 14 (66.7%, 46.4-83.2%); 5 wrong pick, 2 miss; gold not in the pool for 6 |
| pos_fold | 15 | correct 15 (100%, 81.9-100%) |
| amb_sibling (report only) | 3 | correct 2 (66.7%, 13.5-98.3%); 1 miss |
| pos_article / pos_span / pos_typo / pos_xling (report only) | 4 / 7 / 5 / 4 | 3 / 7 / 5 / 3 correct; misses: article 1, xling 1 |

**Wrong top-1 sibling errors (a pick of a non-gold concept on a positive; all 5 are the pool's top-1 being wrong and the 2B model accepting it):** cc032 (gold e2e-042 → "Bombycilla garrulus"), cc033 (e2e-042 → "Hòn Trống Mái"), cc049 (e2e-049 → "Penny-farthing bicycle"), cc055 and cc056 (e2e-057 → "Bombycilla garrulus"). All five are `pos_alias` rows in the English alias-only concepts.

**Latency (8 GB values; H200 budget 40 s per job, decision 386; these are not H200 figures):** restorer model call p50 0.168 s, p95 0.407 s, max 1.56 s (101 calls; 102 of 203 items accented and not sent; load 8.3 s, unload 0.26 s, peak VRAM 943.7 MB). Selection call over the 166 frozen calls: p50 0.604 s, p95 0.874 s, max 3.93 s; server startup 6.2 s. Restorer plus selection per frozen query: p50 0.688 s, p95 1.094 s, max 3.93 s (excluding the model loads and the embedder).

**Restorer behaviour:** 203 items: 102 `not_eligible` (accented), 27 `restored`, 74 `unchanged`. Two visible restoration errors in the report-only sets: "co gai mac ao ngu than" → "cô gái mặc áo ngũ thần" and "vinh ha long" → "vịnh hạ lòng" (the pick still landed on the right concept in the first case).

**Context queries (report only; the VLM saw a pool of one):** the 10 `ctx_pos` queries were all picked correctly (ctx-10 picked only Landmark 81, the pool held one entry). `ctx_none`: "không mặc áo tứ thân", "không phải bánh bột lọc mà là bánh bèo" and the winter-uniform query correctly returned none; **"phở gà" picked Phở bò and "áo dài truyền thống" picked Áo ngũ thân nam (2 false matches of 5)**. `ctx_open`: "cô gái mặc áo ngũ thân" → Áo ngũ thân nữ; the English paraphrase → xuân hè nữ; the diacritic-free form → nữ. Full list with reasons: `final/report.json`.

**Window prompts (report only, no gate; the pick per job for the PM to inspect; pool of one):**

| Job | Pick | Observation |
|---|---|---|
| req-gen-01 | none | pool held "Áo ngũ thân nam"; the model declined a man in áo ngũ thân (looks like a miss) |
| req-gen-02 | Vịnh Hạ Long | ok |
| req-gen-03 | none (empty pool) | no entry applies |
| req-gen-04 | Trang phục lục quân xuân hè nữ | ok; Cầu Vàng was not in the pool (k=1) |
| req-gen-05 | Khăn đóng | ok |
| req-gen-06 | Landmark 81 | ok |
| req-gen-07 | Bombycilla garrulus | a generic "chim" matched a named bird species (hypernym-type pick); Landmark 81 was not in the pool |
| req-gen-08 | Áo tứ thân | one of three entries (áo ngũ thân, khăn đóng not in the pool) |
| req-gen-09 | Bánh bột lọc | ok |
| req-gen-10 | none | ok (pool held Vịnh Hạ Long) |
| req-gen-11 | none | pool held "Quân hiệu lục quân"; the reason text ends mid-sentence but the reply parsed; hầu đồng not in the pool |
| req-gen-12 | Trang phục lục quân dã chiến cho nam | questionable: the prompt names the unit badge, not the field uniform |
| req-gen-13 | Vịnh Hạ Long | ok |

**Haiku arm (plan only, not run).** Calls for the same sets: 166 frozen + 30 other-set = **196 first calls**, plus at most one repair per failed reply (decision 412/423 reading). That exceeds the 60-call window of decision 423, so it needs a user budget decision or a pre-registered 60-row subset; the PM asks the user (decision 365). 0 paid calls were made.

## 7. Reading and next step

- **The pre-registered route fails on false matches, not on recall.** With the pool at k=1 the VLM gets a single candidate and can only say yes or no; Qwen3.5-2B Q2_K_XL says yes to 46 of the 80 negatives that reach it (57.5%; 6 negatives had an empty pool). It fails worst on hypernyms (22/24: the generic phrase is accepted for the specific entry, as the "chim"/"Bombycilla garrulus" window case shows) and on siblings (18/40). It handled both explicit negations in the context set (2 of 2) and clear gender cues, which the cosine pool never could.
- **Why k=1 was chosen:** the rule asks for the lowest k with >= 90% coverage, and E2 top-1 alone holds 57/63. A pool of one gives the model no alternative to compare. E2 without a threshold holds 62/63 at k=4. This is not a finding about k=4: I did not run it (the brief fixes the rule before E3, and the rule is not to be tuned on the verdict).
- **What I did not do and would need a decision:** (1) a second pre-registered arm with a larger pool (for example k=4) or a pre-registered stricter selection prompt, run on a new held-out set, not on this one; (2) a held-out query set (required either way); (3) the Haiku arm (budget question for the user); (4) aliases (pending user approval, so E1-E3 used none).
- **Limits of this result:** tuning set; keyword queries (the window prompts are the only full prompts, and they are unscored); no `name_key`, rights or applicability gate (as in B1); thinking off; a 2B Q2_K_XL model.

## Next agent / not_run

- Current status: spike complete, FAIL against the pre-registered bar. Nothing committed. The new files are untracked in the worktree: `scripts/retrieval_eval/concept_route.py`, `concept_route_cli.py`, `tests/unit/test_retrieval_eval_concept_route.py`, `evaluation-data/r3-concept-route-a/` (five CSV/JSON files) and this task file. The PM integrates and updates STATUS and docs once at acceptance (docs are not updated here by design, decision 113).
- Must not repeat: B1, E1/E2 embedding (cached), the restorer run, the E3 run (the pre-registration is written once and bound to these inputs). A new arm needs its own pre-registration file.
- `not_run`: Haiku arm (0 calls; plan above); any pool larger than the pre-registered k=1; a held-out set; Windows plus Ubuntu CI; docs/`implementation-notes.md` entries (PM at acceptance); unit tests for the CLI commands that need a GPU.
- Cleanup: scratch `.tmp/concept-route-a/` and the pytest basetemps were removed at handoff; the ignored `configs/evaluation/r3-concept-route-a-vlm.local.yaml` is unused and left for the PM to delete (shell writes outside `.tmp/` and `runs/` are not allowed to me).

## Next agent / not_run

- Must do: PM approval of Step 0 and answers to Q1-Q5; then steps 1-7.
- Must not repeat: B1 (embedding the 172 queries is repeated in phase A only because the multi-vector index needs the same vectors under the same identity; if the B1 vector cache `runs/retrieval-eval/vectors/56b01f31...` binds to the same identity it is reused instead).
- `not_run`: everything beyond research and this plan (no code, test, GPU, Haiku call).
