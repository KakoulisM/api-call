Param(
    [int]$Year = 2025,
    [string]$Event = "",
    [string]$PythonExe = ".\.venv\Scripts\python.exe",
    [switch]$UseOpenF1,
    [string]$OpenF1SessionKey = ""
)

# This wrapper calls fetch_fp1_save_local.py with --latest, skipping if run marker exists
$scriptPath = Split-Path -Parent $MyInvocation.MyCommand.Definition
Push-Location $scriptPath

$args = "--year $Year --latest"
if ($Event -ne "") { $args += " --event \"$Event\"" }
if ($UseOpenF1) { $args += " --use-openf1 --openf1-session-key $OpenF1SessionKey" }

Write-Output "Running: $PythonExe fetch_latest_save_local.py $args"
& $PythonExe fetch_latest_save_local.py $args

Pop-Location
