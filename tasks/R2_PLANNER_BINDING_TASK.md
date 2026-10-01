# R2 planner binding contract extension (N044, decision 106.3)

## Task brief

- **Task name:** R2 planner binding contract extension.
- **Responsible role:** AI Engineer / Developer.
- **Task difficulty and assigned model:** Moderately hard and high risk, because it breaks a wire contract and changes evidence-hashed planner sources.
  - **Implementer:** Codex GPT-6.1 Sol (`gpt-6.1-sol`), tier 2, attempt 1, launched through the Codex CLI 0.159.3.
  - **Second tier-2 model:** Claude Sonnet 5.5 (`sonnet-implementer-high`), if Sol uses its two attempts.
  - **Review:** a fresh Sol 6.1 plus Opus 5.5 (`opus-qa-high`).
- **Reasoning effort and reason:** high. A wrong binding silently changes which edits are planned and permitted, and the planner output feeds edit permissions.
- **Preloaded skills:** `config-audit` and `handoff-report`. Read `.claude/skills/*/SKILL.md` yourself.
- **Objective:** let the first planner (Qwen3.5-2B) express explicit attribute/count/relation-to-entity bindings on the planner wire, and carry them through the requirement ledger. A standalone exact-span attribute must then be able to carry a verified entity binding.
  - Span-containment inference stays as a cross-check, not the only source of binding.
  - Qwen3.5-2B stays the first planner. No planner-quality or score gain is promised or claimed.
- **Current status:** PLANNING. User decision 106.3 approved the contract extension. N044 records the limitation:
  - the planner wire accepts only `segment`, `kind` and `excerpt`, with no `depends_on`;
  - `requirement_ledger._ledger` infers a dependency only when the dependent item contains the entity's span in the same segment;
  - the WP13 scorer therefore labels a standalone attribute's binding `unscorable`, which is correct under decision 86.
- **What was already done:**
  - WP13 phases A-C: the planner candidates V09/C/X/D, scorer and fixtures in `scripts/wp13_planner_score.py`, `tests/fixtures/planner_*_wp13.json` and `tasks/R2_WP13_PLANNER_TASK.md`.
  - The N044 diagnosis.
  - V09 remains the active planner.
- **Scope and affected files.** Inspect first and report the actual set:
  - `src/image_correction/requirement_planner.py`, `requirement_ledger.py`, `qwen_client.py` (planner wire and schema), `planner_schema_diagnostics.py`, `requirement_reconciliation.py`, `audit_plan.py`, `correction_gate.py`, `observation_audit.py`, `vlm_diagnostic.py`, `sprint4_evaluation.py`, `gemini_flash_lite_planner.py`, and every other `depends_on` consumer;
  - the planner prompt under `prompts/` and the wire contract under `contracts/`;
  - `scripts/wp13_planner_score.py` and its tests;
  - `docs/` and `docs/note/`.
- **Expected output:**
  1. A versioned planner wire extension. An item may name the entity item it binds to, by a stable item reference within the same reply.
     - The ledger validates each binding: the target exists, the target kind is an entity, there are no cycles and no self-reference, the binding is in the same segment or has an explicit cross-segment rule, and the dependent kind is compatible.
     - An invalid binding is a precise schema/ledger refusal, never silently dropped or reattached.
  2. Span inference runs as a cross-check:
     - agreement is recorded;
     - a conflict between an explicit binding and span containment is surfaced with a precise reason, using conservative fail-closed handling;
     - an item with no explicit binding keeps today's inference.
  3. The prompt asks for the binding field, with neutral multilingual examples. Exact excerpts and multilingual copying are preserved.
  4. The WP13 scorer can score an explicit binding against gold. A binding the wire still cannot express stays `unscorable`, never counted as missing (decision 86).
  5. Backward compatibility:
     - Older recorded replies and fixtures without the field still parse with today's semantics.
     - New replies are labelled with the new wire version.
     - Historical evidence is not rebound.
  6. Tests:
     - schema and ledger unit tests for every validation rule;
     - an oracle test showing that a standalone attribute with an explicit binding becomes bound and scorable;
     - a cross-check conflict test;
     - backward-compatibility tests on existing fixtures;
     - mutation tests on each new guard.
  7. A stale-evidence inventory: which evidence hash scopes, for example WP10 VLM requalification and the Sprint 4 evaluation, include the changed files. That evidence becomes stale and is requalified in P5; it is not rebound now.
- **Acceptance criteria:**
  - every expected output above is present, with tracked tests;
  - the focused suites, ruff check and format, and `mypy --platform win32` on `src` pass;
  - mutants against the new guards are killed;
  - the Configuration audit is complete;
  - fresh reviews return READY.

  No GPU or live Qwen run is part of this task. Live planner behaviour is measured later, in P5 (WP10).
- **Constraints and security cautions:**
  - English repository content.
  - Do not change the planner model, provider, endpoint or any profile default except a new explicit, validated wire-version setting, if one is genuinely needed.
  - Do not weaken exact-span, multilingual or segment-atomicity checks.
  - Do not expand edit permissions.
  - No downloads, installs, GPU, provider or network calls.
  - Never open or list `.secrets`; never run a broad `git status`.
  - No commit, push, stash or merge.
- **What must not be repeated:**
  - prompt-only fixes (N044 shows a prompt cannot carry a binding through the current wire);
  - claiming a score gain;
  - rebinding historical evidence;
  - running the full suite in the worktree (the canonical PM run is the acceptance gate after integration).

### Configuration impact

- **Planner model, provider, endpoint, timeouts, token limits, sampling and GPU/resource settings:** none change. The binding field is a wire/schema change (protocol-bound), not an operator setting.
- **Planner wire version:**
  - If a configurable selection between the old and new wire versions is genuinely needed, for example for replay of recorded evidence, it must be an explicit validated field.
  - It must appear in every planner profile and example under `configs/`.
  - It needs a non-default override test.
  - Otherwise, write `None`, give the concrete reason, and classify the version marker as protocol-bound.
- **Token-budget impact:** the prompt and the reply grow. Check the configured planner token limits (`configs/*.yaml` planner sections and their schema in `config.py`) against the new prompt, using the existing prompt-length preflight tests. Report the numbers. Change no limit silently.

## Completion report

To be written by the implementer.

### Configuration audit

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Non-default override or failure test | Retained-literal class |
|---|---|---|---|---|---|
|  |  |  |  |  |  |

## Handoff

To be written by the implementer.
