# R3 final 8 GB GPU batch runbook

Prepared 2026-10-11 by `sonnet-gpuprep` (R3-GPU-PREP, attempt 3). Owner of execution: the PM. Nothing here was run by the preparer (no GPU, no live call, no credential opened); every `not_run` below says why. Decisions: 175 (GPU runs while the user is away, one heavy model at a time), 250b (measure the enhancement stage), 252 (requalify once after code freeze; Gemini at most 5 successful image calls).

All commands are PowerShell 5.1 from the canonical root `D:\Project_github\Enhance_Diffusion_model_pipeline`. Only the final push and the CI run need the user present.

## 0. PM decisions pending user review

| # | Decision taken here (conservative, reversible) | Alternative for the user |
|---|---|---|
| D1 | **Decided by the user (decision 257):** the Gemini generation smoke runs with at most 5 successful image calls (failures not counted); the `gemini-reference` requalification is `not_run: needs a new user budget decision and an allocation path the code does not offer` (the reference role is already spent). Section 6. | None. |
| D2 | Correction-on e2e runs as **arm C** (section 7) through the real `correction-serve` HTTP service: the driver's `--service-client` mode (R3-CORRECT-HTTP) talks to it over the generation-jobs API and never starts a model itself; correction-on without it is refused (`correction_requires_http_mode`). Arm C is `not_run` until the PM runs it live. SAM 3 and VLM residency beside FLUX on 8 GB is an unverified assumption: the profile unloads each model before the next loads, and the sampler measures the peak for the first time. | Skip arm C; the correction-off arms A/B are unaffected. |
| D3 | Git layout (section 1): the batch runs on a new local branch `r3-batch-20261011`, never `main`; STATUS and docs commits go through a separate `main` worktree; nothing is pushed until the single R3 push with the user present (decision 166). | None: merging INT into `main` would let the next docs-only `[skip ci]` push publish R3 code without CI. |

## 1. Git layout (PM runs these; no push)

The PM first commits attempt 2 on `r3-gpu-prep-20261011` (it already contains INT `619924fb`; the driver, the rebind helper and this runbook live there, not on `main`).

```powershell
Set-Location D:\Project_github\Enhance_Diffusion_model_pipeline
git status --short                                    # no tracked changes allowed
git switch -c r3-batch-20261011 r3-gpu-prep-20261011
git merge-base --is-ancestor 619924fb HEAD; $LASTEXITCODE   # expect 0
git worktree add .tmp\worktrees\main-docs main        # STATUS/docs commits only, made from there
```

- The rebound `configs/dev.yaml` is tracked: commit it on `r3-batch-20261011`, never on `main`. The e2e profile is ignored; the tracked example keeps its R2 bindings (the files still exist) and zero FLUX digests.
- At the end, with the user present: one push of `r3-batch-20261011` to the confirmed remote, read the Ubuntu CI once, then merge into `main`.

## 2. Requalification inventory

Every report carries an `implementation_sha256` of its qualifier's import closure; INT `619924fb` changed that closure, so each below is stale (probe: `tasks/R3_GPU_PREP_TASK.md`). The R3-READY `flux-base` (`8e72327f...`) is fresh, but `configs/dev.yaml` binds the stale R2 `flux-base`; the R3-READY `flux-service` report is stale. Wall time and peaks are from the R2 final batch (`tasks/R2_FINAL_GPU_REQUAL_TASK.md`). Free RAM at least 17.5 GB before FLUX or Qwen; 300 s cool-down before every heavy run.

D = `configs/dev.yaml`. E = the ignored e2e profile of section 4. Every old path below occurs exactly once in D and in E (probe in the task file), so each rebind uses `=1` per profile.

| # | Scope | Qualifier (`-m image_correction ...`) | Wall s | Peak VRAM MiB | Old evidence (stamp `runs/r2-final/<s>`; r3r = `runs/r3-ready-8gb`) |
|---|---|---|---|---|---|
| 1 | SDXL base | `editor-live-smoke-manifest`, `editor-live-smoke` | ~157 | 7,254 | `20261003-191432/sdxl-base/sdxl-editor-qualification.json` |
| 2 | SDXL service | `sdxl-service-qualification` | ~126-189 | 7,254 | `20261003-191432/sdxl-service/sdxl-editor-service-concurrency.json` |
| 3 | SDXL images-edit | `images_edit_qualification` | ~400 | 7,254 | `20261006-122105/sdxl-images-edit/images-edit-capability.json` |
| 4 | FLUX.2 base | `flux2-live-qualification` | ~278 | 6,110 | D `20261003-191432/flux-base/flux2-qualification.json`; E `r3r/flux-base/...` |
| 5 | FLUX.2 service | `flux2-service-qualification` | ~112 | 6,098 | D `20261003-191432/flux-service/flux2-service-concurrency.json`; E `r3r/flux-service/...` |
| 6 | FLUX.2 HTTP | `flux2-http-qualification` | ~137 | 6,098 | `20261006-122105/flux-http/flux2-http-qualification.json` (+ `output_directory`) |
| 7 | FLUX.2 images-edit | `images_edit_qualification` | ~472 | 6,098 | `20261006-122105/flux-images-edit/images-edit-capability.json` |
| 8 | Qwen 1536 base | `qwen21-live-qualification` | ~730 | 5,238 | `20261005-071500/qwen-base-1536x1024/qwen21-qualification.json` |
| 9 | Qwen service | `qwen21-service-qualification` | ~473 | 5,432 | `20261005-071500/qwen-service-1536x1024/qwen21-service-concurrency.json` |
| 10 | Qwen HTTP | `qwen21-http-qualification` | ~934 | 5,400 | `20261006-122105/qwen-http/qwen21-http-qualification.json` (+ `output_directory`) |
| 11 | Qwen images-edit | `images_edit_qualification` | ~1,580 | 5,620 | `20261006-122105/qwen-images-edit/images-edit-capability.json` |
| 11b | Qwen base images-edit (optional) | `images_edit_qualification` | not recorded | not recorded | `20261006-122105/qwen-base-images-edit/images-edit-capability.json` |
| 12 | Qwen 2048 base | `qwen21-live-qualification` | ~625 | 5,366 | `20261005-071500/qwen-base-2048/qwen21-qualification.json` |
| 13 | Qwen 2048 images-edit | `images_edit_capacity_one_qualification` | ~635 | 5,326 | `20261006-122105/qwen-2048-images-edit/images-edit-capability.json` |
| 14 | Embedding (Qwen3) | `embedding-live-smoke` | not recorded | not recorded | bound in no profile (evidence only) |

Total for 1-13: about 2 h 20 min of run plus about 1 h 05 min of cool-downs.

Rows 4 and 5 run under E (the R3-READY precedent) and are bound in D and E. Unverified assumption: D accepts a report qualified under E, because the service config digest does not visibly include the images-generations switch (E differs from D in that switch, the pipeline flag, the client mode and enhancement). If `doctor` or a D consumer rejects it with a config digest mismatch, rerun 4 and 5 under D (about 7 min plus cool-down) and rebind D only.

`not_run` (each a PM decision, none silently dropped):

| Scope | Reason |
|---|---|
| Gemini reference matrix and Gemini generation smoke | Section 6 (D1). |
| Row 11c (Qwen WP8-ID route), placement and WP8 whole-package digests | Need the multi-hour `scripts/wp8_editor_comparison.py` operator run with PM gates (`tests/CPU_GPU_TEST_PLAN.md`). |
| WP10 VLM (`scripts/wp10_vlm_live_requalification.py`) | Not in this inventory; run only if the PM lists it. |
| Correction-on e2e | D2. |
| Qwen-Image-2.1 T2I; H200 and Vast profiles; EmbeddingGemma2 | Other hardware or environment. |
| Embedding VRAM and combined residency | Unmeasured; section 7 samples the combined figure. |

## 3. Preconditions (blocking)

1. Section 1 done; the working tree is `r3-batch-20261011`.
2. Pin check (do not edit the pin). The profile pins WeeLLM `f9330d1edf9c`; confirm the installed runtime names it:

```powershell
Set-Location D:\Project_github\Enhance_Diffusion_model_pipeline
$env:PYTHONNOUSERSITE = "1"; $env:PYTHONDONTWRITEBYTECODE = "1"
$py = ".venv\Scripts\python.exe"
& $py -c "import image_correction; print(image_correction.__file__)"   # must be under this root's src
& $py -c "from image_correction.images_edit_served_evidence import served_runtime_identity as s; print(s())"   # must name f9330d1edf9c
```

   If it names another revision, stop: that is a PM decision, not a batch step.
3. At least 17.5 GB free RAM; `nvidia-smi` about 0 MiB and no compute apps.
4. Step runner: the proven R2 `step.ps1`, copied and re-pointed once. It runs one bounded command, samples VRAM and RSS, waits for 17.5 GB RAM and writes `runs\r3-gpu\<stamp>\logs\<name>.log` and `.samples`.

```powershell
$S = (Get-Date).ToUniversalTime().ToString("yyyyMMdd-HHmmss"); $out = "runs/r3-gpu/$S"
$Tools = "runs\r3-gpu\$S\tools"
New-Item -ItemType Directory -Force $Tools, ".tmp\r3-gpu\os-temp", "runs\r3-gpu\$S\logs" | Out-Null
(Get-Content runs\r2-final\20261003-191432\tools\step.ps1 -Raw).Replace('runs\r2-final\$Stamp', 'runs\r3-gpu\$Stamp').Replace('.tmp\final-gpu-a', '.tmp\r3-gpu') | Set-Content -Encoding utf8 "$Tools\step.ps1"
Select-String -Path "$Tools\step.ps1" -Pattern 'r2-final|final-gpu-a'   # expect no match
```

## 4. Profiles E (text-only) and B (reference arm), derived from the tracked INT example

Do not use the older ignored `r3-gen-8gb.local.yaml`; it predates INT. Each flip must match exactly once. `tests/unit/test_r3_gpu_runbook_profiles.py` extracts `$flipsE` and `$flipsB` from this block, applies them as the loop below does, and loads both results with `load_runtime_settings`; keep the array syntax (`@("old", "new")`, backtick-n, no comments inside the arrays) or the test fails.

```powershell
$cfgD = "configs/dev.yaml"; $cfgE = "configs/evaluation/r3-gen-8gb-e2e.local.yaml"; $cfgB = "configs/evaluation/r3-gen-8gb-e2e-reference.local.yaml"
$flipsE = @(
 @("      images_generations:`n        mode: disabled`n        geometry_multiple: 16`n",
   "      images_generations:`n        mode: qualification`n        geometry_multiple: 16`n"),
 @("generation_pipeline:`n  enabled: false`n", "generation_pipeline:`n  enabled: true`n"),
 @("        request:`n          mode: disabled`n          geometry_multiple: 16`n          guidance_mode: distilled`n",
   "        request:`n          mode: qualification`n          geometry_multiple: 16`n          guidance_mode: distilled`n"),
 @('    mode: "off"  # off | caller_supplied | vlm | caller_or_vlm (R-188, R-231); quote off',
   '    mode: vlm  # off | caller_supplied | vlm | caller_or_vlm (R-188, R-231)')
)
$flipsB = @(
 @("      reference_generation:`n        enabled: false`n        max_reference_images: 4`n        max_total_pixels: 67108864`n",
   "      reference_generation:`n        enabled: true`n        max_reference_images: 4`n        max_total_pixels: 67108864`n"),
 @("      request_deadline_seconds: 300.0`n      worker_startup_timeout_seconds: 180.0`n      gpu_ids: [0]`n      gpu_count: 1`n      max_gpu_workers: 1`n      max_cpu_workers: 1`n      worker_shutdown_seconds: 5.0`n      worker_kill_seconds: 5.0`n      worker_max_frame_bytes: 134217728`n",
   "      request_deadline_seconds: 300.0`n      worker_startup_timeout_seconds: 180.0`n      gpu_ids: [0]`n      gpu_count: 1`n      max_gpu_workers: 1`n      max_cpu_workers: 1`n      worker_shutdown_seconds: 5.0`n      worker_kill_seconds: 5.0`n      worker_max_frame_bytes: 268435456`n"),
 @("        reference_generation:`n          enabled: false`n          max_reference_images: 4`n          max_reference_bytes: 16777216`n",
   "        reference_generation:`n          enabled: true`n          max_reference_images: 4`n          max_reference_bytes: 16777216`n")
)
function Apply-Flips([string]$Text, $Flips) {
  foreach ($f in $Flips) { $n = ([regex]::Matches($Text, [regex]::Escape($f[0]))).Count; if ($n -ne 1) { throw "flip matched $n times: $($f[0].Substring(0,40))" }; $Text = $Text.Replace($f[0], $f[1]) }
  return $Text
}
$utf8 = New-Object Text.UTF8Encoding($false)
$tE = Apply-Flips ([IO.File]::ReadAllText("configs/evaluation/r3-gen-8gb.example.yaml")) $flipsE
[IO.File]::WriteAllText($cfgE, $tE, $utf8)
[IO.File]::WriteAllText($cfgB, (Apply-Flips $tE $flipsB), $utf8)
```

- **E** (text-only, always): the FLUX **listener** `images_generations.mode: qualification`, `generation_pipeline.enabled`, the FLUX **client** `request.mode: qualification`, enhancement `vlm`. The reference switches stay off: the committed listener has `worker_max_frame_bytes: 134217728`, below the 179,485,360 bytes a reference batch frame needs (body 67,108,864, batch 2; `minimum_reference_request_frame_bytes`), so enabling references there fails to load.
- **B** (reference arm) = E plus the listener `reference_generation.enabled`, the client `reference_generation.enabled`, and `worker_max_frame_bytes: 268435456` (the value the committed Qwen listener uses for the same computation, example profile comment "R2 P4a"; the minimum above is exceeded). Both reference switches and the frame size move together or not at all.
- Cloud stays off, `claude.enabled: false`, `correction.mode: off` (D2), `retrieval.mode: "off"` in E. Because B differs from E, rows 4-5 qualified under E do not cover B's listener; the D-acceptance assumption of section 2 narrows to the `images_generations` switch.

## 5. CPU preflight and requalification chain

CPU preflight (console only). Until the chain has rebound the stale bindings, `doctor` and the digest checks are expected to report them:

```powershell
$profiles = $cfgD, $cfgE
& $py -m image_correction doctor --project-root . --config $cfgE
& $py scripts\verify_evidence_bindings.py --project-root . @profiles
& $py scripts\check_evidence_composition.py --project-root . @profiles
& $py -m image_correction.gemini_reference_smoke --host-check   # sole argument, zero cost
```

Helpers (paste once, same session). `Step` stops the chain at the first failure; nothing is retried:

```powershell
function Step([string]$Name, [int]$Timeout, [string]$ArgLine, [int]$Pre, [string]$Evidence) {
  & powershell -NoProfile -File "$Tools\step.ps1" -Stamp $S -Name $Name -TimeoutSeconds $Timeout -ArgLine $ArgLine -PreSleepSeconds $Pre | Out-Null
  $code = $LASTEXITCODE
  if ($code -ne 0 -or -not (Test-Path $Evidence)) { throw "FAILED $Name (exit $code, evidence $Evidence)" }
}
function Rebind([string]$New, [string]$OldD, [string]$OldE = $OldD) {
  if ($OldD -eq $OldE) { $groups = ,@($OldD, @("$cfgD=1", "$cfgE=1")) } else { $groups = @(@($OldD, @("$cfgD=1")), @($OldE, @("$cfgE=1"))) }
  foreach ($g in $groups) {
    $a = @("scripts\r3_e2e\rebind_evidence.py", "--project-root", ".", "--old", $g[0], "--new", $New)
    foreach ($t in $g[1]) { $a += @("--target", $t) }
    & $py @a; if ($LASTEXITCODE -ne 0) { throw "rebind refused for $New" }
  }
}
function Redirect([string]$OldDir, [string]$NewDir) {
  & $py scripts\r3_e2e\rebind_evidence.py --project-root . --output-dir $OldDir $NewDir --target "$cfgD=1" --target "$cfgE=1"
  if ($LASTEXITCODE -ne 0) { throw "redirect refused for $NewDir" }
}
$s3 = "runs/r2-final/20261003-191432"; $s5 = "runs/r2-final/20261005-071500"; $s6 = "runs/r2-final/20261006-122105"; $r3r = "runs/r3-ready-8gb"
$src = "runs/e2e-white-mug-20260923/source.png"
```

`scripts/r3_e2e/rebind_evidence.py` (tracked, tested; replaces R2's `rebind.py`/`setdir.py`, which hardcode `configs/dev.yaml`) rewrites each `*_evidence_path` and the digest line below it in every named profile, all or nothing, and refuses any count other than the expected one.

Rows 1, 2, 4, 5, 14 are spelled out (arguments from the R2 final logs and `tasks/R3_READY_8GB_TASK.md`). For rows 3 and 6-13 take the `ArgLine` of the same-numbered `Step` in `runs/r2-final/20261005-071500/tools/chain.ps1` verbatim (sources, seeds, strengths and the `$ref0`/`$ref1` variables are defined at its top; copy them too), substituting only `$out`; timeout/pre-sleep: row 3 2400/0, 6 2400/300, 7 3000/300, 8 4200/300, 9 3000/300, 10 4200/300, 11 5400/300, 11b 4200/300, 12 3600/300, 13 3600/300.

```powershell
# 1 SDXL base
Step "01-sdxl-base-manifest" 600 "-m|image_correction|editor-live-smoke-manifest|--project-root|.|--config|$cfgD|--service-id|sdxl-editor|--source-image|$src|--manifest|$out/sdxl-base-request-manifest.json" 0 "$out/sdxl-base-request-manifest.json"
Step "01-sdxl-base" 1200 "-m|image_correction|editor-live-smoke|--project-root|.|--config|$cfgD|--request-manifest|$out/sdxl-base-request-manifest.json|--output-dir|$out/sdxl-base|--confirm-live" 300 "$out/sdxl-base/sdxl-editor-qualification.json"
Rebind "$out/sdxl-base/sdxl-editor-qualification.json" "$s3/sdxl-base/sdxl-editor-qualification.json"
# 2 SDXL service
Step "02-sdxl-service" 900 "-m|image_correction|sdxl-service-qualification|--project-root|.|--config|$cfgD|--route-id|sdxl|--base-report|$out/sdxl-base/sdxl-editor-qualification.json|--output-dir|$out/sdxl-service|--confirm-live" 300 "$out/sdxl-service/sdxl-editor-service-concurrency.json"
Rebind "$out/sdxl-service/sdxl-editor-service-concurrency.json" "$s3/sdxl-service/sdxl-editor-service-concurrency.json"
# 3 SDXL images-edit: chain.ps1 row 3 -> Rebind "$out/sdxl-images-edit/images-edit-capability.json" "$s6/sdxl-images-edit/images-edit-capability.json"
# 4 FLUX base, under E (R3-READY source and prompt)
Step "04-flux-base" 1500 "-m|image_correction|flux2-live-qualification|--project-root|.|--config|$cfgE|--route-id|flux2-klein|--source-image|runs/r2-wp5-flux-base-v2/source.png|--prompt|Replace the masked region with a plain blue ceramic cup.|--output-dir|$out/flux-base|--confirm-live" 300 "$out/flux-base/flux2-qualification.json"
Rebind "$out/flux-base/flux2-qualification.json" "$s3/flux-base/flux2-qualification.json" "$r3r/flux-base/flux2-qualification.json"
# 5 FLUX service, under E, consumes the rebound base report
Step "05-flux-service" 900 "-m|image_correction|flux2-service-qualification|--project-root|.|--config|$cfgE|--route-id|flux2-klein|--base-report|$out/flux-base/flux2-qualification.json|--output-dir|$out/flux-service|--confirm-live" 300 "$out/flux-service/flux2-service-concurrency.json"
Rebind "$out/flux-service/flux2-service-concurrency.json" "$s3/flux-service/flux2-service-concurrency.json" "$r3r/flux-service/flux2-service-concurrency.json"
# 6 FLUX HTTP: Redirect first, chain.ps1 row 6, then Rebind
Redirect "$s6/flux-http" "$out/flux-http"
#   Rebind "$out/flux-http/flux2-http-qualification.json" "$s6/flux-http/flux2-http-qualification.json"
# 7 chain.ps1 row 7 -> "$s6/flux-images-edit/images-edit-capability.json"
# 8-9, 12 Qwen base/service: "$s5/qwen-base-1536x1024/qwen21-qualification.json", "$s5/qwen-service-1536x1024/qwen21-service-concurrency.json", "$s5/qwen-base-2048/qwen21-qualification.json"
# 10 Redirect "$s6/qwen-http" "$out/qwen-http", chain.ps1 row 10, Rebind "$out/qwen-http/qwen21-http-qualification.json" "$s6/qwen-http/qwen21-http-qualification.json"
# 11, 11b, 13: "$s6/qwen-images-edit/...", "$s6/qwen-base-images-edit/...", "$s6/qwen-2048-images-edit/..." (images-edit-capability.json)
# 14 Embedding: evidence only, no profile binds it, so no Rebind (timeout is a preparer choice; no wall time was recorded)
Step "14-embedding" 1800 "-m|image_correction|embedding-live-smoke|--project-root|.|--config|$cfgD|--output-dir|$out/embedding|--confirm-live" 300 "$out/embedding/embedding-live-smoke-v3.json"
```

For rows 3 and 6-13 the pattern is `Step "NN-name" <timeout> "<ArgLine>" <pre> "$out/<dir>/<report>"` then `Rebind "$out/<dir>/<report>" "<old path of the table>"`, where `<dir>` is the last-but-one segment of the old path. Order: 1, 2, 3 (SDXL); 4, 5, 6, 7 (FLUX); 8, 9, 10, 11 (+11b); 12, 13; 14. After each family `nvidia-smi` must show 0 MiB and no compute apps. The step logs carry the VRAM and RSS peaks for the inventory.

Verify afterwards (expect no `MISMATCH`, `MISSING`, `UNBOUND`):

```powershell
& $py scripts\verify_evidence_bindings.py --project-root . @profiles
& $py scripts\check_evidence_composition.py --project-root . @profiles
& $py -m image_correction doctor --project-root . --config $cfgD
& $py -m image_correction doctor --project-root . --config $cfgE
```

Evidence: `runs/r3-gpu/<stamp>/<step>/*.json` and `logs/`. A failed step is reported as failed, never retried silently.

## 6. Gemini (decision 252: at most 5 successful image calls)

Verified from source, `docs/editors.md` and the read-only canonical ledger `.tmp/gemini-call-ledger.sqlite3` (no secrets opened):

- `gemini_reference_smoke` is 5 sequential calls plus 1 reserve; `--max-calls` caps `reference_evidence` **reservations**, and a failed call still counts, so a cap of 5 can stop before 5 successes.
- The six-call allocation is not renewable without a new budget decision (`docs/editors.md`: "the six-call allocation is not renewable by itself"); the ledger already shows 3 `reference_evidence` calls completed.
- The generation ledger likewise counts every reservation, failures included, and reserved-but-unsent slots stay counted (fail closed). `max_calls_total: 5` therefore does not guarantee 5 successes.

D1 (decision 257): run the Gemini generation smoke below, at most 5 successful image calls; `gemini-reference` is `not_run: needs a new user budget decision and an allocation path the code does not offer`.

- The reference requalification cannot start with the current code, so five more calls would not help: the matrix refuses to run unless the reference role is fresh (`gemini_reference_smoke.py:793-794`, `ledger_used_before == 0`), the canonical ledger already holds 3 completed `reference_evidence` calls against the hard cap of 6 (`GEMINI_REFERENCE_EVIDENCE_CALL_LIMIT`, `gemini_call_ledger.py:40`), and first provisioning refuses a spent role and the existing namespace `.tmp/gemini-reference-evidence-v2/`. Status: `not_run: needs a new user budget decision and an allocation path the code does not offer`.
- Generation smoke (approved, decision 257): copy E to an ignored profile and apply `configs/overlays/gemini-generator.example.yaml` by hand: `policy.allow_cloud: true`, the registered `gemini` generator with `max_calls_per_job: 4`, `max_calls_total: 5`, a fresh `call_ledger_path`. The overlay sets `generation_pipeline.enabled: false`; the derived profile must set it **true**. The credential is a project-local file under `.secrets/` loaded by project Python; do not open it. Run `run_generation_e2e.py` with `configs/evaluation/r3-e2e-gemini-smoke-plan.example.json` (one case, one image). The driver refuses a plan whose worst case exceeds `gemini_success_budget`, counts successes by provider response id and aborts on overspend. The PM records the successful calls in `tasks/STATUS.md`.

## 7. 8 GB end-to-end generation

Residency on the 8,151 MiB board: the FLUX listener peaked at 6,110 MiB (R2 WP5) and managed Qwen3.5-2B samples about 2,328 MiB (`docs/dev-8gb.md`); together they exceed the card, so they must never co-reside. They are compatible only through `gpu_sharing.mode: host_lease` (`./.tmp/gpu-leases`) plus `resource_residency: unload_when_idle`, which serialise heavy stages and free each model when its queue drains. That the VLM has released its VRAM before the listener loads, across two processes, is **unverified**; the sampler below measures the combined peak for the first time. Embedding VRAM: `not_run` (unmeasured); the embedding model loads on the first retrieval request and unloads when the queue drains.

Arms (the default plan's five prompts are text-only, so references are exercised only by arm B):

- **Arm A, text-only (always):** profile E, plan `configs/evaluation/r3-e2e-generation-plan.example.json` (e2e-001/006/022/027/033).
- **Arm B, reference prompts:** plan `configs/evaluation/r3-e2e-generation-reference-plan.example.json` (e2e-041 Basenji, 042 hoopoe, 044 Nyckelharpa, registered prompts). It needs an approved, activated knowledge index; without one, jobs are capped `retrieval_unavailable` and generate text-only, so arm B is `not_run: no approved index` and the reference switches stay unexercised. The canonical `data/knowledge/` has no store or index yet; `data/private/r3-e2e/knowledge-import/` holds 285 records and 39 assets. Import, **review and approval by a curator** (an agent never approves), index build and activation go through the knowledge API (`POST /imports/validate`, `POST /imports`, `GET /reviews`, `POST /reviews/{id}/decisions`, `POST /index/builds`, `POST /index/builds/{id}/activate` with `If-Match`) or the curator SPA. Profile B is `$cfgB` from section 4 (E plus both reference switches and `worker_max_frame_bytes: 268435456`) with additionally `knowledge.auto_bundle.enabled: true`, a `generation_retrieval` principal whose `api_key_file` is a direct child of `.secrets/` (do not open it), `generation_pipeline.retrieval.mode: auto`, `keyword_source: original` and the `retrieval.knowledge` client block (fields as in `tests/unit/test_generation_retrieval.py:113`, `base_url` `http://127.0.0.1:8092`, byte limits sized to the approved assets); `doctor` validates it. Start `knowledge-serve` (8092) and `embedding-serve` (8093) with `--project-root . --config <profile B>` the same way as the listener below.

The driver runs the pipeline in-process and its FLUX generator only connects to `http://127.0.0.1:8101/v1`; it does **not** start or stop that listener. The managed Qwen3.5-2B VLM is owned in-process by the driver's runtime and closed by it. Start the listener with the exact R3-READY command, health-check it, and stop only the PIDs started here (never kill by name):

```powershell
$run = "runs/r3-e2e-batch/$S"; New-Item -ItemType Directory -Force $run | Out-Null
$base = (nvidia-smi --query-gpu=memory.used --format=csv,noheader,nounits | Select-Object -First 1).Trim()   # expect ~0
$smp = Start-Process -FilePath nvidia-smi -ArgumentList '--query-gpu=timestamp,memory.used','--format=csv,noheader,nounits','-l','5' -RedirectStandardOutput "$run\vram.csv" -PassThru -WindowStyle Hidden
$svc = Start-Process -FilePath $py -ArgumentList '-B','-m','image_correction','editor-serve','--project-root','.','--config',$cfgE,'--service-id','flux2-klein-editor' -RedirectStandardOutput "$run\flux-serve.out.log" -RedirectStandardError "$run\flux-serve.err.log" -PassThru -WindowStyle Hidden
$ok = $false; foreach ($i in 1..60) { Start-Sleep -Seconds 3; try { Invoke-RestMethod http://127.0.0.1:8101/health -TimeoutSec 5 | Out-Null; $ok = $true; break } catch {} }
if (-not $ok) { taskkill /PID $svc.Id /T /F; taskkill /PID $smp.Id /F; throw "FLUX listener not healthy (see $run\flux-serve.err.log)" }
Invoke-RestMethod http://127.0.0.1:8101/v1/service-info | ConvertTo-Json -Depth 6   # keep as evidence
& $py scripts\r3_e2e\run_generation_e2e.py --project-root . --config $cfgE --plan configs/evaluation/r3-e2e-generation-plan.example.json --confirm-live
$driverExit = $LASTEXITCODE
taskkill /PID $svc.Id /T /F; taskkill /PID $smp.Id /F      # also after a failed run; add the arm B services
```

Release checks (always): `Get-NetTCPConnection -LocalPort 8101,8092,8093 -ErrorAction SilentlyContinue` must be empty; `nvidia-smi --query-gpu=memory.used --format=csv,noheader,nounits` must return to `$base`; `nvidia-smi --query-compute-apps=pid,process_name,used_memory --format=csv,noheader` must list no row. A reading that does not return is a lifecycle defect to report, not to clear by restarting. The maximum of `vram.csv` is the measured combined residency. Delete the batch temp trees under `.tmp/` after the evidence is copied.

Plan facts: 5 prompts, `n: 2`, 60 s between jobs, 3,600 s per job and 14,400 s per run (edit a copy of the plan; the driver does not retry). Evidence: `runs/r3-e2e-8gb/<run_id>/` (`environment.json`, `plan.json`, `run-summary.json`, per case `job.json`, `terminal.json`, `timing.json`, `calls.json`, `candidates/`, `deliverable.*`). Enhancement stage (decision 250b): `timing.json` holds `vlm_load_seconds`, `gpu_lease_wait_seconds`, `rewrite_call_seconds`, `local_total_seconds`; give them to the user for the deadline choice.

**Arm C, correction-on over HTTP (D2; `not_run` until run live).** Profile C is E derived from `configs/evaluation/r3-gen-8gb-correction.example.yaml` (the same text as the INT example except `generation_pipeline.correction.mode: after_generation` and `provider_profile_id: flux2-klein-images-edit`), so the four `$flipsE` flips apply to it unchanged (`tests/unit/test_r3_gpu_runbook_profiles.py` loads the result): `$cfgC = "configs/evaluation/r3-gen-8gb-e2e-correction.local.yaml"`, `[IO.File]::WriteAllText($cfgC, (Apply-Flips ([IO.File]::ReadAllText("configs/evaluation/r3-gen-8gb-correction.example.yaml")) $flipsE), $utf8)`; run `doctor` on it. `correction-serve` loads the whole profile in one process, hosting the generation and correction jobs on one loopback listener (127.0.0.1:8070, development actor, no key, as `configs/evaluation/r3-gen-8gb-correction-client.example.yaml` expects); the FLUX listener of the profile still runs as above on 8101 and the driver does not start it. Correction needs the `correction.providers` entries the example already carries (SAM 3 and the managed VLM are loaded by that process on demand, under the host GPU lease, and unloaded when idle).

Order, one heavy model at a time (all steps are unverified assumptions until the sampler shows the peaks): start the sampler and the FLUX listener exactly as in the block above; start `correction-serve` (`& $py -B -m image_correction correction-serve --project-root . --config $cfgC`, `Start-Process -PassThru -WindowStyle Hidden`, logs under `$run`), poll `http://127.0.0.1:8070/health/live`, and keep `Invoke-RestMethod http://127.0.0.1:8070/v1/generation/service-info` (authenticated; add the key only if the profile sets one) as evidence; then

```powershell
& $py scripts\r3_e2e\run_generation_e2e.py --project-root . --config $cfgC --service-client configs/evaluation/r3-gen-8gb-correction-client.example.yaml --plan configs/evaluation/r3-e2e-generation-plan.example.json --run-id "c-$S" --confirm-live
```

then `taskkill /PID` the correction-serve, listener and sampler PIDs started here. The driver refuses a server whose runtime digest is not `$cfgC`'s (`server_profile_mismatch`) or whose correction route differs (`server_correction_mismatch`), so a server started from another profile cannot produce arm C evidence. Per job the server sequence is: VLM enhancement (load, rewrite, unload) -> FLUX generation -> SAM 3 + VLM planning and verification -> FLUX images-edit -> VLM verification of the result; every stage takes the lease, so two heavy models never co-reside by design. The evidence adds `environment.json.generation_service` (mode, endpoint, server-reported service identity, both digests, client-config hash, correction route) and, per case, `deliverable.<ext>` (the corrected image when the job passed correction), `terminal.json.deliverable_kind/deliverable_sha256/raw_candidate_sha256`, the stored `correction` and `deliverable` documents and the enhancement timings in `timing.json`; the Claude ledger is the server's (the driver reports `not_configured`), so read the server ledger for paid calls. Release checks add port 8070.

Driver exit codes: **0** every case `completed`; **1** the run finished but some case did not end `completed` or was skipped (a finished run to read, not an error); **2** refused or failed setup (a JSON line names the reason); **3** unexpected runtime error: one stdout line `{"status": "error", "error_class": ...}` plus, when the run folder exists, a `run-summary.json` with `abort_code: unexpected_error` and `incomplete`. Treat 3 as a defect to report. No code says the quality is accepted (`quality.judged: false`); the user judges against the pre-registered criteria.

Notes: record the sha256 of the registered prompt file `.tmp/pm-input/r3-e2e/E2E_PROMPTS.json` (`470faa905aee3439e17acc24e26e26c85f53b67da5755afa6e270329e5f5eb6d`) with the run. `ClaudeCallLedger` has no `close`; its sqlite connections are per call, so nothing stays open (note only).

## 8. After the batch

Rerun the digest checks of section 5 on D and E; record results in `tasks/STATUS.md` through the `main` worktree (section 1); commit the rebound `configs/dev.yaml` on `r3-batch-20261011`; with the user present push once and read the Ubuntu CI result (decision 159). Open follow-ups: the live arm C run (D2); the Gemini approval (D1); combined VLM plus FLUX residency if the sampler shows the lease did not free the VLM.
