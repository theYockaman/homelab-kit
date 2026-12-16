# Install Homelab Kit in Docker on this Windows computer: install.sh for PowerShell. Safe to run again. From this folder:
#   .\install.ps1              the database is SQLite, in the homelab-kit-var volume
#   .\install.ps1 --postgres   Postgres instead (first install only): puts a random password in infra\.env
# If Windows says running scripts is disabled, run it as: powershell -ExecutionPolicy Bypass -File .\install.ps1
# It builds the image, starts the API, web UI and worker, and waits until they answer. On a new install it ends by
# printing the address and the one-time setup code: you make the first admin in the browser, in the setup wizard.
# It never replaces infra\.env, a database or an admin, and it asks nothing.
# Run on an app that's already installed, it backs the database up first. For a new version, use .\update.ps1.
# Headless (no browser)? After it finishes: .\compose.ps1 exec api python -m homelab_kit.core.cli users create-admin <you>
# Windows PowerShell 5.1 or PowerShell 7.

# No $ErrorActionPreference = 'Stop': when its output is redirected, Windows PowerShell turns a native command's
# stderr (Docker's progress lines) into errors, and Stop would end the script on the first one. Every docker call is
# checked by its exit code instead.
$compose = Join-Path $PSScriptRoot 'compose.ps1'
$envFile = Join-Path (Join-Path $PSScriptRoot 'infra') '.env'
$options = $args

function Stop-Install([string]$Message) {
    [Console]::Error.WriteLine($Message)
    exit 1
}

# Stop with Docker's exit code if the last docker command failed, as `set -e` does in install.sh.
function Assert-LastCommand {
    if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
}

# True if a command succeeds, with its output hidden.
function Test-Quiet {
    $command = $args[0]
    $rest = @($args | Select-Object -Skip 1)
    $null = & $command @rest 2>&1
    return ($LASTEXITCODE -eq 0)
}

function Invoke-Cli { & $compose run --rm -T api python -m homelab_kit.core.cli @args }

# A setting as Compose sees it: from the environment if set there, else the last NAME= line of infra\.env.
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

# Only this user may read the file: on Windows, no inherited access and full control for this user alone.
function Protect-EnvFile {
    if ($env:OS -eq 'Windows_NT') {
        $me = [System.Security.Principal.WindowsIdentity]::GetCurrent().User.Value
        $null = & icacls $envFile /grant:r "*${me}:F"
        Assert-LastCommand
        $null = & icacls $envFile /inheritance:r
        Assert-LastCommand
    } else {
        & chmod 600 $envFile
        Assert-LastCommand
    }
}

$postgres = $false
if ($options.Count -gt 0) {
    if ($options[0] -ceq '--postgres') { $postgres = $true }
    else { Stop-Install "Unknown option: $($options[0]) (the only option is --postgres)" }
}

if (-not (Get-Command docker -ErrorAction SilentlyContinue)) {
    Stop-Install "Docker isn't installed. Install Docker Desktop, open it, then run this again."
}
if (-not (Test-Quiet docker compose version)) { Stop-Install 'This needs Docker Compose v2. Update Docker Desktop.' }
if (-not (Test-Quiet docker info)) {
    Stop-Install "Docker isn't running. Open Docker Desktop, wait for it to start, then run this again."
}

$url = Get-Setting 'HOMELAB_KIT_DATABASE_URL'
if ($url -like 'postgresql*' -and -not (Get-Setting 'HOMELAB_KIT_DB_PASSWORD')) {
    Stop-Install "HOMELAB_KIT_DATABASE_URL is a Postgres address, but HOMELAB_KIT_DB_PASSWORD isn't set. See infra/README.md, `"Postgres`"."
}

Write-Host 'Building...'
& $compose build
Assert-LastCommand

# "database at None" means no tables yet: a new install, or one that stopped before making the database.
$state = Invoke-Cli db current
Assert-LastCommand
$fresh = ($state -join "`n") -like '*database at None*'

if ($postgres) {
    if ($url -like 'postgresql*') {
        Write-Host 'Postgres is already set up.'
    } elseif ($url) {
        Stop-Install "HOMELAB_KIT_DATABASE_URL is already set to something else. See infra/README.md, `"Postgres`"."
    } elseif (-not $fresh) {
        Stop-Install ("This computer already has a Homelab Kit database on SQLite. Moving to Postgres would leave its " +
                      "data behind;`nsee infra/README.md, `"Postgres`".")
    } else {
        $bytes = New-Object byte[] 32
        $random = [System.Security.Cryptography.RandomNumberGenerator]::Create()
        $random.GetBytes($bytes)
        $random.Dispose()
        $password = -join ($bytes | ForEach-Object { $_.ToString('x2') })
        $text = ''
        $existing = ''
        if (Test-Path -LiteralPath $envFile) { $existing = [System.IO.File]::ReadAllText($envFile) }
        if ($existing -and -not $existing.EndsWith("`n")) {
            $text = "`n"  # the file's last line has no line ending: keep the new lines off it
        }
        # The line endings are separate strings: scripts/new_app.py renames HOMELAB_KIT only as a word of its own.
        $text += "HOMELAB_KIT_DB_PASSWORD=$password" + "`n"
        $text += "HOMELAB_KIT_DATABASE_URL=postgresql+psycopg://homelab_kit:$password@db:5432/homelab_kit" + "`n"
        try {
            # UTF-8 without a byte order mark, which Compose reads; Windows PowerShell's own cmdlets would add one.
            [System.IO.File]::AppendAllText($envFile, $text, (New-Object System.Text.UTF8Encoding($false)))
        } catch {
            Stop-Install "Couldn't write infra\.env: $($_.Exception.Message)"
        }
        Protect-EnvFile
        Write-Host 'Wrote a random Postgres password to infra\.env (only you can read the file).'
        $url = 'postgresql'
    }
}

# The key that encrypts host passwords and the app's SSH key (var/data/secrets.enc in the volume). New installs only:
# an older one already has its key file in the volume.
if ($fresh -and -not (Get-Setting 'HOMELAB_KIT_SECRET_KEY')) {
    $bytes = New-Object byte[] 32
    $random = [System.Security.Cryptography.RandomNumberGenerator]::Create()
    $random.GetBytes($bytes)
    $random.Dispose()
    $key = [Convert]::ToBase64String($bytes).Replace('+', '-').Replace('/', '_')
    $existing = ''
    if (Test-Path -LiteralPath $envFile) { $existing = [System.IO.File]::ReadAllText($envFile) }
    $text = ''
    if ($existing -and -not $existing.EndsWith("`n")) { $text = "`n" }
    $text += "HOMELAB_KIT_SECRET_KEY=$key" + "`n"
    try {
        [System.IO.File]::AppendAllText($envFile, $text, (New-Object System.Text.UTF8Encoding($false)))
    } catch {
        Stop-Install "Couldn't write infra\.env: $($_.Exception.Message)"
    }
    Protect-EnvFile
    Write-Host 'Wrote a random key for saved host passwords to infra\.env (only you can read the file). Keep a copy:'
    Write-Host 'without it, the saved passwords in a backup of the volume cannot be read.'
}

if (-not $fresh) {
    Write-Host 'There is a database already, so backing it up first...'
    Invoke-Cli backup now --label pre-install
    Assert-LastCommand
}

Write-Host 'Starting the API, the web UI and the worker (this can take half a minute)...'
& $compose up -d --wait
if ($LASTEXITCODE -ne 0) {
    Stop-Install ("It didn't start. If the message above says a port is already in use, another copy is running " +
                  "there,`nor set HOMELAB_KIT_API_PORT in infra\.env. Otherwise see what went wrong with: " +
                  ".\compose.ps1 logs --tail 50 api")
}

$port = Get-Setting 'HOMELAB_KIT_API_PORT'
if (-not $port) { $port = '8150' }
Write-Host ''
# Exit 0 with the code while setup is needed; 1 once an admin exists. The code is in the API's log too.
$code = & $compose exec -T api python -m homelab_kit.core.cli setup code 2>$null
if ($LASTEXITCODE -eq 0 -and $code) {
    Write-Host "Done. To finish, open http://127.0.0.1:$port/setup and make the first admin there."
    Write-Host 'The setup wizard asks for this one-time code:'
    Write-Host ''
    Write-Host "    $(@($code)[-1])"
    Write-Host ''
    Write-Host "(It's also in the API's log: .\compose.ps1 logs api. It stops working once the admin exists.)"
} else {
    Write-Host "Done. Open http://127.0.0.1:$port and sign in as an admin; add everyone else on the People page."
}
Write-Host 'It answers on this computer only. To use it from your other devices, see infra/README.md,'
Write-Host "`"Run it on a Mac for your tailnet`" (tailscale serve --bg http://127.0.0.1:$port)."
if (-not (Get-Setting 'HOMELAB_KIT_NOTIFICATIONS__EMAIL__HOST')) {
    Write-Host 'Email notifications are off until you set them up: infra/README.md, "Notifications".'
}
Write-Host 'To install a newer version later, get the new files and run .\update.ps1.'
