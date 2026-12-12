# R3 identity judge route (decision 950; R-261, R-234, R-260)

Evidence: `runs/lr779/arms-r5/lr779-gen-vn-01-r32`, `...-r34`, `...-r35` (lr779 round 5). Verification status: CPU unit and contract tests with labelled doubles and the real `ClaudeReferenceVerifier` past its client setup; no live call was made, so the effect on the real pass rate is unmeasured.

## Why

`judge_reference_identity` asked the local 2B stage model whether the candidate shows each sent reference. On vn-01 it judged the wrong image (r32, r34) a `match` for 2 of 2 references and the right image (r35) 0 of 2, which gave a hard `reference_identity_mismatch` for the better candidate. The user's decision 950 (Q170 A, with "support other models too"): move the judge off the local 2B model, and make the model a profile value, not Claude only.

## Behaviour

`generation_pipeline.acceptance.identity_judge` names the provider of the identity judgement. Acceptance is unchanged: it still calls one `JudgeCallable` through `run_identity_judgement` (templates, strict parsing, per-reference batches and extra calls are the same). What changed:

- `generation_identity_judge.IdentityJudgeRoute` builds that callable per job from one `ReferenceVerifyCallable` (the shape of every cloud verifier): `local` wraps the stage client (`inline_judgement`), `claude` the metered `ClaudeReferenceVerifier`, `gemini` the Gemini `reference_verify` stage verifier. Acceptance knows no provider.
- Fail-closed allowlist: a call returns text only when cloud admission (policy, job `allow_cloud`, original-prompt binding), the job's `max_calls_per_job`, the remaining job deadline, releasability of every image (a guarded automatic reference has no byte accessor and never goes to a cloud provider) and a digest-bound reply of one consistent model all hold. Every other case (refusal, timeout, transport failure, cap, missing grant, expired deadline, unbound reply, a model that changes within the job) raises inside the judge, so `run_identity_judgement` marks that call's keywords `unknown`, never `match`. Reply text that was received before a failure stays evidence.
- Labels: references are `REF1`, `REF2`, ... (were `REFERENCE {keyword_id}`): the Claude and Gemini verifiers send `REFERENCE:<label>` and refuse a space (the decision-945 slfix class). The keyword id travels in the payload, never in the label.
- Record: `IdentityEvidence.judge` (`IdentityJudgeRecord`: provider, answering model, calls, closed failure codes) travels with the identity evidence and the job record's per-candidate verdict summary carries `identity_judge`.

## Role and window

The Claude and Gemini routes reuse the reference verifier's role: `reference_verify_primary` (arm window or the decision-755 named grant) and the Gemini stage `reference_verify`. They are already granted in the laptop window and its manifest, and a new role would need new grant tables, ledger limits and manifest hashes. The role's per-job cap and the window ceilings therefore hold the sum `reference_verification.calls_per_job + identity_judge.max_calls_per_job` (`GenerationPipelineSettings.reference_role_calls(provider)`), at every place the reference verification's calls were already counted: the arm/named validators, the concept-selection named caps, `merged_claude_followup_roles` demand and `named_generation_call_demand`. An unlimited identity cap (`null`) makes the sum unlimited, which a named window refuses.

## Configuration

Required block `acceptance.identity_judge` (committed profiles: `provider_id: local`, `model_id: null`, `vlm_stage: audit`, `max_calls_per_job: null`, `timeout_seconds: 300`): `provider_id`, `model_id` (cloud only, equal to the window's model), `vlm_stage` (local only: `audit` or `verification`), `max_calls_per_job` (`null` is unlimited, decision 457), `timeout_seconds` (one call, also bounded by the job deadline). A cloud provider must be listed in `verification.attesting_providers` (decision 537), needs `policy.allow_cloud`, and Claude needs `claude.sdk_max_retries: 0`. See [configs/README](../../configs/README.md).

## Limits

Identity is still judged for a candidate that already has a violated row: the job cap bounds the spend, and a call beyond it is `unknown`. The real effect on vn-01 is unmeasured until a live run with `provider_id: claude`; the Claude calls add latency and window calls (per job: the identity cap on top of the reference verification's).
