> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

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
| Deadline | `retrieval_seconds` | 8 GB: 150.0 (the three cold loads add up to about 100 s measured, the rest is warm work); H200: 30.0 (a drained pool cold-loads in about 17-37 s, reasoned; warm about 1 s; **superseded by [R3-CONCEPT-BUDGET](R3_CONCEPT_BUDGET_TASK.md): 20.0 caller / 19.0 service, and a warm pool owns its cold load, so a deadline no longer aborts it**). **Unmeasured proposals**, replaced by the GPU round. Cross-field: `retrieval_seconds + merged_vlm.stage_seconds(...)` must fit `generation_pipeline.deadlines.planning_seconds` (dev 300, H200 120) and `correction.service.planning_timeout_seconds` (dev 720.0, H200 600.0); the existing check at `config.py:10194` is extended |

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

## Step 0 of C2-C3, amended to the Q1 design (2026-10-16, after C1 `5b2538d9`; supersedes sections 3, 4 and 9 of the first Step 0 where they differ)

PM GO for C2 then C3 with one report (`## C2-C3 report`). The pre-mortem (`.tmp/agy-work/concept-wiring-pm/REVIEW.md`) found Q1 required, and its master catalogue is mapped in `### Coverage map` below.

**Where things run.**

| Part | Runs in | Notes |
|---|---|---|
| Orchestration (`concept_window_stage/scoring`, `concept_pool_stack`, C1) and the concept catalogue | the knowledge service | a new versioned route on the knowledge-v1 protocol; the pre-existing auto-bundle route is the pattern (scoped service principal, receiver-checked key, bounds) |
| Embedder | **client** of the external `embed-serve` bound by `knowledge.embedding` (decision 364(3)); the service loads no embedding model | the document role embeds the catalogue once per catalogue digest and identity; the query role embeds the prompt windows |
| Reranker, restorer | **in-process members of `ConceptModelPool` in the knowledge-service host** | reason: no served `rerank-v1` or restorer process exists in the repository (`reranker.py` names the service wrapper "a later step"; the restorer has no protocol), and decision 399 approved exactly this pool with the H200 warm profile. Each member loads under the host GPU lease and, on the 8 GB profile, unloads when its last user returns it. This differs from the Gap 4 wording of the retrieval task ("managed service process, not inside the knowledge service"); **PM decision pending user review**. The stack depends only on a `score(text, documents)` port and a `restore([text])` port, so a later served reranker replaces the loader without touching the stack |
| Source in correction and generation | thin client `KnowledgeConceptSource` (implements `MergedConceptSource`) | HTTPS off loopback, Bearer service key, response bounds, identity binding; any failure yields `()` (the existing cap), never a pass, no cloud fallback |

**Wire contract (`concept-retrieval-v1`).** Request: `contract_version`, `job_id`, `text` (the original prompt, NFC). Response (`extra="forbid"`, strict): `contract_version`, `job_id` (echo), `request_sha256` (client recomputes), the identity block (`snapshot_id`, `catalogue_sha256`, `embedder_identity_sha256`, `reranker_identity_sha256`, `restorer_identity_sha256`, `profile_sha256`), the closed `status`/`failure` and `concepts[]`; each concept carries `concept_id`, `name`, `description`, `origin`, `check`, `rank`, `rerank_probability`, `raw_cosine`, `mention_windows` (normalized-text spans) and `asset_ids` (the catalogue's assets of the concept, for the generation binding). Vectors never travel. The client rehydrates `RetrievedConceptEvidence(RetrievedConcept)` and refuses a missing, malformed, over-bound, wrong-version, wrong-job or wrong-digest response, which returns no concepts.

**Facts read for C2 (code, not assumption).** The merged call runs after `concepts()` (`merged_vlm_edit.py:94`, `merged_vlm_generation.py:145`); edit binding reads the ledger requirement `.excerpt` (`requirement_ledger.py:236`); generation binding is `reference_record_ids(bundle.allocations, ref)` for each `bundle.references` entry whose `reference_asset_id` is an asset of the concept (`generation_references.py:284`); M2 turns an unbound or doubly bound record into a drop and a cap (`merged_vlm_references.py`). Product concepts are `ReferenceConcept(preferred_label, labels, description)` records; the asset-to-concept link is `asset.assertion_ids -> assertion.subject_id`; the production index is per `asset:role` (`knowledge_index.py:498`), so the catalogue is built from concept records, not from that index.

### Progress notes (C2-C3; newest last)

- 2026-10-16: design above settled and the PM Q1 text recorded. Build order: contracts, client + source, catalogue, stack, service, pool loaders, route + identity + composition; then C3 config, assembly, profiles, overlay, docs. The coverage map and the C2-C3 Configuration impact are appended below when the modules they name exist.
- 2026-10-16 (written, untested, not yet linted): `concept_retrieval_contracts.py` (strict `concept-retrieval-v1` models, request digest, closed failure codes), `concept_retrieval_client.py` (async httpx, one attempt, bounded read, closed codes), `merged_concept_source.py` (`RetrievedConceptEvidence` frozen/slots/kw_only subclass: R-W3 answered, the probe works; `RetrievedConcepts` tuple subclass carrying a `RetrievalSummary`; `KnowledgeConceptSource.concepts/edit_inputs/generation_inputs`), `concept_catalog.py` (catalogue from store records, deny-all retrieval records, `activate_catalogue`; no vector cache: vectors live in memory and the snapshot file, rebuilt per index revision), `concept_retrieval_stack.py` (the per-prompt stack over `ModelLender` and `QueryEmbedder` ports, argmax-window spans, send/withhold rule, `sent_concepts` counts failed-check candidates too: one cap, rank order; **interpretation of PM Q3 "plus failed" to report**), `WindowScorer.forget_lexical` (per-prompt cache reset for a long-lived scorer; eval unaffected). Config so far: `MergedConceptClientSettings` and the required `merged_vlm.concepts` (null-omitted; mode on iff block present) in `config.py`, scope `concepts:retrieve` and route `/knowledge-v1/concept-retrieval` in `knowledge_service_identity.py`. Existing tests that build a `mode: on` merged block (`test_merged_vlm_config.py`, `merged_vlm_service_doubles.py`, `test_merged_vlm_generation_wiring.py`) and the 22 profile files still need `concepts` (C3).
- Design facts fixed while coding: catalogue digest keyed to the active index revision (`get_index_status().active_revision`), rebuilt under a lock when it changes; the whole-prompt window and whole-prompt text carry no span; prompt text for every stage is `normalize_query(prompt).text`; the knowledge service passes its own embedding runtime (`embed_bound`, identity check as `_embed_identity_bound`) to a `RuntimeEmbedder` adapter; restorer and reranker are pool members through `PoolModelLender`; restorer identity digest = sha256 of its identity plus manifest digest.
- 2026-10-16 (C2 source complete; ruff, mypy clean on `src/`; no test run yet): `concept_pool_loaders.py` (cross-checked loaders, `BoundedBackend`, `PoolModelLender`), `concept_retrieval_service.py` (`RuntimeEmbedder`, admission with a bounded queue, one deadline, single-flight background catalogue build keyed to the index revision, closed answers), route `POST /knowledge-v1/concept-retrieval` in `knowledge_api.py` (`ConceptRetrievalPort`, scope `concepts:retrieve`, canonical bytes, HTTP 200 with a closed `failed` status for service failures, started and closed in the app lifespan before the production service), `compose_concept_retrieval_service` in `knowledge_server.py` (pool and member profiles loaded and cross-checked at composition, nothing loads until first use), `KnowledgeConceptRetrievalSettings` and `KnowledgeSettings.concept_retrieval` in `config.py`. Known semantics: the catalogue is rebuilt only when the active index revision changes (same freshness as production retrieval, which serves the activated index); records are read with `require_complete=True` under `api.record_scan_limit`.
- 2026-10-16 (C2 tests): green so far: `test_concept_retrieval_contracts.py` (38), `test_concept_retrieval_client.py` (31), `test_merged_concept_source.py` (29, incl. Hypothesis on spans/binding and multi-language binding), `test_concept_catalog.py` (15, incl. lexical and dense parity of the catalogue scorer against production `score_records_async` through `ProductionCheck`), `test_concept_retrieval_stack.py` (18, labelled keyword doubles, real catalogue/snapshot/scorer, Hypothesis invariants, CJK, withheld/failed/passed checks, closed model-failure codes, cancellation, concurrent isolation); `test_concept_retrieval_service.py` written (admission, overlap, deadline, build lifecycle, `RuntimeEmbedder`) and being fixed. Allowlist (`tests/support/config_effect_allowlist.py`): removed the C1 rows and every other row of a module the served knowledge path now reaches (`concept_decision`, `concept_mentions`, `concept_model_pool`, `concept_pool_stack`, `concept_window_scoring`, `concept_window_stage`, `diacritics_restoration`, `diacritics_restorer_backend`, `negation_checks`, `qwen_reranker_artifacts`, `qwen_reranker_backend`, `reranker`), the stale `HostResourceProfile.vram_totals` derivation row (the test proved no key depends on it once the pool is reachable), reworded the three pool-profile `SKIPPED_ROOTS` rows (their "no served path" reason is now false), added skipped rows for the wire models and `HybridRetrievalSettings`, one `RESOLVED_ENTRIES` row for `catalogue_directory`, and two temporary `REVIEWED_UNREACHABLE` rows (`concept_retrieval_client`, `merged_concept_source`) that C3 removes when the runtimes assemble them. `test_config_key_effect.py` is red only for the eight client/`concepts` keys until C3 wires them. Fixed by the way: removed `le=120.0` from `MergedConceptClientSettings.connect_timeout_seconds` (decision 315; the old clients' clamp is not copied).
- 2026-10-16 (C2 tests complete, all green): `test_concept_retrieval_service.py` (34), `test_concept_pool_loaders.py` (10), `test_knowledge_concept_route.py` (17: scope/principal/422/413/lifespan order/closed answers). Findings fixed on the way: the stack test world must order vectors like the sorted catalogue (a test bug, not source); a failed build is awaited with `asyncio.wait` in tests. Composition (`compose_concept_retrieval_service`) is tested in C3 with the config block.
- 2026-10-16 (C3 started): all 24 `merged_vlm` profile files now carry `concepts: null` (done by Edit, no shell writes). Still to do in C3: the 13 knowledge profiles' `concept_retrieval: null` (`dev`, `linux-h200`, `external-knowledge`, `external-vllm-omni-flux2-klein(-9b)`, `external-sglang-qwen-image-2-1`, `evaluation/r3-gen-8gb(-correction)`, `r1-*` x4, `services/knowledge.example.yaml`; verify by grep for `auto_bundle:`), fix the existing test fixtures that build `mode: on` merged blocks, the enabled overlay `configs/overlays/concept-retrieval.example.yaml` (A0 values; `max_prompt_characters` 2000 because the committed reranker `max_query_characters` is 2000, pool total 75 <= 80 reranker documents), assembly in `requirement_runtime.py` / `generation_pipeline_runtime.py`, `validate_merged_vlm` deadline arithmetic, additive `retrieval` summary on the plans and job record, composition test, digest proof, drift test (config Literals vs stack `get_args`), override and refusal tests per new key, remove the two temporary allowlist rows, docs once, mutants, report.
- 2026-10-16 (C3 wiring done, tests partly run): (1) all 13 knowledge profiles carry `concept_retrieval: null`. (2) **Design change, to report:** both new blocks are `default=None` + `exclude_if` null (precedent `edit_batching`, `correction`), not required-explicit: required-explicit broke every test that re-validates a `model_dump` (110 failures), because a null block is left out of dumps to keep the nine pinned profile digests; instead `test_concept_wiring_config` proves every committed profile declares both keys as null (13 + 24 files). (3) `validate_merged_vlm` now counts `concepts.retrieval_seconds` + stage budget against `generation_pipeline.deadlines.planning_seconds` and `correction.service.planning_timeout_seconds` (retrieval runs before the merged call, outside its `asyncio.timeout`). (4) `requirement_runtime.merged_concept_source_from_settings` builds `KnowledgeConceptSource` from `merged_vlm.concepts` when no source is injected; the source takes a client **factory** (key and CA bundle read per retrieval: assembly stays inert, a missing key gives `client_unavailable`, no concepts, job capped). The generation path reuses the requirement runtime's source (`merged_generation_step`). (5) Additive in-process observation: `MergedEditPlan.retrieval` -> `PreEditorOutcome.merged_retrieval` (`exclude=True`, outside digests) and `MergedGenerationPlan.retrieval` -> job-record `merged_vlm.retrieval` sibling key only for a reporting source. (6) Overlays: `configs/overlays/concept-retrieval.example.yaml` (knowledge service, A0 values, `concepts:retrieve` on `correction_retrieval`, catalogue under `data/knowledge/concept-catalogue` because `resolve_runtime_settings` approves only `data/`) and `configs/overlays/merged-concepts.example.yaml` (caller, dev.yaml). (7) Tests: new `test_concept_wiring_config.py` (overrides incl. stack flow, refusals, cross-field, deadlines, vocabulary drift vs stack), `test_knowledge_concept_composition.py`, factory/summary tests in `test_merged_concept_source.py`, gate and generation record tests, `test_the_concept_client_gates_remote_endpoints` + allowlist gate row for `MergedConceptClientSettings.allow_remote_endpoint`; both temporary `REVIEWED_UNREACHABLE` rows removed. Fixtures `SETTINGS`/`CONCEPTS_CLIENT` shared from `merged_vlm_service_doubles.py`. Last run before the catalogue-directory fix: 370 passed, 3 failed (composition: the `.cache/...` catalogue path, fixed to `data/...`). **Still to do:** rerun the three composition tests + the new catalogue-path refusal test; ruff / format diff / flake8 / mypy on changed files; the nine pinned digest tests and the other existing tests that read knowledge/merged profiles (digest, auto-reference config, generation retrieval config, knowledge server/service/api, wp12 service profiles, b3 setup); mutants (3-8 per part); docs once (README, `configs/README.md`, design/prompt docs, docs/note index, AGENTS.md = CLAUDE.md byte-identical if touched); Coverage map + Configuration impact + research table R-W1..R-W5 + `## C2-C3 report`; clean `.tmp/concept-wiring/`.
- 2026-10-16 (C3 checks, state at the 360K nudge): ruff check, `ruff format --check` (34 files already formatted; hand-applied from `--diff` because shell writes to tracked files are blocked), flake8 and mypy (win32 and linux, 362 files, `Success: no issues found`) are clean on the changed files. Catalogue directory fixed to `data/knowledge/concept-catalogue` (only `data/` is approved by `resolve_runtime_settings`; refusal test added). Full affected-test run in the background (`tests/unit` set of 46 files incl. digest, auto-reference, wp12 profile, knowledge server/api/service, requirement/generation runtime, all new files); result file is the slot output (re-run the same list if lost). **Remaining, in order:** (1) read the background result and fix any failure; (2) docs once: new note `docs/note/R3-concept-wiring.md` + index row in `docs/note/README.md`, short sections in `docs/knowledge-platform.md`, `docs/retrieval.md`, `configs/README.md` (concept-wiring keys table after the generation tables, overlays), one-line additions in `prompts/README.md` row `MERGED_VLM_V01` and `prompts/vlm/merged-vlm.md`, entry in `implementation-notes.md`; AGENTS.md/CLAUDE.md untouched (no rule change); (3) mutants on a scratch copy (3-8 per part: candidate cap `sent_concepts`, `not_run` withheld, failed-check -> `structural_failed`, binding containment (`any(text in excerpt)`), stale catalogue (revision compare), failure returns `()`, factory failure code, retrieval seconds in the deadline sum); (4) Coverage map + Configuration impact (C2-C3) + research evidence table R-W1..R-W5 + `## C2-C3 report` with the row-by-row Configuration audit, retained-literal classification, exact check output, `not_run`, four labels, the PM-decision-pending items (reranker/restorer pool members vs Gap 4; `sent_concepts` counts failed-check candidates; default=None instead of required-explicit for the two null blocks; client factory per retrieval; overlay deadlines unmeasured); (5) delete `.tmp/concept-wiring/`; (6) final reply of about 10 short lines.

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

### Coverage map (Gemini pre-mortem `.tmp/agy-work/concept-wiring-pm/REVIEW.md`, section 2; C1 to C3 together)

Status: **covered** (tracked test named), **covered upstream** (existing tracked test or the C1 parity golden), **deferred** (reason), **n/a** (reason). Test files are under `tests/unit/`.

| Row | Status | Evidence or reason |
|---|---|---|
| 1.1 NFC/NFD | covered upstream | `normalize_query` runs first (`concept_retrieval_stack`, prompt text of every stage); spans are of `normalize_query(text).text` (`test_concept_retrieval_contracts`, `test_property_a_returned_span_binds_exactly_the_requirement_that_contains_its_text`); window plans are in the C1 parity golden (`test_concept_stack_parity`); no new NFD property test |
| 1.2 zero-width, bidi | covered upstream | refused or removed by the existing D4 `normalize_query` tests; not re-tested here |
| 1.3 homoglyphs | deferred | lexical and dense matching are the fit-measured production scorers; identity-spoof defence belongs to `name-key-v1` (R3-NAME-IDENTITY), not to this wiring; no claim made |
| 1.4 unaccented | covered | `test_the_restorer_runs_only_when_a_lever_reads_it_and_the_prompt_is_eligible`, `test_without_a_restorer_lever_the_restorer_is_never_lent`, `test_a_failed_restorer_raises_its_closed_code` (`test_concept_retrieval_stack`); check verdicts in the C1 golden |
| 1.5 Thai, CJK | covered | `test_a_cjk_prompt_without_spaces_retrieves_and_spans_stay_inside_the_text`, `test_an_added_candidate_without_a_run_check_is_withheld_never_sent`, multi-language binding `test_the_binding_works_in_many_languages_without_per_language_rules` |
| 2.1 negated concept | covered | `test_a_whole_prompt_candidate_checked_structurally_travels_as_failed_inside_a_negation`, `test_a_failed_negation_check_enters_the_rule_net`, `test_a_concept_with_no_asset_in_the_bundle_is_unbound_and_failed_checks_enter_the_net` |
| 2.2 quantity, numerals | n/a | retrieval resolves concept mention, never a count; numeral names are the knowledge identity work (`name-key-v1`) |
| 3.1 other job's list | covered | `test_overlapping_jobs_share_nothing`, `test_overlapping_prompts_share_no_state`, `test_a_response_for_another_job_or_another_request_is_refused`, `test_a_response_for_the_same_job_but_another_text_is_refused` |
| 3.2 stale catalogue | covered (service side) | `test_a_new_index_revision_makes_the_old_catalogue_unusable_at_once`, `test_a_request_before_the_first_build_finishes_is_unusable_never_stale`, mutant M5; the wire carries `snapshot_id` and `catalogue_sha256`, and the service never serves another revision, so no client-side stale code exists |
| 3.3 identities bound | covered | `test_a_well_formed_response_validates_and_round_trips_canonically`, `test_the_profile_digest_binds_every_value_and_the_extra_identities`, `test_the_retrieval_summary_record_is_payload_free`; the contract requires every digest (`extra="forbid"`, 64-hex patterns). The "ledger_untrusted" consequence of the pre-mortem is not implemented: a failed retrieval caps the job (M2 rule), the summary records the digests |
| 3.4 id and label swapped | deferred | the client does not hold the catalogue (Q1: it belongs to the knowledge service), so it cannot check a label against it; ids and names are shape-checked (`_CONCEPT_ID`, name bound) and the response is bound to the request digest and the receiver-checked key |
| 3.5 parity drift | covered | C1 `test_concept_stack_parity` (9 tests) and `test_the_bulk_scorer_over_the_catalogue_matches_the_production_scorer` |
| 3.6 no source span | covered | `test_a_concept_without_a_source_span_stays_unbound`, `test_an_origin_without_a_source_window_carries_no_span` |
| 4.1 size limits | covered | `test_the_request_refuses_an_empty_text_a_bad_job_and_an_oversized_text`, `test_a_body_over_the_transport_bound_is_refused_while_streaming`, `test_the_response_size_is_bounded_before_and_while_buffering`, `test_more_concepts_than_the_profile_allows_is_refused`, `test_a_prompt_over_the_profile_bound_is_refused_before_any_work` |
| 4.2 versioning, strictness | covered | `test_models_refuse_unknown_fields`, `test_another_contract_version_is_named`, `test_a_request_the_strict_contract_refuses_is_a_422_before_the_service` |
| 4.3 HTTPS, service key | covered | `test_a_key_without_the_scope_never_reaches_the_service`, `test_the_route_itself_requires_a_marked_known_principal_holding_the_scope`, `test_the_service_principal_never_reaches_a_curator_route`, `test_the_concept_client_gates_remote_endpoints` (`test_config_effect_gates`), `test_the_authorization_must_be_a_bearer_bytes_value`, `test_the_key_is_not_in_the_repr_or_in_an_error` |
| 4.4 deadline | covered | `test_the_whole_call_is_bounded_by_the_retrieval_deadline`, `test_the_deadline_stops_a_slow_stage_and_releases_the_pool`, the two planning-deadline tests in `test_concept_wiring_config`, mutants M8 and M9 |
| 4.5 paths | covered | `test_the_catalogue_directory_must_resolve_under_data`, the relative-path validators; platform-neutral `PurePosixPath` and the project containment of `resolve_runtime_settings` (Hypothesis path property not added: deferred, existing containment tests cover the resolver) |
| 5.1 concurrent warm pool | covered (doubles) | `test_two_admitted_requests_overlap_instead_of_running_one_by_one`, `test_admission_is_bounded_and_waiting_requests_run_when_a_slot_frees`, `test_the_lender_unwraps_the_backend_and_releases_it_on_every_exit`; no H200 run |
| 5.2 cancel mid-load | covered (doubles) | `test_cancellation_is_never_turned_into_a_closed_code`, `test_a_load_that_outlasts_its_profile_timeout_fails_and_a_close_is_bounded`, `test_a_factory_failure_propagates_without_a_backend`, `test_close_cancels_a_build_that_is_still_running`; lease behaviour is the existing `ConceptModelPool` |
| 5.3 unload after drain | covered (doubles) | `test_a_model_failure_is_a_closed_code_and_releases_the_pool`, `test_close_stops_the_build_removes_the_file_closes_the_pool_and_refuses_new_work`; pool unload semantics are the existing pool tests |
| 5.4 warm pool on 8 GB | covered upstream | existing `concept_model_pool` profile guard; `test_members_under_other_gpu_lease_terms_than_the_pool_are_refused`, `test_a_member_on_another_device_than_the_pool_is_refused` |
| 5.5 embedder worker | n/a | the embedder is the external `embed-serve` (decision 364(3)); the service holds no worker process |
| 6.1 service down | covered | `test_a_transport_failure_returns_no_concepts_and_never_raises`, `test_a_transport_failure_and_a_timeout_have_their_own_codes`, `test_a_client_factory_that_fails_yields_no_concepts_and_the_closed_code`, mutants M6 and M7 |
| 6.2 partial rerank, NaN | covered upstream | C1 `RerankerCountError` path and the contract's finite-number checks (`test_an_evidence_entry_that_breaks_an_invariant_is_refused`); `test_a_failed_model_stage_raises_a_closed_code_and_clears_the_lexical_cache` |
| 6.3 `not_run` withheld | covered | `test_an_added_candidate_without_a_run_check_is_withheld_never_sent`, contract rule, mutant M2 |
| 6.4 timeout to empty | covered | `test_a_failed_answer_returns_no_concepts_and_keeps_the_code`, `test_the_whole_call_is_bounded_by_the_retrieval_deadline`; no cloud fallback exists in the source (the source has no cloud client) |

## C2-C3 report

R-258, R-261; decisions 359-362, 386-388, 399-403, 406, 407, 315, 364(3). Implementer: Sonnet 5.5 (`claude-sonnet-5-5`). Nothing committed (the PM commits). `merged_vlm.mode` is `off` in every committed profile.

**Result.** `merged_vlm.mode: on` now has a product concept source. The knowledge service serves `POST /knowledge-v1/concept-retrieval` (`concept-retrieval-v1`) over a catalogue built from its active concept records, with the C1 stack (embedder: external `embed-serve`; reranker and restorer: `ConceptModelPool` members). The correction and generation runtimes build a thin `KnowledgeConceptSource` from `merged_vlm.concepts`. Any failure yields no concepts (references drop, job capped), never a pass, never a cloud call. Owner note: [R3-concept-wiring](../docs/note/R3-concept-wiring.md).

**Changed and new files.**

- Source: new `concept_retrieval_contracts`, `concept_retrieval_client`, `merged_concept_source`, `concept_catalog`, `concept_retrieval_stack`, `concept_retrieval_service`, `concept_pool_loaders`; changed `config.py`, `knowledge_api.py`, `knowledge_server.py`, `knowledge_runtime.py`, `knowledge_service_identity.py`, `concept_window_scoring.py` (`forget_lexical`), `requirement_runtime.py`, `merged_vlm_edit.py`, `merged_vlm_generation.py`, `correction_gate.py`.
- Configuration: `concepts: null` in the 24 `merged_vlm` profiles and `concept_retrieval: null` in the 13 knowledge profiles; new `configs/overlays/concept-retrieval.example.yaml` and `merged-concepts.example.yaml`.
- Tests: new `test_concept_retrieval_contracts`, `_client`, `_stack`, `_service`, `test_concept_catalog`, `test_concept_pool_loaders`, `test_merged_concept_source`, `test_knowledge_concept_route`, `test_knowledge_concept_composition`, `test_concept_wiring_config`; changed `merged_vlm_service_doubles`, `test_merged_vlm_config`, `_assembly`, `_generation_wiring`, `_gate_wiring`, `test_config_effect_gates`, `test_knowledge_auto_bundle_inputs` (skips overlay fragments, which enable the route on purpose), `tests/support/config_effect_allowlist.py` (C1 and now-reachable rows removed; one gate row, one resolved-entry row, wire-model skip rows added).
- Docs (once, per rule 113): `docs/note/R3-concept-wiring.md` + index row, `docs/knowledge-platform.md`, `docs/retrieval.md`, `configs/README.md`, `prompts/README.md`, `prompts/vlm/merged-vlm.md`, `implementation-notes.md`. `AGENTS.md` and `CLAUDE.md` are unchanged (no rule change; still byte-identical).

**Checks (each once on the final bytes, worktree, project `.venv`, `PYTHONNOUSERSITE=1`, `-n 2`).**

- `test_slot` pytest on 46 affected files (the nine pinned-digest tests `test_auto_reference_off_golden` and `test_auto_reference_a9`, auto-reference config, `test_config`, config-effect, wp12 profile, knowledge server/api/service/auto-bundle, requirement and generation runtime, all new files): **2817 passed, 4 skipped, 1 failed** (4 skips are host symlink/short-name privileges on Windows). The one failure was `test_every_knowledge_profile_declares_the_route_disabled` reading my overlay fragment as a profile; fixed in the test (overlay fragments have no `schema_version`); that file plus `test_knowledge_concept_composition.py` then **70 passed, 1 skipped**. The composition test's allowed `failure` set was tightened to `== "catalogue_unusable"`.
- `ruff check`: `All checks passed!`; `ruff format --check`: `34 files already formatted` on the changed and new files (the two tests edited afterwards: `2 files already formatted`); `flake8`: no output (exit 0); `mypy` (project config, `--platform win32` and `--platform linux`): `Success: no issues found in 362 source files` each.
- `eol_check` on the edited tracked docs and test: `clean`.
- No full suite, GPU, network, download, install or paid call.

**Mutants (scratch copy of `src`, focused tests only, `-n 2`, `-x`): 9 run, 9 killed, 0 survived.** M1 `sent_concepts` cap `+ 1`; M2 `not_run` no longer withheld; M3a/M3b failed check without the `structural_failed` rule reason (edit, generation); M4 binding containment ignored (`if True`); M5 stale catalogue served (revision compare dropped); M6 client-factory failure raises; M7 unexpected retrieval failure escapes; M8 `retrieval_seconds` left out of the planning-deadline sum; M9 service deadline allowed to equal the API deadline. Each failed with real assertion failures (1-2 failed, the rest passing), not import errors. C1 had 10 further mutants.

**Research evidence (R-W1..R-W5; questions at section 7).**

| Question | Source | Read raw or summary | Finding | Class |
|---|---|---|---|---|
| R-W1 fit values behind r@5 0.910 | A0 pool run report under the root checkout `runs/retrieval-eval/reports/` (read-only), `r3-rerank-eval.example.yaml` | raw | windows `max_words` 4, `max_unspaced_characters` 6, `max_windows` 256, whole prompt on, `negation_scope` `phrase_v1`; channels `prompt_and_segments`, limit 50, RRF k 60, dense 1.0, lexical 0.5; pool 50/10/5/10, `max_of_original_and_restored`; checks `restored_check_v1` / `structural_check_v1`. Pinned by `test_the_overlay_block_is_the_a0_fit` and `test_the_committed_profiles_fit_the_a0_stack` | source-verified |
| R-W2 embedder and restorer call shapes | `evaluate_concept_retrieval.embed_texts`, `restore_prompts.py`, `embedding_gemma2_backend.py`, `diacritics_restorer_backend.py` | raw | query role for prompts, document role for the catalogue, count- and character-bounded chunks, identity re-checked; the restorer takes `[text]`. Tests: `test_the_runtime_embedder_chunks_by_count_and_characters_and_keeps_the_order`, `_uses_the_query_role_for_prompts`, `test_each_loader_initialises_precision_then_calls_its_factory_on_the_pool_device` | source-verified (doubles; no live call) |
| R-W3 `RetrievedConcept` subclass under `slots=True` frozen | Python 3.12.10 behaviour, CPU probe | experiment | `RetrievedConceptEvidence(RetrievedConcept)` as frozen/slots/kw_only works; the source keeps evidence in the returned objects, `build_merged_request` reads only the base fields. `test_a_plain_concept_object_without_evidence_is_unbound_never_guessed` | experiment |
| R-W4 concept-to-asset link | `knowledge_contracts.py`, `knowledge_index.py`, `concept_catalog.py` | raw | asset to concept through `asset.assertion_ids -> assertion.subject_id`; the production index is per `asset:role`, so the catalogue is built from concept records. `test_an_assertion_of_another_concept_never_lends_its_asset`, `test_a_shared_asset_is_listed_under_each_of_its_concepts` | source-verified |
| R-W5 job-record and digest places; pinned digests | `merged_vlm_generation.py`, `config.py` (digest payload, `exclude_if`), digest tests | raw | the summary sits outside every digest (`exclude=True` on the edit side, sibling key `merged_vlm.retrieval` on the job record); null blocks are omitted from dumps so the nine pinned profile digests are unchanged (their tests pass) | source-verified |

**Configuration impact (C2-C3, before the runtime edits).** New `knowledge.concept_retrieval` (knowledge service) and `merged_vlm.concepts` (caller), both validated in `config.py`, both `null` in every committed profile, enabling examples in `configs/overlays/`. Reused unchanged: `knowledge.embedding`, `concept_model_pool` and member profiles, reranker and restorer profiles, `knowledge.api`, `auto_bundle.principals` (scope added in the overlay only), `generation_pipeline.deadlines`, `correction.service.planning_timeout_seconds`.

**Configuration audit (row by row).** Override tests are in `test_concept_wiring_config` unless named; refusal = missing or invalid value refused.

| Operational value or behaviour | Validated configuration path | Validation | Example/profile | Non-default override and refusal tests | Retained-literal class |
|---|---|---|---|---|---|
| Caller endpoint | `merged_vlm.concepts.base_url`, `allow_remote_endpoint` | canonical URL, HTTPS off loopback unless allowed | `merged-concepts.example.yaml` | `test_a_non_default_client_value_is_stored_and_the_rest_stay`, `test_every_client_key_has_an_override_row`, `test_an_invalid_client_value_is_refused`, `test_the_concept_client_gates_remote_endpoints` | configurable |
| Caller key and CA | `api_key_file`, `tls_ca_bundle_file` | direct `.secrets` child; CA bundle rules | same | override row, `test_a_missing_client_key_is_refused`, `test_the_settings_refuse_a_bad_origin_a_foreign_key_path_and_a_long_connect_timeout` | configurable |
| Caller timeouts and bound | `connect_timeout_seconds`, `retrieval_seconds`, `max_response_bytes` | gt 0, finite, connect <= retrieval, `ge=1024` bytes (parser floor), planning-deadline sums | same | override and refusal rows, `test_the_retrieval_deadline_and_the_stage_budget_fit_the_pipeline_planning_deadline`, `..._correction_planning_deadline_too`, mutant M8 | configurable; the 1024-byte floor protocol-bound |
| Caller block presence | `merged_vlm.concepts` exactly when `mode: on` | cross-field | profiles declare null | `test_the_client_block_exactly_when_mode_is_on`, `test_every_committed_merged_profile_declares_the_concept_client_as_null`, `test_the_client_refuses_an_unknown_key` | configurable |
| Windows, channels, pool | `knowledge.concept_retrieval.windows`, `channels`, `pool` | typed, both channel weights not zero, vocabularies equal the stack's | overlay (A0 values) | `test_a_non_default_nested_value_is_stored_and_reaches_the_stack`, `test_every_nested_key_has_an_override_row_and_a_stack_reader`, `test_a_missing_nested_key_is_refused`, `test_an_invalid_nested_value_is_refused`, `test_both_channel_weights_zero_is_refused`, drift test `test_the_config_vocabularies_equal_the_stack_vocabularies` | configurable; vocabulary names protocol-bound |
| Sent concepts | `sent_concepts` | `ge=1`, `<= pool.documents` | overlay: 5 | `test_sent_concepts_reaches_the_stack`, `test_sent_concepts_may_equal_the_pool`, `test_a_non_default_top_level_value_is_stored`, refusal rows; mutant M1 | configurable |
| Pool and member profiles | `model_pool_profile` | relative path; members share device, lease terms, TF32; stack fits reranker bounds | overlay | `test_a_member_on_another_device_than_the_pool_is_refused`, `test_members_under_other_gpu_lease_terms_than_the_pool_are_refused`, `test_members_that_disagree_on_tf32_are_refused`, `test_a_stack_that_exceeds_the_reranker_bounds_is_refused_at_composition` | configurable |
| Catalogue location and build | `catalogue_directory`, `catalogue_build_seconds` | relative, resolves under `data/`; gt 0 | overlay | `test_the_catalogue_directory_must_resolve_under_data`, `test_the_build_is_bounded_by_the_profile_deadline`, top-level override and refusal rows | configurable; `data/` root artifact-bound |
| Prompt bound | `max_prompt_characters` | `<=` embedder input, reranker query, `4x <=` `api.max_request_bytes`; `le=65_536` | overlay: 2000 | `test_the_prompt_bound_must_fit_the_request_bytes_and_one_embedding_input`, `test_a_prompt_over_the_profile_bound_is_refused_before_any_work` | configurable; 65,536 protocol-bound (`MAX_WIRE_TEXT_CHARACTERS`) |
| Service deadline and admission | `retrieval_seconds`, `max_concurrent_requests`, `max_queue_requests` | deadline < `api.request_timeout_seconds`; concurrency <= `api.max_concurrent_requests`; queue `ge=0` | overlay (8 GB 150.0 s proposal) | `test_the_retrieval_deadline_must_be_below_the_api_deadline`, `test_the_admission_must_fit_the_api_concurrency`, `test_admission_is_bounded_and_waiting_requests_run_when_a_slot_frees`, mutant M9 | configurable |
| Route and scope | `knowledge.concept_retrieval` block with `auto_bundle` enabled and a `concepts:retrieve` principal | route needs the enabled service and a scope holder; a scope holder needs the route | overlay | `test_the_route_needs_the_enabled_service_and_a_scope_holder`, `test_a_scope_holder_without_the_route_is_refused`, route tests | route path and scope name protocol-bound |
| Block presence | `knowledge.concept_retrieval` null or set | profile | 13 profiles null | `test_every_committed_knowledge_profile_declares_the_route_as_null`, `test_a_null_block_is_left_out_of_the_digest_payload_and_a_set_one_is_kept`, composition tests | configurable |
| Embedder | `knowledge.embedding` (unchanged), external `embed-serve` | existing validation | existing profiles | `test_the_block_needs_the_owned_production_embedding_runtime`, `test_the_runtime_embedder_refuses_anything_but_the_identity_it_established` | artifact-bound identity |
| Lifecycle | pool `unload_when_idle` / warm profile (unchanged), service start and close | existing pool profile guard | pool profiles | `test_the_concept_service_starts_with_the_app_and_closes_before_production`, `test_close_stops_the_build_removes_the_file_closes_the_pool_and_refuses_new_work` | configurable |

**Retained literals in the changed path, classified.** `concept-retrieval-v1`, the route, `concepts:retrieve`, the failure vocabularies, `structural_failed`, origin and check names, identifier regexes, `MAX_WIRE_*` bounds: `protocol-bound`. `structural_check_v1`, `restored_check_v1`, the `data/` catalogue root: `artifact-bound`. Hex-digest patterns and the redirect, media-type and decoding refusals of the client: `safety-bound`. Test doubles and fixture values: `test-only`. **No `defect`.** The old clients' `le=120.0` connect-timeout clamp was not copied (decision 315).

**Deviations and decisions pending user review (PM decision pending user review).**

1. Reranker and restorer are in-process `ConceptModelPool` members of the knowledge host, not served processes (none exists; decision 399 approved the pool); the retrieval task's Gap 4 wording differs. The stack depends on two ports, so a later served reranker replaces the loader only.
2. `sent_concepts` counts failed-check candidates too (my reading of the PM's Q3 "plus failed"); one cap, rank order.
3. Both new blocks are `default=None` plus `exclude_if` null, not required-explicit: required-explicit broke 110 tests that re-validate a dump and would move the nine pinned digests. A test proves every committed profile declares both as null.
4. The client source takes a client factory and reads key and CA bundle per retrieval; assembly stays inert, a missing key gives `client_unavailable` (no concepts, job capped).
5. Overlay deadlines (8 GB 150.0 s, H200 30.0 s) are unmeasured proposals; the catalogue sits under `data/knowledge/concept-catalogue` because `resolve_runtime_settings` approves only `data/`.
6. Not implemented from the pre-mortem: client-side label check (3.4), `ledger_untrusted` on a missing digest (the contract refuses it instead), homoglyph test (1.3); reasons in the Coverage map.

**`not_run`.** Full suite (the Ubuntu CI of a push is canonical); any GPU, live-model, network, paid, H200 or Linux run; quality or latency measurement of the whole flow (M5); the Hypothesis `explore` profile; reviewer pass. Every pool, embedder, reranker, restorer and HTTP peer in the tests is a labelled double, never live evidence.

**Scratch and hygiene.** `.tmp/concept-wiring/`, `.tmp/pytest`, `.tmp/hypothesis` and `.tmp/tests` removed; `.ruff_cache/` (ignored) remains in the worktree root because a shell delete there is blocked. No server or subprocess left running, no Git write, `.secrets/` and `runs/` untouched.

**Four labels.** User requirements: R-258, R-261 and decisions 359-362, 386-388, 399-403, 406, 407 as the brief states them. PM decisions: Q1-Q5 (route plus client, catalogue from records, required `sent_concepts`, unbound span-less candidates, C2/C3 split). Agent findings: items 1-6 above and the 110-failure finding behind item 3. Live evidence: none (CPU tests with labelled doubles only).

## C1-C3 review (Sonnet)

Reviewer: Sonnet 5.5 (`claude-sonnet-5-5`), fresh, single pass (decision 112), read-only. Range `b0321642..7e352767`. Probes ran in scratch `.tmp/review-c1c3/` (removed afterwards). No product edit, no Git write.

**Verdict: RETURN** (one P2, F1; everything else P3 or a ruling).

### Findings

| ID | Sev | Where | Evidence |
|---|---|---|---|
| F1 | P2 | `src/image_correction/concept_catalog.py:97-104` (`_active_approved`, `build_concept_catalogue`) | `reproduced` |
| F2 | P3 | `src/image_correction/correction_gate.py:178`, `:361` | `reasoned` |
| F3 | P3 | `src/image_correction/generation_pipeline_runtime.py:1094` | `reasoned` |
| F4 | P3 | pre-mortem items (client label check, homoglyph test, `ledger_untrusted`) | `reasoned` |

**F1 (P2, reproduced): the concept catalogue ignores the rights gate that production text indexing applies.**
- *Input/probe:* scratch test `.tmp/review-c1c3/test_probe_rights.py`. It takes `simple_records()` from `tests/unit/test_concept_catalog.py`, appends a `RightsPolicy(policy_id="rights-1", permissions={})` (an explicit policy that grants nothing), and calls `build_concept_catalogue(records, text_projection="semantic_text_v3")`.
- *Observed:* the catalogue still lists `["pho-bo"]` with its asset ids. The probe's assertion passed.
- *Expected:* a concept whose asset (or source-asset) rights do not grant INDEX_TEXT, or whose grant has expired, is not retrievable text. Production applies this in `knowledge_index.py:442` (`class_permits(rights, RightsClassUse.TEXT_INDEX, ...)`), `:595` (`_may_index_text(source_rights, evaluated_at)` plus `class_permits`) and `:875` (`_may_index_text`: INDEX_TEXT granted, expiry). The catalogue only filters on active/approved/non-withdrawn status.
- *Impact:* a rights-denied or expired asset's mention text and its asset id become retrievable. Its concept can be sent to the VLM and bound as a generation reference through `generation_inputs`, which reaches the editor/generator. That is a wrong-authorization defect, and it contradicts the fit-parity claim in `docs/note/R3-concept-wiring.md` (the catalogue was checked for scoring parity, not for admission parity). Separately, `simple_records()` carries a dangling `rights_policy_id="rights-1"` and no test covers rights, so the gap is invisible to the suite.
- *Minimal fix:* in `build_concept_catalogue`, resolve the asset's `rights_policy_id` (and the source asset's) and reuse the production predicates from `knowledge_index` (`_may_index_text` and `class_permits(TEXT_INDEX)`) with an `evaluated_at` taken from the service clock. Do not copy them. A missing or unresolvable policy is refused (concept excluded). Add tests: denied, expired, missing policy (excluded) and granted (kept). Mutate the predicate once.
- *Bug class:* sibling form of "second projection of an authorization gate". Also check that `forget_lexical`/window scoring never receives text of an excluded concept. The cache is text-keyed, so this follows from the fix.

**F2 (P3, reasoned): `merged_retrieval` is carried but never consumed.** `PreEditorOutcome.merged_retrieval` (`correction_gate.py:178`, set at `:361`, `exclude=True`) has no reader in `src`. The observation reaches the job record only through the generation `retrieval` sibling key. Either consume it for the edit record or drop the field. No wrong result.

**F3 (P3, reasoned): stale wording.** `generation_pipeline_runtime.py:1094` still says "with an injected concept source", although the product source is now the knowledge client. Operator-facing error text only.

**F4 (P3, reasoned): three pre-mortem items are not implemented.** See ruling 4.

### Rulings on the four requested points

1. **Reranker and restorer as in-process pool members of the knowledge host: not a conflict, a documented deviation.** Decision 364(3) forbids hosting an *embedding* model in the knowledge service. The embedder stays external (`RuntimeEmbedder` over `embed-serve`, identity checked per batch), and I found no embedding weights loaded in the host. Gap 4/Q3 (task lines 49 and 112) wanted served `rerank-v1`/restorer processes, but none exist, and decisions 388/399 explicitly define the in-process `ConceptModelPool` under the host GPU lease. Harm assessment:
   - *8 GB:* members load on demand under the host lease and unload on queue drain (`unload_when_idle`); use is sequential with no hold-and-wait, so there is no co-residency with the editor beyond the lease. The cost is a cold load per burst, within the (unmeasured) 150 s overlay deadline. No wrong result.
   - *H200:* `warm_pool` keeps both resident, a user-approved profile in the overlay. The harm is coupling: a restart or OOM of the knowledge host loses the reranker too, and the knowledge deployment now needs the GPU stack. This is acceptable only because the failure path is closed (`restorer_failed`/`reranker_failed` give no concepts and the cap).
   - Keep the item pending user review in `tasks/STATUS.md` as the PM already logged. Not blocking.
2. **`sent_concepts` counting failed-check candidates: acceptable, P3 at most.** A `failed` check keeps the concept visible to the VLM, and the rule net records `structural_failed`, so a failed candidate cannot survive M2 (rule net exclusion). The cost is that one failed candidate can displace a passing one inside the cap. That is a recall effect, not a pass hazard. A profile switch is optional follow-up.
3. **Both blocks `default=None` instead of required (decision 315): acceptable, with a condition.** Decision 315 forbids hidden *material defaults*. `None` means the feature is off and `merged_vlm.mode: on` without `concepts` is refused by `validate_concept_source`, so nothing material is defaulted. The condition (met): every committed profile declares both keys as null (`test_concept_wiring_config`) and every enabled field is required inside the block. Required-explicit would have moved nine pinned digests.
4. **The three unimplemented pre-mortem items: non-blocking.**
   - *Client-side label check:* the strict wire model already refuses unknown fields and the service owns the vocabulary, so a client-side label check would only duplicate it. P3.
   - *Homoglyph test:* spans are taken over `normalize_query(text).text` and `_hydrate` refuses a span past the text or with no alphanumeric character. Binding is by substring over normalized excerpts. A homoglyph can only miss a bind (a drop plus cap), never create one. Add the test as hardening; P3.
   - *`ledger_untrusted` on a missing digest:* a missing digest already fails `request_sha256` verification (`_verified`) and yields no concepts and the cap, so it fails closed. P3.

### Coverage table

| Dimension | Result |
|---|---|
| C1 parity: golden pre-move? delegates hold no copies? | **Clean.** The scripts layer rebuilt from `git show b0321642:` (five base files over the HEAD tree) reproduced `parity_golden.json` exactly: shared, scripts rows and stopped all equal, with the overlay and the absence of `fused_group_top` asserted. Scripts delegate to the `src` modules. |
| Wire evidence, refusal of missing/malformed fields | **Clean.** `extra="forbid"`, strict float/int, finite checks, duplicate keys refused, response `check_response` invariants, `request_sha256` and job id verified. |
| Bounds, HTTPS, service key | **Clean.** Bounded streaming read, no redirect, `trust_env=False`, scope `concepts:retrieve`, HTTPS off loopback, key and CA read per call. |
| Deadlines, cancellation | **Clean.** One `asyncio.timeout(retrieval_seconds)`, client single attempt, `CancelledError` re-raised, cross-field budget in `validate_merged_vlm`. |
| Failure gives no concepts and the cap; no pass; no cloud fallback | **Clean.** Every failure returns `()`, and the M2 rule drops and caps. |
| Lifecycle (8 GB lease, H200 warm pool) | **Clean on reading.** Load on demand, unload on drain, sequential members. Live behaviour `not_run`. |
| Unicode | **Clean, P3 hardening.** See ruling 4. |
| Catalogue admission and rights | **F1 (P2).** |
| Tests fail on old code | Mutants X1-X3 (below) killed; no old-code replay needed beyond that. |
| Configuration audit (decision 315) | **Clean** apart from ruling 3. Profile values, overlays and refusals are covered. The overlay deadlines are unmeasured proposals and say so. |
| Docs | **Clean** apart from F3, and the note needs the F1 fix recorded. |

### Checks run (reviewer)

- C1 parity probe: shared, rows and stopped all equal to the tracked golden (probe `probe_base_parity.py`).
- F1 probe: reproduced (above).
- Hypothesis `--hypothesis-profile=explore` on the three new property test files: 89 passed.
- Extra mutants, focused tests only, `-x`: **X1** (`merged_concept_source.py`, span-past-text check set to `if False`) killed; **X2** (`concept_retrieval_client.py`, `request_sha256` comparison set to `if False`) killed; **X3** (`concept_retrieval_contracts.py`, plain-vs-`not_required` check) killed. Each failed on a real assertion.
- `not_run`: full suite (worktree rule), GPU, live models, network, H200, 8 GB measurement, Windows/Linux CI, Ruff/mypy rerun (author's run not repeated, decision 111).

Scratch `.tmp/review-c1c3/` removed. No process left running.

## Fix round 1 report

Implementer: Sonnet 5.5 (`claude-sonnet-5-5`), fresh session, decision 112 (the whole list in one attempt). Nothing committed (the PM commits). R-258, R-261 (decision 386). Brief: the F1-F4 list above plus the deadline budget. The brief is the plan (no new Step 0: the task's Step 0 and the amended design stand).

**Result.** F1 fixed with production predicates (not copies); F2 fixed by removal; F3 fixed; F4 all three items implemented and fail-closed; P3.1 by design; deadline budget table and an H200 proposal (unmeasured) below; the in-process pool deviation is recorded as a pending PM decision.

### Fixes

| ID | Fix | Where | Tests (new or changed) |
|---|---|---|---|
| F1 | The catalogue applies the production text-index rights gate to each asset and to each assertion's source evidence at the service clock, with the profile's `knowledge.index.rights_class_uses`. New public helpers in `knowledge_index`: `resolve_rights_policy`, `source_evidence_rights`, `text_index_permitted`; the production source-evidence check of `_join_assertion` now calls the last two (same behaviour). A missing, inactive, foreign-kind, denied, unknown-by-omission or expired policy, or a rights class without `text_index`, excludes the asset, its facts and its id (production raises on a missing link, the catalogue excludes). `ConceptCatalogue.rights_horizon` (first expiry among policies that admitted something, outside the digest) makes `ConceptRetrievalService` treat the catalogue as unusable and rebuild once its clock passes it. The service takes an injectable `now` (default UTC now). | `concept_catalog.py`, `knowledge_index.py`, `concept_retrieval_service.py` | `test_concept_catalog`: denied / omitted / unknown, granted, expired (boundary: `expires_at == now` refuses), horizon (earliest of the admitting policies, an unused expired policy never sets it), missing / draft / wrong-kind policy, naive time refused, rights class (absent from the map, empty, granted), source-evidence policy (granted, denied, omitted, expired, class, missing, source document missing), denied asset beside a granted one for one concept (fact text and id both excluded). `test_concept_retrieval_service`: a lapsing grant makes the catalogue unusable until rebuilt. Fixtures now carry a rights policy and a source document; `catalogue_of` replaces direct calls |
| F2 | Removed `PreEditorOutcome.merged_retrieval`, the gate trace and `MergedEditPlan.retrieval`. Reason: no edit record has a slot for it (`merged_seconds` is the same kind of in-process observation and is read by tests only); wiring one would change a digested record. `correction_gate.py` returns to the base bytes for that part. The generation record keeps `merged_vlm.retrieval`. | `correction_gate.py`, `merged_vlm_edit.py` | the observation test and its mode-off assertions removed from `test_merged_vlm_gate_wiring` |
| F3 | Stale "injected concept source" text fixed in the error message, the `MergedVlmSettings` docstring and the `RequirementAuditRuntime` comment | `generation_pipeline_runtime.py`, `config.py`, `requirement_runtime.py` | `test_the_generation_step_is_refused_without_the_service_or_the_concept_source` matches the new text |
| F4a | Client-side label check: a concept name is accepted only in the catalogue's form (NFC, trimmed), else `response_refused` (no concepts, cap). The client holds no catalogue (service isolation), so the id-to-label authority is pinned where the catalogue is: every response entry equals the catalogue entry of its own id. Finding for the PM: a client cannot detect a consistent id/label swap by itself. | `merged_concept_source.py` | `test_a_name_in_another_form_than_the_catalogue_emits_refuses_the_response` (4), `..._is_kept_for_any_script`, `test_every_response_entry_is_built_from_the_catalogue_entry_of_its_own_id` |
| F4b | Homoglyph tests: Cyrillic, Greek and fullwidth lookalikes of `pho` never raise the lexical score, never get a recognised probability and never carry a span over the spoofed word (stack with the real lexical scorer); a lookalike mention never binds the requirement of the Latin spelling and the Latin one never binds the lookalike's (binding). No code change was needed (`normalize_query` is NFC, not NFKC). | tests only | `test_a_homoglyph_spelling_never_retrieves_the_latin_concept` (6), `test_a_lookalike_spelling_never_binds_the_requirement_of_the_latin_one` (5) |
| F4c | `ledger_untrusted` on a missing digest: an `ok` reply whose identity (snapshot id and five digests) is missing, null, incomplete or malformed is the client code `identity_unbound` (not `response_invalid`). `RetrievedConcepts.identity_unbound` carries it; generation sets `trusted = False` (cap `ledger_untrusted`, retrieval skipped, plain prompt); the edit gate returns `planner_incomplete` with `merged_vlm_unavailable:identity_unbound` before any audit. Any other failure keeps the old behaviour. | `concept_retrieval_client.py`, `merged_concept_source.py`, `merged_vlm_generation.py`, `merged_vlm_edit.py`, `generation_pipeline.py`, `correction_gate.py` | client: complete identity accepted, 15 defect shapes give `identity_unbound`, a failed reply needs none, another defect stays `response_invalid`; source: marked only for that code; gate: blocks whatever the ledger; job: `ledger_untrusted` cap and skipped retrieval with a bound control |
| P3.1 | By design (the cap `sent_concepts` ends the walk; ranks below it are not evaluated for `withheld`). No change. | none | none |

### F1 sweep (bug class: a second projection of an authorization gate)

Every path of this diff that turns a knowledge record into a candidate, a reference or a wire field:

| Path | Result |
|---|---|
| `build_concept_catalogue` (the only reader of `KnowledgeRecord` in the diff; fed by `compose_concept_retrieval_service.load_records` from `store.list_current`) | **fixed**: asset policy and source-evidence policy gate, at the service clock |
| Catalogue text consumers: `stage_catalogue_snapshot` (deny-all records), `WindowScorer`, `forget_lexical`, the embedder and the reranker documents | follow from the fix: they receive only `CatalogueConcept.text`, built after the gate (`test_a_denied_asset_lends_neither_its_fact_nor_its_id_to_a_shared_concept`) |
| `ConceptRetrievalService._response` | name, description and asset ids come only from `by_id[concept_id]` of the catalogue; pinned by the new test |
| Time: a grant that ends after the build | `rights_horizon` and the rebuild (new test); the production index is static per revision for the same reason, the catalogue is stricter |
| `KnowledgeConceptSource.generation_inputs` | read, unchanged: it selects among the references already in the frozen bundle (rights-checked at freeze); a concept's asset ids can pick a reference, never add one |
| `KnowledgeConceptSource.edit_inputs` | reads no asset id |
| Wire models | carry only what the catalogue holds; no record access |

Not covered, by design: a rights policy replaced inside one active revision is seen at the next revision (as in the production index).

### Deadline budget (item 5): H200 full flow, unmeasured except where marked

R-261 T8: full-flow latency target <= 40 s (p95, normal path, models loaded; R-249), hard limit 1 min (decision 386). Both are measured gates. The committed profile caps below are failure deadlines, not latency expectations: their generation-pipeline sum (120 + 120 + 360 + 1800 + 900 = 3300 s) is far above 60 s, so the hard limit is not enforced by caps and only the planning phase can be compared with it.

| Stage | Cap key | H200 value | Normal-path expectation | Note |
|---|---|---|---|---|
| Concept retrieval, service | `knowledge.concept_retrieval.retrieval_seconds` | overlay comment before this round: 30.0 (proposal); **now 19.0 (proposal)** | about 1 s with a warm pool (the PM's figure from the A0 pool eval; not re-derived here) | must stay below `knowledge.api.request_timeout_seconds` |
| Concept retrieval, caller | `merged_vlm.concepts.retrieval_seconds` | before: 30.0; **now 20.0** | same | counted with the merged stage in both planning deadlines |
| Merged VLM stage (derived, no key) | `local_attempts x local_timeout_seconds + escalation_timeout_seconds + requirement_planner.cleanup_timeout_seconds` | 1 x 6.0 + 9.0 + 25.0 = **40.0** | one local call, no escalation (the chain is local only), no cleanup reserve; call latency unmeasured (M5) | the stage cap alone equals the whole 40 s target |
| Planning phase (caller + stage) | `generation_pipeline.deadlines.planning_seconds` 120, `correction.service.planning_timeout_seconds` 600 | before: 30.0 + 40.0 = **70.0**; now 20.0 + 40.0 = **60.0** | about 1 s + one call | 70.0 exceeds the 60 s hard limit; the single 30.0 cap was 75% of the 40 s target |
| Rest of generation | `deadlines`: reference retrieval 120, enhancement 360, generation 1800, verification 900, job 3600 | as committed | unmeasured | failure deadlines |
| Rest of edit | `correction.service`: reference 300, support 600, candidate 1800, job 4800 | as committed | unmeasured | failure deadlines |

**Proposal (unmeasured): H200 caller 20.0 s, service 19.0 s; 8 GB unchanged at 150.0 s** (8 GB latency is reported, not gated). Reasons:

1. Caller 20.0 + merged stage 40.0 = 60.0 s: the sum of the two caps equals the 60 s hard limit with zero margin and exceeds the 40 s target (30.0 gave 70.0). The limit is a measured gate, not cap-enforced (corrected in R3-CONCEPT-BUDGET, Concept D2; the planning deadlines that do bound the phase are 120 and 600).
2. 20 times the warm figure (about 1 s): room for queueing behind `max_concurrent_requests` and for one cold load.
3. A deadline that cancelled a cold load aborted it (`resources.py` `_start`: on cancellation the resource is stopped and the error re-raised), so a cap shorter than the cold load kept the pool from ever warming. **Superseded by R3-CONCEPT-BUDGET:** in a warm pool the load is owned by the pool, bounded by the member load timeout (300 s) and the lease wait (60 s); a first call after a restart or after the 900 s idle grace that needs more than 19 s still fails closed (`retrieval_timeout`, no concepts, capped, never a pass), but the load finishes and the next request is served warm. The 8 GB on-demand pool keeps the load with its request.
4. Service 1 s below the caller so the service's closed `retrieval_timeout` arrives before the client cuts the connection.

Follow-up for a PM decision: a warm-up path (pre-load at service start under the host lease, outside any request deadline) would let the cap fall to about 5 s (5 times the warm figure, 12.5% of the target). It changes the reviewed "zero startup model loading" behaviour, so it is not done here. No committed profile changes (`concepts` and `concept_retrieval` stay null); only the overlay comments, `configs/README.md` and the note carry the new numbers.

### PM decision pending user review (item 7)

**Reranker and restorer as in-process `ConceptModelPool` members of the knowledge host, not served processes.** Against the retrieval design (Gap 4, Q3: served `rerank-v1` and restorer processes). Basis: no served wrapper exists, decisions 388 and 399 define the pool, and the stack depends on two ports so a served process replaces the loader only. Both reviews call it a documented deviation, not a conflict (decision 364(3) concerns embedding models; the embedder stays external). Cost: the knowledge host now needs the GPU stack, and a restart or OOM there loses the reranker; the failure path is closed. Keep it in `tasks/STATUS.md` as pending user review.

New in this round and pending too: (a) F4c makes an unbound identity an untrusted plan (stricter than a plain failure; reversible by deleting the two reads of `concepts_unbound`); (b) the F2 removal leaves the edit path without a retrieval summary until M3b gives the edit record a slot; (c) the H200 proposal and the warm-up follow-up above.

### Checks (once, on the final bytes; CPU only, nothing else run)

| Check | Result |
|---|---|
| `test_slot`, `-n 2`: catalogue, stack, client, service, source, gate, generation wiring, knowledge-index, composition, route, wiring-config, assembly, region-replan, merged-config, contracts, pool-loader files | 681 passed, 2 skipped (Windows symlink privilege) |
| `test_slot`: service, correction-gate, generation-pipeline-failures, config-effect-gates, best-effort-edit | 258 passed |
| `test_concept_catalog.py` again after the mutant-driven test added below | 27 passed |
| ruff check / ruff format --check / flake8 (project config) | clean (the one test file edited last: re-checked, clean) |
| mypy `--platform win32` and `--platform linux` | no issues in 362 source files each |

The full suite, GPU, network, paid calls and downloads were not run (worktree rule; the Ubuntu CI of the push is the canonical run).

### Targeted mutants (scratch copy `.tmp/fix1/mut`, focused tests, `-n 2`)

| Mutant | Line | Result |
|---|---|---|
| A: `text_index_permitted` always true | `knowledge_index.py` | killed (7 failures) |
| B: the asset's own-policy gate skipped | `concept_catalog.py` | **survived at first** (the source-evidence gate hid it: every fixture's source belonged to the same asset); new test `test_the_own_policy_of_the_asset_gates_it_whatever_its_source_evidence_grants` (own policy denied, source evidence granted) kills it |
| C: the source-evidence gate skipped | `concept_catalog.py` | killed |
| D: `_rights_lapsed` always false | `concept_retrieval_service.py` | killed (lapse test) |
| F: `trusted = False` removed | `generation_pipeline.py` | killed (`ledger_untrusted` missing) |
| G: the `unbound or` clause removed | `correction_gate.py` | killed (gate no longer blocks) |

Each mutant was reverted and the scratch file compared byte-identical with the worktree. `not_run`: a mutant of the client identity check (E) and of the name-form check (H) (cap of 6); both are pinned by their own parametrized tests (15 and 4 shapes).

### Configuration audit delta (rows changed in this round)

| Item | Class / value | Config, example, override test, refusal test |
|---|---|---|
| Rights classes used by the catalogue | reused `knowledge.index.rights_class_uses` through `runtime.retrieval.rights_class_uses` (no new key) | existing profile and example; catalogue override test (class map absent, empty, granted) and refusal (denied, unknown, expired, missing policy) |
| Catalogue evaluation time | argument, no default; naive time refused | `test_a_naive_evaluation_time_is_refused` |
| Service clock `now` | `safety-bound` seam, default the UTC wall clock (expiry must follow real time); tests inject a clock | `test_a_rights_grant_that_lapses_...` |
| `identity_unbound` code | `protocol-bound` (closed client code of the wire contract) | client tests |
| Name form (NFC, trimmed) | `protocol-bound` (the catalogue's own normal form) | `test_merged_concept_source` |
| H200 retrieval caps 20.0 / 19.0 | `configurable`, proposal only; committed profiles unchanged (`concepts` and `concept_retrieval` stay null) | overlay comments, `configs/README.md`, this table |
| Literals retained in the changed path | none classed `defect` | |

### Labels

- **User requirements:** R-258, R-261 (40 s target, 1 min hard limit, decision 386); decisions 112, 130, 315, 364(3), 388 as cited.
- **PM decisions pending user review:** the in-process reranker and restorer; F4c (unbound identity = untrusted plan); F2 removal; the H200 values and the warm-up follow-up.
- **Agent findings:** the own-policy mutant survival and its test; the F1 sweep; the finding that a client cannot detect a consistent id/label swap; the cold-load-versus-cap interaction (read from `resources.py`, not run).
- **Live evidence:** none. Every H200 number is an unmeasured proposal; the 1 s warm figure is the PM's, not re-derived.

## Fix round 1 delta review (Sonnet)

Reviewer: Sonnet 5.5 (`claude-sonnet-5-5`), fresh, delta only (`2f9f0dcc..b6418ea7`), decision 112 step 4. Read-only; no product edit, no Git write. Scratch `.tmp/rev-fix1/` removed; no process left running.

**Verdict: READY.** F1 to F4 are fixed. No P0 to P2 defect found. Two P3 items (one test gap, one wording/risk note).

### Findings (all non-blocking)

| ID | Sev | Where | Evidence |
|---|---|---|---|
| D1 | P3 | `tests/unit/test_concept_catalog.py:402` (`test_the_horizon_is_the_first_expiry_among_the_policies_that_admitted_something`) pinning `concept_catalog.py:248` | `reproduced` (mutant survived) |
| D2 | P3 | task table lines 459-466 (deadline budget wording and cold-load risk) | `reasoned` |

**D1 (P3, reproduced): the horizon test never has two expiring policies at once.** Mutant `rights_horizon=min(expiries)` to `max(expiries)` (scratch copy, `test_concept_catalog.py` plus `test_concept_retrieval_service.py`, `-x`): **63 passed, the mutant survived.** Cause: in each scenario only one admitted policy has an expiry (`later`, then `soon`), so min equals max; the test name claims "first expiry among" but cannot tell. The same test leaves out an expiring *source-evidence* policy that sets the horizon (`(own_rights, source_rights)` tuple). The code is correct (`min`, and both policies are in the tuple, read at `concept_catalog.py:217-221`). Impact if it regressed: after the first grant lapses the catalogue would stay usable until the last one does, so an expired asset's text and id stay retrievable (the F1 defect in its time form). Minimal fix: one test with two admitted policies that expire at different times (one on an asset, one on a source-evidence asset, and a third asset) and assert the earliest; mutate `min` again. Not blocking: the code is right and the lapse test (`>=` boundary mutant, below) kills the rebuild path.

**D2 (P3, reasoned): the deadline table overstates one claim and under-sells one risk.**
- *Arithmetic is right:* the H200 profile has `local_attempts 1`, `local_timeout_seconds 6.0`, `escalation_timeout_seconds 9.0` (`configs/linux-h200.yaml:1813-1815`) and `cleanup_timeout_seconds 25.0` (`:751`), so the stage is 1 x 6.0 + 9.0 + 25.0 = 40.0 (`config.py:8735`), and 20.0 + 40.0 = 60.0. The 8 GB value 150.0 and the service 19.0 below the caller 20.0 are consistent with the cross-field rules (`config.py:5864`, `:10418`).
- *Overstated:* "the planning phase alone can never exceed the hard limit" holds only for the sum of the two caps. The enforced planning deadlines are 120 (`generation_pipeline.deadlines.planning_seconds`) and 600 (`correction.service.planning_timeout_seconds`), so nothing stops planning at 60 s. The worst case of those two caps equals the hard limit exactly (zero margin) and exceeds the 40 s target. The table does say the caps are failure deadlines and the hard limit is not cap-enforced, and that the normal path (about 1 s plus one call) is unmeasured, so the proposal does not "fit" the 40 s target and 60 s limit by arithmetic; it fits only if M5 measures the normal path. It is an unmeasured proposal in overlay comments, so this is not a defect.
- *Risk to carry into M5:* the 19.0 s cap includes a cold load. I read `resources.py:762-784` (`_start`): a cancelled start stops the resource and re-raises, so a cold load longer than 19.0 s would be cancelled on every request, the pool would never warm, and every H200 job would fail closed (capped, never a pass) *(superseded by [R3-CONCEPT-BUDGET](R3_CONCEPT_BUDGET_TASK.md): a warm pool owns its load)*. The table states this; it makes the warm-up follow-up a precondition of the 19.0 value rather than an optimisation, unless M5 measures a cold load under the cap.

### Per-item verdicts

| Item | Verdict | Evidence |
|---|---|---|
| **F1** same production predicates | **Fixed.** | `knowledge_index.py:583-585` now calls `source_evidence_rights` and `text_index_permitted`; I compared the old inline block: same record lookups with the same owner arguments (`asset_record` for the source document and the source asset, `source_asset` for its policy), same domain check, same `_may_index_text and class_permits` pair, same raised message. Same behaviour; `test_knowledge_index.py` (all of it) passes. Production's own asset gate (`:440-442`) is untouched. |
| F1 probes | **Pass** (tests read and run, 290 passed, 2 skipped for Windows symlink privilege, over catalogue, service, client, source, knowledge-index, gate and generation wiring). | Denied, omitted and unknown decisions: excluded. Granted: kept. Expired at `now`, before `now`: excluded; boundary `expires_at == now` refused, as production (`evaluated_at < expires_at`). Missing, draft and wrong-kind policy: excluded. Class absent, empty or lacking `text_index`: excluded. Source evidence: denied, omitted, expired, class, missing policy, missing source document: excluded. A denied asset beside a granted one keeps neither fact nor id. A naive expiry raises `KnowledgeIndexError` inside the helper and the catalogue catches it, so it is excluded. |
| F1 lapse and rebuild | **Fixed.** | `_current` (`concept_retrieval_service.py:337-349`) returns `None` once `now >= rights_horizon` and kicks one rebuild; `_response` data comes only from the catalogue. Mutant `>=` to `>` killed by `test_a_rights_grant_that_lapses_makes_the_catalogue_unusable_until_it_is_rebuilt`. The horizon takes only policies that admitted something; a policy expiring between `evaluated_at` and activation is covered because it is in the horizon. A rebuild after total lapse raises "no retrievable concept" before any embedding, so it fails closed and cheaply. |
| F1 sweep | **No ungated path left in the diff.** | The author's table checks out: `build_concept_catalogue` is the only reader of `KnowledgeRecord`; `generation_inputs` selects among already-frozen references; `edit_inputs` reads no asset id. Unchanged and not re-reviewed: `load_records` reads the current heads (`knowledge_server.py:411`) while the cache key is the active index revision, so a head newer than the index is gated by rights only (assertion/domain checks the production index also applies are not repeated here). Not part of this delta; the rights gate is now the same, so no unauthorised text is reachable. Worth a P3 note for the next round if the PM wants the catalogue pinned to the indexed revision. |
| F2 removal | **Clean.** | No reader or writer of `merged_retrieval`, `trace.retrieval` or `MergedEditPlan.retrieval` remains in `src`, `tests`, `docs` (only the note that records the removal). `correction_gate.py` change is the removal plus the F4c lines. |
| F3 stale text | **Fixed.** | `generation_pipeline_runtime.py`, `config.py:` docstring and `requirement_runtime.py` comment name the knowledge client (or an injected one, which assembly still accepts); no "injected concept source" text remains in `src`, `docs`, `prompts`, `configs`. |
| F4a name form | **Fixed.** | `_check_label` refuses a name that is not `NFC(name).strip()`; the catalogue builds names exactly that way (`concept_catalog.py:260`), so a real response cannot be refused for its own name. The refusal is `response_refused` (no concepts, cap). Residual, already stated by the author: a consistent id/label swap is not detectable by a client; the service pins id to entry. |
| F4b homoglyphs | **Fixed (tests).** | Cyrillic, Greek and fullwidth lookalikes of `pho` never score, get a probability or a span; a lookalike never binds the Latin requirement and the reverse. Ran green. |
| F4c `identity_unbound` | **Right fail-closed outcome.** | Client: an `ok` reply with a missing, null, incomplete or malformed identity raises code `identity_unbound` before response validation (`concept_retrieval_client.py:193-197`). Source: `RetrievedConcepts.identity_unbound` is true only for that code. Generation: `trusted = False` gives the `ledger_untrusted` cap and a plain prompt with no retrieval. Edit: the gate blocks with `planner_incomplete` and `merged_vlm_unavailable:identity_unbound` before any audit, whatever the ledger says. No concept is ever returned on this path, so no reference binds. Stricter than a plain failure (which only drops references and caps), and reversible; a service that answers `ok` without proof of what produced it is broken or hostile, so refusing to edit is the safe side. It stays a PM item pending user review (the author already lists it). Mutant (client check replaced by `pass`) killed: `test_an_ok_reply_without_a_complete_identity_is_unbound_never_empty_but_trusted[null]` and `[upper-case-digest]` fail on a real assertion. |
| Deadline table | **Arithmetic confirmed; see D2.** | |
| Evidence-hash manifests | **Not applicable.** | `knowledge_index.py` is named in no hash scope or manifest that a test or tool in this tree reads (searched `src`, `tests`, `tools`); only historical reports list it. |

### Coverage table

| Dimension | Result |
|---|---|
| Correctness and edge cases of the changed lines | Clean. D1 is a test gap. |
| Authorization (production predicates reused, not copied; behaviour unchanged) | Clean. |
| Time and lifecycle (lapse, rebuild, single-flight, close of the old catalogue) | Clean on reading; a request in flight on a catalogue replaced by a lapse rebuild fails closed (`internal_error`), as it does for a revision change today. |
| Fail-closed paths (client, source, gate, pipeline) | Clean. |
| Security and secrets (no new credential path; the client still reads key and CA per call) | Clean. |
| Configuration audit rows of the round | Clean: no new key, `now` is an injected seam, the H200 values live in overlay comments only, committed profiles unchanged. |
| Docs | Clean: note, `configs/README.md`, overlays and implementation notes carry the new numbers and the F2 removal. |
| Tests | D1. |

### Mutants (scratch copy, focused tests, `-n 2`; each reverted before the next, then the copy deleted)

| Mutant | Result |
|---|---|
| Client identity check replaced by `pass` (`concept_retrieval_client.py`) | killed (2 failures, first stop) |
| `_rights_lapsed`: `>=` to `>` (`concept_retrieval_service.py`) | killed (lapse test) |
| `rights_horizon`: `min` to `max` (`concept_catalog.py`) | **survived** (D1) |

### Checks run

- `test_slot`, `-n 2`: `test_concept_catalog`, `test_concept_retrieval_service`, `test_concept_retrieval_client`, `test_merged_concept_source`, `test_knowledge_index`, `test_merged_vlm_gate_wiring`, `test_merged_vlm_generation_wiring`: 290 passed, 2 skipped (directory symlinks unavailable on this host), 1 third-party deprecation warning.
- `not_run`: full suite (worktree rule), Ruff/mypy rerun (author's run not repeated, decision 111), GPU, network, live models, H200 or 8 GB measurement, a mutant of the name-form check, Hypothesis explore profile (the delta adds no new property file).

## Handoff

- **Current status:** C1 committed (`5b2538d9`); C2 and C3 implemented, checked and documented, uncommitted; see `## C2-C3 report`. No Git write, no GPU, network or paid call.
- **What was already done:** C1 move; wire contract, client, source, catalogue, stack, service, pool loaders, route, composition, config blocks and cross-field rules, assembly, summaries, overlays, 37 profile declarations, tests, docs, 9 mutants.
- **What the next agent must do:** the PM commits and sends C1-C3 to two reviewers (Gemini and a fresh Sonnet); resolve the six pending-review items; M5 measures real deadlines and quality before `mode` leaves `off`.
- **What must not be repeated:** do not change retrieval thresholds, (d), M3a or M3b behaviour; do not add a rule table or a per-language rule; do not add a decide_concepts policy without a fit; do not re-run the 46-file set or the mutants on the same bytes; do not touch `.secrets/`, `runs/` or the PM-owned files.

## Batch merge resolution

Merge of `r3-batch-20261011` (head `7ce94ce0`: M3b, M3c) into `r3-concept-wiring-20261016`, 33 conflicts, resolved by composition only (no commit; the PM commits). Sonnet 5.5 `claude-sonnet-5-5`, 2026-10-17.

**Resolutions (one line per file)**

- 24 profiles under `configs/` (every profile with a `merged_vlm` block): kept M3c `candidate_check`, the `edit_check_timeout_seconds: 15.0` comment and key, and the committed `concepts: null`; the block now declares both. Identical conflict in all 24, resolved by one script.
- `src/image_correction/config.py` (2 hunks): `MergedVlmSettings` has both fields (`edit_check_timeout_seconds` required with `gt=0`, `concepts` optional with the mode-on/off rule); `require_explicit_profile` still demands every field except `concepts`, so a missing `edit_check_timeout_seconds` is still refused. In `validate_merged_vlm` the correction-side bound is now `concepts.retrieval_seconds + edit_stage_seconds(cleanup)` and its message names the retrieval deadline, the M3c check cap and its extra cleanup reserve.
- `merged_vlm_edit.py`: both import sets (M3b/M3c editor_contracts, leak check, `CorrectionPolicy`; concept `RetrievedConcepts`). `MergedEditPlanner.plan` (concept call, `concepts_unbound`) and `rewrite`/`check_rewrite` (M3c) merged cleanly in the body and stay as they were.
- `merged_vlm_generation.py`: both imports (`RetrievalSummary`, `RetrievedConcepts`, `REFERENCE_TEXT_LEAK`, `carries_reference_text`).
- `tests/unit/merged_vlm_service_doubles.py`: `SETTINGS` carries `edit_check_timeout_seconds` and `concepts`.
- `tests/unit/test_merged_vlm_gate_wiring.py`: imports both `LEAK_SPAN` and `SUMMARY`.
- `tests/unit/test_merged_vlm_generation_wiring.py`: kept the concept side's `_settings` (built from `SETTINGS`, which now holds both features); the batch's inline base dict is redundant.
- `docs/note/README.md`: the batch's config-effect line (M3c key sentence) plus the concept-wiring line. `prompts/README.md`: the batch's two rows, with the concept-route sentence added to the `MERGED_VLM_V01` row. `prompts/vlm/merged-vlm.md`: the batch paragraph (M3b sends the prompt) with the concept-retrieval sentence in front; the stale "checked and recorded only until M3b" wording is dropped.

**Semantic composition decisions**

1. Edit-side planning bound includes the concept retrieval deadline. The concept side already bounded `correction.service.planning_timeout_seconds` by `retrieval_seconds + stage_seconds`; M3c replaced `stage_seconds` with `edit_stage_seconds` on that line. Composition keeps both terms. The concept call stays where each side put it (no budget moved in or out; R3-CONCEPT-BUDGET is separate); the validator only keeps the pre-existing concept-side term.
2. Evidence manifests. After the merge the closure test `test_evidence_hash_scopes` (closure equality) reported 17 modules missing from the five scopes: `concept_catalog`, `concept_model_pool`, `concept_pool_loaders`, `concept_pool_stack`, `concept_retrieval_client`, `concept_retrieval_contracts`, `concept_retrieval_service`, `concept_retrieval_stack`, `concept_window_scoring`, `concept_window_stage`, `diacritics_restoration`, `diacritics_restorer_backend`, `merged_concept_source`, `negation_checks`, `qwen_reranker_artifacts`, `qwen_reranker_backend`, `reranker`. Added to the four source manifests (`gemini_reference_smoke`, `flux2_private_http`, `qwen21_qualification`, `images_edit_served_evidence`; capacity-one derives from the last). No module was removed from any scope. This changes those scopes' evidence hashes, as any added module does (PM: check no committed evidence is bound to the old hashes). The closure now equals the manifests exactly. **Record correction (R3-CONCEPT-BUDGET, Merge review P3-1):** the growth was not caused by this merge or by the path named above. It began at `7e352767` (C2+C3), when `knowledge_server` (imported by `cli`) started to import `concept_retrieval_service`, `concept_model_pool` and `concept_pool_loaders`. The concept head `8a879475` already had a closure of 271 modules against 258 declared (the same 17 missing), and its own runs did not execute `test_evidence_hash_scopes`; the batch head had none of the 17. The manifests are right; only the explanation changes (the merge commit message `0ef24054` is history and stays).
3. `tests/support/config_effect_allowlist.py`: `concept_retrieval_contracts.ConceptRetrievalIdentity` added to `SKIPPED_ROOTS` beside its sibling wire records (reason: wire record of the answer, not profile settings); `test_every_validated_model_is_a_scanned_root_or_a_skipped_root` reported it unlisted after the merge.
4. Fixtures of the batch's own `test_merged_vlm_config.py` adjusted for the concept requirement, no assertion removed or weakened: the `only`/`checked` blocks and the `stage` probe add `concepts: CONCEPTS_CLIENT` (mode on needs it); the exact-fit probe of the correction planning deadline subtracts `CONCEPTS_CLIENT["retrieval_seconds"]` (decision 1); `test_the_committed_cap_fits_when_the_vlm_check_is_switched_on` sets `local_timeout_seconds=30.0` so the retrieval deadline plus the stage fits `linux-h200` generation `planning_seconds: 120` (it needed 135 with the default 60 s).

**Configuration audit (merge only)**: no new key, default or literal. Both required-field refusals remain (a missing `edit_check_timeout_seconds` is refused by `require_explicit_profile`; `concepts` is required with `mode: on` and refused with `off`). Retained literals unchanged: `_CANDIDATE_*` safety-bound (M3c); the new allowlist entry is `test-only`.

**Commands and results** (project `.venv`, `test_slot`, `-n 2`, basetemp under `.tmp/r3-concept-merge/`)

- `git grep -n -E '^(<<<<<<<|>>>>>>>|=======$)'`: no output; `git diff --check`: no output.
- First run (`test_merged_vlm_config`, `test_concept_wiring_config`, `test_merged_vlm_assembly`, `test_merged_vlm_gate_wiring`, `test_merged_vlm_generation_wiring`, `test_merged_concept_source`, `test_config_key_effect`, `test_evidence_hash_scopes`): 29 failed, 502 passed (the causes in decisions 2-4). After the fixes, `test_merged_vlm_config` + `test_config_key_effect` + `test_evidence_hash_scopes`: 209 passed.
- 71 files (all `test_merged_*` and `test_concept_*`; knowledge index/api/contracts/runtime/server/concept/auto-bundle/close-deadline; edit model-check/rewrite; profile tests for h200, wp12 service, r3 gen 8gb, editor route, noncomposable, non-runtime, cpu import graph; config r1/effect/preservation; correction gate/production; requirement runtime; generation-pipeline config/wiring/runtime; prompt and VLM prompt tests; warm pool; vlm diagnostic config): 3490 passed, 39 skipped (symlink privilege, no editor section, empty parameter set), 0 failed.
- Manifest consumers (`test_flux2_global_edit_qualification`, `test_gemini_reference_smoke`, `test_images_edit_capacity_one_qualification`, `test_images_edit_qualification`, `test_language_tables`, `test_qwen21_qualification`, `test_r3_precision_a2_fix1`, `test_merged_vlm_config`): 737 passed, 11 skipped.
- On the 12 changed Python files: `ruff check`: `All checks passed!`; `ruff format --check`: one file would be reformatted (my own edit in `test_merged_vlm_config.py`), fixed, re-run `1 file already formatted`, the other 11 were already formatted; `flake8`: no output; `mypy --platform win32` and `--platform linux` (project config, 365 files each): `Success: no issues found`.

**not_run**: the full suite (worktrees never run it; Ubuntu CI is canonical); mutants (composition only, no new behaviour); a Linux pytest run; live, GPU, network and paid runs; a pre-merge `test_evidence_hash_scopes` run (decision 2).

**`git add` denied**: the tool guard allows `git add` only for a merge job (`cli_worker.py start --git-guard merge`), so the resolved files are NOT staged by me. The PM must run `git add` on the 33 conflicted files plus the files I changed beyond them: `src/image_correction/gemini_reference_smoke.py`, `flux2_private_http.py`, `qwen21_qualification.py`, `images_edit_served_evidence.py`, `tests/unit/test_merged_vlm_config.py`, `tests/support/config_effect_allowlist.py`, `tasks/R3_CONCEPT_WIRING_TASK.md`.

**Handoff labels**: Current status: all 33 conflicts resolved in the working tree, nothing staged, nothing committed. Already done: the sections above. Next: the PM reviews decisions 1-4, stages and commits the merge. Not to repeat: do not re-resolve the conflicts; do not move the concept call in or out of a budget (R3-CONCEPT-BUDGET).

## Merge resolution review (Sonnet)

Sonnet 5.5 `claude-sonnet-5-5`, 2026-10-17, read-only, delta only (`git show --remerge-diff 0ef24054`). Step 0: the unknowns were why the closure grew and whether the H200 test change hides a budget problem; no question needed.

**Verdict: READY.** No P0-P2. Three P3 notes (none blocks).

**Coverage**

| Dimension | Result |
|---|---|
| Both features whole | Clean. `MergedVlmSettings` keeps `edit_check_timeout_seconds` (`gt=0`, no nan) and `concepts` (mode on needs it, off refuses it). Probe over `SETTINGS`: each of the 11 keys missing is refused (`concepts` by the mode rule, the others by `require_explicit_profile`); `mode off` plus `concepts`, `edit_check_timeout_seconds` 0 and nan are refused. M3c `check_rewrite` with the `gate_remaining_seconds` withdrawal is wired in `correction_gate.py:665`; `concepts_unbound` leads to `planner_incomplete` (edit, `correction_gate.py:430-452`) and `ledger_untrusted` (generation, `generation_pipeline.py:3052`). Imports in `merged_vlm_edit.py` and `merged_vlm_generation.py` hold both sets. |
| Planning bound (`config.py:10449`) | Correct. `merged.concepts` is non-None here (mode on; `assert` at 10438). The worst case is retrieval, then stage, then check cap plus one reserve, all inside the one gate deadline, and `check_rewrite` withdraws unless `cap + reserve` is left, so the bound is exact, not slack. Both mutants killed (below). |
| Committed profiles vs the bound | No committed profile fails or fits by accident: all 24 are `mode: off`, so the validator returns before the sum. Only the overlay `merged-concepts.example.yaml` turns it on (retrieval 150 s, an 8 GB copy). |
| Evidence manifests | Real growth, wrong explanation (P3-1). |
| Test fixtures | No assertion weakened (P3-2); the H200 change hides no committed-value problem (P3-3). |

**P3-1: closure growth was not caused by the merge (record correction).** At the concept head `8a879475` the closure of the same four roots already contained all 17 modules and the manifests lacked them. Path: `cli` imports `knowledge_server`, which imports `concept_retrieval_service`, `concept_model_pool` and `concept_pool_loaders` (added in `7e352767`, C2+C3). Probe (AST import graph read with `git show`, no checkout): root `gemini_reference_smoke` at `8a879475` has closure 271 modules, declared 258, missing exactly the 17; at the merge closure 274, missing none. The batch head `7ce94ce0` has none of the 17 (355 modules), so it never needed them. So the concept head carried a red `test_evidence_hash_scopes` that its own runs did not execute (the task file lists it only in the merge run). The resolver's decision 2 and the merge commit message ("now reached through `merged_vlm_edit`") name the wrong path; the manifests are right, the explanation is not. Fix: correct that sentence in decision 2 (documentation only). The probe's closure omits subprocess "-m" entry edges, so it shows 4 extra declared modules (`editor_worker`, `process_memory`, `qwen_condition_diagnostic`, `sam3_worker`) that the real test counts; they are identical on both sides.

**Committed evidence bound to the old hashes** (not changed). `runs/` is gitignored; no tracked file or golden pins a scope hash (`git grep` for the recorded digests finds only an old `tasks/reports/r3-merge2-sqlite/supplement.xml`). Committed profiles bind untracked reports through `*_evidence_path` and `*_evidence_sha256`, for example `runs/r3-gpu/20261012-132720/flux-http/flux2-http-qualification.json` (`implementation_sha256` `03b6b991...`), `runs/r3-gpu/20261011-200332/qwen-http/qwen21-http-qualification.json` (`8e383e1d...`) and the `images-edit-capability.json` reports under `runs/r3-gpu/`. Those hashes cover file bytes, and both parents already changed scoped files after the reports were written (`git log --since=2026-10-12T13:30 -- config.py correction_gate.py`: 78 commits on the concept head, 81 on the batch head). The reports were stale before the merge; the new modules add no new staleness class. The next GPU round re-qualifies them. I did not recompute the hashes at the parents (language-data binding needs a full package tree), so "stale before the merge" rests on the git history, not on a hash comparison.

**P3-2: fixtures.** Each edit adds `concepts: CONCEPTS_CLIENT` where mode on needs it, or subtracts `CONCEPTS_CLIENT["retrieval_seconds"]` in the exact-fit arithmetic (`test_merged_vlm_config.py:362`); the `ok`/`over`/`ignored` probes keep their tight `exact` and `exact + 0.5` pairs. The `_settings` helper in the generation wiring test now builds from `SETTINGS`, whose values equal the dropped inline base (1 attempt, 6.0, 9.0, 8, 600, 160, 24, `structured_only`, 15.0), so nothing the batch asserted changed. The allowlist entry is a wire record beside its siblings. Nonblocking.

**P3-3: H200 test change (for R3-CONCEPT-BUDGET, not a fix here).** The `BASE` of `test_merged_vlm_config.py` carries test values (local 60 s, escalation 30 s), not the committed ones (6 s, 9 s). With retrieval 20 s and the H200 planner cleanup 25 s the sum is 60 + 30 + 25 + 20 = 135 s, over `planning_seconds: 120`, hence `local_timeout_seconds=30.0` (105 s). It hides no problem in the committed H200 values: 6 + 9 + 25 + 20 = 60 s fits 120 s, and the edit side (60 + 15 + 25 = 100 s) fits `planning_timeout_seconds: 600`. Notes for the budget task: (a) the 8 GB overlay's retrieval 150 s is refused on H200 by design (150 + 40 = 190 s over 120 s; the overlay already proposes 20 s for H200); (b) 20 s of retrieval is half of the H200 40 s full-flow target (decision 386) while `planning_seconds` stays 120 s, so the budget task must measure the real retrieval time and not rely on this fit.

**Checks run** (project `.venv`, `test_slot`, `-n 2`, scratch under `.tmp/r3-merge-review/`)

- `test_merged_vlm_config.py` on the merged bytes: 92 passed.
- Mutants on `config.py:10449-10452`, each on a scratch copy of `src`:
  - M1, retrieval term removed (`0.0 + edit_stage_seconds`): killed by `test_a_runtime_profile_bounds_the_rewrite_check_by_the_correction_planning_deadline` (DID NOT RAISE, line 367).
  - M2, `>` changed to `>=`: killed by the same test (the exact-fit `ok` probe is refused, line 365).
- Probes: import closure per commit and the missing-key refusal probe above.
- `not_run`: the full suite and `test_evidence_hash_scopes` (the author ran it on the same bytes; my graph probe agrees: nothing missing); GPU, network and paid runs; Linux pytest.
- Scratch removed after the run; nothing left running.
