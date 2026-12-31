> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R1 Gemini 3.1 Flash-Lite request compatibility

## Task brief

- **Task name:** R1-GEMINI3-PLANNER-REQUEST-COMPAT.
- **Responsible role:** PM direct bounded protocol/config fix with independent QA.
- **Task difficulty and assigned model:** Medium; source-backed, one provider/config path and tests.
- **Reasoning effort and reason:** High; two user-authorized planner slots are already consumed with HTTP 400 and only one remains. Do not spend it on an unreviewed assumption.
- **Objective:** Remove Gemini 3-incompatible `candidate_count` and stop hardcoding planner sampling temperature 0.0; validate an explicit optional temperature setting that defaults at the API/model level when null.
- **Current status:** `READY TO RELEASE` for deterministic/local code gates; source, focused tests, full Windows suite and independent scoped QA pass. No third paid call occurred in this implementation task; live provider qualification is separate.
- **What was already done:** Two new Qwen-first jobs reached exactly one Gemini planner fallback each and both ended HTTP 400; shared ledger planner 5 failed/6 allowed, image 4 completed/5 allowed. Key/model metadata GET succeeded; pinned SDK's local schema conversion succeeded. Installed source currently sends `candidate_count=1` and `temperature=0.0`. [Google's Gemini 3 guidance](https://ai.google.dev/gemini-api/docs/latest-model) says `candidate_count` is unsupported for Gemini 3 and later; [Gemini 3 guide](https://ai.google.dev/gemini-api/docs/gemini-3) recommends the model-default temperature 1.0 over explicitly low values. This is a likely request defect, not retrospective proof of the exact server rejection message.
- **Scope and affected files:** `config.py`, `requirement_runtime.py`, `gemini_flash_lite_planner.py`, all active requirement-planner YAML examples, focused config/provider tests, docs/notes/status. The overlapping shared diff also contains separately scoped, earlier ledger-ceiling and request-consent tasks; this compatibility slice does not change their behavior. No model/endpoint, credential, ledger, retries, cloud-policy, editor route or image-call change in this slice.
- **Expected output:** SDK multipart generation request omits `candidateCount` for this pinned Gemini 3.1 model; `sampling_temperature` is explicit in validated config (`null` = omit API field/model default; finite in-range override forwarded); tests inspect real SDK serialized request with dummy key and mock transport.
- **Acceptance criteria:** Official-source finding documented; all profiles declare setting; invalid/bool/out-of-range values reject; null and nondefault override tests pass, including wire omission/forwarding; focused suite + Ruff/Flake8/mypy pass; independent QA verifies no silent fallback or spend. No live provider call in this task.
- **Constraints and security cautions:** Do not read `.secrets/` contents or log raw API errors. Project-local tests only. The final planner slot may be used only as a separately labelled, supervised E2E test after QA, not an automatic retry.
- **What must not be repeated:** Do not claim HTTP 400's exact text, change model identity, alter existing ledger rows, or relax response validation.

### Configuration impact

Add required `requirement_planner.gemini_fallback.sampling_temperature: float|null` to `src/image_correction/config.py` and every explicit planner profile in `configs/`. Validate finite 0.0–2.0; null deliberately omits the SDK temperature field, invoking the documented model default. Pass exactly through `requirement_runtime.py` to the provider's internal settings; no hardcoded sampling field remains. Model/provider, endpoints, credential, device, RAM/VRAM, worker/concurrency, image budgets, timeout/retry, ledger and lifecycle values remain unchanged. Removing `candidate_count` is protocol-bound: Gemini 3.1 admits only its default single candidate.

## Completion report

- **Work completed:** Removed `candidate_count=1` from the Gemini 3.1 planner request, replaced hidden `temperature=0.0` with explicit validated `sampling_temperature`, declared `null` in all ten active planner YAML profiles, passed it through runtime, updated N010/index and example documentation.
- **Result and evidence:** 153 focused config/provider/runtime tests pass. The pinned real Google SDK under `httpx.MockTransport` serializes neither `candidateCount` nor `temperature` at null and forwards 0.8 exactly. PM's full Windows suite passed 2,443 tests/17 skips at 85.14% branch-aware coverage; full Ruff check/format, Flake8, strict mypy across 113 source files, compileall, pip check, synchronized rules and diff check passed. Independent QA re-scoped against this slice found no P0–P2; its initial shared-diff scope concern corresponds to separately audited earlier ledger and consent tasks, not new compatibility behavior. No paid provider call in this task.
- **Important changes and reasons:** Official Google Gemini 3 migration guidance marks `candidate_count` unsupported; its Gemini 3 guide recommends model-default temperature. The previous pair of HTTP 400 results are consistent with request incompatibility, but exact historic response text was not retained, so causality remains a hypothesis until live rerun.
- **Problems, risks and remaining work:** The separately supervised final authorized planner evaluation ran and still received HTTP 400; this code correction is source-backed but insufficient for live compatibility. The exact prior/current server error bodies were not retained. All six authorized planner calls are now used, so no further generation probe is allowed without user approval. Ubuntu CI has not run for this uncommitted slice. Editor, image quality and full E2E are unproven. `model_setup.inference_local_only` remains an older ignored-setting audit issue outside this narrow change; the cloud evaluation profile explicitly sets it false and request/deployment `policy.allow_cloud` are the enforced gates.

### Configuration audit

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Non-default override or failure test | Retained-literal class |
|---|---|---|---|---|---|
| Planner sampling temperature | `requirement_planner.gemini_fallback.sampling_temperature` | Required finite float or null; 0–2; pass-through | All planner profiles `null` | Nondefault 0.8 wire test; bool, negative, >2 and missing failures | Configurable |
| Candidate count | Omitted from Gemini 3.1 request | SDK real-wire test confirms no `candidateCount` | N/A | Mock-transport body assertion | Protocol-bound Gemini 3 capability |
| Remaining provider/budget/resource settings | Existing validated config unchanged | Existing validators and admission | Active profiles | Existing tests; final diff audit | Configurable, unchanged |

## Handoff

- **Current status:** Compatibility fix and scoped review complete; one final authorized planner slot remains, withheld pending integrated regression and supervised evaluation.
- **What was already done:** Two 400s, secure status logging, official model/protocol research; no raw rejection body retained.
- **What the next agent must do:** PM runs aggregate tests/static checks and one final labelled Qwen-first live case if preflight remains valid, then records actual ledger/outcome and teardown.
- **What must not be repeated:** No blind paid retry, no secret/output logging, no full-flow success claim.
