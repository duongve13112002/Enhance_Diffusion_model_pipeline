# R2 Qwen-Image base route with zero references: configure and requalify (user decision 142)

## Assignment

- **Host and agent:** Claude Code, `sonnet-implementer-medium` (`claude-sonnet-5-5`, effort medium, skills `config-audit`, `gpu-live-run`, `handoff-report`). This is live GPU qualification on the Windows host.
- **Difficulty:** medium, following the documented qualification procedure.
- **When:** only after the PM merges `ledgersim`, `plural`, `wdog` and `samsvc` and names the `main` commit. If you qualify earlier, later code changes can make the evidence hash scopes stale.

## Problem

- The WP8 Qwen admission requires a base route profile with `max_reference_images: 0` (`wp8_evaluation.py:781-784`).
- In `configs/dev.yaml`, the only Qwen route in the correction candidate order is `qwen-image-images-edit`. It is qualified and bound with `max_reference_images: 2`, for the reference rows.
- A refs-0 variant of that route fails composition with "recorded with other binding settings". This is correct: the evidence binds the binding settings.
- `qwen-image-2048-images-edit` has refs 0, but its capacity is one and it is not admissible in the candidate order.
- So `admit-qwen` would refuse with `qwen_profile_invalid`.

## Required behaviour

1. **CPU first.** Decide the minimal truthful configuration. Either:
   - add a new Images Edit route on the same 1024 listener (port 8102, `max_concurrent_requests` 2) with `max_reference_images: 0` and its own capability evidence; or
   - another documented mechanism that the WP8 admission contract already supports.

   Do not change the refs-2 route or its evidence. Do not change source code. If a source change is needed, stop and report the file, the reason and the minimal change.
2. **Live qualification.** Run the documented Images Edit qualification for the new route only (`tests/CPU_GPU_TEST_PLAN.md`, the phase A/B procedure). Rules:
   - one heavy model at a time;
   - at least about 17.5 GB of free RAM;
   - a baseline of VRAM, processes and ports;
   - stop and clean up everything you start.

   Then bind the new report in `configs/dev.yaml`, touching only the `capability_evidence_path` and `_sha256` lines of the new route plus the new route block. Verify with `scripts/verify_evidence_bindings.py --project-root . configs/dev.yaml` and `scripts/check_evidence_composition.py`.
3. **WP8 wiring.** Update `configs/evaluation/wp8.example.yaml` and the derivation helper `.tmp/wp8-operator/wp8_derive_route_profiles.py` so the Qwen WP8 route uses the base route. The `sam3-serve` owned service must be present, per `tasks/R2_WP8_SAM_SERVICE_TASK.md`.
4. **Configuration audit:** cover every new route field, the example, the profiles (`configs/linux-h200.yaml` if it lists Qwen routes) and an override or validation test, if the schema needs one.

## Rules

- The same common rules as `tasks/R2_FINAL_GPU_PHASE_B_TASK.md`:
  - the environment;
  - no installs or downloads;
  - secrets are never opened, listed or printed;
  - storage stays under the project root;
  - process ownership and teardown;
  - heat;
  - never ask the user.
- No git commits. The PM integrates.

## Handoff

Append "Attempt 1" with:
- the result;
- a checks table;
- the configuration diff summary;
- the evidence paths and hashes;
- the Configuration audit;
- the not_run items;
- the four labels.

## Scope extension (PM, 2026-10-05): one GPU batch for every stale report

- **Why:** the plural merge (`70fee65`) made the evidence stale, and so will the ledgersim merge. On `main` after plural, `scripts/check_evidence_composition.py --project-root . configs/dev.yaml` reports 7 failures:
  - listeners: qwen-image (base report stale), qwen-image-2048 (capacity-one base evidence invalid), flux2-klein (HTTP qualification unavailable);
  - served routes: sdxl, flux2-klein, qwen-image and qwen-image-2048 (`implementation file list is not the current hash scope`).
- **One batch.** Run this task once, after the PM merges ledgersim and names the `main` commit. In the same GPU batch:
  1. Regenerate every report that `check_evidence_composition` names as stale on that commit, using exactly the procedure of `tasks/R2_FINAL_GPU_REQUAL_TASK.md` (P4b order and findings F1-F4, Qwen 1536 at N = 2).
  2. Add and qualify the refs-0 base Qwen route from this task.
  3. Rebind `configs/dev.yaml`.
- **Acceptance:** both checkers exit 0 on the final `configs/dev.yaml`.
- **Records:** the requalified reports go in a new `runs/r2-final/<UTC stamp>/` tree. The handoff lists every report regenerated and why.
