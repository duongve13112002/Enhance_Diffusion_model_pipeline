# R3 final 8 GB GPU batch runbook

Prepared 2026-10-11 by `sonnet-gpuprep` (R3-GPU-PREP). Owner of execution: the PM. Nothing here was run by the preparer (no GPU, no live call). Decisions: 175 (GPU runs while the user is away, one heavy model at a time), 250b (measure the enhancement stage), 252 (requalify once after code freeze; Gemini at most 5 successful image calls, failures not counted).

All commands are PowerShell 5.1 from the canonical root `D:\Project_github\Enhance_Diffusion_model_pipeline`. Only the final push and the CI run need the user present; no GPU step does.

## 0. Requalification inventory

Every report below carries an `implementation_sha256` of its qualifier's import closure; INT `619924fb` changed that closure, so each is stale (probe: `tasks/R3_GPU_PREP_TASK.md` Research evidence). Order is one model family at a time, 300 s cool-down before every heavy run. Wall time and peaks are from the R2 final batch (`tasks/R2_FINAL_GPU_REQUAL_TASK.md`); free RAM must be at least 17.5 GB before FLUX or Qwen.

| # | Service / scope | Qualifier (`-m image_correction ...`) | Wall s | Peak VRAM MiB / RSS GB | 8 GB |
|---|---|---|---|---|---|
| 1 | SDXL base | `editor-live-smoke` (after `editor-live-smoke-manifest`) | ~157 | 7,254 / 9.1 | yes |
| 2 | SDXL service | `sdxl-service-qualification --route-id sdxl --base-report` | ~126-189 | 7,254 / 9.4 | yes |
| 3 | SDXL images-edit | `images_edit_qualification --route-id sdxl-images-edit` | ~392-404 | 7,254 / 9.7 | yes |
| 4 | FLUX.2 base | `flux2-live-qualification --route-id flux2-klein` | ~278 | 6,110 / 3.4 | yes |
| 5 | FLUX.2 service | `flux2-service-qualification --base-report` | ~112 | 6,098 / 2.9 | yes |
| 6 | FLUX.2 HTTP | `flux2-http-qualification` (binds `allow_tf32`) | ~137 | 6,098 / 3.0 | yes |
| 7 | FLUX.2 images-edit | `images_edit_qualification --route-id flux2-klein-images-edit` | ~472 | 6,098 / 3.5 | yes |
| 8 | Qwen edit 1536 base (N=2) | `qwen21-live-qualification --route-id qwen-image` | ~730 | 5,238 / 5.6 | yes |
| 9 | Qwen service | `qwen21-service-qualification` | ~473 | 5,432 / 4.8 | yes |
| 10 | Qwen HTTP | `qwen21-http-qualification` | ~934 | 5,400 / 5.0 | yes |
| 11 | Qwen images-edit | `images_edit_qualification --route-id qwen-image-images-edit` | ~1,580 | 5,620 / 5.0 | yes |
| 11b | Qwen base images-edit (0 refs), optional | `images_edit_qualification --route-id qwen-image-base-images-edit` | not recorded | not recorded | yes |
| 12 | Qwen 2048 base | `qwen21-live-qualification --route-id qwen-image-2048` | ~625 | 5,366 / 5.0 | yes |
| 13 | Qwen 2048 images-edit | `images_edit_capacity_one_qualification` | ~635 | 5,326 / 4.4 | yes |
| 14 | Embedding (Qwen3) | `embedding-live-smoke --output-dir ... --confirm-live` | not recorded | not recorded | yes |

Total for 1-13: about 2 h 20 min of run time plus about 1 h 05 min of cool-downs.

`not_run` (reason; each is a PM decision, none is silently dropped):

| Scope | Reason |
|---|---|
| Gemini reference/edit matrix (`gemini_reference_smoke`, 5 calls plus 1 reserve) | Would alone spend the whole decision-252 budget of 5 successful image calls; the budget goes to the Gemini generation smoke (step 4). `gemini_smoke` evidence has no CLI. PM to decide. `--host-check` is zero cost and is in section 2. |
| Placement and WP8 whole-package digests | Need the multi-hour `scripts/wp8_editor_comparison.py` operator run with PM gates (`tests/CPU_GPU_TEST_PLAN.md`, WP8). PM decision. |
| WP10 VLM (`scripts/wp10_vlm_live_requalification.py`) | Out of this preparation's inventory scope; run only if the PM lists it. |
| Qwen-Image-2.1 T2I | Needs hardware beyond 8 GB. |
| H200 and Vast profiles | Other hardware. |
| EmbeddingGemma2 | Own environment `.venv-embedding-gemma2`; not part of the generation path. |
| Correction-on e2e | `generation_service_from_runtime` raises `correction_not_wired` for `after_generation`; needs the `correction-serve` HTTP path. |

## 1. PM preconditions (blocking)

1. Canonical `main` must contain the INT code. Merge `r3-integration-20261008` locally, no push. Then the digest probe and the commands below run against INT.
2. Copy `configs/evaluation/r3-gen-8gb.local.yaml` (ignored) into the canonical root if it is not there.
3. Resolve blockers B1 (WeeLLM pin `f9330d1edf9c` versus installed `de0fa799`) and B2 (FLUX evidence under `runs/r3-ready-8gb/` is stale). Step 3 rebinds B2; B1 is a PM decision.
4. At least 17.5 GB free RAM; nothing else on the GPU.
5. Copy the proven R2 helpers (ignored, canonical) into one tool directory, for example `runs/r3-gpu/<stamp>/tools/`:
   - `runs/r2-final/20261003-191432/tools/step.ps1` (bounded command, GPU/RSS sampling, waits for 17.5 GB RAM, writes `logs/<name>.log`),
   - `runs/r2-final/20261006-122105/tools/rebind.py` and `setdir.py`.
   `step.ps1` hardcodes `runs\r2-final\$Stamp\logs`, so create the run directory as `runs\r2-final\<stamp>` (or edit that one path in the copy).

## 2. CPU preflight (no GPU)

```powershell
Set-Location D:\Project_github\Enhance_Diffusion_model_pipeline
$env:PYTHONNOUSERSITE = "1"; $env:PYTHONDONTWRITEBYTECODE = "1"
$py = ".venv\Scripts\python.exe"
& $py -c "import image_correction,sys; print(image_correction.__file__)"   # must be under this root's src
& $py -m image_correction doctor --project-root . --config configs/dev.yaml
$profiles = "configs/dev.yaml", "configs/evaluation/r3-gen-8gb.local.yaml"
& $py scripts\verify_evidence_bindings.py --project-root . @profiles
& $py scripts\check_evidence_composition.py --project-root . @profiles
& $py -m image_correction.gemini_reference_smoke --host-check
nvidia-smi --query-gpu=memory.used --format=csv,noheader,nounits   # expect ~0
```

Expected before rebinding: the digest checks report the stale bindings of section 0. Evidence written: console only.

## 3. Requalification (steps 1-13)

Use the R2 chain as the template: `runs/r2-final/20261005-071500/tools/chain.ps1` holds the exact argument arrays for rows 3, 6-13 (sources `runs/e2e-white-mug-20260923/source.png`, `runs/r2-wp12b2/inputs/*`, seeds 7/8/11/12/20260926, strengths 0.75 and 0.6). Rows 1, 2, 4, 5, 14 use the commands in `tasks/R2_FINAL_GPU_REQUAL_TASK.md`. Copy it, set `$OLD` to the previous stamp, and keep its rules:

- Each step: `Step <name> <timeout s> "<args joined by |>" <pre-sleep 300> <new evidence> <old evidence>` runs `step.ps1`; the chain stops at the first failure.
- After a success, `rebind.py <old evidence path> <new path under runs/> 1` rewrites the `*_evidence_path` / `*_evidence_sha256` pair in `configs/dev.yaml` by whole value. Rows 1, 2, 4, 5, 14 rebind in `configs/dev.yaml` and the profiles that cite them the same way.
- Before each HTTP run (rows 6 and 10) `setdir.py <old output dir> <new output dir>` points `output_directory` at a new, non-existent directory.
- Order: 1, 2, 3 (SDXL); 4, 5, 6, 7 (FLUX); 8, 9, 10, 11 (+11b) (Qwen 1536); 12, 13 (Qwen 2048); 14. One heavy model at a time; `step.ps1` samples VRAM before and after.
- After each family run `nvidia-smi` and require 0 MiB and no compute apps before the next family.

Verify afterwards:

```powershell
& $py scripts\verify_evidence_bindings.py --project-root . @profiles
& $py scripts\check_evidence_composition.py --project-root . @profiles
& $py -m image_correction doctor --project-root . --config configs/dev.yaml
```

Evidence written: per step `runs/r2-final/<stamp>/<step>/*.json`, `logs/<step>.log`, `logs/<step>.samples`, `checks/chain-status.txt`; the rebound `configs/dev.yaml` (ignored profile edits are PM-owned). Any failed step is reported as a failure, never retried silently.

## 4. Gemini generation smoke (counts against the 5)

1. Derive an ignored profile `configs/evaluation/r3-gen-8gb-gemini.local.yaml` from `r3-gen-8gb.local.yaml`: merge `configs/overlays/gemini-generator.example.yaml` (registers `generation_pipeline.generators.gemini`), set `policy.allow_cloud: true`, `max_calls_per_job: 4` (overlay value, one call per image), `max_calls_total: 5`, and a fresh `call_ledger_path` (the overlay default `./.tmp/gemini-generation-call-ledger.sqlite3` is fine if the file does not exist). The credential is a project-local file under `.secrets/` that project Python loads; do not open it.
2. Run (one case, one image):

```powershell
& $py scripts\r3_e2e\run_generation_e2e.py --project-root . --config configs/evaluation/r3-gen-8gb-gemini.local.yaml --plan configs/evaluation/r3-e2e-gemini-smoke-plan.example.json --confirm-live
```

The driver refuses a plan whose worst case exceeds `gemini_success_budget`, counts successful calls by provider response id, and aborts on overspend. Two more successful calls remain for a second prompt only if the PM adds a case. Evidence: `runs/r3-e2e-gemini-smoke/<run_id>/` (`environment.json`, `plan.json`, `run-summary.json`, per case `job.json`, `terminal.json`, `timing.json`, `calls.json`, `candidates/`, `deliverable.*`). The PM records the total successful Gemini calls in `tasks/STATUS.md`.

## 5. 8 GB end-to-end generation (about 5 prompts)

1. Derive an ignored profile `configs/evaluation/r3-gen-8gb-e2e.local.yaml` from `r3-gen-8gb.local.yaml` (cloud stays off, `claude.enabled: false`):
   - `generation_pipeline.enhancement.mode: vlm` with the `prompt_ids` per family,
   - `generation_pipeline.retrieval.mode: auto`, `keyword_source: original`, plus the `knowledge:` client block whose `api_key_file` is a direct child of `.secrets/` holding the `generation_retrieval` key (do not open it),
   - `generators.flux2-klein.client.reference_generation.enabled: true` (references on),
   - `correction.mode: off` (`not_run`, see section 0),
   - the FLUX evidence bindings rebound in step 3.
2. Free RAM and VRAM checks, then a 300 s cool-down after the last requalification:

```powershell
nvidia-smi --query-gpu=memory.used --format=csv,noheader,nounits
& $py scripts\r3_e2e\run_generation_e2e.py --project-root . --config configs/evaluation/r3-gen-8gb-e2e.local.yaml --plan configs/evaluation/r3-e2e-generation-plan.example.json --confirm-live
```

The plan has 5 registered prompts, `n: 2`, 60 s between jobs, 3,600 s per job and 14,400 s per run (edit a copy of the plan to change them; the driver does not retry). Exit 0 means every job completed; 1 means some job was not completed or was skipped; 2 means setup refused. Neither says the quality is accepted: `run-summary.json` carries `quality.judged: false`, and the user judges against the pre-registered criteria.

Enhancement stage measurement (decision 250b): per case `timing.json` holds `vlm_load_seconds`, `gpu_lease_wait_seconds`, `rewrite_call_seconds`, `local_total_seconds`. Give those to the user for the deadline choice. Evidence: `runs/r3-e2e-8gb/<run_id>/`.

## 6. Stop and release checks

The driver runs in-process and closes the managed WeeLLM generator itself. Afterwards, for each step:

```powershell
nvidia-smi --query-gpu=memory.used --format=csv,noheader,nounits   # expect ~0 MiB
nvidia-smi --query-compute-apps=pid,process_name,used_memory --format=csv,noheader   # expect no rows
```

If a process remains, stop only a PID the batch started (taskkill /PID <pid> /T /F); never kill by name. A VRAM reading that does not return to ~0 MiB is a lifecycle defect to report, not to clear by restarting. Delete batch temp trees under `.tmp/` after the evidence is copied.

## 7. After the batch

Re-run section 2's two digest checks (with `$profiles`), record results in `tasks/STATUS.md`, then (user present) push once and read the Ubuntu CI result (decision 159).
