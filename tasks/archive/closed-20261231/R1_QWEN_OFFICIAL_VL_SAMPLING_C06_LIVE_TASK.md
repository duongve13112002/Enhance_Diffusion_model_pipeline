> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R1 Qwen official VL sampling evaluation on exact C06

## Task brief

- **Task name / responsible role:** R1-QWEN-OFFICIAL-VL-SAMPLING-C06-LIVE; PM direct bounded operator.
- **Difficulty / model / effort:** Hard live integration; PM direct/high because output, semantics, cloud budget and model teardown must stay distinguishable.
- **Objective:** Try one separately labelled, Qwen-model-card-supported non-thinking VL sampler with the same registered C06 generated image/original prompt through the real Qwen-first durable correction workflow.
- **Current status:** Sprint 5/6 `TESTING`. A 4,096-output-token Qwen-only run truncated twice; a 5,120-token run avoided truncation but normal and repair both failed `unresolved_reasons.item` validation. Zero edited candidates. Gemini planner 12/12, image-edit 4/5.
- **What was already done:** Explicit profile-level controls passed independent QA and final-tree Windows gates (2,603 passed/17 skipped, 85.16% branch coverage, full static). The [official Qwen3.5-2B model card](https://huggingface.co/Qwen/Qwen3.5-2B/blob/main/README.md) recommends non-thinking VL temperature 0.7, top-p 0.8, top-k 20, min-p 0.0 and presence penalty 1.5, but these recommendations do not guarantee structured JSON quality on this 2-bit GGUF.
- **Scope/output:** Create ignored `configs/evaluation/r1-qwen-official-vl-c06.local.yaml` from the approved 5,120 evaluation profile, changing only the five sampling values above. Run doctor/artifact/source/store/ledger/ID/ports/GPU preflight, submit one fresh cloud-denied exact C06 request, inspect fixed bounded stage evidence and candidate/review gates if reached, then stop all owned processes. Preserve the tracked R1 profile unchanged.
- **Acceptance criteria:** At most Qwen normal plus one repair/re-evaluation, exact prompt/source and same user policy, zero Gemini reservation. Report the first failing stage. Edited E2E requires a complete trusted ledger, semantically correct audit, human authorization, actual editor raw candidate, automated verification and human naturalness review; JSON parsing or HTTP admission alone cannot pass.
- **Constraints/security:** No `.secrets` access, download, paid call, cloud fallback, manual plan, ID rewrite, relaxed schema, source-pixel concealment or silent model substitution. Everything project-local; terminate Qwen/editor/service workers after the job. Stop parameter search after this one source-backed evaluation if it fails planning; escalate the model/provider decision rather than brute-force guesses.
- **What must not be repeated:** Do not reuse the previous 5,120 job as an editor candidate or claim that sampled decoding proves visual correctness.

### Configuration impact

The ignored profile retains `vision.max_output_tokens: 5120` and all model/path/device/resource/concurrency/timeout/route/policy settings from the prior 5,120 evaluation. It changes only `vision.sampling_temperature` 0.0→0.7, `vision.sampling_top_p` 0.95→0.8, `vision.sampling_top_k` 40→20, `vision.sampling_min_p` 0.05→0.0 and `vision.sampling_presence_penalty` 0.0→1.5. All are validated by `VisionSettings` and forwarded by the Qwen sync/async client, with non-default/invalid CPU tests and the live request as evidence. The selected values are from the official model card, not a proven performance profile. There is no named reasoning-effort override; `thinking=false`, budget0. No hidden clamp or fallback is permitted.

## Completion report

- **Work completed:** Created the ignored approved-directory profile from the 5,120 evaluation; `git diff --no-index` proved exactly five sampling changes and no model/resource/route change. Doctor, pinned Qwen/runtime and SDXL artifact checks passed with no acquisition, credential or model load. Exact C06 source SHA-256/bytes, ledger/store integrity, fresh job ID, free ports and idle GPU passed read-only preflight. One `allow_cloud=false` multipart correction job was submitted to the real durable service and polled to terminal state.
- **Result and evidence:** Job `r1-c06-qwen-official-vl-full-20260924` received HTTP 202 admission and ended `needs_review/planning_requires_review` with inner `planner_incomplete`. Qwen normal and one repair both returned `schema_failure` / `payload_validation` at the fixed safe location `unresolved_reasons.item` / `field_invalid`, with distinct response SHA-256 digests. There were zero trusted requirements and no audit plan/review bundle/SAM/SDXL/candidate/automated verification/human review. The model-card sampling did **not** clear this C06 planner gate. This is a negative full-flow attempt, not an image edit or E2E pass. The retained fixed failure code does not expose the exact invalid private value, so it does not by itself prove whether the primary cause is model behavior or the project schema/prompt boundary.
- **Postflight:** Gemini ledger and correction store `quick_check=ok`; planner 12/12 (eight failed, four completed), image-edit 4/5 unchanged; candidate count zero. Owned correction service completed application shutdown after Ctrl-C; ports 8070/8080/8090/8100 free, board GPU 14 MiB and no project compute process (unrelated Codex PID 39388 only). Peak VRAM during the job was not sampled. No additional arbitrary sampler/token trial is planned.
- **Remaining:** Diagnose the repeated `unresolved_reasons.item` boundary without leaking raw private output, and seek a user choice for a qualified stronger Qwen/provider path or a separately budgeted cloud planner/audit fallback. Keep Qwen first; do not auto-substitute. The previously observed false-twilight audit and no-op review risk are separate open quality gates.

### Configuration audit

| Operational value | Validated configuration path | Validation/profile | Override/failure evidence | Literal class |
|---|---|---|---|---|
| Output cap 5,120 | `vision.max_output_tokens` | Existing strict bound and per-slot inequality; ignored evaluation profile | Previous exact live run avoided length finish, not semantic pass | Configurable evaluation value |
| Temperature 0.7 | `vision.sampling_temperature` | Strict finite 0..2; ignored official-VL profile | Sync/async non-default wire and invalid tests; this live run | Configurable; official model-card evaluation choice |
| Top-p 0.8 | `vision.sampling_top_p` | Strict finite (0,1]; ignored official-VL profile | Sync/async non-default wire and invalid tests; this live run | Configurable; official model-card evaluation choice |
| Top-k 20 | `vision.sampling_top_k` | Managed-only strict 0..65,536; ignored official-VL profile | Exact managed extension wire/invalid tests; this live run | Configurable; pinned llama.cpp extension |
| Min-p 0.0 | `vision.sampling_min_p` | Managed-only strict finite 0..1; ignored official-VL profile | Exact managed extension wire/invalid tests; this live run | Configurable; pinned llama.cpp extension |
| Presence penalty 1.5 | `vision.sampling_presence_penalty` | Strict finite -2..2; ignored official-VL profile | Sync/async non-default wire and invalid tests; this live run | Configurable; official model-card evaluation choice |
| All other operational values | Existing R1/5,120 evaluation profile | Existing schema/doctor/pinned artifact checks | Profile diff and preflight | Configurable, unchanged |

## Handoff

- **Current status:** Bounded official-VL evaluation completed negatively at planning; Sprint 5/6 remain `TESTING`.
- **What was already done:** One real cloud-denied exact C06 run under official-model-card sampling; normal and repair both failed `unresolved_reasons.item`; ledger/store integral, budgets unchanged and owned resources released.
- **What the next agent must do:** Investigate the exact schema/prompt boundary with privacy-safe evidence and present a qualified model/provider decision; no more arbitrary sampler search. Update status/report/context and keep E2E gate open.
- **What must not be repeated:** No paid call, manual plan, arbitrary parameter search, old-job promotion or E2E pass claim from schema/HTTP only.
