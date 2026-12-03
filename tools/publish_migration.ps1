# Copyright 2026 NUCLEAR-WAR and NucleoSDM contributors
# SPDX-License-Identifier: AGPL-3.0-or-later
# Run in your normal PowerShell terminal. No token is written to this repository.
[CmdletBinding()]
param()

$ErrorActionPreference = 'Stop'
$repoRoot = (Resolve-Path (Join-Path $PSScriptRoot '..')).Path
$ghPath = Join-Path $repoRoot '..\work\github-cli\bin\gh.exe'
if (-not (Test-Path -LiteralPath $ghPath)) {
    $ghCommand = Get-Command gh -ErrorAction SilentlyContinue
    if (-not $ghCommand) { throw 'Install the official GitHub CLI, then run this script again.' }
    $ghPath = $ghCommand.Source
}
$gitPath = (Get-Command git -ErrorAction Stop).Source
$expectedRemote = 'https://github.com/NUCLEAR-WAR/nucleosdm.git'
$baseline = 'e82480753ab7d7c664c02882a7502f4d56a6bdaa'

Push-Location -LiteralPath $repoRoot
try {
    $remote = (& $gitPath remote get-url --push origin | Out-String).Trim()
    if ($LASTEXITCODE -ne 0 -or $remote -ne $expectedRemote) {
        throw "The origin push URL must be $expectedRemote. No changes were pushed."
    }
    $dirty = (& $gitPath status --porcelain | Out-String).Trim()
    if ($dirty) { throw 'Commit or set aside local changes before publishing.' }
    foreach ($branchName in @('main', 'devel')) {
        & $gitPath merge-base --is-ancestor $baseline $branchName
        if ($LASTEXITCODE -ne 0) { throw "$branchName does not retain the selected baseline history." }
    }

    Write-Host 'Sign in as NUCLEAR-WAR and approve GitHub CLI in your browser.'
    Write-Host 'Repository and workflow permissions are needed to push the prepared source and CI files.'
    $previousPrompt = [Environment]::GetEnvironmentVariable('GH_PROMPT_DISABLED', 'Process')
    try {
        # Skip Git's global credential-helper setup; the push uses a child-only header.
        $env:GH_PROMPT_DISABLED = '1'
        & $ghPath auth login --hostname github.com --git-protocol https --web --scopes workflow
        if ($LASTEXITCODE -ne 0) { throw 'GitHub authorization did not complete. Nothing was pushed.' }
    }
    finally {
        [Environment]::SetEnvironmentVariable('GH_PROMPT_DISABLED', $previousPrompt, 'Process')
    }

    $account = (& $ghPath api user --jq '.login' | Out-String).Trim()
    if ($LASTEXITCODE -ne 0 -or $account -ne 'NUCLEAR-WAR') {
        throw 'Authenticate the NUCLEAR-WAR account before publishing. Nothing was pushed.'
    }
    $token = (& $ghPath auth token --hostname github.com | Out-String).Trim()
    if ($LASTEXITCODE -ne 0 -or -not $token) { throw 'No GitHub credential is available.' }
    try {
        $authHeader = 'Authorization: Basic ' + [Convert]::ToBase64String(
            [Text.Encoding]::UTF8.GetBytes('x-access-token:' + $token))
        $startInfo = New-Object System.Diagnostics.ProcessStartInfo
        $startInfo.FileName = $gitPath
        $startInfo.WorkingDirectory = $repoRoot
        $startInfo.UseShellExecute = $false
        $startInfo.CreateNoWindow = $true
        $startInfo.Arguments = '-c credential.helper= push --atomic --set-upstream origin main devel refs/tags/migration/pyhss-devel-e824807'
        $startInfo.EnvironmentVariables['GIT_CONFIG_COUNT'] = '1'
        $startInfo.EnvironmentVariables['GIT_CONFIG_KEY_0'] = 'http.https://github.com/.extraheader'
        $startInfo.EnvironmentVariables['GIT_CONFIG_VALUE_0'] = $authHeader
        $startInfo.EnvironmentVariables['GIT_TERMINAL_PROMPT'] = '0'
        $pushProcess = [System.Diagnostics.Process]::Start($startInfo)
        $pushProcess.WaitForExit()
        if ($pushProcess.ExitCode -ne 0) { throw 'Git push failed. Review the error above; no force-push was attempted.' }
        $pushProcess.Dispose()
    }
    finally {
        $token = $null
        $authHeader = $null
        if ($startInfo) { $startInfo.EnvironmentVariables.Remove('GIT_CONFIG_VALUE_0') }
    }
    Write-Host 'Published main, devel and the migration baseline tag to NUCLEAR-WAR/nucleosdm.'
    Write-Host 'The original NUCLEAR-WAR/pyhss fork was not modified.'
}
finally {
    Pop-Location
}
