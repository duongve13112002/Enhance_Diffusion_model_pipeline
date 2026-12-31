> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R1 bounded Qwen output-cap evaluation on exact C06

## Task brief

- **Task name / responsible role:** R1-QWEN-5120-C06-LIVE; PM direct bounded operator.
- **Difficulty / model / effort:** Hard live integration; PM direct/high because stage truthfulness, model lifecycle and prior false no-op matter.
- **Objective:** Test whether a separately labelled 5,120-output-token managed Qwen profile can take the exact registered C06 generated image/original prompt further through the durable Qwen-first correction workflow without cloud fallback.
- **Current status:** Sprint 5/6 `TESTING`, zero accepted edited C06 candidates. Previous Qwen-only C06 normal plus one reevaluation both ended fixed `truncated_response` with 4,096 output tokens. Planner Gemini 12/12, image-edit 4/5.
- **What was already done:** Profile-level Qwen inference controls passed independent QA, 2,603 final-tree Windows CPU tests/17 skips, 85.16% branch coverage and full static checks. The selected pinned model/projector/runtime and source were verified in prior live work; repeat read-only preflight.
- **Scope/output:** Use ignored `configs/evaluation/r1-qwen-5120-c06.local.yaml`, copied from the R1 profile with only `vision.max_output_tokens` changed from 4,096 to 5,120. Keep non-thinking, sampling, model, device, endpoint, cloud denial, source/prompt, policy and qualified SDXL route unchanged. Use one fresh request ID; submit to the real durable correction service, wait for terminal state, inspect bounded evidence and any raw candidate/review gates, then stop all owned processes/GPU allocation.
- **Acceptance criteria:** Exact source hash/size/canvas and prompt provenance match the registered C06; pinned artifacts and project-local paths pass; request cloud denied; at most normal plus one configured reevaluation; no Gemini reservation; result classified by first failing gate. A full E2E pass requires complete ledger, semantically correct audit, reviewer authorization, real SDXL raw candidate, automated checks and human naturalness review. No-op, HTTP 202 or schema-only success is not an edit pass.
- **Constraints/security:** Never open `.secrets` or expose private provider output; never use an external/paid provider, substitute model, edit prompt/source, manually author a plan, rewrite IDs or relax validation. Stop model/service workers after success/failure/cancellation. All evaluation artifacts, config and temp/cache stay under the repo root and remain ignored by Git.
- **What must not be repeated:** Do not count the previous C06 job as a candidate or spend Gemini planner/image budget. Do not conclude 5,120 improves quality merely because it avoids truncation.

### Configuration impact

Only `vision.max_output_tokens` differs in ignored `configs/evaluation/r1-qwen-5120-c06.local.yaml` versus `configs/r1-gemini-planner-e2e.example.yaml`: 5,120 instead of 4,096. The first attempted copy under `runs/` was correctly rejected by the config-directory containment guard, removed, and replaced under `configs/evaluation/`; `.gitignore` now covers local evaluation YAMLs there. `VisionSettings` validates 1..65,536 and the managed static inequality `max_output_tokens + image_max_tokens < context_size // server_parallel_slots`; here 5,120 + 1,024 = 6,144 < 8,192 observed per slot. Previous text-only tokenization measured 878 tokens for the C06 planner messages; actual image/template/schema token admission remains a live check, not assumed from that partial count. Existing config/client tests prove a non-default cap reaches sync and async `max_tokens`; this live run tests the exact selected profile. No other operational value is changed or silently clamped.

## Completion report

- **Work completed:** Final-tree Windows 2,603-pass/17-skip CPU gate, 85.16% branch coverage and full Ruff/format/Flake8/mypy/compile/dependency/rule/diff gates passed. The first evaluation-config copy under `runs/` was rejected by project config containment and removed; the sole usable ignored copy under `configs/evaluation/` was validated and differs from tracked R1 by exactly one line. Doctor, pinned Qwen/runtime and SDXL artifact verification all passed with no download or credential access. Exact C06 PNG SHA-256, bytes and 1536×1024 geometry were rechecked; read-only ledger/store integrity, fresh job ID, free ports and idle GPU passed. One fresh `allow_cloud=false` multipart request reached the real durable correction service.
- **Result and evidence:** The job `r1-c06-qwen-5120-full-20260924` was admitted by HTTP 202 and ended `needs_review/planning_requires_review` with inner `planner_incomplete` in about 17 seconds. Qwen normal and one repair both produced `schema_failure` / `payload_validation` at the fixed safe location `unresolved_reasons.item` / `field_invalid`, with distinct response digests. Neither attempt was `truncated_response`; this supports that the selected higher output cap changed the observed stop reason, but does not prove a valid plan or model-quality improvement. Ledger has zero trusted requirements. No Gemini planner/image call, audit, review bundle, SAM/SDXL dispatch, candidate, verification or human image review occurred. This is **negative full-flow evidence, not an edited E2E pass**.
- **Postflight:** Ledger SQLite and correction store `quick_check=ok`; Gemini planner 12/12 (eight failed, four completed), image-edit 4/5 unchanged; candidate count zero. The owned correction service exited after Ctrl-C with application shutdown complete, project ports 8070/8080/8090/8100 free, board GPU 14 MiB and no project compute process (only unrelated Codex PID 39388 listed). The running GPU peak was not measured and is not inferred from postflight.
- **Problems/remaining:** The Qwen2-bit planner still cannot form a trusted C06 ledger. Its prior false-twilight audit also remains unresolved. A separately labelled, official-model-card VL-sampling evaluation may be tried locally after its own configuration impact/preflight; do not keep trying arbitrary budgets or claim that schema acceptance would close visual quality.

### Configuration audit

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Non-default override or failure test | Retained-literal class |
|---|---|---|---|---|---|
| Qwen output cap | `vision.max_output_tokens` | Strict bound and managed per-slot inequality | Ignored C06 evaluation copy, 5,120; tracked R1 stays 4,096 | CPU non-default sync/async forwarding and context-boundary tests; this bounded live run | Configurable evaluation value |
| All other Qwen/service/correction settings | Existing R1 profile, unchanged copy | Existing schema, doctor and pinned-artifact preflight | Tracked R1 profile values | Final-tree Windows/QA gates and read-only preflight | Configurable, unchanged |

## Handoff

- **Current status:** One live Qwen-first job completed negatively at planning; Sprint 5/6 remain `TESTING`.
- **What was already done:** Exact artifact/source/config preflight, full Windows gates and one real cloud-denied C06 job; 5,120 avoided length finish but two schema-invalid planner attempts produced no ledger or candidate; owned resources were released.
- **What the next agent must do:** If pursuing another local evaluation, use a source-backed sampling profile and separate immutable job; review any ledger/audit semantically before candidate authorization. Update snapshot and test report.
- **What must not be repeated:** No paid call, manual plan, old-job promotion, hidden model fallback or E2E success claim from HTTP 202.
