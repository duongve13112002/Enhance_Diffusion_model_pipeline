> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R1 first fresh durable Qwen-first correction case

## Task brief

- **Task name:** R1-E2E-FIRST-LIVE.
- **Responsible role:** PM and independent QA.
- **Objective:** Run a genuinely new prompt/generated-image pair through the real durable correction service and report the first stopping gate without fake success.
- **Current status:** `TESTING`; first attempt terminated safely at planning review.
- **What was already done:** Windows process ownership and real SDXL base/service qualification passed; the exact SDXL route/model identity was corrected and the new semantic profile created. Gemini ledger remained intact at planner 3 used/image 4 used.
- **Scope:** Ignored `runs/e2e-blue-handle-matched-20260923/` input/evidence and the actual project-local durable correction service. No runtime source edit under this task; defects are separate configuration-audited work.
- **Expected output:** Actual job receipt, stage/artifact counts, raw candidate and review result if reachable, and verified process/GPU teardown.
- **Acceptance criteria:** Distinguish HTTP 202, planner safe stop, reviewed actionable plan, editor raw output, automated verification and human review. Never call a safe stop a full E2E pass.
- **Constraints:** Qwen local first, at most one repair, no paid Gemini call, no fabricated plan/support or stale authorization, no secret reading and no persistent server after the run.
- **What must not be repeated:** Do not reuse C06 or replay this same idempotency key as a new run. Re-test after a defect fix with a new labelled attempt and preserve the first negative evidence.

### Configuration impact

None for this live test execution. It consumed the separately validated `configs/r1-white-mug-e2e.example.yaml` without changing any runtime setting. Operational profile/evidence changes are audited in `R1_WHITE_MUG_E2E_PROFILE_TASK.md`.

## Completion report

- **Work completed:** Submitted an exact 1536x1024 test-owned generated source and its matching original generation prompt through multipart `POST /v1/correction/jobs` on the real loopback `correction-serve` process. The service returned HTTP 202 and a queued receipt; the job progressed to `planning` and then `needs_review` with `planning_requires_review`.
- **Result and evidence:** Durable database holds one request, source image and planning-evidence artifact; no plan-review bundle or candidate artifact. Planning evidence reason codes are `planner_incomplete`, with ledger diagnostics `source_not_losslessly_parsed` and `trusted_ledger_incomplete`; two attempts identify Qwen3.5-2B planner, with no Gemini reservation. The production call path hardcodes `PromptFormat.OPAQUE` for original/enhanced prompts, so the first diagnostic is a real source-level defect, not an image-quality conclusion. The exact input source and prompt are under ignored `runs/e2e-blue-handle-matched-20260923/` with immutable hash. Correction server stopped, port 8070 became free and board VRAM returned to 0 MiB.
- **Important changes and reasons:** Corrected two planning runbooks from inert `python -m image_correction.cli` to executable `python -m image_correction`; the inert earlier command was not counted. A separate hard task owns safe prompt-format handling before any retry.
- **Problems, risks and remaining work:** No actionable plan, SAM run, SDXL candidate, verification or human review occurred. The new operator CLI is blocked by independent P1 provenance QA; it must not be used for an actionable edit until it binds actual audit execution evidence. The first attempt does not pass full E2E. A simpler matched source/prompt is also prepared for the next regression attempt after the format fix.

### Configuration audit

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Non-default override or failure test | Retained-literal class |
|---|---|---|---|---|---|
| No runtime setting changed by this test | N/A | Effective profile and evidence recorded above | `configs/r1-white-mug-e2e.example.yaml` | Separate profile task and focused tests | Test-only |

## Handoff

- **Current status:** `TESTING`, first real fresh job stopped safely at planner review; not full E2E pass.
- **What was already done:** Exact prompt/source submission, real Qwen-first attempts, immutable negative evidence and full server/GPU teardown.
- **What the next agent must do:** Fix and QA prompt-format dispatch; reject fake operator provenance; rerun a labelled fresh job and continue only from a genuine reviewed plan.
- **What must not be repeated:** Do not treat 202, two Qwen attempts, schema validity, smoke qualification or this safe stop as an edited/correct result; do not use a synthetic audit plan to authorize editing.
