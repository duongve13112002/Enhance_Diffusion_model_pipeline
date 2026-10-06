# R2 B3 lease budget: opt-in best_effort policy and the round-3 F1/F2 fixes (decision 150)

## Assignment

- **Implementer:** Codex GPT-6.1 Sol, effort high (tier 2, high-risk: GPU lifecycle and evidence semantics). Pre-mortem first by a fresh Claude Opus 5.5 (decision 130). Review: fresh Sol 6.1 plus Opus 5.5 (high-risk).
- **Branch and worktree:** `r2-b3-best-effort-20261006` at `.tmp/worktrees/r2-b3-best-effort`, based on `main` `b1ab086`. The PM commits; the Codex sandbox cannot write the Git index.
- **Merge timing:** only after WP8 run `wp8-final-q` is sealed. WP8 freezes a package-wide implementation closure, so no `src` change lands on `main` during that run.

## Background

The harness fix (`tasks/R2_QWEN_B3_HARNESS_FIX_TASK.md`, attempt 3, merged `61eecac`) validates B3 server lease budgets per shared GPU ID with two safety rules: each waiter's wait covers every other holder's server hold (`wait >= other.hold`), and stays strictly below its own deadline (`wait < own.deadline`). It proves that four GPU services on one GPU cannot satisfy both rules, so the user's single 8 GB GPU B3 run is refused with `shared_gpu_lease_budget_unsatisfiable`.

Round-3 review left these open (all fail-closed today):
- **F1 (Sol P2):** a VLM or embedding server keeps its lease while another of its requests is active (`QwenServerSupervisor` lease counting in `qwen_service.py`; the embedding server has the same pattern), so overlapping callers extend the hold past the computed per-request bound. The computed hold covers one contention, not a chain.
- **F2 (Sol P2):** the SAM waiter deadline in `server_lease_budgets` (`b3_cluster_smoke.py`) uses the server end-to-end ceiling (600 s) instead of the caller probe deadline that actually bounds the B3 waiter (420 s).
- **Opus P3 notes:** reason naming; only the first violating pair is reported; `raw["editor"]["gemini"]["enabled"]` raises `TypeError` when `gemini` is null (near the overlay code); multi-hold waits.
- **Opus design note:** add `lease_budget_policy: guaranteed | best_effort` (default `guaranteed`).

## User decision 150

Implement the opt-in `best_effort` policy in R2, fix F1 and F2 in R2, then rerun B3 live on the single 8 GB GPU with `best_effort`.

## Required behaviour

1. **`lease_budget_policy` in `LauncherSettings`**, a required-or-defaulted enum `guaranteed | best_effort`. The default is `guaranteed` and is documented in the example.
   - `guaranteed`: today's rules, with F1 and F2 fixed. Unsatisfiable layouts are still refused before scratch or runtime creation.
   - `best_effort`: keep `wait < own.deadline` for every waiter (a safety invariant: a wait must never outlive its own deadline). Do not require `wait >= other.hold`. Report every pair that is not covered (all of them, not only the first) as a structured, allowlisted list in the report.
   - Every B3 report records `lease_budget_policy` and `lease_budget: guaranteed | not_guaranteed`. A `best_effort` run is never labelled guaranteed, even when its pairs happen to be covered.
   - A lease wait timeout under `best_effort` ends the affected probe as a typed, allowlisted incomplete outcome (for example `lease_wait_timed_out`, naming the fixed service identities). It never counts as a pass, and it never relaxes ownership, teardown, ACL, TLS or GPU-return checks.
2. **F1, inside `b3_cluster_smoke.py`.** Derive a hold bound that covers overlapping callers for VLM and embedding. Use the number of B3-owned callers that can overlap on that service, from validated launcher and profile settings (probe concurrency, admission or capacity limits). Never use a hidden constant. If no finite bound can be derived from validated settings, `guaranteed` must refuse with an allowlisted reason, and `best_effort` must report the pair as not covered.
3. **F2.** Derive the SAM waiter deadline from the caller probe deadline that actually bounds the B3 SAM caller, clamped by the server limit. Recheck every other service's waiter deadline for the same class of bug (server versus caller) and record the sibling sweep.
4. **Opus P3s.** Fix the `gemini: null` TypeError, and report all violating pairs. Rename reasons only if the rename stays allowlisted and backward-compatible for stored reports.
5. **Examples.** Keep the shipped distinct-GPU example `guaranteed` and valid. Add a tracked single-GPU example, `scripts/b3-launcher.single-gpu.example.json` plus any needed profile notes. All GPU services use GPU 0, `lease_budget_policy: best_effort`, and waits are chosen so that `wait < own.deadline` holds. The dry run must validate and report `not_guaranteed` with the uncovered pairs.
6. **Hash scopes.** Do not edit `gpu_lease.py`, `qwen_service.py`, `openai_embeddings.py`, `owned_service_events.py`, `owned_service_diagnostics.py`, `sam3_service.py`, or any other file listed in the implementation hash scopes of `flux2_private_http.py`, `images_edit_served_evidence.py`, `qwen21_qualification.py` or `gemini_reference_smoke.py`. Editing one stales the qualified evidence. If a correct fix needs one, stop and report it with proof.

## Configuration impact

- New setting `LauncherSettings.lease_budget_policy` (enum, default `guaranteed`), validated in `b3_cluster_smoke.py`.
- Shown in `scripts/b3-launcher.example.json` (guaranteed) and the new `scripts/b3-launcher.single-gpu.example.json` (best_effort).
- The F1 overlap count and the F2 caller deadline are derived from existing validated settings; name each source path in the audit.
- No model, provider, device, precision, geometry, inference, path or lifecycle policy change.

## Tests

- Unit tests and a Hypothesis property for both policies: `guaranteed` refuses exactly when some pair is uncovered or some wait reaches its own deadline; `best_effort` refuses only on the own-deadline rule and reports exactly the uncovered pairs.
- F1 overlap bound and F2 caller deadline, each with exact boundary tests and a non-default override test.
- Single-GPU example dry run, shipped example unchanged, `gemini: null`, all-pairs reporting, and report labels.
- A typed lease-timeout outcome test using labelled doubles.
- Targeted mutants (3-6) on the changed lines only.
- Run only the B3 consumer modules (`tests/unit/test_b3_cluster_smoke.py`, `test_b3_acl.py`, `test_b3_correction_setup.py`) plus any new test file. Use `-n 2`, `-p no:cacheprovider`, and basetemp under `.tmp/b3be/`. Also run ruff, ruff format, flake8 (`src tests`) and mypy. Never the full suite.

## Rules

- Canonical `.venv` read-only; `PYTHONNOUSERSITE=1`, `PYTHONDONTWRITEBYTECODE=1`; assert the worktree `image_correction` import origin. TEMP, TMP and caches go under the worktree `.tmp/b3be/`.
- No installs, network, GPU, live services, credentials or `.secrets/` access. No commits; the PM commits. Do not edit `tasks/STATUS.md`, `tasks/PROJECT_CONTEXT.md` or `tasks/IMPLEMENTATION_PLAN.md`.
- Clean up your scratch; keep only the small reports you cite.

## Handoff

Append "Attempt 1" here with: result, invariants stated, pre-mortem table mapped to tests, sibling sweep, checks table, mutants, Configuration audit (one row per changed value, with its literal class), not_run, and the four labels.
