# R2 requalification after the CI fix 2 merge

## Assignment

- **Host and agent:** Claude Code, `sonnet-implementer-medium` (`claude-sonnet-5-5`, effort medium, skills `config-audit`, `gpu-live-run`, `handoff-report`).
- **Work:** live GPU requalification on the Windows host, following exactly the procedure of `tasks/R2_HARNESS_REQUAL_TASK.md` (Attempt 1), which follows `tasks/R2_CODEC_REQUAL_TASK.md`.
- **Difficulty:** medium. Effort is medium because the procedure, tools and stale-set method already exist and were used twice.
- **Main commit:** the commit that adds this file (on top of merge `9a4e30e`). At the start, confirm that `git diff --quiet 9a4e30e HEAD -- src scripts configs` is clean. If it is not, stop and report.

## Why

CI run `37446467035` on `de33caf` failed on Windows real-ACL tests. CI fix 2 (`tasks/R2_CI_FIX2_TASK.md`, merge `9a4e30e`) changed `secrets.py` and `windows_acl_adapter.py`, which sit in the FLUX HTTP, Qwen HTTP, served Images Edit and Gemini reference-influence hash scopes. On `9a4e30e`, `scripts/check_evidence_composition.py --project-root . configs/dev.yaml` reports 7 failures (the same set as last time):
- the flux2-klein and qwen-image listeners (HTTP qualification unavailable or invalid);
- the 5 served Images Edit routes: sdxl, flux2-klein, qwen-image, qwen-image-base and qwen-image-2048 ("implementation files changed since it ran: secrets.py, windows_acl_adapter.py").

`scripts/verify_evidence_bindings.py` exits 0.

## Configuration impact

None for settings. Only evidence paths, their `_sha256` lines and the HTTP `output_directory` values in `configs/dev.yaml` change; these are artifact-bound. No source, test, contract, schema or profile value changes.

## Required behaviour

1. **Stale set.** Confirm with the per-stage probe (copy the tools of `runs/r2-final/20261006-031449/tools/` into the new root) that exactly these 7 are stale and that SDXL base and service, FLUX base and service, Qwen 1536 base and service and Qwen 2048 base still validate. Regenerate only what is stale: steps 03, 06, 07, 10, 11, 11b and 13 of the last attempt.
   - **Skip 11c** (the unbound WP8-ID refs-0 report). No further WP8 run happens in R2; record it as `not_run` (reason: unbound, WP8 runs sealed).
   - Gemini reference reports in the stale scopes: `not_run` (cloud budget). Never call Gemini.
2. **Procedure.** Same order and settings as the last attempt: Qwen 1536 at N = 2; one heavy model at a time; about 300 s cool-down between heavy runs; free-RAM gate 17.5 GB (refuse rather than proceed); VRAM, process and port baseline before and after; launch the chain detached (not through the tool shell) and wait with a background waiter. Use distinct PowerShell variable names when patching copied tools (variables are case-insensitive).
3. **Records.** New evidence root `runs/r2-final/<UTC stamp>/`. Rebind `configs/dev.yaml`, touching only the lines named in Configuration impact. Both checkers must exit 0 on the final `configs/dev.yaml`.
4. **Tests.** Only the dev-profile reader, evidence-hash-scope, served-evidence and Qwen/FLUX route tests that read `configs/dev.yaml` (the same 10 files as last time); at most 2 workers, `--no-cov -p no:cacheprovider`, basetemp under `.tmp/cifix2-requal/`.

## Rules

- **Environment:** `.venv` only. No installs or downloads; preflight without `--download`. `PYTHONNOUSERSITE=1`, `PYTHONDONTWRITEBYTECODE=1`, TEMP and TMP under `.tmp/cifix2-requal/os`.
- **Secrets:** `.secrets/` is never opened, listed, searched or printed. Only project Python loads credentials.
- **Storage:** everything stays under the project root.
- **Process ownership:** stop every server, worker and subprocess you start. Never kill a process you did not start; leave the pre-existing PIDs 4532, 39768 and agy 24072 alone. No parallel GPU runs.
- **Do not change** source, tests or contracts, and make no git commits. The PM integrates.
- **Never ask the user.** Record a blocker and stop.
- **Cleanup:** delete your own `.tmp/cifix2-requal/` scratch; keep the evidence root; report the space reclaimed.

## Handoff

Append "Attempt 1" here with the result, the stale-set table (report, why, SHA-256, wall time, peak board MiB, peak RSS), the `configs/dev.yaml` diff summary, the checks table, the Configuration audit (rebinding only: artifact-bound), not_run, and the four labels.
