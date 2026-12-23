@echo off
setlocal
title l53s // MULTITOOL - display check
cd /d "%~dp0"
echo.
echo  Checks on this screen that nothing is torn while scrolling.
echo  The app opens and moves by itself. Takes about 5 minutes.
echo  Please don't use mouse and keyboard until it says RESULT.
echo.
where python >nul 2>nul
if errorlevel 1 goto nopython
python -c "import customtkinter" >nul 2>nul
if errorlevel 1 goto nopackage
python ui_check.py %*
echo.
if exist ui_check_report.txt start "" notepad ui_check_report.txt
pause
exit /b 0

:nopython
echo  [-] Python was not found. See build_exe.bat.
pause
exit /b 1

:nopackage
echo  [-] customtkinter is missing. Run build_exe.bat once, it installs it.
pause
exit /b 1
