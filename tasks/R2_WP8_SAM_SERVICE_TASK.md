# R2 WP8: own the SAM service in every route, and refuse execution early when the segmentation service is missing

## Assignment

- **Host and model:** Codex, GPT-6.1 Sol (`gpt-6.1-sol`), effort high, tier 2, attempt 1.
- **Difficulty:** medium (harness configuration and preflight).
- **Review:** one cross-family reviewer, Sonnet 5.5.
- **Worktree:** `.tmp/worktrees/samsvc-20261005`, branch `samsvc-20261005`, base `e5937a5`.
- **Parallel tasks:** `ledgersim`, `plural` and `wdog` (WP8 live and runtime files). Keep edits additive. Coordinate on `wp8_live.py` by staying minimal and local.

## Problem

The diagnosis in `tasks/R2_WP8_SAM_DIAGNOSIS_TASK.md` (Sonnet 5.5, 2026-10-05) shows the following.

- **Root cause.** WP8 routes own only `editor-serve` and `correction-serve` (`configs/evaluation/wp8.example.yaml`, and the ignored `wp8.local.yaml`). `correction-serve` calls SAM over HTTP at the loopback segmentation endpoint (`correction_production.py:1081`), and no `sam3-serve` is listening there. The call is refused (`ConnectionRefusedError`), and `support_assembly.py:523-530` maps the failure to `sam_execution_failed`.
  - This happened after the generation reservation was debited.
  - Every SAM-backed row on every route fails the same way.
  - It is a repeat: the phase B record (`tasks/R2_FINAL_GPU_PHASE_B_TASK.md:70`) already hit "SAM was not started".
- **Live proof.** With `sam3-serve` started on the same profile, the call succeeds: one `cup` candidate, in 15.9 s alone and 12.5 s with an idle SDXL `editor-serve` running. There is no VRAM conflict.

## Required behaviour

1. **Config.** Add the owned SAM service to every route in `configs/evaluation/wp8.example.yaml`, placed before `correction-serve`, which must stay last (`wp8_contracts.py:399-403`):

   ```yaml
   - command: sam3-serve
     service_id: null
     readiness_base_url: http://127.0.0.1:8090
   ```

   Derive the readiness URL from the configured segmentation endpoint if the schema allows that. Otherwise, validate that the two agree; see item 2.
2. **Fail-closed preflight (the class fix).** Validate the following at settings load, or at the latest before any reservation, dispatch or debit in `plan` and `execute`. If a route's correction composition uses a loopback segmentation endpoint, the route must own a `sam3-serve` service whose readiness URL matches that endpoint (host and port). If it does not, refuse with a fixed reason code and zero debit.
   - **Sibling sweep:** apply the same rule to every other HTTP dependency the correction child calls on loopback: VLM, embedding and knowledge, and any service `correction-serve` reaches. Either own it or refuse. Record which dependencies exist and how each is handled.
   - A remote HTTPS endpoint is the user's explicit choice and is not owned. Keep it allowed.
3. **Diagnosability.** Carry the segmentation client's fixed error `code` into the support failure detail, using an allowlisted vocabulary with no free-form text, so that `transport_failed`, a timeout and an inference failure can be told apart in the report. Do this only if the change stays outside `configs/dev.yaml` bound evidence scopes. If it does not, stop, report the file and scope, and leave it as a residual.
4. **Lessons.** Add an entry to `tasks/LESSONS_LEARNED.md`: symptom, root cause, and the prevention rule "a live harness owns or preflights every loopback dependency of the services it starts".

## Constraints

- Use the canonical `.venv` read-only, with `PYTHONPATH` pointing at the worktree `src`, `PYTHONNOUSERSITE=1` and `PYTHONDONTWRITEBYTECODE=1`. Assert the import origin.
- Scratch goes under the worktree `.tmp/` and is deleted at handoff.
- At most 2 pytest workers, delta tests only, and 3-10 targeted mutants. Run ruff, format, flake8 and mypy on the changed files.
- No GPU, models, listeners, network, installs, commits or pushes. Never open `.secrets/`. Do not write under `runs/`. No broad `git status` in the main checkout.
- Do not edit the ignored `configs/evaluation/wp8.local.yaml`; the PM regenerates local profiles for the rerun.
- **Hash scopes:** list the `configs/dev.yaml` evidence scopes your changed files fall in.

## Configuration impact

- `routes[].owned_services` in `wp8.example.yaml`, validated by `OwnedServiceSettings` / the WP8 settings model.
- Any new preflight setting must have a schema entry, an example value and an override test.
- Classify every retained literal. The port is example data only and must not be hardcoded in code.

## Required handoff

Append "Attempt 1" to this file with:

- the design, invariant and sibling table;
- the diff summary;
- tests and mutants;
- the hash-scope impact;
- the Configuration audit;
- the not_run items;
- the four labels: **Current status**, **What was already done**, **What the next agent must do**, **What must not be repeated**.

Write a one-page copy to `.tmp/samsvc-final.md` in the worktree.
