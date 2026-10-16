# Haiku 5.5 as the primary VLM of the merged step (decision 412)

Task: [R3_HAIKU_ARM_TASK.md](../../tasks/R3_HAIKU_ARM_TASK.md). Requirements R-258, R-261; decisions 236, 309, 315, 316, 321(2), 365, 382, 407, 412.

## What it is

User words (decision 412): "với VLM thì bạn có thể thay thế thành haiku 5.5 nha nhưng max call là 40 lần ko tính retry". In the 8 GB requalification window the merged VLM call goes to Claude Haiku 5.5 first and only. It is a labelled arm, not a default: every committed profile keeps `claude.escalation.roles.merged_vlm_primary` off, and [the overlay](../../configs/overlays/claude-haiku-primary-arm.example.yaml) is the only place that turns it on.

| Question | Answer |
|---|---|
| What moves | The merged call and its strict repair. Verification, count, placement, the editor and every other role keep the providers of the base profile. |
| Local VLM | Not called: no attempt before, no fallback after, no failure-rate window. `merged_vlm.local_attempts` and `local_timeout_seconds` are `null` exactly under the arm (a value there would be an ignored setting and is refused); `candidate_check` must be `structured_only`. |
| On failure | The job ends with its closed `claude_*` code (`claude_arm_window_exhausted`, `claude_job_not_registered`, `claude_setup_refused`, budget, deadline, provider); it is a failed arm job, never a pass and never a local retry. |
| Evidence | Role `merged_vlm_primary`, label `primary_vlm_route`, `claude-api` / `claude-haiku-5-5`. A run is one arm (`vlm-arm.json`, summary `vlm_arm`); the unblinder reports each arm on its own and never pools. The Haiku section carries the banner "Haiku 5.5 primary VLM arm (decision 412), not Qwen 2B evidence" and asserts no R-261 qualification. |

## The 40 calls

PM reading, pending user review (it can be widened by the user alone): **the 40 count calls, and a strict repair is a call**; only SDK transport retries are outside the 40. The profile bounds those (`claude.sdk_max_retries`), and each retry weighs the day and job caps (decision 321(2)).

- The window lives in the ledger, keyed on the authorizing decision (`claude_arm_windows.authorizing_decision` is the primary key and `arm_id` is `UNIQUE`). A reservation is admitted only in the same `BEGIN IMMEDIATE` transaction that counts the decision's non-cancelled arm calls (no time clause, so a clock step changes nothing; two processes cannot both take the last slot).
- Changing `arm_id` or `max_window_calls` in a profile grants nothing: the ledger refuses a second window under the decision and a changed ceiling. A new window needs a new decision from the user, whom the PM records in `tasks/DECISIONS_INDEX.md`.
- `AUTHORIZED_ARM_CEILINGS = {"412": 40}` in `claude_settings.py` is the only literal (safety-bound, source: the decision index). `max_window_calls` is a validated profile value no larger than the ceiling of its decision; an unknown decision is refused.
- Day caps stay (15 per host, 25 per key), so 40 calls take at least three days.

## The job list

The PM pre-registers the jobs: `scripts/r3_e2e/register_arm_jobs.py --plan <plan.json> --decision 412 --output configs/evaluation/<name>.json` writes a create-only manifest (`mode`, SHA-256 of the original prompt as the merged step sees it) and prints its digest. The profile pins path and digest (`primary_vlm_arm.job_manifest_path`, `job_manifest_sha256`); the runtime refuses a manifest that does not match or lists more jobs than the window, and the step refuses any job not in it before the ledger is touched. The example manifest is a placeholder.

## Verification status

CPU tests with labelled doubles only (`tests/unit/test_claude_arm_*.py`; a `no_network` guard fails any socket). No live Claude call, key read, GPU run or paid run has happened; Haiku plan quality is `not_run`. Any paid run needs the user's per-run go (decision 365).

## Known limits

- The arm is an exploratory sample of at most 40 jobs; its gate statuses are information, not a qualification.
- A profile renamed after the window opened reports `claude_ledger_refused` and counts as a sent call in the job label (conservative, nothing reaches the client).
- HTTP-mode runs do not hold the server profile, so they are `unlabelled_legacy`.
