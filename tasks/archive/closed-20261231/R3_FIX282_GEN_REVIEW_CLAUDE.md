> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R3-FIX-282-B attempt 1 review (opus-fix282-gen-rev, Claude Opus 5.5, effort high)

Scope: `git diff 88ce3fad 01178470` (40 files). Single-pass review (decision 112). Inputs: `tasks/R3_FIX282_GEN_TASK.md`, plan rows B (`tasks/R3_FIX282_PLAN.md`), pre-mortem `.tmp/agy-work/fix282-premortem-g/out/premortem.md` (classes 2, 4, 5), decisions 278, 280, 281, 282.

**Verdict: RETURN** (three P2 findings: F-1 and F-2 violate decisions 278/282a, and F-3 is a failing tracked test; everything else is clean or P3).

## Findings

### F-1 (P2, blocking): the 64-candidate job bound is a product cap relabelled as protocol-bound

- **Where:** `src/image_correction/generation_registry.py:45-49` (`MAX_CANDIDATES_PER_JOB = 64`) and `:490-491` (`resolve_count` raises `JobProtocolBoundError`, `n_exceeds_job_protocol_bound`); `generation_acceptance.py:89-91`.
- **Input:** a job with `n = 65` (e.g. "65 images of a red fox"). **Observed:** 400 `n_exceeds_job_protocol_bound` at admission. **Expected (278, 282a):** a user quantity is refused only by a named capability, feasibility or protocol limit; the rest is queued.
- **Why 64 is not a protocol bound:**
  - No wire or schema outside this repository defines 64. The acceptance models take their bound from this same constant, so the "acceptance models" justification is circular.
  - The base comment that the diff replaces (`generation_acceptance.py:88-90` at `88ce3fad`) said candidates "are bounded by the product limit of the profile". The value is unchanged; only the label changed.
  - The 1 MiB record (`generation_jobs.MAX_RECORD_BYTES`) does not yield 64. Probe P-REC (labelled doubles, `windowed_settings(2)` plus `finished(service, n, seed=10)`): the record is 3,389 B at n=2 and 37,527 B at n=64, about 540 B per candidate and 3.6 % of the bound. Doubles may understate real verdict evidence, but nothing in the code or the task file derives 64 from a measured worst-case record either.
- **Audit D1 condition not met:** "Keep the protocol bound 64 only if named as a wire/schema bound, or remove it." Q1 is open in the task file.
- **Impact:** a user quantity above 64 is refused by a number that no capability, feasibility or protocol limit produces.
- **Minimal fix (either):**
  - Derive the admission bound from `MAX_RECORD_BYTES` and a measured worst-case per-candidate record size (real-shaped verdict and evidence, with a margin), name it as derived, and pin the derivation with a test.
  - Serve `n` above the bound as linked jobs or chunked acceptance.
  - Otherwise the PM needs an explicit user ruling on Q1 that keeps 64; record it as a decision.
- **Bug class:** a product limit relabelled as a protocol or safety literal. **Siblings probed:**
  - `PRODUCT_N_SANITY_BOUND` (the same constant on `n.default`): same class.
  - `MAX_PARALLEL_CALLS = 1024`: a parser bound that is at most `max_concurrent_requests` and never refuses a quantity. Clean.
  - `MAX_GENERATORS = 16`: not a quantity. Clean.
  - Images Edit `_N_TEXT` of 6 digits (999,999): a parser bound, and the deadline refuses first. Clean.
  - The service generation route: see F-2.

### F-2 (P2, blocking): the service Images Generations route (and the `canvas=none` Images Edit path) still refuse `n > request.max_n`

- **Where:**
  - `src/image_correction/image_generation.py:458`: `("n", n, 1, settings.max_n)` gives `inference_setting_out_of_bounds`. It is reached from `editor_service.py:1961` (`POST /v1/images/generations`, via `normalize_generation`).
  - `reference_generation.py:110,302-305`: `canvas=none` parses `n` 1-99, then the same normalization.
  - The refusal is pinned by `tests/unit/test_image_generation.py:137` (`{"n": 3}` is refused).
- **Input:**
  - The pre-mortem's own Input 4.1, `POST /v1/images/generations {"prompt": "A serene mountain lake", "n": 9}` against the dev FLUX.2 service (`request.max_n: 2`, `configs/dev.yaml:1742,1824`). The OpenAI SDK form is `client.images.generate(model=..., prompt=..., n=3)`.
  - **Observed:** 400 `inference_setting_out_of_bounds`.
  - **Expected (282a):** the largest qualified batch per call, with the rest queued and never refused.
  - On the same service, `client.images.edit(..., n=3)` now returns 3 images (D3).
- **The implementer's mapping:** the task file (row 4.1, line 122) maps 4.1 to the jobs-pipeline plan property only. The service route was never swept.
- **Impact:**
  - This is CLAUDE.md section 10's "one image service per model exposing Images Generations and Images Edit": an OpenAI-compatible user-facing surface whose two endpoints now disagree.
  - n above the per-call batch is refused on Generations (and on `canvas=none` references) but looped on Edit. This violates 282a for any direct client.
- **Minimal fix:**
  - On the service route, split `n` into consecutive-seed calls of at most `max_n`, reusing `plan_generation_calls`.
  - Each call stays inside the qualified per-call batch, so the policy and evidence digests are unchanged per call.
  - Run the calls in a deadline-bounded, all-or-nothing loop like `images_edit_many` (504 when the remaining deadline cannot fit the longest finished call; no partial body).
  - Apply the same to `canvas=none`.
  - Replace the pinned refusal test with an n > `max_n` success test and a seed-bound refusal test.
- **Bug class:** a per-endpoint `n` refusal (the D3 class). **Siblings probed:**
  - Images Edit, edit canvas: fixed (D3).
  - Images Edit, `canvas=none`: not fixed.
  - Images Generations service route: not fixed.
  - Jobs API: fixed (D1).
  - The hosted OpenAI-images client (`openai_images_editor.py`): per-call by the external API, out of scope.

### F-3 (P2, blocking): the closed JSON-parser inventory test fails on the new `json.loads`

- **Where:** `src/image_correction/images_edit_endpoint.py:634` (`precision = json.loads(precisions.pop())` in `images_edit_items_response`).
- **Reproduced:** `pytest "tests/unit/test_json_depth.py::test_closed_capability_inventory"` fails. At index 112 the inventory gains `{'file': 'images_edit_endpoint.py', 'function': 'images_edit_items_response', 'parser': 'json.loads', ..., 'bounded': False}`.
- **Expected:** the tracked suite passes. The task file reports green focused runs, but this test was not among them.
- **Impact:**
  - Ubuntu CI on the merge goes red.
  - The closed inventory of unbounded parsers (the depth-bomb gate) gains an unreviewed entry.
  - The parsed text is produced by this code's own `json.dumps`, so there is no exploit; the gate failure is real.
- **Minimal fix:** drop the round-trip and keep the objects, e.g. `seen[json.dumps(p, sort_keys=True)] = p`, then use `next(iter(seen.values()))`. Alternatively, add the entry to the inventory with a written reason. Rerun `test_json_depth.py`.
- **Bug class:** a new parser call site outside the closed inventory. Sibling sweep: no other `json.loads` or `loads_bounded` call is added in the diff (`git diff 88ce3fad 01178470 -- src | rg "^\+.*loads"`).

### P3 (nonblocking; residuals or notes)

| ID | file:line | Note | Suggested action |
|---|---|---|---|
| P3-a | `generation_keyword_gate.py:176,689` | `_CORE_STEMS` keeps a prefix rule (`lack`, `absen`, `except`, `exclud`, `avoid`, `prohibit`, `forbid`, `omit`) as refusal authority. "exceptional", "absentee" and "lackluster" are refused, which fails closed (over-refusal, no false pass). The 282g quote names suffixes and `remov`/`drop`, which are gone. "excluding" is core while "exclude/excluded" are liftable, an inconsistency inside one family. | Already Q4 for the user; record as residual R-F1-STEMS. |
| P3-b | `generation_keyword_gate.py:804-806` | **R-F2 judged acceptable, not P2.** <br>• Probe `.tmp/rev/probes/test_probe_scripts.py`: a planner that types the whole negated phrase as one ENTITY is refused only for English ("Cat without a hat" gives `[]`) and Han ("帽子無しの猫" and "没有帽子的猫" give `[]`). It is admitted for Greek "γάτα χωρίσ καπέλο", Arabic "قطة بدون قبعة", Devanagari "टोपी के बिना बिल्ली", Thai "แมวไม่มีหมวก", Hangul "모자 없는 고양이" and kana "帽子なしの猫". "Три кошки" (a count word) is also admitted. <br>• Not a false pass: the verifier judges the same ledger excerpt, which still holds the negation verbatim, so a hat in the output is checked against "cat without a hat". The effect is a worse reference, not a pass. 282g makes the VLM the authority. <br>• **Semantic widening to record:** at `88ce3fad` the `han` value admitted only 0x4E00-0x9FFF, the range its cue list covers. The same profile value `han` now also admits kana, Hangul, Bopomofo and CJK Extensions A/B (probe: `㐀`, `𠀀` and `ネコ猫` give `None`), with no cue list for them. | Name kana/Hangul explicitly in R-F2 (N083 does); the PM asks the user with Q4. Optional: split `han` into `han`, `kana`, `hangul` so the widening is an explicit profile choice. |
| P3-c | `generation_keyword_gate.py` (casefold) | Greek final sigma is casefolded ("χωρίς" becomes "χωρίσ"), so the embedding query is a non-standard spelling. | Unmeasured retrieval effect; fold only for matching, or note it. |
| P3-d | task file, Qualification hash scope | The list omits `config.py`, which is also in the `embedding_live_smoke`, `gemini_smoke`, `gemini_reference_smoke`, `flux2_private_http`, `images_edit_served_evidence` and `qwen21_qualification` scope lists (rg `"config.py",`); the keyword and retrieval modules are in no scope list. Embedding-smoke and Gemini-smoke evidence are therefore stale too. The plan's GPU round reruns both, so the consequence is unchanged. | Add these to the stale-route list. Per decision 280, the Qwen routes stay unqualified on dev; requalify only the FLUX.2 routes, embedding and the Gemini smoke. |
| P3-e | `generation_registry.py:194,206-211` | `measurement_sha256` is only a 64-hex format. Nothing binds it to a record file, the generator identity or the runtime, so a stale `measured` `seconds_per_call` could refuse jobs (`generation_deadline_infeasible`) after a backend change. | Bind the record digest to `runtime_config_sha256`/identity, or check the record at load. |
| P3-f | `configs/linux-h200.yaml` new `generation_pipeline.correction` block | `max_edit_rounds: 1` (mirrors dev). Decision 282c makes the edit-round maximum default 2 (owner A). `config.py:5033` keeps a hidden source default `max_edit_rounds=1` (pre-existing). | The PM reconciles with A at merge. |
| P3-g | `editor_service.py:1825-1852` | No aggregate memory bound: every finished `EditorResult` (image bytes) stays in memory until all n items finish. Only the deadline bounds it. | Note it, or stream-encode items. |
| P3-h | `generation_pipeline.py:2660-2690` | An overrun or deadline fails every `inflight` call, including calls that finished but were not yet ingested (behind an earlier slow call). Fail-closed, but it discards good images. | Note only. |
| P3-i | `scripts/generation_batch_measure.py:177` | `output.open("xb")` inside `finally`: if the output exists, `FileExistsError` replaces the original exception. | Check existence before any call. |
| P3-j | `configs/dev.yaml`, `configs/linux-h200.yaml` | One comment line exceeds the file's width (style). | None. |

## Review dimensions

| Dimension | Result | Evidence |
|---|---|---|
| 1. Disguised caps (Q1 and every quantity refusal) | **F-1, F-2** | Code inspection; probe P-REC. `generation_deadline_infeasible` uses only a measured `seconds_per_call` (`GeneratorBatchSettings` validator). The Images Edit 504 uses the measured longest item; the parser bounds are clean. |
| 2. Batching D1: seeds, config, queue, residency, failure, order | Clean (P3-h) | Unique consecutive seeds: `plan_generation_calls` property (existing) plus the explore profile. `windowed` ingests `started[0]` in plan order, with cancel and await of every started task in `finally`. One heavy hold per stage; Gemini stays sequential. `test_generation_batch_dispatch.py` (6 tests). Batch status is `provisional` in every profile. |
| 3. Images Edit n > 1 (D3) | Clean (P3-g) | Lazy items, all-or-nothing, seed order, 504 before an item that cannot fit. The identical-bytes `invalid_output` rule is correct: local backends honour seeds, identical bytes mean the seed was ignored, and the rule fails closed. `test_images_edit_n.py`. |
| 4. Negation F1 (282g, R-239) | Clean (P3-a) | Suffix rule and `remov`/`drop` stems removed. Lifting is only for `_LIFTABLE_CUES` inside affirmative ENTITY/ATTRIBUTE spans of a trusted natural-language ledger. Missing offsets or an unknown dependency fail closed with `negation_scope_unproven`; an untrusted ledger gives `ledger_untrusted`. |
| 5. Multilingual F2 | Clean (P3-b, P3-c) | The 22 families match the measured embeddinggemma-2 tokenizer coverage (task file line 24; both cards say "100+ languages"). Cherokee gives `script_unsupported`. Unicode probes: Cyrillic о in "nо hat" gives `negation_cue`; "cаt" gives `script_mixed`; ZWJ/ZWNJ give `control_character`; combining "café", full-width "ｃａｔ" and "cat３" give `compatibility_form`; Thai digit gives `numeral`; Greek+Latin gives `script_mixed`. |
| 6. Evidence binding / hash scopes | Clean (P3-d) | `test_evidence_hash_scopes.py` is in the focused run (result below). Stale: capacity-one, flux-http, gemini-reference, qwen-http, qwen-service, served, embedding-smoke, gemini-smoke. |
| 7. `generation_batch_measure.py` | Clean (P3-i) | Client only: starts no service and loads no model, so there is no VRAM to release (`peak_vram: not_reported`, stated truthfully). Hosted generators are refused (no paid calls). Output is confined to `runs/` via `resolve_project_path`. The import origin is asserted. Seeds are checked against `max_seed` up front; the sweep stops at the first failure and records the code. The record is written in `finally`. Any generator id is accepted; FLUX-only on dev (280) is an operator choice in the GPU round. `test_generation_batch_measure.py`. |
| 8. Configuration audit | Clean (P3-e, P3-f) | `batch` is validated (all fields explicit; `measured` iff digest; `seconds_per_call` only when measured; `parallel_calls` at most `max_concurrent_requests`). It appears in all five profiles. Override and refusal tests: `test_batch_overrides_take_effect`, `test_batch_block_refusals`, `test_removed_n_max_is_refused_with_the_migration_message`, `test_the_configured_scripts_reach_the_keyword_set`. The H200 `correction` block uses the existing validated schema and is golden-pinned. |
| 9. Docs | Clean except F-1/F-2 wording | `docs/generation-pipeline.md`, N083, `configs/README.md`, `docs/editors.md` and the REQUIREMENTS parity row match the code. The docs repeat "64 = protocol bound", which changes with F-1. |
| 10. Tests, explore, mutants | **F-3**; explore and mutants clean | See below. |

## Checks run (canonical `.venv`, `PYTHONNOUSERSITE=1`, PYTHONPATH = worktree `src`, `-p no:cacheprovider`, via `test_slot.py`)

- Import origin: worktree `src` (asserted before the first run).
- Focused suite:
  - Scope: every `tests/` file that imports a touched module (`rg -l` over the 12 changed modules plus `config_factories`), together with `test_config*`, `test_*profile*` and `test_evidence_hash_scopes.py`; 151 files, `-n 2`.
  - Result: **2 failed, 12798 passed, 52 skipped, 4 errors in 1328 s**.
    - `test_json_depth.py::test_closed_capability_inventory`: this diff (F-3).
    - `test_r3_gen_8gb_profile.py::test_example_differs_from_dev_only_in_the_documented_fields`: **pre-existing**. The same dev-vs-example difference exists at `88ce3fad` (`editor.services.{flux2-klein,qwen-image}.http_qualification.output_directory` differ between the two profiles: `20261011-200332` vs `20261011-025305`), so it is not caused by B. The PM should route it separately.
    - The 4 errors are `tests/fixtures/precision_*_probe.py`. My `rg` selection wrongly included these subprocess fixture scripts; they are not test modules.
  - `test_evidence_hash_scopes.py` passed (it was inside the run).
- Hypothesis `--hypothesis-profile=explore` (2000 examples), `-k "property or hyp"` over `test_generation_keyword_scripts.py`, `test_generation_keyword_gate.py`, `test_generation_negation_ledger.py` and `test_generation_registry.py`: **8 passed**.
- Mutants, scratch copy `.tmp/rev/mut` (`src tests prompts configs contracts scripts tasks` only), focused tests, `-n 2`:
  - **M1** (`windowed` ingests in completion order instead of `started[0]`): **killed** by `test_candidates_are_ingested_in_plan_order_when_a_later_call_finishes_first`.
  - **M2** (`images_edit_items_response` identical-digest check disabled): **killed** by `test_the_multi_item_body_refuses_gaps_duplicates_and_single_items` and the identical-candidate test.
  - **M3** (`_accounted` drops `high >= tail`): **killed** by `test_a_negative_short_of_its_segment_end_binds_no_cue`.
- Probes, scratch only and deleted afterwards: P-REC (record bytes) and the F2 script and Unicode probes (26 cases) quoted above.
- not_run:
  - Ruff and mypy: the author ran them and decision 111 forbids a repeat without suspicion.
  - GPU, live and network work: not allowed by the brief.
  - Full suite: worktrees never run it (Ubuntu CI is canonical).
