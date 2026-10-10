# Builds a Gemini workspace .tmp/agy-work/<Workspace> from a committed head: src, tests, configs,
# scripts (git archive, so no .secrets, no ignored files), plus notes/ with the task file,
# delta.diff and stat.txt for Base..Head. Fails if the workspace exists.
param(
    [Parameter(Mandatory = $true)][string]$Worktree,
    [Parameter(Mandatory = $true)][string]$Base,
    [Parameter(Mandatory = $true)][string]$Head,
    [Parameter(Mandatory = $true)][string]$TaskFile,
    [Parameter(Mandatory = $true)][string]$Workspace
)
$ErrorActionPreference = 'Stop'
# Project root = two levels above this script (tools/agent-workflow/).
$root = (Resolve-Path (Join-Path $PSScriptRoot '../..')).Path -replace '\', '/'
$ws = "$root/.tmp/agy-work/$Workspace"
if (Test-Path -LiteralPath $ws) { throw "Workspace exists: $ws" }
New-Item -ItemType Directory -Path "$ws/notes", "$ws/out" | Out-Null
$tar = "$ws/notes/head.tar"
git -C $Worktree archive --format=tar -o $tar $Head src tests configs scripts
if ($LASTEXITCODE -ne 0) { throw 'git archive failed' }
tar -xf $tar -C $ws
if ($LASTEXITCODE -ne 0) { throw 'tar extract failed' }
Remove-Item -LiteralPath $tar
$utf8 = New-Object Text.UTF8Encoding $false
[IO.File]::WriteAllText("$ws/notes/delta.diff", ((git -C $Worktree diff "$Base..$Head") -join "`n") + "`n", $utf8)
[IO.File]::WriteAllText("$ws/notes/stat.txt", ((git -C $Worktree diff --stat "$Base..$Head") -join "`n") + "`n", $utf8)
[IO.File]::WriteAllText("$ws/notes/$(Split-Path $TaskFile -Leaf)", (git -C $Worktree show "${Head}:$TaskFile") -join "`n", $utf8)
"workspace $ws ready"
