> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R1 Qwen Inference Configuration Independent QA

## Task brief

- **Task name:** Independent QA of profile-level Qwen VLM inference controls.
- **Responsible role:** Independent QA, assigned after implementation handoff.
- **Task difficulty and assigned model:** Medium, GPT-6 Luna.
- **Reasoning effort and reason:** High for this focused review because silent external-setting ignores, context overcommit and misleading thinking claims are release risks.
- **Objective:** Decide whether the new profile-level settings are validated, forwarded and truthfully qualified across managed and external Qwen paths.
- **Current status:** Sprint 5/6 `TESTING`; runtime implementation is in progress and must be stable before this QA begins.
- **What was already done:** PM found hardcoded thinking/reasoning/temperature; exact C06 Qwen-only run truncated at 4,096 output tokens. N024 records pinned llama.cpp source, local GGUF template and SDK evidence. Sol is implementing profile-level controls under `R1_QWEN_INFERENCE_CONFIG_AUDIT_TASK.md` without live inference.
- **Scope and affected files:** Read-only review of final Sol diff, profiles, focused tests, docs and configuration audit; run selected project-local CPU tests if needed. Do not modify runtime code in this QA task.
- **Expected output:** P0-P2 findings with exact file/line/test evidence or explicit no scoped findings; distinction between proven wire behavior, unqualified model quality and unrun GPU/external endpoints.
- **Acceptance criteria:** Verify non-default override and invalid-value tests for every field; sync and async request wires; server startup flags; external null/unqualified state and rejection of unsupported controls; managed output/context admission; old R1 behavior preserved explicitly; no secret access/model/GPU/cloud call; Windows/Linux-neutral shared code and no resource leaks.
- **Constraints and security cautions:** Never open `.secrets`, raw private Qwen response or other user's files; do not invoke paid provider/model/download; tests use only project `.venv` and project-local cache/temp; do not change Gemini budget accounting.
- **What must not be repeated:** Do not rerun C06 or trust a passing unit test as proof of thinking quality or full E2E editing.

### Configuration impact

None: independent read-only QA changes no runtime setting. Audit the developer's affected `VisionSettings`, `QwenClientConfig`, `QwenServerConfig` and example profiles row by row; missing validation, ignored value, hidden default or missing override/failure test is a finding, not a follow-up suggestion.

## Completion report

Pending independent QA.

### Configuration audit

QA must verify and cite the developer's row-by-row table; QA itself adds no operational value.

## Handoff

- **Current status:** Awaiting final Sol implementation and tests.
- **What was already done:** Read-only pinned-source audit and implementation brief exist.
- **What the next agent must do:** Independently inspect implementation, test exact setting propagation/failures and report prioritized findings.
- **What must not be repeated:** No provider/model/GPU calls or E2E success claim.
