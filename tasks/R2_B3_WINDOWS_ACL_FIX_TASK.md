# R2 B3 launcher Windows credential ACL fix (phase B blocker)

## Assignment

- **Host, model, effort:** Codex, GPT-6.1 Sol (`gpt-6.1-sol`), effort high; tier 2, attempt 1.
- **Difficulty:** medium, but high-risk, because it handles credentials and process lifecycle.
- **Review:** a fresh Sol 6.1 plus Gemini 3.8 Flash high (decision 135), each in a single pass reporting all findings (decisions 112, 130 and 138).
- **Worktree:** `.tmp/worktrees/b3acl-20261004`, branch `b3acl-20261004`, base `main` at the time of creation.

## Problem (evidence from phase B, 2026-10-04)

- **D-B3-2 (P1 on Windows).** `b3_cluster_smoke.restrict_file_permissions` (around `src/image_correction/b3_cluster_smoke.py:213`) acts only on POSIX.
  - On Windows the generated dummy inbound keys inherit the project `.tmp` ACL, which grants broad allow entries to Users and Authenticated Users.
  - The owned `editor-serve` then exits at start-up with "inbound API key is unavailable", because the Windows `SecretLoader` checks (`src/image_correction/secrets.py`) correctly refuse a broadly readable key.
  - The live launcher therefore cannot boot any service on Windows.
  - The diagnostics are in `runs/r2-final-b/diagnostics/` (`b3-live.json`, `b3-trace.txt`, `editor-serve-diag.txt`).
- **D-B3-1 (P3).** `scripts/README.md` and the B3 task document `poll_milliseconds: 40`, but the qualifier refuses values below 50 (`images_edit_qualification.py`, around line 209). Fix the documentation and examples. Do not loosen the bound.
- **D-WP10-1 (P3, configuration consistency).**
  - The config schema allows `correction.job_timeout_seconds` up to 86,400 (`config.py`, around line 4108).
  - `CorrectionApiLimits` refuses `max_deadline_seconds` above 3,600 (`correction_api.py`, around line 73), so `correction-serve` fails at setup for any value above 3,600.
  - Make the two consistent and fail-closed at profile load, with one documented bound. Choose the direction with a recorded reason. Check every tracked profile still loads.

## Required behaviour

1. **Fail-closed invariant.** On Windows, each launcher-generated credential file (dummy keys, private keys, and anything else the `SecretLoader` or TLS loader checks) is restricted, before any child reads it, to exactly the access set that the project's Windows secret checks accept. Use the same rule the loader verifies; do not invent a parallel rule.
   - Reuse existing project helpers where they exist.
   - If the restriction cannot be applied or verified, the launcher refuses with a fixed reason code before starting any child, and still runs its normal teardown.
   - Never weaken `SecretLoader`. Never touch the project-root `.secrets/`.
   - Keep the change platform-neutral, behind an explicit platform adapter (AGENTS.md section 4).
2. **Siblings (decision 130):** sweep every file the launcher writes under its run root's `.secrets/`: inbound keys, outbound keys, the CA key, server keys, certificates and CA bundles. Also sweep every overlay that points at them. For each one, record whether a loader checks its ACL and whether the launcher now restricts it.
3. **Tests:**
   - Windows-only tests prove that the restricted file passes the real `SecretLoader` check. Add a negative control showing that an unrestricted file is refused.
   - POSIX behaviour is unchanged.
   - Add a failure-path test for the refusal and teardown when the restriction fails.
   - Tests that change permissions restore them in teardown.
4. **Hash-scope impact:** list any bound evidence scopes in `configs/dev.yaml` that include the files you change. The phase A editor reports were just requalified; keep the change out of their scopes if possible, and say explicitly if it is not.

## Constraints

- Use the canonical project `.venv` interpreter read-only, with `PYTHONPATH` set to the worktree `src`, `PYTHONNOUSERSITE=1` and `PYTHONDONTWRITEBYTECODE=1`. Assert the import origin.
- Keep scratch under the worktree `.tmp/` and delete it before handoff, except for cited reports. If the sandbox leaves locked directories, list them.
- No GPU, no live services, no network, no installs. Never open, list or copy `.secrets/` at the project root. Tests use dummy test-owned values only.
- No commit, push or broad `git status` in the main checkout.
- At most 2 pytest workers. Run only the delta tests (`test_b3_cluster_smoke.py`, the secrets and ACL tests, the config and correction API limit tests). Do not run the full suite.
- Targeted mutants (3-10) on the changed lines.
- Run ruff, format, flake8 and mypy on the changed files.

## Configuration impact

- **Touched settings:**
  - `correction.job_timeout_seconds` (`config.py`) and the runtime `CorrectionApiLimits.max_deadline_seconds` bound. Its validation must be aligned, every tracked profile and example must still load, and there must be a boundary test at the limit and above it.
  - `poll_milliseconds` in the B3 launcher settings: documentation and example only, with its existing bound of 50 to 5,000.
- **Profiles:** check `configs/dev.yaml`, `configs/linux-h200.yaml`, `configs/services/*.example.yaml` and `scripts/b3-launcher.example.json`.
- **Literal classes:** the Windows ACL access set is safety-bound, because it must match the loader's rule. The deadline bound is safety-bound or configurable, with the reason recorded.

## Required handoff

Append "Attempt 1" to this file. Include:
- the root cause;
- the diff summary;
- the sibling sweep table;
- the tests and mutants;
- the hash-scope impact;
- the Configuration audit, with literals classified;
- the not_run items;
- the four labels: **Current status**, **What was already done**, **What the next agent must do** and **What must not be repeated**.

Write a one-page copy to `.tmp/b3acl-final.md` in the worktree.
