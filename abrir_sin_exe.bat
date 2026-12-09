@echo off
cd /d "%~dp0"
where uv >nul 2>nul
if %errorlevel%==0 (
  uv run --python 3.13 instalador_mods.pyw
) else (
  python instalador_mods.pyw
)
