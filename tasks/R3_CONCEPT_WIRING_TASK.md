# R3-CONCEPT-WIRING: product concept source for the merged VLM

R-IDs: R-258, R-261. Decisions 359-362, 386-388, 399-403, 406, 407; user rule "many languages, no per-language rules". Worktree `.tmp/worktrees/r3-concept-wiring`, branch `r3-concept-wiring-20261016`, base `b0321642`.

## Brief header (decision 336)

- **Goal:** a product `MergedConceptSource` (`merged_vlm_service.py:113`) that runs the merged retrieval stack on the prompt text, so `merged_vlm.mode: on` can be switched on in a profile. `mode` stays `off` in every committed profile until M5.
- **Done check:** the finish line in Step 0 section 6.
- **Scope (proposed):** new `src/image_correction/concept_retrieval_*.py` modules, the `concept_retrieval` profile block (`config.py`, the committed profiles), the assembly in `requirement_runtime.py` and `generation_pipeline_runtime.py`, `scripts/retrieval_eval/*` only to import the moved functions, new tests, the doc rows. Not in scope: retrieval quality logic (thresholds, (d) off per 403), M3a/M3b behaviour, M4 escalation.
- **Run limit:** CPU only; no GPU, network, paid calls or downloads (a real loader is built but only doubles run).
- **Trivial:** no.

## Step 0 (Sonnet 5.5 `claude-sonnet-5-5`, implementer, 2026-10-16, base `b0321642`; read-only so far, no product edit)

Read: `CLAUDE.md`, the task template, the M3 plan and M3a report (`R3_MERGED_VLM_TASK.md` 589-772), the Step 0 examples (`:101-118`), the retrieval task (Step 0, handoff `:1077`, batch 6 reports), the concept-src fix task, decisions 359-362, 386-388, 399-405, 406, 407 (403 from `tasks/archive/DECISIONS_INDEX-applied-20261016b.md:19`), and the code in the code map. Not read: `.secrets/`, `runs/`. Recall search not run (no settled point asked here).

### 1. Code map and the finding that changes the size of this task

| Piece | Where | State |
|---|---|---|
| The seam | `merged_vlm_service.py:113` `MergedConceptSource`: `async concepts(*, original, job_id) -> tuple[RetrievedConcept, ...]`; `edit_inputs(*, ledger, concepts)` and `generation_inputs(*, bundle, concepts)` return `ConceptInputs(binding, rule_net)` (`:106`). Callers: `merged_vlm_edit.py:94,115`, `merged_vlm_generation.py:145,169`. Assembly refuses `on` without a source: `requirement_runtime.py:466` `require_merged_inputs`; generation reads `requirement_runtime.merged_concept_source` (`generation_pipeline_runtime.py:1090`) | exists, no product implementation |
| Result type | `merged_vlm_contract.py:237` `RetrievedConcept(concept_id, name, description)`; the request rebuilds plain `RetrievedConcept` objects (`:386`), while `MergedEditPlan.concepts` and `MergedGenerationPlan.concepts` keep the objects the source returned | a subclass can carry evidence through to `*_inputs` without any cache |
| Survival rule inputs | `merged_vlm_references.py:74` `ConceptBinding(targets)`, `:188` `checked_rule_net` (closed reasons `ledger_negative`, `excluded_span`, `vetoed_mention`, `structural_failed`, `:65`), `:204-232` adapters | exists (M2) |
| Window plan | `concept_mentions.py:695` `word_windows`, `:303` `normalize_query`; `MentionPlan` `:281` (windows, excluded spans, ambiguous windows, segments) | in `src` |
| Fusion, decision | `concept_decision.py:74` `rrf_fuse`, `:281` `decide_concepts` (no fitted `AbstentionPolicy` is committed in any profile: Grep of `min_rerank_probability`, `min_rerank_margin` finds no config value), `:367-412` `ScoreIdentity`, `vector_cache_path` | in `src` |
| Negation checks | `negation_checks.py:373` `structural_check`, `:400` `restored_check` | in `src` |
| Models | `reranker.py` (`RerankerClient`, profile), `qwen_reranker_backend.py:115` factory, `diacritics_restoration.py` + `diacritics_restorer_backend.py:129` factory, `embedding_gemma2_backend.py`, `qwen_embedding_backend.py`; the pool `concept_model_pool.py:363` `ConceptModelPool(settings, project_paths, loaders, ...)`, `use(name)`, profiles `configs/services/concept-models.{dev-8gb,h200}.example.yaml` (H200 warm, decision 399) | in `src` |
| **Orchestration** (windows, per-window cosine and FTS5 scores, `WindowBest`, `stage_rankings`, pool assembly with the three added origins, negation-check assignment, restored-prompt scoring, accept-eligible order) | `scripts/retrieval_eval/window_stage.py`, `window_scoring.py` (`WindowScorer`), `rerank_pool.py:526` `negation_checks`, `_assemble`, `_rerank`, `restore_prompts.py`, `evaluate_concept_retrieval.py:479` `embed_texts` | **eval harness over saved rows, not importable product code** |
| Concept catalogue | the eval index is one record per concept (`store.py:86` `Concept`, folder name as id). The product knowledge index has one record per asset and role, `record_id = f"{asset_id}:{role}"` (`knowledge_index.py:499`), built through `build_retrieval_snapshot` with rights candidates; product concept ids are `concept_id_for(label)` = `"concept-" + hex` (`knowledge_curator_import.py:754`) | **no product concept-level index exists** |

**Finding.** The brief calls this "wiring", but the merged retrieval stack has no product entry point: `decide_concepts`, the window scorer, the pool assembly and the rerank loop are called only by tests and `scripts/retrieval_eval/`. The product also lacks a concept-level catalogue (one text per concept). So this task must (a) move the eval orchestration into `src` as one implementation that the scripts import, (b) build a concept catalogue, (c) implement the seam. It is the largest part of the merged-VLM line after M3a; Question 5 proposes a three-step split inside one task.

### 2. What the stack computes today (the fit-measured path; this task moves it, never changes it)

Per prompt (A0 configuration, decisions 387 and 403, fit r@5 0.910, messy drop 9.0 points): `normalize_query` → `word_windows` (profile limits, `keep_flagged` cue spans) → embed each window with the embedder query role → per concept the best window cosine and best FTS5 score → dense, lexical and `rrf_v1` fused rankings (`per_channel_limit`, `rrf_k`, channel weights) → pool = fused top `pool_size` plus the added groups, each marked by origin: `flagged_only` (10), `whole_only` (whole-prompt dense top 5), `restored_only` (restored prompt windows, 10; the restorer runs only for prompts with no Latin mark) → negation check per added origin (`added_candidate_checks`: `structural_check_v1`, `restored_check_v1` or `none`) → reranker scores (prompt, concept text) for the pool, and for the restored prompt too, keeping the higher score (`max_of_original_and_restored`) → reranked order with an accept-eligible flag (an added candidate is eligible only on a `passed` check; `failed` and `not_run` are never credited). Decision 403: (d) entailment stays off; false concepts are left to the VLM.

### 3. Design: how a request becomes concept candidates

**New modules (`src/image_correction/`):**

- `concept_retrieval_stack.py`: the moved orchestration as pure functions over ports (`WindowScorerPort`, `EmbedderPort`, `RestorerPort`, `RerankerPort`). The scripts import these functions, so there is exactly one implementation (no copy that can drift).
- `concept_catalog.py`: the concept-level catalogue (Question 2) with its FTS5 file and vector cache, bound to a `ScoreIdentity`.
- `concept_retrieval_source.py`: `ConceptRetrievalSource` (the seam), `RetrievedConceptEvidence(RetrievedConcept)` and the per-job trace.
- `concept_retrieval_models.py`: pool loaders that call the existing backend factories (nothing is downloaded or loaded in tests).

**`concepts(original, job_id)` (both flows):**

1. Run the stack above on `original.text` under the retrieval deadline.
2. Candidate set (Question 3): the first `sent_concepts` entries of the reranked order whose check is `passed` or `not_required`, plus candidates whose check is `failed`, sent with the rule reason `structural_failed` so M2 logs the agreement or disagreement. A `not_run` candidate is not sent (it cannot be credited) and appears only in the trace. The count is capped by `merged_vlm.max_concepts_per_call` (cross-field refusal if `sent_concepts` is larger).
3. Return `RetrievedConceptEvidence` objects: `concept_id`, `name`, `description` from the catalogue text (the user's `infor.txt`, truncated by the existing `description_max_characters` at request build), plus `origin`, `check`, `rank`, `rerank_probability`, `raw_cosine` and the mention windows (normalized-text spans). The request renders only the three base fields.
4. Any failure (embedder, restorer, reranker, catalogue, deadline, cancel, pool refusal) returns `()` and records a closed code; it never raises into the merged step. A missing reranker score is never replaced by dense or fused order (existing invariant, retrieval task 4.2).

**`edit_inputs(ledger, concepts)`:** `binding.targets[concept] = requirement ids` whose source excerpt contains one of the concept's plain or flagged window texts (both sides through `normalize_query`; the excerpt of a requirement comes from the trusted ledger). A `whole_only` or `restored_only` candidate has no source span: it is unbound and its reference drops (fail closed, recall loss reported; Question 4). `rule_net`: `structural_failed` for a failed check, `vetoed_mention` for none (`decide_concepts` is not used, Question 3).

**`generation_inputs(bundle, concepts)`:** `binding.targets[concept] = record ids of the frozen bundle whose `reference_asset_id` belongs to the concept in the catalogue (the knowledge store links each asset to its concept). An asset of no retrieved concept is unbound; an asset of several is ambiguous: both drop (M2 rules unchanged).

**State.** The source holds no per-job state and no cache of results: the evidence travels on the returned objects, and `edit_inputs` and `generation_inputs` read it from `concepts`. Jobs overlap freely; the only shared objects are the catalogue (read-only after activation) and the pool.

**Record.** `MergedEditPlan` and `MergedGenerationPlan` get an additive optional `retrieval` summary (closed status and failure code, snapshot id, the three identity digests, the profile sha256, seconds), written into the job record `merged_vlm` as a sibling key only when the merged step ran, and kept out of every digest of `mode: off` jobs.

### 4. Lifecycle, failure paths, profiles

**Lifecycle.** `ConceptRetrievalSource` owns one `ConceptModelPool` per runtime, built at assembly from `concept_retrieval.model_pool_profile` and closed with the runtime (`aclose`). Per job the stack takes members through `pool.use(...)`: restorer (only when eligible), embedder, reranker. On 8 GB (`unload_when_idle`) each member loads on demand under its host lease and unloads as soon as its last user returns it, so retrieval frees the GPU before the VLM loads; measured cold loads (8 GB, from the retrieval task latency table): embedder 65.2 s (cold file cache), reranker 10.2-23.4 s, restorer 13.3 s; measured warm total 2.9-3.6 s p50/p95. On the H200 only the committed warm pool (decision 399: 24 GiB RAM, 6 CPU, 12 GiB VRAM, idle 900 s) keeps the members resident; the guard test `test_committed_profiles_keep_the_unload_choice_unless_a_decision_approves_a_pool` already forbids any other warm profile. Cancel and deadline paths release every lease through the pool's existing stopper (F1 of batch 6). The catalogue build embeds missing document vectors once per identity (cached under the project, containment-checked) and never at request time.

**Failure paths.**

| Failure | Result | Never |
|---|---|---|
| any retrieval stage fails, times out or is cancelled | `concepts()` returns `()`, closed code in the trace; the merged call still runs for plan and prompt; every reference of the job is unbound and drops (edit: stage drop; generation: `concept_unbound` cap through M2), so the job is capped, not passed | a dense or lexical fallback, a retry with another model, a cloud call |
| catalogue missing, stale (identity or store digest differs) or empty | refused at activation (`mode: on` assembly fails with a setup error); at request time an unusable catalogue gives `()` and the code `catalogue_unusable` | a silent empty catalogue |
| more candidates than `max_concepts_per_call` | refused at assembly (cross-field), so it cannot happen at request time | silent truncation by the contract |
| `allow_cloud` | the restorer and reranker profiles keep `allow_cloud: false` (decision 387); the source has no cloud path | any cloud call |
| merged call fails after retrieval succeeded | unchanged M3a outcome (`planner_incomplete` / `merged_vlm_unavailable`) | a pass |

**Profiles and values (all required, committed in every profile that carries `merged_vlm`, no source clamps, decision 315).** New block `merged_vlm.concepts` (nested under the existing key so a profile that has `merged_vlm` has it; the nine pinned profile digests are re-pinned in the same change and listed in the report):

| Key group | Keys | Committed value |
|---|---|---|
| Pool | `model_pool_profile` | 8 GB-class profiles: `concept-models.dev-8gb.example.yaml`; `linux-h200.yaml`: `concept-models.h200.example.yaml`; every other profile: the 8 GB one |
| Windows | `max_words`, `max_unspaced_characters`, `max_windows`, `include_whole_prompt`, `negation_scope`, `unaccented_cue_spans`, `uncovered_script_negation` | the values of the A0 pool run report (read from the report, not guessed; research item R-W1) |
| Channels | `per_channel_limit`, `rrf_k`, `channel_weights`, `lexical_input` | as above |
| Pool sizes and checks | `fused_pool_size`, `flagged_pool_size` 10, `whole_prompt_pool_size` 5, `restored_pool_size` 10, `restored_prompt_scoring: max_of_original_and_restored`, `added_candidate_checks` (`flagged_only: restored_check_v1`, `whole_only: structural_check_v1`, `restored_only: restored_check_v1`) | decision 387 and `r3-rerank-eval.example.yaml` |
| Candidates | `sent_concepts` | 5 (the measured r@5) |
| Catalogue | `embedder_identity` (family, model, revision), `text_projection`, `catalogue_directory`, `vector_cache_directory` | the Gemma 2 identity of the fit; directories under the project root |
| Deadline | `retrieval_seconds` | 8 GB: 150.0 (the three cold loads add up to about 100 s measured, the rest is warm work); H200: 30.0 (a drained pool cold-loads in about 17-37 s, reasoned; warm about 1 s). **Unmeasured proposals**, replaced by the GPU round. Cross-field: `retrieval_seconds + merged_vlm.stage_seconds(...)` must fit `generation_pipeline.deadlines.planning_seconds` (dev 300, H200 120) and `correction.service.planning_timeout_seconds` (dev 720.0, H200 600.0); the existing check at `config.py:10194` is extended |

The deadline share is therefore its own required key, outside the merged stage budget, so the merged stage numbers (8 GB 60 + 30 s; H200 6 + 9 s) are untouched. Fit of the 40 s H200 target: retrieval warm about 1 s, merged stage 15 s, leaving about 24 s; this is arithmetic on measured and reasoned figures, not a measurement.

### 5. Approved examples 1-10 (decision 407) mapped to tests; what they do and do not prove

Every test runs the real `ConceptRetrievalSource`, the real `MergedVlmService` and the existing `MergedVlmDouble` with labelled stack doubles (embedder, reranker, restorer, catalogue fixture). The doubles script the scores, so **these tests prove the plumbing (request, binding, rule net, drop, failure), not retrieval quality; the live check is M5**.

| # | Test input (from the approved table) | What the source must produce | Deviation to report |
|---|---|---|---|
| 1 | edit `Cho bé cầm một tô phở`, `pho_bo` | candidate `pho_bo` (plain window `tô phở`), bound to requirement `tô phở`; kept after the VLM says `wanted` | none |
| 2 | edit `Cho bé mặc áo ngũ thân nhưng không đội khăn đóng` | `ao_ngu_than_nam` plain; `khan_dong` is inside a negated scope, so no plain window names it. It reaches the VLM only as a `whole_only` candidate whose `structural_check_v1` is `failed` (rule reason `structural_failed`), then the VLM says `excluded`: both agree, reference dropped | the approved table says "both verdicts recorded" without saying how the concept got in; with the unchanged stack it can enter only through the whole-prompt lever. If the double's whole-prompt top 5 does not contain it, the outcome (no `khan_dong` reference) is the same but no evidence row exists. I assert the outcome and the row when present |
| 3 | generation `A bowl of beef noodle soup ...` | `pho_bo` found by meaning (dense), asset-bound to the bundle record | none |
| 4 | generation `Ha Long Bay without any boats ...`, `Hon_trong_mai` | both candidates; VLM `unclear` drops `Hon_trong_mai`, no cap | none |
| 5 | generation `Phở bò, chua hành` | `pho_bo`; `hanh` as a flagged candidate (decision 393: unmarked `chua` stays refused as a negator) with a `passed` or `not_run` check as scripted; VLM `unclear` drops it | which of the two checks the real rules give is asserted from the real `restored_check`, not scripted |
| 6 | generation Thai `ไม่เอาแมว เอาหมา` | Thai is an uncovered script: windows are `negation_unverifiable` flagged; cat and dog arrive as flagged candidates with `check: not_run`, which this design does not send | **the approved example cannot reach the VLM under the committed policy for uncovered scripts**: with `keep_flagged` and no check for Thai, both candidates are `not_run`. The test asserts exactly that (no concepts, references dropped, capped) and the example's cat-versus-dog judgement is covered only by the double at the merged-call level (M3a test). Reported to the PM, not hidden |
| 7 | generation Chinese (4 concepts) and the Japanese twin | same uncovered-script finding as 6 for the CJK prompts; the test fixes the real outcome | as 6 |
| 8 | edit `Mot nguoi dan ong mac ao ngu than nhung ko doi khan dong` | unaccented prompt: restorer runs (double), `restored_check` decides. If the real rules fail `khan_dong` the "rule silent, VLM excludes" leg of the approved example is not reached | the leg is tested with the pinned known-gap input (`test_known_gap_an_unaccented_negator_in_a_marked_prompt_passes`: `phở chang phở`) so the rule is silent and the VLM excludes; I report that the approved prompt itself is caught by the frozen rules if the test shows it |
| 9 | local merged failure | retrieval ran once; failure outcome unchanged (M4 owns Claude) | escalation half stays `not_run` (M4) |
| 10 | local failure, no escalation | `planner_incomplete` / `ledger_untrusted` as in M3a; the retrieval summary is recorded | none |

Added failure rows (no approved example, no new user-visible behaviour): retrieval down, `()` returned, references dropped and capped (edit and generation); `not_run` candidate not sent; failed check sent with `structural_failed`; stale catalogue refused.

### 6. Questions (at most 5, ranked; my default applies if unanswered)

1. **Where does the stack run?** The pool and its profiles are built for an in-process owner, but CLAUDE.md section 8 gives the knowledge service its own host and a versioned protocol. *Default:* in-process library in the correction and generation runtime, models through the pool (nothing new on the wire); the merged-call hosts already run on the same machine on 8 GB and the H200 profile exists for it. A knowledge-service endpoint (`concepts:retrieve`) is a later task if the deployment splits the hosts.
2. **Concept catalogue.** The product has no concept-level index and `build_retrieval_snapshot` needs rights candidates (U6 of the retrieval task rejected a fake "approved" record). *Default:* a new `ConceptCatalog` built from the `ConceptPayload` records (label = name, description) of the active knowledge store, with each concept's linked asset ids; its FTS5 file uses the production lexical SQL and form unchanged (parity test against `score_records_async` on the same records, as `ProductionCheck` does today); no rights candidate, because a concept text is never transferred. Product concept ids are `concept-<hex>` (valid for `_CONCEPT_ID`), the names carry the labels.
3. **Which candidates go to the VLM?** *Default:* the first `sent_concepts` (5) of the reranked order, with `failed`-check candidates sent as rule-excluded and `not_run` ones withheld; no probability floor and no `decide_concepts` (no fitted `AbstentionPolicy` exists and decision 403 leaves false concepts to the VLM). An optional floor is a profile key only if you ask for it.
4. **Edit binding for candidates without a source span** (`whole_only`, `restored_only`). *Default:* unbound, reference dropped (fail closed, recall loss measured in M5). Rejected here: scoring every requirement excerpt with the reranker (new retrieval logic).
5. **Scope split inside this task, with a PM read between steps?** *Default:* C1 move the orchestration into `src` with parity tests against the eval functions and make the scripts import it (no behaviour change; scripts' tests stay green); C2 catalogue, pool loaders and the source with the examples; C3 profile block, cross-field checks, assembly, golden and digest re-pins. One report at the end; Step 0 for C2 is not repeated.

### 7. Research required before code (open items; each answered in `Research evidence` before the first edit)

| # | Question | Source |
|---|---|---|
| R-W1 | The exact window, channel and pool values of the fit run behind r@5 0.910 | the A0 pool run report under the root checkout `runs/retrieval-eval/reports/` (read-only), `r3-rerank-eval.example.yaml`, the retrieval task steps 23-25 |
| R-W2 | The embedder and restorer backend call shapes the loaders must reproduce (roles, batch size, instruction) | `embed_texts` (`evaluate_concept_retrieval.py:479`), `restore_prompts.py:154`, `embedding_gemma2_backend.py`, `diacritics_restorer_backend.py:253` |
| R-W3 | Whether `RetrievedConcept` can be subclassed under `slots=True` frozen dataclass inheritance and survive `build_merged_request` and the seam (the request rebuilds plain objects at `:386`) | installed Python 3.12 source behaviour, a 10-line CPU probe under `.tmp/` |
| R-W4 | The knowledge store's concept-to-asset link and how the active concept records are read at runtime | `knowledge_contracts.py:236`, `knowledge_index.py:430-530`, `knowledge_infor_import.py` |
| R-W5 | The job-record and digest places that the additive `retrieval` summary touches, and the nine pinned profile digests | `merged_vlm_generation.py:105`, `config.py:10167-10210`, the profile digest tests |

### 8. Plan, finish line and checks

Steps (two task-file lines each, after approval): C1 (port + parity), C2 (catalogue, loaders, source, examples), C3 (config, assembly, digests, docs).

**Finish line (each item checkable without the user):**

1. `ConceptRetrievalSource` satisfies `MergedConceptSource` (Protocol conformance test, mypy win32 and linux).
2. Parity: the moved functions return the same rankings, pools, origins and eligibility as the eval path on a tiny synthetic fixture, and `scripts/retrieval_eval/*` import them (their existing tests pass unchanged).
3. Examples 1-10 and the added failure rows pass as in section 5, with the deviations stated in the report.
4. `mode: off`: gate, generation record and the nine profile digests unchanged except the re-pinned digests of the added block (list in the report).
5. Every new key has a committed value in every profile, a non-default override test and a missing/invalid refusal test; no single-value `Literal`, no source clamp; `test_config_key_effect` shows a reader for every key.
6. Lifecycle: cancel, timeout and failure leave no lease or backend (pool doubles); overlapping jobs share the pool; an unload failure is surfaced by name.
7. `test_slot` on changed and new files; `ruff check`, `ruff format --check`, `flake8` and `mypy` once; 3-10 mutants on the changed lines (candidate cap, `not_run` withheld, failed-check rule reason, binding containment, stale catalogue, failure returns `()`); the report with the Configuration audit.

**Hazards (what could fail the task):** the moved code drifts from the eval numbers (parity test, same implementation); `Concept` ids differ between eval and product (fixtures use product ids); a profile edit moves a pinned digest unnoticed (digest tests); the CRLF problem of scripted edits (Edit/Write only, `eol_check.py` after).

### 9. Configuration impact (before any runtime edit)

New `merged_vlm.concepts` block (section 4), validated in `config.py` next to `MergedVlmSettings`, committed in every profile that has `merged_vlm` (24 files), example in `prompts/README.md`-linked docs. Reused unchanged: `merged_vlm.*`, `concept_model_pool` and member profiles, `reranker` and restorer profiles, `requirement_planner.*`. New cross-field refusals: `sent_concepts <= merged_vlm.max_concepts_per_call`; fused plus added pool sizes `<=` the reranker profile `max_documents_per_request`; `retrieval_seconds + merged stage` fits both planning deadlines; the embedder identity of the block equals the catalogue identity; every path inside the project root; a warm pool only through an approved pool profile (existing guard). Retained literals: member names and reason codes `protocol-bound`; the check names `structural_check_v1` / `restored_check_v1` `artifact-bound`; everything else `configurable`.

### 10. Pre-mortem request (decision 130; fresh agent of another family, Gemini first per decision 377)

Catalogue these attack classes before code and turn each into attempt-1 tests with a fail-closed allowlist invariant:

- **Evidence binding:** a retrieval trace that does not match the concepts the VLM saw; `RetrievedConceptEvidence` fields that leak into the request or the stored reply (description text reaching the generator: `REFERENCE_TEXT_LEAK` exists); a catalogue or profile swapped between `concepts()` and `*_inputs`; identity digests of embedder, reranker, restorer and catalogue missing from the record; a concept name or description carrying instructions (prompt injection through `infor.txt`).
- **Lifecycle and concurrency:** cancel between pool loads (one member loaded, the next not), unload failure keeping a lease, timeout while a cold load is in flight, N jobs racing the first load, the warm pool on a host it is not approved for, the pool closed while a job holds a member, GPU contention with the VLM on 8 GB.
- **Binding and ids:** offsets after `normalize_query` removed characters; the same excerpt owning two concepts; a bundle asset in two concepts; a concept id the contract refuses; duplicate candidates across origins; `not_run` and `failed` candidates handled inconsistently.
- **Failures:** each model down in turn, partial results, an over-limit prompt (`window_limit_exceeded`), an empty catalogue, a stale vector cache, scores that are NaN or missing.
- **Languages:** uncovered scripts (examples 6 and 7), mixed scripts, unaccented Vietnamese, lone surrogates (D4 refuses upstream), right-to-left text.

## PM read of Step 0 (2026-10-16; PM decisions, pending user review) and the amended design

GO for C1 only, then STOP with a checkpoint so the PM commits before C2. Answers:

1. **Q1 (replaces the in-process default of sections 3, 4 and 9): a knowledge-service route.** CLAUDE.md section 8: the knowledge service has its own host, services share no filesystem and talk over versioned network protocols; the concept records and the store belong to the knowledge service (same finding as `tasks/R3_NAME_IDENTITY_TASK.md` F3). Consequences, to be written into this file's Step 0 text of C2 before C2 starts:
   - the retrieval orchestration (`concept_retrieval_stack`) and the catalogue run inside the knowledge service, models through `ConceptModelPool` on that host; the `concept_retrieval` server block belongs to the knowledge settings, not to the correction profile;
   - a new versioned route on the existing knowledge protocol (`knowledge_api.py`, `knowledge_server.py`, `knowledge_contracts.py`): HTTPS off loopback, receiver-checked service key, request and response bounds, the catalogue digest and the model identities bound into the response;
   - the correction and generation runtimes get a thin client implementing `MergedConceptSource` (client keys: endpoint, key file, timeouts, bounds). A transport failure, timeout or refusal yields no concepts, so the existing cap applies; never a pass, no cloud fallback;
   - `merged_vlm.concepts` of section 4 shrinks to the client keys; the window, channel, pool and catalogue keys move to the knowledge profile. The "no per-job state on the source" design stays (the evidence travels in the response objects).
2. **Q2:** accepted; the catalogue is built inside the knowledge service from its concept records, with no fake rights record and a parity test against the production lexical scoring.
3. **Q3:** accepted; `sent_concepts` is a required profile value (decision 315; committed 5) with override and refusal tests. No probability floor, no `decide_concepts`.
4. **Q4:** accepted; a candidate without a source span stays unbound and its reference drops.
5. **Q5:** accepted, with C2 = catalogue, pool loaders, the route and the client source; C3 = config, assembly, digests, docs.

A Gemini pre-mortem (`.tmp/agy-work/concept-wiring-pm/REVIEW.md`) applies from C2 on: each class becomes an attempt-1 tracked test, mapped covered, deferred (with reason) or not applicable.

## Steps

C1: move the orchestration out of `scripts/retrieval_eval/` into `src` with no behaviour change (see `## C1 checkpoint`).

## C1 checkpoint

R-258, R-261; decisions 386, 387, 403. Nothing committed (the PM commits). Implementer: Sonnet 5.5 (`claude-sonnet-5-5`); no review run yet.

**Result:** the orchestration moved from `scripts/retrieval_eval/` to `src/image_correction/` with no change of behaviour, thresholds or quality logic; (d) entailment stays in `rerank_pool` (decision 403).

| New `src` module | Holds (moved verbatim unless noted) |
|---|---|
| `concept_window_stage.py` | `window_stage.py`: stages, `WindowSettings`, `plan_windows`, lexical texts, `WindowBest`, `stage_rankings`, `whole_prompt_ranking`, `accept`. New: `fused_group_top` (the `added_top` closure of `command_evaluate_windows`) |
| `concept_window_scoring.py` | `window_scoring.py`: `WindowScorer`, `ProductionCheck`, constants. New methods: `window_best`, `whole_cosines` (the inline expressions of `_score_windows`) |
| `concept_pool_stack.py` | From `rerank_pool.py` / `restore_prompts.py`: origin constants, `validate_added_check`, `origin_checks` (the `negation_checks` body), `admitted`, `assemble_pool`, `order_pool`, `eligible_order`, `final_scores`; the reranker call `score_pairs` / `score_pool` and the restorer call `restore_prompt`, with `RerankerTimeoutError`, `RerankerCountError`, `RestorerTimeoutError` |

**Scripts:** `window_stage.py` and `window_scoring.py` are re-export shims (existing tests and CLIs unchanged); `rerank_pool.py`, `restore_prompts.py` and `evaluate_concept_retrieval.py` import `image_correction.*` and keep their old names as delegates (`negation_checks`, `_assemble`, `_order`, `_eligible`, `_scores`, `_admitted`). The eval layer turns the new errors into the old `EvaluationError` texts ("query {id} exceeded the reranker request timeout", "the reranker returned another number of scores", "query {id} exceeded the restorer request timeout"). A test asserts no moved definition remains in the scripts.

**Files changed:** `scripts/retrieval_eval/{evaluate_concept_retrieval,rerank_pool,restore_prompts,window_scoring,window_stage}.py`; `tests/support/config_effect_allowlist.py` (three `REVIEWED_UNREACHABLE` rows for the new modules, to be removed when C2 imports them from a served path). **New:** the three `src` modules above, `tests/support/concept_stack_parity.py`, `tests/unit/test_concept_stack_parity.py` (9 tests), `tests/fixtures/concept_stack/parity_golden.json` (18,355 bytes), this task file.

**Parity evidence:** the golden was generated from the **pre-move** scripts layer (scratch `gen_golden.py`, asserted to run only before `fused_group_top` existed): 69 window-plan entries (3 settings x 2 policies x 11 prompts incl. Vietnamese, Thai, Chinese, unaccented, empty and over-long, plus 3 window-text sets), 14 ranking cases, 66 negation-check cases (all three assignments, restored/unchanged/incomplete/integrity_failed), 14 pool assemblies, 4 rerank rows with a labelled CRC double (no live inference). The src layer and the scripts layer both reproduce it, and the scripts' full rows with the (d) pass match the saved rows.

**Checks (each run once on the final bytes; worktree, project `.venv`, `PYTHONNOUSERSITE=1`, `-n 2`):**

- `test_slot` pytest on `test_concept_stack_parity.py`, `test_retrieval_eval_cli.py`, `test_retrieval_eval_window_stage.py`, `test_retrieval_eval_window_scoring.py`, `test_entailment_check.py`, `test_config_key_effect.py`: **270 passed** (an earlier run failed `test_unreachable_modules_are_reviewed_exactly` for the three new modules; fixed with the allowlist rows, then 24 passed alone and 270 in the final run). Import origin confirmed: `image_correction` loads from the worktree `src`.
- `ruff check` on the changed and new files: `All checks passed!`
- `ruff format --check` (same files): `18 files already formatted` (one line was reformatted after an earlier run reported 1 file to reformat, then re-checked).
- `flake8` (same files): no output.
- `mypy` (project config, `src/image_correction`): `Success: no issues found in 355 source files`; extra run on `scripts/retrieval_eval` and the two new test files with `MYPYPATH=src --explicit-package-bases`: `Success: no issues found in 14 source files`.
- Mutants on a scratch copy of `src` (10, focused tests only): pool dedup, admitted (two forms), score max, order sign, count check, restored-status branch, window max, `keep + 1`, accept floor: **10 killed, 0 survived**.

**Configuration audit (C1):** Configuration impact: None, no setting, default or literal added or changed. Retained literals in the moved code, classified: `concept_window_stage` stage names and `NEGATION_*` tuples `protocol-bound`; `COSINE_PARITY_TOLERANCE` (1e-9) `safety-bound`; `WINDOW_SCORING` label `protocol-bound`; `PLAIN`, `ADDED_ORIGINS`, `PASSED`, `CHECK_NAMES`, `INELIGIBLE` `protocol-bound`; `STRUCTURAL_ORIGINS` `safety-bound`; test CRC double values `test-only`. No `defect`. Every limit stays an argument or profile value as before.

**`not_run`:** full suite (the Ubuntu CI of a push is the canonical one); GPU, network, paid and live-model runs; Windows/Linux CI; reviewer pass and the C2/C3 mutants; docs (per workflow rule 113 they are updated once at acceptance: C3). Tests on the product `merged_vlm` path are not in C1 (no product behaviour changed).

**Scratch:** `.tmp/concept-wiring/` removed before this handoff; the golden is the tracked fixture. Deviation to note: the parity helper was patched once with a scripted rewrite of an untracked new file, all other tracked edits used Edit/Write.

**STOP:** waiting for the PM to commit C1 before C2.

## Handoff

- **Current status:** Step 0 approved; C1 done and checked (see `## C1 checkpoint`), uncommitted; no Git write, no GPU, network or paid call. Waiting for the PM to commit C1 before C2.
- **What was already done:** the code map, the finding that the orchestration and the concept catalogue are not product code, the design of both flows, lifecycle, failure paths, profile values, the example mapping with its three deviations (2, 6/7, 8), five questions, the finish line and the pre-mortem request.
- **What the next agent must do:** after the PM answers (or accepts the defaults), run the pre-mortem agent, then C1, C2, C3 in order with two task-file lines per step; fill the Configuration audit and the report.
- **What must not be repeated:** do not change retrieval thresholds, (d), M3a or M3b behaviour; do not add a rule table or a per-language rule; do not add a decide_concepts policy without a fit; do not touch `.secrets/`, `runs/` or the PM-owned files.
