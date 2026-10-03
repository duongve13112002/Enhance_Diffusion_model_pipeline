# R2 final GPU batch, phase A: requalify the 13 dev editor reports on the code-freeze commit

## Assignment

- **Host and agent:** Claude Code, `sonnet-implementer-medium` (`claude-sonnet-5-5`, effort medium; skills `config-audit`, `gpu-live-run`, `handoff-report`).
- **Why a Claude agent under decision 135 (Claude-scarce mode):** this is live GPU work on the Windows host. It needs process and port teardown and the host's process tools, which are outside the Codex sandbox. P4b ran the same way. This choice is a PM decision pending user review.
- **Difficulty:** medium. It follows the documented P4b procedure.
- **Authorization:** decisions 121, 127 and 131 allow the final GPU batch to run unattended after code freeze: one heavy job at a time, about 5 minutes of cool-down, and at least about 17.5 GB of free RAM.

## Objective

All R2 code is merged on `main`: C2R, N1, the WP8 harness and F4. Every evidence-hashed implementation scope therefore changed after the P4b reports, so none of them can be rebound. Regenerate all 13 dev editor reports on the current `main` commit and rebind `configs/dev.yaml` to them, so that phases B and C (D2, WP10, B3 live and WP8) run against fresh, bound evidence.

## Context

- **The procedure to reuse, exactly:** `tasks/R2_P4B_LIVE_REQUAL_TASK.md`. Use its 13-report table, scope steps 1-6, commands, rebinding order, checks and findings F1-F4. Read it first.
- Qwen-Image 1536x1024 stays at **N = 2** references (P4b step-down, decision 114). Do not retry N = 3.
- **P4b finding F1 (a flaky SDXL service report):** use the pure CLI `sdxl-service-qualification`. If it fails once, rerun it once. If it fails twice, keep both failure records and report them. Do not use a diagnostic wrapper.
- **P4b finding F3 (RAM admission):** before each FLUX or Qwen route run, wait until at least about 17.5 GB of host RAM is available. Never stop other users' processes to free RAM.
- **Commands:** `scripts/README.md` and `python -m image_correction <command> --help`. Never invent flags.

## Scope

1. **Preflight**, per the gpu-live-run skill:
   - baseline VRAM, compute processes and ports;
   - `doctor` and the bootstrap verifiers, without `--download`;
   - record the `main` SHA. Refuse to start unless `git diff --quiet HEAD -- src scripts configs` is clean.
2. **Run the 13 reports** in P4b order: SDXL (1-3), then FLUX (4-7), then Qwen 1536 (8-11), then Qwen 2048 (12-13).
   - Output goes to `runs/r2-final/<UTC stamp>/<route-stage>/`.
   - Keep about 5 minutes of cool-down after each heavy run. Never run two heavy jobs at once.
3. **Rebind** only the `configs/dev.yaml` evidence paths and digests, and the HTTP `output_directory` values, to the new reports, using the P4b rebinding approach.
   - After rebinding, `scripts/verify_evidence_bindings.py configs/dev.yaml` and `scripts/check_evidence_composition.py configs/dev.yaml` must both exit 0.
   - Never rebind an old report. Never edit report bytes.
4. **Tests:** run the test files that read `configs/dev.yaml` or the rebound keys once, serially, with `--no-cov`, a unique `--basetemp` under `.tmp/final-gpu-a/`, and `-p no:cacheprovider`.
5. **Record:**
   - an "Attempt 1" section in this file: commands, report SHA-256s, durations, peak VRAM and RSS, teardown proof, the Configuration audit and not_run items;
   - a one-page handoff at `.tmp/final-gpu-a-final.md`.

## Acceptance criteria

- Every report validates with its own validator and was produced from the recorded `main` commit.
- Both checker scripts exit 0.
- A failed or refused run is reported as such, with its evidence kept. A failure is never relabelled as a pass.
- Every process you started has stopped and no port is held. VRAM is back at baseline after each family and at the end.

## Constraints and security cautions

- **Secrets:** never open, list, print, hash or copy `.secrets/`. Loopback TLS uses generated dummy material under `.tmp/`.
- **No downloads** and no network beyond loopback. No Gemini or other paid provider: D2 is phase B.
- **No source, test or contract change.** If a qualification fails because of a code defect, stop that route, keep the evidence and report the defect with proof.
- **Storage:** outputs go under `runs/r2-final/`. Scratch goes under `.tmp/final-gpu-a/` and is deleted at the end; report the GiB reclaimed. Never delete `models/`, `.venv/`, `.secrets/`, existing `runs/` evidence or ledgers.
- **Processes:** never kill processes you did not start. No OS, driver or security changes.
- **Git:** no commit or push; the PM integrates. No broad `git status`.
- **Heat:** keep at most 2 pytest workers.

## Configuration impact

- **Affected settings:** the `configs/dev.yaml` evidence paths and digests (`capability_evidence_path`, `concurrency_evidence_path`, `http_evidence_path` and their `*_sha256`), plus HTTP `output_directory`, for the SDXL, FLUX, Qwen 1536x1024 and Qwen 2048 services and routes.
- **Schema and source of truth:** `src/image_correction/config.py` editor settings, the P4a and P4b configuration audit rows, and the two checker scripts.
- **Profiles:** `configs/dev.yaml` only. The values are artifact-bound literals.
- **Tests:** both checkers, plus the dev-profile tests above.

## Required handoff

Report:
- the result;
- a checks table;
- the Configuration audit summary;
- not_run items;
- **Current status**, **What was already done**, **What the next agent must do** and **What must not be repeated**.
