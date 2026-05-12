# Launcher for scan_loop.py — handles paths with spaces correctly.
# Run once to start the background scan loop. Ctrl+C or Stop-Process to end it.
$root = Split-Path -Parent $PSScriptRoot
$py   = Join-Path $root ".venv-win\Scripts\python.exe"
$scr  = Join-Path $root "scripts\scan_loop.py"
& $py $scr
