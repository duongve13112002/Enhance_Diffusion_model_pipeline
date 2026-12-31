> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R1 Qwen fixed-code diagnostic independent QA

## Task brief

- **Task name:** R1-QWEN-FIXED-CODE-INDEPENDENT-QA.
- **Responsible role:** Independent QA, GPT-6 Luna (`gpt-6-luna`).
- **Task difficulty and assigned model:** Medium bounded privacy and correctness review of a narrow evidence path.
- **Reasoning effort and reason:** Medium; inspect the exact changed source and adversarial tests, escalating only if the evidence shows a deeper security issue.
- **Objective:** Decide whether the new fixed validation-code evidence is safe enough for one PM-owned local Qwen C06 observation, without allowing raw response retention or weakening strict planner behavior.
- **Current status:** Developer focused gate reports 133 passes plus touched static checks. Full suite and live use are pending. Gemini planner 9/9; only local Qwen rerun is in scope.
- **What was already done:** Unsafe raw writer was removed. The new developer slice adds optional `schema_error_codes`, fixed known Pydantic/custom validator codes and a generic fallback; all locations remain allowlisted.
- **Scope and affected files:** Read-only review of `requirement_ledger.py`, `planner_schema_diagnostics.py`, `requirement_planner.py`, adjacent tests, task/notes/config impact. Add adversarial test(s) only if needed, but do not edit developer-owned runtime files; report defects precisely.
- **Expected output:** P0–P2 findings with exact file/line and reproducer or explicit no scoped blocker; test evidence and a GO/NO-GO for one Qwen-only local observation after PM full Windows gate. Configuration audit assessment and four-part handoff.
- **Acceptance criteria:** No response text, Pydantic message/input/context, prompt or secret can enter evidence/logs/exception serialization; unknown error types/locations stay generic; list length and association bounded; old evidence parses; strict validation/coverage, Qwen normal+one repair, cloud denial and concurrency/cancellation remain unchanged. Confirm test-owned sentinel and no-artifact regressions. Report untested Ubuntu/live separately.
- **Constraints and security cautions:** No model/cloud call, credential read, private raw response or large download. Project `.venv` and project-local cache/temp for tests. Do not claim independent QA of unrelated dirty-worktree changes.
- **What must not be repeated:** No speculative item repair, raw capture, C06 content inference, paid fallback or broad E2E claim.

### Configuration impact

None: independent review changes no user-controlled operational value. Verify the developer's stated fixed-vocabulary safety/protocol classification and absence of new hidden model/path/resource settings; return any gap as a release blocker.

## Completion report

- **Work completed:** Independently reviewed the classifier, evidence model, planner wiring, added order-permutation regressions and configuration audit. Re-ran focused adversarial tests in the project virtualenv. No runtime, provider or test files were edited.
- **Result and evidence:** The P2 same-location code-loss finding is closed by `planner_schema_diagnostics.py` now deduplicating distinct `(safe location, fixed code)` pairs, while preserving the eight-entry cap and aligned fields. The new regression covers both orders for `item_non_object` and `source_offset_pair` at `requirements.item`. The project interpreter `.venv/Scripts/python.exe` ran `pytest -q -p no:cacheprovider tests/unit/test_planner_schema_diagnostics.py tests/unit/test_requirement_planner.py tests/unit/test_requirement_ledger.py`: **72 passed**.
- **Privacy/correctness result:** No scoped P0–P2 remains. The classifier reads only Pydantic error type/location with input, context and URL excluded; field names are allowlisted or mapped to `unknown`; output codes/categories are fixed literals. Sentinel tests confirm private text is absent from classification and serialized ledger evidence, no diagnostic file is created, and old attempt evidence without the new codes still parses. Qwen remains first with only one repair; the classifier is attached only to Qwen schema failures. Cancellation and parallel request regressions remain passing.
- **Problems, risks and remaining work:** The exact C06 response was not inspected, so no cause can be inferred from its hash or from synthetic regressions. This QA does not establish live Qwen behavior, edit quality, Ubuntu compatibility, or a successful C06 plan/candidate. **GO** for one full Qwen-first C06 E2E run after the PM full gate, subject to the existing run authorization/profile/resource checks. **NO-GO** for a standalone Qwen-only diagnostic or manual-plan shortcut; stop safely if Qwen cannot establish a valid reviewed plan. No model, cloud, secret, raw private response, or large download was accessed.

### Configuration audit

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Non-default override or failure test | Retained-literal class |
|---|---|---|---|---|---|
| No QA-owned runtime value changed | N/A | Read-only review | Existing R1 profiles | Not applicable | N/A; no QA-owned runtime literal |
| Fixed schema-code vocabulary and eight-entry ceiling | Internal evidence contract in `src/image_correction/requirement_ledger.py` and `planner_schema_diagnostics.py`; not user configuration | Literal union, strict evidence model, response-category/length alignment, response parser bound; unknown error types map to `other_validation`; distinct safe-location/code pairs are deduplicated | No profile setting; fixed internal protocol | `test_fixed_item_codes_are_distinct_and_never_copy_values`, `test_unknown_validation_type_collapses_to_one_fixed_code`, `test_old_attempt_evidence_parses_and_new_codes_are_strictly_bounded`, and two-order `test_distinct_codes_at_same_safe_location_survive_item_order` | Safety/protocol-bound; no scoped defect |
| Existing Qwen response byte limit | `requirement_planner.max_response_bytes` and `vision.max_response_bytes` | Existing validated settings; the classifier receives the planner's configured bound | `configs/dev.yaml`, `configs/r1-gemini-planner-e2e.example.yaml` | `test_existing_nondefault_response_bound_is_applied_without_artifact` passed | Configurable existing value; unchanged |

No new model/provider/path/device/resource/concurrency/timeout/lifecycle setting was introduced. The vocabulary and maximum count are fixed observability/safety protocol values, not deployment choices. QA did not alter them or run profile override tests beyond the existing non-default response-bound test.

## Handoff

- **Current status:** Scoped privacy and diagnostic-coverage review passes; P2 finding closed. GO for one full Qwen-first C06 E2E only after PM's full gate; no standalone Qwen-only run.
- **What was already done:** Rechecked the pair aggregation and both-order regression; project-venv focused suite passed 72 tests. Confirmed backward-compatible parsing, strict fixed-code validation, no raw response artifact, and intact normal/one-repair/cancellation/concurrency tests.
- **What the next agent must do:** PM runs the full Windows gate, confirms active profile, authorization and resource prerequisites, then may perform one full Qwen-first C06 E2E under the existing user constraint. Keep Ubuntu CI and actual live outcome separately reported.
- **What must not be repeated:** Do not read `.secrets/` or private raw responses, infer C06 content from hashes, run a standalone local Qwen-only probe, call Gemini, or use a manual plan shortcut.
