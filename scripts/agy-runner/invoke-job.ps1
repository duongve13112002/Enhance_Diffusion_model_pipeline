<#
.SYNOPSIS
Submits one Antigravity (agy) job to the restricted agy-runner account and waits for it.
Run from the operator's normal (non-elevated) account after setup.ps1.

.DESCRIPTION
The workspace must already exist under .tmp/agy-work/<Workspace> and hold only the files the job
needs: a copy of the relevant sources and tests, never .secrets/. The prompt is copied into
.tmp/agy-jobs, then the AgyRunner task starts. The result is .tmp/agy-work/_results/<JobId>.json
(agy's JSON reply), with .stderr.txt, and .error.txt when the wrapper refused the job.

Only one job runs at a time. A second start while one is running is ignored by the task, so the
script refuses to submit while an unfinished job marker exists.
#>
param(
    [Parameter(Mandatory = $true)][ValidatePattern('^[A-Za-z0-9._-]{1,64}$')][string]$Workspace,
    [Parameter(Mandatory = $true)][string]$PromptPath,
    [Parameter(Mandatory = $true)][ValidatePattern('^[A-Za-z0-9._-]{1,64}$')][string]$JobId,
    [ValidatePattern('^[A-Za-z0-9._-]{1,64}$')][string]$Model = 'gemini-3.8-flash-high',
    [ValidateRange(1, 110)][int]$TimeoutMinutes = 30,
    [ValidatePattern('^$|^[0-9a-f-]{36}$')][string]$Conversation = '',
    [string]$ProjectRoot = '',
    [string]$TaskName = 'AgyRunner'
)
$ErrorActionPreference = 'Stop'
# $PSScriptRoot is empty inside param defaults on Windows PowerShell 5.1, so resolve here.
if (-not $ProjectRoot) { $ProjectRoot = (Resolve-Path (Join-Path $PSScriptRoot '..\..')).Path }
$jobs = Join-Path $ProjectRoot '.tmp\agy-jobs'
$results = Join-Path $ProjectRoot '.tmp\agy-work\_results'
$ws = Join-Path $ProjectRoot ".tmp\agy-work\$Workspace"
if (-not (Test-Path -LiteralPath $ws -PathType Container)) { throw "Create the workspace first: $ws" }
if (Test-Path -LiteralPath (Join-Path $ws '.secrets')) { throw 'The workspace must not contain .secrets.' }
if ((Get-ScheduledTask -TaskName $TaskName).State -eq 'Running') { throw "$TaskName is already running a job." }

foreach ($suffix in '.json', '.stderr.txt', '.error.txt', '.done') {
    Remove-Item -LiteralPath (Join-Path $results "$JobId$suffix") -Force -ErrorAction SilentlyContinue
}
$promptName = "prompt-$JobId.md"
Copy-Item -LiteralPath $PromptPath -Destination (Join-Path $jobs $promptName) -Force
[ordered]@{
    id = $JobId; workspace = $Workspace; prompt_file = $promptName
    model = $Model; timeout = "${TimeoutMinutes}m"; conversation = $Conversation
} | ConvertTo-Json | Set-Content -LiteralPath (Join-Path $jobs 'job.json') -Encoding utf8

schtasks /run /tn $TaskName | Out-Null
$done = Join-Path $results "$JobId.done"
$deadline = (Get-Date).AddMinutes($TimeoutMinutes + 2)
while (-not (Test-Path -LiteralPath $done) -and (Get-Date) -lt $deadline) { Start-Sleep -Seconds 5 }
if (-not (Test-Path -LiteralPath $done)) { throw "No result for $JobId within $($TimeoutMinutes + 2) minutes." }

$code = (Get-Content -LiteralPath $done -Raw).Trim()
$errorFile = Join-Path $results "$JobId.error.txt"
if (Test-Path -LiteralPath $errorFile) { throw "Job refused: $(Get-Content -LiteralPath $errorFile -Raw)" }
$reply = Get-Content -LiteralPath (Join-Path $results "$JobId.json") -Raw | ConvertFrom-Json
[pscustomobject]@{
    JobId          = $JobId
    ExitCode       = $code
    Status         = $reply.status
    Conversation   = $reply.conversation_id
    DeniedActions  = ($reply.denied_actions | ConvertTo-Json -Compress)
    ResultPath     = Join-Path $results "$JobId.json"
}
