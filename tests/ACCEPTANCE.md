# Acceptance Criteria and Release Gates

These are cumulative release gates. Sprint 2 passes the Qwen image-bearing transport and one minimal no-op AuditPlan gate. Sprint 3 passes SAM text/box/combined/no-detection/multiple/occlusion, concurrent batching, cached parity and transient-process teardown on Windows. The remaining multi-domain editor/end-to-end cases are future work. Use [CPU/GPU test policy](CPU_GPU_TEST_PLAN.md), [Sprint 2 evidence](SPRINT2_TEST_REPORT.md), [Sprint 3 evidence](SPRINT3_TEST_REPORT.md) and [the report template](TEST_REPORT_TEMPLATE.md).

## Required functional and capability gates

1. Qwen receives actual image input through the correct local GGUF projector; valid JSON alone is insufficient.
2. SAM 3 uses Transformers Sam3Model/Sam3Processor, not the native package, with a compatible local snapshot.
3. Non-square, EXIF-oriented and inspected-crop coordinates map to the original canonical canvas; mask size and polarity are correct.
4. Multiple instances require justified selection; highest confidence is not a target-identity rule.
5. Empty detection cannot trigger full-frame editing or fabricate an absent object's observed mask.
6. Missing details use visible host support; absent objects/new poses use labeled placement proposals with proper permission.
7. Negation and configuration ambiguity cannot be bypassed by keyword or visual-similarity matching.
8. Events and relations are checked as interactions, not merely object inventories or smile detectors.
9. Pose changes include future support; global changes have global permission; protected conflicts remain explicit.
10. Gemini receives no invented native-mask parameter. Soft guides are labeled as hints, and strict unsupported requirements are rejected.
11. Local adapter code performs real request/response handling; HTTP success alone does not certify mask execution.
12. Source/reference/guide roles and ordering are retained; mandatory evidence is not dropped to fit a budget.
13. Mandatory verification IDs are complete and unique; unknown cannot become pass.
14. Valid no-op does not invoke an editor or incur cloud cost.
15. Ambiguous editor timeout does not blindly retry, claim cancellation or duplicate paid work.
16. Local-only mode never silently calls cloud, including on OOM.
17. Raw candidates remain inspectable; no reference paste, crop reinsertion or source-pixel copying conceals preservation failures.
18. Many-mask tests report actual calls and outcome coverage, not assumed one-call success or one-call-per-mask scheduling.

## Multi-domain task matrix

| Case | Failure scenario | Expected behavior |
|---|---|---|
| C01 | Approved cap detail absent on visible cap | Ground host, propose subregion, use correct reference and generate detail. |
| C02 | Two-story lakeside house lacks balcony | Add coherent structure/protrusion; preserve count and setting. |
| C03 | Mountains and lake present without proper reflection | Repair relationship using shared source context. |
| C04 | Children stand for a photograph instead of playing | Change group activity; do not require arbitrary props; include pose permission. |
| C05 | Empty yard despite request for three children | Proposed layout, exact count/event check, no nonexistent-person segmentation. |
| C06 | Daylight instead of twilight | Authorized broad lighting edit with semantic structural preservation. |
| C07 | Person and umbrella present but no holding contact | Coherent interaction repair. |
| C08 | Valid image differs from an illustrative example | No-op without unnecessary editing. |
| C09 | Negation, missing rank/version, occluded detail | Exclude inapplicable standard or request review. |
| C10 | Many people, references or masks | Correct assignment and full requirement coverage within explicit budget. |
| C11 | Two similar shirts but only right-hand person is targeted | Evidence-based instance choice; ambiguity triggers review. |
| C12 | Portrait, EXIF rotation or analysis crop | Canonical-coordinate consistency. |
| C13 | Reference matches category but wrong version | Configuration gate rejects it. |
| C14 | Tiny symbol at final output size | Unverifiable when evidence is insufficient. |

## Engineering gates added in release 0.6

All implementation/test dependency installs occur in the project virtualenv. Required code is complete, not TODO/stub/pass-through behavior. English code/documents are consistent, while required multilingual data remains intact. Operational choices are configurable and invalid choices produce errors rather than silent fallback.

Models and auxiliary caches default to project-local paths. Explicit valid overrides work; invalid overrides fail; supported/authorized downloads go to the project root; unsupported or disabled downloads fail clearly. No silent home-directory cache writes.

GPU-capable scripts support one/multiple GPUs without code changes. Independent workloads use a dynamic queue/worker pool, with CPU tests for scheduling and honest separate live GPU evidence. Oversized-model handling uses an actually supported sharding/offload mechanism or reports a resource limit. Training-specific distributed requirements apply only if training is assigned.

Update research notes/index, implementation notes, README, synchronized AGENTS/CLAUDE and dependencies. Review before commit/push; no Co-Authored-By trailers in new commits; no secrets/weights/unrelated changes in Git. Confirm the destination and actual push outcome.

Shared application behavior must pass Windows and Linux CPU CI. Native runtime/live results remain separate per operating system and accelerator. Managed-local loopback and explicit external service endpoints implement the same application contract; a remote deployment must not weaken authentication, artifact provenance or lifecycle reporting.

## Quality and performance

Measure per-requirement success, whole-request mandatory success, regression of already-correct content, false edits on no-op, grounding accuracy, suitability of edit support (not only segmentation IoU), reference binding, review/unknown rate, memory and actual end-to-end time.

```text
Total time = queue + actual upstream generation + audit/plan
           + remaining retrieval + grounding/support + editing
           + verification + I/O - measured overlap
```

Report cold/warm state, image size, reference count, query/mask/edit calls, dtype/offload, hardware and concurrency. Use latency percentiles only with enough observations to make them meaningful. An H200 claim requires that hardware/configuration's measurement; a mask count alone is not a cost model.

## Completion levels

Functional completion means real implemented adapters, orchestration, error/review/no-op paths and tested contracts. Task-quality acceptance needs appropriate live/human-reviewed examples. H200 SLA acceptance requires a measured server configuration. These are different gates; CPU environment limitations cannot be hidden by changing their names or marking pending live tests passed.
