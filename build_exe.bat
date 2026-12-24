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
rem  yt-dlp needs 3.11. On an older Python pip would quietly install an old yt-dlp.
python -c "import sys; sys.exit(sys.version_info < (3, 11))"
if errorlevel 1 goto oldpython
rem  A virtual environment has no place for --user packages.
set "PIPUSER=--user "
python -c "import sys; sys.exit(sys.prefix != sys.base_prefix)"
if errorlevel 1 set "PIPUSER="

set "DOUPD="
if /i "%~1"=="update" set "DOUPD=1"

rem  The packages and their versions are listed in requirements.txt.
set "MISSING="
set "S_CTK=installed"
set "S_PYI=installed"
set "S_YTD=installed"

python -c "from importlib.metadata import version as v; a = tuple(int(x) for x in v('customtkinter').split('.')[:3]); raise SystemExit(not (5, 2, 2) <= a < (7,))" >nul 2>nul
if not errorlevel 1 goto chk_pyi
set "MISSING=1"
set "S_CTK=MISSING or another version - will be installed"
:chk_pyi
python -c "import PyInstaller" >nul 2>nul
if not errorlevel 1 goto chk_ytd
set "MISSING=1"
set "S_PYI=MISSING - will be installed"
:chk_ytd
rem  yt_dlp_ejs: the scripts yt-dlp needs for YouTube
python -c "import yt_dlp, yt_dlp_ejs" >nul 2>nul
if not errorlevel 1 goto chk_ffm
set "MISSING=1"
set "S_YTD=MISSING or incomplete - will be installed"
:chk_ffm
if defined DOUPD set "S_YTD=installed - will be UPDATED to newest now"
set "FFCACHE=%LOCALAPPDATA%\l53s\ffmpeg"
rem  written next to the cached ffmpeg when no checksum was available to verify it
set "FFMARK=%FFCACHE%\UNVERIFIED.txt"
set "S_FFM=will be downloaded once, then cached - later builds skip it"
if exist "%FFCACHE%\ffmpeg.exe" if exist "%FFCACHE%\ffprobe.exe" set "S_FFM=cached - no download needed"
if exist "ffmpeg.exe" if exist "ffprobe.exe" set "S_FFM=already in this folder"
if exist "%FFMARK%" set "S_FFM=%S_FFM% - UNVERIFIED (no checksum was available)"
if defined DOUPD set "S_FFM=will be re-downloaded (falls back to cache if offline)"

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
echo     yt-dlp        : downloads media for the Media module (with yt-dlp-ejs for YouTube)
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
if defined MISSING echo   Will run:  python -m pip install %PIPUSER%-r requirements.txt
if defined DOUPD echo   Will run:  python -m pip install %PIPUSER%--upgrade "yt-dlp[default]"
echo.

:ask
choice /c YN /n /m "  Continue? [Y]es / [N]o: "
if errorlevel 2 goto cancel

if not defined MISSING goto ytdlp
echo.
echo  [*] Installing missing packages ...
python -m pip install %PIPUSER%--disable-pip-version-check -r requirements.txt
if errorlevel 1 goto failed

:ytdlp
if not defined DOUPD goto ffmpeg
echo.
echo  [*] Updating yt-dlp to the newest version ...
python -m pip install %PIPUSER%--disable-pip-version-check --upgrade "yt-dlp[default]"
if errorlevel 1 echo  [!] yt-dlp update failed - no internet? Continuing with what is installed.

rem  FFSTATE is repeated in the final text, so an unverified or missing ffmpeg is noticed.
:ffmpeg
set "FFSTATE=NOT included - MP3 and high-quality MP4 need it"
if defined DOUPD goto ffdownload
if exist "ffmpeg.exe" if exist "ffprobe.exe" goto fflocal
if exist "%FFCACHE%\ffmpeg.exe" if exist "%FFCACHE%\ffprobe.exe" goto ffcached
goto ffdownload

:ffcached
echo.
echo  [*] Using ffmpeg from the cache.
copy /y "%FFCACHE%\ffmpeg.exe"  "ffmpeg.exe"  >nul
copy /y "%FFCACHE%\ffprobe.exe" "ffprobe.exe" >nul
:fflocal
set "FFSTATE=included (existing copy)"
if exist "%FFMARK%" set "FFSTATE=included (existing copy) - UNVERIFIED, no checksum was available"
goto build

rem  Everything below works in %TEMP%. The ffmpeg already in this folder and in the cache
rem  is only replaced once the new one is downloaded, checked and unpacked.
:ffdownload
echo.
echo  [*] Downloading ffmpeg - it is cached for later builds ...
set "FFNAME=ffmpeg-master-latest-win64-gpl.zip"
set "FFZIP=%TEMP%\l53s_ffmpeg.zip"
set "FFDIR=%TEMP%\l53s_ffmpeg"
set "FFSUMS=%TEMP%\l53s_ffmpeg.sha256"
set "FFVERIFIED="
curl -L --fail -o "%FFZIP%" "https://github.com/BtbN/FFmpeg-Builds/releases/download/latest/%FFNAME%"
if errorlevel 1 goto ffnodownload

rem  Verify against BtbN's published checksum. A MISMATCH always rejects the download. If no
rem  checksum can be fetched, it is only used after a clear yes, and marked as UNVERIFIED.
curl -L --fail -s -o "%FFSUMS%" "https://github.com/BtbN/FFmpeg-Builds/releases/download/latest/checksums.sha256"
if errorlevel 1 goto ffunverified
set "FFEXPECT="
for /f "usebackq tokens=1,2" %%H in ("%FFSUMS%") do if /i "%%I"=="%FFNAME%" set "FFEXPECT=%%H"
if not defined FFEXPECT goto ffunverified
set "FFGOT="
for /f "skip=1 tokens=* delims=" %%H in ('certutil -hashfile "%FFZIP%" SHA256') do if not defined FFGOT set "FFGOT=%%H"
if not defined FFGOT goto ffunverified
set "FFGOT=%FFGOT: =%"
if /i not "%FFEXPECT%"=="%FFGOT%" goto ffmismatch
echo  [+] ffmpeg checksum verified.
set "FFVERIFIED=1"
goto ffextract

:ffunverified
echo  [!] ffmpeg is UNVERIFIED: no published checksum could be checked, so nobody knows
echo      whether this is the real file. It would become part of Multitool.exe.
choice /c YN /n /d N /t 60 /m "      Use it anyway? [Y]es / [N]o (No after 60 seconds): "
if not errorlevel 1 goto ffrefused
if errorlevel 2 goto ffrefused

:ffextract
rmdir /s /q "%FFDIR%" 2>nul
mkdir "%FFDIR%"
tar -xf "%FFZIP%" -C "%FFDIR%"
set "FFNEW="
set "FPNEW="
for /r "%FFDIR%" %%F in (ffmpeg.exe)  do if exist "%%F" set "FFNEW=%%F"
for /r "%FFDIR%" %%F in (ffprobe.exe) do if exist "%%F" set "FPNEW=%%F"
if not defined FFNEW goto ffnoextract
if not defined FPNEW goto ffnoextract
rem  The two belong together: put both next to the old ones first and swap them only when
rem  both copies worked. If the second swap fails, the old ffmpeg.exe is put back.
copy /y "%FFNEW%" "ffmpeg.exe.new"  >nul
if errorlevel 1 goto ffnoextract
copy /y "%FPNEW%" "ffprobe.exe.new" >nul
if errorlevel 1 goto ffnoextract
if exist "ffmpeg.exe" move /y "ffmpeg.exe" "ffmpeg.exe.old" >nul
if exist "ffmpeg.exe" goto ffnoextract
move /y "ffmpeg.exe.new" "ffmpeg.exe" >nul
if not exist "ffmpeg.exe" goto ffswapback
move /y "ffprobe.exe.new" "ffprobe.exe" >nul
if exist "ffprobe.exe.new" goto ffswapback
if not exist "%FFCACHE%" mkdir "%FFCACHE%" >nul 2>nul
copy /y "ffmpeg.exe"  "%FFCACHE%\ffmpeg.exe"  >nul 2>nul
copy /y "ffprobe.exe" "%FFCACHE%\ffprobe.exe" >nul 2>nul
set "FFSTATE=included, checksum verified"
if defined FFVERIFIED del "%FFMARK%" 2>nul
if not defined FFVERIFIED set "FFSTATE=included - UNVERIFIED, no checksum was available"
if not defined FFVERIFIED echo No checksum was available when this ffmpeg was downloaded.> "%FFMARK%"
call :ffcleanup
goto build

:ffnodownload
echo  [!] Could not download ffmpeg - no internet or blocked.
goto fffallback
:ffrefused
echo  [*] The unverified ffmpeg is not used.
goto fffallback
:ffmismatch
echo  [!] ffmpeg checksum MISMATCH - this download is not used.
goto fffallback
:ffnoextract
echo  [!] Could not unpack ffmpeg or put it in place.
goto fffallback
:ffswapback
echo  [!] Could not replace the old ffmpeg - is it in use?
del "ffmpeg.exe" 2>nul
if exist "ffmpeg.exe.old" move /y "ffmpeg.exe.old" "ffmpeg.exe" >nul

:fffallback
call :ffcleanup
if exist "ffmpeg.exe" if exist "ffprobe.exe" goto ffkeep
if exist "%FFCACHE%\ffmpeg.exe" if exist "%FFCACHE%\ffprobe.exe" goto ffkeep
echo      Building WITHOUT ffmpeg. The Media module will then explain how to add it
echo      later; the rest works.
goto build
:ffkeep
echo  [!] ffmpeg update failed - the existing version is used.
if exist "ffmpeg.exe" if exist "ffprobe.exe" goto fflocal
goto ffcached

:ffcleanup
del "%FFZIP%" 2>nul
del "%FFSUMS%" 2>nul
del "ffmpeg.exe.new" "ffprobe.exe.new" "ffmpeg.exe.old" 2>nul
rmdir /s /q "%FFDIR%" 2>nul
exit /b 0

:build
set "FFARG="
if exist "ffmpeg.exe" if exist "ffprobe.exe" set "FFARG=--add-binary ffmpeg.exe;. --add-binary ffprobe.exe;."
echo.
echo  [*] Building ... (PyInstaller reuses its cache, so this is faster than before)
echo.
python -m PyInstaller --noconfirm --onefile --windowed --name Multitool --icon icon.ico ^
  --add-data "icon.ico;." --add-data "l53s_ui\blank.ico;l53s_ui" ^
  --collect-data customtkinter --collect-all yt_dlp --collect-all yt_dlp_ejs %FFARG% main.py
if errorlevel 1 goto failed
copy /y "assets\Pin to Start for quick access.txt" "dist\" >nul
rem  marker so Uninstall knows this folder was made for the Multitool: it deletes its own
rem  files one by one and then the folder, but only if nothing else is left in it
> "dist\.l53s-multitool" echo l53s-multitool
echo.
echo  [+] Done:  %~dp0dist\Multitool.exe
echo      Python and the tool are inside that one file.
echo      ffmpeg: %FFSTATE%
echo.
echo  [*] SHA256 (publish this with the release so updates can be verified):
set "MTHASH="
for /f "skip=1 tokens=* delims=" %%H in ('certutil -hashfile "dist\Multitool.exe" SHA256') do if not defined MTHASH set "MTHASH=%%H"
if defined MTHASH set "MTHASH=%MTHASH: =%"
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

:oldpython
echo.
echo  [-] This Python is too old. The Multitool needs Python 3.11 or newer:
python --version
echo      Get it from https://www.python.org/downloads/ and tick "Add python.exe to PATH".
echo      Nothing was changed.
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
