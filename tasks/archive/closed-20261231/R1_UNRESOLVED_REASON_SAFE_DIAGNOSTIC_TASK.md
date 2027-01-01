> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R1 unresolved-reason safe diagnostic and prompt contract

## Task brief

- **Task name:** R1 fixed reason-item diagnostics and planner code-format clarification.
- **Responsible role:** PM implementation with independent QA.
- **Task difficulty and assigned model:** Bounded runtime change; PM direct work, independent QA delegated only for privacy review.
- **Reasoning effort and reason:** Medium; change is narrow, but retained failure evidence is security-sensitive.
- **Objective:** Distinguish invalid reason-item classes without retaining content, and state the existing `RegistryId` syntax explicitly to the Qwen planner.
- **Current status:** Sprint 5/6 `TESTING`; two 5,120-token Qwen-first C06 jobs failed normal and repair at `unresolved_reasons.item` / `field_invalid`; no trusted ledger or edited candidate.
- **What was already done:** [Read-only diagnosis](R1_UNRESOLVED_REASONS_ITEM_DIAG_TASK.md) proved that pattern, length and type errors collapse to the same fixed code. The exact private live subtype remains unknown. The JSON schema already constrains items, while the planner instruction merely says “unresolved reason.”
- **Scope and affected files:** `requirement_ledger.py` fixed evidence-code type, `planner_schema_diagnostics.py` classifier, `requirement_planner.py` prompt, their unit tests, research/status/plan notes. Do not change payload validation, coverage policy, model/profile settings or fallback behavior.
- **Expected output:** New allowlisted fixed subcodes for reason-item pattern, length and type failures; one explicit ASCII-code-format instruction; privacy and backward-compatibility tests; one independently reviewed and bounded local C06 observation only after test gates.
- **Acceptance criteria:** Old attempt evidence parses; safe codes remain bounded and aligned with safe locations; mixed validation errors preserve deterministic order without exposing input/message/context; the prompt accurately describes the current schema; invalid reason items still fail closed; no paid Gemini call; test and resource outcomes reported honestly.
- **Constraints and security cautions:** No `.secrets` read, raw private planner response capture, schema loosening, coercion, dropped reason, manual plan, model substitution, or automatic cloud fallback. Any local Qwen run must use the selected project-local artifacts, exact registered C06 source/prompt, project-local caches and explicit teardown. Do not infer E2E success from a valid schema alone.
- **What must not be repeated:** No token/sampler search, guessed invalid value, old-job promotion, unreviewed provider call or success-shaped edit claim.

### Configuration impact

No deployment or user-controlled setting changes. Existing `VisionSettings` schema and the tracked R1 plus ignored evaluation profiles remain the source of truth for model, output cap, sampling, device, resource and lifecycle choices. `RequirementPlannerPayload.unresolved_reasons` keeps its existing 1–128-character `RegistryId` protocol constraint; the prompt states it explicitly. The new classifier codes are fixed safety-bound observability vocabulary, not a tunable setting. The bounded local test, if run, must record the exact selected profile and its validated overrides; it must not mutate a tracked profile or infer a new model capability.

## Completion report

- **Work completed:** Added fixed reason-item pattern/length/type codes, clarified the existing ASCII code grammar in the V04 prompt, and retained the strict payload validator. Added old-evidence, mixed-order, eight-distinct-pair, invalid-value and privacy-sentinel regressions.
- **Result and evidence:** Independent QA closed its test-evidence P2; 66 focused tests and the Windows full suite (2,612 pass/17 skip, 85.16% coverage) passed. One exact cloud-denied C06 Qwen-only V04 job stopped at `root/other_validation` on normal and repair with zero trusted requirements/candidates. Ledger integrity and owned-process teardown passed; Gemini planner 12/12 and image-edit 4/5 remained unchanged. This is not a successful edit.
- **Important changes and reasons:** Fixed codes reveal failure classes without private response text; V04 states an existing schema constraint rather than coercing invalid output.
- **Problems, risks and remaining work:** V04's new root class did not identify a model defect. Subsequent source review established that local cross-field validation exceeds the transmitted JSON Schema; see the [wire parity audit](R1_QWEN_SCHEMA_WIRE_READONLY_AUDIT.md). Do not attribute the rejection to Qwen's schema compliance.

### Configuration audit

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Non-default override or failure test | Retained-literal class |
|---|---|---|---|---|---|
| Reason-item format and strict rejection | Existing `RequirementPlannerPayload.unresolved_reasons` / `RegistryId` | Existing Pydantic pattern/length/type checks unchanged | N/A: wire contract; described in planner prompt | Synthetic invalid pattern/length/type and valid-code tests | Protocol-bound |
| Fixed privacy-safe diagnostic vocabulary | `PlannerSchemaCode` and classifier | Literal allowlist and capped aligned evidence | N/A: internal evidence contract | Mixed-error, old-ledger, sentinel non-disclosure and cap tests | Safety-bound |
| Qwen model and inference controls | `RuntimeSettings.vision` | Existing validated config, unchanged | Tracked R1 and ignored local evaluation profile | Existing non-default override/failure suite; live profile identity recorded | Configurable, unchanged |

## Handoff

- **Current status:** Diagnostic/prompt change and V04 observation complete; no C06 candidate.
- **What was already done:** Fixed item codes, V04 instruction, QA/full suite and one negative local run.
- **What the next agent must do:** Use the wire-parity finding before interpreting another failure or changing the model.
- **What must not be repeated:** No private payload inspection, paid call, parameter tuning or E2E pass claim.
