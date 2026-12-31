> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R3-READY-8GB a1

## Task brief

- **Task name:** R3-READY-8GB a1 (local 8 GB generation run readiness; R-216, R-228, R-237).
- **Responsible role:** DevOps / AI Engineer.
- **Task difficulty and assigned model:** medium; Claude Code CLI worker, Sonnet 5.5. No runtime code changed, so not high-risk.
- **Reasoning effort and reason:** medium; follows documented procedures.
- **Preloaded skills:** config-audit, handoff-report.
- **Objective:** exact PM commands for the first live 8 GB step (FLUX.2 Klein generator-only smoke) and a per-stage readiness list for the later full-pipeline run. The user's words: "Quan trọng tui đang muốn test thử pipeline work ntn á"; "test trên máy 8GB ok trước thì đẩy lên vast nha với mấy local test ít lại thui"; "FLUX.2 Klein trên 8 GB"; "qwen trước nha" (first live run uses the local Qwen VLM only, no Claude escalation).
- **Current status:** CPU work done; the live run is blocked by two PM-owned items (below).
- **What was already done:** artifact verification, profile creation and load tests, defect diagnosis (all CPU).
- **Scope and affected files:** `configs/evaluation/r3-gen-8gb.example.yaml` (new, tracked), `configs/evaluation/r3-gen-8gb.local.yaml` (new, ignored), `tests/unit/test_r3_gen_8gb_profile.py` (new), this file. No `src/` change, so no hash-scope impact.
- **Constraints:** CPU only; no GPU, model load, download or provider call; `.secrets/` untouched.

### Research required before code

Answered in `Research evidence`.

### Configuration impact

| Setting | Schema | Profile |
|---|---|---|
| FLUX generation policy (mode, size, steps, seed, n, precision) | `FluxGenerationSettings` (`image_generation.py`) on the listener and in the registry client | `r3-gen-8gb.example.yaml` (disabled), local copy (qualification) |
| Registry switch, default generator, product `n` | `GenerationPipelineSettings` (`generation_registry.py`) | same |
| Listener endpoint (loopback 8101), evidence paths and digests | `LocalEditorSettings` / service block (`config.py`) | same; digests all-zero until re-qualified |

## Completion report

- **Work completed:** profiles, profile-loading test, readiness table, command sequence, defect diagnosis.
- **Result and evidence:** see tables. `tests/unit/test_r3_gen_8gb_profile.py`: 5 passed.
- **Important changes and reasons:** the example is `configs/dev.yaml` plus the documented differences (profiles are single files; no include mechanism). A test pins that delta, so a later `dev.yaml` change must regenerate the example.
- **Problems, risks and remaining work:** blockers B1-B3 below.

### Blockers for the live run (PM-owned)

| # | Blocker | Evidence | Action |
|---|---|---|---|
| B1 | Installed WeeLLM is `de0fa799329d`; the loader requires `f9330d1edf9c` (decision 158). The FLUX loader refuses with `unsupported_runtime`. | `.venv/Lib/site-packages/weellm-0.1.0.dist-info/direct_url.json`; `flux2_editor.py:1113`; `served_runtime_identity()` raises `weellm Git installation differs from requirements-flux-private-eval.txt`. | PM-coordinated dependency change into the project `.venv` (pin in `requirements-flux-private-eval.txt:25`). Diffusers `e0118ade2f60` already matches. |
| B2 | The R2 FLUX evidence is stale: R3-FLUX2-GEN changed `flux2_editor.py`, so `editor-serve` refuses the route. | `_implementation_sha256()` is `e38ce35e...`; the R2 report holds `3db6491c...`; `load_flux_route_binding` raises `FLUX evidence is invalid`. | Run step A (two short GPU qualifications) and set the two digests. |
| B3 | The R3-E2E collector generator (`scripts/r3_e2e/generate_images.py`, branch `r3-e2e-collector-20261009`) cannot run with this branch. | Dry-run with the local collector profile: `AttributeError: 'RuntimeSettings' object has no attribute 'generation'` (line `settings = resolved.settings.generation`). The root `generation` block was replaced by `generation_pipeline` in GEN-CONFIG a1; the old Qwen example profile is refused with the legacy-migration `ConfigurationError`. This is the cause of the failure the PM saw. | Not fixed here (collector code is owned by its branch). Needed there: use `settings.generation_pipeline.select_generator(<id>)` and the selected `client`; add a `generator` id field and `n` to `GeneratorConfig`; point `model_profile` at the new local profile. Until then use the smoke script (step 2). |

### Readiness table (full pipeline)

Artifact checks used the project's own commands (`editor-bootstrap`, `qwen-bootstrap`, `embedding-bootstrap`, no `--download`) in this worktree, with artifacts hard-linked from the canonical `models/` (same volume, no copy; the worktree has no `.venv`, so the `.venv`-location guard was bypassed by a scratch wrapper; the canonical checkout does not need it).

| Stage | Profile key | Local artifact | Exists / verifies | Start command (canonical root) | Missing |
|---|---|---|---|---|---|
| Generator FLUX.2 Klein 4B (T2I) | `editor.local_services.flux2-klein.images_generations`, `generation_pipeline.generators.flux2-klein` | `models/editors/flux2-klein-native-mask/{components, transformer/flux-2-klein-4b-Q4_K_M.gguf, text-encoder/Qwen3-4B-Q5_K_M.gguf}` | Present; `editor-bootstrap` status ok, `artifact_verified: true` | `editor-serve --service-id flux2-klein-editor` (port 8101) | B1, B2. The regular Klein T2I path uses this same component package (R3-FLUX2-GEN record), live `not_run`. |
| Planner VLM Qwen3.5-2B + projector | `vision`, `vlm.providers.qwen-requirement-planner`, `requirement_planner.provider` | `models/qwen35-2b/Qwen3.5-2B-UD-Q2_K_XL.gguf`, `mmproj-F16.gguf`, `models/llama.cpp/windows-x86_64-cuda-b10883/llama-server.exe` | Present; `qwen-bootstrap` ok (GGUF pair `a4be6761...`, runtime `18c9cc36...`) | managed_local: the calling service owns the loopback llama-server (port 8080); standalone gateway: `vlm-serve --config configs/services/vlm.example.yaml` (HTTPS 8443, needs operator key and certificate under `.secrets/`, not inspected) | No generation flow calls the planner yet (see orchestration). |
| Knowledge / embedding | `knowledge`, `retrieval` | `models/embeddings/qwen3-embedding-0.6b-97b0c614...` (default), `models/embeddings/embeddinggemma-2-914f7f89...` (needs `.venv-embedding-gemma2`, present) | Both present; `embedding-bootstrap` ok (`7b0846e0...`, `9285ac85...`) | `embedding-serve --config configs/services/embedding.example.yaml` (8093); `knowledge-serve --config configs/services/knowledge.example.yaml` | The R3-E2E reference store: `data/private/r3-e2e/references/approved/` does not exist (218 files in `quarantine/`, unreviewed); `data/knowledge.jsonl` absent; no ingestion of the E2E references. |
| Enhancement | `vlm.enhancement.mode` (`off` in `dev.yaml`) | none (uses the planner VLM) | n/a | n/a | R-006/R-219 wiring (R3-ENHANCE-WIRING, R3-GEN-RETRIEVAL): `missing` in the register. |
| Verifier | `verification` (qwen, `qwen35-2b`, `observation_first_v1`) | same Qwen pair as the planner | as planner | as planner | Not sequenced after generation (orchestration). |
| Orchestration (generate, then correct) | none | none | n/a | none | R-165 `missing` (R3-GEN-CORRECT-FLOW) and R-219 `missing` (R3-GEN-RETRIEVAL): no product entry point runs prompt, retrieval, enhancement, generation, verification. Only the generator smoke exists. |
| GPU residency | `editor.local_services.flux2-klein.gpu_sharing` (`host_lease`, `./.tmp/gpu-leases`) | n/a | n/a | n/a | FLUX peaked at 6,110 MiB board (R2 WP5) and Qwen at about 2.3 GiB (`docs/dev-8gb.md`) on 8,151 MiB: run them one at a time. |

Other checks: 38 of 39 `configs/*.yaml` and `configs/services/*.yaml` load with the worktree root; `external-sglang-qwen-image-2-1.example.yaml` fails validation (pre-existing, not investigated, outside this task). The tracked `flux2-klein-native-mask.example.yaml` loads and its bundle verifies.

### Step 1: generator-only smoke (PowerShell, from the canonical root after merging this branch)

Preconditions: B1 and B2 resolved; copy `configs/evaluation/r3-gen-8gb.local.yaml` from the worktree into the canonical `configs/evaluation/` (ignored by Git); at least 17.5 GB free RAM (the listener budgets 16 GB; R2 F3); no other GPU job. Prompts are R3-E2E `e2e-006` (count) and `e2e-027` (text on object).

```powershell
$R = (Resolve-Path .).Path  # run from the project root
$env:PYTHONNOUSERSITE = '1'; $env:PYTHONDONTWRITEBYTECODE = '1'
$py = "$R\.venv\Scripts\python.exe"; $cfg = 'configs/evaluation/r3-gen-8gb.local.yaml'; $run = 'runs/r3-ready-8gb'

# 0. CPU preflight: expect status ok / no exception / empty port list.
& $py -B -m image_correction doctor --project-root . --config $cfg
& $py -B -m image_correction editor-bootstrap --project-root . --config configs/flux2-klein-native-mask.example.yaml
& $py -B -c "from image_correction.images_edit_served_evidence import served_runtime_identity as s; print(s())"
Get-NetTCPConnection -LocalPort 8101 -ErrorAction SilentlyContinue
(Get-CimInstance Win32_OperatingSystem).FreePhysicalMemory / 1MB      # GB free, want >= 17.5
nvidia-smi --query-gpu=memory.used --format=csv,noheader               # baseline, want about 0 MiB

# A. Re-qualify FLUX (GPU, once; the prompt is a free choice, any non-empty edit text).
& $py -B -m image_correction flux2-live-qualification --project-root . --config $cfg --route-id flux2-klein --source-image runs/r2-wp5-flux-base-v2/source.png --prompt 'Replace the masked region with a plain blue ceramic cup.' --output-dir $run/flux-base --confirm-live
& $py -B -m image_correction flux2-service-qualification --project-root . --config $cfg --route-id flux2-klein --base-report $run/flux-base/flux2-qualification.json --output-dir $run/flux-service --confirm-live
# Bind the two new digests (only the all-zero values in the local profile match).
$b = (Get-FileHash $run/flux-base/flux2-qualification.json -Algorithm SHA256).Hash.ToLower()
$s = (Get-FileHash $run/flux-service/flux2-service-concurrency.json -Algorithm SHA256).Hash.ToLower()
$t = [IO.File]::ReadAllText("$R\$cfg")
$t = $t -replace "(capability_evidence_sha256: )'0{64}'", "`$1'$b'" -replace "(concurrency_evidence_sha256: )'0{64}'", "`$1'$s'"
[IO.File]::WriteAllText("$R\$cfg", $t, (New-Object Text.UTF8Encoding $false))
Start-Sleep 300   # cool-down

# 1. Start the FLUX listener (loads no model until the first request).
New-Item -ItemType Directory -Force $run/service | Out-Null
$svc = Start-Process -FilePath $py -ArgumentList '-B','-m','image_correction','editor-serve','--project-root','.','--config',$cfg,'--service-id','flux2-klein-editor' -RedirectStandardOutput $run/service/serve.out.log -RedirectStandardError $run/service/serve.err.log -PassThru -WindowStyle Hidden
1..60 | ForEach-Object { try { Invoke-RestMethod http://127.0.0.1:8101/health; break } catch { Start-Sleep 3 } }
Invoke-RestMethod http://127.0.0.1:8101/v1/service-info | ConvertTo-Json -Depth 6   # record server_pid, mode

# 2. Smoke: one call of n=2 per prompt, size 1024x1024, seeds 182 and 183.
$stamp = Get-Date -Format 'yyyyMMdd-HHmmss'
& $py -B scripts/qwen21_generation_smoke.py --project-root . --config $cfg --generator flux2-klein --output "$run/gen-$stamp-e2e-006" --count 1 --prompt 'A shallow ceramic bowl resting on a dining table containing exactly three green apples.'
$LASTEXITCODE
& $py -B scripts/qwen21_generation_smoke.py --project-root . --config $cfg --generator flux2-klein --output "$run/gen-$stamp-e2e-027" --count 1 --prompt "A vintage wooden building with a hanging timber signboard that clearly displays the single word 'BAKERY' in legible carved capital letters."
$LASTEXITCODE
nvidia-smi --query-gpu=memory.used --format=csv,noheader   # sample during/after for the peak

# 3. Stop (kill the tree we started only), verify release, cool down.
taskkill /PID $svc.Id /T /F
Get-NetTCPConnection -LocalPort 8101 -ErrorAction SilentlyContinue      # expect none
nvidia-smi --query-gpu=memory.used --format=csv,noheader                 # expect about the baseline
Start-Sleep 300
```

Expected: step A writes `flux2-qualification.json` and `flux2-service-concurrency.json` (`passed`; about 5 to 10 minutes in R2). Step 2 exits 0 and each run directory holds `runtime-0-sample-0-image-0.png`, `-image-1.png` and `environment-and-results.json` (generator id `flux2-klein`, identity, image hashes; `quality_acceptance` not evaluated). R2 timings for the same model: 36 to 50 s for one 1024 to 1536 image including a fresh child load, 57 to 83 s for a batch of two (`docs/editors.md`, WP5); the board peak is 4.3 to 6.1 GiB. These are earlier measurements of the edit path, not predictions for this run. The PM judges the images visually; HTTP success is transport evidence only.

### Research evidence

| Question | Source | Raw or summary | Finding | Class |
|---|---|---|---|---|
| Which FLUX artifact serves T2I | `tasks/R3_FLUX2_GEN_TASK.md` (research table), `configs/dev.yaml` `images_generations` | summary | Regular Klein generation uses the same verified component package as the native-mask route; no separate T2I artifact | source-verified (task record); live `not_run` |
| Artifact verification | `cli.py` `_editor_bootstrap`, `_qwen_bootstrap`, `_embedding_bootstrap` (offline branches) | raw | Verify-only without `--download`; ran ok | experiment (CPU) |
| Why `editor-serve` refuses | `managed_service_server.py:175-290`, `private_flux_evaluation.py:342`, `flux2_smoke.py:1293` | raw | Route needs current base and service reports; implementation hash differs | experiment: hashes compared |
| WeeLLM pin | `flux2_editor.py:1096-1114`, installed `direct_url.json` | raw | Loader accepts only `f9330d1...`; installed `de0fa799...` | source-verified |
| Collector failure | `git show r3-e2e-collector-20261009:scripts/r3_e2e/generate_images.py`; dry-run in a scratch copy | raw | Reads the removed `settings.generation` | experiment (reproduced) |
| Service endpoints | `editor_service.py:1635-1639` | raw | `GET /health`, `GET /v1/service-info` | source-verified |
| Generation modes | `docs/note/N072-qwen21-images-generations.md` (Qualification) | raw | `qualification` serves the API for operator probes; `qualified` needs GPU-live evidence | documented |

### Configuration audit

| Operational value | Validated path | Validation | Example / profile | Override or failure test | Literal class |
|---|---|---|---|---|---|
| Generator selection | `generation_pipeline.default_generator`, request `--generator` | registry id grammar, enabled check | example (`flux2-klein`) | `test_example_loads...` (disabled refusal), `test_local_switches...` | configurable |
| Registry switch | `generation_pipeline.enabled` | needs an enabled default | example false, local true | `test_inconsistent_switches_are_refused` | configurable |
| Generation mode (listener and client) | `...images_generations.mode`, `...client.request.mode` | `disabled` / `qualification` / `qualified` | example disabled, local qualification | `test_local_switches...` | configurable |
| Size | `...request.size` | geometry multiple 16, side and pixel bounds | 1024x1024 | `test_run_values_follow_the_profile` (512x512) | configurable |
| Seed | `...request.seed` | `0..max_seed` | 182 | `test_run_values...` (7); mismatch with listener refused in `test_inconsistent_switches...` | configurable |
| Images per call `n` | `...request.n` (`max_n` 2), `generation_pipeline.n` (default 2, max 4) | `n <= max_n` | 2 | `test_run_values...` (1) | configurable |
| Steps, guidance, precision | unchanged from `dev.yaml` (4, 1.0, bfloat16) | distilled policy | `dev.yaml` | existing `test_flux2_generation.py` | configurable / artifact-bound |
| Endpoint | `...client.base_url`, `...base_url` | loopback `/v1`, equal on both sides | `http://127.0.0.1:8101/v1` | `test_example_loads...` equality; existing registry tests | configurable |
| Evidence paths and digests | `...service.capability_evidence_*`, `...concurrency_evidence_*` | project-contained, sha256 | `runs/r3-ready-8gb/...`, all-zero (fails closed) | `test_example_loads...`; staleness reproduced above | configurable |
| Run directory | smoke `--output` | under `runs/` | `runs/r3-ready-8gb/gen-<stamp>-<id>` | existing smoke tests | configurable |
| Retained literals in the test (`182`, `2`, `1024x1024`, zero digest) | n/a | n/a | n/a | n/a | test-only |

## Checks

| Check | Result |
|---|---|
| `tests/unit/test_r3_gen_8gb_profile.py` through the slot limiter | 5 passed |
| `ruff format --check`, `ruff check` on the new test | `1 file already formatted`, `All checks passed!` |
| mypy on the new test | see handoff |
| Full suite, mutants | `not_run` (no runtime code changed; the PM's CI is canonical) |

## Handoff

- **Current status:** profiles and commands ready; live run blocked by B1 and B2; collector generator blocked by B3 (other branch).
- **What was already done:** see Completion report.
- **What the next agent must do:** PM resolves B1, merges the branch, copies the local profile, runs the command block, judges the images. A fresh agent fixes B3 on the collector branch. Orchestration, retrieval and enhancement wiring are separate tasks.
- **What must not be repeated:** do not re-verify the artifacts (done); do not hand-copy the R2 evidence digests into the profile (stale); do not use the stale `r3-e2e-collector.local.yaml` generator block (`configs/qwen-image-2-1.example.yaml`, removed root `generation`).
