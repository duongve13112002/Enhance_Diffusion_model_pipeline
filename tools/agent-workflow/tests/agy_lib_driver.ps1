param([Parameter(Mandatory = $true)][string]$InputJson)
# Test driver: runs one agy-lib.ps1 function on fake inputs and prints {"ok","value","error"} as JSON.
# Never starts agy, reads the scheduled task or touches anything outside the paths in the input.
$ErrorActionPreference = 'Stop'
. (Join-Path $PSScriptRoot '..\..\..\scripts\agy-runner\agy-lib.ps1')
. (Join-Path $PSScriptRoot '..\..\..\scripts\agy-runner\agy-binary.ps1')
$in = [IO.File]::ReadAllText($InputJson) | ConvertFrom-Json
$result = @{ ok = $true; value = $null; error = $null }
try {
    switch ($in.case) {
        'lint' {
            $depth = 0
            if ($in.depth) { $depth = [int]$in.depth }
            $result.value = @(Find-AgyPathViolation -Text $in.text -Source 'prompt' -Depth $depth)
        }
        'expect_assert' { Assert-AgyExpectFile -ExpectFile $in.expect; $result.value = 'valid' }
        'expect_notice' { $result.value = Get-AgyExpectFileNotice -ExpectFile $in.expect -Explicit ([bool]$in.explicit) }
        'lint_ws' { Assert-AgyPathLint -Root $in.root -Workspace $in.workspace -PromptText $in.prompt; $result.value = 'clean' }
        'extra' { $result.value = Resolve-AgyExtraNote -Root $in.root -Path $in.path }
        'suffix' { $result.value = Add-AgyReviewSuffix -Prompt $in.prompt }
        'busy' {
            $last = $null
            if ($in.last_run) { $last = [datetime]::Parse($in.last_run) }
            $result.value = Get-AgyBusyMessage -State $in.state -JobJsonPath $in.job_json -LastRunTime $last
        }
        'incomplete' {
            $before = [datetime]::MinValue
            if ($in.not_before) { $before = [datetime]::Parse($in.not_before) }
            $result.value = @(Get-AgyIncompleteReason -Reply $in.reply -StderrText $in.stderr -WorkspacePath $in.workspace -ExpectFile $in.expect -NotBefore $before)
        }
        'quota' { $result.value = Get-AgyQuotaNotice -StderrPath $in.stderr_path -Now ([datetime]::Parse($in.now)) }
        # agy-binary.ps1 (decisions 614, 647, 648): the same refusal cases test_agy_binary_parity.py runs through Python.
        'binary_identity' {
            $found = Get-AgyBinaryIdentity -Command $in.command -InstallDirs @($in.install_dirs) -Protected @($in.protected) `
                -SearchDirs @($in.search_dirs) -VersionPolicy $in.version
            $result.value = @{ path = $found.path; version = $found.version; sha256 = $found.sha256 }
        }
        'binary_change' {
            $found = [pscustomobject]@{ sha256 = $in.sha256 }
            $field = 'local_sha256'
            if ($in.field) { $field = $in.field }
            $change = Test-AgyBinaryChange -Identity $found -RecordPath $in.record -Policy $in.policy -Field $field
            $result.value = @{ changed = $change.changed; recorded = $change.recorded_sha256 }
        }
        'binary_same' { Assert-AgySameHash -Path $in.path -Sha256 $in.sha256; $result.value = 'same' }
        'binary_runtime' { $result.value = Get-AgyRuntimeBlock -Path $in.path }
        'binary_stable' { $result.value = Get-AgyStableHash -Path $in.path }
        default { throw "unknown case $($in.case)" }
    }
} catch {
    $result.ok = $false
    $result.error = $_.Exception.Message
}
ConvertTo-Json -InputObject $result -Compress -Depth 8
