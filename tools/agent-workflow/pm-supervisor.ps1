# PM supervisor: watches every registered agent job and prints one line per event.
# Run under the Monitor tool; each stdout line wakes the PM. It never exits silently:
# it ends with a HEARTBEAT summary after $MaxMinutes, so the PM is woken at least that often.
# Registry: .tmp/pm-state/agents.json, an array of
#   {kind: codex|gemini|claude, id, cwd (codex), label, started (ISO), max_minutes}
# -ExitOnEvent: exit after the first poll that reports an event (used as a background job,
# because the Monitor tool cannot spawn here); the completion notice is the wake-up.
# -Companion: path of the Codex plugin's codex-companion.mjs; default $env:CODEX_COMPANION, else the newest
# version under the user's Claude plugin cache (read-only lookup). Without it, codex jobs report status_unavailable.
param([int]$MaxMinutes = 25, [int]$PollSeconds = 60, [int]$StallMinutes = 30, [switch]$ExitOnEvent, [string]$Companion = $env:CODEX_COMPANION)
$script:events = 0
$ErrorActionPreference = 'Continue'
# Project root = two levels above this script (tools/agent-workflow/).
$root = (Resolve-Path (Join-Path $PSScriptRoot '../..')).Path
$state = Join-Path $root '.tmp/pm-state'
$reg = Join-Path $state 'agents.json'
New-Item -ItemType Directory -Force -Path $state | Out-Null
$companion = $Companion
if (-not $companion) {
    $found = Get-ChildItem -Path (Join-Path $HOME '.claude/plugins/cache/openai-codex/codex/*/scripts/codex-companion.mjs') -ErrorAction SilentlyContinue |
        Sort-Object { [version]($_.Directory.Parent.Name -replace '[^0-9.].*$', '') } -Descending | Select-Object -First 1
    if ($found) { $companion = $found.FullName }
}
$results = Join-Path $root '.tmp/agy-work/_results'
$reported = @{}
$end = (Get-Date).AddMinutes($MaxMinutes)

function Emit([string]$s) { [Console]::Out.WriteLine("$(Get-Date -Format HH:mm) $s"); [Console]::Out.Flush() }

function Get-CodexStatus($job) {
    # Bounded call: a hung `node status` must surface as an event, never block the loop.
    if (-not $companion) { return @{ state = 'status_unavailable' } }
    $out = Join-Path $state "status-$($job.id).out"
    $p = Start-Process -FilePath node -ArgumentList @($companion, 'status', $job.id, '--cwd', $job.cwd) `
        -RedirectStandardOutput $out -RedirectStandardError "$out.err" -NoNewWindow -PassThru
    if (-not $p.WaitForExit(45000)) { try { $p.Kill() } catch {} ; return @{ state = 'status_timeout' } }
    $text = Get-Content $out -Raw -ErrorAction SilentlyContinue
    if ($text -match "$([regex]::Escape($job.id)) \| (\w+)") {
        $log = if ($text -match 'Log: (.+)') { $Matches[1].Trim() } else { $null }
        $phase = if ($text -match 'Phase: (.+)') { $Matches[1].Trim() } else { '' }
        return @{ state = $Matches[1]; log = $log; phase = $phase }
    }
    return @{ state = 'status_unparsed' }
}

function Check-Once {
    $jobs = @()
    # PowerShell 5.1 emits a JSON array as one object; ForEach-Object unrolls it.
    if (-not (Test-Path -LiteralPath $reg)) { return @() }
    try { $jobs = @(Get-Content $reg -Raw | ConvertFrom-Json | ForEach-Object { $_ }) } catch { Emit "REGISTRY_ERROR $($_.Exception.Message)"; return @() }
    $summary = @()
    foreach ($j in $jobs) {
        $age = [int]((Get-Date) - [datetime]$j.started).TotalMinutes
        $key = "$($j.kind):$($j.id)"
        $st = 'running'; $note = ''
        if ($j.kind -eq 'codex') {
            $s = Get-CodexStatus $j
            # Only completed, failed and cancelled are terminal; queued, running, verifying,
            # finalizing and similar phases count as running.
            $st = if ($s.state -match '^(completed|failed|cancelled|status_\w+)$') { $s.state } else { 'running' }
            # A job whose phase is `done` has written its result even if its state lags.
            if ($st -eq 'running' -and $s.phase -eq 'done') { $st = 'completed' }
            # Codex reports failed during a transient reconnect while the turn continues
            # (2026-10-08 N4): a failed job with a log written in the last 5 min is still running.
            if ($st -eq 'failed' -and $s.log -and (Test-Path $s.log) -and
                ((Get-Date) - (Get-Item $s.log).LastWriteTime).TotalMinutes -lt 5) {
                $st = 'running'; $note = 'failed state but log active'
            }
            if ($st -eq 'running' -and $s.log -and (Test-Path $s.log)) {
                $idle = [int]((Get-Date) - (Get-Item $s.log).LastWriteTime).TotalMinutes
                if ($idle -ge $StallMinutes) { $st = 'stalled'; $note = "log idle ${idle}m" }
            }
            if ($s.phase) { $note = ($note + " phase=$($s.phase)").Trim() }
        } elseif ($j.kind -eq 'gemini') {
            if (Test-Path (Join-Path $results "$($j.id).done")) {
                $st = 'completed'
                try {
                    $r = Get-Content (Join-Path $results "$($j.id).json") -Raw | ConvertFrom-Json
                    if (-not $r.response) { $st = 'empty_response' }
                    if ($r.denied_actions) { $note = "denied=$(@($r.denied_actions).Count)" }
                } catch { $st = 'result_unreadable' }
            }
        } else {
            $st = 'claude(notified natively)'
        }
        if ($j.max_minutes -and $age -gt $j.max_minutes -and $st -match 'running') { $st = 'overtime' }
        $summary += "$($j.label)=$st/${age}m"
        if ($st -notmatch '^running|^claude' -and -not $reported.ContainsKey("$key|$st")) {
            $reported["$key|$st"] = $true
            $script:events++
            Emit "EVENT $st $($j.kind) $($j.id) [$($j.label)] $note"
        }
    }
    return $summary
}

Emit "START supervisor ($MaxMinutes min)"
while ((Get-Date) -lt $end) {
    $sum = Check-Once
    if ($ExitOnEvent -and $script:events -gt 0) { Emit ("STATE " + ($sum -join '; ')); exit 0 }
    Start-Sleep -Seconds $PollSeconds
}
$sum = Check-Once
$codexRunning = @($sum | Where-Object { $_ -match '=running' }).Count
Emit ("HEARTBEAT " + ($sum -join '; ') + " | re-arm supervisor, fill free slots from .tmp/pm-state/queue.md")


