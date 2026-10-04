# R2 B3 keyed qualification child credential fix (phase B2 blocker)

## Assignment

- **Host, model, effort:** Codex, GPT-6.1 Sol (`gpt-6.1-sol`), effort high; tier 2, attempt 1.
- **Difficulty:** medium, but high-risk, because it covers credentials and process lifecycle.
- **Review:** a fresh Sol 6.1 plus Opus 5.5 (`opus-qa-high`), under the normal review policy. Claude-scarce mode ended with user decision 140.
- **Worktree:** `.tmp/worktrees/b3key-20261004`, branch `b3key-20261004`, base `main` at the time of creation.

## Problem (evidence from phase B2, 2026-10-04)

- After the ACL fix (`b089714`), the live B3 launcher passes the SDXL editor service concurrency stage.
- It then fails in the owned Images Edit qualification (`--qualify-editor`, `run_images_edit_qualification`): the qualifier's own `editor-serve` child exits at start-up.
  - The report says only "the owned editor-serve exited", and the child log is empty, because the child's stdout goes to DEVNULL.
  - A separate start-up probe with the identical argv and `project_editor_environment(process_config)` exits 2 with `ManagedServiceServerError: inbound API key is unavailable`. It comes from `_inbound_security` (`managed_service_server.py`, around line 158, via `load_inbound_security`).
- **Evidence:**
  - `runs/r2-final-b2/diagnostics/`: `editor-serve-diag.txt`, `b3-trace.txt`, and the `final-b2-live-*.json` reports. Reports `T015902Z` and `T020419Z` are unperturbed.
  - `tasks/R2_FINAL_GPU_PHASE_B_TASK.md`, Attempt 2, around lines 191-240.
- **The agent's hypothesis (not verified):** the keyed qualification child does not receive the generated loopback key or credential context that the launcher's own children get. Check `listener_process_config` and `project_editor_environment` in `images_edit_qualification.py` against the launcher's secret provisioning in `b3_cluster_smoke.py` (around line 977), and the `credential_context` path in `_inbound_security`.

## Required behaviour

1. **Root cause with proof.** Reproduce on CPU with test doubles, or with an in-process start-up of the real `editor-serve` argument and config path up to credential loading. Load no model and use no GPU. Identify exactly which credential, environment variable or config overlay the qualifier child lacks.
2. **Fail-closed invariant.** Every child the launcher or the qualifier owns uses the run's generated loopback credentials and its credential context. Nothing ever falls back to the project-root `.secrets/`, a real key, or an unauthenticated listener. A child that cannot load its credentials refuses with a fixed reason code that reaches the launcher report.
3. **Diagnosability.** An owned child's start-up failure must be visible in its owned log. Capture stdout and stderr (or redirect both to the child log), with the same redaction rules as the existing logs, so the next failure is not silent. Never log key material.
4. **Siblings (decision 130):** sweep every child that the launcher or the qualifier starts: the six services, the keyed qualifier's editor, and any served-evidence step. For each one, record:
   - how it receives its inbound key, outbound keys, CA bundle and credential context;
   - where its stdout and stderr go.

   Fix every member of the class, not only the editor child.
5. **Tests:**
   - The qualifier child receives the run credentials and passes `load_inbound_security`, with a negative control showing a missing context refuses.
   - The child-log capture works, with a redaction test.
   - The launcher report carries the fixed reason when a child refuses its credentials.
   - Add a Windows-native test where the ACL matters.
6. **Hash-scope impact:** list every bound evidence scope in `configs/dev.yaml` that includes a changed file. The phase A reports were just requalified at `bfa0aae`. Prefer staying outside those scopes, and say so explicitly if you cannot.

## Constraints

- Use the canonical project `.venv` interpreter read-only, with `PYTHONPATH` set to the worktree `src`, `PYTHONNOUSERSITE=1` and `PYTHONDONTWRITEBYTECODE=1`. Assert the import origin. Keep scratch under the worktree `.tmp/`, deleted at handoff except for cited reports.
- No GPU, no model loads, no network, no installs. Never open, list or copy `.secrets/` at the project root. Tests use dummy test-owned values.
- No commit, push or broad `git status` in the main checkout.
- At most 2 pytest workers. Run only the delta tests: `test_b3_cluster_smoke.py`, `test_b3_acl.py`, the images-edit qualification tests, the managed service server and secrets tests. Never run the full suite.
- Targeted mutants (3-10) on the changed lines.
- Run ruff, format, flake8 and mypy on the changed files.

## Configuration impact

- **Expected:** none user-facing. Credential plumbing to owned children is protocol-bound. The run's credential paths are artifact-bound to the launcher's run root.
- If a log path or capture setting becomes configurable, put it in the launcher settings schema, in `scripts/b3-launcher.example.json` and in `scripts/README.md`, with an override test.
- Otherwise write `None`, with the reason.

## Required handoff

Append "Attempt 1" to this file. Include:
- the root cause, with proof;
- the diff summary;
- the sibling sweep table;
- the tests and mutants;
- the hash-scope impact;
- the Configuration audit, with literals classified;
- the not_run items;
- the four labels: **Current status**, **What was already done**, **What the next agent must do** and **What must not be repeated**.

Write a one-page copy to `.tmp/b3key-final.md` in the worktree.
