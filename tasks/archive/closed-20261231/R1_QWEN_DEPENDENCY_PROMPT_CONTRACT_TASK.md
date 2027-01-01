> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R1 Qwen dependency-index prompt contract after V06 live safe-stop

## Task brief

- **Task name:** R1-QWEN-DEPENDENCY-PROMPT-CONTRACT.
- **Responsible role:** PM direct implementation, independent QA before another live request.
- **Task difficulty and assigned model:** Small bounded prompt-contract correction; PM direct.
- **Reasoning effort and reason:** Medium; distinguish a project instruction omission from model incapacity without weakening the validator.
- **Objective:** State the existing zero-based `depends_on_indices` contract in both normal and repair planner prompts, so Qwen is not judged against an unstated local self-dependency rule.
- **Current status:** Sprint 5/6 `TESTING`; the exact cloud-denied C06 V06 durable run stopped before editor. Normal and repair both failed local `planner_self_dependency` validation; no trusted requirements or candidate. The pinned server did enforce the projected two-branch coverage grammar in a separate synthetic test, but that grammar cannot express dynamic self-index exclusion.
- **What was already done:** Explicit `json_schema` request mode, versioned coverage-pair wire schema, independent QA, 2,648-pass Windows suite, pinned synthetic C++ grammar qualification and complete resource teardown.
- **Scope and affected files:** Only `requirement_planner.py` prompt revision/text, focused prompt tests, this task, N025/index, plan/status/context/implementation notes and live report. Do not alter `RequirementPlannerPayload`, dependency semantics, wire schema, model, sampler, budgets, routes or cloud policy.
- **Expected output:** Versioned normal and repair instructions: requirements are zero-based ordered items; omit/empty dependencies when independent; any dependency must point to another in-range item, with no repeats or fabricated relation. Explicit tests for wording, shared schema, distinct prompt hash and local fail-closed self-dependency validation.
- **Acceptance criteria:** Focused and full CPU/static gates, independent QA with no P0-P2; no claim that wording guarantees model compliance. A later separately labelled one-run C06 request is permitted only after these gates and the usual artifact/store/port/GPU checks.
- **Constraints and security cautions:** Use `.venv` and project-local artifacts. No secrets, raw private response capture, Gemini call, validator relaxation, generic dependency stripping or synthetic success claim.
- **What must not be repeated:** Do not count the synthetic grammar probe or HTTP 202 as edited E2E; do not substitute a manual plan or change model parameters.

### Configuration impact

None. This changes only a versioned protocol prompt instruction for the pre-existing dependency field. Model/provider/path/device/resource/concurrency/inference/timeout/lifecycle choices remain in the validated profile; the wire schema and local validator do not change. The prompt revision is protocol/evidence identity, not a configurable deployment choice.

## Completion report

- **Work completed:** Advanced the planner prompt revision from V06 to V07 and stated zero-based ordered dependency indices, independent omission/empty list, in-range distinct non-self references and no invented links. Repair instructions now explicitly re-check these invariants against the newly ordered list. No wire schema, Pydantic validator, provider, model, profile or cloud policy changed.
- **Result and evidence:** 162 focused planner/Qwen/Gemini/projection CPU tests passed, including an explicit `planner_self_dependency` fail-closed regression. Independent GPT-6 Luna/medium QA found no scoped P0-P2 and ran a 38-test focused slice. The final V07 Windows stable-tree suite passed 2,649/17 at 85.21% coverage; full Ruff check/format, Flake8, strict mypy (117 source files), pip check, synchronized rules and diff check passed. Live V07 behavior remains pending.
- **Important changes and reasons:** V06 omitted `depends_on_indices` semantics while local validation rejected a dynamic self-index in both real C06 attempts. V07 makes the actual contract visible without removing legitimate relation dependencies. The prompt revision changes evidence identity so older failures cannot be reclassified.
- **Problems, risks and remaining work:** The dynamic self-index condition is not enforced by the generic grammar; prompt text is not a guarantee. Re-run full gates, then one separately labelled exact C06 job. Any further safe-stop must be reported as such, not model incapacity or edited E2E.

### Configuration audit

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Non-default override or failure test | Retained-literal class |
|---|---|---|---|---|---|
| Dependency-index prompt semantics and revision | Existing `RequirementDraft.depends_on_indices` plus planner renderer; no deployment setting | Local Pydantic self/out-of-range/duplicate validation remains authoritative | Same Qwen profiles; no profile change | Prompt normal/repair and invalid-index tests; independent QA | Protocol/safety-bound |
| Inference, route and cloud consent | Existing `vision`, `correction`, request `policy.allow_cloud` | Existing schema and offline preflight | Ignored official-VL R1 C06 profile | Existing config override/failure tests; live request remains cloud-denied | Configurable, unchanged |

## Handoff

- **Current status:** V07 prompt correction, independent QA and full stable-tree gates complete; live effect pending.
- **What was already done:** Pinned server grammar qualified; V06 true live code `self_dependency`; V07 normal/repair wording, 162 focused tests, Luna review 38 tests/no scoped P0-P2, Windows 2,649/17 at 85.21% plus static.
- **What the next agent must do:** Conduct one labelled exact C06 Qwen-first cloud-denied run with honest first-failing-stage reporting.
- **What must not be repeated:** No model blame, paid call, validator weakening, raw response disclosure or edited-E2E claim.
