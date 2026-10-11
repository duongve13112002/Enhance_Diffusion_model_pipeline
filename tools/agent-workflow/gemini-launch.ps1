# Validates a Gemini (agy-runner) prompt before launching invoke-job.ps1.
# agy rejects double quotes (argument splitting) and multi-line prompts; fail before launch instead of after.
param(
    [Parameter(Mandatory = $true)][string]$Workspace,
    [Parameter(Mandatory = $true)][string]$PromptPath,
    [Parameter(Mandatory = $true)][string]$JobId,
    [int]$TimeoutMinutes = 45,
    [ValidatePattern('^$|^[0-9a-f-]{36}$')][string]$Conversation = ''
)
$ErrorActionPreference = 'Stop'
# Project root = two levels above this script (tools/agent-workflow/).
$root = (Resolve-Path (Join-Path $PSScriptRoot '../..')).Path
$prompt = [IO.File]::ReadAllText((Join-Path $root $PromptPath))
if ($prompt.Contains('"')) { throw "Prompt contains double quotes: $PromptPath" }
if ($prompt.TrimEnd("`r", "`n").Contains("`n")) { throw "Prompt is not one line: $PromptPath" }
if (-not (Test-Path -LiteralPath (Join-Path $root ".tmp\agy-work\$Workspace") -PathType Container)) { throw "Workspace missing: $Workspace" }
foreach ($suffix in '.done', '.json', '.stderr.txt') {
    if (Test-Path -LiteralPath (Join-Path $root ".tmp\agy-work\_results\$JobId$suffix")) { throw "Result for $JobId already exists" }
}
& (Join-Path $root 'scripts\agy-runner\invoke-job.ps1') -Workspace $Workspace -PromptPath $PromptPath -JobId $JobId -TimeoutMinutes $TimeoutMinutes -Conversation $Conversation
