# Builds a Gemini workspace .tmp/agy-work/<Workspace> from a committed head: the tracked review
# directories below (git archive, so no .secrets, no ignored files), plus notes/ with the task file,
# delta.diff and stat.txt for Base..Head. Fails if the workspace exists or AgyRunner is busy (Windows PowerShell 5.1).
# -ExtraNotes copies project files (earlier reviews, fix lists) into notes/ so prompts cite notes/<name> only;
# each source must be a .md file inside the project root (no links, no path segment .secrets, models, .venv, .git).
param(
    [Parameter(Mandatory = $true)][string]$Worktree,
    [Parameter(Mandatory = $true)][string]$Base,
    [Parameter(Mandatory = $true)][string]$Head,
    [Parameter(Mandatory = $true)][string]$TaskFile,
    [Parameter(Mandatory = $true)][string]$Workspace,
    [string[]]$ExtraNotes = @(),
    [string]$TaskName = 'AgyRunner'
)
$ErrorActionPreference = 'Stop'
# Project root = two levels above this script (tools/agent-workflow/).
$root = (Resolve-Path (Join-Path $PSScriptRoot '../..')).Path -replace '\\', '/'
. (Join-Path $root 'scripts/agy-runner/agy-lib.ps1')
Assert-AgyIdle -ProjectRoot $root -TaskName $TaskName
$ws = "$root/.tmp/agy-work/$Workspace"
if (Test-Path -LiteralPath $ws) { throw "Workspace exists: $ws" }
# Validate every extra note before anything is created; names must be unique and not clash with built-in notes.
$extra = @()
$taken = @('head.tar', 'delta.diff', 'stat.txt', (Split-Path $TaskFile -Leaf))
foreach ($note in $ExtraNotes) {
    $full = Resolve-AgyExtraNote -Root $root -Path $note
    $leaf = Split-Path $full -Leaf
    if ($taken -contains $leaf) { throw "Extra note name clashes in notes/: $leaf" }
    $taken += $leaf
    $extra += $full
}
New-Item -ItemType Directory -Path "$ws/notes", "$ws/out" | Out-Null
$tar = "$ws/notes/head.tar"
# Explicit allowlist (never .secrets, models, .venv or .tmp); directories absent from Head are skipped.
$allow = 'src', 'tests', 'configs', 'scripts', 'tools', 'docs', 'tasks', 'contracts', 'prompts'
$tracked = @(git -C $Worktree ls-tree --name-only $Head)
$paths = @($allow | Where-Object { $tracked -contains $_ })
if ($paths.Count -eq 0) { throw 'no reviewable directories in Head' }
git -C $Worktree archive --format=tar -o $tar $Head @paths
if ($LASTEXITCODE -ne 0) { throw 'git archive failed' }
tar -xf $tar -C $ws
if ($LASTEXITCODE -ne 0) { throw 'tar extract failed' }
Remove-Item -LiteralPath $tar
$utf8 = New-Object Text.UTF8Encoding $false
[IO.File]::WriteAllText("$ws/notes/delta.diff", ((git -C $Worktree diff "$Base..$Head") -join "`n") + "`n", $utf8)
[IO.File]::WriteAllText("$ws/notes/stat.txt", ((git -C $Worktree diff --stat "$Base..$Head") -join "`n") + "`n", $utf8)
[IO.File]::WriteAllText("$ws/notes/$(Split-Path $TaskFile -Leaf)", (git -C $Worktree show "${Head}:$TaskFile") -join "`n", $utf8)
foreach ($full in $extra) { Copy-Item -LiteralPath $full -Destination "$ws/notes/$(Split-Path $full -Leaf)" }
"workspace $ws ready"
