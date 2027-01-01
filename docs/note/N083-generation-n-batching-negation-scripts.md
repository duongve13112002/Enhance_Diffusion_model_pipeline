# N083: Generation n batching, ledger-decided negation and keyword scripts (R3-FIX-282-B)

## Identification

- ID N083 (number chosen in a worktree; the PM checks for a collision with R3-FIX-282-A). Task `tasks/archive/closed-20261231/R3_FIX282_GEN_TASK.md`, branch `r3-fix282-gen-20261012` from `88ce3fad`, 2026-10-12.
- Requirements R-221, R-216, R-219, R-225, R-226, R-239, R-050; decisions 278, 281a, 282a, 282g.
- Evidence classes: `documented`, `code inspection`, `experiment` (tokenizer files only), `CPU test` (labelled doubles). Nothing ran on a GPU, a model or the network.

## Question and purpose

1. How does a product `n` reach the generator without a profile maximum (decision 278: "ko nên có giới hạn nha")? Can n images be produced at once instead of one by one (281a)?
2. How can Images Edit serve `n > 1`?
3. How can negation be decided by the VLM ledger, not by word suffixes such as `-less` or `-free` (282g)?
4. Which scripts can reference retrieval admit, given the embedding models' language coverage (282g)?

## Sources and evidence

| Source and version | Finding | Class |
|---|---|---|
| openai 3.13.0 `image_generate_params.py`, `image_edit_params.py:76-77` | `n` "Must be between 1 and 10" (hosted-API docstring, not SDK validation) | documented |
| diffusers 0.41.0.dev0 `pipeline_flux2_klein.py:625` | `num_images_per_prompt`, generator list accepted | code inspection |
| `flux2_image_backend.py:322-341` | one call batches n images, one generator per seed `seed + i` | code inspection |
| `image_generation.py:218-223` | per-call `max_n` `le=8` mirrors the worker batch protocol `MAX_BATCH_ITEMS`; it is in the request policy digest | code inspection |
| `image_generation_client.py:429`; [N081](N081-h200-primary-sources.md) | `n` is sent for managed_weellm, sglang_diffusion and vllm_omni; vLLM-Omni diffusion `max_num_seqs` defaults to 1; SGLang batching is not documented on the pages read | code inspection; documented; unconfirmed (SGLang) |
| `images_edit_endpoint.py`, `editor_contracts` | before this task Images Edit refused `n != 1`; `EditorResult` holds one candidate; no editor backend takes a multi-candidate edit | code inspection |
| `generation_acceptance.py`, `generation_jobs.py:56-68` | attempt 1 bounded one job at 64 candidates (acceptance models, 1 MiB job record); attempt 2 raises the bound to the 10,000 request parser bound (`MAX_CANDIDATES_PER_JOB`, four candidate-index digits) with a job record budget of 1 MiB + 4 KiB per candidate | code inspection |
| `generation_keyword_gate.py`, `reviewed_ledger.py:132-151,1178` | negation had two lexical layers: the gate's suffix/stem rule and the reviewed scope's `*free`/`*less` taint | code inspection |
| embeddinggemma-2 model card (README:17-18,42,259,304) | "100+ languages", "over 140 languages", "may not exhibit equal performance across languages"; no enumerated list | documented |
| qwen3-embedding-0.6b model card (README:26,33) | "over 100 languages"; no enumerated list | documented |
| both `tokenizer.json` files, `knowledge_unicode` (Unicode 15.0.0) | multi-letter single-script vocabulary pieces per family. embeddinggemma-2: LATIN 157945, HAN 15627, CYRILLIC 13153, DEVANAGARI 12488, BENGALI 8872, ARABIC 7915, TAMIL 3376, THAI 1805, MALAYALAM 1391, GREEK 1247, TELUGU 1190, GUJARATI 854, KANNADA 792, HEBREW 736, GEORGIAN 589, ETHIOPIC 496, KHMER 281, SINHALA 245, LAOO 156, MYANMAR 137, ARMENIAN 135, GURMUKHI 50. qwen3: LATIN 92937, HAN 19059, CYRILLIC 3874, ARABIC 3389, HEBREW 3100, THAI 2289 (others byte-fallback) | experiment (tokenizer only; retrieval quality not measured) |

## Findings and implemented design

### n batching (D1, decision 282a)

- There is no `generation_pipeline.n.max`; a profile that declares it is refused with a migration message. `n.default` stays 2.
- A job's n is split into calls of at most the generator's per-call `request.max_n` with consecutive seeds. Up to `generators.<id>.batch.parallel_calls` calls are in flight; the rest queue. Results are ingested in plan order. Cancellation, a stage overrun or the deadline cancels and awaits every started call, and those seeds count as failed.
- `batch` is required for every client generator and declares every field explicitly: `status` (`provisional` or `measured`), `measurement_sha256` and `measured_binding_sha256` (both required exactly when measured), `parallel_calls` (1..1024, at most `client.max_concurrent_requests`) and `seconds_per_call` (only when measured).
- The only count refusals:
  - `n_exceeds_request_parser_bound`: n > 10,000 (`MAX_CANDIDATES_PER_JOB`), the job request parser bound; every n up to it is served all-or-nothing with deterministic seeds;
  - `generation_deadline_infeasible`: from a measured `seconds_per_call` only, as `ceil(calls / parallel_calls) * seconds_per_call > deadlines.generation_seconds`;
  - queue storage refusals: `job-queue/1` in [contracts](../../contracts/README.md#waiting-queue-job-queue1). `generation_queue_full` is retired (decision 1205).
- **Service routes.** The Images Generations route and `canvas=none` Images Edit parse n up to 999,999 (`ROUTE_N_PARSER_BOUND`). n above the backend's per-call `max_n` is split by `normalize_generation_calls` into consecutive-seed calls that run in order through the loop shared with Images Edit (`_run_items_in_order`). The loop is deadline-bounded and all-or-nothing: a remaining deadline below the longest finished call returns 504 `generation_deadline_infeasible`, and `generation_calls_response` refuses a seed gap.
- Fewer delivered images than requested always caps `n_incomplete`.
- Profiles: dev `parallel_calls: 1` (one 8 GB GPU), H200 2, both provisional.
- **Measurement:** `scripts/generation_batch_measure.py` (operator-run, live) sweeps n = 1..`request.max_n` on one endpoint and stops at the first failure. With `--parallel`, it also probes concurrent calls at the largest passing n. It writes `generation_batch_measurement_v1` under `runs/`, holding the runtime-config digest, identity, `measured_binding_sha256`, per-call request, seconds and image hashes, with `peak_vram: not_reported`. An existing record path is refused before any call. The operator copies the printed sha256 into `batch.measurement_sha256` and the record's `measured_binding_sha256` into the batch block.
- **Binding (review P3-e).** `batch_measurement_binding` digests the generator's runtime, `base_url`, identity and request block (per-call `max_n`, steps, size, guidance); transport limits are excluded. Profile validation recomputes it and refuses a measured batch whose backend changed ("measure it again"). A hardware change behind the same URL and identity is not detected (residual).

### Images Edit n (D3)

- `n` is parsed as 1..999999 (parser bound), else `n_invalid`. `n = 1` is byte-identical to before.
- `n > 1` runs a bounded loop of the same plan, mask and source, with seeds `base + i`. Before each item after the first, the request answers 504 `edit_deadline_infeasible` when the remaining deadline is below the longest finished item. Any failed item fails the whole request, and the body is never partial.
- `data` is returned in seed order, each item with `x_seed`. Identical candidate bytes give `invalid_output`.
- Micro-batching is deferred (open question Q3): each item would take a service admission slot.

### Negation decided by the ledger (F1, decision 282g)

- **Cues are whole words only.** A word is a detector only as a closed whole-word cue: there is no suffix, prefix or stem rule, so "exceptional", "absentee", "lackluster", "prohibitive" and "stainless" are no cues (attempt 2 removed the attempt-1 stem exception).
- **Classification by role.** Every word cue with a content sense in a covered language is liftable. `NEVER_LIFTED_REASONS` (`generation_keyword_gate.py`) lists the cues that are never lifted, each list with its reason: English core negators, privative and exceptive words (`no`, `without`, `sans`, `minus`, `except`), English negated contractions, and the core negators and exceptives of the covered foreign languages, unmarked and marked (`ohne`, `sauf`, `không`, `trừ`). They deny what they govern, so an affirmative span holding one is treated as a mis-typed denial. Their rare content homographs ("sans serif", "minus sign", "thuốc trừ sâu") over-refuse (residual R-F4); the Vietnamese compounds "không gian", "không khí", "thiếu nữ", "chân không", "trên không" and "chân dung" are no longer among them (closed phrase table, R3-GATE-COMPOUNDS, decisions 385 and 389; see `docs/generation-pipeline.md`). Zero words and numerals, exceptive bigrams (`rather than`), `w/o`, unprovable letters and CJK runs are also never lifted. Hypothesis properties check that an ASCII word is a cue exactly when it is listed and that a listed cue lifts only when liftable and waived.
- **Accounting a hit.** A detector hit passes only when the ledger accounts for it. Either the hit sits inside a NEGATIVE span whose dependency reaches the segment end, or a cue of the closed liftable class sits inside an affirmative ENTITY/ATTRIBUTE span of a planner-made prose ledger with no negative-scope overlap. Examples of the liftable class: drop, skip, remove, avoid, omit, lack, free, less, absent, rather, thiếu.
- **Negative scope comes from the ledger.** Generation negative scope comes from ledger NEGATIVE requirements, their dependencies and overlap. Structured (tags/JSON/XML) prompts still union `reviewed_negative_scope`, conservatively; the correction module is unchanged.
- **Consequence.** "sleeveless shirt", "gluten-free bread" and "drop earrings" are requested when the planner types them as entities. A planner that misses a negation is trusted.

### Keyword scripts (F2)

- **Allowlist.** `KeywordScript` is a 22-family code allowlist (`safety-bound`): the families above with at least 50 multi-letter embeddinggemma-2 pieces. HAN uses the Unicode Han-family ranges of `knowledge_unicode`: CJK Unified Ideographs and their extensions up to U+323AF, Hiragana, Katakana, Hangul syllables and jamo, and Bopomofo. This widens the `88ce3fad` range (U+4E00-U+9FFF only). Profiles list all 22.
- **Admission.** A keyword is admitted only when all its letters belong to one configured family. Other cases are refused with `script_unsupported` (unlisted or unconfigured), `script_mixed` (two families), or for Latin, any letter outside the listed Latin ranges.
- **Residual R-F2.** Only Latin (English, Vietnamese) and CJK have lexical negation, number-word, image-noun and deixis lists, and the CJK lists hold Han ideographs only; Russian adds image nouns only (every case form of the correction denylist lemmas, attempt-2 explore finding). Kana and Hangul negation (ない, 없는) and every other script rely on the ledger alone. ZWNJ/ZWJ spellings (Persian, Indic) are refused as `control_character`. Digits of every script refuse as `numeral`.
- **Query normalization v4 (R-SIGMA).** The embedded keyword query and its facets use Unicode default casefolding (`ΣΑΣ` → `σασ`). The threshold set binds `nfc-blank-space-drop-ignorable-casefold-v4` and the runtime Unicode data version. CPU tests exercise equivalent spellings and refusal of v3 threshold sets. Retrieval ranking impact is unmeasured.
- **Model coverage.** qwen3-embedding has weak coverage beyond 6 families; the profiles' `knowledge.embedding_model` is null today. Retrieval quality per script is unmeasured.

## Decision impact and tradeoffs

- D3 and D1 change modules inside qualified editor and generation hash scopes. Edit qualification evidence must be requalified in the GPU round.
- Residual R-F1-CJK: compounds such as `不锈钢水壶` and `无线耳机` stay over-refused.
- Residual R-F1-SPACED (R3-GATE-SPACED-VI): a run of pieces (words of any length) that joins to the skeleton of any cue word of any table (English, covered foreign, Vietnamese) refuses, whatever the Unicode form and case (`k h ô n g`, `kh ông`, `ch ưa`, `wi thout`, `n ot`, `đ-ừ-n-g`, `K O`); single letters take any separator, longer pieces only whitespace, a dash (Unicode Pd, minus), a slash, an apostrophe or quote look-alike, a middle dot, `.` or `_` (NFKC form; never a comma, colon or semicolon: `kh,ông có mũ` is admitted, a recorded P3), and a clitic tail starts a run only for an English removal or negation cue (`you're move` refuses, `it's in`, `you're moving` do not); the table is derived from the cue tables. The open `w/o` and `n't` cues are covered spaced (`w / o hat`, `shan ' t`). Over-refusals accepted (letter-spaced words refused: 2.6 % before, 12.8 % after the first round): short capitals (`N E`, `K O`, `B O`, `S I N`, `C A M`, `P A S`, `N I L`, `T R U`, `G A`, `N E O N`, `G A R D E N`, `K.O.`), and words that join to a cue (`N or more`, `n on a file`, `2 s in low light`, `a void`, `re-moved`, `with out`). Measured with `scripts/gate_overrefusal_measure.py` against the pre-task gate: 5 verdict changes in 22,826 sentences of `docs/` (`s in` units, `N or more`, `n` + `on` after a backtick); 70 numbered requirement-experiment prompts and 90 non-empty lines: none. Not covered: the two-word bigram cues spelled out.
- H200 `parallel_calls` multiplied by heavy jobs may meet service `overloaded`; the measurement sets the real value.
- Rejected: per-script lexical negation lists for every allowed script (an English-centric keyword core, against R-050). Also rejected: admitting all scripts without coverage evidence.

## Validation still required

- Live: `scripts/generation_batch_measure.py` on the dev FLUX.2 Klein listener (282a "OK"), then H200. Set `max_n`, `batch.status: measured`, `measurement_sha256`, `measured_binding_sha256` and `seconds_per_call` from the records.
- Per-script retrieval quality with the selected embedding model (A4/A5 calibration).
- User review of the residuals R-F1-CJK, R-F2 and R-F4.

## Index update

Indexed in [README.md](README.md) on 2026-10-12.
