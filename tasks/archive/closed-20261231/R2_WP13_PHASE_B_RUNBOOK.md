> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R2 WP13 phase B: executable Qwen comparison

Run from `D:\Project_github\Enhance_Diffusion_model_pipeline` after transferring phase A files from the WP13 worktree. The runner is `scripts/wp13_qwen_live.py`; it uses the real managed llama.cpp Qwen planner, refuses Gemini routes, permits at most one Qwen repair, and stops its owned runtime after each case. It writes an application-bound `planner-run-wp13-v1.json`, per-case segments and spans, attempt metadata, and `nvidia-smi` snapshots. The scorer is `scripts/wp13_planner_score.py`. CPU tests use test doubles; no phase B live result exists yet.

Held-out SHA-256 is frozen at `2813e95fd95e2974b2e01b88220e32fd7f9ab5120e17a4fd03ecaa891cd05aef`. The Attempt 3 SHA chain and annotation correction are in the task file; no further correction is permitted in phase B. Tuning gold is `tests/fixtures/planner_tuning_wp13.json` (five WP9 cases, freely inspectable). Only pass each fixture's `prompt`, `format`, and optional `source` to Qwen; the runner does this. The scorer reads gold afterward. Held-out uses identical neutral 64x64 image bytes in every arm; tuning uses the recorded source paths. The runner refuses a changed held-out SHA, duplicate label, or second held-out run for a revision. Every held-out invocation reserves its revision and fixture hash atomically in the fixed, path-validated `runs/wp13/heldout-registry.json` before GPU probes or model work. A failed/interrupted invocation consumes its arm across every output root: never delete its registry entry or manifest, or retry held-out. A leftover registry lock or staging file fails closed and requires review; it is not permission to repeat an arm.

**PM decision approved by the user (decision 86):** `effective_complete` requires ledger status complete, no blocking issue codes, consistent status/issues, all mandatory gold covered, and every entity/attribute/count excerpt within the configured limit. Inventions do not affect it. `strict_complete` additionally requires zero invented and zero duplicate items. Decision 57 selects using effective completion, then strict completion, then fewer inventions, then fewer duplicates; C precedes X only if all these tie. This tie-break is fixed before held-out inspection. Both metrics and both extra-item counts are reported.

Exact kind, source segment and span (or a documented alternative) establish gold coverage. Bindings the ledger cannot express stay visible as `unscorable`, without making matched gold missing. Expressible `depends_on` participants are checked even when the remaining participants are unscorable. This does not certify semantic attachment outside the ledger's structural capability.

`tags-portrait` and `json-nested-escaped` remain `deterministic_path` controls. Reports separate their results; top-level comparison counts/rates and `total_cases` exclude them (held-out denominator 10, tuning 5), while `all_cases` includes them. The runner records `qwen_call_count`, `complete_without_qwen` and `path_check`; an unexpected complete result without Qwen fails the run. Scorer `comparison_valid=False` also blocks selection for such a Qwen-path record.

Every GPU-live arm requires a successful nonempty `nvidia-smi` preflight. After runtime cleanup, each GPU's used memory must be at most its baseline plus **64 MiB**, allowing small driver-accounting fluctuations; lower memory is accepted. The required `--gpu-memory-tolerance-mib` is validated and recorded without a hidden default. Missing/malformed evidence, changed topology or excess memory fails the manifest and command. Never increase the tolerance to hide a leak or retry held-out on a failed arm.

## Preparation and CPU gate

Copy the worktree's tracked script, fixtures, tests and task files by the PM's normal integration workflow. Preserve the two ignored patches at the shown worktree paths or copy them into another project-local ignored directory. Verify the C patch SHA-256 `9f32c2be97e867dd7c32aaa5efa7d5b306f01b18a906e5d4ce44d232a8d84c64` and X `c177d9e7e3ec1b58cbc42637c71f669df0cb20884e70c264e0e946bc552df60a`. C retains the original `car next to a tree` relation; its five units are permitted for a relation. X contains no illustration.

```powershell
$ErrorActionPreference = 'Stop'
Set-Location 'D:\Project_github\Enhance_Diffusion_model_pipeline'
$py = 'D:\Project_github\Enhance_Diffusion_model_pipeline\.venv\Scripts\python.exe'
$heldout = 'tests/fixtures/planner_heldout_wp13.json'
$tuning = 'tests/fixtures/planner_tuning_wp13.json'
$root = 'runs/wp13-planner'
$patchC = '.tmp/worktrees/wp13/.tmp/wp13/candidate-C.patch'
$patchX = '.tmp/worktrees/wp13/.tmp/wp13/candidate-X.patch'
New-Item -ItemType Directory -Force .tmp\codex-tmp, $root | Out-Null
function Invoke-ProjectPython {
    $env:TMP = (Resolve-Path .tmp\codex-tmp).Path
    $env:TEMP = $env:TMP
    $env:PYTHONPATH = (Resolve-Path src).Path
    & $py @args
    if ($LASTEXITCODE -ne 0) { throw "Python exit code $LASTEXITCODE" }
}
function Invoke-Git {
    & git @args
    if ($LASTEXITCODE -ne 0) { throw "git exit code $LASTEXITCODE" }
}
function Show-Gpu {
    & nvidia-smi --query-gpu=index,name,memory.used,memory.total --format=csv
    if ($LASTEXITCODE -ne 0) { throw "nvidia-smi exit code $LASTEXITCODE" }
}
function Assert-FrozenHashes {
    $frozen = @(
        @($heldout, '2813e95fd95e2974b2e01b88220e32fd7f9ab5120e17a4fd03ecaa891cd05aef'),
        @($tuning, '79267aa77ecaa10b37d693f6bcd8931f9d09482bda2bca4717e94302b36ff0ea'),
        @($patchC, '9f32c2be97e867dd7c32aaa5efa7d5b306f01b18a906e5d4ce44d232a8d84c64'),
        @($patchX, 'c177d9e7e3ec1b58cbc42637c71f669df0cb20884e70c264e0e946bc552df60a')
    )
    foreach ($artifact in $frozen) {
        if ((Get-FileHash -LiteralPath $artifact[0] -Algorithm SHA256 -ErrorAction Stop).Hash.ToLowerInvariant() -ne $artifact[1]) {
            throw "Frozen SHA-256 mismatch: $($artifact[0])"
        }
    }
}
Assert-FrozenHashes
Invoke-Git apply --check $patchC
Invoke-Git apply --check $patchX
Invoke-ProjectPython -m pytest -q tests/unit/test_requirement_planner.py tests/unit/test_requirement_ledger.py tests/unit/test_prompt_segments.py tests/unit/test_wp13_planner_score.py tests/unit/test_wp13_qwen_live.py tests/unit/test_wp13_runbook.py tests/unit/test_wp10_requalification_script.py
Show-Gpu
```

Before each live arm, confirm the requested Qwen GGUF, projector, pinned llama.cpp runtime, local manifests, GPU lease, and available VRAM from the generated profile. Use the same seed `73` for every arm; all other sampling settings come from the current `configs/dev.yaml`. No historical WP9/WP10 `.local.yaml` profile may be reused. The configured planner timeout is below decision 53's 15-minute per-call ceiling; no diffusion generation step occurs in these planner calls. Record any missing prerequisite as `not_run`, not as a model failure.

## 1. Baseline V09 on tuning

Confirm `PLANNER_PROMPT_REVISION` is `REQUIREMENT_LEDGER_V09` and no patch is applied.

```powershell
Invoke-ProjectPython scripts/wp13_qwen_live.py profile --base configs/dev.yaml --label v09-tune --seed 73 --output-root $root
Invoke-ProjectPython scripts/wp13_qwen_live.py run --config configs/evaluation/wp13-v09-tune.local.yaml --cases $tuning --label v09-tune --output-root $root --gpu-memory-tolerance-mib 64 --confirm-live
Invoke-ProjectPython scripts/wp13_planner_score.py --gold $tuning --run $root/v09-tune/planner-run-wp13-v1.json --output $root/v09-tune/score.json
```

## 2. C and X on tuning

Apply one candidate, run, and reverse it in `finally` before starting the next. Every native failure stops the step; do not continue after failure. Do not edit source manually.

```powershell
Invoke-Git apply $patchC
try {
    Invoke-ProjectPython scripts/wp13_qwen_live.py profile --base configs/dev.yaml --label v10c-tune --seed 73 --output-root $root
    Invoke-ProjectPython scripts/wp13_qwen_live.py run --config configs/evaluation/wp13-v10c-tune.local.yaml --cases $tuning --label v10c-tune --output-root $root --gpu-memory-tolerance-mib 64 --confirm-live
    Invoke-ProjectPython scripts/wp13_planner_score.py --gold $tuning --run $root/v10c-tune/planner-run-wp13-v1.json --output $root/v10c-tune/score.json
} finally { Invoke-Git apply -R $patchC }
Invoke-Git apply $patchX
try {
    Invoke-ProjectPython scripts/wp13_qwen_live.py profile --base configs/dev.yaml --label v10x-tune --seed 73 --output-root $root
    Invoke-ProjectPython scripts/wp13_qwen_live.py run --config configs/evaluation/wp13-v10x-tune.local.yaml --cases $tuning --label v10x-tune --output-root $root --gpu-memory-tolerance-mib 64 --confirm-live
    Invoke-ProjectPython scripts/wp13_planner_score.py --gold $tuning --run $root/v10x-tune/planner-run-wp13-v1.json --output $root/v10x-tune/score.json
} finally { Invoke-Git apply -R $patchX }
```

Select from tuning only. Both vi-mug and zh-mug must be `effective_complete`; English, structured and control cases must not regress from V09. Require `comparison_valid=True` and passing run manifests for all three arms. `complete_but_omits_gold` fails coverage; `unscorable_bindings` alone does not. Rank eligible candidates by effective count, strict count, fewer inventions, fewer duplicates, then C before X. Record this decision before viewing held-out. If neither qualifies, retain V09 and stop before held-out. Report repair use separately.

## 3. Held-out once for winner, once for V09

Compute and freeze `$winner` from tuning below. Run the selected candidate once. The runner refuses a second held-out invocation for its revision even under a different label. Use a fresh V09 profile and run V09 once. Keep both results regardless of outcome.

```powershell
$baseline = Get-Content -Raw "$root/v09-tune/score.json" | ConvertFrom-Json
if (-not $baseline.comparison_valid) { throw 'Invalid baseline Qwen evidence' }
foreach ($label in @('v09-tune', 'v10c-tune', 'v10x-tune')) {
    $manifest = Get-Content -Raw "$root/$label/run-manifest.json" | ConvertFrom-Json
    if ($manifest.status -ne 'passed') { throw "Failed tuning manifest: $label" }
}
$eligible = @(foreach ($label in @('v10c', 'v10x')) {
    $score = Get-Content -Raw "$root/$label-tune/score.json" | ConvertFrom-Json
    $complete = @($score.cases | Where-Object { $_.effective_complete } | ForEach-Object { $_.id })
    $regressions = @($baseline.cases | Where-Object { $_.comparison_eligible -and $_.effective_complete -and $_.id -notin $complete })
    if ($score.comparison_valid -and 'vi-mug' -in $complete -and 'zh-mug' -in $complete -and $regressions.Count -eq 0) {
        [pscustomobject]@{ label=$label; effective=$score.effective_complete_cases; strict=$score.strict_complete_cases; invented=$score.invented_count; duplicates=$score.duplicate_count }
    }
})
if ($eligible.Count -eq 0) { throw 'No candidate qualifies: retain V09; do not invoke held-out' }
$selected = $eligible | Sort-Object @{Expression='effective';Descending=$true}, @{Expression='strict';Descending=$true}, invented, duplicates, label | Select-Object -First 1
if (Test-Path "$root/tuning-selection.json") { throw 'Tuning selection already frozen' }
$selected | ConvertTo-Json | Set-Content -Encoding UTF8 "$root/tuning-selection.json"
$winner = $selected.label
$winnerPatch = if ($winner -eq 'v10c') { $patchC } elseif ($winner -eq 'v10x') { $patchX } else { throw 'Invalid winner' }
$winnerLabel = "$winner-heldout"
Assert-FrozenHashes
Invoke-Git apply $winnerPatch
try {
    Invoke-ProjectPython scripts/wp13_qwen_live.py profile --base configs/dev.yaml --label $winnerLabel --seed 73 --output-root $root
    Invoke-ProjectPython scripts/wp13_qwen_live.py run --config "configs/evaluation/wp13-$winnerLabel.local.yaml" --cases $heldout --label $winnerLabel --output-root $root --gpu-memory-tolerance-mib 64 --confirm-live
    Invoke-ProjectPython scripts/wp13_planner_score.py --gold $heldout --run "$root/$winnerLabel/planner-run-wp13-v1.json" --output "$root/$winnerLabel/score.json"
} finally { Invoke-Git apply -R $winnerPatch }
Invoke-ProjectPython scripts/wp13_qwen_live.py profile --base configs/dev.yaml --label v09-heldout --seed 73 --output-root $root
Invoke-ProjectPython scripts/wp13_qwen_live.py run --config configs/evaluation/wp13-v09-heldout.local.yaml --cases $heldout --label v09-heldout --output-root $root --gpu-memory-tolerance-mib 64 --confirm-live
Invoke-ProjectPython scripts/wp13_planner_score.py --gold $heldout --run $root/v09-heldout/planner-run-wp13-v1.json --output $root/v09-heldout/score.json
Assert-FrozenHashes
Show-Gpu
```

Adopt the winner only if all tuning gates hold, both held-out manifests pass, both scores have `comparison_valid=True`, both denominators are 10, and its held-out `effective_complete_rate` is at least V09's. Otherwise keep V09. Report a clear held-out versus tuning gap as possible overfitting. Do not use held-out to choose between C and X or revise the fixture. Reapply the selected patch on adoption before WP10 so its manifest hashes the actual final revision:

```powershell
$candidateHeldout = Get-Content -Raw "$root/$winnerLabel/score.json" | ConvertFrom-Json
$baselineHeldout = Get-Content -Raw "$root/v09-heldout/score.json" | ConvertFrom-Json
foreach ($label in @($winnerLabel, 'v09-heldout')) {
    $manifest = Get-Content -Raw "$root/$label/run-manifest.json" | ConvertFrom-Json
    if ($manifest.status -ne 'passed') { throw "Failed held-out manifest: $label" }
}
if (-not $candidateHeldout.comparison_valid -or -not $baselineHeldout.comparison_valid) { throw 'Invalid Qwen evidence' }
if ($candidateHeldout.total_cases -ne 10 -or $baselineHeldout.total_cases -ne 10) { throw 'Invalid denominator' }
if ($candidateHeldout.effective_complete_rate -ge $baselineHeldout.effective_complete_rate) { Invoke-Git apply $winnerPatch }
```

## 4. New WP10 manifest

Once the final planner revision is fixed, use the existing recorded WP10 job and WP11 SDXL artifact paths below (verified present in the main checkout during phase A). They supply stored context to new live calls, not a new durable execution authorization; do not silently rebind historical settings hashes. The driver checks stored image digests. The new WP10 manifest hashes `requirement_planner.py`, `prompt_segments.py`, and `requirement_ledger.py`; old evidence is stale when planner bytes change.

```powershell
Invoke-ProjectPython scripts/wp10_vlm_live_requalification.py profile --base configs/dev.yaml --label wp13-final --output-root runs/wp13-vlm-requalification --thinking off
Invoke-ProjectPython scripts/wp10_vlm_live_requalification.py stages --config configs/evaluation/wp10-wp13-final.local.yaml --label wp13-final --job-dir runs/corrections/r2-tags-mug-20260925044605 --authorization runs/corrections/r2-tags-mug-20260925044605/reviewed_authorization-b13e90bf2da9d6dcdb990b002b709496e968c69f3d48cc8b1fee46f494c5ada7.blob --verifier-dir runs/r2-wp11-live/sdxl-tags-mug --output-root runs/wp13-vlm-requalification --gpu-sample-seconds 0.5 --confirm-live
Invoke-ProjectPython scripts/wp10_vlm_live_requalification.py manifest --output-root runs/wp13-vlm-requalification --profile configs/evaluation/wp10-wp13-final.local.yaml --evidence-class gpu_live
```

The WP12-B2f GPU re-run is a separate task, run after this runbook completes; see `tasks/R2_WP12_B2F_TASK.md`.
