# Route A: model pick over a concept pool (decisions 434-442)

Tasks: [guard result](../../tasks/archive/closed-20261231/R3_ROUTE_A_GUARD_TASK.md), [W1 knowledge route](../../tasks/archive/closed-20261231/R3_ROUTE_A_W1_TASK.md), [W2 generation stage](../../tasks/archive/closed-20261231/R3_ROUTE_A_W2_TASK.md), [run gate](../../tasks/archive/closed-20261231/R3_PREFLIGHT_WIRE_TASK.md), [batch QA](../../tasks/archive/closed-20261231/R3_BATCH3_QA.md). Requirements R-261, R-225; decisions 365, 423, 434, 435, 439-442.

## What it is

The pool always scores the original normalized keyword. When restoration yields a distinct normalized text, the configured max rule embeds both in one batch and scores each concept by its highest cosine across both inputs and both catalogue vectors. It sorts equal scores by concept ID before applying `k` and `t`. The original keyword supplies the text for quotes and request binding. The restored text is a separate chooser hint. The settings and migration are in [configuration](../../configs/README.md#route-a-keys-r3-route-a-experimental-decisions-434-442).

For one keyword the knowledge service returns a small pool of catalogue concepts (top `k` of those whose best cosine over label and label-plus-description vectors reaches `t`; measured regime `k` 1, `t` 0.35, diacritics restoration on). A configured Claude model picks one pooled concept or none. The pick is frozen on `auto-bundle-request-v5` (`concept_id` + `pool_sha256`) and the service resolves the keyword over the asset ids it recorded for that pool, skipping only the cosine floor. Behaviour and configuration: [retrieval](../retrieval.md#route-a-concept-pool-and-the-v3-candidate-path-experimental), [knowledge platform](../knowledge-platform.md#concept-pool-route-concept-pool-v1-and-auto-bundle-request-v5-route-a-experimental), [generation pipeline](../generation-pipeline.md#route-a-concept-selection-experimental-decisions-439-442), [configs](../../configs/README.md#route-a-keys-r3-route-a-experimental-decisions-434-442), [run gate](../../scripts/r3_e2e/README.md#run-preflight-gate-preflight_checkpy).

## Measurement and status

| Question | Answer |
|---|---|
| Component result | FAIL against the frozen bar (0 false matches over the negatives). Haiku 5.5 with the guard prompt `concept_select_guard_pc_r1` on the untuned set2: 2 false matches of 70, both truncated names (hypernym 0 of 30); core recall 34/42 = 81.0% (bar 70%). Qwen 2B on the same rows: 17 of 70. Prompt v01 on the tuning set v1: 1 of 86. The sets and prompts differ, so no arm ranking is claimed. |
| Why it runs anyway | The user chose to try the arm (decision 440) as a labelled experimental arm: label `experimental_*`, `qwen_2b_evidence: false`, never Qwen 2B evidence and never a pass criterion. Prompt v01 stays a profile switch (decision 442). |
| Cost control | Every call is booked in the decision-439 window under the internal role `concept_select_primary` (`ARM_ROLE_WINDOWS` allows only 439); a paid run needs the user's per-run go (decision 365). |
| Off by default | Both blocks are absent in every committed profile; with route A off every committed profile digest is unchanged. |
| Unproven | No live pool, Claude, GPU or H200 round has run. The deadlines, admission and binding numbers in the overlays are unmeasured proposals. The loss of correct picks to a merged-call `unclear` verdict on the same concept is unmeasured (the job record carries `dropped_concept_unclear` counts to measure it in the first GPU round). |

## Single-name catalogues

The S5a opt-in [selection prompt](../../prompts/README.md) applies to a store with one concept per name (decision 1080). The R-258/R-261 T6 preregistration scores named clean, unaccented, misspelled, bilingual and translated queries alongside negatives. The offline kit reproduces pool admission, restoration and max-cosine k/t scoring. Match catalogue bytes and embedding identity to the runtime for deployment claims. Pool recall and the rate of negative queries producing candidates describe this component. The R-261 image-job gate still requires its own run.

## Judging one use of a repeated word

Decision 1197 adds optional `concept_select_guard_pc_r5` for R-206, R-258 and R-261. Use the existing prompt keys and `context_mode: keyword_sentence`. Route A checks the source slice against the bound entity excerpt. The pool query can include attributes or a name beyond that excerpt. Generation and edit split keywords carry their own entity offsets and text. The bounded context becomes `judged_use.before`, `text` and `after`, with `source_start` indexing the original prompt in Unicode code points. JSON string escaping keeps user text inside these fields. A missing, mismatched or disabled span gives `judged_use: null` on a call without a bound occurrence. The configured `skip` still skips when no context cut is available. [Route-A prompt keys](../../prompts/README.md#versioning-and-evaluation)

The chooser states the meaning of the marked use before judging candidates. A matching name supplies no evidence for the stored thing. When the name is also an ordinary term for things of another origin, other words in the sentence must support a `same` or `narrower` relation. Separate planner requirements keep separate choices through catalogue allocation. CPU payload and binding checks use labelled doubles. Live pool, chooser accuracy and image quality are unmeasured.

## Context-aware route A (decisions 445 A, 446 A; task [R3-ROUTEA-CONTEXT](../../tasks/archive/closed-20261231/R3_ROUTEA_CONTEXT_TASK.md))

Run 439 spent its cap of 3 in planner order and sent the keyword alone, so some jobs sent no reference. After run 439 the stage fetches every keyword's pool first (retrieval only, free), ranks the keywords by their pool's top retrieval score and spends the cap from the top, and each call carries the keyword's own sentence.

| Question | Answer |
|---|---|
| Profile values | `order_policy` (`planner_order` or `score_desc`), `context_mode` (`none` or `keyword_sentence`), `context_max_characters`, `missing_context` (`keyword_only` or `skip`), `pool_concurrency`; all required, today's values are in every committed profile. The main overlay keeps run 439's values; the second overlay `route-a-generation-context.example.yaml` carries the new ones. |
| Sentence | The planner's own segment (`segment_prompt`) holding the keyword's source offsets, narrowed around the keyword when longer than the limit, never between a letter and its combining mark; no per-language rule. A sentence is produced only when the source text hashes to the recorded digest and the keyword lies inside one segment; otherwise a closed failure code. The record keeps offsets and digests, not the sentence; a verifier recomputes it. |
| `pc_r2` prompt | `pc_r1` plus one rule for the `context` field; `pc_r1` digest unchanged. **Unmeasured**: no paid or GPU measurement exists; the live evidence is the decision-446 rerun. |
| Assumption | That top retrieval scores of different keywords rank fairly (cosines of unrelated labels share one scale) is an **assumption**, not a measurement; the rerun report must show per job whether the top-scored pools were the right ones (`pool_rank`, `rank_score` and the outcome of the ranked-out rows are in the record). A global tie-break and a per-keyword normalization were not built (no evidence for either). |
| Missing sentence | Committed `keyword_only`: the call goes out without context and is recorded `context_unavailable_keyword_only`, so no reference is lost and zero references in a job is a pipeline defect. `skip` records `context_unavailable`, makes no call and spends no cap. |
| Invalid reply (task b) | Run 439's `reply_invalid` for "bo" kept neither cause nor text. Now the row carries `reply_failure`: a closed code from the parser or the provider (`truncated`, `not_json`, `duplicate_key`, `schema_violation:<field>`, `unknown_concept_id`, ...) and a redacted excerpt capped by `reply_excerpt_bytes` with its sha256. No shared file changes: a route-A wrapper around the SDK client (`route_a_reply_capture.py`) reads the raw reply and cause that `claude_client.py` discards, and attaches the text only when it holds no form of the configured key (this keeps `claude_client.py` and `requirement_planner.py`, which sit in other reports' implementation digests, byte-identical to base). The earlier run's reply is not recoverable; only a rerun records it. Follow-up (not done): the other `reply_invalid` sites (`generation_reference_verification.py`, `merged_vlm_equivalence.py`) have their own parsers. |
| Old records | Record version 1 (run 439) parses unchanged; version 2 requires every new field. The run gate accepts a version-1 block only against a profile that orders by the planner and sends no sentence. |
| Gate limit (decision 446) | The recorded keyword span is self-declared: the gate recomputes the sentence from the plan's prompt text, the span and the limit, but cannot tell whether the span is the one the planner derived, because `plan.json` cases carry no requirement spans (the planner derives them at run time) and the planner ledger lives in the job store. Checking the span against that ledger is a follow-up for a gate that can read it. |
| Rerun | `scripts/r3_e2e/list_zero_reference_jobs.py` lists the jobs with no reference (read-only, CPU); a rerun is a new run id, so the service issues new job ids and the old ledger rows do not cause a `resumed_job` skip. |
| Unproven | No live call; the 439 window registry ceiling is a separate PM item; the effect of the sentence on false matches (the component FAIL above was measured without it) is unmeasured. |

## Provider-neutral stage and the pc_r2 measurement (decisions 450-452; same task)

| Question | Answer |
|---|---|
| Provider | `provider_id` is a closed vocabulary: `claude-api` (the metered arm, unchanged behaviour) or `vlm-role` (a configured VLM role of the profile's own `vlm` selection, text only, through `AsyncQwenClient.request_inline_completion` with no images). Adapters live in `route_a_provider.py`; the prompt, parser, `missing_context` and `reply_failure` capture are shared. Provider-specific failures map to closed reply codes; a successful reply that is credential-shaped is refused whole (`credential_in_reply`, text never stored). |
| Local record | Route `local`, class `experimental_local_route_a`, `qwen_2b_evidence: false`, no arm, window or ledger, `vlm_stage` set. Its `ledger_calls` is an in-process tally (no crash-resume), bounded by `max_calls_per_job`. The run gate (`preflight_check.py`) checks it without an arm or window and refuses a local block that names one. |
| Window 451 | `AUTHORIZED_ARM_WINDOWS` gains 451 (ceiling 1000, fixed by the first profile that opens it); `ARM_ROLE_WINDOWS`: route A `{439, 451}`, merged and verification `{412, 429, 439, 451}`. Decision 453 (user) sets the measurement overlay's day caps to 40 (host and key), so `pc_r1` and `pc_r2` may run on one day; every other profile keeps decision 423's 30/30 (run 439 included). The count is the ledger's shared rolling 24 h: the measurement needs a 24 h window with no other escalation call, and run 439 is refused until the 40 calls age out. |
| Measurement | `scripts/r3_e2e/pcr2_measure.py` ([harness](../../scripts/r3_e2e/README.md#pc_r2-measurement-harness-pcr2_measurepy)): 20 frozen items (15 gated positives, 1 optional, 4 negatives; 8 context-dependent, 17 distinct prompts) judged by `pc_r1` and `pc_r2`. **Gold is PM-confirmed `kb-keyword-map-v1.json`, not user-labelled**; items and spans are hand-frozen from the user's cases, not planner output. The frozen file carries its sha256; `judge` reads only that file and rebuilds a validated, job-bound pool per item. |
| Excerpt | `reply_excerpt_bytes: 16384` (decision 452) only in the rerun and measurement overlays; the run-439 overlay keeps 512 (pinned by a test). |
| Not provider-neutral yet | The merged VLM call, the verifier and the count route (rows F1-F3 in [the task](../../tasks/archive/closed-20261231/R3_ROUTEA_CONTEXT_TASK.md), each with its exact change). |
| Unproven | No paid, GPU or live step has run: `build-items`, `smoke` and `judge` are `not_run`; the accuracy of `pc_r2` against `pc_r1` is unmeasured. |

## Verification status

Source and CPU tests with labelled doubles (no live call, no key read, no network). Contract cross-checks done in the batch merge: the generation request v3 uses the service's field names and normalizer, the stage's refusal set equals the six codes the service can refuse a v5 keyword with, and a real record from the stage writer passes the run gate's `route_a` check ([batch QA](../../tasks/archive/closed-20261231/R3_BATCH3_QA.md)).
## Batching Route A selection

Decisions 1196 and 1201, R-206, R-258 and R-267. An opted-in selector fills each
call from the existing ranked spend order. Every keyword sends its full candidate
pool, its own occurrence context and its own glossary hints. Exact keyword and
candidate IDs bind the complete reply. A relation row without a qualifying
candidate yields `picked_none`. A keyword whose full row exceeds a call limit
gets a refusal before dispatch. The named backend's grant, ledger and deadline
continue to govern calls. The selector uses the configured pool wire version
and keeps the representative assets returned by v2. [Profile reference](../../configs/README.md#route-a-keys-r3-route-a-experimental-decisions-434-442)

Version 6 stores ordered keyword membership, logical call and payload digests,
reply digests, elapsed seconds and the final outcome per keyword. The retrieval
receipt binds this record for resume and preflight replay. The existing versions
keep their wire shapes. Reports distinguish logical requests from provider
ledger attempts, which can include transport retries. Claude Messages, OpenAI
SDK and local client boundary tests use labelled doubles. Live selection accuracy,
latency and rollout limits await the M-B comparison.
