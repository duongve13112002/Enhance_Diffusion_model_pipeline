# Verification and Result Gating

## Technical checks

Check decodability, canonical geometry, color/alpha handling, suspicious reused outputs, absent image responses, required-reference transmission, complete unique IDs, allowed/protected region overlap, policy and manifest consistency. Compute raw outside-support pixel diagnostics only when geometry matches.

Do not silently align, resize or recolor the candidate to improve a metric. A transformed diagnostic may exist as a separately labeled research measure, not as a replacement for the raw one. Compression or small photometric changes do not automatically establish semantic corruption; calibrate thresholds per preset. For global edits, outside-support metrics are not applicable.

## Visual verification

The verifier receives frozen requirements, SOURCE, CANDIDATE, applicable references and preservation goals. It evaluates repaired requirements, requirements previously satisfied and new issues introduced by the edit. Do not prime it with the editor's self-congratulation.

A valid play activity need not match the reference's exact game or pose. An unreadable symbol remains unverifiable. Semantic identity preservation is different from pixel equality; pixel measurements belong to application code. Reusing the planner's VLM does not produce an independent judge.

## Status definitions

| Status | Meaning |
|---|---|
| `unchanged` | Applicable requirements have sufficient evidence of satisfaction; no editor call. |
| `plan_ready` / `mask_ready` | Requested review boundary reached; no claim of a completed edit. |
| `passed_automated_checks` | All required checks pass the current rubric with adequate coverage; not absolute correctness. |
| `needs_review` | Missing information, ambiguity, uncertainty, approval or preservation evidence. |
| `unsupported` | Required operation/capability is unavailable under current policy/backend. |
| `not_completed` | Candidate exists but required outcomes remain unmet or the allowed budget ended. |
| `failed` | Runtime, transport, file or unrecoverable schema failure. |

The application owns final status. Mandatory failures cannot be hidden by an average score. Missing or duplicate verification IDs invalidate the response; never fill them with pass. Unknown mandatory checks prevent acceptance. Candidate files can be retained for diagnosis without being promoted to final results.

## Evidence requirements

Keep task-quality evidence separate from transport, schema and mock evidence. Report the abstention/review rate instead of hiding it outside success denominators. Include human-reviewed subsets and no-op cases. See [acceptance](../tests/ACCEPTANCE.md) and [the report template](../tests/TEST_REPORT_TEMPLATE.md).
