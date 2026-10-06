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