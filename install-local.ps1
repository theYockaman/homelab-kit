# Install Homelab Kit on this Windows computer without Docker. Safe to run again. From any folder:
#   .\install-local.ps1               install or update, start it now and at every sign-in; asks nothing
# A new install ends with the setup address and its one-time code: you make the first admin in the browser.
# Headless? .venv\Scripts\homelab_kit.exe users create-admin <you> makes it instead, and closes the setup wizard.
#   .\install-local.ps1 -NoAutostart  the same, but don't start it at sign-in (start it with scripts\local\start.ps1)
#   .\install-local.ps1 -Uninstall    stop it and remove the sign-in task (your data in var\ stays)
# Needs uv (https://docs.astral.sh/uv/) and Node.js 20+ (https://nodejs.org). Saved host passwords and the app's SSH key
# go to Windows Credential Manager. It answers on http://127.0.0.1:8150, on this computer only.
[CmdletBinding()]
param([switch]$NoAutostart, [switch]$Uninstall)
# Not 'Stop': Windows PowerShell 5.1 turns any stderr line from a redirected native command into an error.
# Every native command's exit code is checked instead, and cmdlets that must succeed say -ErrorAction Stop.
$ErrorActionPreference = 'Continue'
Set-Location -LiteralPath $PSScriptRoot -ErrorAction Stop
$task = 'Homelab Kit'
$env:UV_LINK_MODE = 'copy'           # OneDrive and some antivirus setups refuse uv's hard links
$env:HOMELAB_KIT_ENV = 'prod'

function Stop-Install([string]$Message) {
    Write-Host $Message -ForegroundColor Red
    exit 1
}

function Assert-LastCommand([string]$What) {
    if ($LASTEXITCODE -ne 0) { Stop-Install "$What failed (exit code $LASTEXITCODE)." }
}

function Stop-Running {
    if (Get-ScheduledTask -TaskName $task -ErrorAction SilentlyContinue) { Stop-ScheduledTask -TaskName $task }
    $root = [regex]::Escape((Get-Location).Path)
    Get-CimInstance Win32_Process -Filter "Name = 'python.exe' OR Name = 'homelab-kit-api.exe'" |
        Where-Object { $_.CommandLine -match $root -or $_.ExecutablePath -match $root } |
        ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }
}

if ($Uninstall) {
    Stop-Running
    if (Get-ScheduledTask -TaskName $task -ErrorAction SilentlyContinue) {
        Unregister-ScheduledTask -TaskName $task -Confirm:$false -ErrorAction Stop
    }
    Write-Host "Stopped Homelab Kit and removed the sign-in task. Your data is still in var\; delete the folder to remove it."
    exit 0
}

if (-not (Get-Command uv -ErrorAction SilentlyContinue)) {
    Stop-Install ("uv isn't installed. Install it (https://docs.astral.sh/uv/getting-started/installation/), " +
                  "open a new terminal, then run this again.")
}
if (-not (Get-Command npm -ErrorAction SilentlyContinue)) {
    Stop-Install 'Node.js isn''t installed. Install the LTS version from https://nodejs.org, open a new terminal, then run this again.'
}

Stop-Running   # an update replaces files the running app has open

Write-Host 'Installing Python packages...'
& uv sync --frozen --no-dev --package homelab-kit-api
Assert-LastCommand 'uv sync'

# Windows Smart App Control / App Control can block SQLAlchemy's compiled speed-ups. SQLAlchemy runs without them,
# a little slower, so set the blocked files aside when that happens.
& .venv\Scripts\python.exe -c "import sqlalchemy.orm" 2>$null
if ($LASTEXITCODE -ne 0) {
    $blocked = Get-ChildItem .venv\Lib\site-packages\sqlalchemy -Recurse -Filter *.pyd
    if (-not $blocked) { Stop-Install 'SQLAlchemy does not load. See: .venv\Scripts\python.exe -c "import sqlalchemy.orm"' }
    $blocked | ForEach-Object { Rename-Item -LiteralPath $_.FullName -NewName ($_.Name + '.blocked') -Force -ErrorAction Stop }
    & .venv\Scripts\python.exe -c "import sqlalchemy.orm"
    Assert-LastCommand 'Loading SQLAlchemy without its compiled parts'
    Write-Host 'Windows blocked SQLAlchemy''s compiled parts, so it uses its plain-Python ones.'
}

Write-Host 'Building the web UI...'
Push-Location apps\web
try {
    & npm ci --no-audit --no-fund
    Assert-LastCommand 'npm ci'
    & npm run build
    Assert-LastCommand 'Building the web UI'
} finally {
    Pop-Location
}

$cli = '.venv\Scripts\homelab_kit.exe'
$state = & $cli db current 2>&1
$fresh = ($state -join "`n") -like '*database at None*'
if (-not $fresh) {
    Write-Host 'There is a database already, so backing it up first...'
    & $cli backup now --label pre-install
    Assert-LastCommand 'The backup'
}
& $cli db upgrade
Assert-LastCommand 'Updating the database'

$start = Join-Path $PSScriptRoot 'scripts\local\start.ps1'
if (-not $NoAutostart) {
    $action = New-ScheduledTaskAction -Execute 'powershell.exe' `
        -Argument "-NoProfile -WindowStyle Hidden -ExecutionPolicy Bypass -File `"$start`"" -WorkingDirectory $PSScriptRoot
    $trigger = New-ScheduledTaskTrigger -AtLogOn -User "$env:USERDOMAIN\$env:USERNAME"
    $settings = New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries `
        -ExecutionTimeLimit ([TimeSpan]::Zero) -RestartCount 3 -RestartInterval (New-TimeSpan -Minutes 1)
    Register-ScheduledTask -TaskName $task -Action $action -Trigger $trigger -Settings $settings `
        -Description 'Homelab Kit: the API, web UI and worker, for this user only.' -Force -ErrorAction Stop | Out-Null
    Start-ScheduledTask -TaskName $task -ErrorAction Stop
} else {
    Start-Process powershell.exe -WindowStyle Hidden -ArgumentList '-NoProfile', '-ExecutionPolicy', 'Bypass', '-File', "`"$start`""
}

$port = if ($env:HOMELAB_KIT_API_PORT) { $env:HOMELAB_KIT_API_PORT } else { '8150' }
Write-Host 'Starting...'
$up = $false
# The first start can take a minute or two on Windows (compiling, and antivirus scanning the new files).
foreach ($i in 1..180) {
    try {
        $null = Invoke-WebRequest -UseBasicParsing -TimeoutSec 2 "http://127.0.0.1:$port/livez"
        $up = $true
        break
    } catch {
        if ($i -eq 30) { Write-Host 'Still starting (the first start is the slowest)...' }
        Start-Sleep -Seconds 1
    }
}
if (-not $up) { Stop-Install "It didn't answer on port $port after 3 minutes. See the logs in var\logs." }
Write-Host ''
# Exit 0 with the code while setup is needed; 1 once an admin exists. The API printed it to var\logs too.
$code = & $cli setup code 2>$null
if ($LASTEXITCODE -eq 0 -and $code) {
    Write-Host "Done. To finish, open http://127.0.0.1:$port/setup and make the first admin there."
    Write-Host 'The setup wizard asks for this one-time code:'
    Write-Host ''
    Write-Host "    $(@($code)[-1])"
    Write-Host ''
    Write-Host '(It''s also in var\data\setup-code.txt. It stops working once the admin exists.)'
} else {
    Write-Host "Done. Open http://127.0.0.1:$port and sign in as an admin."
}
if (-not $NoAutostart) { Write-Host "It starts by itself when you sign in to Windows (Task Scheduler: '$task')." }
Write-Host 'To update later: get the new files, then run .\install-local.ps1 again. To remove: .\install-local.ps1 -Uninstall'
