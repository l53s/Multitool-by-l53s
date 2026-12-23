@echo off
setlocal
title l53s // MULTITOOL - build exe
cd /d "%~dp0"

rem -----------------------------------------------------------------
rem  Builds dist\Multitool.exe with the l53s icon and ffmpeg built in
rem  so the Media module download / convert works out of the box.
rem  Fast rebuilds: packages and ffmpeg are reused, PyInstaller keeps
rem  its cache. Run  build_exe.bat update  to refresh yt-dlp and ffmpeg.
rem -----------------------------------------------------------------

where python >nul 2>nul
if errorlevel 1 goto nopython
rem  'where python' also matches the Microsoft-Store stub (WindowsApps\python.exe),
rem  which isn't a real interpreter. Confirm Python actually runs.
python -c "import sys" >nul 2>nul
if errorlevel 1 goto nopython

set "DOUPD="
if /i "%~1"=="update" set "DOUPD=1"

set "MISSING="
set "S_CTK=installed"
set "S_PYI=installed"
set "S_YTD=installed"

python -c "import customtkinter" >nul 2>nul
if not errorlevel 1 goto chk_pyi
set "MISSING=%MISSING% customtkinter"
set "S_CTK=MISSING - will be installed"
:chk_pyi
python -c "import PyInstaller" >nul 2>nul
if not errorlevel 1 goto chk_ytd
set "MISSING=%MISSING% pyinstaller"
set "S_PYI=MISSING - will be installed"
:chk_ytd
python -c "import yt_dlp" >nul 2>nul
if not errorlevel 1 goto chk_ffm
set "MISSING=%MISSING% yt-dlp"
set "S_YTD=MISSING - will be installed"
:chk_ffm
if defined DOUPD set "S_YTD=installed - will be UPDATED to newest now"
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
echo     1. installs any MISSING Python packages (nothing is re-downloaded
echo        if it is already there - fast rebuilds)
echo     2. reuses ffmpeg from the cache and builds it into the exe
echo     3. packs Python and the tool into one file:  dist\Multitool.exe
echo     4. copies a short help text next to it and opens the folder
echo   Your source files are not changed. Nothing else on this PC is changed.
echo.
echo   Python packages:
echo.
echo     customtkinter : draws the window and buttons
echo                     status: %S_CTK%
echo.
echo     yt-dlp        : downloads media for the Media module
echo                     status: %S_YTD%
echo                     Tip: run  build_exe.bat update  now and then to get
echo                     the newest yt-dlp and ffmpeg (YouTube changes often).
echo.
echo     pyinstaller   : packs Python and the tool into one .exe file
echo                     status: %S_PYI%
echo.
echo   ffmpeg          : merges video and audio for MP4 and makes MP3
echo                     status: %S_FFM%
echo                     Built INTO Multitool.exe - no separate install.
echo.
echo   For a QUICK test without building, just run:  pythonw main.py
echo.
if defined MISSING echo   Will run:  python -m pip install --user%MISSING%
if defined DOUPD echo   Will run:  python -m pip install --user --upgrade yt-dlp
echo.

:ask
choice /c YN /n /m "  Continue? [Y]es / [N]o: "
if errorlevel 2 goto cancel

if not defined MISSING goto ytdlp
echo.
echo  [*] Installing missing packages:%MISSING%
python -m pip install --user --disable-pip-version-check%MISSING%
if errorlevel 1 goto failed

:ytdlp
if not defined DOUPD goto ffmpeg
echo.
echo  [*] Updating yt-dlp to the newest version ...
python -m pip install --user --disable-pip-version-check --upgrade yt-dlp
if errorlevel 1 echo  [!] yt-dlp update failed - no internet? Continuing with what is installed.

:ffmpeg
rem  'update' also refreshes ffmpeg: drop the cached + local copies so the newest is fetched
if defined DOUPD del /q "ffmpeg.exe" "ffprobe.exe" "%FFCACHE%\ffmpeg.exe" "%FFCACHE%\ffprobe.exe" 2>nul
if exist "ffmpeg.exe" if exist "ffprobe.exe" goto build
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
set "FFNAME=ffmpeg-master-latest-win64-gpl.zip"
set "FFZIP=%TEMP%\l53s_ffmpeg.zip"
set "FFDIR=%TEMP%\l53s_ffmpeg"
set "FFSUMS=%TEMP%\l53s_ffmpeg.sha256"
curl -L --fail -o "%FFZIP%" "https://github.com/BtbN/FFmpeg-Builds/releases/download/latest/%FFNAME%"
if not errorlevel 1 goto ffverify
echo  [!] Could not download ffmpeg - no internet or blocked. Building WITHOUT it.
echo      The Media module will then explain how to add ffmpeg later; the rest works.
goto build

:ffverify
rem  Verify the download against BtbN's published checksum. If the published hash
rem  is unavailable we proceed (best effort); only a real MISMATCH aborts ffmpeg.
curl -L --fail -s -o "%FFSUMS%" "https://github.com/BtbN/FFmpeg-Builds/releases/download/latest/checksums.sha256"
if errorlevel 1 (
  echo  [*] No published checksum reachable - skipping ffmpeg verification.
  goto ffextract
)
set "FFEXPECT="
for /f "usebackq tokens=1,2" %%H in ("%FFSUMS%") do if /i "%%I"=="%FFNAME%" set "FFEXPECT=%%H"
if not defined FFEXPECT (
  echo  [*] ffmpeg is not listed in the checksum file - skipping verification.
  goto ffextract
)
set "FFGOT="
for /f "skip=1 tokens=* delims=" %%H in ('certutil -hashfile "%FFZIP%" SHA256') do if not defined FFGOT set "FFGOT=%%H"
set "FFGOT=%FFGOT: =%"
if /i "%FFEXPECT%"=="%FFGOT%" (
  echo  [+] ffmpeg checksum verified.
  goto ffextract
)
echo  [!] ffmpeg checksum MISMATCH - not using this download. Building WITHOUT ffmpeg.
del "%FFZIP%" 2>nul
del "%FFSUMS%" 2>nul
goto build

:ffextract
del "%FFSUMS%" 2>nul
rmdir /s /q "%FFDIR%" 2>nul
mkdir "%FFDIR%"
tar -xf "%FFZIP%" -C "%FFDIR%"
for /r "%FFDIR%" %%F in (ffmpeg.exe)  do if exist "%%F" copy /y "%%F" "ffmpeg.exe"  >nul
for /r "%FFDIR%" %%F in (ffprobe.exe) do if exist "%%F" copy /y "%%F" "ffprobe.exe" >nul
del "%FFZIP%" 2>nul
rmdir /s /q "%FFDIR%" 2>nul
if not exist "ffmpeg.exe" goto fffail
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
echo  [*] Building ... (PyInstaller reuses its cache, so this is faster than before)
echo.
python -m PyInstaller --noconfirm --onefile --windowed --name Multitool --icon icon.ico ^
  --add-data "icon.ico;." --add-data "l53s_ui\blank.ico;l53s_ui" ^
  --collect-data customtkinter --collect-all yt_dlp %FFARG% main.py
if errorlevel 1 goto failed
copy /y "assets\Pin to Start for quick access.txt" "dist\" >nul
rem  marker so Uninstall can recognise dist\ as a genuine, self-contained Multitool
rem  folder that is safe to remove whole (and never a random folder with a main.py)
> "dist\.l53s-multitool" echo l53s-multitool
echo.
echo  [+] Done:  %~dp0dist\Multitool.exe
echo      Everything - Python, ffmpeg, the tool - is inside that one file.
echo.
echo  [*] SHA256 (publish this with the release so updates can be verified):
for /f "skip=1 tokens=* delims=" %%H in ('certutil -hashfile "dist\Multitool.exe" SHA256') do if not defined MTHASH set "MTHASH=%%H"
echo      %MTHASH%  Multitool.exe
>"dist\Multitool.exe.sha256" echo %MTHASH%  Multitool.exe
echo      (also written to dist\Multitool.exe.sha256)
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
