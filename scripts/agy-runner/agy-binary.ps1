# Binary checks for the Antigravity (agy) CLI (decisions 614, 647, 648), Windows PowerShell 5.1, dot-sourced by
# agy-job.ps1 (setup.ps1 and update.ps1 copy this file beside it), invoke-job.ps1, update.ps1 and gemini-review.ps1.
# These are the same rules as tools/agent-workflow/cli_binary.py, written out here because the runner account that
# executes agy-job.ps1 is not assumed to run the project Python (the wrapper is a standalone copy in the tool folder);
# tools/agent-workflow/tests/test_agy_binary_parity.py runs the same refusal cases through both. Pure functions:
# nothing here starts agy (its version is read from the file, never by launching it), opens a CLI home or reads a secret.

$script:AgyShimSuffixes = @('.cmd', '.bat', '.ps1', '.vbs', '.sh')
$script:AgyNativeSuffixes = @('.exe', '.com')
$script:AgyBlockKeys = @('command', 'install_dirs', 'account', 'version', 'home', 'binary_change', 'review')
# antigravity.review (decision 713), the same rules as cli_binary.validate_review; every key is required.
$script:AgyReviewKeys = @('model', 'timeout_minutes', 'deadline_seconds', 'hook_timeout_seconds', 'max_snapshot_files', 'max_snapshot_bytes', 'agent_config_names', 'builds')
# protocol-bound: the integer width of the API each number reaches (same table as cli_binary.REVIEW_INT_MAX): the
# launcher passes the deadline to .NET WaitForExit(int ms) (2147483 s * 1000 fits Int32), minutes and hook seconds as Int32.
$script:AgyReviewIntMax = @{ timeout_minutes = [long]2147483647; deadline_seconds = [long]2147483; hook_timeout_seconds = [long]2147483647; max_snapshot_files = [long]::MaxValue; max_snapshot_bytes = [long]::MaxValue }
$script:AgyBuildKeys = @('sha256', 'matcher', 'status')
$script:AgyBuildStatuses = @('probed', 'unprobed')
$script:AgyChangePolicies = @('refuse', 'reverify')
$script:AgyVersionNumber = '^[0-9]+\.[0-9]+\.[0-9]+$'

function Get-AgyLongPath {
    param([Parameter(Mandatory = $true)][string]$Path)
    if (-not ('AgyNative.PathApi' -as [type])) {
        Add-Type -Namespace AgyNative -Name PathApi -MemberDefinition @'
[DllImport("kernel32.dll", CharSet = CharSet.Unicode, SetLastError = true)]
public static extern uint GetLongPathName(string shortPath, System.Text.StringBuilder longPath, uint bufferSize);
'@
    }
    $builder = New-Object System.Text.StringBuilder 32768
    $length = [AgyNative.PathApi]::GetLongPathName($Path, $builder, [uint32]$builder.Capacity)
    if ($length -gt 0 -and $length -lt $builder.Capacity) { return $builder.ToString() }
    $Path
}

# The only form two paths are compared in: full, 8.3 short names expanded, no trailing separator, lower-case.
function Get-AgyComparablePath {
    param([Parameter(Mandatory = $true)][string]$Path)
    $long = Get-AgyLongPath -Path ([IO.Path]::GetFullPath($Path))
    $root = [IO.Path]::GetPathRoot($long)
    if ($long.Length -gt $root.Length) { $long = $long.TrimEnd('\', '/') }
    $long.ToLowerInvariant()
}

function Test-AgyInside {
    param([Parameter(Mandatory = $true)][string]$Child, [Parameter(Mandatory = $true)][string]$Parent)
    $c = Get-AgyComparablePath -Path $Child
    $p = Get-AgyComparablePath -Path $Parent
    ($c -eq $p) -or $c.StartsWith($p.TrimEnd('\') + '\')
}

# Every component root to leaf, by attributes only: a junction or symlink can be retargeted between check and launch.
function Assert-AgyNoLinks {
    param([Parameter(Mandatory = $true)][string]$Path)
    $walk = [IO.Path]::GetFullPath($Path)
    $parts = New-Object System.Collections.ArrayList
    while ($walk) {
        [void]$parts.Insert(0, $walk)
        $parent = Split-Path -Parent $walk
        if (-not $parent -or $parent -eq $walk) { break }
        $walk = $parent
    }
    foreach ($part in $parts) {
        if (-not (Test-Path -LiteralPath $part)) { return }
        if ([IO.File]::GetAttributes($part) -band [IO.FileAttributes]::ReparsePoint) {
            throw "$part is a link or reparse point (in the path of $Path); refused"
        }
    }
}

# A native executable only: a script wrapper (by suffix or by '#!') is another program.
function Assert-AgyNativeExecutable {
    param([Parameter(Mandatory = $true)][string]$Path)
    if ($script:AgyShimSuffixes -contains [IO.Path]::GetExtension($Path).ToLowerInvariant()) {
        throw "$Path is a shim, which breaks -c quoting; name the native executable by absolute path"
    }
    $head = New-Object byte[] 2
    try {
        $stream = [IO.File]::Open($Path, [IO.FileMode]::Open, [IO.FileAccess]::Read, [IO.FileShare]::ReadWrite)
        try { [void]$stream.Read($head, 0, 2) } finally { $stream.Dispose() }
    } catch { throw "cannot read ${Path}: $($_.Exception.GetType().Name)" }
    if ($head[0] -eq 0x23 -and $head[1] -eq 0x21) { throw "$Path is a script (#!), not a native executable; refused" }
}

function Assert-AgyInstallDirs {
    param([Parameter(Mandatory = $true)][string]$Path, [Parameter(Mandatory = $true)][AllowEmptyCollection()][string[]]$InstallDirs)
    if ($InstallDirs.Count -eq 0) { throw 'install_dirs is empty; refused' }
    foreach ($folder in $InstallDirs) { if (Test-AgyInside -Child $Path -Parent $folder) { return } }
    throw "$Path is outside install_dirs ($($InstallDirs -join ', ')); refused"
}

# Disjointness both ways (decision 614): the binary and its folder inside none of the areas the account can write,
# and none of them inside the binary's folder.
function Assert-AgyDisjoint {
    param([Parameter(Mandatory = $true)][string]$Path, [Parameter(Mandatory = $true)][string[]]$Protected)
    $folder = Split-Path -Parent ([IO.Path]::GetFullPath($Path))
    foreach ($area in $Protected) {
        if ((Test-AgyInside -Child $Path -Parent $area) -or (Test-AgyInside -Child $area -Parent $folder)) {
            throw "$Path and $area overlap, and the worker can write $area; refused"
        }
    }
}

function Get-AgyStableHash {
    param([Parameter(Mandatory = $true)][string]$Path)
    $before = Get-Item -LiteralPath $Path
    $signature = "$($before.Length)/$($before.LastWriteTimeUtc.Ticks)"
    try { $hash = (Get-FileHash -LiteralPath $Path -Algorithm SHA256).Hash.ToLowerInvariant() }
    catch { throw "cannot hash ${Path}: $($_.Exception.GetType().Name)" }
    $after = Get-Item -LiteralPath $Path
    if ("$($after.Length)/$($after.LastWriteTimeUtc.Ticks)" -ne $signature) {
        throw "$Path changed while it was hashed (an update may be running); unstable"
    }
    $hash
}

# Last check before the launch: still the file every earlier check identified.
function Assert-AgySameHash {
    param([Parameter(Mandatory = $true)][string]$Path, [Parameter(Mandatory = $true)][string]$Sha256)
    $now = Get-AgyStableHash -Path $Path
    if ($now -ne $Sha256) { throw "$Path changed since it was identified ($($Sha256.Substring(0, 12)) -> $($now.Substring(0, 12))); refused" }
}

# agy is never started for its version: the file's own version resource, or 'unknown' (the SHA-256 is the identity).
function Get-AgyFileVersion {
    param([Parameter(Mandatory = $true)][string]$Path)
    $info = (Get-Item -LiteralPath $Path).VersionInfo
    foreach ($candidate in @($info.ProductVersion, $info.FileVersion)) {
        if ($candidate -and ($candidate.Trim() -match '^([0-9]+\.[0-9]+\.[0-9]+)(\.0)?$')) { return $Matches[1] }
    }
    'unknown'
}

# A path as given (absolute) or a bare name searched in SearchDirs only (agy-job.ps1: its own folder; the PM review:
# the PATH). A miss is an error: no other binary is ever substituted.
function Resolve-AgyBinary {
    param([Parameter(Mandatory = $true)][string]$Command, [string[]]$SearchDirs = @())
    if ($Command -match '[\\/]') {
        if (-not [IO.Path]::IsPathRooted($Command) -or -not [IO.Path]::GetPathRoot($Command)) {
            throw "'$Command': use an absolute path or a bare executable name"
        }
        if (-not (Test-Path -LiteralPath $Command -PathType Leaf)) { throw "executable not found: $Command" }
        return [IO.Path]::GetFullPath($Command)
    }
    # Same order as cli_binary.find_native_on_path: native suffixes only (never the empty extension or PATHEXT), so an
    # extensionless script or a shim cannot stand in for the program.
    $shimSuffix = [IO.Path]::GetExtension($Command).ToLowerInvariant()
    if ($script:AgyShimSuffixes -contains $shimSuffix) {
        throw "$Command is a shim, which breaks -c quoting; name the native executable by absolute path"
    }
    $extensions = if ($script:AgyNativeSuffixes -contains $shimSuffix) { @('') } else { $script:AgyNativeSuffixes }
    foreach ($folder in $SearchDirs) {
        if (-not $folder) { continue }
        foreach ($extension in $extensions) {
            $candidate = Join-Path $folder ($Command + $extension)
            if (Test-Path -LiteralPath $candidate -PathType Leaf) { return [IO.Path]::GetFullPath($candidate) }
        }
    }
    throw "executable '$Command' not found on PATH"
}

# The agy that would run now: {path, version, sha256}, after every check, in the order of cli_binary.identify.
function Get-AgyBinaryIdentity {
    param(
        [Parameter(Mandatory = $true)][string]$Command,
        [Parameter(Mandatory = $true)][AllowEmptyCollection()][string[]]$InstallDirs,
        [Parameter(Mandatory = $true)][string[]]$Protected,
        [string[]]$SearchDirs = @(),
        [string]$VersionPolicy = 'installed'
    )
    $path = Resolve-AgyBinary -Command $Command -SearchDirs $SearchDirs
    if ($script:AgyShimSuffixes -contains [IO.Path]::GetExtension($path).ToLowerInvariant()) {
        throw "$path is a shim, which breaks -c quoting; name the native executable by absolute path"
    }
    Assert-AgyInstallDirs -Path $path -InstallDirs $InstallDirs
    Assert-AgyNoLinks -Path $path
    Assert-AgyNativeExecutable -Path $path
    Assert-AgyDisjoint -Path $path -Protected $Protected
    $hash = Get-AgyStableHash -Path $path
    $version = Get-AgyFileVersion -Path $path
    if ($VersionPolicy -ne 'installed' -and $version -ne $VersionPolicy) {
        throw "version pins $VersionPolicy but the installed agy is $version; update cli_runtime.json or set `"installed`""
    }
    [pscustomobject]@{ path = $path; version = $version; sha256 = $hash }
}

# `refuse`: a binary that differs from the last update.ps1 record is refused. `reverify`: the checks above already ran
# on it, so it is accepted and reported as changed. Without a record only `reverify` proceeds.
function Test-AgyBinaryChange {
    param(
        [Parameter(Mandatory = $true)]$Identity,
        [Parameter(Mandatory = $true)][string]$RecordPath,
        [Parameter(Mandatory = $true)][string]$Policy,
        # local_sha256: the protected copy agy-job.ps1 runs; global_sha256: the operator's install gemini-review.ps1 runs.
        [ValidateSet('local_sha256', 'global_sha256')][string]$Field = 'local_sha256'
    )
    if ($script:AgyChangePolicies -notcontains $Policy) { throw "binary_change must be one of $($script:AgyChangePolicies -join ', ')" }
    $recorded = $null
    if (Test-Path -LiteralPath $RecordPath -PathType Leaf) {
        try { $record = Get-Content -LiteralPath $RecordPath -Raw | ConvertFrom-Json } catch { throw "install record $RecordPath is unreadable" }
        if (-not $record -or [string]$record.$Field -notmatch '^[0-9a-f]{64}$') { throw "install record $RecordPath has no valid $Field" }
        $recorded = [string]$record.$Field
    } elseif ($Policy -eq 'refuse') {
        throw "no install record at $RecordPath; run scripts/agy-runner/update.ps1 (binary_change=refuse)"
    }
    $changed = ($null -ne $recorded) -and ($recorded -ne $Identity.sha256)
    if ($changed -and $Policy -eq 'refuse') {
        throw "the agy binary differs from the last update.ps1 record ($($recorded.Substring(0, 12)) -> $($Identity.sha256.Substring(0, 12))); binary_change=refuse"
    }
    [pscustomobject]@{ changed = $changed; recorded_sha256 = $recorded }
}

function Test-AgyAbsoluteText {
    param([string]$Text)
    $Text.StartsWith('~') -or $Text -match '^[A-Za-z]:[\\/]' -or $Text.StartsWith('/') -or $Text.StartsWith('\\')
}

function Test-AgyPositiveInt {
    param($Value)
    ($Value -is [int] -or $Value -is [long]) -and $Value -ge 1
}

# The one folding rule for entry names, identical to cli_binary._ascii_fold: A-Z to a-z, every other character unchanged
# (ToLowerInvariant would also fold non-ASCII letters; Python's casefold folds yet others, so neither is the shared rule).
function ConvertTo-AgyAsciiFold {
    param([string]$Text)
    $chars = $Text.ToCharArray()
    for ($i = 0; $i -lt $chars.Length; $i++) { if ([int]$chars[$i] -ge 65 -and [int]$chars[$i] -le 90) { $chars[$i] = [char]([int]$chars[$i] + 32) } }
    -join $chars
}

# The `review` object of the antigravity block, validated like cli_binary.validate_review. Strings are compared with
# -cmatch/-ceq throughout: PowerShell's default operators fold case (and Unicode look-alikes), which a profile must not.
function Get-AgyReviewBlock {
    param($Review)
    $o = 'cli_runtime antigravity, review'
    if ($null -eq $Review -or $Review -isnot [System.Management.Automation.PSCustomObject]) { throw "${o}: expected an object" }
    $present = @($Review.PSObject.Properties.Name)
    $unknown = @($present | Where-Object { $script:AgyReviewKeys -cnotcontains $_ })
    if ($unknown.Count -gt 0) { throw "${o}: unknown key(s) $($unknown -join ', ')" }
    foreach ($key in $script:AgyReviewKeys) { if ($present -cnotcontains $key) { throw "${o}: missing field '$key'" } }
    $model = $Review.model
    if ($model -isnot [string] -or $model -cnotmatch '^[A-Za-z0-9][A-Za-z0-9._-]{0,63}\z') { throw "${o}, field 'model': a plain model id (letters, digits, . _ -)" }
    $out = @{ model = [string]$model }
    foreach ($key in 'timeout_minutes', 'deadline_seconds', 'hook_timeout_seconds', 'max_snapshot_files', 'max_snapshot_bytes') {
        if (-not (Test-AgyPositiveInt -Value $Review.$key)) { throw "${o}, field '${key}': expected a positive integer" }
        if ([long]$Review.$key -gt $script:AgyReviewIntMax[$key]) { throw "${o}, field '${key}': above the supported maximum $($script:AgyReviewIntMax[$key])" }
        $out[$key] = [long]$Review.$key
    }
    if ($Review.agent_config_names -isnot [System.Array] -or @($Review.agent_config_names).Count -eq 0) { throw "${o}, field 'agent_config_names': expected a non-empty list of entry names" }
    $names = New-Object System.Collections.ArrayList
    foreach ($n in @($Review.agent_config_names)) {
        # \s refuses Unicode white space like Python's str.isspace (NBSP, U+2028, U+3000...), which the ASCII-range class lets through.
        if ($n -isnot [string] -or $n -cnotmatch '^[^\x00-\x20\x7f/\\:]+\z' -or $n -cmatch '\s' -or $n -ceq '.' -or $n -ceq '..' -or ($n.Trim().StartsWith('<') -and $n.Trim().EndsWith('>'))) { throw "${o}, field 'agent_config_names': a plain entry name, not a path" }
        if ($names | Where-Object { (ConvertTo-AgyAsciiFold $_) -ceq (ConvertTo-AgyAsciiFold $n) }) { throw "${o}, field 'agent_config_names': a name is listed twice (case-insensitively)" }
        [void]$names.Add($n)
    }
    if (-not ($names | Where-Object { (ConvertTo-AgyAsciiFold $_) -ceq '.agents' })) { throw "${o}, field 'agent_config_names': must include .agents" }
    $out.agent_config_names = @($names.ToArray())
    if ($Review.builds -isnot [System.Array] -or @($Review.builds).Count -eq 0) { throw "${o}, field 'builds': expected a non-empty list of agy builds" }
    $builds = New-Object System.Collections.ArrayList
    $seen = @{}
    foreach ($b in @($Review.builds)) {
        if ($b -isnot [System.Management.Automation.PSCustomObject]) { throw "${o}, field 'builds': each entry is an object" }
        $bp = @($b.PSObject.Properties.Name)
        if ($bp.Count -ne $script:AgyBuildKeys.Count -or @($bp | Where-Object { $script:AgyBuildKeys -cnotcontains $_ }).Count -gt 0) { throw "${o}, field 'builds': each entry has exactly $($script:AgyBuildKeys -join ', ')" }
        if ($b.sha256 -isnot [string] -or $b.sha256 -cnotmatch '^[0-9a-f]{64}\z') { throw "${o}, field 'builds': sha256 must be 64 lower-case hex digits" }
        if ($seen.ContainsKey($b.sha256)) { throw "${o}, field 'builds': $($b.sha256) is listed twice" }
        $seen[$b.sha256] = $true
        if ($b.matcher -isnot [string] -or $b.matcher -cnotmatch '^[\x21-\x7e]+\z') { throw "${o}, field 'builds': matcher must be printable ASCII without spaces" }
        if ($b.status -isnot [string] -or $script:AgyBuildStatuses -cnotcontains $b.status) { throw "${o}, field 'builds': status is one of $($script:AgyBuildStatuses -join ', ')" }
        [void]$builds.Add(@{ sha256 = [string]$b.sha256; matcher = [string]$b.matcher; status = [string]$b.status })
    }
    $out.builds = @($builds.ToArray())
    $out
}

# The `antigravity` block of cli_runtime.json (decision 648), validated like cli_binary.validate_block: unknown, missing,
# null and placeholder values are refused; `~` is this account's profile, `/` becomes `\`.
function Get-AgyRuntimeBlock {
    param([Parameter(Mandatory = $true)][string]$Path)
    try { $doc = Get-Content -LiteralPath $Path -Raw | ConvertFrom-Json } catch { throw "cli runtime ${Path}: unreadable or not JSON" }
    $names = @($doc.PSObject.Properties.Name | Where-Object { $_ -ne '_comment' } | Sort-Object)
    if (($names -join ',') -ne 'antigravity,claude') { throw "cli runtime ${Path}: expected exactly the blocks claude, antigravity (found $($names -join ', '))" }
    $block = $doc.antigravity
    $present = @($block.PSObject.Properties.Name)
    $unknown = @($present | Where-Object { $script:AgyBlockKeys -notcontains $_ })
    if ($unknown.Count -gt 0) { throw "cli_runtime antigravity: unknown key(s) $($unknown -join ', ')" }
    foreach ($key in $script:AgyBlockKeys) { if ($present -notcontains $key) { throw "cli_runtime antigravity: missing field '$key'" } }
    $review = Get-AgyReviewBlock -Review $block.review
    foreach ($key in 'command', 'account', 'version', 'home', 'binary_change') {
        $value = $block.$key
        if ($value -isnot [string] -or [string]::IsNullOrWhiteSpace($value)) { throw "cli_runtime antigravity, field '${key}': expected a non-empty string" }
        if ($value.Trim().StartsWith('<') -and $value.Trim().EndsWith('>')) { throw "cli_runtime antigravity, field '${key}': placeholder; set the real value" }
        if ($value -match '[\x00-\x1f\x7f]') { throw "cli_runtime antigravity, field '${key}': control characters are not allowed" }
    }
    if ($block.command.StartsWith('-')) { throw "cli_runtime antigravity, field 'command': an executable cannot start with '-'" }
    if ($script:AgyShimSuffixes -contains [IO.Path]::GetExtension($block.command).ToLowerInvariant()) { throw "cli_runtime antigravity, field 'command': a shim is refused" }
    if ($block.account -notmatch '^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$') { throw "cli_runtime antigravity, field 'account': a plain account name" }
    if ($block.version -ne 'installed' -and $block.version -notmatch $script:AgyVersionNumber) { throw "cli_runtime antigravity, field 'version': `"installed`" or an exact x.y.z" }
    if ($block.home -ne 'default') { throw "cli_runtime antigravity, field 'home': only `"default`" is supported (no documented home override)" }
    if ($script:AgyChangePolicies -notcontains $block.binary_change) { throw "cli_runtime antigravity, field 'binary_change': one of $($script:AgyChangePolicies -join ', ')" }
    $dirs = @($block.install_dirs)
    if ($block.install_dirs -isnot [System.Array] -or $dirs.Count -eq 0) { throw "cli_runtime antigravity, field 'install_dirs': expected a non-empty list of directories" }
    $expanded = New-Object System.Collections.ArrayList
    foreach ($item in $dirs) {
        if ($item -isnot [string] -or [string]::IsNullOrWhiteSpace($item) -or $item.Trim().StartsWith('<')) { throw "cli_runtime antigravity, field 'install_dirs': a real directory string expected" }
        if (-not (Test-AgyAbsoluteText -Text $item) -or (($item -split '[\\/]') -contains '..')) { throw "cli_runtime antigravity, field 'install_dirs': expected an absolute directory without '..': $item" }
        if ($dirs | Where-Object { $_ -ceq $item } | Select-Object -Skip 1) { throw "cli_runtime antigravity, field 'install_dirs': $item is listed twice" }
        $text = $item
        if ($text.StartsWith('~')) { $text = Join-Path $env:USERPROFILE $text.Substring(1).TrimStart('\', '/') }
        [void]$expanded.Add(($text -replace '/', '\'))
    }
    @{
        command = [string]$block.command; install_dirs = @($expanded.ToArray()); account = [string]$block.account
        version = [string]$block.version; home = 'default'; binary_change = [string]$block.binary_change; review = $review
    }
}
