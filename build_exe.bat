@echo off
setlocal
title l53s // MULTITOOL - build exe
cd /d "%~dp0"

rem -----------------------------------------------------------------
rem  Builds dist\Multitool.exe with the l53s icon and ffmpeg built in
rem  so the Media module download / convert works out of the box.
rem  Shows what will happen and asks before doing anything.
rem -----------------------------------------------------------------

where python >nul 2>nul
if errorlevel 1 goto nopython

set "MISSING="
set "S_CTK=installed"
set "S_PYI=installed"

python -c "import customtkinter" >nul 2>nul
if not errorlevel 1 goto chk_pyi
set "MISSING=%MISSING% customtkinter"
set "S_CTK=MISSING - will be installed"
:chk_pyi
python -c "import PyInstaller" >nul 2>nul
if not errorlevel 1 goto chk_ffm
set "MISSING=%MISSING% pyinstaller"
set "S_PYI=MISSING - will be installed"
:chk_ffm
set "FFCACHE=%LOCALAPPDATA%\l53s\ffmpeg"
set "S_FFM=will be downloaded once, then cached - later builds skip it"
if exist "%FFCACHE%\ffmpeg.exe" if exist "%FFCACHE%\ffprobe.exe" set "S_FFM=cached - no download needed"
if exist "ffmpeg.exe" if exist "ffprobe.exe" set "S_FFM=already in this folder"

echo.
echo  ================================================================
echo    l53s // MULTITOOL  -  build Multitool.exe
echo  ================================================================
echo.
echo   What this script does:
echo     1. installs needed Python packages and updates yt-dlp
echo     2. downloads ffmpeg once if needed and builds it into the exe
echo     3. packs Python and the tool into one file:  dist\Multitool.exe
echo     4. copies a short help text next to it and opens the folder
echo   Your source files are not changed. Nothing else on this PC is changed.
echo.
echo   Python packages:
echo.
echo     customtkinter : draws the window and buttons
echo                     https://pypi.org/project/customtkinter/
echo                     status: %S_CTK%
echo.
echo     yt-dlp        : downloads media for the Media module
echo                     https://pypi.org/project/yt-dlp/
echo                     status: always updated to the newest version
echo                     YouTube changes often, so the newest yt-dlp is needed.
echo.
echo     pyinstaller   : packs Python and the tool into one .exe file
echo                     https://pypi.org/project/pyinstaller/
echo                     status: %S_PYI%
echo.
echo   ffmpeg          : merges video and audio for MP4 and makes MP3
echo                     https://github.com/BtbN/FFmpeg-Builds  GPL build
echo                     status: %S_FFM%
echo                     It is built INTO Multitool.exe, so the single file
echo                     just works - no separate install, nothing on PATH.
echo                     Downloaded once and kept in %%LOCALAPPDATA%%\l53s,
echo                     so rebuilding from a fresh unzip never downloads it again.
echo.
echo   Commands that will run after you confirm:
if defined MISSING echo     python -m pip install --user%MISSING%
echo     python -m pip install --user --upgrade yt-dlp
echo.
echo   "--user" = only for your Windows user, no admin rights needed.
echo.

:ask
choice /c YN /n /m "  Continue? [Y]es / [N]o: "
if errorlevel 2 goto cancel

if not defined MISSING goto ytdlp
echo.
echo  [*] Installing:%MISSING%
python -m pip install --user --disable-pip-version-check%MISSING%
if errorlevel 1 goto failed

:ytdlp
echo.
echo  [*] Updating yt-dlp to the newest version ...
python -m pip install --user --disable-pip-version-check --upgrade yt-dlp
if errorlevel 1 echo  [!] yt-dlp update failed - no internet? Continuing with what is installed.

:ffmpeg
if exist "ffmpeg.exe" if exist "ffprobe.exe" goto build
rem 1) reuse a cached copy so a fresh unzip never has to download ffmpeg again
if not exist "%FFCACHE%\ffmpeg.exe" goto ffdownload
if not exist "%FFCACHE%\ffprobe.exe" goto ffdownload
echo.
echo  [*] Reusing ffmpeg from the cache - no download needed.
copy /y "%FFCACHE%\ffmpeg.exe"  "ffmpeg.exe"  >nul
copy /y "%FFCACHE%\ffprobe.exe" "ffprobe.exe" >nul
goto build

:ffdownload
echo.
echo  [*] Downloading ffmpeg - first build only, it is cached afterwards ...
set "FFZIP=%TEMP%\l53s_ffmpeg.zip"
set "FFDIR=%TEMP%\l53s_ffmpeg"
curl -L --fail -o "%FFZIP%" "https://github.com/BtbN/FFmpeg-Builds/releases/download/latest/ffmpeg-master-latest-win64-gpl.zip"
if not errorlevel 1 goto ffextract
echo  [!] Could not download ffmpeg - no internet or blocked. Building WITHOUT it.
echo      The Media module will then explain how to add ffmpeg later; the rest works.
goto build

:ffextract
rmdir /s /q "%FFDIR%" 2>nul
mkdir "%FFDIR%"
tar -xf "%FFZIP%" -C "%FFDIR%"
for /r "%FFDIR%" %%F in (ffmpeg.exe)  do copy /y "%%F" "ffmpeg.exe"  >nul
for /r "%FFDIR%" %%F in (ffprobe.exe) do copy /y "%%F" "ffprobe.exe" >nul
del "%FFZIP%" 2>nul
rmdir /s /q "%FFDIR%" 2>nul
if not exist "ffmpeg.exe" goto fffail
rem 2) save into the cache so later builds skip the download entirely
if not exist "%FFCACHE%" mkdir "%FFCACHE%" >nul 2>nul
copy /y "ffmpeg.exe"  "%FFCACHE%\ffmpeg.exe"  >nul 2>nul
copy /y "ffprobe.exe" "%FFCACHE%\ffprobe.exe" >nul 2>nul
goto build

:fffail
echo  [!] ffmpeg extract failed; building without it.

:build
set "FFARG="
if exist "ffmpeg.exe" if exist "ffprobe.exe" set "FFARG=--add-binary ffmpeg.exe;. --add-binary ffprobe.exe;."
echo.
echo  [*] Building, this takes a minute or two ...
echo.
python -m PyInstaller --noconfirm --clean --onefile --windowed --name Multitool --icon icon.ico ^
  --add-data "icon.ico;." --add-data "l53s_ui\blank.ico;l53s_ui" ^
  --collect-data customtkinter --collect-all yt_dlp %FFARG% main.py
if errorlevel 1 goto failed
copy /y "assets\Pin to Start for quick access.txt" "dist\" >nul
echo.
echo  [+] Done:  %~dp0dist\Multitool.exe
echo      Everything - Python, ffmpeg, the tool - is inside that one file.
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
