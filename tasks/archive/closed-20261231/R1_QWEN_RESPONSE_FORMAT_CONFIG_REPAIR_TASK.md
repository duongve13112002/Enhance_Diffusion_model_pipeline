> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R1 Qwen response-format configuration repair

## Task brief

- **Task name:** Replace the unused structured-output capability claim with an explicit request mode.
- **Responsible role:** PM direct bounded implementation; independent QA before live use.
- **Task difficulty and assigned model:** Medium, PM direct. Independent GPT-6 Luna review is warranted for config/wire coverage.
- **Reasoning effort and reason:** Medium; the protocol path is narrow but a false capability claim is release-blocking.
- **Objective:** Make the configured Qwen response-format choice actually control sync and async OpenAI requests, with no silent fallback or claim that `strict:true` proves local semantic rules.
- **Current status:** Sprint 5/6 `TESTING`, no edited E2E. The user challenged Qwen model blame; independent wire audit found `vision.structured_output: capability_checked` only in configuration/profiles and no runtime consumer. The installed SDK sends the documented nested schema envelope, but local validators add rules absent from that schema.
- **What was already done:** [Read-only wire audit](R1_QWEN_SCHEMA_WIRE_READONLY_AUDIT.md), V05 offline QA and full Windows 2,620/17/85.19%. No V05 live request was submitted. The exact pinned Python schema converter was acquired under `.cache/research/llama-b10883/` and demonstrates that the current grammar permits empty requirements/reasons; it is research evidence, not a model run.
- **Scope and affected files:** `VisionSettings.structured_output`, `QwenClientConfig`, sync/async OpenAI transports, the structural-repair envelope schema, runtime config builder, ten Qwen example/evaluation profiles, config/client tests and relevant docs. Preserve all other model, endpoint, inference, timeout, lifecycle and permission settings.
- **Expected output:** Two explicit validated modes: `json_schema` (send the supplied schema via OpenAI `response_format`) and `json_object` (send only JSON-object constraint, always perform the same local validation). No implicit switching based on failure or provider response. Existing managed/external profiles select `json_schema` explicitly. A `json_object` profile is an explicit diagnostic/compatibility choice, never a qualification claim.
- **Acceptance criteria:** Every Qwen config declares the mode; invalid/legacy `capability_checked` fails clearly; sync/async SDK wire uses exactly the selected mode, including structural repair. A schema-mode call with no schema fails clearly instead of downgrading to `json_object`. The repair call uses a separate bounded envelope schema rather than misapplying the original audit schema. Schema and image bytes are unchanged in normal `json_schema` calls; local fail-closed validation remains active in both modes. Tests include non-default `json_object`, invalid/missing config, sync/async actual SDK serialization, local rejection under both modes, and unchanged lifecycle/concurrency gates. No paid/model call in implementation tests.
- **Constraints and security cautions:** Project `.venv`/local cache/temp only; no `.secrets`, raw private response, model/GPU/cloud call, silent provider fallback or weakening of semantic validation. Do not advertise runtime grammar capability from an HTTP 200 or one successful JSON response.
- **What must not be repeated:** Do not retain the misleading `capability_checked` value as an accepted alias, claim strict server enforcement without qualification, or infer GGUF model incapacity from local rejects.

### Configuration impact

`vision.structured_output` changes from an unused `Literal["capability_checked"]` into required `Literal["json_schema", "json_object"]` in `src/image_correction/config.py`. All Qwen profiles under `configs/` must explicitly select `json_schema`; ignored local evaluation profiles used for future runs must be updated before doctor, without changing other values. The value is propagated into required `QwenClientConfig.structured_output` and both sync/async transports; `json_object` is a non-default override and failure-tested. The selected format controls only the OpenAI `response_format` envelope, not local strict validation. No model/path/device/resource/concurrency/sampling/timeout/lifecycle value changes.

## Completion report

- **Work completed:** Replaced the unconsumed `capability_checked` value with required `json_schema`/`json_object` modes, propagated the validated setting into `QwenClientConfig` and both OpenAI transports, and updated all ten tracked Qwen profiles plus the two ignored local evaluation profiles. Added a fixed structural-repair envelope schema so schema mode no longer downgrades during repair; a schema-mode call without a schema fails before HTTP.
- **Result and evidence:** 176 focused config/client/audit tests passed, including actual installed-SDK sync/async serialization through network-free `httpx.MockTransport`, non-default `json_object`, legacy/missing failures, repair schema and fail-closed local rejection in both modes. Ruff, Ruff-format, Flake8 and strict mypy passed for changed runtime/tests. Independent Luna QA found two P2 gaps and confirmed both closed on re-review (7 targeted tests). The subsequent wire-integrated Windows full suite passed 2,648/17 at 85.21% coverage plus full static/dependency gates. This configuration code slice used no model/GPU/cloud/secret; the separate later pinned grammar test and C06 run are reported in their own tasks.
- **Important changes and reasons:** Mode selection is now a real deployment choice rather than a false capability label; no silent format fallback is permitted. The repair envelope schema matches the existing protocol and leaves local validation authoritative.
- **Problems, risks and remaining work:** A separate [wire-schema projection task](R1_QWEN_WIRE_SCHEMA_PROJECTION_IMPLEMENTATION_TASK.md) aligned the coverage pair and the pinned server subsequently logged an effective two-branch grammar, but a real C06 V06 job still stopped at local `self_dependency`. No C06 editor candidate or E2E pass exists.

### Configuration audit

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Non-default override or failure test | Retained-literal class |
|---|---|---|---|---|---|
| Structured output request mode | `vision.structured_output` → `QwenClientConfig.structured_output` | Required two-value Literal and runtime enum check | Every Qwen config explicitly `json_schema` | `json_object` sync/async wire; invalid/missing/legacy failure | Configurable |
| Structural-repair response envelope | Fixed repair protocol in `QwenClient.request_validated` | Existing `_parse_repair_envelope` remains authoritative; response grammar only constrains the envelope | N/A: protocol schema, no profile value | Repair in schema mode uses envelope schema; missing-schema failure; local rejection in both modes | Protocol-bound |
| Local payload/semantic validation | Existing planner and Qwen validators | Unchanged fail-closed checks | Not a deployment value | Both request modes preserve rejection tests | Safety-bound |
| All other model/provider/resource values | Existing `VisionSettings` profile fields | Existing validators, unchanged | Existing profiles | Existing override/failure suite | Configurable, unchanged |

## Handoff

- **Current status:** Configuration repair, independent QA and full integration gate complete; C06 E2E remains open.
- **What was already done:** Required explicit mode, real sync/async propagation, repair schema, profile migration and focused tests.
- **What the next agent must do:** Use the separate V07 dependency task/QA to address the first remaining local planner safe-stop; preserve C06 negative evidence and do not treat this config repair as image-quality proof.
- **What must not be repeated:** No raw response, provider call, schema weakening or edited E2E claim.
