# Docker Compose for Homelab Kit on Windows, from any folder: compose.sh for PowerShell. The stack is
# infra\compose.yaml, and Compose reads infra\.env. On Postgres (HOMELAB_KIT_DATABASE_URL in your environment or
# infra\.env starts with postgresql) it adds --profile postgres, so every command includes the database:
#   .\compose.ps1 ps                   # api and worker should be running, the api "healthy"
#   .\compose.ps1 logs --tail 50 api   # what the API is saying
#   .\compose.ps1 run --rm api python -m homelab_kit.core.cli users set-password <you>
# Windows PowerShell 5.1 or PowerShell 7. If Windows says running scripts is disabled, run it as
#   powershell -ExecutionPolicy Bypass -File .\compose.ps1 ps

$envFile = Join-Path (Join-Path $PSScriptRoot 'infra') '.env'

# A setting as Compose sees it: from the environment if set there, else the last NAME= line of infra\.env, without
# quotes or Windows line endings. Empty if neither has it.
function Get-Setting([string]$Name) {
    if (Test-Path "Env:$Name") { return (Get-Item "Env:$Name").Value }
    $value = ''
    if (Test-Path -LiteralPath $envFile) {
        foreach ($line in [System.IO.File]::ReadAllLines($envFile)) {
            if ($line.StartsWith("$Name=")) { $value = $line.Substring($Name.Length + 1) }
        }
    }
    return $value.Trim([char[]]"`r`"'")
}

if (-not (Get-Command docker -ErrorAction SilentlyContinue)) {
    [Console]::Error.WriteLine("Docker isn't installed. Install Docker Desktop, open it, then run this again.")
    exit 1
}

$composeArgs = @('compose', '-f', (Join-Path (Join-Path $PSScriptRoot 'infra') 'compose.yaml'))
if ((Get-Setting 'HOMELAB_KIT_DATABASE_URL') -like 'postgresql*') { $composeArgs += @('--profile', 'postgres') }

& docker @composeArgs @args
exit $LASTEXITCODE
