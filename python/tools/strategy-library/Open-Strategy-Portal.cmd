@echo off
setlocal
cd /d "%~dp0..\.." || exit /b 1
if not defined WATCH_NAS_SSH (
  echo Set WATCH_NAS_SSH to your verified SSH host alias first.
  pause
  exit /b 1
)
if not defined WATCH_PYTHON set "WATCH_PYTHON=python"
if exist "%USERPROFILE%\.ssh\watch_portal_ed25519" (
  "%WATCH_PYTHON%" -B -m watch_alerts.strategy_view --identity "%USERPROFILE%\.ssh\watch_portal_ed25519"
) else (
  "%WATCH_PYTHON%" -B -m tools.strategy_desktop
)
if errorlevel 1 pause
