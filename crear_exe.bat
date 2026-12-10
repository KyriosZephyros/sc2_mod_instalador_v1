@echo off
cd /d "%~dp0"
echo Creando "SC2 Mod Instalador.exe" (solo hace falta una vez)...
where uv >nul 2>nul
if %errorlevel%==0 (
  uvx --python 3.13 --from pyinstaller pyinstaller --noconfirm --onefile --windowed --name "SC2 Mod Instalador" instalador_mods.pyw
) else (
  python -m pip install --user pyinstaller
  python -m PyInstaller --noconfirm --onefile --windowed --name "SC2 Mod Instalador" instalador_mods.pyw
)
echo.
if exist "dist\SC2 Mod Instalador.exe" (
  copy /y "dist\SC2 Mod Instalador.exe" . >nul
  echo Listo: "SC2 Mod Instalador.exe" quedo en esta carpeta.
) else (
  echo No se pudo crear el exe: manda una captura de esta ventana.
)
if not "%1"=="nopausa" pause
