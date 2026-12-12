# R3 reference second look (decision 945; R-261, R-234, R-260)

Evidence: `runs/lr779/arms-r5/lr779-gen-vn-01-r32` and `...vn-04-r32` (lr779 round 5). Verification status: CPU unit and contract tests with labelled doubles; no live call was made, so the effect on the real pass rate is unmeasured.

## Why

The first verifier judges every requirement row of a candidate in one call and saw the references, yet it called a row `met` when the candidate showed something of the same name but not what the reference shows: vn-01 (a stone basin accepted as the clay jar) and vn-04 (finger-like boulders accepted as stone hands). Identity judgement (`judge_reference_identity`) is per reference, never per row, so it did not catch either.

## Behaviour

For each candidate with a report and no violated row, every row that is `satisfied` and bound to at least one reference (`GenerationReferenceItem.requirement_ids`) gets one more question to the reference verifier's provider, with the candidate and only that row's reference image(s) ([contract](../../prompts/vlm/generation-reference-second-look.md)). `met` leaves the row; `not_met` makes it violated and overrides the first `met`; anything else (`unknown`, failure, cap, deadline, cancellation, unbound reply, oversized image, guarded automatic reference) makes it unverifiable. A status is never raised. With the stage on, a covered row nobody asked about is unavailable (`not_asked`), so no path leaves a covered row satisfied without a `met` reading. The verdict binds the lowered report, so the correction targets, `requirement_verdicts` and the pass gate see it unchanged; `requirement_verdicts` rows keep the first status in `verifier_status` and add `second_look`.

## Reuse of the reference-verify path

The pre-generation `reference_verify` check compares retrieved references with the request and has no candidate, so its logic does not fit. Its adapters do: the local stage client, `ClaudeReferenceVerifier` (role `reference_verify_primary`) and the Gemini stage `reference_verify` take the same `ReferenceVerifyCallable` call, admission rule, call ledger, window and `attesting_providers` rule. The second look reuses them (the image label `CANDIDATE` is accepted beside `REFERENCE:<id>`), so no new ledger role exists. The role and window limits must hold `reference_verification.max_calls_per_job` plus `second_look.max_calls_per_job` (`calls_per_job`), which the load-time ceiling and demand checks use; the stage deadline and per-slot context checks include the second look while it is on.

## Budget and stage wall (refrv round 1)

The second look runs inside the `verification` stage (`accept_generation_candidates`), so that stage's wall is `deadlines.verification_seconds + second_look.timeout_seconds` while the mode is on (`GenerationPipelineSettings.verification_stage_seconds`; the first accept, the count_reseed verification round and the reseed round-fit check all use it). A second look that outruns its own timeout leaves its rows unverifiable (`stage_deadline`) and keeps every first-look verdict; it can no longer be cancelled with the whole stage. Each pass's stage also carries `SecondLookStage.wall_end` (the pass start plus `verification_stage_seconds`), which bounds every call, so a first look that used most of the wall leaves the rows unverifiable (`stage_deadline`) instead of letting the wall cancel the accept. `max_calls_per_job` and the timer are per job, not per accept pass: the runtime holds one `SecondLookBudget` per job id (`SecondLookStage.budgets`, started at the job's first second look, dropped in `release`), so a count_reseed round does not reset them. The text-check deadlines keep `verification_seconds` (they do not run the second look).

## Configuration

Required block `retrieval.reference_verification.second_look` (committed `mode: "off"` in every profile): `mode`, `template_id`, `max_rows_per_call`, `max_calls_per_job`, `timeout_seconds`, `max_reason_characters`, `max_image_pixels`, `max_image_bytes` ([configs/README](../../configs/README.md)). It needs the check itself on.

## Limits

The second look can lower a first `met` only on the verifier's own reading; a verifier that repeats the first look's mistake still passes the row. One extra call per bound row per candidate adds latency and calls on the Haiku and L40S profiles; the shortfall, if any, is to be measured, not assumed. The ordering of candidates for the shared call cap is the first-look ranking.
