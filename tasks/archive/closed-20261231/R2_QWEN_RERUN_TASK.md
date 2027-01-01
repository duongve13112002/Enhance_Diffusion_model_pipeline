> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R2 Qwen-Image-2.1 WP8 rerun after the harness fix (decision 149), run `wp8-final-q`

## Assignment

- **Host and agent:** Claude Code, `sonnet-implementer-medium` (`claude-sonnet-5-5`, effort medium). Skills: `config-audit`, `gpu-live-run` and `handoff-report`.
- **Difficulty:** medium. It is the documented WP8 operator sequence of phases D and E (`tasks/R2_FINAL_GPU_PHASE_D_TASK.md`, sections Inputs, Scope, Rules, Acceptance criteria and Configuration impact; `tasks/R2_FINAL_GPU_PHASE_E_TASK.md`). Those sections apply here unchanged, except where this file differs.
- **Authorization:** decision 149 ("fix the harness and rerun Qwen", new run id), decisions 131 and 141 (Qwen at the end; the PM reviews every gate). One heavy job at a time, about 5 minutes of cool-down, and at least about 17.5 GB of free RAM.
- **Start only after** the PM confirms that the post-merge requalification (`tasks/R2_HARNESS_REQUAL_TASK.md`) is bound and that both evidence checkers exit 0 on `main`.

## What differs from phase E

- **Run id `wp8-final-q`.** Never reuse `wp8-final`, `-b`, `-c`, `-d` or `-e`. `wp8-final-e` stays the sealed R2 base result; do not touch it.
- **Reduced profile (PM decision pending user review).** Use `configs/evaluation/wp8-q.local.yaml` (ignored, PM-authored, validated against `WP8Settings`). It keeps:
  - the seven cases whose main rows reached the Qwen family in `wp8-final-e`: C01, C03, C04, C06, C07, C10, C12;
  - one base route, SDXL. Decision 131 and the contract require a base family before Qwen. The SDXL rows are a repeat control, not a replacement for `wp8-final-e`;
  - no supplement, thinking or dilation strata; the native cancel probe (C03) only for SDXL.
  - the harness-fix host RAM return tolerance, 2 GiB.
  Do not change this file. If `prepare` refuses it, stop and report the exact refusal.
- **Route profiles.** Generate them after the requalification with `.tmp/wp8-operator/wp8q_derive_route_profiles.py --prefix wp8q-` (writes `configs/evaluation/wp8q-wp8-{sdxl,flux2,qwen}.local.yaml`; the FLUX one is unused). It is the phase-E derive script with one change: Qwen `candidate_timeout_seconds` is 1640 s, the harness-fix floor (support 300 + reference 120 + max(generation 900, Images Edit 1080) + verification 120 + cleanup 20). Confirm that `.tmp/wp8-operator/qwen_wp8_evidence.json` names the refreshed refs-0 report if the requalification regenerated it.
- **Harness fixes now in force** (`61eecac`): release verification uses the 2 GiB host tolerance; a complete first generation calibrates the step baseline even when its result needs review, a resume recovers that calibration from the receipt without redispatch, and a row without a valid baseline stays recoverably open instead of closing `step_baseline_missing`; every family's pre-debit check uses the remaining durable job deadline. **Never resume a family after a first-row stop without first reading the family baseline state and reporting it.**
- **Peak telemetry** for each execute family with `.tmp/wp8-operator/sample_resources.ps1` (SDXL to `.tmp/wp8-operator/sdxl-resources-q.csv`, Qwen to `qwen-resources-q.csv`). List other python processes by PID at the start of each execute.
- **Order** (follow `tests/CPU_GPU_TEST_PLAN.md`): `prepare`, `plan`, fork gate, `fork`, `support-preview` gate, `execute --family sdxl`, `candidate-review`, `ground` only if the plan asks for it, `seal-families`, `admit-qwen`, Qwen fork gate, `fork`, Qwen support-preview gate, `execute --family qwen_image_2_1`, Qwen `candidate-review`, then `seal`, `validate` and the emitted-image list (`wp8_report.emitted_images`). There is no dilation, so `select-dilation` does not run before scores.
- **Handoff file:** append rounds to this file.

## Review gates

Unchanged: stop and hand back at every gate with each pending request's path, deadline and the exact consuming command. Never author, confirm or approve a review decision yourself.

## Configuration impact

Evaluation-only. The new ignored `wp8-q.local.yaml` changes the case selection, routes, strata, caps and host RAM tolerance listed above; the derived Qwen route profile changes `correction.service.candidate_timeout_seconds` from 1400 to 1640 s. All other values are those of phase E. No source, test, contract or tracked profile change. Record every value in the Configuration audit.

## Required handoff

Per round, as in phase E: result table, per-row table, peaks, pending requests, Configuration audit, not_run, the four labels, lessons.

## Attempt 1 (round 1: derive, prepare and plan; stopped at the SDXL fork review gate)

Host and model: Claude Code, `sonnet-implementer-medium` (`claude-sonnet-5-5`, effort medium). `HEAD` is `a4fbe8d` (a descendant of the PM-named `041eaba`; the only newer commit is the PM's requalification record). `git diff --quiet HEAD -- src scripts configs` clean before and after (the derived profiles are ignored files). Run `wp8-final-q`, profile `configs/evaluation/wp8-q.local.yaml` (not edited).

### Result

| Step | Result |
|---|---|
| Preflight | VRAM 0 MiB, free RAM 17.4 GiB (about 18.7 GB, above the 17.5 GB gate; the unit is GiB from `FreePhysicalMemory`), no listener on 8070/8090/8100-8102, run root absent. Foreign python processes seen (other agents' pytest, stdin-exec): PIDs 38164, 13792, 15292, 25784, 33880, 30972; not touched |
| Derive | `wp8q_derive_route_profiles.py --prefix wp8q-`: exit 0, wrote `configs/evaluation/wp8q-wp8-{sdxl,flux2,qwen}.local.yaml`. Qwen evidence from `qwen_wp8_evidence.json` is the refreshed refs-0 report `runs/r2-final/20261006-031449/qwen-wp8-images-edit/images-edit-capability.json`, sha256 `1841df0b...04d8e8` |
| `check_evidence_composition.py` | exit 0, failures 0 on the sdxl, qwen and flux2 derived profiles |
| `verify_evidence_bindings.py` | exit 0, failures 0 on the derived qwen and sdxl profiles |
| `prepare` | ok, 39 rows, freeze sha256 `edb725fe8b1a9b946fe8c6177cfedb1568860700fbfdf5361e5c152643481421` |
| `run-phase plan` | exit 0 (12:58-13:05 local, about 7 minutes): 7 planned units, 8 plan receipts, 8 fork review requests, no generation debit, no editor call |
| Teardown | VRAM 0 MiB, no listener, no operator process (the runner PID 41432 and its python child finished) |

### Pending fork requests (8 rows, 7 parents)

Requests: `runs/r2-editor-comparison/wp8-final-q/review-requests/<row_slug>.fork.json`. Packet to write: the request's `packet_path`, `runs/r2-editor-comparison/wp8-final-q/review/<row_slug>.fork.json`. Details per parent (job, ETag-match check, ledger and bundle paths): `.tmp/wp8-operator/pending-q.json`. All parent ETags match the store. Deadlines are 2026-10-07 UTC.

| Parent unit | Packet | Rows | Parent state | Deadline (UTC) |
|---|---|---|---|---|
| C01 | v2 | 1 | needs_review | 05:58:53 |
| C03 | v2 | 2 (main, cancel_probe; SDXL) | needs_review | 05:59:12 |
| C04 | v1 | 1 | needs_review | 05:59:20 |
| C06 | v1 | 1 | awaiting_plan_review | 05:59:32 |
| C07 | v2 | 1 | needs_review | 05:59:46 |
| C10 | v2 | 1 | needs_review | 05:59:53 |
| C12 | v2 | 1 | needs_review | 06:00:02 |

Consuming command:

`& $wp8Python scripts/wp8_editor_comparison.py run-phase --project-root $wp8Root --run-root runs/r2-editor-comparison/wp8-final-q --phase fork --confirm-live`

The v1/v2 split matches `wp8-final-e` (5 v1 parents there included vi-mug, xml-umbrella, tags-mug, which this profile drops). Earlier drafts do not apply (new job IDs, ETags and digests).

### Configuration audit

| Value | Path | Validation | Profile | Test | Class |
|---|---|---|---|---|---|
| case selection (7), one SDXL route, no supplement/thinking/dilation, caps, host RAM tolerance 2 GiB | `wp8-q.local.yaml` (PM-authored, unedited) | `WP8Settings` via `prepare` (accepted) | ignored local profile | `prepare` accepted it | configurable |
| Qwen `correction.service.candidate_timeout_seconds` 1640 | derived `wp8q-wp8-qwen.local.yaml` | composition checker exit 0 | derived profile | not exercised until Qwen execute | configurable (harness-fix floor) |
| Qwen evidence path and digest | derived profile | bindings checker exit 0 | `qwen_wp8_evidence.json` | n/a | artifact-bound |
| `job_timeout_seconds` 86400, pose/layout/global ceilings open, cloud off | derived profiles | schema | derived profiles | phase-C evaluation deviations kept | configurable |

No source, test or contract change.

### not_run

fork, support-preview, execute (SDXL, Qwen, with telemetry), candidate-review, ground (only if asked), seal-families, admit-qwen, Qwen phases, seal, validate, emitted-image list, scoring, report, delivery. FLUX is unused by design.

### Four labels

- **Current status:** REVIEWING, blocked on the PM's 8 SDXL fork packets. Nothing is running.
- **What was already done:** derive, both checkers, `prepare`, `plan`, requests table, teardown.
- **What the next agent must do:** after the packets are filed, run `fork`, then `support-preview`, stop for v3 decisions, then `execute --family sdxl` with `sample_resources.ps1 -Out .tmp/wp8-operator/sdxl-resources-q.csv`, cool-down and the RAM gate before each heavy phase.
- **What must not be repeated:** do not rerun `prepare` or `plan` for `wp8-final-q`; do not reuse older run ids.

### Lessons

None new. Note for operators: the free-RAM figure from `FreePhysicalMemory` is in KiB; divide by 1048576 for GiB, and the 17.5 GB gate is 16.3 GiB.
## PM fork-gate review, SDXL (2026-10-06, decision 141)

- **Drafter:** a fresh Opus 5.5 agent drafted the packets; its sheet is `.tmp/wp8-operator/fork-drafts-q/REVIEW_SHEET.md`.
  - Each draft rebinds the packet the PM filed in `wp8-final-e` for the same case.
  - All 8 drafts passed the real `fork_reviewed_child` end to end on a scratch copy of the store. The real store was unchanged before and after.
  - Two negative controls were refused as expected: the unmodified e packet (lineage mismatch) and a draft that still carried the e-run prompt ID (`ledger_prompt_identity_mismatch`).
- **PM check:** the PM compared each draft field by field with the filed e packet.
  - Only these fields differ: `child_idempotency_key`, `child_job_id`, `child_output_dir`, `lineage_id`, `parent_evidence_sha256`, `parent_expected_etag`, `parent_job_id`, `reviewed_at`, and, for the v2 rows only, `reviewed_ledger.original_prompt_id`.
  - Every changed value appears in the q request, except two: `reviewed_at`, which is the drafting time, and the ledger prompt ID, which is `<q parent job id>-original` and is checked by the ledger validator.
  - Plan, ledger content, sources, planner identity (the `claude-opus-5-5` simulation label; C06 keeps its Qwen live parent) and the confirmations are unchanged. C01 and C12 keep the `hat` alternative.
- **Filed byte for byte into `review/`** (SHA-256 prefix):

| Row | SHA-256 prefix |
|---|---|
| C01 | `8d054d263c75ad72` |
| C03 main | `a40765fa054750bd` |
| C03 cancel_probe | `e6f4061213c843c2` |
| C04 | `7defded5eaa63df7` |
| C06 | `cbe6a94855212f34` |
| C07 | `ad9b6ed1d4aeb912` |
| C10 | `1ece83374b21267f` |
| C12 | `d0fcdd6df7cc598f` |

- **Next:** the operator runs `fork`, then `support-preview`, and stops at the preview approval gate.

## Attempt 1 (round 2: fork and support preview; stopped at the SDXL support-preview approval gate)

Host and model as in round 1. HEAD `c484573`; `git diff --quiet HEAD -- src scripts configs` clean. Run `wp8-final-q`. 8 PM fork packets present in `review/`.

### Result

| Phase | Result |
|---|---|
| Preflight | VRAM 0 MiB, free RAM 18.8 GiB (gate 16.3 GiB), no listener on 8070/8090/8100-8102; last GPU use 13:05 (plan), fork started 13:12:59 |
| `fork --confirm-live` | exit 0 (13:13): forked 8, refused 0, invalid 0 |
| `support-preview --confirm-live` | exit 0 (13:13:43-13:17:38): previewed 8, refused 0, `failure_reasons` empty. SAM owned by the harness; no editor started, no generation debit |
| Teardown | VRAM 0 MiB, no listener, no operator python process. Foreign python processes were not touched |

Preview reason codes are hints for the reviewer, not refusals.

### Per-row approval material

- Table (decision request, decision path, job ID, deadline, preview bundle and digest, `expected_bundle_sha256`, `expected_job_etag`, `approved_plan_sha256`, region and candidate IDs, scores, areas, boxes, mask and overlay paths): `.tmp/wp8-operator/previews-q.json` (script `summarize_previews_q.py`).
- Decision requests: `runs/r2-editor-comparison/wp8-final-q/review-requests/<row_slug>.decision.json`. Decision file to write (v3 `correction-operator-review-v3`): `runs/r2-editor-comparison/wp8-final-q/review/<row_slug>.decision.json`.
- Full-size masks and overlays: `.tmp/wp8-operator/support-masks-q/<row_slug>/` (25 files). Harness 256 px overlays: `runs/r2-editor-comparison/wp8-final-q/support-previews/<row_slug>/`.
- Deadlines (job `deadline_at`, UTC, 2026-10-07): C01 06:13:06, C03 06:13:11, C04 06:13:16, C06 06:13:21, C07 06:13:26, C10 06:13:31, C12 06:13:37, cancel_probe C03 06:13:42.

| Case (SDXL row) | Region: candidates (id, score, area px, box x0-x1 / y0-y1) | Reason code |
|---|---|---|
| C01 | cap: `region_cap-0000-5251fdc6d4e3` 0.9102, 277881, 126-912 / 111-572 | none |
| C12 | cap: same candidate as C01 | none |
| C03 and cancel_probe C03 | lake: `0000-009104207207` 0.8203, 362138, 3-1536 / 692-1020; `0001-1072d9330801` 0.5469, 18045, 3-1536 / 684-772 | `sam_review_required` |
| C04 | children: `0000-0fb891a14556` 0.9805, 137023, 648-900 / 132-988; `0001-5a77ed6e021a` 0.9805, 140357, 896-1160 / 114-992; `0002-3144b309b471` 0.9766, 159162, 380-664 / 48-1000 | `envelope_area_fraction_exceeded` (envelope not built) |
| C06 | none (global edit) | none |
| C07 | woman: `0000-0ca3adc533a9` 0.9805, 165424, 388-692 / 20-908; `0001-7deccaac7730` 0.5391, 2119, 776-800 / 206-334. umbrella: `0000-80c52a597b6c` 0.9766, 94106, 696-1216 / 468-908 | `sam_review_required` (woman) |
| C10 | left shirt: `0000-dcf86e1c0595` 0.9844, 62003, 110-404 / 180-520; `0001-c3b739454a4a` 0.9844, 57760, 1168-1456 / 229-540. right shirt: `0000-e2cb7680a65b` 0.9883, 62125, 110-404 / 180-516; `0001-229f937881f6` 0.9883, 57764, 1168-1456 / 228-540 | `sam_review_required` (both) |

### Comparison with the `wp8-final-e` SDXL previews of the same cases

Compared programmatically (`compare_previews_q2.py`): for all 8 rows (C01, C03, C04, C06, C07, C10, C12, cancel_probe C03) the region IDs, candidate IDs (which embed the mask hash prefix), scores, areas, boxes, mask sizes and reason codes are **identical** to the `wp8-final-e` SDXL previews. The SAM output is reproducible, so the PM's `wp8-final-e` candidate choices map one to one (C10 left shirt `dcf86e...`, right shirt `229f93...`; C04 keeps the envelope-fraction hint and, as in e, no decision means `decision_absent`).

Consuming command (do not run before the PM files decisions): `& $wp8Python scripts/wp8_editor_comparison.py run-phase --project-root $wp8Root --run-root runs/r2-editor-comparison/wp8-final-q --phase execute --family sdxl --confirm-live`, wrapped in `sample_resources.ps1 -Out .tmp/wp8-operator/sdxl-resources-q.csv`, after the 300 s cool-down (last GPU use 13:17) and the RAM gate.

### Configuration audit

No configuration value changed this round; profiles and freeze unchanged. No source, test or contract change.

### not_run

Decisions, execute (SDXL, Qwen), candidate-review, ground, seal-families, admit-qwen, Qwen phases, seal, validate, emitted-image list, scoring, report, delivery.

### Four labels

- **Current status:** REVIEWING, blocked on the PM's SDXL v3 decisions (7 rows need one; C04 will probably stay `decision_absent`). Nothing is running.
- **What was already done:** fork 8 of 8, support preview 8 of 8, masks extracted, comparison with `wp8-final-e`, teardown clean.
- **What the next agent must do:** after the decisions are filed, run `execute --family sdxl` with telemetry, cool-down and RAM gate; then `candidate-review`, `seal-families`, `admit-qwen`, Qwen fork gate.
- **What must not be repeated:** do not rerun fork or support-preview; do not hand-edit `forks/`, `support-previews/` or `store/`.

### Lessons

None new.
## PM support-preview gate review, SDXL (2026-10-06, decision 141)

- **Drafter:** a fresh Opus 5.5 agent rebound the PM's `wp8-final-e` v3 decisions for the same rows. Its sheet is `.tmp/wp8-operator/decision-drafts-q/DECISION_SHEET.md`.
  - The q and e support previews differ only in `job_id` and `config_sha256`. SAM candidates, scores, areas, boxes, masks and reason codes are byte-identical, so the e candidate choices carry over.
  - Each draft passed the harness checks and the real plan registration that `execute` runs before any editor call, on a fresh scratch copy of the store. The real run tree was unchanged.
  - Two negative controls on C10 were refused by both the harness and the store: the unmodified e decision, and a q draft with the stale e ETag.
- **PM check:** a script compared every draft with the filed e decision, field by field.
  - Exactly 10 values differ per row, and each matches the q request: job ID, ETag, bundle digest, authorization ID, idempotency key, `config_sha256`, preview artifact ID and SHA-256, and evidence ID `support-<q job id>`. The tenth is `reviewed_at`, the drafting time `2026-10-06T06:24:30+00:00`.
  - The plan digest, capability, service, actor and seed equal the q request.
- **C04** stays `decision_absent`, as in `wp8-final-e` (approved under decision 149).
- **Filed byte for byte into `review/`** (SHA-256 prefix):

| Row | Accepted candidates | SHA-256 prefix |
|---|---|---|
| C01 | `region_cap-0000-5251fdc6d4e3` | `ae9e049f81af789a` |
| C03 main | `region_lake-0000-009104207207` | `662b07363f56cb12` |
| C03 cancel_probe | `region_lake-0000-009104207207` | `0c1cd237b1f2eda5` |
| C06 | global plan, no SAM candidate | `330c8b1cb9e15521` |
| C07 | `region_woman-0000-0ca3adc533a9`, `region_umbrella-0000-80c52a597b6c` | `bfe7e65fabe589b5` |
| C10 | `region_left_shirt-0000-dcf86e1c0595`, `region_right_shirt-0001-229f937881f6` | `c1ef8dd2a0d9a9db` |
| C12 | `region_cap-0000-5251fdc6d4e3` | `71350464fb215065` |

- **Constraint for the Qwen gate:** the Qwen decisions must accept the same candidates for C01, C03, C06, C07, C10 and C12, because SDXL execute creates the shared comparison records.
- **Next:** the operator runs `execute --family sdxl` with telemetry, after the cool-down and the RAM gate.

## Attempt 1 (round 3: SDXL execute; exit 0; at the candidate-review gate)

Host and model as before. HEAD `e0f20b7` (only `tasks/` changed since round 2); `git diff --quiet HEAD -- src scripts configs` clean before and after. 7 PM v3 decisions present. Run `wp8-final-q`.

### Result

| Step | Result |
|---|---|
| Preflight | VRAM 0 MiB, free RAM 18.5 GiB (gate 16.3), no listener on 8070/8090/8100-8102, last GPU use 13:17:38 and start 13:27:41 (10 min). Foreign python PIDs listed at the start (other agents' pytest, Codex stdin-exec, e.g. 37428, 34996, 5320, 38356, 3328, 26616, 19264, 32932, 40688, 26628, 18132, 25468, 3616, 13916): not touched |
| `execute --family sdxl --confirm-live` (13:27:41-14:15:55, about 48 min, wrapped in `sample_resources.ps1`) | **exit 0**, `invalid` empty, `recovered` empty, no phase stop |
| Teardown | VRAM 0 MiB, no listener, no operator python or sampler process (the python PIDs still listed afterwards were other agents' pytest processes) |

### Family baseline state (read from `baselines/`)

`sdxl-images-edit--a82d919696a6e98d.json`: status `frozen`, source `calibration`, total_steps 19, first step 8.42 s, max step 1.05 s, tail 4.27 s, created 06:30:01Z by job `wp8-wp8-final-q-7e89f6cf64b9bcfd4b7e` (the C01 row, whose result needs review). The harness fix works as intended: the first row calibrated although its candidate needs review, and every later row ran with a frozen baseline.

### Per-row table (verification = machine final-report status, not an approved result)

Paths below are under `runs/r2-editor-comparison/wp8-final-q/candidates/<row_slug>/` (raw `raw_candidate-*.png`, final `composite_candidate-*.png`); full paths, hashes and report paths are in `.tmp/wp8-operator/exec-q.json`. Candidate copies beside their source, hash-verified: `.tmp/wp8-operator/candidates-q/<row_slug>/{source,raw_candidate,composite_candidate,support_mask}.png`.

| Row (SDXL) | State | Verification (reason codes) | preservation_strategy | Composite | Steps | Gen s | Candidate s | Row total s | Baseline at row |
|---|---|---|---|---|---|---|---|---|---|
| main C01 | candidate_pending_review | needs_review (uncertain_new_issue) | deterministic_composite | yes (support 50398 px) | 19/19 | 40.4 | 65.3 | 137.2 | calibrating |
| main C03 | candidate_pending_review | not_completed (mandatory_visual_failure, mandatory_requirement_failed, mandatory_preservation_failed) | deterministic_composite | yes | 19/19 | 32.9 | 54.5 | 112.3 | frozen |
| main C06 | candidate_pending_review | not_completed (same three) | deterministic_composite | **no** (global edit; raw only) | 19/19 | 33.5 | 51.4 | 107.1 | frozen |
| main C07 | candidate_pending_review | not_completed (same three) | deterministic_composite | yes | 19/19 | 35.1 | 60.6 | 117.8 | frozen |
| main C10 | candidate_pending_review | not_completed (visual, requirement) | deterministic_composite | yes | 19/19 | 33.7 | 57.8 | 115.2 | frozen |
| main C12 | candidate_pending_review | needs_review (uncertain_new_issue) | deterministic_composite | yes | 19/19 | 35.6 | 58.6 | 113.5 | frozen |
| main C04 | decision_absent (no generation, no receipt) | n/a | n/a | n/a | n/a | n/a | n/a | n/a | n/a |
| cancel_probe C03 | cancelled (`cancellation_acknowledged`, ack 1.4 s) | n/a | n/a | n/a | 1/19 | 15.9 | 25.3 | 82.1 | frozen |

Every row: `resources_returned` true, GPU delta 0 MiB, jobs in `awaiting_candidate_review` with ETags equal to their requests.

**Heads-up for the PM (from round 5 of phase E):** C06 has `deterministic_composite` with no composite, so an `accept` on it is refused by the coordinator with HTTP 409 and stops the whole phase (the PM already rewrote the analogous `wp8-final-e` decision to reject). Check the stored `composite` evidence before filing.

### Peaks (CSV `.tmp/wp8-operator/sdxl-resources-q.csv`, 504 samples at 5 s)

Board VRAM peak 6416 MiB (constant across the generating rows; 0 MiB between rows and after the phase). Sum of all python processes' RSS: peak 12207 MB (C01 window), per-row 4554-12207 MB, idle floor 141 MB. The RSS sums every python process, including other agents' pytest and Codex processes, so it is an upper bound and cannot be attributed to the editor service alone.

### Pending candidate-review requests (6 rows)

Requests: `runs/r2-editor-comparison/wp8-final-q/review-requests/<row_slug>.candidate.json` (`r2-wp8-review-request-v1`, stage `candidate`; ETags match the store). Decision file to write: `runs/r2-editor-comparison/wp8-final-q/review/<row_slug>.candidate.json`, format `r2-wp8-candidate-review-v1` (as in phase E round 4: `run_id`, `row_slug`, `job_id`, `expected_etag`, `decision` accept|reject, `reviewer_id`, `reviewed_at` with timezone, `rationale`). Deadlines (job `deadline_at`, UTC, 2026-10-07): C01 06:13:06, C03 06:13:11, C06 06:13:21, C07 06:13:26, C10 06:13:31, C12 06:13:37. No request exists for C04 or the cancel probe.

Consuming command (not run): `& $wp8Python scripts/wp8_editor_comparison.py run-phase --project-root $wp8Root --run-root runs/r2-editor-comparison/wp8-final-q --phase candidate-review --confirm-live`

### Configuration audit

No configuration value changed this round. No source, test or contract change. Scratch helpers only (`run-exec-sdxl-q.ps1`, `summarize_exec_q.py`, `q_extra.py`).

### not_run

Candidate-review, ground, seal-families, admit-qwen, Qwen phases (fork, support-preview, execute with telemetry, candidate-review), seal, validate, emitted-image list, scoring, report, delivery.

### Four labels

- **Current status:** REVIEWING at the candidate-review gate. Nothing is running.
- **What was already done:** SDXL execute (6 generated rows, cancel probe, C04 decision_absent); baseline frozen; 6 candidates extracted and hash-verified; teardown clean.
- **What the next agent must do:** after the PM files up to 6 candidate decisions, run `candidate-review`, then (only if the plan asks) `ground`, then `seal-families`, `admit-qwen`; stop for the Qwen fork gate.
- **What must not be repeated:** do not rerun SDXL execute; do not run `candidate-review` with an accept on C06 (no composite).

### Lessons

None new.
## PM candidate-review gate, SDXL (2026-10-06, decision 141)

The PM viewed each source image beside its final candidate: the composite, or the raw image for C06, which has no composite. The SHA-256 of each viewed image was checked against the request artifact. Each decision was then parsed with `parse_candidate_review`. All six are rejected, with the same outcome as `wp8-final-e`.

| Row | Decision | Rationale | SHA-256 prefix |
|---|---|---|---|
| C01 | reject | About twenty thin white-gold rays with a glow; not a gold circular eight-ray sun emblem | `60233cd2528b1997` |
| C03 | reject | The lake reflects the house and trees only; the mountains are not reflected | `73c1c23f55989454` |
| C06 | reject | A different scene; preservation fails; a global edit has no composite, so it is not certifiable | `e1677dd434434b14` |
| C07 | reject | The umbrella stays on the ground; the woman's identity, clothing and view changed | `2fad74b49d775fc1` |
| C10 | reject | Both end shirts stay light gray | `7f159024104fd440` |
| C12 | reject | Two emblems instead of one centered emblem | `80610ca6474be5b1` |

**Next:** the operator runs `candidate-review`, then `ground` only if the plan asks for it, then `seal-families` and `admit-qwen`, and stops at the Qwen fork gate.

## Attempt 1 (round 4: candidate-review and ground done; held before `seal-families` on a create-only ordering question)

Host and model as before. HEAD `b539df1` (only `tasks/` changed); `git diff --quiet HEAD -- src scripts configs` clean. 6 PM candidate decisions (all reject) present. VRAM 0 MiB, no listener. No GPU editor generation this round.

### Result

| Step | Result |
|---|---|
| `candidate-review --confirm-live` (14:18:57-14:20:03) | **exit 0**, `invalid` empty: C01, C03, C06, C07, C10, C12 all `rejected` (no 409, no stop) |
| `ground` | exit 0, `status: not_passed`, `reason_code: c2_grounding_gate_not_passed`, `closed_rows: []`. Required: `report` marks "grounding phase is unprocessed" as blocking when no ground record exists (`wp8_report.py:1043`), and `ground` refuses after the family seal (`require_families_unsealed`). This profile has no placement cases (`placement_case_ids` empty; the freeze has no placement stratum), so no annotation or review request exists and no row closed |
| `seal-families`, `admit-qwen`, Qwen plan, Qwen fork requests | **not run (held, see below)** |

### Why I stopped before `seal-families`

`wp8_report.py:1045-1046` adds "dilation selection is unprocessed" to the blocking list whenever `dilation-selection.json` does not exist, and `select_dilation` refuses after the family seal (`require_families_unsealed`, `wp8_evaluation.py:3129`). `seal_editor_families` itself accepts a missing selection (`_selection_sha256` returns None). Your order skips `select-dilation`, so sealing now would freeze the run with no selection and the report's `run_accounting` could never become complete (create-only, no later repair; this is the same class of problem as phase E round 5b, in the opposite direction).

With this profile `select-dilation` cannot select anything whatever the scores are: `dilation.max_case_variants_per_editor` is 0 and `probe_widths` is empty, so it freezes an empty selection and adds no row (the score-ordering lesson of phase E does not apply). I did not run it because the brief ordered the steps and the command is create-only. The scores for the six SDXL rows are all rejects anyway.

### What the PM must decide (recommended: option 1)

1. Allow `select-dilation` now (empty selection, CPU, no GPU), then `seal-families`, `admit-qwen`, Qwen plan, fork requests. Recommended.
2. Keep the brief's order: seal without a selection; the report then lists "dilation selection is unprocessed" as a recorded `not_run` residual.

Command for option 1: `& $wp8Python scripts/wp8_editor_comparison.py select-dilation --project-root $wp8Root --run-root runs/r2-editor-comparison/wp8-final-q`.

### Qwen fork packets of `wp8-final-e`, for the PM to rebind

`runs/r2-editor-comparison/wp8-final-e/review/main--<case>--N--qwen-image-images-edit--off--initial--0px.fork.json` for C01, C03, C04, C06, C07, C10, C12 (hash prefixes in the PM fork-gate record of `tasks/R2_FINAL_GPU_PHASE_E_TASK.md`; drafter notes in `.tmp/wp8-operator/fork-drafts-e-qwen/`). Child-specific identity fields (`child_job_id`, `child_idempotency_key`, `lineage_id`, `capability_id`, `config_sha256`, `child_output_dir`, `packet_path`, `service_id`) must come from the new `wp8-final-q` requests, which do not exist yet.

### Configuration audit

No configuration value changed. No source, test or contract change. Scratch helpers only (`run-cr-q.ps1`, `q_rows.py`, `q_slots.py`, `q_slots2.py`).

### not_run

`select-dilation` (held), `seal-families`, `admit-qwen`, Qwen fork, support-preview, execute (telemetry), candidate-review, seal, validate, emitted-image list, scoring, report, delivery.

### Four labels

- **Current status:** REVIEWING; waiting for the PM's answer on `select-dilation`. Nothing is running.
- **What was already done:** SDXL candidate-review (6 rejects settled) and `ground` (not_passed, no rows).
- **What the next agent must do:** after the answer, `select-dilation` (if option 1), `seal-families`, `admit-qwen` (report the admission record against the refs-0 report `runs/r2-final/20261006-031449/qwen-wp8-images-edit/images-edit-capability.json`), then list the Qwen fork requests and stop.
- **What must not be repeated:** do not rerun candidate-review or ground; do not seal before the question is answered.

### Lessons

Before any create-only command, check which later report gates need its output (here: `select-dilation` must precede `seal-families` for a complete `run_accounting`, even when it selects nothing).

## Attempt 1 (round 4b: select-dilation, seal-families, admit-qwen, Qwen fork requests; stopped at the Qwen fork review gate)

Host and model as before. HEAD `b539df1`-descendant (tasks only); `git diff --quiet HEAD -- src scripts configs` clean. PM chose option 1 (decision recorded by the coordinator). No GPU editor generation; no model loaded; VRAM 0 MiB, no listener before or after.

### Result

| Step | Result |
|---|---|
| `select-dilation` | exit 0. `dilation-selection.json` sha256 `f642bb451bc4995c8233b3b945a215025f48b3e917c07c3fe283bebeed0422ba`. **Empty confirmed:** `cap` 0, `widths` [], `rows` [], family sdxl `status: not_run`, `reason: no_eligible_defect`, `selected` []. Excluded rows are listed with `score_missing` (C01, C03, C07, C10, C12), `no_generation` (C04) and `no_local_mask_candidate` (C06) |
| `seal-families` | exit 0. `family-seal.json` sha256 `a6f14f0d3756d6042cb1f9b0a3d72589a7bf7608f4a5442aa9d566adf5cd23af` (binds the empty selection) |
| `admit-qwen` | exit 0, **`status: admitted`**, `reason_code` null, `detail` null |
| Qwen plan step | not needed: the Qwen units reuse the shared plans (no new planner call) |
| `run-phase fork --confirm-live` (Qwen) | exit 0, `forked` [], `refused` [], `invalid` []: no packets yet; it wrote the 7 Qwen fork requests. No Qwen editor started |

### Admission record (`runs/r2-editor-comparison/wp8-final-q/qwen-admission.json`)

Schema `r2-wp8-qwen-admission-v1`, decision `131`, route `qwen-image-images-edit`, `family_seal_sha256` as above, `freeze_sha256` `edb725fe...481421`, profile `qwen-image-images-edit-plan` (bytes sha256 `e9108d3b...20dcef`, config sha256 `3ee77d2a...5967eb`), source profile `configs/evaluation/wp8q-wp8-qwen.local.yaml` sha256 `abe99260...b261fb20b`. Evidence check: the 10 binding lines are all `OK`, including `.editor.openai_images_routes.qwen-image-images-edit.capability_evidence_path ./runs/r2-final/20261006-031449/qwen-wp8-images-edit/images-edit-capability.json` (the refreshed refs-0 report, so the admission is bound to it), and the composition entries are OK.

### Pending Qwen fork requests (7 rows, same 7 parents; all parent ETags match the store)

Requests: `runs/r2-editor-comparison/wp8-final-q/review-requests/main--<case>--N--qwen-image-images-edit--off--initial--0px.fork.json`. Packet to write: the request's `packet_path`, `runs/r2-editor-comparison/wp8-final-q/review/<same slug>.fork.json`. Service `qwen-image-images-edit`, capability `qwen21-references-8246d9953b37639530450db4`. Detail table (child job IDs, sources): `.tmp/wp8-operator/pending-qq.json`.

| Case | Packet | Allowed plan sources | Parent state | Deadline (UTC, 2026-10-07) | Child job |
|---|---|---|---|---|---|
| C01 | v2 | stronger_model_simulation, reviewer_corrected | needs_review | 05:58:53 | `wp8-wp8-final-q-fb5d4fb8b590314c9500` |
| C03 | v2 | same | needs_review | 05:59:12 | `...-e3d3de8ef087ca06d321` |
| C04 | v1 | stronger_model_simulation | needs_review | 05:59:20 | `...-27743c04a6bad8ca62bf` |
| C06 | v1 | qwen_live_parent, reviewer_corrected | awaiting_plan_review | 05:59:32 | `...-9066da08dc6cf20eaed5` |
| C07 | v2 | stronger_model_simulation, reviewer_corrected | needs_review | 05:59:46 | `...-bd597611ef17d6a55525` |
| C10 | v2 | same | needs_review | 05:59:53 | `...-2a44b6e84ba2cd292099` |
| C12 | v2 | same | needs_review | 06:00:02 | `...-62989445dc448202b362` |

Consuming command: `& $wp8Python scripts/wp8_editor_comparison.py run-phase --project-root $wp8Root --run-root runs/r2-editor-comparison/wp8-final-q --phase fork --confirm-live`. The `wp8-final-e` Qwen packets for the same cases are `runs/r2-editor-comparison/wp8-final-e/review/main--<case>--N--qwen-image-images-edit--off--initial--0px.fork.json` (hash prefixes in the phase E Qwen fork-gate record; drafts in `.tmp/wp8-operator/fork-drafts-e-qwen/`). The request's 10-hex job-ID suffixes equal phase E's, but the job-ID prefix contains the run id, and the ETags, digests, lineage and output directories differ, so the packets must be rebound from the new requests, not copied.

### Configuration audit

No configuration value changed. No source, test or contract change.

### not_run

Qwen support-preview, Qwen execute (telemetry `qwen-resources-q.csv`), Qwen candidate-review, seal, validate, emitted-image list, scoring, report, delivery.

### Four labels

- **Current status:** REVIEWING, blocked on the PM's 7 Qwen fork packets. Nothing is running.
- **What was already done:** SDXL family complete and sealed (all candidates rejected, dilation selection empty, ground not_passed), Qwen admitted on the refs-0 report, Qwen fork requests written.
- **What the next agent must do:** after the packets are filed, run `fork`, then `support-preview` (stop for v3 decisions), then `execute --family qwen_image_2_1` with `sample_resources.ps1 -Out .tmp/wp8-operator/qwen-resources-q.csv`, 300 s cool-down (last GPU use 14:15 SDXL, long past) and the 16.3 GiB RAM gate; list foreign python PIDs at the start; read the family baseline state before any resume.
- **What must not be repeated:** do not rerun `seal-families`, `admit-qwen`, `select-dilation` or `ground` (create-only); do not resume a family after a first-row stop without reading the baseline.

### Lessons

As in round 4: run `select-dilation` before `seal-families` even when dilation is disabled (the report requires the frozen selection).
## PM fork-gate review, Qwen-Image-2.1 (2026-10-06, decision 141)

- **Drafter:** a fresh Opus 5.5 agent; its sheet is `.tmp/wp8-operator/fork-drafts-qq/REVIEW_SHEET.md`. Each draft rebinds the `wp8-final-e` Qwen packet for the same case.
  - Each draft passed the real `fork_reviewed_child` on a scratch copy of the q store. The real store was unchanged: 371 files, same database hash.
  - Two negative controls on C01 were refused as expected: the unmodified e packet (lineage mismatch) and a draft carrying the e prompt ID (`ledger_prompt_identity_mismatch`).
  - The Qwen plans and ledgers equal the SDXL q packets and the shared comparison records for all 7 cases.
- **PM check:** a script compared each draft with the e packet, field by field.
  - The only changed fields are the identity set accepted at the SDXL gate. Every changed value appears in the q request, except `reviewed_at` (`2026-10-06T07:27:13+00:00`).
  - For v2 rows, `reviewed_ledger.original_prompt_id` equals `<q parent job id>-original`.
- **Filed byte for byte into `review/`** (SHA-256 prefix):

| Case | Packet | SHA-256 prefix |
|---|---|---|
| C01 | v2, `hat` alternative | `0102e4b72ac59b4a` |
| C03 | v2 | `d5f93c3a770d433c` |
| C04 | v1 | `b88d1e3b3b47ce03` |
| C06 | v1, Qwen live parent | `090219c818e2581a` |
| C07 | v2 | `4dbc1d44738a7163` |
| C10 | v2 | `fb3e0522f529727e` |
| C12 | v2, `hat` alternative | `a9a54b309c20dff9` |

- **Next:** the operator runs `fork`, then `support-preview`, and stops at the Qwen preview approval gate. At that gate the Qwen v3 decisions must accept the same candidates as the SDXL q decisions.

## Attempt 1 (round 5: Qwen fork and support preview; stopped at the Qwen support-preview approval gate)

Host and model as before. HEAD `7eb81be` (only `tasks/` changed); `git diff --quiet HEAD -- src scripts configs` clean. 7 PM Qwen fork packets present. Run `wp8-final-q`.

### Result

| Phase | Result |
|---|---|
| Preflight | VRAM 0 MiB, free RAM 20.1 GiB (gate 16.3), no listener on 8070/8090/8100-8102; last GPU use 14:15 (SDXL execute), fork started 14:36:20 |
| `fork --confirm-live` (14:36:20-14:37:00) | exit 0: forked 7 (C01, C03, C04, C06, C07, C10, C12), refused 0, invalid 0 |
| `support-preview --confirm-live` (14:37:00-14:40:19) | exit 0: previewed 7, refused 0, `failure_reasons` empty. SAM owned by the harness; no Qwen editor started, no generation debit |
| Teardown | VRAM 0 MiB, no listener, no operator process |

### Rows closed at preview

None. All 7 rows have a decision request. C04 carries the reason code `envelope_area_fraction_exceeded` as a hint (envelope not built), exactly as the SDXL q preview; it is a hint for the reviewer, not a stored refusal, and without a decision it will stay `decision_absent`. The Qwen rows have only a `01-plan` receipt so far, no preview-stage closure receipt.

### Per-row approval material

- Table (decision request, decision path, job ID, deadline, preview bundle and digest, `expected_bundle_sha256`, `expected_job_etag`, `approved_plan_sha256`, regions and candidates with scores, areas, boxes, mask SHA-256, mask and overlay paths): `.tmp/wp8-operator/previews-qq.json` (script `summarize_previews_qq.py`).
- Decision requests: `runs/r2-editor-comparison/wp8-final-q/review-requests/main--<case>--N--qwen-image-images-edit--off--initial--0px.decision.json`. Decision file to write (v3): `runs/r2-editor-comparison/wp8-final-q/review/<same slug>.decision.json`.
- Full-size masks and overlays: `.tmp/wp8-operator/support-masks-q/main--<case>--N--qwen-image-images-edit--off--initial--0px/`.
- Deadlines (child `deadline_at`, UTC, 2026-10-07): C01 07:36:27, C03 07:36:33, C04 07:36:38, C06 07:36:43, C07 07:36:48, C10 07:36:53, C12 07:36:58.

| Case | Regions: candidates (id, score, area px) | Reason code |
|---|---|---|
| C01, C12 | cap: `0000-5251fdc6d4e3` 0.9102, 277881 | none |
| C03 | lake: `0000-009104207207` 0.8203, 362138; `0001-1072d9330801` 0.5469, 18045 | `sam_review_required` |
| C04 | children: `0000-0fb891a14556` 0.9805, 137023; `0001-5a77ed6e021a` 0.9805, 140357; `0002-3144b309b471` 0.9766, 159162 | `envelope_area_fraction_exceeded` |
| C06 | none (global edit) | none |
| C07 | woman: `0000-0ca3adc533a9` 0.9805, 165424; `0001-7deccaac7730` 0.5391, 2119. umbrella: `0000-80c52a597b6c` 0.9766, 94106 | `sam_review_required` (woman) |
| C10 | left shirt: `0000-dcf86e1c0595` 0.9844, 62003; `0001-c3b739454a4a` 0.9844, 57760. right shirt: `0000-e2cb7680a65b` 0.9883, 62125; `0001-229f937881f6` 0.9883, 57764 | `sam_review_required` (both) |

### Programmatic comparison with the SDXL q previews of the same cases

For all 7 rows (`summarize_previews_qq.py`): region IDs, candidate IDs, scores, areas, boxes, mask SHA-256, envelopes and reason codes are **identical**; the hash of the candidate lists is **identical**; and the hash of the whole stored SAM `response` object is **identical** (e.g. C01 `6123d2248923...` on both, C10 `f79ae086a28f...`). The SAM output is therefore reproducible across routes, and the decisions can accept the same candidate IDs as the SDXL q decisions (C01/C12 cap 0000; C03 lake 0000; C07 woman 0000 and umbrella 0000; C10 left shirt `dcf86e...`, right shirt `229f93...`). The bundle digests differ per row by design (they bind each row's own job).

Consuming command (do not run before the PM files decisions): `& $wp8Python scripts/wp8_editor_comparison.py run-phase --project-root $wp8Root --run-root runs/r2-editor-comparison/wp8-final-q --phase execute --family qwen_image_2_1 --confirm-live`, wrapped in `sample_resources.ps1 -Out .tmp/wp8-operator/qwen-resources-q.csv`, after the 300 s cool-down (last GPU use 14:40 SAM) and the 16.3 GiB RAM gate; foreign python PIDs listed at the start.

### Configuration audit

No configuration value changed. No source, test or contract change.

### not_run

Decisions, Qwen execute (telemetry), Qwen candidate-review, seal, validate, emitted-image list, scoring, report, delivery.

### Four labels

- **Current status:** REVIEWING, blocked on the PM's Qwen v3 decisions (6 rows need one; C04 will probably stay `decision_absent`). Nothing is running.
- **What was already done:** Qwen fork 7 of 7, support preview 7 of 7, masks extracted, comparison with SDXL q (identical), teardown clean.
- **What the next agent must do:** after the decisions, run `execute --family qwen_image_2_1` with telemetry, cool-down and RAM gate; if it stops on the first row, read the family baseline state and report before any resume; then Qwen `candidate-review`, `seal`, `validate`, emitted-image list.
- **What must not be repeated:** do not rerun Qwen fork or support-preview; do not hand-edit `forks/`, `support-previews/` or `store/`.

### Lessons

None new.
## PM support-preview gate review, Qwen-Image-2.1 (2026-10-06, decision 141)

- **Drafter:** the same Opus 5.5 drafter as the SDXL gate. It rebound the PM's `wp8-final-e` Qwen v3 decisions; its sheet is `.tmp/wp8-operator/decision-drafts-qq/DECISION_SHEET.md`.
  - The Qwen and SDXL q previews differ only in `job_id` and `config_sha256`; the SAM output and the response hashes are byte-equal.
  - Each draft passed the harness checks, the real `bind_comparison` against the existing SDXL q comparison records, and the real plan registration on a scratch store copy. The real run tree (477 files) was unchanged.
  - Two negative controls on C10 were refused by both the harness and the store.
- **PM check:** a script compared every draft with the e Qwen decision and with the filed SDXL q decision.
  - **Changed fields:** exactly the 9 identity values from the q Qwen request, plus `reviewed_at` (`2026-10-06T07:42:57+00:00`).
  - **Unchanged from the q request:** plan digest, capability, service, actor and seed.
  - **Equal to the SDXL q decision:** accepted and plural candidates.
- **C04** stays `decision_absent`.
- **Filed byte for byte into `review/`** (SHA-256 prefix):

| Case | SHA-256 prefix |
|---|---|
| C01 | `622950bce078bbcd` |
| C03 | `4330315dcef3bcaf` |
| C06 | `e5860b37ba5372c3` |
| C07 | `6fcffab3e6242dfc` |
| C10 | `fd3cf611294a2f06` |
| C12 | `1e666a6666eed2d6` |

- **Next:** the operator runs `execute --family qwen_image_2_1` with telemetry, after the cool-down and the RAM gate.

## Attempt 1 (round 6: Qwen execute; exit 0; at the Qwen candidate-review gate)

Host and model as before. HEAD `a1ce3a0` (only `tasks/` changed); `git diff --quiet HEAD -- src scripts configs` clean before and after. 6 PM Qwen v3 decisions present. Run `wp8-final-q`.

### Result

| Step | Result |
|---|---|
| Preflight | VRAM 0 MiB, free RAM 19.5 GiB (gate 16.3, no wait needed), no listener on the owned ports; last GPU use 14:40:19 (SAM), start 14:45:57 (338 s). Foreign python PIDs at the start: 12816, 16780, 18524, 28772, 34804, 40876 (review agents' pytest; not touched) |
| `execute --family qwen_image_2_1 --confirm-live` (14:45:57-15:53:27, about 67 min, with `sample_resources.ps1`) | **exit 0**, `invalid` empty, `recovered` empty, **no phase stop** |
| Teardown | VRAM 0 MiB, no listener, no operator python, editor or sampler process |

Family baseline (`baselines/qwen-image-images-edit--*.json`): `frozen`, source `calibration`, 20 steps, first step 22.5 s, max step 11.5 s, tail 34.6 s, created by the C01 row (the first-row calibration works although C01 ended in `review`). All later rows ran against the frozen baseline.

### Per-row table (verification = machine final-report status, not an approved result)

Paths under `runs/r2-editor-comparison/wp8-final-q/candidates/<row_slug>/`; full detail in `.tmp/wp8-operator/exec-qq.json`. Hash-verified copies with the source: `.tmp/wp8-operator/candidates-qq/<row_slug>/{source,raw_candidate,composite_candidate,support_mask}.png` (all 6 rows; C06 has no composite or mask).

| Row (Qwen) | State | Verification (reason codes) | preservation_strategy | Composite | Steps | Gen s | Candidate s | Planning s | Row total s | Baseline at row |
|---|---|---|---|---|---|---|---|---|---|---|
| main C01 | **review** / `candidate_outcome_not_retry_safe` (job `needs_review`) | **timed_out (`deadline_exceeded`)**, terminal stage `result_gate` | deterministic_composite | yes (support 50398 px) | 20/20 | 280.3 | 308.3 | 19.1 | 383.2 | calibrating |
| main C03 | candidate_pending_review | not_completed (mandatory_visual_failure, mandatory_requirement_failed) | deterministic_composite | yes | 20/20 | 265.3 | 287.4 | 8.6 | 361.6 | frozen |
| main C06 | candidate_pending_review | not_completed (visual, requirement) | deterministic_composite | **no** (global edit; raw only) | 20/20 | 265.8 | 283.8 | 13.2 | 357.5 | frozen |
| main C07 | candidate_pending_review | needs_review (uncertain_new_issue) | deterministic_composite | yes | 20/20 | 276.0 | 301.5 | 7.3 | 374.6 | frozen |
| main C10 | **review** / `candidate_outcome_not_retry_safe` (job `needs_review`) | **timed_out (`deadline_exceeded`)**, terminal stage `result_gate` | deterministic_composite | yes | 20/20 | 285.2 | 312.6 | 9.6 | 388.8 | frozen |
| main C12 | candidate_pending_review | not_completed (visual, requirement, preservation) | deterministic_composite | yes | 20/20 | 277.0 | 299.7 | 8.6 | 375.8 | frozen |
| main C04 | decision_absent (no generation, no receipt) | n/a | n/a | n/a | n/a | n/a | n/a | n/a | n/a |

Every executed row: `resources_returned` true, no watchdog trigger. Jobs were created 07:36Z on 2026-10-06 with a 24 h job deadline (07:36Z on 10-07), so about 22.7 h remained when the phase ended; per-row totals of 357-389 s are far below that and below the 1640 s `candidate_timeout_seconds`.

### Two rows ended without a candidate request (C01, C10) - needs the PM's reading

Both have a generated candidate, a composite, a support mask and a final report with status `timed_out` / `deadline_exceeded` at `result_gate`, although the candidate stage took only 308 s and 313 s (the four other rows took 284-302 s and did not time out). The visual verification payload exists for both (`recommendation` `review` for C01 and `reject` for C10). C01 reproduces the `wp8-final-e` Qwen C01 result exactly (same raw `523dab2e9899cec3...` and final `82704d126f67c3f6...` hashes, same `timed_out` status, same seed); C10 is a new instance. Which internal deadline fired is not recorded in the receipt (not investigated, not reproduced; I did not read service logs or change anything). Their candidate copies are in `candidates-qq/` for visual reference only: no candidate-review request exists for them, so they cannot be accepted or rejected; they stay `review`.

### Peaks (CSV `.tmp/wp8-operator/qwen-resources-q.csv`, 735 samples at 5 s)

Board VRAM peak 3998 MiB (C01 window; per row 3512-3998 MiB; 0 MiB between rows and after the phase). Sum of all python processes' RSS: peak 5420 MB (C06), per row 4861-5420 MB, idle floor 0-146 MB. The RSS sums every python process on the machine (including the review agents' pytest), so it is an upper bound, though the values stay in a narrow band, which suggests little foreign load.

### Pending candidate-review requests (4 rows)

Requests: `runs/r2-editor-comparison/wp8-final-q/review-requests/main--<case>--N--qwen-image-images-edit--off--initial--0px.candidate.json`. Decision file to write: `runs/r2-editor-comparison/wp8-final-q/review/<same slug>.candidate.json` (`r2-wp8-candidate-review-v1`, as in the SDXL round). Job deadlines (UTC, 2026-10-07): C03 07:36:33, C06 07:36:43, C07 07:36:48, C12 07:36:58. Job IDs and ETags (match the requests): C03 `wp8-wp8-final-q-e3d3de8ef087ca06d321` / `3f3f36a7...d4f354`, C06 `...-9066da08dc6cf20eaed5` / `1e8bf955...b64bf`, C07 `...-bd597611ef17d6a55525` / `d6c59462...cab2b`, C12 `...-62989445dc448202b362` / `15215881...87bd4`.

**Heads-up:** C06 has `deterministic_composite` but no composite, so an `accept` on it is refused (HTTP 409 and a phase stop); check before filing.

Consuming command (not run): `& $wp8Python scripts/wp8_editor_comparison.py run-phase --project-root $wp8Root --run-root runs/r2-editor-comparison/wp8-final-q --phase candidate-review --confirm-live`

### Configuration audit

No configuration value changed this round (Qwen `candidate_timeout_seconds` 1640 was in force). No source, test or contract change. Scratch helpers only (`run-exec-qwen-q.ps1`, `summarize_exec_qq.py`, `q_review_rows.py`, `q_timings.py`, `q_copy_review_rows.py`).

### not_run

Qwen candidate-review, `seal`, `validate`, emitted-image list, scoring, report, delivery.

### Four labels

- **Current status:** REVIEWING at the Qwen candidate-review gate. Nothing is running.
- **What was already done:** Qwen execute complete (4 candidates pending review, C01 and C10 `timed_out` at the result gate, C04 `decision_absent`); candidates extracted; teardown clean.
- **What the next agent must do:** after the PM files up to 4 candidate decisions, run `candidate-review`, then `seal`, `validate` and the emitted-image list (`wp8_report.emitted_images`).
- **What must not be repeated:** do not rerun Qwen execute; do not run `candidate-review` with an accept on C06; do not resume any family.

### Lessons

None new. Observation for the PM: the `timed_out`/`deadline_exceeded` result-gate outcome recurs for Qwen rows (C01 in e and q, C10 in q) although the candidate stage is far below its configured timeout; a root cause needs the service logs or a code reading outside this operator task.
## PM candidate-review gate, Qwen-Image-2.1 (2026-10-06, decision 141)

The PM viewed each source image beside its final candidate (the raw candidate for C06, which has no composite). The SHA-256 of each viewed image matched the request artifact, and every decision parsed with `parse_candidate_review`. All four are rejected.

| Row | Decision | Rationale | SHA-256 prefix |
|---|---|---|---|
| C03 | reject | The mountains are not reflected; a seam is visible at the left shoreline | `21427fccdd44899b` |
| C06 | reject | A plausible twilight relight, but a global edit has no composite, so it is not certifiable | `29383b5689a9e462` |
| C07 | reject | The umbrella is held overhead, but a ghost outline of the removed umbrella stays on the pavement and the handle is detached | `3af687a167c29f3f` |
| C12 | reject | About twenty uneven rays, not an eight-ray emblem; a rectangular texture patch is visible on the band | `c05a5740e121b4df` |

**C01 and C10** have no request. Both ended `timed_out` / `deadline_exceeded` at `result_gate`, with candidate times of 308-313 s, even though the candidate timeout is 1640 s. A read-only root-cause investigation (Opus 5.5) is running.

**Next:** the operator runs `candidate-review` and then stops before `seal` until the PM has read the root cause.

## Attempt 1 (round 7: Qwen candidate-review; `seal` held; create-only gate read)

Host and model as before. HEAD `fbaee3b` (only `tasks/` changed); `git diff --quiet HEAD -- src scripts configs` clean. 4 PM Qwen candidate decisions (all reject) present. No GPU use (state-only phase); VRAM 0 MiB, no listener. `seal` was not run, as instructed.

### Result

`candidate-review --confirm-live` (15:57): **exit 0**, `invalid` empty. C03, C06, C07 and C12 all `rejected`. No 409, no stop.

### Settled state of every Qwen row (receipt chain, last receipt)

| Row | Receipts | Final stage / outcome / reason |
|---|---|---|
| main C01 | 01-plan, 02-execute | execute / **review** / `candidate_outcome_not_retry_safe` (job `needs_review`; final report `timed_out`, `deadline_exceeded`; 1 generation) |
| main C03 | 01-plan, 02-execute, 03-review | review / rejected / `candidate_rejected_by_review` |
| main C04 | 01-plan | plan / review / `planning_requires_review` (no decision, no generation) |
| main C06 | 01-plan, 02-execute, 03-review | review / rejected / `candidate_rejected_by_review` |
| main C07 | 01-plan, 02-execute, 03-review | review / rejected / `candidate_rejected_by_review` |
| main C10 | 01-plan, 02-execute | execute / **review** / `candidate_outcome_not_retry_safe` (job `needs_review`; final report `timed_out`, `deadline_exceeded`; 1 generation) |
| main C12 | 01-plan, 02-execute, 03-review | review / rejected / `candidate_rejected_by_review` |
| main C01 (W, with references) | 01-prepare | prepare / unsupported / `references_not_qualified` |
| cancel_probe C03 | 01-prepare | prepare / not_run / `qwen_main_cases_only_decision_131` |

### Create-only gates of `seal`, `validate`, `report` (read from `wp8_evaluation.py` and `wp8_report.py`)

**`seal`** (`seal_run`, `wp8_evaluation.py:3562`). Requires: no manifest yet; `verify_family_seal` passes (done: `family-seal.json`); every row's generation count equals its debit (`_check_debits`); the manifest fits `max_manifest_bytes`. It records the dilation selection digest (done, empty), the Qwen admission digest (done), `qwen_phase_status` (here `ran`, so delivery label `three_editor`) and the digests of the sealed directories `profiles, plan, forks, comparisons, review-requests, review, phases, baselines`. It does **not** check scores, the PM sample, grounding or accounting completeness, and it has no repair path: after it, every phase, review, candidate decision, `ground`, `select-dilation` and `seal-families` refuses (`require_unsealed`). So nothing else can be added to those directories after the seal. The `scores/` directory is not sealed.

**`validate`** (`validate_run`, line 3623). Read-only re-check of freeze, family seal, selection digest, Qwen record, rows against receipts on disk, debits, sealed files and ledger. Needs only the manifest. It cannot find anything the seal accepted unless a file changed.

**`report`** (`render_report`, `wp8_report.py:1922`). Needs the manifest and `validate` (`_require_sealed`), then writes a new create-only version each call (so it can be rerun). It does not raise on missing scores; it lists them under `blocking` and marks gates incomplete. It raises only for a PM sample naming an image the run did not emit, or a ground record that enables `approved_scope`. Completeness gates it computes:
- **run_accounting:** every row must be `_row_processed` (receipt-allowlist based), the `ground` record must exist (done, `not_passed`) and the dilation selection must exist (done, empty);
- **scoring:** every emitted image has a primary score, the PM sample is frozen, every sampled image has a PM score, and disagreements are adjudicated;
- **lifecycle:** every generating row has a release receipt with resources returned and a watchdog, with no unmatched job-begin and no release-failure phase stop;
- **delivery:** set only by `record-delivery` after the PM publishes.

### Scores: before or after `seal`?

- **Primary scores** (`import-scores`, `wp8_report.py:343`) do not require the seal and the `scores/` directory is outside the manifest, so they may be imported before or after the seal. In this run nothing depends on them before the seal: `select-dilation` already froze an empty selection (dilation disabled), so the phase-E trap does not recur.
- **`select-pm-sample`** requires the sealed, valid run and a primary score for **every** emitted image (otherwise it refuses with the missing count). Emitted images are those of each row's latest receipt (`emitted_images`): currently **22** (SDXL raw 6, final 5; Qwen raw 6, final 5; C06 has no final), listed with full hashes in `.tmp/wp8-operator/emitted-images-q.json`. This includes the Qwen C01 and C10 candidates even though they have no review stage. Scores must bind each candidate's current SHA-256 and judge exactly the case's mandatory requirement IDs.
- **PM scores and adjudications** only after the PM sample exists, so only after the seal.
- Order for this harness: `seal`, `validate`, primary scores (any time, but before `select-pm-sample`), `select-pm-sample`, PM scores and adjudications, `report`, `record-delivery`. Score imports are create-only per record and the whole import is validated first, so import each batch once.

### Defect for the PM to rule on BEFORE `seal` (accounting trap, proven by code reading and a read-only probe)

`_row_processed` (`wp8_report.py:702`) treats a receipt as terminal only if its reason is on an allowlist. For `execute`-stage `review` receipts, `_TERMINAL_STOPS[REVIEW]` (line 666) holds only `placement_review_required`, `planning_requires_review`, `plan_ready_not_authorized_for_frozen_disposition` and `candidate_routes_exhausted`. **`candidate_outcome_not_retry_safe` is not on it**, and a `timed_out` final report produces no candidate-review request, so C01 and C10 cannot reach a review receipt. Read-only probe on the current receipts (`.tmp/wp8-operator/q_accounting.py`): of 39 rows, exactly **2 are unprocessed: Qwen C01 and Qwen C10** (ground and selection are present). So `report` will list "2 rows are unprocessed", `run_accounting` can never become complete for this run, and no operator action fixes it (the seal is final, the receipts are create-only). The same applied to the Qwen C01 row of `wp8-final-e`. This is not caused by sealing; sealing only freezes it. Options: (1) seal and report the two rows honestly as accounting-incomplete with their stored reason (a residual); (2) a report-code change adding the reason to the allowlist, which is a source change outside this operator task (it would not alter the sealed run, because accounting is computed at report time, but it touches a tracked file and evidence scopes); (3) wait for the root-cause read of the `result_gate` timeout, as the PM planned.

### Configuration audit

No configuration value changed. No source, test or contract change. Scratch helpers only (`run-cr-qq.ps1`, `q_settled.py`, `q_accounting.py`, `list_emitted_q.py`).

### not_run

`seal`, `validate`, emitted-image scoring and import, `select-pm-sample`, PM scores, `report`, delivery.

### Four labels

- **Current status:** REVIEWING; all execution and review phases are complete; holding before the create-only `seal` at the PM's request. Nothing is running.
- **What was already done:** every row of `wp8-final-q` has its final receipt (settled table above); ground, selection, family seal and Qwen admission exist; the emitted-image list (22 images) exists.
- **What the next agent must do:** after the PM's ruling on the accounting residual and the timeout root cause: `seal`, `validate`, then Sol scoring and `import-scores`, `select-pm-sample`, PM scores, `report`.
- **What must not be repeated:** do not rerun candidate-review, execute, ground, select-dilation, seal-families or admit-qwen; do not run `seal` before the PM answers; do not import a score batch twice.

### Lessons

Before a create-only seal, probe the report's own accounting allowlist (`_row_processed`) against the final receipts; a receipt reason that is not on `_TERMINAL_STOPS` leaves the run permanently accounting-incomplete.

## Attempt 1 (round 8: seal, validate, emitted-image list; stopped before scoring)

Host and model as before. HEAD `fbaee3b`... (tasks-only commits since); `git diff --quiet HEAD -- src scripts configs` clean before and after. PM chose option 1 (seal as is, pending user review) and recorded the root cause of the C01/C10 `result_gate` timeout in `.tmp/wp8-operator/qwen-timeout-rca.md` (Images Edit route runs the pipeline on the 300 s support deadline; R3 fix). No GPU use; VRAM 0 MiB, no listener.

### Result

| Step | Result |
|---|---|
| `seal` | exit 0. Manifest `runs/r2-editor-comparison/wp8-final-q/manifest.json`, sha256 `70d6e937554e6ec59de2a989edcea4829803557934386e50c9741dbe19dedacf` |
| `validate` | exit 0, `status: valid`, manifest sha256 `70d6e937554e6ec59de2a989edcea4829803557934386e50c9741dbe19dedacf` (equals the seal digest), 39 rows, 13 generation debits (SDXL 6 + cancel probe 1 + Qwen 6), `qwen_phase_status: ran` (delivery label `three_editor`), no warning or refusal |
| Emitted-image list (`wp8_report.emitted_images`, read-only) | 22 images, as before: sdxl raw 6, final 5; qwen raw 6, final 5 (C06 has no final for either family). File `.tmp/wp8-operator/emitted-images-q.json` (every `row_slug`, `role`, full `candidate_sha256`, path, family), script `list_emitted_q.py` |

The Qwen C01 and C10 candidates are among the 22 (C01 raw `523dab2e9899cec3...`, final `82704d126f67c3f6...`; C10 raw `460cd29ace162d31...`, final `5184c7d0fa348426...`). The list is identical to the one probed in round 7.

### Known accounting residual (as ruled by the PM)

`report` will state that Qwen C01 and C10 are accounting-incomplete (`candidate_outcome_not_retry_safe`, not on the `_TERMINAL_STOPS` allowlist), so `run_accounting` stays incomplete; the fix is R3 work.

### Configuration audit

No configuration value changed. No source, test or contract change.

### not_run

Primary scoring and `import-scores`, `select-pm-sample`, PM scores and adjudications, `report`, delivery (all after this round, arranged by the PM).

### Four labels

- **Current status:** REVIEWING; the run is sealed and valid, scoring is next. Nothing is running.
- **What was already done:** all phases; seal and validate; the 22-image list.
- **What the next agent must do:** an external primary scorer scores all 22 images (bound to each full `candidate_sha256`, exactly the case's mandatory requirement IDs, rubric `configs/evaluation/wp8-rubric.yaml`), then `import-scores --score-file <json>` once, `select-pm-sample`, PM scores/adjudications, `report`, `record-delivery` by the PM.
- **What must not be repeated:** do not rerun `seal`; no further phase, execute or review receipts can be recorded; import each score batch once.

### Lessons

None new.