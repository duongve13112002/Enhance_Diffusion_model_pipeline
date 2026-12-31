> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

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

## Attempt 1 (Claude Code, `sonnet-implementer-medium`, 2026-10-05 UTC)

Qualified against main `5eb29ad7aa552a8a4c557c04f5bf5a60dade26ff` (HEAD advanced from `5ab526b` by a docs-only brief; `git diff --quiet HEAD -- src scripts configs` was clean at start; `src`, `scripts`, `tests`, `contracts` are unchanged at the end). Host: Windows 11, RTX 5070 Laptop 8,151 MiB. Evidence root `runs/r2-final/20261005-071500/` (`logs/`, `tools/`, `checks/`, 5 s samples). Label for every run: GPU live (single-run performance figures). Preflight without `--download`: `doctor`, `editor-bootstrap`, `qwen21-bootstrap` ok. Baseline: 0 MiB, no compute process, ports 8070/8090/8100-8103 free.

### Result: PASS for the 9 stale reports, the new route (twice, see decision D1) and both checkers; 2 test findings (T1)

Stale set, found by per-stage probe plus hash-scope diff (`a4bd444..HEAD`: `qwen21_qualification.py`, `flux2_private_http.py`, `images_edit_served_evidence.py`, `gemini_reference_smoke.py` gained `reviewed_ledger.py` and `support_preview.py`): exactly the same nine as the B3 batch. Still valid and not regenerated: SDXL base and service, FLUX base and service (listener loaders pass; their scopes do not contain the changed files).

| Step | Report (under the root) | Why | SHA-256 | Wall s | Peak board MiB | Peak RSS GB |
|---|---|---|---|---|---|---|
| 03 | `sdxl-images-edit/images-edit-capability.json` | served scope stale | `1c8470c098f7f4d188977afa2dbd854417c0bf2084374bcef6399c552dfd06c0` | 399.5 | 7254 | 9.7 |
| 06 | `flux-http/flux2-http-qualification.json` | HTTP scope stale | `4118ce9a3ccdd92333adadc9ebe7ba1dec63bb2d0211b2b05d64001a3e8030b7` | 137.2 | 6098 | 2.7 |
| 07 | `flux-images-edit/images-edit-capability.json` | served scope stale | `b3c46b7560a7de31b420b602261105041ae3418cfbc25027ec86654dc29e6e4d` | 472.2 | 6110 | 3.5 |
| 08 | `qwen-base-1536x1024/qwen21-qualification.json` (N = 2) | base scope contains `qwen21_qualification.py` | `6e2dc58fd1e9698ed9cabf4353718bd0009a9acaaa6dd6c3e61390b4876a2eec` | 736.6 | 5562 | 5.5 |
| 09 | `qwen-service-1536x1024/qwen21-service-concurrency.json` | depends on step 08 | `d9a5b1e4a913a71a288066720cf187b31174995d15681989ca6bf6ac7d7a6df6` | 472.6 | 5320 | 4.7 |
| 10 | `qwen-http/qwen21-http-qualification.json` (2 references) | HTTP scope stale | `4f9352956e4ceb085fb41d87384df6ba01fe416d46b9de0386b357800cfb8e03` | 941.8 | 5304 | 5.0 |
| 11 | `qwen-images-edit/images-edit-capability.json` (refs-2, unchanged route) | served scope stale | `feb5981d42ff97d268d645c74e93194bcc0e0fbf99966b46903345433b7566d5` | 1593.7 | 5564 | 5.0 |
| 11b | `qwen-base-images-edit/images-edit-capability.json` (NEW dev route, refs 0) | new route | `51e767ca41a89e00d057eda58d4d9791efe6a58b6b53bf02963c9795f619280e` | 1153.0 | 5332 | 4.9 |
| 11c | `qwen-wp8-images-edit/images-edit-capability.json` (refs 0 under the WP8 route ID, derived profile; not bound in dev.yaml) | decision D1 | `91a2a8d3b9cd5e374fd09d47484813f818ef3f15213cbcb741f2f126e5fb5701` | 1158.2 | 5268 | 4.9 |
| 12 | `qwen-base-2048/qwen21-qualification.json` | base scope stale | `15f45a1eb6c707904dd8903fcb674f221e51ec8624fa451f41e1b53bd490abdc` | 629.6 | 5430 | 5.4 |
| 13 | `qwen-2048-images-edit/images-edit-capability.json` | served scope stale | `34457e9b3c2f534bbccc2ead05a768cc693ce5b7df3483fdca71d7615654be3f` | 642.1 | 5390 | 4.8 |

All exit 0, board 0 MiB after each, peak shared GPU memory at most 1,000 MiB (idle about 800-870), no spill. `checks/run-summary.md` has the full table; commands are the first line of each `logs/*.log` and `tools/chain.ps1`. SDXL service F1 did not apply (that report is not stale). Each heavy run had a 300 s cool-down and the RAM gate (17.5 GB, refuse instead of proceed); free RAM was above the gate every time. A first launch of the chain through the tool shell was stopped about one minute in (2 h tool limit risk) and its orphaned `python` tree (mine) was killed; kept as `sdxl-images-edit-aborted-launch/`, `logs/03-...-aborted-launch.log`, `checks/chain-status-aborted-launch.txt`; the chain was relaunched detached.

### Decision D1 (PM decision pending user review): the WP8 route ID forces a second refs-0 report

`wp8_contracts._FAMILY_ROUTE_IDS` fixes the WP8 Qwen route ID to `qwen-image-images-edit`, and `validate_route_profile` needs that route to have `max_reference_images == 0`. A served report records and checks its route ID (`images_edit_served_evidence._require_route_identity`: "it qualified another route"). The dev refs-2 route cannot change (tests, brief), so the dev refs-0 route has another ID (`qwen-image-base-images-edit`) and its report cannot bind a profile that names the route `qwen-image-images-edit`. Conservative choice without a source change: also qualify the same binding under the WP8 ID from a profile the PM helper derives (step 11c), reference it from the helper, keep it out of `configs/dev.yaml`. Minimal source alternative if the PM prefers one report: let a WP8 route name a different dev route ID (`wp8_contracts.py`). Cost of D1: one extra 19 min run.

### configs/dev.yaml diff (evidence keys and the new route only; 109 lines)
- Rebound (whole-value path plus digest): SDXL route; FLUX http and route; Qwen listener base, service, http and route; Qwen 2048 listener base and route; HTTP `output_directory` of FLUX and Qwen set to the new tree. SDXL base and service and FLUX base and service keep their `20261003-191432` bindings.
- New block `editor.openai_images_routes.qwen-image-base-images-edit` (copy of the refs-2 route with `max_reference_images: 0`, port 8102, `max_concurrent_requests: 2`, own evidence) and its `editor.services.qwen-image-base-images-edit` selection entry (same shape as the other Images routes). No preservation or technical-verification entry (not in the candidate order). The refs-2 route and its listener are untouched except its rebound evidence digest. `configs/linux-h200.yaml` lists no Qwen Images route: unchanged.

### WP8 wiring
- `configs/evaluation/wp8.example.yaml`: `qwen_mode` stays `defer_stale` (the schema requires an inactive Qwen route there). The decision-131 comment now documents the zero-reference base profile, the fixed route ID and D1, and a commented route entry lists the owned services in order: `editor-serve` `qwen-image-editor` (8102), `sam3-serve` (8090), `correction-serve` (8070).
- `.tmp/wp8-operator/wp8_derive_route_profiles.py` (copy in `tools/`): the Qwen profile now takes the dev `qwen-image-base-images-edit` binding under `qwen-image-images-edit`, with the WP8-ID evidence from `.tmp/wp8-operator/qwen_wp8_evidence.json` (`{"path", "sha256"}`, written for report 11c); new options `--out-dir`, `--prefix`, `--qwen-evidence-placeholder`. I did not overwrite the regular `wp8-*.local.yaml`; phase D regenerates them.
- CPU probe (`tools/probe_wp8_qwen_profile.py`): with the decision-131 opt-in values, the derived profile passes `validate_route_profile(reference=False)` and `validate_loopback_dependencies`; `check_evidence_composition` on it exits 0.

### Checks

| Check | Result |
|---|---|
| `scripts/verify_evidence_bindings.py --project-root . configs/dev.yaml` | exit 0, failures 0 |
| `scripts/check_evidence_composition.py --project-root . configs/dev.yaml` | exit 0, failures 0 (listeners sdxl, flux2-klein +http, qwen-image +http, qwen-image-2048; routes sdxl, flux, qwen, qwen-base, qwen-2048) |
| Same checker on the derived WP8 Qwen profile | exit 0 |
| 33 test files (dev profile readers, hash scopes, WP8 contracts, dependencies, evaluation, live runtime, process, grounding), serial, `--no-cov -p no:cacheprovider` | 1,989 passed, 5 skipped (symlink privilege), 2 failed, 807 s (`checks/pytest.txt`) |
| After a comment-only wording fix in the new block | `test_qwen21_routes.py`: 23 passed, 1 failed (T1); checkers rerun, exit 0 |

**T1 (test finding, no test edited per the brief).**
- `test_qwen_geometry_and_deadline_overrides_load_through_the_yaml_loader` anchored on a comment line that my new block repeated (count 2); fixed in `configs/dev.yaml` by rewording that comment, now passes.
- `test_qwen21_routes.py::test_qwen_route_overrides_are_consumed` still fails: it changes the listener prompt contract and mirrors it only onto `qwen-image-images-edit`, so the new second route on the same listener is refused ("Qwen route prompt identity differs from its managed listener"). Minimal fix (proved by `tools/probe_test_fix.py`: unfixed refused, fixed validates): apply the same two contract overrides to `openai_images_routes["qwen-image-base-images-edit"]` in that test. PM owns it; the refusal is correct fail-closed behaviour.

Teardown: after every run the log footer shows 0 MiB and no compute process; at the end board 0 MiB, no compute process, ports 8070, 8090, 8100-8103 free, no `image_correction`, `pytest`, `step.ps1` or `chain.ps1` process of mine remains. Pre-existing PIDs 4532, 39768 and agy 24072 were not present and not touched. Cleanup: `.tmp/gpu-requal-1005/` and 258 own `.tmp/tests` dirs deleted, about 1.29 GiB reclaimed; the derived `requal1005-*.local.yaml` profiles were deleted.

### Configuration audit

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Override or failure test | Literal class |
|---|---|---|---|---|---|
| Zero-reference base Qwen route | `editor.openai_images_routes.qwen-image-base-images-edit.max_reference_images` (0) | `OpenAIImagesEditorSettings`; `validate_route_profile` requires 0 | `configs/dev.yaml`; WP8 example comment | composition checker; probe `probe_wp8_qwen_profile.py`; existing `test_dev_qwen_reference_bounds_fail_closed` still passes | configurable |
| Route endpoint 8102 and capacity | `...base_url`, `...max_concurrent_requests` (2) | `validate_managed_images_edit_bindings`; qualification refuses above listener capacity | dev | composition checker | configurable |
| Route model, runtime, prompt contract, geometry multiple, limits, timeout, retries | same block (copy of refs-2 values) | listener identity cross-check | dev | `T1` shows the listener contract cross-check refuses a mismatch | configurable / artifact-bound (runtime commit, prompt contract) |
| Route selection entry | `editor.services.qwen-image-base-images-edit` | `EditorServiceSelectionSettings` | dev | composition checker | configurable |
| New route evidence binding | `...capability_evidence_path`/`_sha256` | digest recomputed; both checkers | dev | both exit 0 | artifact-bound |
| Nine rebound bindings and two HTTP `output_directory` values | see diff above | same | dev | both exit 0; `test_flux2_private_http.py`, `test_qwen21_qualification.py` pass | artifact-bound / configurable |
| WP8 Qwen opt-in values | `wp8.example.yaml` comment only (no key changed) | `WP8Settings` (example loads, tests pass) | example | probe with include mode | no runtime value changed |
| No source, schema, default or contract change | none | none | none | none | none |

### not_run
Full suite (CI), ruff/flake8/mypy (no Python changed), mutation testing (no source change), Linux and multi-GPU, quality review of candidates (MAE figures are not a verdict), D2 Gemini, WP8 itself (phase D), N = 3 (decision 114), an independent review.

### Handoff
- **Current status:** `TESTING`: evidence complete and bound on `5eb29ad`; one test (T1) needs a PM edit; nothing committed.
- **What was already done:** nine stale reports regenerated and rebound, new dev route qualified and bound, WP8-ID report 11c qualified, `configs/dev.yaml` and the WP8 example updated, helper updated, both checkers exit 0, GPU and ports at baseline, scratch removed.
- **What the next agent must do:** the PM applies the T1 test fix, decides D1 (accept the second report or change `_FAMILY_ROUTE_IDS` use), integrates `configs/dev.yaml`, `configs/evaluation/wp8.example.yaml` and the evidence tree; phase D runs the helper (no options) to regenerate the three local profiles, with `qwen_wp8_evidence.json` already naming report 11c.
- **What must not be repeated:** do not regenerate these reports unless a hash-scoped file changes again; do not bind report 11c in `configs/dev.yaml` (its route ID is the WP8 one); do not use the dev refs-2 route for WP8 admission; do not launch long chains through the tool shell (use a detached process).
- **Lessons:** a background tool task has a 2 h cap that would have killed a 3.5 h chain; launch detached. Adding a second route on a listener makes tests that edit the listener contract mirror both routes.