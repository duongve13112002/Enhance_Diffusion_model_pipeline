# R3 concept wiring: the product concept source of the merged VLM

R-258, R-261; decisions 359-362, 386-388, 399-403, 406, 407. Task: [R3_CONCEPT_WIRING_TASK.md](../../tasks/R3_CONCEPT_WIRING_TASK.md). Status: code inspection and CPU tests with labelled doubles; **no live model, GPU, network or H200 run**. `merged_vlm.mode` stays `off` in every committed profile until M5.

## What it is

`merged_vlm.mode: on` needs a `MergedConceptSource`. The product source is `KnowledgeConceptSource`, a thin client of the knowledge service's `POST /knowledge-v1/concept-retrieval` (wire `concept-retrieval-v1`). The fit-measured stack (windows, lexical + dense channels, RRF, reranker pool, diacritics restorer; decisions 387 and 403) runs inside the knowledge service over a catalogue of the store's concept records. Nothing of the stack is re-implemented for the product: `concept_window_stage`, `concept_window_scoring` and `concept_pool_stack` are the code the evaluation scripts import.

| Piece | Module | Role |
|---|---|---|
| Wire models | `concept_retrieval_contracts` | strict request/response, request digest echoed, identity digests, closed failure codes |
| Client | `concept_retrieval_client` | one attempt, bounded read, closed client codes, key and CA bundle read per call |
| Source | `merged_concept_source` | `concepts`, `edit_inputs`, `generation_inputs`; `RetrievedConceptEvidence`, `RetrievalSummary` |
| Catalogue | `concept_catalog` | built from active concept records of assets whose rights allow text indexing (production rule), rebuilt when the index `active_revision` changes or a granting policy expires, never stale |
| Stack | `concept_retrieval_stack` | per-prompt retrieval over `ModelLender` and `QueryEmbedder` ports |
| Service | `concept_retrieval_service` | admission queue, one deadline, single-flight catalogue build, `RuntimeEmbedder` |
| Pool | `concept_pool_loaders` | restorer and reranker as `ConceptModelPool` members under the host GPU lease |
| Route, scope | `knowledge_api`, `knowledge_service_identity` | scope `concepts:retrieve`, canonical bytes, HTTP 200 with a closed `failed` status |

## Behaviour that matters

- **Failure never passes.** A transport error, timeout, refusal, unknown field, wrong version, job or digest, or an over-bound body yields no concepts, so every reference of the job drops and the job is capped. No cloud fallback. Client-side codes include `client_unavailable` (missing key or CA bundle at call time), `request_refused`, `response_refused`, `unexpected_failure`, and from the client `knowledge_timeout`, `knowledge_transport_failed`, `knowledge_http_<status>`, `redirect_refused`, `response_too_large`, `response_invalid`, `response_job_mismatch` and `response_request_mismatch`. Service codes (`RETRIEVAL_FAILURES`): `no_mentions`, `window_limit_exceeded`, `prompt_too_long`, `catalogue_unusable`, `embedder_failed`, `restorer_failed`, `reranker_failed`, `retrieval_timeout`, `retrieval_busy`, `internal_error`.
- **Sent concepts.** `sent_concepts` (profile value, committed 5) caps the concepts handed to the VLM, in rank order. A candidate added by a check (`flagged_only`, `whole_only`, `restored_only`) is sent only when its check ran (`passed` or `failed`); `not_run` stays in `withheld`. A `failed` check keeps the concept visible and is counted by the cap; the VLM sees it and the rule reason is `structural_failed`. No probability floor.
- **Binding.** Edit binding is the ledger requirement excerpt containing a mention span; generation binding is the catalogue's assets of the concept. A candidate without a source span (`whole_only`, `restored_only`) is unbound and its reference drops (decision 407 Q4).
- **Languages.** No per-language rule: the stack is the multilingual fit's, the contract carries spans of `normalize_query(text).text`. Tests cover Vietnamese (accented and not), Thai, Chinese and mixed scripts with a labelled keyword double.
- **Rights gate.** The catalogue applies the production text-index rule (`knowledge_index`: `resolve_rights_policy`, `source_evidence_rights`, `text_index_permitted`) to every asset and to the source evidence of every assertion at the service clock. A missing, inactive, denied or expired policy, or a rights class that does not permit `text_index`, keeps the asset, its facts and its id out of the catalogue, so its concept text is never embedded, ranked or sent and its id never binds a reference. The catalogue records `rights_horizon` (the first expiry of a policy that admitted something); once the clock passes it the catalogue is unusable (`catalogue_unusable`) until the service rebuilds it.
- **Identity unbound.** An `ok` reply whose identity (snapshot id and the five digests) is missing or malformed is not an empty answer: the client reports `identity_unbound`. Generation then treats the plan as `ledger_untrusted` (cap, no retrieval, no enhancement); the edit gate blocks with `planner_incomplete` and `merged_vlm_unavailable:identity_unbound`. Other failures keep the plan and only drop references.
- **Labels.** The client accepts a concept name only in the catalogue's form (NFC, trimmed). It holds no catalogue (service isolation), so the id-to-label pairing is pinned on the service side: every response entry is built from the catalogue entry of its own id (`test_every_response_entry_is_built_from_the_catalogue_entry_of_its_own_id`). Lookalike letters (Cyrillic, Greek, fullwidth) are different strings: no lexical, dense or binding path folds them into the Latin spelling.
- **Observation, not evidence.** `MergedGenerationPlan.retrieval` carries a `RetrievalSummary` (status, failure code, counts, identity digests). It sits outside every pinned digest; the job record gets a `merged_vlm.retrieval` sibling key only for a reporting source. The edit side keeps no summary: no edit record has a place for it (a follow-up with batch M3b).

## Configuration

| Key | Where | Notes |
|---|---|---|
| `merged_vlm.concepts` | caller profile | `base_url`, `allow_remote_endpoint`, `api_key_file` (a `.secrets` child), `tls_ca_bundle_file`, `connect_timeout_seconds`, `retrieval_seconds`, `max_response_bytes`; null in every committed profile |
| `knowledge.concept_retrieval` | knowledge profile | `windows`, `channels`, `pool`, `sent_concepts`, `model_pool_profile`, `catalogue_directory` (under `data/`), `max_prompt_characters`, `retrieval_seconds`, `catalogue_build_seconds`, `max_concurrent_requests`, `max_queue_requests`; null in every committed profile |

Both blocks are `default=None` and omitted from dumps while null, so the nine pinned profile digests do not move; `test_concept_wiring_config` proves every committed profile declares both keys as null. Enabling examples: `configs/overlays/concept-retrieval.example.yaml` (service, A0 values) and `configs/overlays/merged-concepts.example.yaml` (caller). Cross-field rules: `retrieval_seconds + local attempts + escalation + cleanup` fits `generation_pipeline.deadlines.planning_seconds` and `correction.service.planning_timeout_seconds`; the service's `retrieval_seconds` is below `knowledge.api.request_timeout_seconds`; `max_concurrent_requests` within `api.max_concurrent_requests`; four times `max_prompt_characters` within `api.max_request_bytes`; `max_prompt_characters` within the embedder and reranker query bounds; `sent_concepts` within the pool's documents. The overlay deadlines (8 GB 150.0 s; H200 overlays: caller 20.0 s, service 19.0 s, see the budget table in [R3_CONCEPT_BUDGET_TASK](../../tasks/R3_CONCEPT_BUDGET_TASK.md)) are **unmeasured proposals**.

## Open points (PM decisions pending user review)

1. The reranker and the restorer are in-process pool members of the knowledge host (no served `rerank-v1` or restorer process exists); the retrieval task's Gap 4 wording says otherwise.
2. `sent_concepts` counts failed-check candidates (interpretation of "plus failed").
3. Both new blocks are `default=None` (not required-explicit), because a required key broke every re-validated dump.
4. The client factory reads the key per retrieval, so assembly stays inert.
5. Superseded by R3-CONCEPT-BUDGET ([task](../../tasks/R3_CONCEPT_BUDGET_TASK.md), decisions pending user review): a cold model load no longer ends with the request that found it. In a warm pool (H200) the pool loads in its own task, bounded by the member `load_timeout_seconds` (300.0) and the host lease wait (60.0); the first request answers `retrieval_timeout` (no concepts, job capped, never a pass), the load finishes and later requests are served warm. After the 900 s idle unload the next request is cold again, a known cost of decision 388. The on-demand 8 GB pool keeps the load with its request (decision 383). No startup warm-up (decision pending user review). The stack asks the lender to start every member a prompt will use at once (`prefetch`), so a cold start loads restorer and reranker side by side.
6. The caller-side `retrieval_seconds` is the deadline of the whole concept-source call (client factory, exchange, reply checks; a late reply is dropped as `knowledge_timeout`) and a separate sub-budget that the validator sums with the merged stage; the service-side `retrieval_seconds` counts the wait for a service slot. H200 examples: `configs/overlays/merged-concepts.h200.example.yaml` (20.0) and `configs/overlays/concept-retrieval.h200.example.yaml` (19.0); the sums are tested on the real files. Retrieval latency, cold and warm, is a GPU-round measurement (plan in the task file); no number was measured here.

## Verification status

CPU unit, contract, property (Hypothesis), composition and parity tests with labelled doubles; lexical and dense scoring parity of the catalogue against production `score_records_async`. `not_run`: live GPU/model runs, Linux CI, H200, quality measurement of the whole flow (M5).
