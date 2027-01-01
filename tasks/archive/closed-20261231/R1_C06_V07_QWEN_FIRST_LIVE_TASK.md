> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R1 C06 V07 full Qwen-first live checkpoint

## Task brief

- **Task name:** R1-C06-V07-QWEN-FIRST-LIVE.
- **Responsible role:** PM direct bounded live operator and visual reviewer.
- **Task difficulty and assigned model:** Hard operational integration, PM direct to preserve ledger/service ownership.
- **Reasoning effort and reason:** High; distinguish a real edited candidate from a planning, audit or review safe-stop.
- **Objective:** Run one exact registered C06 prompt/generated-image pair through the durable correction service after V07 QA and report every achieved stage honestly.
- **Current status:** Sprint 5/6 `TESTING`, no raw candidate. V06 stopped at strict local `self_dependency` in Qwen normal and repair; V07 only clarifies the omitted dependency contract. Gemini planner 12/12 and image-edit 4/5 must remain untouched.
- **What was already done:** Pinned Qwen/runtime/SDXL no-download manifests, actual b10883 two-branch grammar, independent QA, focused tests and prior complete resource teardown. V07 full-suite gate is in progress.
- **Scope and affected files:** One new ignored immutable durable job under `runs/`, test report/status/context/implementation notes. No tracked runtime/config edit unless a separately briefed defect is proven. Existing C06 source/prompt, semantic same-size/global-lighting policy, `allow_cloud=false`, SDXL-only route and official-VL profile remain unchanged.
- **Expected output:** Job receipt, Qwen normal/at most one repair evidence, first subsequent gate if planner validates, real plan-review/authorization and editor/verification only if each prior gate is truly passed, plus store/ledger/process/GPU postflight.
- **Acceptance criteria:** Preflight exact source bytes/hash/canvas, unique job/output ID, profile route and local artifact manifests, store/ledger integrity, free ports/idle board; final full Windows/static and independent QA green. HTTP admission is not success. A true E2E pass requires verified mandatory ledger, approved plan, actual raw candidate/hash, automated mandatory/preservation results and human naturalness approval. On any failure, safe-stop and release everything.
- **Constraints and security cautions:** Project venv/local caches and ignored artifacts; no secret inspection, raw private Qwen text capture, paid call, automatic fallback, manual plan or model substitution. No verbose logging on the private request.
- **What must not be repeated:** Do not relabel C06 as a fresh independent case or promote a structural JSON pass to edited E2E.

### Configuration impact

None. Reuse the same validated ignored official-VL R1 profile (including model, output cap, sampler, GPU, timeouts, service and SDXL route) and explicit request policy. The new job/output ID is test-owned provenance, not a deployment setting. No source-code operational literal changes.

## Completion report

- **Work completed:** V07 independent QA found no scoped P0-P2; full Windows suite passed 2,649/17 at 85.21% coverage with full static/dependency/rule-sync gates. Doctor and pinned Qwen/runtime/SDXL artifacts passed without download; store/ledger, exact C06 source/prompt, unique ID, ports and idle board passed preflight. PM submitted one cloud-denied exact C06 durable job, then stopped the owned service after its terminal result.
- **Result and evidence:** HTTP 202 was admission only. `r1-c06-qwen-v07-dependency-full-20260924` ended `needs_review/planning_requires_review` after Qwen normal and one repair both returned `schema_failure/payload_validation` at fixed `requirements.item/source_offset_pair`. The V06 `self_dependency` code did not recur, but this does not prove that V07 always fixes it. No trusted requirements, audit, review bundle, SAM/SDXL, raw candidate or automated/human image review. No Gemini call; read-only ledger counts remained planner 12 and image-edit 4. Both SQLite `quick_check=ok`, ports free and board VRAM 14 MiB after teardown.
- **Important changes and reasons:** No runtime/config change or output reinterpretation during this live task. The next project-side gap is that the wire schema permits each optional nullable offset independently while local validation requires a pair. Stop prompt-only retests; investigate a structural wire contract without weakening provenance.
- **Problems, risks and remaining work:** `pixel_exact`, naturalness, SDXL route and full E2E remain untested for this job. A separate read-only Sol/high design audit is investigating pair-safe wire encoding and per-slot context; any runtime fix needs its own pre-edit Configuration impact, tests and independent QA.

### Configuration audit

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Non-default override or failure test | Retained-literal class |
|---|---|---|---|---|---|
| Existing Qwen/SDXL route, resource and deadline | Existing `vision`, `editor`, `correction` | Doctor, pinned no-download manifests, service/profile schema | Ignored official-VL C06 profile | Existing config override/failure tests and run preflight | Configurable, unchanged |
| Source/policy/output ownership | Correction request 0.5 and multipart submission envelope | Exact source SHA/size/canvas, no-cloud consent, unique ID and project path | Registered C06 pair | Local validation, live safe-stop and teardown | Protocol/test-owned |

## Handoff

- **Current status:** One V07 full-flow attempt completed as a negative planner safe-stop; Sprint 5/6 remain `TESTING`.
- **What was already done:** V07 full/independent gates, exact C06 cloud-denied submission, fixed `source_offset_pair` outcome and clean resource/store/ledger postflight.
- **What the next agent must do:** Design and qualify a structural pair-safe wire contract; do not submit another model request until project-side semantics are aligned.
- **What must not be repeated:** No manual plan, private verbose log, Gemini call, model blame or E2E claim from HTTP 202.
