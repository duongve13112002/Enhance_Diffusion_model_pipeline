> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R1 Qwen requirement-item payload repair

## Task brief

- **Task name:** R1-QWEN-REQUIREMENT-ITEM-REPAIR.
- **Responsible role:** AI Engineer/Developer with later independent QA; GPT-6 Sol (`gpt-6-sol`).
- **Task difficulty and assigned model:** Hard; local model output, constrained JSON schema, strict semantic validation and privacy boundaries interact.
- **Reasoning effort and reason:** High; inspect the installed OpenAI/llama.cpp behavior and current call chain before choosing a narrow repair, and avoid turning an invalid plan into a false success.
- **Objective:** Address the observed Qwen C06 normal/repair `schema_failure` classified as `payload_validation` at `requirements.item`, while preserving strict local payload and mandatory-coverage checks. Establish whether the current response schema is actually sent/enforced and fix a demonstrated prompt/wire/validation mismatch, not an assumed model answer.
- **Current status:** Sprint 5/6 `TESTING`; Gemini planner 9/9 exhausted. One dev-only C06 Qwen-only job with `allow_cloud=false` produced two identical response hashes and the same safe category/location, no candidate.
- **What was already done:** Raw-response capture failed privacy QA and was removed before live use. The classifier retains only fixed labels. The exact Qwen GGUF/projector and llama.cpp CUDA runtime were hash-verified locally; full Windows 2,501/17 skips at 85.12% branch-aware coverage and privacy QA passed before the diagnostic.
- **Scope and affected files:** Inspect `requirement_planner.py`, `requirement_ledger.py`, `qwen_client.py`, provider/runtime wiring, prompt V06 and selected pinned installed library/runtime source, related tests and R1 profile. Make only a source-backed, minimal runtime repair if the failure mechanism is demonstrated with synthetic tests or safe protocol evidence. Record design in this task, `tasks/IMPLEMENTATION_PLAN.md`, `implementation-notes.md` and any required `docs/note/` index entry. PM owns later live GPU test.
- **Expected output:** Documented causal hypothesis with evidence; a safe production-oriented patch and focused CPU regressions if supported; or an honest blocker with the exact missing evidence. Handoff must include current status, work done, next action and what not to repeat.
- **Acceptance criteria:** Installed API signatures/wire semantics checked at pinned versions; no raw Qwen text persisted/logged; no field coercion, silent item dropping, fabricated requirements, permission expansion or weakened `RequirementPlannerPayload` validation. Tests cover valid and invalid requirement items, Qwen normal/repair, JSON schema transport, malformed/extra-field/oversized content, no cloud fallback under request denial, and unchanged semantic-coverage gate. Run focused tests and static checks; independent QA and full suite before PM live retest.
- **Constraints and security cautions:** Use project `.venv` and project-local cache/temp only. No real credential access, cloud/model call or download in this delegated task. Do not inspect private source-image bytes unless required by a separately approved test. Do not alter budget ledger or image-edit allowance.
- **What must not be repeated:** No private raw capture, Gemini probe, response-hash content inference, relaxed Pydantic schema, hardcoded C06 answer or mock-as-live claim.

### Configuration impact

Potentially affected: `vision.structured_output`, `vision.max_output_tokens`, `vision.max_response_bytes`, `requirement_planner.max_response_bytes` and prompt revision/response schema generated from `RequirementPlannerPayload`; sources are `src/image_correction/config.py`, `src/image_correction/requirement_planner.py` and explicit R1/dev profiles. Preserve existing validated values unless evidence requires a change. A prompt/schema bug fix may have **no new user-controlled setting** because the output contract is protocol-bound; if any model/provider/resource/timeout/quality setting changes, amend this section and the example profile **before runtime edits**, then add non-default override/failure tests. Do not hide a deployment choice in a source literal.

## Completion report

- **Work completed:** Inspected the exact planner prompt/schema generation, Qwen provider and OpenAI SDK call path, strict item validator, classifier and pinned llama.cpp schema documentation. Reproduced three distinct `requirements.item` classifications with synthetic payloads. No runtime or configuration value was changed.
- **Result and evidence:** The Qwen provider passes `RequirementPlannerPayload.model_json_schema()` through the installed `openai==3.13.0` async `chat.completions.create(response_format={"type":"json_schema","json_schema":{"name":"validated_response","strict":true,"schema":...}})`. The installed `pydantic==2.13.5` schema expresses item field types and bounds but not paired source offsets or unique dependency indices. Synthetic one-sided offsets, duplicate dependency indices and non-object items each yield the same allowlisted `requirements.item` location. The first two both have Pydantic `value_error`; the non-object has `model_type`. The live label and matching hashes therefore cannot identify which repair is correct. Existing focused tests passed: 100 tests across planner schema diagnostics, requirement planner, Qwen provider and client. This is a diagnosis, not a successful repair or live Qwen qualification.
- **Important changes and reasons:** Documentation-only update of this brief, N021/index and implementation notes. The strict validator, Qwen-first order, one bounded repair, cloud denial and semantic coverage gate remain unchanged because changing any of them on the current evidence could admit invalid or incomplete plans.
- **Problems, risks and remaining work:** A separately scoped, privacy-reviewed diagnostic could map Pydantic error types and named validator failures to a fixed vocabulary, without persisting values, arbitrary messages or raw response text. Generic error type cannot separate the two `value_error` cases; stable validator-specific codes would be required. The PM must review that proposal and obtain new evidence before assigning a specific item repair. No additional live model/cloud call is authorized by this report. No new regression was added because no runtime behavior was changed; independent QA/full suite/Ubuntu and live retest remain PM gates.

### Configuration audit

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Non-default override or failure test | Retained-literal class |
|---|---|---|---|---|---|
| None: no operational value or runtime path changed; existing `vision.structured_output`, token/byte bounds and planner response limit were inspected only | Existing `src/image_correction/config.py` and R1/dev profiles | Existing validators unchanged | Existing R1/dev profiles unchanged | 100 existing focused Qwen/planner tests passed; no new override required for a documentation-only diagnosis | Existing schema/wire literals are protocol-bound; no new literal |

## Handoff

- **Current status:** `BLOCKED` for an item-specific repair; no new cloud allowance and no runtime change.
- **What was already done:** Exact installed wire and item validation were inspected. Synthetic cases proved multiple distinct causes collapse to the live `requirements.item` label; the real invalid value/type is unavailable.
- **What the next agent must do:** If PM approves a separate fixed-vocabulary diagnostic, design and independently privacy-review it, run focused/full gates, and only then obtain a bounded PM-owned Qwen observation. Use that evidence to assign a specific repair or retain the safe review outcome.
- **What must not be repeated:** No raw capture, inference from hashes, speculative coercion/schema relaxation, Gemini call, fabricated plan or E2E success claim.
