# R2 requalification after the codec merge

## Assignment

- **Host and agent:** Claude Code, `sonnet-implementer-medium` (`claude-sonnet-5-5`, effort medium, skills `config-audit`, `gpu-live-run`, `handoff-report`).
- **Work:** live GPU requalification on the Windows host, following an existing documented procedure.
- **Difficulty:** medium.
- **Main commit:** `bb68894`, the merge of `codec-20261005`. Confirm that `git diff --quiet bb68894 HEAD -- src scripts configs` is clean at the start. If it is not, stop and report.

## Why

The codec merge changed these files:
- `correction_review_operator.py`
- `reviewed_authorizations.py`
- `reviewed_placement.py`
- `reviewed_plan_lineage.py`
- `wp8_report.py`

All of them are inside several evidence hash scopes. On `bb68894`, `scripts/check_evidence_composition.py --project-root . configs/dev.yaml` reports 7 failures:
- the flux2-klein and qwen-image listeners: their HTTP qualification is unavailable or invalid;
- the 5 served routes: sdxl, flux2-klein, qwen-image, qwen-image-base and qwen-image-2048. Their reports are stale because implementation files changed.

`scripts/verify_evidence_bindings.py` still exits 0, because the file digests are unchanged.

## Required behaviour

1. **Find the exact stale set on `bb68894`.** Use a per-stage probe plus a hash-scope diff (`fb9271d..bb68894`), as Attempt 1 of `tasks/R2_QWEN_IMAGE_BASE_REQUAL_TASK.md` did.
   - Regenerate only what is stale.
   - Keep every still-valid report and its binding unchanged. In the last batch, SDXL base and service and FLUX base and service stayed valid; check whether that still holds.
   - Also include the WP8-ID zero-reference Qwen report (`qwen-wp8-images-edit`, decision D1 and user decision 145). It is not bound in `configs/dev.yaml`; `.tmp/wp8-operator/qwen_wp8_evidence.json` names it. Regenerate it if its scope is stale, and update that JSON file.
   - If Gemini reference reports are in a stale scope, list them as `not_run` (cloud budget). Do not call Gemini.
2. **Procedure.** Use exactly the procedure, order and settings of Attempt 1 in `tasks/R2_QWEN_IMAGE_BASE_REQUAL_TASK.md`:
   - the step numbering and commands in `runs/r2-final/20261005-071500/tools/` and `logs/`;
   - Qwen 1536 at N = 2;
   - one heavy model at a time;
   - about 300 s of cool-down between heavy runs;
   - a free-RAM gate of 17.5 GB (refuse rather than proceed);
   - a baseline of VRAM, processes and ports before and after;
   - launch the chain detached, not through the tool shell (the 2 h limit).
3. **Records.** Write a new evidence root `runs/r2-final/<UTC stamp>/`. Then:
   - rebind `configs/dev.yaml`, touching only evidence path and `_sha256` lines and the HTTP `output_directory` values;
   - make both checkers exit 0 on the final `configs/dev.yaml`, and on the derived WP8 Qwen profile (`.tmp/wp8-operator/wp8_derive_route_profiles.py` with a scratch `--out-dir`; delete the derived profiles afterwards).
4. **Tests.** Run only the dev-profile reader, evidence-hash-scope and Qwen route tests that read `configs/dev.yaml`. Use at most 2 workers, `--no-cov -p no:cacheprovider`, and a basetemp under `.tmp/`.

## Rules

- **Environment:** `.venv` only. No installs or downloads; preflight without `--download`. `PYTHONNOUSERSITE=1`, `PYTHONDONTWRITEBYTECODE=1`.
- **Secrets:** `.secrets/` is never opened, listed or printed.
- **Storage:** everything stays under the project root.
- **Process ownership:**
  - Stop every server, worker and subprocess you start.
  - Never kill a process you did not start. In particular, leave the pre-existing PIDs 4532, 39768 and agy 24072 alone.
  - Laptop heat: no parallel GPU runs.
- **Do not change** source, tests or contracts, and make no git commits. The PM integrates.
- **Never ask the user.** Record a blocker and stop.
- **Cleanup:**
  - Delete your own `.tmp` scratch and the derived profiles.
  - Keep the evidence root.
  - Report the space reclaimed.

## Handoff

Append "Attempt 1" here with:
- the result;
- the stale-set table (report, why, SHA-256, wall time, peak board MiB, peak RSS);
- the `configs/dev.yaml` diff summary;
- the checks table;
- the Configuration audit (rebinding only: artifact-bound);
- not_run;
- the four labels: Current status, What was already done, What the next agent must do, What must not be repeated.
