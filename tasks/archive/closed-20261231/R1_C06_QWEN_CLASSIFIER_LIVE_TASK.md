> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R1 C06 Qwen-only in-memory failure classification

## Task brief

- **Task name:** R1-C06-QWEN-CLASSIFIER-LIVE.
- **Responsible role:** PM live operator after independent QA.
- **Task difficulty and assigned model:** Medium bounded local diagnostic, PM direct.
- **Reasoning effort and reason:** High operational caution: a GPU model must unload, no Gemini planner allowance remains, and only redacted validation evidence may persist.
- **Objective:** Run one registered C06 rerun with Qwen normal/at most one repair, `allow_cloud=false` at request level, and no raw Qwen capture. Determine whether schema failure is strict JSON structure or Pydantic payload validation using fixed in-memory category/allowlisted locations. Stop before editor if no valid plan.
- **Current status:** Sprint 5/6 `TESTING`; Gemini planner 9/9 exhausted, image-edit 4/5. Prior C06 Qwen attempts returned stop-finished nonempty text but only `schema_failure`/hash was retained. Unsafe private raw capture is blocked by QA P1 and being removed under `R1_QWEN_CLASSIFIER_ONLY_P1_TASK.md`.
- **What was already done:** Registered C06 source/prompt provenance and hash verified; SDXL route qualified for the R1 profile; Qwen first-provider logic and cloud request-consent gate exist. No raw capture was run.
- **Scope and affected files:** One ignored request metadata/job/output ID under `runs/`, redacted job/planning evidence, resource/ledger pre/post checks and this report. No runtime/config edit in this live task. Use the repaired classifier-only source after full CPU/QA gates. No Gemini, editor or SAM unless a genuine valid reviewed plan and separate authorization exists; this diagnostic stops at planning.
- **Expected output:** Exact source/prompt binding, Qwen attempt outcomes and safe `schema_error_category`/`schema_error_locations`, no cloud transport, planner/image ledger unchanged, terminal job state, process/port/GPU teardown.
- **Acceptance criteria:** Full Windows/static gates and privacy QA pass; metadata schema/source hash/bytes and profile/route verified; `allow_cloud=false` request; capture config absent; no private raw artifact creation. At most two Qwen attempts with no provider fallback. Category/location evidence is enough to target an offline fix, not proof of edit quality. Release stays `TESTING` without a candidate.
- **Constraints and security cautions:** Project `.venv` and local artifacts only; no model download, no secret read, no raw response logging. Start/stop only owned service and Qwen child; verify 0 MiB GPU and free ports after completion. Do not touch or reset Gemini ledger.
- **What must not be repeated:** No C06-as-new-case claim, no Gemini call, no unsafe raw capture, no threshold lowering or fabricated planner output.

### Configuration impact

None: uses the existing validated R1 evaluation profile after raw-capture rollback, with a fresh request whose `allow_cloud=false` is an explicit protocol permission input and `allow_global_edit=true` remains inside the deployment ceiling. Existing model/path/device/RAM/VRAM/worker/token/deadline/lifecycle and output settings are unchanged. Fresh request/job/output IDs are test-owned protocol values. Confirm the disabled/removed raw-capture field is rejected and no private artifact writer is wired.

## Completion report and configuration audit

- **Work completed:** Verified the configured Qwen GGUF/projector pair and llama.cpp CUDA runtime against their pinned project-local manifests and SHA-256 digests, then ran one registered C06 Qwen-only correction job with `allow_cloud=false`. Stopped the owned service after the terminal result.
- **Result:** HTTP 202 admitted the job, but its terminal state was `needs_review/planning_requires_review`. Qwen normal and the one permitted repair both returned `schema_failure` with the same response hash. The new in-memory classification identified `payload_validation` at the safe location `requirements.item` for both; strict JSON structure was not the failure class. This location does not reveal the invalid value or prove a root cause. No Gemini call, SAM call, editor candidate, raw response capture or edited image occurred. The job store and Gemini ledger both passed SQLite integrity checks. Ledger roles remained planner eight failed plus one completed of nine, image-edit four completed of five. Candidate count is zero. Owned service/Qwen exited, ports were free and GPU compute was idle.
- **Verification:** Pre-run Windows stable-tree suite passed 2,501 tests/17 expected skips at 85.12% branch-aware coverage, with Ruff, format, Flake8, strict mypy, compile, pip, synchronized rules and diff checks green. Independent classifier-only privacy QA found no scoped P0–P2. `doctor` passed without credential contents. Ubuntu CI on this uncommitted tree remains `not_run`.
- **Remaining work:** Diagnose the invalid requirement item offline with non-sensitive fixtures, then obtain a valid Qwen-first or explicitly human-reviewed plan before any editor E2E. Sprint 5/6 remain `TESTING`; no image-quality or production pass is claimed.

| Operational value or behavior | Configuration path | Validation | Example/profile | Non-default override or failure test | Retained-literal class |
|---|---|---|---|---|---|
| Qwen model/projector and native runtime | `vision.gguf_model_path`, `vision.mmproj_path`, `vision.runtime_artifact_manifest_path` and approved identity fields | Full pinned manifest, size and SHA-256 verification with download disabled | `configs/r1-gemini-planner-e2e.example.yaml` | Existing artifact mismatch tests; live offline verification of both installed artifact sets | Configurable paths; approved identity artifact-bound |
| Cloud permission and planner budget | Request `policy.allow_cloud=false`; existing `requirement_planner.gemini_*` | Request-level consent gate; read-only ledger pre/post check | Same R1 profile and test-owned request metadata | Existing consent-denial tests; real ledger remained 9/9 planner and 4/5 image | Configurable permission/budget; no new literal |
| Qwen response limits and safe classification | Existing `vision.max_response_bytes`, `requirement_planner.max_response_bytes` | Strict parser and Pydantic validation; fixed allowlisted labels only | Same R1 profile | Classifier JSON/payload/privacy tests, non-default response-budget test; real two-attempt diagnosis | Configurable response limit; protocol/safety-bound labels |
| Request/source/route/resource lifecycle | Existing correction, vision and policy settings plus test-owned C06 request | Exact source hash/bytes/canvas, bounded normal/repair, managed process cleanup | Same R1 profile | Metadata/doctor and existing failure-path tests; live terminal state, zero candidate and idle postflight | Configurable; test-owned identifiers |

## Handoff

- **Current status:** Local diagnostic `DONE` with a negative planning result; Sprint 5/6 remain `TESTING`.
- **What was already done:** Privacy rollback and full Windows/QA gates passed; verified local artifacts; one C06 Qwen-only job classified both schema failures as `payload_validation` at `requirements.item`; no candidate or cloud call; resources released.
- **What the next agent must do:** Use synthetic offline fixtures to isolate the requirement-item mismatch and restore a valid reviewed plan before rerunning full edit E2E; run Ubuntu CI on a stable reviewed change set.
- **What must not be repeated:** No more Gemini planner calls without new approval, no raw private capture, stale plan reuse, or quality claim from this negative diagnostic.
