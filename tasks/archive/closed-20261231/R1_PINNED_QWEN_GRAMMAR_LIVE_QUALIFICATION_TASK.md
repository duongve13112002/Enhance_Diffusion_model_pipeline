> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R1 pinned Qwen grammar qualification with synthetic data

## Task brief

- **Task name:** Qualify the selected llama.cpp b10883 response-format grammar before C06 inference.
- **Responsible role:** PM bounded live operator with independent evidence review.
- **Task difficulty and assigned model:** Hard integration/ownership check; PM direct after Sol projection and Luna QA.
- **Reasoning effort and reason:** High; a converter success or HTTP 200 must not be mistaken for effective grammar enforcement.
- **Objective:** Check that the exact pinned managed server accepts the new two-branch planner schema and reports an effective grammar, using test-owned text only and no private image/prompt.
- **Current status:** Sprint 5/6 `TESTING`, no edited C06 candidate. N025's pinned Python converter accepts the candidate, while selected C++ server grammar remains unqualified. The new wire projector is under implementation; this task must not start live compute before its QA and profile preflight.
- **What was already done:** Project-local pinned Qwen/runtime artifact manifests and the official-VL 5,120 profile passed earlier checks; response-format mode is now explicit `json_schema` and QA-reviewed. No new V05/C06 live request since the user's objection.
- **Scope and affected files:** No tracked runtime edit. Use a project-local ignored synthetic operator script or existing service supervisor with the selected validated config, bounded verbose log under `.tmp/`, synthetic text-only prompt, and exact new wire schema. One startup and at most two tiny no-retry requests (a schema-conversion probe and a bounded output probe); capture only protocol/grammar facts, never raw private content. Teardown every owned process and verify ports/GPU idle.
- **Expected output:** Exact config/model/runtime manifest identities; whether the server reports schema conversion, grammar parse or warning; response-format request identity; redacted finite result class; resource/port postflight; explicit limitations. A successful synthetic grammar check is only a prerequisite to a separate full C06 request.
- **Acceptance criteria:** Doctor, pinned artifact verification, free ports and idle board preflight; no secrets/download/cloud; project-local temp/log paths; one selected GPU only as configured; per-request small output cap stated in the report; no retry; owned supervisor stop in `finally`; no raw user image/prompt. If the C++ server silently drops grammar or capacity fails, stop before C06. Do not claim effective grammar solely from the Python converter.
- **Constraints and security cautions:** Do not modify the tracked Qwen profile or application code to enable logging. Only test-owned content may reach verbose logs; keep logs ignored under project root. Never send a C06/private prompt or image to a verbose process. No Gemini or remote call. No warm pool.
- **What must not be repeated:** No arbitrary sampler tuning, unbounded generation, source-pixel trick, model substitution or E2E pass claim.

### Configuration impact

No application setting changes. All model/device/context/parallelism/startup/lifecycle values come from the selected validated Qwen profile and `QwenServerConfig.command()`. `--verbose`, project-local `--log-file` and the test-only output-token cap are explicit bounded diagnostic choices in the one-off operator script/report, not hidden runtime defaults; tests must verify path containment and cleanup. `vision.structured_output=json_schema` remains selected; no silent JSON-object fallback.

## Completion report

- **Work completed:** After projector independent QA and full Windows/static gates, PM verified project-local Qwen/runtime/SDXL artifacts without download, checked profile/ports/idle board, then launched one owned pinned b10883 server with ignored project-local verbose log. Sent exactly one test-owned text-only OpenAI `json_schema` request with `max_tokens=256`, no retry, cloud or private image/prompt. The process was stopped through the supervisor.
- **Result and evidence:** `.tmp/r1-qwen-synthetic-grammar.log` line 2465 records `response-format ::= response-format-0 | response-format-1`; lines 2469/2501 bind the respective coverage booleans, and line 2526 requires a nonempty bounded reason array for the incomplete branch. The request returned `finish_reason=stop` and a locally valid incomplete `RequirementPlannerPayload` with zero requirements and one test-owned reason. Wire schema digest `c5dc62d52f1a5b53773c8bb44bb5589ce8c9300259e207a91041719b32321b02`; pinned Qwen/runtime manifest digests `a4be67612cb7298a86537c524b1be9b068bc95a5f028fe4362afbb1a5a25b125` and `18c9cc36cd97937da8336b24dcf7d6699eccf7a3ff448d9997bd39a914897f99`. Postflight ports 8070/8080/8090/8100 were free and GPU board use returned to 14 MiB.
- **Important changes and reasons:** None in tracked runtime/config; the ignored `.tmp/r1_synthetic_grammar_probe.py` and server log hold test-owned evidence only. This is pinned-server structural qualification, not proof of visual accuracy, full context capacity or edited E2E.
- **Problems, risks and remaining work:** A later exact C06 V06 image job reached the planner but failed the local `self_dependency` validator in both attempts, with no candidate. The omitted dependency-index instruction is scoped separately; do not infer model incapacity or grammar success for that dynamic predicate.

### Configuration audit

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Non-default override or failure test | Retained-literal class |
|---|---|---|---|---|---|
| Model/runtime/GPU/context/parallelism | Existing `VisionSettings` → `QwenServerConfig` | Doctor and pinned artifact manifests | Ignored official-VL C06 evaluation profile | Existing config override/failure tests; preflight identity | Configurable, unchanged |
| Synthetic output cap/logging | Explicit one-off diagnostic parameters | Finite cap; log path strictly inside project `.tmp` | Task operator command, not production profile | Preflight failure/cleanup evidence | Test-only |
| Wire schema identity | Versioned planner projector | Deterministic schema hash/revision | Qwen `json_schema` profile | Offline projection tests and live server grammar observation | Protocol-bound |

## Handoff

- **Current status:** Synthetic pinned-server qualification complete; C06 editing still unproven.
- **What was already done:** Python converter, response-format config, independent QA/full gates, effective b10883 grammar observation and resource teardown.
- **What the next agent must do:** Review the separate V07 dependency-contract fix, then run only a bounded full-flow C06 request if its gates pass.
- **What must not be repeated:** No private C06 in verbose log, paid call, silent fallback or E2E claim.
