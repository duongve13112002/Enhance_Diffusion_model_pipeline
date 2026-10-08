param(
    [Parameter(Mandatory=$true)][string]$ProjectRoot,
    [Parameter(Mandatory=$true)][ValidatePattern('^[0-9a-f]{40}$')][string]$ImplementationCommit,
    [Parameter(Mandatory=$true)][string]$RunWorktree,
    [Parameter(Mandatory=$true)][double]$DriverTimeoutSeconds,
    [Parameter(Mandatory=$true)][ValidateRange(0, 2147483647)][int]$VisibleGpuId
)
# Invoke only in a child powershell -NoProfile -File. No caller environment/cwd changes.
$ErrorActionPreference = 'Stop'
$project = (Resolve-Path -LiteralPath $ProjectRoot).Path
$sourceWt = Join-Path $project '.tmp/worktrees/r3-bounded-drift'
$gpuWt = [IO.Path]::GetFullPath($RunWorktree)
$expectedParent = [IO.Path]::GetFullPath((Join-Path $project '.tmp/worktrees'))
if ([IO.Path]::GetDirectoryName($gpuWt) -ne $expectedParent) { throw 'GPU worktree must be a direct project-local worktree' }
$checkDirectory = $expectedParent
while ($checkDirectory) {
    $entry = Get-Item -LiteralPath $checkDirectory -Force
    if (($entry.Attributes -band [IO.FileAttributes]::ReparsePoint) -ne 0) {
        throw 'Project/worktree parent must not contain a link or junction'
    }
    $parentDirectory = Split-Path -Parent $checkDirectory
    if ($parentDirectory -eq $checkDirectory) { break }
    $checkDirectory = $parentDirectory
}
if (Test-Path -LiteralPath $gpuWt) { throw 'New GPU worktree must not already exist' }
$py = Join-Path $project '.venv/Scripts/python.exe'
git -C $project worktree add --detach $gpuWt $ImplementationCommit
if ($LASTEXITCODE -ne 0) { throw 'Clean detached run worktree creation failed' }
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
$env:PYTHONPATH = ($gpuWt.Replace('\', '/') + '/src')
$env:CUDA_VISIBLE_DEVICES = [string]$VisibleGpuId
$env:HF_HUB_OFFLINE = '1'
$env:TRANSFORMERS_OFFLINE = '1'
$env:HF_HOME = Join-Path $gpuWt '.cache/huggingface'
$env:TORCH_HOME = Join-Path $gpuWt '.cache/torch'
$env:TEMP = Join-Path $gpuWt '.tmp/n4fix2/temp'
$env:TMP = $env:TEMP
New-Item -ItemType Directory -Force $env:TEMP | Out-Null
$gpuProfile = 'configs/evaluation/r3-n4-gpu-small.json'
$profileSha = & $py -B -c "import hashlib,pathlib; print(hashlib.sha256(pathlib.Path('$gpuProfile').read_bytes().replace(b'\r\n',b'\n')).hexdigest())"
if ($LASTEXITCODE -ne 0) { throw 'Committed LF profile hash failed' }
$freeze = '.tmp/calibration/r3p-n4-gpu-small-releasefix2-freeze-20261008.json'
$reportPath = '.tmp/calibration/r3p-n4-gpu-small-releasefix2-report-20261008.json'
& $py -B scripts/n4_gpu_comparison.py seal --project-root $project --code-root $gpuWt --implementation-commit $ImplementationCommit --primary-freeze .tmp/calibration/r3p-n4-pilot-cpu-freeze-20261008.json --primary-freeze-sha256 bdb921d9538eeb98c5086dda3548428ad589c999b9837f61b516b1be645ab2b7 --primary-profile .tmp/calibration/r3p-n4-cpu-profile-20261008.json --profile $gpuProfile --profile-sha256 $profileSha --output $freeze
if ($LASTEXITCODE -ne 0) { throw 'GPU seal refused; stop' }
$freezeSha = (Get-FileHash -LiteralPath $freeze -Algorithm SHA256).Hash.ToLowerInvariant()
& $py -B scripts/n4_gpu_comparison.py run --project-root $project --code-root $gpuWt --implementation-commit $ImplementationCommit --freeze $freeze --freeze-sha256 $freezeSha --profile $gpuProfile --profile-sha256 $profileSha --driver-timeout-seconds $DriverTimeoutSeconds --output $reportPath
$runExit = $LASTEXITCODE
# This command is deliberately after the Python process has exited, even on failure.
$processMemory = @(nvidia-smi --query-compute-apps=pid,used_memory --format=csv,noheader,nounits)
$smiExit = $LASTEXITCODE
Write-Output ('PM post-exit command: nvidia-smi --query-compute-apps=pid,used_memory --format=csv,noheader,nounits')
Write-Output ('PM Python exit code: ' + $runExit)
Write-Output ('PM post-exit nvidia-smi exit code: ' + $smiExit)
$processMemory | Write-Output
if ($smiExit -ne 0) { throw 'Post-exit process memory unavailable; stop' }
foreach ($line in $processMemory) {
    if ($line -notmatch '^\s*\d+\s*,\s*0\s*$' -and $line.Trim() -ne '') {
        throw 'Post-exit process memory remains or is unmeasurable; stop'
    }
}
Write-Output 'PM post-exit no process memory: PASS'
if ($runExit -ne 0) { throw 'GPU release/run failed; preserve evidence and stop' }
@'
import hashlib, json
from pathlib import Path
root = Path.cwd()
seal = json.loads((root / '.tmp/calibration/r3p-n4-gpu-small-releasefix2-freeze-20261008.json').read_bytes())
report = json.loads((root / '.tmp/calibration/r3p-n4-gpu-small-releasefix2-report-20261008.json').read_bytes())
assert report['allocator_returned_to_baseline'] is True
assert report['device_free_returned_to_baseline'] is True
assert report['status'] in {'diagnostics_only', 'completed_with_omissions'}
assert report['gpu_execution'] == seal['gpu_execution']
assert report['warmup']['model_loaded'] is False
assert report['warmup']['post'] == report['vram_before']
assert report['vram_before']['allocated_bytes'] == report['vram_before']['reserved_bytes'] == 0
metrics_path = root / report['pilot_report']
assert hashlib.sha256(metrics_path.read_bytes()).hexdigest() == report['pilot_report_sha256']
metrics = json.loads(metrics_path.read_bytes())
assert metrics['gpu_execution'] == seal['gpu_execution']
assert metrics['base_commit'] == seal['base_commit']
print(json.dumps({k: report[k] for k in ('status', 'warmup', 'vram_before', 'vram_peak', 'vram_after')}))
'@ | & $py -B -
if ($LASTEXITCODE -ne 0) { throw 'Post-run binding/release verification failed; stop' }
# PM reviews omissions and temperature. No other variant is invoked or authorized.
