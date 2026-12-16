# Install a new version of Homelab Kit in Docker on Windows: update.sh for PowerShell. Run it after the new files are in
# place (git pull, or a new copy). If Windows says running scripts is disabled, run it as
#   powershell -ExecutionPolicy Bypass -File .\update.ps1
# 1. Builds the new version. The running app keeps working meanwhile.
# 2. Stops the API and the worker, backs up the database into var/backups (a "pre-update" backup) and applies any
#    new migrations.
# 3. Starts the new version and waits until it answers.
# If the backup or a migration fails, the old version starts again and nothing else changes.
# Windows PowerShell 5.1 or PowerShell 7.

# No $ErrorActionPreference = 'Stop': when its output is redirected, Windows PowerShell turns a native command's
# stderr (Docker's progress lines) into errors, and Stop would end the script on the first one. Every docker call is
# checked by its exit code instead.
$compose = Join-Path $PSScriptRoot 'compose.ps1'

function Stop-Update([string]$Message) {
    [Console]::Error.WriteLine($Message)
    exit 1
}

function Assert-LastCommand {
    if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
}

function Test-Quiet {
    $command = $args[0]
    $rest = @($args | Select-Object -Skip 1)
    $null = & $command @rest 2>&1
    return ($LASTEXITCODE -eq 0)
}

function Invoke-Cli { & $compose run --rm -T api python -m homelab_kit.core.cli @args }

if (-not (Get-Command docker -ErrorAction SilentlyContinue) -or -not (Test-Quiet docker info)) {
    Stop-Update "Docker isn't running. Open Docker Desktop, wait for it to start, then run this again."
}

Write-Host 'Building the new version...'
& $compose build
Assert-LastCommand

$state = Invoke-Cli db current
Assert-LastCommand
if (($state -join "`n") -like '*database at None*') {
    Stop-Update "Homelab Kit isn't installed here yet. Run .\install.ps1 first."
}

Write-Host 'Stopping the API and the worker...'
& $compose stop api worker
Assert-LastCommand
Write-Host 'Backing up the database, then applying any new migrations...'
Invoke-Cli backup now --label pre-update
$ok = $LASTEXITCODE -eq 0
if ($ok) {
    Invoke-Cli db upgrade
    $ok = $LASTEXITCODE -eq 0
}
if (-not $ok) {
    [Console]::Error.WriteLine('The backup or a migration failed, so the old version is starting again.')
    & $compose start api worker
    exit 1
}

Write-Host 'Starting the new version (this can take half a minute)...'
& $compose up -d --wait
if ($LASTEXITCODE -ne 0) {
    Stop-Update ("The new version didn't start. See what went wrong with: .\compose.ps1 logs --tail 50 api`n" +
                 'The backup taken before the update is the newest "pre-update" one: ' +
                 '.\compose.ps1 run --rm api python -m homelab_kit.core.cli backup list')
}
Write-Host 'Done. The new version is running.'
