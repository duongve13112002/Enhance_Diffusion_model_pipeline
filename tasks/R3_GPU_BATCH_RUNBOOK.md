# R3 final 8 GB GPU batch runbook

Prepared 2026-10-11 (R3-GPU-PREP); updated 2026-10-13 by `sonnet-runbook` for batch head `f13a2ad3` and decisions 293-307 (R3-RUNBOOK-UPDATE, docs only). Owner of execution: the PM. Nothing here was run by the preparer (no GPU, no live call, no credential opened) except two read-only CPU probes, named where used; every `not_run` below says why. Decisions: 175 (GPU runs while the user is away, one heavy model at a time), 250b (measure the enhancement stage), 252 (Gemini at most 5 successful image calls), 280 (the dev GPU runs FLUX.2 only), 297b (this FLUX-only round).

All commands are PowerShell 5.1 from the canonical root `D:\Project_github\Enhance_Diffusion_model_pipeline`. Only the final push and the CI run need the user present.

## 0. PM decisions pending user review

Answered and removed: Gemini budget (257, section 6), arm C (ran in round 3), Git layout (batch branch exists, 260), cloud for the round (293-296: Haiku planner escalation is default, section 4).

| # | Open item | Conservative choice taken here | Needs |
|---|---|---|---|
| P1 | **Edit prompt set, PENDING USER APPROVAL.** The draft `.tmp/pm-state/edit-prompt-set-proposal.md` (10 relative-count cases, 3 to 6 starting objects) is not registered. It has no prompt with 6 or more edits, which step 5a-c needs. | No edit-flow run starts (steps 5a-c and 5a-d edit arm) before the user registers a set and its real source SHA-256 values replace the zeros in `configs/evaluation/r3-e2e-edit-plan.example.json` (the driver refuses zero digests). Generation-flow steps are unaffected. | User approves or edits the set; adds one or two prompts with 6+ edits. |
| P2 | **Count-verifier qualification has no runner and no pre-registered set** in the repo (`tasks/archive/closed-20261231/R3_COUNT_FIX_TASK.md:157`; no script names it). | Step 5a-a stays `not_run` until the PM supplies both; `count_verification.use` stays `qualify_only` and method B reads `undetermined`. | PM builds or registers the set and runner before the round. |
| P3 | The tracked dev order is `[flux2-klein-images-edit]` (`configs/dev.yaml:2166`), not the decision-302a chain `[flux2-klein-global-images-edit, flux2-klein-images-edit]`. | Step 7b qualifies the global route; the order change is a separate PM change after it passes. | PM, after 7b. |
| P4 | SDXL rows 1-3 are not in the round (297b is FLUX-only; decision 280 reads "every other GPU step"; round 3 left them stale). | Not run; the rows stay stale on this host. | PM confirms. |
| P5 | Profile G3 (Gemini smoke) is a copy of the pre-rebind E: stale evidence lines and a stale header comment (section 6). | Re-derive or edit it after the chain, then `doctor`. | PM. |
| P6 | Step 7b open points: whether `rebind_evidence.py` accepts the global route's placeholder path; whether `flux_global_edit` must be qualified per profile (D, E, B) or E's report serves B and C; the hand edits of the listener mode (section 5). | Qualify D and E; use B and C only if their composition check accepts E's report (round-3 pattern). | PM, with the R3-MASKFREE-ROUTES author. |

## 1. Git layout

The batch runs on `r3-batch-20261011` (head `f13a2ad3`; confirmed an ancestor of INT `619924fb` on 2026-10-13); the `main` worktree for STATUS and docs commits is `.tmp\worktrees\main-docs`. Nothing is pushed until the single R3 push with the user present (decisions 166, 260), after the Ubuntu CI is green.

```powershell
Set-Location D:\Project_github\Enhance_Diffusion_model_pipeline
git status --short                                    # no tracked changes allowed
git branch --show-current                             # r3-batch-20261011
git worktree list | Select-String 'main-docs'         # present
```

- The rebound `configs/dev.yaml` is tracked: commit it on `r3-batch-20261011`, never on `main`. The E, B, C and G3 profiles are ignored locals.

## 2. Requalification inventory

Decision 280, 297b: the dev GPU runs **FLUX.2 only**. Rows 4-7b run; rows 1-3 and 8-14 do not (below). Every report carries an `implementation_sha256` of its qualifier's import closure, so all of them are stale after today's merges. Probe at head `f13a2ad3` (`check_evidence_composition.py`, CPU, read-only): D and E each report 10 failures, the four listeners (sdxl, flux2-klein, qwen-image, qwen-image-2048) and six routes (sdxl, flux, flux global, three Qwen); `verify_evidence_bindings.py` reports `failures 0` (bindings are consistent, bytes are stale).

Stale families (lists in the task files): R3-METHOD-METRICS (17 hash-scoped files incl. `count_source.py`; `flux2_private_http`, `gemini_reference_smoke`, `images_edit_served_evidence` micro-batch, capacity-one and global-edit, `qwen21_qualification` HTTP; all 12 tracked profile digests re-pinned), [R3_EDIT_BATCHING_TASK](R3_EDIT_BATCHING_TASK.md) (`edit_batching.py`, `config.py`, `correction_pipeline.py`, `candidate_coordinator.py`, `support_assembly.py`, `audit_plan.py`, `observation_audit.py`, `reference_*`; edit-batch digests v2), [R3_COUNT_READING_TASK](archive/closed-20261231/R3_COUNT_READING_TASK.md) (`count_claims.py`, `count_numerals.py`; five WP9 scope lists incl. `scripts/wp9_gemini_diagnostic.py`; earlier count verdicts), [R3_COUNT_SAME_TARGET_TASK](archive/closed-20261231/R3_COUNT_SAME_TARGET_TASK.md) (new required key `same_instance_min_overlap`; 9 profile digests), R3-MASKFREE-ROUTES (listener global admission in `editor_service.py`: service and HTTP scopes of every backend), plus the earlier ADD-OPTIONS, HAIKU-ESCALATION, HAIKU-USD-BUDGET and TOKEN-CONFIG (context 28672) merges. WP9 manifests are refrozen in this round by the PM.

Round 3 (`runs/r3-gpu/20261012-132720`, stamp `s3`; base `20261011-025305`, stamp `s1`) set the pattern: D and E (C shares E) are qualified separately, and B has its own service, HTTP and images-edit reports because it differs from E in `worker_max_frame_bytes` and `reference_generation`. Each profile binds its **own** evidence today; the rebind targets below are those exact paths (probe: grep of `*_evidence_path` in D, E, B, C, 2026-10-13). Free RAM at least 17.5 GB before FLUX; GPU below 60 C (wait up to 300 s) before every heavy run.

| # | Scope | Qualifier (module, run with `-m`) | Wall s (round 3) | Peak VRAM MiB | Bound today (`r3g` = `runs/r3-gpu`) |
|---|---|---|---|---|---|
| 4 | FLUX.2 base | `image_correction flux2-live-qualification` | ~278 (R2) | 6,110 | D `r3g/s1/flux-base-d/flux2-qualification.json`; E, B, C `r3g/s1/flux-base/...` |
| 5 | FLUX.2 service | `image_correction flux2-service-qualification` | 112-148 | 6,110 | D `s3/flux-service-d/flux2-service-concurrency.json`; E, C `s3/flux-service/...`; B `s3/flux-service-b/...` |
| 6 | FLUX.2 HTTP | `image_correction flux2-http-qualification` | 137-171 | 6,098 | D `s3/flux-http/flux2-http-qualification.json`; E, C `s3/flux-http-e/...`; B `s3/flux-http-b/...` (each plus its `output_directory`) |
| 7 | FLUX.2 images-edit | `image_correction.images_edit_qualification` | 522-598 | 6,098-6,110 | D `s3/flux-images-edit/images-edit-capability.json`; E, C `s3/flux-images-edit-e/...`; B `s3/flux-images-edit-b/...` |
| 7b | FLUX.2 **global** images-edit (new, decision 300) | `image_correction.flux2_global_edit_qualification` | not measured | not measured | D, E, B, C `r3g/pending/flux-global-images-edit/images-edit-capability.json` (placeholder, zero digest) |
| 14 | Embedding (Qwen3) | `image_correction embedding-live-smoke` | not recorded | not recorded | bound in no profile; run only if the PM lists it (evidence only) |

Run: base under D and E, then service, HTTP and images-edit under D, E and B, then 7b. Round-3 times give about 50 min of run (rows 4-7: 2 x 278 + 372 + 445 + 1,645 s) plus about 55 min of cool-downs; 7b is unmeasured.

`not_run` (each a PM decision, none silently dropped):

| Scope | Reason |
|---|---|
| Rows 8-13 (Qwen-Image base, service, HTTP, images-edit incl. 11b, 2048) | Decision 280: no Qwen-Image step on the dev machine; they run on Vast and stay stale here. |
| Rows 1-3 (SDXL base, service, images-edit) | Not in the FLUX-only round (P4). |
| Gemini reference matrix | Section 6 (decision 257). |
| Row 11c (Qwen WP8-ID), placement and WP8 whole-package digests | Multi-hour `scripts/wp8_editor_comparison.py` operator run with PM gates (`tests/CPU_GPU_TEST_PLAN.md`). |
| WP10 VLM (`scripts/wp10_vlm_live_requalification.py`) | Not in this inventory; run only if the PM lists it. |
| Count-verifier qualification, edit-flow steps | P2, P1 (section 5a). |
| Qwen-Image-2.1 T2I; H200 and Vast profiles; EmbeddingGemma2 | Other hardware or environment. |
| Embedding VRAM and combined residency | Section 7 samples the combined figure. |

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
4. Step runner: the round-3 `step.ps1` (adds a temperature sample and a 90 C abort), copied and re-pointed once. It runs one bounded command, samples VRAM, RSS and temperature, waits for 17.5 GB RAM and writes `runs\r3-gpu\<stamp>\logs\<name>.log` and `.samples`.

```powershell
$S = (Get-Date).ToUniversalTime().ToString("yyyyMMdd-HHmmss"); $out = "runs/r3-gpu/$S"
$Tools = "runs\r3-gpu\$S\tools"
New-Item -ItemType Directory -Force $Tools, ".tmp\r3-gpu4\os-temp", "runs\r3-gpu\$S\logs" | Out-Null
(Get-Content runs\r3-gpu\20261012-132720\tools\step.ps1 -Raw).Replace('r3-gpu3', 'r3-gpu4') | Set-Content -Encoding utf8 "$Tools\step.ps1"
Select-String -Path "$Tools\step.ps1" -Pattern 'r3-gpu3|r2-final'   # expect no match
```

## 4. Profiles E (text-only) and B (reference arm), derived from the tracked INT example

The E, B and C locals were regenerated on 2026-10-13 from the current examples (`.tmp/local-profiles/report.md`; originals in `.tmp/local-profiles/backup/` until the PM accepts) and carry per-profile FLUX evidence, B's retrieval block and the measured generator batch. **Do not run the derivation block below over them**: it rewrites each file from the example and drops those lines, so it refuses to overwrite. The block stays as the tested, reproducible definition. Do not use the older ignored `r3-gen-8gb.local.yaml`; it predates INT. Each flip must match exactly once. `tests/unit/test_r3_gpu_runbook_profiles.py` extracts `$flipsE` and `$flipsB` from this block, applies them as the loop below does, and loads both results with `load_runtime_settings`; keep the array syntax (`@("old", "new")`, backtick-n, no comments inside the arrays) or the test fails.

```powershell
$cfgD = "configs/dev.yaml"; $cfgE = "configs/evaluation/r3-gen-8gb-e2e.local.yaml"; $cfgB = "configs/evaluation/r3-gen-8gb-e2e-reference.local.yaml"
$flipsE = @(
 @("      images_generations:`n        mode: disabled`n        geometry_multiple: 16`n",
   "      images_generations:`n        mode: qualification`n        geometry_multiple: 16`n"),
 @("  enabled: false`n  host_class: local`n", "  enabled: true`n  host_class: local`n"),
 @("        request:`n          mode: disabled`n          geometry_multiple: 16`n",
   "        request:`n          mode: qualification`n          geometry_multiple: 16`n"),
 @('    mode: "off"  # off | caller_supplied | vlm | caller_or_vlm (R-188, R-231); quote off',
   '    mode: vlm  # off | caller_supplied | vlm | caller_or_vlm (R-188, R-231)'),
 @("  sam_concept: local_vlm`n", "  sam_concept: local_vlm`n  generation_verifier: local_vlm`n  identity_judge: local_vlm`n  prompt_enhancement: local_vlm`n  concept_select: local_vlm`n  reference_verifier: local_vlm`n")
)
$flipsB = @(
 @("      reference_generation:`n        enabled: false`n        max_reference_images: 4`n        max_total_pixels: 67108864`n",
   "      reference_generation:`n        enabled: true`n        max_reference_images: 4`n        max_total_pixels: 67108864`n"),
 @("      request_deadline_seconds: 300.0`n      worker_startup_timeout_seconds: 180.0`n      worker_memory_poll_seconds: 0.2`n      worker_shutdown_seconds: 5.0`n      worker_kill_seconds: 5.0`n      worker_max_frame_bytes: 134217728`n",
   "      request_deadline_seconds: 300.0`n      worker_startup_timeout_seconds: 180.0`n      worker_memory_poll_seconds: 0.2`n      worker_shutdown_seconds: 5.0`n      worker_kill_seconds: 5.0`n      worker_max_frame_bytes: 268435456`n"),
 @("        reference_generation:`n          enabled: false`n          max_reference_images: 4`n          max_reference_bytes: 16777216`n",
   "        reference_generation:`n          enabled: true`n          max_reference_images: 4`n          max_reference_bytes: 16777216`n")
)
function Apply-Flips([string]$Text, $Flips) {
  foreach ($f in $Flips) { $n = ([regex]::Matches($Text, [regex]::Escape($f[0]))).Count; if ($n -ne 1) { throw "flip matched $n times: $($f[0].Substring(0,40))" }; $Text = $Text.Replace($f[0], $f[1]) }
  return $Text
}
foreach ($p in $cfgE, $cfgB) { if (Test-Path $p) { throw "$p exists and carries rebound evidence; move it aside deliberately" } }
$utf8 = New-Object Text.UTF8Encoding($false)
$tE = Apply-Flips ([IO.File]::ReadAllText("configs/evaluation/r3-gen-8gb.example.yaml")) $flipsE
[IO.File]::WriteAllText($cfgE, $tE, $utf8)
[IO.File]::WriteAllText($cfgB, (Apply-Flips $tE $flipsB), $utf8)
```

- **E** (text-only, always): the FLUX **listener** `images_generations.mode: qualification`, `generation_pipeline.enabled`, the FLUX **client** `request.mode: qualification`, enhancement `vlm`. The reference switches stay off: the committed listener has `worker_max_frame_bytes: 134217728`, below the 179,485,360 bytes a reference batch frame needs (body 67,108,864, batch 2; `minimum_reference_request_frame_bytes`), so enabling references there fails to load.
- **B** (reference arm) = E plus the listener `reference_generation.enabled`, the client `reference_generation.enabled`, and `worker_max_frame_bytes: 268435456` (the value the committed Qwen listener uses for the same computation, example profile comment "R2 P4a"; the minimum above is exceeded). Both reference switches and the frame size move together or not at all.
- **Cloud (decisions 293-296, 299b, 301b):** E, B and C inherit `policy.allow_cloud: true`, `claude.enabled: true` and the Haiku 5.5 **planner** escalation: per-request trigger, one strict repair, verification, audit and enhancement roles off, `max_calls_per_job: 3`, `max_calls_per_day: 15` (the 8 GB share of 25 per API key; the H200 carries 10), `max_output_tokens: 8192`, and the USD guard (`claude.escalation.budget.usd`, even daily pacing) with `monthly_credit_usd` `'2026-10': 100.0` (one pot for dev and Vast, every request priced). From 2026-11-01 escalation is refused until a November credit row exists. The credential is a project-local file under `.secrets/` (do not open). Haiku calls therefore happen by default: read the ledger (`runs/claude-provider/call-ledger.sqlite3`) after each run and record the USD figures in `run-summary.json` `claude`. Gemini stays off (`gemini` is only in G3, section 6).
- **Other switches:** `generation_pipeline.correction.mode: "off"` in E and B, `after_generation` in C; `generation_pipeline.retrieval.mode`: `"off"` in E and C, `auto` in B; `count_verification` (R-256): route `vlm`, method B (`relative_count: {method: cross_check, source_counter: sam}`), both enforcement keys `qualified_route`, `use: qualify_only` until step 5a-a binds a passing report (`use: attest`); E, B and C are `.local.yaml` copies, so the old `correction.review` count keys must be replaced by this block before the round (load refuses them by name); `correction.support_preview.same_instance_min_overlap: 0.5` (provisional, step 5a-b); `correction.edit_batching` `mode: batched`, 5 edits per request per route, `pass_timeout_seconds: 270.0`; managed VLM `context_size: 28672`, `max_output_tokens: 8192`.
- D and B are qualified under their own profile and C shares E's reports (round-3 pattern, section 2); B differs from E in the listener frame size and the reference switches, so B cannot reuse E's service, HTTP or images-edit reports.

## 5. CPU preflight and requalification chain

CPU preflight (console only). Until the chain has rebound the stale bindings, `doctor` and the composition check are expected to report them (section 2 probe):

```powershell
$cfgC = "configs/evaluation/r3-gen-8gb-e2e-correction.local.yaml"; $profiles = $cfgD, $cfgE, $cfgB, $cfgC
foreach ($c in $cfgE, $cfgB, $cfgC) { & $py -m image_correction doctor --project-root . --config $c }
& $py scripts\verify_evidence_bindings.py --project-root . @profiles
& $py scripts\check_evidence_composition.py --project-root . @profiles
& $py -m image_correction.gemini_reference_smoke --host-check   # sole argument, zero cost
```

Helpers (paste once, same session; the round-3 `gb3c.ps1` is the proven shape). `Step` stops the chain at the first failure; nothing is retried:

```powershell
function Cool { $w = 0; $t = [int](((& nvidia-smi --query-gpu=temperature.gpu --format=csv,noheader,nounits) | Select-Object -First 1).Trim()); while ($t -ge 60 -and $w -lt 300) { Start-Sleep 10; $w += 10; $t = [int](((& nvidia-smi --query-gpu=temperature.gpu --format=csv,noheader,nounits) | Select-Object -First 1).Trim()) } }
function Clear-Gpu { foreach ($i in 1..30) { $u = [int](((& nvidia-smi --query-gpu=memory.used --format=csv,noheader,nounits) | Select-Object -First 1).Trim()); if ($u -le 5) { break }; Start-Sleep 10 } }
function Step([string]$Name, [int]$Timeout, [string]$ArgLine, [string]$Evidence) {
  Cool
  & powershell -NoProfile -File "$Tools\step.ps1" -Stamp $S -Name $Name -TimeoutSeconds $Timeout -ArgLine $ArgLine -PreSleepSeconds 0 | Out-Null
  $code = $LASTEXITCODE
  if ($code -ne 0 -or -not (Test-Path $Evidence)) { throw "FAILED $Name (exit $code, evidence $Evidence)" }
  Clear-Gpu
}
function RebindTo([string]$New, [string]$Old, [string[]]$Targets) {
  $a = @("scripts\r3_e2e\rebind_evidence.py", "--project-root", ".", "--old", $Old, "--new", $New)
  foreach ($t in $Targets) { $a += @("--target", "$t=1") }
  & $py @a; if ($LASTEXITCODE -ne 0) { throw "rebind refused for $New" }
}
function Redirect([string]$OldDir, [string]$NewDir, [string[]]$Targets) {
  $a = @("scripts\r3_e2e\rebind_evidence.py", "--project-root", ".", "--output-dir", $OldDir, $NewDir)
  foreach ($t in $Targets) { $a += @("--target", "$t=1") }
  & $py @a; if ($LASTEXITCODE -ne 0) { throw "redirect refused for $NewDir" }
}
$s1 = "runs/r3-gpu/20261011-025305"; $s3 = "runs/r3-gpu/20261012-132720"
$src = "runs/e2e-white-mug-20260923/source.png"; $srcSha = "61188190fad1f43a4ced71ea9bf4f8c7caa63ca916ee90edbfca5f783b171eb9"
$eLike = @($cfgE, $cfgC)
```

`scripts/r3_e2e/rebind_evidence.py` (tracked, tested) rewrites each `*_evidence_path` and the digest line below it in every named profile, all or nothing, and refuses any count other than the expected one (`PROFILE=1`). The old paths in the chain are the ones the profiles bind today (section 2 table); the helper refuses a path that occurs a different number of times. Group the targets by identical old path, as below.

```powershell
# 4 FLUX base: D under D; E (shared by B and C) under E. Source and prompt as in R3-READY.
Step "04d-flux-base-D" 1500 "-m|image_correction|flux2-live-qualification|--project-root|.|--config|$cfgD|--route-id|flux2-klein|--source-image|runs/r2-wp5-flux-base-v2/source.png|--prompt|Replace the masked region with a plain blue ceramic cup.|--output-dir|$out/flux-base-d|--confirm-live" "$out/flux-base-d/flux2-qualification.json"
RebindTo "$out/flux-base-d/flux2-qualification.json" "$s1/flux-base-d/flux2-qualification.json" @($cfgD)
Step "04-flux-base-E" 1500 "-m|image_correction|flux2-live-qualification|--project-root|.|--config|$cfgE|--route-id|flux2-klein|--source-image|runs/r2-wp5-flux-base-v2/source.png|--prompt|Replace the masked region with a plain blue ceramic cup.|--output-dir|$out/flux-base|--confirm-live" "$out/flux-base/flux2-qualification.json"
RebindTo "$out/flux-base/flux2-qualification.json" "$s1/flux-base/flux2-qualification.json" @($cfgE, $cfgB, $cfgC)
# 5 FLUX service: E (also C), D, B each under its own profile, each consuming its own base report
Step "05-flux-service-E" 900 "-m|image_correction|flux2-service-qualification|--project-root|.|--config|$cfgE|--route-id|flux2-klein|--base-report|$out/flux-base/flux2-qualification.json|--output-dir|$out/flux-service|--confirm-live" "$out/flux-service/flux2-service-concurrency.json"
RebindTo "$out/flux-service/flux2-service-concurrency.json" "$s3/flux-service/flux2-service-concurrency.json" $eLike
Step "05d-flux-service-D" 900 "-m|image_correction|flux2-service-qualification|--project-root|.|--config|$cfgD|--route-id|flux2-klein|--base-report|$out/flux-base-d/flux2-qualification.json|--output-dir|$out/flux-service-d|--confirm-live" "$out/flux-service-d/flux2-service-concurrency.json"
RebindTo "$out/flux-service-d/flux2-service-concurrency.json" "$s3/flux-service-d/flux2-service-concurrency.json" @($cfgD)
Step "05b-flux-service-B" 900 "-m|image_correction|flux2-service-qualification|--project-root|.|--config|$cfgB|--route-id|flux2-klein|--base-report|$out/flux-base/flux2-qualification.json|--output-dir|$out/flux-service-b|--confirm-live" "$out/flux-service-b/flux2-service-concurrency.json"
RebindTo "$out/flux-service-b/flux2-service-concurrency.json" "$s3/flux-service-b/flux2-service-concurrency.json" @($cfgB)
# 6 FLUX HTTP: Redirect the profile's output_directory first, then qualify, then Rebind
Redirect "$s3/flux-http" "$out/flux-http" @($cfgD)
Step "06-flux-http-D" 2400 "-m|image_correction|flux2-http-qualification|--project-root|.|--config|$cfgD|--route-id|flux2-klein|--prompt|Paint the mug cobalt blue.|--seed-a|11|--seed-b|12|--confirm-live" "$out/flux-http/flux2-http-qualification.json"
RebindTo "$out/flux-http/flux2-http-qualification.json" "$s3/flux-http/flux2-http-qualification.json" @($cfgD)
Redirect "$s3/flux-http-e" "$out/flux-http-e" $eLike
Step "06e-flux-http-E" 2400 "-m|image_correction|flux2-http-qualification|--project-root|.|--config|$cfgE|--route-id|flux2-klein|--prompt|Paint the mug cobalt blue.|--seed-a|11|--seed-b|12|--confirm-live" "$out/flux-http-e/flux2-http-qualification.json"
RebindTo "$out/flux-http-e/flux2-http-qualification.json" "$s3/flux-http-e/flux2-http-qualification.json" $eLike
Redirect "$s3/flux-http-b" "$out/flux-http-b" @($cfgB)
Step "06b-flux-http-B" 2400 "-m|image_correction|flux2-http-qualification|--project-root|.|--config|$cfgB|--route-id|flux2-klein|--prompt|Paint the mug cobalt blue.|--seed-a|11|--seed-b|12|--confirm-live" "$out/flux-http-b/flux2-http-qualification.json"
RebindTo "$out/flux-http-b/flux2-http-qualification.json" "$s3/flux-http-b/flux2-http-qualification.json" @($cfgB)
# 7 FLUX images-edit
$ie = "-m|image_correction.images_edit_qualification|--project-root|.|--route-id|flux2-klein-images-edit|--source|$src|--source-sha256|$srcSha|--prompt|Paint the mug cobalt blue.|--seed|20260926|--strength|0.6|--concurrent-rounds|3|--poll-milliseconds|200"
Step "07-flux-images-edit-D" 3000 "$ie|--config|$cfgD|--output-dir|$out/flux-images-edit" "$out/flux-images-edit/images-edit-capability.json"
RebindTo "$out/flux-images-edit/images-edit-capability.json" "$s3/flux-images-edit/images-edit-capability.json" @($cfgD)
Step "07e-flux-images-edit-E" 3000 "$ie|--config|$cfgE|--output-dir|$out/flux-images-edit-e" "$out/flux-images-edit-e/images-edit-capability.json"
RebindTo "$out/flux-images-edit-e/images-edit-capability.json" "$s3/flux-images-edit-e/images-edit-capability.json" $eLike
Step "07b-flux-images-edit-B" 3000 "$ie|--config|$cfgB|--output-dir|$out/flux-images-edit-b" "$out/flux-images-edit-b/images-edit-capability.json"
RebindTo "$out/flux-images-edit-b/images-edit-capability.json" "$s3/flux-images-edit-b/images-edit-capability.json" @($cfgB)
```

Timeouts are the round-3 values. Order: 4, 5, 6, 7 (the families may run as separate sessions, as round 3 did); after each family `nvidia-smi` must show 0 MiB and no compute apps. The step logs carry the VRAM, RSS and temperature peaks for the inventory.

**7b FLUX global images-edit (new, decision 300; `tasks/archive/closed-20261231/R3_MASKFREE_ROUTES_TASK.md`, "Attempt 2: GPU steps"; all unmeasured and `not_run` until the PM runs them).** The route is inert in every profile (`flux_global_edit.mode: disabled`, placeholder evidence). Per profile that is qualified (D and E first; check B and C by composition and qualify B too if it rejects E's report, the round-3 pattern):

1. By hand, set the listener `flux_global_edit.mode: qualification` in the profile (`editor.local_services.flux2-klein`).
2. `Step "07g-flux-global-E" 3000 "-m|image_correction.flux2_global_edit_qualification|--project-root|.|--config|$cfgE|--route-id|flux2-klein-global-images-edit|--source|$src|--source-sha256|$srcSha|--output-dir|$out/flux-global-e|--prompt|Paint the mug cobalt blue.|--seed|20260926|--poll-milliseconds|200" "$out/flux-global-e/images-edit-capability.json"` (arguments from the driver's CLI; timeout and prompt are preparer choices, no wall time exists). It also writes `global-edit-listener-evidence.json`.
3. By hand, set `flux_global_edit.mode: qualified` with that evidence path and digest; replace the placeholder route evidence path and zero digest with `images-edit-capability.json` (try `RebindTo` with `--old runs/r3-gpu/pending/flux-global-images-edit/images-edit-capability.json`; whether the helper accepts a placeholder is unverified, edit by hand if it refuses); set `production_qualification: live_endpoint`, service `production_eligible: true`, `evaluation_only: false`.
4. The order change to `[flux2-klein-global-images-edit, flux2-klein-images-edit]` is **not** part of this step (P3).

Verify afterwards (expect no `MISMATCH`, `MISSING`, `UNBOUND`; the composition check should keep only the SDXL and Qwen rows, 7 per profile, stale by design):

```powershell
& $py scripts\verify_evidence_bindings.py --project-root . @profiles
& $py scripts\check_evidence_composition.py --project-root . @profiles
foreach ($c in $profiles) { & $py -m image_correction doctor --project-root . --config $c }
```

Evidence: `runs/r3-gpu/<stamp>/<step>/*.json` and `logs/`. A failed step is reported as failed, never retried silently.

## 5a. Count and edit measurements (decisions 295-307; R-073, R-249, R-252, R-253)

Dependency order; each step needs the previous one. Nothing here is run yet, and no driver marks a result as quality-accepted (`quality.judged: false`; the user judges).

**(a) Count-verifier qualification (R-073).** Qualify the profile's verification route for counting (the managed Qwen3.5-2B VLM; the Claude verification role is off in E, B and C). Set (`tasks/archive/closed-20261231/R3_COUNT_FIX_TASK.md:157`): digit, Han and English word numerals ("three", "twenty-one", "a hundred and one"), lenient forms ("at least 3", "no more than 2", relative, unquantified), multiplier and unreadable texts ("two dozen", "three pairs", ordinals, above 999) and non-English numerals ("drei", "ba"), each with surplus, deficit and match images, pre-registered, with a Clopper-Pearson upper bound on the false-pass rate per route. The runner is `scripts/count_verifier_qualification.py`; the registered set does not exist until the user confirms the counts, so this step is `not_run` until then. Build the set first (R3-COUNT-SET-GEN: 62 FLUX.2 images in chunks of 10 with a cool-down between chunks; every command is resumable):

```powershell
$plan = 'configs/evaluation/count-verifier-generation-plan.example.json'
& $py scripts\r3_e2e\generate_count_sets.py --project-root . --plan $plan --dry-run
& $py scripts\r3_e2e\generate_count_sets.py --project-root . --plan $plan --config $cfgE --listener-service-id flux2-klein-editor --confirm-live --preflight-profile configs/preflight/r3_e2e_count_sets.example.yaml   # first cycle only: an image directory that already holds files is refused. Every later cycle (after a stop, a --limit session, --regenerate, --edit-fallback) adds --resume, which checks that the manifest names this set; --limit N bounds one session; --regenerate <id>... for unusable images or a file left without a record by a crash
& $py scripts\r3_e2e\generate_count_sets.py --project-root . --plan $plan --review   # open runs\count-verifier\count-verifier-r3\review.html, count every image, export the CSV to runs\count-verifier\count-verifier-r3\filled.csv
& $py scripts\r3_e2e\generate_count_sets.py --project-root . --plan $plan --build-set --csv runs/count-verifier/count-verifier-r3/filled.csv
& $py scripts\r3_e2e\generate_count_sets.py --project-root . --plan $plan --resolve-edit --csv runs/count-verifier/count-verifier-r3/filled.csv   # edit sources; a miss prints the remedy
# Only for a miss (needs_fallback) or a stale copy: the generate command above with --edit-fallback <case>... (and --regenerate <case> for a stale copy), then tick the source on the review page.
& $py scripts\count_verifier_qualification.py --project-root . digest --set runs/count-verifier/count-verifier-r3/set.json
```

Accepted alternative counts (decision 325) go in two trailing CSV columns, `source_alternatives` and `candidate_alternatives` (`scripts/README.md`). With them, `--build-set --csv <that CSV> --output <new set file under runs/>` writes a `count-verifier-set/2` set. Its digest differs, so register it again. Decision 326: rescore each old report instead of rerunning (`rescore --report <old report> --set <new set> --output <new file under runs/>`, no call), then `combine` the rescored member reports. The driver stops only the listener it started (check the section 7 release conditions afterwards). The set is the user's labelling: the user counts what is visible and marks the rest unusable. A rerun of `--resolve-edit` re-binds every copied edit source to the current confirmation and reports `stale` (exit 1) when the count image, the copy or its confirmed count changed. An image is written before its manifest record; a crash between the two leaves a file with no record, which the next run reports as a conflict, and `--regenerate <id>` replaces it with a new seed. The manifest also records the generator id and model identity, and a resume with another generator or model is a conflict. Run it with `run --config <profile> --route vlm --set <set> --output <new file under runs/> --concurrency <n> --confirm-live` (`--route` must equal the profile's `count_verification.route`). The Claude route (decision 321) runs from a run-only profile copy with `count_verification.route: claude` and its `claude` sub-block, `claude.escalation.roles.count: true` and the day caps at 270 (`max_calls_per_key_per_day`, `max_calls_per_day`): `run --config <run-only profile> --route claude --set <set> --output <new file under runs/> --confirm-live` (one call at a time by default). It prices every trial before the first call, each at 1 + `claude.sdk_max_retries` calls and worst cases (decision 321(2)), and exits 2 with the capacity record (`day_calls_left`, `refusal`) when the rolling window, the error stop or the USD guard cannot carry the whole batch (with retries 0, 190 trials need 190 of the 195 left after 75; with 1 they need 380 and are refused). Any other ledger refusal or a setup failure also stops the run with exit 2 and no report. Each run has its own ledger job ids (`run_id` in the preflight record), so a rerun after an interruption never reuses an earlier call id and is priced again against what is left. The SAM route (design 4, 4a; decisions 316(5), 318) runs from a run-only profile copy with `count_verification.route: sam`, `relative_count: {method: unverified}`, a `sam` block with `max_count`, `timeout_seconds`, `concept_timeout_seconds` and `concept_copy_max_distance` (the last two only on a reading SAM route; the copy guard's distance, 1 per the PM's fix), `segmentation.instance_threshold` and `mask_threshold` stated, and `verification.provider_id: qwen`. Start `python -m image_correction sam3-serve --project-root . --config <run-only profile>` in a second terminal first (SAM loads on the first request), then `run --config <run-only profile> --route sam --set <set> --output <new file under runs/> --concurrency <n> --confirm-live` with `n` at most `segmentation.max_concurrent_requests` (2 in the 8 GB profile; a busy refusal is a failed row; with `unload_when_idle` and grace 0, SAM may reload between requests, which costs time only). Phase 1 starts the managed VLM only when a claim reads in a language set other than exactly `{en}` (a digit claim reads in every spaced grammar, so it converts), converts each distinct (entity, language set) once with `SAM_CONCEPT_EN_V01` and stops the VLM; phase 2 sends one contract-0.2 request per image with every concept it needs. A failed VLM or SAM call, or a SAM response whose provenance or reported thresholds differ from the profile, is a failed row (the run cannot pass); a refused concept (the copy guard's `sam_concept_untranslated` included), an over-limit, review-required or resource-limited count is a measured unverifiable row, and so is a 0 counted with a concept that copies the claim's words. Start the server and the runner from the same source tree (same `PYTHONPATH`); the SAM worker child imports the server's own `image_correction`. A failed segment logs `sam3_segment_failed code=.. error=.. worker=..` (class and code names only) in the server terminal and `sam3_worker_failed ..` in the worker log under `runs/sam3-worker-logs/`. Stop `sam3-serve` afterwards. A sam report binds with `use: attest` (the production reader runs the same two phases on each job). A sam report from before the copy guard (its route has no `sam.concept.copy_guard`, e.g. `report-sam-2.json`, `report-sam-v2.json`) differs from every profile with `concept_copy_max_distance`, so binding needs a new SAM run (`rescore` keeps the route); the offline preview of the guard on those reports is `runs/count-verifier/count-verifier-r3/copy-guard-preview-sam-2.json`. The agreement route (design 5, 6; decision 324) makes no call: from a run-only profile copy with `count_verification.route: agreement`, `agreement: {members: [sam, vlm]}` (or `[sam, claude]`) and each member's block as in its member run, `combine --config <agreement profile> --set <set> --member-report <sam report> --member-report <vlm or claude report> --output <new file under runs/>` builds the pair's report (rule `equal_typed_total_v1`: a row attests only when both members read the same clean typed count and both satisfy the claim). Each member report must be on the same set with the same thresholds and a route equal to that member's configured identity, so run the members from profiles that differ only in `route` and the counter blocks it needs. The route records `independence_scope` (`shared_translation` for `sam+vlm`, whose SAM concept the VLM writes). It binds with `use: attest`: at F4 each member reads every COUNT row (SAM through the production reader, Claude through one count call per row, a `vlm` member in the job's own verification), and a row attests only when both read the same total. A sam member from before the copy guard needs a new SAM run, as above. Only after a pass, bind the report in the round's profiles (E, B, C; R-256 keys; newline-agnostic, one anchor each; rerun `doctor` on each; `$report` and `$digest` are the runner's printed `report_path` and `report_sha256`):

```powershell
$utf8 = New-Object Text.UTF8Encoding($false)
$use = [regex]'(?m)^(count_verification:\r?\n  route: vlm\r?\n  use: )qualify_only(\r?)$'
$bind = [regex]'(?ms)^(count_verification:.*?\n    confidence: [0-9.]+)(\r?)$'
foreach ($c in $cfgE, $cfgB, $cfgC) {
  $x = [IO.File]::ReadAllText($c)
  if ($use.Matches($x).Count -ne 1 -or $x.Contains('report_path')) { throw "$c : need exactly one anchor and no existing binding" }
  $x = $use.Replace($x, '${1}attest$2')
  $x = $bind.Replace($x, '$1$2' + "`n    report_path: $report" + '$2' + "`n    report_sha256: `"$digest`"" + '$2', 1)
  [IO.File]::WriteAllText($c, $x, $utf8)
}
```

Method B (decision 304) is inactive without this binding. If the qualification fails or does not run, leave `use: qualify_only` and run both method arms of (d) anyway: every relative-count job ends unverified and the report must say `undetermined`, never a pass.

**(b) Calibrate `correction.support_preview.same_instance_min_overlap`** (0.5 is provisional, R3-COUNT-SAME-TARGET) on live SAM 3 masks of touching, nested and occluded objects: for each pair, the intersection over the smaller mask of the two instances SAM returns for one physical object and for two neighbouring objects. Record the measured separating value in the task file; changing the tracked default is a later PM change. Needs the SAM service on the dev GPU (one heavy model at a time, section 7) and sources with known instance counts; a small set of user-confirmed images is a PM input.

**(c) Edit-batching pass timing (R-252).** Run prompts that carry 6 or more edits (6 edits = 3 + 3, 11 = 4 + 4 + 3 at the default 5 per request) through the edit flow of (d) and read the per-pass stage timings (scopes `pass-N`, `whole`; editor and `visual_verify`) against `correction.edit_batching.pass_timeout_seconds` (270.0 in E/B/C) and the candidate deadline (`candidate_timeout_seconds` 1400.0). Risk recorded at design time: 270 s is below the FLUX Images Edit transport bound of 480 s, so a slower pass ends `TIMED_OUT` (fail closed); round 3 needed 522-598 s for three concurrent images-edit rounds. No prompt of the draft set has 6 edits (P1).

**(d) Method comparison (R-253, R-249).** Same prompt set under method B (default) and method A, two flows:

- **Edit flow, PENDING USER APPROVAL (P1).** No edit run starts before the user registers the set (draft `.tmp/pm-state/edit-prompt-set-proposal.md`; `configs/evaluation/r3-e2e-edit-plan.example.json` refuses zero digests). The edit driver refuses a profile whose generation pipeline is enabled, so derive two edit profiles from the rebound C after the chain: X = C with `generation_pipeline.enabled: false`, XA = X with `relative_count: {method: unverified}` and no `sam` block.
- **Generation flow.** Arm C of section 7 twice on the same plan: profile C (method B) and CA = C with `relative_count: {method: unverified}` and no `sam` block.

```powershell
$cfgX = "configs/evaluation/r3-gen-8gb-e2e-edit.local.yaml"; $cfgXA = "configs/evaluation/r3-gen-8gb-e2e-edit-a.local.yaml"; $cfgCA = "configs/evaluation/r3-gen-8gb-e2e-correction-a.local.yaml"
function Derive([string]$From, [string]$To, [string]$Pattern, [string]$Replacement) {
  $x = [IO.File]::ReadAllText($From); $rx = [regex]$Pattern
  if ($rx.Matches($x).Count -ne 1) { throw "$From : pattern matched $($rx.Matches($x).Count) times" }
  [IO.File]::WriteAllText($To, $rx.Replace($x, $Replacement), (New-Object Text.UTF8Encoding($false)))
}
Derive $cfgC $cfgX '(?m)^(generation_pipeline:\r?\n  enabled: )true' '${1}false'
$methodA = '(?m)^(  relative_count:\r?\n    method: )cross_check(\r?\n)    source_counter: sam\r?\n  sam:\r?\n    max_count: \d+\r?\n    timeout_seconds: [0-9.]+\r?\n'
Derive $cfgX $cfgXA $methodA '${1}unverified$2'
Derive $cfgC $cfgCA $methodA '${1}unverified$2'
foreach ($c in $cfgX, $cfgXA, $cfgCA) { & $py -m image_correction doctor --project-root . --config $c }
```

Run each arm with its own `--run-id` (`x-b-$S`, `x-a-$S`, `c-b-$S`, `c-a-$S`) in the section 7 order (sampler, FLUX listener on the arm's profile, for edit runs the in-process driver without `--service-client`; `correction-serve` for the generation arm). Then one comparison spec per flow (a spec never mixes flows; `state` is `cold`: the dev profiles unload each model when its queue drains, so the warm 40 s target of R-249 is not what the 8 GB run measures, and the verdict is informational there; labels `null` until the user labels the outputs):

```powershell
New-Item -ItemType Directory -Force "$out/method-comparison" | Out-Null
# spec-edit.json / spec-generation.json: copy configs/evaluation/method-comparison-spec.example.json, set the two run folders
& $py scripts\r3_e2e\method_comparison_report.py --project-root . --spec "$out/method-comparison/spec-edit.json" --output "$out/method-comparison/edit"
& $py scripts\r3_e2e\method_comparison_report.py --project-root . --spec "$out/method-comparison/spec-generation.json" --output "$out/method-comparison/generation"
```

Report p50 and p95 for the passed jobs (`normal_path`, the R-249 path) and for all jobs against the 40 s target, with each verdict (`met`, `not_met`, `undetermined`, `not_comparable`) and its warnings (`small_n`, `censored_latency`, ...), plus pass and unverified rates. The false-pass rate (R-218) is measured only when the user has labelled every automatic pass (`method-comparison-labels/1`); otherwise it is reported as not measured.

**(e) Existing arms and timings.** Arms E, B and C stay as in section 7. Every job now records its stage timings: generation `timing.json` keeps the enhancement stage (decision 250b), edit-flow `timing.json` holds each final report's `stage_timings` (editor, `visual_verify`, `identity_verify`, SAM source count), and for arm C they are in the server's correction store (`FINAL_REPORT`), not in the generation e2e report. Give them to the user for the latency work (R-249).

**(f) VLM context 28672 (decision 301a).** Read the VLM-only VRAM plateau of the first stage of an arm E job in `vram.csv` (the lease serialises the VLM before the listener loads) and compare it with 2,328 MiB at context 16,384 (`docs/dev-8gb.md`); a load failure at 28672 is a defect to report, never a silent clamp.

## 6. Gemini (decision 252: at most 5 successful image calls)

Verified from source, `docs/editors.md`, `tasks/archive/closed-20261231/R3_GPU_ROUND3_TASK.md` step 8 and the read-only ledgers (no secrets opened):

- The generation ledger `.tmp/gemini-generation-call-ledger-r3batch.sqlite3` counts every reservation, failures and reserved-but-unsent slots included (fail closed), so `max_calls_total: 5` does not guarantee 5 successes. Round 3 used 1 successful call (2 of 5 used across rounds, **3 left**, STATUS).
- D1 (decision 257): the Gemini **generation** smoke may use the 3 remaining calls; the plan's `gemini_success_budget` must not exceed 3.
- `gemini-reference` (the `gemini_reference_smoke` matrix) stays `not_run: needs a new user budget decision and an allocation path the code does not offer`: it refuses to start unless the reference role is fresh (`gemini_reference_smoke.py:793-794`, `ledger_used_before == 0`), the canonical ledger `.tmp/gemini-call-ledger.sqlite3` holds 3 completed `reference_evidence` calls against the hard cap of 6 (`GEMINI_REFERENCE_EVIDENCE_CALL_LIMIT`, `gemini_call_ledger.py:40`; "not renewable by itself", `docs/editors.md`), and first provisioning refuses a spent role and the namespace `.tmp/gemini-reference-evidence-v2/`. Its hash-scoped manifest is stale like the others; it stays stale on this host.
- Profile G3 (`configs/evaluation/r3-gen-8gb-e2e-gemini.g3.local.yaml`, ignored) is the pre-rebind E plus `configs/overlays/gemini-generator.example.yaml` (`policy.allow_cloud: true`, the registered `gemini` generator with `max_calls_per_job: 4`, `max_calls_total: 5`, the r3batch ledger); the credential is a project-local file under `.secrets/` (do not open). Its header comment still says "Claude escalation stays off" and its FLUX evidence is E's old paths; the smoke starts no listener, but the chain rebinds E, so re-derive G3 from the rebound E (same overlay, `generation_pipeline.enabled: true`) or edit its evidence lines, and run `doctor` (PM decision, P5).
- Run `run_generation_e2e.py` with a copy of `configs/evaluation/r3-e2e-gemini-smoke-plan.example.json` (one case, one image; set `gemini_success_budget` to at most 3 and the `output_root`). The driver refuses a plan whose worst case exceeds the budget, counts successes by provider response id and aborts on overspend. The PM records the calls in `tasks/STATUS.md`. The driver also needs `--verdict-gate configs/evaluation/r3-verdict-gate.example.yaml` (S08/S25: earlier jobs need a `pm_verdict.py` record, [gate](../scripts/r3_e2e/README.md#pre-run-verdict-gate-previous_job_gatepy-pm_verdictpy-t-audit-gates-g2-r-261-r-028)).

## 7. 8 GB end-to-end generation

Residency on the 8,151 MiB board: the FLUX listener peaked at 6,110 MiB (R2 WP5) and managed Qwen3.5-2B samples about 2,328 MiB (`docs/dev-8gb.md`); together they exceed the card, so they must never co-reside. They are compatible only through `gpu_lease` (`./.tmp/gpu-leases`) plus `resources.lifecycle.unload: on_drain`, which serialise heavy stages and free each model when its queue drains. That the VLM has released its VRAM before the listener loads, across two processes, is **unverified**; the sampler below measures the combined peak for the first time. Embedding VRAM: `not_run` (unmeasured); the embedding model loads on the first retrieval request and unloads when the queue drains.

Arms (the default plan's five prompts are text-only, so references are exercised only by arm B):

- **Arm A, text-only (always):** profile E, plan `configs/evaluation/r3-e2e-generation-plan.example.json` (e2e-001/006/022/027/033).
- **Arm B, reference prompts:** plan `configs/evaluation/r3-e2e-generation-reference-plan.example.json` (e2e-041 Basenji, 042 hoopoe, 044 Nyckelharpa, registered prompts). It needs an approved, activated knowledge index; without one, jobs are capped `retrieval_unavailable` and generate text-only, so arm B is `not_run: no approved index` and the reference switches stay unexercised. Round 3: index build and activation were `not_run` (credential-policy blocker) and arm B ran once with 0 of 8 jobs completed (`ledger_untrusted`, retrieval never reached). `data/private/r3-e2e/knowledge-import/` holds 285 records and 39 assets. Import, **review and approval by a curator** (an agent never approves), index build and activation go through the knowledge API (`POST /imports/validate`, `POST /imports`, `GET /reviews`, `POST /reviews/{id}/decisions`, `POST /index/builds`, `POST /index/builds/{id}/activate` with `If-Match`) or the curator SPA. Profile B is `$cfgB` from section 4 (E plus both reference switches and `worker_max_frame_bytes: 268435456`) with additionally `knowledge.auto_bundle.enabled: true`, a `generation_retrieval` principal whose `api_key_file` is a direct child of `.secrets/` (do not open it), `generation_pipeline.retrieval.mode: auto`, `keyword_source: original` and the `retrieval.knowledge` client block (fields as in `tests/unit/test_generation_retrieval.py:113`, `base_url` `http://127.0.0.1:8092`, byte limits sized to the approved assets); `doctor` validates it. Start `knowledge-serve` (8092) and `embedding-serve` (8093) with `--project-root . --config <profile B>` the same way as the listener below.

The driver runs the pipeline in-process and its FLUX generator only connects to `http://127.0.0.1:8101/v1`; it does **not** start or stop that listener. The managed Qwen3.5-2B VLM is owned in-process by the driver's runtime and closed by it. Start the listener with the exact R3-READY command, health-check it, and stop only the PIDs started here (never kill by name):

```powershell
$run = "runs/r3-e2e-batch/$S"; New-Item -ItemType Directory -Force $run | Out-Null
$base = (nvidia-smi --query-gpu=memory.used --format=csv,noheader,nounits | Select-Object -First 1).Trim()   # expect ~0
$smp = Start-Process -FilePath nvidia-smi -ArgumentList '--query-gpu=timestamp,memory.used','--format=csv,noheader,nounits','-l','5' -RedirectStandardOutput "$run\vram.csv" -PassThru -WindowStyle Hidden
$svc = Start-Process -FilePath $py -ArgumentList '-B','-m','image_correction','editor-serve','--project-root','.','--config',$cfgE,'--service-id','flux2-klein-editor' -RedirectStandardOutput "$run\flux-serve.out.log" -RedirectStandardError "$run\flux-serve.err.log" -PassThru -WindowStyle Hidden
$ok = $false; foreach ($i in 1..60) { Start-Sleep -Seconds 3; try { Invoke-RestMethod http://127.0.0.1:8101/health -TimeoutSec 5 | Out-Null; $ok = $true; break } catch {} }
if (-not $ok) { taskkill /PID $svc.Id /T /F; taskkill /PID $smp.Id /F; throw "FLUX listener not healthy (see $run\flux-serve.err.log)" }
Invoke-RestMethod http://127.0.0.1:8101/v1/service-info | ConvertTo-Json -Depth 6   # keep as evidence
& $py scripts\r3_e2e\run_generation_e2e.py --project-root . --config $cfgE --plan configs/evaluation/r3-e2e-generation-plan.example.json --verdict-gate configs/evaluation/r3-verdict-gate.example.yaml --confirm-live
$driverExit = $LASTEXITCODE
taskkill /PID $svc.Id /T /F; taskkill /PID $smp.Id /F      # also after a failed run; add the arm B services
```

Release checks (always): `Get-NetTCPConnection -LocalPort 8101,8092,8093 -ErrorAction SilentlyContinue` must be empty; `nvidia-smi --query-gpu=memory.used --format=csv,noheader,nounits` must return to `$base`; `nvidia-smi --query-compute-apps=pid,process_name,used_memory --format=csv,noheader` must list no row. A reading that does not return is a lifecycle defect to report, not to clear by restarting. The maximum of `vram.csv` is the measured combined residency. Delete the batch temp trees under `.tmp/` after the evidence is copied.

Plan facts: 5 prompts, `n: 2`, 60 s between jobs, 3,600 s per job and 14,400 s per run (edit a copy of the plan; the driver does not retry). Evidence: `runs/r3-e2e-8gb/<run_id>/` (`environment.json`, `plan.json`, `run-summary.json`, per case `job.json`, `terminal.json`, `timing.json`, `calls.json`, `candidates/`, `deliverable.*`). Enhancement stage (decision 250b): `timing.json` holds `vlm_load_seconds`, `gpu_lease_wait_seconds`, `rewrite_call_seconds`, `local_total_seconds`; give them to the user for the deadline choice.

**Arm C, correction-on over HTTP (D2; ran once in round 3: 0 of 5 jobs trusted, `tasks/archive/closed-20261231/R3_GPU_ROUND3_TASK.md`; the rebound profile has to run again).** Profile C is the existing `$cfgC` (section 5; `configs/evaluation/r3-gen-8gb-e2e-correction.local.yaml`, regenerated 2026-10-13 from `configs/evaluation/r3-gen-8gb-correction.example.yaml`, which differs from the INT example by `generation_pipeline.correction.mode: after_generation` and `provider_profile_id: flux2-klein-images-edit`); do not re-derive it over the file. `correction-serve` loads the whole profile in one process, hosting the generation and correction jobs on one loopback listener (127.0.0.1:8070, development actor, no key, as `configs/evaluation/r3-gen-8gb-correction-client.example.yaml` expects); the FLUX listener of the profile still runs as above on 8101 and the driver does not start it. Correction needs the `correction.providers` entries the example already carries (SAM 3 and the managed VLM are loaded by that process on demand, under the host GPU lease, and unloaded when idle).

Order, one heavy model at a time (all steps are unverified assumptions until the sampler shows the peaks): start the sampler and the FLUX listener exactly as in the block above; start `correction-serve` (`& $py -B -m image_correction correction-serve --project-root . --config $cfgC`, `Start-Process -PassThru -WindowStyle Hidden`, logs under `$run`), poll `http://127.0.0.1:8070/health/live`, and keep `Invoke-RestMethod http://127.0.0.1:8070/v1/generation/service-info` (authenticated; add the key only if the profile sets one) as evidence; then

```powershell
& $py scripts\r3_e2e\run_generation_e2e.py --project-root . --config $cfgC --service-client configs/evaluation/r3-gen-8gb-correction-client.example.yaml --plan configs/evaluation/r3-e2e-generation-plan.example.json --verdict-gate configs/evaluation/r3-verdict-gate.example.yaml --run-id "c-$S" --confirm-live
```

then `taskkill /PID` the correction-serve, listener and sampler PIDs started here. The driver refuses a server whose runtime digest is not `$cfgC`'s (`server_profile_mismatch`) or whose correction route differs (`server_correction_mismatch`), so a server started from another profile cannot produce arm C evidence. Per job the server sequence is: VLM enhancement (load, rewrite, unload) -> FLUX generation -> SAM 3 + VLM planning and verification -> FLUX images-edit -> VLM verification of the result; every stage takes the lease, so two heavy models never co-reside by design. The evidence adds `environment.json.generation_service` (mode, endpoint, server-reported service identity, both digests, client-config hash, correction route) and, per case, `deliverable.<ext>` (the corrected image when the job passed correction), `terminal.json.deliverable_kind/deliverable_sha256/raw_candidate_sha256`, the stored `correction` and `deliverable` documents and the enhancement timings in `timing.json`; the Claude ledger is the server's (the driver reports `not_configured`), so read the server ledger for paid calls. Release checks add port 8070.

Driver exit codes: **0** every case `completed`; **1** the run finished but some case did not end `completed` or was skipped (a finished run to read, not an error); **2** refused or failed setup (a JSON line names the reason); **3** unexpected runtime error: one stdout line `{"status": "error", "error_class": ...}` plus, when the run folder exists, a `run-summary.json` with `abort_code: unexpected_error` and `incomplete`. Treat 3 as a defect to report. No code says the quality is accepted (`quality.judged: false`); the user judges against the pre-registered criteria.

**Cloud reporting (decisions 293-296, 301b).** Escalation is on in E, B and C (section 4), so every arm can spend Haiku calls: before and after each arm read `runs/claude-provider/call-ledger.sqlite3` read-only (the day's count against 15, per job against 3, USD against the 100.0 credit) and report the figures with `run-summary.json` `claude`. For arm C the ledger is the server's (the driver reports `not_configured`). A refused escalation (cap, USD, or a missing credit row from 2026-11-01) is a result to report, never a reason to raise a cap.

**Per-stage timings.** Each job records them (stage list in section 5a-e); the VLM context 28672 VRAM measurement is section 5a-f. Count, edit-batching and method-comparison steps are in section 5a and use the same listener, sampler and release checks.

Notes: record the sha256 of the registered prompt file `.tmp/pm-input/r3-e2e/E2E_PROMPTS.json` (`470faa905aee3439e17acc24e26e26c85f53b67da5755afa6e270329e5f5eb6d`) with the run. `ClaudeCallLedger` has no `close`; its sqlite connections are per call, so nothing stays open (note only).

## 7a. PM resolution of an infrastructure-failed job (decision 728)

Use only when the gate refuses a zero-reference job (`references_zero`) whose own record names an infrastructure failure (`retrieval.failure`, e.g. `knowledge_timeout`) that a commit has since fixed.

1. Commit the fix and measure it; keep the evidence under an `evidence_roots` directory (e.g. `.tmp/pm-state/<run>/`).
2. Write the record with `scripts/r3_e2e/pm_resolution.py` (command and refusals: [scripts README](../scripts/r3_e2e/README.md#pre-run-verdict-gate-previous_job_gatepy-pm_verdictpy-t-audit-gates-g2-r-261-r-028)). The writer reads the failure code and every hash from the files.
3. Re-run the gate. The report must list the job in `resolutions_applied`; the job still needs its `pm_verdict.py` record (S08).
4. Log the use in `tasks/STATUS.md` as "PM decision pending user review".

Never for `no_concept_matched`, skipped retrieval or an unrecorded count.

## 8. After the batch

Rerun the digest checks of section 5 on D, E, B and C (expect only the 7 SDXL and Qwen composition failures per profile); record results in `tasks/STATUS.md` through the `main` worktree (section 1); commit the rebound `configs/dev.yaml` on `r3-batch-20261011`; with the user present push once and read the Ubuntu CI result (decision 159). Open follow-ups: the rebound arm E and C runs and their Haiku ledger figures (D2); arm B once an index is activated; the Gemini generation smoke within the 3 remaining calls (D1); steps 5a-a to 5a-f and the P1-P6 items of section 0; the dev-order change after step 7b (P3); combined VLM plus FLUX residency if the sampler shows the lease did not free the VLM.
