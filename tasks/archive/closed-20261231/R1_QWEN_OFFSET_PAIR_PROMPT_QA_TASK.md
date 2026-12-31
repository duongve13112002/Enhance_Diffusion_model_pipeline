> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R1 Qwen source-offset prompt independent QA

## Task brief

- **Task name:** R1-QWEN-OFFSET-PAIR-PROMPT-QA.
- **Responsible role:** Independent QA, GPT-6 Luna (`gpt-6-luna`).
- **Task difficulty and assigned model:** Medium bounded prompt/contract review.
- **Reasoning effort and reason:** Medium; verify that a short wording change addresses the observed error without changing authority or bypassing provenance.
- **Objective:** Review the V03 planner prompt's pair/null and repair guidance against strict span validation and the full Qwen-first scope; decide GO/NO-GO for one PM-owned full correction-service C06 rerun after full gates.
- **Current status:** PM changed only the versioned prompt renderer and focused tests; 99 focused tests and touched Ruff/format/mypy pass. No model/cloud call was made after the prompt change.
- **What was already done:** Real C06 full-service attempt gave normal+repair `source_offset_pair`, no bundle/candidate/editor, ledger unchanged and resources released. User rejected manual-plan shortcut.
- **Scope and affected files:** Read-only review of `requirement_planner.py`, relevant tests, `requirement_ledger.py` source-span validator, task/plan. Add test-only regression if needed; do not edit runtime code or run model/cloud.
- **Expected output:** Source-backed findings or no scoped P0–P2, focused test evidence, GO/NO-GO, configuration-audit assessment and four-part handoff.
- **Acceptance criteria:** Normal and repair prompts agree with actual end-exclusive slicing, both-null unique-excerpt path and ambiguous-excerpt fail-closed behavior; prior output remains untrusted JSON data; no C06-specific answer, hidden default, raw exception text or semantic-coverage weakening; prompt revision/hash changes; one repair/no Gemini without consent remain.
- **Constraints and security cautions:** Project `.venv` and local test temp; no secret, raw private response, network/model call or artifact download. Scope independent QA to changed prompt path, not unrelated dirty worktree.
- **What must not be repeated:** No synthetic plan, manual-plan shortcut, paid fallback or claim that wording alone proves a live edit.

### Configuration impact

None: read-only QA; check PM's protocol-bound prompt revision and unchanged validated operational settings. A newly required setting is a blocker requiring a separate configuration impact/profile/override test.

## Completion report

- **Work completed:** Reviewed the V03 prompt wording, strict provider-span validator, repair serialization, revision/hash binding and focused tests. Added only two test regressions for both-null unique-excerpt acceptance and ambiguous-excerpt fail-closed behavior; no runtime code was edited.
- **Result and evidence:** `RequirementDraft.validate_offsets` rejects one-sided and empty/reversed offset pairs; `_validated_provider_span` checks exact Python slicing for explicit spans and permits both-null offsets only when the excerpt occurs exactly once. An ambiguous both-null span raises before a durable ledger can be created, so planning remains `NEEDS_REVIEW` with `DOMAIN_FAILURE` after normal plus one reevaluation. The new tests exercise a unique `fox` span with null offsets (accepted) and a repeated `fox` excerpt with both offsets null (rejected). Targeted project-venv command `python -m pytest -q -p no:cacheprovider tests/unit/test_planner_schema_diagnostics.py tests/unit/test_requirement_planner.py tests/unit/test_requirement_ledger.py` passed **75 tests**; targeted Ruff check and format passed.
- **Important changes and reasons:** The generic V03 instructions accurately specify zero-based character offsets, exclusive end slicing, paired offsets, unique-excerpt null handling, and fail-closed uncertainty. Repair identifies prior output as untrusted data and requires a newly validated output. Prompt revision is `REQUIREMENT_LEDGER_V03`; the digest binds revision, system text and serialized user payload, and tests verify repair-vs-normal hash change. Prompt schemas, semantic coverage, route authority, cloud policy and retry limit were not changed by V03. No C06-specific phrase or answer was introduced.
- **Problems, risks and remaining work:** No scoped P0–P2 found. The exact C06 response was not inspected; synthetic tests cannot predict whether the wording will fix the live model behavior or produce an accepted edit. PM reports the full Windows stable-tree gate green at 2,517 passed/17 skipped/85.16% with full static checks; that aggregate was not independently rerun in this slice. Live Qwen and Ubuntu CI were not run here.
- **Decision:** **GO** for one PM-owned full-service Qwen-first C06 rerun after the reported full gates, under the user's existing test authorization and after active-profile/resource checks. No prior C06 plan authorization exists; it must be created from a new valid Qwen-origin review bundle before any editor call. If Qwen cannot produce that plan, stop for review. No manual-plan shortcut or Gemini/cloud fallback is authorized by this QA.

### Configuration audit

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Non-default override or failure test | Retained-literal class |
|---|---|---|---|---|---|
| No QA-owned runtime value changed | N/A | Read-only QA plus test-only regressions | Existing R1 profile | Not applicable | N/A; no QA-owned runtime literal |
| Planner prompt revision V03 and content hash | `PLANNER_PROMPT_REVISION` and `RenderedPlannerPrompt.sha256` in `src/image_correction/requirement_planner.py` | Digest binds revision, rendered system instructions and serialized user payload | Existing R1 profiles; no new profile field | `test_prompt_serializes_injection_and_enhanced_text_as_non_authoritative_data` and repair prompt hash/revision assertions | Protocol-bound |
| Exact source span acceptance and paired-null fallback | Existing provider payload validation in `RequirementDraft.validate_offsets` and `_validated_provider_span`; no configuration knob | Strict nonnegative integer pair; explicit spans must slice exact excerpt; both-null spans require one exact occurrence | Existing planner profiles | New `test_null_source_offsets_accept_only_a_unique_exact_excerpt` and `test_null_source_offsets_with_an_ambiguous_excerpt_fail_closed`; existing one-sided/order error-code tests | Safety/provenance-bound; no setting changed |

No new user-controlled model/provider/path/device/resource/concurrency/quality/timeout/lifecycle setting was introduced. V03 is a protocol revision, not an operational default; no non-default configuration override applies.

## Handoff

- **Current status:** Scoped prompt/validator QA passes; GO for one full-service Qwen-first C06 rerun after PM's reported full gates.
- **What was already done:** Verified V03 wording, untrusted previous-output framing, generic revision/hash binding, exact-span and ambiguous-null behavior. Added two synthetic test-only regressions; focused suite passed 75 and targeted Ruff passed.
- **What the next agent must do:** PM may run one full Qwen-first C06 service flow under the existing user authorization after confirming the active profile and resources. Preserve a safe review stop if planning remains invalid; report live result and teardown separately from this CPU evidence.
- **What must not be repeated:** Do not inspect private response/source artifacts or secrets, run a standalone planner-only probe, invent a manual plan, or use Gemini/cloud fallback.
