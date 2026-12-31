> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R3-FIX-282-B: generation pipeline (implementer B)

Agent `opus-fix282-gen` (Claude Opus 5.5, effort high). Worktree `.tmp/worktrees/r3-fix282-gen`, branch `r3-fix282-gen-20261012` from `88ce3fad`. Plan: [R3_FIX282_PLAN](R3_FIX282_PLAN.md) rows marked B. Requirements: R-221, R-216, R-219, R-225, R-226, R-239, R-050. Decisions 247, 250b, 278, 281a, 282a, 282g.

## User words this task implements (verbatim, from DECISIONS_INDEX)

- 278: "ko nên có giới hạn nha tại user thích số lượng nhiêu là do user ý chặn thì system thật sự ko ok"
- 281a: "mấy BE như SGlang với vllm cho generate nhiều ảnh cùng lúc mà sao cần phải làm tuần tự ta"
- 282a: n images: the largest measured backend batch per call, the rest queued, never refused ("A ok"); the dev FLUX batch is measured live ("OK")
- 282g: negation is decided by the VLM, not by word suffixes (-less, -free); reference retrieval supports all languages after a research check of the embedding model ("Tui ok hết nha")
- R-221 source: "Không có tối đa nha chỉ có mặc dịnh là 2 nha"; 224f "Mặc định 2, giới hạn theo máy trong config"
- User demand for this work: "tui muốn clearly khi code" (design before code).

## Progress log (handoff note, kept current)

- 2026-10-12: read plan, three audits, decisions 278-282, registry, admission (`generation_pipeline.py:1299`), per-job generation loop (`:2542`), verification stage (`:2341`), acceptance `_MAX_CANDIDATES` (`generation_acceptance.py:90`), job store record bound (`generation_jobs.py:56` 1 MiB). Pre-mortem file not present yet (polling).
- 2026-10-12 12:10: pre-mortem arrived (`.tmp/agy-work/fix282-premortem-g/out/premortem.md`, Gemini). B items: class 2 (2.4, 2.5 negation), class 4 (4.1-4.5 split n, deadline, cancel, edit n, backpressure), class 5 (5.3 batch VRAM, 5.5 n range), class 6 (I-CONC-3 incomplete never completed), riskiest #3 (lease starvation between sub-batches) and #5.
- Research so far (to go into the evidence table):
  - OpenAI SDK 3.13.0 `image_edit_params.py:76-77` / generate params: `n` "Must be between 1 and 10".
  - diffusers 0.41.0.dev0 `Flux2KleinPipeline.__call__` `num_images_per_prompt=1` (pipeline_flux2_klein.py:625), list of generators accepted; project `flux2_image_backend.py:322-341` batches by per-seed generators.
  - `image_generation_client.py:429` sends `n` for managed_weellm, sglang_diffusion, vllm_omni; N081: vLLM-Omni `max_num_seqs` (diffusion default 1), SGLang batching undocumented on pages read (unconfirmed).
  - Images Edit route: `images_edit_endpoint.py:372-381` refuses `n != "1"` (`n_unsupported`, detail `:555-559`); `images_edit_response` returns one `data` item.
  - F1 is two layers, not one: (a) gate `_word_denial` suffix/stem rule (`generation_keyword_gate.py:624`); (b) `generation_negative_scope` calls the correction module `reviewed_negative_scope` (`reviewed_ledger.py:1178`), whose `_ABSENCE_TAINT` (`:144-151`, `*free|*less`) taints the whole segment (entity excluded `negated`, no reference) and whose `_UNSUPPORTED_DENIAL` (`:132-143`, `lack*`, `except*`, `non`, ...) raises `ledger_negation_unsupported` (whole extraction fails `negation_scope_unproven`, capped). `reviewed_ledger.py` is shared with correction: not edited.
  - F2: both local cards claim "100+ languages" with no enumerated list (embeddinggemma-2 README:17-18,42,259,304 incl. "may not exhibit equal performance across languages"; qwen3-embedding-0.6b README:26,33). Both profiles set `knowledge.embedding_model: null`. Experiment (tokenizer.json only, no weights): multi-letter single-script vocabulary pieces per family. embeddinggemma-2 (262144): LATIN 157945, HAN 15627, CYRILLIC 13153, DEVANAGARI 12488, BENGALI 8872, ARABIC 7915, TAMIL 3376, THAI 1805, MALAYALAM 1391, GREEK 1247, TELUGU 1190, GUJARATI 854, KANNADA 792, HEBREW 736, GEORGIAN 589, ETHIOPIC 496, KHMER 281, SINHALA 245, LAOO 156, MYANMAR 137, ARMENIAN 135, GURMUKHI 50. qwen3 (151669): LATIN 92937, HAN 19059, CYRILLIC 3874, ARABIC 3389, HEBREW 3100, THAI 2289. Gate `_script_refusal` maps only LATIN/HAN and requires HAN letters in 0x4E00-0x9FFF (kana, Hangul refused).
- 2026-10-12: F4 (REQUIREMENTS row 17) and F5 (H200 `correction` block, mode off) done. Design written below. Next: implement D1, D3, F1, F2, script, in that order.
- 2026-10-12: D1 code done: `generation_registry` (no n.max with migration error, `JobProtocolBoundError`, `GeneratorBatchSettings`, `check_deadline_feasible`, `MAX_CANDIDATES_PER_JOB` moved here), `generation_acceptance` imports it, `generation_pipeline._resolve` calls the feasibility check, `_generate` windowed dispatch (`windowed`, `settle`, `_parallel_calls`; finally cancels and awaits every started call), `image_generation.py` comment. Configs: dev, h200 (parallel_calls 2), r3-gen-8gb, qwen-image-2-1, external-sglang: `n.max` removed, a provisional `batch` per defined client, comments rewritten. `tests/config_factories.py`: no `maximum`, `generator_batch_payload`. `test_generation_registry.py` rewritten for n/batch (not yet run). Next: fix `test_generation_jobs_api.py:135,151` and `test_generation_pipeline.py:135` (n 99 now admitted; use 65 -> `n_exceeds_job_protocol_bound`), run focused tests, add windowed-dispatch tests, then D3.
- 2026-10-12: D1 tests fixed (jobs_api, pipeline n=65) and `tests/unit/test_generation_batch_dispatch.py` added (7 pass: width 1/2 peak, plan-order ingest, window partial failure, cancel cancels both started calls + heavy slot free, overrun fails both inflight, measured deadline refusal). Focused run earlier: only the two golden digests fail (re-pin at the end). Seed property already exists (`test_property_chunks_cover_the_range_once_in_order_within_the_per_call_limit`); 429 backpressure exists (`test_generation_jobs_api.py:273`).
- 2026-10-12: D3 code done: `images_edit_endpoint` `_N_TEXT`, `images_edit_count` (`n_invalid`), `images_edit_items` (lazy, seed range check), `images_edit_items_response` (per-item `x_seed`, geometry per item, one precision, identical candidate digests -> invalid_output = design amendment: identical bytes mean seeds not honoured, fail-closed), `_unsupported_detail` removed; `editor_service.images_edit_many` loop (deadline-infeasible 504 before item i>0). Next: D3 tests in `test_images_edit_endpoint.py` (replace `n_unsupported` case by `n_invalid`; add a seeded outcome + per-seed outcomes in `RecordingBackend`), then F1, F2, script, docs.
- 2026-10-12: D3 tests done (`test_images_edit_n.py` new; `test_images_edit_endpoint.py` n cases now `n_invalid`; 57 pass; neighbours 812 pass). Hash-scope probe: `editor_service.py`, `images_edit_endpoint.py`, `image_generation.py` are in capacity-one, flux-http, gemini-reference, qwen-http, qwen-service, served (and flux-service/local-service implementation files); `generation_registry.py` in capacity-one, flux-http, gemini-reference, qwen-http, served; `generation_acceptance.py`, `generation_pipeline.py` none. D3 invalidates edit qualification evidence (requalify in the GPU round).
- 2026-10-12: F1 design amendment (PM decision pending user review, conservative): plan row 7 names the ambiguous classes (`-less`, `-free`, `remov`, `drop`). The suffix/stem rule is deleted (whole-word inflections instead). The ledger-bound lift applies only to the closed liftable class (removal, exclusion, absence and privative whole words: drop, skip, delete, erase, remove, omit, avoid, exclude, lack, prohibit, forbid families, `free`, `less`; `except*`/`excluding` are core cues, never lifted, so attack neg_02 holds), only for a natural-language prompt whose ledger is planner-made (not STRUCTURED), only inside an affirmative ENTITY/ATTRIBUTE span with no NEGATIVE or negative-scope overlap. Core negators (no, not, without, never, contractions, zero words, bigrams, `w/o`, Vietnamese/foreign negators and exclusions such as `trừ`, CJK cues) are never lifted: a planner that types "trừ rượu" as ENTITY still refuses (attack neg_05 kept). Residual R-F1-CJK: `无线耳机`, `不锈钢水壶` stay over-refused (fail-closed). Generation negative scope no longer calls `reviewed_negative_scope`: NEGATIVE paths, overlap, NEGATIVE-declared segments, dependents closure; offsets/structure failures stay `negation_scope_unproven`. The clause screen accounts each cue (inside a NEGATIVE span with a dependency, or lifted as above) instead of refusing any cue in the segment.
- 2026-10-12: F1 code done. Gate: `_LIFTABLE_CUES`, `denial_cues` (key None = never liftable), `CueWaiver`, `cue_waiver=` in `_refusal`/`keyword_refusal`, `waived_cues` in `generation_subject_refusal`/`_is_safe`. `generation_keywords`: `NegationScopeUnprovenError`; own `generation_negative_scope` (structure check, `_located` offsets inside a segment + known deps, NEGATIVE paths, overlap, NEGATIVE-declared segments; amendment: a STRUCTURED-format prompt (tags/JSON/XML) still unions `reviewed_negative_scope` because its declarations are path-wide on ancestor keys; the lift is prose-only anyway); `_CueAccount`/`_accounted` (negative span with dep reaching segment end, or liftable cue in a lift span); `_clauses_screened` accounts cues; `_cue_waiver` (rule-f shape, merged spans); `original_denied_texts`: a segment with an unaccounted cue denies ALL its members (keeps N1 unbound-cue tests), a cue-free segment denies its scope members. `waived_cues` threaded in `GenerationKeywordExtraction`, `GenerationKeyword`, `_candidate_keyword`. Updated tests (282g changes the expected result, not a relaxation): uni_03 ("xe máy" requested), neg_06 (renamed; sleeveless no cue), qty_04 (sky requested from the original), n1 bystander ("a kitchen" requested). Attack file 74 pass. Next: gate tests (sleeveless/sugarfree parity), new F1 tests + property, then F2.
- 2026-10-12: F1 tests done: `test_generation_negation_ledger.py` (new), gate tests (sleeveless/stainless/wireless/removable admitted; parity property scoped: only glued `*free`/`*less` left to the ledger). F1 amendment 2 (PM decision pending user review, conservative): explore-profile Hypothesis found `absen` admitted after the stem rule was deleted; the reviewed stems 282g did not name (`lack`, `absen`, `except`, `exclud`, `avoid`, `prohibit`, `forbid`, `omit`; `_CORE_STEMS`, safety-bound) stay cues that nothing lifts for any derivation outside the whole-word lists ("exceptional", "absentee", "lackluster" over-refused as before); only `remov*`, `*less`, `*free` (named in 282g) go to the ledger. Gate docstring rules 1-2 and provenance updated.
- 2026-10-12: F2 code done. Gate `KeywordScript` = 22-family allowlist (safety-bound), `_FAMILY_SCRIPT` derived (LAOO -> lao), `_script_refusal` trusts the single family (Latin keeps `_LATIN_RANGES`; HAN incl. kana/Hangul). `config.py` Literal mirrors it (import would be circular; parity test pins), `max_length=22`, docstring. Profiles dev, H200, r3-gen-8gb, qwen-image-2-1, external-sglang list all 22. Tests: `test_generation_keyword_scripts.py` (new, 35 incl. property both directions and a non-default override through `keyword_gate`/`build_generation_keyword_set`), gate test kana now admitted under han (design), `cherokee`/`LATIN` refused, config tests updated. Residual R-F2: non-Latin non-CJK scripts and kana/Hangul have no lexical negation, number-word, image-noun or deixis lists (ledger only); ZWNJ/ZWJ spellings refused `control_character` (over-refusal). Digits of every script still refuse `numeral`. Focused run (generation/edit/config files) 4187 pass before F2 test updates; remaining expected fail: golden digests. Next: re-pin golden digests, batch measurement script, docs (N078, new note N083 + index, configs/README, generation-pipeline), Ruff/mypy, mutants, audit, cleanup.
- 2026-10-12: golden digests re-pinned (dev `d58e3ce8...`, H200 `22c25fdd...`). `scripts/generation_batch_measure.py` written (not run: live): sequential n sweep 1..`request.max_n` (or `--max-n`), stop at first failure with its code, optional `--parallel` concurrent probe at the largest passing n (<= `max_concurrent_requests`), seeds checked up front against `max_seed`, plain transport (`with_enhancer=False`), record `generation_batch_measurement_v1` with runtime-config digest, identity, per-call request/seconds/hashes, `peak_vram: not_reported` (the protocol does not report it), sha256 printed. `tests/unit/test_generation_batch_measure.py` (6 pass, labelled double). Next: docs, Ruff/mypy, mutants, audit, cleanup.
- 2026-10-12: docs done: N078 n rows superseded (lines 24, 48, 83, 184, 233, 257, 292), new `docs/note/N083-generation-n-batching-negation-scripts.md` + index row, `docs/generation-pipeline.md` (n, keywords sections), `configs/README.md` (FIX-282 key table + refusals), `scripts/README.md` (measure script). Next: Images Edit doc check for n, Ruff/mypy on changed files, mutants (list in summary), task-file audit/change table/hash scope/not_run/labels, delete `.tmp/fix282-gen/`.
- 2026-10-12: `docs/editors.md` n rule rewritten; Ruff (check + format) and mypy (12 source files) clean; focused run 935 pass on the final source bytes. Mutants: 10 run, 7 killed at first, 3 survivors (M1, M3, M8) killed by 3 added tests (see Mutants). Task complete; handoff below.

## Research evidence

| Source and version | Raw or summary | Finding | Evidence class |
|---|---|---|---|
| `.venv` openai 3.13.0 `types/image_generate_params.py`, `image_edit_params.py:76-77` | summary | `n`: "Must be between 1 and 10" (docstring; hosted-API rule, not SDK validation) | documented |
| `.venv` diffusers 0.41.0.dev0 `pipeline_flux2_klein.py:625` | summary | `Flux2KleinPipeline.__call__(num_images_per_prompt=1, generator=...)`; a generator list is accepted | code inspection |
| `src/image_correction/flux2_image_backend.py:322-341` | summary | the FLUX listener batches a call by one generator per seed (`seed + i`) | code inspection |
| `image_generation.py:218-223` | summary | per-call `max_n` le=8 mirrors the worker batch protocol (`MAX_BATCH_ITEMS`); it is in the request `policy_digest` (qualification-bound) | code inspection |
| `image_generation_client.py:429`; N081 | summary | `n` is sent for managed_weellm, sglang_diffusion, vllm_omni; vLLM-Omni `max_num_seqs` (diffusion default 1); SGLang batching not documented on the pages read | code inspection; documented (N081); unconfirmed (SGLang) |
| `images_edit_endpoint.py:372-381,487-538`; `editor_contracts` | summary | Images Edit refuses `n != 1`; `EditorResult` holds one candidate; no editor backend takes a multi-candidate edit | code inspection |
| `generation_acceptance.py:88-90`; `generation_jobs.py:56` | summary | candidates per job are bounded at 64 (acceptance models) and the job record at 1 MiB | code inspection |
| `generation_keyword_gate.py:614-633`; `reviewed_ledger.py:132-151,1178`; `generation_keywords.py:141-154` | summary | F1 has two lexical layers (gate suffix/stem; reviewed-scope taint and unsupported-denial raise) | code inspection, reproduced in AUDIT-GEN F1 |
| `models/embeddings/embeddinggemma-2-914f7f8.../README.md:17-18,42,259,304` | raw: "understands 100+ languages", "over 140 languages", "may not exhibit equal performance across languages" | multilingual, no enumerated list | documented (model card) |
| `models/embeddings/qwen3-embedding-0.6b-97b0c61.../README.md:26,33` | raw: "support for over 100 languages", "Supported Languages: 100+" | multilingual, no enumerated list | documented (model card) |
| both `tokenizer.json` (no weights), `knowledge_unicode` Unicode 15.0.0 families | summary (counts above) | per-script vocabulary coverage; embeddinggemma-2 covers 22 families with >= 50 multi-letter pieces, qwen3 6 (others byte-fallback) | experiment (tokenizer only; retrieval quality not measured) |

## Design (written before code; implement exactly this)

### Invariants (fail-closed allowlist)

- I-N1: a request is refused only by a named limit: `inference_setting_out_of_bounds` (wire/seed range), `n_exceeds_job_protocol_bound` (protocol: one job holds at most `MAX_CANDIDATES_PER_JOB` = 64 candidates, the acceptance and 1 MiB record bound), `generation_deadline_infeasible` (feasibility, only from a MEASURED per-call time), `generation_queue_full` (429, job backpressure), `cloud_budget_exhausted` (paid budget). No profile `n.max`.
- I-CONC-1: seeds of one job are exactly `range(S0, S0+n)`, each once, each call holding a consecutive run of at most the generator's per-call `max_n`.
- I-CONC-2: a local job holds its heavy slot (host GPU lease) for its whole generation stage; sub-batches never release it in between.
- I-CONC-3: `n_delivered < n_requested` always caps `n_incomplete` (never passes); candidates are stored in plan order regardless of completion order.
- I-CONC-4: cancel, stage overrun or job deadline cancels every outstanding call; launched calls not ingested count as failed seeds; nothing keeps running.
- I-EDIT-1: Images Edit `n > 1` returns exactly n items in seed order `S0..S0+n-1` from one plan, one mask and one source; any failed item fails the whole request (no partial body).
- I-NEG-1: a word is a negation detector only as a closed whole-word cue (no suffix, prefix or stem rule); a detector hit passes only when the trusted ledger accounts for it (inside a NEGATIVE span with a dependency, or inside an affirmative ENTITY/ATTRIBUTE span with no negative overlap); otherwise `negation_scope_unproven`.
- I-NEG-2: generation negative scope comes from the ledger's NEGATIVE requirements and dependencies (VLM-decided), never from the reviewed lexical taint.
- I-SCR-1: a keyword is admitted only if all its letters belong to one configured script family from the code allowlist; any other letter is `script_unsupported`, mixed families `script_mixed`.

### D1 config keys (`generation_pipeline`)

| Key | Type, default | Validation | dev / H200 |
|---|---|---|---|
| `n.default` | int 1..64, required | unchanged | 2 / 2 |
| `n.max` | REMOVED | a profile declaring it gets a migration error (decision 278) | removed |
| `generators.<id>.batch` | block, required when `client` is defined, absent for a reserved slot and Gemini | `extra=forbid`, every field explicit | below |
| `batch.status` | `provisional` or `measured` | `measured` needs `measurement_sha256` (64 hex); `provisional` needs it null | provisional / provisional |
| `batch.measurement_sha256` | hex or null | as above | null |
| `batch.parallel_calls` | int 1..1024 | <= `client.max_concurrent_requests` | 1 (one 8 GB GPU) / 2 |
| `batch.seconds_per_call` | float > 0 or null | non-null only when `measured` (no refusal from a guess) | null / null |

The per-call batch size stays `client.request.max_n` (qualification-bound, `le=8` worker protocol); the measurement script reports the largest fitting batch and its seconds per call, and the PM sets `max_n`, `status: measured`, `measurement_sha256`, `seconds_per_call`.

### D1 data flow

1. Admission (`_resolve`): `resolve_count`: absent gives `n.default`; non-int or < 1 gives `inference_setting_out_of_bounds`; > 64 gives `n_exceeds_job_protocol_bound` (400, numbers-only detail). `plan_calls` checks the seed range. Feasibility: if `seconds_per_call` is set, `ceil(len(calls) / parallel_calls) * seconds_per_call > deadlines.generation_seconds` gives `generation_deadline_infeasible` (400, numbers-only detail). Otherwise no image-count refusal. Queue backpressure stays per job (`generation_queue_full`).
2. Generation stage (`_generate.loop`): one heavy hold. Cloud (Gemini) or `parallel_calls == 1`: the existing sequential loop. Otherwise a window of `parallel_calls` call tasks; results are ingested strictly in plan order (await call i, ingest, launch the next) so indexes and resume progress stay deterministic. `inflight` holds every launched, not-ingested call. A `finally` cancels and awaits every outstanding task. Overrun and deadline handling mark all of `inflight` failed (existing code generalised to many calls).
3. Completion: unchanged `CAP_N_INCOMPLETE` rule.

### D3 Images Edit `n`

- `images_edit_count(fields)`: absent gives 1; `[1-9][0-9]{0,5}` (parser bound) else `n_invalid` (400). The `("n","1")` refusal is removed.
- `images_edit_items(request, n)`: n == 1 returns `(request,)` unchanged (the n=1 wire is byte-identical). n > 1: base seed = the request seed, else a fresh `secrets.randbelow` base; `base + n - 1 > _MAX_SEED` gives `seed_invalid`; item i = same request with `request_id` `<id>-<i>` and `seed = base + i`.
- Route: the bounded loop (no editor backend takes a multi-candidate edit, so there is no backend batch to use). Before item i > 0, if the remaining deadline is below the longest finished item, answer 504 `edit_deadline_infeasible` (frees the GPU early). Any non-completed item answers its failure status; the body is never partial.
- Response for n > 1: `data` in seed order, each item `{"b64_json", "x_seed"}` plus its own `x_qwen_geometry_record` when the contract requires one; a top-level `x_torch_execution_precision` must be identical across items, else 500 `invalid_output`.

### F1 negation (VLM decides)

- Gate: delete `_PRIVATIVE_SUFFIXES` and the `_NEGATION_STEMS` prefix rule; replace the stems by closed whole-word inflections (except, excepting, excluding, exclude(s/d), lacking, lack(s), remove(s/d), removing, removal, omit(s/ted/ting), avoid(s/ed/ing), ...). CJK substring cues stay (a cue character is a word there) but are subject to the same accounting.
- Generation negative scope (`generation_keywords`): own function from ledger NEGATIVE requirements, their dependency paths, overlap, NEGATIVE-declared segments and the dependents closure; prose never calls `reviewed_negative_scope` (amendment: a tags/JSON/XML prompt still unions it, conservative, since its declarations are path-wide; correction module left unchanged). Structural or offset failures still give `negation_scope_unproven`.
- Accounting waiver: a detector span is waived only inside an affirmative ENTITY/ATTRIBUTE span with exact offsets, no NEGATIVE or negative-scope overlap (e.g. "drop earrings"); a cue inside a NEGATIVE span with a dependency is accounted as today. Zero/quantity cues are never waived. The waiver is threaded like `waived_numbers` into `keyword_refusal` and the roster subject check.

### F2 scripts

- `KeywordScript` = code allowlist of families with documented multilingual support and measured tokenizer coverage: latin, han (all HAN-family letters incl. kana, Hangul, Bopomofo), cyrillic, greek, arabic, hebrew, devanagari, bengali, tamil, thai, malayalam, telugu, gujarati, kannada, georgian, ethiopic, khmer, sinhala, lao, myanmar, armenian, gurmukhi. Any other family stays `script_unsupported`. The HAN range check is the family table, not 0x4E00-0x9FFF only.
- Profiles list every allowlisted script. Lexical detectors exist only for Latin (English, Vietnamese) and CJK; other scripts rely on the ledger alone (282g), recorded as residual R-F2.

### Batch measurement script

`scripts/generation_batch_measure.py` (live, NOT run here): for a configured generator id, call the qualified endpoint with n = 1, 2, ... up to the worker bound, recording per-call seconds, peak VRAM (from the service's own metadata if reported, else `not_reported`), success or the exact failure code; stops at the first failure; writes a JSON record (profile digest, generator identity, runtime, sizes, steps, results, largest passing n) under `runs/batch-measure/`, exit 1 on any setup failure. Runtime-neutral (managed_weellm now, sglang_diffusion or vllm_omni later on Vast).

### Open questions (recommended answers)

- Q1: closed by attempt 2 (fix 1): one job holds up to `MAX_CANDIDATES_PER_JOB` = 10,000 candidates (the candidate route's 4-digit index); linked jobs were rejected (each would plan, verify and select separately).
- Q2: Commit conflict: the brief says commit on the branch, the footer forbids `.git` writes. Chosen: no git writes (footer security rule wins); the PM commits.
- Q3: Images Edit `n` items could use the editor micro-batcher (`max_batch_size`) by submitting the items concurrently. Deferred: each item takes a service admission slot, so concurrent callers would be refused `overloaded`. Recommended: a later task reserves n admission slots when the capability is batched.
- Q4 (PM decision pending user review): F1 as amended in attempt 2 (whole-word cues only, `_CORE_STEMS` removed; core negators, exceptives, contractions, zero words and CJK runs never lifted by role, `NEVER_LIFTED_REASONS`) and the D3 identical-bytes `invalid_output` rule are conservative readings of 282g/282a; content homographs are residual R-F4.

## Pre-mortem mapping (Gemini pre-mortem, B items; attempt-1 tests)

| Item | Test |
|---|---|
| 2.4, 2.5 negation by suffix / ledger | `test_generation_negation_ledger.py` (all 26, incl. property `test_property_a_full_waiver_lifts_only_the_liftable_class`); `test_generation_retrieval_attacks.py` neg_01-06, uni_03, qty_04 |
| 4.1 split n into calls, seeds once | `test_property_chunks_cover_the_range_once_in_order_within_the_per_call_limit` (existing); `test_candidates_are_ingested_in_plan_order_when_a_later_call_finishes_first` |
| 4.2 job deadline across calls | `test_generation_split_batches_respect_job_deadline_across_calls`; `test_deadline_feasibility_refuses_only_on_a_measured_time`, `..._matches_waves_times_seconds` |
| 4.3 cancel mid batch | `test_cancellation_mid_batch_aborts_every_started_call_and_releases_the_gpu_lease` |
| 4.4 Images Edit n | `test_images_edit_n.py` (10, incl. property `test_property_n_is_a_canonical_positive_decimal_or_n_invalid`) |
| 4.5 backpressure | `test_generation_jobs_api.py:273` (existing 429) |
| 5.3 batch VRAM | not testable on CPU: the measured `max_n` comes from `scripts/generation_batch_measure.py` (live, not_run) |
| 5.5 n range | attempt 2: `test_generation_n_bound.py` (65 served in one job; 10,001 -> `n_exceeds_request_parser_bound`); `test_n_default_override_takes_effect_and_large_n_is_admitted` |
| I-CONC-3 incomplete never completes | `test_a_failed_call_in_the_window_fails_only_its_own_seeds`; `test_a_stage_overrun_fails_every_call_in_flight_and_keeps_finished_ones` |
| Riskiest #3 lease starvation between sub-batches | `test_parallel_calls_bound_the_calls_in_flight` (one heavy hold for the stage; I-CONC-2) |
| Riskiest #5 scripts | `test_generation_keyword_scripts.py` (35, property both directions) |

## Change table

| File | Change |
|---|---|
| `generation_registry.py` | `n.max` removed (migration error); `GeneratorBatchSettings`; `JobProtocolBoundError`, `MAX_CANDIDATES_PER_JOB` (moved from acceptance); `check_deadline_feasible` |
| `generation_acceptance.py` | imports `MAX_CANDIDATES_PER_JOB` |
| `generation_pipeline.py` | feasibility check at `_resolve`; windowed dispatch (`windowed`, `settle`, `_parallel_calls`) |
| `image_generation.py` | comment (per-call `max_n` is the batch, not a product cap) |
| `images_edit_endpoint.py`, `editor_service.py` | D3: `images_edit_count`, `images_edit_items`, `images_edit_items_response`, `images_edit_many` bounded loop, 504 `edit_deadline_infeasible` |
| `generation_keyword_gate.py` | F1: stem/suffix rule removed, `_LIFTABLE_CUES`, `_CORE_STEMS`, `denial_cues`, `CueWaiver`; F2: 22-family `KeywordScript`, `_FAMILY_SCRIPT` |
| `generation_keywords.py` | F1: own `generation_negative_scope`, `_CueAccount`, `_accounted`, `_cue_waiver`, `waived_cues` |
| `generation_references.py`, `generation_retrieval.py` | `waived_cues` threaded to the roster subject check |
| `config.py` | `keyword_scripts` Literal mirror (22) |
| configs: dev, linux-h200, r3-gen-8gb, qwen-image-2-1, external-sglang | `n.max` removed; provisional `batch` per defined client; 22 scripts; H200 `correction` block (F5) |
| `tasks/REQUIREMENTS.md` | F4 (row 17) |
| `scripts/generation_batch_measure.py` | new live measurement script |
| docs | N078 superseded rows, N083 + index, `generation-pipeline.md`, `editors.md`, `configs/README.md`, `scripts/README.md` |
| tests | 5 new files, 9 updated; golden digests re-pinned (dev `d58e3ce8...`, H200 `22c25fdd...`) |

## Tests (focused; `$SLOT`, `-n 2 -p no:cacheprovider`)

- Final source bytes: 15 files, 935 passed (keyword_gate 385, negation_ledger 24, keyword_scripts 35, retrieval_attacks 74, retrieval 69, references 70, retrieval_config 63, registry 81, pipeline 17, jobs_api 36, plus batch_dispatch, batch_measure, images_edit_n, images_edit_endpoint, golden). After the mutant-killing tests: negation_ledger + batch_measure 34 passed.
- Earlier broad focused run (generation/edit/config files): 4187 passed, before the F2 test updates and golden re-pin (both since fixed).
- Explore profile (`--hypothesis-profile=explore`) on the new properties: 5 passed.
- Ruff check + format: clean on every changed Python file. mypy: no issues in 12 source files.

## Mutants (decision 110; `.tmp` runner, focused tests, restore verified by sha256)

| Mutant | Result |
|---|---|
| M1 `_accounted` drops `high >= tail` | survived, then killed by `test_a_negative_short_of_its_segment_end_binds_no_cue` |
| M2 `_lifted` drops `key is not None` | killed |
| M3 `_cue_waiver` drops `words -= refused` | survived, then killed by `test_a_word_lift_needs_every_occurrence_lifted` |
| M4 `_script_refusal` latin branch -> `== "han"` | killed |
| M5 `_CORE_STEMS` condition disabled | killed |
| M6 `LAOO` -> `LAO` | killed |
| M7 measure `break` -> `continue` | killed |
| M8 `seeds_needed` `parallel > 1` -> `> 2` | survived, then killed by `test_seeds_never_repeat_and_match_the_upfront_count[2-18]` |
| M9 deadline `>` -> `>=` | killed |
| M10 dispatch window width -> 1 | killed |

## Configuration audit

Configuration impact: new `generation_pipeline.generators.<id>.batch` block; `n.max` removed; `retrieval.keyword_scripts` widened to 22 families. No model, device or path changes.

| Key | Config path | Validation | Example/profile | Override or failure test | Literal class |
|---|---|---|---|---|---|
| `n.default` | `generation_pipeline.n.default` | int 1..10000 (attempt 2), `extra=forbid` | dev 2, H200 2, r3-gen-8gb, qwen, sglang | `test_n_default_override_takes_effect_and_large_n_is_admitted` (3); refusals `:399-404` | configurable |
| `n.max` | removed | migration error | removed from every profile | `test_removed_n_max_is_refused_with_the_migration_message` | n/a |
| `batch.status` / `measurement_sha256` | `generators.<id>.batch` | measured needs 64-hex digest, provisional needs null | provisional everywhere | `test_batch_block_refusals`, `test_batch_overrides_take_effect` | configurable |
| `batch.parallel_calls` | same | 1..1024, <= `client.max_concurrent_requests` | dev 1, H200 2 | `test_batch_overrides_take_effect`; `test_parallel_calls_bound_the_calls_in_flight` | configurable |
| `batch.seconds_per_call` | same | > 0, only when measured | null | `test_deadline_feasibility_refuses_only_on_a_measured_time` | configurable |
| `batch` presence | same | required iff `client` defined | every defined client | `test_batch_is_required_exactly_with_a_defined_client` | configurable |
| `keyword_scripts` | `generation_pipeline.retrieval.keyword_scripts` | Literal of 22, unique, >= 1 | 22 in all five profiles | `test_the_configured_scripts_reach_the_keyword_set`; `test_generation_retrieval_config.py:300-303` | configurable (values: safety-bound allowlist) |

Retained literals: safety-bound `_LIFTABLE_CUES`, `_CORE_STEMS`, `_LIFT_CONTAINERS`, `KeywordScript` (closed fail-closed allowlists); protocol-bound `MAX_CANDIDATES_PER_JOB` (64 in attempt 1; 10,000 since attempt 2, see below), `_N_TEXT` parser bound (6 digits), `_FAMILY_SCRIPT` (Unicode family names), `RECORD_SCHEMA`; artifact/protocol-bound `request.max_n le=8` (worker `MAX_BATCH_ITEMS`); test-only doubles and fixture values. No `defect` literals found.

## Qualification hash scope

- `editor_service.py`, `images_edit_endpoint.py`, `image_generation.py`: in capacity-one, flux-http, gemini-reference, qwen-http, qwen-service and served (also the flux-service/local-service implementation files). `generation_registry.py`: capacity-one, flux-http, gemini-reference, qwen-http and served. `generation_acceptance.py`, `generation_pipeline.py`: none.
- Consequence: the existing Images Edit and generation qualification evidence is stale; D3 changes the wire for n > 1. Requalify in the GPU round.

## Residuals

- R-F1-CJK: CJK compounds holding a cue character (`无线耳机`, `不锈钢水壶`) stay over-refused.
- R-F2: non-Latin, non-CJK scripts and kana/Hangul have no lexical negation, number-word, image-noun or deixis lists; they rely on the ledger alone. An untyped Cyrillic negation the planner misses is admitted (`test_an_untyped_cyrillic_negation_is_admitted_residual`), so ledger quality decides. ZWNJ/ZWJ spellings are refused `control_character`. Per-script retrieval quality is unmeasured.
- H200 `parallel_calls: 2` times concurrent heavy jobs can hit `overloaded` until it is measured.
- N083 note number: implementer A may also use N083; the PM checks for a collision at integration.

## not_run

- Live batch measurement (`scripts/generation_batch_measure.py`): live GPU and endpoint; dev FLUX.2 on the user's server.
- GPU requalification of Images Edit and generation endpoints (hash scope above).
- Per-script retrieval quality with a real embedding model (both profiles set `knowledge.embedding_model: null`).
- Ubuntu CI full suite (PM, after integration). Windows dispatch: PM at feature completion.

## Attempt 2 (opus-fix282-gen2; fixes the full review list)

Inputs: Opus review `.tmp/worktrees/r3-fix282-gen-rev/tasks/R3_FIX282_GEN_REVIEW_CLAUDE.md`, Gemini review `.tmp/agy-work/fix282-gen-review-g/out/review.md`, brief fix list 1-7.

### Progress log (attempt 2)

- 2026-10-12: read task file, both reviews, decisions 278/282. Fix-1 design analysis: a job is "best of n" (plan, retrieve, enhance once; verify all n; select ONE; correct it). Linked child jobs would each plan, verify and select separately (different ledgers, several deliverables) = a semantic change, so rejected. Chosen: lift the per-job bound inside one job; the only count bound left is the wire bound of the candidate route (`generation_jobs_api` candidate index is at most 4 digits, so indexes 0..9999, n <= 10000); the job record bound grows with n from a measured worst-case per-candidate record size. Next: measure per-candidate record bytes, implement fix 1, then 2, 3, 4, 5, 6.
- 2026-10-12: probe (scratch, doubles) record JSON per requested seed: fail 550.6 B, resume 649.4 B (n=2: 3,389/3,907 B; n=64: 37,528/44,170 B).
- Fix 1 DONE (tests green): `generation_jobs` owns `CANDIDATE_INDEX_DIGITS = 4`, `MAX_CANDIDATES_PER_JOB = 10**4`, `RECORD_BYTES_PER_CANDIDATE = 4096`, `MAX_RECORD_BYTES = 1 MiB + MAX x reserve`; registry imports it, `RequestParserBoundError` (`n_exceeds_request_parser_bound`) replaces `JobProtocolBoundError`; route digit check uses the constant; `generation_resume._MAX_ITEMS = MAX_CANDIDATES_PER_JOB` (sibling); acceptance comment; depth-inventory reason text; tests: new `tests/unit/test_generation_n_bound.py` (bounds tied, n=65 served via API with index 64 addressable, record slope <= reserve/2), registry/jobs_api/pipeline/resume tests updated (10_001 refused, 65 and 4096 admitted, 10000-seed progress doc parses).
- Fix 3 DONE: `images_edit_items_response` keeps precision objects in a dict keyed by canonical text (no `json.loads`).
- Fix 5 DONE: example mirrors EVERY dev evidence rebind of 88ce3fad (output_directory plus all capability/concurrency/http evidence path+sha pairs outside the documented flux listener fields); the test demands full equality, so output_directory alone still failed. `test_r3_gen_8gb_profile.py` 6 passed. dev.yaml untouched.
- Fix 2 design: new `normalize_generation_calls` in `image_generation` (n checked against the route parser bound, then split into per-call requests with consecutive seeds by the shared splitter moved from the registry; `plan_generation_calls` delegates); service route and `canvas=none` path run the calls through one shared deadline-bounded all-or-nothing loop with `images_edit_many`. Next: fix 2, then 4, 6, docs, checks.
- Fix 2 code DONE: `image_generation` gains `ROUTE_N_PARSER_BOUND = 999_999` (six-digit form grammar, protocol-bound), `generation_deadline_infeasible` (504), `GenerationCall`/`plan_generation_calls` (moved from the registry, re-exported there), `normalize_generation_calls`, `generation_calls_response` (one call = unchanged body; several = `generation.calls`, merged hashes, seed-gap check). `reference_generation.build_reference_generation_calls` replaces `build_reference_generation_request` (`_N_TEXT` widened to 6 digits; the client `_request` stays per-call: the job pipeline splits before it). `editor_service._run_items_in_order` (+ `_ItemsDeadlineInfeasible`, `_ItemRefused`) is shared by `images_edit_many`, the generations route and `canvas=none`. Tests: new `tests/unit/test_generation_route_split.py`; `test_reference_generation.py` builder split test, n bounds (`1000000` n_invalid, `94` seed range), listener `canvas=none` n=9 cases (must live there: conftest precision ownership list); `test_image_generation.py` `n: 3` refusal row removed (split test covers it, per-call refusal kept). Open: the in-process FLUX core is single-use, so the listener n=9 test needs a fresh core per worker start.
- Fix 2 GREEN: labelled `FreshChildFlux` double (`__class__` swap, `unload` resets `_inference_consumed`) gives a fresh core per load; 11 `canvas_none` tests pass.
- Fix 4 code (in progress): `_CORE_STEMS` and the stem line removed; `_word_cue` returns (code, liftable), liftable only when every list naming the word allows it. Never lifted by role (`NEVER_LIFTED_REASONS`): core negators, privative/exceptive words, contractions (English, foreign, marked `không chẳng chưa đừng chớ chả trừ` + accented foreign), zero words/numerals, all exceptive bigrams (+ new `rather than`), `w/o`, unprovable letter, CJK runs. Liftable added: non rather missing deny* ban* negative(s) negation exclusion(s) unwanted undesired absent absence(s) excepts excepted exception(s); foreign homographs sin salvo menos personne pas non nee mai ni ne nem nao ga; unmarked Vietnamese except ko/hok; marked não né vắng thiếu cấm tránh xóa xoá bỏ khỏi miễn ngoại. Reason for keeping exceptives never-lifted: ATK-NEG-05 ("trừ rượu" typed ENTITY) must stay refused; content homographs (sans serif, minus sign, không gian, thuốc trừ sâu, save for later) = residual R-F4. Next: update tests (`test_unnamed_reviewed_stems...`, negation_ledger trừ rows), Hypothesis properties, then fix 6/7, docs, checks, mutants.
- Fix 4 GREEN: gate/ledger/retrieval/keyword tests 886 passed + 1 xfail-fixed; explore-profile properties 6 passed.
- P3-c DONE: the embedded query is `knowledge_auto_bundles.normalize_ingress_text` (the gate only matches). `_caseless` keeps ς where Final_Sigma holds (probe via `str.lower` on capital Σ; length guard); id bumped to `nfc-blank-space-drop-ignorable-casefold-final-sigma-v3` (threshold set stamped per bundle from the constant, so no stored artifact goes stale; a v2 peer is refused by the Literal). Tests in `test_knowledge_auto_bundles.py` (parametrized, Hypothesis caseless property, all-code-point alignment check). 550 passed.
- P3-e DONE: `batch.measured_binding_sha256` (required iff measured) must equal `batch_measurement_binding(client)` = digest of runtime, base_url, identity, request block; the script writes it into the record; all 8 batch blocks in 5 profiles + `config_factories`. Tests: registry stale (4 cases) + transport-limit-unbound + refusals.
- P3-i DONE: the script reserves the record with `open("xb")` before building the client. Tests: existing file refused with 0 clients built; non-GenerationError keeps its own exception and the record still holds the binding.
- Kana/Hangul: documented truthfully (HAN family admits kana, Hangul, Bopomofo, Ext up to U+323AF; Han-only CJK cue list; R-F2), no split.
- Docs DONE: generation-pipeline.md, configs/README.md, scripts/README.md, editors.md, N078, N083, note index, dev.yaml comment.
- Focused run 1 (61 files): 4091 passed, 18 failed: goldens (re-pinned dev `73074db1...`, H200 `52516a0a...`); hash scopes widened because generation_registry imported generation_jobs (TYPE_CHECKING closure pulls 4 modules) -> moved CANDIDATE_INDEX_DIGITS/MAX_CANDIDATES_PER_JOB to image_generation.py (re-exported by generation_jobs), scopes unchanged; attempt2 record-bound test used a 1.2 MB blob, now MAX_RECORD_BYTES + 1. Rerun of 11 files: 643 passed.
- Explore profile: `test_the_gate_refuses_everything_the_correction_denylists_refuse_property` failed at seed 6 on 'изображение'. Root cause (bug class: the gate's copy of a correction denylist): attempt 1 admitted Cyrillic keywords but never copied `auto_reference_safety._RAW_IMAGE_NOUNS` (Russian). Sweep of every correction denylist set against the gate: exactly the 11 Russian words were missing. Fixed with `_RUSSIAN_IMAGE` (safety-bound, every case form of the 5 lemmas) on both the subject and the token path; tests below. Seed 6 rerun: 374 passed; explore seeds 11, 12, 13: 17 passed each; gate-dependent suites 1277 passed.
- Ruff/mypy (once): 20 Ruff findings and 1 mypy error fixed (exception names `_ItemsDeadlineInfeasibleError`/`_ItemRefusedError`, PEP 695 parameters, sorted `__all__`, list literal, Greek fixtures `noqa: RUF001`, `generation_acceptance` imports the bound from `image_generation`). Focused rerun 1392 passed.
- Mutants: 9 run; M1 survived (data-equivalent today), killed by a new tracked test; M7 survived only on the wrong test selection, killed by `test_generation_registry.py`.

### Fixes and tests (attempt 2)

| Finding | Fix | Tracked tests |
|---|---|---|
| 1 n bound | one job holds up to `MAX_CANDIDATES_PER_JOB` = 10,000 (`image_generation`, the candidate route's 4-digit index); record bound grows by `RECORD_BYTES_PER_CANDIDATE`; `n_exceeds_request_parser_bound`; Q1 closed | `test_generation_n_bound.py` (3); registry `test_n_above_the_former_job_bound_is_admitted`, `test_n_above_the_request_parser_bound_is_refused_by_name`; jobs_api, pipeline, resume updates; cancellation: attempt-1 `test_cancellation_mid_batch_aborts_every_started_call_and_releases_the_gpu_lease` |
| 2 route split | `normalize_generation_calls` + `generation_calls_response` (seed-gap check); `editor_service._run_items_in_order` shared by generations, `canvas=none` and `images_edit_many`; 504 `generation_deadline_infeasible` | `test_generation_route_split.py` (11, incl. property); `test_reference_generation.py` builder split, listener `canvas=none` n=9 and seed-range refusal |
| 3 depth inventory | precision objects keyed by canonical text, no `json.loads` | `test_json_depth.py` inventory; `test_images_edit_n.py:187` |
| 4 negation cues | whole words only, `_CORE_STEMS` removed, never-lifted by role (`NEVER_LIFTED_REASONS`) | `test_generation_keyword_gate.py` (whole words, 2 properties, never-lifted reasons, list-conflict test); `test_generation_negation_ledger.py` (3) |
| 5 8 GB example | mirrors every dev rebind | `test_r3_gen_8gb_profile.py` (6 passed) |
| P3-c sigma | `_caseless` keeps Final_Sigma; query normalization v3 | `test_knowledge_auto_bundles.py` (sigma table, caseless property, alignment) |
| P3-e binding | `batch.measured_binding_sha256` = `batch_measurement_binding(client)` | `test_a_measurement_goes_stale_with_the_backend_it_timed`, `test_transport_limits_leave_the_measurement_bound`, `test_batch_block_refusals` |
| P3-i record | `open("xb")` before any call | `test_an_existing_record_is_refused_before_any_call`, `test_a_failed_run_keeps_its_own_error_and_writes_the_bound_record` |
| kana/Hangul | documented (Han-only CJK cue lists; R-F2) | docs only |
| explore finding | `_RUSSIAN_IMAGE` | `test_every_word_a_correction_denylist_refuses_alone_the_gate_refuses`, `test_russian_image_nouns_refuse_in_every_case_form` |

Checks: focused runs above (4091 + 643 rerun, 1277, 1392 after lint); explore seeds 6, 11, 12, 13. `ruff format --check src tests scripts tools`: "805 files already formatted"; `ruff check`: "All checks passed!"; mypy: "Success: no issues found in 264 source files".

### Mutants (attempt 2; scratch copy `.tmp/fix282-gen2/mut`, focused tests, `-n 2`)

| Mutant | Result |
|---|---|
| M1 `_word_cue` `all(named)` -> `any` | survived (no shipped word is in both classes), killed by `test_a_word_one_list_lifts_and_another_never_lifts_is_never_lifted` |
| M2 `_ACCENTED_NEVER_LIFTED` membership inverted | killed |
| M3 ordered loop ignores the longest item | killed |
| M4 route n bound + 1 | killed |
| M5 merged-response seed-gap check removed | killed |
| M6 final-sigma probe not capitalized | killed |
| M7 measured binding not compared | survived on batch_measure/n_bound only (wrong selection); killed by `test_batch_block_refusals[fields4]` |
| M8 record `xb` -> `wb` | killed |
| M9 `_RUSSIAN_IMAGE` dropped (subject path) | killed |

### Configuration audit (attempt 2)

Configuration impact: new required `generation_pipeline.generators.<id>.batch.measured_binding_sha256` (null while provisional); `n.default` range 1..10000; no model, device, path or provider change.

| Key | Config path | Validation | Example/profile | Override or failure test | Literal class |
|---|---|---|---|---|---|
| `n.default` | `generation_pipeline.n.default` | int 1..`MAX_CANDIDATES_PER_JOB` | dev 2, H200 2, r3-gen-8gb, qwen, sglang | `test_n_above_the_former_job_bound_is_admitted`; `test_n_default_override_takes_effect_and_large_n_is_admitted` | configurable |
| `batch.measured_binding_sha256` | `generators.<id>.batch` | 64 lowercase hex, required exactly when `status: measured`, must equal `batch_measurement_binding(client)` | null in all 8 batch blocks of 5 profiles | `test_batch_block_refusals` (missing, extra, stale, pattern), `test_a_measurement_goes_stale_with_the_backend_it_timed` | configurable |

Retained literals (changed path): protocol-bound `ROUTE_N_PARSER_BOUND` = 999,999 (six-digit form grammar), `CANDIDATE_INDEX_DIGITS` = 4 and `MAX_CANDIDATES_PER_JOB` = 10,000 (candidate route grammar), `NEVER_LIFTED_REASONS` keys, `BATCH_MEASUREMENT_BINDING_SCHEMA`, query normalization id v3; safety-bound `RECORD_BYTES_PER_CANDIDATE` = 4096 (measured worst case 649 B, slope test), the cue lists, `_SIGMAS`, `_RUSSIAN_IMAGE`; test-only doubles (`FreshChildFlux`, list-conflict monkeypatch) and fixture values. No `defect` literals.

### Qualification hash scope (attempt 2, review P3-d)

- Attempt 2 changed `editor_service.py`, `images_edit_endpoint.py`, `image_generation.py`, `reference_generation.py`, `generation_registry.py` and `knowledge_auto_bundles.py`, all in the capacity-one, flux-http, gemini-reference, qwen-http and served scopes; the first four are also in the qwen-service, flux-service and sdxl-service scopes, and `image_generation.py` and `reference_generation.py` are in qwen-base. Moving `MAX_CANDIDATES_PER_JOB` to `image_generation` kept every scope list unchanged (`test_evidence_hash_scopes.py` green).
- Attempt 1 also changed `config.py`, which is in the embedding-smoke (`embedding_live_smoke`) and gemini-smoke scopes besides the five above.
- Stale: capacity-one, flux-http, gemini-reference, served, flux-service, sdxl-service, embedding-smoke, gemini-smoke: requalify in the GPU round. qwen-http, qwen-service, qwen-base: stale, requalify off the dev machine (decision 280).

### Residuals (attempt 2)

- R-F4: content homographs of liftable cues (`sans serif`, `minus sign`, `không gian`, `thuốc trừ sâu`, `save for later`) need a ledger lift; never-lifted exceptives stay refused.
- R-F2 (accepted): kana and Hangul negation (`ない`, `없는`) and every non-Latin, non-Han script rely on the ledger; Russian has image nouns only.
- P3-g: `images_edit_many` keeps every finished item in memory until all n finish (deadline-bounded only).
- P3-h: a stage overrun fails finished but not yet ingested calls (fail-closed, discards good images).
- Large n: progress documents are saved per call (O(n^2) bytes over a job) and all candidates stay in memory; bounded by the deadline and the record bound, unmeasured above n = 65 on CPU.
- `measured_binding_sha256` binds runtime, endpoint, identity and request, not the hardware behind the same URL; a GPU swap behind one endpoint needs a manual re-measure.
- The in-process FLUX core is single-use; tests use the labelled `FreshChildFlux` double.
- P3-f: owned by implementer A (not touched). Q3 stays open.

### not_run (attempt 2)

- Full suite and Ubuntu CI (PM, canonical); Windows dispatch (PM, feature completion).
- Live batch measurement and GPU requalification (scopes above).
- Probes promoted to tests (seed-6 property, record-size probe): superseded, not rerun.

## Handoff

- **Current status:** attempt 2 fixes the full review list (1-5, P3-c, P3-e, P3-i, kana/Hangul docs) plus an explore-profile finding (Russian image nouns). Focused tests pass, Ruff and mypy are clean, and all 9 mutants are killed. Nothing is committed and nothing is running; `.tmp/fix282-gen2/` is deleted.
- **What was already done:** the code, tracked tests, docs (generation-pipeline, editors, configs/README, scripts/README, N078, N083 and its index row, dev.yaml comment), golden re-pin (dev `73074db1...`, H200 `52516a0a...`), hash-scope analysis, audit and residuals above.
- **What the next agent must do:** the PM integrates and commits, checks N083 against implementer A, reconciles P3-f with A, and runs Ubuntu CI. Ask the user about Q3, Q4, R-F2 and R-F4. GPU round: run `generation_batch_measure.py` on dev FLUX.2, set `max_n`, `status: measured`, `measurement_sha256`, `measured_binding_sha256` and `seconds_per_call`, then requalify the stale FLUX, served, Gemini and embedding scopes (Qwen off dev, decision 280).
- **What must not be repeated:** the attempt-1 research, the focused runs and explore seeds on these bytes, and the 9 mutants. Do not restore a per-job bound below the route grammar, `n.max`, or a stem/suffix negation rule.
