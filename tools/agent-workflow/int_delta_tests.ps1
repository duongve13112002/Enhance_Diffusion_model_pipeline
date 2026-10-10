# Runs delta tests of an integration worktree through the test slot limiter.
# Usage: int_delta_tests.ps1 -Worktree <name under .tmp/worktrees> -Tests <pytest args...>
param([Parameter(Mandatory = $true)][string]$Worktree, [string[]]$Tests)
# Project root = two levels above this script (tools/agent-workflow/).
$root = (Resolve-Path (Join-Path $PSScriptRoot '../..')).Path -replace '\\', '/'
$py = if ($IsLinux -or $IsMacOS) { "$root/.venv/bin/python" } else { "$root/.venv/Scripts/python.exe" }
$wt = "$root/.tmp/worktrees/$Worktree"
foreach ($v in [Environment]::GetEnvironmentVariables().Keys) { if ($v -like 'ANTHROPIC_*') { [Environment]::SetEnvironmentVariable($v, $null) } }
$env:PYTHONNOUSERSITE = '1'
$env:PYTHONDONTWRITEBYTECODE = '1'
$env:PYTHONPATH = "$wt/src"
$tmp = "$wt/.tmp/pm-int"
New-Item -ItemType Directory -Force -Path $tmp | Out-Null
$env:TEMP = $tmp; $env:TMP = $tmp
Set-Location $wt
& $py -B "$root/tools/agent-workflow/test_slot.py" -- $py -m pytest -q -n 2 -p no:cacheprovider -o "pythonpath=$wt/src" --basetemp "$tmp/bt" @Tests 2>&1 | Select-Object -Last 15
