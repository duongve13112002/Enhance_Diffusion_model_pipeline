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
