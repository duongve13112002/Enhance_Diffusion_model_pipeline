> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R1 Qwen-only C06 full-flow retest with fixed failure codes

## Task brief

- **Task name / responsible role:** R1-QWEN-TAXONOMY-C06-LIVE; primary PM operator.
- **Task difficulty / model / effort:** Hard bounded live integration; PM direct, high reasoning because prior false no-op and ledger/paid-call gates require careful stage classification.
- **Objective:** Run the exact registered C06 prompt/source through a fresh durable Qwen-first correction job with cloud denied, then preserve the stage result and fixed response-failure codes. Continue to editor only if actual Qwen plan/audit and reviewed authorization pass; never treat a no-op as an edited image.
- **Current status:** Sprint 5/6 `TESTING`, zero accepted edited C06 candidates. The previous Gemini slot-twelve job yielded a complete ledger but Qwen audit failed ID/coverage/visual quality. Gemini planner 12/12; image-edit 4/5.
- **What was already done:** GPT-6 Sol/high added allowlisted Qwen error codes; independent PM review/full Windows/static gates passed. Source/artifact/ledger have been checked previously; repeat read-only preflight before this run. Fresh ignored request metadata is `runs/r1-c06-qwen-taxonomy-full/request-metadata.json` with `allow_cloud=false` and a new ID.
- **Scope/output:** No runtime source edit. Exact source hash/geometry and unchanged R1 profile, doctor/bootstrap, ledger/store/id/ports/GPU preflight, one HTTP multipart submit, terminal result and redacted planning evidence, no paid fallback, service teardown, status/test report/context updates.
- **Acceptance criteria:** At most Qwen normal plus one repair/reevaluation; every attempt's new code is fixed allowlisted or null; no Gemini planner/image reservation; stage result truthful; no hidden candidate; owned processes/ports/GPU released. An editor path counts only after actual reviewed plan and raw candidate with automated/human review.
- **Constraints/security:** Do not read or expose `.secrets`; only project runtime may load credentials but request denies cloud. No manual plan, ID correction, raw Qwen planner capture, model substitution, new download or quota reset. Use `.venv` and project-local temp/cache.
- **What must not be repeated:** No old job promotion, HTTP 202 as success, no-op as edit pass or synthetic/replay output as live model quality.

### Configuration impact

No runtime configuration change. Request-local settings `policy.allow_cloud=false`, `allow_global_edit=true`, semantic/same-size preservation, zero references and one edit round are explicit in the ignored metadata. Existing validated R1 profile controls Qwen model/artifact/device/VRAM/concurrency/deadline/cache and SDXL route. New diagnostic code is a fixed protocol/safety vocabulary; no changed operational value. If the profile cannot open the exhausted ledger without a cloud call, stop rather than changing the limit.

## Completion report

- **Work completed:** Exact C06 registered source/prompt, new job ID, doctor, pinned Qwen/runtime and SDXL artifact manifests, project-local paths, free project ports and integral ledger/store were revalidated offline. A fresh `allow_cloud=false` multipart request was admitted to the real durable correction service, polled to terminal state, then the owned service was shut down. The planning artifact was projected only to fixed categories/counts, not raw Qwen text.
- **Result and evidence:** **Negative Qwen-only full-flow attempt.** Job `r1-c06-qwen-taxonomy-full-20260924` ended `needs_review/planning_requires_review`, inner reason `planner_incomplete`; Qwen normal and one reevaluation both returned `response_failure` with the new exact fixed code **`truncated_response`** and response digests. The ledger has zero requirements and diagnostics `structured_semantics_unresolved`/`trusted_ledger_incomplete`. No Gemini fallback, audit, review bundle, SAM/editor candidate, verification or human image review occurred. HTTP 202 was admission, not success.
- **Important changes and reasons:** Only ignored immutable live artifacts and truthful status were added. This run demonstrates that the current 4,096-output-token Qwen profile reaches a length finish on both attempts; it does not prove increasing output tokens would yield correct structured requirements or adequate visual audit. No model/resource/timeout config was changed blindly.
- **Problems, risks and remaining work:** Real Gemini ledger integrity `ok`, planner still 12/12, image-edit still 4/5; correction store integrity `ok`, candidate count zero. Correction/Qwen processes exited, ports 8070/8080/8090/8100 free, only unrelated Codex application on GPU query. Qwen's separate visual false no-op remains a production-quality risk even if truncation is solved. Next: source-backed context/output-budget analysis or stronger approved audit/fallback route; keep Sprint 5/6 `TESTING`.

### Configuration audit

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Non-default override or failure test | Retained-literal class |
|---|---|---|---|---|---|
| Cloud denial for this request | `request.policy.allow_cloud=false` | Strict request gate before Gemini fallback | Ignored C06 metadata | Existing no-cloud tests; real ledger unchanged postflight required | Configurable request value |
| Qwen model/device/limits/route | Existing `vision.*`, `requirement_planner.*`, `editor.local.*` | Doctor, pinned manifest, resource/route gates | R1 profile | Existing non-default tests and this run's read-only preflight | Configurable, unchanged |
| Failure-code evidence | `PlannerAttemptEvidence.qwen_failure_code` | Seven-value allowlist and outcome validation | N023 and existing profiles | 144 focused + 2,594 full CPU tests; live normal/reevaluation both `truncated_response` | Protocol/safety-bound |

## Handoff

- **Current status:** Live job completed negatively at planning; Sprint 5/6 `TESTING`.
- **What was already done:** Fixed-code implementation, independent/full QA and one real cloud-denied C06 job: two Qwen `truncated_response`, no candidate, all owned resources released.
- **What the next agent must do:** Examine selected llama.cpp b10883 context/slot and current 4,096 output-token budget against actual request construction; avoid blind limit increases. If an evidence-backed profile change is proposed, prefill Configuration impact/audit and test a non-default override before any further live run.
- **What must not be repeated:** No Gemini call, manual plan, ID patch, model substitution or false E2E pass.
