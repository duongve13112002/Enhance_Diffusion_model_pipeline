---
name: gpu-live-run
description: Procedure for any live model or GPU run in this repository (Qwen/llama.cpp, SAM 3, SDXL, FLUX.2 Klein, Qwen-Image, embeddings) on the 8 GB Windows development machine or another GPU host. Covers preflight, resource ownership, evidence and mandatory teardown.
---

# Live GPU run procedure

The authoritative rules are sections 4, 6, 7 and 8 of `CLAUDE.md`. A live run is allowed only when the task brief authorizes it.

## Preflight

1. Use only the project interpreter: `.venv\Scripts\python.exe` on Windows, `.venv/bin/python` on Linux. Set `TEMP`, `TMP` and `PIP_CACHE_DIR` to `<project_root>/.tmp` and `<project_root>/.cache/pip` for any process you start.
2. Record the baseline: `nvidia-smi --query-gpu=name,memory.used,memory.total --format=csv` and the listening project ports. If memory is already in use by a project process, stop and report instead of starting another heavy model.
3. Run `python -m image_correction doctor --project-root . --config <profile>` and the matching `*-bootstrap` verifier listed by `python -m image_correction --help`, without `--download`. Download only when the task brief explicitly authorizes it, and only into the configured project-local path.
4. Never open, print, hash or copy anything under `.secrets/`. Only project Python code loads credentials.
5. No paid cloud call unless the task brief states the exact call cap confirmed by the user.
6. Before every live run, `python tools/agent-workflow/run_approval_gate.py check` must pass: it refuses a resolved profile that differs from the one the user approved (`record`, then `approve` each listed difference).

## Input fidelity (user rule, 2026-10-23)

- Before the first run, open each ORIGINAL input (source, mask, references). Record its file, size, aspect ratio and sha256.
- Record the size actually sent to the model. Any test driver may only scale uniformly or crop, never non-uniformly. A run whose sent aspect ratio differs from the original by more than 1% is invalid.
- Prefer the production entry points (service, HTTP or CLI) over scratch drivers. A scratch driver that produces evidence is code under test: list every transform it applies to inputs in the task file.

## Stop after 3-5 jobs (user rule, decision 898)

- Finish at most 3-5 jobs, then STOP. The first live job of a new round runs alone. Open every output image next to its original input and give a verdict for each: `meets target`, `partial` or `misses`, with the reason. Wait for the PM's "continue".
- A pixel-identical or near-identical edit region (no change where the prompt asked for one) is a finding to diagnose, not a `misses` to move past.

## During the run

- On the 8 GB profile, only one heavy model may be resident at a time. Stop one service before starting another incompatible one.
- Every image and output path must be below `runs/` (ignored). Use a new unique output directory per run.
- Use the commands documented in `scripts/README.md` and listed by `python -m image_correction --help` (smoke, serve and qualification commands). Do not invent flags; read the command's `--help` first.
- Sample peak board VRAM and process-tree RSS during the run when the harness does not already do so.
- If the host blocks a binary (for example Windows Smart App Control rejecting a DLL), report it. Do not change operating-system security settings.

## Teardown (mandatory, also after failure, timeout or cancellation)

1. Stop every server, worker and subprocess you started. Confirm no child remains (`Get-Process`/`ps`).
2. Confirm the project ports are free.
3. Confirm board memory returned to the recorded baseline. Cache clearing alone is not proof.

## Evidence to report

- Exact commands, profile path, model/artifact identity (repository, revision, file hashes) and runtime versions.
- Output directory, report file hashes, per-phase durations (startup vs inference), peak VRAM and RSS, teardown confirmation.
- Label every result: unit, mock_contract, replay, CPU live, GPU live, cloud live, quality review or performance. A compile check, HTTP 200 or schema-valid response is not proof of a correct edit.
- Evidence produced before a code or dependency change is stale for the changed path; say so instead of reusing it.
