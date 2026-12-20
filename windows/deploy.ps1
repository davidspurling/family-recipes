# Upload the recipe site to the web host with WinSCP.
#
#   windows\deploy.bat             upload new and changed files
#   windows\deploy.bat -Preview    list what would be uploaded, upload nothing
#
# Steps:
#  1. Upload files that are newer here than on the server.
#  2. Make run.sh and the admin scripts executable.
# Nothing is ever deleted on the server. Keep the site's data (database,
# logs, secret key) outside the app folder - set in server.env, which is
# uploaded too - so a deploy never touches it.
#
# Gunicorn keeps running the old code until it is restarted, so restart the
# daemon after a deploy that changes Python files or templates.
#
# Server details come from deploy.config.psd1, next to this script (keep it
# private). To set it up, copy deploy.config.example.psd1 to
# deploy.config.psd1 and fill it in.

param([switch]$Preview)

$ErrorActionPreference = "Stop"
$LocalDir = Split-Path -Parent $PSScriptRoot      # the site folder, above windows\

# ---- Settings ----
$configFile = Join-Path $PSScriptRoot "deploy.config.psd1"
if (-not (Test-Path $configFile)) {
    Write-Host "Missing deploy.config.psd1 - copy deploy.config.example.psd1 to deploy.config.psd1 and fill it in." -ForegroundColor Red
    exit 1
}
$config = Import-PowerShellDataFile $configFile

foreach ($key in "User", "Host", "HostKey", "KeyFile", "RemoteDir") {
    if (-not $config[$key]) {
        Write-Host "deploy.config.psd1 is missing a value for $key" -ForegroundColor Red
        exit 1
    }
}

$Site      = "sftp://$($config.User)@$($config.Host)/"
$HostKey   = $config.HostKey
$KeyFile   = $config.KeyFile -replace '^~', $HOME
$RemoteDir = $config.RemoteDir
$WinScp    = if ($config.WinScp) { $config.WinScp } else { "C:\Program Files (x86)\WinSCP\WinSCP.com" }

# Local-only files that never go to the server. .venv/ on the server is its
# own Python environment and must not be overwritten from here (my_env/ is
# the old one).
# windows/ is these PC scripts; make_cookbook.py builds the cookbook on a PC,
# get_live_db.py copies the live database to the PC, and
# check_ingredient_lines.py checks that copy.
$Exclude = "| .git/; .claude/; .vscode/; __pycache__/; *.pyc; my_env/; .venv/; local_data/; logs/; *.backup; .gitignore; .gitattributes; CLAUDE.md; BACKLOG.md; HANDOFF.md; windows/; tests/; .pytest_cache/; .ruff_cache/; .github/; pytest.ini; ruff.toml; requirements-dev.txt; tools/; make_cookbook.py; get_live_db.py; check_ingredient_lines.py; check_nutrition_gaps.py; data/; demo_data/; docs/"
# ------------------

if (-not (Test-Path $WinScp)) {
    Write-Host "WinSCP.com not found at $WinScp - set WinScp in deploy.config.psd1" -ForegroundColor Red
    exit 1
}
if (-not (Test-Path $KeyFile)) {
    Write-Host "SSH key not found at $KeyFile - check KeyFile in deploy.config.psd1" -ForegroundColor Red
    exit 1
}

$previewFlag = ""
if ($Preview) { $previewFlag = "-preview" }

$commands = @(
    "option confirm off",
    "open $Site -hostkey=`"$HostKey`" -privatekey=`"$KeyFile`"",
    "synchronize remote $previewFlag -criteria=time -transfer=binary -filemask=`"$Exclude`" `"$LocalDir`" `"$RemoteDir`""
)
if (-not $Preview) {
    $commands += "chmod 755 `"$RemoteDir/run.sh`""
    $commands += "chmod 755 `"$RemoteDir/scripts/*.py`""
    $commands += "chmod 755 `"$RemoteDir/scripts/*.sh`""
}
$commands += "exit"

$scriptFile = Join-Path $env:TEMP "recipe_deploy.winscp"
$commands | Set-Content -Path $scriptFile -Encoding ASCII

try {
    & $WinScp /script="$scriptFile"
    $code = $LASTEXITCODE
}
finally {
    Remove-Item $scriptFile -ErrorAction SilentlyContinue
}

if ($code -ne 0) {
    Write-Host "`nDeploy FAILED (WinSCP exit code $code)" -ForegroundColor Red
    exit $code
}
if ($Preview) {
    Write-Host "`nPreview only - nothing was uploaded." -ForegroundColor Yellow
} else {
    Write-Host "`nDeploy complete." -ForegroundColor Green
    Write-Host "Restart the Gunicorn daemon so the site picks up the new code." -ForegroundColor Yellow
}
