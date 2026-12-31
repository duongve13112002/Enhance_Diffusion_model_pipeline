> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R2 final GPU batch, phase D: WP8 rerun from prepare (user decision 142)

## Assignment

- **Host and agent:** Claude Code, `sonnet-implementer-medium` (`claude-sonnet-5-5`, effort medium). Skills: `config-audit`, `gpu-live-run` and `handoff-report`.
- **Difficulty:** medium. This is the documented WP8 operator sequence from phase C, with three additions:
  - the support-preview phase;
  - reviewed ledger replacement forks;
  - an owned `sam3-serve`.
- **Authorization:**
  - Decision 142 says to rerun WP8 from prepare after the fixes.
  - Decisions 121, 127, 131 and 141 allow the unattended GPU batch, Qwen at the end of the batch, and PM review of every gate.
  - Resource rules: one heavy job at a time, about 5 minutes of cool-down, and at least about 17.5 GB of free RAM.
- **Start only after** the PM confirms that the single requalification batch (`tasks/R2_QWEN_IMAGE_BASE_REQUAL_TASK.md`) is bound and that both evidence checkers exit 0 on `main`.

## What changed since phase C

- **`wp8-final-c` is superseded.** It is preliminary and has `SUPERSEDED.txt`. Do not reuse the run ids `wp8-final`, `wp8-final-b` or `wp8-final-c`. Use **`wp8-final-d`**.
- **Plural support preview (A + C)** is merged (`70fee65`).
  - WP8 runs `support-preview` between `fork` and `execute`.
  - The PM reviews each preview and approves the exact candidate set, plus an envelope where the edit is an interaction.
  - The refusal before debit is now fail-closed.
- **Reviewed ledger replacement** is merged (`4073166`).
  - Untrusted-ledger parents can now get a v2 fork packet with a reviewed ledger proposal.
  - Qwen-first proof is required.
  - The PM authors these packets: the 16 rows that closed as `review` in phase C, which are C01, C03 (main and cancel), C07, C10, C12, zh-mug and json-lake.
- **WP8 owns `sam3-serve`** in every route (`56bc795`), with a fail-closed loopback-dependency preflight.
- **The watchdog** now reports the real support-stage stop reason (`f7d87a7`).
- **Qwen-Image** has a refs-0 base route from the requalification batch, so `admit-qwen` can admit it.

## Inputs

- **`main`:** the commit the PM names after the requalification batch. Record it, and require a clean `git diff --quiet HEAD -- src scripts configs`.
- **Procedure:** `tests/CPU_GPU_TEST_PLAN.md`, section "WP8 editor comparison operator run", including the new support-preview step. Run the commands exactly, one at a time, inspecting each receipt.
- **Contracts:**
  - `docs/architecture.md`;
  - `docs/note/R2-plural-support-preview.md`;
  - `docs/note/N054-reviewed-ledger-admission.md`;
  - `docs/upstream-integration.md` (reviewed ledger replacement, F4 placement review operator).
- **Local profiles:**
  - Regenerate the ignored `configs/evaluation/wp8-*.local.yaml` files and `wp8.local.yaml` from the newly bound `configs/dev.yaml` and the updated tracked example, using `.tmp/wp8-operator/wp8_derive_route_profiles.py`.
  - Keep the phase-C evaluation-only deviations that decision 142 accepted: pose, layout and global ceilings open, cloud off, `job_timeout_seconds` 86400.
  - Carry the `correction.support_preview` block and the owned `sam3-serve` through to every route.
  - Record every value in the Configuration audit.

## Scope

1. **Preflight** per the gpu-live-run skill: baseline VRAM, processes and ports.
2. Run **`prepare`**, then **`run-phase plan`**.
3. **Review gates.** Stop and hand back to the PM at every gate that needs a reviewer-authored packet or decision:
   - the fork packets, both v1 plan-only and v2 ledger proposals;
   - the support-preview approvals;
   - the candidate review;
   - the V08 grounding annotations.

   Each hand-back lists every pending request with its path, its deadline and the exact consuming command. Never author, confirm or approve a review decision yourself.
4. **After each PM resume:**
   1. `fork`, then `support-preview`;
   2. `execute --family sdxl`, then `--family flux2_klein`;
   3. `candidate-review`, then `ground`;
   4. dilation, if eligible;
   5. `seal-families`;
   6. `admit-qwen` and the Qwen phases.
5. **Scoring** belongs to a Codex Sol scorer arranged by the PM. Hand back the candidate list and the import format.
6. **After score import:** `seal`, `validate`, `select-pm-sample`, the PM score import, and `report`. The PM publishes the private artifact and runs `record-delivery`.

## Rules

- Follow the same "Common rules" as `tasks/R2_FINAL_GPU_PHASE_B_TASK.md`:
  - use the project environment; no installs or downloads;
  - secrets are never opened, listed or printed;
  - no source, test or contract change; report code defects with proof;
  - storage stays under the project root;
  - you own and tear down every process you start;
  - no git commits;
  - keep heat down;
  - never ask the user.
- Run outputs go under `runs/r2-editor-comparison/wp8-final-d/`. Scratch goes under `.tmp/wp8-operator/` and is deleted at the end, except the PM's draft and helper files.
- `approved_scope` in `configs/dev.yaml` is not yours to change. The PM decides it after the V08 grounding gate (decision 124b).

## Acceptance criteria

- Every phase result is recorded truthfully: success, refusal or stop with its reason code, or `not_run` with its reason.
- `run_accounting`, `scoring`, `lifecycle` and `delivery` stay separate gates.
- No process you started is still running, no port is held, and VRAM is back at baseline after each family.

## Configuration impact

- **Touched:** only the ignored local profiles, derived from the tracked example and `configs/dev.yaml`.
- **Schema:** `r2-wp8-settings-v1`, plus the `correction.support_preview` settings in `src/image_correction/config.py`.
- **Tracked profiles:** none.

## Required handoff

Append "Attempt 1" (and later rounds) to this file and write a one-page copy to `.tmp/final-gpu-d-final.md`. Each round gives:
- the result;
- a checks table;
- the pending review requests;
- the Configuration audit;
- the not_run items;
- the four labels.

## Attempt 1 (round 1: prepare and plan; stopped at the fork review gate)

Host and model: Claude Code, `sonnet-implementer-medium` (`claude-sonnet-5-5`, effort medium). Main `fb9271d`; `git diff --quiet HEAD -- src scripts configs` clean before and after (the regenerated profiles are ignored files).

### Result

`prepare` and `run-phase plan` succeeded for run **`wp8-final-d`** (`runs/r2-editor-comparison/wp8-final-d/`): 130 rows, freeze sha256 `1d19914688ddbac0c9a99adada458bd0820b9a6d898cda2cf4d03e5589baf877`, 57 planning units planned, 26 fork requests written for 12 parent jobs, no generation debit, no editor call, no stop receipt. Plan phases ran as three `job-begin`/`job-end` pairs (001-006). The plan phase took about 35 minutes of wall clock (17:55-18:30), including the harness cool-downs between jobs. Exit 0 for both commands. Teardown: no python or listener on 8070/8090/8100-8102 remained, VRAM 0 MiB (baseline 0 MiB). Pre-existing PIDs 4532, 39768 and 24072 were not running at the start, so none was touched.

### Preflight

| Item | Result |
|---|---|
| VRAM baseline | RTX 5070 Laptop, 0 MiB used |
| Free RAM | 19.47 GB (need 17.5 GB) |
| Cool-down | last GPU run 17:25:50, plan started 17:55 (about 30 min) |
| Listeners | none on 8070, 8090, 8100-8102 |
| `doctor --config configs/dev.yaml` | status ok |
| `check_evidence_composition.py` on the three route profiles | failures 0, exit 0 |
| `prepare` | accepted all route profiles |

### Profiles regenerated (ignored, local)

- `.tmp/wp8-operator/wp8_derive_route_profiles.py` rewrote `configs/evaluation/wp8-{sdxl,flux2,qwen}.local.yaml` from the bound `configs/dev.yaml`. Each now carries `correction.support_preview` (`envelope_dilation_px` 8, `max_envelope_fraction` 0.4, `max_plural_candidates` 8, `preview_max_side` 256, `expected_external_sam_provenance` null). The Qwen profile binds the WP8-ID refs-0 report `runs/r2-final/20261005-071500/qwen-wp8-images-edit/images-edit-capability.json` (sha256 `91a2a8d3...f5701`).
- New helper `.tmp/wp8-operator/wp8_make_local_settings.py` rewrote `configs/evaluation/wp8.local.yaml` from the updated example with asserted single replacements: decision 131 include mode, Qwen route profile and owned services (`editor-serve` 8102, `sam3-serve` 8090, `correction-serve` 8070), `qwen_image_2_1` phase cap, `max_generation_invocations` 55, FLUX `reference_profile` null (no fresh FLUX reference evidence). The `sam3-serve` entry that the tracked example now has in the SDXL and FLUX routes was kept.

### Configuration audit

| Operational value | Configuration path | Validation | Profile | Evidence | Literal class |
|---|---|---|---|---|---|
| Qwen include mode, decision 131 | `wp8.local.yaml` `qwen_mode`, `authority.qwen_selection_decision` | `WP8Settings.cross_checks` | `wp8.local.yaml` | `prepare` accepted | configurable |
| Phase and invocation caps | `budget.phase_caps.qwen_image_2_1`, `max_generation_invocations` 55 | `WP8Settings` | `wp8.local.yaml` | `prepare`; freeze `call_sheet.total` 53 | configurable |
| Route profile paths and owned services (incl. `sam3-serve`) | `routes[*].runtime_profile`, `owned_services` | `validate_route_profile`, loopback-dependency preflight | `wp8.local.yaml`, three route profiles | `prepare` accepted | configurable |
| FLUX reference profile | `routes[1].reference_profile: null` | route shape | `wp8.local.yaml` | freeze `reference_runnable` all false | configurable |
| Support preview | `correction.support_preview.*` | `config.py` schema | three route profiles, from `dev.yaml` | composition checker 0 failures | configurable |
| Qwen refs-0 evidence | `editor.openai_images_routes.qwen-image-images-edit.capability_evidence_*` | evidence composition | `wp8-qwen.local.yaml` | composition checker OK (`openai_images_edit_probe_v6`) | artifact-bound |
| Deployment permission ceilings | `policy.allow_pose/layout/global` true, cloud off (phase C deviation, decision 142) | `_validate_request_policy` | route profiles | plan reached all 57 units | configurable |
| Job deadline | `correction.service.job_timeout_seconds` 86400 | schema ceiling | route profiles | parent deadlines 2026-10-06 10:56-10:59Z | configurable |
| Qwen candidate stage | `candidate_timeout_seconds` 1400 | `RuntimeSettings` cross-check | `wp8-qwen.local.yaml` | loads | configurable |

No source, test or contract file changed. Scratch scripts have test-only literals.

### Checks

| Check | Label | Result |
|---|---|---|
| doctor, composition checker, `prepare`, `plan` | GPU live (plan: Qwen VLM and SAM planning calls, no editor) | pass, exit 0 |
| Planned unit receipts | GPU live | 57 of 57 |
| Teardown and VRAM | GPU live | clean, 0 MiB |
| Pending requests table (`.tmp/wp8-operator/pending-d.json`) | read-only store and evidence read | 12 parents, 26 rows; parent ETags match the store |

### Pending review requests (26 rows, 12 parents)

All requests are `runs/r2-editor-comparison/wp8-final-d/review-requests/<row_slug>.fork.json`. The reviewer writes the packet to the request's `packet_path`, `runs/r2-editor-comparison/wp8-final-d/review/<row_slug>.fork.json`. The consuming command for all of them is:

`& $wp8Python scripts/wp8_editor_comparison.py run-phase --project-root $wp8Root --run-root runs/r2-editor-comparison/wp8-final-d --phase fork --confirm-live`

Deadlines are the parents' `deadline_at` in the job store (read-only), all on 2026-10-06 UTC. Row slugs are `main--<case>--N--{sdxl-images-edit,flux2-klein-images-edit}--off--initial--0px` and `diagnostic--<case>--N--...` (C03 also has `cancel_probe--C03--N--...`).

**Trusted parent ledger (v1 `correction-reviewed-fork-v1`, plan-only), 5 parents, 10 rows**

| Parent unit | Rows | Allowed plan sources | Parent state | Deadline (UTC) |
|---|---|---|---|---|
| C04 | main SDXL, FLUX | `stronger_model_simulation` | needs_review / planning_requires_review | 10-06 10:57:10 |
| C06 | main SDXL, FLUX | `qwen_live_parent`, `reviewer_corrected` | awaiting_plan_review | 10-06 10:57:29 |
| vi-mug | diagnostic SDXL, FLUX | `qwen_live_parent`, `reviewer_corrected` | awaiting_plan_review | 10-06 10:58:44 |
| xml-umbrella | diagnostic SDXL, FLUX | `qwen_live_parent`, `reviewer_corrected` | awaiting_plan_review | 10-06 10:59:10 |
| tags-mug | diagnostic SDXL, FLUX | `qwen_live_parent`, `reviewer_corrected` | awaiting_plan_review | 10-06 10:59:21 |

**Untrusted parent ledger (v2 `correction-reviewed-fork-v2`, reviewed-ledger proposal), 7 parents, 16 rows**

Allowed sources for plan and ledger are `stronger_model_simulation`, `reviewer_corrected`. Every Qwen attempt used `qwen35-2b`. Ledger path is `runs/r2-editor-comparison/wp8-final-d/plan/<unit>.evidence.json` (key `ledger`); the unit ID is in the table.

| Unit (rows) | Prompt (verbatim) | Prompt format | Qwen attempts (kind: outcome, failure code) | Diagnostics | Ledger | Deadline (UTC) |
|---|---|---|---|---|---|---|
| `plan--sprint4-c01-c14--C01` (main SDXL, FLUX) | A portrait of a uniformed person wearing a peaked cap with the approved gold circular eight-ray sun emblem centered on the cap front. | natural_language | normal: incomplete_coverage; repair: incomplete_coverage; no Qwen failure code | planner_segment_not_atomic, trusted_ledger_incomplete | needs_review, 1 requirement | 10-06 10:56:06 |
| `plan--sprint4-c01-c14--C03` (main and cancel_probe, SDXL, FLUX: 4 rows) | `{"scene":"mountain lake","requirement":"mountains reflected clearly in the lake"}` | json | normal and repair: incomplete_coverage | planner_segment_not_atomic, trusted_ledger_incomplete | needs_review, 2 requirements | 10-06 10:57:03 |
| `plan--sprint4-c01-c14--C07` (main SDXL, FLUX) | `{"subject":"person","object":"umbrella","relation":"person holding the umbrella handle"}` | json | normal and repair: incomplete_coverage | planner_segment_not_atomic, trusted_ledger_incomplete | needs_review, 3 requirements | 10-06 10:57:41 |
| `plan--sprint4-c01-c14--C10` (main SDXL, FLUX) | `{"group":"exactly eight adults","edits":[{"target":"far-left light-gray shirt","color":"navy"},{"target":"far-right light-gray shirt","color":"red"}],"preserve":"the six middle people and their clothing"}` | json | normal and repair: schema_failure (payload_validation, `binding_target_kind`) | structured_semantics_unresolved, trusted_ledger_incomplete | needs_review, 0 requirements | 10-06 10:58:04 |
| `plan--sprint4-c01-c14--C12` (main SDXL, FLUX) | `portrait, peaked_cap, centered_gold_eight_ray_sun_emblem, preserve_face` | tags | normal and repair: incomplete_coverage | planner_segment_not_atomic, trusted_ledger_incomplete | needs_review, 4 requirements | 10-06 10:58:21 |
| `plan--wp9-diagnostic--json-lake` (diagnostic SDXL, FLUX) | `{"scene":"white house by a mountain lake","weather":"snowy winter day"}` | not recorded (schema 0.5 request; the text is JSON-shaped) | normal: succeeded (single attempt) | none recorded | status needs_review, coverage needs_review, 2 requirements | 10-06 10:58:58 |
| `plan--wp9-diagnostic--zh-mug` (diagnostic SDXL, FLUX) | 一个蓝色的陶瓷杯子放在木桌上。 | not recorded (schema 0.5 request; natural language text) | normal and repair: incomplete_coverage | planner_segment_not_atomic, trusted_ledger_incomplete | needs_review, 1 requirement | 10-06 10:59:02 |

Same row set as phase C. Rows without a fork request (no generation phase): C02, C05, C08, C09, C11, C13, C14.

### not_run

- `fork`, `support-preview`, `execute` (SDXL, FLUX, Qwen), `candidate-review`, `ground`, dilation, `seal-families`, `admit-qwen`, scoring, `seal`, `validate`, `select-pm-sample`, `report`, delivery: waiting on the PM gates above.
- Cancel probe and W (reference) rows: reference rows close `reference_evidence_stale` (FLUX reference profile null); not touched this round.

### Four labels

- **Current status:** REVIEWING (blocked on the PM's fork packets). `wp8-final-d` is planned and frozen; nothing is running.
- **What was already done:** profiles regenerated; `prepare` and `plan` done; 26 requests written; all processes and ports stopped, VRAM 0 MiB.
- **What the next agent must do:** the PM files 26 packets (v1 for 10 rows, v2 for 16) before the deadlines, then the operator runs `fork`, then `support-preview`, and stops for the plan and envelope approvals (v3 decisions), then `execute --family sdxl` and `--family flux2_klein`, `candidate-review`, `ground`, and so on per the brief. Allow the harness cool-down and at least about 17.5 GB of free RAM before each heavy phase.
- **What must not be repeated:** do not rerun `prepare` or `plan` for `wp8-final-d`, and do not reuse the ids `wp8-final`, `wp8-final-b`, `wp8-final-c`. Do not edit the PM drafts in `.tmp/wp8-operator/fork-drafts/` or `decision-drafts/`; they were drafted against `wp8-final-c` bytes (parent job IDs, ETags and digests differ in `wp8-final-d`).

### Lessons

- The Bash tool failed with `ENAMETOOLONG` in this session. PowerShell worked, and `Wait-Process -Timeout` served as the poll (a foreground `Start-Sleep` is blocked).

## PM fork-gate review (2026-10-05, decision 141)

- **Drafts.** An Opus 5.5 agent drafted all 26 packets: v1 for the 5 trusted parents and v2 reviewed-ledger proposals for the 7 untrusted ones. The simulating model is `claude-opus-5-5`. Every draft was validated read-only against the real operator chain, steps 1-12 (`.tmp/wp8-operator/fork-drafts-d/REVIEW_SHEET.md`).
- **PM review.** The PM read the whole review sheet: each source observation, simulated ledger, plan edit and permission. **All 26 packets are approved and filed.** Each was copied byte for byte to `review/`; the PM checked that all 26 hashes match.
- **Judgements:**
  - **C01:** the requirement "with the approved" (identity) stays bound to the add edit. Without a reference the editor invents the design, so candidate review and scoring must record identity as unverified. The W row stays `not_run` (no FLUX reference profile).
  - **C04:** filed even though support-preview will likely refuse with `envelope_area_fraction_exceeded` (estimated 0.42-0.47 > 0.4) before any debit. That refusal is a truthful A+C result. The 0.4 bound is not raised.
  - **C07:** filed. An `interaction` edit gets the reviewed envelope (hull + 8 px) under the layout permission, which covers the arm path between the masks.
  - **json-lake:** filed as a diagnostic. A local snow edit only approximates the global "snowy winter day" requirement, and policy forbids a global edit; no permission is expanded. A `tree` `all` result with more than 8 candidates refuses before any debit.
  - **C10 and the C01/C12 boxes:** the ROI and host boxes are checked against the accepted SAM candidates at the support-preview gate.
- **Next.** The operator runs `fork`, then `support-preview`, and stops at the preview approval gate.

## Attempt 1 (round 2: fork and support preview; stopped at the support-preview approval gate)

Host and model as in round 1. HEAD is now `f51b58b` (the PM's packet commit); `git diff --quiet HEAD -- src scripts configs` was clean. The run's freeze still records `git_head` `fb9271d`; the harness accepted both phases against the frozen implementation hashes.

### Result

| Phase | Command | Result |
|---|---|---|
| Preflight | nvidia-smi, free RAM, listeners, processes | 0 MiB VRAM, 19.44 GB free RAM, no python and no listener on 8070/8090/8100-8102; 26 packets present in `review/`; last GPU use 18:30, fork started 18:51 |
| `fork` | `run-phase --phase fork --confirm-live` | exit 0. **26 of 26 accepted, `refused` empty, `invalid` empty.** No refusal code on any row. Child fork records are in `runs/r2-editor-comparison/wp8-final-d/forks/<row_slug>.json` |
| `support-preview` | `run-phase --phase support-preview --confirm-live` | exit 0. **26 of 26 previewed, `refused` empty, `failure_reasons` empty.** Phase receipts run through 110, SAM owned by the harness (`transformers_sam3`, `facebook/sam3` revision `3c879f39826c281e95690f02c7821c4de09afae7`, cuda, bfloat16, transformers 5.17.0). No generation debit, no editor started |
| Teardown | after each phase | no python process, no listener, VRAM 0 MiB (baseline 0 MiB) |

A preview `reason_code` is a hint recorded in the preview bundle for the reviewer; the phase itself did not refuse any row. No row has an approved envelope, so no row has an envelope area fraction (an envelope exists only after approval). C04 carries `envelope_area_fraction_exceeded`, so its envelope was not built (the profile bound `max_envelope_fraction` is 0.4, `envelope_dilation_px` 8).

### Per-row approval material

Per row (all 26 rows have a decision request; SDXL and FLUX rows of the same case have identical SAM results and candidate IDs):

- Decision request: `runs/r2-editor-comparison/wp8-final-d/review-requests/<row_slug>.decision.json`
- Decision file the reviewer writes: `runs/r2-editor-comparison/wp8-final-d/review/<row_slug>.decision.json`. Format `correction-operator-review-v3` (the v1 draft layout in `.tmp/wp8-operator/decision-drafts/` plus the exact region candidate set and approved envelope digest; legacy schemas refuse these fields). Bound fields (`job_id`, `expected_job_etag`, `expected_bundle_sha256`, `approved_plan_sha256`, `authorization_id`, `idempotency_key`, `capability_id`, `config_sha256`, `editor_seed`) are in the request and the table `.tmp/wp8-operator/previews-d.json`.
- Preview bundle (canonical JSON with base64 mask and overlay PNGs): the request's `support_preview.preview_path`, `runs/r2-editor-comparison/wp8-final-d/store/artifacts/<job_id>/support_preview-<sha256>.blob` (digest verified against the request).
- Overlay as materialized by the harness: `runs/r2-editor-comparison/wp8-final-d/support-previews/<row_slug>/<region index>.png` (256 px preview). Full-size (1536x1024) overlay and masks decoded from the bundle with sha256 verified, by the read-only helper `.tmp/wp8-operator/summarize_previews_d.py`: `.tmp/wp8-operator/support-masks/<row_slug>/<region_id>.overlay.png` and `.../<candidate_id>.png`.
- Deadline (the child job `deadline_at`, 2026-10-06 UTC): C01 11:51:07-:13, C03 11:51:18-:23, C04 11:51:28-:32, C07 11:51:47-:52, C10 11:51:57-12:02 (11:52:02), C12 11:52:07-:13, vi-mug 11:52:17-:23, zh-mug 11:52:37-:42, json-lake 11:52:28-:32, xml-umbrella 11:52:46-:52, tags-mug 11:52:57-11:53:01, cancel_probe C03 11:53:06-:12. Exact values per row are in `previews-d.json`.
- Consuming command: `& $wp8Python scripts/wp8_editor_comparison.py run-phase --project-root $wp8Root --run-root runs/r2-editor-comparison/wp8-final-d --phase execute --family sdxl --confirm-live` (then `--family flux2_klein`).

| Case (rows) | Region: candidates (score, area px of 1,572,864) | Preview reason code | Envelope |
|---|---|---|---|
| C01 (SDXL, FLUX) | `region_cap`: 0 candidates | `sam_no_candidates` | none |
| C12 (SDXL, FLUX) | `region_cap`: 0 candidates | `sam_no_candidates` | none |
| C03 and cancel_probe C03 (4 rows) | `region_lake`: 2: `-0000-009104207207` (0.82, 362138), `-0001-1072d9330801` (0.55, 18045) | `sam_review_required` | none |
| C04 (SDXL, FLUX) | `region_children`: 3: `-0000-0fb891a14556` (0.98, 137023), `-0001-5a77ed6e021a` (0.98, 140357), `-0002-3144b309b471` (0.98, 159162) | **`envelope_area_fraction_exceeded`** | not built |
| C06 (SDXL, FLUX) | no region (global edit, no SAM query) | none | none |
| C07 (SDXL, FLUX) | `region_woman`: 2: `-0000-0ca3adc533a9` (0.98, 165424), `-0001-7deccaac7730` (0.54, 2119); `region_umbrella`: 1: `-0000-80c52a597b6c` (0.98, 94106) | `sam_review_required` (woman); none (umbrella) | none |
| C10 (SDXL, FLUX) | `region_left_shirt`: 2: `-0000-dcf86e1c0595` (0.98, 62003), `-0001-c3b739454a4a` (0.98, 57760); `region_right_shirt`: 2: `-0000-e2cb7680a65b` (0.99, 62125), `-0001-229f937881f6` (0.99, 57764) | `sam_review_required` (both) | none |
| json-lake (SDXL, FLUX) | `region_lawn`: 1 (0.91, 55190); `region_trees`: 6 (0.96, 42984), (0.94, 66528), (0.93, 7975), (0.93, 17607), (0.78, 12184), (0.77, 19856) | none | none |
| vi-mug (SDXL, FLUX) | `region_target_0`: 1 (0.95, 321874) | none | none |
| zh-mug (SDXL, FLUX) | `region_mug`: 1 (0.98, 321957) | none | none |
| xml-umbrella (SDXL, FLUX) | `region_target_0`: 1 (0.98, 94117) | none | none |
| tags-mug (SDXL, FLUX) | `region_target_0`: 1 (0.96, 34186) | none | none |

Candidate IDs are `<region_id>-<index>-<mask sha prefix>`; the full IDs and mask paths are in `previews-d.json` (`regions[].candidates[]`). The plural limit is 8 (`max_plural_candidates`); no row exceeds it, so no `plural_candidate_limit_exceeded`.

Observations for the PM (not decisions): vi-mug (20.5 percent of the frame) and zh-mug (20.5 percent) masks are large; C03 and C07 woman each have a second, much smaller candidate; C10 has two near-identical candidates per shirt; C01 and C12 found no cap, so there is no support to approve; C06 needs no support decision beyond the plan.

### Configuration audit

No new configuration value this round. Profiles, settings and the freeze are unchanged from round 1. The helpers are scratch scripts with test-only literals. No source, test or contract file changed.

### not_run

- Decisions, `execute` (SDXL, FLUX, Qwen), `candidate-review`, `ground`, dilation, `seal-families`, `admit-qwen`, scoring, `seal`, `validate`, `select-pm-sample`, `report`, delivery.

### Four labels

- **Current status:** REVIEWING, blocked on the PM's 26 support-preview decisions. Nothing is running.
- **What was already done:** fork accepted 26 of 26; support preview 26 of 26; previews and masks extracted for review; services stopped, VRAM 0 MiB.
- **What the next agent must do:** the PM writes the v3 decisions to `review/<row_slug>.decision.json` before the deadlines (11:51Z onward on 2026-10-06, about 23 hours after this round), then run `execute --family sdxl`, then `--family flux2_klein`, with the cool-down and free-RAM wait before each, then `candidate-review` and `ground`.
- **What must not be repeated:** do not rerun `fork` or `support-preview` (both done and receipt-bound), and do not rerun `prepare` or `plan`. Do not hand-edit anything under `forks/`, `support-previews/` or `store/`.

## Attempt 1 (round 3: execute; stopped at the candidate-review gate)

Host and model as before. HEAD is now `cdc9744`; `git diff --quiet HEAD -- src scripts configs` was clean. The 12 PM decisions were present in `review/` (5 cases, both families). Harness cool-down and free-RAM waits applied before each heavy job.

### Result

| Step | Command | Result |
|---|---|---|
| Preflight | nvidia-smi, RAM, listeners, processes | 0 MiB VRAM, 19.01 GB free RAM, no python, no listener on 8070/8090/8100-8102; last GPU use 19:06 (14 minutes earlier) |
| SDXL | `run-phase --phase execute --family sdxl --confirm-live` | exit 0, 12 rows, `invalid` empty, `recovered` empty, about 37 minutes (19:20-19:57 local) |
| Cool-down | | 5 minutes 15 s (19:57:31 to 20:02:45) before FLUX |
| FLUX | `run-phase --phase execute --family flux2_klein --confirm-live` | exit 0, 12 rows, `invalid` and `recovered` empty, about 44 minutes (20:03-20:46) |
| Teardown | after each family | no python, no listener, VRAM 0 MiB (baseline 0 MiB). The resource sampler I started stopped itself |

No stop receipt, no `phase-stop`, no watchdog trigger on any generation row. The only watchdog trigger is the intended `cancel_probe` on the two C03 probe rows.

### Outcomes per row (identical for SDXL and FLUX)

| Rows | Outcome | Reason code |
|---|---|---|
| C03, C06, C07, C10, zh-mug (10 rows, 5 per family) | `candidate_pending_review` | `candidate_review_required` |
| cancel_probe C03 (SDXL, FLUX) | `cancelled` | `cancellation_acknowledged` |
| C01, C04, C12, json-lake, vi-mug, tags-mug, xml-umbrella (14 rows) | `decision_absent` | expected, no PM decision filed (the codec defect for the plural four, declines for C01, C12, C04) |

### Candidates, durations, peaks

Paths are under `runs/r2-editor-comparison/wp8-final-d/candidates/<row_slug>/`; full paths, watchdog fields and release data for every row are in `.tmp/wp8-operator/exec-d.json`, and each row's receipt is `receipts/<row_slug>/02-execute.json`. Steps are completed/total. Candidate seconds is the editor stage; total is the whole row job. Peak VRAM is board memory (whole GPU) and RSS is the summed working set of all python processes, both from my 5-second sampler (`.tmp/wp8-operator/flux-resources-d.csv`), which ran for the FLUX family only. SDXL peaks are `not_run` (not sampled; the harness receipt records only the post-teardown delta, 0 MiB).

| Row (case, family) | Raw candidate | Final (composite) candidate | Steps | Candidate / total | Peak VRAM / RSS |
|---|---|---|---|---|---|
| C03 SDXL | `raw_candidate-6ff23fcfe9f9329d.png` | `composite_candidate-f598e569d96934f9.png` | 19/19 | 60 / 160 s | not sampled |
| C03 FLUX | `raw_candidate-e32956b9664f7da8.png` | `composite_candidate-71eb430c81bbbecf.png` | 4/4 | 81 / 132 s | 3546 MiB / 3707 MB |
| C06 SDXL | `raw_candidate-b3dcb5ca430da220.png` | none (global edit, no support mask) | 19/19 | 54 / 115 s | not sampled |
| C06 FLUX | `raw_candidate-a6224db3f558b432.png` | none | 4/4 | 73 / 174 s | 3556 MiB / 3990 MB |
| C07 SDXL | `raw_candidate-e22bb9f46d775091.png` | `composite_candidate-0cd1889fca2dd73d.png` | 19/19 | 60 / 118 s | not sampled |
| C07 FLUX | `raw_candidate-896cb19b8daf50d0.png` | `composite_candidate-d89dae1d5c0fc50d.png` | 4/4 | 78 / 129 s | 3540 MiB / 3769 MB |
| C10 SDXL | `raw_candidate-eb00190eaf0bda39.png` | `composite_candidate-2b41283d32c66aae.png` | 19/19 | 59 / 118 s | not sampled |
| C10 FLUX | `raw_candidate-99ee9c18d8a8de97.png` | `composite_candidate-760e097477cede6f.png` | 4/4 | 88 / 140 s | 3546 MiB / 5781 MB |
| zh-mug SDXL | `raw_candidate-69153731b8f73a8c.png` | `composite_candidate-aff13a9cc022714a.png` | 19/19 | 56 / 115 s | not sampled |
| zh-mug FLUX | `raw_candidate-3bbccd7796c4da0b.png` | `composite_candidate-0c93333e80a5fc40.png` | 4/4 | 76 / 127 s | 3546 MiB / 3698 MB |
| cancel_probe C03 SDXL | none | none | 2/19 at cancel | 28 / 87 s; cancel acknowledged in 1.48 s | not sampled |
| cancel_probe C03 FLUX | none | none | 1/4 at cancel | 35 / 87 s | 3540 MiB / 3550 MB |

All 20 candidate files exist. Each candidate row also has a `final_report-*.json` and (rows with a mask) a `support_mask-*.png` beside it. Every row's `release` shows `resources_returned: true`, GPU delta 0 MiB. Every watchdog baseline is `calibrating` on the first generation of its family and `frozen` after (the cancel-probe rows), as designed for `first_generation_calibrates`.

### Harness or code defect check

No defect found this round. Checked and not defects:

- C06 has no composite candidate: it is a global edit with no support mask, so the deterministic composite does not apply. Its final image is the raw candidate. This is by design, not an editor-quality statement.
- The 14 `decision_absent` rows left no `02-execute.json` and no candidate, as the PM said; no stop or watchdog receipt exists for them.
- The earlier reproduced P1 (`parse_operator_review_decision` rejecting `plural_candidates` tuples) remains the cause for json-lake, vi-mug, tags-mug and xml-umbrella; I did not touch it.
- HEAD moved twice during the batch (`fb9271d` to `f51b58b` to `cdc9744`) while the run froze `fb9271d` implementation hashes; both phases still ran. This is a freeze-binding observation for the PM: if the PM's commits changed hashed `src` files, this run is not bound to the new code.

### Configuration audit

No new configuration value this round; profiles and freeze are unchanged. Helper scripts (`summarize_exec_d.py`, `sample_resources.ps1`) have test-only literals. No source, test or contract file changed.

### not_run

- `candidate-review`, `ground`, dilation, `seal-families`, `admit-qwen` and the Qwen phases, scoring, `seal`, `validate`, `select-pm-sample`, `report`, delivery.
- SDXL peak VRAM and RSS (not sampled; harness has no peak telemetry).
- The 14 `decision_absent` rows (no decision filed).

### Four labels

- **Current status:** REVIEWING at the candidate-review gate. Nothing is running; this run is the early smoke before `wp8-final-e`.
- **What was already done:** SDXL and FLUX execute finished with 10 candidates pending review and 2 cancel-probe rows cancelled; services stopped, VRAM 0 MiB.
- **What the next agent must do:** the PM reviews candidates and files the candidate-review decisions; then `run-phase --phase candidate-review --confirm-live` and `ground` per the brief (or the PM abandons `wp8-final-d` for `wp8-final-e` after the codec fix and requalification).
- **What must not be repeated:** do not rerun `execute` for `wp8-final-d` (receipts are chained and the generations are debited), and do not edit anything under `receipts/`, `candidates/` or `store/`.
