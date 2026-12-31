> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R1 Qwen wire/schema parity audit

## Task brief

- **Task name:** Verify the Qwen OpenAI wire, generated JSON Schema and local validator boundary.
- **Responsible role:** GPT-6 Sol/high independent technical audit with PM source review.
- **Task difficulty and assigned model:** Hard, GPT-6 Sol (`gpt-6-sol`); high effort because a false model-blame conclusion would change architecture and paid-service use.
- **Objective:** Determine which observed C06 rejections are demonstrably caused by project contract/wire mismatch versus provider noncompliance, without inspecting raw private model text.
- **Current status:** Sprint 5/6 `TESTING`, no edited C06 candidate. V04 normal and repair failed local `root/incomplete_without_reason`; V05 service was stopped before a request after the user reported the same 2-bit Qwen obeys schemas in their own llama.cpp use.
- **What was already done:** The project sends `RequirementPlannerPayload.model_json_schema()` via OpenAI `response_format`. PM source inspection found no conditional/minItems constraining `coverage_complete=false` to have a reason; the Python after-validator rejects that pair. `vision.structured_output: capability_checked` appears unused at runtime. Pinned llama.cpp documentation states conditional keywords and nested `$ref`s are unsupported/broken; the generated planner schema contains `requirements → RequirementDraft → RequirementKind` references.
- **Scope and affected files:** Read-only inspect renderer, provider/client transport, managed server arguments, selected profile, generated schema, installed SDK serialization, pinned llama.cpp code/docs and synthetic no-network tests. No runtime code/model call. Report a precise evidence matrix and minimal safe implementation/test plan.
- **Expected output:** Confirmed HTTP wire shape and image order; exact projected versus local-only predicates; unsupported schema features; whether a real capability check exists; separate documented behavior, synthetic experiment and untested runtime inference.
- **Acceptance criteria:** No private payload or secret exposed; no false claim that schema rejection proves GGUF incapacity; explicit first failing project contract and bounded follow-up options with configuration impact.
- **Constraints/security cautions:** Use project `.venv`/local temp for tests. Do not call model, GPU, Gemini or external service; do not download artifacts. Treat a GitHub issue as an unconfirmed report unless pinned source or experiment corroborates it.
- **What must not be repeated:** No arbitrary sampler/prompt tuning, implicit cloud fallback, manual ledger, relaxed semantic validator or edited E2E claim.

### Configuration impact

None for this read-only audit. Existing `VisionSettings` and selected ignored official-VL C06 profile are inspected, not changed. Any later correction to `structured_output`, response-format mode, model/runtime path, provider or schema projection needs a new pre-edit brief, validated profile changes, override/failure tests and row-by-row audit.

## Completion report

Read-only audit completed in the [line-linked independent report](R1_QWEN_SCHEMA_WIRE_READONLY_AUDIT.md). Installed OpenAI SDK 3.13.0 with `httpx.MockTransport` serialized the expected endpoint, schema, sampling and text → image data URL → text order. Pinned llama.cpp source reads the inner `response_format.json_schema.schema` but does not use wrapper `name`/`strict` as a semantic guarantee. The generated schema omits the local coverage/reason conditional and contains nested `$ref`s flagged by the pinned grammar guide. `vision.structured_output: capability_checked` is unconsumed: P2 configuration/release-contract defect. No private response, secret, model, GPU or paid call was used. No actual effective grammar or V05 live result was obtained.

### Configuration audit

No operational setting changed. Audit the apparent ignored `vision.structured_output` field as a release finding; do not silently rename/remove it in this read-only task.

## Handoff

- **Current status:** Read-only audit complete; no V05 live request or candidate.
- **What was already done:** User's objection accepted, idle service stopped, exact SDK wire and pinned parser inspected; project contract/capability gaps identified.
- **What the next agent must do:** Compare a sanitized successful user wire, qualify effective grammar offline and scope a separate configuration-contract correction.
- **What must not be repeated:** No model blame, paid call, private raw response, sampler tuning or E2E claim.
