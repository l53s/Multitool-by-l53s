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
rem  ffmpeg.exe and ffprobe.exe need the DLLs they came with: always handle them together.
set "FFDLLS=avcodec avdevice avfilter avformat avutil swresample swscale"
call :ffcheck "%FFCACHE%"
if defined FFOK set "S_FFM=cached - no download needed"
call :ffcheck "."
if defined FFOK set "S_FFM=already in this folder"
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
call :ffcheck "."
if defined FFOK goto fflocal
call :ffcheck "%FFCACHE%"
if defined FFOK goto ffcached
goto ffdownload

:ffcached
echo.
echo  [*] Using ffmpeg from the cache.
call :ffcopy "%FFCACHE%" "."
if not defined FFOK goto ffnone
:fflocal
set "FFSTATE=included (existing copy)"
if exist "%FFMARK%" set "FFSTATE=included (existing copy) - UNVERIFIED, no checksum was available"
goto build

rem  Everything below works in %TEMP%. The ffmpeg already in this folder and in the cache
rem  is only replaced once the new one is downloaded, checked and unpacked.
:ffdownload
echo.
echo  [*] Downloading ffmpeg - it is cached for later builds ...
set "FFNAME=ffmpeg-master-latest-win64-gpl-shared.zip"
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
for /r "%FFDIR%" %%F in (ffmpeg.exe) do if exist "%%F" set "FFNEW=%%~dpF."
if not defined FFNEW goto ffnoextract
rem  All files belong together: put the new ones aside first and swap them only when every
rem  copy worked. If the swap fails, the old ones are put back.
rmdir /s /q "ffmpeg.new" 2>nul
rmdir /s /q "ffmpeg.old" 2>nul
mkdir "ffmpeg.new"
mkdir "ffmpeg.old"
call :ffcopy "%FFNEW%" "ffmpeg.new"
if not defined FFOK goto ffnoextract
call :ffmove "." "ffmpeg.old"
if exist "ffmpeg.exe" goto ffswapback
if exist "ffprobe.exe" goto ffswapback
call :ffmove "ffmpeg.new" "."
call :ffcheck "."
if not defined FFOK goto ffswapback
if exist "ffmpeg.new\*.dll" goto ffswapback
if not exist "%FFCACHE%" mkdir "%FFCACHE%" >nul 2>nul
call :ffcopy "." "%FFCACHE%"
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
if exist "ffmpeg.old\ffmpeg.exe" call :ffclear "."
call :ffmove "ffmpeg.old" "."

:fffallback
call :ffcleanup
set "FFFROM="
call :ffcheck "%FFCACHE%"
if defined FFOK set "FFFROM=ffcached"
call :ffcheck "."
if defined FFOK set "FFFROM=fflocal"
if not defined FFFROM goto ffnone
echo  [!] ffmpeg update failed - the existing version is used.
goto %FFFROM%
:ffnone
set "FFSTATE=NOT included - MP3 and high-quality MP4 need it"
echo      Building WITHOUT ffmpeg. The Media module will then explain how to add it
echo      later; the rest works.
goto build

:ffcleanup
del "%FFZIP%" 2>nul
del "%FFSUMS%" 2>nul
rmdir /s /q "ffmpeg.new" 2>nul
rmdir /s /q "ffmpeg.old" 2>nul
rmdir /s /q "%FFDIR%" 2>nul
exit /b 0

rem  Sets FFOK if the ffmpeg in a folder is complete. An older one is a single big file (more
rem  than 20 MB) and works without DLLs, the present one is small and needs all of them.
:ffcheck
set "FFOK="
if not exist "%~1\ffmpeg.exe" exit /b 0
if not exist "%~1\ffprobe.exe" exit /b 0
set "FFOK=1"
set "FFSIZE=0"
for %%F in ("%~1\ffmpeg.exe") do set "FFSIZE=%%~zF"
if %FFSIZE% GTR 20000000 exit /b 0
for %%P in (%FFDLLS%) do if not exist "%~1\%%P-*.dll" set "FFOK="
exit /b 0

rem  Removes ffmpeg from a folder, with the DLLs of any version.
:ffclear
del "%~1\ffmpeg.exe" "%~1\ffprobe.exe" 2>nul
for %%P in (%FFDLLS%) do del "%~1\%%P-*.dll" 2>nul
exit /b 0

rem  Copies ffmpeg from one folder to another instead of what is there. FFOK: it is complete.
:ffcopy
call :ffclear "%~2"
set "FFBAD="
call :ffone "%~1\ffmpeg.exe" "%~2"
call :ffone "%~1\ffprobe.exe" "%~2"
for %%P in (%FFDLLS%) do if exist "%~1\%%P-*.dll" call :ffone "%~1\%%P-*.dll" "%~2"
call :ffcheck "%~2"
if defined FFBAD set "FFOK="
exit /b 0
:ffone
copy /y "%~1" "%~2\" >nul 2>nul
if errorlevel 1 set "FFBAD=1"
exit /b 0

:ffmove
if exist "%~1\ffmpeg.exe"  move /y "%~1\ffmpeg.exe"  "%~2\" >nul 2>nul
if exist "%~1\ffprobe.exe" move /y "%~1\ffprobe.exe" "%~2\" >nul 2>nul
for %%P in (%FFDLLS%) do if exist "%~1\%%P-*.dll" move /y "%~1\%%P-*.dll" "%~2\" >nul 2>nul
exit /b 0

:build
set "FFARG="
call :ffcheck "."
if defined FFOK set "FFARG=--add-binary ffmpeg.exe;. --add-binary ffprobe.exe;."
if defined FFOK if exist "avcodec-*.dll" set "FFARG=%FFARG% --add-binary av*-*.dll;. --add-binary sw*-*.dll;."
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
