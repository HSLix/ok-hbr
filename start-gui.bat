@echo off
cd /d "%~dp0" || exit /b 1
set "OK_DISABLE_PYAPPIFY=1"
uv run python -m ok gui --config config:config %*
if errorlevel 1 pause
