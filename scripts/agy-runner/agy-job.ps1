# Runs one Antigravity (agy) job as the restricted agy-runner account (user decision 134).
# setup.ps1 installs this file read-only next to agy.exe; only the scheduled task starts it.
# The operator writes the job into .tmp/agy-jobs, which the account can read but not change.
param(
    [Parameter(Mandatory = $true)][string]$ProjectRoot
)
$ErrorActionPreference = 'Stop'
# The binary checks (decisions 614, 647, 648) live in agy-binary.ps1, installed beside this file by setup.ps1/update.ps1.
. (Join-Path $PSScriptRoot 'agy-binary.ps1')

$jobsDir = Join-Path $ProjectRoot '.tmp\agy-jobs'
$workDir = Join-Path $ProjectRoot '.tmp\agy-work'
$resultsDir = Join-Path $workDir '_results'
New-Item -ItemType Directory -Force $resultsDir | Out-Null
$jobId = 'invalid-job'

try {
    $job = Get-Content (Join-Path $jobsDir 'job.json') -Raw | ConvertFrom-Json
    # Validate every field before use; nothing from the job may point outside the two folders.
    if ($job.id -notmatch '^[A-Za-z0-9._-]{1,64}$') { throw 'invalid job id' }
    $jobId = $job.id
    if ($job.workspace -notmatch '^[A-Za-z0-9._-]{1,64}$' -or $job.workspace -eq '_results') { throw 'invalid workspace name' }
    if ($job.prompt_file -notmatch '^[A-Za-z0-9._-]{1,64}$') { throw 'invalid prompt file name' }
    if ($job.model -notmatch '^[A-Za-z0-9._-]{1,64}$') { throw 'invalid model' }
    if ($job.timeout -notmatch '^[0-9]{1,4}m$') { throw 'invalid timeout' }
    if ($job.conversation -and $job.conversation -notmatch '^[0-9a-f-]{36}$') { throw 'invalid conversation id' }

    # The binary policy comes from the operator's cli_runtime.json through job.json (the account cannot change either);
    # a missing field is refused, never defaulted.
    foreach ($field in 'agy_command', 'agy_install_dirs', 'agy_version', 'agy_binary_change') {
        if ($null -eq $job.$field -or ($job.$field -is [string] -and [string]::IsNullOrWhiteSpace($job.$field))) { throw "job.json has no $field" }
    }
    if ($job.agy_binary_change -notin $script:AgyChangePolicies) { throw 'invalid agy_binary_change' }

    $ws = Join-Path $workDir $job.workspace
    $promptPath = Join-Path $jobsDir $job.prompt_file
    if (-not (Test-Path -LiteralPath $ws -PathType Container)) { throw "workspace missing: $ws" }

    # Identify the binary before anything is written or started (a refused job leaves this account's profile alone):
    # in install_dirs, native, no link component, disjoint from every place this account can write (its work folder and
    # its own profile), stable while hashed, and either the file update.ps1 recorded (binary_change=refuse) or re-verified
    # (reverify). agy is never started to learn its version.
    $writable = @($workDir, $env:USERPROFILE)
    $agyBinary = Get-AgyBinaryIdentity -Command ([string]$job.agy_command) -InstallDirs @($job.agy_install_dirs) `
        -Protected $writable -SearchDirs @($PSScriptRoot) -VersionPolicy ([string]$job.agy_version)
    $change = Test-AgyBinaryChange -Identity $agyBinary -RecordPath (Join-Path $jobsDir 'agy-install.json') -Policy ([string]$job.agy_binary_change)
    $identity = [ordered]@{
        job = $jobId; path = $agyBinary.path; version = $agyBinary.version; sha256 = $agyBinary.sha256
        binary_change = [string]$job.agy_binary_change; changed = $change.changed; recorded_sha256 = $change.recorded_sha256
    }
    [IO.File]::WriteAllText((Join-Path $resultsDir "$jobId.agy-version.json"), ($identity | ConvertTo-Json -Depth 3),
        (New-Object Text.UTF8Encoding $false))

    # Keep temporary files and Python side effects inside the workspace.
    $scratch = Join-Path $ws ".agy-tmp-$jobId"
    New-Item -ItemType Directory -Force $scratch | Out-Null
    $env:TMP = $scratch; $env:TEMP = $scratch; $env:TMPDIR = $scratch
    $env:PYTHONNOUSERSITE = '1'; $env:PYTHONDONTWRITEBYTECODE = '1'

    # agy's own permission rules for this account. The real boundary is the Windows account and
    # its folder permissions; these rules only stop the headless auto-deny from ending the turn
    # on file edits and commands inside the workspace.
    $agySettingsDir = Join-Path $env:USERPROFILE '.gemini\antigravity-cli'
    New-Item -ItemType Directory -Force $agySettingsDir | Out-Null
    $agySettings = [ordered]@{
        trustedWorkspaces = @($workDir)
        permissions       = [ordered]@{
            allow = @("read_file($workDir)", "write_file($workDir)", 'command(*)')
            deny  = @("read_file($(Join-Path $ProjectRoot '.secrets'))")
        }
    }
    [IO.File]::WriteAllText((Join-Path $agySettingsDir 'settings.json'), ($agySettings | ConvertTo-Json -Depth 5),
        (New-Object Text.UTF8Encoding $false))

    $agyArgs = @('-p', (Get-Content -LiteralPath $promptPath -Raw), '--model', $job.model,
        '--output-format', 'json', '--print-timeout', $job.timeout)
    if ($job.conversation) { $agyArgs += @('--conversation', $job.conversation) }

    Push-Location -LiteralPath $ws
    # Windows PowerShell 5.1 turns native stderr into terminating errors under 'Stop'.
    $ErrorActionPreference = 'Continue'
    try {
        # A last re-hash right before the launch narrows the time-of-check window; it cannot close it (no DACL, decision 614).
        Assert-AgySameHash -Path $agyBinary.path -Sha256 $agyBinary.sha256
        $out = & $agyBinary.path @agyArgs 2> (Join-Path $resultsDir "$jobId.stderr.txt")
        $code = $LASTEXITCODE
    } finally {
        Pop-Location
    }
    Set-Content -LiteralPath (Join-Path $resultsDir "$jobId.json") -Value $out -Encoding utf8
} catch {
    # Always leave a marker so the operator's wait ends with a reason instead of a timeout.
    Set-Content -LiteralPath (Join-Path $resultsDir "$jobId.error.txt") -Value $_.Exception.Message -Encoding utf8
    $code = 90
}
Set-Content -LiteralPath (Join-Path $resultsDir "$jobId.done") -Value $code -Encoding ascii
