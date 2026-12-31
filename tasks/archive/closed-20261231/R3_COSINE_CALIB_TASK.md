> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R3-COSINE-CALIB: dense threshold `min_dense_cosine` (R-261 cultural accuracy, R-225, R-057; decisions 281, 420, 430, 433, 434)

Worktree `.tmp/worktrees/r3-cosine-calib`, branch `r3-cosine-calib-20261021` from `0769e30f`. Implementer: Sonnet 5.5 (effort as set by the launcher). Nothing committed; no profile changed.

## Current status

Part 2 done. **Verdict: "threshold alone cannot fix it (B2)"; no `min_dense_cosine` is proposed** (decision 434 item 4). The ignored local profile for this run sits in the canonical `configs/evaluation/` (see Files). The PM shows the verdict to the user.

## Part 1 summary (Step 0, approved by the PM; the full text is not repeated)

- U1: the harness `evaluate` scores a synthetic one-document-per-concept index, not the 70 production asset documents. Decision: score queries against the window snapshot's stored vectors and embed only the queries.
- U2: query-side identity drift. Decision: compare the profile's query `ScoreIdentity` with the snapshot `embedding_identity`; refuse on any difference.
- U4: small n (27 concepts, 86 scored negatives): zero false matches bounds the rate only to about 3.4% (95% one-sided). The set is a tune set, not held out.
- U6: the production `name_key` gate (`knowledge_auto_bundles.py:832-840`) can still reject a wrong concept after the cosine pool. This report is cosine-only; it is not the end-to-end false-match rate.
- Real query path (HEAD `0769e30f`): keyword = one affirmative ENTITY span (plus attribute spans) of the original prompt (`auto_reference_keywords.py:20-30,153-213`); `normalize_ingress_text(field="keyword")` (NFC, blanks, ignorable drop, casefold; diacritics NOT folded); `input_kind=query`, Qwen3 envelope `Instruct: {instruction}\nQuery:{query}`; documents are `semantic_text_v3` (no instruction); `raw_cosine >= min_dense_cosine` pools (`reference_retrieval.py:602-649`). Provisional `0.75` (`N067` row j).

## Decisions of this part (user decisions 433, 434, answers "1 có, 2 OK, 3 không khớp, 4 OK nha")

1. The 20 proposed extra rows are in (classes `pos_xling`, `pos_typo`, `pos_span`, `pos_article`; positives with an expected concept).
2. Generic hypernyms and out-of-store siblings match nothing: scored negatives.
3. "phở" and "quân hiệu" match nothing: class `neg_truncated`, scored negatives.
4. Rule: lowest threshold with 0 false matches on scored negatives plus a 0.05 margin above the highest negative; report per class recall, margin, 95% Clopper-Pearson bound, concept bootstrap; if a negative scores at or above the exact-label positives or a sibling top-1 error appears, the verdict is B2 and no threshold is picked.

## Steps

1. Read part 1 files, harness (`embed_texts`, `vectors.py`, `metrics.py`, `store.write_bound`), snapshot JSON structure (concept id = `evidence[*].subject.concept_id`, one per record).
2. Merged draft + extra, moved the two rows, froze `evaluation-data/r3-cosine-calib/queryset-v1.csv` (below).
3. Wrote `scripts/retrieval_eval/dense_calibration.py` and `tests/unit/test_retrieval_eval_dense_calibration.py`; 27 tests; 8 mutants.
4. Built the local profile; CPU preflight (identity match); GPU run; teardown; analysis.

## Frozen query set

- Path: `evaluation-data/r3-cosine-calib/queryset-v1.csv` (tracked, LF, UTF-8, 172 rows). sha256 `faba269d430e4dea27800500f6a35cee4183447262a427596819185dc4a3b331` (checked by the module and by a test).
- Location, why: `evaluation-data/` already holds the tracked frozen evaluation sets (`r3-a0/`); it is outside `data/requirement_experiment/` (brief) and outside `data/`, which holds runtime stores. The sha256 is a required CLI value, so a changed file is refused.
- Classes (n): `pos_exact` 27, `pos_fold` 15, `pos_alias` 21, `amb_sibling` 3 (either gender accepted), `pos_xling` 4, `pos_typo` 5, `pos_span` 7, `pos_article` 4; negatives `neg_hard_sibling` 40, `neg_hard_hypernym` 24, `neg_easy` 20, `neg_truncated` 2. Scored: 86 negatives, 86 positives. Built by `.tmp/cosine-calib/work/freeze_queryset.py` from the two part-1 CSVs (the class renames and the two moves are the only edits).

## Module (`scripts/retrieval_eval/dense_calibration.py`, 473 lines after `ruff format`; tests 405 lines)

- Loads the query set (sha256, columns, `normalized_query` equals `normalize_ingress_text`, negatives carry no concept), loads the snapshot (id, contract, record count, one concept per record, vector length), **checks identity before the embedder runs**, embeds only the 172 texts through the harness `embed_texts` (`document_texts=[]`, 5 s cool-down per 32 texts), scores with the production `_raw_cosine` against the 70 stored vectors, builds the report (per-class stats with `rate_with_bounds`, B2 reasons, concept-cluster bootstrap), writes `scores.jsonl` + manifest via `store.write_bound`, plus `report.json/md`.
- Larger than the 150-line estimate because it carries the loaders, the selection rule, B2 detection, bootstrap and markdown output.
- Not changed: any profile, any `src` file, `metrics.py`, `store.py`, the harness.

## Configuration impact and audit

Impact: new evaluation script (not runtime service code). Every number of the rule is a required CLI argument; the model, revision, dtype, instruction and device come from the validated profile.

| Item | Class | Source | Override test | Refusal test |
|---|---|---|---|---|
| confidence, margin, decimals, bootstrap resamples, seed, max bootstrap SD | configurable | required CLI args (no default) -> `Policy` | `test_the_proposed_value_rounds_up_to_the_configured_decimals`, bootstrap seed/limit tests | `test_the_cli_requires_every_selection_value` |
| chunk size, cool-down | configurable | required CLI args -> `EmbedPacing` | run used 32 / 5 s | same parser test; harness refuses a GPU embed without pacing |
| query set path and sha256 | configurable | required CLI args | n/a | `test_the_query_set_is_bound_to_its_sha256...`, malformed-set tests |
| snapshot path and expected id | configurable | required CLI args | n/a | `test_the_snapshot_must_be_the_expected_window_snapshot` |
| model, revision, dtype, tf32, max tokens, instruction, device, VRAM budget, lease | configurable | local profile (validated by `load_runtime_settings`) | n/a | `test_an_identity_mismatch_refuses_before_the_embedder_runs` (8 fields) |
| output directory | configurable | required CLI arg, must be inside `runs/retrieval-eval/reports` (`inside(..., base=)`); `write_bound` never overwrites | n/a | `test_outputs_are_written_once_and_never_overwritten` |
| `QUERY_COLUMNS`, `SNAPSHOT_CONTRACT`, `IDENTITY_KEYS` | protocol-bound | schemas of the frozen set and the production snapshot | n/a | column, contract and identity tests |
| class names `pos_exact`, `CORE_CLASSES`, `neg_` / `pos_` / `amb_` prefixes | protocol-bound (query-set schema); **the choice of which classes gate B2 is the decision-434 rule, fixed in source** | frozen set | `test_b2_reasons_...` | unknown class refused |
| B2 overlap compares the highest negative with the **lowest** exact-label `s_true` (no quantile argument) | decision-434 rule as stated, strict; see Open points | source | tests at equality and above | n/a |
| `round(x, 6)` before `ceil` in `propose` | protocol-bound (float-noise guard so 0.5 + 0.05 does not round to 0.56) | source | property test (tolerance 1e-8) | n/a |
| reporting quantiles 0.1 / 0.5 / 0.9 | test-only / reporting | source | n/a | n/a |

No `defect` rows. Hidden defaults: none (`argparse` options are all `required=True`).

## Tests, checks, mutants

- `pytest -q -n 2` (limiter, basetemp under `.tmp/cosine-calib/pytest`): **27 passed**, `tests/unit/test_retrieval_eval_dense_calibration.py`. Includes the selection rule, B2 (overlap and wrong top-1), `amb_sibling`, identity refusal before the embedder (8 fields), loaders, bootstrap, outputs, CLI, one Hypothesis property (a proposed threshold keeps the margin and admits no negative; no proposal iff the overlap holds), and a test that binds the tracked CSV to its sha256 and counts. The embedder is a labelled test double (fixed vectors); the real `_main` path is covered by the live run only.
- Not run: the full suite (worktree rule), the neighbouring `test_retrieval_eval_*` files (no shared code changed).
- `ruff format --check`: `2 files already formatted`; `ruff check`: `All checks passed!`; `mypy` (`MYPYPATH=src`, `--config-file pyproject.toml`, the module only; `files` in the project config covers `src` only): `Success: no issues found in 1 source file`. An earlier mypy pass reported one `no-any-return` in `propose`; fixed with `float(10**decimals)` and re-checked by the pass above.
- Mutants (scratch copy `.tmp/cosine-calib/mut`, runner `.tmp/cosine-calib/work/run_mutants.py`; baseline passed first): margin dropped KILLED; `ceil` -> `floor` KILLED; overlap `>=` -> `>` KILLED; dtype not compared KILLED; `correct` always true KILLED; recall ignores top-1 **SURVIVED once**, then a recall assertion was added and it was KILLED; embed before identity check KILLED; sha256 not checked KILLED. 8 of 8 killed after the one added assertion.

## GPU run (GPU live; embedding only)

- Command (from the worktree, through `test_slot.py`, `HF_HUB_OFFLINE=1`, `TRANSFORMERS_OFFLINE=1`, temp under `.tmp/cosine-calib/run/temp`):
  `python -B -X faulthandler -m scripts.retrieval_eval.dense_calibration --project-root <canonical root> --profile configs/evaluation/r3-cosine-calib-embed.local.yaml --queryset evaluation-data/r3-cosine-calib/queryset-v1.csv --queryset-sha256 faba269d... --snapshot data/knowledge/index/.w4-20261017.sqlite3.build-75af25267ad045c783a26eaf18690007.candidate.json --expected-snapshot-id snapshot-b42c398ded1030b143dcab8e --output-dir runs/retrieval-eval/reports/cosine-calib-v1 --chunk-texts 32 --cool-down-seconds 5 --confidence 0.95 --margin 0.05 --decimals 3 --bootstrap-resamples 2000 --bootstrap-seed 20261021 --max-bootstrap-sd 0.02`
- Code: this worktree's `src` and `scripts` (origin asserted: `...\.tmp\worktrees\r3-cosine-calib\src\image_correction`). Project root: the canonical checkout (it holds `models/` and the snapshot; the profile loader only accepts profiles below `<root>/configs/`).
- Preflight: `nvidia-smi` RTX 5070 Laptop 0 / 8151 MiB, no compute apps; no `step.ps1` or llama/embedding process; ports 8092/8093/8094/18093 free; `doctor` ok (`models_loaded: false`); `embedding-bootstrap --config r3-w4-s6-embedding.local.yaml` ok offline (manifest sha256 `7b0846e0c0d370299ae3ce6383bd887d115b977c4219e544b3920d8a3ad97222`, no download). `embedding-bootstrap` on my knowledge-shaped profile returns `embedding_artifact_setup` (the command expects a service profile; the engine block is identical); not investigated further.
- Identity preflight (CPU): query identity = snapshot `embedding_identity` on family, model, revision `97b0c614be4d77ee51c0cef4e5f07c00f9eb65b3`, dimensions 1024, dtype float16, tf32 false, max length 8192, query prompt sha256 `71a1b8192c4bda7904ca80506ab08c191a3111418a1774fc92f7a2d42ae26879`. Snapshot: 70 records, 27 concepts, vector norms 0.99999992 to 1.00000007.
- Result: model load 15.7 s, 172 queries in 28.2 s (includes five 5 s cool-downs). Peak VRAM **not measured** (`peak_vram_reserved_bytes: null`, the backend exposes none). Profile sha256 `ce0116df4d446ab3288e2fc9f93b23598ac465ff13ca8f0a29633018087f839d`.
- Teardown (`teardown.txt`): `nvidia-smi` 0 MiB / 8151 MiB, no compute apps, 0 matching processes, ports free. The run's lease file `gpu-0.lock` remained in the scratch lease directory and was removed in cleanup.
- Outputs `runs/retrieval-eval/reports/cosine-calib-v1/`: `scores.jsonl` `cbe03b97061abc71f9df24011bd72c0133a52d4ce1729178f2377498f5cf66ba`, `manifest.json` `0adf92d2...`, `report.json` `0609a056cef33caf3f8189100909e022d02f88d7d5dac032f5fdbdaa6aa295c3`, `report.md` `65e77d15a57215cbd3a67a1ad87dcbd64b41e6d1bb87129cf3701342a94beed6`, `analysis.txt` `a084344edb8f6f14127dc53395188699c4c2aacf59415ac1d9ea3ea1df98a414`, `teardown.txt`, `profile.local.yaml` (copy of the profile). Query vectors: harness cache `runs/retrieval-eval/vectors/56b01f31.../`.

## Result (experiment on a tune set; cosine only)

**Verdict: threshold alone cannot fix it (B2). Proposed `min_dense_cosine`: none.** Two decision-434 triggers fired.

1. **A negative scores above the exact-label positives.** Highest negative `s1` = 0.7858 ("trang phục lục quân thu đông nam", top-1 "Trang phục lục quân xuân hè nam"); lowest exact-label `s_true` = 0.5727 ("Upupa epops"). The bar is not one outlier: the zero-false-match point plus margin is 0.836 and only 5 of 27 exact labels reach it (strict rule applied; the quantile does not change the outcome, see curve).
2. **Wrong top-1 concept on core queries: 5, all `pos_fold`** (diacritic-free forms). Exact-label queries: 27/27 correct top-1, no nam/nữ error; `amb_sibling` 3/3 returned one of the two accepted concepts. Of the five: cc006 "ao ngu than nu" -> Áo ngũ thân nam (the gender sibling); cc010 -> Trang phục lục quân dã chiến cho nam; cc018 -> Hầu đồng; cc025 -> **Phở bò**; cc063 -> Áo ngũ thân nam.

Per class at the **diagnostic** value 0.836 (shown only to show the trade-off; not a proposal), one-sided 95% Clopper-Pearson bound:

| class | n | s1 min / median / max | recall (lower bound) or false matches (upper bound) | margin (P10 `s_true` minus highest negative) |
|---|---|---|---|---|
| pos_exact | 27 | 0.573 / 0.746 / 0.908 | 5/27 (0.076) | -0.145 |
| pos_alias | 21 | 0.483 / 0.685 / 0.878 | 1/21 (0.002) | -0.191 |
| pos_fold | 15 | 0.363 / 0.406 / 0.573 | 0/15 | -0.445 |
| amb_sibling | 3 | 0.755 / 0.834 / 0.856 | 1/3 (0.017) | -0.030 |
| pos_span | 7 | 0.640 / 0.739 / 0.798 | 0/7 | -0.146 |
| pos_article | 4 | 0.536 / 0.668 / 0.849 | 1/4 (0.013) | -0.250 |
| pos_typo | 5 | 0.427 / 0.547 / 0.770 | 0/5 | -0.358 |
| pos_xling | 4 | 0.467 / 0.513 / 0.711 | 0/4 | -0.319 |
| neg_hard_sibling | 40 | 0.311 / 0.476 / 0.786 | 0/40 (0.072) | |
| neg_hard_hypernym | 24 | 0.333 / 0.449 / 0.646 | 0/24 (0.117) | |
| neg_easy | 20 | 0.238 / 0.365 / 0.530 | 0/20 (0.139) | |
| neg_truncated | 2 | 0.604 / 0.604 / 0.751 | 0/2 (0.776) | |

Diagnostic curve (`analysis.txt`; 86 negatives; not a selection):

| t | negative false matches | exact | alias | fold | all core |
|---|---|---|---|---|---|
| 0.55 | 17 | 27/27 | 20/21 | 1/15 | 51/66 |
| 0.60 | 9 | 26/27 | 18/21 | 0/15 | 47/66 |
| 0.65 | 5 | 24/27 | 15/21 | 0/15 | 42/66 |
| 0.70 | 4 | 17/27 | 10/21 | 0/15 | 30/66 |
| 0.75 | 2 | 11/27 | 5/21 | 0/15 | 19/66 |
| 0.80 | 0 | 8/27 | 1/21 | 0/15 | 11/66 |
| 0.836 | 0 | 5/27 | 1/21 | 0/15 | 7/66 |

Highest negatives: cc078 0.786 (near-sibling uniform season), cc068 "phở" 0.751 (-> Phở bò), cc079 "trang phục hải quân nam" 0.728, cc080 "trang phục không quân nữ" 0.702, cc089 "phở gà" 0.666, cc130 "military uniform" 0.646.

Concept bootstrap (27 concepts, B = 2000, seed 20261021): the zero-false-match-plus-margin value has mean 0.816, SD **0.035** (limit 0.02: exceeded, so the set alone does not fix a value even if B2 did not hold), 2.5-97.5% [0.696, 0.836]; core recall mean 15% [6%, 43%].

Reading (labelled: inference from the numbers, not tested): with zero false matches required, a value around 0.84 keeps under a fifth of exact labels, far below the 8 GB intent bar of R-261 (70%). The high negatives are close relatives of indexed concepts (same uniform family, "phở" against "Phở bò"), which a long-description document makes close in dense space. Diacritic-free forms are far weaker than accented labels (median 0.406), so the raw keyword path would also need accent handling before a dense gate can work. Possible B2 levers for the PM (not tested here): the `name_key` gate and a reranker for sibling and truncated forms (N059), accent restoration of the keyword before embedding, a different document text. The pre-registered window rerun is a later task.

## Open points and limits (for the PM)

- **Strictness of "at or above the exact-label positives".** Implemented as the highest negative against the lowest exact `s_true` (the user's words, no quantile). Outcome-neutral here: at P10 or P25 of `s_true` the highest negative (0.786) is still above (exact `s_true` sorted: 0.573, 0.612, 0.640, 0.662, 0.668, ..., median 0.746). If the PM wants a quantile rule, it is an added argument.
- **Which classes gate the sibling check** (`CORE_CLASSES`: exact, fold, alias, amb_sibling) is my reading of "sibling top-1 error". Only `pos_fold` produced errors. With `pos_exact` and `amb_sibling` alone, trigger 2 would not fire; trigger 1 still does.
- Cosine-only (no `name_key` gate, no rights or applicability gates); tune set, no held-out split; 86 negatives bound a zero count only to 3.4% (aggregate 95% upper bound).
- Descriptor `embedding_revision: qwen3-embedding-service-2026-09-19` (a service label) is not compared; the model revision in the identity is. The vectors of this run were not compared with a re-embedded snapshot document (the brief limits the run to queries).
- Peak VRAM not measured.

## Files

Tracked (uncommitted, in the worktree): `scripts/retrieval_eval/dense_calibration.py`, `tests/unit/test_retrieval_eval_dense_calibration.py`, `evaluation-data/r3-cosine-calib/queryset-v1.csv`, `tasks/R3_COSINE_CALIB_TASK.md`.
Untracked, ignored: canonical `configs/evaluation/r3-cosine-calib-embed.local.yaml` (the PM may delete it after reading the report; a copy is in the run directory); `runs/retrieval-eval/reports/cosine-calib-v1/`; `runs/retrieval-eval/vectors/56b01f31.../` and `.../fd9e1d7e.../identity.json`.
Scratch kept: `.tmp/cosine-calib/` part-1 CSVs and `work/` scripts (`freeze_queryset.py`, `run_mutants.py`, `analyze_scores.py`, `preflight_identity.py`, `probe_profile.py`). Removed: mutant tree, pytest basetemps, mypy cache, run temp and lease directories, the part-1 copy of this file.
Left because the shell guard allows deletes only under `.tmp/` and `runs/`: an earlier ignored duplicate of the profile in the worktree (`configs/evaluation/r3-cosine-calib-embed.local.yaml`, stale cache path) and the empty directory `.cache/r3-cosine-calib/embedding` in the canonical checkout. Neither is tracked; the PM may delete both.

## Next agent

- Must do: the PM shows the B2 verdict and the curve to the user. Docs once at acceptance (`docs/note/R3-cosine-calibration.md`, N067 row j status "calibration run, B2"); `min_dense_cosine: 0.75` stays untouched in all profiles.
- Must not repeat: the GPU run (same bytes), the mutants, part 1.

## not_run

Full test suite, neighbouring retrieval-eval tests, CI, `name_key`-gate end-to-end measurement, held-out split, re-embedding a snapshot document for runtime parity, peak VRAM sampling, any profile or docs change, commit.
