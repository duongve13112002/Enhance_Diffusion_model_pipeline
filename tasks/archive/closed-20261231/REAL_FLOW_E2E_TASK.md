> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# Real-Image Full-Flow Qualification After R1

## Task brief

- **Task name:** E2E-01 bounded production-composition image correction matrix
- **Responsible role:** Independent QA; PM reviews raw images and naturalness
- **Task difficulty and assigned model:** Medium for the bounded test execution/report; GPT-6 Luna (`gpt-6-luna`) after R1 baseline closure. Any hard runtime defect returns to GPT-6 Sol.
- **Reasoning effort and reason:** Planned `medium` for a pre-registered execution matrix and evidence review; hard runtime diagnosis is a separate Sol task. PM confirms or revises at dispatch.
- **Objective:** Test the actual correction-service path from original prompt and generated image through Qwen-first planning, review/authorization, applicable references, SAM where needed, selected local editor, raw candidate, automated verification and human visual review. Keep mock/replay evidence separate.
- **Current status:** `PLANNING` pending R1 coverage/configuration/browser/CI closure. Sprint 5 and Sprint 6 remain `TESTING`.
- **What was already done:** C06 has one real source plus negative SDXL and Gemini raw candidates under ignored `runs/sprint5-c06-closure/`; no fully accepted real edit exists. Prior C01-C14 Qwen-first cases failed mandatory semantic coverage and stopped safely. The managed Qwen3 embedding v9 and private FLUX concurrency gates are already qualified and should not be rerun absent a changed implementation hash.
- **Scope and affected files:** Project-local ignored test images/manifests/results, bounded qualification scripts only if needed, `tests/SPRINT5_TEST_REPORT.md`, `tests/SPRINT6_TEST_REPORT.md` and PM-reviewed status/notes after results. Do not mutate source images or historical raw candidates. No production runtime edit under this brief; return a runtime defect to a separately assigned, config-audited task.
- **Expected output:** Exact case matrix and frozen input hashes; stage-by-stage provider/model identity and call accounting; raw and final image paths/hashes; automated requirements/preservation result; independent human naturalness observations; concurrent-request and resource-teardown evidence; explicit pass/fail/unsupported/review for every case.
- **Acceptance criteria:** Include an ordinary local edit and adversarial cases for count/relation/negation, wrong uniform variant, reference rights and transfer, landmark/food context, missing object or host placement, mixed aspect ratio, alpha, duplicate/conflicting reference, fine text, protected region, no-op and malformed/oversized input. Run only applicable cases through the actual installed service boundaries, not an in-process success mock. For every live result, record whether Qwen plus at most one repair covered all trusted mandatory requirements; if not, stop or use only a separately authorized fallback and preserve the failed Qwen evidence. At least one production-eligible local-editor candidate must pass both automated checks and human naturalness review to close Sprint 5; otherwise it remains `TESTING`.
- **Constraints and security cautions:** Use project `.venv`, project-root storage and explicit profile/model identities. Start one constrained-GPU workload at a time unless the service's qualified scheduler proves compatible overlap; stop every owned server/model/process after its queue drains and record board VRAM return. No secret inspection, new paid Gemini call, silent route substitution, threshold reduction or review of private images outside the approved project scope. Existing C06 planner allowance is exhausted and its final image allowance is not automatically spendable.
- **What must not be repeated:** Do not rerun accepted embedding v9 or private FLUX microbatch qualification just for a fresh report; do not call the mocked frontend Playwright flow or Luna replay a real model/service flow; do not call a Qwen-Image-2.1 private result production-eligible under unresolved licenses.

### Configuration impact

`None` for test execution against already validated, explicitly selected runtime profiles, because this task does not change production runtime behavior. The test report must record the effective profile, user-selected provider/route, resource/deadline/call limits and any non-default test overrides. Any newly discovered required operational setting or runtime fix blocks this brief and requires an amended runtime task with schema/profile, override/failure test and row-by-row audit before code changes.

## Completion report

- **Work completed:** Pending R1 closure and assignment.
- **Result and evidence:** Pending.
- **Important changes and reasons:** Pending.
- **Problems, risks and remaining work:** Qwen planner quality, editor naturalness and model licenses may keep a case in review/unsupported even when services function correctly.

### Configuration audit

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Non-default override or failure test | Retained-literal class |
|---|---|---|---|---|---|
| No runtime value changed by test-only execution | N/A | Test-only effective profile is recorded | Existing selected profile | Existing profile override tests remain authoritative | Test-only |

## Handoff

- **Current status:** Real-image full-flow acceptance is not passed.
- **What was already done:** C06 and C01-C14 negative evidence is preserved; R1 is closing deterministic release gates.
- **What the next agent must do:** After R1 baseline acceptance, freeze input/case matrix, run bounded actual service flow, retain raw evidence and return exact per-case results for PM/human review.
- **What must not be repeated:** Do not infer acceptance from HTTP success, unit tests, frontend mocks, synthetic pixel checks or a visually plausible but wrong-canvas candidate.
