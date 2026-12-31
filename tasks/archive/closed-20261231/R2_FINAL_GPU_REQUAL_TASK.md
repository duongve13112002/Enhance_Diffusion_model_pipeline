> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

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

## Attempt 1 (Claude Code, `sonnet-implementer-medium`, 2026-10-03 UTC)

Qualified against `3d28681bf7417c03f95305554b21614e284137a7` (`git diff --quiet HEAD -- src scripts configs` clean at start; `src`, `scripts`, `tests`, `contracts` still clean at the end; only `configs/dev.yaml` changed). Host: Windows 11, RTX 5070 Laptop 8,151 MiB. Evidence root `runs/r2-final/20261003-191432/` (logs, 5 s samples, tools, checks). Wrapper `tools/step.ps1` is the P4b wrapper with paths renamed (project `.venv`, project-local TEMP/TMP, 5 s sampling of board VRAM, tree RSS and system GPU shared memory, RAM gate of 17.5 GB). Every run: baseline 0 MiB and no compute process; 0 MiB and none after. Label for all runs: GPU live (single-run performance figures). Preflight without `--download`: `doctor` ok, `editor-bootstrap` ok, `qwen21-bootstrap` ok (the CLI takes no `--config`; a `--profile configs/dev.yaml` call fails with `qwen21_package_profile` because `--profile` expects a package profile JSON, so the bare command was used).

### Result: all 13 reports regenerated and bound; both checkers exit 0; no failure, no retry

| # | Report (bound in `configs/dev.yaml`) | SHA-256 | Wall (s) | Peak board MiB / tree RSS |
|---|---|---|---|---|
| 1 | `sdxl-base/sdxl-editor-qualification.json` | `ee567e3f...f6858a` | 157 | 7,254 / 9.1 GB |
| 2 | `sdxl-service/sdxl-editor-service-concurrency.json` (pure CLI, first try) | `53a7d5c0...0f22` | 126 | 7,254 / 9.4 GB |
| 3 | `sdxl-images-edit/images-edit-capability.json` | `4cf272f8...9e1f` | 392 | 7,254 / 9.7 GB |
| 4 | `flux-base/flux2-qualification.json` | `c05afe3d...cb12` | 278 | 6,110 / 3.4 GB |
| 5 | `flux-service/flux2-service-concurrency.json` | `b6c7e82b...b04d` | 112 | 6,098 / 2.9 GB |
| 6 | `flux-http/flux2-http-qualification.json` | `58cd9163...66f9` | 137 | 6,098 / 3.0 GB |
| 7 | `flux-images-edit/images-edit-capability.json` | `ecf5e12f...70b9` | 473 | 6,098 / 3.5 GB |
| 8 | `qwen-base-1536x1024/qwen21-qualification.json` (N = 2) | `6a2f8f7b...b9ce` | 730 | 5,238 / 5.6 GB |
| 9 | `qwen-service-1536x1024/qwen21-service-concurrency.json` | `abc3db6c...f4e3` | 473 | 5,432 / 4.8 GB |
| 10 | `qwen-http/qwen21-http-qualification.json` (2 references exercised) | `26de41b2...158a` | 934 | 5,400 / 5.0 GB |
| 11 | `qwen-images-edit/images-edit-capability.json` (2 references) | `40e51718...ea7b9` | 1,580 | 5,620 / 5.0 GB |
| 12 | `qwen-base-2048/qwen21-qualification.json` | `39604ddb...78d8` | 625 | 5,366 / 5.0 GB |
| 13 | `qwen-2048-images-edit/images-edit-capability.json` | `e146e273...3ace` | 635 | 5,326 / 4.4 GB |

Full digests: `runs/r2-final/20261003-191432/checks/report-sha256.txt` and `configs/dev.yaml`. Peak values are 5 s wrapper samples (the harnesses record faster samples in their reports). Per-run table: `checks/run-summary.txt`. Peak system GPU shared memory stayed at most 1,719 MiB (idle about 1,550 MiB), so no spill. Served arrival gaps: SDXL 15-31 ms (5 of 5 rounds batched), FLUX 0-16 ms (3 of 3), Qwen 16 ms (2 of 2). The Qwen 1536 route peaked at 5,620 MiB board against the 6,144 MiB private HTTP limit at N = 2 (as in P4b, 5,754 MiB). The SDXL service report passed on the first plain CLI run, so F1 needed no rerun (the P4b race residual R-F1 was already addressed on main; not re-diagnosed here).

### Commands (all `.venv\Scripts\python.exe`, `--project-root .`, `--config configs/dev.yaml`; PYTHONNOUSERSITE=1, PYTHONDONTWRITEBYTECODE=1; `--confirm-live` where required; cool-down 300 s before each heavy run)

Identical to P4b (see that file), with output under `runs/r2-final/20261003-191432/`: `editor-live-smoke-manifest --service-id sdxl-editor` then `editor-live-smoke`; `sdxl-service-qualification --route-id sdxl`; `images_edit_qualification` for sdxl, flux, qwen; `flux2-live-qualification`, `flux2-service-qualification`, `flux2-http-qualification --seed-a 11 --seed-b 12`; `qwen21-live-qualification` (1536 with two `--reference-image`, then 2048), `qwen21-service-qualification`, `qwen21-http-qualification`; `images_edit_capacity_one_qualification`. Each log's first line holds the exact command line (`logs/NN-*.log`). Rebinding used `tools/rebind.py` (whole-value path and digest replace, asserted match counts, no `././`) in P4b order; the HTTP `output_directory` of FLUX and Qwen was set to the new directory before each HTTP run. One comment on `configs/dev.yaml` line 749 still cites `runs/r2-p4b` as the historical N = 3 measurement; it is prose, not a binding.

### Checks

| Check | Result |
|---|---|
| `scripts/verify_evidence_bindings.py configs/dev.yaml` | exit 0, `failures 0` (`checks/bindings.txt`) |
| `scripts/check_evidence_composition.py configs/dev.yaml` | exit 0, `failures 0`: listeners sdxl, flux2-klein (+http), qwen-image (+http), qwen-image-2048 and the four routes OK (`checks/composition.txt`) |
| 28 test files that read `configs/dev.yaml` and the rebound keys (intersection of greps for `dev.yaml` and `evidence_path`/`evidence_sha256`/`http_qualification`), serial, `--no-cov -p no:cacheprovider --basetemp=.tmp/final-gpu-a/pytest-1` | 1,543 passed, 5 skipped (Linux procfs; symlink privilege), 0 failed, 637 s (`checks/pytest.txt`, runner `tools/run_tests.ps1`) |
| ruff, flake8, mypy | `not_run`: no Python changed |
| `git diff` of `configs/dev.yaml` | 28 lines changed: only evidence paths, digests and two HTTP `output_directory` values; no `r2-p4b` binding left |

Teardown: after every run the log footer shows 0 MiB board memory and an empty compute list; at the end board memory is 0 MiB, no compute process, ports 8090 and 8100-8103 are free, no `image_correction`, `pytest` or `step.ps1` process remains. The only listener present before and after is the unrelated loopback port 49669 (pid 1832), which I did not touch. Free RAM was above 17.5 GB at every start.

### Configuration audit

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Non-default override or failure test | Retained-literal class |
|---|---|---|---|---|---|
| SDXL base binding | `editor.local.service.capability_evidence_path`/`_sha256` (YAML anchor shared with `local_services.sdxl`) | digest recomputed at load; both checkers | `configs/dev.yaml` | both checkers exit 0; `test_evidence_checker_scripts.py` | artifact-bound |
| SDXL service binding | `editor.local.service.concurrency_evidence_path`/`_sha256` (anchor) | same | dev | same | artifact-bound |
| SDXL route binding | `editor.openai_images_routes.sdxl-images-edit.capability_evidence_path`/`_sha256` | same | dev | same | artifact-bound |
| FLUX base, service, HTTP and route bindings | `editor.local_services.flux2-klein.service.{capability,concurrency}_evidence_*`, `editor.services.flux2-klein.http_evidence_*`, `editor.openai_images_routes.flux2-klein-images-edit.capability_evidence_*` | same | dev | same | artifact-bound |
| Qwen 1536 base, service, HTTP and route bindings (N = 2 unchanged) | `editor.local_services.qwen-image.service.{capability,concurrency}_evidence_*`, `editor.services.qwen-image.http_evidence_*`, `editor.openai_images_routes.qwen-image-images-edit.capability_evidence_*` | same | dev | same | artifact-bound |
| Qwen 2048 base and route bindings | `editor.local_services.qwen-image-2048.service.capability_evidence_*`, `editor.openai_images_routes.qwen-image-2048-images-edit.capability_evidence_*` | same | dev | same | artifact-bound |
| FLUX and Qwen HTTP output destination | `editor.services.{flux2-klein,qwen-image}.http_qualification.output_directory` | resolved under `runs`/`output_root` | dev | `test_flux2_private_http.py::test_config_pair_topology_and_non_default_qualification_overrides`, `test_qwen21_qualification.py::test_http_runner_publishes_a_report_its_validator_accepts` (both inside the 1,543 passed) | configurable |
| Qwen reference bounds, geometry, steps, seeds, retries, lifecycle | unchanged | unchanged | dev | unchanged | no runtime source, schema, default or example profile changed |

### not_run

D2 Gemini and phases B and C (WP10, B3 live, WP8); N = 3 (not retried, decision 114); the full suite and independent reviews; ruff, flake8, mypy; Linux and multi-GPU; quality review of the candidate images (the reports' MAE figures are not a quality verdict); the other ~41 test files that mention `dev.yaml` without the rebound keys.

### PM decisions pending user review

None beyond the brief. One minor choice: I ran the test-file set as the intersection of the two greps (28 files) instead of the 21 files P4b used, because the code changed since; no failure either way.

### Cleanup

Scratch `.tmp/final-gpu-a/` (0.862 GiB) and the 283 `.tmp/tests` directories created by my pytest run (0.081 GiB; identified by creation time after my start, no other python process running) were deleted: about 0.94 GiB reclaimed. Older `.tmp/tests` directories (about 2.5 GiB) belong to earlier runs and were left. Kept under `runs/r2-final/20261003-191432/`: 13 bound report directories, `logs/`, `tools/`, `checks/`, the SDXL request manifest.

### Handoff

- **Current status:** `TESTING`: phase A evidence complete and bound on `3d28681`; nothing committed.
- **What was already done:** 13 GPU live reports, `configs/dev.yaml` rebound (28 lines), both checkers exit 0, 1,543 dev-profile tests pass, GPU and ports at baseline, scratch removed.
- **What the next agent must do:** the PM reviews and integrates `configs/dev.yaml` and the evidence directory (no `src` change, so no hash-scope staleness); then phases B and C (D2, WP10, B3 live, WP8) may start against these bindings.
- **What must not be repeated:** do not regenerate these 13 reports unless a hash-scoped source file changes; do not rebind older P4b reports; do not retry Qwen 1536 at N = 3; do not call `qwen21-bootstrap --profile configs/dev.yaml`.

## Attempt 2 (partial phase A requalification, decision 139b; Claude Code, `sonnet-implementer-medium`, 2026-10-04 UTC)

Scope: regenerate exactly the six reports whose implementation-file hash scopes went stale after the PM fixes (`3e97678`, `b089714`), at main `7af8432` (HEAD later moved to a docs-only `a062f30`; `git diff --quiet HEAD -- src scripts` exits 0, `src/`, `scripts/`, `tests/` and `contracts/` are unchanged). The seven still-valid reports of the first run `runs/r2-final/20261003-191432/` were kept and never rebound.

#### Results (GPU live, new root `runs/r2-final/20261004-000830/`)

| Step | Report | SHA-256 | Wall s | Peak board MiB | Peak tree RSS GB | VRAM after |
|---|---|---|---|---|---|---|
| 03 | `sdxl-images-edit/images-edit-capability.json` | `b1058de38d46a7f97ea0f977128dbe5c4810c7921917a901e9f4354e1a0b41b1` | 404.1 | 7254 | 9.7 | 0 |
| 06 | `flux-http/flux2-http-qualification.json` | `41e15cb135117c82dee49b0e5a3de049fd8f16325829737d235aa1f38962a4f4` | 137.9 | 6110 | 2.8 | 0 |
| 07 | `flux-images-edit/images-edit-capability.json` | `321383d9cad8de8e6a7cf296ea5498cec4875082ea78d879ecb17028fbfd2d05` | 471.7 | 6110 | 3.5 | 0 |
| 10 | `qwen-http/qwen21-http-qualification.json` | `e391cd4fb0bc7f9b526baa40feb396b4166aa3bdd24c2825160aae329dbd744c` | 940.2 | 5562 | 5.0 | 0 |
| 11 | `qwen-images-edit/images-edit-capability.json` (N = 2, decision 114) | `c7ec3cff5da4015b8888638ee6cd426e3f0598014413725948296ab971b780ce` | 1580.4 | 5268 | 5.0 | 0 |
| 13 | `qwen-2048-images-edit/images-edit-capability.json` | `6fa9e6cfb45a2484a75aafae66d7b71e8717e3916f83240e6a339a889d2cdee1` | 635.0 | 5838 | 4.8 | 0 |

- Commands: the P4b procedure of Attempt 1, run through a sequential PowerShell chain that stops on the first failure (`.tmp/final-gpu-b2/chain.ps1`, deleted; logs and per-step JSON in `runs/r2-final/20261004-000830/logs/`). Each run used one GPU job at a time with a 300 s cool-down. FLUX and Qwen HTTP `output_directory` was pre-edited to the new root before each run (it must not exist). `configs/dev.yaml` was rebound after each success by whole-value path+SHA-256 pairs: 14 insertions, 14 deletions, only the four `capability_evidence_*` pairs and the two `http_evidence_*` pairs with their `output_directory`.
- `verify_evidence_bindings.py configs/dev.yaml`: failures 0, exit 0. `check_evidence_composition.py configs/dev.yaml`: 4 listeners and 4 routes OK, failures 0, exit 0 (`checks/bindings.txt`, `checks/composition.txt`).
- Dev-profile test files (28 files from `runs/r2-final/20261003-191432/tools/run_tests.ps1`), serial, `--no-cov -p no:cacheprovider`, project-local TEMP/TMP, no `CUDA_VISIBLE_DEVICES`: **1548 passed, 5 skipped** in 640 s, exit 0 (`checks/pytest.txt`). The 5 skips are host skips (Linux procfs, symlink privilege `WinError 1314`); they are `not_run` on this host, not inferred from another platform.
- Teardown: no process of mine remained, ports free, board 0 MiB after each run.

#### Configuration audit

Config impact: tracked `configs/dev.yaml` only, six evidence bindings (`editor.services.<id>.http_evidence_*`, `editor.openai_images_routes.<id>.capability_evidence_*`, HTTP `output_directory`). Validation: `verify_evidence_bindings.py` and `check_evidence_composition.py` (both exit 0). No source, test or contract change, so no new literal. Non-default override tests are the existing dev-profile tests above (passed). Literal class: not applicable (no code literal changed); the bound values are `artifact-bound`.

#### Current status
`TESTING` (part 1 complete; part 2 and 3 are in `tasks/R2_FINAL_GPU_PHASE_B_TASK.md` Attempt 2).

#### What was already done
The six stale bindings are regenerated and rebound; both checkers and the 28 test files pass. Seven first-run reports are still valid and bound.

#### What the next agent must do
Commit `configs/dev.yaml` with the new reports under `runs/r2-final/20261004-000830/` cited (PM owns Git). Reference the new root in the P4b record.

#### What must not be repeated
Do not rebind or regenerate the seven valid first-run reports. Do not reuse the old six reports: their hash scopes are stale after `3e97678` and `b089714`.

#### Lessons learned
None new for this part: the chain had no failure and no retry.

## Attempt 3 (phase B3)

Agent: Claude Code, `sonnet-implementer-medium`. Partial phase A requalification (decision 139b), user away.

- **Code SHA:** `a6b0bdcfcadda9a2c7d1454715f72fa01d5f4b46` (merge `3c20b22`). `git diff --quiet HEAD -- src scripts` exit 0 (no source or script change). `configs/` differs only by the `configs/dev.yaml` rebinds (20 insertions, 20 deletions).
- **Stale before:** `verify_evidence_bindings.py` listed nine stale bindings (as expected): sdxl-images-edit, flux-images-edit, qwen-images-edit, qwen-2048-images-edit capability reports; flux-http; qwen-http; qwen-base-1536x1024; qwen-service-1536x1024; qwen-base-2048.
- **Regenerated** into `runs/r2-final/20261004-191554/` in P4b order, plain CLI, 5 minute cool-down, RAM admission. All nine exit 0, VRAM after each step 0. Qwen 1536x1024 stays at N = 2 references (decision 114).
- **Rebound only those nine keys** (whole-value path+SHA pairs, HTTP `output_directory` pre-edited to the new directory). The first-run sdxl-base, sdxl-service, flux-base and flux-service reports under `runs/r2-final/20261003-191432/` stay bound (still valid).
- **Checkers:** `verify_evidence_bindings.py configs/dev.yaml` exit 0 (failures 0); `check_evidence_composition.py` exit 0 (failures 0). Dev-profile test files rerun serially with `--no-cov`: 1552 passed, 5 skipped.

| Report (under runs/r2-final/20261004-191554/) | Wall s | Peak board MiB | SHA-256 |
|---|---|---|---|
| sdxl-images-edit/images-edit-capability.json | 399.1 | 7254 | fdcef04d9b4655257014e7e6d62fd103013dd868a8c6f4fa6e64967a3c4699d8 |
| flux-http/flux2-http-qualification.json | 138.5 | 6098 | 0ff5fec30890d8f517972b3a981a04b236b37828531b65a4b754f8226ea81286 |
| flux-images-edit/images-edit-capability.json | 472.0 | 6110 | a558e972e5e2a70e9f3c7977dc08a60512afda6a686503baa94a4422d0d713c0 |
| qwen-base-1536x1024/qwen21-qualification.json | 734.9 | 5562 | f32f91fa9f1fa12a44d207e9ebe261dfd6c7c94c36560ff8bd97627cafc76e59 |
| qwen-service-1536x1024/qwen21-service-concurrency.json | 473.2 | 5408 | e263b1b0bfd3f09e6325e97d8d292f7cd64fe69922457c876d8c9e265b87065f |
| qwen-http/qwen21-http-qualification.json | 934.2 | 5562 | f3ccdf0d5802fcc82a619d0661ba89fe9d3fa146929f4baa6c30e137595fe40d |
| qwen-images-edit/images-edit-capability.json | 1587.5 | 5564 | 9a590ec0d9173de036a213de465ae9df1195e9de0b3ab0ae244a39bc3ef6d065 |
| qwen-base-2048/qwen21-qualification.json | 623.8 | 5366 | bbb722be1a5c9c681b30344510f4d31d3914f66f29273acd07e272cb852438b3 |
| qwen-2048-images-edit/images-edit-capability.json | 635.5 | 5204 | ef9b2babc6ac22258e0498e57537a36989d86039bfdcf7bbcdcefd16054e91ac |

Configuration audit: no runtime value changed; only evidence path+hash bindings in `configs/dev.yaml` (literal class: artifact-bound), validated by both checkers.
not_run: full suite (CI owns it); mutation testing (no source change).
Labels: Current status: phase A bindings valid at `a6b0bdc`. Done: nine regenerated and rebound. Next: none for phase A unless a hash scope file changes again. Do not repeat: regenerating the still-valid first-run reports.
Lessons: name scratch scripts distinctively (an `inspect.py` shadowed the stdlib).
