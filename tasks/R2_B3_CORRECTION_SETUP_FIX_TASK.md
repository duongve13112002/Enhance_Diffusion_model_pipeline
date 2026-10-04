# R2 B3 correction child setup refusal (phase B3 blocker)

## Assignment

- **Host, model, effort:** Codex, GPT-6.1 Sol (`gpt-6.1-sol`), effort high; tier 2, attempt 1.
- **Difficulty:** medium. It is high-risk only if the fix touches credentials or lifecycle.
- **Review:** a fresh Sol 6.1 plus Opus 5.5 if the change touches credentials or lifecycle; otherwise one cross-family reviewer (Opus 5.5 or Gemini).
- **Worktree:** `.tmp/worktrees/b3corr-20261005`, branch `b3corr-20261005`, base `main` `a4bd444`.

## Problem (evidence from phase B3, 2026-10-05)

- The single live B3 run at `a6b0bdc` passed several stages:
  - the SDXL editor service concurrency stage;
  - the owned Images Edit qualification;
  - every boundary check for the editor, SAM 3, VLM, embedding and knowledge children.
- The **correction** child then refused at start-up with `owned_child_setup_refused`.
  - Its redacted log, `runs/b3-20261004t215050-3a7f025d11056dfd/correction.log`, holds only `child_started`, `owned_child_setup_refused` and `child_output_redacted`.
  - No jobs were submitted.
- The live report and the launcher's input profile are in `runs/r2-final-b3/diagnostics/`. The full record is `tasks/R2_FINAL_GPU_PHASE_B_TASK.md`, Attempt 3.
- **The run agent's suspect (unverified):** the launcher-built correction overlay. Possible causes:
  - its rebound `editor-images-edit` route evidence (identity or hash scope);
  - another correction composition check, such as `placement_planning`, candidate policy, deadline limits or knowledge/embedding bindings.

## Required behaviour

1. **Root cause with proof, on CPU.**
   - Rebuild the launcher's correction overlay exactly as the launcher does (dry run, or the overlay builder with dummy credentials under `.tmp/`).
   - Run `correction-serve` setup or `load_runtime_settings` plus the correction composition against it, without starting a model or listener.
   - Capture the exact exception and its fixed reason.
2. **Fix at the source.**
   - If the launcher builds an invalid overlay, fix the overlay builder in `b3_cluster_smoke.py`.
   - Never weaken a correction validation to make the overlay pass.
   - The fix must keep the run's credentials, loopback-only endpoints and the evidence bindings intact.
3. **Siblings (decision 130):** sweep every overlay the launcher builds for all six services against its own loader and composition checks, in one CPU test that loads all six. Record the result for each service.
4. **Diagnosability:** a setup refusal should leave a safe, fixed, non-secret reason code in the child log, not only the phase. Use a small allowlisted vocabulary and never record free-form exception text.
5. **Scope stop rule:** before you edit any file inside a bound evidence scope in `configs/dev.yaml` (check with `scripts/verify_evidence_bindings.py` and the manifests' implementation file lists), or inside the WP8 harness import closure, **stop and report**. WP8 is running live on the current bindings. Give the file, the reason and the minimal change. Changes limited to `b3_cluster_smoke.py`, launcher settings and tests are expected to be outside those scopes; verify that.

## Constraints

- Use the canonical project `.venv` interpreter read-only, with `PYTHONPATH` set to the worktree `src`, `PYTHONNOUSERSITE=1` and `PYTHONDONTWRITEBYTECODE=1`. Assert the import origin. Keep scratch under the worktree `.tmp/`, deleted at handoff.
- No GPU, model loads, listeners, network or installs. Never open, list or copy `.secrets/` at the project root. Use dummy test-owned credentials only.
- No commit, push or broad `git status` in the main checkout.
- At most 2 pytest workers. Run delta tests only. Use 3-10 targeted mutants.
- Run ruff, format, flake8 and mypy on the changed files.

## Configuration impact

- **Expected:** none user-facing. The launcher overlay derivation is artifact- and protocol-bound to the run root and the tracked standalone profiles.
- If a launcher setting changes, put it in the schema, in `scripts/b3-launcher.example.json` and in `scripts/README.md`, with an override test.

## Required handoff

Append "Attempt 1" to this file. Include:
- the root cause with proof;
- the diff summary;
- the six-overlay sibling table;
- the tests and mutants;
- the hash-scope and WP8-closure impact;
- the Configuration audit;
- the not_run items;
- the four labels: **Current status**, **What was already done**, **What the next agent must do** and **What must not be repeated**.

Write a one-page copy to `.tmp/b3corr-final.md` in the worktree.
