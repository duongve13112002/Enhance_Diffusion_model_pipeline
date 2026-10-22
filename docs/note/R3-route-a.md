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

## Verification status

Source and CPU tests with labelled doubles (no live call, no key read, no network). Contract cross-checks done in the batch merge: the generation request v3 uses the service's field names and normalizer, the stage's refusal set equals the six codes the service can refuse a v3 keyword with, and a real record from the stage writer passes the run gate's `route_a` check ([batch QA](../../tasks/R3_BATCH3_QA.md)).
