# Run Homelab Kit's API (and the web UI it serves) and the worker from this checkout, logging to var\logs.
# install-local.ps1 sets this up to run at sign-in; run it by hand with: powershell -File scripts\local\start.ps1
$ErrorActionPreference = 'Continue'   # see install-local.ps1
$root = Resolve-Path (Join-Path $PSScriptRoot '..\..')
Set-Location -LiteralPath $root
$env:HOMELAB_KIT_ENV = 'prod'
$env:HOMELAB_KIT_ROOT = $root.Path
New-Item -ItemType Directory -Force var\logs | Out-Null
$python = Join-Path $root '.venv\Scripts\python.exe'

# The worker in the background; the API in the foreground, so the scheduled task runs as long as the API does.
$worker = Start-Process -FilePath $python -ArgumentList 'apps\worker\main.py' -WorkingDirectory $root -WindowStyle Hidden `
    -RedirectStandardOutput var\logs\worker.log -RedirectStandardError var\logs\worker.err.log -PassThru
try {
    & (Join-Path $root '.venv\Scripts\homelab-kit-api.exe') *> var\logs\api.log
} finally {
    if (-not $worker.HasExited) { Stop-Process -Id $worker.Id -Force }
}
