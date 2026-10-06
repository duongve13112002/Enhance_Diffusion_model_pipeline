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
