> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# S5-13 C06 Real-Edit Closure

## Task brief

- **Task name:** S5-13 bounded C06 planner, editor and verification closure.
- **Responsible role:** PM/AI Engineer.
- **Objective:** Run the approved daylight-to-twilight case through the real Qwen-first path, one bounded fallback if triggered, SDXL first, automated verification and explicit human review without weakening any gate.
- **Current status:** Sprint 5 remains `TESTING`; both bounded editor candidates were retained and reviewed, but neither passed the complete acceptance gate.
- **What was already done:** The source fixture, exact prompt, semantic preservation policy, SDXL model, provider ledger and teardown-capable local runtime exist. The closure run consumed the final planner allowance and one separately authorized image call; four of five image calls are now consumed.
- **Scope:** Correct the verified Gemini structured-output transport incompatibility; use the final planner call only through the declared bounded attempt; produce immutable C06 raw candidate/provenance/verification evidence; never retry Gemini automatically.
- **Expected output:** A truthful terminal C06 report and raw candidate, or an explicit `needs_review`/failure result with all owned processes released.
- **Acceptance criteria:** Matches the user-approved C06 gate in `tasks/IMPLEMENTATION_PLAN.md`; Qwen first with at most one repair; no more than one fallback call for this logical attempt; SDXL first; candidate is not source-pixel patched; human review remains explicit.
- **Constraints and security cautions:** Do not inspect or print `.secrets`; only runtime Python may load the Gemini key; all evidence remains below `runs/`; no network/model fallback outside the approved providers; terminate all owned processes.
- **What must not be repeated:** Do not repeat the already consumed diagnostic planner call, weaken mandatory coverage, hide a failed provider call or infer visual quality from HTTP/schema success.

### Configuration impact

None. The transport repair changes only how the existing typed response schema is passed to the pinned Google Gen AI SDK. Model, key path, timeout, response bound, retry count and call ceilings remain sourced from validated configuration and the durable provider ledger.

## Completion report

- **Work completed:** Repaired the pinned Google GenAI structured-output schema handoff, ran Qwen first with one schema-repair attempt, used the final allowed Flash-Lite planner attempt, ran the configured SDXL editor, performed deterministic raw-candidate checks and human visual review, then used one separately authorized zero-retry Gemini image call after SDXL failed the semantic preservation review. All candidates stayed unmodified and all owned clients/processes were released.
- **Result and evidence:** Qwen normal and repair attempts both returned schema failure; the Gemini planner attempt returned a redacted provider failure, so planner usage is 3/3. SDXL produced a 1536x1024 raw candidate (`5b941831...d9ff60`) that passed canvas/byte checks but replaced the house, mountain geometry and composition, so human semantic preservation failed. Gemini produced a visually natural twilight candidate (`f093f0f9...e881aa`) that preserved the scene semantics substantially better, but returned 1264x843 instead of the mandatory 1536x1024 canvas; automated verification therefore failed. Image-call usage is 4/5. Evidence is under ignored `runs/sprint5-c06-closure/`.
- **Important changes and reasons:** The SDK adapter now passes a Pydantic response schema through the supported typed structured-output path instead of the incompatible raw schema form. No threshold, mandatory requirement or preservation rule was relaxed after seeing either output.
- **Problems, risks and remaining work:** No candidate satisfies both automated verification and human naturalness/preservation review. Sprint 5 cannot move to `DONE`; the final unused Gemini image allowance is not automatically spendable and no planner allowance remains. `pixel_exact` remains unsupported.

### Configuration audit

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Non-default override or failure test | Retained-literal class |
|---|---|---|---|---|---|
| Gemini planner model and transport policy | `requirement_planner.gemini_fallback.*` and shared `editor.gemini.api_key_file` | Exact model, zero retries, bounded response/deadline and durable ledger ceiling | `configs/dev.yaml` | Existing configuration/ledger tests plus transport contract regression | Configurable; no new literal |
| Structured-output schema handoff | Existing planner response model and pinned Google GenAI SDK boundary | Pydantic model is supplied through the supported typed schema path; raw schema mismatch is rejected by regression | Existing planner profile | `tests/unit/test_gemini_flash_lite_planner.py` typed-schema transport regression | Protocol-bound |
| C06 source/candidate identities | Immutable raw files and SHA-256 provenance under `runs/sprint5-c06-closure/` | Source/candidate byte hashes and decoded canvases verified before review | C06 run report | SDXL same-canvas and Gemini wrong-canvas evidence | Test-only live evidence |

## Handoff

- **Current status:** `TESTING`; closure attempted and failed honestly.
- **What was already done:** Qwen-first planning, final planner fallback, SDXL-first editing, one Gemini image attempt, technical checks, human review and teardown are complete.
- **What the next agent must do:** Do not rerun C06 automatically. A future reviewed strategy must address canvas preservation and planning quality before any remaining paid call is considered.
- **What must not be repeated:** Do not reuse the failed SDXL candidate as semantic evidence, resize the Gemini candidate to conceal its failed canvas contract, spend a provider call for diagnosis, or bypass the shared ledger.
