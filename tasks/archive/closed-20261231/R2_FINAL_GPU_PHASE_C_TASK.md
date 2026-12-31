> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R2 final GPU batch, phase C: WP8 matched editor comparison (live)

## Assignment

- **Host and agent:** Claude Code, `sonnet-implementer-medium` (`claude-sonnet-5-5`, effort medium; skills `config-audit`, `gpu-live-run`, `handoff-report`).
- **Why a Claude agent:** this is live GPU and service work on the Windows host with process teardown, as in phases A and B. Decision 140 ended Claude-scarce mode.
- **Difficulty:** medium. The harness is implemented and accepted (`tasks/R2_P7_WP8_HARNESS_TASK.md`, plus the F4 integration); this task runs its documented operator sequence.
- **Authorization:** decisions 121, 127 and 131 allow the final GPU batch unattended. Keep one heavy job at a time, about 5 minutes of cool-down, and at least about 17.5 GB of free RAM. Under decision 131, Qwen-Image runs at the end of the batch, after the SDXL and FLUX families are sealed.

## Inputs

- **`main`:** at least `c965170`, or whatever the PM names when assigning. Phase A evidence was refreshed at `bfa0aae` (`runs/r2-final/20261003-191432/` plus `runs/r2-final/20261004-000830/`).
- **Procedure:** `tests/CPU_GPU_TEST_PLAN.md`, section "WP8 editor comparison operator run". Run the commands exactly, one at a time, inspecting each receipt.
- **Plan and contracts:** `tasks/R2_P7_WP8_PLAN.md` (sections 6-9 especially), `docs/architecture.md` "WP8 matched editor evaluation harness", `docs/gpu-execution.md` "WP8 matched evaluation run", and `docs/upstream-integration.md` "F4 placement review operator".
- **Profile:** create an ignored `configs/evaluation/wp8.local.yaml` from `configs/evaluation/wp8.example.yaml`.
  - It points at the current qualified dev routes.
  - It selects the Qwen include mode that decision 131 approves. If the include mode needs a separate authority record, prepare it, and hand the authority decision to the PM.
  - Keep the example's budgets and seeds unless they fail admission. Record every change in the Configuration audit.

## Scope

1. **Preflight**, per the gpu-live-run skill:
   - record the SHA and require a clean `git diff --quiet HEAD -- src scripts configs`;
   - take a baseline of VRAM, processes and ports.
2. **`prepare`**, then **`run-phase plan`**.
3. **Review gates.** Stop and hand back to the PM at every gate that needs a reviewer-authored packet or decision: the plan review, the fork packets, the candidate review, and the C2/V08 grounding annotations. The PM authors these decisions, agent-reviewed under user delegation (decision 98).
   - Your hand-back message lists each pending review request with its path, its deadline (if any) and the exact command that consumes the decision.
   - Never author, confirm or approve a review decision yourself. Never manufacture approvals.
4. **After each PM resume**, continue with the documented next phase:
   - `fork`;
   - `execute --family sdxl`, then `execute --family flux2_klein`;
   - `candidate-review`;
   - `ground`;
   - the dilation phases, if eligible;
   - `seal-families`;
   - then `admit-qwen` and the Qwen phases (decision 131).
5. **Scoring** is not yours. Under decision 79, a Codex Sol scorer, arranged by the PM, scores every emitted raw and final candidate. When candidates exist, hand back the list of candidate images and the score-import format that the harness expects.
6. **After scores are imported** (PM): `seal`, `validate`, `select-pm-sample`, the import of PM scores, then `report`. The PM publishes the private artifact and runs `record-delivery`.

## Rules

- Same rules as `tasks/R2_FINAL_GPU_PHASE_B_TASK.md` "Common rules":
  - environment;
  - no installs or downloads;
  - secrets;
  - no source, test or contract change (report code defects with proof);
  - storage;
  - process ownership and teardown;
  - no git commits;
  - heat;
  - never ask the user.
- Run outputs go under `runs/r2-editor-comparison/wp8-final/`. Scratch goes under `.tmp/wp8-operator/` and is deleted at the end.
- `approved_scope` in `configs/dev.yaml` is **not** yours to change. The PM decides it after the V08 grounding gate (decision 124b).

## Acceptance criteria

- Every phase result is recorded truthfully:
  - command success;
  - refusal or stop, with its reason code;
  - `not_run`, with its reason.
- `run_accounting`, `scoring`, `lifecycle` and `delivery` stay separate gates.
- No process you started is still running, no port is held, and VRAM is back at baseline after each family.

## Configuration impact

- **Touched:** the ignored `configs/evaluation/wp8.local.yaml` only, derived from the tracked example.
  - Its route and profile paths are configurable.
  - Its budgets and seeds come from the example and are configurable.
  - The Qwen mode is configurable, tied to an authority record.
- **Schema:** `r2-wp8-settings-v1` in `src/image_correction/wp8_*.py`.
- **Tracked profiles:** none. `configs/dev.yaml` stays as phase A and B2 bound it.

## Required handoff

Append "Attempt 1" (and later rounds) to this file, and write a one-page copy to `.tmp/final-gpu-c-final.md`. Each round gives:
- the result;
- a checks table;
- the pending review requests;
- the Configuration audit;
- the not_run items;
- the four labels: **Current status**, **What was already done**, **What the next agent must do** and **What must not be repeated**.

## Attempt 1 (round 1: prepare and plan; stopped at the plan and fork review gate)

Host and model: Claude Code, `sonnet-implementer-medium` (`claude-sonnet-5-5`, effort medium). Main `ce52060`, `git diff --quiet HEAD -- src scripts configs` clean. Baseline: RTX 5070 Laptop 0 MiB used, no compute apps, no listener on ports 8070/8100-8103, about 19.6 GB free RAM.

### Result

`prepare` and `run-phase plan` succeeded for run **`wp8-final-c`** (`runs/r2-editor-comparison/wp8-final-c/`, 130 rows, 57 planning units planned, 26 fork requests written, no generation debit, no editor call). The run id differs from the brief's `wp8-final` because of two abandoned runs (below). **PM decision pending user review:** use run id `wp8-final-c`.

### Abandoned runs (truthful record, evidence kept, nothing deleted)

| Run | Why abandoned |
|---|---|
| `wp8-final` | First prepare. Plan planned C01, then stopped `job_status_unavailable` (HTTP 422 `correction_submission_invalid`) on C02. Cause by offline proof: the Sprint 4 suite requests `allow_layout_change` (18 units), `allow_pose_change` (9) and `allow_global_edit` (3), while `configs/dev.yaml` `policy` has all three false, so `DurableCorrectionRuntime._validate_request_policy` rejects (`correction_runtime.py:1431-1435`). The service maps every submission exception to one 422 code, so the cause is invisible to the harness. Stop receipts: `wp8-final/phases/003-phase-stop.json` and `006`. |
| `wp8-final-b` | Policy ceilings fixed; plan ran to the end (57 units). It was abandoned because each planning job's deadline is `created_at + job_timeout_seconds` (dev value 2400 s). A reviewed fork inherits it and `correction_review_operator.py:395` refuses a plan review after `deadline_at`. The earliest parent expired 23:15Z, about 40 minutes after planning, far shorter than PM review latency for 26 packets. One early plan attempt of this run was killed by me (TaskStop) seconds after start because I had set a 10-minute background timeout; the harness left a `job-begin` without `job-end` (phase receipt 001), no process, port or VRAM remained. |

### Local profile changes (ignored files; tracked profiles untouched)

All derived by `.tmp/wp8-operator/wp8_derive_route_profiles.py` from the bound `configs/dev.yaml` into `configs/evaluation/wp8-sdxl.local.yaml`, `wp8-flux2.local.yaml`, `wp8-qwen.local.yaml`, plus `configs/evaluation/wp8.local.yaml` from the example. The `.tmp/wp8-operator/wp8_diag_wrapper.py` script is a diagnostic-only monkeypatch of `wp8_live.record_stop` (prints the cause chain of a stop to stderr, then calls the unmodified original); it is not a source change and did not alter any recorded receipt.

### Configuration audit

| Operational value | Configuration path | Validation | Example or profile | Test or evidence | Literal class |
|---|---|---|---|---|---|
| Qwen include mode | `wp8.local.yaml` `qwen_mode: include_after_requalification`, `authority.qwen_selection_decision: "131"` | `WP8Settings.cross_checks` | `wp8.local.yaml` | `prepare` accepted | configurable |
| Qwen phase cap and invocation cap | `budget.phase_caps.qwen_image_2_1 {7,0,0,0,0}`, `budget.max_generation_invocations: 55` | `WP8Settings` (caps equal active families) | `wp8.local.yaml` | `prepare` accepted | configurable |
| Route profile paths and owned services | `routes[*].runtime_profile`, `owned_services` | `validate_route_profile` | `wp8.local.yaml`, three derived profiles | `.tmp/wp8-operator/wp8_preflight_profiles.py` (SDXL, FLUX valid) | configurable |
| FLUX reference profile | `routes[1].reference_profile: null` | route shape | `wp8.local.yaml` | none fresh this batch, so C01/C13 W rows close `reference_evidence_stale` | configurable |
| Route isolation | per profile: other `editor.services` disabled, other `local_services` listeners removed, `openai_images_routes`, `candidate_policy {single, [route]}`, `preservation`, `technical_verification` limited to the route | `validate_route_profile`, evidence composition | derived profiles | `scripts/verify_evidence_bindings.py` 0 failures; `scripts/check_evidence_composition.py` OK for all three (before removing the Qwen refs-0 trial) and by `prepare` for the generated profiles | configurable |
| Deployment permission ceilings | profile `policy.allow_pose_change/allow_layout_change/allow_global_edit: true` (cloud stays false) | `_validate_request_policy` | derived profiles | the 422 repro above; suite union computed over 57 requests | configurable |
| Job deadline | profile `correction.service.job_timeout_seconds: 86400.0` (schema ceiling, decision 139) | `CorrectionServiceSettings` bounds | derived profiles | `wp8-final-c` jobs expire 2026-10-05T23:11Z-23:37Z | configurable |
| Qwen candidate stage | Qwen profile `correction.service.candidate_timeout_seconds: 1400.0` (support 300 + Images transport 1080 + cleanup 20) | `RuntimeSettings` cross-check | `wp8-qwen.local.yaml` | load error before, OK after | configurable |

Retained literals in my scratch scripts are test-only. No source, test or contract file changed.

### Checks

| Check | Label | Result |
|---|---|---|
| `prepare --run-id wp8-final-c` (fixture bytes, rubric, evidence bindings and composition of every generated profile) | CPU live | exit 0, freeze `baa5d5fd1bc52fcee73fa20b57bc737d09352270f04f0022f4de9c3573773ccc` |
| `run-phase plan --confirm-live` | GPU live (planner Qwen3.5-2B, SAM on the planning profile; no editor) | exit 0, 57 units, 26 fork requests |
| Teardown after plan | lifecycle | no `llama-server`, ports 8070/8100-8102 not listening, 0 MiB VRAM; two unrelated `python.exe` (pids 4532, 39768, parent 8172) predate my runs and were not touched |
| `wp8-final-c` job states | evidence | 42 `needs_review`, 14 `awaiting_plan_review`, 1 `completed` |

### Qwen admission risk (code or contract mismatch, proof, no change made)

`validate_route_profile` (`wp8_evaluation.py:781-784`) requires a Qwen base profile to send no reference images (`max_reference_images == 0`), but the fresh bound Qwen Images-Edit evidence (`runs/r2-final/20261004-191554/qwen-images-edit/`) was recorded with `max_reference_images: 2`. A refs-0 variant fails composition (`it was recorded with other binding settings`). Therefore `admit-qwen` is expected to refuse `qwen_profile_invalid` and close the Qwen rows `not_run`, unless the PM supplies a Qwen reference profile flow or accepts that outcome (`wp8-qwen.local.yaml` keeps the evidence-valid 2). Not yet run.

### Pending review requests (the plan and fork gate)

26 fork requests in `runs/r2-editor-comparison/wp8-final-c/review-requests/<row_slug>.fork.json` (rows: main C01, C03, C04, C06, C07, C10, C12 and diagnostic vi-mug, json-lake, zh-mug, xml-umbrella, tags-mug, each for SDXL and FLUX, plus cancel_probe C03 for SDXL and FLUX). Rows for C02, C05, C08, C09, C11, C13, C14 have plan receipts but no fork request (reason not inspected by me; C02 and C05 are the placement cases whose grounding is a later gate; see `plan/` and the row receipts). No deadline is stored in the request; the binding deadline is the parent job's `deadline_at` (2026-10-05T23:11Z earliest).

- Packet path (reviewer writes): `runs/r2-editor-comparison/wp8-final-c/review/<row_slug>.fork.json`, schema `correction-reviewed-fork-v1` (`ReviewedForkPacketFile`, `correction_review_operator.py:292`): `fork_confirmed`, `reviewed_plan_confirmed`, `rights_confirmed`, then every identity echoed from the request (`lineage_id`, `parent_job_id`, `parent_actor_id`, `parent_expected_etag`, `parent_evidence_sha256`, `child_job_id`, `child_output_dir`, `child_idempotency_key`, `explicit_reference_ids`, `reference_bundle_path`, `service_id`, `capability_id`), `plan_source` (only `stronger_model_simulation` is allowed), `planner_provider_id`, `planner_model_id`, `reviewer_id`, `reviewed_at` (timezone-aware), and `reviewed_plan` (the plan object). Parent evidence is `plan/plan--<unit>.evidence.json` and `plan/plan--<unit>.bundle.json`.
- Consuming command: `run-phase --phase fork --confirm-live` (below). It writes a `decision` request per row at `review-requests/<row_slug>.decision.json`; the reviewer then writes `review/<row_slug>.decision.json` (a `HumanPlanReview` payload), consumed by `execute --family sdxl|flux2_klein`.

```powershell
. .tmp\wp8-operator\wp8env.ps1; $wp8Run='runs/r2-editor-comparison/wp8-final-c'
& $wp8Python scripts/wp8_editor_comparison.py run-phase --project-root $wp8Root --run-root $wp8Run --phase fork --confirm-live
```

### not_run

fork, execute (SDXL, FLUX, Qwen), candidate-review, ground (V08), dilation, seal-families, admit-qwen, scoring, seal, report, delivery.

### Current status

REVIEWING (waiting on the PM plan and fork packets). BLOCKED on nothing technical.

### What was already done

Profiles built and evidence-valid for SDXL and FLUX; run `wp8-final-c` prepared and planned; all processes stopped.

### What the next agent must do

Author the 26 fork packets (PM), run the fork command above, author the decision packets for the rows it lists, then run `execute --family sdxl`, then `execute --family flux2_klein` (one at a time, 5 minute cool-down). Use `.tmp\wp8-operator\wp8env.ps1` and set `$wp8Run`. Start background live commands with a timeout of at least 7200000 ms.

### What must not be repeated

Do not use run ids `wp8-final` or `wp8-final-b`. Do not use a short background timeout for live phases. Do not regenerate the route profiles after prepare (a generated profile and a changed source stale the freeze).

### Round 2: fork phase (after PM filed 10 packets, decision 141)

Command: `run-phase --phase fork --confirm-live` on `wp8-final-c` (via the diagnostic wrapper; exit 0). Result: `forked` = 10 (C04, C06, vi-mug, xml-umbrella, tags-mug, each SDXL and FLUX), `refused` = [], `invalid` = []. Logs `.tmp/wp8-wp8-final-c/logs/fork-20261004T235829684888Z`. Ten decision requests written to `review-requests/<row>.decision.json`. Teardown: no llama-server, ports free, 0 MiB VRAM. The fork phase appends no row receipt; all 26 rows keep their `01-plan.json`.

Row record: the 10 forked rows are open at stage `plan` (C06, vi-mug, xml-umbrella, tags-mug: `plan_ready`; C04: `review`/`planning_requires_review`) awaiting a decision. The 16 rows with no packet (C01, C03, C07, C10, C12, zh-mug, json-lake, each SDXL and FLUX, plus cancel_probe C03 SDXL and FLUX; 14+2) stay open at `plan` with `review`/`planning_requires_review`; no child exists, no call spent. Per PM decision they close as `review` without candidate; the cancel_probe C03 rows have no child and are `not_run` (untrusted parent ledger), unless a later phase closes them.

Pending: 10 decision requests; reviewer file `runs/r2-editor-comparison/wp8-final-c/review/<row_slug>.decision.json`, a `HumanPlanReview` (`correction_review_operator.py:272`) with fields job_id, actor_id (`local-developer`), reviewer_id, expected_job_etag, expected_bundle_sha256, approved_plan_sha256, authorization_id, idempotency_key, service_id, capability_id, reviewed_at (tz-aware), support_evidence, expected_sam_provenance, editor_seed (20261003), reference_images (none). The request file lists each expected value. Deadline: each child inherits its parent's job deadline, 2026-10-05T23:11Z earliest (UTC; parents expire 23:11Z to 23:37Z).

Next command: `run-phase --phase execute --family sdxl --confirm-live` with a background timeout of at least 7200000 ms.

### Round 3 (final): SDXL execute, then stop (user decision 142)

PM filed 8 decision packets (C06, tags-mug, xml-umbrella, vi-mug, SDXL and FLUX; C04 held by PM because its plural `child` target stops `all_instances_not_authorized`, `support_assembly.py:578-581`). I ran `run-phase --phase execute --family sdxl --confirm-live` once. Decision 142 then said to finish SDXL and stop: FLUX, candidate-review, ground and later phases were NOT run on `wp8-final-c`.

Result: exit 1, `refused`, `InfrastructureStopError watchdog_triggered: watchdog telemetry_unavailable` (phase-stop receipt after job 029). Executed rows (2 debits, 2 of the 7 SDXL initial calls):

| Row | Receipt | Detail |
|---|---|---|
| `main--C06--N--sdxl-images-edit--off--initial--0px` | `execute`, `candidate_pending_review`, `candidate_review_required`, 1 generation | raw candidate `candidates/main--C06--N--sdxl-.../raw_candidate-b3dcb5ca430da220.png` (sha256 b3dcb5ca...), final report 11013f06...; watchdog 19 of 19 steps, generation 39.5 s, not triggered, baseline `calibrating` (first generation) |
| `diagnostic--vi-mug--N--sdxl-images-edit--off--initial--0px` | `execute`, `failed`, `watchdog_triggered`, 1 generation | no raw candidate; watchdog trigger `telemetry_unavailable` at 10.1 s elapsed, 0 steps, no telemetry generation; stored final report ccda6c11... |

Not executed (the phase stopped): SDXL xml-umbrella and tags-mug; all FLUX rows; C04 SDXL and FLUX (`review` / no candidate, per PM: plural target, residual); the 16 no-packet rows (`review` / no candidate, untrusted parent ledger; cancel_probe C03 `not_run`). Cause of the `telemetry_unavailable` stop is not diagnosed: the stored detail shows no step telemetry within about 10 s after dispatch for vi-mug although C06 telemetry worked; possibly telemetry lag after worker start or a code defect in the first-step window. Report it as a residual for the code round. Not retried (no retry rule).

Teardown: no llama, SAM or SDXL process, ports 8070/8100-8102 not listening, 0 MiB VRAM, no processes of mine running (the two foreign `python.exe` untouched). Only the 2 SDXL generations ran on GPU; nothing else.

Status of `wp8-final-c`: **preliminary evidence, superseded, not delivered**; `runs/r2-editor-comparison/wp8-final-c/SUPERSEDED.txt` records this (a plain file I added in the run root). Runs `wp8-final` and `wp8-final-b` are likewise aborted evidence. Nothing deleted under `runs/`.

Cleanup: removed my scratch under `.tmp/wp8-operator` (probe scripts, diagnostic outputs, cache dirs) and harness-owned empty `.tmp/wp8-plan-*`, `.tmp/wp8-wp8-wp8-final-c-*` and `.tmp/wp8-operator-*` dirs: about 17 KB (scratch was small). Kept: `wp8env.ps1`, `wp8_derive_route_profiles.py`, `wp8_diag_wrapper.py`, the cited `planc/fork/exec-sdxl` outputs, PM's `fork-drafts`/`decision-drafts` (not mine), and the harness log dirs `.tmp/wp8-wp8-final*` (the stop evidence). The generated `configs/evaluation/wp8-wp8-final*.local.yaml` profiles stay (ignored; they bind the evidence). Note the profile `configs/evaluation/wp8*.local.yaml` files must be regenerated or reviewed for the rerun (a new run id writes new generated profiles).

Current status: DONE for this attempt, superseded; WP8 rerun from `prepare` with a new run id after the code changes.

What was already done: prepare, plan (57 units), fork (10 children), SDXL execute for C06 (candidate pending review) and vi-mug (watchdog stop).

What the next agent must do: after the code changes, rerun from `prepare` on a new run id using `.tmp\wp8-operator\wp8env.ps1` and the derive script (it already encodes permission ceilings, `job_timeout_seconds` 86400 and route isolation; set Qwen references per the new 0-reference requalification). Preflight the suite permissions and the first-step telemetry window before the first live execute. Start live commands with a background timeout of at least 7200000 ms.

What must not be repeated: run ids `wp8-final`, `wp8-final-b`, `wp8-final-c`; a short background timeout; regenerating route profiles after prepare; retrying the vi-mug row inside `wp8-final-c`.

Lessons learned: (4) a first generation after a long idle can lose its step telemetry window; capture the worker log timestamps before calling it a defect. (5) The reviewer cannot see plural-target and untrusted-ledger refusals until after the plan; run an offline ledger and support preview before filing packets (the PM is adding this).

### Lessons learned

1. A suite whose cases request pose, layout or global permissions needs matching deployment ceilings in the WP8 route profiles; the service reports one opaque 422 for every submission error. Prevention: preflight `_validate_request_policy` against every unit request before the first live plan.
2. A fork inherits the parent job deadline; set `job_timeout_seconds` to the schema ceiling for human-review runs before planning.
3. Set the background timeout for live phases at or above the phase bound; a killed harness leaves a `job-begin` without `job-end`.
