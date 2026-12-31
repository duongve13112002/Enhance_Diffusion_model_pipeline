> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R1 planner root-failure safe codes

## Task brief

- **Task name:** Distinguish planner root validation failures without retaining response content.
- **Responsible role:** PM direct implementation, independent QA for privacy and failure invariants.
- **Task difficulty and assigned model:** Bounded contract/diagnostic change; PM direct.
- **Reasoning effort and reason:** Medium; each existing rejection must remain exact while evidence becomes narrower.
- **Objective:** Identify which existing whole-payload consistency check rejected the fresh V04 C06 response, using fixed codes only.
- **Current status:** Sprint 5/6 `TESTING`; V04 Qwen-only C06 normal and repair both returned `payload_validation` at `root` / `other_validation`; zero trusted requirements and no editor candidate. Gemini planner 12/12, image-edit 4/5 unchanged.
- **What was already done:** V04 clarified the reason-code format, added safe item subtypes, passed 2,612 Windows tests/17 skips at 85.16% coverage and independent privacy QA. One bounded live C06 request stopped at planning; correction/Gemini ledgers stayed integral and owned resources were released.
- **Scope and affected files:** `RequirementPlannerPayload.validate_coverage_claim`, fixed `PlannerSchemaCode`, `planner_schema_diagnostics.py`, synthetic unit tests, status/research notes. Preserve all existing validation predicates and messages. Do not touch source-image data, provider settings, prompts, editing or cloud fallback.
- **Expected output:** Six fixed root codes for duplicate unresolved reasons, complete-without-requirements, complete-with-unresolved-reasons, incomplete-without-reason, self-dependency, and out-of-range dependency; backward-compatibility/privacy tests and independent review.
- **Acceptance criteria:** Existing invalid payloads still fail; each branch maps to one non-content-bearing code at `root`; unknown root errors remain `other_validation`; old evidence parses; no private input/message/context is persisted. A further real run is a separate bounded observation after QA, never an E2E pass merely from valid JSON.
- **Constraints and security cautions:** No `.secrets` access, raw response capture, validator loosening, data coercion, arbitrary tuning, manual plan, paid Gemini call or download. Keep temporary/test artifacts under the project root.
- **What must not be repeated:** Do not infer a particular root branch from current `other_validation`; do not present a model run as an edited candidate.

### Configuration impact

No user-controlled operational setting changes. Existing `VisionSettings` and selected R1 profile remain unchanged. The six new fixed codes are safety-bound internal evidence vocabulary; each corresponds to an existing protocol consistency predicate in `RequirementPlannerPayload`. No deployment/example profile value is introduced. Tests must cover each existing rejection and the unknown fallback.

## Completion report

- **Work completed:** Replaced six existing whole-payload `ValueError` sites with fixed `PydanticCustomError` identities preserving their predicates, ordering and messages, and mapped them to allowlisted root codes. Added six synthetic failure/privacy tests and unknown fallback coverage.
- **Result and evidence:** 112 focused tests, independent QA with no scoped P0–P2 and Windows full suite (2,619 pass/17 skip, 85.20% coverage) passed. One exact same-profile cloud-denied C06 run returned `root/incomplete_without_reason` on both normal and repair; zero trusted requirements/candidates. Store/Gemini ledgers remained integral and owned service/GPU were released.
- **Important changes and reasons:** Safe fixed codes distinguish which existing local consistency predicate failed without storing the response or weakening rejection.
- **Problems, risks and remaining work:** The code proves a **local** validator failure, not a violation of the transmitted JSON Schema. The latter lacks the coverage/reason conditional. Do not infer the exact private payload from the fixed code; see the [wire parity audit](R1_QWEN_SCHEMA_WIRE_READONLY_AUDIT.md).

### Configuration audit

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Non-default override or failure test | Retained-literal class |
|---|---|---|---|---|---|
| Existing whole-payload consistency predicates | `RequirementPlannerPayload.validate_coverage_claim` | Same fail-closed predicates, stable fixed error identities | N/A: wire protocol | One failure test per predicate | Protocol-bound |
| Fixed root diagnostic labels | `PlannerSchemaCode` and `_fixed_error_code` | Literal allowlist; unknown remains generic | N/A: safety evidence | Code/location/privacy/old-evidence tests | Safety-bound |
| Qwen output/provider/resource choices | `RuntimeSettings.vision` | Unchanged existing validated profile | Ignored official-VL C06 evaluation profile | Existing override/failure tests; no new literal | Configurable, unchanged |

## Handoff

- **Current status:** Root taxonomy and bounded observation complete; no editor candidate.
- **What was already done:** Six fixed codes independently QA'd, full Windows gate passed, live C06 classified `incomplete_without_reason` twice.
- **What the next agent must do:** Correct project wire/local contract interpretation and the unconsumed capability claim before another live run.
- **What must not be repeated:** No raw payload, paid call, manual plan or E2E claim.
