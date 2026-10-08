param(
    [Parameter(Mandatory=$true)][string]$ProjectRoot,
    [Parameter(Mandatory=$true)][ValidatePattern('^[0-9a-f]{40}$')][string]$ImplementationCommit,
    [Parameter(Mandatory=$true)][ValidateSet('small','base','large','giant')][ValidateScript({ $_ -cin @('small','base','large','giant') })][string]$Variant,
    [Parameter(Mandatory=$true)][ValidateSet('float32','float16','bfloat16')][ValidateScript({ $_ -cin @('float32','float16','bfloat16') })][string]$Dtype,
    [ValidateSet('true','false')][ValidateScript({ $_ -cin @('true','false') })][string]$AllowTf32,
    [Parameter(Mandatory=$true)][string]$RunWorktree,
    [Parameter(Mandatory=$true)][string]$OutputLog,
    [Parameter(Mandatory=$true)][double]$DriverTimeoutSeconds,
    [Parameter(Mandatory=$true)][ValidateRange(0, 2147483647)][int]$VisibleGpuId,
    [Parameter(Mandatory=$true)][double]$ArtifactLockTimeoutSeconds,
    [Parameter(Mandatory=$true)][double]$ArtifactStaleLockSeconds,
    [switch]$AllowDownload
)
# Invoke only in a child powershell -NoProfile -File. No caller environment/cwd changes.
$ErrorActionPreference = 'Stop'
$project = (Resolve-Path -LiteralPath $ProjectRoot).Path

function Assert-ProjectPath([string]$Candidate) {
    $full = [IO.Path]::GetFullPath($Candidate)
    if (-not $full.StartsWith($project + [IO.Path]::DirectorySeparatorChar, [StringComparison]::OrdinalIgnoreCase)) {
        throw 'Path must stay under project root'
    }
    $cursor = $full
    while ($cursor) {
        if (Test-Path -LiteralPath $cursor) {
            $entry = Get-Item -LiteralPath $cursor -Force
            if (($entry.Attributes -band [IO.FileAttributes]::ReparsePoint) -ne 0) {
                throw 'Project path must not contain a link or junction'
            }
        }
        $parent = Split-Path -Parent $cursor
        if ($parent -eq $cursor) { break }
        $cursor = $parent
    }
    return $full
}

$logPath = Assert-ProjectPath $OutputLog
$evidenceRoot = Join-Path $project '.tmp'
if (-not $logPath.StartsWith($evidenceRoot + [IO.Path]::DirectorySeparatorChar, [StringComparison]::OrdinalIgnoreCase)) {
    throw 'PM log must be under project .tmp'
}
New-Item -ItemType Directory -Force (Split-Path -Parent $logPath) | Out-Null
# Safety-bound publication: an existing log is never opened or truncated.
$logHandle = [IO.File]::Open($logPath, [IO.FileMode]::CreateNew, [IO.FileAccess]::Write, [IO.FileShare]::Read)
$writer = New-Object IO.StreamWriter($logHandle, (New-Object Text.UTF8Encoding($false)))
$writer.AutoFlush = $true
$stage = 'setup'
$gpuWt = $RunWorktree
$exitCode = 1
$runExit = $null

function Write-PmLog([object]$Line) {
    $text = [string]$Line
    $writer.WriteLine($text)
    Write-Output $text
}

function Invoke-Python([string]$Entry, [string[]]$Arguments) {
    # -I excludes PYTHONPATH, user site, cwd and script-dir import precedence.
    # The stdlib launcher verifies entrypoint/verifier/PS1 blobs before project import.
    $savedPreference = $ErrorActionPreference
    try {
        $ErrorActionPreference = 'Continue'
        & $py -I -B $launcher --code-root $gpuWt --implementation-commit $ImplementationCommit --powershell-path $PSCommandPath --entrypoint $Entry -- @Arguments 2>&1 | ForEach-Object { Write-PmLog $_ }
        $script:ChildExit = $LASTEXITCODE
    }
    finally { $ErrorActionPreference = $savedPreference }
}

try {
    Write-PmLog ('PM variant: ' + $Variant + '; dtype: ' + $Dtype + '; commit: ' + $ImplementationCommit)
    $gpuWt = Assert-ProjectPath $gpuWt
    $expectedParent = [IO.Path]::GetFullPath((Join-Path $project '.tmp/worktrees'))
    if ([IO.Path]::GetDirectoryName($gpuWt) -ne $expectedParent -or -not $gpuWt.EndsWith('-' + $Variant + '-' + $Dtype)) {
        throw 'GPU worktree must be direct project-local and end with the selected variant and dtype'
    }
    if (-not [IO.Path]::GetFileNameWithoutExtension($logPath).Contains('-' + $Variant + '-' + $Dtype + '-')) {
        throw 'PM log name must include the selected variant and dtype'
    }
    foreach ($seconds in @($DriverTimeoutSeconds, $ArtifactLockTimeoutSeconds, $ArtifactStaleLockSeconds)) {
        if ([double]::IsNaN($seconds) -or [double]::IsInfinity($seconds) -or $seconds -le 0) {
            throw 'Timeouts must be positive finite seconds'
        }
    }
    if (Test-Path -LiteralPath $gpuWt) { throw 'New GPU worktree must not already exist' }
    $sourceWt = Join-Path $project '.tmp/worktrees/r3-bounded-drift'
    $py = Join-Path $project '.venv/Scripts/python.exe'
    $savedPreference = $ErrorActionPreference
    try {
        $ErrorActionPreference = 'Continue'
        git -C $project worktree add --detach $gpuWt $ImplementationCommit 2>&1 | ForEach-Object { Write-PmLog $_ }
        $gitExit = $LASTEXITCODE
    }
    finally { $ErrorActionPreference = $savedPreference }
    if ($gitExit -ne 0) { throw 'Clean detached run worktree creation failed' }
    foreach ($relative in @(
        '.tmp/calibration/r3p-n4-pilot-cpu-freeze-20261008.json',
        '.tmp/calibration/r3p-n4-cpu-profile-20261008.json'
    )) {
        $destination = Join-Path $gpuWt $relative
        New-Item -ItemType Directory -Force (Split-Path -Parent $destination) | Out-Null
        Copy-Item -LiteralPath (Join-Path $sourceWt $relative) -Destination $destination
    }
    Set-Location -LiteralPath $gpuWt
    $env:PYTHONNOUSERSITE = '1'
    $env:PYTHONDONTWRITEBYTECODE = '1'
    $env:CUDA_VISIBLE_DEVICES = [string]$VisibleGpuId
    $env:HF_HUB_OFFLINE = '1'
    $env:TRANSFORMERS_OFFLINE = '1'
    $env:HF_HOME = Join-Path $gpuWt '.cache/huggingface'
    $env:HF_HUB_CACHE = Join-Path $gpuWt '.cache/huggingface/hub'
    $env:HF_XET_CACHE = Join-Path $gpuWt '.cache/huggingface/xet'
    $env:TORCH_HOME = Join-Path $gpuWt '.cache/torch'
    $env:TEMP = Join-Path $gpuWt '.tmp/n4var/temp'
    $env:TMP = $env:TEMP
    New-Item -ItemType Directory -Force $env:TEMP | Out-Null
    $launcher = Join-Path $gpuWt 'scripts/n4_isolated_launch.py'
    $gpuProfile = 'configs/evaluation/r3-n4-gpu-' + $Variant + '.json'
    $profileData = Get-Content -Raw -LiteralPath $gpuProfile | ConvertFrom-Json
    if ($profileData.model_variant -cne $Variant) { throw 'Selected profile variant mismatch' }
    $profileBytes = [Text.Encoding]::UTF8.GetBytes(([IO.File]::ReadAllText((Join-Path $gpuWt $gpuProfile))).Replace("`r`n", "`n"))
    $sha = [Security.Cryptography.SHA256]::Create()
    try { $profileSha = ([BitConverter]::ToString($sha.ComputeHash($profileBytes))).Replace('-', '').ToLowerInvariant() }
    finally { $sha.Dispose() }
    $prefix = '.tmp/calibration/r3p-n4-gpu-' + $Variant + '-' + $Dtype + '-variants'
    $precisionArguments = @('--dtype', $Dtype)
    if ($AllowTf32) { $precisionArguments += @('--allow-tf32', $AllowTf32) }
    $freeze = $prefix + '-freeze.json'
    $reportPath = $prefix + '-report.json'
    $stage = 'artifact_bootstrap'
    $bootstrapArguments = @('--project-root', $project, '--code-root', $gpuWt,
        '--manifest', $profileData.model_manifest, '--manifest-sha256', $profileData.model_manifest_sha256,
        '--variant', $Variant, '--lock-timeout-seconds', [string]$ArtifactLockTimeoutSeconds,
        '--stale-lock-seconds', [string]$ArtifactStaleLockSeconds)
    try {
        if ($AllowDownload) {
            $env:HF_HUB_OFFLINE = '0'
            $env:TRANSFORMERS_OFFLINE = '0'
            $bootstrapArguments += '--allow-download'
        }
        Invoke-Python 'bootstrap' $bootstrapArguments
        if ($ChildExit -ne 0) { throw 'Pinned artifact bootstrap refused; stop' }
    }
    finally {
        $env:HF_HUB_OFFLINE = '1'
        $env:TRANSFORMERS_OFFLINE = '1'
    }
    $stage = 'seal'
    Invoke-Python 'comparison' (@('seal', '--project-root', $project, '--code-root', $gpuWt,
        '--implementation-commit', $ImplementationCommit,
        '--primary-freeze', '.tmp/calibration/r3p-n4-pilot-cpu-freeze-20261008.json',
        '--primary-freeze-sha256', 'bdb921d9538eeb98c5086dda3548428ad589c999b9837f61b516b1be645ab2b7',
        '--primary-profile', '.tmp/calibration/r3p-n4-cpu-profile-20261008.json',
        '--profile', $gpuProfile, '--profile-sha256', $profileSha, '--output', $freeze) + $precisionArguments)
    if ($ChildExit -ne 0) { throw 'GPU seal refused; stop' }
    $freezeSha = (Get-FileHash -LiteralPath $freeze -Algorithm SHA256).Hash.ToLowerInvariant()
    $stage = 'run'
    Invoke-Python 'comparison' (@('run', '--project-root', $project, '--code-root', $gpuWt,
        '--implementation-commit', $ImplementationCommit, '--freeze', $freeze,
        '--freeze-sha256', $freezeSha, '--profile', $gpuProfile, '--profile-sha256', $profileSha,
        '--driver-timeout-seconds', [string]$DriverTimeoutSeconds, '--output', $reportPath) + $precisionArguments)
    $runExit = $ChildExit
    # Deliberately after Python exits, including a failed or interrupted run.
    $stage = 'post_exit'
    $savedPreference = $ErrorActionPreference
    try {
        $ErrorActionPreference = 'Continue'
        $processMemory = @(nvidia-smi --query-compute-apps=pid,used_memory --format=csv,noheader,nounits 2>&1)
        $smiExit = $LASTEXITCODE
    }
    finally { $ErrorActionPreference = $savedPreference }
    Write-PmLog 'PM post-exit command: nvidia-smi --query-compute-apps=pid,used_memory --format=csv,noheader,nounits'
    Write-PmLog ('PM Python exit code: ' + $runExit)
    Write-PmLog ('PM post-exit nvidia-smi exit code: ' + $smiExit)
    $processMemory | ForEach-Object { Write-PmLog $_ }
    if ($smiExit -ne 0) { throw 'Post-exit process memory unavailable; stop' }
    foreach ($line in $processMemory) {
        if ($line -notmatch '^\s*\d+\s*,\s*0\s*$' -and ([string]$line).Trim() -ne '') {
            throw 'Post-exit process memory remains or is unmeasurable; stop'
        }
    }
    Write-PmLog 'PM post-exit no process memory: PASS'
    if ($runExit -ne 0) { throw 'GPU release/run failed; preserve evidence and stop' }
    $stage = 'verify'
    Invoke-Python 'verify' @($freeze, $reportPath)
    if ($ChildExit -ne 0) { throw 'Post-run binding/release verification failed; stop' }
    $exitCode = 0
}
catch {
    Write-PmLog ('PM failure at ' + $stage + ': ' + $_.Exception.Message)
    $failure = @{
        schema_version = 'n4-pm-failure-v1'; status = 'setup_failed'; stage = $stage
        variant = $Variant; implementation_commit = $ImplementationCommit; worktree = $gpuWt
        dtype = $Dtype; allow_tf32_override = $AllowTf32
        worktree_retained = (Test-Path -LiteralPath $gpuWt); model_loaded = $false
        python_run_exit = $runExit; output_log = $logPath; reason = $_.Exception.Message
    }
    if ($stage -in @('run', 'post_exit', 'verify')) {
        $failure.status = 'run_or_postflight_failed'
        $failure.model_loaded = $null
    }
    $failurePath = Assert-ProjectPath ($logPath + '.failure.json')
    $failureHandle = [IO.File]::Open($failurePath, [IO.FileMode]::CreateNew, [IO.FileAccess]::Write, [IO.FileShare]::Read)
    $failureWriter = New-Object IO.StreamWriter($failureHandle, (New-Object Text.UTF8Encoding($false)))
    try { $failureWriter.WriteLine(($failure | ConvertTo-Json -Depth 8)) }
    finally { $failureWriter.Dispose() }
    if ($null -ne $runExit -and $runExit -ne 0) { $exitCode = $runExit }
}
finally { $writer.Dispose() }
exit $exitCode
