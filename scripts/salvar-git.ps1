[CmdletBinding()]
param([switch] $CheckOnly)

$ErrorActionPreference = 'Stop'

function Invoke-GitText {
    param([Parameter(Mandatory = $true)][string[]] $GitArgs)
    $result = & git @GitArgs
    if ($LASTEXITCODE -ne 0) {
        throw "git $($GitArgs[0]) failed with exit code $LASTEXITCODE."
    }
    return @($result | ForEach-Object { [string] $_ })
}

function Test-BlockedPath {
    param([Parameter(Mandatory = $true)][string] $Path)
    $normalized = $Path.Replace('\', '/')
    $leaf = ($normalized -split '/')[-1]
    if ($leaf -eq '.env.example') { return $false }
    if ($normalized -match '(^|/)(\.env(?:\..*)?|\.pgpass|secrets?|credentials?)(/|$)') { return $true }
    if ($normalized -match '(^|/)(backups?|database-dumps?)(/|$)') { return $true }
    return $leaf -match '(?i)\.(dump(?:\.gcm)?|gcm|db|sqlite\d*|pfx|p12|pem|key|crt|cer|der|jks|kdbx|bak|backup|pgpass|sql)$'
}

function Test-SecretContent {
    param([Parameter(Mandatory = $true)][string] $Path)
    if ($Path -eq '.env.example' -or $Path -match '^(docs|tests)/') { return $false }
    $fullPath = Join-Path $script:ProjectRoot $Path
    if (-not (Test-Path -LiteralPath $fullPath -PathType Leaf)) { return $false }
    $item = Get-Item -LiteralPath $fullPath
    if ($item.Length -gt 2MB) { return $true }
    $content = [IO.File]::ReadAllText($fullPath)
    if ($content -match '-----BEGIN (?:RSA |EC |OPENSSH )?PRIVATE KEY-----') { return $true }
    $credentialUrls = [regex]::Matches($content, '(?i)postgres(?:ql)?(?:\+\w+)?://[^:\s/@]+:([^@\s/]+)@')
    foreach ($match in $credentialUrls) {
        if ($match.Groups[1].Value -notmatch '(?i)(change[-_]?me|your|example|placeholder|test|dummy|unused|password|secret|senha|usuario|host|porta|banco|<)') {
            return $true
        }
    }
    if ($Path -match '\.md$') { return $false }
    return $content -match '(?im)\b(?:password|passwd|secret|api[_-]?key|access[_-]?token)\b\s*[:=]\s*["''](?!change-me|your[-_ ]|example|placeholder|<|test|dummy|unused)[^"'']{8,}["'']'
}

$script:ProjectRoot = (Resolve-Path -LiteralPath (Join-Path $PSScriptRoot '..')).Path
$gitPrefix = (Invoke-GitText -GitArgs @('-C', $script:ProjectRoot, 'rev-parse', '--show-prefix')) -join ''
if (-not [string]::IsNullOrEmpty($gitPrefix) -or
    -not (Test-Path (Join-Path $script:ProjectRoot 'app.py')) -or
    -not (Test-Path (Join-Path $script:ProjectRoot 'pyproject.toml'))) {
    throw 'This script is not running from the KM project root.'
}
Set-Location -LiteralPath $script:ProjectRoot

$branch = (Invoke-GitText -GitArgs @('branch', '--show-current')) -join ''
if ([string]::IsNullOrWhiteSpace($branch)) { throw 'Detached HEAD is not supported.' }
Write-Host "Branch atual: $branch"

& git check-ignore -q -- .env
if ($LASTEXITCODE -ne 0) { throw '.env is not ignored by Git; refusing to continue.' }
$trackedEnv = Invoke-GitText -GitArgs @('ls-files', '--', '.env')
if ($trackedEnv.Count) { throw '.env is already tracked by Git; refusing to continue.' }
Write-Host '.env: ignorado e nao rastreado.'

$status = Invoke-GitText -GitArgs @('status', '--short', '--untracked-files=all')
Write-Host "`nEstado atual dos arquivos:"
if ($status.Count) { $status | ForEach-Object { Write-Host "  $_" } }
else { Write-Host '  (limpo)' }

$unstaged = Invoke-GitText -GitArgs @('diff', '--name-only')
$staged = Invoke-GitText -GitArgs @('diff', '--cached', '--name-only')
$untracked = Invoke-GitText -GitArgs @('ls-files', '--others', '--exclude-standard')
$deleted = Invoke-GitText -GitArgs @('ls-files', '--deleted')
$candidates = @($unstaged + $staged + $untracked + $deleted | Where-Object { $_ } | Sort-Object -Unique)
if (-not $candidates.Count) { Write-Host 'Nao ha alteracoes para salvar.'; exit 0 }

$blocked = @()
$selected = @()
foreach ($path in $candidates) {
    if ((Test-BlockedPath -Path $path) -or (Test-SecretContent -Path $path)) {
        $blocked += $path
    } else {
        $selected += $path
    }
}
if ($blocked.Count) {
    Write-Host "`nArquivos excluidos por regras de seguranca (nao serao adicionados):" -ForegroundColor Yellow
    $blocked | ForEach-Object { Write-Host "  $_" }
}
if (-not $selected.Count) { throw 'No safe files remain to stage.' }

Write-Host "`nArquivos que serao preparados:"
$selected | ForEach-Object { Write-Host "  $_" }
if ($CheckOnly) { Write-Host "`nCheckOnly: nenhum arquivo foi preparado e nenhum commit foi criado."; exit 0 }

foreach ($path in $selected) {
    & git add -- $path
    if ($LASTEXITCODE -ne 0) { throw "Could not stage: $path" }
}

$stagedPaths = Invoke-GitText -GitArgs @('diff', '--cached', '--name-only')
foreach ($path in $stagedPaths) {
    if ((Test-BlockedPath -Path $path) -or (Test-SecretContent -Path $path)) {
        throw "A sensitive path is staged; refusing to commit: $path"
    }
}
& git diff --cached --check
if ($LASTEXITCODE -ne 0) { throw 'Staged whitespace check failed; review the staged changes.' }
$stagedStatus = Invoke-GitText -GitArgs @('diff', '--cached', '--name-status')
if (-not $stagedStatus.Count) { Write-Host 'Nao ha alteracoes staged para salvar.'; exit 0 }

Write-Host "`nRelacao final para o commit:"
$stagedStatus | ForEach-Object { Write-Host "  $_" }
$description = Read-Host 'Descricao curta desta versao'
if ([string]::IsNullOrWhiteSpace($description) -or $description.Length -gt 100) {
    throw 'Description must contain 1 to 100 characters.'
}
$answer = Read-Host "Criar commit local na branch '$branch'? (s/N)"
if ($answer -notmatch '^(s|sim|y|yes)$') { Write-Host 'Commit cancelado; alteracoes staged foram preservadas.'; exit 0 }

& git commit -m $description
if ($LASTEXITCODE -ne 0) { throw 'Commit failed; staged and working files were preserved.' }
$commit = (Invoke-GitText -GitArgs @('rev-parse', '--short=12', 'HEAD'))[0]
Write-Host "Commit local criado: $commit"
Write-Host 'Nenhum push foi executado.'
