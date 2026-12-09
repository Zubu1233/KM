[CmdletBinding()]
param([switch] $CheckOnly)

$ErrorActionPreference = 'Stop'
$projectRoot = (Resolve-Path -LiteralPath (Join-Path $PSScriptRoot '..')).Path
$gitPrefix = & git -C $projectRoot rev-parse --show-prefix
$gitPrefixExit = $LASTEXITCODE
if ($gitPrefixExit -ne 0 -or -not [string]::IsNullOrEmpty(($gitPrefix -join ''))) {
    throw 'This script is not running from the KM project root.'
}
Set-Location -LiteralPath $projectRoot
$branch = (& git branch --show-current).Trim()
if ($LASTEXITCODE -ne 0 -or $branch -ne 'main') { throw 'Push is allowed only from local main.' }
& git remote get-url origin *> $null
if ($LASTEXITCODE -ne 0) { throw 'Remote origin is not configured.' }
& git rev-parse --quiet --verify HEAD *> $null
if ($LASTEXITCODE -ne 0) { throw 'There are no local commits to send.' }
$dirty = @(& git status --porcelain --untracked-files=all)
if ($dirty.Count) { throw 'Working tree is not clean. Save or review all changes before pushing.' }

if ($CheckOnly) {
    Write-Host 'CheckOnly: branch main, origin configured, working tree clean. No network or push performed.'
    exit 0
}

& git fetch origin main
if ($LASTEXITCODE -ne 0) { throw 'Could not fetch origin/main; no push was attempted.' }
& git merge-base --is-ancestor origin/main HEAD
if ($LASTEXITCODE -ne 0) { throw 'Local main is behind or has diverged from origin/main; no push was attempted.' }
$ahead = (& git rev-list --count 'origin/main..HEAD').Trim()
if ($LASTEXITCODE -ne 0 -or $ahead -eq '0') { throw 'There are no local commits ahead of origin/main.' }
Write-Host "$ahead local commit(s) will be sent to origin/main."
$answer = Read-Host 'Confirmar push para origin/main? (s/N)'
if ($answer -notmatch '^(s|sim|y|yes)$') { Write-Host 'Push cancelado.'; exit 0 }
& git push origin 'HEAD:main'
if ($LASTEXITCODE -ne 0) { throw 'Push failed; local commits remain unchanged.' }
Write-Host 'Push concluido para origin/main.'
