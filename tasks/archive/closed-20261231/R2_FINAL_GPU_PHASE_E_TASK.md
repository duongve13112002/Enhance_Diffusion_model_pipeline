> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R2 final GPU batch, phase E: WP8 rerun from prepare after the codec fix

## Assignment

- **Host and agent:** Claude Code, `sonnet-implementer-medium` (`claude-sonnet-5-5`, effort medium). Skills: `config-audit`, `gpu-live-run` and `handoff-report`.
- **Difficulty:** medium. Use the same documented operator sequence as phase D (`tasks/R2_FINAL_GPU_PHASE_D_TASK.md`, sections Inputs, Scope, Rules, Acceptance criteria and Configuration impact). Those sections apply here unchanged, except where this file differs.
- **Authorization:** decisions 141, 142 and 146. One heavy job at a time, about 5 minutes of cool-down, and at least about 17.5 GB of free RAM.
- **Start only after** the PM confirms that the post-codec requalification (`tasks/R2_CODEC_REQUAL_TASK.md`) is bound and that both evidence checkers exit 0 on `main`.

## What differs from phase D

- **Run id `wp8-final-e`.**
  - `wp8-final-d` is a superseded smoke run. It executed 12 rows before the codec merge and its freeze is stale.
  - Do not reuse `wp8-final`, `-b`, `-c` or `-d`.
  - Write `runs/r2-editor-comparison/wp8-final-d/SUPERSEDED.txt` in the same style as phase C's. Its text: "superseded by wp8-final-e after the codec merge bb68894; executed smoke only, candidates not filed."
- **Plural rows are no longer blocked.** The codec fix is merged (`bb68894`): v3 decisions with `plural_candidates` now parse.
  - Expect review requests for json-lake, vi-mug, tags-mug and xml-umbrella in addition to phase D's rows.
- **Qwen-Image** runs after `seal-families`, through `admit-qwen` and the Qwen phases.
  - The Qwen WP8 route uses the refs-0 report named in `.tmp/wp8-operator/qwen_wp8_evidence.json` (decision 145 D1). The requalification may have refreshed that report.
- **Peak telemetry.** Sample board VRAM and python RSS every 5 s for **every** execute family, including SDXL, using `.tmp/wp8-operator/sample_resources.ps1`. Record each family's peaks; phase D left the SDXL peaks `not_run`.
- **Handoff file:** `.tmp/final-gpu-e-final.md`.

## Review gates

These are unchanged from phase D: the PM reviews every gate under decision 141.

- Stop and hand back with each pending request: its path, its deadline and the exact consuming command.
- Never author, confirm or approve a review decision yourself.

## Required handoff

Append "Attempt 1" (and later rounds) to this file, using the same per-round content as phase D.

## Attempt 1 (round 1: prepare and plan; stopped at the fork review gate)

Host and model: Claude Code, `sonnet-implementer-medium` (`claude-sonnet-5-5`, effort medium). Main `4f1d763`; `git diff --quiet HEAD -- src scripts configs` clean before and after (regenerated profiles are ignored files).

### Result

- `runs/r2-editor-comparison/wp8-final-d/SUPERSEDED.txt` written (text per the brief, decision 146).
- Local profiles regenerated with `.tmp/wp8-operator/wp8_derive_route_profiles.py` (sdxl, flux2, qwen; Qwen refs-0 evidence `runs/r2-final/20261005-140016/qwen-wp8-images-edit/images-edit-capability.json`, sha256 `47796360...20c2d97`, from `qwen_wp8_evidence.json`) and `.tmp/wp8-operator/wp8_make_local_settings.py` (`wp8.local.yaml`). Both exit 0, the settings helper's asserted replacements held.
- `prepare` for run `wp8-final-e`: ok, 130 rows, freeze sha256 `14f7253dd3f8e2d4965090cd56d541ffd394309ce5e78d09b7f30fd07272ff62`.
- `run-phase plan`: exit 0, 57 planned units, 26 fork requests for 12 parents, no generation debit, no editor call. Wall clock 23:41-00:16 (about 35 minutes).
- Teardown: no operator python process, no listener on 8070/8090/8100-8102, VRAM 0 MiB (baseline 0 MiB). PIDs 4532, 39768, 24072 not touched. Other pytest processes seen belong to someone else and were not touched.

### Checks

| Check | Label | Result |
|---|---|---|
| composition checker on three route profiles | CPU | failures 0, exit 0 |
| `doctor --config configs/dev.yaml` | CPU | ok |
| preflight: VRAM 0 MiB, free RAM 19.3 GB, no listeners | read-only | pass |
| `prepare`, `plan` | GPU live (planning calls only) | exit 0 |

### Pending review requests (26 rows, 12 parents)

Requests: `runs/r2-editor-comparison/wp8-final-e/review-requests/<row_slug>.fork.json`. Packet to write: `runs/r2-editor-comparison/wp8-final-e/review/<row_slug>.fork.json`. Details per parent (unit, schema, ledger, attempts, ledger path, bundle path, ETag): `.tmp/wp8-operator/pending-e.json`. Deadlines are all 2026-10-06 UTC, 16:41-16:45. Consuming command for all:

`& $wp8Python scripts/wp8_editor_comparison.py run-phase --project-root $wp8Root --run-root runs/r2-editor-comparison/wp8-final-e --phase fork --confirm-live`

| Parent unit | Packet | Rows | Deadline (UTC) |
|---|---|---|---|
| C01 | v2 (ledger needs_review, 1 req) | 2 | 16:41:52 |
| C03 | v2 (2 req) | 4 (main, cancel_probe; SDXL, FLUX) | 16:42:45 |
| C04 | v1 (plan only, needs_review) | 2 | 16:42:54 |
| C06 | v1 | 2 | 16:43:14 |
| C07 | v2 (3 req) | 2 | 16:43:27 |
| C10 | v2 (0 req, schema_failure) | 2 | 16:43:50 |
| C12 | v2 (4 req) | 2 | 16:44:07 |
| vi-mug | v1 | 2 | 16:44:33 |
| json-lake | v2 (ledger complete, 2 req; parent state needs_review) | 2 | 16:44:46 |
| zh-mug | v2 (1 req) | 2 | 16:44:51 |
| xml-umbrella | v1 | 2 | 16:44:58 |
| tags-mug | v1 | 2 | 16:45:09 |

Differences from phase D: none in content (PM correction: json-lake was already a v2 parent in phase D; see `pending-d.json`). The v1/v2 split is 5 v1 parents (C04, C06, vi-mug, xml-umbrella, tags-mug) and 7 v2 parents. Phase D drafts do not apply (new job IDs, ETags and digests).

### Configuration audit

No new configuration value beyond phase D round 1; profiles regenerated from the same helpers with the refreshed Qwen refs-0 evidence (artifact-bound). Settings caps, route profiles, `support_preview` block, permission ceilings and `job_timeout_seconds` 86400 are unchanged and all configurable. No source, test or contract change.

### not_run

fork, support-preview, execute (SDXL, FLUX, Qwen with telemetry), candidate-review, ground, dilation, seal-families, admit-qwen, scoring, seal, validate, select-pm-sample, report, delivery.

### Four labels

- **Current status:** REVIEWING (blocked on the PM's 26 fork packets). Nothing is running.
- **What was already done:** SUPERSEDED.txt, profiles, prepare, plan, requests table, teardown.
- **What the next agent must do:** after the packets are filed, run `fork`, then `support-preview`, stop for v3 decisions, then `execute --family sdxl` and `flux2_klein` each with `.tmp/wp8-operator/sample_resources.ps1 -Out <csv>`, with cool-down and 17.5 GB free RAM before each.
- **What must not be repeated:** do not rerun `prepare` or `plan` for `wp8-final-e`; do not reuse run ids `wp8-final` to `wp8-final-d`.

## PM fork-gate review (2026-10-05, decision 141)

- **Drafts.** A fresh Opus 5.5 agent drafted all 26 packets as rebinds of the phase D content, with identity fields only. The simulating model is `claude-opus-5-5`. It ran the real `fork_reviewed_child` end to end against a scratch copy of the store and confirmed that the real store was untouched. Result: 26 of 26 passed steps 1-12, and the 4 `hat` alternatives also passed (`.tmp/wp8-operator/fork-drafts-e/REVIEW_SHEET.md`).
- **PM review.** The PM read the whole sheet and filed 26 packets byte for byte into `review/`; all 26 hashes match the sheet.
- **Judgements:**
  - **C01 and C12:** the PM filed the `hat` alternatives (only the SAM text changed, plan sha `f937785a…` and `3ad7c59e…`), because `peaked cap` returned `sam_no_candidates` in phase D. No permission changed, and the cap candidate is still approved or refused at the support-preview gate. `hat` is untested on SAM. The identity requirement "with the approved" stays unverified, because there is no reference.
  - **C04:** filed. A support-preview refusal at 0.4285 against the 0.4 cap is a truthful A+C result, and the cap is not raised (decision 148).
  - **C07:** filed as a diagnostic. `main` has no relation envelope (that is R3), so a `review` or failure result is expected and recorded truthfully.
  - **json-lake:** filed as a diagnostic. The local snow edit only approximates the global requirement, and no permission is expanded.
  - **`reviewed_at`** stays at the drafting time, `2026-10-05T17:20:00Z`. The PM review and filing followed at about 17:55Z. Changing it would invalidate the validated hashes.
- **Next.** The operator runs `fork`, then `support-preview`, and stops at the preview approval gate.

## Attempt 1 (round 2: fork and support preview; stopped at the support-preview approval gate)

Host and model as in round 1. HEAD `b28c80a`; `git diff --quiet HEAD -- src scripts configs` clean. Run `wp8-final-e`.

### Result

| Phase | Result |
|---|---|
| Preflight | 26 packets in `review/`, VRAM 0 MiB, free RAM 19.3 GB, no listener on 8070/8090/8100-8102; last GPU use 00:16, fork started 00:28 |
| `fork --confirm-live` | exit 0: forked 26, refused 0, invalid 0 (UTC 17:28) |
| `support-preview --confirm-live` | exit 0: previewed 26, refused 0, failure_reasons none (about 00:31-00:45 local) |
| Teardown | VRAM 0 MiB, no listener. Remaining python processes (pytest, mypy, stdin-exec) belong to other agents and were not touched |

Preview reason codes are hints for the reviewer, not refusals. No generation debit, no editor started.

### Per-row approval material

- Table of all 26 rows (decision request, decision path, job ID, deadline, preview bundle and digest, `expected_bundle_sha256`, `expected_job_etag`, `approved_plan_sha256`, region and candidate IDs, mask and overlay paths): `.tmp/wp8-operator/previews-e.json`.
- Decision request: `runs/r2-editor-comparison/wp8-final-e/review-requests/<row_slug>.decision.json`. Decision to write (v3 `correction-operator-review-v3`): `runs/r2-editor-comparison/wp8-final-e/review/<row_slug>.decision.json`.
- Full-size overlays and masks for visual review: `.tmp/wp8-operator/support-masks-e/<row_slug>/` (84 files). Harness 256 px overlays: `runs/r2-editor-comparison/wp8-final-e/support-previews/<row_slug>/`.
- Deadlines (UTC, 2026-10-06): C01 17:28:23, C03 17:28:39 (cancel_probe 17:31:05-:12), C04 17:28:52, C06 17:29:04, C07 17:29:16, C10 17:29:30, C12 17:29:41, vi-mug 17:29:54, json-lake 17:30:09, zh-mug 17:30:23, xml-umbrella 17:30:38, tags-mug 17:30:52 (SDXL row; the FLUX row of each is within seconds, exact values in the table).
- Consuming command: `& $wp8Python scripts/wp8_editor_comparison.py run-phase --project-root $wp8Root --run-root runs/r2-editor-comparison/wp8-final-e --phase execute --family sdxl --confirm-live`, then `--family flux2_klein`. Wrap each with `.tmp/wp8-operator/sample_resources.ps1 -Out <csv>`.

| Case (SDXL and FLUX rows alike) | Regions: candidates | Preview reason code |
|---|---|---|
| C01 | cap: 1 | none |
| C12 | cap: 1 | none |
| C03 and cancel_probe C03 (4 rows) | lake: 2 | `sam_review_required` |
| C04 | children: 3 | `envelope_area_fraction_exceeded` (envelope not built) |
| C06 | none (global edit) | none |
| C07 | woman: 2, umbrella: 1 | `sam_review_required` (woman) |
| C10 | left shirt: 2, right shirt: 2 | `sam_review_required` (both) |
| json-lake | lawn: 1, trees: 6 | none |
| vi-mug, zh-mug, xml-umbrella, tags-mug | 1 region, 1 candidate each | none |

C01 and C12 now find one cap candidate each (the `hat` alternatives); C04 again carries the envelope-fraction hint; the plural limit 8 is not exceeded.

### Configuration audit

No new configuration value; profiles and freeze unchanged from round 1. No source, test or contract change.

### not_run

Decisions, execute (SDXL, FLUX, Qwen), candidate-review, ground, dilation, seal-families, admit-qwen, scoring, seal, validate, select-pm-sample, report, delivery.

### Four labels

- **Current status:** REVIEWING, blocked on the PM's 26 v3 decisions. Nothing is running.
- **What was already done:** fork 26 of 26, support preview 26 of 26, masks extracted, teardown clean.
- **What the next agent must do:** after decisions are filed, run `execute --family sdxl` then `flux2_klein` with telemetry sampling, cool-down and 17.5 GB free RAM before each, then `candidate-review` and `ground`.
- **What must not be repeated:** do not rerun prepare, plan, fork or support-preview for `wp8-final-e`; do not hand-edit `forks/`, `support-previews/` or `store/`.

### Lessons

Redirected PowerShell output files are UTF-16; read them with `encoding='utf-16'`.

## PM support-preview gate review (2026-10-05, decision 141)

- **PM visual check.** The PM looked at the candidate masks at native resolution (`.tmp/wp8-operator/support-masks-e/`) and chose these candidates:
  - C01 and C12: `region_cap` 0000. The `hat` query segments the whole cap.
  - C03 (main and cancel_probe): `region_lake` 0000, the foreground water; 0001 declined.
  - C06: plan only (global edit).
  - C07: woman 0000 (full figure) and umbrella 0000.
  - C10: left shirt 0000 `dcf86e…` (x 110-404) and right shirt 0001 `229f93…` (x 1168-1456). The right region's candidate 0000 is the far-left shirt and was not chosen.
  - json-lake: lawn 0000, plus trees as a plural approval of all 6 candidates. The overlay shows only trees.
  - vi-mug, zh-mug, tags-mug and xml-umbrella: the single candidate each.
  - C04: no decision (`envelope_area_fraction_exceeded` at 0.4285 > 0.4, a truthful refusal).
- **Drafts.** An Opus 5.5 agent drafted 24 v3 decisions. It validated them against the real chain on a scratch store copy; all 24 reached READY with the real store unchanged (`.tmp/wp8-operator/decision-drafts-e/DECISION_SHEET.md`). The PM confirmed the C10 IDs in the drafts and filed all 24 byte for byte into `review/`.
- **Next.** `execute --family sdxl`, then `--family flux2_klein`, each wrapped in `sample_resources.ps1`. Then the operator stops at candidate review.

## Attempt 1 (round 3: execute; SDXL stopped at vi-mug, FLUX complete; at the candidate-review gate)

Host and model as before. HEAD `a574192`; `git diff --quiet HEAD -- src scripts configs` clean before and after. 24 PM decisions present in `review/`. Run `wp8-final-e`.

### Result

| Step | Result |
|---|---|
| Preflight | VRAM 0 MiB, free RAM 19.1 GB, no listeners, last GPU use 00:45 (8 min before) |
| `execute --family sdxl` | **exit 1, `status: refused`, `InfrastructureStopError: watchdog_triggered: watchdog telemetry_unavailable`** (00:53-01:42 local). 7 rows reached a receipt; `phases/125-phase-stop.json` records `stopped_phase: execute`, `reason_code: watchdog_triggered` |
| Cool-down | 01:42:33 to 01:48:09 (5 min 36 s), free RAM 19.4 GB, then FLUX started |
| `execute --family flux2_klein` | exit 0, `invalid` empty, `recovered` empty (01:48-03:14 local, about 86 minutes) |
| Teardown | VRAM 0 MiB, no listener, no operator process, samplers stopped |

Caveat on my sequencing: my runner script went on to FLUX after the SDXL non-zero exit instead of stopping. The harness accepted it (a phase stop in one family does not block the other); FLUX completed normally. Say so if you would rather it had waited.

SDXL stop detail: the stopping row is `diagnostic--vi-mug--N--sdxl-images-edit` (7th SDXL row): outcome `failed`, `watchdog_triggered`, baseline `frozen`, `trigger_reason: telemetry_unavailable`, 0 steps, `total_steps` null, generation 8.4 s, board delta 0 MiB, `resources_returned` true, terminal state `needs_review`, no raw candidate. Cause is not determined (service logs under `.tmp/wp8-wp8-final-e/logs/execute-20261005T175342435284Z/` are 255 bytes each); I did not investigate or rerun. The remaining SDXL rows have no execute receipt: cancel_probe C03, json-lake, tags-mug, xml-umbrella, zh-mug, and C04 (also `decision_absent`). Only the PM can decide whether to rerun them (the harness has a phase-stop receipt for execute); I did not try.

### Per-row execute table (candidate path under `runs/r2-editor-comparison/wp8-final-e/candidates/<row>/`; verification = machine final-report status, not an approved result)

Row slug abbreviated; "S" = sdxl-images-edit, "F" = flux2-klein-images-edit, all `--N--<route>--off--initial--0px`. Wall time = job active seconds; gen = watchdog generation seconds.

| Row | State | Verification outcome (reason codes) | Wall s | Gen s | Refusal code |
|---|---|---|---|---|---|
| main C01 S | candidate_pending_review | needs_review (uncertain_new_issue) | 134.3 | 38.1 | candidate_review_required |
| main C03 S | candidate_pending_review | not_completed (mandatory_visual_failure, requirement_failed, preservation_failed) | 113.5 | 33.9 | candidate_review_required |
| main C06 S | candidate_pending_review | not_completed (same three) | 133.3 | 36.7 | candidate_review_required |
| main C07 S | candidate_pending_review | not_completed (same three) | 149.1 | 33.7 | candidate_review_required |
| main C10 S | candidate_pending_review | not_completed (visual, requirement) | 114.2 | 33.2 | candidate_review_required |
| main C12 S | candidate_pending_review | needs_review (uncertain_new_issue) | 109.0 | 33.4 | candidate_review_required |
| diag vi-mug S | **failed** | none (no candidate) | 69.3 | 8.4 | watchdog_triggered (telemetry_unavailable) |
| main C01 F | candidate_pending_review | needs_review (uncertain_new_issue) | 151.9 | 68.0 | candidate_review_required |
| main C03 F | candidate_pending_review | not_completed (visual, requirement) | 130.9 | 60.5 | candidate_review_required |
| main C06 F | candidate_pending_review | needs_review (uncertain_new_issue) | 150.9 | 63.5 | candidate_review_required |
| main C07 F | candidate_pending_review | needs_review (uncertain_new_issue) | 132.0 | 57.6 | candidate_review_required |
| main C10 F | candidate_pending_review | not_completed (visual, requirement, preservation) | 132.0 | 56.0 | candidate_review_required |
| main C12 F | candidate_pending_review | needs_review (uncertain_new_issue) | 126.9 | 55.9 | candidate_review_required |
| main C04 F | decision_absent (as expected; no receipt, no generation) | n/a | n/a | n/a | decision_absent |
| diag vi-mug F | candidate_pending_review | needs_review (uncertain_new_issue) | 128.2 | 56.8 | candidate_review_required |
| diag json-lake F | candidate_pending_review | not_completed (visual, requirement, preservation) | 133.1 | 56.8 | candidate_review_required |
| diag zh-mug F | candidate_pending_review | not_completed (visual, requirement) | 126.3 | 56.0 | candidate_review_required |
| diag xml-umbrella F | candidate_pending_review | not_completed (visual, requirement) | 125.6 | 56.3 | candidate_review_required |
| diag tags-mug F | candidate_pending_review | not_completed (visual, requirement, preservation) | 125.7 | 56.5 | candidate_review_required |
| cancel_probe C03 F | cancelled | n/a | 84.8 | 26.7 (1 of 4 steps) | cancellation_acknowledged |

Not run (no receipt): SDXL cancel_probe C03, json-lake, tags-mug, xml-umbrella, zh-mug and C04 (stop at vi-mug); FLUX C04 executed as `decision_absent`. Full per-row JSON (timings, watchdog, release, peaks): `.tmp/wp8-operator/exec-e.json`.

### Peaks per family (board VRAM from nvidia-smi, python RSS)

| Family | Peak board VRAM | Peak python RSS (sum of ALL python processes) | Samples |
|---|---|---|---|
| sdxl | 6416 MiB (constant across the 6 generating rows) | 10391 MB (C06); per-row 5574-10391 MB | 511 (CSV `.tmp/wp8-operator/sdxl-resources-e.csv`) |
| flux2_klein | 3562 MiB | 4365 MB (C01); per-row 3620-4365 MB | 907 (`flux-resources-e.csv`) |

Caution: `sample_resources.ps1` sums every python.exe, including other agents' pytest, mypy and stdin-exec processes that ran during this round. RSS is therefore an upper bound that includes foreign processes and cannot be attributed to the editor service alone (SDXL idle floor 136 MB). VRAM was 0 MiB at both families' start and after each. The SDXL vi-mug window shows 0 MiB VRAM because the stop came before generation.

### Pending candidate-review requests (17 rows)

Requests: `runs/r2-editor-comparison/wp8-final-e/review-requests/<row_slug>.candidate.json` (`r2-wp8-review-request-v1`, stage `candidate`; job ETags match the store). Review table and extraction index: `.tmp/wp8-operator/candidates-e.json`. Deadlines (job `deadline_at`, all 2026-10-06 UTC): C01 S 17:28:23, F 17:28:31; C03 S 17:28:39, F 17:28:46; C06 S 17:29:04, F 17:29:10; C07 S 17:29:16, F 17:29:23; C10 S 17:29:30, F 17:29:36; C12 S 17:29:41, F 17:29:47; vi-mug F 17:30:01; json-lake F 17:30:16; zh-mug F 17:30:32; xml-umbrella F 17:30:45; tags-mug F 17:30:59. The decision file is written by the reviewer to `review/<row_slug>.candidate.json` per the harness `candidate-review` contract (check `tests/CPU_GPU_TEST_PLAN.md`). Consuming command: `& $wp8Python scripts/wp8_editor_comparison.py run-phase --project-root $wp8Root --run-root runs/r2-editor-comparison/wp8-final-e --phase candidate-review --confirm-live` (not run yet).

Images for visual review, source alongside, hash-verified against the request: `.tmp/wp8-operator/candidates-e/<row_slug>/{source,raw_candidate,composite_candidate,support_mask}.png` (17 folders; C06 has no mask because it is a global edit).

### Configuration audit

No configuration value changed this round. No source, test or contract change. Scratch helpers only (`summarize_exec_e.py`, `extract_candidates_e.py`, `run-exec-e.ps1`).

### not_run

SDXL rows listed above, `candidate-review`, `ground`, dilation, `seal-families`, `admit-qwen` and Qwen phases, scoring, `seal`, `validate`, `select-pm-sample`, `report`, delivery.

### Four labels

- **Current status:** REVIEWING (at the candidate-review gate), with an open defect: SDXL execute stopped at vi-mug with `watchdog_triggered` / `telemetry_unavailable`.
- **What was already done:** SDXL 6 rows generated plus 1 failed; FLUX 11 candidates, 1 cancel probe, C04 decision_absent; candidates and sources extracted; teardown clean.
- **What the next agent must do:** the PM decides whether the SDXL stop needs RCA and a rerun of the 6 unexecuted SDXL rows (and whether the phase-stop receipt allows it), reviews the 17 candidates, then `candidate-review`, `ground`, dilation, `seal-families`, `admit-qwen`.
- **What must not be repeated:** do not rerun prepare, plan, fork, support-preview or the FLUX execute; do not run `candidate-review`, `seal-families` or Qwen before the PM decides on the SDXL stop.

### Lessons

- A chained runner script must stop on a non-zero phase exit unless the next phase is explicitly independent; mine continued to FLUX after the SDXL stop.
- `sample_resources.ps1` RSS includes foreign python processes; filter by command line before quoting RSS.

## Attempt 1 (round 4: SDXL resume for the 6 remaining rows)

Host and model as before. HEAD `b395d7b`; `git diff --quiet HEAD -- src scripts configs` clean before. Preflight: VRAM 0 MiB, free RAM 19.8 GB, no listeners, last GPU use 03:14, run started 03:19:36 (5 min cool-down). Run `wp8-final-e`.

### Result

`execute --family sdxl --confirm-live` (resume, wrapped in `sample_resources.ps1 -Out .tmp/wp8-operator/sdxl-resources-e2.csv`): **exit 0**, `invalid` empty, **`recovered` empty**, no duplicate dispatch, no phase stop (03:19-03:53 local, about 34 minutes). Teardown: VRAM 0 MiB, no listener, no operator process. `executed` was exactly the 6 remaining rows, and no row with an existing receipt was rerun.

| Row (sdxl-images-edit) | State | Verification (final report) | Wall s | Gen s | Refusal code |
|---|---|---|---|---|---|
| cancel_probe C03 | cancelled | n/a | 77.9 | 15.1 (1 of 19 steps) | cancellation_acknowledged |
| diag json-lake | candidate_pending_review | not_completed (mandatory_visual_failure, requirement_failed, preservation_failed) | 131.9 | 35.2 | candidate_review_required |
| diag tags-mug | candidate_pending_review | not_completed (visual, requirement) | 106.8 | 33.4 | candidate_review_required |
| diag xml-umbrella | candidate_pending_review | not_completed (visual, requirement) | 110.2 | 33.0 | candidate_review_required |
| diag zh-mug | candidate_pending_review | not_completed (visual, requirement) | 107.2 | 33.4 | candidate_review_required |
| main C04 | decision_absent (no generation, no receipt) | n/a | n/a | n/a | decision_absent |

Peaks for this resume (CSV `sdxl-resources-e2.csv`, 358 samples): board VRAM 6416 MiB (same as round 3, constant across rows); python RSS peak 9422 MB. As in round 3 the RSS is the sum of all python processes (other agents' pytest, mypy included), so it is an upper bound and per-row values (4514-9422 MB) vary with foreign load. Combined SDXL peaks over both executions: VRAM 6416 MiB, RSS at most 10391 MB (same caveat). Per-row JSON: `.tmp/wp8-operator/exec-e2.json`.

### Candidate extraction

`.tmp/wp8-operator/candidates-e/<row_slug>/{source,raw_candidate,composite_candidate,support_mask}.png` now holds all **21** candidate rows (the 17 from round 3 plus json-lake, tags-mug, xml-umbrella, zh-mug SDXL), hash-verified. Index: `.tmp/wp8-operator/candidates-e.json`. All 21 jobs are in `awaiting_candidate_review` with ETags equal to their requests.

### Pending candidate-review requests (21 rows)

Requests: `runs/r2-editor-comparison/wp8-final-e/review-requests/<row_slug>.candidate.json`. Deadlines (job `deadline_at`, all 2026-10-06 UTC): C01 S 17:28:23, F 17:28:31; C03 S 17:28:39, F 17:28:46; C06 S 17:29:04, F 17:29:10; C07 S 17:29:16, F 17:29:23; C10 S 17:29:30, F 17:29:36; C12 S 17:29:41, F 17:29:47; json-lake S 17:30:09, F 17:30:16; vi-mug F 17:30:01; zh-mug S 17:30:23, F 17:30:32; xml-umbrella S 17:30:38, F 17:30:45; tags-mug S 17:30:52, F 17:30:59. (S = SDXL, F = FLUX; vi-mug SDXL has no candidate: it failed with the prompt-too-long editor refusal.) The cancel_probe rows and both C04 rows have no candidate request.

Consuming command (do not run before the PM files decisions):

`& $wp8Python scripts/wp8_editor_comparison.py run-phase --project-root $wp8Root --run-root runs/r2-editor-comparison/wp8-final-e --phase candidate-review --confirm-live`

### Candidate decision file: path and format (from code)

- Path: `runs/r2-editor-comparison/wp8-final-e/review/<row_slug>.candidate.json` (`reviewer_file_path(slug, "candidate")`, `wp8_evaluation.py:2329`). The phase reads it only when the row's last receipt is an execute with outcome `candidate_pending_review`.
- Parser: `parse_candidate_review` (`wp8_evaluation.py:2987`) into `CandidateReviewFile` (line 349), a frozen pydantic model with `extra="forbid"`. The file is strict JSON (`load_strict_json`: no duplicate keys, no NaN, bounded depth and size `profile.max_metadata_bytes`). `reviewed_at` must carry a timezone. `rationale` is at most `max_review_text_characters` (2048 in `wp8.local.yaml`; the model allows up to 65536).
- Binding check in `run_candidate_review_phase` (`wp8_live.py:2051`): `run_id`, `row_slug`, `job_id` and `expected_etag` must equal the run, the slug, the last receipt's job and the request's `expected_etag`. A mismatch or parse error marks the row `reviewer_packet_invalid` and consumes nothing.
- Effect: `accept` moves the job to its terminal state through the owned correction-serve, `reject` records `candidate_rejected_by_review` and settles without a new generation.

Exact shape (example uses the C01 SDXL row; job and etag copied from its request, decision values are only an illustration of the format, not a decision):

```json
{
  "schema_version": "r2-wp8-candidate-review-v1",
  "run_id": "wp8-final-e",
  "row_slug": "main--C01--N--sdxl-images-edit--off--initial--0px",
  "job_id": "wp8-wp8-final-e-7e89f6cf64b9bcfd4b7e",
  "expected_etag": "96a81c93e6da1e531d0e36f6222e6a3cffebf6134c1f68d5ceb8e31db14f2971",
  "decision": "accept",
  "reviewer_id": "pm-agent-review",
  "reviewed_at": "2026-10-06T04:00:00+00:00",
  "rationale": "One sentence naming what was inspected and why."
}
```

`decision` is `"accept"` or `"reject"` only. `reviewer_id` is 1-128 characters, `rationale` at least 1 character.

### Configuration audit

No configuration value changed. No source, test or contract change.

### not_run

`candidate-review`, `ground`, dilation, `seal-families`, `admit-qwen` and Qwen phases, scoring, `seal`, `validate`, `select-pm-sample`, `report`, delivery.

### Four labels

- **Current status:** REVIEWING at the candidate-review gate; the SDXL stop is resolved by the resume (6 rows, exit 0, no recovered debit).
- **What was already done:** all SDXL and FLUX execute rows have receipts; 21 candidates extracted; SDXL vi-mug stays `failed` (truthful); teardown clean.
- **What the next agent must do:** the PM files up to 21 candidate decisions, then run `candidate-review`, then `ground`, dilation if eligible, `seal-families`, `admit-qwen` and the Qwen phases.
- **What must not be repeated:** no further execute for SDXL or FLUX; do not rerun any row that has a receipt; do not run `candidate-review` without decisions.

### Lessons

None new this round.

## PM candidate-review gate (2026-10-06, decision 141)

Reviewer: PM (Claude Opus 5.5). Method: source beside composite at 384 px height, and native-resolution crops for C01, C12 and C10. Accept means every mandatory requirement is visibly met and preservation holds. The pending rows are the SDXL rows from the round-4 resume.

| Row | Decision | Reason |
|---|---|---|
| C01 flux | reject | Gold circular sun emblem, centered and well integrated, but it has about 16 rays, not the required eight. |
| C01 sdxl | reject | Small white-gold star with many rays. It is not a gold circular eight-ray emblem. |
| C03 flux | reject | Calm reflective water that shows the house and trees, but the mountains are not reflected. "mountains reflected clearly" is unmet. |
| C03 sdxl | reject | Teal reflection of the house only; no mountains. |
| C06 flux | accept | Global twilight: dusky red sky and lit windows. House, mountains and lake are preserved. |
| C06 sdxl | reject | A different scene: a modern house, no lake and no mountains. |
| C07 flux | reject | The umbrella is still on the ground and the woman is not holding it. Relation unmet (no relation envelope on main). |
| C07 sdxl | reject | Not holding, and the woman's identity, clothing and view changed (back view, hat). |
| C10 flux | accept | Far-left shirt navy, far-right shirt red, six middle people unchanged. A thin light mask-edge fringe at the hems and sleeves is visible at native resolution; it is source pixels outside the 0 px mask and is recorded as a quality note. |
| C10 sdxl | reject | Both shirts are still gray. |
| C12 flux | reject | About 16 rays, not eight, and the emblem has a face. |
| C12 sdxl | reject | Two emblems (a star plus a circular badge). |
| json-lake flux | reject | Snow on the lawn and white trees, but the sky, water and light stay summer. The global "snowy winter day" is unmet (diagnostic). |
| tags-mug flux | accept | Handle red; mug, table and light preserved. |
| vi-mug flux | accept | Cup blue; shape, handle and table preserved. |
| xml-umbrella flux | accept | Umbrella red; woman and street preserved. |
| zh-mug flux | accept | Mug blue; shape, handle and table preserved. || json-lake sdxl | reject | No snow; only foliage colour changes |
| tags-mug sdxl | reject | Handle still white |
| xml-umbrella sdxl | reject | Only outer canopy red; underside dark grey (partial recolour) |
| zh-mug sdxl | reject | Blue smudges and handle artefact instead of blue glaze |

**Result:** 21 decisions filed in `review/<row_slug>.candidate.json`: 6 accepted (all FLUX: C06, C10, tags-mug, vi-mug, xml-umbrella, zh-mug) and 15 rejected. Each was parsed with `parse_candidate_review` and bound to its request's job ID and ETag. vi-mug SDXL has no candidate: SDXL refused the Vietnamese instruction (`openai_images_server_code_prompt_too_long`), and the harness recorded it as `watchdog_triggered` (`telemetry_unavailable`) because the editor's generation counter advanced before the refusal. That counter behaviour is recorded as a harness residual.

## Attempt 1 (round 5: candidate-review; stopped by an infrastructure stop on the 6th row)

Host and model as before. HEAD `e31cf85`; `git diff --quiet HEAD -- src scripts configs` clean. 21 candidate decisions present. Preflight: VRAM 0 MiB, free RAM 20.2 GB, no listeners. Run `wp8-final-e`.

### Result

`run-phase --phase candidate-review --confirm-live` (03:56 local): **exit 1, `status: refused`, `InfrastructureStopError: job_status_unavailable: the candidate review was not acknowledged`**, after 5 rows were settled and 1 row failed (`phases/170-job-begin.json` label `review:main--C06--N--flux2-klein...`, `171-phase-stop.json` stopped_phase candidate-review). Teardown: VRAM 0 MiB, no listener, no operator process. Later phases (`ground`, dilation, `seal-families`, `admit-qwen`, Qwen) not started: the review phase did not complete, and the rows after C06 FLUX were not reached.

| Row | PM decision | Settled state after this phase |
|---|---|---|
| main C01 sdxl | reject | receipt `rejected` (`candidate_rejected_by_review`), job `needs_review` / `candidate_routes_exhausted` |
| main C01 flux | reject | same |
| main C03 sdxl | reject | same |
| main C03 flux | reject | same |
| main C06 sdxl | reject | same |
| **main C06 flux** | **accept** | **not settled**: receipt still `candidate_pending_review`; job still `awaiting_candidate_review`, ETag unchanged (the POST was refused, nothing applied) |
| the other 15 rows (C07 S/F, C10 S/F, C12 S/F, vi-mug F, json-lake S/F, zh-mug S/F, xml-umbrella S/F, tags-mug S/F) | per file | not reached: still `candidate_pending_review`, jobs `awaiting_candidate_review`, ETags unchanged |

Note on rejected state: the brief expected "rejected (`candidate_rejected_by_review`)": the receipt records exactly that; the job itself ends `needs_review` / `candidate_routes_exhausted` because the single-route cursor is exhausted (harness design, not a defect).

### Root cause (reasoned from code and stored evidence; the live HTTP error body is not recorded by the harness, so not reproduced)

- The accept on C06 FLUX is refused by `CandidateCoordinator.review_candidate` (`src/image_correction/candidate_coordinator.py:703-709`): the stored final report of that candidate has `preservation_strategy: deterministic_composite` but `composite: null`, and the job has no composite or support-mask artifact (C06 is a global edit with no support region, so there is no mask to composite into). The coordinator treats a `deterministic_composite` strategy without durable composite integrity as `COMPOSITE_EVIDENCE_UNBOUND` ("a reviewer cannot waive durable artifact integrity"), which the API turns into HTTP 409 `candidate_review_conflict` (`correction_jobs_api.py:891-892`), and the harness converts into the stop above (`wp8_live.py:2021-2024`).
- Sibling sweep: of the 6 accept decisions only C06 FLUX has no composite; the other 5 accepts (tags-mug, vi-mug, xml-umbrella, zh-mug, C10, all FLUX) have `composite` and a support mask. The SDXL C06 report likewise has `deterministic_composite` with no composite, but it was rejected, and rejects do not take this path.
- Same bytes would stop again: rerunning `candidate-review` will process the same rows in order and stop at the same accept again. I did not rerun, edit any decision or touch code.

### Options for the PM (not decided by me)

1. Change the C06 FLUX decision to `reject` (the harness reads the file; a decision file with a new `reviewed_at` is the PM's act) and rerun; the other 15 rows are then processed in order.
2. Keep accept and record this as a harness/evaluation-profile defect (a global edit cannot satisfy `deterministic_composite`), which needs a code change outside my scope.

### Configuration audit

No configuration value changed. No source, test or contract change.

### not_run

`candidate-review` for the 16 unsettled rows (C06 FLUX and the 15 after it), `ground`, dilation, `seal-families`, `admit-qwen` and Qwen phases (including Qwen telemetry), scoring, `seal`, `validate`, `select-pm-sample`, `report`, delivery.

### Four labels

- **Current status:** BLOCKED on a PM decision (infrastructure stop at the C06 FLUX accept).
- **What was already done:** 5 rejects settled (C01 S/F, C03 S/F, C06 S) with receipts; teardown clean.
- **What the next agent must do:** after the PM resolves C06 FLUX (option 1 or 2), rerun `candidate-review` (it skips settled rows), then `ground`, dilation, `seal-families`, `admit-qwen`, Qwen phases.
- **What must not be repeated:** do not rerun `candidate-review` with the C06 FLUX accept unchanged; do not re-execute any row; the 5 settled rows must not be re-reviewed.

### Lessons

An accept on a row whose report says `deterministic_composite` but has no composite (a global edit) is refused by the service: candidate decisions should be checked against the stored `composite` evidence before filing.

### PM decision after round 5 (2026-10-06)

- **What happened.** C06 FLUX `accept` was refused with HTTP 409 `candidate_review_conflict`. `candidate_coordinator.py` lines 703-709 refuse acceptance when the stored report declares `deterministic_composite` but there is no durable composite. A global edit has no support mask or composite, so it cannot be certified under this profile. This is the intended fail-closed invariant: under `deterministic_composite`, preservation outside the edit must be proven.
- **PM change.** The C06 FLUX decision file is rewritten to `reject`. Nothing had been consumed, and the ETag was unchanged. The rationale states the truth: visually acceptable, but not certifiable under this profile. The evaluation therefore records no unverified preservation claim.
- **Harness residual (record for the R3 batch; do not change code now).** `wp8_live` turns a 409 review conflict into an `InfrastructureStopError` (`job_status_unavailable`) that halts the whole phase, instead of a per-row `reviewer_packet_invalid` result. The vi-mug SDXL editor refusal is the same class of problem: a row-level refusal classified as an infrastructure stop.
- **Next.** Rerun `candidate-review`. The 5 settled rows are skipped.

## Attempt 1 (round 5b: candidate-review rerun, ground, select-dilation; stopped before seal-families)

Host and model as before. HEAD `4faebd5`; `git diff --quiet HEAD -- src scripts configs` clean before and after. Preflight: VRAM 0 MiB, free RAM 20.2 GB, no listeners. The C06 FLUX decision file now reads `reject`.

### Result

- `candidate-review --confirm-live` (04:00-04:02 local): **exit 0**, `invalid` empty. It reviewed 16 rows (16 owned correction-serve launches); the 5 rows settled in round 5 (C01 S/F, C03 S/F, C06 S) were skipped, not re-posted (no new `03-review` for them, 16 service logs for 16 rows). No accept was refused this time.
- `ground`: exit 0, `status: not_passed`, `reason_code: c2_grounding_gate_not_passed`; it closed the 4 placement rows (C02 and C05, SDXL and FLUX, continuation) with their own receipts. No grounding review request was written, so this is not a PM gate.
- `select-dilation`: exit 0, but **my sequencing error**: the CPU_GPU_TEST_PLAN says primary scores are imported before `select-dilation`. I ran it before scoring, so the create-only `dilation-selection.json` froze with **zero rows** (every main row excluded as `score_missing`, C04 `no_generation`, C06 `no_local_mask_candidate`). `select_dilation` refuses a second run ("the dilation subset is already frozen"), so no 2/4-px dilation rows can exist for `wp8-final-e`. This is a real consequence; I did not try to work around it or edit any file. I stopped before `seal-families`.
- Teardown: VRAM 0 MiB, no listener, no operator process. Everything in this round was state-only (reviews through correction-serve, no model loaded).

### Settled state of all 21 rows (receipt outcome / job state)

| Row | Decision | Receipt | Job |
|---|---|---|---|
| main C01 S, C01 F, C03 S, C03 F, C06 S, C06 F, C07 S, C07 F, C10 S, C12 S, C12 F | reject | rejected (`candidate_rejected_by_review`) | needs_review / candidate_routes_exhausted |
| main C10 F | accept | completed (`candidate_accepted_by_review`) | completed |
| diag json-lake S, json-lake F, tags-mug S, xml-umbrella S, zh-mug S | reject | rejected | needs_review / candidate_routes_exhausted |
| diag tags-mug F, vi-mug F, xml-umbrella F, zh-mug F | accept | completed | completed |

Totals: 6 `completed`, 15 `rejected`. Per-row detail was queried read-only (receipts and store).

### Configuration audit

No configuration value changed. No source, test or contract change.

### not_run

`seal-families`, `admit-qwen`, Qwen phases (fork, support-preview, execute with telemetry, candidate-review), scoring, `seal`, `validate`, `select-pm-sample`, `report`, delivery.

### Four labels

- **Current status:** REVIEWING; the next gates are the scoring import and a PM decision on the frozen-empty dilation selection.
- **What was already done:** candidate-review settled for all 21 rows; ground closed the 4 placement rows as not_passed; dilation selection frozen empty (premature); teardown clean.
- **What the next agent must do:** the PM decides whether the empty dilation freeze is acceptable (dilation `not_run`, reason `score_missing` in the frozen receipt, a residual) or needs a fresh run id; the primary Sol scorer scores the 21 candidates (6 completed, 15 rejected) plus the rows the plan names; then `seal-families`, `admit-qwen` and the Qwen phases.
- **What must not be repeated:** do not run `select-dilation` again (create-only, already frozen); do not rerun `candidate-review` for settled rows; do not run `seal-families` before the PM answers the dilation question.

### Lessons

- Run the operator commands in the order of `tests/CPU_GPU_TEST_PLAN.md`, including its "import primary scores before `select-dilation`" ordering: a create-only freeze cannot be redone. Preventive rule: before any create-only command, read the plan's preconditions for it.

### PM decision after round 5b (2026-10-06)

- **Dilation is `not_run` for `wp8-final-e`. This is a PM decision pending user review.**
  - The operator ran `select-dilation` before importing the primary scores. The create-only `dilation-selection.json` froze with zero rows (all `score_missing`), and it cannot be re-frozen.
  - A new run id would repeat about 3 GPU hours and every PM gate.
  - The dilation study only matters for main rows that pass, and C10 FLUX is the only accepted main row.
  - The frozen receipt records the reason. The final report must state dilation as `not_run` with this cause, never as measured.
  - Process lesson: follow the `tests/CPU_GPU_TEST_PLAN.md` order. Primary scores come before `select-dilation`.
- **Grounding.** `ground` exited 0 with `c2_grounding_gate_not_passed`, which closed the C02 and C05 placement rows. `approved_scope` in `configs/dev.yaml` stays unchanged (decision 124b).
- **Next.** Run `seal-families`, then `admit-qwen` and the Qwen phases, then scoring, `seal`, `validate`, `select-pm-sample` and `report`.

## Attempt 1 (round 6: seal-families, admit-qwen, Qwen fork request; stopped at the Qwen fork review gate)

Host and model as before. HEAD `f62abe2`; `git diff --quiet HEAD -- src scripts configs` clean before and after. Preflight: VRAM 0 MiB, free RAM 20.3 GB, no listeners. Order checked against `tests/CPU_GPU_TEST_PLAN.md` (select-dilation frozen, then `seal-families`, then `admit-qwen`, then fork, support-preview, execute, candidate-review for Qwen).

### Result

| Step | Result |
|---|---|
| `seal-families` | exit 0; `family-seal.json` sha256 `184f6a32fc24d608ff390e4cbc8dde628988112770359ad7ed5c9819fa38f90b` |
| `admit-qwen` | exit 0; status `admitted` (detail and reason_code null). It wrote the Qwen fork requests. Evidence bound: refs-0 report `runs/r2-final/20261005-140016/qwen-wp8-images-edit/images-edit-capability.json` (composition entries OK) |
| `run-phase --phase fork --confirm-live` (Qwen) | exit 0, `forked` empty, `refused` empty, `invalid` empty: no packets exist yet, so nothing was forked. Light phase, no Qwen editor started |
| Teardown | VRAM 0 MiB, no listener, no operator process. No model was loaded this round, so no telemetry CSV was produced (`qwen-resources-e.csv` is `not_run`) |

### Pending Qwen fork requests (7 rows, same 7 parents as the SDXL and FLUX main rows)

Requests: `runs/r2-editor-comparison/wp8-final-e/review-requests/main--<case>--N--qwen-image-images-edit--off--initial--0px.fork.json` (service `qwen-image-images-edit`, profile `qwen-image-images-edit-plan`, no explicit references). Packet to write: the request's `packet_path`, `runs/r2-editor-comparison/wp8-final-e/review/main--<case>--N--qwen-image-images-edit--off--initial--0px.fork.json`. Parent ETags all match the store. Deadlines (parent `deadline_at`, 2026-10-06 UTC):

| Case | Packet schema | Allowed plan sources | Parent unit (state) | Deadline |
|---|---|---|---|---|
| C01 | v2 (ledger) | stronger_model_simulation, reviewer_corrected | needs_review | 16:41:52 |
| C03 | v2 | same | needs_review | 16:42:45 |
| C04 | v1 | stronger_model_simulation | needs_review | 16:42:54 |
| C06 | v1 | qwen_live_parent, reviewer_corrected | awaiting_plan_review | 16:43:14 |
| C07 | v2 | stronger_model_simulation, reviewer_corrected | needs_review | 16:43:27 |
| C10 | v2 | same | needs_review | 16:43:50 |
| C12 | v2 | same | needs_review | 16:44:07 |

The format is the same `correction-reviewed-fork-v1` and `-v2` packet that the PM already filed for the SDXL and FLUX rows of these parents (see `review/main--<case>--N--sdxl-images-edit...fork.json`). Child-specific fields change: `child_job_id`, `child_idempotency_key`, `lineage_id`, `capability_id` `qwen21-references-8246d9953b37639530450db4`, `config_sha256`, `child_output_dir` and `packet_path` are in each request, so the earlier packets cannot be copied byte for byte.

Consuming command (rerun after the 7 packets are filed):

`& $wp8Python scripts/wp8_editor_comparison.py run-phase --project-root $wp8Root --run-root runs/r2-editor-comparison/wp8-final-e --phase fork --confirm-live`

Then, in order, each with a PM gate where needed: `support-preview` (v3 decisions for the rows that need approval), `execute --family qwen_image_2_1` with `sample_resources.ps1 -Out .tmp/wp8-operator/qwen-resources-e.csv` and the 5 minute and 17.5 GB gates, and `candidate-review` (decision file format `r2-wp8-candidate-review-v1`, as in round 4). Other agents' python processes should be listed by PID at the start of the Qwen execute so the RSS bound is clearer.

### Scoring step (reached only after Qwen finishes), what it needs

Not started. After Qwen `candidate-review`, the order is `seal`, `validate`, then Sol scoring and `import-scores` (primary scores, then `select-pm-sample`, PM scores). The scorer reads `candidates-e.json`-style row candidates (raw, composite, support mask, source) and the comparison contexts under `runs/r2-editor-comparison/wp8-final-e/comparisons/`, and the rubric `configs/evaluation/wp8-rubric.yaml`. The import command is `import-scores --score-file <json>`; the exact JSON shape is the `ScoreRecord` model in `src/image_correction/wp8_contracts.py` (coverage checked by `validate_score_context`). I have not read it in detail yet, so confirm before authoring the scoring brief.

### Configuration audit

No configuration value changed. No source, test or contract change.

### not_run

Qwen support-preview, Qwen execute with telemetry, Qwen candidate-review, `seal`, `validate`, scoring, `select-pm-sample`, `report`, delivery; dilation (`not_run` by PM decision, frozen empty).

### Four labels

- **Current status:** REVIEWING, blocked on the 7 Qwen fork packets.
- **What was already done:** families sealed; Qwen admitted; Qwen fork requests written; teardown clean.
- **What the next agent must do:** file the 7 packets, then run Qwen fork, support-preview (stop for decisions), execute, candidate-review; then seal, validate and scoring.
- **What must not be repeated:** do not run `seal-families` or `admit-qwen` again; no dilation; do not rerun SDXL or FLUX phases.

### Lessons

None new.

## Qwen-Image-2.1 fork gate (PM, 2026-10-05 21:13Z)

- **Drafter:** agent a51116168a9505e17. Each draft was validated by the real `fork_reviewed_child` on an immutable scratch copy of the store, and the real store fingerprint was unchanged.
- **PM review:**
  - Each draft differs from the filed FLUX packet for the same parent only in `capability_id`, `child_idempotency_key`, `child_job_id`, `child_output_dir`, `lineage_id`, `service_id` and `reviewed_at`.
  - Every one of those identity values appears in the matching Qwen request.
  - The plan, ledger, sources and confirmations are unchanged. C01 and C12 keep the `hat` alternative.
- **Route facts from the capability evidence:** no references (`max_reference_images: 0`) and `mask_transport: none`.
  - For local rows, only `deterministic_composite` confines the change to the approved mask.
  - C06 keeps the raw global result.
- **Residual (non-blocking):** an earlier drafter attempt opened the real store read-only without `immutable=1`, which touched `jobs.sqlite3-shm`. The database and the write-ahead log were not written.
- **Filed byte for byte into `review/`:**

| Case | SHA-256 prefix |
|---|---|
| C01 | `e6e3d0b6cf65b51a` |
| C03 | `bb5557eb592c6b7d` |
| C04 | `02de443b8c6d0c30` |
| C06 | `2d92f4b9ba68b520` |
| C07 | `307bdd42fda89032` |
| C10 | `cbd2ca3d17a09330` |
| C12 | `29d121fc0dfc5500` |
## Attempt 1 (round 7: Qwen fork and support preview; stopped at the Qwen support-preview approval gate)

Host and model as before. HEAD `31d449d`; `git diff --quiet HEAD -- src scripts configs` clean. 7 Qwen fork packets present. Preflight: VRAM 0 MiB, free RAM 20.2 GB, no listeners. Run `wp8-final-e`.

### Result

| Phase | Result |
|---|---|
| `fork --confirm-live` | exit 0: forked 7 (C01, C03, C04, C06, C07, C10, C12), refused 0, invalid 0. All 7 children are `awaiting_plan_review` / `reviewed_fork_imported` in the store (read-only query) |
| `support-preview --confirm-live` | exit 0: previewed 7, refused 0, `failure_reasons` empty (04:14-04:17 local). SAM owned by the harness, one heavy model at a time, no Qwen editor started, no generation debit |
| Teardown | VRAM 0 MiB, no listener, no operator server process |

### Per-row approval material (Qwen rows)

Decision requests: `runs/r2-editor-comparison/wp8-final-e/review-requests/main--<case>--N--qwen-image-images-edit--off--initial--0px.decision.json`. Decision file to write (format `correction-operator-review-v3`, bound fields in the request): `runs/r2-editor-comparison/wp8-final-e/review/<row_slug>.decision.json`. Table with job IDs, ETags, bundle digests, candidate IDs, masks and overlays: `.tmp/wp8-operator/previews-eq.json`; full-size overlays and masks: `.tmp/wp8-operator/support-masks-e/main--<case>--N--qwen-image-images-edit--off--initial--0px/`. Deadlines are child `deadline_at`, 2026-10-06 UTC, 21:13:36 (C01), 21:13:40 (C03), 21:13:46 (C04), 21:13:51 (C06), 21:13:56 (C07), 21:14:02 (C10), 21:14:07 (C12).

Comparison with the earlier SDXL and FLUX previews for the same parent: for all 7 cases the Qwen preview has **identical region IDs, candidate IDs (which embed the mask hash prefix), reason codes, mask areas and boxes** to both SDXL and FLUX previews. The SAM output is therefore reproducible across the three routes. C04 again carries `envelope_area_fraction_exceeded` (3 children; envelope not built).

| Case | Regions: candidates (score, area px) | Reason code |
|---|---|---|
| C01 | cap: 1 (0.91, 277881) | none |
| C03 | lake: 0000 (0.82, 362138), 0001 (0.55, 18045) | `sam_review_required` |
| C04 | children: 3 (0.98, 137023), (0.98, 140357), (0.98, 159162) | `envelope_area_fraction_exceeded` |
| C06 | none (global edit) | none |
| C07 | woman: 0000 (0.98, 165424), 0001 (0.54, 2119); umbrella: 1 (0.98, 94106) | `sam_review_required` (woman) |
| C10 | left shirt: 2 (0.98, 62003 and 57760); right shirt: 2 (0.99, 62125 and 57764) | `sam_review_required` (both) |
| C12 | cap: 1 (0.91, 277881) | none |

Consuming command for the decisions: `& $wp8Python scripts/wp8_editor_comparison.py run-phase --project-root $wp8Root --run-root runs/r2-editor-comparison/wp8-final-e --phase execute --family qwen_image_2_1 --confirm-live`, wrapped in `sample_resources.ps1 -Out .tmp/wp8-operator/qwen-resources-e.csv` (not run).

### Configuration audit

No configuration value changed. No source, test or contract change.

### not_run

Qwen execute (with telemetry), Qwen candidate-review, `seal`, `validate`, scoring, `select-pm-sample`, `report`, delivery.

### Four labels

- **Current status:** REVIEWING, blocked on the PM's Qwen v3 decisions (6 rows need one; C04 will probably stay `decision_absent`).
- **What was already done:** 7 Qwen children imported; 7 previews built; teardown clean.
- **What the next agent must do:** after the decisions, run `execute --family qwen_image_2_1` with telemetry, 5 minutes cool-down and the 17.5 GB gate, then Qwen `candidate-review`.
- **What must not be repeated:** do not rerun Qwen fork or support-preview.

### Lessons

None new.

## Qwen-Image-2.1 support-preview gate (PM, 2026-10-05 21:25Z)

- **Previews:** the 7 Qwen previews equal the SDXL and FLUX previews (operator round 7). C04 keeps `envelope_area_fraction_exceeded` and gets no decision, so it stays `decision_absent`.
- **Drafter:** agent a51116168a9505e17. Each draft passed the v3 parser, `validate_plan_decision`, and the real `register_human_reviewed_plan` on an `immutable=1` scratch store copy (READY). The real store fingerprint was unchanged.
- **PM review:**
  - Each draft differs from the filed FLUX decision only in 12 identity fields.
  - Every changed value appears in the Qwen request or the Qwen preview, except `support_evidence.evidence_id`. That one follows the filed convention, `support-` plus the job ID.
  - The candidate choices, approvals and confirmations equal the filed SDXL and FLUX decisions.
- **Filed byte for byte into `review/`:**

| Case | SHA-256 prefix |
|---|---|
| C01 | `05bc5c20309f29d9` |
| C03 | `57a35823b4809541` |
| C06 | `56eaf5272ed05f03` |
| C07 | `aa6ef8d6960405c9` |
| C10 | `5d555c653ad9c486` |
| C12 | `8ed5e049ab1aaafa` |
## Attempt 1 (round 8: Qwen execute; first row stopped on release verification, resume closed the other rows)

Host and model as before. HEAD `c4beeec`; `git diff --quiet HEAD -- src scripts configs` clean. 6 Qwen decisions present. Preflight: VRAM 0 MiB, free RAM 20.4 GB, no listeners, no python process on the host at all (so the RSS in the CSV is the run's own, not mixed with other agents), last SAM use 04:17 and start 04:22 (5 min).

### Result

| Step | Result |
|---|---|
| `execute --family qwen_image_2_1 --confirm-live` (04:22-04:34 local) | **exit 1, `refused`, `InfrastructureStopError: resource_release_unverified: memory did not return`**. Only the first row, C01, ran. `phases/235-phase-stop.json`: stopped_phase execute |
| Resume (`...-e2`, once, as allowed by the coordinator) | exit 0 in 3 seconds. **The remaining rows were closed without generation**: C03, C06, C07, C10, C12 `not_run` / `step_baseline_missing`; C04 `decision_absent`. `recovered` empty, no debit, no duplicate dispatch |
| Teardown | VRAM 0 MiB, no listener, no python process, samplers stopped |

Sequence of causes: the C01 receipt is `review` / `candidate_outcome_not_retry_safe` (job `needs_review`). Its watchdog baseline was left at `calibrating` (the first row of a family freezes the step baseline) and the release check recorded `resources_returned: false`: board delta 0 MiB, but host available memory stayed 1.13 GB below its pre-row value for the full 60.3 s wait, so the harness stopped. Because C01 never froze the step baseline, the resumed execute closed C03, C06, C07, C10 and C12 as `step_baseline_missing` by design. These are terminal receipts: the five Qwen rows cannot be rerun in `wp8-final-e`. I resumed once on the coordinator's instruction; I did not foresee that the resume would terminally close the rest, and I report it as a consequence of that resume, not as new evidence about the editor.

C01 candidate (the only Qwen candidate): job `wp8-wp8-final-e-fb5d4fb8b590314c9500`, 20 of 20 steps, generation 282.7 s (first step 22.8 s, max step 11.6 s), candidate stage 305.1 s, planning 39.5 s, total row 443.2 s. The final report status is **`timed_out`, reason `deadline_exceeded`** (terminal stage `result_gate`), although the candidate and composite were produced; there is no candidate-review request for it.

| Artifact | Path (under `runs/r2-editor-comparison/wp8-final-e/`) | SHA-256 |
|---|---|---|
| raw candidate | `candidates/main--C01--N--qwen-image-images-edit--off--initial--0px/raw_candidate-523dab2e9899cec3.png` | `523dab2e9899cec38f6bb9a9f801c056c8784900f02eb013d008bb94ed57e363` |
| final (composite) | `.../composite_candidate-82704d126f67c3f6.png` | `82704d126f67c3f6d1c83f1c848cb568ba09ef790ff8ffa75c58b6311cda033a` |
| support mask | `.../support_mask-b7c65c6b0b9a9c11.png` | `b7c65c6b0b9a9c111b7fc9011388cf05a1c2212b008b772d557d0d7d2b05317c` |
| final report | `.../final_report-25adf56546b73fac.json` | `25adf56546b73fac85896987a1c03c00397ddbb5ae16acd98ff5cfadb3178160` |

Composite applied: yes (`deterministic_composite`, support mask 50,398 px). Pixel verdict from the stored report: `core_mismatch_pixels` 0, `outside_support_changed_pixels` 0 and outside-support change ratio 0.0 in the technical report; `editor_outside_preservation_claimed` false. The images are 1024 wide by 1536 high, the same canvas as the source (the earlier SDXL and FLUX rows of C01 are the same canvas), so full size is the canonical size.

Telemetry (`qwen-resources-e.csv`, first execute only; the resume loaded nothing): peak board VRAM 3690 MiB, peak python RSS 5034 MB, no foreign python process was present at the start.

Review copies for the PM: `.tmp/pm-review/cand-e-qwen/main--C01--N--qwen-image-images-edit--off--initial--0px/{source,raw,final}_full.png`, `support_mask_full.png` and `{source,raw,final}_half512x768.png` (half-scale for quick viewing; all raw and final bytes hash-verified).

### Per-row table

| Row | Receipt state | Reason code | Duration (row) | Candidate |
|---|---|---|---|---|
| C01 | review | candidate_outcome_not_retry_safe | 443.2 s | yes (see above), no candidate-review request |
| C03 | not_run | step_baseline_missing | none | none |
| C04 | decision_absent | decision_absent | none | none |
| C06 | not_run | step_baseline_missing | none | none |
| C07 | not_run | step_baseline_missing | none | none |
| C10 | not_run | step_baseline_missing | none | none |
| C12 | not_run | step_baseline_missing | none | none |

### Configuration audit

No configuration value changed. No source, test or contract change.

### Findings for the PM (reasoned from the receipts, not reproduced separately)

1. The release gate compares host available memory with a pre-row baseline and stopped on a 1.13 GB deficit that persisted for 60 s even though the board was empty and no operator process was left; a heavier model leaves the Windows file cache or standby memory elevated, so host free memory is not a reliable release proof right after a Qwen row.
2. A stop on the first row of a family leaves its baseline `calibrating`, and a resume then closes every remaining row `step_baseline_missing`, so the single-row stop loses the family. Earlier families did not hit this because they never stopped on their first row.
3. The C01 `timed_out` / `deadline_exceeded` status with 20 of 20 steps completed needs the PM's reading of which deadline fired (the candidate stage bound versus the watchdog bound).

### not_run

Qwen candidate-review (no row is pending), `seal`, `validate`, scoring, `select-pm-sample`, `report`, delivery.

### Four labels

- **Current status:** REVIEWING; the Qwen family produced one non-certified candidate (C01) and closed the rest, so the Qwen section is effectively done for this run id.
- **What was already done:** Qwen execute ran C01 (needs_review, timed_out report) and closed the other rows terminally; teardown clean.
- **What the next agent must do:** the PM decides how to treat the Qwen family in the report (one row with a timed-out candidate, five `step_baseline_missing`, C04 `decision_absent`), whether a new run id or a focused Qwen rerun is wanted, and moves to `seal`, `validate` and scoring.
- **What must not be repeated:** do not rerun Qwen execute for `wp8-final-e` (all rows have receipts); do not resume after a first-row stop without first considering that the baseline stays `calibrating`.

### Lessons

- Resuming a family after a stop on its first row terminally closes every other row (`step_baseline_missing`). Before any resume, check that the family's baseline is frozen.
- Host available memory is a weak release proof after a heavy model on Windows.

## Attempt 1 (round 9: Qwen candidate-review (empty), seal, validate, emitted-image list)

Host and model as before. HEAD `41be2db`; `git diff --quiet HEAD -- src scripts configs` clean. VRAM 0 MiB throughout (no GPU phase).

### Pre-check (create-only commands)

- `seal` writes the create-only manifest, which digests `profiles`, `plan`, `forks`, `comparisons`, `review-requests`, `review`, `phases` and `baselines` (`SEALED_DIRECTORIES`, `wp8_evaluation.py:202`); it does not digest the score directory. `import_scores` (`wp8_report.py:343`) states that primary scores may arrive before the seal and that every PM score needs the sealed run, and the test plan lists `seal`, `validate`, then `import-scores` for remaining primary scores. So sealing does not freeze anything scoring needs. The one thing it forbids is any later phase receipt (`require_unsealed`), which is why `candidate-review` ran first. I proceeded.

### Results

| Step | JSON line (verbatim) | Exit |
|---|---|---|
| `candidate-review --confirm-live` | `{"command":"run-phase","result":{"invalid":[],"logs":".tmp/wp8-wp8-final-e/logs/candidate-review-20261005T213918026602Z","phase":"candidate-review","reviewed":{}},"status":"ok"}` | 0 (no requests, nothing reviewed, as expected) |
| `seal` | `{"command":"seal","result":{"manifest":"runs/r2-editor-comparison/wp8-final-e/manifest.json","sha256":"0db450d054112e06259ae61ae2594e20a86b0b40e8598d10c5e5f567da8e1b39"},"status":"ok"}` | 0 |
| `validate` | `{"command":"validate","result":{"generation_debits":25,"manifest_sha256":"0db450d054112e06259ae61ae2594e20a86b0b40e8598d10c5e5f567da8e1b39","qwen_phase_status":"ran","rows":130,"run_id":"wp8-final-e","status":"valid"},"status":"ok"}` | 0 |

No warnings or refusals were printed. Manifest: `runs/r2-editor-comparison/wp8-final-e/manifest.json`, sha256 `0db450d054112e06259ae61ae2594e20a86b0b40e8598d10c5e5f567da8e1b39`. Note `qwen_phase_status` is `ran` (so the manifest's delivery label is `three_editor`) although Qwen has one row with a candidate and five rows closed `step_baseline_missing`; the PM should decide how the report words this.

### Emitted images (read-only, via `wp8_report.emitted_images`)

File: `.tmp/wp8-operator/emitted-images-e.json` (every `row_slug`, `role`, full `candidate_sha256`, artifact path and family; script `.tmp/wp8-operator/list_emitted_e.py`). **42 images**:

| Family | Raw | Final | Total |
|---|---|---|---|
| sdxl-images-edit | 10 | 9 | 19 |
| flux2-klein-images-edit | 11 | 10 | 21 |
| qwen-image-images-edit | 1 | 1 | 2 |

The Qwen C01 raw (`523dab2e9899cec3...`) and final (`82704d126f67c3f6...`) are included. C06 has a raw but no final for both SDXL and FLUX (global edit, no composite); the cancel_probe rows and the SDXL vi-mug failure emit no image. First 16 hex characters of each digest are listed in this round's console output; the full values are in the JSON.

### Configuration audit

No configuration value changed. No source, test or contract change.

### not_run

`import-scores`, `select-pm-sample`, PM score import, `report`, delivery (as instructed).

### Four labels

- **Current status:** REVIEWING; the run is sealed and valid, and scoring is the next step.
- **What was already done:** the run is sealed (manifest above) and validated; the emitted-image list exists.
- **What the next agent must do:** Sol scores the 42 images (role raw and final) and the PM imports them with `import-scores --score-file <json>` (schema from `wp8_report.py`), then `select-pm-sample`, the PM score import and `report`.
- **What must not be repeated:** do not rerun `seal`; the run records no further phase, execute or review receipt.

### Lessons

None new.
