> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R1 Qwen planner wire-schema projection design

## Task brief

- **Task name:** Design a versioned, locally verifiable planner wire schema for coverage/reason parity.
- **Responsible role:** GPT-6 Sol AI engineering research, independent of the PM's response-format configuration repair.
- **Task difficulty and assigned model:** Hard, GPT-6 Sol (`gpt-6-sol`).
- **Reasoning effort and reason:** High; grammar conversion, local validators and provider-specific schema projection must be distinguished without attributing an integration gap to the model.
- **Objective:** Find the smallest safe schema revision that exposes the complete/incomplete rule to pinned llama.cpp while preserving strict local validation and provider-neutral planner semantics.
- **Current status:** Sprint 5/6 `TESTING`; no edited C06 candidate. V05 request was stopped before inference. This is offline design, not implementation.
- **What was already done:** Read-only wire audit proved the currently sent schema does not express the local coverage/reason predicate; pinned converter assets were acquired into ignored project-local research storage.
- **Scope and affected files:** Read source and generated schema; run synthetic, offline converter experiments; document candidate and limits in [N025](../docs/note/N025-qwen-planner-wire-schema-projection.md). No runtime edits.
- **Expected output:** Exact branch constraints, converter evidence, Gemini divergence, configuration and validation implications.
- **Acceptance criteria:** No model/GPU/cloud/secret/private raw access; clearly separate source inspection, synthetic converter output and untested live behavior.
- **Constraints and security cautions:** Do not change response-format mode, schema renderer, Pydantic validators, budgets, provider ordering or evidence identity in this research task.
- **What must not be repeated:** No arbitrary sampler trial, model blame, manual ledger, raw response capture or edited-E2E claim.

### Configuration impact

None for this read-only design. No operational setting or runtime literal changes. A future implementation must inventory the schema revision and prompt/evidence identity, managed/external Qwen response-format mode, Gemini schema mode and profile examples under a separate pre-edit brief and row-by-row audit. The PM owns the concurrent `vision.structured_output` correction.

## Completion report

- **Work completed:** Inspected local payload validators and both provider projections; compared pinned Python converter output against pinned C++ converter source for a synthetic inlined two-branch `oneOf` proposal.
- **Result and evidence:** [N025](../docs/note/N025-qwen-planner-wire-schema-projection.md) records the exact branch design, bounded reason pattern, 70-rule/7,953-byte offline grammar, provider divergence and validation plan. No C++ binary/effective runtime grammar was qualified.
- **Important changes and reasons:** Research note and index only; runtime left untouched so PM can scope a separate versioned implementation with configuration gates.
- **Problems, risks and remaining work:** Candidate grammar is larger; capacity and C++/live behavior unproven. Gemini projector currently lacks `oneOf` support. The separate `vision.structured_output` repair must be reconciled before implementation.

### Configuration audit

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Non-default override or failure test | Retained-literal class |
|---|---|---|---|---|---|
| None changed in read-only research | Not applicable | No runtime code edited | Not applicable | Synthetic converter experiment only; no config override claim | Not applicable |

The proposed `contract_version` and `stage` literals are existing protocol-bound values, not newly configured operational choices. The proposed `maxItems:512` and 128-character ID bound inherit existing ledger safety limits; future runtime implementation must audit these literals and test them explicitly.

## Handoff

- **Current status:** Offline design complete; schema projection not implemented or live-qualified; no edited E2E.
- **What was already done:** Exact synthetic Python converter and pinned C++ source paths analyzed; candidate, bounds and risks recorded in N025.
- **What the next agent must do:** Create a separate pre-edit task/configuration impact and implement/test a versioned projection only after PM resolves response-format/Gemini scope; qualify C++/GBNF and capacity offline before any authorized live call.
- **What must not be repeated:** Do not call the model, silently change Gemini, relax Pydantic validation, coerce unresolved items or present this grammar output as live proof.
