@echo off
rem Publica una version nueva del instalador en GitHub (Release vN): quien tenga el instalador abierto ve el aviso
rem "Hay una version nueva" y se actualiza con un clic. Antes: subir VERSION en instalador_mods.pyw.
cd /d "%~dp0"
for /f %%v in ('powershell -NoProfile -Command "(Select-String -Path instalador_mods.pyw -Pattern '^VERSION = (\d+)').Matches[0].Groups[1].Value"') do set V=%%v
if "%V%"=="" (
  echo No encontre VERSION en instalador_mods.pyw
  pause
  exit /b 1
)
echo === Publicando la v%V% del instalador ===
call crear_exe.bat nopausa
if not exist "SC2 Mod Instalador.exe" (
  echo Falta "SC2 Mod Instalador.exe": no publico nada.
  pause
  exit /b 1
)
if exist sc2_mod_instalador.zip del sc2_mod_instalador.zip
powershell -NoProfile -Command "Compress-Archive -Path instalador_mods.pyw,jukebox.py,actualizar.py,crear_exe.bat,abrir_sin_exe.bat,publicar.bat,LEEME.txt -DestinationPath sc2_mod_instalador.zip"
findstr /x /c:"sc2_mod_instalador.zip" .gitignore >nul 2>nul || echo sc2_mod_instalador.zip>>.gitignore
set /p NOTAS=Que cambio en la v%V%? (una linea): 
git add .
git commit -m "v%V%: %NOTAS%"
git push
gh release create v%V% "SC2 Mod Instalador.exe" sc2_mod_instalador.zip --title "Instalador v%V%" --notes "%NOTAS%"
echo.
echo Listo: los instaladores abiertos van a ofrecer la v%V%.
pause
