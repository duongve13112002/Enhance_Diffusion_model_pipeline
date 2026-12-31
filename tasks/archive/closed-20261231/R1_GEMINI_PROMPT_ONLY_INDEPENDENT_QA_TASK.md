> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R1 Gemini prompt-only full planner mode independent QA

## Task brief

- **Task name:** R1-GEMINI-PROMPT-ONLY-INDEPENDENT-QA.
- **Responsible role:** Independent QA, separate from the implementing AI Engineer.
- **Task difficulty and assigned model:** Medium bounded integration/security review; GPT-6 Luna.
- **Reasoning effort and reason:** High because the final authorized paid planner call must not bypass local schema, source or ledger gates.
- **Objective:** Review the explicit prompt-only Gemini fallback mode and decide whether it is safe for one full Qwen-first C06 service run.
- **Current status:** Sprint 5/6 `TESTING`; slot-ten image+text succeeded, real planner ledger 10/11 and image-edit 4/5. The implementing Sol agent is adding the mode offline.
- **What was already done:** Official/installed SDK research, slot-ten live proof, scoped implementation task and budget/probe QA are recorded. No full plan or editor candidate exists.
- **Scope and affected files:** Read-only diff review of `config.py`, `requirement_runtime.py`, `gemini_flash_lite_planner.py`, all planner profiles, related tests and [implementation task](R1_GEMINI_PROMPT_ONLY_FULL_REQUEST_TASK.md). Run test-owned focused/static checks. Do not modify runtime or call provider; report P0–P2 findings for owner correction.
- **Expected output:** Pass/fail decision with exact evidence, configuration-audit assessment, error-path/privacy/concurrency findings and four-part handoff.
- **Acceptance criteria:** Only R1 checked-in profile selects prompt-only; all profiles explicitly declare valid mode; full system/user text and exact image remain on wire; response MIME/schema absent; old mode still works; local strict Pydantic, provenance and semantic coverage gates remain unchanged; invalid JSON/payload and HTTP errors stop before editor; Qwen normal/one repair ordering, cloud consent, one physical fallback attempt and ledger remain intact. Verify tests and static gates, not live outcome.
- **Constraints and security cautions:** No `.secrets/` access, real ledger write, Gemini API call, model/GPU, commit or push. Do not turn an offline pass into a full E2E claim.
- **What must not be repeated:** No slot-ten replay, manual plan, schema-validation weakening or inferred HTTP 400 root cause.

### Configuration impact

None: QA is read-only. Audit developer's changed `requirement_planner.gemini_fallback.response_format_mode` and profile source of truth, including non-default/failure tests; do not add a hidden override in review.

## Completion report

- **Work completed:** Independently reviewed the prompt-only configuration, runtime forwarding, pinned `google-genai` request construction, local planner validation, fallback admission, and tests. No runtime code or credentials were changed/read.
- **Result and evidence:** Scoped offline QA passes with no P0–P2 findings. `.venv/Scripts/python.exe -m pytest -q --basetemp=.tmp/pytest-qa-prompt-only tests/unit/test_gemini_flash_lite_planner.py tests/unit/test_config.py tests/unit/test_requirement_runtime.py` passed **211 tests**. Environment confirmed `.venv` and `google-genai==2.23.0`. The mock SDK wire test asserts exact full system instruction, full user text, exact ordered source image bytes/MIME, omission of response MIME/schema in `prompt_only`, one physical request, and no hidden candidate count. All ten checked-in planner profiles explicitly declare a mode; only the R1 Gemini planner profile selects `prompt_only`. Invalid output remains subject to strict `RequirementPlannerPayload` parsing and mandatory source-coverage checks; the service calls Qwen normal then at most one repair/re-evaluation before an eligible fallback, which still requires explicit cloud consent and fallback enablement. The test-owned ledger records one fallback call. No live provider, real ledger, secret, server, or GPU was accessed.
- **Important changes and reasons:** The explicit R1 mode only changes provider-side output formatting. The full prompt and image remain in the request, while the same local validation/review behavior remains authoritative. The existing temperature setting was audited in the earlier `R1_GEMINI3_PLANNER_REQUEST_COMPAT_TASK.md` slice and is forwarded unchanged by this mode.
- **Problems, risks and remaining work:** Offline SDK transport tests do not establish that the live full request is accepted or that it produces a complete plan, edit candidate, or quality pass. PM must still run the full independent release gates and read-only real-ledger preflight before the single authorized full Qwen-first C06 call. Do not infer an end-to-end pass from this QA.

### Configuration audit

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Non-default override or failure test | Retained-literal class |
|---|---|---|---|---|---|
| `response_format_mode` and derived provider wire | `requirement_planner.gemini_fallback.response_format_mode` in `GeminiPlannerFallbackSettings`, forwarded to `GeminiFlashLitePlannerSettings` | Strict literal; missing/invalid values fail profile validation | Ten planner profiles explicitly declare a mode; only `configs/r1-gemini-planner-e2e.example.yaml` selects `prompt_only` | 211 focused tests passed; includes missing/invalid config, runtime forwarding, both wire modes, exact prompt/image transport, local review gate, and bounded-call checks | Configurable mode; MIME/schema fields and SDK serialization are protocol-bound |

## Handoff

- **Current status:** Independent prompt-only QA passed offline with no P0–P2 findings; Sprint 5/6 remain `TESTING` pending PM's full gates and live Qwen-first job.
- **What was already done:** Reviewed the required mode/profile/runtime/provider path and local fail-closed behavior; ran 211 focused no-network tests with isolated project-local basetemp. Slot-ten was not replayed.
- **What the next agent must do:** PM completes full Windows/Ubuntu gates as applicable, checks the real ledger read-only at planner 10/11 and image-edit 4/5, then decides whether to run the one authorized full Qwen-first C06 job. Report its actual outcome separately.
- **What must not be repeated:** Do not repeat slot-ten, call Gemini during offline QA, inspect secrets, write/reset the real ledger, manually author a plan, or claim live planner/full E2E success from mock evidence.
