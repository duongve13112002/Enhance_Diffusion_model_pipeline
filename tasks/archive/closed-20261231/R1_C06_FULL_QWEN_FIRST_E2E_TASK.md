> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R1 C06 full Qwen-first correction E2E attempt

## Task brief

- **Task name:** R1-C06-FULL-QWEN-FIRST-E2E.
- **Responsible role:** PM live operator and reviewer, with independent privacy QA prerequisite.
- **Task difficulty and assigned model:** Hard supervised integration; PM direct because it owns the existing call ledger, service lifecycle and final quality judgment.
- **Reasoning effort and reason:** High operational caution: the only acceptable path is genuine Qwen-first planning through the actual correction service and, if valid, SDXL edit and verification.
- **Objective:** Submit one exact registered C06 prompt/generated-image pair through the full durable correction service with local Qwen first, cloud denied, and production-eligible SDXL as the only selected editor. Advance through actual plan review, authorization, candidate, automated verification and visual review only when each prior gate passes.
- **Current status:** Sprint 5/6 `TESTING`; Gemini planner 9/9 exhausted, image-edit 4/5. Prior C06 attempts stopped at planning. The new safe fixed-code diagnostic passed developer focused tests and independent privacy re-review; PM full suite is running. No new live job has been submitted.
- **What was already done:** C06 source and exact prompt are registered. The prepared ignored multipart metadata uses a fresh ID, `allow_cloud=false`, no references, semantic/same-size preservation, global lighting allowed and one SDXL edit round. Source hash, bytes and 1536×1024 canvas match; Qwen/projector/llama.cpp artifacts passed pinned offline verification in the previous bounded run.
- **Scope and affected files:** One ignored durable job and project-local run evidence under `runs/`, final live report and task/status/context notes. No production runtime/config edit in this task; a newly found defect returns to a separate configuration-impact brief. Do not use a manually authored/frozen plan or paid fallback.
- **Expected output:** Stage-by-stage real service evidence: request/source provenance, Qwen normal/at most one repair and fixed-code outcomes; if planning succeeds, exact review bundle, Qwen audit receipt, reviewer authorization, SDXL candidate/raw hash, technical/visual results, PM visual naturalness decision and teardown. If any gate fails, stop and report its exact result, not a pass.
- **Acceptance criteria:** Stable-tree Windows full suite and static gates pass, independent privacy QA no P0–P2, route/config/source/ledger/artifact preflight passes. The service admits one job; Qwen is first and Gemini planner/image calls remain unchanged. No route substitution, no stale bundle or synthetic plan. A full-flow pass requires all mandatory requirements and preservation gates satisfied, same canvas, accepted raw candidate, reviewer naturalness approval, valid hashes/provenance and all owned processes/GPU released. A planning failure remains `needs_review`, not a partial E2E success. Ubuntu CI and Linux/H200 remain separately reported.
- **Constraints and security cautions:** Project `.venv`, project-local temp/cache/output only; no secret-content inspection, raw Qwen response retention or network/model acquisition. Start only an owned loopback service and stop/reap it on every outcome. No further Gemini planner call without separate user authorization. Private FLUX is not in this production route. The user explicitly rejected downstream-only manual-plan testing.
- **What must not be repeated:** No C06-as-new-case claim, no manual plan shortcut, no standalone Qwen probe, no Gemini call, no threshold lowering, no candidate pixel patching, no HTTP-202-as-success claim.

### Configuration impact

None: one supervised run against the existing validated `configs/r1-gemini-planner-e2e.example.yaml` profile and explicit test-owned request metadata. Existing `vision`, `requirement_planner`, `editor.services.sdxl`, `correction`, resource, concurrency and deadline settings remain unchanged. Request `policy.allow_cloud=false` is explicit consent and `allow_global_edit=true` stays inside the deployment ceiling. Any newly needed operational setting or route change requires a new brief and profile/override tests before runtime edits.

## Completion report

- **Work completed:** Submitted one exact registered C06 prompt/source through the real durable correction service with local Qwen first, request-level cloud denial and SDXL as the only selected route. The preflight verified pinned Qwen/projector/runtime and SDXL artifacts, exact source hash/bytes/canvas, unused job ID, current route composition and integral unchanged Gemini ledger. Stopped owned service after terminal state.
- **Result and evidence:** HTTP 202 was admission only. The job ended `needs_review/planning_requires_review`; both Qwen normal and one repair returned `schema_failure`/`payload_validation` with the same fixed `requirements.item` / `source_offset_pair` pair. No Gemini call, review bundle, SAM/editor call, raw candidate or image output followed. Store/ledger integrity was `ok`; planner remained eight failed plus one completed minimal of nine, image-edit four completed of five; candidate count zero. Owned service/Qwen exited, ports freed and GPU compute idle. This is a negative full-flow attempt, not an E2E pass.
- **Important changes and reasons:** No runtime/config file changed during the live task. The safe fixed code narrows the actual one-sided source-offset problem without exposing the response. The strict validator correctly prevented an invalid plan from reaching SDXL.
- **Problems, risks and remaining work:** The V02 prompt did not explain paired source offsets and its repair lacked an explicit pair hint. [The separate V03 prompt task](R1_QWEN_OFFSET_PAIR_PROMPT_TASK.md) addresses that wording without coercing output; its focused tests passed, while independent QA and full gates precede a separate full-flow rerun. This task did not qualify image naturalness or Ubuntu CI.

### Configuration audit

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Non-default override or failure test | Retained-literal class |
|---|---|---|---|---|---|
| Existing Qwen/SDXL route, resource, deadline and lifecycle | Existing `vision`, `editor`, `correction`, `requirement_planner` paths | Existing schema and offline route/artifact verification | R1 evaluation profile | Existing override/failure tests plus live teardown evidence | Configurable, unchanged |
| Request consent, source, preservation and one-round policy | Request `policy.*`, `source_*`, `output_dir` | Strict envelope, hash/bytes/geometry and deployment ceiling | Ignored C06 rerun metadata | Metadata validation, cloud-denial regression, live source and ledger checks | Test-owned request / protocol-bound validation |

## Handoff

- **Current status:** One full-flow C06 attempt `DONE` as a negative planning result; Sprint 5/6 remain `TESTING`.
- **What was already done:** Fixed-code/privacy/Windows gates and exact artifacts passed; the real job stopped after Qwen normal/repair `source_offset_pair`, with no candidate and complete teardown.
- **What the next agent must do:** Independently QA V03 prompt, run full gates, then submit a separately labelled full-flow rerun. Advance only if the new Qwen plan, review and authorization validate.
- **What must not be repeated:** No manual plan, standalone probe, paid fallback, fabricated edit or E2E claim from HTTP admission.
