> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R2 WP13 Phase C1: candidate D tuning addendum

This addendum reuses the Phase B runbook's `Invoke-ProjectPython`, `Invoke-Git`, `Show-Gpu`, frozen-hash gate, GPU cleanup gate, and effective-first selection rule. D is the only new candidate; its comparator is the existing V09 tuning result under `runs/wp13-planner-a2/v09-tune`. The five-case tuning fixture is the only case input to the runner. The held-out path appears solely in the frozen-hash gate. Do not execute the Phase B held-out or WP10 steps.

Candidate D is frozen at `.tmp/wp13/candidate-D.patch`, SHA-256 `455d041fec65a7c4a99eee22b1bfc3bdce78ae7ccaf0399d0f9a7a25dca72896`. It changes `requirement_planner.py` and the planner prompt assertions in `test_requirement_planner.py`. The test change follows the revision and example contract; wire, ledger, and scorer are unchanged. D requests standalone exact-span entity heads, attributes, and counts. The current wire cannot send `depends_on` and the ledger cannot infer it for a standalone attribute; the scorer reports the binding `unscorable` under decision 86.

## Preparation and frozen hashes

Use the same PowerShell helper semantics and project-local `.venv` as Phase B. Set `TMP` and `TEMP` to `.tmp/codex-tmp` before **every** Python command. Fail on every nonzero native exit. `Assert-FrozenHashes` is the only operation here that reads held-out bytes; it computes a hash and does not inspect content.

```powershell
$ErrorActionPreference = 'Stop'
Set-Location 'D:\Project_github\Enhance_Diffusion_model_pipeline'
$py = '.venv\Scripts\python.exe'
$root = 'runs/wp13-planner-a2'
$heldout = 'tests/fixtures/planner_heldout_wp13.json'
$tuning = 'tests/fixtures/planner_tuning_wp13.json'
$patchC = '.tmp/worktrees/wp13/.tmp/wp13/candidate-C.patch'
$patchX = '.tmp/worktrees/wp13/.tmp/wp13/candidate-X.patch'
$patchD = '.tmp/wp13/candidate-D.patch'
$v09score = "$root/v09-tune/score.json"
$v09manifest = "$root/v09-tune/run-manifest.json"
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
        @($patchX, 'c177d9e7e3ec1b58cbc42637c71f669df0cb20884e70c264e0e946bc552df60a'),
        @($patchD, '455d041fec65a7c4a99eee22b1bfc3bdce78ae7ccaf0399d0f9a7a25dca72896'),
        @($v09score, '94b3b380b035889d69f5a5f03b7703b7cb55153bed10a49a9d5694af4092d1bd'),
        @($v09manifest, 'b8df6d5b72c3b75525fdf9f36bb2df8472621c97d14ee2ef3b862dc47e779ff0')
    )
    foreach ($artifact in $frozen) {
        if ((Get-FileHash -LiteralPath $artifact[0] -Algorithm SHA256 -ErrorAction Stop).Hash.ToLowerInvariant() -ne $artifact[1]) {
            throw "Frozen SHA-256 mismatch: $($artifact[0])"
        }
    }
}
Assert-FrozenHashes
Invoke-Git apply --check $patchD
Show-Gpu
```

## CPU gate and one tuning arm

Run the focused planner, ledger, segment, and Phase C frozen-hash tests while D is applied. Reverse the patch in `finally`; confirm both patched files match the baseline afterward. Before live work, confirm the pinned GGUF, projector, llama.cpp manifest, GPU lease, and free VRAM using the Phase B gate. Use the fresh dev-derived profile with seed 73. The runner is Qwen-only, refuses Gemini fallback, records before/after GPU memory, and enforces the explicit 64 MiB tolerance.

```powershell
Invoke-Git apply $patchD
try {
    Invoke-ProjectPython -m pytest -q -p no:cacheprovider -o addopts= --basetemp=.tmp/wp13/pytest-d-cpu-2 tests/unit/test_requirement_planner.py tests/unit/test_requirement_ledger.py tests/unit/test_prompt_segments.py tests/unit/test_wp13_phase_c_runbook.py
} finally { Invoke-Git apply -R $patchD }
Invoke-Git diff --exit-code -- src/image_correction/requirement_planner.py tests/unit/test_requirement_planner.py

Invoke-Git apply $patchD
try {
    Invoke-ProjectPython scripts/wp13_qwen_live.py profile --base configs/dev.yaml --label v10d-tune --seed 73 --output-root $root
    Invoke-ProjectPython scripts/wp13_qwen_live.py run --config configs/evaluation/wp13-v10d-tune.local.yaml --cases $tuning --label v10d-tune --output-root $root --gpu-memory-tolerance-mib 64 --confirm-live
    Invoke-ProjectPython scripts/wp13_planner_score.py --gold $tuning --run $root/v10d-tune/planner-run-wp13-v1.json --output $root/v10d-tune/score.json
} finally { Invoke-Git apply -R $patchD }
Invoke-Git diff --exit-code -- src/image_correction/requirement_planner.py tests/unit/test_requirement_planner.py
Show-Gpu
```

## Selection and stop

Read only V09 and D tuning scores and manifests. Require both manifests `passed`, both `comparison_valid`, D's `vi-mug` and `zh-mug` `effective_complete`, and no per-case effective-completion regression relative to V09. `unscorable_bindings` alone does not fail coverage. If eligible, select D using the Phase B ordering: more effective, then more strict, then fewer inventions, then fewer duplicates. D is the sole new candidate, so the final C/X tie-break cannot apply. Create `runs/wp13-planner-a2/tuning-selection-phaseC.json` exactly once: D's selected row or `{"selected":null,"reason":"..."}`. Preserve failed evidence and report the failure reason. Stop. The PM decides any later held-out or WP10 work.
