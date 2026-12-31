> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R1 final authorized C06 full-flow attempt

## Task brief

- **Task name/role:** R1-GEMINI12-C06-FULL-QWEN-FIRST; primary PM operator and independent offline QA after GPT-6 Sol tag implementation.
- **Objective/state:** Try one genuine matched C06 prompt/source through the durable Qwen-first service and continue to review/editor only if every earlier gate passes; Sprint 5/6 `TESTING`.
- **Context:** Slot eleven yielded a locally rejected five-binding plan because wire-0.5 clear tags were routed as prose. User approved narrow automatic tag recognition and at most one further Flash-Lite planner call, cumulative twelve. The previous job is immutable and cannot be reused.
- **Scope/output:** Exact registered C06 source/prompt, new ignored request under `runs/r1-c06-tag-fixed-full/`, existing R1 SDXL-only profile, bounded Qwen normal/one reevaluation, at most one Gemini fallback, durable stage result, postflight accounting and teardown. No manual plan, extra probe, secret inspection or editor-only shortcut.
- **Acceptance:** Exact source/hash/size, project-local validated artifacts and profile, full Windows/independent QA gates, fresh job ID, honest stage-by-stage evidence, raw candidate plus technical/human review only if an authorized plan exists.
- **Security:** Only project Python runtime may load the opaque credential; never display it. Retain private image/model artifacts ignored under the project root. Stop owned service/workers after terminal outcome.
- **Handoff requirement:** Report status, work done, next required work, and what must not be repeated.

### Configuration impact

No runtime configuration change in this live task. The existing `configs/r1-gemini-planner-e2e.example.yaml` explicitly sets `requirement_planner.gemini_planner_logical_call_limit=12`, `gemini_fallback.response_format_mode=prompt_only`, SDXL-only route and its resource/concurrency/deadline bounds. The ignored request explicitly sets cloud/global-edit consent, semantic/same-size policy, zero references and one edit round. The provider/model/path/device budgets remain governed by the validated profile. No hidden default or new literal is introduced.

## Completion report

- **Work completed:** Independent focused QA passed 128 tests; full Windows suite passed 2,582 tests with 17 skips, 85.14% coverage. Ruff, format, Flake8, strict mypy and diff checks passed. Offline doctor, pinned Qwen/runtime and SDXL manifests passed without download or model load. The exact C06 PNG was 2,898,244 bytes, 1536×1024, SHA-256 `cd22d557301016daac139648bc034d4725aa7f67dc62cbe9f56d40b738436e32`. Fresh job/ledger/store preflight passed. One new multipart job was submitted through the real loopback correction service and polled to terminal state.
- **Result:** **Negative E2E attempt; no edited image.** HTTP 202 admitted the job, which ended `needs_review/planning_requires_review`. Qwen normal and one reevaluation returned `response_failure`; the single Gemini fallback succeeded and produced a complete five-requirement ledger with the exact four C06 tag spans, so the repaired tag gate worked in this live path. The subsequent Qwen audit failed (`audit_execution_failed`) before review bundle/editor. A retained project-local raw audit response is parseable JSON but fails trusted `AuditPlan.validate_payload` because requirement/entity/region/edit IDs are not globally unique. Further read-only inspection of its bounded fields found a second, independent quality failure: it marks `twilight_lighting` satisfied and recommends `unchanged`, whereas visual inspection of the registered SOURCE shows a bright blue daytime sky and strong daylight. Fixing IDs alone would not make this an acceptable plan. The Qwen planner response-failure cause is still unknown.
- **Postflight:** Real planner ledger integrity `ok`, twelve planner calls used (eight failed and four completed), image-edit unchanged at 4/5; correction store integrity `ok`, zero candidates. The owned correction/Qwen services exited; ports 8070/8080/8090/8100 are free and only the unrelated Codex application appeared in the GPU process query. No Gemini retry or image-edit call occurred.
- **Important changes/reason:** Only an ignored fresh request/immutable runtime artifacts and truthful documentation were added. The old incomplete job was not promoted or reused.
- **Risk/next:** Without a fresh Qwen audit plan satisfying trusted IDs **and** the C06 visual requirement, plus a valid Qwen-first planner path, there is no review authorization or editor call. Do not claim Sprint 5 closure. Gemini planner 12/12 cannot be called again without a new explicit user decision. Offline root-cause/prompt/schema and model-capability review and a Qwen-only bounded rerun are separate future work; a manually authored or patched model answer is not acceptable E2E evidence.

### Configuration audit

| Operational value or behavior | Configuration source | Validation | Example/profile | Override or failure evidence | Literal class |
|---|---|---|---|---|---|
| Gemini planner logical ceiling 12, one physical attempt | `requirement_planner.gemini_planner_logical_call_limit`, cloud budget and shared ledger | Strict 1..12, atomic reservation/transport claim | R1 profile only | Test-owned cap/over-cap/concurrency suites; real ledger 11→12 once | Configurable; safety maximum 12 is user-authorized bound |
| Prompt-only Flash-Lite fallback | `requirement_planner.gemini_fallback.response_format_mode` | Required enum and strict local payload/source/semantic validation | R1 profile `prompt_only` | Mock-wire/invalid-payload tests and actual one successful fallback | Configurable |
| Source, permissions, route, edit/reference limits | Versioned request `original_prompt`, `source_sha256`, `source_size`, `policy.*`, `provider_profile_id`, plus R1 SDXL capability | Strict request/profile validation, hash/geometry and route gates | Ignored C06 metadata and R1 profile | Exact live preflight, earlier policy/override tests; wrong/missing evidence blocks | Request/configurable; C06 IDs are test-owned |
| Model/device/resource/cache/lifecycle | Existing `vision.*`, `editor.local.*`, service/paths settings | Pinned artifact manifests, project-local doctor, deadline/admission checks | R1 profile | Offline bootstrap, full suite and actual owned teardown | Configurable; no new runtime literal |

## Handoff

- **Current status:** Sprint 5/6 `TESTING`; full correction E2E and image-quality gate have not passed. Gemini planner is 12/12, image-edit 4/5.
- **What was already done:** Clear-tag fix/QA/full suite; exact live C06 Qwen-first request; Gemini complete ledger; Qwen audit ID collision identified; no candidate; resources released.
- **What the next agent must do:** Research the pinned Qwen planner response failures and audit ID collision without changing truthfulness or paid limits; design a bounded fix and Qwen-only live validation, then seek any new cloud authorization explicitly if required.
- **What must not be repeated:** No more Gemini planner call under current allowance, old-job replay as success, manual plan, ID rewriting, editor-only E2E claim, or unreviewed candidate.
