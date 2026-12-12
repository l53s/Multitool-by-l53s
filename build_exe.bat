@echo off
setlocal
title l53s // MULTITOOL - build exe
cd /d "%~dp0"

rem ------------------------------------------------------------------
rem  Builds dist\Multitool.exe with the l53s icon.
rem  Always shows first what will happen and asks before doing anything.
rem ------------------------------------------------------------------

where python >nul 2>nul
if errorlevel 1 goto nopython

set "MISSING="
set "S_CTK=installed"
set "S_PYI=installed"
python -c "import customtkinter" >nul 2>nul
if errorlevel 1 (
    set "MISSING=%MISSING% customtkinter"
    set "S_CTK=MISSING - will be installed"
)
python -c "import PyInstaller" >nul 2>nul
if errorlevel 1 (
    set "MISSING=%MISSING% pyinstaller"
    set "S_PYI=MISSING - will be installed"
)

echo.
echo  ================================================================
echo    l53s // MULTITOOL  -  build Multitool.exe
echo  ================================================================
echo.
echo   What this script does:
if defined MISSING echo     1. installs the missing Python packages listed below
echo     2. packs Python and the tool into one file:  dist\Multitool.exe
echo     3. copies a short help text next to it and opens the folder
echo   Your source files are not changed. Nothing else on this PC is changed.
echo.
echo   Python packages needed:
echo.
echo     customtkinter : draws the window and buttons
echo                     https://pypi.org/project/customtkinter/
echo                     status: %S_CTK%
echo.
echo     pyinstaller   : packs Python and the tool into one .exe file
echo                     https://pypi.org/project/pyinstaller/
echo                     status: %S_PYI%
echo.
if not defined MISSING goto ask
echo   Install command that will run:
echo     python -m pip install --user%MISSING%
echo.
echo   pip may also install small helper packages these need.
echo   "--user" = only for your Windows user, no admin rights needed.
echo   To remove them later:  python -m pip uninstall%MISSING%
echo.

:ask
choice /c YN /n /m "  Continue? [Y]es / [N]o: "
if errorlevel 2 goto cancel

if not defined MISSING goto build
echo.
echo  [*] Installing:%MISSING%
python -m pip install --user%MISSING%
if errorlevel 1 goto failed

:build
echo.
echo  [*] Building, this takes about a minute ...
echo.
python -m PyInstaller --noconfirm --clean --onefile --windowed --name Multitool --icon icon.ico ^
  --add-data "icon.ico;." --add-data "l53s_ui\blank.ico;l53s_ui" --collect-data customtkinter main.py
if errorlevel 1 goto failed
copy /y "assets\Pin to Start for quick access.txt" "dist\" >nul
echo.
echo  [+] Done:  %~dp0dist\Multitool.exe
echo      The folder "build" and the file "Multitool.spec" are only build leftovers.
echo.
explorer /select,"%~dp0dist\Multitool.exe"
pause
exit /b 0

:nopython
echo.
echo  [-] Python was not found. Install it from https://www.python.org/downloads/
echo      and tick "Add python.exe to PATH". Nothing was changed.
echo.
pause
exit /b 1

:cancel
echo.
echo  [*] Cancelled. Nothing was installed or built.
echo.
pause
exit /b 0

:failed
echo.
echo  [-] Something went wrong. See the messages above.
echo.
pause
exit /b 1
