> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R1 unresolved-reasons item contract diagnosis

## Task brief

- **Task name:** R1 privacy-safe repeated `unresolved_reasons.item` diagnosis.
- **Responsible role:** AI Engineer, GPT-6 Sol, with PM independent review.
- **Task difficulty and assigned model:** Hard, GPT-6 Sol (`gpt-6-sol`).
- **Reasoning effort and reason:** High; the retained safe code collapses several Pydantic failures and a speculative repair could admit an incomplete plan.
- **Objective:** Determine whether the repeated C06 Qwen planner failure has a demonstrable prompt/schema/code mismatch, and propose the smallest privacy-safe evidence or fix needed to progress toward a trusted ledger.
- **Current status:** Sprint 5/6 `TESTING`, no edited E2E pass. Two fresh exact C06 jobs at 5,120 output tokens (baseline and official Qwen VL sampling) both returned normal/repair `payload_validation` at `unresolved_reasons.item` / `field_invalid`, with zero trusted requirements. Gemini planner 12/12 and image-edit 4/5 unchanged.
- **What was already done:** Prior [requirement-item diagnosis](R1_QWEN_REQUIREMENT_ITEM_REPAIR_TASK.md) showed multiple `requirements.item` causes and implemented fixed privacy-safe codes. N021 records the installed SDK/Pydantic and pinned llama.cpp JSON-schema evidence. Current `RequirementPlannerPayload.unresolved_reasons` is a tuple of `RegistryId`; the prompt says “unresolved reason” but the exact invalid private value is not stored. Two local sampler/output evaluations were completed and arbitrary hyperparameter search stopped.
- **Scope and affected files:** Read-only inspect `requirement_ledger.py`, `requirement_planner.py`, `planner_schema_diagnostics.py`, the selected response schema, Qwen provider/wire, N021/N024 and relevant tests. Use synthetic test-owned payloads to distinguish Pydantic failure types and model-schema expressibility; never inspect or reconstruct raw private Qwen response. Document exact findings and a bounded next implementation/test proposal only if justified.
- **Expected output:** A short evidence table of possible causes versus currently observable code, exact prompt/schema mismatch if proven, whether it explains the live `field_invalid` code, and a minimally scoped follow-up with tests/privacy safeguards. Do not write a success-shaped fix from inference alone.
- **Acceptance criteria:** Differentiate source inspection, synthetic reproduction, pinned runtime documentation and live evidence; preserve strict mandatory coverage and fail-closed outcomes; no raw content, secrets, model/GPU/cloud call or ledger mutation. If an item-specific cause remains unidentifiable, say so plainly and specify the minimal safe diagnostic needed before another live run.
- **Constraints/security cautions:** Use project `.venv` and project-local temp/cache for any CPU test. Do not read `.secrets`, private Qwen planner text, or user image bytes. No downloaded model or paid call. Do not change the validator/prompt/runtime without a separately updated Configuration impact and PM review.
- **What must not be repeated:** No arbitrary output/sampler tuning, ID rewrite, coerced reason strings, dropped unresolved items, fabricated complete ledger, old-job promotion, or E2E pass claim.

### Configuration impact

None for this read-only diagnosis: no operational setting or runtime code is authorized to change. Existing validated source is `VisionSettings` and `RequirementPlannerPayload`; relevant examples are the tracked R1 profile and two ignored evaluation profiles. If a later prompt/validator/diagnostic patch is proposed, create a new pre-edit task brief with the affected setting/schema/profile inventory and row-by-row audit/tests before implementation.

## Completion report

Read-only source inspection and project-venv synthetic classification establish an ambiguous but bounded contract gap. `RequirementPlannerPayload.unresolved_reasons` is an optional array of `RegistryId` strings (1–128 ASCII characters, first alphanumeric, then alphanumeric/period/underscore/colon/hyphen). When `coverage_complete=false`, the local after-validator requires at least one reason. The generated JSON schema includes the anchored pattern, item length and array bound; the renderer passes that same schema to the Qwen response-format wire and embeds it in `output_schema` in the user text. The system instruction, however, says only to emit “an unresolved reason” and never states that each reason must be a short machine-readable code rather than prose. This is a demonstrable prompt clarity gap, not a proven explanation of the private live value. The pinned [llama.cpp b10883 grammar guide](https://github.com/ggml-org/llama.cpp/blob/91f6a6cf361385700bbe15981f0f39909df77498/grammars/README.md#json-schemas--gbnf) documents anchored-pattern support in its JSON-schema subset but warns unsupported features may be skipped silently; no actual grammar dump or live item was inspected.

| Synthetic, test-owned shape | Pydantic error location/type | Existing safe classification | What the live code can establish |
| --- | --- | --- | --- |
| Natural sentence with spaces, slash-separated code or non-ASCII characters | `unresolved_reasons.<index>` / `string_pattern_mismatch` | `unresolved_reasons.item` / `field_invalid` | Compatible with live evidence; exact value unknown |
| Empty string or string longer than 128 characters | Same item / `string_too_short` or `string_too_long` | Same item / `field_invalid` | Equally compatible |
| Integer or `null` item | Same item / `string_type` | Same item / `field_invalid` | Equally compatible |
| Two duplicate valid codes | Root / `value_error` | `root` / `other_validation` | Does not by itself explain the reported item code |
| Whole field is a scalar, not an array | `unresolved_reasons` / `tuple_type` | `unresolved_reasons` / `field_invalid` | Does not by itself explain the reported item location |
| Valid machine code such as `ambiguous_source_excerpt` | No payload error | Valid payload shape | Semantic coverage is still separately checked; valid code is not E2E success |

The fixed classifier maps item indices to `item`, collapses these distinct field error types to `field_invalid`, retains at most eight distinct location/code pairs, and never persists raw values or arbitrary exception text. Therefore the two real C06 jobs show at least one invalid `unresolved_reasons` element in each normal/repair attempt, not whether it was prose, length, type, or another simultaneous error. The second sampling profile repeating the same safe class does not identify a common response value, nor prove schema grammar enforcement or the effect of a prompt repair. Existing focused CPU tests passed `79` across diagnostics, planner and Qwen provider. A separate read-only synthetic matrix was run through the installed Pydantic and classifier; no private response, image, secret, model, GPU, cloud service or ledger was touched.

Minimal next task proposal, not authorization: first extend the fixed privacy-safe diagnostic for `unresolved_reasons.item` only with allowlisted `pattern_invalid`, `length_invalid` and `type_invalid` subcodes, leaving unknown cases generic. Test old-ledger compatibility, mixed-error ordering, eight-entry bound and sentinel non-disclosure; obtain independent privacy QA before a separately authorized bounded local run. The smallest prompt clarification, if reviewed in the same or a following scoped task, is to instruct `unresolved_reasons` as 1–128-character ASCII machine codes matching the existing pattern (for example `ambiguous_source_excerpt`), not natural sentences; retain the exact schema and fail-closed coverage validator. Because the private live subtype is not known, this is a plausible correction to a clarity gap, not a proven C06 fix. Any runtime/prompt change needs its own pre-edit task brief, Configuration impact and row-by-row audit.

### Configuration audit

None changed. Existing values inspected only: `RegistryId` grammar (protocol-bound), 128-character identifier cap and 512-item array cap (bounded schema limits), eight safe diagnostic pairs (privacy/safety bound), one normal plus at most one repair (existing planner policy), and the configured Qwen output/sampling profiles (unchanged). No new configuration, example/profile or override test applies to this read-only task; any proposed code/prompt change requires a new pre-edit Configuration impact and audit.

## Handoff

- **Current status:** Read-only diagnosis complete; live item subtype remains unidentifiable, and there is still no trusted C06 ledger or candidate.
- **What was already done:** Existing two local 5,120-cap jobs were not rerun. Source, exact projected schema, pinned runtime guide and synthetic classifier behavior were inspected; 79 focused CPU tests passed. No runtime code or operational setting changed.
- **What the next agent must do:** PM should review the fixed-subtype diagnostic proposal and, if approved, create a separate pre-edit implementation brief with privacy QA and a bounded live-evidence plan; consider the prompt code-format clarification without weakening the validator.
- **What must not be repeated:** No raw capture, paid/model call, guessed item repair, coercion/drop of invalid reasons, schema loosening, sampler search, manual plan or E2E claim.
