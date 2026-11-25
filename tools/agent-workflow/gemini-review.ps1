# One read-only Gemini job under the operator account behind a fail-closed hook guard (decision 713; PM_POLICY
# "Review-only runs"; Windows PowerShell 5.1). Runs only from the canonical root checkout. One job per workspace at a
# time (the guard's hooks file is per workspace); several workspaces may overlap.
# The workspace is a PM-built snapshot of plain copied files in .tmp/agy-work/<Workspace>/ (no links, no multi-link
# files, no .secrets, no agent configuration). The PreToolUse guard hooks/agy_review_guard.py allows read_file only for a
# file of that snapshot's manifest whose identity, link count, size and hash are unchanged; no writes, no shell
# commands, so the whole result is the reply. Results: _results/<JobId>.json exists ONLY for a COMPLETE run, an
# INCOMPLETE run writes <JobId>.incomplete.json; stream in .stream.jsonl, verdict in .verdict.json.
# Model, timeouts, snapshot limits, the accepted agy builds and their hook matcher come from antigravity.review of
# cli_runtime.json (no source default); -Model, -TimeoutMinutes and -HookTimeoutSeconds only override them.
# Never add --dangerously-skip-permissions. Exits 2 when the job is INCOMPLETE; SUCCESS alone is never trusted.
param(
    # artifact-bound: a plain job name, so the workspace and the result files stay inside .tmp/agy-work.
    # (?-i): the pattern is case-sensitive (U+212A KELVIN SIGN must not match [A-Za-z]); \z: no trailing newline.
    [Parameter(Mandatory = $true)][ValidatePattern('(?-i)^[A-Za-z0-9][A-Za-z0-9._-]{0,63}\z')][string]$Workspace,
    [Parameter(Mandatory = $true)][string]$PromptPath,
    [Parameter(Mandatory = $true)][ValidatePattern('(?-i)^[A-Za-z0-9][A-Za-z0-9._-]{0,63}\z')][string]$JobId,
    [ValidateRange(1, [int]::MaxValue)][int]$TimeoutMinutes,
    [ValidatePattern('(?-i)^[A-Za-z0-9][A-Za-z0-9._-]{0,63}\z')][string]$Model,
    [ValidateRange(1, [int]::MaxValue)][int]$HookTimeoutSeconds,
    [string]$LintWaive = ''
)
$ErrorActionPreference = 'Stop'
# Project root = two levels above this script (tools/agent-workflow/).
$root = (Resolve-Path (Join-Path $PSScriptRoot '../..')).Path.TrimEnd('\')
. (Join-Path $root 'scripts\agy-runner\agy-lib.ps1')
. (Join-Path $root 'scripts\agy-runner\agy-binary.ps1')
function Assert-PlainFolder([string]$Path, [string]$What) {
    $item = Get-Item -LiteralPath $Path -Force -ErrorAction SilentlyContinue
    if ($null -eq $item -or -not $item.PSIsContainer) { throw "$What missing or not a folder: $Path" }
    if ($item.Attributes -band [IO.FileAttributes]::ReparsePoint) { throw "$What is a link or junction: $Path" }
}
# PM answer 2: only the canonical root checkout. A git worktree has a .git FILE and no venv of its own; its snapshots
# and the guard copy would not be the ones the PM installed.
$gitEntry = Get-Item -LiteralPath (Join-Path $root '.git') -Force -ErrorAction SilentlyContinue
if ($null -eq $gitEntry -or -not $gitEntry.PSIsContainer -or ($gitEntry.Attributes -band [IO.FileAttributes]::ReparsePoint)) {
    throw "Not the canonical root checkout (its .git must be a plain folder): $root"
}
$py = Join-Path $root '.venv\Scripts\python.exe'
if (-not (Test-Path -LiteralPath $py -PathType Leaf)) { throw "The canonical .venv python is missing: $py" }
$work = Join-Path $root '.tmp\agy-work'
Assert-PlainFolder (Join-Path $root '.tmp') 'Project .tmp'
Assert-PlainFolder $work 'Work root'
$ws = Join-Path $work $Workspace
Assert-PlainFolder $ws "Workspace $Workspace"
$results = Join-Path $work '_results'
if (Test-Path -LiteralPath $results) { Assert-PlainFolder $results 'Result folder' }
$guard = Join-Path $root 'tools\agent-workflow\hooks\agy_review_guard.py'
if ($PromptPath -cmatch '["\x00-\x1f]') { throw 'Prompt path has a quote or control character' }
# The prompt file is checked as an object by the guard (inside the project, every folder and the file plain: no link,
# junction, short-name alias, hard link or .secrets) and must be ASCII (the argv hop re-encodes other text; quoted
# words in another language go in the snapshot brief). The text comes back as ASCII-escaped JSON.
$promptOut = & $py -B -I -S $guard prompt --root $root --path $PromptPath
if ($LASTEXITCODE -ne 0) { throw "Prompt refused ($PromptPath): $($promptOut -join ' ')" }
$prompt = [string](($promptOut -join "`n") | ConvertFrom-Json).text
if ($prompt.Contains('"')) { throw "Prompt contains double quotes: $PromptPath" }
if ($prompt.TrimEnd("`r", "`n").Contains("`n")) { throw "Prompt is not one line: $PromptPath" }
$rules = ' Rules of this run: read only files in this folder with the read_file tool; you cannot write files, list folders, search or run commands; use no web tool and no subagents; put your whole result in your final reply. Reply in English.'
# Decisions 614, 647, 648, 713: the identity checks of the runner wrapper, on the operator's own install. The command,
# install_dirs, policy and review profile come from the validated antigravity block of cli_runtime.json; the project
# tree is the area this account can write, so the binary must be disjoint from it.
$runtime = Get-AgyRuntimeBlock -Path (Join-Path $root 'tools\agent-workflow\cli_runtime.json')
$review = $runtime.review
$agyBinary = Get-AgyBinaryIdentity -Command $runtime.command -InstallDirs @($runtime.install_dirs) -Protected @($root) `
    -SearchDirs @($env:PATH -split ';') -VersionPolicy $runtime.version
$change = Test-AgyBinaryChange -Identity $agyBinary -RecordPath (Join-Path $root '.tmp\agy-jobs\agy-install.json') `
    -Policy $runtime.binary_change -Field 'global_sha256'
# The measured-build gate: the guard's allowlist rests on hook and stream shapes of a listed build. No version string
# exists on these builds, so the SHA-256 is the identity; binary_change=reverify never bypasses the list.
$build = @($review.builds | Where-Object { $_.sha256 -ceq $agyBinary.sha256 })
if ($build.Count -ne 1) { throw "agy SHA-256 $($agyBinary.sha256) is not in antigravity.review.builds of cli_runtime.json; refusing before any hook is installed" }
$build = $build[0]
$modelName = if ($PSBoundParameters.ContainsKey('Model')) { $Model } else { [string]$review.model }
$timeoutMin = if ($PSBoundParameters.ContainsKey('TimeoutMinutes')) { $TimeoutMinutes } else { [int]$review.timeout_minutes }
$hookTimeout = if ($PSBoundParameters.ContainsKey('HookTimeoutSeconds')) { $HookTimeoutSeconds } else { [int]$review.hook_timeout_seconds }
$deadlineMs = [int]([long]$review.deadline_seconds * 1000)  # the loaders refuse a deadline above the Int32 millisecond limit
# safety-bound: how long the launcher waits for the OS to confirm a stopped process, and for the redirected stream
# handles to close after agy exited (a descendant that escaped taskkill /T can hold them). Capped by the profile's own
# deadline so a short test deadline shortens it. Expiry fails closed: the hooks file stays, the run is INCOMPLETE.
$graceMs = [Math]::Min(15000, $deadlineMs)
# A JobId ending in another job's file-name suffix would make its result name equal that file (guard result_target).
if ($JobId -cmatch '(?i)\.(incomplete|settings|verdict|agy-version)\z') { throw "JobId $JobId ends in the suffix of another job's result file" }
$taskkill = Join-Path $env:SystemRoot 'System32\taskkill.exe'
if (-not (Test-Path -LiteralPath $taskkill -PathType Leaf)) { throw "taskkill.exe is missing: $taskkill" }
$agy = $agyBinary.path
$settingsPath = Join-Path $results "$JobId.settings.json"
$settingsText = ([ordered]@{ permissions = [ordered]@{
            allow = @("read_file($ws)")
            deny  = @("read_file($(Join-Path $root '.secrets'))", 'command(*)', 'write_file(*)', 'read_url(*)', 'execute_url(*)', 'mcp(*)')
        } } | ConvertTo-Json -Depth 5)
$argString = '-p "' + ($prompt.TrimEnd() + $rules) + '" --model ' + $modelName + ' --output-format stream-json --print-timeout ' + $timeoutMin + 'm --settings "' + $settingsPath + '"'
# protocol-bound: the CreateProcess command-line limit (32767 UTF-16 units, executable path included).
if (($agy.Length + 3 + $argString.Length) -gt 32767) { throw 'Prompt is over the Windows command-line limit; shorten it and put the detail in the snapshot brief' }
$utf8 = New-Object Text.UTF8Encoding $false
# The first job of a fresh clone finds no _results folder; without it the reply is lost after the run.
if (-not (Test-Path -LiteralPath $results)) { New-Item -ItemType Directory -Force -Path $results | Out-Null }
Assert-PlainFolder $results 'Result folder'
foreach ($suffix in '.done', '.json', '.incomplete.json', '.stderr.txt', '.settings.json', '.stream.jsonl', '.verdict.json', '.guard', '.agy-version.json') {
    if (Test-Path -LiteralPath (Join-Path $results "$JobId$suffix")) { throw "Result for $JobId already exists" }
}
[IO.File]::WriteAllText((Join-Path $results "$JobId.agy-version.json"), ([ordered]@{
    job = $JobId; path = $agyBinary.path; version = $agyBinary.version; sha256 = $agyBinary.sha256
    build_status = $build.status; matcher = $build.matcher
    binary_change = $runtime.binary_change; changed = $change.changed; recorded_sha256 = $change.recorded_sha256
} | ConvertTo-Json -Depth 3), $utf8)
$guardState = Join-Path $results "$JobId.guard"
$hooksFile = Join-Path $ws '.agents\hooks.json'
$jsonPath = Join-Path $results "$JobId.json"
$incompletePath = Join-Path $results "$JobId.incomplete.json"
$streamPath = Join-Path $results "$JobId.stream.jsonl"
$verdictPath = Join-Path $results "$JobId.verdict.json"
$errPath = Join-Path $results "$JobId.stderr.txt"
$guardSha = (Get-FileHash -LiteralPath $guard -Algorithm SHA256).Hash.ToLowerInvariant()
$nameArgs = @($review.agent_config_names | ForEach-Object { "--config-name=$_" })
$limitArgs = @("--max-files=$($review.max_snapshot_files)", "--max-bytes=$($review.max_snapshot_bytes)")
$code = -1; $verifyCode = -1; $verdict = @(); $cleanupCode = 0; $cleanup = ''
$extra = New-Object System.Collections.ArrayList
$proc = $null
# Set only when THIS process's install exited 0: the cleanup then touches only what this process wrote (a failed
# install, or a second launcher with the same JobId, never removes another launcher's hooks file).
$installed = $false
$agyAlive = $false
# From install to cleanup in one try/finally, so a failure or Ctrl-C after install still removes the hooks file;
# uninstall removes it only while it is byte-identical to what install wrote, and only once the agy this launcher
# started is gone (an agy that outlives the launcher keeps its guard). A hard kill skips the finally: the next install
# in this workspace then refuses and names the guard state to uninstall.
try {
    $pinsOut = & $py -B -I -S $guard install --work-root $work --workspace $ws --state $guardState `
        "--timeout-seconds=$hookTimeout" "--matcher=$($build.matcher)" @limitArgs @nameArgs "--guard-sha256=$guardSha"
    if ($LASTEXITCODE -eq 0) { $installed = $true }
    $pins = $null
    try { $pins = ($pinsOut -join "`n") | ConvertFrom-Json } catch { $pins = $null }
    $installExit = $LASTEXITCODE
    $pinsOk = ($installExit -eq 0) -and ($null -ne $pins)
    if ($pinsOk) { foreach ($k in 'hooks_sha256', 'policy_sha256', 'install_sha256', 'guard_sha256') { if ("$($pins.$k)" -cnotmatch '^[0-9a-f]{64}\z') { $pinsOk = $false } } }
    if (-not $pinsOk) { throw "agy guard install failed for $Workspace (exit ${installExit}): $($pinsOut -join ' ')" }
    # Decision 581: an agy brief passes the same lint as a Claude worker brief, or names why it cannot. After install,
    # so it reads only a snapshot file the install has already checked (no link, one link, no .secrets).
    if (-not $LintWaive) {
        $brief = Join-Path $ws 'notes\brief.md'
        if (-not (Test-Path -LiteralPath $brief)) { throw "Workspace has no notes/brief.md (or pass -LintWaive): $Workspace" }
        & $py -B (Join-Path $root 'tools\agent-workflow\brief_lint.py') --brief $brief
        if ($LASTEXITCODE -ne 0) { throw "Brief lint refused $brief (fix it or pass -LintWaive <reason>)" }
    }
    [IO.File]::WriteAllText($settingsPath, $settingsText, $utf8)
    Assert-AgySameHash -Path $agyBinary.path -Sha256 $agyBinary.sha256
    # The agy process is started through the .NET API, not a PowerShell native call: its stdout and stderr are read as
    # UTF-8 on their own handles (no console code page, no ErrorRecord wrapping), and its id is known, so the launcher
    # can enforce its own deadline and stop exactly this process tree.
    $psi = New-Object Diagnostics.ProcessStartInfo
    $psi.FileName = $agy; $psi.Arguments = $argString; $psi.WorkingDirectory = $ws
    $psi.UseShellExecute = $false; $psi.CreateNoWindow = $true
    $psi.RedirectStandardInput = $true; $psi.RedirectStandardOutput = $true; $psi.RedirectStandardError = $true
    $psi.StandardOutputEncoding = $utf8; $psi.StandardErrorEncoding = $utf8
    $proc = [Diagnostics.Process]::Start($psi)
    $proc.StandardInput.Close()
    $outTask = $proc.StandardOutput.ReadToEndAsync()
    $errTask = $proc.StandardError.ReadToEndAsync()
    if (-not $proc.WaitForExit($deadlineMs)) {
        [void]$extra.Add("launcher deadline of $($review.deadline_seconds)s exceeded; agy (PID $($proc.Id)) was stopped")
        & $taskkill /PID $proc.Id /T /F | Out-Null
        [void]$proc.WaitForExit($graceMs)
    }
    if ($proc.HasExited) {
        $code = $proc.ExitCode
        # The read after exit is bounded: a descendant that kept the handles open would block .Result without end.
        try { $readsDone = [Threading.Tasks.Task]::WaitAll([Threading.Tasks.Task[]]@($outTask, $errTask), $graceMs) } catch { $readsDone = $false }
        if (-not $readsDone) { [void]$extra.Add("the agy output streams were not read completely within ${graceMs} ms after the process exited (still open or unreadable)") }
        $outText = if ($outTask.IsCompleted -and -not $outTask.IsFaulted) { [string]$outTask.Result } else { '' }
        $errText = if ($errTask.IsCompleted -and -not $errTask.IsFaulted) { [string]$errTask.Result } else { '' }
        [IO.File]::WriteAllText($streamPath, $outText, $utf8)
        [IO.File]::WriteAllText($errPath, $errText, $utf8)
    } else {
        [IO.File]::WriteAllText($streamPath, '', $utf8)
        [IO.File]::WriteAllText($errPath, '', $utf8)
    }
    try { Assert-AgySameHash -Path $agyBinary.path -Sha256 $agyBinary.sha256 } catch { [void]$extra.Add("the agy binary changed during the run: $($_.Exception.Message)") }
    # verify writes the final result object to <JobId>.json only for a COMPLETE run (else <JobId>.incomplete.json); it
    # exits 2 on a denial, a tool step not bound one-to-one to its receipts, a changed snapshot, hooks file, policy,
    # install record or guard file, or a bad reply.
    $verdict = & $py -B -I -S $guard verify --stream $streamPath --state $guardState --workspace $ws `
        "--hooks-sha=$($pins.hooks_sha256)" "--policy-sha=$($pins.policy_sha256)" "--install-sha=$($pins.install_sha256)" "--guard-sha=$guardSha" `
        --stderr $errPath @limitArgs @nameArgs "--binary-sha256=$($agyBinary.sha256)" "--build-status=$($build.status)" "--exit-code=$code" --result-out $jsonPath
    $verifyCode = $LASTEXITCODE
} finally {
    if ($null -ne $proc -and -not $proc.HasExited) {
        # Ctrl-C or an error while agy still runs: stop exactly the process this launcher started (recorded id).
        try { & $taskkill /PID $proc.Id /T /F | Out-Null; [void]$proc.WaitForExit($graceMs) } catch { $null = $_ }
    }
    $agyAlive = ($null -ne $proc) -and -not $proc.HasExited
    if ($installed -and $agyAlive) {
        [void]$extra.Add("hooks file kept: agy (PID $($proc.Id)) is still running; run agy_review_guard.py uninstall --state $guardState after it exits")
    } elseif ($installed) {
        $cleanup = (& $py -B -I -S $guard uninstall --state $guardState) -join ' '
        $cleanupCode = $LASTEXITCODE
    }
}
[IO.File]::WriteAllText($verdictPath, ($verdict -join "`n"), $utf8)
[IO.File]::WriteAllText((Join-Path $results "$JobId.done"), "exit $code`n")
$reason = $null
try { $parsed = ($verdict -join "`n") | ConvertFrom-Json } catch { $parsed = $null }
if ($verifyCode -ne 0 -or $null -eq $parsed -or $parsed.complete -ne $true) {
    $reason = if ($parsed -and $parsed.reasons) { (@($parsed.reasons) -join '; ') } else { "guard verify failed (exit $verifyCode)" }
}
if ($extra.Count -gt 0) { $reason = (@($reason) + @($extra) | Where-Object { $_ }) -join '; ' }
if ($cleanupCode -ne 0) { $reason = (@($reason, "hooks cleanup: $cleanup") | Where-Object { $_ }) -join '; ' }
if (Test-Path -LiteralPath $hooksFile) { $reason = (@($reason, "hooks file left in the workspace: $hooksFile") | Where-Object { $_ }) -join '; ' }
if ($reason) {
    # A reason the launcher added after a COMPLETE verdict: the reply must not stay under the complete name.
    if (Test-Path -LiteralPath $jsonPath) { Move-Item -LiteralPath $jsonPath -Destination $incompletePath -Force }
    $quota = Get-AgyQuotaNotice -StderrPath $errPath
    if ($quota) { Write-Host $quota }
    Write-Host "INCOMPLETE ${JobId}: $reason (see $incompletePath)"
    exit 2
}
if ($build.status -ne 'probed') { Write-Host "NOTE ${JobId}: agy build $($agyBinary.sha256) is unprobed; this run is not live evidence of the hook contract." }
Write-Host "DONE $JobId -> $jsonPath"
