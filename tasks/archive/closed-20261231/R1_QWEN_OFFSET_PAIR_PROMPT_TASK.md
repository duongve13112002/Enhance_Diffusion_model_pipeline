> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R1 Qwen source-offset pair prompt repair

## Task brief

- **Task name:** R1-QWEN-OFFSET-PAIR-PROMPT-REPAIR.
- **Responsible role:** PM direct bounded prompt/contract fix, then independent QA.
- **Task difficulty and assigned model:** Medium; the live failure is exact and the fix is constrained to planner instructions and tests.
- **Reasoning effort and reason:** High enough to preserve provenance/semantic gates and avoid turning a prompt hint into a hidden validator bypass.
- **Objective:** Tell Qwen explicitly how to emit `source_start`/`source_end` as a valid zero-based, end-exclusive pair (or both null only when the excerpt is uniquely matchable), and tell its one permitted repair attempt not to repeat an invalid one-sided pair. Retain strict Pydantic/source validation and safe review on failure.
- **Current status:** Sprint 5/6 `TESTING`. One full correction-service C06 rerun with cloud denied stopped before editor. Both Qwen attempts returned `payload_validation` with fixed code `source_offset_pair`; no candidate. Gemini planner remains 9/9, image-edit 4/5, all compute exited.
- **What was already done:** The fixed-code diagnostic passed 2,516/17 Windows tests at 85.15% branch-aware coverage and independent privacy QA. The exact C06 source/prompt, Qwen/SDXL artifacts and SDXL route were preflighted. The current prompt says to copy excerpt and offsets but does not explicitly specify paired/null semantics, and the repair prompt includes prior output without a specific error hint.
- **Scope and affected files:** `src/image_correction/requirement_planner.py` prompt renderer and version, focused prompt/provider/requirement-planner tests, this task, notes/N021/index and status/plan. No schema/model/provider/ledger/config/resource/editor code change. PM owns a later single full-flow rerun after QA/gates.
- **Expected output:** Revised, versioned system/repair instructions that make the pair rule explicit without exposing raw exception text; deterministic prompt hashes change; exact source and original-prompt authority remain. A failing plan still stops before editor.
- **Acceptance criteria:** Tests prove normal and repair instruction text, pair-or-both-null rule, zero-based/exclusive offsets, exact excerpt/source binding, no instruction injection from previous output, correct revision/hash change, no response normalization or validator weakening, and Qwen-first one-repair/cloud-denial behavior. Focused/static/full Windows gates and independent review precede live use. Do not claim prompt correctness from tests alone.
- **Constraints and security cautions:** Project `.venv` and local cache/temp. No Gemini/model/secret call in implementation. Do not hardcode C06 excerpt, image, offsets or expected answer. No raw failed response persistence. Do not make ambiguous excerpts pass via guessed offsets.
- **What must not be repeated:** No silent one-sided-offset coercion, source-pixel patch, manual-plan shortcut, extra Qwen repair, paid fallback or E2E success claim before an actual candidate/review.

### Configuration impact

No user-controlled operational value changes. The prompt revision and source-span grammar are protocol-bound internal contract text in `requirement_planner.py`, not model/provider/resource/timeout choices. Existing `requirement_planner.max_response_bytes`, `vision.max_output_tokens`, endpoint, concurrency and deadlines in `config.py` and R1/dev profiles remain unchanged and covered by existing non-default/failure tests. If implementation needs a new tuning control, amend this brief and example profile before code editing.

## Implementation plan

1. Confirm `RequirementDraft` pair and `_validated_provider_span` exact-match/unique-inference semantics; keep validators untouched.
2. Change only the versioned prompt: provide precise pair/null, zero-based/end-exclusive and unique-excerpt rules. On repair, explicitly instruct correction of the prior schema-invalid output without treating it as instructions; no dynamic raw error message.
3. Add prompt-hash/revision and normal/repair/invalid-input tests; run focused/static/full gates. Independent QA checks no prompt injection, accidental semantic authority expansion or hidden source normalization.
4. PM performs one new labelled C06 **full correction-service** rerun with request cloud denied. Continue to SDXL only if Qwen plan, review bundle and authorization pass; otherwise report safe stop and new fixed codes.

## Completion report

- **Work completed:** Revised the generic planner prompt to V03 with explicit paired/null, zero-based/end-exclusive source offsets and a repair instruction that treats prior output as untrusted. Added normal/repair/hash tests. Independent QA added unique/null and ambiguous/null regressions and found no scoped P0–P2. PM ran a new labelled C06 request through the real full correction service with Qwen first and cloud denied.
- **Result and evidence:** Final stable-tree Windows suite passed 2,519/17 expected skips at 85.18% branch-aware coverage; full Ruff/format/Flake8/strict mypy/pip/diff checks passed. The live job ended `needs_review/planning_requires_review` without review bundle, SAM/editor call or candidate. Qwen normal returned `response_failure` with a response hash; its one reevaluation returned `schema_failure`/`payload_validation` at `unresolved_reasons.item` with fixed code `field_invalid`. No `source_offset_pair` code appeared in this run, but that does not prove all source offsets were valid because the first response did not reach payload validation. Gemini planner 9/9 and image-edit 4/5 stayed unchanged; store/ledger integrity `ok`, candidate count zero, ports/process/GPU idle after shutdown.
- **Important changes and reasons:** No validator, response schema, provider, resource setting, ledger or route changed. The version bump invalidates old prompt hashes rather than reusing stale approvals. V03 wording targeted an observed error, but its live benefit is unproven and no full E2E passed.
- **Problems, risks and remaining work:** The first response-failure subcode was not retained in safe attempt evidence; the second attempt's `unresolved_reasons.item` fixed code groups multiple possible type/format failures. Further blind prompt changes are not justified. Investigate bounded fixed provider-failure taxonomy and exact field error type offline before another local run. Ubuntu CI on the uncommitted tree remains not_run.

### Configuration audit

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Non-default override or failure test | Retained-literal class |
|---|---|---|---|---|---|
| Prompt revision and source-span instructions | `requirement_planner.PLANNER_PROMPT_REVISION` and renderer | Strict existing payload/span validator; prompt-hash binding | No new setting; existing R1/dev profiles | Normal/repair prompt tests and unchanged invalid-span rejection | Protocol-bound |
| Existing model/response/deadline/concurrency controls | `vision.*`, `requirement_planner.*` | Existing strict config | Existing R1/dev profiles | Existing non-default override/failure tests | Configurable, unchanged |

## Handoff

- **Current status:** V03 implementation/QA/full Windows and one live full-service trial complete as negative planning evidence; Sprint 5/6 remain `TESTING`.
- **What was already done:** V03 prompt passed tests/QA, then actual Qwen normal returned `response_failure` and reevaluation returned invalid `unresolved_reasons.item`; no candidate/cloud call and all resources released.
- **What the next agent must do:** Diagnose fixed subcodes for the response failure and field validation without raw retention; propose a distinct evidence-backed repair or approved higher-quantization comparison before another full-flow attempt.
- **What must not be repeated:** No offset coercion, manual plan, Gemini call or image-quality claim from a planner stop.
