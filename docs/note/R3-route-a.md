# Route A: model pick over a concept pool (decisions 434-442)

Tasks: [guard result](../../tasks/R3_ROUTE_A_GUARD_TASK.md), [W1 knowledge route](../../tasks/R3_ROUTE_A_W1_TASK.md), [W2 generation stage](../../tasks/R3_ROUTE_A_W2_TASK.md), [run gate](../../tasks/R3_PREFLIGHT_WIRE_TASK.md), [batch QA](../../tasks/R3_BATCH3_QA.md). Requirements R-261, R-225; decisions 365, 423, 434, 435, 439-442.

## What it is

For one keyword the knowledge service returns a small pool of catalogue concepts (top `k` of those whose best cosine over label and label-plus-description vectors reaches `t`; measured regime `k` 1, `t` 0.35, diacritics restoration on). A configured Claude model picks one pooled concept or none. The pick is frozen on `auto-bundle-request-v3` (`concept_id` + `pool_sha256`) and the service resolves the keyword over the asset ids it recorded for that pool, skipping only the cosine floor. Behaviour and configuration: [retrieval](../retrieval.md#route-a-concept-pool-and-the-v3-candidate-path-experimental), [knowledge platform](../knowledge-platform.md#concept-pool-route-concept-pool-v1-and-auto-bundle-request-v3-route-a-experimental), [generation pipeline](../generation-pipeline.md#route-a-concept-selection-experimental-decisions-439-442), [configs](../../configs/README.md#route-a-keys-r3-route-a-experimental-decisions-434-442), [run gate](../../scripts/r3_e2e/README.md#run-preflight-gate-preflight_checkpy).

## Measurement and status

| Question | Answer |
|---|---|
| Component result | FAIL against the frozen bar (0 false matches over the negatives). Haiku 5.5 with the guard prompt `concept_select_guard_pc_r1` on the untuned set2: 2 false matches of 70, both truncated names (hypernym 0 of 30); core recall 34/42 = 81.0% (bar 70%). Qwen 2B on the same rows: 17 of 70. Prompt v01 on the tuning set v1: 1 of 86. The sets and prompts differ, so no arm ranking is claimed. |
| Why it runs anyway | The user chose to try the arm (decision 440) as a labelled experimental arm: label `experimental_*`, `qwen_2b_evidence: false`, never Qwen 2B evidence and never a pass criterion. Prompt v01 stays a profile switch (decision 442). |
| Cost control | Every call is booked in the decision-439 window under the internal role `concept_select_primary` (`ARM_ROLE_WINDOWS` allows only 439); a paid run needs the user's per-run go (decision 365). |
| Off by default | Both blocks are absent in every committed profile; with route A off every committed profile digest is unchanged. |
| Unproven | No live pool, Claude, GPU or H200 round has run. The deadlines, admission and binding numbers in the overlays are unmeasured proposals. The loss of correct picks to a merged-call `unclear` verdict on the same concept is unmeasured (the job record carries `dropped_concept_unclear` counts to measure it in the first GPU round). |

## Context-aware route A (decisions 445 A, 446 A; task [R3-ROUTEA-CONTEXT](../../tasks/R3_ROUTEA_CONTEXT_TASK.md))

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

## Verification status

Source and CPU tests with labelled doubles (no live call, no key read, no network). Contract cross-checks done in the batch merge: the generation request v3 uses the service's field names and normalizer, the stage's refusal set equals the six codes the service can refuse a v3 keyword with, and a real record from the stage writer passes the run gate's `route_a` check ([batch QA](../../tasks/R3_BATCH3_QA.md)).
