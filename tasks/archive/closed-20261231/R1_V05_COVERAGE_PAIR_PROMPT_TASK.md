> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R1 V05 coverage/reason pair prompt clarification

## Task brief

- **Task name:** State existing planner coverage/reason consistency in the Qwen instruction.
- **Responsible role:** PM direct implementation with independent prompt/contract QA.
- **Task difficulty and assigned model:** Bounded prompt-contract correction; PM direct.
- **Reasoning effort and reason:** Medium; the private live failure is now specifically classified, while semantic coverage must remain strict.
- **Objective:** Prevent the planner from treating `coverage_complete=false` and empty `unresolved_reasons` as a valid pair.
- **Current status:** Sprint 5/6 `TESTING`. The exact cloud-denied C06 Qwen-only job after root-code QA failed both normal and repair at `root/incomplete_without_reason`, with zero trusted requirements or candidates. Gemini planner 12/12 and image-edit 4/5 unchanged.
- **What was already done:** The six root validators retain their predicates and messages, pass 2,619 Windows tests/17 skips at 85.20% coverage and independent QA. The bounded live job identifies this specific predicate without exposing private output; owned compute was released.
- **Scope and affected files:** `requirement_planner.py` V05 system instruction and revision, prompt tests, plan/status/research notes. Keep model, sampling, transport, generated schema, validation, repair count, semantic coverage and fallback unchanged.
- **Expected output:** One explicit conditional instruction: `coverage_complete=false` requires at least one unique valid machine code; `coverage_complete=true` requires at least one requirement and an empty reason array. Unit tests bind both clauses and unchanged formal schema. One independently reviewed bounded local C06 observation may follow full gates.
- **Acceptance criteria:** No payload coercion, generated reason, threshold change or invented scene fact. Prior invalid pair still fails; prompt revision/digest changes and normal/repair share V05. If a live run still fails or reaches semantic audit, report that exact gate without claiming editing.
- **Constraints and security cautions:** Project `.venv`/local temp; no raw private response, `.secrets`, paid Gemini, new model, download or manual plan. All owned service/GPU processes must stop after any run.
- **What must not be repeated:** No sampler/output tuning, old-job promotion or E2E pass claim from a valid planner payload.

### Configuration impact

No operational setting changes. Existing `VisionSettings` and ignored official-VL C06 evaluation profile remain fixed; the prompt only states two existing protocol predicates from `RequirementPlannerPayload.validate_coverage_claim`. The V05 prompt revision is protocol-bound. No new example/profile setting or override applies; test the conditional with a non-default incomplete-coverage synthetic payload and the existing invalid-pair failure.

## Completion report

- **Work completed:** Bumped the planner prompt revision to V05 and stated both existing coverage/reason implications with an explicit warning not to claim complete coverage merely to satisfy schema. Added prompt/revision/digest assertions and a valid incomplete-with-reason fixture; no validator, wire or inference setting changed.
- **Result and evidence:** 74 focused tests, independent read-only QA with no scoped P0–P2 and Windows full suite (2,620 pass/17 skip, 85.19% coverage) passed. A service was started for a planned live run but stopped **before any V05 request** after the user's integration concern; ports/GPU returned idle. V05 has no live quality evidence.
- **Important changes and reasons:** The prompt accurately states the local rule identified by the previous bounded run, without adding C06 facts or changing the fail-closed semantic gate.
- **Problems, risks and remaining work:** Prompt wording cannot make the generated JSON Schema and local validator equivalent, nor prove the pinned server enforces the full schema. The [wire parity audit](R1_QWEN_SCHEMA_WIRE_READONLY_AUDIT.md) supersedes a blind V05 retry; compare a sanitized known-good user request and qualify the effective grammar first.

### Configuration audit

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Non-default override or failure test | Retained-literal class |
|---|---|---|---|---|---|
| Coverage/reason pair | Existing `RequirementPlannerPayload.validate_coverage_claim` | Same strict two-direction checks | N/A: wire protocol, stated in V05 prompt | Incomplete/complete valid and invalid pair tests | Protocol-bound |
| Prompt revision | `PLANNER_PROMPT_REVISION` | Digest binds revision and text | N/A: prompt artifact | V05 normal/repair revision and digest test | Protocol-bound |
| Qwen runtime/inference values | `RuntimeSettings.vision` | Existing validated config, unchanged | Ignored official-VL C06 profile | Existing override/failure suite and selected live identity | Configurable, unchanged |

## Handoff

- **Current status:** V05 code/QA complete but live request not submitted; no trusted ledger/candidate.
- **What was already done:** Prompt clarification and full offline gates; planned live service safely stopped.
- **What the next agent must do:** Resolve wire/local schema parity and the false capability claim before any live V05 observation.
- **What must not be repeated:** No raw capture, paid call, schema relaxation, fabricated reasons or success claim.
