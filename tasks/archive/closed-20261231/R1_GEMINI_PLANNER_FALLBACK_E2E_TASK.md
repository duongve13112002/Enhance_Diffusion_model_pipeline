> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R1 bounded Flash-Lite planner fallback for a new real case

## Task brief

- **Task name:** R1-GEMINI-PLANNER-FALLBACK-E2E.
- **Responsible role:** PM; independent QA reviews result and paid-call ledger.
- **Task difficulty and assigned model:** Bounded configuration and supervised live evaluation; PM direct.
- **Reasoning effort and reason:** High; one paid logical call and image transfer require exact authorization/accounting and no hidden retry.
- **Objective:** After the local Qwen3.5-2B planner failed complete coverage twice on a new matched prompt/image case, enable at most one user-authorized Gemini 3.1 Flash-Lite **planner** fallback for a fresh job. Do not call Gemini image editing.
- **Current status:** `TESTING`, first supervised fallback case completed as a safe planning stop; subsequent separately labelled diagnostic and compatibility cases are tracked in their own tasks. Cumulative planner allowance is now exhausted.
- **What was already done:** The same real cumulative ledger was backed up and migrated v1→v3 with planner 3 used/6 allowed and image 4 used/5 allowed. Two prior local-only matched prompt/image jobs stopped `needs_review` with no candidate; the second no longer has the parser defect but Qwen still failed complete coverage after its bounded repair. Qwen workers and correction service stopped, GPU and port returned to baseline.
- **Scope and affected files:** New explicit profile derived mechanically from `configs/r1-white-mug-e2e.example.yaml`; a fresh test-owned request metadata file under ignored `runs/`; this task and project status/notes. No runtime source/endpoint/model selection change and no cloud editor route.
- **Expected output:** Validated profile and request policy allowing cloud planning only for this test-owned image, unchanged shared ledger identity and five-image cap, one-physical-attempt/no-ambiguous-retry policy, real Qwen-first trigger evidence and a sanitized post-call outcome/ledger comparison.
- **Acceptance criteria:** Before sending, read-only verify ledger integrity and exact role counts/sequences, credential path existence without reading contents, exact profile/service routing, zero editor cloud routes, one per-job planner logical call and one safe transport attempt. Afterward, report charged planner count even on failure/ambiguity, retained Qwen evidence, raw plan/verification state and complete worker/server teardown. Do not retry a failed/ambiguous paid call automatically.
- **Constraints and security cautions:** User authorized three additional cumulative planner logical calls, not three image calls. Only project Python may load `.secrets/gemini.api-key` at runtime; agent/shell may check path existence but never open/display/hash it. Keep all request/source/artifacts project-local; sending this test-owned source to the configured Gemini planner is the only approved cloud action. No source-pixel patch, threshold reduction or fabricated plan.
- **What must not be repeated:** Do not reuse prior failed job IDs or logical call IDs; do not reset/move the ledger, enable Gemini image editing, charge more than one planner logical call for this case or infer success from HTTP 202.

### Configuration impact

Schema source is `src/image_correction/config.py`; profile source is the new explicit YAML. Change `profile` to a distinct evaluation identifier; set `requirement_planner.gemini_fallback.enabled` true; set global `policy.allow_cloud` true and the request's `policy.allow_cloud` true; set the existing `model_setup.inference_local_only` declaration false so the evaluation profile does not contradict its cloud-transfer intent; reduce `correction.cloud_budget.max_safe_transport_attempts` from 3 to 1. Keep the exact configured `gemini_fallback.model`, `transport_retries: 0`, `gemini_planner_logical_call_limit: 6`, `gemini_call_ledger_path`, credential path, per-job `max_planner_logical_calls: 1`, candidate order `[sdxl]`, semantic preservation, local SDXL evidence, and every other model/resource/timeout/lifecycle value unchanged. `editor.services` contains no Gemini route, so an image-edit call is not selectable. Test invalid fallback/cloud-permission combinations and a non-default one-attempt override before any provider call. Audit the legacy `inference_local_only` setting separately before release because source inspection currently finds no consumer outside its configuration schema; this evaluation-profile value is not represented as an enforced security gate.

## Completion report

- **Work completed:** Validated the distinct evaluation profile, confirmed the same ledger/credential path and one-attempt/local-editor-only policy, then repaired and independently QA-checked the request-level cloud-consent P1 before any cloud transfer. Submitted one fresh matched source/prompt job through real correction HTTP service and Qwen-first planning.
- **Result and evidence:** HTTP 202 progressed to two local Qwen attempts and one Gemini planner fallback; job stopped `needs_review/planning_requires_review` with no bundle/SAM/editor candidate. The fallback outcome was `provider_failure`; ledger planner failed 3→4 and image stayed 4/5, with one physical attempt. Service/child processes stopped and GPU/port returned to baseline. Later separately labelled diagnostic established HTTP 400; the final compatibility attempt still received 400 after a source-backed request fix. The current cumulative ledger is planner 6/6 failed, image 4/5 completed.
- **Important changes and reasons:** Request-level cloud consent was made an enforced bound rather than inferred from profile consent. No Gemini image editor route was enabled. Candidate count removal and nullable temperature are separately audited in `R1_GEMINI3_PLANNER_REQUEST_COMPAT_TASK.md`; this task did not claim they resolved the 400.
- **Problems, risks and remaining work:** No paid planner slots remain; exact server 400 detail is unknown because raw API error bodies were intentionally not retained. `model_setup.inference_local_only` is a legacy ignored-setting audit issue; this cloud profile sets it false and actual request/deployment cloud policy is enforced. Full edit E2E and Gemini provider compatibility remain open.

### Configuration audit

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Non-default override or failure test | Retained-literal class |
|---|---|---|---|---|---|
| Distinct evaluation profile | `profile` | Required RegistryId | New fallback profile | `doctor`, request profile match failure | Configurable |
| Enable Flash-Lite only after Qwen failure | `requirement_planner.gemini_fallback.enabled` | Strict bool; Qwen-first provider trigger | New profile true, local-only profile false | Non-default true load and false no-provider-call evidence | Configurable |
| Cloud transfer consent | `policy.allow_cloud`, per-request `policy.allow_cloud` | Strict bool plus correction authorization | New profile/request true | False request or profile rejects cloud fallback | Configurable/user policy |
| Legacy local-only declaration | `model_setup.inference_local_only` | Strict bool; not relied on as an enforcement gate pending separate audit | New evaluation profile false | Non-default false loads; unresolved ignored-setting defect recorded for release | Configurable; unresolved defect |
| One physical attempt | `correction.cloud_budget.max_safe_transport_attempts`, `gemini_fallback.transport_retries`, `retry_ambiguous_outcomes` | Strict bounded counts; one/zero/false | New profile 1/0/false | Non-default one attempt load and invalid retry combination rejection | Configurable/safety-bound |
| Cumulative paid budget and identity | `gemini_planner_logical_call_limit`, `gemini_call_ledger_path`, `editor.gemini.max_calls_per_run` | Same immutable project-local DB; planner 6, image 5, per-job 1 | New profile inherits same paths/limits | Read-only pre/post aggregate and prior migration tests | Configurable/approved safety maximum |
| Local editor only | `correction.candidate_policy.ordered_service_ids`, `editor.services` | Explicit validated route list | New profile `[sdxl]` | No Gemini route in profile; unsupported route fails | Configurable |

## Handoff

- **Current status:** First fallback case safely stopped, and later supervised cases exhausted the cumulative six planner slots without an editor candidate.
- **What was already done:** Config/consent/ledger verification, real Qwen-first and one fallback per case, redacted HTTP-400 evidence, process/GPU teardown.
- **What the next agent must do:** Continue offline API-400 diagnosis and genuine prompt-matched edit-case preparation; ask the user before any increased paid planner budget.
- **What must not be repeated:** No C06 replay, image-edit spend, ledger reset, hidden physical retry or full-E2E success claim.
