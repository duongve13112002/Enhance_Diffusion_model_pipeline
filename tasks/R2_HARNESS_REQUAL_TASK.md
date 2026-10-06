# R2 requalification after the CI-fix and harness-fix merges

## Assignment

- **Host and agent:** Claude Code, `sonnet-implementer-medium` (`claude-sonnet-5-5`, effort medium, skills `config-audit`, `gpu-live-run`, `handoff-report`).
- **Work:** live GPU requalification on the Windows host. It follows the documented procedure in `tasks/R2_CODEC_REQUAL_TASK.md`, Attempt 1.
- **Difficulty:** medium. Effort is medium because the procedure, tools and stale-set method already exist.
- **Main commit:** `b4da668`. At the start, confirm that `git diff --quiet b4da668 HEAD -- src scripts configs` is clean. If it is not, stop and report.

## Why

Since the last qualified push `06830a2`, the CI-fix merge (`d20499e`) and the harness-fix merge (`61eecac`) changed these files:
- `secrets.py`, `windows_acl_adapter.py`, `prompts.py`;
- `correction_review_operator.py`, `reviewed_authorizations.py`, `reviewed_placement.py`, `reviewed_plan_lineage.py`;
- `owned_service_events.py`, `owned_service_diagnostics.py`, `qwen_service.py`, `openai_embeddings.py`;
- `b3_cluster_smoke.py` and the `wp8_*` modules.

On `b4da668`, `scripts/check_evidence_composition.py --project-root . configs/dev.yaml` reports 7 failures:
- the flux2-klein and qwen-image listeners: their HTTP qualification is unavailable or invalid;
- the 5 served Images Edit routes: sdxl, flux2-klein, qwen-image, qwen-image-base and qwen-image-2048.

`scripts/verify_evidence_bindings.py` exits 0.

## Configuration impact

None for settings. Only evidence paths, their `_sha256` lines and the HTTP `output_directory` values in `configs/dev.yaml` change; these are artifact-bound. No source, test, contract, schema or profile value changes.

## Required behaviour

1. **Find the exact stale set on `b4da668`.** Use the per-stage probe (`probe_stale_reports.py` in `runs/r2-final/20261005-140016/tools/`) plus a hash-scope diff `06830a2..b4da668`.
   - Regenerate only what is stale. Keep every still-valid report and its binding unchanged. Last time, SDXL base and service, FLUX base and service, Qwen 1536 base and service and Qwen 2048 base stayed valid; check whether that still holds, because `qwen_service.py` and `owned_service_events.py` changed.
   - Include the unbound WP8-ID zero-reference Qwen report (`qwen-wp8-images-edit`, named in `.tmp/wp8-operator/qwen_wp8_evidence.json`). Regenerate it if stale and update that JSON file.
   - If Gemini reference reports are in a stale scope, list them as `not_run` (cloud budget). Never call Gemini.
2. **Procedure.** Use the same procedure, order and settings as Attempt 1 of `tasks/R2_CODEC_REQUAL_TASK.md`:
   - reuse the step, rebind, setdir and summary tools in `runs/r2-final/20261005-140016/tools/` (copy them into the new root);
   - Qwen 1536 at N = 2;
   - one heavy model at a time, about 300 s of cool-down between heavy runs;
   - a free-RAM gate of 17.5 GB (refuse rather than proceed);
   - a baseline of VRAM, processes and ports before and after;
   - launch the chain detached, not through the tool shell (2 h limit), and wait for it with a background waiter.
3. **Records.** Write a new evidence root `runs/r2-final/<UTC stamp>/`. Then:
   - rebind `configs/dev.yaml`, touching only the lines named in Configuration impact;
   - make both checkers exit 0 on the final `configs/dev.yaml` and on the derived WP8 Qwen profile (`.tmp/wp8-operator/wp8_derive_route_profiles.py` with a scratch `--out-dir`; delete the derived profiles afterwards).
4. **Tests.** Run only the dev-profile reader, evidence-hash-scope and Qwen route tests that read `configs/dev.yaml`. Use at most 2 workers, `--no-cov -p no:cacheprovider`, and a basetemp under `.tmp/harness-requal/`.

## Rules

- **Environment:** `.venv` only. No installs or downloads; preflight without `--download`. `PYTHONNOUSERSITE=1`, `PYTHONDONTWRITEBYTECODE=1`, TEMP and TMP under `.tmp/harness-requal/os`.
- **Secrets:** `.secrets/` is never opened, listed, searched or printed. Only project Python loads credentials.
- **Storage:** everything stays under the project root.
- **Process ownership:** stop every server, worker and subprocess you start. Never kill a process you did not start; leave the pre-existing PIDs 4532, 39768 and agy 24072 alone. No parallel GPU runs.
- **Do not change** source, tests or contracts, and make no git commits. The PM integrates.
- **Never ask the user.** Record a blocker and stop.
- **Cleanup:** delete your own `.tmp/harness-requal/` scratch and the derived profiles; keep the evidence root; report the space reclaimed.

## Handoff

Append "Attempt 1" here with:
- the result;
- the stale-set table (report, why, SHA-256, wall time, peak board MiB, peak RSS);
- the `configs/dev.yaml` diff summary;
- the checks table;
- the Configuration audit (rebinding only: artifact-bound);
- not_run;
- the four labels: Current status, What was already done, What the next agent must do, What must not be repeated.
